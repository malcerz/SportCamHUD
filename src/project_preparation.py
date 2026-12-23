"""Prepare-on-load contract shared by the Preview and every export backend.

Everything an export needs is prepared while the project is loaded and
edited; an export only consumes the prepared state.  This module owns the
backend-neutral pieces of that contract:

* ``contract`` - process-local export-phase monitor.  While an export runs,
  network access is refused and preparation entry points that run anyway are
  recorded as violations (``[PREPARE CONTRACT VIOLATION]``).
* ``map_consumers`` / ``map_requirements`` - the exact moving-map tiles the
  Preview and the selected export backend (Intel / AMD / NVIDIA / CPU) draw
  for the video's time window, computed with the renderers' own geometry.
* ``ProjectMapPreparation`` - asynchronous, generation-tagged preparation of
  exactly those tiles with real progress (session memory for Esri, the
  provider-policy TileCache otherwise).
* ``map_export_gate`` - network-free completeness check before an export,
  and ``export_map_seed`` / ``install_export_map_seed`` to hand the prepared
  Esri imagery to export processes (memory only, never written to disk).
"""

from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import timezone
from typing import Any, Callable, Iterable, Optional


# ── Export-phase contract monitor ─────────────────────────────────────────

class ExportNetworkForbidden(RuntimeError):
    """Raised when code tries to reach the network during an export."""


class PrepareContract:
    """Process-local record of the export phase (instrumentation, test E)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._depth = 0
        self.label = ""
        self.violations: list[tuple[str, str]] = []
        self.network_attempts = 0
        self.exports_started = 0

    @property
    def export_active(self) -> bool:
        return self._depth > 0

    def begin_export(self, label: str) -> None:
        with self._lock:
            if self._depth == 0:
                self.violations = []
                self.network_attempts = 0
            self._depth += 1
            self.exports_started += 1
            self.label = str(label)
        print(f"[PREPARE CONTRACT] export phase begin label={label} pid={os.getpid()}", flush=True)

    def end_export(self) -> dict:
        with self._lock:
            self._depth = max(0, self._depth - 1)
        summary = self.summary()
        print(f"[PREPARE CONTRACT] export phase end {summary}", flush=True)
        return summary

    def note_preparation(self, name: str) -> None:
        """A preparation entry point ran; a violation when an export is active."""
        if not self._depth:
            return
        with self._lock:
            first = ("prepare", str(name)) not in self.violations
            self.violations.append(("prepare", str(name)))
        if first:  # later repeats are counted in summary()
            print(f"[PREPARE CONTRACT VIOLATION] preparation '{name}' during export "
                  f"label={self.label} pid={os.getpid()}", flush=True)

    def note_map_miss(self, style: str, tile: tuple) -> None:
        """A renderer asked for a tile that is not prepared (would draw grey)."""
        if not self._depth:
            return
        if is_accepted_missing(style, tile):
            # The project preparation tried this tile and the provider did
            # not deliver it: the frame keeps the route on the map background
            # (reported to the user), it is not a contract violation.
            with self._lock:
                first = ("map_absent", str(style)) not in self.violations
                self.violations.append(("map_absent", str(style)))
            if first:
                print(f"[MAP TILE UNAVAILABLE] style={style} tile={tuple(tile)} drawn without imagery "
                      f"label={self.label} pid={os.getpid()}", flush=True)
            return
        with self._lock:
            self.violations.append(("map_miss", str(style)))
        print(f"[PREPARE CONTRACT VIOLATION] map tile not prepared style={style} tile={tuple(tile)} "
              f"label={self.label} pid={os.getpid()}", flush=True)

    def map_misses(self) -> int:
        with self._lock:
            return sum(1 for kind, _ in self.violations if kind == "map_miss")

    def guard_network(self, source: str) -> None:
        if not self._depth:
            return
        with self._lock:
            self.network_attempts += 1
            self.violations.append(("network", str(source)))
        print(f"[PREPARE CONTRACT VIOLATION] network '{source}' during export "
              f"label={self.label} pid={os.getpid()}", flush=True)
        raise ExportNetworkForbidden("Eksport: dostęp do sieci zablokowany (projekt musi być przygotowany)")

    def summary(self) -> dict:
        with self._lock:
            counts: dict[str, int] = {}
            for kind, name in self.violations:
                counts[f"{kind}:{name}"] = counts.get(f"{kind}:{name}", 0) + 1
            return {"label": self.label, "active": self._depth > 0,
                    "violations": len(self.violations),
                    "network_attempts": self.network_attempts,
                    "kinds": dict(sorted(counts.items()))}


contract = PrepareContract()


# ── Tiles the provider could not deliver (P10.53B) ────────────────────────
# Process-local; handed to export processes inside the map seed.  A tile is
# only accepted as missing after the project preparation attempted it.

_accepted_missing_lock = threading.Lock()
_accepted_missing: set = set()


def _missing_key(style: str, tile) -> tuple:
    z, x, y = tile
    return (str(style), int(z), int(x), int(y))


def set_accepted_missing_tiles(entries: Iterable[tuple]) -> None:
    """Replace the accepted-missing set with ``(style, z, x, y)`` entries."""
    with _accepted_missing_lock:
        _accepted_missing.clear()
        _accepted_missing.update(_missing_key(e[0], e[1:]) for e in entries)


def add_accepted_missing_tiles(entries: Iterable[tuple]) -> None:
    with _accepted_missing_lock:
        _accepted_missing.update(_missing_key(e[0], e[1:]) for e in entries)


def is_accepted_missing(style: str, tile) -> bool:
    try:
        key = _missing_key(style, tile)
    except Exception:
        return False
    with _accepted_missing_lock:
        return key in _accepted_missing


class export_phase:
    """``with export_phase("intel"):`` - temporary map network lock + contract active."""

    def __init__(self, label: str) -> None:
        self.label = label

    def __enter__(self) -> "export_phase":
        from src.moving_map import begin_export_map_network_lock
        begin_export_map_network_lock()
        contract.begin_export(self.label)
        return self

    def __exit__(self, *exc: Any) -> None:
        from src.moving_map import end_export_map_network_lock
        contract.end_export()
        end_export_map_network_lock()


def enter_worker_export_phase(label: str) -> None:
    """Export worker/child process: network off for the process lifetime."""
    from src.moving_map import lock_worker_map_network
    from src.sc_h_env import sc_h_env
    lock_worker_map_network()
    contract.begin_export(label)
    if sc_h_env("HARNESS_OFFLINE") == "1":
        install_offline_guard(label)


_OFFLINE = {"installed": False, "blocked": 0}


def install_offline_guard(label: str) -> None:
    """Harness only (acceptance test C): refuse every non-loopback socket.

    Simulates "Internet disconnected after READY" inside this process without
    touching system network settings.  Each refusal is printed and counted.
    """
    import socket
    if _OFFLINE["installed"]:
        return
    _OFFLINE["installed"] = True
    local = {"127.0.0.1", "::1", "localhost", "0.0.0.0"}
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def _refuse(host):
        _OFFLINE["blocked"] += 1
        print(f"[HARNESS OFFLINE] refused outbound connection host={host} label={label} "
              f"pid={os.getpid()} total={_OFFLINE['blocked']}", flush=True)
        raise OSError("harness offline: outbound network disabled after READY")

    def connect(sock, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if sock.family in (socket.AF_INET, socket.AF_INET6) and host not in local:
            _refuse(host)
        return real_connect(sock, address)

    def connect_ex(sock, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if sock.family in (socket.AF_INET, socket.AF_INET6) and host not in local:
            _refuse(host)
        return real_connect_ex(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        if host not in local and host is not None:
            _refuse(host)
        return real_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.getaddrinfo = getaddrinfo
    print(f"[HARNESS OFFLINE] guard installed label={label} pid={os.getpid()}", flush=True)


def offline_refusals() -> int:
    return _OFFLINE["blocked"]


# ── Map consumers and exact tile requirements ─────────────────────────────

# The Preview canvas width follows the window; its tile zoom changes only at
# 960 * 2**k.  Preparing for the upper edge of the current bucket covers every
# window size of that bucket without re-preparing on each resize.
_ZOOM_REFERENCE_W = 960

# Intel native HUD is rasterised on a fixed overlay (intel_native_exporter).
INTEL_OVERLAY_W = 2560
NVIDIA_OVERLAY_W = 1920
NVIDIA_MAP_CANVAS_W = 3840


@dataclass(frozen=True)
class MapConsumer:
    label: str
    canvas_w: int
    mode: str = "cpu"        # "cpu" renderer plan or "nvidia" native plan
    align16: bool = False    # AMD aligned working raster


def preview_canvas_bucket(preview_w: int) -> int:
    # Same zoom offset as _map_render_plan: floor(log2(max(1/960, w/960))).
    w = max(1, int(preview_w or _ZOOM_REFERENCE_W))
    k = int(math.floor(math.log2(max(1.0 / _ZOOM_REFERENCE_W, w / _ZOOM_REFERENCE_W))))
    return max(1, int(math.ceil(_ZOOM_REFERENCE_W * (2.0 ** (k + 1)))) - 1)


def normalize_backend(encoder: str) -> str:
    e = str(encoder or "").strip().lower()
    if e.startswith("intel") or e in ("qsv",):
        return "intel"
    if e.startswith("amd"):
        return "amd"
    if e in ("nvidia_native", "nv_native", "native_d3d11"):
        return "nvidia_native"
    if e in ("nv", "nvidia", "nvenc") or e.startswith("nvidia") or e.startswith("nv "):
        return "nvidia"
    if e in ("cpu", "x265", "libx265", "software", "generic"):
        return "cpu"
    return e or "auto"


def export_consumer(backend: str, out_w: int, hud_w: Optional[int] = None) -> Optional[MapConsumer]:
    backend = normalize_backend(backend)
    out_w = int(out_w or 3840)
    if backend == "intel":
        return MapConsumer("export:intel", int(hud_w or INTEL_OVERLAY_W))
    if backend == "amd":
        return MapConsumer("export:amd", int(hud_w or out_w), align16=True)
    if backend == "nvidia_native":
        return MapConsumer("export:nvidia_native", NVIDIA_MAP_CANVAS_W, mode="nvidia")
    if backend == "nvidia":
        target_w = int(hud_w) if hud_w else (min(NVIDIA_OVERLAY_W, out_w) if out_w >= 1920 else out_w)
        return MapConsumer("export:nvidia", target_w)
    if backend == "cpu":
        return MapConsumer("export:cpu", int(hud_w or out_w))
    return None


def map_consumers(preview_w: Optional[int], backend: str, out_w: int, hud_w: Optional[int] = None) -> list[MapConsumer]:
    consumers = []
    if preview_w:
        consumers.append(MapConsumer("preview", preview_canvas_bucket(preview_w)))
    exp = export_consumer(backend, out_w, hud_w=hud_w)
    if exp is not None:
        consumers.append(exp)
    return consumers


def _consumer_geometry(consumer: MapConsumer, cfg: dict) -> tuple[int, int]:
    """(zoom, square tile-footprint size in px) the consumer's renderer uses."""
    from src.indicators.helpers import s
    from src.moving_map import track_up_working_size
    track_up = str(cfg.get("map_orientation", "north_up")).strip().lower() == "track_up"
    from src.indicators.moving_map import _map_render_plan, _quantize_map_val
    map_w = int(s(cfg.get("size", 0.1), consumer.canvas_w))
    if consumer.align16:
        map_w = max(map_w, _quantize_map_val(map_w, "16"), _quantize_map_val(map_w, "16_CEIL"))
    plan = _map_render_plan(consumer.canvas_w, map_w, int(cfg.get("zoom", 16)))
    zoom, size = int(plan["effective_zoom"]), int(plan["working_size"])
    # Track-Up draws the rotated working raster; it covers the unrotated one.
    return zoom, (track_up_working_size(size) if track_up else size)


def _epoch(dt) -> float:
    return dt.timestamp() if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc).timestamp()


def media_window(video_timeline: Any, start_dt_utc: Any, duration_s: Optional[float],
                 margin_s: float = 2.0) -> Optional[tuple]:
    """Absolute time window the video's frames look up (``None`` = whole route)."""
    from datetime import timedelta
    start = end = None
    if video_timeline is not None and getattr(video_timeline, "clip_count", 0):
        try:
            from src.multifile import timeline_absolute_ranges
            ranges = timeline_absolute_ranges(video_timeline)
            if ranges:
                start, end = min(r[0] for r in ranges), max(r[1] for r in ranges)
        except Exception:
            start = end = None
    if start is None and start_dt_utc is not None and duration_s:
        start, end = start_dt_utc, start_dt_utc + timedelta(seconds=float(duration_s))
    if start is None or end is None:
        return None
    return start - timedelta(seconds=margin_s), end + timedelta(seconds=margin_s)


def map_signature(layout: dict, gps_track: list, consumers: Iterable[MapConsumer],
                  window: Optional[tuple]) -> tuple:
    """Only what changes the required tiles; other HUD edits keep the map READY."""
    import json
    from src.map_providers import MapProviderRegistry
    from src.map_gps import map_track
    gps_track = map_track(gps_track)
    maps = []
    for key, cfg in sorted((layout or {}).get("indicators", {}).items()):
        if isinstance(cfg, dict) and cfg.get("form") == "map":
            style = cfg.get("map_style", "light_all")
            maps.append((key, bool(cfg.get("enabled", True)), style, cfg.get("zoom"), cfg.get("size"),
                         str(cfg.get("map_orientation", "north_up")),
                         MapProviderRegistry.cache_generation(style)))
    avail = (layout or {}).get("_indicator_availability") or {}
    # Only an explicitly unavailable map changes the tiles; "unknown" == available.
    return (json.dumps(maps, default=str), tuple(sorted(k for k, v in avail.items() if "map" in k and not v)),
            id(gps_track), len(gps_track or ()), tuple(consumers),
            tuple(str(w) for w in window) if window else None)


def window_track(gps_track: list, window: Optional[tuple]) -> list:
    """GPS samples the renderer interpolates inside ``window`` (absolute datetimes).

    Keeps the bracketing samples, so the linear segments that frames inside
    the window interpolate on are complete.  Frames outside the track clamp
    to its first/last sample, which stay included.
    """
    if not gps_track or window is None or not hasattr(gps_track[0][0], "timestamp"):
        return list(gps_track or [])
    start, end = window
    if start is None or end is None:
        return list(gps_track)
    t0, t1 = _epoch(start), _epoch(end)
    times = [_epoch(p[0]) for p in gps_track]
    import bisect
    i0 = max(0, bisect.bisect_right(times, t0) - 1)
    i1 = min(len(gps_track), bisect.bisect_left(times, t1) + 1)
    sub = list(gps_track[i0:max(i0 + 1, i1)])
    return sub if len(sub) >= 2 else list(gps_track[max(0, i0 - 1):i0 + 2])


def route_tiles(track: list, zoom: int, size: int) -> list[tuple[int, int, int]]:
    """Ordered tiles of every renderer grid centred on the interpolated route."""
    from src.moving_map import iter_track_center_tiles, tile_range_for_center_tile
    ordered: dict[tuple[int, int, int], None] = {}
    segments = [track[i:i + 2] for i in range(max(1, len(track) - 1))]
    for segment in segments:
        cells = sorted(iter_track_center_tiles(segment, zoom))
        for cx, cy in cells:
            tx1, tx2, ty1, ty2 = tile_range_for_center_tile(cx, cy, size, size)
            for ty in range(ty1, ty2):
                for tx in range(tx1, tx2):
                    ordered.setdefault((zoom, tx, ty), None)
    return list(ordered)


@dataclass
class MapRequirement:
    key: str
    style: str
    provider: str
    tiles: list = field(default_factory=list)
    per_consumer: dict = field(default_factory=dict)


def map_requirements(layout: dict, gps_track: list, consumers: Iterable[MapConsumer],
                     window: Optional[tuple] = None) -> list[MapRequirement]:
    """Exact tiles of every enabled moving map for the given consumers."""
    from src.map_providers import MapProviderRegistry
    from src.map_gps import map_track
    gps_track = map_track(gps_track)
    consumers = tuple(consumers)
    result = []
    if not layout or not gps_track or len(gps_track) < 2:
        return result
    avail = layout.get("_indicator_availability") or {}
    track = window_track(gps_track, window)
    for key, cfg in (layout.get("indicators") or {}).items():
        if not isinstance(cfg, dict) or cfg.get("form") != "map" or not cfg.get("enabled", True):
            continue
        if avail and not avail.get(key, True):
            continue
        style = cfg.get("map_style", "light_all")
        req = MapRequirement(key, style, MapProviderRegistry.resolve_provider_id(style))
        tiles: dict = {}
        for consumer in consumers:
            zoom, size = _consumer_geometry(consumer, cfg)
            keys = route_tiles(track, zoom, size)
            req.per_consumer[consumer.label] = {"zoom": zoom, "footprint_px": size, "tiles": len(keys)}
            for k in keys:
                tiles.setdefault(k, None)
        req.tiles = list(tiles)
        diag = (key, id(gps_track), tuple(consumers), len(req.tiles))
        if diag not in _map_gps_plan_diagnostics:
            _map_gps_plan_diagnostics.add(diag)
            if len(_map_gps_plan_diagnostics) > 64:
                _map_gps_plan_diagnostics.clear()
            print(f'[MAP GPS TILES] source={gps_track.source} points={len(gps_track)} '
                  f'unique_tiles={len(req.tiles)} consumers={req.per_consumer}', flush=True)
        result.append(req)
    return result


_map_gps_plan_diagnostics = set()


# ── Tile presence (network-free) ──────────────────────────────────────────

def present_tiles(req: MapRequirement) -> set:
    if req.provider == "satellite":
        from src.integrations.esri import esri_client
        return esri_client.has_tiles(req.tiles)
    from src.moving_map import get_shared_tile_cache
    return set(get_shared_tile_cache().has_many(req.tiles, req.style))


def missing_tiles(reqs: Iterable[MapRequirement]) -> dict[str, list]:
    out = {}
    for req in reqs:
        have = present_tiles(req)
        out[req.key] = [t for t in req.tiles if t not in have]
    return out


# ── Asynchronous project map preparation ──────────────────────────────────

# Esri imagery is session memory only; bound what one project may pin.
from src.sc_h_env import sc_h_env as _sc_h_env
ESRI_SESSION_BUDGET_BYTES = int(_sc_h_env("ESRI_SESSION_BUDGET_MB", "768") or "768") * 1024 * 1024
_BATCH = 24
_MAX_ROUNDS = 4


class ProjectMapPreparation:
    """Prepares the exact project tiles once per signature, off the GUI thread."""

    _instance: Optional["ProjectMapPreparation"] = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.generation = 0
        self.signature: Any = None
        self.state = "idle"          # idle | preparing | ready | error
        self.error = ""
        # READY with missing tiles (provider unavailable / timeout / no key):
        # the user-facing reason and the count of tiles drawn without imagery.
        self.warning = ""
        self.missing = 0
        self.required = 0
        self.prepared = 0
        self.downloaded = 0
        self.requirements: list[MapRequirement] = []
        self._cancel: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self.started_at = 0.0
        self.finished_at = 0.0
        self.history: list[dict] = []

    @classmethod
    def instance(cls) -> "ProjectMapPreparation":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def snapshot(self) -> dict:
        with self._lock:
            return {"generation": self.generation, "state": self.state, "error": self.error,
                    "warning": self.warning, "missing": self.missing,
                    "required": self.required, "prepared": self.prepared,
                    "downloaded": self.downloaded,
                    "elapsed_s": round((self.finished_at or time.perf_counter()) - self.started_at, 3)
                    if self.started_at else 0.0,
                    "per_consumer": {r.key: r.per_consumer for r in self.requirements}}

    def is_busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def cancel(self) -> None:
        with self._lock:
            if self._cancel is not None:
                self._cancel.set()
            self.signature = None
            self.state = "idle"

    def schedule(self, signature: Any, requirements: list[MapRequirement],
                 on_progress: Optional[Callable[[int, int], None]] = None,
                 on_done: Optional[Callable[[bool, str], None]] = None) -> bool:
        """Start preparing ``requirements``; ``False`` when already prepared/running."""
        if contract.export_active:
            return False
        with self._lock:
            if signature == self.signature and self.state in ("preparing", "ready"):
                if self.state == "ready" and on_done is not None:
                    on_done(True, "")
                return False
            if self._cancel is not None:
                self._cancel.set()
            self.generation += 1
            generation = self.generation
            cancel = threading.Event()
            self._cancel = cancel
            self.signature = signature
            self.requirements = list(requirements)
            self.required = sum(len(r.tiles) for r in requirements)
            self.prepared = 0
            self.downloaded = 0
            self.error = ""
            self.warning = ""
            self.missing = 0
            self.state = "preparing"
            self.started_at = time.perf_counter()
            self.finished_at = 0.0

        def current() -> bool:
            return not cancel.is_set() and generation == self.generation

        def progress(done: int) -> None:
            with self._lock:
                if generation != self.generation:
                    return
                self.prepared = done
            if on_progress is not None and current():
                try:
                    on_progress(done, self.required)
                except Exception:
                    pass

        def finish(ok: bool, message: str) -> None:
            with self._lock:
                if generation != self.generation:
                    return
                self.state = "ready" if ok else "error"
                self.error = "" if ok else message
                self.warning = message if ok else ""
                self.finished_at = time.perf_counter()
                entry = {"generation": generation, "ok": ok, "error": "" if ok else message,
                         "warning": self.warning, "missing": self.missing,
                         "required": self.required, "downloaded": self.downloaded,
                         "elapsed_s": round(self.finished_at - self.started_at, 3)}
                self.history.append(entry)
            tag = ("READY_PARTIAL" if self.warning else "READY") if ok else "ERROR"
            print(f"[PROJECT MAP PREPARE] {tag} {entry}", flush=True)
            if on_done is not None:
                try:
                    on_done(ok, message)
                except Exception:
                    pass

        def run() -> None:
            try:
                ok, message = self._prepare(requirements, current, progress)
            except Exception as exc:  # never leave the stage hanging
                ok, message = False, f"Przygotowanie mapy nie powiodło się: {exc}"
            if current():
                finish(ok, message)

        print(f"[PROJECT MAP PREPARE] schedule generation={generation} required={self.required} "
              f"maps={[(r.key, r.provider, len(r.tiles), r.per_consumer) for r in requirements]}", flush=True)
        thread = threading.Thread(target=run, name=f"ProjectMapPrepare-{generation}", daemon=True)
        self._thread = thread
        thread.start()
        return True

    def wait(self, timeout: Optional[float] = None) -> bool:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return self.state == "ready"

    # -- worker thread --------------------------------------------------
    def _prepare(self, requirements, current, progress) -> tuple[bool, str]:
        contract.note_preparation("map_prepare")
        from src import hud_profile
        _hp_map = hud_profile.start("map.prepare", tiles=sum(len(r.tiles) for r in requirements))
        try:
            return self._prepare_profiled(requirements, current, progress)
        finally:
            hud_profile.stop(_hp_map, downloaded=self.downloaded)

    def _prepare_profiled(self, requirements, current, progress) -> tuple[bool, str]:
        from src.map_providers import MapProviderRegistry
        total_done = 0
        pinned = []
        for req in requirements:
            if req.provider == "satellite":
                pinned.extend(req.tiles)
        if pinned:
            from src.integrations.esri import esri_client
            esri_client.pin(pinned)
        warnings = []
        t_prep_start = time.perf_counter()
        from src.moving_map import is_map_network_allowed
        from src.project_load_log import is_load_logging_active, record_cache_event, record_map_stats
        missing_per_req: dict[str, list] = {}
        for req in requirements:
            if not current():
                return False, "anulowano"
            caps = MapProviderRegistry.get_capabilities(req.style)
            if not caps.supports_live_tiles:
                warnings.append(f"Dostawca mapy '{req.style}' nie udostępnia kafelków")
                continue
            t_req_start = time.perf_counter()
            try:
                if req.provider == "satellite":
                    ok, message, fetched = self._prepare_esri(req, current, progress, total_done)
                else:
                    ok, message, fetched = self._prepare_tilecache(req, current, progress, total_done)
            except Exception as exc:  # a provider failure never fails the project
                ok, message, fetched = False, f"Mapa '{req.style}': {type(exc).__name__}: {exc}", 0
            if not current():
                return False, "anulowano"
            with self._lock:
                self.downloaded += fetched
            req_missing = missing_tiles([req]).get(req.key, [])
            if req_missing:
                missing_per_req[req.key] = req_missing
            if is_load_logging_active():
                req_n = len(req.tiles)
                miss_n = len(req_missing)
                cached_n = max(0, req_n - fetched - miss_n)
                record_map_stats(
                    required=req_n,
                    cached=cached_n,
                    downloaded=fetched,
                    missing=miss_n,
                    provider=f"{req.provider}/{req.style}",
                    network_allowed=is_map_network_allowed(),
                    wall_ms=(time.perf_counter() - t_req_start) * 1000.0,
                    detail=message if not ok else "",
                )
                if cached_n > 0:
                    record_cache_event("map_tiles", "HIT", detail=f"style={req.style} count={cached_n}")
                if fetched > 0:
                    record_cache_event("map_tiles", "MISS", detail=f"style={req.style} downloaded={fetched}")
                    record_cache_event("map_tiles", "WRITE", detail=f"style={req.style} count={fetched}")
            if not ok:
                if message == "anulowano":
                    return False, message
                # Unavailable tiles, timeouts or a missing key: keep the route
                # and every prepared tile; the rest is drawn without imagery.
                warnings.append(message)
            total_done += len(req.tiles)
            progress(total_done)
        missing = missing_per_req
        absent = sum(len(v) for v in missing.values())
        style_of = {req.key: req.style for req in requirements}
        set_accepted_missing_tiles((style_of[key], *tile) for key, tiles in missing.items() for tile in tiles)
        self.missing = absent
        if absent:
            total = sum(len(r.tiles) for r in requirements)
            reason = "; ".join(dict.fromkeys(w for w in warnings if w)) or "dostawca nie dostarczył kafelków"
            return True, (f"brak {absent}/{total} kafelków mapy — trasa i dostępne kafelki zostaną użyte "
                          f"({reason})")
        return True, ""

    def _prepare_esri(self, req, current, progress, base) -> tuple[bool, str, int]:
        from src.integrations.credential_store import get_map_api_key
        from src.integrations.esri import esri_client, _is_credential_error
        from src.moving_map import is_map_network_allowed
        key = get_map_api_key("esri")
        if not key:
            return False, "Mapa Esri: brak klucza API (Ustawienia → Integracje → Esri)", 0

        if not is_map_network_allowed():
            have = esri_client.has_tiles(req.tiles)
            progress(base + len(have))
            if len(have) == len(req.tiles):
                return True, "", 0
            absent = len(req.tiles) - len(have)
            return False, f"Mapa Esri: tryb tylko z lokalnego cache — brak {absent}/{len(req.tiles)} kafelków", 0

        # Fast pre-validation: never attempt downloading tiles if provider authorization fails!
        try:
            esri_client._validate(key)
        except Exception as exc:
            err_msg = str(exc)
            return False, f"Mapa Esri: {err_msg}", 0

        ESRI_PREPARATION_BUDGET_S = float(_sc_h_env("ESRI_PREPARE_BUDGET_S", "20.0") or "20.0")
        t_deadline = time.monotonic() + ESRI_PREPARATION_BUDGET_S
        esri_client.last_fetch_failure = ""

        fetched = 0
        # Persistent disk tiles past their short HTTP max-age: revalidate once
        # (conditional request, 304 keeps the stored bytes).  A failure keeps
        # the stored tile usable (stale-if-error), like CARTO/OSM.
        fresh = esri_client.has_tiles(req.tiles, fresh_only=True)
        usable = esri_client.has_tiles(req.tiles)
        stale = [t for t in req.tiles if t in usable and t not in fresh]
        for i in range(0, len(stale), _BATCH):
            if not current():
                return False, "anulowano", fetched
            if time.monotonic() >= t_deadline or time.monotonic() < esri_client._retry_at:
                break
            fetched += esri_client.fetch_tiles(stale[i:i + _BATCH], cancel_check=current)
            if _is_credential_error(esri_client.status):
                return False, f"Mapa Esri: {esri_client.status}", fetched
        if stale:
            print(f"[ESRI CACHE] persistent tiles revalidated={len(stale)} fresh={len(fresh)} "
                  f"required={len(req.tiles)}", flush=True)
        for _round in range(_MAX_ROUNDS):
            if not current():
                return False, "anulowano", fetched
            if time.monotonic() >= t_deadline:
                return False, f"Mapa Esri: przekroczono limit czasu przygotowania ({ESRI_PREPARATION_BUDGET_S:.0f}s)", fetched

            have = esri_client.has_tiles(req.tiles)
            missing = [t for t in req.tiles if t not in have]
            progress(base + len(req.tiles) - len(missing))
            if not missing:
                break

            for i in range(0, len(missing), _BATCH):
                if not current():
                    return False, "anulowano", fetched
                if time.monotonic() >= t_deadline:
                    return False, f"Mapa Esri: przekroczono limit czasu przygotowania ({ESRI_PREPARATION_BUDGET_S:.0f}s)", fetched

                from src import hud_profile
                _hp = hud_profile.start("map.esri_http_batch", tiles=len(missing[i:i + _BATCH]))
                batch_fetched = esri_client.fetch_tiles(missing[i:i + _BATCH], cancel_check=current)
                fetched += batch_fetched
                hud_profile.stop(_hp)
                if not current():
                    return False, "anulowano", fetched

                # Global failure (e.g. credential/authorization failure): stop immediately!
                if _is_credential_error(esri_client.status):
                    return False, f"Mapa Esri: {esri_client.status}", fetched

                have = esri_client.has_tiles(req.tiles)
                progress(base + len(have))
                if esri_client.session_bytes(req.tiles) > ESRI_SESSION_BUDGET_BYTES:
                    return False, ("Mapa Esri: trasa przekracza limit pamięci sesji "
                                   f"({ESRI_SESSION_BUDGET_BYTES // (1024 * 1024)} MB)"), fetched
                if time.monotonic() < esri_client._retry_at:
                    break  # back-off after a failure; the next round retries

            if len(esri_client.has_tiles(req.tiles)) == len(req.tiles):
                break

            # If global credential error, do NOT wait and do NOT retry!
            if _is_credential_error(esri_client.status):
                return False, f"Mapa Esri: {esri_client.status}", fetched

            wait = max(0.0, esri_client._retry_at - time.monotonic())
            if wait > 0 and _round + 1 < _MAX_ROUNDS and current():
                remaining_time = max(0.0, t_deadline - time.monotonic())
                if remaining_time <= 0:
                    return False, f"Mapa Esri: przekroczono limit czasu przygotowania ({ESRI_PREPARATION_BUDGET_S:.0f}s)", fetched
                sleep_duration = min(wait, 2.0, remaining_time)
                deadline = time.monotonic() + sleep_duration
                while time.monotonic() < deadline:
                    if not current():
                        return False, "anulowano", fetched
                    time.sleep(0.1)

        if not current():
            return False, "anulowano", fetched
        have = esri_client.has_tiles(req.tiles)
        if len(have) != len(req.tiles):
            missing_count = len(req.tiles) - len(have)
            reason = getattr(esri_client, "last_fetch_failure", "") or esri_client.status
            return False, (f"Mapa Esri: {missing_count}/{len(req.tiles)} kafelków "
                           f"niedostępnych ({reason})"), fetched
        return True, "", fetched

    def _prepare_tilecache(self, req, current, progress, base) -> tuple[bool, str, int]:
        from src.moving_map import _download_tile_raw, get_shared_tile_cache, is_map_network_allowed
        cache = get_shared_tile_cache()
        if not is_map_network_allowed():
            have = set(cache.has_many(req.tiles, req.style))
            progress(base + len(have))
            absent = len(req.tiles) - len(have)
            if absent == 0:
                return True, "", 0
            return False, f"Mapa '{req.style}': tryb tylko z lokalnego cache — brak {absent}/{len(req.tiles)} kafelków", 0
        fetched = 0
        for _round in range(2):
            have = set(cache.has_many(req.tiles, req.style))
            missing = [t for t in req.tiles if t not in have]
            progress(base + len(have))
            for z, x, y in missing:
                if not current():
                    return False, "anulowano", fetched
                data = _download_tile_raw(z, x, y, req.style)
                if data:
                    cache.put(z, x, y, req.style, data)
                    fetched += 1
                    have.add((z, x, y))
                    progress(base + len(have))
            if len(have) == len(req.tiles):
                return True, "", fetched
        absent = len(req.tiles) - len(set(cache.has_many(req.tiles, req.style)))
        return (absent == 0,
                "" if absent == 0 else f"Mapa '{req.style}': {absent}/{len(req.tiles)} kafelków niedostępnych",
                fetched)


# ── Export gate and hand-off to export processes ──────────────────────────

def map_export_gate(layout: dict, gps_track: list, backend: str, out_w: int,
                    window: Optional[tuple] = None, hud_w: Optional[int] = None) -> tuple[bool, str, list[MapRequirement]]:
    """Network-free: are all tiles of the export consumer prepared?"""
    consumer = export_consumer(backend, out_w, hud_w=hud_w)
    if consumer is None:
        return True, "", []
    reqs = map_requirements(layout, gps_track, [consumer], window)
    missing = missing_tiles(reqs)
    absent = {k: len(v) for k, v in missing.items() if v}
    print(f"[PREPARE CONTRACT] map gate backend={backend} consumer={consumer.label} "
          f"required={sum(len(r.tiles) for r in reqs)} missing={sum(absent.values())} "
          f"per_map={[(r.key, r.provider, r.per_consumer) for r in reqs]}", flush=True)
    if absent:
        state = ProjectMapPreparation.instance().snapshot()
        style_of = {r.key: r.style for r in reqs}
        unattempted = sum(1 for key, tiles in missing.items() for t in tiles
                          if not is_accepted_missing(style_of.get(key, ""), t))
        if unattempted == 0 and state.get("state") != "preparing":
            # Every missing tile was attempted by the preparation and is not
            # available from the provider: export the route and the prepared
            # tiles instead of failing (P10.53B).
            print(f"[PREPARE CONTRACT] map gate PARTIAL backend={backend} missing={sum(absent.values())} "
                  f"drawn without imagery; reason={state.get('warning') or '-'}", flush=True)
            return True, (f"Mapa niekompletna: {sum(absent.values())} kafelków niedostępnych — "
                          f"eksport użyje trasy i dostępnych kafelków"), reqs
        reason = state.get("error") or ("przygotowanie mapy w toku" if state.get("state") == "preparing"
                                        else "mapa nie została przygotowana")
        return False, (f"Projekt nie jest gotowy do eksportu: brak {sum(absent.values())} kafelków mapy "
                       f"({reason}). Eksport nie pobiera danych z sieci."), reqs
    return True, "", reqs


def export_map_seed(reqs: Iterable[MapRequirement]) -> Optional[dict]:
    """Prepared Esri imagery for export processes (credential-bound, memory only)."""
    reqs = list(reqs)
    accepted = [(r.style, *t) for r in reqs for t in r.tiles if is_accepted_missing(r.style, t)]
    keys = [t for r in reqs if r.provider == "satellite" for t in r.tiles]
    seed = None
    if keys:
        from src.integrations.esri import esri_client
        seed = esri_client.session_seed(keys)
    if accepted:
        seed = dict(seed or {})
        seed["accepted_missing"] = accepted
    return seed


def install_export_map_seed(seed: Optional[dict]) -> int:
    if not seed:
        return 0
    accepted = seed.get("accepted_missing") or ()
    if accepted:
        add_accepted_missing_tiles(accepted)
        print(f"[MAP TILE UNAVAILABLE] accepted_missing={len(accepted)} pid={os.getpid()}", flush=True)
    if not seed.get("tiles"):
        return 0
    from src.integrations.esri import esri_client
    return esri_client.apply_session_seed(seed)


# ── Source identity of a loaded project (queue restore, READY checks) ─────

def _file_identity(path) -> Optional[tuple]:
    """Path + size + mtime: a changed file is a new source even under the same name."""
    if not path:
        return None
    absolute = os.path.normcase(os.path.abspath(str(path)))
    try:
        st = os.stat(absolute)
        return (absolute, st.st_size, st.st_mtime_ns)
    except OSError:
        return (absolute, None, None)


def source_key(video_paths, fit_path=None, gpx_path=None) -> tuple:
    """Identity of the telemetry sources a prepared project is built from."""
    return (tuple(_file_identity(p) for p in (video_paths or [])),
            _file_identity(fit_path), _file_identity(gpx_path))


def restore_reload_plan(loaded_key, job_key, current_video_path=None) -> dict:
    """Which sources a queue job restore must reload.

    Identical sources reload nothing: their telemetry, compass, Lean and map
    stay valid.  ``loaded_key`` is None when nothing is known to be loaded.
    """
    unknown = loaded_key is None
    paths_changed = unknown or loaded_key[0] != job_key[0] or current_video_path is None
    fit_changed = unknown or loaded_key[1] != job_key[1]
    gpx_changed = unknown or loaded_key[2] != job_key[2]
    return {"paths_changed": paths_changed, "fit_changed": fit_changed, "gpx_changed": gpx_changed}
