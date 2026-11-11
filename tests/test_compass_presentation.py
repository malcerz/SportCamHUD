from types import SimpleNamespace
import numpy as np
from src.telemetry_compass_hybrid import HybridResult
from src.telemetry_compass_presentation import activity_reference_when_unavailable


def snapshot():
    # Real changes of geographic course: east followed by north, moving.
    t = 1700000000 + np.arange(80)
    lat = 54 + np.maximum(np.arange(80)-40, 0)*.00005
    lon = 18 + np.minimum(np.arange(80), 40)*.00008
    return SimpleNamespace(fit_gps_track=np.column_stack((t, lat, lon)),
                          fit_data={"speed": np.column_stack((t, np.full(80, 20.0)))},
                          gpx_gps_track=[], gpx_speed_samples=[], gps_track=[], speed_samples=[])


def test_rejected_hybrid_uses_real_fit_course_without_mutating_reconstruction():
    snap = snapshot()
    original = HybridResult(np.column_stack((snap.fit_gps_track[:, 0], np.full(80, np.nan))),
                            {"status": "unavailable", "reason": "quality"})
    result = activity_reference_when_unavailable(original, snap, {})
    assert result.diagnostics["heading_source"] == "fit_course"
    assert result.diagnostics["hybrid_available"] is False
    assert np.isnan(original.axis[:, 1]).all()
    assert abs(result.axis[25, 1]-90) < 2
    assert min(abs(result.axis[65, 1]), abs(result.axis[65, 1]-360)) < 2


def test_accepted_hybrid_and_explicit_camera_source_are_unchanged():
    snap = snapshot()
    valid = HybridResult(np.array([[1700000000., 123.]]))
    assert activity_reference_when_unavailable(valid, snap, {}) is valid
    invalid = HybridResult(np.array([[1700000000., np.nan]]))
    assert activity_reference_when_unavailable(invalid, snap, {"compass_reference_source": "gpmf"}) is invalid


def test_fit_course_does_not_require_any_imu_or_gpu():
    result = activity_reference_when_unavailable(HybridResult(), snapshot(), {})
    assert result.diagnostics["heading_source"] == "fit_course"
    assert np.isfinite(result.axis[:, 1]).any()


def test_missing_activity_never_falls_back_to_camera_gps():
    snap = snapshot()
    snap.gps_track = snap.fit_gps_track.copy()
    snap.fit_gps_track = []
    result = HybridResult(np.array([[1700000000., np.nan]]))
    assert activity_reference_when_unavailable(result, snap, {}) is result


def test_common_manager_preview_and_worker_receive_identical_course(monkeypatch):
    from datetime import datetime, timezone
    from src.gui.telemetry_manager import TelemetryDataManager
    from src import telemetry_compass_hybrid as hybrid
    from src.ffmpeg.worker_cache import WORKER_CACHE, _resolve_cache_value
    snap = snapshot()
    rejected = HybridResult(np.column_stack((snap.fit_gps_track[:, 0], np.full(80, np.nan))))
    monkeypatch.setattr(hybrid, "prepare_manager_compass", lambda manager, cfg: rejected)
    manager = TelemetryDataManager()
    cfg = {"compass_reference_source": "fit"}
    token = (manager._compass_generation, tuple(sorted(hybrid.parameters(cfg).items())))
    manager._compass_token = token
    result = manager._compute_compass(cfg, snap, token)
    monkeypatch.setitem(WORKER_CACHE, "layout", {"indicators": {"compass": cfg}})
    monkeypatch.setitem(WORKER_CACHE, "field_samples", {"compass_hybrid_samples": result.samples})
    for i in [25, 65]:
        when = datetime.fromtimestamp(snap.fit_gps_track[i, 0], timezone.utc)
        preview = manager.resolve_value("heading", when, indicator_key="compass", indicator_config=cfg)
        worker = _resolve_cache_value("heading", "fit", when, "compass")
        assert preview == worker == result.lookup(when)
    assert not hasattr(manager, "_intel_compass_reference_enabled")


def test_implicit_camera_reference_uses_valid_course_without_external_track():
    snap = snapshot()
    snap.gps_track = snap.fit_gps_track.copy()
    snap.speed_samples = snap.fit_data["speed"].copy()
    snap.fit_gps_track = []
    rejected = HybridResult()
    result = activity_reference_when_unavailable(rejected, snap, {"source": "gpmf"})
    assert result.diagnostics["heading_source"] == "gpmf_course"
    assert abs(result.axis[25, 1] - 90) < 2
    assert min(abs(result.axis[65, 1]), abs(result.axis[65, 1] - 360)) < 2
    snap.gpmf_compass_track = []
    assert activity_reference_when_unavailable(rejected, snap, {"source": "gpmf"}) is rejected
