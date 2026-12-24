"""P10.61F1: a compass request made while a telemetry sync is being applied must not win.

``set_telemetry_sync`` used to invalidate the compass only before it re-derived the FIT
streams.  A request in between (GUI readiness, a finished calibration) then calibrated on
the old track, and its result was accepted for the new offset.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from src import telemetry_compass_hybrid as hybrid
from src.gui.telemetry_manager import TelemetryDataManager

T0 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc)
CFG = {"compass_reference_source": "fit"}


def _track(offset_s):
    return [(T0 + timedelta(seconds=i + offset_s), 50.0 + i * 1e-4, 19.0) for i in range(10)]


@pytest.fixture
def manager(monkeypatch):
    tm = TelemetryDataManager()
    tm._fit_base = {"records": []}
    tm.fit_gps_track = _track(0.0)

    def fake_prepare(snapshot, cfg, **_kw):
        first = float(np.asarray(snapshot.fit_gps_track)[0, 0])
        return hybrid.HybridResult(np.array([[first, 0.0], [first + 1.0, 1.0]]), {"status": "ok", "reference_source": "fit"})

    def commit(state):
        tm.fit_gps_track = state

    monkeypatch.setattr(hybrid, "prepare_manager_compass", fake_prepare)
    monkeypatch.setattr(tm, "_commit_fit_state", commit)
    monkeypatch.setattr(tm, "update_battery_coverage", lambda *a, **k: None)
    return tm


def _wait_worker(tm):
    end = time.monotonic() + 10
    while tm._compass_worker is not None and time.monotonic() < end:
        time.sleep(0.005)
    assert tm._compass_worker is None


@pytest.mark.parametrize("finish_before_commit", [True, False])
def test_request_during_sync_never_keeps_the_old_track(manager, monkeypatch, finish_before_commit):
    tm = manager

    def derive(_base):
        # What the GUI does when it asks for readiness in the middle of the re-derivation.
        tm.request_compass_preparation(CFG, lambda _token: None)
        if finish_before_commit:
            _wait_worker(tm)
        return _track(tm.telemetry_sync_offset_s)

    monkeypatch.setattr(tm, "_derive_fit_state", derive)
    tm.set_telemetry_sync(5.0)

    assert not tm.compass_prepared(CFG)
    tm.request_compass_preparation(CFG, lambda _token: None)
    _wait_worker(tm)
    assert tm.compass_prepared(CFG)
    assert tm._compass_result.axis[0, 0] == pytest.approx((T0 + timedelta(seconds=5)).timestamp())


def test_unchanged_sync_keeps_the_prepared_compass(manager, monkeypatch):
    tm = manager
    monkeypatch.setattr(tm, "_derive_fit_state", lambda _base: _track(tm.telemetry_sync_offset_s))
    tm.set_telemetry_sync(5.0)
    result = tm.prepare_compass(CFG)
    assert tm.set_telemetry_sync(5.0)["changed"] is False
    assert tm.compass_prepared(CFG) and tm._compass_result is result
