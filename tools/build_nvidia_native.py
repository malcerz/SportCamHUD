"""Build the production NVIDIA DLL with the pinned WinLibs toolchain."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("src/native/nvidia/d3d11_nvenc_pipeline")
DLL = "telem_nvenc_native.dll"
TOOLCHAIN = "WinLibs 14.2.0posix-19.1.1-12.0.0-ucrt-r2 x86_64"
SDK = "13.1"
SDK_SHA256 = "0927c95e3ece8a0b70085c7aec7d7695f7f9e2c242dee0f03be30fcb6274a9ba"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "runtime/nvidia/bin" / DLL)
    parser.add_argument("--package", type=Path, help="ZIP containing DLL and SHA-256 manifest")
    args = parser.parse_args()
    if not (compiler := shutil.which("clang++")):
        raise RuntimeError(f"{TOOLCHAIN} must be on PATH")
    compiler = Path(compiler)
    version = subprocess.check_output([compiler, "--version"], text=True)
    gcc = subprocess.check_output([compiler.with_name("gcc.exe"), "--version"], text=True)
    if ("(built by Brecht Sanders, r2) clang version 19.1.1\n" not in version
            or "Target: x86_64-w64-windows-gnu" not in version
            or "Thread model: posix" not in version
            or "MinGW-W64 x86_64-ucrt-posix-seh, built by Brecht Sanders, r2) 14.2.0" not in gcc):
        raise RuntimeError(f"Expected {TOOLCHAIN}, got:\n{version}\n{gcc}")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    if git("status", "--porcelain", "--untracked-files=all", "--", SOURCE.as_posix()):
        raise RuntimeError("Commit changes to the NVIDIA native sources before building")
    source_commit = git("log", "-1", "--format=%H", "--", SOURCE.as_posix())
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise RuntimeError("NVIDIA native source commit unavailable")
    header = ROOT / SOURCE / "include/nvEncodeAPI.h"
    if hashlib.sha256(header.read_bytes()).hexdigest() != SDK_SHA256:
        raise RuntimeError(f"Expected the vendored NVENC SDK {SDK} header")
    sources = [SOURCE / "src/telem_nvenc_native.cpp", SOURCE / "src/d3d11_nvenc_pipeline.cpp",
               *sorted(p.relative_to(ROOT) for p in (ROOT / SOURCE / "src/indicators").glob("*.cpp"))]
    libs = ["d3d11", "dxgi", "dxguid", "uuid", "d2d1", "dwrite", "mfplat", "mfreadwrite",
            "mfuuid", "ole32", "psapi", "windowscodecs", "gdi32"]
    output = args.output.resolve()
    with tempfile.TemporaryDirectory(prefix="telem-nvenc-build-") as tmp:
        objects = []
        for source in sources:
            obj = Path(tmp) / (source.stem + ".o")
            subprocess.run([compiler, "-c", "-O2", "-msse4.1", "-std=c++17", "-DTELEM_NVENC_BUILD_DLL",
                            "-DTELEM_NVENC_ENABLE_ROUTE_CULL=1",
                            *["-I" + (SOURCE / p).as_posix() for p in ("include", "src", "src/indicators")],
                            source.as_posix(), "-o", obj], cwd=ROOT, check=True, timeout=180)
            objects.append(obj)
        dll = Path(tmp) / DLL
        subprocess.run([compiler, "-shared", "-Wl,--no-insert-timestamp,--image-base,0x180000000",
                        "-o", dll, *objects,
                        *["-l" + lib for lib in libs], "-static-libgcc", "-static-libstdc++",
                        "-pthread", "-static"], cwd=ROOT, check=True, timeout=180)
        data = dll.read_bytes()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
    manifest = {
        "source_commit": source_commit,
        "file": DLL,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "toolchain": TOOLCHAIN,
        "nvenc_sdk": SDK,
        "nvenc_header_sha256": SDK_SHA256,
    }
    encoded = json.dumps(manifest, indent=2) + "\n"
    if args.package:
        args.package.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(args.package, "w") as archive:
            archive.writestr(ZipInfo(DLL), data, compress_type=ZIP_DEFLATED)
            archive.writestr(ZipInfo("manifest.json"), encoded, compress_type=ZIP_DEFLATED)
    print(encoded, end="")


if __name__ == "__main__":
    main()
