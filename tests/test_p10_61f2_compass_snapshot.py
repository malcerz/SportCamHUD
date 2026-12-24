"""P10.61F2: the compass snapshot leaves the conversion of plain sample lists to the calibration thread."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np

from src.telemetry_compass_hybrid import _quaternion_array, sample_array, snapshot_manager


def test_other_callers_still_get_arrays():
    quaternions = [(datetime(2026, 6, 1, 10, tzinfo=timezone.utc), (1.0, 0.0, 0.0, 0.0))]
    manager = SimpleNamespace(records=None, gps_track=[], fit_gps_track=[], speed_samples=[], fit_data={},
                              gyroscope_samples=[], accelerometer_samples=[], quaternion_samples=quaternions)
    assert snapshot_manager(manager).quaternion_samples.shape == (1, 5)


def test_snapshot_is_detached_and_converts_to_the_same_arrays():
    base = datetime(2026, 6, 1, 10, tzinfo=timezone.utc)
    vectors = [(base + timedelta(seconds=i / 30), (0.1 * i, -1.0, 9.81)) for i in range(50)]
    quaternions = [(base + timedelta(seconds=i / 30), (1.0, 0.0, 0.01 * i, 0.0)) for i in range(50)]
    manager = SimpleNamespace(
        records=None, gps_track=[], fit_gps_track=[], speed_samples=[], fit_data={},
        gyroscope_samples=list(vectors), accelerometer_samples=list(vectors), quaternion_samples=list(quaternions))
    snapshot = snapshot_manager(manager, defer_lists=True)
    for name in ("gyroscope_samples", "accelerometer_samples", "quaternion_samples"):
        getattr(manager, name).clear()   # another project is loaded while the calibration runs
    for name in ("gyroscope_samples", "accelerometer_samples"):
        assert np.array_equal(sample_array(getattr(snapshot, name), vector=True), sample_array(vectors, vector=True))
    assert np.array_equal(_quaternion_array(snapshot.quaternion_samples), _quaternion_array(quaternions))
    manager.quaternion_samples = None
    assert len(_quaternion_array(snapshot_manager(manager, defer_lists=True).quaternion_samples)) == 0
