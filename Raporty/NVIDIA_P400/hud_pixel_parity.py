"""SportCamHUD P400: Golden HUD Pixel Parity Verification
Compares uncompressed pre-compression Direct2D BGRA HUD buffers rendered by:
  DLL A: telem_nvenc_p400.dll (original Pascal DLL)
  DLL B: telem_nvenc_p400_cull.dll (P1.4 route-culled DLL)

Checks:
- Straight sections
- Sharp turns
- Route intersections with map viewport edge
- Translation & heading rotation
- Pitched map
- Route start and end

Outputs detailed metrics and side-by-side comparison images.
"""
from __future__ import annotations

import argparse
import ctypes
import json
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
    preload_prepared_tiles_to_native,
    preload_map_overlay_to_native,
    upload_ref_text_icons,
)

FIXTURES = ROOT / "tests" / "golden_hud" / "fixtures"
W, H = 3840, 2160


def render_frame_bgra(dll_path: Path, frame_idx: int, cull_env: str | None = None) -> tuple[np.ndarray, float]:
    """Render a single uncompressed HUD frame to memory using the specified DLL."""
    if cull_env is not None:
        os.environ["TELEM_NV_MAP_ROUTE_CULL"] = cull_env
    elif "TELEM_NV_MAP_ROUTE_CULL" in os.environ:
        del os.environ["TELEM_NV_MAP_ROUTE_CULL"]
    os.environ["TELEM_NVENC_DLL_OVERRIDE"] = str(dll_path)
    nc._LOADED_DLL = None
    dll = nc.load_native_pipeline(dll_path)

    handle = dll.telem_nvenc_create()
    assert handle, f"telem_nvenc_create failed for {dll_path}"

    try:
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

        states_bytes = (FIXTURES / "native_states.bin").read_bytes()
        n = len(states_bytes) // ctypes.sizeof(nc.TelemFrameState)
        states = (nc.TelemFrameState * n).from_buffer_copy(states_bytes)
        dll.telem_nvenc_set_telemetry(handle, states, n)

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
                dll, handle, map_desc.style.map.zoom,
                (layout.get("indicators", {}).get("track_map", {}) or {}).get("map_style", "satellite"),
            )
            preload_map_overlay_to_native(dll, handle, layout)
        upload_ref_text_icons(dll, handle, inds)
        c_inds = (nc.TelemIndicatorDesc * len(inds))(*inds)
        dll.telem_nvenc_set_indicators(handle, c_inds, len(inds))

        size = W * H * 4
        buf = (ctypes.c_uint8 * size)()
        ow, oh, op = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()

        # Warm up
        dll.telem_nvenc_render_hud_frame_to_buffer(handle, frame_idx, buf, size, ctypes.byref(ow), ctypes.byref(oh), ctypes.byref(op))
        # Timed render
        t0 = time.perf_counter()
        ok = dll.telem_nvenc_render_hud_frame_to_buffer(handle, frame_idx, buf, size, ctypes.byref(ow), ctypes.byref(oh), ctypes.byref(op))
        dt_ms = (time.perf_counter() - t0) * 1000.0
        assert ok, f"telem_nvenc_render_hud_frame_to_buffer failed for frame {frame_idx}"
        arr = np.frombuffer(buf, dtype=np.uint8).reshape((H, W, 4)).copy()
        return arr, dt_ms
    finally:
        dll.telem_nvenc_destroy(handle)


def compare_frames(arr_a: np.ndarray, arr_b: np.ndarray, map_crop_box=(0, 280, 750, 950)):
    """Compare two BGRA frames across full frame and map region."""
    diff = np.abs(arr_a.astype(int) - arr_b.astype(int))
    max_diff_full = int(np.max(diff))
    diff_pixels_full = int(np.count_nonzero(np.any(diff > 0, axis=2)))
    mae_full = float(np.mean(diff))

    # Map region
    x1, y1, x2, y2 = map_crop_box
    map_a = arr_a[y1:y2, x1:x2]
    map_b = arr_b[y1:y2, x1:x2]
    map_diff = np.abs(map_a.astype(int) - map_b.astype(int))
    max_diff_map = int(np.max(map_diff))
    diff_pixels_map = int(np.count_nonzero(np.any(map_diff > 0, axis=2)))
    mae_map = float(np.mean(map_diff))
    map_pixels = (x2 - x1) * (y2 - y1)

    return {
        "max_diff_full": max_diff_full,
        "diff_pixels_full": diff_pixels_full,
        "total_pixels_full": W * H,
        "pct_diff_full": round(diff_pixels_full / (W * H) * 100.0, 5),
        "mae_full": round(mae_full, 5),
        "max_diff_map": max_diff_map,
        "diff_pixels_map": diff_pixels_map,
        "map_pixels": map_pixels,
        "pct_diff_map": round(diff_pixels_map / map_pixels * 100.0, 5),
        "mae_map": round(mae_map, 5),
    }


def main() -> int:
    out_dir = ROOT / "Raporty" / "NVIDIA_P400" / "pixel_parity"
    out_dir.mkdir(parents=True, exist_ok=True)

    dll_a = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll"
    dll_b = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400_cull.dll"

    assert dll_a.exists(), f"DLL A not found: {dll_a}"
    assert dll_b.exists(), f"DLL B not found: {dll_b}"

    # Test cases covering:
    # - Route start
    # - Straight section
    # - Sharp turn
    # - View edge intersections
    # - Rotated / high speed
    # - Route end / far section
    test_cases = [
        {"name": "start_route", "frame": 50, "desc": "Start of route, minimal prior track"},
        {"name": "straight_3000", "frame": 3000, "desc": "Straight section, high speed, heading ~0 deg"},
        {"name": "turn_sharp_20000", "frame": 20000, "desc": "Sharp curve / turn, dense track crossing view edges"},
        {"name": "turn_exit_20150", "frame": 20150, "desc": "Turn exit with high angular velocity"},
        {"name": "rotated_highspeed_40000", "frame": 40000, "desc": "High speed rotated viewport, heading shift"},
        {"name": "fixture_t120_3596", "frame": 3596, "desc": "Fixture frame 3596 (golden snapshot t=120s)"},
        {"name": "end_route_50000", "frame": 50000, "desc": "Near route end, long historical track trace"},
    ]

    results = []
    print("================================================================================")
    print("SPORTCAMHUD P400: GOLDEN HUD PIXEL PARITY VERIFICATION")
    print(f"DLL A: {dll_a.name}")
    print(f"DLL B: {dll_b.name}")
    print("================================================================================")

    # First: Control check: cull=0 on DLL B vs DLL A (must be 100% bit-identical)
    print("\n[CONTROL] Testing DLL B with TELEM_NV_MAP_ROUTE_CULL=0 vs DLL A on frame 3596...")
    arr_a, t_a = render_frame_bgra(dll_a, 3596)
    arr_b_c0, t_b0 = render_frame_bgra(dll_b, 3596, cull_env="0")
    ctrl_diff = np.abs(arr_a.astype(int) - arr_b_c0.astype(int))
    ctrl_max = int(np.max(ctrl_diff))
    ctrl_count = int(np.count_nonzero(ctrl_diff))
    print(f"[CONTROL RESULT] Max diff: {ctrl_max} | Differing pixels: {ctrl_count}")
    assert ctrl_max == 0 and ctrl_count == 0, f"Control test failed: cull=0 must be bit-identical to DLL A! Got max_diff={ctrl_max}"
    print("[CONTROL PASSED] DLL B with cull=0 is 100% BIT-IDENTICAL to original DLL A!")

    # Test cases with active culling
    map_crop_box = (0, 280, 750, 950)
    for tc in test_cases:
        fname = tc["name"]
        fidx = tc["frame"]
        desc = tc["desc"]
        print(f"\n--- Testing Case: {fname} (Frame {fidx}) [{desc}] ---")
        img_a, ms_a = render_frame_bgra(dll_a, fidx)
        img_b, ms_b = render_frame_bgra(dll_b, fidx)

        metrics = compare_frames(img_a, img_b, map_crop_box)
        metrics.update(case=fname, frame=fidx, desc=desc, render_ms_a=round(ms_a, 2), render_ms_b=round(ms_b, 2))
        results.append(metrics)

        print(f"  Render ms: DLL A = {ms_a:.2f} ms | DLL B (Cull) = {ms_b:.2f} ms (speedup: {ms_a/max(0.01, ms_b):.2f}x)")
        print(f"  Full Canvas (4K): Max diff = {metrics['max_diff_full']} | Differing = {metrics['diff_pixels_full']} / {metrics['total_pixels_full']} ({metrics['pct_diff_full']}%) | MAE = {metrics['mae_full']}")
        print(f"  Map Region Crop:  Max diff = {metrics['max_diff_map']} | Differing = {metrics['diff_pixels_map']} / {metrics['map_pixels']} ({metrics['pct_diff_map']}%) | MAE = {metrics['mae_map']}")

        # Save side-by-side visualization
        x1, y1, x2, y2 = map_crop_box
        crop_a = img_a[y1:y2, x1:x2, :3]
        crop_b = img_b[y1:y2, x1:x2, :3]
        # Diff amplification: 10x
        diff_vis = np.clip(np.abs(crop_a.astype(int) - crop_b.astype(int)) * 20, 0, 255).astype(np.uint8)
        sbs = np.hstack([crop_a, crop_b, diff_vis])
        sbs_path = out_dir / f"{fname}_comparison.png"
        cv2.imwrite(str(sbs_path), sbs)
        print(f"  Saved comparison image: {sbs_path.name}")

    summary_file = out_dir / "pixel_parity_results.json"
    summary_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[SUMMARY SAVED] {summary_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
