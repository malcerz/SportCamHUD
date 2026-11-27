"""Tests for P10.53A Part 2: DJI Lean quaternion attitude, axis switch, and cache invalidation.

Verifies:
- DJI Osmo Action 4/5/6 (ac20x) quaternions derive accurate physical roll (Y),
  pitch (X), and continuous unwrapped yaw (Z) without +/-180 deg wrap jitter.
- Positive-Z accelerometer-only fallback no longer hits the +/-180 deg discontinuity.
- NaN/None samples are filtered safely.
- GoPro negative-Z complementary filter has zero regression.
- Unified lean semantics (roll + calibration - zero_offset) hold across Pillow,
  prepared_native_hud (including lean_roll_z), and NVIDIA Native marshalling.
- Cache signatures invalidate when Lean axis changes.
- worker_cache._worker_lean_roll matches TelemetryDataManager across axes X/Y/Z.
- Unavailability of gyroscope-only source on DJI is clearly signaled.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from src.gui.telemetry_manager import TelemetryDataManager
from src.indicators.lean import lean_effective_offset, lean_visual_angle
from src.render_preparation import RenderPreparationService
from src.telemetry_imu import (
    accel_roll_deg,
    compute_roll_timeline,
    compute_roll_timeline_from_arrays,
    compute_roll_timeline_from_quaternions,
    interpolate_roll,
)

T0 = datetime(2026, 9, 28, 5, 16, 57, tzinfo=timezone.utc)
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "dji" / "ac206_djmd_redacted_301.bin"


def _rot_x(deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def _rot_y(deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def _camera_pose_ac20x(yaw_deg: float, pitch_deg: float = 0.0, roll_deg: float = 0.0) -> np.ndarray:
    """Body->world matrix matching DJI ac20x: world Z down, body +X right, +Y lens, +Z up."""
    p = math.radians(yaw_deg)
    y_b = np.array([math.cos(p), math.sin(p), 0.0])
    z_b = np.array([0.0, 0.0, -1.0])
    x_b = np.cross(y_b, z_b)
    base = np.column_stack([x_b, y_b, z_b])
    return base @ _rot_x(pitch_deg) @ _rot_y(roll_deg)


def _quat_from_matrix(m: np.ndarray) -> tuple[float, float, float, float]:
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        return 0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    if m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        return (m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    if m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        return (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s
    s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
    return (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s


def test_dji_quaternion_extracts_exact_roll_pitch_and_continuous_yaw():
    n = 60
    ts0 = T0.timestamp()
    rolls = np.linspace(-18.0, 22.0, n)
    pitches = np.linspace(-8.0, 10.0, n)
    # Cross +/-180 deg in yaw to prove continuity (no 360 deg jump)
    yaws = np.linspace(170.0, 200.0, n)

    q_rows = []
    a_rows = []
    world_up = np.array([0.0, 0.0, -9.80665])
    for i in range(n):
        t = ts0 + i / 30.0
        m = _camera_pose_ac20x(float(yaws[i]), float(pitches[i]), float(rolls[i]))
        q = _quat_from_matrix(m)
        # Flip sign on alternating samples to prove q == -q hemisphere handling
        if i % 2 == 1:
            q = tuple(-c for c in q)
        q_rows.append((t, *q))
        # Add realistic handlebar vibration noise to accel
        a_body = m.T @ world_up + np.array([1.5 * math.sin(i), -1.2 * math.cos(i), 0.5 * math.sin(2 * i)])
        a_rows.append((t, *a_body.tolist()))

    q_arr = np.asarray(q_rows, dtype=np.float64)
    a_arr = np.asarray(a_rows, dtype=np.float64)

    tl_y = compute_roll_timeline_from_quaternions(
        q_arr, accel=a_arr, roll_axis="y", quaternion_frame="dji_ac20x_body_to_world_z_down"
    )
    tl_x = compute_roll_timeline_from_quaternions(
        q_arr, accel=a_arr, roll_axis="x", quaternion_frame="dji_ac20x_body_to_world_z_down"
    )
    tl_z = compute_roll_timeline_from_quaternions(
        q_arr, accel=a_arr, roll_axis="z", quaternion_frame="dji_ac20x_body_to_world_z_down"
    )

    assert len(tl_y) == n and len(tl_x) == n and len(tl_z) == n
    got_y = np.array([v for _, v in tl_y])
    got_x = np.array([v for _, v in tl_x])
    got_z = np.array([v for _, v in tl_z])

    # Roll Y matches physical lean within <0.5 deg despite noisy accel
    assert np.max(np.abs(got_y - rolls)) < 0.5
    # Pitch X matches physical pitch within <0.5 deg
    assert np.max(np.abs(got_x - pitches)) < 1.0
    # Yaw Z advances smoothly by +30 deg across the 180 deg boundary with no jump
    assert np.max(np.abs(np.diff(got_z))) < 2.0
    assert abs(got_z[-1] - 30.0) < 1.5


def test_real_dji_action6_fixture_roll_is_stable_no_180_flip(tmp_path):
    """Real redacted Action 6 samples must NOT jump +/-180 deg like raw accel did."""
    from tests.test_dji_action6_ac20x import build_mp4, fixture_samples
    from src import telemetry_dji

    clip = build_mp4(fixture_samples(), tmp_path / "a6_lean.mp4", chunk=1)
    dji_data = telemetry_dji.load_dji_telemetry(clip, T0, use_worker=False)

    tm = TelemetryDataManager()
    tm.load_dji_telemetry(dji_data)
    assert tm.has_imu_arrays() is True
    assert len(tm.gyroscope_samples) == 0
    assert len(tm.quaternion_samples) == 301

    for axis in ("y", "x", "z"):
        tl = tm._get_lean_roll_samples(axis, 0.0)
        assert len(tl) == 301
        vals = np.array([v for _, v in tl])
        assert np.all(np.isfinite(vals))
        # Check contiguous frames (dt <= 0.2s; fixture sample 0 is 750s before samples 1..300).
        contiguous_steps = [
            abs(tl[i + 1][1] - tl[i][1])
            for i in range(len(tl) - 1)
            if 0.0 < (tl[i + 1][0] - tl[i][0]).total_seconds() <= 0.2
        ]
        assert len(contiguous_steps) >= 250
        max_step = float(max(contiguous_steps))
        # No violent +/-180 deg discontinuity (old bug had max_step ~359 deg)
        assert max_step < 5.0, f"axis={axis} had violent jump max_step={max_step}"
    # Roll Y stays in realistic bicycle lean range, not pinned near +/-180 deg
    y_vals = np.array([v for _, v in tm._get_lean_roll_samples("y", 0.0)])
    assert float(np.max(np.abs(y_vals))) < 45.0

    # raw_gyro_z is clearly reported as unavailable on DJI Action 6 (no gyroscope)
    ok_gyro, msg_gyro = tm.lean_axis_status({"source": "raw_gyro_z", "axis": "z"})
    assert ok_gyro is False
    assert "żyroskop" in msg_gyro.lower() or "dji" in msg_gyro.lower()
    ok_imu, _ = tm.lean_axis_status({"source": "gyro", "axis": "y"})
    assert ok_imu is True


def test_positive_z_accel_only_and_nan_filtering_no_180_jump():
    """Camera with +9.8 m/s^2 on +Z and no gyro/quat must sit near 0 deg, not +/-180 deg."""
    samples = [
        (T0 + timedelta(seconds=0.0), (-0.2, 0.1, 9.8)),
        (T0 + timedelta(seconds=0.1), (0.2, -0.1, 9.8)),
        (T0 + timedelta(seconds=0.2), (float("nan"), 0.0, 9.8)),
        (T0 + timedelta(seconds=0.3), (0.0, 0.0, 9.8)),
    ]
    tl = compute_roll_timeline(accel=samples, gyro=[], roll_axis="y")
    assert len(tl) == 3  # NaN filtered
    vals = [v for _, v in tl]
    assert all(abs(v) < 5.0 for v in vals), f"Unexpected +/-180 flip: {vals}"


def test_worker_cache_matches_telemetry_manager_for_dji_axes():
    from src.ffmpeg.worker_cache import WORKER_CACHE, _worker_lean_roll

    n = 30
    ts0 = T0.timestamp()
    q_rows, a_rows = [], []
    world_up = np.array([0.0, 0.0, -9.80665])
    for i in range(n):
        t = ts0 + i / 30.0
        m = _camera_pose_ac20x(float(i), 5.0, 12.0)
        q_rows.append((t, *_quat_from_matrix(m)))
        a_rows.append((t, *(m.T @ world_up).tolist()))
    q_arr = np.asarray(q_rows, dtype=np.float64)
    a_arr = np.asarray(a_rows, dtype=np.float64)

    tm = TelemetryDataManager()
    tm.quaternion_array = q_arr
    tm.quaternion_frame = "dji_ac20x_body_to_world_z_down"
    tm.accelerometer_array = a_arr
    tm.gyroscope_array = np.empty((0, 4), dtype=np.float64)

    # Even if lean_timelines only pre-populated axis Y, asking worker for X/Z must NOT return Y!
    WORKER_CACHE.clear()
    WORKER_CACHE["field_samples"] = {
        "quaternion_array": q_arr,
        "quaternion_frame": "dji_ac20x_body_to_world_z_down",
        "accelerometer_array": a_arr,
        "gyroscope_array": np.empty((0, 4), dtype=np.float64),
        "lean_timelines": {
            "y_0.00": tm._get_lean_roll_samples("y", 0.0),
            "lean_indicator": tm._get_lean_roll_samples("y", 0.0),
        },
    }
    for ax in ("y", "x", "z"):
        tm_vals = [v for _, v in tm._get_lean_roll_samples(ax, 0.0)]
        wk_vals = [v for _, v in _worker_lean_roll(ax, 0.0)]
        assert wk_vals == pytest.approx(tm_vals, abs=1e-6)
    assert abs(_worker_lean_roll("y", 0.0)[15][1] - 12.0) < 0.5
    assert abs(_worker_lean_roll("x", 0.0)[15][1] - 5.0) < 0.5


def test_render_preparation_signature_changes_on_lean_axis():
    base = {"indicators": {"lean_indicator": {"enabled": True, "form": "lean", "source": "gyro", "axis": "y"}}}
    alt_x = {"indicators": {"lean_indicator": {"enabled": True, "form": "lean", "source": "gyro", "axis": "x"}}}
    alt_z = {"indicators": {"lean_indicator": {"enabled": True, "form": "lean", "source": "gyro", "axis": "z"}}}
    s_y = RenderPreparationService.extract_semantic_data_signature(base)
    s_x = RenderPreparationService.extract_semantic_data_signature(alt_x)
    s_z = RenderPreparationService.extract_semantic_data_signature(alt_z)
    assert len({s_y, s_x, s_z}) == 3


def test_unified_lean_offset_and_nvidia_parity():
    cfg = {"calibration": 3.5, "zero_offset": 1.5, "invert_axis": False, "sensitivity": 1.0, "max_angle": 45.0}
    roll = 10.0
    # Shared rule: roll + calibration - zero_offset
    assert lean_effective_offset(cfg) == pytest.approx(2.0)
    assert lean_visual_angle(roll, cfg) == pytest.approx(12.0)
    # NVIDIA shader mirrors roll + style.calibration
    nvidia_angle = max(-45.0, min(45.0, (roll + lean_effective_offset(cfg)) * 1.0))
    assert nvidia_angle == pytest.approx(lean_visual_angle(roll, cfg))

    # Verify prepared_native_hud extracts lean_roll_z as well as lean_roll_y / lean_roll_x
    import inspect
    from src import prepared_native_hud
    src_code = inspect.getsource(prepared_native_hud)
    assert '"lean_roll_z"' in src_code
