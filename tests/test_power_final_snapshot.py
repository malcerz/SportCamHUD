from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QMessageBox

from src.monitoring.power_stats import freeze_power_stats, format_power, mark_partial
from src.gui.qt.tabs.render_tab import RenderTab
from src.render_progress import RenderProgressState


class FakeMonitor:
    def __init__(self, samples=3, source='ADLX GPUPower'):
        self.samples = samples
        self.stops = 0
        self.source = source
    def stop(self):
        self.stops += 1
        return dict(samples=self.samples, measurement=self.source, current_w=21, avg_w=20,
                    max_w=27, energy_wh=.1234)
    def format_status(self):
        return 'pomiar bieżący'


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_frozen_values_and_one_or_zero_samples():
    monitor = FakeMonitor()
    snapshot = freeze_power_stats(monitor)
    assert monitor.stops == 1 and snapshot.current_w == 21 and snapshot.energy_wh == .1234
    with pytest.raises(FrozenInstanceError):
        snapshot.current_w = 0
    assert 'niedostępne' in format_power(freeze_power_stats(None))
    assert 'niedostępne' in format_power(freeze_power_stats(FakeMonitor(0)))
    one = freeze_power_stats(FakeMonitor(1))
    assert one.current_w == 21 and one.avg_w is None and one.energy_wh is None
    assert mark_partial(snapshot, True).partial


def test_cutoff_is_captured_before_stop_can_add_a_sample():
    class InFlight(FakeMonitor):
        def get_stats(self):
            return dict(samples=3, measurement='ADLX GPUPower', current_w=21,
                        avg_w=20, max_w=27, energy_wh=.1234)
        def stop(self):
            return dict(samples=4, measurement='ADLX GPUPower', current_w=2,
                        avg_w=18, max_w=27, energy_wh=.14)
    snapshot = freeze_power_stats(InFlight())
    assert snapshot.current_w == 21 and snapshot.energy_wh == .1234 and snapshot.samples == 3


def test_terminal_state_preserves_power_fps_qp_and_popup(app, monkeypatch):
    tab = RenderTab()
    tab._rendering = True
    tab._render_generation_id = 123
    tab._render_state_enabled = True
    tab._render_total = 10
    tab._export_queue = None
    monitor = FakeMonitor()
    tab._power_monitor = monitor
    final = freeze_power_stats(monitor)
    monkeypatch.setattr(tab, '_end_render', lambda: setattr(tab, '_power_monitor', None))
    tab._on_render_state(RenderProgressState(generation_id=123, state='rendering', frame=8,
                         total_frames=10, fps=40, qp=23, rate_control='VBR'))
    assert 'pomiar bieżący' in tab.lbl_stats.text()
    tab._on_render_state(RenderProgressState(generation_id=123, state='finalizing', phase='finalize'))
    assert 'pomiar bieżący' in tab.lbl_stats.text()
    tab._on_render_state(RenderProgressState(generation_id=123, state='completed', phase='complete',
                         completed=True, frame=10, total_frames=10, fps=41.3, qp=23, rate_control='VBR',
                         power_snapshot=final))
    text = tab.lbl_stats.text()
    assert '41.3' in text and 'QP: 23.0' in text and '0.123 Wh' in text
    assert 'ADLX GPUPower' in tab.lbl_stats.toolTip()
    messages = []
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: messages.append(args[2]))
    tab._show_export_finished_popup({'render_fps': 41.3}, 'out.mp4', 20)
    assert 'ADLX GPUPower' in messages[0] and '0.123 Wh' in messages[0]
    assert tab.lbl_stats.text() == text and tab._last_power_snapshot == final


def test_partial_terminal_state_is_retained(app, monkeypatch):
    tab = RenderTab()
    tab._rendering, tab._render_generation_id, tab._export_queue = True, 124, None
    tab._power_monitor = None
    monkeypatch.setattr(tab, '_end_render', lambda: None)
    snap = mark_partial(freeze_power_stats(FakeMonitor(source='NVIDIA NVML')), True)
    tab._on_render_state(RenderProgressState(generation_id=124, state='cancelled', phase='cancelled',
                         cancelled=True, frame=3, total_frames=10, fps=10, power_snapshot=snap))
    assert 'częściowa' in tab.lbl_stats.text() and '0.123 Wh' in tab.lbl_stats.text()
    assert 'NVIDIA NVML' in tab.lbl_stats.toolTip()


@pytest.mark.parametrize('status', ['completed', 'cancelled', 'failed'])
def test_log_contains_frozen_power_before_session_end(tmp_path, status):
    from src.gui.qt._mixins.render_mixin import RenderMixin
    path = tmp_path / 'export.log'
    snapshot = freeze_power_stats(FakeMonitor())
    RenderMixin._finish_export_log({'_export_log_path': str(path),
                                    '_final_power_snapshot': snapshot}, status)
    text = path.read_text(encoding='utf-8')
    assert 'ADLX GPUPower' in text and '0.123 Wh' in text
    assert ('Moc częściowa' in text) == (status != 'completed')
    assert text.index('0.123 Wh') < text.rindex('=====')
