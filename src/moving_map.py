"""Moving Map Renderer – GPS-track-following OSM map overlay for SportCamHUD.

Generates a sequence of map images that follow the current GPS position
frame-by-frame, drawing the traversed route and a position marker.

Features:
- SQLite disk cache + in-memory LRU for tiles
- Rate-limited fetching with User-Agent (Tile Usage Policy compliant)
- Track projection pre-computed once, reused for all frames
- Offline pre-cache mode: download all tiles before rendering
- Minimal deps: PIL/Pillow + stdlib
"""

from __future__ import annotations
import contextlib

import io
import math
import os
import sqlite3
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Optional
from src.render_logging import render_print

print = render_print

from src.indicators.profiling import get_overlay_profiler

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None

# ── Constants ───────────────────────────────────────────────────────────

from src.sc_h_env import sc_h_env

TILE_SIZE = 256
USER_AGENT = os.environ.get("SPORTCAMHUD_USER_AGENT") or sc_h_env("USER_AGENT") or "SportCamHUD/1.0 (+https://github.com/malcerz/SportCamHUD; video-telemetry-overlay)"
REQUEST_DELAY = 0.15          # fair-use delay between tile requests
DEFAULT_ZOOM = 15
DEFAULT_STYLE = "light_all"


def track_up_working_size(output_size: int) -> int:
    """Return the square working size required before a Track-Up rotation."""
    output = max(1, int(output_size))
    return max(output, int(math.ceil(output * math.sqrt(2.0))))


def track_up_rotation_degrees(heading: float | None) -> float:
    """Return the image rotation that puts geographic heading at the top.

    Pillow's positive image rotation moves a vector pointing east (right) to
    the top at +90 degrees, so the map is rotated by the canonical heading
    itself.  ``None`` is deliberately represented as zero only for the visual
    fallback; callers retain the original missing telemetry state.
    """
    if heading is None:
        return 0.0
    return float(heading) % 360.0


_FAST_ROTATE = None   # None = not tried, False = unavailable, else the loaded C function
_FAST_ROTATE_DLL_PATH: Optional[str] = None
_TRACKUP_FAST_PROCESS_OVERRIDE: Optional[bool] = None


def set_trackup_fast_enabled(enabled: Optional[bool]) -> None:
    """Enable or disable native Track-Up map rotation locally in this process.

    Passing ``True`` activates ``sc_h_trackup_rotate.dll`` without mutating
    global environment variables (preventing leakage to other backends).
    Passing ``False`` forces Pillow fallback; ``None`` restores env-driven behavior.
    """
    global _FAST_ROTATE, _TRACKUP_FAST_PROCESS_OVERRIDE
    _TRACKUP_FAST_PROCESS_OVERRIDE = enabled
    _FAST_ROTATE = None


def _is_trackup_fast_requested() -> bool:
    """Return whether native Track-Up map rotation should be used in this process."""
    raw = sc_h_env("HUD_TRACKUP_FAST")
    if raw is not None and raw.strip() != "":
        val = raw.strip().lower()
        if val in ("0", "false", "no", "off"):
            return False
        if val in ("1", "true", "yes", "on"):
            return True
    if _TRACKUP_FAST_PROCESS_OVERRIDE is not None:
        return bool(_TRACKUP_FAST_PROCESS_OVERRIDE)
    return False


def _resolve_trackup_rotate_dll_path() -> Path:
    """Resolve sc_h_trackup_rotate.dll via runtime_paths (dev, EXE, MSIX)."""
    try:
        from src.runtime_paths import get_runtime_dir
        return get_runtime_dir() / "generic" / "bin" / "sc_h_trackup_rotate.dll"
    except Exception:
        return Path(__file__).resolve().parent.parent / "runtime" / "generic" / "bin" / "sc_h_trackup_rotate.dll"


def _cpu_supports_avx2() -> bool:
    """Best-effort check whether the host CPU supports AVX2 instructions."""
    try:
        import ctypes
        # Windows IsProcessorFeaturePresent(PF_AVX2_INSTRUCTIONS_AVAILABLE=40)
        return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))
    except Exception:
        return False


def _fast_rotate_function():
    """Bit-exact native replacement of Pillow's BICUBIC transform of the Track-Up viewport.

    Active when enabled via ``set_trackup_fast_enabled(True)`` (Intel Native HUD workers)
    or ``SC_H_HUD_TRACKUP_FAST=1`` (Generic D3D11 HUD workers).
    Any problem (missing DLL, load error) silently keeps the Pillow path, which produces identical pixels.
    """
    global _FAST_ROTATE, _FAST_ROTATE_DLL_PATH
    if _FAST_ROTATE is None:
        _FAST_ROTATE = False
        _FAST_ROTATE_DLL_PATH = None
        if _is_trackup_fast_requested():
            try:
                import ctypes
                _dll_path = _resolve_trackup_rotate_dll_path()
                if not _dll_path.is_file():
                    return _FAST_ROTATE
                dll = ctypes.CDLL(str(_dll_path))
                fn = dll.sc_h_trackup_rotate_bicubic_rgba
                fn.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_double),
                               ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p]
                fn.restype = ctypes.c_int
                _FAST_ROTATE = fn
                _FAST_ROTATE_DLL_PATH = str(_dll_path)
            except Exception:
                _FAST_ROTATE = False
                _FAST_ROTATE_DLL_PATH = None
    return _FAST_ROTATE


def probe_trackup_rotate_impl(*, force_enable: bool = False) -> dict[str, str]:
    """Probe the active Track-Up map rotation backend without mutating permanent state."""
    dll_path = _resolve_trackup_rotate_dll_path()
    prev_override = _TRACKUP_FAST_PROCESS_OVERRIDE
    prev_fn = _FAST_ROTATE
    prev_path = _FAST_ROTATE_DLL_PATH
    try:
        if force_enable:
            set_trackup_fast_enabled(True)
        fn = _fast_rotate_function()
        if fn:
            impl = "native_avx2" if _cpu_supports_avx2() else "native_scalar"
            return {"implementation": impl, "dll": _FAST_ROTATE_DLL_PATH or str(dll_path)}
        return {"implementation": "pillow", "dll": str(dll_path)}
    finally:
        if force_enable:
            globals()["_TRACKUP_FAST_PROCESS_OVERRIDE"] = prev_override
            globals()["_FAST_ROTATE"] = prev_fn
            globals()["_FAST_ROTATE_DLL_PATH"] = prev_path


def _rotate_track_up_viewport_fast(
    fn, image: Image.Image, coeffs, offset: int, output: int, *, opaque: bool = False,
):
    import ctypes
    data = (ctypes.c_double * 6)(*coeffs)
    out = ctypes.create_string_buffer(output * output * 4)
    if opaque:
        # When every source pixel has alpha == 255, RGBA and premultiplied RGBa
        # are byte-for-byte identical, avoiding two full-buffer format conversions.
        rc = fn(image.tobytes(), image.width, image.height, data, offset, offset, output, output,
                bytes((30, 30, 30, 255)), out)
        if rc != 0:
            return None
        return Image.frombytes("RGBA", (output, output), out.raw)
    # Pillow transforms RGBA through the premultiplied "RGBa" image; the fill colour is written raw into it.
    rc = fn(image.convert("RGBa").tobytes(), image.width, image.height, data, offset, offset, output, output,
            bytes((30, 30, 30, 255)), out)
    if rc != 0:
        return None
    return Image.frombuffer("RGBa", (output, output), out, "raw", "RGBa", 0, 1).convert("RGBA")


def _rotate_track_up_viewport(
    image: Image.Image, angle: float, output: int, *, opaque: bool = False,
) -> Image.Image:
    """Pillow rotate(BICUBIC) + centre crop, omitting unused bottom/right overscan.

    Use the same inverse affine matrix and 15-digit trig rounding as Pillow's
    public rotate API. Keep the destination origin unchanged: translating it
    can change floating-point rounding at interpolation boundaries. Reducing
    only its extent preserves the exact samples, including translucent pixels.
    """
    offset = (image.width - output) // 2
    angle %= 360.0
    if angle in (0., 90., 180., 270.):
        # Pillow uses exact copy/transpose for these angles (no interpolation).
        return image.rotate(angle).crop((offset, offset, offset + output, offset + output))
    radians = -math.radians(angle)
    a = round(math.cos(radians), 15)
    b = round(math.sin(radians), 15)
    d, e = -b, a
    cx, cy = image.width / 2., image.height / 2.
    tx = (-a * cx - b * cy) + cx
    ty = (-d * cx - e * cy) + cy
    if image.mode == "RGBA":
        fn = _fast_rotate_function()
        if fn:
            fast = _rotate_track_up_viewport_fast(
                fn, image, (a, b, tx, d, e, ty), offset, output, opaque=opaque,
            )
            if fast is not None:
                return fast
    rotated = image.transform(
        (offset + output, offset + output), Image.Transform.AFFINE, (a, b, tx, d, e, ty),
        Image.Resampling.BICUBIC, fillcolor=(30, 30, 30, 255),
    )
    return rotated.crop((offset, offset, offset + output, offset + output))


from src.map_providers import MAP_STYLES as _REGISTRY_MAP_STYLES, MapProviderRegistry, mask_url

MAP_STYLES: dict[str, str] = dict(_REGISTRY_MAP_STYLES)


# ── Coordinates ─────────────────────────────────────────────────────────

def _lat_lon_to_tile(lat: float, lon: float, zoom: int):
    """(tile_x, tile_y, px_offset_x, px_offset_y) at zoom level."""
    n = 2 ** zoom
    x_tile = (lon + 180.0) / 360.0 * n
    lat_rad = math.radians(lat)
    y_tile = (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad))
              / math.pi) / 2.0 * n
    tx, ty = int(x_tile), int(y_tile)
    px = int((x_tile - tx) * TILE_SIZE)
    py = int((y_tile - ty) * TILE_SIZE)
    return tx, ty, px, py


def tile_range_for_center_tile(
    cx: int, cy: int, width: int, height: int,
) -> tuple[int, int, int, int]:
    """Return the renderer's half-open tile range for a center tile.

    This is the single tile-range contract shared by render and prefetch.
    ``cx/cy`` are already floor-rounded Web-Mercator tile coordinates.
    """
    half_w = int(math.ceil(max(1, int(width)) / 2 / TILE_SIZE)) + 1
    half_h = int(math.ceil(max(1, int(height)) / 2 / TILE_SIZE)) + 1
    return cx - half_w, cx + half_w + 1, cy - half_h, cy + half_h + 1


def tile_range_for_lat_lon(
    lat: float, lon: float, zoom: int, width: int, height: int,
) -> tuple[int, int, int, int]:
    """Return the exact render tile range for a geographic center."""
    tx, ty, _, _ = _lat_lon_to_tile(lat, lon, zoom)
    return tile_range_for_center_tile(tx, ty, width, height)


def _compute_track_gap_indices(gps_track) -> frozenset[int]:
    """Identify indices starting a new GPS segment after a fix-loss / time gap.

    Prevents drawing or interpolating a fictitious straight line across periods
    without GPS while leaving contiguous 1 Hz FIT/GPX and 10 Hz GPMF tracks intact.
    """
    n = len(gps_track or ())
    if n < 2:
        return frozenset()
    gaps: set[int] = {
        int(i) for i in (getattr(gps_track, "segment_start_indices", ()) or ())
        if 0 < int(i) < n
    }
    dts: list[float] = []
    ts_list: list[float] = []
    for p in gps_track:
        t = p[0]
        ts = t.timestamp() if hasattr(t, "timestamp") else float(t)
        ts_list.append(ts)
    for i in range(1, n):
        dt = ts_list[i] - ts_list[i - 1]
        if dt > 0.0:
            dts.append(dt)
    if dts:
        dts_sorted = sorted(dts)
        median_dt = dts_sorted[(len(dts_sorted) - 1) // 2]
        threshold = max(3.0, median_dt * 5.0)
        for i in range(1, n):
            if (ts_list[i] - ts_list[i - 1]) > threshold:
                gaps.add(i)
    return frozenset(gaps)


def iter_track_center_tiles(
    gps_track: list[tuple[datetime, float, float]], zoom: int,
) -> set[tuple[int, int]]:
    """Return every tile cell crossed by linearly interpolated GPS samples.

    ``MovingMapRenderer`` interpolates projected pixel coordinates between
    contiguous samples.  Gap boundaries are never bridged by a fictitious line.
    """
    if not gps_track:
        return set()
    gap_indices = _compute_track_gap_indices(gps_track)
    projected = []
    for _, lat, lon in gps_track:
        tx, ty, px, py = _lat_lon_to_tile(lat, lon, zoom)
        projected.append((tx + px / TILE_SIZE, ty + py / TILE_SIZE))

    cells: set[tuple[int, int]] = set()
    for point in projected:
        cells.add((math.floor(point[0]), math.floor(point[1])))
    for seg_idx, ((x0, y0), (x1, y1)) in enumerate(zip(projected, projected[1:]), 1):
        if seg_idx in gap_indices:
            continue
        cx, cy = math.floor(x0), math.floor(y0)
        end_x, end_y = math.floor(x1), math.floor(y1)
        cells.add((cx, cy))
        dx, dy = x1 - x0, y1 - y0
        step_x = 1 if dx > 0 else -1 if dx < 0 else 0
        step_y = 1 if dy > 0 else -1 if dy < 0 else 0
        t_delta_x = abs(1.0 / dx) if dx else math.inf
        t_delta_y = abs(1.0 / dy) if dy else math.inf
        next_x = ((cx + 1) - x0) / dx if dx > 0 else (x0 - cx) / -dx if dx < 0 else math.inf
        next_y = ((cy + 1) - y0) / dy if dy > 0 else (y0 - cy) / -dy if dy < 0 else math.inf
        while (cx, cy) != (end_x, end_y):
            if next_x < next_y:
                cx += step_x
                next_x += t_delta_x
                cells.add((cx, cy))
            elif next_y < next_x:
                cy += step_y
                next_y += t_delta_y
                cells.add((cx, cy))
            else:
                # At a corner include both side cells and the diagonal cell.
                cx += step_x
                cells.add((cx, cy))
                cy += step_y
                cells.add((cx, cy))
                next_x += t_delta_x
                next_y += t_delta_y
    return cells


def iter_route_tiles_chronological(
    gps_track: list[tuple[datetime, float, float]],
    zoom: int,
    render_size: int,
    start_ts: float = 0.0,
    end_ts: float | None = None,
    step_s: float = 1.0,
) -> list[tuple[int, int, int]]:
    """Return route tiles in chronological order of appearance along the GPS track.

    Uses the exact position interpolation and tile footprint geometry as
    ``MovingMapRenderer.render``, ensuring complete tile coverage from the
    initial frame through the entire export window without omissions.
    """
    if not gps_track:
        return []
    renderer = MovingMapRenderer(gps_track, zoom=zoom)
    dur = renderer._dur
    s_ts = max(0.0, min(float(start_ts), dur))
    e_ts = dur if end_ts is None else max(s_ts, min(float(end_ts), dur))

    ordered: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int, int]] = set()

    t = s_ts
    last_cx: int | None = None
    last_cy: int | None = None
    step = max(0.1, float(step_s))

    while t <= e_ts + 1e-6:
        cpx, cpy = renderer._interp_pos(t)
        cx, cy = int(cpx // TILE_SIZE), int(cpy // TILE_SIZE)
        if last_cx is not None and (abs(cx - last_cx) > 1 or abs(cy - last_cy) > 1):
            steps = max(abs(cx - last_cx), abs(cy - last_cy))
            for st in range(1, steps):
                icx = int(round(last_cx + (cx - last_cx) * (st / steps)))
                icy = int(round(last_cy + (cy - last_cy) * (st / steps)))
                tx1, tx2, ty1, ty2 = tile_range_for_center_tile(icx, icy, render_size, render_size)
                for ty in range(ty1, ty2):
                    for tx in range(tx1, tx2):
                        tile = (zoom, tx, ty)
                        if tile not in seen:
                            seen.add(tile)
                            ordered.append(tile)
        last_cx, last_cy = cx, cy
        tx1, tx2, ty1, ty2 = tile_range_for_center_tile(cx, cy, render_size, render_size)
        for ty in range(ty1, ty2):
            for tx in range(tx1, tx2):
                tile = (zoom, tx, ty)
                if tile not in seen:
                    seen.add(tile)
                    ordered.append(tile)
        t += step

    # Ensure all supercover cells (including corner crossings) are covered
    for cx, cy in iter_track_center_tiles(gps_track, zoom):
        tx1, tx2, ty1, ty2 = tile_range_for_center_tile(cx, cy, render_size, render_size)
        for ty in range(ty1, ty2):
            for tx in range(tx1, tx2):
                tile = (zoom, tx, ty)
                if tile not in seen:
                    seen.add(tile)
                    ordered.append(tile)

    return ordered


# ── Tile Accounting & Network Policy ─────────────────────────────────────

class MapTileStats:
    """Thread-safe accounting of tile access patterns during rendering."""
    tiles_requested: int = 0
    memory_hits: int = 0
    disk_hits: int = 0
    network_misses: int = 0
    network_requests: int = 0
    tile_lookup_ms: float = 0.0
    tile_disk_read_ms: float = 0.0
    tile_decode_ms: float = 0.0
    tile_download_ms: float = 0.0
    map_assemble_ms: float = 0.0
    render_frames: int = 0
    frames_with_cache_miss: int = 0
    requested_keys: set[tuple] = set()
    frame_times_with_miss_ms = deque(maxlen=4096)
    frame_times_without_miss_ms = deque(maxlen=4096)
    _lock = threading.Lock()

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls.tiles_requested = 0
            cls.memory_hits = 0
            cls.disk_hits = 0
            cls.network_misses = 0
            cls.network_requests = 0
            cls.tile_lookup_ms = 0.0
            cls.tile_disk_read_ms = 0.0
            cls.tile_decode_ms = 0.0
            cls.tile_download_ms = 0.0
            cls.map_assemble_ms = 0.0
            cls.render_frames = 0
            cls.frames_with_cache_miss = 0
            cls.requested_keys.clear()
            cls.frame_times_with_miss_ms.clear()
            cls.frame_times_without_miss_ms.clear()

    @classmethod
    def record_timing(cls, field: str, elapsed_ms: float) -> None:
        with cls._lock:
            setattr(cls, field, getattr(cls, field) + float(elapsed_ms))

    @classmethod
    def record_render_frame(cls, elapsed_ms: float, cache_miss: bool) -> None:
        with cls._lock:
            cls.render_frames += 1
            if cache_miss:
                cls.frames_with_cache_miss += 1
                cls.frame_times_with_miss_ms.append(float(elapsed_ms))
            else:
                cls.frame_times_without_miss_ms.append(float(elapsed_ms))

    @staticmethod
    def _p90(values) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        index = min(len(ordered) - 1, int(math.ceil(len(ordered) * 0.90)) - 1)
        return float(ordered[index])

    @classmethod
    def get_stats(cls) -> dict[str, int | float]:
        with cls._lock:
            return {
                "tiles_requested": cls.tiles_requested,
                "memory_hits": cls.memory_hits,
                "disk_hits": cls.disk_hits,
                "network_misses": cls.network_misses,
                "network_requests": cls.network_requests,
                "map_cache_hits": cls.memory_hits + cls.disk_hits,
                "map_cache_misses": cls.network_misses,
                "network_fetches": cls.network_requests,
                "render_unique_tiles": len(cls.requested_keys),
                "tile_lookup_ms": round(cls.tile_lookup_ms, 3),
                "tile_disk_read_ms": round(cls.tile_disk_read_ms, 3),
                "tile_decode_ms": round(cls.tile_decode_ms, 3),
                "tile_download_ms": round(cls.tile_download_ms, 3),
                "map_assemble_ms": round(cls.map_assemble_ms, 3),
                "render_frames": cls.render_frames,
                "frames_with_cache_miss": cls.frames_with_cache_miss,
                "p90_frame_time_with_miss_ms": cls._p90(cls.frame_times_with_miss_ms),
                "p90_frame_time_without_miss_ms": cls._p90(cls.frame_times_without_miss_ms),
            }


def reset_map_tile_stats() -> None:
    MapTileStats.reset()


def get_map_tile_stats() -> dict[str, int | float]:
    return MapTileStats.get_stats()


_map_network_allowed: bool = True
_export_map_network_lock_depth: int = 0
_worker_map_network_locked: bool = False
_map_network_lock = threading.Lock()


def set_map_network_allowed(allowed: bool) -> None:
    """Set the user/session map-network permission without clearing any active export lock."""
    global _map_network_allowed
    with _map_network_lock:
        _map_network_allowed = bool(allowed)


def is_user_map_network_allowed() -> bool:
    """Return the user/session map-network permission independent of temporary export locks."""
    with _map_network_lock:
        return _map_network_allowed


def sync_map_network_from_preferences() -> bool:
    """Load persisted user choice (unset -> False) into session permission without touching export locks."""
    from src.export_paths import load_map_online_tiles_enabled
    enabled = bool(load_map_online_tiles_enabled())
    set_map_network_allowed(enabled)
    return enabled


def begin_export_map_network_lock() -> None:
    """Temporarily block map network access during an export without altering user preference."""
    global _export_map_network_lock_depth
    with _map_network_lock:
        _export_map_network_lock_depth += 1


def end_export_map_network_lock() -> None:
    """Release one temporary export network lock without altering user preference."""
    global _export_map_network_lock_depth
    with _map_network_lock:
        _export_map_network_lock_depth = max(0, _export_map_network_lock_depth - 1)


def lock_worker_map_network() -> None:
    """Permanently disable map network access for an export child/worker process."""
    global _worker_map_network_locked
    with _map_network_lock:
        _worker_map_network_locked = True


def is_map_network_allowed() -> bool:
    """Effective permission: user must allow online maps AND no export lock may be active."""
    with _map_network_lock:
        if _worker_map_network_locked or _export_map_network_lock_depth > 0:
            return False
        return _map_network_allowed


# ── TileCache (SQLite + in-memory LRU) ──────────────────────────────────

class TileCache:
    """Two-level cache: SQLite on disk + bounded in-memory LRU."""

    _mem: dict = {}
    _mem_uctx: dict = {}
    _mem_order: list = []
    _max_mem = 256               # max tiles kept in RAM
    _lock = threading.Lock()
    _content_revision = 0

    @classmethod
    def content_revision(cls):
        with cls._lock:
            return cls._content_revision

    @classmethod
    def clear_memory_cache(cls):
        with cls._lock:
            cls._mem.clear()
            cls._mem_uctx.clear()
            cls._mem_order.clear()
            cls._content_revision += 1

    def __init__(self, cache_dir: Path | None = None):
        if cache_dir is not None:
            d = Path(cache_dir).resolve()
        else:
            try:
                from src.export_paths import load_map_tile_cache_dir
                d = load_map_tile_cache_dir()
            except Exception:
                from src.msix_runtime import get_default_map_tile_cache_dir
                d = get_default_map_tile_cache_dir()
        self._dir = d
        self._db = d / "tilecache.sqlite"
        self._puts_count = 0
        self._init_db()

    @property
    def db_path(self) -> Path:
        return self._db

    @property
    def dir_path(self) -> Path:
        return self._dir

    def _init_db(self) -> None:
        """Migrate transactionally; never infer missing legacy identity fields."""
        self._dir.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(str(self._db), timeout=30.0)) as c:
            c.execute("PRAGMA busy_timeout=30000")
            exists = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tiles'").fetchone()
            if exists:
                info = c.execute("PRAGMA table_info(tiles)").fetchall()
                pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
                expected = ['provider', 'service', 'version', 'user_context', 'style', 'z', 'x', 'y']
                if pk != expected:
                    # SQLite backup includes committed WAL pages. Never overwrite an earlier copy.
                    import uuid
                    backup = self._db.with_name(self._db.name + '.pre-context-' + uuid.uuid4().hex + '.bak')
                    with contextlib.closing(sqlite3.connect(str(backup))) as dest:
                        c.backup(dest)
                        if dest.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                            raise sqlite3.DatabaseError('Cache backup integrity check failed')
            c.execute('BEGIN IMMEDIATE')
            exists = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tiles'").fetchone()
            if exists:
                info = c.execute('PRAGMA table_info(tiles)').fetchall()
                pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
                if pk != ['provider', 'service', 'version', 'user_context', 'style', 'z', 'x', 'y']:
                    if c.execute("SELECT 1 FROM sqlite_master WHERE name='tiles_legacy'").fetchone():
                        raise sqlite3.DatabaseError('tiles_legacy already exists; migration requires inspection')
                    c.execute('ALTER TABLE tiles RENAME TO tiles_legacy')
                    exists = False
                    migrating = True
                else:
                    migrating = False
            else:
                migrating = False
            if not exists:
                c.execute("CREATE TABLE tiles(provider TEXT NOT NULL, service TEXT NOT NULL, version TEXT NOT NULL, user_context TEXT NOT NULL, style TEXT NOT NULL, z INT NOT NULL, x INT NOT NULL, y INT NOT NULL, data BLOB, cached_at REAL, expires_at REAL, etag TEXT, last_modified TEXT, PRIMARY KEY(provider,service,version,user_context,style,z,x,y))")
                if migrating:
                    cols = {r[1] for r in c.execute('PRAGMA table_info(tiles_legacy)')}
                    required = {'provider','service','version','user_context','style','z','x','y','data'}
                    if required <= cols:
                        optional = ','.join(n if n in cols else 'NULL' for n in ('cached_at','expires_at','etag','last_modified'))
                        c.execute("INSERT INTO tiles SELECT provider,service,version,user_context,style,z,x,y,data," + optional + " FROM tiles_legacy WHERE provider IS NOT NULL AND provider != '' AND service IS NOT NULL AND service != '' AND version IS NOT NULL AND version != '' AND user_context IS NOT NULL AND user_context != '' AND (provider != 'satellite' OR (length(user_context)=16 AND user_context NOT GLOB '*[^0-9a-f]*'))")
            c.execute('CREATE INDEX IF NOT EXISTS idx_tiles_context_expires ON tiles(expires_at)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_tiles_context_cached ON tiles(cached_at)')
            c.commit()

    @staticmethod
    def _is_corruption_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(err in msg for err in ("corrupt", "malformed", "not a database", "disk i/o error"))

    def _repair_corrupt_db_locked(self, exc: Exception) -> None:
        """Replace a corrupt SQLite cache with a fresh DB while caller already holds ``self._lock``."""
        if not self._is_corruption_error(exc):
            return
        print(f"[MAP TILE CACHE] Wykryto uszkodzenie bazy SQLite ({exc}). Próba bezpiecznej naprawy...", flush=True)
        try:
            corrupt_backup = self._db.with_name(f"tilecache.sqlite.corrupt.{int(time.time())}")
            if corrupt_backup.exists():
                import uuid
                corrupt_backup = self._db.with_name(f"tilecache.sqlite.corrupt.{int(time.time())}.{uuid.uuid4().hex[:8]}")
            if self._db.exists():
                self._db.replace(corrupt_backup)
            for suffix in ("-wal", "-shm"):
                p = self._db.with_name(self._db.name + suffix)
                if p.exists():
                    p.unlink(missing_ok=True)
            self._init_db()
            print(f"[MAP TILE CACHE] Utworzono nową bazę SQLite. Kopia zapasowa: {corrupt_backup}", flush=True)
        except Exception as e:
            print(f"[MAP TILE CACHE] Błąd podczas naprawy bazy: {e}", flush=True)

    def _handle_db_corruption(self, exc: Exception) -> None:
        if not self._is_corruption_error(exc):
            return
        with self._lock:
            self._repair_corrupt_db_locked(exc)

    @staticmethod
    def _is_expired(style: str, cached_at: float | None, expires_at: float | None) -> bool:
        now = time.time()
        if expires_at is not None and now > expires_at:
            return True
        caps = MapProviderRegistry.get_capabilities(style)
        if caps.cache_max_age is not None:
            max_age_s = float(caps.cache_max_age) * 86400.0
            if cached_at is not None and (now - cached_at) > max_age_s:
                return True
        return False

    def _identity(self, z, x, y, style, provider=None, service=None, version=None, user_context=None):
        provider = provider or MapProviderRegistry.resolve_provider_id(style)
        service = service or ("World_Imagery" if provider == "satellite" else "standard")
        version = version or "v1"
        if user_context is None:
            if provider == "satellite":
                from src.integrations.esri import get_esri_user_context
                user_context = get_esri_user_context()
            else:
                user_context = "public"
        return (provider, service, version, user_context, style, int(z), int(x), int(y))

    def get_tile_metadata(self, z, x, y, style, *, provider=None, service=None, version=None, user_context=None):
        key = self._identity(z, x, y, style, provider, service, version, user_context)
        c = None
        try:
            c = sqlite3.connect(str(self._db), timeout=5.0)
            row = c.execute("SELECT cached_at,expires_at,etag,last_modified,data FROM tiles WHERE provider=? AND service=? AND version=? AND user_context=? AND style=? AND z=? AND x=? AND y=?", key).fetchone()
        except sqlite3.DatabaseError as exc:
            if c is not None:
                c.close()
                c = None
            self._handle_db_corruption(exc)
            return None
        finally:
            if c is not None:
                c.close()
        if row is None:
            return None
        return dict(zip(('cached_at','expires_at','etag','last_modified','data','provider','service','version','user_context'), (*row, *key[:4])))

    def get_tiles_metadata_batch(
        self,
        keys,
        style,
        *,
        provider=None,
        service=None,
        version=None,
        user_context=None,
        include_data: bool = True,
    ) -> dict[tuple[int, int, int], dict]:
        """Batch-fetch tile metadata for many ``(z, x, y)`` keys over ONE SQLite connection."""
        key_list = [(int(z), int(x), int(y)) for z, x, y in (keys or ())]
        if not key_list:
            return {}
        base_id = self._identity(0, 0, 0, style, provider, service, version, user_context)
        prov, svc, ver, uctx, sty = base_id[:5]
        out: dict[tuple[int, int, int], dict] = {}
        c = None
        try:
            c = sqlite3.connect(str(self._db), timeout=5.0)
            cols = (
                "cached_at,expires_at,etag,last_modified,data"
                if include_data
                else "cached_at,expires_at,etag,last_modified,LENGTH(data)"
            )
            sql = (
                f"SELECT {cols} FROM tiles "
                "WHERE provider=? AND service=? AND version=? AND user_context=? AND style=? "
                "AND z=? AND x=? AND y=?"
            )
            cur = c.cursor()
            for z, x, y in key_list:
                row = cur.execute(sql, (prov, svc, ver, uctx, sty, z, x, y)).fetchone()
                if row is None:
                    continue
                if include_data:
                    out[(z, x, y)] = {
                        "cached_at": row[0],
                        "expires_at": row[1],
                        "etag": row[2],
                        "last_modified": row[3],
                        "data": row[4],
                        "provider": prov,
                        "service": svc,
                        "version": ver,
                        "user_context": uctx,
                    }
                else:
                    out[(z, x, y)] = {
                        "cached_at": row[0],
                        "expires_at": row[1],
                        "etag": row[2],
                        "last_modified": row[3],
                        "has_data": bool(row[4] and int(row[4]) > 0),
                        "provider": prov,
                        "service": svc,
                        "version": ver,
                        "user_context": uctx,
                    }
        except sqlite3.DatabaseError as exc:
            if c is not None:
                c.close()
                c = None
            self._handle_db_corruption(exc)
            return {}
        finally:
            if c is not None:
                c.close()
        return out

    @staticmethod
    def _is_usable(style: str, cached_at: float | None, expires_at: float | None) -> bool:
        """Can a stored tile be drawn (Preview/export) without the network?

        - Standard providers (CARTO/OSM/custom): usable when not expired
          (honors HTTP ``Cache-Control``/``Expires`` and provider max age).
        - Providers with ``allows_offline_cache=False`` (Esri World Imagery):
          * When explicit cache-only/offline mode is active (``not is_map_network_allowed()``),
            only HTTP-fresh tiles (``not _is_expired``) are reused, honoring
            ``allows_http_cache=True`` without turning short-lived tiles into a
            30-day offline archive.
          * When online (revalidation permitted), a tile whose HTTP max-age
            expired may still serve as ``stale-if-error`` up to ``cache_max_age``
            (30 days) if ``expires_at > cached_at`` (P10.53B).
        """
        caps = MapProviderRegistry.get_capabilities(style)
        if not caps.allows_offline_cache and not is_map_network_allowed():
            return not TileCache._is_expired(style, cached_at, expires_at)
        if MapProviderRegistry.resolve_provider_id(style) != "satellite":
            return not TileCache._is_expired(style, cached_at, expires_at)
        if expires_at is not None and cached_at is not None and float(expires_at) <= float(cached_at):
            # no-cache / no freshness lifetime: never used without revalidation.
            return not TileCache._is_expired(style, cached_at, expires_at)
        if caps.cache_max_age is None or cached_at is None:
            return True
        return (time.time() - float(cached_at)) <= float(caps.cache_max_age) * 86400.0

    def has(self, z, x, y, style, **identity):
        meta = self.get_tile_metadata(z, x, y, style, **identity)
        return bool(meta and meta.get('data') and self._is_usable(style, meta['cached_at'], meta['expires_at']))

    def has_many(self, tiles, style):
        return {t for t in tiles if self.has(*t, style)}

    def get(self, z, x, y, style, **identity):
        started = time.perf_counter()
        logical_key = (z, x, y, style)
        with MapTileStats._lock:
            MapTileStats.tiles_requested += 1
            MapTileStats.requested_keys.add(logical_key)
        meta = self.get_tile_metadata(z, x, y, style, **identity)
        if not meta or not meta.get('data') or not self._is_usable(style, meta['cached_at'], meta['expires_at']):
            with MapTileStats._lock:
                MapTileStats.network_misses += 1
            return None
        try:
            img = Image.open(io.BytesIO(meta['data'])).convert('RGBA')
        except Exception:
            return None
        with MapTileStats._lock:
            MapTileStats.disk_hits += 1
        MapTileStats.record_timing('tile_lookup_ms', (time.perf_counter() - started) * 1000.0)
        return img

    def put(self, z, x, y, style, data, cached_at=None, expires_at=None, etag=None,
            last_modified=None, service=None, version=None, user_context=None, no_store=False, provider=None):
        if no_store:
            return
        key = self._identity(z, x, y, style, provider, service, version, user_context)
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
        except Exception:
            return
        ts = time.time() if cached_at is None else cached_at
        with contextlib.closing(sqlite3.connect(str(self._db), timeout=5.0)) as c:
            c.execute("INSERT OR REPLACE INTO tiles(provider,service,version,user_context,style,z,x,y,data,cached_at,expires_at,etag,last_modified) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (*key, data, ts, expires_at, etag, last_modified))
            c.commit()
        with self._lock:
            type(self)._content_revision += 1
        self._puts_count += 1
        if self._puts_count % 50 == 0:
            self.prune_if_needed()

    def touch(self, z, x, y, style, new_cached_at, new_expires_at=None, *, etag=None, last_modified=None, provider=None, service=None, version=None, user_context=None):
        key = self._identity(z, x, y, style, provider, service, version, user_context)
        with contextlib.closing(sqlite3.connect(str(self._db), timeout=5.0)) as c:
            c.execute("UPDATE tiles SET cached_at=?, expires_at=?, etag=COALESCE(?,etag), last_modified=COALESCE(?,last_modified) WHERE provider=? AND service=? AND version=? AND user_context=? AND style=? AND z=? AND x=? AND y=?", (new_cached_at,new_expires_at,etag,last_modified,*key))
            c.commit()

    def delete_tile(self, z, x, y, style, **identity):
        key = self._identity(z, x, y, style, **identity)
        with contextlib.closing(sqlite3.connect(str(self._db), timeout=5.0)) as c:
            c.execute("DELETE FROM tiles WHERE provider=? AND service=? AND version=? AND user_context=? AND style=? AND z=? AND x=? AND y=?", key)
            c.commit()

    def get_storage_stats(self) -> dict[str, Any]:
        total_bytes = 0
        for name in (self._db.name, self._db.name + "-wal", self._db.name + "-shm"):
            p = self._db.with_name(name)
            try:
                if p.is_file():
                    total_bytes += p.stat().st_size
            except OSError:
                pass
        tiles_count = 0
        c = None
        try:
            c = sqlite3.connect(str(self._db), timeout=5.0)
            r = c.execute("SELECT COUNT(*) FROM tiles").fetchone()
            if r:
                tiles_count = int(r[0])
        except Exception:
            pass
        finally:
            if c:
                try:
                    c.close()
                except Exception:
                    pass

        if total_bytes < 1024 * 1024:
            size_str = f"{total_bytes / 1024:.1f} KB"
        elif total_bytes < 1024 * 1024 * 1024:
            size_str = f"{total_bytes / (1024 * 1024):.1f} MB"
        else:
            size_str = f"{total_bytes / (1024 * 1024 * 1024):.2f} GB"

        return {
            "bytes": total_bytes,
            "size_str": size_str,
            "tiles_count": tiles_count,
            "dir": str(self._dir),
            "db_path": str(self._db),
        }

    def clear(self) -> dict[str, int]:
        with self._lock:
            self._mem.clear()
            self._mem_uctx.clear()
            self._mem_order.clear()
            type(self)._content_revision += 1
            deleted_count = 0
            c = None
            try:
                c = sqlite3.connect(str(self._db), timeout=10.0)
                r = c.execute("SELECT COUNT(*) FROM tiles").fetchone()
                deleted_count = int(r[0]) if r else 0
                c.execute("DELETE FROM tiles")
                c.commit()
                c.execute("VACUUM")
            except sqlite3.DatabaseError as exc:
                if c:
                    try:
                        c.close()
                    except Exception:
                        pass
                    c = None
                self._repair_corrupt_db_locked(exc)
            except Exception:
                pass
            finally:
                if c:
                    try:
                        c.close()
                    except Exception:
                        pass
        # Acquire the Esri client lock only after releasing TileCache._lock.
        try:
            from src.integrations.esri import esri_client
            esri_client.clear_ram()
        except Exception:
            pass
        return {"deleted_tiles": deleted_count}

    def set_cache_dir(self, new_dir: Path | str) -> None:
        with self._lock:
            self._mem.clear()
            self._mem_uctx.clear()
            self._mem_order.clear()
            type(self)._content_revision += 1
            d = Path(new_dir).resolve()
            d.mkdir(parents=True, exist_ok=True)
            self._dir = d
            self._db = d / "tilecache.sqlite"
            self._init_db()
        # Avoid retaining Esri session tiles from the previous cache directory.
        # Acquire the client lock only after releasing the TileCache lock.
        from src.integrations.esri import esri_client
        esri_client.clear_ram()

    def migrate_cache(self, target_dir: Path | str) -> tuple[bool, str]:
        target_dir = Path(target_dir).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        target_db = target_dir / "tilecache.sqlite"
        target_tmp = target_dir / "tilecache.sqlite.tmp"

        if self._db.resolve() == target_db.resolve():
            return True, ""

        if not self._db.exists():
            return True, ""

        with self._lock:
            try:
                c_wal = sqlite3.connect(str(self._db), timeout=10.0)
                try:
                    c_wal.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    c_wal.close()

                source_count = 0
                c_src = sqlite3.connect(str(self._db), timeout=5.0)
                try:
                    r = c_src.execute("SELECT COUNT(*) FROM tiles").fetchone()
                    source_count = int(r[0]) if r else 0
                finally:
                    c_src.close()

                import shutil
                shutil.copy2(str(self._db), str(target_tmp))

                target_count = 0
                tc = sqlite3.connect(str(target_tmp), timeout=5.0)
                try:
                    r = tc.execute("SELECT COUNT(*) FROM tiles").fetchone()
                    target_count = int(r[0]) if r else 0
                finally:
                    tc.close()

                if target_count != source_count:
                    target_tmp.unlink(missing_ok=True)
                    return False, f"Niezgodność liczby kafelków po skopiowaniu ({target_count} != {source_count})"

                target_tmp.replace(target_db)
                return True, ""
            except Exception as exc:
                target_tmp.unlink(missing_ok=True)
                return False, str(exc)

    def prune_if_needed(self, max_bytes: int | None = None) -> int:
        if max_bytes is None:
            try:
                from src.export_paths import load_map_tile_cache_max_gb
                max_bytes = int(load_map_tile_cache_max_gb() * (1024**3))
            except Exception:
                max_bytes = int(5.0 * (1024**3))

        stats = self.get_storage_stats()
        if stats["bytes"] <= max_bytes:
            return 0

        pruned = 0
        with self._lock:
            c = None
            try:
                c = sqlite3.connect(str(self._db), timeout=10.0)
                now = time.time()
                res = c.execute("DELETE FROM tiles WHERE expires_at IS NOT NULL AND expires_at < ?", (now,))
                pruned += res.rowcount
                c.commit()

                stats_now = self.get_storage_stats()
                if stats_now["bytes"] > max_bytes and stats_now["tiles_count"] > 10:
                    limit_prune = max(1, stats_now["tiles_count"] // 5)
                    c.execute(
                        "DELETE FROM tiles WHERE rowid IN ("
                        "SELECT rowid FROM tiles ORDER BY cached_at ASC LIMIT ?)",
                        (limit_prune,),
                    )
                    pruned += limit_prune
                    c.commit()
                    c.execute("PRAGMA wal_checkpoint(PASSIVE)")
            except sqlite3.DatabaseError as exc:
                if c:
                    try:
                        c.close()
                    except Exception:
                        pass
                    c = None
                self._repair_corrupt_db_locked(exc)
            except Exception:
                pass
            finally:
                if c:
                    try:
                        c.close()
                    except Exception:
                        pass
        return pruned

# ── Tile download ───────────────────────────────────────────────────────

_last_fetch = 0.0
_fetch_lock = threading.Lock()

def _download_tile_raw(z, x, y, style, opener=None) -> bytes | None:
    global _last_fetch
    if not is_map_network_allowed():
        print(f"[MAP CACHE MISS DURING RENDER] provider={style} z={z} x={x} y={y}", flush=True)
        from src.project_preparation import contract
        contract.note_map_miss(style, (z, x, y))
        return None
    if MapProviderRegistry.resolve_provider_id(style) != "satellite":
        from src.project_preparation import contract, ExportNetworkForbidden
        try:
            contract.guard_network(f"tiles:{style}")
        except ExportNetworkForbidden:
            return None
    from src.gui.map_viewport_prefetch import SC_H_PREVIEW_TILES_THREAD
    if opener is None and threading.current_thread().name == SC_H_PREVIEW_TILES_THREAD:
        from src.gui.map_viewport_prefetch import preview_viewport_prefetch
        opener = preview_viewport_prefetch.opener
    if MapProviderRegistry.resolve_provider_id(style) == "satellite":
        from src.integrations.esri import esri_client, EsriError
        try:
            return esri_client.tile(z, x, y, opener=opener)
        except EsriError:
            return None
    with MapTileStats._lock:
        MapTileStats.network_requests += 1

    url = MapProviderRegistry.format_tile_url(style, z=z, x=x, y=y)
    if not url:
        return None

    cache = get_shared_tile_cache()
    meta = cache.get_tile_metadata(z, x, y, style) if hasattr(cache, "get_tile_metadata") else None

    download_started = time.perf_counter()
    with _fetch_lock:
        e = time.time() - _last_fetch
        if e < REQUEST_DELAY:
            time.sleep(REQUEST_DELAY - e)
        try:
            headers = {"User-Agent": USER_AGENT}
            if meta:
                if meta.get("etag"):
                    headers["If-None-Match"] = meta["etag"]
                if meta.get("last_modified"):
                    headers["If-Modified-Since"] = meta["last_modified"]
            req = urllib.request.Request(url, headers=headers)
            open_call = opener.open if opener is not None else urllib.request.urlopen
            with open_call(req, timeout=5) as r:
                data = r.read()
                # Parse expiration and etag
                cache_control = r.headers.get("Cache-Control", "")
                expires_hdr = r.headers.get("Expires", "")
                etag = r.headers.get("ETag") or (meta.get("etag") if meta else None)
                last_modified = r.headers.get("Last-Modified") or (meta.get("last_modified") if meta else None)
                expires_at = None
                if "max-age=" in cache_control:
                    try:
                        m = re.search(r"max-age=(\d+)", cache_control)
                        if m:
                            expires_at = time.time() + float(m.group(1))
                    except Exception:
                        pass
                if expires_at is None and expires_hdr:
                    try:
                        import email.utils
                        parsed = email.utils.parsedate_to_datetime(expires_hdr)
                        if parsed:
                            expires_at = parsed.timestamp()
                    except Exception:
                        pass
                cache.put(z, x, y, style, data, cached_at=time.time(), expires_at=expires_at, etag=etag, last_modified=last_modified)
        except urllib.error.HTTPError as e:
            if e.code == 304 and meta and meta.get("data"):
                # HTTP 304 Not Modified: revalidation success!
                caps = MapProviderRegistry.get_capabilities(style)
                ttl = float(caps.cache_max_age or 7) * 86400.0
                cache.touch(z, x, y, style, new_cached_at=time.time(), new_expires_at=time.time() + ttl)
                return meta["data"]
            safe_url = mask_url(url)
            if e.code == 401:
                print(f"[MAP HTTP 401] Unauthorized for provider='{style}' ({safe_url}). API key required or invalid.", flush=True)
            elif e.code == 403:
                print(f"[MAP HTTP 403] Forbidden for provider='{style}' ({safe_url}). Access denied.", flush=True)
            elif e.code == 429:
                print(f"[MAP HTTP 429] Rate limit exceeded for provider='{style}' ({safe_url}).", flush=True)
            else:
                print(f"[MAP HTTP {e.code}] Error fetching tile {z}/{x}/{y} from {safe_url}", flush=True)
            if meta and meta.get("data"):
                return meta["data"]
            return None
        except Exception:
            if meta and meta.get("data"):
                return meta["data"]
            return None
        finally:
            MapTileStats.record_timing(
                "tile_download_ms", (time.perf_counter() - download_started) * 1000.0,
            )
            _last_fetch = time.time()
    return data

# ── Shared tile cache + map geometry helpers (MapPreload) ──────────────

_shared_cache: Optional["TileCache"] = None


def get_shared_tile_cache() -> "TileCache":
    """Return the process-wide shared TileCache (SQLite, style-aware).

    The MapPreload worker and every MovingMapRenderer write to the same
    SQLite file + shared in-memory LRU, so overview tiles prepared during
    project load are immediately visible to the map indicator.
    """
    global _shared_cache
    if _shared_cache is None:
        _shared_cache = TileCache()
    else:
        try:
            from src.export_paths import load_map_tile_cache_dir
            target = load_map_tile_cache_dir()
            if target and _shared_cache.dir_path != target:
                _shared_cache.set_cache_dir(target)
        except Exception:
            pass
    return _shared_cache


def download_tile_shared(z: int, x: int, y: int, style: str, opener=None) -> Image.Image | None:
    """Download (or load from the shared cache) one tile.

    Runs synchronously — call on a worker thread.  Returns the decoded
    RGBA image (also cached), or None on network/cache failure.
    """
    cache = get_shared_tile_cache()
    cached = cache.get(z, x, y, style)
    if cached is not None:
        return cached
    data = _download_tile_raw(z, x, y, style, opener=opener)
    if data is None:
        return None
    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return None
    # Esri transport has already applied the response's HTTP cache policy.
    # Re-inserting here would persist a no-store or no-cache response.
    if MapProviderRegistry.resolve_provider_id(style) != "satellite":
        cache.put(z, x, y, style, data)
    return img


# ── RouteTilePrefetcher (Chronological streaming for export) ─────────────

class RouteTilePrefetcher:
    """Chronological background tile prefetcher for video export.

    Downloads route tiles in chronological sequence while respecting fair-use rate limits.
    Provides synchronous priority fetching on cache misses so frames never render blank tiles.
    """
    def __init__(
        self,
        tiles: list[tuple[int, int, int]],
        style: str,
        cache: TileCache | None = None,
        cancel_event: Any = None,
    ):
        if not MapProviderRegistry.can_prefetch(style):
            print(f"[MAP POLICY] RouteTilePrefetcher disabled for provider '{style}' (bulk prefetch forbidden by policy).", flush=True)
            self._tiles = []
        else:
            self._tiles = list(tiles)
        self._style = style
        self._cache = cache or get_shared_tile_cache()
        self._cancel_event = cancel_event
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._priority_queue = deque()
        self._priority_events: dict[tuple[int, int, int], threading.Event] = {}
        self._thread: threading.Thread | None = None
        self.downloaded_count = 0
        self.priority_waits = 0
        self.priority_wait_ms = 0.0
        self._is_running = False

    def start(self) -> None:
        with self._lock:
            if self._is_running:
                return
            self._is_running = True
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run, name="RouteTilePrefetcher", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        with self._lock:
            for ev in list(self._priority_events.values()):
                ev.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        with self._lock:
            self._is_running = False

    def request_priority(self, z: int, x: int, y: int) -> threading.Event:
        tile_key = (z, x, y)
        with self._lock:
            if tile_key not in self._priority_events:
                self._priority_events[tile_key] = threading.Event()
            if tile_key not in self._priority_queue:
                self._priority_queue.appendleft(tile_key)
            return self._priority_events[tile_key]

    def wait_for_tile(self, z: int, x: int, y: int, timeout: float = 8.0) -> Image.Image | None:
        t0 = time.perf_counter()
        # Fast check if already in cache
        cached = self._cache.get(z, x, y, self._style)
        if cached is not None:
            return cached

        with self._lock:
            self.priority_waits += 1

        if self._is_running and not self._stop_event.is_set():
            ev = self.request_priority(z, x, y)
            ev.wait(timeout=timeout)
            cached = self._cache.get(z, x, y, self._style)
            if cached is not None:
                with self._lock:
                    self.priority_wait_ms += (time.perf_counter() - t0) * 1000.0
                return cached

        # Direct download fallback if event timed out or thread not running
        if not is_map_network_allowed():
            return None
        d = _download_tile_raw(z, x, y, self._style)
        if d:
            self._cache.put(z, x, y, self._style, d)
            with self._lock:
                self.downloaded_count += 1
                self.priority_wait_ms += (time.perf_counter() - t0) * 1000.0
            return self._cache.get(z, x, y, self._style)

        with self._lock:
            self.priority_wait_ms += (time.perf_counter() - t0) * 1000.0
        return None

    def _run(self) -> None:
        tile_idx = 0
        total_tiles = len(self._tiles)
        while not self._stop_event.is_set():
            if self._cancel_event is not None and self._cancel_event.is_set():
                break

            target_tile = None
            with self._lock:
                if self._priority_queue:
                    target_tile = self._priority_queue.popleft()

            if target_tile is None:
                if tile_idx < total_tiles:
                    target_tile = self._tiles[tile_idx]
                    tile_idx += 1
                else:
                    time.sleep(0.05)
                    continue

            z, x, y = target_tile
            if self._cache.has(z, x, y, self._style) or not is_map_network_allowed():
                with self._lock:
                    ev = self._priority_events.pop((z, x, y), None)
                    if ev:
                        ev.set()
                continue

            data = _download_tile_raw(z, x, y, self._style)
            if data:
                self._cache.put(z, x, y, self._style, data)
                with self._lock:
                    self.downloaded_count += 1

            with self._lock:
                ev = self._priority_events.pop((z, x, y), None)
                if ev:
                    ev.set()

    def get_stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "total_tiles": len(self._tiles),
                "downloaded_count": self.downloaded_count,
                "priority_waits": self.priority_waits,
                "priority_wait_ms": round(self.priority_wait_ms, 2),
                "is_running": self._is_running,
            }


_active_route_prefetcher: Optional[RouteTilePrefetcher] = None
_prefetcher_lock = threading.Lock()


def set_active_route_prefetcher(prefetcher: Optional[RouteTilePrefetcher]) -> None:
    global _active_route_prefetcher
    with _prefetcher_lock:
        if _active_route_prefetcher is not None and _active_route_prefetcher is not prefetcher:
            try:
                _active_route_prefetcher.stop()
            except Exception:
                pass
        _active_route_prefetcher = prefetcher


def get_active_route_prefetcher() -> Optional[RouteTilePrefetcher]:
    with _prefetcher_lock:
        return _active_route_prefetcher


def stop_active_route_prefetcher() -> None:
    global _active_route_prefetcher
    with _prefetcher_lock:
        if _active_route_prefetcher is not None:
            try:
                _active_route_prefetcher.stop()
            except Exception:
                pass
            _active_route_prefetcher = None


def bounds_from_track(gps_track) -> tuple[float, float, float, float] | None:
    """Return (min_lat, min_lon, max_lat, max_lon) for a GPS track."""
    lats = []
    lons = []
    for _, lat, lon in gps_track:
        if lat is None or lon is None:
            continue
        lats.append(float(lat))
        lons.append(float(lon))
    if not lats:
        return None
    return min(lats), min(lons), max(lats), max(lons)


def bounds_center(bounds) -> tuple[float, float] | None:
    if not bounds:
        return None
    return (bounds[0] + bounds[2]) / 2.0, (bounds[1] + bounds[3]) / 2.0


def _tile_count_for_bounds(bounds, zoom: int) -> int:
    """Approximate number of tiles covering *bounds* at *zoom*."""
    min_lat, min_lon, max_lat, max_lon = bounds
    n = 2 ** zoom
    tx0 = int((min_lon + 180.0) / 360.0 * n)
    tx1 = int((max_lon + 180.0) / 360.0 * n)
    lat_rad0 = math.radians(max_lat)
    lat_rad1 = math.radians(min_lat)
    ty0 = int((1.0 - math.log(math.tan(lat_rad0) + 1.0 / math.cos(lat_rad0)) / math.pi) / 2.0 * n)
    ty1 = int((1.0 - math.log(math.tan(lat_rad1) + 1.0 / math.cos(lat_rad1)) / math.pi) / 2.0 * n)
    return max(1, abs(tx1 - tx0) + 1) * max(1, abs(ty1 - ty0) + 1)


def overview_zoom_for(
    bounds,
    max_tiles: int = 16,
    min_zoom: int = 3,
    max_zoom: int = 14,
) -> int:
    """Pick the highest zoom whose tile count for *bounds* fits in *max_tiles*.

    Used for the fast coarse/overview map prepared during project load.
    """
    if not bounds:
        return min_zoom
    best = min_zoom
    for z in range(min_zoom, max_zoom + 1):
        if _tile_count_for_bounds(bounds, z) <= max_tiles:
            best = z
        else:
            break
    return best


def overview_tile_plan(bounds, zoom: int) -> list[tuple[int, int, int]]:
    """Return the list of (z, x, y) tiles covering *bounds* at *zoom*."""
    if not bounds:
        return []
    min_lat, min_lon, max_lat, max_lon = bounds
    n = 2 ** zoom
    tx0 = int((min_lon + 180.0) / 360.0 * n)
    tx1 = int((max_lon + 180.0) / 360.0 * n)
    lat_rad0 = math.radians(max_lat)
    lat_rad1 = math.radians(min_lat)
    ty0 = int((1.0 - math.log(math.tan(lat_rad0) + 1.0 / math.cos(lat_rad0)) / math.pi) / 2.0 * n)
    ty1 = int((1.0 - math.log(math.tan(lat_rad1) + 1.0 / math.cos(lat_rad1)) / math.pi) / 2.0 * n)
    return [
        (zoom, tx, ty)
        for ty in range(min(ty0, ty1), max(ty0, ty1) + 1)
        for tx in range(min(tx0, tx1), max(tx0, tx1) + 1)
    ]


def build_overview_image(
    bounds,
    zoom: int,
    plan: list[tuple[int, int, int]],
    gps_track,
    style: str = DEFAULT_STYLE,
) -> Image.Image | None:
    """Stitch the overview tiles + draw the GPS route into one coarse image.

    Returns ``None`` when no tile could be loaded.  Used by MapPreload as the
    immediate "Level 1" map image (scaled to the widget by the renderer).
    """
    if Image is None or not plan:
        return None
    cache = get_shared_tile_cache()
    tiles = {}
    for z, x, y in plan:
        t = cache.get(z, x, y, style)
        if t is not None:
            tiles[(x, y)] = t
    if not tiles:
        return None
    xs = [x for (x, _) in tiles]
    ys = [y for (_, y) in tiles]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    cols = max_x - min_x + 1
    rows = max_y - min_y + 1
    img = Image.new("RGBA", (cols * TILE_SIZE, rows * TILE_SIZE), (30, 30, 30, 255))
    for (x, y), t in tiles.items():
        img.paste(t, ((x - min_x) * TILE_SIZE, (y - min_y) * TILE_SIZE), t)
    # Draw the GPS route projected to the stitched overview pixels.
    if gps_track and len(gps_track) >= 2:
        d = ImageDraw.Draw(img)
        n = 2 ** zoom
        pts = []
        for _, lat, lon in gps_track:
            if lat is None or lon is None:
                continue
            tx_f = (lon + 180.0) / 360.0 * n - min_x
            lat_rad = math.radians(lat)
            ty_f = (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n - min_y
            pts.append((tx_f * TILE_SIZE, ty_f * TILE_SIZE))
        if len(pts) >= 2:
            d.line(pts, fill=(255, 60, 30, 220), width=max(2, TILE_SIZE // 64), joint="curve")
    return img


# ── MovingMapRenderer ───────────────────────────────────────────────────

def draw_position_marker(image, center, radius, *, style="dot", heading=None):
    """Draw the position marker in output coordinates.

    Direction is clockwise degrees from screen-up; missing direction keeps the
    legacy dot behaviour.
    """
    d = ImageDraw.Draw(image)
    mx, my = center
    r = max(1, float(radius))
    if str(style).strip().lower() == "directional" and heading is not None:
        a = math.radians(float(heading))
        tip = (mx + math.sin(a) * r * 1.8, my - math.cos(a) * r * 1.8)
        left = (mx + math.sin(a + 2.45) * r, my - math.cos(a + 2.45) * r)
        right = (mx + math.sin(a - 2.45) * r, my - math.cos(a - 2.45) * r)
        d.polygon((tip, left, right), fill=(255, 255, 255, 255), outline=(0, 0, 0, 220))
    else:
        d.ellipse((mx-r, my-r, mx+r, my+r), fill=(255, 255, 255, 255), outline=(0, 0, 0, 220), width=2)
    return image


class MovingMapRenderer:
    """Renders map frames following GPS track frame-by-frame."""

    def __init__(
        self,
        gps_track: list[tuple[datetime, float, float]],
        zoom: int = DEFAULT_ZOOM,
        style: str = DEFAULT_STYLE,
        cache_dir: Path | None = None,
        track_color=(255, 60, 30, 220),
        track_width=3,
        marker_color=(255, 255, 255, 255),
        marker_radius=7,
        marker_style="dot",
        track_antialiasing=1,
        track_outline_width=0,
        track_outline_color=(0, 0, 0, 220),
    ):
        if Image is None: raise ImportError("Pillow required")
        self._gps = gps_track
        self._zoom = zoom
        self._style = style
        self._trk_color = track_color
        self._trk_width = track_width
        self._mkr_color = marker_color
        self._mkr_radius = marker_radius
        self._mkr_style = str(marker_style or "dot").strip().lower()
        # ETAP 10T: track-line antialiasing + outline (default preserves legacy).
        self._track_aa = max(1, min(8, int(track_antialiasing or 1)))
        self._track_outline_w = max(0, int(track_outline_width or 0))
        self._track_outline_color = tuple(track_outline_color or (0, 0, 0, 220))
        self._cache = TileCache(cache_dir)

        # Pre-compute tile coords & pixel positions for all GPS points
        self._px_x: list[float] = []
        self._px_y: list[float] = []
        self._tiles: list[tuple[int, int]] = []
        for _, lat, lon in gps_track:
            tx, ty, px, py = _lat_lon_to_tile(lat, lon, zoom)
            self._tiles.append((tx, ty))
            self._px_x.append(tx * TILE_SIZE + px)
            self._px_y.append(ty * TILE_SIZE + py)
        if gps_track:
            self._ts0 = gps_track[0][0].timestamp()
            self._tsN = gps_track[-1][0].timestamp()
        else:
            self._ts0, self._tsN = 0.0, 1.0
        self._dur = self._tsN - self._ts0
        self._gap_indices = _compute_track_gap_indices(gps_track)

    # ── Offline pre-cache ───────────────────────────────────────────

    def precache_tiles(self, margin=2, zooms=None) -> int:
        """Download ALL tiles needed for the entire track for given zooms. Returns count."""
        if not MapProviderRegistry.can_prefetch(self._style):
            print(f"[MAP POLICY] Bulk track prefetch disabled for provider '{self._style}' to comply with usage policy.", flush=True)
            return 0
        if zooms is None:
            zooms = [self._zoom]
            
        needed: set[tuple] = set()
        for z in zooms:
            # Recalculate projected tile cells for each zoom.  Use the same
            # center-cell traversal as render; per-point squares miss diagonal
            # combinations created by interpolated x/y positions.
            for tx, ty in iter_track_center_tiles(self._gps, z):
                for dx in range(-margin, margin + 1):
                    for dy in range(-margin, margin + 1):
                        needed.add((z, tx + dx, ty + dy))
        cnt = 0
        for z, x, y in needed:
            if self._cache.get(z, x, y, self._style): continue
            d = _download_tile_raw(z, x, y, self._style)
            if d: self._cache.put(z, x, y, self._style, d); cnt += 1
        return cnt

    def background_precache(self, margin=2, done_callback=None, zooms=None) -> threading.Thread:
        """Uruchamia w tle pobieranie kafelków dla zadanych zoomów i całej trasy.

        Args:
            margin: Liczba dodatkowych kafelków wokół każdego punktu GPS.
            done_callback: Opcjonalna funkcja wołana po zakończeniu cache'owania.
            zooms: Lista poziomów zoom do zbuforowania. Domyślnie tylko aktualny.
        Returns:
            Wątek wykonujący precache (daemon, można go ignorować).
        """
        def _run():
            self.precache_tiles(margin=margin, zooms=zooms)
            if done_callback:
                try:
                    done_callback()
                except Exception:
                    pass
        t = threading.Thread(target=_run, daemon=True)
        t.start()
        return t

    def missing_tiles(self) -> int:
        """Return # of tiles not yet cached."""
        needed: set[tuple] = set()
        for tx, ty in iter_track_center_tiles(self._gps, self._zoom):
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    needed.add((self._zoom, tx + dx, ty + dy))
        return sum(1 for z, x, y in needed
                   if not self._cache.get(z, x, y, self._style))

    # ── Render one frame ────────────────────────────────────────────

    def render(self, ts: float, w: int, h: int, *, draw_track=True,
               draw_marker=True,
               download_missing=True, heading=None) -> Image.Image:
        """Map image centred on GPS position at timestamp *ts* (seconds).

        Args:
            ts: Timestamp in seconds (relative to track start).
            w, h: Output image size in pixels.
            draw_track, draw_marker: Whether to draw track line/position marker.
            download_missing: If True, download missing tiles on demand (may block).
                If False, only cached tiles are used – uncached areas stay grey.
        """
        # Interpolowana pozycja → płynny ruch co klatkę (nie skok co ~1 s)
        profiler = get_overlay_profiler()
        frame_started = time.perf_counter()
        frame_cache_miss = False
        position_started = time.perf_counter()
        cpx, cpy = self._interp_pos(ts)
        cx, cy = int(cpx // TILE_SIZE), int(cpy // TILE_SIZE)

        # Tile range covering output size.  Keep this in sync with prefetch.
        tx1, tx2, ty1, ty2 = tile_range_for_center_tile(cx, cy, w, h)
        profiler.record(
            "map.position_lookup",
            (time.perf_counter() - position_started) * 1000.0,
        )

        background_started = time.perf_counter()
        grid_key = (tx1, tx2, ty1, ty2, self._zoom, self._style, draw_track,
                    self._trk_color, self._trk_width,
                    self._track_aa, self._track_outline_w, self._track_outline_color)
        if getattr(self, "_grid_cache_key", None) == grid_key and hasattr(self, "_grid_cache_img"):
            # The cached grid is immutable: it contains tiles and the route,
            # but never the dynamic marker.  Keep it shared and crop the small
            # working viewport below instead of copying the whole grid.
            img = self._grid_cache_img
        else:
            tw = (tx2 - tx1) * TILE_SIZE
            th = (ty2 - ty1) * TILE_SIZE
            img = Image.new("RGBA", (tw, th), (30, 30, 30, 255))

            # Fetch & paste tiles
            assemble_started = None
            prefetcher = get_active_route_prefetcher()
            for ty in range(ty1, ty2):
                for tx in range(tx1, tx2):
                    tile = self._cache.get(self._zoom, tx, ty, self._style)
                    if tile is None:
                        frame_cache_miss = True
                        if download_missing:
                            if prefetcher is not None:
                                tile = prefetcher.wait_for_tile(self._zoom, tx, ty, timeout=8.0)
                            else:
                                d = _download_tile_raw(self._zoom, tx, ty, self._style)
                                if d:
                                    self._cache.put(self._zoom, tx, ty, self._style, d)
                                    tile = self._cache.get(self._zoom, tx, ty, self._style)
                        else:
                            # Export phase: an unprepared tile is a contract
                            # violation (no-op outside an export).
                            from src.project_preparation import contract
                            contract.note_map_miss(self._style, (self._zoom, tx, ty))
                    if tile:
                        dx, dy = (tx - tx1) * TILE_SIZE, (ty - ty1) * TILE_SIZE
                        img.paste(tile, (dx, dy))

            assemble_started = time.perf_counter()
            if draw_track and len(self._gps) >= 2:
                route_started = time.perf_counter()
                ox, oy = tx1 * TILE_SIZE, ty1 * TILE_SIZE
                # Split route into contiguous segments at GPS-loss gaps (never bridge across gaps).
                gap_cuts = sorted(i for i in self._gap_indices if 0 < i < len(self._gps))
                seg_bounds = [0, *gap_cuts, len(self._gps)]
                segments = [
                    [(self._px_x[i] - ox, self._px_y[i] - oy) for i in range(a, b)]
                    for a, b in zip(seg_bounds, seg_bounds[1:])
                    if b - a >= 2
                ]
                aa = self._track_aa
                if aa > 1:
                    # ETAP 10T: supersampled transparent route overlay -> LANCZOS
                    # downsample -> alpha composite.  Preserves the visual line
                    # width (width scaled by aa, then downsampled back) and keeps
                    # the centre coordinates identical (only edges get AA).
                    overlay = Image.new("RGBA", (tw * aa, th * aa), (0, 0, 0, 0))
                    d_ov = ImageDraw.Draw(overlay)
                    for seg_pts in segments:
                        aa_pts = [(x * aa, y * aa) for x, y in seg_pts]
                        if self._track_outline_w > 0:
                            outline_w = max(1, int(round(
                                (self._trk_width + 2 * self._track_outline_w) * aa
                            )))
                            d_ov.line(aa_pts, fill=self._track_outline_color,
                                      width=outline_w, joint="round")
                        d_ov.line(aa_pts, fill=self._trk_color,
                                  width=max(1, int(round(self._trk_width * aa))),
                                  joint="round")
                    resampling = getattr(Image, "Resampling", Image)
                    overlay = overlay.resize((tw, th), resampling.LANCZOS)
                    img = Image.alpha_composite(img, overlay)
                else:
                    d_grid = ImageDraw.Draw(img)
                    for seg_pts in segments:
                        if self._track_outline_w > 0:
                            d_grid.line(seg_pts, fill=self._track_outline_color,
                                        width=max(1, self._trk_width + 2 * self._track_outline_w),
                                        joint="round")
                        d_grid.line(seg_pts, fill=self._trk_color,
                                    width=max(1, self._trk_width), joint="round")
                profiler.record(
                    "map.route_polyline",
                    (time.perf_counter() - route_started) * 1000.0,
                )

            MapTileStats.record_timing(
                "map_assemble_ms",
                (time.perf_counter() - assemble_started) * 1000.0
                if assemble_started is not None else 0.0,
            )
            self._grid_cache_key = grid_key
            self._grid_cache_img = img
        profiler.record(
            "map.background_tiles",
            (time.perf_counter() - background_started) * 1000.0,
        )

        tw = (tx2 - tx1) * TILE_SIZE
        th = (ty2 - ty1) * TILE_SIZE

        # Crop to output size centred on current (interpolated) position
        crop_started = time.perf_counter()
        scx, scy = cpx - tx1 * TILE_SIZE, cpy - ty1 * TILE_SIZE
        x1 = max(0, int(scx - w / 2))
        y1 = max(0, int(scy - h / 2))
        x2, y2 = x1 + w, y1 + h
        if x2 > tw: x2 = tw; x1 = max(0, x2 - w)
        if y2 > th: y2 = th; y1 = max(0, y2 - h)
        cropped = img.crop((x1, y1, x2, y2))
        self._last_crop_key = (grid_key, x1, y1, draw_track, draw_marker, (round(scx, 4), round(scy, 4), heading) if draw_marker else None)

        # Draw the dynamic marker only on the cropped working image.  The
        # integer crop translation preserves the exact raster coordinates of
        # the previous full-grid draw-then-crop path.
        if draw_marker:
            marker_started = time.perf_counter()
            mx, my = scx - x1, scy - y1
            r = self._mkr_radius
            d = ImageDraw.Draw(cropped)
            if self._mkr_style == "directional":
                # North-up: canonical heading points clockwise from screen-up.
                # If heading is not provided, default to screen-up (0 deg).
                angle = float(heading) if heading is not None else 0.0
                a = math.radians(angle)
                tip = (mx + math.sin(a) * r * 1.8, my - math.cos(a) * r * 1.8)
                left = (mx + math.sin(a + 2.45) * r, my - math.cos(a + 2.45) * r)
                right = (mx + math.sin(a - 2.45) * r, my - math.cos(a - 2.45) * r)
                d.polygon((tip, left, right), fill=self._mkr_color, outline=(0, 0, 0, 220))
            else:
                d.ellipse((mx - r, my - r, mx + r, my + r),
                          fill=self._mkr_color, outline=(0, 0, 0, 220), width=2)
            profiler.record(
                "map.current_marker",
                (time.perf_counter() - marker_started) * 1000.0,
            )

        if cropped.size != (w, h):
            pad = Image.new("RGBA", (w, h), (30, 30, 30, 255))
            pad.paste(cropped, ((w - cropped.width) // 2,
                                (h - cropped.height) // 2))
            profiler.record(
                "map.crop_resize",
                (time.perf_counter() - crop_started) * 1000.0,
            )
            MapTileStats.record_render_frame(
                (time.perf_counter() - frame_started) * 1000.0,
                frame_cache_miss,
            )
            return pad
        profiler.record(
            "map.crop_resize",
            (time.perf_counter() - crop_started) * 1000.0,
        )
        MapTileStats.record_render_frame(
            (time.perf_counter() - frame_started) * 1000.0,
            frame_cache_miss,
        )
        return cropped

    def render_track_up(
        self,
        ts: float,
        output_size: int,
        *,
        heading: float | None,
        draw_track: bool = True,
        draw_marker: bool = True,
        download_missing: bool = True,
    ) -> Image.Image:
        """Render one final-size map with the canonical heading at the top.

        The existing north-up renderer creates the complete tiles+route+marker
        raster first.  Track-Up only adds an internal overscan, rotates that
        finished raster around its center and crops back to the requested
        destination size.  Heading never enters tile selection or cache keys.
        """
        output = max(1, int(output_size))
        angle = track_up_rotation_degrees(heading)

        # Preserve the exact north-up fast path for missing/zero heading.
        if angle == 0.0:
            return self.render(
                ts, output, output,
                draw_track=draw_track,
                draw_marker=draw_marker,
                download_missing=download_missing,
                heading=(0.0 if heading is not None else None),
            )

        working = track_up_working_size(output)
        north_up = self.render(
            ts, working, working,
            draw_track=draw_track,
            # A directional marker is painted once in final Track-Up space;
            # suppress the north-up dot to avoid two position markers.
            draw_marker=(draw_marker and not (
                self._mkr_style == "directional" and heading is not None
            )),
            download_missing=download_missing,
            heading=None,
        )
        offset = (working - output) // 2
        crop_box = (offset, offset, offset + output, offset + output)
        if sc_h_env("MAP_BYPASS_ROTATE") == "1":
            rotated = north_up.copy()
            rotated = rotated.crop(crop_box)
        else:
            rotated = _rotate_track_up_viewport(north_up, angle, output)
        # Repaint the marker in output space so it remains directional-up.
        if draw_marker and self._mkr_style == "directional":
            d = ImageDraw.Draw(rotated)
            c = working / 2.0 - offset
            r = self._mkr_radius
            tip = (c, c - r * 1.8)
            left = (c - r * 0.65, c + r * 0.75)
            right = (c + r * 0.65, c + r * 0.75)
            d.polygon((tip, left, right), fill=self._mkr_color, outline=(0, 0, 0, 220))
        return rotated

    def _interp_pos(self, ts: float) -> tuple[float, float]:
        """Return interpolated (px_x, px_y) at timestamp *ts* (seconds from track start).

        Linear interpolation between the two GPS points bracketing the target
        time → smooth per-frame movement instead of jumping between the 1 Hz
        samples.
        """
        n = len(self._gps)
        if n == 0:
            return 0.0, 0.0
        target = self._ts0 + min(max(ts, 0), self._dur)
        idx = self._idx(ts)
        if idx <= 0:
            return self._px_x[0], self._px_y[0]
        if idx >= n:
            return self._px_x[-1], self._px_y[-1]
        t0 = self._gps[idx - 1][0].timestamp()
        t1 = self._gps[idx][0].timestamp()
        span = t1 - t0
        if span <= 0:
            return self._px_x[idx], self._px_y[idx]
        # Never interpolate a fictitious path across a GPS-loss gap.
        if idx in self._gap_indices and target < t1:
            return self._px_x[idx - 1], self._px_y[idx - 1]
        frac = max(0.0, min(1.0, (target - t0) / span))
        x = self._px_x[idx - 1] + (self._px_x[idx] - self._px_x[idx - 1]) * frac
        y = self._px_y[idx - 1] + (self._px_y[idx] - self._px_y[idx - 1]) * frac
        return x, y

    def _idx(self, ts: float) -> int:
        """Find GPS index closest to timestamp."""
        target = self._ts0 + min(max(ts, 0), self._dur)
        for i, (dt, _, _) in enumerate(self._gps):
            if dt.timestamp() >= target: return i
        return len(self._gps) - 1

    # ── Viewport detail support (async GUI path) ───────────────────────

    def _viewport_range(self, ts: float, w: int, h: int):
        cpx, cpy = self._interp_pos(ts)
        cx = int(cpx // TILE_SIZE)
        cy = int(cpy // TILE_SIZE)
        tx1, tx2, ty1, ty2 = tile_range_for_center_tile(cx, cy, w, h)
        return tx1, tx2, ty1, ty2

    def viewport_tile_coverage(self, ts: float, w: int, h: int) -> float:
        """Fraction of the current-viewport tiles present in the cache (0..1)."""
        tx1, tx2, ty1, ty2 = self._viewport_range(ts, w, h)
        total = 0
        cached = 0
        for ty in range(ty1, ty2):
            for tx in range(tx1, tx2):
                total += 1
                if self._cache.get(self._zoom, tx, ty, self._style) is not None:
                    cached += 1
        return (cached / total) if total else 0.0

    def viewport_precache(
        self,
        ts: float,
        w: int,
        h: int,
        max_tiles: int = 25,
        opener=None,
    ) -> int:
        """Download the current-viewport detail tiles (worker thread, bounded)."""
        from src.gui.map_viewport_prefetch import SC_H_PREVIEW_TILES_THREAD
        if opener is None and threading.current_thread().name == SC_H_PREVIEW_TILES_THREAD:
            from src.gui.map_viewport_prefetch import preview_viewport_prefetch
            opener = preview_viewport_prefetch.opener
        tx1, tx2, ty1, ty2 = self._viewport_range(ts, w, h)
        needed = [
            (self._zoom, tx, ty)
            for ty in range(ty1, ty2)
            for tx in range(tx1, tx2)
        ]
        if len(needed) > max_tiles:
            needed = needed[:max_tiles]
        downloaded = 0
        from src.gui.map_viewport_prefetch import preview_viewport_prefetch
        for z, x, y in needed:
            if preview_viewport_prefetch.is_stopping or not is_map_network_allowed():
                break
            if not self._cache.get(z, x, y, self._style):
                d = _download_tile_raw(z, x, y, self._style, opener=opener)
                if d:
                    self._cache.put(z, x, y, self._style, d)
                    downloaded += 1
        return downloaded
