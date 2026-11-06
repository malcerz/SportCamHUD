"""Exercise real Qt/controller edits and source-only HUD rendering on the test clip."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import argparse
import json
import time
from datetime import timedelta
import threading
import numpy as np
from PIL import Image
from rtx_hud_matrix import pump, VIDEO, FIT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fit", action="store_true")
    ap.add_argument("--map-style", default="satellite")
    args = ap.parse_args()
    out = ROOT / "scratch/rtx_hud_p0" / ("gui_fit" if args.fit else "gui_gpmf")
    out.mkdir(parents=True, exist_ok=True)
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.prepared_native_hud import native_states
    from src.ffmpeg.nvidia_native_exporter import export_nvidia_native_d3d11
    from src.process_lifecycle import RenderProcessRegistry
    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    # Select the native Project renderer, without changing user's persisted settings.
    ctrl._is_nvidia_native_preview_active = lambda: True
    ctrl._on_files_selected([VIDEO], "", FIT if args.fit else "")
    pump(app, lambda: ctrl.export_readiness_state()[0] == "ready")
    assert bool(ctrl.telemetry.fit_data) == args.fit
    assert len(ctrl.telemetry.gps_track) >= 2
    ctrl._on_reset_layout()
    pump(app, lambda: ctrl.export_readiness_state()[0] == "ready")
    assert not ctrl.layout["indicators"]
    initial = ctrl._prepared_hud_provider
    received = []
    ctrl.signals.sig_preview_frame_ready.connect(lambda image: received.append({
        "model": image.text("SportCamHUD.hud_provider"),
        "values": bool(getattr(ctrl, "_last_preview_hud_data", None))}))
    changes = []
    # Restrict map preparation to the actual short export interval, avoiding a full-route prefetch.
    start = initial.frame(0)["target_dt"]
    ctrl._project_map_window = lambda: (start, start + timedelta(seconds=8))
    for key in ["speed_text", "alt_text", "dist_text"] + (["fit_enhanced_speed_text"] if args.fit else []) + ["track_map"]:
        before = ctrl._prepared_hud_provider
        began = time.perf_counter()
        ctrl._on_stream_clicked(key)
        pump(app, lambda: ctrl.export_readiness_state()[0] == "ready", seconds=90)
        ctrl._render_preview(0)
        pump(app, lambda: not getattr(ctrl, "_preview_is_rendering", False), seconds=30)
        cfg = ctrl.layout["indicators"][key]
        assert cfg.get("source") == ("fit" if key.startswith("fit_") or (key == "track_map" and args.fit) else "gpmf")
        changes.append({"key":key, "elapsed_s":time.perf_counter()-began,
                        "same_provider":before is ctrl._prepared_hud_provider, "form":cfg.get("form"),
                        "source":cfg.get("source"), "gps_source":cfg.get("gps_source")})
    provider = ctrl._prepared_hud_provider
    assert all(change["same_provider"] for change in changes if change["key"] != "track_map")
    assert all(frame["model"] and frame["values"] for frame in received)
    if args.map_style:
        ctrl._on_property_changed("track_map", "map_style", args.map_style)
        pump(app, lambda: ctrl.export_readiness_state()[0] == "ready", seconds=90)
        provider = ctrl._prepared_hud_provider
    import pickle
    with (out/"provider.pickle").open("wb") as dest:
        pickle.dump(provider,dest)
    checkpoints = []
    renderer = NvidiaNativePreviewRenderer(ctrl.layout, prepared_hud_provider=provider)
    try:
        for index in (0, provider.frames//2, provider.frames-1):
            data = provider.frame(index)
            values = {key:data["indicator_values"].get(key) for key in ctrl.layout["indicators"] if key != "track_map"}
            renderer.set_telemetry_state(native_states(provider,index,1)[0])
            image = renderer.render_hud_qimage(0)
            assert image is not None and image.save(str(out/f"hud_{index}.png"))
            checkpoints.append(dict(frame=index, target_dt=str(data["target_dt"]), values=values))
    finally:
        renderer.close()
    cancel = threading.Event()
    watchdog = threading.Timer(60,cancel.set)
    holder = {}
    preview_count = [0]
    def preview(buf,w,h,*rest):
        preview_count[0] += 1
        if preview_count[0] == 1:
            Image.frombuffer("RGBA",(w,h),bytes(buf),"raw","BGRA",0,1).save(out/"rendering_preview.png")
    watchdog.start()
    try:
        assert export_nvidia_native_d3d11(input_files=[VIDEO], output_file=out/"export.mp4", layout=ctrl.layout,
            telemetry=ctrl.telemetry, video_timeline=provider.timeline, codec="hevc_main10", quality_profile="P1",
            video_bitrate="5M", target_fps=provider.fps, max_frames=240, start_frame=0,
            prepared_hud_provider=provider, cancel_event=cancel, active_process_holder=holder,
            enable_preview=True, on_preview_frame=preview, export_log_path=out/"export.log")
        assert holder["pipeline_stats"].completed_frames == 240
    finally:
        watchdog.cancel(); watchdog.join()
        registry=RenderProcessRegistry.get_instance()
        if registry.get_active_pids():
            registry.terminate_all_render_children()
    result = dict(status="PASS", fit=args.fit, gpmf_gps_points=len(ctrl.telemetry.gps_track),
                  received_frames=received, changes=changes, checkpoints=checkpoints,
                  rendering_preview_frames=preview_count[0], layout=ctrl.layout)
    (out/"result.json").write_text(json.dumps(result,indent=2,default=str),encoding="utf-8")
    print("GUI_CHECK_PASS", out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
