"""Network-free geometry audit, called by the canonical first-preview harness."""
import copy
import json
from pathlib import Path


def audit(ctrl, directory):
    from src.project_preparation import map_requirements, route_tiles, window_track, _consumer_geometry
    from src.map_gps import map_track
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    selected, source = ctrl.telemetry.resolve_gps_track(ctrl.layout.get('indicators', {}).get('track_map', {}).get('gps_source', 'auto'))
    raw = ctrl.telemetry.gps_track
    layout = copy.deepcopy(ctrl.layout)
    cfg = layout.setdefault('indicators', {}).setdefault('track_map', {})
    zoom_level = int(cfg.get('zoom', 10))
    cfg.update(enabled=True, zoom=zoom_level)
    layout.pop('_indicator_availability', None)
    consumers = ctrl._project_map_consumers()
    window = ctrl._project_map_window()
    baseline = set()
    before_consumers = {}
    for consumer in consumers:
        zoom, size = _consumer_geometry(consumer, cfg)
        keys = route_tiles(window_track(raw, window), zoom, size)
        baseline.update(keys)
        before_consumers[consumer.label] = dict(zoom=zoom, footprint_px=size, unique_tiles=len(keys))
    rows = {}
    for label, track in [('gpmf_validated', map_track(raw, 'gpmf')), ('selected', selected)]:
        reqs = map_requirements(layout, track, consumers, window)
        rows[label] = dict(source=getattr(track, 'source', None), points=len(track),
            unique_tiles=len(set(t for req in reqs for t in req.tiles)),
            consumers={req.key: req.per_consumer for req in reqs})
    provider = getattr(ctrl, '_prepared_hud_provider', None)
    prepared = getattr(getattr(getattr(provider, 'cache', None), 'static', None), 'gps_track', None)
    consistency = dict(
        export_track_source=getattr(ctrl._project_map_gps_track(), 'source', None),
        preview_provider_track_equals_export_track=list(prepared) == list(ctrl._project_map_gps_track()) if prepared is not None else None,
        preview_provider_points=len(prepared) if prepared is not None else None)
    result = dict(consistency=consistency, video=str(ctrl.video_path), fit=str(ctrl.fit_path), gpx=str(getattr(ctrl, 'gpx_path', '')),
        zoom=zoom_level, before=dict(source='gpmf', points=len(raw), unique_tiles=len(baseline), consumers=before_consumers),
        after=rows, diagnostics=ctrl.telemetry.map_gps_diagnostics,
        sync_offset_s=ctrl.telemetry.telemetry_sync_offset_s, clip_offsets=ctrl.telemetry.telemetry_sync_clip_offsets_s,
        network_requests=0)
    (output/'gps_audit.json').write_text(json.dumps(result, indent=2, default=str), encoding='utf-8')
    # Aligned test fixture only, explicitly derived from the verified FIT pair.
    if source == 'fit':
        from datetime import timezone
        points = ''.join(f'<trkpt lat="{lat}" lon="{lon}"><time>{(dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")}</time></trkpt>'
                         for dt, lat, lon in selected)
        (output/'verified_fit_test_fixture.gpx').write_text(
            '<?xml version="1.0"?><gpx version="1.1" creator="SportCamHUD test fixture" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
            + points + '</trkseg></trk></gpx>', encoding='utf-8')
    return result
