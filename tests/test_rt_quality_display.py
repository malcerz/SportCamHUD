"""Unit tests for RT quality & compression analysis formatting in GUI."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pytest
from PySide6.QtWidgets import QApplication

from src.gui.qt._mixins.render_mixin import RenderMixin
from src.gui.qt.signals import get_signals
from src.render_progress import RenderProgressState


class MockController(RenderMixin):
    def __init__(self) -> None:
        self.signals = get_signals()
        self.video_path = Path(__file__)  # any existing file: the pipeline itself is stubbed
        self._active_render_generation_id = 1
        self._render_generation_counter = 1
        self._render_cancel_reason = None
        self._render_cancel_source = ""
        self._render_session_start = 0.0
        self.ffprobe_exe = None

    def _render_pipeline(self, options: dict) -> dict:
        return {}


@pytest.fixture(autouse=True)
def _no_render_worker(monkeypatch):
    """The callbacks are driven by hand here; the worker would validate a file nobody rendered."""
    from src.gui.qt._mixins import render_mixin
    real = render_mixin.threading.Thread

    class Thread(real):
        def start(self):
            if getattr(self._target, "__name__", "") != "worker":
                super().start()

    monkeypatch.setattr(render_mixin.threading, "Thread", Thread)


def test_rt_compression_display_live_and_completed():
    app = QApplication.instance() or QApplication(sys.argv)
    ctrl = MockController()
    emitted_states: list[RenderProgressState] = []
    ctrl.signals.sig_render_state.connect(emitted_states.append)

    # Initialize render session callbacks
    ctrl._on_render_requested({"_render_generation_id": 1, "render_mode": "gpu", "encoder": "nv"})
    
    # Simulate on_render_progress during live render (HEVC)
    hud_state_live = {
        "phase": "render",
        "rate_control": "VBR",
        "is_av1": False,
        "current_qp": 18,
        "avg_qp": 26.12,
        "compression_text": "QP: 18 | QP avg: 26.1",
    }
    ctrl._emit_render_progress_callback(500, 1000, 10.0, 50.0, hud_state_live)

    assert len(emitted_states) >= 1
    live_state = emitted_states[-1]
    # The backend words the text; the GUI state and the progress line show it unchanged.
    assert live_state.compression_text == "QP: 18 | QP avg: 26.1"
    assert (live_state.qp, live_state.avg_qp, live_state.is_av1) == (18.0, 26.12, False)

    # Simulate completion
    ctrl._emit_render_terminal_state("completed")
    completed_state = emitted_states[-1]
    assert completed_state.state == "completed"
    assert completed_state.avg_qp == 26.12  # the final summary is built from the average


def test_rt_compression_display_av1_live_and_completed():
    app = QApplication.instance() or QApplication(sys.argv)
    ctrl = MockController()
    emitted_states: list[RenderProgressState] = []
    ctrl.signals.sig_render_state.connect(emitted_states.append)

    ctrl._on_render_requested({"_render_generation_id": 2, "render_mode": "gpu", "encoder": "nv"})

    # Simulate on_render_progress during live render (AV1)
    hud_state_av1 = {
        "phase": "render",
        "rate_control": "VBR",
        "is_av1": True,
        "current_qp": 38,
        "avg_qp": 42.8,
        "compression_text": "QIndex: 38 | QIndex avg: 42.8",
    }
    ctrl._emit_render_progress_callback(500, 1000, 10.0, 50.0, hud_state_av1)

    live_state = emitted_states[-1]
    assert live_state.compression_text == "QIndex: 38 | QIndex avg: 42.8"
    assert (live_state.qp, live_state.avg_qp, live_state.is_av1) == (38.0, 42.8, True)

    # Simulate completion
    ctrl._emit_render_terminal_state("completed")
    completed_state = emitted_states[-1]
    assert completed_state.state == "completed"
    assert completed_state.avg_qp == 42.8
