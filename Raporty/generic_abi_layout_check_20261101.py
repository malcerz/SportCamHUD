"""Compare the C header's struct layout (compiled by clang) with the ctypes mirrors used by Python.

Every struct of telem_d3d11_generic.h is checked: sizeof and the offset of every field.  Run from the repo root:
    python Raporty/generic_abi_layout_check_20261101.py
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from src.ffmpeg import generic_d3d11 as tg  # noqa: E402

STRUCTS = ["TgAdapterInfo", "TgEncoderProbe", "TgPipelineConfig", "TgRect", "TgPipelineStats",
           "TgPreviewConfig", "TgPreviewFrame", "TgPreviewStats"]


def main() -> int:
    lines = ['#include <stdio.h>', '#include <stddef.h>', '#include "telem_d3d11_generic.h"', 'int main(void){']
    for s in STRUCTS:
        lines.append(f'printf("{s} size %zu\\n", sizeof({s}));')
        for name, _ in getattr(tg, s)._fields_:
            lines.append(f'printf("{s}.{name} %zu\\n", offsetof({s}, {name}));')
    lines.append('return 0;}')
    with tempfile.TemporaryDirectory() as td:
        src, exe = Path(td) / "abi.c", Path(td) / "abi.exe"
        src.write_text("\n".join(lines), encoding="ascii")
        subprocess.run(["clang", "-O0", "-I", str(REPO / "src/native/generic/d3d11_generic"), str(src), "-o", str(exe)],
                       check=True, capture_output=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout
    c = dict(line.rsplit(" ", 1) for line in out.splitlines())
    bad = 0
    total = 0
    for s in STRUCTS:
        cls = getattr(tg, s)
        total += 1
        if int(c[f"{s} size"]) != ctypes.sizeof(cls):
            print(f"FAIL {s}: C sizeof {c[f'{s} size']} vs ctypes {ctypes.sizeof(cls)}")
            bad += 1
        for name, _ in cls._fields_:
            total += 1
            if int(c[f"{s}.{name}"]) != getattr(cls, name).offset:
                print(f"FAIL {s}.{name}: C offset {c[f'{s}.{name}']} vs ctypes {getattr(cls, name).offset}")
                bad += 1
    print(f"ABI layout: {total - bad}/{total} checks match ({len(STRUCTS)} structs)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
