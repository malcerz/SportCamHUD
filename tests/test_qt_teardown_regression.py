"""Regression: a dropped PropertyEditor must not crash the NEXT test (0xC0000005).

Minimal reproduction found by bisection (test_indicator_config_parity -> test_gui_recovery_states in the
reversed GUI order): closing the properties panel queues deleteLater() for field widgets / nested layouts
(PropertyEditor._clear_layout); dropping the parentless editor then destroyed it synchronously with those
deletions still queued, and the next event-loop pass in the following test killed the pytest process.
Without the conftest teardown (_dispose_property_editors) test_b crashes 3/3; with it both pass.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_indicator_config_parity import DummyGUI, _schema_for  # noqa: E402
from src.gui.qt.widgets.property_editor import PropertyEditor  # noqa: E402


def test_a_close_properties_panel_and_drop_editor():
    QApplication.instance() or QApplication([])
    gui = DummyGUI()
    gui._create_indicator("speed_text")
    cfg = gui.layout["indicators"]["speed_text"]
    editor = PropertyEditor()
    editor.on_properties_ready("speed_text", _schema_for("speed_text", cfg), dict(cfg))
    editor.on_properties_ready("", [], {})      # close -> deferred deletions queued
    # the editor goes out of scope here, exactly like test_c_open_close_properties_does_not_mutate


def test_b_next_event_loop_pass_survives():
    QTest.qWait(100)
