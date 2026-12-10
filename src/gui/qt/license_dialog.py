"""Read the licence documents actually present in this application/runtime.

No licence is inferred from a package or binary name. Missing documents remain
missing; the bundled notices are displayed verbatim, not certified by this UI.
"""
from pathlib import Path
import subprocess
import sys
import sysconfig
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QDialog, QVBoxLayout, QLabel, QComboBox, QPlainTextEdit, QDialogButtonBox
from src.gui.qt.i18n import tr


def license_documents(app_root: Path) -> list[tuple[str, Path]]:
    root = Path(app_root).resolve()
    documents: dict[Path, str] = {}

    def add(path: Path, base: Path, prefix: str = "") -> None:
        resolved = path.resolve()
        if path.is_file() and resolved.is_relative_to(base.resolve()):
            documents[resolved] = prefix + path.relative_to(base).as_posix()

    def scan(base: Path, prefix: str = "") -> None:
        if not base.is_dir():
            return
        for path in base.rglob("*"):
            rel_parts = Path(prefix + path.relative_to(base).as_posix()).parts[:-1]
            in_license_directory = any(part.lower() in {"licenses", "license", "licences", "licence", "notices"}
                                       for part in rel_parts)
            if in_license_directory or path.name.lower().startswith(("license", "licence", "copying", "notice", "copyright")):
                add(path, base, prefix)

    for name in ("THIRD_PARTY_NOTICES.txt", "LICENSE", "LICENSE.txt", "SOURCE_PROVENANCE_MANIFEST.json"):
        add(root / name, root)
    for directory in ("licenses", "runtime/telemetry_parser", "third_party/gpmf-parser", "runtime/common/ffmpeg", "mpv-dev"):
        scan(root / directory, directory + "/")
    embedded = root / "python"
    if embedded.is_dir():
        python_root = embedded
        site = embedded / "Lib/site-packages"
        prefix = "python/"
    else:
        python_root = Path(sys.base_prefix)
        site = Path(sysconfig.get_path("purelib"))
        prefix = tr("Środowisko developerskie: ")
    for name in ("LICENSE", "LICENSE.txt", "LICENSE.md"):
        add(python_root / name, python_root, prefix)
    if site.is_dir():
        for metadata in sorted(site.glob("*.dist-info")):
            scan(metadata, prefix + "Lib/site-packages/" + metadata.name + "/")
    return sorted(((label, path) for path, label in documents.items()), key=lambda row: row[0].casefold())


class LicensePanel(QWidget):
    documents_ready = Signal(object)
    probe_ready = Signal(object, str)

    def __init__(self, app_root: Path, parent=None):
        super().__init__(parent)
        self.app_root = Path(app_root).resolve()
        self._probe = None
        self.setObjectName("licensePanel")
        self._apply_theme()
        from src.gui.qt.theme_manager import ThemeManager
        _tm = ThemeManager.instance()
        if _tm is not None:
            _tm.theme_changed.connect(self._apply_theme)
        layout = QVBoxLayout(self)
        title = QLabel(tr("Licencje zewnętrznych komponentów"))
        title.setStyleSheet("font-weight: bold; padding: 4px;")
        layout.addWidget(title)
        note = QLabel(tr("Dokumenty dołączone do aplikacji i używanego środowiska Python. "
                      "Wyświetlane są oryginalne treści; brak dokumentu nie potwierdza licencji komponentu. "
                      "THIRD_PARTY_NOTICES może zawierać informacje ogólne zależne od wydania."))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.documents = QComboBox()
        self.documents.setMinimumContentsLength(35)
        self.documents.currentIndexChanged.connect(self._show_document)
        layout.addWidget(self.documents)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText(tr("Wczytywanie dokumentów..."))
        layout.addWidget(self.text)
        self.documents_ready.connect(self._populate)
        self.probe_ready.connect(self._show_probe_result)

        def collect():
            try:
                found = license_documents(self.app_root)
            except OSError as exc:
                found = str(exc)
            try:
                self.documents_ready.emit(found)
            except RuntimeError:
                pass  # The parent window may have closed while scanning files.
        self._collect_documents = collect
        self._documents_started = False

    def showEvent(self, event):
        super().showEvent(event)
        if not self._documents_started:
            self._documents_started = True
            threading.Thread(target=self._collect_documents, daemon=True, name="LicenseDocuments").start()

    def _apply_theme(self, *_args) -> None:
        """Jasny: biały panel z czarnym tekstem (bez zmian); Ciemny: powierzchnia i tekst z motywu."""
        from src.gui.qt.theme_manager import current_palette
        t = current_palette()
        bg, fg = (t.panel, t.fg) if t.is_dark else ("white", "black")
        self.setStyleSheet(f"QWidget#licensePanel {{ background: {bg}; color: {fg}; }} "
                           f"QWidget#licensePanel QLabel, QWidget#licensePanel QPlainTextEdit, "
                           f"QWidget#licensePanel QComboBox {{ background: {bg}; color: {fg}; }}")

    def _populate(self, documents):
        if isinstance(documents, str):
            self.text.setPlainText(tr("Nie udało się odczytać dokumentów: ") + documents)
            return
        for label, path in documents:
            self.documents.addItem(label, str(path))
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            for directory in (self.app_root / "runtime/common/ffmpeg", self.app_root):
                executable = directory / name
                if executable.is_file():
                    self.documents.addItem(name + tr(" — licencja zgłoszona przez dołączony program"), {"executable": str(executable)})
                    break
        if not self.documents.count():
            self.text.setPlainText(tr("W tym katalogu aplikacji nie znaleziono dokumentów licencyjnych."))

    def _show_document(self, _index):
        path = self.documents.currentData()
        self.stop_probe()
        if isinstance(path, dict):
            self.text.setPlainText(tr("Odczytywanie informacji z dołączonego programu..."))
            try:
                probe = self._probe = subprocess.Popen(
                    [path["executable"], "-L"], stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as exc:
                self.text.setPlainText(tr("Nie udało się uruchomić odczytu licencji.\n") + str(exc))
                return

            def read_probe():
                try:
                    output, _ = probe.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    probe.kill()
                    output, _ = probe.communicate()
                message = output.decode("utf-8", "replace")
                if probe.returncode:
                    message = tr("Odczyt licencji nie powiódł się.\n") + message
                try:
                    self.probe_ready.emit(probe, message)
                except RuntimeError:
                    pass  # The panel may have closed while the pipe was drained.

            threading.Thread(target=read_probe, daemon=True, name="LicenseProbe").start()
            return
        if path:
            try:
                self.text.setPlainText(Path(path).read_text(encoding="utf-8-sig", errors="replace"))
            except OSError as exc:
                self.text.setPlainText(tr("Nie udało się odczytać dokumentu: ") + str(exc))

    def stop_probe(self):
        if self._probe is not None:
            self._probe.kill()
            self._probe = None

    def _show_probe_result(self, probe, message):
        if self._probe is probe:
            self._probe = None
            self.text.setPlainText(message)

    def closeEvent(self, event):
        self.stop_probe()
        super().closeEvent(event)


class LicenseDialog(QDialog):
    """Separate, resizable window with the licence documents (settings button)."""
    def __init__(self, app_root: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Licencje zewnętrznych komponentów"))
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(480, 320)
        self.resize(900, 650)
        layout = QVBoxLayout(self)
        self.panel = LicensePanel(app_root, self)
        self.documents = self.panel.documents
        self.text = self.panel.text
        layout.addWidget(self.panel, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

    @property
    def _probe(self):
        return self.panel._probe

    def done(self, result):
        self.panel.stop_probe()
        super().done(result)

    def closeEvent(self, event):
        self.panel.stop_probe()
        super().closeEvent(event)
