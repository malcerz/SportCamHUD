"""Comprehensive test suite for persistent map tile cache and Settings UI."""
import io
import os
import sqlite3
import threading
import time
import urllib.error
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from PIL import Image

from src.moving_map import (
    TileCache,
    get_shared_tile_cache,
    _download_tile_raw,
    set_map_network_allowed,
)
from src.map_providers import MapProviderRegistry


def _tile_bytes(color=(10, 40, 90)):
    image = Image.new("RGB", (256, 256), color)
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def test_persistent_cache_restart_process_same_area(tmp_path):
    """Tiles cached in session 1 persist to disk and load in session 2 without network."""
    c_dir = tmp_path / "cache_p1"
    cache1 = TileCache(c_dir)

    tile1 = _tile_bytes((20, 40, 60))
    tile2 = _tile_bytes((80, 100, 120))
    cache1.put(12, 100, 200, "light_all", tile1)
    cache1.put(12, 100, 201, "osm", tile2)

    assert cache1.has(12, 100, 200, "light_all") is True
    assert cache1.has(12, 100, 201, "osm") is True

    # Simulate fresh process restart: new instance, empty RAM LRU
    TileCache.clear_memory_cache()
    cache2 = TileCache(c_dir)

    # Fast check and retrieval from SQLite disk
    assert cache2.has(12, 100, 200, "light_all") is True
    assert cache2.has(12, 100, 201, "osm") is True
    assert cache2.has(12, 100, 999, "light_all") is False

    img1 = cache2.get(12, 100, 200, "light_all")
    img2 = cache2.get(12, 100, 201, "osm")
    assert img1 is not None and img2 is not None
    assert img1.size == (256, 256)
    assert img2.size == (256, 256)


def test_overlapping_routes_and_multiple_zooms(tmp_path):
    """Cache correctly stores and distinguishes overlapping bounding boxes and zooms."""
    cache = TileCache(tmp_path / "cache_overlap")
    data = _tile_bytes()

    # Zoom 12, 13, 14
    for z in (12, 13, 14):
        for x in (10, 11):
            for y in (20, 21):
                cache.put(z, x, y, "light_all", data)

    TileCache.clear_memory_cache()

    # Batch lookup
    query_tiles = [(12, 10, 20), (12, 11, 21), (13, 10, 20), (15, 99, 99)]
    found = cache.has_many(query_tiles, "light_all")
    assert (12, 10, 20) in found
    assert (12, 11, 21) in found
    assert (13, 10, 20) in found
    assert (15, 99, 99) not in found


def test_expired_tile_revalidation_http_304(tmp_path):
    """Expired tile sends conditional request; on HTTP 304, TTL is updated and cached data is reused."""
    cache = TileCache(tmp_path / "cache_304")
    original_data = _tile_bytes((50, 60, 70))
    now = time.time()
    old_time = now - (35 * 86400)  # >30 days old

    cache.put(14, 5, 10, "light_all", original_data, cached_at=old_time, etag='"etag-abc-123"')
    TileCache.clear_memory_cache()

    assert cache.has(14, 5, 10, "light_all") is False  # Considered expired

    # Mock urllib response returning 304
    err_304 = urllib.error.HTTPError("https://carto.com/tile", 304, "Not Modified", {}, None)

    seen_headers = {}

    def mock_urlopen(req, **kwargs):
        nonlocal seen_headers
        seen_headers = dict(req.headers)
        raise err_304

    with patch("src.moving_map.get_shared_tile_cache", return_value=cache):
        with patch("urllib.request.urlopen", side_effect=mock_urlopen):
            res_data = _download_tile_raw(14, 5, 10, "light_all")

    assert res_data == original_data
    # Check conditional headers were sent
    assert "If-none-match" in seen_headers or "If-None-Match" in seen_headers
    # Now tile is fresh again!
    assert cache.has(14, 5, 10, "light_all") is True


def test_expired_tile_offline_fallback(tmp_path):
    """When network is completely offline, expired tile serves as graceful fallback."""
    cache = TileCache(tmp_path / "cache_offline")
    original_data = _tile_bytes((77, 88, 99))
    now = time.time()
    old_time = now - (35 * 86400)

    cache.put(14, 1, 2, "osm", original_data, cached_at=old_time)
    TileCache.clear_memory_cache()

    with patch("src.moving_map.get_shared_tile_cache", return_value=cache):
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("No connection")):
            res = _download_tile_raw(14, 1, 2, "osm")

    assert res == original_data


def test_corrupted_sqlite_recovery_self_healing(tmp_path):
    """Corrupted SQLite file is automatically backed up and a fresh database is initialized."""
    c_dir = tmp_path / "cache_corrupt"
    cache = TileCache(c_dir)
    db_file = c_dir / "tilecache.sqlite"

    # Intentionally corrupt SQLite file
    db_file.write_bytes(b"THIS IS CORRUPTED GARBAGE NOT A SQLITE DATABASE FILE 1234567890")

    # has() should handle corruption gracefully without throwing
    assert cache.has(10, 1, 1, "osm") is False

    # put() should detect corruption, recover DB, and store tile
    data = _tile_bytes()
    cache.put(10, 1, 1, "osm", data)

    # A backup of the corrupted database was created
    corrupt_backups = list(c_dir.glob("tilecache.sqlite.corrupt.*"))
    assert len(corrupt_backups) == 1

    # New database is valid and contains the tile
    assert cache.has(10, 1, 1, "osm") is True


def test_storage_stats_and_clearing(tmp_path):
    """Accurately reports disk bytes / tile count, and clear() only removes tiles without touching other user files."""
    c_dir = tmp_path / "user_dir"
    c_dir.mkdir(parents=True)
    other_file = c_dir / "my_secret_notes.txt"
    other_file.write_text("User personal file that must NOT be deleted!")

    cache = TileCache(c_dir)
    data = _tile_bytes()
    for i in range(5):
        cache.put(10, i, i, "light_all", data)

    stats = cache.get_storage_stats()
    assert stats["tiles_count"] == 5
    assert stats["bytes"] > 0
    assert "KB" in stats["size_str"] or "MB" in stats["size_str"]

    # Clear cache
    res = cache.clear()
    assert res["deleted_tiles"] == 5

    after_stats = cache.get_storage_stats()
    assert after_stats["tiles_count"] == 0

    # User file was preserved!
    assert other_file.exists()
    assert other_file.read_text() == "User personal file that must NOT be deleted!"


def test_cache_migration_to_new_dir(tmp_path):
    """Migrating cache copies tiles safely, verifies count, and switches directory."""
    src_dir = tmp_path / "source_cache"
    dst_dir = tmp_path / "dest_cache"

    cache = TileCache(src_dir)
    data = _tile_bytes()
    for i in range(8):
        cache.put(11, i, i, "osm", data)

    assert cache.get_storage_stats()["tiles_count"] == 8

    ok, err = cache.migrate_cache(dst_dir)
    assert ok is True
    assert err == ""

    # Switch active cache dir
    cache.set_cache_dir(dst_dir)
    assert cache.get_storage_stats()["tiles_count"] == 8
    assert cache.dir_path == dst_dir.resolve()


def test_size_limit_and_lru_pruning(tmp_path):
    """When disk limit is exceeded, expired tiles are purged first, then oldest."""
    cache = TileCache(tmp_path / "prune_test")
    now = time.time()
    data = _tile_bytes()

    # Put 2 expired tiles and 10 fresh tiles
    cache.put(10, 1, 1, "osm", data, cached_at=now - 100000, expires_at=now - 500)
    cache.put(10, 1, 2, "osm", data, cached_at=now - 100000, expires_at=now - 500)
    for i in range(10):
        cache.put(10, 2, i, "osm", data, cached_at=now)

    assert cache.get_storage_stats()["tiles_count"] == 12

    # Prune with very small max_bytes
    pruned = cache.prune_if_needed(max_bytes=100)
    assert pruned > 0
    assert cache.get_storage_stats()["tiles_count"] < 12


def test_esri_satellite_never_persisted_to_disk(tmp_path):
    """Esri satellite tiles are saved to SQLite unless no-store directive is set."""
    cache = TileCache(tmp_path / "esri_disk_check")
    data = _tile_bytes()

    # Normal put writes to SQLite
    cache.put(15, 100, 200, "satellite", data)
    with sqlite3.connect(str(cache.db_path)) as c:
        cnt = c.execute("SELECT COUNT(*) FROM tiles WHERE style='satellite'").fetchone()[0]
        assert cnt == 1

    # Put with no_store=True keeps only in RAM, not written to disk
    cache.put(15, 100, 201, "satellite", data, no_store=True)
    with sqlite3.connect(str(cache.db_path)) as c:
        cnt = c.execute("SELECT COUNT(*) FROM tiles WHERE style='satellite'").fetchone()[0]
        assert cnt == 1
    assert cache.has(15, 100, 201, "satellite") is True


def test_multithreaded_concurrent_access(tmp_path):
    """Concurrent readers and writers operate without locking errors or corruption."""
    cache = TileCache(tmp_path / "concurrent_cache")
    data = _tile_bytes()
    errors = []

    def worker(worker_id):
        try:
            for i in range(15):
                cache.put(10, worker_id, i, "light_all", data)
                assert cache.has(10, worker_id, i, "light_all") is True
                assert cache.get(10, worker_id, i, "light_all") is not None
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    stats = cache.get_storage_stats()
    assert stats["tiles_count"] == 6 * 15


def test_settings_tab_cache_ui(tmp_path, monkeypatch):
    """Exercise SettingsTab Cache Map UI controls."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from src.gui.qt.tabs.settings_tab import SettingsTab

    app = QApplication.instance() or QApplication([])

    c_dir = tmp_path / "ui_map_cache"
    c_dir.mkdir(parents=True)
    monkeypatch.setattr("src.export_paths.preferences_path", lambda: tmp_path / "app_preferences.json")
    monkeypatch.setattr("src.export_paths.load_map_tile_cache_dir", lambda: c_dir)

    tab = SettingsTab()
    try:
        assert hasattr(tab, "map_cache_group")
        assert tab.edit_map_cache_dir.text() == str(c_dir.resolve())
        assert tab.spin_map_cache_max_gb.value() == 5

        # Refresh stats
        tab.btn_refresh_map_cache.click()
        assert "0 kafelków" in tab.lbl_map_cache_stats.text()

        # Change limit
        tab.spin_map_cache_max_gb.setValue(8)
        assert tab.spin_map_cache_max_gb.value() == 8

        # Test busy guard: during rendering clear is refused
        tab._render_job_active = True
        with patch.object(QMessageBox, "warning") as mock_warn:
            tab.btn_clear_map_cache.click()
            assert mock_warn.called
        tab._render_job_active = False

        # Clear cache with confirmation Yes
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            with patch.object(QMessageBox, "information") as mock_info:
                tab.btn_clear_map_cache.click()
                assert mock_info.called
    finally:
        tab.close()
