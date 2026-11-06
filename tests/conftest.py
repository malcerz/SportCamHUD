"""Konfiguracja pytest – pomijanie legacy testów Tkinter.

test_fit_registration.py i test_widgets.py zostały napisane dla starszego
interfejsu Tkinter (src.gui.hud_tuner_app, src.gui.widgets).
GUI zostało przepisane na PySide6; tamte moduły już nie istnieją.
Pliki testów zachowane jako archiwum (wraz z .bak).
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

# User-data isolation (before any application module is imported by test collection): every test and every
# subprocess it starts sees isolated APPDATA / LOCALAPPDATA, so preferences, the export queue and the session
# layout (%LOCALAPPDATA%\SportCamHUD\session\active_layout.json) of the real user are never written.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from user_data_isolation import isolate_user_dirs  # noqa: E402

_USER_DATA_ROOT = Path(tempfile.mkdtemp(prefix="telem_tests_userdata_"))
isolate_user_dirs(_USER_DATA_ROOT)


def pytest_unconfigure(config):
    shutil.rmtree(_USER_DATA_ROOT, ignore_errors=True)


# The repository def_layout.json is the user's working layout: no test may change it. Some tests
# drive AppController/settings code whose base_dir defaults to the repository; an order-dependent
# combination once rewrote it (2026-11-06, the "integrations" key vanished). Every test is checked:
# a change is reverted at once and the test that made it fails with its name.
import pytest  # noqa: E402

_REPO_DEF_LAYOUT = Path(__file__).resolve().parents[1] / "def_layout.json"
_REPO_DEF_LAYOUT_BYTES = _REPO_DEF_LAYOUT.read_bytes() if _REPO_DEF_LAYOUT.is_file() else None


@pytest.fixture(autouse=True)
def _guard_repository_def_layout(request):
    yield
    if _REPO_DEF_LAYOUT_BYTES is None:
        return
    try:
        current = _REPO_DEF_LAYOUT.read_bytes()
    except OSError:
        current = None
    if current != _REPO_DEF_LAYOUT_BYTES:
        _REPO_DEF_LAYOUT.write_bytes(_REPO_DEF_LAYOUT_BYTES)
        pytest.fail(f"{request.node.nodeid} modified the repository def_layout.json (restored)", pytrace=False)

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
