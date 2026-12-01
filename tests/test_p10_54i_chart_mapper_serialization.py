"""P10.54I: skip-pauses chart histories keep their ActiveTimeMapper through the JSON/columnar cache.

The prepared HUD provider saves its RenderTelemetryCache as columns + manifest and reloads it
(also in export child processes). Without the pause model, chart.py compared the raw frame time with
the pause-compressed chart axis and clamped the cursor to the right edge.
"""
from datetime import datetime, timedelta

from src.indicators.chart_builder import ChartHistory
from src.render_telemetry_cache import RenderTelemetryStatic
from src.telemetry_active_time import ActiveTimeMapper
from src.telemetry_resolver import _map_wall_to_seconds


def _history_with_pause():
    t0 = datetime(2026, 11, 30, 14, 3, 18)
    pause_start, pause_end = t0 + timedelta(minutes=3), t0 + timedelta(minutes=36)
    end = t0 + timedelta(minutes=70)
    mapper = ActiveTimeMapper([(t0, pause_start), (pause_end, end)])
    active_s = mapper.total_active_seconds
    ts = [t0 + timedelta(seconds=s) for s in range(0, int(active_s), 60)]
    hist = ChartHistory([100.0] * len(ts), ts, chart_start_dt=t0, chart_end_dt=t0 + timedelta(seconds=active_s),
                        time_scope="activity", active_time_mapper=mapper, skip_pauses=True, base_start_dt=t0)
    return hist, mapper


def test_chart_history_round_trip_keeps_active_time_mapper():
    hist, mapper = _history_with_pause()
    static = RenderTelemetryStatic(chart_data={"fit_heart_rate_text": hist})
    restored = RenderTelemetryStatic.from_dict(static.to_dict()).chart_data["fit_heart_rate_text"]
    assert restored.skip_pauses is True
    assert restored.active_time_mapper is not None
    assert restored.active_time_mapper.active_intervals == mapper.active_intervals
    target = datetime(2026, 11, 30, 14, 50, 35)
    assert _map_wall_to_seconds(restored.active_time_mapper, target) == _map_wall_to_seconds(mapper, target)


def test_restored_mapper_places_cursor_inside_axis():
    hist, _ = _history_with_pause()
    restored = RenderTelemetryStatic.from_dict(
        RenderTelemetryStatic(chart_data={"k": hist}).to_dict()).chart_data["k"]
    target = datetime(2026, 11, 30, 14, 50, 35)
    sec = _map_wall_to_seconds(restored.active_time_mapper, target)
    aligned = restored.base_start_dt + timedelta(seconds=sec)
    pos = (aligned - restored.chart_start_dt) / (restored.chart_end_dt - restored.chart_start_dt)
    assert 0.0 < pos < 1.0


def test_history_without_mapper_still_round_trips():
    t0 = datetime(2026, 11, 30, 14, 0, 0)
    hist = ChartHistory([1.0, 2.0], [t0, t0 + timedelta(seconds=1)])
    restored = RenderTelemetryStatic.from_dict(
        RenderTelemetryStatic(chart_data={"k": hist}).to_dict()).chart_data["k"]
    assert restored.active_time_mapper is None
    assert list(restored) == [1.0, 2.0]


def _disk_cache(tmp_path, hist):
    import numpy as np
    from src.render_telemetry_cache import RenderTelemetryCache
    cache = RenderTelemetryCache(frames=2, fps=30.0, base_dt=datetime(2026, 11, 30, 14, 0, 0), tz_offset_hours=0,
                                 columns={"target_ts": np.array([0.0, 1 / 30.0])}, string_tables={},
                                 static=RenderTelemetryStatic(chart_data={"fit_heart_rate_text": hist}))
    return cache.save(tmp_path / "cache")


def test_disk_manifest_round_trip_keeps_mapper(tmp_path):
    from src.render_telemetry_cache import RenderTelemetryCache
    hist, mapper = _history_with_pause()
    loaded = RenderTelemetryCache.load(_disk_cache(tmp_path, hist), mmap=True)
    restored = loaded.static.chart_data["fit_heart_rate_text"]
    assert restored.active_time_mapper.active_intervals == mapper.active_intervals


def test_pre_p10_54i_disk_cache_is_reattached_from_telemetry(tmp_path):
    """A manifest written before P10.54I has no ``active_time_mapper`` field: loading yields None and the
    RenderPreparationService disk-hit path restores it from the loaded FIT telemetry."""
    import json
    from types import SimpleNamespace
    from src.render_preparation import _reattach_chart_active_mapper
    from src.render_telemetry_cache import RenderTelemetryCache
    hist, mapper = _history_with_pause()
    manifest = _disk_cache(tmp_path, hist)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["static"]["chart_data"]["fit_heart_rate_text"].pop("active_time_mapper")
    manifest.write_text(json.dumps(data), encoding="utf-8")
    loaded = RenderTelemetryCache.load(manifest, mmap=True)
    assert loaded.static.chart_data["fit_heart_rate_text"].active_time_mapper is None
    telemetry = SimpleNamespace(fit_data=SimpleNamespace(active_time_mapper=mapper))
    _reattach_chart_active_mapper(loaded, telemetry)
    assert loaded.static.chart_data["fit_heart_rate_text"].active_time_mapper is mapper
