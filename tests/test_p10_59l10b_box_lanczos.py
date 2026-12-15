"""Targeted tests for P10.59L10b box_lanczos scaler selection, env isolation, and ABI compatibility."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

import pytest

from src.ffmpeg import generic_d3d11 as tg
from src.ffmpeg import generic_d3d11_exporter as gx


def test_box_lanczos_policy_dimensions_and_gpu_gating(monkeypatch):
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("SC_H_GENERIC_ALLOW_BILINEAR_ADAPTIVE", raising=False)

    # 4K -> 480p (4.5x) on AMD gfx90c -> box_lanczos
    sc, det = gx.resolve_generic_scaler(3840, 2160, 854, 480, rotation=180, vendor_id=0x1002, device_id=0x15E7)
    assert sc == "box_lanczos"
    assert det["mode"] == "adaptive_box_lanczos"
    assert (det["prefilter_w"], det["prefilter_h"]) == (1920, 1080)
    assert det["post_prefilter_scale_x"] == pytest.approx(2.2482, abs=0.001)
    assert det["post_prefilter_scale_y"] == pytest.approx(2.25, abs=0.001)

    # Portrait 4K -> 480x854 (dimension-based, not hardcoded "480p" string)
    sc_port, det_port = gx.resolve_generic_scaler(2160, 3840, 480, 854, vendor_id=0x1002, device_id=0x15E7)
    assert sc_port == "box_lanczos"
    assert (det_port["prefilter_w"], det_port["prefilter_h"]) == (1080, 1920)

    # Rotated 90 deg 4K -> 480x854
    sc_rot, det_rot = gx.resolve_generic_scaler(3840, 2160, 480, 854, rotation=90, vendor_id=0x1002, device_id=0x15E7)
    assert sc_rot == "box_lanczos"
    assert (det_rot["eff_src_w"], det_rot["eff_src_h"]) == (2160, 3840)

    # 720p (3.0x), 1080p (2.0x), 1080p -> 480p (2.25x), 4K -> 4K (1.0x) must NOT auto-select box_lanczos
    assert gx.resolve_generic_scaler(3840, 2160, 1280, 720, vendor_id=0x1002, device_id=0x15E7)[0] == "lanczos"
    assert gx.resolve_generic_scaler(3840, 2160, 1920, 1080, vendor_id=0x1002, device_id=0x15E7)[0] == "lanczos"
    assert gx.resolve_generic_scaler(1920, 1080, 854, 480, vendor_id=0x1002, device_id=0x15E7)[0] == "lanczos"
    assert gx.resolve_generic_scaler(3840, 2160, 3840, 2160, vendor_id=0x1002, device_id=0x15E7)[0] == "unscaled"

    # Aspect mismatch where one axis has scale < 2.0 must keep lanczos (avoid upscaling post-prefilter)
    assert gx.resolve_generic_scaler(3840, 960, 2560, 240, vendor_id=0x1002, device_id=0x15E7)[0] == "lanczos"

    # Non-target GPUs keep lanczos
    for vid, did in [(0x10DE, 0x1CB3), (0x8086, 0x4690), (0x1002, 0x73FF)]:
        sc_other, det_other = gx.resolve_generic_scaler(3840, 2160, 854, 480, vendor_id=vid, device_id=did)
        assert sc_other == "lanczos"
        assert det_other["tested_amd_gfx90c"] is False


def test_box_lanczos_explicit_override_and_scoped_env_isolation(monkeypatch):
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_SCALER", raising=False)

    monkeypatch.setenv("SC_H_GENERIC_SCALER", "box_lanczos")
    sc, det = gx.resolve_generic_scaler(3840, 2160, 1280, 720, vendor_id=0x10DE, device_id=0x1CB3)
    assert sc == "box_lanczos"
    assert det["mode"] == "forced"

    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    with gx._scoped_generic_scaler_env("box_lanczos"):
        assert os.environ.get("SC_H_GENERIC_SCALER") == "box_lanczos"
        assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (True, "box_lanczos")

    assert "SC_H_GENERIC_SCALER" not in os.environ
    assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (False, None)

    with gx._scoped_generic_scaler_env("lanczos"):
        assert os.environ.get("SC_H_GENERIC_SCALER") == "lanczos"
        assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (True, "lanczos")

    assert "SC_H_GENERIC_SCALER" not in os.environ
    assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (False, None)


def test_generic_dll_abi_v2_exports_and_libav_check():
    lib = tg.load_generic_dll()
    assert tg.loaded_generic_abi() == 2
    assert lib.sc_h_generic_get_abi_version() == 2
    assert tg.color_caps_of(lib) == (
        tg.COLOR_CAP_SDR8_BT709 | tg.COLOR_CAP_HLG10_BT2020 | tg.COLOR_CAP_SDR10_BT709 | tg.COLOR_CAP_SIGNAL_FIELD
    )
    buf = ctypes.create_string_buffer(512)
    lib.sc_h_generic_verify_libav_abi.argtypes = [ctypes.c_char_p, ctypes.c_int]
    rc = lib.sc_h_generic_verify_libav_abi(buf, len(buf))
    assert rc == 0, buf.value.decode(errors="replace")
    loaded_path = Path(tg._module_path(tg.DLL_NAME)).resolve()
    assert loaded_path == (Path(__file__).resolve().parents[1] / "runtime" / "generic" / "bin" / tg.DLL_NAME).resolve()
