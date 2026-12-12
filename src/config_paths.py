"""Separate a harness configuration from the user's application defaults."""
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from src.sc_h_env import sc_h_env, sc_h_env_set


def distribution_layout_path(base_dir=None):
    """Return the read-only shipped distribution default layout path."""
    if base_dir is None:
        try:
            from src.runtime_paths import get_app_root
            base_dir = get_app_root()
        except Exception:
            base_dir = Path(__file__).resolve().parents[1]
    return Path(base_dir) / "def_layout.json"


def default_layout_path(base_dir=None):
    root = sc_h_env("CONFIG_DIR")
    if root:
        return Path(root) / "def_layout.json"
    if base_dir is None:
        try:
            from src.runtime_paths import get_app_root
            base_dir = get_app_root()
        except Exception:
            base_dir = Path(__file__).resolve().parents[1]
    try:
        from src.msix_runtime import (
            ensure_msix_user_layout,
            ensure_unpackaged_user_layout,
            is_msix_packaged,
        )
        from src.runtime_paths import get_app_root
        if Path(base_dir).resolve() == get_app_root().resolve():
            if is_msix_packaged():
                return ensure_msix_user_layout(base_dir)
            return ensure_unpackaged_user_layout(base_dir)
    except Exception:
        pass
    return Path(base_dir) / "def_layout.json"


def isolate_harness_config(argv, base_dir):
    if not any(a.startswith("--test-") or a in ("-test", "--test") for a in argv):
        return None
    source = Path(base_dir) / "def_layout.json"
    if "--layout" in argv:
        index = argv.index("--layout") + 1
        if index < len(argv) and Path(argv[index]).is_file():
            source = Path(argv[index]).resolve()
    directory = Path(tempfile.mkdtemp(prefix="SportCamHUD_harness_"))
    # The private harness configuration belongs to this process only; remove it on exit so harness
    # runs leave no SportCamHUD_harness_* directories in TEMP (P10.48). Never active for normal starts.
    import atexit
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    if source.is_file():
        shutil.copy2(source, directory / "def_layout.json")
    sc_h_env_set("CONFIG_DIR", str(directory), propagate_crt=False)
    print(f"[HARNESS CONFIG] private={directory} source={source} "
          f"sha256={hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else 'missing'}", flush=True)
    return directory
