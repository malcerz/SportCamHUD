"""Real-controller preview continuity measurement (NVIDIA native preview, RTX).

Drives the production AppController/MainWindow like the GUI does (add / remove / restyle an indicator while a project is
loaded) and records EVERY preview frame emitted through `sig_preview_frame_ready` with a timestamp. For each action it
checks, per frame, whether every previously active indicator is still present (pixel difference against a video-only
reference frame inside the indicator's bounding box) and measures the time to the first correct frame.

    python tools/rtx_hud_gui_continuity.py [--fit] [--out DIR]
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import argparse
import json
import time
from datetime import timedelta
import numpy as np
from rtx_hud_matrix import VIDEO, FIT

THRESH = 12          # per-channel difference regarded as "HUD pixel"
KEEP_RATIO = 0.80    # a pre-existing indicator counts as present when >= 80 % of its reference pixels are present


def to_array(image):
    from PySide6.QtGui import QImage
    image = image.convertToFormat(QImage.Format_RGBA8888)
    w, h = image.width(), image.height()
    data = np.frombuffer(bytes(image.constBits()), dtype=np.uint8).reshape(h, image.bytesPerLine() // 4, 4)[:, :w, :3]
    return data.astype(np.int16)


def hud_pixels(frame, video, box):
    x0, y0, x1, y1 = box
    region = np.abs(frame[y0:y1, x0:x1] - video[y0:y1, x0:x1]).max(axis=2) > THRESH
    return int(region.sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fit", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    out = args.out or ROOT / "scratch/rtx_hud_p0" / ("continuity_fit" if args.fit else "continuity_gpmf")
    out.mkdir(parents=True, exist_ok=True)
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    ctrl._is_nvidia_native_preview_active = lambda: True

    frames = []          # (t, array)
    state = {"boxes": {}, "size": (1, 1)}
    ctrl.signals.sig_preview_frame_ready.connect(lambda image: frames.append((time.perf_counter(), to_array(image))))

    def on_boxes(boxes, w, h):
        state["boxes"] = dict(boxes)
        state["size"] = (w, h)
    ctrl.signals.sig_bboxes_ready.connect(on_boxes)

    def pump_until(predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            time.sleep(0.005)
        return False

    def settle(seconds=120, quiet=0.8):
        """Ready, no render in flight and no new frame for `quiet` seconds."""
        pump_until(lambda: ctrl.export_readiness_state()[0] == "ready" and not getattr(ctrl, "_preview_is_rendering", False), seconds)
        last = len(frames)
        stamp = time.monotonic()
        while time.monotonic() - stamp < quiet:
            app.processEvents()
            time.sleep(0.005)
            if len(frames) != last:
                last, stamp = len(frames), time.monotonic()

    ctrl._on_files_selected([VIDEO], "", FIT if args.fit else "")
    pump_until(lambda: ctrl.export_readiness_state()[0] == "ready", 180)
    ctrl._on_reset_layout()
    settle()
    initial = ctrl._prepared_hud_provider
    start = initial.frame(0)["target_dt"]
    ctrl._project_map_window = lambda: (start, start + timedelta(seconds=8))   # no full-route prefetch
    ctrl._render_preview(0)
    settle()
    assert frames, "no preview frame for the empty project"
    video = frames[-1][1]
    Image = __import__("PIL.Image", fromlist=["Image"])
    Image.fromarray(video.astype(np.uint8)).save(out / "video_only.png")

    def box_in_frame(key, frame):
        boxes, (sw, sh) = state["boxes"], state["size"]
        if key not in boxes:
            return None
        x0, y0, x1, y1 = [float(v) for v in boxes[key][:4]]
        h, w = frame.shape[:2]
        sx, sy = w / max(sw, 1), h / max(sh, 1)
        return (max(int(x0 * sx) - 2, 0), max(int(y0 * sy) - 2, 0), min(int(x1 * sx) + 2, w), min(int(y1 * sy) + 2, h))

    active = []
    results = []

    def footprint(frame):
        return np.abs(frame - video).max(axis=2) > THRESH

    def run_action(name, action, new_key=None, removed_key=None, restyled_key=None):
        """Continuity is judged on pixels: HUD pixels that are identical in the frame before the action and in the final
        frame after it belong to indicators that must stay visible in EVERY frame emitted in between."""
        settle()
        before = frames[-1][1]
        first = len(frames)
        started = time.perf_counter()
        action()
        settle(seconds=150)
        final = frames[-1][1] if len(frames) > first else before
        before_fp, final_fp = footprint(before), footprint(final)
        unchanged = np.abs(before - final).max(axis=2) <= THRESH
        kept_mask = before_fp & final_fp & unchanged        # existing indicators that did not change
        new_mask = final_fp & ~before_fp & ~kept_mask       # appeared with the action
        kept_px, new_px = int(kept_mask.sum()), int(new_mask.sum())
        timeline, vanish_frames, first_correct, absent_time, prev_t = [], 0, None, 0.0, started
        for t, frame in frames[first:]:
            same = np.abs(frame - final).max(axis=2) <= THRESH
            kept_ratio = float((same & kept_mask).sum() / kept_px) if kept_px else 1.0
            new_ratio = float((same & new_mask).sum() / new_px) if new_px else 1.0
            missing = kept_ratio < KEEP_RATIO
            if missing:
                vanish_frames += 1
                absent_time += t - prev_t
            if first_correct is None and not missing and new_ratio >= KEEP_RATIO:
                first_correct = t - started
            prev_t = t
            timeline.append(dict(t_ms=round((t - started) * 1000, 1), kept_ratio=round(kept_ratio, 3), new_ratio=round(new_ratio, 3)))
        # frames with an empty HUD (nothing but video) are the user-visible "all indicators vanished" symptom
        empty_frames = sum(1 for _, f in frames[first:] if kept_px and int((footprint(f) & kept_mask).sum()) == 0)
        row = dict(action=name, fit=args.fit, active_before=list(active), frames_emitted=len(frames) - first,
                   kept_pixels=kept_px, new_pixels=new_px, vanish_frames=vanish_frames, empty_hud_frames=empty_frames,
                   existing_ever_missing=bool(vanish_frames),
                   time_to_first_correct_frame_ms=None if first_correct is None else round(first_correct * 1000, 1),
                   timeline=timeline)
        row["metric_valid"] = (kept_px > 0 or not active) and (new_px > 0 or new_key is None)
        results.append(row)
        Image.fromarray(final.astype(np.uint8)).save(out / f"after_{len(results):02d}_{name}.png")
        print(f"[CONTINUITY] {name}: frames={row['frames_emitted']} kept_px={kept_px} new_px={new_px} vanish={vanish_frames} "
              f"empty={empty_frames} first_correct_ms={row['time_to_first_correct_frame_ms']} valid={row['metric_valid']}", flush=True)

    def add(key):
        def go():
            ctrl._on_stream_clicked(key)
        return go

    sequence = ["speed_text", "alt_text", "dist_text"] + (["fit_enhanced_speed_text"] if args.fit else []) + ["track_map"]
    for key in sequence:
        run_action(f"add_{key}", add(key), new_key=key)
        active.append(key)
    removed = "alt_text"
    run_action(f"remove_{removed}", lambda: ctrl._on_delete_indicator(removed), removed_key=removed)
    active.remove(removed)
    styled = "dist_text"
    size = float(ctrl.layout["indicators"][styled].get("size", 20) or 20)
    run_action(f"restyle_{styled}_size", lambda: ctrl._on_property_changed(styled, "size", round(size * 1.15, 2)), restyled_key=styled)

    # Burst: several indicators added within ~100 ms of each other (rapid clicking), while a preview render is in flight.
    burst = ["iso_text", "exposure_text"]   # GPMF-sourced, visible at frame 0 (FIT starts 4m43s after the video)

    def burst_action():
        for key in burst:
            ctrl._on_stream_clicked(key)
            pump_until(lambda: False, 0.05)

    run_action("burst_" + "_".join(burst), burst_action, new_key=burst[-1])
    active.extend(burst)

    bad = [r for r in results if r["existing_ever_missing"] or r["time_to_first_correct_frame_ms"] is None or not r["metric_valid"]]
    summary = dict(status="PASS" if not bad else "FAIL", fit=args.fit, video=VIDEO, fit_file=FIT if args.fit else "",
                   keep_ratio=KEEP_RATIO, threshold=THRESH, scenarios=results,
                   frame_size=list(frames[-1][1].shape[:2]))
    (out / "continuity.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("CONTINUITY_" + summary["status"], out, flush=True)
    return 0 if not bad else 1


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.exit(rc)
