"""Tests for telemetry source priority order and asynchronous resolution against real production APIs.

Production contracts covered:
1. Local preflight scoping (``resolve_local_fit``): exact MP4 directory only (non-recursive).
2. Local match short-circuit (``run_auto_telemetry_preflight``): zero remote calls when local FIT matches.
3. Asynchronous remote lookup via ``LoadTab._start_auto_telemetry_preflight`` (non-blocking, Garmin/Strava).
4. Zero cross-provider fallback (Garmin <-> Strava) and skipped remote when not logged in.
5. Stale request rejection on video switch, telemetry detach, and manual override (``LoadTab``).
6. Runtime telemetry data priority: ``FIT -> GPX -> GPMF`` (``resolve_samples_from_sources``, ``TelemetryDataManager``).
7. Non-blocking project loading invariant in ``project_mixin.py``.
"""
from __future__ import annotations

import os
import time
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from src.gui.telemetry_manager import TelemetryDataManager
from src.integrations.activity_provider import ActivityCandidate, ActivityProvider
from src.integrations.auto_telemetry_preflight import (
    resolve_local_fit,
    run_auto_telemetry_preflight,
)
from src.telemetry_resolver import resolve_samples_from_sources


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _wait_until(app, predicate, timeout_s: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(predicate())


# ---------------------------------------------------------------------------
# 1. Local FIT in exact MP4 directory vs subfolders / parent / external
# ---------------------------------------------------------------------------
def test_local_fit_in_exact_mp4_dir_matches(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    fit = tmp_path / "clip.fit"
    fit.write_bytes(b"fit")

    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    with patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")), \
         patch("src.integrations.auto_telemetry_preflight.probe_fit_time_range", return_value=(now, now + timedelta(minutes=30), 1800.0)):
        matched = resolve_local_fit([mp4])
        assert matched is not None
        assert matched.resolve() == fit.resolve()


def test_fit_in_subfolder_not_matched(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    sub = tmp_path / "subfolder"
    sub.mkdir()
    (sub / "clip.fit").write_bytes(b"fit")

    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    with patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")), \
         patch("src.integrations.auto_telemetry_preflight.probe_fit_time_range", return_value=(now, now + timedelta(minutes=30), 1800.0)):
        assert resolve_local_fit([mp4]) is None


def test_fit_in_parent_or_external_not_matched(tmp_path):
    video_dir = tmp_path / "video_dir"
    video_dir.mkdir()
    mp4 = video_dir / "clip.mp4"
    mp4.write_bytes(b"mp4")
    (tmp_path / "clip.fit").write_bytes(b"fit")
    ext_dir = tmp_path / "other"
    ext_dir.mkdir()
    (ext_dir / "clip.fit").write_bytes(b"fit")

    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    with patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")), \
         patch("src.integrations.auto_telemetry_preflight.probe_fit_time_range", return_value=(now, now + timedelta(minutes=30), 1800.0)):
        assert resolve_local_fit([mp4]) is None


# ---------------------------------------------------------------------------
# 2. Priority 1: Manual FIT / GPX wins over auto-preflight
# ---------------------------------------------------------------------------
def test_manual_fit_and_gpx_win_over_local_and_remote(qapp, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from src.gui.qt.tabs.load_tab import LoadTab

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    local_fit = tmp_path / "clip.fit"
    local_fit.write_bytes(b"local_fit")
    manual_dir = tmp_path / "manual"
    manual_dir.mkdir()
    manual_fit = manual_dir / "user_chosen.fit"
    manual_fit.write_bytes(b"manual_fit")
    manual_gpx = manual_dir / "user_chosen.gpx"
    manual_gpx.write_bytes(b"<gpx></gpx>")

    tab = LoadTab()
    try:
        with patch.object(tab, "_get_integrations_config", return_value={"auto_activity_source": "none"}), \
             patch("src.gui.qt.tabs.load_tab.QFileDialog.getOpenFileName", return_value=(str(manual_fit), "")):
            tab.set_video_paths([str(mp4)], start_search=False)
            tab._select_telemetry()
            assert tab._user_selected_telemetry is True
            assert tab._fit_path == str(manual_fit)
            assert tab._gpx_path == ""
            # Subsequent preflight trigger does not overwrite manual choice
            tab._start_auto_telemetry_preflight([str(mp4)])
            assert tab._fit_path == str(manual_fit)

        with patch("src.gui.qt.tabs.load_tab.QFileDialog.getOpenFileName", return_value=(str(manual_gpx), "")):
            tab._select_telemetry()
            assert tab._user_selected_telemetry is True
            assert tab._gpx_path == str(manual_gpx)
            assert tab._fit_path == ""
    finally:
        tab.close()
        tab.deleteLater()


# ---------------------------------------------------------------------------
# 3. Priority 2: Local FIT match terminates search (ZERO remote calls)
# ---------------------------------------------------------------------------
def test_local_fit_terminates_search_zero_remote_calls(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    fit = tmp_path / "clip.fit"
    fit.write_bytes(b"fit")

    remote_mock = MagicMock(spec=ActivityProvider)
    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)

    with patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")), \
         patch("src.integrations.auto_telemetry_preflight.probe_fit_time_range", return_value=(now, now + timedelta(minutes=30), 1800.0)):
        matched = run_auto_telemetry_preflight(
            video_paths=[mp4],
            config={"auto_activity_source": "garmin"},
            on_status=lambda *_: None,
            provider_override=remote_mock,
        )
        assert matched is not None and matched.resolve() == fit.resolve()
        remote_mock.connect.assert_not_called()
        remote_mock.list_activities.assert_not_called()
        remote_mock.download_telemetry.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Priority 3: Asynchronous remote lookup via LoadTab (Garmin & Strava)
# ---------------------------------------------------------------------------
def test_garmin_remote_lookup_async_with_delay(qapp, tmp_path):
    from src.gui.qt.tabs.load_tab import LoadTab

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    cand = ActivityCandidate(
        activity_id="g101", provider="garmin", name="Garmin Ride", sport_type="cycling",
        start_dt=now, end_dt=now + timedelta(minutes=30), duration_s=1800.0, distance_m=15000.0,
    )
    downloaded = tmp_path / "downloaded.fit"
    downloaded.write_bytes(b"garmin_fit_data")

    remote_mock = MagicMock(spec=ActivityProvider)
    remote_mock.connect.return_value = True

    def slow_list(*args, **kwargs):
        time.sleep(0.12)
        return [cand]

    remote_mock.list_activities.side_effect = slow_list
    remote_mock.download_telemetry.return_value = downloaded

    tab = LoadTab()
    try:
        with patch.object(tab, "_get_integrations_config", return_value={"auto_activity_source": "garmin"}), \
             patch("src.integrations.auto_telemetry_preflight.GarminProvider", return_value=remote_mock), \
             patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")):
            t0 = time.perf_counter()
            tab.set_video_paths([str(mp4)], start_search=True)
            elapsed = time.perf_counter() - t0
            # Returns immediately without blocking UI thread
            assert elapsed < 0.1
            assert _wait_until(qapp, lambda: bool(tab._fit_path), timeout_s=3.0)
            assert Path(tab._fit_path).is_file()
            assert Path(tab._fit_path).read_bytes() == b"garmin_fit_data"
    finally:
        tab.close()
        tab.deleteLater()


def test_strava_remote_lookup_async(qapp, tmp_path):
    from src.gui.qt.tabs.load_tab import LoadTab

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    cand = ActivityCandidate(
        activity_id="s202", provider="strava", name="Strava Ride", sport_type="cycling",
        start_dt=now, end_dt=now + timedelta(minutes=30), duration_s=1800.0, distance_m=12000.0,
    )
    downloaded = tmp_path / "downloaded.gpx"
    downloaded.write_bytes(b"<gpx></gpx>")

    remote_mock = MagicMock(spec=ActivityProvider)
    remote_mock.connect.return_value = True
    remote_mock.list_activities.return_value = [cand]
    remote_mock.download_telemetry.return_value = downloaded

    tab = LoadTab()
    try:
        with patch.object(tab, "_get_integrations_config", return_value={"auto_activity_source": "strava", "strava_client_id": "999"}), \
             patch("src.integrations.auto_telemetry_preflight.StravaProvider", return_value=remote_mock), \
             patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")):
            tab.set_video_paths([str(mp4)], start_search=True)
            assert _wait_until(qapp, lambda: bool(tab._gpx_path), timeout_s=3.0)
            assert Path(tab._gpx_path).is_file()
            assert Path(tab._gpx_path).read_bytes() == b"<gpx></gpx>"
    finally:
        tab.close()
        tab.deleteLater()


# ---------------------------------------------------------------------------
# 5. User not logged in -> remote skipped & zero cross-provider fallback
# ---------------------------------------------------------------------------
def test_remote_skipped_when_not_logged_in(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")

    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    with patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")), \
         patch("src.integrations.credential_store.get_garmin_tokens", return_value=None), \
         patch("src.integrations.credential_store.is_mock_mode", return_value=False), \
         patch("src.integrations.garmin_connect.GarminProvider") as mock_garmin_cls:
        mock_garmin_cls.return_value.connect.return_value = False
        res = run_auto_telemetry_preflight(
            video_paths=[mp4],
            config={"auto_activity_source": "garmin"},
            on_status=lambda *_: None,
        )
        assert res is None
        mock_garmin_cls.return_value.list_activities.assert_not_called()


def test_zero_cross_provider_fallback_garmin_and_strava_failures(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)

    garmin_mock = MagicMock(spec=ActivityProvider)
    garmin_mock.connect.return_value = False
    with patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=2), 120.0, "exact")), \
         patch("src.integrations.auto_telemetry_preflight.StravaProvider") as mock_strava:
        res = run_auto_telemetry_preflight(
            video_paths=[mp4],
            config={"auto_activity_source": "garmin"},
            on_status=lambda *_: None,
            provider_override=garmin_mock,
        )
        assert res is None
        mock_strava.assert_not_called()

    strava_mock = MagicMock(spec=ActivityProvider)
    strava_mock.connect.return_value = False
    with patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=2), 120.0, "exact")), \
         patch("src.integrations.auto_telemetry_preflight.GarminProvider") as mock_garmin:
        res = run_auto_telemetry_preflight(
            video_paths=[mp4],
            config={"auto_activity_source": "strava", "strava_client_id": "123"},
            on_status=lambda *_: None,
            provider_override=strava_mock,
        )
        assert res is None
        mock_garmin.assert_not_called()


# ---------------------------------------------------------------------------
# 6. Stale request rejection on video switch, detach, and manual override
# ---------------------------------------------------------------------------
def test_stale_request_rejected_on_video_switch_and_detach(qapp, tmp_path):
    from src.gui.qt.tabs.load_tab import LoadTab

    mp4_a = tmp_path / "clip_a.mp4"
    mp4_a.write_bytes(b"a")
    mp4_b = tmp_path / "clip_b.mp4"
    mp4_b.write_bytes(b"b")
    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    cand_a = ActivityCandidate(
        activity_id="a1", provider="garmin", name="Ride A", sport_type="cycling",
        start_dt=now, end_dt=now + timedelta(minutes=30), duration_s=1800.0, distance_m=1000.0,
    )
    res_file_a = tmp_path / "result_a.fit"
    res_file_a.write_bytes(b"fit_a")

    gate = threading.Event()
    started = threading.Event()
    remote_mock = MagicMock(spec=ActivityProvider)
    remote_mock.connect.return_value = True
    remote_mock.list_activities.return_value = [cand_a]

    def gated_download(*args, **kwargs):
        started.set()
        gate.wait(timeout=1.5)
        return res_file_a

    remote_mock.download_telemetry.side_effect = gated_download

    tab = LoadTab()
    try:
        with patch.object(tab, "_get_integrations_config", return_value={"auto_activity_source": "garmin"}), \
             patch("src.integrations.auto_telemetry_preflight.GarminProvider", return_value=remote_mock), \
             patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")):
            tab.set_video_paths([str(mp4_a)], start_search=True)
            assert started.wait(timeout=1.5)
            gen_a = tab._autofit_gen

            # Switch to video B with remote off -> invalidates generation A
            with patch.object(tab, "_get_integrations_config", return_value={"auto_activity_source": "none"}):
                tab.set_video_paths([str(mp4_b)], start_search=True)
            gate.set()
            # Even if late signal arrives for generation A, it is ignored
            tab._on_autofit_matched(str(res_file_a), gen_a)
            qapp.processEvents()
            assert tab._fit_path == ""

            # Detach rejects late match as well
            tab._on_remove_telemetry()
            tab._on_autofit_matched(str(res_file_a), tab._autofit_gen)
            assert tab._fit_path == ""
    finally:
        gate.set()
        tab.close()
        tab.deleteLater()


def test_manual_override_wins_over_inflight_remote(qapp, tmp_path):
    from src.gui.qt.tabs.load_tab import LoadTab

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    manual_fit = tmp_path / "manual.fit"
    manual_fit.write_bytes(b"manual")
    res_remote = tmp_path / "remote.fit"
    res_remote.write_bytes(b"remote")

    now = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    cand = ActivityCandidate(
        activity_id="r9", provider="garmin", name="Ride", sport_type="cycling",
        start_dt=now, end_dt=now + timedelta(minutes=30), duration_s=1800.0, distance_m=1000.0,
    )

    gate = threading.Event()
    started = threading.Event()
    remote_mock = MagicMock(spec=ActivityProvider)
    remote_mock.connect.return_value = True
    remote_mock.list_activities.return_value = [cand]

    def gated_download(*args, **kwargs):
        started.set()
        gate.wait(timeout=1.5)
        return res_remote

    remote_mock.download_telemetry.side_effect = gated_download

    tab = LoadTab()
    try:
        with patch.object(tab, "_get_integrations_config", return_value={"auto_activity_source": "garmin"}), \
             patch("src.integrations.auto_telemetry_preflight.GarminProvider", return_value=remote_mock), \
             patch("src.multifile.probe_clip_time_interval", return_value=(now, now + timedelta(minutes=30), 1800.0, "exact")), \
             patch("src.gui.qt.tabs.load_tab.QFileDialog.getOpenFileName", return_value=(str(manual_fit), "")):
            tab.set_video_paths([str(mp4)], start_search=True)
            assert started.wait(timeout=1.5)
            gen_remote = tab._autofit_gen
            tab._select_telemetry()
            gate.set()
            tab._on_autofit_matched(str(res_remote), gen_remote)
            qapp.processEvents()
            assert tab._user_selected_telemetry is True
            assert tab._fit_path == str(manual_fit)
    finally:
        gate.set()
        tab.close()
        tab.deleteLater()


# ---------------------------------------------------------------------------
# 7. Runtime priority of valid data: FIT -> GPX -> GPMF
# ---------------------------------------------------------------------------
def test_runtime_source_priority_fit_then_gpx_then_gpmf():
    t0 = datetime(2026, 10, 2, 10, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(seconds=1)
    fit_speed = [(t0, 31.0), (t1, 32.0)]
    gpx_speed = [(t0, 21.0), (t1, 22.0)]
    gpmf_speed = [(t0, 11.0), (t1, 12.0)]

    gpmf_obj = SimpleNamespace(speed_samples=gpmf_speed, track_samples=[(t0, 52.1, 21.0), (t1, 52.1005, 21.0005)])
    gpx_obj = SimpleNamespace(gpx_speed_samples=gpx_speed, gpx_track_samples=[(t0, 52.2, 21.0), (t1, 52.2005, 21.0005)])

    # All three valid -> FIT wins
    assert resolve_samples_from_sources("speed", "auto", gpmf=gpmf_obj, fit_data={"speed": fit_speed}, gpx=gpx_obj) == fit_speed
    # FIT missing -> GPX wins over GPMF
    assert resolve_samples_from_sources("speed", "auto", gpmf=gpmf_obj, fit_data={}, gpx=gpx_obj) == gpx_speed
    # FIT & GPX missing -> GPMF used
    assert resolve_samples_from_sources("speed", "auto", gpmf=gpmf_obj, fit_data={}, gpx=SimpleNamespace(gpx_speed_samples=[])) == gpmf_speed

    # Same FIT -> GPX -> GPMF hierarchy for GPS tracks in TelemetryDataManager
    tm = TelemetryDataManager()
    tm.fit_gps_track = [(t0, 52.3, 21.0), (t1, 52.301, 21.001)]
    tm.gpx_gps_track = [(t0, 52.2, 21.0), (t1, 52.201, 21.001)]
    tm.gps_track = [(t0, 52.1, 21.0), (t1, 52.101, 21.001)]
    _, selected = tm.resolve_gps_track("auto")
    assert selected == "fit"

    tm.fit_gps_track = []
    _, selected = tm.resolve_gps_track("auto")
    assert selected == "gpx"

    tm.gpx_gps_track = []
    _, selected = tm.resolve_gps_track("auto")
    assert selected == "gpmf"


# ---------------------------------------------------------------------------
# 8. Governance test: Project loading contains NO blocking remote network calls
# ---------------------------------------------------------------------------
def test_project_load_contains_no_blocking_remote_wait():
    """Verify that project_mixin.py contains no blocking req.completed.wait() or synchronous remote imports."""
    mixin_path = Path(__file__).resolve().parent.parent / "src" / "gui" / "qt" / "_mixins" / "project_mixin.py"
    content = mixin_path.read_text(encoding="utf-8")
    assert "req.completed.wait" not in content, "Found blocking req.completed.wait in project_mixin.py!"
    assert "resolve_remote_activity(" not in content, "Found synchronous resolve_remote_activity in project_mixin.py!"
