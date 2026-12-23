"""Unit tests for P10.61E1: Project Loading Performance Optimization."""

from __future__ import annotations

import json
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest


# ---------------------------------------------------------------------------
# 1. MediaProbeCache: unified ffprobe + in-flight dedup + invalidation
# ---------------------------------------------------------------------------


def test_media_probe_cache_single_ffprobe_and_invalidation(tmp_path, monkeypatch):
    from src import media_probe_cache as mpc

    mpc.clear_media_probe_cache()
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"0" * 64)

    calls = []
    payload = {
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "hevc",
                "width": 3840,
                "height": 2160,
                "r_frame_rate": "30000/1001",
                "avg_frame_rate": "30000/1001",
                "pix_fmt": "yuv420p10le",
                "color_transfer": "arib-std-b67",
                "color_primaries": "bt2020",
                "color_space": "bt2020nc",
                "color_range": "pc",
                "side_data_list": [{"rotation": -180}],
            },
            {
                "index": 3,
                "codec_type": "data",
                "codec_tag_string": "gpmd",
                "tags": {"handler_name": "GoPro MET"},
            },
        ],
        "format": {"duration": "123.45", "tags": {"creation_time": "2026-12-21T05:35:15.000000Z"}},
    }

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        time.sleep(0.03)
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(mpc, "_REAL_SUBPROCESS_RUN", fake_run)

    # Concurrent callers must deduplicate into ONE ffprobe invocation
    results = []
    errors = []

    def worker():
        try:
            results.append(mpc.probe_media_container(media, "ffprobe.exe"))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(results) == 5
    assert len(calls) == 1
    assert mpc.extract_container_rotation(results[0]) == 180
    assert mpc.extract_gpmf_stream_index(results[0]) == 3
    stream_view = mpc.extract_stream_info_view(results[0])
    assert len(stream_view["streams"]) == 1
    assert stream_view["format"]["duration"] == "123.45"

    # Modify file size -> cache MUST invalidate and re-probe once
    media.write_bytes(b"1" * 128)
    mpc.probe_media_container(media, "ffprobe.exe")
    assert len(calls) == 2
    mpc.clear_media_probe_cache()


# ---------------------------------------------------------------------------
# 2. Vectorized Lean parity (_wrap180, up_sign, gaps, smoothing) + Disk Cache
# ---------------------------------------------------------------------------


def test_vectorized_lean_matches_legacy_exact_with_wrap_gaps_and_smoothing():
    from src.telemetry_imu import (
        compute_roll_timeline,
        compute_roll_timeline_from_arrays,
        interpolate_roll,
        smooth_roll_samples,
    )
    from src.telemetry_processed_cache import LazySampleList

    rng = np.random.default_rng(42)
    n = 1200
    t0 = 1766295315.0
    dt = np.full(n - 1, 0.005)
    dt[400] = 1.2  # > max_gap_s discontinuity!
    dt[800] = 0.0  # duplicate timestamp
    # Use microsecond-exact timestamps so both legacy datetime and array paths get identical dt inputs
    ts = np.round(np.concatenate(([t0], t0 + np.cumsum(dt))) * 1_000_000.0) / 1_000_000.0

    # Synthetic ride including a steep lean + wrap crossing near 180 deg
    true_roll = 165.0 * np.sin(np.linspace(0, 4 * np.pi, n)) + 30.0 * np.sin(np.linspace(0, 17, n))
    rad = np.deg2rad(true_roll)
    ax = 9.81 * np.sin(rad) + rng.normal(0, 0.15, n)
    ay = rng.normal(0, 0.1, n)
    az = -9.81 * np.cos(rad) + rng.normal(0, 0.15, n)  # GoPro negative-Z gravity (up_sign = -1)
    gx = rng.normal(0, 0.05, n)
    gy = np.gradient(rad, 0.005)
    gz = rng.normal(0, 0.05, n)

    accel_arr = np.column_stack((ts, ax, ay, az))
    gyro_arr = np.column_stack((ts, gx, gy, gz))
    accel_list = [(datetime.fromtimestamp(float(r[0]), tz=timezone.utc), (float(r[1]), float(r[2]), float(r[3]))) for r in accel_arr]
    gyro_list = [(datetime.fromtimestamp(float(r[0]), tz=timezone.utc), (float(r[1]), float(r[2]), float(r[3]))) for r in gyro_arr]

    for axis in ("x", "y", "z"):
        legacy = compute_roll_timeline(accel_list, gyro_list, roll_axis=axis)
        fast = compute_roll_timeline_from_arrays(accel_arr, gyro_arr, roll_axis=axis, tz_aware=True)
        assert isinstance(fast, LazySampleList)
        assert not fast._materialized
        assert len(fast) == len(legacy)
        fast_vals = fast._arr[:, 1]
        legacy_vals = np.array([v for _, v in legacy], dtype=np.float64)
        max_diff = float(np.max(np.abs(fast_vals - legacy_vals)))
        # Float64 epoch subtraction has ~2.4e-7 s ULP at 1.76e9 s -> < 1e-4 deg vs datetime timedelta
        assert max_diff < 1e-4, f"axis={axis} max_diff={max_diff}"

        # Smoothing on LazySampleList stays unmaterialized and matches legacy
        sm_fast = smooth_roll_samples(fast, 0.5)
        sm_legacy = smooth_roll_samples(legacy, 0.5)
        assert isinstance(sm_fast, LazySampleList)
        assert not sm_fast._materialized
        sm_diff = float(np.max(np.abs(sm_fast._arr[:, 1] - np.array([v for _, v in sm_legacy]))))
        assert sm_diff < 1e-5, f"smooth axis={axis} diff={sm_diff}"

        # interpolate_roll does not materialize LazySampleList
        mid_dt = datetime.fromtimestamp(float(ts[600]) + 0.002, tz=timezone.utc).replace(tzinfo=None)
        v_fast = interpolate_roll(sm_fast, mid_dt)
        v_leg = interpolate_roll(sm_legacy, mid_dt)
        assert not sm_fast._materialized
        assert abs(v_fast - v_leg) < 1e-4


def test_lean_disk_cache_hit_and_invalidation(tmp_path, monkeypatch):
    from src import telemetry_imu as imu
    from src.telemetry_processed_cache import LazySampleList

    cache_root = tmp_path / "cache"
    monkeypatch.setenv("SC_H_CACHE_ROOT", str(cache_root))
    video = tmp_path / "GX010523.MP4"
    video.write_bytes(b"fake_mp4_content")

    arr = np.column_stack((np.linspace(1766295315.0, 1766295325.0, 500), np.linspace(-15.0, 15.0, 500)))
    tl = LazySampleList(arr, is_vector=False, tz_aware=True)
    accel = np.column_stack((arr[:, 0], np.zeros(500), np.zeros(500), np.full(500, -9.81)))
    gyro = np.column_stack((arr[:, 0], np.zeros(500), np.zeros(500), np.zeros(500)))

    c1, d1 = imu.build_lean_cache_contract(
        source_paths=[video], algorithm_mode="complementary_arrays",
        roll_axis="y", smoothing_s=0.9, accel=accel, gyro=gyro,
    )
    assert imu.read_lean_disk_cache([video], c1, d1) is None

    imu.write_lean_disk_cache([video], c1, d1, tl)
    hit = imu.read_lean_disk_cache([video], c1, d1)
    assert isinstance(hit, LazySampleList)
    assert not hit._materialized
    assert np.array_equal(hit._arr, arr)

    # Different smoothing -> MISS
    c_smooth, d_smooth = imu.build_lean_cache_contract(
        source_paths=[video], algorithm_mode="complementary_arrays",
        roll_axis="y", smoothing_s=0.45, accel=accel, gyro=gyro,
    )
    assert d_smooth != d1
    assert imu.read_lean_disk_cache([video], c_smooth, d_smooth) is None

    # Different axis -> MISS
    c_axis, d_axis = imu.build_lean_cache_contract(
        source_paths=[video], algorithm_mode="complementary_arrays",
        roll_axis="x", smoothing_s=0.9, accel=accel, gyro=gyro,
    )
    assert d_axis != d1
    assert imu.read_lean_disk_cache([video], c_axis, d_axis) is None

    # Modified source file -> INVALIDATED / MISS
    video.write_bytes(b"fake_mp4_content_modified_size")
    c_mod, d_mod = imu.build_lean_cache_contract(
        source_paths=[video], algorithm_mode="complementary_arrays",
        roll_axis="y", smoothing_s=0.9, accel=accel, gyro=gyro,
    )
    assert imu.read_lean_disk_cache([video], c_mod, d_mod) is None


# ---------------------------------------------------------------------------
# 3. Zero-pickle InputSnapshot + LazySampleList + GpmfGpsSeries
# ---------------------------------------------------------------------------


def test_lazy_sample_list_and_gpmf_gps_series_zero_pickle_snapshot():
    import io
    import pickle
    from src.prepared_hud_process import InputSnapshot, _SNAPSHOT_MAGIC
    from src.telemetry_processed_cache import LazySampleList
    from src.telemetry_resolver import GpmfGpsSeries

    n = 40_000
    ts = np.linspace(1766295315.0, 1766296655.0, n)
    arr = np.column_stack((ts, np.linspace(100.0, 800.0, n)))
    lazy = LazySampleList(arr, is_vector=False, tz_aware=True)

    # Integer indexing must NOT materialize the full list
    first = lazy[0]
    last = lazy[-1]
    assert not lazy._materialized
    assert abs(first[1] - 100.0) < 1e-9
    assert abs(last[1] - 800.0) < 1e-9

    t_after = datetime.fromtimestamp(ts[-1], tz=timezone.utc)
    gps_s = GpmfGpsSeries(
        arr,
        source_start=first[0],
        zero_before_first=True,
        segment_start_indices=(0, 500, 1000),
        missing_in_gaps=True,
        trailing_no_fix_after=t_after,
        tz_aware=True,
    )
    assert isinstance(gps_s, LazySampleList)
    assert not gps_s._materialized

    snap = InputSnapshot({"iso": lazy, "speed": gps_s, "arr": arr})
    try:
        # Packed into at most 2 SharedMemory blocks (1 packed arrays + 1 pickle) and tiny pickle size
        assert len(snap.blocks) <= 2
        assert snap.size < 4096
    finally:
        snap.close()


# ---------------------------------------------------------------------------
# 4. Conditional / lazy nvidia_states.bin per backend
# ---------------------------------------------------------------------------


def test_backend_requires_native_states_routing(monkeypatch):
    from src.prepared_native_hud import backend_requires_native_states

    monkeypatch.delenv("SC_H_GENERIC_GPU_HUD", raising=False)
    monkeypatch.delenv("SPORTCAMHUD_GENERIC_GPU_HUD", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_GPU_HUD", raising=False)

    assert backend_requires_native_states("intel") is False
    assert backend_requires_native_states("amd") is False
    assert backend_requires_native_states("cpu") is False
    assert backend_requires_native_states("nvidia") is False
    assert backend_requires_native_states("nvidia_native") is True
    assert backend_requires_native_states("nvidia", is_nv_native=True) is True

    monkeypatch.setenv("SC_H_GENERIC_GPU_HUD", "1")
    assert backend_requires_native_states("intel") is True


def test_prepare_intel_hud_data_skips_native_states_when_not_required(tmp_path):
    from src.ffmpeg.intel_native_exporter import clear_hud_data_store, intel_hud_data_fingerprint, prepare_intel_hud_data
    from src.prepared_native_hud import native_states_ready, prepare_native_states

    clear_hud_data_store(force=True)
    base = datetime(2026, 12, 21, 5, 35, 15, tzinfo=timezone.utc)
    samples = [(base + timedelta(seconds=i), float(20 + i)) for i in range(5)]
    ctx = dict(
        layout={"indicators": {"speed_text": {"enabled": True, "source": "gpmf"}}},
        video_timeline=None,
        start_dt_utc=base,
        duration_s=1.0,
        fit_data={},
        speed_samples=samples,
        speed_3d_samples=[],
        track_samples=[],
        track_3d_samples=[],
        alt_samples=[],
        iso_samples=[],
        exposure_samples=[],
        temperature_samples=[],
        gpx_speed_samples=[],
        gpx_speed_3d_samples=[],
        gpx_track_samples=[],
        gpx_track_3d_samples=[],
        gpx_alt_samples=[],
        gpx_power_samples=[],
        gpx_atemp_samples=[],
        gpx_hr_samples=[],
        gpx_cad_samples=[],
        gps_track=[],
        overlay_w=1920,
        overlay_h=1080,
        font_path=None,
        field_samples={},
        max_distance_m=0.0,
        tz_offset_hours=0.0,
        target_fps=10.0,
        total_frames=10,
        effective_rotation=0,
        hud_rotate_180=False,
        prepare_native_states=False,
    )
    # Fingerprint must be identical regardless of prepare_native_states flag
    ctx_nv = dict(ctx, prepare_native_states=True)
    assert intel_hud_data_fingerprint(ctx) == intel_hud_data_fingerprint(ctx_nv)

    data = prepare_intel_hud_data(ctx)
    prov = data["provider"]
    try:
        assert getattr(prov, "native_states_path", None) is None
        ok, _ = native_states_ready(prov)
        assert ok is False

        # Switching to NVIDIA Native lazily builds nvidia_states.bin on the SAME provider
        prepare_native_states(prov)
        ok2, _ = native_states_ready(prov)
        assert ok2 is True
        assert Path(prov.native_states_path).is_file()
    finally:
        clear_hud_data_store(force=True)


# ---------------------------------------------------------------------------
# 5. Direct columnar build parity vs legacy FrameRec build
# ---------------------------------------------------------------------------


def test_direct_columnar_telemetry_cache_matches_legacy_framerec():
    from src.telemetry_precompute import build_telemetry_cache
    from src.render_telemetry_cache import RenderTelemetryCache

    base = datetime(2026, 12, 21, 5, 35, 15)
    spd = [(base + timedelta(seconds=i), 25.0 + i * 1.5) for i in range(6)]
    trk = [(base + timedelta(seconds=i), float(i * 100)) for i in range(6)]
    alt = [(base + timedelta(seconds=i), 50.0 + i * 2.0) for i in range(6)]
    kw = dict(
        layout={"indicators": {
            "speed_text": {"enabled": True, "source": "gpmf"},
            "dist_text": {"enabled": True, "source": "gpmf"},
            "alt_text": {"enabled": True, "source": "gpmf"},
        }},
        base_dt=base,
        tz_offset_hours=1.0,
        start_dt_utc=base,
        speed_samples=spd,
        track_samples=trk,
        alt_samples=alt,
        total_frames=60,
        target_fps=30.0,
    )
    legacy = build_telemetry_cache(**kw, return_columnar=False)
    columnar = build_telemetry_cache(**kw, return_columnar=True)
    assert isinstance(columnar, RenderTelemetryCache)
    assert columnar.frames == legacy.frames == 60
    for i in (0, 1, 15, 29, 30, 59):
        a = legacy.lookup(i)
        b = columnar.lookup(i)
        assert a["date_text"] == b["date_text"]
        assert a["time_text"] == b["time_text"]
        assert abs(a["speed_value"] - b["speed_value"]) < 1e-9
        assert abs(a["distance_m"] - b["distance_m"]) < 1e-9
        assert abs(a["alt_value"] - b["alt_value"]) < 1e-9
        assert abs(a["elapsed_seconds"] - b["elapsed_seconds"]) < 1e-9
        assert abs(a["avg_speed_kmh"] - b["avg_speed_kmh"]) < 1e-9


# ---------------------------------------------------------------------------
# 6. Redundant ops: write_processed_cache(return_processed=True) & TileCache batch
# ---------------------------------------------------------------------------


def test_write_processed_cache_return_processed_matches_disk_read(tmp_path, monkeypatch):
    from src.telemetry_processed_cache import read_processed_cache, write_processed_cache

    monkeypatch.setenv("SC_H_CACHE_ROOT", str(tmp_path / "cache"))
    video = tmp_path / "GX01.MP4"
    video.write_bytes(b"12345678")
    t0 = datetime(2026, 12, 21, 5, 35, 15, tzinfo=timezone.utc)
    telem = SimpleNamespace(
        start_dt_utc=t0,
        speed_samples=[(t0, 12.5), (t0 + timedelta(seconds=1), 15.0)],
        speed_3d_samples=[],
        alt_samples=[(t0, 100.0)],
        track_samples=[(t0, 0.0), (t0 + timedelta(seconds=1), 10.0)],
        track_3d_samples=[],
        iso_samples=[(t0, 200.0)],
        exposure_samples=[(t0, 120.0)],
        temperature_samples=[(t0, 35.0)],
        slope_samples=[],
        heading_samples=[],
        gps_track=[(t0, 54.0, 18.0)],
        accelerometer_samples=[(t0, (0.0, 0.0, -9.81))],
        gyroscope_samples=[(t0, (0.0, 0.1, 0.0))],
        gps_quality={"valid": 1},
    )
    in_mem = write_processed_cache(video, telem, return_processed=True)
    on_disk = read_processed_cache(video)
    assert isinstance(in_mem, dict)
    assert isinstance(on_disk, dict)
    assert in_mem["start_dt_utc"] == on_disk["start_dt_utc"]
    assert len(in_mem["speed_samples"]) == len(on_disk["speed_samples"]) == 2
    assert in_mem["speed_samples"][0] == on_disk["speed_samples"][0]
    assert in_mem["iso_samples"][0] == on_disk["iso_samples"][0]


def test_tile_cache_batch_metadata_matches_single(tmp_path):
    import io
    from PIL import Image
    from src.moving_map import TileCache

    buf1 = io.BytesIO()
    Image.new("RGB", (4, 4), (10, 20, 30)).save(buf1, format="PNG")
    png1 = buf1.getvalue()
    buf2 = io.BytesIO()
    Image.new("RGB", (4, 4), (40, 50, 60)).save(buf2, format="PNG")
    png2 = buf2.getvalue()

    tc = TileCache(cache_dir=tmp_path)
    tc.put(14, 100, 200, "satellite", png1, user_context="test_user_ctx")
    tc.put(14, 101, 200, "satellite", png2, user_context="test_user_ctx")
    keys = [(14, 100, 200), (14, 101, 200), (14, 102, 200)]

    batch_full = tc.get_tiles_metadata_batch(keys, "satellite", user_context="test_user_ctx", include_data=True)
    assert set(batch_full.keys()) == {(14, 100, 200), (14, 101, 200)}
    assert batch_full[(14, 100, 200)]["data"] == png1

    batch_light = tc.get_tiles_metadata_batch(keys, "satellite", user_context="test_user_ctx", include_data=False)
    assert set(batch_light.keys()) == {(14, 100, 200), (14, 101, 200)}
    assert batch_light[(14, 101, 200)]["has_data"] is True
