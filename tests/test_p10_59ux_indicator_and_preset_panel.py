"""Automated tests for P10.59UX: indicator grouping (Camera / Activity) and preset bar."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from src.gui.qt._mixins.indicator_mixin import IndicatorMixin  # noqa: E402
from src.gui.qt.models import DataStream  # noqa: E402
from src.gui.qt.theme_manager import THEME_DARK, THEME_LIGHT, ThemeManager  # noqa: E402
from src.gui.qt.widgets.data_stream_bar import DataStreamBar, PresetTileWidget  # noqa: E402
from src.telemetry_processed_cache import LazySampleList  # noqa: E402
from telemetry_fit import FitDataset  # noqa: E402


START = datetime(2026, 10, 5, 8, 0, 0)


class _DummyTelemetry:
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)

    def __getattr__(self, name):
        return None


class _DummyCtrl(IndicatorMixin):
    def __init__(self, telemetry):
        self.telemetry = telemetry
        self.layout = {"indicators": {}}
        self._selected_stream_key = ""


def _samples(n: int = 5, start_val: float = 10.0) -> list[tuple[datetime, float]]:
    return [(START + timedelta(seconds=i), start_val + i) for i in range(n)]


def _gps_track(n: int = 5) -> list[tuple[datetime, float, float]]:
    return [(START + timedelta(seconds=i), 54.0 + i * 1e-4, 18.0 + i * 1e-4) for i in range(n)]


def _vec_samples(n: int = 5) -> list[tuple[datetime, tuple[float, float, float]]]:
    return [(START + timedelta(seconds=i), (0.1 * i, 0.2 * i, 9.8)) for i in range(n)]


@pytest.fixture()
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def isolated_user(tmp_path, monkeypatch):
    local = tmp_path / "localappdata"
    roam = tmp_path / "appdata"
    local.mkdir(parents=True, exist_ok=True)
    roam.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roam))
    monkeypatch.delenv("SC_H_CONFIG_DIR", raising=False)
    monkeypatch.delenv("TELEM_CONFIG_DIR", raising=False)
    return tmp_path


# ══════════════════════════════════════════════════════════════════════════════
# 1. Podział wskaźników (Dane kamery vs Dane aktywności) & priorytety / brak duplikacji
# ══════════════════════════════════════════════════════════════════════════════


def test_gopro_gps_only_grouping():
    tm = _DummyTelemetry(
        records=[{"stub": 1}],
        iso_samples=_samples(5, 100.0),
        exposure_samples=_samples(5, 200.0),
        temperature_samples=_samples(5, 35.0),
        gyroscope_samples=_vec_samples(5),
        accelerometer_samples=_vec_samples(5),
        accel_x_samples=_samples(5, 0.1),
        gyro_x_samples=_samples(5, 0.01),
        speed_samples=_samples(5, 22.0),
        track_samples=_samples(5, 100.0),
        alt_samples=_samples(5, 50.0),
        heading_samples=_samples(5, 90.0),
        slope_samples=_samples(5, 3.0),
        gps_track=_gps_track(5),
        resolve_gps_track=lambda src="auto": (_gps_track(5), "gpmf"),
    )
    streams = _DummyCtrl(tm)._discover_data_streams()
    by_key = {s.key: s for s in streams}

    cam_keys = {s.key for s in streams if s.group == "camera"}
    act_keys = {s.key for s in streams if s.group == "activity"}

    assert {"time_display", "iso_text", "exposure_text", "temp_text", "lean_indicator", "accel_x_text", "gyro_x_text"} <= cam_keys
    assert {"track_map", "speed_text", "dist_text", "alt_text", "compass", "slope_text"} <= act_keys
    # Nie wolno umieszczać GPS/prędkości/wysokości/dystansu/kompasu/nachylenia/mapy w Danych kamery
    assert not (cam_keys & {"track_map", "speed_text", "dist_text", "alt_text", "compass", "slope_text"})
    assert by_key["speed_text"].source == "gpmf"
    assert by_key["track_map"].source == "gpmf"


def test_gopro_with_fit_deduplicates_and_strips_fit_suffix():
    fit_ds = FitDataset(
        {
            "enhanced_speed": _samples(5, 30.0),
            "distance": _samples(5, 500.0),
            "enhanced_altitude": _samples(5, 120.0),
            "speed_3d": _samples(5, 31.0),
            "track_3d": _samples(5, 510.0),
            "heart_rate": _samples(5, 145.0),
            "cadence": _samples(5, 85.0),
            "power": _samples(5, 220.0),
            "temperature": _samples(5, 18.0),
            "garmin_battery_percent": _samples(5, 80.0),
            "garmin_battery_voltage": _samples(5, 4.1),
            "solar_pct": _samples(5, 65.0),
            "gopro_battery": _samples(5, 70.0),
        },
        catalog={
            "enhanced_speed": {"display_name": "Speed (FIT)", "unit": "km/h"},
            "enhanced_altitude": {"display_name": "Altitude (FIT)", "unit": "m"},
            "garmin_battery_percent": {"display_name": "Garmin Battery %", "unit": "%"},
            "garmin_battery_voltage": {"display_name": "Garmin Battery Voltage", "unit": "V"},
            "solar_pct": {"display_name": "Solar Pct", "unit": "%"},
        },
    )
    tm = _DummyTelemetry(
        records=[{"stub": 1}],
        iso_samples=_samples(5, 100.0),
        exposure_samples=_samples(5, 200.0),
        temperature_samples=_samples(5, 35.0),
        gyroscope_samples=_vec_samples(5),
        speed_samples=_samples(5, 22.0),
        track_samples=_samples(5, 100.0),
        alt_samples=_samples(5, 50.0),
        heading_samples=_samples(5, 90.0),
        slope_samples=_samples(5, 3.0),
        gps_track=_gps_track(5),
        fit_gps_track=_gps_track(5),
        fit_data=fit_ds,
        resolve_gps_track=lambda src="auto": (_gps_track(5), "fit"),
    )
    streams = _DummyCtrl(tm)._discover_data_streams()
    keys = [s.key for s in streams]
    by_key = {s.key: s for s in streams}

    # Brak duplikatów: FIT wygrywa nad GPMF dla prędkości, dystansu, wysokości, kompasu, mapy
    assert "fit_enhanced_speed_text" in keys
    assert "speed_text" not in keys
    assert "fit_distance_text" in keys
    assert "dist_text" not in keys
    assert "fit_enhanced_altitude_text" in keys
    assert "alt_text" not in keys
    assert by_key["compass"].source == "fit"
    assert by_key["track_map"].source == "fit"

    # Bateria kamery w górnej grupie (Dane kamery), ze źródłem FIT
    assert by_key["fit_gopro_battery_text"].group == "camera"
    assert by_key["fit_gopro_battery_text"].source == "fit"

    # Speed 3D, Track 3D, Solar, Garmin Battery, Voltage w dolnej grupie
    for act_k in (
        "fit_speed_3d_text", "fit_track_3d_text", "fit_heart_rate_text",
        "fit_cadence_text", "fit_power_text", "fit_temperature_text",
        "fit_garmin_battery_percent_text", "fit_garmin_battery_voltage_text",
        "fit_solar_pct_text",
    ):
        assert act_k in by_key
        assert by_key[act_k].group == "activity"

    # Brak dopisków (FIT) / GPMF w głównej nazwie przycisku
    for s in streams:
        assert "(FIT)" not in s.display_name
        assert "GPMF" not in s.display_name


def test_dji_with_fit_exposes_lean_from_quaternions_and_dji_source():
    fit_ds = FitDataset({"heart_rate": _samples(5, 130.0), "enhanced_speed": _samples(5, 25.0)})
    tm = _DummyTelemetry(
        camera_make="DJI",
        camera_model="Osmo Action 6",
        iso_samples=_samples(5, 400.0),
        exposure_samples=_samples(5, 120.0),
        accelerometer_samples=_vec_samples(5),
        quaternion_samples=[(START + timedelta(seconds=i), (1.0, 0.0, 0.0, 0.0)) for i in range(5)],
        accel_x_samples=_samples(5, 0.2),
        has_imu_arrays=lambda: True,
        fit_gps_track=_gps_track(5),
        fit_data=fit_ds,
        resolve_gps_track=lambda src="auto": (_gps_track(5), "fit"),
    )
    streams = _DummyCtrl(tm)._discover_data_streams()
    by_key = {s.key: s for s in streams}

    assert by_key["time_display"].source == "dji"
    assert by_key["iso_text"].source == "dji"
    assert by_key["exposure_text"].source == "dji"
    assert by_key["lean_indicator"].group == "camera"
    assert by_key["lean_indicator"].source == "dji"
    assert by_key["accel_x_text"].group == "camera"
    assert by_key["accel_x_text"].source == "dji"
    assert by_key["fit_heart_rate_text"].group == "activity"
    assert by_key["fit_heart_rate_text"].source == "fit"


def test_insta360_with_fit_preserves_lazy_arrays():
    arr = np.column_stack([np.arange(10, dtype=np.float64), np.ones(10, dtype=np.float64)])
    lazy_ax = LazySampleList(arr, is_vector=False, tz_aware=True, audit_label="accel_x")
    lazy_gx = LazySampleList(arr, is_vector=False, tz_aware=True, audit_label="gyro_x")
    fit_ds = FitDataset({"cadence": _samples(5, 90.0)})
    tm = _DummyTelemetry(
        camera_make="Insta360",
        camera_model="Insta360 Ace Pro",
        iso_samples=_samples(5, 200.0),
        exposure_samples=_samples(5, 100.0),
        accel_x_samples=lazy_ax,
        gyro_x_samples=lazy_gx,
        has_imu_arrays=lambda: True,
        fit_gps_track=_gps_track(5),
        fit_data=fit_ds,
        resolve_gps_track=lambda src="auto": (_gps_track(5), "fit"),
    )
    streams = _DummyCtrl(tm)._discover_data_streams()
    by_key = {s.key: s for s in streams}

    assert lazy_ax._materialized is False
    assert lazy_gx._materialized is False
    assert by_key["time_display"].source == "insta360"
    assert by_key["accel_x_text"].source == "insta360"
    assert by_key["gyro_x_text"].source == "insta360"
    assert by_key["fit_cadence_text"].group == "activity"


def test_gpx_priority_over_gpmf_and_no_duplicates():
    tm = _DummyTelemetry(
        records=[{"stub": 1}],
        speed_samples=_samples(5, 20.0),
        track_samples=_samples(5, 100.0),
        alt_samples=_samples(5, 40.0),
        heading_samples=_samples(5, 180.0),
        slope_samples=_samples(5, 2.0),
        gps_track=_gps_track(5),
        gpx_speed_samples=_samples(5, 24.0),
        gpx_track_samples=_samples(5, 120.0),
        gpx_alt_samples=_samples(5, 45.0),
        gpx_heading_samples=_samples(5, 185.0),
        gpx_slope_samples=_samples(5, 2.5),
        gpx_hr_samples=_samples(5, 140.0),
        gpx_cad_samples=_samples(5, 80.0),
        gpx_power_samples=_samples(5, 200.0),
        gpx_atemp_samples=_samples(5, 19.0),
        gpx_battery_samples=_samples(5, 75.0),
        gpx_gps_track=_gps_track(5),
        resolve_gps_track=lambda src="auto": (_gps_track(5), "gpx"),
    )
    ctrl = _DummyCtrl(tm)
    streams = ctrl._discover_data_streams()
    by_key = {s.key: s for s in streams}

    assert by_key["track_map"].source == "gpx"
    assert by_key["speed_text"].source == "gpx"
    assert by_key["dist_text"].source == "gpx"
    assert by_key["alt_text"].source == "gpx"
    assert by_key["compass"].source == "gpx"
    assert by_key["slope_text"].source == "gpx"
    assert by_key["hr_text"].source == "gpx"
    assert by_key["cad_text"].source == "gpx"
    assert by_key["power_text"].source == "gpx"
    assert by_key["atemp_text"].source == "gpx"
    assert by_key["battery_text"].source == "gpx"
    assert len([s for s in streams if s.display_name == "Prędkość"]) == 1

    # Clicking speed_text creates indicator with winning GPX source
    ctrl._create_indicator("speed_text")
    assert ctrl.layout["indicators"]["speed_text"]["source"] == "gpx"


def test_no_gps_material_hides_activity_group(app, isolated_user):
    tm = _DummyTelemetry(
        records=[{"stub": 1}],
        iso_samples=_samples(5, 100.0),
        resolve_gps_track=lambda src="auto": ([], "none"),
    )
    streams = _DummyCtrl(tm)._discover_data_streams()
    bar = DataStreamBar()
    bar.show()
    bar.on_streams_ready(streams)
    app.processEvents()

    assert not bar.camera_group.isHidden()
    assert bar.activity_group.isHidden()
    assert bar.group_separator.isHidden()
    assert "track_map" not in bar._buttons
    bar.close()


# ══════════════════════════════════════════════════════════════════════════════
# 2-6. Pasek presetów: brak, dodawanie, wczytywanie, usuwanie, nadpisywanie,
#      wiele presetów, restart, motywy, PL/EN
# ══════════════════════════════════════════════════════════════════════════════


def test_preset_bar_empty_add_overwrite_load_delete_restart(app, isolated_user):
    from src.gui.qt.controller import AppController

    ctrl = AppController()
    ctrl._render_preview = lambda *a, **k: None
    ctrl.layout["indicators"]["iso_text"] = {"enabled": True, "label": "ISO", "x": 10.0, "y": 10.0, "form": "text"}
    ctrl.layout["telemetry_sync_offset_s"] = 4.2

    bar = DataStreamBar()
    bar.show()
    app.processEvents()

    # Brak zapisanych presetów -> pusta lista kafelków, obecny przycisk '+'
    assert len(bar._preset_tiles) == 0
    assert bar.add_preset_btn.text() == "+"

    # 1. Dodawanie nowego presetu 'Rower'
    rower_path = ctrl.get_presets_dir() / "Rower.json"
    with patch("src.gui.qt._mixins.preset_mixin.QFileDialog.getSaveFileName", return_value=(str(rower_path), "")):
        bar.add_preset_btn.click()
    app.processEvents()

    assert rower_path.is_file()
    assert [t.preset_name for t in bar._preset_tiles] == ["Rower"]
    assert bar._preset_tiles[0].load_btn.text().startswith("Ro")
    assert "Rower" in bar._preset_tiles[0].load_btn.toolTip()

    # 2. Próba nadpisania -> anulowanie zostawia stary plik bez zmian
    rower_path.write_text(json.dumps({"indicators": {"marker_old": {"enabled": True}}}), encoding="utf-8")
    with patch("src.gui.qt._mixins.preset_mixin.QFileDialog.getSaveFileName", return_value=(str(rower_path), "")), \
         patch("src.gui.qt._mixins.preset_mixin.QMessageBox.question", return_value=QMessageBox.No) as qmock:
        bar.add_preset_btn.click()
    assert qmock.called
    assert "marker_old" in json.loads(rower_path.read_text(encoding="utf-8"))["indicators"]

    # Potwierdzenie nadpisania aktualizuje plik bez zmiany bieżącego układu
    before_inds = dict(ctrl.layout["indicators"])
    with patch("src.gui.qt._mixins.preset_mixin.QFileDialog.getSaveFileName", return_value=(str(rower_path), "")), \
         patch("src.gui.qt._mixins.preset_mixin.QMessageBox.question", return_value=QMessageBox.Yes):
        bar.add_preset_btn.click()
    assert "iso_text" in json.loads(rower_path.read_text(encoding="utf-8"))["indicators"]
    assert ctrl.layout["indicators"] == before_inds

    # 3. Dodaj drugi preset 'Rower2' z innym układem
    rower2_path = ctrl.get_presets_dir() / "Rower2.json"
    rower2_path.write_text(json.dumps({"indicators": {"custom_rower2_text": {"enabled": True, "form": "text"}}}), encoding="utf-8")
    bar.refresh_presets()
    app.processEvents()
    assert [t.preset_name for t in bar._preset_tiles] == ["Rower", "Rower2"]

    # 4. Kliknięcie presetu -> anulowanie wczytania zostawia aktualny układ
    with patch("src.gui.qt._mixins.preset_mixin.QMessageBox.question", return_value=QMessageBox.No) as qmock:
        bar._preset_tiles[1].load_btn.click()
    assert "Rower2" in qmock.call_args[0][2]
    assert "iso_text" in ctrl.layout["indicators"]
    assert "custom_rower2_text" not in ctrl.layout["indicators"]

    # Potwierdzenie wczytania zmienia układ bez otwierania wideo / przygotowywania HUD
    prep_signals = []
    ctrl.signals.sig_hud_preparation.connect(prep_signals.append)
    with patch("src.gui.qt._mixins.preset_mixin.QMessageBox.question", return_value=QMessageBox.Yes):
        bar._preset_tiles[1].load_btn.click()
    assert "custom_rower2_text" in ctrl.layout["indicators"]
    assert "iso_text" not in ctrl.layout["indicators"]
    assert prep_signals == []

    # 5. Kliknięcie '-' w prawym górnym rogu: nie wywołuje wczytywania!
    tile_r = bar._preset_tiles[0]
    load_emitted = []
    tile_r.load_clicked.connect(load_emitted.append)

    # Anulowanie usunięcia zachowuje plik
    with patch("src.gui.qt._mixins.preset_mixin.QMessageBox.question", return_value=QMessageBox.No) as qmock:
        QTest.mouseClick(tile_r.delete_btn, Qt.LeftButton)
    assert load_emitted == []
    assert "Rower" in qmock.call_args[0][2]
    assert rower_path.is_file()

    # Potwierdzenie usunięcia usuwa wyłącznie Rower.json, układ niezmieniony
    with patch("src.gui.qt._mixins.preset_mixin.QMessageBox.question", return_value=QMessageBox.Yes):
        QTest.mouseClick(tile_r.delete_btn, Qt.LeftButton)
    app.processEvents()
    assert load_emitted == []
    assert not rower_path.is_file()
    assert rower2_path.is_file()
    assert "custom_rower2_text" in ctrl.layout["indicators"]
    assert [t.preset_name for t in bar._preset_tiles] == ["Rower2"]

    # Ochrona przed usunięciem pliku spoza katalogu presetów / def_layout.json
    outside = isolated_user / "def_layout.json"
    outside.write_text("{}", encoding="utf-8")
    with patch("src.gui.qt._mixins.preset_mixin.QMessageBox.question", return_value=QMessageBox.Yes):
        ctrl._on_preset_delete_requested(str(outside))
    assert outside.is_file()

    # 6. Ponowne uruchomienie (nowa instancja DataStreamBar) wczytuje presety automatycznie
    bar.close()
    bar2 = DataStreamBar()
    assert [t.preset_name for t in bar2._preset_tiles] == ["Rower2"]
    bar2.close()


def test_many_presets_horizontal_scroll_and_elided_tooltip_and_themes(app, isolated_user):
    from src.gui.qt.controller import AppController

    ctrl = AppController()
    pdir = ctrl.get_presets_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    long_name = "BardzoDlugaNazwaPresetuSzosowego"
    names = ["Rower", "Rower2", "Motocykl", long_name] + [f"Preset_{i:02d}" for i in range(20)]
    for n in names:
        (pdir / f"{n}.json").write_text('{"indicators":{}}', encoding="utf-8")

    ThemeManager.install(app, THEME_LIGHT)
    bar = DataStreamBar()
    bar.resize(520, 320)
    bar.show()
    bar.on_streams_ready([
        DataStream(key="time_display", display_name="Czas", source="gpmf", category="other", group="camera"),
        DataStream(key="track_map", display_name="Mapa", source="fit", category="gps", group="activity"),
    ])
    for _ in range(5):
        app.processEvents()

    assert len(bar._preset_tiles) == len(names)
    # Poziome przewijanie przy dużej liczbie presetów
    assert bar.preset_scroll.horizontalScrollBar().maximum() > 0
    # Brak sztucznego powiększania minimalnej szerokości
    assert bar.minimumSizeHint().width() < 400

    # Długa nazwa skrócona wizualnie, pełna w tooltipie
    long_tile = next(t for t in bar._preset_tiles if t.preset_name == long_name)
    assert long_name in long_tile.load_btn.toolTip()
    assert long_tile.load_btn.text() != long_name

    # Przełączanie motywów Jasny / Ciemny
    ThemeManager.instance().apply(THEME_DARK)
    app.processEvents()
    assert "#262a34" in long_tile.load_btn.styleSheet()

    ThemeManager.instance().apply(THEME_LIGHT)
    app.processEvents()
    assert "#ffffff" in long_tile.load_btn.styleSheet()
    bar.close()


@pytest.mark.parametrize(("lang", "cam_hdr", "act_hdr"), [
    ("pl", "Dane kamery", "Dane aktywności"),
    ("en", "Camera data", "Activity data"),
])
def test_pl_and_en_ui_labels(lang, cam_hdr, act_hdr, tmp_path):
    code = """
import sys
from PySide6.QtWidgets import QApplication
from src.export_paths import update_app_preferences
from src.gui.qt.i18n import install_language
from src.gui.qt.widgets.data_stream_bar import DataStreamBar
from src.gui.qt.models import DataStream

lang, cam_hdr, act_hdr = sys.argv[1:]
update_app_preferences({"ui_language": lang})
app = QApplication([])
install_language(app)
bar = DataStreamBar()
bar.on_streams_ready([
    DataStream(key="time_display", display_name="Czas", source="gpmf", category="other", group="camera"),
    DataStream(key="track_map", display_name="Mapa", source="fit", category="gps", group="activity"),
])
assert bar.camera_header.text() == cam_hdr, bar.camera_header.text()
assert bar.activity_header.text() == act_hdr, bar.activity_header.text()
"""
    env = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        PYTHONUTF8="1",
        APPDATA=str(tmp_path / "appdata"),
        LOCALAPPDATA=str(tmp_path / "localappdata"),
    )
    res = subprocess.run(
        [sys.executable, "-c", code, lang, cam_hdr, act_hdr],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
    )
    assert res.returncode == 0, res.stdout + res.stderr


def test_property_editor_hides_inactive_smoothing_and_preserves_active_smoothing(app, isolated_user):
    from PySide6.QtWidgets import QLabel
    from src.gui.qt.controller import AppController
    from src.gui.qt.models import get_schema_for_indicator
    from src.gui.qt.widgets.property_editor import PropertyEditor

    editor = PropertyEditor()
    for key, form in (
        ("speed_text", "gauge"),
        ("fit_heart_rate_text", "text"),
        ("lean_indicator", "lean"),
        ("track_map", "map"),
        ("time_display", "time"),
        ("accel_x_text", "text"),
    ):
        schema = get_schema_for_indicator(key, form)
        cfg = {"form": form, "enabled": True, "smoothing": 12}
        if key == "lean_indicator":
            cfg["lean_smoothing_s"] = 0.9
        elif key == "track_map":
            cfg["map_rotation_smoothing_s"] = 0.8
        editor.on_properties_ready(key, schema, cfg)
        assert not hasattr(editor, "_smoothing_spin")
        labels = [lbl.text() for lbl in editor.findChildren(QLabel)]
        assert "Wygładzanie:" not in labels
        assert "Smoothing:" not in labels

    # Active smoothing controls stay intact
    editor.on_properties_ready("lean_indicator", get_schema_for_indicator("lean_indicator", "lean"), {"form": "lean", "lean_smoothing_s": 0.9})
    assert "lean_smoothing_s" in editor._field_widgets
    assert float(editor._field_widgets["lean_smoothing_s"].value()) == pytest.approx(0.9)

    editor.on_properties_ready("track_map", get_schema_for_indicator("track_map", "map"), {"form": "map", "map_rotation_smoothing_s": 0.8})
    assert "map_rotation_smoothing_s" in editor._field_widgets
    assert float(editor._field_widgets["map_rotation_smoothing_s"].value()) == pytest.approx(0.8)

    # Legacy preset containing per-indicator "smoothing" and top-level "smoothing" loads cleanly
    ctrl = AppController()
    legacy_preset = ctrl.get_presets_dir() / "LegacySmooth.json"
    legacy_preset.parent.mkdir(parents=True, exist_ok=True)
    legacy_preset.write_text(
        json.dumps({
            "version": 6,
            "indicators": {
                "speed_text": {"enabled": True, "form": "text", "source": "gpmf", "field": "speed", "smoothing": 17},
                "lean_indicator": {"enabled": True, "form": "lean", "axis": "y", "lean_smoothing_s": 0.9, "smoothing": 9},
            },
            "smoothing": {"method": "moving_average", "strength": 3},
        }),
        encoding="utf-8",
    )
    assert ctrl._load_preset_from_path(legacy_preset) is True
    assert ctrl.layout["indicators"]["speed_text"]["smoothing"] == 17
    assert ctrl.layout["indicators"]["lean_indicator"]["lean_smoothing_s"] == pytest.approx(0.9)
    assert ctrl.layout["smoothing"] == {"method": "moving_average", "strength": 3}
    editor.close()


def test_synthetic_smoothing_0_vs_20_has_no_render_effect():
    from datetime import timezone
    from src.indicators.frame_data import prepare_overlay_frame_data
    from src.overlay_renderer import compose_overlay
    from src.telemetry_resolver import resolve_current_presentation

    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    speed_samples = [(t0 + timedelta(milliseconds=100 * i), 10.0 + (i % 5) * 15.0) for i in range(100)]
    alt_samples = [(t0 + timedelta(milliseconds=100 * i), 100.0 + (i % 5) * 30.0) for i in range(100)]
    trk_samples = [(t0 + timedelta(milliseconds=100 * i), float(i * 2.0)) for i in range(100)]
    iso_samples = [(t0 + timedelta(milliseconds=100 * i), 100.0 + (i % 5) * 200.0) for i in range(100)]
    temp_samples = [(t0 + timedelta(milliseconds=100 * i), 20.0 + (i % 5) * 5.0) for i in range(100)]
    dt_probe = t0 + timedelta(milliseconds=5040)

    assert resolve_current_presentation(speed_samples, dt_probe, "speed", {"smoothing": 0}) == resolve_current_presentation(
        speed_samples, dt_probe, "speed", {"smoothing": 20}
    )

    imgs = {}
    fds = {}
    font_path = r"C:\Windows\Fonts\arial.ttf"
    for sm in (0, 20):
        lay = {
            "video_width": 640,
            "video_height": 360,
            "indicators": {
                "speed_text": {"enabled": True, "form": "text", "source": "gpmf", "field": "speed", "x": 5, "y": 5, "size": 4, "smoothing": sm},
                "alt_text": {"enabled": True, "form": "text", "source": "gpmf", "field": "altitude", "x": 5, "y": 20, "size": 4, "smoothing": sm},
                "iso_text": {"enabled": True, "form": "text", "source": "gpmf", "field": "iso", "x": 5, "y": 35, "size": 4, "smoothing": sm},
                "temp_text": {"enabled": True, "form": "text", "source": "gpmf", "field": "temperature", "x": 5, "y": 50, "size": 4, "smoothing": sm},
            },
        }
        fd = prepare_overlay_frame_data(
            layout=lay, target_dt=dt_probe, tz_offset_hours=0.0, start_dt_utc=t0,
            speed_samples=speed_samples, track_samples=trk_samples, alt_samples=alt_samples,
            iso_samples=iso_samples, temperature_samples=temp_samples,
        )
        fds[sm] = {k: fd[k] for k in ("speed_value", "alt_value", "iso_value", "temp_value")}
        imgs[sm] = np.asarray(compose_overlay(640, 360, lay, font_path, **fd))

    assert fds[0] == fds[20]
    assert int(np.abs(imgs[0].astype(int) - imgs[20].astype(int)).max()) == 0

