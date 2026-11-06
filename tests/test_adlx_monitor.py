import time

from src.monitoring.adlx_monitor import AdlxPowerMonitor


def test_time_weighted_energy_and_missing_sample_gap():
    monitor = AdlxPowerMonitor()
    monitor._accept(10.0, 1.0)
    monitor._accept(30.0, 3.0)
    monitor._last_t = None  # failed reading must not be integrated across the gap
    monitor._accept(50.0, 8.0)
    monitor._accept(30.0, 9.0)
    stats = monitor.get_stats()
    assert stats['samples'] == 4
    assert stats['max_w'] == 50
    assert stats['avg_w'] == 26.67
    assert stats['energy_wh'] == round(80 / 3600, 4)


def test_thread_stops_and_each_export_gets_fresh_samples(monkeypatch):
    import src.monitoring.adlx_monitor as module
    class Backend:
        name = 'AMD GPU'
        kind = 'ADLX GPUPower'
        def __init__(self, name): assert name == self.name
        def read(self): return 25.0
        def close(self): pass
    monkeypatch.setattr(module, '_ADLX', Backend)
    monkeypatch.delenv('TELEM_POWER_MONITOR', raising=False)
    for _ in range(2):
        monitor = AdlxPowerMonitor(sample_hz=5)
        assert monitor.start('AMD GPU')
        deadline = time.monotonic() + 2
        while monitor.samples == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        stats = monitor.stop()
        assert stats['samples'] >= 1 and stats['current_w'] == 25
        assert not monitor._thread.is_alive()
        assert not monitor.start('AMD GPU')


def test_disabled_monitor_never_initializes(monkeypatch):
    monkeypatch.setenv('TELEM_POWER_MONITOR', '0')
    monitor = AdlxPowerMonitor()
    assert not monitor.start('AMD GPU')
    assert monitor.stop()['samples'] == 0


def test_unavailable_adlx_is_nonfatal(monkeypatch):
    import src.monitoring.adlx_monitor as module
    def unavailable(_):
        raise OSError("ADLX unavailable")
    monkeypatch.setattr(module, '_ADLX', unavailable)
    monkeypatch.delenv('TELEM_POWER_MONITOR', raising=False)
    monitor = AdlxPowerMonitor()
    assert monitor.start('AMD GPU')
    monitor._thread.join(timeout=2)
    stats = monitor.stop()
    assert not stats['active'] and stats['samples'] == 0
    assert 'ADLX unavailable' in stats['error']
    assert monitor.format_status() == 'ADLX: pomiar niedostępny'
