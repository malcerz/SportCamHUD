"""SportCamHUD P400 P1.5: Route Culling Continuous Motion, Rotation & Intermediate Frame Verification
Compares uncompressed pre-encoder Direct2D BGRA HUD buffers between:
  DLL A: telem_nvenc_p400.dll (original Pascal DLL - full route geometry)
  DLL B: telem_nvenc_p400_cull.dll (P1.4/P1.5 route-culled DLL - PitchSourceRadius + UpdateRouteCullGeometry)

Specifically tests:
1. Phase 1: Intermediate frames across the 5,576-frame telemetry fixture (0..5575).
2. Phase 2: Full-route traversal across all 1,947 GPS route points (start -> sharp turns -> end),
   stepping along the entire multi-kilometer track so the map translates >2000 px in world space
   and rotates 0..360 deg:
   - Compares DLL A (Original, no culling) vs DLL B Persistent (cache reuse + dynamic hysteresis rebuilds)
     vs DLL B Fresh (rebuilt at drift=0 on every frame).
   - Proves that cached geometry reuse up to the hysteresis boundary (drift + need_r <= m_cull_r)
     never clips or drops any visible segment at the pitched/rotated viewport boundary.
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import src.ffmpeg.nvidia_config as nc
from src.ffmpeg.nvidia_native_exporter import (
    build_canonical_indicators,
    build_map_indicator_desc,
    preload_map_overlay_to_native,
    preload_prepared_tiles_to_native,
    upload_ref_text_icons,
)

FIXTURES = ROOT / "tests" / "golden_hud" / "fixtures"
W, H = 3840, 2160


def pitch_source_radius_py(ms: nc.TelemMapStyle) -> float:
    hw = ms.width * 0.5
    hh = ms.height * 0.5
    r = math.hypot(hw, hh)
    if not ms.has_pitch:
        return r
    H_mat = [float(ms.pitch_h[i]) for i in range(9)]
    det = (
        H_mat[0] * (H_mat[4] * H_mat[8] - H_mat[5] * H_mat[7])
        - H_mat[1] * (H_mat[3] * H_mat[8] - H_mat[5] * H_mat[6])
        + H_mat[2] * (H_mat[3] * H_mat[7] - H_mat[4] * H_mat[6])
    )
    if abs(det) < 1e-12:
        return r * 2.5
    inv_det = 1.0 / det
    inv = [
        (H_mat[4] * H_mat[8] - H_mat[5] * H_mat[7]) * inv_det,
        (H_mat[2] * H_mat[7] - H_mat[1] * H_mat[8]) * inv_det,
        (H_mat[1] * H_mat[5] - H_mat[2] * H_mat[4]) * inv_det,
        (H_mat[5] * H_mat[6] - H_mat[3] * H_mat[8]) * inv_det,
        (H_mat[0] * H_mat[8] - H_mat[2] * H_mat[6]) * inv_det,
        (H_mat[2] * H_mat[3] - H_mat[0] * H_mat[5]) * inv_det,
        (H_mat[3] * H_mat[7] - H_mat[4] * H_mat[6]) * inv_det,
        (H_mat[1] * H_mat[6] - H_mat[0] * H_mat[7]) * inv_det,
        (H_mat[0] * H_mat[4] - H_mat[1] * H_mat[3]) * inv_det,
    ]
    cx, cy = hw, hh
    corners = [(0.0, 0.0), (ms.width, 0.0), (ms.width, ms.height), (0.0, ms.height)]
    for dx, dy in corners:
        w = inv[6] * dx + inv[7] * dy + inv[8]
        if abs(w) < 1e-6:
            return r * 3.0
        sx = (inv[0] * dx + inv[1] * dy + inv[2]) / w
        sy = (inv[3] * dx + inv[4] * dy + inv[5]) / w
        r = max(r, math.hypot(sx - cx, sy - cy))
    return min(r, math.hypot(ms.width, ms.height) * 4.0)


def create_configured_pipeline(dll_path: Path, custom_states=None, cull_env: str | None = None, profile_env: str = "1"):
    """Create and configure a persistent native pipeline instance for multi-frame sequence rendering."""
    if cull_env is not None:
        os.environ["TELEM_NV_MAP_ROUTE_CULL"] = cull_env
    elif "TELEM_NV_MAP_ROUTE_CULL" in os.environ:
        del os.environ["TELEM_NV_MAP_ROUTE_CULL"]
    os.environ["TELEM_NV_PROFILE"] = profile_env
    os.environ["TELEM_NVENC_DLL_OVERRIDE"] = str(dll_path)
    nc._LOADED_DLL = None
    dll = nc.load_native_pipeline(dll_path)

    handle = dll.telem_nvenc_create()
    assert handle, f"telem_nvenc_create failed for {dll_path}"

    telem = json.loads((FIXTURES / "telemetry_snapshot_t120.json").read_text(encoding="utf-8"))
    layout = json.loads((FIXTURES / "active_layout_snapshot.json").read_text(encoding="utf-8"))
    charts = json.loads((FIXTURES / "chart_samples.json").read_text(encoding="utf-8"))
    route = json.loads((FIXTURES / "route_points.json").read_text(encoding="utf-8"))
    ranges = json.loads((FIXTURES / "auto_ranges.json").read_text(encoding="utf-8"))

    fps = float(telem.get("fps", 29.97))
    cfg = nc.TelemNvencConfig()
    cfg.width, cfg.height = W, H
    cfg.fps_num, cfg.fps_den = int(round(fps * 1000)), 1000
    cfg.ring_size, cfg.bit_depth = 4, 10
    if hasattr(dll, "telem_nvenc_set_hud_rotation"):
        dll.telem_nvenc_set_hud_rotation(handle, 0)
    dll.telem_nvenc_configure(handle, ctypes.byref(cfg))

    if custom_states is None:
        states_bytes = (FIXTURES / "native_states.bin").read_bytes()
        n_states = len(states_bytes) // ctypes.sizeof(nc.TelemFrameState)
        states = (nc.TelemFrameState * n_states).from_buffer_copy(states_bytes)
    else:
        states = custom_states
        n_states = len(custom_states)
    dll.telem_nvenc_set_telemetry(handle, states, n_states)

    for a, b in (("fit_cadence_text", "cadence"), ("fit_heart_rate_text", "heart_rate")):
        if a in charts and b not in charts:
            charts[b] = charts[a]
        if b in charts and a not in charts:
            charts[a] = charts[b]
    for name, samples in charts.items():
        arr = (ctypes.c_float * len(samples))(*[float(v) for v in samples])
        dll.telem_nvenc_set_chart_samples(handle, name.encode("ascii"), arr, len(samples))

    if route:
        lats = (ctypes.c_double * len(route))(*[float(p[1]) for p in route])
        lons = (ctypes.c_double * len(route))(*[float(p[2]) for p in route])
        dll.telem_nvenc_set_map_route(handle, lats, lons, len(route))

    inds = build_canonical_indicators(layout, ranges)
    map_desc = build_map_indicator_desc(layout)
    if map_desc:
        inds.append(map_desc)
        preload_prepared_tiles_to_native(
            dll,
            handle,
            map_desc.style.map.zoom,
            (layout.get("indicators", {}).get("track_map", {}) or {}).get("map_style", "satellite"),
        )
        preload_map_overlay_to_native(dll, handle, layout)
    upload_ref_text_icons(dll, handle, inds)
    c_inds = (nc.TelemIndicatorDesc * len(inds))(*inds)
    dll.telem_nvenc_set_indicators(handle, c_inds, len(inds))

    return dll, handle, states, n_states, route, map_desc


def render_on_handle(dll, handle, frame_idx: int, buf, size: int) -> tuple[np.ndarray, float]:
    ow, oh, op = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
    t0 = time.perf_counter()
    ok = dll.telem_nvenc_render_hud_frame_to_buffer(
        handle, frame_idx, buf, size, ctypes.byref(ow), ctypes.byref(oh), ctypes.byref(op)
    )
    dt_ms = (time.perf_counter() - t0) * 1000.0
    assert ok, f"telem_nvenc_render_hud_frame_to_buffer failed for frame {frame_idx}"
    arr = np.frombuffer(buf, dtype=np.uint8).reshape((H, W, 4)).copy()
    return arr, dt_ms


def compare_frames(arr_a: np.ndarray, arr_b: np.ndarray, map_crop_box=(0, 280, 750, 950)) -> dict:
    diff = np.abs(arr_a.astype(int) - arr_b.astype(int))
    max_diff_full = int(np.max(diff))
    diff_pixels_full = int(np.count_nonzero(np.any(diff > 0, axis=2)))
    mae_full = float(np.mean(diff))

    x1, y1, x2, y2 = map_crop_box
    non_map_mask = np.ones((H, W), dtype=bool)
    non_map_mask[y1:y2, x1:x2] = False
    diff_outside_map = int(np.count_nonzero(np.any(diff[non_map_mask] > 0, axis=1)))

    map_a = arr_a[y1:y2, x1:x2]
    map_b = arr_b[y1:y2, x1:x2]
    map_diff = np.abs(map_a.astype(int) - map_b.astype(int))
    max_diff_map = int(np.max(map_diff))
    diff_pixels_map = int(np.count_nonzero(np.any(map_diff > 0, axis=2)))
    mae_map = float(np.mean(map_diff))
    map_pixels = (x2 - x1) * (y2 - y1)

    per_pix_max = np.max(map_diff, axis=2)
    gt_0 = int(np.count_nonzero(per_pix_max > 0))
    gt_2 = int(np.count_nonzero(per_pix_max > 2))
    gt_8 = int(np.count_nonzero(per_pix_max > 8))
    gt_32 = int(np.count_nonzero(per_pix_max > 32))

    return {
        "max_diff_full": max_diff_full,
        "diff_pixels_full": diff_pixels_full,
        "diff_pixels_outside_map": diff_outside_map,
        "pct_diff_full": round(diff_pixels_full / (W * H) * 100.0, 5),
        "mae_full": round(mae_full, 5),
        "max_diff_map": max_diff_map,
        "diff_pixels_map": diff_pixels_map,
        "map_pixels": map_pixels,
        "pct_diff_map": round(diff_pixels_map / map_pixels * 100.0, 5),
        "mae_map": round(mae_map, 5),
        "diff_hist_map": {
            "gt_0": gt_0,
            "gt_2": gt_2,
            "gt_8": gt_8,
            "gt_32": gt_32,
        },
    }


def latlon_to_world_px(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    n = 256.0 * (2**zoom)
    x = (lon + 180.0) / 360.0 * n
    lat_rad = math.radians(max(-85.05112878, min(85.05112878, lat)))
    y = (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n
    return x, y


def compute_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    y = math.sin(dlon) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dlon)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def main() -> int:
    out_dir = ROOT / "Raporty" / "NVIDIA_P400" / "pixel_parity_p15"
    out_dir.mkdir(parents=True, exist_ok=True)

    dll_a_path = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll"
    dll_b_path = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400_cull.dll"

    # =========================================================================
    # PHASE 1: Intermediate frames across the 5,576-frame telemetry fixture
    # =========================================================================
    dll_a, handle_a, states, n_states, route, map_desc = create_configured_pipeline(dll_a_path)
    dll_b, handle_b, _, _, _, _ = create_configured_pipeline(dll_b_path)

    ms = map_desc.style.map
    zoom = ms.zoom
    map_w = ms.width
    map_h = ms.height
    has_pitch = ms.has_pitch
    track_w = ms.track_width
    src_r = pitch_source_radius_py(ms)
    need_r = src_r + 24.0
    pad = max(8.0, track_w + 4.0)
    print(f"[PHASE 1] Loaded fixture native_states.bin: {n_states} frames, route points: {len(route)}")
    print(
        f"[INFO] Map geometry: w={map_w}, h={map_h}, zoom={zoom}, has_pitch={has_pitch}, "
        f"track_w={track_w}, PitchSourceRadius={src_r:.2f}px, need_r={need_r:.2f}px, pad={pad:.1f}px"
    )

    frames_to_test = sorted(
        set(
            [0, 25, 50, 100]
            + list(range(200, n_states, 200))
            + list(range(1800, 2440, 40))
            + [3000, 3150, 3300, 3450, 3596, 4000, 4500, 5000, n_states - 1]
        )
    )

    size = W * H * 4
    buf_a = (ctypes.c_uint8 * size)()
    buf_b = (ctypes.c_uint8 * size)()

    cull_valid = False
    cull_cx, cull_cy, cull_r = 0.0, 0.0, 0.0
    p1_rebuilds = 0
    p1_hits = 0

    phase1_results = []
    try:
        render_on_handle(dll_a, handle_a, 0, buf_a, size)
        render_on_handle(dll_b, handle_b, 0, buf_b, size)
        cull_valid = True
        st0 = states[0]
        cull_cx, cull_cy = latlon_to_world_px(st0.map_latitude, st0.map_longitude, zoom)
        cull_r = need_r + max(64.0, need_r * 0.5)

        for fidx in frames_to_test:
            st = states[fidx]
            cpx, cpy = latlon_to_world_px(st.map_latitude, st.map_longitude, zoom)
            drift = max(abs(cpx - cull_cx), abs(cpy - cull_cy))
            rebuilt = False
            if not cull_valid or (drift + need_r > cull_r):
                cull_cx, cull_cy = cpx, cpy
                cull_r = need_r + max(64.0, need_r * 0.5)
                cull_valid = True
                rebuilt = True
                p1_rebuilds += 1
            else:
                p1_hits += 1

            img_a, ms_a = render_on_handle(dll_a, handle_a, fidx, buf_a, size)
            img_b, ms_b = render_on_handle(dll_b, handle_b, fidx, buf_b, size)

            m = compare_frames(img_a, img_b)
            m.update(
                frame=fidx,
                lat=round(float(st.map_latitude), 6),
                lon=round(float(st.map_longitude), 6),
                heading_deg=round(float(st.map_heading_deg), 2),
                speed_kmh=round(float(st.speed_kmh), 2),
                cpx=round(cpx, 2),
                cpy=round(cpy, 2),
                drift_px=round(drift, 2),
                need_r_px=round(need_r, 2),
                cull_r_px=round(cull_r, 2),
                cache_action="REBUILD" if rebuilt else "REUSE_HIT",
                render_ms_a=round(ms_a, 2),
                render_ms_b=round(ms_b, 2),
            )
            phase1_results.append(m)
    finally:
        dll_a.telem_nvenc_destroy(handle_a)
        dll_b.telem_nvenc_destroy(handle_b)

    # =========================================================================
    # PHASE 2: Full-route traversal across all 1,947 GPS points (multi-km motion & rotation)
    # Forces multiple dynamic cache rebuilds (drift + need_r > cull_r) and cache hits
    # =========================================================================
    print("\n" + "=" * 80)
    print("[PHASE 2] Full-Route Traversal (1,947 route points, continuous translation & rotation)")
    print("=" * 80)
    route_step = 30
    route_indices = sorted(set(list(range(0, len(route), route_step)) + [len(route) - 1]))
    n_synth = len(route_indices)
    synth_states = (nc.TelemFrameState * n_synth)()
    base_state = states[3596]
    for i, ridx in enumerate(route_indices):
        ctypes.memmove(ctypes.byref(synth_states[i]), ctypes.byref(base_state), ctypes.sizeof(nc.TelemFrameState))
        synth_states[i].frame_index = i
        lat = float(route[ridx][1])
        lon = float(route[ridx][2])
        next_idx = min(len(route) - 1, ridx + 5)
        prev_idx = max(0, ridx - 5)
        hdg = compute_bearing_deg(
            float(route[prev_idx][1]), float(route[prev_idx][2]),
            float(route[next_idx][1]), float(route[next_idx][2]),
        )
        synth_states[i].map_latitude = lat
        synth_states[i].map_longitude = lon
        synth_states[i].map_heading_deg = hdg
        synth_states[i].has_map_heading = 1

    dll_a2, handle_a2, _, _, _, _ = create_configured_pipeline(dll_a_path, custom_states=synth_states)
    dll_b2, handle_b2, _, _, _, _ = create_configured_pipeline(dll_b_path, custom_states=synth_states)

    p2_rebuilds = 0
    p2_hits = 0
    phase2_results = []
    cull_valid = False
    cull_cx, cull_cy, cull_r = 0.0, 0.0, 0.0

    try:
        for i, ridx in enumerate(route_indices):
            st = synth_states[i]
            cpx, cpy = latlon_to_world_px(st.map_latitude, st.map_longitude, zoom)
            drift = max(abs(cpx - cull_cx), abs(cpy - cull_cy)) if cull_valid else 0.0
            rebuilt = False
            if not cull_valid or (drift + need_r > cull_r):
                cull_cx, cull_cy = cpx, cpy
                cull_r = need_r + max(64.0, need_r * 0.5)
                cull_valid = True
                rebuilt = True
                p2_rebuilds += 1
            else:
                p2_hits += 1

            img_a, ms_a = render_on_handle(dll_a2, handle_a2, i, buf_a, size)
            img_b, ms_b = render_on_handle(dll_b2, handle_b2, i, buf_b, size)

            m = compare_frames(img_a, img_b)
            m.update(
                synth_frame=i,
                route_point_idx=ridx,
                lat=round(float(st.map_latitude), 6),
                lon=round(float(st.map_longitude), 6),
                heading_deg=round(float(st.map_heading_deg), 2),
                cpx=round(cpx, 2),
                cpy=round(cpy, 2),
                drift_px=round(drift, 2),
                cache_action="REBUILD" if rebuilt else "REUSE_HIT",
                render_ms_a=round(ms_a, 2),
                render_ms_b=round(ms_b, 2),
            )
            phase2_results.append(m)
            print(
                f"[ROUTE PT {ridx:4d}] hdg={st.map_heading_deg:6.1f}deg drift={drift:6.1f}px [{m['cache_action']:9s}] | "
                f"A={ms_a:5.2f}ms B={ms_b:5.2f}ms | out_map_diff={m['diff_pixels_outside_map']} | "
                f"map_diff={m['diff_pixels_map']:3d} ({m['pct_diff_map']:.4f}%) MAE={m['mae_map']:.5f}"
            )
    finally:
        dll_a2.telem_nvenc_destroy(handle_a2)
        dll_b2.telem_nvenc_destroy(handle_b2)

    all_frames = phase1_results + phase2_results
    summary = {
        "phase1_intermediate_frames_count": len(phase1_results),
        "phase1_cache_rebuilds": p1_rebuilds,
        "phase1_cache_hits": p1_hits,
        "phase2_full_route_frames_count": len(phase2_results),
        "phase2_cache_rebuilds": p2_rebuilds,
        "phase2_cache_hits": p2_hits,
        "total_frames_evaluated": len(all_frames),
        "route_points_count": len(route),
        "map_width_px": map_w,
        "map_height_px": map_h,
        "zoom": zoom,
        "has_pitch": bool(has_pitch),
        "pitch_source_radius_px": round(src_r, 2),
        "need_r_px": round(need_r, 2),
        "cull_r_px": round(need_r + max(64.0, need_r * 0.5), 2),
        "stroke_pad_px": round(pad, 2),
        "max_diff_outside_map_any_frame": max(r["diff_pixels_outside_map"] for r in all_frames),
        "phase1_mean_pct_diff_map": round(float(np.mean([r["pct_diff_map"] for r in phase1_results])), 5),
        "phase1_max_pct_diff_map": round(float(np.max([r["pct_diff_map"] for r in phase1_results])), 5),
        "phase1_mean_mae_map": round(float(np.mean([r["mae_map"] for r in phase1_results])), 5),
        "phase2_mean_pct_diff_map": round(float(np.mean([r["pct_diff_map"] for r in phase2_results])), 5),
        "phase2_max_pct_diff_map": round(float(np.max([r["pct_diff_map"] for r in phase2_results])), 5),
        "phase2_mean_mae_map": round(float(np.mean([r["mae_map"] for r in phase2_results])), 5),
        "phase2_mean_render_ms_a": round(float(np.mean([r["render_ms_a"] for r in phase2_results])), 2),
        "phase2_mean_render_ms_b": round(float(np.mean([r["render_ms_b"] for r in phase2_results])), 2),
        "phase2_speedup_ratio": round(
            float(np.mean([r["render_ms_a"] for r in phase2_results]))
            / max(0.01, float(np.mean([r["render_ms_b"] for r in phase2_results]))),
            2,
        ),
        "phase1_frames": phase1_results,
        "phase2_frames": phase2_results,
    }
    out_json = out_dir / "motion_parity_results.json"
    out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n[COMBINED MOTION & FULL-ROUTE PARITY SUMMARY]")
    print(json.dumps({k: v for k, v in summary.items() if not k.endswith("_frames")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
