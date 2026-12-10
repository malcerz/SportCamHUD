"""Okno „O programie” prezentujące wersję, prawa autorskie, licencję GPL-3.0-or-later i źródła."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from src.gui.qt.i18n import tr
from src.version import APP_BUILD_COMMIT, APP_VERSION

APP_COPYRIGHT = "Copyright (C) 2024-2026 Malcerz"
APP_LICENSE_SPDX = "GPL-3.0-or-later"
APP_SOURCE_URL = "https://github.com/malcerz/SportCamHUD"
APP_RELEASES_URL = "https://github.com/malcerz/SportCamHUD/releases"


def about_summary_text(app_root: Path) -> str:
    """Zwróć zlokalizowany opis programu, licencji i sposobu uzyskania kodu źródłowego."""
    commit = APP_BUILD_COMMIT if APP_BUILD_COMMIT and APP_BUILD_COMMIT != "unknown" else "-"
    license_present = (Path(app_root) / "LICENSE").is_file()
    notices_present = (Path(app_root) / "THIRD_PARTY_NOTICES.txt").is_file()
    manifest_present = (Path(app_root) / "SOURCE_PROVENANCE_MANIFEST.json").is_file()

    lines = [
        tr("SportCamHUD v{0} (commit: {1})", APP_VERSION, commit),
        APP_COPYRIGHT,
        "",
        tr("Licencja programu: GNU General Public License v3.0 lub nowsza ({0}).", APP_LICENSE_SPDX),
        tr("Ten program jest wolnym oprogramowaniem i jest dostarczany BEZ JAKIEJKOLWIEK GWARANCJI; szczegółowe warunki określa licencja GNU GPL v3 (plik LICENSE)."),
        "",
        tr("Zewnętrzne biblioteki, komponenty uruchomieniowe (FFmpeg, libmpv, Python, PySide6/Qt 6, OpenCV, telemetry_parser, gpmf-parser), nagłówki SDK oraz pozostałe zasoby zachowują własne prawa autorskie i własne licencje — szczegóły w oknie „Licencje komponentów zewnętrznych” oraz w pliku THIRD_PARTY_NOTICES.txt."),
        "",
        tr("Kod źródłowy (Corresponding Source):"),
        f"  • Repozytorium: {APP_SOURCE_URL}",
        f"  • Wydania i archiwa źródeł: {APP_RELEASES_URL}",
        f"  • LICENSE: {'OK' if license_present else '-'} | THIRD_PARTY_NOTICES.txt: {'OK' if notices_present else '-'} | SOURCE_PROVENANCE_MANIFEST.json: {'OK' if manifest_present else '-'}",
    ]
    return "\n".join(lines)


class AboutDialog(QDialog):
    """Okno informacyjne „O programie” z licencją GPL-3.0-or-later i odnośnikiem do licencji komponentów."""

    def __init__(
        self,
        app_root: Path,
        parent=None,
        *,
        on_open_licenses: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.app_root = Path(app_root).resolve()
        self._on_open_licenses = on_open_licenses
        self.setWindowTitle(tr("O programie — SportCamHUD"))
        self.setMinimumSize(520, 360)
        self.resize(680, 440)

        layout = QVBoxLayout(self)
        header = QLabel(tr("SportCamHUD — Licencja i informacje o programie"))
        header.setStyleSheet("font-size: 14px; font-weight: bold; padding: 2px 0;")
        layout.addWidget(header)

        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setPlainText(about_summary_text(self.app_root))
        layout.addWidget(self.summary, 1)

        footer = QHBoxLayout()
        self.btn_open_licenses = QPushButton(tr("Licencje komponentów zewnętrznych"))
        self.btn_open_licenses.clicked.connect(self._open_licenses)
        footer.addWidget(self.btn_open_licenses)
        footer.addStretch()

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        footer.addWidget(buttons)
        layout.addLayout(footer)

    def _open_licenses(self) -> None:
        if self._on_open_licenses is not None:
            self._on_open_licenses()
