"""Unit tests for CpuPowerMonitor on Windows 11 (Ryzen 7 7730U telemetry sources)."""
from unittest.mock import MagicMock, patch
import time
import pytest

from src.monitoring.cpu_power_monitor import CpuPowerMonitor
from src.monitoring import cpu_power_monitor as cpm
from src.monitoring.power_stats import freeze_power_stats, format_power, PowerSnapshot


@pytest.fixture(autouse=True)
def _no_real_coretemp(monkeypatch):
    """Mock-only tests: never read the Core Temp instance running on the dev machine."""
    def missing():
        raise RuntimeError("brak Core Temp")
    monkeypatch.setattr(cpm, "coretemp_package_power", missing)
    monkeypatch.setattr(cpm, "_coretemp_seen", [b"", 0.0])


def _coretemp_raw(power=(6.9,), version=2, supported=1, cpus=1, cores=8, tdp=15):
    data = cpm.CoreTempSharedDataEx()
    data.uiStructVersion, data.ucPowerSupported = version, supported
    data.uiCPUCnt, data.uiCoreCnt = cpus, cores
    data.ucTdpSupported, data.uiTdp[0] = 1, tdp
    for i, watts in enumerate(power):
        data.fPower[i] = watts
    return bytes(data)


def test_coretemp_struct_layout_matches_sdk():
    s = cpm.CoreTempSharedDataEx
    assert cpm.C.sizeof(s) == 4740
    assert (s.uiCoreCnt.offset, s.fTemp.offset, s.sCPUName.offset) == (1536, 1544, 2584)
    assert (s.ucPowerSupported.offset, s.uiStructVersion.offset) == (2687, 2688)
    assert (s.uiTdp.offset, s.fPower.offset, s.fMultipliers.offset) == (2692, 3204, 3716)


def test_coretemp_parse_package_power_not_tdp():
    assert cpm.parse_coretemp_package_power(_coretemp_raw()) == pytest.approx(6.9)


@pytest.mark.parametrize("kwargs", [
    dict(version=1), dict(supported=0), dict(cpus=2), dict(cores=0),
    dict(power=(0.0,)), dict(power=(float("nan"),)), dict(power=(-1.0,)),
    dict(power=(6.9, 3.1)),  # several entries: not provably the package sensor
])
def test_coretemp_parse_rejects_unusable_data(kwargs):
    with pytest.raises(RuntimeError):
        cpm.parse_coretemp_package_power(_coretemp_raw(**kwargs))


def test_coretemp_parse_rejects_short_mapping():
    with pytest.raises(RuntimeError):
        cpm.parse_coretemp_package_power(_coretemp_raw()[:2692])


def test_coretemp_preferred_and_survives_restart():
    """Core Temp closed mid-export and started again: totals kept, sensor reconnects."""
    script = [7.0, 9.0, RuntimeError("Core Temp zamknięty"), RuntimeError("Core Temp zamknięty"), 11.0]

    def reader():
        item = script.pop(0) if script else 11.0
        if isinstance(item, Exception):
            raise item
        return item

    with patch("src.monitoring.cpu_power_monitor.coretemp_package_power", side_effect=reader),          patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", side_effect=RuntimeError("brak")),          patch("src.monitoring.cpu_power_monitor.lhm_package_power", side_effect=RuntimeError("brak")),          patch("src.monitoring.cpu_power_monitor.ohm_package_power", side_effect=RuntimeError("brak")):
        mon = CpuPowerMonitor(interval=0.01, enabled=True)
        # shorten the 2 s reconnect back-off
        mon._stop.wait = lambda timeout=None, _w=mon._stop.wait: _w(0.01)
        mon.start()
        time.sleep(0.25)
        stats = mon.stop()
    assert stats["measurement"] == "Core Temp CPU Package Power"
    assert stats["max_w"] == 11.0 and stats["current_w"] == 11.0
    assert stats["samples"] >= 4 and stats["energy_wh"] > 0


def test_cpu_power_hidden_without_admin():
    """Normal (non-elevated) start: no thread, no reads, nothing shown anywhere."""
    with patch("src.monitoring.cpu_power_monitor.coretemp_package_power", return_value=6.9) as reader:
        mon = CpuPowerMonitor(interval=0.01, enabled=False)
        mon.start()
        time.sleep(0.03)
        assert mon._thread is None and reader.call_count == 0
        assert mon.format_status() == ""
        snap = freeze_power_stats(mon)
    assert format_power(snap) == "" and format_power(snap, compact=True) == ""
    assert "administrator" in snap.reason


def test_cpu_power_default_follows_elevation():
    with patch("src.monitoring.cpu_power_monitor.is_elevated", return_value=False):
        assert CpuPowerMonitor().enabled is False
    with patch("src.monitoring.cpu_power_monitor.is_elevated", return_value=True):
        assert CpuPowerMonitor().enabled is True


def test_cpu_power_monitor_unavailable_diagnostics():
    """When neither HWiNFO nor LibreHardwareMonitor is running, monitor reports 'niedostępne' with reasons."""
    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", side_effect=RuntimeError("brak HWiNFO")), \
         patch("src.monitoring.cpu_power_monitor.lhm_package_power", side_effect=RuntimeError("brak LHM")):
        mon = CpuPowerMonitor(interval=0.01, enabled=True)
        mon.start()
        time.sleep(0.05)
        stats = mon.stop()

        assert stats["measurement"] == "CPU Package Power"
        assert stats["samples"] == 0
        assert stats["current_w"] is None
        assert "brak HWiNFO" in stats["reason"]
        assert "brak LHM" in stats["reason"]

        snap = freeze_power_stats(mon)
        assert snap.current_w is None
        # Unavailable CPU power hides the field; the reason stays in the log only.
        assert format_power(snap) == "" and mon.format_status() == ""
        assert "brak Core Temp" in snap.reason


def test_cpu_power_monitor_hwinfo_success():
    """When HWiNFO shared memory provides CPU Package Power, stats and energy are calculated."""
    mock_samples = [15.0, 20.0, 25.0]
    sample_iter = iter(mock_samples)

    def mock_hwinfo():
        try:
            return next(sample_iter)
        except StopIteration:
            return 25.0

    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", side_effect=mock_hwinfo):
        mon = CpuPowerMonitor(interval=0.01, enabled=True)
        mon.start()
        time.sleep(0.06)
        stats = mon.stop()

        assert stats["samples"] >= 2
        assert stats["measurement"] == "HWiNFO CPU Package Power"
        assert stats["max_w"] >= 20.0
        assert stats["avg_w"] is not None
        assert stats["energy_wh"] is not None

        snap = freeze_power_stats(mon)
        assert snap.current_w is not None
        formatted = format_power(snap)
        assert "Moc (HWiNFO CPU Package Power):" in formatted
        assert "W" in formatted
        assert "Wh" in formatted


def test_cpu_power_monitor_lhm_success():
    """When LibreHardwareMonitor provides CPU Package Power, source name and stats reflect LHM."""
    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", side_effect=RuntimeError("brak")), \
         patch("src.monitoring.cpu_power_monitor.lhm_package_power", return_value=18.5):
        mon = CpuPowerMonitor(interval=0.01, enabled=True)
        mon.start()
        time.sleep(0.04)
        stats = mon.stop()

        assert stats["samples"] >= 1
        assert stats["measurement"] == "LibreHardwareMonitor CPU Package Power"
        assert stats["current_w"] == 18.5


def test_cpu_power_monitor_ohm_success():
    """When OpenHardwareMonitor provides CPU Package Power, source name and stats reflect OHM."""
    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", side_effect=RuntimeError("brak")), \
         patch("src.monitoring.cpu_power_monitor.lhm_package_power", side_effect=RuntimeError("brak")), \
         patch("src.monitoring.cpu_power_monitor.ohm_package_power", return_value=21.2):
        mon = CpuPowerMonitor(interval=0.01, enabled=True)
        mon.start()
        time.sleep(0.04)
        stats = mon.stop()

        assert stats["samples"] >= 1
        assert stats["measurement"] == "OpenHardwareMonitor CPU Package Power"
        assert stats["current_w"] == 21.2


def test_cpu_power_monitor_cancellation():
    """When export is cancelled, freeze_power_stats with partial=True marks snapshot partial."""
    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", return_value=22.0):
        mon = CpuPowerMonitor(interval=0.01, enabled=True)
        mon.start()
        time.sleep(0.04)
        snap = freeze_power_stats(mon, partial=True)
        assert snap.partial is True
        assert "Moc częściowa" in format_power(snap)


def test_cpu_power_monitor_sensor_disconnect():
    """When sensor disconnects mid-run, previous samples and max_w are preserved."""
    reads = [20.0, 25.0]

    def failing_after_2():
        if reads:
            return reads.pop(0)
        raise RuntimeError("Sensor disconnected")

    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", side_effect=failing_after_2):
        mon = CpuPowerMonitor(interval=0.01, enabled=True)
        mon.start()
        time.sleep(0.06)
        stats = mon.stop()
        assert stats["samples"] >= 2
        assert stats["max_w"] == 25.0
        assert stats["current_w"] is None  # currently disconnected
        assert "Sensor disconnected" in stats["reason"]

        snap = freeze_power_stats(mon)
        assert snap.samples >= 2
        assert snap.max_w == 25.0
        assert snap.energy_wh is not None
        shown = format_power(snap)
        assert "niedostępne" not in shown and "maksymalna 25.0 W" in shown and "Wh" in shown


def test_cpu_power_monitor_consecutive_queue_jobs():
    """Consecutive jobs get independent monitors; previous frozen snapshots remain unchanged."""
    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", return_value=20.0):
        mon1 = CpuPowerMonitor(interval=0.01, enabled=True)
        mon1.start()
        time.sleep(0.03)
        snap1 = freeze_power_stats(mon1)

    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", return_value=35.0):
        mon2 = CpuPowerMonitor(interval=0.01, enabled=True)
        mon2.start()
        time.sleep(0.03)
        snap2 = freeze_power_stats(mon2)

    assert snap1.max_w == 20.0
    assert snap2.max_w == 35.0
    assert snap1 != snap2

