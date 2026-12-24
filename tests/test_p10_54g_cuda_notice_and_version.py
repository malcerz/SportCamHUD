"""P10.54G tests: CUDA 8-bit overlay precision notice in GUI and version 1.16 bump."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd
from src.version import APP_VERSION

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_app_version_is_consistent_and_not_older_than_1_16():
    major, minor = (int(p) for p in APP_VERSION.split(".")[:2])
    assert (major, minor) >= (1, 16)
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{APP_VERSION}"' in pyproject
    sfx_script = (REPO / "tools" / "build_sfx_exe.py").read_text(encoding="utf-8")
    assert f"SportCamHUD-{major}.{minor}." in sfx_script
    assert f'"{major}.{minor}.' in sfx_script


def test_cuda_main10_and_av1_still_composite_in_8bit_overlay_cuda():
    """Verify CUDA path composites in 8-bit yuv420p/yuva420p before output p010 conversion."""
    for codec in ("hevc_main10", "av1"):
        _cmd, fc = _build_stream_ffmpeg_cmd(
            "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
            3840, 2160, 3840, 2160, 30.0, "nv", 0, "40M",
            3840, 2160, "source", 0, 0,
            hwaccel="cuda", is_10bit=True, nvidia_codec=codec,
        )
        assert "format=yuv420p:use_filters=0[base]" in fc
        assert "format=yuva420p,hwupload_cuda" in fc
        assert "overlay_cuda" in fc
        assert "scale_cuda=3840:2160:format=p010:use_filters=0:passthrough=0[vtemp]" in fc


def test_render_tab_shows_cuda_8bit_notice_only_for_cuda_10bit_options(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))

    from src.ffmpeg import backend_capabilities as bc
    from src.gui.qt.tabs.render_tab import RenderTab

    fake_caps = bc.BackendCapabilities(
        amd_available=False,
        nvidia_available=True,
        intel_available=False,
        cpu_available=True,
        nvidia_gpu_present=True,
        nvidia_gpu_model="NVIDIA GeForce RTX 4070",
        nvidia_driver_present=True,
        nvidia_h264_nvenc=True,
        nvidia_hevc_nvenc=True,
        nvidia_av1_nvenc=True,
        nvidia_legacy_cuda=True,
        nvidia_native_d3d11=True,
        nvidia_native_h264=True,
        nvidia_native_hevc=True,
        nvidia_native_av1=True,
        nvidia_native_codecs=["H.264", "H.265", "AV1"],
        nvidia_codecs=["H.264", "H.265", "AV1"],
    )
    monkeypatch.setattr(bc, "query_backend_capabilities", lambda *a, **kw: fake_caps)

    expected_text = (
        "Kompozycja CUDA wykorzystuje 8-bitową precyzję. "
        "Aby zachować pełną głębię 10-bit, wybierz Native D3D11 lub Generic (HEVC)."
    )

    tab = RenderTab()
    try:
        idx_nv = tab.cmb_encoder.findText("nv")
        if idx_nv < 0:
            tab.cmb_encoder.addItem("nv", "nv")
            idx_nv = tab.cmb_encoder.findText("nv")
        tab.cmb_encoder.setCurrentIndex(idx_nv)

        idx_cuda = tab.cmb_nvidia_backend.findData("legacy_cuda")
        assert idx_cuda >= 0
        tab.cmb_nvidia_backend.setCurrentIndex(idx_cuda)

        for codec_10 in ("hevc_main10", "av1"):
            idx_c = tab.cmb_nvidia_codec.findData(codec_10)
            assert idx_c >= 0
            tab.cmb_nvidia_codec.setCurrentIndex(idx_c)
            assert tab.cmb_nvidia_backend.currentData() == "legacy_cuda"
            assert not tab.lbl_nvidia_cuda_10bit_info.isHidden()
            assert tab.lbl_nvidia_cuda_10bit_info.text() == expected_text

        for codec_8 in ("h264", "hevc_sdr"):
            idx_c = tab.cmb_nvidia_codec.findData(codec_8)
            assert idx_c >= 0
            tab.cmb_nvidia_codec.setCurrentIndex(idx_c)
            assert tab.lbl_nvidia_cuda_10bit_info.isHidden()

        idx_native = tab.cmb_nvidia_backend.findData("native_d3d11")
        assert idx_native >= 0
        tab.cmb_nvidia_backend.setCurrentIndex(idx_native)
        for codec_10 in ("hevc_main10", "av1"):
            idx_c = tab.cmb_nvidia_codec.findData(codec_10)
            assert idx_c >= 0
            tab.cmb_nvidia_codec.setCurrentIndex(idx_c)
            assert tab.lbl_nvidia_cuda_10bit_info.isHidden()
    finally:
        tab.close()
