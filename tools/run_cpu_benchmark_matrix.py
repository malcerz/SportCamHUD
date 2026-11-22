"""Controlled CPU benchmark matrix for SportCamHUD-generic.
Evaluates 3 decoder thread policies (threads=2, dynamic/8, threads=0/auto)
across 2 x265 presets (fast/ultrafast vs balanced/faster).
Executes 3 runs per configuration and reports medians.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(str(ROOT))

VIDEO_SRC = Path("D:/GoPro/TEST/GX010305.MP4")
FIT_SRC = Path("D:/GoPro/TEST/Poranna_jazda_na_rowerze.fit")
OUT_DIR = ROOT / "scratch/cpu_benchmarks"
OUT_DIR.mkdir(parents=True, exist_ok=True)

CUTS_JSON = "[[5.0, 1395.0]]"  # 354 frames (23+ min cut out)


class CpuSampler(threading.Thread):
    def __init__(self, interval: float = 0.25):
        super().__init__(daemon=True)
        self.interval = interval
        self._stop_event = threading.Event()
        self.samples: list[float] = []

    def run(self):
        # prime psutil
        psutil.cpu_percent(interval=None)
        while not self._stop_event.is_set():
            val = psutil.cpu_percent(interval=self.interval)
            self.samples.append(val)

    def stop(self) -> tuple[float, float]:
        self._stop_event.set()
        self.join(timeout=2.0)
        if not self.samples:
            return 0.0, 0.0
        return round(sum(self.samples) / len(self.samples), 1), round(max(self.samples), 1)


def run_single_probe(threads_env: str | None, profile: str, run_idx: int) -> dict:
    env = os.environ.copy()
    if threads_env is not None:
        env["TELEM_CPU_DECODER_THREADS"] = threads_env
    else:
        env.pop("TELEM_CPU_DECODER_THREADS", None)

    tag = f"th_{threads_env if threads_env is not None else 'dynamic'}_{profile}_run{run_idx}"
    out_mp4 = OUT_DIR / f"{tag}.mp4"
    out_json = OUT_DIR / f"{tag}.json"

    cmd = [
        sys.executable,
        str(ROOT / "tools/cpu_long_cut_gui_probe.py"),
        "direct",
        "cpu",
        str(out_mp4),
        str(out_json),
        CUTS_JSON,
        str(VIDEO_SRC),
        "--fit",
        str(FIT_SRC),
        "--profile",
        profile,
        "--resolution",
        "480p",
        "--bitrate",
        "5M",
    ]

    sampler = CpuSampler(interval=0.25)
    sampler.start()
    t0 = time.monotonic()
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    wall_s = time.monotonic() - t0
    cpu_avg, cpu_max = sampler.stop()

    res = {}
    if out_json.exists():
        try:
            res = json.loads(out_json.read_text(encoding="utf-8"))
        except Exception:
            pass

    # Extract HUD summary, SHM wait, benchmark counters from probe stdout
    stdout = proc.stdout
    ffmpeg_write_avg = None
    ffmpeg_write_p95 = None
    for line in stdout.splitlines():
        if "ffmpeg_write" in line and "avg=" in line:
            parts = line.split("|")
            for p in parts:
                if "avg=" in p:
                    try:
                        ffmpeg_write_avg = float(p.split("avg=")[1].replace("ms", "").strip())
                    except Exception:
                        pass
                if "p95=" in p:
                    try:
                        ffmpeg_write_p95 = float(p.split("p95=")[1].replace("ms", "").strip())
                    except Exception:
                        pass

    res["run_wall_s"] = round(wall_s, 2)
    res["cpu_avg_pct"] = cpu_avg
    res["cpu_max_pct"] = cpu_max
    res["ffmpeg_write_avg_ms"] = ffmpeg_write_avg
    res["ffmpeg_write_p95_ms"] = ffmpeg_write_p95
    res["returncode"] = proc.returncode
    return res


def main():
    configurations = [
        # (threads_env, profile_name)
        ("2", "fast"),
        (None, "fast"),       # dynamic (8)
        ("0", "fast"),        # auto
        ("2", "balanced"),
        (None, "balanced"),   # dynamic (8)
        ("0", "balanced"),    # auto
    ]

    results = {}
    print("=== STARTING CPU BENCHMARK MATRIX (3 runs each) ===", flush=True)

    for threads_env, profile in configurations:
        cfg_name = f"threads_{threads_env or 'dynamic'}_{profile}"
        cfg_runs = []
        print(f"\n--- Testing {cfg_name} ---", flush=True)
        for r in range(1, 4):
            print(f"Run {r}/3...", end=" ", flush=True)
            data = run_single_probe(threads_env, profile, r)
            wall = data.get("export_wall_s", data.get("run_wall_s", 0))
            fps = round(354 / max(0.1, wall), 2)
            cpu_avg = data.get("cpu_avg_pct", 0)
            cpu_max = data.get("cpu_max_pct", 0)
            print(f"wall={wall}s, fps={fps}, cpu_avg={cpu_avg}%, cpu_max={cpu_max}%, rc={data.get('returncode')}", flush=True)
            cfg_runs.append({
                "run": r,
                "wall_s": wall,
                "fps": fps,
                "cpu_avg_pct": cpu_avg,
                "cpu_max_pct": cpu_max,
                "ffmpeg_write_avg_ms": data.get("ffmpeg_write_avg_ms"),
                "ffmpeg_write_p95_ms": data.get("ffmpeg_write_p95_ms"),
            })

        walls = sorted(x["wall_s"] for x in cfg_runs)
        fps_list = sorted(x["fps"] for x in cfg_runs)
        cpus = sorted(x["cpu_avg_pct"] for x in cfg_runs)
        cpu_maxs = sorted(x["cpu_max_pct"] for x in cfg_runs)
        writes = sorted([x["ffmpeg_write_avg_ms"] for x in cfg_runs if x["ffmpeg_write_avg_ms"] is not None] or [0])
        
        median_wall = walls[1]
        median_fps = fps_list[1]
        median_cpu = cpus[1]
        median_max_cpu = cpu_maxs[1]
        median_write = writes[len(writes)//2] if writes else None

        results[cfg_name] = {
            "threads": threads_env or "dynamic(8)",
            "profile": profile,
            "x265_preset": "ultrafast" if profile == "fast" else "faster",
            "runs": cfg_runs,
            "median_wall_s": median_wall,
            "median_fps": median_fps,
            "median_cpu_avg_pct": median_cpu,
            "median_cpu_max_pct": median_max_cpu,
            "median_ffmpeg_write_avg_ms": median_write,
        }
        print(f"-> MEDIAN: wall={median_wall}s, fps={median_fps}, cpu_avg={median_cpu}%, cpu_max={median_max_cpu}%", flush=True)

    summary_file = OUT_DIR / "cpu_matrix_summary.json"
    summary_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved summary to {summary_file}")


if __name__ == "__main__":
    main()

