"""Native ABI adapter of the prepared HUD model; called only during loading."""
from __future__ import annotations
import ctypes
import inspect
import math
from pathlib import Path
import numpy as np
from src.ffmpeg.nvidia_config import ScHFrameState

# FIT ambient temperature fed to ScHFrameState.fit_temperature_c. Its per-frame column exists only
# while the fit_temperature_text indicator is enabled (the only widget that reads it), so it is not
# part of frame_data.NATIVE_STATE_EXTRA_KEYS (always-kept columns).
_FIT_TEMPERATURE_KEY = "fit_temperature_text"


def backend_requires_native_states(
    backend: str | None = None,
    *,
    is_nv_native: bool = False,
) -> bool:
    """Return True only when the actual export backend consumes ``nvidia_states.bin``.

    Only NVIDIA Native D3D11/NVENC and opt-in Generic GPU HUD (``SC_H_GENERIC_GPU_HUD=1``)
    read ``nvidia_states.bin``. Intel Native/QSV, AMD Native/AMF, CPU, and standard
    Generic D3D11 (Pillow HUD) read columnar ``.npy`` channels directly and must not
    spend ~1-2 s building ``nvidia_states.bin`` during project load or export preflight.
    """
    if is_nv_native:
        return True
    b = str(backend or "").strip().lower()
    if b in ("nvidia_native", "nv_native", "native_d3d11"):
        return True
    from src.sc_h_env import sc_h_env
    if str(sc_h_env("GENERIC_GPU_HUD", "") or "").strip().upper() in {"1", "YES", "ON", "TRUE"}:
        return True
    return False


def _frame_accepts_channels(frame) -> bool:
    """True when ``frame(index, channels)`` is a supported call of this provider.

    Older providers and test doubles expose ``frame(index)`` only. Inspected once per
    prepare_native_states call; an uninspectable callable gets the one-argument call.
    """
    try:
        params = inspect.signature(frame).parameters.values()
    except (TypeError, ValueError):
        return False
    positional = 0
    for p in params:
        if p.kind is p.VAR_POSITIONAL:
            return True
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
            positional += 1
    return positional >= 2


def _provider_closed(provider) -> bool:
    if provider is None:
        return True
    checker = getattr(provider, "is_closed", None)
    if callable(checker):
        try:
            if checker():
                return True
        except Exception:
            return True
    return False


def prepare_native_states(provider):
    from src.prepared_hud_frames import HUDNotReady, HUDProviderClosed
    if provider is None:
        raise HUDNotReady("NOT READY: brak przygotowanego providera HUD (provider=None)")
    if _provider_closed(provider):
        raise HUDProviderClosed("NOT READY: provider HUD został zamknięty przed przygotowaniem nvidia_states.bin")
    cache = getattr(provider, "cache", None)
    if cache is None:
        raise HUDProviderClosed("NOT READY: provider HUD ma pusty cache (cache=None); nie można przygotować nvidia_states.bin")
    states = (ScHFrameState * provider.frames)()
    gps = cache.static.gps_track or []
    indicators = getattr(provider, "data_layout", {}).get("indicators", {})
    map_cfg = indicators.get("track_map")
    compass_cfg = indicators.get("compass")
    compass_only = bool(compass_cfg and compass_cfg.get("enabled", True)
                        and compass_cfg.get("source") == "gpmf"
                        and (not map_cfg or not map_cfg.get("enabled", True)))
    def stamp(dt):
        return dt.replace(tzinfo=None).timestamp()
    times = np.array([stamp(p[0]) for p in gps])
    lat = np.array([p[1] for p in gps])
    lon = np.array([p[2] for p in gps])
    # Channel names depend on the layout only: resolve them once, not per frame.
    from src.indicators.prepared_metrics import metric_channels
    channels = metric_channels(getattr(provider, "data_layout", {}))
    # Decided once from the signature, never by catching TypeError around the call:
    # a TypeError raised while preparing a frame is a real error and must propagate.
    frame = provider.frame
    use_channels = _frame_accepts_channels(frame)
    for i, st in enumerate(states):
        data = frame(i, channels) if use_channels else frame(i)
        extra = data.get("extra_indicators") or {}
        def raw_value(field, *keys):
            v = data.get(field)
            if v is None:
                for key in keys:
                    item = extra.get(key)
                    if item and item[0] is not None:
                        v = item[0]
                        break
            if v is None:
                return None
            try:
                fv = float(v)
                return fv if math.isfinite(fv) else None
            except (TypeError, ValueError):
                return None

        st.frame_index, st.timestamp_sec = i, i / provider.fps

        val_speed = raw_value("speed_value")
        val_hr = raw_value("hr_value", "fit_heart_rate_text")
        val_cad = raw_value("cad_value", "fit_cadence_text")
        val_power = raw_value("power_value", "fit_curVpower_text", "fit_power_text")
        val_dist = raw_value("distance_m")
        val_alt = raw_value("alt_value")
        val_solar = raw_value("solar_value", "fit_solar_text", "fit_solar_pct_text")
        val_garmin_bat = raw_value("battery_value", "fit_garmin_battery_percent_text", "fit_battery_pct_text")
        val_gopro_bat = raw_value("gopro_battery", "fit_gopro_battery_text")
        val_temp = raw_value("temp_value")
        val_iso = raw_value("iso_value")
        val_exp = raw_value("exposure_value")

        st.speed_kmh = val_speed if val_speed is not None else 0.0
        st.heart_rate_bpm = val_hr if val_hr is not None else 0.0
        st.cadence_rpm = val_cad if val_cad is not None else 0.0
        st.power_w = val_power if val_power is not None else 0.0
        st.distance_km = (val_dist / 1000.0) if val_dist is not None else 0.0
        st.altitude_m = val_alt if val_alt is not None else 0.0
        st.solar_pct = val_solar if val_solar is not None else 0.0
        st.garmin_battery_pct = val_garmin_bat if val_garmin_bat is not None else 0.0
        st.gopro_battery_pct = val_gopro_bat if val_gopro_bat is not None else 0.0
        st.temperature_c = val_temp if val_temp is not None else 0.0
        st.iso = val_iso if val_iso is not None else 0.0
        st.exposure_denom = val_exp if val_exp is not None else 0.0

        val_avg_speed = raw_value("avg_speed_kmh")
        val_elapsed = raw_value("elapsed_seconds")
        st.avg_speed_kmh = val_avg_speed if val_avg_speed is not None else 0.0
        st.elapsed_sec = val_elapsed if val_elapsed is not None else 0.0
        val_cur_pos = raw_value("current_position")
        st.activity_progress = val_cur_pos if val_cur_pos is not None else 0.0

        st.time_display_date = data["date_text"].encode("utf-8")[:31]
        st.time_display_time = data["time_text"].encode("utf-8")[:31]
        minutes, seconds = divmod(int(st.elapsed_sec), 60)
        st.time_display_elapsed = f"{minutes:02d}:{seconds:02d}".encode()
        st.time_display_avg_speed = f"{st.avg_speed_kmh:.1f}".encode()

        speed_str = f"{st.speed_kmh:.1f}" if val_speed is not None else "--"
        hr_str = f"{st.heart_rate_bpm:.0f}" if val_hr is not None else "--"
        cad_str = f"{st.cadence_rpm:.0f}" if val_cad is not None else "--"
        power_str = f"{st.power_w:.0f}" if val_power is not None else "--"
        distance_str = f"{st.distance_km:.2f}" if val_dist is not None else "--"
        altitude_str = f"{st.altitude_m:.1f}" if val_alt is not None else "--"
        solar_str = f"{st.solar_pct:.0f}" if val_solar is not None else "--"
        garmin_battery_str = f"{st.garmin_battery_pct:.2f}" if val_garmin_bat is not None else "--"
        gopro_battery_str = f"{st.gopro_battery_pct:.1f}%" if val_gopro_bat is not None else "--%"
        temp_str = f"{st.temperature_c:.1f}°C" if val_temp is not None else "--°C"
        iso_str = f"{st.iso:.0f}" if (val_iso is not None and val_iso > 0) else "--"
        exposure_str = f"1/{int(round(st.exposure_denom))}" if (val_exp is not None and val_exp > 0) else ""

        for name, text in {
            "speed_str": speed_str, "hr_str": hr_str,
            "cad_str": cad_str, "power_str": power_str,
            "distance_str": distance_str, "altitude_str": altitude_str,
            "solar_str": solar_str, "garmin_battery_str": garmin_battery_str,
            "gopro_battery_str": gopro_battery_str, "temp_str": temp_str,
            "iso_str": iso_str, "exposure_str": exposure_str,
        }.items():
            setattr(st, name, text.encode("utf-8")[:31])
        if len(times):
            ts = stamp(data["target_dt"])
            st.map_latitude = float(np.interp(ts, times, lat))
            st.map_longitude = float(np.interp(ts, times, lon))
        # map_heading_deg/has_map_heading are the Track-Up MAP course. The modern DLL
        # (metric_values_version >= 2) draws the compass from its own keyed channel
        # "compass#heading" (nvidia_metric_values.py) and never reads this field for it.
        # Only Pascal sc_h_nvenc_p400*.dll builds (no such channel) still draw the compass
        # from this field; for them the compass course is used when no map consumes it.
        heading = raw_value("heading_compass" if compass_only else "map_heading")
        st.has_map_heading = int(heading is not None)
        st.map_heading_deg = float(heading or 0)
        val_lean = raw_value("lean_roll", "lean_indicator", "lean_roll_y", "lean_roll_x", "lean_roll_z")
        st.lean_roll_deg = val_lean if val_lean is not None else 0.0
        st.lean_str = f"{st.lean_roll_deg:+.0f}°".encode("utf-8")[:31]
        val_fit_temp = raw_value("fit_temperature", _FIT_TEMPERATURE_KEY)
        st.has_fit_temperature = int(val_fit_temp is not None)
        st.fit_temperature_c = val_fit_temp if val_fit_temp is not None else 0.0
    path = Path(provider.prepare_snapshot()).with_name("nvidia_states.bin")
    path.write_bytes(bytes(states))
    provider.native_states_path = str(path)


def derive_native_states(source_provider, provider, speed_changed: bool, alt_changed: bool, dist_changed: bool = False) -> bool:
    """nvidia_states.bin for a source-rebound provider (src/hud_source_rebind.py).

    Copies the source provider's states and rewrites only the fields fed by the rebound primary
    columns, formatted exactly as prepare_native_states does (float32 value, then formatted string / "--").
    Returns False when there is no source file; readiness then runs prepare_native_states.
    """
    if _provider_closed(source_provider) or _provider_closed(provider):
        return False
    src = getattr(source_provider, "native_states_path", None)
    size = ctypes.sizeof(ScHFrameState)
    frames = int(provider.frames)
    if not src or not Path(src).is_file() or Path(src).stat().st_size < frames * size:
        return False
    raw = np.fromfile(src, dtype=np.uint8, count=frames * size)
    fields = {}
    for col, num, txt, scale, is_dist, changed in (
        ("speed", "speed_kmh", "speed_str", 1.0, False, speed_changed),
        ("alt", "altitude_m", "altitude_str", 1.0, False, alt_changed),
        ("dist", "distance_km", "distance_str", 0.001, True, dist_changed),
    ):
        if changed:
            fields[col] = (num, txt, scale, is_dist)
    if fields:
        names_list = [n for col, (num, txt, _, _) in fields.items() for n in (num, txt)]
        offsets_list = [getattr(ScHFrameState, n).offset for n in names_list]
        dtype = np.dtype({"names": names_list,
                          "formats": [f for _ in fields for f in ("<f4", "S32")],
                          "offsets": offsets_list,
                          "itemsize": size})
        view = raw.view(dtype)
        for col, (num, txt, scale, is_dist) in fields.items():
            values = np.asarray(provider.cache.get_vector(col), dtype=np.float64)
            valid = np.isfinite(values)
            as_f32 = np.where(valid, values * scale, 0.0).astype(np.float32)
            view[num] = as_f32
            if is_dist:
                view[txt] = [f"{float(v):.2f}".encode("utf-8")[:31] if ok else b"--"
                             for v, ok in zip(as_f32.tolist(), valid.tolist())]
            else:
                view[txt] = [f"{float(v):.1f}".encode("utf-8")[:31] if ok else b"--"
                             for v, ok in zip(as_f32.tolist(), valid.tolist())]
    path = Path(provider.prepare_snapshot()).with_name("nvidia_states.bin")
    raw.tofile(path)
    provider.native_states_path = str(path)
    return True


def derive_cut_native_states(source_provider, view, indices) -> bool:
    """nvidia_states.bin of a cut view, taken from the uncut provider's states.

    Record ``o`` of the view is record ``indices[o]`` of the source (the same prepared frame),
    with ``frame_index``/``timestamp_sec`` rewritten to the OUTPUT axis exactly as
    prepare_native_states(view) writes them.  Nothing is resolved or formatted again.
    Returns False when the source has no complete states file; the caller then prepares the view.
    """
    if _provider_closed(source_provider) or _provider_closed(view):
        return False
    src = getattr(source_provider, "native_states_path", None)
    size = ctypes.sizeof(ScHFrameState)
    indices = np.asarray(indices, dtype=np.int64)
    source_frames = int(getattr(source_provider, "frames", 0) or 0)
    if (not src or not Path(src).is_file() or source_frames < 1 or not len(indices)
            or Path(src).stat().st_size < source_frames * size
            or int(indices.min()) < 0 or int(indices.max()) >= source_frames):
        return False
    rows = np.memmap(src, dtype=np.uint8, mode="r", shape=(source_frames, size))
    out = np.ascontiguousarray(rows[indices])
    del rows
    head = np.dtype({"names": ["frame_index", "timestamp_sec"], "formats": ["<u4", "<f8"],
                     "offsets": [ScHFrameState.frame_index.offset, ScHFrameState.timestamp_sec.offset],
                     "itemsize": size})
    fields = out.reshape(-1).view(head)
    order = np.arange(len(indices), dtype=np.int64)
    fields["frame_index"] = order
    fields["timestamp_sec"] = order / float(view.fps)
    path = Path(view.prepare_snapshot()).with_name("nvidia_states.bin")
    out.tofile(path)
    view.native_states_path = str(path)
    return True


def native_states_ready(provider, required_frames: int | None = None) -> tuple[bool, str]:
    """Check whether provider has a valid, complete nvidia_states.bin file on disk."""
    if provider is None:
        return False, "brak obiektu PreparedHUDFrameProvider (provider=None)"
    if _provider_closed(provider):
        return False, "provider HUD został już zamknięty (cache zwolniony)"
    path_str = getattr(provider, "native_states_path", None)
    if not path_str:
        return False, "brak ścieżki native_states_path w PreparedHUDFrameProvider"
    p = Path(path_str)
    if not p.is_file():
        return False, f"plik snapshotu NVIDIA nie istnieje: {p}"
    frames = int(getattr(provider, "frames", 0) or 0)
    if frames <= 0:
        return False, f"nieprawidłowa liczba klatek w providerze: {frames}"
    rec_size = ctypes.sizeof(ScHFrameState)
    expected_bytes = frames * rec_size
    try:
        actual_bytes = p.stat().st_size
    except OSError as exc:
        return False, f"błąd odczytu rozmiaru pliku {p}: {exc}"
    if actual_bytes < expected_bytes:
        return False, f"niekompletny plik snapshotu NVIDIA ({actual_bytes} B < {expected_bytes} B dla {frames} klatek)"
    if required_frames is not None and int(required_frames) > frames:
        return False, f"liczba klatek eksportu ({required_frames}) przekracza przygotowany snapshot ({frames})"
    return True, ""


def native_states(provider, start, count):
    from src.prepared_hud_frames import HUDNotReady
    if provider is None:
        raise HUDNotReady("NOT READY: brak przygotowanego snapshotu NVIDIA (provider=None)")
    path = getattr(provider, "native_states_path", None)
    if not path or not Path(path).is_file():
        raise HUDNotReady(f"NOT READY: brak przygotowanego snapshotu NVIDIA (native_states_path={path})")
    if start < 0 or start + count > provider.frames:
        from src.prepared_hud_frames import HUDFrameRangeMismatch
        cut_view = bool(getattr(provider, "frame_index_map", None))
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: zażądano stanów HUD klatek {start}..{start + count - 1}, "
            f"a przygotowany snapshot NVIDIA ma {provider.frames} klatek (0..{provider.frames - 1}); "
            f"model HUD {'po wycięciach (oś klatek wynikowych)' if cut_view else 'pełnego materiału (oś klatek źródłowych)'}, "
            f"path={path}"
        )
    size = ctypes.sizeof(ScHFrameState)
    with Path(path).open("rb") as source:
        source.seek(start * size)
        data = source.read(count * size)
    if len(data) < count * size:
        raise HUDNotReady(
            f"NOT READY: niekompletny snapshot NVIDIA "
            f"(odczytano {len(data)} B < wymagane {count * size} B dla {count} klatek, path={path})"
        )
    return (ScHFrameState * count).from_buffer_copy(data)


def apply_time_display_override_to_native_states(
    states,
    layout: dict | None,
    provider=None,
) -> None:
    """Apply Time Display manual offset/date override in-place on ScHFrameState records.

    Operates strictly in the presentation layer on the already DST-converted
    ``time_display_date`` and ``time_display_time`` strings, matching Pillow /
    Generic / AMD / Intel byte-for-byte without rebuilding telemetry caches.
    """
    if not isinstance(layout, dict):
        return
    td_cfg = (layout.get("indicators") or {}).get("time_display")
    from src.indicators.time_display import (
        apply_time_display_override,
        has_time_display_override,
    )
    if not has_time_display_override(td_cfg):
        return

    start_date_text = ""
    start_time_text = ""
    if provider is not None:
        try:
            cache = getattr(provider, "cache", None)
            if cache is not None and int(getattr(cache, "frames", 0) or 0) > 0:
                f0 = cache.lookup(0)
                start_date_text = str(f0.get("date_text", "") or "")
                start_time_text = str(f0.get("time_text", "") or "")
        except Exception:
            start_date_text = ""
            start_time_text = ""
    if (not start_date_text or not start_time_text) and len(states) > 0:
        first = states[0]
        start_date_text = first.time_display_date.decode("utf-8", errors="ignore").strip("\x00")
        start_time_text = first.time_display_time.decode("utf-8", errors="ignore").strip("\x00")

    memo: dict[tuple[str, str], tuple[bytes, bytes]] = {}
    for st in states:
        raw_d = st.time_display_date.decode("utf-8", errors="ignore").strip("\x00")
        raw_t = st.time_display_time.decode("utf-8", errors="ignore").strip("\x00")
        key = (raw_d, raw_t)
        cached = memo.get(key)
        if cached is None:
            eff_d, eff_t = apply_time_display_override(
                raw_d,
                raw_t,
                td_cfg,
                start_date_text=start_date_text,
                start_time_text=start_time_text,
            )
            cached = (eff_d.encode("utf-8")[:31], eff_t.encode("utf-8")[:31])
            memo[key] = cached
        st.time_display_date = cached[0]
        st.time_display_time = cached[1]
