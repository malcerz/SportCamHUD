"""Non-intrusive AutoUpdate notification and download progress banner (P10.57A)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.auto_update import UpdateInfo
from src.gui.qt.i18n import tr


def format_bytes_mb(num_bytes: int) -> str:
    mb = max(0, int(num_bytes)) / (1024 * 1024)
    return f"{mb:.1f} MB"


def format_speed_mbs(bps: float) -> str:
    mbs = max(0.0, float(bps)) / (1024 * 1024)
    return f"{mbs:.1f} MB/s"


class UpdateBanner(QFrame):
    """Collapsible, non-blocking top banner for available updates and download progress."""

    sig_update_clicked = Signal()
    sig_later_clicked = Signal()
    sig_cancel_clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("UpdateBanner")
        self.setFrameShape(QFrame.StyledPanel)
        self.setStyleSheet(
            "#UpdateBanner {"
            "  border: 1px solid #3c78b4;"
            "  border-radius: 4px;"
            "  margin: 4px 8px 2px 8px;"
            "  padding: 4px;"
            "}"
        )
        self._current_update: Optional[UpdateInfo] = None
        self._notes_expanded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 6, 10, 6)
        root.setSpacing(6)

        # Row 1: summary + action buttons
        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setTextFormat(Qt.PlainText)
        top_row.addWidget(self.lbl_summary, 1)

        self.btn_notes = QPushButton(tr("Opis zmian"))
        self.btn_notes.setMinimumHeight(26)
        self.btn_notes.clicked.connect(self._toggle_notes)
        top_row.addWidget(self.btn_notes)

        self.btn_update = QPushButton(tr("Aktualizuj"))
        self.btn_update.setMinimumHeight(26)
        self.btn_update.setStyleSheet(
            "QPushButton { background-color: #2563eb; color: #ffffff; font-weight: bold; "
            "border-radius: 4px; padding: 3px 12px; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
            "QPushButton:disabled { background-color: #6b7280; color: #e5e7eb; }"
        )
        self.btn_update.clicked.connect(self.sig_update_clicked.emit)
        top_row.addWidget(self.btn_update)

        self.btn_later = QPushButton(tr("Później"))
        self.btn_later.setMinimumHeight(26)
        self.btn_later.clicked.connect(self._on_later)
        top_row.addWidget(self.btn_later)

        self.btn_cancel = QPushButton(tr("Anuluj"))
        self.btn_cancel.setMinimumHeight(26)
        self.btn_cancel.clicked.connect(self.sig_cancel_clicked.emit)
        self.btn_cancel.hide()
        top_row.addWidget(self.btn_cancel)

        root.addLayout(top_row)

        # Row 2: optional release notes box
        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setMaximumHeight(130)
        self.txt_notes.hide()
        root.addWidget(self.txt_notes)

        # Row 3: download/verify progress bar
        self.progress_row = QWidget()
        prog_layout = QHBoxLayout(self.progress_row)
        prog_layout.setContentsMargins(0, 0, 0, 0)
        prog_layout.setSpacing(10)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setMinimumHeight(18)
        prog_layout.addWidget(self.progress_bar, 1)

        self.lbl_progress = QLabel()
        self.lbl_progress.setMinimumWidth(180)
        prog_layout.addWidget(self.lbl_progress)

        self.progress_row.hide()
        root.addWidget(self.progress_row)

        self.hide()

    def show_update_available(self, info: UpdateInfo) -> None:
        self._current_update = info
        size_str = format_bytes_mb(info.asset_size)
        self.lbl_summary.setText(
            tr(
                "Dostępna aktualizacja SportCamHUD: {0} → {1} (rozmiar: {2}).",
                info.current_version,
                info.available_version,
                size_str,
            )
        )
        notes = info.changelog.strip() or tr("Brak opisu zmian dla tego wydania.")
        self.txt_notes.setPlainText(notes)
        self._notes_expanded = False
        self.txt_notes.hide()
        self.btn_notes.setText(tr("Opis zmian"))
        self.btn_notes.show()
        self.btn_update.setEnabled(True)
        self.btn_update.show()
        self.btn_later.setText(tr("Później"))
        self.btn_later.show()
        self.btn_cancel.hide()
        self.progress_row.hide()
        self.show()

    def show_downloading(self, downloaded: int, total: int, speed_bps: float, stage: str) -> None:
        self.btn_update.hide()
        self.btn_later.hide()
        self.btn_notes.hide()
        self.txt_notes.hide()
        self.btn_cancel.setEnabled(stage == "downloading")
        self.btn_cancel.show()
        self.progress_row.show()

        if stage == "verifying":
            self.progress_bar.setRange(0, 0)
            self.lbl_summary.setText(tr("Weryfikowanie integralności pakietu i sumy SHA-256…"))
            self.lbl_progress.setText(tr("Weryfikacja…"))
        else:
            pct = int(downloaded * 100 / max(1, total))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(max(0, min(100, pct)))
            ver = self._current_update.available_version if self._current_update else ""
            self.lbl_summary.setText(tr("Pobieranie aktualizacji SportCamHUD {0}…", ver))
            self.lbl_progress.setText(
                f"{format_bytes_mb(downloaded)} / {format_bytes_mb(total)} · {format_speed_mbs(speed_bps)}"
            )
        self.show()

    def show_deferred_for_export(self, info: UpdateInfo) -> None:
        self._current_update = info
        self.lbl_summary.setText(
            tr(
                "Aktualizacja {0} jest gotowa. Instalacja została odłożona do zakończenia aktywnego eksportu lub kolejki.",
                info.available_version,
            )
        )
        self.progress_row.hide()
        self.btn_cancel.hide()
        self.btn_notes.hide()
        self.txt_notes.hide()
        self.btn_update.hide()
        self.btn_later.setText(tr("Ukryj"))
        self.btn_later.show()
        self.show()

    def show_error(self, message: str) -> None:
        self.progress_row.hide()
        self.btn_cancel.hide()
        self.lbl_summary.setText(message)
        if self._current_update is not None:
            self.btn_update.setEnabled(True)
            self.btn_update.show()
            self.btn_notes.show()
        self.btn_later.setText(tr("Później"))
        self.btn_later.show()
        self.show()

    def _toggle_notes(self) -> None:
        self._notes_expanded = not self._notes_expanded
        self.txt_notes.setVisible(self._notes_expanded)
        self.btn_notes.setText(tr("Ukryj opis zmian") if self._notes_expanded else tr("Opis zmian"))

    def _on_later(self) -> None:
        self.hide()
        self.sig_later_clicked.emit()
