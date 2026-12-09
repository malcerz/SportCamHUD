"""Real export through the GUI controller (same path as the Export button).

Usage:
    python tools/generic_d3d11_real_export.py OUT_DIR --video V --fit F
        [--frames N] [--encoder generic|cpu] [--resolution source|1080p]
        [--bitrate 40M] [--rotation auto|0|180]

Writes OUT_DIR/export.mp4, OUT_DIR/export_stats.json and, for the generic
backend, OUT_DIR/generic_stats.json (SC_H_GENERIC_STATS_JSON).
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import signal
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from src.ffmpeg.generic_d3d11 import load_generic_dll
    load_generic_dll()
except Exception as e:
    print(f'[HARNESS] load_generic_dll preload notice: {e}', flush=True)


def _collect_run_owned_temp_dirs(ctrl) -> set[Path]:
    """Capture generation directories created by THIS controller instance only.

    Never enumerates global TEMP so historical user directories cannot be touched.
    """
    owned: set[Path] = set()
    if ctrl is None:
        return owned
    for attr in ("_prepared_hud_provider", "_prepared_hud_export_provider", "_preview_previous_hud_provider"):
        prov = getattr(ctrl, attr, None)
        for p_attr in ("generation_dir", "dir_path", "root", "_dir"):
            val = getattr(prov, p_attr, None) if prov is not None else None
            if val:
                try:
                    owned.add(Path(val).resolve())
                except Exception:
                    pass
    return owned


def finalize_harness_session(app, ctrl, win, owned_temp_dirs: set[Path] | None = None, cancel_timeout_s: float = 15.0) -> None:
    """Safely shut down workers, Qt widgets, and ONLY run-owned TEMP resources."""
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    import shiboken6

    tracked = set(owned_temp_dirs or ())
    tracked.update(_collect_run_owned_temp_dirs(ctrl))

    # 1. If a render worker is still running (timeout / exception / SIGTERM), request cancel first.
    worker = getattr(ctrl, "render_worker_thread", None) if ctrl is not None else None
    if worker is not None and worker.is_alive():
        print("[REAL EXPORT CLEANUP] Stopping active render worker...", flush=True)
        try:
            from src.render_progress import RenderCancelReason, RenderCancelRequest
            ctrl.signals.sig_render_cancel_requested.emit(RenderCancelRequest(
                generation_id=int(getattr(ctrl, "_active_render_generation_id", 0) or 0),
                reason=RenderCancelReason.USER_CANCEL,
                source="HARNESS_CLEANUP",
            ))
        except Exception:
            pass
        try:
            from src.ffmpeg.generic_d3d11 import _lib as _tg_lib
            if _tg_lib is not None and hasattr(_tg_lib, "sc_h_generic_pipeline_cancel"):
                _tg_lib.sc_h_generic_pipeline_cancel()
        except Exception:
            pass
        deadline = time.monotonic() + cancel_timeout_s
        while worker.is_alive() and time.monotonic() < deadline:
            try:
                app.processEvents()
            except Exception:
                pass
            time.sleep(0.05)

    # 2. Ensure any active background HUD preparation finishes before releasing directories.
    try:
        from src.prepared_hud_process import wait_for_preparations
        wait_for_preparations(cancel_timeout_s)
    except Exception:
        pass

    # 3. Close window and drain controller-owned temporary resources.
    if win is not None:
        try:
            win.close()
        except Exception as exc:
            print(f"[REAL EXPORT CLEANUP] win.close notice: {exc}", flush=True)
    if ctrl is not None and hasattr(ctrl, "cleanup_temporary_resources"):
        try:
            ctrl.cleanup_temporary_resources()
        except Exception as exc:
            print(f"[REAL EXPORT CLEANUP] cleanup_temporary_resources notice: {exc}", flush=True)
    try:
        from src.ffmpeg.intel_native_exporter import clear_hud_data_store
        clear_hud_data_store()
    except Exception:
        pass

    # 4. Tear down Qt widgets cleanly so mmap/file handles release before final sweep.
    if win is not None:
        try:
            if shiboken6.isValid(win):
                shiboken6.delete(win)
        except Exception:
            pass
    try:
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QTimer.singleShot(0, app.quit)
        app.exec()
    except Exception:
        pass
    gc.collect()

    # 5. Re-run clear_hud_data_store() once handles are dropped, and remove ONLY dirs owned by this run.
    try:
        from src.ffmpeg.intel_native_exporter import clear_hud_data_store
        clear_hud_data_store()
    except Exception:
        pass
    import shutil
    for p in sorted(tracked):
        if p.is_dir():
            try:
                shutil.rmtree(p)
                print(f"[REAL EXPORT CLEANUP] Removed run-owned temp dir: {p}", flush=True)
            except Exception as exc:
                print(f"[REAL EXPORT CLEANUP] Warning keeping locked temp dir {p}: {exc}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--video", required=True)
    ap.add_argument("--fit", required=True)
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--encoder", default="generic")
    ap.add_argument("--resolution", default="source")
    ap.add_argument("--bitrate", default="40M")
    ap.add_argument("--rotation", default="auto")
    ap.add_argument("--layout", default="")
    ap.add_argument("--profile", choices=("", "fast", "balanced", "quality"), default="")
    ap.add_argument("--preview", choices=("on", "off"), default="on")
    ap.add_argument("--capture-preview", action="store_true")
    ap.add_argument("--hud-resolution", default="")
    ap.add_argument("--nvidia-backend", default="",
                    help="GUI NVIDIA backend value, e.g. legacy_cuda (FFmpeg CUDA) or native_d3d11")
    ap.add_argument("--nvidia-quality", default="")
    ap.add_argument("--nvidia-codec", default="",
                    help="GUI NVIDIA codec value: av1, hevc_main10, h264 or hevc_sdr (default: layout/GUI setting)")
    ap.add_argument("--intel-codec", default="",
                    help="GUI Intel codec value, e.g. hevc, hevc_sdr, h264")
    ap.add_argument("--amd-hdr-mode", default="", choices=("", "preserve_hlg", "tonemap_sdr"),
                    help="GUI 'Tryb HDR' value for HLG sources on AMD Native (default: layout/GUI setting)")
    ap.add_argument("--generic-adapter", default="",
                    help="GUI Generic GPU adapter selector ('auto', 'NVIDIA Quadro P400', 'Intel UHD Graphics 730', LUID, etc.)")
    ap.add_argument("--timeout", type=float, default=3600)
    ap.add_argument("--cancel-at-frame", type=int, default=0,
                    help="send the GUI cancel request (as the Cancel button) once this frame is reported")
    ap.add_argument("--restart-frames", type=int, default=0,
                    help="after the cancelled export, start a second export of N frames in the same session")
    ap.add_argument("--toggle-preview", default="",
                    help="comma list like off@200,on@600: flip the GUI preview checkbox when the export reaches that frame")
    ap.add_argument("--grab-gui-at", type=int, default=0,
                    help="at this export frame show the window (use QT_QPA_PLATFORM=offscreen), save gui_window.png and "
                         "preview-label metrics, open and close the full-screen preview")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = (args.out_dir / "export.mp4").resolve()
    if out_mp4.exists():
        raise SystemExit(f"{out_mp4} exists; use a fresh OUT_DIR")
    from src.sc_h_env import sc_h_env, sc_h_env_has, sc_h_env_set
    if not sc_h_env_has("GENERIC_STATS_JSON"):
        sc_h_env_set("GENERIC_STATS_JSON", str((args.out_dir / "generic_stats.json").resolve()))

    sys.argv[0] = sys.executable
    from PySide6.QtWidgets import QApplication, QMessageBox
    from src.gui.qt.controller import AppController
    from src.gui.qt.i18n import install_language
    from src.gui.qt.main_window import MainWindow

    t_boot = time.time()
    app = QApplication.instance() or QApplication([])
    install_language(app)
    # MainWindow shows a MODAL QMessageBox on a render error (correct for a user, who clicks OK).  An unattended
    # harness would block in that dialog forever (P2.G root cause of the "hang after a failed export"): record the
    # dialog text instead and let the run finish with the error.
    gui_dialogs: list = []

    def _record_dialog(kind):
        def _f(parent, title, text, *a, **k):
            gui_dialogs.append({"kind": kind, "title": str(title), "text": str(text)[:500]})
            print(f"[REAL EXPORT] GUI {kind} dialog (suppressed in harness): {title}: {str(text)[:200]}", flush=True)
            return QMessageBox.StandardButton.Ok
        return staticmethod(_f)
    QMessageBox.critical = _record_dialog("critical")
    QMessageBox.warning = _record_dialog("warning")
    QMessageBox.information = _record_dialog("information")
    ctrl = AppController()
    win = MainWindow()
    owned_temp_dirs: set[Path] = set()
    prev_sigterm = None

    def _on_signal(signum, _frame):
        raise KeyboardInterrupt(f"Signal {signum} received")

    try:
        if hasattr(signal, "SIGTERM"):
            prev_sigterm = signal.signal(signal.SIGTERM, _on_signal)
    except Exception:
        prev_sigterm = None

    try:
        win.set_controller(ctrl)
        win._render_tab.chk_hud_preview.setChecked(args.preview == "on")
        if args.profile:
            if hasattr(win._render_tab, "cmb_generic_profile"):
                idx = {"fast": 0, "balanced": 1, "quality": 2}.get(args.profile, 1)
                win._render_tab.cmb_generic_profile.setCurrentIndex(idx)
            if hasattr(win._render_tab, "cmb_encoder_profile"):
                idx = {"fast": 0, "balanced": 1, "quality": 2}.get(args.profile, 1)
                win._render_tab.cmb_encoder_profile.setCurrentIndex(idx)
        if args.layout:
            from src.gui.layout_manager import normalize_layout
            ctrl.layout = normalize_layout(Path(args.layout).resolve(), 1280, 720)
            ctrl._working_layout_active = True
            ctrl._explicit_layout_override = True
        ctrl._on_files_selected([args.video], "", args.fit)
        t0 = time.time()
        while time.time() - t0 < 600:
            app.processEvents()
            time.sleep(0.05)
            owned_temp_dirs.update(_collect_run_owned_temp_dirs(ctrl))
            if ctrl.export_readiness_state()[0] == "ready":
                break
        readiness = ctrl.export_readiness_state()
        print(f"[REAL EXPORT] readiness={readiness} load_s={time.time() - t0:.1f}", flush=True)
        if readiness[0] != "ready":
            raise RuntimeError(f"Export readiness timeout/error after {time.time() - t0:.1f}s: {readiness}")

        layout_json = json.dumps(ctrl.layout, sort_keys=True, default=str, ensure_ascii=False)
        result: dict = {"readiness": str(readiness), "load_s": round(time.time() - t0, 2),
                        "layout_sha256": hashlib.sha256(layout_json.encode("utf-8")).hexdigest()}

        def on_finished(stats, output):
            result["stats"] = stats
            result["output"] = str(output)

        def on_error(msg):
            result["error"] = str(msg)

        def on_stopped():
            if "stats" not in result:
                result["stats"] = {"state": "stopped"}
            if "output" not in result:
                result["output"] = str(out_mp4)

        ctrl.signals.sig_render_finished.connect(on_finished)
        ctrl.signals.sig_render_stopped.connect(on_stopped)
        ctrl.signals.sig_error.connect(on_error)
        last_progress = [0.0]
        preview_times: list = []

        toggles = []
        for item in [s for s in args.toggle_preview.split(",") if s.strip()]:
            state, frame = item.split("@")
            toggles.append([state.strip().lower() == "on", int(frame), False])
        toggle_log: list = []
        gui_grab: dict = {}

        def grab_gui() -> None:
            rt = win._render_tab
            win.tabs.setCurrentWidget(rt)
            win.resize(1600, 1000)
            win.show()
            for _ in range(20):
                app.processEvents()
                time.sleep(0.02)
            lbl = rt.hud_preview_label
            pm = lbl.pixmap()
            pw, ph = (pm.width(), pm.height()) if pm is not None and not pm.isNull() else (0, 0)
            cr = lbl.contentsRect()
            gui_grab.update({
                "label_size": [lbl.width(), lbl.height()], "contents": [cr.width(), cr.height()],
                "displayed_pixmap": [pw, ph], "displayed_aspect": round(pw / ph, 4) if ph else None,
                "source_aspect": round(16 / 9, 4), "fit_enabled": bool(getattr(lbl, "_fit", False)),
                "fits_inside_label": bool(pw <= cr.width() and ph <= cr.height()),
                "label_visible": bool(lbl.isVisible()), "stats_text": rt.lbl_stats.text()[:200]})
            win.grab().save(str(args.out_dir / "gui_window.png"))
            lbl.grab().save(str(args.out_dir / "gui_preview_label.png"))
            try_fullscreen()
            print(f"[REAL EXPORT] GUI grab {json.dumps(gui_grab)}", flush=True)

        def try_fullscreen() -> None:
            """Open the export preview full screen once it shows a frame, grab it, close it (P10.53B)."""
            lbl = win._render_tab.hud_preview_label
            if gui_grab.get("fullscreen_closed") is not None:
                return
            source = getattr(lbl, "_source", None)
            if source is None or source.isNull():
                gui_grab["fullscreen_pending"] = gui_grab.get("fullscreen_pending", 0) + 1
                return
            lbl.showFullscreen()
            t_fs = time.monotonic()
            while time.monotonic() - t_fs < 0.4:
                app.processEvents()
                time.sleep(0.02)
            gui_grab["fullscreen_opened"] = lbl._fullscreen is not None
            view = getattr(lbl, "_fullscreen_view", None)
            if view is not None:
                vpm = view.pixmap()
                gui_grab["fullscreen_view_size"] = [view.width(), view.height()]
                gui_grab["fullscreen_pixmap"] = ([vpm.width(), vpm.height()]
                                                 if vpm is not None and not vpm.isNull() else [0, 0])
                gui_grab["fullscreen_source"] = [source.width(), source.height()]
                view.grab().save(str(args.out_dir / "gui_preview_fullscreen.png"))
            lbl.closeFullscreen()
            app.processEvents()
            gui_grab["fullscreen_closed"] = lbl._fullscreen is None
            print(f"[REAL EXPORT] fullscreen {json.dumps(gui_grab)}", flush=True)

        def on_progress(*a):
            now = time.time()
            if args.grab_gui_at and not gui_grab and isinstance(a[0], int) and a[0] >= args.grab_gui_at:
                gui_grab["started"] = True  # processEvents() inside grab_gui re-enters this slot
                grab_gui()
            elif gui_grab.get("fullscreen_pending") and not gui_grab.get("_fs_busy"):
                gui_grab["_fs_busy"] = True
                try:
                    try_fullscreen()
                finally:
                    gui_grab["_fs_busy"] = False
            for tg_item in toggles:
                if not tg_item[2] and isinstance(a[0], int) and a[0] >= tg_item[1]:
                    tg_item[2] = True
                    win._render_tab.chk_hud_preview.setChecked(tg_item[0])
                    toggle_log.append({"state": "on" if tg_item[0] else "off", "frame": a[0], "t": round(now - t_start, 3)})
                    print(f"[REAL EXPORT] preview checkbox -> {'on' if tg_item[0] else 'off'} at frame {a[0]}", flush=True)
            if (args.cancel_at_frame and "cancel_requested_at" not in result and isinstance(a[0], int)
                    and a[0] >= args.cancel_at_frame):
                from src.render_progress import RenderCancelReason, RenderCancelRequest
                result["cancel_requested_at"] = {"frame": a[0], "t": round(now - t_start, 3)}
                print(f"[REAL EXPORT] cancel requested at frame {a[0]}", flush=True)
                ctrl.signals.sig_render_cancel_requested.emit(RenderCancelRequest(
                    generation_id=int(getattr(ctrl, "_active_render_generation_id", 0) or 0),
                    reason=RenderCancelReason.USER_CANCEL, source="GUI_BUTTON"))
            if now - last_progress[0] >= 0.5:
                last_progress[0] = now
                print(f"[REAL EXPORT PROGRESS] t={now - t_start:.1f}s {a[:4]}", flush=True)

        ctrl.signals.sig_render_progress.connect(on_progress)
        options = {
            "encoder": args.encoder,
            "resolution": args.resolution,
            "rotation": args.rotation,
            "update_rate": "Full",
            "bitrate": args.bitrate,
            "output": str(out_mp4),
            "max_frames": args.frames,
        }
        if args.frames and args.frames > 0:
            # Intel/AMD Native exporters honour the frame limit through SC_H_MAX_FRAMES / TELEM_MAX_FRAMES;
            # options["max_frames"] alone is ignored by them (P10.47).
            sc_h_env_set("MAX_FRAMES", str(int(args.frames)))
        if args.profile:
            options["encoder_profile"] = args.profile
            if str(args.encoder).strip().lower() == "cpu":
                # The CPU path reads cpu_profile (default "quality"), not encoder_profile (P10.47).
                options["cpu_profile"] = args.profile
                if hasattr(win._render_tab, "cmb_cpu_profile"):
                    win._render_tab.cmb_cpu_profile.setCurrentIndex(
                        {"fast": 0, "balanced": 1, "quality": 2}.get(args.profile, 1))
            if str(args.encoder).strip().lower() in ("amd", "amd_native"):
                # AMD Native reads amd_encoder_quality (GUI: cmb_amd_quality), not encoder_profile;
                # without this the layout's saved quality silently replaces --profile.
                options["amd_encoder_quality"] = args.profile.upper()
        if args.amd_hdr_mode:
            options["amd_hdr_mode"] = args.amd_hdr_mode
        if args.hud_resolution:
            options["hud_resolution_scale"] = args.hud_resolution
        if args.nvidia_quality:
            options["nvidia_quality"] = args.nvidia_quality
        if args.nvidia_backend:
            options["nvidia_backend"] = args.nvidia_backend
        if args.nvidia_codec:
            options["nvidia_codec"] = args.nvidia_codec
        if args.intel_codec:
            options["intel_codec"] = args.intel_codec
        elif str(args.encoder).strip().lower() == "intel":
            options["intel_codec"] = "hevc"
        if args.generic_adapter:
            options["generic_adapter"] = args.generic_adapter
            options["generic_adapter_label"] = args.generic_adapter
        t_start = time.time()
        result["render_start_epoch"] = t_start
        if hasattr(win, "_render_tab"):
            orig_on_frame = win._render_tab._on_amd_gpu_preview_frame
            def capture_preview_frame(raw, width, height):
                preview_times.append(time.time())
                if args.capture_preview:
                    path = args.out_dir / "preview_first.bgra"
                    if not path.exists():
                        try:
                            path.write_bytes(raw)
                        except Exception:
                            pass
                return orig_on_frame(raw, width, height)
            win._render_tab._on_amd_gpu_preview_frame = capture_preview_frame
            def _on_sig_preview(payload):
                if isinstance(payload, tuple) and len(payload) >= 5 and payload[1] == "intel_tap":
                    preview_times.append(time.time())
                    if args.capture_preview:
                        path = args.out_dir / "preview_first.bgra"
                        if not path.exists():
                            try:
                                path.write_bytes(bytes(payload[2]))
                            except Exception:
                                pass
            win._render_tab.signals.sig_export_preview_ready.connect(_on_sig_preview)
            win._render_tab._start_render(options)
        else:
            ctrl.signals.sig_render_requested.emit(options)
        timed_out = False
        while "stats" not in result and "error" not in result:
            if time.time() - t_start >= args.timeout:
                timed_out = True
                break
            app.processEvents()
            time.sleep(0.05)
            owned_temp_dirs.update(_collect_run_owned_temp_dirs(ctrl))
            worker = getattr(ctrl, "render_worker_thread", None)
            if worker is not None and not worker.is_alive() and (time.time() - t_start > 1.5):
                if "stats" not in result:
                    result["stats"] = {"state": "worker_exited"}
                if "output" not in result:
                    result["output"] = str(out_mp4)
                break
            if "cancel_requested_at" in result and time.time() - t_start > 2 and (worker is None or not worker.is_alive()):
                result["cancelled_worker_exited_s"] = round(time.time() - t_start, 3)
                break
        if timed_out and "stats" not in result and "error" not in result:
            result["timed_out"] = True
            result["error"] = f"Render timeout after {args.timeout}s"
        for _ in range(10):
            app.processEvents()
            time.sleep(0.05)
        if hasattr(win, "_render_tab"):
            snap = getattr(win._render_tab, "_last_power_snapshot", None)
            if snap is not None:
                result["power_stats"] = snap
                print(f"[POWER STATS FROM SNAPSHOT] {snap}", flush=True)
            elif getattr(win._render_tab, "_power_monitor", None) is not None:
                try:
                    p_stats = win._render_tab._power_monitor.stop()
                    result["power_stats"] = p_stats
                    print(f"[POWER MONITOR] {p_stats}", flush=True)
                except Exception:
                    pass
        worker = getattr(ctrl, "render_worker_thread", None)
        if preview_times:
            gaps = sorted(b - a for a, b in zip(preview_times, preview_times[1:]))
            span = preview_times[-1] - preview_times[0]
            result["preview_timing"] = {
                "frames": len(preview_times), "first_after_request_s": round(preview_times[0] - t_start, 3),
                "updates_per_s": round((len(preview_times) - 1) / span, 3) if span > 0 and len(preview_times) > 1 else None,
                "interval_median_s": round(gaps[len(gaps) // 2], 4) if gaps else None,
                "interval_max_s": round(gaps[-1], 4) if gaps else None}
        if toggle_log:
            result["preview_toggles"] = toggle_log
            result["preview_frame_times_rel_s"] = [round(x - t_start, 2) for x in preview_times]
        if gui_grab:
            result["gui_grab"] = gui_grab
        result["gui_error_dialogs"] = gui_dialogs
        result["render_worker_alive_at_end"] = bool(worker is not None and worker.is_alive())
        result["wall_s"] = round(time.time() - t_start, 2)
        result["boot_to_end_s"] = round(time.time() - t_boot, 2)
        result["options"] = options

        def _jsonable(v):
            try:
                json.dumps(v)
                return v
            except TypeError:
                return str(v)

        stats = result.get("stats")
        if isinstance(stats, dict):
            result["stats"] = {k: _jsonable(v) for k, v in stats.items()}
        gen_stats_p = Path(sc_h_env("GENERIC_STATS_JSON", "") or "")
        if gen_stats_p.exists():
            try:
                result["generic_stats"] = json.loads(gen_stats_p.read_text(encoding="utf-8"))
            except Exception:
                pass
        (args.out_dir / "export_stats.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        print(f"[REAL EXPORT] done: {json.dumps(result, default=str)[:1500]}", flush=True)
        if args.cancel_at_frame and args.restart_frames:
            # Restart after cancel: second export from the same controller, like pressing Export again.
            cancelled_ok = "cancel_requested_at" in result and not result["render_worker_alive_at_end"]
            restart_mp4 = (args.out_dir / "restart.mp4").resolve()
            args.cancel_at_frame = 0
            for k in ("stats", "error"):
                result.pop(k, None)
            sc_h_env_set("GENERIC_STATS_JSON", str((args.out_dir / "restart_generic_stats.json").resolve()))
            restart_opts = dict(options, output=str(restart_mp4), max_frames=args.restart_frames)
            sc_h_env_set("MAX_FRAMES", str(int(args.restart_frames)))  # Native exporters read the limit from env
            t_start = time.time()
            # Exercise the same GUI lifecycle as the Export button, including a
            # fresh power monitor and preview session after cancellation.
            if hasattr(win, "_render_tab"):
                win._render_tab._start_render(restart_opts)
            else:
                ctrl.signals.sig_render_requested.emit(restart_opts)
            while "stats" not in result and "error" not in result:
                if time.time() - t_start >= args.timeout:
                    result["error"] = f"Restart render timeout after {args.timeout}s"
                    break
                app.processEvents()
                time.sleep(0.05)
                owned_temp_dirs.update(_collect_run_owned_temp_dirs(ctrl))
            restart = {"options": restart_opts, "wall_s": round(time.time() - t_start, 2),
                       "error": result.get("error"), "output_exists": restart_mp4.exists(),
                       "stats": {k: _jsonable(v) for k, v in (result.get("stats") or {}).items()}}
            (args.out_dir / "restart_stats.json").write_text(json.dumps(restart, indent=2, default=str), encoding="utf-8")
            print(f"[REAL EXPORT] restart done: {json.dumps(restart, default=str)[:1500]}", flush=True)
            return 0 if cancelled_ok and restart["error"] is None and restart["output_exists"] else 1
        if args.cancel_at_frame:
            return 0 if "cancel_requested_at" in result and not result["render_worker_alive_at_end"] else 1
        return 0 if "error" not in result and out_mp4.exists() else 1
    finally:
        if prev_sigterm is not None:
            try:
                signal.signal(signal.SIGTERM, prev_sigterm)
            except Exception:
                pass
        finalize_harness_session(app, ctrl, win, owned_temp_dirs=owned_temp_dirs)


if __name__ == "__main__":
    sys.exit(main())
