"""Build runtime/generic/bin/sc_h_trackup_rotate.dll (P2.E): bit-exact Pillow AFFINE+BICUBIC rotation of the
Track-Up map (scalar + AVX2 kernels, CPU-feature dispatch).  No dependencies besides the MSVC runtime.

Usage: python tools/build_generic_trackup.py
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_generic_d3d11 import find_vcvars, run_vc  # noqa: E402

SRC = ROOT / "src" / "native" / "generic" / "trackup_rotate"
OBJ = ROOT / "build" / "generic_trackup"
OUT = ROOT / "runtime" / "generic" / "bin" / "sc_h_trackup_rotate.dll"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--build-dir", type=Path, default=OBJ)
    args = parser.parse_args()
    out = args.output.resolve()
    obj = args.build_dir.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    obj.mkdir(parents=True, exist_ok=True)
    vcvars = find_vcvars()
    cmd = (f'cd /d "{obj}" && cl /nologo /O2 /W3 /EHsc /MD /c "{SRC / "sc_h_trackup_rotate.cpp"}" && '
           f'cl /nologo /O2 /W3 /EHsc /MD /arch:AVX2 /c "{SRC / "sc_h_trackup_rotate_avx2.cpp"}" && '
           f'link /NOLOGO /DLL /OUT:"{out}" /IMPLIB:"{obj / "sc_h_trackup_rotate.lib"}" sc_h_trackup_rotate.obj sc_h_trackup_rotate_avx2.obj')
    res = run_vc(vcvars, cmd)
    print(res.stdout[-800:])
    if res.returncode != 0 or not out.exists():
        print(res.stderr[-800:])
        return 1
    print(f"Build successful: {out} sha256={hashlib.sha256(out.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
