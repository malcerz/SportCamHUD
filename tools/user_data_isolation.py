"""Redirect every per-user SportCamHUD location (APPDATA, LOCALAPPDATA, SC_H_CONFIG_DIR/TELEM_CONFIG_DIR) to an isolated root.

All user files of the application are resolved lazily from these variables:
  %APPDATA%\\SportCamHUD\\app_preferences.json, export_queue.json   (src/export_paths.py, src/gui/export_queue.py)
  %LOCALAPPDATA%\\SportCamHUD\\session\\active_layout.json            (src/gui/qt/_mixins/preset_mixin.py)
  %LOCALAPPDATA%\\SportCamHUD\\cache, logs, ...
so redirecting them before the application code runs keeps tests and harnesses away from the user's real
files. The user's per-user fonts (%LOCALAPPDATA%\\Microsoft\\Windows\\Fonts, e.g. Digital-7) are copied
into the isolated root (read-only use of the originals) so text rendering stays identical.

The real locations are remembered in TELEM_REAL_APPDATA / TELEM_REAL_LOCALAPPDATA (only for read-only
guard checks; nothing may write there).
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

USER_FILES = (
    ("APPDATA", r"SportCamHUD\app_preferences.json"),
    ("APPDATA", r"SportCamHUD\export_queue.json"),
    ("LOCALAPPDATA", r"SportCamHUD\config\def_layout.json"),
    ("LOCALAPPDATA", r"SportCamHUD\session\active_layout.json"),
)


def real_dirs() -> dict:
    return {
        "APPDATA": os.environ.get("SC_H_REAL_APPDATA") or os.environ.get("TELEM_REAL_APPDATA") or os.environ.get("APPDATA", ""),
        "LOCALAPPDATA": os.environ.get("SC_H_REAL_LOCALAPPDATA") or os.environ.get("TELEM_REAL_LOCALAPPDATA") or os.environ.get("LOCALAPPDATA", ""),
    }


def real_user_files() -> list[Path]:
    dirs = real_dirs()
    return [Path(dirs[var]) / rel for var, rel in USER_FILES if dirs[var]]


def isolate_user_dirs(root: Path | str) -> Path:
    """Point APPDATA/LOCALAPPDATA at ROOT/appdata and ROOT/localappdata. Idempotent; returns ROOT."""
    root = Path(root).resolve()
    real = real_dirs()
    os.environ.setdefault("SC_H_REAL_APPDATA", real["APPDATA"])
    os.environ.setdefault("SC_H_REAL_LOCALAPPDATA", real["LOCALAPPDATA"])
    os.environ.setdefault("TELEM_REAL_APPDATA", real["APPDATA"])
    os.environ.setdefault("TELEM_REAL_LOCALAPPDATA", real["LOCALAPPDATA"])
    appdata, local = root / "appdata", root / "localappdata"
    appdata.mkdir(parents=True, exist_ok=True)
    local.mkdir(parents=True, exist_ok=True)
    fonts_src = Path(real["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts"
    fonts_dst = local / "Microsoft" / "Windows" / "Fonts"
    if fonts_src.is_dir() and not fonts_dst.exists():
        shutil.copytree(fonts_src, fonts_dst)
    os.environ["APPDATA"] = str(appdata)
    os.environ["LOCALAPPDATA"] = str(local)
    os.environ.pop("SC_H_CONFIG_DIR", None)
    os.environ.pop("TELEM_CONFIG_DIR", None)
    assert_isolated()
    return root


def assert_isolated() -> None:
    """Raise if any application user path still resolves into the user's real profile directories."""
    # The application only writes below <dir>\SportCamHUD (and reads <dir>\Microsoft\Windows\Fonts), so an
    # isolated root that merely lives somewhere below the real dir (e.g. %TEMP% inside LOCALAPPDATA) is fine.
    real = [Path(p).resolve() for p in real_dirs().values() if p]
    for var in ("APPDATA", "LOCALAPPDATA"):
        cur = Path(os.environ.get(var, "")).resolve()
        if not os.environ.get(var) or any(cur == r for r in real):
            raise RuntimeError(f"user-data isolation failed: {var}={cur} is a real profile dir")
