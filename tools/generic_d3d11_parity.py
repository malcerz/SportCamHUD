"""Pre-encode pixel parity: Generic D3D11 compositor vs the CPU reference.

The CPU reference path composites with FFmpeg ``overlay=0:0:format=yuv420p10``
(RGBA HUD onto the 10-bit base).  This tool feeds the SAME dumped HUD frame to

* the reference: FFmpeg decode of source frame N + that overlay, and
* the DLL: sc_h_generic_debug_composite_still (D3D11VA decode of frame N + shader),

and reports max_diff / MAE / different_pixels for Y, U and V, overall, inside
the HUD (alpha > 0 in the block) and outside it (must be bit-exact: the base
video passes through unchanged).

Usage:
    python tools/generic_d3d11_parity.py --video V --hud-dir DIR --frames 0,30
        [--width 3840 --height 2160] [--adapter 0] [--out JSON]
HUD frames are DIR/export_hud_f{N}.rgba (SC_H_CPU_DIAG_DUMP_DIR /
SC_H_CPU_DIAG_DUMP_FRAMES of the export path).
"""
from __future__ import annotations

import argparse
import ctypes
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FFMPEG = str(ROOT / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe")


def reference(video: str, frame: int, hud_path: Path, w: int, h: int, full_range: bool,
              scaled: bool = False) -> np.ndarray:
    rng = "pc" if full_range else "tv"
    # A non-source output size is scaled like the CPU path's base filter (lanczos).
    scale = f",scale={w}:{h}:flags=lanczos" if scaled else ""
    cmd = [FFMPEG, "-v", "error", "-noautorotate", "-i", video,
           "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-i", str(hud_path),
           "-filter_complex",
           f"[0:v]select=eq(n\\,{frame}),setpts=PTS-STARTPTS,format=yuv420p10le{scale}[base];"
           f"[base][1:v]overlay=0:0:shortest=1:format=yuv420p10[v]",
           "-map", "[v]", "-frames:v", "1", "-color_range", rng, "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-"]
    out = subprocess.run(cmd, capture_output=True)
    if out.returncode:
        raise RuntimeError(out.stderr.decode(errors="replace"))
    return np.frombuffer(out.stdout, np.uint16).copy()


def generic(lib, tg, video: str, frame: int, hud: bytes, w: int, h: int, adapter: int, full_range: bool) -> np.ndarray:
    cfg = tg.ScHGenericPipelineConfig()
    cfg.struct_size = ctypes.sizeof(tg.ScHGenericPipelineConfig)
    cfg.abi_version = tg.ABI_VERSION
    cfg.adapter_index = adapter
    vb, eb = video.encode(), b"none"  # composite-only pipeline, no encoder
    cfg.input_path, cfg.encoder_name = vb, eb
    cfg.out_width, cfg.out_height, cfg.hud_width, cfg.hud_height = w, h, w, h
    cfg.main10, cfg.full_range = 1, int(full_range)
    cfg.target_kbps, cfg.max_kbps, cfg.buffer_kbits = 40000, 50000, 80000
    cfg.gop, cfg.fps_num, cfg.fps_den, cfg.allow_hw_decode = 60, 30000, 1001, 1
    out = (ctypes.c_uint8 * (w * h * 3))()
    hud_buf = (ctypes.c_uint8 * len(hud)).from_buffer_copy(hud)
    rc = lib.sc_h_generic_debug_composite_still(ctypes.byref(cfg), frame, hud_buf, w * 4, out, len(out))
    if rc != 0:
        raise RuntimeError(f"sc_h_generic_debug_composite_still rc={rc}: {tg.last_error(lib)}")
    p010 = np.frombuffer(out, np.uint16) >> 6
    y = p010[:w * h]
    uv = p010[w * h:].reshape(h // 2, w // 2, 2)
    return np.concatenate([y, uv[..., 0].ravel(), uv[..., 1].ravel()])


def metrics(a: np.ndarray, b: np.ndarray, mask: np.ndarray | None = None) -> dict:
    d = np.abs(a.astype(np.int32) - b.astype(np.int32))
    if mask is not None:
        d = d[mask]
    if d.size == 0:
        return {"samples": 0}
    return {"samples": int(d.size), "max_diff": int(d.max()), "mae": round(float(d.mean()), 5),
            "different_pixels": int((d > 0).sum()), "different_pct": round(100.0 * float((d > 0).mean()), 4),
            "diff_gt1": int((d > 1).sum())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--hud-dir", required=True, type=Path)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--width", type=int, default=3840)
    ap.add_argument("--height", type=int, default=2160)
    ap.add_argument("--adapter", type=int, default=0)
    ap.add_argument("--full-range", type=int, default=1)
    ap.add_argument("--scaled", action="store_true", help="output size differs from the source size")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    from src.ffmpeg import generic_d3d11 as tg
    lib = tg.load_generic_dll()
    w, h = args.width, args.height
    results = []
    for f in [int(x) for x in args.frames.split(",")]:
        hud_path = args.hud_dir / f"export_hud_f{f}.rgba"
        hud = hud_path.read_bytes()
        ref = reference(args.video, f, hud_path, w, h, bool(args.full_range), args.scaled)
        gen = generic(lib, tg, args.video, f, hud, w, h, args.adapter, bool(args.full_range))
        alpha = np.frombuffer(hud, np.uint8).reshape(h, w, 4)[..., 3]
        hud_y = alpha > 0
        blk = (alpha[0::2, 0::2] | alpha[0::2, 1::2] | alpha[1::2, 0::2] | alpha[1::2, 1::2]) > 0
        planes = {"Y": (slice(0, w * h), hud_y.ravel()),
                  "U": (slice(w * h, w * h + w * h // 4), blk.ravel()),
                  "V": (slice(w * h + w * h // 4, w * h * 3 // 2), blk.ravel())}
        row = {"frame": f, "hud_pixels": int(hud_y.sum()), "planes": {}}
        for name, (sl, m) in planes.items():
            a, b = ref[sl], gen[sl]
            row["planes"][name] = {"all": metrics(a, b), "hud": metrics(a, b, m), "outside_hud": metrics(a, b, ~m)}
        results.append(row)
        print(json.dumps(row), flush=True)
    if args.out:
        args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
