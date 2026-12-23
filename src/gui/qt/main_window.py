"""Główne okno aplikacji — QMainWindow z czterema zakładkami."""

from __future__ import annotations

import time

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QMainWindow, QTabWidget, QStatusBar, QLabel, QMessageBox,
    QSizePolicy, QToolBar, QWidget,
)

from src.gui.qt.signals import get_signals
from src.gui.qt.i18n import tr, tr_text
from src.gui.qt.tabs.load_tab import LoadTab
from src.gui.qt.tabs.project_tab import ProjectTab
from src.gui.qt.tabs.render_tab import RenderTab
from src.gui.qt.tabs.settings_tab import SettingsTab
from src.gui.qt.widgets.update_banner import UpdateBanner
from src.gui.qt.widgets.video_preview import VideoPreview
from src.render_progress import RenderProgressState, format_render_progress_status
from src.telemetry_file_validation import TelemetryValidationRequest


from src.version import APP_VERSION, APP_BUILD_COMMIT
import os

APP_TITLE = "SportCamHUD"
BUY_COFFEE_URL = "https://buycoffee.to/malcerz"
BUY_COFFEE_TEXT = "Postaw mi kawę"
_BUY_COFFEE_VARIANTS = (BUY_COFFEE_TEXT, "Postaw kawę", "Kawa")

def get_window_title() -> str:
    title = f"SportCamHUD v{APP_VERSION}"
    import sys
    abs_path = os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)
    if getattr(sys, "frozen", False) or "SportCamHUD-portable" in abs_path or "portable" in abs_path.lower():
        repo_name = "Portable"
    elif "SportCamHUD-main-new" in abs_path:
        repo_name = "main-new"
    else:
        repo_name = ""
    parts = [title]
    if repo_name:
        parts.append(repo_name)
    if APP_BUILD_COMMIT and APP_BUILD_COMMIT != "unknown":
        parts.append(APP_BUILD_COMMIT)
    return " — ".join(parts)




class MainWindow(QMainWindow):
    """Główne okno aplikacji z QTabWidget.

    Zakładki Projekt i Rendering WSPÓŁDZIELĄ jedną instancję VideoPreview
    (``self.preview``). Podgląd jest przenoszony (reparentowany) do aktywnej
    zakładki — backend wideo wiąże się z podglądem tylko raz, więc nie powstają
    konfliktujące instancje podczas przełączania zakładek.
    """

    sig_update_check_done = Signal(object)
    sig_update_download_progress = Signal(int, int, float, str)
    sig_update_download_done = Signal(object, object)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(get_window_title())
        from PySide6.QtWidgets import QApplication
        _qapp = QApplication.instance()
        if _qapp and not _qapp.windowIcon().isNull():
            self.setWindowIcon(_qapp.windowIcon())
        self.setMinimumSize(1160, 720)
        self.resize(1600, 1000)

        self.signals = get_signals()
        try:
            from src.moving_map import sync_map_network_from_preferences
            sync_map_network_from_preferences()
        except Exception:
            pass
        self._render_state_active = False
        self._render_generation_id = 0
        self._project_ready = False
        self._project_load_generation = 0

        # ── Współdzielony podgląd wideo (Projekt ↔ Rendering) ───────────
        self.preview = VideoPreview()

        # ── Centralny widget: QTabWidget ────────────────────────────────
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self._preview_fullscreen: bool = False
        self._fullscreen_saved_central = None

        # ── Nieinwazyjny pasek aktualizacji (nad zakładkami, nie zmienia centralWidget) ──
        self.update_banner = UpdateBanner()
        self._update_toolbar = QToolBar(tr("Aktualizacje"), self)
        self._update_toolbar.setMovable(False)
        self._update_toolbar.setFloatable(False)
        self._update_toolbar.setContextMenuPolicy(Qt.PreventContextMenu)
        self._update_toolbar.setStyleSheet("QToolBar { border: none; padding: 0px; margin: 0px; }")
        self._update_banner_action = self._update_toolbar.addWidget(self.update_banner)
        self._update_banner_action.setVisible(False)
        self._update_toolbar.hide()
        self.addToolBar(Qt.TopToolBarArea, self._update_toolbar)
        self._fullscreen_saved_update_toolbar_visible = False

        # ── Zakładki ────────────────────────────────────────────────────
        self._load_tab = LoadTab()
        self._project_tab = ProjectTab(preview=self.preview)
        self._render_tab = RenderTab(preview=self.preview)
        self._settings_tab = SettingsTab()

        self.tabs.addTab(self._load_tab, tr("Wczytywanie"))
        self.tabs.addTab(self._project_tab, tr("Projekt"))
        self.tabs.addTab(self._render_tab, tr("Rendering"))
        self.tabs.addTab(self._settings_tab, tr("Ustawienia"))

        # ── Status bar ──────────────────────────────────────────────────
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

        self.status_label = QLabel(tr("Gotowy"))
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(0)
        self.status_bar.addWidget(self.status_label, 1)

        self.map_status_label = QLabel("")
        self.status_bar.addPermanentWidget(self.map_status_label)
        self.esri_status_label = QLabel()
        self.esri_status_label.linkActivated.connect(lambda _: self._open_esri_settings())
        self.status_bar.addPermanentWidget(self.esri_status_label)
        self.signals.sig_open_map_integrations.connect(self._open_esri_settings)
        self._esri_status_timer = QTimer(self)
        self._esri_status_timer.timeout.connect(self._refresh_esri_status)
        self._esri_status_timer.start(1000)

        self.buy_coffee_label = QLabel()
        self.buy_coffee_label.setTextFormat(Qt.RichText)
        self.buy_coffee_label.setTextInteractionFlags(
            Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard
        )
        self.buy_coffee_label.setCursor(Qt.PointingHandCursor)
        self.buy_coffee_label.setToolTip(BUY_COFFEE_URL)
        self.buy_coffee_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.buy_coffee_label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.buy_coffee_label.setContentsMargins(8, 0, 4, 0)
        self.buy_coffee_label.linkActivated.connect(lambda _: self._open_buy_coffee())
        self._buy_coffee_current_text = ""
        self.status_bar.addPermanentWidget(self.buy_coffee_label)
        self._refresh_buy_coffee_label()

        # ── Podłącz sygnały kontrolera do UI ────────────────────────────
        self._connect_controller_signals()
        self._connect_preview_signals()

        # Umieść współdzielony podgląd w zakładce Projekt (startowa)
        self._move_preview_to(self._project_tab.preview_slot)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Po załadowaniu danych przełącz na zakładkę Projekt
        self.signals.sig_data_streams_ready.connect(self._on_data_streams_ready)
        self.signals.sig_project_load_state.connect(self._on_project_load_state)
        self.signals.sig_project_cleared.connect(self._on_project_cleared)
        self._update_main_tabs_state()
        self._init_auto_update()

    def _open_esri_settings(self):
        self.tabs.setCurrentWidget(self._settings_tab)
        self._settings_tab.focus_esri()

    def _open_buy_coffee(self) -> None:
        """Otwórz stronę wsparcia projektu w domyślnej przeglądarce systemowej."""
        QDesktopServices.openUrl(QUrl(BUY_COFFEE_URL))

    def _set_status_text(self, text: str) -> None:
        self.status_label.setText(tr_text(text))
        self._refresh_buy_coffee_label()

    def _refresh_buy_coffee_label(self) -> None:
        """Dobierz etykietę linku kawy tak, by w wąskim oknie zachować priorytet statusu i Esri."""
        from html import escape
        bar_width = self.status_bar.width()
        variants = tuple(tr(text) for text in _BUY_COFFEE_VARIANTS)
        chosen = variants[0]
        if bar_width > 0:
            fm = self.buy_coffee_label.fontMetrics()
            margins = self.buy_coffee_label.contentsMargins()
            extra_w = margins.left() + margins.right() + 48
            status_w = min(self.status_label.sizeHint().width(), 220)
            map_w = (
                self.map_status_label.sizeHint().width()
                if self.map_status_label.isVisibleTo(self.status_bar) and self.map_status_label.text()
                else 0
            )
            esri_w = (
                self.esri_status_label.sizeHint().width()
                if self.esri_status_label.isVisibleTo(self.status_bar) and self.esri_status_label.text()
                else 0
            )
            available = bar_width - (status_w + map_w + esri_w + extra_w)
            chosen = variants[-1]
            for candidate in variants:
                if fm.horizontalAdvance(candidate) <= available:
                    chosen = candidate
                    break
        if chosen != self._buy_coffee_current_text:
            self._buy_coffee_current_text = chosen
            self.buy_coffee_label.setText(f'<a href="{BUY_COFFEE_URL}">{escape(chosen)}</a>')

    def _refresh_esri_status(self):
        from src.integrations.esri import esri_client
        from src.map_providers import MapProviderRegistry
        from html import escape
        controller = getattr(self, "_controller", None)
        layout = getattr(controller, "layout", {})
        active = any(c.get("enabled", True) and
                     MapProviderRegistry.resolve_provider_id(c.get("map_style", "")) == "satellite"
                     for c in layout.get("indicators", {}).values() if isinstance(c, dict))
        self.esri_status_label.setVisible(active)
        if active:
            self.esri_status_label.setText(tr('Esri: {0} · <a href="settings">Ustawienia → Integracje</a>', f'{escape(tr_text(esri_client.status))}'))
        self._refresh_buy_coffee_label()

    def _update_main_tabs_state(self) -> None:
        controller = getattr(self, "_controller", None)
        ready = self._project_ready
        if controller is not None:
            # Older embedding controllers expose committed paths only. The
            # application controller explicitly distinguishes pending/ready.
            ready = bool(getattr(controller, "project_ready", bool(getattr(controller, "video_paths", []))))
            ready = ready and not getattr(controller, "_project_loading", False)
            # The HUD is part of loading: the Project tab opens when it is ready.
            ready = ready and not getattr(controller, "_hud_load_pending", False)
        self.tabs.setTabEnabled(self.tabs.indexOf(self._project_tab), ready)
        for tab in (self._load_tab, self._render_tab, self._settings_tab):
            self.tabs.setTabEnabled(self.tabs.indexOf(tab), True)
        if not ready and self.tabs.currentWidget() is self._project_tab:
            self.tabs.setCurrentWidget(self._load_tab)

    def switch_to_render_tab(self) -> None:
        """Switch active tab to Rendering if not already active (user Start Queue)."""
        if self.tabs.currentWidget() is not self._render_tab:
            self.tabs.setCurrentWidget(self._render_tab)

    def _is_queue_load_active(self) -> bool:
        controller = getattr(self, "_controller", None)
        if controller is not None and not getattr(controller, "_load_auto_switch_tab", True):
            return True
        render_tab = getattr(self, "_render_tab", None)
        if render_tab is not None:
            wait = getattr(render_tab, "_queue_wait", None)
            if isinstance(wait, dict) and wait.get("load"):
                return True
        return False

    def _on_project_load_state(self, payload: object) -> None:
        if not isinstance(payload, dict):
            return
        from src.project_load_log import load_span, record_milestone
        generation = int(payload.get("generation", 0))
        controller = getattr(self, "_controller", None)
        expected = getattr(controller, "_project_load_generation", generation)
        if generation != expected or generation < self._project_load_generation:
            return
        with load_span("Preview", f"gui.project_load_state.{payload.get('state', 'unknown')}", generation=generation):
            self._project_load_generation = generation
            self._project_ready = bool(payload.get("ready", False))
            auto_switch = bool(payload.get("auto_switch_tab", True)) and not self._is_queue_load_active()
            self._update_main_tabs_state()
            if payload.get("state") in ("cleared", "failed"):
                self.preview._prep_offscreen = False
            if payload.get("state") == "cleared":
                self._on_project_cleared()
            if payload.get("state") == "video_ready" and auto_switch:
                # Video size is known: the preview takes its final geometry while
                # telemetry is still loading (map tiles / HUD frame use that size).
                self._realize_preview_offscreen(request_frame=False)
            if payload.get("state") == "hud_preparing" and auto_switch:
                self._realize_preview_offscreen()
            if self._project_ready and payload.get("state") == "ready":
                self.preview._prep_offscreen = False
                if auto_switch:
                    self.tabs.setCurrentWidget(self._project_tab)
                record_milestone("ui_interactive", detail="Project tab active in GUI", generation=generation)

    def _on_project_cleared(self) -> None:
        self._project_ready = False
        self.preview.clear_editor_state()
        self._project_tab.property_editor.on_properties_ready("", [], {})
        self.tabs.setTabEnabled(self.tabs.indexOf(self._project_tab), False)
        self.tabs.setCurrentWidget(self._load_tab)

    def clear_project(self) -> None:
        controller = getattr(self, "_controller", None)
        if controller is not None and hasattr(controller, "clear_project"):
            controller.clear_project()
        self._on_project_cleared()
        self._update_main_tabs_state()

    def _on_data_streams_ready(self, _streams) -> None:
        self._update_main_tabs_state()
        if not self.tabs.isTabEnabled(self.tabs.indexOf(self._project_tab)):
            return
        # Never yank the user away from Rendering (or another tab) when a queue
        # job loads its project sources or while a render/queue is active.
        if self._is_queue_load_active() or self._render_state_active:
            return
        render_tab = getattr(self, "_render_tab", None)
        if render_tab is not None and (
            getattr(render_tab, "_rendering", False)
            or getattr(render_tab, "_active_queue_job_id", None) is not None
        ):
            return
        self.tabs.setCurrentWidget(self._project_tab)
        self.preview._notify_controller_preview_size()
        if hasattr(self, "_controller") and self._controller:
            if hasattr(self._controller, "refresh_preview_geometry_and_hud"):
                self._controller.refresh_preview_geometry_and_hud()

    def set_controller(self, controller: object) -> None:
        """Bind kontroler do współdzielonego podglądu (jeden raz).

        Wywoływane z application.py po utworzeniu MainWindow.
        """
        self._controller = controller
        setattr(controller, "ui", self)
        setattr(controller, "render_tab", self._render_tab)
        self.preview.set_controller(controller)
        self._project_tab.set_controller(controller)
        self._render_tab.set_controller(controller)
        if hasattr(controller, "list_presets"):
            self._project_tab.data_bar.on_presets_changed(controller.list_presets())
        else:
            self._project_tab.data_bar.refresh_presets()
        self._update_main_tabs_state()


    def check_mpv_availability(self) -> None:
        """Zgłoś błąd, gdy program nie wykryje bibliotek libmpv.

        Odczytuje wynik detekcji z backendu (playback_mixin._MPV_AVAILABLE) —
        nie modyfikuje backendu. Wywoływane z application.py po pokazaniu okna.
        """
        try:
            from src.gui.qt._mixins.playback_mixin import _MPV_AVAILABLE
        except Exception:
            _MPV_AVAILABLE = False
        if _MPV_AVAILABLE:
            return
        self.signals.sig_error.emit(
            tr("Nie wykryto bibliotek libmpv (mpv-2.dll / libmpv-2.dll).\n\n"
            "Sprzętowy podgląd GPU (MPV) będzie niedostępny — aplikacja "
            "użyje fallbacku QMediaPlayer.\n\n"
            "Rozwiązanie: pobierz mpv (np. pakiet mpv-dev) i umieść plik DLL "
            "libmpv w katalogu programu lub w PATH systemowym.")
        )

    def _connect_preview_signals(self) -> None:
        """Podłącz sygnały podglądu — dokładnie raz (współdzielona instancja)."""
        s = self.signals
        s.sig_preview_frame_ready.connect(self.preview.on_frame_ready)
        s.sig_bboxes_ready.connect(self.preview.set_bboxes)
        s.sig_video_duration_ready.connect(self.preview.on_duration_ready)
        s.sig_seek_position.connect(self.preview._on_seek_position)
        s.sig_toggle_fullscreen.connect(self.toggle_fullscreen_preview)

    def _move_preview_to(self, slot: QWidget) -> None:
        """Przenieś współdzielony podgląd do kontenera aktywnej zakładki."""
        if self.preview.parentWidget() is slot:
            # A non-preview tab explicitly hides the shared widget. Qt does
            # not undo that flag when its existing parent becomes visible.
            self.preview.show()
            return
        old = self.preview.parentWidget()
        if old is not None and old.layout() is not None:
            old.layout().removeWidget(self.preview)
        self.preview.setParent(slot)
        slot.layout().addWidget(self.preview)
        self.preview.show()

    def _realize_preview_offscreen(self, request_frame: bool = True) -> None:
        """Give the shared preview its Project-tab geometry without showing that tab.

        The first HUD frame is composed at the size the preview will have, so the
        Loading screen can stay visible until the HUD is complete.
        """
        try:
            page = self._project_tab
            stack = page.parentWidget()
            self._move_preview_to(page.preview_slot)
            if stack is not None:
                page.setGeometry(stack.rect())
            page._update_preview_width()
            for w in (page, page.preview_slot, self.preview):
                lay = w.layout()
                if lay is not None:
                    lay.activate()
                    lay.setGeometry(w.rect())
            self.preview.resize(page.preview_slot.size())
            if self.preview.layout() is not None:
                self.preview.layout().activate()
                self.preview.layout().setGeometry(self.preview.rect())
            stacked = getattr(self.preview, "stacked_widget", None)
            if stacked is not None and stacked.parentWidget() is not None:
                p_lay = stacked.parentWidget().layout()
                if p_lay is not None:
                    p_lay.activate()
                    p_lay.setGeometry(stacked.parentWidget().rect())
            self.preview._prep_offscreen = True
            self.preview._notify_controller_preview_size()
            controller = getattr(self, "_controller", None)
            if request_frame and controller is not None and hasattr(controller, "_hud_prep_request_frame"):
                controller._hud_prep_request_frame()
        except Exception as exc:
            print(f"[HUD LOAD] off-screen preview realisation failed: {exc!r}", flush=True)

    def _on_tab_changed(self, index: int) -> None:
        """Przy zmianie zakładki przenieś podgląd do zakładki z kontenerem."""
        current = self.tabs.widget(index)
        slot = getattr(current, "preview_slot", None)
        if slot is not None:
            self._move_preview_to(slot)
            self.preview._notify_controller_preview_size()
            if hasattr(self, "_controller") and self._controller:
                if self.preview.is_hud_preparing() and hasattr(self._controller, "_hud_prep_request_frame"):
                    # The HUD finishes preparing only on a frame rendered at
                    # the size of the now visible preview.
                    self._controller._hud_prep_request_frame()
                elif hasattr(self._controller, "refresh_preview_geometry_and_hud"):
                    self._controller.refresh_preview_geometry_and_hud()
        else:
            if hasattr(self, "preview") and self.preview:
                self.preview.hide()
                if hasattr(self.preview, "_hud_alive") and self.preview._hud_alive():
                    self.preview.hud_overlay.hide()


    def _connect_controller_signals(self) -> None:
        s = self.signals
        s.sig_progress.connect(self._on_progress)
        s.sig_render_state.connect(self._on_render_state)
        s.sig_error.connect(self._on_error)
        s.sig_video_info_ready.connect(self._on_video_info)
        s.sig_map_status.connect(self._on_map_status)
        s.sig_map_consent_requested.connect(self._on_map_consent_requested, Qt.QueuedConnection)
        s.sig_hud_preparation.connect(self._on_hud_preparation)
        s.sig_telemetry_validation_request.connect(self._on_telemetry_validation_request)
        s.sig_remote_activity_selection_request.connect(self._on_remote_activity_selection_request)

    def _on_hud_preparation(self, state: object) -> None:
        self.preview.set_preparing_state(state)
        if not isinstance(state, dict) or state.get("active") or state.get("cancelled"):
            return
        errors = [e for e in (state.get("errors") or []) if e.get("error")]
        if errors:
            self._set_status_text(tr("Błąd przygotowania HUD: ") + "; ".join(
                f"{e.get('indicator')} ({e.get('error')})" for e in errors))
        else:
            self._set_status_text(tr("HUD gotowy"))

    def _on_map_status(self, text: str) -> None:
        t0 = time.perf_counter()
        self.map_status_label.setText(tr_text(text))
        block_ms = (time.perf_counter() - t0) * 1000.0
        self._last_map_status_block_ms = block_ms
        self._refresh_buy_coffee_label()

    def _on_map_consent_requested(self, reason: str = "") -> None:
        """Ask once on the GUI thread before the first outbound map tile request."""
        ctrl = getattr(self, "controller", None)
        layout = getattr(ctrl, "layout", None) if ctrl is not None else None
        gps_track = (
            ctrl._project_map_gps_track()
            if ctrl is not None and hasattr(ctrl, "_project_map_gps_track")
            else None
        )
        from src.export_paths import load_map_online_tiles_choice
        if load_map_online_tiles_choice() is not None:
            return
        from src.gui.qt.map_consent import ensure_map_network_consent_for_layout
        allowed = ensure_map_network_consent_for_layout(self, layout, gps_track)
        if allowed and ctrl is not None and hasattr(ctrl, "_on_map_online_tiles_changed"):
            ctrl._on_map_online_tiles_changed(True)

    def _on_progress(self, percent: int, text: str) -> None:
        # During export the generation-tagged render state is canonical.
        # Legacy progress is still used by loading and other operations.
        if self._render_state_active:
            return
        # After reaching 100%, don't let stale lower-percent updates
        # (e.g. from the background map preload thread) overwrite completion state.
        if percent <= 0:
            self._progress_completed = False  # New operation starting
        if getattr(self, "_progress_completed", False) and percent < 100:
            return
        self._set_status_text(text)
        if percent >= 100:
            self._progress_completed = True

    def _on_render_state(self, snapshot: RenderProgressState) -> None:
        """Track render active state without duplicating render progress bar / text."""
        if not isinstance(snapshot, RenderProgressState):
            return
        if snapshot.generation_id < self._render_generation_id:
            return
        self._render_generation_id = snapshot.generation_id
        self._render_state_active = not (
            snapshot.completed or snapshot.cancelled or snapshot.failed
        )
        # ONE_RENDER_PROGRESS_BAR and ONE_RENDER_PROGRESS_TEXT:
        # The canonical render progress bar and text live exclusively in RenderTab.
        # Bottom status bar avoids duplicate render progress bar and status text.
        if snapshot.completed:
            self._set_status_text(tr("Gotowy"))
        elif snapshot.cancelled:
            self._set_status_text(tr("Anulowano"))
        elif snapshot.failed:
            self._set_status_text(tr("Błąd"))
        elif self.status_label.text():
            self._set_status_text("")
        if not self._render_state_active:
            QTimer.singleShot(250, self._try_resume_deferred_update)

    def _on_error(self, msg: str) -> None:
        if self._render_state_active:
            return
        msg = tr_text(msg)
        self._set_status_text(tr('Błąd: {0}', f'{msg}'))
        QMessageBox.critical(self, tr("Błąd"), msg)

    def _on_telemetry_validation_request(self, request: object) -> None:
        """Ask in the GUI thread whether a suspicious FIT/GPX may be forced."""
        if not isinstance(request, TelemetryValidationRequest):
            return
        result = request.result
        try:
            box = QMessageBox(self)
            box.setWindowTitle(tr('Weryfikacja pliku {0}', f'{result.file_type}'))
            box.setText(tr_text(result.message))
            if result.can_force_load:
                box.setIcon(QMessageBox.Warning)
                cancel = box.addButton(tr("Anuluj"), QMessageBox.RejectRole)
                override = box.addButton(tr("Wczytaj mimo to"), QMessageBox.AcceptRole)
                box.setDefaultButton(cancel)
                box.exec()
                request.accepted = box.clickedButton() is override
                request.user_override = request.accepted
            else:
                box.setIcon(QMessageBox.Critical)
                box.setStandardButtons(QMessageBox.Ok)
                box.exec()
                request.accepted = False
        finally:
            request.completed.set()

    def _on_remote_activity_selection_request(self, request: object) -> None:
        """Present candidate activity choices to the user when match is ambiguous."""
        from src.gui.qt.signals import RemoteActivitySelectionRequest
        if not isinstance(request, RemoteActivitySelectionRequest):
            return
        try:
            from PySide6.QtWidgets import (
                QDialog, QVBoxLayout, QLabel, QRadioButton, QButtonGroup, QDialogButtonBox,
            )
            dialog = QDialog(self)
            dialog.setWindowTitle(tr("Dopasowanie aktywności zdalnej"))
            vbox = QVBoxLayout(dialog)
            vbox.addWidget(QLabel(tr("<b>Znaleziono kilka pasujących aktywności:</b>")))

            group = QButtonGroup(dialog)
            for idx, (cand, score) in enumerate(request.candidates):
                rb = QRadioButton(cand.display_str(score), dialog)
                if idx == 0:
                    rb.setChecked(True)
                group.addButton(rb, idx)
                vbox.addWidget(rb)

            btn_box = QDialogButtonBox(dialog)
            btn_use = btn_box.addButton(tr("Użyj zaznaczonej"), QDialogButtonBox.AcceptRole)
            btn_skip = btn_box.addButton(tr("Pomiń"), QDialogButtonBox.RejectRole)
            btn_box.accepted.connect(dialog.accept)
            btn_box.rejected.connect(dialog.reject)
            vbox.addWidget(btn_box)

            ret = dialog.exec()
            if ret == QDialog.Accepted:
                sel_id = group.checkedId()
                if 0 <= sel_id < len(request.candidates):
                    request.selected_candidate = request.candidates[sel_id][0]
            else:
                request.selected_candidate = None
        finally:
            request.completed.set()

    def _on_video_info(self, info: str) -> None:
        self._set_status_text(tr('Wideo: {0}', f'{info}'))

    @property
    def _is_fullscreen_preview(self) -> bool:
        return self._preview_fullscreen

    def enter_fullscreen_preview(self) -> None:
        """Wejdź w tryb True Fullscreen — zachowuje tabs bez niszczenia przez Qt."""
        if getattr(self, "_preview_fullscreen", False):
            return

        self._was_maximized = self.isMaximized()
        self._saved_preview_slot = self.preview.parentWidget()

        # Bezpiecznie zdejmij centralny widget (tabs) przejmując ownership w Pythonie
        normal_central = self.takeCentralWidget()
        self._fullscreen_saved_central = normal_central
        if normal_central is not None:
            normal_central.hide()

        # Wyjmij preview ze slotu w zakładce
        if self._saved_preview_slot is not None and self._saved_preview_slot.layout() is not None:
            self._saved_preview_slot.layout().removeWidget(self.preview)

        self.status_bar.hide()
        self._fullscreen_saved_update_toolbar_visible = self._update_toolbar.isVisible()
        self._update_toolbar.hide()
        if self.menuBar() is not None:
            self.menuBar().hide()

        self.setCentralWidget(self.preview)
        self.preview.show()
        self.showFullScreen()
        self._preview_fullscreen = True

        self.preview._notify_controller_preview_size()
        if hasattr(self.preview, "hud_overlay") and self.preview.hud_overlay:
            self.preview.hud_overlay.sync_geometry()
        if self._controller and hasattr(self._controller, "refresh_preview_geometry_and_hud"):
            self._controller.refresh_preview_geometry_and_hud()
        if hasattr(self.preview, "print_preview_raster_diag"):
            self.preview.print_preview_raster_diag()

    def exit_fullscreen_preview(self) -> None:
        """Wyjdź z trybu True Fullscreen — bezpiecznie przywróć tabs i wstaw preview na miejsce."""
        if not getattr(self, "_preview_fullscreen", False):
            return

        # Zdejmij preview z central widgetu, by QMainWindow nie usunął go przy setCentralWidget
        preview = self.takeCentralWidget()

        # Przywróć oryginalny central widget (tabs)
        if getattr(self, "_fullscreen_saved_central", None) is not None:
            self.setCentralWidget(self._fullscreen_saved_central)
            self._fullscreen_saved_central.show()
            self._fullscreen_saved_central = None
        else:
            self.setCentralWidget(self.tabs)
            self.tabs.show()

        target_slot = getattr(self, "_saved_preview_slot", None) or self._project_tab.preview_slot
        self._move_preview_to(target_slot)

        if self.menuBar() is not None:
            self.menuBar().show()
        if getattr(self, "_fullscreen_saved_update_toolbar_visible", False):
            self._update_toolbar.show()
        self.status_bar.show()

        if getattr(self, "_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
        self._preview_fullscreen = False

        self.preview._notify_controller_preview_size()
        if hasattr(self.preview, "hud_overlay") and self.preview.hud_overlay:
            self.preview.hud_overlay.sync_geometry()
        if self._controller and hasattr(self._controller, "refresh_preview_geometry_and_hud"):
            self._controller.refresh_preview_geometry_and_hud()

    def toggle_fullscreen_preview(self) -> None:
        """Przełącz tryb True Fullscreen — cały ekran zajmuje tylko podgląd (wideo + HUD)."""
        if getattr(self, "_preview_fullscreen", False):
            self.exit_fullscreen_preview()
        else:
            self.enter_fullscreen_preview()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key_Escape:
            if getattr(self, "_preview_fullscreen", False):
                self.exit_fullscreen_preview()
                event.accept()
                return
        elif key == Qt.Key_Space:
            if hasattr(self, "preview") and hasattr(self.preview, "_toggle_playback"):
                self.preview._toggle_playback()
                event.accept()
                return
        elif key == Qt.Key_Left:
            self.signals.sig_frame_step.emit(-1)
            event.accept()
            return
        elif key == Qt.Key_Right:
            self.signals.sig_frame_step.emit(1)
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        """Zamykanie okna z kontrolowanym sprzątaniem renderera i procesów potomnych."""
        if not event.isAccepted():
            return
        from src.process_lifecycle import RenderProcessRegistry

        controller = getattr(self, "_controller", None)
        worker = getattr(controller, "render_worker_thread", None) if controller else None
        load_cancel = getattr(controller, "_load_cancel_event", None)
        if load_cancel is not None:
            load_cancel.set()
        render_active = worker is not None and worker.is_alive()
        export_queue = getattr(getattr(self, "_render_tab", None), "_export_queue", None)
        queue_was_running = bool(export_queue is not None and getattr(export_queue, "is_running", False))
        if export_queue is not None:
            # P10.57D3: no queue job may be dispatched while the window is closing.
            export_queue.pause()

        try:
            if render_active:
                print("[PROC] GUI close requested", flush=True)
                event.ignore()
                cleaned_up = False
                if hasattr(controller, "cancel_render_and_wait"):
                    cleaned_up = controller.cancel_render_and_wait(timeout=3.0)

                if not cleaned_up:
                    print("[PROC] GUI closeEvent: timeout waiting for render cleanup; force terminating registry...", flush=True)
                    RenderProcessRegistry.get_instance().terminate_all_render_children(timeout=1.5)
                    if not controller.cancel_render_and_wait(timeout=1.0):
                        print("[PROC] GUI close deferred: render worker still owns resources", flush=True)
                        return

                event.accept()
            else:
                event.accept()

            if not event.isAccepted():
                return

            # Close the licence window (and its helper process) with the application
            try:
                self._settings_tab.shutdown()
            except Exception:
                pass

            # Clean up any remaining registered children
            RenderProcessRegistry.get_instance().terminate_all_render_children(timeout=0.5)

            # Cancel any active map preparation and stop preview prefetch workers
            try:
                from src.moving_map import set_map_network_allowed
                set_map_network_allowed(False)
            except Exception:
                pass
            try:
                from src.project_preparation import ProjectMapPreparation
                preparation = ProjectMapPreparation.instance()
                preparation.cancel()
                preparation.wait(timeout=5.0)
                if preparation.is_busy():
                    event.ignore()
                    return
            except Exception:
                pass
            try:
                from src.gui.map_viewport_prefetch import preview_viewport_prefetch
                if not preview_viewport_prefetch.stop(timeout=0.5):
                    event.ignore()
                    return
            except Exception:
                pass

            self._render_tab._stop_export_preview("app_shutdown", wait=True)
            preview_worker = getattr(self._render_tab, "_preview_worker_thread", None)
            if preview_worker is not None and preview_worker.is_alive():
                print("[PROC] GUI close deferred: preview worker still owns resources", flush=True)
                event.ignore()
                return
            if controller is not None:
                try:
                    controller.shutdown_playback()
                except Exception as exc:
                    print(f"[PROC] GUI close deferred: {exc}", flush=True)
                    event.ignore()
                    return
                try:
                    controller.cleanup_temporary_resources()
                except Exception as exc:
                    print(f"[PROC] GUI cleanup_temporary_resources error: {exc}", flush=True)

            if export_queue is not None:
                # Stops the scheduler and cancels a post-export QP stage (the MP4 is complete;
                # the queue file marks the analysis as interrupted on the next start).
                export_queue.stop()
                export_queue.wait_qp_idle(3.0)

            super().closeEvent(event)
            print("[PROC] GUI closeEvent complete", flush=True)
        finally:
            if not event.isAccepted() and export_queue is not None and queue_was_running:
                # P10.57E: if close is deferred/cancelled, do not leave a running queue paused.
                export_queue.start()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.WindowActivate, QEvent.WindowDeactivate, QEvent.WindowStateChange):
            if self.isMinimized() and hasattr(self, "preview") and self.preview and hasattr(self.preview, "_hud_alive") and self.preview._hud_alive():
                self.preview.hud_overlay.hide()
            render_tab = getattr(self, "_render_tab", None)
            notify = getattr(render_tab, "notify_window_state_changed", None)
            if callable(notify):
                notify()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if hasattr(self, "preview") and self.preview and hasattr(self.preview, "_hud_alive") and self.preview._hud_alive():
            self.preview.hud_overlay.hide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_buy_coffee_label()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_buy_coffee_label()
        try:
            from src.moving_map import sync_map_network_from_preferences
            sync_map_network_from_preferences()
        except Exception:
            pass

    # ── AutoUpdate orchestration (P10.57A) ────────────────────────────────

    def _init_auto_update(self) -> None:
        from src.auto_update import AutoUpdateManager
        self._update_manager = AutoUpdateManager()
        self._deferred_update_path = None
        self._deferred_update_info = None
        self._deferred_poll_timer = QTimer(self)
        self._deferred_poll_timer.setInterval(2000)
        self._deferred_poll_timer.timeout.connect(self._try_resume_deferred_update)

        self.sig_update_check_done.connect(self._on_update_check_done)
        self.sig_update_download_progress.connect(self._on_update_download_progress)
        self.sig_update_download_done.connect(self._on_update_download_done)

        self.update_banner.sig_update_clicked.connect(self.start_update_flow)
        self.update_banner.sig_later_clicked.connect(self._on_update_banner_later)
        self.update_banner.sig_cancel_clicked.connect(self._on_update_cancel_clicked)
        self._settings_tab.sig_check_updates_requested.connect(self.check_updates_manual)
        self._settings_tab.sig_install_update_requested.connect(self.start_update_flow)

    def _show_update_banner_toolbar(self) -> None:
        self._update_banner_action.setVisible(True)
        self.update_banner.show()
        self._update_toolbar.show()

    def _hide_update_banner_toolbar(self) -> None:
        self.update_banner.hide()
        self._update_banner_action.setVisible(False)
        self._update_toolbar.hide()

    def _on_update_banner_later(self) -> None:
        self._hide_update_banner_toolbar()

    def start_startup_update_check(self) -> None:
        """Automatyczne sprawdzenie w tle (max raz na 24h), bez opóźniania startu GUI."""
        if os.environ.get("SPORTCAMHUD_DISABLE_AUTO_UPDATE") == "1":
            return
        from src.auto_update import is_store_managed_updates, should_auto_check
        if is_store_managed_updates():
            return
        if not should_auto_check():
            return
        self._update_manager.check_async(
            manual=False,
            on_done=lambda res: self.sig_update_check_done.emit(res),
        )

    def check_updates_manual(self) -> None:
        """Ręczne sprawdzenie aktualizacji z zakładki Ustawienia (pomija limit 24h)."""
        from src.auto_update import is_store_managed_updates
        if is_store_managed_updates():
            QMessageBox.information(
                self,
                tr("Aktualizacje"),
                tr("Aktualizacje SportCamHUD są zarządzane automatycznie przez Microsoft Store."),
            )
            return
        if self._update_manager.is_busy:
            return
        self._settings_tab.set_update_checking(True)
        started = self._update_manager.check_async(
            manual=True,
            on_done=lambda res: self.sig_update_check_done.emit(res),
        )
        if not started:
            self._settings_tab.set_update_checking(False)

    def _on_update_check_done(self, result: object) -> None:
        from src.auto_update import UpdateCheckResult
        if not isinstance(result, UpdateCheckResult):
            return
        self._settings_tab.set_update_checking(False)
        if result.status == "update_available" and result.update is not None:
            self._settings_tab.set_available_update(result.update.available_version, result.update.asset_size)
            self.update_banner.show_update_available(result.update)
            self._show_update_banner_toolbar()
        else:
            self._settings_tab.set_available_update("")
            if result.manual:
                if result.status == "error":
                    QMessageBox.information(
                        self,
                        tr("Aktualizacje"),
                        tr_text(result.error or "Nie udało się sprawdzić aktualizacji."),
                    )
                else:
                    QMessageBox.information(
                        self,
                        tr("Aktualizacje"),
                        tr("Zainstalowana jest najnowsza dostępna wersja SportCamHUD ({0}).", APP_VERSION),
                    )

    def _is_export_or_queue_active(self) -> bool:
        if getattr(self, "_render_state_active", False):
            return True
        controller = getattr(self, "_controller", None)
        if controller is not None:
            worker = getattr(controller, "render_worker_thread", None)
            if worker is not None and worker.is_alive():
                return True
        render_tab = getattr(self, "_render_tab", None)
        if render_tab is not None:
            if getattr(render_tab, "_render_job_active", False):
                return True
            q = getattr(render_tab, "_export_queue", None)
            if q is not None:
                try:
                    if q.is_running():
                        return True
                    if any(j.is_active() for j in q.get_jobs()):
                        return True
                except Exception:
                    pass
        return False

    def start_update_flow(self) -> None:
        from src.auto_update import is_store_managed_updates
        if is_store_managed_updates():
            return
        info = self._update_manager.latest_update
        if info is None:
            return
        if self._update_manager.is_busy:
            return

        # Jeśli pakiet został już pobrany i zweryfikowany, sprawdź tylko kolejkę/eksport i uruchom instalację.
        verified = self._update_manager.verified_installer_path
        if verified is not None and verified.is_file():
            self._proceed_with_verified_installer(verified, info)
            return

        self._settings_tab.set_update_busy(True)
        self.update_banner.show_downloading(0, info.asset_size, 0.0, "downloading")
        self._show_update_banner_toolbar()
        started = self._update_manager.download_async(
            info,
            on_progress=lambda dl, tot, spd, st: self.sig_update_download_progress.emit(dl, tot, spd, st),
            on_done=lambda path, exc: self.sig_update_download_done.emit(path, exc),
        )
        if not started:
            self._settings_tab.set_update_busy(False)

    def _on_update_cancel_clicked(self) -> None:
        self._update_manager.cancel_download()

    def _on_update_download_progress(self, downloaded: int, total: int, speed_bps: float, stage: str) -> None:
        self.update_banner.show_downloading(downloaded, total, speed_bps, stage)
        self._show_update_banner_toolbar()

    def _on_update_download_done(self, path: object, exc: object) -> None:
        from pathlib import Path
        from src.auto_update import UpdateCancelled

        self._settings_tab.set_update_busy(False)
        info = self._update_manager.latest_update
        if exc is not None:
            if isinstance(exc, UpdateCancelled):
                if info is not None:
                    self.update_banner.show_update_available(info)
                    self._show_update_banner_toolbar()
                else:
                    self._hide_update_banner_toolbar()
                return
            msg = tr_text(str(exc))
            self.update_banner.show_error(msg)
            self._show_update_banner_toolbar()
            QMessageBox.warning(self, tr("Aktualizacje"), msg)
            return

        if isinstance(path, Path) and path.is_file() and info is not None:
            self._proceed_with_verified_installer(path, info)

    def _proceed_with_verified_installer(self, installer_path: object, info: object) -> None:
        if self._is_export_or_queue_active():
            self._deferred_update_path = installer_path
            self._deferred_update_info = info
            self._update_manager.set_install_deferred(True)
            self.update_banner.show_deferred_for_export(info)
            self._show_update_banner_toolbar()
            if not self._deferred_poll_timer.isActive():
                self._deferred_poll_timer.start()
            return

        self._deferred_update_path = None
        self._deferred_update_info = None
        self._update_manager.set_install_deferred(False)
        self._deferred_poll_timer.stop()
        self._apply_verified_update(installer_path, info)

    def _try_resume_deferred_update(self) -> None:
        if self._deferred_update_path is None or self._deferred_update_info is None:
            self._deferred_poll_timer.stop()
            return
        if self._is_export_or_queue_active():
            return
        self._deferred_poll_timer.stop()
        path = self._deferred_update_path
        info = self._deferred_update_info
        self._deferred_update_path = None
        self._deferred_update_info = None
        self._update_manager.set_install_deferred(False)
        ans = QMessageBox.question(
            self,
            tr("Aktualizacje"),
            tr(
                "Eksport i kolejka zostały zakończone. Czy zainstalować teraz aktualizację SportCamHUD {0}?",
                info.available_version,
            ),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if ans == QMessageBox.Yes:
            self._apply_verified_update(path, info)
        else:
            self.update_banner.show_update_available(info)
            self._show_update_banner_toolbar()

    def _confirm_unsaved_project_changes_for_update(self) -> bool:
        """Zabezpiecz niezapisane zmiany projektu przed zamknięciem aplikacji do aktualizacji."""
        controller = getattr(self, "_controller", None)
        if controller is None:
            return True
        if getattr(controller, "project_ready", False) and hasattr(controller, "_save_session_layout"):
            try:
                controller._save_session_layout()
            except Exception:
                pass
        if not getattr(controller, "_layout_dirty", False):
            return True

        box = QMessageBox(self)
        box.setWindowTitle(tr("Niezapisane zmiany projektu"))
        box.setIcon(QMessageBox.Question)
        box.setText(
            tr(
                "Masz niezapisane zmiany układu HUD w bieżącym projekcie. "
                "Czy zapisać układ przed ponownym uruchomieniem w celu aktualizacji?"
            )
        )
        btn_save_def = box.addButton(tr("Zapisz jako domyślny i aktualizuj"), QMessageBox.AcceptRole)
        btn_save_preset = box.addButton(tr("Zapisz jako preset…"), QMessageBox.ActionRole)
        btn_skip = box.addButton(tr("Kontynuuj bez zapisywania"), QMessageBox.DestructiveRole)
        btn_cancel = box.addButton(tr("Anuluj"), QMessageBox.RejectRole)
        box.setDefaultButton(btn_save_def)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_cancel or clicked is None:
            return False
        if clicked is btn_save_def:
            if hasattr(controller, "_save_current_layout_to_default"):
                controller._save_current_layout_to_default()
            return True
        if clicked is btn_save_preset:
            if hasattr(controller, "_on_save_preset"):
                controller._on_save_preset()
            return not getattr(controller, "_layout_dirty", False)
        return clicked is btn_skip

    def _apply_verified_update(self, installer_path: object, info: object) -> None:
        from pathlib import Path
        from PySide6.QtWidgets import QApplication

        if self._is_export_or_queue_active():
            self._proceed_with_verified_installer(installer_path, info)
            return
        if not self._confirm_unsaved_project_changes_for_update():
            self.update_banner.show_update_available(info)
            self._show_update_banner_toolbar()
            return
        try:
            self._update_manager.launch_verified_installer(
                Path(installer_path),
                expected_version=info.available_version,
                expected_size=info.asset_size,
            )
        except Exception as exc:
            QMessageBox.critical(self, tr("Aktualizacje"), tr_text(str(exc)))
            return
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()
