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
        os.replace(tmp, dst)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def _atomic_write_json(dst: Path, data: Any) -> None:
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
    marker = st_local / ".migrated_from_github.json"

    root_key = str(st_local.resolve())
    with _MIGRATION_LOCK:
        if not force and root_key in _MIGRATION_DONE_FOR_ROOT:
            return {"skipped": "already_checked_in_process"}
        if marker.is_file():
            _MIGRATION_DONE_FOR_ROOT.add(root_key)
            return {"skipped": "marker_exists", "marker": str(marker)}

        copied: list[str] = []
        presets_copied: list[str] = []

        # 1. Copy user-added or modified presets from unpackaged user presets/ and legacy install presets/
        bundled_presets = app_root / "presets"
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
                        if _copy_if_missing(src_preset, dst_preset):
                            presets_copied.append(src_preset.name)

        # 2. Active def_layout.json (prefer unpackaged user config, then legacy GitHub install, else bundled default)
        st_def_layout = st_config / "def_layout.json"
        if not st_def_layout.exists():
            gh_user_def = gh_local / "config" / "def_layout.json"
            gh_def = gh_install / "def_layout.json"
            if gh_user_def.is_file():
                if _copy_if_missing(gh_user_def, st_def_layout):
                    copied.append("def_layout.json (github-user)")
            elif gh_def.is_file():
                if _copy_if_missing(gh_def, st_def_layout):
                    copied.append("def_layout.json (github)")
            else:
                bundled_def = app_root / "def_layout.json"
                if bundled_def.is_file() and _copy_if_missing(bundled_def, st_def_layout):
                    copied.append("def_layout.json (bundled)")

        # 3. app_preferences.json (strip GitHub-specific update state & rewrite internal preset/tile paths)
        gh_prefs = gh_roaming / "app_preferences.json"
        st_prefs = st_roaming / "app_preferences.json"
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
                    _atomic_write_json(st_prefs, cleaned)
                    copied.append("app_preferences.json")
            except Exception:
                pass

        # 4. Export queue, session layout, telemetry sync, GPU capabilities
        if _copy_if_missing(gh_roaming / "export_queue.json", st_roaming / "export_queue.json"):
            copied.append("export_queue.json")
        if _copy_if_missing(gh_local / "session" / "telemetry_sync.json", st_session / "telemetry_sync.json"):
            copied.append("session/telemetry_sync.json")
        if _copy_if_missing(gh_local / "session" / "active_layout.json", st_session / "active_layout.json"):
            copied.append("session/active_layout.json")
        if _copy_if_missing(gh_local / "gpu_capabilities.json", st_local / "gpu_capabilities.json"):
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
