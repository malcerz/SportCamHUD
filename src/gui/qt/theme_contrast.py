"""Theme-aware text colours: contrast (WCAG) helpers for light/dark Qt palettes.

The GUI theme (Jasny / Ciemny) is owned by `theme_manager.ThemeManager` and chosen only by the user (never by Windows or
the time of day). These helpers derive colours from the CURRENT QPalette (set by the ThemeManager) and keep semantic
colours (green/red/grey) at >= 4.5:1 against the background they are drawn on, changing them only when needed.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

MIN_RATIO = 4.7   # design target: 4.5:1 required, small margin for anti-aliased glyph edges


def _lin(v: float) -> float:
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def luminance(c: QColor) -> float:
    return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())


def contrast_ratio(a: QColor, b: QColor) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def is_dark(palette: QPalette) -> bool:
    return luminance(palette.color(QPalette.Window)) < 0.18


def ensure_contrast(fg: QColor, bg: QColor, minimum: float = MIN_RATIO) -> QColor:
    """Return `fg` unchanged when it already reaches `minimum`:1 on `bg`; otherwise move its lightness away from the
    background (lighter on dark, darker on light) in small steps, keeping hue/saturation."""
    fg = QColor(fg)
    if contrast_ratio(fg, bg) >= minimum:
        return fg
    h, s, l, a = fg.hslHueF(), fg.hslSaturationF(), fg.lightnessF(), fg.alphaF()
    if h < 0:
        h = 0.0
    lighter = luminance(bg) < 0.18
    for _ in range(100):
        l = min(1.0, l + 0.01) if lighter else max(0.0, l - 0.01)
        cand = QColor.fromHslF(h, s, l, a)
        if contrast_ratio(cand, bg) >= minimum:
            return cand
        if l in (0.0, 1.0):
            break
    return QColor(255, 255, 255) if lighter else QColor(0, 0, 0)


def text_color(palette: QPalette, minimum: float = MIN_RATIO) -> QColor:
    """Normal text on the window background."""
    return ensure_contrast(palette.color(QPalette.WindowText), palette.color(QPalette.Window), minimum)


def semantic(hex_color: str, palette: QPalette, role: QPalette.ColorRole = QPalette.Window, minimum: float = MIN_RATIO) -> QColor:
    """A fixed semantic colour (e.g. '#2e7d32') adjusted only if it is not readable on the palette's `role` colour."""
    return ensure_contrast(QColor(hex_color), palette.color(role), minimum)


def palette_signature(palette: QPalette) -> tuple:
    return tuple(palette.color(r).rgba() for r in (QPalette.Window, QPalette.WindowText, QPalette.Base, QPalette.Text))
