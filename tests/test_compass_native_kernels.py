"""P10.61E3: the native compass kernels must equal their Python reference, and the
CORI/GRAV of the telemetry pass must be reused without opening the MP4 again."""
import numpy as np
import pytest

from src import telemetry_compass_hybrid as hybrid
from src import telemetry_compass_orientation as orientation
from src import telemetry_native_gpmf as native_gpmf


@pytest.fixture
def native():
    module = native_gpmf.compass_native_module()
    if module is None:
        pytest.skip("runtime sc_h_gpmf_native without the compass API (Python reference is used)")
    return module


def _imu(n=6000, seed=3):
    rng = np.random.default_rng(seed)
    ts = np.cumsum(np.full(n, 0.005) + rng.normal(0, 1e-5, n))
    rates = np.column_stack((0.2*np.sin(ts), 0.1*np.cos(ts*.7), 0.6*np.sin(ts/3)+0.05)) + rng.normal(0, .02, (n, 3))
    accel = np.tile((0.3, 0.2, 9.8), (n, 1)) + rng.normal(0, .4, (n, 3))
    accel[1000:1200] *= 2.5                       # outside the gravity gate
    rates[2000:2300] = 0.0                        # standstill
    accel[2500:2510] = 0.0                        # no usable gravity
    return ts, rates, accel


def test_native_integration_is_identical_to_python(native):
    ts, rates, accel = _imu()
    q0 = np.array((1.0, 0.0, 0.0, 0.0))
    expected = hybrid.integrate_segment_python(ts, rates, accel, q0)
    np.testing.assert_array_equal(np.asarray(native.integrate_gyro_attitude(ts, rates, accel, q0)), np.asarray(expected))


def test_native_reference_correction_is_identical_across_wrap_and_gaps(native):
    ts = np.arange(0, 300, .1)
    yaw = 350 + 0.2*ts + 25*np.sin(ts/9)          # crosses 359 -> 0
    obs_t = np.r_[np.arange(0, 120.), np.arange(170, 300.)]     # GPS outage 120..170 s
    speed = np.where((obs_t > 200) & (obs_t < 220), 0.0, 20.0)   # stop
    obs = np.column_stack((obs_t, (np.interp(obs_t, ts, yaw)+7) % 360, speed, (obs_t % 50 != 0).astype(float)))
    oi = np.clip(np.searchsorted(obs_t, ts, side="right")-1, 0, len(obs)-1)
    permitted = np.ones(len(ts), bool)
    args = (ts, yaw, permitted, oi, obs, 40.0, 8.0, 0.0)
    expected, expected_ok = hybrid.apply_reference_python(*args)
    got, got_ok = native.apply_reference_correction(*args)
    np.testing.assert_array_equal(np.asarray(got), np.asarray(expected))
    np.testing.assert_array_equal(np.asarray(got_ok).astype(bool), np.asarray(expected_ok).astype(bool))


def test_gyro_attitude_same_result_with_and_without_native(native, monkeypatch):
    ts, rates, accel = _imu()
    gyro, acc = np.column_stack((ts, rates)), np.column_stack((ts, accel))
    fast = hybrid.gyro_attitude(gyro, acc)
    monkeypatch.setattr(hybrid, "_compass_native", lambda: None)
    slow = hybrid.gyro_attitude(gyro, acc)
    assert len(fast[0]) > 100
    np.testing.assert_array_equal(fast[0], slow[0])


def test_old_native_module_or_switch_selects_python(monkeypatch):
    monkeypatch.setenv("SC_H_COMPASS_NATIVE", "0")
    assert native_gpmf.compass_native_module() is None


def _raw(n=4):
    stamps = np.arange(n, dtype=float)
    return {"supported": True, "CORI": (stamps, np.ones(n, dtype=np.int64), np.tile((1., 0., 0., 0.), (n, 1))),
            "GRAV": (stamps, np.ones(n, dtype=np.int64), np.tile((0., 0., 1.), (n, 1))),
            "gps_quality": np.empty((0, 4)), "tags": []}


def test_offered_orientation_is_consumed_once_and_follows_the_file(tmp_path):
    video = tmp_path / "a.mp4"
    video.write_bytes(b"x" * 10)
    raw = _raw()
    orientation.offer_native_orientation(video, raw)
    assert orientation._take_native_orientation(video) is raw
    assert orientation._take_native_orientation(video) is None
    orientation.offer_native_orientation(video, raw)
    video.write_bytes(b"y" * 11)                  # replaced file: the old pass must not be used
    assert orientation._take_native_orientation(video) is None


def test_unsupported_layout_is_not_offered_and_buffer_is_bounded(tmp_path):
    videos = []
    for i in range(orientation._PENDING_LIMIT + 2):
        v = tmp_path / f"{i}.mp4"
        v.write_bytes(bytes(i + 1))
        videos.append(v)
        orientation.offer_native_orientation(v, _raw())
    assert len(orientation._pending_native) <= orientation._PENDING_LIMIT
    assert orientation._take_native_orientation(videos[0]) is None
    assert orientation._take_native_orientation(videos[-1]) is not None
    orientation.offer_native_orientation(videos[0], {"supported": False})
    assert orientation._take_native_orientation(videos[0]) is None
    orientation._pending_native.clear()


def test_unsupported_native_layout_falls_back_to_the_ffmpeg_reader(tmp_path, monkeypatch):
    video = tmp_path / "u.mp4"
    video.write_bytes(b"x")

    class Module:
        @staticmethod
        def extract_orientation(_path):
            return {"supported": False}

    monkeypatch.setattr(native_gpmf, "compass_native_module", lambda: Module)
    assert orientation._read_native_orientation(video, 0.0, tmp_path, tmp_path / "t.npz", "s", "l") is None
