"""Optional, versioned CORI/GRAV reader; never changes the production GPMF DLL.

Quaternions retain GoPro's w,x,y,z order. STMP and actual block lengths define
the sample grid; the existing native gyro first sample is the file-time origin.
Only the compass hybrid mode requests this data.
"""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import tempfile
import threading
import zipfile
from collections import OrderedDict
from datetime import timezone
from pathlib import Path

import numpy as np

from src.telemetry_gpmf_new import parse_gpmf_tree, find_gpmf_stream_index, decode_complex_type, decode_gpmf, _gps9_datetime

READER_VERSION = 1


def source_fingerprint(path):
    p = Path(path).resolve()
    st = p.stat()
    return (str(p), st.st_size, st.st_mtime_ns)


def _numeric(node, scale):
    types = {"s": ">i2", "S": ">u2", "l": ">i4", "L": ">u4", "f": ">f4", "d": ">f8"}
    if node.type_char not in types or not isinstance(node.value, bytes):
        return None
    values = np.frombuffer(node.value, dtype=types[node.type_char]).astype(np.float64)
    values = values.reshape(node.repeat, -1)
    return values / np.asarray(scale or 1.0)


def _read_exact(stream, size):
    chunks = []
    while size:
        part = stream.read(size)
        if not part:
            raise ValueError("Truncated GPMF block")
        chunks.append(part)
        size -= len(part)
    return b"".join(chunks)


def _get_orientation_cache_paths(path, start_ts=0.0, cache_dir=None):
    from src.telemetry_cache_manager import get_cache_root
    default_cache = get_cache_root()
    folder = Path(cache_dir or default_cache / "compass_orientation")
    folder.mkdir(parents=True, exist_ok=True)

    file_fp = source_fingerprint(path)
    file_signature = {"source": file_fp, "version": READER_VERSION}
    file_key = hashlib.sha256(json.dumps(file_signature, sort_keys=True).encode()).hexdigest()
    target_v2 = folder / f"{file_key}_rel.npz"

    legacy_sig = {"source": file_fp, "start_ts": float(start_ts), "version": READER_VERSION}
    legacy_key = hashlib.sha256(json.dumps(legacy_sig, sort_keys=True).encode()).hexdigest()
    target_legacy = folder / f"{legacy_key}.npz"

    return folder, target_v2, target_legacy, file_signature, legacy_sig


def _parse_and_cache_stream(stream, path, start_ts, folder, target_v2, file_signature, legacy_sig):
    blocks = {"CORI": [], "GRAV": []}
    gps_quality = []
    seen = set()
    origins = []
    meta_streams = {}
    while True:
        header = stream.read(8)
        if not header:
            break
        if len(header) != 8:
            raise ValueError("Truncated GPMF header")
        _key, _typ, size, repeat = struct.unpack(">4scBH", header)
        length = size * repeat
        payload = _read_exact(stream, (length + 3) & ~3)
        for device in parse_gpmf_tree(header + payload):
            for s in device.children:
                if s.key != "STRM":
                    continue
                children = {n.key: n for n in s.children}
                seen.update(children)
                stamp = children.get("STMP")
                if stamp is None:
                    continue
                stmp = float(stamp.value)
                for family in ("GYRO", "ACCL"):
                    if family in children:
                        origins.append(stmp)
                        meta_streams.setdefault(family, {
                            k: children[k].value for k in ("ORIN", "ORIO", "SIUN") if k in children})
                for family in blocks:
                    if family not in children:
                        continue
                    scale = children.get("SCAL")
                    values = _numeric(children[family], scale.value if scale else 1.0)
                    if values is not None:
                        blocks[family].append((stmp, values))
                if "GPS9" in children and "TYPE" in children:
                    node = children["GPS9"]
                    values = decode_complex_type(children["TYPE"].value, node.value)
                    scale = children["SCAL"].value
                    for raw in values:
                        vals = np.asarray(raw, dtype=float) / np.asarray(scale)
                        dt = _gps9_datetime(vals[5], vals[6])
                        if dt is not None:
                            ts = dt.replace(tzinfo=timezone.utc).timestamp() if dt.tzinfo is None else dt.timestamp()
                            gps_quality.append((ts, vals[7], vals[8]))

    origin = min(origins) if origins else None
    return _build_and_cache(blocks, gps_quality, origin, seen, meta_streams, start_ts,
                            folder, target_v2, file_signature, legacy_sig)


def _build_and_cache(blocks, gps_quality, origin, seen, meta_streams, start_ts,
                     folder, target_v2, file_signature, legacy_sig):
    """Time grid, metadata and cache file; the only place for every reader (native, FFmpeg, bytes)."""
    result = {}
    rel_store = {}
    for family, items in blocks.items():
        if not items or origin is None:
            continue
        rel_rows = []
        rows = []
        previous_step = None
        for i, (stamp, values) in enumerate(items):
            step = (items[i+1][0] - stamp) / len(values) if i+1 < len(items) else previous_step
            if step is None or step <= 0:
                continue
            previous_step = step
            rel_t = (stamp - origin + np.arange(len(values)) * step) * 1e-6
            rel_rows.append(np.column_stack((rel_t, values)))
            times = start_ts + rel_t
            rows.append(np.column_stack((times, values)))
        if rel_rows:
            rel_store[family] = np.concatenate(rel_rows)
            result[family] = np.concatenate(rows)
    if len(gps_quality):
        result["GPS_QUALITY"] = np.asarray(gps_quality, dtype=float)
        rel_store["GPS_QUALITY"] = result["GPS_QUALITY"]
    has_cori = bool(len(rel_store.get("CORI", [])))
    has_grav = bool(len(rel_store.get("GRAV", [])))
    metadata = {
        "signature": file_signature,
        "legacy_signature": legacy_sig,
        "time_mode": "relative",
        "has_cori": has_cori,
        "has_grav": has_grav,
        "present_channels": sorted(seen),
        "streams": meta_streams,
        "origin_stmp_us": origin,
        "cache_hit": False,
        "status": "ok" if (has_cori or has_grav) else "no_cori_grav",
    }
    with tempfile.NamedTemporaryFile(suffix=".npz", dir=folder, delete=False) as handle:
        temp = Path(handle.name)
    try:
        np.savez(temp, **rel_store, metadata=json.dumps(metadata))
        temp.replace(target_v2)
    finally:
        temp.unlink(missing_ok=True)
    return result, metadata


# Orientation blocks of clips parsed by the native module in this process, waiting for the compass.
_PENDING_LIMIT = 8
_pending_native: OrderedDict = OrderedDict()
_pending_lock = threading.Lock()


def offer_native_orientation(path, raw):
    """Keep CORI/GRAV of the native telemetry pass until read_orientation consumes it (no file I/O)."""
    if not raw or not raw.get("supported"):
        return
    try:
        key = source_fingerprint(path)
    except OSError:
        return
    with _pending_lock:
        _pending_native[key] = raw
        _pending_native.move_to_end(key)
        while len(_pending_native) > _PENDING_LIMIT:
            _pending_native.popitem(last=False)


def _take_native_orientation(path):
    with _pending_lock:
        return _pending_native.pop(source_fingerprint(path), None)


def _gps9_timestamps(days, seconds):
    """Vectorised _gps9_datetime(...).timestamp(): the same microsecond grid; NaN = rejected."""
    out = np.full(len(days), np.nan)
    ok = np.isfinite(days) & np.isfinite(seconds)
    ok &= (days >= 0.0) & (days < 1e6) & (seconds >= 0.0) & (seconds < 86400.0)
    whole = ok & (days == np.floor(days))
    micros = days[whole] * 86_400_000_000.0 + np.rint(seconds[whole] * 1e6)
    out[whole] = (946_684_800_000_000.0 + micros) / 1e6
    for i in np.flatnonzero(ok & ~whole):  # fractional day: keep timedelta's own rounding
        out[i] = _gps9_datetime(float(days[i]), float(seconds[i])).replace(tzinfo=timezone.utc).timestamp()
    return out


def _cache_native_orientation(raw, start_ts, folder, target_v2, file_signature, legacy_sig):
    blocks = {"CORI": [], "GRAV": []}
    for family in blocks:
        if family in raw:
            stamps, counts, values = raw[family]
            blocks[family] = list(zip(stamps.tolist(), np.split(values, np.cumsum(counts)[:-1])))
    quality = raw["gps_quality"]
    if len(quality):
        ts = _gps9_timestamps(quality[:, 0], quality[:, 1])
        quality = np.column_stack((ts, quality[:, 2], quality[:, 3]))[np.isfinite(ts)]
    meta_streams = {}
    for family, key, value in raw["tags"]:
        stream = meta_streams.setdefault(family, {})
        if key:
            stream[key] = decode_gpmf("c", len(value), value)
    seen = {key.decode("ascii", errors="ignore") for key in raw["seen"]}
    return _build_and_cache(blocks, quality, raw["origin_stmp_us"], seen, meta_streams, start_ts,
                            folder, target_v2, file_signature, legacy_sig)


def _read_native_orientation(path, start_ts, folder, target_v2, file_signature, legacy_sig):
    """CORI/GRAV from the native parser: the telemetry pass if it ran, else a CORI/GRAV-only read.

    Returns None when the module or the file layout is not supported; the FFmpeg reader then decides.
    """
    from src.project_load_log import is_load_logging_active, load_span, record_mp4_open, record_parser
    from src.telemetry_native_gpmf import compass_native_module
    native = compass_native_module()
    if native is None:
        return None
    raw = _take_native_orientation(path)
    single_pass = raw is not None
    with load_span("Compass", "orientation.native", file=Path(str(path)).name, single_pass=single_pass):
        if raw is None:
            if is_load_logging_active():
                record_mp4_open(path, "telemetry_compass_orientation.read_orientation",
                                "extract_cori_grav_gpmf", parser="native_cpp(sc_h_gpmf_native)")
            raw = native.extract_orientation(str(path))
        if not raw.get("supported"):
            return None
        result, metadata = _cache_native_orientation(raw, start_ts, folder, target_v2, file_signature, legacy_sig)
    if is_load_logging_active():
        counts = {k: len(result.get(k, ())) for k in ("CORI", "GRAV")}
        record_parser("Compass/IMU", "native_cpp(sc_h_gpmf_native)", samples=sum(counts.values()),
                      detail=f"CORI={counts['CORI']} GRAV={counts['GRAV']} status={metadata.get('status')} "
                             f"single_pass={single_pass}")
    return result, metadata


def populate_orientation_cache_from_bytes(data: bytes, path: str | Path, *, cache_dir=None) -> tuple[dict[str, np.ndarray], dict]:
    """Populate versioned orientation cache (target_v2) directly from in-memory GPMF payload.

    Enables true single-pass extraction during initial GPMF loading without spawning
    a second FFmpeg process or re-reading the MP4 file from disk.
    """
    if not data:
        return {}, {"status": "no_data", "cache_hit": False}
    folder, target_v2, target_legacy, file_signature, legacy_sig = _get_orientation_cache_paths(path, 0.0, cache_dir=cache_dir)
    if target_v2.exists():
        return read_orientation(path, 0.0, cache_dir=cache_dir)
    import io
    stream = io.BytesIO(data)
    try:
        return _parse_and_cache_stream(stream, path, 0.0, folder, target_v2, file_signature, legacy_sig)
    except Exception as exc:
        return {}, {"status": "error", "error": str(exc), "cache_hit": False}


def read_orientation(path, start_ts, *, cache_dir=None, ffmpeg=None, ffprobe=None):
    import time as _t
    from src.project_load_log import (
        is_load_logging_active, load_span, record_cache_event,
        record_mp4_open, record_parser, record_subprocess,
    )
    _active = is_load_logging_active()
    _t0 = _t.perf_counter()
    root = Path(__file__).resolve().parents[1]
    folder, target_v2, target_legacy, file_signature, legacy_sig = _get_orientation_cache_paths(path, start_ts, cache_dir=cache_dir)

    # 1. Check relative cache (single pass hit)
    if target_v2.exists():
        try:
            with load_span("Cache", "compass_orientation.read_cache", file=Path(str(path)).name):
                with np.load(target_v2, allow_pickle=False) as archive:
                    meta = json.loads(str(archive["metadata"]))
                    result = {}
                    for k in archive.files:
                        if k != "metadata":
                            arr = archive[k]
                            if k in ("CORI", "GRAV") and meta.get("time_mode") == "relative" and len(arr):
                                result[k] = np.column_stack((arr[:, 0] + float(start_ts), arr[:, 1:]))
                            else:
                                result[k] = arr
            meta["cache_hit"] = True
            if _active:
                record_cache_event(
                    "compass_orientation", "HIT", source=str(path),
                    wall_ms=(_t.perf_counter() - _t0) * 1000.0, detail="relative_v2",
                )
            return result, meta
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            if _active:
                record_cache_event("compass_orientation", "INVALIDATED", source=str(path), detail="corrupt_v2")
            pass

    # 2. Check legacy cache
    if target_legacy.exists():
        try:
            with load_span("Cache", "compass_orientation.read_legacy_cache", file=Path(str(path)).name):
                with np.load(target_legacy, allow_pickle=False) as archive:
                    result = {k: archive[k] for k in archive.files if k != "metadata"}
                    meta = json.loads(str(archive["metadata"]))
            meta["cache_hit"] = True
            if _active:
                record_cache_event(
                    "compass_orientation", "HIT", source=str(path),
                    wall_ms=(_t.perf_counter() - _t0) * 1000.0, detail="legacy",
                )
            return result, meta
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            pass

    if _active:
        record_cache_event("compass_orientation", "MISS", source=str(path))

    if ffmpeg is None and ffprobe is None:
        native_result = _read_native_orientation(path, start_ts, folder, target_v2, file_signature, legacy_sig)
        if native_result is not None:
            if _active:
                record_cache_event("compass_orientation", "WRITE", source=str(path),
                                   detail=f"status={native_result[1].get('status')}")
            return native_result

    ffmpeg = str(ffmpeg or root / "runtime/common/ffmpeg/ffmpeg.exe")
    ffprobe = str(ffprobe or root / "runtime/common/ffmpeg/ffprobe.exe")
    index = find_gpmf_stream_index(path, ffprobe)
    if index is None:
        meta = {"status": "no_gpmf", "cache_hit": False, "signature": file_signature, "has_cori": False, "has_grav": False}
        with tempfile.NamedTemporaryFile(suffix=".npz", dir=folder, delete=False) as handle:
            temp = Path(handle.name)
        try:
            np.savez_compressed(temp, metadata=json.dumps(meta))
            temp.replace(target_v2)
        finally:
            temp.unlink(missing_ok=True)
        return {}, meta

    # stderr cannot fill a pipe while Python consumes the binary stdout.
    if _active:
        record_mp4_open(path, "telemetry_compass_orientation.read_orientation", "extract_cori_grav_gpmf", parser="ffmpeg+python")
    _t_ff_ns = _t.perf_counter_ns()
    with load_span("Compass", "orientation.ffmpeg_extract_parse", file=Path(str(path)).name):
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen([ffmpeg, "-v", "error", "-i", str(path), "-map", f"0:{index}",
                                        "-c", "copy", "-f", "data", "pipe:1"],
                                       stdout=subprocess.PIPE, stderr=errors, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            code = 0
            try:
                result, metadata = _parse_and_cache_stream(process.stdout, path, start_ts, folder, target_v2, file_signature, legacy_sig)
                code = process.wait()
                if code:
                    errors.seek(0)
                    raise ValueError(errors.read().decode(errors="replace")[-1000:])
            finally:
                process.stdout.close()
                if process.poll() is None:
                    process.kill()
                    process.wait()
                if _active:
                    record_subprocess(
                        ffmpeg, "compass_cori_grav_extract",
                        (_t.perf_counter_ns() - _t_ff_ns) / 1_000_000.0,
                        rc=code, target=str(path), t_start_ns=_t_ff_ns,
                    )
    if _active:
        cori_n = len(result.get("CORI", ()))
        grav_n = len(result.get("GRAV", ()))
        record_parser(
            "Compass/IMU", "ffmpeg+python(telemetry_compass_orientation)",
            samples=cori_n + grav_n,
            detail=f"CORI={cori_n} GRAV={grav_n} status={metadata.get('status')}",
        )
        record_cache_event("compass_orientation", "WRITE", source=str(path), detail=f"status={metadata.get('status')}")
    return result, metadata
