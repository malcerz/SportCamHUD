"""Canonical SportCamHUD launcher and TeleMGP compatibility exports."""

from __future__ import annotations


# ---------------------------------------------------------
# MIGRATION: BikeRideHUD -> SportCamHUD
# ---------------------------------------------------------
import os
from pathlib import Path

from src.msix_runtime import is_msix_packaged, migrate_github_user_data_to_store

_msix_active = is_msix_packaged()
if os.name == "nt" and (os.environ.get("SPORTCAMHUD_SFX_SILENT") == "1" or _msix_active):
    from src.windows_process import configure_silent_children

    configure_silent_children()

if _msix_active:
    migrate_github_user_data_to_store(bundled_app_root=Path(__file__).resolve().parent)
else:
    _local = os.environ.get("LOCALAPPDATA")
    if _local:
        _old_dir = Path(_local) / "BikeRideHUD"
        _new_dir = Path(_local) / "SportCamHUD"
        if _old_dir.exists() and not _new_dir.exists():
            try:
                _old_dir.rename(_new_dir)
                print("[Migration] Safely moved user data from BikeRideHUD to SportCamHUD")
            except Exception as e:
                print(f"[Migration] Warning: could not move user data: {e}")
# ---------------------------------------------------------

import sys
from pathlib import Path

_REPOSITORY_ROOT = str(Path(__file__).resolve().parent)
while _REPOSITORY_ROOT in sys.path:
    sys.path.remove(_REPOSITORY_ROOT)
sys.path.insert(0, _REPOSITORY_ROOT)

try:
    from src.ffmpeg.generic_d3d11 import load_generic_dll
    load_generic_dll()
except Exception as _preload_exc:
    if _preload_exc.__class__.__name__ == "PascalRuntimeMissingError":
        print(f"[GENERIC D3D11] ERROR: {_preload_exc}", file=sys.stderr, flush=True)

from src.telemetry_extract import (  # noqa: E402
    ensure_records_list,
    extract_altitude_samples,
    extract_exposure_samples,
    extract_iso_samples,
    extract_speed_samples,
    extract_temperature_samples,
    extract_track_samples,
    find_gps_anchor,
    flatten_record,
    get_rotation_from_metadata,
    haversine_m,
    parse_exif_datetime,
)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()

    if len(sys.argv) > 1:
        args = list(sys.argv[1:])
        while args and args[0] in ("-u", "-s", "-E", "-B", "-O"):
            args = args[1:]
        if args and args[0] == "--nvidia-child" and len(args) > 1:
            from src.ffmpeg.nvidia_child_process import _child_main
            sys.argv = [sys.argv[0], args[1]]
            _child_main()
            sys.exit(0)
        elif args and args[0] == "--dji-worker":
            from src.telemetry_dji_worker import main as dji_worker_main
            sys.argv = [sys.argv[0]] + [a for a in args if a != "--dji-worker"]
            dji_worker_main()
            sys.exit(0)
        elif args and args[0] == "-m" and len(args) > 1:
            import runpy
            mod_name = args[1]
            sys.argv = [sys.argv[0]] + args[2:]
            runpy.run_module(mod_name, run_name="__main__", alter_sys=True)
            sys.exit(0)
        elif args and (args[0].endswith(".py") or args[0].endswith(".pyc")) and os.path.isfile(args[0]):
            import runpy
            script = args[0]
            sys.argv = args
            runpy.run_path(script, run_name="__main__")
            sys.exit(0)
        elif args and args[0].endswith(".pkl") and os.path.isfile(args[0]):
            from src.ffmpeg.nvidia_child_process import _child_main
            sys.argv = [sys.argv[0], args[0]]
            _child_main()
            sys.exit(0)

    from src.gui.qt.application import main

    main()
