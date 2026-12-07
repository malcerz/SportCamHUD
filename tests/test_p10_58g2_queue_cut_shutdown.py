"""P10.58G2: A/B cut preflight and path warnings must never block queues or offscreen loops with modal QMessageBox."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest


def test_cut_preflight_does_not_emit_export_path_warning(monkeypatch, tmp_path):
    import src.gui.qt._mixins.render_mixin as render_module
    from src.ffmpeg import backend_capabilities
    from src.ffmpeg.render_errors import RenderError
    from src.gui.qt._mixins.render_mixin import RenderMixin

    warnings: list[str] = []

    class Owner(RenderMixin):
        def __init__(self):
            self.video_path = None
            self.video_paths = []
            self.video_duration_s = 10.0
            self._cut_regions = [(1.0, 2.0)]
            self.telemetry = None
            self.video_timeline = None
            self._user_preset_path = ""
            self.ffprobe_exe = "ffprobe"
            self.layout = {}
            self.base_dir = tmp_path
            self.export_logging_enabled = False
            self.amd_export_logging_enabled = False
            self.render_process_holder = {}
            self.signals = SimpleNamespace(
                sig_export_path_warning=SimpleNamespace(emit=lambda msg: warnings.append(str(msg))),
                sig_render_finished=SimpleNamespace(emit=lambda *a: None),
                sig_render_stopped=SimpleNamespace(emit=lambda *a: None),
                sig_error=SimpleNamespace(emit=lambda *a: None),
                sig_progress=SimpleNamespace(emit=lambda *a: None),
            )

        def _resolve_render_output_path(self, target):
            return Path(target)

    monkeypatch.setattr(backend_capabilities, "query_backend_capabilities", lambda: None)
    monkeypatch.setattr(backend_capabilities, "validate_backend_available", lambda *_a: (True, ""))
    monkeypatch.setattr(render_module, "_test_encoder", lambda *_a: True)

    for opts in (
        {"encoder": "generic", "output": str(tmp_path / "q.mp4"), "_queue_job_id": "job-1"},
        {"encoder": "generic", "output": str(tmp_path / "direct.mp4")},
    ):
        with pytest.raises(RenderError):
            RenderMixin._render_pipeline(Owner(), opts)

    assert warnings == []


def test_queued_destination_fallback_does_not_emit_modal_warning(monkeypatch, tmp_path):
    import src.gui.qt._mixins.render_mixin as render_module
    from src.ffmpeg import backend_capabilities
    from src.ffmpeg.render_errors import RenderError
    from src.gui.qt._mixins.render_mixin import RenderMixin

    warnings: list[str] = []

    class Owner(RenderMixin):
        def __init__(self):
            self.video_path = None
            self.video_paths = []
            self.video_duration_s = 10.0
            self._cut_regions = ()
            self.telemetry = None
            self.video_timeline = None
            self._user_preset_path = ""
            self.ffprobe_exe = "ffprobe"
            self.layout = {}
            self.base_dir = tmp_path
            self.export_logging_enabled = False
            self.amd_export_logging_enabled = False
            self.render_process_holder = {}
            self.signals = SimpleNamespace(
                sig_export_path_warning=SimpleNamespace(emit=lambda msg: warnings.append(str(msg))),
                sig_render_finished=SimpleNamespace(emit=lambda *a: None),
                sig_render_stopped=SimpleNamespace(emit=lambda *a: None),
                sig_error=SimpleNamespace(emit=lambda *a: None),
                sig_progress=SimpleNamespace(emit=lambda *a: None),
            )

        def _resolve_render_output_path(self, target):
            if "missing_nas" in str(target):
                raise RuntimeError("destination unavailable")
            return Path(target)

    monkeypatch.setattr(backend_capabilities, "query_backend_capabilities", lambda: None)
    monkeypatch.setattr(backend_capabilities, "validate_backend_available", lambda *_a: (True, ""))
    monkeypatch.setattr(render_module, "_test_encoder", lambda *_a: True)

    with pytest.raises(RenderError):
        RenderMixin._render_pipeline(
            Owner(),
            {
                "encoder": "generic",
                "output": str(tmp_path / "missing_nas" / "out.mp4"),
                "_fallback_output_path": str(tmp_path / "fallback_q.mp4"),
                "_queue_job_id": "job-2",
            },
        )
    assert warnings == []

    with pytest.raises(RenderError):
        RenderMixin._render_pipeline(
            Owner(),
            {
                "encoder": "generic",
                "output": str(tmp_path / "missing_nas" / "out.mp4"),
                "_fallback_output_path": str(tmp_path / "fallback_direct.mp4"),
            },
        )
    assert len(warnings) == 1


def test_render_tab_export_path_warning_is_suppressed_in_queue_and_nonmodal_otherwise(modal_spy):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox
    from src.gui.qt.tabs.render_tab import RenderTab

    app = QApplication.instance() or QApplication([])
    tab = RenderTab()
    try:
        tab._active_queue_job_id = "job-123"
        tab._on_export_path_warning("ignored in queue")
        app.processEvents()
        assert tab.findChildren(QMessageBox) == []

        tab._active_queue_job_id = None
        tab._current_render_queue_job_id = None
        tab._on_export_path_warning("nonmodal notice")
        app.processEvents()
        boxes = tab.findChildren(QMessageBox)
        assert len(boxes) == 1
        assert boxes[0].isModal() is False
        assert boxes[0].windowModality() == Qt.NonModal
        for box in boxes:
            box.close()
        app.processEvents()
    finally:
        tab.close()
        app.processEvents()
    assert modal_spy.calls == []
