"""Telemetry data extraction, interpolation, and smoothing functions.

Handles parsing ExifTool JSON records, extracting speed/altitude/track/ISO/exposure/
temperature samples, interpolation between timestamps, and smoothing algorithms.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
import time as _time
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

try:
    import orjson
except ImportError:
    orjson = None


class _ProgressReporter:
    """Throttle extractor progress without adding a callback per sample."""
    def __init__(self, callback: Optional[Callable[[int, int], None]], total: int) -> None:
        self.callback = callback
        self.total = max(1, total)
        self.last_done = -1
        self.last_time = 0.0

    def __call__(self, done: int, force: bool = False) -> None:
        if self.callback is None:
            return
        now = _time.monotonic()
        if force or done >= self.total or now - self.last_time >= 0.12 or done * 100 // self.total != self.last_done * 100 // self.total:
            self.last_time = now
            self.last_done = done
            self.callback(min(done, self.total), self.total)


# ── JSON / helpers ──────────────────────────────────────────────────────────


def json_loads(text: str) -> Any:
    """Convenience alias for test monkeypatching."""
    return json.loads(text)


def load_json_with_fallback(
    path: Path,
    profile_cb: Optional[Callable[[str, float, Path], None]] = None,
) -> Any:
    """Load a JSON file trying multiple encodings.

    ``profile_cb`` is optional so the loading pipeline can distinguish file
    I/O from JSON parsing without adding per-record diagnostics.
    """
    last_error = None
    for enc in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "cp1252"):
        try:
            read_t0 = _time.perf_counter() if profile_cb else 0.0
            text = path.read_text(encoding=enc)
            if profile_cb:
                profile_cb("json_file_read", _time.perf_counter() - read_t0, path)
            parse_t0 = _time.perf_counter() if profile_cb else 0.0
            value = json.loads(text)
            if profile_cb:
                profile_cb("json_parse", _time.perf_counter() - parse_t0, path)
            return value
        except Exception as e:
            last_error = e
    raise RuntimeError(
        f"Failed to read JSON from: {path}\nLast error: {last_error}"
    )


# ── Record flattening ───────────────────────────────────────────────────────


def flatten_value(prefix: str, value: Any, out: dict[str, Any]) -> None:
    """Recursively flatten a nested dict/list structure into dot-separated keys."""
    if isinstance(value, dict):
        for k, v in value.items():
            nk = f"{prefix}.{k}" if prefix else str(k)
            flatten_value(nk, v, out)
    elif isinstance(value, list):
        if value and all(not isinstance(x, (dict, list)) for x in value):
            out[prefix] = " ".join(str(x) for x in value)
        else:
            for i, v in enumerate(value):
                flatten_value(f"{prefix}[{i}]", v, out)
    else:
        out[prefix] = value


def flatten_record(rec: Any) -> dict[str, Any]:
    """Flatten a single ExifTool record (nested dict) into a flat dict."""
    out: dict[str, Any] = {}
    if isinstance(rec, dict):
        for k, v in rec.items():
            flatten_value(str(k), v, out)
    return out


def ensure_records_list(records: Any) -> list[dict[str, Any]]:
    """Normalise records to a list of dicts."""
    if isinstance(records, list):
        return records
    if isinstance(records, dict):
        return [records]
    raise RuntimeError("Invalid telemetry JSON format: expected list or dict.")


# ── Datetime / value parsing ────────────────────────────────────────────────


def parse_exif_datetime(val: Any) -> Optional[datetime]:
    """Parse an ExifTool datetime string (format '%Y:%m:%d %H:%M:%S.%f')."""
    if not val:
        return None
    txt = str(val).strip().replace("Z", "").strip()
    try:
        if "." in txt:
            return datetime.strptime(txt, "%Y:%m:%d %H:%M:%S.%f").replace(
                tzinfo=timezone.utc
            )
        else:
            return datetime.strptime(txt, "%Y:%m:%d %H:%M:%S").replace(
                tzinfo=timezone.utc
            )
    except Exception:
        return None


def parse_float_maybe(val: Any) -> Optional[float]:
    """Safely parse a float from various input types."""
    if val is None:
        return None
    try:
        return float(val)
    except Exception:
        try:
            return float(str(val).split()[0].replace(",", "."))
        except Exception:
            return None


def parse_gps_coord(val: Any) -> Optional[float]:
    """Parse a GPS coordinate to decimal degrees.

    Accepts:
      - ExifTool format: ``"54 deg 19' 51.3\" N"`` or ``"54 19 51.3 N"``
      - Decimal degrees: ``54.3307535`` (float or string)
    """
    if not val:
        return None

    # Already a number or parseable as decimal degree
    try:
        return float(val)
    except (ValueError, TypeError):
        pass

    # ExifTool deg/min/sec format
    txt = str(val)
    try:
        parts = txt.replace("deg", "").replace("'", "").replace('"', "").split()
        deg = float(parts[0])
        minutes = float(parts[1])
        seconds = float(parts[2])
        hemi = parts[3]
        dec = deg + minutes / 60 + seconds / 3600
        if hemi in ("S", "W"):
            dec = -dec
        return dec
    except Exception:
        return None


# ── Distance calculation ────────────────────────────────────────────────────


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance in metres between two GPS coordinates."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ── GPS anchor / value lookup ───────────────────────────────────────────────


def get_all_values_by_suffix(rec: dict, suffix: str) -> dict[str, Any]:
    """Get all values from a record whose keys end with ':suffix'."""
    if not rec or not suffix:
        return {}
    flat = flatten_record(rec)
    wanted = ":" + suffix
    return {
        k[: -len(wanted)]: v
        for k, v in flat.items()
        if k.startswith("Doc") and k.endswith(wanted)
    }


def get_value_by_suffix_for_prefix(
    rec: dict, prefix: str, suffix: str
) -> Optional[Any]:
    """Get a single value from a record by 'prefix:suffix' key."""
    if not rec or not prefix or not suffix:
        return None
    return flatten_record(rec).get(f"{prefix}:{suffix}")


def find_gps_anchor(records: list[dict[str, Any]]) -> Optional[datetime]:
    """Find the absolute UTC start time from GPSDateTime anchors."""
    records = ensure_records_list(records)
    base_stmp: Optional[float] = None
    for rec in records:
        if not isinstance(rec, dict):
            continue
        flat = flatten_record(rec)
        for k in (
            "Doc1:TMPC_STMP", "Doc1:SHUT_STMP", "Doc1:ISO_STMP",
            "Doc1:ACCL_STMP", "Doc1:GYRO_STMP", "Doc1:STMP",
        ):
            val = parse_float_maybe(flat.get(k))
            if val is not None:
                base_stmp = val
                break
        if base_stmp is not None:
            break

    candidates: list[datetime] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        flat = flatten_record(rec)
        for k, v in flat.items():
            if not k.endswith(":GPSDateTime"):
                continue
            dt = parse_exif_datetime(v)
            if dt is None:
                continue
            prefix = k.split(":", 1)[0]
            main_doc = prefix.split("-")[0]
            stmp = (
                parse_float_maybe(flat.get(f"{main_doc}:TMPC_STMP"))
                or parse_float_maybe(flat.get(f"{main_doc}:SHUT_STMP"))
                or parse_float_maybe(flat.get(f"{main_doc}:ISO_STMP"))
                or parse_float_maybe(flat.get(f"{main_doc}:ACCL_STMP"))
                or parse_float_maybe(flat.get(f"{main_doc}:GYRO_STMP"))
                or parse_float_maybe(flat.get(f"{main_doc}:STMP"))
            )
            sub_st = parse_float_maybe(flat.get(f"{prefix}:SampleTime"))
            sub_offset_us = (sub_st * 1_000_000) if (sub_st is not None and sub_st < 10.0) else 0.0
            if stmp is not None and base_stmp is not None:
                sample_stmp = stmp + sub_offset_us
                v_start = dt - timedelta(microseconds=sample_stmp - base_stmp)
                candidates.append(v_start)
            else:
                st_val = flat.get(f"{prefix}:SampleTime")
                if st_val is not None:
                    st_sec = parse_float_maybe(str(st_val).replace(" s", ""))
                    if st_sec is not None:
                        candidates.append(dt - timedelta(seconds=st_sec))
                else:
                    candidates.append(dt)
    if candidates:
        return min(candidates)
    return None


# ── Speed-at-time lookup ────────────────────────────────────────────────────


def speed_at_time(
    samples: list[tuple[datetime, float]], target_dt: datetime
) -> float:
    """Linear interpolation of speed at a given datetime."""
    if not samples:
        return 0.0
    times = [dt for dt, _ in samples]
    idx = bisect_left(times, target_dt)
    if idx == 0:
        return max(0.0, samples[0][1])
    if idx >= len(samples):
        return max(0.0, samples[-1][1])
    t0, s0 = samples[idx - 1]
    t1, s1 = samples[idx]
    dt_total = (t1 - t0).total_seconds()
    if dt_total == 0:
        return max(0.0, s0)
    ratio = (target_dt - t0).total_seconds() / dt_total
    return max(0.0, s0 + (s1 - s0) * ratio)


# ─── ExifTool invocation ────────────────────────────────────────────────────


def load_telemetry_exiftool(video_path: str | Path) -> dict[str, Any]:
    """Run exiftool on a video file and return the parsed JSON record."""
    cmd = ["exiftool", "-ee", "-G3", "-j", str(video_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError("ExifTool error:\n" + result.stderr)
    data = json.loads(result.stdout)
    if not data:
        return {}
    return data[0]


# ── JSON metadata path helpers ──────────────────────────────────────────────


def find_metadata_json(video_path: str | Path) -> Path:
    """Return the default JSON path (central AppData cache preferred, legacy fallback)."""
    try:
        from src.telemetry_cache_manager import get_gpmf_json_path
        appdata_path = get_gpmf_json_path(video_path, create_dir=False)
        if appdata_path.exists():
            return appdata_path
    except Exception:
        pass
    legacy = Path(video_path).with_suffix(".json")
    if legacy.exists():
        return legacy
    try:
        from src.telemetry_cache_manager import get_gpmf_json_path
        return get_gpmf_json_path(video_path, create_dir=False)
    except Exception:
        return legacy


def _set_hidden(path: Path) -> None:
    """Set the hidden attribute on Windows."""
    try:
        if os.name == "nt":
            import ctypes

            FILE_ATTRIBUTE_HIDDEN = 0x02
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
            if attrs != -1:
                ctypes.windll.kernel32.SetFileAttributesW(
                    str(path), attrs | FILE_ATTRIBUTE_HIDDEN
                )
    except Exception:
        pass


def find_metadata_json_for_write(video_path: str | Path) -> Path:
    """Find or create a writable path for metadata JSON in central AppData cache."""
    try:
        from src.telemetry_cache_manager import get_gpmf_json_path
        return get_gpmf_json_path(video_path, create_dir=True)
    except Exception:
        pass
    hidden_dir = Path(tempfile.gettempdir()) / "SportCamHUD" / "telemetry_hidden"
    try:
        hidden_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return hidden_dir / f"{Path(video_path).stem}.json"


def write_records_to_json(
    out_json: str | Path, records: list[dict[str, Any]]
) -> Path:
    """Write telemetry records to a JSON file with fallback."""
    try:
        out_json_parent = Path(out_json).parent
        out_json_parent.mkdir(parents=True, exist_ok=True)
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2, ensure_ascii=False)
        return Path(out_json)
    except Exception as exc:
        print(f"write_records_to_json: failed writing to {out_json}: {exc}", flush=True)

    try:
        tmp = tempfile.NamedTemporaryFile(
            delete=False,
            suffix=f"_{Path(out_json).stem}.json",
            dir=tempfile.gettempdir(),
        )
        tmp.close()
        with open(tmp.name, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2, ensure_ascii=False)
        _set_hidden(Path(tmp.name))
        return Path(tmp.name)
    except Exception as exc:
        raise RuntimeError(f"Failed to write metadata JSON: {exc}") from exc


# ── Data extraction: ISO ────────────────────────────────────────────────────

def _parse_iso_values(raw: Any) -> list[int]:
    values = raw if isinstance(raw, (list, tuple)) else str(raw).split()
    result: list[int] = []
    for part in values:
        value = parse_float_maybe(part)
        if value is not None:
            result.append(int(round(value)))
    return result


def _parse_exposure_values(raw: Any) -> list[int]:
    result: list[int] = []
    for part in (raw if isinstance(raw, (list, tuple)) else str(raw).split()):
        try:
            if "/" in str(part):
                result.append(int(round(float(str(part).split("/", 1)[1]))))
            else:
                value = parse_float_maybe(part)
                if value is not None:
                    result.append(int(round(value)))
        except (TypeError, ValueError):
            continue
    return result


def _parse_temperature_values(raw: Any) -> list[float]:
    value = parse_float_maybe(raw)
    return [value] if value is not None else []


def _extract_gpmf_timed_samples(
    records: list[dict[str, Any]],
    marker: str,
    value_parser: Callable[[Any], list[int]],
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Optional[list[tuple[datetime, int]]]:
    """Extract ISOE/SHUT/TMPC using the stream's STMP/TSMP block timing.

    STMP is the GPMF microsecond clock at the first sample of a block; TSMP
    supplies the corresponding sample counter.  The next block establishes
    the exact local sample interval, including the 30000/1001 cadence.
    """
    blocks: list[tuple[float, float, list[int]]] = []
    gps_anchors: list[tuple[datetime, Optional[float]]] = []
    value_suffix = {
        "ISO": "ISO",
        "SHUT": "ExposureTimes",
        "TMPC": "CameraTemperature",
    }.get(marker, marker)
    records = ensure_records_list(records)
    reporter = _ProgressReporter(progress_cb, len(records))
    for record_index, record in enumerate(records, 1):
        flat = flatten_record(record)
        for key, raw in flat.items():
            if not (key.startswith("Doc") and key.endswith(f":{value_suffix}")):
                continue
            prefix = key.split(":", 1)[0]
            stmp = parse_float_maybe(flat.get(f"{prefix}:{marker}_STMP"))
            tsmp = parse_float_maybe(flat.get(f"{prefix}:{marker}_TSMP"))
            values = value_parser(raw)
            if stmp is None or tsmp is None or not values:
                continue
            blocks.append((stmp, tsmp, values))
        for key, raw in flat.items():
            if key.endswith(":GPSDateTime"):
                dt = parse_exif_datetime(raw)
                if dt is None:
                    continue
                prefix = key.split(":", 1)[0]
                main_doc = prefix.split("-")[0]
                stmp = (
                    parse_float_maybe(flat.get(f"{main_doc}:{marker}_STMP"))
                    or parse_float_maybe(flat.get(f"{main_doc}:STMP"))
                    or parse_float_maybe(flat.get(f"{main_doc}:TMPC_STMP"))
                    or parse_float_maybe(flat.get(f"{main_doc}:SHUT_STMP"))
                    or parse_float_maybe(flat.get(f"{main_doc}:ISO_STMP"))
                    or parse_float_maybe(flat.get(f"{main_doc}:ACCL_STMP"))
                    or parse_float_maybe(flat.get(f"{main_doc}:GYRO_STMP"))
                )
                sub_st = parse_float_maybe(flat.get(f"{prefix}:SampleTime"))
                sub_offset_us = (sub_st * 1_000_000) if (sub_st is not None and sub_st < 10.0) else 0.0
                if stmp is not None:
                    gps_anchors.append((dt, stmp + sub_offset_us))
                else:
                    gps_anchors.append((dt, None))
        reporter(record_index)
    reporter(len(records), force=True)

    if not blocks or not gps_anchors:
        return None
    blocks.sort(key=lambda item: (item[0], item[1]))
    base_stmp = blocks[0][0]
    steps: list[float] = []
    for index, (stmp, tsmp, values) in enumerate(blocks):
        if index + 1 < len(blocks):
            next_stmp, next_tsmp, _ = blocks[index + 1]
            if next_stmp > stmp and len(values) > 0:
                steps.append((next_stmp - stmp) / len(values))
                continue
        if steps:
            steps.append(steps[-1])
        else:
            return None

    start_dts: list[datetime] = []
    for dt, a_stmp in gps_anchors:
        if a_stmp is not None:
            start_dts.append(dt - timedelta(microseconds=a_stmp - base_stmp))
    if start_dts:
        stream_start_dt = min(start_dts)
    else:
        stream_start_dt = min(dt for dt, _ in gps_anchors)

    samples: list[tuple[datetime, int]] = []
    for (stmp, _tsmp, values), step_us in zip(blocks, steps):
        for index, value in enumerate(values):
            offset_us = (stmp - base_stmp) + index * step_us
            sample_dt = stream_start_dt + timedelta(microseconds=offset_us)
            samples.append((sample_dt, value))
    samples.sort(key=lambda item: item[0])
    return _dedupe_samples(samples)


def _extract_gpmf_vector_samples(
    records: list[dict[str, Any]], marker: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, tuple[float, float, float]]]:
    """Extract full-resolution 3-axis GPMF vectors with stream timing."""
    blocks: list[tuple[float, float, list[list[float]]]] = []
    gps_anchors: list[tuple[datetime, Optional[float]]] = []
    records = ensure_records_list(records)
    reporter = _ProgressReporter(progress_cb, len(records))
    for record_index, record in enumerate(records, 1):
        flat = flatten_record(record)
        vector_fields = record if isinstance(record, dict) else flat
        for key, raw in vector_fields.items():
            if not (key.startswith("Doc") and key.endswith(f":{marker}")):
                continue
            prefix = key.split(":", 1)[0]
            stmp = parse_float_maybe(flat.get(f"{prefix}:{marker}_STMP"))
            tsmp = parse_float_maybe(flat.get(f"{prefix}:{marker}_TSMP"))
            if stmp is None or tsmp is None or not isinstance(raw, list):
                continue
            vectors = [list(map(float, item)) for item in raw if isinstance(item, list) and len(item) == 3]
            if vectors:
                blocks.append((stmp, tsmp, vectors))
        for key, raw in flat.items():
            if key.endswith(":GPSDateTime"):
                dt = parse_exif_datetime(raw)
                if dt is not None:
                    prefix = key.split(":", 1)[0]
                    main_doc = prefix.split("-")[0]
                    stmp = (
                        parse_float_maybe(flat.get(f"{main_doc}:{marker}_STMP"))
                        or parse_float_maybe(flat.get(f"{main_doc}:STMP"))
                        or parse_float_maybe(flat.get(f"{main_doc}:TMPC_STMP"))
                        or parse_float_maybe(flat.get(f"{main_doc}:SHUT_STMP"))
                        or parse_float_maybe(flat.get(f"{main_doc}:ISO_STMP"))
                        or parse_float_maybe(flat.get(f"{main_doc}:ACCL_STMP"))
                        or parse_float_maybe(flat.get(f"{main_doc}:GYRO_STMP"))
                    )
                    sub_st = parse_float_maybe(flat.get(f"{prefix}:SampleTime"))
                    sub_offset_us = (sub_st * 1_000_000) if (sub_st is not None and sub_st < 10.0) else 0.0
                    if stmp is not None:
                        gps_anchors.append((dt, stmp + sub_offset_us))
                    else:
                        gps_anchors.append((dt, None))
        reporter(record_index)
    if not blocks or not gps_anchors:
        return []
    blocks.sort(key=lambda item: (item[0], item[1]))
    steps: list[float] = []
    for index, (stmp, tsmp, vectors) in enumerate(blocks):
        if index + 1 < len(blocks):
            next_stmp, next_tsmp, _ = blocks[index + 1]
            if next_tsmp > tsmp and vectors:
                # STMP is the block start. Spread the block duration over
                # its actual payload count; the count can be 198 or 199.
                steps.append((next_stmp - stmp) / len(vectors))
                continue
        if steps:
            steps.append(steps[-1])
        else:
            return []
    base_stmp = blocks[0][0]
    start_dts: list[datetime] = []
    for dt, a_stmp in gps_anchors:
        if a_stmp is not None:
            start_dts.append(dt - timedelta(microseconds=a_stmp - base_stmp))
    if start_dts:
        stream_start_dt = min(start_dts)
    else:
        stream_start_dt = min(dt for dt, _ in gps_anchors)

    samples: list[tuple[datetime, tuple[float, float, float]]] = []
    reporter = _ProgressReporter(progress_cb, len(blocks))
    for block_index, ((stmp, _tsmp, vectors), step_us) in enumerate(zip(blocks, steps), 1):
        for index, vector in enumerate(vectors):
            dt = stream_start_dt + timedelta(microseconds=(stmp - base_stmp) + index * step_us)
            # GPMF reports this camera's raw order as ZXY. Expose canonical XYZ.
            if len(vector) == 3:
                vector = [vector[1], vector[2], vector[0]]
            samples.append((dt, (vector[0], vector[1], vector[2])))
        reporter(block_index)
    reporter(len(blocks), force=True)
    samples.sort(key=lambda item: item[0])
    return _dedupe_samples(samples)


def extract_accelerometer_samples(
    records: list[dict[str, Any]],
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, tuple[float, float, float]]]:
    return _extract_gpmf_vector_samples(records, "ACCL", progress_cb)


def extract_gyroscope_samples(
    records: list[dict[str, Any]],
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, tuple[float, float, float]]]:
    return _extract_gpmf_vector_samples(records, "GYRO", progress_cb)


def extract_iso_samples(
    records: list[dict[str, Any]], progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, int]]:
    """Extract ISO samples from ExifTool records."""
    records = ensure_records_list(records)
    timed = _extract_gpmf_timed_samples(records, "ISO", _parse_iso_values, progress_cb)
    if timed is not None:
        return timed
    samples: list[tuple[datetime, int]] = []

    for rec in records:
        flat = flatten_record(rec)

        prefixes: set[str] = set()
        for key in flat.keys():
            if key.startswith("Doc") and (
                key.endswith(":ISOSpeeds")
                or key.endswith(":ISO")
                or key.endswith(":ISOSpeed")
                or key.endswith(":ISOSpeedRatings")
            ):
                prefixes.add(key.split(":")[0])

        for prefix in prefixes:
            iso_raw = (
                flat.get(f"{prefix}:ISOSpeeds")
                or flat.get(f"{prefix}:ISO")
                or flat.get(f"{prefix}:ISOSpeed")
                or flat.get(f"{prefix}:ISOSpeedRatings")
            )
            if iso_raw is None:
                continue

            iso_txt = str(iso_raw).strip()
            iso_parts = iso_txt.split()
            if not iso_parts:
                continue
            iso_values = []
            for part in iso_parts:
                val = parse_float_maybe(part)
                if val is not None:
                    iso_values.append(int(round(val)))
            if not iso_values:
                continue

            dt = _parse_timestamp(flat, prefix)
            if dt is None:
                continue

            n_vals = len(iso_values)
            for i, val in enumerate(iso_values):
                frame_dt = dt + timedelta(seconds=i / float(n_vals)) if n_vals > 1 else dt
                samples.append((frame_dt, val))

    samples.sort(key=lambda x: x[0])
    return _dedupe_samples(samples)


# ── Data extraction: Exposure ───────────────────────────────────────────────


def extract_exposure_samples(
    records: list[dict[str, Any]], progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, int]]:
    """Extract exposure time samples (denominator of '1/xxx') from ExifTool records."""
    records = ensure_records_list(records)
    timed = _extract_gpmf_timed_samples(records, "SHUT", _parse_exposure_values, progress_cb)
    if timed is not None:
        return timed
    samples: list[tuple[datetime, int]] = []

    for rec in records:
        flat = flatten_record(rec)

        prefixes: set[str] = set()
        for key in flat.keys():
            if key.startswith("Doc") and key.endswith(":ExposureTimes"):
                prefixes.add(key.split(":")[0])

        for prefix in prefixes:
            raw = flat.get(f"{prefix}:ExposureTimes")
            if raw is None:
                continue

            txt = str(raw).strip()
            parts = txt.split()
            if not parts:
                continue
            exp_values = []
            for part in parts:
                try:
                    if "/" in part:
                        numerator, denominator = part.split("/")
                        exp_values.append(int(round(float(denominator))))
                    else:
                        val = parse_float_maybe(part)
                        if val is not None:
                            exp_values.append(int(round(val)))
                except Exception:
                    pass
            if not exp_values:
                continue

            dt = _parse_timestamp(flat, prefix)
            if dt is None:
                continue

            n_vals = len(exp_values)
            for i, val in enumerate(exp_values):
                frame_dt = dt + timedelta(seconds=i / float(n_vals)) if n_vals > 1 else dt
                samples.append((frame_dt, val))

    samples.sort(key=lambda x: x[0])
    return _dedupe_samples(samples)


# ── Data extraction: Temperature ────────────────────────────────────────────


def extract_temperature_samples(
    records: list[dict[str, Any]], progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, int]]:
    """Extract camera temperature samples from ExifTool records."""
    records = ensure_records_list(records)
    timed = _extract_gpmf_timed_samples(records, "TMPC", _parse_temperature_values, progress_cb)
    if timed is not None:
        return timed
    samples: list[tuple[datetime, int]] = []

    for rec in records:
        flat = flatten_record(rec)

        prefixes: set[str] = set()
        for key in flat.keys():
            if key.startswith("Doc") and key.endswith(":CameraTemperature"):
                prefixes.add(key.split(":")[0])

        for prefix in prefixes:
            raw = flat.get(f"{prefix}:CameraTemperature")
            if raw is None:
                continue
            temp_val = parse_float_maybe(raw)
            if temp_val is None:
                continue
            temp_val = float(temp_val)

            dt = _parse_timestamp(flat, prefix)
            if dt is None:
                continue

            samples.append((dt, temp_val))

    samples.sort(key=lambda x: x[0])
    return _dedupe_samples(samples)


# ── Data extraction: Speed ──────────────────────────────────────────────────

MAX_VALID_GPS_DOP = 20.0
MAX_GPS_SPEED_KMH = 500.0
MAX_GPS_STEP_DT_S = 3.0
MAX_GPS_VERT_RATE_MPS = 35.0
MIN_GPS_3D_HORIZ_M = 0.2
TRAILING_NO_FIX_GRACE_S = 0.5


def _has_valid_gps_dop(flat: dict, prefix: str, max_dop: float = MAX_VALID_GPS_DOP) -> bool:
    key = f"{prefix}:GPSDOP"
    if key not in flat or flat[key] is None:
        return True
    try:
        dop = float(flat[key])
        return math.isfinite(dop) and 0.0 <= dop <= max_dop
    except (TypeError, ValueError):
        return False


def _has_valid_gps_fix(flat: dict, prefix: str, *, require_3d: bool = False) -> bool:
    if not _has_valid_gps_dop(flat, prefix):
        return False
    key = f"{prefix}:GPSFix"
    if key not in flat or flat[key] is None:
        return True
    try:
        fix = float(flat[key])
        return (fix == 3.0) if require_3d else (fix in (2.0, 3.0))
    except (TypeError, ValueError):
        return False


def _wrap_gpmf_series(
    samples: list,
    *,
    zero_before_first: bool = False,
    segment_start_indices: tuple[int, ...] = (),
    missing_in_gaps: bool = False,
    trailing_no_fix_after: Optional[datetime] = None,
):
    from src.telemetry_resolver import GpmfGpsSeries
    src_start = samples[0][0] if samples else None
    return GpmfGpsSeries(
        samples,
        source_start=src_start,
        zero_before_first=zero_before_first,
        segment_start_indices=segment_start_indices,
        missing_in_gaps=missing_in_gaps,
        trailing_no_fix_after=trailing_no_fix_after,
    )


def _extract_gps_full_stream(
    records: list[dict[str, Any]],
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[dict[str, Any]]:
    """Extract raw GPS samples chronologically with full fix/DOP/speed/alt metadata."""
    records = ensure_records_list(records)
    raw_points: list[dict[str, Any]] = []

    reporter = _ProgressReporter(progress_cb, len(records))
    for record_index, rec in enumerate(records, 1):
        flat = flatten_record(rec)
        prefixes: set[str] = set()
        for key in flat.keys():
            if key.startswith("Doc") and (
                key.endswith(":GPSDateTime")
                or key.endswith(":GPSSpeed")
                or key.endswith(":GPSSpeed3D")
                or key.endswith(":GPSAltitude")
                or key.endswith(":GPSLatitude")
            ):
                prefixes.add(key.split(":")[0])
        for prefix in prefixes:
            dt = _parse_timestamp(flat, prefix)
            if dt is None:
                continue
            lat = parse_gps_coord(flat.get(f"{prefix}:GPSLatitude"))
            lon = parse_gps_coord(flat.get(f"{prefix}:GPSLongitude"))
            alt = parse_float_maybe(flat.get(f"{prefix}:GPSAltitude"))
            s2d = parse_float_maybe(flat.get(f"{prefix}:GPSSpeed"))
            s3d = parse_float_maybe(flat.get(f"{prefix}:GPSSpeed3D"))
            raw_fix = flat.get(f"{prefix}:GPSFix")
            has_fix = raw_fix is not None
            fix_val: Optional[int] = None
            if has_fix:
                try:
                    fv = float(raw_fix)
                    if math.isfinite(fv):
                        fix_val = int(round(fv))
                except (TypeError, ValueError):
                    fix_val = 0
            raw_dop = flat.get(f"{prefix}:GPSDOP")
            has_dop = raw_dop is not None
            dop_val: Optional[float] = None
            if has_dop:
                try:
                    dv = float(raw_dop)
                    if math.isfinite(dv):
                        dop_val = dv
                except (TypeError, ValueError):
                    dop_val = float("nan")
            valid_coords = (
                lat is not None and lon is not None
                and math.isfinite(lat) and math.isfinite(lon)
                and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0
                and not (lat == 0.0 and lon == 0.0)
            )
            valid_dop = (not has_dop) or (dop_val is not None and math.isfinite(dop_val) and 0.0 <= dop_val <= MAX_VALID_GPS_DOP)
            valid_fix_2d = valid_dop and ((not has_fix) or (fix_val in (2, 3)))
            valid_fix_3d = valid_dop and ((not has_fix) or (fix_val == 3))
            raw_points.append({
                "dt": dt, "lat": lat, "lon": lon, "alt": alt,
                "s2d": s2d, "s3d": s3d,
                "has_fix": has_fix, "fix": fix_val,
                "has_dop": has_dop, "dop": dop_val,
                "valid_coords": valid_coords,
                "valid_dop": valid_dop,
                "valid_2d": valid_fix_2d,
                "valid_3d": valid_fix_3d,
            })
        reporter(record_index)
    reporter(len(records), force=True)

    raw_points.sort(key=lambda x: x["dt"])
    deduped: list[dict[str, Any]] = []
    for pt in raw_points:
        if not deduped or abs((pt["dt"] - deduped[-1]["dt"]).total_seconds()) > 1e-4:
            deduped.append(pt)
    return deduped


def extract_gps_fix_samples(records: list[dict[str, Any]]) -> list[tuple[datetime, int]]:
    """Extract chronological (dt, fix) samples from GPMF records."""
    stream = _extract_gps_full_stream(records)
    return [(pt["dt"], pt["fix"]) for pt in stream if pt["has_fix"] and pt["fix"] is not None]


def extract_gps_dop_samples(records: list[dict[str, Any]]) -> list[tuple[datetime, float]]:
    """Extract chronological (dt, dop) samples from GPMF records."""
    stream = _extract_gps_full_stream(records)
    return [(pt["dt"], pt["dop"]) for pt in stream if pt["has_dop"] and pt["dop"] is not None and math.isfinite(pt["dop"])]


def extract_gps_quality_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute unified GPS fix & DOP quality summary matching the native C++ parser."""
    stream = _extract_gps_full_stream(records)
    fix_counts = {0: 0, 2: 0, 3: 0}
    unknown_fix = 0
    valid_2d = 0
    valid_3d = 0
    rejected_no_fix = 0
    rejected_dop = 0
    rejected_coords = 0
    has_fix_field = False
    has_dop_field = False
    first_2d: Optional[float] = None
    first_3d: Optional[float] = None

    for pt in stream:
        if pt["has_fix"]:
            has_fix_field = True
            fx = pt["fix"]
            if fx in fix_counts:
                fix_counts[fx] += 1
            else:
                unknown_fix += 1
        else:
            unknown_fix += 1
        if pt["has_dop"]:
            has_dop_field = True

        if not pt["valid_coords"]:
            rejected_coords += 1
        elif pt["has_fix"] and pt["fix"] not in (2, 3):
            rejected_no_fix += 1
        elif not pt["valid_dop"]:
            rejected_dop += 1
        else:
            valid_2d += 1
            if first_2d is None:
                first_2d = pt["dt"].timestamp()
            if pt["valid_3d"]:
                valid_3d += 1
                if first_3d is None:
                    first_3d = pt["dt"].timestamp()

    if unknown_fix > 0:
        fix_counts[-1] = unknown_fix
    return {
        "raw_samples": len(stream),
        "valid_2d_samples": valid_2d,
        "valid_3d_samples": valid_3d,
        "rejected_no_fix": rejected_no_fix,
        "rejected_dop": rejected_dop,
        "rejected_coords": rejected_coords,
        "has_fix_field": has_fix_field,
        "has_dop_field": has_dop_field,
        "max_dop_threshold": MAX_VALID_GPS_DOP,
        "first_valid_2d_ts": first_2d,
        "first_valid_3d_ts": first_3d,
        "fix_counts": fix_counts,
    }


def extract_speed_samples(
    records: list[dict[str, Any]], prefer_3d: bool = False
) -> list[tuple[datetime, float]]:
    """Extract speed samples (2D or 3D) from ExifTool/GPMF records (km/h).

    Excludes samples without required GPS fix (2D/3D for 2D speed, 3D for 3D speed)
    or with invalid DOP (> 20.0). Preserves valid stationary (0.0 km/h) samples.
    """
    stream = _extract_gps_full_stream(records)
    samples: list[tuple[datetime, float]] = []
    seg_starts: list[int] = []
    had_invalid = False
    prev_dt: Optional[datetime] = None
    saw_invalid_after = False

    for pt in stream:
        valid = pt["valid_3d"] if prefer_3d else pt["valid_2d"]
        if not valid:
            had_invalid = True
            if prev_dt is not None:
                saw_invalid_after = True
            continue
        speed_2d = pt["s2d"]
        speed_3d = pt["s3d"]
        speed = (speed_3d if speed_3d is not None else speed_2d) if prefer_3d else (speed_2d if speed_2d is not None else speed_3d)
        if speed is None or not math.isfinite(speed) or speed < 0.0 or speed > MAX_GPS_SPEED_KMH:
            continue
        dt = pt["dt"]
        saw_invalid_after = False
        if prev_dt is not None:
            dt_s = (dt - prev_dt).total_seconds()
            if had_invalid or dt_s > MAX_GPS_STEP_DT_S:
                seg_starts.append(len(samples))
        samples.append((dt, max(0.0, speed)))
        prev_dt = dt
        had_invalid = False

    trailing_after = (
        prev_dt + timedelta(seconds=TRAILING_NO_FIX_GRACE_S)
        if (prev_dt is not None and saw_invalid_after) else None
    )
    return _wrap_gpmf_series(
        samples,
        zero_before_first=False,
        segment_start_indices=tuple(seg_starts),
        missing_in_gaps=True,
        trailing_no_fix_after=trailing_after,
    )


def extract_speed_3d_samples(
    records: list[dict[str, Any]]
) -> list[tuple[datetime, float]]:
    """Extract native 3D speed samples (GPSSpeed3D) from ExifTool/GPMF records in km/h (3D fix required)."""
    stream = _extract_gps_full_stream(records)
    samples: list[tuple[datetime, float]] = []
    seg_starts: list[int] = []
    had_invalid = False
    prev_dt: Optional[datetime] = None
    saw_invalid_after = False

    for pt in stream:
        if not pt["valid_3d"]:
            had_invalid = True
            if prev_dt is not None:
                saw_invalid_after = True
            continue
        speed_3d = pt["s3d"]
        if speed_3d is None or not math.isfinite(speed_3d) or speed_3d < 0.0 or speed_3d > MAX_GPS_SPEED_KMH:
            continue
        dt = pt["dt"]
        saw_invalid_after = False
        if prev_dt is not None:
            dt_s = (dt - prev_dt).total_seconds()
            if had_invalid or dt_s > MAX_GPS_STEP_DT_S:
                seg_starts.append(len(samples))
        samples.append((dt, max(0.0, speed_3d)))
        prev_dt = dt
        had_invalid = False

    trailing_after = (
        prev_dt + timedelta(seconds=TRAILING_NO_FIX_GRACE_S)
        if (prev_dt is not None and saw_invalid_after) else None
    )
    return _wrap_gpmf_series(
        samples,
        zero_before_first=False,
        segment_start_indices=tuple(seg_starts),
        missing_in_gaps=True,
        trailing_no_fix_after=trailing_after,
    )


# ── Data extraction: Altitude ───────────────────────────────────────────────


def extract_altitude_samples(
    records: list[dict[str, Any]]
) -> list[tuple[datetime, float]]:
    """Extract altitude samples from ExifTool/GPMF records (3D fix & valid DOP required)."""
    stream = _extract_gps_full_stream(records)
    samples: list[tuple[datetime, float]] = []
    seg_starts: list[int] = []
    had_invalid = False
    prev_dt: Optional[datetime] = None
    saw_invalid_after = False

    for pt in stream:
        if not pt["valid_3d"]:
            had_invalid = True
            if prev_dt is not None:
                saw_invalid_after = True
            continue
        alt = pt["alt"]
        if alt is None or not math.isfinite(alt):
            continue
        dt = pt["dt"]
        saw_invalid_after = False
        if prev_dt is not None:
            dt_s = (dt - prev_dt).total_seconds()
            if had_invalid or dt_s > MAX_GPS_STEP_DT_S:
                seg_starts.append(len(samples))
        samples.append((dt, alt))
        prev_dt = dt
        had_invalid = False

    trailing_after = (
        prev_dt + timedelta(seconds=TRAILING_NO_FIX_GRACE_S)
        if (prev_dt is not None and saw_invalid_after) else None
    )
    return _wrap_gpmf_series(
        samples,
        zero_before_first=False,
        segment_start_indices=tuple(seg_starts),
        missing_in_gaps=True,
        trailing_no_fix_after=trailing_after,
    )


# ── Data extraction: Track (lat/lon → cumulative distance) ─────────────────


def _extract_gps_position_stream(
    records: list[dict[str, Any]],
    progress_cb: Optional[Callable[[int, int], None]] = None,
    *,
    require_3d: bool = False,
) -> list[tuple[datetime, bool, bool, float, float, Optional[float]]]:
    """Extract raw GPS points chronologically with fix/DOP and coordinate validity."""
    stream = _extract_gps_full_stream(records, progress_cb)
    return [
        (
            pt["dt"],
            pt["valid_3d"] if require_3d else pt["valid_2d"],
            pt["valid_coords"],
            pt["lat"] or 0.0,
            pt["lon"] or 0.0,
            pt["alt"],
        )
        for pt in stream
    ]


def extract_track_samples(
    records: list[dict[str, Any]], progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, float]]:
    """Extract 2D track (GPS position) samples as cumulative distance in metres.

    Samples without 2D/3D GPS fix or with invalid DOP are excluded from accumulation,
    and points separated by a fix-loss gap, > 3.0s interval, or implausible jump are
    never connected across the gap. Before the first valid fix, distance resolves to 0.
    """
    stream = _extract_gps_position_stream(records, progress_cb, require_3d=False)
    if not stream:
        return _wrap_gpmf_series([], zero_before_first=True)

    cumulative: list[tuple[datetime, float]] = []
    seg_starts: list[int] = []
    total_m = 0.0
    prev_valid: Optional[tuple[datetime, float, float]] = None
    had_gap_or_invalid = False

    for dt, valid_fix, valid_coords, lat, lon, _ in stream:
        if not (valid_fix and valid_coords):
            had_gap_or_invalid = True
            continue

        is_gap = False
        if prev_valid is not None:
            prev_dt, prev_lat, prev_lon = prev_valid
            dt_s = (dt - prev_dt).total_seconds()
            if had_gap_or_invalid or dt_s > MAX_GPS_STEP_DT_S or dt_s <= 0:
                is_gap = True
                step = 0.0
            else:
                d = haversine_m(prev_lat, prev_lon, lat, lon)
                max_plausible_m = max(500.0, dt_s * MAX_GPS_SPEED_KMH / 3.6)
                if not math.isfinite(d) or d > max_plausible_m:
                    is_gap = True
                    step = 0.0
                else:
                    step = d
            total_m += step

        if is_gap:
            seg_starts.append(len(cumulative))
        cumulative.append((dt, total_m))
        prev_valid = (dt, lat, lon)
        had_gap_or_invalid = False

    return _wrap_gpmf_series(
        cumulative,
        zero_before_first=True,
        segment_start_indices=tuple(seg_starts),
        missing_in_gaps=False,
    )


def extract_track_3d_samples(
    records: list[dict[str, Any]], progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[tuple[datetime, float]]:
    """Extract 3D track samples as cumulative spatial distance in metres (SI).

    Requires 3D GPS fix and valid DOP. Points separated by a fix-loss gap, > 3.0s
    interval, or implausible jump are not connected across the gap, and vertical
    noise is suppressed when stationary (horizontal step < 0.2m).
    """
    stream = _extract_gps_position_stream(records, progress_cb, require_3d=True)
    if not stream:
        return _wrap_gpmf_series([], zero_before_first=True)

    cumulative: list[tuple[datetime, float]] = []
    seg_starts: list[int] = []
    total_3d_m = 0.0
    prev_valid: Optional[tuple[datetime, float, float, Optional[float]]] = None
    had_gap_or_invalid = False

    for dt, valid_fix, valid_coords, lat, lon, alt in stream:
        if not (valid_fix and valid_coords):
            had_gap_or_invalid = True
            continue

        is_gap = False
        if prev_valid is not None:
            prev_dt, prev_lat, prev_lon, prev_alt = prev_valid
            dt_s = (dt - prev_dt).total_seconds()
            if had_gap_or_invalid or dt_s > MAX_GPS_STEP_DT_S or dt_s <= 0:
                is_gap = True
                step = 0.0
            else:
                d_2d = haversine_m(prev_lat, prev_lon, lat, lon)
                max_plausible_m = max(500.0, dt_s * MAX_GPS_SPEED_KMH / 3.6)
                if not math.isfinite(d_2d) or d_2d > max_plausible_m:
                    is_gap = True
                    step = 0.0
                elif d_2d < MIN_GPS_3D_HORIZ_M or alt is None or prev_alt is None:
                    step = d_2d
                else:
                    dh = abs(alt - prev_alt)
                    if (dh / dt_s) > MAX_GPS_VERT_RATE_MPS:
                        dh = 0.0
                    step = math.sqrt(d_2d * d_2d + dh * dh)
            total_3d_m += step

        if is_gap:
            seg_starts.append(len(cumulative))
        cumulative.append((dt, total_3d_m))
        prev_valid = (dt, lat, lon, alt)
        had_gap_or_invalid = False

    return _wrap_gpmf_series(
        cumulative,
        zero_before_first=True,
        segment_start_indices=tuple(seg_starts),
        missing_in_gaps=False,
    )


def extract_gps_track(
    records: list[dict[str, Any]], *, require_valid_fix: bool = True,
) -> list[tuple[datetime, float, float]]:
    """Extract GPS lat/lon track points (for map rendering and GPS heading).

    Unified fix/DOP filtering (P10.53C): by default excludes explicit no-fix
    (GPSFix=0) and invalid-DOP samples while preserving legacy records without
    a fix field and stationary valid-fix points.
    """
    stream = _extract_gps_full_stream(records)
    points: list[tuple[datetime, float, float]] = []
    seg_starts: list[int] = []
    had_invalid = False
    prev_dt: Optional[datetime] = None

    for pt in stream:
        if not pt["valid_coords"]:
            had_invalid = True
            continue
        if require_valid_fix and not pt["valid_2d"]:
            had_invalid = True
            continue
        dt = pt["dt"]
        if prev_dt is not None:
            dt_s = (dt - prev_dt).total_seconds()
            if had_invalid or dt_s > MAX_GPS_STEP_DT_S:
                seg_starts.append(len(points))
        points.append((dt, float(pt["lat"]), float(pt["lon"])))
        prev_dt = dt
        had_invalid = False

    return _wrap_gpmf_series(
        points,
        zero_before_first=False,
        segment_start_indices=tuple(seg_starts),
        missing_in_gaps=False,
    )


# ── Data extraction: ExifTool flat-dict helpers ─────────────────────────────


def extract_samples_exiftool(
    flat: dict[str, Any]
) -> list[tuple[datetime, float]]:
    """Extract speed samples from a flat ExifTool dict (legacy format)."""
    samples: list[tuple[datetime, float]] = []

    prefixes: set[str] = set()
    for key in flat.keys():
        if key.startswith("Doc") and ":GPSDateTime" in key:
            prefixes.add(key.split(":")[0])

    for prefix in sorted(prefixes):
        if not _has_valid_gps_fix(flat, prefix, require_3d=False):
            continue
        dt_str = flat.get(f"{prefix}:GPSDateTime")
        speed = flat.get(f"{prefix}:GPSSpeed")
        if not dt_str:
            continue

        try:
            dt = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S.%f").replace(
                tzinfo=None
            )
        except Exception:
            try:
                dt = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S").replace(
                    tzinfo=None
                )
            except Exception:
                continue

        try:
            speed = float(speed) if speed is not None else 0.0
        except Exception:
            speed = 0.0

        samples.append((dt, speed))

    samples.sort(key=lambda x: x[0])
    return samples


def extract_speed_3d_samples_exiftool(
    flat: dict[str, Any]
) -> list[tuple[datetime, float]]:
    """Extract 3D speed samples from flat ExifTool dict (GPSSpeed3D)."""
    samples: list[tuple[datetime, float]] = []
    prefixes: set[str] = set()
    for key in flat.keys():
        if key.startswith("Doc") and ":GPSDateTime" in key:
            prefixes.add(key.split(":")[0])
    for prefix in sorted(prefixes):
        if not _has_valid_gps_fix(flat, prefix, require_3d=True):
            continue
        dt_str = flat.get(f"{prefix}:GPSDateTime")
        speed_3d = flat.get(f"{prefix}:GPSSpeed3D")
        if not dt_str or speed_3d is None:
            continue
        try:
            dt = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S.%f").replace(tzinfo=None)
        except Exception:
            try:
                dt = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S").replace(tzinfo=None)
            except Exception:
                continue
        try:
            val = float(speed_3d)
            if math.isfinite(val):
                samples.append((dt, max(0.0, val)))
        except Exception:
            continue
    samples.sort(key=lambda x: x[0])
    return samples


def extract_altitude_samples_exiftool(
    flat: dict[str, Any]
) -> list[tuple[datetime, float]]:
    """Extract altitude samples from a flat ExifTool dict (legacy format)."""
    samples: list[tuple[datetime, float]] = []

    prefixes: set[str] = set()
    for key in flat.keys():
        if key.startswith("Doc") and ":GPSDateTime" in key:
            prefixes.add(key.split(":")[0])

    for prefix in sorted(prefixes):
        if not _has_valid_gps_fix(flat, prefix, require_3d=True):
            continue
        dt_str = flat.get(f"{prefix}:GPSDateTime")
        alt_str = flat.get(f"{prefix}:GPSAltitude")
        if not dt_str:
            continue

        try:
            dt = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S.%f").replace(
                tzinfo=None
            )
        except Exception:
            try:
                dt = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S").replace(
                    tzinfo=None
                )
            except Exception:
                continue

        alt = parse_float_maybe(alt_str)
        if alt is None:
            alt = 0.0
        samples.append((dt, alt))

    samples.sort(key=lambda x: x[0])
    return samples


# ── Smoothing ───────────────────────────────────────────────────────────────


def smooth_speed_values(values: list[float], window: int = 5) -> list[float]:
    """Simple moving-window average smoother."""
    out: list[float] = []
    for i in range(len(values)):
        acc = 0.0
        count = 0
        for j in range(max(0, i - window), min(len(values), i + window + 1)):
            acc += values[j]
            count += 1
        out.append(acc / count if count else values[i])
    return out


def moving_average(values: list[float], window: int) -> list[float]:
    """Moving average filter."""
    if window <= 1 or not values:
        return values[:]
    out: list[float] = []
    acc = 0.0
    queue: list[float] = []
    for v in values:
        queue.append(v)
        acc += v
        if len(queue) > window:
            acc -= queue.pop(0)
        out.append(acc / len(queue))
    return out


def exponential_moving_average(values: list[float], alpha: float) -> list[float]:
    """Exponential moving average filter."""
    if not values:
        return values[:]
    alpha = max(0.01, min(1.0, alpha))
    out: list[float] = [values[0]]
    prev = values[0]
    for v in values[1:]:
        prev = alpha * v + (1.0 - alpha) * prev
        out.append(prev)
    return out


def smooth_speed_samples(
    samples: list[tuple[datetime, float]],
    method: str = "off",
    strength: float = 3,
) -> list[tuple[datetime, float]]:
    """Smooth speed samples using the specified method."""
    if not samples or method == "off":
        return samples
    times = [t for t, _ in samples]
    vals = [v for _, v in samples]
    if method == "moving_average":
        smoothed = moving_average(vals, max(1, int(round(strength))))
    elif method == "ema":
        smoothed = exponential_moving_average(vals, max(0.05, min(1.0, float(strength))))
    else:
        smoothed = vals
    return list(zip(times, smoothed))


# ── Interpolation ───────────────────────────────────────────────────────────


def _normalise_dt(target_dt: datetime) -> datetime:
    """Strip timezone info for comparison with naive datetimes."""
    if target_dt.tzinfo is not None:
        return target_dt.replace(tzinfo=None)
    return target_dt


def _normalise_samples(
    samples: list[tuple[datetime, Any]]
) -> list[tuple[datetime, Any]]:
    """Strip timezone info from all sample datetimes.

    Returns a new list only if any datetime has timezone info.
    If all are already naive, returns the original list (zero-copy)."""
    needs_normalise = False
    for dt, _ in samples:
        if dt.tzinfo is not None:
            needs_normalise = True
            break
    if not needs_normalise:
        return samples
    return [(dt.replace(tzinfo=None), v) for dt, v in samples]


def interpolate_speed(
    samples: list[tuple[datetime, float]], target_dt: datetime
) -> Optional[float]:
    """Linear interpolation of speed at a given timestamp (clamped to 0).

    Respects ``GpmfGpsSeries`` boundary/gap metadata (returns ``None`` before
    first valid fix or inside a fix-loss gap); plain lists keep legacy behavior.
    """
    src_start = getattr(samples, "source_start", None)
    missing_gaps = bool(getattr(samples, "missing_in_gaps", False))
    seg_starts = frozenset(getattr(samples, "segment_start_indices", ()) or ())
    trailing_after = getattr(samples, "trailing_no_fix_after", None)
    target_dt = _normalise_dt(target_dt)
    samples = _normalise_samples(samples)
    if not samples:
        return None if missing_gaps else 0.0
    idx = bisect_left(samples, target_dt, key=lambda x: x[0])
    if idx <= 0:
        if samples and target_dt < samples[0][0]:
            if src_start is not None and target_dt < _normalise_dt(src_start):
                return None
            return 0.0
        return max(0.0, samples[0][1]) if samples else 0.0
    if idx >= len(samples):
        if trailing_after is not None and target_dt > _normalise_dt(trailing_after):
            return None
        return max(0.0, samples[-1][1])
    t1, s1 = samples[idx - 1]
    t2, s2 = samples[idx]
    if target_dt == t2:
        return max(0.0, s2)
    dt_total = (t2 - t1).total_seconds()
    if missing_gaps and target_dt > t1 and (idx in seg_starts or dt_total > MAX_GPS_STEP_DT_S):
        return None
    if dt_total <= 0:
        return max(0.0, s1)
    return max(0.0, s1 + (s2 - s1) * (target_dt - t1).total_seconds() / dt_total)


def interpolate_distance(
    track_samples: list[tuple[datetime, float]], target_dt: datetime
) -> float:
    """Interpolate cumulative distance, holding across merged-FIT / fix-loss boundaries."""
    segment_start_indices = frozenset(
        getattr(track_samples, "segment_start_indices", ()) or ()
    )
    target_dt = _normalise_dt(target_dt)
    track_samples = _normalise_samples(track_samples)
    if not track_samples:
        return 0.0
    idx = bisect_left(track_samples, target_dt, key=lambda x: x[0])
    if idx <= 0:
        if track_samples and target_dt < track_samples[0][0]:
            return 0.0
        return track_samples[0][1] if track_samples else 0.0
    if idx >= len(track_samples):
        return track_samples[-1][1]
    t1, d1 = track_samples[idx - 1]
    t2, d2 = track_samples[idx]
    if idx in segment_start_indices and target_dt < t2:
        return d1
    dt_total = (t2 - t1).total_seconds()
    if dt_total <= 0:
        return d1
    return d1 + (d2 - d1) * (target_dt - t1).total_seconds() / dt_total


def interpolate_altitude(
    samples: list[tuple[datetime, float]], target_dt: datetime
) -> Optional[float]:
    """Linear interpolation of altitude at a given timestamp.

    Respects ``GpmfGpsSeries`` boundary/gap metadata (returns ``None`` before
    first valid 3D fix or inside a fix-loss gap); plain lists keep legacy behavior.
    """
    src_start = getattr(samples, "source_start", None)
    missing_gaps = bool(getattr(samples, "missing_in_gaps", False))
    seg_starts = frozenset(getattr(samples, "segment_start_indices", ()) or ())
    trailing_after = getattr(samples, "trailing_no_fix_after", None)
    target_dt = _normalise_dt(target_dt)
    samples = _normalise_samples(samples)
    if not samples:
        return None if missing_gaps else 0.0
    times = [dt for dt, _ in samples]
    idx = bisect_left(times, target_dt)
    if idx <= 0:
        if samples and target_dt < samples[0][0]:
            if missing_gaps or (src_start is not None and target_dt < _normalise_dt(src_start)):
                return None
            return samples[0][1]
        return samples[0][1] if samples else 0.0
    if idx >= len(samples):
        if trailing_after is not None and target_dt > _normalise_dt(trailing_after):
            return None
        return samples[-1][1]
    t1, s1 = samples[idx - 1]
    t2, s2 = samples[idx]
    if target_dt == t2:
        return s2
    dt_total = (t2 - t1).total_seconds()
    if missing_gaps and target_dt > t1 and (idx in seg_starts or dt_total > MAX_GPS_STEP_DT_S):
        return None
    if dt_total <= 0:
        return s1
    return s1 + (s2 - s1) * (target_dt - t1).total_seconds() / dt_total


def _interpolate_step(
    samples: list[tuple[datetime, Any]], target_dt: datetime,
    *, allow_pre_first: bool = True,
) -> Any:
    """Previous-or-equal lookup shared by STEP telemetry fields.

    FIT historically allows a short pre-first hold.  Native GPMF camera
    streams use the stricter availability contract exposed by
    :func:`interpolate_gpmf_step` below.
    """
    if not samples:
        return None
    target_dt = _normalise_dt(target_dt)
    samples = _normalise_samples(samples)
    times = [dt for dt, _ in samples]
    idx = bisect_right(times, target_dt) - 1
    if idx < 0:
        if allow_pre_first and len(times) > 0 and (times[0] - target_dt).total_seconds() <= 120.0:
            return samples[0][1]
        return None
    return samples[idx][1]


def interpolate_iso(
    samples: list[tuple[datetime, int]], target_dt: datetime
) -> Optional[int]:
    """Step interpolation of ISO at a given timestamp."""
    return _interpolate_step(samples, target_dt, allow_pre_first=False)


def interpolate_exposure(
    samples: list[tuple[datetime, int]], target_dt: datetime
) -> Optional[int]:
    """Step interpolation of exposure at a given timestamp."""
    return _interpolate_step(samples, target_dt, allow_pre_first=False)


def interpolate_temperature(
    samples: list[tuple[datetime, Any]], target_dt: datetime
) -> Optional[float]:
    """Presentation-only temperature lookup; never backfill a future sample."""
    from src.telemetry_resolver import resolve_current_presentation
    return resolve_current_presentation(samples, target_dt, "temperature")


def interpolate_gpmf_step(
    samples: list[tuple[datetime, Any]], target_dt: datetime
) -> Any:
    """Resolve a dynamic GPMF stream without backfilling future samples.

    The first value becomes available exactly at its own timestamp.  Existing
    last-value hold after the final sample is intentionally preserved.
    """
    return _interpolate_step(samples, target_dt, allow_pre_first=False)


def interpolate_value(
    samples: list[tuple[datetime, float]], target_dt: datetime
) -> Optional[float]:
    """Generic step interpolation for scalar values (power, atemp, hr, cad, FIT fields).

    Only speed and distance are interpolated linearly (smooth per frame);
    the remaining FIT/GPX-derived values (HR, power, cadence, temperature,
    battery and every ``fit_*`` field) are shown as steps — the previous
    sample is held until the next one arrives (~1 s for Garmin FIT).
    """
    return _interpolate_step(samples, target_dt)


# ── Timestamp helper ────────────────────────────────────────────────────────


def _parse_timestamp(
    flat: dict[str, Any], prefix: str
) -> Optional[datetime]:
    """Parse a timestamp from a flattened record using GPSDateTime, SampleTime, or TimeStamp."""
    gps_dt = flat.get(f"{prefix}:GPSDateTime")
    if gps_dt is not None:
        dt = parse_exif_datetime(gps_dt)
        if dt is not None:
            return dt

    st = parse_float_maybe(flat.get(f"{prefix}:SampleTime"))
    if st is not None:
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=st)

    ts = parse_float_maybe(flat.get(f"{prefix}:TimeStamp"))
    if ts is not None:
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=ts)

    return None


# ── Sample deduplication ────────────────────────────────────────────────────


def _dedupe_samples(
    samples: list[tuple[datetime, Any]],
) -> list[tuple[datetime, Any]]:
    """Remove consecutive duplicate timestamps."""
    deduped: list[tuple[datetime, Any]] = []
    for dt, val in samples:
        if not deduped or dt != deduped[-1][0]:
            deduped.append((dt, val))
        else:
            deduped[-1] = (dt, val)
    return deduped


# ── Formatters ──────────────────────────────────────────────────────────────


def format_time(t: Any) -> str:
    """Normalise a time value to string."""
    if isinstance(t, str):
        return t.replace("T", " ").replace("-", ":").replace("Z", "")
    return str(t)


def format_raw_value(key: str, raw: Any) -> str:
    """Format a raw ExifTool value for display."""
    if raw is None:
        return ""
    txt = str(raw).strip()
    if "Binary data" in txt:
        return ""
    if key.endswith("ExposureTimes"):
        return txt.split()[0]
    if key.endswith("ISOSpeeds"):
        return txt.split()[0]
    if key.endswith("CameraTemperature"):
        parts = txt.split()
        try:
            return f"{int(round(float(parts[0])))} C"
        except Exception:
            return txt
    parts = txt.split()
    if len(parts) > 1 and all(
        p.replace(".", "", 1).replace("-", "", 1).isdigit() for p in parts[:3]
    ):
        return parts[0]
    return txt


# ── Rotation helpers ────────────────────────────────────────────────────────


def get_rotation_from_metadata(records: list[dict[str, Any]]) -> int:
    """Extract rotation from ExifTool metadata (AutoRotation / Rotation tags)."""
    for rec in ensure_records_list(records):
        if not isinstance(rec, dict):
            continue
        flat = flatten_record(rec)
        if "Main:AutoRotation" in flat:
            ar = flat["Main:AutoRotation"]
            if ar:
                ar_lower = str(ar).lower().strip()
                if ar_lower == "down":
                    return 180
                elif ar_lower == "up":
                    return 0
                elif ar_lower == "left":
                    return 270
                elif ar_lower == "right":
                    return 90
        if "Main:Rotation" in flat:
            try:
                return int(float(str(flat["Main:Rotation"]).strip())) % 360
            except (ValueError, TypeError):
                pass
    return 0


def get_container_rotation(ffprobe_exe: str, video_path: str | Path) -> int:
    """Read the 'rotate' tag from the MP4 container metadata using ffprobe."""
    if isinstance(video_path, list):
        video_path = video_path[0] if video_path else None
    if video_path is None:
        return 0
    from src.media_probe_cache import extract_container_rotation, is_unpatched_subprocess, probe_media_container
    if is_unpatched_subprocess(subprocess) and Path(str(video_path)).is_file():
        try:
            return extract_container_rotation(probe_media_container(video_path, ffprobe_exe))
        except Exception:
            return 0
    from src.project_load_log import is_load_logging_active, record_mp4_open, record_subprocess, load_span
    _active = is_load_logging_active()
    _t0_ns = 0
    if _active:
        import time as _t
        record_mp4_open(video_path, "telemetry_extract.get_container_rotation", "container_rotation", parser="ffprobe")
        _t0_ns = _t.perf_counter_ns()
    try:
        with load_span("MP4", "get_container_rotation", file=Path(str(video_path)).name):
            p = subprocess.run(
                [
                    ffprobe_exe,
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream_tags=rotate:stream_side_data=rotation",
                    "-of",
                    "json",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
            )
        if _active:
            import time as _t
            record_subprocess(
                str(ffprobe_exe), "get_container_rotation",
                (_t.perf_counter_ns() - _t0_ns) / 1_000_000.0,
                rc=p.returncode, target=str(video_path), t_start_ns=_t0_ns,
            )
        if p.returncode != 0:
            return 0
        data = json.loads(p.stdout)
        streams = data.get("streams", [])
        if streams:
            rotate_tag = streams[0].get("tags", {}).get("rotate", None)
            if rotate_tag is not None:
                return int(float(str(rotate_tag))) % 360
            for sd in streams[0].get("side_data_list", []):
                rot = sd.get("rotation", None)
                if rot is not None:
                    r_val = int(round(float(str(rot))))
                    return 270 if r_val == -270 else (-r_val) % 360
    except Exception:
        pass
    return 0
