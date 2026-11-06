"""Test stabilności geometrii panelu RenderTab przed, w trakcie i po anulowaniu renderu."""

import os
import pytest
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import QApplication

from src.gui.qt.tabs.render_tab import RenderTab
from src.gui.qt.widgets.video_preview import VideoPreview, preview_aspect_size


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def test_render_tab_geometry_stability_before_during_after(qapp):
    """Szerokość prawego i lewego panelu musi pozostać identyczna przed, podczas i po anulowaniu."""
    preview = VideoPreview()
    tab = RenderTab(preview=preview)
    tab.resize(1280, 720)
    tab.show()
    preview.show()
    preview.stacked_widget.show()
    qapp.processEvents()

    # 1. Stan przed eksportem (Idle)
    tab._update_preview_width()
    qapp.processEvents()

    left_w_before = tab.left_panel.width()
    right_w_before = tab.right_panel.width()
    preview_slot_w_before = tab.preview_slot.width()
    preview_slot_h_before = tab.preview_slot.height()

    assert left_w_before > 100, f"left_panel width invalid: {left_w_before}"
    assert right_w_before >= 280, f"right_panel width invalid: {right_w_before}"

    # 2. Symulacja rozpoczęcia renderingu
    tab._rendering = True
    tab._export_preview_gpu_tap = True
    tab.hud_preview_label.setVisible(True)
    tab.preview_slot.setVisible(False)
    tab._update_preview_width()
    qapp.processEvents()

    left_w_during = tab.left_panel.width()
    right_w_during = tab.right_panel.width()
    hud_label_w_during = tab.hud_preview_label.width()

    # 3. Symulacja anulowania renderingu (_end_render)
    tab._end_render()
    tab.preview_slot.setVisible(True)
    preview.show()
    preview.stacked_widget.show()
    qapp.processEvents()

    left_w_after = tab.left_panel.width()
    right_w_after = tab.right_panel.width()
    preview_slot_w_after = tab.preview_slot.width()
    preview_slot_h_after = tab.preview_slot.height()

    print(f"\n[GEOMETRY MEASUREMENT]")
    print(f"BEFORE: left={left_w_before}px, right={right_w_before}px, slot={preview_slot_w_before}x{preview_slot_h_before}px")
    print(f"DURING: left={left_w_during}px, right={right_w_during}px, hud_label={hud_label_w_during}px")
    print(f"AFTER : left={left_w_after}px, right={right_w_after}px, slot={preview_slot_w_after}x{preview_slot_h_after}px")

    # Asercje tożsamości wymiarów w pikselach:
    assert left_w_before == left_w_during == left_w_after, (
        f"Skok szerokości lewego panelu! before={left_w_before}, during={left_w_during}, after={left_w_after}"
    )
    assert right_w_before == right_w_during == right_w_after, (
        f"Skok szerokości prawego panelu! before={right_w_before}, during={right_w_during}, after={right_w_after}"
    )
    assert preview_slot_w_before == preview_slot_w_after, (
        f"Skok szerokości slotu podglądu! before={preview_slot_w_before}, after={preview_slot_w_after}"
    )
    assert preview_slot_h_before == preview_slot_h_after, (
        f"Skok wysokości slotu podglądu! before={preview_slot_h_before}, after={preview_slot_h_after}"
    )

    # 4. Sprawdzenie nakładki TopLevelHUDWindow
    hud = getattr(preview, "hud_overlay", None)
    if hud is not None:
        vrect = preview.get_video_rect()
        hud.can_show_hud = lambda: True
        preview.is_using_mpv = lambda: True
        hud.sync_geometry()
        qapp.processEvents()

        # Nakładka nie może wykraczać poza lewy panel ani nachodzić na prawy panel
        hud_geo = hud.geometry()
        print(f"HUD Overlay geometry: x={hud_geo.x()}, y={hud_geo.y()}, w={hud_geo.width()}, h={hud_geo.height()}")
        assert hud_geo.width() == vrect.width(), f"HUD overlay width {hud_geo.width()} != video rect width {vrect.width()}"
        assert hud_geo.height() == vrect.height(), f"HUD overlay height {hud_geo.height()} != video rect height {vrect.height()}"
        assert hud_geo.width() <= tab.left_panel.width(), f"HUD overlay width {hud_geo.width()} > left panel {tab.left_panel.width()}"

    tab.close()
    preview.close()
