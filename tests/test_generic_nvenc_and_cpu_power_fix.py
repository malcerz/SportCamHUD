"""Focused regression tests for Generic/NVENC routing and separated CPU/GPU power reporting."""
from __future__ import annotations

import ctypes
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

from src.gui.qt.tabs.render_tab import RenderTab
from src.gui.qt._mixins.render_mixin import RenderMixin
from src.monitoring.cpu_power_monitor import (
    CoreTempSharedDataEx,
    CpuPowerMonitor,
    parse_coretemp_package_power,
)
from src.monitoring.power_stats import PowerSnapshot, format_power, format_power_pair, freeze_power_stats
from src.ffmpeg.backend_capabilities import BackendCapabilities, resolve_auto_backend
from src.render_progress import RenderProgressState


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_generic_d3d11_keeps_generic_encoder_and_logs_actual_hw_encoder(tmp_path, monkeypatch):
    """Successful Generic D3D11 plan must NOT overwrite encoder='cpu' or log encoder=cpu."""
    import src.ffmpeg.generic_d3d11_exporter as gx
    from src.ffmpeg.hdr_color import VideoColorInfo
    from src.ffmpeg.streaming import stream_overlay_to_ffmpeg

    fake_color = VideoColorInfo(
        kind="hlg10", bit_depth=10, color_primaries="bt2020",
        color_transfer="arib-std-b67", color_space="bt2020nc", color_range="pc",
    )
    fake_plan = gx.GenericPlan(
        input_path=str(tmp_path / "in.mp4"),
        adapter_index=0,
        adapter_name="NVIDIA GeForce RTX 5070 Ti",
        encoder="hevc_nvenc",
        main10=True,
        full_range=True,
        out_w=1920,
        out_h=1080,
        fps_num=30000,
        fps_den=1001,
        target_kbps=5000,
        max_kbps=6250,
        buffer_kbits=10000,
        rotation=180,
        selection={"adapter": {"vendor_id": 0x10DE}},
    )
    monkeypatch.setattr(gx, "plan_generic_export", lambda *a, **k: fake_plan)

    spawned_args = {}

    class FakeProc:
        pid = 42424
        returncode = 0
        stdout = iter([])
        stats = {"encoder_name": "hevc_nvenc", "frames": 2}

        class _Stdin:
            def __init__(self):
                self.buffer = self
            def write(self, data): pass
            def flush(self): pass
            def close(self): pass

        stdin = _Stdin()

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

    def fake_spawn(plan, ffmpeg_exe, work_path, dur, n_frames, w, h, inline_gpmf, **kw):
        spawned_args["plan"] = plan
        return FakeProc()

    monkeypatch.setattr(gx, "GenericD3D11Process", fake_spawn)
    monkeypatch.setattr("src.ffmpeg.streaming.init_worker", lambda *a, **k: None)
    monkeypatch.setattr("src.ffmpeg.streaming.render_frame_bytes_job", lambda job: (job[0], b"\x00" * (w * h * 4)))
    w, h = 1920, 1080
    monkeypatch.setattr("os.path.exists", lambda p: True)
    monkeypatch.setattr("os.path.getsize", lambda p: 1024)
    monkeypatch.setattr("os.replace", lambda a, b: None)
    monkeypatch.setattr("subprocess.run", lambda *a, **k: SimpleNamespace(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr("src.ffmpeg.render_errors.validate_partial_output", lambda *a, **k: (True, 0.1, {"ok": True}))
    rot_calls = []
    monkeypatch.setattr(
        "src.ffmpeg.streaming._inject_rot180_displaymatrix",
        lambda out_p, rw, rh, **kw: rot_calls.append((rw, rh, kw)) or True,
    )

    log_path = tmp_path / "export.log"
    holder: dict = {}
    layout = {
        "global": {"font": "Arial", "text_outline": 2},
        "indicators": {"speed_text": {"form": "gauge", "enabled": True, "source": "gpmf"}},
    }
    provider = SimpleNamespace(
        frames=2, fps=30000 / 1001, frame_index_map=None, cache=SimpleNamespace(records=[]),
    )
    out = stream_overlay_to_ffmpeg(
        ffmpeg_exe="ffmpeg",
        input_files=[str(tmp_path / "in.mp4")],
        output_file=str(tmp_path / "out.mp4"),
        duration_s=2 / (30000 / 1001),
        start_dt_utc=None,
        tz_offset_hours=0.0,
        speed_samples=[(0.0, 10.0), (0.1, 11.0)],
        track_samples=[],
        alt_samples=[],
        font_path="",
        layout=layout,
        field_samples={},
        max_distance_m=None,
        encoder="generic",
        render_w=w,
        render_h=h,
        overlay_w=w,
        overlay_h=h,
        target_fps=30000 / 1001,
        workers=1,
        container_rotation=-180,
        rotation_degrees=180,
        active_process_holder=holder,
        export_log_path=str(log_path),
        prepared_hud_provider=provider,
    )
    assert out == 2
    assert rot_calls and rot_calls[0][2].get("backend_label") == "GENERIC D3D11"
    assert holder["actual_backend"] == "generic_d3d11"
    assert holder["actual_encoder"] == "hevc_nvenc"
    assert holder["fallback_reason"] == "none"
    assert "cpu_stream_metrics" not in holder
    log_txt = log_path.read_text(encoding="utf-8")
    assert "encoder=hevc_nvenc" in log_txt
    assert "encoder=cpu" not in log_txt


def test_generic_no_silent_cpu_fallback_logs_exact_reason(tmp_path, monkeypatch):
    """GenericFallback must raise RuntimeError by default and write exact fallback_reason."""
    import src.ffmpeg.generic_d3d11_exporter as gx
    from src.ffmpeg.streaming import stream_overlay_to_ffmpeg

    monkeypatch.delenv("TELEM_GENERIC_ALLOW_CPU_FALLBACK", raising=False)
    monkeypatch.setattr(
        gx, "plan_generic_export",
        lambda *a, **k: (_ for _ in ()).throw(gx.GenericFallback("probe hevc_nvenc failed: DXGI timeout")),
    )
    log_path = tmp_path / "export.log"
    holder: dict = {}
    layout = {"global": {"font": "Arial"}, "indicators": {}}
    with pytest.raises(RuntimeError, match="SILENT_CPU_FALLBACK=NO"):
        stream_overlay_to_ffmpeg(
            ffmpeg_exe="ffmpeg",
            input_files=[str(tmp_path / "in.mp4")],
            output_file=str(tmp_path / "out.mp4"),
            duration_s=1.0,
            start_dt_utc=None,
            tz_offset_hours=0.0,
            speed_samples=[],
            track_samples=[],
            alt_samples=[],
            font_path="",
            layout=layout,
            field_samples={},
            max_distance_m=None,
            encoder="generic",
            render_w=1920,
            render_h=1080,
            overlay_w=1920,
            overlay_h=1080,
            target_fps=30.0,
            active_process_holder=holder,
            export_log_path=str(log_path),
        )
    assert holder["fallback_reason"] == "probe hevc_nvenc failed: DXGI timeout"
    log_txt = log_path.read_text(encoding="utf-8")
    assert "probe hevc_nvenc failed: DXGI timeout" in log_txt


def test_explicit_cpu_selection_preserved_and_visible_in_gui_and_log(qapp, tmp_path):
    """Selecting Encoder=cpu in GUI (even if render_mode=gpu) must stay CPU and warn visibly."""
    tab = RenderTab()
    idx_gpu = tab.cmb_render_mode.findData("gpu")
    tab.cmb_render_mode.setCurrentIndex(idx_gpu)
    tab.cmb_encoder.setCurrentText("cpu")
    assert tab.cmb_encoder.currentText() == "cpu"
    assert not tab.lbl_cpu_mode_warning.isHidden()
    assert "Encoder=cpu" in tab.lbl_cpu_mode_warning.text()

    idx_cpu_mode = tab.cmb_render_mode.findData("cpu")
    tab.cmb_render_mode.setCurrentIndex(idx_cpu_mode)
    assert not tab.lbl_cpu_mode_warning.isHidden()
    assert "Tryb CPU" in tab.lbl_cpu_mode_warning.text()

    log_path = tmp_path / "cpu_explicit.log"
    from src.export_log import begin_export_log_session
    begin_export_log_session(
        log_path, output="out.mp4", backend="cpu", encoder="cpu", codec="hevc",
        profile="balanced", resolution="source", target_fps=29.97, bitrate="5M",
    )
    RenderMixin._finish_export_log(
        {
            "_export_log_path": str(log_path),
            "_final_power_snapshot": PowerSnapshot(
                source="Core Temp CPU Package Power",
                current_w=158.4, avg_w=155.2, max_w=161.0, energy_wh=0.043, samples=5,
            ),
            "_routing_info": {
                "requested_encoder": "cpu",
                "requested_render_mode": "gpu",
                "actual_backend": "cpu",
                "actual_encoder": "libx265",
                "fallback_reason": "none",
            },
        },
        "completed",
    )
    txt = log_path.read_text(encoding="utf-8")
    assert "actual_encoder=libx265" in txt
    assert "CPU Package Power" in txt
    assert "NVIDIA NVML" not in txt


def test_cpu_render_does_not_attach_nvml_and_gpu_separates_cpu_power(qapp, monkeypatch):
    """In CPU mode NvmlPowerMonitor must never be used; in GPU mode GPU and CPU stay separate."""
    monkeypatch.setattr("src.gui.qt._mixins.render_mixin.NvmlPowerMonitor", lambda *a, **k: (_ for _ in ()).throw(AssertionError("NVML called")), raising=False)

    gpu_snap = PowerSnapshot(
        source="NVIDIA NVML", current_w=40.4, avg_w=43.1, max_w=48.0, energy_wh=0.893, samples=20,
    )
    cpu_snap = PowerSnapshot(
        source="Core Temp CPU Package Power", current_w=158.4, avg_w=152.0, max_w=164.0, energy_wh=3.150, samples=20,
    )
    combined = format_power_pair(gpu_snap, cpu_snap, compact=False, separator="\n")
    lines = combined.splitlines()
    assert len(lines) == 2
    assert "GPU Board Power" in lines[0] and "NVIDIA NVML" in lines[0] and "energia GPU" in lines[0]
    assert "CPU Package Power" in lines[1] and "Core Temp CPU Package Power" in lines[1] and "energia CPU" in lines[1]
    # Must NOT sum GPU + CPU (195.1 W or 4.043 Wh must not appear)
    assert "195.1" not in combined
    assert "4.043" not in combined

    # When CPU power is unavailable without admin, omit it silently (no "niedostępne").
    unavail_cpu = PowerSnapshot(source="CPU Package Power", samples=0, reason="brak sensora")
    gpu_only = format_power_pair(gpu_snap, unavail_cpu, compact=False, separator="\n")
    assert "NVIDIA NVML" in gpu_only
    assert "CPU Package Power" not in gpu_only
    assert "niedostępne" not in gpu_only
    assert format_power(unavail_cpu) == ""


def test_coretemp_ignores_105w_tdp_and_integrates_wh_over_time():
    """Core Temp parser must use fPower[0] (actual watts), NOT uiTdp[0] (105 W)."""
    data = CoreTempSharedDataEx()
    data.uiCoreCnt = 16
    data.uiCPUCnt = 1
    data.ucTdpSupported = 1
    data.ucPowerSupported = 1
    data.uiStructVersion = 2
    data.uiTdp[0] = 105
    data.fPower[0] = 158.4
    raw = bytes(data)
    watts = parse_coretemp_package_power(raw)
    assert abs(watts - 158.4) < 1e-3

    # Verify CpuPowerMonitor Wh integration from actual elapsed time (not TDP):
    mon = CpuPowerMonitor(interval=0.5, enabled=True)
    mon.source = "Core Temp CPU Package Power"
    mon._accept(150.0, 100.0)
    mon._accept(160.0, 102.0)
    mon._accept(170.0, 104.0)
    st = mon.stop()
    # (150+160)/2 * 2s + (160+170)/2 * 2s = 310 + 330 = 640 Ws = 0.17778 Wh; avg = 160 W, max = 170 W
    assert st["samples"] == 3
    assert abs(st["max_w"] - 170.0) < 1e-6
    assert abs(st["avg_w"] - 160.0) < 1e-6
    assert abs(st["energy_wh"] - (640.0 / 3600.0)) < 1e-6


def test_encoder_auto_on_rtx_5070_ti_picks_hevc_nvenc_main10(qapp, monkeypatch):
    """Encoder=auto on NVIDIA-only system selects nv -> HEVC Main10."""
    caps = BackendCapabilities(
        amd_available=False, amd_reason="none",
        nvidia_available=True, nvidia_reason="NVIDIA GeForce RTX 5070 Ti",
        nvidia_h264_nvenc=True, nvidia_hevc_nvenc=True, nvidia_av1_nvenc=True,
        nvidia_legacy_cuda=True, nvidia_native_d3d11=True,
        nvidia_codecs=["h264", "hevc", "av1"],
        intel_available=False, intel_reason="none",
        cpu_available=True, cpu_reason="Available",
    )
    assert resolve_auto_backend(caps) == "nv"
    monkeypatch.setattr("src.ffmpeg.backend_capabilities.query_backend_capabilities", lambda *a, **k: caps)
    tab = RenderTab()
    tab._populate_encoders(preserve_selection=False, requested_encoder="auto")
    tab._populate_nvidia_codecs(preserve_selection=False)
    assert tab.cmb_encoder.currentText() == "auto"
    assert tab.cmb_nvidia_codec.currentData() == "hevc_main10"


def test_gui_popup_and_export_log_keep_fps_intervals_distinct_and_consistent(qapp, tmp_path, monkeypatch):
    """GUI popup and export.log must distinguish active pipeline, stream loop, and total session FPS."""
    from src.export_log import begin_export_log_session, end_export_log_session
    from PySide6.QtWidgets import QMessageBox

    tab = RenderTab()
    tab._render_total = 180
    tab._last_power_snapshot = None
    tab._last_cpu_power_snapshot = None
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))

    stats = {
        "frames_rendered": 180,
        "pipeline_fps": 107.01,
        "real_export_fps": 51.43,
        "render_fps": 51.43,
        "user_effective_fps": 33.80,
        "total_wall_seconds": 5.325,
        "startup_seconds": 1.81,
        "frame_render_seconds": 1.682,
        "finalization_seconds": 0.42,
    }
    tab._show_export_finished_popup(stats, "out.mp4", 5.325)
    assert len(messages) == 1
    popup = messages[0]
    assert "Średnia wydajność (potok): 51.4 FPS" in popup
    assert "Aktywny potok klatek: 107.0 FPS" in popup
    assert "Efektywna sesji (całkowita): 33.8 FPS" in popup
    assert tab._last_export_fps == pytest.approx(51.43)

    log_path = tmp_path / "generic_fps.log"
    begin_export_log_session(
        log_path, output="out.mp4", backend="generic", encoder="generic", codec="hevc",
        profile="balanced", resolution="source", target_fps=29.97, bitrate="5M",
    )
    end_export_log_session(log_path, "completed", detail="output=out.mp4", stats=stats)
    log_txt = log_path.read_text(encoding="utf-8")
    assert "Frames Rendered:    180" in log_txt
    assert "Pipeline FPS (Active): 107.01 FPS" in log_txt
    assert "Render FPS (Loop):  51.43 FPS" in log_txt
    assert "User Effective FPS: 33.80 FPS" in log_txt
    assert "Total Wall Time:    5.33 s" in log_txt
    assert "Frame Render Time:  1.68 s" in log_txt


def test_generic_stream_metrics_consistent_across_queue_statusbar_popup_and_log(qapp, tmp_path, monkeypatch):
    """Generic stream metrics must stay consistent across RenderTab statusbar, queue, popup, and log."""
    from src.gui.export_queue import ExportJob, ExportQueue
    from src.render_progress import RenderProgressState
    from PySide6.QtWidgets import QMessageBox

    q = ExportQueue(appdata_dir=tmp_path)
    job = ExportJob(job_id="generic-180", output_path=str(tmp_path / "g.mp4"))
    job.render_status = "rendering"
    q._jobs = [job]

    stats = {
        "total_overlay_frames": 180,
        "frames_rendered": 180,
        "pipeline_fps": 107.01,
        "real_export_fps": 51.43,
        "render_fps": 51.43,
        "user_effective_fps": 33.80,
        "frame_render_seconds": 1.682,
        "finalization_seconds": 0.42,
        "total_wall_seconds": 5.325,
    }
    q.notify_render_done(
        "generic-180",
        success=True,
        output_path=job.output_path,
        elapsed_s=5.325,
        average_fps=stats["real_export_fps"],
        codec="hevc_nvenc",
        frame_render_elapsed_s=stats["frame_render_seconds"],
        finalization_elapsed_s=stats["finalization_seconds"],
        effective_fps=stats["user_effective_fps"],
    )
    assert job.average_fps == pytest.approx(51.43)
    assert job.effective_fps == pytest.approx(33.80)
    assert job.frame_render_elapsed_s == pytest.approx(1.682)
    assert job.finalization_elapsed_s == pytest.approx(0.42)

    tab = RenderTab()
    tab._rendering = True
    tab._render_state_enabled = True
    tab._render_generation_id = 77
    tab._render_total = 180
    tab._export_queue = None
    tab._last_power_snapshot = None
    tab._last_cpu_power_snapshot = None
    monkeypatch.setattr(tab, "_end_render", lambda: setattr(tab, "_rendering", False))

    tab._on_render_state(
        RenderProgressState(
            generation_id=77,
            state="completed",
            phase="complete",
            completed=True,
            frame=180,
            total_frames=180,
            elapsed_s=5.325,
            fps=51.43,
            fps_average=51.43,
        )
    )
    assert "51.4" in tab.lbl_stats.text()

    popups = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: popups.append(args[2]))
    tab._show_export_finished_popup(stats, job.output_path, 5.325)
    assert "51.4 FPS" in popups[0]
    assert "107.0 FPS" in popups[0]
    assert "33.8 FPS" in popups[0]
