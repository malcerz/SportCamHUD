"""Offline, opt-in GPS/FIT anchored relative attitude reconstruction.

No magnetic-north estimate is obtained from acceleration. A rigid camera mount
is required. Independent IMU segments are calibrated independently; a missing
anchor leaves them unavailable. Rendering only interpolates the prepared axis.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time
import zipfile

import numpy as np

ALGORITHM_VERSION = 3  # 3: sliding calibration windows and late-stretch recovery
DEFAULTS = {
    "compass_heading_mode": "gps_imu",
    "compass_reference_source": "fit",
    "gps_stabilization_seconds": 30.0,
    "min_calibration_seconds": 30.0,
    "max_calibration_seconds": 300.0,
    "min_calibration_speed_kmh": 8.0,
    "compass_drift_correction": True,
    "compass_mount_offset_deg": 0.0,
    "compass_imu_method": "auto",
}
# GPS/FIT + IMU reconstruction is the only compass mode. The IMU policy is
# fixed to "auto" (CORI only when its gravity-frame check passes, else
# GYRO+ACCL) and the camera offset to 0; values stored by older layouts
# (standard mode, forced CORI/GYRO, offset) are ignored.
FIXED = {"compass_heading_mode": "gps_imu", "compass_imu_method": "auto", "compass_mount_offset_deg": 0.0}


def hybrid_enabled(cfg):
    """True for every configured and actively enabled compass."""
    if not isinstance(cfg, dict) or not bool(cfg):
        return False
    return cfg.get("enabled", True) is not False


def is_compass_active(layout_or_cfg):
    """Unified condition: True only when compass is present and actively enabled in layout/config."""
    if not isinstance(layout_or_cfg, dict) or not layout_or_cfg:
        return False
    if "indicators" not in layout_or_cfg:
        return hybrid_enabled(layout_or_cfg)

    indicators = layout_or_cfg.get("indicators", {})
    if not isinstance(indicators, dict):
        return False
    compass_cfg = indicators.get("compass")
    if isinstance(compass_cfg, dict) and hybrid_enabled(compass_cfg):
        return True
    for k, v in indicators.items():
        if isinstance(v, dict) and hybrid_enabled(v):
            if v.get("form") == "compass" or v.get("gauge_style") == "compass" or "compass" in str(k).lower():
                return True
    return False


def parameters(cfg):
    return {key: FIXED.get(key, cfg.get(key, value)) for key, value in DEFAULTS.items()}


def timestamp(value):
    if isinstance(value, datetime):
        return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).timestamp()
    return float(value)


def sample_array(samples, vector=False):
    backing = getattr(samples, "_arr", None)
    if backing is not None:
        return np.asarray(backing, dtype=np.float64)
    if isinstance(samples, np.ndarray):
        return np.asarray(samples, dtype=np.float64)
    width = 4 if vector else 2
    if not samples:
        return np.empty((0, width), dtype=np.float64)
    return np.asarray([(timestamp(dt), *(value if vector else (np.nan if value is None else value,)))
                       for dt, value in samples], dtype=np.float64)


def track_array(track):
    backing = getattr(track, "_arr", None)
    if backing is not None:
        return np.asarray(backing, dtype=np.float64)
    if isinstance(track, np.ndarray):
        return np.asarray(track, dtype=np.float64)
    return np.asarray([(timestamp(t), lat, lon) for t, lat, lon in (track or [])], dtype=float).reshape(-1, 3)


def wrap180(value):
    return (np.asarray(value) + 180.0) % 360.0 - 180.0


def rotate(q, vectors):
    q = np.asarray(q)
    v = np.asarray(vectors)
    u = q[..., 1:]
    return v + 2 * (q[..., :1] * np.cross(u, v) + np.cross(u, np.cross(u, v)))


def multiply(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return np.array((aw*bw-ax*bx-ay*by-az*bz, aw*bx+ax*bw+ay*bz-az*by,
                     aw*by-ax*bz+ay*bw+az*bx, aw*bz+ax*by-ay*bx+az*bw))


def align_vectors(source, target):
    a = np.array(source, dtype=float, copy=True)
    b = np.array(target, dtype=float, copy=True)
    a /= np.linalg.norm(a)
    b /= np.linalg.norm(b)
    dot = float(a @ b)
    if dot < -0.999999:
        axis = np.cross(a, [1., 0., 0.])
        if np.linalg.norm(axis) < .1:
            axis = np.cross(a, [0., 1., 0.])
        return np.r_[0., axis / np.linalg.norm(axis)]
    q = np.r_[1.0 + dot, np.cross(a, b)]
    return q / np.linalg.norm(q)


def _yaw(q, up, forward):
    """Compass clockwise azimuth of the optical axis, independent of roll."""
    f = rotate(q, np.broadcast_to(forward, (len(q), 3)))
    projected = f-(f @ up)[:, None]*up
    horizontal = np.linalg.norm(projected, axis=1)
    valid = np.flatnonzero(horizontal >= .15)
    if not len(valid):
        return None
    north = projected[valid[0]].copy()
    north /= np.linalg.norm(north)
    east = np.cross(north, up)
    angles = np.arctan2(f @ east, f @ north)
    angles[horizontal < .15] = np.nan  # lens points near vertical: yaw undefined
    return np.rad2deg(angles)


def cori_attitude(cori, gravity):
    """Accept CORI only with a consistent gravity frame, never by norm alone."""
    if len(cori) < 3 or len(gravity) < 3:
        return None, {"reason": "CORI/GRAV missing"}
    q = np.asarray(cori[:, 1:], dtype=float)
    norms = np.linalg.norm(q, axis=1)
    if np.any(~np.isfinite(norms)) or np.any(abs(norms-1) > .05):
        return None, {"reason": "CORI invalid quaternion norm"}
    q = q / norms[:, None]
    g = np.column_stack([np.interp(cori[:, 0], gravity[:, 0], gravity[:, i]) for i in (1, 2, 3)])
    gnorm = np.linalg.norm(g, axis=1)
    if np.any(gnorm < .5) or np.any(gnorm > 1.5):
        return None, {"reason": "GRAV invalid norm"}
    # GoPro GRAV follows the camera accelerometer's up/specific-force sign.
    wg = rotate(q, g / gnorm[:, None])
    up = np.median(wg, axis=0)
    up /= np.linalg.norm(up)
    errors = np.rad2deg(np.arccos(np.clip(wg @ up, -1, 1)))
    p95 = float(np.percentile(errors, 95))
    if p95 > 5.0:
        return None, {"reason": "CORI gravity-frame consistency failed", "gravity_p95_deg": p95}
    yaw = _yaw(q, up, np.array([0., 0., 1.]))
    if yaw is None:
        return None, {"reason": "CORI optical axis vertical"}
    return np.column_stack((cori[:, 0], yaw)), {"method": "CORI+GRAV", "gravity_p95_deg": p95}


def _compass_native():
    """Native module when it provides the compass API; None selects the Python reference code."""
    from src.telemetry_native_gpmf import compass_native_module
    return compass_native_module()


def integrate_segment_python(ts, rates, accel, q0):
    """Reference integration of one contiguous segment; mirrored by the native module.

    Works on Python floats: the arithmetic is the same as on NumPy scalars, without their overhead.
    """
    n = len(ts)
    quats = [tuple(float(v) for v in q0)] * n
    qw, qx, qy, qz = quats[0]
    ts_seg = np.asarray(ts, dtype=float).tolist()
    r_x, r_y, r_z = (np.asarray(rates[:, k], dtype=float).tolist() for k in range(3))
    ax, ay, az = (np.asarray(accel[:, k], dtype=float).tolist() for k in range(3))
    for i in range(1, n):
        dt = ts_seg[i]-ts_seg[i-1]
        om_x = 0.5 * (r_x[i-1] + r_x[i])
        om_y = 0.5 * (r_y[i-1] + r_y[i])
        om_z = 0.5 * (r_z[i-1] + r_z[i])
        angle = math.sqrt(om_x*om_x + om_y*om_y + om_z*om_z) * dt
        half_ang = angle * 0.5
        cos_half = math.cos(half_ang)
        s = math.sin(half_ang) * dt / angle if angle > 1e-12 else dt * 0.5
        dqw = cos_half
        dqx = om_x * s
        dqy = om_y * s
        dqz = om_z * s

        nw = qw*dqw - qx*dqx - qy*dqy - qz*dqz
        nx = qw*dqx + qx*dqw + qy*dqz - qz*dqy
        ny = qw*dqy - qx*dqz + qy*dqw + qz*dqx
        nz = qw*dqz + qx*dqy - qy*dqx + qz*dqw

        inv_norm = 1.0 / math.sqrt(nw*nw + nx*nx + ny*ny + nz*nz)
        qw = nw * inv_norm
        qx = nx * inv_norm
        qy = ny * inv_norm
        qz = nz * inv_norm

        an = math.sqrt(ax[i]*ax[i] + ay[i]*ay[i] + az[i]*az[i])
        if 8.3 <= an <= 11.3:
            # Expected gravity direction in body frame: rotate(q_conj, [0, 0, 1])
            exp_x = 2.0 * (-qw*qy + qz*qx)
            exp_y = 2.0 * (qw*qx + qz*qy)
            exp_z = 1.0 - 2.0 * (qx*qx + qy*qy)

            inv_an = 1.0 / an
            c_ax = ax[i] * inv_an
            c_ay = ay[i] * inv_an
            c_az = az[i] * inv_an

            corr_x = c_ay * exp_z - c_az * exp_y
            corr_y = c_az * exp_x - c_ax * exp_z
            corr_z = c_ax * exp_y - c_ay * exp_x

            k = 0.25 * dt
            dqw = 1.0
            dqx = corr_x * k
            dqy = corr_y * k
            dqz = corr_z * k

            nw = qw*dqw - qx*dqx - qy*dqy - qz*dqz
            nx = qw*dqx + qx*dqw + qy*dqz - qz*dqy
            ny = qw*dqy - qx*dqz + qy*dqw + qz*dqx
            nz = qw*dqz + qx*dqy - qy*dqx + qz*dqw

            inv_norm = 1.0 / math.sqrt(nw*nw + nx*nx + ny*ny + nz*nz)
            qw = nw * inv_norm
            qx = nx * inv_norm
            qy = ny * inv_norm
            qz = nz * inv_norm

        quats[i] = (qw, qx, qy, qz)
    return np.asarray(quats, dtype=float)


def integrate_segment(ts, rates, accel, q0):
    native = _compass_native()
    if native is not None:
        return native.integrate_gyro_attitude(ts, rates, accel, q0)
    return integrate_segment_python(ts, rates, accel, q0)


def gyro_attitude(gyro, accel, *, max_gap=.15, forward=(0., 1., 0.)):
    """Full body->world quaternion integration with gated gravity correction.

    Input is the existing parser's canonical XYZ, rad/s and m/s² (ZXY raw).
    GoPro optical axis is canonical Y; image rotation around that axis does
    not change the lens direction. No raw-Z-only integration is used.
    """
    if len(gyro) < 3 or len(accel) < 3:
        return np.empty((0, 2)), {"reason": "GYRO+ACCL missing"}
    if np.any(np.diff(gyro[:, 0]) <= 0) or np.any(np.diff(accel[:, 0]) <= 0):
        return np.empty((0, 2)), {"reason": "IMU timestamps not strictly increasing"}
    # Retain native timestamps at ~100 Hz; trapezoid-mean rates preserve turns.
    edges = np.r_[0, np.flatnonzero(np.diff(np.floor((gyro[:, 0]-gyro[0, 0])*100)))+1, len(gyro)]
    sums = np.add.reduceat(gyro[:, 1:], edges[:-1], axis=0)
    rates = sums / np.diff(edges)[:, None]
    ts = gyro[edges[:-1], 0].copy()
    av = np.column_stack([np.interp(ts, accel[:, 0], accel[:, k]) for k in (1, 2, 3)])
    nearest = np.searchsorted(accel[:, 0], ts)
    nearest = np.clip(nearest, 1, len(accel)-1)
    distance = np.minimum(abs(ts-accel[nearest, 0]), abs(ts-accel[nearest-1, 0]))
    good = np.isfinite(rates).all(axis=1) & np.isfinite(av).all(axis=1) & (distance <= max_gap)
    good &= (np.linalg.norm(rates, axis=1) < 20)
    up = np.array([0., 0., 1.])
    result = np.full((len(ts), 2), np.nan)
    result[:, 0] = ts
    start = 0
    segments = 0
    while start < len(ts):
        if not good[start] or not (5 < np.linalg.norm(av[start]) < 15):
            start += 1
            continue
        end = start+1
        while end < len(ts) and good[end] and ts[end]-ts[end-1] <= max_gap:
            end += 1
        q = align_vectors(av[start], up)
        quats = integrate_segment(ts[start:end], rates[start:end], av[start:end], q)
        yaw = _yaw(quats, up, np.asarray(forward))
        if yaw is not None:
            result[start:end, 1] = yaw
            # Explicit separator prevents interpolation across segment resets.
            if start:
                result[start-1, 1] = np.nan
        segments += 1
        start = end
    return result, {"method": "GYRO+ACCL quaternion", "imu_segments": segments, "integration_hz": 100}


# Quaternion convention tag set by src.telemetry_dji for dvtm_ac203/204/206.
DJI_AC20X_QUATERNION_FRAME = "dji_ac20x_body_to_world_z_down"


def dji_quaternion_attitude(quat, accel, *, forward=(0., 1., 0.)):
    """Relative lens azimuth from the attitude DJI Osmo Action 4/5/6 records.

    The camera writes one fused body->world quaternion (w, x, y, z) per video
    frame and no gyroscope. It is accepted only when the camera's own
    accelerometer, rotated into that world frame and averaged over ~1 s,
    agrees with a single vertical (median deviation <= 5 deg, the CORI/GRAV
    limit; raw accelerometer includes ride dynamics, so the median, not p95,
    is gated). Its yaw is relative (no magnetometer): north comes only from
    the FIT/GPS calibration in ``reconstruct``. Body +Y is the lens axis.
    """
    if len(quat) < 3:
        return None, {"reason": "DJI quaternion missing"}
    if len(accel) < 3:
        return None, {"reason": "DJI quaternion present, ACCL missing (gravity-frame check impossible)"}
    if np.any(np.diff(quat[:, 0]) <= 0):
        return None, {"reason": "DJI quaternion timestamps not strictly increasing"}
    q = np.asarray(quat[:, 1:5], dtype=float)
    norms = np.linalg.norm(q, axis=1)
    if np.any(~np.isfinite(norms)) or np.any(abs(norms-1) > .05):
        return None, {"reason": "DJI quaternion invalid norm"}
    q = q / norms[:, None]
    a = np.column_stack([np.interp(quat[:, 0], accel[:, 0], accel[:, i]) for i in (1, 2, 3)])
    world = rotate(q, a)
    dt = float(np.median(np.diff(quat[:, 0])))
    window = max(1, int(round(1.0 / max(dt, 1e-3))))
    kernel = np.ones(window) / window
    smooth = np.column_stack([np.convolve(world[:, i], kernel, mode="same") for i in range(3)])
    snorm = np.linalg.norm(smooth, axis=1)
    usable = snorm > 1e-6
    if np.count_nonzero(usable) < 3:
        return None, {"reason": "DJI ACCL has no gravity signal"}
    direction = smooth[usable] / snorm[usable, None]
    up = np.median(direction, axis=0)
    up /= np.linalg.norm(up)
    errors = np.rad2deg(np.arccos(np.clip(direction @ up, -1, 1)))
    p50 = float(np.percentile(errors, 50))
    p95 = float(np.percentile(errors, 95))
    diag = {"gravity_p50_deg": p50, "gravity_p95_deg": p95, "world_up": [float(v) for v in up],
            "quaternion_rate_hz": 1.0 / dt if dt > 0 else None}
    if p50 > 5.0:
        return None, {"reason": "DJI quaternion gravity-frame consistency failed", **diag}
    yaw = _yaw(q, up, np.asarray(forward, dtype=float))
    if yaw is None:
        return None, {"reason": "DJI lens axis vertical", **diag}
    return np.column_stack((quat[:, 0], yaw)), {"method": "DJI ac20x quaternion+ACCL", **diag}


def _imu_inventory(gyro, accel, quat, frame):
    """What was read, for a precise unavailable message."""
    text = f"odczytano GYRO {len(gyro)}, ACCL {len(accel)}, kwaternion {len(quat)}"
    if len(quat):
        text += f" ({frame or 'nieznana konwencja'})"
    return text


@dataclass
class HybridResult:
    axis: np.ndarray = field(default_factory=lambda: np.empty((0, 2)))
    diagnostics: dict = field(default_factory=dict)

    @property
    def samples(self):
        from src.telemetry_processed_cache import LazySampleList
        return LazySampleList(self.axis, tz_aware=False)

    def lookup(self, when):
        value = sample_hybrid_axis(self.axis, np.asarray([timestamp(when)]))[0]
        return float(value) if np.isfinite(value) else None


def sample_hybrid_axis(axis, targets):
    """One canonical microsecond time grid and float32 presentation contract."""
    targets = np.round(np.asarray(targets, dtype=float), 6)
    output = np.full(len(targets), np.nan, dtype=np.float32)
    if not len(axis):
        return output
    indices = np.searchsorted(axis[:, 0], targets, side="right")-1
    good = (indices >= 0) & (targets <= axis[-1, 0]+1e-6)
    indices = np.clip(indices, 0, len(axis)-1)
    good &= np.isfinite(axis[indices, 1])
    nxt = np.minimum(indices+1, len(axis)-1)
    interpolate = good & np.isfinite(axis[nxt, 1]) & (nxt != indices)
    values = axis[indices, 1].copy()
    span = axis[nxt[interpolate], 0]-axis[indices[interpolate], 0]
    frac = (targets[interpolate]-axis[indices[interpolate], 0])/span
    values[interpolate] += wrap180(axis[nxt[interpolate], 1]-values[interpolate])*frac
    output[good] = values[good] % 360
    return output


def reference_observations(track, speed=None, quality=None):
    """Independent ~1 Hz position evidence, with centred course timestamps.

    High-rate duplicates cannot multiply the calibration's effective sample
    count. A fix flag alone never overrides impossible displacement or gaps.
    """
    track = np.asarray(track, dtype=float)
    if len(track) < 4:
        return np.empty((0, 4)), {"gps_rejected": len(track)}
    valid = np.isfinite(track).all(axis=1) & (abs(track[:, 1]) <= 90) & (abs(track[:, 2]) <= 180)
    valid &= ~((track[:, 1] == 0) & (track[:, 2] == 0))
    if np.any(np.diff(track[:, 0]) <= 0):
        return np.empty((0, 4)), {"reason": "GPS timestamps not strictly increasing"}
    bins = np.floor(track[:, 0]-track[0, 0]).astype(np.int64)
    indices = np.r_[0, np.flatnonzero(np.diff(bins))+1]
    points = track[indices]
    good = valid[indices].copy()
    lat = np.deg2rad(points[:, 1])
    lon = np.deg2rad(points[:, 2])
    dt = np.diff(points[:, 0])
    dlat = np.diff(lat)
    dlon = np.diff(lon)
    h = np.sin(dlat/2)**2 + np.cos(lat[:-1])*np.cos(lat[1:])*np.sin(dlon/2)**2
    distance = 6371000*2*np.arcsin(np.sqrt(np.clip(h, 0, 1)))
    velocity = distance / np.maximum(dt, 1e-6) * 3.6
    link_good = (dt > 0) & (dt <= 2.5) & (velocity <= 100)
    good[1:] &= link_good
    good[:-1] &= link_good
    # An isolated point can have plausible speed but implausible acceleration.
    if len(velocity) > 1:
        acceleration_ok = abs(np.diff(velocity))/np.maximum(dt[1:], .1) <= 25
        good[1:-1] &= acceleration_ok
    if quality is not None and len(quality):
        quality = quality[np.isfinite(quality).all(axis=1)]
        if len(quality):
            qi = np.searchsorted(quality[:, 0], points[:, 0], side="right")-1
            qi = np.clip(qi, 0, len(quality)-1)
            good &= abs(quality[qi, 0]-points[:, 0]) <= 1.5
            good &= (quality[qi, 2] >= 3) & (quality[qi, 1] <= 5.0)
    # Central displacement gives course at the actual midpoint, rather than
    # assigning the heading of a trailing multi-second baseline to its end.
    a, b = np.arange(len(points)-2), np.arange(2, len(points))
    x = np.sin(lon[b]-lon[a])*np.cos(lat[b])
    y = np.cos(lat[a])*np.sin(lat[b])-np.sin(lat[a])*np.cos(lat[b])*np.cos(lon[b]-lon[a])
    heading = np.rad2deg(np.arctan2(x, y)) % 360
    span = points[b, 0]-points[a, 0]
    hh = np.sin((lat[b]-lat[a])/2)**2 + np.cos(lat[a])*np.cos(lat[b])*np.sin((lon[b]-lon[a])/2)**2
    displacement = 6371000*2*np.arcsin(np.sqrt(np.clip(hh, 0, 1)))
    measured_speed = displacement/np.maximum(span, 1e-6)*3.6
    consistent = good[a] & good[a+1] & good[b] & (span <= 4.0)
    if speed is not None and len(speed):
        si = np.searchsorted(speed[:, 0], points[a+1, 0], side="right")-1
        si = np.clip(si, 0, len(speed)-1)
        reported = speed[si, 1]
        consistent &= np.isfinite(reported) & (abs(speed[si, 0]-points[a+1, 0]) <= 2.5)
        consistent &= abs(measured_speed-reported) <= np.maximum(15., reported*.6)
    observations = np.column_stack(((points[a, 0]+points[b, 0])/2, heading, measured_speed, consistent))
    # Stationary coordinates can confirm a fix, but never anchor a heading.
    observations[displacement < 2., 1] = np.nan
    return observations, {"independent_gps_samples": len(observations),
                          "gps_rejected": int(np.count_nonzero(~consistent))}


def _fit_anchor(times, relative, heading, *, drift_enabled, target_start):
    """Robust circular offset and a statistically gated linear drift model."""
    delta = wrap180(heading-relative)
    center = float(np.rad2deg(np.angle(np.mean(np.exp(1j*np.deg2rad(delta))))))
    center += float(np.median(wrap180(delta-center)))
    residual = wrap180(delta-center)
    keep = abs(residual) <= max(6., min(25., 4.5*float(np.median(abs(residual)))))
    if np.count_nonzero(keep) < 20 or np.mean(keep) < .75:
        return None, "too many angular outliers"
    t0 = float(np.mean(times[keep]))
    x = times-t0
    # Unwrap *differences around a robust circular centre*, never azimuths by
    # an arithmetic average. Huber trimming removes outlier GPS fixes.
    slope = 0.
    intercept = center
    for _ in range(4):
        xx = x[keep]
        yy = residual[keep]
        slope = float(np.sum(xx*(yy-np.mean(yy))) / max(np.sum(xx*xx), 1e-9))
        intercept = center+float(np.mean(yy))
        errors = wrap180(delta-intercept-slope*x)
        sigma = max(.05, float(1.4826*np.median(abs(errors[keep]-np.median(errors[keep])))))
        new_keep = abs(errors) <= max(5., min(20., 3*sigma))
        if np.count_nonzero(new_keep) < 20:
            break
        keep = new_keep
    if np.mean(keep) < .75:
        return None, "too many angular outliers"
    linear_error = wrap180(delta-intercept-slope*x)
    offset = center+float(np.median(wrap180(delta[keep]-center)))
    offset_error = wrap180(delta-offset)
    stderr = sigma/math.sqrt(max(float(np.sum(x[keep]**2)), 1e-9))
    linear_p95 = float(np.percentile(abs(linear_error[keep]), 95))
    offset_p95 = float(np.percentile(abs(offset_error[keep]), 95))
    use_drift = bool(drift_enabled and np.ptp(times[keep]) >= 25 and abs(slope) > 2.5*stderr
                     and abs(slope) <= .5 and linear_p95 < offset_p95*.8)
    errors = linear_error if use_drift else offset_error
    p95 = float(np.percentile(abs(errors[keep]), 95))
    if p95 > 10.:
        return None, "angular dispersion exceeds 10 degrees"
    # Independent turn agreement catches the wrong yaw/gyro sign, even if a
    # linear trend could superficially absorb part of a short steady turn.
    gps_turn = wrap180(np.diff(heading))
    imu_turn = wrap180(np.diff(relative))
    turn_mask = keep[1:] & keep[:-1] & (np.diff(times) <= 2.5)
    turn_corr = None
    if np.count_nonzero(turn_mask) >= 15 and np.std(gps_turn[turn_mask]) > 1.5:
        aa, bb = gps_turn[turn_mask], imu_turn[turn_mask]
        turn_corr = float(np.corrcoef(aa, bb)[0, 1]) if np.std(bb) > .01 else -1.
        gain = float(np.sum(aa*bb)/max(np.sum(bb*bb), 1e-9))
        if turn_corr < .45 or not .45 <= gain <= 1.8:
            return None, "GPS/IMU turn sign or scale mismatch"
    # The bound is an estimate, not an absolute guarantee. It is checked again
    # against masked GPS/FIT holdouts in the real-data validation harness.
    rate_bound = max(.02, 2.5*stderr) if use_drift else max(.02, abs(slope)+2.5*stderr)
    back_uncertainty = math.hypot(p95, (t0-target_start)*rate_bound)
    if drift_enabled and back_uncertainty > 20:
        return None, "backward drift uncertainty requires a longer calibration"
    return {"offset_deg": float(intercept if use_drift else offset),
            "drift_deg_s": slope if use_drift else 0., "drift_applied": use_drift,
            "drift_standard_error": stderr, "drift_rate_bound_deg_s": rate_bound,
            "origin_ts": t0, "error_median_deg": float(np.median(abs(errors[keep]))),
            "error_p95_deg": p95, "error_max_deg": float(np.max(abs(errors[keep]))),
            "accepted_samples": int(np.count_nonzero(keep)), "rejected_samples": int(np.count_nonzero(~keep)),
            "backward_uncertainty_deg": back_uncertainty, "turn_correlation": turn_corr}, "ok"


def calibrate_segment(imu, observations, cfg):
    minimum = float(cfg["min_calibration_seconds"])
    maximum = float(cfg["max_calibration_seconds"])
    stabilization = float(cfg["gps_stabilization_seconds"])
    if not (30 <= minimum <= maximum <= 300) or stabilization < 30:
        return None, {"status": "invalid_parameters", "reason": "Require stabilization>=30 and 30<=min<=max<=300"}
    selected = observations[(observations[:, 0] >= imu[0, 0]) & (observations[:, 0] <= imu[-1, 0])]
    stable_start = None
    detected = None
    calibration_start = None
    candidate = []
    attempts = []
    checkpoints = sorted(set([minimum, maximum]+[v for v in (60, 120, 180, 240, 300) if minimum < v < maximum]))
    checkpoint = 0
    last_ts = None
    relative = np.rad2deg(np.unwrap(np.deg2rad(imu[:, 1])))
    relative_at = np.interp(selected[:, 0], imu[:, 0], relative).tolist()
    for row, relative_heading in zip(selected.tolist(), relative_at):
        ts, heading, speed, good = row
        if not good or (last_ts is not None and ts-last_ts > 2.5):
            stable_start = detected = calibration_start = None
            candidate = []
            checkpoint = 0
        last_ts = ts
        if not good:
            continue
        if stable_start is None:
            stable_start = ts
        # A stable fix needs a continuous five-second *segment*, then the
        # separate stabilization timer starts. Not 30 s from the first fix.
        if detected is None and ts-stable_start >= 5.:
            detected = ts
        if detected is None or ts-detected < stabilization:
            continue
        if calibration_start is None:
            calibration_start = ts
        elapsed = ts-calibration_start
        if np.isfinite(heading) and speed >= float(cfg["min_calibration_speed_kmh"]):
            candidate.append((ts, relative_heading, heading))
        if checkpoint >= len(checkpoints) or elapsed < checkpoints[checkpoint]-1e-4:
            continue
        window = checkpoints[checkpoint]
        checkpoint += 1
        model = None
        reason = "insufficient independent moving samples or temporal coverage"
        if len(candidate) >= max(20, int(window*.65)) and candidate[-1][0]-candidate[0][0] >= window*.8:
            vals = np.asarray(candidate)
            model, reason = _fit_anchor(vals[:, 0], vals[:, 1], vals[:, 2]+float(cfg["compass_mount_offset_deg"]),
                                        drift_enabled=bool(cfg["compass_drift_correction"]), target_start=imu[0, 0])
        attempts.append({"window_seconds": window, "status": reason, "samples": len(candidate)})
        if model is not None:
            model.update(stable_fix_ts=float(detected), calibration_start_ts=float(calibration_start),
                         calibration_end_ts=float(ts), window_seconds=float(elapsed))
            return model, {"status": "ok", "attempts": attempts}
        if checkpoint == len(checkpoints) and model is None and reason != "insufficient independent moving samples or temporal coverage":
            return None, {"status": "insufficient_quality", "attempts": attempts, "reason": reason}
    # If initial checkpoints starting from calibration_start didn't fit,
    # evaluate later stretches and sliding windows across the full dataset.
    if calibration_start is not None and len(candidate) >= 20:
        vals = np.asarray(candidate)
        end_ts = float(vals[-1, 0])
        shift = 0.
        while end_ts-(calibration_start+shift) >= minimum:
            sub = vals[vals[:, 0] >= calibration_start+shift]
            span = end_ts-(calibration_start+shift)
            model = None
            reason = "insufficient independent moving samples or temporal coverage"
            if len(sub) >= max(20, int(span*.65)) and sub[-1, 0]-sub[0, 0] >= span*.8:
                model, reason = _fit_anchor(sub[:, 0], sub[:, 1], sub[:, 2]+float(cfg["compass_mount_offset_deg"]),
                                            drift_enabled=bool(cfg["compass_drift_correction"]), target_start=imu[0, 0])
            attempts.append({"window_seconds": round(span, 3), "start_offset_s": shift, "to_end_of_data": True,
                             "status": reason, "samples": len(sub)})
            if model is not None:
                model.update(stable_fix_ts=float(detected), calibration_start_ts=float(calibration_start+shift),
                             calibration_end_ts=end_ts, window_seconds=float(span))
                return model, {"status": "ok", "attempts": attempts}
            shift += 15.

        # Also try candidate sliding windows of standard sizes
        for win in [300., 180., 120., 60., 30.]:
            if win < minimum:
                continue
            shift = 0.
            while calibration_start + shift + win <= end_ts:
                t0 = calibration_start + shift
                t1 = t0 + win
                sub = vals[(vals[:, 0] >= t0) & (vals[:, 0] <= t1)]
                if len(sub) >= max(20, int(win*.65)) and sub[-1, 0]-sub[0, 0] >= win*.8:
                    model, reason = _fit_anchor(sub[:, 0], sub[:, 1], sub[:, 2]+float(cfg["compass_mount_offset_deg"]),
                                                drift_enabled=bool(cfg["compass_drift_correction"]), target_start=imu[0, 0])
                    attempts.append({"window_seconds": win, "start_offset_s": shift, "sliding_window": True,
                                     "status": reason, "samples": len(sub)})
                    if model is not None:
                        model.update(stable_fix_ts=float(detected), calibration_start_ts=float(t0),
                                     calibration_end_ts=float(t1), window_seconds=float(win))
                        return model, {"status": "ok", "attempts": attempts}
                shift += 15.
    return None, {"status": "insufficient_data", "attempts": attempts,
                  "reason": "No stable fix followed by a sufficiently long calibration"}


def apply_reference_python(ts, predicted, permitted, oi, observations, calibration_end_ts, min_speed, mount_offset):
    """Reference correction loop; mirrored by the native module."""
    times = np.asarray(ts, dtype=float).tolist()
    predicted = np.asarray(predicted, dtype=float).tolist()
    permitted = np.asarray(permitted, dtype=bool).tolist()
    indices = np.asarray(oi).tolist()
    rows = np.asarray(observations, dtype=float).tolist()
    correction = 0.
    target_correction = 0.
    last_good = calibration_end_ts
    previous_obs = -1
    for k, t in enumerate(times):
        if t < calibration_end_ts:
            continue
        j = indices[k]
        if j >= 0 and j != previous_obs:
            previous_obs = j
            _, heading, speed, good = rows[j]
            if good and math.isfinite(heading) and speed >= min_speed:
                innovation = (heading+mount_offset-predicted[k]-correction + 180.0) % 360.0 - 180.0
                if abs(innovation) <= 25:
                    target_correction = correction+innovation
                    last_good = t
        dt = t-times[k-1] if k else 0.
        correction += (1-math.exp(-dt/2.))*(target_correction-correction)
        predicted[k] += correction
        permitted[k] = t-last_good <= 10.
    return np.asarray(predicted, dtype=float), np.asarray(permitted, dtype=bool)


def apply_reference(ts, predicted, permitted, oi, observations, calibration_end_ts, min_speed, mount_offset):
    native = _compass_native()
    if native is None:
        return apply_reference_python(ts, predicted, permitted, oi, observations,
                                      calibration_end_ts, min_speed, mount_offset)
    predicted, permitted = native.apply_reference_correction(
        ts, predicted, permitted, oi, observations, calibration_end_ts, min_speed, mount_offset)
    return predicted, permitted.astype(bool)


def reconstruct(relative_axis, observations, cfg, imu_diagnostics=None):
    """Reconstruct within each contiguous IMU segment, never across a hole."""
    cfg = parameters(cfg)
    out = np.array(relative_axis, copy=True, dtype=float)
    if not len(out):
        return HybridResult(out, {"status": "unavailable", **(imu_diagnostics or {})})
    out[:, 1] = np.nan
    segments = []
    i = 0
    reconstructed_count = 0
    for_start = np.isfinite(relative_axis[:, 1])
    while i < len(out):
        if not for_start[i]:
            i += 1
            continue
        end = i+1
        while end < len(out) and for_start[end] and 0 < out[end, 0]-out[end-1, 0] <= .15:
            end += 1
        segment = relative_axis[i:end]
        model, diag = calibrate_segment(segment, observations, cfg)
        if model is not None:
            ts = segment[:, 0]
            yaw = np.rad2deg(np.unwrap(np.deg2rad(segment[:, 1])))
            predicted = yaw+model["offset_deg"]+model["drift_deg_s"]*(ts-model["origin_ts"])
            uncertainty = np.hypot(model["error_p95_deg"], abs(ts-model["origin_ts"])*model["drift_rate_bound_deg_s"])
            permitted = uncertainty <= 20
            # Anchor trustworthy post-calibration GPS with a short correction
            # time constant; the IMU retains actual rapid turns. Outliers are
            # gated, and long GPS gaps explicitly expire the estimate.
            oi = np.searchsorted(observations[:, 0], ts, side="right")-1
            predicted, permitted = apply_reference(
                ts, predicted, permitted, oi, observations, model["calibration_end_ts"],
                float(cfg["min_calibration_speed_kmh"]), float(cfg["compass_mount_offset_deg"]))
            out[i:end, 1] = np.where(permitted, predicted % 360, np.nan)
            reconstructed_count += int(np.count_nonzero(permitted & (ts < model["calibration_end_ts"])))
            diag["model"] = model
            diag["reconstructed_start_ts"] = float(ts[np.flatnonzero(permitted)[0]]) if np.any(permitted) else None
        segments.append(diag)
        # The sample just before a reset must not interpolate into the new one.
        if i and end-i:
            out[i-1, 1] = np.nan
        i = end
    out[:, 0] = np.round(out[:, 0], 6)
    out[:, 1] = out[:, 1].astype(np.float32)
    valid = int(np.count_nonzero(np.isfinite(out[:, 1])))
    return HybridResult(out, {"status": "ok" if valid else "unavailable", "segments": segments,
                              "valid_percent": valid/max(1, len(out))*100,
                              "reconstructed_percent": reconstructed_count/max(1, len(out))*100,
                              **(imu_diagnostics or {})})


def _array_hash(arr):
    a = np.ascontiguousarray(arr, dtype=np.float64)
    return hashlib.sha256(a.view(np.uint8)).hexdigest()


def _save_result(path, result):
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".npz", dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        # Uncompressed: deflate cost ~10x more time than it saved on a ~2 MB axis; np.load reads both.
        np.savez(temp_path, axis=result.axis, diagnostics=json.dumps(result.diagnostics))
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def _load_result(path):
    if path.exists():
        try:
            with np.load(path, allow_pickle=False) as data:
                return HybridResult(data["axis"], json.loads(str(data["diagnostics"])))
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            pass  # damaged file: prepare again and overwrite it
    return None


def compass_reference_inputs(manager, requested):
    """Resolve loaded position streams; never discover another video or alter sync."""
    def valid_track(name):
        rows = track_array(getattr(manager, name, []))
        if len(rows):
            rows = rows[np.isfinite(rows).all(axis=1) & (np.abs(rows[:, 1]) <= 90)
                        & (np.abs(rows[:, 2]) <= 180)
                        & ((rows[:, 1] != 0) | (rows[:, 2] != 0))]
        return rows

    fit = valid_track("fit_gps_track")
    gpx = valid_track("gpx_gps_track")
    # A selected activity is the preferred north reference for DJI. An
    # explicitly selected GPMF reference for GoPro retains its existing policy.
    dji = getattr(manager, "quaternion_frame", None) == DJI_AC20X_QUATERNION_FRAME
    if requested == "fit" or (dji and getattr(manager, "fit_path", None)):
        if len(fit) >= 4:
            speed = manager.fit_data.get("speed")
            if speed is None or not len(speed):
                speed = manager.fit_data.get("enhanced_speed", [])
            return "fit", fit, sample_array(speed)
    if requested in ("fit", "gpx") or (dji and getattr(manager, "gpx_path", None)):
        if len(gpx) >= 4:
            return "gpx", gpx, sample_array(getattr(manager, "gpx_speed_samples", []))
    if requested == "gpmf":
        return "gpmf", valid_track("gpmf_compass_track" if hasattr(manager, "gpmf_compass_track") else "gps_track"), sample_array(manager.speed_samples)
    return requested, np.empty((0, 3)), np.empty((0, 2))


def compass_reference_source(manager, cfg):
    """Use GoPro GPS for an implicit reference in a GoPro-only project."""
    requested = parameters(cfg)["compass_reference_source"]
    if (
        "compass_reference_source" not in cfg
        and cfg.get("source") == "gpmf"
        and not getattr(manager, "fit_path", None)
        and not getattr(manager, "gpx_path", None)
        and not len(getattr(manager, "fit_gps_track", ()))
        and not len(getattr(manager, "gpx_gps_track", ()))
        and len(getattr(manager, "gps_track", ())) >= 4
    ):
        return "gpmf"
    return requested


def prepare_manager_compass(manager, cfg, *, cache_dir=None):
    """Prepare once from original full source clips, not an export In/Out cut."""
    from src.telemetry_compass_orientation import read_orientation, source_fingerprint, READER_VERSION

    started = time.perf_counter()
    source = compass_reference_source(manager, cfg)
    cfg = dict(parameters(cfg), compass_reference_source=source)
    if source not in ("gpmf", "fit", "gpx"):
        return HybridResult(diagnostics={"status": "unavailable", "reason": "Invalid reference source; no fallback"})
    timeline = getattr(manager, "timeline", None)
    clips = getattr(timeline, "clips", [])
    if not clips:
        return HybridResult(diagnostics={"status": "unavailable", "reason": "No original source VideoTimeline"})
    source, track, speed = compass_reference_inputs(manager, source)
    if len(track) < 4:
        reason = (f"Brak GPS/FIT/GPX do kalibracji kierunku względem północy (źródło: {source.upper()}). Orientacja DJI i Lean nie wymagają GPS."
                  if getattr(manager, "quaternion_frame", None) == DJI_AC20X_QUATERNION_FRAME
                  else "Selected source has no position track; no fallback")
        return HybridResult(diagnostics={"status": "unavailable", "reference_source": source,
                                         "reason": reason})
    gyro = sample_array(manager.gyroscope_samples, vector=True)
    accel = sample_array(manager.accelerometer_samples, vector=True)
    quat_frame = getattr(manager, "quaternion_frame", None)
    quat = _quaternion_array(getattr(manager, "quaternion_samples", None))
    import os
    from src.telemetry_cache_manager import get_cache_root
    default_cache = get_cache_root()
    cache_dir = Path(cache_dir or default_cache / "compass_hybrid")
    axes = []
    details = []
    for clip in clips:
        if getattr(clip, "absolute_start_dt", None) is None:
            details.append({"status": "unavailable", "reason": "Unknown absolute clip time"})
            continue
        local_start = float(getattr(clip, "local_start_s", 0.) or 0.)
        base = timestamp(clip.absolute_start_dt)-local_start
        duration = float(getattr(clip, "source_duration_s", 0.) or (local_start+clip.duration_s))
        own_track = track[(track[:, 0] >= base) & (track[:, 0] <= base+duration)]
        own_speed = speed[(speed[:, 0] >= base) & (speed[:, 0] <= base+duration)]
        own_gyro = gyro[(gyro[:, 0] >= base-1e-6) & (gyro[:, 0] <= base+duration)]
        own_accel = accel[(accel[:, 0] >= base-1e-6) & (accel[:, 0] <= base+duration)]
        own_quat = quat[(quat[:, 0] >= base-1e-6) & (quat[:, 0] <= base+duration)]
        try:
            fingerprint = source_fingerprint(clip.path)
        except OSError as exc:
            details.append({"status": "unavailable", "reason": str(exc)})
            continue
        signature = {"algorithm": ALGORITHM_VERSION, "reader": READER_VERSION, "source": fingerprint,
                     "base_ts": base, "parameters": cfg,
                     "track": _array_hash(own_track), "speed": _array_hash(own_speed),
                     "gyro": _array_hash(own_gyro), "accel": _array_hash(own_accel),
                     "fit_path": str(getattr(manager, "fit_path", "")) if source == "fit" else "",
                     "sync": getattr(manager, "telemetry_sync_offset_s", 0.),
                     "clip_sync": getattr(manager, "telemetry_sync_clip_offsets_s", {})}
        # Only clips that carry a camera quaternion extend the key, so the
        # existing GPMF caches stay valid.
        if len(own_quat):
            signature["quat"] = _array_hash(own_quat)
            signature["quat_frame"] = quat_frame
        # Results calibrated from GPMF used to depend on whether the attitude was already cached (the
        # GPS fix/DOP filter was skipped then).  Only their key changes; FIT/GPX results stay valid.
        if source == "gpmf":
            signature["gps_quality_filter"] = 1
        key = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
        final_path = cache_dir / f"{key}.npz"
        from src import hud_profile
        _hp = hud_profile.start("compass.cache_read")
        result = _load_result(final_path)
        cache_hit = result is not None
        hud_profile.stop(_hp, hit=cache_hit)
        if result is None:
            try:
                imu_signature = {k: signature[k] for k in ("algorithm", "reader", "source", "base_ts", "gyro", "accel")
                                 + (("quat", "quat_frame") if "quat" in signature else ())}
                imu_signature["method"] = cfg["compass_imu_method"]
                imu_key = hashlib.sha256(json.dumps(imu_signature, sort_keys=True).encode()).hexdigest()
                attitude_path = cache_dir / "attitude" / f"{imu_key}.npz"
                _hp_att = hud_profile.start("compass.attitude")
                attitude = _load_result(attitude_path)
                _attitude_hit = attitude is not None
                orientation_reader_cache_hit = False
                orientation = {}
                if attitude is None:
                    axis, imu_diag = None, {"reason": "CORI disabled by selection"}
                    orientation_meta = {"cache_hit": False}
                    if cfg["compass_imu_method"] in ("auto", "cori"):
                        orientation, orientation_meta = read_orientation(clip.path, base)
                        orientation_reader_cache_hit = orientation_meta.get("cache_hit", False)
                        axis, imu_diag = cori_attitude(orientation.get("CORI", np.empty((0, 5))),
                                                      orientation.get("GRAV", np.empty((0, 4))))
                    if (axis is None and cfg["compass_imu_method"] == "auto" and len(own_quat)
                            and not len(own_gyro) and quat_frame == DJI_AC20X_QUATERNION_FRAME):
                        cori_reason = imu_diag
                        axis, imu_diag = dji_quaternion_attitude(own_quat, own_accel)
                        imu_diag["CORI_rejection"] = cori_reason
                    if axis is None and cfg["compass_imu_method"] in ("auto", "gyro"):
                        reason = imu_diag
                        gyro_meta = orientation_meta.get("streams", {}).get("GYRO", {})
                        accel_meta = orientation_meta.get("streams", {}).get("ACCL", {})
                        if not gyro_meta or (gyro_meta.get("ORIN") == "ZXY" and gyro_meta.get("SIUN") == "rad/s" and accel_meta.get("ORIN") == "ZXY"):
                            axis, imu_diag = gyro_attitude(own_gyro, own_accel)
                            imu_diag["CORI_rejection"] = reason
                        else:
                            axis = np.empty((0, 2))
                            imu_diag = {"reason": "Unsupported/unverified GPMF IMU axes or units", "CORI_rejection": reason}
                    if axis is None:
                        axis = np.empty((0, 2))
                    if not len(axis) and imu_diag.get("reason") == "GYRO+ACCL missing":
                        quat_reason = (imu_diag.get("CORI_rejection") or {}).get("reason")
                        imu_diag["reason"] = (
                            "GYRO+ACCL missing: " + _imu_inventory(own_gyro, own_accel, own_quat, quat_frame)
                            + "; wymagane GYRO+ACCL albo zweryfikowana orientacja kamery"
                            + " (CORI+GRAV lub kwaternion DJI ac20x+ACCL)"
                            + (f"; {quat_reason}" if quat_reason and len(own_quat) else ""))
                    attitude = HybridResult(axis, imu_diag)
                    _save_result(attitude_path, attitude)
                hud_profile.stop(_hp_att, hit=_attitude_hit, method=attitude.diagnostics.get("method"),
                                 samples=len(attitude.axis))
                if (source == "gpmf" and _attitude_hit
                        and cfg["compass_imu_method"] in ("auto", "cori")):
                    # A cached attitude carries no GPS quality; the reader has it cached as well.
                    orientation, orientation_meta = read_orientation(clip.path, base)
                    orientation_reader_cache_hit = orientation_meta.get("cache_hit", False)
                quality = orientation.get("GPS_QUALITY") if (source == "gpmf" and orientation) else None
                _hp = hud_profile.start("compass.observations", track=len(own_track))
                observations, gps_diag = reference_observations(own_track, own_speed, quality)
                hud_profile.stop(_hp, observations=len(observations))
                _hp = hud_profile.start("compass.calibrate_reconstruct")
                result = reconstruct(attitude.axis, observations, cfg, attitude.diagnostics)
                hud_profile.stop(_hp, status=result.diagnostics.get("status"))
                result.diagnostics.update(gps_diag, orientation_reader_cache_hit=orientation_reader_cache_hit,
                                          memory_bytes=int(attitude.axis.nbytes+result.axis.nbytes),
                                          rigid_mount_assumption=True)
                _hp = hud_profile.start("compass.cache_write")
                _save_result(final_path, result)
                hud_profile.stop(_hp)
            except (OSError, ValueError, RuntimeError) as exc:
                result = HybridResult(diagnostics={"status": "unavailable", "reason": str(exc)})
        diag = dict(result.diagnostics, file=str(clip.path), cache_key=key, cache_hit=cache_hit, reference_source=source)
        details.append(diag)
        if len(result.axis):
            axes.append(result.axis)
    # Each file was independently anchored; NaNs mark file boundaries even for
    # adjacent timestamps. No assumption that CORI origins match across files.
    if axes:
        combined = np.concatenate([np.vstack((a, [a[-1, 0]+1e-6, np.nan])) for a in axes])
        order = np.argsort(combined[:, 0], kind="stable")
        combined = combined[order]
        if np.any(np.diff(combined[:, 0]) <= 0):
            return HybridResult(diagnostics={"status": "unavailable", "reason": "Overlapping independent clip clocks"})
    else:
        combined = np.empty((0, 2))
    diag = {"status": "ok" if len(combined) and np.any(np.isfinite(combined[:, 1])) else "unavailable",
            "reference_source": source, "clips": details, "prepare_seconds": time.perf_counter()-started,
            "axis_memory_bytes": int(combined.nbytes), "algorithm_version": ALGORITHM_VERSION}
    print("[COMPASS HYBRID] "+json.dumps(diag, ensure_ascii=False), flush=True)
    return HybridResult(combined, diag)


def _quaternion_array(samples):
    """(t, w, x, y, z) rows from a manager quaternion series."""
    if samples is None or not len(samples):
        return np.empty((0, 5), dtype=np.float64)
    if isinstance(samples, np.ndarray):
        return np.asarray(samples, dtype=np.float64).reshape(-1, 5)
    return np.asarray([(timestamp(dt), *value) for dt, value in samples], dtype=np.float64).reshape(-1, 5)


def snapshot_manager(manager, defer_lists=False):
    """Detach worker inputs so a different project cannot mutate a running job.

    ``defer_lists``: plain lists of (immutable) IMU samples are detached by a shallow copy and
    converted by the calibration that reads them. For the 64 thousand DJI samples the conversion
    took about 200 ms on the GUI thread (P10.61F2).
    """
    def detached(samples, convert):
        return list(samples) if defer_lists and type(samples) is list else convert(samples).copy()
    from types import SimpleNamespace
    from copy import deepcopy
    fit_speed = manager.fit_data.get("speed")
    if fit_speed is None or not len(fit_speed):
        fit_speed = manager.fit_data.get("enhanced_speed", [])
    records = getattr(manager, "records", None)
    gpmf_compass_track = manager.gps_track
    if records:
        from src.telemetry_extract import extract_gps_track
        gpmf_compass_track = extract_gps_track(records, require_valid_fix=True)
    return SimpleNamespace(
        gpmf_compass_track=track_array(gpmf_compass_track).copy(),
        timeline=deepcopy(getattr(manager, "timeline", None)),
        gps_track=track_array(manager.gps_track).copy(),
        fit_gps_track=track_array(manager.fit_gps_track).copy(),
        gpx_gps_track=track_array(getattr(manager, "gpx_gps_track", [])).copy(),
        gpx_speed_samples=sample_array(getattr(manager, "gpx_speed_samples", [])).copy(),
        gpx_path=getattr(manager, "gpx_path", None),
        speed_samples=sample_array(manager.speed_samples).copy(),
        fit_data={"speed": sample_array(fit_speed).copy()},
        gyroscope_samples=detached(manager.gyroscope_samples, lambda s: sample_array(s, vector=True)),
        accelerometer_samples=detached(manager.accelerometer_samples, lambda s: sample_array(s, vector=True)),
        quaternion_samples=detached(getattr(manager, "quaternion_samples", None), _quaternion_array),
        quaternion_frame=getattr(manager, "quaternion_frame", None),
        fit_path=getattr(manager, "fit_path", None),
        telemetry_sync_offset_s=getattr(manager, "telemetry_sync_offset_s", 0.),
        telemetry_sync_clip_offsets_s=dict(getattr(manager, "telemetry_sync_clip_offsets_s", {})),
    )
