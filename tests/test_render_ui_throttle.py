"""P10.61E3: GUI updates are rate limited, transitions and terminal states are not."""
from dataclasses import replace

import pytest

from src.gui.render_ui_throttle import UpdateThrottle, render_state_key
from src.render_progress import RenderProgressState


def _state(frame=1, **kw):
    base = dict(generation_id=1, state="rendering", frame=frame, total_frames=1000, percent=frame/10,
                global_percent=frame/10, elapsed_s=1.0, fps=30.0, phase="render")
    base.update(kw)
    return RenderProgressState(**base)


def test_same_state_is_limited_by_the_interval():
    t = UpdateThrottle(0.1)
    sent = [i for i in range(100) if t.ready(render_state_key(_state(i + 1)), now=i * 0.01)]
    assert 9 <= len(sent) <= 11
    assert sent[0] == 0


@pytest.mark.parametrize("change", [
    dict(state="finalizing", phase="finalize", finalization_stage="Finalizacja..."),
    dict(state="cancelling", cancel_requested=True),
    dict(state="error", failed=True),
    dict(state="cancelled", cancelled=True),
    dict(state="completed", completed=True),
    dict(generation_id=2),
    dict(progress_mode="indeterminate"),
    dict(rate_control="VBR"),
])
def test_every_transition_is_immediate(change):
    t = UpdateThrottle(10.0)
    assert t.ready(render_state_key(_state(5)), now=0.0)
    assert not t.ready(render_state_key(_state(6)), now=0.001)
    assert t.ready(render_state_key(replace(_state(6), **change)), now=0.002)


def test_first_frame_and_end_of_preparation_are_immediate():
    t = UpdateThrottle(10.0)
    prep = _state(0, state="preparing", phase="prep", prep_done=1, prep_total=10)
    assert t.ready(render_state_key(prep), now=0.0)
    assert not t.ready(render_state_key(replace(prep, prep_done=9)), now=0.001)
    assert t.ready(render_state_key(replace(prep, prep_done=10)), now=0.002)
    assert t.ready(render_state_key(_state(0)), now=0.003)
    assert t.ready(render_state_key(_state(1)), now=0.004)


@pytest.fixture
def tab(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from src.gui.qt.tabs.render_tab import RenderTab
    t = RenderTab()
    t._rendering = True
    t._render_state_enabled = True
    t._render_generation_id = 1
    yield t
    t._rendering = False
    t._render_timer.stop()
    t.deleteLater()
    app.processEvents()


def test_tab_text_is_limited_but_target_follows_every_snapshot(tab, monkeypatch):
    texts = []
    original = tab.lbl_stats.setText
    monkeypatch.setattr(tab.lbl_stats, "setText", lambda s: (texts.append(s), original(s)))
    for frame in range(1, 200):
        tab._on_render_state(_state(frame))
    assert len(texts) <= 3
    assert tab._render_target == pytest.approx(19.9)
    # The latest withheld snapshot is shown by the timer, not lost.
    tab._stats_throttle._last -= 1.0
    tab._render_tick()
    assert "199 / 1000" in texts[-1]


def test_tab_shows_finalization_cancel_and_failure_at_once(tab):
    tab._on_render_state(_state(10))
    tab._on_render_state(_state(11))
    tab._on_render_state(_state(1000, state="finalizing", phase="finalize", global_percent=100.0,
                                finalization_stage="Finalizacja..."))
    assert tab._render_target == 100.0
    assert "10 / 1000" not in tab.lbl_stats.text()
    tab._on_render_state(_state(1000, state="error", failed=True, global_percent=100.0))
    assert tab._rendering is False
    assert tab._stats_pending is None
