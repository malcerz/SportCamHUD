"""P10.60F1: Map privacy persistence, first-use consent, and offline cache compliance tests."""

from __future__ import annotations

import io
import json
import sqlite3
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

import src.export_paths as ep
from src.gui.map_preload import MapContext, MapPreloadWorker
from src.gui.map_viewport_prefetch import preview_viewport_prefetch
from src.gui.qt import map_consent
from src.gui.qt.tabs.settings_tab import SettingsTab
from src.indicators.moving_map import _render_moving_map_indicator
from src.indicators.static_map import _render_static_map_indicator
from src.integrations import credential_store as store
from src.integrations.esri import EsriClient, EsriError
from src.map_renderer import download_tile as static_download_tile
from src.moving_map import (
    MovingMapRenderer,
    RouteTilePrefetcher,
    TileCache,
    _download_tile_raw,
    begin_export_map_network_lock,
    end_export_map_network_lock,
    is_map_network_allowed,
    is_user_map_network_allowed,
    lock_worker_map_network,
    set_map_network_allowed,
    sync_map_network_from_preferences,
)
from src import project_preparation as pp


def _png_bytes(color=(20, 60, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (256, 256), (*color, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _sample_track():
    t0 = datetime(2026, 8, 22, 10, 0, 0, tzinfo=timezone.utc)
    return [
        (t0, 52.2297, 21.0122),
        (t0 + timedelta(seconds=10), 52.2305, 21.0135),
        (t0 + timedelta(seconds=20), 52.2315, 21.0148),
    ]


@pytest.fixture
def isolated_map_env(tmp_path, monkeypatch):
    pref_file = tmp_path / "app_preferences.json"
    cache_dir = tmp_path / "map_cache"
    static_cache_dir = tmp_path / "static_map_cache"
    monkeypatch.setattr(ep, "preferences_path", lambda: pref_file)
    monkeypatch.setattr(ep, "load_map_tile_cache_dir", lambda: cache_dir)
    monkeypatch.setattr("src.map_renderer.CACHE_DIR", static_cache_dir)
    store.set_mock_mode(True)
    store._MOCK_STORE.clear()
    TileCache.clear_memory_cache()
    import src.moving_map as mm
    monkeypatch.setattr(mm, "_shared_cache", TileCache(cache_dir))
    monkeypatch.setattr(mm, "_export_map_network_lock_depth", 0)
    monkeypatch.setattr(mm, "_worker_map_network_locked", False)
    set_map_network_allowed(True)
    yield tmp_path, pref_file, cache_dir, static_cache_dir
    monkeypatch.setattr(mm, "_export_map_network_lock_depth", 0)
    monkeypatch.setattr(mm, "_worker_map_network_locked", False)
    set_map_network_allowed(True)
    store._MOCK_STORE.clear()
    store.set_mock_mode(False)


def test_unset_preference_is_never_treated_as_consent(isolated_map_env):
    _, pref_file, _, _ = isolated_map_env
    assert not pref_file.exists()
    assert ep.load_map_online_tiles_choice() is None
    assert ep.load_map_online_tiles_enabled() is False
    assert sync_map_network_from_preferences() is False
    assert is_map_network_allowed() is False
    assert is_user_map_network_allowed() is False


def test_export_lock_never_overwrites_disabled_user_preference(isolated_map_env):
    sync_map_network_from_preferences()  # False (unset -> False)
    ep.save_map_online_tiles_enabled(False)
    set_map_network_allowed(False)

    # 1. Normal export phase enter/exit
    with pp.export_phase("generic"):
        assert is_map_network_allowed() is False
        assert is_user_map_network_allowed() is False
    assert is_map_network_allowed() is False
    assert ep.load_map_online_tiles_enabled() is False

    # 2. Export error inside export_phase (and nested AMD lock)
    with pytest.raises(RuntimeError, match="boom"):
        with pp.export_phase("amd"):
            begin_export_map_network_lock()
            try:
                assert is_map_network_allowed() is False
                raise RuntimeError("boom")
            finally:
                end_export_map_network_lock()
    assert is_map_network_allowed() is False
    assert ep.load_map_online_tiles_enabled() is False

    # 3. Simulated STOP / repeated queue jobs
    for _ in range(3):
        begin_export_map_network_lock()
        end_export_map_network_lock()
    assert is_map_network_allowed() is False
    assert ep.load_map_online_tiles_enabled() is False

    # 4. When user explicitly enables online maps, export lock temporarily blocks then restores True
    ep.save_map_online_tiles_enabled(True)
    set_map_network_allowed(True)
    with pp.export_phase("intel"):
        assert is_map_network_allowed() is False
        assert is_user_map_network_allowed() is True
    assert is_map_network_allowed() is True
    assert ep.load_map_online_tiles_enabled() is True


def test_worker_lock_stays_closed_permanently():
    import src.moving_map as mm
    orig_depth = mm._export_map_network_lock_depth
    orig_worker = mm._worker_map_network_locked
    orig_user = mm._map_network_allowed
    try:
        mm._export_map_network_lock_depth = 0
        mm._worker_map_network_locked = False
        set_map_network_allowed(True)
        pp.enter_worker_export_phase("test_worker")
        assert is_map_network_allowed() is False
        # Even if something calls set_map_network_allowed(True), worker remains locked
        set_map_network_allowed(True)
        assert is_map_network_allowed() is False
    finally:
        pp.contract.end_export()
        mm._export_map_network_lock_depth = orig_depth
        mm._worker_map_network_locked = orig_worker
        mm._map_network_allowed = orig_user


@pytest.mark.parametrize("style", ["osm", "light_all", "satellite", "custom"])
def test_zero_network_requests_across_all_providers_when_disabled(isolated_map_env, style):
    store.save_map_api_key("esri", "synthetic-esri-key")
    store.save_map_api_key("carto", "synthetic-carto-key")
    ep.save_map_online_tiles_enabled(False)
    sync_map_network_from_preferences()
    assert is_map_network_allowed() is False

    track = _sample_track()
    client = EsriClient()
    client._validated_key = None

    with patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden!")) as m_open, \
         patch.object(preview_viewport_prefetch.opener, "open", side_effect=AssertionError("Prefetch call forbidden!")) as m_pref:

        # 1. Direct download helpers
        assert _download_tile_raw(14, 9148, 5390, style) is None
        assert static_download_tile(14, 9148, 5390, style=style, download=True) is None
        if style == "satellite":
            with pytest.raises(EsriError):
                client.tile(14, 9148, 5390)
            assert client.fetch_tiles([(14, 9148, 5390)]) == 0
            ok, _ = client.test_connection()
            assert ok is False

        # 2. ProjectMapPreparation (MP4 + FIT load)
        mgr = pp.ProjectMapPreparation()
        req = pp.MapRequirement(
            key="track_map",
            provider=style,
            style=style,
            tiles=[(14, 9148, 5390), (14, 9149, 5390)],
            per_consumer={"preview": 2},
        )
        ok, msg = mgr._prepare_profiled([req], lambda: True, lambda *_: None)
        assert ok is True
        assert "cache" in msg.lower() or msg == ""

        # 3. MapPreloadWorker
        ctx = MapContext()
        worker = MapPreloadWorker(ctx, track, provider=style, generation=1)
        worker._run()

        # 4. RouteTilePrefetcher
        pf = RouteTilePrefetcher([(14, 9148, 5390)], style=style)
        assert pf.wait_for_tile(14, 9148, 5390, timeout=0.1) is None

        # 5. Moving map & static map HUD preview rendering (sync & async)
        layout = {
            "indicators": {
                "track_map": {
                    "enabled": True,
                    "form": "map",
                    "x": 0.1,
                    "y": 0.1,
                    "size": 0.2,
                    "zoom": 14,
                    "map_style": style,
                    "map_orientation": "north_up",
                }
            }
        }
        img, _, _, _ = _render_moving_map_indicator(
            1280, 720, layout, "", "track_map", None, "", "",
            layout["indicators"]["track_map"], 720, 2, 1.0, None, 0, 1, 0, 2, 180, 1.0,
            gps_track=track, target_dt=track[0][0], async_map=True,
        )
        assert img is not None
        simg, _, _, _ = _render_static_map_indicator(
            1280, 720, layout, "", "track_map", None, "", "",
            {**layout["indicators"]["track_map"], "form": "static_map"},
            720, 2, 1.0, None, 0, 1, 0, 2, 180, 1.0,
            gps_track=track, target_dt=track[0][0], async_map=True,
        )
        assert simg is not None

        m_open.assert_not_called()
        m_pref.assert_not_called()

    # API keys and preferences remain intact
    assert store.get_map_api_key("esri") == "synthetic-esri-key"
    assert store.get_map_api_key("carto") == "synthetic-carto-key"
    assert ep.load_map_online_tiles_enabled() is False


def test_first_use_consent_only_when_map_needs_network_and_persists(isolated_map_env):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    assert app is not None

    track = _sample_track()
    no_map_layout = {"indicators": {"speed": {"enabled": True, "form": "text"}}}
    esri_no_key_layout = {"indicators": {"track_map": {"enabled": True, "form": "map", "map_style": "satellite"}}}
    osm_layout = {"indicators": {"track_map": {"enabled": True, "form": "map", "map_style": "osm"}}}

    prompts = []

    def fake_prompt_cache_only(_parent):
        prompts.append("prompted")
        return False

    # 1. No map in layout -> no dialog
    assert map_consent.ensure_map_network_consent_for_layout(None, no_map_layout, track, prompt_fn=fake_prompt_cache_only) is False
    assert len(prompts) == 0
    assert ep.load_map_online_tiles_choice() is None

    # 2. Esri default layout without Esri key -> never connects, no dialog
    assert map_consent.ensure_map_network_consent_for_layout(None, esri_no_key_layout, track, prompt_fn=fake_prompt_cache_only) is False
    assert len(prompts) == 0
    assert ep.load_map_online_tiles_choice() is None

    # 3. OSM layout with GPS -> prompts once, saves False ("Korzystaj tylko z lokalnego cache")
    assert map_consent.ensure_map_network_consent_for_layout(None, osm_layout, track, prompt_fn=fake_prompt_cache_only) is False
    assert len(prompts) == 1
    assert ep.load_map_online_tiles_choice() is False
    assert is_map_network_allowed() is False

    # 4. Subsequent calls / restarts / exports NEVER re-prompt
    assert map_consent.ensure_map_network_consent_for_layout(None, osm_layout, track, prompt_fn=fake_prompt_cache_only) is False
    assert len(prompts) == 1
    assert sync_map_network_from_preferences() is False
    assert is_map_network_allowed() is False


def test_settings_re_enable_preserves_cache_and_keys_and_persists_across_restart(isolated_map_env):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])

    _, pref_file, cache_dir, _ = isolated_map_env
    store.save_map_api_key("esri", "kept-esri-key")
    cache = TileCache(cache_dir)
    cache.put(14, 1, 2, "osm", _png_bytes((10, 120, 40)), cached_at=time.time())

    # Start disabled
    ep.save_map_online_tiles_enabled(False)
    sync_map_network_from_preferences()

    tab = SettingsTab()
    try:
        assert tab.chk_map_online_tiles.isChecked() is False
        # Re-enable in Settings
        tab.chk_map_online_tiles.setChecked(True)
        assert ep.load_map_online_tiles_enabled() is True
        assert is_map_network_allowed() is True
        assert store.get_map_api_key("esri") == "kept-esri-key"
        assert cache.has(14, 1, 2, "osm") is True

        # Disable again and simulate restart
        tab.chk_map_online_tiles.setChecked(False)
        assert ep.load_map_online_tiles_enabled() is False
        assert is_map_network_allowed() is False
    finally:
        tab.shutdown()

    # Simulated restart: fresh read from app_preferences.json
    assert json.loads(pref_file.read_text(encoding="utf-8"))["map_online_tiles_enabled"] is False
    set_map_network_allowed(True)  # dirty memory state before restart sync
    assert sync_map_network_from_preferences() is False
    assert is_map_network_allowed() is False


def test_cache_only_respects_provider_terms_and_esri_freshness(isolated_map_env):
    _, _, cache_dir, _ = isolated_map_env
    store.save_map_api_key("esri", "esri-key-1")
    cache = TileCache(cache_dir)
    now = time.time()
    tile = _png_bytes((40, 80, 160))

    # Populate valid cached tiles
    cache.put(14, 10, 20, "osm", tile, cached_at=now - 3600)                      # valid (< 7d)
    cache.put(14, 10, 20, "light_all", tile, cached_at=now - 10 * 86400)          # valid (< 30d)
    cache.put(14, 11, 20, "light_all", tile, cached_at=now - 31 * 86400)          # expired CARTO (> 30d)
    cache.put(14, 10, 20, "custom", tile, cached_at=now - 90 * 86400)             # valid indefinitely
    cache.put(14, 10, 20, "satellite", tile, cached_at=now - 60, expires_at=now + 600)     # Esri HTTP-fresh
    cache.put(14, 11, 20, "satellite", tile, cached_at=now - 3600, expires_at=now - 60)    # Esri HTTP-expired

    # Switch to explicit offline / cache-only mode
    ep.save_map_online_tiles_enabled(False)
    sync_map_network_from_preferences()
    TileCache.clear_memory_cache()

    assert cache.get(14, 10, 20, "osm") is not None
    assert cache.get(14, 10, 20, "light_all") is not None
    assert cache.get(14, 11, 20, "light_all") is None  # CARTO > 30d denied
    assert cache.get(14, 10, 20, "custom") is not None

    # Esri (allows_offline_cache=False, allows_http_cache=True):
    # HTTP-fresh tile is usable; HTTP-expired tile is NOT reused as 30-day offline archive when offline.
    assert cache.get(14, 10, 20, "satellite") is not None
    assert cache.get(14, 11, 20, "satellite") is None

    # Attribution preserved
    renderer = MovingMapRenderer(_sample_track(), zoom=14, style="light_all")
    with patch("urllib.request.urlopen", side_effect=AssertionError("No network!")):
        out = renderer.render(0.0, 256, 256, download_missing=True)
        assert out.size == (256, 256)


def test_export_queue_and_restart_preserve_disabled_map_preference(isolated_map_env):
    from src.gui.export_queue import ExportJob, ExportQueue

    tmp_path, pref_file, _, _ = isolated_map_env
    ep.save_map_online_tiles_enabled(False)
    sync_map_network_from_preferences()
    assert is_map_network_allowed() is False

    q = ExportQueue(appdata_dir=tmp_path)

    def fake_render_cb(job: ExportJob) -> None:
        q.notify_render_started(job.job_id)
        try:
            enc = (job.options or {}).get("encoder", "generic")
            with pp.export_phase(enc):
                assert is_map_network_allowed() is False
                if job.job_id == "job_err":
                    raise RuntimeError("simulated export failure")
                if job.job_id == "job_stop":
                    q.notify_render_done(job.job_id, success=False, cancelled=True)
                    return
                q.notify_render_done(job.job_id, success=True, output_path=job.output_path)
        except Exception as exc:
            q.notify_render_done(job.job_id, success=False, error_message=str(exc))

    q.set_render_callback(fake_render_cb)
    q.add_job(ExportJob(job_id="job_ok", video_paths=["a.mp4"], output_path=str(tmp_path / "ok.mp4"), options={"encoder": "generic"}))
    q.add_job(ExportJob(job_id="job_err", video_paths=["b.mp4"], output_path=str(tmp_path / "err.mp4"), options={"encoder": "amd"}))
    q.add_job(ExportJob(job_id="job_stop", video_paths=["c.mp4"], output_path=str(tmp_path / "stop.mp4"), options={"encoder": "generic"}))

    q.start()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        jobs = {j.job_id: j.render_status for j in q.get_jobs()}
        if all(jobs[k] in ("done", "error", "cancelled") for k in jobs):
            break
        time.sleep(0.05)
    q.stop()

    jobs = {j.job_id: j.render_status for j in q.get_jobs()}
    assert jobs["job_ok"] == "done"
    assert jobs["job_err"] == "error"
    assert jobs["job_stop"] == "cancelled"

    # Retry errored job while staying offline
    assert q.requeue_job("job_err") is True
    assert ep.load_map_online_tiles_enabled() is False
    assert is_map_network_allowed() is False
    assert json.loads(pref_file.read_text(encoding="utf-8"))["map_online_tiles_enabled"] is False

