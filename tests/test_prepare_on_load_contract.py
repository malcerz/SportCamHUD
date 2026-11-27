"""Prepare-on-load contract: exact map tiles, async preparation, offline export.

Synthetic credentials and a mocked Esri transport only; nothing reaches the
network.  The geometry tests drive the real ``MovingMapRenderer`` and record
every tile it asks for.
"""
import io
import random
import threading
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from src.integrations import credential_store as store
from src.integrations import esri
from src.integrations.esri import EsriClient, EsriError
from src import project_preparation as pp
from src.moving_map import MovingMapRenderer, set_map_network_allowed


@pytest.fixture(autouse=True)
def credentials():
    previous = store._FORCE_MOCK
    store.set_mock_mode(True)
    store._MOCK_STORE.clear()
    store.save_map_api_key("esri", "synthetic-session-key")
    yield
    store._MOCK_STORE.clear()
    store.set_mock_mode(previous)
    set_map_network_allowed(True)


def _jpeg(color=(10, 40, 90)):
    raw = io.BytesIO()
    Image.new("RGB", (256, 256), color).save(raw, "JPEG")
    return raw.getvalue()


def _client(monkeypatch, requests=None, fail=None):
    client = EsriClient()
    client._validated_key = "synthetic-session-key"
    client._status = "Połączono"
    client.attribution = "Powered by Esri | test"
    data = _jpeg()
    lock = threading.Lock()

    def fetch(url, key, extra_headers=None, return_headers=False, **kwargs):
        pp.contract.guard_network("esri") if pp.contract.export_active else None
        if fail is not None and fail(url):
            raise EsriError("Brak internetu lub błąd połączenia z Esri")
        with lock:
            if requests is not None:
                requests.append(url)
        return (data, {"Cache-Control": "public, max-age=86400"}) if return_headers else data

    monkeypatch.setattr(client, "_request", fetch)
    monkeypatch.setattr(esri, "esri_client", client)
    return client


def _track(n=240, step_s=1.0, lat0=52.2297, lon0=21.0122, dlat=0.00045, dlon=0.0007):
    t0 = datetime(2026, 10, 16, 11, 0, 0, tzinfo=timezone.utc)
    return [(t0 + timedelta(seconds=i * step_s), lat0 + dlat * i + 0.0002 * random.random(),
             lon0 + dlon * i) for i in range(n)]


def _layout(style="satellite", orientation="track_up", zoom=13, size=15.0):
    return {"indicators": {"track_map": {
        "form": "map", "enabled": True, "map_style": style, "map_orientation": orientation,
        "zoom": zoom, "size": size, "x": 10.0, "y": 30.0}}}


class _RecordingCache:
    def __init__(self):
        self.keys = set()
        self.tile = Image.new("RGBA", (256, 256), (1, 2, 3, 255))

    def get(self, z, x, y, style):
        self.keys.add((z, x, y))
        return self.tile


@pytest.mark.parametrize("consumer", [
    pp.MapConsumer("preview", pp.preview_canvas_bucket(1500)),
    pp.MapConsumer("preview-small", 980),
    pp.export_consumer("intel", 3840),
    pp.export_consumer("amd", 3840),
    pp.export_consumer("cpu", 1920),
    pp.export_consumer("nvidia", 3840),
    pp.export_consumer("nvidia_native", 3840),
])
@pytest.mark.parametrize("orientation", ["track_up", "north_up"])
def test_requirements_cover_every_rendered_grid(consumer, orientation):
    """Every tile the real renderer draws for any frame is in the prepared set."""
    random.seed(7)
    track = _track()
    layout = _layout(orientation=orientation)
    cfg = layout["indicators"]["track_map"]
    reqs = pp.map_requirements(layout, track, [consumer])
    required = set(reqs[0].tiles)
    zoom, _ = pp._consumer_geometry(consumer, cfg)
    from src.indicators.helpers import s
    from src.indicators.moving_map import _map_render_plan
    plan = _map_render_plan(consumer.canvas_w, int(s(cfg["size"], consumer.canvas_w)), cfg["zoom"])
    renderer = MovingMapRenderer(track, zoom=zoom, style="satellite")
    recorder = _RecordingCache()
    renderer._cache = recorder
    dur = (track[-1][0] - track[0][0]).total_seconds()
    for ts in [0.0, dur] + [random.uniform(-5, dur + 5) for _ in range(120)]:
        heading = random.uniform(0, 360)
        renderer._grid_cache_key = None
        if orientation == "track_up":
            renderer.render_track_up(ts, plan["working_size"], heading=heading, download_missing=False)
        else:
            renderer.render(ts, plan["working_size"], plan["working_size"], download_missing=False)
    assert recorder.keys, "renderer drew no tiles"
    assert recorder.keys <= required, sorted(recorder.keys - required)[:5]


def test_window_limits_tiles_to_the_video_and_signature_ignores_other_widgets():
    track = _track(n=2000)
    layout = _layout()
    consumers = [pp.export_consumer("intel", 3840)]
    full = pp.map_requirements(layout, track, consumers)[0].tiles
    window = (track[100][0], track[160][0])
    part = pp.map_requirements(layout, track, consumers, window)[0].tiles
    assert 0 < len(part) < len(full)
    assert set(part) <= set(full)
    sig = pp.map_signature(layout, track, consumers, window)
    layout2 = _layout()
    layout2["indicators"]["speed_text"] = {"form": "text", "font_size": 9}
    assert pp.map_signature(layout2, track, consumers, window) == sig
    layout3 = _layout(zoom=14)
    assert pp.map_signature(layout3, track, consumers, window) != sig


def test_prepare_once_then_incremental_and_offline_export(monkeypatch):
    requests = []
    client = _client(monkeypatch, requests)
    track = _track()
    layout = _layout()
    window = (track[0][0], track[-1][0])
    mgr = pp.ProjectMapPreparation()
    progress = []
    consumers = [pp.export_consumer("intel", 3840)]
    reqs = pp.map_requirements(layout, track, consumers, window)
    sig = pp.map_signature(layout, track, consumers, window)
    assert mgr.schedule(sig, reqs, on_progress=lambda d, t: progress.append((d, t)))
    assert mgr.wait(10) and mgr.state == "ready"
    first = len(requests)
    assert first == len(set(requests)) == len(reqs[0].tiles)
    assert progress[-1] == (len(reqs[0].tiles), len(reqs[0].tiles))
    # Same signature: no new work, no new requests.
    assert not mgr.schedule(sig, reqs)
    assert len(requests) == first
    # Export target change (H): only the tiles that are actually new.
    consumers2 = consumers + [pp.MapConsumer("preview", pp.preview_canvas_bucket(1200))]
    reqs2 = pp.map_requirements(layout, track, consumers2, window)
    assert mgr.schedule(pp.map_signature(layout, track, consumers2, window), reqs2)
    assert mgr.wait(10) and mgr.state == "ready"
    assert len(requests) - first == len(set(reqs2[0].tiles) - set(reqs[0].tiles))
    # Offline after READY (C/D/E): export phase refuses the network, the gate
    # and the export processes still get every tile.
    with pp.export_phase("test-export"):
        ok, message, gate_reqs = pp.map_export_gate(layout, track, "intel", 3840, window)
        assert ok, message
        with pytest.raises(EsriError):
            client.fetch_tiles([(13, 1, 1)]) or client.tile(13, 1, 1, force=True)
        seed = pp.export_map_seed(gate_reqs)
        worker = EsriClient()
        monkeypatch.setattr(worker, "_request", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("network")))
        assert worker.apply_session_seed(seed) == len(gate_reqs[0].tiles)
        assert all(worker.cached_image(*t) is not None for t in gate_reqs[0].tiles[:20])
        assert worker.pinned_count() == len(gate_reqs[0].tiles)
        summary = pp.contract.summary()
    assert summary["network_attempts"] >= 1
    assert pp.contract.summary()["active"] is False


def test_failed_preparation_reports_before_export(monkeypatch):
    client = _client(monkeypatch, fail=lambda url: "/tile/" in url)
    track = _track(n=40)
    layout = _layout()
    consumers = [pp.export_consumer("intel", 3840)]
    reqs = pp.map_requirements(layout, track, consumers)
    mgr = pp.ProjectMapPreparation()
    monkeypatch.setattr(pp, "_MAX_ROUNDS", 1)
    monkeypatch.setattr(pp, "_accepted_missing", set())
    # P10.53B: unavailable tiles never fail the project or the export.  The
    # preparation ends READY with a user-facing warning; the export draws the
    # route and every prepared tile, the attempted-but-missing ones without
    # imagery (not a contract violation).
    mgr.schedule(pp.map_signature(layout, track, consumers, None), reqs)
    assert mgr.wait(15)
    assert mgr.state == "ready" and mgr.error == ""
    assert "niedostępnych" in mgr.warning and mgr.missing == sum(len(r.tiles) for r in reqs)
    monkeypatch.setattr(pp.ProjectMapPreparation, "_instance", mgr)
    ok, message, gate_reqs = pp.map_export_gate(layout, track, "intel", 3840)
    assert ok and "niekompletna" in message
    seed = pp.export_map_seed(gate_reqs)
    assert len(seed["accepted_missing"]) == mgr.missing
    tile = reqs[0].tiles[0]
    pp.contract.begin_export("test")
    try:
        pp.contract.note_map_miss(reqs[0].style, tile)
        assert pp.contract.map_misses() == 0
    finally:
        pp.contract.end_export()


def test_unattempted_missing_tiles_still_block_export(monkeypatch):
    _client(monkeypatch)
    track = _track(n=40)
    layout = _layout()
    monkeypatch.setattr(pp, "_accepted_missing", set())
    mgr = pp.ProjectMapPreparation()
    monkeypatch.setattr(pp.ProjectMapPreparation, "_instance", mgr)
    ok, message, _ = pp.map_export_gate(layout, track, "intel", 3840)
    assert not ok and "nie jest gotowy" in message and "Eksport nie pobiera" in message


def test_pinned_tiles_survive_eviction_and_transient_errors(monkeypatch):
    client = _client(monkeypatch)
    pinned = [(15, x, 7) for x in range(300)]
    client.pin(pinned)
    client.fetch_tiles(pinned)
    for x in range(400):  # unpinned traffic (e.g. Preview at another zoom)
        client._store((16, x, 9), b"x")
    assert client.has_tiles(pinned) == set(pinned)
    assert len([k for k in client._tiles if k not in client._pinned]) <= client._UNPINNED_LIMIT
    # Decoded RGBA is bounded independently of the pinned set.
    for key in pinned:
        assert client.cached_image(*key) is not None
    assert len(client._decoded) <= client._DECODED_LIMIT
    # A network failure (offline) keeps the prepared imagery ...
    monkeypatch.setattr(client, "_request", lambda *a, **kw: (_ for _ in ()).throw(EsriError("Brak internetu lub błąd połączenia z Esri")))
    with pytest.raises(EsriError):
        client.tile(15, 999, 7)
    assert client.has_tiles(pinned) == set(pinned)
    assert client.cached_image(*pinned[0]) is not None
    # ... a credential failure discards it.
    client._retry_at = 0.0
    monkeypatch.setattr(client, "_request", lambda *a, **kw: (_ for _ in ()).throw(EsriError("Nieprawidłowy klucz Esri (HTTP 401)")))
    with pytest.raises(EsriError):
        client.tile(15, 998, 7)
    assert client.pinned_count() == 0 and not client._tiles and not client._decoded


def test_unprepared_tile_in_export_is_a_counted_violation():
    track = _track(n=30)
    renderer = MovingMapRenderer(track, zoom=13, style="satellite")

    class Empty:
        def get(self, *a):
            return None

    renderer._cache = Empty()
    with pp.export_phase("test-miss"):
        before = pp.contract.map_misses()
        renderer.render(1.0, 300, 300, download_missing=False)
        assert pp.contract.map_misses() > before
        renderer.render(2.0, 300, 300, download_missing=True)  # network off in export
        assert pp.contract.summary()["network_attempts"] == 0


def test_preparation_entry_points_are_recorded_only_during_export():
    pp.contract.note_preparation("chart_data")
    assert pp.contract.summary()["violations"] == 0 or not pp.contract.export_active
    with pp.export_phase("test-prepare"):
        pp.contract.note_preparation("chart_data")
        pp.contract.note_preparation("chart_data")
        summary = pp.contract.summary()
    assert summary["kinds"] == {"prepare:chart_data": 2}


def test_backend_consumers_match_their_renderers():
    assert pp.export_consumer("intel", 1920).canvas_w == pp.INTEL_OVERLAY_W
    assert pp.export_consumer("amd", 3840).align16
    nv = pp.export_consumer("nv", 3840)
    assert nv.canvas_w == pp.NVIDIA_OVERLAY_W
    nv_native = pp.export_consumer("nv_native", 1920)
    assert nv_native.mode == "nvidia" and nv_native.canvas_w == pp.NVIDIA_MAP_CANVAS_W
    assert pp.preview_canvas_bucket(1000) == pp.preview_canvas_bucket(1919) == 1919
    assert pp.preview_canvas_bucket(1920) == 3839
    assert pp.normalize_backend("NVIDIA") == "nvidia" and pp.normalize_backend("amd_native") == "amd"
    assert pp.normalize_backend("native_d3d11") == "nvidia_native"


# ── Export HUD data (charts + per-frame telemetry) prepared with the project ──

def _hud_ctx(layout=None, **over):
    import numpy as np
    from src.telemetry_processed_cache import LazySampleList
    axis = np.zeros((4, 2))
    t0 = datetime(2026, 10, 16, 11, 0, 0, tzinfo=timezone.utc)
    speed = [(t0 + timedelta(seconds=i), float(i)) for i in range(10)]
    ctx = dict(layout=layout or {"indicators": {"speed_text": {"form": "text", "x": 1.0, "y": 2.0, "color": "#fff",
                                                               "font_size": 3.0, "field": "speed", "decimals": 1}}},
               video_timeline=None, start_dt_utc=t0, duration_s=10.0, fit_data={}, speed_samples=speed,
               track_samples=[], alt_samples=[], iso_samples=None, exposure_samples=None, temperature_samples=None,
               gpx_speed_samples=None, gpx_track_samples=None, gpx_alt_samples=None, gpx_power_samples=None,
               gpx_atemp_samples=None, gpx_hr_samples=None, gpx_cad_samples=None, gps_track=[], overlay_w=2560,
               overlay_h=1440, font_path="f.ttf", max_distance_m=0, tz_offset_hours=2, target_fps=29.97,
               total_frames=300, effective_rotation=0, hud_rotate_180=False,
               field_samples={"compass_hybrid_samples": LazySampleList(axis, tz_aware=False), "speed_samples": speed,
                              "lean_timelines": {}})
    ctx.update(over)
    return ctx, axis


def test_hud_data_fingerprint_ignores_visual_keys_only():
    import copy
    from src.ffmpeg.intel_native_exporter import intel_hud_data_fingerprint
    ctx, axis = _hud_ctx()
    base = intel_hud_data_fingerprint(ctx)
    visual = copy.deepcopy(ctx["layout"])
    visual["indicators"]["speed_text"].update(x=50.0, y=60.0, color="#123456", font_size=9.0)
    assert intel_hud_data_fingerprint(dict(ctx, layout=visual)) == base
    data = copy.deepcopy(ctx["layout"])
    visual["indicators"]["speed_text"]["decimals"] = 2  # text formatting is a visual-only key (_VISUAL_ONLY_KEYS)
    assert intel_hud_data_fingerprint(dict(ctx, layout=visual)) == base
    data["indicators"]["speed_text"]["source"] = "gpx"
    assert intel_hud_data_fingerprint(dict(ctx, layout=data)) != base
    assert intel_hud_data_fingerprint(dict(ctx, total_frames=301)) != base
    assert intel_hud_data_fingerprint(dict(ctx, speed_samples=list(ctx["speed_samples"]))) != base


def test_hud_data_fingerprint_is_stable_for_lazy_views_of_one_axis():
    from src.telemetry_processed_cache import LazySampleList
    from src.ffmpeg.intel_native_exporter import intel_hud_data_fingerprint
    ctx, axis = _hud_ctx()
    again = dict(ctx, field_samples=dict(ctx["field_samples"],
                                         compass_hybrid_samples=LazySampleList(axis, tz_aware=False)))
    assert intel_hud_data_fingerprint(again) == intel_hud_data_fingerprint(ctx)
    import numpy as np
    other = dict(ctx, field_samples=dict(ctx["field_samples"],
                                         compass_hybrid_samples=LazySampleList(np.zeros((4, 2)), tz_aware=False)))
    assert intel_hud_data_fingerprint(other) != intel_hud_data_fingerprint(ctx)


def test_prepared_hud_data_is_returned_only_for_identical_inputs(monkeypatch):
    from src.ffmpeg import intel_native_exporter as ine
    calls = []
    build = ine.build_intel_hud_data
    def counted(ctx, complete=False, progress_cb=None):
        calls.append(complete)
        return build(ctx, complete=complete, progress_cb=progress_cb)
    monkeypatch.setattr(ine, "build_intel_hud_data", counted)
    monkeypatch.setattr(ine, "_HUD_DATA_STORE", {})
    ctx, _ = _hud_ctx()
    assert ine.prepared_intel_hud_data(ctx) is None
    data = ine.prepare_intel_hud_data(ctx)
    assert data["provider"].frames == ctx["total_frames"] and calls == [True]
    assert ine.prepare_intel_hud_data(ctx) is data and calls == [True]  # no rebuild
    assert ine.intel_hud_data_ready(ctx)
    assert ine.intel_hud_data_ready(dict(ctx, total_frames=10))  # prepared prefix
    assert not ine.intel_hud_data_ready(dict(ctx, total_frames=301))


def test_nvidia_preloads_prepared_esri_tiles(monkeypatch):
    from src.ffmpeg import nvidia_native_exporter as nv
    client = _client(monkeypatch)
    keys = [(13, x, 5) for x in range(6)] + [(14, 1, 1)]
    client.pin(keys[:6])
    client.fetch_tiles(keys)

    class Dll:
        def __init__(self):
            self.loaded = []

        def telem_nvenc_preload_map_tile(self, handle, z, x, y, data, size):
            self.loaded.append((z, x, y))
            return 1

    dll = Dll()
    assert nv.preload_prepared_tiles_to_native(dll, None, 13, "satellite") == 6
    assert sorted(dll.loaded) == sorted(keys[:6])  # only pinned tiles of this zoom


def test_amd_child_installs_seed_and_enters_offline_export(monkeypatch):
    client = _client(monkeypatch)
    keys = [(14, x, 3) for x in range(5)]
    client.fetch_tiles(keys)
    seed = client.session_seed(keys)
    child = EsriClient()
    monkeypatch.setattr(esri, "esri_client", child)
    assert pp.install_export_map_seed(seed) == 5
    pp.enter_worker_export_phase("test_amd_child")
    try:
        from src.moving_map import is_map_network_allowed
        assert not is_map_network_allowed()
        assert child.has_tiles(keys) == set(keys)
    finally:
        pp.contract.end_export()
