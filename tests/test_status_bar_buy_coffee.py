"""Targeted GUI tests for the bottom status bar Buy Me a Coffee link (P10.53H)."""

from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QProgressBar

from src.gui.qt.main_window import BUY_COFFEE_TEXT, BUY_COFFEE_URL, MainWindow


def test_status_bar_has_buy_coffee_link_and_no_progress_bar(qt_cleanup, monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = qt_cleanup(MainWindow())
    window.show()
    app.processEvents()

    # No extra QProgressBar in the bottom status bar; RenderTab progress bar stays intact.
    assert not hasattr(window, "progress_bar")
    assert window.status_bar.findChildren(QProgressBar) == []
    assert isinstance(window._render_tab.progress, QProgressBar)

    lbl = window.buy_coffee_label
    assert lbl.isVisible()
    assert BUY_COFFEE_TEXT in lbl.text()
    assert f'href="{BUY_COFFEE_URL}"' in lbl.text()
    assert lbl.cursor().shape() == Qt.PointingHandCursor
    assert bool(lbl.alignment() & Qt.AlignRight)

    # Progress signal still updates left-side status text without creating a progress bar.
    window._on_progress(50, "Analiza telemetrii...")
    assert window.status_label.text() == "Analiza telemetrii..."
    assert window.status_bar.findChildren(QProgressBar) == []

    opened: list[QUrl] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    lbl.linkActivated.emit(BUY_COFFEE_URL)
    assert opened == [QUrl(BUY_COFFEE_URL)]


def test_status_bar_preserves_esri_link_and_shortens_buy_coffee_in_narrow_window(qt_cleanup):
    app = QApplication.instance() or QApplication([])
    window = qt_cleanup(MainWindow())
    window._controller = SimpleNamespace(
        layout={"indicators": {"map": {"enabled": True, "map_style": "satellite"}}},
        video_paths=[],
    )
    window.show()
    window._refresh_esri_status()
    window._set_status_text("Wideo: GX010429.MP4 3840x2160 59.94fps")
    app.processEvents()

    assert window.esri_status_label.isVisible()
    assert "Ustawienia → Integracje" in window.esri_status_label.text()
    assert BUY_COFFEE_TEXT in window.buy_coffee_label.text()

    # Clicking Esri settings link still switches to Settings -> Integrations.
    window.esri_status_label.linkActivated.emit("settings")
    assert window.tabs.currentWidget() is window._settings_tab

    # Shrink window below normal minimum to verify narrow-window graceful shortening.
    window.setMinimumSize(320, 240)
    window.resize(520, 400)
    app.processEvents()

    assert window.esri_status_label.isVisible()
    assert "Ustawienia → Integracje" in window.esri_status_label.text()
    assert window.buy_coffee_label.isVisible()
    assert f'href="{BUY_COFFEE_URL}"' in window.buy_coffee_label.text()
    assert window._buy_coffee_current_text in ("Postaw kawę", "Kawa")
