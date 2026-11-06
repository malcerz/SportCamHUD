import io
import os
import sqlite3
import time
import urllib.error
import urllib.request
from unittest.mock import patch, MagicMock
from PIL import Image

import pytest

from src.integrations.esri import EsriClient, EsriError, get_esri_user_context, parse_http_cache_headers
from src.integrations import credential_store as store
from src.moving_map import TileCache, get_shared_tile_cache, MapProviderRegistry


@pytest.fixture(autouse=True)
def credentials():
    previous = store._FORCE_MOCK
    store.set_mock_mode(True)
    store._MOCK_STORE.clear()
    yield
    store._MOCK_STORE.clear()
    store.set_mock_mode(previous)



def _tile_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), (30, 80, 140)).save(buf, format="JPEG")
    return buf.getvalue()


def _mock_http_response(body_bytes: bytes, headers: dict | None = None, status: int = 200):
    resp = MagicMock()
    resp.status = status
    resp.code = status
    resp.read.return_value = body_bytes
    resp.headers = headers or {"Content-Type": "image/jpeg", "Cache-Control": "max-age=86400", "ETag": '"test-etag-1"'}
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def test_parse_http_cache_headers():
    h1 = {"Cache-Control": "max-age=86400, must-revalidate", "ETag": '"xyz"'}
    exp, etag, lmod, no_store, no_cache = parse_http_cache_headers(h1)
    assert not no_store and not no_cache
    assert etag == '"xyz"'
    assert exp is not None and (exp - time.time()) > 86000

    h_ns = {"Cache-Control": "no-store"}
    _, _, _, no_store, _ = parse_http_cache_headers(h_ns)
    assert no_store is True

    h_nc = {"Cache-Control": "no-cache"}
    _, _, _, _, no_cache = parse_http_cache_headers(h_nc)
    assert no_cache is True


def test_esri_persistent_cache_restart_same_area(tmp_path, monkeypatch):
    """Tiles downloaded in run 1 are persisted to SQLite and reused on run 2 after process restart."""
    c_dir = tmp_path / "esri_cache"
    c_dir.mkdir(parents=True)
    monkeypatch.setattr("src.export_paths.load_map_tile_cache_dir", lambda: c_dir)
    store.save_map_api_key("esri", "test-secret-key-1")

    cache1 = TileCache(c_dir)
    client1 = EsriClient()

    # Meta mock
    valid_meta = b'{"tileInfo":{"rows":256,"cols":256,"spatialReference":{"latestWkid":3857}}}'
    valid_style = b'{"sources":{"s":{"attribution":"Source: Esri"}}}'

    tile_data = _tile_bytes()
    req_counts = {"meta": 0, "tiles": 0}

    def fake_urlopen(req, *args, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "f=json" in url:
            req_counts["meta"] += 1
            if "styles" in url:
                return _mock_http_response(valid_style)
            return _mock_http_response(valid_meta)
        req_counts["tiles"] += 1
        return _mock_http_response(tile_data, {"Cache-Control": "max-age=86400", "ETag": '"etag-0-0-0"'})

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        # 1. Fetch 50 tiles in session 1
        keys = [(13, 100 + i, 200) for i in range(50)]
        fetched = client1.fetch_tiles(keys)
        assert fetched == 50
        assert req_counts["tiles"] == 50
        assert len(client1.has_tiles(keys)) == 50

        # Session 1 repeated check (in-memory): 0 additional HTTP requests
        assert len(client1.has_tiles(keys)) == 50
        assert req_counts["tiles"] == 50

    # Verify SQLite file has exactly 50 rows
    stats = cache1.get_storage_stats()
    assert stats["tiles_count"] == 50
    with sqlite3.connect(str(cache1.db_path)) as db:
        cnt = db.execute("SELECT COUNT(*) FROM tiles WHERE style='satellite'").fetchone()[0]
        assert cnt == 50

    # 2. Simulate Process Restart: brand new EsriClient and brand new TileCache
    client2 = EsriClient()
    cache2 = TileCache(c_dir)
    assert len(client2._tiles) == 0  # RAM is empty on restart

    # In session 2, validate key then check has_tiles / fetch_tiles
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        client2._validate("test-secret-key-1")
        reqs_before = req_counts["tiles"]

        have2 = client2.has_tiles(keys)
        assert len(have2) == 50
        # 0 HTTP requests for tiles! All read directly from SQLite!
        assert req_counts["tiles"] == reqs_before

        fetched2 = client2.fetch_tiles(keys)
        assert fetched2 == 50
        assert req_counts["tiles"] == reqs_before


def test_esri_expiration_and_304_revalidation(tmp_path, monkeypatch):
    """When a cached tile expires, client performs conditional request and handles 304."""
    c_dir = tmp_path / "reval_cache"
    c_dir.mkdir(parents=True)
    monkeypatch.setattr("src.export_paths.load_map_tile_cache_dir", lambda: c_dir)
    store.save_map_api_key("esri", "test-secret-reval")

    cache = TileCache(c_dir)
    client = EsriClient()

    valid_meta = b'{"tileInfo":{"rows":256,"cols":256,"spatialReference":{"latestWkid":3857}}}'
    valid_style = b'{"sources":{"s":{"attribution":"Source: Esri"}}}'
    tile_data = _tile_bytes()

    # Pre-populate SQLite with an expired tile (expires_at in the past)
    cache.put(
        13, 50, 50, "satellite", tile_data,
        cached_at=time.time() - 200000,
        expires_at=time.time() - 100,
        etag='"etag-old-123"',
    )

    sent_headers = {}

    def fake_urlopen(req, *args, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "f=json" in url:
            if "styles" in url:
                return _mock_http_response(valid_style)
            return _mock_http_response(valid_meta)
        sent_headers["If-None-Match"] = req.get_header("If-none-match")
        # Return HTTP 304 Not Modified
        err = urllib.error.HTTPError(url, 304, "Not Modified", {"Cache-Control": "max-age=86400", "ETag": '"etag-old-123"'}, None)
        raise err

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        client._validate("test-secret-reval")
        # tile() handles 304 and returns the data from disk without downloading image bytes
        res = client.tile(13, 50, 50)
        assert res == tile_data
        assert sent_headers.get("If-None-Match") == '"etag-old-123"'

        # Metadata in SQLite is updated with new expires_at
        meta = cache.get_tile_metadata(13, 50, 50, "satellite")
        assert meta["expires_at"] > time.time() + 80000


def test_esri_no_store_directive(tmp_path, monkeypatch):
    """No-store responses are returned once and never enter reusable caches."""
    c_dir = tmp_path / "nostore_cache"
    c_dir.mkdir(parents=True)
    monkeypatch.setattr("src.export_paths.load_map_tile_cache_dir", lambda: c_dir)
    store.save_map_api_key("esri", "test-secret-nostore")

    cache = TileCache(c_dir)
    client = EsriClient()

    valid_meta = b'{"tileInfo":{"rows":256,"cols":256,"spatialReference":{"latestWkid":3857}}}'
    valid_style = b'{"sources":{"s":{"attribution":"Source: Esri"}}}'
    tile_data = _tile_bytes()

    def fake_urlopen(req, *args, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "f=json" in url:
            if "styles" in url:
                return _mock_http_response(valid_style)
            return _mock_http_response(valid_meta)
        # no-store header
        return _mock_http_response(tile_data, {"Content-Type": "image/jpeg", "Cache-Control": "no-store, no-cache"})

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        res = client.tile(14, 10, 20)
        assert res == tile_data
        assert client.cached_image(14, 10, 20) is None
        assert (14, 10, 20) not in client._tiles
        assert (14, 10, 20, "satellite") not in cache._mem
        cache.put(14, 11, 20, "satellite", tile_data, no_store=True)
        assert (14, 11, 20, "satellite") not in cache._mem
        # NOT in SQLite
        with sqlite3.connect(str(cache.db_path)) as db:
            cnt = db.execute("SELECT COUNT(*) FROM tiles WHERE style='satellite'").fetchone()[0]
            assert cnt == 0


def test_esri_user_context_isolation_and_key_change(tmp_path, monkeypatch):
    """Different API keys produce different user_context fingerprints, isolating cached tiles."""
    c_dir = tmp_path / "user_ctx_cache"
    c_dir.mkdir(parents=True)
    monkeypatch.setattr("src.export_paths.load_map_tile_cache_dir", lambda: c_dir)

    store.save_map_api_key("esri", "key-user-alpha")
    uctx1 = get_esri_user_context()

    store.save_map_api_key("esri", "key-user-beta")
    uctx2 = get_esri_user_context()

    assert uctx1 != uctx2
    assert "key-user" not in uctx1
    assert "key-user" not in uctx2

    cache = TileCache(c_dir)
    tile_data = _tile_bytes()

    # Store tile under user alpha
    cache.put(12, 1, 1, "satellite", tile_data, user_context=uctx1)
    assert cache.get_tile_metadata(12, 1, 1, "satellite") is None
    meta = cache.get_tile_metadata(12, 1, 1, "satellite", user_context=uctx1)
    assert meta["user_context"] == uctx1

    # Active user is beta: has() and get() reject tile cached for alpha until validated
    store.save_map_api_key("esri", "key-user-beta")
    assert cache.has(12, 1, 1, "satellite") is False
    assert cache.get(12, 1, 1, "satellite") is None

    # Switch back to alpha: tile is immediately valid
    store.save_map_api_key("esri", "key-user-alpha")
    assert cache.has(12, 1, 1, "satellite") is True
    assert cache.get(12, 1, 1, "satellite") is not None


def test_esri_multiple_zooms_and_overlapping_routes(tmp_path, monkeypatch):
    """Tiles at different zoom levels and overlapping bounds do not collide."""
    c_dir = tmp_path / "zooms_cache"
    c_dir.mkdir(parents=True)
    cache = TileCache(c_dir)
    data = _tile_bytes()

    cache.put(12, 500, 600, "satellite", data)
    cache.put(14, 500, 600, "satellite", data)

    assert cache.has(12, 500, 600, "satellite") is True
    assert cache.has(14, 500, 600, "satellite") is True
    assert cache.has(13, 500, 600, "satellite") is False


def test_esri_storage_stats_and_clear(tmp_path, monkeypatch):
    """Stats reflect Esri tiles; clear empties both SQLite and RAM buffers."""
    c_dir = tmp_path / "clear_test_cache"
    c_dir.mkdir(parents=True)
    monkeypatch.setattr("src.export_paths.load_map_tile_cache_dir", lambda: c_dir)

    cache = TileCache(c_dir)
    from src.integrations.esri import esri_client
    esri_client.clear_ram()
    data = _tile_bytes()

    for i in range(10):
        cache.put(10, i, 1, "satellite", data)
        esri_client._store((10, i, 1), data)

    assert len(esri_client._tiles) == 10
    stats = cache.get_storage_stats()
    assert stats["tiles_count"] == 10
    assert stats["bytes"] > 0

    # Clear cache
    result = cache.clear()
    assert result["deleted_tiles"] == 10
    assert len(esri_client._tiles) == 0  # RAM emptied
    assert cache.get_storage_stats()["tiles_count"] == 0
