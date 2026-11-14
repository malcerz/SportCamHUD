"""Preview timeline contract: range selection belongs to Export, not preview."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from src.gui.qt.widgets.seek_bar import SeekBar
from src.gui.qt.widgets.video_preview import VideoPreview
from src.gui.qt.tabs.render_tab import RenderTab


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def test_seekbar_renders_only_track_and_playhead() -> None:
    app = _qapp()
    bar = SeekBar()
    bar.resize(240, 26)
    bar.set_duration(100.0)
    # Internal APIs remain available, but must not create preview artwork.
    bar.set_range(20.0, 80.0)
    bar.set_cut_regions([(10.0, 20.0)])
    bar.set_position(50.0)
    bar.show()
    app.processEvents()

    image = bar.grab().toImage()
    # The former orange/red/yellow range artwork is absent. The light-blue
    # playhead is intentionally not part of these forbidden color families.
    forbidden = 0
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if c.alpha() > 0 and (
                (c.red() > 170 and c.green() < 150 and c.blue() < 140)
                or (c.red() > 190 and c.green() > 130 and c.blue() < 130)
            ):
                forbidden += 1
    assert forbidden == 0


def test_seekbar_endpoint_click_is_still_scrub() -> None:
    _qapp()
    bar = SeekBar()
    bar.resize(240, 26)
    bar.set_duration(100.0)
    positions: list[float] = []
    bar.sig_position_changed.connect(positions.append)
    bar.show()
    QTest.mouseClick(bar, Qt.LeftButton, pos=QPoint(4, 6))
    assert positions
    assert bar._dragging is None


def test_video_preview_has_no_cut_controls_and_export_has_own_controls() -> None:
    _qapp()
    preview = VideoPreview()
    assert not hasattr(preview, "cut_btn")
    assert not hasattr(preview, "undo_cut_btn")
    assert not hasattr(preview, "restore_cut_btn")

    export = RenderTab(preview=preview)
    assert export.btn_in.text() == "A"
    assert export.btn_out.text() == "B"
    texts = {button.text() for button in export.findChildren(QPushButton)}
    assert {"A", "B", "✂ Wytnij", "↶ Cofnij", "Wyczyść wycięcia"} <= texts
    # Nothing to cut / undo / clear until the user selects and cuts.
    assert not export.btn_cut_range.isEnabled()
    assert not export.btn_undo_cut.isEnabled()
    assert not export.btn_clear_cuts.isEnabled()


def test_committed_cuts_shorten_the_shared_preview_axis() -> None:
    """Avidemux-style editing: removed material disappears from the preview bar."""
    _qapp()

    class Controller:
        _cut_regions = [(10.0, 20.0)]

    preview = VideoPreview()
    preview.set_controller(Controller())
    preview.on_duration_ready(100.0)
    preview._on_cut_region_changed()

    assert preview.seek_bar.get_effective_duration() == 90.0
    assert preview.duration_label.text() == "01:30"
    assert preview.seek_bar.orig_to_eff(50.0) == 40.0
    assert preview.seek_bar.eff_to_orig(10.0) == 20.0  # the join shows the frame after the cut
    # Scrubbing can never reach the removed part.
    seen: list[float] = []
    preview.signals.sig_seek_changed.connect(seen.append)
    for eff in (0.0, 9.99, 10.0, 10.01, 45.0, 90.0):
        preview._on_seek(eff)
    preview.signals.sig_seek_changed.disconnect(seen.append)
    assert all(not (10.0 <= t < 20.0) for t in seen), seen


def test_seekbar_shows_ab_marks_only_in_export() -> None:
    app = _qapp()
    bar = SeekBar()
    bar.resize(240, 26)
    bar.set_duration(100.0)
    bar.set_selection_marks(20.0, 60.0)
    bar.show()
    app.processEvents()

    def marked() -> int:
        image = bar.grab().toImage()
        return sum(1 for y in range(image.height()) for x in range(image.width())
                   if (lambda c: c.red() > 190 and c.green() > 130 and c.blue() < 130)(image.pixelColor(x, y)))

    assert marked() == 0          # Projekt: no A/B artwork
    bar.set_export_marks_visible(True)
    app.processEvents()
    assert marked() > 0           # Eksport: A marker drawn


def test_preview_render_has_no_cut_region_overlay() -> None:
    source = Path("src/gui/qt/_mixins/preview_mixin.py").read_text(encoding="utf-8")
    assert "WYCIĘTY FRAGMENT" not in source
    assert "is_in_cut_region(global_time)" not in source
