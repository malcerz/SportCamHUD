"""P2.B diagnostic driver: the Generic D3D11 pipeline without the CPU HUD producer.

Drives ``GenericD3D11Process`` the way ``stream_overlay_to_ffmpeg`` does - same
``plan_generic_export`` (adapter/encoder probe, VBR rule, HLG signalling), same
live mux (audio copied from the source MP4 while the video is encoded), same
DLL - but feeds it from a fixed source instead of the Pillow workers, so the
diagnostic HUD modes run with no HUD rendering on the CPU at all:

    none           no HUD (no upload, no-HUD shader)
    static         one real HUD frame uploaded once, then reused
    static_upload  the same HUD frame re-uploaded whole every frame

The HUD frame is an RGBA dump of the export path (TELEM_CPU_DIAG_DUMP_DIR /
TELEM_CPU_DIAG_DUMP_FRAMES), in the output orientation and size.

Usage:
    python tools/generic_d3d11_hud_bench.py OUT_DIR --video V --mode MODE
        [--hud-rgba FILE] [--frames 300] [--resolution source|1080p] [--bitrate 40M]

Writes OUT_DIR/export.mp4, generic_stats.json, frames.csv and bench.json.
Encoder selection follows the environment (TELEM_GENERIC_ENCODER=amf_native).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from fractions import Fraction
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
FFMPEG = PROJECT_ROOT / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe"
FFPROBE = FFMPEG.with_name("ffprobe.exe")


def probe_source(video: str) -> dict:
    r = subprocess.run([str(FFPROBE), "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate:stream_side_data=rotation", "-of", "json", video],
                       capture_output=True, text=True, check=True)
    st = json.loads(r.stdout)["streams"][0]
    rot = next((int(sd["rotation"]) for sd in st.get("side_data_list", []) if "rotation" in sd), 0)
    return {"width": st["width"], "height": st["height"], "fps": float(Fraction(st["r_frame_rate"])),
            "container_rotation": (-rot) % 360}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--video", required=True)
    ap.add_argument("--mode", required=True, choices=("none", "static", "static_upload"))
    ap.add_argument("--hud-rgba", default="", help="RGBA HUD frame (output size) for the static modes")
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--resolution", default="source", choices=("source", "1080p"))
    ap.add_argument("--bitrate", default="40M")
    ap.add_argument("--timer-ms", type=int, default=1,
                    help="timeBeginPeriod for this process (the GUI's MainWindow sets 1 ms; 0 = leave default)")
    args = ap.parse_args()
    if args.timer_ms > 0:
        # Same process timer resolution as the GUI export path (P2.B finding:
        # AMF QueryOutput waits are quantised by it).
        import ctypes
        ctypes.WinDLL("winmm").timeBeginPeriod(args.timer_ms)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = (args.out_dir / "export.mp4").resolve()
    if out_mp4.exists():
        raise SystemExit(f"{out_mp4} exists; use a fresh OUT_DIR")
    os.environ["TELEM_GENERIC_HUD_MODE"] = args.mode
    os.environ.setdefault("TELEM_GENERIC_STATS_JSON", str((args.out_dir / "generic_stats.json").resolve()))
    os.environ.setdefault("TELEM_GENERIC_FRAME_CSV", str((args.out_dir / "frames.csv").resolve()))

    from src.ffmpeg.generic_d3d11_exporter import GenericD3D11Process, plan_generic_export

    src = probe_source(args.video)
    out_w, out_h = (src["width"], src["height"]) if args.resolution == "source" else (1920, 1080)
    hud = bytearray(1)
    if args.mode != "none":
        if not args.hud_rgba:
            raise SystemExit(f"--hud-rgba is required for mode {args.mode}")
        hud = bytearray(Path(args.hud_rgba).read_bytes())
        if len(hud) != out_w * out_h * 4:
            raise SystemExit(f"{args.hud_rgba}: {len(hud)} bytes, expected {out_w}x{out_h} RGBA")
    rot = src["container_rotation"]
    print(f"[HUD BENCH] timer_resolution_request={args.timer_ms or 'default'} ms", flush=True)
    print(f"[HUD BENCH] mode={args.mode} source={src} output={out_w}x{out_h} frames={args.frames} "
          f"hud={args.hud_rgba or '-'} (no CPU HUD rendering)", flush=True)

    t0 = time.perf_counter()
    plan = plan_generic_export(str(FFMPEG), [args.video], None, {}, out_w, out_h, src["fps"], args.bitrate, rot, rot)
    t_plan = time.perf_counter()
    duration_s = args.frames * plan.fps_den / plan.fps_num
    proc = GenericD3D11Process(plan, str(FFMPEG), str(out_mp4), duration_s, args.frames, out_w, out_h)
    t_open = time.perf_counter()
    mux_lines: list[str] = []  # drain -progress output like the export loop does
    drain = threading.Thread(target=lambda: mux_lines.extend(proc.stdout), daemon=True)
    drain.start()
    frames = 0
    for _ in range(args.frames):
        proc.stdin.buffer.write(hud)
        frames += 1
        if proc._eof:
            break
    t_fed = time.perf_counter()
    proc.stdin.close()
    rc = proc.wait(120)
    drain.join(10)
    mux_out = "".join(mux_lines)
    t_end = time.perf_counter()
    result = {
        "mode": args.mode, "frames_fed": frames, "frames_encoded": proc.stats.get("frames_encoded"),
        "returncode": rc, "plan_s": round(t_plan - t0, 3), "open_s": round(t_open - t_plan, 3),
        "feed_s": round(t_fed - t_open, 3), "finish_s": round(t_end - t_fed, 3), "total_s": round(t_end - t0, 3),
        "wall_fps_feed": round(frames / (t_fed - t_open), 3) if t_fed > t_open else None,
        "wall_fps_total": round(frames / (t_end - t0), 3),
        "hud_rgba": args.hud_rgba, "resolution": args.resolution, "out": [out_w, out_h],
        "plan": {k: v for k, v in plan.__dict__.items() if k != "selection"},
        "mux_tail": mux_out[-800:] if mux_out else "",
    }
    (args.out_dir / "bench.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(f"[HUD BENCH] done {json.dumps({k: v for k, v in result.items() if k not in ('plan', 'mux_tail')})}",
          flush=True)
    return 0 if rc == 0 and out_mp4.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
