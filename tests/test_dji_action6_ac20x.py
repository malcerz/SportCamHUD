"""DJI Osmo Action 4/5/6 (dvtm_ac20x) telemetry: decoder, detection, cache, compass.

Hardware-free tests use ``tests/fixtures/dji/ac206_djmd_redacted_301.bin``:
301 real djmd samples from an Osmo Action 6 clip (sample 0 = clip header,
then 300 contiguous moving frames), camera serial overwritten with 'X'.
Format: repeated <u32 BE length><sample>. The tests wrap them in a minimal
MP4 (ftyp/mdat/moov with a djmd track) so the production MP4 path is used.

Tests marked ``real_action6`` / ``real_action2`` read the user's recordings
when present and are skipped otherwise; they never write next to them.
"""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from src import telemetry_dji
from src import telemetry_dji_ac20x as ac20x
from src import telemetry_compass_hybrid as ch
from src.gui.telemetry_manager import TelemetryDataManager

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "dji" / "ac206_djmd_redacted_301.bin"
ACTION6 = [Path(r"D:\Comparator\DJI_20261005062901_0004_D.MP4"),
           Path(r"D:\Comparator\DJI_20261006062240_0005_D.MP4")]
ACTION2 = Path(r"F:\GoPro\2026-10-05\DJI_0010.MP4")
ANCHOR = datetime(2026, 10, 5, 4, 29, 2, tzinfo=timezone.utc)


# ----------------------------------------------------------------- MP4 helpers

def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def _full(kind: bytes, payload: bytes) -> bytes:
    return _box(kind, b"\0\0\0\0" + payload)


def build_mp4(samples: list[bytes], path: Path, *, chunk: int = 1) -> Path:
    """Minimal MP4 whose only track is a djmd metadata track."""
    ftyp = _box(b"ftyp", b"isom\0\0\2\0isomiso2mp41")
    mdat_payload = b"".join(samples)
    mdat_offset = len(ftyp) + 8
    offsets = []
    pos = mdat_offset
    for i in range(0, len(samples), chunk):
        offsets.append(pos)
        pos += sum(len(s) for s in samples[i:i + chunk])
    stsd = _full(b"stsd", struct.pack(">I", 1) + struct.pack(">I4s", 16, b"djmd") + b"\0" * 8)
    stsz = _full(b"stsz", struct.pack(">II", 0, len(samples)) + b"".join(struct.pack(">I", len(s)) for s in samples))
    stsc = _full(b"stsc", struct.pack(">I", 1) + struct.pack(">III", 1, chunk, 1))
    stco = _full(b"stco", struct.pack(">I", len(offsets)) + b"".join(struct.pack(">I", o) for o in offsets))
    stbl = _box(b"stbl", stsd + stsc + stsz + stco)
    mdhd = _full(b"mdhd", struct.pack(">IIII", 0, 0, 30000, 0) + b"\0" * 4)
    hdlr = _full(b"hdlr", b"\0" * 4 + b"meta" + b"\0" * 12 + b"CAM meta\0")
    trak = _box(b"trak", _box(b"mdia", mdhd + hdlr + _box(b"minf", stbl)))
    path.write_bytes(ftyp + _box(b"mdat", mdat_payload) + _box(b"moov", trak))
    return path


def fixture_samples() -> list[bytes]:
    data = FIXTURE.read_bytes()
    out, pos = [], 0
    while pos < len(data):
        n = struct.unpack_from(">I", data, pos)[0]
        out.append(data[pos + 4:pos + 4 + n])
        pos += 4 + n
    return out


# ------------------------------------------------------------ protobuf writer

def _vi(v: int) -> bytes:
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        out.append(b | (0x80 if v else 0))
        if not v:
            return bytes(out)


def _len(field: int, payload: bytes) -> bytes:
    return _vi(field << 3 | 2) + _vi(len(payload)) + payload


def _var(field: int, value: int) -> bytes:
    return _vi(field << 3) + _vi(value)


def _f32(field: int, value: float) -> bytes:
    return _vi(field << 3 | 5) + struct.pack("<f", value)


def _f64(field: int, value: float) -> bytes:
    return _vi(field << 3 | 1) + struct.pack("<d", value)


def synth_sample(index: int, ts_us: int, *, proto: str = "dvtm_ac206.proto", accel=None, quat=None,
                 iso=None, shutter=None, cct=None, gps=None, eis: int | None = 1) -> bytes:
    out = b""
    if index == 0:
        header = _len(1, proto.encode()) + _len(10, b"DJI OsmoAction6")
        clip = _len(1, header) + (_len(9, _var(1, eis)) if eis is not None else b"")
        out += _len(1, clip) + _len(2, _len(3, _f32(3, 29.97)))
    cam = b""
    if iso is not None:
        cam += _len(3, _f32(1, iso))
    if shutter is not None:
        cam += _len(4, _len(1, _vi(shutter[0]) + _vi(shutter[1])))
    if cct is not None:
        cam += _len(6, _var(1, cct))
    if quat is not None:
        cam += _len(9, b"".join(_f32(i + 1, v) for i, v in enumerate(quat)))
    if accel is not None:
        cam += _len(10, b"".join(_f32(i + 2, v) for i, v in enumerate(accel)))
    frame = _len(1, _var(1, index) + _var(2, ts_us)) + _len(2, cam)
    if gps is not None:
        status, lat, lon, alt_mm = gps
        basic = _len(1, _var(1, 1) + _f64(2, lat) + _f64(3, lon)) + _var(2, alt_mm) + _var(3, status)
        frame += _len(4, _len(2, basic))
    return out + _len(3, frame)


def quat_from_matrix(m: np.ndarray) -> tuple[float, float, float, float]:
    """Shepperd's method (w, x, y, z) for a rotation matrix."""
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        return .25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    if m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        return (m[2, 1] - m[1, 2]) / s, .25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    if m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        return (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, .25 * s, (m[1, 2] + m[2, 1]) / s
    s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
    return (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, .25 * s


def camera_pose(psi_deg: float) -> np.ndarray:
    """Body->world (world z down; x north, y east). Body +Y lens, +Z up."""
    p = math.radians(psi_deg)
    y_b = np.array([math.cos(p), math.sin(p), 0.0])
    z_b = np.array([0.0, 0.0, -1.0])
    x_b = np.cross(y_b, z_b)
    return np.column_stack([x_b, y_b, z_b])


@pytest.fixture
def isolated_cache(monkeypatch, tmp_path):
    root = tmp_path / "dji_cache"
    monkeypatch.setattr(telemetry_dji, "get_media_cache_dir", lambda source: root / Path(source).stem)
    return root


# ----------------------------------------------------------------- decoder

def test_real_action6_fixture_decodes_real_samples(tmp_path):
    clip = build_mp4(fixture_samples(), tmp_path / "a6.mp4", chunk=1)
    d = ac20x.parse_ac20x(clip)
    assert d["header"]["proto_file_name"] == "dvtm_ac206.proto"
    assert d["header"]["product_name"] == "DJI OsmoAction6"
    assert d["header"]["eis_status"] == 1
    assert d["sample_count"] == 301 and d["skipped_samples"] == 0
    # Real counts, not just a date: every frame carries ACCL + quaternion.
    assert len(d["accel"]) == 301 and len(d["quaternion"]) == 301
    assert len(d["iso"]) == len(d["shutter_s"]) == len(d["color_temperature_k"]) == 301
    assert len(d["gps"]) == 0 and d["gps_status_counts"] == {1: 301}
    t = d["accel"][:, 0]
    assert t[0] == 0.0 and np.all(np.diff(t) > 0)
    # Frame clock is microseconds: contiguous frames are 1/29.97 s apart.
    assert np.diff(t[1:]) == pytest.approx(np.full(299, 1001 / 30000), abs=2e-6)
    norms = np.linalg.norm(d["quaternion"][:, 1:], axis=1)
    assert norms == pytest.approx(np.ones(301), abs=1e-5)
    g = np.linalg.norm(d["accel"][:, 1:], axis=1)
    assert 5.0 < np.median(g) < 15.0  # m/s², converted from g
    assert set(np.round(1 / d["shutter_s"][:, 1]).astype(int)) <= {25, 30, 50, 60, 100, 120, 200, 240, 400, 500, 800}


def test_multi_sample_chunks_and_cancellation(tmp_path):
    clip = build_mp4(fixture_samples(), tmp_path / "chunked.mp4", chunk=7)
    d = ac20x.parse_ac20x(clip)
    assert len(d["accel"]) == 301
    with pytest.raises(ac20x.Ac20xCancelled):
        ac20x.parse_ac20x(clip, cancel_check=lambda: True)


def test_synthetic_units_rational_shutter_and_remote_gps(tmp_path):
    samples = [synth_sample(i, 1_000_000 + i * 33_367, accel=(0.0, 0.0, 1.0), quat=(1.0, 0.0, 0.0, 0.0),
                            iso=400.0, shutter=(1, 50), cct=5600,
                            gps=(0, 51.1, 17.03, 120_500) if i % 2 == 0 else (1, 0.0, 0.0, 0))
               for i in range(10)]
    d = ac20x.parse_ac20x(build_mp4(samples, tmp_path / "s.mp4"))
    assert d["accel"][0, 1:] == pytest.approx((0.0, 0.0, ac20x.STANDARD_GRAVITY))
    assert d["accel"][1, 0] == pytest.approx(0.033367)
    assert d["shutter_s"][0, 1] == pytest.approx(0.02)
    assert d["color_temperature_k"][0, 1] == 5600
    # Status 1 (invalid) never produces a fix.
    assert len(d["gps"]) == 5 and d["gps"][0, 1:] == pytest.approx((51.1, 17.03, 120.5))


def test_action6_without_motion_channels_reports_none(tmp_path, isolated_cache):
    samples = [synth_sample(i, i * 33_367, iso=100.0, cct=5000) for i in range(5)]
    clip = build_mp4(samples, tmp_path / "noimu.mp4")
    data = telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False)
    assert data["schema"] == "dvtm_ac206" and data["decoder"] == "ac20x"
    assert data["accelerometer_samples"] == [] and data["quaternion_samples"] == []
    assert data["gyroscope_samples"] == []
    assert len(data["iso_samples"]) == 5
    assert data["has_useful_telemetry"] is False
    assert data["quaternion_frame"] is None


# ------------------------------------------------------------- detection

def test_classify_does_not_depend_on_literal_handler_name():
    djmd = {"codec_type": "data", "codec_tag_string": "djmd", "tags": {"handler_name": "Some future name"}}
    assert telemetry_dji._classify_streams([djmd], {}) == "dji_djmd"
    meta = {"codec_type": "data", "codec_tag_string": "[0][0][0][0]", "tags": {"handler_name": "CAM meta"}}
    assert telemetry_dji._classify_streams([meta], {"encoder": "DJI OsmoAction6"}) == "dji_djmd"
    assert telemetry_dji._classify_streams([meta], {"encoder": "Lavf"}) is None
    gpmd = {"codec_type": "data", "codec_tag_string": "gpmd"}
    assert telemetry_dji._classify_streams([djmd, gpmd], {}) == "gopro_gpmf"


def test_probe_uses_same_rule_and_never_negative_caches_ac206(tmp_path, isolated_cache, monkeypatch):
    clip = build_mp4(fixture_samples(), tmp_path / "a6.mp4")
    monkeypatch.setattr(telemetry_dji, "_ffprobe_streams", lambda *a, **k: (
        [{"codec_type": "data", "codec_tag_string": "djmd", "tags": {"handler_name": "CAM meta"}}], {}))
    probe = telemetry_dji.probe_dji_telemetry_capabilities(clip)
    assert probe["is_dji"] and probe["schema"] == "dvtm_ac206"
    assert probe["decoder"] == "ac20x" and probe["has_useful_telemetry"] is None
    assert telemetry_dji._read_cache(clip) is None  # nothing negative persisted
    with pytest.raises(ValueError):
        telemetry_dji._write_capability_cache(clip, "dvtm_ac206")
    assert telemetry_dji.detect_dji_schema(clip) == "dvtm_ac206"


def test_ac103_still_metadata_only_and_not_routed_to_ac20x(tmp_path, isolated_cache, monkeypatch):
    samples = [synth_sample(i, i * 33_367, proto="dvtm_ac103.proto", iso=100.0) for i in range(3)]
    clip = build_mp4(samples, tmp_path / "a2.mp4")
    assert telemetry_dji.detect_dji_schema(clip) == "dvtm_ac103"
    assert not ac20x.is_supported_schema("dvtm_ac103")
    monkeypatch.setattr(telemetry_dji, "_ffprobe_streams", lambda *a, **k: (
        [{"codec_type": "data", "codec_tag_string": "djmd", "tags": {"handler_name": "DJI meta"}}], {}))
    probe = telemetry_dji.probe_dji_telemetry_capabilities(clip)
    assert probe["schema"] == "dvtm_ac103" and probe["has_useful_telemetry"] is False


# ----------------------------------------------------------------- cache

def test_repeated_load_hits_cache_with_identical_samples(tmp_path, isolated_cache):
    clip = build_mp4(fixture_samples(), tmp_path / "a6.mp4")
    cold = telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False)
    warm = telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False)
    again = telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False)
    assert cold["cache_hit"] is False and warm["cache_hit"] is True and again["cache_hit"] is True
    for key in ("accelerometer_samples", "quaternion_samples", "iso_samples", "exposure_samples"):
        assert len(cold[key]) == len(warm[key]) == len(again[key]) == 301
        assert cold[key][-1] == warm[key][-1]
    assert warm["channel_counts"]["accel"] == 301 and warm["channel_counts"]["gyro"] == 0
    assert warm["quaternion_frame"] == telemetry_dji.AC20X_QUATERNION_FRAME
    assert cold["accelerometer_samples"][0][0] == ANCHOR
    meta = telemetry_dji._read_cache(clip)
    assert meta["schema_name"] == "dvtm_ac206" and meta["model"] == "OsmoAction6"
    assert meta["channels"] == ["accel", "quaternion", "iso", "shutter", "color_temperature"]


def test_parser_or_decoder_update_invalidates_cache(tmp_path, isolated_cache, monkeypatch):
    clip = build_mp4(fixture_samples(), tmp_path / "a6.mp4")
    telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False)
    assert telemetry_dji._read_cache(clip) is not None
    monkeypatch.setitem(telemetry_dji._parser_build_cache, "id", "rebuilt-parser-sha256")
    assert telemetry_dji._read_cache(clip) is None
    assert telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False)["cache_hit"] is False
    monkeypatch.setattr(ac20x, "DECODER_VERSION", ac20x.DECODER_VERSION + 1)
    assert telemetry_dji._read_cache(clip) is None


def test_stale_schema1_empty_cache_is_ignored(tmp_path, isolated_cache):
    clip = build_mp4(fixture_samples(), tmp_path / "a6.mp4")
    path = telemetry_dji._cache_path(clip)
    path.parent.mkdir(parents=True, exist_ok=True)
    stat = clip.stat()
    meta = {"schema": 1, "upstream_commit": telemetry_dji.UPSTREAM_COMMIT, "path": str(clip.resolve()),
            "size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "camera": "DJI", "model": "OsmoAction6",
            "camera_metadata": {}, "channels": [], "has_useful_telemetry": None}
    np.savez_compressed(path, gyro=np.empty((0, 4)), accel=np.empty((0, 4)), quaternion=np.empty((0, 5)),
                        meta=np.frombuffer(json.dumps(meta).encode(), dtype=np.uint8))
    data = telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False)
    assert data["cache_hit"] is False and len(data["accelerometer_samples"]) == 301


def test_worker_process_end_to_end(tmp_path):
    clip = build_mp4(fixture_samples(), tmp_path / "a6.mp4")
    env = dict(os.environ, TELEM_CACHE_ROOT=str(tmp_path / "root"), PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, str(REPO / "src" / "telemetry_dji_worker.py"), "--video", str(clip)],
                          capture_output=True, text=True, env=env, timeout=120)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["schema"] == "dvtm_ac206" and result["decoder"] == "ac20x"
    assert result["accel_count"] == 301 and result["quaternion_count"] == 301 and result["gyro_count"] == 0
    assert "DJI_WORKER_STAGE stage=telemetry" in proc.stdout
    assert Path(result["cache_path"]).is_file()


# --------------------------------------------------------------- manager

def test_manager_applies_camera_channels_without_touching_fit_gpx(tmp_path, isolated_cache):
    samples = [synth_sample(i, i * 33_367, accel=(0.0, 0.0, 1.0), quat=(1.0, 0.0, 0.0, 0.0), iso=200.0,
                            shutter=(1, 100), cct=5000, gps=(0, 51.0, 17.0, 0)) for i in range(4)]
    data = telemetry_dji.load_dji_telemetry(build_mp4(samples, tmp_path / "g.mp4"), ANCHOR, use_worker=False)
    manager = TelemetryDataManager()
    manager.fit_data = {"speed_samples": [(ANCHOR, 5.0)]}
    manager.fit_gps_track = [(ANCHOR, 50.0, 19.0)]
    manager.load_dji_telemetry(data)
    assert manager.fit_gps_track == [(ANCHOR, 50.0, 19.0)] and manager.gps_track == []
    assert manager.fit_data["speed_samples"][0][1] == 5.0
    assert len(manager.camera_gps_samples) == 4  # kept apart, not applied
    assert manager.exposure_samples[0][1] == 100 and manager.iso_samples[0][1] == 200.0
    assert manager.quaternion_frame == telemetry_dji.AC20X_QUATERNION_FRAME
    assert len(manager.accelerometer_samples) == 4 and len(manager.accel_z_samples) == 4
    assert manager.camera_channel_counts["gyro"] == 0


def test_lean_uses_real_accelerometer_and_no_fabricated_gyro(tmp_path, isolated_cache):
    clip = build_mp4(fixture_samples(), tmp_path / "a6.mp4")
    manager = TelemetryDataManager()
    manager.load_dji_telemetry(telemetry_dji.load_dji_telemetry(clip, ANCHOR, use_worker=False))
    assert manager.gyroscope_samples == []
    timeline = manager._get_lean_roll_samples("y", 0.0)
    assert len(timeline) == 301 and all(math.isfinite(v) for _, v in timeline)


# --------------------------------------------------------------- compass

def _ride(seconds=420, rate=29.97, mount=30.0, drift_deg_s=0.01):
    """Synthetic ride: heading pattern with turns, camera mounted at +30 deg."""
    t = np.arange(0, seconds, 1 / rate)
    heading = (40 * np.sin(2 * np.pi * t / 90) + 60 * np.sin(2 * np.pi * t / 37) + 0.3 * t) % 360
    yaw = heading + mount + drift_deg_s * t
    quat = np.array([quat_from_matrix(camera_pose(y)) for y in yaw])
    accel = np.array([camera_pose(y).T @ np.array([0, 0, -ac20x.STANDARD_GRAVITY]) for y in yaw])
    return t, heading, quat, accel


def test_dji_quaternion_attitude_tracks_heading_sign_and_rejects_bad_frames():
    t, heading, quat, accel = _ride(seconds=60)
    q = np.column_stack([t, quat])
    a = np.column_stack([t, accel])
    axis, diag = ch.dji_quaternion_attitude(q, a)
    assert diag["method"] == "DJI ac20x quaternion+ACCL"
    assert diag["world_up"] == pytest.approx([0, 0, -1], abs=1e-6)
    rel = ch.wrap180(axis[:, 1] - (heading + 30 + 0.01 * t))
    rel -= rel[0]
    assert np.max(np.abs(ch.wrap180(rel))) < 1e-3  # clockwise, same sign as course
    # Conjugated quaternion (wrong convention) breaks the gravity check.
    bad = q.copy()
    bad[:, 2:] *= -1
    tilt = np.array([camera_pose(0).T @ np.array([0.2, 0.3, -1.0]) for _ in t]) * ac20x.STANDARD_GRAVITY
    axis2, diag2 = ch.dji_quaternion_attitude(bad, np.column_stack([t, tilt]))
    assert axis2 is None and "consistency" in diag2["reason"]
    assert ch.dji_quaternion_attitude(q, np.empty((0, 4)))[0] is None


def _manager_for(clip: Path, t, heading, quat, accel, frame):
    start = ANCHOR.timestamp()
    lat0, lon0 = 51.1, 17.03
    speed_ms = 6.0
    gps_t = np.arange(0, t[-1], 1.0)
    # Each 1 s step travels along the heading at its midpoint (no lag).
    h = np.interp(gps_t + 0.5, t, np.rad2deg(np.unwrap(np.deg2rad(heading))))
    north = np.r_[0, np.cumsum(np.cos(np.deg2rad(h)))[:-1]] * speed_ms
    east = np.r_[0, np.cumsum(np.sin(np.deg2rad(h)))[:-1]] * speed_ms
    lat = lat0 + north / 111_320.0
    lon = lon0 + east / (111_320.0 * math.cos(math.radians(lat0)))
    dt = lambda s: datetime.fromtimestamp(start + s, tz=timezone.utc)
    track = [(dt(s), float(a), float(b)) for s, a, b in zip(gps_t, lat, lon)]
    speed = [(dt(s), speed_ms * 3.6) for s in gps_t]
    clip_ns = SimpleNamespace(path=clip, absolute_start_dt=ANCHOR, local_start_s=0.0,
                              source_duration_s=float(t[-1]) + 1, duration_s=float(t[-1]) + 1)
    return SimpleNamespace(
        timeline=SimpleNamespace(clips=[clip_ns]), gps_track=[], fit_gps_track=track,
        speed_samples=[], fit_data={"speed": speed}, gyroscope_samples=[],
        accelerometer_samples=[(dt(s), tuple(v)) for s, v in zip(t, accel)],
        quaternion_samples=[(dt(s), tuple(v)) for s, v in zip(t, quat)],
        quaternion_frame=frame, fit_path="ride.fit",
        telemetry_sync_offset_s=0.0, telemetry_sync_clip_offsets_s={})


def test_compass_from_dji_quaternion_matches_fit_course(tmp_path):
    clip = build_mp4(fixture_samples()[:2], tmp_path / "a6.mp4")
    t, heading, quat, accel = _ride()
    manager = _manager_for(clip, t, heading, quat, accel, telemetry_dji.AC20X_QUATERNION_FRAME)
    result = ch.prepare_manager_compass(manager, {"compass_reference_source": "fit"}, cache_dir=tmp_path / "c")
    assert result.diagnostics["status"] == "ok", result.diagnostics
    assert result.diagnostics["clips"][0]["method"] == "DJI ac20x quaternion+ACCL"
    probe = np.arange(120, 400, 2.0)
    got = ch.sample_hybrid_axis(result.axis, ANCHOR.timestamp() + probe)
    want = np.interp(probe, t, np.rad2deg(np.unwrap(np.deg2rad(heading)))) % 360
    err = np.abs(ch.wrap180(got - want))
    assert np.isfinite(got).mean() > .9 and np.nanpercentile(err, 95) < 5.0
    # Same inputs again: the prepared result comes from the compass cache.
    again = ch.prepare_manager_compass(manager, {"compass_reference_source": "fit"}, cache_dir=tmp_path / "c")
    assert again.diagnostics["clips"][0]["cache_hit"] is True


def test_compass_reports_precise_reason_for_unverified_quaternion(tmp_path):
    clip = build_mp4(fixture_samples()[:2], tmp_path / "a6.mp4")
    t, heading, quat, accel = _ride(seconds=120)
    manager = _manager_for(clip, t, heading, quat, accel, frame=None)
    result = ch.prepare_manager_compass(manager, {"compass_reference_source": "fit"}, cache_dir=tmp_path / "c")
    reason = result.diagnostics["clips"][0]["reason"]
    assert result.diagnostics["status"] == "unavailable"
    assert f"odczytano GYRO 0, ACCL {len(t)}, kwaternion {len(t)} (nieznana konwencja)" in reason
    assert "wymagane GYRO+ACCL" in reason


def test_snapshot_carries_quaternions_and_frame():
    manager = TelemetryDataManager()
    manager.quaternion_samples = [(ANCHOR, (1.0, 0.0, 0.0, 0.0))]
    manager.quaternion_frame = telemetry_dji.AC20X_QUATERNION_FRAME
    snap = ch.snapshot_manager(manager)
    assert snap.quaternion_samples.shape == (1, 5) and snap.quaternion_frame == manager.quaternion_frame


# ------------------------------------------------------ real hardware files

@pytest.mark.parametrize("clip", ACTION6, ids=["0004", "0005"])
def test_real_action6_file_counts(clip):
    if not clip.is_file():
        pytest.skip("Action 6 recording not available")
    header = ac20x.read_header(clip)
    assert header["proto_file_name"] == "dvtm_ac206.proto"
    d = ac20x.parse_ac20x(clip)
    assert d["skipped_samples"] == 0
    assert len(d["accel"]) == len(d["quaternion"]) == d["sample_count"] > 40_000
    span = d["accel"][-1, 0]
    assert span == pytest.approx((d["sample_count"] - 1) * 1001 / 30000, rel=1e-3)


def test_real_action2_remains_metadata_only():
    if not ACTION2.is_file():
        pytest.skip("Action 2 recording not available")
    assert telemetry_dji.detect_dji_schema(ACTION2) == "dvtm_ac103"
    d = ac20x.parse_ac20x(ACTION2)  # the ac20x field map applied to ac103
    assert len(d["accel"]) == 0 and len(d["quaternion"]) == 0
