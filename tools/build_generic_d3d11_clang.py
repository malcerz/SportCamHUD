"""Build telem_d3d11_generic.dll with LLVM clang (mingw-w64 / WinLibs) when Visual Studio C++ is not installed.

The production build is ``tools/build_generic_d3d11.py`` (MSVC).  This script exists for machines that only
have clang from WinLibs: same source, same C ABI, same FFmpeg 9.0.1 import surface, libstdc++/winpthread linked
statically so the DLL needs nothing beyond the system and the pinned FFmpeg DLLs.

By default the DLL is written to ``build/generic_d3d11_clang/`` and the runtime folder is not touched; use
``--install`` to replace ``runtime/generic/bin/telem_d3d11_generic.dll`` (the previous file is kept as
``telem_d3d11_generic.dll.prev``).  ``TELEM_GENERIC_DLL_OVERRIDE=<path>`` loads any build for A/B work.

Usage: python tools/build_generic_d3d11_clang.py [--install] [--clang PATH]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_generic_d3d11 as msvc  # noqa: E402  (shared constants, runtime verification, ABI check)

OUT_DIR = msvc.ROOT / "build" / "generic_d3d11_clang"


def tool(name: str, explicit: str | None = None) -> str:
    found = explicit or shutil.which(name)
    if not found:
        raise SystemExit(f"{name} not found on PATH")
    return found


def make_import_lib(dll: Path, gendef: str, dlltool: str) -> Path:
    stem = dll.stem.split("-")[0]
    definition = OUT_DIR / f"{dll.stem}.def"
    res = subprocess.run([gendef, "-", str(dll)], capture_output=True, text=True, errors="replace")
    if res.returncode != 0 or "EXPORTS" not in res.stdout:
        raise SystemExit(f"gendef failed for {dll}: {res.stderr}")
    definition.write_text(res.stdout, encoding="ascii", errors="replace")
    lib = OUT_DIR / f"lib{stem}.dll.a"
    res = subprocess.run([dlltool, "-d", str(definition), "-l", str(lib), "-D", dll.name],
                         capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        raise SystemExit(f"dlltool failed for {dll}: {res.stderr}")
    return lib


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clang", default="")
    ap.add_argument("--cxx", default="", help="explicit clang++ or MinGW g++ executable")
    ap.add_argument("--ffmpeg-include", default=str(msvc.DEFAULT_INCLUDE))
    ap.add_argument("--install", action="store_true", help="replace runtime/generic/bin/telem_d3d11_generic.dll")
    ap.add_argument("--no-verify", action="store_true")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    msvc.stage_runtime(None)  # the pinned FFmpeg runtime must already be staged and match the manifest
    clangxx = tool("clang++", args.cxx or ((args.clang + "/clang++.exe") if args.clang else None))
    is_gcc = Path(clangxx).name.lower() in ("g++.exe", "g++")
    gendef, dlltool = tool("gendef"), tool("dlltool")
    libs = [make_import_lib(msvc.OUT_DIR / name, gendef, dlltool) for name in msvc.LINK_DLLS]
    out_dll = OUT_DIR / "telem_d3d11_generic.dll"
    cmd = [
        clangxx, "-O2", "-std=c++17", "-shared", "-D_CRT_SECURE_NO_WARNINGS", "-Wno-everything",
        "-I", args.ffmpeg_include, "-I", str(msvc.AMF_INCLUDE), "-I", str(msvc.SRC.parent), str(msvc.SRC),
        "-o", str(out_dll), *map(str, libs),
        "-ld3d11", "-ldxgi", "-ld2d1", "-ldxguid", "-lole32",
        "-static-libgcc", *(["-static-libstdc++"] if is_gcc else ["-nostdlib++"]),
        "-Wl,-Bstatic", "-lstdc++", "-lwinpthread", "-Wl,-Bdynamic",
    ]
    print(f"Building {out_dll} with {clangxx} ...", flush=True)
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    sys.stdout.write(res.stdout)
    sys.stderr.write(res.stderr)
    if res.returncode != 0:
        print(f"BUILD FAILED rc={res.returncode}")
        return res.returncode
    print(f"Build successful: {out_dll} sha256={msvc.sha256(out_dll)}")
    if not args.no_verify and msvc.verify_abi(out_dll) != 0:
        print("ABI VERIFICATION FAILED")
        return 2
    if args.install:
        dst = msvc.OUT_DIR / "telem_d3d11_generic.dll"
        if dst.exists():
            shutil.copy2(dst, dst.with_suffix(".dll.prev"))
        shutil.copy2(out_dll, dst)
        print(f"Installed {dst} (previous kept as {dst.name}.prev)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
