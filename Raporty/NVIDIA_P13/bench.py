"""P1.3 benchmark: real GUI Render-button path, CUDA vs NVIDIA Native D3D11, timeline + steady FPS.

Usage: python bench.py OUT_DIR --backend native_d3d11|cuda --frames N --start S --bitrate 40M
       [--rotation auto|0] [--preview] [--name X] [--quality Fast]
Writes OUT_DIR/<name>_result.json (startup, steady FPS, finalization).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
VIDEO = r"K:\GoPro\2026-10-06\GX010345.MP4"
FIT = r"K:\GoPro\2026-10-06\2026-10-06_06-22-46.fit"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--backend", default="native_d3d11", choices=["native_d3d11", "cuda"])
    ap.add_argument("--start", type=int, default=3000)
    ap.add_argument("--frames", type=int, default=900)
    ap.add_argument("--bitrate", default="40M")
    ap.add_argument("--rotation", default="auto")
    ap.add_argument("--quality", default="Fast")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--name", default="")
    ap.add_argument("--video", default=VIDEO)
    ap.add_argument("--fit", default=FIT)
    ap.add_argument("--unthrottle", action="store_true", help="disable EcoQoS power throttling + HIGH priority")
    args = ap.parse_args()
    if args.unthrottle:
        import ctypes
        from ctypes import wintypes

        class _PTS(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

        h = ctypes.windll.kernel32.GetCurrentProcess()
        st = _PTS(1, 1, 0)
        ok = ctypes.windll.kernel32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))
        ctypes.windll.kernel32.SetPriorityClass(h, 0x80)
        print(f"[BENCH] unthrottle ok={ok}", flush=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    name = args.name or f"{args.backend}_{args.bitrate}"
    out_mp4 = (args.out_dir / f"{name}.mp4").resolve()

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    win.show()
    ctrl._on_files_selected([args.video], "", args.fit)
    t0 = time.time()
    while time.time() - t0 < 240:
        app.processEvents()
        time.sleep(0.05)
        if ctrl.export_readiness_state()[0] == "ready":
            break
    print(f"[BENCH] readiness={ctrl.export_readiness_state()}", flush=True)
    rt = win._render_tab
    win.tabs.setCurrentWidget(rt)
    rt.chk_hud_preview.setChecked(bool(args.preview))
    rt.cmb_encoder.setCurrentText("nv")
    want = "native_d3d11" if args.backend == "native_d3d11" else "legacy_cuda"
    i = rt.cmb_nvidia_backend.findData(want)
    assert i >= 0
    rt.cmb_nvidia_backend.setCurrentIndex(i)
    rt.cmb_resolution.setCurrentText("source")
    rt.cmb_update_rate.setCurrentText("Full")
    rt.edit_bitrate.setText(args.bitrate)
    rt.edit_output.setText(str(out_mp4))
    rt._user_edited_output = True
    options = rt._build_options_from_gui()
    options.update(start_frame=args.start, max_frames=args.frames, encoder="nv",
                   nvidia_quality=args.quality, bitrate=args.bitrate)
    if args.rotation != "auto":
        options["rotation"] = args.rotation

    prog: list = []
    result: dict = {}

    def on_progress(completed, total, elapsed, fps, hud_state):
        if isinstance(hud_state, dict) and hud_state.get("phase") in ("prep", "finalize"):
            return
        prog.append((time.time(), int(completed)))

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
    while time.time() - t_click < 1500:
        app.processEvents()
        time.sleep(0.005)
        began = began or bool(rt._rendering)
        if began and not rt._rendering:
            t_stop = time.time()
            break
    for _ in range(20):
        app.processEvents()
        time.sleep(0.01)
    res = {"backend": args.backend, "bitrate_opt": args.bitrate, "frames": args.frames, "start": args.start,
           "rotation": args.rotation, "t_total_s": round((t_stop or time.time()) - t_click, 3)}
    if prog:
        res["t_first_progress_s"] = round(prog[0][0] - t_click, 3)
        lo, hi = args.frames * 0.10, args.frames * 0.90
        pts = [(t, c) for t, c in prog if lo <= c <= hi]
        if len(pts) >= 2 and pts[-1][0] > pts[0][0]:
            res["steady_fps"] = round((pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0]), 2)
        done = [t for t, c in prog if c >= args.frames]
        if done:
            res["t_last_frame_s"] = round(done[0] - t_click, 3)
            res["t_finalize_s"] = round((t_stop or time.time()) - done[0], 3)
            res["encode_phase_fps"] = round(args.frames / max(1e-6, done[0] - prog[0][0]), 2)
    res["error"] = result.get("error")
    st = result.get("stats") or {}
    res["output_validation"] = st.get("output_validation")
    (args.out_dir / f"{name}_result.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print("[BENCH RESULT] " + json.dumps(res, default=str), flush=True)
    return 0 if not res["error"] and out_mp4.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
