"""P10.61E3a: Export pressed between UI READY and EXPORT READY waits for the background work (E2 architecture).

The compass/Lean gate used to sit in front of the asynchronous wait, so a direct export started during the compass
calibration was refused instead of waiting. The gate itself stays: nothing is encoded from unprepared data.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from src.gui.qt._mixins.render_mixin import RenderMixin
from src.gui.telemetry_manager import TelemetryDataManager

T0 = datetime(2026, 8, 14, 11, 18, 3, tzinfo=timezone.utc)
PROBE = {"streams": [{"codec_type": "video", "width": 1920, "height": 1080, "duration": "10.0",
                      "avg_frame_rate": "30/1", "r_frame_rate": "30/1", "nb_frames": "300"}],
         "format": {"duration": "10.0"}}


class _Sig:
    def __init__(self):
        self.calls = []

    def emit(self, *args):
        self.calls.append(args)


class _Telemetry(TelemetryDataManager):
    """Compass and Lean finish in background threads after a delay; every start is recorded."""

    def __init__(self, *, fails=False):
        super().__init__()
        self.start_dt_utc = T0
        self.speed_samples, self.track_samples, self.alt_samples = [(T0, 32.5)], [(T0, 100.0)], [(T0, 50.0)]
        self.fails, self.done, self.requests = fails, set(), []

    def _start(self, name, callback):
        self.requests.append(name)

        def work():
            time.sleep(0.35)
            if not self.fails:
                self.done.add(name)
            self._compass_worker = None
            callback()
        thread = threading.Thread(target=work, daemon=True)
        if name == "compass":
            self._compass_worker = thread
        thread.start()

    def compass_prepared(self, cfg):
        return "compass" in self.done

    def request_compass_preparation(self, cfg, on_ready):
        if self._compass_worker is None:
            self._start("compass", lambda: on_ready("token"))

    def lean_prepared(self, axis="y", smoothing_s=0.0):
        return "lean" in self.done

    def lean_preparation_state(self, axis="y", smoothing_s=0.0):
        return {"state": "ready" if "lean" in self.done else "preparing", "error": ""}

    def request_lean_preparation(self, axis, smoothing_s, on_done=None):
        self._start("lean", on_done or (lambda: None))


class _Controller(RenderMixin):
    def __init__(self, video, telemetry):
        self.video_path, self.video_paths, self.video_duration_s = video, [video], 10.0
        self.telemetry = telemetry
        self.layout = {"indicators": {
            "compass": {"enabled": True, "form": "compass", "source": "hybrid"},
            "lean_indicator": {"enabled": True, "form": "lean", "source": "gyro", "axis": "y", "lean_smoothing_s": 0.9},
        }}
        self._cut_regions, self.render_cancel_event, self.render_process_holder = [], threading.Event(), {}
        self.signals = SimpleNamespace(**{name: _Sig() for name in (
            "sig_error", "sig_progress", "sig_render_progress", "sig_render_finished", "sig_render_stopped",
            "sig_compass_prepared", "sig_export_path_warning")})
        self.ffmpeg_exe, self.ffprobe_exe, self.font_path, self.render_threads = "ffmpeg", "ffprobe", "font.ttf", 2


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    import src.gui.qt._mixins.render_mixin as module
    encoded = []

    def stream(**kwargs):
        encoded.append((set(telemetry.done), kwargs))
        return {}

    monkeypatch.setattr(module, "stream_overlay_to_ffmpeg", stream)
    monkeypatch.setattr(module, "ffprobe_stream_info", lambda *_a: PROBE)
    monkeypatch.setattr(module, "get_container_rotation", lambda *_a: 0)
    monkeypatch.setattr(module, "detect_best_encoder", lambda *_a, **_k: "cpu")
    monkeypatch.setattr("src.ffmpeg.render_errors.probe_export_storage_media", lambda *_a: PROBE)
    video = tmp_path / "clip.MP4"
    video.write_bytes(b"dummy")
    telemetry = _Telemetry()
    controller = _Controller(video, telemetry)
    options = {"encoder": "cpu", "resolution": "source", "bitrate": "40M", "output": str(tmp_path / "out.mp4")}
    yield SimpleNamespace(controller=controller, telemetry=telemetry, options=options, encoded=encoded)
    # The export thread of the application stops this monitor after _render_pipeline returns.
    monitor = getattr(controller, "_active_storage_monitor", None)
    if monitor is not None:
        thread = monitor._thread
        monitor.stop()
        assert not thread.is_alive()


def _labels(controller):
    return [c[4]["label"] for c in controller.signals.sig_render_progress.calls if len(c) > 4 and isinstance(c[4], dict) and "label" in c[4]]


def test_export_started_while_compass_and_lean_are_calibrating_waits_and_then_encodes(pipeline):
    pipeline.controller._render_pipeline(pipeline.options)

    assert len(pipeline.encoded) == 1
    ready_at_encode, _kwargs = pipeline.encoded[0]
    assert ready_at_encode == {"compass", "lean"}          # nothing was encoded from unprepared data
    assert pipeline.telemetry.requests == ["compass", "lean"]
    labels = _labels(pipeline.controller)
    assert any("Kalibracja kompasu" in x for x in labels)
    assert any("Lean" in x for x in labels)


def test_wait_covers_a_compass_request_that_became_stale(pipeline):
    """Sync changed while waiting: the finished job served the old inputs, so the wait asks again instead of hanging."""
    telemetry, original = pipeline.telemetry, pipeline.telemetry._start

    def first_result_is_stale(name, callback):
        telemetry.fails = name == "compass" and "compass" not in telemetry.requests
        original(name, callback)

    telemetry._start = first_result_is_stale
    watchdog = threading.Timer(10.0, pipeline.controller.render_cancel_event.set)
    watchdog.start()
    try:
        pipeline.controller._render_pipeline(pipeline.options)
    finally:
        watchdog.cancel()
    assert telemetry.requests.count("compass") == 2
    assert len(pipeline.encoded) == 1


def test_cancel_during_the_wait_encodes_nothing(pipeline):
    timer = threading.Timer(0.15, pipeline.controller.render_cancel_event.set)
    timer.start()
    assert pipeline.controller._render_pipeline(pipeline.options) == {}
    timer.join()
    assert pipeline.encoded == []


def test_gate_still_refuses_data_that_is_not_prepared(pipeline, monkeypatch):
    """The wait does not replace the contract: unprepared Lean data stops the export before the encoder."""
    telemetry = pipeline.telemetry
    telemetry.done.add("compass")
    states = iter([{"state": "preparing", "error": ""}])
    monkeypatch.setattr(telemetry, "lean_preparation_state",
                        lambda *_a, **_k: next(states, {"state": "failed", "error": "brak danych IMU"}))
    monkeypatch.setattr(telemetry, "request_lean_preparation", lambda *_a, **_k: None)
    from src.ffmpeg.render_errors import PreflightError
    with pytest.raises(PreflightError, match="brak danych IMU"):
        pipeline.controller._render_pipeline(pipeline.options)
    assert pipeline.encoded == []
