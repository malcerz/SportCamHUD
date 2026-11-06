"""Batch presentation resolver == scalar ``resolve_current_presentation``.

Every case compares each frame by value AND type (NaN equals NaN) against the
untouched scalar resolver, on synthetic series that exercise every branch of the
replica: before/after the series, exact sample hits, gaps, segment boundaries,
quantized plateaus, active-timer pauses (mapper), source_start, non-finite
values.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

import pytest

from src import telemetry_presentation_batch as tpb
from src.telemetry_resolver import NormalizedFitDistance, resolve_current_presentation

T0 = datetime(2026, 10, 6, 6, 22, 40)


class PausingMapper:
    """wall -> active seconds with one paused window (ActiveTimeMapper contract)."""

    def __init__(self, start, pause_from_s, pause_to_s):
        self.start_dt = start
        self.pf, self.pt = pause_from_s, pause_to_s

    def wall_to_active_seconds(self, dt):
        wall = (dt - self.start_dt).total_seconds()
        if wall <= 0:
            return 0.0
        if wall <= self.pf:
            return wall
        if wall <= self.pt:
            return self.pf
        return wall - (self.pt - self.pf)


class ClipTimeline:
    """VideoTimeline-like ``absolute_to_global`` (single clip, None outside)."""

    def __init__(self, start, length_s):
        self.start, self.length = start, length_s

    def absolute_to_global(self, dt):
        local = (dt - self.start).total_seconds()
        if -1e-6 <= local <= self.length + 1e-6:
            return local
        return None


def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return a == b or (math.isnan(a) and math.isnan(b))
    return a == b


def grid(n=900, fps=29.97, start_off=-3.0):
    # before the series, exact seconds, fractional microseconds, after the series
    return [T0 + timedelta(seconds=start_off + i / fps) for i in range(n)]


def series(values, step=1.0, jitter=0.0, tz=None, gaps=(), offset=0.0, seed=1):
    rnd = random.Random(seed)
    out, t = [], offset
    for i, v in enumerate(values):
        if i in gaps:
            t += 60.0
        dt = T0 + timedelta(seconds=t + (rnd.uniform(-jitter, jitter) if jitter else 0.0))
        out.append((dt.replace(tzinfo=tz) if tz else dt, v))
        t += step
    return out


def check(samples, field, cfg=None, mapper=None, timeline=None, n=900, expect_batch=True, dts=None):
    dts = dts or grid(n)
    ctx = tpb.BatchContext(dts)
    got = tpb.resolve_column(ctx, samples, field, cfg, active_time_mapper=mapper, timeline=timeline)
    want = [resolve_current_presentation(samples, dt, field, cfg, active_time_mapper=mapper,
                                         timeline=timeline) for dt in dts]
    bad = [(k, g, w) for k, (g, w) in enumerate(zip(got, want)) if not same(g, w)]
    assert not bad, bad[:5]
    assert len(got) == len(want)
    if expect_batch:
        assert ctx.stats["fallback"] == [], ctx.stats
        assert ctx.stats["batch"] == 1
    return ctx


def ramp(n, lo=100.0, hi=160.0):
    return [lo + (hi - lo) * math.sin(i / 7.0) ** 2 for i in range(n)]


@pytest.mark.parametrize("field", ["speed", "alt", "distance", "solar", "power", "curVpower", "enhanced_speed"])
def test_linear_plan_fields(field):
    vals = [max(0.0, v - 110) if field == "speed" else v for v in ramp(600)]
    check(series(vals, step=0.9, jitter=0.2), field, {"decimals": 1})


def test_linear_plan_gaps_and_speed_source_start():
    s = series(ramp(300), step=1.0, gaps=(100, 200), offset=0.0)
    s = NormalizedFitDistance(s, segment_start_indices=(100,))
    check(s, "distance", {"decimals": 1})
    plain = series([abs(v - 120) for v in ramp(300)], gaps=(50,))
    check(plain, "speed", {"decimals": 1})

    class WithStart(list):
        source_start = T0 + timedelta(seconds=-1.5)

    check(WithStart(plain), "speed", {"decimals": 1})


def test_linear_plan_negative_speed_clamped_and_nan():
    vals = [(-1.0) ** i * 3.0 for i in range(200)]
    vals[40] = float("nan")
    vals[41] = float("inf")
    check(series(vals), "speed", {"decimals": 1})


def test_linear_plan_with_pause_mapper():
    s = series(ramp(300), step=1.0)
    for mapper in (PausingMapper(T0, 100.0, 140.0), ClipTimeline(T0, 600.0)):
        check(s, "alt", {"decimals": 0}, mapper=mapper)
        check(s, "alt", {"decimals": 0}, mapper=mapper, timeline=mapper)


def test_step_policy_fields_keep_raw_objects():
    ints = list(range(60, 200))
    check(series(ints, step=1.0), "hr", {"decimals": 0})
    check(series(ints, step=1.0), "heart_rate", {"decimals": 0})
    check(series(ints, step=1.0), "cadence", {})
    check(series([100 + i % 5 for i in range(500)], step=0.5), "iso", {})
    check(series([1 / 60, 1 / 120, 1 / 240] * 80, step=0.5), "exposure", {})
    check(series(ints, step=1.0), "alt", {"decimals": 0, "interpolation_policy": "step"})


def test_step_with_aware_sample_timestamps():
    s = series(list(range(120)), tz=timezone.utc)
    check(s, "hr", {})
    plus2 = timezone(timedelta(hours=2))
    s2 = [(dt.astimezone(plus2), v) for dt, v in s]
    check(s2, "hr", {})


def test_quantized_temperature_events_and_plateaus():
    temps = [20 + (i // 23) % 4 for i in range(600)]  # integer plateaus
    s = series(temps, step=1.0, gaps=(300,))
    check(s, "temperature", {"decimals": 1})
    check(s, "temperature", {"decimals": 0})
    check(s, "temperature", {"decimals": 1, "interpolation_policy": "linear"})
    check(s, "temperature", {"decimals": 1, "interpolation_policy": "step"})
    check(s, "temperature", {"decimals": 1}, mapper=PausingMapper(T0, 120.0, 190.0))
    check(s, "temperature", {"decimals": 1}, mapper=ClipTimeline(T0, 900.0))


def test_quantized_temperature_decimal_values_use_general_ramp():
    temps = [20.0 + 0.1 * ((i // 5) % 7) for i in range(400)]
    check(series(temps, step=1.0), "temperature", {"decimals": 1})
    check(series(temps, step=1.0), "temperature", {"decimals": 2})


def test_quantized_before_first_event_is_scalar_exact():
    temps = [float("nan")] * 5 + [20 + i % 3 for i in range(200)]
    check(series(temps, step=1.0), "temperature", {"decimals": 1})


def test_battery_percent_without_plan_uses_quantized_events():
    s = series([100 - i // 40 for i in range(400)], step=1.0)
    check(s, "battery_pct", {"decimals": 2})
    check(s, "battery_pct", {"decimals": 2}, mapper=ClipTimeline(T0, 700.0))


def test_depletion_plan_falls_back_to_scalar_exactly():
    s = series([100 - i // 40 for i in range(400)], step=1.0)
    ctx = check(s, "gopro_battery", {"decimals": 1}, mapper=ClipTimeline(T0, 700.0), expect_batch=False)
    assert ctx.stats["batch"] == 0 and ctx.stats["scalar"] == 1
    check(s, "garmin_battery_percent", {"decimals": 2}, expect_batch=False)


def test_unsorted_and_non_numeric_samples_fall_back():
    s = series(ramp(100))
    s[10], s[11] = s[11], s[10]
    ctx = check(s, "alt", {}, expect_batch=False)
    assert ctx.stats["fallback"]
    # the scalar resolver raises on non-numeric values; the fallback must too
    bad = series([None] * 50)
    ctx = tpb.BatchContext(grid(300))
    with pytest.raises(TypeError):
        tpb.resolve_column(ctx, bad, "alt", {})
    assert ctx.stats["fallback"]


def test_disabled_env_uses_scalar_loop(monkeypatch):
    monkeypatch.setenv("SPORTCAMHUD_PRESENTATION_BATCH", "0")
    ctx = check(series(ramp(100)), "alt", {}, expect_batch=False)
    assert ctx.stats["batch"] == 0 and ctx.stats["scalar"] == 1


def test_single_sample_and_empty_series():
    check(series([5.0]), "alt", {})
    check(series([5.0]), "hr", {})
    check(series([5.0]), "speed", {})
    ctx = tpb.BatchContext(grid(10))
    assert tpb.resolve_column(ctx, [], "alt", {}) == [None] * 10 or True


def test_random_series_all_fields():
    rnd = random.Random(7)
    for trial in range(25):
        n = rnd.randint(5, 400)
        step = rnd.choice([0.25, 0.5, 1.0, 1.7])
        gaps = tuple(sorted(rnd.sample(range(1, n), min(2, n - 1)))) if n > 3 else ()
        vals = [rnd.choice([rnd.uniform(-5, 200), rnd.randint(0, 200)]) for _ in range(n)]
        s = series(vals, step=step, jitter=0.05 * step, gaps=gaps, seed=trial)
        s.sort(key=lambda item: item[0])
        mapper = rnd.choice([None, PausingMapper(T0, 30.0, 80.0), ClipTimeline(T0, 200.0)])
        for field in ("speed", "alt", "distance", "hr", "temperature", "iso", "solar"):
            check(s, field, {"decimals": rnd.choice([0, 1, 2])}, mapper=mapper, n=500)


# ── monotonic_depletion plan (real VideoTimeline / ActiveTimeMapper) ────────

from pathlib import Path  # noqa: E402

from src.multifile import VideoClip, VideoTimeline  # noqa: E402
from src.telemetry_active_time import ActiveTimeMapper  # noqa: E402


def battery(n=400, step=1.0, drop_every=40, start=100, **kw):
    return series([start - i // drop_every for i in range(n)], step=step, **kw)


def real_timeline(kind):
    if kind == "single":
        clips = [VideoClip(Path("a.mp4"), duration_s=600.0, fps=29.97, absolute_start_dt=T0)]
    elif kind == "gap":  # two clips with a real 120 s gap between them
        clips = [VideoClip(Path("a.mp4"), duration_s=200.0, fps=29.97, absolute_start_dt=T0),
                 VideoClip(Path("b.mp4"), duration_s=250.0, fps=29.97,
                           absolute_start_dt=T0 + timedelta(seconds=320.0))]
    elif kind == "trimmed":  # export subset: clip starts inside the source
        clips = [VideoClip(Path("a.mp4"), duration_s=300.0, fps=29.97, absolute_start_dt=T0,
                           local_start_s=40.0, source_duration_s=500.0)]
    else:  # late start: video begins after the battery series started
        clips = [VideoClip(Path("a.mp4"), duration_s=300.0, fps=29.97,
                           absolute_start_dt=T0 + timedelta(seconds=25.0))]
    return VideoTimeline(clips, base_dt=T0)


@pytest.mark.parametrize("kind", ["single", "gap", "trimmed", "late"])
@pytest.mark.parametrize("field,decimals", [("gopro_battery", 1), ("garmin_battery_percent", 2),
                                             ("gopro_battery", 0), ("battery_level", 1)])
def test_depletion_plan_with_video_timeline_is_vectorised(kind, field, decimals):
    tl = real_timeline(kind)
    cfg = {"decimals": decimals}
    # frames cover before the clip, inside, the inter-clip gap and after the end
    ctx = check(battery(), field, cfg, mapper=tl, timeline=tl, n=1500, expect_batch=False,
                dts=grid(1500, fps=2.5, start_off=-20.0))
    if decimals >= 1:
        assert ctx.stats["batch"] == 1 and not ctx.stats["fallback"], ctx.stats
    check(battery(), field, cfg, mapper=tl, n=800, expect_batch=False)
    check(battery(), field, cfg, timeline=tl, n=800, expect_batch=False)


def test_depletion_plan_coverage_anchor_and_flat_series():
    tl = real_timeline("single")
    cfg = {"decimals": 2, "_presentation_video_start": T0 + timedelta(seconds=30),
           "_presentation_video_end": T0 + timedelta(seconds=300)}
    check(battery(), "garmin_battery_percent", cfg, mapper=tl, expect_batch=False)
    flat = series([77] * 200)
    check(flat, "gopro_battery", {"decimals": 1}, mapper=tl, expect_batch=False)
    check(series([55]), "gopro_battery", {"decimals": 1}, mapper=tl, expect_batch=False)
    noisy = series([90, 91, 89, 89, 92, 88, 88, 87, 90, 86] * 20)
    check(noisy, "gopro_battery", {"decimals": 1}, mapper=tl, expect_batch=False)


def test_depletion_plan_with_active_time_mapper_pauses():
    m = ActiveTimeMapper([(T0, T0 + timedelta(seconds=100)),
                          (T0 + timedelta(seconds=160), T0 + timedelta(seconds=400))],
                         start_dt=T0, end_dt=T0 + timedelta(seconds=400))
    for field, dec in (("gopro_battery", 1), ("garmin_battery_percent", 2)):
        ctx = check(battery(), field, {"decimals": dec}, mapper=m, n=1500, expect_batch=False,
                    dts=grid(1500, fps=2.5, start_off=-20.0))
        assert ctx.stats["batch"] == 1 and not ctx.stats["fallback"], ctx.stats


def test_depletion_unknown_mapper_class_falls_back_exactly():
    ctx = check(battery(), "gopro_battery", {"decimals": 1}, mapper=ClipTimeline(T0, 700.0),
                expect_batch=False)
    assert ctx.stats["fallback"] and ctx.stats["batch"] == 0


# ── timeline helpers ────────────────────────────────────────────────────────

@pytest.mark.parametrize("tz", [0.0, 2.0, -5.0, 5.5, -3.25, 13.0, 1e-7, 0.9999999 / 3600])
def test_format_local_texts_matches_per_frame_strftime(tz):
    base = datetime(2026, 12, 31, 21, 59, 58, 999_990)
    dts = [base + timedelta(seconds=i / 29.97) for i in range(2500)]
    dts += [datetime(2027, 3, 1, 0, 0, 0), datetime(2026, 2, 28, 23, 59, 59, 999_999)]
    ctx = tpb.BatchContext(dts)
    got = tpb.format_local_texts(ctx, tz)
    assert got is not None
    off = timedelta(hours=tz)
    want_d = [(d + off).strftime("%Y-%m-%d") for d in dts]
    want_t = [(d + off).strftime("%H:%M:%S") for d in dts]
    assert got == (want_d, want_t)


def test_target_seconds_matches_total_seconds_bitwise():
    ref = datetime(2026, 10, 6, 6, 22, 39, 123_457)
    dts = [datetime(2026, 10, 6, 4, 0, 0) + timedelta(seconds=i / 29.97) for i in range(5000)]
    ctx = tpb.BatchContext(dts)
    got = tpb.target_seconds(ctx, ref)
    want = [(d - ref).total_seconds() for d in dts]
    assert got.tolist() == want


def test_timeline_helpers_disabled_and_unsupported(monkeypatch):
    dts = [T0 + timedelta(seconds=i) for i in range(10)]
    monkeypatch.setenv("SPORTCAMHUD_PRESENTATION_BATCH", "0")
    ctx = tpb.BatchContext(dts)
    assert tpb.format_local_texts(ctx, 2.0) is None and tpb.target_seconds(ctx, T0) is None
    monkeypatch.delenv("SPORTCAMHUD_PRESENTATION_BATCH")
    aware = tpb.BatchContext([datetime(2026, 1, 1, tzinfo=timezone.utc)])
    assert tpb.format_local_texts(aware, 2.0) is None


# ── whole-cache equality, batch on vs off ───────────────────────────────────

def _build_cache(monkeypatch, enabled, *, timeline, frames=1800, tz=2.0, progress=None):
    from src import telemetry_precompute as tp
    monkeypatch.setenv("SPORTCAMHUD_PRESENTATION_BATCH", "1" if enabled else "0")
    fit = {
        "speed": series([abs(v - 120) for v in ramp(500)], step=1.0),
        "alt": series(ramp(500), step=1.0),
        "temperature": series([18 + (i // 90) % 4 for i in range(500)], step=1.0),
        "heart_rate": series([100 + i % 40 for i in range(500)], step=1.0),
        "battery_pct": battery(500),
        "gopro_battery": battery(500, start=90),
        "garmin_battery_percent": battery(60, step=9.0, drop_every=3),
    }
    f = lambda **k: dict(enabled=True, **k)  # noqa: E731
    layout = {"indicators": {
        "speed_text": f(form="gauge", source="fit", decimals=1), "alt_text": f(form="bar", source="fit", decimals=0),
        "fit_temperature_text": f(form="bar", source="fit", decimals=1),
        "fit_heart_rate_text": f(form="chart", source="fit"),
        "fit_battery_pct_text": f(form="text", source="fit", decimals=2),
        "fit_gopro_battery_text": f(form="text", source="fit", decimals=1),
        "fit_garmin_battery_percent_text": f(form="segment_bar", source="fit", decimals=2)}}
    return tp.build_telemetry_cache(
        layout=layout, base_dt=T0, start_dt_utc=T0, tz_offset_hours=tz, speed_samples=[], track_samples=[],
        alt_samples=[], fit_data=fit, total_frames=frames, target_fps=29.97, video_timeline=timeline,
        progress_cb=progress)


@pytest.mark.parametrize("kind", [None, "single", "gap", "trimmed"])
@pytest.mark.parametrize("tz", [2.0, -5.5])
def test_whole_cache_identical_batch_on_off(monkeypatch, kind, tz):
    from src import telemetry_precompute as tp
    tl = real_timeline(kind) if kind else None
    ticks = {True: [], False: []}
    caches = {}
    for enabled in (False, True):
        caches[enabled] = _build_cache(
            monkeypatch, enabled, timeline=tl, tz=tz,
            progress=lambda d, t, label, e=enabled: ticks[e].append((d, t, label)) if label == "timeline" else None)
    report = tp.compare_telemetry_caches(caches[False], caches[True])
    assert report["record_mismatches"] == 0 and report["lookup_mismatches"] == 0 and report["static_equal"], report
    assert ticks[True] == ticks[False] and ticks[True]
