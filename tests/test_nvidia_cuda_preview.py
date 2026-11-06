"""Unit and integration tests for NVIDIA CUDA Export Preview Tap and Codec Selection UI."""

from __future__ import annotations

import os
import socket
import time
import pytest
import numpy as np
from PySide6.QtWidgets import QApplication, QComboBox

from src.ffmpeg.nvidia_cuda_preview import NvidiaCUDAPreviewServer
from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd
from src.gui.qt.tabs.render_tab import RenderTab
from src.ffmpeg.backend_capabilities import BackendCapabilities


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_nvidia_cuda_preview_server_lifecycle():
    delivered = []
    server = NvidiaCUDAPreviewServer(
        on_frame=lambda raw, w, h: delivered.append((raw, w, h)),
        width=16,
        height=8,
        target_fps=2.0,
        rotation=0,
        enabled=True,
    )
    assert server.port > 0
    assert server.is_enabled()
    stats = server.stats()
    assert stats["backend"] == "nvidia_cuda_preview"
    assert stats["updates"] == 0
    assert stats["dropped"] == 0

    # Connect client and send 1 frame
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client.connect(("127.0.0.1", server.port))
    frame_data = bytes([i % 256 for i in range(16 * 8 * 4)])
    client.sendall(frame_data)
    time.sleep(0.1)

    assert len(delivered) == 1
    assert delivered[0][0] == frame_data
    assert delivered[0][1:] == (16, 8)

    # Disable preview and send another frame
    server.set_enabled(False)
    assert not server.is_enabled()
    client.sendall(frame_data)
    time.sleep(0.1)

    # Frame should be drained/dropped, not delivered
    assert len(delivered) == 1
    stats = server.stats()
    assert stats["updates"] == 1
    assert stats["dropped"] == 1

    # Re-enable preview
    server.set_enabled(True)
    assert server.is_enabled()
    client.sendall(frame_data)
    time.sleep(0.1)

    assert len(delivered) == 2
    stats = server.stats()
    assert stats["updates"] == 2

    client.close()
    server.close()
    assert not server.is_enabled()
    assert not server._thread.is_alive()


def test_nvidia_cuda_preview_server_rotation_180():
    delivered = []
    server = NvidiaCUDAPreviewServer(
        on_frame=lambda raw, w, h: delivered.append((raw, w, h)),
        width=4,
        height=2,
        target_fps=2.0,
        rotation=180,
        enabled=True,
    )

    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client.connect(("127.0.0.1", server.port))

    # Create top-left marked image (BGRA: top-left pixel = [10, 20, 30, 255])
    raw_img = np.zeros((2, 4, 4), dtype=np.uint8)
    raw_img[0, 0] = [10, 20, 30, 255]
    client.sendall(raw_img.tobytes())
    time.sleep(0.1)

    assert len(delivered) == 1
    out_img = np.frombuffer(delivered[0][0], dtype=np.uint8).reshape((2, 4, 4))
    # After 180-deg flip, top-left pixel must be at bottom-right [1, 3]
    np.testing.assert_array_equal(out_img[1, 3], [10, 20, 30, 255])
    np.testing.assert_array_equal(out_img[0, 0], [0, 0, 0, 0])

    client.close()
    server.close()


def test_command_builder_nvidia_preview_command_generation():
    # Without preview
    cmd_no_prev, fc_no_prev = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        1920, 1080, 1920, 1080, 30.0, "nv", 0, "40M",
        1920, 1080, "source", 0, 0,
        hwaccel="cuda", is_10bit=True, nvidia_codec="hevc_main10",
        nvidia_preview_port=None,
    )
    assert "split=2" not in fc_no_prev
    assert "tcp://" not in " ".join(cmd_no_prev)
    assert "shortest=1" in fc_no_prev

    # With preview
    cmd_prev, fc_prev = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        1920, 1080, 1920, 1080, 30.0, "nv", 0, "40M",
        1920, 1080, "source", 0, 0,
        hwaccel="cuda", is_10bit=True, nvidia_codec="hevc_main10",
        nvidia_preview_port=64000, nvidia_preview_fps=2.0,
        nvidia_preview_w=960, nvidia_preview_h=540,
    )
    assert "split=2[venc][vprev_in]" in fc_prev
    assert "scale_cuda=960:540:format=nv12,hwdownload,format=nv12,format=bgra[vprev]" in fc_prev
    assert "tcp://127.0.0.1:64000" in cmd_prev
    assert "-pix_fmt" in cmd_prev
    assert "bgra" in cmd_prev
    # Main output must map [venc]
    idx_venc = cmd_prev.index("-map")
    assert cmd_prev[idx_venc + 1] == "[venc]"


def test_command_builder_nvidia_codec_sdr_vs_hdr_bit_depth():
    # Main10 HDR
    cmd_hdr, _ = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        1920, 1080, 1920, 1080, 30.0, "nv", 0, "40M",
        1920, 1080, "source", 0, 0,
        hwaccel="cuda", is_10bit=True, nvidia_codec="hevc_main10",
    )
    assert "-highbitdepth" in cmd_hdr
    assert "-color_primaries" in cmd_hdr
    assert "bt2020" in cmd_hdr

    # HEVC SDR
    cmd_sdr, _ = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        1920, 1080, 1920, 1080, 30.0, "nv", 0, "40M",
        1920, 1080, "source", 0, 0,
        hwaccel="cuda", is_10bit=True, nvidia_codec="hevc_sdr",
    )
    assert "-highbitdepth" not in cmd_sdr
    assert "bt2020" not in cmd_sdr

    # H.264 SDR
    cmd_h264, _ = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        1920, 1080, 1920, 1080, 30.0, "nv", 0, "40M",
        1920, 1080, "source", 0, 0,
        hwaccel="cuda", is_10bit=True, nvidia_codec="h264",
    )
    assert "h264_nvenc" in cmd_h264
    assert "-highbitdepth" not in cmd_h264


def test_render_tab_nvidia_codec_dropdown_and_backward_compatibility(qapp, monkeypatch):
    mock_caps = BackendCapabilities(
        nvidia_available=True,
        nvidia_reason="Available",
        nvidia_h264_nvenc=True,
        nvidia_hevc_nvenc=True,
        nvidia_av1_nvenc=False,
    )
    monkeypatch.setattr("src.ffmpeg.backend_capabilities.query_backend_capabilities", lambda *a, **k: mock_caps)

    tab = RenderTab()
    assert isinstance(tab.cmb_nvidia_codec, QComboBox)

    # Check populated items
    data_items = [tab.cmb_nvidia_codec.itemData(i) for i in range(tab.cmb_nvidia_codec.count())]
    assert "hevc_main10" in data_items
    assert "h264" in data_items
    assert "hevc_sdr" in data_items
    assert "av1" not in data_items

    # Test backward compatibility: old preset with "HEVC"
    tab._populate_nvidia_codecs(preserve_selection=False, requested_codec="HEVC")
    assert tab.cmb_nvidia_codec.currentData() == "hevc_main10"

    # Test backward compatibility: old preset with "H.264"
    tab._populate_nvidia_codecs(preserve_selection=False, requested_codec="H.264")
    assert tab.cmb_nvidia_codec.currentData() == "h264"

    # Test backward compatibility: old preset with "H.265"
    tab._populate_nvidia_codecs(preserve_selection=False, requested_codec="H.265")
    assert tab.cmb_nvidia_codec.currentData() == "hevc_main10"


def test_command_builder_nvidia_scale_cuda_always_has_explicit_dimensions():
    """Regression: scale_cuda=format=yuv420p (no W:H) silently produces all-zero output
    on p010le (10-bit CUDA surfaces) due to an NPP bug.  The command builder must always
    emit 'scale_cuda=W:H:format=...' — even when source and render resolution are identical.
    See RAPORT_NVIDIA_4K_GREEN_PREVIEW_FIX.md for full analysis.
    """
    import re

    bad_pattern = re.compile(r"\bscale_cuda=format=")

    # (render_w, render_h, resolution_name) triples:
    # "source" → target_res=None → no-resize path (previously broken for 4K/1080p)
    # "720p"   → target_res=(1280,720) → resize path (always worked)
    test_cases = [
        (3840, 2160, "source", "4K source-resolution (no resize)"),
        (1920, 1080, "source", "1080p source-resolution (no resize)"),
        (1280, 720, "720p", "720p with explicit target_res"),
    ]

    for render_w, render_h, resolution_name, label in test_cases:
        _, fc = _build_stream_ffmpeg_cmd(
            "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
            render_w, render_h,          # canvas_w, canvas_h
            render_w, render_h,          # stream_w, stream_h
            29.97, "nv", 0, "40M",
            render_w, render_h,          # render_w, render_h
            resolution_name, 0, 0,
            hwaccel="cuda", is_10bit=True, nvidia_codec="hevc_main10",
            nvidia_preview_port=None,
        )
        assert not bad_pattern.search(fc), (
            f"[{label}] filter_complex contains 'scale_cuda=format=' without explicit "
            f"dimensions — this silently produces all-zero output on p010le surfaces!\n"
            f"filter_complex = {fc!r}"
        )
        assert "use_filters=0" in fc, (
            f"[{label}] base_filter scale_cuda must specify use_filters=0 to avoid generic filter "
            f"texture sampling failure when converting p010le to yuv420p at full resolution.\n"
            f"filter_complex = {fc!r}"
        )


def test_render_tab_auto_encoder_starts_nvidia_preview(qapp, monkeypatch):
    """When Encoder is 'auto' and resolves to NVIDIA, preview session must be created."""
    from src.ffmpeg.backend_capabilities import BackendCapabilities
    mock_caps = BackendCapabilities(
        nvidia_available=True,
        nvidia_reason="Available",
        nvidia_legacy_cuda=True,
        nvidia_native_d3d11=False,
        nvidia_h264_nvenc=True,
        nvidia_hevc_nvenc=True,
        nvidia_av1_nvenc=False,
    )
    monkeypatch.setattr("src.ffmpeg.backend_capabilities.query_backend_capabilities", lambda *a, **k: mock_caps)
    monkeypatch.setattr("src.ffmpeg.backend_capabilities.resolve_auto_backend", lambda *a, **k: "nv")
    monkeypatch.setattr("src.ffmpeg.detect_best_encoder", lambda *a, **k: "nv")

    tab = RenderTab()
    options = tab._build_options_from_gui()
    options["encoder"] = "auto"
    options["_gui_hud_preview_checkbox"] = True

    class DummyCtrl:
        layout = {"indicators": {}}
        video_path = "test.mp4"
        video_paths = ["test.mp4"]
        telemetry = None

    tab._controller = DummyCtrl()
    tab._start_render(options)

    assert getattr(tab, "_nvidia_cuda_preview_session", None) is not None
    assert options.get("_nvidia_cuda_preview_session") is tab._nvidia_cuda_preview_session
    assert tab._nvidia_cuda_preview_session.is_enabled() is True
    tab._stop_export_preview("test_done")
    assert getattr(tab, "_nvidia_cuda_preview_session", None) is None

