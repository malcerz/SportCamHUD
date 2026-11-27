"""P10.53B: Esri persistent cache, unavailable tiles and shutdown guards."""

import io
import sqlite3
import time

import pytest
from PIL import Image


def _png(color="red"):
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def esri(tmp_path, monkeypatch):
    from src.integrations import credential_store as store
    from src.integrations.esri import EsriClient
    store.set_mock_mode(True)
    store._MOCK_STORE.clear()
    store.save_map_api_key("esri", "test-p1053b")
    monkeypatch.setattr("src.export_paths.load_map_tile_cache_dir", lambda: tmp_path)
    client = EsriClient()
    client._validated_key = "test-p1053b"
    yield client, tmp_path
    store._MOCK_STORE.clear()
    store.set_mock_mode(False)


def _age_tile(db_path, seconds):
    """Pretend the stored tile was fetched ``seconds`` ago (same max-age)."""
    with sqlite3.connect(str(db_path)) as db:
        db.execute("UPDATE tiles SET cached_at = cached_at - ?, expires_at = expires_at - ?",
                   (seconds, seconds))
        db.commit()


def test_esri_tile_survives_short_http_max_age_and_offline(esri, monkeypatch):
    from src.integrations.esri import EsriError
    from src.moving_map import get_shared_tile_cache
    client, tmp_path = esri
    data = _png()
    calls = []

    def request(*args, **kwargs):
        calls.append(1)
        if len(calls) > 1:
            raise EsriError("Brak internetu lub błąd połączenia z Esri")
        return data, {"Cache-Control": "max-age=900", "ETag": '"a"'}

    monkeypatch.setattr(client, "_request", request)
    assert client.tile(15, 1, 2) == data
    _age_tile(tmp_path / "tilecache.sqlite", 2 * 3600)  # HTTP-stale, well within 30 days
    assert client.has_tiles([(15, 1, 2)], fresh_only=True) == set()
    assert client.has_tiles([(15, 1, 2)]) == {(15, 1, 2)}
    # Revalidation fails (offline): the persistent tile is served (stale-if-error).
    assert client.tile(15, 1, 2) == data and len(calls) == 2
    assert client.cached_image(15, 1, 2) is not None
    # The export renderer reads the disk cache directly.
    assert get_shared_tile_cache().get(15, 1, 2, "satellite") is not None


def test_esri_tile_older_than_30_days_is_not_used(esri, monkeypatch):
    client, tmp_path = esri
    monkeypatch.setattr(client, "_request",
                        lambda *a, **k: (_png(), {"Cache-Control": "max-age=900"}))
    client.tile(15, 3, 4)
    _age_tile(tmp_path / "tilecache.sqlite", 31 * 86400)
    assert client.has_tiles([(15, 3, 4)]) == set()


def test_esri_partial_failure_uses_short_backoff(esri, monkeypatch):
    from src.integrations import esri as esri_mod
    from src.integrations.esri import EsriError
    client, _ = esri

    def request(url, *args, **kwargs):
        if url.endswith("/1/5"):  # tile (15, 5, 1) fails
            raise EsriError("Przekroczono czas połączenia z Esri")
        return _png(), {"Cache-Control": "max-age=900"}

    monkeypatch.setattr(client, "_request", request)
    got = client.fetch_tiles([(15, x, 1) for x in range(6)], max_workers=2)
    assert got == 5
    assert client._retry_at - time.monotonic() <= esri_mod._PARTIAL_RETRY_S + 0.1
    assert "czas połączenia" in client.last_fetch_failure


def test_partial_map_keeps_route_and_accepts_missing_in_workers(monkeypatch):
    from src import project_preparation as pp
    monkeypatch.setattr(pp, "_accepted_missing", set())
    seed = {"accepted_missing": [("satellite", 15, 1, 2)]}
    assert pp.install_export_map_seed(seed) == 0
    assert pp.is_accepted_missing("satellite", (15, 1, 2))
    assert not pp.is_accepted_missing("satellite", (15, 1, 3))
    pp.contract.begin_export("p10_53b")
    try:
        pp.contract.note_map_miss("satellite", (15, 1, 2))
        assert pp.contract.map_misses() == 0
        pp.contract.note_map_miss("satellite", (15, 1, 3))
        assert pp.contract.map_misses() == 1
    finally:
        pp.contract.end_export()


def test_qt_alive_detects_deleted_widget():
    from PySide6.QtWidgets import QApplication, QStackedWidget
    import shiboken6
    from src.gui.qt._mixins.project_mixin import _qt_alive
    app = QApplication.instance() or QApplication([])
    widget = QStackedWidget()
    assert _qt_alive(widget, None)
    shiboken6.delete(widget)
    assert not _qt_alive(widget)
    assert app is not None


def test_nvidia_native_stats_use_dll_frames_not_hud_model():
    from types import SimpleNamespace
    from src.gui.qt._mixins.render_mixin import nvidia_native_export_stats
    # 120-frame export of a 1131-frame prepared HUD model (P10.53 RTX report).
    dll = SimpleNamespace(completed_frames=120, wall_time_sec=1.54)
    s = nvidia_native_export_stats(dll, provider_frames=1131, max_frames=120)
    assert s["frames_rendered"] == 120 and s["total_overlay_frames"] == 120
    assert abs(s["real_export_fps"] - 120 / 1.54) < 1e-6 and s["render_fps"] == s["real_export_fps"]
    assert s["frames_source"] == "nvidia_dll"


def test_nvidia_native_stats_after_cut_and_without_dll_counters():
    from types import SimpleNamespace
    from src.gui.qt._mixins.render_mixin import nvidia_native_export_stats
    # Cut project: the provider already holds OUTPUT frames; the DLL sums segments.
    s = nvidia_native_export_stats(SimpleNamespace(completed_frames=900, wall_time_sec=10.0),
                                   provider_frames=900)
    assert s["frames_rendered"] == 900 and abs(s["render_fps"] - 90.0) < 1e-9
    # Child process / no counters: planned length, no invented FPS.
    s = nvidia_native_export_stats(None, provider_frames=1131, start_frame=100, max_frames=120)
    assert s["frames_rendered"] == 120 and "render_fps" not in s and s["frames_source"] == "plan"
    s = nvidia_native_export_stats(SimpleNamespace(completed_frames=0, wall_time_sec=0.0),
                                   provider_frames=1131, start_frame=1100)
    assert s["frames_rendered"] == 31 and "render_fps" not in s
