"""HUD indicator diagnostics: counter/source semantics and the real per-backend call paths.

The call-path tests drive the real ``stream_overlay_to_ffmpeg`` (Generic D3D11, Generic -> CPU
fallback, Intel, CPU x265) with only hardware probes mocked, intercept the one-time
``[HUD INDICATORS]`` call and stop the export there. They prove which backend label, which
availability data and how many sections each path produces - not that the hardware works.
"""
from __future__ import annotations

import re
import types
from pathlib import Path

import pytest

import src.export_hud_report as hud
from src.export_hud_report import (
    STATUS_CONFIGURED,
    STATUS_SKIPPED,
    STATUS_SUBMITTED,
    build_indicator_records,
    count_records,
    export_model_availability,
    format_hud_summary,
    format_indicator_section,
)

ROOT = Path(__file__).resolve().parents[1]


def _layout(indicators, avail=None):
    layout = {"global": {"font": "Arial", "text_outline": 2}, "indicators": indicators}
    if avail is not None:
        layout["_indicator_availability"] = avail
    return layout


def _by_key(records):
    return {r["key"]: r for r in records}


# ----------------------------------------------------------------------------- semantics
def test_enabled_but_unavailable_is_not_active_even_when_submitted():
    """NVIDIA hands every enabled descriptor to the DLL; missing data must still not count as Active."""
    layout = _layout({
        "speed_text": {"form": "gauge", "enabled": True, "source": "gpmf"},
        "fit_cadence_text": {"form": "text", "enabled": True, "source": "fit"},
        "track_map": {"form": "map", "enabled": False},
    })
    recs = build_indicator_records(
        layout, submitted_keys=["speed_text", "fit_cadence_text"], submit_ok=True,
        availability={"speed_text": (True, "source=gpmf"), "fit_cadence_text": (False, "no FIT dataset loaded")},
        model_availability={"speed_text": True, "fit_cadence_text": False},
    )
    r = _by_key(recs)
    assert r["fit_cadence_text"]["status"] == STATUS_SUBMITTED
    assert r["fit_cadence_text"]["data_available"] is False
    c = count_records(recs)
    assert (c["configured"], c["enabled"], c["disabled"]) == (3, 2, 1)
    assert (c["active"], c["unavailable"], c["submitted"], c["skipped"]) == (1, 1, 2, 1)
    lines = format_indicator_section(recs, backend="NVIDIA Native D3D11")
    assert "Active: 1" in lines and "Unavailable: 1" in lines and "Submitted: 2" in lines
    assert "Data: unavailable (no FIT dataset loaded)" in lines
    summary = format_hud_summary(recs, renderer="NVIDIA Native D3D11 (NVENC)", hud_ms_per_frame=1.0)
    assert "Active: 1" in summary and "Unavailable: 1" in summary


def test_backend_without_submission_report_skips_unavailable():
    layout = _layout({"fit_heart_rate_text": {"form": "text", "enabled": True},
                      "iso_text": {"form": "text", "enabled": True, "source": "gpmf"}})
    recs = _by_key(build_indicator_records(
        layout, submission_reported=False,
        availability={"fit_heart_rate_text": (False, "no FIT dataset loaded"), "iso_text": (True, "source=gpmf")}))
    assert recs["fit_heart_rate_text"]["status"] == STATUS_SKIPPED
    assert recs["fit_heart_rate_text"]["reason"] == "no FIT dataset loaded"
    assert recs["iso_text"]["status"] == STATUS_CONFIGURED
    c = count_records(list(recs.values()))
    assert (c["active"], c["unavailable"], c["skipped"]) == (1, 1, 1)


def test_configured_resolved_and_unavailable_sources_are_distinguished():
    layout = _layout({
        "alt_text": {"form": "text", "enabled": True, "source": "fit"},
        "temp_text": {"form": "text", "enabled": True, "source": "auto"},
        "exposure_text": {"form": "text", "enabled": True},
    })
    recs = _by_key(build_indicator_records(
        layout, submission_reported=False,
        availability={"alt_text": (False, "no source available (configured=fit)"),
                      "temp_text": (True, "source=gpmf")}))
    alt, temp, exp = recs["alt_text"], recs["temp_text"], recs["exposure_text"]
    assert (alt["source_configured"], alt["source_resolved"]) == ("fit", "none")
    assert alt["source"].startswith("none (unavailable")
    assert (temp["source_configured"], temp["source_resolved"], temp["source"]) == ("auto", "gpmf", "gpmf")
    assert exp["data_available"] is None and exp["source_resolved"] == "not resolved"
    text = "\n".join(format_indicator_section(list(recs.values()), backend="CPU x265", submission_reported=False))
    assert "Source configured: fit" in text and "Source resolved: none" in text
    assert "Source resolved: gpmf" in text and "Data: not checked" in text
    assert "Availability unchecked: 1" in text


def test_export_model_decides_and_check_only_explains_on_conflict():
    layout = _layout({"alt_text": {"form": "text", "enabled": True, "source": "fit"}})
    rec = build_indicator_records(
        layout, submitted_keys=["alt_text"],
        availability={"alt_text": (False, "no source available (configured=fit)")},
        model_availability={"alt_text": True})[0]
    assert rec["data_available"] is True and rec["status"] == STATUS_SUBMITTED
    assert rec["data_reason"].startswith("export model: available; availability check on supplied data:")
    assert rec["source_resolved"] == "not resolved"


def test_export_model_availability_prefers_prepared_provider_then_gui_flags():
    provider = types.SimpleNamespace(cache=types.SimpleNamespace(static=types.SimpleNamespace(
        indicator_availability={"a": True, "b": False})))
    assert export_model_availability(provider, {"_indicator_availability": {"a": False}}) == {"a": True, "b": False}
    assert export_model_availability(None, {"_indicator_availability": {"a": False}}) == {"a": False}
    assert export_model_availability(None, {"indicators": {}}) is None


def test_fit_text_indicator_ignores_configured_source_reproduction():
    """Reproduction of the reported issue: fit_*_text availability always checks the FIT field.

    A layout entry fit_solar_text with source=gpx and NO GPX but a FIT solar column resolves to FIT
    (section 5 of availability.indicator_data_available runs before the configured-source branch).
    The diagnostics report it explicitly instead of silently printing 'gpx' or 'fit'.
    """
    from src.indicators.availability import indicator_data_available
    cfg = {"form": "bar", "enabled": True, "source": "gpx"}
    ok, reason = indicator_data_available("fit_solar_text", cfg, fit_data={"solar": [1.0, 2.0, 3.0]})
    assert ok is True and reason.startswith("source=fit")
    rec = build_indicator_records(_layout({"fit_solar_text": cfg}), submission_reported=False,
                                  availability={"fit_solar_text": (ok, reason)})[0]
    assert (rec["source_configured"], rec["source_resolved"]) == ("gpx", "fit")
    assert "configured source ignored" in rec["source_note"]
    # For ordinary indicators an unavailable explicit source falls back by default.
    temp_cfg = {"enabled": True, "source": "gpx"}
    ok2, reason2 = indicator_data_available("temp_text", temp_cfg,
                                            fit_data={"temperature": [1.0, 2.0]})
    assert ok2 is True and reason2 == "source=fit (fallback from gpx)"
    assert temp_cfg["source"] == "gpx" and temp_cfg["_resolved_source"] == "fit"
    assert temp_cfg["_source_fallback"] is True


@pytest.mark.parametrize("data,expected", [
    ({"fit_data": {"temperature": [10]}, "gpx_atemp_samples": [20], "temperature_samples": [30]}, "fit"),
    ({"gpx_atemp_samples": [20], "temperature_samples": [30]}, "gpx"),
    ({"temperature_samples": [30]}, "gpmf"),
])
def test_temperature_auto_priority(data, expected):
    from src.indicators.availability import resolve_indicator_source
    cfg = {"source": "auto"}
    resolved, fallback, available, reason = resolve_indicator_source("temp_text", cfg, **data)
    assert (resolved, fallback, available) == (expected, True, True)
    assert reason == f"source={expected} (auto)"


def test_temperature_explicit_source_and_fallback_policy():
    from src.indicators.availability import resolve_indicator_source
    sources = {"fit_data": {"temperature": [10]}, "gpx_atemp_samples": [20], "temperature_samples": [30]}
    assert resolve_indicator_source("temp_text", {"source": "gpx"}, **sources)[:3] == ("gpx", False, True)
    assert resolve_indicator_source("temp_text", {"source": "gpmf"}, **sources)[:3] == ("gpmf", False, True)
    fit_only = {"fit_data": {"temperature": [10]}}
    assert resolve_indicator_source("temp_text", {"source": "gpx"}, **fit_only)[:3] == ("fit", True, True)
    assert resolve_indicator_source("temp_text", {"source": "gpx"}, allow_fallback=False, **fit_only)[:3] == ("gpx", False, False)


def test_counters_are_consistent_for_full_and_empty_layouts():
    keys = [f"k{i}" for i in range(6)]
    full = _layout({k: {"form": "text", "enabled": i % 3 != 0} for i, k in enumerate(keys)})
    avail = {k: (i % 2 == 0, "x") for i, k in enumerate(keys)}
    for submitted in (keys, []):
        recs = build_indicator_records(full, submitted_keys=submitted, availability=avail)
        c = count_records(recs)
        assert c["configured"] == c["enabled"] + c["disabled"]
        assert c["enabled"] == c["active"] + c["unavailable"]
        assert c["submitted"] + c["skipped"] == c["configured"]
    empty = build_indicator_records(_layout({k: {"enabled": False} for k in keys}), submitted_keys=[])
    c = count_records(empty)
    assert (c["active"], c["submitted"], c["skipped"]) == (0, 0, 6)


# ----------------------------------------------------------------------------- real call paths
class _Stop(Exception):
    pass


@pytest.fixture
def capture_section(monkeypatch):
    calls = []

    def fake_section(path, records, *, backend, submission_reported=True):
        calls.append(dict(path=path, records=records, backend=backend, submission_reported=submission_reported))
        raise _Stop()

    monkeypatch.setattr(hud, "log_hud_indicator_section", fake_section)
    return calls


def _stream(encoder, tmp_path, **extra):
    from src.ffmpeg.streaming import stream_overlay_to_ffmpeg
    layout = _layout({
        "fit_heart_rate_text": {"form": "text", "enabled": True, "source": "fit"},
        "speed_text": {"form": "gauge", "enabled": True, "source": "gpmf"},
        "iso_text": {"form": "text", "enabled": False},
    })
    kw = dict(ffmpeg_exe="ffmpeg", input_files=[str(tmp_path / "in.mp4")], output_file=str(tmp_path / "out.mp4"),
              duration_s=1.0, start_dt_utc=None, tz_offset_hours=0.0, speed_samples=[(0.0, 10.0), (1.0, 11.0)],
              track_samples=[], alt_samples=[], font_path="", layout=layout, field_samples={},
              fit_data={}, encoder=encoder, render_w=1920, render_h=1080, overlay_w=1920, overlay_h=1080,
              export_log_path=str(tmp_path / "out.log"))
    kw.update(extra)
    with pytest.raises(_Stop):
        stream_overlay_to_ffmpeg(**kw)


def _check_records(call):
    r = _by_key(call["records"])
    assert call["submission_reported"] is False
    assert r["fit_heart_rate_text"]["data_available"] is False      # no FIT -> unavailable, not Active
    assert r["speed_text"]["data_available"] is True                  # GPMF speed supplied
    assert r["iso_text"]["status"] == STATUS_SKIPPED
    c = count_records(call["records"])
    assert (c["active"], c["unavailable"]) == (1, 1)


def test_cpu_x265_path_logs_one_section_with_availability(capture_section, tmp_path):
    _stream("cpu", tmp_path)
    assert len(capture_section) == 1 and capture_section[0]["backend"] == "CPU x265"
    assert capture_section[0]["path"] == str(tmp_path / "out.log")
    _check_records(capture_section[0])


def test_generic_fallback_to_cpu_path(capture_section, tmp_path, monkeypatch):
    import src.ffmpeg.generic_d3d11_exporter as gx

    def fallback(*a, **k):
        raise gx.GenericFallback("rotation container=-180 user=0 not supported in P0")

    monkeypatch.setattr(gx, "plan_generic_export", fallback)
    monkeypatch.delenv("TELEM_GENERIC_ALLOW_CPU_FALLBACK", raising=False)
    with pytest.raises(RuntimeError, match="SILENT_CPU_FALLBACK=NO"):
        _stream("generic", tmp_path)
    log_txt = (tmp_path / "out.log").read_text(encoding="utf-8")
    assert "rotation container=-180 user=0 not supported in P0" in log_txt

    # Explicit opt-in still permits CPU fallback with explicit fallback_reason.
    monkeypatch.setenv("TELEM_GENERIC_ALLOW_CPU_FALLBACK", "1")
    _stream("generic", tmp_path)
    assert len(capture_section) == 1
    assert capture_section[0]["backend"] == "Generic requested -> CPU x265 fallback"
    _check_records(capture_section[0])


def test_generic_d3d11_path(capture_section, tmp_path, monkeypatch):
    import src.ffmpeg.generic_d3d11_exporter as gx
    import src.ffmpeg.generic_d3d11 as gd
    plan = types.SimpleNamespace(adapter_name="Mock Adapter", encoder="hevc_nvenc", main10=True, selection={"adapter": {}},
                                 signal="hlg_bt2020", format_label="Main10/HLG")
    monkeypatch.setattr(gx, "plan_generic_export", lambda *a, **k: plan)
    monkeypatch.setattr(gd, "resolve_generic_encoder_preset", lambda enc, prof: "medium")
    _stream("generic", tmp_path)
    assert len(capture_section) == 1 and capture_section[0]["backend"] == "Generic D3D11 (Mock Adapter)"
    _check_records(capture_section[0])


def test_intel_path(capture_section, tmp_path, monkeypatch):
    import src.ffmpeg.streaming as st
    import src.ffmpeg.intel_native_exporter as ie
    monkeypatch.setattr(st, "resolve_intel_force", lambda **k: types.SimpleNamespace())
    monkeypatch.setattr(st, "intel_device_selection", lambda res: {})
    monkeypatch.setattr(ie, "validate_intel_codec", lambda codec, exe: "hevc")
    _stream("intel", tmp_path)
    assert len(capture_section) == 1 and capture_section[0]["backend"] == "Intel (encoder=intel)"
    _check_records(capture_section[0])


def test_amd_streaming_path_writes_no_duplicate_section(capture_section, monkeypatch, tmp_path):
    """AMD sections come from render_mixin; streaming must not add a second one."""
    import src.ffmpeg.streaming as st

    class _Reached(Exception):
        pass

    def stop(*a, **k):
        raise _Reached()

    monkeypatch.setattr(st.time, "perf_counter", stop)
    with pytest.raises((_Reached, Exception)):
        _stream_amd(tmp_path)
    assert capture_section == []


def _stream_amd(tmp_path):
    from src.ffmpeg.streaming import stream_overlay_to_ffmpeg
    stream_overlay_to_ffmpeg(ffmpeg_exe="ffmpeg", input_files=[str(tmp_path / "in.mp4")],
                             output_file=str(tmp_path / "o.mp4"), duration_s=1.0, start_dt_utc=None,
                             tz_offset_hours=0.0, speed_samples=[], track_samples=[], alt_samples=[], font_path="",
                             layout=_layout({}), field_samples={}, encoder="amd", render_w=1920, render_h=1080,
                             overlay_w=1920, overlay_h=1080)


def test_amd_render_mixin_logs_summary_on_child_and_direct_paths():
    """Static check of the AMD GUI path (no AMD hardware here): one section and one summary per export,
    including the child-process branch that returns early."""
    src = (ROOT / "src/gui/qt/_mixins/render_mixin.py").read_text(encoding="utf-8")
    sec = src.index('backend="AMD Native D3D11"')
    child = src.index("if amd_child_enabled:", sec)
    ret = src.index("return stats", child)
    direct = src.index("stream_overlay_to_ffmpeg(**stream_kwargs)", ret)
    assert src.count('backend="AMD Native D3D11"') == 1
    assert "log_hud_summary(" in src[child:ret], "child path returns without [HUD SUMMARY]"
    assert "log_hud_summary(" in src[direct:direct + 600], "direct path without [HUD SUMMARY]"
    assert "check_availability(" in src[sec - 800:sec] and "export_model_availability(" in src[sec - 800:sec]


def test_nvidia_exporter_passes_export_model_availability():
    src = (ROOT / "src/ffmpeg/nvidia_native_exporter.py").read_text(encoding="utf-8")
    block = src[src.index("hud_records = build_indicator_records("):][:400]
    assert "submitted_keys=_hud_submitted" in block
    assert "availability=check_availability(layout, telemetry=telemetry)" in block
    assert "model_availability=export_model_availability(provider, layout)" in block
    assert len(re.findall(r"log_hud_indicator_section\(", src)) == 1
    assert len(re.findall(r"log_hud_summary\(", src)) == 1
