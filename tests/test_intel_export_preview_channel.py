from src.ffmpeg.intel_preview import IntelPreviewChannel


def test_gui_owns_reservation_until_acknowledged():
    frames = []
    now = [10.0]
    channel = IntelPreviewChannel(lambda *args: frames.append(args), clock=lambda: now[0])
    ticket = channel.try_acquire()
    channel.deliver(ticket, b'pixels', 2, 2)
    assert len(frames) == 1
    assert channel.try_acquire() is None  # GUI has not acknowledged it.
    channel.release(ticket)
    assert channel.try_acquire() is None
    now[0] += 0.5
    assert channel.try_acquire() is not None


def test_off_on_invalidates_conversion_and_queued_gui_payload():
    frames = []
    channel = IntelPreviewChannel(lambda *args: frames.append(args))
    old = channel.try_acquire()
    channel.set_enabled(False)
    assert not channel.valid(old) and channel.try_acquire() is None
    channel.set_enabled(True)
    new = channel.try_acquire()
    channel.deliver(old, b'stale', 2, 2)
    channel.release(old)
    assert channel.valid(new) and not frames
    channel.deliver(new, b'new', 2, 2)
    assert frames[0][0] == b'new'


def test_disabled_start_and_close_never_reserve():
    channel = IntelPreviewChannel(lambda *args: None, enabled=False)
    assert channel.try_acquire() is None
    channel.set_enabled(True)
    ticket = channel.try_acquire()
    channel.close()
    channel.set_enabled(True)
    assert not channel.valid(ticket)
    assert channel.try_acquire() is None


def test_intel_gpu_frame_updates_gui_and_rejects_old_signal(monkeypatch):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.tabs.render_tab import RenderTab
    app = QApplication.instance() or QApplication([])
    tab = RenderTab()
    tab._rendering = True
    tab._export_preview_gpu_tap = True
    tab.hud_preview_label.resize(4, 4)
    channel = IntelPreviewChannel(lambda *args: None)
    tab._intel_preview_channel = channel
    ticket = channel.try_acquire()
    raw = bytes([40, 120, 200, 255]) * 8
    payload = (tab._preview_generation_id, 'intel_tap', raw, 4, 2, (channel, ticket))
    tab._on_export_preview_ready(payload)
    pix = tab.hud_preview_label.pixmap()
    assert pix.width() == 4 and pix.height() == 2
    assert pix.toImage().pixelColor(0, 0).red() > 0
    assert channel._pending is None
    channel.set_enabled(False)
    tab.hud_preview_label.clear()
    tab._on_export_preview_ready(payload)
    assert tab.hud_preview_label.pixmap().isNull()
    # Intel must never start the legacy HUD compositor or second decoder.
    tab._controller = object()
    tab._trigger_async_preview(1.0)
    assert not tab._preview_worker_active
    tab._rendering = False
    tab._intel_preview_channel = None
    tab.close()
    app.processEvents()
