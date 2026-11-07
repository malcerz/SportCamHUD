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


import pytest  # noqa: E402

_REPO_DEF_LAYOUT = Path(__file__).resolve().parents[1] / "def_layout.json"
_REPO_DEF_LAYOUT_BYTES = _REPO_DEF_LAYOUT.read_bytes() if _REPO_DEF_LAYOUT.is_file() else None
_SESSION_FONTS = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts"

# ── Per-test configuration directory ────────────────────────────────────────────────────────────────
# Every read/write of the project layout goes through src.config_paths.default_layout_path(base_dir).
# AppController's default base_dir is the repository (it also locates ffmpeg/ffprobe/Video there), so a
# test that does not set its own base_dir used to read AND WRITE the repository def_layout.json. This
# wrapper (installed before any application module imports the function) redirects exactly that path -
# the repository default - to the current test's private copy. Explicit base_dirs and TELEM_CONFIG_DIR
# keep their normal behaviour. Production code is unchanged.
import src.config_paths as _config_paths  # noqa: E402

_ORIG_DEFAULT_LAYOUT_PATH = _config_paths.default_layout_path
_TEST_CONFIG = {"dir": None}


def _test_default_layout_path(base_dir=None):
    path = _ORIG_DEFAULT_LAYOUT_PATH(base_dir)
    cfg = _TEST_CONFIG["dir"]
    if cfg is not None:
        try:
            if Path(path).resolve() == _REPO_DEF_LAYOUT.resolve():
                return cfg / "def_layout.json"
        except OSError:
            pass
    return path


_config_paths.default_layout_path = _test_default_layout_path


def _reset_signal_singleton(request) -> None:
    """Fresh global AppSignals for every test.

    get_signals() is a process-wide singleton and every AppController/tab connects to it. A controller
    created by an earlier test (e.g. test_nvidia_qp_stats, test_nvidia_p400_native_integration: default
    base_dir = repository) stayed alive through those connections and answered the next test's
    sig_save_global_settings by saving ITS layout into the repository def_layout.json. Objects of earlier
    tests keep the old instance and no longer receive this test's signals. A controller shared through a
    module/session-scoped fixture keeps its instance for the tests of that module.
    """
    mod = sys.modules.get("src.gui.qt.signals")
    if mod is None:
        return
    shared = None
    infos = getattr(getattr(request.node, "_fixtureinfo", None), "name2fixturedefs", {}) or {}
    for defs in infos.values():
        fd = defs[-1]
        if fd.scope == "function":
            continue
        cached = getattr(fd, "cached_result", None)
        value = cached[0] if cached else None
        sig = getattr(value, "signals", None)
        if isinstance(sig, mod.AppSignals):
            shared = sig
            break
    mod._signals = shared


@pytest.fixture(autouse=True)
def _per_test_isolation(request):
    """Independent APPDATA / LOCALAPPDATA / project-layout directory and fresh global state per test.

    Environment variables are restored after the test (tests that write os.environ directly - e.g.
    isolate_harness_config() setting TELEM_CONFIG_DIR - no longer leak into later tests). Subprocesses
    inherit the per-test variables. Isolation violations FAIL the test.
    """
    from user_data_isolation import assert_isolated
    env_before = dict(os.environ)
    root = Path(tempfile.mkdtemp(prefix="t_", dir=_USER_DATA_ROOT))
    appdata, local, cfg = root / "appdata", root / "localappdata", root / "config"
    for d in (appdata, local, cfg):
        d.mkdir()
    junction = local / "Microsoft" / "Windows" / "Fonts"
    if _SESSION_FONTS.is_dir():
        junction.parent.mkdir(parents=True)
        try:
            import _winapi
            _winapi.CreateJunction(str(_SESSION_FONTS), str(junction))
        except Exception:
            shutil.copytree(_SESSION_FONTS, junction)
    os.environ["APPDATA"] = str(appdata)
    os.environ["LOCALAPPDATA"] = str(local)
    os.environ.pop("TELEM_CONFIG_DIR", None)
    if _REPO_DEF_LAYOUT_BYTES is not None:
        (cfg / "def_layout.json").write_bytes(_REPO_DEF_LAYOUT_BYTES)
    _TEST_CONFIG["dir"] = cfg
    _reset_signal_singleton(request)
    yield
    try:
        assert_isolated()
        violation = None
    except RuntimeError as exc:
        violation = str(exc)
    _TEST_CONFIG["dir"] = None
    os.environ.clear()
    os.environ.update(env_before)
    try:
        if junction.exists():
            os.rmdir(junction)   # removes the junction itself, never the fonts it points to
    except OSError:
        pass
    shutil.rmtree(root, ignore_errors=True)
    if violation:
        pytest.fail(f"{request.node.nodeid}: {violation}", pytrace=False)


# Last line of defence (not the fix): a byte change of the repository def_layout.json by any route that
# bypasses default_layout_path is reverted at once and fails the test that made it.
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
