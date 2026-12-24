import os
import sys
import time
import json
import hashlib
import threading
import subprocess
from pathlib import Path
import numpy as np
from PIL import Image
import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(_REPO_ROOT)
sys.path.insert(0, _REPO_ROOT)

from src.runtime_paths import (
    detect_nvidia_gpu_model,
    is_nvidia_p400_detected,
    get_nvidia_native_dll,
    get_nvidia_native_p400_dll,
)
import src.ffmpeg.nvidia_config as nc
from src.ffmpeg.displaymatrix import verify_rotation_180_displaymatrix


def test_p400_auto_detection_and_paths():
    """Verify automatic detection of Quadro P400 and RTX variant fallback."""
    os.environ.pop("SC_H_NVENC_DLL_OVERRIDE", None)
    os.environ.pop("SC_H_NVENC_VARIANT", None)
    os.environ.pop("TELEM_NVENC_DLL_OVERRIDE", None)
    os.environ.pop("TELEM_NVENC_VARIANT", None)

    model = detect_nvidia_gpu_model()
    print(f"\n[DETECTED GPU] Model: {model}")
    import pytest as _pytest
    if "p400" not in model.lower(): _pytest.skip(f"Quadro P400 hardware not present (detected: {model})")
    assert is_nvidia_p400_detected() is True

    # Check canonical DLL path
    dll_path = get_nvidia_native_dll()
    assert dll_path.name == "sc_h_nvenc_p400.dll"
    assert dll_path.exists(), f"DLL not found: {dll_path}"

    # Check native availability
    avail, msg = nc.is_nvidia_native_available()
    assert avail is True, f"Native not available: {msg}"

    # Check RTX fallback capability without affecting P400
    os.environ["SC_H_NVENC_VARIANT"] = "rtx"
    rtx_dll = get_nvidia_native_dll()
    assert rtx_dll.name == "sc_h_nvenc_native.dll"
    os.environ.pop("SC_H_NVENC_VARIANT", None)


def test_cuda_fallback_selectable():
    """Verify that NVIDIA CUDA remains accessible as fallback option in GUI."""
    from src.ffmpeg.backend_capabilities import validate_backend_available
    available, reason = validate_backend_available("nvidia")
    if not available:
        pytest.skip(f"NVIDIA hardware required: {reason}")
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.tabs.render_tab import RenderTab

    app = QApplication.instance() or QApplication([])
    tab = RenderTab()
    tab._populate_nvidia_backends()

    backend_data = [tab.cmb_nvidia_backend.itemData(i) for i in range(tab.cmb_nvidia_backend.count())]
    print(f"\n[NVIDIA BACKENDS POPULATED] {backend_data}")
    assert "native_d3d11" in backend_data, "NVIDIA Native D3D11 missing from backends"
    assert "legacy_cuda" in backend_data, "NVIDIA CUDA missing from backends"
    assert tab.cmb_nvidia_backend.itemData(0) == "native_d3d11", "Native D3D11 should be default (index 0)"
    tab.close()
    app.processEvents()


def test_p400_native_export_and_preview_2fps():
    """Verify 4K HEVC Main10 export, 2 FPS preview tap, audio copy, and displaymatrix on 180-deg clip."""
    os.environ.pop("SC_H_NVENC_DLL_OVERRIDE", None)
    os.environ.pop("SC_H_NVENC_VARIANT", None)
    os.environ.pop("TELEM_NVENC_DLL_OVERRIDE", None)
    os.environ.pop("TELEM_NVENC_VARIANT", None)

    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)

    try:
        video_path = r"D:\GoPro\2026-08-31\GX010239.MP4"
        import pytest as _pytest
        if not os.path.isfile(video_path): _pytest.skip("Real GoPro dataset not available on this machine")
        fit_path = r"D:\GoPro\2026-08-31\2026-08-31_15-03-33.fit"
        out_path = Path(os.path.join(_REPO_ROOT, "scratch", "test_integ_p400_180.mp4"))
        tmp_path = out_path.with_name(out_path.stem + ".tmp.mp4")

        for p in (out_path, tmp_path):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass

        # Ensure native backend is default and selected
        win._render_tab._populate_nvidia_backends()
        default_backend = win._render_tab.cmb_nvidia_backend.currentData()
        assert default_backend == "native_d3d11", f"Expected default native_d3d11, got: {default_backend}"

        win._render_tab.cmb_encoder.setCurrentText("nv")
        win._render_tab.cmb_nvidia_codec.setCurrentText("HEVC")
        win._render_tab.cmb_nvidia_quality.setCurrentText("P3")
        win._render_tab.cmb_resolution.setCurrentText("4k")
        win._render_tab.cmb_hud_resolution.setCurrentText("Auto")
        win._render_tab.edit_bitrate.setText("40M")
        win._render_tab.chk_hud_preview.setChecked(True)
        win._render_tab.edit_output.setText(str(out_path))

        ctrl._on_files_selected([video_path], "", fit_path)

        t0 = time.time()
        while time.time() - t0 < 90:
            app.processEvents()
            time.sleep(0.1)
            state, _ = ctrl.export_readiness_state()
            provider = getattr(ctrl, "_prepared_hud_provider", None)
            if state == "ready" and provider is not None:
                break
        else:
            pytest.fail("Timeout waiting for export readiness")

        max_frames = 120
        options = win._render_tab._build_options_from_gui()
        options["max_frames"] = max_frames
        options["output"] = str(out_path)
        options["nvidia_backend"] = "native_d3d11"
        options["hud_preview"] = True

        preview_timestamps = []
        captured_frames = []

        def on_preview(buf, w, h, stride, f_idx, pts):
            preview_timestamps.append(time.time())
            if len(captured_frames) == 0:
                captured_frames.append((bytes(buf), w, h, stride, f_idx, pts))

        options["_nvidia_preview_tap"] = on_preview

        t_render_start = time.time()
        stats = ctrl._render_pipeline(options)
        t_render_end = time.time()

        elapsed = t_render_end - t_render_start
        fps = max_frames / elapsed
        print(f"\n[P400 EXPORT FINISHED] {max_frames} frames in {elapsed:.2f}s ({fps:.2f} FPS)")

        assert out_path.exists(), f"Output MP4 missing: {out_path}"
        assert fps > 25.0, f"Expected >25 FPS on Quadro P400, got: {fps:.2f}"

        # 1. Preview 2 FPS verification
        print(f"[PREVIEW TAP] Captured {len(preview_timestamps)} frames during {elapsed:.2f}s render")
        assert len(preview_timestamps) >= 2, "Preview tap did not receive frames"
        if len(preview_timestamps) > 2:
            intervals = np.diff(preview_timestamps)
            mean_interval = np.mean(intervals)
            measured_preview_fps = 1.0 / mean_interval
            print(f"[PREVIEW TAP] Mean interval: {mean_interval:.3f}s (~{measured_preview_fps:.1f} FPS, target 2.0 FPS)")
            assert 1.0 <= measured_preview_fps <= 3.5, f"Preview FPS {measured_preview_fps:.2f} out of expected 2 FPS range"

        # 2. Preview orientation verification
        if captured_frames:
            buf, w, h, stride, f_idx, pts = captured_frames[0]
            prev_img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", stride, 1).convert("RGB")
            f0_png = os.path.join(_REPO_ROOT, "scratch", "test_integ_f0.png")
            subprocess.run(["ffmpeg", "-y", "-ss", "00:00:00.0", "-i", str(out_path), "-vframes", "1", f0_png], capture_output=True)
            f0_auto = Image.open(f0_png).convert("RGB").resize((w, h))

            d_up = np.mean(np.abs(np.array(prev_img, float) - np.array(f0_auto, float)))
            d_down = np.mean(np.abs(np.array(prev_img.rotate(180), float) - np.array(f0_auto, float)))
            print(f"[PREVIEW TAP ORIENTATION] diff vs right-side up: {d_up:.2f} | diff vs upside down: {d_down:.2f}")
            assert d_up < 10.0, f"Preview image is not right-side up (diff={d_up:.2f})"
            assert d_down > 40.0, f"Preview image orientation indistinguishable (diff={d_down:.2f})"

        # 3. Stream validation (HEVC Main10 + copied AAC Audio)
        cmd = ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out_path)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        probe_data = json.loads(res.stdout)
        streams = probe_data.get("streams", [])
        has_hevc_10 = any(s.get("codec_name") == "hevc" and s.get("profile") == "Main 10" for s in streams)
        has_aac_audio = any(s.get("codec_type") == "audio" and s.get("codec_name") == "aac" for s in streams)

        assert has_hevc_10, "Output does not contain HEVC Main 10 stream"
        assert has_aac_audio, "Output does not contain copied AAC audio stream"

        # 4. Displaymatrix verification
        is_rot180 = verify_rotation_180_displaymatrix(str(out_path), 3840, 2160)
        assert is_rot180 is True, "Output MP4 missing displaymatrix rotate=180"
    finally:
        win.close()
        app.processEvents()


def test_p400_native_export_cancellation():
    """Verify that export cancellation cleanly terminates without zombie processes or file locks."""
    os.environ.pop("SC_H_NVENC_DLL_OVERRIDE", None)
    os.environ.pop("SC_H_NVENC_VARIANT", None)
    os.environ.pop("TELEM_NVENC_DLL_OVERRIDE", None)
    os.environ.pop("TELEM_NVENC_VARIANT", None)

    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)

    try:
        video_path = r"D:\GoPro\2026-08-31\GX010239.MP4"
        import pytest as _pytest
        if not os.path.isfile(video_path): _pytest.skip("Real GoPro dataset not available on this machine")
        fit_path = r"D:\GoPro\2026-08-31\2026-08-31_15-03-33.fit"
        out_path = Path(os.path.join(_REPO_ROOT, "scratch", "test_cancel_p400.mp4"))
        tmp_path = out_path.with_name(out_path.stem + ".tmp.mp4")

        for p in (out_path, tmp_path):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass

        win._render_tab._populate_nvidia_backends()
        win._render_tab.cmb_encoder.setCurrentText("nv")
        win._render_tab.cmb_nvidia_codec.setCurrentText("HEVC")
        win._render_tab.cmb_nvidia_quality.setCurrentText("P3")
        win._render_tab.cmb_resolution.setCurrentText("4k")
        win._render_tab.cmb_hud_resolution.setCurrentText("Auto")
        win._render_tab.edit_bitrate.setText("40M")
        win._render_tab.chk_hud_preview.setChecked(False)
        win._render_tab.edit_output.setText(str(out_path))

        ctrl._on_files_selected([video_path], "", fit_path)
        t0 = time.time()
        while time.time() - t0 < 90:
            app.processEvents()
            time.sleep(0.1)
            state, _ = ctrl.export_readiness_state()
            provider = getattr(ctrl, "_prepared_hud_provider", None)
            if state == "ready" and provider is not None:
                break
        else:
            pytest.fail("Timeout waiting for export readiness in cancellation test")

        options = win._render_tab._build_options_from_gui()
        options["max_frames"] = 300
        options["output"] = str(out_path)
        options["nvidia_backend"] = "native_d3d11"
        options["hud_preview"] = False

        # Simulate cancellation after 0.8s
        def trigger_cancel():
            time.sleep(0.8)
            print("\n[CANCEL TEST] Triggering render_cancel_event...")
            ctrl.render_cancel_event.set()

        th_cancel = threading.Thread(target=trigger_cancel, daemon=True)
        th_cancel.start()

        t_start = time.time()
        ctrl._render_pipeline(options)
        t_end = time.time()
        elapsed = t_end - t_start

        print(f"[CANCEL TEST] Cancel completed in {elapsed:.2f}s")
        assert elapsed < 5.0, f"Cancellation took too long: {elapsed:.2f}s"
        assert not out_path.exists(), "Final output file should not exist after cancellation"
        assert not tmp_path.exists(), "Temporary MP4 file should be unlinked after cancellation"
        ctrl.render_cancel_event.clear()
    finally:
        win.close()
        app.processEvents()
