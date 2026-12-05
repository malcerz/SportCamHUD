"""Insta360 camera telemetry for SportCamHUD (trailer of Insta360 MP4 files).

Insta360 cameras (Ace, Ace Pro, Ace Pro 2, GO, ONE RS, X ...) append a binary
trailer to the MP4: records, a record table and a 72-byte footer that ends with
the magic ``8db42d694ccc418790edff439fe026bf``.  Detection is by that content,
never by the file name or extension.  Only the trailer is read, with seeks from
the end of the file; the multi-gigabyte media data is never loaded.

The record layouts, the per-model IMU orientation table, the lens-profile IMU
rotation and the timestamp rules follow AdrianEddy/telemetry-parser
(``src/insta360``, MIT OR Apache-2.0, commit pinned in ``src.telemetry_dji``),
decoded here straight into NumPy: the bundled parser's ``telemetry()`` and
``normalized_imu()`` build one Python object per IMU sample (about 3 GB for a
25-minute 1000 Hz clip).  The parser itself still confirms the camera type and
model, and the tests compare this decoder with its ``normalized_imu()``.

Verified on Insta360 Ace Pro (firmware v1.0.80) only; other models decode with
the same rules but are reported as not verified.

What an Ace Pro clip holds (measured): IMU (record 3) at 1000 Hz, gyroscope
[deg/s] and accelerometer [g]; per sensor frame shutter time (record 4); per
video frame ISO (AAA data, record 9); GPS (record 7) only with a GPS source
connected.  No temperature, no magnetometer and no camera attitude quaternion
(record 18 is the editor state).  Attitude is therefore fused here.

Axes (verified on an Ace Pro ride against gravity, GPS course and road grade,
see the P10.58C report): after the parser's normalisation, +X is the coded
picture's up, +Y its left and +Z points out of the back (the lens looks along
-Z).  The canonical frame (as DJI Osmo Action: +X right, +Y lens/forward,
+Z up) is taken relative to the DISPLAYED picture, after the MP4 display
rotation, so Lean follows what the viewer sees.

Fusion: complementary filter on SO(3) at 200 Hz.  Gravity from the
accelerometer corrects roll/pitch only while the specific force is near 1 g and
the rate about the vertical is low; in turns the gyroscope carries the
attitude, so a coordinated turn does not pull the lean back to 0 degrees.
Angular velocity is never used as an angle.
"""

from __future__ import annotations

import math
import os
import struct
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from src.telemetry_imu import INSTA360_QUATERNION_FRAME

MAGIC = b"8db42d694ccc418790edff439fe026bf"
FOOTER_SIZE = 32 + 4 + 4 + 32  # padding, extra_size, version, magic
RECORD_HEADER_SIZE = 6  # format(u8) id(u8) size(u32), stored after each record
DECODER_VERSION = 3
VERIFIED_MODELS = frozenset({"Insta360 Ace Pro"})
IMU_OUTPUT_RATE_HZ = 200.0
QUATERNION_OUTPUT_RATE_HZ = 50.0
FUSION_TAU_S = 5.0
FUSION_GATE_YAW_RAD_S = 0.2
FUSION_GATE_G_FRACTION = 0.15
G = 9.80665
MAX_METADATA_RECORD = 1 << 20
MAX_CLIP_S = 48 * 3600.0
IMU_MAX_GAP_S = 0.1
EXPOSURE_MAX_GAP_S = 1.0
AAA_MAX_GAP_MS = 1000.0

REC_METADATA, REC_GYRO, REC_EXPOSURE, REC_GPS, REC_AAA = 1, 3, 4, 7, 9
RECORD_NAMES = {
    0: "Offsets", 1: "Metadata", 2: "Thumbnail", 3: "Gyro", 4: "Exposure", 5: "ThumbnailExt",
    6: "TimelapseTimestamp", 7: "Gps", 8: "StarNum", 9: "AAAData", 10: "Anchors",
    11: "AAASimulation", 12: "ExposureSecondary", 13: "Magnetic", 14: "Euler", 15: "SecGyro",
    16: "Speed", 17: "TBox", 18: "Editor", 24: "TimelapseQuat", 25: "Quaternion",
    51: "OnlineQuaternion", 53: "SensorTemperature",
}
CAMERA_POSTURE_DEG = {0: 0, 1: 90, 2: 180, 3: 270}
GPS_SOURCE_NAMES = {0: "Gsv", 1: "Dashboard", 2: "Remote"}

# telemetry-parser src/insta360/mod.rs, IMU orientation per model.
_ORIENTATION_WITH_OFFSET_V3 = {
    "Insta360 GO 2": "XYZ", "Insta360 GO 3": "XYZ", "Insta360 GO 3S": "yXZ",
    "Insta360 GO Ultra": "YxZ", "Insta360 OneR": "Xyz", "Insta360 OneRS": "Xyz",
    "Insta360 X4": "yzX", "Insta360 X5": "yzX",
}
_ORIENTATION_LEGACY = {
    "Insta360 Go": "xyZ", "Insta360 GO 2": "yXZ", "Insta360 OneR": "yXZ",
    "Insta360 OneRS": "yxz", "Insta360 ONE X2": "xZy",
}

# Parser-normalised axes -> canonical (+X right, +Y forward, +Z up) of the
# CODED picture (no display rotation).
_CODED_FROM_PARSER = np.array([
    [0.0, -1.0, 0.0],   # right   = -Y
    [0.0, 0.0, -1.0],   # forward = -Z
    [1.0, 0.0, 0.0],    # up      = +X
])


class Insta360TrailerError(ValueError):
    """The file ends with the Insta360 magic but its record table is unusable."""


# ── Trailer ────────────────────────────────────────────────────────────────

def read_trailer_footer(path: Path | str) -> dict[str, int] | None:
    """Footer of the Insta360 trailer, or None when the file has none (72 bytes read)."""
    try:
        size = os.path.getsize(path)
        if size < FOOTER_SIZE:
            return None
        with open(path, "rb") as f:
            f.seek(size - FOOTER_SIZE)
            footer = f.read(FOOTER_SIZE)
    except OSError:
        return None
    if len(footer) != FOOTER_SIZE or footer[-32:] != MAGIC:
        return None
    extra_size, version = struct.unpack_from("<II", footer, 32)
    return {"file_size": size, "extra_size": int(extra_size), "version": int(version)}


def has_insta360_trailer(path: Path | str) -> bool:
    return read_trailer_footer(path) is not None


def read_trailer_index(path: Path | str) -> dict[str, Any]:
    """Record table of the trailer; every entry is checked against its own record header.

    Raises :class:`Insta360TrailerError` for a truncated or inconsistent trailer.
    A record whose header disagrees with the table is kept with ``valid=False``
    and is never decoded (as in telemetry-parser).
    """
    footer = read_trailer_footer(path)
    if footer is None:
        raise Insta360TrailerError("no Insta360 trailer")
    size, extra = footer["file_size"], footer["extra_size"]
    if not FOOTER_SIZE + RECORD_HEADER_SIZE <= extra <= size:
        raise Insta360TrailerError(f"trailer size {extra} outside the file")
    extra_start = size - extra
    records: dict[int, dict[str, Any]] = {}
    with open(path, "rb") as f:
        f.seek(size - FOOTER_SIZE - RECORD_HEADER_SIZE)
        head = f.read(RECORD_HEADER_SIZE)
        if len(head) != RECORD_HEADER_SIZE:
            raise Insta360TrailerError("truncated trailer")
        _fmt, rid, rsize = struct.unpack("<BBI", head)
        if rid != 0 or not 0 < rsize <= extra - FOOTER_SIZE - RECORD_HEADER_SIZE:
            raise Insta360TrailerError("no record table at the end of the trailer")
        f.seek(size - FOOTER_SIZE - RECORD_HEADER_SIZE - rsize)
        table = f.read(rsize)
        for pos in range(0, len(table) - 9, 10):
            eid, efmt, esize, eoff = struct.unpack_from("<BBII", table, pos)
            if eid == 0:
                continue
            ok = eoff + esize + RECORD_HEADER_SIZE <= extra
            if ok:
                f.seek(extra_start + eoff + esize)
                rh = f.read(RECORD_HEADER_SIZE)
                ok = len(rh) == RECORD_HEADER_SIZE and struct.unpack("<BBI", rh)[1:] == (eid, esize)
            records[eid] = {"name": RECORD_NAMES.get(eid, f"record_{eid}"), "format": efmt,
                            "offset": extra_start + eoff, "size": esize, "valid": bool(ok)}
    if not records:
        raise Insta360TrailerError("empty record table")
    return {**footer, "extra_start": extra_start, "records": records}


def _read_record(path: Path | str, index: dict[str, Any], rid: int, limit: int | None = None) -> bytes | None:
    rec = index["records"].get(rid)
    if not rec or not rec["valid"] or (limit is not None and rec["size"] > limit):
        return None
    with open(path, "rb") as f:
        f.seek(rec["offset"])
        data = f.read(rec["size"])
    return data if len(data) == rec["size"] else None


# ── Metadata record (protobuf ExtraMetadata, field numbers from telemetry-parser) ──

def _varint(buf: bytes, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if pos >= len(buf) or shift > 63:
            raise ValueError("bad varint")
        b = buf[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, pos
        shift += 7


def _protobuf_fields(buf: bytes) -> dict[int, list[tuple[int, Any]]]:
    fields: dict[int, list[tuple[int, Any]]] = {}
    pos = 0
    while pos < len(buf):
        key, pos = _varint(buf, pos)
        tag, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = _varint(buf, pos)
        elif wire == 1:
            value, pos = buf[pos:pos + 8], pos + 8
        elif wire == 2:
            length, pos = _varint(buf, pos)
            value, pos = buf[pos:pos + length], pos + length
        elif wire == 5:
            value, pos = buf[pos:pos + 4], pos + 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wire}")
        if pos > len(buf):
            raise ValueError("truncated protobuf")
        fields.setdefault(tag, []).append((wire, value))
    return fields


def decode_metadata(buf: bytes) -> dict[str, Any]:
    f = _protobuf_fields(buf)

    def last(tag: int, wire: int) -> Any:
        values = [v for w, v in f.get(tag, ()) if w == wire]
        return values[-1] if values else None

    def text(tag: int) -> str:
        v = last(tag, 2)
        return v.decode("utf-8", errors="replace").strip() if v is not None else ""

    def integer(tag: int, signed: bool = True) -> int | None:
        v = last(tag, 0)
        if v is None:
            return None
        return v - (1 << 64) if signed and v >= (1 << 63) else v

    def double(tag: int) -> float | None:
        v = last(tag, 1)
        return struct.unpack("<d", v)[0] if v is not None and len(v) == 8 else None

    def message(tag: int) -> dict[int, int]:
        v = last(tag, 2)
        if v is None:
            return {}
        return {t: vals[-1][1] for t, vals in _protobuf_fields(v).items() if vals[-1][0] == 0}

    def offsets(tag: int) -> list[float] | None:
        s = text(tag)
        if not s:
            return None
        try:
            return [float(x) for x in s.split("_")]
        except ValueError:
            return None

    gps_sources: list[int] = []
    for wire, v in f.get(35, ()):
        if wire == 0:
            gps_sources.append(int(v))
        elif wire == 2:  # packed
            pos = 0
            while pos < len(v):
                item, pos = _varint(v, pos)
                gps_sources.append(int(item))
    dim = message(19)
    crop = message(27)
    cfg = message(65)
    return {
        "serial_number_present": bool(text(1)),
        "camera_type": text(2),
        "fw_version": text(3),
        "creation_time": integer(7, signed=False),
        "total_time": integer(10, signed=False),
        "hdr_state": integer(15),
        "trigger_source": integer(18),
        "dimension": {"x": dim.get(1), "y": dim.get(2)} if dim else None,
        "frame_rate": integer(20),
        "gamma_mode": text(22),
        "first_frame_timestamp": integer(24),
        "rolling_shutter_time": double(25),
        "window_crop_info": ({"src_width": crop.get(1), "src_height": crop.get(2),
                              "dst_width": crop.get(3), "dst_height": crop.get(4)} if crop else None),
        "gyro_timestamp": double(28),
        "is_has_gyro_timestamp": bool(integer(29)),
        "gps_sources": [GPS_SOURCE_NAMES.get(v, str(v)) for v in gps_sources],
        "first_gps_timestamp": integer(36),
        "is_flowstate_online": bool(integer(42)),
        "is_dewarp": bool(integer(43)),
        "cam_posture_deg": CAMERA_POSTURE_DEG.get(integer(46) or 0, 0),
        "fov_type": integer(47),
        "gyro_type": integer(51),
        "offset_v3": offsets(54),
        "is_raw_gyro": bool(integer(62)),
        "gyro_cfg_info": ({"acc_range": cfg.get(1), "gyro_range": cfg.get(2)} if cfg else None),
    }


def read_metadata(path: Path | str, index: dict[str, Any] | None = None) -> dict[str, Any] | None:
    index = index or read_trailer_index(path)
    buf = _read_record(path, index, REC_METADATA, limit=MAX_METADATA_RECORD)
    if buf is None:
        return None
    try:
        return decode_metadata(buf)
    except (ValueError, struct.error, IndexError):
        return None


def read_camera_info(path: Path | str) -> dict[str, Any] | None:
    """Model, firmware and recording facts for the MP4 inspector (GUI thread).

    Reads the footer, the record table and the ~1 KiB metadata record only.
    The serial number is never returned.
    """
    try:
        index = read_trailer_index(path)
        md = read_metadata(path, index)
    except (Insta360TrailerError, OSError, struct.error):
        return None
    if md is None:
        return None
    model = md["camera_type"] or "Insta360"
    return {
        "model": model,
        "firmware": md["fw_version"],
        "creation_time_local": md["creation_time"],
        "frame_rate": md["frame_rate"],
        "first_gps_timestamp_ms": md["first_gps_timestamp"],
        "gps_sources": md["gps_sources"],
        "flowstate_online": md["is_flowstate_online"],
        "cam_posture_deg": md["cam_posture_deg"],
        "verified_model": model in VERIFIED_MODELS,
        "trailer_version": index["version"],
        "records": sorted(r["name"] for r in index["records"].values()),
    }


# ── Record decoders (layouts from telemetry-parser src/insta360/record.rs) ──

def imu_orientation(model: str, offset_v3: list[float] | None) -> str:
    if offset_v3 is not None and len(offset_v3) >= 20:
        return _ORIENTATION_WITH_OFFSET_V3.get(model, "Xyz")
    return _ORIENTATION_LEGACY.get(model, "yXZ")


def _orient(v: np.ndarray, io: str) -> np.ndarray:
    cols = []
    for ch in io:
        col = v[:, "xyz".index(ch.lower())]
        cols.append(col if ch.isupper() else -col)
    return np.column_stack(cols)


def _lens_rotation(md: dict[str, Any]) -> np.ndarray | None:
    o = md.get("offset_v3") or []
    if len(o) < 21 or not md.get("dimension") or not md.get("window_crop_info"):
        return None
    yaw, pitch, roll = (math.radians(v) for v in (o[6], o[7], o[8]))
    if not (yaw or pitch or roll):
        return None
    sr, cr = math.sin(yaw), math.cos(yaw)
    sp, cp = math.sin(pitch), math.cos(pitch)
    sy, cy = math.sin(roll), math.cos(roll)
    return np.array([
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ])


def _timestamps(raw_ms: np.ndarray, md: dict[str, Any], gyro: bool) -> np.ndarray:
    t = raw_ms - (md.get("first_frame_timestamp") or 0) / 1000.0
    if md.get("is_raw_gyro"):
        t = t / 1000.0
    if gyro and md.get("is_has_gyro_timestamp"):
        t = t - (md.get("gyro_timestamp") or 0.0) / 1000.0
    return t


def regular_clock_mask(t: np.ndarray, max_gap: float, lo: float = -math.inf, hi: float = math.inf,
                       min_run: int = 4) -> np.ndarray:
    """Samples that lie on an increasing clock: inside ``[lo, hi]`` and part of a run
    of at least ``min_run`` samples linked by steps in ``(0, max_gap]``.

    A record cut short inside the file still passes the record-header check,
    but then begins with misaligned bytes of the previous record; their
    "timestamps" are random and are dropped here instead of reaching the HUD.
    On intact data nothing is dropped.
    """
    t = np.asarray(t, dtype=np.float64)
    ok = np.isfinite(t) & (t >= lo) & (t <= hi)
    if len(t) < 2:
        return ok
    d = np.diff(t)
    step = ok[:-1] & ok[1:] & (d > 0.0) & (d <= max_gap)
    edges = np.diff(np.r_[0, step.astype(np.int8), 0])
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)  # steps starts..ends-1
    long_runs = (ends - starts + 1) >= max(2, int(min_run))
    mark = np.zeros(len(t) + 1, dtype=np.int64)
    np.add.at(mark, starts[long_runs], 1)
    np.add.at(mark, ends[long_runs] + 1, -1)
    return np.cumsum(mark[:-1]) > 0


def _sorted_unique(rows: np.ndarray) -> np.ndarray:
    if len(rows) > 1 and np.any(np.diff(rows[:, 0]) <= 0.0):
        rows = rows[np.argsort(rows[:, 0], kind="stable")]
        rows = rows[np.r_[True, np.diff(rows[:, 0]) > 0.0]]
    return rows


def decode_imu(path: Path | str, index: dict[str, Any], md: dict[str, Any]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``t`` [s from the first frame], gyro [deg/s], accel [m/s^2] as telemetry-parser's normalized_imu().

    Samples off the regular IMU clock (damaged record) are left out.
    """
    empty = np.empty((0, 3), dtype=np.float64)
    buf = _read_record(path, index, REC_GYRO)
    if not buf:
        return np.empty(0), empty, empty
    raw = bool(md.get("is_raw_gyro"))
    item = np.dtype([("t", "<u8"), ("v", "<u2" if raw else "<f8", (6,))])
    n = len(buf) // item.itemsize
    arr = np.frombuffer(buf, dtype=item, count=n)
    vals = arr["v"].astype(np.float64)
    if raw:
        vals -= 32768.0
    accel, gyro = vals[:, :3], vals[:, 3:]
    rot = _lens_rotation(md)
    if rot is not None:
        accel, gyro = accel @ rot.T, gyro @ rot.T
    t = _timestamps(arr["t"].astype(np.float64) / 1000.0, md, gyro=True)
    cfg = md.get("gyro_cfg_info") or {}
    if raw:
        gyro = gyro / (32768.0 / float(cfg.get("gyro_range") or 2000.0))       # -> deg/s
        accel = accel / (32768.0 / float(cfg.get("acc_range") or 16.0)) * G     # g -> m/s^2
    else:
        gyro = np.degrees(gyro)                                                  # rad/s -> deg/s
        accel = accel * G
    io = imu_orientation(md.get("camera_type") or "", md.get("offset_v3"))
    keep = regular_clock_mask(t, IMU_MAX_GAP_S, -10.0, MAX_CLIP_S, min_run=16)
    if not keep.all():
        t, gyro, accel = t[keep], gyro[keep], accel[keep]
    return t, _orient(gyro, io), _orient(accel, io)


def decode_exposure(path: Path | str, index: dict[str, Any], md: dict[str, Any]) -> np.ndarray:
    """``[t_s, shutter_s]`` per sensor frame."""
    buf = _read_record(path, index, REC_EXPOSURE)
    if not buf:
        return np.empty((0, 2))
    arr = np.frombuffer(buf, dtype=np.dtype([("t", "<u8"), ("v", "<f8")]), count=len(buf) // 16)
    out = np.column_stack([_timestamps(arr["t"].astype(np.float64) / 1000.0, md, gyro=False),
                           arr["v"].astype(np.float64)])
    keep = regular_clock_mask(out[:, 0], EXPOSURE_MAX_GAP_S, -10.0, MAX_CLIP_S)
    return _sorted_unique(out[keep & np.isfinite(out[:, 1]) & (out[:, 1] > 0) & (out[:, 1] < 60.0)])


def decode_iso(path: Path | str, index: dict[str, Any]) -> np.ndarray:
    """``[t_s, iso]`` per video frame.

    AAA timestamps are milliseconds on another camera clock; entry 0 belongs
    to the first video frame (one entry per frame), so time runs from 0.
    """
    buf = _read_record(path, index, REC_AAA)
    if not buf:
        return np.empty((0, 2))
    arr = np.frombuffer(buf, dtype=np.dtype([("t", "<u4"), ("ev", "<f4"), ("exp", "<f4"), ("stat", "<u4"),
                                             ("luma", "<u4"), ("tmp", "<u4", (7,))]), count=len(buf) // 48)
    if not len(arr):
        return np.empty((0, 2))
    raw_t = arr["t"].astype(np.float64)
    keep = regular_clock_mask(raw_t, AAA_MAX_GAP_MS)
    if not keep.any():
        return np.empty((0, 2))
    luma = arr["luma"].astype(np.int64)
    iso = ((100 * ((luma & 0xFFF80000) >> 19)) >> 6).astype(np.float64)
    t = (raw_t - raw_t[np.argmax(keep)]) / 1000.0
    out = np.column_stack([t, iso])[keep]
    return _sorted_unique(out[out[:, 1] > 0])


def decode_gps(path: Path | str, index: dict[str, Any]) -> np.ndarray:
    """``[unix_s, lat, lon, alt_m, speed_m_s, track_deg]`` of fixes marked acquired ('A')."""
    buf = _read_record(path, index, REC_GPS)
    if not buf:
        return np.empty((0, 6))
    item = np.dtype([("s", "<u8"), ("ms", "<u2"), ("fix", "u1"), ("lat", "<f8"), ("ns", "u1"),
                     ("lon", "<f8"), ("ew", "u1"), ("speed", "<f8"), ("track", "<f8"), ("alt", "<f8")])
    arr = np.frombuffer(buf, dtype=item, count=len(buf) // item.itemsize)
    if not len(arr):
        return np.empty((0, 6))
    lat = np.where(arr["ns"] == ord("S"), -np.abs(arr["lat"]), arr["lat"])
    lon = np.where(arr["ew"] == ord("W"), -np.abs(arr["lon"]), arr["lon"])
    out = np.column_stack([arr["s"].astype(np.float64) + arr["ms"].astype(np.float64) / 1000.0,
                           lat, lon, arr["alt"], arr["speed"], arr["track"]])
    ok = ((arr["fix"] == ord("A")) & np.all(np.isfinite(out[:, :3]), axis=1)
          & (out[:, 0] > 946684800.0) & (out[:, 0] < 4102444800.0)  # 2000..2100
          & (np.abs(lat) <= 90.0) & (np.abs(lon) <= 180.0) & ~((lat == 0.0) & (lon == 0.0)))
    return _sorted_unique(out[ok])


# ── MP4 display rotation (tkhd of the first video track) ──────────────────

def _boxes(f: Any, start: int, end: int):
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size, typ = struct.unpack(">I4s", head)
        hdr = 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                return
            size, hdr = struct.unpack(">Q", ext)[0], 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            return
        yield typ, pos + hdr, pos + size
        pos += size


def read_display_rotation_deg(path: Path | str) -> int | None:
    """Display rotation of the first video track (0/90/180/270), from its tkhd matrix."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            for typ, body, end in _boxes(f, 0, size):
                if typ != b"moov":
                    continue
                for ttyp, tbody, tend in _boxes(f, body, end):
                    if ttyp != b"trak":
                        continue
                    tkhd = hdlr = None
                    for ctyp, cbody, cend in _boxes(f, tbody, tend):
                        if ctyp == b"tkhd":
                            tkhd = cbody
                        elif ctyp == b"mdia":
                            for mtyp, mbody, _mend in _boxes(f, cbody, cend):
                                if mtyp == b"hdlr":
                                    f.seek(mbody + 8)
                                    hdlr = f.read(4)
                    if hdlr != b"vide" or tkhd is None:
                        continue
                    f.seek(tkhd)
                    version = f.read(1)[0]
                    f.seek(tkhd + (52 if version == 1 else 40))
                    a, b = struct.unpack(">ii", f.read(8))
                    angle = math.degrees(math.atan2(b, a)) % 360.0
                    return int(min((0, 90, 180, 270, 360), key=lambda v: abs(v - angle)) % 360)
    except (OSError, struct.error, IndexError):
        return None
    return None


def display_axes(rotation_deg: int) -> np.ndarray:
    """3x3 matrix: parser-normalised IMU vector -> canonical displayed-picture frame.

    The display rotation turns the picture about the lens axis, and right/up
    turn with it.  0 and 180 degrees follow from the verified Ace Pro axes;
    90/270 use the same rule with the tkhd sign convention and are not verified
    on real footage.
    """
    rad = math.radians(rotation_deg % 360)
    c, s = round(math.cos(rad), 12), round(math.sin(rad), 12)
    turn = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])
    return turn @ _CODED_FROM_PARSER


# ── Attitude fusion ────────────────────────────────────────────────────────

def _block_mean(t: np.ndarray, v: np.ndarray, factor: int) -> tuple[np.ndarray, np.ndarray]:
    if factor <= 1:
        return t, v
    n = len(t) // factor * factor
    return (t[:n].reshape(-1, factor).mean(axis=1),
            v[:n].reshape(-1, factor, v.shape[1]).mean(axis=1))


def fuse_attitude(
    t: np.ndarray,
    gyro: np.ndarray,
    accel: np.ndarray,
    tau_s: float = FUSION_TAU_S,
    gate_yaw_rad_s: float = FUSION_GATE_YAW_RAD_S,
    gate_g_fraction: float = FUSION_GATE_G_FRACTION,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Body->world quaternions ``[t, w, x, y, z]`` (world +Z up) from gyro [rad/s] and accel [m/s^2].

    Mahony-type complementary filter: the gyroscope is integrated on SO(3)
    (``q <- q * exp(w dt / 2)``, body rates) and the measured gravity direction
    pulls roll/pitch back with time constant ``tau_s`` while the specific force
    is within ``gate_g_fraction`` of 1 g and the rate about the vertical is
    below ``gate_yaw_rad_s``.  A static gyro bias comes from samples at rest
    when there are enough of them.  Yaw has no absolute reference (no
    magnetometer) and is only relative.
    """
    t = np.asarray(t, dtype=np.float64)
    gyro = np.asarray(gyro, dtype=np.float64)
    accel = np.asarray(accel, dtype=np.float64)
    n = len(t)
    out = np.empty((n, 5), dtype=np.float64)
    if n == 0:
        return out, {"samples": 0}
    gnorm = np.linalg.norm(gyro, axis=1)
    anorm = np.linalg.norm(accel, axis=1)
    still = (gnorm < 0.03) & (np.abs(anorm - G) < 0.3)
    bias = np.median(gyro[still], axis=0) if int(still.sum()) >= 200 else np.zeros(3)

    a0 = accel[: min(n, 200)].mean(axis=0)
    if not np.all(np.isfinite(a0)) or np.linalg.norm(a0) < 1e-6:
        a0 = np.array([0.0, 0.0, 1.0])
    a0 = a0 / np.linalg.norm(a0)
    axis = np.cross(a0, (0.0, 0.0, 1.0))
    sin_a, cos_a = float(np.linalg.norm(axis)), float(a0[2])
    if sin_a < 1e-9:
        qw, qx, qy, qz = (1.0, 0.0, 0.0, 0.0) if cos_a > 0 else (0.0, 1.0, 0.0, 0.0)
    else:
        half = 0.5 * math.atan2(sin_a, cos_a)
        axis = axis / sin_a
        qw = math.cos(half)
        qx, qy, qz = (float(v) * math.sin(half) for v in axis)

    kp = 1.0 / max(1e-3, float(tau_s))
    ki = kp / 30.0
    g_lo, g_hi = G * (1.0 - gate_g_fraction), G * (1.0 + gate_g_fraction)
    bx, by, bz = (float(v) for v in bias)
    ix = iy = iz = 0.0
    lx, ly, lz = (float(v) for v in accel[0])
    prev = float(t[0])
    gated = 0
    tl, gl, al = t.tolist(), gyro.tolist(), accel.tolist()
    sqrt = math.sqrt
    for i in range(n):
        if cancel_check is not None and (i & 0xFFFF) == 0 and cancel_check():
            raise RuntimeError("Insta360 attitude fusion cancelled")
        ti = tl[i]
        dt = ti - prev
        prev = ti
        if not 0.0 < dt <= 0.5:
            dt = 0.0
        gx, gy, gz = gl[i][0] - bx, gl[i][1] - by, gl[i][2] - bz
        ax, ay, az = al[i]
        k = dt / (0.1 + dt) if dt > 0.0 else 1.0
        lx += k * (ax - lx)
        ly += k * (ay - ly)
        lz += k * (az - lz)
        # world up seen in the body: third row of R(q)
        ux = 2.0 * (qx * qz - qw * qy)
        uy = 2.0 * (qy * qz + qw * qx)
        uz = 1.0 - 2.0 * (qx * qx + qy * qy)
        an = sqrt(lx * lx + ly * ly + lz * lz)
        if dt > 0.0 and g_lo < an < g_hi and abs(gx * ux + gy * uy + gz * uz) < gate_yaw_rad_s:
            nx, ny, nz = lx / an, ly / an, lz / an
            ex, ey, ez = ny * uz - nz * uy, nz * ux - nx * uz, nx * uy - ny * ux
            ix += ki * ex * dt
            iy += ki * ey * dt
            iz += ki * ez * dt
            gx += kp * ex
            gy += kp * ey
            gz += kp * ez
            gated += 1
        gx += ix
        gy += iy
        gz += iz
        hx, hy, hz = 0.5 * gx * dt, 0.5 * gy * dt, 0.5 * gz * dt
        qw, qx, qy, qz = (
            qw - qx * hx - qy * hy - qz * hz,
            qx + qw * hx + qy * hz - qz * hy,
            qy + qw * hy - qx * hz + qz * hx,
            qz + qw * hz + qx * hy - qy * hx,
        )
        norm = sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
        qw, qx, qy, qz = qw / norm, qx / norm, qy / norm, qz / norm
        out[i, 0] = ti
        out[i, 1] = qw
        out[i, 2] = qx
        out[i, 3] = qy
        out[i, 4] = qz
    return out, {
        "samples": n, "gravity_corrected_fraction": round(gated / n, 4),
        "static_bias_rad_s": [round(float(v), 6) for v in bias],
        "static_samples": int(still.sum()), "tau_s": tau_s,
        "gate_yaw_rad_s": gate_yaw_rad_s, "gate_g_fraction": gate_g_fraction,
    }


# ── Whole clip ─────────────────────────────────────────────────────────────

def parse_insta360(
    source: Path | str,
    parser_module: Any = None,
    stage_cb: Callable[[str, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Canonical camera data in the camera adapter's contract (``src.telemetry_dji``)."""
    def stage(name: str, edge: str) -> None:
        if stage_cb is not None:
            stage_cb(name, edge)

    source = Path(source)
    timings: dict[str, float] = {}

    stage("parser_init", "start")
    t0 = time.perf_counter()
    index = read_trailer_index(source)
    md = read_metadata(source, index)
    if md is None:
        raise Insta360TrailerError("Insta360 metadata record missing or unreadable")
    rotation = read_display_rotation_deg(source)
    timings["trailer_index_ms"] = (time.perf_counter() - t0) * 1000.0
    parser_check: dict[str, Any] = {"used": parser_module is not None}
    if parser_module is not None:
        t0 = time.perf_counter()
        try:
            parser = parser_module.Parser(str(source))
            parser_check.update(camera=parser.camera, model=parser.model)
        except Exception as exc:  # damaged record: the own decoder reads only valid records
            parser_check["error"] = str(exc) or exc.__class__.__name__
        timings["parser_init_ms"] = (time.perf_counter() - t0) * 1000.0
        if parser_check.get("camera") not in (None, "Insta360"):
            raise RuntimeError(f"Expected Insta360 metadata, parser reported {parser_check['camera']!r}")
    stage("parser_init", "end")

    stage("telemetry", "start")
    t0 = time.perf_counter()
    t_imu, gyro_deg, accel_n = decode_imu(source, index, md)
    shutter = decode_exposure(source, index, md)
    iso = decode_iso(source, index)
    gps = decode_gps(source, index)
    timings["decode_ms"] = (time.perf_counter() - t0) * 1000.0
    stage("telemetry", "end")

    stage("convert", "start")
    t0 = time.perf_counter()
    model = md["camera_type"] or (parser_check.get("model") or "Insta360")
    rotation_deg = rotation if rotation is not None else md["cam_posture_deg"]
    axes = display_axes(rotation_deg)
    finite = np.isfinite(t_imu) & np.all(np.isfinite(gyro_deg), axis=1) & np.all(np.isfinite(accel_n), axis=1)
    t_imu, gyro_deg, accel_n = t_imu[finite], gyro_deg[finite], accel_n[finite]
    if len(t_imu) > 1 and np.any(np.diff(t_imu) <= 0):
        order = np.argsort(t_imu, kind="stable")
        t_imu, gyro_deg, accel_n = t_imu[order], gyro_deg[order], accel_n[order]
        keep = np.r_[True, np.diff(t_imu) > 0.0]
        t_imu, gyro_deg, accel_n = t_imu[keep], gyro_deg[keep], accel_n[keep]
    gyro_c = np.radians(gyro_deg) @ axes.T
    accel_c = accel_n @ axes.T
    imu_rate = float(1.0 / np.median(np.diff(t_imu))) if len(t_imu) > 1 else 0.0
    factor = max(1, int(round(imu_rate / IMU_OUTPUT_RATE_HZ))) if imu_rate > 0 else 1
    td, gd = _block_mean(t_imu, gyro_c, factor)
    _, ad = _block_mean(t_imu, accel_c, factor)
    del gyro_c, accel_c
    timings["convert_ms"] = (time.perf_counter() - t0) * 1000.0
    stage("convert", "end")

    stage("fusion", "start")
    t0 = time.perf_counter()
    if len(td) >= 10:
        quat, fusion = fuse_attitude(td, gd, ad, cancel_check=cancel_check)
        q_step = max(1, int(round((imu_rate / factor) / QUATERNION_OUTPUT_RATE_HZ)))
        quat = quat[::q_step]
    else:
        quat, fusion = np.empty((0, 5)), {"samples": 0}
    timings["fusion_ms"] = (time.perf_counter() - t0) * 1000.0
    stage("fusion", "end")

    gyro = np.column_stack([td, gd]) if len(td) else np.empty((0, 4))
    accel = np.column_stack([td, ad]) if len(td) else np.empty((0, 4))
    raw_counts = {
        "imu": int(len(t_imu)), "exposure": int(len(shutter)), "iso": int(len(iso)), "gps_acquired": int(len(gps)),
    }
    item_sizes = {REC_GYRO: 20 if md["is_raw_gyro"] else 56, REC_EXPOSURE: 16, REC_AAA: 48}
    records_in_file = {rid: index["records"][rid]["size"] // size
                       for rid, size in item_sizes.items() if index["records"].get(rid, {}).get("valid")}
    rejected = {
        name: records_in_file[rid] - kept for name, rid, kept in (
            ("imu", REC_GYRO, int(finite.sum())), ("exposure", REC_EXPOSURE, len(shutter)), ("iso", REC_AAA, len(iso)))
        if rid in records_in_file and records_in_file[rid] - kept > 0
    }
    metadata = {
        "proto": "insta360_trailer",
        "model": model,
        "firmware": md["fw_version"],
        "creation_time_local": md["creation_time"],
        "total_time_s": md["total_time"],
        "first_frame_timestamp_us": md["first_frame_timestamp"],
        "gyro_timestamp_ms": md["gyro_timestamp"] if md["is_has_gyro_timestamp"] else None,
        "first_gps_timestamp_ms": md["first_gps_timestamp"],
        "gps_sources": md["gps_sources"],
        "frame_rate": md["frame_rate"],
        "dimension": md["dimension"],
        "rolling_shutter_ms": md["rolling_shutter_time"],
        "cam_posture_deg": md["cam_posture_deg"],
        "display_rotation_deg": rotation,
        "flowstate_online": md["is_flowstate_online"],
        "dewarp": md["is_dewarp"],
        "gamma_mode": md["gamma_mode"],
        "is_raw_gyro": md["is_raw_gyro"],
        "imu_range": md["gyro_cfg_info"],
        "imu_orientation": imu_orientation(md["camera_type"], md["offset_v3"]),
        "lens_imu_rotation_ypr_deg": (md["offset_v3"][6:9] if _lens_rotation(md) is not None else None),
        "serial_number_present": md["serial_number_present"],
        "verified_model": model in VERIFIED_MODELS,
        "parser_check": parser_check,
        "trailer_version": index["version"],
        "trailer_records": {r["name"]: {"size": r["size"], "valid": r["valid"]}
                            for r in index["records"].values()},
        "raw_counts": raw_counts,
        "rejected_samples": rejected,
        "invalid_records": sorted(r["name"] for r in index["records"].values() if not r["valid"]),
        "imu_rate_hz": round(imu_rate, 3),
        "imu_output_rate_hz": round(imu_rate / factor, 3) if imu_rate else None,
        "imu_time_range_s": [float(t_imu[0]), float(t_imu[-1])] if len(t_imu) else None,
        "fusion": fusion,
        "axes": {"frame": INSTA360_QUATERNION_FRAME, "parser_to_display": axes.round(6).tolist()},
        "units": {"gyro": "rad/s", "accel": "m/s^2", "quaternion": "w,x,y,z body->world, world +Z up",
                  "iso": "ISO", "shutter_s": "s", "gps": "unix s, deg, deg, m, m/s, deg",
                  "time": "s from the first video frame (telemetry-parser clock)"},
        "not_recorded": [name for name, present in (
            ("gps", len(gps) > 0), ("temperature", False), ("magnetometer", False),
            ("camera_quaternion", False)) if not present],
        "origin": f"Insta360 trailer, src.telemetry_insta360 v{DECODER_VERSION} (telemetry-parser rules)",
    }
    data = {
        "gyro": gyro, "accel": accel, "quaternion": quat,
        "iso": iso, "shutter_s": shutter,
        "color_temperature_k": np.empty((0, 2), dtype=np.float64),
        "gps": np.empty((0, 4), dtype=np.float64),
        "camera_gps_abs": gps,
        "camera": "Insta360", "model": model.replace("Insta360 ", "") or None,
        "camera_metadata": metadata, "cache_hit": False,
        "schema_name": "insta360_trailer_v%d" % index["version"],
        "quaternion_frame": INSTA360_QUATERNION_FRAME if len(quat) else None,
        "decoder": "insta360",
        "_timings_ms": timings,
    }
    data["channels"] = [name for name, key in (
        ("gyro", "gyro"), ("accel", "accel"), ("quaternion", "quaternion"),
        ("iso", "iso"), ("shutter", "shutter_s"), ("gps", "camera_gps_abs")) if len(data[key])]
    data["has_useful_telemetry"] = bool(len(gyro) or len(accel))
    return data
