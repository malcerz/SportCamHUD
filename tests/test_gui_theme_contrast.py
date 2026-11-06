"""Readability of the export statistics strip in the LIGHT and DARK scheme (real RenderTab widgets, forced scheme)."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPalette
from PySide6.QtWidgets import QApplication

from src.gui.qt.theme_contrast import contrast_ratio, ensure_contrast, is_dark, semantic, text_color
from src.gui.qt.theme_manager import ThemeManager

MIN = 4.5


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def tab(app):
    from src.gui.qt.tabs.render_tab import RenderTab
    ThemeManager.install(app, "Jasny")
    app.processEvents()
    widget = RenderTab()
    widget.show()
    app.processEvents()
    yield widget
    widget.close()
    ThemeManager.install(app, "Jasny")
    app.processEvents()


def _pixel_ratio(widget):
    img = widget.grab().toImage().convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    import numpy as np
    a = np.frombuffer(bytes(img.constBits()), dtype=np.uint8).reshape(h, img.bytesPerLine())[:, :w * 3].reshape(-1, 3).astype(int)
    vals, counts = np.unique(a, axis=0, return_counts=True)
    bg = vals[counts.argmax()]
    dist = np.abs(a - bg).sum(axis=1)
    far = a[dist >= dist.max() * 0.85].mean(axis=0)
    return contrast_ratio(QColor(*[int(v) for v in far]), QColor(*[int(v) for v in bg]))


def _set_scheme(app, scheme):
    """Select the theme exactly like Settings -> Motyw does (the scheme is chosen by the user, never by Windows)."""
    ThemeManager.install(app, "Ciemny" if scheme == Qt.ColorScheme.Dark else "Jasny")
    app.processEvents()


def test_ensure_contrast_keeps_good_colours_and_fixes_bad_ones():
    white, dark = QColor("#ffffff"), QColor("#1e1e1e")
    assert ensure_contrast(QColor("#2e7d32"), white).name() == "#2e7d32"          # already >= 4.5 on light: untouched
    fixed = ensure_contrast(QColor("#666666"), dark)
    assert contrast_ratio(fixed, dark) >= MIN and fixed.lightness() > 102
    assert contrast_ratio(ensure_contrast(QColor("#aaaaaa"), white), white) >= MIN
    assert contrast_ratio(ensure_contrast(QColor("#000000"), dark), dark) >= MIN


@pytest.mark.parametrize("scheme", [Qt.ColorScheme.Light, Qt.ColorScheme.Dark])
def test_stats_strip_is_readable_in_each_scheme(app, tab, scheme):
    _set_scheme(app, scheme)
    assert is_dark(tab.palette()) == (scheme == Qt.ColorScheme.Dark)
    tab.lbl_stats.setText("Plik: 1234 / 5000   |   24.7%   |   FPS: 548.1   |   QP: 31   |   Czas: 00:12   |   ETA: 00:30   |   Renderowanie...")
    tab.progress.setValue(37)
    app.processEvents()
    assert _pixel_ratio(tab.lbl_stats) >= MIN
    assert _pixel_ratio(tab.lbl_queue_status) >= MIN
    assert contrast_ratio(text_color(tab.palette()), tab.palette().color(QPalette.Window)) >= MIN


def test_live_switch_recolours_without_reopening(app, tab):
    tab.lbl_stats.setText("Plik: 10 / 100   |   FPS: 500")
    before_id = id(tab.lbl_stats)
    ratios = []
    for scheme in (Qt.ColorScheme.Dark, Qt.ColorScheme.Light, Qt.ColorScheme.Dark):
        _set_scheme(app, scheme)
        tab.lbl_stats.setText(tab.lbl_stats.text() + " .")            # statistics keep updating while the theme changes
        ratios.append(_pixel_ratio(tab.lbl_stats))
    assert id(tab.lbl_stats) == before_id and min(ratios) >= MIN


def test_hardcoded_black_text_is_remapped_in_dark(app, tab):
    """The original defect (a widget hard-coding `color: black`) can no longer produce unreadable text in Ciemny:
    ThemeManager translates widget style sheets once, centrally. Jasny keeps the string verbatim."""
    _set_scheme(app, Qt.ColorScheme.Dark)
    tab.lbl_stats.setStyleSheet("QLabel { color: black; font-size: 12px; }")
    tab.lbl_stats.setText("FPS: 548")
    app.processEvents()
    assert _pixel_ratio(tab.lbl_stats) >= MIN
    from PySide6.QtWidgets import QLabel
    probe = QLabel("hard-coded", tab)
    probe.setStyleSheet("color: #666666; background-color: #ffffff; font-size: 11px;")
    probe.show(); app.processEvents()
    _set_scheme(app, Qt.ColorScheme.Light)
    assert probe.styleSheet() == "color: #666666; background-color: #ffffff; font-size: 11px;"   # Jasny: verbatim
    _set_scheme(app, Qt.ColorScheme.Dark)
    assert probe.styleSheet() != "color: #666666; background-color: #ffffff; font-size: 11px;"    # Ciemny: translated
    assert "#ffffff" not in probe.styleSheet() and contrast_ratio(QColor("#8e95a6"), QColor("#262a34")) >= MIN
    probe.close()


@pytest.mark.parametrize("scheme", [Qt.ColorScheme.Light, Qt.ColorScheme.Dark])
def test_queue_item_colours_follow_scheme(app, tab, scheme):
    from PySide6.QtWidgets import QListWidgetItem
    _set_scheme(app, Qt.ColorScheme.Light)
    items = []
    for hex_color in ("#2e7d32", "#888", "#c62828"):
        item = QListWidgetItem("job")
        tab.queue_list.addItem(item)
        tab._set_queue_fg(item, hex_color)
        items.append(item)
    _set_scheme(app, scheme)                                            # recoloured in place by the palette change
    base = tab.palette().color(QPalette.Base)
    for item in items:
        assert contrast_ratio(item.foreground().color(), base) >= MIN


def test_dark_scheme_set_before_creation(app):
    from src.gui.qt.tabs.render_tab import RenderTab
    _set_scheme(app, Qt.ColorScheme.Dark)
    widget = RenderTab(); widget.show(); app.processEvents()
    try:
        widget.lbl_stats.setText("FPS: 548   |   ETA: 00:30")
        assert _pixel_ratio(widget.lbl_stats) >= MIN
    finally:
        widget.close()
        _set_scheme(app, Qt.ColorScheme.Light)
