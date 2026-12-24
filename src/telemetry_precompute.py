"""ETAP 5N — precomputed telemetry frame cache.

``AMD_TELEMETRY_MODE=PRECOMPUTED`` precomputes, once per export, every per-frame
telemetry value that depends only on the frame timeline and the export
configuration (FIT/GPMF/GPX samples, layout dependency plan).  The render hot
path then becomes a cache lookup instead of re-running interpolation, the FIT
resolver, GPMF interpolation and per-frame dict construction.

The cache is built with the exact same interpolation / resolver functions used
by the reference path (``src.indicators.frame_data.prepare_overlay_frame_data``),
so values are value/type identical by construction; an explicit all-frames
value gate asserts zero mismatches.
"""
from __future__ import annotations

import sys
import math
import time
from datetime import timezone
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Optional
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from src.indicators.registry import HARDCODED_KEYS
from src.local_time import to_local
from src.indicators.chart_builder import clip_chart_data_for_target
from src.telemetry_heading import normalize_heading
from src.telemetry_resolver import resolve_distance_samples, resolve_current_presentation


# Sensible default units for known FIT field names (identical to the reference
# path in src/indicators/frame_data.py).
FIT_UNIT_HINTS: dict[str, str] = {
    "speed": "km/h", "enhanced_speed": "km/h", "ground_speed": "km/h",
    "distance": "km", "altitude": "m", "enhanced_altitude": "m",
    "heart_rate": "BPM", "cadence": "rpm", "power": "W",
    "temperature": "\u00b0C", "torque_effectiveness": "%",
    "vertical_oscillation": "mm", "stance_time": "ms",
}

_HEADING_CONSUMER_KEYS = frozenset(("heading_text", "compass", "track_map"))
_SLOPE_CONSUMER_KEYS = frozenset(("slope_text",))


@dataclass(slots=True)
class _FrameRec:
    """Lightweight per-frame telemetry record (one per exported frame)."""
    date_text: str
    time_text: str
    speed_value: Optional[float]
    distance_m: Optional[float]
    alt_value: Optional[float]
    iso_value: float
    exposure_value: float
    temp_value: float
    heading_value: Optional[float]
    map_heading_value: Optional[float]
    compass_heading_value: Optional[float]
    slope_value: Optional[float]
    indicator_values: dict[str, float]
    fit_vals: tuple
    dynamic_vals: tuple
    lean_vals: tuple
    std_vals: tuple
    current_position: float
    elapsed_seconds: float
    avg_speed_kmh: float
    target_dt: datetime


@dataclass(slots=True)
class _Static:
    """Per-export (frame-independent) telemetry values."""
    max_distance_m: Optional[float]
    max_speed_kmh: Optional[float]
    min_alt: Optional[float]
    max_alt: Optional[float]
    chart_data: dict
    gps_track: list
    start_dt_utc: Optional[datetime]
    fit_keys: tuple
    fit_units: dict[str, str]
    fit_labels: dict[str, str]
    remaining_extra: dict[str, tuple]
    dynamic_keys: tuple
    dynamic_meta: dict[str, tuple]
    lean_keys: tuple
    lean_units: dict[str, str]
    lean_labels: dict[str, str]
    std_names: tuple
    heading_keys: tuple
    heading_units: dict[str, str]
    heading_labels: dict[str, str]
    slope_keys: tuple
    slope_units: dict[str, str]
    slope_labels: dict[str, str]
    auto_ranges: Optional[dict[str, tuple[float, float]]] = None
    indicator_availability: Optional[dict[str, bool]] = None


class TelemetryFrameCache:
    """frame_index -> precomputed telemetry dict (PRECOMPUTED hot path)."""

    __slots__ = ("records", "static", "build_ms", "memory_bytes", "frames",
                 "resolver_calls", "interpolation_calls", "gpmf_lookups")

    def __init__(self, records, static, build_ms, memory_bytes,
                 resolver_calls, interpolation_calls, gpmf_lookups):
        self.records = records
        self.static = static
        self.build_ms = build_ms
        self.memory_bytes = memory_bytes
        self.frames = len(records)
        self.resolver_calls = resolver_calls
        self.interpolation_calls = interpolation_calls
        self.gpmf_lookups = gpmf_lookups

    @property
    def built_frames(self):
        return len(self.records)

    def record(self, frame_idx):
        return self.records[frame_idx]

    def worker_view(self):
        return TelemetryFrameCache({}, self.static, self.build_ms, 0,
                                   self.resolver_calls, self.interpolation_calls, self.gpmf_lookups)

    def wait_complete(self, timeout=None, force=False):
        return self.built_frames == self.frames

    def lookup(self, frame_idx: int) -> dict[str, Any]:
        """Return the frame_kwargs dict for ``frame_idx`` (identical shape to
        ``prepare_overlay_frame_data``).  No interpolation / resolver work."""
        rec = self.records[frame_idx]
        st = self.static
        # A compass on screen shows its own gaps.  The GPS course of another
        # indicator is not its value (same rule as RenderTelemetryCache.lookup).
        compass_value = rec.compass_heading_value
        if compass_value is None and "compass" not in st.heading_keys:
            compass_value = rec.heading_value
        extra_indicators: dict[str, tuple] = {}
        fit_vals = rec.fit_vals
        for i, key in enumerate(st.fit_keys):
            extra_indicators[key] = (
                fit_vals[i], st.fit_units[key], st.fit_labels[key],
            )
        if st.remaining_extra:
            extra_indicators.update(st.remaining_extra)
        for i, key in enumerate(st.dynamic_keys):
            unit, label = st.dynamic_meta[key]
            extra_indicators[key] = (rec.dynamic_vals[i], unit, label)
        for i, key in enumerate(st.lean_keys):
            extra_indicators[key] = (
                rec.lean_vals[i],
                st.lean_units[key],
                st.lean_labels[key],
            )
        for key in st.heading_keys:
            if key == "track_map":
                h_val = rec.map_heading_value
            elif key == "compass":
                h_val = compass_value
            else:
                h_val = rec.heading_value
            extra_indicators[key] = (
                h_val,
                st.heading_units[key],
                st.heading_labels[key],
            )
        for key in st.slope_keys:
            extra_indicators[key] = (
                rec.slope_value,
                st.slope_units[key],
                st.slope_labels[key],
            )
        if "compass" not in extra_indicators and compass_value is not None:
            extra_indicators["compass"] = (compass_value, "°", "Compass")
        if "slope_text" not in extra_indicators and rec.slope_value is not None:
            extra_indicators["slope_text"] = (rec.slope_value, "%", "Slope")
        if "slope" not in extra_indicators and rec.slope_value is not None:
            extra_indicators["slope"] = (rec.slope_value, "%", "Slope")
        std = rec.std_vals
        return {
            "date_text": rec.date_text,
            "time_text": rec.time_text,
            "speed_value": rec.speed_value,
            "distance_m": rec.distance_m,
            "max_distance_m": st.max_distance_m,
            "alt_value": rec.alt_value,
            "min_alt": st.min_alt,
            "max_alt": st.max_alt,
            "iso_value": rec.iso_value,
            "exposure_value": rec.exposure_value,
            "temp_value": rec.temp_value,
            "indicator_values": rec.indicator_values,
            "max_speed_kmh": st.max_speed_kmh,
            "power_value": std[0],
            "atemp_value": std[1],
            "hr_value": std[2],
            "cad_value": std[3],
            "battery_value": std[4],
            "chart_data": clip_chart_data_for_target(st.chart_data, rec.target_dt),
            "current_position": rec.current_position,
            "extra_indicators": extra_indicators,
            "gps_track": st.gps_track,
            "map_heading": rec.map_heading_value,
            "heading_compass": compass_value,
            "target_dt": rec.target_dt,
            "start_dt_utc": st.start_dt_utc,
            "elapsed_seconds": rec.elapsed_seconds,
            "avg_speed_kmh": rec.avg_speed_kmh,
            "auto_ranges": st.auto_ranges,
            "indicator_availability": st.indicator_availability,
        }

    def stats(self) -> dict[str, Any]:
        return {
            "frames": self.frames,
            "build_ms": self.build_ms,
            "memory_bytes": self.memory_bytes,
            "memory_mib": self.memory_bytes / (1024.0 * 1024.0),
            "resolver_calls_per_frame": (
                self.resolver_calls / self.frames if self.frames else 0.0
            ),
            "interpolation_calls_per_frame": (
                self.interpolation_calls / self.frames if self.frames else 0.0
            ),
            "gpmf_lookups_per_frame": (
                self.gpmf_lookups / self.frames if self.frames else 0.0
            ),
            "structure": "list[slots-FrameRec] + shared static",
        }


class ProgressiveTelemetryFrameCache(TelemetryFrameCache):
    """Export-wide cache filled range by range.

    The first range is built synchronously; the remaining ranges are built by
    one background thread, so far parts of the film never delay the first
    encoded frame.  With ``lookahead_frames`` the builder only stays that many
    frames ahead of the highest requested frame, so its short CPU bursts are
    spread over the export instead of competing with the start-up for the
    interpreter.  ``record``/``lookup`` block only while the builder has not
    reached the requested frame.  ``build_range(start, stop)`` must return a
    ``build_telemetry_cache(..., frame_start=start, frame_stop=stop)`` result;
    because every builder stage is element-wise in the frame index, the
    records equal those of a single full build.
    """

    __slots__ = ("total_frames", "chunk_ms", "_cond", "_built_until", "_error",
                 "_cancel", "_thread", "_build_range", "_chunk_frames",
                 "_demand", "_lookahead")

    def __init__(self, build_range: Callable[[int, int], TelemetryFrameCache],
                 total_frames: int, first_stop: int, chunk_frames: int = 2048,
                 start: bool = True, lookahead_frames: Optional[int] = None):
        import threading
        first = build_range(0, min(first_stop, total_frames))
        records: list = [None] * total_frames
        records[:len(first.records)] = first.records
        super().__init__(records, first.static, first.build_ms, first.memory_bytes,
                         first.resolver_calls, first.interpolation_calls, first.gpmf_lookups)
        self.total_frames = total_frames
        self.chunk_ms = [first.build_ms]
        self._cond = threading.Condition()
        self._built_until = len(first.records)
        self._error: Optional[BaseException] = None
        self._cancel = threading.Event()
        self._thread = None
        self._build_range = build_range
        self._chunk_frames = max(1, int(chunk_frames))
        self._demand = 0
        self._lookahead = (None if lookahead_frames is None
                           else max(self._chunk_frames, int(lookahead_frames)))
        if start:
            self.start_background()

    def start_background(self) -> None:
        """Start building the remaining ranges (idempotent)."""
        import threading
        with self._cond:
            if self._thread is not None or self._built_until >= self.total_frames:
                return
            self._thread = threading.Thread(
                target=self._run, args=(self._build_range, self._chunk_frames),
                name="TelemetryCacheBuilder", daemon=True)
            self._thread.start()

    def _run(self, build_range, chunk_frames: int) -> None:
        start = self._built_until
        try:
            while start < self.total_frames and not self._cancel.is_set():
                with self._cond:
                    while (self._lookahead is not None and not self._cancel.is_set()
                           and start - self._demand > self._lookahead):
                        self._cond.wait(0.5)
                if self._cancel.is_set():
                    break
                stop = min(self.total_frames, start + chunk_frames)
                part = build_range(start, stop)
                if len(part.records) != stop - start:
                    raise RuntimeError(
                        f"telemetry range {start}:{stop} built {len(part.records)} records")
                with self._cond:
                    self.records[start:stop] = part.records
                    self._built_until = stop
                    self.chunk_ms.append(part.build_ms)
                    self._cond.notify_all()
                start = stop
        except BaseException as exc:  # surfaced to the consumer by record()
            with self._cond:
                self._error = exc
                self._cond.notify_all()

    @property
    def built_frames(self) -> int:
        return self._built_until

    def _raise_demand(self, frame_idx: int) -> None:
        if frame_idx > self._demand:
            with self._cond:
                if frame_idx > self._demand:
                    self._demand = frame_idx
                    self._cond.notify_all()

    def record(self, frame_idx: int) -> "_FrameRec":
        self._raise_demand(frame_idx)
        if frame_idx >= self._built_until:
            self.start_background()
            with self._cond:
                while frame_idx >= self._built_until and self._error is None:
                    if self._cancel.is_set():
                        raise RuntimeError("telemetry cache build cancelled")
                    self._cond.wait(0.5)
                if frame_idx >= self._built_until:
                    raise RuntimeError(f"telemetry cache build failed: {self._error!r}")
        return self.records[frame_idx]

    def lookup(self, frame_idx: int) -> dict[str, Any]:
        self.record(frame_idx)
        return TelemetryFrameCache.lookup(self, frame_idx)

    def wait_complete(self, timeout: Optional[float] = None, force: bool = True) -> bool:
        """Wait until every record exists; ``force=False`` waits without
        pulling the builder ahead of the export (passive observers)."""
        import time as _time
        if force:
            self._raise_demand(self.total_frames)
            self.start_background()
        deadline = None if timeout is None else _time.monotonic() + timeout
        with self._cond:
            while (self._built_until < self.total_frames and self._error is None
                   and not self._cancel.is_set()):
                remaining = None if deadline is None else deadline - _time.monotonic()
                if remaining is not None and remaining <= 0:
                    break
                self._cond.wait(0.5 if remaining is None else min(0.5, remaining))
        return self._built_until >= self.total_frames and self._error is None

    def cancel(self) -> None:
        self._cancel.set()
        with self._cond:
            self._cond.notify_all()

    def worker_view(self) -> TelemetryFrameCache:
        """Static-only copy for HUD workers; each job carries its frame record."""
        return TelemetryFrameCache({}, self.static, self.build_ms, 0,
                                   self.resolver_calls, self.interpolation_calls,
                                   self.gpmf_lookups)


import numpy as np
from src.ffmpeg.worker_cache import _resolve_cache_samples
from src.telemetry_presentation_batch import (
    BatchContext, format_local_texts, resolve_column, target_seconds,
)


def _extract_lazy_ts_vals(samples: Any, ref_dt: datetime) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """Return ``(sample_ts_rel_s, sample_vals_float64)`` without materializing LazySampleList."""
    backing = getattr(samples, "_arr", None)
    if (
        backing is not None
        and not getattr(samples, "_mutated", False)
        and getattr(backing, "ndim", 0) == 2
        and backing.shape[1] >= 2
        and len(backing) > 0
    ):
        ref_naive = ref_dt.replace(tzinfo=None) if ref_dt.tzinfo is not None else ref_dt
        ref_us = int(np.array([ref_naive], dtype="datetime64[us]").astype(np.int64)[0])
        ts_us = np.rint(np.asarray(backing[:, 0], dtype=np.float64) * 1_000_000.0).astype(np.int64)
        return (ts_us - ref_us) / 1_000_000.0, np.asarray(backing[:, 1], dtype=np.float64)
    return None


def _vectorize_step(
    samples: list[tuple[datetime, Any]],
    target_dts: list[datetime],
    target_ts_arr: np.ndarray,
    ref_dt: datetime,
) -> list[Any]:
    """Vectorized STEP lookup with exact bisect_right - 1 semantics."""
    n_t = len(target_ts_arr)
    if not samples:
        return [None] * n_t

    lazy = _extract_lazy_ts_vals(samples, ref_dt)
    if lazy is not None:
        sample_ts, sample_vals_arr = lazy
        idx = np.searchsorted(sample_ts, target_ts_arr, side="right") - 1
        out_arr = np.full(n_t, np.nan, dtype=np.float64)
        valid = idx >= 0
        if np.any(valid):
            out_arr[valid] = sample_vals_arr[idx[valid]]
        early = (~valid) & ((sample_ts[0] - target_ts_arr) <= 120.0)
        if np.any(early):
            out_arr[early] = sample_vals_arr[0]
        if not np.any(np.isnan(out_arr)):
            return out_arr.tolist()
        return [None if (v != v) else v for v in out_arr.tolist()]

    sample_dts = [s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0] for s in samples]
    sample_vals = [s[1] for s in samples]
    sample_ts = np.array([(dt - ref_dt).total_seconds() for dt in sample_dts], dtype=np.float64)

    idx = np.searchsorted(sample_ts, target_ts_arr, side="right") - 1

    out = [None] * n_t
    for k in range(n_t):
        i = idx[k]
        if i >= 0:
            out[k] = sample_vals[i]
        elif len(sample_ts) > 0 and (sample_ts[0] - target_ts_arr[k]) <= 120.0:
            out[k] = sample_vals[0]
    return out


def _vectorize_heading(
    samples: list[tuple[datetime, Optional[float]]],
    target_dts: list[datetime],
    target_ts_arr: np.ndarray,
    ref_dt: datetime,
) -> list[Optional[float]]:
    """Vectorized circular interpolation for the precomputed heading stream."""
    del target_dts
    if not samples:
        return []
    ordered = sorted(
        [
            (
                dt.replace(tzinfo=None) if dt.tzinfo is not None else dt,
                value,
            )
            for dt, value in samples
        ],
        key=lambda item: item[0],
    )
    sample_ts = np.array(
        [(dt - ref_dt).total_seconds() for dt, _ in ordered], dtype=np.float64
    )
    indices = np.searchsorted(sample_ts, target_ts_arr, side="right") - 1
    out: list[Optional[float]] = [None] * len(target_ts_arr)
    for k, raw_index in enumerate(indices):
        index = int(raw_index)
        if index < 0:
            continue
        current = ordered[index][1]
        if current is None:
            continue
        current_value = normalize_heading(float(current))
        if index + 1 >= len(ordered) or ordered[index + 1][1] is None:
            out[k] = current_value
            continue
        next_dt, next_value = ordered[index + 1]
        span = (next_dt - ordered[index][0]).total_seconds()
        if span <= 0.0:
            out[k] = current_value
            continue
        fraction = (target_ts_arr[k] - sample_ts[index]) / span
        delta = ((float(next_value) - current_value + 180.0) % 360.0) - 180.0
        out[k] = normalize_heading(current_value + float(fraction) * delta)
    return out


def _vectorize_linear_speed(
    samples: list[tuple[datetime, float]],
    target_dts: list[datetime],
    target_ts_arr: np.ndarray,
    ref_dt: datetime,
) -> list[Optional[float]]:
    """Vectorized linear speed interpolation matching interpolate_speed exactly."""
    n_t = len(target_ts_arr)
    if not samples:
        return [None] * n_t
    lazy = _extract_lazy_ts_vals(samples, ref_dt)
    if lazy is not None:
        sample_ts, sample_vals = lazy
    else:
        sample_dts = [s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0] for s in samples]
        sample_vals = np.array([s[1] for s in samples], dtype=np.float64)
        sample_ts = np.array([(dt - ref_dt).total_seconds() for dt in sample_dts], dtype=np.float64)

    interp_vals = np.interp(
        target_ts_arr, sample_ts, sample_vals,
        left=0.0, right=max(0.0, float(sample_vals[-1]))
    )
    interp_vals = np.maximum(0.0, interp_vals)
    result: list[Optional[float]] = interp_vals.tolist()

    src_start = getattr(samples, "source_start", None)
    missing_gaps = bool(getattr(samples, "missing_in_gaps", False))
    trailing_after = getattr(samples, "trailing_no_fix_after", None)
    if src_start is not None or missing_gaps or trailing_after is not None:
        if src_start is not None:
            ss_naive = src_start.replace(tzinfo=None) if src_start.tzinfo is not None else src_start
            ss_rel = (ss_naive - ref_dt).total_seconds()
            for k in np.flatnonzero(target_ts_arr < ss_rel).tolist():
                result[k] = None
        if trailing_after is not None:
            ta_naive = trailing_after.replace(tzinfo=None) if trailing_after.tzinfo is not None else trailing_after
            ta_rel = (ta_naive - ref_dt).total_seconds()
            for k in np.flatnonzero(target_ts_arr > ta_rel).tolist():
                result[k] = None
        if missing_gaps and len(sample_ts) > 1:
            seg_starts = set(int(i) for i in (getattr(samples, "segment_start_indices", ()) or ()))
            for idx in range(1, len(sample_ts)):
                if idx in seg_starts or (sample_ts[idx] - sample_ts[idx - 1]) > 3.0:
                    gap_mask = (target_ts_arr > sample_ts[idx - 1]) & (target_ts_arr < sample_ts[idx])
                    for k in np.flatnonzero(gap_mask).tolist():
                        result[k] = None
    return result


def _vectorize_linear_distance(
    samples: list,
    target_dts: list[datetime],
    target_ts_arr: np.ndarray,
    ref_dt: datetime,
) -> list[Optional[float]]:
    """Vectorized distance interpolation, including merged-FIT and fix-loss gap holds."""
    n_t = len(target_ts_arr)
    if not samples:
        return [None] * n_t
    lazy = _extract_lazy_ts_vals(samples, ref_dt)
    if lazy is not None:
        sample_ts, sample_vals = lazy
    else:
        if isinstance(samples[0][1], (tuple, list)):
            return [None] * n_t
        sample_dts = [s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0] for s in samples]
        sample_vals = np.array([float(s[1]) for s in samples], dtype=np.float64)
        sample_ts = np.array([(dt - ref_dt).total_seconds() for dt in sample_dts], dtype=np.float64)

    interp_vals = np.interp(
        target_ts_arr, sample_ts, sample_vals,
        left=0.0, right=float(sample_vals[-1])
    )
    for boundary in getattr(samples, "segment_start_indices", ()) or ():
        idx = int(boundary)
        if idx <= 0 or idx >= len(sample_ts):
            continue
        gap_mask = (target_ts_arr >= sample_ts[idx - 1]) & (target_ts_arr < sample_ts[idx])
        interp_vals[gap_mask] = sample_vals[idx - 1]
    return interp_vals.tolist()


def _vectorize_linear_altitude(
    samples: list[tuple[datetime, float]],
    target_dts: list[datetime],
    target_ts_arr: np.ndarray,
    ref_dt: datetime,
) -> list[Optional[float]]:
    """Vectorized linear altitude interpolation matching interpolate_altitude exactly."""
    n_t = len(target_ts_arr)
    if not samples:
        return [None] * n_t
    lazy = _extract_lazy_ts_vals(samples, ref_dt)
    if lazy is not None:
        sample_ts, sample_vals = lazy
    else:
        sample_dts = [s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0] for s in samples]
        sample_vals = np.array([s[1] for s in samples], dtype=np.float64)
        sample_ts = np.array([(dt - ref_dt).total_seconds() for dt in sample_dts], dtype=np.float64)

    interp_vals = np.interp(
        target_ts_arr, sample_ts, sample_vals,
        left=float(sample_vals[0]), right=float(sample_vals[-1])
    )
    result: list[Optional[float]] = interp_vals.tolist()

    src_start = getattr(samples, "source_start", None)
    missing_gaps = bool(getattr(samples, "missing_in_gaps", False))
    trailing_after = getattr(samples, "trailing_no_fix_after", None)
    if src_start is not None or missing_gaps or trailing_after is not None:
        if missing_gaps:
            for k in np.flatnonzero(target_ts_arr < sample_ts[0]).tolist():
                result[k] = None
        elif src_start is not None:
            ss_naive = src_start.replace(tzinfo=None) if src_start.tzinfo is not None else src_start
            ss_rel = (ss_naive - ref_dt).total_seconds()
            for k in np.flatnonzero(target_ts_arr < ss_rel).tolist():
                result[k] = None
        if trailing_after is not None:
            ta_naive = trailing_after.replace(tzinfo=None) if trailing_after.tzinfo is not None else trailing_after
            ta_rel = (ta_naive - ref_dt).total_seconds()
            for k in np.flatnonzero(target_ts_arr > ta_rel).tolist():
                result[k] = None
        if missing_gaps and len(sample_ts) > 1:
            seg_starts = set(int(i) for i in (getattr(samples, "segment_start_indices", ()) or ()))
            for idx in range(1, len(sample_ts)):
                if idx in seg_starts or (sample_ts[idx] - sample_ts[idx - 1]) > 3.0:
                    gap_mask = (target_ts_arr > sample_ts[idx - 1]) & (target_ts_arr < sample_ts[idx])
                    for k in np.flatnonzero(gap_mask).tolist():
                        result[k] = None
    return result


def _vectorize_linear_roll(
    timeline: list[tuple[datetime, float]],
    target_dts: list[datetime],
    target_ts_arr: np.ndarray,
    ref_dt: datetime,
) -> list[Optional[float]]:
    """Vectorized linear roll interpolation using np.interp matching interpolate_roll."""
    if not timeline:
        return [None] * len(target_dts)
    backing = getattr(timeline, "_arr", None)
    if (
        backing is not None
        and not getattr(timeline, "_materialized", True)
        and getattr(backing, "ndim", 0) == 2
        and backing.shape[1] >= 2
        and len(backing) > 0
    ):
        ref_utc = ref_dt.replace(tzinfo=timezone.utc) if ref_dt.tzinfo is None else ref_dt.astimezone(timezone.utc)
        sample_ts = backing[:, 0] - ref_utc.timestamp()
        sample_vals = backing[:, 1]
    else:
        sample_ts = getattr(timeline, "_sample_ts", None)
        sample_vals = getattr(timeline, "_sample_vals", None)
        if sample_ts is None or sample_vals is None or len(sample_ts) != len(timeline):
            sample_dts = [s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0] for s in timeline]
            sample_vals = np.array([float(s[1]) for s in timeline], dtype=np.float64)
            sample_ts = np.array([(dt - ref_dt).total_seconds() for dt in sample_dts], dtype=np.float64)
            try:
                timeline._sample_ts = sample_ts
                timeline._sample_vals = sample_vals
            except Exception:
                pass
    interp_vals = np.interp(
        target_ts_arr, sample_ts, sample_vals,
        left=float(sample_vals[0]), right=float(sample_vals[-1])
    )
    return interp_vals.tolist()


def build_telemetry_cache(
    *,
    layout: dict[str, Any],
    base_dt: datetime,
    tz_offset_hours: float,
    start_dt_utc: Optional[datetime],
    speed_samples: list,
    track_samples: list,
    alt_samples: list,
    iso_samples: Optional[list] = None,
    exposure_samples: Optional[list] = None,
    temperature_samples: Optional[list] = None,
    speed_3d_samples: Optional[list] = None,
    track_3d_samples: Optional[list] = None,
    gpx_speed_samples: Optional[list] = None,
    gpx_speed_3d_samples: Optional[list] = None,
    gpx_track_samples: Optional[list] = None,
    gpx_track_3d_samples: Optional[list] = None,
    gpx_alt_samples: Optional[list] = None,
    gpx_power_samples: Optional[list] = None,
    gpx_atemp_samples: Optional[list] = None,
    gpx_hr_samples: Optional[list] = None,
    gpx_cad_samples: Optional[list] = None,
    fit_data: Optional[dict[str, list]] = None,
    gps_track: Optional[list] = None,
    chart_data: Optional[dict[str, list[float]]] = None,
    resolve_cache_value: Optional[Callable] = None,
    _range_cache: Optional[dict] = None,
    fit_field_plan: Optional[dict[str, list[str]]] = None,
    total_frames: int = 1,
    target_fps: float = 29.97,
    video_timeline: Optional[Any] = None,
    update_rate_step: int = 1,
    subtimer_dict: Optional[dict] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    frame_start: int = 0,
    frame_stop: Optional[int] = None,
    return_columnar: bool = False,
    field_samples: Optional[dict[str, Any]] = None,
    precomputed_auto_ranges: Optional[dict[str, tuple[float, float]]] = None,
    precomputed_map_headings: Optional[list] = None,
    pending_indicators: Optional[Any] = None,
    skip_prepare_contract_note: bool = False,
    **kwargs: Any,
) -> Any:
    """Build the per-frame telemetry cache for an export (ETAP 8P-B Fast Builder).

    ``video_timeline`` (ETAP 4B): when present, the target-datetime grid is
    built via ``timeline.frame_to_absolute`` so each frame maps to the REAL
    absolute timestamp of its clip.  This never precomputes the absolute gaps
    between clips (only target frames of the final movie are generated).

    ``frame_start``/``frame_stop`` restrict the records to one range of the
    export timeline.  Every stage is element-wise in the frame index, so a
    range build yields exactly the records of the full build for those frames
    (``records[j]`` is frame ``frame_start + j``).
    """
    from src.project_preparation import contract as _prepare_contract
    from src import hud_profile
    if not skip_prepare_contract_note:
        _prepare_contract.note_preparation("telemetry_frames")
    _pending_set = frozenset(pending_indicators) if pending_indicators else frozenset()
    _local_cache_ctx: Optional[dict[str, Any]] = None
    if field_samples is not None:
        _local_cache_ctx = {
            "layout": layout,
            "field_samples": field_samples,
            "fit_data": fit_data or {},
            "speed_samples": speed_samples or [],
            "track_samples": track_samples or [],
            "alt_samples": alt_samples or [],
            "iso_samples": iso_samples or [],
            "exposure_samples": exposure_samples or [],
            "temperature_samples": temperature_samples or [],
            "gpx_speed_samples": gpx_speed_samples or [],
            "gpx_track_samples": gpx_track_samples or [],
            "gpx_alt_samples": gpx_alt_samples or [],
            "gpx_power_samples": gpx_power_samples or [],
            "gpx_atemp_samples": gpx_atemp_samples or [],
            "gpx_hr_samples": gpx_hr_samples or [],
            "gpx_cad_samples": gpx_cad_samples or [],
        }

    def _get_cache_samples(field_name: str, source: str = "fit", indicator_key: str | None = None) -> list:
        return _resolve_cache_samples(field_name, source, indicator_key, cache_override=_local_cache_ctx)

    def _get_field_samples() -> dict[str, Any]:
        if field_samples is not None:
            return field_samples
        from src.ffmpeg.worker_cache import WORKER_CACHE
        return WORKER_CACHE.get("field_samples", {}) or {}
    t_start = time.perf_counter()
    frame_start = max(0, int(frame_start or 0))
    frame_stop = total_frames if frame_stop is None else min(int(frame_stop), total_frames)
    frame_indices = range(frame_start, max(frame_start, frame_stop))
    n_frames = len(frame_indices)
    _progress_done = 0
    _progress_total = max(1, n_frames + 13)
    def _progress(label: str, units: int = 1) -> None:
        nonlocal _progress_done
        _progress_done += units
        if progress_cb:
            progress_cb(min(_progress_done, _progress_total), _progress_total, label)

    # 1. Timeline & Target datetimes
    _hp_total = hud_profile.start("tc.build_telemetry_cache", frames=n_frames)
    _hp_stage = hud_profile.start("tc.timeline", frames=n_frames)
    t0_timeline = time.perf_counter()
    timeline_total = max(1, n_frames * 4)
    timeline_done = 0
    timeline_report_step = max(1, timeline_total // 100)

    def _timeline_tick() -> None:
        nonlocal timeline_done
        timeline_done += 1
        if progress_cb and (
            timeline_done % timeline_report_step == 0
            or timeline_done == timeline_total
        ):
            progress_cb(timeline_done, timeline_total, "timeline")

    def _timeline_advance(count: int) -> None:
        """``count`` ticks at once; emits the same progress milestones."""
        nonlocal timeline_done
        before = timeline_done
        timeline_done += count
        if progress_cb:
            first = (before // timeline_report_step + 1) * timeline_report_step
            for done in range(first, timeline_done + 1, timeline_report_step):
                progress_cb(done, timeline_total, "timeline")
            if (before < timeline_total <= timeline_done
                    and timeline_total % timeline_report_step):
                progress_cb(timeline_total, timeline_total, "timeline")

    if progress_cb:
        progress_cb(0, timeline_total, "timeline")
    ref_dt = base_dt.replace(tzinfo=None) if base_dt.tzinfo is not None else base_dt
    ref_us = int(np.array([ref_dt], dtype="datetime64[us]").astype(np.int64)[0])
    target_us: Optional[np.ndarray] = None
    compact_texts: Optional[tuple[list[str], list[str], np.ndarray]] = None
    _vt_clip_idx: Optional[np.ndarray] = None
    _vt_local_frames: Optional[np.ndarray] = None

    _hp = hud_profile.start("tc.timeline.frames")
    if return_columnar and n_frames > 0 and target_fps > 0:
        f_idx_arr = np.arange(frame_start, frame_stop, dtype=np.int64)
        if video_timeline is not None and getattr(video_timeline, "clip_count", 0):
            counts = video_timeline.output_frame_counts(target_fps)
            if counts:
                stepped = np.maximum(0, f_idx_arr * int(update_rate_step))
                counts_arr = np.array(counts, dtype=np.int64)
                cum = np.cumsum(counts_arr)
                offsets = np.empty_like(cum)
                offsets[0] = 0
                if len(cum) > 1:
                    offsets[1:] = cum[:-1]
                clip_idx = np.searchsorted(cum, stepped, side="right")
                past_end = clip_idx >= len(counts_arr)
                clip_idx = np.minimum(clip_idx, len(counts_arr) - 1)
                local_starts = np.array(
                    [int(round(c.local_start_s * target_fps)) for c in video_timeline.clips],
                    dtype=np.int64,
                )
                local_frames = local_starts[clip_idx] + np.where(
                    past_end,
                    np.maximum(0, counts_arr[clip_idx] - 1),
                    stepped - offsets[clip_idx],
                )
                _vt_clip_idx = clip_idx
                _vt_local_frames = local_frames
                clip_start_us = np.empty(len(video_timeline.clips), dtype=np.int64)
                tl_base = getattr(video_timeline, "base_dt", None)
                for ci, clip in enumerate(video_timeline.clips):
                    st_dt = clip.absolute_start_dt
                    if st_dt is None:
                        b = tl_base if tl_base is not None else ref_dt
                        b_naive = b.astimezone(timezone.utc).replace(tzinfo=None) if b.tzinfo is not None else b
                        st_dt = b_naive + timedelta(seconds=clip.global_start_s - float(clip.local_start_s))
                    elif st_dt.tzinfo is not None:
                        st_dt = st_dt.astimezone(timezone.utc).replace(tzinfo=None)
                    clip_start_us[ci] = int(np.array([st_dt], dtype="datetime64[us]").astype(np.int64)[0])
                us_offsets = np.rint((local_frames / float(target_fps)) * 1_000_000.0).astype(np.int64)
                target_us = clip_start_us[clip_idx] + us_offsets
        if target_us is None:
            target_us = ref_us + np.rint((f_idx_arr / float(target_fps)) * 1_000_000.0).astype(np.int64)
        _timeline_advance(n_frames)
        target_dts: Any = None
    elif video_timeline is not None and getattr(video_timeline, "clip_count", 0):
        target_dts = []
        for i in frame_indices:
            target_dts.append(video_timeline.frame_to_absolute(i, target_fps, update_rate_step))
            _timeline_tick()
        # Degraded safety fallback for any frame without an absolute start
        # (e.g. continuous_fallback clip) — keep legacy linear mapping.
        target_dts = [
            dt if dt is not None else base_dt + timedelta(seconds=i / target_fps)
            for i, dt in zip(frame_indices, target_dts)
        ]
    else:
        target_dts = []
        for i in frame_indices:
            target_dts.append(base_dt + timedelta(seconds=i / target_fps))
            _timeline_tick()
    hud_profile.stop(_hp)
    # Keep the cache timeline in naive UTC.  GUI anchors are often aware UTC,
    # while VideoTimeline's fallback is naive; mixing them breaks precompute
    # during real GUI exports.
    _hp = hud_profile.start("tc.timeline.utc")
    if target_us is not None:
        batch_ctx = BatchContext(None, target_us=target_us)
        from src.telemetry_presentation_batch import format_local_texts_compact
        compact_texts = format_local_texts_compact(batch_ctx, tz_offset_hours)
        if compact_texts is not None:
            _timeline_advance(n_frames)
        else:
            target_dts = batch_ctx.dts
            texts = format_local_texts(batch_ctx, tz_offset_hours)
            if texts is not None:
                _timeline_advance(n_frames)
            else:
                for _ in target_dts:
                    _timeline_tick()
    else:
        target_dts = [
            dt.astimezone(timezone.utc).replace(tzinfo=None)
            if dt is not None and dt.tzinfo is not None else dt
            for dt in target_dts
        ]
        batch_ctx = BatchContext(target_dts)
        texts = format_local_texts(batch_ctx, tz_offset_hours)
        if texts is not None:
            _timeline_advance(len(target_dts))
        else:
            for _ in target_dts:
                _timeline_tick()
    hud_profile.stop(_hp)
    _hp = hud_profile.start("tc.timeline.format")
    if compact_texts is not None:
        date_texts, time_texts = None, None
        _timeline_advance(n_frames)
    elif texts is not None:
        date_texts, time_texts = texts
        _timeline_advance(len(target_dts))
    else:
        date_texts = []
        time_texts = []
        for dt in target_dts:
            local_dt = to_local(dt, tz_offset_hours)
            date_texts.append(local_dt.strftime("%Y-%m-%d"))
            time_texts.append(local_dt.strftime("%H:%M:%S"))
            _timeline_tick()

    hud_profile.stop(_hp)
    _hp = hud_profile.start("tc.timeline.ts")
    if target_us is not None:
        target_ts_arr = (target_us - ref_us) / 1_000_000.0
        _timeline_advance(n_frames)
    else:
        target_ts_arr = target_seconds(batch_ctx, ref_dt)
        if target_ts_arr is not None:
            _timeline_advance(len(target_dts))
        else:
            target_ts_values = []
            for dt in target_dts:
                naive_dt = dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
                target_ts_values.append((naive_dt - ref_dt).total_seconds())
                _timeline_tick()
            target_ts_arr = np.array(target_ts_values, dtype=np.float64)
    hud_profile.stop(_hp)
    t_timeline_ms = (time.perf_counter() - t0_timeline) * 1000.0
    # Timeline has its own real unit stream above; keep the aggregate stage
    # counter separate so it cannot emit a misleading 1/N reset afterward.
    _progress("timeline complete")
    hud_profile.stop(_hp_stage)

    # 2. Metadata & Static configuration
    _hp_stage = hud_profile.start("tc.static")
    t0_static = time.perf_counter()
    rc = _range_cache or {}
    max_distance_m = rc.get("max_distance_m")
    max_speed_kmh = rc.get("max_speed_kmh")
    min_alt = rc.get("min_alt")
    max_alt = rc.get("max_alt")

    indicators = layout.get("indicators", {})
    heading_keys = tuple(
        key for key, cfg in indicators.items()
        if (
            key in ("heading_text", "compass")
            or (
                key == "track_map"
                and isinstance(cfg, dict)
                and str(cfg.get("map_orientation", "north_up")).strip().lower()
                == "track_up"
            )
        )
        and isinstance(cfg, dict)
        and cfg.get("enabled", True)
    )
    heading_units = {
        key: indicators[key].get("unit") or "deg" for key in heading_keys
    }
    heading_labels = {
        key: indicators[key].get("label") or "GPS Course Over Ground"
        for key in heading_keys
    }
    slope_keys = tuple(
        key for key, cfg in indicators.items()
        if key in _SLOPE_CONSUMER_KEYS
        and isinstance(cfg, dict) and cfg.get("enabled", True)
    )
    if not slope_keys:
        slope_keys = ("slope_text",)
    slope_units = {
        key: indicators.get(key, {}).get("unit") or "%" for key in slope_keys
    }
    slope_labels = {
        key: indicators.get(key, {}).get("label") or "Slope"
        for key in slope_keys
    }

    # active FIT fields -> keys, units, labels
    skipped_fit_keys: list[str] = []
    empty_source_keys: list[str] = []
    if fit_field_plan is not None:
        active_fit = fit_field_plan.get("active_fit_fields", [])
        std_names = tuple(fit_field_plan.get("active_standard_resolve_fields", []))
    else:
        active_fit = []
        std_names = tuple(
            sorted({
                field for key, field in (
                    ("heading_text", "heading"), ("compass", "heading"),
                    ("slope_text", "slope"),
                )
                if isinstance(indicators.get(key), dict)
                and indicators[key].get("enabled", True)
            } | {
                "heading" for key, cfg in indicators.items()
                if key == "track_map"
                and isinstance(cfg, dict)
                and cfg.get("enabled", True)
                and str(cfg.get("map_orientation", "north_up")).strip().lower()
                == "track_up"
            })
        )
        fit = fit_data or {}
        from src.indicators.frame_data import required_fit_indicator_key
        for k, cfg in indicators.items():
            if k.startswith("fit_") and k.endswith("_text"):
                # A disabled indicator gets no per-frame column unless a native
                # frame state reads it; it stays a None placeholder in
                # remaining_extra, so every frame keeps the same keys.
                if not required_fit_indicator_key(k, cfg):
                    skipped_fit_keys.append(k)
                    continue
                field_name = k[4:-5]
                if field_name not in active_fit:
                    active_fit.append(field_name)

    fit_keys = tuple(f"fit_{name}_text" for name in active_fit)
    fit_units: dict[str, str] = {}
    fit_labels: dict[str, str] = {}
    for name, key in zip(active_fit, fit_keys):
        cfg = indicators.get(key, {})
        fit_units[key] = cfg.get("unit") or FIT_UNIT_HINTS.get(name, "")
        fit_labels[key] = cfg.get("label", name)

    imu_fields = {
        "accel_x_text": ("accel_x", "m/s", "Accelerometer X"),
        "accel_y_text": ("accel_y", "m/s", "Accelerometer Y"),
        "accel_z_text": ("accel_z", "m/s", "Accelerometer Z"),
        "accel_magnitude_text": ("accel_magnitude", "m/s", "Accelerometer Magnitude"),
        "gyro_x_text": ("gyro_x", "rad/s", "Gyroscope X"),
        "gyro_y_text": ("gyro_y", "rad/s", "Gyroscope Y"),
        "gyro_z_text": ("gyro_z", "rad/s", "Gyroscope Z"),
        "gyro_magnitude_text": ("gyro_magnitude", "rad/s", "Gyroscope Magnitude"),
    }
    dynamic_keys = tuple(
        key for key, cfg in indicators.items()
        if key in imu_fields and isinstance(cfg, dict) and cfg.get("enabled", True)
    )
    dynamic_meta = {
        key: (indicators[key].get("unit") or imu_fields[key][1],
              indicators[key].get("label") or imu_fields[key][2])
        for key in dynamic_keys
    }

    remaining_extra: dict[str, tuple] = {}
    # ETAP 2E: lean consumers need per-frame roll/grade values; everything
    # else that no dedicated plan covers stays a constant None placeholder.
    lean_keys = tuple(
        key for key, cfg in indicators.items()
        if isinstance(cfg, dict)
        and cfg.get("enabled", True)
        and (
            str(cfg.get("form", "")).strip().lower() == "lean"
            or key == "lean_indicator"
        )
    )
    lean_units: dict[str, str] = {}
    lean_labels: dict[str, str] = {}
    for key in lean_keys:
        lcfg = indicators[key]
        lsrc = str(lcfg.get("source", "gyro")).strip().lower()
        lean_units[key] = lcfg.get("unit") or ("%" if lsrc == "grade" else "°")
        lean_labels[key] = lcfg.get("label") or "Przechył"
    for key, cfg in indicators.items():
        if (
            key in HARDCODED_KEYS or key in fit_keys or key in dynamic_keys
            or key in lean_keys
        ):
            continue
        if not isinstance(cfg, dict):
            continue
        remaining_extra[key] = (None, cfg.get("unit", ""), cfg.get("label", key))

    from src.map_gps import map_track, map_headings
    gps_trk: list = map_track(gps_track)
    t_static_ms = (time.perf_counter() - t0_static) * 1000.0
    _progress("static configuration")
    hud_profile.stop(_hp_stage)

    # 3. Vectorized Linear Fields (Speed, Distance, Altitude)
    _hp_stage = hud_profile.start("tc.linear")
    t0_linear = time.perf_counter()
    iso_s = iso_samples or []
    exposure_s = exposure_samples or []
    temp_s = temperature_samples or []
    speed_3d_s = speed_3d_samples or kwargs.get("speed_3d_samples") or []
    track_3d_s = track_3d_samples or kwargs.get("track_3d_samples") or []
    gpx_spd = gpx_speed_samples or []
    gpx_spd_3d = gpx_speed_3d_samples or kwargs.get("gpx_speed_3d_samples") or []
    gpx_trk = gpx_track_samples or []
    gpx_trk_3d = gpx_track_3d_samples or kwargs.get("gpx_track_3d_samples") or []
    gpx_alt = gpx_alt_samples or []
    fit = fit_data or {}
    fit_spd = fit.get("speed", [])
    fit_trk = fit.get("track", [])
    fit_alt = fit.get("alt", [])

    source_cache: dict[str, list] = {}
    def get_source_linear(src: str, field_type: str):
        cache_key = f"{src}_{field_type}"
        if cache_key in source_cache:
            return source_cache[cache_key]
        if src == "gpx":
            s_spd, s_trk, s_alt = gpx_spd, gpx_trk, gpx_alt
        elif src == "fit":
            s_spd, s_trk, s_alt = fit_spd, fit_trk, fit_alt
        else:
            s_spd, s_trk, s_alt = speed_samples, track_samples, alt_samples

        if field_type == "speed":
            arr = _vectorize_linear_speed(s_spd, target_dts, target_ts_arr, ref_dt)
        elif field_type == "dist":
            distance_s = resolve_distance_samples(
                src, gpmf_track=track_samples, fit_data=fit,
                gpx_track=gpx_trk,
            )
            arr = _vectorize_linear_distance(distance_s, target_dts, target_ts_arr, ref_dt)
        else:
            arr = _vectorize_linear_altitude(s_alt, target_dts, target_ts_arr, ref_dt)
        source_cache[cache_key] = arr
        return arr

    ind_arrs: dict[str, list] = {}
    eff_fit_mapper = video_timeline if (video_timeline is not None and getattr(video_timeline, "clip_count", 0)) else getattr(fit, 'active_time_mapper', None)
    from src.indicators.availability import get_resolved_indicator_source
    layout_avail = layout.get("_indicator_availability")
    def _resolved_src(ind_key, ind_cfg):
        eff = ind_cfg.get("_resolved_source")
        if not eff or eff in ("auto", "none"):
            eff = get_resolved_indicator_source(
                ind_key, ind_cfg,
                speed_samples=speed_samples, track_samples=track_samples, alt_samples=alt_samples,
                speed_3d_samples=speed_3d_s, track_3d_samples=track_3d_s,
                iso_samples=iso_samples, exposure_samples=exposure_samples,
                temperature_samples=temperature_samples,
                gpx_speed_samples=gpx_spd, gpx_speed_3d_samples=gpx_spd_3d,
                gpx_track_samples=gpx_trk, gpx_track_3d_samples=gpx_trk_3d,
                gpx_alt_samples=gpx_alt, gpx_power_samples=gpx_power_samples,
                gpx_atemp_samples=gpx_atemp_samples, gpx_hr_samples=gpx_hr_samples,
                gpx_cad_samples=gpx_cad_samples, fit_data=fit
            )
        return eff

    # P10.52B: FIT-named standard metrics (e.g. fit_distance_text) resolve FIT -> GPX ->
    # GPMF per metric like the preview (frame_data.indicator_values).  Their FIT column
    # stays empty without FIT, so a fallback source gets its own column here; with a
    # FIT source nothing changes (the FIT column path below is kept).
    from src.indicators.contract import indicator_metric
    _metric_ftype = {"speed": "speed", "distance": "dist", "altitude": "alt"}
    _fallback_fit_keys = []
    for _k, _c in indicators.items():
        if not (isinstance(_c, dict) and _k.startswith("fit_") and _c.get("enabled", True)):
            continue
        if indicator_metric(_k, _c) not in _metric_ftype:
            continue
        if layout_avail is not None and layout_avail.get(_k) is False:
            continue
        if _resolved_src(_k, _c) in ("gpx", "gpmf"):
            _fallback_fit_keys.append(_k)

    for ind_key in ("speed_visual", "dist_visual", "alt_visual",
                    "speed_text", "dist_text", "alt_text", *_fallback_fit_keys):
        if ind_key not in indicators:
            continue
        ind_cfg = indicators.get(ind_key, {})
        if not ind_cfg.get("enabled", True):
            continue
        if layout_avail is not None and layout_avail.get(ind_key) is False:
            ind_arrs[ind_key] = [None] * n_frames
            empty_source_keys.append(ind_key)
            continue
        eff_src = ind_cfg.get("_resolved_source")
        if not eff_src or eff_src in ("auto", "none"):
            eff_src = get_resolved_indicator_source(
                ind_key, ind_cfg,
                speed_samples=speed_samples, track_samples=track_samples, alt_samples=alt_samples,
                speed_3d_samples=speed_3d_s, track_3d_samples=track_3d_s,
                iso_samples=iso_samples, exposure_samples=exposure_samples,
                temperature_samples=temperature_samples,
                gpx_speed_samples=gpx_spd, gpx_speed_3d_samples=gpx_spd_3d,
                gpx_track_samples=gpx_trk, gpx_track_3d_samples=gpx_trk_3d,
                gpx_alt_samples=gpx_alt, gpx_power_samples=gpx_power_samples,
                gpx_atemp_samples=gpx_atemp_samples, gpx_hr_samples=gpx_hr_samples,
                gpx_cad_samples=gpx_cad_samples, fit_data=fit
            )
        src = eff_src or ind_cfg.get("source", "gpmf")
        if ind_key.startswith("fit_"):
            ftype = _metric_ftype[indicator_metric(ind_key, ind_cfg)]
        else:
            ftype = "speed" if "speed" in ind_key else ("dist" if "dist" in ind_key else "alt")
        speed_mode = str(ind_cfg.get("speed_mode") or "2d").lower()
        dist_mode = str(ind_cfg.get("distance_mode") or "2d").lower()

        if ftype == "speed":
            if src == "fit":
                samples = fit.get("speed_3d") if speed_mode == "3d" else fit_spd
            elif src == "gpx":
                samples = gpx_spd_3d if speed_mode == "3d" else gpx_spd
            else:
                samples = speed_3d_s if speed_mode == "3d" else speed_samples
        elif ftype == "dist":
            samples = resolve_distance_samples(
                src, gpmf_track=track_samples, gpmf_track_3d=track_3d_s,
                fit_data=fit, gpx_track=gpx_trk, gpx_track_3d=gpx_trk_3d,
                mode=dist_mode,
            )
        else: # alt
            if src == "fit":
                samples = fit_alt
            elif src == "gpx":
                samples = gpx_alt
            else:
                samples = alt_samples
        samples = samples or []
        _hp = hud_profile.start("tc.ind:" + ind_key, source=src, samples=len(samples or []))
        ind_arrs[ind_key] = resolve_column(
            batch_ctx, samples, ftype, ind_cfg,
            active_time_mapper=eff_fit_mapper if src == 'fit' else None,
            timeline=video_timeline) if samples else [None] * n_frames
        if not samples:
            empty_source_keys.append(ind_key)
        hud_profile.stop(_hp, frames=n_frames)

    speed_fallback_src = "fit" if fit_spd else ("gpx" if gpx_spd else "gpmf")
    speed_arr = ind_arrs.get(
        "speed_visual",
        ind_arrs.get("speed_text", get_source_linear(speed_fallback_src, "speed"))
    )
    if layout_avail is not None:
        spd_keys = [k for k in ("speed_visual", "speed_text") if k in indicators and indicators[k].get("enabled", True)]
        if spd_keys and all(layout_avail.get(k) is False for k in spd_keys):
            speed_arr = [None] * n_frames
    distance_ind = (
        indicators.get("dist_visual")
        or indicators.get("dist_text")
        or indicators.get("fit_distance_text")
        or {}
    )
    distance_src = distance_ind.get(
        "source", "fit" if ("fit_distance_text" in indicators or fit) else ("gpx" if gpx_trk else "gpmf")
    )
    # P10.52B: the configured source may be unavailable (FIT indicator, GPMF-only
    # project); use the per-metric resolution, as the indicator itself does.
    _dist_key = next((k for k in ("dist_visual", "dist_text", "fit_distance_text")
                      if isinstance(indicators.get(k), dict) and indicators[k]), None)
    if _dist_key is not None:
        distance_src = _resolved_src(_dist_key, indicators[_dist_key]) or distance_src
    if distance_src in ("none", "auto", ""):
        distance_src = "fit" if fit else ("gpx" if gpx_trk else "gpmf")
    dist_arr = ind_arrs.get(
        "dist_visual",
        ind_arrs.get("dist_text", ind_arrs.get("fit_distance_text", get_source_linear(distance_src, "dist"))),
    )
    if layout_avail is not None:
        dst_keys = [k for k in ("dist_visual", "dist_text") if k in indicators and indicators[k].get("enabled", True)]
        if dst_keys and all(layout_avail.get(k) is False for k in dst_keys):
            dist_arr = [None] * n_frames
    # Canonical activity distance for average speed (independent of dist_visual source)
    _hp = hud_profile.start("tc.activity_distance")
    fit_canonical_s = resolve_distance_samples("fit", fit_data=fit)
    if fit_canonical_s:
        _act_d_raw_arr = _vectorize_linear_distance(fit_canonical_s, target_dts, target_ts_arr, ref_dt)
        _act_d_start = float(fit_canonical_s[0][1]) if len(fit_canonical_s) > 0 and not isinstance(fit_canonical_s[0][1], (tuple, list)) else 0.0
        act_dist_arr = [max(0.0, float(d) - _act_d_start) if d is not None else None for d in _act_d_raw_arr]
    elif gpx_trk:
        _act_d_raw_arr = _vectorize_linear_distance(gpx_trk, target_dts, target_ts_arr, ref_dt)
        _act_d_start = float(gpx_trk[0][1]) if len(gpx_trk) > 0 and not isinstance(gpx_trk[0][1], (tuple, list)) else 0.0
        act_dist_arr = [max(0.0, float(d) - _act_d_start) if d is not None else None for d in _act_d_raw_arr]
    else:
        act_dist_arr = dist_arr
    hud_profile.stop(_hp)
    alt_fallback_src = "fit" if fit_alt else ("gpx" if gpx_alt else "gpmf")
    alt_arr = ind_arrs.get(
        "alt_visual",
        ind_arrs.get("alt_text", get_source_linear(alt_fallback_src, "alt"))
    )
    if layout_avail is not None:
        alt_keys = [k for k in ("alt_visual", "alt_text") if k in indicators and indicators[k].get("enabled", True)]
        if alt_keys and all(layout_avail.get(k) is False for k in alt_keys):
            alt_arr = [None] * n_frames
    t_linear_ms = (time.perf_counter() - t0_linear) * 1000.0
    _progress("linear telemetry")
    hud_profile.stop(_hp_stage)

    # 4. GPMF Auxiliary Fields (ISO, Exposure, Temperature)
    _hp_stage = hud_profile.start("tc.gpmf_fields")
    t0_gpmf = time.perf_counter()
    def resolve_field_vectorized(field: str, key: str, fallback_samples: list):
        cfg = indicators.get(key, {})
        src = cfg.get("source", "gpmf")
        _hp = hud_profile.start("tc.ind:" + key, source=src, enabled=bool(cfg.get("enabled", True)))
        samples = _get_cache_samples(field, src) if (resolve_cache_value is not None or field_samples is not None) else None
        if not samples:
            samples = fallback_samples if src == "gpmf" else []
        # A source with no sample in the whole recording resolves to None for
        # every frame; a late-starting stream is not empty and is resolved.
        values = resolve_column(
            batch_ctx, samples, field, cfg,
            active_time_mapper=eff_fit_mapper if src == 'fit' else None,
            timeline=video_timeline) if samples else [None] * n_frames
        if not samples:
            empty_source_keys.append(key)
        hud_profile.stop(_hp, samples=len(samples or []), frames=n_frames)
        return values

    iso_arr = resolve_field_vectorized("iso", "iso_text", iso_s)
    exposure_arr = resolve_field_vectorized("exposure", "exposure_text", exposure_s)
    temp_arr = resolve_field_vectorized("temperature", "temp_text", temp_s)
    t_gpmf_ms = (time.perf_counter() - t0_gpmf) * 1000.0
    _progress("GPMF fields")
    hud_profile.stop(_hp_stage)

    # 5. Standard Resolve Fields (Power, atemp, hr, cad, battery)
    _hp_stage = hud_profile.start("tc.std_fields")
    t0_std = time.perf_counter()
    std_keys_map = {
        "power": "power_text", "atemp": "atemp_text", "hr": "hr_text",
        "cad": "cad_text", "battery": "battery_text",
    }
    std_field_arrs: list[list] = []
    for f in ("power", "atemp", "hr", "cad", "battery"):
        if f in std_names:
            cfg = indicators.get(std_keys_map[f], {})
            src = cfg.get("source", "gpx")
            samples = _get_cache_samples(f, src)
            if samples:
                std_field_arrs.append(resolve_column(
                    batch_ctx, samples, f, cfg,
                    active_time_mapper=eff_fit_mapper if src == 'fit' else None,
                    timeline=video_timeline))
            elif resolve_cache_value is not None:
                std_field_arrs.append([resolve_cache_value(f, src, dt, std_keys_map[f]) for dt in batch_ctx.dts])
            else:
                std_field_arrs.append([None] * n_frames)
        else:
            std_field_arrs.append([None] * n_frames)
    t_std_ms = (time.perf_counter() - t0_std) * 1000.0
    _progress("standard fields")
    hud_profile.stop(_hp_stage)

    # Heading is derived once per source and interpolated with circular
    # semantics only when a future heading consumer is enabled in the layout.
    _hp_stage = hud_profile.start("tc.heading")
    t0_heading = time.perf_counter()
    heading_arr: list[Optional[float]] = [None] * n_frames
    compass_heading_arr: list[Optional[float]] = [None] * n_frames
    map_heading_arr: list[Optional[float]] = [None] * n_frames
    if "heading" in std_names:
        def _heading_array(key: str) -> list[Optional[float]]:
            _hh = hud_profile.start("tc.heading." + key)
            try:
                return _heading_array_impl(key)
            finally:
                hud_profile.stop(_hh)

        def _heading_array_impl(key: str) -> list[Optional[float]]:
            if key in _pending_set:
                return [None] * n_frames
            heading_cfg = indicators.get(key, {})
            if key == 'track_map':
                samples = precomputed_map_headings if precomputed_map_headings is not None else map_headings(gps_trk, heading_cfg.get('map_rotation_smoothing_s', 0))
                return _vectorize_heading(samples, target_dts, target_ts_arr, ref_dt) if samples else [None] * n_frames
            if key == "compass":
                from src.telemetry_compass_hybrid import hybrid_enabled
                if hybrid_enabled(heading_cfg):
                    from src.telemetry_compass_hybrid import sample_array, sample_hybrid_axis, timestamp
                    prepared = _get_field_samples().get("compass_hybrid_samples")
                    if prepared is not None and len(prepared):
                        sampled = sample_hybrid_axis(sample_array(prepared), timestamp(ref_dt) + target_ts_arr)
                        return [float(v) if np.isfinite(v) else None for v in sampled]
                    if resolve_cache_value is not None:
                        heading_src = heading_cfg.get("source", "gpmf")
                        return [
                            resolve_cache_value("heading", heading_src, dt, key)
                            for dt in batch_ctx.dts
                        ]
            heading_src = heading_cfg.get("source", "gpmf")
            heading_samples = _get_cache_samples("heading", heading_src, key)
            if heading_samples:
                if key == "track_map":
                    smooth_s = float(heading_cfg.get("map_rotation_smoothing_s", 0.0) or 0.0)
                    if smooth_s > 0.0:
                        from src.telemetry_heading import smooth_heading_samples
                        heading_samples = smooth_heading_samples(heading_samples, smooth_s)
                return _vectorize_heading(
                    heading_samples, target_dts, target_ts_arr, ref_dt
                )
            if resolve_cache_value is not None:
                return [
                    resolve_cache_value("heading", heading_src, dt, key)
                    for dt in batch_ctx.dts
                ]
            return [None] * n_frames

        heading_key = next((key for key in heading_keys if key not in ("track_map", "compass")), None)
        if heading_key is not None:
            heading_arr = _heading_array(heading_key)
        elif "compass" in heading_keys:
            _hp = hud_profile.start("tc.ind:compass")
            compass_heading_arr = _heading_array("compass")
            hud_profile.stop(_hp, frames=n_frames,
                             valid=sum(1 for v in compass_heading_arr if v is not None))
            heading_arr = compass_heading_arr
        if "compass" in heading_keys and heading_key is not None:
            _hp = hud_profile.start("tc.ind:compass")
            compass_heading_arr = _heading_array("compass")
            hud_profile.stop(_hp, frames=n_frames,
                             valid=sum(1 for v in compass_heading_arr if v is not None))
        if "track_map" in heading_keys:
            map_heading_arr = _heading_array("track_map")
    t_heading_ms = (time.perf_counter() - t0_heading) * 1000.0
    _progress("heading")
    hud_profile.stop(_hp_stage)

    # Slope is an already-derived, causal STEP stream.  No renderer performs
    # slope math; this stage only places the canonical field in the cache when
    # a future layout explicitly binds ``slope_text``.
    t0_slope = time.perf_counter()
    slope_arr: list[Optional[float]] = [None] * n_frames
    slope_cfg = indicators.get("slope_text", {}) if isinstance(indicators.get("slope_text"), dict) else {}
    slope_src = slope_cfg.get("source", "gpmf")
    slope_samples = _get_cache_samples("slope", slope_src)
    if not slope_samples:
        slope_samples = _get_cache_samples("slope", "gpmf") or _get_cache_samples("slope", "fit")
    if slope_samples:
        slope_arr = _vectorize_step(
            slope_samples, target_dts, target_ts_arr, ref_dt
        )
    t_slope_ms = (time.perf_counter() - t0_slope) * 1000.0
    _progress("slope")

    # 6. Active FIT Fields
    _hp_stage = hud_profile.start("tc.fit_fields", fields=len(active_fit))
    t0_fit = time.perf_counter()
    fit_field_arrs: list[list] = []
    for name in active_fit:
        _hp = hud_profile.start("tc.ind:fit_" + name + "_text",
                                enabled=bool(indicators.get(f'fit_{name}_text', {}).get("enabled", True)))
        samples = fit.get(name) or _get_cache_samples(name, "fit")
        if samples:
            cfg = indicators.get(f'fit_{name}_text', {})
            fit_field_arrs.append(resolve_column(
                batch_ctx, samples, name, cfg,
                active_time_mapper=eff_fit_mapper,
                timeline=video_timeline))
        else:
            fit_field_arrs.append([None] * n_frames)
        hud_profile.stop(_hp, samples=len(samples or []), frames=n_frames)
    hud_profile.stop(_hp_stage)
    t_fit_ms = (time.perf_counter() - t0_fit) * 1000.0
    _progress("FIT fields", 2)

    # 7. Dynamic IMU Fields
    t0_imu = time.perf_counter()
    dynamic_field_arrs: list[list] = []
    for key in dynamic_keys:
        field_name = imu_fields[key][0]
        cfg = indicators.get(key, {})
        src = cfg.get("source", "gpmf")
        samples = _get_cache_samples(field_name, src)
        if samples:
            dynamic_field_arrs.append(_vectorize_step(samples, target_dts, target_ts_arr, ref_dt))
        else:
            dynamic_field_arrs.append([None] * n_frames)
    t_imu_ms = (time.perf_counter() - t0_imu) * 1000.0
    _progress("IMU fields")

    _hp_stage = hud_profile.start("tc.lean")
    # 7b. Lean consumers (ETAP 2E).  Mirrors the reference path exactly:
    #   source == "gyro"  -> value = interpolate_roll(precomputed roll timeline, t) [deg]
    #   source == "grade" -> value = slope sample [%] (renderer applies atan)
    # The roll timeline is computed once via the shared worker contract
    # (``_worker_lean_roll``), so preview and final share one deterministic
    # complementary-filter result.
    t0_lean = time.perf_counter()
    lean_field_arrs: list[list] = []
    lean_has_source: dict[str, bool] = {}
    for key in lean_keys:
        if key in _pending_set:
            lean_field_arrs.append([None] * n_frames)
            lean_has_source[key] = True
            continue
        lcfg = indicators.get(key, {})
        lsrc = str(lcfg.get("source", "gyro")).strip().lower()
        sync_s = float(lcfg.get("lean_sync_ms", 0.0) or 0.0) / 1000.0
        lean_dts = None if target_dts is None else ([dt - timedelta(seconds=sync_s) for dt in target_dts] if sync_s else target_dts)
        lean_ts = target_ts_arr - sync_s if sync_s else target_ts_arr

        if lsrc == "grade":
            s_src = lcfg.get("slope_source", "gpmf")
            s_samples = _get_cache_samples("slope", s_src)
            lean_has_source[key] = bool(s_samples)
            if s_samples:
                lean_field_arrs.append(
                    _vectorize_step(s_samples, lean_dts, lean_ts, ref_dt)
                )
            else:
                lean_field_arrs.append([None] * n_frames)
        elif lsrc.startswith("raw_gyro"):
            raw_axis = lsrc.split("_")[-1]
            if raw_axis not in ("x", "y", "z"):
                raw_axis = "z"
            smooth_s = float(lcfg.get("lean_smoothing_s", 0.0) or 0.0)
            fs = _get_field_samples()
            lt = fs.get("lean_timelines") or {}
            timeline = lt.get(f"raw_gyro_{raw_axis}_{smooth_s:.2f}") or lt.get(key) or []
            lean_has_source[key] = bool(timeline)
            if timeline:
                lean_field_arrs.append(_vectorize_linear_roll(timeline, lean_dts, lean_ts, ref_dt))
            elif resolve_cache_value is not None:
                _l_dts = [dt - timedelta(seconds=sync_s) for dt in batch_ctx.dts] if (lean_dts is None and sync_s) else (batch_ctx.dts if lean_dts is None else lean_dts)
                lean_field_arrs.append([
                    resolve_cache_value(f"raw_gyro_{raw_axis}", "gpmf", dt, key)
                    for dt in _l_dts
                ])
            else:
                lean_field_arrs.append([None] * n_frames)
        else:
            axis = str(lcfg.get("axis", "y")).strip().lower()
            if axis not in ("x", "y", "z"):
                axis = "y"
            smooth_s = float(lcfg.get("lean_smoothing_s", 0.0) or 0.0)
            timeline: list = []
            if field_samples is not None:
                lt = field_samples.get("lean_timelines") or {}
                timeline = lt.get(f"{axis}_{smooth_s:.2f}") or lt.get(key) or []
            else:
                try:
                    from src.ffmpeg.worker_cache import _worker_lean_roll
                    timeline = _worker_lean_roll(axis, smooth_s)
                except Exception:
                    timeline = []
            lean_has_source[key] = bool(timeline)
            if timeline:
                lean_field_arrs.append(
                    _vectorize_linear_roll(timeline, lean_dts, lean_ts, ref_dt)
                )
            elif resolve_cache_value is not None:
                if getattr(resolve_cache_value, "__name__", "") == "_resolve_cache_value":
                    fs = _get_field_samples()
                    has_imu = any(fs.get(f"{p}_{a}_samples") for p in ("accel", "gyro") for a in ("x", "y", "z"))
                    if not has_imu:
                        lean_field_arrs.append([None] * n_frames)
                        continue
                _l_dts = [dt - timedelta(seconds=sync_s) for dt in batch_ctx.dts] if (lean_dts is None and sync_s) else (batch_ctx.dts if lean_dts is None else lean_dts)
                lean_field_arrs.append([
                    resolve_cache_value(f"lean_roll_{axis}", "gpmf", dt, key)
                    for dt in _l_dts
                ])
            else:
                lean_field_arrs.append([None] * n_frames)
    t_lean_ms = (time.perf_counter() - t0_lean) * 1000.0
    hud_profile.stop(_hp_stage, keys=list(lean_keys))
    if lean_keys and not skip_prepare_contract_note:
        print(f"[HUD PREP LEAN] stage=lean_vectorize keys={lean_keys} frames={n_frames} elapsed_ms={t_lean_ms:.2f}", flush=True)
    _progress("lean fields")

    # 8. Record / Direct Columnar Assembly
    _hp_stage = hud_profile.start("tc.records", frames=n_frames)
    t0_records = time.perf_counter()
    activity_start_dt = None
    if fit_data:
        fit_pts = fit_data.get("distance") or fit_data.get("speed") or fit_data.get("track")
        if fit_pts:
            activity_start_dt = fit_pts[0][0]
    if activity_start_dt is None and gpx_track_samples:
        activity_start_dt = gpx_track_samples[0][0]

    active_mapper = None
    if isinstance(fit_data, dict):
        active_mapper = fit_data.get("active_time_mapper")
    if active_mapper is None and fit_data is not None:
        active_mapper = getattr(fit_data, "active_time_mapper", None)

    num_std = len(std_field_arrs)
    num_fit = len(fit_field_arrs)
    num_dyn = len(dynamic_field_arrs)
    num_lean = len(lean_field_arrs)
    active_ind_keys = list(ind_arrs.keys())

    if return_columnar and n_frames > 0:
        _hp = hud_profile.start("tc.records.columnar_vec")
        f_idx_arr = np.arange(frame_start, frame_stop, dtype=np.int64)
        if _vt_clip_idx is not None and _vt_local_frames is not None and target_fps > 0:
            clip_anchors = np.array(
                [
                    float(c.activity_start_s) if c.activity_start_s is not None else float(c.global_start_s)
                    for c in video_timeline.clips
                ],
                dtype=np.float64,
            )
            clip_lstarts = np.array([float(c.local_start_s) for c in video_timeline.clips], dtype=np.float64)
            el_arr = np.maximum(
                0.0,
                clip_anchors[_vt_clip_idx] + (_vt_local_frames / float(target_fps)) - clip_lstarts[_vt_clip_idx],
            )
        elif target_fps > 0:
            el_arr = (f_idx_arr * int(update_rate_step)) / float(target_fps)
        else:
            el_arr = np.zeros(n_frames, dtype=np.float64)

        t_us_vec = batch_ctx.us
        act_el_arr: Optional[np.ndarray] = None
        if active_mapper is not None:
            from src.telemetry_active_time import ActiveTimeMapper
            if type(active_mapper) is ActiveTimeMapper:
                from src.telemetry_presentation_batch import _active_mapper_seconds
                try:
                    act_cand = _active_mapper_seconds(active_mapper, t_us_vec)
                    mapper_start = getattr(active_mapper, "start_dt", None)
                    if mapper_start is not None:
                        ms_naive = mapper_start.astimezone(timezone.utc).replace(tzinfo=None) if mapper_start.tzinfo is not None else mapper_start
                        ms_us = int(np.array([ms_naive], dtype="datetime64[us]").astype(np.int64)[0])
                        wall_el = np.maximum(0.0, (t_us_vec - ms_us) / 1_000_000.0)
                        good_cand = (act_cand >= 0.0) & (act_cand <= wall_el + 5.0) & (wall_el < 2592000.0)
                        act_el_arr = np.where(good_cand, act_cand, np.where(wall_el < 2592000.0, wall_el, el_arr))
                    else:
                        act_el_arr = np.maximum(0.0, act_cand)
                except Exception:
                    act_el_arr = None
            if act_el_arr is None:
                from src.telemetry_resolver import _map_wall_to_seconds
                dts_fb = batch_ctx.dts
                out_el = np.empty(n_frames, dtype=np.float64)
                mapper_start = getattr(active_mapper, "start_dt", None)
                ms_naive = (mapper_start.replace(tzinfo=None) if mapper_start.tzinfo is not None else mapper_start) if mapper_start is not None else None
                for j in range(n_frames):
                    td = dts_fb[j]
                    act_c = _map_wall_to_seconds(active_mapper, td) if td is not None else None
                    if act_c is None:
                        out_el[j] = float(el_arr[j])
                    elif ms_naive is not None:
                        wall_e = max(0.0, (td - ms_naive).total_seconds())
                        if 0.0 <= act_c <= wall_e + 5.0 and wall_e < 2592000.0:
                            out_el[j] = act_c
                        else:
                            out_el[j] = wall_e if wall_e < 2592000.0 else float(el_arr[j])
                    else:
                        out_el[j] = max(0.0, act_c)
                act_el_arr = out_el
        elif activity_start_dt is not None:
            as_naive = activity_start_dt.astimezone(timezone.utc).replace(tzinfo=None) if activity_start_dt.tzinfo is not None else activity_start_dt
            as_us = int(np.array([as_naive], dtype="datetime64[us]").astype(np.int64)[0])
            raw_diff = (t_us_vec - as_us) / 1_000_000.0
            act_el_arr = np.where((raw_diff >= 0.0) & (raw_diff < 2592000.0), raw_diff, el_arr)
        else:
            act_el_arr = el_arr

        def _col_f64(values: Any) -> np.ndarray:
            if isinstance(values, np.ndarray):
                return np.asarray(values, dtype=np.float64)
            if not values:
                return np.full(n_frames, np.nan, dtype=np.float64)
            try:
                return np.asarray(values, dtype=np.float64)
            except (TypeError, ValueError):
                return np.array([float(v) if v is not None else np.nan for v in values], dtype=np.float64)

        col_dist = _col_f64(dist_arr)
        col_act_dist = _col_f64(act_dist_arr) if act_dist_arr is not dist_arr else col_dist
        eff_act_d = np.where(np.isnan(col_act_dist), col_dist, col_act_dist)
        with np.errstate(divide="ignore", invalid="ignore"):
            avg_spd_arr = np.where(
                (act_el_arr > 0.0) & np.isfinite(eff_act_d) & (eff_act_d > 0.0),
                (eff_act_d / act_el_arr) * 3.6,
                0.0,
            )
        cur_pos_arr = (
            f_idx_arr.astype(np.float64) / float(max(1, total_frames - 1))
            if total_frames > 1
            else np.zeros(n_frames, dtype=np.float64)
        )

        columns: dict[str, np.ndarray] = {
            "speed": _col_f64(speed_arr),
            "dist": col_dist,
            "alt": _col_f64(alt_arr),
            "iso": _col_f64(iso_arr),
            "exposure": _col_f64(exposure_arr),
            "temp": _col_f64(temp_arr),
            "heading": _col_f64(heading_arr),
            "heading_compass": _col_f64(compass_heading_arr) if compass_heading_arr else np.full(n_frames, np.nan, dtype=np.float64),
            "map_heading": _col_f64(map_heading_arr),
            "slope": _col_f64(slope_arr),
            "current_position": cur_pos_arr,
            "elapsed_seconds": act_el_arr,
            "avg_speed_kmh": avg_spd_arr,
            "target_ts": (t_us_vec - t_us_vec[0]) / 1_000_000.0,
        }
        for i_k, key in enumerate(fit_keys):
            columns[f"fit_{key}"] = _col_f64(fit_field_arrs[i_k])
        for i_k, key in enumerate(dynamic_keys):
            columns[f"dyn_{key}"] = _col_f64(dynamic_field_arrs[i_k])
        for i_k, key in enumerate(lean_keys):
            columns[f"lean_{key}"] = _col_f64(lean_field_arrs[i_k])
        for i_k, sname in enumerate(("power", "atemp", "hr", "cad", "battery")):
            columns[f"std_{sname}"] = _col_f64(std_field_arrs[i_k])
        ind_keys_sorted = sorted(active_ind_keys)
        for key in ind_keys_sorted:
            columns[f"ind_{key}"] = _col_f64(ind_arrs[key])

        if compact_texts is not None:
            d_cache, t_cache, sec_idx = compact_texts
            columns["sec_indices"] = sec_idx
            string_tables: dict[str, Any] = {
                "date_cache": d_cache,
                "time_cache": t_cache,
                "ind_keys": ind_keys_sorted,
            }
        else:
            string_tables = {
                "dates": date_texts or [],
                "times": time_texts or [],
                "ind_keys": ind_keys_sorted,
            }
        col_base_dt = datetime.fromtimestamp(int(t_us_vec[0]) / 1_000_000.0, tz=timezone.utc).replace(tzinfo=None)
        if progress_cb:
            progress_cb(_progress_total, _progress_total, "frame records")
        hud_profile.stop(_hp)
        records = None
    else:
        _hp = hud_profile.start("tc.records.elapsed")
        elapsed_secs_arr = [
            video_timeline.frame_to_activity_elapsed(
                i * update_rate_step, target_fps
            )
            if video_timeline is not None and getattr(video_timeline, "clip_count", 0)
            else (i * update_rate_step) / target_fps if target_fps > 0 else 0.0
            for i in frame_indices
        ]
        hud_profile.stop(_hp)
        _hp = hud_profile.start("tc.records.loop")
        if target_dts is None:
            target_dts = batch_ctx.dts
        if date_texts is None or time_texts is None:
            d_cache, t_cache, sec_idx = compact_texts
            sec_list = sec_idx.tolist()
            date_texts = [d_cache[s] for s in sec_list]
            time_texts = [t_cache[s] for s in sec_list]
        records = []

        for j, i in enumerate(frame_indices):
            ind_vals = {k: ind_arrs[k][j] for k in active_ind_keys}

            dist_m = dist_arr[j]
            el_s = elapsed_secs_arr[j]
            td = target_dts[j]
            if active_mapper is not None and td is not None:
                from src.telemetry_resolver import _map_wall_to_seconds
                act_candidate = _map_wall_to_seconds(active_mapper, td)
                if act_candidate is None:
                    act_el_s = el_s
                else:
                    mapper_start = getattr(active_mapper, "start_dt", None)
                    if mapper_start is not None:
                        _ms_sd = mapper_start.replace(tzinfo=None) if mapper_start.tzinfo is not None else mapper_start
                        _ms_td = td.replace(tzinfo=None) if td.tzinfo is not None else td
                        wall_el = max(0.0, (_ms_td - _ms_sd).total_seconds())
                        if 0.0 <= act_candidate <= wall_el + 5.0 and wall_el < 2592000.0:
                            act_el_s = act_candidate
                        else:
                            act_el_s = wall_el if wall_el < 2592000.0 else el_s
                    else:
                        act_el_s = max(0.0, act_candidate)
            elif activity_start_dt is not None and td is not None:
                _act_sd = activity_start_dt.replace(tzinfo=None) if activity_start_dt.tzinfo is not None else activity_start_dt
                _act_td = td.replace(tzinfo=None) if td.tzinfo is not None else td
                raw_diff = (_act_td - _act_sd).total_seconds()
                act_el_s = raw_diff if 0.0 <= raw_diff < 2592000.0 else el_s
            else:
                act_el_s = el_s
            act_d_m = act_dist_arr[j] if (act_dist_arr and j < len(act_dist_arr) and act_dist_arr[j] is not None) else dist_m
            avg_spd = (act_d_m / act_el_s) * 3.6 if (act_el_s > 0 and act_d_m is not None and act_d_m > 0) else 0.0
            cur_pos = i / max(1, total_frames - 1) if total_frames > 1 else 0.0

            std_v = tuple(std_field_arrs[f][j] for f in range(num_std))
            fit_v = tuple(fit_field_arrs[f][j] for f in range(num_fit))
            dyn_v = tuple(dynamic_field_arrs[f][j] for f in range(num_dyn))
            lean_v = tuple(lean_field_arrs[f][j] for f in range(num_lean))

            records.append(_FrameRec(
                date_text=date_texts[j],
                time_text=time_texts[j],
                speed_value=speed_arr[j],
                distance_m=dist_m,
                alt_value=alt_arr[j],
                iso_value=iso_arr[j],
                exposure_value=exposure_arr[j],
                temp_value=temp_arr[j],
                heading_value=heading_arr[j],
                map_heading_value=map_heading_arr[j],
                compass_heading_value=compass_heading_arr[j] if compass_heading_arr else None,
                slope_value=slope_arr[j],
                indicator_values=ind_vals,
                fit_vals=fit_v,
                dynamic_vals=dyn_v,
                lean_vals=lean_v,
                std_vals=std_v,
                current_position=cur_pos,
                elapsed_seconds=act_el_s,
                avg_speed_kmh=avg_spd,
                target_dt=target_dts[j],
            ))
            if progress_cb:
                progress_cb(min(_progress_done + j + 1, _progress_total), _progress_total, "frame records")
        hud_profile.stop(_hp)
    t_records_ms = (time.perf_counter() - t0_records) * 1000.0
    hud_profile.stop(_hp_stage)

    t_total_ms = (time.perf_counter() - t_start) * 1000.0

    if subtimer_dict is not None:
        subtimer_dict.update({
            "build_frame_times": t_timeline_ms,
            "build_step_fields": t_std_ms,
            "build_linear_fields": t_linear_ms,
            "build_dynamic_fit": t_fit_ms,
            "build_gpmf": t_gpmf_ms,
            "build_imu": t_imu_ms,
            "build_lean": t_lean_ms,
            "build_heading": t_heading_ms,
            "build_slope": t_slope_ms,
            "build_gps": t_static_ms,
            "build_distance": t_linear_ms * 0.33,
            "build_frame_rec": t_records_ms,
            "build_other": max(0.0, t_total_ms - (t_timeline_ms + t_std_ms + t_linear_ms + t_fit_ms + t_gpmf_ms + t_imu_ms + t_lean_ms + t_static_ms + t_records_ms)),
            "build_total_ms": t_total_ms,
        })

    if records is not None:
        memory_bytes = (
            sys.getsizeof(records)
            + sum(sys.getsizeof(r) for r in records)
            + sys.getsizeof(_Static) + 512
        )
    else:
        memory_bytes = sum(v.nbytes for v in columns.values())
    _hp_stage = hud_profile.start("tc.auto_ranges")
    if precomputed_auto_ranges is not None:
        auto_ranges = precomputed_auto_ranges
    else:
        from src.indicators.frame_data import compute_indicator_auto_ranges
        auto_ranges = compute_indicator_auto_ranges(
            layout,
            speed_samples=speed_samples,
            speed_3d_samples=speed_3d_s,
            track_samples=track_samples,
            track_3d_samples=track_3d_s,
            alt_samples=alt_samples,
            iso_samples=iso_s,
            exposure_samples=exposure_s,
            temperature_samples=temp_s,
            gpx_speed_samples=gpx_spd,
            gpx_speed_3d_samples=gpx_spd_3d,
            gpx_track_samples=gpx_trk,
            gpx_track_3d_samples=gpx_trk_3d,
            gpx_alt_samples=gpx_alt,
            gpx_power_samples=gpx_power_samples,
            gpx_atemp_samples=gpx_atemp_samples,
            gpx_hr_samples=gpx_hr_samples,
            gpx_cad_samples=gpx_cad_samples,
            fit_data=fit,
        )
    hud_profile.stop(_hp_stage)
    indicator_availability = layout.get("_indicator_availability")
    if indicator_availability is None:
        from src.indicators.availability import get_effective_indicator_availability
        indicator_availability = get_effective_indicator_availability(
            layout,
            speed_samples=speed_samples,
            speed_3d_samples=speed_3d_s,
            track_samples=track_samples,
            track_3d_samples=track_3d_s,
            alt_samples=alt_samples,
            iso_samples=iso_s,
            exposure_samples=exposure_s,
            temperature_samples=temp_s,
            gpx_speed_samples=gpx_spd,
            gpx_speed_3d_samples=gpx_spd_3d,
            gpx_track_samples=gpx_trk,
            gpx_track_3d_samples=gpx_trk_3d,
            gpx_alt_samples=gpx_alt,
            gpx_power_samples=gpx_power_samples,
            gpx_atemp_samples=gpx_atemp_samples,
            gpx_hr_samples=gpx_hr_samples,
            gpx_cad_samples=gpx_cad_samples,
            fit_data=fit,
            gps_track=gps_trk,
            available_fit_fields=fit_field_plan.get("discovered_fit_fields") if fit_field_plan else None,
            start_dt_utc=start_dt_utc,
            video_timeline=video_timeline,
        )
    # The load stage passes prepared Lean timelines rather than the large raw
    # IMU arrays. Availability must follow the values actually prepared here.
    indicator_availability = dict(indicator_availability or {})
    _is_partial_slice = (frame_start > 0 or frame_stop < total_frames)
    for key, values in zip(lean_keys, lean_field_arrs):
        if key in _pending_set:
            indicator_availability[key] = True
        elif _is_partial_slice and lean_has_source.get(key, False):
            indicator_availability[key] = True
        else:
            indicator_availability[key] = any(v is not None and math.isfinite(float(v)) for v in values)

    if records is None:
        from src.render_telemetry_cache import RenderTelemetryCache, RenderTelemetryStatic
        out_static = RenderTelemetryStatic(
            max_distance_m=max_distance_m, max_speed_kmh=max_speed_kmh,
            min_alt=min_alt, max_alt=max_alt, chart_data=chart_data or {},
            gps_track=gps_trk, start_dt_utc=start_dt_utc, fit_keys=fit_keys,
            fit_units=fit_units, fit_labels=fit_labels,
            remaining_extra=remaining_extra, dynamic_keys=dynamic_keys,
            dynamic_meta=dynamic_meta, lean_keys=lean_keys,
            lean_units=lean_units, lean_labels=lean_labels,
            std_names=std_names,
            heading_keys=heading_keys, heading_units=heading_units,
            heading_labels=heading_labels,
            slope_keys=slope_keys, slope_units=slope_units,
            slope_labels=slope_labels,
            auto_ranges=auto_ranges,
            indicator_availability=indicator_availability,
        )
        hud_profile.stop(_hp_total, memory_bytes=memory_bytes, fit_fields=len(active_fit),
                         skipped_disabled=list(skipped_fit_keys), empty_sources=list(empty_source_keys),
                         columnar_direct=True)
        if batch_ctx.stats["fallback"] or batch_ctx.stats["scalar"]:
            print(f"[HUD PREP BATCH] columns_batch={batch_ctx.stats['batch']} "
                  f"columns_scalar={batch_ctx.stats['scalar']} "
                  f"fallback={batch_ctx.stats['fallback']} frames={n_frames}", flush=True)
        if (skipped_fit_keys or empty_source_keys) and not skip_prepare_contract_note:
            print(f"[HUD PREP COLUMNS] fit_columns={len(active_fit)} skipped_disabled={skipped_fit_keys} "
                  f"empty_sources={empty_source_keys} frames={n_frames}", flush=True)
        rcache = RenderTelemetryCache(
            frames=n_frames,
            fps=float(target_fps),
            base_dt=col_base_dt,
            tz_offset_hours=0,
            columns=columns,
            string_tables=string_tables,
            static=out_static,
            build_ms=t_total_ms,
            memory_bytes=memory_bytes,
            resolver_calls=len(active_fit) * n_frames,
            interpolation_calls=3 * n_frames,
            gpmf_lookups=3 * n_frames,
        )
        rcache._batch_ctx = batch_ctx
        return rcache

    static = _Static(
        max_distance_m=max_distance_m, max_speed_kmh=max_speed_kmh,
        min_alt=min_alt, max_alt=max_alt, chart_data=chart_data or {},
        gps_track=gps_trk, start_dt_utc=start_dt_utc, fit_keys=fit_keys,
        fit_units=fit_units, fit_labels=fit_labels,
        remaining_extra=remaining_extra, dynamic_keys=dynamic_keys,
        dynamic_meta=dynamic_meta, lean_keys=lean_keys,
        lean_units=lean_units, lean_labels=lean_labels,
        std_names=std_names,
        heading_keys=heading_keys, heading_units=heading_units,
        heading_labels=heading_labels,
        slope_keys=slope_keys, slope_units=slope_units,
        slope_labels=slope_labels,
        auto_ranges=auto_ranges,
        indicator_availability=indicator_availability,
    )
    hud_profile.stop(_hp_total, memory_bytes=memory_bytes, fit_fields=len(active_fit),
                     skipped_disabled=list(skipped_fit_keys), empty_sources=list(empty_source_keys))
    if batch_ctx.stats["fallback"] or batch_ctx.stats["scalar"]:
        print(f"[HUD PREP BATCH] columns_batch={batch_ctx.stats['batch']} "
              f"columns_scalar={batch_ctx.stats['scalar']} "
              f"fallback={batch_ctx.stats['fallback']} frames={n_frames}", flush=True)
    if skipped_fit_keys or empty_source_keys:
        print(f"[HUD PREP COLUMNS] fit_columns={len(active_fit)} skipped_disabled={skipped_fit_keys} "
              f"empty_sources={empty_source_keys} frames={n_frames}", flush=True)
    return TelemetryFrameCache(
        records, static, t_total_ms, memory_bytes,
        len(active_fit) * n_frames, 3 * n_frames, 3 * n_frames,
    )


def _same_value(a: Any, b: Any) -> bool:
    """Exact deep equality where NaN equals NaN (verification helper)."""
    if isinstance(a, float) and isinstance(b, float):
        return a == b or (a != a and b != b)
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        try:
            return bool(np.array_equal(np.asarray(a), np.asarray(b), equal_nan=True))
        except TypeError:
            return bool(np.array_equal(np.asarray(a), np.asarray(b)))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_value(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return type(a) is type(b) and len(a) == len(b) and all(_same_value(x, y) for x, y in zip(a, b))
    if type(a) is not type(b):
        return False
    if hasattr(a, "__slots__") and hasattr(a, "__dataclass_fields__"):
        return all(_same_value(getattr(a, f), getattr(b, f)) for f in a.__dataclass_fields__)
    return a == b


def compare_telemetry_caches(reference: TelemetryFrameCache, candidate: TelemetryFrameCache) -> dict[str, Any]:
    """Compare every record, every lookup dict and the static part of two caches."""
    frames = len(reference.records)
    record_mismatches: list[int] = []
    lookup_mismatches: list[int] = []
    for idx in range(frames):
        if not _same_value(reference.records[idx], candidate.records[idx]):
            record_mismatches.append(idx)
        if not _same_value(reference.lookup(idx), candidate.lookup(idx)):
            lookup_mismatches.append(idx)
    return {
        "frames": frames,
        "candidate_frames": len(candidate.records),
        "record_mismatches": len(record_mismatches),
        "record_mismatch_first": record_mismatches[:20],
        "lookup_mismatches": len(lookup_mismatches),
        "lookup_mismatch_first": lookup_mismatches[:20],
        "static_equal": _same_value(reference.static, candidate.static),
    }
