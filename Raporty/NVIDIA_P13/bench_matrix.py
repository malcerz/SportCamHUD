"""Interleaved A/B matrix: CUDA vs D3D11 (existing p400 DLL = 'before') vs D3D11 (new modern DLL = 'after').

Every cell is a real GUI Render-button export (bench.py) wrapped by monitor.py (GPU engines / CPU / VRAM).
Order is interleaved per repetition: for rep in 1..N: for bitrate: for config.

Usage: python bench_matrix.py OUT_DIR --new-dll PATH --frames 900 --start 3000 --reps 3 --bitrates 40M,5M
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ap = argparse.ArgumentParser()
ap.add_argument("out_dir", type=Path)
ap.add_argument("--new-dll", required=True)
ap.add_argument("--old-dll", default=str(ROOT / "runtime/nvidia/bin/telem_nvenc_p400.dll"))
ap.add_argument("--frames", type=int, default=900)
ap.add_argument("--start", type=int, default=3000)
ap.add_argument("--reps", type=int, default=3)
ap.add_argument("--bitrates", default="40M,5M")
ap.add_argument("--configs", default="cuda,d3d11_old,d3d11_new")
ap.add_argument("--rotation", default="auto")
args = ap.parse_args()
args.out_dir.mkdir(parents=True, exist_ok=True)

CFG = {
    "cuda": ("cuda", None),
    "d3d11_old": ("native_d3d11", args.old_dll),
    "d3d11_new": ("native_d3d11", args.new_dll),
}
rows = []
for rep in range(1, args.reps + 1):
    for br in args.bitrates.split(","):
        for cfg in args.configs.split(","):
            backend, dll = CFG[cfg]
            name = f"{cfg}_{br}_s{args.start}_r{rep}"
            run_dir = args.out_dir / name
            run_dir.mkdir(exist_ok=True)
            env = dict(os.environ)
            env.pop("TELEM_NVENC_DLL_OVERRIDE", None)
            if dll:
                env["TELEM_NVENC_DLL_OVERRIDE"] = dll
            cmd = [sys.executable, str(ROOT / "Raporty/NVIDIA_P13/monitor.py"), str(run_dir / "run"), "--",
                   sys.executable, str(ROOT / "Raporty/NVIDIA_P13/bench.py"), str(run_dir), "--backend", backend,
                   "--frames", str(args.frames), "--start", str(args.start), "--bitrate", br, "--rotation", args.rotation,
                   "--name", "out"]
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
            (run_dir / "stdout.log").write_text(r.stdout, encoding="utf-8", errors="replace")
            row = {"cfg": cfg, "bitrate": br, "rep": rep, "start": args.start, "frames": args.frames, "rc": r.returncode}
            for line in r.stdout.splitlines():
                if "[BENCH RESULT]" in line:
                    row.update(json.loads(line.split("[BENCH RESULT] ")[1]))
                if "[NVIDIA PIPELINE STATS]" in line:
                    row["native_stats"] = line.split("[NVIDIA PIPELINE STATS] ")[1].strip()
                if line.startswith("PIPELINE_FPS"):
                    row["cuda_pipeline_fps"] = line.split(":")[1].strip()
                if "[NVIDIA COMPRESSION]" in line:
                    row["compression"] = line.split("[NVIDIA COMPRESSION] ")[1].strip()
            mon = run_dir / "run_mon.json"
            if mon.exists():
                row["mon"] = json.loads(mon.read_text())
            out_mp4 = run_dir / "out.mp4"
            if out_mp4.exists():
                row["size_bytes"] = out_mp4.stat().st_size
                dur = args.frames * 1001 / 30000.0
                row["actual_bitrate_mbps"] = round(out_mp4.stat().st_size * 8 / dur / 1e6, 2)  # incl. audio (~0.25 Mb/s)
            rows.append(row)
            print(json.dumps({k: row.get(k) for k in ("cfg", "bitrate", "rep", "steady_fps", "t_total_s", "actual_bitrate_mbps")}), flush=True)
            (args.out_dir / "matrix.json").write_text(json.dumps(rows, indent=2))
