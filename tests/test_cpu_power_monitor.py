"""Unit tests for CpuPowerMonitor on Windows 11 (Ryzen 7 7730U telemetry sources)."""
from unittest.mock import MagicMock, patch
import time
import pytest

from src.monitoring.cpu_power_monitor import CpuPowerMonitor, StaleCpuPowerError
from src.monitoring import cpu_power_monitor as cpm
from src.monitoring.power_stats import freeze_power_stats, format_power, PowerSnapshot

_REAL_CORETEMP_PACKAGE_POWER = cpm.coretemp_package_power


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


def test_cpu_power_hidden_when_disabled():
    """Explicitly disabled monitor: no thread, no reads, nothing shown anywhere."""
    with patch("src.monitoring.cpu_power_monitor.coretemp_package_power", return_value=6.9) as reader:
        mon = CpuPowerMonitor(interval=0.01, enabled=False)
        mon.start()
        time.sleep(0.03)
        assert mon._thread is None and reader.call_count == 0
        assert mon.format_status() == ""
        snap = freeze_power_stats(mon)
    assert format_power(snap) == "" and format_power(snap, compact=True) == ""
    assert snap.reason


def test_cpu_power_default_enabled_without_admin():
    """User-mode shared memory probes (Core Temp / HWiNFO) do not require elevation."""
    with patch("src.monitoring.cpu_power_monitor.is_elevated", return_value=False):
        assert CpuPowerMonitor().enabled is True
    with patch("src.monitoring.cpu_power_monitor.is_elevated", return_value=True):
        assert CpuPowerMonitor().enabled is True


def test_cpu_power_monitor_unavailable_diagnostics():
    """When neither HWiNFO nor LibreHardwareMonitor is running, monitor reports 'niedostępne' with reasons."""
    with patch("src.monitoring.cpu_power_monitor.hwinfo_package_power", side_effect=RuntimeError("brak HWiNFO")), \
         patch("src.monitoring.cpu_power_monitor.lhm_package_power", side_effect=RuntimeError("brak LHM")), \
         patch("src.monitoring.cpu_power_monitor.ohm_package_power", side_effect=RuntimeError("brak OHM")):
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


def _coretemp_sample(*, power=143.57065, loads=(6,)*8, temps=(62.5,)*8, vid=1.45, speed=3720.0):
    data = cpm.CoreTempSharedDataEx()
    data.uiStructVersion = 2
    data.ucPowerSupported = 1
    data.ucTdpSupported = 1
    data.uiCPUCnt = 1
    data.uiCoreCnt = len(loads)
    data.uiTdp[0] = 105
    data.fPower[0] = power
    data.fVID = vid
    data.fCPUSpeed = speed
    for i, v in enumerate(loads):
        data.uiLoad[i] = int(v)
    for i, t in enumerate(temps):
        data.fTemp[i] = float(t)
    return bytes(data)


class _FakeCoreTempKernel32:
    def __init__(self, provider):
        self._provider = provider
        self._buf = None
        def _map_view(h, access, hi, lo, size):
            raw = self._provider.current
            if raw is None:
                return 0
            self._buf = cpm.C.create_string_buffer(raw, len(raw))
            return cpm.C.addressof(self._buf)
        self.OpenFileMappingW = lambda access, inherit, name: 0x1234 if self._provider.current is not None else 0
        self.MapViewOfFile = _map_view
        self.UnmapViewOfFile = lambda ptr: True
        self.CloseHandle = lambda h: True



class _ShmProvider:
    def __init__(self, seq):
        self.seq = list(seq)
        self.idx = 0

    @property
    def current(self):
        return self.seq[min(self.idx, len(self.seq) - 1)]

    def step(self):
        self.idx += 1


def _install_fake_coretemp(monkeypatch, seq):
    prov = _ShmProvider(seq)
    k32 = _FakeCoreTempKernel32(prov)
    monkeypatch.setattr(cpm, '_coretemp_seen', [b'', 0.0])
    cpm._coretemp_tracker.reset()
    monkeypatch.setattr(cpm.C, 'WinDLL', lambda *a, **k: k32)
    monkeypatch.setattr(cpm, 'coretemp_package_power', _REAL_CORETEMP_PACKAGE_POWER)
    return prov


def test_coretemp_changing_power_readings_accepted_with_accurate_wh(monkeypatch):
    """Genuine changing fPower[0] readings confirm live sensor and include initial sample in Wh."""
    seq = [
        _coretemp_sample(power=123.4, loads=(8,)*8, temps=(63.0,)*8),
        _coretemp_sample(power=141.8, loads=(35,)*8, temps=(72.0,)*8),
        _coretemp_sample(power=156.2, loads=(65,)*8, temps=(79.5,)*8),
    ]
    prov = _install_fake_coretemp(monkeypatch, seq)
    clock = [100.0]
    monkeypatch.setattr(cpm.time, 'monotonic', lambda: clock[0])

    # Direct polling
    assert cpm.coretemp_package_power() == pytest.approx(123.4, rel=1e-4)
    prov.step(); clock[0] += 1.0
    assert cpm.coretemp_package_power() == pytest.approx(141.8, rel=1e-4)
    assert cpm._coretemp_tracker.is_confirmed() is True
    prov.step(); clock[0] += 1.0
    assert cpm.coretemp_package_power() == pytest.approx(156.2, rel=1e-4)


def test_coretemp_constant_power_under_steady_telemetry_not_false_positive(monkeypatch):
    """Constant watts during constant telemetry must NOT be flagged as broken."""
    seq = [
        _coretemp_sample(power=65.0, loads=(10,)*8, temps=(55.0,)*8, vid=1.25, speed=3600.0),
        _coretemp_sample(power=65.0, loads=(11,)*8, temps=(55.3,)*8, vid=1.25, speed=3610.0),
        _coretemp_sample(power=65.0, loads=(10,)*8, temps=(55.4,)*8, vid=1.25, speed=3600.0),
    ]
    prov = _install_fake_coretemp(monkeypatch, seq)
    clock = [200.0]
    monkeypatch.setattr(cpm.time, 'monotonic', lambda: clock[0])

    assert cpm.coretemp_package_power() == pytest.approx(65.0)
    prov.step(); clock[0] += 1.0
    assert cpm.coretemp_package_power() == pytest.approx(65.0)
    prov.step(); clock[0] += 1.0
    assert cpm.coretemp_package_power() == pytest.approx(65.0)
    assert cpm._coretemp_tracker.is_confirmed() is True


def test_coretemp_frozen_143w_despite_load_and_temp_changes_rejected_and_hidden(monkeypatch):
    """Frozen fPower[0]=143.57 W while uiLoad/fTemp/fVID/fCPUSpeed change raises StaleCpuPowerError and hides GUI CPU power."""
    seq = [
        _coretemp_sample(power=143.57065, loads=(6,)*8, temps=(62.5,)*8, vid=1.45, speed=3720.0),
        _coretemp_sample(power=143.57065, loads=(24,)*8, temps=(72.0,)*8, vid=1.35, speed=4200.0),
        _coretemp_sample(power=143.57065, loads=(48,)*8, temps=(81.25,)*8, vid=1.28, speed=3540.0),
    ]
    prov = _install_fake_coretemp(monkeypatch, seq)
    calls = [0]

    def stepping_coretemp():
        if calls[0] > 0:
            prov.step()
        calls[0] += 1
        return _REAL_CORETEMP_PACKAGE_POWER()
    stepping_coretemp._uses_coretemp_tracker = True
    monkeypatch.setattr(cpm, 'coretemp_package_power', stepping_coretemp)
    # Use fast local _coretemp_tracker check through CpuPowerMonitor candidates list hook:
    mon = CpuPowerMonitor(interval=0.01, enabled=True)
    # Run _submit_sample sequence explicitly like worker thread does without sleeping long
    with monkeypatch.context() as mp:
        mp.setattr(cpm, 'CORETEMP_STALE_S', 10.0)
        # Poll 0
        w0 = stepping_coretemp()
        mon._submit_sample(stepping_coretemp, 'Core Temp CPU Package Power', w0, 100.0)
        assert mon.samples == 0 and mon.current_w is None
        # Poll 1: load jumped 6 -> 24%, temp 62.5 -> 72C, fPower still 143.57 -> still unconfirmed!
        w1 = stepping_coretemp()
        mon._submit_sample(stepping_coretemp, 'Core Temp CPU Package Power', w1, 100.5)
        assert mon.samples == 0 and mon.current_w is None
        # Poll 2: load 48%, temp 81.25C, fPower still bit-frozen -> StaleCpuPowerError!
        with pytest.raises(StaleCpuPowerError):
            stepping_coretemp()
        mon._discard_unconfirmed('stale fPower[0]')

    snap = freeze_power_stats(mon)
    assert snap.samples == 0
    assert snap.current_w is None and snap.max_w is None and snap.energy_wh is None
    assert format_power(snap) == ''
    assert 'niedost?pne' not in format_power(snap)


def test_coretemp_completely_frozen_shm_times_out_and_stays_hidden(monkeypatch):
    """Un-updated identical SHM across CORETEMP_STALE_S raises StaleCpuPowerError and stays omitted."""
    raw = _coretemp_sample(power=143.57065, loads=(6,)*8, temps=(62.5,)*8)
    _install_fake_coretemp(monkeypatch, [raw])
    clock = [50.0]
    monkeypatch.setattr(cpm.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(cpm, 'CORETEMP_STALE_S', 3.0)

    mon = CpuPowerMonitor(interval=0.5, enabled=True)
    mon._submit_sample(_REAL_CORETEMP_PACKAGE_POWER, 'Core Temp CPU Package Power', _REAL_CORETEMP_PACKAGE_POWER(), clock[0])
    clock[0] += 2.0
    mon._submit_sample(_REAL_CORETEMP_PACKAGE_POWER, 'Core Temp CPU Package Power', _REAL_CORETEMP_PACKAGE_POWER(), clock[0])
    assert mon.samples == 0  # never confirmed from static snapshot
    clock[0] += 1.5  # total 3.5s > CORETEMP_STALE_S=3.0
    with pytest.raises(StaleCpuPowerError):
        _REAL_CORETEMP_PACKAGE_POWER()


def test_coretemp_missing_exit_and_recovery_lifecycle(monkeypatch):
    """Missing Core Temp, exit mid-export after valid reads, and clean recovery when restarted."""
    seq = [
        _coretemp_sample(power=125.0, loads=(15,)*8, temps=(65.0,)*8),
        _coretemp_sample(power=150.0, loads=(45,)*8, temps=(75.0,)*8),
        None,  # Core Temp closed
        _coretemp_sample(power=158.0, loads=(55,)*8, temps=(78.0,)*8),
        _coretemp_sample(power=162.0, loads=(60,)*8, temps=(79.0,)*8),
    ]
    prov = _install_fake_coretemp(monkeypatch, seq)
    clock = [300.0]
    monkeypatch.setattr(cpm.time, 'monotonic', lambda: clock[0])

    mon = CpuPowerMonitor(interval=0.5, enabled=True)
    # 1. Initial reads confirm genuine varying power
    w0 = _REAL_CORETEMP_PACKAGE_POWER(); mon._submit_sample(_REAL_CORETEMP_PACKAGE_POWER, 'Core Temp CPU Package Power', w0, clock[0])
    prov.step(); clock[0] += 1.0
    w1 = _REAL_CORETEMP_PACKAGE_POWER(); mon._submit_sample(_REAL_CORETEMP_PACKAGE_POWER, 'Core Temp CPU Package Power', w1, clock[0])
    assert mon.samples == 2 and mon.max_w == pytest.approx(150.0) and mon.energy_wh > 0

    # 2. Core Temp stops: raises RuntimeError, clears current_w (does not show 150 W as live!)
    prov.step(); clock[0] += 1.0
    with pytest.raises(RuntimeError):
        _REAL_CORETEMP_PACKAGE_POWER()
    with mon._lock:
        mon.reason, mon.current_w, mon._last = 'closed', None, None
    assert mon.current_w is None and mon.max_w == pytest.approx(150.0)
    shown_offline = format_power(freeze_power_stats(mon))
    assert 'ostatnia' not in shown_offline and '150.0 W' in shown_offline

    # 3. Core Temp restarts: tracker was reset cleanly; varying reads resume integrating without gap
    prov.step(); clock[0] += 2.0
    w3 = _REAL_CORETEMP_PACKAGE_POWER(); mon._submit_sample(_REAL_CORETEMP_PACKAGE_POWER, 'Core Temp CPU Package Power', w3, clock[0])
    prov.step(); clock[0] += 1.0
    w4 = _REAL_CORETEMP_PACKAGE_POWER(); mon._submit_sample(_REAL_CORETEMP_PACKAGE_POWER, 'Core Temp CPU Package Power', w4, clock[0])
    assert mon.samples == 4 and mon.current_w == pytest.approx(162.0) and mon.max_w == pytest.approx(162.0)


def test_wmi_package_power_summarizes_multiline_powershell_errors(monkeypatch):
    """Missing LHM/OHM WMI namespace yields a concise single-line unavailability reason."""
    multiline_stderr = (
        "Get-CimInstance : Invalid namespace \n"
        "At line:1 char:32\n"
        "+ ... nce='Stop'; Get-CimInstance -Namespace root/LibreHardwareMonitor -Cla ...\n"
        "+                 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~\n"
        "    + CategoryInfo          : MetadataError: (:) [Get-CimInstance], CimException\n"
        "    + FullyQualifiedErrorId : HRESULT 0x8004100e,Microsoft.Management.Infrastructure.CimCmdlets.GetCimInstanceCommand\n"
    )
    fake_res = MagicMock(returncode=1, stdout="", stderr=multiline_stderr)
    monkeypatch.setattr(cpm.subprocess, "run", lambda *a, **k: fake_res)

    for fn, label in ((cpm.lhm_package_power, "LibreHardwareMonitor"), (cpm.ohm_package_power, "OpenHardwareMonitor")):
        with pytest.raises(RuntimeError) as exc_info:
            fn()
        msg = str(exc_info.value)
        assert label in msg
        assert "niedostępny" in msg
        assert "\n" not in msg
        assert "CategoryInfo" not in msg
