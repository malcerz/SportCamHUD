"""P10.50: HUD clock / local dates follow the real time zone and DST.

Deterministic: every case names its zone explicitly (no dependence on the
machine zone or on today's date).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src import local_time
from src.local_time import (
    cache_token, normalize_spec, offset_label, resolve_display_timezone, to_local, utc_offset,
)

WAW = "Europe/Warsaw"

needs_zoneinfo = pytest.mark.skipif(not local_time.zoneinfo_available(),
                                    reason="IANA zoneinfo/tzdata unavailable")


@needs_zoneinfo
@pytest.mark.parametrize("utc, expected", [
    (datetime(2026, 10, 24, 5, 0), datetime(2026, 10, 24, 7, 0)),    # CEST, UTC+2
    (datetime(2026, 10, 25, 0, 59), datetime(2026, 10, 25, 2, 59)),  # last CEST minute
    (datetime(2026, 10, 25, 1, 0), datetime(2026, 10, 25, 2, 0)),    # CET from 01:00 UTC
    (datetime(2026, 10, 26, 5, 0), datetime(2026, 10, 26, 6, 0)),    # CET, UTC+1 (reported bug)
    (datetime(2027, 3, 28, 0, 59), datetime(2027, 3, 28, 1, 59)),    # last CET minute
    (datetime(2027, 3, 28, 1, 0), datetime(2027, 3, 28, 3, 0)),      # CEST, 02:xx skipped
])
@needs_zoneinfo
def test_warsaw_dst_table(utc, expected):
    assert to_local(utc, WAW) == expected
    assert to_local(utc.replace(tzinfo=timezone.utc), WAW) == expected      # aware == naive UTC
    assert to_local(utc.replace(tzinfo=timezone(timedelta(hours=5))) + timedelta(hours=5), WAW) == expected


@needs_zoneinfo
def test_reported_case_winter_recording_shows_0600_not_0700():
    # 06:00 local in November (CET) is 05:00 UTC; the old code added a fixed +2 h.
    utc = datetime(2026, 11, 20, 5, 0)
    assert to_local(utc, WAW).strftime("%H:%M") == "06:00"
    assert (utc + timedelta(hours=2)).strftime("%H:%M") == "07:00"   # the former behaviour


@needs_zoneinfo
def test_summer_recording_exported_in_winter_and_vice_versa():
    # The offset is that of the recording instant, never of "now".
    summer, winter = datetime(2026, 7, 15, 4, 0), datetime(2026, 12, 15, 5, 0)
    assert to_local(summer, WAW) == datetime(2026, 7, 15, 6, 0)
    assert to_local(winter, WAW) == datetime(2026, 12, 15, 6, 0)
    assert utc_offset(summer, WAW) == timedelta(hours=2)
    assert utc_offset(winter, WAW) == timedelta(hours=1)


@needs_zoneinfo
def test_autumn_repeated_hour_two_instants_same_wall_clock():
    first, second = datetime(2026, 10, 25, 0, 30), datetime(2026, 10, 25, 1, 30)
    assert to_local(first, WAW) == to_local(second, WAW) == datetime(2026, 10, 25, 2, 30)
    assert offset_label(utc_offset(first, WAW)) == "UTC+2"
    assert offset_label(utc_offset(second, WAW)) == "UTC+1"


@needs_zoneinfo
def test_midnight_rollover_changes_date():
    assert to_local(datetime(2026, 10, 24, 21, 59, 59), WAW) == datetime(2026, 10, 24, 23, 59, 59)
    assert to_local(datetime(2026, 10, 24, 22, 0, 0), WAW) == datetime(2026, 10, 25, 0, 0, 0)
    assert to_local(datetime(2026, 12, 31, 23, 0, 0), WAW) == datetime(2027, 1, 1, 0, 0, 0)


@needs_zoneinfo
def test_utc_and_non_polish_zone():
    t = datetime(2026, 10, 26, 5, 0)
    assert to_local(t, "UTC") == t
    # New York leaves DST one week later (1 Nov 2026 06:00 UTC).
    assert to_local(datetime(2026, 10, 26, 5, 0), "America/New_York") == datetime(2026, 10, 26, 1, 0)
    assert to_local(datetime(2026, 11, 1, 5, 59), "America/New_York") == datetime(2026, 11, 1, 1, 59)
    assert to_local(datetime(2026, 11, 1, 6, 0), "America/New_York") == datetime(2026, 11, 1, 1, 0)
    assert to_local(datetime(2026, 7, 1, 0, 0), "Asia/Tokyo") == datetime(2026, 7, 1, 9, 0)


@needs_zoneinfo
def test_legacy_fixed_offset_still_supported():
    assert to_local(datetime(2026, 10, 26, 5, 0), 2) == datetime(2026, 10, 26, 7, 0)
    assert to_local(datetime(2026, 10, 26, 5, 0), 0.0) == datetime(2026, 10, 26, 5, 0)


@needs_zoneinfo
def test_resolution_env_layout_system(monkeypatch):
    monkeypatch.delenv(local_time.TZ_ENV, raising=False)
    assert resolve_display_timezone({"global": {"display_timezone": "America/New_York"}}) == "America/New_York"
    assert resolve_display_timezone({"display_timezone": "UTC"}) == "UTC"
    assert resolve_display_timezone({}) == local_time.system_timezone_key()
    monkeypatch.setenv(local_time.TZ_ENV, "Asia/Tokyo")
    assert resolve_display_timezone({"display_timezone": "UTC"}) == "Asia/Tokyo"
    monkeypatch.setenv(local_time.TZ_ENV, "Not/AZone")
    assert resolve_display_timezone() == local_time.SYSTEM
    assert normalize_spec(None) == local_time.SYSTEM


@needs_zoneinfo
def test_cache_token_distinguishes_zones():
    assert cache_token(WAW) != cache_token("UTC") != cache_token(2.0)
    assert cache_token(WAW) == cache_token("Europe/Warsaw")


def _frames(start_utc, seconds, fps=30):
    return [start_utc + timedelta(microseconds=round(i * 1e6 / fps)) for i in range(int(seconds * fps))]


@needs_zoneinfo
def test_batch_texts_across_autumn_change_match_per_frame_and_keep_timeline():
    from src.telemetry_presentation_batch import BatchContext, format_local_texts
    dts = _frames(datetime(2026, 10, 25, 0, 59, 58), 4)            # spans 01:00 UTC
    texts = format_local_texts(BatchContext(dts), WAW)
    if texts is None:
        pytest.skip("presentation batch disabled")
    dates, times = texts
    assert len(times) == len(dts)                                     # no frame lost
    assert times == [to_local(d, WAW).strftime("%H:%M:%S") for d in dts]
    assert times[0] == "02:59:58" and times[-1] == "02:00:01"
    assert "02:59:59" in times and "02:00:00" in times
    # the underlying UTC grid stays strictly monotonic
    assert all(b > a for a, b in zip(dts, dts[1:]))


@needs_zoneinfo
def test_batch_texts_across_spring_change():
    from src.telemetry_presentation_batch import BatchContext, format_local_texts
    dts = _frames(datetime(2027, 3, 28, 0, 59, 59), 2)
    texts = format_local_texts(BatchContext(dts), WAW)
    if texts is None:
        pytest.skip("presentation batch disabled")
    assert texts[1][0] == "01:59:59" and texts[1][-1] == "03:00:00"


@needs_zoneinfo
def test_batch_texts_fixed_zone_fast_path_unchanged():
    from src.telemetry_presentation_batch import BatchContext, format_local_texts
    dts = _frames(datetime(2026, 11, 20, 5, 0, 0), 2)
    texts = format_local_texts(BatchContext(dts), WAW)
    if texts is None:
        pytest.skip("presentation batch disabled")
    assert texts[1][0] == "06:00:00" and texts[0][0] == "2026-11-20"


@needs_zoneinfo
def test_prepare_overlay_frame_data_clock():
    from src.indicators.frame_data import prepare_overlay_frame_data
    t = datetime(2026, 11, 20, 5, 0, 0)
    data = prepare_overlay_frame_data(layout={}, target_dt=t, start_dt_utc=t, tz_offset_hours=WAW,
                                      speed_samples=[], track_samples=[], alt_samples=[])
    assert data["time_text"] == "06:00:00" and data["date_text"] == "2026-11-20"
    aware = t.replace(tzinfo=timezone.utc)                            # preview passes aware UTC
    data = prepare_overlay_frame_data(layout={}, target_dt=aware, start_dt_utc=t, tz_offset_hours=WAW,
                                      speed_samples=[], track_samples=[], alt_samples=[])
    assert data["time_text"] == "06:00:00"


@needs_zoneinfo
def test_vectorized_cache_string_tables_across_dst_and_roundtrip(tmp_path):
    from src.render_preparation import RenderPreparationService
    from src.render_telemetry_cache import RenderTelemetryCache
    base = datetime(2026, 10, 25, 0, 59, 58)
    cache = RenderPreparationService.build_telemetry_cache_vectorized(
        layout={}, base_dt=base, start_dt_utc=base, total_frames=4 * 30, target_fps=30,
        tz_offset_hours=WAW)
    times = [cache.lookup(i)["time_text"] for i in range(cache.frames)]
    assert cache.frames == 120 and times[0] == "02:59:58" and times[-1] == "02:00:01"
    cache.save(tmp_path)
    loaded = RenderTelemetryCache.load(tmp_path / "manifest.json")
    assert loaded.tz_offset_hours == WAW
    assert [loaded.lookup(i)["time_text"] for i in range(loaded.frames)] == times


@needs_zoneinfo
def test_render_cache_key_depends_on_zone():
    from src.render_preparation import RenderPreparationService
    kw = dict(video_paths=[], total_frames=10, target_fps=30.0,
              start_dt_utc=datetime(2026, 11, 20, 5, 0), layout={})
    assert (RenderPreparationService.compute_cache_key(**kw, tz_spec=WAW)
            != RenderPreparationService.compute_cache_key(**kw, tz_spec="UTC"))


@needs_zoneinfo
def test_export_filename_uses_recording_date_dst():
    from src.video_helpers import generate_auto_export_filename, resolve_local_datetime
    assert generate_auto_export_filename(datetime(2026, 11, 20, 5, 0), tz_offset_hours=WAW) == "20261120-0600.mp4"
    assert generate_auto_export_filename(datetime(2026, 7, 20, 4, 0), tz_offset_hours=WAW) == "20260720-0600.mp4"

    class Fit:  # FIT local_timestamp offset (fixed) does not override the zone
        timezone_offset_hours = 2.0
    local, reason = resolve_local_datetime(datetime(2026, 11, 20, 5, 0), fit_data=Fit(), tz_offset_hours=WAW)
    assert local == datetime(2026, 11, 20, 6, 0) and "Europe/Warsaw" in reason
    local, reason = resolve_local_datetime(datetime(2026, 11, 20, 5, 0), fit_data=Fit())
    assert local == datetime(2026, 11, 20, 7, 0) and "FIT" in reason


_CET_WINDOWS_ZONES = {"Central European Standard Time", "Central Europe Standard Time",
                      "W. Europe Standard Time", "Romance Standard Time"}


@pytest.mark.skipif(local_time._windows_zone_name() not in _CET_WINDOWS_ZONES,
                    reason="OS-rules fallback check needs a Central European Windows zone")
def test_os_rules_fallback_without_tzdata_matches_table(monkeypatch):
    """Without tzdata (bare Python on Windows) the OS DST rules are used, not +2 h."""
    monkeypatch.setattr(local_time, "_zone", lambda key: local_time.timezone.utc if key.upper() == "UTC" else None)
    local_time.system_timezone_key.cache_clear()
    try:
        assert local_time.system_timezone_key() == local_time.SYSTEM
        for utc, expected in [((2026, 10, 24, 5, 0), (2026, 10, 24, 7, 0)),
                              ((2026, 10, 25, 1, 0), (2026, 10, 25, 2, 0)),
                              ((2026, 10, 26, 5, 0), (2026, 10, 26, 6, 0)),
                              ((2027, 3, 28, 1, 0), (2027, 3, 28, 3, 0))]:
            assert to_local(datetime(*utc), local_time.SYSTEM) == datetime(*expected)
    finally:
        local_time.system_timezone_key.cache_clear()
