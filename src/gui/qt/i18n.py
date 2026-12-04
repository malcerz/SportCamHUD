"""Application language selection and offline Qt translation catalogs."""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QTranslator

from src.export_paths import load_app_preferences


LANGUAGES = {"pl": "Polski", "en": "English"}
CATALOG_DIR = Path(__file__).with_name("translations")
CONTEXT = "SportCamHUD"


def preferred_language(saved: object, system_locale: str | None = None) -> str:
    if isinstance(saved, str):
        value = saved.strip().casefold()
        for code, label in LANGUAGES.items():
            if value in (code, label.casefold()):
                return code
    if system_locale is None:
        system_locale = next(iter(QLocale.system().uiLanguages()), "en")
    system_code = system_locale.replace("_", "-").split("-")[0].lower()
    return system_code if system_code in LANGUAGES else "en"


class _CatalogTranslator(QTranslator):
    def __init__(self, language: str, parent: QCoreApplication):
        super().__init__(parent)
        path = CATALOG_DIR / f"{language}.json"
        try:
            self.messages = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logging.getLogger(__name__).exception("Could not load GUI translation catalog %s", path)
            self.messages = {}

    def isEmpty(self) -> bool:
        return not self.messages

    def translate(self, context, sourceText, disambiguation=None, n=-1) -> str | None:
        if context == CONTEXT:
            return self.messages.get(sourceText)
        return self.messages.get(f"{context}\x04{sourceText}")


_runtime_language: str | None = None
_runtime_messages: dict[str, str] | None = None


def _load_messages(language: str) -> dict[str, str]:
    path = CATALOG_DIR / f"{language}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logging.getLogger(__name__).exception("Could not load GUI translation catalog %s", path)
        return {}
    return data if isinstance(data, dict) else {}


def _select_runtime_language(language: str) -> None:
    global _runtime_language, _runtime_messages, _templates
    if language != _runtime_language:
        _runtime_language = language
        _runtime_messages = _load_messages(language)
        _templates = None
        _translate_fragment.cache_clear()


def install_language(app: QCoreApplication) -> str:
    """Install the selected language once, before creating application widgets."""
    installed = app.property("sportcamhud_ui_language")
    if installed:
        _select_runtime_language(installed)
        return installed

    language = preferred_language(load_app_preferences().get("ui_language"))
    _select_runtime_language(language)
    app.setProperty("sportcamhud_ui_language", language)
    # File dialogs stay native Windows dialogs (they follow the Windows language, by design).
    qt_translator = QTranslator(app)
    qt_path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if qt_translator.load(f"qtbase_{language}", qt_path):
        app.installTranslator(qt_translator)
    catalog = _CatalogTranslator(language, app)
    app.installTranslator(catalog)
    # Keep the Python wrappers alive for the lifetime of the Qt application.
    app._sportcamhud_translators = (qt_translator, catalog)
    return language


def active_language() -> str:
    app = QCoreApplication.instance()
    if app is not None:
        language = app.property("sportcamhud_ui_language")
        if language:
            return language
    if _runtime_language:
        return _runtime_language
    return preferred_language(load_app_preferences().get("ui_language"))


def tr(message: str, *values: object) -> str:
    """Translate a UI message, then insert values such as names and paths.

    The lookup reads the catalog directly instead of relying on an installed
    QTranslator, so module- and class-level messages evaluated at import time
    (before QApplication exists) are translated too. The language is fixed for
    the process lifetime, matching the "restart to change language" contract.
    """
    if _runtime_messages is None:
        _select_runtime_language(active_language())
    text = _runtime_messages.get(message, message)
    return text.format(*values) if values else text


_PLACEHOLDER = re.compile(r"\{(\d+)[^{}]*\}")
_templates: list[tuple[str, re.Pattern[str], str]] | None = None


def _compile_templates() -> list[tuple[str, re.Pattern[str], str]]:
    """Catalog entries that contain ``{0}``-style fields, as anchored regexes.

    Longer literal text first, so the most specific template wins.
    """
    compiled = []
    for source, translation in (_runtime_messages or {}).items():
        if not _PLACEHOLDER.search(source):
            continue
        parts = _PLACEHOLDER.split(source)  # literal, index, literal, index, ..., literal
        seen: set[str] = set()
        pattern = []
        for position, part in enumerate(parts):
            if position % 2 == 0:
                pattern.append(re.escape(part))
            elif part in seen:
                pattern.append(f"(?P=g{part})")
            else:
                seen.add(part)
                pattern.append(f"(?P<g{part}>.*?)")
        prefix = parts[0]
        compiled.append((prefix, re.compile("".join(pattern), re.DOTALL), translation))
    compiled.sort(key=lambda item: -len(item[0]))
    return compiled


@lru_cache(maxsize=2048)
def _translate_fragment(text: str) -> str:
    global _templates
    if _runtime_messages is None:
        _select_runtime_language(active_language())
    if text in _runtime_messages:
        return _runtime_messages[text]
    if _templates is None:
        _templates = _compile_templates()
    for prefix, pattern, translation in _templates:
        if prefix and not text.startswith(prefix):
            continue
        match = pattern.fullmatch(text)
        if match:
            groups = {name: _translate_group(value) for name, value in match.groupdict().items()}
            return _PLACEHOLDER.sub(lambda m: groups.get(f"g{m.group(1)}", ""), translation)
    return text


def _translate_group(value: str) -> str:
    """Translate a value captured by a template (nested message or delimited list)."""
    if not value or len(value) > 600:
        return value
    translated = _translate_fragment(value)
    if translated == value:
        for sep in (", ", "; ", " — "):
            if sep in value:
                parts = [_translate_fragment(part) for part in value.split(sep)]
                if any(new != old for new, old in zip(parts, value.split(sep))):
                    return sep.join(parts)
    return translated


def tr_text(message: str) -> str:
    """Translate a finished (already formatted) message from non-GUI code.

    Matches the whole text against the catalog (exact or ``{0}`` template),
    then each line separately. Unknown text, paths and user data stay unchanged.
    """
    if not isinstance(message, str) or not message.strip():
        return message
    whole = _translate_fragment(message)
    if whole != message or "\n" not in message:
        return whole
    return "\n".join(_translate_fragment(line) for line in message.split("\n"))
