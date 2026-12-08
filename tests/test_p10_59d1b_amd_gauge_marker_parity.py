"""P10.59D1b regression tests: preview vs export parity for gauge needle and centre marker."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from src.ffmpeg.amd_native_exporter import (
    _merge_tile_rects,
    _support_to_tile_rect,
    _union_tile_rects,
)
from src.indicators.compositor import compose_overlay
from src.indicators.gauge import (
    _gauge_ticks,
    clear_gauge_cache,
    get_gauge_dynamic_info,
    resolve_gauge_marker_radius_px,
    resolve_gauge_needle_render_widths_px,
)


ROOT = Path(__file__).resolve().parents[1]


def _default_speed_gauge_cfg() -> dict:
    layout = json.loads((ROOT / "def_layout.json").read_text(encoding="utf-8"))
    return dict(layout["indicators"]["speed_text"])


def _measure_red_widths(img, cfg: dict, min_dim: int, speed_kmh: float) -> tuple[float, float, float]:
    arr = np.asarray(img)
    cx, cy = img.width // 2, img.height // 2
    dmin, dmax, *_ = _gauge_ticks(0.0, float(cfg.get("max_val", 30.0)), int(cfg.get("ticks", 20)))
    frac = max(0.0, min(1.0, (speed_kmh - dmin) / (dmax - dmin))) if dmax > dmin else 0.0
    ang = math.radians(float(cfg.get("start_angle", 180)) + float(cfg.get("sweep_angle", 180)) * frac)
    ca, sa = math.cos(ang), math.sin(ang)
    pdx, pdy = -sa, ca

    size_px = int(round(float(cfg.get("size", 15.0)) / 100.0 * min_dim))
    r_in = max(1, int(size_px * 2 * 0.05))
    r_out = max(2, int(size_px * float(cfg.get("needle_length", 0.8))))

    def w_at(dist: float) -> float:
        px0, py0 = cx + ca * dist, cy + sa * dist
        # Integrate fractional alpha along the perpendicular (red channel dominant) to avoid 1 px rounding jitter.
        ts = np.linspace(-60.0, 60.0, 1201)
        dt = float(ts[1] - ts[0])
        xs_f = px0 + pdx * ts
        ys_f = py0 + pdy * ts
        cov = 0.0
        for xf, yf in zip(xs_f, ys_f):
            x0 = int(math.floor(xf))
            y0 = int(math.floor(yf))
            if 0 <= x0 < img.width - 1 and 0 <= y0 < img.height - 1:
                fx, fy = xf - x0, yf - y0
                c00 = arr[y0, x0]
                c10 = arr[y0, x0 + 1]
                c01 = arr[y0 + 1, x0]
                c11 = arr[y0 + 1, x0 + 1]
                w00 = (1.0 - fx) * (1.0 - fy)
                w10 = fx * (1.0 - fy)
                w01 = (1.0 - fx) * fy
                w11 = fx * fy
                r = c00[0] * w00 + c10[0] * w10 + c01[0] * w01 + c11[0] * w11
                g = c00[1] * w00 + c10[1] * w10 + c01[1] * w01 + c11[1] * w11
                a = c00[3] * w00 + c10[3] * w10 + c01[3] * w01 + c11[3] * w11
                if r > g + 40.0 and a > 1.0:
                    cov += (a / 255.0) * dt
        return cov

    wb = w_at(r_in + max(3.0, 5.0 * min_dim / 540.0))
    wm = w_at(0.5 * (r_in + r_out))
    wt = w_at(r_out - max(2.5, 4.0 * min_dim / 540.0))
    return wb, wm, wt


def _measure_dot_diameter(cfg: dict, w: int, h: int, fast_preview: bool) -> tuple[int, int]:
    clear_gauge_cache()
    lay = {"version": 6, "global": {}, "indicators": {"speed_text": dict(cfg, show_value=False, shadow_enabled=False)}}
    cap = {}
    compose_overlay(
        w,
        h,
        lay,
        "",
        "2026-01-01",
        "12:00:00",
        None,
        0.0,
        _bboxes={},
        gpu_capture_keys={"speed_text"},
        gpu_capture=cap,
        fast_preview=fast_preview,
        reuse_canvas=False,
    )
    img = cap["speed_text"]["image"]
    arr = np.asarray(img)
    ys, xs = np.nonzero((arr[:, :, 0] > 120) & (arr[:, :, 1] < 80) & (arr[:, :, 3] > 50))
    dot_d = int(xs.max() - xs.min() + 1) if len(xs) else 0
    return dot_d, img.width


@pytest.fixture(autouse=True)
def _reset_gauge():
    clear_gauge_cache()
    yield
    clear_gauge_cache()


def test_540p_preview_baseline_unchanged():
    assert resolve_gauge_marker_radius_px(7, 540) == 7
    assert resolve_gauge_needle_render_widths_px(2, 1, 540) == (3.0, 2.0)
    assert resolve_gauge_needle_render_widths_px(4, 0, 540) == (6.0, 0.0)


@pytest.mark.parametrize("speed_kmh", [0.0, 10.0, 20.0, 35.0])
def test_needle_and_marker_proportions_match_preview_across_resolutions(speed_kmh):
    cfg = _default_speed_gauge_cfg()
    cfg.update(max_val=35.0, auto_scale=False, shadow_enabled=False, show_value=False)
    lay = {"version": 6, "global": {}, "indicators": {"speed_text": cfg}}

    cap_prev = {}
    compose_overlay(
        960, 540, lay, "", "2026-01-01", "12:00:00", speed_kmh, 0.0,
        _bboxes={}, gpu_capture_keys={"speed_text"}, gpu_capture=cap_prev,
        fast_preview=True, reuse_canvas=False,
    )
    img_prev = cap_prev["speed_text"]["image"]
    pb, pm, pt = _measure_red_widths(img_prev, cfg, 540, speed_kmh)
    pdot, ptw = _measure_dot_diameter(cfg, 960, 540, True)

    for w, h in ((1280, 720), (1920, 1080), (3840, 2160)):
        clear_gauge_cache()
        cap = {}
        compose_overlay(
            w, h, lay, "", "2026-01-01", "12:00:00", speed_kmh, 0.0,
            _bboxes={}, gpu_capture_keys={"speed_text"}, gpu_capture=cap,
            fast_preview=False, reuse_canvas=False,
        )
        img = cap["speed_text"]["image"]
        eb, em, et = _measure_red_widths(img, cfg, min(w, h), speed_kmh)
        edot, etw = _measure_dot_diameter(cfg, w, h, False)

        # Marker dot diameter ratio within 3% relative to tile width
        assert abs((edot / etw) - (pdot / ptw)) / (pdot / ptw) <= 0.03
        # Needle base, mid, tip alpha-integrated thickness scaled proportionally to 540p preview
        assert abs((eb / etw) - (pb / ptw)) / (pb / ptw) <= 0.25
        assert abs((em / etw) - (pm / ptw)) / (pm / ptw) <= 0.28
        assert abs((et / etw) - (pt / ptw)) / (pt / ptw) <= 0.32


def test_marker_size_tip_width_and_show_marker_variants():
    cfg = _default_speed_gauge_cfg()
    cfg.update(max_val=35.0, auto_scale=False, shadow_enabled=False, show_value=False)

    d3_prev, w_prev = _measure_dot_diameter(dict(cfg, marker_size=3), 960, 540, True)
    d3_4k, w_4k = _measure_dot_diameter(dict(cfg, marker_size=3), 3840, 2160, False)
    assert d3_4k == d3_prev * 4

    d12_prev, _ = _measure_dot_diameter(dict(cfg, marker_size=12), 960, 540, True)
    d12_4k, _ = _measure_dot_diameter(dict(cfg, marker_size=12), 3840, 2160, False)
    assert d12_4k == d12_prev * 4

    d_off, _ = _measure_dot_diameter(dict(cfg, show_marker=False), 3840, 2160, False)
    assert d_off == 0

    w_sharp = resolve_gauge_needle_render_widths_px(2, 0, 2160)
    assert w_sharp[1] == 0.0
    w_wide_tip = resolve_gauge_needle_render_widths_px(2, 4, 2160)
    assert w_wide_tip[1] > resolve_gauge_needle_render_widths_px(2, 1, 2160)[1]


def test_amd_auto_safe_region_upload_exact_with_scaled_marker_and_shadow():
    cfg = _default_speed_gauge_cfg()
    cfg.update(max_val=35.0, auto_scale=False)
    lay = {"version": 6, "global": {}, "indicators": {"speed_text": cfg}}

    tiles, dyns = [], []
    for spd in (0.0, 10.0, 20.0, 35.0, 0.0):
        clear_gauge_cache()
        cap = {}
        compose_overlay(
            3840, 2160, lay, "", "2026-01-01", "12:00:00", spd, 0.0,
            _bboxes={}, gpu_capture_keys={"speed_text"}, gpu_capture=cap,
            reuse_canvas=False,
        )
        tiles.append(cap["speed_text"]["image"].copy())
        dyns.append(get_gauge_dynamic_info("speed_text"))

    pers = np.array(tiles[0], dtype=np.uint8)
    gw, gh = tiles[0].width, tiles[0].height
    pn = _support_to_tile_rect(dyns[0]["needle_bbox"], 0, 0, gw, gh)
    pt = _support_to_tile_rect(dyns[0]["text_bbox"], 0, 0, gw, gh)
    for idx in range(1, len(tiles)):
        cn = _support_to_tile_rect(dyns[idx]["needle_bbox"], 0, 0, gw, gh)
        ct = _support_to_tile_rect(dyns[idx]["text_bbox"], 0, 0, gw, gh)
        rects = [u for u in (_union_tile_rects(cn, pn), _union_tile_rects(ct, pt)) if u]
        arr_cur = np.asarray(tiles[idx])
        for x0, y0, x1, y1 in _merge_tile_rects(rects):
            pers[y0:y1, x0:x1] = arr_cur[y0:y1, x0:x1]
        assert int(np.max(np.abs(pers.astype(int) - arr_cur.astype(int)))) == 0
        pn, pt = cn, ct
