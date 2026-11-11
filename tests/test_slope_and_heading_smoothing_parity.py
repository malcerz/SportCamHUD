"""Slope derivation and heading smoothing: the fast paths return the exact floats of the original loops.

The oracles are the original implementations (deque of datetime tuples, one timedelta per
comparison, a generator re-summing the whole window per sample). Production code caches integer
microseconds / cos / sin per sample and bisects the slope baseline; the results must stay bit-identical.
"""
from __future__ import annotations

import math
import random
import struct
from collections import deque
from datetime import datetime, timedelta, timezone

import pytest

import src.telemetry_heading as th
import src.telemetry_slope as ts


def _oracle_slope(samples, window_distance_m=20.0, max_lookback_s=10.0, smoothing_window_s=2.0,
                  max_abs_slope_percent=100.0):
    ordered = sorted([(ts._naive_dt(dt), ts._finite(d), ts._finite(a)) for dt, d, a in samples],
                     key=lambda item: item[0])
    history, raw_values = deque(), []
    last_valid = previous_seen_dt = previous_distance = None
    for timestamp, distance, altitude in ordered:
        discontinuity = (previous_seen_dt is not None
                         and (timestamp - previous_seen_dt).total_seconds() > max_lookback_s)
        if (not discontinuity and distance is not None and previous_distance is not None
                and distance < previous_distance - 1e-6):
            discontinuity = True
        if discontinuity:
            history.clear()
            last_valid = None
        previous_seen_dt = timestamp
        if distance is not None:
            previous_distance = distance
        if distance is None or altitude is None:
            raw_values.append((timestamp, last_valid))
            continue
        while history and ((timestamp - history[0][0]).total_seconds() > max_lookback_s
                           or distance < history[0][1] - 1e-6):
            history.popleft()
        candidate = None
        for base_timestamp, base_distance, base_altitude in reversed(history):
            distance_delta = distance - base_distance
            age_s = (timestamp - base_timestamp).total_seconds()
            if distance_delta >= window_distance_m and 0.0 < age_s <= max_lookback_s:
                candidate = 100.0 * (altitude - base_altitude) / distance_delta
                break
        if candidate is not None and math.isfinite(candidate) and abs(candidate) <= max_abs_slope_percent:
            last_valid = candidate
        history.append((timestamp, distance, altitude))
        raw_values.append((timestamp, last_valid))
    if smoothing_window_s <= 0.0:
        return raw_values
    smoothed, window = [], deque()
    for timestamp, value in raw_values:
        if value is None:
            window.clear()
            smoothed.append((timestamp, None))
            continue
        cutoff = timestamp - timedelta(seconds=smoothing_window_s)
        while window and window[0][0] < cutoff:
            window.popleft()
        window.append((timestamp, value))
        smoothed.append((timestamp, sum(v for _, v in window) / len(window)))
    return smoothed


def _oracle_heading_smoothing(raw_values, smoothing_window_s):
    smoothed, window = [], deque()
    for dt, value in raw_values:
        if value is None:
            window.clear()
            smoothed.append((dt, None))
            continue
        window.append((dt, value))
        cutoff = dt.timestamp() - smoothing_window_s
        while window and window[0][0].timestamp() < cutoff:
            window.popleft()
        smoothed.append((dt, th._circular_mean(item[1] for item in window)))
    return smoothed


def _bits(samples):
    return [(dt, None if value is None else struct.pack("<d", value)) for dt, value in samples]


def _slope_rows(seed, count):
    rng = random.Random(seed)
    t = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc if seed % 2 else None)
    distance, altitude, rows, mode, left = 1000.0, 120.0, [], "ride", 0
    for _ in range(count):
        if left <= 0:
            mode, left = rng.choice(["ride", "ride", "stop", "crawl", "dip"]), rng.choice([4, 40, 250])
        left -= 1
        t += timedelta(seconds=rng.choice([0.1, 0.1, 0.0556, 0.0]) if rng.random() > 0.01 else 25.0)
        distance += {"ride": 0.7, "stop": 0.0, "crawl": 0.02, "dip": rng.choice([-6e-7, 4e-7, 0.0])}[mode]
        if rng.random() < 0.003:
            distance -= 30.0                                    # distance reset
        altitude += rng.gauss(0, 0.2)
        rows.append((t,
                     distance if rng.random() > 0.02 else rng.choice([None, float("nan")]),
                     altitude if rng.random() > 0.02 else None))
    return rows


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
@pytest.mark.parametrize("kwargs", [
    {},
    {"smoothing_window_s": 0.0},
    {"window_distance_m": 1.0, "max_lookback_s": 2.0},
    {"window_distance_m": 80.0, "max_lookback_s": 120.0, "smoothing_window_s": 30.0},
    {"max_abs_slope_percent": 3.0, "smoothing_window_s": 0.05},
])
def test_slope_matches_original_algorithm_bit_for_bit(seed, kwargs):
    rows = _slope_rows(seed, 3000)
    assert _bits(ts.derive_slope_samples(rows, **kwargs)) == _bits(_oracle_slope(rows, **kwargs))


def test_slope_baseline_skips_samples_with_the_same_timestamp():
    t0 = datetime(2026, 11, 2, 12, 0, 0)
    rows = [(t0, 0.0, 100.0), (t0 + timedelta(seconds=1), 25.0, 101.0), (t0 + timedelta(seconds=2), 50.0, 104.0),
            (t0 + timedelta(seconds=2), 75.0, 110.0)]           # duplicate timestamp, 25 m further
    got = ts.derive_slope_samples(rows, smoothing_window_s=0.0)
    assert _bits(got) == _bits(_oracle_slope(rows, smoothing_window_s=0.0))
    assert got[-1][1] == pytest.approx(100.0 * (110.0 - 101.0) / 50.0)   # baseline is t0+1 s, not t0+2 s


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("window_s", [0.05, 2.0, 10.0, 600.0])
def test_heading_smoothing_matches_circular_mean_bit_for_bit(seed, window_s):
    rng = random.Random(seed)
    t, lat, lon, course, track, mode, left = datetime(2026, 11, 2, 12, 0, 0), 54.35, 18.62, 350.0, [], "ride", 0
    for _ in range(2500):
        if left <= 0:
            mode, left = rng.choice(["ride", "ride", "stop", "flip"]), rng.choice([5, 60, 300])
        left -= 1
        t += timedelta(seconds=40.0 if rng.random() < 0.003 else 0.1)
        course += 180.0 if mode == "flip" else rng.gauss(0, 5)   # opposite courses: near-zero mean vector
        speed = 0.0 if mode == "stop" else 7.0
        lat += speed * 0.1 * math.cos(math.radians(course)) / 111320.0
        lon += speed * 0.1 * math.sin(math.radians(course)) / 65000.0
        track.append((t, lat, lon))
    raw = th.derive_heading_samples(track, None, smoothing_window_s=0.0)
    assert any(value is None for _, value in raw) and any(value is not None for _, value in raw)
    got = th.derive_heading_samples(track, None, smoothing_window_s=window_s)
    assert _bits(got) == _bits(_oracle_heading_smoothing(raw, window_s))
