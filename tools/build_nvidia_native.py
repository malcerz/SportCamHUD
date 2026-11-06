"""Build only the local production NVIDIA DLL; never use another checkout."""
from pathlib import Path
import argparse
import hashlib
import shutil
import subprocess
import json

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "runtime/nvidia/bin/telem_nvenc_native.dll")
    args = parser.parse_args()
    compiler = shutil.which("clang++")
    if not compiler:
        raise RuntimeError("clang++ is required")
    src = ROOT / "src/native/nvidia/d3d11_nvenc_pipeline"
    build = ROOT / "build/nvidia_hud_p0"
    build.mkdir(parents=True, exist_ok=True)
    sources = [src / "src/telem_nvenc_native.cpp", src / "src/d3d11_nvenc_pipeline.cpp",
               *sorted((src / "src/indicators").glob("*.cpp"))]
    objects = []
    for source in sources:
        obj = build / (source.stem + ".o")
        subprocess.run([compiler, "-c", "-O2", "-msse4.1", "-std=c++17", "-DTELEM_NVENC_BUILD_DLL", "-DTELEM_NVENC_ENABLE_ROUTE_CULL=1",
                        *["-I" + str(src / p) for p in ("include", "src", "src/indicators")],
                        str(source), "-o", str(obj)], check=True)
        objects.append(str(obj))
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = build / "telem_nvenc_native.dll"
    libs = ["d3d11", "dxgi", "dxguid", "uuid", "d2d1", "dwrite", "mfplat", "mfreadwrite",
            "mfuuid", "ole32", "psapi", "windowscodecs", "gdi32"]
    subprocess.run([compiler, "-shared", "-o", str(temporary), *objects,
                    *["-l" + lib for lib in libs], "-static-libgcc", "-static-libstdc++",
                    "-pthread", "-static"], check=True)
    if temporary.resolve() != output:
        shutil.copy2(temporary, output)
    manifest = dict(output=str(output), sha256=hashlib.sha256(output.read_bytes()).hexdigest(),
                    compiler=compiler, sources={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                                for p in sources})
    (build / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
