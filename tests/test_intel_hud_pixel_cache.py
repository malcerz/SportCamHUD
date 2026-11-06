import copy
import numpy as np
import pytest
from PIL import Image
from src.ffmpeg.intel_pixel_damage import PixelDamageTracker
from src.indicators import dispatcher as d


@pytest.mark.parametrize("tile", [8, 16])
def test_damage_reconstructs_3000_moving_frames(tile):
    rng = np.random.default_rng(19)
    tracker = PixelDamageTracker(83, 67, tile)
    gpu = np.zeros((67, 83, 4), dtype=np.uint8)
    current = gpu.copy()
    for frame in range(3000):
        if frame % 11:
            current[:] = 0
            x, y = frame % 72, frame % 56
            current[y:y+11, x:x+11] = rng.integers(0, 256, (11, 11, 4), dtype=np.uint8)
        boxes = tracker.observe(current.tobytes())
        assert len(boxes) <= 4
        for left, top, right, bottom in boxes:
            gpu[top:bottom, left:right] = current[top:bottom, left:right]
        assert np.array_equal(gpu, current), frame


def test_cached_real_text_3000_frames_with_settings(monkeypatch):
    font = "C:/Windows/Fonts/arial.ttf"
    cfg = dict(form="text", enabled=True, x=.1, y=.2, size=.05, font_size=.04,
               color="#FFFFFF", decimals=1)
    layout = {"global": {"text_outline": 2}, "indicators": {"distance": cfg}}
    monkeypatch.setattr(d, "_intel_output_cache", {})
    hits = 0
    previous = None
    for frame in range(3000):
        if frame % 137 == 0:
            cfg["x"] = .1 + (frame % 3) * .02
            cfg["color"] = ["#FFFFFF", "#FFAA00"][frame % 2]
            cfg["opacity"] = [0.5, 1][frame % 2]
            layout["_project_generation"] = frame
        kw = dict(canvas_w=320, canvas_h=180, layout=layout, font_path=font,
                  key="distance", value=float(frame // 31), unit="km", label="Distance")
        reference = d._render_value_indicator_borrowed_uncached(**copy.deepcopy(kw))
        result = d.render_value_indicator_borrowed(**kw)
        assert result[1:] == reference[1:]
        assert result[0].tobytes() == reference[0].tobytes(), frame
        hits += result[0] is previous
        previous = result[0]
    assert hits > 2700


def test_dynamic_forms_bypass_cache(monkeypatch):
    monkeypatch.setattr(d, "_intel_output_cache", {})
    calls = []
    monkeypatch.setattr(d, "_render_value_indicator_borrowed_uncached", lambda *a, **k: calls.append(1))
    for form in ("lean", "compass", "map", "chart", "gauge"):
        for _ in range(3):
            d.render_value_indicator_borrowed(100, 100, {"indicators": {"x": {"form": form}}},
                                             "font", "x", 1, "", "")
    assert len(calls) == 15


@pytest.mark.parametrize("form", ["text", "bar", "segment_bar"])
def test_real_widget_parity_values_and_effects(monkeypatch, form):
    font = "C:/Windows/Fonts/arial.ttf"
    cfg = dict(form=form, enabled=True, x=.1, y=.2, size=.25, font_size=.04,
               min_val=0, max_val=100, text_color="#FFFFFF", decimals=1,
               shadow_enabled=True, shadow_blur=2, outline_enabled=True,
               outline_width=1, rotation=0, orientation="horizontal")
    layout = {"global": {"text_outline": 2}, "indicators": {"battery": cfg}}
    monkeypatch.setattr(d, "_intel_output_cache", {})
    for frame in range(1000):
        if frame % 41 == 0:
            cfg["rotation"] = (frame // 41 % 4) * 90
            cfg["opacity"] = .5 if frame % 2 else 1
            cfg["x"] = .1 + (frame % 3) * .02
            cfg["text_color"] = "#FFFFFF" if frame % 2 else "#FFAA00"
            layout["_project_generation"] = frame
        cfg["font_size"] = .04 if (frame // 79) % 2 else .05
        cfg["shadow_angle"] = (frame // 61 % 4) * 45
        kw = dict(canvas_w=320 + (frame // 131 % 2) * 16, canvas_h=180,
                  layout=layout, font_path=font if frame // 137 % 2 else "C:/Windows/Fonts/arialbd.ttf",
                  supersample=1 + (frame // 127 % 2),
                  key="battery", value=float(frame // 17 % 101), unit="%", label="Battery")
        reference = d._render_value_indicator_borrowed_uncached(**copy.deepcopy(kw))
        result = d.render_value_indicator_borrowed(**kw)
        assert result[1:] == reference[1:]
        assert result[0].tobytes() == reference[0].tobytes(), (form, frame)
