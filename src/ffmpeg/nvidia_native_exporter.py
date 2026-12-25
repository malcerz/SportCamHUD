"""NVIDIA Native D3D11/NVENC Export Adapter for SportCamHUD.

Executes single-pass live MP4 export with hardware D3D11VA decode,
Direct2D / DirectWrite HUD, native GPU map rotation, P010 VideoProcessor,
NVENC HEVC/AV1 encoding, single-pass live audio stream copy, and live MP4 muxer.
"""

from __future__ import annotations

import os
import sys
import time
import math
import bisect
import hashlib
import json
import sqlite3
import ctypes
from ctypes import wintypes
from fractions import Fraction
import subprocess
import threading
import uuid
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.ffmpeg.nvidia_config import (
    NvidiaBackend,
    LOCKED_PROFILES,
    resolve_nvidia_profile,
    resolve_nvidia_preset,
    get_native_dll_path,
    load_native_pipeline,
    ScHVideoClipDesc,
    ScHFrameState,
    telemetry_array_for_dll,
    ScHIndicatorDesc,
    ScHIndicatorStyle,
    ScHTextStyle,
    ScHTimeDisplayStyle,
    ScHBarStyle,
    ScHSegmentBarStyle,
    ScHGaugeStyle,
    ScHChartStyle,
    ScHMapStyle,
    ScHEncoderConfig,
    ScHNvencConfig,
    ScHProgressInfo,
    ScHPipelineStats,
    ScHCompressionStats,
)
from src.indicators.frame_data import compute_indicator_auto_ranges
from src.indicators.helpers import s
from src.process_lifecycle import RenderProcessRegistry


kernel32 = ctypes.windll.kernel32


def parse_color_hex(hex_str: Optional[str], default: int = 0xFFFFFFFF) -> int:
    """Parse hex color string (#RRGGBB or #AARRGGBB) to 0xAARRGGBB uint32."""
    if not hex_str:
        return default
    s_val = hex_str.strip().lstrip("#")
    try:
        if len(s_val) == 6:
            return 0xFF000000 | int(s_val, 16)
        elif len(s_val) == 8:
            return int(s_val, 16)
    except Exception:
        pass
    return default


def _map_render_plan(canvas_w: int, canvas_box_px: int, target_zoom: int) -> dict:
    from src.indicators.moving_map import _map_render_plan as base_plan
    plan = base_plan(canvas_w, canvas_box_px, target_zoom)
    return {
        "effective_zoom": plan["effective_zoom"],
        "zoom_offset": plan["zoom_offset"],
        "scale_factor": 2.0 ** plan["zoom_offset"],
    }


def _native_layout_key(desc: ScHIndicatorDesc) -> str:
    return bytes(desc.key).split(b"\0", 1)[0].decode("utf-8", errors="replace")


def _native_layout_px(cfg: dict[str, Any], canvas_w: int, canvas_h: int) -> tuple[float, float]:
    """Resolve the same top-left layout anchor used by the Legacy compositor."""
    return float(s(cfg.get("x", 0.0), canvas_w)), float(s(cfg.get("y", 0.0), canvas_h))



def _resolve_native_font_family(cfg: dict, layout: dict) -> str:
    from src.indicators.helpers import resolve_indicator_font_path
    from src.gui.layout_manager import resolve_font_path
    from PIL import ImageFont
    default = resolve_font_path(layout.get("global", {}).get("font") or "Arial")
    path = resolve_indicator_font_path(cfg.get("font"), default)
    if path:
        try:
            return ImageFont.truetype(path, 10).getname()[0]
        except OSError:
            pass
    return "Arial"


def _time_display_master_size(cfg: dict) -> float:
    raw = float(cfg.get("size", 0.1))
    return raw * 10.0 if raw <= 0.25 else raw


def _apply_native_layout_geometry(
    indicators: List[ScHIndicatorDesc],
    ind_cfg: dict[str, Any],
    canvas_w: int,
    canvas_h: int,
    min_dim: int,
) -> None:
    """Pass-through: geometry is now computed canonically in build_canonical_indicators."""
    pass


def _is_indicator_active(layout: dict, key: str) -> bool:
    ind_cfg = layout.get("indicators", {})
    if key not in ind_cfg:
        return False
    cfg = ind_cfg[key]
    if isinstance(cfg, dict) and not cfg.get("enabled", True):
        return False
    avail = layout.get("_indicator_availability")
    if avail is not None and not avail.get(key, True):
        return False
    return True


def compute_horizontal_ruler_layout(cfg: dict, canvas_w: int, canvas_h: int, font_path: str = "") -> dict:
    """Universally calculate horizontal ruler canvas geometry matching Python bar.py contract.
    No hardcoded pixel positions; strictly relative to anchor (cx, cy), size, scale, and layout offsets.
    """
    min_dim = min(canvas_w, canvas_h)
    scale = min_dim / 1080.0
    cx = float(cfg.get("x", 50.0)) * canvas_w / 100.0
    cy = float(cfg.get("y", 50.0)) * canvas_h / 100.0
    size_pct = float(cfg.get("size", 15.0))
    size_px = size_pct * canvas_w / 100.0
    w = max(int(round(80 * scale)), int(size_px))
    
    fs = float(cfg.get("font_size", 2.5)) * min_dim / 100.0
    outline = int(cfg.get("line_width", 2))
    title_fs = max(4, int(round(float(cfg.get("title_font_scale", 1.00)) * fs)))
    range_fs = max(4, int(round(float(cfg.get("range_font_scale", 0.82)) * fs)))
    value_fs = max(4, int(round(float(cfg.get("value_font_scale", 1.00)) * fs)))
    
    show_title = bool(cfg.get("show_label", True))
    show_range = bool(cfg.get("show_range_labels", True))
    show_value = bool(cfg.get("show_value", True))
    
    raw_title = str(cfg.get("title_text") or cfg.get("label") or "").strip()
    title = raw_title.upper() if cfg.get("uppercase_title", True) else raw_title
    
    title_h, range_h, value_h = 0, 0, 0
    try:
        from src.indicators.bar import _get_ruler_text_metrics
        from src.indicators.text import load_font
        title_font = load_font(font_path, title_fs) if font_path else None
        range_font = load_font(font_path, range_fs) if font_path else None
        value_font = load_font(font_path, value_fs) if font_path else None
        title_h, range_h, value_h = _get_ruler_text_metrics(
            font_path, title, title_font, show_title,
            "999 km", range_font, show_range,
            "0.0 km", value_font, show_value, max(0, outline),
        )
    except Exception:
        title_h = int(round(title_fs * 1.15)) if show_title else 0
        range_h = int(round(range_fs * 1.15)) if show_range else 0
        value_h = int(round(value_fs * 1.15)) if show_value else 0
        
    title_gap = int(round(5 * scale)) if title_h else 0
    from src.indicators.bar import _label_offset, _resolve_label_position
    label_position = _resolve_label_position(cfg, "top")
    label_ox, label_oy = _label_offset(cfg, 1, scale)
    top_label_extra = title_h + title_gap if label_position == "top" else 0
    bottom_label_extra = title_h + title_gap if label_position == "bottom" else 0
    
    marker_radius = max(int(round(3 * scale)), int(round(float(cfg.get("marker_size", 7)) * scale)))
    pad_x = max(marker_radius + int(round(4 * scale)), int(round(8 * scale)))
    pad_top = int(round(4 * scale))
    value_gap = int(round(4 * scale)) if value_h else 0
    major_len = max(int(round(8 * scale)), int(round(float(cfg.get("major_tick_length", 17)) * scale)))
    track_y = pad_top + top_label_extra + value_h + value_gap + major_len + marker_radius
    bottom_gap = int(round(6 * scale))
    height = int(track_y + marker_radius + bottom_gap + range_h + int(round(5 * scale)) + bottom_label_extra)
    raster_w = w + pad_x * 2
    
    paste_x = int(round(cx - raster_w / 2.0))
    paste_y = int(round(cy - height / 2.0))
    
    canvas_track_x = paste_x + pad_x
    canvas_track_y = paste_y + track_y
    if label_position == "bottom":
        canvas_title_y = paste_y + height - title_h - int(round(1 * scale))
    else:
        raw_title_y = paste_y + pad_top + label_oy
        canvas_title_y = max(paste_y, min(raw_title_y, paste_y + height - title_h))
    canvas_title_x = cx + label_ox
    canvas_range_y = paste_y + track_y + marker_radius + bottom_gap + int(round(3 * scale))
    
    raw_ox = float(cfg.get("text_offset_x", 0.0))
    raw_oy = float(cfg.get("text_offset_y", 0.0))
    value_offset_x = int(round(float(cfg.get("value_offset_x", 0.0)) * canvas_w / 100.0 + raw_ox * (w if abs(raw_ox) <= 1.0 else canvas_w / 100.0)))
    value_offset_y = int(round(float(cfg.get("value_offset_y", 0.0)) * canvas_h / 100.0 + raw_oy * (height if abs(raw_oy) <= 1.0 else canvas_h / 100.0)))
    canvas_value_y = paste_y + pad_top + top_label_extra + value_offset_y
    
    return {
        "track_canvas_x": float(canvas_track_x),
        "track_canvas_y": float(canvas_track_y),
        "track_len": float(w),
        "title_canvas_x": float(canvas_title_x),
        "title_canvas_y": float(canvas_title_y),
        "range_canvas_y": float(canvas_range_y),
        "value_canvas_y": float(canvas_value_y),
        "value_offset_x": float(value_offset_x),
        "value_offset_y": float(value_offset_y),
        "raster_w": float(raster_w),
        "raster_h": float(height),
    }


def compute_vertical_ruler_layout(cfg: dict, canvas_w: int, canvas_h: int, font_path: str = "") -> dict:
    from src.indicators.bar import _resolve_label_position, _label_offset
    from src.indicators.text import load_font
    from src.indicators.helpers import s
    from PIL import Image, ImageDraw

    min_dim = min(canvas_w, canvas_h)
    scale = min_dim / 1080.0
    cx = float(s(cfg.get("x", 50.0), canvas_w))
    cy = float(s(cfg.get("y", 50.0), canvas_h))
    size_px = float(s(cfg.get("size", 15.0), canvas_w))
    fs = max(8, s(cfg.get("font_size", 0.025), min_dim))
    raw_size = float(cfg.get("size", 1.0))
    ruler_scale = raw_size if 0.0 < raw_size <= 1.0 else 1.0
    ss = 1

    def geom(value: float, minimum: float = 1.0) -> int:
        return max(int(round(minimum * ss * scale)), int(round(value * ruler_scale * ss * scale)))

    title_fs = max(4 * ss, int(round(float(cfg.get("title_font_scale", 0.9)) * fs * ss * ruler_scale)))
    label_fs = max(4 * ss, int(round(float(cfg.get("range_font_scale", 0.82)) * fs * ss * ruler_scale)))
    value_fs = max(4 * ss, int(round(float(cfg.get("value_font_scale", 1.0)) * fs * ss * ruler_scale)))
    title_font = load_font(font_path, title_fs) if font_path else None
    tick_font = load_font(font_path, label_fs) if font_path else None
    value_font = load_font(font_path, value_fs) if font_path else None

    outline = int(cfg.get("line_width", 2))
    text_stroke = max(0, int(round(max(1, outline) * ss * ruler_scale)))
    dummy = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dummy)

    raw_title = str(cfg.get("title_text") or cfg.get("label") or "").strip()
    uppercase_title = bool(cfg.get("uppercase_title", True))
    title = raw_title.upper() if uppercase_title else raw_title
    unit = str(cfg.get("unit", "") or "")
    unit_title = unit.upper() if uppercase_title else unit
    if bool(cfg.get("show_label", True)) and bool(cfg.get("title_with_unit", True)) and unit_title and unit_title.strip() != "%":
        title = f"{title} | {unit_title}" if title else unit_title

    from src.indicators.bar import (
        _text_size,
        _resolve_major_tick_plan,
        _resolve_range_decimals,
        _fmt_number,
        _format_slope_number,
        config_decimals,
    )
    val_sample = "8888.8" if cfg.get("show_value", True) else ""
    value_width = _text_size(dd, val_sample, value_font, text_stroke)[0] if (value_font and cfg.get("show_value", True)) else int(fs * 2.5)

    val_min = float(cfg.get("min_val", 0.0))
    val_max = float(cfg.get("max_val", 100.0))
    ticks = int(cfg.get("ticks", 0))
    decimals = config_decimals(cfg, 1)
    is_percent_scale = (
        unit == "%"
        or "battery" in str(raw_title).lower()
        or "battery" in str(cfg.get("field", "")).lower()
    )
    range_decimals = _resolve_range_decimals(cfg, decimals, val_min, val_max, percent_scale=is_percent_scale)

    _mode, major_step, major_divisions, minor_per_major = _resolve_major_tick_plan(cfg, val_min, val_max, ticks)
    rng = val_max - val_min
    if rng <= 0:
        rng = 1.0
    total_divisions = major_divisions * minor_per_major
    tick_list = []
    if major_step is not None and major_step > 0 and rng > 0:
        import math
        minor_step = float(major_step) / minor_per_major
        k_min = int(math.floor(val_min / minor_step - 1e-7))
        k_max = int(math.ceil(val_max / minor_step + 1e-7))
        for k in range(k_min, k_max + 1):
            v = round(k * minor_step, 9)
            if val_min - 1e-7 <= v <= val_max + 1e-7:
                m = round(v / float(major_step)) if major_step else 0
                is_major = abs(m * major_step - v) < 1e-6 or abs(v) < 1e-7
                tick_list.append((v, is_major))
    else:
        tick_list = [(val_min + rng * i / total_divisions, (i % minor_per_major) == 0) for i in range(total_divisions + 1)]

    show_tick_labels = bool(cfg.get("show_tick_labels", False))
    tick_label_signed = bool(cfg.get("tick_label_signed", False))
    show_range = bool(cfg.get("show_range_labels", True))
    label_texts = []
    if show_tick_labels:
        for v, is_major in tick_list:
            if is_major:
                label_texts.append(_format_slope_number(v, 0) if tick_label_signed else _fmt_number(v, 0))
    if show_range and not show_tick_labels:
        label_texts.extend([_fmt_number(val_max, range_decimals), _fmt_number(val_min, range_decimals)])

    if tick_font and label_texts:
        label_widths = [_text_size(dd, t, tick_font, text_stroke)[0] for t in label_texts]
        label_width = max(label_widths)
    else:
        label_width = 0

    title_h = _text_size(dd, title, title_font, text_stroke)[1] if (title_font and bool(cfg.get("show_label", True)) and title) else 0
    title_gap = geom(5.0) if title_h else 0
    label_position = _resolve_label_position(cfg, "top")
    title_width = _text_size(dd, title, title_font, text_stroke)[0] if (title_font and title_h) else 0

    side_left = title_width + geom(6.0) if label_position == "left" else 0
    side_right = title_width + geom(6.0) if label_position == "right" else 0
    top_label_extra = title_h + title_gap if label_position == "top" else 0
    bottom_label_extra = title_h + title_gap if label_position == "bottom" else 0

    track_height = max(int(round(ss * scale)), int(round(max(200 * ss * scale, int(size_px * ss)) * ruler_scale)))
    major_len = geom(float(cfg.get("major_tick_length", 22.0)), 1.0)
    minor_len = geom(float(cfg.get("minor_tick_length", 12.0)), 1.0)
    marker_radius = geom(float(cfg.get("marker_size", 6.0)), 1.0)
    pad_x = geom(8.0)
    pad_top = geom(5.0)

    track_x = side_left + pad_x + label_width + major_len + geom(10.0)
    top = pad_top + top_label_extra
    bottom = top + track_height
    track_width = geom(float(cfg.get("track_width", max(1, float(cfg.get("thickness", 1.8)) * 0.45))), 1.0)

    marker_style = str(cfg.get("marker_style", "dot")).strip().lower()
    marker_len = geom(float(cfg.get("marker_length", 28.0)), 1.0)
    if marker_style == "line":
        value_x = track_x + marker_len + geom(12.0)
    else:
        value_x = track_x + marker_radius + geom(10.0)

    value_position = str(cfg.get("value_position", "moving")).strip().lower()
    static_value = value_position in ("top", "bottom") and bool(cfg.get("show_value", True))

    import math
    if static_value:
        ruler_w = max(track_x + track_width + pad_x + side_right, value_x + pad_x + side_right)
        ruler_h = bottom + geom(8.0) + bottom_label_extra
        pad = max(2 * ss, int(round(6 * ss * min_dim / 1080)))
        from src.indicators.bar import measure_text_with_graphic_degree
        val_sample = "888"
        tw_raw, th_raw, box = measure_text_with_graphic_degree(dd, val_sample, value_font, stroke_width=text_stroke)
        tw, th = int(math.ceil(tw_raw)), int(math.ceil(th_raw))
        band_h = th + 2 * pad
        raster_w = max(ruler_w, tw + 2 * pad)
        raster_h = ruler_h + band_h
        paste_x = int(round(cx - raster_w / 2.0))
        paste_y = int(round(cy - raster_h / 2.0))
        ruler_ox = (raster_w - ruler_w) // 2
        ruler_oy = band_h if value_position == "top" else 0
        track_canvas_x = paste_x + ruler_ox + track_x
        track_canvas_y = paste_y + ruler_oy + top
        val_canvas_x = float(cx)
        val_canvas_y = paste_y + (pad if value_position == "top" else ruler_h + pad)
        ruler_box = (paste_x + ruler_ox, paste_y + ruler_oy, paste_x + ruler_ox + ruler_w, paste_y + ruler_oy + ruler_h)
    else:
        raster_w = max(track_x + track_width + pad_x + side_right, value_x + value_width + pad_x + side_right)
        raster_h = bottom + geom(8.0) + bottom_label_extra
        paste_x = int(round(cx - raster_w / 2.0))
        paste_y = int(round(cy - raster_h / 2.0))
        track_canvas_x = paste_x + track_x
        track_canvas_y = paste_y + top
        val_canvas_x = paste_x + value_x
        val_canvas_y = 0.0
        ruler_box = (paste_x, paste_y, paste_x + raster_w, paste_y + raster_h)

    label_ox, label_oy = _label_offset(cfg, 1, scale)
    title_canvas_x = paste_x + side_left + pad_x + label_ox
    title_canvas_y = paste_y + pad_top + label_oy

    return {
        "track_canvas_x": float(track_canvas_x),
        "track_canvas_y": float(track_canvas_y),
        "track_len": float(track_height),
        "title_canvas_x": float(title_canvas_x),
        "title_canvas_y": float(title_canvas_y),
        "value_canvas_x": float(val_canvas_x),
        "value_canvas_y": float(val_canvas_y),
        "value_font_size": float(value_fs),
        "title_font_size": float(title_fs),
        "range_font_size": float(label_fs),
        "major_len": float(major_len),
        "minor_len": float(minor_len),
        "ruler_box": tuple(float(v) for v in ruler_box),
    }


def compute_segment_bar_layout(cfg: dict, canvas_w: int, canvas_h: int, font_path: str = "") -> dict:
    from src.indicators.helpers import s
    from src.indicators.text import load_font
    from src.indicators.bar import _text_size, _resolve_seg_font, _label_offset
    from PIL import Image, ImageDraw

    min_dim = min(canvas_w, canvas_h)
    scale = min_dim / 1080.0
    cx = float(s(cfg.get("x", 50.0), canvas_w))
    cy = float(s(cfg.get("y", 50.0), canvas_h))
    size_pct = float(cfg.get("size", 12.0))
    size_px = size_pct * canvas_w / 100.0
    width = max(80, int(round(size_px)))

    fs = max(8, int(round(canvas_h * float(cfg.get("font_size", 2.5)) / 100.0)))
    value_fs = max(10, int(round(float(cfg.get("value_font_size", cfg.get("value_font_scale", 1.70))) * fs)))
    label_fs = max(7, int(round(float(cfg.get("label_font_size", cfg.get("label_font_scale", 0.72))) * fs)))
    range_fs = max(7, int(round(float(cfg.get("range_font_size", cfg.get("range_font_scale", 0.82))) * fs)))

    val_font_path, val_fs = _resolve_seg_font(cfg, "value", font_path, value_fs)
    lbl_font_path, lbl_fs = _resolve_seg_font(cfg, "label", font_path, label_fs)
    rng_font_path, rng_fs = _resolve_seg_font(cfg, "range", font_path, range_fs)
    val_font = load_font(val_font_path, val_fs) if val_font_path else None
    lbl_font = load_font(lbl_font_path, lbl_fs) if lbl_font_path else None
    rng_font = load_font(rng_font_path, rng_fs) if rng_font_path else None

    outline = int(cfg.get("line_width", 2))
    text_stroke = max(0, int(round(max(1, outline))))
    dummy = Image.new("RGBA", (16, 16))
    dd = ImageDraw.Draw(dummy)

    show_value = bool(cfg.get("show_value", True))
    show_label = bool(cfg.get("show_label", True))
    show_min = bool(cfg.get("show_min", True))
    show_max = bool(cfg.get("show_max", True))

    val_sample = "100 %" if show_value else ""
    value_h = _text_size(dd, val_sample, val_font, text_stroke)[1] if (val_font and show_value) else int(round(value_fs * 0.85))
    label_text = str(cfg.get("label", ""))
    label_h = _text_size(dd, label_text, lbl_font, text_stroke)[1] if (lbl_font and show_label and label_text) else int(round(label_fs * 1.15))
    range_h = _text_size(dd, "100", rng_font, text_stroke)[1] if (rng_font and (show_min or show_max)) else int(round(range_fs * 1.15))

    label_width = _text_size(dd, label_text, lbl_font, text_stroke)[0] if (lbl_font and show_label and label_text) else 0
    label_position = cfg.get("label_position", "bottom")
    label_side_gap = 6 if label_width else 0
    side_left = label_width + label_side_gap if label_position == "left" else 0
    side_right = label_width + label_side_gap if label_position == "right" else 0

    pad_x = 4 + side_left
    top_pad = 3
    value_gap = max(0, int(cfg.get("value_gap", 3))) if value_h else 0
    label_gap = max(0, int(cfg.get("label_gap", 0)))
    range_gap = max(0, int(cfg.get("range_gap", 0)))
    top_label_extra = label_h + label_gap if label_position == "top" else 0
    bottom_text_h = max(range_h, label_h if label_position == "bottom" else 0)
    bottom_pad = 3

    if "segment_height" in cfg and float(cfg.get("segment_height", 0) or 0) > 0:
        seg_area_h = max(8, int(round(float(cfg["segment_height"]))))
    else:
        seg_area_h = max(16, int(round(width * float(cfg.get("segment_height_ratio", 0.105)))))

    raster_w = width + pad_x * 2 + side_right
    raster_h = int(
        top_pad + top_label_extra + value_h + value_gap
        + seg_area_h + 5
        + bottom_text_h + bottom_pad + label_gap + range_gap
    )

    paste_x = int(round(cx - raster_w / 2.0))
    paste_y = int(round(cy - raster_h / 2.0))

    seg_top = top_pad + top_label_extra + value_h + value_gap
    seg_bottom = seg_top + seg_area_h
    bottom_y = seg_bottom + 5 + label_gap

    seg_canvas_x = paste_x + pad_x
    seg_canvas_y = paste_y + seg_top
    value_canvas_x = paste_x + pad_x
    value_canvas_y = paste_y + top_pad
    label_canvas_y = paste_y + bottom_y

    label_ox, label_oy = _label_offset(cfg, 1, scale)
    label_canvas_x = paste_x + pad_x + width * 0.5 + label_ox

    return {
        "seg_canvas_x": float(seg_canvas_x),
        "seg_canvas_y": float(seg_canvas_y),
        "seg_width": float(width),
        "seg_height": float(seg_area_h),
        "value_canvas_x": float(value_canvas_x),
        "value_canvas_y": float(value_canvas_y),
        "label_canvas_x": float(label_canvas_x),
        "label_canvas_y": float(label_canvas_y),
        "value_font_size": float(val_fs),
        "label_font_size": float(lbl_fs),
        "range_font_size": float(rng_fs),
    }

def _ref_ruler_thickness(cfg: dict, min_dim: int) -> float:
    """Ruler ``thickness`` exactly as src/indicators/dispatcher.py derives it."""
    raw = float(cfg.get("thickness", 1))
    if raw < 1:
        return max(0.25, float(s(0.6, min_dim)) * raw)
    return float(max(1, s(0.6 + (raw - 1) * 0.2, min_dim)))


def _with_alpha(argb: int, alpha: int) -> int:
    return (int(alpha) & 0xFF) << 24 | (int(argb) & 0x00FFFFFF)


def _apply_ref_horizontal_ruler_style(style, cfg: dict, unit: str, min_dim: int) -> None:
    """Stroke/marker/colour parameters of bar.py ``_render_ruler`` (ss=1)."""
    from src.indicators.bar import _resolve_range_decimals, config_decimals
    scale = min_dim / 1080.0
    thickness = _ref_ruler_thickness(cfg, min_dim)
    style.track_width = float(max(1, int(round(max(1.0, thickness) * 0.35 * scale))))
    style.tick_width = float(max(1, int(round(float(cfg.get("tick_width", 1.4)) * scale))))
    style.major_len = float(max(int(round(8 * scale)), int(round(float(cfg.get("major_tick_length", 17)) * scale))))
    style.minor_len = float(max(int(round(4 * scale)), int(round(float(cfg.get("minor_tick_length", 10)) * scale))))
    style.marker_radius_px = float(max(int(round(3 * scale)), int(round(float(cfg.get("marker_size", 7)) * scale))))
    style.marker_border_px = float(max(1, int(round(float(cfg.get("marker_border_width", 1.5)) * scale))))
    style.track_color = _with_alpha(parse_color_hex(cfg.get("track_color"), 0xFFF4F4F4), int(cfg.get("track_alpha", 235)))
    style.tick_color = _with_alpha(parse_color_hex(cfg.get("tick_color"), 0xFFF6F6F6), int(cfg.get("tick_alpha", 240)))
    style.text_color = parse_color_hex(cfg.get("text_color"), 0xFFF4F4F4)
    style.dim_text_color = parse_color_hex(cfg.get("range_color", cfg.get("text_color")), 0xFFE0E0E0)
    style.marker_color = parse_color_hex(cfg.get("marker_color", cfg.get("dot_color")), 0xFF159FA5)
    style.range_units = 1 if cfg.get("range_units", True) else 0
    lo, hi = float(style.min_val), float(style.max_val)
    is_pct = unit == "%" or "battery" in str(cfg.get("field", "")).lower()
    style.range_decimals = int(_resolve_range_decimals(cfg, config_decimals(cfg, 0), lo, hi, percent_scale=is_pct))
    style.value_decimals = -1


def _apply_ref_vertical_ruler_style(style, cfg: dict, unit: str, min_dim: int) -> None:
    """Stroke/marker/colour parameters of bar.py ``_render_ruler_vertical`` (ss=1)."""
    from src.indicators.bar import _resolve_range_decimals, config_decimals
    scale = min_dim / 1080.0
    raw_size = float(cfg.get("size", 1.0))
    ruler_scale = raw_size if 0.0 < raw_size <= 1.0 else 1.0

    def geom(value: float, minimum: float = 1.0) -> float:
        return float(max(int(round(minimum * scale)), int(round(value * ruler_scale * scale))))

    thickness = _ref_ruler_thickness(cfg, min_dim)
    style.track_width = geom(float(cfg.get("track_width", max(1, thickness * 0.45))))
    style.tick_width = geom(float(cfg.get("tick_width", max(1, thickness))))
    style.marker_radius_px = geom(float(cfg.get("marker_size", 6.0)))
    style.marker_border_px = float(max(1, int(round(scale))))
    style.tick_label_gap = geom(4.0)
    style.track_color = parse_color_hex(cfg.get("track_color"), 0xFF8D9AA7) & 0x00FFFFFF | (235 << 24)
    style.tick_color = parse_color_hex(cfg.get("tick_color"), 0xFFDDE7F2) & 0x00FFFFFF | (240 << 24)
    style.text_color = parse_color_hex(cfg.get("text_color"), 0xFFFFFFFF)
    style.dim_text_color = parse_color_hex(cfg.get("range_color"), 0xFFDDE7F2) & 0x00FFFFFF | (235 << 24)
    style.marker_color = parse_color_hex(cfg.get("marker_color"), 0xFFFFD42A)
    style.marker_border_color = parse_color_hex(cfg.get("marker_border_color"), 0xFFFFFFFF)
    style.range_units = 1 if cfg.get("range_units", True) else 0
    style.show_tick_labels = 1 if cfg.get("show_tick_labels", False) else 0
    decimals = config_decimals(cfg, 1)
    lo, hi = float(style.min_val), float(style.max_val)
    style.range_decimals = int(_resolve_range_decimals(cfg, decimals, lo, hi, percent_scale=(unit == "%")))
    style.value_decimals = int(decimals)


def _apply_ref_compass_style(desc, cfg: dict, layout: dict, canvas_w: int, canvas_h: int) -> None:
    """Compass geometry/colours exactly as gauge.py ``_render_compass_indicator`` (ss=1)."""
    from src.indicators.gauge import (
        compass_geometry_scale, compass_geometry_version, compass_tick_angles,
        resolve_compass_mode, _scaled_px,
    )
    g = desc.style.gauge
    min_dim = min(canvas_w, canvas_h)
    size_px = s(cfg.get("size", 0.1), min_dim)          # dispatcher: gauges scale with min_dim
    fs = max(8, s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02), min_dim))
    outline = max(0, int(round(int(layout.get("global", {}).get("text_outline", 3)) * min_dim / 1000)))

    radius = int(round(size_px))
    img_size = int(round(radius * 2.4))
    ring_r = int(round(radius * 0.95))
    gscale = compass_geometry_scale(cfg, size_px)
    min_line = 1
    ring_width = max(min_line, int(round(_scaled_px(cfg.get("compass_ring_width", 1.5), gscale))))
    tick_width = max(min_line, int(round(_scaled_px(cfg.get("compass_tick_width", 1.0), gscale))))
    major_width = max(tick_width, int(round(tick_width * 1.6)))
    pixel_profile = str(cfg.get("tick_profile", "default")).strip().lower() == "pixel"
    if pixel_profile:
        minor_w = max(1, int(round(tick_width * 0.75)))
        major_w = max(1, int(round(tick_width * 1.35)))
    else:
        minor_w, major_w = tick_width, major_width
    angles = compass_tick_angles(cfg)
    step = angles[1][0] - angles[0][0] if len(angles) > 1 else 360.0
    per_major = next((i for i, (_d, m) in enumerate(angles[1:], 1) if m), len(angles))

    def opt_float(key, default):
        v = cfg.get(key, default)
        return float(v) if v is not None else float(default)

    shadow_enabled = bool(cfg.get("shadow_enabled", False))
    s_op = opt_float("shadow_opacity", 0.7)
    shadow_opacity = (s_op / 100.0) if s_op > 1.0 else max(0.0, min(1.0, s_op))
    shadow_distance = _scaled_px(opt_float("shadow_distance", 3.0), gscale)
    shadow_blur = _scaled_px(opt_float("shadow_blur", 2.0), gscale)
    shadow_angle = float(cfg.get("shadow_angle", 45.0))
    if shadow_angle != 45.0:
        sdx = int(round(shadow_distance * math.cos(math.radians(shadow_angle))))
        sdy = int(round(shadow_distance * math.sin(math.radians(shadow_angle))))
    else:
        sdx = sdy = int(round(shadow_distance))
    outline_enabled = bool(cfg.get("outline_enabled", False))
    outline_width = _scaled_px(opt_float("outline_width", 2.0), gscale)

    # compositor.py: paste_x = round(center - w / 2); the dial centre is pixel w // 2.
    rx, ry = s(cfg["x"], canvas_w), s(cfg["y"], canvas_h)
    desc.x = float(int(round(rx - img_size / 2.0)) + img_size // 2) + 0.5
    desc.y = float(int(round(ry - img_size / 2.0)) + img_size // 2) + 0.5
    desc.width = desc.height = float(img_size)

    g.ref_compass = 1
    g.rose_mode = 1 if resolve_compass_mode(cfg) == "rose" else 0
    g.ring_color = _with_alpha(parse_color_hex(cfg.get("compass_ring_color"), 0xFFB8C7D9), 235)
    g.dial_tick_color = _with_alpha(parse_color_hex(cfg.get("compass_tick_color"), 0xFFDDE7F2), 245)
    g.text_color = parse_color_hex(cfg.get("compass_cardinal_color"), 0xFFFFFFFF)
    g.needle_color = parse_color_hex(cfg.get("compass_needle_color"), 0xFFFFD42A)
    g.heading_color = parse_color_hex(cfg.get("compass_heading_color"), 0xFFFFFFFF)
    g.ring_r = float(ring_r)
    g.ring_width = float(ring_width)
    g.tick_w_minor = float(minor_w)
    g.tick_w_major = float(major_w)
    g.tick_len_major = float(max(4, int(round(radius * (0.14 if pixel_profile else 0.10)))))
    g.tick_len_minor = float(max(2, int(round(radius * (0.065 if pixel_profile else 0.055)))))
    g.tick_step_deg = float(step)
    g.ticks_per_major = int(per_major)
    g.label_radius = float(ring_r - int(round(radius * 0.22)))
    g.gauge_font_size = float(max(8, int(round(fs))))
    g.unit_font_size = float(max(8, int(round(fs * 0.78))))
    g.cardinal_stroke = float(max(1, int(round(outline_width))) if outline_enabled and outline_width > 0 else max(1, outline // 2))
    g.heading_stroke = g.cardinal_stroke
    g.needle_tip = float(int(round(ring_r * float(cfg.get("compass_needle_length", 0.62)))))
    g.needle_base = float(max(2, int(round(ring_r * 0.08))))
    g.needle_half_w = float(max(1.5, _scaled_px(cfg.get("compass_needle_width", 3.0), gscale)))
    g.marker_r = float(max(2, int(round(_scaled_px(cfg.get("compass_marker_size", 4.0), gscale)))))
    g.shadow_opacity = float(shadow_opacity if shadow_enabled else 0.0)
    g.shadow_dx, g.shadow_dy = float(sdx), float(sdy)
    g.shadow_blur = float(shadow_blur)
    g.heading_dy = float(int(round(ring_r * 0.36)))
    g.show_cardinals = 1 if cfg.get("compass_show_cardinals", True) else 0
    g.show_heading = 1 if cfg.get("compass_show_heading", cfg.get("show_value", True)) else 0
    _ = compass_geometry_version  # v1 layouts: gscale == 1.0, same formulas


def _apply_ref_lean_style(desc, cfg: dict, layout: dict, canvas_w: int, canvas_h: int, font_path: str) -> None:
    """Lean raster geometry of lean.py ``_render_lean_indicator`` + effects.py v2 shadow (ss=1)."""
    from src.indicators.lean import _load_lean_rotation_source, _rotate_paste_params, _text_size
    from src.indicators.helpers import config_decimals
    from src.indicators.text import load_font
    from PIL import Image, ImageDraw

    L = desc.style.lean
    min_dim = min(canvas_w, canvas_h)
    size_px = s(cfg.get("size", 0.1), canvas_w)
    fs = max(8, s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02), min_dim))
    outline = max(0, int(round(int(layout.get("global", {}).get("text_outline", 3)) * min_dim / 1000)))
    pad = 8
    g = max(32, int(size_px))
    decimals = config_decimals(cfg, 0)
    value_fs = max(8, int(round(float(cfg.get("value_font_scale", 0.9)) * fs)))
    title_fs = max(8, int(round(float(cfg.get("title_font_scale", 1.0)) * fs)))
    text_stroke = max(0, int(round(max(1, outline))))
    show_label = bool(cfg.get("show_label", True))
    show_value = bool(cfg.get("show_value", True))
    raw_title = str(cfg.get("title_text", cfg.get("label") or "")).strip()
    title = raw_title.upper() if cfg.get("uppercase_title", True) else raw_title
    dd = ImageDraw.Draw(Image.new("RGBA", (16, 16), (0, 0, 0, 0)))
    value_font = load_font(font_path, value_fs)
    title_font = load_font(font_path, title_fs)
    sample = f"{-1.0:+.{decimals}f}\u00b0" if show_value else ""
    title_h = _text_size(dd, title, title_font, text_stroke)[1] if show_label and title else 0
    value_w = _text_size(dd, sample, value_font, text_stroke)[0] if sample else 0
    value_h = _text_size(dd, sample, value_font, text_stroke)[1] if sample else 0
    title_gap = 5 if title_h else 0
    value_gap = 4 if value_h else 0
    raster_w = max(g + 2 * pad, value_w + 2 * pad, 2 * pad + 40)
    top = pad + title_h + title_gap
    center_y = top + g / 2.0
    raster_h = int(top + g + value_gap + value_h + pad)

    # effects.py v2 shadow: distance/length are % of the raster's shorter side.
    shadow_on = bool(cfg.get("shadow_enabled", False))
    ref_dim = max(1.0, float(min(raster_w, raster_h)))
    distance = max(0.0, min(100.0, float(cfg.get("shadow_distance", 3.0)))) / 100.0 * ref_dim if shadow_on else 0.0
    angle = math.radians(float(cfg.get("shadow_angle", 45.0)))
    eff_pad = (int(math.ceil(distance)) + 2) if shadow_on else 0
    W = raster_w + 2 * eff_pad
    H = raster_h + 2 * eff_pad
    rx, ry = s(cfg["x"], canvas_w), s(cfg["y"], canvas_h)
    origin_x = int(round(rx - W / 2.0)) + eff_pad
    origin_y = int(round(ry - H / 2.0)) + eff_pad

    src = _load_lean_rotation_source(cfg, g)
    L.ref_lean = 1 if src is not None else 0
    if src is None:
        return
    pad_ref, paste_x_ref, paste_y_ref, sx, sy = _rotate_paste_params(
        src.gw, src.gh, src.pivot_px, src.pivot_py, raster_w, center_y)
    px_ref, py_ref = int(round(paste_x_ref)), int(round(paste_y_ref))
    L.raster_x, L.raster_y = float(origin_x), float(origin_y)
    L.graphic_w, L.graphic_h = float(src.gw), float(src.gh)
    L.graphic_left = float(origin_x + px_ref + src.gx_ref)
    L.graphic_top = float(origin_y + py_ref + src.gy_ref)
    L.pivot_x = float(origin_x + px_ref + pad_ref / 2.0)
    L.pivot_y = float(origin_y + py_ref + pad_ref / 2.0)
    L.value_x = float(origin_x + raster_w / 2.0)
    L.value_y = float(origin_y + top + g + value_gap)
    L.value_stroke = float(text_stroke)
    L.value_font_size = float(value_fs)
    L.decimals = int(decimals)
    L.shadow_dx = float(int(round(math.cos(angle) * distance)))
    L.shadow_dy = float(int(round(math.sin(angle) * distance)))
    op = float(cfg.get("shadow_opacity", 70.0))
    L.shadow_opacity = float(max(0.0, min(1.0, op / 100.0))) if shadow_on and distance > 0 else 0.0


def _set_widget_shadow_fx(desc, steps: list, opacity: float, blur: float = 0.0) -> None:
    """steps: [(dx, dy, weight)] -> ScHIndicatorDesc.fx_* (max 32, evenly subsampled)."""
    steps = [st for st in steps if st[2] > 0.0]
    if not steps or opacity <= 0.0:
        desc.fx_opacity = 0.0
        desc.fx_steps = 0
        return
    if len(steps) > 32:
        steps = [steps[int(round(i * (len(steps) - 1) / 31.0))] for i in range(32)]
    desc.fx_opacity = float(min(1.0, opacity))
    desc.fx_blur = float(max(0.0, blur))
    desc.fx_steps = len(steps)
    for i, (dx, dy, w) in enumerate(steps):
        desc.fx_dx[i], desc.fx_dy[i], desc.fx_w[i] = float(dx), float(dy), float(w)


def _apply_effects_shadow_fx(desc, cfg: dict, raster_w: float, raster_h: float, min_dim: int) -> None:
    """effects.py ``apply_indicator_effects`` shadow trail (outline is not used by these widgets)."""
    from src.indicators.effects import is_effects_v2
    if not cfg.get("shadow_enabled", False):
        return
    if is_effects_v2(cfg):
        ref_dim = max(1.0, float(min(raster_w, raster_h)))
        distance = max(0.0, min(100.0, float(cfg.get("shadow_distance", 3.0)))) / 100.0 * ref_dim
        length = max(0.0, min(100.0, float(cfg.get("shadow_length", 0.0)))) / 100.0 * ref_dim
        opacity = max(0.0, min(1.0, float(cfg.get("shadow_opacity", 70.0)) / 100.0))
        fade = max(0.0, min(1.0, float(cfg.get("shadow_fade", 100.0)) / 100.0))
    else:
        scale = min_dim / 540.0
        distance = max(0.0, float(cfg.get("shadow_distance", 3.0)) * scale)
        length = max(0.0, float(cfg.get("shadow_length", 0.0)) * scale)
        op = float(cfg.get("shadow_opacity", 0.7))
        opacity = max(0.0, min(1.0, op / 100.0 if op > 1.0 else op))
        fd = float(cfg.get("shadow_fade", 1.0))
        fade = max(0.0, min(1.0, fd / 100.0 if fd > 1.0 else fd))
    if distance == 0.0 and length == 0.0:
        return
    ang = math.radians(float(cfg.get("shadow_angle", 45.0)))
    n = max(1, int(math.ceil(length)))
    steps = []
    for step in range(n + 1):
        fraction = (step / n) if length > 0.0 else 0.0
        reach = distance + length * fraction
        steps.append((int(round(math.cos(ang) * reach)), int(round(math.sin(ang) * reach)), 1.0 - fade * fraction))
    _set_widget_shadow_fx(desc, steps, opacity)


def _apply_gauge_dial_shadow_fx(desc, cfg: dict) -> None:
    """gauge.py ``_render_gauge_indicator`` static dial drop-shadow (ss=1)."""
    if not cfg.get("shadow_enabled", False):
        return
    op = float(cfg.get("shadow_opacity", 0.6))
    opacity = (op / 100.0) if op > 1.0 else max(0.0, min(1.0, op))
    fd = float(cfg.get("shadow_fade", 1.0))
    fade = (fd / 100.0) if fd > 1.0 else max(0.0, min(1.0, fd))
    blur = float(cfg.get("shadow_blur", 2.0))
    s_dist = int(round(float(cfg.get("shadow_distance", 2.0))))
    s_len = int(round(float(cfg.get("shadow_length", 0.0))))
    angle = float(cfg.get("shadow_angle", 45.0))

    def off(reach: float) -> tuple[int, int]:
        if angle == 45.0:
            return int(round(reach)), int(round(reach))
        r = math.radians(angle)
        return int(round(reach * math.cos(r))), int(round(reach * math.sin(r)))

    if s_len <= 0:
        steps = [(*off(s_dist), 1.0)]
    else:
        n = max(1, min(30, s_len))
        steps = [(*off(s_dist + (k / n) * s_len), max(0.0, 1.0 - fade * (k / n))) for k in range(n + 1)]
    _set_widget_shadow_fx(desc, steps, opacity, blur=max(0.5, blur) if blur > 0 else 0.0)


def _apply_ref_speed_gauge_style(desc, cfg: dict, layout: dict, canvas_w: int, canvas_h: int) -> None:
    """Speed gauge exactly as gauge.py ``_render_gauge_indicator`` (non-pixel and pixel tick profiles)."""
    from src.indicators.gauge import resolve_gauge_needle_render_widths_px
    g = desc.style.gauge
    min_dim = min(canvas_w, canvas_h)
    size_px = s(cfg.get("size", 0.1), min_dim)
    fs = max(8, s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02), min_dim))
    outline = max(0, int(round(int(layout.get("global", {}).get("text_outline", 3)) * min_dim / 1000)))
    ss = max(2, int(cfg.get("supersample", layout.get("global", {}).get("antialiasing", 1)) or 1))
    radius = size_px * ss
    out_size = int(size_px * 2.4)
    pixel = str(cfg.get("tick_profile", "default")).strip().lower() == "pixel"
    leg = float(cfg.get("thickness", 3))
    maj_len_raw = float(cfg.get("major_tick_length", leg))
    maj_thick_raw = float(cfg.get("major_tick_thickness", leg))
    min_len_raw = float(cfg.get("minor_tick_length", leg))
    min_thick_raw = float(cfg.get("minor_tick_thickness", leg))

    def factor(raw):
        return float(max(1, s(0.6 + (raw - 1) * 0.2, min_dim)))

    mlf, mtf, nlf, ntf = factor(maj_len_raw), factor(maj_thick_raw), factor(min_len_raw), factor(min_thick_raw)
    dlf, dtf = (mlf + nlf) / 2.0, (mtf + ntf) / 2.0
    if pixel:
        base = leg if "major_tick_length" in cfg else 4.0
        g.maj_len_ss = float(max(8 * ss, radius * 0.12 * (maj_len_raw / max(0.1, base))))
        g.maj_w_ss = float(max(3 * ss, int(round(mtf * 1.15 * ss))))
        g.mid_len_ss = float(max(5 * ss, radius * 0.075 * (((maj_len_raw + min_len_raw) / 2.0) / max(0.1, base))))
        g.mid_w_ss = float(max(2 * ss, int(round(dtf * 0.70 * ss))))
        base_m = leg if "minor_tick_length" in cfg else 4.0
        g.min_len_ss = float(max(3 * ss, radius * 0.035 * (min_len_raw / max(0.1, base_m))))
        g.min_w_ss = float(max(1 * ss, int(round(ntf * 0.42 * ss))))
    else:
        g.maj_len_ss = float(mlf * 1.4 * ss)
        g.maj_w_ss = float(max(3 * ss, int(mtf * 0.8) * ss))
        g.mid_len_ss = float(dlf * 0.9 * ss)
        g.mid_w_ss = float(max(2 * ss, int(dtf * 0.5) * ss))
        g.min_len_ss = float(nlf * 0.5 * ss)
        g.min_w_ss = float(max(1 * ss, int(ntf * 0.3) * ss))
    g.ref_speed = 1
    g.ss = float(ss)
    g.radius_ss = float(radius)
    g.label_stroke_ss = float(ss)            # no outline_enabled: stroke_width=ss, fill alpha 240
    g.gauge_font_size = float(max(8, fs))   # gauge_fs = fs * ss, i.e. fs after downsampling
    g.value_font_size = float(max(8, fs))
    g.needle_r_out = float(max(2, int(radius * float(cfg.get("needle_length", 1.1)) / ss)))
    g.needle_r_in = float(max(1, int(radius * 0.05)))   # gauge.py uses the supersampled radius here
    draw_base_w, _ = resolve_gauge_needle_render_widths_px(
        cfg.get("needle_width", 4),
        cfg.get("needle_tip_width", 0),
        min_dim,
        pixel_profile=pixel,
    )
    g.needle_width = float(draw_base_w)
    c = out_size // 2
    g.value_cx = float(c + int(round(float(cfg.get("text_offset_x", 0.0) or 0.0) * out_size)))
    g.value_py = float(c + int(radius * 0.15 / ss) + int(round(float(cfg.get("text_offset_y", 0.0) or 0.0) * out_size)))
    g.value_stroke = float(max(1, outline))
    rx, ry = s(cfg["x"], canvas_w), s(cfg["y"], canvas_h)
    g.tile_x = float(int(round(rx - out_size / 2.0)))
    g.tile_y = float(int(round(ry - out_size / 2.0)))
    desc.width = desc.height = float(out_size)
    unit = str(cfg.get("unit") or "km/h")
    g.unit = unit if cfg.get("show_units", True) else ""   # compositor: f"{val} {unit}", case as configured
    if cfg.get("shadow_enabled", False):
        op = float(cfg.get("shadow_opacity", 0.6))
        fd = float(cfg.get("shadow_fade", 1.0))
        g.speed_shadow_opacity = float((op / 100.0) if op > 1.0 else max(0.0, min(1.0, op)))
        g.shadow_fade = float((fd / 100.0) if fd > 1.0 else max(0.0, min(1.0, fd)))
        g.dial_s_dist_ss = float(int(round(float(cfg.get("shadow_distance", 2.0)) * ss)))
        g.dial_s_len_ss = float(int(round(float(cfg.get("shadow_length", 0.0)) * ss)))
        g.dial_blur_ss = float(max(0.5, float(cfg.get("shadow_blur", 2.0)) * ss)) if float(cfg.get("shadow_blur", 2.0)) > 0 else 0.0
        g.needle_s_dist = float(cfg.get("shadow_distance", 3.0))
        g.needle_s_len = float(cfg.get("shadow_length", 0.0))
    else:
        g.speed_shadow_opacity = 0.0


def _ref_value_format(key: str, cfg: dict, unit: str) -> tuple[int, str]:
    """compositor.py value formatting for bar widgets: (decimals, suffix)."""
    from src.indicators.compositor import presentation_default_precision, resolve_presentation_precision
    if key.startswith("fit_"):
        default = presentation_default_precision(key, cfg)
    elif "voltage" in key or unit == "V":
        default = 2
    elif "solar" in key.lower() or "battery" in key.lower() or unit == "%":
        default = 0
    else:
        default = 1
    decimals = int(resolve_presentation_precision(cfg, default, field=key))
    if not cfg.get("show_units", True):
        return decimals, ""
    if unit == "%":
        return decimals, "%"
    return decimals, (f" {unit}" if unit else "")


def _apply_ref_horizontal_ruler_geometry(style, key: str, cfg: dict, unit: str, canvas_w: int, canvas_h: int,
                                         font_path: str, outline: int) -> dict:
    """Track/title/range/value anchors of bar.py ``_render_ruler`` (ss=1) in canvas px."""
    from src.indicators.bar import (
        _get_ruler_text_metrics, _label_offset, _resolve_label_position, _resolve_range_decimals,
        _fmt_number, _text_size, config_decimals,
    )
    from src.indicators.text import load_font
    from PIL import Image, ImageDraw
    min_dim = min(canvas_w, canvas_h)
    scale = min_dim / 1080.0
    width = max(int(round(80 * scale)), int(s(cfg.get("size", 0.1), canvas_w)))
    fs = max(8, s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02), min_dim))
    title_fs = max(4, int(round(float(cfg.get("title_font_scale", 1.00)) * fs)))
    label_fs = max(4, int(round(float(cfg.get("range_font_scale", 0.82)) * fs)))
    value_fs = max(4, int(round(float(cfg.get("value_font_scale", 1.00)) * fs)))
    title_font, range_font, value_font = load_font(font_path, title_fs), load_font(font_path, label_fs), load_font(font_path, value_fs)
    text_stroke = max(0, int(round(max(1, outline))))
    show_title = bool(cfg.get("show_label", True))
    show_range = bool(cfg.get("show_range_labels", True))
    show_value = bool(cfg.get("show_value", True))
    decimals = config_decimals(cfg, 0)
    lo, hi = float(style.min_val), float(style.max_val)
    is_pct = unit == "%" or "battery" in str(cfg.get("field", "")).lower()
    range_decimals = _resolve_range_decimals(cfg, decimals, lo, hi, percent_scale=is_pct)
    raw_title = str(cfg.get("title_text") or cfg.get("label") or key).strip()
    title = raw_title.upper() if cfg.get("uppercase_title", True) else raw_title
    unit_title = unit.upper() if cfg.get("uppercase_title", True) else unit
    if show_title and cfg.get("title_with_unit", True) and unit_title and unit_title.strip() != "%":
        title = f"{title} | {unit_title}" if title else unit_title
    range_sample = f"{_fmt_number(max(abs(lo), abs(hi)), range_decimals)} {unit}".strip()
    title_h, range_h, value_h = _get_ruler_text_metrics(
        font_path, title, title_font, show_title, range_sample, range_font, show_range,
        "8888.8", value_font, show_value, text_stroke)
    dd = ImageDraw.Draw(Image.new("RGBA", (16, 16), (0, 0, 0, 0)))
    title_gap = int(round(5 * scale)) if title_h else 0
    label_position = _resolve_label_position(cfg, "top")
    label_ox, label_oy = _label_offset(cfg, 1, scale)
    title_width = _text_size(dd, title, title_font, text_stroke)[0] if title_h else 0
    side_gap = int(round(6 * scale)) if title_h else 0
    side_left = title_width + side_gap if label_position == "left" else 0
    side_right = title_width + side_gap if label_position == "right" else 0
    top_label_extra = title_h + title_gap if label_position == "top" else 0
    bottom_label_extra = title_h + title_gap if label_position == "bottom" else 0
    marker_radius = max(int(round(3 * scale)), int(round(float(cfg.get("marker_size", 7)) * scale)))
    major_len = max(int(round(8 * scale)), int(round(float(cfg.get("major_tick_length", 17)) * scale)))
    pad_x = max(marker_radius + int(round(4 * scale)), int(round(8 * scale)))
    pad_top = int(round(4 * scale))
    value_gap = int(round(4 * scale)) if value_h else 0
    track_y = pad_top + top_label_extra + value_h + value_gap + major_len + marker_radius
    bottom_gap = int(round(6 * scale))
    height = int(track_y + marker_radius + bottom_gap + range_h + int(round(5 * scale)) + bottom_label_extra)
    raster_w = width + pad_x * 2 + side_left + side_right
    rx, ry = s(cfg["x"], canvas_w), s(cfg["y"], canvas_h)
    ox, oy = int(round(rx - raster_w / 2.0)), int(round(ry - height / 2.0))

    style.track_canvas_x = float(ox + side_left + pad_x)
    style.track_canvas_y = float(oy + track_y)
    style.track_len = float(width)
    if label_position == "bottom":
        tx, ty, tv = side_left + pad_x + width / 2 + label_ox, height - int(round(4 * scale)) + label_oy, "s"
    elif label_position == "left":
        tx, ty, tv = side_left / 2 + label_ox, track_y + label_oy, "m"
    elif label_position == "right":
        tx, ty, tv = raster_w - side_right / 2 + label_ox, track_y + label_oy, "m"
    elif label_position == "inside":
        tx, ty, tv = side_left + pad_x + width / 2 + label_ox, track_y + label_oy, "m"
    else:
        tx, ty, tv = side_left + pad_x + width / 2 + label_ox, pad_top + label_oy, "a"
    style.title = title
    style.show_label = 1 if (show_title and title) else 0
    style.title_canvas_x, style.title_canvas_y, style.title_anchor_v = float(ox + tx), float(oy + ty), ord(tv)
    style.range_canvas_y = float(oy + track_y + marker_radius + bottom_gap)
    style.show_mid = 1 if cfg.get("show_mid_label", True) else 0
    raw_ox = float(cfg.get("text_offset_x", 0.0))
    raw_oy = float(cfg.get("text_offset_y", 0.0))
    style.value_offset_x = float(int(round(float(cfg.get("value_offset_x", 0.0)) * canvas_w / 100.0
                                           + raw_ox * (width if abs(raw_ox) <= 1.0 else canvas_w / 100.0))))
    voy = int(round(float(cfg.get("value_offset_y", 0.0)) * canvas_h / 100.0
                    + raw_oy * (height if abs(raw_oy) <= 1.0 else canvas_h / 100.0)))
    style.value_canvas_y = float(oy + pad_top + title_h + (title_gap if title_h else 0) + voy)
    style.title_font_size, style.range_font_size, style.value_font_size = float(title_fs), float(label_fs), float(value_fs)
    style.outline_width = float(text_stroke)
    style.raster_x0, style.raster_y0 = float(ox), float(oy)
    style.raster_x1, style.raster_y1 = float(ox + raster_w), float(oy + height)
    style.value_decimals, style.value_suffix = _ref_value_format(key, cfg, unit)
    return {"raster_w": float(raster_w), "raster_h": float(height)}


def _apply_ref_segment_bar_geometry(desc, key: str, cfg: dict, unit: str, canvas_w: int, canvas_h: int,
                                    font_path: str, outline: int) -> None:
    """Geometry/colours/texts of bar.py ``_render_segments`` + ``_build_seg_base_layer`` (ss=1)."""
    from src.indicators.bar import (
        _resolve_segment_count, _resolve_range_decimals, _resolve_seg_font, _resolve_label_position,
        _label_offset, _resolve_segment_inactive_opacity, _resolve_segment_inactive_color,
        _resolve_segment_radius, _resolve_segment_gradient, _segment_color_mode, _text_size, _fmt_number,
        _rgba, config_decimals,
    )
    from src.indicators.text import load_font
    from PIL import Image, ImageDraw
    sb = desc.style.segment_bar
    if _segment_color_mode(cfg) != "gradient" or str(cfg.get("gradient_space", "rgb")).lower() == "hsv" \
            or str(cfg.get("segment_fill_mode", "whole")).lower() == "partial" \
            or str(cfg.get("fill_direction", cfg.get("direction", "forward"))).lower() == "reverse" \
            or len(_resolve_segment_gradient(cfg)) != 2 or cfg.get("icon"):
        return   # variants outside the native reference path keep the legacy renderer
    min_dim = min(canvas_w, canvas_h)
    scale = min_dim / 1080.0
    fs = max(8, s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02), min_dim))
    width = max(80, int(s(cfg.get("size", 0.1), canvas_w)))
    segments = _resolve_segment_count(cfg)
    gap = max(0, int(round(float(cfg.get("segment_gap", 3)))))
    label = str(cfg.get("label", "") or "")
    is_pct = True
    decimals = config_decimals(cfg, 0 if is_pct else 1)
    lo, hi = float(sb.min_val), float(sb.max_val)
    range_decimals = _resolve_range_decimals(cfg, decimals, lo, hi, percent_scale=is_pct)
    value_fs = max(10, int(round(float(cfg.get("value_font_size", cfg.get("value_font_scale", 1.70))) * fs)))
    label_fs = max(7, int(round(float(cfg.get("label_font_size", cfg.get("label_font_scale", 0.72))) * fs)))
    range_fs = max(7, int(round(float(cfg.get("range_font_size", cfg.get("range_font_scale", 0.82))) * fs)))
    vfp, value_fs = _resolve_seg_font(cfg, "value", font_path, value_fs)
    lfp, label_fs = _resolve_seg_font(cfg, "label", font_path, label_fs)
    rfp, range_fs = _resolve_seg_font(cfg, "range", font_path, range_fs)
    value_font, label_font, range_font = load_font(vfp, value_fs), load_font(lfp, label_fs), load_font(rfp, range_fs)
    text_stroke = max(0, int(round(max(1, outline))))
    show_value, show_label = bool(cfg.get("show_value", True)), bool(cfg.get("show_label", True))
    show_min, show_max = bool(cfg.get("show_min", True)), bool(cfg.get("show_max", True))
    decimals_v, suffix = _ref_value_format(key, cfg, unit)
    value_text = f"{_fmt_number(hi, decimals_v)}{suffix}"
    dd = ImageDraw.Draw(Image.new("RGBA", (16, 16), (0, 0, 0, 0)))
    value_h = _text_size(dd, value_text, value_font, text_stroke)[1] if show_value else 0
    label_h = _text_size(dd, label, label_font, text_stroke)[1] if show_label and label else 0
    range_h = _text_size(dd, _fmt_number(max(abs(lo), abs(hi)), range_decimals), range_font, text_stroke)[1] if (show_min or show_max) else 0
    label_position = _resolve_label_position(cfg, "bottom")
    lox, loy = _label_offset(cfg, 1, scale)
    label_width = _text_size(dd, label, label_font, text_stroke)[0] if show_label and label else 0
    gap_side = 6 if label_width else 0
    side_left = label_width + gap_side if label_position == "left" else 0
    side_right = label_width + gap_side if label_position == "right" else 0
    pad_x = 4 + side_left
    top_pad = 3
    value_gap = max(0, int(cfg.get("value_gap", 3))) if value_h else 0
    label_gap = max(0, int(cfg.get("label_gap", 0)))
    range_gap = max(0, int(cfg.get("range_gap", 0)))
    top_label_extra = label_h + label_gap if label_position == "top" else 0
    bottom_text_h = max(range_h, label_h if label_position == "bottom" else 0)
    if "segment_height" in cfg and float(cfg.get("segment_height", 0) or 0) > 0:
        seg_area_h = max(8, int(round(float(cfg["segment_height"]))))
    else:
        seg_area_h = max(16, int(round(width * float(cfg.get("segment_height_ratio", 0.105)))))
    raster_w = width + pad_x * 2 + side_right
    raster_h = int(top_pad + top_label_extra + value_h + value_gap + seg_area_h + 5 + bottom_text_h + 3 + label_gap + range_gap)
    seg_top = top_pad + top_label_extra + value_h + value_gap
    seg_bottom = seg_top + seg_area_h
    bottom_y = seg_bottom + 5 + label_gap
    total_gap = gap * (segments - 1)
    if total_gap >= width:
        gap, total_gap = 0, 0
    seg_w = (width - total_gap) / segments
    if seg_w < 1.0:
        gap, seg_w = 0, max(1.0, width / segments)
    radius = _resolve_segment_radius(cfg, int(round(seg_w)), seg_area_h, 1)
    rx, ry = s(cfg["x"], canvas_w), s(cfg["y"], canvas_h)
    ox, oy = int(round(rx - raster_w / 2.0)), int(round(ry - raster_h / 2.0))

    stops = _resolve_segment_gradient(cfg)
    sb.ref_seg = 1
    sb.raster_x0, sb.raster_y0, sb.raster_x1, sb.raster_y1 = float(ox), float(oy), float(ox + raster_w), float(oy + raster_h)
    sb.segments = int(segments)
    sb.seg_x0, sb.seg_bottom, sb.seg_area_h = float(ox + pad_x), float(oy + seg_bottom), float(seg_area_h)
    sb.seg_w_f, sb.seg_gap, sb.seg_radius, sb.shadow_off = float(seg_w), float(gap), float(radius), 1.0
    sb.grow_height = 1 if cfg.get("grow_height", True) else 0
    sb.grow_start = float(max(0.0, min(1.0, float(cfg.get("grow_start", 0.55)))))
    sb.active_color_start = parse_color_hex(stops[0], 0xFF16A7AF)
    sb.active_color_end = parse_color_hex(stops[1], 0xFFFF9A2E)
    sb.inactive_color = _with_alpha(parse_color_hex(_resolve_segment_inactive_color(cfg), 0xFF3E3E3E),
                                    int(round(_resolve_segment_inactive_opacity(cfg) * 255)))
    text_rgba = _rgba(cfg.get("text_color", "#FFFFFF"), (255, 255, 255), 255)
    sb.text_color = (255 << 24) | (text_rgba[0] << 16) | (text_rgba[1] << 8) | text_rgba[2]
    dim = _rgba(cfg.get("range_color", "#E0E0E0"), (224, 224, 224), 255)
    sb.dim_color = (255 << 24) | (dim[0] << 16) | (dim[1] << 8) | dim[2]
    sb.value_font_size, sb.label_font_size, sb.range_font_size = float(value_fs), float(label_fs), float(range_fs)
    sb.text_stroke = float(text_stroke)
    sb.show_value, sb.show_label, sb.show_min, sb.show_max = int(show_value), int(show_label and bool(label)), int(show_min), int(show_max)
    va = str(cfg.get("value_align", "left")).strip().lower()
    sb.value_anchor_h = ord({"center": "m", "right": "r"}.get(va, "l"))
    sb.value_x = float(ox + {"m": raster_w / 2, "r": raster_w - pad_x}.get(chr(sb.value_anchor_h), pad_x))
    sb.value_y = float(oy + top_pad)
    sb.value_decimals, sb.value_suffix = decimals_v, suffix
    label_text = label.upper() if cfg.get("uppercase_label", True) else label
    sb.label = label_text
    content_w = seg_w * segments + gap * max(0, segments - 1)
    ccx = pad_x + content_w / 2.0
    align = str(cfg.get("label_align", "center")).strip().lower()
    if label_position == "top":
        lx, ly, ah, av = ccx + lox, top_pad + loy, "m", "a"
    elif label_position in ("left", "right", "inside"):
        sl = max(0, pad_x - 4)
        sr = max(0, raster_w - (pad_x + content_w))
        lx = {"left": sl / 2, "right": raster_w - sr / 2, "inside": ccx}[label_position] + lox
        ly, ah, av = seg_top + seg_area_h / 2 + loy, "m", "m"
    elif align == "left":
        lx, ly, ah, av = pad_x + lox, bottom_y + loy, "l", "a"
    elif align == "right":
        lx, ly, ah, av = raster_w - pad_x + lox, bottom_y + loy, "r", "a"
    else:
        lx, ly, ah, av = ccx + lox, bottom_y + loy, "m", "a"
    sb.label_x, sb.label_y, sb.label_anchor_h, sb.label_anchor_v = float(ox + lx), float(oy + ly), ord(ah), ord(av)
    sb.range_y = float(oy + bottom_y)
    sb.range_left_x, sb.range_right_x = float(ox + pad_x), float(ox + raster_w - pad_x)
    rng_u = bool(cfg.get("range_units", False)) and unit
    sb.min_text = f"{_fmt_number(lo, range_decimals)}{(' ' + unit) if rng_u else ''}"
    sb.max_text = f"{_fmt_number(hi, range_decimals)}{(' ' + unit) if rng_u else ''}"


_REF_TEXT_ICONS: dict = {}


def _apply_ref_text_geometry(desc, key: str, cfg: dict, def_label: str, canvas_w: int, canvas_h: int,
                             global_font_path: str, outline: int) -> None:
    """text.py ``_render_text_indicator`` placement: the cropped tile's ink box top-left lands
    on (x + text_offset_x, y + text_offset_y); icon and text keep their in-tile offsets."""
    from src.indicators.icons import render_icon
    from src.indicators.helpers import resolve_indicator_font_path
    from src.indicators.text import load_font
    from src.indicators.helpers import draw_text_with_graphic_degree
    from PIL import Image, ImageDraw
    if (cfg.get("show_units", True) and (float(cfg.get("text_distance", 0.0) or 0.0)
                                          or float(cfg.get("unit_offset_x", 0.0) or 0.0)
                                          or float(cfg.get("unit_offset_y", 0.0) or 0.0))) \
            or int(cfg.get("rotation", 0) or 0) % 360:
        return   # unit offsets / rotation keep the legacy native layout
    min_dim = min(canvas_w, canvas_h)
    fs = max(8, int(s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02), min_dim)))
    font_path = resolve_indicator_font_path(cfg.get("font"), global_font_path)
    font = load_font(font_path, fs)
    icon = render_icon(cfg.get("icon", "none"), max(8, int(round(fs * 0.90))))
    gap = max(3, int(round(fs * 0.22))) if icon else 0
    rb = font.getbbox("HX0123456789")
    mid = (rb[1] + rb[3]) / 2.0
    pad = outline + 4
    text_y = pad
    if icon:
        icon_x, icon_y = outline, max(outline, int(round(text_y + mid - icon.height / 2.0)))
        text_x = icon_x + icon.width + gap
    else:
        text_x = outline
    # Ink-box origin of the tile: labels start with capitals, so its top/left are value independent.
    sample = f"{cfg.get('label', def_label)}: 8"
    probe = Image.new("RGBA", (int(font.getlength(sample) + text_x + 64), int(fs * 3 + 2 * pad)), (0, 0, 0, 0))
    if icon:
        probe.alpha_composite(icon, (icon_x, icon_y))
    draw_text_with_graphic_degree(ImageDraw.Draw(probe), (text_x, text_y), sample, font=font,
                                  fill=(255, 255, 255, 255), stroke_width=outline, stroke_fill=(0, 0, 0, 255), anchor="la")
    box = probe.getbbox()
    if not box:
        return
    ox = int(round(float(cfg.get("text_offset_x", 0.0) or 0.0) * canvas_w))
    oy = int(round(float(cfg.get("text_offset_y", 0.0) or 0.0) * canvas_h))
    org_x = s(cfg["x"], canvas_w) + ox - box[0]
    org_y = s(cfg["y"], canvas_h) + oy - box[1]
    t = desc.style.text
    t.ref_text = 1
    t.text_x, t.text_y = float(org_x + text_x), float(org_y + text_y)
    t.stroke = float(outline)
    t.font_size = float(fs)
    if icon:
        t.icon_x, t.icon_y = float(org_x + icon_x), float(org_y + icon_y)
        _REF_TEXT_ICONS[key] = icon
    else:
        _REF_TEXT_ICONS.pop(key, None)


def upload_gauge_needle_styles_to_native(dll: ctypes.CDLL, handle: Any, layout: dict,
                                         indicators: List[ScHIndicatorDesc],
                                         min_dim: int = 2160) -> int:
    """P10.57D/P10.59D2: Pillow needle style (tip width, centre marker) of every reference speed gauge.

    Same values as the Generic DLL (generic_gpu_hud.gauge_needle_style on the canonical
    canvas). Without it NVIDIA Native drew a sharp, thinner needle and no centre marker while the
    preview (gauge.py) showed both. Call before sc_h_nvenc_set_indicators.
    """
    set_fn = getattr(dll, "sc_h_nvenc_set_gauge_needle_style", None)
    if set_fn is None:
        print("[NVIDIA GAUGE] DLL lacks sc_h_nvenc_set_gauge_needle_style: speed gauge needle "
              "tip/centre marker differ from the preview", flush=True)
        return 0
    from src.ffmpeg.generic_gpu_hud import gauge_needle_style
    sent = 0
    for d in indicators:
        key = bytes(d.key).split(b"\0", 1)[0].decode("utf-8", errors="replace")
        if d.type != 5 or key == "compass" or not int(getattr(d.style.gauge, "ref_speed", 0)):
            continue
        cfg = (layout.get("indicators", {}) or {}).get(key)
        if not isinstance(cfg, dict) or str(cfg.get("form", "")).lower() != "gauge":
            continue
        tip_px, marker_r, argb = gauge_needle_style(cfg, min_dim=min_dim)
        if set_fn(handle, key.encode("utf-8"), tip_px, marker_r, argb):
            sent += 1
        else:
            print(f"[NVIDIA GAUGE] sc_h_nvenc_set_gauge_needle_style failed for {key}", flush=True)
    return sent


def upload_ref_text_icons(dll: ctypes.CDLL, handle: Any, indicators: List[ScHIndicatorDesc]) -> int:
    """Reference icons (text.py render_icon) for text widgets; call before set_indicators."""
    set_static = getattr(dll, "sc_h_nvenc_set_chart_static", None)
    if set_static is None:
        return 0
    n = 0
    for d in indicators:
        key = d.key.decode()
        icon = _REF_TEXT_ICONS.get(key) if ((d.type == 0 and d.style.text.ref_text) or d.type == 1) else None
        if icon is None:
            continue
        rgba = icon.convert("RGBA")
        x0, y0 = (float(d.style.text.icon_x), float(d.style.text.icon_y)) if d.type == 0 else (0.0, 0.0)
        set_static(handle, key.encode("ascii"), rgba.tobytes("raw", "RGBA"),
                   rgba.width, rgba.height, x0, y0)
        n += 1
    return n


def build_canonical_indicators(layout: dict, auto_ranges=None, canvas_w: int = 3840, canvas_h: int = 2160):
    from src.indicators.contract import metric_template
    result = []
    for key, cfg in (layout.get("indicators") or {}).items():
        if not isinstance(cfg, dict) or not _is_indicator_active(layout, key):
            continue
        canonical = metric_template(key, cfg)
        one = dict(layout, indicators={canonical: dict({"x": 50.0, "y": 50.0}, **cfg)})
        one.pop("_indicator_availability", None)
        ranges = {canonical: auto_ranges[key]} if auto_ranges and key in auto_ranges else auto_ranges
        for desc in _build_legacy_indicators(one, ranges, canvas_w=canvas_w, canvas_h=canvas_h):
            desc.key = key.encode("utf-8")[:63]
            result.append(desc)
    return result


def _build_legacy_indicators(layout: dict, auto_ranges: Optional[dict] = None,
                             canvas_w: int = 3840, canvas_h: int = 2160) -> List[ScHIndicatorDesc]:
    min_dim = min(canvas_w, canvas_h)
    indicators: List[ScHIndicatorDesc] = []
    ind_cfg = layout.get("indicators", {})
    outline_raw = int(layout.get("global", {}).get("text_outline", 3))
    outline_w = float(max(0, int(round(outline_raw * min_dim / 1000))))
    from src.indicators.helpers import resolve_indicator_font_path
    global_font_name = layout.get("global", {}).get("font", "Arial")
    global_font_path = resolve_indicator_font_path(global_font_name, "C:/Windows/Fonts/arial.ttf")

    # 1. time_display
    if _is_indicator_active(layout, "time_display"):
        cfg_td = ind_cfg["time_display"]
        desc = ScHIndicatorDesc()
        desc.type = 1
        desc.key = b"time_display"
        px_x = float(s(cfg_td.get("x", 1.0), canvas_w))
        px_y = float(s(cfg_td.get("y", 1.0), canvas_h))
        desc.x = px_x
        desc.y = px_y
        desc.alpha = 1.0
        desc.z_order = 1
        
        master = _time_display_master_size(cfg_td)
        global_fs = max(14, s(cfg_td.get("font_size", 0.025), min_dim))
        desc.style.time_display.font_family = _resolve_native_font_family(cfg_td, layout)
        desc.style.time_display.global_font_size = float(global_fs)
        desc.style.time_display.outline_width = outline_w
        desc.style.time_display.show_date = 1 if cfg_td.get("show_date", True) else 0
        desc.style.time_display.show_time = 1 if cfg_td.get("show_time", True) else 0
        desc.style.time_display.show_elapsed = 1 if cfg_td.get("show_elapsed", True) else 0
        desc.style.time_display.show_avg_speed = 1 if cfg_td.get("show_avg_speed", True) else 0
        
        desc.style.time_display.date_label = str(cfg_td.get("date_label", "Data")) if cfg_td.get("show_date_label", True) else ""
        desc.style.time_display.time_label = str(cfg_td.get("time_label", "Godzina")) if cfg_td.get("show_time_label", True) else ""
        desc.style.time_display.elapsed_label = str(cfg_td.get("elapsed_label", "Czas")) if cfg_td.get("show_elapsed_label", True) else ""
        desc.style.time_display.avg_speed_label = str(cfg_td.get("avg_speed_label", "Średnia prędkość")) if cfg_td.get("show_avg_speed_label", True) else ""
        
        desc.style.time_display.date_color = parse_color_hex(cfg_td.get("date_color"), 0xFFFFFFFF)
        desc.style.time_display.time_color = parse_color_hex(cfg_td.get("time_color"), 0xFFFFFFFF)
        desc.style.time_display.elapsed_color = parse_color_hex(cfg_td.get("elapsed_color"), 0xFFFFFFFF)
        desc.style.time_display.avg_speed_color = parse_color_hex(cfg_td.get("avg_speed_color"), 0xFFFFFFFF)
        
        desc.style.time_display.date_font_size = float(max(1, s(cfg_td.get("date_font_size", global_fs), min_dim) * master))
        desc.style.time_display.time_font_size = float(max(1, s(cfg_td.get("time_font_size", global_fs), min_dim) * master))
        desc.style.time_display.elapsed_font_size = float(max(1, s(cfg_td.get("elapsed_font_size", global_fs), min_dim) * master))
        desc.style.time_display.avg_speed_font_size = float(max(1, s(cfg_td.get("avg_speed_font_size", global_fs), min_dim) * master))
        
        icon = cfg_td.get("icon", "none")
        desc.style.time_display.icon_name = b"none" if not icon or str(icon).strip().lower() in ("none", "", "0", "false") else str(icon).strip().lower().encode("utf-8")[:31]
        desc.style.time_display.icon_size = float(max(12, int(global_fs * master * 0.9)))
        desc.style.time_display.canvas_x = px_x
        desc.style.time_display.canvas_y = px_y
        if icon and str(icon).strip().lower() not in ("none", "", "0", "false"):
            from src.indicators.icons import render_icon
            ref_icon = render_icon(str(icon).strip().lower(), max(12, int(global_fs * master * 0.9)))
            if ref_icon is not None:
                _REF_TEXT_ICONS["time_display"] = ref_icon   # time_display.py _get_clock_icon
        indicators.append(desc)

    # 2. Text indicators
    text_keys = [
        ("exposure_text", 13, "Exp", "camera"),
        ("iso_text", 12, "ISO", "none"),
        ("temp_text", 11, "Temp", "temperature"),
        ("fit_gopro_battery_text", 10, "Bat", "battery_full"),
    ]
    for key, field_id, def_lbl, def_icon in text_keys:
        if _is_indicator_active(layout, key):
            cfg = ind_cfg[key]
            desc = ScHIndicatorDesc()
            desc.type = 0
            desc.key = key.encode("ascii")
            px_x = float(s(cfg.get("x", 0.0), canvas_w)) + float(cfg.get("text_offset_x", 0.0) or 0.0) * canvas_w
            px_y = float(s(cfg.get("y", 0.0), canvas_h)) + float(cfg.get("text_offset_y", 0.0) or 0.0) * canvas_h
            desc.x = px_x
            desc.y = px_y
            desc.alpha = 1.0
            desc.z_order = 2
            
            fs = max(8, s(cfg.get("font_size", 0.025), min_dim))
            desc.style.text.font_family = _resolve_native_font_family(cfg, layout)
            desc.style.text.font_size = float(fs)
            desc.style.text.text_color = parse_color_hex(cfg.get("text_color"), 0xFFFFFFFF)
            desc.style.text.outline_color = 0xFF000000
            desc.style.text.outline_width = outline_w
            desc.style.text.label = str(cfg.get("label", def_lbl))
            ic = cfg.get("icon", def_icon)
            desc.style.text.icon_name = b"none" if not ic or str(ic).strip().lower() in ("none", "", "0", "false") else str(ic).strip().lower().encode("utf-8")[:31]
            desc.style.text.icon_size = float(max(8, int(round(fs * 0.90))))
            desc.style.text.telemetry_field = field_id
            desc.style.text.canvas_x = px_x
            desc.style.text.canvas_y = px_y
            _apply_ref_text_geometry(desc, key, cfg, def_lbl, canvas_w, canvas_h, global_font_path,
                                     max(0, int(round(outline_raw * min_dim / 1000))))
            indicators.append(desc)

    # 3. Horizontal rulers: fit_distance_text, fit_solar_text, fit_curVpower_text
    ruler_keys = [
        ("fit_distance_text", 6, "Distance", "km", 0.0, 11.0, 10, 5),
        ("fit_solar_text", 8, "Solar", "%", 0.0, 100.0, 10, 5),
        ("fit_curVpower_text", 5, "Power", "W", 0.0, 500.0, 10, 5),
    ]
    for key, field_id, def_lbl, def_unit, d_min, d_max, d_maj, d_min_div in ruler_keys:
        if _is_indicator_active(layout, key):
            cfg = dict(ind_cfg[key])
            auto_scale_active = bool(
                cfg.get("auto_scale")
                or cfg.get("auto_min")
                or cfg.get("auto_max")
            )
            if auto_scale_active and auto_ranges and key in auto_ranges:
                amin, amax = auto_ranges[key]
                if cfg.get("auto_scale") or cfg.get("auto_min"):
                    cfg["min_val"] = amin
                if cfg.get("auto_scale") or cfg.get("auto_max"):
                    cfg["max_val"] = max(cfg.get("min_val", amin) + 0.001, amax)

            desc = ScHIndicatorDesc()
            desc.type = 2
            desc.key = key.encode("ascii")
            cx = float(s(cfg.get("x", 50.0), canvas_w))
            cy = float(s(cfg.get("y", 10.0), canvas_h))
            w = float(s(cfg.get("size", 60.0), canvas_w))
            h = 160.0
            desc.x = cx
            desc.y = cy
            desc.width = w
            desc.height = h
            desc.alpha = 1.0
            desc.z_order = 6
            
            fs = max(8, s(cfg.get("font_size", 0.025), min_dim))
            desc.style.bar.font_family = _resolve_native_font_family(cfg, layout)
            desc.style.bar.title_font_size = float(max(4, int(round(float(cfg.get("title_font_scale", 1.0)) * fs))))
            desc.style.bar.range_font_size = float(max(4, int(round(float(cfg.get("range_font_scale", 0.82)) * fs))))
            desc.style.bar.value_font_size = float(max(4, int(round(float(cfg.get("value_font_scale", 1.0)) * fs))))
            desc.style.bar.track_width = float(max(3.5, float(cfg.get("thickness", 1.8)) * (min_dim / 1080.0)))
            desc.style.bar.outline_width = float(max(2.5, outline_w))
            raw_b_title = str(cfg.get("title_text") or cfg.get("label") or def_lbl).strip()
            desc.style.bar.title = raw_b_title.upper() if cfg.get("uppercase_title", False) else raw_b_title
            desc.style.bar.unit = str(cfg.get("unit", def_unit))
            desc.style.bar.show_label = 1 if cfg.get("show_label", True) else 0
            desc.style.bar.show_range = 1 if cfg.get("show_range_labels", True) else 0
            desc.style.bar.show_value = 1 if cfg.get("show_value", True) else 0
            desc.style.bar.show_tick_labels = 1 if cfg.get("show_tick_labels", False) else 0

            val_min = float(cfg.get("min_val", d_min))
            val_max = float(cfg.get("max_val", d_max))
            ticks = int(cfg.get("ticks", 0))
            from src.indicators.bar import _resolve_major_tick_plan
            _mode, major_step, major_divs, minor_per = _resolve_major_tick_plan(
                cfg, val_min, val_max, ticks
            )
            desc.style.bar.min_val = val_min
            desc.style.bar.max_val = val_max
            desc.style.bar.major_step = float(major_step or 0.0)
            desc.style.bar.major_divisions = int(major_divs)
            desc.style.bar.minor_per_major = int(minor_per)

            desc.style.bar.track_color = parse_color_hex(cfg.get("track_color"), 0xFFF4F4F4)
            desc.style.bar.tick_color = parse_color_hex(cfg.get("tick_color"), 0xFFF6F6F6)
            desc.style.bar.text_color = parse_color_hex(cfg.get("text_color"), 0xFFFFFFFF)
            desc.style.bar.range_color = parse_color_hex(cfg.get("range_color"), 0xFFE0E0E0)
            desc.style.bar.marker_color = parse_color_hex(cfg.get("marker_color"), 0xFF159FA5)
            desc.style.bar.marker_border_color = parse_color_hex(cfg.get("marker_border_color"), 0xFFD8D8D8)
            desc.style.bar.marker_size = float(cfg.get("marker_size", 7.0))
            desc.style.bar.telemetry_field = field_id
            
            font_path = resolve_indicator_font_path(cfg.get("font"), global_font_path)
            geom = compute_horizontal_ruler_layout(cfg, canvas_w, canvas_h, font_path)
            desc.style.bar.track_canvas_x = geom["track_canvas_x"]
            desc.style.bar.track_canvas_y = geom["track_canvas_y"]
            desc.style.bar.track_len = geom["track_len"]
            desc.style.bar.title_canvas_x = geom["title_canvas_x"]
            desc.style.bar.title_canvas_y = geom["title_canvas_y"]
            desc.style.bar.range_canvas_y = geom["range_canvas_y"]
            desc.style.bar.value_canvas_y = geom["value_canvas_y"]
            desc.style.bar.value_offset_x = geom["value_offset_x"]
            desc.style.bar.value_offset_y = geom["value_offset_y"]
            _apply_ref_horizontal_ruler_style(desc.style.bar, cfg, str(desc.style.bar.unit), min_dim)
            ref_geom = _apply_ref_horizontal_ruler_geometry(
                desc.style.bar, key, cfg, str(desc.style.bar.unit), canvas_w, canvas_h, font_path,
                max(0, int(round(outline_raw * min_dim / 1000))))
            _apply_effects_shadow_fx(desc, cfg, ref_geom["raster_w"], ref_geom["raster_h"], min_dim)
            indicators.append(desc)

    # 4. Vertical rulers: alt_text, fit_temperature_text
    vert_ruler_keys = [
        ("alt_text", 7, "Alt", "m", 0.0, 1000.0, 4, 10, 0xFFDC3232),
        ("fit_temperature_text", 11, "Temp", "°C", 0.0, 50.0, 5, 5, 0xFFFF7F00),
    ]
    for key, field_id, def_lbl, def_unit, d_min, d_max, d_maj, d_min_div, def_marker_color in vert_ruler_keys:
        if _is_indicator_active(layout, key):
            cfg = dict(ind_cfg[key])
            auto_scale_active = bool(
                cfg.get("auto_scale")
                or cfg.get("auto_min")
                or cfg.get("auto_max")
            )
            if auto_scale_active and auto_ranges and key in auto_ranges:
                amin, amax = auto_ranges[key]
                if cfg.get("auto_scale") or cfg.get("auto_min"):
                    cfg["min_val"] = amin
                if cfg.get("auto_scale") or cfg.get("auto_max"):
                    cfg["max_val"] = max(cfg.get("min_val", amin) + 0.001, amax)

            desc = ScHIndicatorDesc()
            desc.type = 3
            desc.key = key.encode("ascii")
            cx = float(s(cfg.get("x", 50.0), canvas_w))
            cy = float(s(cfg.get("y", 50.0), canvas_h))
            size_px = float(s(cfg.get("size", 15.0), canvas_w))
            desc.x = cx
            desc.y = cy
            desc.width = 160.0
            desc.height = size_px
            desc.alpha = 1.0
            desc.z_order = 8
            
            font_path = resolve_indicator_font_path(cfg.get("font"), global_font_path)
            geom = compute_vertical_ruler_layout(cfg, canvas_w, canvas_h, font_path)
            desc.style.bar.font_family = _resolve_native_font_family(cfg, layout)
            desc.style.bar.title_font_size = geom["title_font_size"]
            desc.style.bar.range_font_size = geom["range_font_size"]
            desc.style.bar.value_font_size = geom["value_font_size"]
            desc.style.bar.outline_width = outline_w
            
            raw_title = str(cfg.get("title_text") or cfg.get("label") or def_lbl).strip()
            uppercase_title = bool(cfg.get("uppercase_title", True))
            v_title = raw_title.upper() if uppercase_title else raw_title
            # compositor.py known_vals: alt_text always renders with unit "m".
            unit = def_unit if key == "alt_text" else str(cfg.get("unit", def_unit) or "")
            unit_title = unit.upper() if uppercase_title else unit
            if bool(cfg.get("show_label", True)) and bool(cfg.get("title_with_unit", True)) and unit_title and unit_title.strip() != "%":
                v_title = f"{v_title} | {unit_title}" if v_title else unit_title
            desc.style.bar.title = v_title
            desc.style.bar.unit = unit
            desc.style.bar.show_label = 1 if cfg.get("show_label", True) else 0
            desc.style.bar.show_range = 1 if cfg.get("show_range_labels", True) else 0
            desc.style.bar.show_value = 1 if cfg.get("show_value", True) else 0
            desc.style.bar.show_tick_labels = 1 if cfg.get("show_tick_labels", True) else 0

            val_min = float(cfg.get("min_val", d_min))
            val_max = float(cfg.get("max_val", d_max))
            ticks = int(cfg.get("ticks", 0))
            from src.indicators.bar import _resolve_major_tick_plan
            _mode, major_step, major_divs, minor_per = _resolve_major_tick_plan(
                cfg, val_min, val_max, ticks
            )
            desc.style.bar.min_val = val_min
            desc.style.bar.max_val = val_max
            desc.style.bar.major_step = float(major_step or 0.0)
            desc.style.bar.major_divisions = int(major_divs)
            desc.style.bar.minor_per_major = int(minor_per)

            desc.style.bar.track_color = parse_color_hex(cfg.get("track_color"), 0xFFF4F4F4)
            desc.style.bar.tick_color = parse_color_hex(cfg.get("tick_color"), 0xFFF6F6F6)
            desc.style.bar.text_color = parse_color_hex(cfg.get("text_color"), 0xFFFFFFFF)
            desc.style.bar.range_color = parse_color_hex(cfg.get("range_color"), 0xFFE0E0E0)
            desc.style.bar.marker_color = parse_color_hex(cfg.get("marker_color"), def_marker_color)
            desc.style.bar.marker_border_color = parse_color_hex(cfg.get("marker_border_color"), 0xFFD8D8D8)
            desc.style.bar.marker_size = float(cfg.get("marker_size", 6.0))
            desc.style.bar.major_len = geom["major_len"]
            desc.style.bar.minor_len = geom["minor_len"]
            desc.style.bar.telemetry_field = field_id
            
            desc.style.bar.track_canvas_x = geom["track_canvas_x"]
            desc.style.bar.track_canvas_y = geom["track_canvas_y"]
            desc.style.bar.track_len = geom["track_len"]
            desc.style.bar.title_canvas_x = geom["title_canvas_x"]
            desc.style.bar.title_canvas_y = geom["title_canvas_y"]
            desc.style.bar.value_offset_x = geom["value_canvas_x"]
            desc.style.bar.value_canvas_y = geom["value_canvas_y"]
            _apply_ref_vertical_ruler_style(desc.style.bar, cfg, unit, min_dim)
            desc.style.bar.value_decimals, desc.style.bar.value_suffix = _ref_value_format(key, cfg, unit)
            (desc.style.bar.raster_x0, desc.style.bar.raster_y0,
             desc.style.bar.raster_x1, desc.style.bar.raster_y1) = geom["ruler_box"]
            indicators.append(desc)

    # 5. Segment bar: fit_garmin_battery_percent_text
    if _is_indicator_active(layout, "fit_garmin_battery_percent_text"):
        cfg = ind_cfg["fit_garmin_battery_percent_text"]
        desc = ScHIndicatorDesc()
        desc.type = 4
        desc.key = b"fit_garmin_battery_percent_text"
        cx = float(s(cfg.get("x", 91.92), canvas_w))
        cy = float(s(cfg.get("y", 5.11), canvas_h))
        w = float(s(cfg.get("size", 12.0), canvas_w))
        desc.x = cx
        desc.y = cy
        desc.width = w
        desc.height = 60.0
        desc.alpha = 1.0
        desc.z_order = 10
        
        fs = max(8, s(cfg.get("font_size", 0.025), min_dim))
        desc.style.segment_bar.font_family = _resolve_native_font_family(cfg, layout)
        desc.style.segment_bar.label_font_size = float(max(7, int(round(float(cfg.get("label_font_size", 0.72)) * fs))))
        desc.style.segment_bar.value_font_size = float(max(10, int(round(float(cfg.get("value_font_size", 1.70)) * fs))))
        desc.style.segment_bar.range_font_size = float(max(7, int(round(float(cfg.get("range_font_size", 0.82)) * fs))))
        desc.style.segment_bar.outline_width = outline_w
        desc.style.segment_bar.label = str(cfg.get("label", "Garmin Battery"))
        desc.style.segment_bar.unit = "%"
        desc.style.segment_bar.segments = int(cfg.get("segments", 30))
        desc.style.segment_bar.gap = float(cfg.get("segment_gap", 3.0))
        desc.style.segment_bar.radius = float(cfg.get("segment_radius", 4.0))
        desc.style.segment_bar.show_value = 1 if cfg.get("show_value", True) else 0
        desc.style.segment_bar.show_label = 1 if cfg.get("show_label", True) else 0
        desc.style.segment_bar.show_min = 1 if cfg.get("show_min", True) else 0
        desc.style.segment_bar.show_max = 1 if cfg.get("show_max", True) else 0
        desc.style.segment_bar.min_val = float(cfg.get("min_val", 0.0))
        desc.style.segment_bar.max_val = float(cfg.get("max_val", 100.0))
        desc.style.segment_bar.active_color_start = parse_color_hex(cfg.get("segment_color_start"), 0xFFFFE521)
        desc.style.segment_bar.active_color_end = parse_color_hex(cfg.get("segment_color_end"), 0xFFFF0000)
        desc.style.segment_bar.text_color = parse_color_hex(cfg.get("text_color"), 0xFFFFFFFF)
        desc.style.segment_bar.dim_color = parse_color_hex(cfg.get("range_color"), 0xFFE0E0E0)
        desc.style.segment_bar.grow_height = 1 if cfg.get("grow_height", True) else 0
        desc.style.segment_bar.grow_start = float(cfg.get("grow_start", 0.0))
        desc.style.segment_bar.telemetry_field = 9
        
        font_path = resolve_indicator_font_path(cfg.get("font"), global_font_path)
        seg_geom = compute_segment_bar_layout(cfg, canvas_w, canvas_h, font_path)
        desc.style.segment_bar.seg_canvas_x = seg_geom["seg_canvas_x"]
        desc.style.segment_bar.seg_canvas_y = seg_geom["seg_canvas_y"]
        desc.style.segment_bar.seg_width = seg_geom["seg_width"]
        desc.style.segment_bar.seg_height = seg_geom["seg_height"]
        desc.style.segment_bar.value_canvas_x = seg_geom["value_canvas_x"]
        desc.style.segment_bar.value_canvas_y = seg_geom["value_canvas_y"]
        desc.style.segment_bar.label_canvas_x = seg_geom["label_canvas_x"]
        desc.style.segment_bar.label_canvas_y = seg_geom["label_canvas_y"]
        desc.style.segment_bar.value_font_size = seg_geom["value_font_size"]
        desc.style.segment_bar.label_font_size = seg_geom["label_font_size"]
        desc.style.segment_bar.range_font_size = seg_geom["range_font_size"]
        _apply_ref_segment_bar_geometry(desc, "fit_garmin_battery_percent_text", cfg, "%", canvas_w, canvas_h,
                                        font_path, max(0, int(round(outline_raw * min_dim / 1000))))
        indicators.append(desc)

    # 6. Gauge: speed_text
    if _is_indicator_active(layout, "speed_text"):
        cfg = ind_cfg["speed_text"]
        desc = ScHIndicatorDesc()
        desc.type = 5
        desc.key = b"speed_text"
        cx = float(s(cfg.get("x", 50.0), canvas_w))
        cy = float(s(cfg.get("y", 90.2), canvas_h))
        radius_px = float(s(cfg.get("size", 15.0), min_dim))
        side_px = float(int(radius_px * 2.4))
        desc.x = cx
        desc.y = cy
        desc.width = side_px
        desc.height = side_px
        desc.alpha = 1.0
        desc.z_order = 11
        
        fs = max(8, s(cfg.get("font_size", 0.025), min_dim))
        desc.style.gauge.font_family = _resolve_native_font_family(cfg, layout)
        desc.style.gauge.gauge_font_size = float(max(12, int(fs * 0.90)))
        desc.style.gauge.value_font_size = float(fs)
        desc.style.gauge.unit_font_size = float(max(10, int(fs * 0.65)))
        desc.style.gauge.outline_width = float(max(2.5, outline_w))
        from src.indicators.gauge import _gauge_ticks
        g_min = float(cfg.get("min_val", 0.0))
        g_max = float(cfg.get("max_val", 30.0))
        # Same range resolution as the preview/CPU compositor (compositor.py auto_ranges branch +
        # gauge.py display_min): with auto_scale the dial range comes from the telemetry, not the static layout
        # value (a 0..30 export dial clamped the needle at 36.8 km/h while the preview showed 0..50).
        if (cfg.get("auto_scale") or cfg.get("auto_min") or cfg.get("auto_max")) and auto_ranges                 and "speed_text" in auto_ranges:
            a_min, a_max = auto_ranges["speed_text"]
            if cfg.get("auto_scale") or cfg.get("auto_min"):
                g_min = float(a_min)
            if cfg.get("auto_scale") or cfg.get("auto_max"):
                g_max = max(g_min + 0.001, float(a_max))
        g_min = float(math.floor(g_min / 10.0) * 10)
        g_ticks = int(cfg.get("ticks", 20))
        disp_min, disp_max, step_val, maj_int, sub_cnt, tot_ticks = _gauge_ticks(g_min, g_max, g_ticks)
        desc.style.gauge.min_val = disp_min
        desc.style.gauge.max_val = disp_max
        desc.style.gauge.step_val = step_val
        desc.style.gauge.major_intervals = maj_int
        desc.style.gauge.sub_ticks_count = sub_cnt
        desc.style.gauge.ticks = tot_ticks
        from src.indicators.gauge import resolve_gauge_needle_render_widths_px
        pixel_profile = str(cfg.get("tick_profile", "default")).strip().lower() == "pixel"
        needle_width_px, _ = resolve_gauge_needle_render_widths_px(
            cfg.get("needle_width", 6.0), cfg.get("needle_tip_width", 0), min_dim, pixel_profile=pixel_profile
        )
        desc.style.gauge.needle_width = float(needle_width_px)
        desc.style.gauge.needle_length = float(cfg.get("needle_length", 1.0))
        raw_speed_unit = str(cfg.get("unit") or "km/h")
        if cfg.get("show_units", True) and raw_speed_unit:
            desc.style.gauge.unit = raw_speed_unit.upper()
        else:
            desc.style.gauge.unit = ""
        desc.style.gauge.start_deg = float(cfg.get("start_angle", 180.0))
        desc.style.gauge.sweep_deg = float(cfg.get("sweep_angle", 180.0))
        desc.style.gauge.needle_color = parse_color_hex(cfg.get("needle_color"), 0xFFFF0004)
        desc.style.gauge.tick_color = parse_color_hex(cfg.get("tick_color"), 0xFFF0F0F0)
        desc.style.gauge.text_color = parse_color_hex(cfg.get("text_color"), 0xFFFFFFFF)
        desc.style.gauge.telemetry_field = 2
        desc.style.gauge.text_offset_x = float(cfg.get("text_offset_x", 0.0) or 0.0)
        desc.style.gauge.text_offset_y = float(cfg.get("text_offset_y", 0.0) or 0.0)
        _apply_ref_speed_gauge_style(desc, cfg, layout, canvas_w, canvas_h)
        indicators.append(desc)

    # 7. Compass
    if _is_indicator_active(layout, "compass"):
        cfg = ind_cfg["compass"]
        desc = ScHIndicatorDesc()
        desc.type = 5  # SC_H_IND_GAUGE
        desc.key = b"compass"
        cx = float(s(cfg.get("x", 93.5), canvas_w))
        cy = float(s(cfg.get("y", 31.0), canvas_h))
        size_px = float(s(cfg.get("size", 7.8), min_dim))
        desc.x = cx
        desc.y = cy
        desc.width = size_px * 2.4
        desc.height = size_px * 2.4
        desc.alpha = 1.0
        desc.z_order = 15
        
        fs = max(8, s(cfg.get("font_size", 0.025), min_dim))
        desc.style.gauge.font_family = _resolve_native_font_family(cfg, layout)
        desc.style.gauge.gauge_font_size = float(max(8, int(round(fs * 0.75))))
        desc.style.gauge.unit_font_size = float(max(8, int(round(fs * 0.78))))
        desc.style.gauge.value_font_size = float(fs)
        desc.style.gauge.outline_width = outline_w
        desc.style.gauge.needle_color = parse_color_hex(cfg.get("compass_needle_color"), 0xFFFF0000)
        desc.style.gauge.tick_color = parse_color_hex(cfg.get("compass_ring_color"), 0xFFB8C7D9)
        desc.style.gauge.text_color = parse_color_hex(cfg.get("compass_cardinal_color"), 0xFFFFFFFF)
        desc.style.gauge.needle_length = float(cfg.get("compass_needle_length", 0.75))
        desc.style.gauge.needle_width = float(cfg.get("compass_needle_width", 14.6))
        desc.style.gauge.telemetry_field = 0
        _apply_ref_compass_style(desc, cfg, layout, canvas_w, canvas_h)
        indicators.append(desc)

    # 8. Charts: fit_cadence_text, fit_heart_rate_text
    chart_keys = [
        ("fit_cadence_text", 4, "Cadence", "rpm", 0.0, 90.0, 0xFFFF7F00),
        ("fit_heart_rate_text", 3, "Tętno", "bpm", 60.0, 180.0, 0xFFDC3232),
    ]
    for key, field_id, def_lbl, def_unit, d_min, d_max, def_fill in chart_keys:
        if _is_indicator_active(layout, key):
            cfg = ind_cfg[key]
            desc = ScHIndicatorDesc()
            desc.type = 6
            desc.key = key.encode("ascii")
            cx = float(s(cfg.get("x", 20.0), canvas_w))
            cy = float(s(cfg.get("y", 90.0), canvas_h))
            chart_w = float(s(cfg.get("size", 25.0), canvas_w))
            chart_h = max(40.0, chart_w * 0.4)
            fs = max(8, s(cfg.get("font_size", 0.025), min_dim))
            lbl = str(cfg.get("label", def_lbl))
            margin_top = fs + 8 + outline_w if lbl else 0
            final_h = chart_h + margin_top + 4
            _final_w = chart_w + 8

            _margin_top_est = (fs + 8) if lbl else 0
            _max_full_h = 2 * min(cy, canvas_h - cy)
            _max_chart_h = max(20.0, _max_full_h - _margin_top_est - 4)
            if chart_h > _max_chart_h:
                chart_h = max(20.0, _max_chart_h)
                final_h = chart_h + margin_top + 4

            _min_ry = int(math.ceil(final_h / 2.0))
            _max_ry = canvas_h - int(math.ceil(final_h / 2.0))
            _effective_ry = min(_max_ry, max(_min_ry, cy)) if _max_ry >= _min_ry else canvas_h // 2
            _min_rx = int(math.ceil(_final_w / 2.0))
            _max_rx = canvas_w - int(math.ceil(_final_w / 2.0))
            _effective_rx = min(_max_rx, max(_min_rx, cx)) if _max_rx >= _min_rx else canvas_w // 2

            paste_x = int(round(_effective_rx - _final_w / 2.0))
            paste_y = int(round(_effective_ry - final_h / 2.0))

            label_count = int(cfg.get("label_count", 4))
            if auto_ranges and key in auto_ranges:
                custom_min = float(auto_ranges[key][0])
                custom_max = float(auto_ranges[key][1])
            else:
                custom_min = float(cfg["min_val"]) if "min_val" in cfg else None
                custom_max = float(cfg["max_val"]) if "max_val" in cfg else None
            try:
                from src.indicators.helpers import resolve_decimal_places
                dec_places = resolve_decimal_places(cfg, 0, field=key)
            except Exception:
                dec_places = 0

            # Axis geometry of THIS chart: computed by the reference builder itself.  Reading
            # list(_CHART_AXIS_CACHE.values())[-1] returned another chart's axes after any cache hit
            # (process-state dependent geometry, e.g. on the second export of a session).
            from src.indicators.chart_utils import _build_chart_bg
            _axis_out: dict = {}
            _build_chart_bg(
                [100.0, 100.0], int(chart_w), int(chart_h),
                line_color=(255, 0, 0), line_thickness=2, fill_alpha=40,
                fill_color=(255, 0, 0), show_axes=True, grid_color=(68, 68, 68, 60),
                time_labels=["0:00", "0:15", "0:30", "0:45", "1:00"],
                value_labels=None, supersample=1, custom_min_val=custom_min,
                custom_max_val=custom_max, label_count=label_count, label_units=False,
                unit=cfg.get("unit", ""), show_average=False, label_font_size=None,
                font_path=None, show_x_axis_values=True, show_y_axis_values=True,
                axis_font_size=fs, axis_outline=outline_w, decimal_places=dec_places,
                axis_out=_axis_out,
            )
            ax_x1, ax_y1, ax_x2, ax_y2 = _axis_out["rect"]

            desc.x = cx
            desc.y = cy
            desc.width = chart_w
            desc.height = chart_h
            desc.alpha = 1.0
            desc.z_order = 5
            
            desc.style.chart.font_family = _resolve_native_font_family(cfg, layout)
            desc.style.chart.header_font_size = float(max(10, int(fs * 0.70)))
            desc.style.chart.axis_font_size = float(max(8, int(fs * 0.50)))
            desc.style.chart.value_font_size = float(max(12, int(fs * 0.90)))
            desc.style.chart.outline_width = outline_w
            desc.style.chart.label = lbl
            desc.style.chart.unit = str(cfg.get("unit", def_unit))
            if auto_ranges and key in auto_ranges:
                desc.style.chart.min_val = float(auto_ranges[key][0])
                desc.style.chart.max_val = float(auto_ranges[key][1])
            else:
                desc.style.chart.min_val = float(cfg.get("min_val", d_min))
                desc.style.chart.max_val = float(cfg.get("max_val", d_max))
            desc.style.chart.line_color = parse_color_hex(cfg.get("chart_color"), 0xFF383838)
            desc.style.chart.fill_color = parse_color_hex(cfg.get("fill_color"), def_fill)
            desc.style.chart.fill_alpha = float(cfg.get("fill_alpha", 150)) / 255.0
            desc.style.chart.grid_color = parse_color_hex(cfg.get("grid_color"), 0xFF444444)
            desc.style.chart.text_color = parse_color_hex(cfg.get("text_color"), 0xFFFFFFFF)
            desc.style.chart.show_grid = 1 if cfg.get("show_grid", True) else 0
            desc.style.chart.label_count = label_count
            desc.style.chart.telemetry_field = field_id
            
            desc.style.chart.plot_canvas_x1 = float(paste_x + 4 + ax_x1)
            desc.style.chart.plot_canvas_y1 = float(paste_y + margin_top + ax_y1)
            desc.style.chart.plot_canvas_x2 = float(paste_x + 4 + ax_x2)
            desc.style.chart.plot_canvas_y2 = float(paste_y + margin_top + ax_y2)
            desc.style.chart.header_canvas_x = float(paste_x + 4)
            desc.style.chart.header_canvas_y = float(paste_y + 2)
            desc.style.chart.value_canvas_x = float(paste_x + 4 + chart_w)
            desc.style.chart.value_canvas_y = float(paste_y + 2)
            indicators.append(desc)

    # 9. Lean indicator
    if _is_indicator_active(layout, "lean_indicator"):
        cfg_lean = ind_cfg["lean_indicator"]
        desc = ScHIndicatorDesc()
        desc.type = 8  # SC_H_IND_LEAN
        desc.key = b"lean_indicator"
        cx = float(s(cfg_lean.get("x", 94.33), canvas_w))
        cy = float(s(cfg_lean.get("y", 52.54), canvas_h))
        size_px = float(s(cfg_lean.get("size", 5.0), canvas_w))
        desc.x = cx
        desc.y = cy
        desc.width = size_px * 2.0
        desc.height = size_px * 2.4
        desc.alpha = 1.0
        desc.z_order = 12

        fs = max(8, s(cfg_lean.get("font_size", 0.025), min_dim))
        desc.style.lean.font_family = _resolve_native_font_family(cfg_lean, layout)
        desc.style.lean.title_font_size = float(max(4, int(round(float(cfg_lean.get("title_font_scale", 1.0)) * fs))))
        desc.style.lean.value_font_size = float(max(4, int(round(float(cfg_lean.get("value_font_scale", 0.9)) * fs))))
        desc.style.lean.outline_width = outline_w
        raw_title = str(cfg_lean.get("title_text", "")).strip()
        if not raw_title and not ("title_text" in cfg_lean and cfg_lean.get("title_text") == ""):
            raw_title = str(cfg_lean.get("label", "")).strip()
        desc.style.lean.title = (raw_title.upper() if cfg_lean.get("uppercase_title", True) else raw_title) if raw_title else ""
        desc.style.lean.unit = str(cfg_lean.get("unit", "°"))
        desc.style.lean.show_label = 1 if (cfg_lean.get("show_label", True) and raw_title) else 0
        desc.style.lean.decimals = int(cfg_lean.get("decimals", 1))
        desc.style.lean.outline_width = float(max(3.0, outline_w))
        desc.style.lean.show_value = 1 if cfg_lean.get("show_value", True) else 0
        desc.style.lean.max_angle = abs(float(cfg_lean.get("max_angle", 30.0)))
        desc.style.lean.sensitivity = float(cfg_lean.get("sensitivity", 1.0))
        # P10.52B: same rule as src.indicators.lean.lean_visual_angle -- the native shader
        # adds this offset, so pass calibration (added) minus zero_offset (the roll that
        # reads as 0 deg).  zero_offset used to be an alias of calibration (wrong sign).
        from src.indicators.lean import lean_effective_offset
        desc.style.lean.calibration = float(lean_effective_offset(cfg_lean))
        desc.style.lean.invert_axis = 1 if cfg_lean.get("invert_axis", False) else 0
        desc.style.lean.size_px = size_px
        desc.style.lean.text_color = parse_color_hex(cfg_lean.get("text_color"), 0xFFFFFFFF)
        desc.style.lean.telemetry_field = 14
        _apply_ref_lean_style(desc, cfg_lean, layout, canvas_w, canvas_h,
                              resolve_indicator_font_path(cfg_lean.get("font"), global_font_path))
        indicators.append(desc)

    return indicators


def build_map_indicator_desc(layout: dict, canvas_w: int = 3840, canvas_h: int = 2160) -> Optional[ScHIndicatorDesc]:
    ind_cfg = layout.get("indicators", {})
    if not _is_indicator_active(layout, "track_map"):
        return None

    # P10.58E: saved layouts (and the bundled presets) may hold the v1 map geometry (x/y = centre).
    # The Pillow renderer migrates it at runtime to the v2 top-left anchor; without the same step the
    # native map was drawn half its size right and down of the preview. Idempotent for v2 layouts.
    from src.indicators.compositor import _effective_indicator_cfg
    cfg = _effective_indicator_cfg("track_map", ind_cfg["track_map"])
    desc = ScHIndicatorDesc()
    desc.type = 7  # SC_H_IND_MAP
    desc.key = b"track_map"

    rx = float(s(cfg.get("x", 10.31), canvas_w))
    ry = float(s(cfg.get("y", 35.8), canvas_h))
    raw_size = float(s(cfg.get("size", 18.0), canvas_w))

    configured_zoom = int(cfg.get("zoom", 15))
    render_plan = _map_render_plan(canvas_w, int(round(raw_size)), configured_zoom)
    effective_zoom = render_plan["effective_zoom"]

    cx = rx + raw_size * 0.5
    cy = ry + raw_size * 0.5
    desc.x = cx
    desc.y = cy
    desc.width = float(int(round(raw_size)))
    desc.height = float(int(round(raw_size)))
    desc.alpha = 1.0
    desc.z_order = 14

    desc.style.map.canvas_x = cx
    desc.style.map.canvas_y = cy
    desc.style.map.width = float(int(round(raw_size)))
    desc.style.map.height = float(int(round(raw_size)))
    desc.style.map.zoom = effective_zoom
    desc.style.map.rotate_map = 1 if cfg.get("map_orientation", "track_up") == "track_up" else 0
    desc.style.map.alpha = float(cfg.get("opacity", 1.0))
    desc.style.map.corner_radius = float(cfg.get("map_corner_radius", 0.0))
    desc.style.map.border_width = float(cfg.get("map_border_width", 0.0))
    desc.style.map.border_color = parse_color_hex(cfg.get("map_border_color"), 0xFF333333)
    # moving_map.py: track width / marker radius scale with the applied zoom offset,
    # the track is drawn with alpha 220 and the dot outline is (0, 0, 0, 220).
    zoom_scale = 2.0 ** int(render_plan["zoom_offset"])
    desc.style.map.track_width = float(max(1, int(round(int(cfg.get("track_width", 3)) * zoom_scale))))
    track_rgb = parse_color_hex(cfg.get("track_color"), 0xFFFF3C1E)
    track_hex = str(cfg.get("track_color", "#FF3C1E")).lstrip("#")
    desc.style.map.track_color = track_rgb if len(track_hex) == 8 else _with_alpha(track_rgb, 220)
    desc.style.map.marker_radius = float(max(1, int(round(float(cfg.get("marker_size", 7)) * zoom_scale))))
    desc.style.map.marker_color = parse_color_hex(cfg.get("marker_color"), 0xFFFFFFFF)
    desc.style.map.marker_border_color = 0xDC000000
    desc.style.map.border_color = parse_color_hex(cfg.get("border_color"), 0xFFFFFFFF)
    desc.style.map.border_width = float(cfg.get("map_border_width", cfg.get("border_width", 0.0)))
    desc.style.map.corner_radius = float(cfg.get("map_corner_radius", cfg.get("corner_radius", 0.0)))
    map_mkr = str(cfg.get("map_marker_style", cfg.get("marker_style", "dot"))).strip().lower()
    desc.style.map.marker_style = 1 if map_mkr == "directional" else 0

    map_style = str(cfg.get("map_style", "satellite")).strip().lower()
    attr_text = ""
    try:
        from src.map_providers import MapProviderRegistry
        from src.map_attribution import _format_attribution_lines
        raw_attr = MapProviderRegistry.get_attribution(map_style)[0] if hasattr(MapProviderRegistry, 'get_attribution') else ""
        if raw_attr:
            lines = _format_attribution_lines(raw_attr, raw_size, lambda st: len(st) * 8)
            attr_text = "\n".join(lines[:2])
    except Exception as e:
        print(f"[NVIDIA MAP] Attribution lookup error: {e}", flush=True)
    desc.style.map.attribution_text = attr_text
    pitch = cfg.get("pitch")
    try:
        pitch_deg = min(70.0, max(0.0, float(pitch))) if pitch is not None else 0.0
    except (TypeError, ValueError):
        pitch_deg = 0.0
    box = int(round(raw_size))
    if pitch_deg > 0.001 and box > 0:
        from src.indicators.helpers import _get_map_pitch_transforms
        import numpy as np
        cv2_M = _get_map_pitch_transforms(box, box, pitch_deg)[0]
        if cv2_M is not None:
            # cv2.warpPerspective works on pixel indices; D2D samples pixel centres at +0.5.
            t_in = np.array([[1, 0, -0.5], [0, 1, -0.5], [0, 0, 1]], dtype=np.float64)
            t_out = np.array([[1, 0, 0.5], [0, 1, 0.5], [0, 0, 1]], dtype=np.float64)
            hm = t_out @ np.asarray(cv2_M, dtype=np.float64) @ t_in
            hm /= hm[2, 2]
            desc.style.map.has_pitch = 1
            for i, v in enumerate(hm.flatten()):
                desc.style.map.pitch_h[i] = float(v)
    try:
        desc.rotation = float(int(float(cfg.get("rotation", 0) or 0)) % 360)
    except (TypeError, ValueError):
        desc.rotation = 0.0

    return desc



_REF_CHART_KEYS = ("fit_cadence_text", "fit_heart_rate_text")

# Reference-chart geometry capture.  The chart history background is observed by wrapping
# ``chart.get_history_chart_background`` (a module global).  The GUI preview renders the same
# chart keys concurrently on worker threads at its own canvas size (e.g. 279x98 instead of
# 960x366 for 4K); a process-wide capture recorded those calls and the native value text,
# cursor and clip rectangle were then placed from the preview geometry (P10.53D).  The wrapper
# is therefore installed once (reference counted) and records only for the thread that opened
# the capture; every other caller passes straight through.
_REF_CHART_CAPTURE_LOCK = threading.Lock()
_REF_CHART_CAPTURE_TLS = threading.local()
_REF_CHART_CAPTURE_STATE: Dict[str, Any] = {"depth": 0, "orig": None}


def _ref_chart_capture_bg(chart_vals, chart_w, chart_h, **kw):
    res = _REF_CHART_CAPTURE_STATE["orig"](chart_vals, chart_w, chart_h, **kw)
    sink = getattr(_REF_CHART_CAPTURE_TLS, "sink", None)
    if sink is not None:
        import inspect
        caller = inspect.currentframe().f_back
        key = caller.f_locals.get("key") if caller is not None else None
        if key:
            sink[key] = dict(points=list(res[1]), plot_y1=res[2], plot_y2=res[3],
                             calc_thickness=res[4], chart_w=chart_w, chart_h=chart_h,
                             line_clr=caller.f_locals.get("line_clr"))
    return res


class _RefChartCapture:
    """Context manager: collect history-chart geometry rendered by the current thread only."""

    def __init__(self, sink: dict):
        self.sink = sink

    def __enter__(self):
        import src.indicators.chart as chart_mod
        with _REF_CHART_CAPTURE_LOCK:
            if _REF_CHART_CAPTURE_STATE["depth"] == 0:
                _REF_CHART_CAPTURE_STATE["orig"] = chart_mod.get_history_chart_background
                chart_mod.get_history_chart_background = _ref_chart_capture_bg
            _REF_CHART_CAPTURE_STATE["depth"] += 1
        self._prev = getattr(_REF_CHART_CAPTURE_TLS, "sink", None)
        _REF_CHART_CAPTURE_TLS.sink = self.sink
        return self.sink

    def __exit__(self, *exc):
        import src.indicators.chart as chart_mod
        _REF_CHART_CAPTURE_TLS.sink = self._prev
        with _REF_CHART_CAPTURE_LOCK:
            _REF_CHART_CAPTURE_STATE["depth"] -= 1
            if _REF_CHART_CAPTURE_STATE["depth"] == 0:
                chart_mod.get_history_chart_background = _REF_CHART_CAPTURE_STATE["orig"]
                _REF_CHART_CAPTURE_STATE["orig"] = None
        return False


def apply_ref_charts_to_native(dll: ctypes.CDLL, handle: Any, layout: dict, provider: Any,
                               indicators: List[ScHIndicatorDesc],
                               canvas_w: int = 3840, canvas_h: int = 2160) -> int:
    """CPU/Intel reference charts on the native path (chart.py split mode, like AMD).

    Once per export/preview: the static chart layer (axes, grid, filled history,
    header label) is rendered by the reference renderer and uploaded; the cursor
    position of every provider frame is computed with chart.py's time math and
    uploaded as "<key>#cx" / "<key>#cy". Per frame the DLL only draws the static
    bitmap, the cursor and the value text. Must run before sc_h_nvenc_set_indicators.
    """
    set_static = getattr(dll, "sc_h_nvenc_set_chart_static", None)
    set_samples = getattr(dll, "sc_h_nvenc_set_chart_samples", None)
    if provider is None or set_static is None:
        return 0
    descs = {d.key.decode(): d for d in indicators if d.type == 6 and d.key.decode() in _REF_CHART_KEYS}
    if not descs:
        return 0
    from datetime import timedelta, timezone
    from bisect import bisect_right
    import src.indicators.chart as chart_mod
    from src.overlay_renderer import compose_overlay
    from src.indicators.helpers import resolve_indicator_font_path
    from src.indicators.chart import _get_timestamp_gap_limit

    f0 = provider.frame(0)
    chart_data = f0.get("chart_data") or {}
    captured: dict = {}

    font_path = resolve_indicator_font_path(layout.get("global", {}).get("font", "Arial"), "C:/Windows/Fonts/arial.ttf")
    cap: dict = {}
    keys = set(descs)
    # Capture-only split is never composited into a shared HUD replacement rectangle.
    capture_layout = dict(layout)
    capture_layout["indicators"] = {k: dict(v, _chart_capture_split=True) if k in keys else v
                                     for k, v in layout.get("indicators", {}).items()}
    with _RefChartCapture(captured):
        compose_overlay(canvas_w, canvas_h, capture_layout, font_path, gpu_capture_keys=keys, gpu_capture=cap,
                        split_chart_keys=keys, reuse_canvas=False, fast_preview=False, **f0)

    # Provider frame -> target datetime (linear unless the provider maps frames).
    n = int(provider.frames)
    fps = float(provider.fps)
    t0 = f0.get("target_dt")
    linear = t0 is not None and not getattr(provider, "frame_index_map", None)
    if linear:
        for probe in (n // 2, n - 1):
            tp = provider.frame(probe).get("target_dt")
            if tp is None or abs((tp - t0).total_seconds() - probe / fps) > 0.002:
                linear = False
                break
    targets = ([t0 + timedelta(seconds=i / fps) for i in range(n)] if linear
               else [provider.frame(i).get("target_dt") for i in range(n)])

    outline = max(0, int(round(int(layout.get("global", {}).get("text_outline", 3)) * min(canvas_w, canvas_h) / 1000)))
    uploaded = 0
    for key, desc in descs.items():
        c = cap.get(key)
        g = captured.get(key)
        hist = chart_data.get(key)
        if not c or not c.get("split") or not g or hist is None:
            continue
        static = c["static"].convert("RGBA")
        px, py0 = int(c["bbox"][0]), int(c["bbox"][1])
        # Retain text margins in the uploaded static layer. Geometry below uses
        # the unpadded chart origin, so axes/cursor never move with Unit X/Y.
        _pl, _pt, _pr, _pb = c.get("pad", (0, 0, 0, 0))
        px, py0 = px + _pl, py0 + _pt
        chart_w, chart_h = int(g["chart_w"]), int(g["chart_h"])
        if static.width - _pl - _pr != chart_w + 8:
            # The static layer is chart_w + 8 wide (chart.py); any other size means the geometry
            # was not captured from this render.  Keep the legacy native chart instead of
            # placing the value/cursor from foreign geometry.
            print(f"[NVIDIA REF CHARTS] {key}: geometry mismatch (static {static.width}x{static.height} "
                  f"pad={_pl, _pt, _pr, _pb} vs chart {chart_w}x{chart_h}) - legacy native chart kept", flush=True)
            continue
        margin_top = static.height - _pt - _pb - 4 - chart_h
        points = g["points"]
        ts = list(getattr(hist, "timestamps", None) or [])
        vals = list(hist)
        t_start = getattr(hist, "chart_start_dt", None) or (ts[0] if ts else None)
        t_end = getattr(hist, "chart_end_dt", None) or (ts[-1] if ts else None)
        cx_track = [float("nan")] * n
        cy_track = [float("nan")] * n
        if points and ts and t_start is not None and t_end is not None:
            tz = ts[0].tzinfo
            a_start = t_start.replace(tzinfo=None) if tz is None and t_start.tzinfo else (
                t_start.replace(tzinfo=timezone.utc) if tz is not None and t_start.tzinfo is None else t_start)
            a_end = t_end.replace(tzinfo=None) if tz is None and t_end.tzinfo else (
                t_end.replace(tzinfo=timezone.utc) if tz is not None and t_end.tzinfo is None else t_end)
            span = (a_end - a_start).total_seconds()
            gap_limit = _get_timestamp_gap_limit(ts)
            same_len = len(ts) == len(points)
            if same_len and span > 0:
                n0 = max(0.0, min(1.0, (ts[0] - a_start).total_seconds() / span))
                n1 = max(0.0, min(1.0, (ts[-1] - a_start).total_seconds() / span))
                w_span = (points[-1][0] - points[0][0]) / (n1 - n0) if n1 > n0 else 0.0
                x_base = points[0][0] - n0 * w_span
            mapper = getattr(hist, "active_time_mapper", None) if getattr(hist, "skip_pauses", False) else None
            base = getattr(hist, "base_start_dt", None) or ts[0]
            for i, tgt in enumerate(targets):
                if tgt is None or span <= 0:
                    continue
                at = tgt
                if mapper is not None:
                    from src.telemetry_resolver import _map_wall_to_seconds
                    sec = _map_wall_to_seconds(mapper, tgt)
                    if sec is not None:
                        at = base + timedelta(seconds=sec)
                if tz is None and at.tzinfo is not None:
                    at = at.replace(tzinfo=None)
                elif tz is not None and at.tzinfo is None:
                    at = at.replace(tzinfo=timezone.utc)
                pos = max(0.0, min(1.0, (at - a_start).total_seconds() / span))
                if same_len:
                    cursor_x = (x_base + pos * w_span) if w_span else points[0][0]
                    idx = bisect_right(ts, at) - 1
                    if idx < 0:
                        yy = points[0][1]
                    elif idx >= len(points) - 1:
                        yy = points[-1][1]
                    else:
                        dt_span = (ts[idx + 1] - ts[idx]).total_seconds()
                        if (dt_span > 0 and (gap_limit is None or dt_span <= gap_limit)
                                and vals[idx] is not None and vals[idx + 1] is not None):
                            fr = max(0.0, min(1.0, (at - ts[idx]).total_seconds() / dt_span))
                            yy = points[idx][1] + fr * (points[idx + 1][1] - points[idx][1])
                        else:
                            yy = points[idx][1]
                else:
                    cursor_x = points[0][0] + pos * (points[-1][0] - points[0][0])
                    k = max(0, min(len(points) - 1, int(round(pos * (len(points) - 1)))))
                    yy = points[k][1]
                cx_track[i] = px + 4 + cursor_x
                cy_track[i] = py0 + margin_top + yy
        cfg = (layout.get("indicators", {}) or {}).get(key, {})
        unit_meta = (f0.get("extra_indicators") or {}).get(key)
        unit = str(unit_meta[1]) if isinstance(unit_meta, (tuple, list)) and len(unit_meta) > 1 and unit_meta[1] else str(cfg.get("unit", ""))
        tox = int(round(float(cfg.get("text_offset_x", 0.0)) * chart_w))
        toy = int(round(float(cfg.get("text_offset_y", 0.0)) * chart_h))
        value_decimals, value_suffix = _ref_value_format(key, cfg, unit)
        value_right_x = float(px + chart_w + tox)
        # Unit X/Y (Text tab): the DLL draws "<value><suffix>" as one right-aligned string and has
        # no separate unit position.  The unit is constant text, so with an offset it is drawn into
        # the static layer with the reference renderer's own geometry (chart.value_unit_layout) and
        # the DLL draws the bare number where the reference draws it.  Without an offset nothing changes.
        static_x, static_y = px - _pl, py0 - _pt
        unit_dx, unit_dy = chart_mod.chart_unit_offsets(cfg, canvas_w, canvas_h)
        if (unit_dx or unit_dy) and value_suffix.strip():
            from PIL import Image, ImageDraw
            from src.indicators.helpers import load_font
            unit_font = load_font(resolve_indicator_font_path(cfg.get("font"), font_path),
                                  max(8, s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02),
                                           min(canvas_w, canvas_h))))
            sample = f"0{value_suffix}"
            pieces = chart_mod.value_unit_layout(sample, value_suffix.strip(), unit_font, chart_w, tox, toy, unit_dx, unit_dy)
            if len(pieces) == 2:
                (_num, num_x, _num_y), (unit_text, unit_x, unit_y) = pieces
                unit_x, unit_y = unit_x + _pl, unit_y + _pt
                probe = ImageDraw.Draw(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
                # right edge of the number: independent of the digits, the full string is right-aligned
                value_right_x = float(px + num_x + probe.textbbox((0, 0), "0", font=unit_font)[2])
                left, top, right, bottom = probe.textbbox((unit_x, unit_y), unit_text, font=unit_font, stroke_width=outline)
                pad_l, pad_t = max(0, -left), max(0, -top)
                pad_r, pad_b = max(0, right - static.width), max(0, bottom - static.height)
                if pad_l or pad_t or pad_r or pad_b:
                    grown = Image.new("RGBA", (static.width + pad_l + pad_r, static.height + pad_t + pad_b), (0, 0, 0, 0))
                    grown.paste(static, (pad_l, pad_t))
                    static = grown
                    static_x, static_y = px - _pl - pad_l, py0 - _pt - pad_t
                else:
                    static = static.copy()
                tc = chart_mod.parse_hex_color(cfg.get("text_color", "#FFFFFF")) or (255, 255, 255)
                ImageDraw.Draw(static).text((unit_x + pad_l, unit_y + pad_t), unit_text, font=unit_font,
                                            fill=(tc[0], tc[1], tc[2], 255), stroke_width=outline, stroke_fill=(0, 0, 0, 255))
                value_suffix = ""
        data = static.tobytes("raw", "RGBA")
        set_static(handle, key.encode("ascii"), data, static.width, static.height,
                   float(static_x), float(static_y))
        if set_samples is not None:
            for suffix, arr in (("#cx", cx_track), ("#cy", cy_track)):
                set_samples(handle, (key + suffix).encode("ascii"),
                            (ctypes.c_float * n)(*arr), n)
        cs = desc.style.chart
        cs.ref_chart = 1
        cs.plot_top = float(py0 + margin_top + g["plot_y1"])
        cs.plot_bottom = float(py0 + margin_top + g["plot_y2"])
        cs.cursor_w = float(max(2, int(g["calc_thickness"])))
        cs.dot_r = float(max(3, int(g["calc_thickness"]) + 1))
        lc = g.get("line_clr") or (255, 255, 255)
        cs.dot_outline_color = 0xFF000000 | (int(lc[0]) << 16) | (int(lc[1]) << 8) | int(lc[2])
        cs.clip_left, cs.clip_top = float(px + 4), float(py0 + margin_top)
        cs.clip_right, cs.clip_bottom = float(px + 4 + chart_w), float(py0 + margin_top + chart_h)
        cs.value_right_x = value_right_x
        cs.value_top_y = float(py0 + toy)
        cs.value_decimals, cs.value_suffix = value_decimals, value_suffix
        cs.text_stroke = float(outline)
        cs.value_font_size = float(max(8, s(cfg.get("font_size") if "font_size" in cfg else cfg.get("size", 0.02),
                                            min(canvas_w, canvas_h))))
        uploaded += 1
    print(f"[NVIDIA REF CHARTS] uploaded={uploaded}/{len(descs)} linear_time={linear}", flush=True)
    return uploaded


def preload_map_overlay_to_native(dll: ctypes.CDLL, handle: Any, layout: dict,
                                  canvas_w: int = 3840, canvas_h: int = 2160) -> bool:
    """Upload the CPU attribution overlay (map_attribution.map_attribution_overlay).

    The reference composes it after pitch/shape and before opacity, in screen
    space; native draws this exact raster at the map box origin.
    """
    cfg = (layout.get("indicators", {}) or {}).get("track_map") or {}
    if not cfg:
        return False
    try:
        import io
        from src.map_attribution import map_attribution_overlay
        box = int(round(float(s(cfg.get("size", 18.0), canvas_w))))
        overlay = map_attribution_overlay(cfg.get("map_style", "satellite"), (box, box), cfg,
                                          shape_scale=min(canvas_w, canvas_h) / 1080.0)
        if overlay is None:
            return False
        buf = io.BytesIO()
        overlay.save(buf, "PNG")
        data = buf.getvalue()
        c_data = (ctypes.c_char * len(data)).from_buffer_copy(data)
        return bool(dll.sc_h_nvenc_preload_map_tile(handle, -1, 0, 0, c_data, len(data)))
    except Exception as exc:
        print(f"[NVIDIA MAP] attribution overlay unavailable: {exc}", flush=True)
        return False


def preload_prepared_tiles_to_native(dll: ctypes.CDLL, handle: Any, zoom: int, style: str = "satellite") -> int:
    """Preload the project's prepared map tiles into native D3D11 tile textures.

    Esri imagery is session memory only (never in SQLite): upload the tiles
    pinned by the project preparation at this zoom.  Other providers keep the
    TileCache SQLite path.
    """
    from src.map_providers import MapProviderRegistry
    if MapProviderRegistry.resolve_provider_id(style) != "satellite":
        return preload_sqlite_tiles_to_native(dll, handle, zoom, style)
    from src.integrations.esri import esri_client
    with esri_client._lock:
        rows = [(k, v[0]) for k, v in esri_client._tiles.items()
                if k in esri_client._pinned and k[0] == int(zoom)]
    count = 0
    for (z, x, y), data in rows:
        c_data = (ctypes.c_char * len(data)).from_buffer_copy(data)
        if dll.sc_h_nvenc_preload_map_tile(handle, z, x, y, c_data, len(data)):
            count += 1
    print(f"[NVIDIA MAP PREPARED] zoom={zoom} tiles={count}/{len(rows)}", flush=True)
    return count


def preload_sqlite_tiles_to_native(dll: ctypes.CDLL, handle: Any, zoom: int, style: str = "satellite") -> int:
    """Preload map tiles from local sqlite cache into native D3D11 tile textures."""
    try:
        from src.export_paths import load_map_tile_cache_dir
        db_path = load_map_tile_cache_dir() / "tilecache.sqlite"
    except Exception:
        from src.msix_runtime import get_default_map_tile_cache_dir
        db_path = get_default_map_tile_cache_dir() / "tilecache.sqlite"
    if not db_path.exists():
        return 0

    try:
        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()
        cur.execute("SELECT z, x, y, data FROM tiles WHERE z=? AND style=?", (zoom, style))
        rows = cur.fetchall()
        count = 0
        for z, x, y, data in rows:
            c_data = (ctypes.c_char * len(data)).from_buffer_copy(data)
            if dll.sc_h_nvenc_preload_map_tile(handle, z, x, y, c_data, len(data)):
                count += 1
        conn.close()
        return count
    except Exception:
        return 0


def parse_rational_fps(fps_val: Any) -> tuple[int, int]:
    """Parse FPS value (string fraction, float, int, tuple) into exact (fps_num, fps_den).

    Guarantees positive numerator and denominator, precise rational mapping for standard
    NTSC rates (23.976, 29.97, 59.94, 119.88), integer frame rates, and Fraction fallback.
    """
    if fps_val is None:
        return 30000, 1001

    if isinstance(fps_val, (tuple, list)) and len(fps_val) >= 2:
        try:
            num, den = int(fps_val[0]), int(fps_val[1])
            if num > 0 and den > 0:
                return num, den
        except (ValueError, TypeError):
            pass
        return 30000, 1001

    if isinstance(fps_val, str):
        val = fps_val.strip()
        if not val or val in ("0/0", "0"):
            return 30000, 1001
        if "/" in val:
            parts = val.split("/")
            try:
                num, den = int(parts[0]), int(parts[1])
                if num > 0 and den > 0:
                    return num, den
            except ValueError:
                pass
        try:
            fps_float = float(val)
        except ValueError:
            return 30000, 1001
    elif isinstance(fps_val, (int, float)):
        fps_float = float(fps_val)
    else:
        return 30000, 1001

    if fps_float <= 0.0:
        return 30000, 1001

    # Exact checks for standard NTSC rates
    if abs(fps_float - 29.97002997) < 0.005 or abs(fps_float - 29.97) < 0.005:
        return 30000, 1001
    if abs(fps_float - 59.94005994) < 0.005 or abs(fps_float - 59.94) < 0.005:
        return 60000, 1001
    if abs(fps_float - 23.976023976) < 0.005 or abs(fps_float - 23.976) < 0.005:
        return 24000, 1001
    if abs(fps_float - 119.88011988) < 0.01 or abs(fps_float - 119.88) < 0.01:
        return 120000, 1001

    # Integer rates (24, 25, 30, 48, 50, 60, 100, 120, etc.)
    if abs(fps_float - round(fps_float)) < 1e-4:
        return int(round(fps_float)), 1

    frac = Fraction(str(fps_float)).limit_denominator(100100)
    if frac.numerator <= 0 or frac.denominator <= 0:
        return 30000, 1001
    return frac.numerator, frac.denominator


def _probe_clip_audio_stream(ffprobe_exe: str, clip_path: Path | str) -> bool:
    """Check if the given media file contains at least one audio stream."""
    try:
        cmd = [
            ffprobe_exe, "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_name",
            "-of", "json",
            str(clip_path),
        ]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            data = json.loads(out.stdout or "{}")
            return len(data.get("streams", [])) > 0
    except Exception:
        pass
    return False


def _nvidia_audio_concat_entries(
    clips_desc: List[ScHVideoClipDesc],
    video_timeline: Any = None,
    start_frame: int = 0,
    export_frames: int = 0,
    fps_num: int = 30000,
    fps_den: int = 1001,
) -> list[str]:
    """Generate entries for the live FFmpeg audio concat demuxer plan without pre-extraction."""
    entries: list[str] = []
    fps = fps_num / float(fps_den)

    vt_clips = list(getattr(video_timeline, "clips", ()) or ())
    if vt_clips:
        for clip in vt_clips:
            clip_path = clip.path
            entries.append("file '" + str(clip_path).replace("'", "'\\''") + "'\n")
            local_start = float(getattr(clip, "local_start_s", 0.0) or 0.0)
            if local_start > 0.0:
                entries.append(f"inpoint {local_start:.9f}\n")
            local_end = float(getattr(clip, "local_end_s", clip.duration_s))
            source_duration = float(getattr(clip, "source_duration_s", 0.0) or 0.0)
            if source_duration <= 0.0 or local_end < source_duration - 1e-6:
                entries.append(f"outpoint {local_end:.9f}\n")
    else:
        req_end_frame = start_frame + export_frames
        for clip in clips_desc:
            clip_global_start_f = clip.global_start_frame
            clip_global_end_f = clip.global_start_frame + clip.frame_count

            overlap_start_f = max(start_frame, clip_global_start_f)
            overlap_end_f = min(req_end_frame, clip_global_end_f)

            if overlap_start_f < overlap_end_f:
                local_start_s = (overlap_start_f - clip_global_start_f) / fps
                local_end_s = (overlap_end_f - clip_global_start_f) / fps
                entries.append("file '" + str(clip.path).replace("'", "'\\''") + "'\n")
                if local_start_s > 1e-6:
                    entries.append(f"inpoint {local_start_s:.9f}\n")
                if local_end_s < clip.duration_sec - 1e-6:
                    entries.append(f"outpoint {local_end_s:.9f}\n")

    return entries


def _write_nvidia_audio_concat_plan(
    path: str | Path,
    clips_desc: List[ScHVideoClipDesc],
    video_timeline: Any = None,
    start_frame: int = 0,
    export_frames: int = 0,
    fps_num: int = 30000,
    fps_den: int = 1001,
) -> Path:
    """Write tiny text concat plan for FFmpeg -f concat live audio muxing."""
    plan = Path(path)
    with plan.open("w", encoding="utf-8", newline="\n") as concat_file:
        concat_file.writelines(
            _nvidia_audio_concat_entries(
                clips_desc=clips_desc,
                video_timeline=video_timeline,
                start_frame=start_frame,
                export_frames=export_frames,
                fps_num=fps_num,
                fps_den=fps_den,
            )
        )
    return plan


def _rot180_wanted(clips_desc, kwargs, cfg) -> bool:
    """Same decision as the finalization step: explicit 180 or the source's own 180 display matrix."""
    if (kwargs.get("nv_rot180_cuda", False) or kwargs.get("rotation_degrees") == 180
            or kwargs.get("container_rotation") == 180):
        return True
    if len(clips_desc) > 0:
        first = getattr(clips_desc[0], "path", None)
        if first and Path(first).is_file():
            try:
                from src.ffmpeg.displaymatrix import verify_rotation_180_displaymatrix
                return bool(verify_rotation_180_displaymatrix(first, int(cfg.width), int(cfg.height)))
            except Exception:
                return False
    return False


def export_nvidia_native_d3d11(
    *,
    input_files: List[Any],
    output_file: Path | str,
    layout: dict,
    telemetry: Any,
    video_timeline: Optional[Any] = None,
    inline_gpmf_plan: Optional[Any] = None,
    codec: str = "HEVC",
    quality_profile: str = "Quality",
    video_bitrate: str | float = "40M",
    target_fps: float | str | tuple[int, int] | None = None,
    enable_compression_analysis: bool = True,
    compression_csv_path: Optional[Path | str] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    on_render_progress: Optional[Callable[[int, int, float, float, dict], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    active_process_holder: Optional[dict] = None,
    max_frames: Optional[int] = None,
    start_frame: int = 0,
    enable_preview: bool = False,
    preview_width: int = 960,
    preview_height: int = 540,
    preview_fps: float = 2.0,
    on_preview_frame: Optional[Callable[[bytes, int, int, int, int, float], None]] = None,
    gui_runtime_snapshot: Optional[dict[str, Any]] = None,
    export_log_path: Optional[str | Path] = None,
    **kwargs: Any,
) -> bool:
    """Execute complete single-pass NVIDIA Native D3D11/NVENC export."""
    from src.sc_h_env import sc_h_env, sc_h_sync_dll_env
    from src.prepared_hud_frames import HUDNotReady
    if kwargs.get("prepared_hud_provider") is None:
        raise HUDNotReady("NOT READY: NVIDIA wymaga przygotowanego modelu HUD (prepared_hud_provider=None)")
    sc_h_sync_dll_env()
    override = sc_h_env("NVENC_DLL_OVERRIDE")
    active_dll_path = get_native_dll_path()
    active_dll_bytes = active_dll_path.read_bytes() if active_dll_path.exists() else b""
    active_dll_sha = hashlib.sha256(active_dll_bytes).hexdigest()

    if override:
        print("[NVIDIA DLL] override active", flush=True)
        print(f"[NVIDIA DLL] path={active_dll_path}", flush=True)
        print(f"[NVIDIA DLL] sha256={active_dll_sha}", flush=True)
        if sc_h_env("NVENC_STRICT_SHA", "0") == "1":
            EXPECTED_GOOD_SHA = sc_h_env("NVENC_EXPECTED_SHA", "d1a7ebee929aa08e445fc198c0aaf96aa2859ee4c128215566733b37d472bcea") or "d1a7ebee929aa08e445fc198c0aaf96aa2859ee4c128215566733b37d472bcea"
            if active_dll_sha.lower() != EXPECTED_GOOD_SHA.lower():
                print(f"[NVIDIA DLL] FATAL: SHA256 mismatch! Got {active_dll_sha}, expected {EXPECTED_GOOD_SHA}. ABORTING RENDER.", flush=True)
                raise RuntimeError(f"NVIDIA DLL override SHA256 mismatch: {active_dll_sha}")

    if sc_h_env("DUMP_PAYLOAD", "0") == "1":
        try:
            from src.ffmpeg.nvidia_payload_dump import dump_canonical_payload
            dump_data = dump_canonical_payload(
                input_files=input_files,
                output_file=output_file,
                layout=layout,
                telemetry=telemetry,
                video_timeline=video_timeline,
                codec=codec,
                quality_profile=quality_profile,
                video_bitrate=video_bitrate,
                target_fps=target_fps,
                enable_compression_analysis=False,
                compression_csv_path=compression_csv_path,
                max_frames=max_frames,
                start_frame=start_frame,
                enable_preview=enable_preview,
                preview_width=preview_width,
                preview_height=preview_height,
                preview_fps=preview_fps,
                gui_runtime_snapshot=gui_runtime_snapshot,
            )
            dump_target = sc_h_env(
                "PAYLOAD_DUMP_PATH",
                "scratch/nvidia_payload_diff/runtime_export_payload.json",
            ) or "scratch/nvidia_payload_diff/runtime_export_payload.json"
            p_dt = Path(dump_target)
            p_dt.parent.mkdir(parents=True, exist_ok=True)
            p_dt.write_text(json.dumps(dump_data, indent=2), encoding="utf-8")
        except Exception as _dump_exc:
            print(f"[PAYLOAD DUMP WARNING] {_dump_exc!r}", flush=True)

    # 1. Resolve Profile and Bitrate
    p_info = resolve_nvidia_preset(quality_profile, log=True)
    profile_name = resolve_nvidia_profile(codec, quality_profile)
    spec = LOCKED_PROFILES[profile_name]

    # Bitrate parsing
    bitrate_mbps = 40.0
    if isinstance(video_bitrate, (int, float)):
        bitrate_mbps = float(video_bitrate)
    elif isinstance(video_bitrate, str):
        b_str = video_bitrate.strip().upper()
        if b_str.endswith("M"):
            bitrate_mbps = float(b_str[:-1])
        elif b_str.endswith("K"):
            bitrate_mbps = float(b_str[:-1]) / 1000.0
        elif "MBPS" in b_str:
            bitrate_mbps = float(b_str.replace("MBPS", "").strip())
        else:
            try:
                bitrate_mbps = float(b_str)
                if bitrate_mbps > 10000:
                    bitrate_mbps /= 1_000_000.0
            except ValueError:
                bitrate_mbps = 40.0

    output_final_path = Path(output_file).resolve()
    # Every attempt writes its own work file; partials of earlier attempts are kept and never block.
    from src.ffmpeg.attempt_output import log_prior_partials, new_attempt_path, orient_partial
    output_tmp_path = Path(new_attempt_path(output_final_path, ".tmp.mp4"))
    log_prior_partials(output_final_path)
    print(f"[NVIDIA NATIVE] attempt work file: {output_tmp_path.name}", flush=True)

    # A finished MP4 is replaced only after the new one is verified (promotion below); the GUI/queue
    # already asked for confirmation or chose a unique name before this point.

    # 2. Build Video Sequence Descriptors and Resolve FPS
    from src.video_helpers import ffprobe_stream_info, find_executable
    ffprobe_exe = find_executable("ffprobe") or "ffprobe"

    resolved_target_fps_num: Optional[int] = None
    resolved_target_fps_den: Optional[int] = None
    if target_fps is not None:
        resolved_target_fps_num, resolved_target_fps_den = parse_rational_fps(target_fps)

    probed_clips_info = []
    for file_item in input_files:
        p = Path(getattr(file_item, "path", file_item)).resolve()
        nb_frames = getattr(file_item, "frame_count", 0) or 0
        dur_s = float(getattr(file_item, "duration_sec", 0.0) or getattr(file_item, "duration", 0.0) or 0.0)

        info = ffprobe_stream_info(ffprobe_exe, p)
        streams = info.get("streams", [])
        v_stream = streams[0] if streams else {}

        src_r_rate = v_stream.get("r_frame_rate") or v_stream.get("avg_frame_rate")
        clip_fps_num, clip_fps_den = parse_rational_fps(src_r_rate)
        clip_fps = clip_fps_num / float(clip_fps_den)

        if nb_frames <= 0:
            nb_frames = int(v_stream.get("nb_frames", 0) or 0)
        if dur_s <= 0:
            dur_s = float(v_stream.get("duration", 0.0) or info.get("format", {}).get("duration", 0.0) or 0.0)
        if nb_frames <= 0 and dur_s > 0:
            nb_frames = int(round(dur_s * clip_fps))

        probed_clips_info.append({
            "path": p,
            "nb_frames": nb_frames,
            "dur_s": dur_s,
            "clip_fps_num": clip_fps_num,
            "clip_fps_den": clip_fps_den,
            "clip_fps": clip_fps,
        })

    if resolved_target_fps_num is None or resolved_target_fps_den is None:
        if probed_clips_info:
            resolved_target_fps_num = probed_clips_info[0]["clip_fps_num"]
            resolved_target_fps_den = probed_clips_info[0]["clip_fps_den"]
        else:
            resolved_target_fps_num = 30000
            resolved_target_fps_den = 1001

    target_fps_num = resolved_target_fps_num
    target_fps_den = resolved_target_fps_den
    effective_target_fps = target_fps_num / float(target_fps_den)

    # Validate against mixed frame rates: native C++ D3D11 decoder reads 1:1 frames without temporal resampler
    for c_info in probed_clips_info:
        clip_fps = c_info["clip_fps"]
        if abs(clip_fps - effective_target_fps) > 0.05:
            raise RuntimeError(
                f"NVIDIA Native D3D11 nie obsługuje jeszcze resamplingu klatek pomiędzy różnymi wartościami FPS "
                f"(klip '{c_info['path'].name}': źródło {clip_fps:.3f} FPS [{c_info['clip_fps_num']}/{c_info['clip_fps_den']}], "
                f"docelowo {effective_target_fps:.3f} FPS [{target_fps_num}/{target_fps_den}]). "
                f"Użyj materiałów o zgodnym klatkażu."
            )

    # P10.54L2: colour plan (source signal -> decode/output depth, VUI, LIVE MUX tags) of EVERY clip, decided
    # before any process starts. Unsupported combinations (HLG -> 8-bit SDR without tone mapping, PQ, unknown
    # signalling, a DLL without the colour ABI) raise NvidiaColorUnsupported here - never a silent relabel.
    from src.ffmpeg.nvidia_color import (
        NvidiaColorUnsupported, describe_info, dll_display_name, plan_nvidia_native_color, probe_clips,
        verify_applied,
    )
    from src.ffmpeg.nvidia_config import (
        NV_STREAM_MODE_NUT,
        ScHColorConfig,
        ScHNvStreamConfig,
        native_color_caps,
        query_native_color_info,
        resolve_native_stream_transport,
    )
    _color_dll = load_native_pipeline()
    use_nut_stream, stream_caps = resolve_native_stream_transport(_color_dll, active_dll_path, spec)
    color_caps = native_color_caps(_color_dll)
    color_plan = plan_nvidia_native_color(
        codec, probe_clips([c["path"] for c in probed_clips_info], ffprobe_exe), color_caps,
        dll_display_name(_color_dll))
    _color_msg = (
        f"[NVIDIA COLOR] plan={color_plan.label} explicit={int(color_plan.explicit)} source={color_plan.source_kind} "
        f"tags={'/'.join(color_plan.tags)} vui={'/'.join(map(str, color_plan.vui))} dll_color_caps=0x{color_caps:02X} "
        f"stream={'nut' if use_nut_stream else 'raw_setts'} stream_caps=0x{stream_caps:02X} "
        f"dll={dll_display_name(_color_dll)}"
    )
    print(_color_msg, flush=True)
    if export_log_path:
        from src.export_log import append_export_log
        append_export_log(export_log_path, _color_msg)

    # Frame-index contract (src/ffmpeg/nvidia_cut_plan.py): the DLL decodes the UNCUT source
    # clips; a cut export is a list of contiguous source segments. ``video_timeline`` of a cut
    # export is the timeline left after the cuts (its clips are retained fragments), so it must
    # not size the source clips - that made the DLL either decode the head of the file instead
    # of the retained fragment, or demand HUD states for the whole uncut film.
    provider = kwargs.get("prepared_hud_provider")
    from src.ffmpeg.nvidia_cut_plan import (
        build_state_table, decoder_index_map, plan_audio_segments, plan_native_export, provider_index_map,
        provider_source_frames,
    )
    cut_index_map = provider_index_map(provider)
    source_timeline = kwargs.get("source_video_timeline") if cut_index_map is not None else video_timeline

    # Synchronize per-clip frame counts with canonical VideoTimeline when available
    # so that export_frames matches PreparedHUDFrameProvider 1:1 (eliminating format.duration vs stream.duration drift).
    if source_timeline is not None and getattr(source_timeline, "clip_count", 0) == len(probed_clips_info):
        try:
            tl_counts = source_timeline.output_frame_counts(effective_target_fps)
            if len(tl_counts) == len(probed_clips_info) and sum(tl_counts) > 0:
                for idx, c_info in enumerate(probed_clips_info):
                    tl_f = int(tl_counts[idx])
                    if tl_f > 0:
                        c_info["nb_frames"] = tl_f
                        c_info["dur_s"] = tl_f / effective_target_fps
        except Exception as _tl_exc:
            print(f"[NVIDIA NATIVE] timeline frame count sync warning: {_tl_exc}", flush=True)

    # Frames of the uncut prepared HUD model: the provider itself, or the model a cut view points into.
    hud_source_frames = (provider_source_frames(provider) if cut_index_map is not None
                         else int(getattr(provider, "frames", 0) or 0))
    if (
        provider is not None
        and hud_source_frames
        and len(probed_clips_info) == 1
        and abs(probed_clips_info[0]["nb_frames"] - hud_source_frames) <= 2
    ):
        probed_clips_info[0]["nb_frames"] = hud_source_frames
        probed_clips_info[0]["dur_s"] = hud_source_frames / effective_target_fps

    # The DLL (Media Foundation) also decodes frames an MP4 edit list hides: address it on that axis.
    hidden_leads = [int(getattr(c, "hidden_lead_frames", 0) or 0) for c in getattr(source_timeline, "clips", ()) or ()]
    # It reads every clip to the end of its data before it opens the next one, hidden endings included.
    from src.mp4_edit_list import hidden_tail_frames
    hidden_tails = [hidden_tail_frames(c["path"]) for c in probed_clips_info[:-1]] + [0]
    if (any(hidden_leads) or any(hidden_tails)) and len(hidden_leads) == len(probed_clips_info):
        cut_index_map = decoder_index_map(cut_index_map, [c["nb_frames"] for c in probed_clips_info], hidden_leads, hidden_tails)
        hud_source_frames += sum(hidden_leads) + sum(hidden_tails) if hud_source_frames else 0
        for c_info, hidden in zip(probed_clips_info, map(sum, zip(hidden_leads, hidden_tails))):
            c_info["nb_frames"] += hidden
            c_info["dur_s"] += hidden / effective_target_fps
    else:
        hidden_leads = None

    clips_desc: List[ScHVideoClipDesc] = []
    global_frame_cursor = 0
    global_time_cursor = 0.0

    for c_info in probed_clips_info:
        p = c_info["path"]
        nb_frames = c_info["nb_frames"]
        dur_s = c_info["dur_s"]
        clip_num = c_info["clip_fps_num"]
        clip_den = c_info["clip_fps_den"]

        clip_desc = ScHVideoClipDesc(
            path=str(p),
            frame_count=nb_frames,
            duration_sec=dur_s if dur_s > 0 else (nb_frames * clip_den / float(clip_num)),
            fps_num=clip_num,
            fps_den=clip_den,
            global_start_frame=global_frame_cursor,
            global_start_time=global_time_cursor,
        )
        clips_desc.append(clip_desc)
        global_frame_cursor += nb_frames
        global_time_cursor += clip_desc.duration_sec

    total_timeline_frames = global_frame_cursor
    if cut_index_map is not None and hud_source_frames and hud_source_frames != total_timeline_frames:
        from src.prepared_hud_frames import HUDFrameRangeMismatch
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: mapa klatek po wycięciach odnosi się do modelu HUD o {hud_source_frames} klatkach, "
            f"a dekodowane źródło ma {total_timeline_frames} klatek "
            f"({len(clips_desc)} klip(ów): {[int(c.frame_count) for c in clips_desc]})")
    # start_frame / max_frames are OUTPUT frames (the exported MP4); the plan maps them to source segments.
    export_plan = plan_native_export(
        provider_frames=int(getattr(provider, "frames", 0) or 0),
        source_frames=total_timeline_frames,
        index_map=cut_index_map,
        start_frame=int(start_frame),
        max_frames=max_frames,
    )
    export_frames = export_plan.export_frames

    # 3. Setup Telemetry States & Indicators
    from src.render_progress import HudPrepProgressTracker

    prep_tracker = HudPrepProgressTracker(
        phases=[
            ("indicators", "Wskaźniki i layout", 0.01),
            ("telemetry_states", "Telemetria klatek", 0.97),
            ("native_setup", "Zasoby GPU i mapa", 0.02),
        ],
        callback=on_render_progress,
        backend_name="NVIDIA_NATIVE_D3D11",
    )

    prep_tracker.start_phase("indicators", items_total=len(layout.get("indicators", {})) or 1)
    from src.prepared_hud_frames import HUDNotReady
    if provider is None or abs(provider.fps - effective_target_fps) > .001:
        raise HUDNotReady(
            f"NOT READY: NVIDIA wymaga przygotowanego modelu HUD "
            f"(provider={provider}, provider_fps={getattr(provider, 'fps', None)}, target_fps={effective_target_fps:.4f})"
        )
    auto_ranges = provider.cache.static.auto_ranges

    # One availability rule for direct and queued exports: a queued job's layout snapshot has no
    # runtime _indicator_availability, so without this every enabled indicator - also those whose
    # source does not exist in the project (availability Case A) - was handed to the DLL and drawn
    # as an empty '--' widget, unlike the direct GUI export of the same project.
    from src.indicators.availability import resolve_export_indicator_availability
    _avail_flags, _avail_source = resolve_export_indicator_availability(layout, telemetry=telemetry, provider=provider)
    if _avail_flags is not None and "_indicator_availability" not in layout:
        layout = dict(layout, _indicator_availability=_avail_flags)
    _model_flags = getattr(provider.cache.static, "indicator_availability", None) or {}
    _enabled_keys = [k for k, c in (layout.get("indicators") or {}).items() if isinstance(c, dict) and c.get("enabled", True)]
    _avail_msg = (
        f"[HUD AVAILABILITY] source={_avail_source} "
        f"unavailable={sorted(k for k in _enabled_keys if _avail_flags is not None and _avail_flags.get(k, True) is False)} "
        f"prepared_model_disagrees={sorted(k for k in _enabled_keys if _avail_flags is not None and k in _model_flags and bool(_model_flags[k]) != _avail_flags.get(k, True))}"
    )
    print(_avail_msg, flush=True)
    if export_log_path:
        from src.export_log import append_export_log
        append_export_log(export_log_path, _avail_msg)

    indicators_list = build_canonical_indicators(layout, auto_ranges)
    map_desc = build_map_indicator_desc(layout)
    if map_desc:
        indicators_list.append(map_desc)
    prep_tracker.complete_phase("indicators")

    from src.prepared_native_hud import (
        apply_time_display_override_to_native_states,
        native_states,
        native_states_ready,
        prepare_native_states,
    )
    required_records = export_plan.out_start + export_frames  # provider records the export reads
    is_ready_ns, ns_reason = native_states_ready(provider, required_frames=required_records)
    if not is_ready_ns and required_records <= int(getattr(provider, "frames", 0) or 0):
        # Recover missing/cleaned-up nvidia_states.bin from intact provider in-place if needed
        print(f"[NVIDIA HUD READY] regenerating native_states.bin ({ns_reason})...", flush=True)
        prepare_native_states(provider)
    # The DLL frame loop reads m_telemetry_table[start_frame + i] (SOURCE frame index), so the table
    # must begin at source frame 0. Uploading only [start_frame, start_frame + export_frames) made every
    # frame of a start_frame > 0 export fall back to table.back() (the last state).
    if export_plan.cut:
        # ``states``: the exported OUTPUT records in output order; ``dll_states``: the same records
        # placed at the SOURCE frame the DLL decodes them with (table[map[o]] = states[o]).
        states = native_states(provider, export_plan.out_start, export_frames)
        apply_time_display_override_to_native_states(states, layout, provider)
        dll_states = build_state_table(export_plan, states, ScHFrameState)
    else:
        states = native_states(provider, 0, required_records)
        apply_time_display_override_to_native_states(states, layout, provider)
        dll_states = states
    hud_ready_msg = (
        f"[NVIDIA HUD READY] provider_frames={provider.frames} start_frame={start_frame} "
        f"export_frames={export_frames} fps={provider.fps:.3f} path={getattr(provider, 'native_states_path', None)} "
        f"| frame plan: {export_plan.describe()} table_rows={len(dll_states)}"
    )
    print(hud_ready_msg, flush=True)
    if export_log_path:
        from src.export_log import append_export_log
        append_export_log(export_log_path, hud_ready_msg)
    prep_tracker.start_phase("telemetry_states", items_total=export_frames)
    prep_tracker.complete_phase("telemetry_states")

    # Chart historical series: prefer precomputed activity series from provider static cache
    chart_samples_dict = {}
    static_cache = getattr(getattr(provider, "cache", None), "static", None)
    cached_charts = getattr(static_cache, "chart_data", None) or {}
    for k, v in cached_charts.items():
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            chart_samples_dict[k] = [float(x) for x in v]

    # Ensure canonical key aliases
    if "fit_cadence_text" in chart_samples_dict and "cadence" not in chart_samples_dict:
        chart_samples_dict["cadence"] = chart_samples_dict["fit_cadence_text"]
    if "cadence" in chart_samples_dict and "fit_cadence_text" not in chart_samples_dict:
        chart_samples_dict["fit_cadence_text"] = chart_samples_dict["cadence"]

    if "fit_heart_rate_text" in chart_samples_dict and "heart_rate" not in chart_samples_dict:
        chart_samples_dict["heart_rate"] = chart_samples_dict["fit_heart_rate_text"]
    if "heart_rate" in chart_samples_dict and "fit_heart_rate_text" not in chart_samples_dict:
        chart_samples_dict["fit_heart_rate_text"] = chart_samples_dict["heart_rate"]

    chart_step = max(1, int(round(effective_target_fps)))
    if "cadence" not in chart_samples_dict or not chart_samples_dict["cadence"]:
        cad_samples = [st.cadence_rpm for st in states[::chart_step]]
        chart_samples_dict["cadence"] = cad_samples
        chart_samples_dict["fit_cadence_text"] = cad_samples
    if "heart_rate" not in chart_samples_dict or not chart_samples_dict["heart_rate"]:
        hr_samples = [st.heart_rate_bpm for st in states[::chart_step]]
        chart_samples_dict["heart_rate"] = hr_samples
        chart_samples_dict["fit_heart_rate_text"] = hr_samples

    if sc_h_env("PAYLOAD_BISECT_MODE") in ("exact_good330", "clean_child_exact_good330"):
        cad_samples = [st.cadence_rpm for st in states[::chart_step]]
        hr_samples = [st.heart_rate_bpm for st in states[::chart_step]]
        chart_samples_dict["cadence"] = cad_samples
        chart_samples_dict["heart_rate"] = hr_samples
        chart_samples_dict["fit_cadence_text"] = cad_samples
        chart_samples_dict["fit_heart_rate_text"] = hr_samples
    route_points = provider.cache.static.gps_track or []

    if sc_h_env("PAYLOAD_BISECT_MODE") in ("exact_good330", "clean_child_exact_good330"):
        actual_state_count = len(states)
        actual_cadence_count = len(chart_samples_dict["cadence"])
        actual_hr_count = len(chart_samples_dict["heart_rate"])
        actual_export_frames = export_frames

        print(f"[EXACT GOOD330 CHECK] requested frame count = {max_frames}", flush=True)
        print(f"[EXACT GOOD330 CHECK] actual telemetry state count = {actual_state_count}", flush=True)
        print(f"[EXACT GOOD330 CHECK] actual chart sample count = {actual_cadence_count}", flush=True)
        print(f"[EXACT GOOD330 CHECK] actual native start_export frame count = {actual_export_frames}", flush=True)

        if (
            max_frames != 330
            or actual_state_count != 330
            or actual_cadence_count != 11
            or actual_hr_count != 11
            or actual_export_frames != 330
        ):
            print("[EXACT GOOD330 CHECK] FATAL: EXACT GOOD330 PAYLOAD NOT ACHIEVED! STOPPING RENDER.", flush=True)
            raise RuntimeError("EXACT GOOD330 PAYLOAD NOT ACHIEVED")
        else:
            print("[EXACT GOOD330 CHECK] VERIFIED: All counts match EXACT GOOD330 specification!", flush=True)

    # 4. Resolve Live Audio Inputs directly from original source MP4(s)
    from src.ffmpeg.live_av_mux import (
        AudioSegment,
        audio_segments_from_timeline,
        build_live_audio_inputs,
        raw_video_timestamp_args,
    )

    audio_concat_path: Optional[Path] = None
    vt_clips = list(getattr(video_timeline, "clips", ()) or ())
    if export_plan.cut or len(clips_desc) > 1:
        # Same frame plan as the video: exactly the exported source frames, per source clip.
        audio_segments = plan_audio_segments(export_plan, clips_desc, target_fps_num / float(target_fps_den), hidden_leads)
    elif vt_clips:
        audio_segments = audio_segments_from_timeline(video_timeline)
    else:
        audio_fps = target_fps_num / float(target_fps_den)
        req_end_frame = start_frame + export_frames
        audio_segments = []
        for clip in clips_desc:
            overlap_start_f = max(start_frame, clip.global_start_frame)
            overlap_end_f = min(req_end_frame, clip.global_start_frame + clip.frame_count)
            if overlap_start_f >= overlap_end_f:
                continue
            local_start_s = (overlap_start_f - clip.global_start_frame) / audio_fps
            local_end_s = (overlap_end_f - clip.global_start_frame) / audio_fps
            audio_segments.append(
                AudioSegment(
                    path=str(clip.path),
                    start_s=local_start_s,
                    duration_s=(
                        None if local_end_s >= clip.duration_sec - 1e-6
                        else local_end_s - local_start_s
                    ),
                )
            )
    live_audio = build_live_audio_inputs(
        audio_segments,
        first_input_index=1,
        has_audio=lambda path: _probe_clip_audio_stream(ffprobe_exe, path),
    )
    has_audio = live_audio.has_audio

    # 5. Video Pipe & Live FFmpeg MP4 Muxer
    prep_tracker.start_phase("native_setup", items_total=1)
    import msvcrt
    MAX_VIDEO_BACKLOG_BYTES = 16 * 1024 * 1024
    h_read_v = wintypes.HANDLE()
    h_write_v = wintypes.HANDLE()
    res_p = kernel32.CreatePipe(ctypes.byref(h_read_v), ctypes.byref(h_write_v), None, MAX_VIDEO_BACKLOG_BYTES)
    if not res_p:
        raise RuntimeError(f"CreatePipe failed with error {kernel32.GetLastError()}")

    kernel32.SetHandleInformation(h_read_v, 0x00000001, 1)
    kernel32.SetHandleInformation(h_write_v, 0x00000001, 0)
    fd_read_v = msvcrt.open_osfhandle(h_read_v.value, os.O_RDONLY)

    v_fmt = "nut" if use_nut_stream else spec["ffmpeg_fmt"]
    v_tag = spec["vtag"]
    duration_s = export_frames * target_fps_den / float(target_fps_num)

    from src.ffmpeg.gpmf_export import inline_gpmf_mux_args
    from src.runtime_paths import get_nvidia_ffmpeg_exe

    # The shipped FFmpeg (runtime/nvidia/ffmpeg if present, else runtime/common/ffmpeg - the binary the
    # NVIDIA Native exports were validated with). A bare "ffmpeg" depended on PATH: on a clean Windows 11
    # without FFmpeg installed the live mux could not start (ENOENT, P10.48 isolated package smoke test).
    mux_ffmpeg = str(get_nvidia_ffmpeg_exe())
    video_ts_args = raw_video_timestamp_args(mux_ffmpeg, v_fmt, target_fps_num, target_fps_den)
    video_input_args = ["-f", "nut"] if use_nut_stream else [
        "-f", v_fmt, "-r", f"{target_fps_num}/{target_fps_den}",
        *video_ts_args,
    ]
    print(
        f"[NVIDIA LIVE MUX] audio={live_audio.mode} segments={len(audio_segments)} "
        f"video_ts={'nut' if use_nut_stream else ('setts' if video_ts_args else 'none')}",
        flush=True,
    )
    if has_audio:
        gpmf_inputs, gpmf_maps = inline_gpmf_mux_args(inline_gpmf_plan, 1 + live_audio.input_count)
        cmd_mux = [
            mux_ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
            *video_input_args,
            "-i", "-",
            *live_audio.input_args,
            *gpmf_inputs,
            "-map", "0:v",
            *live_audio.map_args,
            *gpmf_maps,
            "-t", f"{duration_s:.6f}",
            "-c:v", "copy",
            *live_audio.codec_args,
            *color_plan.mux_color_args(),
            "-tag:v", v_tag,
            "-f", "mp4",
            "-progress", "pipe:1",
            str(output_tmp_path),
        ]
    else:
        gpmf_inputs, gpmf_maps = inline_gpmf_mux_args(inline_gpmf_plan, 1)
        cmd_mux = [
            mux_ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
            *video_input_args,
            "-i", "-",
            *gpmf_inputs,
            "-map", "0:v",
            *gpmf_maps,
            "-t", f"{duration_s:.6f}",
            "-c:v", "copy",
            "-an",
            *color_plan.mux_color_args(),
            "-tag:v", v_tag,
            "-f", "mp4",
            "-progress", "pipe:1",
            str(output_tmp_path),
        ]

    proc_mux = subprocess.Popen(
        cmd_mux,
        stdin=fd_read_v,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    os.close(fd_read_v)
    c_output_arg = f"HANDLE:{int(h_write_v.value)}"

    mux_stderr_lines = deque(maxlen=100)

    def progress_worker():
        try:
            for _ in proc_mux.stdout:
                pass
        except Exception:
            pass

    def stderr_worker():
        try:
            for line in proc_mux.stderr:
                l_str = line.decode(errors="ignore").strip()
                if l_str:
                    mux_stderr_lines.append(l_str)
        except Exception:
            pass

    t_prog = threading.Thread(target=progress_worker, daemon=True)
    t_prog.start()
    t_err = threading.Thread(target=stderr_worker, daemon=True)
    t_err.start()

    if active_process_holder is not None:
        active_process_holder["process"] = proc_mux
    try:
        RenderProcessRegistry.get_instance().register_child(proc_mux.pid)
    except Exception:
        pass


    # 6. Load Native Pipeline & Configure
    dll = load_native_pipeline()
    handle = dll.sc_h_nvenc_create()
    if not handle:
        proc_mux.kill()
        raise RuntimeError("sc_h_nvenc_create failed")

    target_bps = int(bitrate_mbps * 1_000_000)
    max_bps = int(target_bps * 1.25)
    vbv_bits = target_bps

    enc_cfg = ScHEncoderConfig(
        codec=spec["codec"],
        quality_mode=spec["quality_mode"],
        bit_depth=color_plan.output_bits,   # P10.54L2: 8 (NV12 / HEVC Main) or 10 (P010 / Main10, AV1 10-bit)
        bitrate_bps=target_bps,
        max_bitrate_bps=max_bps,
        vbv_size_bits=vbv_bits,
        gop_length=250,
        b_frames=0,
        multipass=0,
        enable_lookahead=0,
        lookahead_depth=0,
        enable_aq=0,
        aq_strength=0,
        enable_temporal_aq=0,
        enable_compression_analysis=1 if enable_compression_analysis else 0,
        compression_csv_path=str(compression_csv_path or ""),
    )

    cfg = ScHNvencConfig(
        width=3840,
        height=2160,
        fps_num=target_fps_num,
        fps_den=target_fps_den,
        ring_size=0,
        bit_depth=color_plan.output_bits,
        preset_p1_to_p7=p_info["preset_num"],
        tuning_info=1,
        async_nvenc=1,
        enable_debug_layer=0,
        encoder_config=enc_cfg,
    )

    # The DLL sizes the AV1 and HEVC P7 (UHQ, P10.56J) rings and logs the effective setting at NVENC initialization.
    ring_snapshot = int(cfg.ring_size) if cfg.ring_size > 0 else (
        None if spec["ffmpeg_fmt"] == "obu" or int(cfg.preset_p1_to_p7) >= 7 else 8)

    # Production-GUI provenance snapshot.  This is intentionally opt-in at
    # the GUI dispatch boundary, so direct Python/harness calls cannot produce
    # evidence that looks like a real Render-button export.
    if gui_runtime_snapshot and gui_runtime_snapshot.get("origin") in (
        "SportCamHUD GUI Render button",
        "TeleM GUI Render button",
    ):
        def _sha256(path_value: Any) -> Optional[str]:
            if not path_value:
                return None
            path = Path(path_value).resolve()
            if not path.is_file():
                return None
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            return digest.hexdigest().upper()

        dll_path = Path(getattr(dll, "_name", get_native_dll_path())).resolve()
        layout_path_value = gui_runtime_snapshot.get("layout_path")
        fit_path_value = gui_runtime_snapshot.get("fit_path")
        indicator_keys = [
            bytes(desc.key).split(b"\0", 1)[0].decode("utf-8", errors="replace")
            for desc in indicators_list
        ]
        snapshot = {
            "timestamp": datetime.now().astimezone().isoformat(),
            "origin": gui_runtime_snapshot.get("origin"),
            "gui_process_id": os.getpid(),
            "gui_thread": threading.current_thread().name,
            "render_generation_id": gui_runtime_snapshot.get("render_generation_id"),
            "absolute_dll_path": str(dll_path),
            "dll_sha256": _sha256(dll_path),
            "backend": NvidiaBackend.NVIDIA_NATIVE_D3D11.value,
            "codec": codec,
            "codec_id": int(enc_cfg.codec),
            "quality_mode": quality_profile,
            "quality_mode_id": int(enc_cfg.quality_mode),
            "resolved_nvidia_profile": profile_name,
            "bitrate_input": str(video_bitrate),
            "bitrate_bps": int(enc_cfg.bitrate_bps),
            "ring_size": ring_snapshot,
            "ring_size_requested_in_config": int(cfg.ring_size),
            "layout_absolute_path": str(Path(layout_path_value).resolve()) if layout_path_value else None,
            "layout_sha256": _sha256(layout_path_value),
            "in_memory_layout_sha256": hashlib.sha256(
                json.dumps(layout, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
            ).hexdigest().upper(),
            "active_indicator_count": len(indicators_list),
            "active_indicator_keys": indicator_keys,
            "source_video_paths": [str(Path(clip.path).resolve()) for clip in clips_desc],
            "fit_path": str(Path(fit_path_value).resolve()) if fit_path_value else None,
            "fit_sha256": _sha256(fit_path_value),
            "preview_enabled": bool(enable_preview),
            "preview_width": int(preview_width) if enable_preview else 0,
            "preview_height": int(preview_height) if enable_preview else 0,
            "preview_fps": float(preview_fps) if enable_preview else 0.0,
            "compression_analysis_enabled": bool(enable_compression_analysis),
            "native_exporter_function": (
                "src.ffmpeg.nvidia_native_exporter.export_nvidia_native_d3d11"
            ),
            "output_absolute_path": str(output_final_path),
            "start_frame": int(start_frame),
            "requested_max_frames": max_frames,
            "resolved_export_frames": int(export_frames),
            "native_config": {
                "width": int(cfg.width),
                "height": int(cfg.height),
                "fps_num": int(cfg.fps_num),
                "fps_den": int(cfg.fps_den),
                "target_fps": float(effective_target_fps),
                "ring_size_requested": int(cfg.ring_size),
                "ring_size_effective_native_minimum": ring_snapshot,
                "bit_depth": int(cfg.bit_depth),
                "preset_p1_to_p7": int(cfg.preset_p1_to_p7),
                "tuning_info": int(cfg.tuning_info),
                "async_nvenc": int(cfg.async_nvenc),
                "enable_debug_layer": int(cfg.enable_debug_layer),
                "encoder_config": {
                    "codec": int(enc_cfg.codec),
                    "quality_mode": int(enc_cfg.quality_mode),
                    "bit_depth": int(enc_cfg.bit_depth),
                    "bitrate_bps": int(enc_cfg.bitrate_bps),
                    "max_bitrate_bps": int(enc_cfg.max_bitrate_bps),
                    "vbv_size_bits": int(enc_cfg.vbv_size_bits),
                    "gop_length": int(enc_cfg.gop_length),
                    "b_frames": int(enc_cfg.b_frames),
                    "multipass": int(enc_cfg.multipass),
                    "enable_lookahead": int(enc_cfg.enable_lookahead),
                    "lookahead_depth": int(enc_cfg.lookahead_depth),
                    "enable_aq": int(enc_cfg.enable_aq),
                    "aq_strength": int(enc_cfg.aq_strength),
                    "enable_temporal_aq": int(enc_cfg.enable_temporal_aq),
                    "enable_compression_analysis": int(enc_cfg.enable_compression_analysis),
                    "compression_csv_path": str(enc_cfg.compression_csv_path),
                },
            },
            "gui_options": gui_runtime_snapshot.get("gui_options", {}),
        }
        snapshot_path = Path(__file__).resolve().parents[2] / "scratch" / "gui_nvidia_runtime_snapshot.json"
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = snapshot_path.with_suffix(".json.tmp")
        temp_path.write_text(
            json.dumps(snapshot, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        temp_path.replace(snapshot_path)
        print(f"[GUI NVIDIA RUNTIME SNAPSHOT] {snapshot_path}", flush=True)

    from src.ffmpeg.displaymatrix import verify_rotation_180_displaymatrix
    should_rot180 = (
        kwargs.get("nv_rot180_cuda", False)
        or kwargs.get("rotation_degrees") == 180
        or kwargs.get("container_rotation") == 180
    )
    if not should_rot180 and len(clips_desc) > 0:
        first_clip_path = getattr(clips_desc[0], "path", None)
        if first_clip_path and Path(first_clip_path).is_file():
            try:
                should_rot180 = verify_rotation_180_displaymatrix(first_clip_path, int(cfg.width), int(cfg.height))
            except Exception:
                should_rot180 = False

    if hasattr(dll, "sc_h_nvenc_set_hud_rotation"):
        dll.sc_h_nvenc_set_hud_rotation(handle, 1 if should_rot180 else 0)
        print(f"[NVIDIA NATIVE] Set HUD rotation 180: {bool(should_rot180)}", flush=True)

    if color_plan.explicit:
        # P10.54L2: explicit colour ABI (Modern DLL only; never passed to a DLL without the capability).
        _cc = ScHColorConfig(struct_size=ctypes.sizeof(ScHColorConfig), signal=color_plan.signal,
                               full_range=int(color_plan.full_range), source_bit_depth=color_plan.source_bits)
        if not dll.sc_h_nvenc_set_color_config(handle, ctypes.byref(_cc)):
            dll.sc_h_nvenc_destroy(handle)
            proc_mux.kill()
            raise NvidiaColorUnsupported(f"Biblioteka NVIDIA odrzuciła konfigurację koloru: {color_plan.label}")

    if not dll.sc_h_nvenc_configure(handle, ctypes.byref(cfg)):
        # P10.56J: the DLL reports why a configuration cannot run (e.g. HEVC P7 UHQ VRAM/caps)
        # through the progress record instead of letting the driver fail later.
        _cfg_progress = ScHProgressInfo()
        dll.sc_h_nvenc_get_progress(handle, ctypes.byref(_cfg_progress))
        _cfg_reason = _cfg_progress.error_message.decode(errors="replace").strip()
        dll.sc_h_nvenc_destroy(handle)
        proc_mux.kill()
        if _cfg_reason:
            from src.ffmpeg.render_errors import EncoderError
            raise EncoderError(
                code="NVENC_INIT_FAILED",
                stage="encoder_init",
                backend=f"NVIDIA_NATIVE_{profile_name}",
                user_message="Sprzętowy enkoder zakończył działanie z błędem.",
                technical_message=_cfg_reason,
                details={"nvenc_error_code": int(_cfg_progress.error_code)},
            )
        raise RuntimeError(f"Configure failed for profile {profile_name} ({color_plan.label})")

    _color_info = query_native_color_info(dll, handle)
    _color_problems = verify_applied(color_plan, _color_info)
    _applied_msg = f"[NVIDIA COLOR] applied {describe_info(_color_info)}"
    print(_applied_msg, flush=True)
    if export_log_path:
        from src.export_log import append_export_log
        append_export_log(export_log_path, _applied_msg)
    if _color_problems:
        dll.sc_h_nvenc_destroy(handle)
        proc_mux.kill()
        raise RuntimeError("NVIDIA Native: zastosowana konfiguracja koloru różni się od planu: "
                           + "; ".join(_color_problems))
    if active_process_holder is not None:
        active_process_holder["actual_color"] = color_plan.label

    # P10.54J: report the GPU the DLL actually selected (DXGI adapter), not an assumption.
    from src.ffmpeg.nvidia_config import query_native_adapter
    _adapter = query_native_adapter(dll, handle)
    _adapter_name = (_adapter or {}).get("name") or ""
    if _adapter:
        print(f"[NVIDIA NATIVE] adapter={_adapter_name!r} vendor=0x{_adapter['vendor_id']:04X} "
              f"device=0x{_adapter['device_id']:04X} luid={_adapter['luid']}", flush=True)
    else:
        print("[NVIDIA NATIVE] adapter=unknown (DLL without sc_h_nvenc_get_adapter_info)", flush=True)
    if active_process_holder is not None and _adapter_name:
        active_process_holder["actual_adapter"] = _adapter_name

    if export_log_path:
        from src.export_log import append_export_log
        append_export_log(
            export_log_path,
            f"[NVIDIA NATIVE] NVENC D3D11 pipeline initialized ({codec} {quality_profile}, dll={active_dll_path.name}, sha256={active_dll_sha})"
        )

    from src.ffmpeg.nvidia_metric_values import register_layout_fonts
    register_layout_fonts(dll, handle, layout)

    c_clips = (ScHVideoClipDesc * len(clips_desc))(*clips_desc)
    if not dll.sc_h_nvenc_set_video_sequence(handle, c_clips, len(clips_desc)):
        dll.sc_h_nvenc_destroy(handle)
        proc_mux.kill()
        raise RuntimeError("SetVideoSequence failed")

    # Preload map & tiles
    if map_desc:
        preload_prepared_tiles_to_native(
            dll, handle, map_desc.style.map.zoom,
            (layout.get("indicators", {}).get("track_map", {}) or {}).get("map_style", "satellite"))
        preload_map_overlay_to_native(dll, handle, layout)
    if route_points:
        route_lats = (ctypes.c_double * len(route_points))(*[float(pt[1]) for pt in route_points])
        route_lons = (ctypes.c_double * len(route_points))(*[float(pt[2]) for pt in route_points])
        dll.sc_h_nvenc_set_map_route(handle, route_lats, route_lons, len(route_points))

    if dll_states:
        if isinstance(dll_states, ctypes.Array):
            c_states = dll_states
        else:
            c_states = (ScHFrameState * len(dll_states))(*dll_states)
        if not dll.sc_h_nvenc_set_telemetry(handle, telemetry_array_for_dll(dll, c_states, len(dll_states)), len(dll_states)):
            dll.sc_h_nvenc_destroy(handle)
            proc_mux.kill()
            raise RuntimeError(f"sc_h_nvenc_set_telemetry failed (count={len(dll_states)})")

    indicators_accepted = True
    if indicators_list:
        try:
            apply_ref_charts_to_native(dll, handle, layout, provider, indicators_list)
        except Exception as exc:  # reference chart layer is optional: legacy native chart stays
            print(f"[NVIDIA REF CHARTS] unavailable: {exc}", flush=True)
        upload_ref_text_icons(dll, handle, indicators_list)
        upload_gauge_needle_styles_to_native(dll, handle, layout, indicators_list)
        c_inds = (ScHIndicatorDesc * len(indicators_list))(*indicators_list)
        indicators_accepted = bool(dll.sc_h_nvenc_set_indicators(handle, c_inds, len(indicators_list)))

    # HUD diagnostics: one-time section from the FINAL descriptor list the renderer received.
    from src.export_hud_report import (build_indicator_records, check_availability, export_model_availability,
                                       log_hud_indicator_section)
    _hud_submitted = [bytes(d.key).split(b"\0", 1)[0].decode("utf-8", errors="replace") for d in indicators_list]
    hud_records = build_indicator_records(
        layout,
        submitted_keys=_hud_submitted,
        submit_ok=indicators_accepted,
        availability=check_availability(layout, telemetry=telemetry),
        model_availability=export_model_availability(provider, layout),
    )
    log_hud_indicator_section(export_log_path, hud_records, backend="NVIDIA Native D3D11")

    if chart_samples_dict:
        for name, samples in chart_samples_dict.items():
            c_samples = (ctypes.c_float * len(samples))(*[float(v) for v in samples])
            dll.sc_h_nvenc_set_chart_samples(handle, name.encode("ascii"), c_samples, len(samples))

    from src.ffmpeg.nvidia_metric_values import upload_metric_values
    upload_metric_values(dll, handle, layout, provider, indicators_list)

    # 7. Start Export
    effective_preview_fps = float(preview_fps) if preview_fps and float(preview_fps) > 0 else 2.0
    if enable_preview:
        res_tap = dll.sc_h_nvenc_set_preview_tap(
            handle, 1, int(preview_width), int(preview_height), ctypes.c_double(effective_preview_fps)
        )
        tap_msg = (
            f"[NVIDIA PREVIEW TAP] configured={int(bool(res_tap))} "
            f"size={int(preview_width)}x{int(preview_height)} fps={effective_preview_fps:.1f} rot180={int(bool(should_rot180))}"
        )
        print(tap_msg, flush=True)
        if export_log_path:
            from src.export_log import append_export_log
            append_export_log(export_log_path, tap_msg)

    t_start = time.perf_counter()
    native_include_hud = 0 if kwargs.get("include_hud") is False or kwargs.get("render_mode") == "video_only" else 1
    # One start_export per contiguous SOURCE segment of the frame plan, all into the same mux pipe
    # (every NVENC session starts with parameter sets + IDR, so the elementary streams concatenate).
    plan_segments = export_plan.segments
    segment_stats: list = []          # ScHPipelineStats of every finished segment but the last
    frames_before = [0]               # OUTPUT frames completed by the finished segments
    segment_failure: Optional[str] = None

    def _start_plan_segment(seg_no: int) -> bool:
        seg = plan_segments[seg_no]
        if seg_no > 0 and not dll.sc_h_nvenc_set_video_sequence(handle, c_clips, len(clips_desc)):
            return False  # the frame loop closes the decoder when a segment ends
        out_arg, dup = c_output_arg, None
        if len(plan_segments) > 1:
            # The DLL closes the handle it is given when a segment ends; keep ours for the next one.
            dup = wintypes.HANDLE()
            this_process = wintypes.HANDLE(-1)
            if not kernel32.DuplicateHandle(this_process, h_write_v, this_process, ctypes.byref(dup),
                                            wintypes.DWORD(0), wintypes.BOOL(False), wintypes.DWORD(2)):
                return False
            out_arg = f"HANDLE:{int(dup.value)}"
        if use_nut_stream:
            _scfg = ScHNvStreamConfig(
                struct_size=ctypes.sizeof(ScHNvStreamConfig),
                mode=NV_STREAM_MODE_NUT,
                write_header=1 if seg_no == 0 else 0,
                pts_offset=int(frames_before[0]),
            )
            if not dll.sc_h_nvenc_set_stream_config(handle, ctypes.byref(_scfg)):
                if dup is not None:
                    kernel32.CloseHandle(dup)
                return False
        started = bool(dll.sc_h_nvenc_start_export(handle, out_arg, seg.src_start, seg.count, native_include_hud))
        if not started and dup is not None:
            kernel32.CloseHandle(dup)
        if started:
            # StartExport transfers ownership of the handle it was given to the DLL worker.
            # Single segment: that is our pipe handle itself.  Several segments: a duplicate,
            # ours stays open for the next segment and is closed in ``finally``.
            dll_write_started[0] = True
            if dup is None:
                h_write_v.value = None
        if started and len(plan_segments) > 1:
            seg_msg = (f"[NVIDIA CUT SEGMENT] {seg_no + 1}/{len(plan_segments)} "
                       f"out={seg.out_start}..{seg.out_start + seg.count - 1} "
                       f"src={seg.src_start}..{seg.src_start + seg.count - 1} frames={seg.count}")
            print(seg_msg, flush=True)
            if export_log_path:
                from src.export_log import append_export_log
                append_export_log(export_log_path, seg_msg)
        return started

    segment_no = 0
    dll_write_started = [False]       # a DLL worker holds a write end of the video pipe

    progress = ScHProgressInfo()
    live_comp_stats = ScHCompressionStats()
    last_qp_poll_mono = 0.0
    cancelled = False

    preview_c_buf = None
    buf_size = 0
    p_w = ctypes.c_uint32(0)
    p_h = ctypes.c_uint32(0)
    p_frame = ctypes.c_uint32(0)
    p_pts = ctypes.c_double(0.0)
    preview_polled = 0
    preview_emitted = 0
    preview_counters = kwargs.get("preview_counters")
    if isinstance(preview_counters, dict):
        preview_counters.setdefault("polled", 0)
        preview_counters.setdefault("emitted", 0)
        preview_counters.setdefault("received", 0)
        preview_counters.setdefault("displayed", 0)

    if enable_preview and on_preview_frame:
        buf_size = max(1920 * 1080 * 4, int(preview_width) * int(preview_height) * 4)
        preview_raw = bytearray(buf_size)
        preview_c_buf = (ctypes.c_char * buf_size).from_buffer(preview_raw)

    perf_sampler = None
    try:
        from src.monitoring.export_perf_sampler import ExportPerfSampler, enabled as _perf_enabled
        if _perf_enabled():
            perf_sampler = ExportPerfSampler(lambda: frames_before[0] + int(progress.completed_frames), output_tmp_path,
                                             label=f"NVIDIA_NATIVE_{profile_name}")
            perf_sampler.start()
    except Exception as _perf_exc:
        print(f"[EXPORT PERF] unavailable: {_perf_exc}", flush=True)
    try:
        if not _start_plan_segment(0):
            raise RuntimeError("StartExport failed")
        prep_tracker.finish()

        _native_loop_cnt = 0
        while True:
            _native_loop_cnt += 1
            # Check cancellation
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                dll.sc_h_nvenc_cancel(handle)
                break

            dll.sc_h_nvenc_get_progress(handle, ctypes.byref(progress))
            if _native_loop_cnt % 10 == 1 or _native_loop_cnt <= 5:
                print(
                    f"[NATIVE LOOP #{_native_loop_cnt}] done={frames_before[0] + progress.completed_frames}/{export_frames} "
                    f"fps={progress.current_fps:.1f} act={progress.is_active} fin={progress.is_finished} "
                    f"err={progress.error_code} msg='{progress.error_message.decode(errors='ignore')}' "
                    f"mux_rc={proc_mux.poll()}",
                    flush=True,
                )
            if proc_mux.poll() is not None and not progress.is_finished:
                # The first snapshot can predate EOF and the DLL's terminal status.
                dll.sc_h_nvenc_get_progress(handle, ctypes.byref(progress))
                if not progress.is_finished:
                    dll.sc_h_nvenc_cancel(handle)
                break
            cur_completed = frames_before[0] + progress.completed_frames
            cur_video_time_s = cur_completed * target_fps_den / float(target_fps_num)

            now_mono = time.perf_counter()
            if enable_compression_analysis and (now_mono - last_qp_poll_mono >= 0.45 or progress.is_finished or _native_loop_cnt <= 3):
                last_qp_poll_mono = now_mono
                try:
                    dll.sc_h_nvenc_get_compression_stats(handle, ctypes.byref(live_comp_stats))
                except Exception as _qp_exc:
                    print(f"[NVIDIA LIVE QP] poll warning: {_qp_exc}", flush=True)

            hud_state: Dict[str, Any] = {
                "phase": "render",
                "backend": f"NVIDIA_NATIVE_{profile_name}",
                "role": "gpu",
                "fps": progress.current_fps,
                "frame_done": cur_completed,
                "frame_total": export_frames,
                "global_pct": 10.0 + (88.0 * cur_completed / export_frames) if export_frames else 10.0,
            }
            if live_comp_stats.frames_analyzed > 0:
                cur_qp_val = int(live_comp_stats.current_qp)
                avg_qp_val = float(live_comp_stats.mean_qp)
                is_av1_comp = bool(getattr(live_comp_stats, "is_av1", 0))
                if avg_qp_val > 0.0 and cur_qp_val > 0:
                    hud_state["rate_control"] = "VBR"
                    if is_av1_comp:
                        hud_state["is_av1"] = True
                        hud_state["quant_metric"] = "base_q_idx"
                        hud_state["compression_text"] = f"QIndex: {cur_qp_val} | QIndex avg: {avg_qp_val:.1f}"
                    else:
                        hud_state["current_qp"] = cur_qp_val
                        hud_state["avg_qp"] = avg_qp_val
                        hud_state["compression_text"] = f"QP: {cur_qp_val} | QP avg: {avg_qp_val:.1f}"

            if on_render_progress:
                on_render_progress(
                    cur_completed,
                    export_frames,
                    time.perf_counter() - t_start,
                    progress.current_fps,
                    hud_state,
                )

            if progress_cb:
                pct = int(round((100.0 * cur_completed / export_frames))) if export_frames else 0
                progress_cb(pct, f"Renderowanie ({profile_name}): {cur_completed}/{export_frames}")

            if enable_preview and on_preview_frame and preview_c_buf:
                res_prev = dll.sc_h_nvenc_poll_preview_frame(
                    handle,
                    preview_c_buf,
                    buf_size,
                    ctypes.byref(p_w),
                    ctypes.byref(p_h),
                    ctypes.byref(p_frame),
                    ctypes.byref(p_pts),
                )
                if res_prev:
                    preview_polled += 1
                    if isinstance(preview_counters, dict):
                        preview_counters["polled"] = preview_polled
                    w = p_w.value
                    h = p_h.value
                    stride = w * 4
                    frame_bytes = bytes(preview_raw[:stride * h])
                    if should_rot180:
                        from PIL import Image
                        im = Image.frombuffer("RGBA", (w, h), frame_bytes, "raw", "BGRA", stride, 1)
                        frame_bytes = im.rotate(180).tobytes("raw", "BGRA")
                    try:
                        on_preview_frame(frame_bytes, w, h, stride, p_frame.value, p_pts.value)
                        preview_emitted += 1
                        if isinstance(preview_counters, dict):
                            preview_counters["emitted"] = preview_emitted
                    except Exception as _prev_exc:
                        import traceback as _tb
                        err_prev = f"[NVIDIA PREVIEW ERROR] frame={p_frame.value} pts={p_pts.value:.3f}: {_prev_exc!r}\n{_tb.format_exc()}"
                        print(err_prev, flush=True)
                        if export_log_path:
                            from src.export_log import append_export_log
                            append_export_log(export_log_path, err_prev)

            if progress.is_finished and not progress.is_cancelled and segment_no + 1 < len(plan_segments):
                # Segment done: join its frame loop, verify it, then render the next source segment.
                dll.sc_h_nvenc_wait_completion(handle, 10000)
                dll.sc_h_nvenc_get_progress(handle, ctypes.byref(progress))
                seg = plan_segments[segment_no]
                if progress.error_code != 0 or int(progress.completed_frames) != seg.count:
                    segment_failure = (
                        f"segment {segment_no + 1}/{len(plan_segments)} (src {seg.src_start}..{seg.src_start + seg.count - 1}): "
                        f"completed={int(progress.completed_frames)}/{seg.count} err={progress.error_code} "
                        f"'{progress.error_message.decode(errors='ignore')}'")
                    break
                seg_stats = ScHPipelineStats()
                dll.sc_h_nvenc_get_stats(handle, ctypes.byref(seg_stats))
                segment_stats.append(seg_stats)
                frames_before[0] += seg.count
                segment_no += 1
                if not _start_plan_segment(segment_no):
                    segment_failure = f"segment {segment_no + 1}/{len(plan_segments)}: StartExport failed"
                    break
                # The DLL resets its progress inside the new frame loop (after the NVENC session
                # opens): until then get_progress still shows the finished previous segment.
                reset_deadline = time.perf_counter() + 15.0
                while time.perf_counter() < reset_deadline:
                    dll.sc_h_nvenc_get_progress(handle, ctypes.byref(progress))
                    if not progress.is_finished or progress.error_code != 0:
                        break
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    time.sleep(0.0005)
                continue

            if progress.is_finished or progress.is_cancelled:
                break

            time.sleep(0.05)

        if not cancelled and segment_failure is None and export_plan.cut:
            # A cut export must deliver exactly the planned frames of its last segment too.
            dll.sc_h_nvenc_wait_completion(handle, 10000)
            dll.sc_h_nvenc_get_progress(handle, ctypes.byref(progress))
            seg = plan_segments[segment_no]
            if progress.error_code != 0 or int(progress.completed_frames) != seg.count:
                segment_failure = (
                    f"segment {segment_no + 1}/{len(plan_segments)} (src {seg.src_start}..{seg.src_start + seg.count - 1}): "
                    f"completed={int(progress.completed_frames)}/{seg.count} err={progress.error_code} "
                    f"'{progress.error_message.decode(errors='ignore')}'")

        # 8. Wait Completion & Muxer Termination
        if (on_render_progress and not cancelled and not progress.error_code
                and proc_mux.returncode in (None, 0)):
            on_render_progress(
                export_frames,
                export_frames,
                time.perf_counter() - t_start,
                progress.current_fps,
                {
                    "phase": "finalize",
                    "global_pct": 98.5,
                    "finalize_stage": "Finalizowanie kontenera MP4...",
                    "backend": f"NVIDIA_NATIVE_{profile_name}",

                },
            )

        if not cancelled:
            dll.sc_h_nvenc_wait_completion(handle, 10000)
        else:
            dll.sc_h_nvenc_wait_completion(handle, 1000)

        dll.sc_h_nvenc_get_progress(handle, ctypes.byref(progress))

        # Collect final compression stats
        comp_stats = ScHCompressionStats()
        dll.sc_h_nvenc_get_compression_stats(handle, ctypes.byref(comp_stats))

        pipe_stats = ScHPipelineStats()
        dll.sc_h_nvenc_get_stats(handle, ctypes.byref(pipe_stats))
        if segment_stats:
            # The DLL keeps statistics per start_export: report the whole export (frame-weighted).
            parts = [*segment_stats, pipe_stats]
            total_done = sum(int(p.completed_frames) for p in parts)
            total_wall = sum(float(p.wall_time_sec) for p in parts)
            for field in ("decode_acquire_ms", "telemetry_lookup_ms", "hud_d2d_ms", "vp_composite_ms",
                          "nvenc_submit_ms", "bitstream_handling_ms"):
                setattr(pipe_stats, field,
                        sum(float(getattr(p, field)) * int(p.completed_frames) for p in parts) / total_done if total_done else 0.0)
            pipe_stats.total_bitstream_bytes = sum(int(p.total_bitstream_bytes) for p in parts)
            pipe_stats.completed_frames = total_done
            pipe_stats.wall_time_sec = total_wall
            pipe_stats.throughput_fps = total_done / total_wall if total_wall > 0 else 0.0
        pipe_log_msg = (
            f"[NVIDIA PIPELINE STATS] frames={pipe_stats.completed_frames} wall={pipe_stats.wall_time_sec:.2f}s "
            f"fps={pipe_stats.throughput_fps:.1f} decode_ms={pipe_stats.decode_acquire_ms:.2f} "
            f"telem_ms={pipe_stats.telemetry_lookup_ms:.2f} hud_d2d_ms={pipe_stats.hud_d2d_ms:.2f} "
            f"vp_composite_ms={pipe_stats.vp_composite_ms:.2f} nvenc_submit_ms={pipe_stats.nvenc_submit_ms:.2f} "
            f"bitstream_ms={pipe_stats.bitstream_handling_ms:.2f} vram_mb={pipe_stats.vram_usage_bytes / (1024*1024):.1f}"
        )
        print(pipe_log_msg, flush=True)
        if export_log_path:
            from src.export_log import append_export_log
            append_export_log(export_log_path, pipe_log_msg)

        # HUD summary: hud_d2d_ms is the pipeline's existing per-frame average (no extra profiling).
        from src.export_hud_report import log_hud_summary
        log_hud_summary(
            export_log_path,
            hud_records,
            renderer="NVIDIA Native D3D11 (NVENC)",
            hud_ms_per_frame=float(pipe_stats.hud_d2d_ms) if pipe_stats.completed_frames else None,
        )

        if compression_csv_path and comp_stats.frames_analyzed > 0:
            csv_path_str = str(Path(compression_csv_path).resolve())
            dll.sc_h_nvenc_export_compression_csv(handle, csv_path_str)

        if enable_preview and isinstance(preview_counters, dict):
            for _ in range(10):
                if preview_counters.get("displayed", 0) >= preview_counters.get("received", 0):
                    break
                time.sleep(0.02)

        if active_process_holder is not None and isinstance(active_process_holder, dict):
            active_process_holder["compression_stats"] = comp_stats
            active_process_holder["pipeline_stats"] = pipe_stats
            active_process_holder["preview_stats"] = {
                "preview_polled": preview_polled,
                "preview_emitted": preview_emitted,
                "preview_received": preview_counters.get("received", 0) if isinstance(preview_counters, dict) else 0,
                "preview_displayed": preview_counters.get("displayed", 0) if isinstance(preview_counters, dict) else 0,
            }

        if "compression_stats_out" in kwargs and isinstance(kwargs["compression_stats_out"], list):
            kwargs["compression_stats_out"].append(comp_stats)

        if enable_preview:
            prev_rec = preview_counters.get("received", 0) if isinstance(preview_counters, dict) else 0
            prev_disp = preview_counters.get("displayed", 0) if isinstance(preview_counters, dict) else 0
            prev_summary = (
                f"[NVIDIA PREVIEW SUMMARY] preview_polled={preview_polled} "
                f"preview_emitted={preview_emitted} preview_received={prev_rec} preview_displayed={prev_disp}"
            )
            print(prev_summary, flush=True)
            if export_log_path:
                from src.export_log import append_export_log
                append_export_log(export_log_path, prev_summary)

        if comp_stats.frames_analyzed > 0:
            qp_log_msg = (
                f"[NVIDIA COMPRESSION] frames={comp_stats.frames_analyzed} "
                f"mean_qp={comp_stats.mean_qp:.2f} median_qp={comp_stats.median_qp:.1f} "
                f"p90_qp={comp_stats.p90_qp:.1f} p95_qp={comp_stats.p95_qp:.1f} "
                f"min_qp={comp_stats.min_qp} max_qp={comp_stats.max_qp} "
                f"I_qp={comp_stats.i_frame_mean_qp:.2f} ({comp_stats.i_frame_count}) "
                f"P_qp={comp_stats.p_frame_mean_qp:.2f} ({comp_stats.p_frame_count}) "
                f"B_qp={comp_stats.b_frame_mean_qp:.2f} ({comp_stats.b_frame_count}) "
                f"avg_bitrate={comp_stats.average_bitrate_mbps:.2f} Mbps "
                f"total_bytes={comp_stats.total_encoded_bytes}"
            )
            print(qp_log_msg, flush=True)
            if export_log_path:
                from src.export_log import append_export_log
                append_export_log(export_log_path, qp_log_msg)

    finally:
        if perf_sampler is not None:
            perf_sampler.stop()
        if h_write_v.value:
            kernel32.CloseHandle(h_write_v)
        if dll_write_started[0] and not progress.is_finished:
            dll.sc_h_nvenc_cancel(handle)

        try:
            try:
                proc_mux.wait(timeout=10.0 if not cancelled else 2.0)
            except subprocess.TimeoutExpired:
                proc_mux.kill()
                proc_mux.wait(timeout=2.0)
        finally:
            dll.sc_h_nvenc_destroy(handle)
            t_prog.join(timeout=1.0)
            t_err.join(timeout=1.0)
            if audio_concat_path is not None:
                try:
                    audio_concat_path.unlink(missing_ok=True)
                except OSError:
                    pass

    if cancelled:
        # Keep the partial (may hold recoverable material); give a finalized one the correct orientation.
        if output_tmp_path.exists():
            state = orient_partial(output_tmp_path, int(cfg.width), int(cfg.height), _rot180_wanted(clips_desc, kwargs, cfg))
            print(f"[PARTIAL KEPT] cancelled attempt kept: {output_tmp_path} orientation={state}", flush=True)
        return False

    # An initialization error can itself cause FFmpeg to fail on an empty input.
    # A failed mux still takes priority over later, potentially secondary frame errors.
    native_code = int(progress.error_code)
    native_init_failed = native_code == -1 or native_code > 0
    if native_init_failed or native_code == -2 or (native_code and proc_mux.returncode in (None, 0)):
        from src.ffmpeg.render_errors import EncoderError

        if native_init_failed:
            # FFmpeg may create a zero-byte attempt before seeing the empty video pipe.
            try:
                if output_tmp_path.stat().st_size == 0:
                    output_tmp_path.unlink()
            except OSError:
                pass

        message = progress.error_message.decode(errors="replace")
        raise EncoderError(
            code="NVENC_INIT_FAILED" if native_init_failed else "NVENC_PIPELINE_FAILED",
            stage="encoder_init" if native_init_failed else "render",
            backend=f"NVIDIA_NATIVE_{profile_name}",
            user_message="Sprzętowy enkoder zakończył działanie z błędem.",
            technical_message=f"NVENC {native_code}: {message}",
            details={"nvenc_error_code": native_code},
        )

    if segment_failure is not None:
        # Never promote an export that lost frames of a retained fragment.
        raise RuntimeError(
            f"NVIDIA Native: eksport z wycięciami przerwany - {segment_failure}. "
            f"Plan klatek: {export_plan.describe()}. Plik roboczy: {output_tmp_path}")

    if proc_mux.returncode not in (None, 0):
        from src.ffmpeg.render_errors import EncoderError, MuxError, classify_mux_error

        stderr_tail = "\n".join(list(mux_stderr_lines)[-20:])
        render_error = classify_mux_error(
            proc_mux.returncode,
            stderr_tail=stderr_tail,
            backend=f"NVIDIA_NATIVE_{profile_name}",
        )
        if isinstance(render_error, EncoderError):
            # FFmpeg only copies the video stream. Its output errors are mux errors.
            render_error = MuxError(
                code=f"FFMPEG_EXIT_{proc_mux.returncode}",
                user_message=f"Muksowanie MP4 zakończyło się błędem (kod {proc_mux.returncode}).",
                technical_message=stderr_tail[-1000:],
                backend=render_error.backend,
                ffmpeg_return_code=proc_mux.returncode,
                stderr_tail=stderr_tail,
            )
        render_error.stage = "live_mux"
        render_error.output_path = str(output_tmp_path)
        from src.ffmpeg.attempt_output import discard_unplayable_attempt
        discard_unplayable_attempt(output_tmp_path, output_final_path, ffprobe_exe)
        render_error.partial_output_possible = output_tmp_path.exists()
        if output_tmp_path.exists():
            render_error.details["partial_orientation"] = orient_partial(
                output_tmp_path, int(cfg.width), int(cfg.height), _rot180_wanted(clips_desc, kwargs, cfg))
        raise render_error

    # 9. Atomic Rename & Terminal Progress
    if output_tmp_path.exists() and output_tmp_path.stat().st_size > 0:
        from src.ffmpeg.displaymatrix import verify_rotation_180_displaymatrix, write_rotation_180_displaymatrix
        source_has_rot180 = False
        if len(clips_desc) > 0:
            first_clip_path = getattr(clips_desc[0], "path", None)
            if first_clip_path and Path(first_clip_path).is_file():
                try:
                    source_has_rot180 = verify_rotation_180_displaymatrix(first_clip_path, int(cfg.width), int(cfg.height))
                except Exception:
                    source_has_rot180 = False

        explicit_rot180 = (
            kwargs.get("nv_rot180_cuda", False)
            or kwargs.get("rotation_degrees") == 180
            or kwargs.get("container_rotation") == 180
        )
        should_rot180 = explicit_rot180 or source_has_rot180

        raw_frame_orientation = 180 if should_rot180 else 0
        display_rotation_needed = 180 if should_rot180 else 0

        fin_diag = (
            f"[NVIDIA ROTATION FINALIZATION] source_rot180={source_has_rot180} "
            f"explicit_rot180={explicit_rot180} raw_frame_orientation={raw_frame_orientation}° "
            f"displaymatrix={display_rotation_needed}°"
        )
        print(fin_diag, flush=True)
        if export_log_path:
            from src.export_log import append_export_log
            append_export_log(export_log_path, fin_diag)

        if display_rotation_needed == 180:
            ok = write_rotation_180_displaymatrix(output_tmp_path, int(cfg.width), int(cfg.height))
            if not ok:
                raise RuntimeError("displaymatrix rotate=180 could not be written/verified (unexpected MP4 structure)")
            verified = verify_rotation_180_displaymatrix(output_tmp_path, int(cfg.width), int(cfg.height))
            if not verified:
                raise RuntimeError("displaymatrix re-read verification failed: rotation=180 not present after write")
            print(f"[NVIDIA NATIVE] Injected and verified displaymatrix rotate=180 on {output_tmp_path.name}", flush=True)
        else:
            has_rot180 = verify_rotation_180_displaymatrix(output_tmp_path, int(cfg.width), int(cfg.height))
            if has_rot180:
                print(f"[NVIDIA NATIVE WARNING] Unexpected rotation=180 present on 0-degree output {output_tmp_path.name}", flush=True)
            else:
                print(f"[NVIDIA NATIVE] Verified clean 0-degree container (no rotation matrix) on {output_tmp_path.name}", flush=True)
        # Approve the result only now: verified work file -> final name (atomic).
        if output_final_path.exists():
            output_final_path.unlink()
        output_tmp_path.replace(output_final_path)
        print(f"[NVIDIA NATIVE] Promoted verified output: {output_final_path}", flush=True)
    else:
        err_details = "\n".join(list(mux_stderr_lines)[-15:])
        raise RuntimeError(f"Natywny eksport zakończony, ale plik wyjściowy jest pusty. FFmpeg stderr:\n{err_details}")

    if on_render_progress:
        final_hud_state = {
            "phase": "finalize",
            "global_pct": 100.0,
            "finalize_stage": "Gotowe",
            "backend": f"NVIDIA_NATIVE_{profile_name}",

        }
        on_render_progress(
            export_frames,
            export_frames,
            time.perf_counter() - t_start,
            progress.current_fps,
            final_hud_state,
        )

    if progress_cb:
        progress_cb(100, "Eksport zakończony pomyślnie.")

    return True
