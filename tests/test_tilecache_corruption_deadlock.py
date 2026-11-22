"""Deterministic tests for TileCache SQLite corruption recovery without lock deadlock (P10.16A)."""
from __future__ import annotations

import io
import sqlite3
import subprocess
import sys
from pathlib import Path

from PIL import Image

from src.moving_map import TileCache

ROOT = Path(__file__).resolve().parents[1]


def _png_bytes(color=(17, 51, 83)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, "PNG")
    return buf.getvalue()


def _run_subprocess(code: str, cache_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code, str(cache_dir)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_corrupt_db_clear_does_not_deadlock_and_preserves_backup(tmp_path: Path):
    cache = TileCache(tmp_path)
    cache.put(15, 10, 20, "osm", _png_bytes())
    # Corrupt the SQLite file after initialization.
    cache.db_path.write_bytes(b"NOT A VALID SQLITE DATABASE" * 16)

    script = (
        "import sys; from pathlib import Path\n"
        "from src.moving_map import TileCache\n"
        "c = TileCache.__new__(TileCache)\n"
        "import threading\n"
        "c._dir = Path(sys.argv[1]).resolve()\n"
        "c._db = c._dir / 'tilecache.sqlite'\n"
        "c._puts_count = 0\n"
        "res = c.clear()\n"
        "assert isinstance(res, dict) and 'deleted_tiles' in res\n"
    )
    r = _run_subprocess(script, tmp_path)
    assert r.returncode == 0, f"clear() failed or deadlocked: {r.stderr}"

    backups = list(tmp_path.glob("tilecache.sqlite.corrupt.*"))
    assert len(backups) == 1
    assert backups[0].read_bytes().startswith(b"NOT A VALID SQLITE DATABASE")

    # Fresh DB must work for subsequent put/get.
    reopened = TileCache(tmp_path)
    reopened.put(15, 11, 21, "osm", _png_bytes((9, 80, 120)))
    img = reopened.get(15, 11, 21, "osm")
    assert img is not None and img.getpixel((32, 32))[:3] == (9, 80, 120)


def test_corrupt_db_prune_does_not_deadlock_and_preserves_backup(tmp_path: Path):
    cache = TileCache(tmp_path)
    cache.db_path.write_bytes(b"CORRUPT SQLITE HEADER" * 32)

    script = (
        "import sys; from pathlib import Path\n"
        "from src.moving_map import TileCache\n"
        "c = TileCache.__new__(TileCache)\n"
        "c._dir = Path(sys.argv[1]).resolve()\n"
        "c._db = c._dir / 'tilecache.sqlite'\n"
        "c._puts_count = 0\n"
        "pruned = c.prune_if_needed(max_bytes=1)\n"
        "assert pruned == 0\n"
    )
    r = _run_subprocess(script, tmp_path)
    assert r.returncode == 0, f"prune_if_needed() failed or deadlocked: {r.stderr}"

    backups = list(tmp_path.glob("tilecache.sqlite.corrupt.*"))
    assert len(backups) == 1
    assert backups[0].read_bytes().startswith(b"CORRUPT SQLITE HEADER")

    reopened = TileCache(tmp_path)
    reopened.put(16, 12, 22, "light_all", _png_bytes((40, 140, 60)))
    img = reopened.get(16, 12, 22, "light_all")
    assert img is not None and img.getpixel((32, 32))[:3] == (40, 140, 60)


def test_healthy_db_clear_and_prune_leave_no_corrupt_backup(tmp_path: Path):
    cache = TileCache(tmp_path)
    payload = _png_bytes((50, 60, 70))
    cache.put(15, 1, 2, "osm", payload)
    cache.put(15, 3, 4, "light_all", payload)

    assert cache.prune_if_needed(max_bytes=10 * 1024 * 1024) == 0
    assert cache.get(15, 1, 2, "osm") is not None
    assert cache.get(15, 3, 4, "light_all") is not None
    assert list(tmp_path.glob("tilecache.sqlite.corrupt.*")) == []

    cleared = cache.clear()
    assert cleared["deleted_tiles"] == 2
    assert cache.get(15, 1, 2, "osm") is None
    assert list(tmp_path.glob("tilecache.sqlite.corrupt.*")) == []

    # Cache remains usable after clear().
    cache.put(15, 5, 6, "osm", payload)
    assert cache.get(15, 5, 6, "osm") is not None


def test_get_tile_metadata_corrupt_db_recovers_cleanly(tmp_path: Path):
    cache = TileCache(tmp_path)
    cache.db_path.write_bytes(b"NOT A DATABASE" * 16)

    assert cache.get_tile_metadata(15, 1, 2, "osm") is None
    assert len(list(tmp_path.glob("tilecache.sqlite.corrupt.*"))) == 1
    with sqlite3.connect(str(cache.db_path)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
