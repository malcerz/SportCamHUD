"""Tests for P10.53A Part 1: Export Queue tab switching behavior.

Verifies:
- Starting queue from Rendering keeps Rendering active (even when a job triggers project load).
- Starting queue from another tab (e.g. Project/Load) switches to Rendering.
- Advancing to a second job in queue does NOT switch to Project.
- Manual user tab switches are never blocked.
- Adding a job to queue never starts export.
- Multi-job queue (2+ jobs), cancel, and retry/requeue work cleanly.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_queue_start_switches_to_rendering_and_project_load_stays_on_rendering():
    _qapp()
    from src.gui.qt.main_window import MainWindow

    win = MainWindow()
    try:
        # Minimal fake controller bound to MainWindow
        load_calls = []

        class FakeCtrl:
            def __init__(self):
                self.signals = win.signals
                self.project_ready = True
                self._project_loading = False
                self._hud_load_pending = False
                self._project_load_generation = 1
                self._load_auto_switch_tab = True
                self.video_paths = ["a.mp4"]
                self.layout = {"indicators": {}}

            def _on_files_selected(self, video_paths, gpx_path, fit_path, *, auto_switch_tab=True):
                load_calls.append((list(video_paths), gpx_path, fit_path, auto_switch_tab))
                self._load_auto_switch_tab = bool(auto_switch_tab)
                self._project_load_generation += 1
                gen = self._project_load_generation
                # Simulate normal project-load signal sequence that previously yanked to Project tab
                self.signals.sig_project_load_state.emit({
                    "state": "video_ready", "generation": gen, "ready": False,
                    "paths": list(video_paths), "auto_switch_tab": self._load_auto_switch_tab,
                })
                self.signals.sig_data_streams_ready.emit([])
                self.signals.sig_project_load_state.emit({
                    "state": "ready", "generation": gen, "ready": True,
                    "paths": list(video_paths), "auto_switch_tab": self._load_auto_switch_tab,
                })

            def refresh_preview_geometry_and_hud(self):
                pass

        ctrl = FakeCtrl()
        win.set_controller(ctrl)

        # Start from Project tab -> clicking Start Queue switches to Rendering
        win.tabs.setCurrentWidget(win._project_tab)
        assert win.tabs.currentWidget() is win._project_tab

        win._render_tab._on_queue_start()
        assert win.tabs.currentWidget() is win._render_tab

        # Simulate queue loading a job's project sources -> must STAY on Rendering
        from src.gui.export_queue import ExportJob
        job1 = ExportJob(
            job_id="job-1",
            video_paths=["clip1.mp4"],
            output_path="out1.mp4",
            options={"encoder": "generic"},
            layout={"indicators": {}},
        )
        ok = win._render_tab._begin_queue_project_load(job1, dict(job1.options))
        assert ok is True
        assert load_calls[-1][3] is False  # auto_switch_tab=False
        assert win.tabs.currentWidget() is win._render_tab

        # Simulate second consecutive queue job triggering reload -> must STILL stay on Rendering
        job2 = ExportJob(
            job_id="job-2",
            video_paths=["clip2.mp4"],
            output_path="out2.mp4",
            options={"encoder": "generic"},
            layout={"indicators": {}},
        )
        ok2 = win._render_tab._begin_queue_project_load(job2, dict(job2.options))
        assert ok2 is True
        assert win.tabs.currentWidget() is win._render_tab

        # User can still manually switch tabs freely (not locked)
        win.tabs.setCurrentWidget(win._settings_tab)
        assert win.tabs.currentWidget() is win._settings_tab
        win.tabs.setCurrentWidget(win._project_tab)
        assert win.tabs.currentWidget() is win._project_tab
        win.tabs.setCurrentWidget(win._render_tab)
        assert win.tabs.currentWidget() is win._render_tab

        # Normal user load (auto_switch_tab=True) after queue finishes still switches to Project
        win._render_tab._queue_wait = None
        win._render_tab._rendering = False
        win._render_tab._active_queue_job_id = None
        ctrl._on_files_selected(["user_clip.mp4"], "", "", auto_switch_tab=True)
        assert win.tabs.currentWidget() is win._project_tab
    finally:
        win.close()


def test_queue_add_never_starts_and_multi_job_cancel_retry(tmp_path):
    import threading
    from src.gui.export_queue import ExportJob, ExportQueue

    dispatched: list[str] = []
    dispatched_ev = threading.Event()

    def on_render(job: ExportJob):
        dispatched.append(job.job_id)
        dispatched_ev.set()

    q = ExportQueue(appdata_dir=tmp_path)
    q.set_render_callback(on_render)
    try:
        v1 = tmp_path / "clip1.mp4"
        v2 = tmp_path / "clip2.mp4"
        v1.write_bytes(b"fake1")
        v2.write_bytes(b"fake2")

        j1 = ExportJob(
            video_paths=[str(v1)],
            output_path=str(tmp_path / "out1.mp4"),
            options={"encoder": "generic"},
            layout={"indicators": {"time_display": {"time_offset_minutes": 5, "time_offset_seconds": 30}}},
        )
        j2 = ExportJob(
            video_paths=[str(v2)],
            output_path=str(tmp_path / "out2.mp4"),
            options={"encoder": "generic"},
            layout={"indicators": {"time_display": {"manual_date_enabled": True, "manual_date": "2024/02/29"}}},
        )

        # Adding to queue MUST NOT start execution
        q.add_job(j1)
        q.add_job(j2)
        assert q.is_paused is True
        assert dispatched == []
        assert q.get_job(j1.job_id).render_status == "queued"
        assert q.get_job(j2.job_id).render_status == "queued"

        # Start queue -> dispatches job 1 only
        dispatched_ev.clear()
        q.start()
        assert dispatched_ev.wait(3.0), "Job 1 was not dispatched"
        assert dispatched == [j1.job_id]
        q.notify_render_started(j1.job_id)
        assert q.get_job(j1.job_id).render_status == "running"

        # Cancel job 1 -> pauses queue, job 1 is cancelled, job 2 stays queued
        q.pause()
        q.notify_render_done(j1.job_id, success=False, cancelled=True)
        assert q.get_job(j1.job_id).render_status == "cancelled"
        assert q.get_job(j2.job_id).render_status == "queued"
        assert dispatched == [j1.job_id]

        # Retry job 1 (requeue) and start queue again -> completes job 1 then advances to job 2
        assert q.requeue_job(j1.job_id) is True
        assert q.get_job(j1.job_id).render_status == "queued"
        dispatched_ev.clear()
        q.start()
        assert dispatched_ev.wait(3.0), "Retried Job 1 was not dispatched"
        assert dispatched == [j1.job_id, j1.job_id]
        q.notify_render_started(j1.job_id)

        dispatched_ev.clear()
        q.notify_render_done(j1.job_id, success=True, output_path=j1.output_path)
        assert q.get_job(j1.job_id).render_status == "done"

        # Second job automatically dispatched
        assert dispatched_ev.wait(3.0), "Job 2 was not dispatched after Job 1"
        assert dispatched == [j1.job_id, j1.job_id, j2.job_id]
        q.notify_render_started(j2.job_id)
        q.notify_render_done(j2.job_id, success=True, output_path=j2.output_path)
        assert q.get_job(j2.job_id).render_status == "done"
    finally:
        q.stop()

    # Verify per-job Time Display override settings survived persistence/reload intact
    q2 = ExportQueue(appdata_dir=tmp_path)
    try:
        r1 = q2.get_job(j1.job_id)
        r2 = q2.get_job(j2.job_id)
        assert r1.layout["indicators"]["time_display"]["time_offset_minutes"] == 5
        assert r1.layout["indicators"]["time_display"]["time_offset_seconds"] == 30
        assert r2.layout["indicators"]["time_display"]["manual_date_enabled"] is True
        assert r2.layout["indicators"]["time_display"]["manual_date"] == "2024/02/29"
    finally:
        q2.stop()
