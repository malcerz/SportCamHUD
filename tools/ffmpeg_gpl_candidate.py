"""Audit and bundle the isolated P10.59L3 Windows FFmpeg candidate."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

from build_generic_ffmpeg_nvenc13 import (
    CANDIDATE_PINS_PATH, FORBIDDEN_EXTERNAL_DLLS, PINS_PATH, ROOT, sha256,
)

REQUIRED = {
    "encoders": "libx264 libx265 aac h264_nvenc hevc_nvenc av1_nvenc h264_amf hevc_amf av1_amf h264_qsv hevc_qsv av1_qsv",
    "decoders": "h264 hevc av1 libdav1d aac h264_cuvid hevc_cuvid av1_cuvid h264_qsv hevc_qsv av1_qsv",
    "filters": ("overlay overlay_cuda overlay_qsv overlay_opencl scale scale_cuda scale_qsv vpp_qsv "
                "zscale tonemap format crop split transpose rotate hflip vflip select aselect setpts "
                "asetpts atrim concat null hwupload hwupload_cuda hwdownload fps color anullsrc"),
    "bsfs": "setts extract_extradata hevc_mp4toannexb h264_mp4toannexb aac_adtstoasc trace_headers",
    "demuxers": "mov nut h264 hevc av1 obu rawvideo data",
    "devices": "lavfi",
    "muxers": "mp4 mov nut h264 hevc obu rawvideo data null",
    "protocols": "file pipe tcp",
    "hwaccels": "d3d11va dxva2 cuda qsv opencl",
}
SHARED = {
    "avcodec-63.dll": "avcodec", "avformat-63.dll": "avformat", "avutil-61.dll": "avutil",
    "swresample-7.dll": "swresample", "swscale-10.dll": "swscale",
}


def run(program: Path, *args: str) -> str:
    return subprocess.check_output(
        [str(program), *args], text=True, encoding="utf-8", errors="replace", timeout=60,
        stderr=subprocess.STDOUT,
    )


def capabilities(exe: Path) -> dict[str, set[str]]:
    result = {}
    for kind in REQUIRED:
        output = run(exe, "-hide_banner", f"-{kind}")
        if kind in {"bsfs", "protocols", "hwaccels"}:
            values = re.findall(r"^\s*([a-z0-9_]+)\s*$", output, re.MULTILINE)
        else:
            values = re.findall(r"^\s*[A-Z.]{1,6}\s+([a-zA-Z0-9_,]+)\s", output, re.MULTILINE)
        result[kind] = {name for item in values for name in item.split(",")}
    return result


def compare_cli(candidate: Path, gyan: Path) -> dict:
    current, old = map(capabilities, (candidate, gyan))
    missing = {category: sorted(set(names.split()) - current[category]) for category, names in REQUIRED.items()}
    options = {}
    for name in REQUIRED["encoders"].split():
        args = ("-hide_banner", "-h", f"encoder={name}")
        detail = run(candidate, *args)
        old_detail = run(gyan, *args)
        parse = lambda value: set(re.findall(r"^\s+-([a-zA-Z0-9_-]+)\s+<", value, re.MULTILINE))
        options[name] = {"candidate": sorted(parse(detail)), "only_gyan": sorted(parse(old_detail) - parse(detail))}
    buildconf = run(candidate, "-hide_banner", "-buildconf")
    if "--enable-nonfree" in buildconf or not all(flag in buildconf for flag in (
        "--enable-gpl", "--enable-version3", "--disable-autodetect",
    )):
        raise ValueError("Unexpected candidate CLI license or autodetection configuration")
    return {"buildconf": buildconf, "missing_required": missing, "encoder_options": options,
            "only_gyan": {k: sorted(old[k] - current[k]) for k in REQUIRED},
            "only_candidate": {k: sorted(current[k] - old[k]) for k in REQUIRED}}


def stage_candidate(app: Path, modern: Path, cli: Path) -> None:
    if app == ROOT or ROOT in app.parents:
        raise ValueError("Use a separate test installation outside the repository")
    if not (app / "SportCamHUD.py").is_file() or not (app / "runtime").is_dir():
        raise ValueError("Test installation must already exist with a Gyan baseline and native runtime")
    import shutil

    for source, target in ((modern, app / "runtime/generic/bin"), (cli, app / "runtime/common/ffmpeg")):
        info = json.loads((source.parent / "BUILDINFO.json").read_bytes())
        for name, metadata in info["files"].items():
            if sha256(source / name) != metadata["sha256"]:
                raise ValueError(f"{name} differs from its BUILDINFO")
            dest = target / name
            temporary = target / f".candidate-{name}"
            shutil.copyfile(source / name, temporary)
            temporary.replace(dest)
            if source == modern and (intel := app / "runtime/intel/bin" / name).is_file():
                temporary = intel.with_name(f".candidate-{name}")
                shutil.copyfile(source / name, temporary)
                temporary.replace(intel)


def pe_audit(app: Path) -> dict:
    import pefile

    runtime = app / "runtime"
    paths = [runtime / "generic/bin" / name for name in SHARED]
    paths.extend(runtime / name for name in (
        "generic/bin/sc_h_d3d11_generic.dll", "intel/bin/sc_h_intel_native.dll",
        "common/ffmpeg/ffmpeg.exe", "common/ffmpeg/ffprobe.exe",
    ))
    base = {p.name.lower(): p for p in paths}

    def table(p: Path):
        with pefile.PE(str(p)) as pe:
            exports = getattr(pe, "DIRECTORY_ENTRY_EXPORT", None)
            names = ({s.name for s in exports.symbols} | {s.ordinal for s in exports.symbols}) if exports else set()
            imports = {e.dll.decode().lower(): [s.name or s.ordinal for s in e.imports]
                       for group in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
                       for e in getattr(pe, group, [])}
        return names, imports

    tables = {name: table(p) for name, p in base.items()}
    missing = []
    imports = {}
    for dll, (_, imports_by_dll) in tables.items():
        imports[dll] = {dependency: len(symbols) for dependency, symbols in imports_by_dll.items()}
        for dependency, symbols in imports_by_dll.items():
            if dependency in tables:
                if dll.endswith(".exe") and dependency in SHARED:
                    missing.append(f"{dll}: shared FFmpeg dependency {dependency}")
                for symbol in set(symbols) - tables[dependency][0]:
                    missing.append(f"{dll}: {dependency}!{symbol!r}")
            elif dependency in FORBIDDEN_EXTERNAL_DLLS or re.match(r"^(av|sw).*-[\d]+\.dll$", dependency):
                missing.append(f"{dll}: unexpected dependency {dependency}")
            elif not dependency.startswith(("api-ms-win-", "ext-ms-win-")):
                system32 = Path(os.environ["SystemRoot"], "System32", dependency)
                if not system32.is_file() and not any((d / dependency).is_file() for d in (
                    base[dll].parent, runtime / "intel/bin", runtime / "amd/bin",
                )):
                    missing.append(f"{dll}: unavailable dependency {dependency}")
    return {"imports": imports, "problems": missing}


def abi_probe(app: Path) -> dict:
    runtime = app / "runtime"
    shared = runtime / "generic/bin"
    with os.add_dll_directory(str(shared)), os.add_dll_directory(str(runtime / "intel/bin")):
        libraries = {name: ctypes.WinDLL(str(shared / name)) for name in (
            "avutil-61.dll", "swresample-7.dll", "swscale-10.dll", "avcodec-63.dll", "avformat-63.dll",
        )}
        versions = {}
        for name, library in libraries.items():
            component = SHARED[name]
            version = getattr(library, f"{component}_version")()
            license_fn = getattr(library, f"{component}_license")
            license_fn.restype = ctypes.c_char_p
            versions[name] = {"version": [version >> 16, (version >> 8) & 255, version & 255],
                              "license": license_fn().decode("ascii")}
        generic = ctypes.WinDLL(str(shared / "sc_h_d3d11_generic.dll"))
        verify = generic.sc_h_generic_verify_libav_abi
        verify.argtypes = [ctypes.c_char_p, ctypes.c_int]
        buf = ctypes.create_string_buffer(1024)
        code = verify(buf, len(buf))
        intel = ctypes.WinDLL(str(runtime / "intel/bin/sc_h_intel_native.dll"))
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        module_handle = kernel32.GetModuleHandleW
        module_handle.argtypes, module_handle.restype = [ctypes.c_wchar_p], ctypes.c_void_p
        module_name = kernel32.GetModuleFileNameW
        module_name.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
        observed = {}
        for name in SHARED:
            path = ctypes.create_unicode_buffer(32768)
            handle = module_handle(name)
            if not handle or not module_name(handle, path, len(path)):
                raise ctypes.WinError(ctypes.get_last_error())
            observed[name] = str(Path(path.value).relative_to(app))
            if not Path(path.value).samefile(shared / name):
                raise ValueError(f"Unexpected loaded DLL for {name}: {path.value}")
        return {"generic_exit": code, "generic_detail": buf.value.decode("utf-8", "replace"),
                "intel_loaded": bool(intel._handle), "loaded_paths": observed, "versions": versions}


def bundle(out: Path, archives: Path, modern: Path, cli: Path) -> None:
    lock = json.loads(CANDIDATE_PINS_PATH.read_bytes())
    base = json.loads(PINS_PATH.read_bytes())["components"]
    tools = lock["build_tools"]
    sources = ([base[key] for key in ("toolchain", "nasm", "libvpl", "zlib")]
               + list(lock["components"].values())
               + [tools[k] for k in ("msys2", "make", "cmake", "meson", "ninja")] + tools["autotools"])
    sources += lock.get("toolchain_runtime_sources", [])
    out.mkdir(parents=True, exist_ok=True)
    for pin in sources:
        if sha256(archives / pin["archive"]) != pin["sha256"]:
            raise ValueError(f"Source hash mismatch: {pin['archive']}")
    with zipfile.ZipFile(out / "SportCamHUD-P10.59L3-ffmpeg-sources.zip", "x") as archive:
        for pin in sources:
            archive.write(archives / pin["archive"], f"archives/{pin['archive']}")
        for path in (PINS_PATH, CANDIDATE_PINS_PATH, Path(__file__),
                     PINS_PATH.with_name("build_generic_ffmpeg_nvenc13.py"),
                     ROOT / "docs" / "FFMPEG_GPL_CANDIDATE.md"):
            archive.write(path, path.relative_to(ROOT).as_posix())
        for name, src in (("modern", modern), ("cli", cli)):
            archive.write(src.parent / "BUILDINFO.json", f"BUILDINFO-{name}.json")
    with zipfile.ZipFile(out / "SportCamHUD-P10.59L3-ffmpeg-runtime.zip", "x", zipfile.ZIP_DEFLATED) as archive:
        for src, dst in ((modern, "runtime/generic/bin"), (cli, "runtime/common/ffmpeg")):
            info = json.loads((src.parent / "BUILDINFO.json").read_bytes())
            for name, expected in info["files"].items():
                if sha256(src / name) != expected["sha256"]:
                    raise ValueError(f"Runtime hash mismatch: {name}")
                archive.write(src / name, f"{dst}/{name}")
            archive.write(src.parent / "BUILDINFO.json", f"BUILDINFO-{info['variant']}.json")
    sums = "".join(f"{sha256(p)}  {p.name}\n" for p in sorted(out.glob("SportCamHUD-P10.59L3-ffmpeg-*.zip")))
    (out / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True, help="isolated candidate app directory")
    parser.add_argument("--gyan", type=Path, required=True, help="baseline ffmpeg.exe")
    parser.add_argument("--out", type=Path, required=True, help="write the validation JSON here")
    parser.add_argument("--modern", type=Path, required=True, help="modern dist/bin")
    parser.add_argument("--cli", type=Path, required=True, help="CLI dist/bin")
    parser.add_argument("--stage", action="store_true")
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--archives", type=Path)
    args = parser.parse_args()
    app, modern, cli = (p.resolve(strict=True) for p in (args.app, args.modern, args.cli))
    if args.stage:
        stage_candidate(app, modern, cli)
    audit = pe_audit(app)
    supported = compare_cli(app / "runtime/common/ffmpeg/ffmpeg.exe", args.gyan.resolve())
    abi = abi_probe(app) if not audit["problems"] else None
    ok = not audit["problems"] and abi is not None and abi["generic_exit"] == 0 and not any(
        supported["missing_required"].values()
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"ok": ok, "cli": supported, "pe": audit, "abi": abi}, indent=2),
                        encoding="utf-8")
    if ok and args.bundle:
        if not args.archives:
            parser.error("--archives is required with --bundle")
        bundle(args.bundle, args.archives, modern, cli)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
