"""P10.61F2: a cancel never looks like a finished export, finalization is shown at 100%, no unplayable leftovers."""
from pathlib import Path

import pytest

from src.ffmpeg import attempt_output, render_errors


@pytest.mark.parametrize("playable, expected", [(True, "kept"), (False, "removed")])
def test_a_failed_attempt_keeps_only_a_playable_work_file(tmp_path: Path, monkeypatch, playable, expected):
    final = tmp_path / "film.mp4"
    final.write_bytes(b"earlier finished film")
    earlier = tmp_path / "film.direct-101010-abcd.tmp.mp4"
    earlier.write_bytes(b"earlier partial")
    work = Path(attempt_output.new_attempt_path(final, ".tmp.mp4"))
    work.write_bytes(b"partial")
    monkeypatch.setattr(render_errors, "validate_partial_output", lambda *_a, **_k: (playable, 1.0, {}))
    result = attempt_output.discard_unplayable_attempt(work, final, "ffprobe", log=lambda *_a, **_k: None)
    assert result == expected and work.exists() is playable
    assert final.read_bytes() == b"earlier finished film" and earlier.read_bytes() == b"earlier partial"


def _controller(monkeypatch):
    from src.gui.qt._mixins import render_mixin
    from src.gui.qt.signals import get_signals
    from tests.test_rt_quality_display import MockController
    real = render_mixin.threading.Thread

    class Thread(real):
        def start(self):   # the callbacks are driven by hand
            if getattr(self._target, "__name__", "") != "worker":
                super().start()

    monkeypatch.setattr(render_mixin.threading, "Thread", Thread)
    controller, states = MockController(), []
    get_signals().sig_render_state.connect(states.append)
    controller._on_render_requested({"_render_generation_id": 1, "render_mode": "gpu", "encoder": "generic"})
    return controller, states


@pytest.mark.parametrize("cancelled", [False, True])
def test_closing_the_pipeline_after_a_cancel_is_not_a_finished_encode(monkeypatch, cancelled):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    controller, states = _controller(monkeypatch)
    report = controller._emit_render_progress_callback
    report(20, 1000, 1.0, 50.0, {"phase": "render"})
    if cancelled:
        controller.render_cancel_event.set()
    report(0, 0, 1.1, 0.0, {"phase": "finalize", "pct": 0.0, "label": "Finalizacja..."})
    app.processEvents()
    last = states[-1]
    if cancelled:
        assert (last.global_percent, last.state, last.cancel_requested) == (2.0, "cancelling", True)
        assert last.phase != "finalize"
        controller._emit_render_terminal_state("cancelled")
        app.processEvents()
        assert states[-1].cancelled and states[-1].global_percent == 2.0
    else:
        assert (last.global_percent, last.state, last.phase) == (100.0, "finalizing", "finalize")


def test_finalization_is_shown_at_100_percent(modal_spy, render_ready_controller, qt_cleanup):
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.tabs.render_tab import RenderTab
    from src.gui.qt.widgets.video_preview import VideoPreview
    from src.render_progress import RenderProgressState
    app = QApplication.instance() or QApplication([])
    tab = qt_cleanup(RenderTab(preview=qt_cleanup(VideoPreview())))
    tab.set_controller(render_ready_controller)
    tab._on_render()
    state = dict(generation_id=tab._render_generation_id, total_frames=1000, elapsed_s=9.0)
    tab._on_render_state(RenderProgressState(state="rendering", phase="render", frame=900, global_percent=90.0, **state))
    tab._render_tick()
    assert tab.progress.value() < 90   # the animation follows the encoder
    tab._on_render_state(RenderProgressState(state="finalizing", phase="finalize", frame=1000, global_percent=100.0, **state))
    assert tab.progress.value() == 100
    app.processEvents()


@pytest.mark.parametrize("already_closed", [False, True])
def test_a_generic_export_whose_ffmpeg_died_frees_the_native_pipeline(already_closed):
    """The DLL has one pipeline per process: left open, it blocked every later Generic export."""
    import threading
    from types import SimpleNamespace
    from src.ffmpeg.generic_d3d11_exporter import GenericD3D11Process
    from src.ffmpeg.streaming import _stop_ffmpeg_process
    calls = []
    process = object.__new__(GenericD3D11Process)
    process._mux = SimpleNamespace(poll=lambda: 15, returncode=15, pid=0)
    process._failed = "sc_h_generic_pipeline_step failed (-52)"
    process._lock, process._closed = threading.Lock(), already_closed
    process._lib = SimpleNamespace(sc_h_generic_pipeline_cancel=lambda: calls.append("cancel"))
    process._finish_pipeline = lambda: calls.append("finish")
    assert _stop_ffmpeg_process(process, graceful_timeout=0.0) == 15
    assert calls == ([] if already_closed else ["cancel", "finish"])
