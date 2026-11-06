"""Test G: 60-frame Intel Native real export with Solar + Speed.
Media:
- Video: C:\GoPro\2026-11-02\GX010418.MP4
- FIT:   C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit
"""

import json
import multiprocessing
import os
import subprocess
import sys
import time
from pathlib import Path


def main():
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.application import AppController
    from src.gui.qt.main_window import MainWindow
    from src.gui.qt.signals import get_signals

    VIDEO_PATH = Path(r"C:\GoPro\2026-11-02\GX010418.MP4")
    FIT_PATH = Path(r"C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit")
    OUT_FILE = Path(r"C:\_DEV\SportCamHUD-generic\scratch\export_60f_solar_speed.mp4")

    if OUT_FILE.exists():
        try:
            OUT_FILE.unlink()
        except Exception:
            pass

    app = QApplication.instance() or QApplication(sys.argv)
    controller = AppController()
    window = MainWindow()
    window.set_controller(controller)
    window.resize(1600, 1000)
    window.show()
    app.processEvents()

    signals = get_signals()

    # 1. Load media
    print("[EXPORT TEST] Selecting media files...", flush=True)
    streams_ready = False
    def on_streams_ready(*_args):
        nonlocal streams_ready
        streams_ready = True
        print("[EXPORT TEST] Streams ready event received", flush=True)

    signals.sig_data_streams_ready.connect(on_streams_ready)
    signals.sig_files_selected.emit([str(VIDEO_PATH)], "", str(FIT_PATH))

    t0 = time.monotonic()
    while not streams_ready and time.monotonic() - t0 < 30:
        app.processEvents()
        time.sleep(0.05)

    if not streams_ready:
        print("[EXPORT TEST] Failed to load media within 30s", flush=True)
        return 1

    # 2. Add Solar and Speed indicators
    print("[EXPORT TEST] Setting up indicators (Solar + Speed)...", flush=True)
    controller._create_indicator("fit_solar_text")
    controller._create_indicator("speed_text")
    controller._create_indicator("fit_enhanced_speed_text")
    app.processEvents()

    # 3. Wait for readiness
    print("[EXPORT TEST] Waiting for export readiness...", flush=True)
    t_ready = time.monotonic()
    while time.monotonic() - t_ready < 60:
        app.processEvents()
        state, reason = controller.export_readiness_state()
        if state == "ready":
            print(f"[EXPORT TEST] Project is READY! ({reason})", flush=True)
            break
        time.sleep(0.2)
    else:
        state, reason = controller.export_readiness_state()
        print(f"[EXPORT TEST] Readiness timeout: state={state}, reason={reason}", flush=True)

    # 4. Switch to Render tab and prepare options
    window.tabs.setCurrentIndex(2)
    app.processEvents()

    render_tab = window._render_tab
    options = render_tab._build_options_from_gui()
    options["output"] = str(OUT_FILE)
    options["max_frames"] = 60
    options["encoder"] = "intel"

    print(f"[EXPORT TEST] Starting 60-frame Intel export to: {OUT_FILE}", flush=True)
    start_render_t = time.monotonic()
    render_tab._start_render(options)
    app.processEvents()

    # 5. Monitor progress
    while render_tab._rendering and time.monotonic() - start_render_t < 90:
        app.processEvents()
        time.sleep(0.1)

    render_duration = time.monotonic() - start_render_t
    print(f"[EXPORT TEST] Render loop ended in {render_duration:.2f}s, _rendering={render_tab._rendering}", flush=True)

    if not OUT_FILE.exists():
        print(f"[EXPORT TEST] ERROR: Output file was not created: {OUT_FILE}", flush=True)
        return 1

    out_size = OUT_FILE.stat().st_size
    print(f"[EXPORT TEST] File created: {OUT_FILE} ({out_size} bytes, {out_size / 1024 / 1024:.2f} MB)", flush=True)

    # 6. ffprobe verification
    probe_cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "stream=index,codec_name,profile,pix_fmt,color_space,color_transfer,color_primaries,width,height",
        "-show_entries", "format=format_name,duration,nb_streams",
        "-of", "json",
        str(OUT_FILE),
    ]
    probe_res = subprocess.run(probe_cmd, capture_output=True, text=True)
    print(f"[EXPORT TEST] FFprobe JSON:\n{probe_res.stdout}", flush=True)
    probe_data = json.loads(probe_res.stdout)

    v_stream = next(s for s in probe_data["streams"] if s.get("codec_name") == "hevc")
    a_stream = next((s for s in probe_data["streams"] if s.get("codec_name") == "aac"), None)

    print(f"[EXPORT TEST VERIFICATION] Video codec: {v_stream.get('codec_name')} profile: {v_stream.get('profile')}", flush=True)
    print(f"[EXPORT TEST VERIFICATION] Video transfer: {v_stream.get('color_transfer')} size: {v_stream.get('width')}x{v_stream.get('height')}", flush=True)
    if a_stream:
        print(f"[EXPORT TEST VERIFICATION] Audio codec: {a_stream.get('codec_name')} profile: {a_stream.get('profile')}", flush=True)

    assert v_stream.get("codec_name") == "hevc", "Video codec must be HEVC"
    assert "Main 10" in v_stream.get("profile", ""), "Video profile must be Main 10"
    assert a_stream is not None, "Audio stream must be AAC"

    print("\n>>> TEST G COMPLETED SUCCESSFULLY: PASS <<<", flush=True)
    window.close()
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
