"""DJI Action 4/5/6 + FIT: SmartSync from the camera attitude (no GYRO) and
its automatic use at project load (only without a saved/manual sync)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from smartsync_synth import make_ride  # noqa: E402
from src.telemetry_smartsync_imu import camera_yaw_signals, estimate_imu_offset  # noqa: E402
from src.telemetry_sync import METHOD_MANUAL, METHOD_SMARTSYNC_IMU, TelemetrySyncState  # noqa: E402
from src.telemetry_compass_hybrid import DJI_AC20X_QUATERNION_FRAME  # noqa: E402
from src.gui.qt._mixins import sync_mixin  # noqa: E402
from src.gui.qt._mixins.sync_mixin import AUTO_ATTITUDE_SYNC_DETAIL, SyncMixin  # noqa: E402


def _estimate_attitude(ride, **kw):
    return estimate_imu_offset(
        gyro=None, accel=ride.accel, video_t0_epoch=ride.video_t0_epoch,
        fit_t_epoch=ride.fit_t, fit_speed_kmh=ride.fit_speed_kmh,
        fit_lat=ride.fit_lat, fit_lon=ride.fit_lon, camera_yaw_deg=ride.camera_yaw_deg, **kw,
    )


@pytest.mark.parametrize("true_offset", [3.2, -1.5])
def test_attitude_yaw_known_offset_recovered(true_offset):
    r = _estimate_attitude(make_ride(duration_s=300.0, true_offset_s=true_offset, seed=2))
    assert r.status == "OK" and r.confidence_level == "high"
    assert abs(r.offset_s - true_offset) <= 0.25
    assert r.method == "attitude_yaw_accel_xcorr"


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_attitude_yaw_different_activity_is_not_applied(seed):
    r = _estimate_attitude(make_ride(duration_s=180.0, true_offset_s=2.0, seed=seed, fit_from_other_ride=True))
    assert r.status != "OK"


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_attitude_yaw_straight_constant_ride_is_not_applied(seed):
    r = _estimate_attitude(make_ride(duration_s=180.0, true_offset_s=2.0, seed=seed, straight=True, constant_speed=True))
    assert r.status != "OK"


def test_gyro_takes_precedence_over_attitude():
    ride = make_ride(duration_s=300.0, true_offset_s=1.5, seed=2)
    r = estimate_imu_offset(gyro=ride.gyro, accel=ride.accel, video_t0_epoch=ride.video_t0_epoch,
                            fit_t_epoch=ride.fit_t, fit_speed_kmh=ride.fit_speed_kmh, fit_lat=ride.fit_lat,
                            fit_lon=ride.fit_lon, camera_yaw_deg=ride.camera_yaw_deg)
    assert r.method == "imu_yaw_accel_xcorr" and r.status == "OK"


def test_no_gyro_and_no_attitude_still_no_imu():
    ride = make_ride(duration_s=120.0, seed=0)
    r = estimate_imu_offset(gyro=None, accel=ride.accel, video_t0_epoch=ride.video_t0_epoch,
                            fit_t_epoch=ride.fit_t, fit_speed_kmh=ride.fit_speed_kmh,
                            fit_lat=ride.fit_lat, fit_lon=ride.fit_lon)
    assert r.status == "NO_IMU"


def test_attitude_nan_gap_is_not_a_turn():
    ride = make_ride(duration_s=120.0, seed=3, straight=True, constant_speed=True)
    yaw = ride.camera_yaw_deg.copy()
    yaw[1000:1100, 1] = np.nan          # lens vertical / boundary
    yaw[1100:, 1] = (yaw[1100:, 1] + 120.0) % 360   # independent zero after the gap
    cam = camera_yaw_signals(yaw, None, ride.video_t0_epoch)
    values, _ = cam.channels["yaw"]
    assert np.max(np.abs(values)) < 0.1   # straight ride: no spurious ~120 deg turn


# ── Automatic application at project load ─────────────────────────────────

class _TM:
    def __init__(self, *, frame=DJI_AC20X_QUATERNION_FRAME, gyro=0, activity=True):
        self.quaternion_frame = frame
        self.gyroscope_samples = [None] * gyro
        self._activity = activity
        self.applied = []
        self.telemetry_sync_clip_windows = []

    def activity_motion_arrays(self):
        return {"source": "fit"} if self._activity else None

    def set_telemetry_sync(self, offset, clips, windows):
        self.applied.append(offset)


class _Ctrl(SyncMixin):
    def __init__(self, tm, result):
        self.telemetry = tm
        self.layout = {}
        self.signals = SimpleNamespace(sig_sync_state_changed=SimpleNamespace(emit=lambda *_: None),
                                       sig_sync_progress=SimpleNamespace(emit=lambda *_: None))
        self._sync_auto_thread = None
        self._sync_proposal = None
        self._sync_message = ""
        self._sync_state = TelemetrySyncState()
        self.smartsync_runs = 0
        self._result = result

    def _sync_clip_windows(self):
        return []

    def _sync_material_key(self):
        return "key"

    def _sync_has_activity(self):
        return True

    def _run_smartsync(self):
        self.smartsync_runs += 1
        return dict(self._result)


HIGH = {"status": "OK", "offset_s": 3.212, "confidence": 1.0, "confidence_level": "high",
        "method": METHOD_SMARTSYNC_IMU, "message": "ok"}


def _restore(ctrl, monkeypatch, saved=None):
    monkeypatch.setattr(sync_mixin, "load_sync_state", lambda key: saved)
    ctrl._restore_telemetry_sync_for_project()


def test_auto_sync_applies_high_confidence_without_saved_sync(monkeypatch):
    ctrl = _Ctrl(_TM(), HIGH)
    _restore(ctrl, monkeypatch)
    assert ctrl.telemetry.applied == [pytest.approx(3.212)]
    assert ctrl._sync_state.detail == AUTO_ATTITUDE_SYNC_DETAIL
    assert ctrl.layout["telemetry_sync_offset_s"] == pytest.approx(3.212)   # carried by queue snapshots


def test_auto_sync_never_replaces_saved_manual_sync(monkeypatch):
    ctrl = _Ctrl(_TM(), HIGH)
    _restore(ctrl, monkeypatch, saved=TelemetrySyncState(offset_s=0.5, method=METHOD_MANUAL))
    assert ctrl.smartsync_runs == 0 and ctrl.telemetry.applied == [0.5]


@pytest.mark.parametrize("result", [
    {**HIGH, "status": "AMBIGUOUS", "confidence_level": "medium"},
    {**HIGH, "confidence_level": "medium"},
    {"status": "NO_IMU", "offset_s": None, "message": "x"},
])
def test_auto_sync_ignores_uncertain_result(monkeypatch, result):
    ctrl = _Ctrl(_TM(), result)
    _restore(ctrl, monkeypatch)
    assert ctrl.telemetry.applied == [0.0]


@pytest.mark.parametrize("tm", [_TM(frame=None), _TM(gyro=500), _TM(activity=False)],
                         ids=["gopro_or_no_quaternion", "camera_with_gyro", "no_activity"])
def test_auto_sync_only_for_gyroless_dji_with_activity(monkeypatch, tm):
    ctrl = _Ctrl(tm, HIGH)
    _restore(ctrl, monkeypatch)
    assert ctrl.smartsync_runs == 0 and tm.applied == [0.0]


def test_auto_sync_is_not_persisted(monkeypatch):
    saved = []
    monkeypatch.setattr(sync_mixin, "save_sync_state", lambda *a, **k: saved.append(a))
    ctrl = _Ctrl(_TM(), HIGH)
    _restore(ctrl, monkeypatch)
    assert saved == []


# ── Reloading the same project keeps its sync ─────────────────────────────

def test_reload_same_material_reapplies_sync(tmp_path):
    """Load resets the offset directly; the identical FIT is parsed again.
    Restoring the same sync must re-shift it, not be skipped as unchanged."""
    from datetime import datetime, timedelta
    from test_telemetry_sync_smartsync import _hr_at, _loaded_manager
    start = datetime(2026, 10, 5, 4, 29, 0)
    probe = start + timedelta(seconds=100)
    tm = _loaded_manager(tmp_path, start)
    tm.set_telemetry_sync(2.0)
    shifted = _hr_at(tm, probe)
    ctrl = SimpleNamespace(telemetry=tm, _sync_clip_windows=lambda: [], _sync_material_key=lambda: "k",
                           _mirror_sync_to_layout=lambda state: None, _publish_sync_state=lambda: None,
                           _cancel_sync_bg_debounce=lambda: None)
    SyncMixin._reset_telemetry_sync_for_load(ctrl)            # project (re)load
    reloaded = _loaded_manager(tmp_path, start)                # same FIT, parsed again at offset 0
    tm._fit_base, tm.fit_data = reloaded._fit_base, reloaded.fit_data
    result = tm.set_telemetry_sync(2.0, {}, [])
    assert result["changed"] is True
    assert tm.telemetry_sync_offset_s == 2.0 and _hr_at(tm, probe) == shifted
