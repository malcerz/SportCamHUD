"""Causal, source-local derived grade/slope telemetry.

The public binding is ``slope`` and its unit is percent.  This module only
derives data; it deliberately does not know anything about indicators,
layouts, or rendering backends.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from datetime import datetime, timedelta
from typing import Iterable


DEFAULT_SLOPE_WINDOW_M = 20.0
DEFAULT_SLOPE_MAX_LOOKBACK_S = 10.0
DEFAULT_SLOPE_SMOOTHING_WINDOW_S = 2.0
DEFAULT_SLOPE_MAX_ABS_PERCENT = 100.0

_EPOCH = datetime(1970, 1, 1)
_MICROSECOND = timedelta(microseconds=1)


def _naive_dt(value: Any) -> datetime:
    if value is None:
        raise ValueError("Cannot convert None to naive datetime")
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            from datetime import timezone
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, (int, float)):
        from datetime import timezone
        return datetime.fromtimestamp(float(value), timezone.utc).replace(tzinfo=None)
    if isinstance(value, str):
        from datetime import timezone
        s = value.strip()
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    raise TypeError(f"Cannot normalize datetime from {type(value).__name__}: {value!r}")


def _finite(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def align_slope_samples(
    distance_samples: Iterable[tuple[datetime, float]],
    altitude_samples: Iterable[tuple[datetime, float]],
) -> list[tuple[datetime, float | None, float | None]]:
    """Join altitude samples with the latest distance at or before each time.

    The join is intentionally causal.  A future distance sample cannot affect
    the slope emitted for an earlier altitude timestamp.
    """
    distances = sorted(
        [(_naive_dt(dt), _finite(value)) for dt, value in distance_samples],
        key=lambda item: item[0],
    )
    altitudes = sorted(
        [(_naive_dt(dt), _finite(value)) for dt, value in altitude_samples],
        key=lambda item: item[0],
    )
    result: list[tuple[datetime, float | None, float | None]] = []
    distance_index = 0
    latest_distance: float | None = None
    for timestamp, altitude in altitudes:
        while distance_index < len(distances) and distances[distance_index][0] <= timestamp:
            latest_distance = distances[distance_index][1]
            distance_index += 1
        result.append((timestamp, latest_distance, altitude))
    return result


def derive_slope_samples(
    samples: Iterable[tuple[datetime, float | None, float | None]],
    *,
    window_distance_m: float = DEFAULT_SLOPE_WINDOW_M,
    max_lookback_s: float = DEFAULT_SLOPE_MAX_LOOKBACK_S,
    smoothing_window_s: float = DEFAULT_SLOPE_SMOOTHING_WINDOW_S,
    max_abs_slope_percent: float = DEFAULT_SLOPE_MAX_ABS_PERCENT,
) -> list[tuple[datetime, float | None]]:
    """Derive a causal grade percentage from ``(time, distance, altitude)``.

    A valid value is ``100 * delta_altitude / delta_distance`` over a travelled
    distance window.  Before the first valid window, and after a timestamp gap
    or distance reset, the result is ``None``.  During a stop or a short period
    without enough new distance, the last valid value is held.  Invalid and
    non-finite values never enter the history and are never emitted.
    """
    window_distance_m = max(0.1, float(window_distance_m))
    max_lookback_s = max(0.1, float(max_lookback_s))
    smoothing_window_s = max(0.0, float(smoothing_window_s))
    max_abs_slope_percent = max(0.1, float(max_abs_slope_percent))

    ordered = sorted(
        [(_naive_dt(dt), _finite(distance), _finite(altitude)) for dt, distance, altitude in samples],
        key=lambda item: item[0],
    )
    if not ordered:
        return []

    # Exact integer microseconds of every (naive) timestamp. ``(a - b) / 1000000`` on these is the
    # same float as ``(dt_a - dt_b).total_seconds()``, without building a timedelta per comparison.
    stamps = [(item[0] - _EPOCH) // _MICROSECOND for item in ordered]

    # Only the amount of history that can still be selected as a causal baseline is searched: the
    # history is the tail [history_start:] of the samples that entered it.  The timestamp check
    # remains explicit below because a distance stop may otherwise leave old points in it.
    history_us: list[int] = []
    history_distance: list[float] = []
    history_altitude: list[float] = []
    history_start = 0
    # Largest position whose distance is below the one before it (0: none).  While it is not
    # inside the history, distances there are non-decreasing and the baseline can be bisected.
    last_descent = 0
    raw_values: list[tuple[datetime, float | None]] = []
    last_valid: float | None = None
    previous_seen_us: int | None = None
    previous_distance: float | None = None

    for timestamp_us, (timestamp, distance, altitude) in zip(stamps, ordered):
        discontinuity = (
            previous_seen_us is not None
            and (timestamp_us - previous_seen_us) / 1000000 > max_lookback_s
        )
        if (
            not discontinuity
            and distance is not None
            and previous_distance is not None
            and distance < previous_distance - 1e-6
        ):
            discontinuity = True
        if discontinuity:
            history_start = len(history_us)
            last_valid = None

        previous_seen_us = timestamp_us
        if distance is not None:
            previous_distance = distance

        if distance is None or altitude is None:
            raw_values.append((timestamp, None if last_valid is None else last_valid))
            continue

        history_end = len(history_us)
        while history_start < history_end and (
            (timestamp_us - history_us[history_start]) / 1000000 > max_lookback_s
            or distance < history_distance[history_start] - 1e-6
        ):
            history_start += 1

        # The baseline is the newest history sample at least window_distance_m behind and strictly
        # older than this one.
        candidate: float | None = None
        if history_start < history_end:
            if last_descent <= history_start:
                # Non-decreasing distances: "far enough" holds for a prefix of the history, so its
                # newest member is found by bisection with the same subtraction and comparison.
                if distance - history_distance[history_start] >= window_distance_m:
                    low, high = history_start, history_end - 1
                    while low < high:
                        middle = (low + high + 1) // 2
                        if distance - history_distance[middle] >= window_distance_m:
                            low = middle
                        else:
                            high = middle - 1
                    while low >= history_start and history_us[low] >= timestamp_us:
                        low -= 1  # same timestamp: age 0 is not a baseline
                    if (
                        low >= history_start
                        and (timestamp_us - history_us[low]) / 1000000 <= max_lookback_s
                    ):
                        candidate = (
                            100.0 * (altitude - history_altitude[low])
                            / (distance - history_distance[low])
                        )
            else:
                for base in range(history_end - 1, history_start - 1, -1):
                    distance_delta = distance - history_distance[base]
                    age_s = (timestamp_us - history_us[base]) / 1000000
                    if distance_delta >= window_distance_m and 0.0 < age_s <= max_lookback_s:
                        candidate = 100.0 * (altitude - history_altitude[base]) / distance_delta
                        break

        if candidate is not None and math.isfinite(candidate):
            if abs(candidate) <= max_abs_slope_percent:
                last_valid = candidate
            # A rejected candidate does not replace the last valid value.
        if history_end and distance < history_distance[history_end - 1]:
            last_descent = history_end
        history_us.append(timestamp_us)
        history_distance.append(distance)
        history_altitude.append(altitude)
        raw_values.append((timestamp, None if last_valid is None else last_valid))

    if smoothing_window_s <= 0.0:
        return raw_values

    # Causal mean over the trailing window [window_start, position] of raw_values, summed oldest
    # to newest by the same builtin sum as before.
    smoothed: list[tuple[datetime, float | None]] = []
    window_us = timedelta(seconds=smoothing_window_s) // _MICROSECOND
    values = [value for _, value in raw_values]
    window_start = 0
    for position, (timestamp, value) in enumerate(raw_values):
        if value is None:
            window_start = position + 1
            smoothed.append((timestamp, None))
            continue
        cutoff_us = stamps[position] - window_us
        while window_start < position and stamps[window_start] < cutoff_us:
            window_start += 1
        smoothed.append((timestamp, sum(values[window_start:position + 1]) / (position + 1 - window_start)))
    return smoothed


def derive_slope_from_streams(
    distance_samples: Iterable[tuple[datetime, float]],
    altitude_samples: Iterable[tuple[datetime, float]],
    **kwargs: float,
) -> list[tuple[datetime, float | None]]:
    """Derive slope from separate, source-local distance and altitude streams."""
    return derive_slope_samples(
        align_slope_samples(distance_samples, altitude_samples), **kwargs
    )


def interpolate_slope(
    samples: list[tuple[datetime, float | None]], target_dt: datetime
) -> float | None:
    """Return the latest slope at or before ``target_dt`` (causal STEP)."""
    if not samples:
        return None
    target = _naive_dt(target_dt)
    ordered = sorted((_naive_dt(dt), _finite(value)) for dt, value in samples)
    index = bisect_right([dt for dt, _ in ordered], target) - 1
    if index < 0:
        return None
    value = ordered[index][1]
    return value if value is None else float(value)
