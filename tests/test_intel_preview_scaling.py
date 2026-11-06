import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QCoreApplication, QEvent
from PySide6.QtGui import QPixmap, QColor
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from src.gui.qt.widgets.export_frame_preview import ExportFramePreview
_APP = None


def get_app():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def dispose(app, view):
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


def test_cached_sample_fills_resized_label_without_another_gpu_frame():
    app = get_app()
    view = ExportFramePreview()
    view.setPreviewFitEnabled(True)
    view.resize(1600, 1000)
    view.show()
    raw = QPixmap(960, 540)
    raw.fill(QColor("red"))
    view.setPixmap(raw)
    app.processEvents()
    assert view.pixmap().width() == 1600
    assert view.pixmap().height() == 900
    view.resize(800, 700)
    app.processEvents()
    assert view.pixmap().width() == 800
    assert view.pixmap().height() == 450
    assert view._source.size() == raw.size()
    dispose(app, view)


def test_double_click_fullscreen_updates_same_sample_and_escape_returns():
    app = get_app()
    view = ExportFramePreview()
    view.setPreviewFitEnabled(True)
    view.resize(640, 360)
    view.show()
    raw = QPixmap(960, 540)
    raw.fill(QColor("red"))
    view.setPixmap(raw)
    QTest.mouseDClick(view, Qt.LeftButton)
    app.processEvents()
    assert view._fullscreen.isFullScreen()
    raw.fill(QColor("blue"))
    view.setPixmap(raw)
    assert view._fullscreen_view.pixmap().toImage().pixelColor(0, 0).blue() == 255
    QTest.keyClick(view._fullscreen, Qt.Key_Escape)
    app.processEvents()
    assert view._fullscreen is None
    QTest.mouseDClick(view, Qt.LeftButton)
    app.processEvents()
    view.clear()
    assert view._fullscreen is None
    assert view.pixmap().isNull()
    dispose(app, view)


def test_other_backend_label_keeps_original_pixmap_behavior():
    app = get_app()
    view = ExportFramePreview()
    view.resize(1600, 1000)
    raw = QPixmap(960, 540)
    view.setPixmap(raw)
    assert view.pixmap().size() == raw.size()
    view.showFullscreen()
    assert view._fullscreen is None
    dispose(app, view)
