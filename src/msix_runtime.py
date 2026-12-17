"""Windows MSIX package identity detection, Store writable paths, and safe migration.

When SportCamHUD runs unpackaged (GitHub EXE, Portable ZIP, or source checkout),
all existing user-data paths and AutoUpdate behavior remain unchanged.
When SportCamHUD runs inside a packaged Microsoft Store MSIX container
(detected via Windows GetCurrentPackageFullName), writable state is stored in
Store-isolated user directories and the read-only package install directory is
never written to.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_MIGRATION_LOCK = threading.Lock()
_MIGRATION_DONE_FOR_ROOT: set[str] = set()

_ERROR_INSUFFICIENT_BUFFER = 122
_APPMODEL_ERROR_NO_PACKAGE = 15700


def get_current_package_full_name() -> str:
    """Return the Windows MSIX PackageFullName for this process, or '' if unpackaged."""
    if sys.platform != "win32":
        return ""
    try:
        kernel32 = ctypes.windll.kernel32
        fn = getattr(kernel32, "GetCurrentPackageFullName", None)
        if fn is None:
            return ""
        length = ctypes.c_uint32(0)
        rc = int(fn(ctypes.byref(length), None))
        if rc == _APPMODEL_ERROR_NO_PACKAGE or length.value <= 1:
            return ""
        if rc not in (0, _ERROR_INSUFFICIENT_BUFFER):
            return ""
        buf = ctypes.create_unicode_buffer(int(length.value))
        rc2 = int(fn(ctypes.byref(length), buf))
        if rc2 != 0:
            return ""
        return str(buf.value or "").strip()
    except Exception:
        return ""


def get_current_package_family_name() -> str:
    """Return the Windows MSIX PackageFamilyName for this process, or '' if unpackaged."""
    if sys.platform != "win32":
        return ""
    try:
        kernel32 = ctypes.windll.kernel32
        fn = getattr(kernel32, "GetCurrentPackageFamilyName", None)
        if fn is None:
            return ""
        length = ctypes.c_uint32(0)
        rc = int(fn(ctypes.byref(length), None))
        if rc == _APPMODEL_ERROR_NO_PACKAGE or length.value <= 1:
            return ""
        if rc not in (0, _ERROR_INSUFFICIENT_BUFFER):
            return ""
        buf = ctypes.create_unicode_buffer(int(length.value))
        rc2 = int(fn(ctypes.byref(length), buf))
        if rc2 != 0:
            return ""
        return str(buf.value or "").strip()
    except Exception:
        return ""


def is_msix_packaged() -> bool:
    """Return True if the process is running with real Windows MSIX package identity."""
    return bool(get_current_package_full_name())


def get_distribution_channel() -> str:
    """Return 'microsoft_store' when MSIX packaged, else 'github'."""
    return "microsoft_store" if is_msix_packaged() else "github"


def _roaming_base() -> Path:
    return Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))


def _local_base() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))


def get_user_roaming_dir(*, packaged: bool | None = None) -> Path:
    """Return roaming user data directory (Store-isolated when MSIX packaged)."""
    pkg = is_msix_packaged() if packaged is None else bool(packaged)
    root = _roaming_base() / "SportCamHUD"
    return (root / "Store") if pkg else root


def get_user_local_dir(*, packaged: bool | None = None) -> Path:
    """Return local user data directory (Store-isolated when MSIX packaged)."""
    pkg = is_msix_packaged() if packaged is None else bool(packaged)
    root = _local_base() / "SportCamHUD"
    return (root / "Store") if pkg else root


def get_user_config_dir(*, packaged: bool | None = None) -> Path:
    """Return writable config directory for active layout in MSIX mode."""
    return get_user_local_dir(packaged=packaged) / "config"


def get_user_presets_dir(*, packaged: bool | None = None) -> Path:
    """Return writable user presets directory."""
    return get_user_local_dir(packaged=packaged) / "presets"


def get_user_session_dir(*, packaged: bool | None = None) -> Path:
    """Return session state directory (active_layout.json, telemetry_sync.json)."""
    return get_user_local_dir(packaged=packaged) / "session"


def get_user_cache_dir(*, packaged: bool | None = None) -> Path:
    """Return writable cache directory (honors SC_H_CACHE_ROOT / TELEM_CACHE_ROOT)."""
    from src.sc_h_env import sc_h_env

    env_root = (sc_h_env("CACHE_ROOT") or "").strip()
    if env_root:
        return Path(env_root)
    return get_user_local_dir(packaged=packaged) / "cache"


def get_user_logs_dir(*, packaged: bool | None = None) -> Path:
    """Return writable logs directory."""
    return get_user_local_dir(packaged=packaged) / "logs"


def get_user_temp_dir(*, packaged: bool | None = None) -> Path:
    """Return writable temporary directory."""
    pkg = is_msix_packaged() if packaged is None else bool(packaged)
    if pkg:
        d = get_user_local_dir(packaged=True) / "temp"
        d.mkdir(parents=True, exist_ok=True)
        return d
    return Path(tempfile.gettempdir())


def _has_active_map_tile_cache(cache_dir: Path) -> bool:
    """Return True when ``cache_dir`` holds an existing SQLite DB or cached tiles."""
    try:
        if (cache_dir / "tilecache.sqlite").is_file():
            return True
        if cache_dir.is_dir():
            return any(cache_dir.iterdir())
    except OSError:
        pass
    return False


def get_default_map_tile_cache_dir(*, packaged: bool | None = None) -> Path:
    """Return default map tile cache directory (isolated in Store MSIX).

    Unpackaged installs prefer ``~/.sc_h_map_tiles``, while preserving an
    existing active ``~/.telem_map_tiles`` cache without moving, copying,
    deleting, or triggering re-downloads.
    """
    pkg = is_msix_packaged() if packaged is None else bool(packaged)
    if pkg:
        return (get_user_cache_dir(packaged=True) / "map_tiles").resolve()
    home = Path.home()
    preferred = (home / ".sc_h_map_tiles").resolve()
    legacy = (home / ".telem_map_tiles").resolve()
    if (preferred / "tilecache.sqlite").is_file():
        return preferred
    if _has_active_map_tile_cache(legacy):
        return legacy
    return preferred


def _sha256_bytes(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _copy_if_missing(src: Path, dst: Path) -> bool:
    if not src.is_file() or dst.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    try:
        shutil.copy2(src, tmp)
        os.link(tmp, dst)
        return True
    except FileExistsError:
        return False
    finally:
        tmp.unlink(missing_ok=True)


def _atomic_write_json(dst: Path, data: Any) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.link(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _atomic_replace_json(dst: Path, data: Any) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def ensure_user_layout(bundled_app_root: Path | None = None, *, packaged: bool | None = None) -> Path:
    """Ensure active user def_layout.json exists in writable per-user config dir."""
    from src.runtime_paths import get_app_root

    app_root = Path(bundled_app_root) if bundled_app_root is not None else get_app_root()
    user_layout = get_user_config_dir(packaged=packaged) / "def_layout.json"
    if not user_layout.exists():
        bundled = app_root / "def_layout.json"
        if bundled.is_file():
            try:
                _copy_if_missing(bundled, user_layout)
            except OSError:
                pass
    return user_layout


def ensure_msix_user_layout(bundled_app_root: Path | None = None) -> Path:
    """Ensure Store user def_layout.json exists in writable user config dir."""
    return ensure_user_layout(bundled_app_root, packaged=True)


def ensure_unpackaged_user_layout(bundled_app_root: Path | None = None) -> Path:
    """Ensure unpackaged user def_layout.json exists in %LOCALAPPDATA%/SportCamHUD/config."""
    return ensure_user_layout(bundled_app_root, packaged=False)


def migrate_github_user_data_to_store(
    *,
    bundled_app_root: Path | None = None,
    github_roaming_dir: Path | None = None,
    github_local_dir: Path | None = None,
    github_install_dir: Path | None = None,
    store_roaming_dir: Path | None = None,
    store_local_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """One-time, non-destructive migration of settings/layouts/presets from GitHub install to Store.

    Source files from the GitHub installation are NEVER modified or deleted.
    Existing Store files are NEVER overwritten.
    """
    if not force and not is_msix_packaged():
        return {"skipped": "unpackaged"}

    from src.runtime_paths import get_app_root

    app_root = Path(bundled_app_root) if bundled_app_root is not None else get_app_root()
    gh_roaming = github_roaming_dir or (_roaming_base() / "SportCamHUD")
    gh_local = github_local_dir or (_local_base() / "SportCamHUD")
    gh_install = github_install_dir or (_local_base() / "Programs" / "SportCamHUD")

    st_roaming = store_roaming_dir or get_user_roaming_dir(packaged=True)
    st_local = store_local_dir or get_user_local_dir(packaged=True)
    st_config = st_local / "config"
    st_presets = st_local / "presets"
    st_session = st_local / "session"
    marker = st_local / ".migrated_from_github_v2.json"
    profiles_marker = st_local / ".migrated_hud_profiles_v1.json"
    bundled_presets = app_root / "presets"
    gh_prefs = gh_roaming / "app_preferences.json"
    st_prefs = st_roaming / "app_preferences.json"

    roots = (gh_local, gh_install, gh_roaming)
    extensions = {".ttf", ".otf", ".ttc", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".bmp", ".ico"}

    def relocate(value):
        if isinstance(value, dict):
            return {k: relocate(v) for k, v in value.items()}
        if isinstance(value, list):
            return [relocate(v) for v in value]
        if isinstance(value, str) and Path(value).suffix.lower() in extensions:
            path = Path(value)
            for root in roots:
                candidate = (root / path).resolve()
                if candidate.is_relative_to(root.resolve()) and candidate.is_file():
                    destination = st_local / candidate.relative_to(root.resolve())
                    _copy_if_missing(candidate, destination)
                    return str(destination)
            if not path.is_absolute() and ".." not in path.parts:
                for folder in ("fonts", "wzor"):
                    dest = st_local / folder / path
                    if dest.is_file():
                        return str(dest)
        return value

    def copy_document(source, dest):
        if dest.exists() or not source.is_file():
            return False
        try:
            data = json.loads(source.read_text(encoding="utf-8-sig"))
        except ValueError:
            return _copy_if_missing(source, dest)
        updated = relocate(data)
        if updated == data:
            return _copy_if_missing(source, dest)
        _atomic_write_json(dest, updated)
        return True

    def migrate_hud_profiles_list(raw_profiles: list[Any]) -> list[str]:
        migrated_profiles: list[str] = []
        preset_dirs = tuple(d.resolve(strict=False) for d in (gh_local / "presets", gh_install / "presets"))
        for item in raw_profiles:
            item_str = str(item or "").strip()
            if not item_str:
                continue
            try:
                item_path = Path(item_str)
                item_resolved = item_path.resolve(strict=False)
                if any(item_resolved.is_relative_to(d) for d in preset_dirs):
                    migrated_p = st_presets / item_path.name
                    bundled_p = bundled_presets / item_path.name
                    if migrated_p.is_file():
                        item_str = str(migrated_p)
                    elif bundled_p.is_file() and (
                        not item_path.is_file() or _sha256_bytes(item_path) == _sha256_bytes(bundled_p)
                    ):
                        item_str = str(bundled_p)
                    elif item_path.is_file():
                        copy_document(item_path, migrated_p)
                        if migrated_p.is_file():
                            item_str = str(migrated_p)
            except Exception:
                pass
            migrated_profiles.append(item_str)
        return relocate(migrated_profiles)

    root_key = str(st_local.resolve())
    with _MIGRATION_LOCK:
        if not force and root_key in _MIGRATION_DONE_FOR_ROOT:
            return {"skipped": "already_checked_in_process"}
        if marker.is_file():
            # Incremental 1.19.2 migration: if v2 already ran earlier without hud_profiles,
            # copy only missing hud_profiles without overwriting any existing Store preferences.
            if not profiles_marker.is_file() and gh_prefs.is_file():
                try:
                    st_data: dict[str, Any] = {}
                    if st_prefs.is_file():
                        loaded_st = json.loads(st_prefs.read_text(encoding="utf-8-sig"))
                        if isinstance(loaded_st, dict):
                            st_data = loaded_st
                    if "hud_profiles" not in st_data:
                        gh_data = json.loads(gh_prefs.read_text(encoding="utf-8-sig"))
                        if isinstance(gh_data, dict) and isinstance(gh_data.get("hud_profiles"), list):
                            migrated_hp = migrate_hud_profiles_list(gh_data["hud_profiles"])
                            merged = dict(st_data)
                            merged["hud_profiles"] = migrated_hp
                            _atomic_replace_json(st_prefs, merged)
                            try:
                                _atomic_replace_json(
                                    profiles_marker,
                                    {
                                        "migrated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                        "package_full_name": get_current_package_full_name(),
                                        "count": len(migrated_hp),
                                    },
                                )
                            except OSError:
                                pass
                            _MIGRATION_DONE_FOR_ROOT.add(root_key)
                            return {
                                "migrated_incremental": ["hud_profiles"],
                                "marker": str(marker),
                                "profiles_marker": str(profiles_marker),
                            }
                except (ValueError, OSError):
                    pass
            _MIGRATION_DONE_FOR_ROOT.add(root_key)
            return {"skipped": "marker_exists", "marker": str(marker)}

        copied: list[str] = []
        presets_copied: list[str] = []

        for root in roots:
            for folder in ("fonts", "wzor"):
                for asset in (root / folder).rglob("*"):
                    if asset.suffix.lower() in extensions and asset.resolve().is_relative_to(root.resolve()):
                        _copy_if_missing(asset, st_local / asset.relative_to(root))

        # Use a consistent snapshot, never copy a live SQLite database directly.
        cache = get_default_map_tile_cache_dir(packaged=False) / "tilecache.sqlite"
        target = st_local / "cache" / "map_tiles" / cache.name
        if cache.is_file() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                snapshot = Path(tmp) / cache.name
                try:
                    with closing(sqlite3.connect(cache.as_uri() + "?mode=ro", uri=True)) as db:
                        db.execute("SELECT provider,service,version,user_context,style,z,x,y,data,"
                                   "cached_at,expires_at,etag,last_modified FROM tiles LIMIT 0")
                        with closing(sqlite3.connect(snapshot)) as out:
                            db.backup(out)
                            valid = out.execute("PRAGMA quick_check").fetchone() == ("ok",)
                    if valid and _copy_if_missing(snapshot, target):
                        copied.append("cache/map_tiles/tilecache.sqlite")
                except sqlite3.DatabaseError:
                    pass  # Optional, incompatible or unavailable cache.

        # 1. Copy user-added or modified presets from unpackaged user presets/ and legacy install presets/
        for src_presets_dir in (gh_local / "presets", gh_install / "presets"):
            if src_presets_dir.is_dir():
                for src_preset in sorted(src_presets_dir.glob("*.json")):
                    bundled_cand = bundled_presets / src_preset.name
                    is_customized = not bundled_cand.is_file()
                    if not is_customized:
                        try:
                            is_customized = _sha256_bytes(src_preset) != _sha256_bytes(bundled_cand)
                        except OSError:
                            is_customized = False
                    if is_customized:
                        dst_preset = st_presets / src_preset.name
                        if copy_document(src_preset, dst_preset):
                            presets_copied.append(src_preset.name)

        # 2. Active def_layout.json (prefer unpackaged user config, then legacy GitHub install, else bundled default)
        st_def_layout = st_config / "def_layout.json"
        if not st_def_layout.exists():
            gh_user_def = gh_local / "config" / "def_layout.json"
            gh_def = gh_install / "def_layout.json"
            if gh_user_def.is_file():
                if copy_document(gh_user_def, st_def_layout):
                    copied.append("def_layout.json (github-user)")
            elif gh_def.is_file():
                if copy_document(gh_def, st_def_layout):
                    copied.append("def_layout.json (github)")
            else:
                bundled_def = app_root / "def_layout.json"
                if bundled_def.is_file() and copy_document(bundled_def, st_def_layout):
                    copied.append("def_layout.json (bundled)")

        # 3. app_preferences.json (strip GitHub-specific update state & rewrite internal preset/tile paths)
        if gh_prefs.is_file() and not st_prefs.exists():
            try:
                prefs = json.loads(gh_prefs.read_text(encoding="utf-8-sig"))
                if isinstance(prefs, dict):
                    cleaned = dict(prefs)
                    for k in (
                        "auto_update_enabled",
                        "auto_update_last_check_utc",
                        "auto_update_last_status",
                        "auto_update_last_error",
                        "auto_update_last_available_version",
                    ):
                        cleaned.pop(k, None)
                    sp = str(cleaned.get("startup_preset") or "").strip()
                    if sp:
                        try:
                            sp_path = Path(sp)
                            if any(sp_path.is_relative_to(d) for d in (gh_local / "presets", gh_install / "presets")):
                                migrated_p = st_presets / sp_path.name
                                if migrated_p.is_file():
                                    cleaned["startup_preset"] = str(migrated_p)
                                else:
                                    bundled_p = bundled_presets / sp_path.name
                                    if bundled_p.is_file():
                                        cleaned["startup_preset"] = str(bundled_p)
                        except Exception:
                            pass
                    hp = cleaned.get("hud_profiles")
                    if isinstance(hp, list):
                        cleaned["hud_profiles"] = migrate_hud_profiles_list(hp)
                    # Keep Store map cache isolated from GitHub's default ~/.sc_h_map_tiles / ~/.telem_map_tiles
                    mt = str(cleaned.get("map_tile_cache_dir") or "").strip()
                    if mt:
                        try:
                            resolved_mt = Path(mt).resolve()
                            if resolved_mt in (
                                (Path.home() / ".telem_map_tiles").resolve(),
                                (Path.home() / ".sc_h_map_tiles").resolve(),
                            ):
                                cleaned.pop("map_tile_cache_dir", None)
                        except Exception:
                            pass
                    _atomic_write_json(st_prefs, relocate(cleaned))
                    copied.append("app_preferences.json")
            except (ValueError, OSError) as exc:
                return {"retry": str(exc)}

        # 4. Export queue, session layout, telemetry sync, GPU capabilities
        if copy_document(gh_roaming / "export_queue.json", st_roaming / "export_queue.json"):
            copied.append("export_queue.json")
        if copy_document(gh_local / "session" / "telemetry_sync.json", st_session / "telemetry_sync.json"):
            copied.append("session/telemetry_sync.json")
        if copy_document(gh_local / "session" / "active_layout.json", st_session / "active_layout.json"):
            copied.append("session/active_layout.json")
        if copy_document(gh_local / "gpu_capabilities.json", st_local / "gpu_capabilities.json"):
            copied.append("gpu_capabilities.json")

        result = {
            "migrated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "package_full_name": get_current_package_full_name(),
            "copied": copied,
            "presets_copied": presets_copied,
        }
        try:
            _atomic_write_json(marker, result)
        except OSError:
            pass
        _MIGRATION_DONE_FOR_ROOT.add(root_key)
        return result
