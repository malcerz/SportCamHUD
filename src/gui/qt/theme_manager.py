"""Central GUI theme system: two real themes, "Jasny" (light) and "Ciemny" (dark, SportCamEvaluator palette).

* The only place that owns GUI colours.  `ThemePalette` holds every colour token, `ThemeManager` applies one theme to the
  whole QApplication (Qt colour scheme + QPalette + application style sheet) and nothing else.
* The theme is chosen by the user ONLY (Settings -> General -> Motyw, persisted as `ui_theme` in the user profile
  preferences).  It never follows Windows light/dark mode or the time of day: the Qt colour scheme is pinned to the
  selected theme and re-pinned if Qt/Windows reports a different one.
* Applying a theme touches widgets only (palette / style sheet).  It does not touch the renderer, the HUD, the preview
  frames, telemetry, the export queue or any worker; running exports and the live preview are unaffected.

Light = the previous SportCamHUD look: the unmodified Qt "windows11" palette/style (no application style sheet, so
geometry, margins, widget sizes and the export button colours are exactly what they were).  Dark = SportCamEvaluator
`gui/theme.py` colours (bg/panel/panel2/line/fg/muted/accent) with SportCamHUD's own functional colours kept.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget

THEME_LIGHT = "Jasny"
THEME_DARK = "Ciemny"
THEME_NAMES = (THEME_LIGHT, THEME_DARK)
DEFAULT_THEME = THEME_LIGHT
PREF_KEY = "ui_theme"


def normalize_theme_name(value) -> str:
    """Map any stored value to a valid theme. Legacy Qt style names (windows11, windowsvista, Windows, Fusion) and
    anything unknown or empty migrate to the light theme."""
    if isinstance(value, str):
        key = value.strip().casefold()
        if key in ("ciemny", "dark"):
            return THEME_DARK
    return THEME_LIGHT


@dataclass(frozen=True)
class ThemePalette:
    name: str
    is_dark: bool
    # surfaces
    bg: str            # main window / tab pages
    panel: str         # group boxes, list/tree/table bases
    panel2: str        # inputs, buttons, raised surfaces
    line: str          # borders, separators, hover surfaces
    # text
    fg: str            # normal text
    muted: str         # secondary text (still >= 4.5:1 on bg/panel)
    disabled_fg: str
    # accents / states
    accent: str
    accent_fg: str     # text drawn on `accent`
    accent_hover: str
    selection: str     # selected row / item background
    selection_fg: str
    # SportCamHUD functional colours (readable on `bg` AND `panel`)
    success: str       # Start / progress / ok text
    success_chunk: str # progress chunk fill (white text readable over it)
    danger: str        # STOP / errors text
    warning: str       # warnings text
    info: str          # informational text


# --- Jasny: values measured from the unmodified Qt windows11 light palette (see report) + readable functional colours.
LIGHT = ThemePalette(
    name=THEME_LIGHT, is_dark=False,
    bg="#f3f3f3", panel="#ffffff", panel2="#ffffff", line="#a0a0a0",
    fg="#000000", muted="#595959", disabled_fg="#808080",
    accent="#0067c0", accent_fg="#ffffff", accent_hover="#1a78c8",
    selection="#0067c0", selection_fg="#ffffff",
    success="#2e7d32", success_chunk="#2e8b57", danger="#c62828", warning="#8a5a00", info="#0b5cad",
)

# --- Ciemny: SportCamEvaluator gui/theme.py: bg #16181d, panel #1f222a, panel2 #262a34, line #343946, fg #e8eaf0,
#     muted #8e95a6, accent #4da3ff (selected-row #2d4a6e, accent hover #7cbcff, accent text #0b1220 as in its ttk styles).
DARK = ThemePalette(
    name=THEME_DARK, is_dark=True,
    bg="#16181d", panel="#1f222a", panel2="#262a34", line="#343946",
    fg="#e8eaf0", muted="#8e95a6", disabled_fg="#6b7280",
    accent="#4da3ff", accent_fg="#0b1220", accent_hover="#7cbcff",
    selection="#2d4a6e", selection_fg="#e8eaf0",
    success="#51cf66", success_chunk="#1f6b42", danger="#ff6b6b", warning="#ffa94d", info="#74c0fc",
)

PALETTES = {THEME_LIGHT: LIGHT, THEME_DARK: DARK}


# ---------------------------------------------------------------------------------------------------------- contrast
def _lin(v: float) -> float:
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def luminance(c: QColor) -> float:
    return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())


def contrast_ratio(a, b) -> float:
    la, lb = luminance(QColor(a)), luminance(QColor(b))
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------------------------------------------------- build
def build_qpalette(t: ThemePalette) -> QPalette:
    """A COMPLETE palette (every role/group set) so Qt never merges platform colours into it."""
    p = QPalette()
    for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
        disabled = group == QPalette.Disabled
        fg = t.disabled_fg if disabled else t.fg
        for role, color in (
            (QPalette.Window, t.bg), (QPalette.WindowText, fg), (QPalette.Base, t.panel),
            (QPalette.AlternateBase, t.panel2), (QPalette.Text, fg), (QPalette.Button, t.panel2),
            (QPalette.ButtonText, fg), (QPalette.BrightText, "#ffffff"), (QPalette.PlaceholderText, t.muted),
            (QPalette.ToolTipBase, t.panel2), (QPalette.ToolTipText, t.fg), (QPalette.Link, t.accent),
            (QPalette.LinkVisited, t.accent), (QPalette.Highlight, t.selection if not disabled else t.line),
            (QPalette.HighlightedText, t.selection_fg), (QPalette.Light, t.line), (QPalette.Midlight, t.line),
            (QPalette.Mid, t.line), (QPalette.Dark, t.bg), (QPalette.Shadow, "#000000"),
        ):
            p.setColor(group, role, QColor(color))
    return p


def _write_icons(t: ThemePalette) -> dict:
    """Tiny glyphs a style-sheet-drawn control needs (check mark, arrows, radio dot), drawn with QPainter in the
    theme colours and cached as PNG files in the temp dir (QSS can only reference files)."""
    root = Path(tempfile.gettempdir()) / "SportCamHUD_theme_icons"
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        return {}
    glyphs = {
        "check": (12, t.accent_fg), "arrow_down": (10, t.fg), "arrow_up": (10, t.fg),
        "arrow_down_dis": (10, t.disabled_fg), "arrow_up_dis": (10, t.disabled_fg), "dot": (14, t.accent_fg),
    }
    out = {}
    for name, (size, color) in glyphs.items():
        path = root / f"{t.name}_{name}_{color.lstrip('#')}.png"
        if not path.exists():
            img = QImage(size, size, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing, True)
            pen = QPen(QColor(color)); pen.setWidthF(1.8 if name == "check" else 1.4)
            pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            if name == "check":
                p.drawPolyline(QPolygonF([QPointF(2.2, 6.4), QPointF(5.0, 9.2), QPointF(9.8, 3.0)]))
            elif name.startswith("arrow_down"):
                p.drawPolyline(QPolygonF([QPointF(1.8, 3.2), QPointF(5.0, 6.8), QPointF(8.2, 3.2)]))
            elif name.startswith("arrow_up"):
                p.drawPolyline(QPolygonF([QPointF(1.8, 6.8), QPointF(5.0, 3.2), QPointF(8.2, 6.8)]))
            else:
                p.setPen(Qt.NoPen); p.setBrush(QColor(color)); p.drawEllipse(QPointF(7, 7), 3.0, 3.0)
            p.end()
            img.save(str(path), "PNG")
        out[name] = str(path).replace(os.sep, "/")
    return out


def build_stylesheet(t: ThemePalette, icons: dict | None = None) -> str:
    """Application style sheet. Colours only: no sizes, margins, paddings of existing widgets are changed except the
    cosmetic ones a style-sheet-drawn control needs (QSS controls lose native metrics, so paddings mirror Qt's)."""
    if not t.is_dark:
        return ""        # Jasny: previous look, untouched
    ic = icons or {}

    def img(key: str) -> str:
        return f"image: url({ic[key]});" if key in ic else ""
    return f"""
QWidget {{ color: {t.fg}; }}
QMainWindow, QDialog, QMessageBox, QStackedWidget, QSplitter {{ background-color: {t.bg}; }}
QWidget:disabled {{ color: {t.disabled_fg}; }}
QToolTip {{ background-color: {t.panel2}; color: {t.fg}; border: 1px solid {t.line}; padding: 2px; }}
QLabel {{ background: transparent; }}
QLabel:disabled {{ color: {t.disabled_fg}; }}
QFrame[frameShape="4"], QFrame[frameShape="5"] {{ color: {t.line}; }}

QTabWidget::pane {{ border: 1px solid {t.line}; background-color: {t.bg}; top: -1px; }}
QTabBar::tab {{ background-color: {t.panel}; color: {t.muted}; border: 1px solid {t.line}; border-bottom: none;
    padding: 6px 14px; margin-right: 1px; }}
QTabBar::tab:selected {{ background-color: {t.panel2}; color: {t.fg}; border-bottom: 2px solid {t.accent}; }}
QTabBar::tab:hover:!selected {{ background-color: {t.line}; color: {t.fg}; }}
QTabBar::tab:disabled {{ color: {t.disabled_fg}; background-color: {t.bg}; }}

QGroupBox {{ border: 1px solid {t.line}; border-radius: 4px; margin-top: 8px; padding-top: 6px; background-color: transparent; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {t.fg}; }}

QScrollArea, QAbstractScrollArea {{ background-color: {t.bg}; border: 1px solid {t.line}; }}
QScrollArea > QWidget > QWidget {{ background-color: transparent; }}
QScrollBar:vertical {{ background: {t.panel}; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: {t.panel}; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {t.line}; border-radius: 5px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {t.muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QPushButton, QToolButton {{ background-color: {t.panel2}; color: {t.fg}; border: 1px solid {t.line}; border-radius: 4px;
    padding: 4px 12px; }}
QPushButton:hover, QToolButton:hover {{ background-color: {t.line}; border-color: {t.muted}; }}
QPushButton:pressed, QToolButton:pressed {{ background-color: {t.panel}; }}
QPushButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton:default {{ border: 1px solid {t.accent}; }}
QPushButton:checked, QToolButton:checked {{ background-color: {t.selection}; border-color: {t.accent}; }}
QPushButton:disabled, QToolButton:disabled {{ background-color: {t.panel}; color: {t.disabled_fg}; border-color: {t.line}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateTimeEdit {{
    background-color: {t.panel2}; color: {t.fg}; border: 1px solid {t.line}; border-radius: 3px;
    selection-background-color: {t.selection}; selection-color: {t.selection_fg}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ padding: 2px 6px; }}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {t.muted}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {t.accent}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QTextEdit:disabled {{
    background-color: {t.panel}; color: {t.disabled_fg}; border-color: {t.line}; }}
QLineEdit:read-only {{ background-color: {t.panel}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox::down-arrow {{ {img("arrow_down")} width: 10px; height: 10px; }}
QComboBox::down-arrow:disabled {{ {img("arrow_down_dis")} }}
QComboBox QAbstractItemView {{ background-color: {t.panel2}; color: {t.fg}; border: 1px solid {t.line};
    selection-background-color: {t.selection}; selection-color: {t.selection_fg}; outline: 0; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    background-color: {t.panel2}; border: none; width: 16px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ {img("arrow_up")} width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ {img("arrow_down")} width: 10px; height: 10px; }}
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {{ {img("arrow_up_dis")} }}
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{ {img("arrow_down_dis")} }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::up-button:hover,
QDoubleSpinBox::down-button:hover {{ background-color: {t.line}; }}

QCheckBox, QRadioButton {{ spacing: 6px; background: transparent; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.disabled_fg}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px; background-color: {t.panel2};
    border: 1px solid {t.muted}; }}
QCheckBox::indicator {{ border-radius: 3px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background-color: {t.accent}; border-color: {t.accent}; }}
QCheckBox::indicator:checked {{ {img("check")} }}
QRadioButton::indicator:checked {{ {img("dot")} }}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ background-color: {t.panel}; border-color: {t.line}; }}

QSlider::groove:horizontal {{ height: 4px; background: {t.line}; border-radius: 2px; }}
QSlider::groove:vertical {{ width: 4px; background: {t.line}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t.fg}; border: 1px solid {t.muted}; width: 12px; margin: -5px 0; border-radius: 6px; }}
QSlider::handle:vertical {{ background: {t.fg}; border: 1px solid {t.muted}; height: 12px; margin: 0 -5px; border-radius: 6px; }}
QSlider::handle:hover {{ background: {t.accent}; }}
QSlider::groove:disabled {{ background: {t.panel}; }}
QSlider::handle:disabled {{ background: {t.disabled_fg}; }}

QProgressBar {{ border: 1px solid {t.line}; border-radius: 5px; background-color: {t.panel2}; color: {t.fg};
    text-align: center; }}
QProgressBar::chunk {{ background-color: {t.success_chunk}; border-radius: 4px; }}

QListWidget, QListView, QTreeWidget, QTreeView, QTableWidget, QTableView {{ background-color: {t.panel}; color: {t.fg};
    alternate-background-color: {t.panel2}; border: 1px solid {t.line}; gridline-color: {t.line};
    selection-background-color: {t.selection}; selection-color: {t.selection_fg}; }}
QListWidget::item:hover, QListView::item:hover, QTreeView::item:hover, QTableView::item:hover {{ background-color: {t.line}; }}
QListWidget::item:selected, QListView::item:selected, QTreeView::item:selected, QTableView::item:selected {{
    background-color: {t.selection}; color: {t.selection_fg}; }}
QListWidget:disabled, QTreeWidget:disabled, QTableWidget:disabled {{ color: {t.disabled_fg}; }}
QHeaderView::section {{ background-color: {t.panel2}; color: {t.muted}; border: none; border-right: 1px solid {t.line};
    border-bottom: 1px solid {t.line}; padding: 4px 6px; font-weight: bold; }}
QTableCornerButton::section {{ background-color: {t.panel2}; border: 1px solid {t.line}; }}

QMenuBar {{ background-color: {t.panel}; color: {t.fg}; }}
QMenuBar::item:selected {{ background-color: {t.selection}; }}
QMenu {{ background-color: {t.panel2}; color: {t.fg}; border: 1px solid {t.line}; padding: 4px 0; }}
QMenu::item {{ padding: 5px 24px; background: transparent; }}
QMenu::item:selected {{ background-color: {t.selection}; color: {t.selection_fg}; }}
QMenu::item:disabled {{ color: {t.disabled_fg}; }}
QMenu::separator {{ height: 1px; background: {t.line}; margin: 4px 8px; }}

QStatusBar {{ background-color: {t.panel}; color: {t.fg}; }}
QStatusBar::item {{ border: none; }}
QSplitter::handle {{ background-color: {t.line}; }}
QDialogButtonBox QPushButton {{ min-width: 72px; }}
"""


# ------------------------------------------------------------------------------------ hard-coded colour remapping
# Much of the existing GUI sets light-theme colours in per-widget style sheets / rich text (`color:#666`, white cards ...).
# In "Ciemny" those strings are translated ONCE, here, by role (surface / text / border), so no colour constants have to
# be scattered over the code base. "Jasny" never remaps: original strings are restored verbatim.
_COLOR_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b|\b(?:white|black)\b")
_DECL_RE = re.compile(
    r"(?<![\w-])(?P<prop>background-color|background|alternate-background-color|selection-background-color|"
    r"selection-color|color|border-color|border-top|border-bottom|border-left|border-right|border|outline|"
    r"gridline-color)\s*:\s*(?P<val>[^;{}]+)")
_SRC_PROP, _OUT_PROP = "_tm_src", "_tm_out"


def _hsl_sat(c: QColor) -> float:
    """Colourfulness 0..1 (HSV saturation: near-white tints such as #f1f8ff count as 'not coloured')."""
    return max(0.0, c.saturationF())


def remap_color(color: str, role: str, t: ThemePalette) -> str:
    """Translate one light-theme colour for the dark theme. role: 'bg' | 'fg' | 'border'. Returns `color` unchanged
    when it already suits a dark UI (dark surfaces, light text, saturated accents that are readable)."""
    key = color.strip().lower()
    c = QColor({"white": "#ffffff", "black": "#000000"}.get(key, color))
    if not c.isValid():
        return color
    lum, sat = luminance(c), _hsl_sat(c)
    if role == "bg":
        if sat < 0.5 and lum >= 0.35:
            return t.panel2 if lum >= 0.8 else t.line
        if 195 <= c.hsvHue() <= 245 and sat >= 0.5 and contrast_ratio(c, "#ffffff") < 4.7:
            h, s, v = c.hsvHueF(), c.hsvSaturationF(), c.valueF()     # blue accent fill under white text: darken a little
            for _ in range(60):
                v = max(0.0, v - 0.01)
                cand = QColor.fromHsvF(h, s, v)
                if contrast_ratio(cand, "#ffffff") >= 4.7:
                    return cand.name()
        return color
    if role == "border":
        return t.line if (sat < 0.3 and lum >= 0.35) else color
    # text
    if sat < 0.25:
        if lum < 0.1:
            return t.fg
        if lum < 0.45:
            return t.muted
        return color
    if contrast_ratio(c, t.panel2) >= 4.7:
        return color
    h, s, l, a = c.hslHueF(), c.hslSaturationF(), c.lightnessF(), c.alphaF()
    for _ in range(100):                                   # keep the hue, lighten until readable on the dark panel
        l = min(1.0, l + 0.01)
        cand = QColor.fromHslF(max(h, 0.0), s, l, a)
        if contrast_ratio(cand, t.panel2) >= 4.7:
            return cand.name()
    return t.fg


def remap_stylesheet(css: str, t: ThemePalette) -> str:
    def decl(m):
        prop = m.group("prop")
        if prop in ("background", "background-color", "alternate-background-color", "selection-background-color"):
            role = "bg"
        elif prop in ("color", "selection-color"):
            role = "fg"
        else:
            role = "border"
        val = _COLOR_RE.sub(lambda cm: remap_color(cm.group(0), role, t), m.group("val"))
        return m.group(0)[:m.start("val") - m.start(0)] + val
    return _DECL_RE.sub(decl, css)


def themed_html(html: str) -> str:
    """Rich-text helper for `<span style='color:#...'>`: unchanged in Jasny, readable colours in Ciemny."""
    t = current_palette()
    if not t.is_dark:
        return html
    return re.sub(r"(color\s*:\s*)(#[0-9a-fA-F]{3,6})\b", lambda m: m.group(1) + remap_color(m.group(2), "fg", t), html)


class ThemeManager(QObject):
    """Applies and guards the selected theme. One instance per QApplication (see `ThemeManager.install`)."""

    theme_changed = Signal(str)

    _instance: "ThemeManager | None" = None

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._app = app
        self._name = DEFAULT_THEME
        self._applying = False
        self._applied = False
        hints = QGuiApplication.styleHints()
        hints.colorSchemeChanged.connect(self._on_scheme_changed)
        self._filtering = False

    # -- singleton ----------------------------------------------------------------------------------------------
    @classmethod
    def install(cls, app: QApplication | None = None, name: str | None = None) -> "ThemeManager":
        """Create (once) the manager and apply `name`, or the theme saved in the user preferences."""
        app = app or QApplication.instance()
        if cls._instance is None:
            cls._instance = cls(app)
        mgr = cls._instance
        mgr.apply(name if name is not None else load_saved_theme())
        return mgr

    @classmethod
    def instance(cls) -> "ThemeManager | None":
        return cls._instance

    # -- state --------------------------------------------------------------------------------------------------
    @property
    def name(self) -> str:
        return self._name

    @property
    def palette(self) -> ThemePalette:
        return PALETTES[self._name]

    # -- apply --------------------------------------------------------------------------------------------------
    def apply(self, name) -> str:
        """Apply a theme immediately (no restart). Idempotent; touches only palette/scheme/style sheet."""
        name = normalize_theme_name(name)
        t = PALETTES[name]
        self._applying = True
        try:
            self._name = name
            hints = QGuiApplication.styleHints()
            scheme = Qt.ColorScheme.Dark if t.is_dark else Qt.ColorScheme.Light
            hints.setColorScheme(scheme)              # pins the scheme: Windows light/dark switches no longer reach Qt
            if t.is_dark:
                self._app.setPalette(build_qpalette(t))
            else:
                self._app.setPalette(QPalette())     # the platform light palette == previous SportCamHUD look
            self._app.setStyleSheet(build_stylesheet(t, _write_icons(t) if t.is_dark else None))
            self._applied = True
            self._retheme_widgets(t)
            if t.is_dark and not self._filtering:       # only Ciemny needs to see widgets being (re)styled
                self._app.installEventFilter(self)
                self._filtering = True
            elif not t.is_dark and self._filtering:
                self._app.removeEventFilter(self)
                self._filtering = False
        finally:
            self._applying = False
        self.theme_changed.emit(name)
        return name

    def _on_scheme_changed(self, *_args) -> None:
        """Qt/Windows reported a scheme change: keep the user's choice."""
        if self._applying or not self._applied:
            return
        want = Qt.ColorScheme.Dark if self.palette.is_dark else Qt.ColorScheme.Light
        if QGuiApplication.styleHints().colorScheme() != want:
            self.apply(self._name)

    # -- per-widget hard-coded style sheets ---------------------------------------------------------------------
    def _remap_widget(self, w: QWidget, t: ThemePalette) -> None:
        ss = w.styleSheet()
        if not ss:
            return
        if ss == w.property(_OUT_PROP):
            return                                              # already ours
        out = remap_stylesheet(ss, t)
        w.setProperty(_SRC_PROP, ss)
        w.setProperty(_OUT_PROP, out)
        if out != ss:
            w.setStyleSheet(out)

    def _retheme_widgets(self, t: ThemePalette) -> None:
        for w in self._app.allWidgets():
            src = w.property(_SRC_PROP)
            if t.is_dark:
                if src is not None and w.styleSheet() != w.property(_OUT_PROP):
                    src = None                                  # the owner changed the sheet since: remap the new one
                if src is None:
                    self._remap_widget(w, t)
                else:
                    out = remap_stylesheet(src, t)
                    if out != w.styleSheet():
                        w.setProperty(_OUT_PROP, out)
                        w.setStyleSheet(out)
            elif src is not None:
                if w.styleSheet() == w.property(_OUT_PROP):
                    w.setStyleSheet(src)                        # Jasny: the original string, verbatim
                w.setProperty(_SRC_PROP, None)
                w.setProperty(_OUT_PROP, None)

    def eventFilter(self, obj, event) -> bool:
        et = event.type()
        if et in (QEvent.StyleChange, QEvent.Polish) and not self._applying and isinstance(obj, QWidget):
            t = self.palette
            ss = obj.styleSheet()
            if t.is_dark and ss and ss != obj.property(_OUT_PROP):
                self._remap_widget(obj, t)                      # a widget (re)styled itself with a light-theme sheet
        elif et in (QEvent.ApplicationPaletteChange, QEvent.ThemeChange) and not self._applying and obj is self._app:
            if self._palette_drifted():                         # platform palette leaked in: re-assert the chosen theme
                self.apply(self._name)
        return False

    def _palette_drifted(self) -> bool:
        pal = self._app.palette()
        t = self.palette
        if t.is_dark:
            return (pal.color(QPalette.Window) != QColor(t.bg) or pal.color(QPalette.Base) != QColor(t.panel)
                    or pal.color(QPalette.WindowText) != QColor(t.fg))
        return luminance(pal.color(QPalette.Window)) < 0.5      # light theme must have a light window


def load_saved_theme() -> str:
    """The persisted theme (legacy Qt style names and unknown values migrate to Jasny)."""
    try:
        from src.export_paths import load_app_preferences
        return normalize_theme_name(load_app_preferences().get(PREF_KEY))
    except Exception:
        return DEFAULT_THEME


def migrate_saved_theme() -> None:
    """One-time safe migration: a stored legacy Qt style name (windows11/windowsvista/Windows/Fusion) or any other
    non-theme value becomes 'Jasny' in the preferences file. A missing key is left alone (default = Jasny)."""
    try:
        from src.export_paths import load_app_preferences, update_app_preferences
        stored = load_app_preferences().get(PREF_KEY)
        if stored is not None and stored not in THEME_NAMES:
            update_app_preferences({PREF_KEY: normalize_theme_name(stored)})
    except Exception:
        pass


def current_palette() -> ThemePalette:
    """Palette of the active theme (Jasny if no manager is installed, e.g. in isolated widget tests)."""
    mgr = ThemeManager.instance()
    return mgr.palette if mgr is not None else LIGHT
