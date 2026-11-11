"""Adversarial threshold tests for the bisection slope baseline.

Values sit immediately on both sides of every threshold of ``derive_slope_samples`` (window distance,
look-back age, the 1e-6 m distance tolerance, equal timestamps, resets, unsorted input). The oracle is the
original linear algorithm from ``test_slope_and_heading_smoothing_parity``; results must be bit-identical.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

import pytest

import src.telemetry_slope as ts
from tests.test_slope_and_heading_smoothing_parity import _bits, _oracle_slope

T0 = datetime(2026, 11, 2, 12, 0, 0)
US = timedelta(microseconds=1)


def _same(rows, **kwargs):
    for smoothing in (0.0, 2.0):
        kw = dict(kwargs, smoothing_window_s=smoothing)
        assert _bits(ts.derive_slope_samples(rows, **kw)) == _bits(_oracle_slope(rows, **kw)), kw


def _around(value):
    return [value, math.nextafter(value, -math.inf), math.nextafter(value, math.inf),
            value - 1e-9, value + 1e-9, value - 1e-6, value + 1e-6]


@pytest.mark.parametrize("window", [20.0, 0.1, 5.5])
def test_distance_window_threshold_both_sides(window):
    base = 1000.3
    for distance in _around(base + window):
        rows = [(T0, base, 100.0), (T0 + timedelta(seconds=1), base + window / 2, 100.5),
                (T0 + timedelta(seconds=2), distance, 103.0)]
        _same(rows, window_distance_m=window)


@pytest.mark.parametrize("lookback", [10.0, 0.1, 3.3])
def test_lookback_age_threshold_both_sides(lookback):
    for delta_us in (-2, -1, 0, 1, 2):
        age = timedelta(seconds=lookback) + delta_us * US
        rows = [(T0, 0.0, 100.0), (T0 + age, 30.0, 104.0), (T0 + age + timedelta(seconds=1), 61.0, 105.0)]
        _same(rows, max_lookback_s=lookback)


@pytest.mark.parametrize("drop", [0.0, 1e-7, 5e-7, 1e-6, math.nextafter(1e-6, 0), math.nextafter(1e-6, 1),
                                  2e-6, 1e-3])
@pytest.mark.parametrize("position", [0, 1, 2, 3])
def test_micro_drop_of_distance_everywhere_in_history(drop, position):
    distances = [0.0, 8.0, 16.0, 24.0, 32.0, 40.0]
    distances[position + 1] = distances[position] - drop        # a drop (or reset) right after `position`
    for index in range(position + 2, len(distances)):
        distances[index] = distances[position + 1] + 8.0 * (index - position - 1)
    rows = [(T0 + timedelta(seconds=i), d, 100.0 + i * i) for i, d in enumerate(distances)]
    _same(rows)
    _same(rows, window_distance_m=8.0)


def test_equal_distances_and_repeated_timestamps():
    rows = []
    t, d = T0, 0.0
    for i in range(60):
        rows.append((t, d, 100.0 + (i % 7)))
        if i % 3:
            rows.append((t, d, 100.0 + (i % 5)))        # repeated timestamp
        if i % 4:
            t += timedelta(seconds=1)
        d += 0.0 if i % 11 < 4 else 5.0                  # stops with equal distances
    _same(rows)
    _same(rows, window_distance_m=5.0, max_lookback_s=3.0)


def test_unsorted_input_and_resets():
    rows = [(T0 + timedelta(seconds=i), 6.0 * i if i < 20 else 6.0 * (i - 20), 50.0 + i % 9) for i in range(45)]
    random.Random(7).shuffle(rows)
    _same(rows)


def test_gap_exactly_at_lookback_then_continue():
    rows = []
    for i in range(10):
        rows.append((T0 + timedelta(seconds=i), 5.0 * i, 10.0 + i))
    for delta_us in (-1, 0, 1):
        gap = timedelta(seconds=9 + 10) + delta_us * US
        tail = [(T0 + gap + timedelta(seconds=j), 45.0 + 5.0 * (j + 1), 30.0 + j) for j in range(10)]
        _same(rows + tail)


@pytest.mark.parametrize("seed", range(12))
def test_grid_fuzz_values_on_the_thresholds(seed):
    rng = random.Random(1000 + seed)
    t, distance, rows = T0, 500.0, []
    window = rng.choice([20.0, 4.0, 0.5])
    lookback = rng.choice([10.0, 3.0, 1.0])
    step_us = rng.choice([1, 1000, 100000, 500000])
    for _ in range(4000):
        t += rng.choice([0, step_us, step_us, step_us * 2, 1]) * US
        distance += rng.choice([0.0, 0.0, window / 4, window / 2, window / 40, 1e-6, -1e-6,
                                -math.nextafter(1e-6, 1), -5e-7, window, -window / 2 if rng.random() < 0.02 else 0.0,
                                math.nextafter(window / 2, 0)])
        altitude = 100.0 + rng.choice([0.0, 0.5, -0.5, 3.0, 0.1234567])
        rows.append((t, None if rng.random() < 0.01 else distance, altitude))
    _same(rows, window_distance_m=window, max_lookback_s=lookback)
