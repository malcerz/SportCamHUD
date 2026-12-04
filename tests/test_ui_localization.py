"""Verify offline GUI catalogs and language preferences."""

import json
import os
import subprocess
import sys
from string import Formatter

import pytest

from src.gui.qt.i18n import CATALOG_DIR, LANGUAGES, preferred_language


@pytest.mark.parametrize(("saved", "system", "expected"), [
    (None, "pl-PL", "pl"),
    (None, "en-US", "en"),
    (None, "de-DE", "en"),
    ("unknown", "fr_FR", "en"),
    ("Polski", "en-US", "pl"),
    ("English", "pl-PL", "en"),
    ("en", "pl-PL", "en"),
    (" pl ", "en-US", "pl"),
])
def test_language_selection(saved, system, expected):
    assert preferred_language(saved, system) == expected


def test_catalogs_keep_template_arguments():
    formatter = Formatter()

    def fields(text):
        return {name for _, name, _, _ in formatter.parse(text) if name is not None}

    for language in LANGUAGES:
        catalog = json.loads((CATALOG_DIR / f"{language}.json").read_text(encoding="utf-8"))
        assert catalog
        for source, translation in catalog.items():
            assert translation.strip(), source
            assert fields(source) == fields(translation), (language, source)


@pytest.mark.parametrize(("language", "legacy", "first_tab", "caption"), [
    ("pl", "Polski", "Wczytywanie", "Wczytywanie"),
    ("en", "English", "Load", "Wczytywanie"),
])
def test_application_catalog_loaded_from_legacy_preference(language, legacy, first_tab, caption, tmp_path):
    # Each launch gets its own Qt application and reads the saved value again.
    code = """
import sys
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication
from src.export_paths import update_app_preferences
from src.gui.qt.i18n import install_language, tr

language, legacy, first_tab, caption = sys.argv[1:]
update_app_preferences({"ui_language": legacy})
app = QApplication([])
assert install_language(app) == language
assert not app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
assert tr(caption) == first_tab
assert tr("untranslated key") == "untranslated key"
raw_path = "C:/Próba {film}/01.mp4"
assert raw_path in tr("Wskazany plik wideo nie istnieje:\\n{0}", raw_path)
assert QCoreApplication.translate("QPlatformTheme", "Cancel") == ("Anuluj" if language == "pl" else "Cancel")
update_app_preferences({"ui_language": "Polski" if language == "en" else "English"})
assert install_language(app) == language
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1", APPDATA=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-c", code, language, legacy, first_tab, caption],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
