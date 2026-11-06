"""Steady-state NVIDIA Native HUD render timing on the golden fixtures.

Usage: python tools/nvidia_hud_render_timing.py [N]
Renders N consecutive frames (HUD_ONLY, render + GPU->CPU readback) after a
warm-up and prints median / mean / p90 milliseconds. The readback is included
in every sample, so compare runs only against each other.
"""
from __future__ import annotations

import ctypes
import json
import statistics
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "tools"))

import src.ffmpeg.nvidia_config as nc  # noqa: E402
from nvidia_hud_parity_crops import FIXTURES, W, H  # noqa: E402
from src.ffmpeg.nvidia_native_exporter import (  # noqa: E402
    build_canonical_indicators, build_map_indicator_desc,
    preload_prepared_tiles_to_native, preload_map_overlay_to_native,
)


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    layout = json.loads((FIXTURES / "active_layout_snapshot.json").read_text(encoding="utf-8"))
    telem = json.loads((FIXTURES / "telemetry_snapshot_t120.json").read_text(encoding="utf-8"))
    charts = json.loads((FIXTURES / "chart_samples.json").read_text(encoding="utf-8"))
    route = json.loads((FIXTURES / "route_points.json").read_text(encoding="utf-8"))
    ranges = json.loads((FIXTURES / "auto_ranges.json").read_text(encoding="utf-8"))
    dll = nc.load_native_pipeline()
    h = dll.telem_nvenc_create()
    cfg = nc.TelemNvencConfig()
    cfg.width, cfg.height = W, H
    cfg.fps_num, cfg.fps_den = int(round(float(telem.get("fps", 29.97)) * 1000)), 1000
    cfg.ring_size, cfg.bit_depth = 4, 10
    dll.telem_nvenc_set_hud_rotation(h, 0)
    dll.telem_nvenc_configure(h, ctypes.byref(cfg))
    sb = (FIXTURES / "native_states.bin").read_bytes()
    cnt = len(sb) // ctypes.sizeof(nc.TelemFrameState)
    dll.telem_nvenc_set_telemetry(h, (nc.TelemFrameState * cnt).from_buffer_copy(sb), cnt)
    for a, b in (("fit_cadence_text", "cadence"), ("fit_heart_rate_text", "heart_rate")):
        charts.setdefault(b, charts.get(a, []))
        charts.setdefault(a, charts.get(b, []))
    for name, smp in charts.items():
        if smp:
            dll.telem_nvenc_set_chart_samples(h, name.encode(), (ctypes.c_float * len(smp))(*smp), len(smp))
    dll.telem_nvenc_set_map_route(h, (ctypes.c_double * len(route))(*[p[1] for p in route]),
                                  (ctypes.c_double * len(route))(*[p[2] for p in route]), len(route))
    inds = build_canonical_indicators(layout, ranges)
    md = build_map_indicator_desc(layout)
    if md:
        inds.append(md)
        preload_prepared_tiles_to_native(dll, h, md.style.map.zoom, "satellite")
        preload_map_overlay_to_native(dll, h, layout)
    dll.telem_nvenc_set_indicators(h, (nc.TelemIndicatorDesc * len(inds))(*inds), len(inds))
    size = W * H * 4
    buf = (ctypes.c_uint8 * size)()
    a, b, c = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
    f0 = int(telem.get("frame_idx", 3596))
    for i in range(5):
        dll.telem_nvenc_render_hud_frame_to_buffer(h, f0 + i, buf, size, ctypes.byref(a), ctypes.byref(b), ctypes.byref(c))
    times = []
    for i in range(n):
        t0 = time.perf_counter()
        dll.telem_nvenc_render_hud_frame_to_buffer(h, f0 + i, buf, size, ctypes.byref(a), ctypes.byref(b), ctypes.byref(c))
        times.append((time.perf_counter() - t0) * 1000.0)
    dll.telem_nvenc_destroy(h)
    times.sort()
    print(f"frames={n} median_ms={statistics.median(times):.2f} mean_ms={statistics.mean(times):.2f} "
          f"p90_ms={times[int(0.9 * (n - 1))]:.2f} min_ms={times[0]:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
