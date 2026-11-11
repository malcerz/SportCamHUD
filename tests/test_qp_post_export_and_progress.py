"""Analiza QP po eksporcie + pasek postępu = wyłącznie zakodowane klatki.

Sprawdza:
  - checkbox „Analiza QP po eksporcie” (domyślnie OFF, zapamiętywany, w wierszu podglądu HUD),
  - snapshot ustawienia per zadanie kolejki,
  - etap ``qp_analysis`` jako końcowy etap zadania (slot renderu zajęty, brak równoległego eksportu),
  - błąd / anulowanie analizy nie zmienia sukcesu eksportu ani pliku MP4,
  - ponowienie analizy i przerwanie przy restarcie,
  - odrzucenie Slice QP (SLICE_ONLY) jako „rzeczywistego QP”,
  - rzeczywiste, zmienne QP z istniejącego analizatora (x265, EXACT),
  - mapowanie postępu: prep = 0%, klatki 0..100%, finalizacja = 100%.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from src.gui.export_queue import ExportJob, ExportQueue
from src.render_progress import RenderProgressTracker

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = ROOT / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe"


def make_job(qp: bool, **kw) -> ExportJob:
    opts = {"encoder": "intel", "qp_analysis_after_export": qp}
    d = dict(video_paths=["Video/test.mp4"], layout={"indicators": {}}, options=opts,
             output_path=kw.pop("output_path", "out.mp4"))
    d.update(kw)
    return ExportJob(**d)


class FakeAnalysis:
    """Controllable stand-in for run_post_export_qp_analysis."""

    def __init__(self, summary=None, block=False, raise_exc=None):
        self.summary = summary or {"status": "done", "avg": 24.5, "min": 18, "max": 33,
                                   "frames": 30, "elapsed_s": 0.4, "error": "",
                                   "frame_qp_avg": [24.0] * 30, "histogram": {"24": 1}}
        self.block = block
        self.raise_exc = raise_exc
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = []

    def __call__(self, path, *, job_id="", cancel_event=None, progress_cb=None,
                 report_dir=None, total_frames_cb=None, **_):
        self.calls.append(path)
        self.started.set()
        if total_frames_cb:
            total_frames_cb(30)
        if progress_cb:
            progress_cb(50, 15)
        if self.raise_exc:
            raise self.raise_exc
        if self.block:
            while not self.release.is_set():
                if cancel_event is not None and cancel_event.is_set():
                    return {"status": "cancelled", "error": "Anulowano analizę QP.", "frames": 15}
                time.sleep(0.01)
        return dict(self.summary)


@pytest.fixture
def queue(tmp_path):
    q = ExportQueue(appdata_dir=tmp_path)
    yield q
    q.stop()
    q.wait_qp_idle(5)


def _start_active(q: ExportQueue, job: ExportJob) -> None:
    q.add_job(job)
    with q._lock:
        q._active_render_id = job.job_id
    job.render_status = "running"


def _wait(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


# ── per-job snapshot ────────────────────────────────────────────────────────

def test_snapshot_bound_to_job_at_creation():
    on = make_job(True)
    off = make_job(False)
    assert on.qp_analysis_enabled is True and on.qp_analysis_status == "pending"
    assert off.qp_analysis_enabled is False and off.qp_analysis_status == "off"
    # A later GUI change produces new options for NEW jobs only.
    gui_options = {"qp_analysis_after_export": False}
    new_job = make_job(False, options=gui_options)
    assert on.qp_analysis_enabled is True
    assert new_job.qp_analysis_enabled is False


# ── queue lifecycle ─────────────────────────────────────────────────────────

def test_job_not_done_before_analysis_and_slot_held(queue, monkeypatch, tmp_path):
    fake = FakeAnalysis(block=True)
    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", fake)
    job = make_job(True, output_path=str(tmp_path / "a.mp4"))
    nxt = make_job(False, output_path=str(tmp_path / "b.mp4"))
    _start_active(queue, job)
    queue.add_job(nxt)
    started = []
    queue.set_render_callback(lambda j: started.append(j.job_id))

    queue.notify_render_done(job.job_id, success=True, output_path=job.output_path)
    assert fake.started.wait(2)
    assert job.render_status == "qp_analysis"
    assert job.render_progress == 1.0          # export bar stays at 100%
    assert not job.is_done()
    assert queue.get_active_render_id() == job.job_id
    queue._try_start_render()                  # scheduler must not start the next export
    assert started == [] and nxt.render_status == "queued"
    assert job.qp_analysis_frames_total == 30 and job.qp_analysis_frames_done == 15

    fake.release.set()
    assert _wait(lambda: job.render_status == "done")
    assert job.qp_analysis_status == "done"
    assert job.qp_analysis_result["avg"] == 24.5
    assert "frame_qp_avg" not in job.qp_analysis_result   # series kept in the report, not the queue file
    assert queue.get_active_render_id() is None
    queue._try_start_render()
    assert started == [nxt.job_id]


def test_no_analysis_when_disabled(queue, monkeypatch):
    fake = FakeAnalysis()
    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", fake)
    job = make_job(False)
    _start_active(queue, job)
    queue.notify_render_done(job.job_id, success=True)
    assert job.render_status == "done" and job.qp_analysis_status == "off"
    assert fake.calls == [] and queue.get_active_render_id() is None


def test_failed_export_never_runs_analysis(queue, monkeypatch):
    fake = FakeAnalysis()
    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", fake)
    job = make_job(True)
    _start_active(queue, job)
    queue.notify_render_done(job.job_id, success=False, error_message="boom")
    assert job.render_status == "error" and fake.calls == []


def test_analysis_error_keeps_export_success(queue, monkeypatch, tmp_path):
    fake = FakeAnalysis(raise_exc=RuntimeError("analyzer crashed"))
    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", fake)
    out = tmp_path / "ok.mp4"
    out.write_bytes(b"x" * 100)
    job = make_job(True, output_path=str(out))
    _start_active(queue, job)
    queue.notify_render_done(job.job_id, success=True, output_path=str(out))
    assert _wait(lambda: job.render_status == "done")
    assert job.qp_analysis_status == "error"
    assert "analyzer crashed" in job.qp_analysis_error
    assert out.read_bytes() == b"x" * 100


def test_cancel_only_cancels_analysis_and_retry(queue, monkeypatch, tmp_path):
    fake = FakeAnalysis(block=True)
    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", fake)
    out = tmp_path / "keep.mp4"
    out.write_bytes(b"mp4-data")
    job = make_job(True, output_path=str(out))
    _start_active(queue, job)
    queue.notify_render_done(job.job_id, success=True, output_path=str(out))
    assert fake.started.wait(2)
    assert queue.cancel_active_render() is True     # STOP during the QP stage
    assert _wait(lambda: job.render_status == "done")
    assert job.qp_analysis_status == "cancelled"
    assert out.read_bytes() == b"mp4-data"          # MP4 untouched
    assert queue.get_active_render_id() is None

    # Retry only the analysis (no re-encode)
    fake2 = FakeAnalysis()
    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", fake2)
    assert queue.retry_qp_analysis(job.job_id) is True
    assert _wait(lambda: job.qp_analysis_status == "done")
    assert job.render_status == "done"
    assert fake2.calls == [str(out)]


def test_requeue_resets_qp_state(queue, monkeypatch):
    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", FakeAnalysis())
    job = make_job(True)
    _start_active(queue, job)
    queue.notify_render_done(job.job_id, success=True)
    assert _wait(lambda: job.render_status == "done")
    assert queue.requeue_job(job.job_id)
    assert job.render_status == "queued"
    assert job.qp_analysis_enabled is True
    assert job.qp_analysis_status == "pending" and job.qp_analysis_result == {}


def test_restart_during_analysis_marks_interrupted(tmp_path):
    job = make_job(True)
    d = {k: v for k, v in job.__dict__.items()}
    d["render_status"] = "qp_analysis"
    d["qp_analysis_status"] = "running"
    (tmp_path / "export_queue.json").write_text(json.dumps({"jobs": [d]}, default=str), encoding="utf-8")
    q = ExportQueue(appdata_dir=tmp_path)
    try:
        j = q.get_jobs()[0]
        assert j.render_status == "done"
        assert j.qp_analysis_status == "interrupted"
    finally:
        q.stop()


# ── analyzer gating (no Slice QP / defaults shown as real QP) ───────────────

def test_slice_only_result_is_not_reported_as_qp(monkeypatch, tmp_path):
    from src import qp_analyzer, qp_post_export
    from src.qp_analyzer import QPResult

    out = tmp_path / "intel.mp4"
    out.write_bytes(b"0")
    monkeypatch.setattr(qp_post_export, "verify_final_mp4",
                        lambda p, f: (True, {"codec": "hevc", "nb_frames": 60, "duration_s": 2.0}, ""))
    fake = QPResult(codec="hevc", bit_depth=10, frames=60, samples=1000, avg=26.0, median=26.0,
                    minimum=26, maximum=26, elapsed_s=0.1, histogram={26: 1000},
                    accuracy="SLICE_ONLY", exact_block_qp=False)
    monkeypatch.setattr(qp_analyzer, "analyze_qp", lambda *a, **k: fake)
    s = qp_post_export.run_post_export_qp_analysis(out, job_id="j1", report_dir=tmp_path,
                                                   ffprobe_exe="ffprobe", ffmpeg_exe="ffmpeg")
    assert s["status"] == "unavailable"
    assert s["avg"] is None and s["min"] is None and s["max"] is None
    assert "Slice QP" in s["error"]
    report = json.loads(Path(s["report_path"]).read_text(encoding="utf-8"))
    assert report["status"] == "unavailable" and report["avg"] is None
    lines = qp_post_export.format_qp_summary_lines(s["status"], s, s["error"])
    assert not any("26" in line for line in lines)


def test_output_still_open_blocks_analysis(tmp_path):
    from src import qp_post_export
    if os.name != "nt":
        pytest.skip("Windows share-mode probe")
    f = tmp_path / "open.mp4"
    f.write_bytes(b"abc")
    with open(f, "rb"):
        assert qp_post_export._exclusive_open_ok(f) is False
        assert qp_post_export.wait_output_closed(f, timeout_s=0.2) is False
    assert qp_post_export._exclusive_open_ok(f) is True


@pytest.mark.skipif(not FFMPEG.is_file(), reason="runtime FFmpeg missing")
def test_real_varying_qp_from_existing_analyzer(tmp_path):
    """x265 constant-QP clip: exact block QP, varying per frame type (I/P/B offsets)."""
    from src import qp_post_export
    clip = tmp_path / "x265.mp4"
    subprocess.run([str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=size=320x240:rate=30", "-frames:v", "30", "-c:v", "libx265",
                    "-x265-params", "qp=30:aq-mode=0:cutree=0:log-level=error",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    before = clip.read_bytes()
    progress = []
    s = qp_post_export.run_post_export_qp_analysis(clip, job_id="x265", report_dir=tmp_path,
                                                   progress_cb=lambda p, n: progress.append((p, n)))
    assert s["status"] == "done", s
    assert s["frames"] == 30 and s["accuracy"] == "EXACT"
    assert s["min"] < s["max"]                   # real, varying values
    assert s["min"] <= s["avg"] <= s["max"]
    assert len(set(s["frame_qp_avg"])) > 1
    assert len(s["frame_qp_avg"]) == 30
    assert progress and progress[-1][0] == 100
    assert clip.read_bytes() == before           # analysis never modifies the MP4
    assert list(tmp_path.glob("*.mp4")) == [clip]  # no temporary copies of the film


# ── progress mapping ────────────────────────────────────────────────────────

@pytest.mark.parametrize("total", [1800, 3600, 900])
def test_progress_is_encoded_frames_only(total):
    states = []
    t = RenderProgressTracker(total_frames=total, callback=lambda d, tt, e, f, s: states.append(dict(s)))
    t.hud_work(5, 10, "HUD")
    t.hud_complete_report()
    assert all(s["global_pct"] == 0.0 for s in states)  # preparation never moves the bar
    for q in (0.25, 0.5, 0.75):
        t.frame(completed=int(total * q), elapsed=1.0, fps=50.0)
        assert states[-1]["global_pct"] == pytest.approx(q * 100.0)
    t.frame(completed=total, elapsed=2.0, fps=50.0)
    assert states[-1]["global_pct"] == 100.0
    t.finalize("Finalizacja: zapis MP4", 0.1, global_pct=97.5)
    assert states[-1]["global_pct"] == 100.0 and states[-1]["phase"] == "finalize"
    t.complete(3.0)
    assert states[-1]["global_pct"] == 100.0 and states[-1]["phase"] == "complete"
    values = [s["global_pct"] for s in states]
    assert values == sorted(values)


# ── GUI checkbox ────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def test_checkbox_default_off_row_and_persistence(qapp):
    from src.export_paths import load_app_preferences
    from src.gui.qt.tabs.render_tab import RenderTab

    rt = RenderTab()
    chk = rt.chk_qp_analysis
    assert chk.text() == "Analiza QP po eksporcie"
    assert chk.isChecked() is False
    # Same row, directly to the right of the HUD-preview checkbox.
    lay = chk.parentWidget().layout()
    row = next(lay.itemAt(i).layout() for i in range(lay.count())
               if lay.itemAt(i).layout() is not None and lay.itemAt(i).layout().indexOf(chk) >= 0)
    assert row.indexOf(rt.chk_hud_preview) + 1 == row.indexOf(chk)
    assert rt._build_options_from_gui().get("qp_analysis_after_export") is False

    chk.setChecked(True)
    assert load_app_preferences().get("qp_analysis_after_export") is True
    assert rt._build_options_from_gui().get("qp_analysis_after_export") is True
    rt2 = RenderTab()
    assert rt2.chk_qp_analysis.isChecked() is True
    chk.setChecked(False)
    assert load_app_preferences().get("qp_analysis_after_export") is False
