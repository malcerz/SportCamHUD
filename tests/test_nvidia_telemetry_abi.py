"""ABI guard: Python TelemFrameState must match native/d3d11_nvenc_modern/include/telem_nvenc_api.h.

A 648-byte Python struct against the 656-byte DLL struct made telem_nvenc_set_telemetry read
count * 8 bytes past the array (access violation for ~55k states, silent field skew before that).
"""
import ctypes
import re
from pathlib import Path
from types import SimpleNamespace

from src.ffmpeg.nvidia_config import (
    TELEM_FRAME_STATE_LEGACY_SIZE,
    TelemFrameState,
    telemetry_array_for_dll,
)

HEADER = Path(__file__).resolve().parents[1] / "native" / "d3d11_nvenc_modern" / "include" / "telem_nvenc_api.h"

_C_SIZES = {"uint32_t": 4, "int32_t": 4, "float": 4, "double": 8}


def _header_frame_state_size(header=HEADER) -> int:
    text = header.read_text(encoding="utf-8", errors="replace")
    body = re.search(r"typedef struct TelemFrameState \{(.*?)\} TelemFrameState;", text, re.S).group(1)
    body = re.sub(r"//[^\n]*", "", body)
    total = 0
    for decl in re.findall(r"([A-Za-z0-9_]+)\s+([A-Za-z0-9_]+)(?:\[(\d+)\])?\s*;", body):
        ctype, _name, count = decl
        total += (1 if ctype == "char" else _C_SIZES[ctype]) * int(count or 1)
    return total  # #pragma pack(push, 1)


def test_frame_state_matches_native_header():
    assert ctypes.sizeof(TelemFrameState) == _header_frame_state_size() == 656

SRC_HEADER = Path(__file__).resolve().parents[1] / "src" / "native" / "nvidia" / "d3d11_nvenc_pipeline" / "include" / "telem_nvenc_api.h"
PASCAL_HEADER = Path(__file__).resolve().parents[1] / "native" / "d3d11_nvenc_pipeline" / "include" / "telem_nvenc_api.h"


def test_production_build_source_header_matches_python_abi():
    """tools/build_nvidia_native.py compiles src/native/nvidia/...: its TelemFrameState must be the 656-byte layout
    Python uploads to telem_nvenc_native.dll (a 648-byte build desynchronised every state after the first)."""
    assert _header_frame_state_size(SRC_HEADER) == ctypes.sizeof(TelemFrameState) == 656


def test_pascal_source_header_stays_648_bytes():
    """native/d3d11_nvenc_pipeline builds telem_nvenc_p400.dll: TelemFrameState must remain 648 bytes."""
    assert _header_frame_state_size(PASCAL_HEADER) == TELEM_FRAME_STATE_LEGACY_SIZE == 648



def test_frame_state_tail_fields():
    names = [f[0] for f in TelemFrameState._fields_]
    assert names[-2:] == ["fit_temperature_c", "has_fit_temperature"]
    assert TelemFrameState.has_fit_temperature.offset + 4 == ctypes.sizeof(TelemFrameState)


def test_modern_dll_gets_array_unchanged():
    states = (TelemFrameState * 3)()
    dll = SimpleNamespace(_target_path=r"C:\x\runtime\nvidia\bin\telem_nvenc_native.dll")
    assert telemetry_array_for_dll(dll, states, 3) is states


def test_pascal_dll_gets_648_byte_stride():
    n = 5
    states = (TelemFrameState * n)()
    for i in range(n):
        states[i].frame_index = i + 1
        states[i].speed_kmh = 10.0 + i
        states[i].lean_str = b"lean%d" % i
        states[i].has_fit_temperature = 1
    dll = SimpleNamespace(_target_path=r"C:\x\runtime\nvidia\bin\telem_nvenc_p400_cull.dll")
    legacy = telemetry_array_for_dll(dll, states, n)
    assert ctypes.sizeof(legacy) == n * TELEM_FRAME_STATE_LEGACY_SIZE
    raw = bytes(legacy)
    for i in range(n):
        rec = raw[i * 648:(i + 1) * 648]
        assert int.from_bytes(rec[0:4], "little") == i + 1
        assert rec[TelemFrameState.lean_str.offset:TelemFrameState.lean_str.offset + 5] == b"lean%d" % i
