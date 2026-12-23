"""Dispatcher — routes indicator rendering to the correct per-form function.

Extracted from ``overlay_renderer.py``.
"""

from __future__ import annotations

import time
from datetime import datetime
from functools import wraps
import inspect
from typing import Any, Optional

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore

from src.indicators.bar import _render_bar_indicator, _render_bar_indicator_borrowed
from src.indicators.chart import _render_chart_indicator
from src.indicators.gauge import _render_gauge_indicator
from src.indicators.helpers import load_font, s
from src.indicators.lean import _render_lean_indicator
from src.indicators.moving_map import _render_moving_map_indicator
from src.indicators.segment_bar import _render_segment_bar_indicator
from src.indicators.static_map import _render_static_map_indicator
from src.indicators.text import _render_text_indicator
from src.indicators.widget_cache import compute_visual_signature, get_widget_cache


def _render_value_indicator(
    canvas_w: int,
    canvas_h: int,
    layout: dict[str, Any],
    font_path: str,
    key: str,
    value: float,
    unit: str,
    label: str,
    cfg_override: Optional[dict[str, Any]] = None,
    formatted_val: Optional[str] = None,
    max_distance_m: Optional[float] = None,
    history_data: Optional[list[float] | dict[str, Any]] = None,
    current_position: Optional[float] = None,
    gps_track: Optional[list[tuple[Any, float, float]]] = None,
    supersample: int = 1,
    target_dt: Optional[datetime] = None,
    start_dt_utc: Optional[datetime] = None,
    split_chart_keys: Optional[set[str]] = None,
    map_heading: Optional[float] = None,
    async_map: bool = False,
    _borrowed_bar: bool = False,
    **kwargs: Any,
) -> tuple[Optional[Image.Image], int, int, Optional[dict[str, Any]]]:
    """Render a single telemetry indicator – dispatcher to per-form helpers."""
    cfg = cfg_override if cfg_override else layout["indicators"].get(key)
    if not cfg or not cfg.get("enabled", True):
        return None, 0, 0, None

    form = cfg.get("form", "text")
    _FORM_MAP = {"TEXT": "text", "SUWAK": "bar", "LICZNIK": "text"}
    form = _FORM_MAP.get(form, form)
    min_dim = min(canvas_w, canvas_h)
    outline_raw = int(layout.get("global", {}).get("text_outline", 3))
    outline = max(0, int(round(outline_raw * min_dim / 1000)))
    fs_val = cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02)
    fs = max(8, s(fs_val, min_dim))
    font = load_font(font_path, fs)

    val_min = float(cfg.get("min_val", 0))
    val_max = float(cfg.get("max_val", 100))
    ticks = int(cfg.get("ticks", 0))
    _thickness_raw = float(cfg.get("thickness", 1))
    _bar_ruler = form == "bar" and str(
        cfg.get("bar_style", cfg.get("style", "ruler"))
    ).strip().lower() in {"ruler", ""}
    if _thickness_raw < 1 and _bar_ruler:
        # Ruler thickness is a fraction of the established thickness=1
        # baseline. Keep it as a float so 0.25/0.5/0.75 rasterize thinner.
        _thickness_baseline = s(0.6, min_dim)
        thickness = max(0.25, float(_thickness_baseline) * _thickness_raw)
    elif _thickness_raw < 1:
        # Preserve the legacy sub-unit contract for non-ruler indicators.
        _thickness_rel = _thickness_raw * 100.0
        thickness = float(max(1, s(_thickness_rel, min_dim)))
    else:
        # Modern integer format 1..10 from GUI / def_layout.json
        # 1 -> 0.6% min_dim, 2 -> 0.8% min_dim, ..., 10 -> 2.4% min_dim
        _thickness_rel = 0.6 + (_thickness_raw - 1) * 0.2
        thickness = float(max(1, s(_thickness_rel, min_dim)))
    size_px = s(cfg.get("size", 0.1), min_dim if form == "gauge" else canvas_w)
    ss = max(1, supersample)

    _kwargs = dict(
        canvas_w=canvas_w, canvas_h=canvas_h,
        layout=layout, font_path=font_path,
        key=key, value=value, unit=unit, label=label,
        cfg=cfg, min_dim=min_dim, outline=outline,
        fs=fs, font=font,
        val_min=val_min, val_max=val_max,
        ticks=ticks, thickness=thickness, size_px=size_px, ss=ss,
    )

    if form == "text":
        return _render_text_indicator(**_kwargs, formatted_val=formatted_val)
    elif form in ("bar", "segment_bar"):
        render_bar = _render_bar_indicator_borrowed if _borrowed_bar else _render_bar_indicator
        if form == "segment_bar" and "bar_style" not in cfg:
            cfg["bar_style"] = "segments"
        style = str(cfg.get("bar_style", "ruler")).strip().lower()
        renderer_type = "segment_bar" if (form == "segment_bar" or style in {"segment", "segments", "segmented", "segment_bar"}) else "bar"
        cache = get_widget_cache()
        if cache.enabled and renderer_type in cache.supported_renderers:
            def _sig_fn():
                return compute_visual_signature(
                    renderer_type=renderer_type,
                    value=value,
                    formatted_val=formatted_val,
                    unit=unit,
                    label=label,
                    cfg=cfg,
                    val_min=val_min,
                    val_max=val_max,
                    size_px=size_px,
                    fs=fs,
                    outline=outline,
                    ss=ss,
                    canvas_w=canvas_w,
                    canvas_h=canvas_h,
                    font_path=font_path,
                    key=key,
                )
            cache_render = cache.get_or_render_borrowed if _borrowed_bar else cache.get_or_render
            return cache_render(
                instance_key=key,
                renderer_type=renderer_type,
                compute_sig_fn=_sig_fn,
                render_fn=lambda: render_bar(**_kwargs, formatted_val=formatted_val),
                raw_value=value,
            )
        return render_bar(**_kwargs, formatted_val=formatted_val)
    elif form in ("gauge", "compass"):
        if form == "compass" and "gauge_style" not in cfg:
            cfg["gauge_style"] = "compass"
        return _render_gauge_indicator(**_kwargs, formatted_val=formatted_val)
    elif form == "lean":
        return _render_lean_indicator(**_kwargs, formatted_val=formatted_val)
    elif form == "chart":
        return _render_chart_indicator(
            **_kwargs,
            history_data=history_data,
            current_position=current_position,
            formatted_val=formatted_val,
            split_mode=bool(
                split_chart_keys is not None and key in split_chart_keys
            ),
            target_dt=target_dt,
        )
    elif form == "static_map":
        return _render_static_map_indicator(
            **_kwargs,
            gps_track=gps_track,
            target_dt=target_dt,
            current_position=current_position,
            map_heading=map_heading,
            async_map=async_map,
        )
    elif form == "map":
        return _render_moving_map_indicator(
            **_kwargs,
            gps_track=gps_track,
            target_dt=target_dt,
            current_position=current_position,
            map_heading=map_heading,
            async_map=async_map,
        )

    return None, 0, 0, None


@wraps(_render_value_indicator)
def _render_value_indicator_borrowed_uncached(*args, **kwargs):
    """Internal compositor access: Bar/effects/cache outputs are read-only.

    Effects read their source alpha and compose into separate destinations;
    rotated_paste modifies only the HUD destination. Never expose these tiles
    to callers that may edit them.
    """
    breakdown = kwargs.get("breakdown")
    key = kwargs.get("key", args[4] if len(args) > 4 else "")
    t_base0 = time.perf_counter_ns() if breakdown is not None else 0
    kwargs["_borrowed_bar"] = True
    result = _render_value_indicator(*args, **kwargs)
    if breakdown is not None and key:
        t_base_ms = (time.perf_counter_ns() - t_base0) / 1_000_000.0
        breakdown[f"{key}.base_render"] = t_base_ms

    image, x, y, extra = result
    layout = kwargs.get("layout", args[2] if len(args) > 2 else {})
    cfg = kwargs.get("cfg_override", args[8] if len(args) > 8 else None) or layout.get("indicators", {}).get(key, {})
    if cfg.get("form") in ("gauge", "compass"):
        return result
    from src.indicators.effects import effects_enabled, apply_indicator_effects
    if image is None or not isinstance(image, Image.Image) or not effects_enabled(cfg):
        return result
    width = kwargs.get("canvas_w", args[0] if args else 0)
    height = kwargs.get("canvas_h", args[1] if len(args) > 1 else 0)
    t_eff0 = time.perf_counter_ns() if breakdown is not None else 0
    styled = apply_indicator_effects(image, cfg, min(width, height), profile_key=str(key), breakdown=breakdown)
    if breakdown is not None and key:
        t_eff_ms = (time.perf_counter_ns() - t_eff0) / 1_000_000.0
        breakdown[f"{key}.effects"] = t_eff_ms
    if cfg.get("form", "text") == "text":
        pad = (styled.width - image.width) // 2
        x -= pad
        y -= pad
    return styled, x, y, extra


# Enabled only by the Intel worker initializer; GUI/other backends stay unchanged.
_intel_output_cache = None
_value_indicator_signature = inspect.signature(_render_value_indicator)


def enable_intel_output_cache():
    global _intel_output_cache
    _intel_output_cache = {}


@wraps(_render_value_indicator)
def render_value_indicator_borrowed(*args, **kwargs):
    if _intel_output_cache is None:
        return _render_value_indicator_borrowed_uncached(*args, **kwargs)
    import pickle
    import os
    bound = _value_indicator_signature.bind(*args, **kwargs)
    bound.apply_defaults()
    state = dict(bound.arguments)
    layout = state["layout"]
    cfg = state.get("cfg_override") or layout.get("indicators", {}).get(state["key"], {})
    form = cfg.get("form", "text")
    # These renderers ignore timeline/history/map inputs. Unknown/dynamic forms
    # always render, including compass, Lean, maps and animated charts.
    if form not in {"text", "TEXT", "LICZNIK", "bar", "SUWAK", "segment_bar"} or cfg.get("gauge_style") == "compass":
        return _render_value_indicator_borrowed_uncached(*args, **kwargs)
    for name in ("history_data", "current_position", "gps_track", "target_dt",
                 "start_dt_utc", "split_chart_keys", "map_heading", "async_map"):
        state.pop(name, None)
    if form in {"text", "TEXT", "LICZNIK"}:
        # Exact formatting used by _render_text_indicator; its raw value has
        # no other visual role. Bars/gauges keep the full numeric input.
        v = state["value"]
        state["value"] = (state["formatted_val"] if state["formatted_val"] is not None else
                          (f"{v:.1f} {state['unit']}".strip() if v is not None else
                           f"-- {state['unit']}".strip()))
        state["formatted_val"] = state["value"]
    state["kwargs"] = {k: v for k, v in state["kwargs"].items() if k != "breakdown"}
    try:
        font_stat = os.stat(state["font_path"])
        signature = pickle.dumps((state, font_stat.st_mtime_ns, font_stat.st_size), protocol=5)
    except (OSError, TypeError, pickle.PickleError):
        return _render_value_indicator_borrowed_uncached(*args, **kwargs)
    key = state["key"]
    cached = _intel_output_cache.get(key)
    if cached is not None and cached[0] == signature:
        from src.sc_h_env import sc_h_env

        if sc_h_env("INTEL_WIDGET_CACHE_PARITY_DIR"):
            _audit_intel_cache_result(cached[1], _render_value_indicator_borrowed_uncached(*args, **kwargs))
        return cached[1]
    result = _render_value_indicator_borrowed_uncached(*args, **kwargs)
    if len(_intel_output_cache) >= 128:
        _intel_output_cache.clear()
    _intel_output_cache[key] = (signature, result)
    return result


_intel_parity_count = 0


def _audit_intel_cache_result(result, reference):
    import os
    import json
    from pathlib import Path
    global _intel_parity_count
    if result[1:] != reference[1:] or ((result[0] is None) != (reference[0] is None)):
        raise RuntimeError("Intel HUD cache parity: placement/metadata mismatch")
    if result[0] is not None and (result[0].size != reference[0].size or
                                result[0].tobytes() != reference[0].tobytes()):
        raise RuntimeError("Intel HUD cache parity: pixel mismatch")
    _intel_parity_count += 1
    if _intel_parity_count % 100 == 0:
        from src.sc_h_env import sc_h_env

        path = Path(sc_h_env("INTEL_WIDGET_CACHE_PARITY_DIR") or "")
        path.mkdir(parents=True, exist_ok=True)
        (path / f"worker_{os.getpid()}.json").write_text(json.dumps(
            dict(compared_cache_hits=_intel_parity_count, max_diff=0, MAE=0, different_pixels=0)), encoding="utf-8")


@wraps(_render_value_indicator)
def render_value_indicator(*args, **kwargs):
    """Public dispatcher: caller-owned Bar tile including its effects."""
    result = render_value_indicator_borrowed(*args, **kwargs)
    key = kwargs.get("key", args[4] if len(args) > 4 else "")
    layout = kwargs.get("layout", args[2] if len(args) > 2 else {})
    cfg = kwargs.get("cfg_override", args[8] if len(args) > 8 else None) or layout.get("indicators", {}).get(key, {})
    if cfg.get("form", "text") in {"bar", "segment_bar", "SUWAK"}:
        from src.indicators.raster_ownership import owned_render_result
        return owned_render_result(result)
    return result
