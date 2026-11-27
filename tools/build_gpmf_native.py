"""Build the production GPMF parser module (telem_gpmf_native.pyd, CPython 3.14 x64) with pinned WinLibs.

    python3.14 tools/build_gpmf_native.py --output build/gpmf-dist/telem_gpmf_native.pyd
        [--package build/gpmf-dist/telem-gpmf-native-win-x64.zip]

Same toolchain policy as tools/build_nvidia_native.py: WinLibs gcc 14.2.0 / clang 19.1.1 UCRT r2 on PATH
(or in WINLIBS_BIN; g++ is used: clang + static libstdc++ mismatches the std::call_once TLS symbols), sources committed, static libgcc/libstdc++ (the module needs only python314.dll and
the UCRT). Run it with the Python whose ABI the module targets (3.14); pybind11 >= 3.0 must be installed.
The package is the single-file format of tools/provision_runtime.verify_nvidia_package (file + manifest.json
with size, SHA-256 and source_commit), published under its own immutable release tag.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("src/native/common/gpmf")
GPMF = Path("third_party/gpmf-parser")
MODULE = "telem_gpmf_native.pyd"
TOOLCHAIN = "WinLibs 14.2.0posix-19.1.1-12.0.0-ucrt-r2 x86_64"
PY_ABI = (3, 14)


def _compiler() -> Path:
    found = None
    if os.environ.get("WINLIBS_BIN"):
        found = Path(os.environ["WINLIBS_BIN"]) / "clang++.exe"
    elif which := shutil.which("clang++"):
        found = Path(which)
    if found is None or not found.is_file():
        raise RuntimeError(f"{TOOLCHAIN} must be on PATH (or set WINLIBS_BIN)")
    version = subprocess.check_output([found, "--version"], text=True)
    gcc = subprocess.check_output([found.with_name("gcc.exe"), "--version"], text=True)
    if ("(built by Brecht Sanders, r2) clang version 19.1.1\n" not in version
            or "Target: x86_64-w64-windows-gnu" not in version
            or "MinGW-W64 x86_64-ucrt-posix-seh, built by Brecht Sanders, r2) 14.2.0" not in gcc):
        raise RuntimeError(f"Expected {TOOLCHAIN}, got:\n{version}\n{gcc}")
    return found.with_name("g++.exe")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--package", type=Path, help="ZIP with the module and its SHA-256 manifest")
    args = ap.parse_args()
    if sys.version_info[:2] != PY_ABI or sys.maxsize <= 2**32:
        raise RuntimeError(f"Run with 64-bit Python {PY_ABI[0]}.{PY_ABI[1]} (module ABI)")
    import pybind11
    if int(pybind11.__version__.split(".")[0]) < 3:
        raise RuntimeError("pybind11 >= 3.0 required for CPython 3.14")
    gxx = _compiler()

    def git(*a):
        return subprocess.check_output(["git", *a], cwd=ROOT, text=True).strip()

    if git("status", "--porcelain", "--untracked-files=all", "--", SOURCE.as_posix(), GPMF.as_posix()):
        raise RuntimeError("Commit changes to the GPMF native sources before building")
    source_commit = git("log", "-1", "--format=%H", "--", SOURCE.as_posix(), GPMF.as_posix())
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise RuntimeError("GPMF native source commit unavailable")

    py_inc = sysconfig.get_paths()["include"]
    py_libs = Path(sys.base_prefix) / "libs"
    includes = [GPMF.as_posix(), py_inc, pybind11.get_include()]
    cxx = [SOURCE / "gpmf_bindings.cpp", SOURCE / "gpmf_extractor.cpp"]
    cc = [GPMF / "GPMF_parser.c", GPMF / "GPMF_utils.c", GPMF / "demo" / "GPMF_mp4reader.c"]
    output = args.output.resolve()
    # Relative object paths + stripped symbols: two builds of one commit are byte-identical.
    with tempfile.TemporaryDirectory(prefix="telem-gpmf-build-") as scratch:
        (Path(scratch) / "obj").mkdir()
        objects = []
        for src in cxx + cc:
            obj = f"obj/{src.stem}.o"                     # relative to the scratch dir: no random path
            lang = ["-x", "c", "-std=c11"] if src.suffix == ".c" else ["-x", "c++", "-std=c++17"]
            subprocess.run([gxx, "-c", "-O2", "-DNDEBUG", *lang,
                            *["-I" + (ROOT / i).as_posix() if not Path(i).is_absolute() else "-I" + i
                              for i in includes],
                            (ROOT / src).as_posix(), "-o", obj],
                           cwd=scratch, check=True, timeout=300)
            objects.append(obj)
        pyd = Path(scratch) / "obj" / MODULE
        subprocess.run([gxx, "-shared", "-s", "-Wl,--no-insert-timestamp", "-o", f"obj/{MODULE}", *objects,
                        f"-L{py_libs}", f"-lpython{PY_ABI[0]}{PY_ABI[1]}",
                        "-static-libgcc", "-static-libstdc++", "-pthread", "-static"],
                       cwd=scratch, check=True, timeout=300)
        data = pyd.read_bytes()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    manifest = {
        "source_commit": source_commit,
        "file": MODULE,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "toolchain": TOOLCHAIN,
        "python_abi": f"cp{PY_ABI[0]}{PY_ABI[1]}-win_amd64",
        "pybind11": pybind11.__version__,
    }
    encoded = json.dumps(manifest, indent=2) + "\n"
    if args.package:
        args.package.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(args.package, "w") as archive:
            archive.writestr(ZipInfo(MODULE), data, compress_type=ZIP_DEFLATED)
            archive.writestr(ZipInfo("manifest.json"), encoded, compress_type=ZIP_DEFLATED)
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
