"""P10.59E4 regression tests: Generic D3D11 average QP flow and zero/AV1 guards."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from src.export_log import end_export_log_session
from src.ffmpeg.export_stats import (
    is_av1_quality_metric,
    resolve_render_avg_qp,
    summarize_generic_qp_stats,
)
from src.gui.export_queue import ExportJob, ExportQueue
from src.gui.qt._mixins.render_mixin import RenderMixin
from src.render_progress import RenderProgressState, format_render_progress_status


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication(sys.argv)


def test_summarize_generic_qp_divides_by_qp_samples_not_total_frames():
    res = summarize_generic_qp_stats({
        "actual_encoder": "amf_native",
        "frames_encoded": 60,
        "qp_samples": 45,
        "qp_sum": 1053.0,
        "qp_min": 13,
        "qp_max": 28,
    })
    assert res["is_av1"] is False
    assert res["qp_samples"] == 45
    assert res["avg_qp"] == pytest.approx(1053.0 / 45.0)
    assert res["qp_avg"] == pytest.approx(23.4)
    assert res["qp_min"] == 13
    assert res["qp_max"] == 28


def test_summarize_generic_qp_zero_samples_and_av1_never_fake_qp():
    zero_res = summarize_generic_qp_stats({
        "actual_encoder": "hevc_nvenc",
        "frames_encoded": 60,
        "qp_samples": 0,
        "qp_sum": 0.0,
        "qp_min": 0,
        "qp_max": 0,
    })
    assert zero_res["avg_qp"] is None
    assert zero_res["qp_min"] is None
    assert zero_res["qp_max"] is None
    assert zero_res["qp_samples"] == 0

    for av1_enc in ("av1_nvenc", "av1_qsv", "av1_amf"):
        av1_res = summarize_generic_qp_stats({
            "actual_encoder": av1_enc,
            "frames_encoded": 60,
            "qp_samples": 60,
            "qp_sum": 7200.0,
            "qp_min": 90,
            "qp_max": 140,
        })
        assert av1_res["is_av1"] is True
        assert av1_res["avg_qp"] is None
        assert av1_res["qp_min"] is None
        assert av1_res["qp_max"] is None
        assert is_av1_quality_metric({"actual_encoder": av1_enc}) is True


def test_generic_qp_end_to_end_stats_log_popup_queue_and_status(qapp, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox
    from src.gui.qt.tabs.render_tab import RenderTab

    # 1. Build ret_stats through the same holder path RenderMixin._render_pipeline uses.
    holder_with_qp = {
        "actual_backend": "generic_d3d11",
        "actual_encoder": "amf_native",
        "actual_adapter": "AMD Radeon (TM) Graphics",
        "fallback_reason": "none",
        "stream_metrics": {"frames_rendered": 60, "pipeline_fps": 30.0, "real_export_fps": 18.0, "render_fps": 18.0},
        "generic_stats": {
            "encoder_name": "amf_native",
            "frames_encoded": 60,
            "qp_samples": 45,
            "qp_sum": 1053.0,
            "qp_min": 13,
            "qp_max": 28,
        },
    }
    gen_stats = holder_with_qp["generic_stats"]
    qp_summary = summarize_generic_qp_stats(gen_stats)
    ret_stats = {
        "generation_id": 7,
        "actual_backend": holder_with_qp["actual_backend"],
        "actual_encoder": holder_with_qp["actual_encoder"],
        "actual_adapter": holder_with_qp["actual_adapter"],
        "frames_rendered": 60,
        "real_export_fps": 18.0,
        "generic_stats": gen_stats,
        "qp_samples": qp_summary["qp_samples"],
        "avg_qp": qp_summary["avg_qp"],
        "qp_avg": qp_summary["qp_avg"],
        "qp_min": qp_summary["qp_min"],
        "qp_max": qp_summary["qp_max"],
        "quant_metric": qp_summary["quant_metric"],
        "quant_source": qp_summary["quant_source"],
    }
    assert resolve_render_avg_qp(ret_stats, generation_id=7) == pytest.approx(23.4)

    # 2. Export log records real avg_qp / min / max
    log_file = tmp_path / "export_qp.log"
    end_export_log_session(log_file, "completed", detail="output=out.mp4", stats=ret_stats)
    log_txt = log_file.read_text(encoding="utf-8")
    assert "avg_qp: 23.4" in log_txt
    assert "qp_min: 13" in log_txt
    assert "qp_max: 28" in log_txt

    # 3. Summary popup and RenderTab status display real avg_qp
    captured = []
    monkeypatch.setattr(QMessageBox, "information", lambda _s, _t, msg: captured.append(msg))
    tab = RenderTab()
    try:
        tab._rendering = True
        tab._render_generation_id = 7
        tab._show_export_finished_popup(ret_stats, "out.mp4", 3.3)
        assert "Średnie QP: 23.4" in captured[-1]

        snap_done = RenderProgressState(
            generation_id=7, state="completed", phase="complete", completed=True,
            frame=60, total_frames=60, fps=18.0, elapsed_s=3.3,
            avg_qp=ret_stats["avg_qp"], rate_control="VBR",
        )
        tab._on_render_state(snap_done)
        assert "QP avg: 23.4" in tab.lbl_stats.text()
    finally:
        tab.close()
        tab.deleteLater()

    # 4. ExportQueue stores average_qp and formats it on card
    q = ExportQueue(appdata_dir=tmp_path / "queue_roaming")
    job = ExportJob(job_id="gen_qp_1", video_paths=["v.mp4"], output_path="o.mp4")
    q.add_job(job)
    q.notify_render_done(
        job.job_id,
        success=True,
        output_path="o.mp4",
        elapsed_s=3.3,
        average_fps=18.0,
        average_qp=resolve_render_avg_qp(ret_stats, generation_id=7),
        codec=ret_stats["actual_encoder"],
        actual_adapter=ret_stats["actual_adapter"],
        actual_encoder=ret_stats["actual_encoder"],
    )
    stored = q.get_jobs()[0]
    assert stored.average_qp == pytest.approx(23.4)
    stored.is_expanded = True
    mock_tab = MagicMock()
    mock_tab._fmt_time.return_value = "00:03"
    card_txt = RenderTab._queue_job_text(mock_tab, stored)
    assert "Średnie QP: 23.4" in card_txt


def test_generic_no_qp_and_av1_hide_qp_across_log_popup_queue_and_status(qapp, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox
    from src.gui.qt.tabs.render_tab import RenderTab

    captured = []
    monkeypatch.setattr(QMessageBox, "information", lambda _s, _t, msg: captured.append(msg))

    for case_name, raw_stats in (
        ("no_samples", {
            "generation_id": 8,
            "actual_backend": "generic_d3d11",
            "actual_encoder": "hevc_nvenc",
            "frames_encoded": 60,
            "qp_samples": 0,
            "qp_sum": 0.0,
            "qp_min": 0,
            "qp_max": 0,
        }),
        ("av1", {
            "generation_id": 9,
            "actual_backend": "generic_d3d11",
            "actual_encoder": "av1_nvenc",
            "frames_encoded": 60,
            "qp_samples": 60,
            "qp_sum": 7200.0,
            "qp_min": 100,
            "qp_max": 130,
        }),
    ):
        qp_summary = summarize_generic_qp_stats(raw_stats)
        stats = {
            "generation_id": raw_stats["generation_id"],
            "actual_backend": "generic_d3d11",
            "actual_encoder": raw_stats["actual_encoder"],
            "frames_rendered": 60,
            "real_export_fps": 20.0,
            "qp_samples": qp_summary["qp_samples"],
            "avg_qp": qp_summary["avg_qp"],
            "qp_min": qp_summary["qp_min"],
            "qp_max": qp_summary["qp_max"],
            "is_av1": qp_summary["is_av1"],
        }
        assert resolve_render_avg_qp(stats, generation_id=raw_stats["generation_id"]) is None

        log_file = tmp_path / f"{case_name}.log"
        end_export_log_session(log_file, "completed", detail="output=out.mp4", stats=stats)
        log_txt = log_file.read_text(encoding="utf-8")
        assert "avg_qp:" not in log_txt
        assert "qp_min:" not in log_txt
        assert "qp_max:" not in log_txt

        tab = RenderTab()
        try:
            tab._rendering = True
            tab._render_generation_id = raw_stats["generation_id"]
            tab._show_export_finished_popup(stats, "out.mp4", 3.0)
            assert "QP" not in captured[-1]

            # E1a protection: stale compression_text without rate_control stays hidden
            snap = RenderProgressState(
                generation_id=raw_stats["generation_id"], state="completed", phase="complete", completed=True,
                frame=60, total_frames=60, fps=20.0, elapsed_s=3.0,
                avg_qp=None, rate_control="", compression_text="QP: 99.0",
            )
            assert "QP" not in format_render_progress_status(snap)
            tab._on_render_state(snap)
            assert "QP" not in tab.lbl_stats.text()
        finally:
            tab.close()
            tab.deleteLater()

        q = ExportQueue(appdata_dir=tmp_path / f"q_{case_name}")
        job = ExportJob(job_id=f"job_{case_name}", video_paths=["v.mp4"], output_path="o.mp4")
        q.add_job(job)
        q.notify_render_done(
            job.job_id,
            success=True,
            output_path="o.mp4",
            elapsed_s=3.0,
            average_fps=20.0,
            average_qp=resolve_render_avg_qp(stats, generation_id=raw_stats["generation_id"]),
            codec=raw_stats["actual_encoder"],
            actual_encoder=raw_stats["actual_encoder"],
        )
        stored = q.get_jobs()[0]
        assert stored.average_qp is None
        stored.is_expanded = True
        mock_tab = MagicMock()
        mock_tab._fmt_time.return_value = "00:03"
        assert "QP" not in RenderTab._queue_job_text(mock_tab, stored)


def test_render_mixin_and_generic_exporter_finish_pipeline_populate_avg_qp():
    import ctypes
    import threading
    from src.ffmpeg import generic_d3d11 as tg
    from src.ffmpeg.generic_d3d11_exporter import GenericD3D11Process

    # 1. GenericD3D11Process._finish_pipeline populates avg_qp from qp_sum / qp_samples
    def _fake_finish(st_ptr):
        st = ctypes.cast(st_ptr, ctypes.POINTER(tg.ScHGenericPipelineStats)).contents
        st.frames_encoded = 60
        st.qp_samples = 45
        st.qp_sum = 1053.0
        st.qp_min = 13
        st.qp_max = 28
        return 0

    proc = GenericD3D11Process.__new__(GenericD3D11Process)
    proc._lock = threading.Lock()
    proc._closed = False
    proc._preview_tap = None
    proc._lib = SimpleNamespace(sc_h_generic_pipeline_finish=_fake_finish)
    proc.open_ms = 5.0
    proc._rects = None
    proc._n_rects = 0
    proc.rect_area_pct = 100.0
    proc._audit_mask = None
    proc.plan = SimpleNamespace(diagnostic_only=False)
    proc.hud_mode = "full"
    proc.pipeline_info = {"encoder_name": "amf_native", "adapter_name": "AMD Radeon (TM) Graphics"}
    proc.gpu_hud = False
    proc.gpu_hud_summary = None
    proc.producer_gap_ms = []
    proc.step_ms = []
    proc._failed = ""
    proc._resolved_scaler = "bilinear"
    proc._resolved_scaler_detail = {}
    assert proc._finish_pipeline() == 0
    assert proc.stats["avg_qp"] == pytest.approx(23.4)
    assert proc.stats["qp_min"] == 13
    assert proc.stats["qp_max"] == 28
    assert proc.stats["qp_samples"] == 45

    # 2. RenderMixin._merge_generic_qp_stats transfers avg_qp into ret_stats
    ret_stats = {"actual_backend": "generic_d3d11", "actual_encoder": "amf_native"}
    holder = {"actual_backend": "generic_d3d11", "generic_stats": proc.stats}
    assert RenderMixin._merge_generic_qp_stats(ret_stats, holder) is True
    assert ret_stats["avg_qp"] == pytest.approx(23.4)
    assert ret_stats["qp_min"] == 13
    assert ret_stats["qp_max"] == 28
    assert ret_stats["quant_source"] == "generic_d3d11_native"

    # 3. Stale generation_id does not leak previous avg_qp (E1a)
    assert resolve_render_avg_qp({"generation_id": 1, "avg_qp": 22.5}, generation_id=2) is None

    # 4. GenericD3D11Process._finish_pipeline with qp_samples=0 leaves avg_qp=None (no fake 0)
    def _fake_finish_zero(st_ptr):
        st = ctypes.cast(st_ptr, ctypes.POINTER(tg.ScHGenericPipelineStats)).contents
        st.frames_encoded = 60
        st.qp_samples = 0
        st.qp_sum = 0.0
        st.qp_min = 0
        st.qp_max = 0
        return 0

    proc._closed = False
    proc._lib = SimpleNamespace(sc_h_generic_pipeline_finish=_fake_finish_zero)
    proc.pipeline_info = {"encoder_name": "hevc_nvenc", "adapter_name": "NVIDIA"}
    assert proc._finish_pipeline() == 0
    assert proc.stats["avg_qp"] is None
    assert proc.stats["qp_min"] is None
    assert proc.stats["qp_max"] is None
    ret_zero = {"actual_backend": "generic_d3d11", "actual_encoder": "hevc_nvenc"}
    assert RenderMixin._merge_generic_qp_stats(ret_zero, {"actual_backend": "generic_d3d11", "generic_stats": proc.stats}) is True
    assert ret_zero.get("avg_qp") is None
    assert resolve_render_avg_qp(ret_zero, generation_id=None) is None


def test_compute_fast_telemetry_states_handles_none_absolute_start_dt():
    from datetime import datetime, timezone
    from src.telemetry_states_fast import compute_fast_telemetry_states

    clip_without_dt = SimpleNamespace(
        global_start_s=0.0,
        global_end_s=2.0,
        local_start_s=0.0,
        absolute_start_dt=None,
    )
    timeline = SimpleNamespace(clip_count=1, clips=[clip_without_dt])
    base = datetime(2026, 9, 11, 10, 0, 0, tzinfo=timezone.utc)
    telemetry = SimpleNamespace(
        start_dt_utc=base,
        resolve_samples=lambda _field, _src="fit": [],
        get_interpolated_state=lambda *_a, **_kw: {},
        fit_data={},
    )
    # Must cover both clip range (< global_end_s) and tail (>= global_end_s) without AttributeError
    states = compute_fast_telemetry_states(telemetry, timeline, export_frames=10, fps=3.0)
    assert len(states) == 10


def test_runtime_dist_check_dev_tree_vs_clean_dist_gate(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import runtime_dist_check as rdc

    # Strict clean-dist mode rejects non-runtime dead backups and legacy names anywhere in tree.
    fake_dist = tmp_path / "dist"
    (fake_dist / "runtime").mkdir(parents=True)
    (fake_dist / "Raporty").mkdir(parents=True)
    (fake_dist / "Raporty" / "old.dll.bak_1").write_bytes(b"backup")
    strict = rdc.verify_dist(fake_dist, require_pe=False, dev_tree=False)
    assert any("dead backup in distribution: Raporty/old.dll.bak_1" in p for p in strict["problems"])

    # Dev-tree mode skips workspace dirs outside runtime/ while still flagging dead backups inside runtime/.
    dev_scoped = rdc.verify_dist(fake_dist, require_pe=False, dev_tree=True)
    assert not any("Raporty/old.dll.bak_1" in p for p in dev_scoped["problems"])
    (fake_dist / "runtime" / "bad.dll.bak_1").write_bytes(b"backup")
    dev_with_runtime_bak = rdc.verify_dist(fake_dist, require_pe=False, dev_tree=True)
    assert any("dead backup in distribution: runtime/bad.dll.bak_1" in p for p in dev_with_runtime_bak["problems"])

