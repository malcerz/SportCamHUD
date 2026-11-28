"""P10.53D: NVIDIA Native reference-chart geometry must come from the export's own render.

``apply_ref_charts_to_native`` observes ``chart.get_history_chart_background`` to learn the
chart size, plot rows and cursor points of the reference (Pillow) chart.  The GUI preview
renders the same chart keys concurrently on worker threads at its own canvas size; before the
fix such a call overwrote the captured geometry (e.g. 279x98 instead of 960x366), and the DLL
drew the chart value ("81 BPM") on top of the chart title.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

import src.indicators.chart as chart_mod
import src.overlay_renderer as overlay_renderer
from src.ffmpeg import nvidia_native_exporter as nx
from src.indicators.chart_builder import ChartHistory

HR, CAD = "fit_heart_rate_text", "fit_cadence_text"
T0 = datetime(2026, 8, 5, 6, 55, 52, tzinfo=timezone.utc)


def _chart_cfg(title, unit, x, **over):
    cfg = {"enabled": True, "form": "chart", "source": "fit", "unit": unit, "label": title,
           "show_label": True, "show_value": True, "show_units": True, "size": 25.0, "x": x, "y": 90.0,
           "font_size": 2.5, "label_font_size": 1.5, "label_count": 4, "auto_scale": True,
           "min_val": 70.0, "max_val": 120.0, "chart_color": "#930002", "fill_color": "#ff0000",
           "fill_alpha": 150, "text_offset_x": 0.0, "text_offset_y": 0.0, "chart_time_scope": "activity"}
    cfg.update(over)
    return cfg


def _layout(td_override=False, hr=None, cad=None):
    td = {"enabled": True, "form": "time_display", "x": 1.53, "y": 2.45, "font_size": 1.8,
          "show_date": True, "show_time": True, "show_elapsed": True, "show_avg_speed": True}
    if td_override:
        td.update(time_offset_sign="+", time_offset_hours=1, time_offset_minutes=5, time_offset_seconds=30,
                  manual_date_enabled=True, manual_date="2026-09-01")
    return {"global": {"text_outline": 3, "font": "Arial"},
            "indicators": {"time_display": td,
                           HR: _chart_cfg("Heart Rate", "bpm", 79.0, **(hr or {})),
                           CAD: _chart_cfg("Cadence", "rpm", 20.0, **(cad or {}))}}


class _Provider:
    frames, fps = 4, 30.0

    def __init__(self):
        ts = [T0 + timedelta(seconds=10 * i) for i in range(60)]
        self._chart = {HR: ChartHistory([80.0 + (i % 7) * 4 for i in range(60)], ts),
                       CAD: ChartHistory([70.0 + (i % 5) * 3 for i in range(60)], ts)}

    def frame(self, i):
        return dict(date_text="2026-08-05", time_text="06:55:52", speed_value=0.0, distance_m=0.0,
                    chart_data=self._chart, extra_indicators={HR: (81.0, "bpm", "Heart Rate"),
                                                              CAD: (75.0, "rpm", "Cadence")},
                    target_dt=T0 + timedelta(seconds=60 + i / self.fps))


class _FakeDll:
    def __init__(self):
        self.statics, self.samples = {}, {}

    def telem_nvenc_set_chart_static(self, handle, key, data, w, h, x, y):
        self.statics[key.decode()] = (w, h, x, y)
        return 1

    def telem_nvenc_set_chart_samples(self, handle, key, arr, n):
        self.samples[key.decode()] = list(arr)
        return 1


def _geometry(layout):
    descs = nx.build_canonical_indicators(layout)
    dll = _FakeDll()
    uploaded = nx.apply_ref_charts_to_native(dll, None, layout, _Provider(), descs)
    out = {}
    for d in descs:
        if d.type == 6:
            cs = d.style.chart
            out[d.key.decode()] = dict(ref=cs.ref_chart, clip=(cs.clip_left, cs.clip_top, cs.clip_right, cs.clip_bottom),
                                       plot=(cs.plot_top, cs.plot_bottom), value=(cs.value_right_x, cs.value_top_y),
                                       suffix=cs.value_suffix, static=dll.statics.get(d.key.decode()))
    return uploaded, out


def _foreign_render(key="fit_heart_rate_text"):
    # Same call shape as chart.py: a caller frame with a local named ``key``.
    vals = [80.0, 90.0, 100.0]
    return chart_mod.get_history_chart_background(vals, 279, 98, line_color=(255, 0, 0), show_axes=True)


@pytest.fixture
def baseline():
    uploaded, geo = _geometry(_layout())
    assert uploaded == 2
    return geo


def test_reference_geometry_matches_4k_chart(baseline):
    chart_w = int(3840 * 0.25)
    for key in (HR, CAD):
        g = baseline[key]
        left, top, right, bottom = g["clip"]
        assert g["ref"] == 1
        assert right - left == chart_w
        assert g["value"][0] == right - 4             # value right-aligned at the chart's right edge
        sw, _sh, sx, _sy = g["static"]                # static layer of the same render (+ text padding)
        pad_l = left - 4 - sx
        assert pad_l >= 0 and sw - 2 * pad_l == chart_w + 8
        assert top < g["plot"][0] < g["plot"][1] <= bottom


def test_concurrent_preview_render_does_not_leak_into_capture(monkeypatch, baseline):
    original = chart_mod.get_history_chart_background
    real_compose = overlay_renderer.compose_overlay
    seen = []

    def compose_with_preview_thread(*a, **k):
        res = real_compose(*a, **k)
        # GUI preview worker rendering the same chart keys while the export capture is open.
        for key in (HR, CAD):
            t = threading.Thread(target=lambda key=key: seen.append(_foreign_render(key)))
            t.start()
            t.join()
        return res

    monkeypatch.setattr(overlay_renderer, "compose_overlay", compose_with_preview_thread)
    uploaded, geo = _geometry(_layout())
    assert len(seen) == 2                     # the foreign renders really ran inside the capture
    assert uploaded == 2
    assert geo == baseline
    assert chart_mod.get_history_chart_background is original


def test_foreign_geometry_in_capture_thread_keeps_legacy_chart(monkeypatch, capsys):
    real_compose = overlay_renderer.compose_overlay

    def compose_then_foreign(*a, **k):
        res = real_compose(*a, **k)
        _foreign_render(HR)                   # same thread: recorded, but must be rejected
        return res

    monkeypatch.setattr(overlay_renderer, "compose_overlay", compose_then_foreign)
    uploaded, geo = _geometry(_layout())
    assert uploaded == 1
    assert geo[HR]["ref"] == 0 and geo[HR]["static"] is None
    assert geo[CAD]["ref"] == 1
    assert "geometry mismatch" in capsys.readouterr().out


def test_time_display_and_other_indicator_settings_do_not_move_chart(baseline):
    _, with_td = _geometry(_layout(td_override=True))
    assert with_td == baseline
    _, cad_changed = _geometry(_layout(cad={"font_size": 4.0, "size": 20.0, "label": "Kadencja"}))
    assert cad_changed[HR] == baseline[HR]
    assert cad_changed[CAD] != baseline[CAD]


def test_unit_offset_still_detaches_unit(baseline):
    _, geo = _geometry(_layout(hr={"unit_offset_x": 0.0, "unit_offset_y": 0.01}))
    g = geo[HR]
    assert g["ref"] == 1 and g["suffix"] in ("", b"")        # unit drawn into the static layer
    assert g["clip"] == baseline[HR]["clip"] and g["plot"] == baseline[HR]["plot"]
    assert g["value"][0] < baseline[HR]["value"][0]    # bare number ends where the reference draws it


def test_capture_nesting_restores_original():
    original = chart_mod.get_history_chart_background
    a, b = {}, {}
    with nx._RefChartCapture(a):
        with nx._RefChartCapture(b):
            _foreign_render(HR)
        assert chart_mod.get_history_chart_background is not original
        _foreign_render(CAD)
    assert chart_mod.get_history_chart_background is original
    assert set(b) == {HR} and set(a) == {CAD}
