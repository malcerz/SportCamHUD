"""Shared integration regressions: activity lifecycle, DJI north reference and diagnostics."""
from datetime import timedelta
from types import SimpleNamespace
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from src import telemetry_compass_hybrid as ch
from src.gui.qt._mixins.project_mixin import ProjectMixin
from src.render_progress import RenderProgressState
from tests.test_fit_gpx_remove_button import qapp, isolated_signals, _tab, _Preflight
from tests.test_dji_action6_ac20x import _manager_for, _ride, build_mp4, fixture_samples, ANCHOR


@pytest.mark.parametrize("phase", ["preparing", "waiting_ready", "running", "rendering", "finalizing", "cancelling"])
@pytest.mark.parametrize("terminal", ["completed", "cancelled", "failed"])
def test_remove_locked_until_export_terminal(monkeypatch, phase, terminal, qapp):
    tab, detached, _ = _tab(monkeypatch, _Preflight())
    tab._video_paths = ["camera.mp4"]
    tab._fit_path = "activity.fit"
    tab._update_telemetry_remove_state()
    assert tab.btn_telemetry_remove.isEnabled()
    tab.signals.sig_render_state.emit(RenderProgressState(generation_id=12, state=phase))
    assert not tab.btn_telemetry_remove.isEnabled()
    tab._on_remove_telemetry()  # even a direct callback cannot bypass disabled UI
    tab.signals.sig_render_state.emit(RenderProgressState(generation_id=11, state="completed"))
    assert not detached and tab._fit_path == "activity.fit"
    assert not tab.btn_telemetry_remove.isEnabled()
    tab.signals.sig_render_state.emit(RenderProgressState(generation_id=12, state=terminal))
    assert tab.btn_telemetry_remove.isEnabled()
    tab._fit_path = ""
    tab._update_telemetry_remove_state()
    assert not tab.btn_telemetry_remove.isEnabled()


@pytest.mark.parametrize("phase", ["preparing", "running", "finalizing", "cancelling", "completed_worker_alive"])
def test_controller_rejects_detach_while_export_owns_project(phase):
    p = ProjectMixin()
    p._render_latest_state = SimpleNamespace(state=phase)
    p.render_worker_thread = SimpleNamespace(is_alive=lambda: phase == "completed_worker_alive")
    p.telemetry = SimpleNamespace(detach_activity=lambda: pytest.fail("mutated active export"))
    p.video_paths = ["camera.mp4"]
    p.fit_path = "activity.fit"
    p._on_files_selected = lambda *a: pytest.fail("reloaded active export")
    p.detach_activity_telemetry(["camera.mp4"])
    assert p.fit_path == "activity.fit"


@pytest.mark.parametrize("source", ["fit", "gpx"])
def test_action6_selected_activity_reaches_quaternion_reconstruction(tmp_path, source):
    clip = build_mp4(fixture_samples()[:2], tmp_path / "a6.mp4")
    t, heading, quat, accel = _ride()
    m = _manager_for(clip, t, heading, quat, accel, ch.DJI_AC20X_QUATERNION_FRAME)
    if source == "gpx":
        m.gpx_path = "ride.gpx"
        m.gpx_gps_track, m.gpx_speed_samples = m.fit_gps_track, m.fit_data["speed"]
        m.fit_gps_track, m.fit_data, m.fit_path = [], {}, None
    snap = ch.snapshot_manager(m)
    result = ch.prepare_manager_compass(snap, {"compass_reference_source": "gpmf"}, cache_dir=tmp_path / "cache")
    assert result.diagnostics["status"] == "ok"
    assert result.diagnostics["reference_source"] == source
    assert result.diagnostics["clips"][0]["method"] == "DJI ac20x quaternion+ACCL"
    assert np.isfinite(ch.sample_hybrid_axis(result.axis, ANCHOR.timestamp()+np.arange(120, 400, 2))).mean() > .9
    assert snap.telemetry_sync_offset_s == m.telemetry_sync_offset_s == 0


def test_action6_no_gps_is_terminal_unavailable_with_lean_intact(tmp_path):
    from src.gui.telemetry_manager import TelemetryDataManager
    m = TelemetryDataManager()
    m.timeline = SimpleNamespace(clips=[SimpleNamespace(path=tmp_path/"a6.mp4")])
    m.quaternion_frame = ch.DJI_AC20X_QUATERNION_FRAME
    m.accelerometer_samples = [(ANCHOR+timedelta(seconds=i/30), (0., 0., 9.81)) for i in range(90)]
    result = m.prepare_compass({"compass_reference_source": "fit"})
    assert result.diagnostics["status"] == "unavailable"
    assert "Brak GPS/FIT/GPX" in result.diagnostics["reason"]
    assert m.prepare_compass({"compass_reference_source": "fit"}) is result
    assert len(m._get_lean_roll_samples("y", 0)) == 90
    assert not m.gyroscope_samples


def test_gpx_snapshot_is_detached_and_invalid_fit_does_not_win():
    from src.gui.telemetry_manager import TelemetryDataManager
    m = TelemetryDataManager()
    m.fit_path = "bad.fit"
    m.fit_gps_track = [(ANCHOR, float("nan"), 17.)]*4
    m.gpx_path = "valid.gpx"
    m.gpx_gps_track = [(ANCHOR+timedelta(seconds=i), 51.+i*.001, 17.) for i in range(5)]
    m.gpx_speed_samples = [(ANCHOR, 20.)]
    snap = ch.snapshot_manager(m)
    m.gpx_gps_track.clear()
    source, track, speed = ch.compass_reference_inputs(snap, "fit")
    assert source == "gpx" and len(track) == 5 and len(speed) == 1


def test_no_position_map_does_not_block_ready_or_hud_preparation():
    if not hasattr(ProjectMixin, "_project_map_enabled"):
        pytest.skip("Legacy HEAD has no prepare-on-load map pipeline; run this test on the prepared runtime")
    from src.gui.telemetry_manager import TelemetryDataManager
    p = ProjectMixin()
    p.project_ready = True
    p.telemetry = TelemetryDataManager()
    p.layout = {"indicators": {"track_map": {"form": "map", "enabled": True}}}
    p._hud_data_readiness = lambda: ("ready", "")
    assert not p._project_map_enabled()
    assert p._project_map_gps_track() is p._project_map_gps_track()
    assert p.telemetry.resolve_gps_track("fit")[0] is p.telemetry.resolve_gps_track("gpmf")[0]
    assert p.export_readiness_state() == ("ready", "")
    p._hud_prep_watch_map(SimpleNamespace(start=lambda *a: pytest.fail("map waiting without GPS")))


def test_diagnostic_paint_wraps_inside_panel(qapp, tmp_path):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QImage, QPainter
    from src.gui.qt.widgets.video_preview import paint_hud_preparing
    class Painter(QPainter):
        calls = []
        def drawText(self, rect, flags, text):
            self.calls.append((rect, flags, text))
            return super().drawText(rect, flags, text)
    image = QImage(640, 360, QImage.Format_ARGB32)
    image.fill(Qt.black)
    p = Painter(image)
    paint_hud_preparing(p, QRect(0, 0, 640, 360), {"errors": [{"indicator": "Kompas", "error": "Brak GPS/FIT/GPX do kalibracji kierunku względem północy. Orientacja DJI i Lean nie wymagają GPS."}]}, 0)
    p.end()
    rect, flags, text = p.calls[-1]
    assert flags & Qt.TextWordWrap and rect.height() > 16
    assert rect.left() >= 0 and rect.right() < 640
