"""Build the vendor-neutral Generic D3D11 pipeline (telem_d3d11_generic.dll).

Contract:
- Source: src/native/generic/d3d11_generic/telem_d3d11_generic.cpp
- Headers: third_party/ffmpeg-headers/include (provenance in PROVENANCE.md)
- Output: runtime/generic/bin/telem_d3d11_generic.dll
- FFmpeg 9.0.1 shared runtime in runtime/generic/bin, pinned by
  runtime/generic/ffmpeg_runtime_manifest.json (size + SHA-256).  The DLLs
  are not in git: stage them once with --ffmpeg-bin DIR (any directory with
  the official gyan.dev 9.0.1 full_build-shared DLLs).  Runtime separation:
  the backend never loads DLLs from another vendor's runtime folder.
- Import libraries are generated from the DLL export tables (dumpbin + lib).
- After linking, tg_verify_libav_abi() is run against the staged runtime.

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
SRC = ROOT / "src" / "native" / "generic" / "d3d11_generic" / "telem_d3d11_generic.cpp"
OUT_DIR = ROOT / "runtime" / "generic" / "bin"
MANIFEST = ROOT / "runtime" / "generic" / "ffmpeg_runtime_manifest.json"
DEFAULT_INCLUDE = ROOT / "third_party" / "ffmpeg-headers" / "include"
# AMF SDK headers already tracked for AMD Native (header-only; the runtime is
# the AMD driver's amfrt64.dll, nothing from runtime/amd is loaded).
AMF_INCLUDE = ROOT / "src" / "native" / "amd" / "d3d11_amf_pipeline" / "include"
OBJ_DIR = ROOT / "build" / "generic_d3d11"
LINK_DLLS = ("avcodec-63.dll", "avformat-63.dll", "avutil-61.dll")


def find_vcvars() -> str:
    for base in (r"C:\Program Files (x86)\Microsoft Visual Studio\2022", r"C:\Program Files\Microsoft Visual Studio\2022"):
        for edition in ("BuildTools", "Community", "Professional", "Enterprise"):
            p = Path(base) / edition / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
            if p.exists():
                return str(p)
    raise SystemExit("vcvars64.bat (Visual Studio 2022) not found")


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
    lib.tg_verify_libav_abi.argtypes = [ctypes.c_char_p, ctypes.c_int]
    buf = ctypes.create_string_buffer(1024)
    rc = lib.tg_verify_libav_abi(buf, len(buf))
    print(f"tg_verify_libav_abi rc={rc}: {buf.value.decode(errors='replace')}")
    return rc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg-include", default=os.environ.get("TELEM_FFMPEG_INCLUDE", str(DEFAULT_INCLUDE)))
    ap.add_argument("--ffmpeg-bin", default=os.environ.get("TELEM_FFMPEG_SHARED_BIN", ""),
                    help="directory with the pinned FFmpeg 9.0.1 shared DLLs to stage")
    ap.add_argument("--no-verify", action="store_true", help="skip the post-build ABI check")
    args = ap.parse_args()

    include = Path(args.ffmpeg_include)
    if not (include / "libavcodec" / "avcodec.h").exists():
        raise SystemExit(f"{include}: libavcodec/avcodec.h not found")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OBJ_DIR.mkdir(parents=True, exist_ok=True)
    stage_runtime(args.ffmpeg_bin or None)

    vcvars = find_vcvars()
    libs = [make_import_lib(vcvars, OUT_DIR / name) for name in LINK_DLLS]
    out_dll = OUT_DIR / "telem_d3d11_generic.dll"
    cmd = (
        f'cl /nologo /O2 /W3 /EHsc /std:c++17 /MD /LD /D_CRT_SECURE_NO_WARNINGS '
        f'/I"{include}" /I"{AMF_INCLUDE}" /I"{SRC.parent}" /Fo"{OBJ_DIR}\\\\" "{SRC}" /Fe"{out_dll}" '
        f'/link /NOLOGO /IMPLIB:"{OBJ_DIR / "telem_d3d11_generic.lib"}" ' + " ".join(f'"{lib}"' for lib in libs) +
        ' d3d11.lib dxgi.lib d2d1.lib dxguid.lib ole32.lib'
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
