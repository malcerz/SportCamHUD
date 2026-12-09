"""Opt-in GPU Direct2D HUD adapter for Generic D3D11 (OFF by default).

Enabled only when ``SC_H_GENERIC_GPU_HUD=1`` (or legacy ``TELEM_GENERIC_GPU_HUD=1``) AND the loaded Generic D3D11 DLL
exports the additive ``sc_h_generic_hud_*`` C-ABI entry points. Never enabled silently and
never changes behavior of NVIDIA Native, AMD Native, Intel Native, or CPU paths.
"""
from __future__ import annotations

import ctypes
import os
import time
from typing import Any, Optional

from src.ffmpeg.nvidia_config import ScHFrameState, ScHIndicatorDesc
from src.ffmpeg.nvidia_metric_values import register_layout_fonts, upload_metric_values
from src.ffmpeg.nvidia_native_exporter import (
    apply_ref_charts_to_native,
    build_canonical_indicators,
    build_map_indicator_desc,
    preload_map_overlay_to_native,
    preload_prepared_tiles_to_native,
    upload_ref_text_icons,
)
from src.indicators.availability import resolve_export_indicator_availability
from src.prepared_hud_frames import HUDNotReady
from src.prepared_native_hud import native_states, native_states_ready, prepare_native_states


class GenericGpuHudError(RuntimeError):
    """Explicit failure when forced Generic GPU HUD cannot run (never falls back to Pillow/CPU)."""


def effective_map_layout(layout: dict[str, Any]) -> dict[str, Any]:
    """Layout whose ``track_map`` has the geometry the Pillow renderer uses.

    Saved layouts may hold the v1 map geometry (x/y = centre of the map). ``moving_map.py`` migrates it at
    runtime with ``_effective_indicator_cfg`` to the v2 top-left anchor; ``build_map_indicator_desc`` reads
    x/y as top-left without that step, which put the Direct2D map half its size right and down of the Pillow
    one (off-screen, over the lean indicator). Only the map entry is replaced; the saved layout is not mutated.
    """
    indicators = layout.get("indicators")
    cfg = indicators.get("track_map") if isinstance(indicators, dict) else None
    if not isinstance(cfg, dict):
        return layout
    from src.indicators.compositor import _effective_indicator_cfg
    eff = dict(layout)
    eff["indicators"] = dict(indicators, track_map=_effective_indicator_cfg("track_map", cfg))
    cfg = dict(eff["indicators"]["track_map"])
    shape = str(cfg.get("map_shape", "square")).strip().lower()
    if shape == "square":
        cfg["map_corner_radius"] = 0
    elif shape == "rounded":
        cfg["map_corner_radius"] = cfg.get("map_corner_radius", 16)
    eff["indicators"]["track_map"] = cfg
    return eff


def generic_gpu_hud_enabled() -> bool:
    """Return True only when explicitly opted into via SC_H_GENERIC_GPU_HUD=1 / TELEM_GENERIC_GPU_HUD=1."""
    from src.sc_h_env import sc_h_env

    return (sc_h_env("GENERIC_GPU_HUD", "0") or "0").strip() == "1"


def dll_supports_gpu_hud(lib: Any) -> bool:
    """Check whether the loaded Generic D3D11 DLL exposes GPU HUD exports."""
    fn = getattr(lib, "sc_h_generic_hud_is_supported", None)
    if fn is None:
        return False
    try:
        fn.restype = ctypes.c_int
        fn.argtypes = []
        return int(fn()) == 1
    except Exception:
        return False


def verify_gpu_hud_readiness(lib: Any, adapter: Any = None) -> None:
    """Refuse forced GPU HUD upfront when DLL support or adapter D2D1.1/DWrite/WIC is missing."""
    if not dll_supports_gpu_hud(lib):
        raise GenericGpuHudError(
            "SC_H_GENERIC_GPU_HUD=1 requested, but loaded Generic D3D11 DLL does not support GPU HUD "
            "(missing sc_h_generic_hud_is_supported; load an isolated GPU HUD build via SC_H_GENERIC_DLL_OVERRIDE)."
        )
    if adapter is not None:
        from src.ffmpeg.generic_d3d11 import explain_gpu_hud_support
        ready, reason = explain_gpu_hud_support(adapter, lib)
        if not ready:
            raise GenericGpuHudError(
                f"SC_H_GENERIC_GPU_HUD=1 requested on adapter {adapter.name!r}, "
                f"but Generic GPU HUD is unavailable ({reason}). Pillow fallback is disabled."
            )


def bind_gpu_hud_api(lib: Any) -> None:
    """Bind ctypes signatures for the additive ``sc_h_generic_hud_*`` exports."""
    if getattr(lib, "_sc_h_generic_gpu_hud_bound", False):
        return
    lib.sc_h_generic_hud_is_supported.restype = ctypes.c_int
    lib.sc_h_generic_hud_is_supported.argtypes = []
    lib.sc_h_generic_hud_metric_values_version.restype = ctypes.c_int
    lib.sc_h_generic_hud_metric_values_version.argtypes = []
    lib.sc_h_generic_hud_set_rotation.restype = ctypes.c_int
    lib.sc_h_generic_hud_set_rotation.argtypes = [ctypes.c_int]
    lib.sc_h_generic_hud_add_font.restype = ctypes.c_int
    lib.sc_h_generic_hud_add_font.argtypes = [ctypes.c_wchar_p]
    lib.sc_h_generic_hud_set_telemetry.restype = ctypes.c_int
    lib.sc_h_generic_hud_set_telemetry.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    lib.sc_h_generic_hud_set_indicators.restype = ctypes.c_int
    lib.sc_h_generic_hud_set_indicators.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    lib.sc_h_generic_hud_set_chart_samples.restype = ctypes.c_int
    lib.sc_h_generic_hud_set_chart_samples.argtypes = [
        ctypes.c_char_p, ctypes.POINTER(ctypes.c_float), ctypes.c_uint32,
    ]
    lib.sc_h_generic_hud_set_chart_static.restype = ctypes.c_int
    lib.sc_h_generic_hud_set_chart_static.argtypes = [
        ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_float, ctypes.c_float,
    ]
    lib.sc_h_generic_hud_set_map_route.restype = ctypes.c_int
    lib.sc_h_generic_hud_set_map_route.argtypes = [
        ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.c_uint32,
    ]
    lib.sc_h_generic_hud_preload_map_tile.restype = ctypes.c_int
    lib.sc_h_generic_hud_preload_map_tile.argtypes = [
        ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32,
    ]
    lib.sc_h_generic_hud_get_indicator_count.restype = ctypes.c_int
    lib.sc_h_generic_hud_get_indicator_count.argtypes = []
    if hasattr(lib, "sc_h_generic_hud_set_gauge_needle_style"):
        lib.sc_h_generic_hud_set_gauge_needle_style.restype = ctypes.c_int
        lib.sc_h_generic_hud_set_gauge_needle_style.argtypes = [
            ctypes.c_char_p, ctypes.c_float, ctypes.c_float, ctypes.c_uint32,
        ]
    if hasattr(lib, "sc_h_generic_hud_offscreen_open"):
        lib.sc_h_generic_hud_offscreen_open.restype = ctypes.c_int
        lib.sc_h_generic_hud_offscreen_open.argtypes = [ctypes.c_int, ctypes.c_int]
        lib.sc_h_generic_hud_offscreen_render.restype = ctypes.c_int
        lib.sc_h_generic_hud_offscreen_render.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
        lib.sc_h_generic_hud_offscreen_close.restype = None
        lib.sc_h_generic_hud_offscreen_close.argtypes = []
    lib._sc_h_generic_gpu_hud_bound = True


# The native reference canvas of build_canonical_indicators (nvidia_native_exporter.py).
_REF_CANVAS_MIN_DIM = 2160


def gauge_needle_style(cfg: dict, min_dim: int = _REF_CANVAS_MIN_DIM) -> tuple[float, float, int]:
    """(tip_width_px, marker_radius_px, marker_argb) aligned with gauge.py ``_render_gauge_indicator``.

    tip width 0 = sharp triangle; marker radius 0 = no centre marker. Uses the shared Pillow
    geometry resolvers so needle tip width and centre marker radius scale proportionally to the
    540p preview without double scaling or double AA compensation.
    """
    from src.indicators.gauge import resolve_gauge_marker_radius_px, resolve_gauge_needle_render_widths_px
    from src.indicators.helpers import parse_hex_color
    pixel = str(cfg.get("tick_profile", "default")).strip().lower() == "pixel"
    _, tip_px = resolve_gauge_needle_render_widths_px(
        cfg.get("needle_width", 4),
        cfg.get("needle_tip_width", 0),
        min_dim,
        pixel_profile=pixel,
    )
    marker_r = 0.0
    if bool(cfg.get("show_marker", False)):
        marker_r = float(resolve_gauge_marker_radius_px(cfg.get("marker_size", 0), min_dim))
    rgb = parse_hex_color(cfg.get("marker_color", "#333333")) or (51, 51, 51)
    argb = (255 << 24) | (int(rgb[0]) << 16) | (int(rgb[1]) << 8) | int(rgb[2])
    return float(tip_px), marker_r, argb


def upload_gauge_needle_styles(lib: Any, layout: dict, indicators_list: list) -> int:
    """Send the Pillow needle style of every reference speed gauge; call before sc_h_generic_hud_set_indicators."""
    if not hasattr(lib, "sc_h_generic_hud_set_gauge_needle_style"):
        raise RuntimeError(
            "Generic GPU HUD DLL lacks sc_h_generic_hud_set_gauge_needle_style (rebuild the prototype DLL): "
            "the speed gauge needle would not match the Pillow renderer"
        )
    sent = 0
    for desc in indicators_list:
        key = bytes(desc.key).split(b"\0", 1)[0].decode("utf-8", errors="replace")
        if key == "compass" or not int(getattr(desc.style.gauge, "ref_speed", 0)):
            continue
        cfg = (layout.get("indicators", {}) or {}).get(key)
        if not isinstance(cfg, dict) or str(cfg.get("form", "")).lower() != "gauge":
            continue
        tip_px, marker_r, argb = gauge_needle_style(cfg)
        if not lib.sc_h_generic_hud_set_gauge_needle_style(key.encode("utf-8"), tip_px, marker_r, argb):
            raise RuntimeError(f"sc_h_generic_hud_set_gauge_needle_style failed for {key}")
        sent += 1
    return sent


class _ScHGenericGpuHudDllAdapter:
    """Thin adapter letting existing NVIDIA asset-upload helpers target ``sc_h_generic_hud_*``."""

    def __init__(self, lib: Any) -> None:
        self._lib = lib
        # Expose callables as instance functions rather than bound methods so helpers
        # (e.g. register_layout_fonts) can assign `.argtypes` / `.restype` freely.
        self.sc_h_nvenc_metric_values_version = lambda: int(self._lib.sc_h_generic_hud_metric_values_version())
        self.sc_h_nvenc_add_font = lambda _handle, path: int(self._lib.sc_h_generic_hud_add_font(path))
        self.sc_h_nvenc_set_chart_static = (
            lambda _handle, key, rgba, width, height, x, y: int(
                self._lib.sc_h_generic_hud_set_chart_static(key, rgba, width, height, x, y)
            )
        )
        self.sc_h_nvenc_set_chart_samples = (
            lambda _handle, key, samples, count: int(
                self._lib.sc_h_generic_hud_set_chart_samples(key, samples, count)
            )
        )
        self.sc_h_nvenc_preload_map_tile = (
            lambda _handle, z, x, y, data, size_bytes: int(
                self._lib.sc_h_generic_hud_preload_map_tile(z, x, y, data, size_bytes)
            )
        )


_TgHudDllAdapter = _ScHGenericGpuHudDllAdapter


def build_output_map_indicator_desc(map_layout: dict, output_width: int, output_height: int):
    """Reference-space geometry with the exact Pillow output-resolution tile plan."""
    if output_width <= 0 or output_height <= 0:
        raise ValueError("GPU HUD output dimensions must be positive")
    desc = build_map_indicator_desc(map_layout)
    if desc is not None:
        output_map = build_map_indicator_desc(map_layout, output_width, output_height)
        desc.style.map.zoom = output_map.style.map.zoom
        desc.style.map.track_width = output_map.style.map.track_width
        desc.style.map.marker_radius = output_map.style.map.marker_radius * 3840.0 / output_width
    return desc


def preload_persistent_map_tiles(adapter, zoom: int, style: str) -> int:
    """Upload fresh tiles from the active disk cache, including Esri after restart."""
    import sqlite3
    from src.moving_map import get_shared_tile_cache
    cache = get_shared_tile_cache()
    identity = cache._identity(zoom, 0, 0, style)
    with sqlite3.connect(cache.db_path.as_uri() + "?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT z,x,y,data,cached_at,expires_at FROM tiles WHERE "
            "provider=? AND service=? AND version=? AND user_context=? AND style=? AND z=?",
            (*identity[:5], int(zoom))).fetchall()
    count = 0
    for z, x, y, data, cached_at, expires_at in rows:
        if cache._is_expired(style, cached_at, expires_at):
            continue
        payload = (ctypes.c_char * len(data)).from_buffer_copy(data)
        count += bool(adapter.sc_h_nvenc_preload_map_tile(None, z, x, y, payload, len(data)))
    return count


def configure_generic_gpu_hud(
    lib: Any,
    *,
    provider: Any,
    layout: dict[str, Any],
    total_frames: int,
    start_frame: int = 0,
    rot180: bool = False,
    fps: float = 30.0,
    telemetry: Any = None,
) -> dict[str, Any]:
    """Upload indicators, static chart/icon assets, map tiles, and per-frame states to Direct2D."""
    t0 = time.perf_counter()
    if not dll_supports_gpu_hud(lib):
        raise RuntimeError(
            "SC_H_GENERIC_GPU_HUD=1 requested, but loaded Generic D3D11 DLL does not support GPU HUD "
            "(load the prototype build via SC_H_GENERIC_DLL_OVERRIDE)."
        )
    bind_gpu_hud_api(lib)
    if provider is None:
        raise HUDNotReady("NOT READY: Generic GPU HUD requires prepared HUD frame model (provider=None)")

    required = int(start_frame) + int(total_frames)
    ok_ns, ns_reason = native_states_ready(provider, required_frames=required)
    if not ok_ns and required <= int(getattr(provider, "frames", 0) or 0):
        print(f"[GENERIC GPU HUD] regenerating native_states.bin ({ns_reason})...", flush=True)
        prepare_native_states(provider)
    states = native_states(provider, int(start_frame), int(total_frames))

    avail_flags, avail_source = resolve_export_indicator_availability(
        layout, telemetry=telemetry, provider=provider,
    )
    eff_layout = dict(layout)
    if avail_flags is not None and "_indicator_availability" not in eff_layout:
        eff_layout["_indicator_availability"] = avail_flags

    static_cache = getattr(getattr(provider, "cache", None), "static", None)
    auto_ranges = getattr(static_cache, "auto_ranges", None)
    indicators_list = build_canonical_indicators(eff_layout, auto_ranges)
    map_layout = effective_map_layout(eff_layout)
    map_desc = build_map_indicator_desc(map_layout)
    if map_desc is not None:
        indicators_list.append(map_desc)

    adapter = _ScHGenericGpuHudDllAdapter(lib)
    register_layout_fonts(adapter, None, eff_layout)
    lib.sc_h_generic_hud_set_rotation(1 if rot180 else 0)

    tiles_loaded = 0
    overlay_loaded = False
    route_count = 0
    if map_desc is not None:
        map_style = (eff_layout.get("indicators", {}).get("track_map", {}) or {}).get("map_style", "satellite")
        tiles_loaded = preload_prepared_tiles_to_native(adapter, None, map_desc.style.map.zoom, map_style)
        overlay_loaded = preload_map_overlay_to_native(adapter, None, map_layout)
        gps_track = getattr(static_cache, "gps_track", None) or []
        if gps_track:
            lats = (ctypes.c_double * len(gps_track))(*[float(pt[1]) for pt in gps_track])
            lons = (ctypes.c_double * len(gps_track))(*[float(pt[2]) for pt in gps_track])
            route_count = len(gps_track)
            lib.sc_h_generic_hud_set_map_route(lats, lons, route_count)

    if not lib.sc_h_generic_hud_set_telemetry(states, len(states), ctypes.sizeof(ScHFrameState)):
        raise RuntimeError("sc_h_generic_hud_set_telemetry failed")

    chart_samples_dict: dict[str, list[float]] = {}
    cached_charts = getattr(static_cache, "chart_data", None) or {}
    for k, v in cached_charts.items():
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            chart_samples_dict[k] = [float(x) for x in v]
    if "fit_cadence_text" in chart_samples_dict and "cadence" not in chart_samples_dict:
        chart_samples_dict["cadence"] = chart_samples_dict["fit_cadence_text"]
    if "cadence" in chart_samples_dict and "fit_cadence_text" not in chart_samples_dict:
        chart_samples_dict["fit_cadence_text"] = chart_samples_dict["cadence"]
    if "fit_heart_rate_text" in chart_samples_dict and "heart_rate" not in chart_samples_dict:
        chart_samples_dict["heart_rate"] = chart_samples_dict["fit_heart_rate_text"]
    if "heart_rate" in chart_samples_dict and "fit_heart_rate_text" not in chart_samples_dict:
        chart_samples_dict["fit_heart_rate_text"] = chart_samples_dict["heart_rate"]

    chart_step = max(1, int(round(fps or 30.0)))
    if not chart_samples_dict.get("cadence"):
        vals = [float(st.cadence_rpm) for st in states[::chart_step]]
        chart_samples_dict["cadence"] = vals
        chart_samples_dict["fit_cadence_text"] = vals
    if not chart_samples_dict.get("heart_rate"):
        vals = [float(st.heart_rate_bpm) for st in states[::chart_step]]
        chart_samples_dict["heart_rate"] = vals
        chart_samples_dict["fit_heart_rate_text"] = vals

    for name, samples in chart_samples_dict.items():
        if not samples:
            continue
        c_samples = (ctypes.c_float * len(samples))(*[float(v) for v in samples])
        lib.sc_h_generic_hud_set_chart_samples(name.encode("ascii"), c_samples, len(samples))

    ref_charts = 0
    ref_icons = 0
    if indicators_list:
        try:
            ref_charts = apply_ref_charts_to_native(adapter, None, eff_layout, provider, indicators_list)
        except Exception as exc:
            print(f"[GENERIC GPU HUD] ref charts fallback to D2D chart: {exc}", flush=True)
        ref_icons = upload_ref_text_icons(adapter, None, indicators_list)
        upload_gauge_needle_styles(lib, eff_layout, indicators_list)
        c_inds = (ScHIndicatorDesc * len(indicators_list))(*indicators_list)
        if not lib.sc_h_generic_hud_set_indicators(c_inds, len(indicators_list), ctypes.sizeof(ScHIndicatorDesc)):
            raise RuntimeError("sc_h_generic_hud_set_indicators failed")

    upload_metric_values(adapter, None, eff_layout, provider, indicators_list)

    setup_ms = (time.perf_counter() - t0) * 1000.0
    keys = [bytes(d.key).split(b"\0", 1)[0].decode("utf-8", errors="replace") for d in indicators_list]
    active_count = int(lib.sc_h_generic_hud_get_indicator_count())
    summary = {
        "gpu_hud_active": True,
        "availability_source": avail_source,
        "indicators_submitted": len(indicators_list),
        "indicators_active": active_count,
        "indicator_keys": keys,
        "rot180": bool(rot180),
        "tiles_preloaded": tiles_loaded,
        "map_overlay": bool(overlay_loaded),
        "route_points": route_count,
        "ref_charts_uploaded": ref_charts,
        "ref_icons_uploaded": ref_icons,
        "setup_ms": round(setup_ms, 2),
    }
    print(
        f"[GENERIC GPU HUD] configured indicators={active_count}/{len(indicators_list)} "
        f"rot180={int(rot180)} tiles={tiles_loaded} ref_charts={ref_charts} ref_icons={ref_icons} "
        f"setup_ms={setup_ms:.1f}",
        flush=True,
    )
    return summary
