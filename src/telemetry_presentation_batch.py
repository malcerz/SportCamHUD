"""Batch (NumPy) form of ``resolve_current_presentation`` for precompute columns.

``build_telemetry_cache`` resolves every per-frame column by calling the scalar
``telemetry_resolver.resolve_current_presentation`` once per frame (~10-25 us
each, ~1M calls for a 56k-frame DJI recording).  This module resolves one whole
column at once with ``searchsorted`` and vector arithmetic.

The batch path is a branch-for-branch replica of the scalar resolver:

* ``interpolate_presentation_value``  (STEP, native-precision STEP, quantized
  change-event ramps, gap-gated linear ramps);
* ``NumericPresentationPlan.value_at`` generic linear branch and its
  ``monotonic_depletion`` branch (the plan itself is built by the real
  ``numeric_presentation_plan``; only the per-frame evaluation is vectorised).

``format_local_texts`` / ``target_seconds`` give the timeline stage the same
strings / seconds as the per-frame loops (one ``strftime`` per unique second).

Every input the replica cannot reproduce exactly (unknown time-mapper classes,
unsorted or non-datetime samples, non-numeric values, the debug env) is
handed back to the untouched scalar resolver, per column or per frame, so the
result is always value- and type-identical to the scalar loop.  Time is handled
as integer microseconds; ``timedelta.total_seconds()`` is ``us / 10**6`` with a
single rounding, which ``us / 1e6`` in float64 reproduces bit for bit.

``SPORTCAMHUD_PRESENTATION_BATCH=0`` restores the scalar loop everywhere.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np

from src.telemetry_resolver import (
    _map_wall_to_seconds,
    _normalize_datetime,
    _presentation_meta,
    _quantized_change_timeline,
    _uses_quantized_events,
    canonical_telemetry_field,
    field_semantics,
    interpolation_policy,
    numeric_presentation_plan,
    presentation_default_precision,
    resolve_current_presentation,
    resolve_presentation_precision,
)

_SPEED_FIELDS = ("speed", "enhanced_speed", "ground_speed")
_DISTANCE_FIELDS = ("distance", "dist", "track")
_DEPLETION_BATTERY = ("garmin_battery_percent", "gopro_battery")
_GAP_MULTIPLIER = 5.0


class _Unsupported(Exception):
    """The replica cannot reproduce this column exactly; use the scalar loop."""


def batch_enabled() -> bool:
    from src.sc_h_env import sc_h_env

    return (
        os.environ.get("SPORTCAMHUD_PRESENTATION_BATCH", "1") != "0"
        and sc_h_env("PRESENTATION_INTERP_DEBUG") != "1"
    )


_DATETIME_SLICE = 2048


def _datetimes_to_us(values) -> np.ndarray:
    """Naive-UTC datetimes -> int64 microseconds; anything else is unsupported."""
    seq = list(values)
    for i, value in enumerate(seq):
        if type(value) is not datetime:
            raise _Unsupported("non-datetime timestamp")
        if value.tzinfo is not None:
            seq[i] = _normalize_datetime(value)
    # In slices: one conversion of the 64 thousand DJI samples kept the interpreter for ~90 ms per
    # series and the GUI stood still while the first preview was prepared (P10.61F2).
    out = np.empty(len(seq), dtype="datetime64[us]")
    for i in range(0, len(seq), _DATETIME_SLICE):
        out[i:i + _DATETIME_SLICE] = np.array(seq[i:i + _DATETIME_SLICE], dtype="datetime64[us]")
    return out.astype(np.int64)


def _one_us(value) -> int:
    norm = _normalize_datetime(value)
    if type(norm) is not datetime:
        raise _Unsupported("non-datetime anchor")
    return int(np.array([norm], dtype="datetime64[us]").astype(np.int64)[0])


def _put(out: np.ndarray, mask: np.ndarray, value) -> None:
    """Assign one object to every ``mask`` slot (never broadcast a sequence)."""
    count = int(np.count_nonzero(mask))
    if count:
        box = np.empty(1, dtype=object)
        box[0] = value
        out[mask] = np.repeat(box, count)


class _Series:
    """Sample series prepared once per build (arrays are shared by columns)."""

    __slots__ = ("samples", "n", "ts", "_raw", "_f", "_dts", "mapped", "q", "_has_nan")

    def __init__(self, samples):
        self.samples = samples
        backing = getattr(samples, "_arr", None)
        if (
            backing is not None
            and not getattr(samples, "_mutated", False)
            and getattr(backing, "ndim", 0) == 2
            and backing.shape[1] >= 2
        ):
            arr = np.asarray(backing, dtype=np.float64)
            self.n = len(arr)
            self.ts = np.rint(arr[:, 0] * 1_000_000.0).astype(np.int64)
            if self.n > 1 and bool(np.any(self.ts[1:] < self.ts[:-1])):
                raise _Unsupported("unsorted samples")
            self._f = np.asarray(arr[:, 1], dtype=np.float64)
            self._has_nan = bool(np.any(np.isnan(self._f)))
            self._raw: Optional[np.ndarray] = None
            self._dts: Optional[list] = None
        else:
            self.n = len(samples)
            dts = [s[0] for s in samples]
            self._dts = dts
            self.ts = _datetimes_to_us(dts)
            if self.n > 1 and bool(np.any(self.ts[1:] < self.ts[:-1])):
                raise _Unsupported("unsorted samples")
            raw = np.empty(self.n, dtype=object)
            for i, sample in enumerate(samples):
                raw[i] = sample[1]
            self._raw = raw
            self._f = None
            self._has_nan = False
        self.mapped: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        self.q: dict[str, Any] = {}

    @property
    def dts(self) -> list:
        if self._dts is None:
            from datetime import timezone as _tz
            utc = _tz.utc
            self._dts = [
                datetime.fromtimestamp(int(u) / 1_000_000.0, tz=utc).replace(tzinfo=None)
                for u in self.ts.tolist()
            ]
        return self._dts

    @property
    def raw(self) -> np.ndarray:
        if self._raw is None:
            f = self._f
            raw = np.empty(self.n, dtype=object)
            if self._has_nan:
                raw[:] = [None if (v != v) else v for v in f.tolist()]
            else:
                raw[:] = f.tolist()
            self._raw = raw
        return self._raw

    def floats(self) -> np.ndarray:
        if self._f is None:
            try:
                self._f = np.array([float(v) for v in self._raw], dtype=np.float64)
            except (TypeError, ValueError, OverflowError):
                raise _Unsupported("non-numeric values") from None
        return self._f

    def mapped_seconds(self, mapper, indices: np.ndarray):
        """Active/global seconds of sample ``indices`` (lazy, per mapper)."""
        entry = self.mapped.get(id(mapper))
        if entry is None:
            entry = (np.zeros(self.n, dtype=np.float64), np.zeros(self.n, dtype=bool),
                     np.zeros(self.n, dtype=bool))
            self.mapped[id(mapper)] = entry
        seconds, valid, done = entry
        todo = np.unique(indices)
        todo = todo[~done[todo]]
        if todo.size:
            dts = self.dts
            for i in todo.tolist():
                value = _map_wall_to_seconds(mapper, dts[i])
                done[i] = True
                if value is not None:
                    seconds[i] = float(value)
                    valid[i] = True
        return seconds, valid


class BatchContext:
    """Target grid + per-build series cache shared by all columns."""

    def __init__(self, target_dts, *, target_us: Optional[np.ndarray] = None):
        self._dts = target_dts
        self.n = len(target_us) if target_us is not None else len(target_dts)
        self.series: dict[int, tuple[Any, _Series]] = {}
        self.stats = {"batch": 0, "scalar": 0, "fallback": []}
        self.enabled = batch_enabled()
        self._us: Optional[np.ndarray] = target_us
        self._naive: Optional[bool] = True if target_us is not None else None

    @property
    def dts(self):
        if self._dts is None:
            from datetime import timezone as _tz
            utc = _tz.utc
            self._dts = [
                datetime.fromtimestamp(int(u) / 1_000_000.0, tz=utc).replace(tzinfo=None)
                for u in self._us.tolist()
            ]
        return self._dts

    @property
    def naive(self) -> bool:
        """True when every target is a naive datetime (grid == wall clock)."""
        if self._naive is None:
            self._naive = all(d.tzinfo is None for d in self.dts)
        return self._naive

    @property
    def us(self) -> np.ndarray:
        """Target grid as int64 microseconds, converted on first use only."""
        if self._us is None:
            self._us = _datetimes_to_us(self.dts)
        return self._us

    def prepared(self, samples) -> _Series:
        entry = self.series.get(id(samples))
        if entry is None or entry[0] is not samples:
            entry = (samples, _Series(samples))
            self.series[id(samples)] = entry
        return entry[1]


def resolve_column(
    ctx: BatchContext, samples, field, cfg=None, *,
    active_time_mapper=None, timeline=None,
) -> list:
    """Equivalent of ``[resolve_current_presentation(...) for dt in target_dts]``."""
    def scalar(k: int):
        return resolve_current_presentation(
            samples, ctx.dts[k], field, cfg,
            active_time_mapper=active_time_mapper, timeline=timeline)

    if ctx.enabled and samples and ctx.n:
        try:
            out = _resolve_vector(ctx, samples, field, cfg, active_time_mapper, timeline, scalar)
        except Exception as exc:  # unsupported input or unforeseen data: exact scalar loop
            ctx.stats["fallback"].append((str(field), f"{type(exc).__name__}: {exc}"))
        else:
            ctx.stats["batch"] += 1
            return out
    ctx.stats["scalar"] += 1
    return [scalar(k) for k in range(ctx.n)]


def _resolve_vector(ctx, samples, field, cfg, active_time_mapper, timeline, scalar) -> list:
    field = canonical_telemetry_field(field)
    cfg = cfg or {}
    precision = resolve_presentation_precision(
        cfg, presentation_default_precision(field, cfg), field=field)
    eff_tl = timeline if timeline is not None else active_time_mapper
    canonical = canonical_telemetry_field(field)
    metadata = field_semantics(canonical)
    policy = cfg.get("interpolation_policy")
    configured_policy = str(policy or "").strip().lower()
    coverage_start = cfg.get("_presentation_video_start")

    use_plan = (
        metadata.semantic_type == "continuous"
        and metadata.presentation_strategy == "linear"
        and configured_policy != "step"
    )
    if (metadata.presentation_strategy == "monotonic_depletion"
            and precision >= 1
            and (canonical in _DEPLETION_BATTERY or coverage_start is not None)):
        use_plan = True
    if (metadata.presentation_strategy == "quantized_reconstruct"
            and configured_policy != "step"
            and (configured_policy == "linear"
                 or precision > _presentation_meta(samples, canonical)[1])):
        use_plan = True

    ser = ctx.prepared(samples)
    fb = np.zeros(ctx.n, dtype=bool)
    if use_plan:
        strategy = metadata.presentation_strategy
        plan_tl = eff_tl if eff_tl is not None else getattr(
            active_time_mapper, "timeline", active_time_mapper)
        if strategy == "monotonic_depletion":
            plan = numeric_presentation_plan(
                samples, canonical, coverage_start=coverage_start,
                coverage_end=cfg.get("_presentation_video_end"),
                timeline=plan_tl, active_time_mapper=active_time_mapper)
            out = _plan_depletion(ctx, plan, active_time_mapper, fb)
        elif strategy == "quantized_reconstruct":
            plan_timeline = plan_tl or active_time_mapper
            out = _interpolate(ctx, ser, samples, canonical, None, "linear",
                               active_time_mapper or plan_timeline, fb)
        elif strategy == "linear":
            out = _plan_linear(ctx, ser, samples, canonical, active_time_mapper, fb)
        else:
            raise _Unsupported("plan strategy")
    else:
        out = _interpolate(ctx, ser, samples, canonical, precision, policy,
                           active_time_mapper, fb)

    result = out.tolist()
    for k in np.flatnonzero(fb).tolist():
        result[k] = scalar(k)  # includes the scalar speed clamp (idempotent below)
    if field in _SPEED_FIELDS:
        for k, value in enumerate(result):
            if value is not None:
                result[k] = max(0.0, value)
    return result


def _interpolate(ctx, ser, samples, field, precision, policy, mapper, fb) -> np.ndarray:
    """Replica of ``interpolate_presentation_value`` for every frame."""
    n, ns, t = ctx.n, ser.n, ctx.us
    policy_name = interpolation_policy(field, policy)
    quant = _uses_quantized_events(samples, field)
    cadence, native_decimals = _presentation_meta(samples, field)
    seg_starts = tuple(getattr(samples, "segment_start_indices", ()) or ())
    zero_before = bool(getattr(samples, "zero_before_first", False))
    missing_gaps = bool(getattr(samples, "missing_in_gaps", False))
    trailing_after = getattr(samples, "trailing_no_fix_after", None)
    out = np.empty(n, dtype=object)
    idx = np.searchsorted(ser.ts, t, side="right")

    # idx == 0: before the first sample
    m0 = idx == 0
    if m0.any():
        if field in _SPEED_FIELDS:
            src = getattr(samples, "source_start", None)
            _put(out, m0, 0.0)
            if src is not None:
                _put(out, m0 & (t < _one_us(src)), None)
        elif zero_before and field in _DISTANCE_FIELDS:
            _put(out, m0, 0.0)
        elif field_semantics(field).presentation_strategy == "monotonic_depletion":
            _put(out, m0, None)
            src = getattr(samples, "source_start", None)
            if src is not None:
                _put(out, m0 & (t >= _one_us(src)), round(float(samples[0][1]), 2))
        else:
            _put(out, m0, None)
    # idx >= len: after the last sample
    me = idx >= ns
    if me.any():
        _put(out, me, samples[-1][1])
        if trailing_after is not None:
            _put(out, me & (t > _one_us(trailing_after)), None)

    mid = ~(m0 | me)
    if not mid.any():
        return out
    rows = np.flatnonzero(mid)
    ro = idx[rows]  # right index; left = ro - 1
    lo = ro - 1
    left_raw = ser.raw[lo]
    if missing_gaps:
        span_chk = (ser.ts[ro] - ser.ts[lo]) / 1e6
        gap_hit = np.zeros(rows.size, dtype=bool)
        if seg_starts:
            gap_hit |= np.isin(ro, np.fromiter(seg_starts, dtype=np.int64))
        if cadence is not None:
            gap_hit |= span_chk > max(1e-9, cadence * max(1.0, _GAP_MULTIPLIER))
        gap_hit &= t[rows] > ser.ts[lo]
        if gap_hit.any():
            _put(out, rows[gap_hit], None)
            keep = ~gap_hit
            if not keep.any():
                return out
            rows, ro, lo, left_raw = rows[keep], ro[keep], lo[keep], left_raw[keep]
    exact = ser.ts[lo] == t[rows]
    if quant and policy_name != "step":
        exact[:] = False
    out[rows[exact]] = left_raw[exact]
    rest = ~exact
    if not rest.any():
        return out

    try:
        requested = max(0, int(precision or 0))
    except (TypeError, ValueError, OverflowError):
        requested = 0
    if policy_name == "step" or (policy_name == "auto" and requested <= native_decimals):
        out[rows[rest]] = left_raw[rest]
        return out

    rows, ro, lo, left_raw = rows[rest], ro[rest], lo[rest], left_raw[rest]
    if quant:
        qv, qok = _quantized(ctx, ser, samples, field, rows, mapper)
        out[rows[qok]] = qv[qok]
        fb[rows[~qok]] = True
        return out

    # general gap-gated linear ramp
    lv = ser.floats()[lo]
    rv = ser.floats()[ro]
    span = (ser.ts[ro] - ser.ts[lo]) / 1e6
    hold = span <= 0.0
    if seg_starts:
        hold |= np.isin(ro, np.fromiter(seg_starts, dtype=np.int64))
    if mapper is not None:
        live = np.flatnonzero(~hold)
        if live.size:
            sec_r, ok_r = ser.mapped_seconds(mapper, ro[live])
            sec_l, ok_l = ser.mapped_seconds(mapper, lo[live])
            both = ok_r[ro[live]] & ok_l[lo[live]]
            hold[live] |= both & ((sec_r[ro[live]] - sec_l[lo[live]]) + 1e-6 < span[live])
    if cadence is not None:
        hold |= span > max(1e-9, cadence * max(1.0, _GAP_MULTIPLIER))
    hold |= ~(np.isfinite(lv) & np.isfinite(rv))
    with np.errstate(all="ignore"):
        frac = ((t[rows] - ser.ts[lo]) / 1e6) / span
        val = lv + (rv - lv) * frac
    out[rows[hold]] = left_raw[hold]
    out[rows[~hold]] = val[~hold].tolist()
    return out


def _quantized(ctx, ser, samples, field, rows, mapper):
    """Replica of ``_interpolate_quantized_change_events`` for ``rows``."""
    q = ser.q.get(field)
    if q is None:
        timeline = _quantized_change_timeline(samples, field)
        if timeline is None or not timeline.segments:
            raise _Unsupported("no quantized timeline")
        seg_first, seg_end, seg_lo, seg_hi = [], [], [], []
        ev_t, ev_vals, ev_dts = [], [], []
        for start, end, events in timeline.segments:
            if not events:
                raise _Unsupported("empty quantized segment")
            seg_first.append(events[0][0])
            seg_end.append(end)
            seg_lo.append(len(ev_t))
            for dt, value in events:
                ev_t.append(dt)
                ev_vals.append(value)
                ev_dts.append(dt)
            seg_hi.append(len(ev_t))
        first_us = _datetimes_to_us(seg_first)
        events_us = _datetimes_to_us(ev_t)
        if (len(first_us) > 1 and bool(np.any(first_us[1:] < first_us[:-1]))) or (
                len(events_us) > 1 and bool(np.any(events_us[1:] < events_us[:-1]))):
            raise _Unsupported("unordered quantized events")
        vals = np.empty(len(ev_vals), dtype=object)
        for i, v in enumerate(ev_vals):
            vals[i] = v
        try:
            fvals = np.array([float(v) for v in ev_vals], dtype=np.float64)
        except (TypeError, ValueError, OverflowError):
            raise _Unsupported("non-numeric quantized values") from None
        q = (first_us, np.array(seg_end, dtype=np.int64), np.array(seg_lo, dtype=np.int64),
             np.array(seg_hi, dtype=np.int64), events_us, vals, fvals, ev_dts)
        ser.q[field] = q
    first_us, seg_end, seg_lo, seg_hi, events_us, vals, fvals, ev_dts = q

    t = ctx.us[rows]
    seg = np.searchsorted(first_us, t, side="right") - 1
    ok = seg >= 0  # no segment yet -> scalar general branch
    res = np.empty(rows.size, dtype=object)
    g = np.searchsorted(events_us, t, side="right") - 1
    g = np.where(ok, g, 0)
    sel = np.flatnonzero(ok)
    if sel.size == 0:
        return res, ok
    gs, ss, ts_ = g[sel], seg[sel], t[sel]
    if bool(np.any(gs >= seg_hi[ss])) or bool(np.any(gs < seg_lo[ss])):
        raise _Unsupported("event outside segment")
    left_val = vals[gs]
    last_ts = ser.ts[seg_end[ss] - 1]
    nxt = gs + 1
    hold = (ts_ > last_ts) | (nxt >= seg_hi[ss])
    nxt_c = np.minimum(nxt, events_us.size - 1)
    span = (events_us[nxt_c] - events_us[gs]) / 1e6
    hold |= span <= 0.0
    if mapper is not None:
        live = np.flatnonzero(~hold)
        if live.size:
            uniq = np.unique(np.concatenate([gs[live], nxt_c[live]]))
            sec = {}
            for e in uniq.tolist():
                sec[e] = _map_wall_to_seconds(mapper, ev_dts[e])
            for j in live.tolist():
                rs, ls = sec[int(nxt_c[j])], sec[int(gs[j])]
                if rs is None or ls is None or rs - ls + 1e-6 < span[j]:
                    hold[j] = True
    with np.errstate(all="ignore"):
        frac = ((ts_ - events_us[gs]) / 1e6) / span
        val = fvals[gs] + (fvals[nxt_c] - fvals[gs]) * frac
    sub = np.empty(sel.size, dtype=object)
    sub[hold] = left_val[hold]
    sub[~hold] = val[~hold].tolist()
    res[sel] = sub
    return res, ok


def _plan_linear(ctx, ser, samples, field, mapper, fb) -> np.ndarray:
    """Replica of ``NumericPresentationPlan.value_at`` (generic linear branch)."""
    n, ns, t = ctx.n, ser.n, ctx.us
    cadence, _ = _presentation_meta(samples, field)
    seg_starts = tuple(getattr(samples, "segment_start_indices", ()) or ())
    zero_before = bool(getattr(samples, "zero_before_first", False))
    missing_gaps = bool(getattr(samples, "missing_in_gaps", False))
    trailing_after = getattr(samples, "trailing_no_fix_after", None)
    out = np.empty(n, dtype=object)
    idx = np.searchsorted(ser.ts, t, side="right")

    m0 = idx == 0
    if m0.any():
        if field in _SPEED_FIELDS:
            src = getattr(samples, "source_start", None)
            _put(out, m0, 0.0)
            if src is not None:
                _put(out, m0 & (t < _one_us(src)), None)
        elif zero_before and field in _DISTANCE_FIELDS:
            _put(out, m0, 0.0)
        else:
            _put(out, m0, None)
    me = idx >= ns
    if me.any():
        _put(out, me, float(samples[-1][1]))
        if trailing_after is not None:
            _put(out, me & (t > _one_us(trailing_after)), None)
    mid = ~(m0 | me)
    if not mid.any():
        return out
    rows = np.flatnonzero(mid)
    ro = idx[rows]
    lo = ro - 1
    f = ser.floats()
    lv, rv = f[lo], f[ro]
    span = (ser.ts[ro] - ser.ts[lo]) / 1e6
    hold = span <= 0.0
    gap_break = np.zeros(rows.size, dtype=bool)
    if seg_starts:
        gap_break |= np.isin(ro, np.fromiter(seg_starts, dtype=np.int64))
    if cadence is not None:
        gap_break |= span > cadence * max(1.0, _GAP_MULTIPLIER)
    hold |= gap_break
    if mapper is not None:
        live = np.flatnonzero(~hold)
        if live.size:
            sec_r, ok_r = ser.mapped_seconds(mapper, ro[live])
            sec_l, ok_l = ser.mapped_seconds(mapper, lo[live])
            both = ok_r[ro[live]] & ok_l[lo[live]]
            hold[live] |= both & ((sec_r[ro[live]] - sec_l[lo[live]]) + 1e-6 < span[live])
    with np.errstate(all="ignore"):
        frac = ((t[rows] - ser.ts[lo]) / 1e6) / span
        val = lv + (rv - lv) * frac
    val = np.where(hold, lv, val)
    out[rows] = val.tolist()
    if missing_gaps:
        none_mask = gap_break & (t[rows] > ser.ts[lo])
        if none_mask.any():
            _put(out, rows[none_mask], None)
    return out


def _as_us(value) -> int:
    """One naive-UTC ``datetime`` -> int64 microseconds (like the grid)."""
    if type(value) is not datetime:
        raise _Unsupported("non-datetime anchor")
    return int(np.array([value], dtype="datetime64[us]").astype(np.int64)[0])


def _video_timeline_t_render(ctx, mapper):
    """``VideoTimeline.absolute_to_global`` for every frame (NaN = no clip)."""
    from src.multifile import _as_naive_utc
    clips = mapper.clips
    if not clips:
        raise _Unsupported("timeline without clips")
    t_us = ctx.us
    res = np.full(ctx.n, np.nan)
    todo = np.ones(ctx.n, dtype=bool)
    for clip in clips:
        start = _as_naive_utc(clip.absolute_start_dt)
        if start is None:
            continue
        local = (t_us - _as_us(start)) / 1e6
        hit = todo & (local >= clip.local_start_s - 1e-6) & (local <= clip.local_end_s + 1e-6)
        if hit.any():
            res[hit] = (clip.global_start_s + local[hit]) - clip.local_start_s
            todo &= ~hit
    return res


def _active_mapper_seconds(mapper, t_us: np.ndarray) -> np.ndarray:
    """``ActiveTimeMapper.wall_to_active_seconds`` for every frame."""
    n = t_us.size
    if not mapper.active_intervals or mapper.start_dt is None:
        return np.zeros(n)
    starts = _datetimes_to_us(mapper._active_starts)
    ends = _datetimes_to_us(mapper._active_ends)
    if starts.size > 1 and bool(np.any(starts[1:] < starts[:-1])):
        raise _Unsupported("unordered active intervals")
    cum_start = np.array([float(v) for v in mapper._cum_active_at_interval_start])
    cum_end = np.array([float(v) for v in mapper._cum_active_at_interval_end])
    idx = np.searchsorted(starts, t_us, side="right") - 1
    safe = np.maximum(idx, 0)
    inside = cum_start[safe] + (t_us - starts[safe]) / 1e6
    res = np.where(t_us <= ends[safe], inside, cum_end[safe])
    res[(t_us <= _as_us(mapper.start_dt)) | (idx < 0)] = 0.0
    return res


def _plan_depletion(ctx, plan, active_time_mapper, fb) -> np.ndarray:
    """``NumericPresentationPlan.value_at`` for ``monotonic_depletion``."""
    from src.multifile import VideoTimeline
    from src.telemetry_active_time import ActiveTimeMapper
    if plan.strategy != "monotonic_depletion" or not plan.segments:
        raise _Unsupported("depletion plan without segment")
    seg = plan.segments[0]
    mapper = active_time_mapper if active_time_mapper is not None else plan.timeline
    if type(mapper) is VideoTimeline:
        t_render = _video_timeline_t_render(ctx, mapper)
    elif type(mapper) is ActiveTimeMapper:
        ref_t = plan.coverage_start or seg.start_time
        ref_s = mapper.wall_to_active_seconds(_normalize_datetime(ref_t))
        t_render = _active_mapper_seconds(mapper, ctx.us) - ref_s
    else:
        raise _Unsupported("unsupported time mapper")
    span = plan.total_render_duration_s
    if span is None or span <= 0:
        seg_start = _normalize_datetime(seg.start_time)
        seg_end = _normalize_datetime(seg.end_time)
        span = (seg_end - seg_start).total_seconds() if seg_start is not None and seg_end is not None else 0.0
    out = np.empty(ctx.n, dtype=object)
    missing = np.isnan(t_render)  # no clip covers the frame: scalar clip-gap logic
    fb |= missing
    live = ~missing
    if span <= 0:
        out[live] = float(max(0.0, min(100.0, seg.end_value)))
        return out
    with np.errstate(all="ignore"):
        ratio = t_render / span
        fraction = np.where(ratio < 1.0, ratio, 1.0)
        fraction = np.where(fraction > 0.0, fraction, 0.0)
        val = seg.start_value + (seg.end_value - seg.start_value) * fraction
        val = np.where(val < 100.0, val, 100.0)
        val = np.where(val > 0.0, val, 0.0)
    out[live] = val[live].tolist()
    return out


def target_seconds(ctx: BatchContext, ref_dt) -> Optional[np.ndarray]:
    """``[(dt - ref_dt).total_seconds() for dt in target_dts]`` as float64."""
    if not ctx.enabled:
        return None
    try:
        if not ctx.naive:
            return None
        return (ctx.us - _as_us(ref_dt)) / 1e6
    except Exception:
        return None


def _format_local_texts_per_second(ctx: BatchContext, spec, to_local) -> tuple[list, list]:
    """Texts across a DST transition: each unique UTC second converted by the zone."""
    seconds = np.floor_divide(ctx.us, 1_000_000)
    uniq, first, inverse = np.unique(seconds, return_index=True, return_inverse=True)
    dates, times = [], []
    for k in first.tolist():
        local = to_local(ctx.dts[k], spec)
        dates.append(local.strftime("%Y-%m-%d"))
        times.append(local.strftime("%H:%M:%S"))
    inv = inverse.reshape(-1).tolist()
    return [dates[i] for i in inv], [times[i] for i in inv]


def format_local_texts_compact(ctx: BatchContext, tz_offset_hours) -> Optional[tuple[list[str], list[str], np.ndarray]]:
    """Return ``(date_cache, time_cache, sec_indices_int32)`` without expanding per-frame strings."""
    if not ctx.enabled or not ctx.n:
        return None
    try:
        if not ctx.naive:
            return None
        from datetime import timezone as _tz
        from src.local_time import to_local, utc_offset
        utc = _tz.utc
        us = ctx.us

        def _us_to_naive_dt(u: int) -> datetime:
            return datetime.fromtimestamp(int(u) / 1_000_000.0, tz=utc).replace(tzinfo=None)

        if isinstance(tz_offset_hours, (int, float)) and not isinstance(tz_offset_hours, bool):
            offset = timedelta(hours=tz_offset_hours)
        else:
            lo, hi = int(np.argmin(us)), int(np.argmax(us))
            span_us = int(us[hi]) - int(us[lo])
            dt_lo = _us_to_naive_dt(us[lo])
            off_lo = utc_offset(dt_lo, tz_offset_hours)
            if span_us > 7 * 86400 * 1_000_000 or utc_offset(_us_to_naive_dt(us[hi]), tz_offset_hours) != off_lo:
                seconds = np.floor_divide(us, 1_000_000)
                _uniq, first, inverse = np.unique(seconds, return_index=True, return_inverse=True)
                dates, times = [], []
                for k in first.tolist():
                    local = to_local(_us_to_naive_dt(us[k]), tz_offset_hours)
                    dates.append(local.strftime("%Y-%m-%d"))
                    times.append(local.strftime("%H:%M:%S"))
                return dates, times, inverse.reshape(-1).astype(np.int32)
            offset = off_lo
        off_us = offset // timedelta(microseconds=1)
        seconds = np.floor_divide(us + off_us, 1_000_000)
        _uniq, first, inverse = np.unique(seconds, return_index=True, return_inverse=True)
        dates, times = [], []
        for k in first.tolist():
            local = _us_to_naive_dt(us[k]) + offset
            dates.append(local.strftime("%Y-%m-%d"))
            times.append(local.strftime("%H:%M:%S"))
        return dates, times, inverse.reshape(-1).astype(np.int32)
    except Exception:
        return None


def format_local_texts(ctx: BatchContext, tz_offset_hours) -> Optional[tuple[list, list]]:
    """``(date_texts, time_texts)`` of the local time of each frame (see local_time).

    ``strftime("%Y-%m-%d")`` / ``("%H:%M:%S")`` depend only on the local whole
    second, so each unique local second is formatted once (by the original
    expression on a representative frame).  ``None`` -> use the per-frame loop.
    """
    if not ctx.enabled or not ctx.n:
        return None
    try:
        if not ctx.naive:
            return None
        from src.local_time import to_local, utc_offset
        if isinstance(tz_offset_hours, (int, float)) and not isinstance(tz_offset_hours, bool):
            offset = timedelta(hours=tz_offset_hours)
        else:
            # Zone rules: a single offset is valid for the batch only when the
            # zone does not change it between the first and the last instant
            # (clips span hours; zones never change twice within a week).
            lo, hi = int(np.argmin(ctx.us)), int(np.argmax(ctx.us))
            span_us = int(ctx.us[hi]) - int(ctx.us[lo])
            off_lo = utc_offset(ctx.dts[lo], tz_offset_hours)
            if span_us > 7 * 86400 * 1_000_000 or utc_offset(ctx.dts[hi], tz_offset_hours) != off_lo:
                return _format_local_texts_per_second(ctx, tz_offset_hours, to_local)
            offset = off_lo
        off_us = offset // timedelta(microseconds=1)
        seconds = np.floor_divide(ctx.us + off_us, 1_000_000)
        uniq, first, inverse = np.unique(seconds, return_index=True, return_inverse=True)
        dates, times = [], []
        for k in first.tolist():
            local = ctx.dts[k] + offset
            dates.append(local.strftime("%Y-%m-%d"))
            times.append(local.strftime("%H:%M:%S"))
        inv = inverse.reshape(-1).tolist()
        return [dates[i] for i in inv], [times[i] for i in inv]
    except Exception:
        return None
