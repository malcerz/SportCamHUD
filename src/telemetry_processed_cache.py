"""Versioned, data-only binary cache for processed GPMF telemetry.

The cache stores canonical samples directly as contiguous NumPy arrays (.npz)
rather than serialized Python/JSON trees. This eliminates multi-second
Python object encoding/decoding overhead while preserving exact data parity
and atomic, fail-safe disk persistence.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np


# Version 4 records the native GPMF anchor correction: caches written by the
# pre-lock-(0,0) implementation can contain 2021 timestamps for a 2026 clip.
# Invalidate those archives once so the corrected native timeline is persisted.
# Version 5 records the GPMF GPS anchor timeline projection correction:
# prevents shifting GPMF timed/vector streams forward by the initial GPS lock delay.
# Version 6 records GPMF GPSFix validation for cumulative distance (excluding fix=0 jumps and gap bridging) and autoscale range isolation.
# Version 7 (P10.51): start_dt_utc of GoPro chapter files is the chapter start (session-relative STMP).
# Version 8 (P10.53C): unified GPMF GPS fix/DOP filtering (native & Python) with GpmfGpsSeries boundary/gap metadata.
PROCESSED_CACHE_VERSION = 8
PROCESSED_CACHE_SUFFIX = ".telemetry.npz"

_SCALAR_FIELDS = (
    "speed_samples", "speed_3d_samples", "alt_samples", "track_samples", "track_3d_samples",
    "iso_samples", "exposure_samples", "temperature_samples", "slope_samples", "heading_samples",
)
_VECTOR_FIELDS = ("accelerometer_samples", "gyroscope_samples")
_FIELDS = (
    "speed_samples", "speed_3d_samples", "alt_samples", "track_samples", "track_3d_samples",
    "iso_samples", "exposure_samples", "temperature_samples", "slope_samples",
    "accelerometer_samples", "gyroscope_samples", "gps_track",
    "heading_samples", "start_dt_utc",
)


_LAZY_AUDIT_LOCK = threading.Lock()
_LAZY_AUDIT_SEEN: set[tuple[int, int]] = set()
_LAZY_MATERIALIZE_LOCK = threading.RLock()


class LazySampleList(list):
    """Array-backed lazy list of telemetry sample tuples.

    Avoids creating hundreds of thousands of Python datetime and tuple objects
    during cache load, while remaining 100% drop-in compatible with standard Python
    lists (indexing, slicing, iteration, equality, bisect, len, bool).
    """
    __slots__ = (
        "_mutated",
        "_arr", "_is_vector", "_tz_aware", "_materialized", "_audit_label"
    )

    def __init__(
        self,
        arr: np.ndarray,
        is_vector: bool = False,
        tz_aware: bool = True,
        audit_label: str = "",
    ):
        super().__init__()
        self._arr = arr
        self._is_vector = is_vector
        self._tz_aware = tz_aware
        self._materialized = False
        self._mutated = False
        self._audit_label = str(audit_label or "")

    def _audit_materialization(self) -> None:
        """Emit one opt-in provenance record before an expensive expansion."""
        from src.sc_h_env import sc_h_env

        if str(sc_h_env("LAZY_MATERIALIZATION_AUDIT", "") or "").strip().upper() not in {
            "1", "YES", "ON", "TRUE"
        }:
            return
        key = (os.getpid(), id(self))
        with _LAZY_AUDIT_LOCK:
            if key in _LAZY_AUDIT_SEEN:
                return
            _LAZY_AUDIT_SEEN.add(key)
        count = len(self._arr) if self._arr is not None else 0
        stack = "".join(traceback.format_stack(limit=18)[:-1]).rstrip()
        print(
            "[LAZY MATERIALIZE AUDIT] "
            f"label={self._audit_label or '<unlabelled>'} "
            f"count={count} vector={int(self._is_vector)}\n{stack}",
            flush=True,
        )

    def _materialize(self) -> None:
        if self._materialized:
            return
        with _LAZY_MATERIALIZE_LOCK:
            if self._materialized:
                return
            self._audit_materialization()
            if self._arr is not None and len(self._arr) > 0:
                utc = timezone.utc
                from_ts = datetime.fromtimestamp
                ts = self._arr[:, 0]
                if self._tz_aware:
                    dts = [from_ts(t, tz=utc) for t in ts]
                else:
                    dts = [from_ts(t, tz=utc).replace(tzinfo=None) for t in ts]

                if self._is_vector:
                    # arr is [ts, x, y, z]
                    xyz = list(zip(self._arr[:, 1], self._arr[:, 2], self._arr[:, 3]))
                    super().extend(zip(dts, xyz))
                elif self._arr.ndim == 2 and self._arr.shape[1] == 3:
                    # gps track [ts, lat, lon]
                    super().extend(zip(dts, self._arr[:, 1], self._arr[:, 2]))
                elif self._arr.ndim == 2 and self._arr.shape[1] >= 2:
                    # scalar [ts, val]
                    isnan = math.isnan
                    vals = [None if isnan(v) else v for v in self._arr[:, 1]]
                    super().extend(zip(dts, vals))
            self._materialized = True

    def __len__(self) -> int:
        if not self._materialized:
            return len(self._arr) if self._arr is not None else 0
        return super().__len__()

    def __bool__(self) -> bool:
        return len(self) != 0

    def __getitem__(self, item: Any) -> Any:
        if (
            not self._materialized
            and self._arr is not None
            and isinstance(item, (int, np.integer))
        ):
            n = len(self._arr)
            idx = int(item)
            if idx < 0:
                idx += n
            if idx < 0 or idx >= n:
                raise IndexError("list index out of range")
            row = self._arr[idx]
            dt = datetime.fromtimestamp(float(row[0]), tz=timezone.utc)
            if not self._tz_aware:
                dt = dt.replace(tzinfo=None)
            if self._is_vector:
                return (dt, (float(row[1]), float(row[2]), float(row[3])))
            if self._arr.ndim == 2 and self._arr.shape[1] == 3:
                return (dt, float(row[1]), float(row[2]))
            v = float(row[1])
            return (dt, None if math.isnan(v) else v)
        self._materialize()
        return super().__getitem__(item)

    def __iter__(self) -> Any:
        self._materialize()
        return super().__iter__()

    def __reduce_ex__(self, protocol: int) -> Any:
        """Serialize without invoking the list-subclass reconstruction path.

        CPython's default reduction for ``list`` subclasses restores list items
        before slot state.  That ordering calls our ``extend`` while the lazy
        fields do not exist yet.  Keep an unmaterialized instance array-backed;
        once materialized, the list contents are authoritative and the stale
        backing array is deliberately omitted.
        """
        del protocol  # The reconstruction contract is protocol-independent.
        if self._materialized and self._mutated:
            items = tuple(list.__iter__(self))
            arr = None
        else:
            items = None
            arr = self._arr
        return (
            _rebuild_lazy_sample_list,
            (arr, self._is_vector, self._tz_aware, items),
        )

    def __reduce__(self) -> Any:
        return self.__reduce_ex__(4)

    def extend(self, iterable: Any) -> None:
        if (
            not self._materialized
            and isinstance(iterable, LazySampleList)
            and not iterable._materialized
            and self._arr is not None
            and iterable._arr is not None
        ):
            self._arr = np.concatenate([self._arr, iterable._arr], axis=0)
            return
        self._materialize()
        self._mutated = True
        super().extend(iterable)

    def append(self, item: Any) -> None:
        self._materialize()
        self._mutated = True
        super().append(item)

    def insert(self, index: int, item: Any) -> None:
        self._materialize()
        self._mutated = True
        super().insert(index, item)

    def __setitem__(self, item: Any, value: Any) -> None:
        self._materialize()
        self._mutated = True
        super().__setitem__(item, value)

    def __delitem__(self, item: Any) -> None:
        self._materialize()
        self._mutated = True
        super().__delitem__(item)

    def clear(self) -> None:
        self._materialize()
        self._mutated = True
        super().clear()

    def pop(self, index: int = -1) -> Any:
        self._materialize()
        self._mutated = True
        return super().pop(index)

    def remove(self, value: Any) -> None:
        self._materialize()
        self._mutated = True
        super().remove(value)

    def __iadd__(self, iterable: Any) -> "LazySampleList":
        self.extend(iterable)
        return self

    def __imul__(self, count: int) -> "LazySampleList":
        self._materialize()
        list.__imul__(self, count)
        return self

    def reverse(self) -> None:
        self._materialize()
        self._mutated = True
        super().reverse()

    def sort(self, *args: Any, **kwargs: Any) -> None:
        if not self._materialized and self._arr is not None:
            key = kwargs.get("key")
            reverse = kwargs.get("reverse", False)
            if not args and key is None:
                order = np.argsort(self._arr[:, 0])
                if reverse:
                    order = order[::-1]
                self._arr = self._arr[order]
                return
        self._materialize()
        self._mutated = True
        super().sort(*args, **kwargs)

    def sort_by_timestamp(self) -> None:
        """Sort the backing series by timestamp without expanding Python tuples."""
        if not self._materialized and self._arr is not None:
            if len(self._arr) > 1:
                self._arr = self._arr[np.argsort(self._arr[:, 0], kind="stable")]
            return
        list.sort(self, key=lambda sample: sample[0])

    def __eq__(self, other: Any) -> bool:
        self._materialize()
        return super().__eq__(other)

    def __repr__(self) -> str:
        if self._materialized:
            return super().__repr__()
        return f"<LazySampleList unmaterialized count={len(self._arr) if self._arr is not None else 0}>"

    def __str__(self) -> str:
        return self.__repr__()


def _rebuild_lazy_sample_list(
    arr: np.ndarray | None,
    is_vector: bool,
    tz_aware: bool,
    items: tuple[Any, ...] | None,
) -> LazySampleList:
    """Rebuild a fully initialized lazy list before restoring list contents."""
    result = LazySampleList(arr, is_vector=is_vector, tz_aware=tz_aware)
    if items is not None:
        list.extend(result, items)
        result._materialized = True
    return result


def processed_cache_path(source_path: Path) -> Path:
    from src.telemetry_cache_manager import get_telemetry_npz_path
    return get_telemetry_npz_path(source_path)


def _dt_to_ts(dt: datetime) -> float:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).timestamp()
    return dt.timestamp()


def _contract(source_path: Path) -> dict[str, Any]:
    stat = source_path.stat()
    return {
        "version": PROCESSED_CACHE_VERSION,
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
    }


def _encode(value: Any) -> Any:
    """Legacy helper preserved for backward compatibility with external scripts."""
    if isinstance(value, datetime):
        return {"__datetime__": value.isoformat()}
    if isinstance(value, (tuple, list)):
        return [_encode(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _encode(item) for key, item in value.items()}
    return value


def _decode(value: Any) -> Any:
    """Legacy helper preserved for backward compatibility with external scripts."""
    if isinstance(value, dict):
        if set(value) == {"__datetime__"}:
            return datetime.fromisoformat(value["__datetime__"])
        return {key: _decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode(item) for item in value]
    return value


def write_processed_cache(
    source_path: Path, telemetry: Any, *, return_processed: bool = False
) -> Path | dict[str, Any]:
    """Write processed telemetry cache atomically as NumPy binary archive (.npz).

    When ``return_processed=True``, returns the in-memory processed cache dict
    directly from the arrays that were just written, avoiding an immediate
    redundant disk read of the same ``telemetry.npz`` file.
    """
    stat = source_path.stat()
    path = processed_cache_path(source_path)

    tz_aware = {}
    arrays = {}

    start_dt = getattr(telemetry, "start_dt_utc", None)
    start_dt_str = start_dt.isoformat() if isinstance(start_dt, datetime) else None

    # 1. Scalar streams (shape: [N, 2] -> [timestamp, value])
    for f in _SCALAR_FIELDS:
        arr = getattr(telemetry, f"{f[:f.rfind('_')]}_array" if "_" in f else f"{f}_array", None)
        if isinstance(arr, np.ndarray) and arr.ndim == 2 and arr.shape[1] == 2:
            arrays[f] = arr
            tz_aware[f] = getattr(telemetry, "_tz_aware", {}).get(f, True)
            continue

        samples = getattr(telemetry, f, None) or []
        if not samples:
            arrays[f] = np.zeros((0, 2), dtype=np.float64)
            continue
        backing = getattr(samples, "_arr", None)
        if (
            backing is not None
            and not getattr(samples, "_mutated", False)
            and getattr(backing, "ndim", 0) == 2
            and backing.shape[1] == 2
        ):
            arrays[f] = np.asarray(backing, dtype=np.float64)
            tz_aware[f] = bool(getattr(samples, "_tz_aware", True))
            continue
        tz_aware[f] = (samples[0][0].tzinfo is not None)
        n = len(samples)
        arr = np.empty((n, 2), dtype=np.float64)
        arr[:, 0] = [_dt_to_ts(s[0]) for s in samples]
        arr[:, 1] = [np.nan if s[1] is None else float(s[1]) for s in samples]
        arrays[f] = arr

    # 2. GPS Track (shape: [N, 3] -> [timestamp, lat, lon])
    arr_gps = getattr(telemetry, "gps_array", None)
    if isinstance(arr_gps, np.ndarray) and arr_gps.ndim == 2 and arr_gps.shape[1] == 3:
        arrays["gps_track"] = arr_gps
        tz_aware["gps_track"] = getattr(telemetry, "_tz_aware", {}).get("gps_track", True)
    else:
        gps = getattr(telemetry, "gps_track", None) or []
        if gps:
            backing_gps = getattr(gps, "_arr", None)
            if (
                backing_gps is not None
                and not getattr(gps, "_mutated", False)
                and getattr(backing_gps, "ndim", 0) == 2
                and backing_gps.shape[1] == 3
            ):
                arrays["gps_track"] = np.asarray(backing_gps, dtype=np.float64)
                tz_aware["gps_track"] = bool(getattr(gps, "_tz_aware", True))
            else:
                tz_aware["gps_track"] = (gps[0][0].tzinfo is not None)
                n = len(gps)
                arr = np.empty((n, 3), dtype=np.float64)
                arr[:, 0] = [_dt_to_ts(s[0]) for s in gps]
                arr[:, 1] = [float(s[1]) for s in gps]
                arr[:, 2] = [float(s[2]) for s in gps]
                arrays["gps_track"] = arr
        else:
            arrays["gps_track"] = np.zeros((0, 3), dtype=np.float64)

    # 3. Vector streams: accel, gyro (shape: [N, 4] -> [timestamp, x, y, z])
    for vf in _VECTOR_FIELDS:
        arr_vec = getattr(telemetry, f"{vf[:vf.rfind('_')]}_array" if "_" in vf else f"{vf}_array", None)
        if isinstance(arr_vec, np.ndarray) and arr_vec.ndim == 2 and arr_vec.shape[1] == 4:
            arrays[vf] = arr_vec
            tz_aware[vf] = getattr(telemetry, "_tz_aware", {}).get(vf, True)
            continue

        samples = getattr(telemetry, vf, None) or []
        if samples:
            if hasattr(samples, "_arr") and samples._arr is not None:
                arrays[vf] = samples._arr
                tz_aware[vf] = getattr(samples, "_tz_aware", True)
                continue
            tz_aware[vf] = (samples[0][0].tzinfo is not None)
            n = len(samples)
            arr = np.empty((n, 4), dtype=np.float64)
            arr[:, 0] = [_dt_to_ts(s[0]) for s in samples]
            arr[:, 1:] = [s[1] for s in samples]
            arrays[vf] = arr
        else:
            arrays[vf] = np.zeros((0, 4), dtype=np.float64)

    gps_series_meta: dict[str, Any] = {}
    for gfield in ("speed_samples", "speed_3d_samples", "alt_samples", "track_samples", "track_3d_samples", "gps_track"):
        stream = getattr(telemetry, gfield, None)
        if stream is not None and (
            hasattr(stream, "zero_before_first")
            or hasattr(stream, "missing_in_gaps")
            or hasattr(stream, "segment_start_indices")
            or hasattr(stream, "trailing_no_fix_after")
        ):
            t_after = getattr(stream, "trailing_no_fix_after", None)
            gps_series_meta[gfield] = {
                "zero_before_first": bool(getattr(stream, "zero_before_first", False)),
                "missing_in_gaps": bool(getattr(stream, "missing_in_gaps", False)),
                "segment_start_indices": [int(i) for i in (getattr(stream, "segment_start_indices", ()) or ())],
                "trailing_no_fix_after": t_after.isoformat() if isinstance(t_after, datetime) else None,
            }

    meta = {
        "version": PROCESSED_CACHE_VERSION,
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
        "start_dt_utc": start_dt_str,
        "tz_aware": tz_aware,
        "gps_series_meta": gps_series_meta,
        "gps_quality": getattr(telemetry, "gps_quality", None),
    }
    meta_json = json.dumps(meta, separators=(",", ":")).encode("utf-8")
    arrays["__meta__"] = np.frombuffer(meta_json, dtype=np.uint8)

    # Atomic write to temporary file with flush & fsync before replacement
    from src.project_load_log import is_load_logging_active, load_span, record_cache_event
    _t_write_start = time.perf_counter()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.stem}_{os.getpid()}_{time.time_ns()}.tmp.npz")
    try:
        with load_span("Cache", "processed_cache.write_npz", file=source_path.name):
            with open(temp_path, "wb") as f:
                np.savez(f, **arrays)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass

    from src.telemetry_cache_manager import update_source_metadata, log_cache_event
    _written_bytes = None
    try:
        _written_bytes = path.stat().st_size
        update_source_metadata(source_path, "telemetry_npz", _written_bytes)
    except Exception:
        pass
    log_cache_event(source_path, "STORED", path)
    if is_load_logging_active():
        record_cache_event(
            "telemetry_npz", "WRITE",
            source=str(source_path),
            bytes_size=_written_bytes,
            wall_ms=(time.perf_counter() - _t_write_start) * 1000.0,
        )

    arr_t = arrays.get("temperature_samples")
    if arr_t is not None and len(arr_t) > 0:
        print(f"[TMPC Cache] write_count={len(arr_t)}", flush=True)

    if return_processed:
        mem_arrays = {k: v for k, v in arrays.items() if k != "__meta__"}
        built = _build_processed_cache_dict(source_path, mem_arrays, meta)
        if built is not None:
            return built
    return path


def read_processed_cache_arrays(
    source_path: Path
) -> tuple[dict[str, np.ndarray], dict[str, Any]] | tuple[None, None]:
    """Fast-path reader returning raw NumPy arrays and metadata dictionary directly.

    Eliminates intermediate Python object tree creation for maximum warm-load speed.
    """
    from src.project_load_log import is_load_logging_active, load_span, record_cache_event
    _active = is_load_logging_active()
    _t0 = time.perf_counter()
    path = processed_cache_path(source_path)
    if not path.exists():
        if _active:
            record_cache_event("telemetry_npz", "MISS", source=str(source_path), detail="file_missing")
        return None, None

    try:
        stat = source_path.stat()
        with load_span("Cache", "processed_cache.read_npz", file=source_path.name):
            with np.load(path) as npz:
                if "__meta__" not in npz:
                    if _active:
                        record_cache_event("telemetry_npz", "INVALIDATED", source=str(source_path), detail="missing_meta")
                    return None, None
                meta_json = npz["__meta__"].tobytes().decode("utf-8")
                meta = json.loads(meta_json)
                if (
                    meta.get("version") != PROCESSED_CACHE_VERSION
                    or meta.get("source_size") != stat.st_size
                    or meta.get("source_mtime_ns") != stat.st_mtime_ns
                ):
                    if _active:
                        record_cache_event(
                            "telemetry_npz", "INVALIDATED",
                            source=str(source_path),
                            detail=f"version={meta.get('version')}!={PROCESSED_CACHE_VERSION}_or_fingerprint_changed",
                        )
                    return None, None
                arrays = {k: npz[k] for k in npz.files if k != "__meta__"}
                arr_t = arrays.get("temperature_samples")
                if arr_t is not None and len(arr_t) > 0:
                    print(f"[TMPC Cache] read_count={len(arr_t)}", flush=True)
                from src.telemetry_cache_manager import log_cache_event
                log_cache_event(source_path, "HIT", path)
                if _active:
                    try:
                        csize = path.stat().st_size
                    except OSError:
                        csize = None
                    record_cache_event(
                        "telemetry_npz", "HIT",
                        source=str(source_path),
                        bytes_size=csize,
                        wall_ms=(time.perf_counter() - _t0) * 1000.0,
                    )
                return arrays, meta
    except Exception as exc:
        if _active:
            record_cache_event("telemetry_npz", "INVALIDATED", source=str(source_path), detail=f"read_error:{type(exc).__name__}")
        return None, None


def _build_processed_cache_dict(
    source_path: Path,
    arrays: dict[str, np.ndarray],
    meta: dict[str, Any],
) -> dict[str, Any] | None:
    """Build canonical lazy-backed processed telemetry dict from arrays + metadata."""
    try:
        tz_aware = meta.get("tz_aware", {})
        utc = timezone.utc
        from_ts = datetime.fromtimestamp

        result: dict[str, Any] = {}

        # 1. start_dt_utc
        s_dt = meta.get("start_dt_utc")
        if s_dt:
            parsed_s_dt = datetime.fromisoformat(s_dt)
            # Sanity check: if cached start_dt_utc is before 2022 (e.g. uncalibrated camera clock before GPS lock),
            # resolve the true clip timestamp
            if parsed_s_dt.year < 2022:
                try:
                    from src.multifile import resolve_clip_timestamp
                    res = resolve_clip_timestamp(source_path)
                    if res.absolute_start_dt is not None:
                        parsed_s_dt = res.absolute_start_dt.replace(tzinfo=utc) if res.absolute_start_dt.tzinfo is None else res.absolute_start_dt
                except Exception:
                    pass
            result["start_dt_utc"] = parsed_s_dt
        else:
            result["start_dt_utc"] = None

        # 2. Scalar streams (array-backed LazySampleList / GpmfGpsSeries — zero upfront tuple expansion)
        gps_series_meta = meta.get("gps_series_meta") or {}
        from src.telemetry_resolver import GpmfGpsSeries

        def _maybe_wrap_gps(fname: str, arr_or_items: Any, aware: bool = True):
            gmeta = gps_series_meta.get(fname)
            if not isinstance(gmeta, dict):
                if isinstance(arr_or_items, np.ndarray):
                    if len(arr_or_items) == 0:
                        return []
                    return LazySampleList(arr_or_items, is_vector=False, tz_aware=aware, audit_label=fname)
                return arr_or_items
            t_raw = gmeta.get("trailing_no_fix_after")
            t_dt = datetime.fromisoformat(t_raw) if isinstance(t_raw, str) and t_raw else None
            src_start = None
            if isinstance(arr_or_items, np.ndarray) and len(arr_or_items) > 0:
                src_start = from_ts(float(arr_or_items[0, 0]), tz=utc)
                if not aware:
                    src_start = src_start.replace(tzinfo=None)
            elif not isinstance(arr_or_items, np.ndarray) and arr_or_items:
                src_start = arr_or_items[0][0]
            return GpmfGpsSeries(
                arr_or_items,
                source_start=src_start,
                zero_before_first=bool(gmeta.get("zero_before_first", False)),
                segment_start_indices=tuple(int(i) for i in (gmeta.get("segment_start_indices") or ())),
                missing_in_gaps=bool(gmeta.get("missing_in_gaps", False)),
                trailing_no_fix_after=t_dt,
                tz_aware=aware,
                audit_label=fname,
            )

        for f in _SCALAR_FIELDS:
            arr = arrays.get(f)
            aware = bool(tz_aware.get(f, True))
            if arr is None or len(arr) == 0:
                result[f] = _maybe_wrap_gps(f, [], aware=aware)
                continue
            result[f] = _maybe_wrap_gps(f, arr, aware=aware)

        # 3. GPS Track
        arr_gps = arrays.get("gps_track")
        aware_gps = bool(tz_aware.get("gps_track", True))
        if arr_gps is None or len(arr_gps) == 0:
            result["gps_track"] = _maybe_wrap_gps("gps_track", [], aware=aware_gps)
        else:
            result["gps_track"] = _maybe_wrap_gps("gps_track", arr_gps, aware=aware_gps)
        if meta.get("gps_quality") is not None:
            result["gps_quality"] = meta["gps_quality"]

        # 4. Vector streams (accel, gyro): array-backed LazySampleList
        for vf in _VECTOR_FIELDS:
            arr = arrays.get(vf)
            if arr is None or len(arr) == 0:
                result[vf] = []
            else:
                aware = tz_aware.get(vf, True)
                result[vf] = LazySampleList(arr, is_vector=True, tz_aware=aware)

        # Attach raw arrays and metadata for direct zero-copy apply
        result["_arrays"] = arrays
        result["_meta"] = meta
        result["_cache_suffix"] = PROCESSED_CACHE_SUFFIX
        result["_cache_path"] = str(processed_cache_path(source_path))
        return result
    except Exception:
        return None


def read_processed_cache(source_path: Path) -> dict[str, Any] | None:
    """Read processed telemetry cache from binary archive (.npz).

    Returns a dict with canonical telemetry streams on cache hit, or None on miss/invalidation.
    High-frequency streams (ACCL, GYRO) use LazySampleList to avoid upfront object creation.
    """
    arrays, meta = read_processed_cache_arrays(source_path)
    if arrays is None or meta is None:
        return None
    return _build_processed_cache_dict(source_path, arrays, meta)


def apply_processed_cache_arrays(
    telemetry: Any, arrays: dict[str, np.ndarray], meta: dict[str, Any]
) -> None:
    """Directly populate TelemetryDataManager from raw NumPy arrays and metadata."""
    tz_aware = meta.get("tz_aware", {})
    s_dt = meta.get("start_dt_utc")
    telemetry.start_dt_utc = datetime.fromisoformat(s_dt) if s_dt else None

    # Scalar streams & GPS
    utc = timezone.utc
    from_ts = datetime.fromtimestamp
    isnan = math.isnan
    gps_series_meta = meta.get("gps_series_meta") or {}
    from src.telemetry_resolver import GpmfGpsSeries

    def _maybe_wrap_gps_apply(fname: str, arr_or_items: Any, aware: bool = True):
        gmeta = gps_series_meta.get(fname)
        if not isinstance(gmeta, dict):
            if isinstance(arr_or_items, np.ndarray):
                if len(arr_or_items) == 0:
                    return []
                return LazySampleList(arr_or_items, is_vector=False, tz_aware=aware, audit_label=fname)
            return arr_or_items
        t_raw = gmeta.get("trailing_no_fix_after")
        t_dt = datetime.fromisoformat(t_raw) if isinstance(t_raw, str) and t_raw else None
        src_start = None
        if isinstance(arr_or_items, np.ndarray) and len(arr_or_items) > 0:
            src_start = from_ts(float(arr_or_items[0, 0]), tz=utc)
            if not aware:
                src_start = src_start.replace(tzinfo=None)
        elif not isinstance(arr_or_items, np.ndarray) and arr_or_items:
            src_start = arr_or_items[0][0]
        return GpmfGpsSeries(
            arr_or_items,
            source_start=src_start,
            zero_before_first=bool(gmeta.get("zero_before_first", False)),
            segment_start_indices=tuple(int(i) for i in (gmeta.get("segment_start_indices") or ())),
            missing_in_gaps=bool(gmeta.get("missing_in_gaps", False)),
            trailing_no_fix_after=t_dt,
            tz_aware=aware,
            audit_label=fname,
        )

    for f in _SCALAR_FIELDS:
        arr = arrays.get(f)
        setattr(telemetry, f"{f[:f.rfind('_')]}_array" if "_" in f else f"{f}_array", arr)
        aware = bool(tz_aware.get(f, True))
        if arr is None or len(arr) == 0:
            setattr(telemetry, f, _maybe_wrap_gps_apply(f, [], aware=aware))
            continue
        setattr(telemetry, f, _maybe_wrap_gps_apply(f, arr, aware=aware))

    arr_gps = arrays.get("gps_track")
    telemetry.gps_array = arr_gps
    aware_gps = bool(tz_aware.get("gps_track", True))
    if arr_gps is None or len(arr_gps) == 0:
        telemetry.gps_track = _maybe_wrap_gps_apply("gps_track", [], aware=aware_gps)
    else:
        telemetry.gps_track = _maybe_wrap_gps_apply("gps_track", arr_gps, aware=aware_gps)
    if meta.get("gps_quality") is not None:
        telemetry.gps_quality = meta["gps_quality"]

    # Vector streams: ACCL & GYRO
    arr_accl = arrays.get("accelerometer_samples")
    telemetry.accelerometer_array = arr_accl
    aware_accl = tz_aware.get("accelerometer_samples", True)
    telemetry.accelerometer_samples = LazySampleList(
        arr_accl, is_vector=True, tz_aware=aware_accl,
        audit_label="accelerometer_samples",
    ) if arr_accl is not None else []
    if hasattr(telemetry, "_set_vector_series_from_array"):
        telemetry._set_vector_series_from_array(arr_accl, "accel", tz_aware=aware_accl)
    elif hasattr(telemetry, "_set_vector_series"):
        telemetry._set_vector_series(telemetry.accelerometer_samples, "accel")

    arr_gyro = arrays.get("gyroscope_samples")
    telemetry.gyroscope_array = arr_gyro
    aware_gyro = tz_aware.get("gyroscope_samples", True)
    telemetry.gyroscope_samples = LazySampleList(
        arr_gyro, is_vector=True, tz_aware=aware_gyro,
        audit_label="gyroscope_samples",
    ) if arr_gyro is not None else []
    if hasattr(telemetry, "_set_vector_series_from_array"):
        telemetry._set_vector_series_from_array(arr_gyro, "gyro", tz_aware=aware_gyro)
    elif hasattr(telemetry, "_set_vector_series"):
        telemetry._set_vector_series(telemetry.gyroscope_samples, "gyro")

    t_samples = getattr(telemetry, "temperature_samples", None) or []
    if t_samples:
        print(f"[TMPC Telemetry] temperature_samples={len(t_samples)}", flush=True)


def apply_processed_cache(telemetry: Any, fields: dict[str, Any]) -> None:
    """Apply cached telemetry fields onto a TelemetryDataManager instance."""
    # Fast path: if raw arrays are attached, use direct array materialization
    arrays = fields.get("_arrays")
    meta = fields.get("_meta")
    if arrays is not None and meta is not None:
        apply_processed_cache_arrays(telemetry, arrays, meta)
        return

    def _ensure_tuple_samples(value: Any) -> Any:
        if not isinstance(value, list):
            return value or []
        if not value:
            return []
        if isinstance(value[0], tuple):
            return value
        # Fallback for nested lists from legacy or mock callers
        restored = []
        for item in value:
            if isinstance(item, list):
                item = list(item)
                if len(item) >= 2 and isinstance(item[1], list):
                    item[1] = tuple(item[1])
                restored.append(tuple(item))
            else:
                restored.append(item)
        return restored

    for field in _FIELDS:
        if field == "start_dt_utc":
            setattr(telemetry, field, fields.get(field))
        else:
            raw_val = fields.get(field)
            setattr(telemetry, field, _ensure_tuple_samples(raw_val))

    if getattr(telemetry, "accelerometer_samples", None):
        if hasattr(telemetry, "_set_vector_series"):
            telemetry._set_vector_series(telemetry.accelerometer_samples, "accel")
    if getattr(telemetry, "gyroscope_samples", None):
        if hasattr(telemetry, "_set_vector_series"):
            telemetry._set_vector_series(telemetry.gyroscope_samples, "gyro")

    t_samples = getattr(telemetry, "temperature_samples", None) or []
    if t_samples:
        print(f"[TMPC Telemetry] temperature_samples={len(t_samples)}", flush=True)
