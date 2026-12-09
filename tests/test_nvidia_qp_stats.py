import os
import sys
import time
import csv
import ctypes
from pathlib import Path
import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(_REPO_ROOT)
sys.path.insert(0, _REPO_ROOT)

from src.runtime_paths import get_nvidia_native_dll, is_nvidia_p400_detected
import src.ffmpeg.nvidia_config as nc
from src.ffmpeg.nvidia_config import (
    load_native_pipeline,
    ScHNvencConfig,
    ScHEncoderConfig,
    ScHCompressionStats,
)


def test_qp_struct_abi_and_zero_state():
    """Verify ctypes struct ABI compatibility and distinct zero/uninitialized state."""
    dll_path = get_nvidia_native_dll()
    assert dll_path.exists(), f"DLL not found: {dll_path}"
    dll = load_native_pipeline(dll_path)

    handle = dll.sc_h_nvenc_create()
    assert handle is not None

    try:
        # 1. Before configuration, stats should report is_active=0 and frames_analyzed=0
        raw_stats = ScHCompressionStats()
        dll.sc_h_nvenc_get_compression_stats(handle, ctypes.byref(raw_stats))
        assert raw_stats.frames_analyzed == 0
        assert raw_stats.is_active == 0
        assert raw_stats.min_qp == 0
        assert raw_stats.max_qp == 0
        assert raw_stats.mean_qp == 0.0
        assert raw_stats.median_qp == 0.0

        # 2. Configure with compression analysis enabled
        enc_cfg = ScHEncoderConfig(
            codec=0,  # HEVC
            quality_mode=1,
            bit_depth=10,
            bitrate_bps=40000000,
            max_bitrate_bps=50000000,
            vbv_size_bits=40000000,
            gop_length=250,
            b_frames=0,
            multipass=0,
            enable_lookahead=0,
            lookahead_depth=0,
            enable_aq=0,
            aq_strength=0,
            enable_temporal_aq=0,
            enable_compression_analysis=1,
            compression_csv_path="",
        )
        cfg = ScHNvencConfig(
            width=3840,
            height=2160,
            fps_num=30000,
            fps_den=1001,
            ring_size=8,
            bit_depth=10,
            preset_p1_to_p7=3,
            tuning_info=1,
            async_nvenc=1,
            enable_debug_layer=0,
            encoder_config=enc_cfg,
        )

        ok = dll.sc_h_nvenc_configure(handle, ctypes.byref(cfg))
        assert ok == 1, "sc_h_nvenc_configure failed"

        # 3. After configuration, is_active=1 but frames_analyzed=0 (distinct from real QP=0)
        configured_stats = ScHCompressionStats()
        dll.sc_h_nvenc_get_compression_stats(handle, ctypes.byref(configured_stats))
        assert configured_stats.is_active == 1
        assert configured_stats.is_av1 == 0
        assert configured_stats.frames_analyzed == 0
        assert configured_stats.min_qp == 0
        assert configured_stats.max_qp == 0
        assert configured_stats.mean_qp == 0.0

    finally:
        dll.sc_h_nvenc_destroy(handle)


def test_qp_stats_real_4k_export(tmp_path):
    """Verify live QP extraction and statistics from real 4K HEVC NVENC encode on Quadro P400."""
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

    video_path = r"D:\GoPro\2026-08-31\GX010239.MP4"
    import pytest as _pytest
    if not os.path.isfile(video_path): _pytest.skip("Real GoPro dataset not available on this machine")
    fit_path = r"D:\GoPro\2026-08-31\2026-08-31_15-03-33.fit"
    out_path = Path(os.path.join(_REPO_ROOT, "scratch", "test_qp_stats_out.mp4"))
    csv_path = Path(os.path.join(_REPO_ROOT, "scratch", "test_qp_stats.csv"))
    log_path = Path(os.path.join(_REPO_ROOT, "scratch", "test_qp_stats_out.log"))

    tmp_path = out_path.with_name(out_path.stem + ".tmp.mp4")
    for p in (out_path, tmp_path, csv_path, log_path):
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    try:
        # Setup GUI options
        win._render_tab._populate_nvidia_backends()
        win._render_tab.cmb_encoder.setCurrentText("nv")
        win._render_tab.cmb_nvidia_codec.setCurrentText("HEVC")
        win._render_tab.cmb_nvidia_quality.setCurrentText("P3")
        win._render_tab.cmb_resolution.setCurrentText("4k")
        win._render_tab.cmb_hud_resolution.setCurrentText("Auto")
        win._render_tab.edit_bitrate.setText("40M")
        win._render_tab.chk_hud_preview.setChecked(True)
        win._render_tab.edit_output.setText(str(out_path))

        ctrl._on_files_selected([video_path], "", fit_path)

        # Wait for export readiness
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
        options["enable_compression_analysis"] = True
        options["compression_csv_path"] = str(csv_path)
        options["_export_log_path"] = str(log_path)
        # Export logs are opt-in (1.16.1, src/export_log.py): the job snapshot enables the log this
        # test reads, independent of the machine's preference (default off).
        options["export_logging_enabled"] = True

        active_process_holder = {}
        options["active_process_holder"] = active_process_holder
        captured_stats = []
        options["compression_stats_out"] = captured_stats

        t_render_start = time.time()
        stats = ctrl._render_pipeline(options)
        t_render_end = time.time()

        elapsed = t_render_end - t_render_start
        fps = max_frames / elapsed
        print(f"\n[NVIDIA QP TEST] Export completed: {max_frames} frames in {elapsed:.2f}s ({fps:.2f} FPS)")

        assert out_path.exists(), f"Output MP4 missing: {out_path}"
        assert out_path.stat().st_size > 0, "Output MP4 is empty"
        assert fps > 25.0, f"Performance regression! FPS: {fps:.2f} <= 25.0"

        # 1. Verify CSV Export
        assert csv_path.exists(), f"Compression CSV not generated: {csv_path}"
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = list(csv.DictReader(f))

        assert len(reader) == max_frames, f"Expected {max_frames} rows in CSV, got {len(reader)}"
        print(f"[NVIDIA QP TEST] CSV rows count: {len(reader)}")

        # Check sample columns and ranges
        sample_qps = []
        sample_types = set()
        for idx, row in enumerate(reader):
            assert int(row["frame_idx"]) == idx
            f_type = row["frame_type"]
            sample_types.add(f_type)
            assert f_type in ("I", "P", "B")
            qp_val = int(row["avg_qp"])
            assert 1 <= qp_val <= 51, f"QP {qp_val} out of standard HEVC range [1, 51]"
            sample_qps.append(qp_val)
            assert int(row["encoded_bytes"]) > 0

        print(f"[NVIDIA QP TEST] Encountered frame types: {sample_types}")
        print(f"[NVIDIA QP TEST] Min QP: {min(sample_qps)}, Max QP: {max(sample_qps)}, Mean: {sum(sample_qps)/len(sample_qps):.2f}")
        assert len(set(sample_qps)) > 1, f"VBR QP showed zero variation across {max_frames} frames: {sample_qps[:10]}"

        # 2. Verify Export Log output
        assert log_path.exists(), f"Export log not found: {log_path}"
        log_content = log_path.read_text(encoding="utf-8")
        assert "[NVIDIA COMPRESSION]" in log_content, "Missing [NVIDIA COMPRESSION] in export log"

        # Find log line
        log_line = ""
        for line in log_content.splitlines():
            if "[NVIDIA COMPRESSION]" in line:
                log_line = line
                break
        print(f"[NVIDIA QP TEST] Found log entry:\n  {log_line}")

        assert f"frames={max_frames}" in log_line
        assert "mean_qp=" in log_line
        assert "median_qp=" in log_line
        assert "p90_qp=" in log_line
        assert "p95_qp=" in log_line
        assert "I_qp=" in log_line
        assert "P_qp=" in log_line
        assert "avg_bitrate=" in log_line
        assert "total_bytes=" in log_line

        # 3. Verify Captured Struct Metrics
        comp_stats = None
        if captured_stats:
            comp_stats = captured_stats[0]
        elif "compression_stats" in active_process_holder:
            comp_stats = active_process_holder["compression_stats"]

        if comp_stats:
            assert comp_stats.frames_analyzed == max_frames
            assert comp_stats.min_qp == min(sample_qps)
            assert comp_stats.max_qp == max(sample_qps)
            assert comp_stats.min_qp <= comp_stats.p10_qp <= comp_stats.median_qp <= comp_stats.p90_qp <= comp_stats.p95_qp <= comp_stats.max_qp
            assert comp_stats.median_qp == comp_stats.p50_qp
            assert comp_stats.i_frame_count >= 1
            assert comp_stats.p_frame_count >= 1
            assert sum(comp_stats.qp_histogram) == max_frames
            assert comp_stats.total_encoded_bytes > 0
            assert comp_stats.average_bitrate_mbps > 0.0
            print(f"[NVIDIA QP TEST] Verified TelemCompressionStats successfully!")

    finally:
        win.close()
        app.processEvents()
