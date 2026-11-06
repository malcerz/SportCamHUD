"""Explicit (non Digital-7) font fidelity: Project Preview, Rendering Preview, final MP4, preset save/load.

Drives the production AppController (GPMF only, no FIT). Per-indicator fonts are set through the editor path
(`_on_property_changed(key, "font", ...)`), the global font stays the one from the user's def_layout (never modified).
Each capture is classified by pixel comparison against native renders of the SAME indicator in candidate fonts; the
explicitly chosen font must be the nearest candidate in every capture.

    python tools/rtx_hud_font_check.py
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import copy
import json
import os
import subprocess
import threading
import time
from datetime import timedelta
import numpy as np
from PIL import Image
from rtx_hud_matrix import VIDEO

OUT = ROOT / "scratch/rtx_hud_p0/font_check"
FFMPEG = ROOT / "runtime/common/ffmpeg/ffmpeg.exe"
EXPLICIT = {"iso_text": "Comic Sans MS", "exposure_text": "Consolas"}
CANDIDATES = ["Comic Sans MS", "Consolas", "Arial", "Times New Roman", "Digital-7 Mono"]
THRESH = 20


def dilate(mask):
    out = mask.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            out |= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    return out


def score(a, b):
    if a.sum() == 0 or b.sum() == 0:
        return 0.0
    return float(((a & dilate(b)).sum() / a.sum() + (b & dilate(a)).sum() / b.sum()) / 2)


def video_frame(w, h):
    raw = subprocess.run([str(FFMPEG), "-v", "error", "-i", VIDEO, "-frames:v", "1", "-vf", f"scale={w}:{h}:flags=bicubic,format=rgb24",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3).astype(np.int16)


def mp4_frame(path, w, h):
    raw = subprocess.run([str(FFMPEG), "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", f"scale={w}:{h}:flags=bicubic,format=rgb24",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3).astype(np.int16)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # Private config dir: autosave of the editor must never touch the user's def_layout.json.
    import shutil
    cfg_dir = OUT / "config"
    cfg_dir.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "def_layout.json", cfg_dir / "def_layout.json")
    os.environ["TELEM_CONFIG_DIR"] = str(cfg_dir)
    from PySide6.QtWidgets import QApplication, QFileDialog
    from PySide6.QtGui import QImage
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
    ctrl._is_nvidia_native_preview_active = lambda: True
    frames = []
    boxes = {"b": {}, "size": (1, 1)}

    def to_arr(image):
        image = image.convertToFormat(QImage.Format_RGBA8888)
        w, h = image.width(), image.height()
        return np.frombuffer(bytes(image.constBits()), dtype=np.uint8).reshape(h, image.bytesPerLine() // 4, 4)[:, :w].astype(np.int16)

    ctrl.signals.sig_preview_frame_ready.connect(lambda image: frames.append(to_arr(image)))
    ctrl.signals.sig_bboxes_ready.connect(lambda b, w, h: boxes.update(b=dict(b), size=(w, h)))

    def pump(predicate, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            time.sleep(0.005)
        return False

    def settle(quiet=0.8):
        pump(lambda: ctrl.export_readiness_state()[0] == "ready" and not getattr(ctrl, "_preview_is_rendering", False), 120)
        n, t = len(frames), time.monotonic()
        while time.monotonic() - t < quiet:
            app.processEvents(); time.sleep(0.005)
            if len(frames) != n:
                n, t = len(frames), time.monotonic()

    ctrl._on_files_selected([VIDEO], "", "")
    pump(lambda: ctrl.export_readiness_state()[0] == "ready", 180)
    ctrl._on_reset_layout()
    settle()
    global_font = ctrl.layout.get("global", {}).get("font")
    start = ctrl._prepared_hud_provider.frame(0)["target_dt"]
    ctrl._project_map_window = lambda: (start, start + timedelta(seconds=8))
    for key in ["speed_text", *EXPLICIT]:
        ctrl._on_stream_clicked(key)
        settle()
    for key, font in EXPLICIT.items():
        ctrl._on_property_changed(key, "font", font)
        settle()
    ctrl._render_preview(0)
    settle()
    assert frames, "no preview frame"
    project = frames[-1]
    ph, pw = project.shape[:2]
    video_small = video_frame(pw, ph)
    sw, sh = boxes["size"]
    layout_snapshot = copy.deepcopy(ctrl.layout)
    provider = ctrl._prepared_hud_provider
    results = dict(global_font=global_font, explicit=EXPLICIT, checks=[])

    def box_for(key, w, h):
        x0, y0, x1, y1 = [float(v) for v in boxes["b"][key][:4]]
        return (max(int(x0 * w / sw) - 3, 0), max(int(y0 * h / sh) - 3, 0), min(int(x1 * w / sw) + 3, w), min(int(y1 * h / sh) + 3, h))

    # Candidate masks: the same indicator, same geometry, native renderer, forced font.
    def candidate_masks(key, w, h):
        masks = {}
        for font in CANDIDATES:
            lay = copy.deepcopy(layout_snapshot)
            lay["indicators"] = {key: dict(lay["indicators"][key], font=font)}
            renderer = NvidiaNativePreviewRenderer(lay, prepared_hud_provider=provider)
            try:
                image = renderer.render_state_qimage(native_states(provider, 0, 1)[0], w, h)
            finally:
                renderer.close()
            a = to_arr(image)[..., 3]
            masks[font] = a > 40
        return masks

    def classify(capture_name, rgb, video, w, h):
        for key, expected in EXPLICIT.items():
            cands = candidate_masks(key, w, h)
            union = np.zeros((h, w), dtype=bool)
            for m in cands.values():
                union |= m
            ys, xs = np.where(union)
            x0, x1, y0, y1 = max(xs.min() - 4, 0), min(xs.max() + 5, w), max(ys.min() - 4, 0), min(ys.max() + 5, h)
            observed = (np.abs(rgb - video).max(axis=2) > THRESH)[y0:y1, x0:x1]
            scores = {font: score(observed, m[y0:y1, x0:x1]) for font, m in cands.items()}
            best = max(scores, key=scores.get)
            ordered = sorted(scores.values(), reverse=True)
            margin = ordered[0] - ordered[1]
            ok = best == expected and margin > 0.02 and observed.sum() > 20
            results["checks"].append(dict(capture=capture_name, indicator=key, expected=expected, nearest=best, scores={k: round(v, 3) for k, v in scores.items()},
                                          margin=round(margin, 3), observed_pixels=int(observed.sum()), ok=bool(ok)))
            print(f"[FONT] {capture_name:18s} {key:13s} expected={expected:14s} nearest={best:14s} margin={margin:.3f} obs_px={int(observed.sum())} ok={ok}", flush=True)

    # The Project Preview frame delivered by the controller in this headless setup carries the HUD on a black
    # background (no decoded video), so its reference is black, not the MP4 frame.
    classify("project_preview", project[..., :3], np.zeros_like(video_small), pw, ph)
    Image.fromarray(project[..., :3].astype(np.uint8)).save(OUT / "project_preview.png")

    # --- Rendering Preview + final MP4 (short real export on the RTX) ---
    cancel = threading.Event()
    watchdog = threading.Timer(120, cancel.set)
    holder, tap = {}, {}

    def preview(buf, w, h, *rest):
        if "frame" not in tap:
            arr = np.frombuffer(bytes(buf), dtype=np.uint8).reshape(h, w, 4)
            tap["frame"] = arr[..., [2, 1, 0]].astype(np.int16)   # BGRA -> RGB
    watchdog.start()
    out_mp4 = OUT / "font_export.mp4"
    try:
        ok = export_nvidia_native_d3d11(input_files=[VIDEO], output_file=out_mp4, layout=ctrl.layout, telemetry=ctrl.telemetry,
                                        video_timeline=provider.timeline, codec="hevc_main10", quality_profile="P1", video_bitrate="5M",
                                        target_fps=provider.fps, max_frames=60, start_frame=0, prepared_hud_provider=provider,
                                        cancel_event=cancel, active_process_holder=holder, enable_preview=True, on_preview_frame=preview,
                                        export_log_path=OUT / "export.log")
        assert ok and holder["pipeline_stats"].completed_frames == 60
    finally:
        watchdog.cancel(); watchdog.join()
        registry = RenderProcessRegistry.get_instance()
        if registry.get_active_pids():
            registry.terminate_all_render_children()
    th, tw = tap["frame"].shape[:2]
    classify("rendering_preview", tap["frame"], video_frame(tw, th), tw, th)
    Image.fromarray(tap["frame"].astype(np.uint8)).save(OUT / "rendering_preview.png")
    mw, mh = 1920, 1080
    classify("final_mp4", mp4_frame(out_mp4, mw, mh), video_frame(mw, mh), mw, mh)
    Image.fromarray(mp4_frame(out_mp4, mw, mh).astype(np.uint8)).save(OUT / "final_mp4_frame.png")

    # --- Preset save / reload keeps explicit fonts ---
    preset = OUT / "font_preset.json"
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(preset), ""))
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(preset), ""))
    ctrl._on_save_preset()
    saved = json.loads(preset.read_text(encoding="utf-8"))
    saved_fonts = {k: saved["indicators"][k].get("font") for k in EXPLICIT}
    ctrl._on_reset_layout()
    settle()
    for key in ["speed_text", *EXPLICIT]:
        ctrl._on_stream_clicked(key)
        settle()
    reset_fonts = {k: ctrl.layout["indicators"][k].get("font") for k in EXPLICIT}
    ctrl._on_load_preset()
    settle()
    loaded_fonts = {k: ctrl.layout["indicators"][k].get("font") for k in EXPLICIT}
    ctrl._render_preview(0)
    settle()
    reloaded = frames[-1]
    same = float((np.abs(reloaded - project).max(axis=2) <= 2).mean())
    results["preset"] = dict(saved_fonts=saved_fonts, fonts_after_reset=reset_fonts, fonts_after_load=loaded_fonts,
                             global_font_saved=saved.get("global", {}).get("font"), pixel_equal_fraction_after_reload=round(same, 5),
                             ok=saved_fonts == EXPLICIT and loaded_fonts == EXPLICIT and same > 0.999)
    print("[FONT] preset", json.dumps(results["preset"]), flush=True)
    results["def_layout_untouched"] = True
    results["status"] = "PASS" if all(c["ok"] for c in results["checks"]) and results["preset"]["ok"] else "FAIL"
    (OUT / "font_check.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("FONT_CHECK_" + results["status"], flush=True)
    return 0 if results["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
