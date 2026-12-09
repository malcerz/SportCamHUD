"""Interleaved A/B benchmark runs for Generic D3D11 (one supervised run at a time).

Usage:
    python tools/generic_d3d11_ab_bench.py PLAN.json OUT_DIR

PLAN.json: {"video": ..., "fit": ..., "runs": [{"label", "tree", "encoder", "frames",
            "resolution", "env": {...}, "kind": "app"|"bench", "mode": ..., "hud_rgba": ...}, ...]}
executed in the given order.  Each run: tools/generic_d3d11_supervise.py
OUT_DIR/<label> -- python <driver> inside its tree, where the driver is
tools/generic_d3d11_real_export.py (kind "app", the GUI export path) or
tools/generic_d3d11_hud_bench.py (kind "bench", P2.B: no CPU HUD producer).
Results go to OUT_DIR/summary.json and OUT_DIR/summary.csv.

steady_fps_gui: slope of the GUI progress signal (frames done vs. its elapsed
time) between 10 % and 90 % of the frames — the same metric for every backend.
steady_fps_dll (P2.B): the same window measured on the DLL's per-frame step
start times (SC_H_GENERIC_FRAME_CSV) — identical for app and bench runs.
"""
from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PROGRESS = re.compile(r"\[REAL EXPORT PROGRESS\] t=[\d.]+s \((\d+), (\d+), ([\d.]+),")


def steady_from_log(log: Path) -> dict:
    pts = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = PROGRESS.search(line)
        if m and int(m.group(2)) > 0 and int(m.group(1)) > 0:  # skip prep/finalize phase signals (0, 0, ...)
            pts.append((int(m.group(1)), int(m.group(2)), float(m.group(3))))
    if len(pts) < 3:
        return {"steady_fps_gui": None, "progress_points": len(pts)}
    total = max(p[1] for p in pts)
    window = [p for p in pts if 0.1 * total <= p[0] <= 0.9 * total]
    if len(window) < 2:
        window = pts
    (f0, _, t0), (f1, _, t1) = window[0], window[-1]
    return {"steady_fps_gui": round((f1 - f0) / (t1 - t0), 3) if t1 > t0 else None,
            "progress_points": len(pts), "window": [f0, f1, round(t1 - t0, 3)]}


def _p(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int((len(s) - 1) * q))], 3)


def frame_csv_metrics(path: Path) -> dict:
    """Per-frame DLL timings: steady FPS on step start times + stage percentiles (10-90 % window)."""
    if not path.exists():
        return {}
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    n = len(rows)
    if n < 10:
        return {"frames_csv": n}
    lo, hi = int(n * 0.1), int(n * 0.9)
    t = [float(r["t_start_ms"]) for r in rows]
    out = {"frames_csv": n, "steady_fps_dll": round((hi - lo) / ((t[hi] - t[lo]) / 1000.0), 3) if t[hi] > t[lo] else None}
    win = rows[lo:hi + 1]
    for col in ("step", "decode", "base", "hud_upload", "composite", "amf_wait", "flush", "create", "submit", "collect"):
        vals = [float(r[f"{col}_ms"]) for r in win]
        out[f"{col}_p50"] = _p(vals, 0.5)
        out[f"{col}_p95"] = _p(vals, 0.95)
        out[f"{col}_max"] = round(max(vals), 3)
    period = [t[i + 1] - t[i] for i in range(lo, hi)]
    out["frame_period_p50"] = _p(period, 0.5)
    out["frame_period_p95"] = _p(period, 0.95)
    infl = [int(r["inflight"]) for r in win]
    out["inflight_p50"] = _p(infl, 0.5)
    out["inflight_max"] = max(infl)
    out["hud_mb_per_frame_win"] = round(sum(int(r["hud_bytes"]) for r in win) / len(win) / 1e6, 3)
    gv = [r for r in win if r["gpu_valid"] == "1"]
    out["gpu_frames_valid"] = len(gv)
    for col in ("gpu_base", "gpu_hud", "gpu_lanczos", "gpu_comp", "gpu_total"):
        vals = [float(r[f"{col}_ms"]) for r in gv]
        out[f"{col}_p50"] = _p(vals, 0.5)
        out[f"{col}_p95"] = _p(vals, 0.95)
        out[f"{col}_max"] = round(max(vals), 3) if vals else None
    # GPU start-to-start of consecutive measured frames (same timestamp clock).
    gp = [float(rows[i + 1]["gpu_t0_ms"]) - float(rows[i]["gpu_t0_ms"]) for i in range(lo, hi)
          if rows[i]["gpu_valid"] == "1" and rows[i + 1]["gpu_valid"] == "1"]
    out["gpu_period_p50"] = _p(gp, 0.5)
    if gp:
        tot = [float(r["gpu_total_ms"]) for r in gv]
        out["gpu_3dqueue_busy_pct"] = round(100.0 * (sum(tot) / len(tot)) / (sum(gp) / len(gp)), 1)
    return out


def window_samples(sup: dict, stats: dict) -> dict:
    """Averages of the 0.5 s PDH samples inside the encode window (first..last frame)."""
    win = (stats or {}).get("encode_window_epoch") or [None, None]
    samples = [s for s in sup.get("gpu_samples", []) if s.get("epoch")]
    if win[0] and win[1]:
        samples = [s for s in samples if win[0] + 0.5 <= s["epoch"] <= win[1]]
    if not samples:
        return {"pdh_samples": 0}

    def avg(k):
        vals = [s[k] for s in samples if isinstance(s.get(k), (int, float))]
        return round(sum(vals) / len(vals), 1) if vals else None

    def mx(k):
        vals = [s[k] for s in samples if isinstance(s.get(k), (int, float))]
        return round(max(vals), 1) if vals else None

    return {"pdh_samples": len(samples), "win_gpu_3d_avg": avg("gpu_3d_pct"), "win_gpu_3d_max": mx("gpu_3d_pct"),
            "win_vcn_codec_avg": avg("gpu_video_codec_pct"), "win_vcn_codec_max": mx("gpu_video_codec_pct"),
            "win_vdec_avg": avg("gpu_decode_pct"), "win_venc_avg": avg("gpu_encode_pct"),
            "win_copy_avg": avg("gpu_copy_pct"), "win_compute_avg": avg("gpu_compute_pct"),
            "win_cpu_util_avg": avg("cpu_util_pct"), "win_cpu_mhz_avg": avg("cpu_effective_mhz"),
            "win_gpu_dedicated_max_mb": mx("gpu_dedicated_mb"), "win_gpu_shared_max_mb": mx("gpu_shared_mb"),
            "adl_gfxclk_avg": avg("adl_gfxclk_mhz"), "adl_gfxclk_max": mx("adl_gfxclk_mhz"),
            "adl_vcnclk_avg": avg("adl_vcnclk_mhz"), "adl_vcnclk_max": mx("adl_vcnclk_mhz"),
            "adl_memclk_avg": avg("adl_memclk_mhz"), "adl_socclk_avg": avg("adl_socclk_mhz"),
            "adl_fclk_avg": avg("adl_fclk_mhz"), "adl_gfx_activity_avg": avg("adl_gfx_activity_pct"),
            "adl_temp_edge_max": mx("adl_temp_edge_c"), "adl_temp_gfx_max": mx("adl_temp_gfx_c"),
            "adl_temp_soc_max": mx("adl_temp_soc_c"), "adl_temp_cpu_max": mx("adl_temp_cpu_c"),
            "adl_cpuclk_avg": avg("adl_cpuclk_mhz"),
            "adl_throttler_nonzero_samples": sum(1 for s in samples if s.get("adl_throttler_status")),
            "thermal_pdh": "NOT MEASURED" if all(s.get("thermal_k") is None for s in samples) else mx("thermal_k")}


def memory_metrics(sup: dict) -> dict:
    """P2.C: system memory / paging over the whole run (0.5 s PDH samples) and the
    per-process view of the tree (5 s samples).  Tree RSS is never used as the
    worker cost: workers are listed per process."""
    g = [s for s in sup.get("gpu_samples", []) if s.get("mem_available_mb") is not None]
    out = {}
    if g:
        def col(k):
            return [s[k] for s in g if isinstance(s.get(k), (int, float))]
        out.update(mem_avail_min_mb=round(min(col("mem_available_mb"))), mem_avail_first_mb=round(col("mem_available_mb")[0]),
                   committed_max_gb=round(max(col("mem_committed_bytes")) / 2**30, 2),
                   committed_first_gb=round(col("mem_committed_bytes")[0] / 2**30, 2),
                   pages_per_s_max=round(max(col("pages_per_s")), 1), pages_per_s_avg=round(sum(col("pages_per_s")) / len(g), 2),
                   pages_input_per_s_max=round(max(col("pages_input_per_s")), 1),
                   pages_output_per_s_max=round(max(col("pages_output_per_s")), 1),
                   page_faults_per_s_avg=round(sum(col("page_faults_per_s")) / len(g)),
                   pagefile_usage_max_pct=round(max(col("pagefile_usage_pct")), 2))
    ps = [s for s in sup.get("samples", []) if s.get("procs")]
    if ps:
        # worker processes = python children of the export process other than the root and the muxer
        root_pid = sup.get("pid")
        by_pid: dict[int, list[dict]] = {}
        for s in ps:
            for r in s["procs"]:
                by_pid.setdefault(r["pid"], []).append(r)
        workers = {pid: rows for pid, rows in by_pid.items() if pid != root_pid and rows[0]["name"].lower().startswith("python")}
        out["worker_procs"] = len(workers)
        if workers:
            out["worker_rss_max_mb"] = [round(max(r["rss_mb"] for r in rows)) for rows in workers.values()]
            out["worker_private_max_mb"] = [round(max(r["private_mb"] for r in rows)) for rows in workers.values()]
            out["worker_cpu_avg_pct"] = [round(sum(r["cpu_pct"] for r in rows[1:]) / max(1, len(rows) - 1), 1)
                                         for rows in workers.values()]
            out["workers_rss_sum_max_mb"] = round(max(sum(r["rss_mb"] for r in s["procs"] if r["pid"] in workers) for s in ps))
            out["workers_private_sum_max_mb"] = round(max(sum(r["private_mb"] for r in s["procs"] if r["pid"] in workers) for s in ps))
        root = by_pid.get(root_pid, [])
        if root:
            out["root_rss_max_mb"] = round(max(r["rss_mb"] for r in root))
            out["root_private_max_mb"] = round(max(r["private_mb"] for r in root))
            out["root_cpu_avg_pct"] = round(sum(r["cpu_pct"] for r in root[1:]) / max(1, len(root) - 1), 1)
        out["tree_private_sum_max_mb"] = round(max(sum(r["private_mb"] for r in s["procs"]) for s in ps))
    return out


def interval_fps(path: Path, step: int = 300) -> dict:
    """FPS in consecutive `step`-frame intervals on the DLL step start times."""
    if not path.exists():
        return {}
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    t = [float(r["t_start_ms"]) for r in rows]
    out = []
    for i in range(0, len(t) - 1, step):
        j = min(i + step, len(t) - 1)
        if j > i and t[j] > t[i]:
            out.append(round((j - i) / ((t[j] - t[i]) / 1000.0), 2))
    return {"interval_fps": out, "interval_frames": step}


def audit_metrics(path: Path) -> dict:
    if not path.exists():
        return {}
    a = json.loads(path.read_text(encoding="utf-8"))
    ph = a.get("phases_ms", {})
    out = {}
    for k in ("worker_render", "worker_compute", "writer_ready_wait", "queue_to_writer_wait", "ffmpeg_stdin_write",
              "ordered_output_wait_hol", "wait_for_free_slot"):
        if k in ph:
            out[f"audit_{k}_p50"] = round(ph[k].get("median", 0.0), 3)
            out[f"audit_{k}_p95"] = round(ph[k].get("p95", 0.0), 3)
    wu = a.get("worker_utilization", {})
    if wu:
        out["audit_workers"] = len(wu)
        out["audit_worker_busy_pct"] = [round(v.get("busy_percent_active_span", 0.0), 1) for v in wu.values()]
    return out


def main() -> int:
    plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for run in plan["runs"]:
        rdir = out / run["label"]
        kind = run.get("kind", "app")
        if (rdir / "supervise.json").exists():
            print(f"[AB] skip existing {run['label']}", flush=True)
        else:
            env = {k: v for k, v in os.environ.items() if not (k.startswith("SC_H_") or k.startswith("TELEM_"))}
            env.update(run.get("env", {}))
            env["PYTHONIOENCODING"] = "utf-8"
            env["SC_H_GENERIC_FRAME_CSV"] = str((rdir / "frames.csv").resolve())
            env["SC_H_PIPELINE_AUDIT_PATH"] = str((rdir / "pipeline_audit.json").resolve())
            if kind == "bench":
                driver = ["tools/generic_d3d11_hud_bench.py", str(rdir), "--video", plan["video"],
                          "--mode", run["mode"], "--frames", str(run["frames"]), "--resolution", run["resolution"]]
                if run.get("hud_rgba"):
                    driver += ["--hud-rgba", run["hud_rgba"]]
            else:
                driver = ["tools/generic_d3d11_real_export.py", str(rdir), "--video", plan["video"], "--fit",
                          plan["fit"], "--frames", str(run["frames"]), "--encoder", run["encoder"], "--resolution",
                          run["resolution"]]
            driver += [str(a) for a in run.get("driver_args", [])]
            cmd = [sys.executable, "tools/generic_d3d11_supervise.py", str(rdir), "--", sys.executable, *driver]
            print(f"[AB] {time.strftime('%H:%M:%S')} start {run['label']} kind={kind} tree={run['tree']}", flush=True)
            subprocess.run(cmd, cwd=run["tree"], env=env)
        sup = json.loads((rdir / "supervise.json").read_text(encoding="utf-8"))
        row = {"label": run["label"], "kind": kind, "mode": run.get("mode", run.get("env", {}).get(
                   "SC_H_GENERIC_HUD_MODE", run.get("env", {}).get("TELEM_GENERIC_HUD_MODE", "full"))), "encoder": run["encoder"], "frames": run["frames"],
               "resolution": run["resolution"], "exit_code": sup["exit_code"], "wall_s": sup["wall_s"],
               "start_epoch": sup.get("t0_epoch")}
        row.update(steady_from_log(rdir / "run.log"))
        streams = sup.get("ffprobe", {}).get("streams", [])
        v = next((s for s in streams if s.get("codec_type") == "video"), {})
        a = next((s for s in streams if s.get("codec_type") == "audio"), {})
        row.update(v_profile=v.get("profile"), v_frames=v.get("nb_frames"), v_dur=v.get("duration"),
                   a_dur=a.get("duration"), pix_fmt=v.get("pix_fmt"), trc=v.get("color_transfer"),
                   v_bitrate_mbps=round(int(v["bit_rate"]) / 1e6, 2) if v.get("bit_rate") else None)
        gs = rdir / "generic_stats.json"
        st = {}
        if gs.exists():
            st = json.loads(gs.read_text(encoding="utf-8"))["stats"]
            n = max(1, st.get("frames_encoded", 0))
            row.update(
                hud_upload_ms=round(st["sum_hud_upload_ms"] / n, 3),
                hud_mb_per_frame=round(st["hud_upload_bytes"] / n / 1e6, 3),
                encode_send_ms=round(st["sum_encode_send_ms"] / n, 3),
                encode_receive_ms=round(st["sum_encode_receive_ms"] / n, 3),
                decode_ms=round(st["sum_decode_ms"] / n, 3),
                composite_submit_ms=round(st["sum_composite_ms"] / n, 3),
                open_ms=round(st["t_open_total_ms"], 1),
                vram_peak_mb=round(st["vram_peak_usage"] / 1048576, 1),
                step_p50_ms=st.get("python_step_ms", {}).get("p50"),
                diagnostic_only=st.get("diagnostic_only", st.get("amf_main10_gate_overridden") == 1),
                hud_mode=st.get("hud_mode"),
                producer_gap_p50=(st.get("producer_gap_ms") or {}).get("p50"),
                producer_gap_p95=(st.get("producer_gap_ms") or {}).get("p95"),
                qp_avg=round(st["qp_sum"] / st["qp_samples"], 2) if st.get("qp_samples") else None,
                qp_min=st.get("qp_min"), qp_max=st.get("qp_max"),
                bytes_written=st.get("bytes_written"),
                first_encoded_ms=round(st.get("t_first_encoded_ms", 0.0), 1),
            )
        row.update(frame_csv_metrics(rdir / "frames.csv"))
        row.update(window_samples(sup, st))
        row.update(audit_metrics(rdir / "pipeline_audit.json"))
        row.update(memory_metrics(sup))
        row.update(interval_fps(rdir / "frames.csv", int(run.get("interval", 300))))
        m = re.search(r"workers=(\d+) \| MAX_IN_FLIGHT=(\d+)", (rdir / "run.log").read_text(encoding="utf-8", errors="replace"))
        row.update(workers_logged=int(m.group(1)) if m else None, max_in_flight=int(m.group(2)) if m else None,
                   workers_env=run.get("env", {}).get("SC_H_CPU_WORKERS", run.get("env", {}).get("TELEM_CPU_WORKERS")))
        sh = re.search(r"SHM pool: (\d+) slots .* = (\d+) MB total", (rdir / "run.log").read_text(encoding="utf-8", errors="replace"))
        row.update(shm_slots=int(sh.group(1)) if sh else None, shm_mb=int(sh.group(2)) if sh else None)
        bj = rdir / "bench.json"
        if bj.exists():
            b = json.loads(bj.read_text(encoding="utf-8"))
            row.update(bench_wall_fps_feed=b.get("wall_fps_feed"), bench_wall_fps_total=b.get("wall_fps_total"))
        samples = [s for s in sup.get("samples", []) if s.get("alive")]
        if samples:
            def avg(k):
                vals = [s[k] for s in samples if isinstance(s.get(k), (int, float))]
                return round(sum(vals) / len(vals), 1) if vals else None
            row.update(cpu_sys_avg=avg("system_cpu_pct"), rss_max_mb=max((s.get("tree_rss_mb") or 0) for s in samples),
                       ram_used_max_mb=max((s.get("system_ram_used_mb") or 0) for s in samples))
        rows.append(row)
        print(f"[AB] {json.dumps(row)}", flush=True)
        (out / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    keys = sorted({k for r in rows for k in r})
    with open(out / "summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
