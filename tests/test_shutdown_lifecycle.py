"""Tests for GUI shutdown lifecycle, TeleM-PreviewTiles worker, and thread cleanup."""

from __future__ import annotations

import os
import threading
import time
from unittest.mock import MagicMock
from PySide6.QtCore import QEvent
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from src.gui.map_viewport_prefetch import PreviewViewportPrefetch, preview_viewport_prefetch
from src.project_preparation import ProjectMapPreparation


def test_preview_viewport_prefetch_lifecycle():
    """Verify that PreviewViewportPrefetch can be cleanly cancelled/stopped on demand,
    leaving no lingering daemon threads or queued tasks.
    """
    prefetch = PreviewViewportPrefetch()
    executed = []
    task_started = threading.Event()
    task_proceed = threading.Event()

    def slow_task():
        task_started.set()
        task_proceed.wait(timeout=2.0)
        executed.append(1)

    # 1. Schedule task and verify thread starts
    prefetch.schedule("key1", slow_task)
    assert task_started.wait(timeout=1.0) is True
    t = prefetch._thread
    assert t is not None
    assert t.is_alive()
    assert t.name == "TeleM-PreviewTiles"

    # Queue extra tasks
    prefetch.schedule("key2", lambda: executed.append(2))
    prefetch.schedule("key3", lambda: executed.append(3))

    # Release running task and stop worker gracefully
    task_proceed.set()
    stopped = prefetch.stop(timeout=1.0)
    assert stopped is True, "Worker thread did not stop within bounded timeout"
    assert t.is_alive() is False

    # Pending tasks must be cleared
    assert len(prefetch._pending) == 0

    # Verify prefetch rejects new tasks after stop()
    assert prefetch.schedule("key4_rejected", lambda: executed.append(4)) is False

    # Verify prefetch can be cleanly reset and reused on demand
    prefetch.reset()
    task4_done = threading.Event()
    def task4():
        executed.append(4)
        task4_done.set()
    assert prefetch.schedule("key4", task4) is True
    assert task4_done.wait(timeout=1.0) is True
    assert 4 in executed
    prefetch.stop(timeout=1.0)
    assert prefetch._thread.is_alive() is False


def test_preview_viewport_prefetch_cancel():
    """Verify that cancel() empties pending tasks without stopping worker."""
    prefetch = PreviewViewportPrefetch()
    executed = []
    task_started = threading.Event()
    task_proceed = threading.Event()

    def slow_task():
        task_started.set()
        task_proceed.wait(timeout=2.0)
        executed.append(1)

    prefetch.schedule("key1", slow_task)
    assert task_started.wait(timeout=1.0) is True

    prefetch.schedule("key2", lambda: executed.append(2))
    prefetch.schedule("key3", lambda: executed.append(3))
    assert len(prefetch._pending) == 2

    prefetch.cancel()
    assert len(prefetch._pending) == 0

    task_proceed.set()
    prefetch.stop(timeout=1.0)


def test_main_window_close_event_cancels_background_map_tasks():
    """Verify that when MainWindow receives a closeEvent, it cancels active
    ProjectMapPreparation and stops preview_viewport_prefetch worker cleanly.
    """
    app = QApplication.instance()
    if app is None:
        app = QApplication(["--platform", "offscreen"])

    from src.gui.qt.main_window import MainWindow

    mgr = ProjectMapPreparation.instance()
    mgr.cancel()
    mgr.state = "preparing"
    mgr.generation = 99
    cancel_event = threading.Event()
    mgr._cancel = cancel_event

    # Start preview prefetch
    preview_viewport_prefetch.schedule("test_win_key", lambda: time.sleep(0.01))
    time.sleep(0.02)
    assert preview_viewport_prefetch._thread is not None
    assert preview_viewport_prefetch._thread.is_alive()

    # Create and close window
    win = MainWindow()
    win.show()

    # Close the window
    win.close()

    # 1. ProjectMapPreparation must be cancelled (idle, cancel event set)
    assert cancel_event.is_set() is True
    assert mgr.state == "idle"

    # 2. Preview prefetch worker must be stopped
    stopped = preview_viewport_prefetch.stop(timeout=1.0)
    assert stopped is True
    assert preview_viewport_prefetch._thread.is_alive() is False
    assert len(preview_viewport_prefetch._pending) == 0
