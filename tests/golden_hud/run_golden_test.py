import sys
import os
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import time
import json
import ctypes
import cv2
import numpy as np

import src.ffmpeg.nvidia_config as nc
from src.ffmpeg.nvidia_native_exporter import (
    build_canonical_indicators,
    build_map_indicator_desc,
    preload_prepared_tiles_to_native,
)

def run_test():
    fixtures_dir = Path(__file__).resolve().parent / "fixtures"
    golden_path = fixtures_dir / "golden_hud_rgba.png"
    layout_path = fixtures_dir / "active_layout_snapshot.json"
    telem_path = fixtures_dir / "telemetry_snapshot_t120.json"
    states_path = fixtures_dir / "native_states.bin"
    charts_path = fixtures_dir / "chart_samples.json"
    route_path = fixtures_dir / "route_points.json"
    ranges_path = fixtures_dir / "auto_ranges.json"

    assert golden_path.exists(), f"Golden frame missing: {golden_path}"
    assert layout_path.exists(), f"Layout snapshot missing: {layout_path}"
    assert telem_path.exists(), f"Telemetry snapshot missing: {telem_path}"
    assert states_path.exists(), f"Native states missing: {states_path}"

    with open(layout_path, "r", encoding="utf-8") as f:
        layout = json.load(f)
    with open(telem_path, "r", encoding="utf-8") as f:
        telem_data = json.load(f)
    with open(charts_path, "r", encoding="utf-8") as f:
        chart_samples_dict = json.load(f)
    with open(route_path, "r", encoding="utf-8") as f:
        route_points = json.load(f)
    with open(ranges_path, "r", encoding="utf-8") as f:
        auto_ranges = json.load(f)

    golden_img = cv2.imread(str(golden_path), cv2.IMREAD_UNCHANGED)
    assert golden_img.shape == (2160, 3840, 4), f"Unexpected shape: {golden_img.shape}"
    g_rgba = cv2.cvtColor(golden_img, cv2.COLOR_BGRA2RGBA)
    g_active = (g_rgba[:, :, 3] > 10)

    # Load NVIDIA native DLL
    dll = nc.load_native_pipeline()
    handle = dll.telem_nvenc_create()
    assert handle, "Failed to create NVIDIA native handle"

    fps = float(telem_data.get("fps", 29.97))
    f_idx = int(telem_data.get("frame_idx", 3596))

    cfg = nc.TelemNvencConfig()
    cfg.width = 3840
    cfg.height = 2160
    cfg.fps_num = int(round(fps * 1000))
    cfg.fps_den = 1000
    cfg.ring_size = 4
    cfg.bit_depth = 10
    if hasattr(dll, "telem_nvenc_set_hud_rotation"):
        dll.telem_nvenc_set_hud_rotation(handle, 0)
    dll.telem_nvenc_configure(handle, ctypes.byref(cfg))

    # Set telemetry states table from frozen binary fixture
    states_bytes = states_path.read_bytes()
    states_count = len(states_bytes) // ctypes.sizeof(nc.TelemFrameState)
    states_arr = (nc.TelemFrameState * states_count).from_buffer_copy(states_bytes)
    dll.telem_nvenc_set_telemetry(handle, states_arr, states_count)

    # Set chart samples
    if "fit_cadence_text" in chart_samples_dict and "cadence" not in chart_samples_dict:
        chart_samples_dict["cadence"] = chart_samples_dict["fit_cadence_text"]
    if "cadence" in chart_samples_dict and "fit_cadence_text" not in chart_samples_dict:
        chart_samples_dict["fit_cadence_text"] = chart_samples_dict["cadence"]
    if "fit_heart_rate_text" in chart_samples_dict and "heart_rate" not in chart_samples_dict:
        chart_samples_dict["heart_rate"] = chart_samples_dict["fit_heart_rate_text"]
    if "heart_rate" in chart_samples_dict and "fit_heart_rate_text" not in chart_samples_dict:
        chart_samples_dict["fit_heart_rate_text"] = chart_samples_dict["heart_rate"]
    for name, samples in chart_samples_dict.items():
        c_samples = (ctypes.c_float * len(samples))(*[float(v) for v in samples])
        dll.telem_nvenc_set_chart_samples(handle, name.encode("ascii"), c_samples, len(samples))

    # Set GPS route
    if route_points:
        route_lats = (ctypes.c_double * len(route_points))(*[float(pt[1]) for pt in route_points])
        route_lons = (ctypes.c_double * len(route_points))(*[float(pt[2]) for pt in route_points])
        dll.telem_nvenc_set_map_route(handle, route_lats, route_lons, len(route_points))

    # Set indicators
    indicators_list = build_canonical_indicators(layout, auto_ranges)
    map_desc = build_map_indicator_desc(layout)
    if map_desc:
        indicators_list.append(map_desc)
        preload_prepared_tiles_to_native(
            dll, handle, map_desc.style.map.zoom,
            (layout.get("indicators", {}).get("track_map", {}) or {}).get("map_style", "satellite")
        )
    c_inds = (nc.TelemIndicatorDesc * len(indicators_list))(*indicators_list)
    dll.telem_nvenc_set_indicators(handle, c_inds, len(indicators_list))

    buffer_size = 3840 * 2160 * 4
    raw_buf = (ctypes.c_uint8 * buffer_size)()
    out_w, out_h, out_pitch = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()

    # Measure render time
    t0 = time.perf_counter()
    ok = dll.telem_nvenc_render_hud_frame_to_buffer(
        handle, f_idx, raw_buf, buffer_size,
        ctypes.byref(out_w), ctypes.byref(out_h), ctypes.byref(out_pitch)
    )
    render_time_ms = (time.perf_counter() - t0) * 1000.0
    dll.telem_nvenc_destroy(handle)

    assert ok != 0, "Render failed in NVIDIA Native DLL"

    bgra_np = np.frombuffer(raw_buf, dtype=np.uint8).reshape((2160, 3840, 4))
    n_rgba = cv2.cvtColor(bgra_np, cv2.COLOR_BGRA2RGBA)
    n_active = (n_rgba[:, :, 3] > 10)

    # 1. Overall Canvas IoU
    overlap = int((g_active & n_active).sum())
    union = int((g_active | n_active).sum())
    canvas_iou = (overlap / union * 100.0) if union > 0 else 0.0

    print("========================================================================")
    print("           SPORTCAMHUD — NVIDIA NATIVE GOLDEN FRAME TEST                ")
    print("========================================================================")
    print(f"Resolution: 3840x2160 (4K UHD)")
    print(f"Timestamp:  t = 120.0s (Frame {f_idx})")
    print(f"Render Time: {render_time_ms:.2f} ms ({1000.0/render_time_ms:.1f} FPS)")
    print(f"Canvas Active Pixels: Golden={g_active.sum():,}, NVIDIA={n_active.sum():,}")
    print(f"Canvas IoU:  {canvas_iou:.2f}%  (Target: >= 70.0%)")
    print("------------------------------------------------------------------------")

    # Evaluate per-indicator bounding boxes
    W, H = 3840, 2160
    inds = layout.get("indicators", {})

    print(f"{'Indicator':<30} | {'Golden':<8} | {'NVIDIA':<8} | {'IoU %':<7} | {'MAE':<6} | Status")
    print("-" * 72)

    for key, cfg in inds.items():
        if not cfg.get("enabled", True) or cfg.get("visible") is False:
            continue
        cx = int(round(float(cfg.get("x", 50.0)) * W / 100.0))
        cy = int(round(float(cfg.get("y", 50.0)) * H / 100.0))
        size_pct = float(cfg.get("size", 10.0))

        if key == "speed_text":
            pad_w = 340; y1 = cy - 170; y2 = cy + 65; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w)
        elif key == "fit_curVpower_text":
            pad_w = 520; y1 = cy - 35; y2 = cy + 115; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w)
        elif key in ("alt_text", "fit_temperature_text") or cfg.get("orientation") == "vertical":
            pad_w = 160; pad_h = 360; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif key == "fit_distance_text":
            pad_w = int(round(size_pct * W / 100.0 * 0.55)); pad_h = 90; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif key == "compass":
            pad_w = pad_h = 180; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif key == "lean_indicator":
            pad_w = 120; pad_h = 90; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif "chart" in key or "cadence" in key or "heart" in key:
            pad_w = int(round(size_pct * W / 100.0 * 0.55)); pad_h = int(round(pad_w * 0.45)); x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif "map" in key:
            pad_w = 420; pad_h = 280; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif key == "time_display":
            pad_w = 260; pad_h = 55; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif key in ("exposure_text", "iso_text", "temp_text", "fit_gopro_battery_text"):
            pad_w = 120; pad_h = 25; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        elif "segment" in str(cfg.get("form", "")) or "battery" in key:
            pad_w = int(round(size_pct * W / 100.0 * 0.55)); pad_h = 80; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)
        else:
            pad_w = int(round(size_pct * W / 100.0 * 0.55)); pad_h = 90; x1 = max(0, cx - pad_w); x2 = min(W, cx + pad_w); y1 = max(0, cy - pad_h); y2 = min(H, cy + pad_h)

        g_crop = g_rgba[y1:y2, x1:x2]
        n_crop = n_rgba[y1:y2, x1:x2]
        gm = g_crop[:, :, 3] > 10
        nm = n_crop[:, :, 3] > 10
        gc = int(gm.sum())
        nc_cnt = int(nm.sum())
        i_cnt = int((gm & nm).sum())
        u_cnt = int((gm | nm).sum())
        iou = (i_cnt / u_cnt * 100.0) if u_cnt > 0 else 100.0
        diff = np.abs(g_crop.astype(np.float32) - n_crop.astype(np.float32))
        mae = float(diff[gm | nm].mean()) if u_cnt > 0 else 0.0

        status = "PASS" if iou >= 65.0 else ("WARN" if iou >= 42.0 else "FAIL")
        print(f"{key:<30} | {gc:<8} | {nc_cnt:<8} | {iou:6.2f}% | {mae:5.1f}  | {status}")

    print("------------------------------------------------------------------------")
    passed = (canvas_iou >= 70.0) and (render_time_ms <= 50.0)
    print(f"VERDICT: {'PASSED (Parity Confirmed)' if passed else 'FAILED'}")
    print("========================================================================")
    return passed

if __name__ == "__main__":
    ok = run_test()
    sys.exit(0 if ok else 1)
