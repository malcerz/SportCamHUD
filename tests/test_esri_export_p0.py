from src.ffmpeg import intel_native_exporter as intel


def test_hud_candidate_treats_missing_sync_as_explicit_defaults(monkeypatch):
    monkeypatch.setattr(intel, 'is_hud_provider_compatible', lambda *args: True)
    timeline = object()
    common = {'video_timeline': timeline, 'total_frames': 100, 'target_fps': 30, 'start_dt_utc': None}
    cached = {**common, 'layout': {'telemetry_sync_offset_s': 0.0, 'telemetry_sync_method': 'none'}}
    requested = {**common, 'total_frames': 60, 'layout': {}}
    assert intel.is_hud_data_candidate_compatible(cached, {'provider': object()}, requested)[0]
    requested['layout']['telemetry_sync_offset_s'] = 4.0
    assert not intel.is_hud_data_candidate_compatible(cached, {'provider': object()}, requested)[0]
    requested['layout'] = {'telemetry_sync_method': 'manual'}
    assert not intel.is_hud_data_candidate_compatible(cached, {'provider': object()}, requested)[0]
