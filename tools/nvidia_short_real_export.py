"""Short real NVIDIA Native export through the GUI controller (same path as the Export button).

Usage:
    python tools/nvidia_short_real_export.py OUT_DIR [--start S] [--frames N]

Loads D:\\GoPro\\2026-08-31\\GX010239.MP4 + 2026-10-20_15-04-03.fit (the golden-frame
fixture pairing), exports N frames from frame S with encoder "nv", writes the render
stats (FPS) to OUT_DIR/export_stats.json and leaves the MP4 in OUT_DIR.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

VIDEO = r"D:\GoPro\2026-08-31\GX010239.MP4"
FIT = r"D:\GoPro\2026-08-31\2026-10-20_15-04-03.fit"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--layout", type=Path)
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--start", type=int, default=3536)
    ap.add_argument("--frames", type=int, default=150)
    ap.add_argument("--video", action="append", help="source MP4, repeatable for multi-clip (default: golden-frame fixture)")
    ap.add_argument("--fit", default=FIT, help="FIT file paired with --video (empty string = no FIT, GPMF only)")
    ap.add_argument("--log", type=Path,
                    help="copy of the export log. The GUI always writes its log beside the MP4 "
                         "(OUT_DIR/nvidia_short_export.log, src.export_log.export_log_path) and resets any "
                         "_export_log_path passed in; that file is copied here after the export.")
    ap.add_argument("--encoder", default="nv", choices=["nv", "generic"], help="GUI Encoder entry")
    ap.add_argument("--backend", default="native_d3d11", help="GUI 'Backend NVIDIA' value (nv encoder only)")
    ap.add_argument("--codec", default="hevc_main10")
    ap.add_argument("--quality", default="P1")
    ap.add_argument("--resolution", default="source", help="GUI resolution (e.g. source, 1080p, 1440p, 2160p)")
    ap.add_argument("--bitrate", default="40M")
    ap.add_argument("--preview", action="store_true", help="enable the GPU preview tap like the GUI checkbox")
    ap.add_argument("--legacy-desc-abi", action="store_true",
                    help="A/B only: feed a pre-2026-10-29 DLL (800-byte TelemIndicatorDesc). New fields are "
                         "appended at struct ends, so the first 800 bytes keep the old layout.")
    args = ap.parse_args()
    if args.legacy_desc_abi:
        import ctypes
        import src.ffmpeg.nvidia_config as nc
        orig_load = nc.load_native_pipeline

        def load_legacy(*a, **kw):
            dll = orig_load(*a, **kw)
            orig_set = dll.sc_h_nvenc_set_indicators

            def set_indicators(handle, arr, count):
                stride = ctypes.sizeof(nc.ScHIndicatorDesc)
                raw = ctypes.string_at(ctypes.addressof(arr), stride * count)
                packed = b"".join(raw[i * stride:i * stride + 800] for i in range(count))
                buf = ctypes.create_string_buffer(packed, len(packed))
                return orig_set(handle, ctypes.cast(buf, ctypes.POINTER(nc.ScHIndicatorDesc)), count)

            dll.sc_h_nvenc_set_indicators = set_indicators
            return dll

        nc.load_native_pipeline = load_legacy
        import src.ffmpeg.nvidia_native_exporter as nexp
        nexp.load_native_pipeline = load_legacy
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = (args.out_dir / "nvidia_short_export.mp4").resolve()
    # AppController persists session layout / export settings / preferences under APPDATA and
    # LOCALAPPDATA: run on an isolated copy so the user's real files are never written.
    sys.path.insert(0, str(PROJECT_ROOT / "tools"))
    from user_data_isolation import isolate_user_dirs
    isolate_user_dirs(args.out_dir / "userdata")

    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    ctrl._on_files_selected(args.video or [VIDEO], "", args.fit)
    t0 = time.time()
    while time.time() - t0 < 120:
        app.processEvents()
        time.sleep(0.05)
        if ctrl.export_readiness_state()[0] == "ready":
            break
    if args.layout:
        ctrl.layout = json.loads(args.layout.read_text(encoding="utf-8"))
        ctrl.layout_mgr.layout = ctrl.layout
        ctrl._commit_indicator_set_change("harness_layout")
        deadline = time.time() + 120
        while ctrl.export_readiness_state()[0] != "ready" and time.time() < deadline:
            app.processEvents()
            time.sleep(.05)
    if ctrl.export_readiness_state()[0] != "ready":
        raise RuntimeError(f"Project is not ready: {ctrl.export_readiness_state()}")
    from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators, build_map_indicator_desc
    descriptors = build_canonical_indicators(ctrl.layout)
    map_desc = build_map_indicator_desc(ctrl.layout)
    if map_desc:
        descriptors.append(map_desc)
    actual = [{"key": bytes(d.key).split(b"\0", 1)[0].decode(), "type": int(d.type)} for d in descriptors]
    for item in actual:
        item["source"] = ctrl.layout.get("indicators", {}).get(item["key"], {}).get("source", "auto")
    (args.out_dir / "actual_indicators.json").write_text(json.dumps(actual, indent=2), encoding="utf-8")
    print(f"[SHORT EXPORT] readiness={ctrl.export_readiness_state()}", flush=True)

    result: dict = {}

    def on_finished(stats, output):
        result["stats"] = stats
        result["output"] = str(output)

    def on_error(msg):
        result["error"] = str(msg)

    ctrl.signals.sig_render_finished.connect(on_finished)
    ctrl.signals.sig_error.connect(on_error)
    options = {
        "encoder": args.encoder,
        "nvidia_backend": args.backend,
        "nvidia_codec": args.codec,
        "nvidia_quality": args.quality,
        "resolution": args.resolution,
        "rotation": "auto",
        "update_rate": "Full",
        "bitrate": args.bitrate,
        "output": str(out_mp4),
        "start_frame": args.start,
        "max_frames": args.frames,
    }
    preview ={"frames": 0, "w": 0, "h": 0}
    if args.preview:
        # Same options the GUI sets in RenderTab._on_render when the HUD preview checkbox is on.
        def on_preview(buf, w, h):
            preview["frames"] += 1
            preview["w"], preview["h"] = int(w), int(h)
            if preview["frames"] == 1:
                (args.out_dir / "preview_first.bgra").write_bytes(bytes(buf))

        options["hud_preview"] = True
        options["_gui_hud_preview_checkbox"] = True
        if args.encoder == "generic":
            from src.ffmpeg.generic_preview import GenericNativePreviewTap
            options["_generic_preview_session"] = GenericNativePreviewTap(
                on_frame=on_preview, width=960, height=540, target_fps=2.0, rotation=0, enabled=True)
        else:
            options["_nvidia_preview_counters"] = {"polled": 0, "emitted": 0, "received": 0, "displayed": 0}
            options["_nvidia_preview_tap"] = lambda buf, w, h, s, f, pts: on_preview(buf, w, h)
    # NVML power monitor, as RenderTab._on_render creates it for non-AMD backends.
    from src.monitoring.nvml_monitor import NvmlPowerMonitor
    monitor = NvmlPowerMonitor()
    options["_power_monitor"] = monitor
    if monitor.active:
        monitor.start()
    t_start = time.time()
    ctrl.signals.sig_render_requested.emit(options)
    while time.time() - t_start < args.timeout and not result:
        app.processEvents()
        time.sleep(0.05)
    if not result:
        ctrl.signals.sig_render_cancel_requested.emit()
        cancel_deadline = time.time() + 30
        while not result and time.time() < cancel_deadline:
            app.processEvents()
            time.sleep(.05)
        result["error"] = "export timeout; cancellation requested"
    result["wall_s"] = round(time.time() - t_start, 2)
    result["actual_indicators"] = actual
    result["options"] = {k: v for k, v in options.items() if not k.startswith("_")}
    result["preview"] = preview
    monitor_active = bool(monitor.active)
    try:
        monitor.stop()
    except Exception:
        pass
    result["nvml"] = {"active": monitor_active, "gpu": getattr(monitor, "gpu_name", ""),
                      "avg_w": round(monitor.avg_w, 2), "max_w": round(monitor.max_w, 2),
                      "energy_wh": round(monitor.energy_wh, 4), "samples": monitor.samples}

    def _jsonable(v):
        try:
            json.dumps(v)
            return v
        except TypeError:
            return str(v)

    stats = result.get("stats")
    if isinstance(stats, dict):
        result["stats"] = {k: _jsonable(v) for k, v in stats.items()}
    from src.export_log import export_log_path
    gui_log = Path(export_log_path(out_mp4, backend=args.encoder))
    result["export_log"] = str(gui_log) if gui_log.exists() else None
    if args.log:
        if gui_log.exists():
            import shutil
            args.log.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(gui_log, args.log)
            result["export_log_copy"] = str(args.log.resolve())
        else:
            result["export_log_copy"] = None
            print(f"[SHORT EXPORT] --log: no GUI export log at {gui_log}", flush=True)
    (args.out_dir / "export_stats.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"[SHORT EXPORT] done: {json.dumps(result)[:2000]}", flush=True)
    return 0 if "error" not in result and "stats" in result and out_mp4.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
