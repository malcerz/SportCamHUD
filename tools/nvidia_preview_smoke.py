"""NVIDIA Native preview smoke: same calls as preview_mixin, on the golden-fixture material.

Usage: python tools/nvidia_preview_smoke.py OUT_PNG [--time 120]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

VIDEO = r"D:\GoPro\2026-08-31\GX010239.MP4"
FIT = r"D:\GoPro\2026-08-31\2026-10-20_15-04-03.fit"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_png", type=Path)
    ap.add_argument("--time", type=float, default=120.0)
    ap.add_argument("--full", action="store_true", help="render at native 3840x2160 instead of 960x540")
    args = ap.parse_args()
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.prepared_native_hud import native_states

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    ctrl._on_files_selected([VIDEO], "", FIT)
    t0 = time.time()
    while time.time() - t0 < 120:
        app.processEvents()
        time.sleep(0.05)
        if ctrl.export_readiness_state()[0] == "ready" and getattr(ctrl, "_prepared_hud_provider", None) is not None:
            break
    provider = getattr(ctrl, "_prepared_hud_provider", None)
    if provider is None:
        print("[PREVIEW SMOKE] FAIL: no prepared provider", flush=True)
        return 1
    r = NvidiaNativePreviewRenderer(layout=ctrl.layout, telemetry=ctrl.telemetry, prepared_hud_provider=provider)
    st = native_states(provider, int(round(args.time * provider.fps)), 1)[0]
    r.initialize()  # set_telemetry_state is ignored before the lazy init (GUI sets it every frame)
    r.set_telemetry_state(st)
    times = []
    img = None
    for _ in range(5):
        t1 = time.perf_counter()
        img = r.render_hud_qimage(0, 0, 0) if args.full else r.render_hud_qimage(0, 960, 540)
        times.append((time.perf_counter() - t1) * 1000.0)
    r.close()
    ok = img is not None and not img.isNull()
    if ok:
        args.out_png.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(args.out_png))
    print(f"[PREVIEW SMOKE] {'PASS' if ok else 'FAIL'} size={None if not ok else (img.width(), img.height())} "
          f"ms={[round(t, 1) for t in times]}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
