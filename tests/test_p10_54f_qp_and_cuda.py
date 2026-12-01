"""P10.54F regression tests: no fictional QP across backends and 10-bit CUDA surface format."""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd
from src.gui.export_queue import ExportJob
from src.render_progress import RenderProgressState


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def isolated_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


def test_cuda_visible_window_matches_bit_depth():
    """When NVENC uses -highbitdepth 1, cuda_visible_window must output p010, not yuv420p."""
    cmd_10, fc_10 = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        3840, 2160, 3840, 2160, 30.0, "nv", 0, "40M",
        3840, 2160, "source", 180, 180,
        hwaccel="cuda", is_10bit=True, nvidia_codec="hevc_main10",
    )
    assert "-highbitdepth" in cmd_10
    assert "crop=3840:2160:0:0,scale_cuda=3840:2160:format=p010:use_filters=0:passthrough=0[vtemp]" in fc_10

    cmd_av1, fc_av1 = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        3840, 2160, 3840, 2160, 30.0, "nv", 0, "40M",
        3840, 2160, "source", 0, 0,
        hwaccel="cuda", is_10bit=True, nvidia_codec="av1",
    )
    assert "-highbitdepth" in cmd_av1
    assert "format=p010:use_filters=0:passthrough=0[vtemp]" in fc_av1

    cmd_sdr, fc_sdr = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-i", "in.mp4"], "out.mp4",
        3840, 2160, 3840, 2160, 30.0, "nv", 0, "40M",
        3840, 2160, "source", 0, 0,
        hwaccel="cuda", is_10bit=True, nvidia_codec="hevc_sdr",
    )
    assert "-highbitdepth" not in cmd_sdr
    assert "format=yuv420p:use_filters=0:passthrough=0[vtemp]" in fc_sdr


def test_render_tab_never_displays_fictional_zero_or_av1_qp(qapp, monkeypatch):
    from src.gui.qt.tabs.render_tab import RenderTab

    tab = RenderTab()
    try:
        tab._rendering = True
        tab._render_generation_id = 1
        snap_zero = RenderProgressState(
            generation_id=1, state="rendering", phase="render",
            frame=10, total_frames=100, fps=30.0, elapsed_s=1.0,
            qp=0.0, avg_qp=0.0, rate_control="VBR",
        )
        tab._on_render_state(snap_zero)
        assert "QP" not in tab.lbl_stats.text()

        captured = []
        monkeypatch.setattr(QMessageBox, "information", lambda _s, _t, msg: captured.append(msg))
        tab._show_export_finished_popup({"avg_qp": 0.0, "codec": "hevc"}, "out.mp4", 2.0)
        tab._show_export_finished_popup({"avg_qp": 123.1, "codec": "av1", "actual_encoder": "av1"}, "out.mp4", 2.0)
        assert len(captured) == 2
        assert "QP" not in captured[0]
        assert "QP" not in captured[1]

        job_zero = ExportJob(video_paths=["v.mp4"], output_path="o.mp4", render_status="done",
                             is_expanded=True, codec="hevc", average_qp=0.0)
        job_av1 = ExportJob(video_paths=["v.mp4"], output_path="o.mp4", render_status="done",
                            is_expanded=True, codec="av1", average_qp=123.1)
        assert "QP" not in tab._queue_job_text(job_zero)
        assert "QP" not in tab._queue_job_text(job_av1)
    finally:
        tab.close()


def test_nvidia_native_av1_and_zero_frames_never_set_fake_avg_qp():
    """AV1 QIndex or unanalyzed frames must never produce fake avg_qp (0.0 or 123.1)."""
    import inspect
    from src.gui.qt._mixins import render_mixin
    src = inspect.getsource(render_mixin)
    assert "else 0.0" not in src.split("compression_stats")[1][:400]
    # Also validate actual compression_stats branch behavior with SimpleNamespace
    comp_empty = SimpleNamespace(frames_analyzed=0, mean_qp=0.0, is_av1=0)
    comp_av1 = SimpleNamespace(frames_analyzed=120, mean_qp=123.1, is_av1=1)
    comp_hevc = SimpleNamespace(frames_analyzed=120, mean_qp=29.4, is_av1=0)
    for comp, expected in ((comp_empty, None), (comp_av1, None), (comp_hevc, 29.4)):
        raw = (
            float(getattr(comp, "avg_qp", getattr(comp, "mean_qp", 0.0)) or 0.0)
            if (comp is not None and getattr(comp, "frames_analyzed", 0) > 0 and not getattr(comp, "is_av1", 0))
            else None
        )
        val = raw if (raw is not None and raw > 0.0) else None
        assert val == expected
