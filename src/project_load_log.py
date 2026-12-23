"""Structured project-loading diagnostics logger for SportCamHUD (Windows).

Opt-in via Settings -> Diagnostics -> "Zapisuj logi wczytywania projektu"
("Save project loading logs"), persisted as ``project_load_logging_enabled``
(default OFF) and completely independent of export logging.

Extends existing ``LoadProfile`` and ``HUD_PROFILE`` instrumentation into one
human-readable ``*.load.log`` file per project-load session, without needing
a source checkout or developer console.

Design guarantees:
- Zero log files and near-zero overhead when disabled.
- Common across Intel, AMD, NVIDIA, and Generic D3D11 backends.
- Read-only / MSIX safe: tries sidecar beside the first video file, falls back
  to ``get_user_logs_dir()`` (Store-isolated in MSIX).
- Strict privacy redaction: no API keys, tokens, passwords, or raw GPS
  coordinates ever appear in the written log.
- Accurate wall-clock math: overlapping parallel/background spans are merged
  via interval union and NEVER summed naively as user wait time.
- Honest instrumentation scope: MP4 open counts explicitly state they cover
  instrumented SportCamHUD paths, not OS-wide kernel file handles.
"""

from __future__ import annotations

import atexit
import datetime
import itertools
import os
import re
import threading
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional

from src.export_log import (
    SESSION_SEPARATOR,
    SUB_SEPARATOR,
    _probe_environment_info,
    get_user_logs_dir,
    sanitize_log_text,
)

# ---------------------------------------------------------------------------
# Privacy & Redaction (secrets + raw GPS coordinates)
# ---------------------------------------------------------------------------

_GPS_REDACT_PATTERNS = [
    # Key-value GPS coordinates: lat=52.12345, latitude: -12.3456, lon=...
    (
        re.compile(
            r"\b(lat(?:itude)?|lon(?:gitude)?|lng|first_gps|gps_pos)\s*([:=])\s*"
            r"(?:\(\s*)?-?\d{1,3}\.\d+(?:\s*,\s*-?\d{1,3}\.\d+)?(?:\s*\))?",
            re.IGNORECASE,
        ),
        r"\1\2[GPS_REDACTED]",
    ),
    # Bare parenthesized or bracketed coordinate pairs with >= 3 decimals
    (
        re.compile(
            r"([(\[]\s*)-?(?:[0-8]?\d|90)\.\d{3,}\s*,\s*-?(?:1[0-7]\d|180|[0-9]?\d)\.\d{3,}(\s*[)\]])"
        ),
        r"\1[GPS_REDACTED]\2",
    ),
]


def sanitize_load_log_text(text: str) -> str:
    """Redact credentials, tokens, passwords, and raw GPS coordinates."""
    res = sanitize_log_text(text)
    if not res:
        return ""
    for pat, repl in _GPS_REDACT_PATTERNS:
        res = pat.sub(repl, res)
    return res


def _safe_meta_value(key: str, value: Any) -> str:
    k_low = str(key).lower()
    if any(tok in k_low for tok in ("secret", "token", "password", "api_key", "key_val")):
        return "[REDACTED]"
    if any(tok in k_low for tok in ("lat", "lon", "lng", "coord", "first_gps")):
        return "[GPS_REDACTED]"
    txt = str(value)
    if len(txt) > 180:
        txt = txt[:177] + "..."
    return sanitize_load_log_text(txt)


def _format_meta(meta: Optional[dict[str, Any]]) -> str:
    if not meta:
        return ""
    parts = []
    for k, v in meta.items():
        if v is None or v == "":
            continue
        parts.append(f"{k}={_safe_meta_value(k, v)}")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# App Version, Git Commit & Environment Caching
# ---------------------------------------------------------------------------

_ENV_CACHE_LOCK = threading.Lock()
_ENV_CACHE: Optional[dict[str, str]] = None
_GIT_COMMIT_CACHE: Optional[str] = None


def _get_app_version() -> str:
    try:
        from src.version import APP_VERSION  # type: ignore[import-not-found]
        return str(APP_VERSION)
    except Exception:
        pass
    try:
        from src.runtime_paths import get_app_root
        entry = get_app_root() / "SportCamHUD.py"
        if entry.is_file():
            head = entry.read_text(encoding="utf-8", errors="ignore")[:4096]
            m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', head, re.MULTILINE)
            if m:
                return m.group(1)
    except Exception:
        pass
    return "N/A"


def _get_git_commit() -> str:
    """Resolve current git commit hash via .git files without spawning git.exe."""
    global _GIT_COMMIT_CACHE
    if _GIT_COMMIT_CACHE is not None:
        return _GIT_COMMIT_CACHE
    commit = "N/A"
    try:
        root = Path(__file__).resolve().parents[1]
        dot_git = root / ".git"
        git_dir: Optional[Path] = None
        if dot_git.is_dir():
            git_dir = dot_git
        elif dot_git.is_file():
            raw = dot_git.read_text(encoding="utf-8", errors="ignore").strip()
            if raw.lower().startswith("gitdir:"):
                gd = Path(raw.split(":", 1)[1].strip())
                git_dir = gd if gd.is_absolute() else (root / gd).resolve()
        if git_dir is not None and (git_dir / "HEAD").is_file():
            head = (git_dir / "HEAD").read_text(encoding="utf-8", errors="ignore").strip()
            if head.startswith("ref:"):
                ref_name = head.split(":", 1)[1].strip()
                # Check worktree git_dir first, then commondir
                candidates = [git_dir / ref_name]
                commondir_file = git_dir / "commondir"
                common_dir = git_dir
                if commondir_file.is_file():
                    cd_raw = commondir_file.read_text(encoding="utf-8", errors="ignore").strip()
                    common_dir = Path(cd_raw) if Path(cd_raw).is_absolute() else (git_dir / cd_raw).resolve()
                    candidates.append(common_dir / ref_name)
                found = ""
                for cand in candidates:
                    if cand.is_file():
                        found = cand.read_text(encoding="utf-8", errors="ignore").strip()
                        break
                if not found and (common_dir / "packed-refs").is_file():
                    for line in (common_dir / "packed-refs").read_text(encoding="utf-8", errors="ignore").splitlines():
                        if not line.startswith("#") and line.endswith(" " + ref_name):
                            found = line.split()[0]
                            break
                if found:
                    commit = found[:12]
            elif len(head) >= 7:
                commit = head[:12]
    except Exception:
        commit = "N/A"
    _GIT_COMMIT_CACHE = commit
    return commit


def _get_cached_environment_info() -> dict[str, str]:
    global _ENV_CACHE
    with _ENV_CACHE_LOCK:
        if _ENV_CACHE is None:
            _ENV_CACHE = dict(_probe_environment_info())
        return dict(_ENV_CACHE)


# ---------------------------------------------------------------------------
# Opt-in Resolution & Log Path Reservation
# ---------------------------------------------------------------------------

def resolve_project_load_logging(controller_flag: Any = None) -> bool:
    """Resolve whether project load logging is enabled.

    Priority:
    1. Explicit env override ``SC_H_FORCE_PROJECT_LOAD_LOGS`` /
       ``SPORTCAMHUD_FORCE_PROJECT_LOAD_LOGS`` ("1" -> True, "0" -> False).
    2. Controller in-memory flag (when bool).
    3. Persisted preference ``project_load_logging_enabled`` (default False).
    """
    for env_key in ("SC_H_FORCE_PROJECT_LOAD_LOGS", "SPORTCAMHUD_FORCE_PROJECT_LOAD_LOGS"):
        raw = os.environ.get(env_key)
        if raw is not None and str(raw).strip() != "":
            return str(raw).strip().lower() in ("1", "true", "yes", "on")
    if isinstance(controller_flag, bool):
        return controller_flag
    try:
        from src.export_paths import load_project_load_logging_enabled
        return load_project_load_logging_enabled()
    except Exception:
        return False


def project_load_log_path(first_video_path: str | Path) -> Path:
    """Return canonical sidecar log path for a project load: ``GX010523.MP4`` -> ``GX010523.load.log``."""
    p = Path(str(first_video_path))
    stem = p.stem or p.name or "project"
    return p.with_name(f"{stem}.load.log")


def reserve_project_load_log_path(
    first_video_path: str | Path,
    *,
    preferred_dir: Optional[str | Path] = None,
) -> Optional[Path]:
    """Reserve a unique ``.load.log`` file per session with read-only & MSIX fallback."""
    base = project_load_log_path(first_video_path)
    stem = base.name[:-len(".load.log")] if base.name.endswith(".load.log") else base.stem

    env_dir = (
        os.environ.get("SC_H_PROJECT_LOAD_LOG_DIR")
        or os.environ.get("SPORTCAMHUD_PROJECT_LOAD_LOG_DIR")
        or ""
    ).strip()

    dirs: list[Optional[Path]] = []
    if preferred_dir:
        dirs.append(Path(preferred_dir))
    elif env_dir:
        dirs.append(Path(env_dir))
    else:
        try:
            from src.msix_runtime import is_msix_packaged
            packaged = is_msix_packaged()
        except Exception:
            packaged = False
        if not packaged:
            dirs.append(base.parent)
            dirs.append(None)  # fallback to get_user_logs_dir()
        else:
            # In MSIX try sidecar if writable, otherwise Store-isolated user logs dir.
            dirs.append(base.parent)
            dirs.append(None)

    for directory in dirs:
        target_dir = directory if directory is not None else get_user_logs_dir()
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            for attempt in itertools.count(1):
                fname = f"{stem}.load.log" if attempt == 1 else f"{stem}.load.{attempt}.log"
                cand = target_dir / fname
                try:
                    cand.touch(exist_ok=False)
                    return cand
                except FileExistsError:
                    continue
        except (OSError, PermissionError):
            continue
    return None


# ---------------------------------------------------------------------------
# Interval Union Math (never double-count overlapping spans!)
# ---------------------------------------------------------------------------

def merge_intervals_ns(intervals: list[tuple[int, int]]) -> int:
    """Return total merged duration in nanoseconds for possibly overlapping [start, end] intervals."""
    valid = [(int(s), int(e)) for s, e in intervals if e > s]
    if not valid:
        return 0
    valid.sort(key=lambda pair: (pair[0], pair[1]))
    total = 0
    cur_s, cur_e = valid[0]
    for s, e in valid[1:]:
        if s <= cur_e:
            if e > cur_e:
                cur_e = e
        else:
            total += cur_e - cur_s
            cur_s, cur_e = s, e
    total += cur_e - cur_s
    return total


def infer_category(name: str) -> str:
    """Map a ``hud_profile`` or ``LoadProfile`` span name to one of the 12 diagnostic areas."""
    n = str(name or "").lower()
    if n.startswith(("map.", "load.map", "project_map")) or "map_tile" in n or "esri" in n:
        return "Map"
    if n.startswith(("compass.", "load.compass")) or "orientation" in n or "cori" in n:
        return "Compass"
    if n.startswith(("lean.", "load.lean", "tc.lean")):
        return "Lean"
    if n.startswith(("fit.", "load.fit", "gpx.", "load.gpx", "load.sync", "sync.")):
        return "FIT/GPX"
    if n.startswith(("proc.", "model.", "tc.", "child.", "chart")) or "hud" in n or "precompute" in n or "discover_streams" in n or "availability" in n:
        return "HUD"
    if "cache" in n or "processed_cache" in n or "gpmf_light" in n:
        return "Cache"
    if "gyro" in n or "accel" in n or "imu" in n or "dji" in n or "insta360" in n:
        return "IMU"
    if "gps" in n or "heading" in n or "slope" in n or "track_" in n or "speed_" in n or "altitude_" in n or "smooth" in n:
        return "GPS"
    if "gpmf" in n or "camera_telemetry" in n or "clip_load" in n or "telemetry_merge" in n or "json_" in n or "iso_extract" in n or "exposure_extract" in n or "temperature_extract" in n:
        return "GPMF"
    if "preview" in n or "mpv" in n or "qmedia" in n or "first_frame" in n or "frame_ready" in n:
        return "Preview"
    if "ffprobe" in n or "color_classify" in n or "timeline" in n or "mp4" in n or "export_probe" in n or "container" in n:
        return "MP4"
    if "subprocess" in n:
        return "Subprocess"
    return "Other"


# ---------------------------------------------------------------------------
# Data Records
# ---------------------------------------------------------------------------

@dataclass
class SpanRecord:
    category: str
    name: str
    t_start_ns: int
    t_end_ns: int
    wall_ms: float
    cpu_ms: float
    thread: str
    is_gui_thread: bool
    pid: int
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class MilestoneRecord:
    key: str
    t_ns: int
    t_ms: float
    thread: str
    is_gui_thread: bool
    detail: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Mp4OpenRecord:
    filename: str
    site: str
    purpose: str
    parser: str
    t_ms: float
    thread: str
    detail: str = ""


@dataclass
class ParserRecord:
    area: str
    parser: str
    fallback_from: str
    fallback_reason: str
    samples: Optional[int]
    t_ms: float
    detail: str = ""


@dataclass
class CacheEventRecord:
    cache_type: str
    status: str
    source: str
    t_ms: float
    bytes_size: Optional[int] = None
    wall_ms: Optional[float] = None
    detail: str = ""


@dataclass
class SubprocessRecord:
    exe: str
    purpose: str
    wall_ms: float
    t_start_ms: float
    rc: int
    target: str = ""
    thread: str = ""
    detail: str = ""


# ---------------------------------------------------------------------------
# Session Object
# ---------------------------------------------------------------------------

MILESTONE_ORDER = (
    ("load_start", "Load start"),
    ("first_visible_frame", "First visible video frame"),
    ("basic_telemetry_ready", "Basic telemetry available"),
    ("first_hud_frame", "First composed HUD frame"),
    ("ui_interactive", "UI interactive / ready"),
    ("full_telemetry_ready", "Full telemetry ready"),
    ("hud_prep_done", "HUD preparation complete"),
    ("export_ready", "Export READY"),
    ("background_tasks_done", "Background tasks complete"),
)

REQUIRED_AREAS = (
    "MP4", "GPMF", "GPS", "IMU", "FIT/GPX", "Cache",
    "Compass", "Lean", "Map", "HUD", "Preview", "Subprocess", "Other",
)


class ProjectLoadLogSession:
    """Thread-safe, generation-scoped diagnostic log for one project-load session."""

    def __init__(
        self,
        *,
        generation: int,
        video_paths: list[str | Path],
        fit_path: str = "",
        gpx_path: str = "",
        backend: str = "N/A",
        log_path: Optional[Path] = None,
    ) -> None:
        self.generation = int(generation)
        self.video_paths = [Path(p) for p in (video_paths or [])]
        self.fit_path = Path(fit_path) if fit_path else None
        self.gpx_path = Path(gpx_path) if gpx_path else None
        self.backend = str(backend or "N/A")
        self.log_path = log_path
        self.started_utc = datetime.datetime.now(datetime.timezone.utc)
        self.t0_ns = time.perf_counter_ns()
        self.pid = os.getpid()

        self._lock = threading.Lock()
        self._finalized = False
        self._status = "IN_PROGRESS"
        self._status_reason = ""
        self._written_once = False

        self.media_info: dict[str, Any] = {}
        self.milestones: dict[str, MilestoneRecord] = {}
        self.milestone_order: list[MilestoneRecord] = []
        self.spans: list[SpanRecord] = []
        self.mp4_opens: list[Mp4OpenRecord] = []
        self.parsers: list[ParserRecord] = []
        self.cache_events: list[CacheEventRecord] = []
        self.subprocesses: list[SubprocessRecord] = []
        self.map_stats: list[dict[str, Any]] = []
        self.errors: list[tuple[float, str, str]] = []
        self.notes: list[tuple[float, str]] = []
        self.preview_info: dict[str, Any] = {}

        # Record initial milestone immediately
        self.record_milestone("load_start", detail=f"clips={len(self.video_paths)}")

    def _rel_ms(self, t_ns: Optional[int] = None) -> float:
        now = time.perf_counter_ns() if t_ns is None else t_ns
        return max(0.0, (now - self.t0_ns) / 1_000_000.0)

    def _is_gui_thread(self) -> bool:
        return threading.current_thread() is threading.main_thread()

    def set_media_info(self, **kwargs: Any) -> None:
        with self._lock:
            for k, v in kwargs.items():
                if v is not None:
                    self.media_info[k] = v

    def set_preview_info(self, **kwargs: Any) -> None:
        with self._lock:
            for k, v in kwargs.items():
                if v is not None:
                    self.preview_info[k] = v

    def record_milestone(
        self,
        key: str,
        detail: str = "",
        *,
        overwrite: bool = False,
        **meta: Any,
    ) -> None:
        now = time.perf_counter_ns()
        is_gui = self._is_gui_thread()
        th = threading.current_thread().name
        with self._lock:
            if self._finalized:
                return
            if key in self.milestones and not overwrite:
                return
            rec = MilestoneRecord(
                key=str(key),
                t_ns=now,
                t_ms=self._rel_ms(now),
                thread=th,
                is_gui_thread=is_gui,
                detail=sanitize_load_log_text(detail),
                meta=dict(meta),
            )
            self.milestones[key] = rec
            self.milestone_order.append(rec)

    def record_span(
        self,
        category: str,
        name: str,
        wall_ms: float,
        *,
        t_start_ns: Optional[int] = None,
        t_end_ns: Optional[int] = None,
        cpu_ms: float = 0.0,
        thread: Optional[str] = None,
        is_gui_thread: Optional[bool] = None,
        pid: Optional[int] = None,
        meta: Optional[dict[str, Any]] = None,
    ) -> None:
        now = time.perf_counter_ns()
        if t_end_ns is None:
            t_end_ns = now
        if t_start_ns is None:
            t_start_ns = max(self.t0_ns, t_end_ns - int(max(0.0, wall_ms) * 1_000_000.0))
        th = thread or threading.current_thread().name
        gui = self._is_gui_thread() if is_gui_thread is None else bool(is_gui_thread)
        rec = SpanRecord(
            category=str(category or infer_category(name)),
            name=str(name),
            t_start_ns=int(t_start_ns),
            t_end_ns=int(t_end_ns),
            wall_ms=float(max(0.0, wall_ms)),
            cpu_ms=float(max(0.0, cpu_ms)),
            thread=th,
            is_gui_thread=gui,
            pid=int(pid if pid is not None else os.getpid()),
            meta=dict(meta or {}),
        )
        with self._lock:
            if self._finalized:
                return
            self.spans.append(rec)

    def record_hud_profile_span(self, event: dict[str, Any]) -> None:
        name = str(event.get("name") or "hud_profile")
        t0_ns = int(event.get("t0_ns") or time.perf_counter_ns())
        wall_ns = int(event.get("wall_ns") or 0)
        t1_ns = int(event.get("t1_ns") or (t0_ns + wall_ns))
        cpu_ns = int(event.get("cpu_ns") or 0)
        th = str(event.get("thread") or "?")
        pid = int(event.get("pid") or os.getpid())
        is_gui = (pid == self.pid and th == "MainThread")
        self.record_span(
            infer_category(name),
            name,
            wall_ns / 1_000_000.0,
            t_start_ns=t0_ns,
            t_end_ns=t1_ns,
            cpu_ms=cpu_ns / 1_000_000.0,
            thread=th,
            is_gui_thread=is_gui,
            pid=pid,
            meta=dict(event.get("meta") or {}),
        )

    def record_hud_profile_mark(self, event: dict[str, Any]) -> None:
        name = str(event.get("name") or "mark")
        meta = dict(event.get("meta") or {})
        detail = _format_meta(meta)
        with self._lock:
            if self._finalized:
                return
            self.notes.append((self._rel_ms(int(event.get("t0_ns") or time.perf_counter_ns())), f"mark:{name} {detail}".strip()))

    def ingest_child_hud_events(self, events: list[dict[str, Any]]) -> None:
        for ev in events or ():
            if ev.get("mark"):
                self.record_hud_profile_mark(ev)
            else:
                self.record_hud_profile_span(ev)

    def record_mp4_open(
        self,
        path: str | Path,
        site: str,
        purpose: str,
        *,
        parser: str = "",
        detail: str = "",
    ) -> None:
        fname = Path(str(path)).name if path else "<unknown>"
        rec = Mp4OpenRecord(
            filename=fname,
            site=str(site),
            purpose=str(purpose),
            parser=str(parser),
            t_ms=self._rel_ms(),
            thread=threading.current_thread().name,
            detail=sanitize_load_log_text(detail),
        )
        with self._lock:
            if self._finalized:
                return
            self.mp4_opens.append(rec)

    def record_parser(
        self,
        area: str,
        parser: str,
        *,
        fallback_from: str = "",
        fallback_reason: str = "",
        samples: Optional[int] = None,
        detail: str = "",
    ) -> None:
        rec = ParserRecord(
            area=str(area),
            parser=str(parser),
            fallback_from=str(fallback_from or ""),
            fallback_reason=sanitize_load_log_text(fallback_reason),
            samples=int(samples) if samples is not None else None,
            t_ms=self._rel_ms(),
            detail=sanitize_load_log_text(detail),
        )
        with self._lock:
            if self._finalized:
                return
            self.parsers.append(rec)

    def record_cache_event(
        self,
        cache_type: str,
        status: str,
        *,
        source: str = "",
        detail: str = "",
        bytes_size: Optional[int] = None,
        wall_ms: Optional[float] = None,
    ) -> None:
        src_name = Path(str(source)).name if source else ""
        rec = CacheEventRecord(
            cache_type=str(cache_type),
            status=str(status).upper(),
            source=src_name,
            t_ms=self._rel_ms(),
            bytes_size=int(bytes_size) if bytes_size is not None else None,
            wall_ms=float(wall_ms) if wall_ms is not None else None,
            detail=sanitize_load_log_text(detail),
        )
        with self._lock:
            if self._finalized:
                return
            self.cache_events.append(rec)

    def record_subprocess(
        self,
        exe: str,
        purpose: str,
        wall_ms: float,
        *,
        rc: int = 0,
        target: str = "",
        detail: str = "",
        t_start_ns: Optional[int] = None,
    ) -> None:
        exe_name = Path(str(exe)).name if exe else "unknown"
        tgt_name = Path(str(target)).name if target else ""
        t_ms = self._rel_ms(t_start_ns) if t_start_ns is not None else max(0.0, self._rel_ms() - float(wall_ms))
        rec = SubprocessRecord(
            exe=exe_name,
            purpose=str(purpose),
            wall_ms=float(max(0.0, wall_ms)),
            t_start_ms=t_ms,
            rc=int(rc),
            target=tgt_name,
            thread=threading.current_thread().name,
            detail=sanitize_load_log_text(detail),
        )
        with self._lock:
            if self._finalized:
                return
            self.subprocesses.append(rec)

    def record_map_stats(
        self,
        *,
        required: int = 0,
        cached: int = 0,
        downloaded: int = 0,
        missing: int = 0,
        provider: str = "",
        network_allowed: bool = True,
        wall_ms: Optional[float] = None,
        detail: str = "",
    ) -> None:
        with self._lock:
            if self._finalized:
                return
            self.map_stats.append({
                "t_ms": round(self._rel_ms(), 1),
                "provider": str(provider or "N/A"),
                "required": int(required),
                "cached": int(cached),
                "downloaded": int(downloaded),
                "missing": int(missing),
                "network_allowed": bool(network_allowed),
                "wall_ms": round(float(wall_ms), 2) if wall_ms is not None else None,
                "detail": sanitize_load_log_text(detail),
            })

    def record_error(self, area: str, message: str) -> None:
        with self._lock:
            if self._finalized:
                return
            self.errors.append((self._rel_ms(), str(area), sanitize_load_log_text(str(message))))

    # -----------------------------------------------------------------------
    # Analysis & Formatting
    # -----------------------------------------------------------------------

    def _detect_repeated_work(self) -> list[str]:
        warnings: list[str] = []
        # 1. Repeated MP4 opens
        by_file = Counter(r.filename for r in self.mp4_opens)
        for fname, cnt in by_file.items():
            if cnt > 1:
                sites = Counter(f"{r.site}({r.purpose})" for r in self.mp4_opens if r.filename == fname)
                site_desc = ", ".join(f"{k}x{v}" for k, v in sites.most_common())
                warnings.append(
                    f"MP4 '{fname}' opened {cnt}x across instrumented paths: {site_desc}"
                )
        # 2. Repeated ffprobe on same target
        ffprobes = Counter(
            (r.exe.lower(), r.target)
            for r in self.subprocesses
            if "ffprobe" in r.exe.lower() and r.target
        )
        for (exe, tgt), cnt in ffprobes.items():
            if cnt > 1:
                total_ms = sum(r.wall_ms for r in self.subprocesses if r.exe.lower() == exe and r.target == tgt)
                warnings.append(
                    f"Subprocess {exe} invoked {cnt}x on '{tgt}' (cumulative {total_ms:.1f} ms)"
                )
        # 3. Cache write immediately followed by read of same cache_type + source
        written: set[tuple[str, str]] = set()
        for ev in self.cache_events:
            key = (ev.cache_type, ev.source)
            if ev.status in ("WRITE", "STORED"):
                written.add(key)
            elif ev.status in ("HIT", "READ") and key in written:
                warnings.append(
                    f"Cache '{ev.cache_type}' for '{ev.source}' written and re-read in the same load session"
                )
                written.discard(key)
        # 4. Repeated GPMF native/python parse on same file
        gpmf_parses = Counter(
            r.filename
            for r in self.mp4_opens
            if "gpmf" in r.purpose.lower() or "gpmf" in r.site.lower()
        )
        for fname, cnt in gpmf_parses.items():
            if cnt > 1:
                warnings.append(
                    f"GPMF stream of '{fname}' accessed {cnt}x in one load (e.g. light metadata + full/orientation)"
                )
        return warnings

    def format_report(self, *, status: Optional[str] = None, reason: str = "") -> str:
        with self._lock:
            now_ns = time.perf_counter_ns()
            total_session_ms = self._rel_ms(now_ns)
            eff_status = status or self._status
            eff_reason = reason or self._status_reason
            env = _get_cached_environment_info()

            lines: list[str] = []
            lines.append(SESSION_SEPARATOR)
            lines.append("SportCamHUD — Project Load Diagnostic Log (P10.61C)")
            lines.append(SESSION_SEPARATOR)
            lines.append(f"Timestamp UTC     : {self.started_utc.strftime('%Y-%m-%d %H:%M:%S')} UTC")
            lines.append(f"App Version       : {_get_app_version()}")
            lines.append(f"Git Commit        : {_get_git_commit()}")
            lines.append(f"Load Generation   : {self.generation}")
            lines.append(f"Session Status    : {eff_status}" + (f" ({sanitize_load_log_text(eff_reason)})" if eff_reason else ""))
            lines.append(f"PID               : {self.pid}")
            lines.append(f"Selected Backend  : {self.backend}")
            lines.append(f"OS                : {env.get('os', 'N/A')}")
            lines.append(f"CPU               : {env.get('cpu', 'N/A')}")
            lines.append(f"RAM               : {env.get('ram', 'N/A')}")
            lines.append(f"GPUs              : {env.get('gpus', 'N/A')}")
            lines.append(f"Log File          : {self.log_path or 'N/A'}")
            lines.append("")

            # --- 1. Source Material ---
            lines.append(SUB_SEPARATOR)
            lines.append("1. SOURCE MATERIAL")
            lines.append(SUB_SEPARATOR)
            total_bytes = 0
            lines.append(f"Video Clips Count : {len(self.video_paths)}")
            for idx, vp in enumerate(self.video_paths, 1):
                try:
                    sz = vp.stat().st_size
                    total_bytes += sz
                    sz_str = f"{sz / (1024 * 1024):.1f} MiB ({sz:,} B)"
                except OSError:
                    sz_str = "N/A (unreadable/missing)"
                lines.append(f"  Clip {idx:02d}         : {vp.name} | size={sz_str}")
            if len(self.video_paths) > 1:
                lines.append(f"Total Video Size  : {total_bytes / (1024 * 1024):.1f} MiB")

            mi = self.media_info
            res_str = f"{mi.get('width', '?')}x{mi.get('height', '?')}" if mi.get("width") else "N/A"
            fps_str = f"{float(mi['fps']):.3f}" if mi.get("fps") else "N/A"
            dur_str = f"{float(mi['duration_s']):.2f} s" if mi.get("duration_s") is not None else "N/A"
            lines.append(
                f"Video Stream      : {res_str} @ {fps_str} fps | duration={dur_str} | "
                f"codec={mi.get('codec', 'N/A')} | pix_fmt={mi.get('pix_fmt', 'N/A')} | "
                f"color={mi.get('color_kind', 'N/A')} | rotation={mi.get('rotation', 'N/A')}"
            )
            if self.fit_path:
                try:
                    fsz = f"{self.fit_path.stat().st_size / 1024.0:.1f} KiB"
                except OSError:
                    fsz = "N/A"
                lines.append(f"FIT Input         : {self.fit_path.name} ({fsz})")
            else:
                lines.append("FIT Input         : None")
            if self.gpx_path:
                try:
                    gsz = f"{self.gpx_path.stat().st_size / 1024.0:.1f} KiB"
                except OSError:
                    gsz = "N/A"
                lines.append(f"GPX Input         : {self.gpx_path.name} ({gsz})")
            else:
                lines.append("GPX Input         : None")
            if self.preview_info:
                lines.append(f"Preview Engine    : {_format_meta(self.preview_info)}")
            lines.append("")

            # --- 2. Readiness Milestones (Wall-Clock Timeline) ---
            lines.append(SUB_SEPARATOR)
            lines.append("2. READINESS MILESTONES (WALL-CLOCK FROM LOAD START)")
            lines.append(SUB_SEPARATOR)
            prev_ms = 0.0
            for key, label in MILESTONE_ORDER:
                rec = self.milestones.get(key)
                if rec is not None:
                    delta_ms = max(0.0, rec.t_ms - prev_ms)
                    prev_ms = max(prev_ms, rec.t_ms)
                    ctx_tag = "GUI" if rec.is_gui_thread else f"BG:{rec.thread}"
                    det = f" | {rec.detail}" if rec.detail else ""
                    mstr = _format_meta(rec.meta)
                    if mstr:
                        det += f" | {mstr}"
                    lines.append(
                        f"  {label:<28s} : {rec.t_ms:8.1f} ms  (+{delta_ms:7.1f} ms)  [{ctx_tag}]{det}"
                    )
                else:
                    lines.append(f"  {label:<28s} : N/A (not reached)")
            # Any extra milestones (cancelled, superseded, error)
            known_keys = {k for k, _ in MILESTONE_ORDER}
            for rec in self.milestone_order:
                if rec.key not in known_keys:
                    ctx_tag = "GUI" if rec.is_gui_thread else f"BG:{rec.thread}"
                    det = f" | {rec.detail}" if rec.detail else ""
                    lines.append(f"  {rec.key:<28s} : {rec.t_ms:8.1f} ms  [{ctx_tag}]{det}")
            lines.append("")

            # --- 3. User Wait vs Parallel/Background Time (Non-Overlapping) ---
            lines.append(SUB_SEPARATOR)
            lines.append("3. USER WAIT vs PARALLEL / BACKGROUND EXECUTION (NON-OVERLAPPING)")
            lines.append(SUB_SEPARATOR)
            ui_rec = self.milestones.get("ui_interactive")
            fh_rec = self.milestones.get("first_hud_frame")
            ft_rec = self.milestones.get("full_telemetry_ready")
            hud_rec = self.milestones.get("hud_prep_done")
            exp_rec = self.milestones.get("export_ready")
            bg_rec = self.milestones.get("background_tasks_done")
            fv_rec = self.milestones.get("first_visible_frame")
            bt_rec = self.milestones.get("basic_telemetry_ready")

            gui_intervals = [(s.t_start_ns, s.t_end_ns) for s in self.spans if s.is_gui_thread]
            bg_intervals = [(s.t_start_ns, s.t_end_ns) for s in self.spans if not s.is_gui_thread]
            all_intervals = [(s.t_start_ns, s.t_end_ns) for s in self.spans]

            gui_union_ms = merge_intervals_ns(gui_intervals) / 1_000_000.0
            bg_union_ms = merge_intervals_ns(bg_intervals) / 1_000_000.0
            all_union_ms = merge_intervals_ns(all_intervals) / 1_000_000.0
            gui_cum_ms = sum(s.wall_ms for s in self.spans if s.is_gui_thread)
            bg_cum_ms = sum(s.wall_ms for s in self.spans if not s.is_gui_thread)
            max_gui_span = max((s for s in self.spans if s.is_gui_thread), key=lambda s: s.wall_ms, default=None)

            lines.append(f"  First visible frame wall     : {fv_rec.t_ms:.1f} ms" if fv_rec else "  First visible frame wall     : N/A")
            lines.append(f"  First HUD frame wall         : {fh_rec.t_ms:.1f} ms" if fh_rec else "  First HUD frame wall         : N/A")
            lines.append(f"  Basic telemetry ready wall   : {bt_rec.t_ms:.1f} ms" if bt_rec else "  Basic telemetry ready wall   : N/A")
            lines.append(f"  User wait -> UI interactive  : {ui_rec.t_ms:.1f} ms" if ui_rec else "  User wait -> UI interactive  : N/A")
            lines.append(f"  Full telemetry ready wall    : {ft_rec.t_ms:.1f} ms" if ft_rec else "  Full telemetry ready wall    : N/A")
            lines.append(f"  User wait -> HUD prep done   : {hud_rec.t_ms:.1f} ms" if hud_rec else "  User wait -> HUD prep done   : N/A")
            lines.append(f"  User wait -> Export READY    : {exp_rec.t_ms:.1f} ms" if exp_rec else "  User wait -> Export READY    : N/A")
            if bg_rec and ui_rec:
                tail_bg = max(0.0, bg_rec.t_ms - ui_rec.t_ms)
                lines.append(f"  Post-UI background tail      : {tail_bg:.1f} ms (total to bg_done: {bg_rec.t_ms:.1f} ms)")
            else:
                lines.append(f"  Total session wall           : {total_session_ms:.1f} ms")
            lines.append(
                f"  GUI-thread sync blocking     : {gui_union_ms:.1f} ms union "
                f"(cumulative {gui_cum_ms:.1f} ms across {len(gui_intervals)} GUI spans)"
            )
            if max_gui_span is not None:
                lines.append(
                    f"  Longest single GUI block     : {max_gui_span.wall_ms:.1f} ms "
                    f"({max_gui_span.category}:{max_gui_span.name})"
                )
            else:
                lines.append("  Longest single GUI block     : 0.0 ms (none recorded)")
            overlap_ratio = (bg_cum_ms / bg_union_ms) if bg_union_ms > 0.1 else 1.0
            lines.append(
                f"  Background worker compute    : {bg_union_ms:.1f} ms merged wall | "
                f"{bg_cum_ms:.1f} ms cumulative thread-time ({overlap_ratio:.2f}x concurrency)"
            )
            lines.append(f"  All instrumented spans union : {all_union_ms:.1f} ms (NOT naive sum)")
            lines.append("")

            # --- 4. Breakdown by Diagnostic Area ---
            lines.append(SUB_SEPARATOR)
            lines.append("4. BREAKDOWN BY AREA (MERGED WALL vs CUMULATIVE THREAD TIME)")
            lines.append(SUB_SEPARATOR)
            lines.append(
                f"  {'Area':<12s} {'Spans':>5s} {'Merged ms':>10s} {'Cumul ms':>10s} "
                f"{'Max ms':>9s} {'GUI ms':>9s} {'CPU ms':>9s}"
            )
            by_cat: dict[str, list[SpanRecord]] = defaultdict(list)
            for s in self.spans:
                by_cat[s.category].append(s)
            for area in REQUIRED_AREAS:
                cat_spans = by_cat.get(area, [])
                if not cat_spans and area == "Other":
                    continue
                merged_ms = merge_intervals_ns([(s.t_start_ns, s.t_end_ns) for s in cat_spans]) / 1_000_000.0
                cum_ms = sum(s.wall_ms for s in cat_spans)
                max_ms = max((s.wall_ms for s in cat_spans), default=0.0)
                gui_ms = merge_intervals_ns([(s.t_start_ns, s.t_end_ns) for s in cat_spans if s.is_gui_thread]) / 1_000_000.0
                cpu_ms = sum(s.cpu_ms for s in cat_spans)
                lines.append(
                    f"  {area:<12s} {len(cat_spans):5d} {merged_ms:10.1f} {cum_ms:10.1f} "
                    f"{max_ms:9.1f} {gui_ms:9.1f} {cpu_ms:9.1f}"
                )
            lines.append("")

            # --- 5. Parsers Used & Fallbacks ---
            lines.append(SUB_SEPARATOR)
            lines.append("5. PARSERS USED & FALLBACK REASONS")
            lines.append(SUB_SEPARATOR)
            if self.parsers:
                for p in self.parsers:
                    fb = f" fallback_from={p.fallback_from}" if p.fallback_from else ""
                    fbr = f" reason={p.fallback_reason}" if p.fallback_reason else ""
                    smp = f" samples={p.samples}" if p.samples is not None else ""
                    det = f" | {p.detail}" if p.detail else ""
                    lines.append(f"  [{p.t_ms:7.1f} ms] {p.area:<10s} parser={p.parser}{smp}{fb}{fbr}{det}")
            else:
                lines.append("  (no parser events recorded)")
            lines.append("")

            # --- 6. Cache Summary ---
            lines.append(SUB_SEPARATOR)
            lines.append("6. CACHE SUMMARY (HITS / MISSES / READS / WRITES / INVALIDATIONS)")
            lines.append(SUB_SEPARATOR)
            if self.cache_events:
                summary_counts: dict[str, Counter] = defaultdict(Counter)
                for ev in self.cache_events:
                    summary_counts[ev.cache_type][ev.status] += 1
                for ctype, cnts in sorted(summary_counts.items()):
                    cnt_str = ", ".join(f"{k}={v}" for k, v in sorted(cnts.items()))
                    lines.append(f"  {ctype:<22s} : {cnt_str}")
                lines.append("  Events:")
                for ev in self.cache_events[:60]:
                    extra = []
                    if ev.source:
                        extra.append(f"src={ev.source}")
                    if ev.bytes_size is not None:
                        extra.append(f"size={ev.bytes_size:,}B")
                    if ev.wall_ms is not None:
                        extra.append(f"wall={ev.wall_ms:.1f}ms")
                    if ev.detail:
                        extra.append(ev.detail)
                    lines.append(f"    [{ev.t_ms:7.1f} ms] {ev.cache_type:<20s} {ev.status:<11s} {' '.join(extra)}".rstrip())
                if len(self.cache_events) > 60:
                    lines.append(f"    ... ({len(self.cache_events) - 60} more cache events)")
            else:
                lines.append("  (no cache events recorded)")
            if self.map_stats:
                lines.append("  Map Tile Stats:")
                for ms in self.map_stats:
                    w_txt = f" wall={ms['wall_ms']:.1f}ms" if ms["wall_ms"] is not None else ""
                    d_txt = f" | {ms['detail']}" if ms["detail"] else ""
                    lines.append(
                        f"    [{ms['t_ms']:7.1f} ms] provider={ms['provider']} req={ms['required']} "
                        f"cached={ms['cached']} net_dl={ms['downloaded']} missing={ms['missing']} "
                        f"net_allowed={ms['network_allowed']}{w_txt}{d_txt}"
                    )
            lines.append("")

            # --- 7. Instrumented MP4 Opens & Repeated Work ---
            lines.append(SUB_SEPARATOR)
            lines.append("7. INSTRUMENTED SOURCE MP4 OPENS & REPEATED WORK AUDIT")
            lines.append(SUB_SEPARATOR)
            lines.append(
                "  Scope: Instrumented SportCamHUD paths only (ffprobe/ffmpeg/exiftool/native C++/"
                "Python). Does NOT count OS-wide kernel handles (e.g. libmpv/QtMultimedia demuxer)."
            )
            by_file = Counter(r.filename for r in self.mp4_opens)
            if by_file:
                for fname, cnt in by_file.most_common():
                    lines.append(f"  File '{fname}': {cnt} instrumented opens")
                for r in self.mp4_opens:
                    p_str = f" parser={r.parser}" if r.parser else ""
                    d_str = f" | {r.detail}" if r.detail else ""
                    lines.append(
                        f"    [{r.t_ms:7.1f} ms] {r.filename} | site={r.site} | purpose={r.purpose}{p_str} "
                        f"[{r.thread}]{d_str}"
                    )
            else:
                lines.append("  (no instrumented MP4 opens recorded)")
            repeated = self._detect_repeated_work()
            if repeated:
                lines.append("  Repeated / Potentially Redundant Operations Detected:")
                for w in repeated:
                    lines.append(f"    * {w}")
            else:
                lines.append("  Repeated / Potentially Redundant Operations Detected: none")
            lines.append("")

            # --- 8. External Subprocesses ---
            lines.append(SUB_SEPARATOR)
            lines.append("8. EXTERNAL SUBPROCESSES & CHILD WORKERS")
            lines.append(SUB_SEPARATOR)
            if self.subprocesses:
                total_sub_ms = sum(r.wall_ms for r in self.subprocesses)
                lines.append(f"  Total spawned: {len(self.subprocesses)} (cumulative {total_sub_ms:.1f} ms)")
                for r in self.subprocesses:
                    tgt = f" target={r.target}" if r.target else ""
                    det = f" | {r.detail}" if r.detail else ""
                    lines.append(
                        f"    [{r.t_start_ms:7.1f} ms] {r.exe:<22s} {r.wall_ms:7.1f} ms  rc={r.rc}  "
                        f"purpose={r.purpose}{tgt} [{r.thread}]{det}"
                    )
            else:
                lines.append("  (no external subprocesses recorded)")
            lines.append("")

            # --- 9. Detailed Span Timeline ---
            lines.append(SUB_SEPARATOR)
            lines.append("9. DETAILED SPAN TIMELINE (CHRONOLOGICAL)")
            lines.append(SUB_SEPARATOR)
            ordered_spans = sorted(self.spans, key=lambda s: (s.t_start_ns, -s.wall_ms))
            for s in ordered_spans:
                t_rel = max(0.0, (s.t_start_ns - self.t0_ns) / 1_000_000.0)
                t_end = max(t_rel, (s.t_end_ns - self.t0_ns) / 1_000_000.0)
                ctx = "GUI_SYNC" if s.is_gui_thread else f"BG:{s.thread}"
                pid_tag = "" if s.pid == self.pid else f" pid={s.pid}"
                m_txt = _format_meta(s.meta)
                m_part = f" | {m_txt}" if m_txt else ""
                lines.append(
                    f"  [{t_rel:7.1f}..{t_end:7.1f} ms] {s.wall_ms:7.1f} ms  "
                    f"{s.category:<10s} {s.name:<34s} [{ctx}{pid_tag}]{m_part}"
                )
            lines.append("")

            # --- 10. Errors & Warnings ---
            if self.errors:
                lines.append(SUB_SEPARATOR)
                lines.append("10. ERRORS RECORDED DURING LOAD")
                lines.append(SUB_SEPARATOR)
                for t_ms, area, msg in self.errors:
                    lines.append(f"  [{t_ms:7.1f} ms] {area}: {msg}")
                lines.append("")

            # --- 11. Summary: Slowest Operations & Total Wall Time ---
            lines.append(SUB_SEPARATOR)
            lines.append("11. SUMMARY — SLOWEST OPERATIONS & TOTAL LOAD TIME")
            lines.append(SUB_SEPARATOR)
            top_spans = sorted(self.spans, key=lambda s: s.wall_ms, reverse=True)[:15]
            if top_spans:
                lines.append("  Top Slowest Individual Operations (note: parallel ops may overlap in wall time):")
                for idx, s in enumerate(top_spans, 1):
                    ctx = "GUI_SYNC" if s.is_gui_thread else f"BG:{s.thread}"
                    m_txt = _format_meta(s.meta)
                    m_part = f" | {m_txt}" if m_txt else ""
                    lines.append(
                        f"    {idx:2d}. {s.wall_ms:8.1f} ms  [{s.category:<9s}] {s.name:<34s} ({ctx}){m_part}"
                    )
            else:
                lines.append("  Top Slowest Individual Operations: none recorded")
            lines.append("")
            total_ready_ms = exp_rec.t_ms if exp_rec else (ui_rec.t_ms if ui_rec else total_session_ms)
            lines.append(
                f"  TOTAL WALL TIME (load_start -> {'export_ready' if exp_rec else ('ui_interactive' if ui_rec else 'finalize')})"
                f" : {total_ready_ms:.1f} ms ({total_ready_ms / 1000.0:.2f} s)"
            )
            if ui_rec and exp_rec:
                lines.append(
                    f"  Wall Breakdown: load_start -> ui_interactive = {ui_rec.t_ms:.1f} ms | "
                    f"load_start -> export_ready = {exp_rec.t_ms:.1f} ms | "
                    f"GUI blocking union = {gui_union_ms:.1f} ms"
                )
            lines.append(SESSION_SEPARATOR)
            return sanitize_load_log_text("\n".join(lines)) + "\n"

    def write_snapshot(self, *, status: Optional[str] = None, reason: str = "") -> Optional[Path]:
        """Write current report to ``self.log_path`` (or fallback user logs dir)."""
        if not self.log_path:
            return None
        content = self.format_report(status=status, reason=reason)
        targets = [self.log_path]
        fallback = get_user_logs_dir() / self.log_path.name
        if fallback != self.log_path:
            targets.append(fallback)
        for target in targets:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
                with open(tmp, "w", encoding="utf-8", errors="replace") as f:
                    f.write(content)
                    f.flush()
                os.replace(tmp, target)
                self.log_path = target
                self._written_once = True
                return target
            except (OSError, PermissionError):
                continue
        return None

    def finalize(self, status: str = "READY", reason: str = "") -> Optional[Path]:
        with self._lock:
            if self._finalized:
                return self.log_path
            self._status = str(status)
            self._status_reason = str(reason or "")
        written = self.write_snapshot(status=status, reason=reason)
        with self._lock:
            self._finalized = True
        return written


# ---------------------------------------------------------------------------
# Process-Wide Active Session Hooks (fast no-op when OFF)
# ---------------------------------------------------------------------------

_SESSION_LOCK = threading.Lock()
_ACTIVE_SESSION: Optional[ProjectLoadLogSession] = None
_LAST_FINALIZED_LOG_PATH: Optional[Path] = None


def is_load_logging_active() -> bool:
    """Fast check: True only while an opt-in project-load log session is open."""
    return _ACTIVE_SESSION is not None


def get_active_load_log() -> Optional[ProjectLoadLogSession]:
    return _ACTIVE_SESSION


def get_last_load_log_path() -> Optional[Path]:
    return _LAST_FINALIZED_LOG_PATH


def begin_project_load_session(
    *,
    generation: int,
    video_paths: list[str | Path],
    fit_path: str = "",
    gpx_path: str = "",
    backend: str = "N/A",
    enabled: Optional[bool] = None,
    preferred_dir: Optional[str | Path] = None,
) -> Optional[ProjectLoadLogSession]:
    """Start a new project-load log session if enabled; supersede any prior open session."""
    global _ACTIVE_SESSION, _LAST_FINALIZED_LOG_PATH

    # Always finalize an older in-flight session as SUPERSEDED when a new load starts
    old_session: Optional[ProjectLoadLogSession] = None
    with _SESSION_LOCK:
        old_session = _ACTIVE_SESSION
        _ACTIVE_SESSION = None

    if old_session is not None:
        try:
            from src import hud_profile
            hud_profile.set_session_sink(None)
        except Exception:
            pass
        old_session.record_milestone("superseded", detail=f"replaced_by_generation={generation}")
        p = old_session.finalize("SUPERSEDED", reason=f"new project load generation={generation}")
        if p is not None:
            _LAST_FINALIZED_LOG_PATH = p

    if not resolve_project_load_logging(enabled):
        return None

    first_path = video_paths[0] if video_paths else Path("project.mp4")
    reserved = reserve_project_load_log_path(first_path, preferred_dir=preferred_dir)
    if reserved is None:
        return None

    session = ProjectLoadLogSession(
        generation=generation,
        video_paths=video_paths,
        fit_path=fit_path,
        gpx_path=gpx_path,
        backend=backend,
        log_path=reserved,
    )
    with _SESSION_LOCK:
        _ACTIVE_SESSION = session
    try:
        from src import hud_profile
        hud_profile.set_session_sink(session)
    except Exception:
        pass
    print(f"[ProjectLoadLog] session started generation={generation} path={reserved}", flush=True)
    return session


def finalize_project_load_session(
    generation: Optional[int] = None,
    *,
    status: str = "READY",
    reason: str = "",
) -> Optional[Path]:
    """Finalize and detach the active load log session (if matching generation)."""
    global _ACTIVE_SESSION, _LAST_FINALIZED_LOG_PATH
    session: Optional[ProjectLoadLogSession] = None
    with _SESSION_LOCK:
        if _ACTIVE_SESSION is None:
            return None
        if generation is not None and _ACTIVE_SESSION.generation != int(generation):
            return None
        session = _ACTIVE_SESSION
        _ACTIVE_SESSION = None
    try:
        from src import hud_profile
        hud_profile.set_session_sink(None)
    except Exception:
        pass
    written = session.finalize(status=status, reason=reason)
    if written is not None:
        _LAST_FINALIZED_LOG_PATH = written
        print(f"[ProjectLoadLog] session finalized status={status} path={written}", flush=True)
    return written


def _atexit_finalize() -> None:
    if _ACTIVE_SESSION is not None:
        try:
            finalize_project_load_session(status="PARTIAL_EXIT", reason="process exited before background tasks finished")
        except Exception:
            pass


atexit.register(_atexit_finalize)


# ---------------------------------------------------------------------------
# Fast Module-Level Instrumentation Helpers (zero-cost when _ACTIVE_SESSION is None)
# ---------------------------------------------------------------------------

def record_milestone(key: str, detail: str = "", *, generation: Optional[int] = None, overwrite: bool = False, **meta: Any) -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    if generation is not None and sess.generation != int(generation):
        return
    sess.record_milestone(key, detail=detail, overwrite=overwrite, **meta)


def record_span(
    category: str,
    name: str,
    wall_ms: float,
    *,
    t_start_ns: Optional[int] = None,
    t_end_ns: Optional[int] = None,
    cpu_ms: float = 0.0,
    meta: Optional[dict[str, Any]] = None,
) -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    sess.record_span(
        category, name, wall_ms,
        t_start_ns=t_start_ns, t_end_ns=t_end_ns, cpu_ms=cpu_ms, meta=meta,
    )


@contextmanager
def load_span(category: str, name: str, **meta: Any) -> Iterator[dict[str, Any]]:
    sess = _ACTIVE_SESSION
    if sess is None:
        yield meta
        return
    t0 = time.perf_counter_ns()
    cpu0 = time.thread_time_ns()
    try:
        yield meta
    finally:
        t1 = time.perf_counter_ns()
        cpu1 = time.thread_time_ns()
        sess.record_span(
            category,
            name,
            (t1 - t0) / 1_000_000.0,
            t_start_ns=t0,
            t_end_ns=t1,
            cpu_ms=(cpu1 - cpu0) / 1_000_000.0,
            meta=meta,
        )


def record_mp4_open(path: str | Path, site: str, purpose: str, *, parser: str = "", detail: str = "") -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    sess.record_mp4_open(path, site, purpose, parser=parser, detail=detail)


def record_parser(
    area: str,
    parser: str,
    *,
    fallback_from: str = "",
    fallback_reason: str = "",
    samples: Optional[int] = None,
    detail: str = "",
) -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    sess.record_parser(
        area, parser,
        fallback_from=fallback_from, fallback_reason=fallback_reason,
        samples=samples, detail=detail,
    )


def record_cache_event(
    cache_type: str,
    status: str,
    *,
    source: str = "",
    detail: str = "",
    bytes_size: Optional[int] = None,
    wall_ms: Optional[float] = None,
) -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    sess.record_cache_event(
        cache_type, status,
        source=source, detail=detail, bytes_size=bytes_size, wall_ms=wall_ms,
    )


def record_subprocess(
    exe: str,
    purpose: str,
    wall_ms: float,
    *,
    rc: int = 0,
    target: str = "",
    detail: str = "",
    t_start_ns: Optional[int] = None,
) -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    sess.record_subprocess(
        exe, purpose, wall_ms,
        rc=rc, target=target, detail=detail, t_start_ns=t_start_ns,
    )


def record_map_stats(**kwargs: Any) -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    sess.record_map_stats(**kwargs)


def record_error(area: str, message: str) -> None:
    sess = _ACTIVE_SESSION
    if sess is None:
        return
    sess.record_error(area, message)
