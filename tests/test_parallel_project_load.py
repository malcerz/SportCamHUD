"""Project load: independent steps run beside the MP4 read, nothing is prepared twice."""
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

from src.gui.qt._mixins import project_mixin
from src.gui.qt._mixins.project_mixin import ProjectMixin


# ── background results ────────────────────────────────────────────────
def test_background_result_runs_beside_the_caller_and_returns_value(monkeypatch):
    monkeypatch.delenv("SPORTCAMHUD_SEQUENTIAL_LOAD", raising=False)
    started = threading.Event()
    release = threading.Event()

    def work():
        started.set()
        release.wait(5)
        return threading.current_thread().name

    future = project_mixin._background_result(work, "LoadTestWorker")
    assert started.wait(5), "the step must start before its result is requested"
    release.set()
    assert future.result() == "LoadTestWorker"


def test_background_result_reraises_the_step_error(monkeypatch):
    monkeypatch.delenv("SPORTCAMHUD_SEQUENTIAL_LOAD", raising=False)

    def boom():
        raise ValueError("ffprobe failed")

    with pytest.raises(ValueError, match="ffprobe failed"):
        project_mixin._background_result(boom, "LoadTestWorker").result()


def test_sequential_switch_defers_the_step_to_its_consumer(monkeypatch):
    monkeypatch.setenv("SPORTCAMHUD_SEQUENTIAL_LOAD", "1")
    calls = []
    future = project_mixin._background_result(lambda: calls.append(threading.current_thread()) or 7, "x")
    assert calls == []
    assert future.result() == 7
    assert calls == [threading.current_thread()]


# ── early HUD inputs ──────────────────────────────────────────────────
def _owner(layout, needs_preparation=True):
    requested = []
    probes = []
    owner = SimpleNamespace(
        layout=layout,
        telemetry=SimpleNamespace(
            request_lean_preparation=lambda axis, smoothing, on_done=None: requested.append((axis, smoothing))),
        _notify_readiness_changed=lambda: None,
        _hud_data_backend_needs_preparation=lambda: needs_preparation,
        _start_export_probe=lambda: probes.append(1),
    )
    return owner, requested, probes


def test_early_inputs_request_each_enabled_gyro_lean_axis_and_the_export_probe():
    layout = {"indicators": {
        "lean_indicator": {"axis": "y", "lean_smoothing_s": 0.9},
        "lean_b": {"form": "lean", "axis": "bogus"},
        "lean_grade": {"form": "lean", "source": "grade"},
        "lean_off": {"form": "lean", "enabled": False},
        "speed_text": {"form": "gauge"},
    }}
    owner, requested, probes = _owner(layout)
    ProjectMixin._start_early_hud_inputs(owner)
    assert requested == [("y", 0.9), ("x", 0.0)]
    assert probes == [1]


def test_early_inputs_skip_the_probe_for_a_backend_without_prepared_data():
    owner, requested, probes = _owner({"indicators": {}}, needs_preparation=False)
    ProjectMixin._start_early_hud_inputs(owner)
    assert requested == [] and probes == []


def test_export_probe_runs_once_for_concurrent_requests():
    gate = threading.Event()
    runs = []
    notified = []

    def export_probe():
        runs.append(1)
        gate.wait(5)
        owner._export_probe_cache = ("clip.mp4", {})

    owner = SimpleNamespace(video_path="clip.mp4", _export_probe_cache=None, _export_probe_running=False,
                            _export_probe_lock=threading.Lock(), _export_probe=export_probe,
                            _notify_readiness_changed=lambda: notified.append(1))
    for _ in range(5):
        ProjectMixin._start_export_probe(owner)
    gate.set()
    deadline = time.monotonic() + 5
    while not notified and time.monotonic() < deadline:
        time.sleep(0.01)
    assert runs == [1] and notified == [1]
    ProjectMixin._start_export_probe(owner)  # cached: no further read
    time.sleep(0.05)
    assert runs == [1]


# ── prewarmed HUD model process ───────────────────────────────────────
def test_prewarm_is_idempotent_and_discard_releases_the_process():
    from src import prepared_hud_process as php
    php.discard_warm()
    try:
        php.prewarm()
        first = php._WARM["process"]
        assert first.is_alive()
        php.prewarm()
        assert php._WARM["process"] is first, "a second load must reuse the waiting process"
    finally:
        php.discard_warm()
    assert php._WARM is None
    assert not first.is_alive()
    assert php._take_warm() is None


def test_dead_prewarmed_process_is_not_handed_to_a_preparation():
    from src import prepared_hud_process as php
    php.discard_warm()
    php.prewarm()
    process = php._WARM["process"]
    process.terminate()
    process.join(5)
    assert php._take_warm() is None
    assert php._WARM is None


def test_prewarmed_process_is_dropped_when_the_environment_changed(monkeypatch):
    from src import prepared_hud_process as php
    php.discard_warm()
    php.prewarm()
    process = php._WARM["process"]
    monkeypatch.setenv("TELEM_TEST_ENV_CHANGED_AFTER_PREWARM", "1")
    assert php._take_warm() is None, "a fresh process must be started instead"
    assert not process.is_alive()


# ── prepared column files ─────────────────────────────────────────────
def test_parallel_channel_open_equals_sequential(tmp_path, monkeypatch):
    from src.render_telemetry_cache import RenderTelemetryCache, RenderTelemetryStatic
    names = [f"col_{i:02d}" for i in range(24)]
    columns = {name: np.arange(50, dtype=np.float64) * (i + 1) for i, name in enumerate(names)}
    cache = RenderTelemetryCache(frames=50, fps=30.0, base_dt=datetime(2026, 11, 2, 13, 55, 12),
                                 tz_offset_hours=0, columns=columns, string_tables={},
                                 static=RenderTelemetryStatic(), build_ms=0.0, memory_bytes=0)
    manifest = cache.save(tmp_path / "columns")

    monkeypatch.delenv("SPORTCAMHUD_SEQUENTIAL_LOAD", raising=False)
    parallel = RenderTelemetryCache.load(manifest, mmap=True)
    monkeypatch.setenv("SPORTCAMHUD_SEQUENTIAL_LOAD", "1")
    sequential = RenderTelemetryCache.load(manifest, mmap=True)

    assert list(parallel.columns) == list(sequential.columns) == names
    for name in names:
        assert isinstance(parallel.columns[name], np.memmap)
        np.testing.assert_array_equal(parallel.columns[name], sequential.columns[name])
        np.testing.assert_array_equal(parallel.columns[name], columns[name])
