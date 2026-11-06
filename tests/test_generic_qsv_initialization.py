"""Tests for Generic D3D11 QSV initialization and surface validation."""
import pytest
from src.ffmpeg.generic_d3d11 import enumerate_adapters, probe_encoder


def _get_intel_adapter():
    try:
        adapters = enumerate_adapters()
    except Exception as exc:
        pytest.skip(f"Generic D3D11 runtime unavailable: {exc}")
    for a in adapters:
        if a.vendor_id == 0x8086:
            return a
    pytest.skip("No Intel GPU adapter found on this system")


def test_qsv_720p_nv12_initialization():
    adapter = _get_intel_adapter()
    res = probe_encoder(adapter.index, "hevc_qsv", 1280, 720, False, 5000)
    assert res["status"] == 0, f"QSV 720p NV12 probe failed: {res.get('message')}"
    assert res["opened"] == 1
    assert res["packets"] == 8
    assert res["hw_frames_input"] == 1
    assert res["sps_found"] == 1
    assert res["sps_profile_idc"] == 1
    assert res["sps_bit_depth_luma"] == 8
    assert res["sps_bit_depth_chroma"] == 8


def test_qsv_4k_nv12_initialization():
    adapter = _get_intel_adapter()
    res = probe_encoder(adapter.index, "hevc_qsv", 3840, 2160, False, 40000)
    assert res["status"] == 0, f"QSV 4K NV12 probe failed: {res.get('message')}"
    assert res["opened"] == 1
    assert res["packets"] == 8
    assert res["hw_frames_input"] == 1
    assert res["sps_found"] == 1
    assert res["sps_profile_idc"] == 1
    assert res["sps_bit_depth_luma"] == 8
    assert res["sps_bit_depth_chroma"] == 8


def test_qsv_4k_p010_main10_initialization():
    adapter = _get_intel_adapter()
    res = probe_encoder(adapter.index, "hevc_qsv", 3840, 2160, True, 40000)
    assert res["status"] == 0, f"QSV 4K P010 probe failed: {res.get('message')}"
    assert res["opened"] == 1
    assert res["packets"] == 8
    assert res["hw_frames_input"] == 1
    assert res["sps_found"] == 1
    assert res["sps_profile_idc"] == 2
    assert res["sps_bit_depth_luma"] == 10
    assert res["sps_bit_depth_chroma"] == 10


def test_qsv_adapter_luid_consistency():
    adapter = _get_intel_adapter()
    assert adapter.luid is not None
    assert len(adapter.luid) > 0
    assert adapter.vendor_id == 0x8086
