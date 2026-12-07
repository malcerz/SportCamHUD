"""Guard: running the test harness never changes the user's real SportCamHUD files.

Runs tests/test_gui_v3_runtime_acceptance.py (the test that used to overwrite the real
%LOCALAPPDATA%\\SportCamHUD\\session\\active_layout.json) in a child pytest started with the REAL profile
environment, and proves that
  * the real preferences / export queue / session layout and the repository def_layout.json are
    byte-identical (and keep their mtime) afterwards,
  * the child really wrote its session layout - into its isolated LOCALAPPDATA, not into the real one.
The real files are only read (hash + stat).
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from user_data_isolation import real_dirs, real_user_files  # noqa: E402


def _snapshot(paths):
    out = {}
    for p in paths:
        if p.exists():
            out[str(p)] = (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns, p.stat().st_size)
        else:
            out[str(p)] = None
    return out


def test_conftest_redirects_user_dirs():
    real = real_dirs()
    assert os.environ["APPDATA"] != real["APPDATA"]
    assert os.environ["LOCALAPPDATA"] != real["LOCALAPPDATA"]
    from src.export_paths import preferences_path
    from src.gui.export_queue import _appdata_dir
    assert not str(preferences_path()).startswith(real["APPDATA"] + os.sep + "SportCamHUD")
    assert not str(_appdata_dir()).startswith(real["APPDATA"] + os.sep + "SportCamHUD")


def test_gui_runtime_acceptance_does_not_touch_real_user_files(tmp_path):
    real = real_dirs()
    watched = real_user_files() + [ROOT / "def_layout.json"]
    before = _snapshot(watched)
    env = dict(os.environ)
    # The child starts exactly like a developer's plain `pytest` run: real profile dirs, no isolation markers.
    env["APPDATA"], env["LOCALAPPDATA"] = real["APPDATA"], real["LOCALAPPDATA"]
    for k in (
        "SC_H_REAL_APPDATA",
        "SC_H_REAL_LOCALAPPDATA",
        "SC_H_CONFIG_DIR",
        "TELEM_REAL_APPDATA",
        "TELEM_REAL_LOCALAPPDATA",
        "TELEM_CONFIG_DIR",
    ):
        env.pop(k, None)
    probe = tmp_path / "child_session_path.txt"
    env["TELEM_TEST_ISOLATION_PROBE"] = str(probe)
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/test_gui_v3_runtime_acceptance.py", "tests/test_user_data_isolation.py::test_report_child_session_path"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    after = _snapshot(watched)
    assert before == after, f"real user files changed:\n{before}\n{after}"
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
    child_session = Path(probe.read_text(encoding="utf-8").strip())
    assert not str(child_session).lower().startswith(real["LOCALAPPDATA"].lower() + os.sep + "sportcamhud")


def test_report_child_session_path():
    """Helper for the child run: records where AppController would write its session layout."""
    probe = os.environ.get("TELEM_TEST_ISOLATION_PROBE")
    if not probe:
        return
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from src.gui.qt.controller import AppController
    path = AppController().get_session_layout_path()
    Path(probe).write_text(str(path), encoding="utf-8")
