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

# TEMP containment (P10.48): the whole session - tests, the application code under test, harnesses and every
# subprocess - writes temporary files below one private directory that is removed at the end. What a test
# leaves behind is recorded per test and printed as "[TEMP AUDIT]" (reporting, not hiding, leaks).
_SESSION_TMP = Path(tempfile.mkdtemp(prefix="sc_h_tests_tmp_"))
for _k in ("TEMP", "TMP", "TMPDIR"):
    os.environ[_k] = str(_SESSION_TMP)
tempfile.tempdir = str(_SESSION_TMP)
_TEMP_LEAKS: dict[str, list[str]] = {}
_TEMP_IGNORED = ("pytest-of-", "sc_h_tests_userdata_", "telem_tests_userdata_")

_USER_DATA_ROOT = Path(tempfile.mkdtemp(prefix="sc_h_tests_userdata_"))
isolate_user_dirs(_USER_DATA_ROOT)
# Path.home() too: the unpackaged tile cache lives in ~/.telem_map_tiles, and the tests of its migration to the
# Store location used to open (and copy) the user's own database there.
for _k in ("USERPROFILE", "HOME"):
    os.environ[_k] = str(_USER_DATA_ROOT / "home")
(_USER_DATA_ROOT / "home").mkdir(exist_ok=True)
# Windows Credential Manager has no per-directory isolation: keep credentials in memory, also in subprocesses.
os.environ["SC_H_CREDENTIAL_STORE_MOCK"] = "1"


def _rmtree(path) -> None:
    """rmtree that also removes read-only files (copied Windows fonts are ReadOnly) and never follows
    junctions (Python >= 3.12 treats them as links)."""
    import stat

    def _force(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onexc=_force)


def _temp_entries() -> set[str]:
    try:
        return {p.name for p in _SESSION_TMP.iterdir() if not p.name.startswith(_TEMP_IGNORED)}
    except OSError:
        return set()


def pytest_unconfigure(config):
    left = sorted(_temp_entries())
    if _TEMP_LEAKS or left:
        print(f"\n[TEMP AUDIT] {sum(map(len, _TEMP_LEAKS.values()))} entries left in TEMP by "
              f"{len(_TEMP_LEAKS)} tests; {len(left)} at session end (removed with the session TEMP)")
        for nodeid, names in sorted(_TEMP_LEAKS.items()):
            print(f"[TEMP AUDIT] {nodeid}: {', '.join(names[:6])}{' ...' if len(names) > 6 else ''}")
    audit = os.environ.get("SC_H_TEST_TEMP_AUDIT") or os.environ.get("TELEM_TEST_TEMP_AUDIT")
    if audit:
        import json
        Path(audit).write_text(json.dumps({"per_test": _TEMP_LEAKS, "session_end": left}, indent=1),
                               encoding="utf-8")
    _rmtree(_USER_DATA_ROOT)
    _rmtree(_SESSION_TMP)


import pytest  # noqa: E402

# Module-scoped fixtures run before the per-test tile cache below; they must not reach the user's cache either.
if (os.environ.get("SC_H_TESTS_USE_REAL_TILE_CACHE") or os.environ.get("TELEM_TESTS_USE_REAL_TILE_CACHE")) != "1":
    os.environ["SC_H_TILE_CACHE_DIR"] = str(Path(os.environ["LOCALAPPDATA"]) / "session_tile_cache")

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
    os.environ.pop("SC_H_CONFIG_DIR", None)
    os.environ.pop("TELEM_CONFIG_DIR", None)
    if _REPO_DEF_LAYOUT_BYTES is not None:
        (cfg / "def_layout.json").write_bytes(_REPO_DEF_LAYOUT_BYTES)
    _TEST_CONFIG["dir"] = cfg
    _reset_signal_singleton(request)
    temp_before = _temp_entries()
    yield
    leaked = sorted(_temp_entries() - temp_before)
    if leaked:
        _TEMP_LEAKS[request.node.nodeid] = leaked
    try:
        from src.ffmpeg.intel_native_exporter import clear_hud_data_store
        clear_hud_data_store()
    except Exception:
        pass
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
    if (os.environ.get("SC_H_TESTS_USE_REAL_TILE_CACHE") or os.environ.get("TELEM_TESTS_USE_REAL_TILE_CACHE")) == "1":
        yield
        return
    import src.export_paths as export_paths
    import src.moving_map as moving_map
    isolated = tmp_path / "isolated_tile_cache"
    isolated.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(export_paths, "load_map_tile_cache_dir", lambda: isolated)
    # HUD/export processes import the real function: only the environment reaches them.
    monkeypatch.setenv("SC_H_TILE_CACHE_DIR", str(isolated))
    monkeypatch.setattr(moving_map, "_shared_cache", None)
    monkeypatch.setattr(moving_map.TileCache, "_mem", {})
    monkeypatch.setattr(moving_map.TileCache, "_mem_uctx", {})
    monkeypatch.setattr(moving_map.TileCache, "_mem_order", [])
    yield

# ── Opt-in Qt helpers (NOT autouse: no test gets mocked dialogs unless it asks for them) ─────────────
class ModalSpy:
    """Stands in for the static QMessageBox dialogs of ONE test.

    Modal dialogs block forever under QT_QPA_PLATFORM=offscreen (no user to close them), which hung
    whole pytest runs. Every call is recorded as (kind, title, text). A dialog the test did not declare
    with expect() raises AssertionError at once - the test fails instead of blocking.
    """

    KINDS = ("warning", "information", "critical", "question")

    def __init__(self):
        self.calls = []
        self._expected = []
        self.answer = None

    def expect(self, kind, text_contains=""):
        self._expected.append((kind, text_contains))
        return self

    def _handler(self, kind):
        def show(parent=None, title="", text="", *args, **kwargs):
            title, text = str(title), str(text)
            self.calls.append((kind, title, text))
            if not any(k == kind and needle in text for k, needle in self._expected):
                raise AssertionError(f"unexpected modal QMessageBox.{kind}: {title!r}: {text!r}")
            from PySide6.QtWidgets import QMessageBox
            if self.answer is not None:
                return self.answer
            return QMessageBox.Yes if kind == "question" else QMessageBox.Ok
        return staticmethod(show)


@pytest.fixture
def modal_spy(monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    spy = ModalSpy()
    for kind in ModalSpy.KINDS:
        monkeypatch.setattr(QMessageBox, kind, spy._handler(kind))
    return spy


@pytest.fixture
def render_ready_controller(tmp_path):
    """Minimal controller a RenderTab needs to pass the production export guards.

    RenderTab._on_render refuses to start without a loaded, existing source video and opens a modal
    warning (render_tab.py); export output resolves into default_export_dir. Values only, no telemetry.
    """
    import types
    video = tmp_path / "source_clip.mp4"
    video.write_bytes(b"")
    out_dir = tmp_path / "export"
    out_dir.mkdir()
    return types.SimpleNamespace(
        video_paths=[str(video)], video_path=str(video), default_export_dir=str(out_dir),
        _preview_telemetry_loading=False, export_readiness_state=lambda: ("ready", ""),
        video_duration_s=10.0, _cut_regions=[], layout={"width": 1920, "height": 1080}, telemetry=None,
    )


def dispose_qt(*objects):
    """Deterministic teardown of widgets created by a test (close + delete + flush deferred deletes)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    for obj in objects:
        try:
            if hasattr(obj, "close"):
                obj.close()
            obj.deleteLater()
        except RuntimeError:          # C++ object already gone
            pass
    app = QApplication.instance()
    if app is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()

@pytest.fixture
def qt_cleanup():
    """qt_cleanup(obj) registers Qt objects of the test; they are closed and deleted after it."""
    objs = []

    def register(*items):
        objs.extend(items)
        return items[0] if len(items) == 1 else items

    yield register
    dispose_qt(*reversed(objs))

# ── Deterministic teardown of PropertyEditor widgets ─────────────────────────────────────────────────
# Reproduced 0xC0000005 (tests/test_qt_teardown_regression.py): closing the properties panel
# (on_properties_ready("", [], {}) -> PropertyEditor._clear_layout) queues deleteLater() for the field
# widgets and nested layouts. A test that then drops its parentless editor makes PySide destroy it
# synchronously while those deferred deletions are still queued; the next event-loop pass - in whatever
# test runs next (e.g. QTest.qWait in test_gui_recovery_states) - touches freed objects and the whole
# pytest process dies. Every PropertyEditor created by a test is kept alive until that test's teardown
# and then destroyed the Qt way (close, deleteLater, deferred deletes flushed). Production keeps its
# editor for the lifetime of the window and is not affected.
_LIVE_PROPERTY_EDITORS = []


def _track_property_editors() -> None:
    mod = sys.modules.get("src.gui.qt.widgets.property_editor")
    if mod is None:
        try:
            import src.gui.qt.widgets.property_editor as mod  # noqa: F811
        except Exception:
            return
    cls = mod.PropertyEditor
    if getattr(cls, "_telem_teardown_tracked", False):
        return
    original_init = cls.__init__

    def tracked_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        _LIVE_PROPERTY_EDITORS.append(self)

    cls.__init__ = tracked_init
    cls._telem_teardown_tracked = True


def pytest_collection_finish(session):
    _track_property_editors()


@pytest.fixture(autouse=True)
def _dispose_property_editors():
    _track_property_editors()
    yield
    if _LIVE_PROPERTY_EDITORS:
        editors = list(_LIVE_PROPERTY_EDITORS)
        _LIVE_PROPERTY_EDITORS.clear()
        dispose_qt(*editors)
