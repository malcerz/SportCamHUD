"""P10.61E3a: the whole compass path (attitude -> calibration -> reconstruction) with the native kernels
and with the Python reference, on synthetic rides whose true heading is known."""
from types import SimpleNamespace

import numpy as np
import pytest

from src import telemetry_compass_hybrid as hybrid
from src import telemetry_compass_orientation as orientation
from src import telemetry_native_gpmf as native_gpmf
from src.telemetry_compass_hybrid import DEFAULTS, rotate, wrap180

DT, DURATION = .01, 240
CONJ = np.array([1., -1., -1., -1.])


def multiply(a, b):
    return hybrid.multiply(np.asarray(a).T, np.asarray(b).T).T


def _q(axis, angle):
    angle = np.asarray(angle, dtype=float)
    return np.concatenate((np.cos(angle/2)[..., None], np.sin(angle/2)[..., None]*np.asarray(axis, dtype=float)), axis=-1)


def _ride(mount=((0, 1, 0), 0.0), stop=None):
    """IMU at 100 Hz of a camera whose lens is canonical +Y; ``mount`` turns the body in the camera frame."""
    t = np.arange(0, DURATION, DT)
    heading = 350+30*np.sin(t/12)+.05*t                       # crosses 359 -> 0 many times
    if stop:
        heading[(t >= stop[0]) & (t < stop[1])] = heading[np.searchsorted(t, stop[0])]
        heading[t >= stop[1]] += heading[np.searchsorted(t, stop[0])]-heading[np.searchsorted(t, stop[1])]
    q = multiply(multiply(_q((0, 0, 1), -np.deg2rad(heading)), _q((0, 1, 0), .15*np.sin(t*.8))),
                 _q((1, 0, 0), .1*np.sin(t*.4)))
    q = multiply(q, np.broadcast_to(_q(mount[0], np.deg2rad(mount[1])), q.shape))
    delta = multiply(q[:-1]*CONJ, q[1:])
    delta *= np.where(delta[:, :1] < 0, -1, 1)
    norm = np.linalg.norm(delta[:, 1:], axis=1)
    rates = delta[:, 1:]*(2*np.arctan2(norm, delta[:, 0])/np.maximum(norm, 1e-12)/DT)[:, None]
    accel = rotate(q*CONJ, np.tile([0., 0., 9.81], (len(t), 1)))
    # The IMU gives the azimuth of the lens axis (a tilted lens swings sideways with roll), less the constant
    # angle between lens and travel that the calibration removes; GPS then pulls it slowly to the course.
    lens = rotate(q, np.tile([0., 1., 0.], (len(t), 1)))
    azimuth = np.rad2deg(np.unwrap(np.arctan2(lens[:, 0], lens[:, 1])))
    lens_course = azimuth-np.median(wrap180(azimuth-heading))
    return t, heading, lens_course, np.column_stack((t, np.vstack((rates, rates[-1:])))), np.column_stack((t, accel))


def _gps(t, heading, stop=None, gap=None):
    """1 Hz positions and speed along the heading, 20 km/h."""
    v = np.full(len(t), 20/3.6)
    if stop:
        v[(t >= stop[0]) & (t < stop[1])] = 0
    rad = np.deg2rad(heading)
    north, east = np.cumsum(np.cos(rad)*v*DT), np.cumsum(np.sin(rad)*v*DT)
    lat = 10+north/111195
    track = np.column_stack((t, lat, 20+east/(111195*np.cos(np.deg2rad(lat)))))[::100]
    speed = np.column_stack((t, v*3.6))[::100]
    if gap:
        keep = (track[:, 0] < gap[0]) | (track[:, 0] >= gap[1])
        track, speed = track[keep], speed[keep]
    return track, speed


def _both(monkeypatch, gyro, accel, track, speed):
    """Final axes (native, Python); the native one must really come from the native module."""
    module = native_gpmf.compass_native_module()
    if module is None:
        pytest.skip("runtime sc_h_gpmf_native without the compass API")
    calls = []

    def counted(name):
        def call(*args):
            calls.append(name)
            return getattr(module, name)(*args)
        return call
    proxy = SimpleNamespace(**{n: counted(n) for n in ("integrate_gyro_attitude", "apply_reference_correction")})
    results = []
    for native in (proxy, None):
        monkeypatch.setattr(hybrid, "_compass_native", lambda native=native: native)
        axis, diag = hybrid.gyro_attitude(gyro, accel)
        observations, _ = hybrid.reference_observations(track, speed)
        results.append(hybrid.reconstruct(axis, observations, DEFAULTS, diag))
    return results[0], results[1], calls


def _error(axis, t, course, lens):
    """Distance from the span between course and lens azimuth (both the same for a level camera)."""
    course, lens = np.interp(axis[:, 0], t, course), np.interp(axis[:, 0], t, lens)
    return np.maximum(0, np.abs(wrap180(axis[:, 1]-(course+lens)/2))-np.abs(course-lens)/2)


def _check(native, python, t, course, lens, *, minimum_valid):
    np.testing.assert_array_equal(native.axis, python.axis)
    assert native.diagnostics == python.diagnostics
    valid = np.isfinite(native.axis[:, 1])
    assert valid.mean() >= minimum_valid
    assert np.percentile(_error(native.axis[valid], t, course, lens), 95) < 3.0
    return valid


@pytest.mark.parametrize("mount", [
    ((0, 1, 0), 0.0), ((0, 1, 0), 180.0), ((0, 1, 0), 90.0), ((1, 0, 0), 35.0), ((1, 0, 0), -40.0), ((0, 0, 1), 90.0),
], ids=["upright", "upside_down", "rolled_90", "lens_up_35", "lens_down_40", "side_facing"])
def test_camera_orientations(monkeypatch, mount):
    t, heading, lens, gyro, accel = _ride(mount)
    native, python, calls = _both(monkeypatch, gyro, accel, *_gps(t, heading))
    assert set(calls) == {"integrate_gyro_attitude", "apply_reference_correction"}
    _check(native, python, t, heading, lens, minimum_valid=.95)
    assert native.axis[:, 1].min() < 5 and native.axis[:, 1].max() > 355        # both sides of north


def test_standstill_keeps_the_heading(monkeypatch):
    stop = (100, 130)
    t, heading, lens, gyro, accel = _ride(stop=stop)
    native, python, _ = _both(monkeypatch, gyro, accel, *_gps(t, heading, stop=stop))
    _check(native, python, t, heading, lens, minimum_valid=.7)


def test_gps_gap_expires_and_recovers(monkeypatch):
    t, heading, lens, gyro, accel = _ride()
    native, python, _ = _both(monkeypatch, gyro, accel, *_gps(t, heading, gap=(120, 160)))
    valid = _check(native, python, t, heading, lens, minimum_valid=.7)
    ts = native.axis[:, 0]
    assert not valid[(ts > 135) & (ts < 158)].any()           # no invented heading inside a long outage
    assert valid[ts > 170].all()


def test_imu_hole_and_corrupted_samples(monkeypatch):
    t, heading, lens, gyro, accel = _ride()
    gyro[8000:8050, 1:] = np.nan
    gyro[9000:9010, 1:] = 1e6
    accel[15000:15040, 1:] = np.inf
    keep = (t < 60) | (t >= 63)
    native, python, _ = _both(monkeypatch, gyro[keep], accel[keep], *_gps(t, heading))
    np.testing.assert_array_equal(native.axis, python.axis)
    assert native.diagnostics["imu_segments"] == python.diagnostics["imu_segments"] >= 4
    ts = native.axis[:, 0]
    assert not np.isfinite(native.axis[(ts > 80.02) & (ts < 80.48), 1]).any()
    valid = np.isfinite(native.axis[:, 1])
    assert valid.any()
    assert np.percentile(_error(native.axis[valid], t, heading, lens), 95) < 3.0


@pytest.mark.parametrize("damage", ["reversed_time", "empty", "all_nan"])
def test_unusable_imu_is_unavailable_in_both_variants(monkeypatch, damage):
    t, heading, lens, gyro, accel = _ride()
    if damage == "reversed_time":
        gyro[500, 0] = gyro[498, 0]
    elif damage == "empty":
        gyro = gyro[:0]
    else:
        gyro[:, 1:] = np.nan
    native, python, _ = _both(monkeypatch, gyro, accel, *_gps(t, heading))
    np.testing.assert_array_equal(native.axis, python.axis)
    assert native.diagnostics["status"] == python.diagnostics["status"] == "unavailable"


@pytest.mark.parametrize("content", [b"", b"PK\x03\x04 truncated", b"not an archive"])
def test_damaged_result_cache_is_a_miss(tmp_path, content):
    path = tmp_path / "axis.npz"
    path.write_bytes(content)
    assert hybrid._load_result(path) is None
    good = hybrid.HybridResult(np.array([[1., 2.], [2., 3.]]), {"status": "ok"})
    hybrid._save_result(path, good)
    np.testing.assert_array_equal(hybrid._load_result(path).axis, good.axis)
    path.write_bytes(path.read_bytes()[:-40])                  # real archive cut at the end
    assert hybrid._load_result(path) is None


def test_damaged_orientation_cache_is_rebuilt(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"0"*64)
    stamps = np.arange(4, dtype=float)
    raw = {"supported": True, "CORI": (stamps, np.ones(4, dtype=np.int64), np.tile((1., 0., 0., 0.), (4, 1))),
           "GRAV": (stamps, np.ones(4, dtype=np.int64), np.tile((0., 0., 1.), (4, 1))),
           "gps_quality": np.empty((0, 4)), "tags": [], "seen": [b"CORI", b"GRAV"], "origin_stmp_us": 0.0}
    monkeypatch.setattr(native_gpmf, "compass_native_module", lambda: object())
    orientation.offer_native_orientation(video, raw)
    first, _ = orientation.read_orientation(video, 100.0, cache_dir=tmp_path / "cache")
    files = [p for p in (tmp_path / "cache").rglob("*.npz")]
    assert files
    for path in files:
        path.write_bytes(path.read_bytes()[:-40])
    orientation.offer_native_orientation(video, raw)
    again, meta = orientation.read_orientation(video, 100.0, cache_dir=tmp_path / "cache")
    assert not meta["cache_hit"]
    np.testing.assert_array_equal(first["CORI"], again["CORI"])


@pytest.mark.parametrize("cut", [40, None], ids=["cut", "zero_bytes"])
def test_damaged_dji_cache_is_a_miss(tmp_path, monkeypatch, cut):
    from src import telemetry_dji
    clip = tmp_path / "DJI_0001.MP4"
    clip.write_bytes(b"1"*32)
    cache = tmp_path / "dji.npz"
    monkeypatch.setattr(telemetry_dji, "_cache_path", lambda _source: cache)
    np.savez(cache, meta=np.frombuffer(b"{}", dtype=np.uint8))
    cache.write_bytes(cache.read_bytes()[:-cut] if cut else b"")
    assert telemetry_dji._read_cache(clip) is None
