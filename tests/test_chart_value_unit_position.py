"""Chart value text (e.g. cadence "85 rpm"): no clipping at the chart edge, Unit X/Y move the unit."""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from src.indicators.chart import split_value_unit, text_overflow_padding, value_unit_layout
from src.indicators.dispatcher import render_value_indicator
from src.indicators.helpers import load_font

FONT = "C:/Windows/Fonts/arial.ttf"
W, H = 3840, 2160


def _cfg(**over):
    cfg = {"enabled": True, "form": "chart", "source": "fit", "unit": "rpm", "label": "Cadence", "show_label": True,
           "size": 25.0, "x": 50.0, "y": 50.0, "font_size": 2.5, "text_offset_x": 0.0, "text_offset_y": 0.0,
           "min_val": 0.0, "max_val": 90.0, "text_color": "#FFFFFF"}
    cfg.update(over)
    return cfg


def _render(value, **over):
    cfg = _cfg(**over)
    layout = {"global": {"text_outline": 3}, "indicators": {"cad_chart_test": cfg}}
    text = f"{value:.0f} rpm" if value is not None else "-- rpm"
    img, cx, cy, _ = render_value_indicator(W, H, layout, FONT, "cad_chart_test", value, "rpm", "Cadence",
                                            cfg_override=cfg, formatted_val=text,
                                            history_data=[10.0, 40.0, 80.0, 60.0, 20.0])
    return img, cx, cy


def _text_ink(img, pad_x=0, pad_y=0):
    """Opaque-white glyph pixels of the header row band (value/unit fill colour)."""
    a = np.asarray(img)
    return (a[..., 0] > 250) & (a[..., 1] > 250) & (a[..., 2] > 250) & (a[..., 3] > 250)


def test_split_value_unit():
    assert split_value_unit("85 rpm", "rpm") == ("85 ", "rpm")
    assert split_value_unit("-- rpm", "rpm") == ("-- ", "rpm")
    assert split_value_unit("85", "rpm") == ("85", "")
    assert split_value_unit("85%", "%") == ("85", "%")
    assert split_value_unit("rpm", "rpm") == ("rpm", "")


def test_default_position_keeps_chart_center_and_contains_label_stroke():
    img, cx, cy = _render(85.0)
    chart_w = int(W * 0.25)
    # The title stroke extends left of the old image; preserve it too.
    assert img.width >= chart_w + 8
    bbox = img.getchannel("A").getbbox()
    assert bbox[0] >= 0 and bbox[2] <= img.width
    assert (cx, cy) == (W // 2, H // 2)


@pytest.mark.parametrize("value", [85.0, None])
def test_value_text_pushed_past_the_chart_edge_is_not_cut(value):
    """def_layout uses Pos X = 0.02: the text ends 19 px right of the chart, 11 px outside the old image."""
    base, cx0, cy0 = _render(value)
    img, cx, cy = _render(value, text_offset_x=0.02)
    chart_w = int(W * 0.25)
    assert (cx, cy) == (cx0, cy0)                                 # the chart itself does not move
    pad = (img.width - (chart_w + 8)) // 2
    assert pad > 0 and img.height == base.height                  # grown sideways only, symmetrically
    font = load_font(FONT, max(8, int(round(2.5 * H / 100))))
    text = "85 rpm" if value is not None else "-- rpm"
    tox = int(round(0.02 * chart_w))
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((chart_w - probe.textbbox((0, 0), text, font=font)[2] + tox + pad, 0), text, font=font)
    ink = _text_ink(img)
    cols = np.flatnonzero(ink[top:bottom].any(axis=0))
    assert right - 8 <= cols.max() <= right - 1                   # the last glyph reaches its full width
    assert cols.max() < img.width - 2                             # ... and does not touch the image edge
    assert cols.max() > pad + chart_w + 8                         # i.e. it lies beyond the old (cutting) edge
    # the whole string is there: same glyph pixels as an unclipped reference render
    ref = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(ref).text((left - probe.textbbox((0, 0), text, font=font)[0], 0), text, font=font, fill=(255, 255, 255, 255))
    ref_ink = np.asarray(ref)[..., 3] > 250
    assert ink[top:bottom, left:right].sum() >= 0.97 * ref_ink[top:bottom, left:right].sum()
    # the chart body (below the header) is pixel-identical to the unpadded render
    base_pad = (base.width - (chart_w + 8)) // 2
    body = np.asarray(img)[bottom + 12:, pad:pad + chart_w + 8]
    assert np.array_equal(body, np.asarray(base)[bottom + 12:, base_pad:base_pad + chart_w + 8])


def test_unit_x_y_move_only_the_unit():
    font = load_font(FONT, 54)
    plain = value_unit_layout("85 rpm", "rpm", font, 960, 19, 0, 0, 0)
    moved = value_unit_layout("85 rpm", "rpm", font, 960, 19, 0, 115, -43)
    assert len(plain) == 1 and plain[0][0] == "85 rpm"
    (num, nx, ny), (unit, ux, uy) = moved
    assert (num, unit) == ("85", "rpm") and (nx, ny) == (plain[0][1], plain[0][2])   # the number stays
    near = value_unit_layout("85 rpm", "rpm", font, 960, 19, 0, 1, 0)
    assert (ux - near[1][1], uy - near[1][2]) == (114, -43)                          # the unit moves by the offset

    base, _, _ = _render(85.0, unit_offset_x=0.0005)        # 2 px: split layout, practically in place
    img, _, _ = _render(85.0, unit_offset_x=0.03, unit_offset_y=0.02)
    dx, dy = int(round(0.03 * W)) - int(round(0.0005 * W)), int(round(0.02 * H))
    pad_b = ((base.width - (int(W * 0.25) + 8)) // 2, (base.height - _render(85.0)[0].height) // 2)
    pad_i = ((img.width - (int(W * 0.25) + 8)) // 2, (img.height - _render(85.0)[0].height) // 2)
    ink_b, ink_i = _text_ink(base), _text_ink(img)

    def unit_box(ink, pad):
        # the unit is the right-most ink of the header band
        band = ink[: pad[1] + 140]
        ys, xs = np.nonzero(band)
        right = xs.max()
        sel = xs > right - 110
        return xs[sel].max() - pad[0], ys[sel].min() - pad[1]

    bx, by = unit_box(ink_b, pad_b)
    ix, iy = unit_box(ink_i, pad_i)
    assert (ix - bx, iy - by) == (dx, dy)
    assert pad_i[0] > 0 or pad_i[1] > 0                      # moved outside the chart image: grown, not cut


def test_padding_rule_ignores_the_stroke_on_the_legacy_top_edge():
    font = load_font(FONT, 54)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    width = probe.textbbox((0, 0), "85 rpm", font=font)[2]
    inside = [("85 rpm", 968 - width - 8, 0)]
    assert text_overflow_padding(inside, font, 6, 968, 400) == (0, 0)
    outside = [("85 rpm", 968 - width + 11, 0)]
    pad_x, pad_y = text_overflow_padding(outside, font, 6, 968, 400)
    assert pad_x >= 11 + 6 and pad_y == 0
