"""Comprehensive test suite for Intel Power & Energy Monitoring (Level Zero & Battery Fallback).

Covers:
- Level Zero device enumeration, target device matching, and multi-adapter discovery
- Power domain detection (CARD, PACKAGE, GPU, MEMORY) and strict non-overlapping policy
- Permission policy: unprivileged operation; admin_required ONLY on confirmed permission error
- Missing ze_loader.dll and missing energy counter handling
- Data correctness: counter wrap/reset, outlier/spike rejection, time-weighted average, Wh accumulation
- Stale reading detection when updates stop
- Lightweight system battery backend (AC online vs discharging on battery)
- Live host telemetry without administrator privileges
- Export log and PowerSnapshot integration
"""
from __future__ import annotations

import ctypes
import math
import os
import time
from unittest.mock import MagicMock, patch
import pytest

from PySide6.QtWidgets import QApplication, QMessageBox

from src.monitoring.intel_power_monitor import (
    IntelPowerMonitor,
    _LevelZeroSysmanBackend,
    _SystemBatteryBackend,
    is_admin,
    get_intel_cpu_label,
    ZES_POWER_DOMAIN_CARD,
    ZES_POWER_DOMAIN_PACKAGE,
    ZES_POWER_DOMAIN_GPU,
    ZES_POWER_DOMAIN_MEMORY,
    ZE_RESULT_SUCCESS,
    ZE_RESULT_ERROR_INSUFFICIENT_PERMISSIONS,
)
from src.monitoring.power_stats import freeze_power_stats, format_power, PowerSnapshot


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_is_admin_returns_bool():
    """Verify is_admin() returns a boolean and does not raise."""
    res = is_admin()
    assert isinstance(res, bool)


def test_get_intel_cpu_label(monkeypatch):
    """CPU label: Intel brand strings are shortened to the model, any other CPU keeps its cleaned name.

    The registry value is injected so the contract is checked on every host (the old assertion only
    held on Intel machines and failed on the AMD Ryzen station); the live host is checked too.
    """
    import winreg

    real_label = get_intel_cpu_label()
    assert isinstance(real_label, str) and real_label

    def fake_registry(name):
        monkeypatch.setattr(winreg, "OpenKey", lambda *a, **k: object())
        monkeypatch.setattr(winreg, "QueryValueEx", lambda key, value: (name, 1))
        monkeypatch.setattr(winreg, "CloseKey", lambda key: None)

    fake_registry("12th Gen Intel(R) Core(TM) i7-1265U")
    assert get_intel_cpu_label() == "Intel i7-1265U"
    fake_registry("Intel(R) Core(TM) Ultra 7 155H")
    assert get_intel_cpu_label() == "Intel Ultra 7 155H"
    fake_registry("AMD Ryzen 7 7730U with Radeon Graphics         ")
    assert get_intel_cpu_label() == "AMD Ryzen 7 7730U with Radeon Graphics"


def test_real_hardware_level_zero_without_admin():
    """Verify live Intel Level Zero Sysman operates without administrator privileges."""
    mon = IntelPowerMonitor(sample_hz=5.0)
    assert isinstance(mon.admin_rights, bool)

    if mon.active:
        # We are on the Intel machine: verify backend scope and domains
        assert "Intel" in mon.measurement_source or "Package" in mon.measurement_source or "GPU" in mon.measurement_source
        assert mon.admin_required is False
        assert mon.start() is True
        time.sleep(0.4)
        stats = mon.get_stats()
        assert stats["active"] is True
        assert stats["admin_required"] is False
        assert stats["measurement"] == mon.measurement_source
        assert isinstance(stats["samples"], int)

        final = mon.stop()
        assert final["active"] is False
        snapshot = freeze_power_stats(mon)
        assert snapshot.source == mon.measurement_source
        if snapshot.samples >= 2:
            assert snapshot.avg_w is not None and snapshot.avg_w >= 0.0
            assert snapshot.energy_wh is not None and snapshot.energy_wh >= 0.0
    else:
        # If running in environment without ze_loader.dll
        assert mon.start() is False


def test_missing_dll_does_not_require_admin():
    """Requirement 3: Missing ze_loader.dll must NOT set admin_required=True."""
    with patch("ctypes.WinDLL", side_effect=OSError("ze_loader.dll not found")):
        with patch.object(_SystemBatteryBackend, "is_on_battery_discharging", return_value=False):
            mon = IntelPowerMonitor()
            assert mon.active is False
            assert mon.admin_required is False
            assert "ze_loader.dll" in mon.error or "nie znaleziono" in mon.error.lower()


def test_missing_counter_does_not_require_admin():
    """Requirement 3: Missing or unsupported energy counter must NOT set admin_required=True."""
    with patch.object(_LevelZeroSysmanBackend, "__init__", side_effect=RuntimeError("No active power domain")):
        with patch.object(_SystemBatteryBackend, "is_on_battery_discharging", return_value=False):
            mon = IntelPowerMonitor()
            assert mon.active is False
            assert mon.admin_required is False
            assert "No active power domain" in mon.error


def test_confirmed_permission_error_sets_admin_required():
    """Requirement 3: ONLY confirmed permission error sets admin_required=True."""
    with patch.object(_LevelZeroSysmanBackend, "__init__", side_effect=PermissionError("Access Denied")):
        with patch.object(_SystemBatteryBackend, "is_on_battery_discharging", return_value=False):
            mon = IntelPowerMonitor()
            assert mon.active is False
            assert mon.admin_required is True
            assert "administratora" in mon.format_status().lower()

            snap = freeze_power_stats(mon)
            assert snap.current_w is None


def test_level_zero_domain_detection_and_non_overlapping():
    """Requirement 1: Recognize domains (CARD, PACKAGE, GPU) and do NOT sum overlapping domains."""
    # Mock backend discovery with multiple domains on an Intel device (e.g. CARD + PACKAGE + GPU)
    with patch("ctypes.WinDLL") as mock_windll:
        mock_dll = MagicMock()
        mock_windll.return_value = mock_dll

        mock_dll.zesInit.return_value = ZE_RESULT_SUCCESS

        def fake_driver_get(cnt_ptr, arr):
            cnt_ptr._obj.value = 1
            if arr is not None:
                arr[0] = 1001
            return ZE_RESULT_SUCCESS

        mock_dll.zesDriverGet.side_effect = fake_driver_get

        def fake_device_get(drv, cnt_ptr, arr):
            cnt_ptr._obj.value = 1
            if arr is not None:
                arr[0] = 2001
            return ZE_RESULT_SUCCESS

        mock_dll.zesDeviceGet.side_effect = fake_device_get

        def fake_device_props(dev, props_ptr):
            p = props_ptr._obj
            p.vendorId = 0x8086
            p.deviceId = 0x5690
            p.name = b"Intel(R) Arc(TM) A770 Graphics"
            return ZE_RESULT_SUCCESS

        mock_dll.zesDeviceGetProperties.side_effect = fake_device_props

        # 3 domains available: CARD (1), PACKAGE (2), GPU (5)
        def fake_enum_power(dev, cnt_ptr, arr):
            cnt_ptr._obj.value = 3
            if arr is not None:
                arr[0] = 3001
                arr[1] = 3002
                arr[2] = 3003
            return ZE_RESULT_SUCCESS

        mock_dll.zesDeviceEnumPowerDomains.side_effect = fake_enum_power

        def fake_power_props(h_pwr, props_ptr):
            p = props_ptr._obj
            if p.pNext:
                ext = ctypes.cast(p.pNext, ctypes.POINTER(_LevelZeroSysmanBackend.__module__ and ctypes.c_void_p))
                # Set domain based on handle: 3001 -> CARD (1), 3002 -> PACKAGE (2), 3003 -> GPU (5)
                # In ctypes memory: domain is at offset 8 (stype=0..4, pNext=8..16, domain=16..20)
                dom_val = 1 if h_pwr == 3001 else (2 if h_pwr == 3002 else 5)
                ext_addr = p.pNext
                ctypes.cast(ext_addr + 16, ctypes.POINTER(ctypes.c_uint32))[0] = dom_val
            return ZE_RESULT_SUCCESS

        mock_dll.zesPowerGetProperties.side_effect = fake_power_props
        mock_dll.zesPowerGetEnergyCounter.return_value = ZE_RESULT_SUCCESS

        backend = _LevelZeroSysmanBackend()
        # Verify that only ONE canonical domain is chosen (GPU core prioritized over CARD and PACKAGE, not summed!)
        assert backend.power_domain == 3003
        assert backend.domain_type == ZES_POWER_DOMAIN_GPU
        assert "Arc" in backend.device_name
        assert "GPU Core" in backend.domain_name
        assert backend.measurement_source == "Intel Level Zero GPU Core"


def test_data_correctness_counter_wrap_and_spike_rejection():
    """Requirement 4: Handle counter reset/wrap cleanly, reject NaN/Inf and spikes > 1000W."""
    mon = IntelPowerMonitor(enabled=False)
    mon.enabled = True
    mon.active = True
    mon.cpu_label = "Intel i7-1265U"
    mon.measurement_source = "Intel Level Zero Package (SoC/RAPL)"
    mon.sample_interval = 0.02

    class FlakyLZ:
        def __init__(self):
            self.seq = [
                (10_000_000, 1_000_000),      # Initial baseline
                (15_000_000, 2_000_000),      # +5 J in 1 s -> 5.0 W (valid)
                (5_000_000, 2_500_000),       # Counter RESET (energy jumped down from 15M to 5M) -> skip!
                (10_000_000, 3_500_000),      # +5 J in 1 s -> 5.0 W (valid)
                (2_000_000_000, 3_501_000),   # Massive spike (+1990 J in 1 ms = 1,990,000 W) -> rejected!
                (16_000_000, 4_500_000),      # +6 J in 1 s -> 6.0 W (valid)
            ]
            self.idx = 0

        def read_energy_counter(self):
            if self.idx < len(self.seq):
                val = self.seq[self.idx]
                self.idx += 1
                return val
            return self.seq[-1][0] + (self.idx * 1_000_000), self.seq[-1][1] + (self.idx * 1_000_000)

        def close(self):
            pass

    mon._lz_backend = FlakyLZ()
    assert mon.start() is True
    time.sleep(0.18)
    stats = mon.get_stats()
    mon.stop()

    # The massive spike (>1000W) and negative delta must be rejected
    assert stats["samples"] >= 2
    assert stats["max_w"] is not None and stats["max_w"] < 100.0  # Must not be ~1,990,000 W!
    assert stats["avg_w"] is not None and stats["avg_w"] < 100.0
    assert stats["energy_wh"] >= 0.0


def test_time_weighted_average_and_wh_calculation():
    """Requirement 4: Verify time-weighted average is mathematically exact."""
    mon = IntelPowerMonitor(enabled=False)
    mon.enabled = True
    mon.active = True
    mon.measurement_source = "Intel Level Zero Package (SoC/RAPL)"
    mon.sample_interval = 0.02

    class ExactLZ:
        def __init__(self):
            # 10s at 10W (100 J), followed by 10s at 20W (200 J)
            # Total energy = 300 J = 300 / 3600 Wh = 0.0833 Wh
            # Time-weighted average = 300 J / 20 s = 15.0 W
            self.readings = [
                (0, 0),                       # t=0
                (100_000_000, 10_000_000),     # t=10s, 100 J (10 W)
                (300_000_000, 20_000_000),     # t=20s, +200 J in 10s (20 W)
            ]
            self.idx = 0

        def read_energy_counter(self):
            if self.idx < len(self.readings):
                val = self.readings[self.idx]
                self.idx += 1
                return val
            return self.readings[-1]

        def close(self):
            pass

    mon._lz_backend = ExactLZ()
    mon.start()
    time.sleep(0.1)
    stats = mon.stop()

    assert stats["samples"] == 2
    assert abs(stats["current_w"] - 20.0) < 0.01
    assert abs(stats["max_w"] - 20.0) < 0.01
    assert abs(stats["avg_w"] - 15.0) < 0.01
    assert abs(stats["energy_wh"] - (300.0 / 3600.0)) < 0.0001


def test_stale_readings_detection():
    """Requirement 4: When samples stop arriving, latest_valid must become False and current_w None."""
    mon = IntelPowerMonitor(enabled=False)
    mon.enabled = True
    mon.active = True
    mon.sample_interval = 0.02
    mon.samples = 5
    mon.current_w = 12.5
    mon.avg_w = 11.0
    mon._latest_valid = True
    # Last sample was 1 second ago (> 2.5 * 0.02s)
    mon._last_sample_mono = time.monotonic() - 1.0

    stats = mon.get_stats()
    assert stats["latest_valid"] is False
    assert stats["current_w"] is None
    # Historical cumulative metrics remain intact
    assert stats["avg_w"] == 11.0


def test_lightweight_battery_backend_ac_vs_discharging():
    """Requirement 2: On AC power, battery discharge returns None; on battery, reports Watts."""
    bat = _SystemBatteryBackend()

    # Mock AC power online:
    with patch.object(bat, "_powrprof") as mock_pow:
        def fake_call_ac(sub, in_b, in_sz, out_b, out_sz):
            sbs = out_b._obj
            sbs.AcOnLine = True
            sbs.Discharging = False
            sbs.Rate = 0
            return 0

        mock_pow.CallNtPowerInformation.side_effect = fake_call_ac
        assert bat.read_discharge_w() is None
        assert bat.is_on_battery_discharging() is False

        # Mock on battery discharging at 9500 mW (9.5 W):
        def fake_call_bat(sub, in_b, in_sz, out_b, out_sz):
            sbs = out_b._obj
            sbs.AcOnLine = False
            sbs.Discharging = True
            sbs.Rate = -9500
            return 0

        mock_pow.CallNtPowerInformation.side_effect = fake_call_bat
        rate = bat.read_discharge_w()
        assert rate is not None
        assert abs(rate - 9.5) < 0.01
        assert bat.is_on_battery_discharging() is True


def test_export_log_contains_intel_power_and_admin_status(tmp_path):
    """Requirement 5: Verify export log records admin privileges and PowerSnapshot."""
    from src.export_log import begin_export_log_session, end_export_log_session
    log_file = tmp_path / "intel_render.log"

    begin_export_log_session(
        log_file,
        output="test_output.mp4",
        backend="INTEL",
        encoder="qsv",
        codec="hevc",
    )
    content = log_file.read_text(encoding="utf-8")
    assert "[SPORTCAMHUD EXPORT LOG SESSION START]" in content
    assert "Target Backend:   INTEL" in content

    # Simulate final snapshot with Intel Level Zero telemetry
    power_stats = {
        "source": "Intel Level Zero Package (SoC/RAPL)",
        "current_w": 14.2,
        "avg_w": 13.8,
        "max_w": 22.1,
        "energy_wh": 0.452,
        "samples": 120,
        "partial": False,
    }

    end_export_log_session(
        log_file,
        "completed",
        detail="output=test_output.mp4",
        stats={
            "frames_rendered": 500,
            "render_fps": 35.0,
            "power_monitoring": power_stats,
        },
    )
    final_content = log_file.read_text(encoding="utf-8")
    # P10.30 contract (src/monitoring/power_stats.format_power): non-CPU sources are labelled
    # "GPU Board Power — <source>" so they are never confused with CPU Package Power.
    assert "Moc (GPU Board Power — Intel Level Zero Package (SoC/RAPL))" in final_content
    assert "13.8 W" in final_content
    assert "0.452 Wh" in final_content
