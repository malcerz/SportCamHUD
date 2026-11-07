"""Regression: state must not leak between tests (2026-11-06 def_layout.json incident).

Chain that rewrote the repository def_layout.json in broad runs:
  test A (test_nvidia_qp_stats / test_nvidia_p400_native_integration) creates AppController() with the
  default base_dir = repository; it stays alive through its connections to the process-wide get_signals()
  -> test B (test_settings_and_amd_export_logging::test_startup_preset_saved_only_by_green_button) clicks
  "Zapisz ustawienia" -> sig_save_global_settings reaches the stale controller -> it saves its layout to
  <repository>/def_layout.json ("integrations" key lost, 75f40d26 -> 959ae697).

The two tests below reproduce exactly that order inside one pytest process (file order = A, then B).
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
REPO_DEF_LAYOUT = ROOT / "def_layout.json"
_LEAKED: dict = {}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_a_leaves_a_repository_bound_controller_alive():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from src.gui.qt.controller import AppController
    ctrl = AppController()                      # default base_dir = repository, like test A
    assert Path(ctrl.base_dir).resolve() == ROOT
    calls = []
    ctrl._save_current_layout_to_default = lambda *a, **k: calls.append("save")   # stale-answer probe
    _LEAKED.update(ctrl=ctrl, calls=calls, signals=ctrl.signals, appdata=os.environ["APPDATA"],
                   repo_sha=_sha(REPO_DEF_LAYOUT))
    # the probe itself works while the controller belongs to this test
    ctrl.signals.sig_save_global_settings.emit()
    assert calls == ["save"]
    calls.clear()


def test_b_save_button_signal_does_not_reach_previous_tests_controller():
    assert _LEAKED, "run together with test_a (same file)"
    from src.gui.qt.signals import get_signals
    from src.config_paths import default_layout_path
    sig = get_signals()
    assert sig is not _LEAKED["signals"], "global AppSignals singleton leaked from the previous test"
    sig.sig_save_global_settings.emit()          # what SettingsTab._on_save_settings_clicked emits
    assert _LEAKED["calls"] == [], "a controller of the previous test answered this test's save signal"
    # per-test configuration: own APPDATA and own project layout, never the repository file
    assert os.environ["APPDATA"] != _LEAKED["appdata"]
    private = default_layout_path(ROOT)
    assert private != REPO_DEF_LAYOUT and private.read_bytes() == REPO_DEF_LAYOUT.read_bytes()
    assert _sha(REPO_DEF_LAYOUT) == _LEAKED["repo_sha"]


def test_explicit_base_dir_and_config_dir_keep_their_meaning(tmp_path, monkeypatch):
    from src.config_paths import default_layout_path
    assert default_layout_path(tmp_path) == tmp_path / "def_layout.json"
    monkeypatch.setenv("TELEM_CONFIG_DIR", str(tmp_path / "cfg"))
    assert default_layout_path(ROOT) == tmp_path / "cfg" / "def_layout.json"


def test_env_written_directly_by_a_test_does_not_survive_part1():
    os.environ["TELEM_CONFIG_DIR"] = r"C:\leaked\by\a\test"     # like isolate_harness_config()
    os.environ["TELEM_ISOLATION_LEAK_PROBE"] = "1"


def test_env_written_directly_by_a_test_does_not_survive_part2():
    assert "TELEM_ISOLATION_LEAK_PROBE" not in os.environ
    assert os.environ.get("TELEM_CONFIG_DIR") is None
