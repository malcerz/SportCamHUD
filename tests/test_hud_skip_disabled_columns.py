"""Prepared HUD: disabled FIT indicators and empty sources get no per-frame
resolve, active values are unchanged, native-state dependencies are kept and
re-enabling an indicator invalidates the prepared model."""

from __future__ import annotations

import copy
import inspect
import re
from collections import Counter
from datetime import datetime, timedelta

import pytest

from src import telemetry_precompute as tp
from src.indicators.frame_data import NATIVE_STATE_EXTRA_KEYS, required_fit_indicator_key

T0 = datetime(2026, 10, 23, 12, 56, 14)
FRAMES = 90


def _series(start_s, n, base):
    return [(T0 + timedelta(seconds=start_s + i), base + i * 0.5) for i in range(n)]


FIT = {
    "temperature": _series(0, 5, 18.0),
    "heart_rate": _series(0, 5, 120.0),
    "garmin_temperature": _series(0, 5, 21.0),
    "enhanced_speed": _series(0, 5, 25.0),
    "battery_pct": _series(0, 5, 80.0),          # native fallback of garmin battery
    "garmin_battery_percent": _series(0, 5, 70.0),
}
LAYOUT = {"indicators": {
    "fit_temperature_text": {"enabled": True, "form": "bar", "source": "fit"},
    "fit_heart_rate_text": {"enabled": True, "form": "chart", "source": "fit"},
    "fit_garmin_battery_percent_text": {"enabled": True, "form": "segment_bar", "source": "fit"},
    "fit_garmin_temperature_text": {"enabled": False, "form": "text", "source": "fit"},
    "fit_enhanced_speed_text": {"enabled": False, "form": "text", "source": "fit"},
    "fit_battery_pct_text": {"enabled": False, "form": "text", "source": "fit"},
    "temp_text": {"enabled": True, "form": "text", "source": "gpmf"},
    "iso_text": {"enabled": True, "form": "text", "source": "gpmf"},
}}


def _build(layout, monkeypatch=None, iso_samples=None):
    calls = Counter()
    if monkeypatch is not None:
        # Columns are resolved in one batch call per field (one value per frame),
        # so a column of N frames counts as N per-frame resolutions.
        real = tp.resolve_column

        def counting(ctx, samples, field, *a, **k):
            calls[field] += ctx.n
            if not samples:
                calls["empty_source_calls"] += 1
            return real(ctx, samples, field, *a, **k)
        monkeypatch.setattr(tp, "resolve_column", counting)
    cache = tp.build_telemetry_cache(
        layout=layout, base_dt=T0, start_dt_utc=T0, tz_offset_hours=2.0,
        speed_samples=[], track_samples=[], alt_samples=[],
        iso_samples=iso_samples or [], temperature_samples=[], fit_data=dict(FIT),
        total_frames=FRAMES, target_fps=30.0,
    )
    return cache, calls


def test_disabled_fit_fields_are_not_resolved_per_frame(monkeypatch):
    cache, calls = _build(LAYOUT, monkeypatch)
    assert calls["garmin_temperature"] == 0 and calls["enhanced_speed"] == 0
    assert calls["temperature"] == FRAMES and calls["heart_rate"] == FRAMES
    assert "fit_garmin_temperature_text" not in cache.static.fit_keys
    assert "fit_enhanced_speed_text" not in cache.static.fit_keys


def test_skipped_keys_stay_none_placeholders_in_every_frame():
    cache, _ = _build(LAYOUT)
    for i in (0, FRAMES // 2, FRAMES - 1):
        extra = cache.lookup(i)["extra_indicators"]
        assert extra["fit_garmin_temperature_text"][0] is None
        assert extra["fit_enhanced_speed_text"][0] is None


def test_native_state_dependency_kept_although_disabled(monkeypatch):
    cache, calls = _build(LAYOUT, monkeypatch)
    assert "fit_battery_pct_text" in cache.static.fit_keys and calls["battery_pct"] == FRAMES
    assert cache.lookup(0)["extra_indicators"]["fit_battery_pct_text"][0] is not None


def test_active_values_identical_to_layout_with_everything_enabled():
    enabled_all = copy.deepcopy(LAYOUT)
    for cfg in enabled_all["indicators"].values():
        cfg["enabled"] = True
    reference, _ = _build(enabled_all)
    cache, _ = _build(LAYOUT)
    active = [k for k, v in LAYOUT["indicators"].items() if v["enabled"]] + sorted(NATIVE_STATE_EXTRA_KEYS)
    for i in range(FRAMES):
        a, b = reference.lookup(i), cache.lookup(i)
        for key in active:
            assert a["extra_indicators"].get(key) == b["extra_indicators"].get(key), (i, key)
        for field in ("temp_value", "iso_value", "date_text", "time_text", "elapsed_seconds", "avg_speed_kmh"):
            assert a[field] == b[field], (i, field)


def test_empty_source_is_not_resolved_per_frame_but_stays_none(monkeypatch):
    cache, calls = _build(LAYOUT, monkeypatch)   # temp_text and iso_text: gpmf, no samples
    assert calls["empty_source_calls"] == 0
    assert all(cache.lookup(i)["temp_value"] is None and cache.lookup(i)["iso_value"] is None
               for i in range(FRAMES))


def test_late_starting_source_is_resolved_not_treated_as_empty(monkeypatch):
    late = [(T0 + timedelta(seconds=2.5 + i), 100 + i) for i in range(3)]   # starts after frame 0
    cache, calls = _build(LAYOUT, monkeypatch, iso_samples=late)
    assert calls["iso"] == FRAMES
    assert cache.lookup(0)["iso_value"] is None
    assert any(cache.lookup(i)["iso_value"] is not None for i in range(FRAMES))


def test_native_state_key_list_matches_prepare_native_states():
    from src import prepared_native_hud
    source = inspect.getsource(prepared_native_hud.prepare_native_states)
    referenced = set(re.findall(r'"(fit_[a-zA-Z0-9_]+_text)"', source))
    assert referenced and referenced <= NATIVE_STATE_EXTRA_KEYS


@pytest.mark.parametrize("key,enabled,expected", [
    ("fit_garmin_temperature_text", False, False),
    ("fit_garmin_temperature_text", True, True),
    ("fit_battery_pct_text", False, True),
    ("fit_heart_rate_text", False, True),
])
def test_required_fit_indicator_key(key, enabled, expected):
    assert required_fit_indicator_key(key, {"enabled": enabled}) is expected


def test_enabling_an_indicator_invalidates_the_prepared_model():
    from src.ffmpeg.intel_native_exporter import intel_hud_data_layout
    before = intel_hud_data_layout(LAYOUT)
    toggled = copy.deepcopy(LAYOUT)
    toggled["indicators"]["fit_garmin_temperature_text"]["enabled"] = True
    assert intel_hud_data_layout(toggled) != before   # provider.data_layout mismatch -> re-prepare
