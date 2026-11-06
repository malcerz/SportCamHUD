"""Unit tests for the HUD indicator diagnostics (src/export_hud_report.py)."""
import re

import pytest

from src.export_hud_report import (
    STATUS_CONFIGURED,
    STATUS_SKIPPED,
    STATUS_SUBMITTED,
    build_indicator_records,
    format_hud_summary,
    format_indicator_section,
)


def _layout(indicators, avail=None):
    layout = {
        "global": {"font": "Arial", "text_outline": 3},
        "indicators": indicators,
    }
    if avail is not None:
        layout["_indicator_availability"] = avail
    return layout


def _by_key(records):
    return {r["key"]: r for r in records}


def test_submitted_when_renderer_accepted_descriptor():
    layout = _layout({"speed_text": {"form": "gauge", "x": 50.0, "y": 90.0, "size": 0.2, "enabled": True}})
    recs = _by_key(build_indicator_records(layout, submitted_keys=["speed_text"], submit_ok=True))
    assert recs["speed_text"]["status"] == STATUS_SUBMITTED
    assert recs["speed_text"]["reason"] == ""


def test_disabled_indicator_is_skipped_with_reason():
    layout = _layout({"track_map": {"form": "map", "enabled": False}})
    recs = _by_key(build_indicator_records(layout, submitted_keys=[], submit_ok=True))
    assert recs["track_map"]["status"] == STATUS_SKIPPED
    assert "disabled" in recs["track_map"]["reason"]


def test_unavailable_data_is_skipped_with_availability_reason():
    layout = _layout({"fit_solar_text": {"form": "bar", "enabled": True, "source": "gpx"}}, avail={"fit_solar_text": False})
    reasons = {"fit_solar_text": 'no source available (configured=gpx)'}
    recs = _by_key(build_indicator_records(layout, submitted_keys=[], submit_ok=True, availability_reasons=reasons))
    assert recs["fit_solar_text"]["status"] == STATUS_SKIPPED
    assert recs["fit_solar_text"]["reason"] == 'no source available (configured=gpx)'


def test_enabled_but_not_built_is_skipped_when_submission_reported():
    layout = _layout({"compass": {"form": "gauge", "enabled": True}})
    recs = _by_key(build_indicator_records(layout, submitted_keys=[], submit_ok=True))
    assert recs["compass"]["status"] == STATUS_SKIPPED
    assert "no renderer descriptor" in recs["compass"]["reason"]


def test_rejected_submission_marks_every_indicator_skipped():
    layout = _layout({"speed_text": {"form": "gauge", "enabled": True}})
    recs = _by_key(build_indicator_records(layout, submitted_keys=["speed_text"], submit_ok=False))
    assert recs["speed_text"]["status"] == STATUS_SKIPPED
    assert "rejected" in recs["speed_text"]["reason"]


def test_backend_without_submission_report_never_claims_submitted():
    layout = _layout({"speed_text": {"form": "gauge", "enabled": True}})
    recs = build_indicator_records(layout, submission_reported=False)
    assert recs[0]["status"] == STATUS_CONFIGURED
    text = "\n".join(format_indicator_section(recs, backend="CPU x265", submission_reported=False))
    assert "Submitted: not reported" in text
    assert "SUBMITTED" not in text


def test_rendered_status_is_never_emitted():
    layout = _layout({
        "speed_text": {"form": "gauge", "enabled": True},
        "track_map": {"form": "map", "enabled": False},
    })
    recs = build_indicator_records(layout, submitted_keys=["speed_text"], submit_ok=True)
    text = "\n".join(format_indicator_section(recs, backend="NVIDIA Native D3D11"))
    text += "\n" + "\n".join(format_hud_summary(recs, renderer="NVIDIA Native D3D11 (NVENC)"))
    assert "RENDERED" not in re.sub(r"Rendered: not reported[^\n]*", "", text)


def test_section_counts_match_records():
    layout = _layout({
        "speed_text": {"form": "gauge", "enabled": True},
        "track_map": {"form": "map", "enabled": False},
        "fit_altitude_text": {"form": "bar", "enabled": True},
    })
    recs = build_indicator_records(layout, submitted_keys=["speed_text", "fit_altitude_text"], submit_ok=True)
    lines = format_indicator_section(recs, backend="NVIDIA Native D3D11")
    assert lines[0] == "[HUD INDICATORS]"
    assert "Configured: 3" in lines
    assert "Active: 2" in lines
    assert "Skipped: 1" in lines
    assert "Submitted: 2" in lines
    summary = format_hud_summary(recs, renderer="NVIDIA Native D3D11 (NVENC)", hud_ms_per_frame=0.5)
    assert summary[0] == "[HUD SUMMARY]"
    assert "Configured: 3" in summary and "Submitted: 2" in summary and "Skipped: 1" in summary
    assert "HUD rendering time: 0.500 ms/frame" in summary


def test_summary_states_unmeasured_time_instead_of_inventing_value():
    recs = build_indicator_records(_layout({}), submission_reported=False)
    summary = format_hud_summary(recs, renderer="CPU x265", hud_ms_per_frame=None, submission_reported=False)
    assert "HUD rendering time: not measured by this backend" in summary


def test_per_indicator_block_contains_required_fields():
    layout = _layout({"speed_text": {"form": "gauge", "x": 50.0, "y": 90.0, "size": 0.2, "font": "Arial",
                                       "enabled": True, "shadow": True, "source": "fit"}})
    recs = build_indicator_records(layout, submitted_keys=["speed_text"], submit_ok=True)
    lines = format_indicator_section(recs, backend="NVIDIA Native D3D11")
    for prefix in ("1. speed_text", "Type: gauge", "Field: speed_text", "Source: fit",
                   "Position: x=50, y=90", "Size: 0.2", "Visible: yes", "Font: Arial",
                   "Effects: shadow=True, outline=3", "Status: SUBMITTED"):
        assert any(line.startswith(prefix) for line in lines), prefix


def test_source_extracted_from_availability_reason():
    layout = _layout({"fit_altitude_text": {"form": "bar", "enabled": True}})
    recs = build_indicator_records(layout, submitted_keys=["fit_altitude_text"], submit_ok=True,
                                   availability_reasons={"fit_altitude_text": "source=fit (field=alt)"})
    assert recs[0]["source"] == "fit"


@pytest.mark.parametrize("layout_indicators", [{}, {"speed_text": {"form": "gauge", "enabled": False}}])
def test_empty_hud_produces_zero_submitted(layout_indicators):
    recs = build_indicator_records(_layout(layout_indicators), submitted_keys=[], submit_ok=True)
    text = "\n".join(format_indicator_section(recs, backend="NVIDIA Native D3D11"))
    assert "Submitted: 0" in text
