"""First-use online map consent helper (P10.60F1).

Ensures no network tile requests occur before an explicit user choice:
- Missing preference (None) is never treated as consent.
- Prompt appears only when a HUD layout actually enables a map indicator
  with GPS data and a provider that would initiate network requests.
- Choice is persisted once in app_preferences.json and never repeated on
  subsequent startups, project changes, or exports.
"""

from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QMessageBox

from src.export_paths import (
    load_map_online_tiles_choice,
    save_map_online_tiles_enabled,
)
from src.gui.qt.i18n import tr

_PROMPT_LOCK = threading.Lock()
_PROMPT_ACTIVE = False


def layout_enabled_map_styles(layout: dict | None) -> list[str]:
    """Return configured map styles for enabled map indicators in *layout*."""
    if not isinstance(layout, dict):
        return []
    inds = layout.get("indicators", {})
    if not isinstance(inds, dict):
        return []
    styles: list[str] = []
    for cfg in inds.values():
        if not isinstance(cfg, dict):
            continue
        if cfg.get("form") in ("map", "static_map") and cfg.get("enabled", True):
            styles.append(str(cfg.get("map_style", "light_all") or "light_all"))
    return styles


def style_would_connect_online(style: str) -> bool:
    """Return True if *style* would issue an HTTP/HTTPS tile request when online."""
    from src.map_providers import MapProviderRegistry

    caps = MapProviderRegistry.get_capabilities(style)
    if not caps.supports_live_tiles:
        return False
    if caps.provider_id == "satellite":
        try:
            from src.integrations.credential_store import get_map_api_key
            return bool(get_map_api_key("esri"))
        except Exception:
            return False
    return True


def layout_needs_online_map_connection(layout: dict | None, gps_track: Any) -> bool:
    """Return True if *layout* + *gps_track* would trigger an online map request."""
    if not gps_track or len(gps_track) < 2:
        return False
    return any(style_would_connect_online(style) for style in layout_enabled_map_styles(layout))


def ensure_map_network_consent_for_layout(
    parent: Any,
    layout: dict | None,
    gps_track: Any,
    *,
    prompt_fn=None,
) -> bool:
    """Return effective user map-network permission, prompting once on GUI thread if unset."""
    from src.moving_map import set_map_network_allowed

    choice = load_map_online_tiles_choice()
    if choice is not None:
        set_map_network_allowed(bool(choice))
        return bool(choice)

    if not layout_needs_online_map_connection(layout, gps_track):
        set_map_network_allowed(False)
        return False

    app = QApplication.instance()
    if app is None or QThread.currentThread() != app.thread():
        # Never show Qt modal dialogs off the GUI thread; stay strictly offline
        # until the GUI thread handles sig_map_consent_requested.
        set_map_network_allowed(False)
        return False

    global _PROMPT_ACTIVE
    with _PROMPT_LOCK:
        if _PROMPT_ACTIVE:
            return False
        _PROMPT_ACTIVE = True

    try:
        # Re-check after acquiring guard in case a queued dialog just resolved it.
        choice = load_map_online_tiles_choice()
        if choice is not None:
            set_map_network_allowed(bool(choice))
            return bool(choice)

        if prompt_fn is not None:
            allowed = bool(prompt_fn(parent))
        else:
            box = QMessageBox(parent)
            box.setIcon(QMessageBox.Information)
            box.setWindowTitle(tr("Pobieranie kafelków mapy z internetu"))
            box.setText(
                tr(
                    "Aktywny układ HUD zawiera mapę trasy. Pobieranie kafelków od zewnętrznych "
                    "dostawców map (OpenStreetMap, CARTO, Esri lub własny serwer) przekazuje Twój "
                    "adres IP, nagłówek User-Agent, współrzędne kafelków (z/x/y) ujawniające obszar "
                    "trasy oraz ewentualny klucz API."
                )
            )
            box.setInformativeText(
                tr(
                    "Możesz zmienić ten wybór później w Ustawienia → Cache map. "
                    "Istniejące klucze API i lokalny cache nie zostaną usunięte."
                )
            )
            btn_allow = box.addButton(tr("Zezwól na pobieranie map"), QMessageBox.AcceptRole)
            btn_cache = box.addButton(tr("Korzystaj tylko z lokalnego cache"), QMessageBox.RejectRole)
            box.setDefaultButton(btn_allow)
            box.setEscapeButton(btn_cache)
            box.exec()
            allowed = box.clickedButton() is btn_allow

        save_map_online_tiles_enabled(allowed)
        set_map_network_allowed(allowed)
        try:
            from src.gui.qt.signals import get_signals
            get_signals().sig_map_online_tiles_changed.emit(allowed)
        except Exception:
            pass
        return allowed
    finally:
        with _PROMPT_LOCK:
            _PROMPT_ACTIVE = False
