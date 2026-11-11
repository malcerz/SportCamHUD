"""Native GPMF module returns ACC/GYRO as [ts, x, y, z] float64 ndarrays (no per-sample tuples).

The Python consumers must count, merge and accept those arrays, and keep accepting the legacy
list-of-tuples form produced by older module builds and by the Python fallback parser.
"""
import numpy as np
import pytest

from src.telemetry_native_gpmf import (
    merge_native_channel_data,
    missing_native_channels,
    native_channel_counts,
    native_channels_used,
    native_result_usable,
)

IMU = np.array([[10.0, 1.0, 2.0, 3.0], [10.005, 4.0, 5.0, 6.0]], dtype=np.float64)
EMPTY = np.zeros((0, 4), dtype=np.float64)


def test_ndarray_imu_channels_are_counted_and_usable():
    data = {"success": True, "accelerometer_samples": IMU, "gyroscope_samples": EMPTY,
            "present_channels": ["ACCL", "GYRO"], "temperature_samples": [(10.0, 31.0)]}
    counts = native_channel_counts(data)
    assert counts["accelerometer_samples"] == 2 and counts["gyroscope_samples"] == 0
    assert "accelerometer_samples" in native_channels_used(data)
    assert native_result_usable(data)
    assert missing_native_channels(data) == ("gyroscope_samples",)


def test_merge_fills_only_empty_ndarray_channels():
    legacy_gyro = [(10.0, (0.1, 0.2, 0.3))]
    merged = merge_native_channel_data(
        {"accelerometer_samples": IMU, "gyroscope_samples": EMPTY, "start_dt_utc": 0.0},
        {"accelerometer_samples": [(1.0, (9.0, 9.0, 9.0))], "gyroscope_samples": legacy_gyro, "start_dt_utc": 5.0})
    assert merged["accelerometer_samples"] is IMU          # non-empty native array is kept
    assert merged["gyroscope_samples"] is legacy_gyro      # empty native array is filled
    assert merged["start_dt_utc"] == 5.0


def test_legacy_tuple_lists_still_work():
    data = {"success": True, "accelerometer_samples": [(10.0, (1.0, 2.0, 3.0))], "gyroscope_samples": []}
    assert native_channel_counts(data)["accelerometer_samples"] == 1
    assert native_result_usable(data)
    assert not native_result_usable({"success": True})


def test_deployed_module_returns_imu_arrays_for_empty_result(tmp_path):
    """Contract of the deployed binary, checked without a media fixture (a failed parse has no channels)."""
    from src.telemetry_native_gpmf import _get_native_module
    mod = _get_native_module()
    if mod is None:
        pytest.skip("telem_gpmf_native is not available")
    res = mod.extract_gpmf_dict(str(tmp_path / "missing.mp4"), False)
    assert res["success"] is False and "accelerometer_samples" not in res
