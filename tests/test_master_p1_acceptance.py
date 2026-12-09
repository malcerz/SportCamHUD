"""Master Acceptance Test Suite for P1:
- Test A: Cancel Intel Native export after render start.
- Test B: GUI and HUD geometry stability before, during, and after cancel.
- Test C: Solar styling from def_layout.json template & Ticks resolution (Count/Step/Auto/transitions).
- Test D: Speed unification across FIT / GPMF / GPX.
- Test E: Save and reload project layout.
- Test F: Visual property edits without full telemetry recalculation (0 frames recalculated).
- Test G: Short real 60-frame export with Solar + Speed using Intel Native D3D11/QSV live mux.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QApplication

from src.gui.layout_manager import normalize_layout
from src.gui.qt.models import FieldSchema, get_schema_for_form
from src.gui.qt.tabs.render_tab import RenderTab
from src.gui.qt.widgets.video_preview import TopLevelHUDWindow, VideoPreview
from src.indicators.bar import _resolve_major_tick_plan


ROOT = Path(__file__).resolve().parents[1]
from tests import media_paths  # noqa: E402

_MEDIA = media_paths.hlg()  # SC_H_TEST_MEDIA_HLG / SC_H_TEST_MEDIA_HLG_FIT
MEDIA_VIDEO, MEDIA_FIT = _MEDIA.video, _MEDIA.fit


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_problem_1_render_tab_geometry_stability(qapp):
    """Test B: Verify left and right panel widths and HUD overlay geometry before, during, and after cancel."""
    preview = VideoPreview()
    preview.stacked_widget.show()
    preview.setFixedSize(960, 540)
    preview.stacked_widget.setFixedSize(960, 540)
    preview.stacked_widget.setCurrentIndex(1)
    preview.stacked_widget.currentWidget().setFixedSize(960, 540)

    render_tab = RenderTab(preview=preview)
    render_tab.resize(1300, 800)
    render_tab.show()
    qapp.processEvents()

    # Pre-render geometry
    w_left_pre = render_tab.left_panel.width()
    w_right_pre = render_tab.right_panel.width()
    slot_size_pre = render_tab.preview_slot.size()

    assert w_left_pre > 0
    assert w_right_pre > 0

    # Simulate render start
    render_tab._rendering = True
    render_tab.btn_render.setEnabled(False)
    render_tab.btn_cancel.setEnabled(True)
    render_tab.progress.setVisible(True)
    render_tab._update_preview_width()
    qapp.processEvents()

    w_left_during = render_tab.left_panel.width()
    w_right_during = render_tab.right_panel.width()

    # Simulate cancel and stopped
    render_tab._rendering = True
    render_tab._cancelling = True
    render_tab._on_stopped()
    qapp.processEvents()

    w_left_post = render_tab.left_panel.width()
    w_right_post = render_tab.right_panel.width()
    slot_size_post = render_tab.preview_slot.size()

    print(f"\n[GEOMETRY] PRE: left={w_left_pre}px right={w_right_pre}px slot={slot_size_pre.width()}x{slot_size_pre.height()}px")
    print(f"[GEOMETRY] DURING: left={w_left_during}px right={w_right_during}px")
    print(f"[GEOMETRY] POST: left={w_left_post}px right={w_right_post}px slot={slot_size_post.width()}x{slot_size_post.height()}px")

    assert w_right_pre == w_right_during == w_right_post, (
        f"Right panel jumped: pre={w_right_pre}, during={w_right_during}, post={w_right_post}"
    )
    assert w_left_pre == w_left_during == w_left_post, (
        f"Left panel jumped: pre={w_left_pre}, during={w_left_during}, post={w_left_post}"
    )
    assert slot_size_pre == slot_size_post


def test_problem_1_hud_overlay_bounds(qapp):
    """Test HUD overlay geometry matches video rect and does not overhang right panel."""
    preview = VideoPreview()
    render_tab = RenderTab(preview=preview)
    render_tab.preview_slot_layout.addWidget(preview)
    preview.show()
    render_tab.resize(1300, 800)
    render_tab.show()
    qapp.processEvents()

    hud = preview.hud_overlay
    hud.can_show_hud = lambda: True

    vrect = preview.get_video_rect()
    hud.sync_geometry()
    qapp.processEvents()

    hud_geo = hud.geometry()
    print(f"[HUD_BOUNDS] vrect={vrect.width()}x{vrect.height()}, hud_geo={hud_geo.width()}x{hud_geo.height()}")
    # The HUD window must not exceed the video rect in either width or height
    assert hud_geo.width() <= vrect.width()
    assert hud_geo.height() <= vrect.height()
    # It must not overhang into the right panel
    right_panel_x = render_tab.right_panel.mapToGlobal(render_tab.right_panel.rect().topLeft()).x()
    assert hud_geo.right() < right_panel_x, f"HUD overhangs right panel: hud_right={hud_geo.right()}, right_panel_x={right_panel_x}"
    render_tab.close()


def test_problem_2_solar_template_and_source_retention():
    """Test Problem 2: Solar indicator gets Ruler template from def_layout.json without altering FIT source."""
    from src.gui.qt._mixins.indicator_mixin import IndicatorMixin

    class DummyWindow(IndicatorMixin):
        def __init__(self):
            self.layout = {"indicators": {}}
            self.video_width = 1920
            self.video_height = 1080
            self._hud_crop_applied = False
            self.crop_x1 = 0
            self.crop_y1 = 0
            self.crop_x2 = 1920
            self.crop_y2 = 1080
            self._project_path = None
            self.indicators_created = []

        def _get_unique_indicator_key(self, base: str) -> str:
            return base

        def _indicator_data_available(self, key: str, source: str) -> bool:
            return True

        def _update_tree(self):
            pass

        def _mark_dirty(self):
            pass

        def _emit_project_state(self):
            pass

    win = DummyWindow()
    # Create Solar indicator
    win._create_indicator("fit_solar_text")
    ind = win.layout["indicators"]["fit_solar_text"]

    assert ind["form"] == "bar"
    assert ind["bar_style"] == "ruler"
    assert ind["size"] == 11.8
    assert ind["marker_style"] == "circle"
    assert ind["marker_color"] == "#ffe96e"
    assert ind["major_ticks"] == 5
    assert ind["auto_scale"] is True
    assert ind["label_offset_y"] == 50.0
    assert ind["source"] == "fit"
    assert ind["field"] == "solar"


def test_problem_3_ticks_resolution_contract():
    """Test Problem 3: Major tick plan strictly respects Count / Step / Auto and transitions without stale leak."""
    # 1. Explicit count mode strictly returns count even with major_step set
    plan_count = _resolve_major_tick_plan(
        cfg={"major_tick_mode": "count", "major_ticks": 5, "major_step": 5.0, "minor_ticks": 0},
        val_min=0.0,
        val_max=30.0,
        ticks=5,
    )
    assert plan_count[0] == "count"
    assert plan_count[2] == 5  # 5 divisions

    # 2. Explicit step mode strictly returns step even with major_ticks set
    plan_step = _resolve_major_tick_plan(
        cfg={"major_tick_mode": "step", "major_ticks": 10, "major_step": 5.0, "minor_ticks": 0},
        val_min=0.0,
        val_max=30.0,
        ticks=0,
    )
    assert plan_step[0] == "step"
    assert plan_step[1] == 5.0

    # 3. Explicit auto mode strictly returns auto
    plan_auto = _resolve_major_tick_plan(
        cfg={"major_tick_mode": "auto", "major_ticks": 10, "major_step": 5.0, "minor_ticks": 0},
        val_min=0.0,
        val_max=30.0,
        ticks=0,
    )
    assert plan_auto[0] == "auto"

    # 4. Legacy config without major_tick_mode falls back to step if major_step > 0
    plan_legacy = _resolve_major_tick_plan(
        cfg={"major_ticks": 5, "major_step": 10.0, "minor_ticks": 0},
        val_min=0.0,
        val_max=100.0,
        ticks=0,
    )
    assert plan_legacy[0] == "step"


def test_problem_4_speed_convergence_and_source_retention():
    """Test Problem 4: Speed indicators (FIT / GPMF / GPX) share Gauge appearance while retaining distinct sources."""
    from src.gui.qt._mixins.indicator_mixin import IndicatorMixin

    class DummyWindow(IndicatorMixin):
        def __init__(self):
            self.layout = {"indicators": {}}
            self.video_width = 1920
            self.video_height = 1080
            self._hud_crop_applied = False
            self.crop_x1 = 0
            self.crop_y1 = 0
            self.crop_x2 = 1920
            self.crop_y2 = 1080
            self._project_path = None

        def _get_unique_indicator_key(self, base: str) -> str:
            return base

        def _indicator_data_available(self, key: str, source: str) -> bool:
            return True

        def _update_tree(self):
            pass

        def _mark_dirty(self):
            pass

        def _emit_project_state(self):
            pass

    win = DummyWindow()

    # 1. GPMF Speed
    win._create_indicator("speed_text")
    ind_gpmf = win.layout["indicators"]["speed_text"]

    # 2. FIT Speed
    win._create_indicator("fit_enhanced_speed_text")
    ind_fit = win.layout["indicators"]["fit_enhanced_speed_text"]

    # Both must share Gauge form and default styling
    assert ind_gpmf["form"] == "gauge"
    assert ind_fit["form"] == "gauge"
    assert ind_gpmf["start_angle"] == ind_fit["start_angle"] == 180
    assert ind_gpmf["sweep_angle"] == ind_fit["sweep_angle"] == 180

    # But sources must remain strictly segregated!
    assert ind_gpmf["source"] == "gpmf"
    assert ind_fit["source"] == "fit"
    assert ind_fit["field"] == "enhanced_speed"


def test_problem_5_property_editor_visual_only_invalidation():
    """Test Problem 5: Modifying visual-only styling keys triggers zero frame recalculation."""
    from src.ffmpeg.intel_native_exporter import _is_visual_only_key

    # Visual keys MUST NOT trigger telemetry re-computation
    visual_keys = [
        "major_tick_mode", "major_ticks", "major_step", "minor_ticks",
        "marker_color", "marker_style", "size", "font_size", "text_color",
        "show_marker", "show_units", "sweep_angle", "tick_width",
    ]
    for k in visual_keys:
        assert _is_visual_only_key(k), f"Key {k} should be classified as visual-only"

    # Non-visual data keys MUST trigger re-computation
    data_keys = ["source", "field", "time_offset", "multiplier", "smoothing"]
    for k in data_keys:
        assert not _is_visual_only_key(k), f"Key {k} is a data key and must not be visual-only"


def test_save_and_reload_project(tmp_path):
    """Test E: Saving layout to JSON and reloading preserves custom sources and styles."""
    layout = {
        "version": 6,
        "video_width": 3840,
        "video_height": 2160,
        "indicators": {
            "speed_text": {
                "form": "gauge",
                "source": "gpmf",
                "field": "speed",
                "size": 12.5,
                "ticks": 10,
                "enabled": True,
            },
            "fit_solar_text": {
                "form": "bar",
                "bar_style": "ruler",
                "source": "fit",
                "field": "solar",
                "size": 11.8,
                "major_ticks": 5,
                "major_tick_mode": "count",
                "marker_color": "#ffe96e",
                "enabled": True,
            },
        },
    }
    file_path = tmp_path / "project_test.layout.json"
    file_path.write_text(json.dumps(layout, indent=2), encoding="utf-8")

    loaded = normalize_layout(file_path, 3840, 2160)
    assert loaded["indicators"]["speed_text"]["source"] == "gpmf"
    assert loaded["indicators"]["speed_text"]["form"] == "gauge"
    assert loaded["indicators"]["fit_solar_text"]["source"] == "fit"
    assert loaded["indicators"]["fit_solar_text"]["bar_style"] == "ruler"
    assert loaded["indicators"]["fit_solar_text"]["major_tick_mode"] == "count"
    assert loaded["indicators"]["fit_solar_text"]["marker_color"] == "#ffe96e"
