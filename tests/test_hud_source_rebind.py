"""Source switch FIT/GPX/GPMF: a rebound prepared provider equals a fresh preparation for the new sources.

Controlled telemetry (no FIT/video pairing involved): three sources with distinct values, a real 0 km/h
segment and an unavailable source.  The GUI path is emulated exactly: the prepared provider is pickled
(like the ProjectHudDataPrepare child result) so it reads the on-disk columnar cache.
"""
import copy
import pickle
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from tests.test_prepare_on_load_contract import _hud_ctx

T0 = datetime(2026, 10, 16, 11, 0, 0, tzinfo=timezone.utc)
KEYS = ("speed_text", "alt_text")


def _series(fn, n=12):
    return [(T0 + timedelta(seconds=i), float(fn(i))) for i in range(n)]


SOURCES = dict(
    speed_samples=_series(lambda i: 0.0 if i < 3 else 10 + i),          # GPMF, real 0 km/h for 3 s
    alt_samples=_series(lambda i: 100 + 2 * i),
    fit_data={"speed": _series(lambda i: 30 + i), "alt": _series(lambda i: 500 - i)},
    gpx_speed_samples=_series(lambda i: 50 + 0.5 * i),
    gpx_alt_samples=_series(lambda i: 900 + i),
)


def _ctx(sources, available=None, **over):
    layout = {"indicators": {
        "speed_text": {"form": "gauge", "x": 50.0, "y": 90.0, "size": 15.0, "decimals": 1,
                       "auto_scale": True, "min_val": 0.0, "max_val": 30.0, "source": sources[0]},
        "alt_text": {"form": "bar", "x": 3.0, "y": 80.0, "size": 15.0, "decimals": 0,
                     "auto_scale": True, "min_val": 0.0, "max_val": 1000.0, "source": sources[1]},
    }}
    layout["_indicator_availability"] = {k: (available or {}).get(k, True) for k in KEYS}
    ctx, _ = _hud_ctx(layout=layout, **dict(SOURCES, **over))
    return ctx


def _prepared(ctx):
    """Prepared data as the GUI holds it: provider unpickled from the preparation child."""
    from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data
    data = prepare_intel_hud_data(ctx)
    provider = pickle.loads(pickle.dumps(data["provider"]))
    return dict(data, provider=provider, export_provider=provider)


def _assert_same(rebound, fresh):
    a, b = rebound["provider"], fresh["provider"]
    for name in ("speed", "alt", "dist", "ind_speed_text", "ind_alt_text"):
        va, vb = a.cache.get_vector(name), b.cache.get_vector(name)
        assert (va is None) == (vb is None), name
        if va is not None:
            np.testing.assert_array_equal(np.asarray(va), np.asarray(vb), err_msg=name)
    sa, sb = a.cache.static, b.cache.static
    assert {k: sa.indicator_availability.get(k) for k in KEYS} == {k: sb.indicator_availability.get(k) for k in KEYS}
    assert {k: sa.auto_ranges.get(k) for k in KEYS} == {k: sb.auto_ranges.get(k) for k in KEYS}
    assert a.cache.string_tables.get("ind_keys") == b.cache.string_tables.get("ind_keys")
    for i in (0, 2, 60, 150, 299):
        fa, fb = a.frame(i), b.frame(i)
        for key in ("speed_value", "alt_value", "indicator_values", "indicator_availability", "auto_ranges"):
            assert fa[key] == fb[key], (i, key, fa[key], fb[key])
    assert Path(a.native_states_path).read_bytes() == Path(b.native_states_path).read_bytes()
    # export children read the derived on-disk manifest
    child = pickle.loads(pickle.dumps(a))
    for name in ("speed", "alt", "ind_speed_text", "ind_alt_text"):
        np.testing.assert_array_equal(np.asarray(child.cache.get_vector(name)),
                                      np.asarray(b.cache.get_vector(name)), err_msg=name)


@pytest.mark.parametrize("src_from,src_to", [
    (("fit", "fit"), ("gpmf", "gpmf")), (("gpmf", "gpmf"), ("fit", "fit")), (("fit", "gpx"), ("gpx", "fit")),
    (("gpx", "gpx"), ("gpmf", "gpmf")), (("gpmf", "fit"), ("gpmf", "gpx")),
])
def test_rebind_equals_fresh_preparation(src_from, src_to):
    from src.hud_source_rebind import rebind_prepared_hud_data
    old = _prepared(_ctx(src_from))
    req = _ctx(src_to)
    rebound = rebind_prepared_hud_data(old, req)
    assert rebound is not None and rebound["provider"] is not old["provider"]
    _assert_same(rebound, _prepared(req))


def test_zero_speed_stays_a_value_not_missing():
    from src.hud_source_rebind import rebind_prepared_hud_data
    rebound = rebind_prepared_hud_data(_prepared(_ctx(("fit", "fit"))), _ctx(("gpmf", "gpmf")))
    frame = rebound["provider"].frame(30)  # 1 s: GPMF 0 km/h
    assert frame["speed_value"] == 0.0 and frame["indicator_values"]["speed_text"] == 0.0


def test_unavailable_source_is_hidden_with_no_values():
    """Switching to a source the project does not have: hidden, no stale value from the old source."""
    from src.hud_source_rebind import rebind_prepared_hud_data
    # Same project telemetry on both sides (no FIT at all), as is_hud_data_candidate_compatible requires.
    req = _ctx(("fit", "fit"), available={"speed_text": False, "alt_text": False}, fit_data={})
    rebound = rebind_prepared_hud_data(_prepared(_ctx(("gpmf", "gpmf"), fit_data={})), req)
    frame = rebound["provider"].frame(150)
    assert frame["speed_value"] is None and frame["alt_value"] is None
    assert "speed_text" not in frame["indicator_values"]
    assert frame["indicator_availability"]["speed_text"] is False
    _assert_same(rebound, _prepared(req))


def test_unchanged_sources_keep_the_same_data_and_other_columns_are_shared():
    from src.hud_source_rebind import rebind_prepared_hud_data
    old = _prepared(_ctx(("gpmf", "gpmf")))
    assert rebind_prepared_hud_data(old, _ctx(("gpmf", "gpmf"))) is old
    rebound = rebind_prepared_hud_data(old, _ctx(("fit", "gpmf")))
    assert rebound["provider"].cache.columns["target_ts"] is old["provider"].cache.columns["target_ts"]
    assert rebound["provider"].cache.columns["ind_alt_text"] is old["provider"].cache.columns["ind_alt_text"]


def test_store_rebinds_instead_of_reusing_a_provider_bound_to_old_sources():
    from src.ffmpeg import intel_native_exporter as ine
    old_ctx = _ctx(("fit", "fit"))
    old = _prepared(old_ctx)
    with ine._HUD_DATA_LOCK:
        ine._HUD_DATA_STORE.clear()
        ine._HUD_DATA_STORE[ine.intel_hud_data_fingerprint(old_ctx)] = {"data": old, "ctx": dict(old_ctx)}
    req = dict(old_ctx, layout=copy.deepcopy(old_ctx["layout"]))
    for k in KEYS:
        req["layout"]["indicators"][k]["source"] = "gpmf"
    assert not ine.is_hud_provider_reusable(old["provider"], ine.intel_hud_data_layout(req["layout"]))
    got = ine.prepared_intel_hud_data(req)
    assert got is not None and got["provider"] is not old["provider"]
    assert got["provider"].frame(150)["speed_value"] is not None
    # back to the original sources: the original prepared data again (exact fingerprint)
    assert ine.prepared_intel_hud_data(old_ctx) is old
    assert ine.is_hud_provider_reusable(got["provider"], ine.intel_hud_data_layout(req["layout"]))


def test_distance_switch_rebinds_with_parity():
    from src.hud_source_rebind import rebind_prepared_hud_data
    ctx = _ctx(("gpmf", "gpmf"))
    ctx["layout"]["indicators"]["dist_text"] = {"form": "text", "source": "gpmf"}
    old = _prepared(ctx)
    req = copy.deepcopy(ctx)
    req["layout"]["indicators"]["dist_text"]["source"] = "fit"
    rebound = rebind_prepared_hud_data(old, req)
    assert rebound is not None and rebound["provider"] is not old["provider"]
    _assert_same(rebound, _prepared(req))
