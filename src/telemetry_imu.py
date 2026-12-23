"""GoPro IMU -> roll/lean angle (ETAP 13).

Audit facts (measured from real ``Video/GX010115.json``):
- ACCL stream: **m/s^2** (gravity ~9.8, dominant on X for the test mount).
- GYRO stream: **rad/s** (angular VELOCITY — *not* an angle).
- Timestamps: real STMP/TSMP grid (irregularities preserved; no fixed-FPS guess).
- No GRAV / CORI / IORI / quaternion / ready orientation stream in this data,
  so there is no ready-made GoPro roll angle -> roll is DERIVED here.

The derived roll timeline is PRECOMPUTED once per material
(``timestamp -> roll_deg``) with a complementary filter (gyro integration
+ accelerometer gravity vector).  Because the whole timeline is computed from
the sample arrays (not from a per-frame rolling state), seek, preview and
final render all interpolate the SAME deterministic roll for a given
timestamp.

Naming contract:
- ``gyro_rate_rad_s`` / ``gyro_rate_deg_s`` — angular VELOCITY (never angle).
- ``accel_roll_deg`` — instantaneous roll from the gravity vector.
- ``fused_roll_deg`` — complementary-filter output (the physical roll).
- ``lean_visual_deg`` — after offset / invert / sensitivity / clamp.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import os
import time as _time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

# default complementary-filter weight: gyro dominates dynamics, accel corrects drift
DEFAULT_ALPHA = 0.98
# do not integrate across gaps longer than this (new clip / telemetry hole)
DEFAULT_MAX_GAP_S = 0.5
# Versioned disk cache schema for derived Lean roll timelines (P10.61E1).
LEAN_CACHE_VERSION = 1
# Quaternion frames whose attitude is preferred over the raw-gyro complementary
# filter for Lean: DJI Osmo Action 4/5/6 camera attitude (no gyro recorded) and
# the Insta360 attitude fused from 1000 Hz gyro + accelerometer
# (src.telemetry_insta360, world +Z up).
INSTA360_QUATERNION_FRAME = "insta360_display_body_to_world_z_up"
PREFERRED_ATTITUDE_FRAMES = frozenset({"dji_ac20x_body_to_world_z_down", INSTA360_QUATERNION_FRAME})


def gyro_rate_deg_s(gyro_xyz, roll_axis: str) -> float:
    """Angular VELOCITY on the roll axis, rad/s -> deg/s (NOT an angle)."""
    idx = {"x": 0, "y": 1, "z": 2}.get(str(roll_axis).strip().lower(), 2)
    return float(gyro_xyz[idx]) * 180.0 / math.pi


_AXIS_INDEX = {"x": 0, "y": 1, "z": 2}


def _wrap180(angle_deg: float) -> float:
    """Wrap an angle difference in degrees into (-180, +180]."""
    return ((float(angle_deg) + 180.0) % 360.0) - 180.0


def _detect_up_axis_and_sign(accel) -> tuple[str, float]:
    """Empirical 'up' reference and gravity sign from accelerometer samples.

    Returns ``(axis, sign)`` where ``sign`` is ``+1.0`` when gravity on that
    axis is positive (e.g. DJI Osmo Action 4/5/6 ``+9.8 m/s^2`` on ``+Z``) and
    ``-1.0`` when gravity on that axis is negative (e.g. GoPro GPMF ``-8.9 m/s^2``
    on ``Z``).  Passing ``up_sign`` into :func:`accel_roll_deg` keeps the
    denominator ``up_sign * comp[up_idx] > 0`` at level attitude so ``atan2``
    never sits on the ``±180°`` branch cut.
    """
    abs_sums = [0.0, 0.0, 0.0]
    signed_sums = [0.0, 0.0, 0.0]
    count = 0
    for _dt, vec in accel:
        try:
            vals = (float(vec[0]), float(vec[1]), float(vec[2]))
        except (TypeError, ValueError, IndexError):
            continue
        if not (math.isfinite(vals[0]) and math.isfinite(vals[1]) and math.isfinite(vals[2])):
            continue
        for i in range(3):
            abs_sums[i] += abs(vals[i])
            signed_sums[i] += vals[i]
        count += 1
    if count <= 0:
        return "z", -1.0
    up = max(range(3), key=lambda i: abs_sums[i])
    sign = 1.0 if signed_sums[up] > 0.0 else -1.0
    return "xyz"[up], sign


def _detect_up_axis(accel) -> str:
    """Empirical 'up' reference: the axis carrying the largest mean |gravity|.

    For the test material the parser reorders GPMF ZXY -> canonical XYZ and the
    gravity lands on canonical Z (~-8.9 m/s^2), so ``up_axis == "z"`` here.
    """
    axis, _sign = _detect_up_axis_and_sign(accel)
    return axis


def accel_roll_deg(
    accel_xyz,
    roll_axis: str,
    up_axis: Optional[str] = None,
    up_sign: float = -1.0,
) -> float:
    """Instantaneous roll [deg] from the accelerometer gravity vector.

    For each roll axis the two perpendicular axes are used with the convention
    ``atan2(lateral, up_sign * up)``, where ``up`` is the axis carrying gravity
    when level and ``up_sign`` (``-1.0`` for GoPro negative-Z, ``+1.0`` for DJI
    positive-Z) makes the denominator positive at level so ``atan2`` returns
    ``~0°`` instead of jumping across ``±180°``.

    When the roll axis equals the up axis (rotation around the gravity axis),
    the accelerometer cannot measure roll — a documented convention
    ``atan2(perp_b, -perp_a)`` is used (weak reference, gyro dominates).
    """
    comp = [float(v) for v in accel_xyz]
    roll_idx = _AXIS_INDEX.get(str(roll_axis).strip().lower(), 2)
    up_idx = _AXIS_INDEX.get(str(up_axis).strip().lower() if up_axis else "z", 2)
    sign = 1.0 if float(up_sign) >= 0.0 else -1.0
    perps = [i for i in range(3) if i != roll_idx]
    if up_idx in perps:
        lateral = [i for i in perps if i != up_idx][0]
        return math.degrees(math.atan2(comp[lateral], sign * comp[up_idx]))
    # degenerate (roll == up axis): use perps[0] as the up reference
    return math.degrees(math.atan2(comp[perps[1]], -comp[perps[0]]))


def grade_to_angle_deg(grade_percent: Optional[float]) -> float:
    """FIT grade % -> physical angle [deg]: ``degrees(atan(grade/100))``.

    5% -> ~2.86°, 10% -> ~5.71°, 20% -> ~11.31°.  This is the terrain incline
    ANGLE, not the raw percent, and not bike lean.
    """
    if grade_percent is None:
        return 0.0
    return math.degrees(math.atan(float(grade_percent) / 100.0))


def _nearest_accel(accel_sorted, accel_times, dt):
    """Nearest-in-time accelerometer VECTOR to ``dt`` (returns the vector only)."""
    i = bisect.bisect_left(accel_times, dt)
    if i >= len(accel_sorted):
        return accel_sorted[-1][1]
    best_dt, best_vec = accel_sorted[i]
    if i > 0:
        prev_dt, prev_vec = accel_sorted[i - 1]
        if abs((prev_dt - dt).total_seconds()) < abs((best_dt - dt).total_seconds()):
            best_dt, best_vec = prev_dt, prev_vec
    return best_vec


def compute_roll_timeline(
    accel: list[tuple[datetime, tuple[float, float, float]]],
    gyro: list[tuple[datetime, tuple[float, float, float]]],
    roll_axis: str = "z",
    alpha: float = DEFAULT_ALPHA,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
) -> list[tuple[datetime, float]]:
    """Deterministic precompute: IMU samples -> (timestamp, roll_deg).

    Complementary filter:
        roll += gyro_rate_deg_s * dt                  (gyro dynamics)
        roll = alpha*roll + (1-alpha)*accel_roll      (accel drift correction)

    Falls back honestly when one stream is missing:
    - gyro only  -> integration from the first accel/0 (drifts; documented),
    - accel only -> accel roll (absolute but noisy).
    """
    roll_axis = str(roll_axis).strip().lower()
    if roll_axis not in ("x", "y", "z"):
        roll_axis = "z"
    # Filter non-finite samples so NaN/Inf never poison the timeline.
    clean_accel = []
    for dt, vec in (accel or []):
        if dt is None or vec is None:
            continue
        try:
            v = (float(vec[0]), float(vec[1]), float(vec[2]))
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(v[0]) and math.isfinite(v[1]) and math.isfinite(v[2]):
            clean_accel.append((dt, v))
    clean_gyro = []
    for dt, vec in (gyro or []):
        if dt is None or vec is None:
            continue
        try:
            v = (float(vec[0]), float(vec[1]), float(vec[2]))
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(v[0]) and math.isfinite(v[1]) and math.isfinite(v[2]):
            clean_gyro.append((dt, v))

    # empirical "up" reference (the axis carrying gravity when level) and its sign
    up_axis, up_sign = _detect_up_axis_and_sign(clean_accel)

    if not clean_gyro:
        # accel-only absolute roll
        return [(dt, accel_roll_deg(vec, roll_axis, up_axis, up_sign=up_sign)) for dt, vec in clean_accel]

    gyro_sorted = sorted(clean_gyro, key=lambda s: s[0])
    if not clean_accel:
        # gyro-only integration (drift possible) — start at 0
        out: list[tuple[datetime, float]] = []
        roll = 0.0
        prev_dt: Optional[datetime] = None
        for dt, g in gyro_sorted:
            rate = gyro_rate_deg_s(g, roll_axis)
            if prev_dt is not None:
                dts = (dt - prev_dt).total_seconds()
                if 0 < dts <= max_gap_s:
                    roll += rate * dts
            out.append((dt, roll))
            prev_dt = dt
        return out

    accel_sorted = sorted(clean_accel, key=lambda s: s[0])
    accel_times = [s[0] for s in accel_sorted]
    # initial condition from the first accel roll (no assumption about mount)
    roll = accel_roll_deg(accel_sorted[0][1], roll_axis, up_axis, up_sign=up_sign)
    out = []
    prev_dt = None
    for dt, g in gyro_sorted:
        rate = gyro_rate_deg_s(g, roll_axis)
        if prev_dt is not None:
            dts = (dt - prev_dt).total_seconds()
            if 0 < dts <= max_gap_s:
                roll += rate * dts
                a_vec = _nearest_accel(accel_sorted, accel_times, dt)
                a_roll = accel_roll_deg(a_vec, roll_axis, up_axis, up_sign=up_sign)
                # Shortest angular delta avoids +/-180 deg wrap discontinuities.
                roll = roll + (1.0 - alpha) * _wrap180(a_roll - roll)
        out.append((dt, roll))
        prev_dt = dt
    try:
        out._naive_times = [s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0] for s in out]
    except Exception:
        pass
    return out


def compute_roll_timeline_from_arrays(
    accel_array: Any,
    gyro_array: Any,
    roll_axis: str = "z",
    alpha: float = DEFAULT_ALPHA,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
    tz_aware: bool = True,
) -> list[tuple[datetime, float]]:
    """Array-backed equivalent of :func:`compute_roll_timeline`.

    Vectorised in NumPy (releases the GIL during array operations) and returns
    an array-backed ``LazySampleList`` so neither computation nor IPC snapshot
    needs to allocate hundreds of thousands of Python ``datetime`` tuples.
    Preserves exact ``_wrap180``, ``up_sign``, degenerate roll==up convention,
    and ``0 < dt <= max_gap_s`` gap handling.
    """
    try:
        import numpy as np
        from src.telemetry_processed_cache import LazySampleList
        accel = np.asarray(accel_array, dtype=np.float64) if accel_array is not None else np.empty((0, 4), dtype=np.float64)
        gyro = np.asarray(gyro_array, dtype=np.float64) if gyro_array is not None else np.empty((0, 4), dtype=np.float64)
    except Exception:
        return []
    if accel.ndim != 2 or accel.shape[1] < 4:
        accel = np.empty((0, 4), dtype=np.float64)
    else:
        a_finite = np.all(np.isfinite(accel[:, :4]), axis=1)
        if not np.all(a_finite):
            accel = accel[a_finite]
    if gyro.ndim != 2 or gyro.shape[1] < 4:
        gyro = np.empty((0, 4), dtype=np.float64)
    else:
        g_finite = np.all(np.isfinite(gyro[:, :4]), axis=1)
        if not np.all(g_finite):
            gyro = gyro[g_finite]
    if not len(accel) and not len(gyro):
        return []

    roll_axis = str(roll_axis).strip().lower()
    if roll_axis not in ("x", "y", "z"):
        roll_axis = "z"
    roll_idx = _AXIS_INDEX[roll_axis]

    if len(accel):
        if len(accel) > 1 and np.any(accel[1:, 0] < accel[:-1, 0]):
            accel = accel[np.argsort(accel[:, 0], kind="stable")]
        up_idx = int(np.argmax(np.sum(np.abs(accel[:, 1:4]), axis=0)))
        up_sign = 1.0 if float(np.sum(accel[:, up_idx + 1])) > 0.0 else -1.0
        perps = [i for i in range(3) if i != roll_idx]
        if up_idx in perps:
            lat_idx = [i for i in perps if i != up_idx][0]
            a_roll_all = np.degrees(np.arctan2(accel[:, lat_idx + 1], up_sign * accel[:, up_idx + 1]))
        else:
            a_roll_all = np.degrees(np.arctan2(accel[:, perps[1] + 1], -accel[:, perps[0] + 1]))
    else:
        a_roll_all = np.empty(0, dtype=np.float64)

    if len(gyro) > 1 and np.any(gyro[1:, 0] < gyro[:-1, 0]):
        gyro = gyro[np.argsort(gyro[:, 0], kind="stable")]

    # Accel-only fallback
    if not len(gyro):
        out_arr = np.column_stack((accel[:, 0], a_roll_all))
        return LazySampleList(out_arr, is_vector=False, tz_aware=tz_aware, audit_label="lean_roll")

    g_ts = gyro[:, 0]
    n = len(g_ts)
    gyro_col = roll_idx + 1
    dt = np.diff(g_ts) if n > 1 else np.empty(0, dtype=np.float64)
    valid = (dt > 0.0) & (dt <= float(max_gap_s))
    g_step = np.where(valid, gyro[1:, gyro_col] * (180.0 / math.pi) * dt, 0.0) if n > 1 else np.empty(0, dtype=np.float64)

    # Gyro-only fallback
    if not len(accel):
        rolls = np.empty(n, dtype=np.float64)
        rolls[0] = 0.0
        if n > 1:
            np.cumsum(g_step, out=rolls[1:])
        out_arr = np.column_stack((g_ts, rolls))
        return LazySampleList(out_arr, is_vector=False, tz_aware=tz_aware, audit_label="lean_roll")

    # Complementary filter: exact block-vectorised linear IIR with exact
    # per-block scalar fallback whenever a block contains a time gap or a
    # +/-180 deg branch-cut wrap.
    alpha_f = float(alpha)
    one_m_a = 1.0 - alpha_f
    rolls = np.empty(n, dtype=np.float64)
    r0 = float(a_roll_all[0])
    rolls[0] = r0

    if n > 1:
        a_ts = accel[:, 0]
        idx = np.searchsorted(a_ts, g_ts[1:], side="left")
        idx_r = np.minimum(idx, len(a_ts) - 1)
        idx_l = np.maximum(idx - 1, 0)
        use_l = (
            (idx > 0)
            & (idx < len(a_ts))
            & (np.abs(a_ts[idx_l] - g_ts[1:]) < np.abs(a_ts[idx_r] - g_ts[1:]))
        )
        nearest = np.where(use_l, idx_l, idx_r)
        a_roll = a_roll_all[nearest]

        cur = r0
        if 0.0 < alpha_f < 1.0:
            block_size = 256
            m_full = (n - 1) // block_size
            if m_full > 0:
                p = alpha_f ** np.arange(1, block_size + 1, dtype=np.float64)
                inv_p = 1.0 / p
                u = alpha_f * g_step[:m_full * block_size] + one_m_a * a_roll[:m_full * block_size]
                u_blk = u.reshape(m_full, block_size)
                v_blk = valid[:m_full * block_size].reshape(m_full, block_size)
                local = np.cumsum(u_blk * inv_p[None, :], axis=1) * p[None, :]
                all_v = np.all(v_blk, axis=1)
                out_blk = rolls[1:1 + m_full * block_size].reshape(m_full, block_size)
                g_blk = g_step[:m_full * block_size].reshape(m_full, block_size)
                a_blk = a_roll[:m_full * block_size].reshape(m_full, block_size)
                for bi in range(m_full):
                    if all_v[bi]:
                        cand = cur * p + local[bi]
                        pred0 = cur + float(g_blk[bi, 0])
                        if abs(float(a_blk[bi, 0]) - pred0) < 180.0 and not np.any(
                            np.abs(a_blk[bi, 1:] - (cand[:-1] + g_blk[bi, 1:])) >= 180.0
                        ):
                            out_blk[bi] = cand
                            cur = float(cand[-1])
                            continue
                    # Exact scalar fallback for gap- or wrap-bearing block
                    vb = v_blk[bi].tolist()
                    gb = g_blk[bi].tolist()
                    ab = a_blk[bi].tolist()
                    row_out = [0.0] * block_size
                    for j in range(block_size):
                        if vb[j]:
                            cur += gb[j]
                            cur += one_m_a * (((ab[j] - cur + 180.0) % 360.0) - 180.0)
                        row_out[j] = cur
                    out_blk[bi] = row_out
                tail_start = m_full * block_size
            else:
                tail_start = 0
        else:
            tail_start = 0

        for k in range(tail_start, n - 1):
            if valid[k]:
                cur += float(g_step[k])
                cur += one_m_a * (((float(a_roll[k]) - cur + 180.0) % 360.0) - 180.0)
            rolls[k + 1] = cur

    out_arr = np.column_stack((g_ts, rolls))
    return LazySampleList(out_arr, is_vector=False, tz_aware=tz_aware, audit_label="lean_roll")


def _quat_rotate(q: Any, v: Any) -> Any:
    """Rotate 3-vectors ``v`` by unit quaternions ``q`` = (w, x, y, z)."""
    import numpy as np
    q = np.asarray(q, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    u = q[..., 1:4]
    w = q[..., :1]
    return v + 2.0 * (w * np.cross(u, v) + np.cross(u, np.cross(u, v)))


def _coerce_quaternion_array(quaternions: Any) -> Any:
    """Return finite (N, 5) float64 array ``[epoch_s, w, x, y, z]`` or empty."""
    import numpy as np
    if quaternions is None:
        return np.empty((0, 5), dtype=np.float64)
    if isinstance(quaternions, np.ndarray):
        arr = np.asarray(quaternions, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] < 5:
            return np.empty((0, 5), dtype=np.float64)
        arr = arr[:, :5]
    else:
        rows = []
        for item in quaternions:
            try:
                dt, qv = item[0], item[1]
                if dt is None or qv is None or len(qv) < 4:
                    continue
                if isinstance(dt, datetime):
                    ts = (dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)).timestamp()
                else:
                    ts = float(dt)
                rows.append((ts, float(qv[0]), float(qv[1]), float(qv[2]), float(qv[3])))
            except (TypeError, ValueError, IndexError):
                continue
        arr = np.asarray(rows, dtype=np.float64).reshape(-1, 5) if rows else np.empty((0, 5), dtype=np.float64)
    if not len(arr):
        return arr
    finite = np.all(np.isfinite(arr), axis=1)
    arr = arr[finite]
    if not len(arr):
        return arr
    norms = np.linalg.norm(arr[:, 1:5], axis=1)
    valid_norm = (norms >= 0.5) & (norms <= 1.5)
    arr = arr[valid_norm]
    if not len(arr):
        return arr
    arr = arr[np.argsort(arr[:, 0], kind="stable")]
    # Drop duplicate timestamps keeping the latest finite sample.
    if len(arr) > 1:
        keep = np.r_[np.diff(arr[:, 0]) > 0.0, True]
        arr = arr[keep]
    return arr


def _coerce_accel_array(accel: Any) -> Any:
    """Return finite (N, 4) float64 array ``[epoch_s, ax, ay, az]`` or empty."""
    import numpy as np
    if accel is None:
        return np.empty((0, 4), dtype=np.float64)
    if isinstance(accel, np.ndarray):
        arr = np.asarray(accel, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] < 4:
            return np.empty((0, 4), dtype=np.float64)
        arr = arr[:, :4]
    else:
        backing = getattr(accel, "_arr", None)
        if backing is not None:
            arr = np.asarray(backing, dtype=np.float64)
            if arr.ndim != 2 or arr.shape[1] < 4:
                return np.empty((0, 4), dtype=np.float64)
            arr = arr[:, :4]
        else:
            rows = []
            for item in accel:
                try:
                    dt, av = item[0], item[1]
                    if dt is None or av is None or len(av) < 3:
                        continue
                    if isinstance(dt, datetime):
                        ts = (dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)).timestamp()
                    else:
                        ts = float(dt)
                    rows.append((ts, float(av[0]), float(av[1]), float(av[2])))
                except (TypeError, ValueError, IndexError):
                    continue
            arr = np.asarray(rows, dtype=np.float64).reshape(-1, 4) if rows else np.empty((0, 4), dtype=np.float64)
    if not len(arr):
        return arr
    arr = arr[np.all(np.isfinite(arr), axis=1)]
    if len(arr) > 1:
        arr = arr[np.argsort(arr[:, 0], kind="stable")]
    return arr


def compute_roll_timeline_from_quaternions(
    quaternions: Any,
    accel: Any = None,
    roll_axis: str = "y",
    quaternion_frame: Optional[str] = None,
    tz_aware: bool = True,
) -> list[tuple[datetime, float]]:
    """Derive physical tilt/orientation angle [deg] from body->world attitude quaternions.

    Designed primarily for DJI Osmo Action 4/5/6 (``dvtm_ac203/204/206``), which
    records camera-fused body->world quaternions (w, x, y, z; world Z down, body
    +X right, +Y lens/forward, +Z up) and an accelerometer, with no gyroscope.

    - ``roll_axis == "y"`` (Roll around lens axis): physical bank/lean angle in
      degrees computed from the gravity vector projected into camera body frame
      (``g_body = R(q^-1) * world_up``), positive when leaning right.
    - ``roll_axis == "x"`` (Pitch around lateral axis): physical pitch angle in
      degrees from ``g_body``, positive when nose tilts up.
    - ``roll_axis == "z"`` (Yaw around vertical axis): continuous unwrapped
      relative yaw change in degrees around ``world_up`` (zeroed at clip start),
      with no ``±180°`` wrap discontinuities.

    For non-upright mounts (where gravity does not lie on body Z), the dominant
    body up-axis and its sign are detected automatically from ``g_body``.
    """
    import numpy as np

    q_arr = _coerce_quaternion_array(quaternions)
    if not len(q_arr):
        return []

    roll_axis = str(roll_axis).strip().lower()
    if roll_axis not in ("x", "y", "z"):
        roll_axis = "y"

    ts = q_arr[:, 0]
    q = q_arr[:, 1:5]
    q = q / np.linalg.norm(q, axis=1, keepdims=True)
    # Enforce hemisphere continuity (q and -q represent the same rotation).
    if len(q) > 1:
        dots = np.sum(q[1:] * q[:-1], axis=1)
        flips = np.cumsum(dots < 0.0) % 2
        q[1:][flips == 1] *= -1.0

    # Determine world-up (direction of specific force at rest in world frame).
    world_up: Optional[np.ndarray] = None
    if quaternion_frame == "dji_ac20x_body_to_world_z_down":
        # DJI Osmo Action 4/5/6 (dvtm_ac203/204/206) defines world Z down
        # canonically; using exact [0, 0, -1] avoids handlebar vibration bias
        # from raw accelerometer medians.
        world_up = np.array([0.0, 0.0, -1.0], dtype=np.float64)
    elif quaternion_frame == INSTA360_QUATERNION_FRAME:
        # Fused with world +Z along the measured specific force at rest.
        world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    else:
        a_arr = _coerce_accel_array(accel)
        if len(a_arr) >= 3:
            a_interp = np.column_stack([
                np.interp(ts, a_arr[:, 0], a_arr[:, i]) for i in (1, 2, 3)
            ])
            world_a = _quat_rotate(q, a_interp)
            med = np.median(world_a, axis=0)
            med_norm = float(np.linalg.norm(med))
            if math.isfinite(med_norm) and med_norm > 1.0:
                candidate_up = med / med_norm
                # Gravity-frame consistency check for unknown/non-ac20x frames.
                wa_norms = np.linalg.norm(world_a, axis=1)
                usable = wa_norms > 1.0
                if np.count_nonzero(usable) >= 3:
                    dirs = world_a[usable] / wa_norms[usable, None]
                    errs = np.rad2deg(np.arccos(np.clip(dirs @ candidate_up, -1.0, 1.0)))
                    if float(np.percentile(errs, 50)) > 25.0:
                        return []
                world_up = candidate_up

    if world_up is None:
        world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)

    # Rotate world_up into body frame via q_conj = (w, -x, -y, -z).
    q_conj = q * np.array([1.0, -1.0, -1.0, -1.0], dtype=np.float64)
    g_body = _quat_rotate(q_conj, np.broadcast_to(world_up, (len(q), 3)))

    med_g = np.median(g_body, axis=0)
    up_idx = int(np.argmax(np.abs(med_g)))
    up_sign = 1.0 if float(med_g[up_idx]) >= 0.0 else -1.0
    roll_idx = _AXIS_INDEX[roll_axis]

    if roll_idx == up_idx:
        # Yaw / rotation around the vertical (gravity) axis: project a horizontal
        # body reference axis (prefer body +Y lens) onto the horizontal plane.
        fwd_idx = 1 if up_idx != 1 else 0
        fwd_vec = np.zeros(3, dtype=np.float64)
        fwd_vec[fwd_idx] = 1.0
        f_world = _quat_rotate(q, np.broadcast_to(fwd_vec, (len(q), 3)))
        projected = f_world - (f_world @ world_up)[:, None] * world_up
        horiz_norm = np.linalg.norm(projected, axis=1)
        valid = np.flatnonzero(horiz_norm >= 0.15)
        if not len(valid):
            return []
        ref_dir = projected[valid[0]] / horiz_norm[valid[0]]
        # Clockwise azimuth when viewed from above (opposite world_up if world_up is -Z).
        east_dir = np.cross(ref_dir, world_up)
        raw_rad = np.arctan2(f_world @ east_dir, f_world @ ref_dir)
        # Hold previous valid value if lens temporarily points straight up/down.
        if np.any(horiz_norm < 0.15):
            raw_rad = np.interp(
                np.arange(len(raw_rad)),
                valid,
                raw_rad[valid],
            )
        angles_deg = np.rad2deg(np.unwrap(raw_rad))
        angles_deg = angles_deg - float(angles_deg[0])
    else:
        # Tilt around a horizontal body axis (Roll Y or Pitch X).
        # Right-handed rotation around roll_idx:
        #   roll_idx=1 (Y, lens) & up_idx=2 (Z): leaning right tilts g_body toward -X -> atan2(-gx, up_sign * gz)
        #   roll_idx=0 (X, right) & up_idx=2 (Z): nose up tilts g_body toward +Y -> atan2(+gy, up_sign * gz)
        perps = [i for i in range(3) if i != roll_idx]
        lat_idx = [i for i in perps if i != up_idx][0]
        # Determine right-handed sign via Levi-Civita parity of (roll_idx, lat_idx, up_idx).
        # For (Y=1, X=0, Z=2): cyclic? (1,0,2) is odd -> -1, so -g_body[0] -> +angle for right lean.
        # For (X=0, Y=1, Z=2): (0,1,2) is even -> +1, so +g_body[1] -> +angle for nose up.
        cyc = ((roll_idx, lat_idx, up_idx) in ((0, 1, 2), (1, 2, 0), (2, 0, 1)))
        lat_sign = 1.0 if cyc else -1.0
        raw_rad = np.arctan2(lat_sign * g_body[:, lat_idx], up_sign * g_body[:, up_idx])
        angles_deg = np.rad2deg(np.unwrap(raw_rad))
        # Keep initial angle within (-180, 180].
        shift = round(float(angles_deg[0]) / 360.0) * 360.0
        if shift:
            angles_deg = angles_deg - shift

    finite_mask = np.isfinite(angles_deg)
    if not np.any(finite_mask):
        return []
    from src.telemetry_processed_cache import LazySampleList
    out_arr = np.column_stack((ts[finite_mask], angles_deg[finite_mask]))
    return LazySampleList(out_arr, is_vector=False, tz_aware=tz_aware, audit_label="lean_quat_roll")


_ROLL_TIMES_CACHE: dict[int, tuple[int, Any, Any, list]] = {}


def _get_naive_roll_times(roll_samples: list[tuple[datetime, float]]) -> list[datetime]:
    k = id(roll_samples)
    entry = _ROLL_TIMES_CACHE.get(k)
    if (
        entry is not None
        and entry[0] == len(roll_samples)
        and entry[1] == roll_samples[0][0]
        and entry[2] == roll_samples[-1][0]
    ):
        return entry[3]
    def _naive(dt):
        return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
    times = [_naive(s[0]) for s in roll_samples]
    if len(_ROLL_TIMES_CACHE) > 16:
        _ROLL_TIMES_CACHE.clear()
    _ROLL_TIMES_CACHE[k] = (len(roll_samples), roll_samples[0][0], roll_samples[-1][0], times)
    return times


def interpolate_roll(
    roll_samples: list[tuple[datetime, float]], target_dt: Optional[datetime]
) -> Optional[float]:
    """Linear interpolation of a precomputed roll timeline (smooth + deterministic).

    Normalises tz-awareness: GPMF-derived roll samples carry ``tzinfo=utc``
    while the GUI timeline yields naive-UTC ``target_dt`` (multifile
    convention).  Stripping the marker (both are the same UTC instant) keeps
    the comparison robust, consistent with ``telemetry_extract`` helpers.
    """
    if not roll_samples or target_dt is None:
        return None
    backing = getattr(roll_samples, "_arr", None)
    if (
        backing is not None
        and not getattr(roll_samples, "_materialized", True)
        and getattr(backing, "ndim", 0) == 2
        and backing.shape[1] >= 2
        and len(backing) > 0
    ):
        import numpy as np
        ts_arr = backing[:, 0]
        val_arr = backing[:, 1]
        t_utc = target_dt.replace(tzinfo=timezone.utc) if target_dt.tzinfo is None else target_dt.astimezone(timezone.utc)
        target_ts = t_utc.timestamp()
        t_first = float(ts_arr[0])
        if target_ts <= t_first:
            if target_ts < t_first:
                return None
            v = float(val_arr[0])
            return v if math.isfinite(v) else None
        if target_ts >= float(ts_arr[-1]):
            v = float(val_arr[-1])
            return v if math.isfinite(v) else None
        i = int(np.searchsorted(ts_arr, target_ts, side="left"))
        if i <= 0:
            v = float(val_arr[0])
            return v if math.isfinite(v) else None
        f0 = float(val_arr[i - 1])
        f1 = float(val_arr[i])
        if not (math.isfinite(f0) and math.isfinite(f1)):
            return None
        t0 = float(ts_arr[i - 1])
        t1 = float(ts_arr[i])
        span = t1 - t0
        if span <= 0.0:
            return f0
        frac = (target_ts - t0) / span
        return float(f0 + (f1 - f0) * frac)
    if target_dt.tzinfo is not None:
        target_dt = target_dt.replace(tzinfo=None)
    times = _get_naive_roll_times(roll_samples)
    if target_dt <= times[0]:
        if target_dt < times[0]:
            return None
        v = float(roll_samples[0][1])
        return v if math.isfinite(v) else None
    if target_dt >= times[-1]:
        v = float(roll_samples[-1][1])
        return v if math.isfinite(v) else None
    i = bisect.bisect_left(times, target_dt)
    t0, v0 = times[i - 1], roll_samples[i - 1][1]
    t1, v1 = times[i], roll_samples[i][1]
    if v0 is None or v1 is None:
        return None
    f0, f1 = float(v0), float(v1)
    if not (math.isfinite(f0) and math.isfinite(f1)):
        return None
    span = (t1 - t0).total_seconds()
    if span <= 0:
        return f0
    frac = (target_dt - t0).total_seconds() / span
    return float(f0 + (f1 - f0) * frac)


def smooth_roll_samples(
    roll_samples: list[tuple[datetime, float]],
    window_s: float = 0.0,
) -> list[tuple[datetime, float]]:
    """Smooth roll samples over a symmetric time window [-window_s/2, +window_s/2].

    Uses time-based precomputation so live preview seek and final render give identical results.
    When window_s <= 0.0, returns the original samples unmodified.
    """
    if not roll_samples or window_s <= 0.0:
        return roll_samples

    backing = getattr(roll_samples, "_arr", None)
    if (
        backing is not None
        and not getattr(roll_samples, "_materialized", True)
        and getattr(backing, "ndim", 0) == 2
        and backing.shape[1] >= 2
        and len(backing) > 0
    ):
        import numpy as np
        from src.telemetry_processed_cache import LazySampleList
        ts_all = np.asarray(backing[:, 0], dtype=np.float64)
        vals_all = np.asarray(backing[:, 1], dtype=np.float64)
        valid_mask = np.isfinite(vals_all)
        if not np.any(valid_mask):
            return roll_samples
        half = float(window_s) / 2.0
        if np.all(valid_mask):
            ts = ts_all
            vals = vals_all
            cum_vals = np.empty(len(vals) + 1, dtype=np.float64)
            cum_vals[0] = 0.0
            np.cumsum(vals, out=cum_vals[1:])
            left_idx = np.searchsorted(ts, ts - half, side="left")
            right_idx = np.searchsorted(ts, ts + half, side="right")
            counts = np.maximum(1, right_idx - left_idx)
            smoothed = (cum_vals[right_idx] - cum_vals[left_idx]) / counts
            out_arr = np.column_stack((ts_all, smoothed))
        else:
            ts = ts_all[valid_mask]
            vals = vals_all[valid_mask]
            cum_vals = np.empty(len(vals) + 1, dtype=np.float64)
            cum_vals[0] = 0.0
            np.cumsum(vals, out=cum_vals[1:])
            left_idx = np.searchsorted(ts, ts - half, side="left")
            right_idx = np.searchsorted(ts, ts + half, side="right")
            counts = np.maximum(1, right_idx - left_idx)
            smoothed_valid = (cum_vals[right_idx] - cum_vals[left_idx]) / counts
            out_vals = vals_all.copy()
            out_vals[valid_mask] = smoothed_valid
            out_arr = np.column_stack((ts_all, out_vals))
        return LazySampleList(
            out_arr,
            is_vector=False,
            tz_aware=bool(getattr(roll_samples, "_tz_aware", True)),
            audit_label="lean_roll_smooth",
        )

    valid = [
        (s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0], float(s[1]))
        for s in roll_samples
        if s[1] is not None and math.isfinite(float(s[1]))
    ]
    if not valid:
        return roll_samples

    try:
        import numpy as np
        half = float(window_s) / 2.0
        ts = np.array([s[0].timestamp() for s in valid], dtype=np.float64)
        vals = np.array([s[1] for s in valid], dtype=np.float64)

        cum_vals = np.concatenate(([0.0], np.cumsum(vals)))
        left_idx = np.searchsorted(ts, ts - half, side="left")
        right_idx = np.searchsorted(ts, ts + half, side="right")

        counts = right_idx - left_idx
        sums = cum_vals[right_idx] - cum_vals[left_idx]
        smoothed_vals = (sums / np.maximum(1, counts)).tolist()
        val_map = {valid[i][0]: float(smoothed_vals[i]) for i in range(len(valid))}
    except Exception:
        half = float(window_s) / 2.0
        val_map = {}
        for i, (dt, _) in enumerate(valid):
            t_curr = dt.timestamp()
            t_min = t_curr - half
            t_max = t_curr + half
            window_vals = [v for d, v in valid if t_min <= d.timestamp() <= t_max]
            if window_vals:
                val_map[dt] = float(sum(window_vals) / len(window_vals))

    result: list[tuple[datetime, float]] = []
    for s in roll_samples:
        dt = s[0].replace(tzinfo=None) if s[0].tzinfo is not None else s[0]
        if dt in val_map:
            result.append((s[0], val_map[dt]))
        else:
            result.append(s)
    return result


def merge_axis_samples(
    xs: list, ys: list, zs: list
) -> list[tuple[datetime, tuple[float, float, float]]]:
    """Merge three per-axis scalar sample lists into canonical XYZ vectors.

    The per-axis lists are produced from the same vector series, so they are
    index-aligned; a defensive length cap avoids mismatch.
    """
    n = min(len(xs), len(ys), len(zs))
    out = []
    for i in range(n):
        dt = xs[i][0]
        out.append((dt, (float(xs[i][1]), float(ys[i][1]), float(zs[i][1]))))
    return out


# ---------------------------------------------------------------------------
# Persistent Versioned Disk Cache for Lean Roll Timelines (P10.61E1)
# ---------------------------------------------------------------------------


def _series_signature(series: Any) -> tuple[int, Optional[float], Optional[float]]:
    """O(1) fingerprint of an IMU/quaternion series without materializing it."""
    if series is None:
        return (0, None, None)
    backing = getattr(series, "_arr", None)
    if backing is not None and not getattr(series, "_materialized", True):
        arr = backing
        n = int(len(arr))
        if n <= 0:
            return (0, None, None)
        return (n, round(float(arr[0, 0]), 6), round(float(arr[-1, 0]), 6))
    try:
        import numpy as np
        if isinstance(series, np.ndarray):
            n = int(len(series))
            if n <= 0:
                return (0, None, None)
            return (n, round(float(series[0, 0]), 6), round(float(series[-1, 0]), 6))
    except Exception:
        pass
    try:
        n = len(series)
        if n <= 0:
            return (0, None, None)
        t0, t1 = series[0][0], series[-1][0]
        f0 = t0.timestamp() if hasattr(t0, "timestamp") else float(t0)
        f1 = t1.timestamp() if hasattr(t1, "timestamp") else float(t1)
        return (int(n), round(float(f0), 6), round(float(f1), 6))
    except Exception:
        return (0, None, None)


def build_lean_cache_contract(
    *,
    source_paths: Sequence[Path | str],
    algorithm_mode: str,
    roll_axis: str,
    smoothing_s: float,
    alpha: float = DEFAULT_ALPHA,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
    quaternion_frame: Optional[str] = None,
    tz_aware: bool = True,
    accel: Any = None,
    gyro: Any = None,
    quaternions: Any = None,
) -> Optional[tuple[dict[str, Any], str]]:
    """Build a canonical cache contract + 16-char digest, or None if source files are unavailable."""
    paths = [Path(p) for p in (source_paths or ()) if p]
    if not paths:
        return None
    sources = []
    for p in paths:
        try:
            st = p.stat()
            if not p.is_file():
                return None
            sources.append({
                "path": str(p.resolve()),
                "size": int(st.st_size),
                "mtime_ns": int(st.st_mtime_ns),
            })
        except OSError:
            return None
    contract = {
        "version": LEAN_CACHE_VERSION,
        "sources": sources,
        "algorithm_mode": str(algorithm_mode),
        "roll_axis": str(roll_axis).strip().lower(),
        "smoothing_s": round(max(0.0, float(smoothing_s or 0.0)), 4),
        "alpha": round(float(alpha), 6),
        "max_gap_s": round(float(max_gap_s), 6),
        "quaternion_frame": str(quaternion_frame or ""),
        "tz_aware": bool(tz_aware),
        "imu_signature": {
            "accel": list(_series_signature(accel)),
            "gyro": list(_series_signature(gyro)),
            "quaternions": list(_series_signature(quaternions)),
        },
    }
    param_payload = json.dumps(
        {
            "version": contract["version"],
            "algorithm_mode": contract["algorithm_mode"],
            "roll_axis": contract["roll_axis"],
            "smoothing_s": contract["smoothing_s"],
            "alpha": contract["alpha"],
            "max_gap_s": contract["max_gap_s"],
            "quaternion_frame": contract["quaternion_frame"],
            "tz_aware": contract["tz_aware"],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(param_payload).hexdigest()[:16]
    return contract, digest


def read_lean_disk_cache(
    source_paths: Sequence[Path | str],
    contract: dict[str, Any],
    param_digest: str,
) -> Optional[list]:
    """Read a validated array-backed Lean roll timeline from the central cache."""
    import numpy as np
    from src.project_load_log import is_load_logging_active, load_span, record_cache_event
    from src.telemetry_cache_manager import get_lean_cache_path
    from src.telemetry_processed_cache import LazySampleList

    paths = [Path(p) for p in source_paths]
    cache_path = get_lean_cache_path(paths, param_digest, create_dir=False)
    active = is_load_logging_active()
    src_label = str(paths[0]) if paths else ""
    if not cache_path.is_file():
        if active:
            record_cache_event(
                "lean_cache", "MISS", source=src_label,
                detail=f"axis={contract.get('roll_axis')} smooth={contract.get('smoothing_s')} file_missing",
            )
        return None
    t0 = _time.perf_counter()
    try:
        with load_span("Cache", "lean_cache.read_npz", file=cache_path.name):
            with np.load(cache_path, allow_pickle=False) as archive:
                meta = json.loads(archive["__meta__"].tobytes().decode("utf-8"))
                if meta != contract:
                    if active:
                        record_cache_event(
                            "lean_cache", "INVALIDATED", source=src_label,
                            detail=f"axis={contract.get('roll_axis')} smooth={contract.get('smoothing_s')} contract_mismatch",
                        )
                    return None
                arr = np.array(archive["roll_timeline"], dtype=np.float64, copy=True)
        if arr.ndim != 2 or arr.shape[1] != 2:
            return None
        wall_ms = (_time.perf_counter() - t0) * 1000.0
        if active:
            size_b = cache_path.stat().st_size if cache_path.is_file() else None
            record_cache_event(
                "lean_cache", "HIT", source=src_label, bytes_size=size_b, wall_ms=wall_ms,
                detail=f"axis={contract.get('roll_axis')} smooth={contract.get('smoothing_s')} samples={len(arr)}",
            )
        return LazySampleList(
            arr,
            is_vector=False,
            tz_aware=bool(contract.get("tz_aware", True)),
            audit_label="lean_roll_cache",
        )
    except Exception:
        if active:
            record_cache_event("lean_cache", "INVALIDATED", source=src_label, detail="corrupt_npz")
        return None


def write_lean_disk_cache(
    source_paths: Sequence[Path | str],
    contract: dict[str, Any],
    param_digest: str,
    timeline: list,
) -> Optional[Path]:
    """Atomically persist a Lean roll timeline (.npz) to the central cache."""
    import numpy as np
    from src.project_load_log import is_load_logging_active, load_span, record_cache_event
    from src.telemetry_cache_manager import get_lean_cache_path, update_source_metadata

    paths = [Path(p) for p in source_paths]
    if not paths:
        return None
    backing = getattr(timeline, "_arr", None)
    if (
        backing is not None
        and not getattr(timeline, "_materialized", True)
        and getattr(backing, "ndim", 0) == 2
        and backing.shape[1] == 2
    ):
        arr = np.asarray(backing, dtype=np.float64)
    elif timeline:
        arr = np.empty((len(timeline), 2), dtype=np.float64)
        arr[:, 0] = [
            (s[0].replace(tzinfo=timezone.utc) if s[0].tzinfo is None else s[0]).timestamp()
            for s in timeline
        ]
        arr[:, 1] = [np.nan if s[1] is None else float(s[1]) for s in timeline]
    else:
        arr = np.zeros((0, 2), dtype=np.float64)

    cache_path = get_lean_cache_path(paths, param_digest, create_dir=True)
    meta_bytes = json.dumps(contract, sort_keys=True, separators=(",", ":")).encode("utf-8")
    temp_path = cache_path.with_name(f"{cache_path.stem}_{os.getpid()}_{_time.time_ns()}.tmp.npz")
    t0 = _time.perf_counter()
    try:
        with load_span("Cache", "lean_cache.write_npz", file=cache_path.name):
            with open(temp_path, "wb") as f:
                np.savez(f, roll_timeline=arr, __meta__=np.frombuffer(meta_bytes, dtype=np.uint8))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, cache_path)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
    wall_ms = (_time.perf_counter() - t0) * 1000.0
    size_b = cache_path.stat().st_size if cache_path.is_file() else None
    if len(paths) == 1 and size_b is not None:
        try:
            update_source_metadata(paths[0], f"lean_{param_digest}", size_b)
        except Exception:
            pass
    if is_load_logging_active():
        record_cache_event(
            "lean_cache", "WRITE", source=str(paths[0]), bytes_size=size_b, wall_ms=wall_ms,
            detail=f"axis={contract.get('roll_axis')} smooth={contract.get('smoothing_s')} samples={len(arr)}",
        )
    return cache_path


# ---------------------------------------------------------------------------
# Diagnostic (ETAP 21) — only when SC_H_LEAN_DEBUG=1 / TELEM_LEAN_DEBUG=1
# ---------------------------------------------------------------------------

_LEAN_DEBUG = None


def _lean_debug_enabled() -> bool:
    global _LEAN_DEBUG
    if _LEAN_DEBUG is None:
        from src.sc_h_env import sc_h_env
        _LEAN_DEBUG = str(sc_h_env("LEAN_DEBUG", "") or "").strip().upper() in {"1", "YES", "ON", "TRUE"}
    return _LEAN_DEBUG


def lean_diagnostic(
    accel, gyro, target_dt, roll_axis: str, cfg: Optional[dict] = None,
) -> None:
    """Print the IMU -> lean pipeline for one timestamp (diagnostic only)."""
    if not _lean_debug_enabled():
        return
    cfg = cfg or {}
    roll_axis = str(roll_axis).strip().lower()
    if roll_axis not in ("x", "y", "z"):
        roll_axis = "z"
    up_axis = _detect_up_axis(accel)

    def _nearest(samples):
        if not samples:
            return None
        times = [s[0] for s in samples]
        i = bisect.bisect_left(times, target_dt)
        if i >= len(samples):
            return samples[-1]
        best = samples[i]
        if i > 0 and abs((samples[i - 1][0] - target_dt).total_seconds()) < abs((best[0] - target_dt).total_seconds()):
            best = samples[i - 1]
        return best

    g = _nearest(gyro)
    a = _nearest(accel)
    gyro_raw = g[1][{"x": 0, "y": 1, "z": 2}[roll_axis]] if g else None
    gyro_dps = gyro_rate_deg_s(g[1], roll_axis) if g else None
    accel_vec = a[1] if a else None
    accel_roll = accel_roll_deg(a[1], roll_axis, up_axis) if a else None
    fused_roll = interpolate_roll(compute_roll_timeline(accel, gyro, roll_axis), target_dt)
    offset = float(cfg.get("zero_offset", 0.0))
    invert = bool(cfg.get("invert_axis", False))
    sensitivity = float(cfg.get("sensitivity", 1.0))
    max_angle = abs(float(cfg.get("max_angle", 30.0)))
    visual = (fused_roll - offset) * (-1.0 if invert else 1.0) * sensitivity if fused_roll is not None else 0.0
    visual = max(-max_angle, min(max_angle, visual))
    print(
        "LEAN IMU: timestamp=%s up=%s axis=%s "
        "gyro_raw=%s gyro_deg_s=%s accel=%s accel_roll=%s fused_roll=%s "
        "offset=%.2f inverted=%s sensitivity=%.2f final_angle=%.2f"
        % (target_dt.isoformat() if target_dt else None, up_axis, roll_axis,
           (f"{gyro_raw:.4f}" if gyro_raw is not None else None),
           (f"{gyro_dps:.4f}" if gyro_dps is not None else None),
           (f"{tuple(round(v,3) for v in accel_vec)}" if accel_vec else None),
           (f"{accel_roll:+.2f}" if accel_roll is not None else None),
           (f"{fused_roll:+.2f}" if fused_roll is not None else None),
           offset, invert, sensitivity, visual),
    )
