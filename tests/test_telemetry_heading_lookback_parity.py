"""derive_heading_samples: cached segments + vectorised look-back give the exact floats of the scalar walk.

The oracle below is the original algorithm: for every point it walks back segment by segment,
recomputing each haversine distance, until min_distance_m is covered. It is quadratic on a
standstill, which is what the production code avoids; the results must stay bit-identical.
"""
from __future__ import annotations

import math
import random
import struct
from datetime import datetime, timedelta

import pytest

import src.telemetry_heading as th


def _oracle_raw(track, min_distance_m=5.0, max_lookback_s=5.0, max_segment_speed_kmh=180.0):
    points = []
    for raw in track:
        if not th._valid_position(raw):
            continue
        dt = th._naive_dt(raw[0])
        if points and dt <= points[-1][0]:
            continue
        points.append((dt, float(raw[1]), float(raw[2])))
    out, last_valid, previous_contiguous = [], None, 0
    for index, (current_dt, current_lat, current_lon) in enumerate(points):
        if index == 0:
            out.append((current_dt, None))
            continue
        prior_dt, prior_lat, prior_lon = points[index - 1]
        direct_dt_s = (current_dt - prior_dt).total_seconds()
        direct_m = th._haversine_m((prior_lat, prior_lon), (current_lat, current_lon))
        segment_speed = direct_m / direct_dt_s * 3.6 if direct_dt_s > 0 else float("inf")
        if direct_dt_s > max_lookback_s or not math.isfinite(segment_speed) or segment_speed > max_segment_speed_kmh:
            previous_contiguous, last_valid = index, None
            out.append((current_dt, None))
            continue
        baseline_index, travelled_m = index - 1, direct_m
        while baseline_index > previous_contiguous and travelled_m < min_distance_m:
            left, right = points[baseline_index - 1], points[baseline_index]
            dt_s = (right[0] - left[0]).total_seconds()
            segment_m = th._haversine_m((left[1], left[2]), (right[1], right[2]))
            implied_kmh = segment_m / dt_s * 3.6 if dt_s > 0 else float("inf")
            if dt_s > max_lookback_s or implied_kmh > max_segment_speed_kmh:
                previous_contiguous, travelled_m = baseline_index, 0.0
                break
            travelled_m += segment_m
            baseline_index -= 1
        speed = segment_speed
        if speed < th.DEFAULT_SPEED_THRESHOLD_KMH or travelled_m < min_distance_m:
            out.append((current_dt, last_valid))
            continue
        base = points[baseline_index]
        last_valid = th.bearing_degrees(base[1], base[2], current_lat, current_lon)
        out.append((current_dt, last_valid))
    return out


def _bits(samples):
    return [(dt, None if value is None else struct.pack("<d", value)) for dt, value in samples]


def _track(seed, count):
    rng = random.Random(seed)
    t, lat, lon, course = datetime(2026, 11, 2, 12, 0, 0), 54.35, 18.62, 40.0
    track, mode, left = [], "ride", 0
    for _ in range(count):
        if left <= 0:
            mode, left = rng.choice(["ride", "stop", "frozen", "crawl"]), rng.choice([5, 40, 200, 900])
        left -= 1
        t += timedelta(seconds=30.0 if rng.random() < 0.003 else 0.1)
        speed = {"ride": 6.0, "stop": 0.0, "frozen": 0.0, "crawl": 0.3}[mode]
        jitter = 0.0 if mode == "frozen" else rng.choice([0.0, 0.02, 0.4])
        course += rng.gauss(0, 4)
        lat += (speed * 0.1 * math.cos(math.radians(course)) + rng.gauss(0, jitter)) / 111320.0
        lon += (speed * 0.1 * math.sin(math.radians(course)) + rng.gauss(0, jitter)) / 65000.0
        if rng.random() < 0.002:
            lat += 0.02                      # implausible jump
        track.append((t, float("nan") if rng.random() < 0.002 else lat, lon))
    return track


@pytest.mark.parametrize("scalar_steps,first_chunk", [(32, 256), (0, 1), (1, 3), (5, 2), (10**9, 256)])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_lookback_matches_scalar_oracle_bit_for_bit(monkeypatch, seed, scalar_steps, first_chunk):
    monkeypatch.setattr(th, "_LOOKBACK_SCALAR_STEPS", scalar_steps)
    monkeypatch.setattr(th, "_LOOKBACK_FIRST_CHUNK", first_chunk)
    track = _track(seed, 2500)
    for kwargs in ({}, {"min_distance_m": 25.0}, {"max_lookback_s": 60.0}, {"max_segment_speed_kmh": 20.0}):
        got = th.derive_heading_samples(track, None, smoothing_window_s=0.0, **kwargs)
        assert _bits(got) == _bits(_oracle_raw(track, **kwargs))


def test_standstill_computes_each_segment_distance_once(monkeypatch):
    """The former walk recomputed haversine for every look-back step (quadratic while stationary)."""
    calls = []
    real = th._haversine_m
    monkeypatch.setattr(th, "_haversine_m", lambda a, b: (calls.append(1), real(a, b))[1])
    t0 = datetime(2026, 11, 2, 12, 0, 0)
    track = [(t0 + timedelta(seconds=i * 0.1), 54.35, 18.62) for i in range(3000)]
    samples = th.derive_heading_samples(track, None)
    assert len(samples) == 3000 and all(value is None for _, value in samples)
    assert len(calls) == 2999
