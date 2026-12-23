"""High-performance native C++ GPMF extraction interface for SportCamHUD.

Extracts GoPro telemetry directly from MP4 container via compiled C++ mp4reader
and gpmf-parser, bypassing FFmpeg raw stream extraction and Python byte decoding.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

_native_module = None
_native_checked = False

NATIVE_CHANNEL_KEYS = (
    "speed_samples", "alt_samples", "track_samples", "gps_track",
    "speed_3d_samples", "track_3d_samples",
    "accelerometer_samples", "gyroscope_samples", "iso_samples",
    "exposure_samples", "temperature_samples",
)


def _channel_len(value: Any) -> int:
    """Sample count of a channel: a list of tuples, or the native [ts, x, y, z] ndarray (ACC/GYRO)."""
    return 0 if value is None else len(value)


def native_channel_counts(native_data: dict[str, Any] | None) -> dict[str, int]:
    """Return channel counts without making acceptance depend on GPS."""
    data = native_data or {}
    return {key: _channel_len(data.get(key)) for key in NATIVE_CHANNEL_KEYS}


def native_channels_used(native_data: dict[str, Any] | None) -> tuple[str, ...]:
    return tuple(key for key, count in native_channel_counts(native_data).items() if count > 0)


def missing_native_channels(native_data: dict[str, Any] | None) -> tuple[str, ...]:
    if not native_data:
        return NATIVE_CHANNEL_KEYS
    present = set(native_data.get("present_channels", []))
    if not present:
        return tuple(key for key, count in native_channel_counts(native_data).items() if count == 0)
    
    # Map GPMF 4CC to our channel keys
    FOURCC_MAP = {
        "GPS5": ("gps_track", "speed_samples", "alt_samples", "track_samples"),
        "GPS9": ("gps_track", "speed_samples", "alt_samples", "track_samples"),
        "ACCL": ("accelerometer_samples",),
        "GYRO": ("gyroscope_samples",),
        "ISOS": ("iso_samples",),
        "SHUT": ("exposure_samples",),
        "CORI": (), # Camera orientation
        "IORI": (), # Image orientation
        "GRAV": (), # Gravity
        "WBAL": (), # White balance
    }
    
    expected_keys = set()
    for fourcc in present:
        if fourcc in FOURCC_MAP:
            expected_keys.update(FOURCC_MAP[fourcc])
            
    # Always expect temperature if any IMU is present
    if "ACCL" in present or "GYRO" in present:
        expected_keys.add("temperature_samples")

    # P10.53C: when the native module already parsed GPS with fix/DOP filtering,
    # empty GPS channels mean 0 valid-fix samples (e.g. indoor/garage start),
    # NOT a missing/unparsed channel that requires legacy Python fallback.
    gps_already_filtered = bool(
        native_data.get("gps_filter_version")
        or ("gps_quality" in native_data and isinstance(native_data.get("gps_quality"), dict))
    )
    if gps_already_filtered:
        for gps_key in ("gps_track", "speed_samples", "speed_3d_samples", "alt_samples", "track_samples", "track_3d_samples"):
            expected_keys.discard(gps_key)

    return tuple(key for key, count in native_channel_counts(native_data).items() if count == 0 and key in expected_keys)


def native_result_usable(native_data: dict[str, Any] | None) -> bool:
    """A valid IMU-only result is usable even when the GPS channel is empty."""
    return bool(native_data and native_data.get("success") and native_channels_used(native_data))


def merge_native_channel_data(
    native_data: dict[str, Any], fallback_data: dict[str, Any] | None,
) -> dict[str, Any]:
    """Fill only empty native channels from a single legacy-parser pass."""
    merged = dict(native_data)
    for key in NATIVE_CHANNEL_KEYS + ("heading_samples", "slope_samples", "start_dt_utc"):
        if key == "start_dt_utc":
            if not merged.get(key) and (fallback_data or {}).get(key):
                merged[key] = fallback_data[key]
        elif not _channel_len(merged.get(key)) and _channel_len((fallback_data or {}).get(key)):
            merged[key] = fallback_data[key]
    return merged


def extract_missing_gpmf_channels(
    records: list[dict], missing: tuple[str, ...],
) -> dict[str, Any]:
    """Extract only missing families from already parsed GPMF records.

    The source is parsed once by the caller. This function deliberately does
    not call the aggregate TelemetryDataManager loader, which would repeat
    ACC/GYRO work for channels already supplied by native code.
    """
    from src.telemetry_extract import (
        extract_accelerometer_samples, extract_altitude_samples,
        extract_exposure_samples, extract_gps_track, extract_gyroscope_samples,
        extract_iso_samples, extract_speed_samples, extract_temperature_samples,
        extract_track_samples, extract_speed_3d_samples, extract_track_3d_samples,
    )

    extractors = {
        "speed_samples": extract_speed_samples,
        "speed_3d_samples": extract_speed_3d_samples,
        "alt_samples": extract_altitude_samples,
        "track_samples": extract_track_samples,
        "track_3d_samples": extract_track_3d_samples,
        "gps_track": extract_gps_track,
        "accelerometer_samples": extract_accelerometer_samples,
        "gyroscope_samples": extract_gyroscope_samples,
        "iso_samples": extract_iso_samples,
        "exposure_samples": extract_exposure_samples,
        "temperature_samples": extract_temperature_samples,
    }
    fallback: dict[str, Any] = {}
    for key in missing:
        fn = extractors.get(key)
        if fn is None:
            continue
        try:
            fallback[key] = fn(records)
        except Exception as exc:
            print(f"[GPMF partial fallback] channel={key} error={exc}", flush=True)

    if "heading_samples" in missing:
        try:
            from src.telemetry_heading import derive_heading_samples
            fallback["heading_samples"] = derive_heading_samples(
                fallback.get("gps_track", []), fallback.get("speed_samples", [])
            )
        except Exception:
            pass
    if "slope_samples" in missing:
        try:
            from src.telemetry_slope import derive_slope_from_streams
            fallback["slope_samples"] = derive_slope_from_streams(
                fallback.get("track_samples", []), fallback.get("alt_samples", [])
            )
        except Exception:
            pass
    return _datetime_samples_to_native(fallback)


def _datetime_samples_to_native(data: dict[str, Any]) -> dict[str, Any]:
    """Convert legacy datetime tuples to the native float-timestamp contract."""
    def ts(value: Any) -> float:
        return value.timestamp() if hasattr(value, "timestamp") else float(value)

    converted = dict(data)
    scalar_keys = {
        "speed_samples", "alt_samples", "track_samples", "iso_samples",
        "exposure_samples", "temperature_samples", "heading_samples", "slope_samples",
    }
    for key in scalar_keys:
        converted[key] = [(ts(item[0]), item[1]) for item in data.get(key, [])]
    converted["gps_track"] = [
        (ts(item[0]), item[1], item[2]) for item in data.get("gps_track", [])
    ]
    for key in ("accelerometer_samples", "gyroscope_samples"):
        converted[key] = [
            (ts(item[0]), tuple(item[1])) for item in data.get(key, [])
        ]
    return converted

def _get_native_module():
    global _native_module, _native_checked
    if _native_checked:
        return _native_module
    _native_checked = True

    # Check common runtime and native common directories
    try:
        from src.runtime_paths import get_app_root
        app_root = get_app_root()
    except Exception:
        app_root = Path(__file__).resolve().parents[1]
    candidates = [
        app_root / "runtime" / "common" / "telemetry" / "gpmf",
        app_root / "src" / "native" / "common" / "gpmf",
        Path(__file__).resolve().parent / "native" / "gpmf",
    ]
    for c in candidates:
        if c.exists() and str(c) not in sys.path:
            sys.path.insert(0, str(c))

    try:
        import sc_h_gpmf_native
        _native_module = sc_h_gpmf_native
    except ImportError:
        _native_module = None
    return _native_module


# Compass API of the native module (P10.61E3): extract_orientation, integrate_gyro_attitude,
# apply_reference_correction and the "orientation" entry of extract_gpmf_dict.
COMPASS_API_VERSION = 1


def compass_native_module():
    """Native module with the compass API, or None (older binary / SC_H_COMPASS_NATIVE=0)."""
    if os.environ.get("SC_H_COMPASS_NATIVE", "1").strip() == "0":
        return None
    mod = _get_native_module()
    return mod if getattr(mod, "COMPASS_API_VERSION", 0) == COMPASS_API_VERSION else None


def is_native_gpmf_available() -> bool:
    """Return True if native C++ GPMF parser is compiled and loadable."""
    return _get_native_module() is not None


def extract_gpmf_native(video_path: str | Path, metadata_only: bool = False) -> dict[str, Any] | None:
    """Extract telemetry dictionary directly from MP4 using native C++ parser.

    Returns dict containing canonical telemetry streams, or None on failure.
    """
    mod = _get_native_module()
    if mod is None:
        return None

    from src.project_load_log import is_load_logging_active, load_span, record_mp4_open
    path_str = str(video_path)
    _active = is_load_logging_active()
    if _active:
        record_mp4_open(
            video_path,
            "telemetry_native_gpmf.extract_gpmf_native",
            "gpmf_metadata_only" if metadata_only else "gpmf_full_extract",
            parser="native_cpp(sc_h_gpmf_native)",
        )
    try:
        span_name = "native.gpmf_metadata_only" if metadata_only else "native.gpmf_full_extract"
        with load_span("GPMF", span_name, file=Path(path_str).name, parser="native_cpp") as meta:
            res = mod.extract_gpmf_dict(path_str, metadata_only)
            if _active and res and res.get("success"):
                _g = res.get("gps_track")
                _a = res.get("accelerometer_samples")
                _gy = res.get("gyroscope_samples")
                meta["gps"] = len(_g) if _g is not None else 0
                meta["acc"] = len(_a) if _a is not None else 0
                meta["gyro"] = len(_gy) if _gy is not None else 0
        if res and res.get("success"):
            # CORI/GRAV came with the same pass; the compass worker turns it into its disk cache.
            orientation = res.pop("orientation", None)
            if orientation is not None and compass_native_module() is not None:
                from src.telemetry_compass_orientation import offer_native_orientation
                offer_native_orientation(video_path, orientation)
            return res
        return None
    except Exception as exc:
        print(f"[Native GPMF] Error parsing {path_str}: {exc}", flush=True)
        return None


# 2 (P10.51): chapter-file anchor (session-relative STMP) + anchor_method fields.
# 3 (P10.53C): first_gps comes strictly from fix/DOP-qualified GPS points.
GPMF_LIGHT_CACHE_VERSION = 3
_IN_MEMORY_LIGHT_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}


def get_gpmf_light_metadata(video_path: str | Path, use_cache: bool = True) -> dict[str, Any] | None:
    """Extract or load cached lightweight GPMF metadata (start_dt, first_gps, duration, camera).

    Guarantees:
    - Never performs full telemetry extraction (GPS/ACCL/GYRO/TMPC).
    - Checks in-memory cache first (0 ms).
    - Checks central AppData cache (%LOCALAPPDATA%\\SportCamHUD\\cache\\media\\<key>\\gpmf_light.json).
    - Validates cache against source size and mtime_ns fingerprint.
    - If missing, executes native C++ parser with metadata_only=True and writes cache.
    """
    path = Path(video_path)
    if not path.exists():
        return None

    path_resolved = str(path.resolve())
    try:
        stat = path.stat()
    except Exception:
        stat = None

    from src.project_load_log import is_load_logging_active, record_cache_event
    if use_cache and stat and path_resolved in _IN_MEMORY_LIGHT_CACHE:
        cached_mtime, cached_size, cached_data = _IN_MEMORY_LIGHT_CACHE[path_resolved]
        if cached_mtime == stat.st_mtime_ns and cached_size == stat.st_size:
            if is_load_logging_active():
                record_cache_event("gpmf_light", "HIT", source=str(path), detail="in_memory")
            return dict(cached_data)

    from src.telemetry_cache_manager import (
        get_gpmf_light_json_path,
        get_gpmf_light_metadata_path,
        atomic_save_json,
        log_cache_event,
    )

    if use_cache and stat:
        try:
            json_path = get_gpmf_light_json_path(path, create_dir=False)
            meta_path = get_gpmf_light_metadata_path(path, create_dir=False)
            if json_path.exists() and meta_path.exists():
                import json
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                contract = meta.get("_gpmf_light_cache", {})
                if (
                    contract.get("version") == GPMF_LIGHT_CACHE_VERSION
                    and contract.get("source_size") == stat.st_size
                    and contract.get("source_mtime_ns") == stat.st_mtime_ns
                ):
                    data = json.loads(json_path.read_text(encoding="utf-8"))
                    if data and data.get("success"):
                        if data.get("first_gps"):
                            data["first_gps"] = tuple(data["first_gps"])
                        _IN_MEMORY_LIGHT_CACHE[path_resolved] = (stat.st_mtime_ns, stat.st_size, data)
                        log_cache_event(path, "HIT", json_path, extra="gpmf_light")
                        if is_load_logging_active():
                            record_cache_event("gpmf_light", "HIT", source=str(path), detail="disk")
                        return dict(data)
        except Exception:
            pass

    if is_load_logging_active():
        record_cache_event("gpmf_light", "MISS", source=str(path))
    # Extract via native C++ parser with metadata_only=True
    raw = extract_gpmf_native(path, metadata_only=True)
    if not raw or not raw.get("success"):
        return None

    gps_track = raw.get("gps_track", [])
    first_gps = (gps_track[0][1], gps_track[0][2]) if gps_track else None
    light_meta = {
        "success": True,
        "camera_model": raw.get("camera_model") or "GoPro",
        "duration_sec": raw.get("duration_sec"),
        "payload_count": raw.get("payload_count"),
        "start_dt_utc": raw.get("start_dt_utc"),
        "start_dt_str": raw.get("start_dt_str"),
        "first_gps": first_gps,
        # P10.51: present only from a module with the chapter-aware anchor rule.
        "anchor_method": raw.get("anchor_method"),
        "session_offset_s": raw.get("session_offset_s"),
        "stmp_realtime": raw.get("stmp_realtime"),
    }

    if stat:
        _IN_MEMORY_LIGHT_CACHE[path_resolved] = (stat.st_mtime_ns, stat.st_size, light_meta)
        try:
            json_path = get_gpmf_light_json_path(path, create_dir=True)
            meta_path = get_gpmf_light_metadata_path(path, create_dir=True)
            atomic_save_json(json_path, light_meta)
            atomic_save_json(
                meta_path,
                {
                    "_gpmf_light_cache": {
                        "version": GPMF_LIGHT_CACHE_VERSION,
                        "source_size": stat.st_size,
                        "source_mtime_ns": stat.st_mtime_ns,
                    }
                },
            )
            log_cache_event(path, "MISS", json_path, extra="gpmf_light")
            if is_load_logging_active():
                record_cache_event("gpmf_light", "WRITE", source=str(path))
        except Exception:
            pass

    return dict(light_meta)


def populate_telemetry_from_native(
    video_path: Path,
    native_data: dict[str, Any],
    manager: Any,
) -> None:
    """Populate a TelemetryDataManager instance with data from native parser."""
    from src.telemetry_heading import derive_heading_samples
    from src.telemetry_slope import derive_slope_from_streams
    from src.telemetry_resolver import GpmfGpsSeries

    def to_dt_list(samples: list) -> list:
        return [(datetime.fromtimestamp(ts, tz=timezone.utc), val) for ts, val in samples]

    def to_dt_track(track: list) -> list:
        return [(datetime.fromtimestamp(ts, tz=timezone.utc), lat, lon) for ts, lat, lon in track]

    def _opt_dt(ts_val: Any) -> Optional[datetime]:
        if ts_val is None:
            return None
        try:
            f = float(ts_val)
            return datetime.fromtimestamp(f, tz=timezone.utc) if f > 0.0 else None
        except (TypeError, ValueError):
            return None

    seg_2d = tuple(int(i) for i in (native_data.get("gps_2d_segment_start_indices") or ()))
    seg_3d = tuple(int(i) for i in (native_data.get("gps_3d_segment_start_indices") or ()))
    seg_spd2 = tuple(int(i) for i in (native_data.get("speed_2d_segment_start_indices") or seg_2d))
    seg_spd3 = tuple(int(i) for i in (native_data.get("speed_3d_segment_start_indices") or seg_3d))
    seg_alt = tuple(int(i) for i in (native_data.get("alt_segment_start_indices") or seg_3d))
    trail_2d = _opt_dt(native_data.get("gps_2d_trailing_no_fix_after"))
    trail_3d = _opt_dt(native_data.get("gps_3d_trailing_no_fix_after"))
    is_filtered = bool(native_data.get("gps_filter_version") or "gps_quality" in native_data)

    from src.project_load_log import load_span
    with load_span("GPS", "native.populate_gps_series", file=video_path.name) as _gps_meta:
        raw_spd2 = to_dt_list(native_data.get("speed_samples", []))
        raw_spd3 = to_dt_list(native_data.get("speed_3d_samples", []))
        raw_alt = to_dt_list(native_data.get("alt_samples", []))
        raw_trk2 = to_dt_list(native_data.get("track_samples", []))
        raw_trk3 = to_dt_list(native_data.get("track_3d_samples", []))
        raw_gps = to_dt_track(native_data.get("gps_track", []))
        _gps_meta["gps_pts"] = len(raw_gps)
        _gps_meta["speed_pts"] = len(raw_spd2)

    if is_filtered:
        manager.speed_samples = GpmfGpsSeries(
            raw_spd2,
            source_start=raw_spd2[0][0] if raw_spd2 else None,
            zero_before_first=False,
            segment_start_indices=seg_spd2,
            missing_in_gaps=True,
            trailing_no_fix_after=trail_2d,
        )
        manager.speed_3d_samples = GpmfGpsSeries(
            raw_spd3,
            source_start=raw_spd3[0][0] if raw_spd3 else None,
            zero_before_first=False,
            segment_start_indices=seg_spd3,
            missing_in_gaps=True,
            trailing_no_fix_after=trail_3d,
        )
        manager.alt_samples = GpmfGpsSeries(
            raw_alt,
            source_start=raw_alt[0][0] if raw_alt else None,
            zero_before_first=False,
            segment_start_indices=seg_alt,
            missing_in_gaps=True,
            trailing_no_fix_after=trail_3d,
        )
        manager.track_samples = GpmfGpsSeries(
            raw_trk2,
            source_start=raw_trk2[0][0] if raw_trk2 else None,
            zero_before_first=True,
            segment_start_indices=seg_2d,
            missing_in_gaps=False,
        )
        manager.track_3d_samples = GpmfGpsSeries(
            raw_trk3,
            source_start=raw_trk3[0][0] if raw_trk3 else None,
            zero_before_first=True,
            segment_start_indices=seg_3d,
            missing_in_gaps=False,
        )
        manager.gps_track = GpmfGpsSeries(
            raw_gps,
            source_start=raw_gps[0][0] if raw_gps else None,
            zero_before_first=False,
            segment_start_indices=seg_2d,
            missing_in_gaps=False,
        )
    else:
        manager.speed_samples = raw_spd2
        manager.speed_3d_samples = raw_spd3
        manager.alt_samples = raw_alt
        manager.track_samples = raw_trk2
        manager.track_3d_samples = raw_trk3
        manager.gps_track = raw_gps

    if "gps_quality" in native_data:
        manager.gps_quality = dict(native_data.get("gps_quality") or {})
    if "gps_fix_samples" in native_data:
        manager.gps_fix_samples = to_dt_list(native_data.get("gps_fix_samples", []))
    if "gps_dop_samples" in native_data:
        manager.gps_dop_samples = to_dt_list(native_data.get("gps_dop_samples", []))
    if not manager.speed_3d_samples and not is_filtered and getattr(manager, "records", None):
        from src.telemetry_extract import extract_speed_3d_samples
        manager.speed_3d_samples = extract_speed_3d_samples(manager.records)
    if not manager.track_3d_samples and not is_filtered and getattr(manager, "records", None):
        from src.telemetry_extract import extract_track_3d_samples
        manager.track_3d_samples = extract_track_3d_samples(manager.records)
    # Keep high-rate IMU in contiguous NumPy/LazySampleList form.  This avoids
    # datetime/tuple materialization for every ACC/GYRO sample on the native path.
    import numpy as np
    from src.telemetry_processed_cache import LazySampleList

    def vector_array(samples: Any) -> np.ndarray:
        if isinstance(samples, np.ndarray):
            # Native module: already [ts, x, y, z] float64 rows.
            return np.ascontiguousarray(samples, dtype=np.float64).reshape(-1, 4)
        if not samples:
            return np.zeros((0, 4), dtype=np.float64)
        # Fast flattening with generator, then fromiter, then reshape
        def _flatten():
            for ts, vec in samples:
                yield float(ts)
                yield float(vec[0])
                yield float(vec[1])
                yield float(vec[2])
        return np.fromiter(_flatten(), dtype=np.float64).reshape(-1, 4)

    with load_span("IMU", "native.populate_imu_arrays", file=video_path.name) as _imu_meta:
        manager.accelerometer_array = vector_array(native_data.get("accelerometer_samples", []))
        manager.gyroscope_array = vector_array(native_data.get("gyroscope_samples", []))
        manager.accelerometer_samples = LazySampleList(
            manager.accelerometer_array, is_vector=True, tz_aware=True,
            audit_label="native_accelerometer_samples",
        )
        manager.gyroscope_samples = LazySampleList(
            manager.gyroscope_array, is_vector=True, tz_aware=True,
            audit_label="native_gyroscope_samples",
        )
        _imu_meta["acc"] = len(manager.accelerometer_array)
        _imu_meta["gyro"] = len(manager.gyroscope_array)
    def _scalar_lazy(samples: Any, label: str) -> Any:
        if not samples:
            return []
        if isinstance(samples, np.ndarray):
            arr = np.ascontiguousarray(samples, dtype=np.float64).reshape(-1, 2)
        else:
            arr = np.asarray(samples, dtype=np.float64).reshape(-1, 2)
        return LazySampleList(arr, is_vector=False, tz_aware=True, audit_label=label)

    manager.iso_samples = _scalar_lazy(native_data.get("iso_samples", []), "native_iso_samples")
    manager.exposure_samples = _scalar_lazy(native_data.get("exposure_samples", []), "native_exposure_samples")
    manager.temperature_samples = _scalar_lazy(native_data.get("temperature_samples", []), "native_temperature_samples")

    start_ts = native_data.get("start_dt_utc", 0.0)
    # Prefer exact resolution from clip if available; avoid pre-GPS-lock default clock (e.g. 2021)
    try:
        from src.multifile import resolve_clip_timestamp
        res = resolve_clip_timestamp(video_path)
        if res.absolute_start_dt is not None:
            manager.start_dt_utc = res.absolute_start_dt.replace(tzinfo=timezone.utc) if res.absolute_start_dt.tzinfo is None else res.absolute_start_dt
        elif start_ts > 0.0:
            manager.start_dt_utc = datetime.fromtimestamp(start_ts, tz=timezone.utc)
    except Exception:
        if start_ts > 0.0:
            manager.start_dt_utc = datetime.fromtimestamp(start_ts, tz=timezone.utc)

    # Standard post-processing (smoothing, vector components, derived heading/slope)
    with load_span("GPS", "native.smooth_and_derive", file=video_path.name):
        manager.smooth_all_gpmf()
        manager.heading_samples = derive_heading_samples(manager.gps_track, manager.speed_samples)
        manager.slope_samples = derive_slope_from_streams(manager.track_samples, manager.alt_samples)
    with load_span("IMU", "native.set_vector_series", file=video_path.name):
        manager._set_vector_series_from_array(manager.accelerometer_array, "accel")
        manager._set_vector_series_from_array(manager.gyroscope_array, "gyro")
    if manager.temperature_samples:
        print(f"[TMPC Telemetry] temperature_samples={len(manager.temperature_samples)}", flush=True)
