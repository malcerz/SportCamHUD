"""Test preview resize and background download independence from export readiness."""

from __future__ import annotations

import io
import time
from datetime import datetime, timezone
from PIL import Image

from src.gui.qt._mixins.project_mixin import ProjectMixin
from src.project_preparation import (
    MapConsumer,
    ProjectMapPreparation,
    map_export_gate,
    map_requirements,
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
        self.sig_map_consent_requested = self._DummySig()


class _TestController(ProjectMixin):
    def __init__(self):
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
                    "zoom": 14,
                    "map_orientation": "north_up",
                }
            }
        }
        t0 = datetime(2026, 11, 2, 14, 55, 8, tzinfo=timezone.utc)
        self.track = [(t0, 50.0, 20.0), (datetime(2026, 11, 2, 14, 56, 8, tzinfo=timezone.utc), 50.01, 20.01)]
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


def test_export_readiness_independent_from_preview_resize(tmp_path, monkeypatch):
    from src import export_paths as ep
    monkeypatch.setattr(ep, "load_map_tile_cache_dir", lambda: tmp_path / "cache")
    from src.integrations import credential_store as creds
    monkeypatch.setattr(creds, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations import esri as esri_module
    monkeypatch.setattr(esri_module, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations.esri import esri_client, get_esri_user_context
    esri_client._validated_key = "fake_esri_key"

    ctrl = _TestController()
    mgr = ProjectMapPreparation.instance()

    reqs_export = map_requirements(ctrl.layout, ctrl.track, [MapConsumer("export:intel", 2560)])
    export_tiles = reqs_export[0].tiles

    buf = io.BytesIO()
    Image.new("RGB", (1, 1), color=(100, 150, 200)).save(buf, "PNG")
    valid_png = buf.getvalue()

    from src.moving_map import get_shared_tile_cache
    cache = get_shared_tile_cache()
    uctx = get_esri_user_context()
    t_now = time.time()
    for z, x, y in export_tiles:
        cache.put(z, x, y, "satellite", valid_png, user_context=uctx,
                  cached_at=t_now, expires_at=t_now + 3600)

    # Export gate confirms all export tiles are present
    gate_ok, _, _ = map_export_gate(ctrl.layout, ctrl.track, "intel", 3840, hud_w=2560)
    assert gate_ok is True

    # 1. Initial state ready
    sig1 = ctrl._project_map_signature()
    mgr.signature = sig1
    mgr.state = "ready"
    assert ctrl.export_readiness_state() == ("ready", "")

    # 2. Preview resize does NOT downgrade export readiness when export tiles are complete
    ctrl._preview_target_w = 400
    assert ctrl._project_map_signature() != sig1
    assert ctrl.export_readiness_state() == ("ready", "")

    # 3. Preview background fetch error does NOT block export readiness
    mgr.state = "error"
    mgr.error = "Preview network error"
    assert ctrl.export_readiness_state() == ("ready", "")

    # 4. HUD model readiness is NEVER bypassed
    ctrl._hud_status = ("preparing", "analiza klatek HUD")
    assert ctrl.export_readiness_state() == ("preparing", "analiza klatek HUD")
    ctrl._hud_status = ("ready", "")

    # 5. Missing export tiles correctly reports failure/preparing
    deadline = time.monotonic() + 10.0  # the preparation started by the resize in step 2 must not
    while mgr.is_busy() and time.monotonic() < deadline:  # overwrite the state set below
        time.sleep(0.01)
    assert not mgr.is_busy()
    cache.clear()
    gate_ok, message, _ = map_export_gate(ctrl.layout, ctrl.track, "intel", 3840, hud_w=2560)
    assert gate_ok is False
    assert f"brak {len(export_tiles)} kafelków mapy" in message
    mgr.signature = ctrl._project_map_signature()
    mgr.state, mgr.error = "error", "Preview network error"
    state, reason = ctrl.export_readiness_state()
    assert state == "failed"
    assert "mapa" in reason
