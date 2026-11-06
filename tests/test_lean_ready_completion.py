"""READY must observe completion, failure and source generations without polling."""
from datetime import datetime
import threading
import numpy as np
from src.gui.telemetry_manager import TelemetryDataManager


def manager():
    m = TelemetryDataManager()
    m.accelerometer_samples = [(datetime(2026, 10, 23), (0., 0., 9.8))]
    return m


def test_late_subscriber_receives_one_shared_computation():
    m = manager()
    started, release, first, late = (threading.Event() for _ in range(4))
    calls = []
    def compute(*args):
        calls.append(args)
        started.set()
        assert release.wait(5)
        return [(datetime(2026, 10, 23), 3.)]
    m._compute_lean_roll_samples = compute
    m.request_lean_preparation('y', .9, first.set)
    assert started.wait(5)
    m.request_lean_preparation('y', .9, late.set)
    assert m.lean_preparation_state('y', .9)['running']
    release.set()
    assert first.wait(5) and late.wait(5)
    assert m.lean_prepared('y', .9) and len(calls) == 1
    assert not m.lean_prepared('x', .9)
    cached = threading.Event()
    m.request_lean_preparation('y', .9, cached.set)
    assert cached.is_set() and len(calls) == 1


def test_failure_is_terminal_for_generation_and_not_silently_retried():
    m = manager()
    calls = []
    def fail(*args):
        calls.append(args)
        raise RuntimeError('diagnostic failure')
    m._compute_lean_roll_samples = fail
    done = threading.Event()
    m.request_lean_preparation('y', .9, done.set)
    assert done.wait(5)
    state = m.lean_preparation_state('y', .9)
    assert state['state'] == 'failed' and 'diagnostic failure' in state['error']
    m.request_lean_preparation('y', .9)
    assert len(calls) == 1 and not m.lean_prepared('y', .9)
    m._lean_roll_cache.clear()
    assert m.lean_preparation_state('y', .9)['state'] == 'preparing'
    m._compute_lean_roll_samples = lambda *args: [(datetime(2026, 10, 23), 2.)]
    done.clear()
    m.request_lean_preparation('y', .9, done.set)
    assert done.wait(5) and m.lean_prepared('y', .9)


def test_missing_empty_and_unusable_imu_are_unavailable():
    m = TelemetryDataManager()
    assert m.lean_preparation_state()['state'] == 'unavailable'
    m.accelerometer_array = np.empty((0, 4))
    assert not m.has_imu_arrays()
    m = manager()
    m._compute_lean_roll_samples = lambda *args: []
    done = threading.Event()
    m.request_lean_preparation(on_done=done.set)
    assert done.wait(5)
    assert m.lean_preparation_state()['state'] == 'unavailable'
    assert not m.lean_prepared()


def test_invalidation_discards_old_result_and_preserves_new_waiters():
    m = manager()
    started, release, old_done, new_done = (threading.Event() for _ in range(4))
    calls = []
    def compute(*args):
        calls.append(args)
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
        return [(datetime(2026, 10, 23), float(len(calls)))]
    m._compute_lean_roll_samples = compute
    m.request_lean_preparation('y', .9, old_done.set)
    assert started.wait(5)
    m._lean_roll_cache.clear()
    m.request_lean_preparation('y', .9, new_done.set)
    release.set()
    assert old_done.wait(5) and new_done.wait(5)
    assert m._lean_roll_cache['y_0.90'][0][1] == 2.
    assert not m._lean_roll_requests


def test_controller_reports_failure_and_unavailability_without_retrying(capsys):
    from types import SimpleNamespace
    from src.gui.qt._mixins.project_mixin import ProjectMixin
    m = TelemetryDataManager()
    ctrl = SimpleNamespace(project_ready=True, telemetry=m,
        layout={'indicators': {'compass': {'enabled': False}, 'lean_indicator':
                {'enabled': True, 'form': 'lean', 'axis': 'y', 'lean_smoothing_s': .9}}},
        _project_map_enabled=lambda: False, _hud_data_readiness=lambda: ('ready', ''),
        _notify_readiness_changed=lambda: None)
    state, reason = ProjectMixin.export_readiness_state(ctrl)
    # No usable IMU hides this indicator only: it must not block the rest of the HUD.
    assert (state, reason) == ('ready', '')
    assert 'LEAN UNAVAILABLE' in capsys.readouterr().out  # still reported explicitly
    m.accelerometer_samples = [(datetime(2026, 10, 23), (0, 0, 9.8))]
    def fail(*args): raise ValueError('broken axis')
    m._compute_lean_roll_samples = fail
    done = threading.Event()
    m.request_lean_preparation('y', .9, done.set)
    assert done.wait(5)
    state, reason = ProjectMixin.export_readiness_state(ctrl)
    assert state == 'failed' and 'FAILED' in reason and 'broken axis' in reason


def test_ready_check_subscribes_to_preview_prewarm_and_emits_completion():
    from types import SimpleNamespace
    from src.gui.qt._mixins.project_mixin import ProjectMixin
    m = manager()
    started, release, done = (threading.Event() for _ in range(3))
    def compute(*args):
        started.set()
        assert release.wait(5)
        return [(datetime(2026, 10, 23), 1.)]
    m._compute_lean_roll_samples = compute
    ctrl = SimpleNamespace(project_ready=True, telemetry=m,
        layout={'indicators': {'compass': {'enabled': False}, 'lean_indicator':
                {'enabled': True, 'form': 'lean', 'axis': 'y', 'lean_smoothing_s': .9}}},
        _project_map_enabled=lambda: False, _hud_data_readiness=lambda: ('ready', ''),
        _notify_readiness_changed=done.set)
    m.request_lean_preparation('y', .9)
    assert started.wait(5)
    assert ProjectMixin.export_readiness_state(ctrl)[0] == 'preparing'
    release.set()
    assert done.wait(5)
    assert ProjectMixin.export_readiness_state(ctrl) == ('ready', '')


def test_load_completion_advances_preparation_without_export():
    from types import SimpleNamespace
    from src.gui.qt._mixins.project_mixin import ProjectMixin
    calls = []
    ctrl = SimpleNamespace(project_ready=False,
        export_readiness_state=lambda: (calls.append('scheduled') or ('preparing', 'Lean')))
    ProjectMixin._advance_project_preparation(ctrl)
    assert calls == []
    ctrl.project_ready = True
    ProjectMixin._advance_project_preparation(ctrl)
    assert calls == ['scheduled']
    assert ctrl._last_project_preparation_state == ('preparing', 'Lean')


def test_frame_timeout_starts_only_after_prepared_model_exists(monkeypatch):
    from types import SimpleNamespace
    from src.gui.qt._mixins import project_mixin as mod
    timers = []
    class Timer:
        def __init__(self, seconds, fn): self.fn = fn; timers.append(self)
        def start(self): pass
    monkeypatch.setattr(mod.threading, 'Timer', Timer)
    stages = []
    prep = SimpleNamespace(start=lambda key: stages.append(key), finish=lambda *a, **k: None)
    ctrl = SimpleNamespace(_hud_prep_current=lambda: prep,
        refresh_preview_geometry_and_hud=lambda: None, _render_preview=lambda: None)
    mod.ProjectMixin._hud_prep_request_frame(ctrl)
    assert not timers
    ctrl._prepared_hud_provider = object()
    mod.ProjectMixin._hud_prep_request_frame(ctrl)
    assert len(timers) == 1 and stages == ['hud_frame']
    mod.ProjectMixin._hud_prep_request_frame(ctrl)
    assert len(timers) == 1


def test_default_sync_is_registered_on_load_and_identical_queue_sync_is_noop():
    from types import SimpleNamespace
    from src.gui.qt._mixins.sync_mixin import SyncMixin
    m = TelemetryDataManager()
    ctrl = SimpleNamespace(telemetry=m, _sync_clip_windows=lambda: [],
        _sync_material_key=lambda: None, _mirror_sync_to_layout=lambda state: None,
        _publish_sync_state=lambda: None)
    SyncMixin._restore_telemetry_sync_for_project(ctrl)
    generation = m._compass_generation
    result = m.set_telemetry_sync(0., {}, [])
    assert result['changed'] is False and m._compass_generation == generation
