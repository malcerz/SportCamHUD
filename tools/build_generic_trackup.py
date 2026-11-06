"""Build runtime/generic/bin/telem_trackup_rotate.dll (P2.E): bit-exact Pillow AFFINE+BICUBIC rotation of the
Track-Up map (scalar + AVX2 kernels, CPU-feature dispatch).  No dependencies besides the MSVC runtime.

Usage: python tools/build_generic_trackup.py
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_generic_d3d11 import find_vcvars, run_vc  # noqa: E402

SRC = ROOT / "src" / "native" / "generic" / "trackup_rotate"
OBJ = ROOT / "build" / "generic_trackup"
OUT = ROOT / "runtime" / "generic" / "bin" / "telem_trackup_rotate.dll"


def main() -> int:
    OBJ.mkdir(parents=True, exist_ok=True)
    vcvars = find_vcvars()
    cmd = (f'cd /d "{OBJ}" && cl /nologo /O2 /W3 /EHsc /MD /c "{SRC / "trackup_rotate.cpp"}" && '
           f'cl /nologo /O2 /W3 /EHsc /MD /arch:AVX2 /c "{SRC / "trackup_rotate_avx2.cpp"}" && '
           f'link /NOLOGO /DLL /OUT:"{OUT}" /IMPLIB:"{OBJ / "telem_trackup_rotate.lib"}" trackup_rotate.obj trackup_rotate_avx2.obj')
    res = run_vc(vcvars, cmd)
    print(res.stdout[-800:])
    if res.returncode != 0 or not OUT.exists():
        print(res.stderr[-800:])
        return 1
    print(f"Build successful: {OUT} sha256={hashlib.sha256(OUT.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
