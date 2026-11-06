"""Jasny / Ciemny theme system: palettes, migration, persistence, immediacy and independence from Windows/time."""
import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from src.gui.qt import theme_manager as tm

MIN = 4.5


def _scheme_supported() -> bool:
    """The 'offscreen' QPA plugin (several suites force it at import time) has no colour scheme: Qt reports Unknown."""
    return QGuiApplication.platformName() not in ("offscreen", "minimal")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def isolated_profile(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    yield
    tm.ThemeManager.install(app, "Jasny")


@pytest.mark.parametrize("stored", ["windows11", "windowsvista", "Windows", "Fusion", "fusion", "", None, "xyz", 3])
def test_legacy_and_unknown_values_migrate_to_jasny(stored):
    assert tm.normalize_theme_name(stored) == "Jasny"


def test_theme_names_round_trip():
    assert tm.normalize_theme_name("Ciemny") == "Ciemny" and tm.normalize_theme_name("Jasny") == "Jasny"
    assert tm.THEME_NAMES == ("Jasny", "Ciemny") and tm.DEFAULT_THEME == "Jasny"


def test_dark_palette_is_sportcamevaluator():
    d = tm.DARK
    assert (d.bg, d.panel, d.panel2, d.line, d.fg, d.muted, d.accent) == (
        "#16181d", "#1f222a", "#262a34", "#343946", "#e8eaf0", "#8e95a6", "#4da3ff")


@pytest.mark.parametrize("theme", [tm.LIGHT, tm.DARK])
def test_text_tokens_are_readable_on_every_surface(theme):
    for surface in (theme.bg, theme.panel, theme.panel2):
        for token in (theme.fg, theme.muted, theme.success, theme.danger, theme.warning, theme.info):
            assert tm.contrast_ratio(token, surface) >= MIN, (theme.name, token, surface)
    assert tm.contrast_ratio("#ffffff", theme.success_chunk) >= MIN or theme.is_dark is False
    assert tm.contrast_ratio(theme.accent_fg, theme.accent) >= MIN
    assert tm.contrast_ratio(theme.selection_fg, theme.selection) >= MIN


def test_apply_is_immediate_and_pins_scheme(app):
    mgr = tm.ThemeManager.install(app, "Ciemny")
    assert mgr.name == "Ciemny" and app.palette().color(QPalette.Window).name() == "#16181d"
    assert app.styleSheet()
    assert not _scheme_supported() or QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    mgr.apply("Jasny")
    assert app.palette().color(QPalette.Window).lightnessF() > 0.9 and app.styleSheet() == ""   # platform light palette (#f3f3f3 on Windows 11)
    assert not _scheme_supported() or QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light


@pytest.mark.parametrize("chosen,flip", [("Jasny", Qt.ColorScheme.Dark), ("Ciemny", Qt.ColorScheme.Light)])
def test_windows_scheme_change_does_not_change_selected_theme(app, chosen, flip):
    mgr = tm.ThemeManager.install(app, chosen)
    QGuiApplication.styleHints().setColorScheme(flip)        # what a Windows light/dark (or sunset) switch does to Qt
    app.processEvents()
    assert mgr.name == chosen
    want_dark = chosen == "Ciemny"
    assert not _scheme_supported() or (QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark) == want_dark
    assert (app.palette().color(QPalette.Window).lightnessF() < 0.5) == want_dark


def test_theme_code_has_no_time_of_day_logic():
    import inspect
    src = inspect.getsource(tm)
    assert "datetime" not in src and "time.localtime" not in src and "import time" not in src


def test_migration_rewrites_only_legacy_values(app):
    from src.export_paths import load_app_preferences, update_app_preferences
    update_app_preferences({"ui_theme": "Fusion", "other": 1})
    tm.migrate_saved_theme()
    prefs = load_app_preferences()
    assert prefs["ui_theme"] == "Jasny" and prefs["other"] == 1
    update_app_preferences({"ui_theme": "Ciemny"})
    tm.migrate_saved_theme()
    assert load_app_preferences()["ui_theme"] == "Ciemny"


def test_new_profile_defaults_to_jasny():
    assert tm.load_saved_theme() == "Jasny"


def test_settings_tab_combo_save_and_immediate_apply(app):
    from src.export_paths import load_app_preferences
    from src.gui.qt.tabs.settings_tab import SettingsTab
    tm.ThemeManager.install(app, "Jasny")
    tab = SettingsTab()
    items = [tab.cmb_theme.itemText(i) for i in range(tab.cmb_theme.count())]
    assert items == ["Jasny", "Ciemny"]
    tab.cmb_theme.setCurrentText("Ciemny")
    assert tm.ThemeManager.instance().name == "Ciemny"            # no restart
    assert load_app_preferences().get("ui_theme") is None          # not persisted before "Zapisz ustawienia"
    tab._on_save_settings_clicked()
    assert load_app_preferences()["ui_theme"] == "Ciemny"
    tab.close()


def test_light_geometry_is_restored_after_a_dark_round_trip(app):
    """Jasny keeps the previous geometry: every child geometry is identical after Jasny -> Ciemny -> Jasny."""
    from PySide6.QtWidgets import QWidget
    from src.gui.qt.tabs.settings_tab import SettingsTab
    tm.ThemeManager.install(app, "Jasny")
    tab = SettingsTab(); tab.resize(1000, 700); tab.show(); app.processEvents()
    import time

    def settle():                                   # layouts are re-polished through posted events
        for _ in range(10):
            app.processEvents(); time.sleep(0.05)

    def snap():
        settle()
        return [(type(w).__name__, w.geometry().getRect()) for w in tab.findChildren(QWidget) if w.isVisible()]
    before = snap()
    tm.ThemeManager.install(app, "Ciemny"); settle()
    assert tab.size().width() == 1000
    tm.ThemeManager.install(app, "Jasny")
    assert snap() == before
    tab.close()
