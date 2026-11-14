"""Mixin for managing cut/trim regions in AppController.

Single source of truth for non-destructive editing: ``self._cut_regions`` is the
normalised list of REMOVED regions in ORIGINAL project time (what every
exporter and the queue snapshot consume).  The GUI works on the shortened axis
and converts through :class:`src.export_ranges.ExportRanges` only.

Every committed change goes through :meth:`_commit_cut_regions`, which keeps the
undo/redo history, notifies the GUI (``sig_cut_regions_changed``) and moves the
preview out of a region that has just been removed.
"""

from __future__ import annotations

from typing import Iterable, Optional, Sequence


class CutMixin:
    # ── model access ─────────────────────────────────────────────────────
    def _cut_duration_s(self) -> Optional[float]:
        duration = float(getattr(self, "video_duration_s", 0.0) or 0.0)
        return duration if duration > 0.0 else None

    def editor_cut_regions(self) -> list:
        """The EDITOR's cuts: what the shortened bar shows and what a new export
        or queue job freezes.  While a queue job renders with its own snapshot
        (``begin_job_cut_regions``) these are kept aside, not lost."""
        stash = getattr(self, "_cut_gui_stash", None)
        return list(stash if stash is not None else (getattr(self, "_cut_regions", None) or []))

    def export_ranges(self):
        """The editor's cuts as an immutable :class:`ExportRanges` (original time)."""
        from src.export_ranges import ExportRanges
        return ExportRanges.from_removed(self.editor_cut_regions(), self._cut_duration_s())

    def _cut_frame_s(self) -> float:
        fps = float(getattr(self, "fps", 0.0) or 0.0)
        return 1.0 / fps if fps > 0 else 0.0

    def _cut_history(self) -> tuple[list, list]:
        if not hasattr(self, "_cut_undo_stack"):
            self._cut_undo_stack = []
            self._cut_redo_stack = []
        return self._cut_undo_stack, self._cut_redo_stack

    def can_undo_cut(self) -> bool:
        return bool(self._cut_history()[0])

    def can_redo_cut(self) -> bool:
        return bool(self._cut_history()[1])

    # ── commit / notify ──────────────────────────────────────────────────
    def _commit_cut_regions(self, regions: Iterable[Sequence[float]], *,
                            history: str = "push", focus_s: Optional[float] = None) -> bool:
        """Install a new removed set.  ``history``: push | undo | redo | none."""
        from src.export_ranges import normalize_regions
        new = list(normalize_regions(regions, self._cut_duration_s()))
        job_active = getattr(self, "_cut_gui_stash", None) is not None
        old = [tuple(r) for r in self.editor_cut_regions()]
        if new == old:
            return False
        undo, redo = self._cut_history()
        if history == "push":
            undo.append(old)
            redo.clear()
        elif history == "undo":
            redo.append(old)
        elif history == "redo":
            undo.append(old)
        if job_active:
            # A queue job is rendering with its own frozen cuts: edit the
            # editor's set only; it returns to the controller after the job.
            self._cut_gui_stash = new
        else:
            self._cut_regions = new
        self._after_cut_regions_changed(focus_s)
        return True

    def _after_cut_regions_changed(self, focus_s: Optional[float] = None) -> None:
        """Tell the GUI the axis changed, then show a frame that still exists."""
        # A cut-specific export view of the HUD model is rebuilt lazily at export
        # time; the per-frame HUD model itself does not depend on the cuts.
        signals = getattr(self, "signals", None)
        if signals is not None and hasattr(signals, "sig_cut_regions_changed"):
            signals.sig_cut_regions_changed.emit()
        ranges = self.export_ranges()
        current = float(getattr(self, "_playback_pos", 0.0) or 0.0)
        target = current if focus_s is None else float(focus_s)
        target = ranges.snap_to_kept(target, frame_s=self._cut_frame_s())
        has_video = bool(getattr(self, "video_path", None)) and self._cut_duration_s() is not None
        if has_video and hasattr(self, "_on_seek_changed"):
            self._on_seek_changed(target)
        else:
            if signals is not None and hasattr(signals, "sig_seek_position"):
                signals.sig_seek_position.emit(target)
            if hasattr(self, "_render_preview"):
                self._render_preview()

    # ── editing operations ───────────────────────────────────────────────
    def add_cut_region(self, start_s: float, end_s: float) -> None:
        """Wytnij fragment ``[start, end)`` podany w ORYGINALNYM czasie projektu."""
        if end_s <= start_s:
            return
        regions = self.editor_cut_regions() + [(float(start_s), float(end_s))]
        self._commit_cut_regions(regions, focus_s=float(end_s))

    def cut_effective_range(self, effective_start_s: float, effective_end_s: float) -> bool:
        """Wytnij fragment zaznaczony na SKRÓCONEJ osi czasu (A–B z podglądu)."""
        ranges = self.export_ranges()
        if ranges.duration_s is None:
            return False
        a, b = sorted((float(effective_start_s), float(effective_end_s)))
        new = ranges.with_effective_cut(a, b)
        return self._commit_cut_regions(new.removed, focus_s=ranges.to_original(b))

    def undo_cut_region(self) -> None:
        """Cofnij ostatnią operację montażową (wcześniejsze wycięcia zostają)."""
        undo, _redo = self._cut_history()
        if not undo:
            return
        self._commit_cut_regions(undo.pop(), history="undo")

    def redo_cut_region(self) -> None:
        """Ponów ostatnio cofniętą operację."""
        _undo, redo = self._cut_history()
        if not redo:
            return
        self._commit_cut_regions(redo.pop(), history="redo")

    def remove_cut_region(self, start_s: float, end_s: float) -> None:
        """Usuń dokładnie pasujący fragment wycięcia."""
        target = (float(start_s), float(end_s))
        current = [tuple(r) for r in self.editor_cut_regions()]
        if target not in current:
            return
        current.remove(target)
        self._commit_cut_regions(current)

    def clear_cut_regions(self) -> None:
        """Przywróć całą oryginalną oś czasu (operację można cofnąć)."""
        if not self.editor_cut_regions():
            return
        self._commit_cut_regions([])

    def reset_cut_state(self) -> None:
        """Nowy projekt: brak wycięć i pusta historia (bez cofania)."""
        self._cut_regions = []
        self._cut_undo_stack = []
        self._cut_redo_stack = []
        self._cut_gui_stash = None
        signals = getattr(self, "signals", None)
        if signals is not None and hasattr(signals, "sig_cut_regions_changed"):
            signals.sig_cut_regions_changed.emit()

    # ── queue jobs: run with the job's frozen cuts, then give the GUI its own back ──
    def begin_job_cut_regions(self, regions: Iterable[Sequence[float]]) -> None:
        """Install a queue job's immutable cut snapshot for the render only."""
        if getattr(self, "_cut_gui_stash", None) is None:
            self._cut_gui_stash = [tuple(r) for r in (getattr(self, "_cut_regions", None) or [])]
        self._cut_regions = [tuple(r) for r in regions]

    def end_job_cut_regions(self) -> None:
        """Restore the editor's own cuts after a queue job (any outcome)."""
        stash = getattr(self, "_cut_gui_stash", None)
        self._cut_gui_stash = None
        if stash is None:
            return
        self._cut_regions = list(stash)
        signals = getattr(self, "signals", None)
        if signals is not None and hasattr(signals, "sig_cut_regions_changed"):
            signals.sig_cut_regions_changed.emit()

    # ── queries used by playback ─────────────────────────────────────────
    def is_in_cut_region(self, seconds: float) -> bool:
        """Sprawdź czy dany czas znajduje się w wyciętym fragmencie."""
        for start_s, end_s in self.editor_cut_regions():
            if start_s <= seconds < end_s:
                return True
        return False

    def _skip_cut_regions(self, seconds: float, forward: bool = True) -> float:
        """Najbliższa widoczna pozycja (czas oryginalny), dokładnie na granicy cięcia.

        Wewnątrz wycięcia: pierwsza klatka za nim (albo ostatnia zachowana klatka,
        gdy wycięcie sięga końca materiału).  Bez marginesów czasowych.
        """
        ranges = self.export_ranges()
        if ranges.is_empty:
            return seconds
        if not forward:
            region = ranges.removed_at(seconds)
            if region is not None and region[0] > 0.0:
                return max(0.0, region[0] - self._cut_frame_s())
        return ranges.snap_to_kept(seconds, frame_s=self._cut_frame_s())
