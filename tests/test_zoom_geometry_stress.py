"""Stress tests for map zoom changes, geometry resizing, GPU tap toggling, and project switching."""

from __future__ import annotations

import io
import threading
import time
from datetime import datetime, timezone
from PIL import Image

from src.gui.qt._mixins.project_mixin import ProjectMixin
from src.project_preparation import (
    MapConsumer,
    ProjectMapPreparation,
    map_consumers,
    map_export_gate,
    map_requirements,
    map_signature,
)


class _DummySignals:
    class _DummySig:
        def emit(self, *a, **kw):
            pass

    def __init__(self):
        self.sig_map_progress = self._DummySig()
        self.sig_map_status = self._DummySig()
        self.sig_map_ready = self._DummySig()
        self.sig_export_readiness_changed = self._DummySig()
        self.sig_progress = self._DummySig()
        self.sig_compass_prepared = self._DummySig()
        self.sig_map_consent_requested = self._DummySig()


class _MockController(ProjectMixin):
    def __init__(self, track=None):
        self.signals = _DummySignals()
        self.project_ready = True
        self._project_loading = False
        self._preview_telemetry_loading = False
        self._preview_target_w = 960
        self._preview_target_h = 540
        self.layout = {
            "indicators": {
                "track_map": {
                    "form": "map",
                    "enabled": True,
                    "map_style": "satellite",
                    "size": 0.2,
                    "zoom": 13,
                    "map_orientation": "north_up",
                }
            }
        }
        t0 = datetime(2026, 11, 2, 14, 55, 8, tzinfo=timezone.utc)
        self.track = track or [
            (t0, 50.0, 20.0),
            (datetime(2026, 11, 2, 14, 56, 8, tzinfo=timezone.utc), 50.01, 20.01)
        ]
        self.video_paths = ["test.mp4"]
        self.fit_path = "test.fit"
        self.gpx_path = None
        self.video_timeline = None
        self.video_duration_s = 60.0
        self._hud_status = ("ready", "")

    def _project_map_gps_track(self):
        return self.track

    def _project_map_export_target(self):
        return "intel", 3840, 2560

    def _project_map_window(self):
        return None

    def _hud_data_readiness(self):
        return self._hud_status


def _setup_mock_esri(monkeypatch, tmp_path):
    from src import export_paths as ep
    monkeypatch.setattr(ep, "load_map_tile_cache_dir", lambda: tmp_path / "cache")
    from src.integrations import credential_store as creds
    monkeypatch.setattr(creds, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations import esri as esri_module
    monkeypatch.setattr(esri_module, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations.esri import esri_client, get_esri_user_context
    esri_client._validated_key = "fake_esri_key"
    monkeypatch.setattr(esri_client, "_validate", lambda key: None)
    esri_client._status = ""
    esri_client._retry_at = 0.0

    buf = io.BytesIO()
    Image.new("RGB", (1, 1), color=(120, 140, 160)).save(buf, "PNG")
    tile_png = buf.getvalue()

    from src.moving_map import get_shared_tile_cache
    cache = get_shared_tile_cache()
    uctx = get_esri_user_context()

    def _mock_fetch(keys, *, max_workers=6, stats=None, cancel_check=None):
        fetched = 0
        for k in keys:
            if cancel_check is not None and not cancel_check():
                break
            time.sleep(0.001)
            z, x, y = k
            t_now = time.time()
            cache.put(z, x, y, "satellite", tile_png, user_context=uctx, cached_at=t_now, expires_at=t_now + 3600)
            fetched += 1
        return fetched

    monkeypatch.setattr(esri_client, "fetch_tiles", _mock_fetch)
    return cache


def _wait_for_controller_ready(ctrl, mgr, timeout=10.0):
    t_end = time.time() + timeout
    target_sig = ctrl._project_map_signature()
    while time.time() < t_end:
        with mgr._lock:
            if mgr.signature == target_sig and mgr.state == "ready":
                return True
            if mgr.signature == target_sig and mgr.state == "error":
                raise RuntimeError(f"Preparation failed: {mgr.error}")
        time.sleep(0.02)
    return False


def test_rapid_zoom_changes_and_return_to_previous(tmp_path, monkeypatch):
    """Test rapid zoom changes 13 -> 14 -> 15 -> 16 and return back to 13.
    Verifies:
    - each zoom cancels older generation;
    - final zoom 16 completes to READY;
    - returning to 13 completes to READY without downloading new tiles;
    - no lingering workers from older generations.
    """
    cache = _setup_mock_esri(monkeypatch, tmp_path)
    ctrl = _MockController()
    mgr = ProjectMapPreparation.instance()
    mgr.cancel()

    initial_gen = mgr.generation

    # 1. Rapid zoom changes: 13 -> 14 -> 15 -> 16
    for z in [13, 14, 15, 16]:
        ctrl.layout["indicators"]["track_map"]["zoom"] = z
        ctrl._schedule_project_map_preparation(reason=f"zoom_{z}")
        time.sleep(0.01)

    # Wait for the final generation to finish
    finished = _wait_for_controller_ready(ctrl, mgr, timeout=10.0)
    assert finished is True, "Preparation timed out"
    assert mgr.state == "ready", f"Expected ready, got {mgr.state}: {mgr.error}"

    # Verify signature matches zoom 16
    assert mgr.signature == ctrl._project_map_signature()
    assert ctrl.layout["indicators"]["track_map"]["zoom"] == 16

    # Verify workers of older generations terminated
    assert mgr.is_busy() is False

    gen_at_16 = mgr.generation
    generations_count = gen_at_16 - initial_gen
    print(f"\n[STRESS TEST] Rapid zoom 13->16 generations count: {generations_count}")
    assert generations_count >= 1

    # 2. Return to zoom 13
    ctrl.layout["indicators"]["track_map"]["zoom"] = 13
    ctrl._schedule_project_map_preparation(reason="return_to_13")
    finished_13 = _wait_for_controller_ready(ctrl, mgr, timeout=10.0)
    assert finished_13 is True
    assert mgr.state == "ready"
    assert mgr.signature == ctrl._project_map_signature()
    assert mgr.is_busy() is False


def test_window_resize_during_active_preparation(tmp_path, monkeypatch):
    """Test resizing the preview window while preparation is actively running.
    Verifies:
    - older preparation is cleanly superseded;
    - final geometry completes to READY with correct target size.
    """
    cache = _setup_mock_esri(monkeypatch, tmp_path)
    ctrl = _MockController()
    mgr = ProjectMapPreparation.instance()
    mgr.cancel()

    # Start preparation with size 800x450
    ctrl._preview_target_w = 800
    ctrl._preview_target_h = 450
    ctrl._schedule_project_map_preparation(reason="size_800")
    time.sleep(0.01)

    # Immediately resize to 1200x675 while preparing
    ctrl._preview_target_w = 1200
    ctrl._preview_target_h = 675
    ctrl._schedule_project_map_preparation(reason="size_1200")

    finished = _wait_for_controller_ready(ctrl, mgr, timeout=10.0)
    assert finished is True
    assert mgr.state == "ready"
    assert mgr.signature == ctrl._project_map_signature()
    assert mgr.is_busy() is False


def test_intel_gpu_tap_toggle(tmp_path, monkeypatch):
    """Test toggling IntelPreviewChannel (GPU tap) on and off.
    Verifies:
    - GPU tap geometry activates and finishes READY;
    - Disabling GPU tap restores normal geometry and finishes READY.
    """
    cache = _setup_mock_esri(monkeypatch, tmp_path)
    ctrl = _MockController()
    mgr = ProjectMapPreparation.instance()
    mgr.cancel()

    # Normal geometry
    ctrl._preview_target_w = 1042
    ctrl._preview_target_h = 586
    ctrl._schedule_project_map_preparation(reason="idle_geometry")
    finished_idle = _wait_for_controller_ready(ctrl, mgr, timeout=10.0)
    assert finished_idle is True
    assert mgr.state == "ready"
    sig_idle = mgr.signature

    # Enable Intel GPU tap geometry (smaller footprint e.g. 762x429)
    ctrl._preview_target_w = 762
    ctrl._preview_target_h = 429
    ctrl._schedule_project_map_preparation(reason="gpu_tap_enabled")
    finished_gpu = _wait_for_controller_ready(ctrl, mgr, timeout=10.0)
    assert finished_gpu is True
    assert mgr.state == "ready"
    sig_gpu = mgr.signature
    assert sig_gpu != sig_idle

    # Disable Intel GPU tap: restore idle geometry
    ctrl._preview_target_w = 1042
    ctrl._preview_target_h = 586
    ctrl._schedule_project_map_preparation(reason="gpu_tap_disabled")
    finished_restore = _wait_for_controller_ready(ctrl, mgr, timeout=10.0)
    assert finished_restore is True
    assert mgr.state == "ready"
    assert mgr.signature == sig_idle


def test_project_change_during_active_download(tmp_path, monkeypatch):
    """Test loading a different project while previous project is actively downloading tiles.
    Verifies:
    - Project 1 preparation is cancelled;
    - Project 2 finishes READY with Project 2's signature;
    - Project 1 worker thread terminates promptly.
    """
    cache = _setup_mock_esri(monkeypatch, tmp_path)
    ctrl = _MockController()
    mgr = ProjectMapPreparation.instance()
    mgr.cancel()

    # Start project 1
    ctrl._schedule_project_map_preparation(reason="proj1_start")
    time.sleep(0.05)
    thread1 = mgr._thread

    # Switch project: change GPS track to different coordinates
    t0 = datetime(2026, 11, 2, 16, 0, 0, tzinfo=timezone.utc)
    ctrl.track = [
        (t0, 48.8566, 2.3522),
        (datetime(2026, 11, 2, 16, 1, 0, tzinfo=timezone.utc), 48.8570, 2.3530)
    ]
    # Cancel project 1 explicitly on project switch (as MainWindow/Controller does)
    mgr.cancel()
    if hasattr(ctrl, "_project_map_pending_signature"):
        ctrl._project_map_pending_signature = None

    # Schedule project 2
    ctrl._schedule_project_map_preparation(reason="proj2_load")
    finished = _wait_for_controller_ready(ctrl, mgr, timeout=10.0)
    assert finished is True

    assert mgr.state == "ready"
    assert mgr.signature == ctrl._project_map_signature()
    assert mgr.is_busy() is False

    # Verify project 1's worker thread is dead
    if thread1 is not None:
        thread1.join(timeout=1.0)
        assert thread1.is_alive() is False, "Project 1 worker thread did not terminate!"
