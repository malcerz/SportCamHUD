"""Comprehensive tests for P10.53C unified GPMF GPS fix/DOP filtering."""
from __future__ import annotations

import math
import os
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.gui.telemetry_manager import TelemetryDataManager
from src.map_gps import map_track, select_source
from src.moving_map import MovingMapRenderer, _compute_track_gap_indices
from src.telemetry_extract import (
    extract_altitude_samples,
    extract_gps_dop_samples,
    extract_gps_fix_samples,
    extract_gps_quality_stats,
    extract_gps_track,
    extract_speed_3d_samples,
    extract_speed_samples,
    extract_track_3d_samples,
    extract_track_samples,
    find_gps_anchor,
    interpolate_altitude,
    interpolate_distance,
    interpolate_speed,
)
from src.telemetry_gpmf_new import gpmf_to_exiftool_json, parse_gpmf, to_exiftool_json
from src.telemetry_heading import derive_heading_samples
from src.telemetry_native_gpmf import (
    _get_native_module,
    is_native_gpmf_available,
    missing_native_channels,
    populate_telemetry_from_native,
)
from src.telemetry_precompute import _vectorize_linear_altitude, _vectorize_linear_speed
from src.telemetry_presentation_batch import BatchContext, resolve_column
from src.telemetry_processed_cache import (
    apply_processed_cache_arrays,
    read_processed_cache,
    read_processed_cache_arrays,
    write_processed_cache,
)
from src.telemetry_resolver import (
    GpmfGpsSeries,
    resolve_current_presentation,
    resolve_distance_samples,
    resolve_samples_from_sources,
)


def _add_doc(
    flat: dict,
    doc_idx: int,
    dt: datetime,
    lat: float,
    lon: float,
    alt: float,
    spd2d_kmh: float,
    spd3d_kmh: float,
    fix: int | None = 3,
    dop: float | None = 1.8,
) -> None:
    p = f"Doc{doc_idx}"
    flat[f"{p}:GPSDateTime"] = dt.strftime("%Y:%m:%d %H:%M:%S.%f")[:-3]
    flat[f"{p}:GPSLatitude"] = lat
    flat[f"{p}:GPSLongitude"] = lon
    flat[f"{p}:GPSAltitude"] = f"{alt} m"
    flat[f"{p}:GPSSpeed"] = spd2d_kmh
    flat[f"{p}:GPSSpeed3D"] = spd3d_kmh
    if fix is not None:
        flat[f"{p}:GPSFix"] = fix
    if dop is not None:
        flat[f"{p}:GPSDOP"] = dop


def _build_synthetic_loss_recovery_records():
    """Synthetic GPS stream with:
    - t=0..4s: pre-fix (fix=0, bogus coords/alt/speed/dop=99.99)
    - t=5..9s: valid fix=3, bike STATIONARY (speed=0.0, same coords)
    - t=10..19s: valid fix=3, moving north ~5 m/s (18.0 km/h)
    - t=20..22s: valid fix=2 (2D only, dop=6.0)
    - t=23..29s: mid-ride fix loss (fix=0, bogus Sahara jump)
    - t=30..31s: fix=3 but bad DOP=99.99 -> rejected
    - t=32..39s: valid fix=3 recovery 400m north, moving ~6 m/s (21.6 km/h)
    - t=40..44s: trailing fix loss (fix=0)
    """
    t0 = datetime(2026, 11, 17, 10, 0, 0, tzinfo=timezone.utc)
    flat: dict = {"SourceFile": "synthetic_loss_recovery.mp4"}
    doc = 1

    # 0..4s: pre-fix junk
    for i in range(5):
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=22.68 + i * 2.5, lon=3.42 - i * 1.7,
            alt=4500.0 + i * 900.0, spd2d_kmh=90.0, spd3d_kmh=108.0,
            fix=0, dop=99.99,
        )
        doc += 1

    # 5..9s: valid fix=3, stationary bike
    base_lat, base_lon = 52.23000, 21.01000
    for i in range(5, 10):
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=base_lat, lon=base_lon,
            alt=105.0, spd2d_kmh=0.0, spd3d_kmh=0.0,
            fix=3, dop=1.5,
        )
        doc += 1

    # 10..19s: moving north at ~5 m/s (~0.000045 deg/s)
    lat = base_lat
    for i in range(10, 20):
        lat += 0.000045
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=lat, lon=base_lon,
            alt=105.0 + (i - 10) * 0.5, spd2d_kmh=18.0, spd3d_kmh=18.072,
            fix=3, dop=1.6,
        )
        doc += 1

    # 20..22s: valid 2D-only fix (fix=2, dop=6.0)
    for i in range(20, 23):
        lat += 0.000045
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=lat, lon=base_lon,
            alt=999.0, spd2d_kmh=18.0, spd3d_kmh=356.4,
            fix=2, dop=6.0,
        )
        doc += 1

    # 23..29s: mid-ride fix loss with huge coordinate jump
    for i in range(23, 30):
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=10.0 + i * 0.5, lon=-5.0,
            alt=8200.0, spd2d_kmh=144.0, spd3d_kmh=162.0,
            fix=0, dop=99.99,
        )
        doc += 1

    # 30..31s: fix=3 but bad DOP=99.99 -> must be rejected
    for i in range(30, 32):
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=lat + 0.01, lon=base_lon,
            alt=500.0, spd2d_kmh=54.0, spd3d_kmh=54.0,
            fix=3, dop=99.99,
        )
        doc += 1

    # 32..39s: recovery 400m north (~0.0036 deg), moving at ~6 m/s (21.6 km/h)
    rec_lat = lat + 0.0036
    for i in range(32, 40):
        if i > 32:
            rec_lat += 0.000054
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=rec_lat, lon=base_lon,
            alt=112.0 + (i - 32) * 0.25, spd2d_kmh=21.6, spd3d_kmh=21.636,
            fix=3, dop=1.9,
        )
        doc += 1

    # 40..44s: trailing fix loss
    for i in range(40, 45):
        _add_doc(
            flat, doc, t0 + timedelta(seconds=i),
            lat=35.0, lon=12.0,
            alt=7000.0, spd2d_kmh=180.0, spd3d_kmh=198.0,
            fix=0, dop=99.99,
        )
        doc += 1

    return t0, [flat]


def test_synthetic_fix_loss_recovery_stationary_and_gap_safety():
    t0, records = _build_synthetic_loss_recovery_records()

    # Anchor must NOT shift to first valid fix (t=5s); must remain at t=0s!
    anchor = find_gps_anchor(records)
    assert anchor == t0

    # Quality stats
    stats = extract_gps_quality_stats(records)
    assert stats["raw_samples"] == 45
    assert stats["valid_2d_samples"] == 26   # 5..22 (18) + 32..39 (8)
    assert stats["valid_3d_samples"] == 23   # 5..19 (15) + 32..39 (8)
    assert stats["rejected_no_fix"] == 17    # 0..4 (5) + 23..29 (7) + 40..44 (5)
    assert stats["rejected_dop"] == 2        # 30..31 (2)
    assert stats["fix_counts"][0] == 17
    assert stats["fix_counts"][2] == 3
    assert stats["fix_counts"][3] == 25

    # Fix & DOP diagnostic series
    assert len(extract_gps_fix_samples(records)) == 45
    assert len(extract_gps_dop_samples(records)) == 45

    # Extract streams
    speed_2d = extract_speed_samples(records)
    speed_3d = extract_speed_3d_samples(records)
    alt = extract_altitude_samples(records)
    track_2d = extract_track_samples(records)
    track_3d = extract_track_3d_samples(records)
    gps_track = extract_gps_track(records)

    assert isinstance(speed_2d, GpmfGpsSeries)
    assert isinstance(speed_3d, GpmfGpsSeries)
    assert isinstance(alt, GpmfGpsSeries)
    assert isinstance(track_2d, GpmfGpsSeries)
    assert isinstance(track_3d, GpmfGpsSeries)
    assert isinstance(gps_track, GpmfGpsSeries)

    # Counts match 2D vs 3D fix rules
    assert len(speed_2d) == 26
    assert len(track_2d) == 26
    assert len(gps_track) == 26
    assert len(speed_3d) == 23
    assert len(alt) == 23
    assert len(track_3d) == 23

    # Stationary samples (t=5..9s, speed=0.0) MUST be preserved!
    stationary_speeds = [v for dt, v in speed_2d if t0 + timedelta(seconds=5) <= dt <= t0 + timedelta(seconds=9)]
    assert len(stationary_speeds) == 5
    assert all(v == 0.0 for v in stationary_speeds)

    # 2D-only bogus altitude (999.0) and pre-fix/gap altitudes (4500..8200) MUST NOT leak
    alt_vals = [v for _, v in alt]
    assert min(alt_vals) == pytest.approx(105.0, abs=1e-6)
    assert max(alt_vals) == pytest.approx(113.75, abs=1e-6)

    # Cumulative 2D distance MUST NOT include the 400m recovery jump across the fix-loss gap!
    # Segment 1: 13 steps of 0.000045 deg (~5.004 m each) = ~65.05 m
    # Segment 2: 7 steps of 0.000054 deg (~6.005 m each) = ~42.03 m
    # Total ~107.1 m (NOT ~507 m!)
    step_deltas = [track_2d[i][1] - track_2d[i - 1][1] for i in range(1, len(track_2d))]
    assert max(step_deltas) < 10.0
    assert 95.0 < track_2d[-1][1] < 120.0
    # Across the recovery index (18, t=32s), distance must hold flat (0 jump)
    assert 18 in track_2d.segment_start_indices
    assert track_2d[18][1] == pytest.approx(track_2d[17][1], abs=1e-9)

    # Pre-fix (t=2s): distance == 0.0, speed == None, alt == None
    t_pre = t0 + timedelta(seconds=2)
    assert interpolate_distance(track_2d, t_pre) == 0.0
    assert interpolate_speed(speed_2d, t_pre) is None
    assert interpolate_altitude(alt, t_pre) is None

    # During mid-ride fix-loss gap (t=26s): distance holds last valid value, speed & alt == None
    t_gap = t0 + timedelta(seconds=26)
    assert interpolate_distance(track_2d, t_gap) == pytest.approx(track_2d[17][1], abs=1e-9)
    assert interpolate_speed(speed_2d, t_gap) is None
    assert interpolate_altitude(alt, t_gap) is None

    # During trailing fix-loss (t=43s): distance holds final value, speed & alt == None
    t_trail = t0 + timedelta(seconds=43)
    assert interpolate_distance(track_2d, t_trail) == pytest.approx(track_2d[-1][1], abs=1e-9)
    assert interpolate_speed(speed_2d, t_trail) is None
    assert interpolate_altitude(alt, t_trail) is None

    # During valid stationary period (t=7s): distance == 0.0, speed == 0.0, alt == 105.0
    t_stat = t0 + timedelta(seconds=7)
    assert interpolate_distance(track_2d, t_stat) == 0.0
    assert interpolate_speed(speed_2d, t_stat) == pytest.approx(0.0, abs=1e-9)
    assert interpolate_altitude(alt, t_stat) == pytest.approx(105.0, abs=1e-9)

    # During valid recovery (t=35s): live speed & alt & distance
    t_rec = t0 + timedelta(seconds=35)
    assert interpolate_speed(speed_2d, t_rec) == pytest.approx(21.6, abs=0.05)
    assert interpolate_altitude(alt, t_rec) == pytest.approx(112.75, abs=0.05)
    assert interpolate_distance(track_2d, t_rec) > track_2d[17][1]

    # Scalar vs Batch presentation parity across pre-fix, stationary, moving, gap, recovery, trailing
    query_dts = [t0 + timedelta(seconds=s) for s in (0, 2, 7, 15, 21, 26, 35, 43)]
    ctx = BatchContext(query_dts)
    for field, stream in (("speed", speed_2d), ("altitude", alt), ("distance", track_2d)):
        batch_vals = resolve_column(ctx, stream, field, {})
        for idx, qdt in enumerate(query_dts):
            scalar_val = resolve_current_presentation(stream, qdt, field, {})
            if scalar_val is None:
                assert batch_vals[idx] is None, (field, idx, qdt, batch_vals[idx])
            else:
                assert batch_vals[idx] == pytest.approx(scalar_val, abs=1e-6), (field, idx, qdt, scalar_val, batch_vals[idx])

    # Precompute vectorized linear lookup parity
    import numpy as np
    ref_dt = t0.replace(tzinfo=None)
    target_ts_arr = np.array([(q.replace(tzinfo=None) - ref_dt).total_seconds() for q in query_dts], dtype=np.float64)
    v_spd = _vectorize_linear_speed(speed_2d, query_dts, target_ts_arr, ref_dt)
    v_alt = _vectorize_linear_altitude(alt, query_dts, target_ts_arr, ref_dt)
    assert v_spd[1] is None      # t=2s pre-fix
    assert v_spd[2] == pytest.approx(0.0, abs=1e-6)  # t=7s stationary
    assert v_spd[5] is None      # t=26s mid-ride gap
    assert v_spd[7] is None      # t=43s trailing gap
    assert v_alt[1] is None      # t=2s pre-fix
    assert v_alt[2] == pytest.approx(105.0, abs=1e-6)
    assert v_alt[5] is None      # t=26s mid-ride gap
    assert v_alt[7] is None      # t=43s trailing gap

    # Heading does not bridge the gap
    heading = derive_heading_samples(gps_track, speed_2d)
    assert all(
        not (ref_dt + timedelta(seconds=23) <= dt.replace(tzinfo=None) <= ref_dt + timedelta(seconds=31))
        for dt, _ in heading
    )

    # Map track gap handling: _compute_track_gap_indices detects recovery boundary and _interp_pos holds pre-gap point (no fictitious interpolation)
    mt = map_track(gps_track, source="gpmf")
    assert mt.source == "gpmf"
    assert 18 in mt.segment_start_indices
    assert 18 in _compute_track_gap_indices(mt)
    renderer = MovingMapRenderer(mt)
    t_track0 = mt[0][0]
    pos_before_gap = renderer._interp_pos((mt[17][0] - t_track0).total_seconds())
    pos_mid_gap = renderer._interp_pos((t_gap - t_track0).total_seconds())
    pos_after_rec = renderer._interp_pos((t_rec - t_track0).total_seconds())
    assert pos_mid_gap == pos_before_gap  # no fictitious interpolation across GPS-loss gap
    assert pos_after_rec != pos_before_gap


def _gpmf_klv(fourcc: bytes, type_ch: bytes, struct_size: int, repeat: int, payload: bytes) -> bytes:
    header = struct.pack(">4sBBH", fourcc, ord(type_ch), struct_size, repeat)
    pad = (4 - (len(payload) % 4)) % 4
    return header + payload + b"\x00" * pad


def _build_synthetic_gps5_payload() -> bytes:
    """Build a valid GPMF binary stream with GPSU + GPSF + GPSP + SCAL + GPS5 blocks."""
    blocks = [
        # Block 1: GPSF=0 (no fix), GPSP=9999 (DOP 99.99) -> rejected
        ("261117100000.000", 0, 9999, [(226800000, 34200000, 5000000, 10000, 12000)]),
        # Block 2: GPSF=3, GPSP=5000 (DOP 50.0 > 20.0) -> rejected
        ("261117100001.000", 3, 5000, [(522300000, 210100000, 110000, 5000, 5000)]),
        # Block 3: GPSF=2 (2D only), GPSP=400 (DOP 4.0) -> valid 2D, rejected 3D
        ("261117100002.000", 2, 400, [(522301000, 210100000, 999000, 4000, 9000)]),
        # Block 4: GPSF=3, GPSP=150 (DOP 1.50), stationary speed=0 -> valid 2D & 3D
        ("261117100003.000", 3, 150, [(522302000, 210100000, 105000, 0, 0)]),
        # Block 5: GPSF=3, GPSP=160 (DOP 1.60), moving -> valid 2D & 3D
        ("261117100004.000", 3, 160, [(522303000, 210100000, 106000, 5000, 5100)]),
    ]
    out = bytearray()
    for gpsu_str, gpsf, gpsp, pts in blocks:
        inner = bytearray()
        inner += _gpmf_klv(b"GPSU", b"U", 16, 1, gpsu_str.encode("ascii"))
        inner += _gpmf_klv(b"GPSF", b"L", 4, 1, struct.pack(">I", gpsf))
        inner += _gpmf_klv(b"GPSP", b"S", 2, 1, struct.pack(">H", gpsp))
        inner += _gpmf_klv(b"SCAL", b"l", 4, 5, struct.pack(">5i", 10000000, 10000000, 1000, 1000, 100))
        gps5_bytes = b"".join(struct.pack(">5i", *pt) for pt in pts)
        inner += _gpmf_klv(b"GPS5", b"l", 20, len(pts), gps5_bytes)
        strm = _gpmf_klv(b"STRM", b"\x00", 1, len(inner), bytes(inner))
        devc = _gpmf_klv(b"DEVC", b"\x00", 1, len(strm), strm)
        out += devc
    return bytes(out)


def test_python_gpmf_parser_extracts_gpsf_and_gpsp_for_gps5():
    payload = _build_synthetic_gps5_payload()
    parsed = parse_gpmf(payload)
    records = to_exiftool_json(parsed, "synthetic_gps5.mp4")
    assert len(records) == 1
    doc = records[0]

    # Verify raw GPSFix and GPSDOP fields populated per GPMF spec (GPSP / 100.0)
    fixes = [doc[f"Doc{i}:GPSFix"] for i in range(1, 6)]
    dops = [doc[f"Doc{i}:GPSDOP"] for i in range(1, 6)]
    assert fixes == [0, 3, 2, 3, 3]
    assert dops == pytest.approx([99.99, 50.0, 4.0, 1.5, 1.6], abs=1e-6)

    # Unified filter results
    spd2d = extract_speed_samples(records)
    alt = extract_altitude_samples(records)
    track = extract_gps_track(records)
    assert len(spd2d) == 3  # blocks 3, 4, 5
    assert len(track) == 3
    assert len(alt) == 2    # blocks 4, 5 only (block 3 is 2D-only)
    assert spd2d[1][1] == pytest.approx(0.0, abs=1e-6)  # stationary block 4 retained
    assert alt[0][1] == pytest.approx(105.0, abs=1e-6)
    assert alt[1][1] == pytest.approx(106.0, abs=1e-6)


def test_fit_and_gpx_priority_preserved_over_gpmf():
    t0, records = _build_synthetic_loss_recovery_records()
    gpmf_spd = extract_speed_samples(records)
    gpmf_dist = extract_track_samples(records)
    gpmf_gps = extract_gps_track(records)

    fit_spd = [(t0 + timedelta(seconds=i), 30.0) for i in range(10)]
    fit_dist = [(t0 + timedelta(seconds=i), float(i * 8.0)) for i in range(10)]
    fit_gps = [(t0 + timedelta(seconds=i), 52.23 + i * 0.0001, 21.01) for i in range(10)]
    gpx_spd = [(t0 + timedelta(seconds=i), 25.0) for i in range(10)]

    gpmf_ns = SimpleNamespace(speed_samples=gpmf_spd, track_samples=gpmf_dist, gps_track=gpmf_gps)
    gpx_ns = SimpleNamespace(gpx_speed_samples=gpx_spd)

    # FIT beats GPX and GPMF
    chosen_spd = resolve_samples_from_sources("speed", "auto", gpmf=gpmf_ns, fit_data={"speed": fit_spd}, gpx=gpx_ns)
    assert chosen_spd is fit_spd

    # GPX beats GPMF when FIT is absent
    chosen_gpx = resolve_samples_from_sources("speed", "auto", gpmf=gpmf_ns, fit_data={}, gpx=gpx_ns)
    assert chosen_gpx is gpx_spd

    # Distance: FIT wins over GPMF, GPMF retains GpmfGpsSeries when selected
    chosen_fit_d = resolve_distance_samples("fit", gpmf_track=gpmf_dist, fit_data={"distance": fit_dist})
    assert len(chosen_fit_d) == len(fit_dist)
    assert chosen_fit_d[-1][1] == pytest.approx(72.0, abs=1e-6)
    chosen_gpmf_d = resolve_distance_samples("gpmf", gpmf_track=gpmf_dist, fit_data={})
    assert isinstance(chosen_gpmf_d, GpmfGpsSeries)

    selected_map_src, _ = select_source({"fit": fit_gps, "gpx": [], "gpmf": gpmf_gps}, "auto")
    assert selected_map_src == "fit"


def test_processed_cache_v8_roundtrips_gpmf_gps_series_metadata(tmp_path):
    t0, records = _build_synthetic_loss_recovery_records()
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake mp4 payload")

    tm_src = TelemetryDataManager()
    tm_src.start_dt_utc = t0
    tm_src.speed_samples = extract_speed_samples(records)
    tm_src.speed_3d_samples = extract_speed_3d_samples(records)
    tm_src.alt_samples = extract_altitude_samples(records)
    tm_src.track_samples = extract_track_samples(records)
    tm_src.track_3d_samples = extract_track_3d_samples(records)
    tm_src.gps_track = extract_gps_track(records)
    tm_src.gps_quality = extract_gps_quality_stats(records)

    npz_path = write_processed_cache(video, tm_src)
    assert npz_path.is_file()

    # Path A: read_processed_cache
    loaded = read_processed_cache(video)
    assert loaded is not None
    assert isinstance(loaded["speed_samples"], GpmfGpsSeries)
    assert isinstance(loaded["track_samples"], GpmfGpsSeries)
    assert isinstance(loaded["alt_samples"], GpmfGpsSeries)
    assert isinstance(loaded["gps_track"], GpmfGpsSeries)
    assert loaded["track_samples"].zero_before_first is True
    assert loaded["speed_samples"].missing_in_gaps is True
    assert loaded["track_samples"].segment_start_indices == tm_src.track_samples.segment_start_indices
    assert loaded["speed_samples"].trailing_no_fix_after == tm_src.speed_samples.trailing_no_fix_after
    assert loaded["gps_quality"]["valid_2d_samples"] == 26

    # Path B: read_processed_cache_arrays + apply_processed_cache_arrays
    arrays, meta = read_processed_cache_arrays(video)
    assert arrays is not None and meta is not None
    tm_dst = TelemetryDataManager()
    apply_processed_cache_arrays(tm_dst, arrays, meta)
    assert isinstance(tm_dst.speed_samples, GpmfGpsSeries)
    assert isinstance(tm_dst.track_samples, GpmfGpsSeries)
    assert isinstance(tm_dst.alt_samples, GpmfGpsSeries)
    assert isinstance(tm_dst.gps_track, GpmfGpsSeries)
    assert tm_dst.track_samples.zero_before_first is True
    assert tm_dst.speed_samples.missing_in_gaps is True
    assert tm_dst.track_samples.segment_start_indices == tm_src.track_samples.segment_start_indices
    assert tm_dst.speed_samples.trailing_no_fix_after == tm_src.speed_samples.trailing_no_fix_after
    assert tm_dst.gps_quality["valid_2d_samples"] == 26
    assert tm_dst.gps_quality["rejected_no_fix"] == 17


def _compare_native_vs_python(video_path: Path):
    """Extract with both Native C++ and Python GPMF parser and verify strict parity."""
    mod = _get_native_module()
    assert mod is not None
    native_res = mod.extract_gpmf_dict(str(video_path), False)
    assert native_res is not None
    assert native_res.get("gps_filter_version") == "p10_53c_v1"

    tm_nat = TelemetryDataManager()
    populate_telemetry_from_native(video_path, native_res, tm_nat)

    root = Path(__file__).resolve().parents[1]
    ffmpeg = str(root / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe")
    ffprobe = str(root / "runtime" / "common" / "ffmpeg" / "ffprobe.exe")
    py_records = gpmf_to_exiftool_json(str(video_path), ffmpeg, ffprobe)
    py_spd2d = extract_speed_samples(py_records)
    py_spd3d = extract_speed_3d_samples(py_records)
    py_alt = extract_altitude_samples(py_records)
    py_track2d = extract_track_samples(py_records)
    py_track3d = extract_track_3d_samples(py_records)
    py_gps = extract_gps_track(py_records)
    py_quality = extract_gps_quality_stats(py_records)

    assert tm_nat.gps_quality["raw_samples"] == py_quality["raw_samples"]
    assert tm_nat.gps_quality["valid_2d_samples"] == py_quality["valid_2d_samples"]
    assert tm_nat.gps_quality["valid_3d_samples"] == py_quality["valid_3d_samples"]
    assert tm_nat.gps_quality["rejected_no_fix"] == py_quality["rejected_no_fix"]
    assert tm_nat.gps_quality["rejected_dop"] == py_quality["rejected_dop"]

    assert len(tm_nat.gps_track) == len(py_gps)
    assert len(tm_nat.track_samples) == len(py_track2d)
    assert len(tm_nat.track_3d_samples) == len(py_track3d)
    assert len(tm_nat.speed_samples) == len(py_spd2d)
    assert len(tm_nat.speed_3d_samples) == len(py_spd3d)
    assert len(tm_nat.alt_samples) == len(py_alt)

    if py_track2d:
        assert tm_nat.track_samples[-1][1] == pytest.approx(py_track2d[-1][1], abs=0.5)
    if py_track3d:
        assert tm_nat.track_3d_samples[-1][1] == pytest.approx(py_track3d[-1][1], abs=0.5)
    if py_alt:
        assert min(v for _, v in tm_nat.alt_samples) == pytest.approx(min(v for _, v in py_alt), abs=0.05)
        assert max(v for _, v in tm_nat.alt_samples) == pytest.approx(max(v for _, v in py_alt), abs=0.05)

    return native_res, tm_nat, py_records


def _env_clip(var_name: str) -> Path | None:
    raw = os.environ.get(var_name, "").strip()
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_file() else None


@pytest.mark.skipif(
    not is_native_gpmf_available() or _env_clip("SPORTCAMHUD_TEST_GX010447") is None,
    reason="GX010447 clip (SPORTCAMHUD_TEST_GX010447) or native GPMF unavailable",
)
def test_real_clip_gx010447_garage_zero_valid_gps_preserves_anchor_and_imu():
    video = _env_clip("SPORTCAMHUD_TEST_GX010447")
    assert video is not None
    native_res, tm_nat, _ = _compare_native_vs_python(video)

    assert tm_nat.gps_quality["raw_samples"] == 1405
    assert tm_nat.gps_quality["valid_2d_samples"] == 0
    assert tm_nat.gps_quality["valid_3d_samples"] == 0
    assert tm_nat.gps_quality["rejected_no_fix"] == 1405
    assert len(tm_nat.gps_track) == 0
    assert len(tm_nat.speed_samples) == 0
    assert len(tm_nat.alt_samples) == 0
    assert len(tm_nat.track_samples) == 0
    # Must NOT trigger legacy Python fallback just because GPS had 0 valid fixes!
    assert missing_native_channels(native_res) == ()
    # Anchor & IMU must remain intact
    assert tm_nat.start_dt_utc is not None
    assert tm_nat.start_dt_utc.strftime("%Y-%m-%d %H:%M:%S") == "2026-11-16 13:59:16"
    assert len(tm_nat.accelerometer_samples) > 1000
    assert len(tm_nat.gyroscope_samples) > 1000


@pytest.mark.skipif(
    not is_native_gpmf_available() or _env_clip("SPORTCAMHUD_TEST_GX010449") is None,
    reason="GX010449 clip (SPORTCAMHUD_TEST_GX010449) or native GPMF unavailable",
)
def test_real_clip_gx010449_departure_eliminates_53491km_spike_and_preserves_anchor():
    video = _env_clip("SPORTCAMHUD_TEST_GX010449")
    assert video is not None
    native_res, tm_nat, _ = _compare_native_vs_python(video)

    assert tm_nat.gps_quality["raw_samples"] == 3997
    assert tm_nat.gps_quality["valid_2d_samples"] == 3505
    assert tm_nat.gps_quality["valid_3d_samples"] == 3505
    assert tm_nat.gps_quality["rejected_no_fix"] == 492
    # Final distance ~1702.4 m (NOT 53,491 km!)
    assert 1650.0 < tm_nat.track_samples[-1][1] < 1760.0
    max_step = max(
        tm_nat.track_samples[i][1] - tm_nat.track_samples[i - 1][1]
        for i in range(1, len(tm_nat.track_samples))
    )
    assert max_step < 5.0
    # Altitude clean (NOT 8430 m / 9119 m!)
    alts = [v for _, v in tm_nat.alt_samples]
    assert 25.0 <= min(alts) <= 35.0
    assert 55.0 <= max(alts) <= 65.0
    # Video time anchor NOT shifted to first valid fix (+108.49s)
    assert tm_nat.start_dt_utc.strftime("%Y-%m-%d %H:%M:%S") == "2026-11-17 08:24:58"
    # Pre-fix query (t=107.0s): distance=0.0, speed=None, alt=None
    t_pre = tm_nat.start_dt_utc + timedelta(seconds=107.0)
    assert interpolate_distance(tm_nat.track_samples, t_pre) == 0.0
    assert interpolate_speed(tm_nat.speed_samples, t_pre) is None
    assert interpolate_altitude(tm_nat.alt_samples, t_pre) is None
    # Post-fix query (t=110.0s): live values
    t_post = tm_nat.start_dt_utc + timedelta(seconds=110.0)
    assert interpolate_speed(tm_nat.speed_samples, t_post) is not None
    assert interpolate_altitude(tm_nat.alt_samples, t_post) is not None
    assert interpolate_distance(tm_nat.track_samples, t_post) >= 0.0


@pytest.mark.skipif(
    not is_native_gpmf_available() or _env_clip("SPORTCAMHUD_TEST_GX020079") is None,
    reason="GX020079 clip (SPORTCAMHUD_TEST_GX020079) or native GPMF unavailable",
)
def test_real_clip_gx020079_chapter_regression_and_parity():
    video = _env_clip("SPORTCAMHUD_TEST_GX020079")
    assert video is not None
    native_res, tm_nat, _ = _compare_native_vs_python(video)

    assert tm_nat.gps_quality["raw_samples"] == 378
    assert tm_nat.gps_quality["valid_2d_samples"] == 270
    assert tm_nat.gps_quality["valid_3d_samples"] == 257
    assert tm_nat.gps_quality["rejected_no_fix"] == 108
    # Chapter 2 time anchor preserved (P10.50/P10.51)
    assert tm_nat.start_dt_utc.strftime("%Y-%m-%d %H:%M:%S") == "2026-08-05 04:55:50"
    assert native_res["session_offset_s"] == pytest.approx(1665.718912, abs=1e-3)
    # Trailing no-fix (t=35s) returns None for speed & alt while holding distance
    t_trail = tm_nat.start_dt_utc + timedelta(seconds=35.0)
    assert interpolate_speed(tm_nat.speed_samples, t_trail) is None
    assert interpolate_altitude(tm_nat.alt_samples, t_trail) is None
    assert interpolate_distance(tm_nat.track_samples, t_trail) == pytest.approx(tm_nat.track_samples[-1][1], abs=1e-6)
