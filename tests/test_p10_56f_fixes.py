"""Targeted regression tests for P10.56F (localization, GPU detection, 125% DPI scaling, UTF-8 BOM prefs)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


def test_app_preferences_reads_utf8_and_bom_writes_utf8_no_bom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src import export_paths

    pref_file = tmp_path / "SportCamHUD" / "app_preferences.json"
    pref_file.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(export_paths, "preferences_path", lambda: pref_file)

    # 1. Write with UTF-8 BOM (e.g. Notepad / PowerShell Set-Content)
    payload = {"ui_language": "English", "default_export_dir": "D:/Exports"}
    pref_file.write_bytes(b"\xef\xbb\xbf" + json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    assert export_paths.load_app_preferences() == payload
    assert export_paths.load_default_export_dir() == "D:/Exports"

    # 2. Update preserves existing keys and writes UTF-8 WITHOUT BOM
    export_paths.update_app_preferences({"export_logging_enabled": True})
    raw = pref_file.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    parsed = json.loads(raw.decode("utf-8"))
    assert parsed["ui_language"] == "English"
    assert parsed["default_export_dir"] == "D:/Exports"
    assert parsed["export_logging_enabled"] is True


def test_get_gpus_uses_dxgi_deduplicates_and_keeps_multi_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.gui.qt import hardware_info

    # Simulate DXGI returning one physical GPU twice (multi-monitor/RDP) plus a second distinct GPU.
    fake_dxgi = [
        {"name": "NVIDIA GeForce RTX 5070 Ti", "vendor_id": 0x10DE, "device_id": 0x2C05, "driver_version": "32.0.16.1088"},
        {"name": "Intel(R) UHD Graphics 770", "vendor_id": 0x8086, "device_id": 0x4680, "driver_version": "31.0.101.5522"},
    ]
    monkeypatch.setattr(hardware_info, "_enumerate_dxgi_physical_gpus", lambda: fake_dxgi)
    gpus = hardware_info._get_gpus()
    assert len(gpus) == 2
    assert "NVIDIA GeForce RTX 5070 Ti" in gpus[0]
    assert "32.0.16.1088" in gpus[0]
    assert "Intel(R) UHD Graphics 770" in gpus[1]
    assert "31.0.101.5522" in gpus[1]
    assert not any("4070" in g for g in gpus)


def test_real_dxgi_gpus_excludes_historical_rtx4070_if_present() -> None:
    if os.name != "nt":
        pytest.skip("Windows DXGI test")
    from src.gui.qt.hardware_info import _enumerate_dxgi_physical_gpus, _get_gpus

    dxgi_gpus = _enumerate_dxgi_physical_gpus()
    if not dxgi_gpus:
        pytest.skip("No DXGI physical GPUs in headless environment")
    gpus = _get_gpus()
    assert len(gpus) == len(dxgi_gpus)
    assert all("basic" not in g.lower() and "remote" not in g.lower() for g in gpus)


@pytest.mark.parametrize("language", ["pl", "en"])
def test_i18n_dynamic_strings_and_monitors(language: str, tmp_path: Path) -> None:
    code = r"""
import sys
import time
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from src.export_paths import update_app_preferences
from src.gui.qt.i18n import install_language, tr, tr_text
from src.gui.hud_preparation import HudPreparation
from src.monitoring.nvml_monitor import NvmlPowerMonitor
from src.monitoring.intel_power_monitor import IntelPowerMonitor
from src.monitoring.adlx_monitor import AdlxPowerMonitor
from src.monitoring.cpu_power_monitor import CpuPowerMonitor
from src.gui.qt.tabs.render_tab import RenderTab

lang = sys.argv[1]
update_app_preferences({"ui_language": "Polski" if lang == "pl" else "English"})
app = QApplication([])
assert install_language(app) == lang

# 1. Nested HUD prep stage
msg = tr_text("Przygotowanie HUD — 98% · Zasoby GPU i mapa")
if lang == "en":
    assert msg == "HUD preparation — 98% · GPU resources and map", msg
else:
    assert msg == "Przygotowanie HUD — 98% · Zasoby GPU i mapa", msg

# 2. HudPreparation snapshot title/ready
prep = HudPreparation(1, lambda _s: None)
snap = prep.snapshot()
if lang == "en":
    assert snap["title"] == "Preparing indicators…", snap
    assert snap["stage_label"] == "Done", snap
else:
    assert snap["title"] == "Przygotowywanie wskaźników...", snap
    assert snap["stage_label"] == "Gotowe", snap

# 3. Frame / Klatka
assert tr("Frame") == ("Klatka" if lang == "pl" else "Frame")

# 4. Esri status + layout error & attribution
esri_msg = tr_text("Połączono — Zwiększ rozmiar mapy: atrybucja Esri nie mieści się na mapie")
esri_attr = tr_text("Esri: brak wymaganej atrybucji; sprawdź połączenie w Ustawienia → Integracje.")
if lang == "en":
    assert "Connected" in esri_msg and "Increase the map size" in esri_msg, esri_msg
    assert "Esri: missing required attribution" in esri_attr, esri_attr
else:
    assert "Połączono" in esri_msg

# 5. Power monitors (NVML, Intel, ADLX, CPU)
nv = NvmlPowerMonitor()
nv.active, nv.samples, nv.current_w, nv.avg_w, nv.max_w, nv.energy_wh = True, 5, 42.0, 40.0, 50.0, 0.12
nv_txt = RenderTab._format_monitor_power(nv)
if lang == "en":
    assert nv_txt == "Power: 42W (avg 40W, max 50W, 0.12Wh)", nv_txt
else:
    assert nv_txt == "Moc: 42W (śr 40W, max 50W, 0.12Wh)", nv_txt

intel_mon = IntelPowerMonitor()
intel_mon.active, intel_mon.admin_required, intel_mon.admin_rights = False, True, False
intel_diag = RenderTab._format_monitor_power(intel_mon)
if lang == "en":
    assert intel_diag == "Power: requires administrator privileges", intel_diag
else:
    assert intel_diag == "Moc: wymaga uprawnień administratora", intel_diag
intel_mon.active, intel_mon.samples, intel_mon.current_w, intel_mon.avg_w, intel_mon.max_w, intel_mon.energy_wh = True, 3, 18.0, 15.0, 22.0, 0.03
intel_mon._last_sample_mono = time.monotonic()
intel_txt = RenderTab._format_monitor_power(intel_mon)
if lang == "en":
    assert intel_txt == "Power: 18W (avg 15W, max 22W, 0.03Wh)", intel_txt
else:
    assert intel_txt == "Moc: 18W (śr 15W, max 22W, 0.03Wh)", intel_txt

adlx = AdlxPowerMonitor()
adlx.error, adlx._latest_valid = "unavail", False
adlx_diag = RenderTab._format_monitor_power(adlx)
if lang == "en":
    assert adlx_diag == "ADLX: measurement unavailable", adlx_diag
else:
    assert adlx_diag == "ADLX: pomiar niedostępny", adlx_diag
adlx.active, adlx.samples, adlx._latest_valid, adlx.error = True, 4, True, ""
adlx.kind, adlx.current_w, adlx.avg_w, adlx.max_w, adlx.energy_wh = "Total Board Power", 110.0, 95.0, 130.0, 0.25
adlx_txt = RenderTab._format_monitor_power(adlx)
if lang == "en":
    assert adlx_txt == "Total Board Power: 110W (avg 95W, max 130W, 0.25Wh)", adlx_txt
else:
    assert adlx_txt == "Total Board Power: 110W (śr 95W, max 130W, 0.25Wh)", adlx_txt

cpu_mon = CpuPowerMonitor(enabled=False)
cpu_mon.samples, cpu_mon.current_w, cpu_mon.max_w, cpu_mon.energy_wh, cpu_mon.duration_s = 3, 65.0, 80.0, 0.1, 10.0
cpu_txt = RenderTab._format_monitor_power(cpu_mon)
if lang == "en":
    assert "Power (CPU Package Power):" in cpu_txt and "average" in cpu_txt and "CPU energy" in cpu_txt, cpu_txt
else:
    assert "Moc (CPU Package Power):" in cpu_txt and "średnia" in cpu_txt and "energia CPU" in cpu_txt, cpu_txt

# 6. Codec Recommended / Zalecany suffix in _populate_intel_codecs
rt = RenderTab()
with patch("src.ffmpeg.intel_native_exporter.query_intel_capabilities", return_value={"AV1_10BIT": False, "HEVC_10BIT": True, "H264_8BIT": True, "HEVC_8BIT": True}):
    rt._populate_intel_codecs(preserve_selection=False)
hevc_label = rt.cmb_intel_codec.itemText(rt.cmb_intel_codec.findData("hevc"))
if lang == "en":
    assert hevc_label == "H.265 — Main10 (10-bit) (Recommended)", hevc_label
else:
    assert hevc_label == "H.265 — Main10 (10-bit) (Zalecany)", hevc_label
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1", APPDATA=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-c", code, language],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("language", ["pl", "en"])
def test_export_tab_fits_1200x768_at_125_dpi(language: str, tmp_path: Path) -> None:
    code = r"""
import os, sys
from PySide6.QtWidgets import QApplication, QScrollArea
from src.export_paths import update_app_preferences
from src.gui.qt.i18n import install_language
from src.gui.qt.main_window import MainWindow

lang = sys.argv[1]
update_app_preferences({"ui_language": "Polski" if lang == "pl" else "English"})
app = QApplication([])
assert install_language(app) == lang
win = MainWindow()
assert win.minimumWidth() <= 1200 and win.minimumHeight() <= 768
win.resize(1200, 768)
win.tabs.setCurrentWidget(win._render_tab)
win.show()
app.processEvents()
rt = win._render_tab
rt._update_preview_width()
app.processEvents()
assert win.width() == 1200 and win.height() == 768
assert rt.right_panel.geometry().right() < rt.width()
scroll = rt.right_panel.findChild(QScrollArea)
assert scroll is not None
assert scroll.widget().minimumSizeHint().width() <= scroll.viewport().width()
assert rt.btn_render.geometry().bottom() <= rt.right_panel.height()
assert rt.btn_cancel.geometry().bottom() <= rt.right_panel.height()
win.close()
"""
    env = dict(
        os.environ,
        QT_SCALE_FACTOR="1.25",
        PYTHONUTF8="1",
        APPDATA=str(tmp_path),
    )
    env.pop("QT_QPA_PLATFORM", None)
    result = subprocess.run(
        [sys.executable, "-c", code, language],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr
