"""Reader for DJI Osmo Action 4/5/6 ``djmd`` metadata (``dvtm_ac203/204/206``).

The bundled AdrianEddy/telemetry-parser maps these schemas onto the generic
``dvtm_wm169`` messages, whose ``FrameMetaOfCamera`` has no fields 9/10 and
whose IMU message (frame field 3) is absent in Action recordings, so it
reports camera metadata but no motion samples. This module decodes only the
``djmd`` track: the sample table comes from ``moov`` and only the metadata
samples are read (one bounded read per chunk), never video or audio payload.

Field map (cross-checked with exiftool ``DJI.pm`` and
DaniilDem/dji-telemetry-export ``src/dji.rs`` against real Action 6 samples):

    1.1.1  proto_file_name          1.1.10 product_name
    2.3.3  video frame rate (f32)
    3.1.1  frame number             3.1.2  frame timestamp (microseconds)
    3.2.3.1 ISO (f32)               3.2.4.1 shutter (rational, seconds)
    3.2.6.1 colour temperature (K)  3.2.9.{1..4} attitude quaternion w,x,y,z
    3.2.10.{2..4} accelerometer x,y,z (g)
    3.4.2  remote GPS (only with a paired GPS remote; status 1 = invalid)

No gyroscope field exists in these schemas; none is derived here.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any, Callable

import numpy as np

DECODER_VERSION = 1
SUPPORTED_SCHEMAS = ("dvtm_ac203", "dvtm_ac204", "dvtm_ac206")
STANDARD_GRAVITY = 9.80665


class Ac20xCancelled(RuntimeError):
    pass


def is_supported_schema(schema: str | None) -> bool:
    return str(schema or "").strip().lower().removesuffix(".proto") in SUPPORTED_SCHEMAS


# --------------------------------------------------------------------------- MP4

def _box_header(buf: bytes, off: int) -> tuple[str, int, int]:
    size, kind = struct.unpack_from(">I4s", buf, off)
    header = 8
    if size == 1:
        size = struct.unpack_from(">Q", buf, off + 8)[0]
        header = 16
    elif size == 0:
        size = len(buf) - off
    if size < header:
        raise ValueError("corrupt MP4 box")
    return kind.decode("latin1"), off + header, off + size


def _children(buf: bytes, start: int, end: int):
    off = start
    while off + 8 <= end:
        kind, body, nxt = _box_header(buf, off)
        yield kind, body, min(nxt, end)
        off = nxt


def _read_moov(f) -> bytes:
    f.seek(0, 2)
    size = f.tell()
    off = 0
    while off + 8 <= size:
        f.seek(off)
        head = f.read(16)
        box_size, kind = struct.unpack(">I4s", head[:8])
        header = 8
        if box_size == 1:
            box_size = struct.unpack(">Q", head[8:16])[0]
            header = 16
        elif box_size == 0:
            box_size = size - off
        if box_size < header:
            break
        if kind == b"moov":
            if box_size > 256 * 1024 * 1024:
                raise ValueError("moov box too large")
            f.seek(off + header)
            return f.read(box_size - header)
        off += box_size
    raise ValueError("MP4 has no moov box")


def djmd_sample_table(f) -> tuple[list[int], list[int], int]:
    """Return (offsets, sizes, timescale) of the ``djmd`` track's samples."""
    moov = _read_moov(f)
    for kind, body, end in _children(moov, 0, len(moov)):
        if kind != "trak":
            continue
        boxes: dict[str, tuple[int, int]] = {}

        def walk(a: int, b: int) -> None:
            for k, a2, b2 in _children(moov, a, b):
                if k in ("mdia", "minf", "stbl"):
                    walk(a2, b2)
                else:
                    boxes.setdefault(k, (a2, b2))

        walk(body, end)
        if "stsd" not in boxes or "stsz" not in boxes:
            continue
        sa, _ = boxes["stsd"]
        if moov[sa + 12:sa + 16] != b"djmd":
            continue
        timescale = 0
        if "mdhd" in boxes:
            ma, _ = boxes["mdhd"]
            timescale = struct.unpack_from(">I", moov, ma + (20 if moov[ma] == 1 else 12))[0]
        za, _ = boxes["stsz"]
        uniform, count = struct.unpack_from(">II", moov, za + 4)
        sizes = [uniform] * count if uniform else list(struct.unpack_from(f">{count}I", moov, za + 12))
        if "co64" in boxes:
            ca, _ = boxes["co64"]
            n = struct.unpack_from(">I", moov, ca + 4)[0]
            chunks = struct.unpack_from(f">{n}Q", moov, ca + 8)
        else:
            ca, _ = boxes["stco"]
            n = struct.unpack_from(">I", moov, ca + 4)[0]
            chunks = struct.unpack_from(f">{n}I", moov, ca + 8)
        ra, _ = boxes["stsc"]
        n = struct.unpack_from(">I", moov, ra + 4)[0]
        stsc = [struct.unpack_from(">III", moov, ra + 8 + 12 * i) for i in range(n)]
        offsets: list[int] = []
        entry = 0
        index = 0
        for chunk_no, chunk_off in enumerate(chunks, start=1):
            while entry + 1 < len(stsc) and stsc[entry + 1][0] <= chunk_no:
                entry += 1
            pos = chunk_off
            for _ in range(stsc[entry][1] if stsc else 0):
                if index >= count:
                    break
                offsets.append(pos)
                pos += sizes[index]
                index += 1
        return offsets, sizes[:len(offsets)], timescale
    raise ValueError("MP4 has no djmd track")


# ---------------------------------------------------------------------- protobuf

def _varint(b: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        c = b[i]
        i += 1
        result |= (c & 0x7F) << shift
        if c < 0x80:
            return result, i
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def _fields(b: bytes) -> dict[int, list[Any]]:
    """Single-level wire decode: {field: [value, ...]}; LEN values stay bytes."""
    out: dict[int, list[Any]] = {}
    i = 0
    n = len(b)
    while i < n:
        key, i = _varint(b, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(b, i)
        elif wire == 1:
            value = struct.unpack_from("<d", b, i)[0]
            i += 8
        elif wire == 5:
            value = struct.unpack_from("<f", b, i)[0]
            i += 4
        elif wire == 2:
            length, i = _varint(b, i)
            value = b[i:i + length]
            i += length
        else:
            raise ValueError(f"unsupported wire type {wire}")
        if i > n:
            raise ValueError("truncated protobuf")
        out.setdefault(field, []).append(value)
    return out


def _sub(fields: dict[int, list[Any]], *path: int) -> dict[int, list[Any]] | None:
    current = fields
    for number in path:
        values = current.get(number)
        if not values or not isinstance(values[0], (bytes, bytearray)):
            return None
        current = _fields(values[0])
    return current


def _first(fields: dict[int, list[Any]] | None, number: int) -> Any:
    if not fields:
        return None
    values = fields.get(number)
    return values[0] if values else None


def _text(value: Any) -> str | None:
    return value.decode("utf-8", "replace") if isinstance(value, (bytes, bytearray)) else None


# -------------------------------------------------------------------------- read

def _clip_header(root: dict[int, list[Any]]) -> dict[str, Any]:
    header = _sub(root, 1, 1)
    if not header:
        return {}
    # 1.9.1: ClipMeta field 9, named eis_status by telemetry-parser's schema.
    eis = _first(_sub(root, 1, 9), 1)
    return {
        "proto_file_name": _text(_first(header, 1)),
        "library_proto_version": _text(_first(header, 2)),
        "product_proto_version": _text(_first(header, 3)),
        "product_firmware_version": _text(_first(header, 6)),
        "product_name": _text(_first(header, 10)),
        "video_fps": _first(_sub(root, 2, 3), 3),
        "eis_status": eis if isinstance(eis, int) else None,
    }


def read_header(path: Path | str) -> dict[str, Any]:
    """Decode the first djmd sample (clip header) without touching the rest."""
    with open(path, "rb", buffering=0) as f:
        offsets, sizes, _ = djmd_sample_table(f)
        if not offsets:
            return {}
        f.seek(offsets[0])
        header = _clip_header(_fields(f.read(sizes[0])))
    return {**header, "sample_count": len(offsets)}


def parse_ac20x(
    path: Path | str,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Decode every djmd sample of an Osmo Action 4/5/6 clip.

    Times are seconds relative to the first frame timestamp (camera clock,
    microseconds). Accelerometer is converted g -> m/s² (SportCamHUD canonical);
    the quaternion is stored exactly as the camera wrote it (w, x, y, z).
    """
    path = Path(path)
    accel: list[tuple[float, float, float, float]] = []
    quats: list[tuple[float, float, float, float, float]] = []
    iso: list[tuple[float, float]] = []
    shutter: list[tuple[float, float]] = []
    cct: list[tuple[float, float]] = []
    gps: list[tuple[float, float, float, float]] = []
    header: dict[str, Any] = {}
    gps_status_counts: dict[int, int] = {}
    base_us: int | None = None
    frames = 0
    skipped = 0
    # Unbuffered: every sample is a separate small seek+read scattered over
    # the whole mdat; a read-ahead buffer only adds wasted I/O per sample.
    with open(path, "rb", buffering=0) as f:
        offsets, sizes, timescale = djmd_sample_table(f)
        total = len(offsets)
        index = 0
        while index < total:
            if cancel_check is not None and index % 512 == 0 and cancel_check():
                raise Ac20xCancelled("DJI ac20x parsing cancelled")
            if progress_cb is not None and index % 4096 == 0:
                progress_cb(index, total)
            # One read per run of contiguous samples (a chunk).
            end = index + 1
            while end < total and offsets[end] == offsets[end - 1] + sizes[end - 1] and end - index < 4096:
                end += 1
            f.seek(offsets[index])
            block = f.read(offsets[end - 1] + sizes[end - 1] - offsets[index])
            pos = 0
            for k in range(index, end):
                payload = block[pos:pos + sizes[k]]
                pos += sizes[k]
                try:
                    root = _fields(payload)
                    if not header:
                        header = _clip_header(root)
                    frame = _sub(root, 3)
                    if frame is None:
                        skipped += 1
                        continue
                    stamp_us = _first(_sub(frame, 1), 2)
                    if not isinstance(stamp_us, int):
                        skipped += 1
                        continue
                    if base_us is None:
                        base_us = stamp_us
                    t = (stamp_us - base_us) / 1e6
                    frames += 1
                    cam = _sub(frame, 2)
                    if cam:
                        a = _sub(cam, 10)
                        if a and all(isinstance(_first(a, n), float) for n in (2, 3, 4)):
                            accel.append((t, *(float(_first(a, n)) * STANDARD_GRAVITY for n in (2, 3, 4))))
                        q = _sub(cam, 9)
                        if q and all(isinstance(_first(q, n), float) for n in (1, 2, 3, 4)):
                            comps = tuple(float(_first(q, n)) for n in (1, 2, 3, 4))
                            if all(math.isfinite(c) for c in comps) and any(comps):
                                quats.append((t, *comps))
                        v = _first(_sub(cam, 3), 1)
                        if isinstance(v, float):
                            iso.append((t, v))
                        r = _first(_sub(cam, 4), 1)
                        if isinstance(r, (bytes, bytearray)) and r:
                            # exiftool "rational": two packed varints, num then den.
                            num, j = _varint(r, 0)
                            den, j = _varint(r, j) if j < len(r) else (0, j)
                            if den:
                                shutter.append((t, num / den))
                        v = _first(_sub(cam, 6), 1)
                        if isinstance(v, int):
                            cct.append((t, float(v)))
                    remote = _sub(frame, 4)
                    basic = _sub(remote, 2) if remote else None
                    if basic:
                        status = _first(basic, 3)
                        status = int(status) if isinstance(status, int) else 0
                        gps_status_counts[status] = gps_status_counts.get(status, 0) + 1
                        coords = _sub(basic, 1)
                        if status != 1 and coords:
                            lat, lon = _first(coords, 2), _first(coords, 3)
                            if isinstance(lat, float) and isinstance(lon, float):
                                if (_first(coords, 1) or 0) == 0:
                                    lat, lon = math.degrees(lat), math.degrees(lon)
                                alt_mm = _first(basic, 2)
                                if (math.isfinite(lat) and math.isfinite(lon) and not (lat == 0 and lon == 0)
                                        and -90 <= lat <= 90 and -180 <= lon <= 180):
                                    gps.append((t, lat, lon, (alt_mm / 1000.0) if isinstance(alt_mm, int) else math.nan))
                except (ValueError, IndexError, struct.error):
                    skipped += 1
            index = end
    if progress_cb is not None:
        progress_cb(total, total)

    def arr(rows: list, width: int) -> np.ndarray:
        return np.asarray(rows, dtype=np.float64).reshape(-1, width)

    return {
        "header": header,
        "sample_count": total,
        "frame_count": frames,
        "skipped_samples": skipped,
        "timescale": timescale,
        "accel": arr(accel, 4),
        "quaternion": arr(quats, 5),
        "iso": arr(iso, 2),
        "shutter_s": arr(shutter, 2),
        "color_temperature_k": arr(cct, 2),
        "gps": arr(gps, 4),
        "gps_status_counts": gps_status_counts,
    }
