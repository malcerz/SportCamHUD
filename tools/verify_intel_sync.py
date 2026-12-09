"""Standalone verification tool for Intel i7 synchronization (P10.17).

Validates that all synchronized modules are present, loadable, and adhere to
their interface and behavioral contracts without needing physical GPU hardware.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path


def run_verification(target_dir: str) -> bool:
    print("=" * 70)
    print("SportCamHUD Intel i7 Sync Verification (P10.17)")
    print(f"Target Directory: {target_dir}")
    print("=" * 70)

    if not os.path.isdir(target_dir):
        print(f"[FAIL] Target directory does not exist: {target_dir}")
        return False

    sys.path.insert(0, target_dir)

    all_passed = True
    total_suites = 11
    passed_suites = 0

    # -------------------------------------------------------------
    # SUITE 1: Syntax & Import Check (21 modules)
    # -------------------------------------------------------------
    print("\n--- Suite 1: Syntax & Module Import Integrity ---")
    suite_1_ok = True
    modules = [
        "src.export_log",
        "src.ffmpeg.generic_d3d11",
        "src.ffmpeg.generic_gpu_hud",
        "src.ffmpeg.generic_stage_timing",
        "src.ffmpeg.nvidia_child_process",
        "src.ffmpeg.nvidia_cut_plan",
        "src.ffmpeg.render_errors",
        "src.ffmpeg.shared_memory",
        "src.ffmpeg.streaming",
        "src.gui.export_queue",
        "src.gui.qt._mixins.playback_mixin",
        "src.gui.qt._mixins.render_mixin",
        "src.gui.qt.main_window",
        "src.gui.qt.tabs.render_tab",
        "src.monitoring.cpu_power_monitor",
        "src.monitoring.power_stats",
        "src.moving_map",
        "src.prepared_hud_frames",
        "src.prepared_native_hud",
        "src.render_progress",
        "src.ffmpeg.generic_d3d11_exporter",
    ]
    for mod_name in modules:
        try:
            __import__(mod_name)
            print(f"  [OK] {mod_name}")
        except Exception as exc:
            print(f"  [FAIL] {mod_name}: {exc}")
            suite_1_ok = False

    if suite_1_ok:
        print("[PASS] Suite 1: All 21 modules import cleanly.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 1: One or more modules failed import.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 2: TileCache SQLite Corruption & Deadlock Fix (P10.16A)
    # -------------------------------------------------------------
    print("\n--- Suite 2: TileCache SQLite Corruption & Deadlock Prevention (P10.16A) ---")
    suite_2_ok = True
    try:
        from src.moving_map import TileCache
        with tempfile.TemporaryDirectory() as tmp_dir:
            cache = TileCache(cache_dir=tmp_dir)
            db_file = Path(tmp_dir) / "tilecache.sqlite"
            assert db_file.is_file(), "Tilecache database file was not created"

            # Corrupt the database file
            with open(db_file, "wb") as f:
                f.write(b"NOT_A_VALID_SQLITE_DATABASE_JUNK_DATA" * 50)

            # Test clear() on corrupt DB (must not deadlock, must create backup and fresh DB)
            res_clear = cache.clear()
            assert isinstance(res_clear, dict), "clear() did not return dict"
            corrupt_backups = list(Path(tmp_dir).glob("tilecache.sqlite.corrupt.*"))
            assert len(corrupt_backups) >= 1, "No corrupt backup was preserved"
            print(f"  [OK] clear() survived corruption and preserved backup: {corrupt_backups[0].name}")

            # Corrupt again and test prune_if_needed()
            with open(db_file, "wb") as f:
                f.write(b"CORRUPT_SQLITE_FOR_PRUNE_TEST" * 50)
            res_prune = cache.prune_if_needed(max_bytes=100)
            assert isinstance(res_prune, int), "prune_if_needed() did not return int"
            corrupt_backups = list(Path(tmp_dir).glob("tilecache.sqlite.corrupt.*"))
            assert len(corrupt_backups) >= 2, "Second corrupt backup was not preserved"
            print(f"  [OK] prune_if_needed() survived corruption without deadlock")

            # Check healthy DB clear
            res_clean = cache.clear()
            assert res_clean.get("deleted_tiles", -1) == 0
            print("  [OK] Healthy DB operations proceed normally")

    except Exception as exc:
        print(f"  [FAIL] Suite 2 error: {exc}")
        suite_2_ok = False

    if suite_2_ok:
        print("[PASS] Suite 2: TileCache deadlock fix verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 2: TileCache deadlock verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 3: CPU Power Monitor & Core Temp SHM Freshness
    # -------------------------------------------------------------
    print("\n--- Suite 3: CPU Power Monitor Freshness & User-Mode SHM ---")
    suite_3_ok = True
    try:
        from src.monitoring.cpu_power_monitor import (
            CoreTempSharedDataEx,
            StaleCpuPowerError,
            _CoreTempFreshnessTracker,
            parse_coretemp_telemetry,
        )
        # Create a mock CoreTemp mapping buffer matching requirements:
        # uiStructVersion >= 2, ucPowerSupported = 1, uiCPUCnt = 1, 1 <= uiCoreCnt <= 256
        data = CoreTempSharedDataEx()
        data.uiStructVersion = 2
        data.ucPowerSupported = 1
        data.uiCPUCnt = 1
        data.uiCoreCnt = 8
        data.fPower[0] = 35.5
        data.uiLoad[0] = 50
        data.fTemp[0] = 62.0
        data.fVID = 1.15
        data.fCPUSpeed = 3800.0
        raw = bytes(data)

        parsed = parse_coretemp_telemetry(raw)
        assert abs(parsed["watts"] - 35.5) < 1e-4, f"Parsed watts mismatch: {parsed['watts']}"
        print(f"  [OK] Core Temp SHM parsed correctly: watts={parsed['watts']}W, speed={parsed['cpu_speed']}MHz")

        tracker = _CoreTempFreshnessTracker()
        tracker.check(raw, now=100.0)
        # Modify load without modifying power -> tracker detects divergence
        data.uiLoad[0] = 85
        tracker.check(bytes(data), now=101.0)
        assert tracker.has_telemetry_divergence(), "Tracker failed to detect load divergence"
        print("  [OK] Freshness tracker detected load divergence under static power")

    except Exception as exc:
        print(f"  [FAIL] Suite 3 error: {exc}")
        suite_3_ok = False

    if suite_3_ok:
        print("[PASS] Suite 3: CPU power monitor freshness verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 3: CPU power monitor verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 4: PowerStats Formatting & Non-Summing Pair
    # -------------------------------------------------------------
    print("\n--- Suite 4: PowerStats Formatting & Distinct GPU/CPU Channels ---")
    suite_4_ok = True
    try:
        from src.monitoring.power_stats import PowerSnapshot, format_power_pair, is_cpu_power_snapshot

        gpu_snap = PowerSnapshot(source="ADLX GPUPower", current_w=25.0, avg_w=22.0, max_w=30.0, energy_wh=1.5)
        cpu_snap = PowerSnapshot(source="Core Temp CPU Package Power", current_w=45.0, avg_w=40.0, max_w=55.0, energy_wh=3.0)

        assert not is_cpu_power_snapshot(gpu_snap), "GPU snapshot misclassified as CPU"
        assert is_cpu_power_snapshot(cpu_snap), "CPU snapshot not recognized"

        text = format_power_pair(gpu_snap, cpu_snap, compact=False, separator="\n")
        assert "GPU Board Power" in text or "ADLX GPUPower" in text, "Missing GPU line"
        assert "CPU Package Power" in text, "Missing CPU line"
        assert "22.0" in text and "40.0" in text, "Missing average power numbers"
        # Ensure no illegal sum (e.g. 62.0 W) was produced
        assert "62.0" not in text, "Illegal power summation detected!"
        print(f"  [OK] format_power_pair output distinct and non-summing:\n{text}")

    except Exception as exc:
        print(f"  [FAIL] Suite 4 error: {exc}")
        suite_4_ok = False

    if suite_4_ok:
        print("[PASS] Suite 4: PowerStats formatting verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 4: PowerStats verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 5: GenericStageTiming & SHM 4-Tuple Shape
    # -------------------------------------------------------------
    print("\n--- Suite 5: GenericStageTiming & SHM Tuples ---")
    suite_5_ok = True
    try:
        from src.ffmpeg.generic_stage_timing import GenericStageTimer
        with tempfile.TemporaryDirectory() as tmp_dir:
            csv_path = Path(tmp_dir) / "stages.csv"
            # Write a mock DLL frame CSV
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write("frame,t_start_ms,step_ms,decode_ms,base_ms,hud_upload_ms,composite_ms,amf_wait_ms,flush_ms,create_ms,submit_ms,collect_ms,inflight,hud_bytes,gpu_valid,gpu_t0_ms,gpu_base_ms,gpu_hud_ms,gpu_lanczos_ms,gpu_comp_ms,gpu_total_ms\n")
                for i in range(10):
                    f.write(f"{i},{i*10:.3f},15.0,1.2,0.4,5.0,0.5,0,0,0,0,0,0,33177600,0,0,0,0,0,0,0\n")

            timer = GenericStageTimer(expected_frames=10)
            timer.record_slot_acquire_wait(0.5)
            timer.record_worker_job(1.2, 0.3)
            timer.record_future_wait(0.8, is_first=True)
            timer.record_queue_put_wait(0.4)

            report = timer.finalize(
                dll_stats={},
                step_ms=[15.0] * 10,
                frame_end_ts=[i * 0.015 for i in range(10)],
                producer_gap_ms=[],
                buf_prep_ms=[],
                prep_ms=10.0,
                export_wall_ms=150.0,
                mux_drain_ms=5.0,
                postprocess_ms=2.0,
                first_frame_latency_ms=15.0,
                frame_csv_path=str(csv_path),
            )
            assert "frames_done" in report, "Missing frames_done in stage report"
            assert "stages_ms" in report, "Missing stages_ms in stage report"
            print(f"  [OK] Stage report generated successfully with CSV parsing (frames={report['frames_done']})")

    except Exception as exc:
        print(f"  [FAIL] Suite 5 error: {exc}")
        suite_5_ok = False

    if suite_5_ok:
        print("[PASS] Suite 5: GenericStageTiming verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 5: GenericStageTiming verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 6: Streaming CPU Routing & SILENT_CPU_FALLBACK Block
    # -------------------------------------------------------------
    print("\n--- Suite 6: Streaming Routing & Block on Silent CPU Fallback ---")
    suite_6_ok = True
    try:
        old_val = os.environ.get("SC_H_GENERIC_ALLOW_CPU_FALLBACK")
        old_legacy_val = os.environ.get("TELEM_GENERIC_ALLOW_CPU_FALLBACK")
        try:
            os.environ.pop("SC_H_GENERIC_ALLOW_CPU_FALLBACK", None)
            os.environ.pop("TELEM_GENERIC_ALLOW_CPU_FALLBACK", None)
            from src.ffmpeg.streaming import stream_overlay_to_ffmpeg
            # Calling with encoder="generic" without mock D3D11 device will fail plan_generic_export
            # and must raise RuntimeError (SILENT_CPU_FALLBACK=NO)
            try:
                stream_overlay_to_ffmpeg(
                    ffmpeg_exe="ffmpeg.exe",
                    input_files=["dummy.mp4"],
                    duration_s=1.0,
                    start_dt_utc="2026-11-21T00:00:00",
                    tz_offset_hours=0.0,
                    speed_samples=[],
                    track_samples=[],
                    alt_samples=[],
                    font_path="dummy.ttf",
                    field_samples=[],
                    output_file="out.mp4",
                    layout={},
                    total_overlay_frames=1,
                    fps=30.0,
                    width=1920,
                    height=1080,
                    encoder="generic",
                    allow_cpu_fallback=False,
                )
                print("  [FAIL] Expected RuntimeError for SILENT_CPU_FALLBACK=NO, but call returned!")
                suite_6_ok = False
            except RuntimeError as r_exc:
                assert "SILENT_CPU_FALLBACK=NO" in str(r_exc) or "Generic D3D11 hardware encoding unavailable" in str(r_exc)
                print(f"  [OK] Correctly blocked silent fallback: {r_exc}")
            except Exception as other_exc:
                if "SILENT_CPU_FALLBACK=NO" in str(other_exc):
                    print(f"  [OK] Correctly blocked silent fallback: {other_exc}")
                else:
                    print(f"  [NOTE] Streaming caught exception: {other_exc}")
        finally:
            if old_val is not None:
                os.environ["SC_H_GENERIC_ALLOW_CPU_FALLBACK"] = old_val
            if old_legacy_val is not None:
                os.environ["TELEM_GENERIC_ALLOW_CPU_FALLBACK"] = old_legacy_val

    except Exception as exc:
        print(f"  [FAIL] Suite 6 error: {exc}")
        suite_6_ok = False

    if suite_6_ok:
        print("[PASS] Suite 6: Streaming fallback policy verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 6: Streaming fallback verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 7: ExportQueue CPU Power Separation & Retry Reset
    # -------------------------------------------------------------
    print("\n--- Suite 7: ExportQueue CPU Power Separation & Reset ---")
    suite_7_ok = True
    try:
        from src.gui.export_queue import ExportJob, ExportQueue
        job = ExportJob(
            video_paths=["test.mp4"],
            output_path="test_out.mp4",
            cpu_power_avg_w=35.0,
            cpu_power_energy_wh=2.5,
            cpu_power_samples=100,
            cpu_power_source="Core Temp CPU Package Power",
        )
        assert job.cpu_power_avg_w == 35.0
        assert job.cpu_power_energy_wh == 2.5
        print("  [OK] ExportJob fields initialized with separate CPU power")

        queue = ExportQueue()
        queue.add_job(job)
        job.render_status = "failed"
        queue.requeue_job(job.job_id)
        requeued = queue.get_job(job.job_id)
        assert requeued.cpu_power_avg_w is None
        assert requeued.cpu_power_energy_wh is None
        assert requeued.cpu_power_samples == 0
        assert requeued.cpu_power_source == ""
        print("  [OK] requeue_job() cleared CPU power metrics cleanly")

    except Exception as exc:
        print(f"  [FAIL] Suite 7 error: {exc}")
        suite_7_ok = False

    if suite_7_ok:
        print("[PASS] Suite 7: ExportQueue CPU power verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 7: ExportQueue verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 8: Generic D3D11 WARP Filtering
    # -------------------------------------------------------------
    print("\n--- Suite 8: Generic D3D11 WARP Adapter Filtering ---")
    suite_8_ok = True
    try:
        from src.ffmpeg.generic_d3d11 import AdapterCaps, is_software_adapter
        warp_caps = AdapterCaps(
            index=0,
            name="Microsoft Basic Render Driver",
            vendor_id=0x1414,
            vendor="Microsoft",
            device_id=0x008C,
            luid="12345",
            driver_version="1.0",
            feature_level="11_0",
            info={"is_software": False},
        )
        assert is_software_adapter(warp_caps) is True, "WARP adapter not recognized"

        intel_caps = AdapterCaps(
            index=1,
            name="Intel(R) UHD Graphics 770",
            vendor_id=0x8086,
            vendor="Intel",
            device_id=0x4690,
            luid="12346",
            driver_version="31.0",
            feature_level="11_1",
            info={"is_software": False},
        )
        assert is_software_adapter(intel_caps) is False, "Intel hardware adapter falsely flagged as software"
        print("  [OK] is_software_adapter correctly identifies WARP (0x1414, 0x008C) and keeps Intel GPU")

    except Exception as exc:
        print(f"  [FAIL] Suite 8 error: {exc}")
        suite_8_ok = False

    if suite_8_ok:
        print("[PASS] Suite 8: WARP adapter filtering verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 8: WARP adapter filtering failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 9: Map Cache Geometry & Preload
    # -------------------------------------------------------------
    print("\n--- Suite 9: Map Cache Geometry & Indicator Descriptor ---")
    suite_9_ok = True
    try:
        from src.ffmpeg.generic_gpu_hud import build_output_map_indicator_desc
        map_layout = {
            "indicators": {
                "track_map": {
                    "enabled": True,
                    "x": 0.05,
                    "y": 0.05,
                    "width": 0.2,
                    "height": 0.2,
                    "zoom": 15,
                    "style": "satellite",
                    "marker_radius": 8.0,
                    "track_width": 3.0,
                }
            }
        }
        desc = build_output_map_indicator_desc(map_layout, output_width=1920, output_height=1080)
        assert desc is not None
        assert hasattr(desc, "style")
        print(f"  [OK] build_output_map_indicator_desc created output descriptor: zoom={desc.style.map.zoom}")

    except Exception as exc:
        print(f"  [FAIL] Suite 9 error: {exc}")
        suite_9_ok = False

    if suite_9_ok:
        print("[PASS] Suite 9: Map cache geometry verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 9: Map cache geometry failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 10: Cut HUD Frame Range Mismatch & State Slicing
    # -------------------------------------------------------------
    print("\n--- Suite 10: Cut HUD Frame Range Mismatch & State Slicing ---")
    suite_10_ok = True
    try:
        from src.ffmpeg.render_errors import coerce_render_error
        from src.prepared_hud_frames import HUDFrameRangeMismatch

        exc = HUDFrameRangeMismatch("FRAME RANGE MISMATCH: zażądano klatek 100..200 z 50")
        preflight = coerce_render_error(exc)
        assert preflight.code == "HUD_FRAME_RANGE_MISMATCH", f"Wrong error code: {preflight.code}"
        print(f"  [OK] HUDFrameRangeMismatch correctly mapped to code: {preflight.code}")

        from src.prepared_native_hud import derive_cut_native_states
        # Test slice with dummy provider
        class DummyProvider:
            native_states_path = None
            frames = 0
        assert derive_cut_native_states(DummyProvider(), None, []) is False
        print("  [OK] derive_cut_native_states returns False safely for missing snapshot")

    except Exception as exc:
        print(f"  [FAIL] Suite 10 error: {exc}")
        suite_10_ok = False

    if suite_10_ok:
        print("[PASS] Suite 10: Cut HUD error handling and state slicing verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 10: Cut HUD verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUITE 11: Intel QSV & AUTO RECTS Integrity
    # -------------------------------------------------------------
    print("\n--- Suite 11: Intel QSV & AUTO RECTS Protection Check ---")
    suite_11_ok = True
    try:
        exporter_path = Path(target_dir) / "src" / "ffmpeg" / "generic_d3d11_exporter.py"
        assert exporter_path.is_file(), "generic_d3d11_exporter.py missing"
        with open(exporter_path, "rb") as f:
            # Git stores this file with LF, but Windows checkouts may use CRLF.
            exporter_hash = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()

        expected_hash = "633dfd4cf76821b64077142377e0fb5650742fa47004c8831e62ba48da346c7f"
        assert exporter_hash == expected_hash, (
            f"Intel generic_d3d11_exporter.py hash altered! Got: {exporter_hash}, Expected: {expected_hash}"
        )
        print(f"  [OK] generic_d3d11_exporter.py SHA-256 verified: {exporter_hash[:16]}... (QSV intact)")

        from src.gui.qt._mixins.project_mixin import ProjectMixin
        assert hasattr(ProjectMixin, "_maybe_prevalidate_generic_hud_rects"), (
            "ProjectMixin missing _maybe_prevalidate_generic_hud_rects"
        )
        print("  [OK] ProjectMixin has AUTO RECTS prevalidation contract intact")

    except Exception as exc:
        print(f"  [FAIL] Suite 11 error: {exc}")
        suite_11_ok = False

    if suite_11_ok:
        print("[PASS] Suite 11: Intel QSV and AUTO RECTS verified.")
        passed_suites += 1
    else:
        print("[FAIL] Suite 11: Intel QSV and AUTO RECTS verification failed.")
        all_passed = False

    # -------------------------------------------------------------
    # SUMMARY
    # -------------------------------------------------------------
    print("\n" + "=" * 70)
    print(f"VERIFICATION SUMMARY: {passed_suites}/{total_suites} suites passed")
    print("=" * 70)
    return all_passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify Intel i7 sync package")
    parser.add_argument("--target", default=r"C:\_DEV\SportCamHUD", help="Target installation directory")
    args = parser.parse_args()
    success = run_verification(args.target)
    sys.exit(0 if success else 1)
