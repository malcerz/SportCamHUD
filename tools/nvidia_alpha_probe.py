"""NVIDIA Native alpha composite probe (P10.54J): pre-NVENC pixels of the production VideoProcessor path.

Draws white and red patches with alpha 0/25/50/75/100% through the production D2D HUD target, composites
them over a constant background with the real VideoProcessorBlt and reads the output surface back before
NVENC (DLL export ``telem_nvenc_debug_alpha_probe``, P10.54J+). Each patch is evaluated against ideal
straight-alpha blending, linear in the output code values:  Y_ideal(a) = Y_bg + a * (Y_100 - Y_bg).

usage: nvidia_alpha_probe.py OUT_JSON [--dll PATH] [--bit-depth 10|8] [--bg-y10 N]
Runs the composite with unpremultiply=0 (legacy premultiplied input) and =1 (P10.54J fix).
"""
from __future__ import annotations

import argparse
import ctypes
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ALPHAS = (0.0, 0.25, 0.5, 0.75, 1.0)


def run(dll, bit_depth: int, bg_y10: int, unpremultiply: int) -> dict:
    from src.ffmpeg.nvidia_config import TelemEncoderConfig, TelemNvencConfig, query_native_adapter
    handle = dll.telem_nvenc_create()
    if not handle:
        raise RuntimeError("telem_nvenc_create failed")
    try:
        enc = TelemEncoderConfig(codec=0, quality_mode=0, bit_depth=bit_depth, bitrate_bps=40_000_000,
                                 max_bitrate_bps=50_000_000, vbv_size_bits=40_000_000, gop_length=250, b_frames=0,
                                 multipass=0, enable_lookahead=0, lookahead_depth=0, enable_aq=0, aq_strength=0,
                                 enable_temporal_aq=0, enable_compression_analysis=0, compression_csv_path="")
        cfg = TelemNvencConfig(width=3840, height=2160, fps_num=30000, fps_den=1001, ring_size=4, bit_depth=bit_depth,
                               preset_p1_to_p7=1, tuning_info=1, async_nvenc=0, enable_debug_layer=0,
                               encoder_config=enc)
        if not dll.telem_nvenc_configure(handle, ctypes.byref(cfg)):
            raise RuntimeError("telem_nvenc_configure failed")
        n = len(ALPHAS)
        out = (ctypes.c_float * (3 + n * 22))()
        alphas = (ctypes.c_float * n)(*ALPHAS)
        if not dll.telem_nvenc_debug_alpha_probe(handle, alphas, n, bg_y10, unpremultiply, out):
            raise RuntimeError("telem_nvenc_debug_alpha_probe failed")
        vals = list(out)
        adapter = query_native_adapter(dll, handle)
    finally:
        dll.telem_nvenc_destroy(handle)
    bg = vals[0:3]
    patches = []
    o = 3
    for a in ALPHAS:
        for row in ("white", "red"):
            pre, vp_in, yuv = vals[o:o + 4], vals[o + 4:o + 8], vals[o + 8:o + 11]
            o += 11
            patches.append({"alpha": a, "row": row, "hud_premultiplied_bgra": pre, "hud_vp_input_bgra": vp_in,
                            "out_yuv": yuv})
    full = {row: next(p for p in patches if p["row"] == row and p["alpha"] == 1.0)["out_yuv"] for row in ("white", "red")}
    for p in patches:
        ideal = [bg[c] + p["alpha"] * (full[p["row"]][c] - bg[c]) for c in range(3)]
        p["ideal_yuv"] = [round(v, 2) for v in ideal]
        p["err_yuv"] = [round(p["out_yuv"][c] - ideal[c], 2) for c in range(3)]
    return {"bit_depth": bit_depth, "unpremultiply": unpremultiply, "bg_yuv": bg, "adapter": adapter,
            "max_abs_err_y": max(abs(p["err_yuv"][0]) for p in patches),
            "max_abs_err_uv": max(max(abs(p["err_yuv"][1]), abs(p["err_yuv"][2])) for p in patches),
            "patches": patches}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_json", type=Path)
    ap.add_argument("--dll", type=Path, default=None)
    ap.add_argument("--bit-depth", type=int, choices=(8, 10), action="append")
    ap.add_argument("--bg-y10", type=int, default=400)
    args = ap.parse_args()
    from src.ffmpeg.nvidia_config import load_native_pipeline
    dll = load_native_pipeline(args.dll) if args.dll else load_native_pipeline()
    if not hasattr(dll, "telem_nvenc_debug_alpha_probe"):
        raise SystemExit("DLL has no telem_nvenc_debug_alpha_probe (pre-P10.54J build)")
    results = [run(dll, bd, args.bg_y10, up) for bd in (args.bit_depth or [10, 8]) for up in (0, 1)]
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    for r in results:
        print(f"[ALPHA PROBE] bit_depth={r['bit_depth']} unpremultiply={r['unpremultiply']} "
              f"bg={r['bg_yuv']} max|errY|={r['max_abs_err_y']:.2f} max|errUV|={r['max_abs_err_uv']:.2f}", flush=True)
        for p in r["patches"]:
            print(f"   a={p['alpha']:.2f} {p['row']:5s} pre={p['hud_premultiplied_bgra']} vp_in={p['hud_vp_input_bgra']} "
                  f"out={p['out_yuv']} ideal={p['ideal_yuv']} err={p['err_yuv']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
