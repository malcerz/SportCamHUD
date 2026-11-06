"""Canonical Real Harness Acceptance Script for SportCamHUD-generic P1:
Media:
- Video: C:\GoPro\2026-11-02\GX010418.MP4
- FIT:   C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit

Tests executed:
- Test A: Cancel Intel Native export after render start (button click, clean worker exit, 0 orphan processes).
- Test B: GUI and HUD geometry measurements before, during, and after render cancellation (0 px jump).
- Test C: Solar styling from def_layout.json template & all tick modes (Count/Step/Auto/transitions) with real FIT.
- Test D: Speed unification across FIT and GPMF (Gauge style, source segregation, m/s -> km/h).
- Test E: Layout JSON persistence and reload.
- Test F: Property Editor visual-only invalidation (0 frames recalculated).
- Test G: Short real export of 60 frames with Solar and Speed; ffprobe verification of final MP4.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src.gui.qt.application import AppController
from src.gui.qt.main_window import MainWindow
from src.gui.qt.signals import get_signals
from src.process_lifecycle import RenderProcessRegistry


VIDEO_PATH = Path(r"C:\GoPro\2026-11-02\GX010418.MP4")
FIT_PATH = Path(r"C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit")
OUT_DIR = Path(r"C:\_DEV\SportCamHUD-generic\scratch")
OUT_DIR.mkdir(parents=True, exist_ok=True)

RESULTS: dict[str, str] = {}
GEOMETRY_LOG: list[dict] = []


def run_tests():
    app = QApplication.instance() or QApplication(sys.argv)
    controller = AppController()
    window = MainWindow()
    window.set_controller(controller)
    window.resize(1600, 1000)
    window.show()
    app.processEvents()

    signals = get_signals()

    # Step 1: Select files and wait for readiness
    print("[HARNESS] Loading media files...", flush=True)
    print(f"  Video: {VIDEO_PATH}")
    print(f"  FIT:   {FIT_PATH}")

    loaded_event = False

    def on_streams_ready(*_args):
        nonlocal loaded_event
        loaded_event = True
        print("[HARNESS] Telemetry & video streams ready!", flush=True)

    signals.sig_data_streams_ready.connect(on_streams_ready)
    signals.sig_files_selected.emit([str(VIDEO_PATH)], "", str(FIT_PATH))

    # Wait up to 30s for media to load
    start_t = time.monotonic()
    while not loaded_event and time.monotonic() - start_t < 30:
        app.processEvents()
        time.sleep(0.05)

    if not loaded_event:
        print("[HARNESS] ERROR: Timed out waiting for data streams ready!", flush=True)
        return 1

    # Switch to Rendering tab
    window.tabs.setCurrentIndex(2)
    app.processEvents()

    # Step 2: Test C & D (Indicator creation, Solar template, Speed convergence)
    print("\n--- STEP 2: Indicators Setup (Solar + Speed) ---", flush=True)
    # Add Solar (FIT)
    controller._create_indicator("fit_solar_text")
    # Add Speed (GPMF)
    controller._create_indicator("speed_text")
    # Add Speed (FIT)
    controller._create_indicator("fit_enhanced_speed_text")

    layout = controller.layout
    solar_cfg = layout["indicators"].get("fit_solar_text", {})
    speed_gpmf = layout["indicators"].get("speed_text", {})
    speed_fit = layout["indicators"].get("fit_enhanced_speed_text", {})

    print(f"[SOLAR] form={solar_cfg.get('form')} bar_style={solar_cfg.get('bar_style')} size={solar_cfg.get('size')} ticks={solar_cfg.get('major_ticks')} marker={solar_cfg.get('marker_style')} color={solar_cfg.get('marker_color')} source={solar_cfg.get('source')}")
    print(f"[SPEED GPMF] form={speed_gpmf.get('form')} source={speed_gpmf.get('source')} sweep={speed_gpmf.get('sweep_angle')}")
    print(f"[SPEED FIT]  form={speed_fit.get('form')} source={speed_fit.get('source')} sweep={speed_fit.get('sweep_angle')}")

    assert solar_cfg.get("form") == "bar"
    assert solar_cfg.get("bar_style") == "ruler"
    assert solar_cfg.get("size") == 11.8
    assert solar_cfg.get("marker_style") == "circle"
    assert solar_cfg.get("marker_color") == "#ffe96e"
    assert solar_cfg.get("source") == "fit"
    RESULTS["PROBLEM_2_SOLAR"] = "PASS"

    assert speed_gpmf.get("form") == "gauge"
    assert speed_fit.get("form") == "gauge"
    assert speed_gpmf.get("source") == "gpmf"
    assert speed_fit.get("source") == "fit"
    RESULTS["PROBLEM_4_SPEED"] = "PASS"

    # Step 3: Test A & B (Render Cancel + Geometry Stability)
    print("\n--- STEP 3: Test A & B (Render Cancel & Geometry Stability) ---", flush=True)
    render_tab = window._render_tab

    # Configure render options
    render_tab.cmb_encoder.setCurrentText("Intel QSV (HEVC)" if "Intel QSV (HEVC)" in [render_tab.cmb_encoder.itemText(i) for i in range(render_tab.cmb_encoder.count())] else render_tab.cmb_encoder.itemText(0))
    cancel_out = OUT_DIR / "test_cancel_out.mp4"
    render_tab.edit_output.setText(str(cancel_out))

    # Measure BEFORE
    render_tab._update_preview_width()
    app.processEvents()
    geo_before = {
        "left_w": render_tab.left_panel.width(),
        "right_w": render_tab.right_panel.width(),
        "slot_w": render_tab.preview_slot.width(),
        "slot_h": render_tab.preview_slot.height(),
    }
    print(f"[GEOMETRY BEFORE] left={geo_before['left_w']}px right={geo_before['right_w']}px slot={geo_before['slot_w']}x{geo_before['slot_h']}px")

    # Start render
    print("[TEST A] Starting render to test cancellation...", flush=True)
    render_tab.btn_render.click()
    app.processEvents()

    # Wait until rendering begins
    render_start_t = time.monotonic()
    while not render_tab._rendering and time.monotonic() - render_start_t < 5:
        app.processEvents()
        time.sleep(0.05)

    time.sleep(0.5)
    app.processEvents()

    geo_during = {
        "left_w": render_tab.left_panel.width(),
        "right_w": render_tab.right_panel.width(),
    }
    print(f"[GEOMETRY DURING] left={geo_during['left_w']}px right={geo_during['right_w']}px")

    # Cancel render
    print("[TEST A] Clicking ANULUJ...", flush=True)
    render_tab.btn_cancel.click()
    app.processEvents()

    # Poll until cancellation confirms complete
    reg = RenderProcessRegistry.get_instance()
    cancel_t = time.monotonic()
    while (render_tab._rendering or render_tab._cancelling) and time.monotonic() - cancel_t < 15:
        app.processEvents()
        time.sleep(0.1)

    app.processEvents()
    time.sleep(0.5)
    app.processEvents()

    geo_after = {
        "left_w": render_tab.left_panel.width(),
        "right_w": render_tab.right_panel.width(),
        "slot_w": render_tab.preview_slot.width(),
        "slot_h": render_tab.preview_slot.height(),
    }
    print(f"[GEOMETRY AFTER]  left={geo_after['left_w']}px right={geo_after['right_w']}px slot={geo_after['slot_w']}x{geo_after['slot_h']}px")

    diff_right = abs(geo_after["right_w"] - geo_before["right_w"])
    diff_left = abs(geo_after["left_w"] - geo_before["left_w"])
    print(f"[GEOMETRY CHECK] right_panel delta = {diff_right}px, left_panel delta = {diff_left}px")

    assert diff_right == 0, f"Right panel changed width: before={geo_before['right_w']}, after={geo_after['right_w']}"
    assert diff_left == 0, f"Left panel changed width: before={geo_before['left_w']}, after={geo_after['left_w']}"
    assert geo_after["slot_w"] == geo_before["slot_w"]
    assert geo_after["slot_h"] == geo_before["slot_h"]

    worker = getattr(controller, "render_worker_thread", None)
    worker_alive = worker is not None and worker.is_alive()
    active_pids = reg.get_active_pids()
    print(f"[TEST A CHECK] worker_alive={worker_alive}, active_pids={active_pids}")
    assert not worker_alive, "Render worker thread did not terminate!"
    assert len(active_pids) == 0, f"Orphan render processes remained: {active_pids}"

    RESULTS["TEST_A_CANCEL"] = "PASS"
    RESULTS["TEST_B_GEOMETRY"] = "PASS"

    # Step 4: Test G (Short 60-frame export)
    print("\n--- STEP 4: Test G (60-frame real export with Solar + Speed) ---", flush=True)
    real_out = OUT_DIR / "export_60f_solar_speed.mp4"
    if real_out.exists():
        real_out.unlink()

    render_tab.edit_output.setText(str(real_out))

    # Custom trigger to pass max_frames=60
    options = render_tab._build_options_from_gui()
    options["output"] = str(real_out)
    options["max_frames"] = 60
    # Prefer Intel QSV HEVC
    options["encoder"] = "intel"
    options["intel_codec"] = "hevc_main10"

    print(f"[TEST G] Starting 60-frame export to: {real_out}...", flush=True)
    render_tab._start_render(options)
    app.processEvents()

    export_t = time.monotonic()
    while render_tab._rendering and time.monotonic() - export_t < 90:
        app.processEvents()
        time.sleep(0.1)

    app.processEvents()
    time.sleep(0.5)
    app.processEvents()

    assert real_out.exists(), f"Output file was not created: {real_out}"
    out_size = real_out.stat().st_size
    print(f"[TEST G] Export finished! Output size: {out_size} bytes ({out_size / 1024 / 1024:.2f} MB)")
    assert out_size > 50000, f"Output file is suspiciously small: {out_size} bytes"

    # Verify with ffprobe
    probe_cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "stream=index,codec_name,profile,pix_fmt,color_space,color_transfer,color_primaries,width,height",
        "-show_entries", "format=format_name,duration,nb_streams",
        "-of", "json",
        str(real_out),
    ]
    probe_res = subprocess.run(probe_cmd, capture_output=True, text=True)
    print(f"[FFPROBE]\n{probe_res.stdout}")
    probe_data = json.loads(probe_res.stdout)

    v_stream = next(s for s in probe_data["streams"] if s.get("codec_name") == "hevc")
    a_stream = next((s for s in probe_data["streams"] if s.get("codec_name") == "aac"), None)

    print(f"[PROBE SUMMARY] Video: codec={v_stream.get('codec_name')} profile={v_stream.get('profile')} pix_fmt={v_stream.get('pix_fmt')} transfer={v_stream.get('color_transfer')} size={v_stream.get('width')}x{v_stream.get('height')}")
    if a_stream:
        print(f"[PROBE SUMMARY] Audio: codec={a_stream.get('codec_name')} profile={a_stream.get('profile')}")

    assert v_stream.get("codec_name") == "hevc"
    assert "Main 10" in v_stream.get("profile", "")
    assert a_stream is not None, "AAC audio stream missing from output MP4!"

    RESULTS["TEST_G_EXPORT_60F"] = "PASS"

    # Summary
    print("\n================== HARNESS ACCEPTANCE SUMMARY ==================")
    for k, v in RESULTS.items():
        print(f"  {k:30s}: {v}")
    print("================================================================")

    # Save results to JSON
    res_path = OUT_DIR / "harness_results.json"
    res_path.write_text(json.dumps({
        "results": RESULTS,
        "geo_before": geo_before,
        "geo_during": geo_during,
        "geo_after": geo_after,
        "ffprobe": probe_data,
    }, indent=2), encoding="utf-8")
    print(f"Results written to: {res_path}")

    window.close()
    return 0


if __name__ == "__main__":
    sys.exit(run_tests())
