"""P10.58C: Insta360 trailer telemetry (Ace Pro verified).

All files are synthetic: a minimal MP4 (ftyp/moov/trak/tkhd/hdlr + mdat) with an
Insta360 trailer built here.  No private recordings, coordinates or FIT data.
"""

from __future__ import annotations

import math
import struct
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from src import telemetry_insta360 as ins
from src.telemetry_imu import (
    INSTA360_QUATERNION_FRAME,
    PREFERRED_ATTITUDE_FRAMES,
    compute_roll_timeline_from_quaternions,
)

G = 9.80665


# ── Synthetic file builders ────────────────────────────────────────────────

def _varint(v: int) -> bytes:
    out = bytearray()
    v &= (1 << 64) - 1
    while True:
        b = v & 0x7F
        v >>= 7
        out.append(b | (0x80 if v else 0))
        if not v:
            return bytes(out)


def _pb_int(tag: int, v: int) -> bytes:
    return _varint(tag << 3) + _varint(v)


def _pb_bytes(tag: int, b: bytes) -> bytes:
    return _varint(tag << 3 | 2) + _varint(len(b)) + b


def _pb_double(tag: int, d: float) -> bytes:
    return _varint(tag << 3 | 1) + struct.pack("<d", d)


def metadata_record(
    model: str = "Insta360 Ace Pro",
    raw: bool = True,
    lens_ypr: tuple[float, float, float] | None = (0.0, 0.0, 90.0),
    first_frame_us: int = 1_000_000,
    gyro_timestamp_ms: float | None = 1.6,
    posture: int = 2,
    gps_sources: tuple[int, ...] = (),
) -> bytes:
    out = _pb_bytes(1, b"SERIAL-SECRET") + _pb_bytes(2, model.encode()) + _pb_bytes(3, b"v1.0.80_build1")
    out += _pb_int(7, 20260101120000) + _pb_int(10, 12)
    out += _pb_bytes(19, _pb_int(1, 3840) + _pb_int(2, 2160)) + _pb_int(20, 30)
    out += _pb_int(24, first_frame_us) + _pb_double(25, 12.5)
    out += _pb_bytes(27, _pb_int(1, 8064) + _pb_int(2, 6048) + _pb_int(3, 4032) + _pb_int(4, 3024))
    if gyro_timestamp_ms is not None:
        out += _pb_double(28, gyro_timestamp_ms) + _pb_int(29, 1)
    for s in gps_sources:
        out += _pb_int(35, s)
    out += _pb_int(42, 1) + _pb_int(46, posture)
    if lens_ypr is not None:
        o = [0.0] * 21
        o[6], o[7], o[8] = lens_ypr
        out += _pb_bytes(54, "_".join(f"{v:g}" for v in o).encode())
    if raw:
        out += _pb_int(62, 1)
    out += _pb_bytes(65, _pb_int(1, 32) + _pb_int(2, 2000))
    return out


def raw_imu_record(ts_us: np.ndarray, accel_raw: np.ndarray, gyro_raw: np.ndarray) -> bytes:
    item = np.dtype([("t", "<u8"), ("v", "<u2", (6,))])
    arr = np.zeros(len(ts_us), dtype=item)
    arr["t"] = ts_us
    arr["v"] = (np.column_stack([accel_raw, gyro_raw]) + 32768).astype(np.uint16)
    return arr.tobytes()


def exposure_record(ts_us: np.ndarray, shutter: np.ndarray) -> bytes:
    arr = np.zeros(len(ts_us), dtype=[("t", "<u8"), ("v", "<f8")])
    arr["t"], arr["v"] = ts_us, shutter
    return arr.tobytes()


def aaa_record(t_ms: np.ndarray, iso: np.ndarray) -> bytes:
    arr = np.zeros(len(t_ms), dtype=[("t", "<u4"), ("ev", "<f4"), ("exp", "<f4"), ("stat", "<u4"),
                                     ("luma", "<u4"), ("tmp", "<u4", (7,))])
    arr["t"] = t_ms
    arr["luma"] = ((np.asarray(iso, dtype=np.int64) * 64 // 100) << 19).astype(np.uint32)
    return arr.tobytes()


def gps_record(rows: list[tuple]) -> bytes:
    """rows: (unix_s, ms, fix, lat, 'N'/'S', lon, 'E'/'W', speed_m_s, track, alt)."""
    out = b""
    for s, ms, fix, lat, ns, lon, ew, speed, track, alt in rows:
        out += struct.pack("<QHcdcdcddd", s, ms, fix, lat, ns, lon, ew, speed, track, alt)
    return out


def _box(typ: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), typ) + body


def mp4_bytes(rotation: int = 180) -> bytes:
    a, b, c, d = {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 180: (-1, 0, 0, -1), 270: (0, -1, 1, 0)}[rotation]
    matrix = struct.pack(">9i", a << 16, b << 16, 0, c << 16, d << 16, 0, 0, 0, 1 << 30)
    tkhd = bytes(4) + bytes(20) + bytes(8) + bytes(8) + matrix + struct.pack(">II", 3840 << 16, 2160 << 16)
    hdlr = bytes(8) + b"vide" + bytes(12) + b"\0"
    trak = _box(b"trak", _box(b"tkhd", tkhd) + _box(b"mdia", _box(b"hdlr", hdlr)))
    return _box(b"ftyp", b"isom" + bytes(4)) + _box(b"moov", trak) + _box(b"mdat", bytes(64))


def trailer_bytes(records: list[tuple[int, int, bytes]], version: int = 3) -> bytes:
    body = bytearray()
    table = bytearray()
    for rid, fmt, data in records:
        table += struct.pack("<BBII", rid, fmt, len(data), len(body))
        body += data + struct.pack("<BBI", fmt, rid, len(data))
    body += table + struct.pack("<BBI", 0, 0, len(table))
    extra = len(body) + ins.FOOTER_SIZE
    return bytes(body) + bytes(32) + struct.pack("<II", extra, version) + ins.MAGIC


IMU_N = 2000  # 2 s at 1000 Hz


def synthetic_imu(n: int = IMU_N) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    ts_us = (1_000_000 + 1_600 + np.arange(n) * 1000).astype(np.uint64)  # raw: ms*1000, t = (ts/1000 - fft/1000)/1000 - gts/1000
    k = np.arange(n)
    # Upside-down Ace Pro (display rotation 180), displayed picture leaning 10 deg right:
    # displayed specific force G*(-sin 10, 0, cos 10) -> parser (-G cos, -G sin, 0)
    # -> before "Xyz" and the 90 deg lens roll: raw (G sin, G cos, 0); 1 g = 1024 counts at +-32 g.
    accel_raw = np.column_stack([np.full(n, 178), 1008 + (k % 7) - 3, (k % 5) - 2]).astype(np.int64)
    gyro_raw = np.column_stack([(k % 11) - 5, np.full(n, 3), (k % 5) - 2]).astype(np.int64)
    return ts_us, accel_raw, gyro_raw


def write_clip(tmp_path: Path, name: str = "clip.mp4", *, metadata: bytes | None = None,
               rotation: int = 180, gps: bytes | None = None, extra_records: list | None = None) -> Path:
    ts_us, accel_raw, gyro_raw = synthetic_imu()
    exp_ts = (1_000_000 + np.arange(60) * 33_333).astype(np.uint64)
    records = [
        (1, 1, metadata if metadata is not None else metadata_record()),
        (3, 0, raw_imu_record(ts_us, accel_raw, gyro_raw)),
        (4, 0, exposure_record(exp_ts, np.full(60, 1 / 480.0))),
        (9, 0, aaa_record(4610 + np.arange(60) * 33, np.linspace(100, 1600, 60).round())),
    ]
    if gps is not None:
        records.append((7, 0, gps))
    records += extra_records or []
    path = tmp_path / name
    path.write_bytes(mp4_bytes(rotation) + trailer_bytes(records))
    return path


# ── Detection and metadata ─────────────────────────────────────────────────

def test_detection_by_content_not_name(tmp_path):
    clip = write_clip(tmp_path, "renamed_GOPRO.MOV")
    plain = tmp_path / "VID_20260101_insta360.mp4"
    plain.write_bytes(mp4_bytes())
    assert ins.has_insta360_trailer(clip)
    assert not ins.has_insta360_trailer(plain)
    tiny = tmp_path / "tiny.mp4"
    tiny.write_bytes(ins.MAGIC)
    assert not ins.has_insta360_trailer(tiny)


def test_camera_info_without_serial(tmp_path):
    info = ins.read_camera_info(write_clip(tmp_path))
    assert info["model"] == "Insta360 Ace Pro"
    assert info["firmware"] == "v1.0.80_build1"
    assert info["verified_model"] is True
    assert info["cam_posture_deg"] == 180
    assert info["frame_rate"] == 30
    assert info["trailer_version"] == 3
    assert "SERIAL-SECRET" not in repr(info)
    other = ins.read_camera_info(write_clip(tmp_path, "go.mp4", metadata=metadata_record(model="Insta360 GO 3")))
    assert other["verified_model"] is False


def test_metadata_fields(tmp_path):
    clip = write_clip(tmp_path, metadata=metadata_record(gps_sources=(1, 2)))
    md = ins.read_metadata(clip)
    assert md["dimension"] == {"x": 3840, "y": 2160}
    assert md["first_frame_timestamp"] == 1_000_000
    assert md["gyro_timestamp"] == pytest.approx(1.6) and md["is_has_gyro_timestamp"]
    assert md["gyro_cfg_info"] == {"acc_range": 32, "gyro_range": 2000}
    assert md["gps_sources"] == ["Dashboard", "Remote"]
    assert md["is_raw_gyro"] and len(md["offset_v3"]) == 21
    assert md["serial_number_present"] is True


def test_display_rotation_from_tkhd(tmp_path):
    for rot in (0, 90, 180, 270):
        assert ins.read_display_rotation_deg(write_clip(tmp_path, f"r{rot}.mp4", rotation=rot)) == rot


# ── Record decoding (telemetry-parser rules) ───────────────────────────────

def test_imu_decode_units_time_and_lens_rotation(tmp_path):
    clip = write_clip(tmp_path)
    idx = ins.read_trailer_index(clip)
    md = ins.read_metadata(clip, idx)
    t, gyro, accel = ins.decode_imu(clip, idx, md)
    ts_us, accel_raw, gyro_raw = synthetic_imu()
    # t = ts/1000 - fft/1000, /1000 (raw), - gyro_timestamp/1000  -> starts at 0
    assert t[0] == pytest.approx(0.0, abs=1e-9)
    assert np.allclose(np.diff(t), 0.001)
    # lens roll 90 deg about Z: (x, y, z) -> (-y, x, z); Ace Pro orientation "Xyz": (x, -y, -z)
    rx = -accel_raw[:, 1]
    ry = accel_raw[:, 0]
    rz = accel_raw[:, 2]
    acc_scale = G / (32768.0 / 32)
    assert np.allclose(accel[:, 0], rx * acc_scale, atol=1e-9)
    assert np.allclose(accel[:, 1], -ry * acc_scale, atol=1e-9)
    assert np.allclose(accel[:, 2], -rz * acc_scale, atol=1e-9)
    gyro_scale = 1.0 / (32768.0 / 2000)
    assert np.allclose(gyro[:, 0], -gyro_raw[:, 1] * gyro_scale, atol=1e-9)
    assert np.allclose(gyro[:, 1], -gyro_raw[:, 0] * gyro_scale, atol=1e-9)


def test_imu_orientation_table():
    v3 = [0.0] * 21
    assert ins.imu_orientation("Insta360 Ace Pro", v3) == "Xyz"
    assert ins.imu_orientation("Insta360 GO 3S", v3) == "yXZ"
    assert ins.imu_orientation("Insta360 OneRS", None) == "yxz"
    assert ins.imu_orientation("Unknown", None) == "yXZ"


def test_exposure_iso_gps_decode(tmp_path):
    gps = gps_record([
        (1767268800, 0, b"A", 50.5, b"N", 19.25, b"E", 5.0, 90.0, 300.0),
        (1767268801, 0, b"V", 50.6, b"N", 19.26, b"E", 5.0, 90.0, 300.0),     # no fix
        (1767268802, 500, b"A", 33.0, b"S", 70.0, b"W", 6.0, 91.0, 301.0),
        (1767268803, 0, b"A", 0.0, b"N", 0.0, b"E", 0.0, 0.0, 0.0),           # 0/0
    ])
    clip = write_clip(tmp_path, gps=gps)
    idx = ins.read_trailer_index(clip)
    md = ins.read_metadata(clip, idx)
    exp = ins.decode_exposure(clip, idx, md)
    assert len(exp) == 60 and exp[0, 0] == pytest.approx(0.0) and np.allclose(exp[:, 1], 1 / 480.0)
    iso = ins.decode_iso(clip, idx)
    assert len(iso) == 60 and iso[0, 0] == 0.0 and iso[1, 0] == pytest.approx(0.033)
    assert iso[0, 1] == 100 and iso[-1, 1] == 1600
    fixes = ins.decode_gps(clip, idx)
    assert fixes.shape == (2, 6)
    assert fixes[1].tolist() == pytest.approx([1767268802.5, -33.0, -70.0, 301.0, 6.0, 91.0])


def test_matches_bundled_parser_when_available(tmp_path):
    try:
        from src.telemetry_dji import _parser_module
        tp = _parser_module()
    except Exception as exc:  # native module ignored by Git on clean clones
        pytest.skip(f"telemetry_parser not available: {exc}")
    clip = write_clip(tmp_path)
    try:
        parser = tp.Parser(str(clip))
        imu = parser.normalized_imu()
    except Exception as exc:
        pytest.skip(f"parser rejects the synthetic container: {exc}")
    assert parser.camera == "Insta360"
    idx = ins.read_trailer_index(clip)
    t, gyro, accel = ins.decode_imu(clip, idx, ins.read_metadata(clip, idx))
    assert len(imu) == len(t)
    assert np.allclose([s["timestamp_ms"] / 1000.0 for s in imu], t, atol=1e-9)
    assert np.allclose([s["gyro"] for s in imu], gyro, atol=1e-9)
    assert np.allclose([s["accl"] for s in imu], accel, atol=1e-9)


# ── Damaged and missing data ───────────────────────────────────────────────

def test_damaged_trailers(tmp_path):
    good = write_clip(tmp_path).read_bytes()
    # trailer size pointing before the start of the file
    bad = bytearray(good)
    struct.pack_into("<I", bad, len(bad) - 40, len(bad) + 10)
    p = tmp_path / "bad_size.mp4"
    p.write_bytes(bytes(bad))
    with pytest.raises(ins.Insta360TrailerError):
        ins.read_trailer_index(p)
    assert ins.read_camera_info(p) is None
    # media cut out of the middle: footer intact, records point at wrong bytes
    p = tmp_path / "truncated.mp4"
    p.write_bytes(good[:200] + good[-(ins.FOOTER_SIZE + 400):])
    with pytest.raises(ins.Insta360TrailerError):
        idx = ins.read_trailer_index(p)
        if not any(r["valid"] for r in idx["records"].values()):
            raise ins.Insta360TrailerError("no valid records")
        ins.parse_insta360(p)


def test_corrupt_imu_record_is_skipped(tmp_path):
    clip = write_clip(tmp_path)
    data = bytearray(clip.read_bytes())
    idx = ins.read_trailer_index(clip)
    rec = idx["records"][3]
    data[rec["offset"] + rec["size"] + 1] = 0x7E  # record header id no longer matches
    clip.write_bytes(bytes(data))
    idx = ins.read_trailer_index(clip)
    assert idx["records"][3]["valid"] is False
    out = ins.parse_insta360(clip)
    assert len(out["gyro"]) == 0 and out["has_useful_telemetry"] is False
    assert len(out["iso"]) == 60


def test_no_gps_means_nothing_invented(tmp_path):
    out = ins.parse_insta360(write_clip(tmp_path))
    assert out["camera_gps_abs"].shape[0] == 0 and out["gps"].shape[0] == 0
    assert out["color_temperature_k"].shape[0] == 0
    assert {"gps", "temperature", "magnetometer"} <= set(out["camera_metadata"]["not_recorded"])


# ── Axes and fusion ────────────────────────────────────────────────────────

def test_display_axes():
    assert np.allclose(ins.display_axes(0), ins._CODED_FROM_PARSER)
    m = ins.display_axes(180)
    # upside-down mount: parser -X is the displayed up, +Y the displayed right, -Z forward (lens)
    assert np.allclose(m @ [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0])
    assert np.allclose(m @ [0.0, 1.0, 0.0], [1.0, 0.0, 0.0])
    assert np.allclose(m @ [0.0, 0.0, -1.0], [0.0, 1.0, 0.0])
    for rot in (0, 90, 180, 270):
        d = ins.display_axes(rot)
        assert np.allclose(d @ d.T, np.eye(3)) and np.linalg.det(d) == pytest.approx(1.0)


def _up_in_body(q: np.ndarray) -> np.ndarray:
    w, x, y, z = q[:, 1], q[:, 2], q[:, 3], q[:, 4]
    return np.column_stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)])


def test_fusion_static_tilt():
    n, roll = 2000, math.radians(20.0)
    t = np.arange(n) / 200.0
    accel = np.tile([math.sin(roll) * G, 0.0, math.cos(roll) * G], (n, 1))
    quat, diag = ins.fuse_attitude(t, np.zeros((n, 3)), accel)
    up = _up_in_body(quat)[-1]
    assert math.degrees(math.atan2(up[0], up[2])) == pytest.approx(20.0, abs=0.2)
    assert diag["gravity_corrected_fraction"] > 0.9


def test_fusion_holds_lean_in_coordinated_turn():
    """Turn at 0.5 rad/s with the camera banked 25 deg: the accelerometer sees ~1 g along
    the body Z (coordinated), the gyro the yaw rate.  The lean must stay near 25 deg."""
    n, dt, bank = 4000, 1 / 200.0, math.radians(25.0)
    t = np.arange(n) * dt
    still = 400
    gyro = np.zeros((n, 3))
    accel = np.tile([math.sin(bank) * G, 0.0, math.cos(bank) * G], (n, 1))
    omega = 0.5
    gyro[still:] = [math.sin(bank) * omega, 0.0, math.cos(bank) * omega]
    accel[still:] = [0.0, 0.0, G / math.cos(bank) * 0.98]
    quat, _ = ins.fuse_attitude(t, gyro, accel)
    up = _up_in_body(quat)
    lean = np.degrees(np.arctan2(up[:, 0], up[:, 2]))
    assert lean[still - 1] == pytest.approx(25.0, abs=1.0)
    assert lean[-1] == pytest.approx(25.0, abs=3.0)


def test_parse_end_to_end_and_lean_sign(tmp_path):
    out = ins.parse_insta360(write_clip(tmp_path))
    assert out["camera"] == "Insta360" and out["model"] == "Ace Pro"
    assert out["quaternion_frame"] == INSTA360_QUATERNION_FRAME
    assert INSTA360_QUATERNION_FRAME in PREFERRED_ATTITUDE_FRAMES
    assert "dji_ac20x_body_to_world_z_down" in PREFERRED_ATTITUDE_FRAMES
    md = out["camera_metadata"]
    assert md["imu_rate_hz"] == pytest.approx(1000.0) and md["imu_output_rate_hz"] == pytest.approx(200.0)
    assert md["display_rotation_deg"] == 180 and md["verified_model"]
    assert len(out["gyro"]) == IMU_N // 5 and out["gyro"].shape[1] == 4
    assert {"gyro", "accel", "quaternion", "iso", "shutter"} <= set(out["channels"])
    # displayed frame: gravity mostly +Z (up) with the world up tilted to the left
    accel_mean = out["accel"][:, 1:].mean(axis=0)
    assert accel_mean[2] > 9.0 and accel_mean[0] < -1.0
    anchor = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()
    q = out["quaternion"].copy()
    q[:, 0] += anchor
    roll = compute_roll_timeline_from_quaternions(q, roll_axis="y", quaternion_frame=INSTA360_QUATERNION_FRAME)
    # Lean convention of compute_roll_timeline_from_quaternions: positive when leaning right
    assert roll and roll[-1][1] == pytest.approx(10.0, abs=1.0)


# ── Cache integration (DJI identity unchanged) ─────────────────────────────

def test_cache_path_and_identity(tmp_path):
    from src import telemetry_dji as td
    clip = write_clip(tmp_path)
    plain = tmp_path / "dji.mp4"
    plain.write_bytes(mp4_bytes())
    assert td._cache_path(clip).name == "insta360_imu.npz"
    assert td._cache_path(plain).name == "dji_imu.npz"
    assert td._identity(clip)["insta360_decoder"] == ins.DECODER_VERSION
    assert "insta360_decoder" not in td._identity(plain)


def test_regular_clock_mask():
    m = ins.regular_clock_mask
    assert m(np.arange(10.0), 1.5).all()
    # isolated pair of junk samples and out-of-range values are dropped
    t = np.r_[[-3.6, -3.599], np.arange(20) * 0.001 + 5.0, [1e13]]
    keep = m(t, 0.1, -10.0, 1e6, min_run=16)
    assert keep.tolist() == [False, False] + [True] * 20 + [False]
    assert not m(np.zeros(8), 1.0).any()  # repeated timestamps are not a clock


def test_imu_record_cut_inside_drops_misaligned_prefix(tmp_path):
    """Bytes removed from the middle of the Gyro record: its header still validates,
    but the first part is read misaligned.  Only the intact second part survives."""
    ts_us, accel_raw, gyro_raw = synthetic_imu()
    gyro = raw_imu_record(ts_us, accel_raw, gyro_raw)
    exp_ts = (1_000_000 + np.arange(60) * 33_333).astype(np.uint64)
    trailer = trailer_bytes([
        (3, 0, gyro),
        (4, 0, exposure_record(exp_ts, np.full(60, 1 / 480.0))),
        (1, 1, metadata_record()),  # metadata is stored last, as on Ace Pro
    ])
    head = mp4_bytes() + bytes(range(256)) * 8
    cut_at = len(gyro) // 2 + 7  # the Gyro record starts the trailer
    removed = 1007
    clip = tmp_path / "cut.mp4"
    clip.write_bytes(head + trailer[:cut_at] + trailer[cut_at + removed:])
    idx = ins.read_trailer_index(clip)
    assert idx["records"][3]["valid"] and idx["records"][1]["valid"]
    out = ins.parse_insta360(clip)
    t = out["gyro"][:, 0]
    assert len(t) and np.all(np.diff(t) > 0)
    assert t[0] >= 1.0 - 0.06 and t[-1] <= 2.0  # second half of the 2 s clip only
    md = out["camera_metadata"]
    assert md["rejected_samples"]["imu"] > 900
    assert md["imu_time_range_s"][0] >= 0.9
    assert np.all(np.abs(out["gyro"][:, 1:]) < math.radians(10))  # no saturated junk
