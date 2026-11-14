"""Testy przebudowanej zakładki Rendering.

Weryfikują:
- współdzielenie JEDNEJ instancji VideoPreview między zakładkami Projekt i Rendering,
- przenoszenie podglądu przy zmianie zakładki (bez duplikacji backendu),
- montaż A/B + nożyczki na skróconej osi czasu (CutMixin / ExportRanges),
- zachowanie istniejących opcji eksportu (nazwy atrybutów).
"""

from __future__ import annotations

import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pytest
from PySide6.QtWidgets import QApplication

from src.gui.qt.signals import get_signals
from src.gui.qt._mixins.cut_mixin import CutMixin
from src.gui.qt.widgets.video_preview import VideoPreview


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


class MockController(CutMixin):
    """Minimalny kontroler z REALNYM CutMixin (ta sama logika co AppController)."""

    def __init__(self) -> None:
        self._cut_regions: list[tuple[float, float]] = []
        self.signals = get_signals()
        self.video_duration_s = 100.0
        self.fps = 30.0
        self.mpv_player = None
        self._renders = 0

    def _render_preview(self, *_args) -> None:
        self._renders += 1


@pytest.fixture
def ctrl():
    return MockController()


@pytest.fixture
def shared_setup(qapp, ctrl):
    """Symuluje MainWindow: wspólny VideoPreview + podłączone sygnały + RenderTab."""
    preview = VideoPreview()
    preview.set_controller(ctrl)
    s = get_signals()
    s.sig_preview_frame_ready.connect(preview.on_frame_ready)
    s.sig_bboxes_ready.connect(preview.set_bboxes)
    s.sig_video_duration_ready.connect(preview.on_duration_ready)
    s.sig_seek_position.connect(preview._on_seek_position)
    s.sig_cut_region_added.connect(preview._on_cut_region_changed)
    s.sig_cut_region_removed.connect(preview._on_cut_region_changed)
    s.sig_cut_regions_cleared.connect(preview._on_cut_region_changed)
    from src.gui.qt.tabs.render_tab import RenderTab
    rt = RenderTab(preview=preview)
    rt.set_controller(ctrl)
    return preview, rt, ctrl


# ---------------------------------------------------------------------------
# CutMixin.remove_cut_region
# ---------------------------------------------------------------------------

class TestRemoveCutRegion:
    def test_remove_existing(self, ctrl):
        ctrl.add_cut_region(0.0, 10.0)
        ctrl.add_cut_region(90.0, 100.0)
        assert (0.0, 10.0) in ctrl._cut_regions
        ctrl.remove_cut_region(0.0, 10.0)
        assert (0.0, 10.0) not in ctrl._cut_regions
        assert (90.0, 100.0) in ctrl._cut_regions

    def test_remove_missing_is_noop(self, ctrl):
        ctrl.add_cut_region(5.0, 20.0)
        ctrl.remove_cut_region(0.0, 10.0)
        assert ctrl._cut_regions == [(5.0, 20.0)]


# ---------------------------------------------------------------------------
# Współdzielony podgląd
# ---------------------------------------------------------------------------

class TestSharedPreview:
    def test_same_instance_in_both_tabs(self, shared_setup):
        preview, rt, _ = shared_setup
        assert rt.video_preview is preview

    def test_owns_preview_when_standalone(self, qapp):
        from src.gui.qt.tabs.render_tab import RenderTab
        from src.gui.qt.tabs.project_tab import ProjectTab
        rt = RenderTab()
        pt = ProjectTab()
        assert rt._owns_preview
        assert pt._owns_preview
        assert rt.video_preview is not None
        assert pt.video_preview is not None


class TestMainWindowSharing:
    def test_preview_moves_between_tabs(self, qapp):
        from src.gui.qt.main_window import MainWindow
        win = MainWindow()
        qapp.processEvents()

        # Startowo podgląd jest w zakładce Projekt
        assert win.preview.parentWidget() is win._project_tab.preview_slot

        # Przełączenie na Rendering → podgląd przeniesiony
        win.tabs.setCurrentWidget(win._render_tab)
        qapp.processEvents()
        assert win.preview.parentWidget() is win._render_tab.preview_slot

        # Powrót do Projekt → podgląd wraca
        win.tabs.setCurrentWidget(win._project_tab)
        qapp.processEvents()
        assert win.preview.parentWidget() is win._project_tab.preview_slot

        # To ta sama instancja w obu zakładkach (brak duplikacji backendu)
        assert win._project_tab.video_preview is win.preview
        assert win._render_tab.video_preview is win.preview

    def test_set_controller_binds_once(self, qapp):
        from src.gui.qt.main_window import MainWindow
        win = MainWindow()
        calls = []

        class Ctrl:
            def set_video_widget(self, *a):
                calls.append("bind")

        win.set_controller(Ctrl())
        # set_controller wiąże współdzielony podgląd dokładnie raz
        assert len(calls) == 1

    def test_preview_has_no_cut_tools(self, qapp):
        """Preview exposes no cut controls; Export owns the A/B editing controls."""
        from src.gui.qt.main_window import MainWindow
        win = MainWindow()
        win.show()
        qapp.processEvents()

        # The shared preview stays free of range-selection controls.
        assert win.preview.parentWidget() is win._project_tab.preview_slot
        assert not hasattr(win.preview, "cut_btn")
        assert not hasattr(win.preview, "undo_cut_btn")
        assert not hasattr(win.preview, "restore_cut_btn")

        # Rendering moves the same clean preview; range controls are on tab.
        win.tabs.setCurrentWidget(win._render_tab)
        qapp.processEvents()
        assert win.preview.parentWidget() is win._render_tab.preview_slot
        assert win._render_tab.btn_in.isVisible()
        assert win._render_tab.btn_out.isVisible()

        # powrót do Projekt → preview remains clean
        win.tabs.setCurrentWidget(win._project_tab)
        qapp.processEvents()
        assert win.preview.parentWidget() is win._project_tab.preview_slot
        assert not hasattr(win.preview, "cut_btn")


class TestMpvAvailability:
    """check_mpv_availability — zgłaszanie błędu przy braku libmpv."""

    def test_reports_error_when_missing(self, qapp, monkeypatch):
        from PySide6.QtWidgets import QMessageBox
        from src.gui.qt.main_window import MainWindow
        from src.gui.qt import _mixins

        # uniknij modalnego okna w teście
        monkeypatch.setattr(
            QMessageBox, "critical",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok),
        )
        win = MainWindow()
        errors: list[str] = []
        win.signals.sig_error.connect(errors.append)

        monkeypatch.setattr(_mixins.playback_mixin, "_MPV_AVAILABLE", False)
        win.check_mpv_availability()

        assert len(errors) == 1
        assert "libmpv" in errors[0]

    def test_silent_when_available(self, qapp, monkeypatch):
        from PySide6.QtWidgets import QMessageBox
        from src.gui.qt.main_window import MainWindow
        from src.gui.qt import _mixins

        monkeypatch.setattr(
            QMessageBox, "critical",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok),
        )
        win = MainWindow()
        errors: list[str] = []
        win.signals.sig_error.connect(errors.append)

        monkeypatch.setattr(_mixins.playback_mixin, "_MPV_AVAILABLE", True)
        win.check_mpv_availability()

        assert errors == []


# ---------------------------------------------------------------------------
# Zaznaczenie A/B i wycinanie (jak Avidemux)
# ---------------------------------------------------------------------------

class TestAbSelectionAndCuts:
    """A/B tylko zaznaczają; nożyczki usuwają fragment z logicznej osi czasu."""

    @staticmethod
    def _mark(rt, a: float, b: float) -> None:
        sb = rt.video_preview.seek_bar
        sb.set_position(a)
        rt.btn_in.click()
        sb.set_position(b)
        rt.btn_out.click()

    @staticmethod
    def _open(shared_setup, duration: float = 100.0):
        preview, rt, ctrl = shared_setup
        ctrl.video_duration_s = duration
        preview.on_duration_ready(duration)
        return preview, rt, ctrl

    def test_marks_alone_do_not_change_the_film(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        assert not rt.btn_cut_range.isEnabled()
        self._mark(rt, 10.0, 40.0)
        assert ctrl._cut_regions == []
        assert preview.seek_bar.get_effective_duration() == 100.0
        assert preview.duration_label.text() == "01:40"
        assert rt.lbl_in.text() == "A: 00:10"
        assert rt.lbl_out.text() == "B: 00:40"
        assert preview.seek_bar.get_selection_marks() == (10.0, 40.0)
        assert rt.btn_cut_range.isEnabled()

    def test_scissors_need_a_valid_selection(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        preview.seek_bar.set_position(30.0)
        rt.btn_in.click()
        assert not rt.btn_cut_range.isEnabled()
        rt._on_cut_range()  # bez B: nic nie wycina
        assert ctrl._cut_regions == []
        # B przed A: zostaje nowy B, A trzeba ustawić ponownie.
        preview.seek_bar.set_position(20.0)
        rt.btn_out.click()
        assert rt._in_frame is None and rt._out_frame == 600
        assert not rt.btn_cut_range.isEnabled()

    def test_cut_shortens_bar_and_shows_frame_after_cut(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        self._mark(rt, 20.0, 50.0)
        rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(20.0, 50.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(70.0)
        assert preview.duration_label.text() == "01:10"
        # Klatka oryginalna 50 s stoi teraz na pozycji 20 s skróconej osi.
        assert preview.seek_bar.get_position() == pytest.approx(20.0)
        assert preview.seek_bar.eff_to_orig(20.0) == pytest.approx(50.0)
        # Zaznaczenie znika, można od razu zaznaczać dalej.
        assert rt._in_frame is None and rt._out_frame is None
        assert preview.seek_bar.get_selection_marks() == (None, None)
        assert not rt.btn_cut_range.isEnabled()
        assert rt.btn_undo_cut.isEnabled() and rt.btn_clear_cuts.isEnabled()
        assert rt.lbl_cuts.text() == "Długość: 01:10 · wycięto 00:30 (1)"

    def test_second_cut_is_selected_on_the_shortened_axis(self, shared_setup):
        """Film 600 s: 120–210, potem 300–330 na osi 510 s = oryginalne 390–420."""
        preview, rt, ctrl = self._open(shared_setup, 600.0)
        self._mark(rt, 120.0, 210.0)
        rt.btn_cut_range.click()
        assert preview.seek_bar.get_effective_duration() == pytest.approx(510.0)
        self._mark(rt, 300.0, 330.0)
        assert ctrl._cut_regions == [(120.0, 210.0)]  # samo A/B niczego nie zmienia
        rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(120.0, 210.0), (390.0, 420.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(480.0)
        assert preview.duration_label.text() == "08:00"

    def test_three_cuts_give_the_right_total(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup, 600.0)
        for a, b in ((60.0, 90.0), (100.0, 160.0), (300.0, 310.0)):  # zawsze na bieżącej osi
            self._mark(rt, a, b)
            rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(60.0, 90.0), (130.0, 190.0), (390.0, 400.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(500.0)
        kept = ctrl.export_ranges().kept()
        assert kept == ((0.0, 60.0), (90.0, 130.0), (190.0, 390.0), (400.0, 600.0))

    def test_selection_across_a_join_absorbs_the_old_cut(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        self._mark(rt, 20.0, 30.0)
        rt.btn_cut_range.click()
        # 15..25 na skróconej osi obejmuje połączenie (20): oryginalne 15..35.
        self._mark(rt, 15.0, 25.0)
        rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(15.0, 35.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(80.0)  # bez podwójnego odejmowania

    def test_mark_exactly_on_a_join(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        self._mark(rt, 20.0, 30.0)
        rt.btn_cut_range.click()
        self._mark(rt, 20.0, 40.0)  # A dokładnie na połączeniu
        assert rt._in_orig == pytest.approx(30.0)  # klatka ZA wycięciem
        rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(20.0, 50.0)]
        self._mark(rt, 10.0, 20.0)  # B dokładnie na połączeniu
        rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(10.0, 50.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(60.0)

    def test_cut_at_start_and_at_end(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        self._mark(rt, 0.0, 10.0)
        rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(0.0, 10.0)]
        assert preview.seek_bar.get_position() == pytest.approx(0.0)
        self._mark(rt, 80.0, 90.0)  # koniec skróconej osi (90 s)
        assert rt._out_orig == pytest.approx(100.0)
        rt.btn_cut_range.click()
        assert ctrl._cut_regions == [(0.0, 10.0), (90.0, 100.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(80.0)
        # Po wycięciu końca podgląd stoi na ostatniej zachowanej klatce.
        assert preview.seek_bar.get_position() == pytest.approx(80.0 - 1 / 30.0)

    def test_undo_redo_and_clear(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup, 600.0)
        self._mark(rt, 120.0, 210.0)
        rt.btn_cut_range.click()
        self._mark(rt, 300.0, 330.0)
        rt.btn_cut_range.click()
        rt.btn_undo_cut.click()  # cofa tylko ostatnie wycięcie
        assert ctrl._cut_regions == [(120.0, 210.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(510.0)
        assert rt.btn_redo_cut.isEnabled()
        rt.btn_redo_cut.click()
        assert ctrl._cut_regions == [(120.0, 210.0), (390.0, 420.0)]
        assert not rt.btn_redo_cut.isEnabled()
        rt.btn_clear_cuts.click()
        assert ctrl._cut_regions == []
        assert preview.seek_bar.get_effective_duration() == pytest.approx(600.0)
        assert preview.duration_label.text() == "10:00"
        assert rt.lbl_cuts.text() == "Długość: 10:00"
        rt.btn_undo_cut.click()  # „Wyczyść wycięcia” też można cofnąć
        assert ctrl._cut_regions == [(120.0, 210.0), (390.0, 420.0)]

    def test_clearing_the_selection_keeps_committed_cuts(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        self._mark(rt, 20.0, 50.0)
        rt.btn_cut_range.click()
        self._mark(rt, 5.0, 10.0)
        rt.btn_clear_selection.click()
        assert rt._in_frame is None and rt._out_frame is None
        assert ctrl._cut_regions == [(20.0, 50.0)]
        assert preview.seek_bar.get_effective_duration() == pytest.approx(70.0)

    def test_frame_steps_move_marks_by_one_frame(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        self._mark(rt, 10.0, 20.0)
        rt.btn_in_next.click()
        assert rt._in_frame == 301
        rt.btn_in_prev.click()
        rt.btn_out_next.click()
        assert (rt._in_frame, rt._out_frame) == (300, 601)
        assert ctrl._cut_regions == []

    def test_export_takes_exactly_the_committed_cuts(self, shared_setup):
        """Zaznaczenie A–B nie ogranicza eksportu; eksport = wycięcia kontrolera."""
        preview, rt, ctrl = self._open(shared_setup)
        self._mark(rt, 20.0, 50.0)
        rt.btn_cut_range.click()
        self._mark(rt, 5.0, 10.0)
        rt._ensure_range_applied()
        assert ctrl._cut_regions == [(20.0, 50.0)]

    def test_new_video_resets_selection(self, shared_setup):
        preview, rt, ctrl = self._open(shared_setup)
        preview.seek_bar.set_position(10.0)
        rt.btn_in.click()
        assert rt._in_orig == 10.0
        rt._on_video_duration_ready(200.0)
        assert rt._in_orig is None and rt._out_orig is None

    def test_tab_switch_keeps_the_shortened_axis(self, qapp):
        """Zmiana zakładki nie przywraca wyciętych fragmentów ani nie psuje mapowania."""
        from src.gui.qt.main_window import MainWindow
        win = MainWindow()
        ctrl = MockController()
        ctrl.video_duration_s = 600.0
        win.preview._controller = ctrl
        win._render_tab._controller = ctrl
        win.preview.on_duration_ready(600.0)
        win.tabs.setCurrentWidget(win._render_tab)
        qapp.processEvents()
        ctrl.add_cut_region(120.0, 210.0)
        assert win.preview.seek_bar.get_effective_duration() == pytest.approx(510.0)
        for tab in (win._project_tab, win._render_tab, win._project_tab):
            win.tabs.setCurrentWidget(tab)
            qapp.processEvents()
            assert win.preview.seek_bar.get_effective_duration() == pytest.approx(510.0)
            assert win.preview.seek_bar.eff_to_orig(120.0) == pytest.approx(210.0)
            assert win.preview.duration_label.text() == "08:30"
        assert ctrl._cut_regions == [(120.0, 210.0)]


# ---------------------------------------------------------------------------
# Opcje eksportu — zachowanie istniejących atrybutów
# ---------------------------------------------------------------------------

class TestExportOptions:
    def test_attributes_preserved(self, shared_setup):
        _, rt, _ = shared_setup
        assert hasattr(rt, "cmb_encoder")
        assert hasattr(rt, "cmb_resolution")
        assert hasattr(rt, "cmb_rotation")
        assert hasattr(rt, "cmb_update_rate")
        assert hasattr(rt, "cmb_hud_resolution")
        assert [rt.cmb_hud_resolution.itemText(i) for i in range(rt.cmb_hud_resolution.count())] == ["Auto", "100%", "75%", "50%"]
        assert rt.cmb_hud_resolution.currentText() == "Auto"
        assert hasattr(rt, "edit_bitrate")
        assert hasattr(rt, "edit_output")
        assert hasattr(rt, "btn_render")
        assert hasattr(rt, "btn_cancel")
        assert hasattr(rt, "progress")
        assert hasattr(rt, "lbl_stats")

    def test_encoder_options(self, shared_setup):
        _, rt, _ = shared_setup
        items = [rt.cmb_encoder.itemText(i) for i in range(rt.cmb_encoder.count())
                 if not rt.cmb_encoder.itemText(i).startswith("generic")]  # probe-gated Generic, tested separately
        from src.ffmpeg.backend_capabilities import get_available_backends
        expected = [b for b in get_available_backends() if b != "generic"]  # Generic is probe-gated, tested separately
        assert items == expected

    def test_render_options_dict(self, shared_setup):
        _, rt, _ = shared_setup
        rt.edit_output.setText("out.mp4")
        options = {
            "encoder": rt.cmb_encoder.currentText(),
            "resolution": rt.cmb_resolution.currentText(),
            "rotation": rt.cmb_rotation.currentText(),
            "update_rate": rt.cmb_update_rate.currentText(),
            "bitrate": rt.edit_bitrate.text().strip(),
            "output": rt.edit_output.text().strip(),
        }
        assert options["output"] == "out.mp4"
        assert options["encoder"] in ("auto", "nv", "amd", "intel", "cpu")
