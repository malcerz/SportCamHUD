"""P10.59L6 regression tests for CPU queue HUD lifecycle and closed export_provider reuse."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest

from src.ffmpeg import intel_native_exporter as ine
from src.multifile import VideoClip, VideoTimeline
from src.prepared_hud_frames import HUDNotReady, HUDProviderClosed
from src.prepared_native_hud import (
    derive_cut_native_states,
    derive_native_states,
    native_states_ready,
    prepare_native_states,
)


def _ctx_with_timeline(cut_regions=None, with_telemetry=True, total_frames=60, shared=None):
    from src.telemetry_processed_cache import LazySampleList

    if shared is None:
        t0 = datetime(2026, 10, 16, 11, 0, 0, tzinfo=timezone.utc)
        duration_s = float(total_frames) / 30.0
        tl = VideoTimeline(
            [VideoClip(path=Path("clip.mp4"), duration_s=duration_s, fps=30.0, frame_count=total_frames)],
        )
        if with_telemetry:
            speed = [(t0 + timedelta(seconds=i * 0.5), float(i + 1)) for i in range(6)]
            gps = [(t0 + timedelta(seconds=i * 0.5), 50.0 + i * 0.0001, 20.0 + i * 0.0001, 100.0) for i in range(6)]
            track_samples = gps
        else:
            speed = []
            gps = []
            track_samples = []
        axis = np.zeros((4, 2))
        shared = {
            "t0": t0,
            "duration_s": duration_s,
            "tl": tl,
            "speed": speed,
            "gps": gps,
            "track_samples": track_samples,
            "field_samples": {
                "compass_hybrid_samples": LazySampleList(axis, tz_aware=False),
                "speed_samples": speed,
                "lean_timelines": {},
            },
        }

    layout = {
        "indicators": {
            "speed_text": {
                "form": "text",
                "x": 1.0,
                "y": 2.0,
                "color": "#fff",
                "font_size": 3.0,
                "field": "speed",
                "decimals": 1,
                "enabled": True,
            }
        }
    }
    if cut_regions:
        layout["cut_regions"] = list(cut_regions)

    return dict(
        layout=layout,
        video_timeline=shared["tl"],
        start_dt_utc=shared["t0"],
        duration_s=shared["duration_s"],
        fit_data={},
        speed_samples=shared["speed"],
        track_samples=shared["track_samples"],
        alt_samples=[],
        iso_samples=None,
        exposure_samples=None,
        temperature_samples=None,
        gpx_speed_samples=None,
        gpx_track_samples=None,
        gpx_alt_samples=None,
        gpx_power_samples=None,
        gpx_atemp_samples=None,
        gpx_hr_samples=None,
        gpx_cad_samples=None,
        gps_track=shared["gps"],
        overlay_w=1920,
        overlay_h=1080,
        font_path="arial.ttf",
        max_distance_m=0,
        tz_offset_hours=2,
        target_fps=30.0,
        total_frames=total_frames,
        effective_rotation=0,
        hud_rotate_180=False,
        field_samples=shared["field_samples"],
    ), shared


def test_prepare_native_states_raises_hud_not_ready_when_closed(tmp_path):
    provider = SimpleNamespace(
        frames=4,
        fps=30.0,
        cache=None,
        is_closed=lambda: True,
        prepare_snapshot=lambda: str(tmp_path / "hud.bin"),
        frame=lambda i, ch=None: {},
        data_layout={},
    )
    with pytest.raises(HUDProviderClosed) as exc_info:
        prepare_native_states(provider)
    assert isinstance(exc_info.value, HUDNotReady)

    # Also returns False cleanly from derive helpers when closed or cache is missing
    other = SimpleNamespace(frames=4, fps=30.0, is_closed=lambda: False, native_states_path=str(tmp_path / "none.bin"))
    assert derive_native_states(provider, other, True, False) is False
    assert derive_cut_native_states(provider, other, np.array([0, 1])) is False
    assert native_states_ready(provider)[0] is False


def test_duck_typed_provider_without_is_closed_and_empty_gps_succeeds(tmp_path):
    static = SimpleNamespace(gps_track=[])
    cache = SimpleNamespace(static=static, frames=3)
    provider = SimpleNamespace(
        frames=3,
        fps=30.0,
        cache=cache,
        prepare_snapshot=lambda: str(tmp_path / "hud_frames.bin"),
        frame=lambda i, ch=None: {"extra_indicators": {}, "date_text": "16.10.2026", "time_text": "11:00:00"},
        data_layout={},
    )
    prepare_native_states(provider)
    ok, reason = native_states_ready(provider, required_frames=3)
    assert ok, reason


@pytest.mark.parametrize("with_telemetry", [True, False])
def test_closed_export_view_in_store_is_detached_and_re_derived_without_telemetry_reread(with_telemetry):
    ine.clear_hud_data_store(force=True)
    try:
        cut_ctx, shared = _ctx_with_timeline(cut_regions=[(0.2, 0.5)], with_telemetry=with_telemetry)
        built = ine.prepare_intel_hud_data(cut_ctx)
        base_prov = built["provider"]
        cut_exp = built["export_provider"]
        assert cut_exp is not base_prov
        assert base_prov.cache is not None
        assert cut_exp.cache is not None

        # Simulate cleanup of previous job's cut view (render_mixin / project_mixin / controller)
        ine.detach_hud_export_provider(cut_exp)
        cut_exp.cleanup()
        assert cut_exp.is_closed()
        assert cut_exp.cache is None
        assert not base_prov.is_closed()
        assert base_prov.cache is not None

        # Uncut queue restore (sources_reloaded=False, e.g. Generic -> CPU) reuses alive base provider
        uncut_ctx, _ = _ctx_with_timeline(cut_regions=None, with_telemetry=with_telemetry, shared=shared)
        reused_uncut = ine.prepared_intel_hud_data(uncut_ctx)
        assert reused_uncut is not None
        assert reused_uncut["provider"] is base_prov
        assert reused_uncut["export_provider"] is base_prov
        ok, reason = native_states_ready(reused_uncut["export_provider"])
        assert ok, reason

        # Another cut job re-derives a live cut view from alive base_prov without re-preparing telemetry
        cut2_ctx, _ = _ctx_with_timeline(cut_regions=[(0.3, 0.7)], with_telemetry=with_telemetry, shared=shared)
        reused_cut2 = ine.prepared_intel_hud_data(cut2_ctx)
        assert reused_cut2 is not None
        assert reused_cut2["provider"] is base_prov
        assert reused_cut2["export_provider"] is not base_prov
        assert not reused_cut2["export_provider"].is_closed()
        assert reused_cut2["export_provider"].cache is not None
        prepare_native_states(reused_cut2["export_provider"])
        ok2, reason2 = native_states_ready(reused_cut2["export_provider"])
        assert ok2, reason2

        # Even if an export_provider is cleaned WITHOUT calling detach first, store repairs it
        stale_exp = reused_cut2["export_provider"]
        stale_exp.cleanup()
        assert stale_exp.is_closed()
        repaired = ine.prepared_intel_hud_data(cut2_ctx)
        assert repaired is not None
        assert repaired["export_provider"] is not stale_exp
        assert not repaired["export_provider"].is_closed()
        assert repaired["export_provider"].cache is not None
        ok3, reason3 = native_states_ready(repaired["export_provider"])
        assert ok3, reason3

        # Once base provider itself is cleaned, store evicts the entry and returns None (never dead cache)
        base_prov.cleanup(force=True)
        assert ine.prepared_intel_hud_data(cut2_ctx) is None
    finally:
        ine.clear_hud_data_store(force=True)


def test_dispatch_queue_job_render_shows_gui_settings_before_readiness_check():
    from src.gui.qt.tabs.render_tab import RenderTab

    calls = []

    class DummyQueue:
        def notify_render_done(self, job_id, **kw):
            calls.append(("notify_done", job_id, kw))

    class DummyCtrl:
        def export_readiness_state(self):
            calls.append(("export_readiness_state",))
            return "failed", "simulated readiness failure"

    job = SimpleNamespace(
        job_id="job-1",
        options={"encoder": "cpu"},
        output_path="out.mp4",
        video_paths=["clip.mp4"],
        fit_path="",
        gpx_path="",
        layout={},
    )
    tab = SimpleNamespace(
        _controller=DummyCtrl(),
        _export_queue=DummyQueue(),
        _queue_wait=None,
        _queue_job_needs_project_load=lambda j: False,
        _restore_job_snapshot_onto_controller=lambda j: calls.append(("restore_snapshot", j.job_id)),
        _show_job_settings_in_gui=lambda j: calls.append(("show_gui", j.options.get("encoder"))),
        _restore_gui_after_queue_job=lambda: calls.append(("restore_gui",)),
        _launch_queue_job=lambda j, o: calls.append(("launch", j.job_id)),
    )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("src.gui.export_queue.validate_job_snapshot", lambda j, translate=None: (True, ""))
        RenderTab._dispatch_queue_job_render(tab, (job, None))

    assert calls[:4] == [
        ("restore_snapshot", "job-1"),
        ("show_gui", "cpu"),
        ("export_readiness_state",),
        ("restore_gui",),
    ]
    assert not any(c[0] == "launch" for c in calls)
