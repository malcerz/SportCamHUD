"""Regression tests for the internal Export cut-range time mapping."""

from __future__ import annotations

import sys
import os
import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


# ---------------------------------------------------------------------------
# Testy SeekBar
# ---------------------------------------------------------------------------

class TestSeekBar:
    def test_default_range(self, qapp):
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        a, b = sb.get_range()
        assert a == 0.0
        assert b == 100.0

    def test_range_after_duration(self, qapp):
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(45.0)
        a, b = sb.get_range()
        assert a == 0.0
        assert b == 45.0

    def test_default_range_is_not_a_cut_selection(self, qapp):
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(60.0)
        assert not sb.has_selection()

    def test_set_range_ordered(self, qapp):
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(60.0)
        sb.set_range(50.0, 5.0)
        a, b = sb.get_range()
        assert a == 5.0
        assert b == 50.0

    def test_cut_regions_stored(self, qapp):
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(60.0)
        sb.set_cut_regions([(10.0, 20.0), (40.0, 50.0)])
        assert len(sb._cut_regions) == 2
        assert sb._cut_regions[0] == (10.0, 20.0)
        assert sb.get_range() == (0.0, 40.0)


# ---------------------------------------------------------------------------
# Testy flow: przeciągnij A-B → kliknij ✂
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Testy skipowania pozycji
# ---------------------------------------------------------------------------

class _Ctrl:
    """Real CutMixin on a minimal controller (no player)."""

    def __new__(cls, duration: float = 100.0, fps: float = 30.0):
        from src.gui.qt._mixins.cut_mixin import CutMixin
        from src.gui.qt.signals import get_signals

        class Controller(CutMixin):
            def _render_preview(self, *_a) -> None:
                pass

        ctrl = Controller()
        ctrl._cut_regions = []
        ctrl.signals = get_signals()
        ctrl.video_duration_s = duration
        ctrl.fps = fps
        return ctrl


class TestSkipCutRegions:
    """Pozycja w wycięciu → dokładnie pierwsza klatka za nim (bez marginesu 100 ms)."""

    def test_skip_is_exact(self, qapp):
        ctrl = _Ctrl()
        ctrl.add_cut_region(10.0, 20.0)
        ctrl.add_cut_region(30.0, 40.0)
        assert ctrl._skip_cut_regions(5.0) == 5.0
        assert ctrl._skip_cut_regions(9.95) == 9.95      # tuż przed cięciem: nadal widoczne
        assert ctrl._skip_cut_regions(10.0) == 20.0      # początek cięcia należy do wycięcia
        assert ctrl._skip_cut_regions(15.0) == 20.0
        assert ctrl._skip_cut_regions(20.0) == 20.0      # koniec cięcia jest zachowany
        assert ctrl._skip_cut_regions(25.0) == 25.0
        assert ctrl._skip_cut_regions(35.0) == 40.0

    def test_cut_reaching_the_end_stops_on_last_kept_frame(self, qapp):
        ctrl = _Ctrl()
        ctrl.add_cut_region(90.0, 100.0)
        assert ctrl._skip_cut_regions(95.0) == pytest.approx(90.0 - 1 / 30.0)
        assert ctrl._skip_cut_regions(100.0) == pytest.approx(90.0 - 1 / 30.0)

    def test_backward_skip_lands_before_the_cut(self, qapp):
        ctrl = _Ctrl()
        ctrl.add_cut_region(10.0, 20.0)
        assert ctrl._skip_cut_regions(15.0, forward=False) == pytest.approx(10.0 - 1 / 30.0)

    def test_history_undo_redo(self, qapp):
        ctrl = _Ctrl(600.0)
        ctrl.cut_effective_range(120.0, 210.0)
        ctrl.cut_effective_range(300.0, 330.0)
        assert ctrl._cut_regions == [(120.0, 210.0), (390.0, 420.0)]
        ctrl.undo_cut_region()
        assert ctrl._cut_regions == [(120.0, 210.0)]
        ctrl.redo_cut_region()
        assert ctrl._cut_regions == [(120.0, 210.0), (390.0, 420.0)]
        ctrl.undo_cut_region()
        ctrl.cut_effective_range(0.0, 10.0)          # nowa operacja kasuje „ponów”
        assert not ctrl.can_redo_cut()
        ctrl.clear_cut_regions()
        assert ctrl._cut_regions == []
        ctrl.undo_cut_region()
        assert ctrl._cut_regions == [(0.0, 10.0), (120.0, 210.0)]

    def test_queue_job_cuts_do_not_destroy_editor_cuts(self, qapp):
        ctrl = _Ctrl()
        ctrl.add_cut_region(10.0, 20.0)
        ctrl.begin_job_cut_regions([(50.0, 60.0)])
        assert ctrl._cut_regions == [(50.0, 60.0)]          # render używa migawki zadania
        assert ctrl.editor_cut_regions() == [(10.0, 20.0)]  # GUI nadal pokazuje swoje
        ctrl.add_cut_region(30.0, 40.0)                     # edycja w trakcie zadania
        assert ctrl._cut_regions == [(50.0, 60.0)]
        ctrl.end_job_cut_regions()
        assert ctrl._cut_regions == [(10.0, 20.0), (30.0, 40.0)]


# ---------------------------------------------------------------------------
# Testy wstrzykiwania cut_regions do layoutu
# ---------------------------------------------------------------------------

class TestLayoutInjection:
    def test_cut_regions_in_layout(self):
        layout = {"indicators": {}, "width": 1920, "height": 1080}
        cuts = [(5.0, 15.0), (30.0, 45.0)]
        layout_with_cuts = dict(layout, cut_regions=list(cuts))
        assert layout_with_cuts["cut_regions"] == cuts
        assert "cut_regions" not in layout

    def test_empty_cuts(self):
        layout = {"indicators": {}}
        cuts: list = []
        layout_with_cuts = dict(layout, cut_regions=list(cuts))
        assert layout_with_cuts["cut_regions"] == []


# ---------------------------------------------------------------------------
# Testy mapowania efektywny <-> oryginalny czas
# ---------------------------------------------------------------------------

class TestTimeMapping:
    """Testy eff_to_orig i orig_to_eff dla SeekBar."""

    def test_no_cuts_identity(self, qapp):
        """Bez cięć: eff==orig (identyczność)."""
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(100.0)
        assert sb.eff_to_orig(50.0) == 50.0
        assert sb.orig_to_eff(50.0) == 50.0

    def test_single_cut_mapping(self, qapp):
        """Pojedyncze cięcie (20,30): eff po cięciu przesuwa się o 10."""
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(100.0)
        sb.set_cut_regions([(20.0, 30.0)])

        # eff=15 → orig=15 (przed cięciem)
        assert sb.eff_to_orig(15.0) == pytest.approx(15.0)
        # eff=25 → orig=35 (po cięciu 10s)
        assert sb.eff_to_orig(25.0) == pytest.approx(35.0)
        #反向: orig=35 → eff=25
        assert sb.orig_to_eff(35.0) == pytest.approx(25.0)
        # effective duration = 100 - 10 = 90
        assert sb.get_effective_duration() == pytest.approx(90.0)

    def test_multiple_cuts_mapping(self, qapp):
        """Dwa cięcia: (10,15) i (30,40) → eff duration = 75."""
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(100.0)
        sb.set_cut_regions([(10.0, 15.0), (30.0, 40.0)])

        # effective duration = 100 - 5 - 10 = 85
        assert sb.get_effective_duration() == pytest.approx(85.0)

        # eff=5 → orig=5 (przed pierwszym cięciem)
        assert sb.eff_to_orig(5.0) == pytest.approx(5.0)
        # eff=10 → orig=15 (na granicy pierwszego cięcia, po 5s = 10s przed cięciem + 0)
        assert sb.eff_to_orig(10.0) == pytest.approx(15.0)
        # eff=15 → orig=20 (po pierwszym cięciu: 5s dodatkowego przesunięcia)
        assert sb.eff_to_orig(15.0) == pytest.approx(20.0)
        # eff=25 → orig=40 (na granicy drugiego cięcia — przeskakuje za nie)
        assert sb.eff_to_orig(25.0) == pytest.approx(40.0)
        # eff=30 → orig=45 (po drugim cięciu: 10s dodatkowego przesunięcia)
        assert sb.eff_to_orig(30.0) == pytest.approx(45.0)

        #反向 tests
        assert sb.orig_to_eff(5.0) == pytest.approx(5.0)
        assert sb.orig_to_eff(20.0) == pytest.approx(15.0)
        assert sb.orig_to_eff(45.0) == pytest.approx(30.0)

    def test_boundary_values(self, qapp):
        """Testy na granicach: 0 i koniec."""
        from src.gui.qt.widgets.seek_bar import SeekBar
        sb = SeekBar()
        sb.set_duration(100.0)
        sb.set_cut_regions([(20.0, 30.0)])

        # eff=0 → orig=0
        assert sb.eff_to_orig(0.0) == pytest.approx(0.0)
        assert sb.orig_to_eff(0.0) == pytest.approx(0.0)

        # eff=90 (koniec) → orig=100 (koniec)
        assert sb.eff_to_orig(90.0) == pytest.approx(100.0)
        assert sb.orig_to_eff(100.0) == pytest.approx(90.0)


# ---------------------------------------------------------------------------
# Uruchamianie
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
