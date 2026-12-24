"""P10.61F2: long sample lists reach the HUD model process unchanged, without one Python call per element."""
from datetime import datetime, timedelta, timezone

import numpy as np

from src import prepared_hud_process as php


class _Pipe:
    def __init__(self):
        self.sent = []

    def send(self, item):
        self.sent.append(item)

    def close(self):
        pass


def test_plain_sample_lists_arrive_equal_and_shared(monkeypatch):
    base = datetime(2026, 6, 1, 10, tzinfo=timezone.utc)
    n = php._SAMPLE_LIST_MIN + php._SAMPLE_LIST_CHUNK + 7   # an incomplete last chunk
    iso = [(base + timedelta(microseconds=33366 * i), 100.0 + i if i % 5 else None) for i in range(n)]
    accel = [(base + timedelta(microseconds=33366 * i), (0.1 * i, -1.0, 9.81)) for i in range(n)]
    ctx = {"iso_samples": iso, "field_samples": {"iso_samples": iso, "accelerometer_samples": accel},
           "short": iso[:20], "array": np.arange(12.0).reshape(3, 4)}
    received = {}

    def model(got, progress_cb=None):
        received.update(got, array=np.array(got["array"]))
        raise RuntimeError("stop after the input arrived")
    monkeypatch.setattr("src.ffmpeg.intel_native_exporter.prepare_intel_hud_data", model)
    snapshot = php.InputSnapshot(ctx)
    try:
        assert len(snapshot.blocks) == 2 and snapshot.size < 8192   # only descriptors in the pickle itself
        pipe = _Pipe()
        php._worker(snapshot.name, snapshot._wire_size, pipe)
    finally:
        snapshot.close()
    assert "stop after the input arrived" in pipe.sent[-1][1]
    assert received["iso_samples"] == iso and received["field_samples"]["accelerometer_samples"] == accel
    assert received["field_samples"]["iso_samples"] is received["iso_samples"]
    assert received["short"] == iso[:20] and np.array_equal(received["array"], ctx["array"])
    assert received["iso_samples"][1][0].tzinfo is timezone.utc
