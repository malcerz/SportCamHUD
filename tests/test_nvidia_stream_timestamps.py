"""P10.56G: NVIDIA Native additive NUT timestamp stream ABI and routing tests."""
from __future__ import annotations

import ctypes
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ffmpeg import nvidia_config as nc

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "src/native/nvidia/d3d11_nvenc_pipeline/include/telem_nvenc_api.h"


def test_stream_config_struct_abi():
    assert ctypes.sizeof(nc.TelemNvStreamConfig) == 32
    text = HEADER.read_text(encoding="utf-8")
    m = re.search(r"typedef struct TelemNvStreamConfig\s*\{(.*?)\}\s*TelemNvStreamConfig;", text, re.S)
    assert m, "TelemNvStreamConfig not found in telem_nvenc_api.h"
    header_fields = [line.split("//", 1)[0].split()[-1].split("[")[0].rstrip(";")
                     for line in m.group(1).splitlines()
                     if line.split("//", 1)[0].strip()]
    assert header_fields == [name for name, _ in nc.TelemNvStreamConfig._fields_]


def test_stream_caps_fail_closed_for_legacy_modern_dll():
    legacy_modern = SimpleNamespace()
    with pytest.raises(nc.NvidiaStreamTimestampUnsupported):
        nc.resolve_native_stream_transport(
            legacy_modern,
            Path("runtime/nvidia/bin/telem_nvenc_native.dll"),
            {"codec": 0, "preset_p1_to_p7": 5},
        )


def test_stream_caps_allows_pascal_dll_legacy_path():
    pascal = SimpleNamespace()
    use_nut, caps = nc.resolve_native_stream_transport(
        pascal,
        Path("runtime/nvidia/bin/telem_nvenc_p400.dll"),
        {"codec": 0, "preset_p1_to_p7": 5},
    )
    assert use_nut is False
    assert caps == 0


def test_stream_caps_enables_nut_when_supported():
    modern = SimpleNamespace(telem_nvenc_get_stream_caps=lambda: nc.NV_STREAM_CAP_NUT_TIMESTAMPS)
    use_nut, caps = nc.resolve_native_stream_transport(
        modern,
        Path("runtime/nvidia/bin/telem_nvenc_native.dll"),
        {"codec": 0, "preset_p1_to_p7": 5},
    )
    assert use_nut is True
    assert caps == nc.NV_STREAM_CAP_NUT_TIMESTAMPS


def test_live_dll_stream_caps_and_config_validation():
    dll_path = ROOT / "runtime/nvidia/bin/telem_nvenc_native.dll"
    if not dll_path.is_file():
        pytest.skip(f"Missing {dll_path}")
    dll = nc.load_native_pipeline(dll_path)
    if nc.native_stream_caps(dll) == 0:
        pytest.skip("Loaded DLL predates P10.56G stream caps")
    assert nc.native_stream_caps(dll) & nc.NV_STREAM_CAP_NUT_TIMESTAMPS
    handle = dll.telem_nvenc_create()
    assert handle
    try:
        bad_size = nc.TelemNvStreamConfig(struct_size=8, mode=nc.NV_STREAM_MODE_NUT, write_header=1)
        assert dll.telem_nvenc_set_stream_config(handle, ctypes.byref(bad_size)) == 0
        bad_mode = nc.TelemNvStreamConfig(struct_size=32, mode=99, write_header=1)
        assert dll.telem_nvenc_set_stream_config(handle, ctypes.byref(bad_mode)) == 0
        bad_res = nc.TelemNvStreamConfig(struct_size=32, mode=nc.NV_STREAM_MODE_NUT, write_header=1)
        bad_res.reserved[0] = 1
        assert dll.telem_nvenc_set_stream_config(handle, ctypes.byref(bad_res)) == 0

        ok_cfg = nc.TelemNvStreamConfig(struct_size=32, mode=nc.NV_STREAM_MODE_NUT, write_header=1, pts_offset=60)
        assert dll.telem_nvenc_set_stream_config(handle, ctypes.byref(ok_cfg)) == 1
    finally:
        dll.telem_nvenc_destroy(handle)
