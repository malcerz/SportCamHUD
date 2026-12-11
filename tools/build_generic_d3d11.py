"""Build the vendor-neutral Generic D3D11 pipeline (sc_h_d3d11_generic.dll).

Contract:
- Source: src/native/generic/d3d11_generic/sc_h_d3d11_generic.cpp
- Headers: third_party/ffmpeg-headers/include (provenance in PROVENANCE.md)
- Output: runtime/generic/bin/sc_h_d3d11_generic.dll
- FFmpeg 9.0.1 shared runtime in runtime/generic/bin, pinned by
  runtime/generic/ffmpeg_runtime_manifest.json (size + SHA-256).  The DLLs
  are not in git: stage them once with --ffmpeg-bin DIR (built from pinned
  sources via tools/build_generic_ffmpeg_nvenc13.py --variant modern).  Runtime separation:
  the backend never loads DLLs from another vendor's runtime folder.
- Import libraries are generated from the DLL export tables (dumpbin + lib).
- After linking, sc_h_generic_verify_libav_abi() is run against the staged runtime.

Requirements: Visual Studio 2022 (BuildTools or IDE) with the x64 C++ tools
and a Windows 10/11 SDK; Python 3.11+.

Usage:
    python tools/build_generic_d3d11.py [--ffmpeg-bin DIR] [--ffmpeg-include DIR]
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "native" / "generic" / "d3d11_generic" / "sc_h_d3d11_generic.cpp"
OUT_DIR = ROOT / "runtime" / "generic" / "bin"
MANIFEST = ROOT / "runtime" / "generic" / "ffmpeg_runtime_manifest.json"
DEFAULT_INCLUDE = ROOT / "third_party" / "ffmpeg-headers" / "include"
# AMF SDK headers already tracked for AMD Native (header-only; the runtime is
# the AMD driver's amfrt64.dll, nothing from runtime/amd is loaded).
AMF_INCLUDE = ROOT / "src" / "native" / "amd" / "d3d11_amf_pipeline" / "include"
OBJ_DIR = ROOT / "build" / "generic_d3d11"
LINK_DLLS = ("avcodec-63.dll", "avformat-63.dll", "avutil-61.dll")


def inspect_msvc_toolchain() -> dict:
    """Inspect all Visual Studio / Build Tools and Windows SDK components without modifying anything."""
    locator = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    instances = []
    if locator.is_file():
        res = subprocess.run([str(locator), "-all", "-products", "*", "-format", "json"],
                             capture_output=True, text=True, errors="replace")
        if res.returncode == 0 and res.stdout.strip():
            try:
                instances = json.loads(res.stdout)
            except Exception:
                instances = []
    vcvars_candidates = []
    for inst in instances:
        ip = inst.get("installationPath")
        if ip:
            vcvars_candidates.append(Path(ip) / "VC/Auxiliary/Build/vcvars64.bat")
    for year in ("2022", "2026", "2019"):
        for base in (rf"C:\Program Files (x86)\Microsoft Visual Studio\{year}", rf"C:\Program Files\Microsoft Visual Studio\{year}"):
            for edition in ("BuildTools", "Community", "Professional", "Enterprise"):
                vcvars_candidates.append(Path(base) / edition / "VC/Auxiliary/Build/vcvars64.bat")
    vcvars_found = next((str(p) for p in vcvars_candidates if p.is_file()), None)
    cl_found = shutil.which("cl.exe")
    if not cl_found:
        for inst in instances:
            ip = Path(inst.get("installationPath", ""))
            matches = list((ip / "VC/Tools/MSVC").glob("*/bin/Hostx64/x64/cl.exe")) if (ip / "VC/Tools/MSVC").is_dir() else []
            if matches:
                cl_found = str(sorted(matches)[-1])
                break
    sdk_root = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits/10"
    sdk_includes = sorted((sdk_root / "Include").glob("10.*/um/d2d1_1.h")) if (sdk_root / "Include").is_dir() else []
    sdk_libs = sorted((sdk_root / "Lib").glob("10.*/um/x64/d2d1.lib")) if (sdk_root / "Lib").is_dir() else []
    missing = []
    if not vcvars_found:
        missing.append("vcvars64.bat (Microsoft.VisualStudio.Component.VC.Tools.x86.x64)")
    if not cl_found:
        missing.append("cl.exe x64 compiler")
    if not sdk_includes or not sdk_libs:
        missing.append("Windows 10/11 SDK (um headers/x64 libs, e.g. d2d1_1.h / d2d1.lib)")
    for tool in ("link.exe", "lib.exe", "dumpbin.exe"):
        if not shutil.which(tool) and not vcvars_found:
            missing.append(tool)
    return {
        "vswhere": str(locator) if locator.is_file() else None,
        "instances": [{"name": i.get("displayName"), "version": i.get("installationVersion"), "path": i.get("installationPath")} for i in instances],
        "vcvars64": vcvars_found,
        "cl_x64": cl_found,
        "windows_sdk_headers": [str(p.parent.parent.name) for p in sdk_includes],
        "windows_sdk_libs": [str(p.parent.parent.parent.name) for p in sdk_libs],
        "ready": bool(vcvars_found and cl_found and sdk_includes and sdk_libs),
        "missing": missing,
    }


def find_vcvars() -> str:
    # VS may be installed outside Program Files, and newer versions retain cl.
    locator = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    if locator.is_file():
        found = subprocess.run([str(locator), "-latest", "-products", "*", "-requires",
                                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                               capture_output=True, text=True, errors="replace")
        if found.returncode == 0 and found.stdout.strip():
            p = Path(found.stdout.strip()) / "VC/Auxiliary/Build/vcvars64.bat"
            if p.is_file():
                return str(p)
    for year in ("2022", "2026", "2019"):
        for base in (rf"C:\Program Files (x86)\Microsoft Visual Studio\{year}", rf"C:\Program Files\Microsoft Visual Studio\{year}"):
            for edition in ("BuildTools", "Community", "Professional", "Enterprise"):
                p = Path(base) / edition / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
                if p.exists():
                    return str(p)
    tc = inspect_msvc_toolchain()
    raise SystemExit("MSVC x64 C++ toolchain incomplete; missing: " + ", ".join(tc["missing"]))


def gpu_hud_sources() -> list[Path]:
    indicators = ROOT / "src/native/nvidia/d3d11_nvenc_modern/src/indicators"
    names = ("font_cache", "icon_cache", "text_indicator", "time_display_indicator", "bar_indicator",
             "segment_bar_indicator", "gauge_indicator", "chart_indicator", "map_indicator", "lean_indicator")
    return [SRC.parent / "sc_h_generic_gpu_hud.cpp", *[indicators / f"{name}.cpp" for name in names]]


def write_build_manifest(out_dll: Path, toolchain: str, gpu_hud: bool,
                         include_paths=None) -> Path:
    """Artifact provenance (including headers); never edits runtime manifests."""
    sources = [SRC, *(gpu_hud_sources() if gpu_hud else [])]
    dependencies = set(sources)
    dependencies.update([Path(__file__).resolve(), MANIFEST])
    if include_paths is None:
        # Non-MSVC builders: conservative closure, explicitly identified as such.
        for directory in (DEFAULT_INCLUDE, AMF_INCLUDE, SRC.parent,
                          ROOT / "src/native/nvidia/d3d11_nvenc_modern"):
            dependencies.update(p for p in directory.rglob("*")
                                if p.is_file() and p.suffix.lower() in (".h", ".hpp", ".inl", ".hlsl"))
    else:
        dependencies.update(include_paths)
    local, external = {}, []
    for p in sorted(dependencies):
        p = p.resolve()
        if p.is_relative_to(ROOT):
            local[p.relative_to(ROOT).as_posix()] = sha256(p)
        else:
            external.append({"name": p.name, "sha256": sha256(p)})
    data = {"schema": 2, "artifact": out_dll.name, "sha256": sha256(out_dll),
            "toolchain": toolchain, "generic_abi": 2, "gpu_hud_compiled": gpu_hud,
            "gpu_hud_default_enabled": False,
            "dependency_capture": "MSVC showIncludes" if include_paths is not None else "conservative header roots",
            "ffmpeg_manifest_sha256": sha256(MANIFEST),
            "sources": {p.relative_to(ROOT).as_posix(): sha256(p) for p in sources},
            "inputs": local, "external_headers": external}
    path = out_dll.with_suffix(".build.json")
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def msvc_included_files(output: str) -> list[Path]:
    """Read existing absolute include paths; also accepts localized cl prefixes."""
    found = set()
    for line in output.splitlines():
        match = re.search(r"([A-Za-z]:[\\/].+\.(?:h|hpp|inl))\s*$", line, re.I)
        if match:
            path = Path(match.group(1).strip())
            if path.is_file():
                found.add(path.resolve())
    return sorted(found)


def run_vc(vcvars: str, command: str) -> subprocess.CompletedProcess:
    return subprocess.run(f'cmd.exe /c ""{vcvars}" >nul && {command}"', shell=True, capture_output=True,
                          text=True, errors="replace")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stage_runtime(ffmpeg_bin: str | None) -> None:
    files = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    for name, meta in files.items():
        dst = OUT_DIR / name
        if ffmpeg_bin:
            src = Path(ffmpeg_bin) / name
            if not src.exists():
                raise SystemExit(f"missing FFmpeg runtime DLL {src}")
            if sha256(src) != meta["sha256"]:
                raise SystemExit(f"{src}: SHA-256 differs from the manifest (not the pinned 9.0.1 build)")
            if not dst.exists() or sha256(dst) != meta["sha256"]:
                shutil.copy2(src, dst)
        if not dst.exists():
            raise SystemExit(f"{dst} missing; stage the runtime with --ffmpeg-bin DIR")
        if dst.stat().st_size != meta["size"] or sha256(dst) != meta["sha256"]:
            raise SystemExit(f"{dst}: size/SHA-256 differ from {MANIFEST.name}")
    print(f"FFmpeg runtime verified against {MANIFEST.name} ({len(files)} DLLs)")


def make_import_lib(vcvars: str, dll: Path) -> Path:
    res = run_vc(vcvars, f'dumpbin /nologo /exports "{dll}"')
    if res.returncode != 0:
        raise SystemExit(f"dumpbin failed for {dll}:\n{res.stdout}\n{res.stderr}")
    names = re.findall(r"^\s+\d+\s+[0-9A-F]+\s+[0-9A-F]{8}\s+(\S+)", res.stdout, re.M)
    if not names:
        raise SystemExit(f"no exports parsed from {dll}")
    stem = dll.stem.split("-")[0]
    definition = OBJ_DIR / f"{stem}.def"
    definition.write_text(f"LIBRARY {dll.name}\nEXPORTS\n" + "\n".join(names) + "\n", encoding="ascii")
    lib = OBJ_DIR / f"{stem}.lib"
    res = run_vc(vcvars, f'lib /nologo /def:"{definition}" /machine:x64 /out:"{lib}"')
    if res.returncode != 0:
        raise SystemExit(f"lib failed for {dll}:\n{res.stdout}\n{res.stderr}")
    return lib


def verify_abi(out_dll: Path) -> int:
    os.add_dll_directory(str(OUT_DIR))
    lib = ctypes.CDLL(str(out_dll))
    lib.sc_h_generic_verify_libav_abi.argtypes = [ctypes.c_char_p, ctypes.c_int]
    buf = ctypes.create_string_buffer(1024)
    rc = lib.sc_h_generic_verify_libav_abi(buf, len(buf))
    print(f"sc_h_generic_verify_libav_abi rc={rc}: {buf.value.decode(errors='replace')}")
    return rc


def main() -> int:
    global OBJ_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg-include", default=os.environ.get("SC_H_FFMPEG_INCLUDE") or os.environ.get("TELEM_FFMPEG_INCLUDE", str(DEFAULT_INCLUDE)))
    ap.add_argument("--ffmpeg-bin", default=os.environ.get("SC_H_FFMPEG_SHARED_BIN") or os.environ.get("TELEM_FFMPEG_SHARED_BIN", ""),
                    help="directory with the pinned FFmpeg 9.0.1 shared DLLs to stage")
    ap.add_argument("--no-verify", action="store_true", help="skip the post-build ABI check")
    ap.add_argument("--gpu-hud", action="store_true", help="opt-in prototype sources; requires isolated --output-dir")
    ap.add_argument("--output-dir", type=Path, help="isolated DLL and object directory; runtime DLL is not replaced")
    ap.add_argument("--vcvars", type=Path, help="explicit vcvars64.bat for an installed MSVC x64 toolchain")
    ap.add_argument("--check-toolchain", action="store_true", help="print detected MSVC/Windows SDK status as JSON and exit")
    args = ap.parse_args()
    if args.check_toolchain:
        tc = inspect_msvc_toolchain()
        print(json.dumps(tc, indent=2))
        return 0 if tc["ready"] else 1
    if args.gpu_hud and (args.output_dir is None or args.output_dir.resolve().is_relative_to(ROOT / "runtime")):
        ap.error("--gpu-hud requires --output-dir outside the runtime tree")
    destination = args.output_dir.resolve() if args.output_dir else OUT_DIR
    if args.output_dir:
        OBJ_DIR = destination / "obj"
    vcvars = str(args.vcvars.resolve()) if args.vcvars else find_vcvars()
    if not Path(vcvars).is_file():
        ap.error(f"vcvars not found: {vcvars}")

    include = Path(args.ffmpeg_include)
    if not (include / "libavcodec" / "avcodec.h").exists():
        raise SystemExit(f"{include}: libavcodec/avcodec.h not found")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OBJ_DIR.mkdir(parents=True, exist_ok=True)
    stage_runtime(args.ffmpeg_bin or None)

    libs = [make_import_lib(vcvars, OUT_DIR / name) for name in LINK_DLLS]
    destination.mkdir(parents=True, exist_ok=True)
    out_dll = destination / "sc_h_d3d11_generic.dll"
    native = ROOT / "src/native/nvidia/d3d11_nvenc_modern"
    gpu_options = (f'/DSC_H_GENERIC_ENABLE_GPU_HUD=1 /DSC_H_NVENC_ENABLE_ROUTE_CULL=1 /DNOMINMAX '
                   f'/D_WIN32_WINNT=0x0A00 /DNTDDI_VERSION=0x0A000000 '
                   f'/I"{native / "include"}" /I"{native / "src"}" /I"{native / "src/indicators"}" ') if args.gpu_hud else ""
    sources = [SRC, *(gpu_hud_sources() if args.gpu_hud else [])]
    cmd = (
        f'cl /nologo /showIncludes /O2 /W3 /EHsc /std:c++17 /MD /LD /D_CRT_SECURE_NO_WARNINGS '
        f'/I"{include}" /I"{AMF_INCLUDE}" /I"{SRC.parent}" {gpu_options}/Fo"{OBJ_DIR}\\\\" ' +
        " ".join(f'"{source}"' for source in sources) + f' /Fe"{out_dll}" ' +
        f'/link /NOLOGO /IMPLIB:"{OBJ_DIR / "sc_h_d3d11_generic.lib"}" ' + " ".join(f'"{lib}"' for lib in libs) +
        ' d3d11.lib dxgi.lib d2d1.lib dxguid.lib ole32.lib' +
        (' dwrite.lib windowscodecs.lib uuid.lib gdi32.lib' if args.gpu_hud else '')
    )
    print(f"Building {out_dll} (headers {include}) ...", flush=True)
    res = run_vc(vcvars, cmd)
    sys.stdout.write(res.stdout)
    sys.stderr.write(res.stderr)
    if res.returncode != 0:
        print(f"BUILD FAILED rc={res.returncode}")
        return res.returncode
    print(f"Build successful: {out_dll} sha256={sha256(out_dll)}")
    if not args.no_verify and verify_abi(out_dll) != 0:
        print("ABI VERIFICATION FAILED")
        return 2
    if args.output_dir:
        write_build_manifest(out_dll, "MSVC", args.gpu_hud,
                             include_paths=msvc_included_files(res.stdout + res.stderr))
    return 0


if __name__ == "__main__":
    sys.exit(main())
