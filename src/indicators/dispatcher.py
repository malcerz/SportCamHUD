"""Dispatcher — routes indicator rendering to the correct per-form function.

Extracted from ``overlay_renderer.py``.
"""

from __future__ import annotations

import os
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
_intel_output_static_layout = False
_STATIC_CFG_CACHE: dict[tuple[int, Any], Any] = {}
_FONT_STAT_CACHE: dict[str, tuple[int, int]] = {}
_CACHEABLE_FORMS = frozenset({"text", "TEXT", "LICZNIK", "bar", "SUWAK", "segment_bar"})
_TEXT_FORMS = frozenset({"text", "TEXT", "LICZNIK"})


def enable_intel_output_cache(*, static_layout: bool = False):
    global _intel_output_cache, _intel_output_static_layout
    _intel_output_cache = {}
    _intel_output_static_layout = bool(static_layout)
    _STATIC_CFG_CACHE.clear()


def _get_font_stat_cached(font_path: str) -> tuple[int, int] | None:
    if not font_path:
        return None
    cached = _FONT_STAT_CACHE.get(font_path)
    if cached is not None:
        return cached
    try:
        st = os.stat(font_path)
        val = (st.st_mtime_ns, st.st_size)
        if len(_FONT_STAT_CACHE) < 64:
            _FONT_STAT_CACHE[font_path] = val
        return val
    except OSError:
        return None


def _freeze_fast(v: Any) -> Any:
    if isinstance(v, (str, int, float, bool, type(None), bytes)):
        return v
    if isinstance(v, (list, tuple)):
        return tuple(_freeze_fast(x) for x in v)
    if isinstance(v, dict):
        return tuple(sorted((str(k), _freeze_fast(val)) for k, val in v.items()))
    return repr(v)


@wraps(_render_value_indicator)
def render_value_indicator_borrowed(*args, **kwargs):
    if _intel_output_cache is None:
        return _render_value_indicator_borrowed_uncached(*args, **kwargs)
    import hashlib
    # Fast positional/keyword unpacking (avoids inspect.Signature.bind overhead)
    n_args = len(args)
    canvas_w = args[0] if n_args > 0 else kwargs.get("canvas_w")
    canvas_h = args[1] if n_args > 1 else kwargs.get("canvas_h")
    layout = args[2] if n_args > 2 else kwargs.get("layout")
    font_path = args[3] if n_args > 3 else kwargs.get("font_path")
    key = args[4] if n_args > 4 else kwargs.get("key")
    value = args[5] if n_args > 5 else kwargs.get("value")
    unit = args[6] if n_args > 6 else kwargs.get("unit")
    label = args[7] if n_args > 7 else kwargs.get("label")
    cfg_override = args[8] if n_args > 8 else kwargs.get("cfg_override")
    formatted_val = args[9] if n_args > 9 else kwargs.get("formatted_val")
    max_distance_m = args[10] if n_args > 10 else kwargs.get("max_distance_m")
    supersample = args[14] if n_args > 14 else kwargs.get("supersample", 1)

    cfg = cfg_override if cfg_override is not None else (layout.get("indicators", {}).get(key, {}) if isinstance(layout, dict) else {})
    if not isinstance(cfg, dict):
        return _render_value_indicator_borrowed_uncached(*args, **kwargs)
    form = cfg.get("form", "text")
    # These renderers ignore timeline/history/map inputs. Unknown/dynamic forms
    # always render, including compass, Lean, maps and animated charts.
    if form not in _CACHEABLE_FORMS or cfg.get("gauge_style") == "compass":
        return _render_value_indicator_borrowed_uncached(*args, **kwargs)

    if form in _TEXT_FORMS:
        # Exact formatting used by _render_text_indicator; its raw value has
        # no other visual role. Bars/gauges keep the full numeric input.
        eff_val = (
            formatted_val
            if formatted_val is not None
            else (f"{value:.1f} {unit}".strip() if value is not None else f"-- {unit}".strip())
        )
        eff_fmt = eff_val
    else:
        eff_val = value
        eff_fmt = formatted_val

    font_stat = _get_font_stat_cached(font_path)
    if font_stat is None:
        return _render_value_indicator_borrowed_uncached(*args, **kwargs)

    # Extra unknown kwargs (rare; ignore breakdown and timeline/map-only args)
    extra_kw = None
    if kwargs:
        _skip = {
            "canvas_w", "canvas_h", "layout", "font_path", "key", "value", "unit", "label",
            "cfg_override", "formatted_val", "max_distance_m", "history_data",
            "current_position", "gps_track", "supersample", "target_dt", "start_dt_utc",
            "split_chart_keys", "map_heading", "async_map", "_borrowed_bar", "breakdown",
        }
        rem = {k: v for k, v in kwargs.items() if k not in _skip}
        if rem:
            extra_kw = _freeze_fast(rem)

    global_cfg = layout.get("global") if isinstance(layout, dict) else None
    layout_gen = layout.get("_project_generation") if isinstance(layout, dict) else None
    if _intel_output_static_layout and cfg_override is None:
        cfg_ck = (id(cfg), layout_gen)
        cfg_frozen = _STATIC_CFG_CACHE.get(cfg_ck)
        if cfg_frozen is None:
            cfg_frozen = _freeze_fast(cfg)
            if len(_STATIC_CFG_CACHE) < 256:
                _STATIC_CFG_CACHE[cfg_ck] = cfg_frozen
        glob_ck = (id(global_cfg), layout_gen)
        global_frozen = _STATIC_CFG_CACHE.get(glob_ck)
        if global_frozen is None:
            global_frozen = _freeze_fast(global_cfg)
            if len(_STATIC_CFG_CACHE) < 256:
                _STATIC_CFG_CACHE[glob_ck] = global_frozen
    else:
        cfg_frozen = _freeze_fast(cfg)
        global_frozen = _freeze_fast(global_cfg)
    signature = (
        key,
        form,
        canvas_w,
        canvas_h,
        font_path,
        font_stat,
        eff_val,
        eff_fmt,
        unit,
        label,
        max_distance_m,
        supersample,
        cfg_frozen,
        global_frozen,
        layout_gen,
        extra_kw,
    )

    cached = _intel_output_cache.get(key)
    if cached is not None and cached[0] == signature:
        from src.sc_h_env import sc_h_env

        if sc_h_env("INTEL_WIDGET_CACHE_PARITY_DIR"):
            _audit_intel_cache_result(cached[1], _render_value_indicator_borrowed_uncached(*args, **kwargs))
        return cached[1]
    result = _render_value_indicator_borrowed_uncached(*args, **kwargs)
    img = result[0]
    if img is not None:
        try:
            img._immutable_cached = True
            img._cache_digest = hashlib.blake2b(repr(signature).encode("utf-8"), digest_size=8).digest()
        except Exception:
            pass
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
