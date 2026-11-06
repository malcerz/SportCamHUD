"""NVIDIA Native vs CPU/Intel reference HUD crop harness.

Renders the NVIDIA Native HUD (HUD_ONLY, no encode) from the frozen
tests/golden_hud fixtures and writes side-by-side crops against the
CPU/Python golden frame (the same renderer the Intel path uses for HUD art).

Usage:
    python tools/nvidia_hud_parity_crops.py OUT_DIR [--golden PATH]

Each crop is composited over a mid-grey photo-like background so that
shadows / outlines are visible, then saved as REF | NVIDIA | |diff| at 100%
plus a 2x zoom variant.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import src.ffmpeg.nvidia_config as nc  # noqa: E402
from src.ffmpeg.nvidia_native_exporter import (  # noqa: E402
    build_canonical_indicators,
    build_map_indicator_desc,
    preload_prepared_tiles_to_native,
    preload_map_overlay_to_native,
    upload_ref_text_icons,
)

FIXTURES = PROJECT_ROOT / "tests" / "golden_hud" / "fixtures"
W, H = 3840, 2160

# (name, x1, y1, x2, y2) in 4K canvas pixels, derived from the v10 fixture layout.
REGIONS = [
    ("top_right", 3200, 0, 3840, 420),
    ("compass", 3410, 480, 3770, 860),
    ("lean", 3480, 1010, 3780, 1260),
    ("map", 0, 280, 700, 920),
    ("speedometer", 1580, 1680, 2260, 2160),
    ("bar_left", 0, 1380, 340, 2160),
    ("bar_right", 3500, 1380, 3840, 2160),
    ("chart_left", 280, 1700, 1300, 2160),
    ("chart_right", 2540, 1700, 3560, 2160),
    ("top_distance", 760, 0, 3080, 330),
    ("left_texts", 0, 940, 360, 1200),
    ("top_left_time", 0, 0, 760, 280),
]


def render_nvidia(layout_path: Path | None = None) -> tuple[np.ndarray, float]:
    layout = json.loads((layout_path or FIXTURES / "active_layout_snapshot.json").read_text(encoding="utf-8"))
    telem = json.loads((FIXTURES / "telemetry_snapshot_t120.json").read_text(encoding="utf-8"))
    charts = json.loads((FIXTURES / "chart_samples.json").read_text(encoding="utf-8"))
    route = json.loads((FIXTURES / "route_points.json").read_text(encoding="utf-8"))
    ranges = json.loads((FIXTURES / "auto_ranges.json").read_text(encoding="utf-8"))

    dll = nc.load_native_pipeline()
    handle = dll.telem_nvenc_create()
    assert handle, "telem_nvenc_create failed"
    fps = float(telem.get("fps", 29.97))
    f_idx = int(telem.get("frame_idx", 3596))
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
    # Warm-up render (font / brush caches), then timed render.
    dll.telem_nvenc_render_hud_frame_to_buffer(handle, f_idx, buf, size, ctypes.byref(ow), ctypes.byref(oh), ctypes.byref(op))
    t0 = time.perf_counter()
    ok = dll.telem_nvenc_render_hud_frame_to_buffer(handle, f_idx, buf, size, ctypes.byref(ow), ctypes.byref(oh), ctypes.byref(op))
    ms = (time.perf_counter() - t0) * 1000.0
    dll.telem_nvenc_destroy(handle)
    assert ok, "telem_nvenc_render_hud_frame_to_buffer failed"
    bgra = np.frombuffer(buf, dtype=np.uint8).reshape((H, W, 4)).copy()
    # The D2D target is premultiplied (the GUI preview reads it as ARGB32_Premultiplied);
    # convert to straight alpha so it matches the PIL golden frame.
    a = bgra[:, :, 3:4].astype(np.float32)
    rgb = np.where(a > 0, bgra[:, :, :3].astype(np.float32) * 255.0 / np.maximum(a, 1.0), 0.0)
    bgra[:, :, :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    return bgra, ms


def _background(h: int, w: int) -> np.ndarray:
    # Mid-grey with a soft vertical gradient: shows both dark shadows and white strokes.
    g = np.linspace(150, 90, h, dtype=np.float32)[:, None, None]
    return np.repeat(np.repeat(g, w, axis=1), 3, axis=2)


def composite(bgra: np.ndarray) -> np.ndarray:
    """Straight-alpha BGRA over the reference background (PIL output is straight alpha)."""
    a = bgra[:, :, 3:4].astype(np.float32) / 255.0
    bg = _background(bgra.shape[0], bgra.shape[1])
    out = bgra[:, :, :3].astype(np.float32) * a + bg * (1.0 - a)
    return np.clip(out, 0, 255).astype(np.uint8)


def label(img: np.ndarray, text: str) -> np.ndarray:
    pad = np.full((28, img.shape[1], 3), 30, np.uint8)
    cv2.putText(pad, text, (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    return np.vstack([pad, img])


def write_crops(ref_bgra: np.ndarray, nv_bgra: np.ndarray, out_dir: Path, tag: str = "") -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_c, nv_c = composite(ref_bgra), composite(nv_bgra)
    cv2.imwrite(str(out_dir / f"full_ref{tag}.png"), ref_c)
    cv2.imwrite(str(out_dir / f"full_nvidia{tag}.png"), nv_c)
    stats = []
    for name, x1, y1, x2, y2 in REGIONS:
        r, n = ref_c[y1:y2, x1:x2], nv_c[y1:y2, x1:x2]
        d = np.abs(r.astype(np.int16) - n.astype(np.int16)).max(axis=2).astype(np.uint8)
        d_vis = cv2.applyColorMap(np.clip(d.astype(np.int16) * 2, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
        sep = np.full((y2 - y1, 4, 3), 255, np.uint8)
        row = np.hstack([label(r, "REF CPU/Intel"), label(sep, ""), label(n, "NVIDIA"), label(sep, ""), label(d_vis, "|diff|")])
        cv2.imwrite(str(out_dir / f"crop_{name}{tag}.png"), row)
        z = cv2.resize(np.hstack([r, sep, n]), None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
        cv2.imwrite(str(out_dir / f"crop_{name}{tag}_x2.png"), z)
        ra, na = ref_bgra[y1:y2, x1:x2, 3] > 10, nv_bgra[y1:y2, x1:x2, 3] > 10
        u = int((ra | na).sum())
        stats.append({
            "region": name,
            "iou": round(100.0 * int((ra & na).sum()) / u, 2) if u else 100.0,
            "mae_rgb_composited": round(float(d.mean()), 2),
            "ref_alpha_sum": int(ref_bgra[y1:y2, x1:x2, 3].astype(np.int64).sum() // 255),
            "nv_alpha_sum": int(nv_bgra[y1:y2, x1:x2, 3].astype(np.int64).sum() // 255),
        })
    return stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--golden", type=Path, default=FIXTURES / "golden_hud_rgba.png")
    ap.add_argument("--tag", default="")
    ap.add_argument("--legacy-desc-abi", action="store_true",
                    help="A/B only: feed a pre-2026-10-29 DLL (first 800 bytes of each descriptor)")
    args = ap.parse_args()
    if args.legacy_desc_abi:
        orig_load = nc.load_native_pipeline

        def load_legacy(*a, **kw):
            dll = orig_load(*a, **kw)
            orig_set = dll.telem_nvenc_set_indicators

            def set_indicators(handle, arr, count):
                stride = ctypes.sizeof(nc.TelemIndicatorDesc)
                raw = ctypes.string_at(ctypes.addressof(arr), stride * count)
                packed = b"".join(raw[i * stride:i * stride + 800] for i in range(count))
                buf = ctypes.create_string_buffer(packed, len(packed))
                return orig_set(handle, ctypes.cast(buf, ctypes.POINTER(nc.TelemIndicatorDesc)), count)

            dll.telem_nvenc_set_indicators = set_indicators
            return dll

        nc.load_native_pipeline = load_legacy
    ref = cv2.imread(str(args.golden), cv2.IMREAD_UNCHANGED)
    assert ref is not None and ref.shape == (H, W, 4), f"bad golden {args.golden}"
    nv, ms = render_nvidia()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(args.out_dir / f"nvidia_hud_rgba{args.tag}.png"), nv)
    stats = write_crops(ref, nv, args.out_dir, args.tag)
    print(f"render_ms={ms:.2f}")
    for s in stats:
        print(f"{s['region']:<14} IoU={s['iou']:6.2f}%  MAE={s['mae_rgb_composited']:6.2f}  alphaRef={s['ref_alpha_sum']:>7} alphaNV={s['nv_alpha_sum']:>7}")
    (args.out_dir / f"stats{args.tag}.json").write_text(json.dumps({"render_ms": ms, "regions": stats}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
