def test_disabled_intel_channel_keeps_idle_preview_geometry(monkeypatch):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    from src.ffmpeg.intel_preview import IntelPreviewChannel
    from src.gui.qt.tabs.render_tab import RenderTab
    app = QApplication.instance() or QApplication([])
    tab = RenderTab()
    try:
        tab.resize(792, 739)
        tab._intel_preview_channel = None
        tab._export_preview_gpu_tap = False
        tab._update_preview_width()
        idle = tab.preview_slot.size()
        channel = IntelPreviewChannel(lambda *args: None, enabled=False)
        tab._intel_preview_channel = channel
        tab._update_preview_width()
        assert tab.preview_slot.size() == idle
        channel.set_enabled(True)
        tab._update_preview_width()
        # The preview keeps one size before, during and after an export (_update_preview_width).
        assert tab.preview_slot.size() == idle
        channel.set_enabled(False)
        tab._update_preview_width()
        assert tab.preview_slot.size() == idle
        channel.close()
    finally:
        tab._intel_preview_channel = None
        tab.close()
        app.processEvents()
