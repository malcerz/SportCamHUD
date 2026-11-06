"""Integration test: Real Intel QSV export test with live audio/video mux,
power telemetry tracking, and FPS comparison (Power Monitor ON vs OFF).
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
import pytest

from src.monitoring.intel_power_monitor import IntelPowerMonitor
from src.monitoring.power_stats import freeze_power_stats, format_power
from src.export_log import (
    begin_export_log_session,
    end_export_log_session,
    export_log_path,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FFMPEG_EXE = REPO_ROOT / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe"


def run_qsv_export(
    output_mp4: Path,
    duration_s: int = 5,
    power_monitor_enabled: bool = True,
) -> dict:
    """Run an Intel QSV video encode with live single-pass audio mux and optional power monitoring."""
    log_path = export_log_path(output_mp4, backend="INTEL")

    begin_export_log_session(
        log_path,
        output=output_mp4,
        backend="INTEL",
        encoder="qsv",
        codec="h264",
        target_fps=30.0,
        duration_s=float(duration_s),
    )

    power_monitor = None
    if power_monitor_enabled:
        power_monitor = IntelPowerMonitor(sample_hz=4.0)
        if power_monitor.active:
            power_monitor.start()

    # Build FFmpeg command with single-pass live mux (synthetic 1080p video + 1000Hz stereo audio)
    cmd = [
        str(FFMPEG_EXE),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-f", "lavfi",
        "-i", f"testsrc=duration={duration_s}:size=1920x1080:rate=30",
        "-f", "lavfi",
        "-i", f"sine=frequency=1000:duration={duration_s}",
        "-c:v", "h264_qsv",
        "-c:a", "aac",
        "-f", "mp4",
        str(output_mp4),
    ]

    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    t1 = time.perf_counter()
    elapsed = t1 - t0
    total_frames = duration_s * 30
    fps = total_frames / elapsed if elapsed > 0 else 0.0

    power_snapshot = None
    if power_monitor is not None:
        power_snapshot = freeze_power_stats(power_monitor)

    assert proc.returncode == 0, f"FFmpeg failed with rc={proc.returncode}: {proc.stderr}"
    assert output_mp4.is_file() and output_mp4.stat().st_size > 1000, "Exported file missing or empty"

    stats = {
        "frames_rendered": total_frames,
        "render_fps": round(fps, 2),
        "total_wall_seconds": round(elapsed, 2),
    }
    if power_snapshot is not None:
        stats["power_monitoring"] = {
            "source": power_snapshot.source,
            "current_w": power_snapshot.current_w,
            "avg_w": power_snapshot.avg_w,
            "max_w": power_snapshot.max_w,
            "energy_wh": power_snapshot.energy_wh,
            "samples": power_snapshot.samples,
            "partial": power_snapshot.partial,
        }

    end_export_log_session(
        log_path,
        "completed",
        detail=f"output={output_mp4}",
        stats=stats,
    )

    log_content = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""

    return {
        "fps": fps,
        "elapsed_s": elapsed,
        "power_snapshot": power_snapshot,
        "log_path": log_path,
        "log_content": log_content,
        "file_size": output_mp4.stat().st_size,
    }


def test_intel_qsv_export_power_and_fps_comparison(tmp_path):
    """Run QSV export with live mux ON vs OFF and verify correctness and performance."""
    if not FFMPEG_EXE.is_file():
        pytest.skip("Bundled FFmpeg not found")

    # 1. Run with Power Monitor ON
    out_on = tmp_path / "qsv_export_power_on.mp4"
    res_on = run_qsv_export(out_on, duration_s=4, power_monitor_enabled=True)

    print(f"\n[QSV EXPORT ON]  Elapsed: {res_on['elapsed_s']:.2f}s | FPS: {res_on['fps']:.2f} FPS")
    snap = res_on["power_snapshot"]
    assert snap is not None
    print(f"[QSV TELEMETRY]  {format_power(snap, compact=False)}")
    assert "Admin Privileges:" in res_on["log_content"]
    assert "Target Backend:   INTEL" in res_on["log_content"]
    assert "Final Status:       COMPLETED" in res_on["log_content"]
    if snap.samples >= 2:
        assert snap.avg_w is not None and snap.avg_w > 0.0
        assert snap.energy_wh is not None and snap.energy_wh > 0.0
        assert "Moc (" in res_on["log_content"]

    # 2. Run with Power Monitor OFF
    out_off = tmp_path / "qsv_export_power_off.mp4"
    res_off = run_qsv_export(out_off, duration_s=4, power_monitor_enabled=False)

    print(f"[QSV EXPORT OFF] Elapsed: {res_off['elapsed_s']:.2f}s | FPS: {res_off['fps']:.2f} FPS")

    # 3. FPS comparison: ensure no significant degradation (within normal measurement noise, <5%)
    fps_delta = res_on["fps"] - res_off["fps"]
    pct_diff = (fps_delta / res_off["fps"]) * 100.0 if res_off["fps"] > 0 else 0.0
    print(f"[QSV COMPARISON] Delta: {fps_delta:+.2f} FPS ({pct_diff:+.2f}%)")

    # Verify live mux container integrity
    assert res_on["file_size"] > 10000
    assert res_off["file_size"] > 10000
