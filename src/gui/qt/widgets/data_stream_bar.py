"""Panel dynamicznych przycisków wskaźników oraz dolny pasek presetów.

Przyciski wskaźników tworzone są WYŁĄCZNIE z listy DataStream przekazanej
przez kontroler i dzielone na dwie grupy:
- Górna grupa: Dane kamery (parametry kamery niezwiązane z GPS)
- Dolna grupa: Dane aktywności (mapa, GPS, czujniki sportowe)

Na samym dole panelu znajduje się kompaktowy pasek presetów z poziomym
przewijaniem, cienką pionową linią oddzielającą od kontrolek układu,
kwadratowymi kafelkami presetów (z przyciskiem „−” w prawym górnym rogu)
oraz przyciskiem „+” na końcu listy.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QRect, QSize, QPoint, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QScrollArea, QPushButton,
    QHBoxLayout, QLayout, QLayoutItem, QSizePolicy, QFrame, QToolButton,
)

from src.gui.qt.models import DataStream
from src.gui.qt.signals import get_signals
from src.gui.qt.i18n import tr


# ── FlowLayout ─────────────────────────────────────────────────────────────


class _LineBreak(QWidget):
    """Niewidoczny element wymuszający nowy wiersz w FlowLayout."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(0)

    def sizeHint(self) -> QSize:
        return QSize(9999, 0)


class FlowLayout(QLayout):
    """Układ przepływowy — elementy układają się od lewej do prawej,
    a gdy brakuje miejsca w poziomie, zawijają do nowego rzędu."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), False)

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            mins = item.minimumSize()
            size = size.expandedTo(mins)
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, True)

    def _do_layout(self, rect: QRect, apply: bool) -> int:
        """Układa elementy w przepływie. Zwraca całkowitą wysokość."""
        m = self.contentsMargins()
        left = rect.x() + m.left()
        top = rect.y() + m.top()
        right = rect.x() + rect.width() - m.right()
        spacing = self.spacing()
        if spacing < 0:
            spacing = 6

        x = left
        y = top
        row_height = 0
        total_height = 0

        for item in self._items:
            widget = item.widget()
            # Skip only widgets the code hid explicitly.  Tiles rebuilt while the bar is
            # visible are not "visible" yet (Qt shows layout children with a queued
            # call); skipping them left the last tile (Mapa) at Qt's default 640x480.
            if widget and widget.isHidden() and widget.testAttribute(Qt.WA_WState_ExplicitShowHide):
                continue
            hint = item.sizeHint()
            item_w = hint.width()
            item_h = hint.height()

            if x + item_w > right and x > left:
                x = left
                y += row_height + spacing
                total_height += row_height + spacing
                row_height = 0

            if apply:
                item.setGeometry(QRect(QPoint(x, y), QSize(item_w, item_h)))
            x += item_w + spacing
            row_height = max(row_height, item_h)

        total_height += row_height
        return total_height + m.top() + m.bottom()


# Kategorie → kolory przycisków
CATEGORY_STYLES: dict[str, str] = {
    "gps":    "#0078d4",
    "sensor": "#d44000",
    "camera": "#10893e",
    "other":  "#666666",
}

_CAMERA_STREAM_KEYS: frozenset[str] = frozenset({
    "time_display",
    "iso_text",
    "exposure_text",
    "temp_text",
    "lean_indicator",
    "accel_x_text",
    "accel_y_text",
    "accel_z_text",
    "accel_magnitude_text",
    "gyro_x_text",
    "gyro_y_text",
    "gyro_z_text",
    "gyro_magnitude_text",
    "fit_gopro_battery_text",
    "fit_camera_battery_text",
})

_PRESET_TILE_SIZE = 48


class PresetTileWidget(QWidget):
    """Kompaktowy kwadratowy kafelek presetu z osobnym przyciskiem „−” w rogu."""

    load_clicked = Signal(str)
    delete_clicked = Signal(str)

    def __init__(self, name: str, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preset_name = name
        self.preset_path = path
        self.setFixedSize(_PRESET_TILE_SIZE, _PRESET_TILE_SIZE)

        self.load_btn = QPushButton(self)
        self.load_btn.setGeometry(0, 0, _PRESET_TILE_SIZE, _PRESET_TILE_SIZE)
        self.load_btn.setCursor(Qt.PointingHandCursor)
        if Path(path).is_file():
            self.load_btn.setToolTip(
                tr("Profil HUD: {0}\nPlik: {1}\nKliknij, aby wczytać", name, path)
            )
        else:
            self.load_btn.setToolTip(
                tr(
                    "Profil HUD: {0}\nPlik (brak na dysku): {1}\nKliknij, aby sprawdzić lub usunąć wpis",
                    name, path,
                )
            )
        self.load_btn.clicked.connect(lambda _=False: self.load_clicked.emit(self.preset_path))

        self.delete_btn = QToolButton(self)
        self.delete_btn.setText("−")
        self.delete_btn.setFixedSize(14, 14)
        self.delete_btn.move(_PRESET_TILE_SIZE - 15, 1)
        self.delete_btn.setCursor(Qt.PointingHandCursor)
        self.delete_btn.setFocusPolicy(Qt.NoFocus)
        self.delete_btn.setToolTip(
            tr("Usuń „{0}” z listy profili (plik pozostaje na dysku)", name)
        )
        self.delete_btn.clicked.connect(lambda _=False: self.delete_clicked.emit(self.preset_path))
        self.delete_btn.raise_()

        btn_font = self.load_btn.font()
        btn_font.setPixelSize(9)
        btn_font.setBold(True)
        self.load_btn.setFont(btn_font)
        self._update_elided_label()

    def _update_elided_label(self) -> None:
        fm = self.load_btn.fontMetrics()
        # Skróć wizualnie długie nazwy, pełna nazwa jest w tooltipie.
        elided = fm.elidedText(self.preset_name, Qt.ElideRight, _PRESET_TILE_SIZE - 4)
        self.load_btn.setText(elided)

    def apply_theme(self, is_dark: bool) -> None:
        if is_dark:
            self.load_btn.setStyleSheet(
                "QPushButton {"
                "  background-color: #262a34; color: #e8eaf0;"
                "  border: 1px solid #3c4252; border-radius: 5px;"
                "  padding: 6px 3px 2px 3px; font-size: 9px; font-weight: bold;"
                "}"
                "QPushButton:hover {"
                "  background-color: #2d4a6e; border-color: #4da3ff;"
                "}"
                "QPushButton:pressed {"
                "  background-color: #1f222a;"
                "}"
            )
            self.delete_btn.setStyleSheet(
                "QToolButton {"
                "  background-color: #343946; color: #cfd5e3;"
                "  border: 1px solid #485064; border-radius: 3px;"
                "  padding: 0px; font-size: 10px; font-weight: bold;"
                "}"
                "QToolButton:hover {"
                "  background-color: #c93b3b; color: #ffffff; border-color: #ff6b6b;"
                "}"
                "QToolButton:pressed {"
                "  background-color: #9e2a2a; color: #ffffff;"
                "}"
            )
        else:
            self.load_btn.setStyleSheet(
                "QPushButton {"
                "  background-color: #ffffff; color: #1b1b1b;"
                "  border: 1px solid #b8b8b8; border-radius: 5px;"
                "  padding: 6px 3px 2px 3px; font-size: 9px; font-weight: bold;"
                "}"
                "QPushButton:hover {"
                "  background-color: #e8f1fb; border-color: #0067c0;"
                "}"
                "QPushButton:pressed {"
                "  background-color: #d4e4f7;"
                "}"
            )
            self.delete_btn.setStyleSheet(
                "QToolButton {"
                "  background-color: #ececec; color: #444444;"
                "  border: 1px solid #bdbdbd; border-radius: 3px;"
                "  padding: 0px; font-size: 10px; font-weight: bold;"
                "}"
                "QToolButton:hover {"
                "  background-color: #c62828; color: #ffffff; border-color: #c62828;"
                "}"
                "QToolButton:pressed {"
                "  background-color: #9b1c1c; color: #ffffff;"
                "}"
            )
        self._update_elided_label()


class DataStreamBar(QWidget):
    """Pasek dynamicznych przycisków strumieni danych oraz dolny pasek presetów."""

    def __init__(self) -> None:
        super().__init__()
        self.signals = get_signals()
        self._buttons: dict[str, QPushButton] = {}
        self._preset_tiles: list[PresetTileWidget] = []
        self._build_ui()
        self.signals.sig_presets_changed.connect(self.on_presets_changed)
        self._connect_theme_manager()
        self._apply_theme()
        self.refresh_presets()

    def _connect_theme_manager(self) -> None:
        try:
            from src.gui.qt.theme_manager import ThemeManager
            mgr = ThemeManager.instance()
            if mgr is not None:
                mgr.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    def _is_dark_theme(self) -> bool:
        try:
            from src.gui.qt.theme_manager import current_palette
            return bool(current_palette().is_dark)
        except Exception:
            return False

    def _on_theme_changed(self, _name: str) -> None:
        self._apply_theme()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 3)
        layout.setSpacing(3)

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # ── 1. Scrollowalny obszar na przyciski wskaźników (pierwszy QScrollArea) ──
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.button_widget = QWidget()
        bw_layout = QVBoxLayout(self.button_widget)
        bw_layout.setContentsMargins(5, 3, 5, 3)
        bw_layout.setSpacing(3)

        # Górna grupa: Dane kamery
        self.camera_group = QWidget()
        cam_layout = QVBoxLayout(self.camera_group)
        cam_layout.setContentsMargins(0, 0, 0, 0)
        cam_layout.setSpacing(2)
        self.camera_header = QLabel(tr("Dane kamery"))
        cam_layout.addWidget(self.camera_header)
        cam_flow_host = QWidget()
        self.camera_flow = FlowLayout(cam_flow_host)
        self.camera_flow.setSpacing(4)
        self.camera_flow.setContentsMargins(0, 0, 0, 0)
        cam_layout.addWidget(cam_flow_host)
        self.camera_group.setVisible(False)
        bw_layout.addWidget(self.camera_group)

        self.group_separator = QFrame()
        self.group_separator.setFrameShape(QFrame.HLine)
        self.group_separator.setFixedHeight(1)
        self.group_separator.setVisible(False)
        bw_layout.addWidget(self.group_separator)

        # Dolna grupa: Dane aktywności
        self.activity_group = QWidget()
        act_layout = QVBoxLayout(self.activity_group)
        act_layout.setContentsMargins(0, 0, 0, 0)
        act_layout.setSpacing(2)
        self.activity_header = QLabel(tr("Dane aktywności"))
        act_layout.addWidget(self.activity_header)
        act_flow_host = QWidget()
        self.activity_flow = FlowLayout(act_flow_host)
        self.activity_flow.setSpacing(4)
        self.activity_flow.setContentsMargins(0, 0, 0, 0)
        act_layout.addWidget(act_flow_host)
        self.activity_group.setVisible(False)
        bw_layout.addWidget(self.activity_group)

        bw_layout.addStretch(1)

        self.scroll.setWidget(self.button_widget)
        layout.addWidget(self.scroll, 1)

        # Placeholder (pokazywany gdy brak danych)
        self.placeholder = QLabel(
            tr(
                "Po wczytaniu danych w zakładce Wczytywanie\n"
                "pojawią się tutaj przyciski.\n"
                "Kliknij przycisk, aby dodać wskaźnik\n"
                "na podglądzie i edytować jego właściwości."
            )
        )
        self.placeholder.setStyleSheet("color: #888; font-style: italic; padding: 12px;")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        layout.addWidget(self.placeholder)

        # ── 2. Dolny pasek presetów ──────────────────────────────────────
        self.preset_bar = QWidget()
        self.preset_bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.preset_bar.setMinimumWidth(0)
        preset_bar_layout = QHBoxLayout(self.preset_bar)
        preset_bar_layout.setContentsMargins(0, 2, 0, 0)
        preset_bar_layout.setSpacing(6)

        # Lewa kolumna pozostałych kontrolek: Resetuj układ + opcjonalny Importuj…
        controls_col = QWidget()
        controls_col.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        controls_layout = QVBoxLayout(controls_col)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(3)

        self.reset_btn = QPushButton(tr("Resetuj układ"))
        self.reset_btn.setFixedHeight(22)
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.clicked.connect(lambda: self.signals.sig_reset_layout.emit())
        controls_layout.addWidget(self.reset_btn)

        self.save_profile_btn = QPushButton(tr("Zapisz profil..."))
        self.save_profile_btn.setFixedHeight(21)
        self.save_profile_btn.setCursor(Qt.PointingHandCursor)
        self.save_profile_btn.setToolTip(tr("Zapisz aktualny układ HUD do pliku profilu…"))
        self.save_profile_btn.clicked.connect(lambda: self.signals.sig_save_preset.emit())
        controls_layout.addWidget(self.save_profile_btn)

        preset_bar_layout.addWidget(controls_col, 0, Qt.AlignVCenter)

        # Cienka pionowa linia oddzielająca grupę presetów od pozostałych kontrolek
        self.preset_vline = QFrame()
        self.preset_vline.setFrameShape(QFrame.VLine)
        self.preset_vline.setFixedWidth(1)
        self.preset_vline.setFixedHeight(_PRESET_TILE_SIZE)
        preset_bar_layout.addWidget(self.preset_vline, 0, Qt.AlignVCenter)

        # Poziomo przewijany obszar z kwadratowymi presetami + przyciskiem +
        self.preset_scroll = QScrollArea()
        self.preset_scroll.setWidgetResizable(True)
        self.preset_scroll.setFrameShape(QFrame.NoFrame)
        self.preset_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.preset_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.preset_scroll.setMinimumWidth(0)
        self.preset_scroll.setFixedHeight(_PRESET_TILE_SIZE + 8)
        self.preset_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.preset_scroll.viewport().installEventFilter(self)

        self.preset_container = QWidget()
        self.preset_row_layout = QHBoxLayout(self.preset_container)
        self.preset_row_layout.setContentsMargins(0, 1, 0, 1)
        self.preset_row_layout.setSpacing(4)

        self.add_preset_btn = QPushButton("+")
        self.add_preset_btn.setFixedSize(_PRESET_TILE_SIZE, _PRESET_TILE_SIZE)
        self.add_preset_btn.setCursor(Qt.PointingHandCursor)
        self.add_preset_btn.setToolTip(tr("Dodaj istniejący profil HUD do listy…"))
        self.add_preset_btn.clicked.connect(lambda: self.signals.sig_add_profile.emit())

        self.preset_row_layout.addWidget(self.add_preset_btn)
        self.preset_row_layout.addStretch(1)

        self.preset_scroll.setWidget(self.preset_container)
        preset_bar_layout.addWidget(self.preset_scroll, 1)

        layout.addWidget(self.preset_bar, 0)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.preset_scroll.viewport() and event.type() == QEvent.Wheel:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta:
                sb = self.preset_scroll.horizontalScrollBar()
                sb.setValue(sb.value() - delta // 2)
                return True
        return super().eventFilter(watched, event)

    def _clear_theme_props(self, *widgets: QWidget) -> None:
        for w in widgets:
            w.setProperty("_tm_src", None)
            w.setProperty("_tm_out", None)

    def _apply_theme(self) -> None:
        is_dark = self._is_dark_theme()
        self._clear_theme_props(
            self.scroll, self.button_widget, self.camera_header, self.activity_header,
            self.group_separator, self.preset_bar, self.reset_btn, self.save_profile_btn,
            self.preset_vline, self.preset_scroll, self.preset_container, self.add_preset_btn,
        )

        if is_dark:
            self.scroll.setStyleSheet(
                "QScrollArea { border: 1px solid #343946; background: #1f222a; }"
            )
            self.button_widget.setStyleSheet("background: #1f222a;")
            header_css = "color: #aeb6c7; font-size: 10px; font-weight: bold; background: transparent;"
            self.group_separator.setStyleSheet("background-color: #343946; border: none;")
            self.preset_vline.setStyleSheet("background-color: #343946; border: none;")
            self.preset_scroll.setStyleSheet(
                "QScrollArea { border: none; background: transparent; }"
                "QScrollBar:horizontal { background: #1f222a; height: 6px; margin: 0; }"
                "QScrollBar::handle:horizontal { background: #3c4252; border-radius: 3px; min-width: 24px; }"
                "QScrollBar::handle:horizontal:hover { background: #646e87; }"
                "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; height: 0; }"
            )
            self.preset_container.setStyleSheet("background: transparent;")
            self.reset_btn.setStyleSheet(
                "QPushButton { background-color: #4a1818; color: #ff9b9b;"
                "  border: 1px solid #7a2828; border-radius: 3px; padding: 1px 8px;"
                "  font-size: 9px; font-weight: bold; }"
                "QPushButton:hover { background-color: #642222; }"
                "QPushButton:pressed { background-color: #381212; }"
            )
            self.save_profile_btn.setStyleSheet(
                "QPushButton { background-color: #1c2c40; color: #88bbff;"
                "  border: 1px solid #304b6e; border-radius: 3px; padding: 1px 8px;"
                "  font-size: 9px; font-weight: bold; }"
                "QPushButton:hover { background-color: #263c57; }"
                "QPushButton:pressed { background-color: #152130; }"
            )
            self.add_preset_btn.setStyleSheet(
                "QPushButton { background-color: #1b2f21; color: #6ee787;"
                "  border: 1px dashed #3b7a48; border-radius: 5px;"
                "  padding: 0px; font-size: 18px; font-weight: bold; }"
                "QPushButton:hover { background-color: #24402c; border-color: #51cf66; }"
                "QPushButton:pressed { background-color: #15241a; }"
            )
        else:
            self.scroll.setStyleSheet(
                "QScrollArea { border: 1px solid #c6c6c6; background: #f8f8f8; }"
            )
            self.button_widget.setStyleSheet("background: #f8f8f8;")
            header_css = "color: #454545; font-size: 10px; font-weight: bold; background: transparent;"
            self.group_separator.setStyleSheet("background-color: #d4d4d4; border: none;")
            self.preset_vline.setStyleSheet("background-color: #b8b8b8; border: none;")
            self.preset_scroll.setStyleSheet(
                "QScrollArea { border: none; background: transparent; }"
                "QScrollBar:horizontal { background: #e8e8e8; height: 6px; margin: 0; }"
                "QScrollBar::handle:horizontal { background: #b4b4b4; border-radius: 3px; min-width: 24px; }"
                "QScrollBar::handle:horizontal:hover { background: #8c8c8c; }"
                "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; height: 0; }"
            )
            self.preset_container.setStyleSheet("background: transparent;")
            self.reset_btn.setStyleSheet(
                "QPushButton { background-color: #fdecea; color: #a61b1b;"
                "  border: 1px solid #e0a5a0; border-radius: 3px; padding: 1px 8px;"
                "  font-size: 9px; font-weight: bold; }"
                "QPushButton:hover { background-color: #fadbd8; }"
                "QPushButton:pressed { background-color: #f4c2bd; }"
            )
            self.save_profile_btn.setStyleSheet(
                "QPushButton { background-color: #eef4fb; color: #0b5cad;"
                "  border: 1px solid #b4cce6; border-radius: 3px; padding: 1px 8px;"
                "  font-size: 9px; font-weight: bold; }"
                "QPushButton:hover { background-color: #dce9f8; }"
                "QPushButton:pressed { background-color: #c8ddf5; }"
            )
            self.add_preset_btn.setStyleSheet(
                "QPushButton { background-color: #f2faf2; color: #1b6e1b;"
                "  border: 1px dashed #3d8b3d; border-radius: 5px;"
                "  padding: 0px; font-size: 18px; font-weight: bold; }"
                "QPushButton:hover { background-color: #e2f4e2; border-color: #2e7d32; }"
                "QPushButton:pressed { background-color: #cde8cd; }"
            )

        self.camera_header.setStyleSheet(header_css)
        self.activity_header.setStyleSheet(header_css)
        for tile in self._preset_tiles:
            tile.apply_theme(is_dark)

    # ── Pasek presetów ────────────────────────────────────────────────────

    def refresh_presets(self) -> None:
        """Przebuduj listę profili HUD na podstawie trwałej konfiguracji."""
        from src.gui.qt._mixins.preset_mixin import load_saved_profile_entries
        self.on_presets_changed(load_saved_profile_entries())

    def on_presets_changed(self, presets: list[tuple[str, str]]) -> None:
        """Odśwież przyciski na pasku presetów na podstawie listy (nazwa, ścieżka)."""
        for tile in self._preset_tiles:
            self.preset_row_layout.removeWidget(tile)
            tile.hide()
            tile.setParent(None)
            tile.deleteLater()
        self._preset_tiles.clear()

        is_dark = self._is_dark_theme()
        # Wstaw kafelki przed add_preset_btn i końcowym stretch
        for name, path in presets:
            tile = PresetTileWidget(name, path, self.preset_container)
            tile.apply_theme(is_dark)
            tile.load_clicked.connect(self.signals.sig_preset_load_requested.emit)
            tile.delete_clicked.connect(self.signals.sig_preset_delete_requested.emit)
            insert_idx = max(0, self.preset_row_layout.indexOf(self.add_preset_btn))
            self.preset_row_layout.insertWidget(insert_idx, tile)
            self._preset_tiles.append(tile)

    # ── Przyciski wskaźników ──────────────────────────────────────────────

    @staticmethod
    def _classify_stream_group(stream: DataStream) -> str:
        group = getattr(stream, "group", "") or ""
        if group in ("camera", "activity"):
            return group
        if stream.key in _CAMERA_STREAM_KEYS:
            return "camera"
        return "activity"

    @staticmethod
    def _clean_display_name(name: str) -> str:
        s = str(name or "").strip()
        for suffix in (" (FIT)", "(FIT)", " (GPMF)", "(GPMF)", " (GPX)", "(GPX)"):
            s = s.replace(suffix, "")
        return s.strip()

    @staticmethod
    def _source_badge(source: str) -> str:
        src = str(source or "").strip().lower()
        if src == "camera":
            return tr("Kamera").upper()
        return src.upper() if src else "—"

    def on_streams_ready(self, streams: list[DataStream]) -> None:
        """Kontroler wysłał listę dostępnych strumieni — utwórz przyciski w grupach."""
        for btn in self._buttons.values():
            btn.hide()
            btn.setParent(None)
            btn.deleteLater()
        self._buttons.clear()

        for flow in (self.camera_flow, self.activity_flow):
            while flow.count():
                item = flow.takeAt(0)
                if item and item.widget():
                    w = item.widget()
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()

        if not streams:
            self.camera_group.setVisible(False)
            self.group_separator.setVisible(False)
            self.activity_group.setVisible(False)
            self.placeholder.setText(tr("Brak dostępnych danych telemetrycznych."))
            self.placeholder.setVisible(True)
            return

        self.placeholder.setVisible(False)

        def _make_button(stream: DataStream, flow: FlowLayout) -> None:
            clean_label = tr(self._clean_display_name(stream.display_name))
            src_badge = self._source_badge(stream.source)
            btn_text = f"{clean_label}\n{src_badge}"
            btn = QPushButton(btn_text)
            btn.setMinimumHeight(26)
            btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            if stream.key == "track_map":
                btn.setToolTip(
                    tr(
                        "Mapa GPS – kliknij by dodać na podgląd\nŹródło: {0}\nPróbek: {1}",
                        src_badge, f"{stream.sample_count}",
                    )
                )
            else:
                btn.setToolTip(
                    tr(
                        "Źródło: {0}\nKategoria: {1}\nPróbek: {2}\nZakres: {3} – {4} {5}",
                        src_badge, f"{tr(stream.category)}", f"{stream.sample_count}",
                        f"{stream.value_range[0]:.1f}", f"{stream.value_range[1]:.1f}",
                        f"{stream.unit}",
                    )
                )
            color = "#5a5a5a" if stream.key == "track_map" else CATEGORY_STYLES.get(stream.category, "#666666")
            btn.setStyleSheet(
                f"QPushButton {{"
                f"  background-color: {color}; color: white;"
                f"  border: none; border-radius: 3px; padding: 1px 5px;"
                f"  font-size: 9px; font-weight: bold;"
                f"}}"
                f"QPushButton:hover {{"
                f"  background-color: {self._lighten(color)};"
                f"}}"
                f"QPushButton:pressed {{"
                f"  background-color: {self._darken(color)};"
                f"}}"
            )
            key = stream.key
            btn.clicked.connect(
                lambda checked=False, k=key: self.signals.sig_stream_clicked.emit(k)
            )
            flow.addWidget(btn)
            self._buttons[stream.key] = btn

        camera_streams = [s for s in streams if self._classify_stream_group(s) == "camera"]
        activity_streams = [s for s in streams if self._classify_stream_group(s) == "activity"]

        for s in camera_streams:
            _make_button(s, self.camera_flow)
        for s in activity_streams:
            _make_button(s, self.activity_flow)

        has_cam = bool(camera_streams)
        has_act = bool(activity_streams)
        self.camera_group.setVisible(has_cam)
        self.activity_group.setVisible(has_act)
        self.group_separator.setVisible(has_cam and has_act)
        self.camera_flow.invalidate()
        self.activity_flow.invalidate()
        self.button_widget.updateGeometry()

    @staticmethod
    def _lighten(hex_color: str) -> str:
        """Rozjaśnij kolor hex o 30%."""
        hex_color = hex_color.lstrip("#")
        r = min(255, int(int(hex_color[:2], 16) * 1.3))
        g = min(255, int(int(hex_color[2:4], 16) * 1.3))
        b = min(255, int(int(hex_color[4:6], 16) * 1.3))
        return f"#{r:02x}{g:02x}{b:02x}"

    @staticmethod
    def _darken(hex_color: str) -> str:
        """Przyciemnij kolor hex o 20%."""
        hex_color = hex_color.lstrip("#")
        r = int(int(hex_color[:2], 16) * 0.8)
        g = int(int(hex_color[2:4], 16) * 0.8)
        b = int(int(hex_color[4:6], 16) * 0.8)
        return f"#{r:02x}{g:02x}{b:02x}"
