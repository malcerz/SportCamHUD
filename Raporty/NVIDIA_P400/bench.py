"""SportCamHUD P400 benchmark harness: real GUI Render-button path, D3D11 / CUDA.
Derived from canonical harness Raporty/NVIDIA_P13/bench.py with added support
for --resolution and safe --no-map benchmark variant.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DEFAULT_VIDEO = r"D:\GoPro\2026-10-29\GX010410.MP4"
DEFAULT_FIT = r"D:\GoPro\2026-10-29\2026-10-29_14-54-16.fit"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--backend", default="native_d3d11", choices=["native_d3d11", "cuda"])
    ap.add_argument("--start", type=int, default=3000)
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--bitrate", default="40M")
    ap.add_argument("--resolution", default="source")
    ap.add_argument("--rotation", default="auto")
    ap.add_argument("--quality", default="Fast")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--no-map", action="store_true", help="Disable map indicator while keeping all other indicators")
    ap.add_argument("--name", default="")
    ap.add_argument("--video", default=DEFAULT_VIDEO)
    ap.add_argument("--fit", default=DEFAULT_FIT)
    ap.add_argument("--unthrottle", action="store_true", help="disable EcoQoS power throttling + HIGH priority")
    args = ap.parse_args()

    if args.unthrottle:
        try:
            import ctypes
            from ctypes import wintypes

            class _PTS(ctypes.Structure):
                _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

            h = ctypes.windll.kernel32.GetCurrentProcess()
            st = _PTS(1, 1, 0)
            ok = ctypes.windll.kernel32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))
            ctypes.windll.kernel32.SetPriorityClass(h, 0x80)
            print(f"[BENCH] unthrottle ok={ok}", flush=True)
        except Exception as ex:
            print(f"[BENCH] unthrottle failed: {ex}", flush=True)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    name = args.name or f"{args.backend}_{args.resolution}_{'nomap' if args.no_map else 'map'}_s{args.start}_f{args.frames}"
    out_mp4 = (args.out_dir / f"{name}.mp4").resolve()
    progress_log = (args.out_dir / f"{name}_progress.jsonl").resolve()

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    win.show()

    print(f"[BENCH] Loading files: video={args.video}, fit={args.fit}", flush=True)
    ctrl._on_files_selected([args.video], "", args.fit)
    t0 = time.time()
    while time.time() - t0 < 240:
        app.processEvents()
        time.sleep(0.05)
        if ctrl.export_readiness_state()[0] == "ready":
            break
    print(f"[BENCH] Initial readiness={ctrl.export_readiness_state()}", flush=True)

    # Safe map disabling
    active_indicators = []
    if args.no_map:
        if "track_map" in ctrl.layout.get("indicators", {}):
            ctrl.layout["indicators"]["track_map"]["enabled"] = False
            t_remap = time.time()
            while time.time() - t_remap < 60:
                app.processEvents()
                time.sleep(0.05)
                if ctrl.export_readiness_state()[0] == "ready":
                    break
        active_indicators = [k for k, v in ctrl.layout.get("indicators", {}).items() if v.get("enabled", True)]
        print(f"[BENCH] no_map active. Remaining indicators ({len(active_indicators)}): {active_indicators}", flush=True)
        assert "track_map" not in active_indicators, "track_map should not be active"
        assert len(active_indicators) > 5, "Remaining indicators should still be present!"
    else:
        active_indicators = [k for k, v in ctrl.layout.get("indicators", {}).items() if v.get("enabled", True)]
        print(f"[BENCH] map active. Total active indicators ({len(active_indicators)}): {active_indicators}", flush=True)
        assert "track_map" in active_indicators, "track_map should be active"

    rt = win._render_tab
    win.tabs.setCurrentWidget(rt)
    rt.chk_hud_preview.setChecked(bool(args.preview))
    rt.cmb_encoder.setCurrentText("nv")
    want = "native_d3d11" if args.backend == "native_d3d11" else "legacy_cuda"
    i = rt.cmb_nvidia_backend.findData(want)
    assert i >= 0, f"Backend {want} not found in combo"
    rt.cmb_nvidia_backend.setCurrentIndex(i)

    # Set resolution
    if args.resolution != "source":
        res_idx = rt.cmb_resolution.findText(args.resolution)
        if res_idx >= 0:
            rt.cmb_resolution.setCurrentIndex(res_idx)
        else:
            print(f"[BENCH WARNING] Resolution {args.resolution} not found in combo, keeping source", flush=True)
    else:
        rt.cmb_resolution.setCurrentText("source")

    rt.cmb_update_rate.setCurrentText("Full")
    rt.edit_bitrate.setText(args.bitrate)
    rt.edit_output.setText(str(out_mp4))
    rt._user_edited_output = True

    options = rt._build_options_from_gui()
    options.update(
        start_frame=args.start,
        max_frames=args.frames,
        encoder="nv",
        nvidia_quality=args.quality,
        bitrate=args.bitrate,
    )
    if args.resolution != "source":
        options["resolution"] = args.resolution
    if args.rotation != "auto":
        options["rotation"] = args.rotation
    if args.no_map:
        options["layout"] = copy.deepcopy(ctrl.layout)

    prog: list = []
    result: dict = {}

    def on_progress(completed, total, elapsed, fps, hud_state):
        if isinstance(hud_state, dict) and hud_state.get("phase") in ("prep", "finalize"):
            return
        now = time.time()
        c = int(completed)
        prog.append((now, c))
        # Write to progress log file for external monitor
        try:
            with open(progress_log, "a", encoding="utf-8") as pf:
                pf.write(json.dumps({"ts": now, "completed": c, "total": total, "elapsed": elapsed, "fps": fps}) + "\n")
        except Exception:
            pass

    ctrl.signals.sig_render_progress.connect(on_progress)
    ctrl.signals.sig_render_finished.connect(lambda s, o: result.update(stats=s, output=str(o)))
    ctrl.signals.sig_error.connect(lambda m: result.update(error=str(m)))

    def _dismiss():
        w = QApplication.activeModalWidget()
        if w is not None:
            w.close()

    mt = QTimer()
    mt.timeout.connect(_dismiss)
    mt.start(250)

    t_click = time.time()
    rt._start_render(options)
    began = False
    t_stop = None
    max_wait = 1800  # 30 min max
    while time.time() - t_click < max_wait:
        app.processEvents()
        time.sleep(0.005)
        began = began or bool(rt._rendering)
        if began and not rt._rendering:
            t_stop = time.time()
            break

    for _ in range(20):
        app.processEvents()
        time.sleep(0.01)

    t_end = t_stop or time.time()
    res = {
        "name": name,
        "backend": args.backend,
        "bitrate_opt": args.bitrate,
        "resolution": args.resolution,
        "no_map": bool(args.no_map),
        "frames": args.frames,
        "start": args.start,
        "rotation": args.rotation,
        "active_indicators_count": len(active_indicators),
        "active_indicators": active_indicators,
        "t_total_s": round(t_end - t_click, 3),
        "output_path": str(out_mp4),
    }

    if prog:
        res["t_first_progress_s"] = round(prog[0][0] - t_click, 3)
        lo, hi = args.frames * 0.10, args.frames * 0.90
        pts = [(t, c) for t, c in prog if lo <= c <= hi]
        if len(pts) >= 2 and pts[-1][0] > pts[0][0]:
            res["steady_fps"] = round((pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0]), 2)
        done = [t for t, c in prog if c >= args.frames]
        if done:
            res["t_last_frame_s"] = round(done[0] - t_click, 3)
            res["t_finalize_s"] = round(t_end - done[0], 3)
            res["encode_phase_fps"] = round(args.frames / max(1e-6, done[0] - prog[0][0]), 2)
        else:
            # Maybe last progress didn't reach exact max_frames
            res["t_last_frame_s"] = round(prog[-1][0] - t_click, 3)
            res["t_finalize_s"] = round(t_end - prog[-1][0], 3)
            res["encode_phase_fps"] = round(prog[-1][1] / max(1e-6, prog[-1][0] - prog[0][0]), 2)
    res["wall_fps"] = round(args.frames / max(1e-6, res["t_total_s"]), 2)
    res["error"] = result.get("error")
    st = result.get("stats") or {}
    res["output_validation"] = st.get("output_validation")

    res_json_path = args.out_dir / f"{name}_result.json"
    res_json_path.write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print("[BENCH RESULT] " + json.dumps(res, default=str), flush=True)

    win.close()
    app.processEvents()
    return 0 if not res["error"] and out_mp4.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
