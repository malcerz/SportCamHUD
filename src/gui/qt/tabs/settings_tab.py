
from src.config_paths import default_layout_path
"""Zakładka Ustawienia — konfiguracja programu."""

import json
from pathlib import Path
import threading

from PySide6.QtCore import Qt, Signal, QTimer, QSignalBlocker
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QGroupBox, QFormLayout, QComboBox,
    QSpinBox, QPushButton, QLineEdit, QHBoxLayout, QFileDialog,
    QCheckBox, QMessageBox, QLabel, QScrollArea, QSizePolicy,
)
from PySide6.QtGui import QFontDatabase

from src.gui.qt.i18n import LANGUAGES, active_language, preferred_language, tr, tr_text, tr_text
from src.gui.qt.signals import get_signals


class SettingsTab(QWidget):
    """Zakładka ustawień aplikacji."""

    sig_garmin_status = Signal(str, str)
    sig_strava_status = Signal(str, str)
    sig_esri_status = Signal(int, bool, str)
    sig_check_updates_requested = Signal()
    sig_install_update_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.signals = get_signals()
        self.base_dir = Path(__file__).resolve().parents[4]
        self._render_job_active = False
        self._analysis_active = False
        self._garmin_dialog = None
        self._garmin_busy = False
        self._esri_generation = 0
        self.sig_esri_status.connect(self._update_esri_status)
        self.sig_garmin_status.connect(self._update_garmin_status)
        self.sig_strava_status.connect(self._update_strava_status)
        self.signals.sig_map_online_tiles_changed.connect(self._sync_map_online_tiles_checkbox)
        self._build_ui()
        self._load_integration_settings()
        self._load_map_cache_settings()
        # Przywróć font z kontrolera po jego inicjalizacji (emitowany przez sig_global_font_restored)
        self.signals.sig_global_font_restored.connect(self._on_global_font_restored)
        self.signals.sig_render_state.connect(self._on_render_state)
        self.signals.sig_progress.connect(self._on_progress)

    def _build_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._license_window = None
        self._about_window = None
        self.settings_scroll = QScrollArea()
        self.settings_scroll.setWidgetResizable(True)
        self.settings_content = QWidget()
        self.settings_scroll.setWidget(self.settings_content)
        outer.addWidget(self.settings_scroll)
        vbox = QVBoxLayout(self.settings_content)
        vbox.setAlignment(Qt.AlignTop)
        vbox.setContentsMargins(24, 24, 24, 24)

        # ── Ogólne ────────────────────────────────────────────────────
        general = QGroupBox(tr("Ogólne"))
        general.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        form = QFormLayout(general)
        form.setSpacing(10)

        self.cmb_lang = QComboBox()
        for code, label in LANGUAGES.items():
            self.cmb_lang.addItem(label, code)
        form.addRow(tr("Język:"), self.cmb_lang)

        # Motyw GUI: Jasny / Ciemny (ThemeManager). Zmiana działa od razu; trwały zapis - "Zapisz ustawienia".
        from src.gui.qt.theme_manager import THEME_NAMES, ThemeManager, normalize_theme_name
        self.cmb_theme = QComboBox()
        for name in THEME_NAMES:
            self.cmb_theme.addItem(tr(name), name)
        mgr = ThemeManager.instance()
        self.cmb_theme.setCurrentIndex(self.cmb_theme.findData(mgr.name if mgr is not None else THEME_NAMES[0]))
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_selected)
        form.addRow(tr("Motyw:"), self.cmb_theme)

        # Startowy preset
        row_preset = QHBoxLayout()
        self.edit_startup_preset = QLineEdit("")
        self.edit_startup_preset.setMinimumHeight(28)
        self.edit_startup_preset.setPlaceholderText(tr("(domyślny def_layout.json)"))
        # Trwały zapis wyłącznie zielonym „Zapisz ustawienia”.
        row_preset.addWidget(self.edit_startup_preset)
        btn_preset = QPushButton(tr("Wybierz"))
        btn_preset.setMinimumHeight(28)
        btn_preset.clicked.connect(
            lambda: self._browse_file(self.edit_startup_preset, "preset")
        )
        row_preset.addWidget(btn_preset)
        btn_clear = QPushButton(tr("Wyczyść"))
        btn_clear.setMinimumHeight(28)
        btn_clear.clicked.connect(lambda: self.edit_startup_preset.setText(""))
        row_preset.addWidget(btn_clear)
        form.addRow(tr("Startowy preset:"), row_preset)

        row_export_dir = QHBoxLayout()
        self.edit_default_export_dir = QLineEdit("")
        self.edit_default_export_dir.setMinimumHeight(28)
        self.edit_default_export_dir.setPlaceholderText(tr("Domyślnie: katalog filmu źródłowego."))
        row_export_dir.addWidget(self.edit_default_export_dir)
        self.btn_export_dir = QPushButton(tr("Wybierz"))
        self.btn_export_dir.setMinimumHeight(28)
        self.btn_export_dir.clicked.connect(self._browse_default_export_dir)
        row_export_dir.addWidget(self.btn_export_dir)
        self.btn_clear_export_dir = QPushButton(tr("Wyczyść"))
        self.btn_clear_export_dir.setMinimumHeight(28)
        self.btn_clear_export_dir.clicked.connect(self._clear_default_export_dir)
        row_export_dir.addWidget(self.btn_clear_export_dir)
        form.addRow(tr("Domyślny folder eksportu:"), row_export_dir)

        vbox.addWidget(general)

        # ── Czcionka HUD ──────────────────────────────────────────────
        font_group = QGroupBox(tr("Czcionka HUD"))
        font_group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        font_form = QFormLayout(font_group)
        font_form.setSpacing(10)

        self.cmb_font = QComboBox()
        families = QFontDatabase().families()
        self.cmb_font.addItems(families)
        if "Arial" in families:
            self.cmb_font.setCurrentText("Arial")
        self.cmb_font.currentTextChanged.connect(
            lambda f: self.signals.sig_settings_changed.emit("font", f)
        )
        font_form.addRow(tr("Czcionka:"), self.cmb_font)

        self.spin_outline = QSpinBox()
        self.spin_outline.setRange(0, 10)
        self.spin_outline.setValue(3)
        self.spin_outline.valueChanged.connect(
            lambda v: self.signals.sig_settings_changed.emit("outline", v)
        )
        font_form.addRow(tr("Obramowanie:"), self.spin_outline)

        # Przycisk jawnego zapisu ustawień globalnych
        self.btn_save_settings = QPushButton(tr("Zapisz ustawienia"))
        self.btn_save_settings.setMinimumHeight(32)
        self.btn_save_settings.setToolTip(
            tr("Zapisuje wszystkie ustawienia z tej zakładki (startowy preset, "
            "folder eksportu, język, motyw, pomijanie pauz, log eksportu AMD, "
            "czcionkę, obramowanie). "
            "Zostaną przywrócone po ponownym uruchomieniu.")
        )
        self.btn_save_settings.setStyleSheet(
            "QPushButton { background-color: #2a5a2a; color: #aaffaa; "
            "font-weight: bold; border-radius: 4px; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #3a7a3a; }"
        )
        self.btn_save_settings.clicked.connect(self._on_save_settings_clicked)
        font_form.addRow(self.btn_save_settings)

        vbox.addWidget(font_group)

        # ── Wydajność ─────────────────────────────────────────────────
        perf_group = QGroupBox(tr("Wydajność"))
        perf_group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        perf_form = QFormLayout(perf_group)
        perf_form.setSpacing(10)

        row_cache = QHBoxLayout()
        _cache_display = "cache/"
        try:
            from src.msix_runtime import is_msix_packaged
            if is_msix_packaged():
                from src.telemetry_cache_manager import get_cache_root
                _cache_display = str(get_cache_root())
        except Exception:
            pass
        self.edit_cache = QLineEdit(_cache_display)
        self.edit_cache.setMinimumHeight(28)
        row_cache.addWidget(self.edit_cache)
        btn_cache = QPushButton(tr("Wybierz"))
        btn_cache.setMinimumHeight(28)
        btn_cache.clicked.connect(lambda: self._browse_dir(self.edit_cache))
        row_cache.addWidget(btn_cache)
        self.btn_clear_cache = QPushButton(tr("Czyść cache"))
        self.btn_clear_cache.setMinimumHeight(28)
        self.btn_clear_cache.setToolTip(
            tr("Cache można wyczyścić po zakończeniu aktywnego zadania.")
        )
        self.btn_clear_cache.clicked.connect(self._clear_generated_cache)
        row_cache.addWidget(self.btn_clear_cache)
        perf_form.addRow(tr("Katalog cache:"), row_cache)

        # Ścieżka ffmpeg
        row_ffmpeg = QHBoxLayout()
        self.edit_ffmpeg = QLineEdit("")
        self.edit_ffmpeg.setMinimumHeight(28)
        self.edit_ffmpeg.setPlaceholderText(tr("(auto-wykrywanie)"))
        row_ffmpeg.addWidget(self.edit_ffmpeg)
        btn_ffmpeg = QPushButton(tr("Wybierz"))
        btn_ffmpeg.setMinimumHeight(28)
        btn_ffmpeg.clicked.connect(lambda: self._browse_file(self.edit_ffmpeg, "ffmpeg"))
        row_ffmpeg.addWidget(btn_ffmpeg)
        perf_form.addRow(tr("Ścieżka ffmpeg:"), row_ffmpeg)

        vbox.addWidget(perf_group)

        diagnostics_group = QGroupBox(tr("Diagnostyka"))
        diagnostics_group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        diagnostics_form = QFormLayout(diagnostics_group)
        self.chk_export_logging = QCheckBox(tr("Zapisuj logi eksportu"))
        self.chk_export_logging.setToolTip(
            tr("Log eksportu zapisywany w tym samym miejscu co film, pod tą samą nazwą (.log).")
        )
        self.chk_amd_export_logging = self.chk_export_logging  # Compatibility alias
        self.chk_export_logging.toggled.connect(
            lambda v: self.signals.sig_settings_changed.emit("export_logging_enabled", v)
        )
        diagnostics_form.addRow(self.chk_export_logging)
        self.chk_project_load_logging = QCheckBox(tr("Zapisuj logi wczytywania projektu"))
        self.chk_project_load_logging.setChecked(False)
        self.chk_project_load_logging.setToolTip(
            tr("Log diagnostyczny wczytywania projektu zapisywany obok pierwszego filmu (*.load.log) lub w katalogu logów użytkownika.")
        )
        self.chk_project_load_logging.toggled.connect(
            lambda v: self.signals.sig_settings_changed.emit("project_load_logging_enabled", v)
        )
        diagnostics_form.addRow(self.chk_project_load_logging)
        vbox.addWidget(diagnostics_group)

        # ── Wykresy ───────────────────────────────────────────────────
        charts_group = QGroupBox(tr("Wykresy"))
        charts_group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        charts_form = QFormLayout(charts_group)
        charts_form.setSpacing(10)

        self.chk_skip_pauses = QCheckBox(tr("Pomiń pauzy aktywności"))
        self.chk_skip_pauses.setChecked(False)
        self.chk_skip_pauses.toggled.connect(
            lambda v: self.signals.sig_settings_changed.emit("charts_skip_pauses", v)
        )
        charts_form.addRow(self.chk_skip_pauses)

        vbox.addWidget(charts_group)

        # ── Integracje / Dane aktywności ──────────────────────────────
        integ_group = QGroupBox(tr("Integracje / Dane aktywności"))
        integ_group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        integ_form = QFormLayout(integ_group)
        integ_form.setSpacing(10)

        self.cmb_auto_source = QComboBox()
        self.cmb_auto_source.addItem("--", "none")
        self.cmb_auto_source.addItem("Garmin Connect", "garmin")
        self.cmb_auto_source.addItem("Strava", "strava")
        integ_form.addRow(tr("Automatyczne źródło aktywności:"), self.cmb_auto_source)

        # Garmin panel
        self.garmin_container = QWidget()
        garmin_layout = QFormLayout(self.garmin_container)
        garmin_layout.setContentsMargins(0, 4, 0, 4)
        garmin_layout.setSpacing(8)

        row_garmin_btn = QHBoxLayout()
        self.btn_garmin_connect = QPushButton(tr("Połącz z Garmin Connect"))
        self.btn_garmin_connect.setMinimumHeight(28)
        self.btn_garmin_connect.clicked.connect(self._on_garmin_connect_clicked)
        row_garmin_btn.addWidget(self.btn_garmin_connect)
        self.btn_garmin_test = QPushButton(tr("Sprawdź połączenie"))
        self.btn_garmin_test.setMinimumHeight(28)
        self.btn_garmin_test.clicked.connect(self._on_garmin_test_clicked)
        row_garmin_btn.addWidget(self.btn_garmin_test)
        self.btn_garmin_disconnect = QPushButton(tr("Rozłącz"))
        self.btn_garmin_disconnect.setMinimumHeight(28)
        self.btn_garmin_disconnect.clicked.connect(self._on_garmin_disconnect_clicked)
        row_garmin_btn.addWidget(self.btn_garmin_disconnect)
        self.lbl_garmin_status = QLabel(tr("Status: Niepołączono"))
        self.lbl_garmin_status.setStyleSheet("color: #888888;")
        row_garmin_btn.addWidget(self.lbl_garmin_status, 1)
        garmin_layout.addRow("", row_garmin_btn)

        integ_form.addRow(self.garmin_container)

        # Strava panel
        self.strava_container = QWidget()
        strava_layout = QFormLayout(self.strava_container)
        strava_layout.setContentsMargins(0, 4, 0, 4)
        strava_layout.setSpacing(8)

        self.edit_strava_client_id = QLineEdit("")
        self.edit_strava_client_id.setMinimumHeight(28)
        self.edit_strava_client_id.setPlaceholderText(tr("np. 123456"))
        self.edit_strava_client_id.textChanged.connect(self._on_strava_client_id_changed)
        strava_layout.addRow(tr("Client ID:"), self.edit_strava_client_id)

        self.edit_strava_client_secret = QLineEdit("")
        self.edit_strava_client_secret.setMinimumHeight(28)
        self.edit_strava_client_secret.setEchoMode(QLineEdit.Password)
        self.edit_strava_client_secret.setPlaceholderText(tr("(wprowadź client secret)"))
        self.edit_strava_client_secret.textChanged.connect(self._on_strava_client_secret_changed)
        strava_layout.addRow(tr("Client Secret:"), self.edit_strava_client_secret)

        row_strava_btn = QHBoxLayout()
        self.btn_strava_connect = QPushButton(tr("Połącz ze Strava"))
        self.btn_strava_connect.setMinimumHeight(28)
        self.btn_strava_connect.clicked.connect(self._on_strava_connect_clicked)
        row_strava_btn.addWidget(self.btn_strava_connect)

        self.btn_strava_test = QPushButton(tr("Sprawdź połączenie"))
        self.btn_strava_test.setMinimumHeight(28)
        self.btn_strava_test.clicked.connect(self._on_strava_test_clicked)
        row_strava_btn.addWidget(self.btn_strava_test)

        self.lbl_strava_status = QLabel(tr("Status: Niepołączono"))
        self.lbl_strava_status.setStyleSheet("color: #888888;")
        row_strava_btn.addWidget(self.lbl_strava_status, 1)
        strava_layout.addRow("", row_strava_btn)

        integ_form.addRow(self.strava_container)

        self.cmb_auto_source.currentIndexChanged.connect(self._on_auto_source_changed)

        integ_privacy = QLabel(
            tr(
                "Połączenia z Garmin Connect i Strava są nawiązywane wyłącznie po Twojej jawnej konfiguracji "
                "i logowaniu. Tokeny sesji oraz klucze API są przechowywane lokalnie w Menedżerze poświadczeń "
                "systemu Windows (nie w plikach układów ani logach)."
            )
        )
        integ_privacy.setStyleSheet("color: #888888; font-size: 11px; font-weight: normal;")
        integ_privacy.setWordWrap(True)
        integ_form.addRow(integ_privacy)

        vbox.addWidget(integ_group)

        self.esri_group = QGroupBox(tr("Integracje → Esri World Imagery"))
        esri_form = QFormLayout(self.esri_group)
        self.edit_esri_key = QLineEdit()
        self.edit_esri_key.setEchoMode(QLineEdit.Password)
        self.edit_esri_key.setPlaceholderText(tr("Wprowadź nowy klucz; zapisany klucz pozostaje ukryty"))
        esri_form.addRow(tr("Klucz API Esri:"), self.edit_esri_key)
        esri_buttons = QHBoxLayout()
        self.btn_esri_save = QPushButton(tr("Zapisz"))
        self.btn_esri_test = QPushButton(tr("Sprawdź połączenie"))
        self.btn_esri_delete = QPushButton(tr("Usuń klucz"))
        self.btn_esri_save.clicked.connect(self._save_esri_key)
        self.btn_esri_test.clicked.connect(self._test_esri_key)
        self.btn_esri_delete.clicked.connect(self._delete_esri_key)
        for button in (self.btn_esri_save, self.btn_esri_test, self.btn_esri_delete):
            esri_buttons.addWidget(button)
        esri_form.addRow(esri_buttons)
        from src.integrations.esri import esri_client, INSTRUCTIONS
        self.lbl_esri_status = QLabel(tr_text(esri_client.status))
        self.lbl_esri_status.setWordWrap(True)
        esri_form.addRow("Status:", self.lbl_esri_status)
        info = QLabel(tr('<a href="{0}">Jak uzyskać klucz Esri</a><br>Wymagane uprawnienie: premium:user:basemaps.<br>Klucz należy do Ciebie. Odpowiadasz za koszty swojego konta Esri.', f'{INSTRUCTIONS}'))
        info.setOpenExternalLinks(True)
        info.setWordWrap(True)
        esri_form.addRow(info)
        vbox.addWidget(self.esri_group)
        self._build_map_cache_section(vbox)
        self._build_updates_section(vbox)

        vbox.addStretch()

        # Dokumenty licencyjne i okno O programie: osobne okna otwierane na żądanie.
        row_licenses = QHBoxLayout()
        self.btn_licenses = QPushButton(tr("Licencje komponentów zewnętrznych"))
        self.btn_licenses.setToolTip(tr("Otwiera okno z dokumentami licencyjnymi i informacjami THIRD_PARTY_NOTICES dołączonymi do aplikacji."))
        self.btn_licenses.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.btn_licenses.clicked.connect(self.show_licenses)
        row_licenses.addWidget(self.btn_licenses)
        self.btn_about = QPushButton(tr("O programie"))
        self.btn_about.setToolTip(tr("Wyświetla informacje o wersji, prawach autorskich, licencji GPL-3.0-or-later oraz kodzie źródłowym."))
        self.btn_about.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.btn_about.clicked.connect(self.show_about)
        row_licenses.addWidget(self.btn_about)
        row_licenses.addStretch()
        vbox.addLayout(row_licenses)

    def _esri_changed(self):
        from src.integrations.esri import esri_client
        self._esri_generation += 1
        esri_client.credentials_changed()
        self.edit_esri_key.clear()
        self.lbl_esri_status.setText(tr_text(esri_client.status))
        self.btn_esri_test.setEnabled(True)
        self.signals.sig_map_credentials_changed.emit()

    def _save_esri_key(self):
        from src.integrations.credential_store import save_map_api_key
        key = self.edit_esri_key.text().strip()
        if not key:
            self.lbl_esri_status.setText(tr("Wprowadź klucz API Esri"))
            return
        if save_map_api_key("esri", key):
            self._esri_changed()
        else:
            self.lbl_esri_status.setText(tr("Nie udało się zapisać klucza w Windows Credential Manager"))

    def _delete_esri_key(self):
        from src.integrations.credential_store import delete_map_api_key
        if delete_map_api_key("esri"):
            self._esri_changed()
        else:
            self.lbl_esri_status.setText(tr("Nie udało się usunąć klucza z Windows Credential Manager"))

    def _test_esri_key(self):
        from src.integrations.esri import esri_client
        if self.edit_esri_key.text().strip():
            self.lbl_esri_status.setText(tr("Najpierw zapisz wprowadzony klucz"))
            return
        generation = self._esri_generation
        self.btn_esri_test.setEnabled(False)
        self.lbl_esri_status.setText(tr("Sprawdzanie połączenia…"))
        def run():
            ok, message = esri_client.test_connection()
            self.sig_esri_status.emit(generation, ok, message)
        threading.Thread(target=run, name="EsriConnectionTest", daemon=True).start()

    def _update_esri_status(self, generation, ok, message):
        if generation != self._esri_generation:
            return
        self.btn_esri_test.setEnabled(True)
        self.lbl_esri_status.setText(tr_text(message))
        self.lbl_esri_status.setStyleSheet("color: #88cc88" if ok else "color: #eeaa77")
        if ok:
            self.signals.sig_map_credentials_changed.emit()

    def focus_esri(self):
        self.settings_scroll.ensureWidgetVisible(self.esri_group)
        self.edit_esri_key.setFocus()

    def show_licenses(self) -> None:
        """Otwiera (lub przywołuje) okno licencji komponentów zewnętrznych."""
        from src.gui.qt.license_dialog import LicenseDialog
        window = self._license_window
        if window is None:
            window = LicenseDialog(self.base_dir, self.window())
            window.setModal(False)
            window.setAttribute(Qt.WA_DeleteOnClose, True)
            window.destroyed.connect(lambda *_: setattr(self, "_license_window", None))
            self._license_window = window
        window.show()
        window.raise_()
        window.activateWindow()

    def show_about(self) -> None:
        """Otwiera (lub przywołuje) okno O programie z informacjami licencyjnymi."""
        from src.gui.qt.about_dialog import AboutDialog
        window = self._about_window
        if window is None:
            window = AboutDialog(self.base_dir, self.window(), on_open_licenses=self.show_licenses)
            window.setModal(False)
            window.setAttribute(Qt.WA_DeleteOnClose, True)
            window.destroyed.connect(lambda *_: setattr(self, "_about_window", None))
            self._about_window = window
        window.show()
        window.raise_()
        window.activateWindow()

    def shutdown(self) -> None:
        """Zamyka okna licencji i O programie przy zamykaniu aplikacji."""
        about, self._about_window = self._about_window, None
        if about is not None:
            try:
                about.close()
            except RuntimeError:
                pass
        window, self._license_window = self._license_window, None
        if window is not None:
            try:
                window.close()
            except RuntimeError:
                pass  # Okno zostało już zniszczone.

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    def _on_auto_source_changed(self, _index: int = 0, *, notify: bool = True) -> None:
        source = str(self.cmb_auto_source.currentData() or "none")
        self.garmin_container.setVisible(source == "garmin")
        self.strava_container.setVisible(source == "strava")
        if notify:
            self.signals.sig_settings_changed.emit("auto_activity_source", source)

    def _set_garmin_busy(self, busy: bool) -> None:
        self._garmin_busy = busy
        for button in (self.btn_garmin_connect, self.btn_garmin_test, self.btn_garmin_disconnect):
            button.setEnabled(not busy)

    def _on_garmin_connect_clicked(self) -> None:
        if self._garmin_busy:
            return
        try:
            import PySide6.QtWebEngineWidgets  # noqa: F401
            import PySide6.QtWebEngineCore  # noqa: F401
        except ImportError as exc:
            self._update_garmin_status(tr("Status: Brak Qt WebEngine ({0}). Zainstaluj pełny pakiet PySide6.", exc), "#ff5555")
            return
        try:
            from src.gui.qt.garmin_login import GarminLoginDialog
        except Exception as exc:
            self._update_garmin_status(tr("Status: Błąd modułu logowania Garmin ({0}).", exc), "#ff5555")
            return
        self._set_garmin_busy(True)
        self.lbl_garmin_status.setText(tr("Status: Oczekiwanie na logowanie na stronie Garmin…"))
        self.lbl_garmin_status.setStyleSheet("color: #ffa500;")
        self._garmin_dialog = GarminLoginDialog(self)
        self._garmin_dialog.auth_finished.connect(self._on_garmin_auth_finished)
        self._garmin_dialog.show()

    def _on_garmin_auth_finished(self, ok: bool, message: str) -> None:
        text = tr("Status: Połączono z Garmin Connect") if ok else tr("Status: {0}", tr(message))
        if ok and message != "Garmin Connect":
            text += f" — {message}"
        self._update_garmin_status(text, "#44ff44" if ok else "#ff5555")

    def _on_garmin_disconnect_clicked(self) -> None:
        if self._garmin_busy:
            return
        self._set_garmin_busy(True)
        threading.Thread(target=self._bg_disconnect_garmin, daemon=True).start()

    def _bg_disconnect_garmin(self) -> None:
        from src.integrations.garmin_auth import GarminAuthClient, GarminAuthError
        try:
            GarminAuthClient().logout()
            self.sig_garmin_status.emit(tr("Status: Niepołączono"), "#888888")
        except GarminAuthError as exc:
            self.sig_garmin_status.emit(tr("Status: {0}", tr(str(exc))), "#ff5555")

    def _on_garmin_test_clicked(self) -> None:
        if self._garmin_busy:
            return
        self._set_garmin_busy(True)
        self.lbl_garmin_status.setText(tr("Status: Sprawdzanie zapisanej sesji..."))
        self.lbl_garmin_status.setStyleSheet("color: #ffa500;")
        threading.Thread(target=self._bg_test_garmin, daemon=True).start()

    def _bg_test_garmin(self) -> None:
        try:
            from src.integrations.garmin_connect import GarminProvider
            provider = GarminProvider()
            ok, msg = provider.test_connection()
        except Exception as exc:
            ok, msg = False, tr("Błąd połączenia: {0}", tr(str(exc)))
        if ok:
            self.sig_garmin_status.emit(tr("Status: Połączono z Garmin Connect — {0}", msg), "#44ff44")
        else:
            self.sig_garmin_status.emit(tr("Status: {0}", tr(msg)), "#ff5555")

    def _update_garmin_status(self, text: str, color: str) -> None:
        self._set_garmin_busy(False)
        self.lbl_garmin_status.setText(tr(text))
        self.lbl_garmin_status.setStyleSheet(f"color: {color};")

    def _on_strava_client_id_changed(self, text: str) -> None:
        self.signals.sig_settings_changed.emit("strava_client_id", text.strip())

    def _on_strava_client_secret_changed(self, text: str) -> None:
        if text:
            from src.integrations import credential_store
            credential_store.save_strava_client_secret(text.strip())

    def _on_strava_connect_clicked(self) -> None:
        self.btn_strava_connect.setEnabled(False)
        self.lbl_strava_status.setText(tr("Oczekiwanie na autoryzację w przeglądarce..."))
        self.lbl_strava_status.setStyleSheet("color: #ffa500;")
        threading.Thread(target=self._bg_connect_strava, args=(
            self.edit_strava_client_id.text().strip(), self.edit_strava_client_secret.text().strip(),
        ), daemon=True).start()

    def _bg_connect_strava(self, client_id: str = "", client_secret: str = "") -> None:
        try:
            from src.integrations import credential_store
            from src.integrations.strava import run_strava_oauth_flow
            secret = client_secret or credential_store.get_strava_client_secret() or ""
            ok, msg = run_strava_oauth_flow(client_id, secret, translate=tr)
        except Exception as exc:
            ok, msg = False, tr("Błąd połączenia: {0}", tr(str(exc)))
        if ok:
            self.sig_strava_status.emit(tr("Status: Połączono jako {0}", msg), "#44ff44")
        else:
            self.sig_strava_status.emit(tr("Status: {0}", tr(msg)), "#ff5555")

    def _on_strava_test_clicked(self) -> None:
        self.btn_strava_test.setEnabled(False)
        self.lbl_strava_status.setText(tr("Sprawdzanie połączenia..."))
        self.lbl_strava_status.setStyleSheet("color: #ffa500;")
        threading.Thread(target=self._bg_test_strava, args=(self.edit_strava_client_id.text().strip(),), daemon=True).start()

    def _bg_test_strava(self, client_id: str = "") -> None:
        try:
            from src.integrations.strava import StravaProvider
            provider = StravaProvider(client_id=client_id)
            ok, msg = provider.test_connection(translate=tr)
        except Exception as exc:
            ok, msg = False, tr("Błąd połączenia: {0}", tr(str(exc)))
        if ok:
            self.sig_strava_status.emit(tr("Status: Połączono jako {0}", msg), "#44ff44")
        else:
            self.sig_strava_status.emit(tr("Status: {0}", tr(msg)), "#ff5555")

    def _update_strava_status(self, text: str, color: str) -> None:
        self.btn_strava_connect.setEnabled(True)
        self.btn_strava_test.setEnabled(True)
        self.lbl_strava_status.setText(tr(text))
        self.lbl_strava_status.setStyleSheet(f"color: {color};")

    def _load_integration_settings(self) -> None:
        from src.export_paths import legacy_default_export_dir, load_default_export_dir

        export_dir = load_default_export_dir()
        if export_dir is None:
            export_dir = legacy_default_export_dir(base_dir=self.base_dir)
        self.edit_default_export_dir.setText(export_dir or "")
        self._load_app_preferences_into_form()

        def_layout_path = default_layout_path(self.base_dir)
        integrations: dict = {}
        if def_layout_path.exists():
            try:
                data = json.loads(def_layout_path.read_text(encoding="utf-8"))
                integrations = data.get("integrations", {})
            except Exception:
                pass

        auto_source = integrations.get("auto_activity_source", "none").lower()
        idx = self.cmb_auto_source.findData(auto_source)
        with QSignalBlocker(self.cmb_auto_source):
            self.cmb_auto_source.setCurrentIndex(idx if idx >= 0 else 0)

        strava_cid = integrations.get("strava_client_id", "")
        self.edit_strava_client_id.setText(strava_cid)

        from src.integrations import credential_store
        garmin_tokens = credential_store.get_garmin_tokens()
        if garmin_tokens:
            self.lbl_garmin_status.setText(tr("Status: Sesja zapisana"))
            self.lbl_garmin_status.setStyleSheet("color: #aaffaa;")

        strava_tokens = credential_store.get_strava_tokens()
        strava_sec = credential_store.get_strava_client_secret()
        if strava_sec:
            self.edit_strava_client_secret.setPlaceholderText(tr("(secret zapisany w bezpiecznym magazynie)"))
        if strava_tokens:
            athlete = strava_tokens.get("athlete", {})
            name = f"{athlete.get('firstname', '')} {athlete.get('lastname', '')}".strip() or tr("Połączono")
            self.lbl_strava_status.setText(tr('Status: Połączono jako {0}', f'{name}'))
            self.lbl_strava_status.setStyleSheet("color: #aaffaa;")

        self._on_auto_source_changed(self.cmb_auto_source.currentIndex(), notify=False)
        # Restore/refresh only the selected provider; NONE makes zero requests.
        if auto_source == "garmin" and garmin_tokens:
            QTimer.singleShot(0, self._restore_garmin_if_selected)

    def _browse_default_export_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, tr("Wybierz domyślny folder eksportu"), self.edit_default_export_dir.text().strip()
        )
        if path:
            self.edit_default_export_dir.setText(path)

    def _load_app_preferences_into_form(self) -> None:
        """Odtwórz zapisane ustawienia globalne bez emitowania sygnałów zmian."""
        from src.export_paths import (
            load_export_logging_enabled,
            load_amd_export_logging_enabled,
            load_project_load_logging_enabled,
            load_app_preferences,
            load_charts_skip_pauses,
            load_startup_preset,
        )

        prefs = load_app_preferences()
        self.chk_skip_pauses.blockSignals(True)
        self.chk_skip_pauses.setChecked(load_charts_skip_pauses(self.base_dir))
        self.chk_skip_pauses.blockSignals(False)
        self.chk_export_logging.blockSignals(True)
        self.chk_export_logging.setChecked(load_export_logging_enabled())
        self.chk_export_logging.blockSignals(False)
        self.chk_project_load_logging.blockSignals(True)
        self.chk_project_load_logging.setChecked(load_project_load_logging_enabled())
        self.chk_project_load_logging.blockSignals(False)
        self.edit_startup_preset.setText(load_startup_preset(self.base_dir))
        language = preferred_language(prefs.get("ui_language"))
        self.cmb_lang.setCurrentIndex(self.cmb_lang.findData(language))
        # Motyw: zapisana wartość (stare nazwy stylów Qt migrują do "Jasny"); bez ponownego stosowania - motyw
        # został zastosowany przy starcie aplikacji, a formularz tylko go odzwierciedla.
        from src.gui.qt.theme_manager import normalize_theme_name
        blocker = QSignalBlocker(self.cmb_theme)
        self.cmb_theme.setCurrentIndex(self.cmb_theme.findData(normalize_theme_name(prefs.get("ui_theme"))))
        del blocker
        self._load_auto_update_settings()

    def _on_theme_selected(self, index: int) -> None:
        """Natychmiastowa zmiana motywu (bez restartu). Dotyczy tylko GUI - nie renderera, HUD ani eksportu."""
        from src.gui.qt.theme_manager import ThemeManager
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.apply(self.cmb_theme.itemData(index))

    def _on_save_settings_clicked(self) -> None:
        """Zielony przycisk: jeden zapis wszystkich ustawień zakładki."""
        from src.export_paths import update_app_preferences
        from src.gui.qt.theme_manager import normalize_theme_name

        if not self._save_default_export_dir(show_message=False):
            return
        startup_preset = self.edit_startup_preset.text().strip()
        language = self.cmb_lang.currentData()
        try:
            update_app_preferences({
                "charts_skip_pauses": bool(self.chk_skip_pauses.isChecked()),
                "export_logging_enabled": bool(self.chk_export_logging.isChecked()),
                "amd_export_logging_enabled": bool(self.chk_export_logging.isChecked()),
                "project_load_logging_enabled": bool(self.chk_project_load_logging.isChecked()),
                "startup_preset": startup_preset,
                "ui_language": LANGUAGES[language],
                "ui_theme": normalize_theme_name(self.cmb_theme.currentData()),
                "map_tile_cache_max_gb": float(self.spin_map_cache_max_gb.value()),
                "auto_update_enabled": bool(self.chk_auto_update.isChecked()),
            })
        except OSError as exc:
            QMessageBox.warning(self, tr("Zapisz ustawienia"), tr('Nie można zapisać ustawień:\n{0}', f'{exc}'))
            return
        self.signals.sig_save_global_settings.emit()
        # Po zapisie layoutu (który zeruje _startup_preset w def_layout.json)
        # przekaż kontrolerowi zapisaną wartość startowego presetu.
        self.signals.sig_settings_changed.emit("startup_preset", startup_preset)
        from src.export_paths import startup_preset_conflict
        warning = startup_preset_conflict(startup_preset, default_layout_path(self.base_dir))
        if warning:
            QMessageBox.warning(self, tr("Zapisz ustawienia"), tr_text(warning))
        if language != active_language():
            QMessageBox.information(
                self, tr("Zapisz ustawienia"), tr("Uruchom ponownie SportCamHUD, aby zmienić język interfejsu.")
            )
        print(
            f"[Settings] Zapisano ustawienia: skip_pauses={self.chk_skip_pauses.isChecked()} "
            f"export_logging={self.chk_export_logging.isChecked()} "
            f"amd_export_logging={self.chk_export_logging.isChecked()} "
            f"project_load_logging={self.chk_project_load_logging.isChecked()} "
            f"startup_preset={startup_preset!r} "
            f"export_dir={self.edit_default_export_dir.text().strip()!r}",
            flush=True,
        )

    def _save_default_export_dir(self, show_message: bool = True) -> bool:
        from src.export_paths import (
            is_export_dir_usable,
            requires_deferred_validation,
            save_default_export_dir,
        )

        value = self.edit_default_export_dir.text().strip()
        deferred = bool(value and requires_deferred_validation(value))
        if value and not deferred and not is_export_dir_usable(value):
            QMessageBox.warning(
                self,
                tr("Domyślny folder eksportu"),
                tr("Folder nie istnieje albo nie można w nim zapisywać. Wybierz istniejący, zapisywalny folder."),
            )
            return False
        try:
            save_default_export_dir(value)
        except OSError as exc:
            QMessageBox.warning(self, tr("Domyślny folder eksportu"), tr('Nie można zapisać ustawienia:\n{0}', f'{exc}'))
            return False
        if show_message:
            message = tr("Zapisano ustawienie katalogu eksportu. Folder zostanie sprawdzony podczas eksportu.")
            if not deferred:
                message = tr("Zapisano ustawienie katalogu eksportu.")
            QMessageBox.information(self, tr("Domyślny folder eksportu"), message)
        return True

    def _clear_default_export_dir(self) -> None:
        """Czyści tylko pole formularza; trwały zapis po „Zapisz ustawienia”."""
        self.edit_default_export_dir.clear()

    def _restore_garmin_if_selected(self) -> None:
        if self.cmb_auto_source.currentData() == "garmin":
            self._on_garmin_test_clicked()

    def _browse_dir(self, target: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("Wybierz katalog"))
        if path:
            target.setText(path)

    def _browse_file(self, target: QLineEdit, _name: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Wybierz plik"), "", tr("Wszystkie (*)"),
        )
        if path:
            target.setText(path)

    def _refresh_cache_button_state(self) -> None:
        active = self._render_job_active or self._analysis_active
        self.btn_clear_cache.setEnabled(not active)
        if active:
            self.btn_clear_cache.setToolTip(
                tr("Cache można wyczyścić po zakończeniu aktywnego zadania.")
            )
        else:
            self.btn_clear_cache.setToolTip(
                tr("Usuń wygenerowany cache telemetryczny SportCamHUD.")
            )

    def _on_render_state(self, snapshot: object) -> None:
        state = str(getattr(snapshot, "state", "")).lower()
        active = state in {
            "running", "rendering", "preparing", "waiting_ready", "finalizing", "cancelling",
        }
        if active != self._render_job_active:
            self._render_job_active = active
            self._refresh_cache_button_state()

    def _on_progress(self, percent: int, text: str) -> None:
        status = str(text or "").lower()
        loading = any(token in status for token in ("analiza gpmf", "wczytywanie telemetrii"))
        if loading and int(percent) < 100:
            self._analysis_active = True
        elif "metadane gotowe" in status or int(percent) >= 100:
            self._analysis_active = False
        self._refresh_cache_button_state()

    def _clear_generated_cache(self) -> None:
        if self._render_job_active or self._analysis_active:
            return
        answer = QMessageBox.question(
            self,
            tr("Czyść cache"),
            tr("Czy wyczyścić cache SportCamHUD?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            from src.telemetry_cache_manager import clear_generated_cache
            result = clear_generated_cache()
            files = int(result.get("files_removed", 0))
            bytes_removed = int(result.get("bytes_removed", 0))
            megabytes = bytes_removed / (1024 * 1024)
            QMessageBox.information(
                self,
                tr("Czyść cache"),
                tr('Wyczyszczono cache.\nUsunięto: {0} plików\nZwolniono: {1} MB', f'{files}', f'{megabytes:.2f}'),
            )
            print(
                f"[TelemetryCache] cleared files={files} bytes={bytes_removed}",
                flush=True,
            )
        except Exception as exc:
            print(f"[TelemetryCache] Cleanup failed: {exc}", flush=True)
            QMessageBox.warning(
                self,
                tr("Czyść cache"),
                tr('Nie udało się wyczyścić cache:\n{0}', f'{exc}'),
            )

    def _on_global_font_restored(self, family_name: str) -> None:
        """Przywraca zaznaczenie fontu w cmb_font bez emitowania sig_settings_changed."""
        if not family_name:
            return
        # Blokuj sygnał currentTextChanged na czas programowej zmiany
        self.cmb_font.blockSignals(True)
        idx = self.cmb_font.findText(family_name)
        if idx >= 0:
            self.cmb_font.setCurrentIndex(idx)
        else:
            # Font nieznany systemowi — dodaj jako opcję (może być zainstalowany pod inną nazwą)
            self.cmb_font.insertItem(0, family_name)
            self.cmb_font.setCurrentIndex(0)
        self.cmb_font.blockSignals(False)

    def set_font(self, family_name: str) -> None:
        """Publiczna metoda ustawiająca font (np. wywoływana z MainWindow)."""
        self._on_global_font_restored(family_name)

    def _build_map_cache_section(self, vbox: QVBoxLayout) -> None:
        """Sekcja „Cache map” w ustawieniach."""
        self.map_cache_group = QGroupBox(tr("Cache map"))
        self.map_cache_group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        cache_form = QFormLayout(self.map_cache_group)
        cache_form.setSpacing(10)

        # 1. Lokalizacja cache map
        row_map_cache = QHBoxLayout()
        self.edit_map_cache_dir = QLineEdit()
        self.edit_map_cache_dir.setMinimumHeight(28)
        self.edit_map_cache_dir.setReadOnly(True)
        self.edit_map_cache_dir.setToolTip(tr("Ścieżka do katalogu przechowującego trwały cache kafelków mapy."))
        row_map_cache.addWidget(self.edit_map_cache_dir)

        self.btn_browse_map_cache = QPushButton(tr("Wybierz…"))
        self.btn_browse_map_cache.setMinimumHeight(28)
        self.btn_browse_map_cache.setToolTip(tr("Wybierz nowy folder na cache kafelków map."))
        self.btn_browse_map_cache.clicked.connect(self._browse_map_cache_dir)
        row_map_cache.addWidget(self.btn_browse_map_cache)
        cache_form.addRow(tr("Lokalizacja cache map:"), row_map_cache)

        # 2. Limit przestrzeni (domyślnie 5 GB)
        row_limit = QHBoxLayout()
        self.spin_map_cache_max_gb = QSpinBox()
        self.spin_map_cache_max_gb.setRange(1, 100)
        self.spin_map_cache_max_gb.setValue(5)
        self.spin_map_cache_max_gb.setSuffix(" GB")
        self.spin_map_cache_max_gb.setMinimumHeight(28)
        self.spin_map_cache_max_gb.setToolTip(tr("Maksymalny rozmiar dyskowy dla kafelków map (domyślnie 5 GB)."))
        self.spin_map_cache_max_gb.valueChanged.connect(self._on_map_cache_limit_changed)
        row_limit.addWidget(self.spin_map_cache_max_gb)
        row_limit.addStretch()
        cache_form.addRow(tr("Limit przestrzeni:"), row_limit)

        # 3. Aktualny rozmiar cache i liczba kafelków
        row_stats = QHBoxLayout()
        self.lbl_map_cache_stats = QLabel(tr("Obliczanie…"))
        self.lbl_map_cache_stats.setStyleSheet("font-weight: normal; color: #a0c0a0;")
        row_stats.addWidget(self.lbl_map_cache_stats)

        self.btn_refresh_map_cache = QPushButton(tr("Odśwież"))
        self.btn_refresh_map_cache.setMinimumHeight(26)
        self.btn_refresh_map_cache.clicked.connect(self._refresh_map_cache_stats)
        row_stats.addWidget(self.btn_refresh_map_cache)
        row_stats.addStretch()
        cache_form.addRow(tr("Aktualny rozmiar:"), row_stats)

        # 4. Zezwolenie na pobieranie kafelków z internetu (tryb online / offline)
        self.chk_map_online_tiles = QCheckBox(tr("Zezwalaj na pobieranie kafelków map z internetu"))
        self.chk_map_online_tiles.setChecked(True)
        self.chk_map_online_tiles.setToolTip(
            tr(
                "Gdy wyłączone, aplikacja korzysta wyłącznie z lokalnego cache kafelków i nie wysyła "
                "zapytań sieciowych do dostawców map (OSM, CARTO, Esri)."
            )
        )
        self.chk_map_online_tiles.toggled.connect(self._on_map_online_tiles_toggled)
        cache_form.addRow(self.chk_map_online_tiles)

        # 5. Przycisk „Wyczyść cache”
        row_actions = QHBoxLayout()
        self.btn_clear_map_cache = QPushButton(tr("Wyczyść cache"))
        self.btn_clear_map_cache.setMinimumHeight(28)
        self.btn_clear_map_cache.setToolTip(tr("Usuwa zapisane kafelki map z wybranej lokalizacji. Nie usuwa innych plików."))
        self.btn_clear_map_cache.setStyleSheet(
            "QPushButton { background-color: #5a2020; color: #ffcccc; font-weight: bold; border-radius: 4px; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #7a2828; }"
        )
        self.btn_clear_map_cache.clicked.connect(self._on_clear_map_cache_clicked)
        row_actions.addWidget(self.btn_clear_map_cache)
        row_actions.addStretch()
        cache_form.addRow("", row_actions)

        # Informacja licencyjna i prywatności
        info = QLabel(
            tr(
                "Przy włączonej mapie i pobieraniu online aplikacja przesyła do dostawcy "
                "(OpenStreetMap, CARTO, Esri World Imagery lub własny serwer) adres IP, User-Agent, "
                "współrzędne kafelków (z/x/y) oraz ewentualny klucz API. Domyślny styl Esri bez zapisanego "
                "klucza nie wysyła żądań. Wyłączenie opcji powyżej przełącza mapy w tryb wyłącznie z cache. "
                "Wyczyść cache usuwa także kafelki Esri."
            )
        )
        info.setStyleSheet("color: #888888; font-size: 11px; font-weight: normal;")
        info.setWordWrap(True)
        cache_form.addRow(info)

        vbox.addWidget(self.map_cache_group)

    def _is_map_busy(self) -> bool:
        """Sprawdź, czy trwa aktywne zadanie eksportu lub przygotowania mapy."""
        if getattr(self, "_render_job_active", False) or getattr(self, "_analysis_active", False):
            return True
        try:
            from src.project_preparation import ProjectMapPreparation
            if ProjectMapPreparation.instance().is_busy():
                return True
        except Exception:
            pass
        return False

    def _load_map_cache_settings(self) -> None:
        """Załaduj ustawienia cache map z preferencji."""
        try:
            from src.export_paths import (
                load_map_online_tiles_enabled,
                load_map_tile_cache_dir,
                load_map_tile_cache_max_gb,
            )
            c_dir = load_map_tile_cache_dir()
            self.edit_map_cache_dir.setText(str(c_dir))
            max_gb = int(load_map_tile_cache_max_gb())
            self.spin_map_cache_max_gb.setValue(max_gb)
            online_enabled = bool(load_map_online_tiles_enabled())
            blocker = QSignalBlocker(self.chk_map_online_tiles)
            self.chk_map_online_tiles.setChecked(online_enabled)
            del blocker
        except Exception:
            pass
        self._refresh_map_cache_stats()

    def _sync_map_online_tiles_checkbox(self, enabled: bool) -> None:
        """Keep the online map tiles checkbox aligned with persisted consent changes."""
        chk = getattr(self, "chk_map_online_tiles", None)
        if chk is None:
            return
        blocker = QSignalBlocker(chk)
        chk.setChecked(bool(enabled))
        del blocker

    def _on_map_online_tiles_toggled(self, checked: bool) -> None:
        """Persist and apply the user's online map tile network preference."""
        try:
            from src.export_paths import save_map_online_tiles_enabled
            from src.moving_map import set_map_network_allowed
            save_map_online_tiles_enabled(bool(checked))
            set_map_network_allowed(bool(checked))
            self.signals.sig_map_online_tiles_changed.emit(bool(checked))
        except Exception:
            pass

    def _refresh_map_cache_stats(self) -> None:
        """Odśwież wyświetlanie rozmiaru i liczby kafelków w GUI."""
        try:
            from src.moving_map import get_shared_tile_cache
            cache = get_shared_tile_cache()
            stats = cache.get_storage_stats()
            self.lbl_map_cache_stats.setText(tr('{0} ({1} kafelków)', f"{stats['size_str']}", f"{stats['tiles_count']}"))
        except Exception as exc:
            self.lbl_map_cache_stats.setText(tr('Błąd odczytu: {0}', f'{exc}'))

    def _on_map_cache_limit_changed(self, val: int) -> None:
        """Zmiana limitu rozmiaru cache."""
        try:
            from src.export_paths import save_map_tile_cache_max_gb
            save_map_tile_cache_max_gb(float(val))
            from src.moving_map import get_shared_tile_cache
            get_shared_tile_cache().prune_if_needed(int(val * (1024**3)))
            self._refresh_map_cache_stats()
        except Exception:
            pass

    def _browse_map_cache_dir(self) -> None:
        """Wybór nowego folderu dla cache map z opcją bezpiecznej migracji."""
        if self._is_map_busy():
            QMessageBox.warning(
                self,
                tr("Cache map"),
                tr("Nie można zmienić katalogu cache map w trakcie aktywnego pobierania lub renderowania."),
            )
            return

        current = self.edit_map_cache_dir.text().strip()
        new_dir = QFileDialog.getExistingDirectory(self, tr("Wybierz katalog cache map"), current)
        if not new_dir:
            return

        new_path = Path(new_dir).resolve()
        current_path = Path(current).resolve() if current else None
        if current_path and new_path == current_path:
            return

        from src.moving_map import get_shared_tile_cache
        cache = get_shared_tile_cache()
        stats = cache.get_storage_stats()

        if stats["tiles_count"] > 0:
            prompt_msg = (
                tr("Wybrano nowy katalog dla cache map:\n{0}\n\nCzy chcesz przenieść dotychczasowy cache ({1}, {2} kafelków)?\n\n• Wybierz 'Tak', aby skopiować dane do nowego katalogu.\n• Wybierz 'Nie', aby rozpocząć z pustym cache w nowej lokalizacji.\n• Wybierz 'Anuluj', aby zachować obecną lokalizację.", f'{new_path}', f"{stats['size_str']}", f"{stats['tiles_count']}")
            )
            ans = QMessageBox.question(
                self,
                tr("Przenoszenie cache map"),
                prompt_msg,
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes,
            )
            if ans == QMessageBox.Cancel:
                return
            if ans == QMessageBox.Yes:
                ok, err = cache.migrate_cache(new_path)
                if not ok:
                    QMessageBox.critical(self, tr("Błąd migracji cache"), tr('Nie udało się przenieść cache map:\n{0}', f'{err}'))
                    return

        cache.set_cache_dir(new_path)
        from src.export_paths import save_map_tile_cache_dir
        save_map_tile_cache_dir(new_path)
        self.edit_map_cache_dir.setText(str(new_path))
        self._refresh_map_cache_stats()
        QMessageBox.information(self, tr("Cache map"), tr('Katalog cache map został zmieniony na:\n{0}', f'{new_path}'))

    def _on_clear_map_cache_clicked(self) -> None:
        """Czyszczenie kafelków z bazy danych po potwierdzeniu."""
        if self._is_map_busy():
            QMessageBox.warning(
                self,
                tr("Wyczyść cache map"),
                tr("Nie można wyczyścić cache podczas aktywnego pobierania lub renderowania."),
            )
            return

        from src.moving_map import get_shared_tile_cache
        cache = get_shared_tile_cache()
        stats = cache.get_storage_stats()

        prompt_msg = (
            tr('Czy na pewno chcesz usunąć cache map ({0}, {1} kafelków)?\n\nOperacja usunie zapisane kafelki z bazy danych. Inne pliki w wybranym folderze oraz ustawienia pozostaną nienaruszone.', f"{stats['size_str']}", f"{stats['tiles_count']}")
        )
        ans = QMessageBox.question(
            self,
            tr("Wyczyść cache map"),
            prompt_msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return

        result = cache.clear()
        self._refresh_map_cache_stats()
        deleted = result.get('deleted_tiles', 0)
        QMessageBox.information(
            self,
            tr("Wyczyść cache map"),
            tr('Cache map został wyczyszczony (usunięto {0} kafelków).', f'{deleted}'),
        )

    def _build_updates_section(self, vbox: QVBoxLayout) -> None:
        """Sekcja „Aktualizacje” w ustawieniach (przed przyciskiem licencji)."""
        from src.auto_update import is_store_managed_updates
        from src.version import APP_VERSION

        self.updates_group = QGroupBox(tr("Aktualizacje"))
        self.updates_group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")
        upd_form = QFormLayout(self.updates_group)
        upd_form.setSpacing(10)

        self.lbl_app_version = QLabel(APP_VERSION)
        self.lbl_app_version.setStyleSheet("font-weight: normal;")
        upd_form.addRow(tr("Aktualna wersja programu:"), self.lbl_app_version)

        self.lbl_store_updates = QLabel(tr("Aktualizacje tej wersji są zarządzane przez Microsoft Store."))
        self.lbl_store_updates.setWordWrap(True)
        self.lbl_store_updates.setStyleSheet("font-weight: normal;")
        upd_form.addRow(self.lbl_store_updates)

        self.chk_auto_update = QCheckBox(tr("Automatycznie sprawdzaj aktualizacje"))
        self.chk_auto_update.setChecked(True)
        self.chk_auto_update.setToolTip(
            tr("Automatycznie sprawdza raz na 24 godziny w tle, czy dostępna jest nowa stabilna wersja SportCamHUD.")
        )
        self.chk_auto_update.toggled.connect(self._on_auto_update_toggled)
        upd_form.addRow(self.chk_auto_update)

        self.lbl_last_update_check = QLabel(tr("Nigdy"))
        self.lbl_last_update_check.setWordWrap(True)
        self.lbl_last_update_check.setStyleSheet("font-weight: normal;")
        upd_form.addRow(tr("Ostatnie sprawdzenie:"), self.lbl_last_update_check)

        row_upd_actions = QHBoxLayout()
        self.btn_check_updates = QPushButton(tr("Sprawdź aktualizacje"))
        self.btn_check_updates.setMinimumHeight(28)
        self.btn_check_updates.clicked.connect(self.sig_check_updates_requested.emit)
        row_upd_actions.addWidget(self.btn_check_updates)

        self.btn_install_update = QPushButton(tr("Aktualizuj"))
        self.btn_install_update.setMinimumHeight(28)
        self.btn_install_update.setStyleSheet(
            "QPushButton { background-color: #2563eb; color: #ffffff; font-weight: bold; "
            "border-radius: 4px; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
            "QPushButton:disabled { background-color: #6b7280; color: #e5e7eb; }"
        )
        self.btn_install_update.clicked.connect(self.sig_install_update_requested.emit)
        self.btn_install_update.hide()
        row_upd_actions.addWidget(self.btn_install_update)
        row_upd_actions.addStretch()
        upd_form.addRow("", row_upd_actions)

        store_managed = is_store_managed_updates()
        self.lbl_store_updates.setVisible(store_managed)
        if store_managed:
            upd_form.setRowVisible(self.chk_auto_update, False)
            upd_form.setRowVisible(self.lbl_last_update_check, False)
            upd_form.setRowVisible(row_upd_actions, False)

        self._available_update_version = ""
        vbox.addWidget(self.updates_group)

    def _load_auto_update_settings(self) -> None:
        from src.auto_update import format_last_check_local, load_auto_update_settings

        settings = load_auto_update_settings()
        blocker = QSignalBlocker(self.chk_auto_update)
        self.chk_auto_update.setChecked(bool(settings["enabled"]))
        del blocker

        self._refresh_last_update_check_label(settings)

    def _refresh_last_update_check_label(self, settings: dict | None = None) -> None:
        from src.auto_update import format_last_check_local, load_auto_update_settings

        if settings is None:
            settings = load_auto_update_settings()
        ts = format_last_check_local(settings.get("last_check_utc", ""))
        status = settings.get("last_status", "")
        err = settings.get("last_error", "")
        avail = self._available_update_version or settings.get("last_available_version", "")

        if not ts:
            self.lbl_last_update_check.setText(tr("Nigdy"))
            return

        if status == "update_available" and avail:
            self.lbl_last_update_check.setText(tr("{0} — dostępna nowa wersja: {1}", ts, avail))
        elif status == "up_to_date":
            self.lbl_last_update_check.setText(tr("{0} — zainstalowana jest najnowsza wersja", ts))
        elif status == "ignored_non_app":
            self.lbl_last_update_check.setText(tr("{0} — brak nowszej stabilnej wersji aplikacji", ts))
        elif status == "error":
            detail = tr_text(err) if err else tr("błąd połączenia")
            self.lbl_last_update_check.setText(f"{ts} — {detail}")
        else:
            self.lbl_last_update_check.setText(ts)

    def _on_auto_update_toggled(self, checked: bool) -> None:
        from src.auto_update import save_auto_update_enabled
        try:
            save_auto_update_enabled(bool(checked))
        except OSError:
            pass

    def set_update_checking(self, checking: bool) -> None:
        self.btn_check_updates.setEnabled(not checking)
        if checking:
            self.lbl_last_update_check.setText(tr("Sprawdzanie aktualizacji…"))

    def set_available_update(self, available_version: str, asset_size: int = 0) -> None:
        self._available_update_version = str(available_version or "")
        if self._available_update_version:
            self.btn_install_update.setText(tr("Aktualizuj do {0}", self._available_update_version))
            self.btn_install_update.show()
        else:
            self.btn_install_update.hide()
        self._refresh_last_update_check_label()

    def set_update_busy(self, busy: bool) -> None:
        self.btn_check_updates.setEnabled(not busy)
        self.btn_install_update.setEnabled(not busy)

    def showEvent(self, event) -> None:
        """Odśwież statystyki cache i informacji o aktualizacjach po przełączeniu na zakładkę Ustawień."""
        super().showEvent(event)
        self._refresh_map_cache_stats()
        self._refresh_last_update_check_label()
