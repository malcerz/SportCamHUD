"""Comprehensive unit & integration tests for P10.61E2: Interactive Project Loading
& Background Export Preparation.

Covers:
1. LivePreviewFrameProvider vs PreparedHUDFrameProvider exact value parity across:
   - start / middle / end frames,
   - multi-clip timeline with inter-clip gap,
   - activity pauses (ActiveTimeMapper),
   - cut regions (SOURCE vs OUTPUT axis preservation),
   - missing samples / GPSFix=0,
   - DATA_REBIND source switching (FIT <-> GPMF).
2. Pending heavy indicators (Compass, Lean): explicit pending_indicators,
   value=None (never fake 0° or stale data), and seamless zero-jump handoff.
3. Interactive edits during background preparation:
   - visual-only edits -> O(1) no rebuild, LRU frame hit,
   - add/remove indicator & source rebind -> immediate live preview update,
   - sync nudge debounce -> instant live preview + single coalesced BG rebuild,
   - Lean parameter change -> targeted invalidation (Compass/Map untouched),
   - cut region edit -> zero telemetry provider invalidation.
4. Races, stale generation rejection, cancel/close/switch project, cleanup &
   LazySampleList multi-threaded materialization safety.
5. Export readiness UI (RenderTab non-modal status) & backend switch trigger.
6. P10.61C/E2 diagnostic log milestones (first_visible_frame, first_hud_frame,
   basic_telemetry_ready, ui_interactive, full_telemetry_ready, export_ready).
"""

from __future__ import annotations

import copy
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from src.live_preview_provider import LivePreviewFrameProvider
from src.multifile import VideoClip, VideoTimeline
from src.prepared_hud_frames import prepare_export_view
from src.telemetry_resolver import GpmfGpsSeries
from src.telemetry_processed_cache import LazySampleList
from src.telemetry_active_time import ActiveTimeMapper


def _utc(sec: float) -> datetime:
    return datetime(2026, 12, 21, 6, 35, 0, tzinfo=timezone.utc) + timedelta(seconds=sec)


def _make_synthetic_telemetry(
    *,
    duration_s: float = 20.0,
    with_pause: bool = True,
    compass_ready: bool = True,
    lean_ready: bool = True,
):
    """Build deterministic multi-source telemetry (GPMF + FIT + IMU + Compass + Lean)."""
    start_dt = _utc(0.0)
    # 1 Hz GPMF speed/track/alt + GPS with trailing GPSFix=0 gap on last 2s
    speed_samples = []
    track_samples = []
    alt_samples = []
    gps_track = []
    iso_samples = []
    temp_samples = []
    dist = 0.0
    for s in range(int(duration_s) + 1):
        dt = start_dt + timedelta(seconds=s)
        spd = 0.0 if (with_pause and 8 <= s <= 11) else (20.0 + 1.5 * s)
        dist += spd / 3.6
        speed_samples.append((dt, spd))
        track_samples.append((dt, dist))
        alt_samples.append((dt, 200.0 + 0.5 * s))
        iso_samples.append((dt, 100.0 + 10.0 * (s % 5)))
        temp_samples.append((dt, 25.0 + 0.1 * s))
        if s < int(duration_s) - 1:
            gps_track.append((dt, 50.0 + s * 0.0001, 19.0 + s * 0.0001))

    # Wrap speed_samples in GpmfGpsSeries with trailing_no_fix_after so GPSFix=0 tail returns None!
    speed_samples = GpmfGpsSeries(
        speed_samples[:-2],
        source_start=start_dt,
        missing_in_gaps=True,
        trailing_no_fix_after=start_dt + timedelta(seconds=int(duration_s) - 2),
    )

    # FIT data slightly different speed/alt/hr/power so source switching is unambiguous
    fit_speed = [(start_dt + timedelta(seconds=s), 0.0 if (with_pause and 8 <= s <= 11) else (30.0 + 2.0 * s)) for s in range(int(duration_s) + 1)]
    fit_dist = []
    fdist = 0.0
    for dt, spd in fit_speed:
        fdist += spd / 3.6
        fit_dist.append((dt, fdist))
    fit_alt = [(start_dt + timedelta(seconds=s), 310.0 + 1.0 * s) for s in range(int(duration_s) + 1)]
    fit_hr = [(start_dt + timedelta(seconds=s), 130.0 + (s % 15)) for s in range(int(duration_s) + 1)]
    fit_pwr = [(start_dt + timedelta(seconds=s), 210.0 + 5.0 * (s % 10)) for s in range(int(duration_s) + 1)]

    class _FitDict(dict):
        pass

    fit_data = _FitDict(
        speed=fit_speed,
        enhanced_speed=fit_speed,
        distance=fit_dist,
        alt=fit_alt,
        altitude=fit_alt,
        heart_rate=fit_hr,
        power=fit_pwr,
    )
    if with_pause:
        fit_data.active_time_mapper = ActiveTimeMapper(
            active_intervals=[(start_dt, start_dt + timedelta(seconds=8)), (start_dt + timedelta(seconds=12), start_dt + timedelta(seconds=duration_s))],
        )

    lean_samples = [(start_dt + timedelta(seconds=s * 0.5), -15.0 + 1.5 * s) for s in range(int(duration_s * 2) + 1)]
    compass_samples = [(start_dt + timedelta(seconds=s * 0.5), (45.0 + 5.0 * s) % 360.0) for s in range(int(duration_s * 2) + 1)]

    tel = SimpleNamespace(
        start_dt_utc=start_dt,
        speed_samples=speed_samples,
        speed_3d_samples=speed_samples,
        track_samples=track_samples,
        track_3d_samples=track_samples,
        alt_samples=alt_samples,
        iso_samples=iso_samples,
        exposure_samples=[],
        temperature_samples=temp_samples,
        gps_track=gps_track,
        gpx_speed_samples=[],
        gpx_speed_3d_samples=[],
        gpx_track_samples=[],
        gpx_track_3d_samples=[],
        gpx_alt_samples=[],
        gpx_power_samples=[],
        gpx_atemp_samples=[],
        gpx_hr_samples=[],
        gpx_cad_samples=[],
        fit_data=fit_data,
        accelerometer_array=np.zeros((10, 4), dtype=np.float64),
        gyroscope_array=np.zeros((10, 4), dtype=np.float64),
        _compass_ready=compass_ready,
        _lean_ready=lean_ready,
        _lean_roll_cache={"y_0.90": lean_samples} if lean_ready else {},
        _compass_generation=1 if compass_ready else 0,
        _compass_token=("tok", 1) if compass_ready else None,
        _compass_result=SimpleNamespace(samples=compass_samples, diagnostics={"status": "ok"}) if compass_ready else None,
        compass_prepared=lambda cfg: bool(tel._compass_ready),
        lean_prepared=lambda axis="y", smoothing_s=0.0: f"{str(axis).lower()}_{float(smoothing_s or 0.0):.2f}" in tel._lean_roll_cache,
        has_imu_arrays=lambda: True,
        lean_preparation_state=lambda axis="y", smoothing_s=0.0: {
            "state": "ready" if f"{str(axis).lower()}_{float(smoothing_s or 0.0):.2f}" in tel._lean_roll_cache else "preparing",
            "samples": len(lean_samples) if f"{str(axis).lower()}_{float(smoothing_s or 0.0):.2f}" in tel._lean_roll_cache else 0,
            "error": "",
        },
        get_lean_roll_samples=lambda axis="y", smoothing_s=0.0: tel._lean_roll_cache.get(f"{str(axis).lower()}_{float(smoothing_s or 0.0):.2f}", []),
        get_hybrid_compass_samples=lambda cfg=None: (compass_samples if tel._compass_ready else []),
    )
    return tel, lean_samples, compass_samples


def _make_layout(speed_source: str = "fit", *, with_compass: bool = True, with_lean: bool = True):
    inds = {
        "speed_text": {"enabled": True, "form": "text", "source": speed_source, "x": 10.0, "y": 10.0, "label": "Speed", "unit": "km/h"},
        "alt_text": {"enabled": True, "form": "text", "source": "fit", "x": 20.0, "y": 10.0, "label": "Alt", "unit": "m"},
        "dist_text": {"enabled": True, "form": "text", "source": "fit", "x": 30.0, "y": 10.0, "label": "Dist", "unit": "km"},
        "fit_heart_rate_text": {"enabled": True, "form": "text", "source": "fit", "field": "heart_rate", "x": 40.0, "y": 10.0, "label": "HR", "unit": "BPM"},
        "fit_power_text": {"enabled": True, "form": "text", "source": "fit", "field": "power", "x": 50.0, "y": 10.0, "label": "Power", "unit": "W"},
        "iso_text": {"enabled": True, "form": "text", "source": "gpmf", "x": 60.0, "y": 10.0, "label": "ISO"},
        "temp_text": {"enabled": True, "form": "text", "source": "gpmf", "x": 70.0, "y": 10.0, "label": "Temp"},
    }
    if with_compass:
        inds["compass"] = {"enabled": True, "form": "compass", "source": "hybrid", "x": 80.0, "y": 15.0}
    if with_lean:
        inds["lean_indicator"] = {"enabled": True, "form": "lean", "source": "gyro", "axis": "y", "lean_smoothing_s": 0.9, "field": "lean_roll_y", "x": 50.0, "y": 50.0}
    return {
        "width": 1920,
        "height": 1080,
        "global": {"timezone_mode": "utc"},
        "indicators": inds,
    }


def _build_prepared_provider(tel, layout, fps=10.0, duration_s=20.0, timeline=None):
    total_frames = sum(timeline.output_frame_counts(fps)) if timeline is not None else int(round(duration_s * fps))
    lean_tl = tel.get_lean_roll_samples("y", 0.9)
    field_samples = {
        "speed_samples": tel.speed_samples,
        "track_samples": tel.track_samples,
        "alt_samples": tel.alt_samples,
        "iso_samples": tel.iso_samples,
        "exposure_samples": tel.exposure_samples,
        "temperature_samples": tel.temperature_samples,
        "lean_timelines": {"y_0.90": lean_tl, "lean_indicator": lean_tl},
        "compass_hybrid_samples": tel.get_hybrid_compass_samples(),
    }
    ctx = dict(
        layout=copy.deepcopy(layout),
        video_timeline=timeline,
        start_dt_utc=tel.start_dt_utc,
        duration_s=duration_s,
        fit_data=tel.fit_data,
        speed_samples=tel.speed_samples,
        speed_3d_samples=tel.speed_3d_samples,
        track_samples=tel.track_samples,
        track_3d_samples=tel.track_3d_samples,
        alt_samples=tel.alt_samples,
        iso_samples=tel.iso_samples,
        exposure_samples=tel.exposure_samples,
        temperature_samples=tel.temperature_samples,
        gpx_speed_samples=[],
        gpx_speed_3d_samples=[],
        gpx_track_samples=[],
        gpx_track_3d_samples=[],
        gpx_alt_samples=[],
        gpx_power_samples=[],
        gpx_atemp_samples=[],
        gpx_hr_samples=[],
        gpx_cad_samples=[],
        gps_track=tel.gps_track,
        overlay_w=1920,
        overlay_h=1080,
        font_path="",
        field_samples=field_samples,
        max_distance_m=tel.track_samples[-1][1],
        tz_offset_hours=0.0,
        target_fps=fps,
        total_frames=total_frames,
        effective_rotation=0,
        hud_rotate_180=False,
        prepare_native_states=False,
    )
    from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data
    hud_data = prepare_intel_hud_data(ctx)
    return hud_data["provider"]


# =====================================================================
# 1. Parity: LivePreviewFrameProvider vs PreparedHUDFrameProvider
# =====================================================================


def _extract_val(entry):
    if isinstance(entry, tuple) and entry:
        return entry[0]
    return entry


def test_live_vs_prepared_exact_parity_single_clip_pauses_and_missing():
    """LivePreviewFrameProvider matches PreparedHUDFrameProvider 1:1 on start,
    middle, pause boundaries, trailing GPSFix=0, and final frame."""
    tel, _, _ = _make_synthetic_telemetry(duration_s=20.0, with_pause=True, compass_ready=True, lean_ready=True)
    layout = _make_layout("fit")
    fps = 10.0
    total_frames = 200

    live = LivePreviewFrameProvider(
        telemetry=tel, layout=layout, fps=fps, duration_s=20.0,
        total_frames=total_frames, gps_track=tel.gps_track, tz_offset_hours=0.0,
    )
    prepared = _build_prepared_provider(tel, layout, fps=fps, duration_s=20.0)
    try:
        # Check start, pause entry/middle/exit (80..120), GPSFix=0 tail (185..199), end
        sample_frames = [0, 1, 25, 79, 80, 95, 110, 120, 121, 150, 185, 195, 199]
        for idx in sample_frames:
            lf = live.frame(idx)
            pf = prepared.frame(idx)
            assert lf["pending_indicators"] == set()
            assert lf["target_dt"] == pf["target_dt"], f"frame {idx}: target_dt mismatch"
            assert lf.get("gps_fix") == pf.get("gps_fix"), f"frame {idx}: gps_fix mismatch"
            for top_k in ("speed_kmh", "alt_m", "dist_m"):
                lv, pv = lf.get(top_k), pf.get(top_k)
                if pv is None:
                    assert lv is None, f"frame {idx} {top_k}: expected None, got {lv}"
                else:
                    assert lv is not None and abs(float(lv) - float(pv)) <= 1e-6, (
                        f"frame {idx} {top_k}: live={lv} vs prepared={pv}"
                    )
            for key, pval in (pf.get("indicator_values") or {}).items():
                lval = _extract_val((lf.get("indicator_values") or {}).get(key))
                pval = _extract_val(pval)
                if pval is None:
                    assert lval is None, f"frame {idx} indicator {key}: expected None, got {lval}"
                elif isinstance(pval, (int, float)) and not math.isnan(pval):
                    assert lval is not None and abs(float(lval) - float(pval)) <= 1e-6, (
                        f"frame {idx} indicator {key}: live={lval} vs prepared={pval}"
                    )
            for key, pval in (pf.get("extra_indicators") or {}).items():
                lval = _extract_val((lf.get("extra_indicators") or {}).get(key))
                pval = _extract_val(pval)
                if pval is None:
                    assert lval is None, f"frame {idx} extra {key}: expected None, got {lval}"
                elif isinstance(pval, (int, float)) and not math.isnan(pval):
                    assert lval is not None and abs(float(lval) - float(pval)) <= 1e-6, (
                        f"frame {idx} extra {key}: live={lval} vs prepared={pval}"
                    )
    finally:
        live.close()
        prepared.cleanup(force=True)


def test_live_vs_prepared_exact_parity_multiclip_boundaries_and_cuts():
    """LivePreviewFrameProvider matches PreparedHUDFrameProvider across a 2-clip
    timeline with an inter-clip gap AND preserves SOURCE vs OUTPUT cut views."""
    tel, _, _ = _make_synthetic_telemetry(duration_s=25.0, with_pause=False, compass_ready=True, lean_ready=True)
    layout = _make_layout("fit")
    fps = 10.0

    # Two 8-second clips separated by a 4-second real-world gap (0..8s and 12..20s)
    c1 = VideoClip(
        path=Path("clip1.mp4"), duration_s=8.0, fps=fps,
        width=1920, height=1080, frame_count=80,
        global_start_s=0.0, global_end_s=8.0,
        absolute_start_dt=_utc(0.0), absolute_end_dt=_utc(8.0),
    )
    c2 = VideoClip(
        path=Path("clip2.mp4"), duration_s=8.0, fps=fps,
        width=1920, height=1080, frame_count=80,
        global_start_s=8.0, global_end_s=16.0,
        absolute_start_dt=_utc(12.0), absolute_end_dt=_utc(20.0),
    )
    timeline = VideoTimeline(clips=[c1, c2])
    total_frames = sum(timeline.output_frame_counts(fps))

    live = LivePreviewFrameProvider(
        telemetry=tel, layout=layout, fps=fps, duration_s=16.0,
        total_frames=total_frames, video_timeline=timeline,
        gps_track=tel.gps_track, tz_offset_hours=0.0,
    )
    prepared = _build_prepared_provider(tel, layout, fps=fps, duration_s=16.0, timeline=timeline)
    export_view = prepare_export_view(prepared, [(3.0, 6.0)])
    try:
        # Check clip 1 end, exact clip boundary (79 -> 80), clip 2 start/end
        for idx in [0, 29, 60, 79, 80, 81, 120, total_frames - 1]:
            lf = live.frame(idx)
            pf = prepared.frame(idx)
            assert lf["target_dt"] == pf["target_dt"], f"multiclip frame {idx} dt mismatch"
            assert abs(float(lf["indicator_values"]["speed_text"]) - float(pf["indicator_values"]["speed_text"])) <= 1e-6
            assert abs(float(_extract_val(lf["extra_indicators"]["lean_indicator"])) - float(_extract_val(pf["extra_indicators"]["lean_indicator"]))) <= 1e-6
            assert abs(float(_extract_val(lf["extra_indicators"]["compass"])) - float(_extract_val(pf["extra_indicators"]["compass"]))) <= 1e-6

        # OUTPUT export view (with [3.0, 6.0) cut) maps output frame 30 -> source frame 60
        out_f30 = export_view.frame(30)
        src_f60 = live.frame(60)
        assert out_f30["target_dt"] == src_f60["target_dt"]
        assert abs(float(out_f30["indicator_values"]["speed_text"]) - float(src_f60["indicator_values"]["speed_text"])) <= 1e-6
    finally:
        live.close()
        export_view.cleanup(force=True)
        prepared.cleanup(force=True)


# =====================================================================
# 2. Pending Indicators & Zero-Jump Handoff
# =====================================================================


def test_pending_compass_and_lean_never_show_fake_zero_and_handoff_zero_jump():
    """While Compass and Lean are preparing, LivePreviewFrameProvider marks them
    pending (value=None, rendered as '--°', never fake 0°). Once ready, handoff
    to PreparedHUDFrameProvider has 0.0 value jump."""
    tel, lean_samples, compass_samples = _make_synthetic_telemetry(
        duration_s=10.0, with_pause=False, compass_ready=False, lean_ready=False,
    )
    layout = _make_layout("fit", with_compass=True, with_lean=True)
    fps = 10.0
    live = LivePreviewFrameProvider(
        telemetry=tel, layout=layout, fps=fps, duration_s=10.0,
        total_frames=100, gps_track=tel.gps_track, tz_offset_hours=0.0,
    )
    try:
        # Phase A: Both Compass and Lean still computing
        f_pending = live.frame(50)
        assert "compass" in f_pending["pending_indicators"]
        assert "lean_indicator" in f_pending["pending_indicators"]
        assert _extract_val(f_pending["extra_indicators"].get("compass")) is None
        assert _extract_val(f_pending["extra_indicators"].get("lean_indicator")) is None
        # Basic telemetry (Speed, Alt, HR, Power) IS already valid!
        assert f_pending["indicator_values"]["speed_text"] is not None
        assert float(f_pending["indicator_values"]["speed_text"]) > 35.0

        # Verify compositor renders pending indicators cleanly without crashing or showing 0°
        from PIL import Image
        from src.indicators.compositor import render_preview
        base = Image.new("RGBA", (640, 360), (0, 0, 0, 255))
        bboxes = {}
        composed = render_preview(
            base, layout, "", "2026-12-21", "06:35:05",
            float(f_pending["indicator_values"].get("speed_text") or 0.0),
            float(f_pending.get("distance_m") or 0.0),
            alt_value=float(f_pending["indicator_values"].get("alt_text") or 0.0),
            indicator_values=f_pending["indicator_values"],
            extra_indicators=f_pending["extra_indicators"],
            _bboxes=bboxes,
            pending_indicators=f_pending["pending_indicators"],
        )
        assert composed is not None
        assert "lean_indicator" in bboxes
        assert "compass" in bboxes

        # Phase B: Lean completes first, Compass still computing
        tel._lean_roll_cache["y_0.90"] = lean_samples
        f_lean_done = live.frame(50)
        assert "lean_indicator" not in f_lean_done["pending_indicators"]
        assert "compass" in f_lean_done["pending_indicators"]
        assert _extract_val(f_lean_done["extra_indicators"]["lean_indicator"]) is not None
        assert _extract_val(f_lean_done["extra_indicators"].get("compass")) is None

        # Phase C: Compass completes -> zero-jump parity with PreparedHUDFrameProvider
        tel._compass_ready = True
        tel._compass_generation = 2
        tel._compass_token = ("tok", 2)
        tel._compass_result = SimpleNamespace(samples=compass_samples, diagnostics={"status": "ok"})
        f_all_done = live.frame(50)
        assert f_all_done["pending_indicators"] == set()
        assert _extract_val(f_all_done["extra_indicators"]["compass"]) is not None

        prepared = _build_prepared_provider(tel, layout, fps=fps, duration_s=10.0)
        try:
            pf50 = prepared.frame(50)
            assert abs(float(_extract_val(f_all_done["extra_indicators"]["compass"])) - float(_extract_val(pf50["extra_indicators"]["compass"]))) <= 1e-6
            assert abs(float(_extract_val(f_all_done["extra_indicators"]["lean_indicator"])) - float(_extract_val(pf50["extra_indicators"]["lean_indicator"]))) <= 1e-6
            assert abs(float(f_all_done["indicator_values"]["speed_text"]) - float(pf50["indicator_values"]["speed_text"])) <= 1e-6
        finally:
            prepared.cleanup(force=True)
    finally:
        live.close()


# =====================================================================
# 3. Interactive Edits During Background Preparation
# =====================================================================


def test_visual_edit_keeps_live_cache_warm_and_source_rebind_updates_immediately():
    """Visual edits (x, y, color, font_size) must NOT rebuild LivePreviewFrameProvider
    static state or evict LRU frames; source rebind (FIT -> GPMF) updates live values immediately."""
    tel, _, _ = _make_synthetic_telemetry(duration_s=10.0, with_pause=False)
    layout = _make_layout("fit")
    live = LivePreviewFrameProvider(
        telemetry=tel, layout=layout, fps=10.0, duration_s=10.0,
        total_frames=100, gps_track=tel.gps_track, tz_offset_hours=0.0,
    )
    try:
        f50_fit = live.frame(50)
        spd_fit = float(f50_fit["indicator_values"]["speed_text"])
        assert len(live._frame_cache) == 1

        # Visual-only edit: move + resize + recolor
        vis_layout = copy.deepcopy(layout)
        vis_layout["indicators"]["speed_text"]["x"] = 77.5
        vis_layout["indicators"]["speed_text"]["y"] = 88.2
        vis_layout["indicators"]["speed_text"]["color"] = "#FF00AA"
        vis_layout["indicators"]["speed_text"]["font_size"] = 4.2
        rebuilt = live.refresh_for_layout(vis_layout, force=False)
        assert rebuilt is False, "Visual-only edit must NOT rebuild live static state"
        assert len(live._frame_cache) == 1, "Visual-only edit must preserve LRU frame cache"

        # Data source rebind: speed_text from FIT (~40 km/h) -> GPMF (~27.5 km/h)
        gpmf_layout = copy.deepcopy(vis_layout)
        gpmf_layout["indicators"]["speed_text"]["source"] = "gpmf"
        rebuilt_src = live.refresh_for_layout(gpmf_layout, force=False)
        assert rebuilt_src is True, "Source switch must update live static state"
        assert len(live._frame_cache) == 0, "Source switch must clear stale cached frames"

        f50_gpmf = live.frame(50)
        spd_gpmf = float(f50_gpmf["indicator_values"]["speed_text"])
        assert abs(spd_fit - spd_gpmf) > 5.0, f"Expected FIT ({spd_fit}) != GPMF ({spd_gpmf})"
        assert abs(spd_gpmf - 27.5) < 0.1
    finally:
        live.close()


def test_lean_axis_change_during_background_prep_only_marks_lean_pending():
    """Switching Lean axis from y -> x while Compass is ready marks ONLY Lean pending
    and never clears Compass or unrelated telemetry."""
    tel, _, _ = _make_synthetic_telemetry(duration_s=10.0, with_pause=False, compass_ready=True, lean_ready=True)
    layout = _make_layout("fit", with_compass=True, with_lean=True)
    live = LivePreviewFrameProvider(
        telemetry=tel, layout=layout, fps=10.0, duration_s=10.0,
        total_frames=100, gps_track=tel.gps_track, tz_offset_hours=0.0,
    )
    try:
        f_y = live.frame(40)
        assert f_y["pending_indicators"] == set()
        assert f_y["extra_indicators"]["compass"] is not None
        assert f_y["extra_indicators"]["lean_indicator"] is not None

        # User switches Lean axis from y to x (not yet cached in tel._lean_roll_cache)
        layout_x = copy.deepcopy(layout)
        layout_x["indicators"]["lean_indicator"]["axis"] = "x"
        layout_x["indicators"]["lean_indicator"]["field"] = "lean_roll_x"
        live.refresh_for_layout(layout_x, force=True)

        f_x = live.frame(40)
        assert f_x["pending_indicators"] == {"lean_indicator"}
        assert _extract_val(f_x["extra_indicators"].get("lean_indicator")) is None
        # Compass stays ready & untouched!
        assert _extract_val(f_x["extra_indicators"]["compass"]) is not None
    finally:
        live.close()


def test_sync_debounce_coalesces_rapid_nudges_and_blocks_export_until_settled():
    """Rapid sync nudges immediately refresh live preview, report preparing during
    the debounce window, and trigger only ONE background readiness notification."""
    from PySide6.QtWidgets import QApplication
    from src.gui.qt._mixins.sync_mixin import SyncMixin
    from src.gui.qt._mixins.project_mixin import ProjectMixin

    app = QApplication.instance() or QApplication([])
    notify_count = 0
    render_count = 0
    clear_calls = []

    class _DummyCtrl(SyncMixin, ProjectMixin):
        def __init__(self):
            self._project_loading = False
            self.project_ready = True
            self._preview_telemetry_loading = False
            self._interactive_ui_ready_mode = True
            self._hud_load_pending = False
            self._sync_bg_debounce_pending = False
            self._sync_bg_debounce_timer = None
            self.layout = {"indicators": {}}
            self.telemetry = None

        def _clear_caches(self, clear_telemetry=False):
            clear_calls.append(clear_telemetry)

        def _save_session_layout(self):
            pass

        def _render_preview(self):
            nonlocal render_count
            render_count += 1

        def _notify_readiness_changed(self):
            nonlocal notify_count
            notify_count += 1

        def _project_map_enabled(self):
            return False

        def _hud_data_backend_needs_preparation(self):
            return False

    ctrl = _DummyCtrl()
    # 5 rapid sync nudges within 20 ms
    for _ in range(5):
        ctrl._invalidate_after_sync()
        app.processEvents()

    # Live preview updated immediately on every nudge!
    assert render_count == 5
    assert clear_calls == [True] * 5
    # Export readiness reports preparing while debounce timer is pending
    st, reason = ctrl.export_readiness_state()
    assert st == "preparing"
    assert "synchronizacja" in reason.lower()
    assert notify_count == 0

    # Wait for 200 ms debounce timer to fire once
    deadline = time.perf_counter() + 1.0
    while ctrl._sync_bg_debounce_pending and time.perf_counter() < deadline:
        app.processEvents()
        time.sleep(0.01)

    assert ctrl._sync_bg_debounce_pending is False
    assert notify_count == 1
    st_after, _ = ctrl.export_readiness_state()
    assert st_after == "ready"


def test_cut_region_edit_does_not_invalidate_providers():
    """Applying or undoing a cut region must NOT clear _prepared_hud_provider or _live_preview_provider."""
    from src.gui.qt._mixins.cut_mixin import CutMixin

    class _CutCtrl(CutMixin):
        def __init__(self):
            self._cut_regions = []
            self.video_duration_s = 20.0
            self.fps = 30.0
            self._playback_pos = 1.0
            self.video_path = None
            self._prepared_hud_provider = MagicMock(name="prepared")
            self._live_preview_provider = MagicMock(name="live")
            self.signals = SimpleNamespace(
                sig_cut_regions_changed=MagicMock(),
                sig_seek_position=MagicMock(),
            )
            self._render_calls = 0

        def _render_preview(self):
            self._render_calls += 1

    ctrl = _CutCtrl()
    p_before = ctrl._prepared_hud_provider
    l_before = ctrl._live_preview_provider
    ctrl.add_cut_region(2.0, 5.0)
    assert ctrl._cut_regions == [(2.0, 5.0)]
    assert ctrl._prepared_hud_provider is p_before
    assert ctrl._live_preview_provider is l_before
    ctrl.undo_cut_region()
    assert ctrl._cut_regions == []
    assert ctrl._prepared_hud_provider is p_before
    assert ctrl._live_preview_provider is l_before


# =====================================================================
# 4. Races, Stale Rejection, Cancel/Switch & LazySampleList Safety
# =====================================================================


def test_stale_hud_data_prepared_is_rejected_and_cleaned_up():
    """Late PreparedHUDModel result from a superseded generation/edit must NEVER
    overwrite active state and MUST call cleanup() on the stale provider."""
    from src.gui.qt._mixins.project_mixin import ProjectMixin

    stale_prov = MagicMock(name="stale_provider")
    stale_eprov = MagicMock(name="stale_export_provider")
    active_prov = MagicMock(name="active_provider")

    class _DummyCtrl(ProjectMixin):
        def __init__(self):
            self._hud_data_state = {"building": True, "fingerprint": "new", "source_token": ("gen2",)}
            self._prepared_hud_provider = active_prov
            self._prepared_hud_export_provider = active_prov
            self._project_loading = False
            self.signals = SimpleNamespace(
                sig_hud_model_ready=MagicMock(),
                sig_export_readiness_changed=MagicMock(),
            )

        def _hud_source_token(self):
            return ("gen2",)

    ctrl = _DummyCtrl()
    stale_state = {"building": True, "fingerprint": "old", "source_token": ("gen1",)}
    ctrl._on_hud_data_prepared({
        "state": stale_state,
        "prep": None,
        "data": {"provider": stale_prov, "export_provider": stale_eprov},
        "frames": 100,
        "elapsed_s": 0.5,
    })

    # Active provider untouched, stale providers cleaned up!
    assert ctrl._prepared_hud_provider is active_prov
    stale_prov.cleanup.assert_called_once()
    stale_eprov.cleanup.assert_called_once()
    ctrl.signals.sig_hud_model_ready.emit.assert_not_called()


def test_clear_project_closes_live_provider_clears_telemetry_and_cancels_debounce():
    """clear_project() must close _live_preview_provider, clear stale _prepared_hud_provider
    (clear_telemetry=True), cancel sync debounce, and bump generation."""
    from src.gui.qt._mixins.project_mixin import ProjectMixin

    clear_args = []
    live_mock = MagicMock()
    live_mock.is_closed.return_value = False
    cancel_evt = threading.Event()
    debounce_cancelled = False

    class _DummyCtrl(ProjectMixin):
        def __init__(self):
            self._project_load_generation = 3
            self._load_cancel_event = cancel_evt
            self._live_preview_provider = live_mock
            self._prepared_hud_provider = MagicMock()
            self._hud_load_pending = True
            self.project_ready = True
            self._project_loading = True
            self._preview_telemetry_loading = True
            self._hud_prep = None
            self.video_paths = [Path("a.mp4")]
            self.video_path = Path("a.mp4")
            self.telemetry = MagicMock()
            self.signals = SimpleNamespace(
                sig_project_load_state=MagicMock(),
                sig_data_streams_ready=MagicMock(),
                sig_video_duration_ready=MagicMock(),
                sig_video_info_ready=MagicMock(),
            )

        def _cancel_sync_bg_debounce(self):
            nonlocal debounce_cancelled
            debounce_cancelled = True

        def is_using_mpv(self):
            return False

        def _on_playback_stop(self):
            pass

        def _clear_caches(self, clear_telemetry=False):
            clear_args.append(clear_telemetry)

    ctrl = _DummyCtrl()
    ctrl.clear_project()

    assert ctrl._project_load_generation == 4
    assert cancel_evt.is_set()
    assert debounce_cancelled is True
    live_mock.close.assert_called_once()
    assert ctrl._live_preview_provider is None
    assert clear_args == [True], "clear_project MUST pass clear_telemetry=True"
    assert ctrl.project_ready is False


def test_lazy_sample_list_thread_safe_concurrent_materialization():
    """Concurrent materialization of LazySampleList across 8 threads must NEVER
    observe an empty or partially populated list."""
    n = 2000
    arr = np.column_stack([
        np.arange(n, dtype=np.float64) + 1700000000.0,
        np.linspace(0.0, 100.0, n, dtype=np.float64),
    ])
    lazy = LazySampleList(arr, is_vector=False)
    errors = []
    barrier = threading.Barrier(8)

    def worker():
        try:
            barrier.wait()
            items = list(lazy)
            if len(items) != n:
                errors.append(f"len={len(items)} expected={n}")
            elif items[0][1] != 0.0 or abs(items[-1][1] - 100.0) > 1e-6:
                errors.append(f"bad bounds: {items[0]} .. {items[-1]}")
        except Exception as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert not errors, f"Concurrent LazySampleList materialization errors: {errors}"
    assert len(lazy) == n


# =====================================================================
# 5. Export Readiness UI (RenderTab) & Backend Switch
# =====================================================================


def test_render_tab_export_readiness_ui_states_non_modal():
    """RenderTab._update_export_readiness_ui reflects preparing / ready / failed
    non-modally on btn_render and lbl_export_readiness without blocking editing."""
    from src.gui.qt.tabs.render_tab import RenderTab

    state_holder = {"state": "preparing", "reason": "trwa kalibracja kompasu (FIT + IMU)"}

    class _FakeBtn:
        def __init__(self):
            self.text = ""
            self.tooltip = ""
        def setText(self, t):
            self.text = t
        def setToolTip(self, t):
            self.tooltip = t

    class _FakeLbl:
        def __init__(self):
            self.text = ""
            self.visible = False
            self.style = ""
        def setText(self, t):
            self.text = t
        def setVisible(self, v):
            self.visible = bool(v)
        def setStyleSheet(self, s):
            self.style = s

    fake_tab = SimpleNamespace(
        btn_render=_FakeBtn(),
        lbl_export_readiness=_FakeLbl(),
        _rendering=False,
        _cancelling=False,
        _controller=SimpleNamespace(
            project_ready=True,
            export_readiness_state=lambda: (state_holder["state"], state_holder["reason"]),
        ),
    )

    # 1. Preparing state
    RenderTab._update_export_readiness_ui(fake_tab)
    assert "przygotowywanie" in fake_tab.btn_render.text.lower()
    assert fake_tab.lbl_export_readiness.visible is True
    assert "kompasu" in fake_tab.lbl_export_readiness.text.lower()

    # 2. Ready state
    state_holder.update(state="ready", reason="")
    RenderTab._update_export_readiness_ui(fake_tab)
    assert fake_tab.btn_render.text == "EKSPORTUJ"
    assert fake_tab.lbl_export_readiness.visible is False

    # 3. Failed state
    state_holder.update(state="failed", reason="brak danych HUD")
    RenderTab._update_export_readiness_ui(fake_tab)
    assert "błąd" in fake_tab.btn_render.text.lower()
    assert fake_tab.lbl_export_readiness.visible is True
    assert "brak danych" in fake_tab.lbl_export_readiness.text.lower()


def test_render_tab_export_target_change_notifies_readiness():
    """Switching export backend must notify readiness so backend-specific artifacts
    (e.g. nvidia_states.bin) are evaluated before export."""
    from src.gui.qt.tabs.render_tab import RenderTab

    ctrl = SimpleNamespace(
        project_ready=True,
        _schedule_project_map_preparation=MagicMock(),
        _notify_readiness_changed=MagicMock(),
    )
    fake_tab = SimpleNamespace(
        _controller=ctrl,
        _rendering=False,
        _update_export_readiness_ui=MagicMock(),
    )
    RenderTab._on_export_target_changed(fake_tab)
    ctrl._schedule_project_map_preparation.assert_called_once_with(reason="export_target_change")
    ctrl._notify_readiness_changed.assert_called_once()
    fake_tab._update_export_readiness_ui.assert_called_once()


# =====================================================================
# 6. P10.61C/E2 Diagnostic Load Log Milestones
# =====================================================================


def test_project_load_log_distinguishes_all_e2_milestones(tmp_path):
    """Diagnostic log cleanly records and formats first_visible_frame, first_hud_frame,
    basic_telemetry_ready, ui_interactive, full_telemetry_ready, and export_ready."""
    from src.project_load_log import (
        begin_project_load_session,
        finalize_project_load_session,
        record_milestone,
    )

    video = tmp_path / "sample.mp4"
    video.write_bytes(b"\x00" * 64)
    out_dir = tmp_path / "logs"

    session = begin_project_load_session(
        generation=99,
        video_paths=[str(video)],
        backend="intel",
        enabled=True,
        preferred_dir=out_dir,
    )
    assert session is not None
    record_milestone("first_visible_frame", detail="mpv time-pos=0.0s", generation=99)
    record_milestone("basic_telemetry_ready", detail="gps=100", generation=99)
    record_milestone("first_hud_frame", detail="live=True", generation=99)
    record_milestone("ui_interactive", detail="Interactive UI ready", generation=99)
    record_milestone("full_telemetry_ready", detail="Compass + Lean settled", generation=99)
    record_milestone("hud_prep_done", detail="HUD model ready", generation=99)
    record_milestone("export_ready", detail="export_readiness_state=ready", generation=99)
    record_milestone("background_tasks_done", detail="all ready", generation=99)

    log_path = finalize_project_load_session(99, status="READY")
    assert log_path is not None and log_path.exists()
    text = log_path.read_text(encoding="utf-8")
    for expected in (
        "First visible video frame",
        "Basic telemetry available",
        "First composed HUD frame",
        "UI interactive / ready",
        "Full telemetry ready",
        "Export READY",
        "First HUD frame wall",
        "Full telemetry ready wall",
        "Post-UI background tail",
    ):
        assert expected in text, f"Missing expected milestone/metric in load log: {expected}"
