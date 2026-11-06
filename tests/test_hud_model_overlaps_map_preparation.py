"""Prepare-on-load ordering: the HUD model (no tile dependency) is built while
the map tiles download; export READY still requires both."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src import project_preparation as pp
from src.gui.qt._mixins.project_mixin import ProjectMixin


class _Map:
    def __init__(self, state, required=74, prepared=10):
        self.state, self.signature = state, "sig"
        self._snap = {"state": state, "error": "boom" if state == "error" else "", "required": required,
                      "prepared": prepared}

    def snapshot(self):
        return dict(self._snap)


def _controller(hud_state=("preparing", "przygotowanie danych HUD")):
    calls = []

    def hud():
        calls.append("hud")
        return hud_state
    ctrl = SimpleNamespace(
        _project_loading=False, project_ready=True, _preview_telemetry_loading=False,
        telemetry=SimpleNamespace(), layout={"indicators": {"track_map": {"form": "map", "enabled": True}}},
        _project_map_enabled=lambda: True, _project_map_signature=lambda: "sig",
        _schedule_project_map_preparation=lambda reason="": None, _hud_data_readiness=hud)
    return ctrl, calls


@pytest.mark.parametrize("map_state", ["preparing", "idle"])
def test_hud_model_starts_while_map_is_preparing(monkeypatch, map_state):
    monkeypatch.setattr(pp.ProjectMapPreparation, "_instance", _Map(map_state))
    ctrl, calls = _controller()
    state, reason = ProjectMixin.export_readiness_state(ctrl)
    assert calls == ["hud"]                      # HUD build requested now, not after the map
    assert state == "preparing" and "mapy" in reason   # READY still waits for the map


def test_ready_needs_hud_model_after_map_is_ready(monkeypatch):
    monkeypatch.setattr(pp.ProjectMapPreparation, "_instance", _Map("ready"))
    ctrl, calls = _controller(("preparing", "przygotowanie danych HUD"))
    assert ProjectMixin.export_readiness_state(ctrl) == ("preparing", "przygotowanie danych HUD")
    ctrl, _ = _controller(("ready", ""))
    assert ProjectMixin.export_readiness_state(ctrl) == ("ready", "")


def test_hud_model_ready_alone_is_not_export_ready(monkeypatch):
    monkeypatch.setattr(pp.ProjectMapPreparation, "_instance", _Map("preparing"))
    ctrl, _ = _controller(("ready", ""))
    assert ProjectMixin.export_readiness_state(ctrl)[0] == "preparing"


def test_map_error_still_fails_readiness(monkeypatch):
    monkeypatch.setattr(pp.ProjectMapPreparation, "_instance", _Map("error"))
    ctrl, _ = _controller()
    assert ProjectMixin.export_readiness_state(ctrl)[0] == "failed"
