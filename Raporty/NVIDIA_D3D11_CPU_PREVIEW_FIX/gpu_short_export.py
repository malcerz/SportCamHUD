"""P1.2a short real export through the GUI controller (same path as the Export button).

Variant of tools/nvidia_short_real_export.py: configurable video/fit, backend
(native_d3d11 | cuda | cpu), HUD preview checkbox, rotation; records preview counters.
Usage: python gpu_short_export.py OUT_DIR --backend native_d3d11|cuda|cpu [--frames N] [--start S]
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
VIDEO = r"K:\GoPro\2026-10-06\GX010345.MP4"
FIT = r"K:\GoPro\2026-10-06\2026-10-06_06-22-46.fit"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--backend", default="native_d3d11", choices=["native_d3d11", "cuda", "cpu"])
    ap.add_argument("--start", type=int, default=3000)
    ap.add_argument("--frames", type=int, default=60)
    ap.add_argument("--rotation", default="auto")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--name", default="")
    ap.add_argument("--video", default=VIDEO)
    ap.add_argument("--fit", default=FIT)
    ap.add_argument("--quality", default=None)
    ap.add_argument("--cpu-profile", default="balanced")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    name = args.name or f"{args.backend}_{'prev' if args.preview else 'noprev'}"
    out_mp4 = (args.out_dir / f"{name}.mp4").resolve()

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
    while time.time() - t0 < 180:
        app.processEvents(); time.sleep(0.05)
        if ctrl.export_readiness_state()[0] == "ready":
            break
    print(f"[SHORT EXPORT] readiness={ctrl.export_readiness_state()}", flush=True)
    rt = win._render_tab
    win.tabs.setCurrentWidget(rt)
    rt.chk_hud_preview.setChecked(bool(args.preview))

    result: dict = {}
    seen = {"payloads": 0, "pix_updates": 0, "kinds": {}, "sizes": set(), "first_t": None}
    t_start = [0.0]

    def on_finished(stats, output):
        result["stats"] = stats; result["output"] = str(output)

    def on_error(msg):
        result["error"] = str(msg)

    def on_prev(payload):
        seen["payloads"] += 1
        kind = payload[1] if isinstance(payload, tuple) and len(payload) > 1 and isinstance(payload[1], str) else "qimage"
        seen["kinds"][kind] = seen["kinds"].get(kind, 0) + 1
        if seen["first_t"] is None:
            seen["first_t"] = time.time() - t_start[0]
        pix = rt.hud_preview_label.pixmap()
        if pix is not None and not pix.isNull():
            seen["pix_updates"] += 1
            seen["sizes"].add((pix.width(), pix.height()))
            idx = seen["pix_updates"]
            if idx in (1, 3):
                pix.save(str(args.out_dir / f"{name}_preview_{idx}.png"))

    from src.gui.qt.signals import get_signals  # same singleton as ctrl.signals
    ctrl.signals.sig_render_finished.connect(on_finished)
    ctrl.signals.sig_error.connect(on_error)
    ctrl.signals.sig_export_preview_ready.connect(on_prev)
    # Drive the real Render tab (same code path as the Render button).
    if args.backend == "cpu":
        rt.cmb_encoder.setCurrentText("cpu")
        rt.cmb_cpu_profile.setCurrentIndex(rt.cmb_cpu_profile.findData(args.cpu_profile))
        rt.cmb_cpu_rate_mode.setCurrentIndex(rt.cmb_cpu_rate_mode.findData("crf"))
    else:
        rt.cmb_encoder.setCurrentText("nv")
        want = "native_d3d11" if args.backend == "native_d3d11" else "legacy_cuda"
        i = rt.cmb_nvidia_backend.findData(want)
        assert i >= 0, (want, [rt.cmb_nvidia_backend.itemData(k) for k in range(rt.cmb_nvidia_backend.count())])
        rt.cmb_nvidia_backend.setCurrentIndex(i)
    rt.cmb_resolution.setCurrentText("source")
    rt.cmb_update_rate.setCurrentText("Full")
    rt.edit_bitrate.setText("40M")
    rt.edit_output.setText(str(out_mp4))
    rt._user_edited_output = True
    options = rt._build_options_from_gui()
    options.update(start_frame=args.start, max_frames=args.frames, encoder=("cpu" if args.backend == "cpu" else "nv"))
    if args.rotation != "auto":
        options["rotation"] = args.rotation
    if args.quality:
        options["nvidia_quality"] = args.quality
    from PySide6.QtGui import QImage
    _orig_tap = rt._on_amd_gpu_preview_frame
    raw_seen = {"n": 0}
    def _save_raw(raw, w, h):
        raw_seen["n"] += 1
        if raw_seen["n"] in (2, 5):
            QImage(raw, int(w), int(h), int(w) * 4, QImage.Format_ARGB32).copy().save(
                str(args.out_dir / f"{name}_rawtap_{raw_seen['n']}.png"))
        return _orig_tap(raw, w, h)
    rt._on_amd_gpu_preview_frame = _save_raw
    win.resize(1700, 950)
    for _ in range(20):
        app.processEvents(); time.sleep(0.02)
    t_start[0] = time.time()
    rt._start_render(options)
    # diagnostics: does the legacy progress->preview chain fire?
    diag = {"progress": 0, "progress_with_ts": 0, "trigger": 0, "foreground": [], "build": 0, "gen": []}
    _op, _ot, _ob = rt._on_render_progress, rt._trigger_async_preview, rt._build_preview_qimage
    def _p(c, t, e, f, h):
        diag["progress"] += 1
        if isinstance(h, dict) and "ts" in h: diag["progress_with_ts"] += 1
        return _op(c, t, e, f, h)
    def _t(ts):
        diag["trigger"] += 1
        diag["foreground"].append(bool(rt._preview_is_foreground()))
        diag["gen"].append((rt._render_generation_id, rt._preview_generation_id))
        return _ot(ts)
    def _b(*a, **k):
        diag["build"] += 1
        return _ob(*a, **k)
    rt._on_render_progress, rt._trigger_async_preview, rt._build_preview_qimage = _p, _t, _b
    try:
        ctrl.signals.sig_render_progress.disconnect(_op)
        ctrl.signals.sig_render_progress.connect(_p)
    except Exception as exc:
        diag["rewire_error"] = repr(exc)
    began = False
    from PySide6.QtCore import QTimer
    def _dismiss_modal():  # the completion QMessageBox would otherwise block the harness loop
        w = QApplication.activeModalWidget()
        if w is not None:
            seen["modal_dismissed"] = seen.get("modal_dismissed", 0) + 1
            w.close()
    modal_timer = QTimer(); modal_timer.timeout.connect(_dismiss_modal); modal_timer.start(300)
    while time.time() - t_start[0] < 900:
        app.processEvents(); time.sleep(0.02)
        began = began or bool(rt._rendering)
        if result or (began and not rt._rendering):
            for _ in range(25):
                app.processEvents(); time.sleep(0.02)
            break
    result["wall_s"] = round(time.time() - t_start[0], 2)
    result["options"] = options
    result["diag"] = diag
    result["preview_seen"] = {**seen, "sizes": sorted(seen["sizes"])}
    def _j(v):
        try:
            json.dumps(v); return v
        except TypeError:
            return str(v)
    if isinstance(result.get("stats"), dict):
        result["stats"] = {k: _j(v) for k, v in result["stats"].items()}
    (args.out_dir / f"{name}_stats.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(f"[SHORT EXPORT] done: {json.dumps(result, default=str)[:2500]}", flush=True)
    return 0 if "error" not in result and out_mp4.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
