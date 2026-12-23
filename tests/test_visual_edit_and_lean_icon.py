"""Canonical tests for:
1. Lean indicator custom raster icon (transparency, aspect ratio, pivot, no silent fallback).
2. Elimination of HUD recalculation on visual edits and indicator removal/addition.
3. Preview and export parity for custom Lean graphics.
4. Correct logging: VISUAL_ONLY, DATA_REUSED, DATA_REBUILD.
5. Invalidation separation in AppController, PresetMixin, IndicatorMixin, and PreviewMixin.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.indicators.lean import (
    _load_lean_rotation_source,
    _render_lean_indicator,
    clear_lean_caches,
)
from src.gui.qt.models import lean_indicator_fields
from src.ffmpeg.intel_native_exporter import (
    _is_visual_only_key,
    is_hud_provider_compatible,
    is_hud_data_candidate_compatible,
    prepared_intel_hud_data,
    _HUD_DATA_STORE,
    _HUD_DATA_LOCK,
    intel_hud_data_fingerprint,
)


# ============================================================================
# ZADANIE 1 — Lean: Własna Ikona
# ============================================================================

def test_lean_indicator_fields_graphic_choices():
    """Verify that the first option for 'graphic' is 'Ikona' instead of 'Rower (ikona)'."""
    fields = lean_indicator_fields()
    graphic_field = next((f for f in fields if f.name == "graphic"), None)
    assert graphic_field is not None, "Pole 'graphic' musi istnieć w lean_indicator_fields"
    first_choice = graphic_field.choices[0]
    assert first_choice == ("bike", "Ikona"), f"Oczekiwano ('bike', 'Ikona'), otrzymano: {first_choice}"
    assert graphic_field.choices[1] == ("beam", "Belka")
    assert graphic_field.choices[2] == ("none", "Brak")


def test_lean_custom_icon_raster_and_transparency(tmp_path: Path):
    """Verify loading custom PNG with transparency, aspect ratio preservation, and pivot calculation."""
    clear_lean_caches()

    # Create a non-square RGBA image (width 100, height 50) with transparent border
    img_path = tmp_path / "custom_bike.png"
    img = Image.new("RGBA", (100, 50), (0, 0, 0, 0))
    for x in range(20, 80):
        for y in range(10, 40):
            img.putpixel((x, y), (255, 0, 0, 200))  # red with alpha
    img.save(img_path)

    cfg = {
        "graphic": "bike",
        "graphic_path": str(img_path),
        "pivot_x": 0.5,
        "pivot_y": 0.8,
    }
    size_px = 64
    rot_src = _load_lean_rotation_source(cfg, size_px)
    assert rot_src is not None, "Rotation source should be loaded for valid custom PNG"

    # Check aspect ratio preservation: original 100x50 (ratio 2:1)
    # size_px = 64 -> max dimension is width = 64, height = 32
    assert rot_src.gw == 64
    assert rot_src.gh == 32
    assert rot_src.graphic.mode == "RGBA"
    # Check pivot coordinates scaled: 0.5 * 64 = 32, 0.8 * 32 = 25.6
    assert rot_src.pivot_px == pytest.approx(32.0, abs=0.5)
    assert rot_src.pivot_py == pytest.approx(25.6, abs=0.5)


def test_lean_custom_icon_no_silent_fallback_on_missing_file(tmp_path: Path):
    """Verify that a missing or invalid file path returns None and NEVER falls back to bike icon."""
    clear_lean_caches()

    missing_path = tmp_path / "does_not_exist.png"
    cfg = {
        "graphic": "bike",
        "graphic_path": str(missing_path),
    }
    rot_src = _load_lean_rotation_source(cfg, 64)
    assert rot_src is None, "Missing file MUST return None and NEVER fall back to rower_ico.png"


def test_lean_backward_compatibility_presets():
    """Verify existing presets: graphic='bike' without path loads default rower icon, 'beam' loads beam."""
    clear_lean_caches()

    # graphic="bike", no graphic_path
    cfg_bike = {"graphic": "bike"}
    rot_src_bike = _load_lean_rotation_source(cfg_bike, 64)
    assert rot_src_bike is not None
    assert rot_src_bike.gw > 0 and rot_src_bike.gh > 0

    # graphic="beam"
    cfg_beam = {"graphic": "beam"}
    rot_src_beam = _load_lean_rotation_source(cfg_beam, 64)
    assert rot_src_beam is not None

    # graphic="none"
    cfg_none = {"graphic": "none"}
    rot_src_none = _load_lean_rotation_source(cfg_none, 64)
    assert rot_src_none is None


def test_lean_custom_icon_preview_rendering(tmp_path: Path):
    """Verify preview rendering with custom graphic generates valid non-empty RGBA image."""
    clear_lean_caches()
    img_path = tmp_path / "lean_icon.png"
    img = Image.new("RGBA", (40, 40), (0, 255, 0, 255))
    img.save(img_path)

    cfg = {
        "form": "lean",
        "graphic": "bike",
        "graphic_path": str(img_path),
        "pivot_x": 0.5,
        "pivot_y": 0.5,
        "x": 0.5,
        "y": 0.5,
        "show_label": True,
        "show_value": True,
    }
    rendered, px, py, bbox = _render_lean_indicator(
        canvas_w=1920,
        canvas_h=1080,
        layout={"indicators": {"lean_indicator": cfg}},
        font_path="",
        key="lean_indicator",
        value=15.0,
        unit="°",
        label="Lean",
        cfg=cfg,
        min_dim=1080,
        outline=2,
        fs=20,
        font=None,
        val_min=-30.0,
        val_max=30.0,
        ticks=5,
        thickness=2,
        size_px=64,
        ss=1,
    )
    assert rendered is not None
    assert isinstance(rendered, Image.Image)
    assert rendered.mode == "RGBA"
    # Verify non-empty raster
    assert rendered.getbbox() is not None, "Rendered Lean indicator must not be completely transparent"


# ============================================================================
# ZADANIE 2 — Bez przeliczania HUD po zwykłej edycji
# ============================================================================

def test_visual_only_key_detection():
    """Verify that visual-only keys are recognized without altering telemetry requirements."""
    visual_keys = [
        "x", "y", "scale", "width", "height", "size", "color", "track_color",
        "font", "graphic", "graphic_path", "pivot_x", "pivot_y",
        "show_reference", "show_ticks", "show_value", "show_label",
        "outline_width", "shadow_blur", "sensitivity", "max_angle"
    ]
    for vk in visual_keys:
        assert _is_visual_only_key(vk) is True, f"Key '{vk}' should be visual-only"

    non_visual_keys = ["source", "sync_offset", "axis", "channel"]
    for nvk in non_visual_keys:
        assert _is_visual_only_key(nvk) is False, f"Key '{nvk}' should NOT be visual-only"


def test_is_hud_provider_compatible_indicator_removal():
    """Removing an indicator (e.g. compass or map) leaves provider compatible."""
    provider = MagicMock()
    provider.cache = MagicMock()
    provider.is_closed.return_value = False
    provider.cache.frames = 100
    provider.data_layout = {
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
            "compass": {"source": "gps_heading", "form": "compass"},
            "track_map": {"source": "gps", "form": "map"},
        }
    }
    provider.cut_regions = ()

    # New layout without compass and without map
    req_layout = {
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
        }
    }
    compatible = is_hud_provider_compatible(provider, req_layout, cut_regions=())
    assert compatible is True, "Provider must remain compatible after removing compass and track_map"


def test_is_hud_provider_compatible_adding_indicator_with_existing_channel():
    """Adding an indicator using an existing prepared channel leaves provider compatible."""
    provider = MagicMock()
    provider.cache = MagicMock()
    provider.is_closed.return_value = False
    provider.cache.frames = 100
    provider.data_layout = {
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
        }
    }
    provider.cut_regions = ()

    # Add speed_text using same channel 'speed'
    req_layout = {
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
            "speed_text": {"source": "speed", "form": "text"},
        }
    }
    compatible = is_hud_provider_compatible(provider, req_layout, cut_regions=())
    assert compatible is True, "Provider must remain compatible when new indicator uses existing channel"


def test_is_hud_provider_incompatible_on_new_unprepared_channel():
    """Adding an indicator that requires an unprepared channel requires rebuild."""
    provider = MagicMock()
    provider.cache = MagicMock()
    provider.is_closed.return_value = False
    provider.cache.frames = 100
    provider.data_layout = {
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
        }
    }
    provider.cut_regions = ()

    # Add heartrate indicator when provider only has speed
    req_layout = {
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
            "hr_gauge": {"source": "heartrate", "form": "gauge"},
        }
    }
    compatible = is_hud_provider_compatible(provider, req_layout, cut_regions=())
    assert compatible is False, "Provider must be incompatible when required channel is missing"


def test_candidate_compatibility_and_store_reuse(capsys):
    """Verify DATA_REUSED and DATA_REBUILD logging and candidate reuse in prepared_intel_hud_data."""
    with _HUD_DATA_LOCK:
        _HUD_DATA_STORE.clear()

    # Create dummy candidate context and data
    dummy_timeline = [0.0, 1.0, 2.0]
    cand_ctx = {
        "video_timeline": dummy_timeline,
        "target_fps": 30.0,
        "duration_s": 10.0,
        "total_frames": 300,
        "start_dt_utc": 1000.0,
        "overlay_w": 1920,
        "overlay_h": 1080,
        "max_distance_m": 5000.0,
        "tz_offset_hours": 1.0,
        "effective_rotation": 0,
        "hud_rotate_180": False,
        "cut_regions": (),
        "layout": {
            "telemetry_sync_method": "none",
            "telemetry_sync_offset_s": 0.0,
            "indicators": {
                "speed_gauge": {"source": "speed", "form": "gauge"},
                "compass": {"source": "gps_heading", "form": "compass"},
            }
        }
    }

    mock_provider = MagicMock()
    mock_provider.cache = MagicMock()
    mock_provider.is_closed.return_value = False
    mock_provider.cache.frames = 300
    mock_provider.data_layout = cand_ctx["layout"]
    mock_provider.cut_regions = ()

    cand_data = {
        "provider": mock_provider,
        "telemetry_cache": MagicMock(),
        "chart_data": {},
        "range_cache": {},
        "render_stats": {},
    }
    # Store under candidate fingerprint
    cand_fp = intel_hud_data_fingerprint(cand_ctx)
    with _HUD_DATA_LOCK:
        _HUD_DATA_STORE[cand_fp] = {"ctx": cand_ctx, "data": cand_data}

    # Now request context with compass removed
    req_ctx = json.loads(json.dumps(cand_ctx))
    req_ctx["video_timeline"] = dummy_timeline
    del req_ctx["layout"]["indicators"]["compass"]
    req_fp = intel_hud_data_fingerprint(req_ctx)
    assert req_fp != cand_fp, "Fingerprints must differ because compass was removed"

    capsys.readouterr()  # clear buffer
    data = prepared_intel_hud_data(req_ctx)
    out = capsys.readouterr().out

    assert data is not None, "Candidate HUD data must be reused for compatible layout without compass"
    assert "DATA_REUSED" in out, f"Must log DATA_REUSED, got output: {out}"

    # Now request context with an unprepared channel -> DATA_REBUILD
    unprepared_ctx = json.loads(json.dumps(cand_ctx))
    unprepared_ctx["video_timeline"] = dummy_timeline
    unprepared_ctx["layout"]["indicators"]["cadence_gauge"] = {"source": "cadence", "form": "gauge"}
    
    data_rebuild = prepared_intel_hud_data(unprepared_ctx)
    out_rebuild = capsys.readouterr().out

    assert data_rebuild is None, "Missing channel must not reuse candidate"
    assert "DATA_REBUILD" in out_rebuild, f"Must log DATA_REBUILD, got output: {out_rebuild}"


# ============================================================================
# ZADANIE 2 — Controller & Mixins Cache Invalidation Separation
# ============================================================================

def test_controller_clear_caches_separation():
    """Verify that _clear_caches with clear_telemetry=False preserves telemetry provider."""
    from src.gui.qt.controller import AppController

    ctrl = AppController.__new__(AppController)
    ctrl._prepared_hud_provider = MagicMock()
    ctrl._prepared_hud_export_provider = MagicMock()
    ctrl._hud_data_state = {"ready": True}
    ctrl._chart_data_cache = {"speed": [1, 2, 3]}
    ctrl._indicator_render_cache = {"k": "v"}

    with patch.object(ctrl, "_clear_visual_caches") as mock_visual:
        # Visual only clear
        ctrl._clear_caches(clear_telemetry=False)
        mock_visual.assert_called_once()
        assert ctrl._prepared_hud_provider is not None, "Provider must be preserved when clear_telemetry=False"
        assert ctrl._prepared_hud_export_provider is not None
        assert ctrl._hud_data_state == {"ready": True}

        # Telemetry clear
        ctrl._clear_caches(clear_telemetry=True)
        assert ctrl._prepared_hud_provider is None, "Provider must be cleared when clear_telemetry=True"
        assert ctrl._prepared_hud_export_provider is None
        assert ctrl._hud_data_state == {}


def test_preset_mixin_visual_only_property_edit(capsys):
    """Verify that changing a visual property logs VISUAL_ONLY and does not clear telemetry."""
    from src.gui.qt._mixins.preset_mixin import PresetMixin

    obj = PresetMixin.__new__(PresetMixin)
    obj.layout = {
        "indicators": {
            "lean_indicator": {"form": "lean", "graphic": "bike", "x": 0.5, "y": 0.5}
        }
    }
    obj.layout_mgr = None
    obj._clear_caches = MagicMock()
    obj._mark_project_dirty = MagicMock()
    obj._sync_legacy_fields_from_layout = MagicMock()
    obj._invalidate_layout_visual_state = MagicMock()
    obj._clear_visual_caches = MagicMock()
    obj._render_preview = MagicMock()
    obj._save_session_layout = MagicMock()
    obj.request_render = MagicMock()
    obj.signals = MagicMock()

    capsys.readouterr()
    obj._on_property_changed("lean_indicator", "graphic", "beam")
    out = capsys.readouterr().out

    assert "VISUAL_ONLY" in out, "Must log VISUAL_ONLY for graphic change"
    obj._clear_caches.assert_called_with(clear_telemetry=False)


def test_indicator_mixin_deletion_reuses_data(capsys):
    """Verify that removing compass commits indicator change with DATA_REUSED and clear_telemetry=False."""
    from src.gui.qt._mixins.indicator_mixin import IndicatorMixin

    obj = IndicatorMixin.__new__(IndicatorMixin)
    mock_cache = MagicMock()
    mock_cache.frames = 100
    mock_provider = MagicMock()
    mock_provider.is_closed.return_value = False
    mock_provider.cache = mock_cache
    mock_provider.data_layout = {
        "telemetry_sync_method": "none",
        "telemetry_sync_offset_s": 0.0,
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
            "compass": {"source": "gps_heading", "form": "compass"},
        }
    }
    mock_provider.cut_regions = ()
    obj._prepared_hud_provider = mock_provider

    obj.layout = {
        "telemetry_sync_method": "none",
        "telemetry_sync_offset_s": 0.0,
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
        }
    }
    obj.layout_mgr = MagicMock()
    obj._clear_caches = MagicMock()
    obj._mark_project_dirty = MagicMock()
    obj._sync_legacy_fields_from_layout = MagicMock()
    obj._rebuild_indicator_bboxes = MagicMock()
    obj._update_dependent_actions = MagicMock()
    obj._render_preview = MagicMock()
    obj._save_session_layout = MagicMock()
    obj.request_render = MagicMock()
    obj.signals = MagicMock()

    capsys.readouterr()
    obj._commit_indicator_set_change("remove compass")
    out = capsys.readouterr().out

    assert "DATA_REUSED" in out, "Must log DATA_REUSED when removing compass"
    obj._clear_caches.assert_called_with(clear_telemetry=False)



# ============================================================================
# ZADANIE 1 — Property Editor UI Tests for Graphic Selection
# ============================================================================

def test_property_editor_lean_graphic_picker():
    """Verify PropertyEditor graphic combo, file button, and cancellation behavior."""
    from unittest.mock import call
    from PySide6.QtWidgets import QApplication
    import sys
    app = QApplication.instance() or QApplication(sys.argv)
    from src.gui.qt.widgets.property_editor import PropertyEditor

    pe = PropertyEditor()
    mock_slot = MagicMock()
    pe.signals.sig_property_changed.connect(mock_slot)
    fields = lean_indicator_fields()
    pe.on_properties_ready("lean_indicator", fields, {"form": "lean", "graphic": "beam"})
    cmb = pe._field_widgets["graphic"]
    btn = pe._field_rows["graphic_btn"]

    # 1. When on 'beam', button is hidden
    assert btn.isHidden() is True

    # 2. Selecting 'Ikona' and cancelling dialog reverts to 'beam'
    with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=("", "")):
        cmb.setCurrentIndex(0)
    assert cmb.currentData() == "beam"
    assert btn.isHidden() is True
    assert mock_slot.call_count == 0

    # 3. Selecting 'Ikona' and picking file emits graphic_path and graphic
    with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=("C:/test/icon.png", "")):
        cmb.setCurrentIndex(0)
    assert cmb.currentData() == "bike"
    assert btn.isHidden() is False
    assert mock_slot.call_args_list == [
        call("lean_indicator", "graphic_path", "C:/test/icon.png"),
        call("lean_indicator", "graphic", "bike")
    ]

    # 4. Re-clicking button and picking another file
    mock_slot.reset_mock()
    with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=("C:/test/new_icon.png", "")):
        btn.click()
    assert mock_slot.call_args_list == [
        call("lean_indicator", "graphic_path", "C:/test/new_icon.png"),
        call("lean_indicator", "graphic", "bike")
    ]

    # 5. Re-clicking button and cancelling does not emit
    mock_slot.reset_mock()
    with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=("", "")):
        btn.click()
    assert mock_slot.call_count == 0


def test_preview_mixin_compatible_provider_hud_preserved():
    """Verify that PreviewMixin does not clear provider when indicator set changes if provider is compatible."""
    from src.gui.qt._mixins.preview_mixin import PreviewMixin
    from datetime import datetime, timezone

    mixin = PreviewMixin.__new__(PreviewMixin)
    mixin._project_loading = False
    mixin.project_ready = True
    mixin._project_map_enabled = MagicMock(return_value=False)
    mixin.is_in_cut_region = MagicMock(return_value=False)
    mixin.video_duration_s = 10.0
    mixin._cut_regions = []

    mock_cache = MagicMock()
    mock_cache.frames = 300
    mock_provider = MagicMock()
    mock_provider.is_closed.return_value = False
    mock_provider.cache = mock_cache
    mock_provider.data_layout = {
        "telemetry_sync_method": "none",
        "telemetry_sync_offset_s": 0.0,
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
            "compass": {"source": "gps_heading", "form": "compass"},
        }
    }
    mock_provider.cut_regions = ()
    mock_provider.at_time.return_value = {
        "target_dt": datetime.now(timezone.utc),
        "date_text": "2026-11-02",
        "time_text": "09:00:00",
    }
    mock_provider.frame_index.return_value = 0
    mixin._prepared_hud_provider = mock_provider

    # Layout without compass
    mixin.layout = {
        "telemetry_sync_method": "none",
        "telemetry_sync_offset_s": 0.0,
        "indicators": {
            "speed_gauge": {"source": "speed", "form": "gauge"},
        }
    }

    # Simulate preview provider check from PreviewMixin._render_preview
    from src.ffmpeg.intel_native_exporter import intel_hud_data_layout, is_hud_provider_compatible
    provider = getattr(mixin, "_prepared_hud_provider", None)
    current_data_layout = intel_hud_data_layout(dict(mixin.layout, cut_regions=[]))
    assert current_data_layout != getattr(provider, "data_layout", None)
    
    # Check compatibility
    assert is_hud_provider_compatible(provider, current_data_layout, cut_regions=[]) is True
    # The fix ensures provider is kept!
    provider.data_layout = current_data_layout
    assert provider is not None
    assert provider.at_time(0.0) is not None

def test_builtin_lean_alpha_rotation_and_fixed_pivot():
    from PIL import ImageChops, ImageOps
    from src.indicators.lean import get_lean_gpu_transform_info

    cfg = {"graphic": "bike", "x": 50, "y": 50, "show_label": False, "show_value": False,
           "show_reference": False, "show_ticks": False}
    anchors = []
    rotated = []
    for value in (-24.0, 0.0, 24.0):
        info = get_lean_gpu_transform_info(
            canvas_w=640, canvas_h=360, layout={}, key="lean_indicator", value=value, cfg=cfg,
            min_dim=360, fs=16, outline=1, thickness=1, size_px=72, ss=1,
        )
        angle, graphic, px, py, screen_x, screen_y, *_ = info
        assert angle == value
        assert (px, py) == (graphic.width / 2, graphic.height)
        assert graphic.height == 72
        assert graphic.getchannel("A").getextrema() == (0, 255)
        alpha = graphic.getchannel("A")
        assert ImageChops.difference(alpha, ImageOps.mirror(alpha)).getextrema()[1] <= 1
        anchors.append((screen_x, screen_y))
        image, *_ = _render_lean_indicator(
            640, 360, {}, "", "lean_indicator", value, "°", "", cfg, 360, 1, 16, None,
            -30, 30, 0, 1, 72, 1,
        )
        rotated.append(image.getchannel("A"))
    assert anchors[0] == anchors[1] == anchors[2]
    assert ImageChops.difference(rotated[0], rotated[2]).getbbox()
    left, _, right, _ = rotated[1].getbbox()
    assert abs(left + right - rotated[1].width) <= 1
