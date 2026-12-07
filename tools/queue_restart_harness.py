"""Queue persistence + restart harness (headless GUI, same widgets/controller as the app).

Usage:
    python tools/queue_restart_harness.py enqueue WORK_DIR --video V.MP4 [--video V2.MP4] [--fit F.fit] [--frames N]
                                            [--encoder nv] [--backend native_d3d11] [--missing-fit]
    python tools/queue_restart_harness.py run     WORK_DIR [--cancel-after S] [--timeout S]

`enqueue` adds a job (full snapshot: sources, layout, options) and exits WITHOUT loading anything into
the session of the next process; `run` is a fresh process: nothing loaded in the Wczytywanie tab, the
persisted queue is restored from disk and started. APPDATA and LOCALAPPDATA are redirected to WORK_DIR so the user's real
queue, preferences and session layout are never touched; all outputs/logs stay in WORK_DIR (outside the repository).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from src.ffmpeg.generic_d3d11 import load_generic_dll
    load_generic_dll()
except Exception as e:
    print(f"[HARNESS] load_generic_dll preload notice: {e}", flush=True)


def _boot(work: Path):
    # APPDATA (queue, preferences) AND LOCALAPPDATA (session layout, logs, caches) -> WORK_DIR.
    sys.path.insert(0, str(ROOT / "tools"))
    from user_data_isolation import isolate_user_dirs
    isolate_user_dirs(work / "userdata")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.argv[0] = sys.executable
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    rt = next(w for w in [win, *win.findChildren(object)] if hasattr(w, "cmb_encoder") and hasattr(w, "_init_export_queue"))
    rt._init_export_queue()
    return app, ctrl, win, rt


def _pump(app, seconds):
    t0 = time.time()
    while time.time() - t0 < seconds:
        app.processEvents()
        time.sleep(0.02)


def _shutdown(app, ctrl, win, rt) -> bool:
    q = getattr(rt, "_export_queue", None)
    if q is not None:
        q.stop()
        q.wait_qp_idle(3.0)
    if hasattr(ctrl, "shutdown_playback"):
        ctrl.shutdown_playback()
    if hasattr(ctrl, "cleanup_temporary_resources"):
        ctrl.cleanup_temporary_resources()
    closed = win.close()
    _pump(app, 0.2)
    return bool(closed)


def cmd_enqueue(a) -> int:
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    app, ctrl, win, rt = _boot(work)
    from src.gui.export_queue import ExportJob
    layout = json.loads(Path(a.layout).read_text(encoding="utf-8"))
    out_idx = max(len(list(work.glob("out_*.mp4"))), len(rt._export_queue.get_jobs())) + 1
    out = work / f"out_{out_idx}.mp4"
    fit = a.fit if not a.missing_fit else str(work / "does_not_exist.fit")
    if getattr(a, "cut", None):
        cuts = [tuple(float(x) for x in item.split(":")) for item in a.cut]
        layout["cut_regions"] = cuts
    opts = {
        "encoder": a.encoder, "nvidia_backend": a.backend, "nvidia_codec": "hevc_main10", "nvidia_quality": "P1",
        "intel_codec": getattr(a, "intel_codec", "hevc") or "hevc",
        "generic_adapter": getattr(a, "generic_adapter", "") or "",
        "resolution": "source", "rotation": "auto", "update_rate": "Full", "bitrate": a.bitrate, "render_mode": "gpu",
        "hud_preview": bool(a.preview), "max_frames": a.frames, "start_frame": a.start, "output": str(out),
    }
    if getattr(a, "cut", None):
        from src.export_ranges import snapshot_into_options
        snapshot_into_options(opts, layout["cut_regions"], duration_s=None)
    job = ExportJob(video_paths=a.video, fit_path=fit or "", layout=copy.deepcopy(layout), options=opts, output_path=str(out))
    rt._export_queue.add_job(job)
    print(f"[HARNESS] enqueued {job.job_id} videos={a.video} fit={fit} out={out}", flush=True)
    _shutdown(app, ctrl, win, rt)
    return 0


def cmd_run(a) -> int:
    work = Path(a.work)
    app, ctrl, win, rt = _boot(work)
    q = rt._export_queue
    assert not getattr(ctrl, "video_paths", None), "session must start with nothing loaded"
    jobs = q.get_jobs()
    print(f"[HARNESS] restored {len(jobs)} job(s); loaded video_paths={getattr(ctrl, 'video_paths', None)}", flush=True)
    if a.requeue:
        print("[HARNESS] requeued", q.requeue_jobs([j.job_id for j in jobs if j.render_status != "done"]), flush=True)
    q.start()
    t0 = time.time()
    cancelled = False
    gui_seen = {}
    while time.time() - t0 < a.timeout:
        app.processEvents()
        time.sleep(0.05)
        if not gui_seen and q.get_jobs() and q.get_jobs()[0].render_status == "running":
            gui_seen = {"encoder": rt.cmb_encoder.currentText(), "nvidia_quality": rt.cmb_nvidia_quality.currentData(),
                        "job_quality": q.get_jobs()[0].options.get("nvidia_quality")}
        if a.cancel_after and not cancelled and time.time() - t0 > a.cancel_after:
            rt._on_queue_stop()  # same handler as the STOP button
            cancelled = True
            print(f"[HARNESS] cancel requested -> {cancelled}", flush=True)
        if all(j.is_done() for j in q.get_jobs()):
            break
    _pump(app, 1.0)
    from src.gui.export_queue import queue_summary_counts, queue_summary_text
    locked = []
    for f in work.glob("*.tmp.mp4"):  # handles of a cancelled attempt must be released (rename round trip)
        try:
            tmp = f.with_name(f.name + ".chk")
            f.rename(tmp)
            tmp.rename(f)
        except OSError as exc:
            locked.append(f"{f.name}: {exc}")
    report = {
        "partials_locked": locked, "gui_during_job": gui_seen,
        "gui_after_job": {"encoder": rt.cmb_encoder.currentText(), "nvidia_quality": rt.cmb_nvidia_quality.currentData()},
        "jobs": [{"id": j.job_id, "status": j.render_status, "error": j.render_error, "fps": j.average_fps,
                  "output": j.output_path, "exists": Path(j.output_path).exists()} for j in q.get_jobs()],
        "counts": queue_summary_counts(q.get_jobs()), "label": queue_summary_text(q.get_jobs()),
        "wall_s": round(time.time() - t0, 1),
    }
    closed = _shutdown(app, ctrl, win, rt)
    report["window_closed"] = bool(closed)
    (work / "run_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("[HARNESS] REPORT " + json.dumps(report, ensure_ascii=False), flush=True)
    return 0 if (closed and all(j["status"] == "done" for j in report["jobs"])) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enqueue")
    e.add_argument("work")
    e.add_argument("--video", action="append", required=True)
    e.add_argument("--fit", default="")
    e.add_argument("--layout", default=str(ROOT / "def_layout.json"))
    e.add_argument("--frames", type=int, default=300)
    e.add_argument("--start", type=int, default=0)
    e.add_argument("--encoder", default="nv")
    e.add_argument("--backend", default="native_d3d11")
    e.add_argument("--intel-codec", default="hevc")
    e.add_argument("--generic-adapter", default="")
    e.add_argument("--cut", action="append", default=[], help="exclude region START:END in seconds")
    e.add_argument("--missing-fit", action="store_true")
    e.add_argument("--bitrate", default="40M")
    e.add_argument("--preview", action="store_true", help="live render preview on (as in the GUI default)")
    r = sub.add_parser("run")
    r.add_argument("work")
    r.add_argument("--cancel-after", type=float, default=0.0)
    r.add_argument("--requeue", action="store_true")
    r.add_argument("--timeout", type=float, default=600.0)
    a = ap.parse_args()
    return cmd_enqueue(a) if a.cmd == "enqueue" else cmd_run(a)


if __name__ == "__main__":
    sys.exit(main())
