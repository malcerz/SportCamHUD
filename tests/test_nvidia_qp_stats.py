import csv
import ctypes
import os
import sys
import time
from pathlib import Path

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(_REPO_ROOT)
sys.path.insert(0, _REPO_ROOT)

from src.export_log import export_log_path  # noqa: E402
from src.ffmpeg.backend_capabilities import validate_backend_available  # noqa: E402
from src.runtime_paths import get_nvidia_native_dll, is_nvidia_p400_detected  # noqa: E402
from src.ffmpeg.nvidia_config import (  # noqa: E402
    ScHCompressionStats,
    ScHEncoderConfig,
    ScHNvencConfig,
    load_native_pipeline,
)
from tests import media_paths  # noqa: E402


def _clear_nvenc_env() -> None:
    for key in (
        "SC_H_NVENC_DLL_OVERRIDE",
        "SC_H_NVENC_VARIANT",
        "TELEM_NVENC_DLL_OVERRIDE",
        "TELEM_NVENC_VARIANT",
    ):
        os.environ.pop(key, None)


def test_qp_struct_abi_and_zero_state():
    """Verify ctypes struct ABI compatibility and distinct zero/uninitialized state."""
    available, reason = validate_backend_available("nvidia")
    if not available:  # the pipeline library is chosen for the detected card
        pytest.skip(f"NVIDIA hardware required: {reason}")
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


def _run_pascal_4k_export(work_dir: Path, *, max_frames: int) -> dict:
    """Run one real 4K HEVC NVENC native export and return separated stage timings + artifacts."""
    available, reason = validate_backend_available("nvidia")
    if not available:  # the GUI would offer another encoder and this test would measure that one
        pytest.skip(f"NVIDIA hardware required: {reason}")
    _clear_nvenc_env()
    video_path, fit_path = media_paths.require(media_paths.hlg(need_fit=True))
    assert fit_path is not None

    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)

    out_path = work_dir / f"test_qp_stats_{max_frames}f_out.mp4"
    csv_path = work_dir / f"test_qp_stats_{max_frames}f.csv"
    expected_log_path = export_log_path(out_path)
    tmp_mp4 = out_path.with_name(out_path.stem + ".tmp.mp4")
    for p in (out_path, tmp_mp4, csv_path, expected_log_path):
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    try:
        win._render_tab._populate_nvidia_backends()
        win._render_tab.cmb_encoder.setCurrentText("nv")
        win._render_tab.cmb_nvidia_codec.setCurrentText("HEVC")
        win._render_tab.cmb_nvidia_quality.setCurrentText("P3")
        win._render_tab.cmb_resolution.setCurrentText("4k")
        win._render_tab.cmb_hud_resolution.setCurrentText("Auto")
        win._render_tab.edit_bitrate.setText("40M")
        win._render_tab.chk_hud_preview.setChecked(True)
        win._render_tab.edit_output.setText(str(out_path))

        t_prep_start = time.perf_counter()
        ctrl._on_files_selected([str(video_path)], "", str(fit_path))

        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.1)
            state, _ = ctrl.export_readiness_state()
            provider = getattr(ctrl, "_prepared_hud_provider", None)
            if state == "ready" and provider is not None:
                break
        else:
            pytest.fail("Timeout waiting for export readiness")
        prep_s = time.perf_counter() - t_prep_start

        options = win._render_tab._build_options_from_gui()
        options["max_frames"] = max_frames
        options["output"] = str(out_path)
        options["nvidia_backend"] = "native_d3d11"
        options["hud_preview"] = True
        options["enable_compression_analysis"] = True
        options["compression_csv_path"] = str(csv_path)
        # Export logs are opt-in (1.16.1, src/export_log.py): enable for this job snapshot;
        # _render_pipeline resolves the actual sidecar path via reserve_export_log_path(out_path).
        options["export_logging_enabled"] = True

        active_process_holder: dict = {}
        options["active_process_holder"] = active_process_holder
        captured_stats: list = []
        options["compression_stats_out"] = captured_stats

        t_render_start = time.perf_counter()
        stats = ctrl._render_pipeline(options)
        total_wall_s = time.perf_counter() - t_render_start

        resolved_log_raw = str(
            options.get("_export_log_path")
            or (stats.get("_export_log_path") if isinstance(stats, dict) else "")
            or ""
        ).strip()
        assert resolved_log_raw, "Expected _render_pipeline to reserve _export_log_path"
        log_path = Path(resolved_log_raw)

        # Production contract: AppController._render_pipeline runs the NVIDIA native export
        # in-process and publishes native results into ctrl.render_process_holder (options[
        # "active_process_holder"] is not consulted; the isolated child is bisect-only).
        prod_holder = ctrl.render_process_holder
        stream_metrics = prod_holder.get("stream_metrics") or active_process_holder.get("stream_metrics") or {}
        pipeline_stats = prod_holder.get("pipeline_stats") or active_process_holder.get("pipeline_stats")
        frame_render_s = float(stream_metrics.get("frame_render_seconds") or 0.0)
        startup_s = float(stream_metrics.get("startup_seconds") or 0.0)
        finalization_s = float(stream_metrics.get("finalization_seconds") or 0.0)
        pipeline_fps = float(
            stream_metrics.get("pipeline_fps")
            or stats.get("pipeline_fps")
            or (max_frames / frame_render_s if frame_render_s > 0 else 0.0)
        )
        if pipeline_fps <= 0.0 and pipeline_stats is not None:
            # Fallback to native pipeline duration if stream_metrics was not populated
            enc_ms = float(getattr(pipeline_stats, "total_wall_ms", 0.0) or 0.0)
            if enc_ms > 0.0:
                pipeline_fps = max_frames / (enc_ms / 1000.0)
        wall_fps = max_frames / total_wall_s if total_wall_s > 0 else 0.0

        comp_stats = None
        if captured_stats:
            comp_stats = captured_stats[0]
        elif prod_holder.get("compression_stats") is not None:
            comp_stats = prod_holder["compression_stats"]
        elif "compression_stats" in active_process_holder:
            comp_stats = active_process_holder["compression_stats"]

        return {
            "max_frames": max_frames,
            "out_path": out_path,
            "csv_path": csv_path,
            "log_path": log_path,
            "stats": stats,
            "comp_stats": comp_stats,
            "prep_s": prep_s,
            "startup_s": startup_s,
            "frame_render_s": frame_render_s,
            "finalization_s": finalization_s,
            "total_wall_s": total_wall_s,
            "pipeline_fps": pipeline_fps,
            "wall_fps": wall_fps,
        }
    finally:
        win.close()
        if hasattr(ctrl, "cleanup_temporary_resources"):
            try:
                ctrl.cleanup_temporary_resources()
            except Exception:
                pass
        app.processEvents()


def test_qp_stats_real_4k_export(tmp_path):
    """Contract A: correctness of real 4K HEVC NVENC export and live QP statistics (independent of wall FPS)."""
    max_frames = 120
    run = _run_pascal_4k_export(tmp_path, max_frames=max_frames)
    out_path = run["out_path"]
    csv_path = run["csv_path"]
    log_path = run["log_path"]
    stats = run["stats"]
    comp_stats = run["comp_stats"]

    print(
        f"\n[NVIDIA QP CONTRACT A] {max_frames}f: prep={run['prep_s']:.2f}s "
        f"pipeline={run['pipeline_fps']:.2f} FPS wall={run['total_wall_s']:.2f}s ({run['wall_fps']:.2f} FPS)"
    )

    assert out_path.exists(), f"Output MP4 missing: {out_path}"
    assert out_path.stat().st_size > 0, "Output MP4 is empty"

    # 1. Verify CSV Export
    assert csv_path.exists(), f"Compression CSV not generated: {csv_path}"
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))

    assert len(reader) == max_frames, f"Expected {max_frames} rows in CSV, got {len(reader)}"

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

    assert len(set(sample_qps)) > 1, f"VBR QP showed zero variation across {max_frames} frames: {sample_qps[:10]}"

    # 2. Verify Export Log output
    assert log_path.exists(), f"Export log not found: {log_path}"
    log_content = log_path.read_text(encoding="utf-8")
    assert "[NVIDIA COMPRESSION]" in log_content, "Missing [NVIDIA COMPRESSION] in export log"
    log_line = next(line for line in log_content.splitlines() if "[NVIDIA COMPRESSION]" in line)

    assert f"frames={max_frames}" in log_line
    assert "mean_qp=" in log_line
    assert "median_qp=" in log_line
    assert "p90_qp=" in log_line
    assert "p95_qp=" in log_line
    assert "I_qp=" in log_line
    assert "P_qp=" in log_line
    assert "avg_bitrate=" in log_line
    assert "total_bytes=" in log_line

    # 3. Verify Captured Struct Metrics and stats["avg_qp"]
    assert comp_stats is not None, "Expected native ScHCompressionStats from export"
    assert comp_stats.frames_analyzed == max_frames
    assert comp_stats.min_qp == min(sample_qps)
    assert comp_stats.max_qp == max(sample_qps)
    assert (
        comp_stats.min_qp
        <= comp_stats.p10_qp
        <= comp_stats.median_qp
        <= comp_stats.p90_qp
        <= comp_stats.p95_qp
        <= comp_stats.max_qp
    )
    assert comp_stats.median_qp == comp_stats.p50_qp
    assert comp_stats.i_frame_count >= 1
    assert comp_stats.p_frame_count >= 1
    assert sum(comp_stats.qp_histogram) == max_frames
    assert comp_stats.total_encoded_bytes > 0
    assert comp_stats.average_bitrate_mbps > 0.0
    assert stats.get("avg_qp") == pytest.approx(comp_stats.mean_qp, abs=0.05)


def test_pascal_real_4k_export_performance(tmp_path):
    """Contract B: Pascal 4K NVENC pipeline and full wall-clock performance over 300-600 frames."""
    raw_n = int(os.environ.get("SC_H_PASCAL_PERF_FRAMES", "300") or "300")
    perf_frames = max(300, min(600, raw_n))
    run = _run_pascal_4k_export(tmp_path, max_frames=perf_frames)

    print(
        f"\n[NVIDIA PASCAL PERF CONTRACT B] {perf_frames}f: "
        f"prep={run['prep_s']:.2f}s startup={run['startup_s']:.2f}s "
        f"render={run['frame_render_s']:.2f}s final={run['finalization_s']:.2f}s "
        f"total_wall={run['total_wall_s']:.2f}s | "
        f"pipeline_fps={run['pipeline_fps']:.2f} wall_fps={run['wall_fps']:.2f}"
    )

    assert run["out_path"].exists() and run["out_path"].stat().st_size > 0
    assert run["pipeline_fps"] > 25.0, (
        f"Pascal pipeline FPS below 25.0: {run['pipeline_fps']:.2f}"
    )
    assert run["wall_fps"] > 25.0, (
        f"Pascal total export wall FPS below 25.0 over {perf_frames} frames: "
        f"{run['wall_fps']:.2f} (total_wall={run['total_wall_s']:.2f}s, "
        f"pipeline={run['pipeline_fps']:.2f} FPS)"
    )
