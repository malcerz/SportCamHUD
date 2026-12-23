"""Unified, thread-safe in-memory container probe cache (P10.61E1).

Consolidates repeated ``ffprobe`` invocations during project loading (stream
info, resolution, HDR color classification, container rotation, multifile
video info, camera telemetry detection, GPMF stream index, creation_time) into
a single ``ffprobe -v error -show_format -show_streams -of json`` probe per
``(normalized_path, size, mtime_ns)`` with concurrent in-flight deduplication.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Optional

_REAL_SUBPROCESS_RUN = subprocess.run
_MAX_CACHE_ENTRIES = 256

_LOCK = threading.Lock()
_CACHE: "OrderedDict[tuple[str, int, int], dict[str, Any]]" = OrderedDict()


class _InFlightProbe:
    __slots__ = ("event", "data", "error")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.data: Optional[dict[str, Any]] = None
        self.error: Optional[BaseException] = None


_IN_FLIGHT: dict[tuple[str, int, int], _InFlightProbe] = {}


class MediaProbeError(RuntimeError):
    """Raised when the unified ffprobe invocation fails."""

    def __init__(self, message: str, *, returncode: int = 1, stderr: str = "") -> None:
        super().__init__(message)
        self.returncode = int(returncode)
        self.stderr = str(stderr or "")


def is_unpatched_subprocess(subproc_module: Any) -> bool:
    """True when ``subproc_module.run`` is still the real ``subprocess.run``."""
    return getattr(subproc_module, "run", None) is _REAL_SUBPROCESS_RUN


def clear_media_probe_cache() -> None:
    """Clear all cached ffprobe container results (for tests or manual refresh)."""
    with _LOCK:
        _CACHE.clear()


def _resolve_ffprobe_bin(ffprobe_or_ffmpeg: Optional[str]) -> str:
    name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    if ffprobe_or_ffmpeg:
        raw = str(ffprobe_or_ffmpeg)
        low = Path(raw).name.lower()
        if low in ("ffmpeg", "ffmpeg.exe"):
            cand = Path(raw).with_name(name)
            if cand.exists():
                return str(cand)
            return name
        return raw
    try:
        from src.video_helpers import find_executable
        found = find_executable("ffprobe")
        if found:
            return str(found)
    except Exception:
        pass
    return name


def _cache_key(path: str | Path) -> Optional[tuple[str, int, int]]:
    try:
        p = Path(path)
        st = p.stat()
        if not p.is_file():
            return None
        norm = os.path.normcase(os.path.abspath(str(p)))
        return (norm, int(st.st_size), int(st.st_mtime_ns))
    except OSError:
        return None


def probe_media_container(
    path: str | Path,
    ffprobe_exe: Optional[str] = None,
    *,
    timeout: Optional[float] = 30.0,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return full ``ffprobe -show_format -show_streams -of json`` data for *path*.

    Cached by ``(normalized_abs_path, size, mtime_ns)`` with in-flight
    deduplication across threads so concurrent callers during project loading
    share a single ``ffprobe`` subprocess per clip.
    """
    from src.project_load_log import (
        is_load_logging_active,
        load_span,
        record_cache_event,
        record_mp4_open,
        record_subprocess,
    )

    key = _cache_key(path)
    active = is_load_logging_active()
    inflight: Optional[_InFlightProbe] = None
    is_owner = False

    if key is not None:
        with _LOCK:
            if not force_refresh and key in _CACHE:
                _CACHE.move_to_end(key)
                data = _CACHE[key]
                if active:
                    record_cache_event("media_probe", "HIT", source=str(path), detail="memory")
                return data
            existing = _IN_FLIGHT.get(key)
            if existing is not None:
                inflight = existing
            else:
                inflight = _InFlightProbe()
                _IN_FLIGHT[key] = inflight
                is_owner = True

        if not is_owner and inflight is not None:
            inflight.event.wait(timeout=(timeout + 5.0) if timeout is not None else None)
            if inflight.error is not None:
                raise inflight.error
            if inflight.data is not None:
                if active:
                    record_cache_event("media_probe", "HIT", source=str(path), detail="inflight_dedup")
                return inflight.data
            # Fallback if waiter woke without data
            return probe_media_container(path, ffprobe_exe, timeout=timeout, force_refresh=force_refresh)

    ffprobe_bin = _resolve_ffprobe_bin(ffprobe_exe)
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        str(path),
    ]

    try:
        if active:
            record_cache_event("media_probe", "MISS", source=str(path))
            record_mp4_open(
                path,
                "media_probe_cache.probe_media_container",
                "unified_container_probe",
                parser="ffprobe",
            )
        t0_ns = time.perf_counter_ns()
        rc = 0
        try:
            with load_span("MP4", "media_probe.ffprobe", file=Path(str(path)).name):
                proc = _REAL_SUBPROCESS_RUN(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            rc = proc.returncode
        except Exception as exc:
            rc = 1
            err = MediaProbeError(f"ffprobe failed: {type(exc).__name__}: {exc}", returncode=1)
            if active:
                record_subprocess(
                    ffprobe_bin,
                    "unified_media_probe",
                    (time.perf_counter_ns() - t0_ns) / 1_000_000.0,
                    rc=rc,
                    target=str(path),
                    t_start_ns=t0_ns,
                )
            raise err from exc

        wall_ms = (time.perf_counter_ns() - t0_ns) / 1_000_000.0
        if active:
            record_subprocess(
                ffprobe_bin,
                "unified_media_probe",
                wall_ms,
                rc=rc,
                target=str(path),
                t_start_ns=t0_ns,
            )
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout or "").strip()
            raise MediaProbeError(
                msg or f"ffprobe exited with code {proc.returncode}",
                returncode=proc.returncode,
                stderr=proc.stderr or "",
            )
        try:
            data = json.loads(proc.stdout or "{}")
        except Exception as exc:
            raise MediaProbeError(f"ffprobe invalid JSON: {exc}", returncode=0) from exc

        if not isinstance(data, dict):
            data = {}

        if key is not None:
            with _LOCK:
                _CACHE[key] = data
                _CACHE.move_to_end(key)
                while len(_CACHE) > _MAX_CACHE_ENTRIES:
                    _CACHE.popitem(last=False)
                if inflight is not None:
                    inflight.data = data
                    _IN_FLIGHT.pop(key, None)
                    inflight.event.set()
            if active:
                record_cache_event("media_probe", "WRITE", source=str(path), wall_ms=wall_ms)
        return data
    except BaseException as exc:
        if key is not None and is_owner and inflight is not None:
            with _LOCK:
                inflight.error = exc
                _IN_FLIGHT.pop(key, None)
                inflight.event.set()
        raise


def get_video_stream(data: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Return the first video stream dict from unified ffprobe JSON."""
    for s in data.get("streams") or ():
        if str(s.get("codec_type", "")).lower() == "video":
            return s
    return None


def extract_stream_info_view(data: dict[str, Any]) -> dict[str, Any]:
    """Return ``{'streams': [v0], 'format': ...}`` matching ``ffprobe_stream_info``."""
    v0 = get_video_stream(data)
    return {
        "streams": [v0] if v0 is not None else [],
        "format": data.get("format") or {},
    }


def extract_container_rotation(data: dict[str, Any]) -> int:
    """Extract container rotation matching ``telemetry_extract.get_container_rotation``."""
    v0 = get_video_stream(data)
    if not v0:
        return 0
    rotate_tag = (v0.get("tags") or {}).get("rotate", None)
    if rotate_tag is not None:
        return int(float(str(rotate_tag))) % 360
    for sd in v0.get("side_data_list") or ():
        rot = sd.get("rotation", None)
        if rot is not None:
            r_val = int(round(float(str(rot))))
            return 270 if r_val == -270 else (-r_val) % 360
    return 0


def extract_gpmf_stream_index(data: dict[str, Any]) -> Optional[int]:
    """Extract GPMF stream index matching ``telemetry_gpmf_new.find_gpmf_stream_index``."""
    fallback_index = None
    for stream in data.get("streams") or ():
        codec_name = str(stream.get("codec_name", "")).lower()
        codec_tag = str(stream.get("codec_tag_string", "")).lower()
        handler = str((stream.get("tags") or {}).get("handler_name", "")).lower()
        if any(x in codec_name for x in ("gpmd", "gpmf")) or any(x in codec_tag for x in ("gpmd", "gpmf")):
            return int(stream.get("index", 0))
        if str(stream.get("codec_type", "")).lower() == "data" and "gopro" in handler and "met" in handler:
            if fallback_index is None:
                fallback_index = int(stream.get("index", 0))
    return fallback_index
