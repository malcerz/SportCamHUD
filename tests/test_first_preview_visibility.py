"""Actual Qt visibility, pixels and queued first-frame delivery regressions."""
from types import SimpleNamespace
import threading

from PySide6.QtGui import QImage, QColor
from PySide6.QtTest import QTest

from tests.test_gui_recovery_states import qapp, isolated, window


def frame(generation=1, provider=None):
    image = QImage(640, 360, QImage.Format_RGBA8888)
    image.fill(QColor('#12ab34'))
    image.setText('SportCamHUD.load_generation', str(generation))
    if provider is not None:
        image.setText('SportCamHUD.hud_provider', str(id(provider)))
    return image


def ready(win, generation=1):
    win.signals.sig_project_load_state.emit(dict(generation=generation, state='ready', ready=True))


def test_initial_project_restores_explicitly_hidden_shared_preview(qapp):
    win = window()
    slot = win._project_tab.preview_slot
    win.tabs.setCurrentWidget(win._settings_tab)
    win.tabs.setCurrentWidget(win._load_tab)
    assert win.preview.isHidden() and win.preview.parentWidget() is slot
    ready(win)
    qapp.processEvents()
    assert win.preview.parentWidget() is slot and win.preview.isVisible()
    # Verify rendered widget pixels, not merely a retained QImage.
    win.preview.on_frame_ready(frame())
    qapp.processEvents()
    pixels = win.preview.image_label.grab().toImage()
    assert pixels.pixelColor(pixels.width()//2, pixels.height()//2).name() == '#12ab34'
    win.tabs.setCurrentWidget(win._settings_tab)
    assert not win.preview.isVisible() and not win.preview.hud_overlay.isVisible()
    win.tabs.setCurrentWidget(win._project_tab)
    assert win.preview.isVisible()


def test_prepared_frame_retained_until_widget_becomes_visible(qapp):
    win = window()
    win.tabs.setCurrentWidget(win._settings_tab)
    win.preview.on_frame_ready(frame())
    assert win.preview.image_label.pixmap() is not None
    ready(win)
    qapp.processEvents()
    assert win.preview.isVisible()
    pixels = win.preview.image_label.grab().toImage()
    assert pixels.pixelColor(pixels.width()//2, pixels.height()//2).name() == '#12ab34'


def test_queued_frame_rejects_old_load_and_old_model_before_updating_gui(qapp):
    win = window()
    ready(win)
    provider = object()
    calls = []
    win.preview._controller = SimpleNamespace(_project_load_generation=2, _prepared_hud_provider=provider,
        _hud_prep_on_frame=lambda size: calls.append((threading.current_thread(), size)))
    worker = threading.Thread(target=lambda: win.signals.sig_preview_frame_ready.emit(frame(1, provider)))
    worker.start(); worker.join()
    qapp.processEvents()
    assert win.preview.image_label.pixmap().isNull()
    win.signals.sig_preview_frame_ready.emit(frame(2, object()))
    assert win.preview.image_label.pixmap().isNull() and not calls
    worker = threading.Thread(target=lambda: win.signals.sig_preview_frame_ready.emit(frame(2, provider)))
    worker.start(); worker.join()
    for _ in range(10):
        qapp.processEvents()
        if calls:
            break
        QTest.qWait(5)
    assert calls == [(threading.main_thread(), (640, 360))]
    assert win.preview.image_label.pixmap() is not None


def test_absent_lean_source_does_not_block_remaining_hud():
    from src.gui.qt._mixins.project_mixin import ProjectMixin
    ctrl = SimpleNamespace(project_ready=True, telemetry=SimpleNamespace(),
        layout={'indicators': {'compass': {'enabled': False}, 'lean_indicator': {'enabled': True, 'form': 'lean'}},
                '_indicator_availability': {'lean_indicator': False}},
        _project_map_enabled=lambda: False, _hud_data_readiness=lambda: ('ready', ''))
    assert ProjectMixin.export_readiness_state(ctrl) == ('ready', '')


def test_hud_completion_rejects_superseded_load_and_reports_current_error():
    from src.gui.qt._mixins.project_mixin import ProjectMixin
    old = dict(source_token=(1,), fingerprint='old')
    current = dict(source_token=(2,), fingerprint='current')
    notifications = []
    ctrl = SimpleNamespace(_hud_data_state=current, _hud_source_token=lambda: (2,),
        _prepared_hud_provider=None, _notify_readiness_changed=lambda: notifications.append(True))
    ProjectMixin._on_hud_data_prepared(ctrl, dict(state=old, prep=None, data={'provider': object()}))
    assert ctrl._hud_data_state is current and ctrl._prepared_hud_provider is None and not notifications
    ProjectMixin._on_hud_data_prepared(ctrl, dict(state=current, prep=None, error='preparation failed'))
    assert ctrl._hud_data_state['error'] == 'preparation failed' and notifications == [True]


def test_source_token_changes_when_same_video_is_reopened():
    from src.gui.qt._mixins.project_mixin import ProjectMixin
    ctrl = SimpleNamespace(_project_load_generation=1, video_path='same.mp4')
    before = ProjectMixin._hud_source_token(ctrl)
    ctrl._project_load_generation = 2
    assert ProjectMixin._hud_source_token(ctrl) != before


def test_frame_watchdog_waits_for_map_and_does_not_fail_hidden_widget(monkeypatch):
    from src.gui.qt._mixins import project_mixin as pm
    from src.gui.hud_preparation import HudPreparation
    from src.project_preparation import ProjectMapPreparation
    prep = HudPreparation(1, lambda snapshot: None)
    prep.start('hud_frame')
    widget_state = {'visible': True}
    map_state = {'state': 'preparing'}
    timers = []
    monkeypatch.setattr(ProjectMapPreparation, 'instance', lambda: SimpleNamespace(snapshot=lambda: map_state))
    monkeypatch.setattr(pm.QTimer, 'singleShot', lambda delay, callback: timers.append(callback))
    widget = SimpleNamespace(isVisible=lambda: widget_state['visible'], is_geometry_ready=lambda: True)
    ctrl = SimpleNamespace(_hud_prep_current=lambda: prep, _prepared_hud_provider=object(),
        video_preview_widget=widget, _project_map_enabled=lambda: True,
        refresh_preview_geometry_and_hud=lambda: None, _render_preview=lambda: None)
    pm.ProjectMixin._hud_prep_request_frame(ctrl)
    assert not timers
    map_state['state'] = 'ready'
    pm.ProjectMixin._hud_prep_request_frame(ctrl)
    assert len(timers) == 1
    widget_state['visible'] = False
    timers[0]()
    assert prep.state_of('hud_frame') == 'active' and ctrl._hud_frame_wait_provider is None
    widget_state['visible'] = True
    pm.ProjectMixin._hud_prep_request_frame(ctrl)
    assert len(timers) == 2
    timers[1]()
    assert prep.state_of('hud_frame') == 'error'
