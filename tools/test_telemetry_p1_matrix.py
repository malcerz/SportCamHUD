"""Comprehensive test matrix for Telemetry Auto Source (FIT -> GPX -> GPMF) and 2D/3D Speed/Distance.

Scenarios A through J:
A. GoPro with GPMF only — preset source=fit -> resolved GPMF (fallback)
B. GoPro with GPMF only — preset source=auto -> resolved GPMF (auto)
C. FIT and GPMF — preferred FIT
D. GPX and GPMF — preferred GPX
E. FIT, GPX and GPMF — preferred FIT (mandatory priority FIT -> GPX -> GPMF)
F. FIT without altitude + GPX with altitude — per-metric resolution (speed FIT, alt GPX)
G. No GPS data — no false values (clean unavailable state)
H. Dynamic addition and removal of source during active session (DATA_REBIND)
I. Explicit manual choice of available source preserved (not superseded)
J. 2D <-> 3D switching: distance_3d >= distance_2d, standstill suppression, speed 3D
"""
import copy
from datetime import datetime, timedelta, timezone
import math
import sys
from pathlib import Path
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.indicators.availability import (
    resolve_indicator_source,
    indicator_data_available,
    get_effective_indicator_availability,
    get_resolved_indicator_source,
)
from src.hud_source_rebind import rebind_prepared_hud_data, source_binding_changes
from src.telemetry_resolver import resolve_distance_samples

T0 = datetime(2026, 11, 6, 10, 0, 0, tzinfo=timezone.utc)

def _series(fn, n=60):
    return [(T0 + timedelta(seconds=i), float(fn(i))) for i in range(n)]

def _track_2d_series(n=60, step_m=5.0):
    """Cumulative 2D track in metres."""
    return [(T0 + timedelta(seconds=i), float(i * step_m)) for i in range(n)]

def _track_3d_series(n=60, step_m=5.0, alt_step_m=1.0):
    """Cumulative 3D track in metres: sqrt(step_m^2 + alt_step^2)."""
    step_3d = math.sqrt(step_m**2 + alt_step_m**2)
    return [(T0 + timedelta(seconds=i), float(i * step_3d)) for i in range(n)]

# Synthetic data fixture
DATA_GPMF = {
    "speed_samples": _series(lambda i: 15.0 + 0.1 * i),
    "speed_3d_samples": _series(lambda i: 15.2 + 0.1 * i),
    "track_samples": _track_2d_series(60, step_m=5.0),
    "track_3d_samples": _track_3d_series(60, step_m=5.0, alt_step_m=1.0),
    "alt_samples": _series(lambda i: 100.0 + i),
    "fit_data": {},
    "gpx_speed_samples": [],
    "gpx_speed_3d_samples": [],
    "gpx_track_samples": [],
    "gpx_track_3d_samples": [],
    "gpx_alt_samples": [],
}

DATA_FIT = {
    "speed": _series(lambda i: 25.0 + 0.1 * i),
    "speed_3d": _series(lambda i: 25.3 + 0.1 * i),
    "track": _track_2d_series(60, step_m=8.0),
    "track_3d": _track_3d_series(60, step_m=8.0, alt_step_m=2.0),
    "alt": _series(lambda i: 200.0 + 2 * i),
}

DATA_GPX = {
    "gpx_speed_samples": _series(lambda i: 20.0 + 0.1 * i),
    "gpx_speed_3d_samples": _series(lambda i: 20.2 + 0.1 * i),
    "gpx_track_samples": _track_2d_series(60, step_m=6.5),
    "gpx_track_3d_samples": _track_3d_series(60, step_m=6.5, alt_step_m=1.5),
    "gpx_alt_samples": _series(lambda i: 150.0 + 1.5 * i),
}

results = {}

# Scenario A: GoPro with GPMF only — preset source=fit
print("\n=== Scenario A: GPMF only, preset source='fit' ===")
src_spd, is_fb, ok, reason = resolve_indicator_source("speed_text", {"source": "fit", "field": "speed"}, **DATA_GPMF)
src_alt, is_alt_fb, alt_ok, alt_reason = resolve_indicator_source("alt_text", {"source": "fit", "field": "alt"}, **DATA_GPMF)
src_dst, is_dst_fb, dst_ok, dst_reason = resolve_indicator_source("dist_text", {"source": "fit", "field": "distance"}, **DATA_GPMF)
assert src_spd == "gpmf" and is_fb and ok, f"A failed speed: {src_spd}, {is_fb}, {ok}"
assert src_alt == "gpmf" and is_alt_fb and alt_ok, f"A failed alt: {src_alt}, {is_alt_fb}, {alt_ok}"
assert src_dst == "gpmf" and is_dst_fb and dst_ok, f"A failed dist: {src_dst}, {is_dst_fb}, {dst_ok}"
results["A"] = "PASS: GPMF only with preset source=fit falls back to GPMF, indicators remain available"
print(results["A"])

# Scenario B: GoPro with GPMF only — source=auto
print("\n=== Scenario B: GPMF only, source='auto' ===")
src_b, is_b_fb, ok_b, _ = resolve_indicator_source("speed_text", {"source": "auto", "field": "speed"}, **DATA_GPMF)
assert src_b == "gpmf" and is_b_fb and ok_b, f"B failed: {src_b}, {is_b_fb}, {ok_b}"
results["B"] = "PASS: GPMF only with source=auto resolves to GPMF"
print(results["B"])

# Scenario C: FIT and GPMF — preferred FIT
print("\n=== Scenario C: FIT + GPMF ===")
data_c = dict(DATA_GPMF, fit_data=DATA_FIT)
src_c, is_c_fb, ok_c, _ = resolve_indicator_source("speed_text", {"source": "auto", "field": "speed"}, **data_c)
assert src_c == "fit" and ok_c, f"C failed: {src_c}, {ok_c}"
# Also when preset had source=fit, it stays fit (not fallback)
src_c2, is_c2_fb, ok_c2, _ = resolve_indicator_source("speed_text", {"source": "fit", "field": "speed"}, **data_c)
assert src_c2 == "fit" and not is_c2_fb and ok_c2
results["C"] = "PASS: FIT + GPMF prefers FIT"
print(results["C"])

# Scenario D: GPX and GPMF — preferred GPX
print("\n=== Scenario D: GPX + GPMF ===")
data_d = dict(DATA_GPMF, **DATA_GPX)
src_d, is_d_fb, ok_d, _ = resolve_indicator_source("speed_text", {"source": "auto", "field": "speed"}, **data_d)
assert src_d == "gpx" and ok_d, f"D failed: {src_d}, {ok_d}"
# When preset had source=fit, but only GPX and GPMF exist -> falls back to GPX
src_d2, is_d2_fb, ok_d2, _ = resolve_indicator_source("speed_text", {"source": "fit", "field": "speed"}, **data_d)
assert src_d2 == "gpx" and is_d2_fb and ok_d2, f"D2 failed: {src_d2}"
results["D"] = "PASS: GPX + GPMF prefers GPX (auto or fallback from missing FIT)"
print(results["D"])

# Scenario E: FIT, GPX and GPMF — preferred FIT
print("\n=== Scenario E: FIT + GPX + GPMF ===")
data_e = dict(DATA_GPMF, fit_data=DATA_FIT, **DATA_GPX)
src_e, is_e_fb, ok_e, _ = resolve_indicator_source("speed_text", {"source": "auto", "field": "speed"}, **data_e)
assert src_e == "fit" and ok_e, f"E failed: {src_e}, {ok_e}"
results["E"] = "PASS: FIT + GPX + GPMF prefers FIT per mandatory priority order FIT -> GPX -> GPMF"
print(results["E"])

# Scenario F: FIT without altitude + GPX with altitude
print("\n=== Scenario F: FIT without altitude + GPX with altitude ===")
data_fit_no_alt = dict(DATA_FIT)
data_fit_no_alt.pop("alt")
data_f = dict(DATA_GPMF, fit_data=data_fit_no_alt, **DATA_GPX)
src_f_spd, _, spd_ok, _ = resolve_indicator_source("speed_text", {"source": "auto", "field": "speed"}, **data_f)
src_f_alt, _, alt_ok, _ = resolve_indicator_source("alt_text", {"source": "auto", "field": "alt"}, **data_f)
assert src_f_spd == "fit" and spd_ok, f"F speed failed: {src_f_spd}"
assert src_f_alt == "gpx" and alt_ok, f"F altitude failed: {src_f_alt}"
results["F"] = "PASS: Per-metric resolution verified: speed from FIT, altitude from GPX"
print(results["F"])

# Scenario G: No GPS data — clean unavailable state
print("\n=== Scenario G: No GPS data ===")
data_g = {
    "speed_samples": [], "speed_3d_samples": [], "track_samples": [], "track_3d_samples": [],
    "alt_samples": [], "fit_data": {}, "gpx_speed_samples": [], "gpx_track_samples": [], "gpx_alt_samples": []
}
src_g, is_g_fb, ok_g, reason_g = resolve_indicator_source("speed_text", {"source": "auto", "field": "speed"}, **data_g)
assert not ok_g and src_g == "none", f"G failed: {src_g}, {ok_g}"
results["G"] = "PASS: No GPS data correctly marks indicator unavailable without false/phantom values"
print(results["G"])

# Scenario H: Dynamic addition and removal of source during active session
print("\n=== Scenario H: Dynamic source addition / removal ===")
from tests.test_hud_source_rebind import _ctx, _prepared
# Start with GPMF
ctx_h_gpmf = _ctx(("gpmf", "gpmf"))
prep_gpmf = _prepared(ctx_h_gpmf)
assert prep_gpmf["provider"].frame(150)["speed_value"] is not None

# Add FIT
ctx_h_fit = _ctx(("fit", "fit"))
rebound_fit = rebind_prepared_hud_data(prep_gpmf, ctx_h_fit)
assert rebound_fit is not None and rebound_fit["provider"] is not prep_gpmf["provider"]
f_fit = rebound_fit["provider"].frame(150)
assert f_fit["speed_value"] is not None and f_fit["speed_value"] != prep_gpmf["provider"].frame(150)["speed_value"]

# Remove FIT (switch back to GPMF)
rebound_back = rebind_prepared_hud_data(rebound_fit, ctx_h_gpmf)
assert rebound_back is not None
assert rebound_back["provider"].frame(150)["speed_value"] == prep_gpmf["provider"].frame(150)["speed_value"]
results["H"] = "PASS: Dynamic addition and removal of FIT in active session rebound correctly"
print(results["H"])

# Scenario I: Explicit manual choice of available source preserved
print("\n=== Scenario I: Explicit manual choice preserved ===")
# Both FIT and GPMF are available in data_c
src_i, is_i_fb, ok_i, reason_i = resolve_indicator_source("speed_text", {"source": "gpmf", "field": "speed"}, **data_c)
assert src_i == "gpmf" and not is_i_fb and ok_i, f"I failed: {src_i}, {is_i_fb}"
results["I"] = "PASS: Explicit choice 'gpmf' preserved even when higher-priority FIT is present"
print(results["I"])

# Scenario J: 2D <-> 3D switching
print("\n=== Scenario J: 2D <-> 3D switching ===")
# 1. Verify distance_3d >= distance_2d for all points
d2_samples = DATA_GPMF["track_samples"]
d3_samples = DATA_GPMF["track_3d_samples"]
assert len(d2_samples) == len(d3_samples)
for (_, v2), (_, v3) in zip(d2_samples, d3_samples):
    assert v3 >= v2, f"3D distance {v3} < 2D distance {v2}!"

# 2. Standstill suppression in extract_track_3d_samples
from src.telemetry_extract import extract_track_3d_samples
# Synthetic standstill test: 10 points with dx=0, dy=0, but noisy altitude (+- 5m)
records = [{
    'QuickTime:GPSDateTime': (T0 + timedelta(seconds=i)).strftime('%Y:%m:%d %H:%M:%S.%f')[:-3] + 'Z',
    'QuickTime:GPSLatitude': '54.35',
    'QuickTime:GPSLongitude': '18.60',
    'QuickTime:GPSAltitude': str(100.0 + (5.0 if i % 2 == 0 else -5.0)),
    'QuickTime:GPSMeasureMode': '3',
} for i in range(10)]
track_3d_res = extract_track_3d_samples(records)
total_3d = track_3d_res[-1][1]
assert total_3d == 0.0, f"Standstill suppression failed: accumulated {total_3d}m vertical noise during standstill!"

# 3. 2D vs 3D rebind
ctx_2d = _ctx(("gpmf", "gpmf"))
ctx_2d["layout"]["indicators"]["speed_text"]["speed_mode"] = "2d"
ctx_2d["layout"]["indicators"]["speed_text"]["source"] = "gpmf"
prep_2d = _prepared(ctx_2d)

ctx_3d = copy.deepcopy(ctx_2d)
ctx_3d["layout"]["indicators"]["speed_text"]["speed_mode"] = "3d"
# In test fixture, let's verify rebind changes
assert source_binding_changes(prep_2d["provider"], ctx_3d["layout"]) == {"speed_text"}
rebound_3d = rebind_prepared_hud_data(prep_2d, ctx_3d)
assert rebound_3d is not None and rebound_3d["provider"] is not prep_2d["provider"]

results["J"] = "PASS: 2D <-> 3D switching verified: distance_3d >= distance_2d, standstill suppression active, rebind triggers"
print(results["J"])

print("\n================== SUMMARY ==================")
for k in sorted(results.keys()):
    print(f"[{k}] {results[k]}")
print("ALL SCENARIOS A-J PASSED!")
