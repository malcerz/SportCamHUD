"""Display scaling of an existing GPU sample; no decoder or render worker."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QDialog, QVBoxLayout
from src.gui.qt.i18n import tr


class ExportFramePreview(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._fit = False
        self._source = QPixmap()
        self._fullscreen = None
        self._fullscreen_view = None
        self.setAlignment(Qt.AlignCenter)

    def setPreviewFitEnabled(self, enabled):
        self._fit = bool(enabled)
        self.setToolTip(tr("Dwuklik: pełny ekran. ESC: powrót.") if enabled else "")
        self.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
        if not enabled:
            self.closeFullscreen()
            self._source = QPixmap()

    def setPixmap(self, pixmap):
        if not self._fit:
            return super().setPixmap(pixmap)
        self._source = QPixmap(pixmap)
        self._rescale()
        if self._fullscreen_view is not None:
            self._fullscreen_view.setPixmap(pixmap)

    def _rescale(self):
        if not self._source.isNull():
            super().setPixmap(self._source.scaled(
                self.contentsRect().size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit:
            self._rescale()

    def setText(self, text):
        self._source = QPixmap()
        super().setText(text)
        if self._fullscreen_view is not None:
            self._fullscreen_view.setText(text)

    def clear(self):
        self._source = QPixmap()
        self.closeFullscreen()
        super().clear()

    def closeFullscreen(self):
        if self._fullscreen is not None:
            self._fullscreen.reject()

    def showFullscreen(self):
        if not self._fit or self._source.isNull() or self._fullscreen is not None:
            return
        dialog = QDialog(self.window())
        dialog.setWindowTitle(tr("Podgląd eksportu — ESC: powrót"))
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        view = ExportFramePreview(parent=dialog)
        view.setStyleSheet("background: black;")
        view.setPreviewFitEnabled(True)
        # The dialog owns full-screen state; a second double-click returns.
        view.mouseDoubleClickEvent = lambda event: dialog.reject()
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(view)
        self._fullscreen, self._fullscreen_view = dialog, view
        def finished(_result):
            self._fullscreen = self._fullscreen_view = None
        dialog.finished.connect(finished)
        view.setPixmap(self._source)
        dialog.showFullScreen()

    def mouseDoubleClickEvent(self, event):
        if self._fit and event.button() == Qt.LeftButton:
            self.showFullscreen()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)
