"""Run a command while sampling GPU engines (typeperf), total CPU and nvidia-smi once per second.

Usage: python monitor.py OUT_PREFIX -- cmd args...   ->  OUT_PREFIX_mon.json
Engine utilisation is system-wide (all processes, the machine is otherwise idle) summed per engine type;
values are means over the active window with the first/last 10% of samples trimmed, plus the max.
"""
import collections
import csv
import json
import re
import subprocess
import sys
import threading
import time


def main() -> None:
    prefix = sys.argv[1]
    cmd = sys.argv[sys.argv.index("--") + 1:]
    tp = subprocess.Popen(
        ["typeperf", r"\GPU Engine(*)\Utilization Percentage", r"\Processor(_Total)\% Processor Time", "-si", "1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    smi = subprocess.Popen(
        ["nvidia-smi", "--query-gpu=utilization.gpu,utilization.encoder,utilization.decoder,memory.used,power.draw,clocks.sm",
         "--format=csv,noheader,nounits", "-lms", "1000"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    tp_lines: list = []
    smi_lines: list = []
    threading.Thread(target=lambda: [tp_lines.append(l) for l in tp.stdout], daemon=True).start()
    threading.Thread(target=lambda: [smi_lines.append(l) for l in smi.stdout], daemon=True).start()
    cpu_samples: list = []
    stop_cpu = threading.Event()

    def cpu_loop():
        import psutil
        psutil.cpu_percent(None)
        while not stop_cpu.is_set():
            time.sleep(1.0)
            cpu_samples.append(psutil.cpu_percent(None))

    threading.Thread(target=cpu_loop, daemon=True).start()
    time.sleep(3)
    t_start = time.time()
    rc = subprocess.call(cmd)
    t_end = time.time()
    time.sleep(1.5)
    stop_cpu.set()
    tp.terminate()
    smi.terminate()
    parsed = list(csv.reader([l for l in tp_lines if l.strip()]))
    out: dict = {"rc": rc, "wall_s": round(t_end - t_start, 1)}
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
        cpu = []
        for r in data:
            try:
                for et, cols in eng_cols.items():
                    series[et].append(sum(float(r[c]) for c in cols if c < len(r) and r[c].strip()))
                if cpu_col is not None:
                    cpu.append(float(r[cpu_col]))
            except ValueError:
                continue

        def act(vals):
            vals = vals[3:]
            k = max(1, len(vals) // 10)
            v = vals[k:-k] if len(vals) > 2 * k + 1 else vals
            return (round(sum(v) / len(v), 1), round(max(vals), 1)) if v else (None, None)

        out["samples"] = len(cpu)
        out["engine_mean_max"] = {et: act(v) for et, v in series.items()
                                  if et in ("3D", "Compute_0", "Copy", "VideoDecode", "VideoEncode", "VideoProcessing", "Cuda")}
        out["cpu_total_mean_max"] = act(cpu)
    if cpu_samples:
        c = cpu_samples[3:]
        k = max(1, len(c) // 10)
        v = c[k:-k] if len(c) > 2 * k + 1 else c
        out["cpu_total_mean_max"] = (round(sum(v) / len(v), 1), round(max(c), 1)) if v else (None, None)
    sm = [l.strip().split(", ") for l in smi_lines if l.strip()]
    sm = [[float(x) for x in r] for r in sm if len(r) == 6]
    if sm:
        names = ["gpu_util", "enc_util", "dec_util", "vram_mb", "power_w", "sm_clock"]
        cols = list(zip(*sm))
        out["smi_max"] = {n: round(max(c), 1) for n, c in zip(names, cols)}
        out["smi_mean_active"] = {n: round(sum(c[3:-1]) / max(1, len(c[3:-1])), 1) for n, c in zip(names, cols)}
    open(prefix + "_mon.json", "w").write(json.dumps(out, indent=2))
    print("[MON]", json.dumps(out), flush=True)
    sys.exit(rc)


main()
