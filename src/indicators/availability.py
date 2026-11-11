"""Central indicator telemetry data availability engine.

Determines whether each indicator in a layout has an available project-level
data source, distinguishing between:
  Case A: Data source does not exist in the project at all -> HIDE completely
          (no box, no label, no unit, no icon, no '--', no empty chart).
  Case B: Data source exists in the project, but is temporarily None in a frame
          -> SHOW with '--' placeholder.

This module guarantees parity across GUI preview, CPU final render, and native
GPU exporters (AMD, Intel, NVIDIA).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping

from src.telemetry_resolver import (
    canonical_telemetry_field,
    resolve_distance_samples,
    SOURCE_ALIASES,
)
from src.telemetry_compass_hybrid import hybrid_enabled


def _has_samples(val: Any) -> bool:
    """Return True if val represents a non-empty telemetry series or array."""
    if val is None:
        return False
    if hasattr(val, "__len__"):
        return len(val) > 0
    if hasattr(val, "shape"):
        return getattr(val, "size", 0) > 0
    return bool(val)


def _has_track(val: Any) -> bool:
    """Return True if val represents a valid GPS track with at least 2 points."""
    if val is None:
        return False
    if hasattr(val, "__len__"):
        return len(val) >= 2
    return False


def _has_roll_timeline(cache: Any) -> bool:
    """A cached roll timeline proves IMU data only when it has samples.

    ``_lean_roll_cache`` also stores the *empty* result of a computation that
    found no usable accel/gyro data; that entry must not count as available.
    """
    if not cache:
        return False
    try:
        return any(timeline is not None and len(timeline) > 0 for timeline in list(cache.values()))
    except Exception:
        return False


def _extract_telemetry_sources(telemetry: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Consolidate data sources from either a TelemetryDataManager or explicit kwargs."""
    data: dict[str, Any] = {}

    keys = (
        "speed_samples", "track_samples", "alt_samples", "speed_3d_samples", "track_3d_samples",
        "iso_samples", "exposure_samples", "temperature_samples",
        "heading_samples", "slope_samples",
        "accelerometer_samples", "gyroscope_samples", "quaternion_samples",
        "camera_metadata", "gps_track",
        "gpx_speed_samples", "gpx_track_samples", "gpx_alt_samples", "gpx_speed_3d_samples", "gpx_track_3d_samples",
        "gpx_power_samples", "gpx_atemp_samples", "gpx_hr_samples",
        "gpx_cad_samples", "gpx_battery_samples", "gpx_heading_samples",
        "gpx_slope_samples", "gpx_gps_track",
        "fit_data", "fit_gps_track", "available_fit_fields",
        "video_duration_s", "start_dt_utc", "video_timeline",
        "accelerometer_array", "gyroscope_array", "_lean_roll_cache",
        "accel_x_samples", "gyro_x_samples",
    )

    for k in keys:
        if k in kwargs and kwargs[k] is not None:
            data[k] = kwargs[k]
        elif telemetry is not None:
            val = getattr(telemetry, k, None)
            if val is not None:
                data[k] = val

    # Common aliases / fallbacks
    if "video_duration_s" not in data and telemetry is not None:
        data["video_duration_s"] = getattr(telemetry, "video_duration", 0.0)

    return data


def _check_source_for_field(
    field: str, source: str, data: dict[str, Any], mode: str = "2d"
) -> tuple[bool, str]:
    """Check if *source* provides valid data for *field* (supporting 2d and 3d modes)."""
    field_lower = field.lower()
    source_lower = source.lower()
    mode_lower = str(mode or "2d").lower()

    if source_lower == "gpmf":
        if field_lower in ("speed", "enhanced_speed", "ground_speed"):
            if mode_lower == "3d":
                if _has_samples(data.get("speed_3d_samples")):
                    return True, "source=gpmf (3d)"
                return False, "gpmf has no 3D speed samples"
            if _has_samples(data.get("speed_samples")):
                return True, "source=gpmf"
            return False, "gpmf has no speed samples"
        if field_lower in ("distance", "dist", "track"):
            if mode_lower == "3d":
                if _has_samples(data.get("track_3d_samples")):
                    return True, "source=gpmf (3d)"
                if _has_samples(data.get("track_samples")) and _has_samples(data.get("alt_samples")):
                    return True, "source=gpmf (3d)"
                return False, "gpmf has no 3D distance samples (requires altitude)"
            if _has_samples(data.get("track_samples")):
                return True, "source=gpmf"
            return False, "gpmf has no distance samples"
        if field_lower in ("alt", "altitude", "enhanced_altitude"):
            if _has_samples(data.get("alt_samples")):
                return True, "source=gpmf"
            return False, "gpmf has no altitude samples"
        if field_lower == "iso":
            if _has_samples(data.get("iso_samples")):
                return True, "source=gpmf"
            cm = data.get("camera_metadata")
            if isinstance(cm, dict) and cm.get("iso"):
                return True, "source=camera"
            return False, "gpmf has no ISO samples"
        if field_lower == "exposure":
            if _has_samples(data.get("exposure_samples")):
                return True, "source=gpmf"
            cm = data.get("camera_metadata")
            if isinstance(cm, dict) and cm.get("exposure"):
                return True, "source=camera"
            return False, "gpmf has no exposure samples"
        if field_lower in ("temp", "atemp", "temperature", "garmin_temperature"):
            if _has_samples(data.get("temperature_samples")):
                return True, "source=gpmf"
            return False, "gpmf has no temperature samples"
        if field_lower in ("heading", "compass"):
            if _has_samples(data.get("heading_samples")) or _has_track(data.get("gps_track")):
                return True, "source=gpmf"
            return False, "gpmf has no heading or GPS track"
        if field_lower == "slope":
            if _has_samples(data.get("slope_samples")) or (
                _has_track(data.get("gps_track")) and _has_samples(data.get("alt_samples"))
            ):
                return True, "source=gpmf"
            return False, "gpmf has no slope data"
        if field_lower in ("hr", "heart_rate", "cad", "cadence", "power", "battery"):
            return False, f"gpmf does not provide {field}"
        return False, f"gpmf has no stream for '{field}'"

    if source_lower == "fit":
        fit_d = data.get("fit_data")
        if not fit_d or not isinstance(fit_d, (dict, Mapping)):
            return False, "no FIT dataset loaded"

        has_fit_alt = (
            _has_samples(fit_d.get("enhanced_altitude"))
            or _has_samples(fit_d.get("alt"))
            or _has_samples(fit_d.get("altitude"))
        )

        if field_lower in ("speed", "enhanced_speed", "ground_speed"):
            has_fit_spd = _has_samples(fit_d.get("enhanced_speed")) or _has_samples(fit_d.get("speed"))
            if mode_lower == "3d":
                if _has_samples(fit_d.get("speed_3d")):
                    return True, "source=fit (3d)"
                if has_fit_spd and has_fit_alt:
                    return True, "source=fit (3d)"
                return False, "fit has no 3D speed samples (requires altitude)"
            if has_fit_spd:
                return True, "source=fit"
            return False, "fit has no speed samples"
        if field_lower in ("distance", "dist", "track"):
            fit_dist = resolve_distance_samples("fit", fit_data=fit_d)
            if mode_lower == "3d":
                if _has_samples(fit_d.get("track_3d")):
                    return True, "source=fit (3d)"
                if _has_samples(fit_dist) and has_fit_alt:
                    return True, "source=fit (3d)"
                return False, "fit has no 3D distance samples (requires altitude)"
            if _has_samples(fit_dist):
                return True, "source=fit"
            return False, "fit has no distance samples"
        if field_lower in ("alt", "altitude", "enhanced_altitude"):
            if has_fit_alt:
                return True, "source=fit"
            return False, "fit has no altitude samples"
        if field_lower in ("hr", "heart_rate"):
            if _has_samples(fit_d.get("hr")) or _has_samples(fit_d.get("heart_rate")):
                return True, "source=fit"
            return False, "fit has no HR samples"
        if field_lower in ("cad", "cadence"):
            if _has_samples(fit_d.get("cad")) or _has_samples(fit_d.get("cadence")):
                return True, "source=fit"
            return False, "fit has no cadence samples"
        if field_lower in ("power", "curvpower", "curv_power"):
            power_aliases = ("power", "curVpower", "curVPower", "curvpower")
            if any(_has_samples(fit_d.get(k)) for k in power_aliases):
                return True, "source=fit"
            return False, "fit has no power samples"
        if field_lower in ("battery", "battery_soc", "garmin_battery_percent", "battery_pct", "battery_level", "garmin_battery_voltage", "battery_voltage"):
            bat_aliases = ("battery", "battery_soc", "garmin_battery_percent", "battery_pct", "battery_level", "garmin_battery_voltage", "battery_voltage")
            if any(_has_samples(fit_d.get(k)) for k in bat_aliases):
                return True, "source=fit"
            return False, "fit has no battery samples"
        if field_lower in ("temp", "atemp", "temperature", "garmin_temperature"):
            temp_aliases = ("atemp", "temperature", "garmin_temperature", "device_temperature")
            if any(_has_samples(fit_d.get(k)) for k in temp_aliases):
                return True, "source=fit"
            return False, "fit has no temperature samples"
        if field_lower in ("heading", "compass"):
            if _has_samples(fit_d.get("heading")) or _has_track(data.get("fit_gps_track")):
                return True, "source=fit"
            return False, "fit has no heading or GPS track"
        if field_lower == "slope":
            if _has_samples(fit_d.get("slope")):
                return True, "source=fit"
            return False, "fit has no slope data"

        aliases = SOURCE_ALIASES.get("fit", {}).get(field_lower, (field_lower,))
        for name in aliases:
            if _has_samples(fit_d.get(name)):
                return True, "source=fit"
        lower_map = {str(k).lower(): k for k in fit_d.keys()}
        for name in aliases:
            mk = lower_map.get(str(name).lower())
            if mk and _has_samples(fit_d.get(mk)):
                return True, "source=fit"
        return False, f"fit has no field '{field}'"

    if source_lower == "gpx":
        has_gpx_alt = _has_samples(data.get("gpx_alt_samples"))
        if field_lower in ("speed", "enhanced_speed", "ground_speed"):
            has_gpx_spd = _has_samples(data.get("gpx_speed_samples"))
            if mode_lower == "3d":
                if _has_samples(data.get("gpx_speed_3d_samples")):
                    return True, "source=gpx (3d)"
                if has_gpx_spd and has_gpx_alt:
                    return True, "source=gpx (3d)"
                return False, "gpx has no 3D speed samples (requires altitude)"
            if has_gpx_spd:
                return True, "source=gpx"
            return False, "gpx has no speed samples"
        if field_lower in ("distance", "dist", "track"):
            has_gpx_dist = _has_samples(data.get("gpx_track_samples"))
            if mode_lower == "3d":
                if _has_samples(data.get("gpx_track_3d_samples")):
                    return True, "source=gpx (3d)"
                if has_gpx_dist and has_gpx_alt:
                    return True, "source=gpx (3d)"
                return False, "gpx has no 3D distance samples (requires altitude)"
            if has_gpx_dist:
                return True, "source=gpx"
            return False, "gpx has no distance samples"
        if field_lower in ("alt", "altitude", "enhanced_altitude"):
            if has_gpx_alt:
                return True, "source=gpx"
            return False, "gpx has no altitude samples"
        if field_lower in ("hr", "heart_rate"):
            if _has_samples(data.get("gpx_hr_samples")):
                return True, "source=gpx"
            return False, "gpx has no HR samples"
        if field_lower in ("cad", "cadence"):
            if _has_samples(data.get("gpx_cad_samples")):
                return True, "source=gpx"
            return False, "gpx has no cadence samples"
        if field_lower in ("power", "curvpower", "curv_power"):
            if _has_samples(data.get("gpx_power_samples")):
                return True, "source=gpx"
            return False, "gpx has no power samples"
        if field_lower in ("battery", "battery_soc", "battery_pct"):
            if _has_samples(data.get("gpx_battery_samples")):
                return True, "source=gpx"
            return False, "gpx has no battery samples"
        if field_lower in ("temp", "atemp", "temperature"):
            if _has_samples(data.get("gpx_atemp_samples")):
                return True, "source=gpx"
            return False, "gpx has no temperature samples"
        if field_lower in ("heading", "compass"):
            if _has_samples(data.get("gpx_heading_samples")) or _has_track(data.get("gpx_gps_track")):
                return True, "source=gpx"
            return False, "gpx has no heading or GPS track"
        if field_lower == "slope":
            if _has_samples(data.get("gpx_slope_samples")):
                return True, "source=gpx"
            return False, "gpx has no slope data"
        return False, f"gpx has no stream for '{field}'"

    if source_lower == "camera":
        cm = data.get("camera_metadata")
        if isinstance(cm, dict) and field_lower in cm and cm[field_lower] is not None:
            return True, "source=camera"
        return False, f"camera metadata has no field '{field}'"

    return False, f"unrecognized source '{source}'"


def resolve_indicator_source(
    indicator_key: str,
    ind_cfg: Mapping[str, Any],
    telemetry: Any = None,
    allow_fallback: bool = True,
    **kwargs: Any,
) -> tuple[str, bool, bool, str]:
    """Resolve the effective data source for an indicator.

    Returns:
        (resolved_source, is_fallback, is_available, reason)

    Order of automatic priority:
        1. FIT
        2. GPX
        3. GPMF
    """
    key = str(indicator_key).strip()
    cfg = dict(ind_cfg) if ind_cfg else {}
    data = _extract_telemetry_sources(telemetry, kwargs)

    # 1. Time display
    if key == "time_display":
        dur = float(data.get("video_duration_s") or 0.0)
        has_time = dur > 0.0 or data.get("start_dt_utc") is not None or data.get("video_timeline") is not None
        if has_time:
            return "project", False, True, "project timeline available"
        return "none", False, False, "no project timeline or duration"

    # 2. Track map
    if key == "track_map":
        gps_src = str(cfg.get("gps_source") or cfg.get("source") or "auto").strip().lower()
        if telemetry is not None and hasattr(telemetry, "resolve_gps_track"):
            track, selected = telemetry.resolve_gps_track(gps_src)
            is_fb = (gps_src == "auto") or (selected != gps_src)
            return selected, is_fb, len(track) >= 2, f"source={selected}"
        from src.map_gps import map_track, select_source
        supplied = data.get("gps_track")
        if getattr(supplied, "source", "unknown") in ("fit", "gpx", "gpmf"):
            return supplied.source, False, len(supplied) >= 2, f"source={supplied.source}"
        tracks = {s: map_track(data.get(attr), s) for s, attr in
                  [('fit', 'fit_gps_track'), ('gpx', 'gpx_gps_track'), ('gpmf', 'gps_track')]}
        selected, _ = select_source(tracks, gps_src)
        is_fb = (gps_src == "auto") or (selected != gps_src)
        return selected, is_fb, selected != 'none', f"source={selected}"

    # 3. Lean indicator
    if key == "lean_indicator":
        lsrc = str(cfg.get("source", "gyro")).strip().lower()
        if lsrc == "grade":
            slope_src = str(cfg.get("slope_source", "auto")).strip().lower()
            order = ("fit", "gpx", "gpmf") if slope_src in ("", "auto", "default") else ([slope_src] + [c for c in ("fit", "gpx", "gpmf") if c != slope_src])
            for cand in order:
                ok, reason = _check_source_for_field("slope", cand, data)
                if ok:
                    is_fb = (slope_src in ("", "auto", "default")) or (cand != slope_src)
                    return cand, is_fb, True, f"source=grade ({cand})"
            return "none", False, False, "no slope source available"
        else:
            has_imu = (
                _has_samples(data.get("gyroscope_samples"))
                or _has_samples(data.get("accelerometer_samples"))
                or _has_samples(data.get("quaternion_samples"))
                or _has_samples(data.get("gyroscope_array"))
                or _has_samples(data.get("accelerometer_array"))
                or _has_roll_timeline(data.get("_lean_roll_cache"))
            )
            if has_imu:
                return "imu", False, True, "source=imu"
            return "none", False, False, "no IMU / gyro / accelerometer data available"

    # 4. IMU Raw Scalar Fields
    if key.startswith("accel_") and key.endswith("_text"):
        has_accel = (
            _has_samples(data.get("accelerometer_samples"))
            or _has_samples(data.get("accelerometer_array"))
            or _has_samples(data.get("accel_x_samples"))
        )
        if has_accel:
            return "imu", False, True, "source=imu"
        return "none", False, False, "no accelerometer data available"

    if key.startswith("gyro_") and key.endswith("_text"):
        has_gyro = (
            _has_samples(data.get("gyroscope_samples"))
            or _has_samples(data.get("gyroscope_array"))
            or _has_samples(data.get("gyro_x_samples"))
        )
        if has_gyro:
            return "imu", False, True, "source=imu"
        return "none", False, False, "no gyroscope data available"

    # 5. Dynamic FIT Fields (fit_*_text)
    if key.startswith("fit_") and key.endswith("_text"):
        field = canonical_telemetry_field(key)
        fit_d = data.get("fit_data")
        has_fit = fit_d and isinstance(fit_d, (dict, Mapping))
        avail_fit = data.get("available_fit_fields")
        fit_field_ok = False
        if has_fit:
            if avail_fit is not None:
                avail_set = {str(x).lower() for x in avail_fit}
                fit_field_ok = (field.lower() in avail_set or key.lower() in avail_set)
            else:
                fit_field_ok = True
        if fit_field_ok and has_fit:
            aliases = SOURCE_ALIASES.get("fit", {}).get(field, (field,))
            for name in aliases:
                if _has_samples(fit_d.get(name)):
                    return "fit", False, True, f"source=fit (field={name})"
            lower_map = {str(k).lower(): k for k in fit_d.keys()}
            for name in aliases:
                mk = lower_map.get(str(name).lower())
                if mk and _has_samples(fit_d.get(mk)):
                    return "fit", False, True, f"source=fit (field={mk})"

        # If fit dataset does not have this field, check if it's a standard metric eligible for fallback
        if not allow_fallback or field not in ("speed", "enhanced_speed", "ground_speed", "altitude", "alt", "distance", "dist", "heading", "compass"):
            return "fit", False, False, f"no FIT samples for field '{field}'"

    # 6. Standard / Configured Indicators
    field_name = canonical_telemetry_field(cfg.get("field") or key)
    raw_source = cfg.get("source")
    configured = str(raw_source).strip().lower() if raw_source is not None else ""
    is_auto = configured in ("", "auto", "default", "none")

    mode = "2d"
    if field_name in ("speed", "enhanced_speed", "ground_speed"):
        mode = str(cfg.get("speed_mode") or "2d").strip().lower()
    elif field_name in ("distance", "dist", "track"):
        mode = str(cfg.get("distance_mode") or "2d").strip().lower()

    # Mandatory priority order: FIT -> GPX -> GPMF
    if field_name in ("hr", "heart_rate", "cad", "cadence", "power"):
        priority_order = ("fit", "gpx")
    elif field_name in ("battery", "battery_soc", "garmin_battery_percent", "battery_pct"):
        priority_order = ("fit", "gpx")
    elif field_name in ("iso", "exposure"):
        priority_order = ("gpmf", "camera")
    elif field_name in ("dist", "distance", "track"):
        priority_order = ("fit", "gpx", "gpmf")
    elif field_name in ("heading", "compass"):
        priority_order = ("fit", "gpx", "gpmf")
    elif field_name in ("speed", "alt", "altitude", "temp", "atemp", "temperature", "slope"):
        priority_order = ("fit", "gpx", "gpmf")
    else:
        priority_order = ("fit", "gpx", "gpmf", "camera")

    # If user explicitly chose an available source, use it (do not supersede)
    if not is_auto:
        ok, reason = _check_source_for_field(field_name, configured, data, mode=mode)
        if ok:
            if isinstance(ind_cfg, dict):
                ind_cfg["_resolved_source"] = configured
                ind_cfg["_source_fallback"] = False
            return configured, False, True, reason
        # Configured source is UNAVAILABLE. Try fallback via mandatory priority if allowed!
        if allow_fallback:
            fallback_candidates = [c for c in priority_order if c != configured]
            for cand in fallback_candidates:
                cand_ok, cand_reason = _check_source_for_field(field_name, cand, data, mode=mode)
                if cand_ok:
                    if isinstance(ind_cfg, dict):
                        ind_cfg["_resolved_source"] = cand
                        ind_cfg["_source_fallback"] = True
                    return cand, True, True, f"source={cand} (fallback from {configured})"
        if isinstance(ind_cfg, dict):
            ind_cfg["_resolved_source"] = configured
            ind_cfg["_source_fallback"] = False
        return configured, False, False, f"no source available (configured={configured})"

    # Auto resolution via mandatory priority order
    for cand in priority_order:
        cand_ok, cand_reason = _check_source_for_field(field_name, cand, data, mode=mode)
        if cand_ok:
            if isinstance(ind_cfg, dict):
                ind_cfg["_resolved_source"] = cand
                ind_cfg["_source_fallback"] = True
            return cand, True, True, f"source={cand} (auto)"

    if isinstance(ind_cfg, dict):
        ind_cfg["_resolved_source"] = "none"
        ind_cfg["_source_fallback"] = False
    return "none", False, False, f"no source available (configured=auto, candidates={list(priority_order)})"


def get_resolved_indicator_source(
    indicator_key: str,
    ind_cfg: Mapping[str, Any],
    telemetry: Any = None,
    **kwargs: Any,
) -> str:
    """Return the resolved source name ('fit', 'gpx', 'gpmf', or '') for an indicator."""
    if ind_cfg and "_resolved_source" in ind_cfg:
        res = str(ind_cfg["_resolved_source"])
        if res not in ("", "none", "auto"):
            return res
    resolved, _, avail, _ = resolve_indicator_source(indicator_key, ind_cfg, telemetry=telemetry, **kwargs)
    if avail and resolved not in ("", "none", "auto"):
        return resolved
    return str(ind_cfg.get("source") or "gpmf")


def indicator_data_available(
    indicator_key: str,
    ind_cfg: Mapping[str, Any],
    telemetry: Any = None,
    **kwargs: Any,
) -> tuple[bool, str]:
    """Return (available, reason) for a single indicator in the current project.

    Does NOT inspect single-frame values (no frame-level None check).
    Instead answers: 'Does a valid data source exist in the active project?'
    """
    key = str(indicator_key).strip()
    cfg = dict(ind_cfg) if ind_cfg else {}
    if key == "compass" and hybrid_enabled(cfg):
        return True, "hybrid compass (prepared result or unavailable state)"

    resolved, is_fb, ok, reason = resolve_indicator_source(
        indicator_key, ind_cfg, telemetry=telemetry, **kwargs
    )
    return ok, reason


def compute_indicator_availability(
    layout: Mapping[str, Any],
    telemetry: Any = None,
    **kwargs: Any,
) -> dict[str, tuple[bool, str]]:
    """Compute (available, reason) for all indicators in layout."""
    indicators = layout.get("indicators", {}) if layout else {}
    results: dict[str, tuple[bool, str]] = {}

    for key, ind_cfg in indicators.items():
        if not isinstance(ind_cfg, (dict, Mapping)):
            continue
        results[key] = indicator_data_available(key, ind_cfg, telemetry=telemetry, **kwargs)

    return results


def get_effective_indicator_availability(
    layout: Mapping[str, Any],
    telemetry: Any = None,
    **kwargs: Any,
) -> dict[str, bool]:
    """Return {indicator_key: bool} indicating project-level data availability."""
    computed = compute_indicator_availability(layout, telemetry=telemetry, **kwargs)
    return {k: res[0] for k, res in computed.items()}


_LAST_LOGGED_AVAILABILITY: tuple[Any, ...] | None = None


def log_indicator_availability(
    availability_results: Mapping[str, tuple[bool, str]],
    force: bool = False,
) -> None:
    """Print the single diagnostic log for indicator availability if state changed."""
    global _LAST_LOGGED_AVAILABILITY

    # Deduplicate against previous log
    sorted_items = tuple(sorted((k, v[0], v[1]) for k, v in availability_results.items()))
    if not force and sorted_items == _LAST_LOGGED_AVAILABILITY:
        return
    _LAST_LOGGED_AVAILABILITY = sorted_items

    for key, (avail, reason) in sorted(availability_results.items()):
        print(f"[INDICATOR AVAILABILITY] key={key} visible={avail} reason=\"{reason}\"", flush=True)


def resolve_export_indicator_availability(
    layout: Mapping[str, Any],
    telemetry: Any = None,
    provider: Any = None,
) -> tuple[dict[str, bool] | None, str]:
    """Availability flags ({key: bool}) for ONE export and where they came from.

    Single rule for direct GUI exports and queued jobs (the queue snapshot deliberately drops
    the runtime ``_indicator_availability`` key, see project_mixin._working_layout_copy):

    1. ``gui``           - the layout still carries the GUI flags (direct export): used unchanged;
    2. ``export_check``  - ``compute_indicator_availability(layout, telemetry)``, the same function
                           and input the GUI uses for its flags, evaluated on the export's own
                           project data (queued job, any caller with telemetry);
    3. ``prepared_model`` - no telemetry object (e.g. child process): the prepared HUD provider's
                           ``cache.static.indicator_availability``;
    4. ``none``          - nothing known: no filtering (previous behaviour).

    Case A (no source in the project) is hidden by every consumer of these flags; Case B
    (source present, value missing in a frame) is unaffected and keeps its '--' placeholder.
    Source selection (FIT/GPX/GPMF) is not changed here.
    """
    flags = layout.get("_indicator_availability") if layout else None
    if isinstance(flags, Mapping):
        return {str(k): bool(v) for k, v in flags.items()}, "gui"
    if telemetry is not None and layout and layout.get("indicators"):
        computed = compute_indicator_availability(layout, telemetry=telemetry)
        return {k: bool(v[0]) for k, v in computed.items()}, "export_check"
    static = getattr(getattr(provider, "cache", None), "static", None)
    model = getattr(static, "indicator_availability", None)
    if isinstance(model, Mapping) and model:
        return {str(k): bool(v) for k, v in model.items()}, "prepared_model"
    return None, "none"
