"""Panel właściwości — QStackedWidget z dynamicznymi formularzami.



Dla każdego wskaźnika buduje formularz na podstawie schematu

dostarczonego przez kontroler.

"""



from __future__ import annotations



from typing import Any



from PySide6.QtCore import Qt, Signal

from PySide6.QtGui import QColor

from PySide6.QtWidgets import (

    QWidget, QVBoxLayout, QLabel, QCheckBox, QComboBox,

    QDoubleSpinBox, QSpinBox, QLineEdit,

    QFormLayout, QHBoxLayout, QPushButton, QColorDialog,

    QSizePolicy, QSpacerItem, QTabWidget, QFileDialog,

    QScrollArea,

)



from src.gui.qt.models import FieldSchema

from src.gui.qt.signals import get_signals

from src.gui.qt.widgets.icon_picker import IconPickerWidget
from src.gui.qt.i18n import tr, tr_text





def _valid_hex_color(text: str) -> QColor | None:

    text = (text or "").strip()

    # Same forms the renderer parses (helpers.parse_hex_color): #RGB, #RRGGBB.

    if not text.startswith("#") or len(text) not in (4, 7):

        return None

    color = QColor(text)

    return color if color.isValid() else None





class ColorSwatch(QLabel):

    """Kolorowy kwadrat pola koloru — kliknięcie otwiera wybór koloru."""



    clicked = Signal()



    def __init__(self, color_name: str) -> None:

        super().__init__()

        self.color_name = ""

        self.setFixedSize(24, 24)

        self.setCursor(Qt.PointingHandCursor)

        self.setToolTip(tr("Kliknij, aby wybrać kolor"))

        self.set_color(color_name)



    def set_color(self, color_name: str) -> None:

        self.color_name = color_name

        self.setStyleSheet(

            f"background-color: {color_name}; "

            f"border: 1px solid #555; border-radius: 2px;"

        )



    def mouseReleaseEvent(self, event) -> None:

        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):

            self.clicked.emit()

            event.accept()

            return

        super().mouseReleaseEvent(event)





class PropertyEditor(QWidget):

    """Panel właściwości dla wybranego wskaźnika.



    Używa QStackedWidget — każda kategoria/typ może mieć własną stronę.

    Obecnie używa jednej strony z dynamicznym formularzem.

    """



    def __init__(self) -> None:

        super().__init__()

        self.signals = get_signals()

        self._current_key: str = ""

        self._current_values: dict = {}

        self._suppress_emit: bool = False

        self._field_widgets: dict[str, QWidget] = {}

        self._field_rows: dict[str, QWidget] = {}

        self._field_labels: dict[str, QWidget] = {}

        self._build_ui()



    def _build_ui(self) -> None:

        layout = QVBoxLayout(self)

        layout.setContentsMargins(4, 4, 4, 4)



        # Nagłówek

        self.header = QLabel(tr("<b>Właściwości</b>"))

        self.header.setStyleSheet("font-size: 13px; padding-bottom: 4px;")

        layout.addWidget(self.header)



        self.key_label = QLabel("")

        self.key_label.setStyleSheet(

            "color: #888; font-size: 11px; padding-bottom: 4px;"

        )

        layout.addWidget(self.key_label)



        # Przycisk Usuń

        row = QHBoxLayout()

        row.setContentsMargins(0, 0, 0, 0)

        self.delete_btn = QPushButton(tr("Usuń"))

        self.delete_btn.setStyleSheet(

            "QPushButton {"

            "  background-color: #5a0000; color: #ff8888;"

            "  border: 1px solid #800000; border-radius: 3px;"

            "  padding: 2px 8px; font-size: 10px; font-weight: bold;"

            "}"

            "QPushButton:hover { background-color: #800000; }"

        )

        self.delete_btn.clicked.connect(self._on_delete_clicked)

        self.delete_btn.setVisible(False)

        row.addWidget(self.delete_btn)

        row.addStretch()

        layout.addLayout(row)



        # Kontener na formularz (wewnątrz QScrollArea)

        self.form_container = QWidget()

        self.scroll_area = QScrollArea()

        self.scroll_area.setWidgetResizable(True)

        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.scroll_area.setFrameShape(QScrollArea.NoFrame)

        self.scroll_area.setWidget(self.form_container)

        self.scroll_area.setVisible(False)

        layout.addWidget(self.scroll_area, 1)



        # Placeholder (pokazywany gdy nic nie wybrano)

        self.placeholder = QLabel(

            tr("Kliknij przycisk danych po lewej,\n"

            "aby wyświetlić właściwości.")

        )

        self.placeholder.setAlignment(Qt.AlignCenter)

        self.placeholder.setStyleSheet(

            "color: #888; padding: 20px; font-size: 12px;"

        )

        self.placeholder.setWordWrap(True)

        layout.addWidget(self.placeholder)



        # Synchronizacja telemetrii — tylko gdy nie wybrano wskaźnika

        from src.gui.qt.widgets.telemetry_sync_panel import TelemetrySyncPanel

        self.sync_panel = TelemetrySyncPanel()

        layout.addWidget(self.sync_panel)

        self._sync_stretch = QWidget()

        layout.addWidget(self._sync_stretch, 1)



    def show_sync_panel(self, focus_offset: bool = False) -> None:

        """Pokaż Synchronizację telemetrii (bez wskaźnika), opcjonalnie z fokusem."""

        if self._current_key:

            self.on_properties_ready("", [], {})

        if focus_offset:

            self.sync_panel.focus_offset()



    def _on_delete_clicked(self) -> None:

        self.signals.sig_delete_indicator.emit(self._current_key)



    def update_field_values(self, values: dict) -> None:

        """Aktualizuje wartości w istniejących widgetach bez przebudowywania UI."""

        self._current_values = values or {}

        from src.indicators.effects import is_effects_v2

        v2 = is_effects_v2(self._current_values)

        self._suppress_emit = True

        try:

            for name, w in self._field_widgets.items():

                val = values.get(name)

                if isinstance(w, QDoubleSpinBox):

                    if val is not None:

                        try:

                            vf = float(val)

                            if name in ("outline_opacity", "shadow_opacity", "outline_fade", "shadow_fade"):

                                if not v2 and vf <= 1.0:

                                    vf = round(vf * 100.0, 1)

                            w.setValue(vf)

                        except (ValueError, TypeError):

                            pass

                elif isinstance(w, QSpinBox):

                    if val is not None:

                        try:

                            w.setValue(int(val))

                        except (ValueError, TypeError):

                            pass

                elif isinstance(w, QCheckBox):

                    if val is not None:

                        w.setChecked(bool(val))

                elif isinstance(w, QComboBox):

                    if val is not None:

                        idx = w.findData(val)

                        if idx >= 0:

                            w.setCurrentIndex(idx)

                        else:

                            w.setCurrentText(str(val))

                    if name == "graphic" and "graphic_btn" in self._field_rows:

                        is_icon = (w.currentData() == "bike" or w.currentText() == "Ikona")

                        self._field_rows["graphic_btn"].setVisible(is_icon)

                        cpath = str(self._current_values.get("graphic_path") or "")

                        if cpath:

                            self._field_rows["graphic_btn"].setToolTip(tr('Grafika: {0}', f'{cpath}'))

                elif isinstance(w, QLineEdit):

                    w.setText(str(val) if val is not None else "")

                elif isinstance(w, IconPickerWidget):

                    w.set_value(str(val) if val is not None else "none")

            if hasattr(self, "_smoothing_spin") and self._smoothing_spin:

                self._smoothing_spin.setValue(int(values.get("smoothing", 0)))


            if "_resolved_source_label" in self._field_widgets:

                self._update_resolved_source_label(self._field_widgets["_resolved_source_label"], self._current_values)

            self._update_dynamic_visibility()

        finally:

            self._suppress_emit = False



    def on_properties_ready(

        self, stream_key: str, schema: list[FieldSchema], values: dict,

    ) -> None:

        """Kontroler wysłał schemat i wartości — zbuduj formularz lub zaktualizuj wartości."""

        if not stream_key:

            # Wyczyść panel

            self._current_key = ""

            self._current_values = {}

            self.key_label.setText("")

            self.delete_btn.setVisible(False)

            self.placeholder.setVisible(True)

            self.sync_panel.setVisible(True)

            self._sync_stretch.setVisible(True)

            self.scroll_area.setVisible(False)

            self.form_container.setVisible(False)

            if self.form_container.layout():

                self._clear_layout(self.form_container.layout())

            self._field_widgets.clear()

            self._field_rows.clear()

            self._field_labels.clear()

            return



        self._current_values = values or {}

        if self._current_key == stream_key and len(self._field_widgets) == len(schema):

            self.update_field_values(values)

            return



        self._current_key = stream_key

        self.key_label.setText(tr('Wskaźnik: {0}', f'{stream_key}'))

        self.delete_btn.setVisible(True)

        self.placeholder.setVisible(False)

        self.sync_panel.setVisible(False)

        self._sync_stretch.setVisible(False)



        self._suppress_emit = True

        try:

            self._field_widgets.clear()

            self._field_rows.clear()

            self._field_labels.clear()

            self._build_form(schema, values)

        finally:

            self._suppress_emit = False

        self.form_container.setVisible(True)

        self.scroll_area.setVisible(True)



    def _clear_layout(self, layout) -> None:

        """Rekurencyjnie usuwa wszystkie widgety i zagnieżdżone layouty.



        `QLayout.takeAt()` zwraca `None` dla `item.widget()` gdy dany

        element jest zagnieżdżonym layoutem (np. dodanym przez

        `addLayout()`), więc bez rekurencji widgety w takich layoutach

        (np. pola nagłówka w `hform`) nigdy nie były usuwane – zostawały

        jako osierocone dzieci `form_container` i renderowały się pod

        nowo budowanym formularzem (nakładające się/zniekształcone etykiety).



        Nie usuwa samego przekazanego `layout` – tylko jego zawartość.

        Zagnieżdżone layouty (np. `hform`) są usuwane rekurencyjnie, bo są

        tworzone od nowa przy każdym budowaniu formularza.

        """

        while layout.count():

            item = layout.takeAt(0)

            child_widget = item.widget()

            if child_widget is not None:

                child_widget.deleteLater()

                continue

            child_layout = item.layout()

            if child_layout is not None:

                self._clear_layout(child_layout)

                child_layout.deleteLater()



    def _build_form(self, schema: list[FieldSchema], values: dict) -> None:

        """Buduje interfejs z zakładkami: header + QTabWidget."""

        # Wyczyść zawartość starego kontenera i ponownie użyj tego samego layoutu

        existing = self.form_container.layout()

        if existing is not None:

            self._clear_layout(existing)

            outer = existing

        else:

            outer = QVBoxLayout(self.form_container)

        outer.setContentsMargins(4, 4, 4, 4)



        # ── Header – pola bez zakładki (tab == "") ────────────────────

        header_fields = [f for f in schema if f.tab == ""]

        if header_fields:

            hform = QFormLayout()

            hform.setSpacing(6)

            for field in header_fields:

                w = self._create_field_widget(field, values.get(field.name))

                if w:

                    hform.addRow(f"{tr(field.label)}:", w)

                    lbl = hform.labelForField(w)

                    if lbl is not None:

                        self._field_labels[field.name] = lbl

                        if getattr(field, "tooltip", None):

                            lbl.setToolTip(tr(field.tooltip))

                    if getattr(field, "tooltip", None) and hasattr(w, "setToolTip"):

                        w.setToolTip(tr(field.tooltip))

            outer.addLayout(hform)



        # ── Zakładki ──────────────────────────────────────────────────

        tab_order = ["Text", "Ikona", "Data", "Czas", "Korekta", "Od początku", "Śr. prędkość",

                     "Labels", "Ticks", "Gauge", "Compass", "Chart", "Segments",

                     "Colors", "Marker", "Range", "Path", "Shape", "Efekty", "Zaawansowane"]

        grouped: dict[str, list[FieldSchema]] = {t: [] for t in tab_order}

        for field in schema:

            if field.tab in grouped:

                grouped[field.tab].append(field)



        active_tabs = {t: f for t, f in grouped.items() if f}

        if active_tabs:

            tabs = QTabWidget()

            tabs.setStyleSheet(

                "QTabWidget::pane { border: 1px solid #333; }"

                "QTabBar::tab { padding: 3px 8px; font-size: 10px; }"

            )

            for tab_name in tab_order:

                if tab_name not in active_tabs:

                    continue

                page = QWidget()

                if tab_name == "Ikona":

                    page_layout = QVBoxLayout(page)

                    page_layout.setContentsMargins(6, 6, 6, 6)

                    page_layout.setSpacing(6)

                    for field in active_tabs[tab_name]:

                        w = self._create_field_widget(field, values.get(field.name))

                        if w:

                            page_layout.addWidget(w)

                    page_layout.addItem(QSpacerItem(0, 0, QSizePolicy.Minimum, QSizePolicy.Expanding))

                else:

                    flayout = QFormLayout(page)

                    flayout.setSpacing(8)

                    flayout.setContentsMargins(8, 8, 8, 8)

                    for field in active_tabs[tab_name]:

                        if field.section:

                            sec_lbl = QLabel(f"<b>{tr(field.section)}</b>")

                            sec_lbl.setStyleSheet(

                                "color: #79c0ff; font-size: 10px; font-weight: bold; "

                                "margin-top: 8px; margin-bottom: 2px; padding-bottom: 2px; "

                                "border-bottom: 1px solid #333;"

                            )

                            flayout.addRow(sec_lbl)

                        w = self._create_field_widget(

                            field, values.get(field.name))

                        if w:

                            flayout.addRow(f"{tr(field.label)}:", w)

                            lbl = flayout.labelForField(w)

                            if lbl is not None:

                                self._field_labels[field.name] = lbl

                                if getattr(field, "tooltip", None):

                                    lbl.setToolTip(tr(field.tooltip))

                            if getattr(field, "tooltip", None) and hasattr(w, "setToolTip"):

                                w.setToolTip(tr(field.tooltip))

                    if tab_name == "Korekta" and self._current_key == "time_display":
                        btn_reset_td = QPushButton(tr("Przywróć czas i datę nagrania"))
                        btn_reset_td.setToolTip(
                            tr("Zeruje korektę czasu i wyłącza ręczną datę (powrót do czasu i daty z nagrania).")
                        )
                        btn_reset_td.clicked.connect(self._reset_time_display_override)
                        self._field_widgets["_btn_reset_time_display"] = btn_reset_td
                        flayout.addRow(btn_reset_td)

                    flayout.addItem(QSpacerItem(

                        0, 0, QSizePolicy.Minimum, QSizePolicy.Expanding))

                tabs.addTab(page, tr(tab_name))

            outer.addWidget(tabs)



        # ── Wygładzanie (na samym końcu, pod zakładkami) ───────────

        smooth_row = QWidget()

        smooth_hbox = QHBoxLayout(smooth_row)

        smooth_hbox.setContentsMargins(0, 6, 0, 2)

        smooth_label = QLabel(tr("Wygładzanie:"))

        smooth_label.setStyleSheet("font-size: 10px; color: #aaa;")

        self._smoothing_spin = QSpinBox()

        self._smoothing_spin.setRange(0, 20)

        self._smoothing_spin.setValue(int(values.get("smoothing", 0)))

        self._smoothing_spin.setSuffix(tr(" okno"))

        self._smoothing_spin.setToolTip(

            tr("0 = brak wygładzania\n20 = maksymalne wygładzenie")

        )

        self._smoothing_spin.valueChanged.connect(

            lambda v: self._emit_change("smoothing", v)

        )

        smooth_hbox.addWidget(smooth_label)

        smooth_hbox.addWidget(self._smoothing_spin, 1)

        outer.addWidget(smooth_row)



        outer.addItem(QSpacerItem(

            0, 0, QSizePolicy.Minimum, QSizePolicy.Expanding))



        self._update_dynamic_visibility()



    def _update_resolved_source_label(self, label: QLabel, values: dict) -> None:

        res = str(values.get("_resolved_source") or "").strip().lower()

        configured = str(values.get("source") or "auto").strip().lower()

        is_fb = bool(values.get("_source_fallback", False)) or configured in ("auto", "none", "")

        if not res or res == "none":

            label.setText(tr("— niedostępne"))

            label.setStyleSheet("color: #ff6b6b; font-size: 11px;")

        elif is_fb:

            label.setText(tr('→ {0} (automatycznie)', f'{res.upper()}'))

            label.setStyleSheet("color: #4da6ff; font-size: 11px;")

        else:

            label.setText(f"→ {res.upper()}")

            label.setStyleSheet("color: #51cf66; font-size: 11px;")



    def _on_source_combo_changed(self, name: str, combo: QComboBox, label: QLabel) -> None:

        if self._suppress_emit:

            return

        val = combo.currentData() if combo.currentData() is not None else combo.currentText()

        self._emit_change(name, val)

        self._update_resolved_source_label(label, self._current_values)



    def _create_field_widget(

        self, field: FieldSchema, value: Any,

    ) -> QWidget | None:

        """Tworzy widget dla pojedynczego pola schematu.



        Gdy pola brakuje w konfiguracji (stary/niepełny projekt), używa

        kanonicznego ``field.default`` zamiast domyślnych wartości widgetów

        (0 / False / "" / pierwsza pozycja combo) — dzięki temu wartość

        pokazana w Właściwościach odpowiada temu, co używa renderer.

        """

        name = field.name

        # Kanoniczna wartość: model > default schematu

        if value is None:

            value = field.default



        res_widget = None

        if field.name == "icon" or field.field_type == "icon":

            picker = IconPickerWidget(current_value=value)

            picker.icon_changed.connect(

                lambda icon_name, n=name: self._emit_change(n, icon_name)

            )

            res_widget = picker



        elif field.field_type == "bool":

            cb = QCheckBox()

            cb.setChecked(bool(value))

            cb.toggled.connect(

                lambda checked, n=name: self._emit_change(n, checked)

            )

            res_widget = cb



        elif field.field_type == "choice":

            if name == "source":

                row = QWidget()

                hbox = QHBoxLayout(row)

                hbox.setContentsMargins(0, 0, 0, 0)

                hbox.setSpacing(6)

                cmb = QComboBox()

                if field.choices:

                    for c in field.choices:

                        if isinstance(c, (tuple, list)) and len(c) == 2:

                            val, label = c

                            cmb.addItem(tr(str(label)), val)

                        else:

                            cmb.addItem(tr(str(c)), c)

                curr_val = value if value is not None else field.default

                idx = cmb.findData(curr_val)

                if idx >= 0:

                    cmb.setCurrentIndex(idx)

                else:

                    cmb.setCurrentText(str(curr_val))

                resolved_label = QLabel()

                resolved_label.setStyleSheet("color: #888888; font-size: 11px;")

                self._update_resolved_source_label(resolved_label, self._current_values)

                cmb.currentIndexChanged.connect(

                    lambda _idx, n=name, c=cmb, rl=resolved_label: self._on_source_combo_changed(n, c, rl)

                )

                hbox.addWidget(cmb, 1)

                hbox.addWidget(resolved_label)

                self._field_widgets[name] = cmb

                self._field_rows[name] = row

                self._field_widgets["_resolved_source_label"] = resolved_label

                return row



            if name == "graphic":

                row = QWidget()

                hbox = QHBoxLayout(row)

                hbox.setContentsMargins(0, 0, 0, 0)

                hbox.setSpacing(4)



                cmb = QComboBox()

                if field.choices:

                    for c in field.choices:

                        if isinstance(c, (tuple, list)) and len(c) == 2:

                            val, label = c

                            cmb.addItem(tr(str(label)), val)

                        else:

                            cmb.addItem(tr(str(c)), c)

                curr_val = value if value is not None else field.default

                idx = cmb.findData(curr_val)

                if idx >= 0:

                    cmb.setCurrentIndex(idx)

                else:

                    cmb.setCurrentText(str(curr_val))



                btn_file = QPushButton(tr("Plik…"))

                btn_file.setToolTip(tr("Wskaż plik graficzny (.png, .webp, .jpg itp.)"))

                custom_path = str(self._current_values.get("graphic_path") or "")

                if custom_path:

                    btn_file.setToolTip(tr('Grafika: {0}', f'{custom_path}'))



                is_icon = (cmb.currentData() == "bike" or cmb.currentText() == "Ikona")

                btn_file.setVisible(is_icon)

                self._field_rows["graphic_btn"] = btn_file

                self._last_graphic_val = cmb.currentData() if cmb.currentData() is not None else cmb.currentText()



                def _pick_graphic_file():

                    from pathlib import Path

                    initial_dir = ""

                    curr_path = self._current_values.get("graphic_path")

                    if curr_path and Path(curr_path).parent.exists():

                        initial_dir = str(Path(curr_path).parent)

                    path, _ = QFileDialog.getOpenFileName(

                        self,

                        tr("Wybierz plik graficzny dla wskaźnika Lean"),

                        initial_dir,

                        tr("Pliki graficzne (*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tiff);;Wszystkie pliki (*.*)")

                    )

                    if path:

                        self._current_values["graphic_path"] = path

                        self._current_values["graphic"] = "bike"

                        btn_file.setToolTip(tr('Grafika: {0}', f'{path}'))

                        self._emit_change("graphic_path", path)

                        self._emit_change("graphic", "bike")

                        self._last_graphic_val = "bike"



                btn_file.clicked.connect(_pick_graphic_file)



                def _on_graphic_choice_changed(new_idx):

                    if self._suppress_emit:

                        return

                    new_val = cmb.itemData(new_idx) if cmb.itemData(new_idx) is not None else cmb.currentText()

                    if new_val == "bike":

                        btn_file.setVisible(True)

                        from pathlib import Path

                        initial_dir = ""

                        curr_path = self._current_values.get("graphic_path")

                        if curr_path and Path(curr_path).parent.exists():

                            initial_dir = str(Path(curr_path).parent)

                        path, _ = QFileDialog.getOpenFileName(

                            self,

                            tr("Wybierz plik graficzny dla wskaźnika Lean"),

                            initial_dir,

                            tr("Pliki graficzne (*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tiff);;Wszystkie pliki (*.*)")

                        )

                        if path:

                            self._current_values["graphic_path"] = path

                            self._current_values["graphic"] = "bike"

                            btn_file.setToolTip(tr('Grafika: {0}', f'{path}'))

                            self._emit_change("graphic_path", path)

                            self._emit_change("graphic", "bike")

                            self._last_graphic_val = "bike"

                        else:

                            # Anulowanie wyboru pliku nie może zmieniać bieżącej konfiguracji.

                            prev = getattr(self, "_last_graphic_val", "bike")

                            suppressed, self._suppress_emit = self._suppress_emit, True

                            try:

                                revert_idx = cmb.findData(prev)

                                if revert_idx >= 0:

                                    cmb.setCurrentIndex(revert_idx)

                                btn_file.setVisible(prev == "bike")

                            finally:

                                self._suppress_emit = suppressed

                    else:

                        btn_file.setVisible(False)

                        self._last_graphic_val = new_val

                        self._emit_change("graphic", new_val)



                cmb.currentIndexChanged.connect(_on_graphic_choice_changed)



                hbox.addWidget(cmb, 1)

                hbox.addWidget(btn_file)

                self._field_widgets[name] = cmb

                self._field_rows[name] = row

                return row



            cmb = QComboBox()

            if field.choices:

                for c in field.choices:

                    if isinstance(c, (tuple, list)) and len(c) == 2:

                        val, label = c

                        cmb.addItem(tr(str(label)), val)

                    else:

                        cmb.addItem(tr(str(c)), c)

            if value is not None:

                idx = cmb.findData(value)

                if idx >= 0:

                    cmb.setCurrentIndex(idx)

                else:

                    cmb.setCurrentText(str(value))

            cmb.currentIndexChanged.connect(

                lambda idx, n=name, c=cmb: self._emit_change(n, c.itemData(idx) if c.itemData(idx) is not None else c.currentText())

            )

            if name == "axis" and self._current_key == "lean_indicator":
                row = QWidget()
                vbox_ax = QVBoxLayout(row)
                vbox_ax.setContentsMargins(0, 0, 0, 0)
                vbox_ax.setSpacing(3)
                vbox_ax.addWidget(cmb)
                lean_status = QLabel("")
                lean_status.setWordWrap(True)
                lean_status.setStyleSheet("color: #ff6b6b; font-size: 11px;")
                msg = tr_text(str(self._current_values.get("_lean_status_msg") or "").strip())
                lean_status.setText(msg)
                lean_status.setVisible(bool(msg))
                vbox_ax.addWidget(lean_status)
                self._field_widgets[name] = cmb
                self._field_rows[name] = row
                self._field_widgets["_lean_status_label"] = lean_status
                return row

            res_widget = cmb



        elif field.field_type == "int":

            spin = QSpinBox()

            if field.min_val is not None and field.max_val is not None:

                spin.setRange(int(field.min_val), int(field.max_val))

            else:

                spin.setRange(-9999, 99999)

            if value is not None:

                try:

                    spin.setValue(int(value))

                except (ValueError, TypeError):

                    spin.setValue(0)

            spin.valueChanged.connect(

                lambda v, n=name: self._emit_change(n, v)

            )

            res_widget = spin



        elif field.field_type == "float":

            spin = QDoubleSpinBox()

            if field.min_val is not None and field.max_val is not None:

                spin.setRange(float(field.min_val), float(field.max_val))

            else:

                spin.setRange(-9999.0, 99999.0)

            spin.setSingleStep(field.step or 0.001)

            if field.step is not None:

                if field.step >= 1.0:

                    spin.setDecimals(1 if (field.tab == "Efekty" or "[%]" in field.label) else 2)

                elif field.step >= 0.1:

                    spin.setDecimals(1)

                elif field.step >= 0.01:

                    spin.setDecimals(2)

                else:

                    spin.setDecimals(4)

            else:

                spin.setDecimals(4)



            if "[%]" in field.label or (field.tab == "Efekty" and ("krycie" in field.label or "zanikanie" in field.label or "zasięg" in field.label or "odsunięcie" in field.label or "długość" in field.label)):

                spin.setSuffix(" %")

            elif "[stopnie]" in field.label:

                spin.setSuffix("°")



            if value is not None:

                try:

                    val_float = float(value)

                    if field.tab == "Efekty" and ("krycie" in field.label or "zanikanie" in field.label):

                        from src.indicators.effects import is_effects_v2

                        if not is_effects_v2(getattr(self, "_current_values", {})) and val_float <= 1.0:

                            val_float = round(val_float * 100.0, 1)

                    spin.setValue(val_float)

                except (ValueError, TypeError):

                    spin.setValue(0.0)

            spin.valueChanged.connect(

                lambda v, n=name: self._emit_change(n, v)

            )

            res_widget = spin



        elif field.field_type == "text":

            if name == "manual_date":
                row = QWidget()
                vbox_d = QVBoxLayout(row)
                vbox_d.setContentsMargins(0, 0, 0, 0)
                vbox_d.setSpacing(2)

                edit = QLineEdit(str(value) if value is not None else "")
                edit.setPlaceholderText(tr(field.placeholder or "RRRR/MM/DD"))
                edit.setMaxLength(10)

                status_lbl = QLabel("")
                status_lbl.setWordWrap(True)
                status_lbl.setStyleSheet("color: #ff6b6b; font-size: 11px;")
                status_lbl.setVisible(False)

                vbox_d.addWidget(edit)
                vbox_d.addWidget(status_lbl)

                self._manual_date_status_label = status_lbl
                edit.textChanged.connect(
                    lambda txt_v, e=edit, lbl=status_lbl: self._on_manual_date_text_changed(txt_v, e, lbl)
                )
                self._validate_manual_date_ui(edit.text(), edit, status_lbl)

                self._field_widgets[name] = edit
                self._field_rows[name] = row
                return row

            edit = QLineEdit(str(value) if value is not None else "")

            if field.placeholder:

                edit.setPlaceholderText(tr(field.placeholder))

            edit.textChanged.connect(

                lambda txt, n=name: self._emit_change(n, txt)

            )

            res_widget = edit



        elif field.field_type == "font":

            row = QWidget()

            hbox = QHBoxLayout(row)

            hbox.setContentsMargins(0, 0, 0, 0)

            hbox.setSpacing(4)

            edit = QLineEdit(str(value) if value else "")

            edit.setPlaceholderText(tr("Domyślny"))

            edit.setToolTip(tr("Wpisz nazwę rodziny fontu (np. Digital-7, Comic Sans) lub wskaż plik"))

            try:

                from PySide6.QtGui import QFontDatabase

                from PySide6.QtWidgets import QCompleter

                families = QFontDatabase.families()

                if families:

                    completer = QCompleter(families, edit)

                    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

                    edit.setCompleter(completer)

            except Exception:

                pass

            edit.textChanged.connect(

                lambda txt, n=name: self._emit_change(n, txt.strip() if txt else "")

            )

            btn_font = QPushButton(tr("Font…"))

            btn_font.setToolTip(tr("Wybierz zainstalowaną czcionkę systemową"))

            btn_font.clicked.connect(

                lambda checked=False, e=edit: self._pick_font_dialog(e)

            )

            btn_file = QPushButton(tr("Plik…"))

            btn_file.setToolTip(tr("Wskaż plik czcionki (.ttf, .otf, .ttc)"))

            btn_file.clicked.connect(

                lambda checked=False, e=edit: self._pick_font_file(e)

            )

            hbox.addWidget(edit, 1)

            hbox.addWidget(btn_font)

            hbox.addWidget(btn_file)

            self._field_widgets[name] = edit

            self._field_rows[name] = row

            return row



        elif field.field_type == "color":

            row = QWidget()

            hbox = QHBoxLayout(row)

            hbox.setContentsMargins(0, 0, 0, 0)

            hbox.setSpacing(4)



            current_color = str(value) if value else "#FFFFFF"

            edit = QLineEdit(current_color)

            edit.setMaximumWidth(90)

            hbox.addWidget(edit)



            color_swatch = ColorSwatch(current_color)

            color_swatch.clicked.connect(

                lambda e=edit, s=color_swatch: self._pick_color(e, s)

            )

            edit.textChanged.connect(

                lambda txt, n=name, e=edit, s=color_swatch: self._on_color_text(n, txt, e, s)

            )

            edit.editingFinished.connect(

                lambda e=edit, s=color_swatch: self._revert_invalid_color(e, s)

            )

            hbox.addWidget(color_swatch)

            hbox.addStretch()



            self._field_widgets[name] = edit

            self._field_rows[name] = row

            return row



        if res_widget is not None:

            self._field_widgets[name] = res_widget

            self._field_rows[name] = res_widget

        return res_widget



    def _pick_color(self, edit: QLineEdit, swatch: "ColorSwatch") -> None:

        initial = QColor(swatch.color_name)

        color = QColorDialog.getColor(initial, self, tr("Wybierz kolor"))

        if color.isValid():  # Anuluj → invalid QColor → nic nie zapisujemy

            # Writing the HEX field updates the swatch and the model through

            # the same path as manual editing (_on_color_text).

            edit.setText(color.name().upper())



    def _on_color_text(self, field_name: str, text: str, edit: QLineEdit, swatch: "ColorSwatch") -> None:

        color = _valid_hex_color(text)

        if color is None:

            # Niepoprawny HEX: nie trafia do modelu, pole oznaczone na czerwono.

            edit.setStyleSheet("border: 1px solid #c33;")

            return

        edit.setStyleSheet("")

        swatch.set_color(text.strip())

        self._emit_change(field_name, text.strip())



    def _revert_invalid_color(self, edit: QLineEdit, swatch: "ColorSwatch") -> None:

        if _valid_hex_color(edit.text()) is None:

            # Restores the last model value — not a new change to emit.

            suppressed, self._suppress_emit = self._suppress_emit, True

            try:

                edit.setText(swatch.color_name)

            finally:

                self._suppress_emit = suppressed



    def _pick_font_file(self, edit: QLineEdit) -> None:

        path, _ = QFileDialog.getOpenFileName(

            self, tr("Wybierz plik fontu"), "", tr("Fonty (*.ttf *.otf *.ttc)")

        )

        if path:

            edit.setText(path)



    def _pick_font_dialog(self, edit: QLineEdit) -> None:

        try:

            from PySide6.QtWidgets import QFontDialog

            from PySide6.QtGui import QFont

            curr_font = QFont(edit.text()) if edit.text() else QFont()

            ok, font = QFontDialog.getFont(curr_font, self, tr("Wybierz czcionkę"))

            if ok and font.family():

                edit.setText(font.family())

        except Exception:

            pass



    def _pick_font(self, edit: QLineEdit) -> None:

        self._pick_font_file(edit)



    def _emit_change(self, field_name: str, value: Any) -> None:

        """Emituje sygnał zmiany właściwości."""

        if self._current_key and not self._suppress_emit:

            if field_name.startswith(("outline_", "shadow_")):

                self.signals.sig_property_changed.emit(

                    self._current_key, "effects_version", 2,

                )

                if hasattr(self, "_current_values") and isinstance(self._current_values, dict):

                    self._current_values["effects_version"] = 2

            self.signals.sig_property_changed.emit(

                self._current_key, field_name, value,

            )

            # P10.52: the Segments tab shows the segment count twice (canonical
            # ``segment_count`` and legacy ``segments``).  Keep both keys equal so
            # whichever spin box the user edits is the one the renderer applies.
            alias = self._SEGMENT_COUNT_ALIASES.get(field_name)
            if alias and alias in self._field_widgets:
                self._mirror_field_value(alias, value)
                self.signals.sig_property_changed.emit(self._current_key, alias, value)
            self._update_dynamic_visibility()



    _SEGMENT_COUNT_ALIASES = {"segment_count": "segments", "segments": "segment_count"}

    def _mirror_field_value(self, name: str, value: Any) -> None:
        """Show ``value`` in another field widget without emitting a change for it."""
        w = self._field_widgets.get(name)
        if w is None or not hasattr(w, "setValue"):
            return
        previous = self._suppress_emit
        self._suppress_emit = True
        try:
            w.setValue(int(value))
        except (TypeError, ValueError):
            pass
        finally:
            self._suppress_emit = previous



    def _get_field_bool(self, name: str, default: bool = False) -> bool:

        w = self._field_widgets.get(name)

        if isinstance(w, QCheckBox):

            return w.isChecked()

        return default



    def _get_field_choice(self, name: str, default: str = "") -> str:

        w = self._field_widgets.get(name)

        if isinstance(w, QComboBox):

            data = w.currentData()

            if data is not None:

                return str(data)

            return str(w.currentText())

        return default



    def _set_field_enabled(self, name: str, enabled: bool) -> None:

        row_w = self._field_rows.get(name)

        if row_w is not None:

            row_w.setEnabled(enabled)

        w = self._field_widgets.get(name)

        if w is not None and w is not row_w:

            w.setEnabled(enabled)

        lbl = self._field_labels.get(name)

        if lbl is not None:

            lbl.setEnabled(enabled)



    def _update_dynamic_visibility(self) -> None:

        """Aktualizuje dostępność kontrolek podrzędnych w zależności od wartości kontrolek nadrzędnych."""

        # 1. Marker

        show_marker = self._get_field_bool("show_marker", default=True)

        if "marker_style" in self._field_widgets:

            marker_style = self._get_field_choice("marker_style", default="none")

            marker_active = show_marker and (marker_style != "none")

            self._set_field_enabled("marker_style", show_marker)

        else:

            marker_active = show_marker

        for mf in ("marker_position", "marker_size", "marker_offset", "marker_color", "marker_border_color", "marker_border_width"):

            if mf in self._field_widgets:

                self._set_field_enabled(mf, marker_active)



        # 2. Etykieta

        show_label = self._get_field_bool("show_label", default=True)

        for lf in ("uppercase_label", "uppercase_title", "label_position", "label_align", "label_offset_x", "label_offset_y", "label_font", "label_font_size", "label_color", "label_gap"):

            if lf in self._field_widgets:

                self._set_field_enabled(lf, show_label)



        # 3. Wartość

        show_value = self._get_field_bool("show_value", default=True)

        for vf in ("value_show_unit", "value_unit", "decimals", "value_align", "value_font", "value_font_size", "value_color", "value_gap", "unit_offset_x", "unit_offset_y"):

            if vf in self._field_widgets:

                self._set_field_enabled(vf, show_value)



        # 4. Zakres (min / max)

        show_min = self._get_field_bool("show_min", default=True)

        show_max = self._get_field_bool("show_max", default=True)

        range_active = show_min or show_max

        for rf in ("range_units", "range_font", "range_font_size", "range_color", "range_gap"):

            if rf in self._field_widgets:

                self._set_field_enabled(rf, range_active)



        # 5. Tryb kolorów segmentów

        if "segment_color_mode" in self._field_widgets:

            color_mode = self._get_field_choice("segment_color_mode", default="gradient")

            self._set_field_enabled("segment_color", color_mode == "solid")

            self._set_field_enabled("segment_color_start", color_mode == "gradient")

            self._set_field_enabled("segment_color_end", color_mode == "gradient")

            self._set_field_enabled("gradient_space", color_mode == "gradient")

            self._set_field_enabled("segment_thresholds", color_mode == "threshold")



        # 6. Geometria segmentów

        if "grow_height" in self._field_widgets:

            grow_height = self._get_field_bool("grow_height", default=True)

            self._set_field_enabled("grow_start", grow_height)



        if "segment_shape" in self._field_widgets:

            segment_shape = self._get_field_choice("segment_shape", default="rounded")

            self._set_field_enabled("segment_corner_radius", segment_shape == "rounded")



        if "auto_scale" in self._field_widgets:

            auto_scale = self._get_field_bool("auto_scale", default=False)

            self._set_field_enabled("min_val", not auto_scale)

            self._set_field_enabled("max_val", not auto_scale)

        # 6b. Tryb podziałki (Ticks: Count / Step / Auto)
        if "major_tick_mode" in self._field_widgets:
            tick_mode = self._get_field_choice("major_tick_mode", default="count")
            self._set_field_enabled("major_ticks", tick_mode == "count")
            self._set_field_enabled("major_step", tick_mode == "step")



        # 7. Efekty (outline / shadow)

        outline_enabled = self._get_field_bool("outline_enabled", default=False)

        for of in ("outline_color", "outline_opacity", "outline_fade", "outline_width"):

            if of in self._field_widgets:

                self._set_field_enabled(of, outline_enabled)



        shadow_enabled = self._get_field_bool("shadow_enabled", default=False)

        for sf in ("shadow_color", "shadow_opacity", "shadow_fade", "shadow_distance", "shadow_length", "shadow_angle"):

            if sf in self._field_widgets:

                self._set_field_enabled(sf, shadow_enabled)

        # 8. Time Display — ręczna zmiana daty
        if "manual_date_enabled" in self._field_widgets and "manual_date" in self._field_widgets:
            manual_on = self._get_field_bool("manual_date_enabled", default=False)
            self._set_field_enabled("manual_date", manual_on)
            lbl = getattr(self, "_manual_date_status_label", None)
            edit = self._field_widgets.get("manual_date")
            if lbl is not None and isinstance(edit, QLineEdit):
                self._validate_manual_date_ui(edit.text(), edit, lbl)

    def _validate_manual_date_ui(self, text: str, edit: QLineEdit, status_lbl: QLabel) -> bool:
        from src.indicators.time_display import is_valid_manual_date_input
        raw_v = str(text or "").strip()
        manual_on = self._get_field_bool("manual_date_enabled", default=False)
        if not raw_v:
            edit.setStyleSheet("")
            if manual_on:
                status_lbl.setText(tr("Wpisz datę w formacie RRRR/MM/DD (puste pole = data automatyczna)"))
                status_lbl.setStyleSheet("color: #e6a700; font-size: 11px;")
                status_lbl.setVisible(True)
            else:
                status_lbl.setVisible(False)
            return True
        if is_valid_manual_date_input(raw_v):
            edit.setStyleSheet("")
            if manual_on:
                status_lbl.setText(tr("Poprawna data"))
                status_lbl.setStyleSheet("color: #51cf66; font-size: 11px;")
                status_lbl.setVisible(True)
            else:
                status_lbl.setVisible(False)
            return True
        edit.setStyleSheet("border: 1px solid #c33;")
        status_lbl.setText(tr("Nieprawidłowa data — wymagany format RRRR/MM/DD (np. 2026/08/05)"))
        status_lbl.setStyleSheet("color: #ff6b6b; font-size: 11px;")
        status_lbl.setVisible(True)
        return False

    def _on_manual_date_text_changed(self, text: str, edit: QLineEdit, status_lbl: QLabel) -> None:
        if self._suppress_emit:
            self._validate_manual_date_ui(text, edit, status_lbl)
            return
        if self._validate_manual_date_ui(text, edit, status_lbl):
            self._emit_change("manual_date", str(text or "").strip())

    def _reset_time_display_override(self) -> None:
        """Przywróć domyślny czas i datę nagrania (korekta = 0, ręczna data wyłączona)."""
        if self._current_key != "time_display":
            return
        prev = self._suppress_emit
        self._suppress_emit = True
        try:
            w_sign = self._field_widgets.get("time_offset_sign")
            if isinstance(w_sign, QComboBox):
                idx = w_sign.findData("+")
                if idx >= 0:
                    w_sign.setCurrentIndex(idx)
            for spin_name in ("time_offset_hours", "time_offset_minutes", "time_offset_seconds"):
                w_spin = self._field_widgets.get(spin_name)
                if isinstance(w_spin, QSpinBox):
                    w_spin.setValue(0)
            w_en = self._field_widgets.get("manual_date_enabled")
            if isinstance(w_en, QCheckBox):
                w_en.setChecked(False)
            w_date = self._field_widgets.get("manual_date")
            if isinstance(w_date, QLineEdit):
                w_date.setText("")
                w_date.setStyleSheet("")
            lbl = getattr(self, "_manual_date_status_label", None)
            if lbl is not None:
                lbl.setVisible(False)
        finally:
            self._suppress_emit = prev
        for field_name, val in (
            ("time_offset_sign", "+"),
            ("time_offset_hours", 0),
            ("time_offset_minutes", 0),
            ("time_offset_seconds", 0),
            ("manual_date_enabled", False),
            ("manual_date", ""),
        ):
            if isinstance(self._current_values, dict):
                self._current_values[field_name] = val
            self._emit_change(field_name, val)
        self._update_dynamic_visibility()

    def update_lean_status(self, message: str) -> None:
        """Update inline Lean axis/source unavailability notice in PropertyEditor."""
        lbl = self._field_widgets.get("_lean_status_label")
        if isinstance(lbl, QLabel):
            msg = str(message or "").strip()
            lbl.setText(msg)
            lbl.setVisible(bool(msg))



