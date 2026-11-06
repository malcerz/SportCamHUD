"""One map geometry, independent of every other indicator's source."""
import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from src.gui.telemetry_manager import TelemetryDataManager
from src.map_gps import map_track, map_headings

T0 = datetime(2026, 10, 5, 4, 30, tzinfo=timezone.utc)


def track(lat=54., lon=18., count=50, step=.0001):
    return [(T0+timedelta(seconds=i), lat, lon+i*step) for i in range(count)]


def manager():
    tm = TelemetryDataManager()
    tm.gps_track = track(51., 15.)
    tm.gpx_gps_track = track(53., 17.)
    tm.fit_gps_track = track()
    return tm


@pytest.mark.parametrize('requested, expected', [('auto', 'fit'), ('fit', 'fit'), ('gpx', 'gpx'), ('gpmf', 'fit')])
def test_external_priority_including_legacy_camera_preference(requested, expected):
    tm = manager()
    selected, source = tm.resolve_gps_track(requested)
    assert source == expected and selected.source == expected
    assert selected is tm.resolve_gps_track(requested)[0]
    assert len(selected) == 50


def test_gpx_before_camera_and_explicit_empty_fit_fallback_is_diagnosed():
    tm = manager()
    tm.fit_gps_track = [(T0, float('nan'), 18.)]
    assert tm.resolve_gps_track('auto')[1] == 'gpx'
    assert tm.resolve_gps_track('fit')[1] == 'gpx'
    assert 'no usable GPS' in tm.map_gps_diagnostics['fallback']
    tm.gpx_gps_track = []
    assert tm.resolve_gps_track('fit')[1] == 'gpmf'
    assert tm.map_gps_diagnostics['sources']['fit']['rejected'] == 1


@pytest.mark.parametrize('source', ['fit', 'gpx', 'gpmf'])
def test_validation_removes_isolated_jump_without_modifying_raw(source):
    raw = track()
    raw[12] = (raw[12][0], 16., -24.)
    original = copy.deepcopy(raw)
    selected = map_track(raw, source)
    assert raw == original and len(selected) == 49
    assert selected.stats['isolated_jumps'] == 1
    assert all(p[1] == 54 for p in selected)


def test_unstable_acquisition_prefix_removed_but_fast_real_ride_retained():
    raw = [(T0+timedelta(seconds=i/10), 16+i%5, -24+i%7) for i in range(30)]
    good = [(T0+timedelta(seconds=4+i), 54., 18+i*.001) for i in range(100)]
    selected = map_track(raw+good)
    assert selected == good and selected.stats['isolated_jumps'] == 30
    assert len(map_track(track(step=.0015))) == 50  # ~350 km/h at this latitude


def test_gap_remains_in_fit_and_never_fills_with_camera_samples():
    tm = manager()
    tm.fit_gps_track = [p for i, p in enumerate(tm.fit_gps_track) if not 10 <= i <= 30]
    selected, source = tm.resolve_gps_track()
    assert source == 'fit' and len(selected) == 29
    assert selected[10][0]-selected[9][0] == timedelta(seconds=22)
    assert all(p[1] == 54 for p in selected)


def test_view_uses_aligned_absolute_time_and_invalidates_on_resync():
    tm = manager()
    first, _ = tm.resolve_gps_track()
    tm.fit_gps_track = [(dt-timedelta(seconds=3.25), lat, lon) for dt, lat, lon in tm.fit_gps_track]
    second, _ = tm.resolve_gps_track()
    assert second is not first
    assert second[0][0] == T0-timedelta(seconds=3.25)
    assert tm.gps_track[0][0] == T0


def test_map_heading_and_provider_use_selected_track_not_camera_indicator():
    from src.indicators.frame_data import prepare_overlay_frame_data
    from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data
    from tests.test_prepare_on_load_contract import _hud_ctx
    selected = map_track(track(count=11), 'fit')
    layout = {'indicators': {'track_map': {'form': 'map', 'enabled': True, 'source': 'gpmf',
        'gps_source': 'auto', 'map_orientation': 'track_up', 'map_rotation_smoothing_s': 0}}}
    ctx, _ = _hud_ctx(layout, start_dt_utc=T0, speed_samples=[], track_samples=[], alt_samples=[], gps_track=selected)
    data = prepare_intel_hud_data(ctx)
    provider = data['provider']
    for frame in (30, 90, 150, 240):
        actual = provider.frame(frame)
        scalar = prepare_overlay_frame_data(layout=layout, target_dt=actual['target_dt'], tz_offset_hours=2,
            start_dt_utc=T0, speed_samples=[], track_samples=[], alt_samples=[], gps_track=selected,
            total_frames=ctx['total_frames'], current_index=frame,
            resolve_value=lambda *args, **kwargs: 270.)
        assert actual['map_heading'] is not None
        assert actual['map_heading'] == pytest.approx(scalar['map_heading'], abs=1e-7)
        assert actual['map_heading'] < 100  # east, never the unrelated camera heading 270
        assert actual['gps_track'] == selected and scalar['gps_track'] is selected
    assert data['export_provider'].frame(90)['map_heading'] == provider.frame(90)['map_heading']


def test_tile_planner_uses_validated_route_without_network(monkeypatch):
    from src.project_preparation import map_requirements, MapConsumer
    import socket
    monkeypatch.setattr(socket, 'create_connection', lambda *a, **kw: pytest.fail('planning tried network'))
    raw = track()
    raw[15] = (raw[15][0], 16., -24.)
    selected = map_track(raw, 'fit')
    layout = {'indicators': {'track_map': {'form': 'map', 'enabled': True, 'zoom': 10, 'size': 13,
        'map_style': 'satellite', 'map_orientation': 'track_up'}}}
    consumers = [MapConsumer('preview', 960), MapConsumer('export:amd', 3840, align16=True)]
    assert map_requirements(layout, raw, consumers)[0].tiles == map_requirements(layout, selected, consumers)[0].tiles
    assert len(map_requirements(layout, selected, consumers)[0].tiles) < 100


def test_fit_without_gps_falls_back_to_gpmf_with_diagnosed_reason():
    tm = manager()
    tm.fit_gps_track = []
    assert tm.resolve_gps_track('auto')[1] == 'gpx'  # FIT without GPS yields to GPX, never to the camera
    tm.gpx_gps_track = []
    selected, source = tm.resolve_gps_track('auto')
    assert source == 'gpmf' and selected.source == 'gpmf'
    assert tm.map_gps_diagnostics['fallback'] == 'FIT and GPX have no usable GPS route'
    assert tm.map_gps_diagnostics['sources']['fit']['valid'] == 0


def test_render_preparation_feeds_the_selected_route_not_the_camera_route(monkeypatch):
    from src.render_preparation import RenderPreparationService
    captured = {}
    monkeypatch.setattr(RenderPreparationService, 'get_or_build',
                        classmethod(lambda cls, **kw: captured.update(kw) or 'built'))
    tm = manager()
    layout = {'indicators': {'track_map': {'form': 'map', 'enabled': True, 'gps_source': 'auto'}}}
    RenderPreparationService.prepare(options={}, telemetry=tm, layout=layout, video_paths=['no_such.mp4'],
                                     total_frames=10, target_fps=30.)
    assert captured['gps_track'].source == 'fit' and captured['gps_track'][0][1] == 54.
    tm.fit_gps_track = []
    tm.gpx_gps_track = []
    RenderPreparationService.prepare(options={}, telemetry=tm, layout=layout, video_paths=['no_such.mp4'],
                                     total_frames=10, target_fps=30.)
    assert captured['gps_track'].source == 'gpmf'


def test_render_cache_key_carries_the_map_gps_contract():
    from src.render_preparation import RenderPreparationService as R
    kw = dict(video_paths=[], total_frames=10, target_fps=30.)
    auto = {'indicators': {'track_map': {'enabled': True, 'gps_source': 'auto'}}}
    fit = {'indicators': {'track_map': {'enabled': True, 'gps_source': 'fit'}}}
    assert R.compute_cache_key(layout=auto, **kw) == R.compute_cache_key(layout=copy.deepcopy(auto), **kw)
    assert R.compute_cache_key(layout=auto, **kw) != R.compute_cache_key(layout=fit, **kw)


def test_stuck_cold_start_fix_far_from_a_long_route_is_removed_but_a_real_gap_is_kept():
    stuck = [(T0+timedelta(seconds=i/10), 41.286713, -84.4543025) for i in range(450)]  # 45 s, constant
    ride = [(T0+timedelta(seconds=45+i), 54., 18+i*.0005) for i in range(1800)]
    selected = map_track(stuck+ride, 'gpmf')
    assert selected == ride and selected.stats['isolated_jumps'] == 450
    # The same far cluster after a plausible time gap is not an impossible jump: keep both.
    later = [(T0+timedelta(days=2, seconds=i), 41.286713, -84.4543025) for i in range(60)]
    assert len(map_track(ride+later, 'gpmf')) == len(ride)+len(later)


def test_resilience_short_valid_segments_never_removed_by_duration():
    # Standalone short valid segment (3s)
    short = [(T0+timedelta(seconds=i), 54.321, 18.654+i*.0002) for i in range(4)]
    orig = copy.deepcopy(short)
    assert map_track(short, 'fit') == short and short == orig
    # Short 5s valid segment separated from main ride by a 1-point impossible jump
    pre = [(T0+timedelta(seconds=i), 54.331, 18.597+i*.0001) for i in range(6)]
    jump = [(T0+timedelta(seconds=6), 16.4, -24.1)]
    main = [(T0+timedelta(seconds=7+i), 54.332, 18.598+i*.0001) for i in range(300)]
    raw = pre + jump + main
    orig_raw = copy.deepcopy(raw)
    selected = map_track(raw, 'gpmf')
    assert selected == pre + main and selected.stats['isolated_jumps'] == 1
    assert raw == orig_raw


def test_resilience_multiclip_long_stop_garmin_pause_and_long_gap_return():
    # Multi-clip recording with inter-clip gap + long stationary stop (20 min) + Garmin pause (45 min) + tunnel gap (15 min)
    clip1 = [(T0+timedelta(seconds=i), 54.30, 18.50+i*.0001) for i in range(120)]
    stop = [(T0+timedelta(seconds=120+i), 54.30, 18.512) for i in range(1200)]
    pause_resume = [(T0+timedelta(seconds=1320+2700+i), 54.31, 18.53+i*.0001) for i in range(180)]
    after_long_gap = [(T0+timedelta(seconds=1320+2700+180+900+i), 54.35, 18.58+i*.0001) for i in range(120)]
    raw = clip1 + stop + pause_resume + after_long_gap
    orig = copy.deepcopy(raw)
    selected = map_track(raw, 'fit')
    assert selected == raw and selected.stats['rejected'] == 0
    assert raw == orig


@pytest.mark.parametrize('bad_seconds', [30, 60, 90, 120])
def test_resilience_bad_gps_for_30_to_120_seconds_rejected_without_touching_raw(bad_seconds):
    bad = [(T0+timedelta(seconds=i), 41.2867, -84.4543+(i%3)*.00001) for i in range(bad_seconds)]
    good = [(T0+timedelta(seconds=bad_seconds+i), 54.33, 18.60+i*.0002) for i in range(300)]
    raw = bad + good
    orig = copy.deepcopy(raw)
    selected = map_track(raw, 'gpmf')
    assert selected == good
    assert selected.stats['isolated_jumps'] == bad_seconds
    assert raw == orig


def test_resilience_multiple_jumps_reconnect_valid_route_and_reject_cold_start():
    # 60s bad cold-start island + 200s valid ride chopped by 3 impossible jumps into four 50s segments
    bad = [(T0+timedelta(seconds=i), 41.2867, -84.4543) for i in range(60)]
    good = []
    jumps = []
    for seg in range(4):
        base = 60 + seg * 51
        for k in range(50):
            good.append((T0+timedelta(seconds=base+k), 54.33, 18.60+(seg*50+k)*.0002))
        if seg < 3:
            jumps.append((T0+timedelta(seconds=base+50), 16.0+seg, -24.0-seg))
    raw = sorted(bad + good + jumps, key=lambda p: p[0])
    orig = copy.deepcopy(raw)
    selected = map_track(raw, 'gpmf')
    assert selected == good
    assert selected.stats['isolated_jumps'] == len(bad) + len(jumps)
    assert raw == orig


def test_trimmed_timeline_frame_to_absolute_and_media_window_advance_marker():
    from pathlib import Path
    from src.multifile import VideoClip, VideoTimeline, timeline_absolute_ranges
    from src.project_preparation import media_window
    fps = 30.0
    t0 = T0.replace(tzinfo=None)
    full = VideoTimeline([
        VideoClip(Path('GX010344.MP4'), duration_s=300.0, fps=fps, absolute_start_dt=t0, timestamp_reliable=True),
    ], base_dt=t0)
    trimmed = full.subset_excluding([(0.0, 180.0), (190.0, 300.0)])
    assert trimmed.frame_to_absolute(0, fps) == t0 + timedelta(seconds=180.0)
    assert trimmed.frame_to_absolute(150, fps) == t0 + timedelta(seconds=185.0)
    assert timeline_absolute_ranges(trimmed) == [(t0 + timedelta(seconds=180.0), t0 + timedelta(seconds=190.0))]
    assert media_window(trimmed, t0, 10.0, margin_s=2.0) == (
        t0 + timedelta(seconds=178.0),
        t0 + timedelta(seconds=192.0),
    )
