"""Konfiguracja pytest – pomijanie legacy testów Tkinter.

test_fit_registration.py i test_widgets.py zostały napisane dla starszego
interfejsu Tkinter (src.gui.hud_tuner_app, src.gui.widgets).
GUI zostało przepisane na PySide6; tamte moduły już nie istnieją.
Pliki testów zachowane jako archiwum (wraz z .bak).
"""
import os
from pathlib import Path

ff_bin = Path(r"C:\_Dev\SportCamHUD-intel\third_party\ffmpeg-9.0.1-full_build-shared\bin")
if ff_bin.exists():
    if hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(str(ff_bin))
        except Exception:
            pass
    cur_path = os.environ.get("PATH", "")
    if str(ff_bin) not in cur_path:
        os.environ["PATH"] = str(ff_bin) + os.pathsep + cur_path

collect_ignore = [
    "test_fit_registration.py",
    "test_widgets.py",
]


import pytest


@pytest.fixture(autouse=True)
def _isolate_production_tile_cache(tmp_path, monkeypatch):
    """Tests never read or write the user's real map tile cache (~/.telem_map_tiles, SQLite).

    Synthetic tiles used to be written into the production cache (user_context of the synthetic key) and real
    tiles hid cache misses the tests expect. Opt out with TELEM_TESTS_USE_REAL_TILE_CACHE=1.
    """
    if os.environ.get("TELEM_TESTS_USE_REAL_TILE_CACHE") == "1":
        yield
        return
    import src.export_paths as export_paths
    import src.moving_map as moving_map
    isolated = tmp_path / "isolated_tile_cache"
    isolated.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(export_paths, "load_map_tile_cache_dir", lambda: isolated)
    monkeypatch.setattr(moving_map, "_shared_cache", None)
    monkeypatch.setattr(moving_map.TileCache, "_mem", {})
    monkeypatch.setattr(moving_map.TileCache, "_mem_uctx", {})
    monkeypatch.setattr(moving_map.TileCache, "_mem_order", [])
    yield
