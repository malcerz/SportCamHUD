"""Regression tests for Export Lifecycle P1-A (resource cleanup on exception)
and P1-B (cancel race / second export prevention).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pytest
from PySide6.QtWidgets import QApplication

from src.gui.qt.signals import get_signals
from src.gui.qt.tabs.render_tab import RenderTab
from src.ffmpeg.amd_native_exporter import AMD_NATIVE_ABI_VERSION


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def prepared_hud():
    """Genuine prepared HUD model (production builder) at the export fps of these tests (30.0).

    export_amd_native_d3d11() refuses to start without one (HUDNotReady, P10.53+ contract, see
    test_amd_live_mux_audio_finalization.test_amd_refuses_export_without_prepared_hud_model);
    the cleanup paths below are behind that gate.  Requested first so it is torn down last;
    an injected exception must not keep its traceback (export frame -> mmapped columns) alive.
    """
    from tests.test_amd_direct_mp4_mux import _yield_prepared_hud
    yield from _yield_prepared_hud(30.0, 90)


@pytest.fixture()
def amd_real_hud():
    """AMD hardware and a prepared HUD model at the 29.97 fps of the real smoke exports."""
    from src.ffmpeg.backend_capabilities import validate_backend_available
    available, reason = validate_backend_available("amd")
    if not available:
        pytest.skip(f"AMD hardware required: {reason}")
    from tests.test_amd_direct_mp4_mux import _yield_prepared_hud
    yield from _yield_prepared_hud(29.97, 90)


@pytest.fixture()
def amd_fake_media(monkeypatch):
    """Fake 'in.mp4' platform for the mocked-DLL lifecycle tests (same mocks as test_amd_direct_mp4_mux).

    ETAP 5Z.3: HDR classification is fail-closed, so the colour probe reports confirmed SDR; named pipes,
    the container probe and the AAC feed are mocked so no OS pipe or real media is touched.
    """
    import ctypes
    from src.ffmpeg import hdr_color

    monkeypatch.setattr(hdr_color, "probe_video_color", lambda path, *a, **k: hdr_color.classify_stream(
        {"codec_name": "hevc", "pix_fmt": "yuv420p", "color_transfer": "bt709", "color_primaries": "bt709",
         "color_space": "bt709", "color_range": "tv", "width": 1920, "height": 1080,
         "avg_frame_rate": "30/1"}, str(path)))
    kernel = MagicMock()
    kernel.CreateNamedPipeW.return_value = 123
    kernel.ConnectNamedPipe.return_value = 1
    kernel.ReadFile.return_value = 0
    kernel.GetLastError.return_value = 109  # clean pipe EOF
    kernel.OpenProcess.return_value = 0
    monkeypatch.setattr(ctypes.windll, "kernel32", kernel)
    monkeypatch.setattr("src.ffmpeg.amd_native_exporter._probe_video_summary", lambda *args: {
        "streams": [{"codec_type": "video", "nb_frames": "30"}, {"codec_type": "audio"}]
    })
    monkeypatch.setattr("src.ffmpeg.live_mux_common.ffmpeg_supports_input_bsf", lambda *args: True)
    monkeypatch.setattr("src.ffmpeg.mp4_audio_feed.plan_aac_feed", lambda segments: MagicMock(has_audio=True))
    monkeypatch.setattr("src.ffmpeg.mp4_audio_feed.AacPipeFeeder", lambda *args: MagicMock(
        error=None, completed=True, bytes_written=0
    ))


class MockController:
    def __init__(self):
        self.video_duration_s = 10.0
        self._cut_regions = []
        self.layout = {"width": 1920, "height": 1080}
        self.telemetry = None


# ===========================================================================
# TEST 1 â€” CANCEL THEN IMMEDIATE RENDER (P1-B FIX)
# ===========================================================================

def test_cancel_then_immediate_render_blocked_until_stopped(qapp, modal_spy, render_ready_controller, qt_cleanup):
    signals = get_signals()
    ctrl = MockController()
    # Production guard: a render needs an existing source video and an export directory (otherwise a modal
    # 'Brak wczytanego pliku wideo' blocked offscreen pytest forever).
    ctrl.video_paths = render_ready_controller.video_paths
    ctrl.default_export_dir = render_ready_controller.default_export_dir
    tab = qt_cleanup(RenderTab())
    tab.set_controller(ctrl)

    requested_events = []
    signals.sig_render_requested.connect(lambda opts: requested_events.append(opts))

    cancelled_events = []
    signals.sig_render_cancelled.connect(lambda: cancelled_events.append(True))

    # 1. Start Render A
    tab._on_render()
    assert modal_spy.calls == []
    assert tab._rendering is True
    assert tab._cancelling is False
    assert tab.btn_render.isEnabled() is False
    assert tab.btn_cancel.isEnabled() is True
    assert len(requested_events) == 1

    # 2. Trigger Cancel
    tab._on_cancel()
    assert tab._rendering is True
    assert tab._cancelling is True
    assert tab.btn_render.isEnabled() is False
    assert tab.btn_cancel.isEnabled() is False
    assert len(cancelled_events) == 1

    # 3. Attempt immediate second Render B while in CANCELLING state
    tab._on_render()
    # Export B must NOT start
    assert len(requested_events) == 1
    assert tab._cancelling is True
    assert tab.btn_render.isEnabled() is False

    # 4. Worker confirms exit via sig_render_stopped
    signals.sig_render_stopped.emit()

    # 5. Now state must be IDLE, btn_render enabled
    assert tab._rendering is False
    assert tab._cancelling is False
    assert tab.btn_render.isEnabled() is True
    assert tab.btn_cancel.isEnabled() is False

    # 6. Now Export B can start cleanly
    tab._on_render()
    assert len(requested_events) == 2
    assert tab._rendering is True
    assert tab.btn_render.isEnabled() is False


# ===========================================================================
# TEST 2 â€” PRODUCER EXCEPTION CLEANUP IN ASYNC (P1-A FIX)
# ===========================================================================

def test_async_producer_exception_cleans_up_resources(prepared_hud, monkeypatch, tmp_path, amd_fake_media):
    from src.ffmpeg.amd_native_exporter import export_amd_native_d3d11

    # Mock native dll
    mock_dll = MagicMock()
    mock_dll.sc_h_amd_get_abi_version.return_value = AMD_NATIVE_ABI_VERSION
    mock_dll.sc_h_amd_get_build_info.return_value = b"build_id=test,build_timestamp=2026-08-20T00:00:00"
    mock_dll.sc_h_amd_create.return_value = 12345  # valid fake context handle
    mock_dll.sc_h_amd_set_diagnostics.return_value = 1
    mock_dll.sc_h_amd_set_profiling.return_value = 1
    mock_dll.sc_h_amd_set_hud_enabled.return_value = 1
    mock_dll.sc_h_amd_set_hud_mode.return_value = 1
    mock_dll.sc_h_amd_set_map_mode.return_value = 1
    mock_dll.sc_h_amd_set_above_map_mode.return_value = 1
    mock_dll.sc_h_amd_set_chart_mode.return_value = 1
    mock_dll.sc_h_amd_set_gauge_mode.return_value = 1
    mock_dll.sc_h_amd_set_source_rotation.return_value = 1
    mock_dll.sc_h_amd_set_decode_mode.return_value = 1
    mock_dll.sc_h_amd_read_video_sample.return_value = 1
    mock_dll.sc_h_amd_close.return_value = 1

    monkeypatch.setattr("ctypes.CDLL", lambda path: mock_dll)
    monkeypatch.setenv("AMD_CPU_GPU_PIPELINE", "ASYNC")
    monkeypatch.setenv("AMD_NATIVE_HUD_MODE", "GPU_HUD")
    monkeypatch.setenv("AMD_NATIVE_DECODE_MODE", "GPU_HUD_D3D11VA")

    test_input = str(tmp_path / "in.mp4")
    test_output = str(tmp_path / "out.mp4")
    with open(test_input, "wb") as f:
        f.write(b"dummy")

    with patch("src.ffmpeg.amd_native_exporter.compose_overlay", side_effect=RuntimeError("Injected producer failure")):
        with pytest.raises(RuntimeError, match="Injected producer failure"):
            export_amd_native_d3d11(
                ffmpeg_exe="ffmpeg",
                input_files=[test_input],
                output_file=test_output,
                duration_s=1.0,
                video_width=1920,
                video_height=1080,
                start_dt_utc=None,
                tz_offset_hours=0.0,
                speed_samples=[],
                track_samples=[],
                alt_samples=[],
                font_path="",
                layout={"width": 1920, "height": 1080, "indicators": {"speed": {"enabled": True}}},
                field_samples={},
                target_fps=30.0,
                prepared_hud_provider=prepared_hud,
            )

    # sc_h_amd_close must have been called exactly once
    assert mock_dll.sc_h_amd_close.call_count == 1
    mock_dll.sc_h_amd_close.assert_called_once_with(12345)


# ===========================================================================
# TEST 3 â€” SYNC EXCEPTION CLEANUP (P1-A FIX)
# ===========================================================================

def test_sync_exception_cleans_up_resources(prepared_hud, monkeypatch, tmp_path, amd_fake_media):
    from src.ffmpeg.amd_native_exporter import export_amd_native_d3d11

    # Mock native dll
    mock_dll = MagicMock()
    mock_dll.sc_h_amd_get_abi_version.return_value = AMD_NATIVE_ABI_VERSION
    mock_dll.sc_h_amd_get_build_info.return_value = b"build_id=test,build_timestamp=2026-08-20T00:00:00"
    mock_dll.sc_h_amd_create.return_value = 67890  # valid fake context handle
    mock_dll.sc_h_amd_set_diagnostics.return_value = 1
    mock_dll.sc_h_amd_set_profiling.return_value = 1
    mock_dll.sc_h_amd_set_hud_enabled.return_value = 1
    mock_dll.sc_h_amd_set_hud_mode.return_value = 1
    mock_dll.sc_h_amd_set_map_mode.return_value = 1
    mock_dll.sc_h_amd_set_above_map_mode.return_value = 1
    mock_dll.sc_h_amd_set_chart_mode.return_value = 1
    mock_dll.sc_h_amd_set_gauge_mode.return_value = 1
    mock_dll.sc_h_amd_set_source_rotation.return_value = 1
    mock_dll.sc_h_amd_set_decode_mode.return_value = 1
    injected = ValueError("Injected consume failure")
    mock_dll.sc_h_amd_read_video_sample.side_effect = injected
    mock_dll.sc_h_amd_close.return_value = 1

    monkeypatch.setattr("ctypes.CDLL", lambda path: mock_dll)
    monkeypatch.setenv("AMD_CPU_GPU_PIPELINE", "SYNC")
    monkeypatch.setenv("AMD_NATIVE_HUD_MODE", "GPU_HUD")
    monkeypatch.setenv("AMD_NATIVE_DECODE_MODE", "GPU_HUD_D3D11VA")

    test_input = str(tmp_path / "in.mp4")
    test_output = str(tmp_path / "out.mp4")
    with open(test_input, "wb") as f:
        f.write(b"dummy")

    with pytest.raises(ValueError, match="Injected consume failure"):
        export_amd_native_d3d11(
            ffmpeg_exe="ffmpeg",
            input_files=[test_input],
            output_file=test_output,
            duration_s=1.0,
            video_width=1920,
            video_height=1080,
            start_dt_utc=None,
            tz_offset_hours=0.0,
            speed_samples=[],
            track_samples=[],
            alt_samples=[],
            font_path="",
            layout={"width": 1920, "height": 1080},
            field_samples={},
            target_fps=30.0,
            prepared_hud_provider=prepared_hud,
        )

    # sc_h_amd_close must have been called exactly once
    assert mock_dll.sc_h_amd_close.call_count == 1
    mock_dll.sc_h_amd_close.assert_called_once_with(67890)
    # The mock re-raises this one instance; its traceback pins the export frame and the mmapped
    # telemetry columns of the prepared HUD model, which must be releasable at fixture teardown.
    injected.__traceback__ = None


# ===========================================================================
# TEST 4 â€” CANCEL SIGNAL CLEANUP (SYNC & ASYNC)
# ===========================================================================

def test_cancel_event_closes_context_and_kills_proc_dec(prepared_hud, monkeypatch, tmp_path, amd_fake_media):
    from src.ffmpeg.amd_native_exporter import export_amd_native_d3d11

    mock_dll = MagicMock()
    mock_dll.sc_h_amd_get_abi_version.return_value = AMD_NATIVE_ABI_VERSION
    mock_dll.sc_h_amd_get_build_info.return_value = b"build_id=test,build_timestamp=2026-08-20T00:00:00"
    mock_dll.sc_h_amd_create.return_value = 11111
    mock_dll.sc_h_amd_set_diagnostics.return_value = 1
    mock_dll.sc_h_amd_set_profiling.return_value = 1
    mock_dll.sc_h_amd_set_hud_enabled.return_value = 1
    mock_dll.sc_h_amd_set_hud_mode.return_value = 1
    mock_dll.sc_h_amd_set_map_mode.return_value = 1
    mock_dll.sc_h_amd_set_above_map_mode.return_value = 1
    mock_dll.sc_h_amd_set_chart_mode.return_value = 1
    mock_dll.sc_h_amd_set_gauge_mode.return_value = 1
    mock_dll.sc_h_amd_set_source_rotation.return_value = 1
    mock_dll.sc_h_amd_set_decode_mode.return_value = 1
    mock_dll.sc_h_amd_close.return_value = 1

    monkeypatch.setattr("ctypes.CDLL", lambda path: mock_dll)
    monkeypatch.setenv("AMD_CPU_GPU_PIPELINE", "SYNC")

    cancel_evt = threading.Event()
    cancel_evt.set()  # Pre-set cancel

    test_input = str(tmp_path / "in.mp4")
    test_output = str(tmp_path / "out.mp4")
    with open(test_input, "wb") as f:
        f.write(b"dummy")

    result = export_amd_native_d3d11(
        ffmpeg_exe="ffmpeg",
        input_files=[test_input],
        output_file=test_output,
        duration_s=1.0,
        video_width=1920,
        video_height=1080,
        start_dt_utc=None,
        tz_offset_hours=0.0,
        speed_samples=[],
        track_samples=[],
        alt_samples=[],
        font_path="",
        layout={"width": 1920, "height": 1080},
        field_samples={},
        target_fps=30.0,
        cancel_event=cancel_evt,
        prepared_hud_provider=prepared_hud,
    )

    assert result is False
    assert mock_dll.sc_h_amd_close.call_count == 1
    mock_dll.sc_h_amd_close.assert_called_once_with(11111)


# ===========================================================================
# TEST 5 â€” NORMAL EXPORT REAL SMOKE (1 SECOND / 30 FRAMES)
# ===========================================================================

def test_real_smoke_normal_export(tmp_path, amd_real_hud):
    root = Path(__file__).parents[1]
    v_file = root / "Video" / "GX020079.mp4"
    if not v_file.exists():
        pytest.skip("Sample video GX020079.mp4 not found")

    out_file = str(tmp_path / "smoke_out.mp4")
    from src.ffmpeg.amd_native_exporter import export_amd_native_d3d11
    from src.gui.layout_manager import normalize_layout

    layout = normalize_layout({}, 1920, 1080)
    result = export_amd_native_d3d11(
        ffmpeg_exe="ffmpeg",
        input_files=[str(v_file)],
        output_file=out_file,
        duration_s=1.0,
        video_width=1920,
        video_height=1080,
        start_dt_utc=None,
        tz_offset_hours=0.0,
        speed_samples=[],
        track_samples=[],
        alt_samples=[],
        font_path="",
        layout=layout,
        field_samples={},
        target_fps=29.97,
        prepared_hud_provider=amd_real_hud,
    )

    assert result is True
    assert os.path.exists(out_file)
    assert os.path.getsize(out_file) > 1000


# ===========================================================================
# TEST 6 â€” CANCEL + RESTART REAL SMOKE
# ===========================================================================

def test_real_smoke_cancel_and_restart(tmp_path, amd_real_hud):
    root = Path(__file__).parents[1]
    v_file = root / "Video" / "GX020079.mp4"
    if not v_file.exists():
        pytest.skip("Sample video GX020079.mp4 not found")

    out_cancel = str(tmp_path / "smoke_cancel.mp4")
    out_restart = str(tmp_path / "smoke_restart.mp4")
    from src.ffmpeg.amd_native_exporter import export_amd_native_d3d11
    from src.gui.layout_manager import normalize_layout

    layout = normalize_layout({}, 1920, 1080)

    # 1. Export A with cancel event triggered after 3 frames
    cancel_evt = threading.Event()
    frames_seen = []

    def on_progress(completed, total, elapsed, fps, hud_state):
        frames_seen.append(completed)
        if completed >= 3:
            cancel_evt.set()

    res_a = export_amd_native_d3d11(
        ffmpeg_exe="ffmpeg",
        input_files=[str(v_file)],
        output_file=out_cancel,
        duration_s=2.0,
        video_width=1920,
        video_height=1080,
        start_dt_utc=None,
        tz_offset_hours=0.0,
        speed_samples=[],
        track_samples=[],
        alt_samples=[],
        font_path="",
        layout=layout,
        field_samples={},
        target_fps=29.97,
        prepared_hud_provider=amd_real_hud,
        on_render_progress=on_progress,
        cancel_event=cancel_evt,
    )

    assert res_a is False

    # 2. Immediately start Export B without cancel -> must succeed
    res_b = export_amd_native_d3d11(
        ffmpeg_exe="ffmpeg",
        input_files=[str(v_file)],
        output_file=out_restart,
        duration_s=1.0,
        video_width=1920,
        video_height=1080,
        start_dt_utc=None,
        tz_offset_hours=0.0,
        speed_samples=[],
        track_samples=[],
        alt_samples=[],
        font_path="",
        layout=layout,
        field_samples={},
        target_fps=29.97,
        prepared_hud_provider=amd_real_hud,
    )

    assert res_b is True
    assert os.path.exists(out_restart)
    assert os.path.getsize(out_restart) > 1000
