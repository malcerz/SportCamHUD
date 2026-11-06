"""Lean availability must follow usable IMU data, not the mere existence of a roll cache entry."""
from __future__ import annotations

from src.gui.telemetry_manager import _GenerationCache
from src.indicators.availability import indicator_data_available


class _Telemetry:
    def __init__(self, cache):
        self._lean_roll_cache = cache


def _lean(cache):
    return indicator_data_available("lean_indicator", {"form": "lean", "source": "gyro"},
                                    telemetry=_Telemetry(cache))


def test_empty_roll_timeline_is_not_imu_data():
    cache = _GenerationCache()
    cache["y_0.00"] = []  # computed once, found no usable accel/gyro samples
    available, reason = _lean(cache)
    assert available is False
    assert "IMU" in reason


def test_no_cache_entry_is_unavailable():
    assert _lean(_GenerationCache())[0] is False


def test_non_empty_roll_timeline_is_available():
    cache = _GenerationCache()
    cache["y_0.00"] = [(0.0, 1.0), (1.0, 2.0)]
    assert _lean(cache)[0] is True
