"""SeekBar — pasek przewijania podglądu na SKRÓCONEJ osi czasu.

Pasek pokazuje wyłącznie materiał, który pozostał po wycięciach (jak Avidemux):
wycięte fragmenty nie zajmują na nim miejsca.  Mapowanie skrócona ↔ oryginalna
oś czasu pochodzi z jednego modelu: ``src.export_ranges.ExportRanges``.
Znaczniki A/B (zaznaczenie do wycięcia) rysowane są tylko w zakładce Eksport.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QPointF, QTimer
from PySide6.QtGui import QPainter, QColor, QPolygonF, QCursor
from PySide6.QtWidgets import QWidget

from src.export_ranges import ExportRanges
from src.gui.qt.i18n import tr


class SeekBar(QWidget):
    """Pasek przewijania z playheadem na skróconej osi czasu."""

    # Emitowany gdy użytkownik przeciągnął pasek (seeking)
    sig_position_changed = Signal(float)
    # Emitowany gdy zmienił się zakres A/B
    sig_range_changed = Signal(float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._duration_s: float = 100.0           # oryginalna długość
        self._effective_duration_s: float = 100.0 # po odjęciu wycięć
        self._position_s: float = 0.0             # efektywna pozycja seeka
        self._mark_a: float = 0.0                 # znacznik A (efektywny)
        self._mark_b: float = 100.0               # znacznik B (efektywny)
        self._dragging: str | None = None         # None | "seek"
        self._cut_regions: list[tuple[float, float]] = []
        self._has_selection = False
        self._ranges = ExportRanges.from_removed((), 100.0)
        # Znaczniki A/B zaznaczenia (czas SKRÓCONEJ osi); rysowane tylko w zakładce Eksport.
        self._export_marks_visible = False
        self._sel_a: float | None = None
        self._sel_b: float | None = None

        self._pending_seek_s: float = 0.0
        self._seek_timer = QTimer(self)
        self._seek_timer.setSingleShot(True)
        self._seek_timer.setInterval(50)  # 50ms debounce
        self._seek_timer.timeout.connect(self._emit_debounced_seek)

        self.setMinimumHeight(26)
        self.setMaximumHeight(26)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setToolTip(tr("Przeciągnij pasek — przewijanie podglądu."))

    # ═════════════════════════════════════════════════════════════════════
    # API
    # ═════════════════════════════════════════════════════════════════════

    def set_duration(self, duration_s: float) -> None:
        """Ustaw długość nowego wideo i wyczyść poprzednie zaznaczenie."""
        self._duration_s = max(1.0, duration_s)
        self._cut_regions = []
        self._ranges = ExportRanges.from_removed((), self._duration_s)
        self._effective_duration_s = self._duration_s
        self._position_s = 0.0
        self._mark_a = 0.0
        self._mark_b = self._effective_duration_s
        self._has_selection = False
        self._sel_a = self._sel_b = None
        self.update()

    def set_selection_marks(self, a_s: float | None, b_s: float | None) -> None:
        """Znaczniki A/B zaznaczenia na skróconej osi (tylko rysowanie, zakładka Eksport)."""
        eff = self._effective_duration_s
        self._sel_a = None if a_s is None else max(0.0, min(eff, float(a_s)))
        self._sel_b = None if b_s is None else max(0.0, min(eff, float(b_s)))
        self.update()

    def get_selection_marks(self) -> tuple[float | None, float | None]:
        return self._sel_a, self._sel_b

    def set_export_marks_visible(self, visible: bool) -> None:
        self._export_marks_visible = bool(visible)
        self.update()

    def set_position(self, seconds: float) -> None:
        """Ustaw pozycję seeka w efektywnym czasie (NIE emituje sygnału)."""
        self._position_s = max(0.0, min(self._effective_duration_s, seconds))
        self.update()

    def get_position(self) -> float:
        """Zwróć bieżącą pozycję seeka (efektywny czas)."""
        return self._position_s

    def get_effective_duration(self) -> float:
        """Zwróć efektywną długość (po odjęciu wycięć)."""
        return self._effective_duration_s

    def has_selection(self) -> bool:
        """Zwróć, czy użytkownik ustawił zakres A-B do wycięcia."""
        return self._has_selection

    def clear_selection(self) -> None:
        """Usuń bieżące zaznaczenie A-B bez zmiany zatwierdzonych cięć."""
        self._mark_a = 0.0
        self._mark_b = self._effective_duration_s
        self._has_selection = False
        self.update()

    def set_range(self, a: float, b: float) -> None:
        """Ustaw zakres A-B w efektywnym czasie (NIE emituje sygnału)."""
        self._mark_a = max(0.0, min(self._effective_duration_s, a))
        self._mark_b = max(0.0, min(self._effective_duration_s, b))
        self._has_selection = True
        self.update()

    def get_range(self) -> tuple[float, float]:
        """Zwróć (start_s, end_s) bieżącego zakresu A-B (efektywny czas)."""
        return (min(self._mark_a, self._mark_b), max(self._mark_a, self._mark_b))

    def set_cut_regions(self, regions: list[tuple[float, float]]) -> None:
        """Ustaw zatwierdzone wycięcia (czas ORYGINALNY) i skróć pasek o ich łączny czas.

        Regiony są normalizowane (sortowanie, scalanie nakładających się i
        stykających), więc czas nakładających się wycięć nie jest odejmowany dwa razy.
        """
        self._ranges = ExportRanges.from_removed(regions or (), self._duration_s)
        self._cut_regions = list(self._ranges.removed)
        self._effective_duration_s = max(1e-3, self._ranges.effective_duration_s())
        self._position_s = min(self._position_s, self._effective_duration_s)
        self._sel_a = self._sel_b = None
        self.clear_selection()

    def get_join_positions(self) -> tuple[float, ...]:
        """Miejsca połączenia zachowanych fragmentów (czas skróconej osi)."""
        return self._ranges.joins()

    # ── Konwersja efektywny ↔ oryginalny czas ──────────────────────────

    def eff_to_orig(self, eff_s: float) -> float:
        """Skrócona oś → oryginalny czas (pozycja na połączeniu = klatka za wycięciem)."""
        return self._ranges.to_original(eff_s)

    def orig_to_eff(self, orig_s: float) -> float:
        """Oryginalny czas → skrócona oś (czas wewnątrz wycięcia = miejsce połączenia)."""
        return self._ranges.to_effective(orig_s)

    # ═════════════════════════════════════════════════════════════════════
    # Geometria
    # ═════════════════════════════════════════════════════════════════════

    @property
    def _margin(self) -> int:
        return 4

    @property
    def _bar_y(self) -> int:
        """Y środka paska (toru)."""
        return 6

    @property
    def _bar_h(self) -> int:
        """Wysokość paska."""
        return 5

    def _sec_to_x(self, seconds: float) -> float:
        """Przelicz sekundy (efektywne) na współrzędną X."""
        m = self._margin
        w = self.width() - 2 * m
        eff = self._effective_duration_s
        if eff <= 0 or w <= 0:
            return float(m)
        return m + (seconds / eff) * w

    def _x_to_sec(self, x: float) -> float:
        """Przelicz współrzędną X na sekundy (efektywne)."""
        m = self._margin
        w = self.width() - 2 * m
        eff = self._effective_duration_s
        if w <= 0:
            return 0.0
        clamped = max(float(m), min(float(self.width() - m), x))
        return ((clamped - m) / w) * eff

    # ═════════════════════════════════════════════════════════════════════
    # Malowanie
    # ═════════════════════════════════════════════════════════════════════

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        m = self._margin
        bar_y = self._bar_y
        bar_h = self._bar_h
        dur = self._effective_duration_s

        # Tło (przezroczyste)
        painter.fillRect(0, 0, w, h, QColor(0, 0, 0, 0))

        # --- Tor paska ---
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(50, 50, 50))
        painter.drawRoundedRect(m, bar_y, w - 2 * m, bar_h, 2, 2)

        # --- Miejsca połączenia zachowanych fragmentów (delikatne kreski) ---
        if dur > 0:
            painter.setBrush(QColor(125, 125, 135))
            for join in self._ranges.joins():
                jx = int(self._sec_to_x(max(0.0, min(dur, join))))
                painter.drawRect(jx, bar_y - 2, 1, bar_h + 4)

        # --- Zaznaczenie A–B do wycięcia (tylko zakładka Eksport) ---
        if self._export_marks_visible and dur > 0:
            if self._sel_a is not None and self._sel_b is not None and self._sel_b > self._sel_a:
                x0 = self._sec_to_x(self._sel_a)
                x1 = self._sec_to_x(self._sel_b)
                painter.setBrush(QColor(90, 160, 255, 120))
                painter.drawRect(int(x0), bar_y - 1, max(2, int(x1 - x0)), bar_h + 2)
            for mark, color in ((self._sel_a, QColor(240, 200, 60)), (self._sel_b, QColor(255, 110, 110))):
                if mark is not None:
                    mx = int(self._sec_to_x(max(0.0, min(dur, mark))))
                    painter.setBrush(color)
                    painter.drawRect(mx - 1, bar_y - 5, 2, bar_h + 10)

        # --- Znacznik pozycji (thumb) ---
        if dur > 0:
            px = self._sec_to_x(self._position_s)
            px = max(m + 1, min(w - m - 1, px))
            painter.setBrush(QColor(180, 220, 255))
            # mały diament
            tri = QPolygonF()
            tri.append(QPointF(px, bar_y - 2))
            tri.append(QPointF(px + 4, bar_y + bar_h // 2))
            tri.append(QPointF(px, bar_y + bar_h + 2))
            tri.append(QPointF(px - 4, bar_y + bar_h // 2))
            painter.drawPolygon(tri)

        painter.end()

    # ═════════════════════════════════════════════════════════════════════
    # Obsługa myszy
    # ═════════════════════════════════════════════════════════════════════

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        x = event.position().x()
        self._dragging = "seek"
        # Natychmiastowy seek do klikniętej pozycji.
        sec = self._x_to_sec(x)
        sec = max(0.0, min(self._effective_duration_s, sec))
        self._position_s = sec
        self.sig_position_changed.emit(sec)
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging is None:
            return
        x = event.position().x()
        sec = self._x_to_sec(x)
        sec = max(0.0, min(self._effective_duration_s, sec))

        if self._dragging == "seek":
            self._position_s = sec
            self._pending_seek_s = sec
            self._seek_timer.start()  # restart debounce
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._dragging is not None:
            if self._dragging == "seek":
                self._seek_timer.stop()
                self.sig_position_changed.emit(self._position_s)
        self._dragging = None
        self.update()

    def _emit_debounced_seek(self) -> None:
        """Emituje sig_position_changed po upływie debounce (przeciąganie)."""
        self.sig_position_changed.emit(self._pending_seek_s)
