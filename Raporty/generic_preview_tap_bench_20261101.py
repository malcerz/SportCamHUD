"""Generic D3D11 preview-tap benchmark matrix (RTX 5070 Ti), run through the canonical harness.

Every run is ``tools/generic_d3d11_real_export.py`` (real GUI export path) with identical
video/FIT/layout/encoder parameters; only the preview mode / worker count / DLL build differ.
Configurations are interleaved per repetition so thermal/clock drift hits all of them alike.
Alongside each run it samples system CPU, the CPU time of the harness process tree and
``nvidia-smi dmon`` (SM/enc utilisation) during the encode window.

Usage: python Raporty/generic_preview_tap_bench_20261101.py OUT_ROOT --video V.MP4 --fit F.fit [--reps 3]
       [--frames 1800] [--only a,b]
Environment: TAP_DLL (candidate telem_d3d11_generic.dll for tap4/tap6/off4_clang), PREV_DLL (previous build for
prev_off4); --video/--fit may also come from TELEM_BENCH_VIDEO / TELEM_BENCH_FIT.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parent.parent
VIDEO = os.environ.get("TELEM_BENCH_VIDEO", "")
FIT = os.environ.get("TELEM_BENCH_FIT", "")
TAP_DLL = os.environ.get("TAP_DLL", "")

# name -> (preview, workers, env additions)
CONFIGS = {
    "off4_msvc":   ("off", "4", {}),
    "legacy4":     ("on",  "4", {"TELEM_GENERIC_PREVIEW_MODE": "ffmpeg"}),
    "tap4":        ("on",  "4", {"TELEM_GENERIC_DLL_OVERRIDE": TAP_DLL}),
    "off4_clang":  ("off", "4", {"TELEM_GENERIC_DLL_OVERRIDE": TAP_DLL}),
    "off6_msvc":   ("off", "6", {}),
    "tap6":        ("on",  "6", {"TELEM_GENERIC_DLL_OVERRIDE": TAP_DLL}),
    # Validation re-run: the DLL installed in runtime/generic/bin (no override) vs the previous MSVC build.
    "prev_off4":   ("off", "4", {"TELEM_GENERIC_DLL_OVERRIDE": os.environ.get("PREV_DLL", "")}),
    "inst_off4":   ("off", "4", {}),
    "inst_tap4":   ("on",  "4", {}),
    "inst_off6":   ("off", "6", {}),
    "inst_tap6":   ("on",  "6", {}),
}


class Sampler(threading.Thread):
    def __init__(self, root_pid: int) -> None:
        super().__init__(daemon=True)
        self.root_pid = root_pid
        self.stop_ev = threading.Event()
        self.sys_cpu: list[tuple[float, float]] = []
        self.tree_cpu: list[tuple[float, float]] = []
        self.gpu: list[tuple[float, int, int, int]] = []
        self._pid_cpu: dict[int, float] = {}
        self._smi = subprocess.Popen(["nvidia-smi", "dmon", "-s", "u", "-d", "1"], stdout=subprocess.PIPE,
                                     text=True, bufsize=1)
        threading.Thread(target=self._read_smi, daemon=True).start()

    def _read_smi(self) -> None:
        for line in self._smi.stdout:
            if line.startswith("#"):
                continue
            f = line.split()
            if len(f) >= 5:
                try:
                    self.gpu.append((time.time(), int(f[1]), int(f[3]), int(f[4])))  # sm, enc, dec
                except ValueError:
                    pass

    def run(self) -> None:
        psutil.cpu_percent(None)
        try:
            root = psutil.Process(self.root_pid)
        except psutil.Error:
            return
        while not self.stop_ev.wait(0.5):
            now = time.time()
            self.sys_cpu.append((now, psutil.cpu_percent(None)))
            try:
                procs = [root] + root.children(recursive=True)
            except psutil.Error:
                procs = [root]
            for pr in procs:
                try:
                    ct = pr.cpu_times()
                    self._pid_cpu[pr.pid] = max(self._pid_cpu.get(pr.pid, 0.0), ct.user + ct.system)
                except psutil.Error:
                    pass
            self.tree_cpu.append((now, sum(self._pid_cpu.values())))

    def finish(self) -> None:
        self.stop_ev.set()
        try:
            self._smi.terminate()
        except Exception:
            pass


def window_stats(samp: Sampler, t0: float, t1: float) -> dict:
    sc = [v for t, v in samp.sys_cpu if t0 <= t <= t1]
    tree = [(t, v) for t, v in samp.tree_cpu if t0 - 0.6 <= t <= t1 + 0.6]
    sm = [s for t, s, e, d in samp.gpu if t0 <= t <= t1]
    enc = [e for t, s, e, d in samp.gpu if t0 <= t <= t1]
    out = {"sys_cpu_pct_mean": round(statistics.fmean(sc), 2) if sc else None,
           "gpu_sm_pct_mean": round(statistics.fmean(sm), 2) if sm else None,
           "gpu_enc_pct_mean": round(statistics.fmean(enc), 2) if enc else None,
           "gpu_samples": len(sm)}
    if len(tree) >= 2:
        out["tree_cpu_s_in_window"] = round(tree[-1][1] - tree[0][1], 2)
    return out


def run_one(root: Path, name: str, rep: int, frames: int, bitrate: str) -> dict:
    preview, workers, extra = CONFIGS[name]
    out_dir = root / f"{name}_{rep}"
    log = root / f"{name}_{rep}.log"
    env = dict(os.environ, TELEM_CPU_WORKERS=workers, TELEM_POWER_MONITOR="0", PYTHONUNBUFFERED="1")
    for k in ("TELEM_GENERIC_DLL_OVERRIDE", "TELEM_GENERIC_PREVIEW_MODE"):
        env.pop(k, None)
    env.update({k: v for k, v in extra.items() if v})
    cmd = [sys.executable, "tools/generic_d3d11_real_export.py", str(out_dir), "--video", VIDEO, "--fit", FIT,
           "--frames", str(frames), "--bitrate", bitrate, "--preview", preview]
    t_launch = time.time()
    with open(log, "wb") as lf:
        proc = subprocess.Popen(cmd, cwd=REPO, env=env, stdout=lf, stderr=subprocess.STDOUT)
        samp = Sampler(proc.pid)
        samp.start()
        rc = proc.wait()
        samp.finish()
    row: dict = {"name": name, "rep": rep, "rc": rc, "preview": preview, "workers": int(workers)}
    try:
        j = json.loads((out_dir / "export_stats.json").read_text(encoding="utf-8"))
        g = j["generic_stats"]["stats"]
        w0, w1 = g["encode_window_epoch"]
        row.update({
            "frames": g["frames_encoded"],
            "fps": (g["frames_encoded"] - 1) / (w1 - w0),
            "wall_s": j["wall_s"], "load_s": j["load_s"],
            "first_frame_from_request_s": w0 - j["render_start_epoch"],
            "first_frame_pipeline_ms": g["t_first_encoded_ms"],
            "step_ms_p50": g.get("python_step_ms", {}).get("p50"),
            "producer_gap_ms_p50": g.get("producer_gap_ms", {}).get("p50"),
            "vram_peak_mb": g["vram_peak_usage"] / 1048576.0,
            "preview_timing": j.get("preview_timing"),
            "tap_stats": g.get("preview"),
            "gui_error_dialogs": j.get("gui_error_dialogs"),
            "error": j.get("error"),
        })
        row.update(window_stats(samp, w0, w1))
    except Exception as exc:  # keep going; the row records why
        row["parse_error"] = repr(exc)
    row["run_s"] = round(time.time() - t_launch, 1)
    (out_dir / "bench_row.json").write_text(json.dumps(row, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: row.get(k) for k in ("name", "rep", "rc", "fps", "wall_s", "sys_cpu_pct_mean")}), flush=True)
    return row


def summarize(rows: list[dict]) -> dict:
    out: dict = {}
    for name in CONFIGS:
        rs = [r for r in rows if r["name"] == name and r.get("fps")]
        if not rs:
            continue
        def agg(key):
            vals = [r[key] for r in rs if r.get(key) is not None]
            return [round(min(vals), 2), round(statistics.median(vals), 2), round(max(vals), 2)] if vals else None
        out[name] = {"n": len(rs), "fps[min,med,max]": agg("fps"), "wall_s": agg("wall_s"),
                     "first_frame_from_request_s": agg("first_frame_from_request_s"),
                     "sys_cpu_pct": agg("sys_cpu_pct_mean"), "tree_cpu_s": agg("tree_cpu_s_in_window"),
                     "gpu_sm_pct": agg("gpu_sm_pct_mean"), "gpu_enc_pct": agg("gpu_enc_pct_mean"),
                     "vram_peak_mb": agg("vram_peak_mb")}
    return out


def main() -> int:
    global VIDEO, FIT
    ap = argparse.ArgumentParser()
    ap.add_argument("out_root", type=Path)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--frames", type=int, default=1800)
    ap.add_argument("--bitrate", default="40M")
    ap.add_argument("--only", default="")
    ap.add_argument("--video", default=VIDEO)
    ap.add_argument("--fit", default=FIT)
    args = ap.parse_args()
    if not args.video or not args.fit:
        raise SystemExit("--video and --fit (or TELEM_BENCH_VIDEO / TELEM_BENCH_FIT) are required; "
                         "see BENCHMARKS.md for the canonical VIDEO/FIT pairings")
    VIDEO, FIT = args.video, args.fit
    args.out_root.mkdir(parents=True, exist_ok=True)
    names = [n for n in CONFIGS if not args.only or n in args.only.split(",")]
    if any(n in ("tap4", "tap6", "off4_clang") for n in names) and not TAP_DLL:
        raise SystemExit("set TAP_DLL to the candidate telem_d3d11_generic.dll")
    if "prev_off4" in names and not os.environ.get("PREV_DLL"):
        raise SystemExit("set PREV_DLL to the previous (MSVC) telem_d3d11_generic.dll")
    rows: list[dict] = []
    for rep in range(1, args.reps + 1):
        for name in names:
            rows.append(run_one(args.out_root, name, rep, args.frames, args.bitrate))
            (args.out_root / "summary.json").write_text(
                json.dumps({"rows": rows, "summary": summarize(rows)}, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summarize(rows), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
