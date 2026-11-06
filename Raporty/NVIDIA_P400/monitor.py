"""SportCamHUD P400 active monitor: samples GPU engines (typeperf), nvidia-smi, CPU, VRAM, RAM,
tracks completed frames and warns/aborts on stagnation.
Uses only standard library (ctypes + subprocess) without external dependencies like psutil.
"""
from __future__ import annotations

import collections
import csv
import ctypes
from ctypes import wintypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def get_proc_memory_mb(pid: int) -> float | None:
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x0400 | 0x0010, False, pid)
        if not h:
            return None
        pmc = PROCESS_MEMORY_COUNTERS_EX()
        pmc.cb = ctypes.sizeof(pmc)
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), ctypes.sizeof(pmc))
        ctypes.windll.kernel32.CloseHandle(h)
        if ok:
            return round(pmc.WorkingSetSize / (1024 * 1024), 1)
    except Exception:
        pass
    return None


def main() -> None:
    if "--" not in sys.argv:
        print("Usage: python monitor.py OUT_PREFIX -- cmd args...", file=sys.stderr)
        sys.exit(1)

    prefix_idx = sys.argv.index("--")
    prefix = sys.argv[1]
    cmd = sys.argv[prefix_idx + 1:]

    out_prefix_path = Path(prefix)
    out_dir = out_prefix_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    mon_json_path = Path(str(out_prefix_path) + "_mon.json")

    # Start typeperf for GPU engines + CPU
    tp = subprocess.Popen(
        ["typeperf", r"\GPU Engine(*)\Utilization Percentage", r"\Processor(_Total)\% Processor Time", "-si", "1"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    # Start nvidia-smi query
    smi = subprocess.Popen(
        [
            "nvidia-smi",
            "--query-gpu=utilization.gpu,utilization.encoder,utilization.decoder,memory.used,power.draw,clocks.sm",
            "--format=csv,noheader,nounits",
            "-lms",
            "1000",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )

    tp_lines: list = []
    smi_lines: list = []
    threading.Thread(target=lambda: [tp_lines.append(l) for l in tp.stdout], daemon=True).start()
    threading.Thread(target=lambda: [smi_lines.append(l) for l in smi.stdout], daemon=True).start()

    time.sleep(2.0)  # settle probes

    t_start = time.time()
    t_start_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t_start))
    print(f"[MONITOR START] Time: {t_start_iso} | Command: {' '.join(cmd)}", flush=True)

    proc = subprocess.Popen(cmd)
    pid = proc.pid
    print(f"[MONITOR] Process spawned: PID={pid}", flush=True)

    samples = []
    last_frame_count = -1
    last_frame_advance_time = time.time()
    stagnation_detected = False
    progress_file = None

    # Try to identify progress file from cmd
    for i, a in enumerate(cmd):
        if a == "--name" and i + 1 < len(cmd):
            progress_file = out_dir / f"{cmd[i+1]}_progress.jsonl"
            break
    if not progress_file:
        progress_file = Path(str(out_prefix_path) + "_progress.jsonl")

    while proc.poll() is None:
        time.sleep(5.0)
        now = time.time()

        # Check process resources
        p_ram_mb = get_proc_memory_mb(pid)

        # Check last smi reading
        last_smi = smi_lines[-1].strip().split(", ") if smi_lines else []
        gpu_u = float(last_smi[0]) if len(last_smi) > 0 and last_smi[0].replace(".", "").isdigit() else None
        enc_u = float(last_smi[1]) if len(last_smi) > 1 and last_smi[1].replace(".", "").isdigit() else None
        dec_u = float(last_smi[2]) if len(last_smi) > 2 and last_smi[2].replace(".", "").isdigit() else None
        vram_mb = float(last_smi[3]) if len(last_smi) > 3 and last_smi[3].replace(".", "").isdigit() else None

        # Check frames in progress file
        current_frames = -1
        current_fps = -1.0
        if progress_file and progress_file.exists():
            try:
                lines = progress_file.read_text(encoding="utf-8").strip().splitlines()
                if lines:
                    last_obj = json.loads(lines[-1])
                    current_frames = last_obj.get("completed", -1)
                    current_fps = round(float(last_obj.get("fps", -1.0)), 1)
            except Exception:
                pass

        if current_frames > last_frame_count:
            last_frame_count = current_frames
            last_frame_advance_time = now
        elif current_frames >= 0 and (now - last_frame_advance_time > 90.0):
            print(f"[MONITOR STAGNATION WARNING] Frame count stuck at {current_frames} for >90s!", flush=True)
            stagnation_detected = True

        sample_info = {
            "elapsed_s": round(now - t_start, 1),
            "completed_frames": current_frames,
            "fps": current_fps,
            "proc_ram_mb": p_ram_mb,
            "gpu_pct": gpu_u,
            "enc_pct": enc_u,
            "dec_pct": dec_u,
            "vram_mb": vram_mb,
        }
        samples.append(sample_info)
        print(f"[ACTIVE TEST] PID={pid} t={sample_info['elapsed_s']}s frames={current_frames} "
              f"fps={current_fps} GPU={gpu_u}% ENC={enc_u}% DEC={dec_u}% VRAM={vram_mb}MB RAM={p_ram_mb}MB", flush=True)

    rc = proc.returncode
    t_end = time.time()
    t_end_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t_end))
    wall_duration = round(t_end - t_start, 2)
    print(f"[MONITOR END] Time: {t_end_iso} | Duration: {wall_duration}s | ExitCode: {rc}", flush=True)

    time.sleep(1.5)
    tp.terminate()
    smi.terminate()

    # Process typeperf
    parsed = list(csv.reader([l for l in tp_lines if l.strip()]))
    engine_stats = {}
    cpu_stats = (None, None)
    if len(parsed) > 2:
        hdr, data = parsed[0], parsed[1:]
        eng_cols = collections.defaultdict(list)
        cpu_col = None
        for i, h in enumerate(hdr):
            if "Processor" in h:
                cpu_col = i
            m = re.search(r"engtype_(\w+)", h)
            if m:
                eng_cols[m.group(1)].append(i)
        series = collections.defaultdict(list)
        cpu_vals = []
        for r in data:
            try:
                for et, cols in eng_cols.items():
                    series[et].append(sum(float(r[c]) for c in cols if c < len(r) and r[c].strip()))
                if cpu_col is not None:
                    cpu_vals.append(float(r[cpu_col]))
            except ValueError:
                continue

        def act(vals):
            vals = vals[3:]
            k = max(1, len(vals) // 10)
            v = vals[k:-k] if len(vals) > 2 * k + 1 else vals
            return (round(sum(v) / len(v), 1), round(max(vals), 1)) if v else (None, None)

        engine_stats = {
            et: act(v)
            for et, v in series.items()
            if et in ("3D", "Compute_0", "Copy", "VideoDecode", "VideoEncode", "VideoProcessing", "Cuda")
        }
        cpu_stats = act(cpu_vals)

    # Process nvidia-smi
    sm = [l.strip().split(", ") for l in smi_lines if l.strip()]
    sm = [[float(x) for x in r] for r in sm if len(r) == 6 and all(p.replace(".", "").isdigit() for p in r)]
    smi_max = {}
    smi_mean = {}
    if sm:
        names = ["gpu_util", "enc_util", "dec_util", "vram_mb", "power_w", "sm_clock"]
        cols = list(zip(*sm))
        smi_max = {n: round(max(c), 1) for n, c in zip(names, cols)}
        smi_mean = {n: round(sum(c[3:-1]) / max(1, len(c[3:-1])), 1) for n, c in zip(names, cols)}

    out_mon = {
        "pid": pid,
        "command": cmd,
        "start_time": t_start_iso,
        "end_time": t_end_iso,
        "wall_s": wall_duration,
        "exit_code": rc,
        "stagnation_detected": stagnation_detected,
        "cpu_total_mean_max": cpu_stats,
        "engine_mean_max": engine_stats,
        "smi_mean_active": smi_mean,
        "smi_max": smi_max,
        "samples_count": len(samples),
        "samples": samples,
    }
    mon_json_path.write_text(json.dumps(out_mon, indent=2), encoding="utf-8")
    print(f"[MONITOR SAVED] {mon_json_path}", flush=True)
    sys.exit(rc)


if __name__ == "__main__":
    main()
