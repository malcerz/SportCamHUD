"""Chart-form indicator rendering.

Extracted from ``overlay_renderer.py``.
"""

from __future__ import annotations

import math
import os
import re
import time
import threading
import warnings
try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore

from src.indicators.chart_utils import (
    generate_history_chart,
    get_history_chart_background,
    get_history_chart_prefix_background,
    get_average_layer_cache_stats,
    reset_average_layer_cache_stats,
    set_average_layer_cache_enabled,
    get_chart_static_alpha_bbox,
    generate_nice_time_ticks,
    generate_nice_relative_time_ticks,
)
from src.indicators.helpers import (
    _STATIC_CACHE,
    _static_cache_key,
    compose_5q_optimized,
    parse_hex_color,
    s,
    resolve_decimal_places,
)
try:
    from src.indicators.helpers import resolve_decimal_places
except ImportError:
    def resolve_decimal_places(cfg: dict, default: int = 1, field: str | None = None) -> int:
        try:
            from src.telemetry_resolver import resolve_presentation_precision
            return resolve_presentation_precision(cfg, default, field=field)
        except Exception:
            # Same precedence as telemetry_resolver.configured_precision for charts.
            val = cfg.get("decimal_places") if "decimal_places" in cfg else cfg.get("decimals")
            try:
                return max(0, min(2, int(val))) if val is not None else default
            except (TypeError, ValueError):
                return default

from src.indicators.registry import get_chart_color, HARDCODED_KEYS
from src.indicators.profiling import get_overlay_profiler


_FINAL_STATIC_CHART_CACHE = {}
_PREFIX_STATIC_BUFFER_LOCAL = threading.local()
_VALUE_MASK_CACHE_LOCAL = threading.local()
_DYNAMIC_LAYER_CACHE_ENABLED = True


def set_dynamic_layer_cache_enabled(enabled: bool) -> None:
    """Select the 5E.6 dynamic-layer cache for controlled A/B parity tests."""
    global _DYNAMIC_LAYER_CACHE_ENABLED
    _DYNAMIC_LAYER_CACHE_ENABLED = bool(enabled)
    set_average_layer_cache_enabled(enabled)


def _value_mask_cache_state() -> dict:
    state = getattr(_VALUE_MASK_CACHE_LOCAL, "state", None)
    if state is None:
        state = {"masks": {}, "hits": 0, "misses": 0}
        _VALUE_MASK_CACHE_LOCAL.state = state
    return state


def reset_value_mask_cache_stats() -> None:
    """Reset worker-local current-label mask cache and counters for A/B tests."""
    _VALUE_MASK_CACHE_LOCAL.state = {"masks": {}, "hits": 0, "misses": 0}


def get_value_mask_cache_stats() -> dict[str, int | float]:
    state = _value_mask_cache_state()
    hits = int(state["hits"])
    misses = int(state["misses"])
    total = hits + misses
    return {
        "hits": hits,
        "misses": misses,
        "hit_percent": (100.0 * hits / total) if total else 0.0,
    }


def get_dynamic_layer_cache_stats() -> dict[str, dict[str, int | float]]:
    return {
        "average": get_average_layer_cache_stats(),
        "value_label": get_value_mask_cache_stats(),
    }


def reset_dynamic_layer_cache_stats() -> None:
    reset_average_layer_cache_stats()
    reset_value_mask_cache_stats()


def _prefix_static_buffers():
    buffers = getattr(_PREFIX_STATIC_BUFFER_LOCAL, "buffers", None)
    if buffers is None:
        buffers = {}
        _PREFIX_STATIC_BUFFER_LOCAL.buffers = buffers
    return buffers
_FINAL_STATIC_CHART_KEYS = frozenset(("fit_cadence_text", "fit_heart_rate_text"))
_TIMESTAMP_GAP_LIMIT_CACHE: dict[tuple[int, int, Any, Any], float | None] = {}

_CHART_SCRATCH_LOCAL = threading.local()


_WARNED_UNKNOWN_CHART_FASTPATH = False


def get_intel_chart_fastpath_config(key: str | None = None) -> tuple[bool, str]:
    """Return (enabled, source_description) for Intel Chart Fastpath.

    Default: OFF (Legacy) when SC_H_INTEL_CHART_FASTPATH / TELEM_INTEL_CHART_FASTPATH is absent or empty (3C.3 verdict).
    Explicit ON: 1, true, yes, on, both
    Explicit OFF: 0, false, no, off
    Widget selective: cadence (cadence only), hr / heart / heart_rate (HR only)
    Unknown values: warn once and use default Fastpath (OFF/Legacy).
    """
    global _WARNED_UNKNOWN_CHART_FASTPATH
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_CHART_FASTPATH")
    if raw is None or not raw.strip():
        return False, "default"
    cleaned = raw.strip().lower()
    if cleaned in ("1", "true", "yes", "on", "both"):
        return True, "env"
    if cleaned in ("0", "false", "no", "off"):
        return False, "env legacy-fallback"
    if cleaned == "cadence":
        if key == "fit_cadence_text" or key is None:
            return True, "env cadence-only"
        return False, "env cadence-only"
    if cleaned in ("hr", "heart", "heart_rate"):
        if key == "fit_heart_rate_text" or key is None:
            return True, "env hr-only"
        return False, "env hr-only"
    if not _WARNED_UNKNOWN_CHART_FASTPATH:
        _WARNED_UNKNOWN_CHART_FASTPATH = True
        warnings.warn(
            f"TELEM_INTEL_CHART_FASTPATH has unrecognized value {raw!r}; using default Chart Fastpath (OFF/Legacy).",
            UserWarning,
            stacklevel=2,
        )
    return False, "default"


def is_chart_fastpath_enabled(key: str | None = None) -> bool:
    """Check whether Intel Chart Fastpath rendering is active."""
    enabled, _ = get_intel_chart_fastpath_config(key)
    return enabled


_is_chart_fastpath_enabled = is_chart_fastpath_enabled


def _get_worker_scratch_chart(key: str, final_static: Any, margin_top: int) -> Any:
    buffers = getattr(_CHART_SCRATCH_LOCAL, "buffers", None)
    if buffers is None:
        buffers = {}
        _CHART_SCRATCH_LOCAL.buffers = buffers
    entry = buffers.get(key)
    base_id = id(final_static)
    if entry is None or entry["base_id"] != base_id or entry["scratch"].size != final_static.size:
        scratch = final_static.copy()
        text_zone = (final_static.width // 2, 0, final_static.width, margin_top)
        text_zone_img = final_static.crop(text_zone)
        buffers[key] = {
            "scratch": scratch,
            "base_id": base_id,
            "prev_cur_box": None,
            "text_zone_box": text_zone,
            "text_zone_img": text_zone_img,
        }
        return scratch

    scratch = entry["scratch"]
    prev_cur = entry["prev_cur_box"]
    # 1. Restore previous cursor column
    if prev_cur is not None:
        cx0, cy0, cx1, cy1 = prev_cur
        scratch.paste(final_static.crop((cx0, cy0, cx1, cy1)), (cx0, cy0))
    # 2. Restore value text header region (pre-cropped, zero per-frame allocation)
    text_zone = entry.get("text_zone_box")
    text_zone_img = entry.get("text_zone_img")
    if text_zone_img is not None and text_zone is not None:
        scratch.paste(text_zone_img, (text_zone[0], text_zone[1]))
    return scratch


def _record_worker_scratch_cursor(key: str, cursor_x: float, calc_thickness: int, final_w: int, final_h: int) -> None:
    buffers = getattr(_CHART_SCRATCH_LOCAL, "buffers", None)
    if buffers and key in buffers:
        dot_r = max(3, calc_thickness + 1)
        cx = int(round(cursor_x + 4))
        m = 10
        cx0 = max(0, cx - dot_r - m)
        cx1 = min(final_w, cx + dot_r + m + 1)
        buffers[key]["prev_cur_box"] = (cx0, 0, cx1, final_h)


def _get_timestamp_gap_limit(timestamps) -> float | None:
    """Cache the nominal inter-sample gap limit for a timestamp timeline (ETAP 3K/3L)."""
    if not timestamps or len(timestamps) <= 2:
        return None
    use_cache = os.getenv("AMD_CHART_GAP_CACHE", "1") != "0"
    if use_cache:
        if hasattr(timestamps, "_gap_limit"):
            return timestamps._gap_limit
        k = (id(timestamps), len(timestamps), timestamps[0], timestamps[-1])
        if k in _TIMESTAMP_GAP_LIMIT_CACHE:
            return _TIMESTAMP_GAP_LIMIT_CACHE[k]
    deltas = [
        (right - left).total_seconds()
        for left, right in zip(timestamps, timestamps[1:])
        if (right - left).total_seconds() > 0
    ]
    gap_limit = max(5.0, sorted(deltas)[len(deltas) // 2] * 3.0) if deltas else None
    if use_cache:
        if len(_TIMESTAMP_GAP_LIMIT_CACHE) >= 128:
            _TIMESTAMP_GAP_LIMIT_CACHE.clear()
        _TIMESTAMP_GAP_LIMIT_CACHE[k] = gap_limit
    return gap_limit


def _window_time_labels(duration_s: float) -> list[str]:
    """Return relative X-axis labels for the current moving window."""
    return [label for _norm, label in generate_nice_relative_time_ticks(duration_s)]


class ChartSplit:
    """ETAP 5K — the split (static + dynamic) representation of a chart.

    Instead of a full 1160x511 RGBA chart built per frame, the chart is split
    into a *static* layer (uploaded to the GPU once per cache invalidation) and
    two small *dynamic* layers (cursor + current value) uploaded per frame.

    ``cursor_local`` / ``value_local`` are the tile top-lefts in the chart
    image coordinate space (0..chart_w+8, 0..final_h) — the exporter adds the
    chart's HUD bbox top-left to get the GPU blend destination.
    """

    __slots__ = (
        "static", "cursor_tile", "cursor_local", "value_tile", "value_local",
        "width", "height", "pad",
    )

    def __init__(self, static, cursor_tile, cursor_local, value_tile, value_local,
                 pad=(0, 0, 0, 0)):
        # (left, top, right, bottom) transparent text margin around the legacy
        # ``(chart_w + 8) x final_h`` chart image; all locals include it.
        self.pad = tuple(pad)
        self.static = static
        self.cursor_tile = cursor_tile
        self.cursor_local = cursor_local
        self.value_tile = value_tile
        self.value_local = value_local
        self.width, self.height = static.size

    @property
    def size(self):
        return (self.width, self.height)


def _resolve_cursor_coords(points, current_index):
    """Resolve cursor (x, y) coordinates from either a (cursor_x, py) tuple or an index."""
    if current_index is None or not points:
        return None
    if isinstance(current_index, (tuple, list)) and len(current_index) == 2:
        return float(current_index[0]), float(current_index[1])
    if isinstance(current_index, int) and 0 <= current_index < len(points):
        return points[current_index]
    return None


def _cursor_tile_bbox(
    points, current_index, plot_y1, plot_y2, calc_thickness,
    offset_x, offset_y, chart_width, chart_height,
):
    """Clipped cursor bbox (line + dot) in chart-image coordinates."""
    coords = _resolve_cursor_coords(points, current_index)
    if coords is None:
        return None
    cursor_x, py = coords
    cursor_x += offset_x
    py += offset_y
    dot_r = max(3, calc_thickness + 1)
    clip_left, clip_top = offset_x, offset_y
    clip_right = offset_x + chart_width
    clip_bottom = offset_y + chart_height
    left = math.floor(cursor_x - dot_r)
    top = min(plot_y1 + offset_y, math.floor(py - dot_r))
    right = math.ceil(cursor_x + dot_r) + 1
    bottom = max(plot_y2 + offset_y + 1, math.ceil(py + dot_r) + 1)
    dst_left, dst_top = max(left, clip_left), max(top, clip_top)
    dst_right, dst_bottom = min(right, clip_right), min(bottom, clip_bottom)
    if dst_right <= dst_left or dst_bottom <= dst_top:
        return None
    return (dst_left, dst_top, dst_right, dst_bottom)


_DOT_TILES_CACHE: dict[tuple, Image.Image] = {}


def _draw_post_paste_cursor(
    image, points, current_index, plot_y1, plot_y2, calc_thickness,
    cursor_color, line_color, offset_x, offset_y, chart_width, chart_height,
):
    """Reproduce the RGBA left by legacy ``paste(chart, mask=chart)``.

    NOTE: the line is drawn DIRECTLY on the image (Pillow's draw.line blend over
    the existing pixels) and only the opaque dot is pasted via an RGBA tile.
    This exact ordering/operation is what 5D/5J validated; do not replace the
    line draw with a tile paste (Pillow's paste with an RGBA mask pre-multiplies
    alpha and would change the output).
    """
    coords = _resolve_cursor_coords(points, current_index)
    if coords is None:
        return
    cursor_x, py = coords
    cursor_x += offset_x
    py += offset_y
    alpha = 200
    post_rgb = tuple((channel * alpha + 127) // 255 for channel in cursor_color)
    post_alpha = (alpha * alpha + 127) // 255
    draw = ImageDraw.Draw(image)
    draw.line(
        (cursor_x, plot_y1 + offset_y, cursor_x, plot_y2 + offset_y),
        fill=(*post_rgb, post_alpha), width=max(2, calc_thickness),
    )
    dot_r = max(3, calc_thickness + 1)
    left = int(math.floor(cursor_x - dot_r))
    top = int(math.floor(py - dot_r))
    right = math.ceil(cursor_x + dot_r) + 1
    bottom = math.ceil(py + dot_r) + 1
    clip_left, clip_top = offset_x, offset_y
    clip_right, clip_bottom = offset_x + chart_width, offset_y + chart_height
    if left >= clip_left and top >= clip_top and right <= clip_right and bottom <= clip_bottom:
        # Fast path: draw directly on target image without intermediate Image allocation
        draw.ellipse(
            (cursor_x - dot_r, py - dot_r, cursor_x + dot_r, py + dot_r),
            fill=(*cursor_color, 255), outline=(*line_color, 255),
        )
    else:
        tile = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
        tile_draw = ImageDraw.Draw(tile)
        tile_draw.ellipse(
            (cursor_x - dot_r - left, py - dot_r - top,
             cursor_x + dot_r - left, py + dot_r - top),
            fill=(*cursor_color, 255), outline=(*line_color, 255),
        )
        dst_left, dst_top = max(left, clip_left), max(top, clip_top)
        dst_right, dst_bottom = min(right, clip_right), min(bottom, clip_bottom)
        if dst_right > dst_left and dst_bottom > dst_top:
            clipped = tile.crop((
                dst_left - left, dst_top - top, dst_right - left, dst_bottom - top,
            ))
            image.paste(clipped, (dst_left, dst_top), clipped)


def _clip_tile(tile, local, clip_w, clip_h):
    """Clip a dynamic tile to the chart image bounds ``[0, clip_w) x [0, clip_h)``.

    The value text stroke can extend above the chart top (negative y) or past
    the right edge; the legacy full-image render clips those pixels away.  The
    GPU blend (and the CPU reconstruction) must reproduce that clip, so the
    tile is cropped here and its local offset is re-anchored at the chart
    origin (never negative).
    """
    if tile is None:
        return None, (0, 0)
    lx, ly = local
    x0, y0 = max(0, lx), max(0, ly)
    x1, y1 = min(clip_w, lx + tile.width), min(clip_h, ly + tile.height)
    if x1 <= x0 or y1 <= y0:
        return None, (0, 0)
    cropped = tile.crop((x0 - lx, y0 - ly, x1 - lx, y1 - ly))
    return cropped, (x0, y0)


_UNIT_SPLIT_RE = re.compile(r"^(.*[0-9\-])(\s*)([^\d\s][^\d]*)$", re.S)
_TEXT_PROBE = None


def _text_probe():
    global _TEXT_PROBE
    if _TEXT_PROBE is None:
        _TEXT_PROBE = ImageDraw.Draw(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
    return _TEXT_PROBE


def _split_value_unit(v_str, unit, show_units):
    """Split a formatted value into ``(number, separator, unit)``.

    The unit is only separated when units are shown; an empty unit means the
    string is drawn as one piece (legacy ink).
    """
    if not show_units or not v_str:
        return v_str, "", ""
    unit = str(unit or "")
    for cand in (unit, unit.upper()):
        if cand and v_str.endswith(cand) and len(v_str) > len(cand):
            head = v_str[:-len(cand)]
            body = head.rstrip()
            return body, head[len(body):], cand
    m = _UNIT_SPLIT_RE.match(v_str)
    if m:
        return m.group(1), m.group(2), m.group(3)
    return v_str, "", ""


def _chart_text_parts(v_str, cfg, unit, font, chart_w, chart_h, tox, toy, canvas_w, canvas_h):
    """Draw origins of the current value text in chart-image coordinates.

    Returns ``[(text, x, y), ...]``.  The value keeps the legacy right-aligned
    anchor (``chart_w - width + Pos X``, ``Pos Y``).  ``Unit X/Y`` are fractions
    of the canvas width/height (RTX layout contract) and move only the
    unit; with both at zero the value and unit are one string, byte-identical
    to the legacy render.
    """
    show_units = bool(cfg.get("show_units", True))
    udx, udy = chart_unit_offsets(cfg, canvas_w, canvas_h)
    probe = _text_probe()
    if not v_str:
        # Value hidden, units shown: the unit stays on its configured position.
        if cfg.get("show_value", True) or not show_units or not unit:
            return []
        unit = str(unit)
        uw = probe.textbbox((0, 0), unit, font=font)[2]
        return [(unit, chart_w - uw + tox + udx, toy + udy)]
    vw = probe.textbbox((0, 0), v_str, font=font)[2]
    x0, y0 = chart_w - vw + tox, toy
    if not (udx or udy):
        return [(v_str, x0, y0)]
    number, sep, suffix = _split_value_unit(v_str, unit, show_units)
    if not suffix:
        return [(v_str, x0, y0)]
    advance = int(round(probe.textlength(number + sep, font=font)))
    return [(number, x0, y0), (suffix, x0 + advance + udx, y0 + udy)]


def _parts_ink_bbox(parts, font, outline):
    """Stroke-inclusive union bbox of text parts, or ``None`` when empty."""
    probe = _text_probe()
    box = None
    for text, x, y in parts:
        if not text:
            continue
        l, t, r, b = probe.textbbox((x, y), text, font=font, stroke_width=outline)
        box = (l, t, r, b) if box is None else (
            min(box[0], l), min(box[1], t), max(box[2], r), max(box[3], b))
    return box


def _chart_text_padding(v_str, label, cfg, unit, font, outline,
                        chart_w, chart_h, final_h, tox, toy, canvas_w, canvas_h):
    """Transparent margin the chart image needs so the title, value and unit
    are never cut at the chart rectangle.

    Returns ``((left, top, right, bottom), text_in_legacy_zone)``.  The margin
    is derived from a fixed-width sample of the value (at least six ``8``
    characters) so it depends on the configuration only and stays constant
    while the value changes.  All four margins are even so the chart body
    stays on exactly the same canvas pixels.
    """
    number, sep, suffix = _split_value_unit(
        v_str, unit, bool(cfg.get("show_units", True)))
    sample = ("8" * max(6, len(number)) + sep + suffix) if v_str else ""
    key = _static_cache_key(
        "chart_text_pad_v1", str(getattr(font, "path", "")),
        int(getattr(font, "size", 0)), outline, chart_w, chart_h, final_h,
        tox, toy, label, sample, v_str, str(unit or ""), canvas_w, canvas_h,
        bool(cfg.get("show_value", True)), bool(cfg.get("show_units", True)),
        float(cfg.get("unit_offset_x", 0.0) or 0.0),
        float(cfg.get("unit_offset_y", 0.0) or 0.0),
    )
    cached = _STATIC_CACHE.get(key)
    if cached is not None:
        return cached
    value_parts = _chart_text_parts(
        sample, cfg, unit, font, chart_w, chart_h, tox, toy, canvas_w, canvas_h)
    parts = list(value_parts) + _chart_text_parts(
        v_str, cfg, unit, font, chart_w, chart_h, tox, toy, canvas_w, canvas_h)
    if label:
        parts.append((label, 4 + tox, outline + toy))
    box = _parts_ink_bbox(parts, font, outline)
    width = chart_w + 8
    if box is None:
        pad = (0, 0, 0, 0)
    else:
        # Every margin is even: the compositor places the image with
        # round(centre - size / 2), and only an even shift is immune to
        # half-pixel (banker's) rounding flips of the chart body.
        px = max(0, -box[0], box[2] - width)
        py = max(0, -box[1], box[3] - final_h)
        px, py = px + px % 2, py + py % 2
        pad = (px, py, px, py)
    # Is the value text inside the legacy header restore zone (right half,
    # above the plot)?  Only then may the worker scratch buffer be reused.
    vbox = _parts_ink_bbox(value_parts, font, outline)
    in_zone = vbox is None or (
        vbox[0] >= width // 2 and vbox[1] >= 0
        and vbox[2] <= width and vbox[3] <= final_h - chart_h - 4)
    result = (pad, bool(in_zone and not any(pad)))
    _STATIC_CACHE[key] = result
    return result


def _draw_value_text_parts(image, parts, font, text_color, outline, dx, dy):
    """Draw value/unit parts on ``image`` shifted by ``(dx, dy)``.

    One implementation for the full chart image and the split value tile, so
    preview, CPU and GPU-split exports place the text on identical pixels.
    """
    draw = ImageDraw.Draw(image)
    for text, x, y in parts:
        if not text:
            continue
        if _DYNAMIC_LAYER_CACHE_ENABLED:
            masks = _render_value_text_masks(text, font, text_color, outline)
            if masks is None:
                continue
            stroke_mask, fill_mask, sl, st, _vw = masks
            pos = (x + sl + dx, y + st + dy)
            draw.bitmap(pos, stroke_mask, fill=(0, 0, 0, 255))
            draw.bitmap(pos, fill_mask, fill=text_color)
        else:
            draw.text(
                (x + dx, y + dy), text, font=font, fill=text_color,
                stroke_width=outline, stroke_fill=(0, 0, 0, 255),
            )


def _render_value_text_tile(
    final_static, static_key, parts, font, text_color, outline, pad_l, pad_t,
):
    """Current value/unit as a tile pre-composited over the static chart.

    Returns ``(tile, (left, top))`` in (padded) chart-image coordinates.  The
    GPU *replaces* the tile region, so the tile carries the static pixels under
    the text - a unit moved over the plot or the title never punches a hole.
    """
    box = _parts_ink_bbox(parts, font, outline)
    if box is None:
        return None, (0, 0)
    left = max(0, box[0] + pad_l)
    top = max(0, box[1] + pad_t)
    right = min(final_static.width, box[2] + pad_l)
    bottom = min(final_static.height, box[3] + pad_t)
    if right <= left or bottom <= top:
        return None, (0, 0)
    key = None
    if compose_5q_optimized() and static_key is not None:
        # ETAP 5Q: value-keyed tile cache (same static + same text => same tile).
        key = _static_cache_key(
            "value_text_tile_v2", static_key, tuple(parts),
            str(getattr(font, "path", "")), int(getattr(font, "size", 0)),
            text_color, outline, pad_l, pad_t, _DYNAMIC_LAYER_CACHE_ENABLED,
        )
        cached = _STATIC_CACHE.get(key)
        if cached is not None:
            return cached
    tile = final_static.crop((left, top, right, bottom))
    _draw_value_text_parts(
        tile, parts, font, text_color, outline, pad_l - left, pad_t - top)
    result = (tile, (left, top))
    if key is not None:
        _STATIC_CACHE[key] = result
    return result


def _pad_center_shift(pad, rotation):
    """Centre shift that keeps the chart body in place after padding.

    ``pad`` is in unrotated image space; the compositor rotates the image
    counter-clockwise (Pillow ``ROTATE_90``) around its centre.
    """
    dx = (pad[2] - pad[0]) // 2
    dy = (pad[3] - pad[1]) // 2
    rotation = int(rotation or 0) % 360
    if rotation == 90:
        return dy, -dx
    if rotation == 180:
        return -dx, -dy
    if rotation == 270:
        return -dy, dx
    return dx, dy


def chart_unit_offsets(cfg, canvas_w, canvas_h):
    """Unit X / Unit Y of the Text tab in canvas pixels (same scale as text.py)."""
    try:
        return (int(round(float(cfg.get("unit_offset_x", 0.0) or 0.0) * canvas_w)),
                int(round(float(cfg.get("unit_offset_y", 0.0) or 0.0) * canvas_h)))
    except (TypeError, ValueError):
        return 0, 0


def split_value_unit(v_str, unit):
    """``"85 rpm"`` -> ``("85 ", "rpm")``; ``(v_str, "")`` when the text carries no unit."""
    unit = str(unit or "")
    if not v_str or not unit or not v_str.endswith(unit) or len(v_str) <= len(unit):
        return v_str, ""
    return v_str[:-len(unit)], unit


def value_unit_layout(v_str, unit, font, chart_w, tox, toy, unit_dx, unit_dy):
    """Draw origins of the chart value text inside the chart image (width ``chart_w + 8``).

    Returns ``[(text, x, y), ...]``.  Without a unit offset this is the single legacy string,
    right-aligned at ``chart_w + tox``.  With Unit X/Y the number keeps exactly that position and
    the unit is a second string moved by the offset from where it would otherwise follow.
    """
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
    x0 = chart_w - probe.textbbox((0, 0), v_str, font=font)[2] + tox
    head, tail = split_value_unit(v_str, unit) if (unit_dx or unit_dy) else (v_str, "")
    if not tail:
        return [(v_str, x0, toy)]
    advance = int(round(probe.textlength(head, font=font)))
    return [(head.rstrip(), x0, toy), (tail, x0 + advance + unit_dx, toy + unit_dy)]


def text_overflow_padding(pieces, font, outline, width, height):
    """Symmetric (pad_x, pad_y) that keeps every glyph of ``pieces`` inside the image.

    Decided on the glyph boxes without the stroke, so the legacy layout (value on the top edge,
    its stroke clipped by a few rows) needs no padding and stays pixel-identical; when padding
    is needed it also covers the stroke.
    """
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
    over_x = over_y = 0
    for text, x, y in pieces:
        left, top, right, bottom = probe.textbbox((x, y), text, font=font)
        over_x = max(over_x, -left, right - width)
        over_y = max(over_y, -top, bottom - height)
    extra = int(outline) + 1
    return (over_x + extra if over_x > 0 else 0), (over_y + extra if over_y > 0 else 0)




def _render_value_text_masks(v_str, font, text_color, outline):
    """Return cached L masks reproducing direct Pillow text drawing.

    Applying the stroke mask first and the fill mask second through
    ``ImageDraw.bitmap`` matches ``ImageDraw.text`` replacement semantics,
    including antialiased edge alpha.  A transparent RGBA tile composed with
    ``alpha_composite`` does not have that parity and is intentionally not used.
    """
    if not v_str:
        return None
    state = _value_mask_cache_state()
    font_identity = (
        str(getattr(font, "path", "")),
        int(getattr(font, "size", 0)),
        type(font).__module__, type(font).__qualname__,
    )
    key = (
        "value_text_masks", v_str, font_identity, int(outline),
        tuple(text_color), "direct_top_left_v1",
    )
    cached = state["masks"].get(key)
    if cached is not None:
        state["hits"] += 1
        return cached

    state["misses"] += 1
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
    vw = probe.textbbox((0, 0), v_str, font=font)[2]
    sl, st, sr, sb = probe.textbbox(
        (0, 0), v_str, font=font, stroke_width=outline,
    )
    width = max(1, sr - sl)
    height = max(1, sb - st)
    stroke_mask = Image.new("L", (width, height), 0)
    fill_mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(stroke_mask).text(
        (-sl, -st), v_str, font=font, fill=255,
        stroke_width=outline, stroke_fill=255,
    )
    ImageDraw.Draw(fill_mask).text(
        (-sl, -st), v_str, font=font, fill=255,
    )
    cached = (stroke_mask, fill_mask, sl, st, vw)
    if len(state["masks"]) >= 128:
        state["masks"].clear()
    state["masks"][key] = cached
    return cached


def _render_chart_indicator(
    canvas_w, canvas_h, layout, font_path, key, value, unit, label,
    cfg, min_dim, outline, fs, font, val_min, val_max, ticks, thickness, size_px, ss,
    history_data=None, current_position=None, formatted_val=None,
    split_mode=False, target_dt=None,
):
    """Render a chart-form indicator."""
    from src.sc_h_env import sc_h_env

    if sc_h_env("CHARTS_FROZEN") == "1":
        if not hasattr(_render_chart_indicator, "_frozen_cache"):
            _render_chart_indicator._frozen_cache = {}
        if key in _render_chart_indicator._frozen_cache:
            return _render_chart_indicator._frozen_cache[key]

    profiler = get_overlay_profiler()
    time_labels = None
    chart_vals = None
    timestamps = None
    if isinstance(history_data, dict):
        chart_vals = history_data.get("values", [])
        time_labels = history_data.get("time_labels")
        timestamps = history_data.get("timestamps")
    elif isinstance(history_data, list):
        chart_vals = history_data
        timestamps = getattr(history_data, "timestamps", None)

    if not chart_vals:
        chart_vals = [value, value]

    chart_w = size_px
    chart_h = max(40, int(chart_w * 0.4))

    # ETAP 8M.7: Prevent outer widget from overflowing the canvas bottom/top edges.
    # Strategy: fixed widget outer geometry + plot area shrink (reduce chart_h).
    # Center placement: paste_y = round(center_y - final_h / 2), final_h = chart_h + margin_top + 4.
    import math
    _margin_top_est = (fs + 8) if label else 0
    _center_y = s(cfg.get("y", 50.0), canvas_h)
    _center_x = s(cfg.get("x", 50.0), canvas_w)
    _max_full_h = 2 * min(_center_y, canvas_h - _center_y)
    _max_chart_h = max(20, _max_full_h - _margin_top_est - 4)
    if chart_h > _max_chart_h:
        chart_h = max(20, _max_chart_h)

    custom_color = parse_hex_color(cfg.get("chart_color", ""))
    if custom_color:
        line_clr = custom_color
    else:
        line_clr = get_chart_color(key)

    chart_fill_alpha = int(cfg.get("fill_alpha", 40))
    chart_fill_color = parse_hex_color(cfg.get("fill_color", ""))

    # Grid
    show_grid = bool(cfg.get("show_grid", True))
    grid_rgba = None
    if show_grid:
        grid_color_hex = cfg.get("grid_color", "#444444")
        gc = parse_hex_color(grid_color_hex)
        if gc:
            grid_rgba = (gc[0], gc[1], gc[2], 60)

    line_width = int(cfg.get("line_width", cfg.get("thickness", 2)))
    custom_min = float(cfg["min_val"]) if "min_val" in cfg else None
    custom_max = float(cfg["max_val"]) if "max_val" in cfg else None
    label_count = int(cfg.get("label_count", 2))
    label_units = bool(cfg.get("label_units", False))
    show_average = bool(cfg.get("show_average", False))
    if key in ("iso_text", "exposure_text", "temp_text", "atemp_text", "power_text", "hr_text", "cad_text", "battery_text") or key.startswith("fit_") or unit == "%":
        legacy_decimal_default = 0
    else:
        legacy_decimal_default = 1
    decimal_places = resolve_decimal_places(cfg, legacy_decimal_default, field=key)

    # label_font_size (Właściwości) → pixel size, clamped to fit the chart
    lfs = cfg.get("label_font_size")
    if lfs:
        label_fs_px = max(7, int(s(float(lfs), min_dim)))
        label_fs_px = min(label_fs_px, max(8, chart_h // 2))
    else:
        label_fs_px = 0

    show_x_axis_values = bool(cfg.get("show_x_axis_values", True))
    show_y_axis_values = bool(cfg.get("show_y_axis_values", True))

    graph_kwargs = dict(
        line_color=line_clr, line_thickness=max(1, line_width),
        fill_alpha=chart_fill_alpha, fill_color=chart_fill_color,
        show_axes=True, grid_color=grid_rgba, time_labels=time_labels,
        supersample=1, custom_min_val=custom_min, custom_max_val=custom_max,
        label_count=label_count, label_units=label_units, unit=unit,
        show_average=show_average, label_font_size=label_fs_px,
        font_path=font_path,
        show_x_axis_values=show_x_axis_values,
        show_y_axis_values=show_y_axis_values,
        # Chart structure follows the indicator's general font system.  The
        # configurable label size remains available; otherwise use the same
        # scaled font size as the indicator header/value.
        axis_font_size=label_fs_px or fs,
        axis_outline=outline,
        decimal_places=decimal_places,
    )
    try:
        if hasattr(get_history_chart_background, "__code__") and "decimal_places" in get_history_chart_background.__code__.co_varnames:
            graph_kwargs["decimal_places"] = decimal_places
    except Exception:
        pass
    optimized_static = key in _FINAL_STATIC_CHART_KEYS
    chart_start_dt = getattr(history_data, "chart_start_dt", None)
    chart_end_dt = getattr(history_data, "chart_end_dt", None)
    t_start = chart_start_dt or (timestamps[0] if timestamps else None)
    t_end = chart_end_dt or (timestamps[-1] if timestamps else None)
    time_scope = getattr(history_data, "time_scope", cfg.get("chart_time_scope", "activity"))
    if (
        time_scope == "window"
        and t_start is not None and t_end is not None
    ):
        try:
            window_duration_s = max(0.0, (t_end - t_start).total_seconds())
            graph_kwargs["time_labels"] = generate_nice_relative_time_ticks(
                window_duration_s,
            )
        except (AttributeError, TypeError):
            pass
    elif (
        time_scope in ("activity", "video")
        and t_start is not None and t_end is not None
    ):
        try:
            duration_s = max(1.0, (t_end - t_start).total_seconds())
            graph_kwargs["time_labels"] = generate_nice_time_ticks(duration_s)
        except (AttributeError, TypeError):
            pass
    prefix_dynamic = bool(
        optimized_static and timestamps and target_dt is not None
        and t_start is not None and t_end is not None
        and time_scope == "window"
    )
    graph_started = time.perf_counter()
    if prefix_dynamic:
        bg_img, points, plot_y1, plot_y2, calc_thickness, bg_key = (
            get_history_chart_prefix_background(
                chart_vals, target_dt, chart_w, chart_h, **graph_kwargs
            )
        )
    else:
        bg_img, points, plot_y1, plot_y2, calc_thickness, bg_key = (
            get_history_chart_background(chart_vals, chart_w, chart_h, **graph_kwargs)
        )

    ci = None

    pos = None
    align_start = t_start
    align_end = t_end
    if timestamps and len(timestamps) >= 1 and target_dt is not None and t_start is not None and t_end is not None:
        sample_tz = timestamps[0].tzinfo
        aligned_target = target_dt
        if getattr(history_data, "skip_pauses", False) and getattr(history_data, "active_time_mapper", None) is not None:
            from datetime import timedelta
            from src.telemetry_resolver import _map_wall_to_seconds
            mapper = history_data.active_time_mapper
            base = getattr(history_data, "base_start_dt", None) or timestamps[0]
            sec = _map_wall_to_seconds(mapper, target_dt)
            if sec is not None:
                aligned_target = base + timedelta(seconds=sec)
        if sample_tz is None and aligned_target.tzinfo is not None:
            aligned_target = aligned_target.replace(tzinfo=None)
        elif sample_tz is not None and aligned_target.tzinfo is None:
            from datetime import timezone
            aligned_target = aligned_target.replace(tzinfo=timezone.utc)

        if sample_tz is None:
            if align_start.tzinfo is not None:
                align_start = align_start.replace(tzinfo=None)
            if align_end.tzinfo is not None:
                align_end = align_end.replace(tzinfo=None)
        else:
            if align_start.tzinfo is None:
                align_start = align_start.replace(tzinfo=timezone.utc)
            if align_end.tzinfo is None:
                align_end = align_end.replace(tzinfo=timezone.utc)

        if align_end > align_start:
            pos = (aligned_target - align_start).total_seconds() / (align_end - align_start).total_seconds()
            pos = max(0.0, min(1.0, pos))
    elif current_position is not None:
        pos = max(0.0, min(1.0, current_position))

    if pos is not None and points:
        if (
            timestamps
            and len(timestamps) == len(points)
            and align_start is not None
            and align_end is not None
            and align_end > align_start
        ):
            norm_0 = max(0.0, min(1.0, (timestamps[0] - align_start).total_seconds() / (align_end - align_start).total_seconds()))
            norm_last = max(0.0, min(1.0, (timestamps[-1] - align_start).total_seconds() / (align_end - align_start).total_seconds()))
            if norm_last > norm_0:
                plot_w_span = (points[-1][0] - points[0][0]) / (norm_last - norm_0)
                plot_x1_base = points[0][0] - norm_0 * plot_w_span
                cursor_x = plot_x1_base + pos * plot_w_span
            else:
                cursor_x = points[0][0]
        else:
            cursor_x = points[0][0] + pos * (points[-1][0] - points[0][0])

        if timestamps and len(timestamps) == len(points) and target_dt is not None:
            from bisect import bisect_right
            idx = bisect_right(timestamps, aligned_target) - 1
            if prefix_dynamic:
                # The progressive-reveal renderer never borrows a value from
                # the first sample after current time. Between samples (and
                # inside a gap) the marker stays at the fixed timeline X for
                # current time and uses the last visible sample's Y.
                if idx < 0:
                    ci = None
                    py = None
                else:
                    py = points[min(idx, len(points) - 1)][1]
            elif idx < 0:
                py = points[0][1]
            elif idx >= len(points) - 1:
                py = points[-1][1]
            else:
                dt0, dt1 = timestamps[idx], timestamps[idx + 1]
                if sample_tz is None:
                    if dt0.tzinfo is not None:
                        dt0 = dt0.replace(tzinfo=None)
                    if dt1.tzinfo is not None:
                        dt1 = dt1.replace(tzinfo=None)
                else:
                    if dt0.tzinfo is None:
                        dt0 = dt0.replace(tzinfo=timezone.utc)
                    if dt1.tzinfo is None:
                        dt1 = dt1.replace(tzinfo=timezone.utc)
                dt_span = (dt1 - dt0).total_seconds()
                gap_limit = _get_timestamp_gap_limit(timestamps)
                if (
                    dt_span > 0 and (gap_limit is None or dt_span <= gap_limit)
                    and chart_vals[idx] is not None and chart_vals[idx + 1] is not None
                ):
                    frac = max(0.0, min(1.0, (aligned_target - dt0).total_seconds() / dt_span))
                    py = points[idx][1] + frac * (points[idx + 1][1] - points[idx][1])
                else:
                    py = points[idx][1]
        else:
            idx = int(round(pos * (len(points) - 1)))
            idx = max(0, min(len(points) - 1, idx))
            py = points[idx][1]

        if py is not None:
            ci = (cursor_x, py)

    if not optimized_static:
        chart_img = generate_history_chart(
            chart_vals, chart_w, chart_h, current_index=ci,
            cursor_color=(255, 255, 255), **graph_kwargs,
        )
    else:
        chart_img = None
    profiler.record(
        "graph.history_chart_total",
        (time.perf_counter() - graph_started) * 1000.0,
    )

    margin_top = fs + 8 + outline if label else 0
    final_h = chart_h + margin_top + 4

    text_color_rgb = parse_hex_color(cfg.get("text_color", "#FFFFFF")) or (255, 255, 255)
    text_color = (text_color_rgb[0], text_color_rgb[1], text_color_rgb[2], 255)

    tox = int(round(cfg.get("text_offset_x", 0.0) * chart_w))
    toy = int(round(cfg.get("text_offset_y", 0.0) * chart_h))
    v_str = formatted_val if formatted_val is not None else (
        f"{value:.{decimal_places}f} {unit}".strip()
        if value is not None else f"-- {unit}".strip()
    )

    from src.indicators.helpers import _STATIC_CACHE, _static_cache_key, load_font
    if font is None:
        font = load_font(font_path, max(8, int(fs)))
    # Text geometry: the title/value/unit may be positioned outside the legacy
    # chart rectangle (Pos X/Y, Unit X/Y).  Grow the image by a transparent
    # margin instead of clipping the text; the chart body keeps its pixels.
    (pad_l, pad_t, pad_r, pad_b), text_in_legacy_zone = _chart_text_padding(
        v_str, label, cfg, unit, font, outline, chart_w, chart_h, final_h, tox, toy, canvas_w, canvas_h)
    value_parts = _chart_text_parts(
        v_str, cfg, unit, font, chart_w, chart_h, tox, toy, canvas_w, canvas_h)
    img_w = chart_w + 8 + pad_l + pad_r
    img_h = final_h + pad_t + pad_b
    body_x = 4 + pad_l
    body_y = margin_top + pad_t
    hdr_key = _static_cache_key("chart_hdr", img_w, img_h, pad_l, pad_t, label, font_path, fs, outline, text_color, tox, toy)
    hdr_img = _STATIC_CACHE.get(hdr_key)
    if hdr_img is None:
        hdr_img = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
        if label:
            d_hdr = ImageDraw.Draw(hdr_img)
            d_hdr.text(
                (body_x + tox, outline + toy + pad_t), label, font=font,
                fill=text_color,
                stroke_width=outline, stroke_fill=(0, 0, 0, 255),
            )
        _STATIC_CACHE[hdr_key] = hdr_img

    assembly_started = time.perf_counter()
    if optimized_static:
        final_key = (
            "final_static_chart", bg_key, hdr_key, img_w, img_h,
            body_x, body_y,
        )
        if prefix_dynamic:
            # The chart history is intentionally dynamic in this stage.  Keep
            # the immutable header cache, but assemble the current prefix for
            # this frame so a previous frame can never expose future points.
            static_started = time.perf_counter()
            static_alpha_bbox = get_chart_static_alpha_bbox(bg_key)
            buffer_key = (
                "prefix_static_buffer", hdr_key, bg_key,
                chart_w, chart_h, img_h, body_x, body_y,
                static_alpha_bbox,
            )
            prefix_buffers = _prefix_static_buffers()
            final_static = prefix_buffers.get(buffer_key)
            if final_static is None:
                final_static = hdr_img.copy()
                prefix_buffers[buffer_key] = final_static
            else:
                # The immutable axes geometry proves that all dynamic prefix
                # pixels are confined to this ROI.  Clear only that ROI before
                # restoring it; no per-frame getbbox or pixel scan is needed.
                if static_alpha_bbox is None:
                    final_static.paste(
                        (0, 0, 0, 0),
                        (body_x, body_y, body_x + chart_w, body_y + chart_h),
                    )
                else:
                    bx0, by0, bx1, by1 = static_alpha_bbox
                    final_static.paste(
                        (0, 0, 0, 0),
                        (body_x + bx0, body_y + by0, body_x + bx1, body_y + by1),
                    )
            if static_alpha_bbox is None:
                final_static.paste(bg_img, (body_x, body_y), bg_img)
            else:
                bx0, by0, bx1, by1 = static_alpha_bbox
                bg_roi = bg_img.crop(static_alpha_bbox)
                final_static.paste(
                    bg_roi, (body_x + bx0, body_y + by0), bg_roi,
                )
            if len(prefix_buffers) > 50:
                prefix_buffers.clear()
            profiler.record(
                "graph.prefix_static_build",
                (time.perf_counter() - static_started) * 1000.0,
            )
        else:
            final_static = _FINAL_STATIC_CHART_CACHE.get(final_key)
            if final_static is None:
                static_started = time.perf_counter()
                final_static = hdr_img.copy()
                final_static.paste(bg_img, (body_x, body_y), bg_img)
                if len(_FINAL_STATIC_CHART_CACHE) > 50:
                    _FINAL_STATIC_CHART_CACHE.clear()
                _FINAL_STATIC_CHART_CACHE[final_key] = final_static
                profiler.record(
                    "graph.final_static_build",
                    (time.perf_counter() - static_started) * 1000.0,
                )
        v_str = formatted_val if formatted_val is not None else (
            f"{value:.{decimal_places}f} {unit}".strip()
            if value is not None else f"-- {unit}".strip()
        )
        # A detached unit must not replace a rectangle spanning unrelated HUD widgets.
        # The reference-asset capture consumes these tiles off-canvas and opts in explicitly.
        if split_mode and not prefix_dynamic and (len(value_parts) <= 1 or cfg.get("_chart_capture_split", False)):
            # ETAP 5K: hand the exporter a static layer + two small dynamic
            # tiles instead of a full per-frame chart image.  No final_static
            # copy, no full tobytes, no full 1160x511 texture upload.
            #
            # The dynamic tiles are pre-composited over the static on the CPU
            # (cursor line/dot drawn onto a static crop, value text onto the
            # transparent header) and the GPU *replaces* their region in the
            # HUD canvas after blending the static — Pillow's draw/paste blends
            # are not identical to the GPU's straight-alpha "over", so a
            # separate transparent overlay could never be pixel-exact.  These
            # tiles ARE the exact final-chart pixels of their regions.
            cursor_started = time.perf_counter()
            cursor_bbox = _cursor_tile_bbox(
                points, ci, plot_y1, plot_y2, calc_thickness,
                body_x, body_y, chart_w, chart_h,
            )
            if cursor_bbox is None:
                cursor_tile = None
                cursor_local = (0, 0)
            else:
                clx, cly, crx, cry = cursor_bbox
                cursor_tile = final_static.crop((clx, cly, crx, cry))
                _draw_post_paste_cursor(
                    cursor_tile, points, ci, plot_y1, plot_y2, calc_thickness,
                    (255, 255, 255), line_clr, body_x - clx, body_y - cly,
                    chart_w, chart_h,
                )
                cursor_local = (clx, cly)
            profiler.record(
                "graph.current_cursor",
                (time.perf_counter() - cursor_started) * 1000.0,
            )
            labels_started = time.perf_counter()
            value_base = final_static
            if ci is not None:
                value_base = final_static.copy()
                _draw_post_paste_cursor(value_base, points, ci, plot_y1, plot_y2, calc_thickness,
                                        (255, 255, 255), line_clr, body_x, body_y, chart_w, chart_h)
            value_tile, (v_left, v_top) = _render_value_text_tile(
                value_base, None, value_parts, font, text_color,
                outline, pad_l, pad_t,
            )
            profiler.record(
                "graph.dynamic_labels",
                (time.perf_counter() - labels_started) * 1000.0,
            )
            # Clip dynamic tiles to the chart image bounds so the GPU never
            # writes outside the chart bbox (the legacy render clips the value
            # stroke above the chart top).
            cursor_tile, cursor_local = _clip_tile(
                cursor_tile, cursor_local, img_w, img_h)
            value_tile, (v_left, v_top) = _clip_tile(
                value_tile, (v_left, v_top), img_w, img_h)
            profiler.record(
                "graph.background_and_chart_composite",
                (time.perf_counter() - assembly_started) * 1000.0,
            )
            split = ChartSplit(
                final_static,
                cursor_tile, cursor_local,
                value_tile, (v_left, v_top),
                pad=(pad_l, pad_t, pad_r, pad_b),
            )
            _final_w = chart_w + 8
            _min_ry = int(math.ceil(final_h / 2.0))
            _max_ry = canvas_h - int(math.ceil(final_h / 2.0))
            _effective_ry = min(_max_ry, max(_min_ry, _center_y)) if _max_ry >= _min_ry else canvas_h // 2
            _min_rx = int(math.ceil(_final_w / 2.0))
            _max_rx = canvas_w - int(math.ceil(_final_w / 2.0))
            _effective_rx = min(_max_rx, max(_min_rx, _center_x)) if _max_rx >= _min_rx else canvas_w // 2
            _pdx, _pdy = _pad_center_shift(
                (pad_l, pad_t, pad_r, pad_b), cfg.get("rotation", 0))
            return split, _effective_rx + _pdx, _effective_ry + _pdy, None
        # The worker scratch only restores the legacy header text zone; text
        # positioned elsewhere must start from a clean copy (no ghosting).
        use_scratch = _is_chart_fastpath_enabled(key) and text_in_legacy_zone
        if use_scratch:
            final_img = _get_worker_scratch_chart(key, final_static, margin_top)
        else:
            final_img = final_static.copy()
        cursor_started = time.perf_counter()
        _draw_post_paste_cursor(
            final_img, points, ci, plot_y1, plot_y2, calc_thickness,
            (255, 255, 255), line_clr, body_x, body_y, chart_w, chart_h,
        )
        if use_scratch and ci is not None:
            _record_worker_scratch_cursor(key, ci[0], calc_thickness, chart_w + 8, final_h)
        profiler.record(
            "graph.current_cursor",
            (time.perf_counter() - cursor_started) * 1000.0,
        )
    else:
        final_img = hdr_img.copy()
        final_img.paste(chart_img, (body_x, body_y), chart_img)
    profiler.record(
        "graph.background_and_chart_composite",
        (time.perf_counter() - assembly_started) * 1000.0,
    )
    if value_parts:
        labels_started = time.perf_counter()
        _draw_value_text_parts(
            final_img, value_parts, font, text_color, outline, pad_l, pad_t)
        profiler.record(
            "graph.dynamic_labels",
            (time.perf_counter() - labels_started) * 1000.0,
        )

    _final_w = chart_w + 8
    _min_ry = int(math.ceil(final_h / 2.0))
    _max_ry = canvas_h - int(math.ceil(final_h / 2.0))
    _effective_ry = min(_max_ry, max(_min_ry, _center_y)) if _max_ry >= _min_ry else canvas_h // 2
    _min_rx = int(math.ceil(_final_w / 2.0))
    _max_rx = canvas_w - int(math.ceil(_final_w / 2.0))
    _effective_rx = min(_max_rx, max(_min_rx, _center_x)) if _max_rx >= _min_rx else canvas_w // 2
    _pdx, _pdy = _pad_center_shift(
        (pad_l, pad_t, pad_r, pad_b), cfg.get("rotation", 0))
    ret = (final_img, _effective_rx + _pdx, _effective_ry + _pdy, None)
    if sc_h_env("CHARTS_FROZEN") == "1":
        if not hasattr(_render_chart_indicator, "_frozen_cache"):
            _render_chart_indicator._frozen_cache = {}
        _render_chart_indicator._frozen_cache[key] = ret
    return ret
