"""Mixin for presets, layouts, properties and general settings.
"""

from __future__ import annotations

from src.config_paths import default_layout_path

import json
import os
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.gui.indicator_schemas import BUILTIN_FIELDS
from src.gui.qt.models import (
    _sync_size_font_fields,
    get_schema_for_indicator,
    normalize_indicator_decimal_defaults,
)
from src.overlay_renderer import FONT_CACHE
from src.gui.layout_manager import resolve_font_path
from src.telemetry_sync import strip_sync_keys
from src.gui.qt.i18n import tr, tr_text
try:
    from src.indicators.helpers import _STATIC_CACHE
except Exception:
    _STATIC_CACHE = None  # type: ignore[assignment]


HUD_PROFILES_PREF_KEY = "hud_profiles"


def _normalize_profile_key(path: str | Path) -> str:
    """Return a canonical case-folded key for profile path deduplication."""
    raw = str(path or "").strip()
    if not raw:
        return ""
    try:
        resolved = Path(raw).resolve(strict=False)
        return os.path.normcase(os.path.normpath(str(resolved)))
    except OSError:
        return os.path.normcase(os.path.abspath(raw))


def validate_profile_file(path: str | Path) -> tuple[bool, str]:
    """Verify that ``path`` is an existing, readable HUD profile JSON file."""
    target = Path(path)
    if not target.is_file():
        return False, tr("Plik profilu nie istnieje lub został przeniesiony.")
    try:
        raw_text = target.read_text(encoding="utf-8-sig")
        loaded = json.loads(raw_text)
    except Exception as e:
        return False, tr("Niepoprawny plik JSON profilu: {0}", f"{e}")
    if not isinstance(loaded, dict) or not isinstance(loaded.get("indicators"), dict):
        return False, tr("Nieprawidłowy format pliku profilu HUD (brak sekcji wskaźników).")
    return True, ""


def _read_profile_paths_from_prefs(presets_dir: Path | None = None) -> list[str]:
    """Load persisted HUD profile paths, seeding once from legacy presets dir."""
    from src.export_paths import load_app_preferences, update_app_preferences

    prefs = load_app_preferences()
    if HUD_PROFILES_PREF_KEY in prefs and isinstance(prefs.get(HUD_PROFILES_PREF_KEY), list):
        raw_list = prefs[HUD_PROFILES_PREF_KEY]
        result: list[str] = []
        seen: set[str] = set()
        for item in raw_list:
            if not isinstance(item, (str, Path)):
                continue
            p_str = str(item).strip()
            if not p_str:
                continue
            key = _normalize_profile_key(p_str)
            if key and key not in seen:
                seen.add(key)
                result.append(p_str)
        return result

    seeded: list[str] = [item_path for _, item_path in list_user_presets(presets_dir)]
    try:
        update_app_preferences({HUD_PROFILES_PREF_KEY: seeded})
    except OSError:
        pass
    return seeded


def _write_profile_paths_to_prefs(paths: list[str]) -> None:
    """Persist ordered HUD profile paths via app_preferences.json."""
    from src.export_paths import update_app_preferences

    deduped: list[str] = []
    seen: set[str] = set()
    for item_path in paths:
        p_str = str(item_path or "").strip()
        if not p_str:
            continue
        key = _normalize_profile_key(p_str)
        if key and key not in seen:
            seen.add(key)
            deduped.append(p_str)
    update_app_preferences({HUD_PROFILES_PREF_KEY: deduped})


def load_saved_profile_entries(presets_dir: Path | None = None) -> list[tuple[str, str]]:
    """Return ordered (display_name, path) pairs for the HUD profile tile bar."""
    return [(Path(p_item).stem, p_item) for p_item in _read_profile_paths_from_prefs(presets_dir)]


def add_saved_profile(
    path: str | Path,
    presets_dir: Path | None = None,
) -> tuple[bool, str, list[tuple[str, str]]]:
    """Validate and append a profile file path to the persisted HUD profile list."""
    p_str = str(Path(path))
    ok, err = validate_profile_file(p_str)
    existing = _read_profile_paths_from_prefs(presets_dir)
    if not ok:
        return False, err, [(Path(p_item).stem, p_item) for p_item in existing]

    key = _normalize_profile_key(p_str)
    existing_keys = {_normalize_profile_key(p_item) for p_item in existing}
    if key in existing_keys:
        return False, tr("Profil „{0}” znajduje się już na liście.", Path(p_str).stem), [
            (Path(p_item).stem, p_item) for p_item in existing
        ]

    updated = [*existing, p_str]
    _write_profile_paths_to_prefs(updated)
    return True, "", [(Path(p_item).stem, p_item) for p_item in updated]


def remove_saved_profile(
    path: str | Path,
    presets_dir: Path | None = None,
) -> tuple[bool, list[tuple[str, str]]]:
    """Remove a profile entry from the persisted list without deleting the file."""
    target_key = _normalize_profile_key(path)
    existing = _read_profile_paths_from_prefs(presets_dir)
    kept = [p_item for p_item in existing if _normalize_profile_key(p_item) != target_key]
    removed = len(kept) != len(existing)
    if removed:
        _write_profile_paths_to_prefs(kept)
    return removed, [(Path(p_item).stem, p_item) for p_item in kept]


def resolve_user_presets_dir() -> Path:
    """Return the writable user presets directory (honoring harness CONFIG_DIR isolation)."""
    from src.sc_h_env import sc_h_env
    config = (sc_h_env("CONFIG_DIR") or "").strip()
    if config:
        return Path(config) / "presets"
    from src.msix_runtime import get_user_presets_dir
    return get_user_presets_dir()


def list_user_presets(presets_dir: Path | None = None) -> list[tuple[str, str]]:
    """Return sorted (name, path) pairs for *.json preset files in the presets directory."""
    pdir = Path(presets_dir) if presets_dir is not None else resolve_user_presets_dir()
    if not pdir.is_dir():
        return []
    items: list[tuple[str, str]] = []
    try:
        for entry in pdir.iterdir():
            if not entry.is_file():
                continue
            if entry.suffix.lower() != ".json":
                continue
            if entry.name.lower() in ("def_layout.json", "active_layout.json"):
                continue
            items.append((entry.stem, str(entry)))
    except OSError:
        return []
    items.sort(key=lambda pair: (pair[0].casefold(), pair[0]))
    return items


class PresetMixin:
    def get_presets_dir(self) -> Path:
        """Zwraca katalog presetów użytkownika."""
        return resolve_user_presets_dir()

    def list_presets(self) -> list[tuple[str, str]]:
        """Zwraca uporządkowaną listę profili HUD (nazwa, ścieżka) dla paska kafelków."""
        return load_saved_profile_entries(self.get_presets_dir())

    def _emit_presets_changed(self) -> None:
        sigs = getattr(self, "signals", None)
        if sigs is not None and hasattr(sigs, "sig_presets_changed"):
            sigs.sig_presets_changed.emit(self.list_presets())

    def _apply_layout_font(self):
        """One effective font for Project, presets and native rendering."""
        family = self.layout.get("global", {}).get("font") or "Arial"
        self._global_font_family = family
        self.font_path = resolve_font_path(family)
        self.signals.sig_global_font_restored.emit(family)

    def _on_save_preset(self) -> None:
        """Zapisuje obecny układ do pliku JSON wybranego przez użytkownika (Save File Dialog)."""
        pdir = self.get_presets_dir()
        try:
            pdir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        initial_dir = str(pdir) if pdir.is_dir() else ""
        path, _ = QFileDialog.getSaveFileName(
            None, tr("Zapisz preset układu"), initial_dir,
            tr("JSON (*.json);;Wszystkie (*.*)"),
            options=QFileDialog.DontConfirmOverwrite,
        )
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".json")
        if target.exists():
            ans = QMessageBox.question(
                None,
                tr("Nadpisanie presetu"),
                tr("Preset „{0}” już istnieje. Czy go nadpisać?", target.stem),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                return
        try:
            from src.indicators.compositor import normalize_layout_for_save, sanitize_layout_for_json
            layout_copy = normalize_layout_for_save(self.layout)
            if hasattr(self, "_cut_regions") and self._cut_regions:
                layout_copy["cut_regions"] = self._cut_regions
            else:
                layout_copy.pop("cut_regions", None)
            # A HUD preset is reused across recordings; the telemetry sync
            # belongs to the project's material (src/telemetry_sync.py store).
            strip_sync_keys(layout_copy)
            layout_copy = sanitize_layout_for_json(layout_copy)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "w", encoding="utf-8") as f:
                json.dump(layout_copy, f, indent=2, ensure_ascii=False)
            self._layout_dirty = False
            print(f"[Preset] Zapisano profil HUD do {target}", flush=True)
            from src.export_paths import startup_preset_conflict
            warning = startup_preset_conflict(getattr(self, "_startup_preset_path", ""), str(target))
            if warning:
                print(f"[Preset] WARNING startup preset conflict: {getattr(self, '_startup_preset_path', '')}", flush=True)
                QMessageBox.warning(None, tr("Zapisz profil"), tr_text(warning))
        except Exception as e:
            self.signals.sig_error.emit(tr('Błąd zapisu presetu: {0}', f'{e}'))

    def _on_add_profile(self) -> None:
        """Dodaje istniejący plik profilu HUD do listy kafelków bez zmiany aktualnego układu."""
        initial_dir = ""
        try:
            from src.runtime_paths import get_app_root
            pdir = self.get_presets_dir()
            if pdir.is_dir():
                initial_dir = str(pdir)
            else:
                bundled_p = get_app_root() / "presets"
                if bundled_p.is_dir():
                    initial_dir = str(bundled_p)
        except Exception:
            pass
        path, _ = QFileDialog.getOpenFileName(
            None,
            tr("Dodaj profil HUD"),
            initial_dir,
            tr("JSON (*.json);;Wszystkie (*.*)"),
        )
        if not path:
            return
        ok, err = validate_profile_file(path)
        if not ok:
            self.signals.sig_error.emit(tr("Błąd wczytania presetu: {0}", err))
            return
        added, reason, entries = add_saved_profile(path, self.get_presets_dir())
        if added:
            print(f"[Preset] Dodano profil HUD do listy: {path}", flush=True)
            sigs = getattr(self, "signals", None)
            if sigs is not None and hasattr(sigs, "sig_presets_changed"):
                sigs.sig_presets_changed.emit(entries)
        elif reason:
            print(f"[Preset] Pominięto dodanie profilu HUD: {reason}", flush=True)

    def _load_preset_from_path(self, path: str | Path) -> bool:
        """Wczytuje układ ze wskazanego pliku JSON bez ponownego otwierania wideo czy telemetrii."""
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                loaded = json.load(f)
            if not isinstance(loaded, dict) or not isinstance(loaded.get("indicators"), dict):
                raise ValueError(tr("Nieprawidłowy format pliku"))
            old_map_cfg = (self.layout.get("indicators", {}) if isinstance(self.layout, dict) else {}).get("map", {})
            new_map_cfg = loaded.get("indicators", {}).get("map", {})
            old_map_sig = (
                bool(old_map_cfg.get("enabled", False)) if isinstance(old_map_cfg, dict) else False,
                str(old_map_cfg.get("provider", "")) if isinstance(old_map_cfg, dict) else "",
                str(old_map_cfg.get("style", "")) if isinstance(old_map_cfg, dict) else "",
                old_map_cfg.get("zoom") if isinstance(old_map_cfg, dict) else None,
                old_map_cfg.get("map_zoom") if isinstance(old_map_cfg, dict) else None,
            )
            new_map_sig = (
                bool(new_map_cfg.get("enabled", False)) if isinstance(new_map_cfg, dict) else False,
                str(new_map_cfg.get("provider", "")) if isinstance(new_map_cfg, dict) else "",
                str(new_map_cfg.get("style", "")) if isinstance(new_map_cfg, dict) else "",
                new_map_cfg.get("zoom") if isinstance(new_map_cfg, dict) else None,
                new_map_cfg.get("map_zoom") if isinstance(new_map_cfg, dict) else None,
            )
            map_changed = old_map_sig != new_map_sig
            self._clear_caches()
            normalize_indicator_decimal_defaults(loaded)
            from src.indicators.gauge import migrate_layout_compass_geometry
            migrate_layout_compass_geometry(loaded)
            # Older presets may carry telemetry_sync_*: ignore them and keep
            # the sync of the material currently loaded.
            strip_sync_keys(loaded)
            self.layout = loaded
            self._apply_layout_font()
            if hasattr(self, "_mirror_sync_to_layout"):
                self._mirror_sync_to_layout(self._sync_state)
            self._apply_global_chart_preferences()
            self._user_preset_path = str(path)
            if self.layout_mgr:
                self.layout_mgr.layout = self.layout
            self._selected_stream_key = ""
            self.indicator_bboxes.clear()
            self.signals.sig_properties_ready.emit("", [], {})
            # Odśwież strumienie danych – DataStreamBar musi się zaktualizować
            if self.telemetry:
                self.fit_ext_fields = []
                if self.telemetry.fit_data:
                    fit_keys = self.telemetry.register_fit_fields(
                        self.layout, BUILTIN_FIELDS,
                    )
                    self.fit_ext_fields = list(fit_keys)
                from src.indicators.availability import compute_indicator_availability, log_indicator_availability
                avail = compute_indicator_availability(self.layout, telemetry=self.telemetry)
                self.layout["_indicator_availability"] = {k: v[0] for k, v in avail.items()}
                log_indicator_availability(avail)
                streams = self._discover_data_streams()
                self.signals.sig_data_streams_ready.emit(streams)
            if map_changed:
                if hasattr(self, "_map_preload_provider_switch"):
                    from src.gui.qt._mixins.project_mixin import _map_provider_from_layout
                    self._map_preload_provider_switch(_map_provider_from_layout(self.layout))
                if hasattr(self, "_trigger_map_background_prefetch"):
                    try:
                        self._trigger_map_background_prefetch(reason="load_preset")
                    except Exception:
                        pass
            render_tab = getattr(getattr(self, "ui", None), "render_tab", None) or getattr(getattr(self, "ui", None), "_render_tab", None) or getattr(self, "render_tab", None) or getattr(self, "_render_tab", None)
            if render_tab is not None and hasattr(render_tab, "apply_export_settings"):
                render_tab.apply_export_settings(self.layout.get("export_settings", {}))
            provider = getattr(self, "_prepared_hud_provider", None)
            from src.ffmpeg.intel_native_exporter import is_hud_provider_reusable, intel_hud_data_layout
            current_data_layout = intel_hud_data_layout(dict(self.layout,
                cut_regions=list(getattr(self, "_cut_regions", []) or [])))
            if provider is not None and is_hud_provider_reusable(provider, current_data_layout):
                provider.data_layout = current_data_layout
                self._clear_caches(clear_telemetry=False)
                print(f"[Preset] DATA_REUSED: wczytany preset jest zgodny z przygotowanymi danymi telemetrii", flush=True)
            else:
                self._clear_caches(clear_telemetry=True)
            self._render_preview()
            print(f"[Preset] Wczytano preset użytkownika z {path} (plik chroniony przed autosave)", flush=True)
            return True
        except Exception as e:
            self.signals.sig_error.emit(tr('Błąd wczytania presetu: {0}', f'{e}'))
            return False

    def _on_preset_load_requested(self, path_str: str) -> None:
        """Pytanie o potwierdzenie i wczytanie profilu HUD z paska profili."""
        target = Path(path_str)
        if not target.is_file():
            ans = QMessageBox.question(
                None,
                tr("Brakujący plik profilu"),
                tr(
                    "Plik profilu nie istnieje lub został przeniesiony:\n{0}\n\nCzy usunąć ten wpis z listy profili?",
                    str(target),
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if ans == QMessageBox.Yes:
                _, entries = remove_saved_profile(target, self.get_presets_dir())
                sigs = getattr(self, "signals", None)
                if sigs is not None and hasattr(sigs, "sig_presets_changed"):
                    sigs.sig_presets_changed.emit(entries)
            return
        ok, err = validate_profile_file(target)
        if not ok:
            self.signals.sig_error.emit(tr("Błąd wczytania presetu: {0}", err))
            return
        ans = QMessageBox.question(
            None,
            tr("Wczytaj profil HUD"),
            tr("Czy wczytać profil „{0}” i zastąpić aktualny układ HUD?", target.stem),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self._load_preset_from_path(target)

    def _on_preset_delete_requested(self, path_str: str) -> None:
        """Usuwa wyłącznie wpis z listy profili bez usuwania pliku z dysku."""
        removed, entries = remove_saved_profile(path_str, self.get_presets_dir())
        if removed:
            print(f"[Preset] Usunięto profil z listy (plik zachowany): {path_str}", flush=True)
            sigs = getattr(self, "signals", None)
            if sigs is not None and hasattr(sigs, "sig_presets_changed"):
                sigs.sig_presets_changed.emit(entries)

    def _on_load_preset(self) -> None:
        """Wczytuje układ z pliku JSON (Import / Open File Dialog) i odświeża podgląd."""
        initial_dir = ""
        try:
            from src.runtime_paths import get_app_root
            pdir = self.get_presets_dir()
            if pdir.is_dir() and any(pdir.glob("*.json")):
                initial_dir = str(pdir)
            else:
                bundled_p = get_app_root() / "presets"
                if bundled_p.is_dir():
                    initial_dir = str(bundled_p)
        except Exception:
            pass
        path, _ = QFileDialog.getOpenFileName(
            None, tr("Wczytaj preset układu"), initial_dir,
            tr("JSON (*.json);;Wszystkie (*.*)"),
        )
        if not path:
            return
        self._load_preset_from_path(path)

    def _on_property_changed(
        self, stream_key: str, field_name: str, value: Any,
    ) -> None:
        """Użytkownik zmienił wartość pola właściwości."""
        cfg = self.layout.get("indicators", {}).get(stream_key)
        if cfg is None:
            return

        # Konwertuj typy dla bool
        if isinstance(value, bool):
            pass
        elif field_name in ("enabled", "show_value", "show_range_labels"):
            value = bool(value)

        old_form = cfg.get("form", "text")
        cfg[field_name] = value

        # Keep Lean indicator semantic field aligned with axis/source selection,
        # and update any unavailability status notice in PropertyEditor.
        if stream_key == "lean_indicator" or cfg.get("form") == "lean":
            if field_name in ("axis", "source"):
                lsrc = str(cfg.get("source", "gyro")).strip().lower()
                if lsrc == "gyro":
                    ax = str(cfg.get("axis", "y")).strip().lower()
                    cfg["field"] = f"lean_roll_{ax if ax in ('x', 'y', 'z') else 'y'}"
                elif lsrc.startswith("raw_gyro"):
                    cfg["field"] = lsrc
                elif lsrc == "grade":
                    cfg["field"] = "slope"
                if getattr(self, "telemetry", None) is not None and hasattr(self.telemetry, "lean_axis_status"):
                    _ok, _msg = self.telemetry.lean_axis_status(cfg)
                    ui = getattr(self, "ui", None)
                    ptab = getattr(ui, "_project_tab", None) if ui is not None else None
                    pedit = getattr(ptab, "property_editor", None) if ptab is not None else None
                    if pedit is not None and hasattr(pedit, "update_lean_status"):
                        pedit.update_lean_status("" if _ok else _msg)

        # "Rozmiar" (size) i "Size" (font_size) są zsynchronizowane tylko dla
        # forma "text". Dla gauge/chart/bar itd. size = wymiary, font_size =
        # czcionka — muszą być niezależne (patrz _sync_size_font_fields).
        _sync_size_font_fields(cfg, field_name)

        # Jeśli zmieniono formę, pole semantyczne lub styl bara — wyślij nowy schemat
        if (
            (field_name == "form" and value != old_form)
            or (field_name == "field")
            or (field_name == "bar_style" and cfg.get("form") in ("bar", "segment_bar"))
            or (field_name == "chart_time_scope" and cfg.get("form") == "chart")
        ):
            from src.telemetry_resolver import is_integer_only_field
            if is_integer_only_field(stream_key, cfg):
                cfg.pop("decimals", None)
                cfg.pop("decimal_places", None)
            schema = get_schema_for_indicator(
                stream_key,
                cfg.get("form", "text"),
                bar_style=cfg.get("bar_style", "ruler"),
                chart_time_scope=cfg.get("chart_time_scope", "activity"),
                cfg=cfg,
            )
            self.signals.sig_properties_ready.emit(stream_key, schema, dict(cfg))

        # Synchronizuj layout_mgr
        if self.layout_mgr:
            self.layout_mgr.layout = self.layout

        # Inwalidacja cache: rozdzielenie zasobów graficznych od telemetrii
        from src.ffmpeg.intel_native_exporter import _is_visual_only_key, is_hud_provider_compatible, is_hud_provider_reusable, intel_hud_data_layout
        if _is_visual_only_key(field_name):
            print(f"[HUD DATA] VISUAL_ONLY: zmiana właściwości {stream_key}.{field_name}", flush=True)
            self._clear_caches(clear_telemetry=False)
        else:
            current_data_layout = intel_hud_data_layout(dict(self.layout,
                cut_regions=list(getattr(self, "_cut_regions", []) or [])))
            provider = getattr(self, "_prepared_hud_provider", None)
            if provider is not None and is_hud_provider_reusable(provider, current_data_layout):
                print(f"[HUD DATA] DATA_REUSED: właściwość {stream_key}.{field_name} nie wymaga przebudowy danych", flush=True)
                provider.data_layout = current_data_layout
                self._clear_caches(clear_telemetry=False)
            elif provider is not None and is_hud_provider_compatible(provider, current_data_layout):
                # Source switch (FIT/GPX/GPMF): readiness derives a provider bound to the new
                # sources from the prepared one (src/hud_source_rebind.py), no full recompute.
                print(f"[HUD DATA] DATA_REBIND: właściwość {stream_key}.{field_name} zmienia powiązanie źródła danych", flush=True)
                self._clear_caches(clear_telemetry=True)
            else:
                print(f"[HUD DATA] DATA_REBUILD: zmiana właściwości {stream_key}.{field_name} wymaga przebudowy danych", flush=True)
                self._clear_caches(clear_telemetry=True)

        # Map provider/style switch (ETAP MAP PRELOAD): reuse the same
        # MapContext geometry, restart the overview preload for the new
        # provider (Standard → Satellite).  FIT/GPS is NOT re-parsed; the
        # generation bump guarantees a stale job cannot overwrite the new one.
        if field_name in ("map_style", "map_tile_source") and stream_key == "track_map":
            try:
                if hasattr(self, "_map_preload_provider_switch"):
                    self._map_preload_provider_switch(str(value))
            except Exception:
                pass

        if stream_key == "track_map" and field_name in ("map_style", "map_tile_source", "zoom", "source", "gps_source", "map_orientation", "enabled", "map_resolution_scale", "map_geometry_version"):
            try:
                if hasattr(self, "_trigger_map_background_prefetch"):
                    self._trigger_map_background_prefetch(reason=f"prop_{field_name}")
            except Exception:
                pass

        # Oznacz układ w RAM jako zmodyfikowany
        self._layout_dirty = True

        # Zapisz bieżący stan sesji do AppData (nigdy obok materiału wideo)
        self._save_session_layout()

        # Odśwież podgląd
        self._render_preview()

    def get_session_layout_path(self) -> Path:
        """Zwraca ścieżkę do roboczego layoutu sesji w AppData."""
        from src.sc_h_env import sc_h_env; config = sc_h_env("CONFIG_DIR")
        if config:
            d = Path(config) / "session"
        else:
            from src.msix_runtime import get_user_session_dir
            d = get_user_session_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d / "active_layout.json"

    def get_project_layout_path(self) -> Optional[Path]:
        """Zwraca ścieżkę do roboczego layoutu sesji w AppData (zastąpiło zaśmiecające sidecary)."""
        return self.get_session_layout_path()

    def _save_session_layout(self) -> Optional[Path]:
        """Zapisuje stan roboczy layoutu w katalogu aplikacji (%LOCALAPPDATA%\\SportCamHUD\\session\\).

        NIGDY nie tworzy ani nie modyfikuje plików w katalogu z materiałami wideo!
        """
        try:
            from src.indicators.compositor import normalize_layout_for_save, sanitize_layout_for_json
            saved = normalize_layout_for_save(self.layout)
            # P0-FIX: cut_regions are runtime IN/OUT state managed by RenderTab
            # per-session and must NOT be persisted to the sidecar layout.
            # Serializing them poisons subsequent sessions: scrubbing is locked
            # to the previously-set range and render is capped at that duration.
            saved.pop("cut_regions", None)

            render_tab = getattr(getattr(self, "ui", None), "render_tab", None) or getattr(getattr(self, "ui", None), "_render_tab", None) or getattr(self, "render_tab", None) or getattr(self, "_render_tab", None)
            if render_tab is not None:
                exp = saved.setdefault("export_settings", {})
                if hasattr(render_tab, "cmb_nvidia_backend"):
                    exp["nvidia_backend"] = render_tab.cmb_nvidia_backend.currentData()
                if hasattr(render_tab, "cmb_nvidia_codec"):
                    exp["codec"] = render_tab.cmb_nvidia_codec.currentText()
                if hasattr(render_tab, "cmb_intel_codec"):
                    exp["intel_codec"] = render_tab.cmb_intel_codec.currentData()
                if hasattr(render_tab, "cmb_generic_adapter"):
                    exp["generic_adapter"] = render_tab.cmb_generic_adapter.currentData() or "auto"
                if hasattr(render_tab, "get_encoder_profile"):
                    exp["encoder_profile"] = render_tab.get_encoder_profile().value
                elif hasattr(render_tab, "cmb_encoder_profile"):
                    exp["encoder_profile"] = render_tab.cmb_encoder_profile.currentData()
                if hasattr(render_tab, "cmb_nvidia_quality"):
                    exp["quality_profile"] = render_tab.cmb_nvidia_quality.currentData() or render_tab.cmb_nvidia_quality.currentText()
                if hasattr(render_tab, "edit_bitrate"):
                    exp["bitrate"] = render_tab.edit_bitrate.text().strip()
                if hasattr(render_tab, "cmb_cpu_profile"):
                    exp["cpu_profile"] = render_tab.cmb_cpu_profile.currentData()
                if hasattr(render_tab, "cmb_cpu_rate_mode"):
                    exp["cpu_rate_mode"] = render_tab.cmb_cpu_rate_mode.currentData()
                if hasattr(render_tab, "chk_compression_analysis"):
                    exp["compression_analysis"] = render_tab.chk_compression_analysis.isChecked()
                if hasattr(render_tab, "chk_original_gpmf"):
                    exp["preserve_original_gpmf"] = render_tab.chk_original_gpmf.isChecked()

            saved = sanitize_layout_for_json(saved)
            sess_path = self.get_session_layout_path()
            tmp = sess_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, sess_path)
            return sess_path
        except Exception as e:
            print(f"[SessionLayout] Błąd zapisu layoutu sesji: {e}", flush=True)
            return None

    def _save_project_layout(self) -> Optional[Path]:
        """Kompatybilność wsteczna: przekierowuje do bezpiecznego zapisu sesji w AppData."""
        return self._save_session_layout()

    def _save_current_layout_to_default(self) -> None:
        """Trwały zapis całego stanu układu (wszystkie wskaźniki, per-indicator font, icon, pozycje) do def_layout.json."""
        try:
            base = getattr(self, "base_dir", None)
            if not base:
                return
            from src.indicators.compositor import normalize_layout_for_save, sanitize_layout_for_json
            def_layout = default_layout_path(base)
            self._startup_preset_path = ""
            self.layout["_startup_preset"] = ""
            saved = normalize_layout_for_save(self.layout)
            saved["_startup_preset"] = ""
            # P0-FIX: same as _save_project_layout — do not persist runtime
            # IN/OUT cut_regions to the global default layout.
            saved.pop("cut_regions", None)
            strip_sync_keys(saved)

            # Persystuj globalny font oraz outline
            font_family = getattr(self, "_global_font_family", "") or ""
            if font_family:
                saved.setdefault("global", {})["font"] = font_family
            elif def_layout.exists():
                try:
                    existing = json.loads(def_layout.read_text(encoding="utf-8"))
                    if "font" in existing.get("global", {}):
                        saved.setdefault("global", {})["font"] = existing["global"]["font"]
                except Exception:
                    pass

            text_outline = self.layout.get("global", {}).get("text_outline")
            if text_outline is not None:
                saved.setdefault("global", {})["text_outline"] = text_outline

            amd_mode = getattr(self, "amd_decode_mode", "gpu") or "gpu"
            saved.setdefault("global", {})["amd_decode_mode"] = amd_mode
            amd_codec_val = getattr(self, "amd_codec", "hevc") or "hevc"
            saved.setdefault("global", {})["amd_codec"] = amd_codec_val
            amd_quality = getattr(self, "amd_encoder_quality", "FAST") or "FAST"
            saved.setdefault("global", {})["amd_encoder_quality"] = amd_quality
            saved.setdefault("global", {})["amd_hdr_mode"] = getattr(self, "amd_hdr_mode", "preserve_hlg") or "preserve_hlg"
            saved.setdefault("global", {})["render_mode"] = getattr(self, "render_mode", "gpu") or "gpu"
            integrations_cfg = self.layout.get("integrations")
            if integrations_cfg:
                saved["integrations"] = dict(integrations_cfg)

            saved = sanitize_layout_for_json(saved)
            with open(def_layout, "w", encoding="utf-8") as f:
                json.dump(saved, f, indent=2, ensure_ascii=False)
            self._layout_dirty = False
            print(f"[Layout] Zapisano aktualny layout do {def_layout} (wskaźników: {len(saved.get('indicators', {}))})", flush=True)
        except Exception as e:
            print(f"[Layout] Błąd zapisu do def_layout.json: {e}", flush=True)

    def _save_global_settings_to_default(self) -> None:
        """Persystuje aktualny layout i globalne ustawienia do def_layout.json."""
        self._save_current_layout_to_default()

    def _apply_global_chart_preferences(self) -> None:
        """Nałóż globalne „Pomiń pauzy” na bieżący layout (po wczytaniu projektu/presetu)."""
        if isinstance(getattr(self, "layout", None), dict) and hasattr(self, "charts_skip_pauses"):
            self.layout["charts_skip_pauses"] = bool(self.charts_skip_pauses)

    def _on_save_global_settings(self) -> None:
        """Jawny zapis aktualnego całego layoutu (wszystkie wskaźniki, właściwości, fonty) do def_layout.json."""
        self._save_current_layout_to_default()
        print("[Settings] Zapisano cały układ użytkownika do def_layout.json", flush=True)

    def _on_settings_changed(self, name: str, value: Any) -> None:
        if name == "threads":
            self.render_threads = int(value)
        elif name == "amd_decode_mode":
            self.amd_decode_mode = str(value).lower()
        elif name == "amd_codec":
            self.amd_codec = str(value).lower()
        elif name == "amd_encoder_quality":
            self.amd_encoder_quality = str(value).upper()
        elif name == "amd_hdr_mode":
            from src.ffmpeg.hdr_color import normalize_hdr_mode
            self.amd_hdr_mode = normalize_hdr_mode(value)
        elif name == "render_mode":
            self.render_mode = str(value).lower()
        elif name == "font":
            family = str(value)
            self._global_font_family = family
            self.layout.setdefault("global", {})["font"] = family
            self.font_path = resolve_font_path(family)
            FONT_CACHE.clear()
            # Wyczyść statyczny cache tarcz gauge (klucz zawiera font_path)
            if _STATIC_CACHE is not None:
                _STATIC_CACHE.clear()
            self._clear_caches()
            self._render_preview()
        elif name == "outline":
            self.layout.setdefault("global", {})["text_outline"] = int(value)
            self._render_preview()
        elif name == "charts_skip_pauses":
            self.charts_skip_pauses = bool(value)
            self.layout["charts_skip_pauses"] = bool(value)
            self._chart_data_cache = None
            self._render_preview()
        elif name in ("export_logging_enabled", "amd_export_logging_enabled"):
            self.export_logging_enabled = bool(value)
            self.amd_export_logging_enabled = bool(value)
        elif name == "project_load_logging_enabled":
            self.project_load_logging_enabled = bool(value)
        elif name == "startup_preset":
            # Trwały zapis robi zielony „Zapisz ustawienia” (app_preferences.json);
            # tutaj wyłącznie stan w pamięci, bez zapisu def_layout.json.
            self._startup_preset_path = str(value) if value else ""
            self.layout["_startup_preset"] = self._startup_preset_path
        elif name in ("auto_activity_source", "garmin_username", "strava_client_id"):
            self.layout.setdefault("integrations", {})[name] = str(value)
            self._layout_dirty = True
            try:
                def_layout = default_layout_path(self.base_dir)
                if def_layout.exists():
                    data = json.loads(def_layout.read_text(encoding="utf-8"))
                else:
                    data = {}
                data.setdefault("integrations", {})[name] = str(value)
                with open(def_layout, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
            except Exception:
                pass
