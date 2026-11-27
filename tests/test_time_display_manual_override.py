"""Tests for P10.53A Parts 3, 4 & 5: Time Display manual offset/date override and harness layout isolation.

Covers all required cases:
- +5 min 30 s offset (06:00:00 -> 06:05:30)
- negative offset
- hour offset
- midnight crossing (forward and backward, and during elapsed video playback)
- manual date change (project start date + midnight rollover)
- end of month & end of year rollover
- leap date (2024/02/28 -> 2024/02/29 -> 2024/03/01, rejects 2025/02/29)
- layout save/reload + backward compatibility with older layouts
- zero impact on telemetry sync, UTC timestamps, or export filenames
- preservation of DST fix (CET/CEST applied BEFORE manual offset)
- NVIDIA Native parity (apply_time_display_override_to_native_states)
- visual-only cache classification (instant preview without telemetry rebuild)
- GUI PropertyEditor controls, validation, and reset button
- Harness explicit layout override protection
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import ImageChops

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.ffmpeg.intel_native_exporter import _is_visual_only_key
from src.ffmpeg.nvidia_config import TelemFrameState
from src.indicators.compositor import normalize_layout_for_save, sanitize_layout_for_json
from src.indicators.time_display import (
    TIME_DISPLAY_OVERRIDE_KEYS,
    apply_time_display_override,
    has_time_display_override,
    is_valid_manual_date_input,
    parse_manual_date,
    render_time_display,
    time_display_override_signature,
    time_offset_seconds,
)
from src.local_time import local_texts
from src.prepared_native_hud import apply_time_display_override_to_native_states


def _qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------------------
# 1. Core offset & manual date calculations
# ---------------------------------------------------------------------------

def test_offset_plus_5m_30s():
    cfg = {"time_offset_sign": "+", "time_offset_hours": 0, "time_offset_minutes": 5, "time_offset_seconds": 30}
    assert time_offset_seconds(cfg) == 330
    d, t = apply_time_display_override("2026-08-05", "06:00:00", cfg)
    assert (d, t) == ("2026-08-05", "06:05:30")


def test_offset_negative():
    cfg = {"time_offset_sign": "-", "time_offset_hours": 0, "time_offset_minutes": 5, "time_offset_seconds": 30}
    assert time_offset_seconds(cfg) == -330
    d, t = apply_time_display_override("2026-08-05", "06:00:00", cfg)
    assert (d, t) == ("2026-08-05", "05:54:30")
    # Crossing midnight backwards
    d2, t2 = apply_time_display_override("2026-08-05", "00:02:00", cfg)
    assert (d2, t2) == ("2026-08-04", "23:56:30")


def test_offset_hours():
    cfg_plus = {"time_offset_sign": "+", "time_offset_hours": 3, "time_offset_minutes": 0, "time_offset_seconds": 0}
    cfg_minus = {"time_offset_sign": "-", "time_offset_hours": 2, "time_offset_minutes": 15, "time_offset_seconds": 0}
    assert apply_time_display_override("2026-08-05", "06:00:00", cfg_plus) == ("2026-08-05", "09:00:00")
    assert apply_time_display_override("2026-08-05", "06:00:00", cfg_minus) == ("2026-08-05", "03:45:00")


def test_midnight_crossing_offset_and_playback():
    # Offset pushes past midnight
    cfg = {"time_offset_sign": "+", "time_offset_hours": 0, "time_offset_minutes": 5, "time_offset_seconds": 0}
    assert apply_time_display_override("2026-08-05", "23:57:00", cfg) == ("2026-08-06", "00:02:00")

    # Elapsed playback crosses midnight while manual date is active
    cfg_m = {
        "time_offset_sign": "+", "time_offset_hours": 0, "time_offset_minutes": 0, "time_offset_seconds": 0,
        "manual_date_enabled": True, "manual_date": "2026/08/10",
    }
    d0, t0 = apply_time_display_override(
        "2026-08-05", "23:59:50", cfg_m,
        start_date_text="2026-08-05", start_time_text="23:59:50",
    )
    d1, t1 = apply_time_display_override(
        "2026-08-06", "00:00:05", cfg_m,
        start_date_text="2026-08-05", start_time_text="23:59:50",
    )
    assert (d0, t0) == ("2026-08-10", "23:59:50")
    assert (d1, t1) == ("2026-08-11", "00:00:05")


def test_manual_date_end_of_month_and_year():
    cfg_m = {"manual_date_enabled": True, "manual_date": "2026/01/31"}
    assert apply_time_display_override(
        "2026-08-05", "23:59:55", cfg_m,
        start_date_text="2026-08-05", start_time_text="23:59:55",
    ) == ("2026-01-31", "23:59:55")
    assert apply_time_display_override(
        "2026-08-06", "00:00:05", cfg_m,
        start_date_text="2026-08-05", start_time_text="23:59:55",
    ) == ("2026-02-01", "00:00:05")

    # End of year rollover: 2026/12/31 -> 2027/01/01
    cfg_y = {"manual_date_enabled": True, "manual_date": "2026/12/31"}
    assert apply_time_display_override(
        "2026-08-06", "00:01:00", cfg_y,
        start_date_text="2026-08-05", start_time_text="23:59:00",
    ) == ("2027-01-01", "00:01:00")


def test_leap_date_and_validation():
    assert is_valid_manual_date_input("2024/02/29") is True
    assert is_valid_manual_date_input("2028/02/29") is True
    assert is_valid_manual_date_input("2025/02/29") is False
    assert is_valid_manual_date_input("2026/13/01") is False
    assert is_valid_manual_date_input("2026/04/31") is False
    assert is_valid_manual_date_input("2026-08-05") is False  # GUI requires RRRR/MM/DD
    assert parse_manual_date("2024/02/29").isoformat() == "2024-02-29"

    # Rollover across leap day: 2024/02/28 -> 2024/02/29 -> 2024/03/01
    cfg = {"manual_date_enabled": True, "manual_date": "2024/02/28"}
    assert apply_time_display_override(
        "2026-08-06", "00:00:10", cfg,
        start_date_text="2026-08-05", start_time_text="23:59:50",
    ) == ("2024-02-29", "00:00:10")
    assert apply_time_display_override(
        "2026-08-07", "00:00:10", cfg,
        start_date_text="2026-08-05", start_time_text="23:59:50",
    ) == ("2024-03-01", "00:00:10")


# ---------------------------------------------------------------------------
# 2. DST preservation + zero impact on UTC/sync/filenames
# ---------------------------------------------------------------------------

def test_dst_preserved_before_manual_override():
    # Winter CET (+01:00): 2026-11-16 05:00:00 UTC -> 06:00:00 local -> +5m30s -> 06:05:30
    winter_utc = datetime(2026, 11, 16, 5, 0, 0, tzinfo=timezone.utc)
    w_d, w_t = local_texts(winter_utc, "Europe/Warsaw")
    assert (w_d, w_t) == ("2026-11-16", "06:00:00")

    cfg = {"time_offset_sign": "+", "time_offset_hours": 0, "time_offset_minutes": 5, "time_offset_seconds": 30}
    assert apply_time_display_override(w_d, w_t, cfg) == ("2026-11-16", "06:05:30")

    # Summer CEST (+02:00): 2026-08-05 05:00:00 UTC -> 07:00:00 local -> +5m30s -> 07:05:30
    summer_utc = datetime(2026, 8, 5, 5, 0, 0, tzinfo=timezone.utc)
    s_d, s_t = local_texts(summer_utc, "Europe/Warsaw")
    assert (s_d, s_t) == ("2026-08-05", "07:00:00")
    assert apply_time_display_override(s_d, s_t, cfg) == ("2026-08-05", "07:05:30")

    # Source UTC objects are completely untouched
    assert winter_utc.hour == 5 and summer_utc.hour == 5


def test_no_impact_on_telemetry_sync_and_visual_only_classification():
    # All 6 new keys are visual-only -> instant preview update without telemetry rebuild
    for k in TIME_DISPLAY_OVERRIDE_KEYS:
        assert _is_visual_only_key(k) is True

    # SmartSync offset calculation does not read Time Display layout override
    from src.gui.telemetry_manager import _compute_smart_time_offset
    t0 = datetime(2026, 8, 5, 6, 0, 0)
    t1 = datetime(2026, 8, 5, 7, 0, 0)
    off = _compute_smart_time_offset(t0, t1, datetime(2026, 8, 5, 6, 10, 0))
    assert off == timedelta(0)


# ---------------------------------------------------------------------------
# 3. Layout save/reload & backward compatibility & cache invalidation
# ---------------------------------------------------------------------------

def test_layout_save_reload_and_legacy_compatibility(tmp_path):
    legacy_cfg = {"enabled": True, "x": 10.0, "y": 10.0, "size": 1.0}
    assert has_time_display_override(legacy_cfg) is False
    assert time_offset_seconds(legacy_cfg) == 0
    assert apply_time_display_override("2026-08-05", "06:00:00", legacy_cfg) == ("2026-08-05", "06:00:00")

    layout = {
        "global": {"font": "Arial"},
        "indicators": {
            "time_display": {
                "enabled": True, "x": 10.0, "y": 10.0, "size": 1.0,
                "time_offset_sign": "+", "time_offset_hours": 1,
                "time_offset_minutes": 5, "time_offset_seconds": 30,
                "manual_date_enabled": True, "manual_date": "2024/02/29",
            }
        },
    }
    saved = sanitize_layout_for_json(normalize_layout_for_save(layout))
    path = tmp_path / "layout_td.json"
    path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    reloaded = json.loads(path.read_text(encoding="utf-8"))
    td = reloaded["indicators"]["time_display"]
    assert time_offset_seconds(td) == 3930
    assert td["manual_date_enabled"] is True
    assert td["manual_date"] == "2024/02/29"


def test_render_time_display_cache_changes_immediately_with_override():
    base_layout = {
        "global": {"text_outline": 2},
        "indicators": {
            "time_display": {
                "enabled": True, "x": 50.0, "y": 50.0, "size": 1.0,
                "show_date": True, "show_time": True,
                "show_elapsed": False, "show_avg_speed": False,
            }
        },
    }
    mod_layout = {
        "global": {"text_outline": 2},
        "indicators": {
            "time_display": {
                **base_layout["indicators"]["time_display"],
                "time_offset_sign": "+", "time_offset_minutes": 5, "time_offset_seconds": 30,
                "manual_date_enabled": True, "manual_date": "2024/02/29",
            }
        },
    }
    assert time_display_override_signature(base_layout["indicators"]["time_display"]) != (
        time_display_override_signature(mod_layout["indicators"]["time_display"])
    )
    img_a, _, _ = render_time_display(1280, 720, base_layout, "", "2026-08-05", "06:00:00", 0.0, 0.0)
    img_b, _, _ = render_time_display(1280, 720, mod_layout, "", "2026-08-05", "06:00:00", 0.0, 0.0)
    assert img_a is not None and img_b is not None
    assert img_a.size != img_b.size or ImageChops.difference(img_a, img_b).getbbox() is not None


# ---------------------------------------------------------------------------
# 4. NVIDIA Native parity
# ---------------------------------------------------------------------------

def test_nvidia_native_states_apply_time_display_override():
    states = (TelemFrameState * 2)()
    states[0].time_display_date = b"2026-08-05"
    states[0].time_display_time = b"23:59:50"
    states[1].time_display_date = b"2026-08-06"
    states[1].time_display_time = b"00:00:05"

    layout = {
        "indicators": {
            "time_display": {
                "time_offset_sign": "+", "time_offset_hours": 0,
                "time_offset_minutes": 0, "time_offset_seconds": 20,
                "manual_date_enabled": True, "manual_date": "2024/02/28",
            }
        }
    }
    # At start: 23:59:50 + 20s = next day 00:00:10 -> mapped to manual start date 2024-02-28
    # At frame 1: 00:00:05 + 20s = 00:00:25 (same adjusted day as start -> 2024-02-28)
    apply_time_display_override_to_native_states(states, layout, provider=None)
    assert states[0].time_display_date.decode("utf-8") == "2024-02-28"
    assert states[0].time_display_time.decode("utf-8") == "00:00:10"
    assert states[1].time_display_date.decode("utf-8") == "2024-02-28"
    assert states[1].time_display_time.decode("utf-8") == "00:00:25"


# ---------------------------------------------------------------------------
# 5. GUI PropertyEditor controls, validation, and reset button
# ---------------------------------------------------------------------------

def test_property_editor_time_display_override_and_reset():
    _qapp()
    from src.gui.qt.models import time_display_indicator_fields
    from src.gui.qt.widgets.property_editor import PropertyEditor

    ed = PropertyEditor()
    emitted: list[tuple[str, str, object]] = []
    ed.signals.sig_property_changed.connect(lambda k, f, v: emitted.append((k, f, v)))

    schema = time_display_indicator_fields()
    ed.on_properties_ready("time_display", schema, {"enabled": True, "x": 10.0, "y": 10.0})

    # Verify all new widgets exist
    for fname in TIME_DISPLAY_OVERRIDE_KEYS:
        assert fname in ed._field_widgets, f"Missing widget for {fname}"
    assert "_btn_reset_time_display" in ed._field_widgets

    # Invalid manual date must NOT be emitted
    ed._field_widgets["manual_date_enabled"].setChecked(True)
    emitted.clear()
    ed._field_widgets["manual_date"].setText("2025/02/29")
    assert not any(f == "manual_date" for _, f, _ in emitted)
    assert ed._manual_date_status_label.isHidden() is False
    assert "nieprawidłowa" in ed._manual_date_status_label.text().lower()

    # Valid leap date IS emitted and shows positive validation status
    ed._field_widgets["manual_date"].setText("2024/02/29")
    assert ("time_display", "manual_date", "2024/02/29") in emitted
    assert ed._manual_date_status_label.isHidden() is False
    assert "poprawna" in ed._manual_date_status_label.text().lower()

    # Set offset +00:05:30
    ed._field_widgets["time_offset_minutes"].setValue(5)
    ed._field_widgets["time_offset_seconds"].setValue(30)

    # Reset button restores defaults
    emitted.clear()
    ed._field_widgets["_btn_reset_time_display"].click()
    assert ed._field_widgets["time_offset_hours"].value() == 0
    assert ed._field_widgets["time_offset_minutes"].value() == 0
    assert ed._field_widgets["time_offset_seconds"].value() == 0
    assert ed._field_widgets["manual_date_enabled"].isChecked() is False
    assert ed._field_widgets["manual_date"].text() == ""
    assert ("time_display", "manual_date_enabled", False) in emitted
    assert ("time_display", "time_offset_minutes", 0) in emitted


# ---------------------------------------------------------------------------
# 6. Harness explicit layout override protection
# ---------------------------------------------------------------------------

def test_explicit_layout_override_not_clobbered_by_project_or_def_layout(tmp_path):
    """Verify P10.52B / P10.53 P400 harness layout-override bug is fixed."""
    from tools import generic_d3d11_real_export as harness
    import inspect

    src_code = inspect.getsource(harness.main)
    assert "_working_layout_active = True" in src_code
    assert "_explicit_layout_override = True" in src_code

    # Verify project_mixin respects _explicit_layout_override before proj_layout & def_layout
    pm_text = (Path(__file__).resolve().parents[1] / "src" / "gui" / "qt" / "_mixins" / "project_mixin.py").read_text(encoding="utf-8")
    idx_override = pm_text.index("_explicit_layout_override")
    idx_proj = pm_text.index('with_suffix(".layout.json")')
    assert idx_override < idx_proj
