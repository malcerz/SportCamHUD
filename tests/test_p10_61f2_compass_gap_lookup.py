"""P10.61F2: every HUD path leaves a compass gap empty, also next to a GPS course indicator."""
from datetime import datetime, timedelta

import pytest

from src.telemetry_precompute import build_telemetry_cache

BASE = datetime(2026, 6, 1, 10, 0, 0)
FPS = 30.0


def _caches(*other):
    course = [(BASE + timedelta(seconds=i * 0.1), 90.0) for i in range(60)]
    compass = [(BASE + timedelta(seconds=i * 0.1), 200.0 if not 20 <= i < 40 else None) for i in range(60)]
    layout = {"indicators": {"compass": {"enabled": True, "form": "compass", "source": "gpmf"},
                             **{key: {"enabled": True, "form": "text", "source": "fit"} for key in other}}}

    def resolve(field, source, when, key=None):
        samples = compass if key == "compass" else course
        return samples[min(len(samples) - 1, int((when - BASE).total_seconds() * 10 + 1e-6))][1]
    return [build_telemetry_cache(
        layout=layout, base_dt=BASE, start_dt_utc=BASE, tz_offset_hours=0, total_frames=180, target_fps=FPS,
        speed_samples=[], track_samples=[], alt_samples=[], fit_data={}, resolve_cache_value=resolve,
        return_columnar=columnar) for columnar in (True, False)]


@pytest.mark.parametrize("other", [(), ("heading_text",)])
def test_worker_lookup_equals_the_prepared_lookup_in_a_compass_gap(other):
    columnar, records = _caches(*other)
    workers = columnar.worker_view()                                # CPU, CUDA and Intel HUD workers
    workers.records = {frame: columnar.record(frame) for frame in (15, 90, 170)}
    for frame, expected in ((15, 200.0), (90, None), (170, 200.0)):
        for cache in (columnar, records, workers):
            data = cache.lookup(frame)
            assert data["heading_compass"] == expected
            assert data["extra_indicators"]["compass"][0] == expected


def test_without_a_compass_indicator_the_course_stays_available():
    course = [(BASE + timedelta(seconds=i * 0.1), 90.0) for i in range(60)]
    cache = build_telemetry_cache(
        layout={"indicators": {"heading_text": {"enabled": True, "form": "text", "source": "fit"}}}, base_dt=BASE,
        start_dt_utc=BASE, tz_offset_hours=0, total_frames=30, target_fps=FPS, speed_samples=[], track_samples=[],
        alt_samples=[], fit_data={"heading": course}, resolve_cache_value=lambda *_a, **_k: 90.0)
    assert cache.lookup(10)["heading_compass"] == 90.0
