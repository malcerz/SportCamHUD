"""Backend-neutral model of the parts of a project that are removed from an export.

One contract for GUI selection (IN/OUT + interior cuts), the export queue and
every encoder front end.  The GUI works in *removed* regions on the compressed
project axis (``controller._cut_regions``); this module normalises them
(clamp, sort, merge overlapping *and* touching regions), derives the *kept*
regions that are actually exported, and (de)serialises them for the queue.

Times are seconds on the project axis (the concatenation of all clips), so a
region crossing a clip boundary is a single region; splitting per clip is done
by ``VideoTimeline.subset_excluding`` which consumes ``removed``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

SCHEMA_VERSION = 1
# Regions shorter than this are numerical noise from slider rounding.
MIN_REGION_S = 1e-6


class ExportRangeError(ValueError):
    """The requested ranges cannot produce an export."""


def normalize_regions(
    regions: Iterable[Sequence[float]], duration_s: Optional[float] = None
) -> tuple[tuple[float, float], ...]:
    """Clamp to ``[0, duration]``, drop empty regions, sort, merge overlapping/touching."""
    cleaned: list[tuple[float, float]] = []
    for region in regions or ():
        start, end = float(region[0]), float(region[1])
        if duration_s is not None:
            start = max(0.0, min(float(duration_s), start))
            end = max(0.0, min(float(duration_s), end))
        else:
            start = max(0.0, start)
            end = max(0.0, end)
        if end - start <= MIN_REGION_S:
            continue
        cleaned.append((start, end))
    cleaned.sort(key=lambda item: item[0])
    merged: list[tuple[float, float]] = []
    for start, end in cleaned:
        if merged and start <= merged[-1][1] + MIN_REGION_S:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return tuple(merged)


@dataclass(frozen=True)
class ExportRanges:
    """Immutable set of removed regions.  ``duration_s`` is optional (None = unknown)."""

    removed: tuple[tuple[float, float], ...] = ()
    duration_s: Optional[float] = None

    @classmethod
    def from_removed(
        cls, regions: Iterable[Sequence[float]], duration_s: Optional[float] = None
    ) -> "ExportRanges":
        duration = None if duration_s is None else float(duration_s)
        return cls(normalize_regions(regions, duration), duration)

    @classmethod
    def from_in_out(
        cls,
        in_s: Optional[float],
        out_s: Optional[float],
        interior_cuts: Iterable[Sequence[float]],
        duration_s: float,
    ) -> "ExportRanges":
        """Compose IN/OUT boundaries and interior cuts into one removed set."""
        regions = list(interior_cuts or ())
        if in_s is not None and float(in_s) > MIN_REGION_S:
            regions.append((0.0, float(in_s)))
        if out_s is not None and float(out_s) < float(duration_s) - MIN_REGION_S:
            regions.append((float(out_s), float(duration_s)))
        return cls.from_removed(regions, duration_s)

    # -- derived -----------------------------------------------------------
    @property
    def is_empty(self) -> bool:
        return not self.removed

    @property
    def removed_duration_s(self) -> float:
        return sum(end - start for start, end in self.removed)

    def kept(self, duration_s: Optional[float] = None) -> tuple[tuple[float, float], ...]:
        """Ordered regions that are exported (the complement of ``removed``)."""
        duration = self.duration_s if duration_s is None else float(duration_s)
        if duration is None:
            raise ExportRangeError("project duration is required to compute kept regions")
        kept: list[tuple[float, float]] = []
        cursor = 0.0
        for start, end in normalize_regions(self.removed, duration):
            if start > cursor + MIN_REGION_S:
                kept.append((cursor, start))
            cursor = max(cursor, end)
        if cursor < duration - MIN_REGION_S:
            kept.append((cursor, duration))
        return tuple(kept)

    def kept_duration_s(self, duration_s: Optional[float] = None) -> float:
        return sum(end - start for start, end in self.kept(duration_s))

    # -- shortened ("effective") axis ----------------------------------------
    # The GUI shows the material with the removed regions taken out, like
    # Avidemux after a cut.  Removed regions stay in ORIGINAL project time
    # (what every exporter consumes); these two mappings are the only bridge.
    def effective_duration_s(self, duration_s: Optional[float] = None) -> float:
        return self.kept_duration_s(duration_s)

    def to_original(self, effective_s: float, duration_s: Optional[float] = None) -> float:
        """Shortened-axis time -> original time.

        A position exactly on a join belongs to the LATER kept fragment (the
        first frame after the cut), never to the removed region.
        """
        kept = self.kept(duration_s)
        if not kept:
            return 0.0
        eff = max(0.0, float(effective_s))
        acc = 0.0
        for start, end in kept:
            length = end - start
            if eff < acc + length - MIN_REGION_S:
                return start + max(0.0, eff - acc)
            acc += length
        return kept[-1][1]

    def to_effective(self, original_s: float, duration_s: Optional[float] = None) -> float:
        """Original time -> shortened-axis time (inside a removed region: its join)."""
        orig = float(original_s)
        acc = 0.0
        for start, end in self.kept(duration_s):
            if orig <= start:
                return acc
            if orig < end:
                return acc + (orig - start)
            acc += end - start
        return acc

    def joins(self, duration_s: Optional[float] = None) -> tuple[float, ...]:
        """Shortened-axis positions where two kept fragments meet (interior only)."""
        out: list[float] = []
        acc = 0.0
        kept = self.kept(duration_s)
        for start, end in kept[:-1]:
            acc += end - start
            out.append(acc)
        return tuple(out)

    def removed_at(self, original_s: float) -> Optional[tuple[float, float]]:
        """The removed region containing ``original_s`` (``start <= t < end``)."""
        t = float(original_s)
        for start, end in self.removed:
            if start - MIN_REGION_S <= t < end - MIN_REGION_S:
                return (start, end)
        return None

    def next_removed_after(self, original_s: float) -> Optional[tuple[float, float]]:
        """First removed region starting at or after ``original_s``."""
        t = float(original_s)
        for start, end in self.removed:
            if start >= t - MIN_REGION_S:
                return (start, end)
        return None

    def snap_to_kept(self, original_s: float, duration_s: Optional[float] = None,
                     frame_s: float = 0.0) -> float:
        """Nearest visible original time: unchanged when kept, otherwise the
        first frame after the removed region (or the last kept frame when the
        region reaches the end of the material).  No arbitrary margins."""
        duration = self.duration_s if duration_s is None else float(duration_s)
        t = max(0.0, float(original_s))
        if duration is not None:
            t = min(t, duration)
        region = self.removed_at(t)
        if region is None and duration is not None and self.removed \
                and self.removed[-1][1] >= duration - MIN_REGION_S and t >= self.removed[-1][0]:
            region = self.removed[-1]  # exactly at the end of a tail cut
        if region is None:
            return t
        start, end = region
        if duration is not None and end >= duration - MIN_REGION_S:
            return max(0.0, start - max(0.0, float(frame_s)))
        return end

    def with_removed(self, start_s: float, end_s: float) -> "ExportRanges":
        """A new set with one more removed region (original time), normalised."""
        return ExportRanges.from_removed(list(self.removed) + [(start_s, end_s)], self.duration_s)

    def with_effective_cut(self, effective_start_s: float, effective_end_s: float) -> "ExportRanges":
        """Remove ``[a, b)`` given on the SHORTENED axis.

        The range is converted to original time first; regions already removed
        between the two ends are absorbed by the merge, so nothing is counted
        (or subtracted) twice and no kept material outside ``[a, b)`` is lost.
        """
        a, b = sorted((float(effective_start_s), float(effective_end_s)))
        if b - a <= MIN_REGION_S:
            return self
        return self.with_removed(self.to_original(a), self.to_original(b))

    # -- frame domain (exact, no float margins) ------------------------------
    def kept_frames(self, fps: float, total_frames: Optional[int] = None) -> tuple[tuple[int, int], ...]:
        """Kept regions as ``[first, last+1)`` original frame indices."""
        fps = float(fps)
        if total_frames is None:
            if self.duration_s is None:
                raise ExportRangeError("project duration is required to compute kept frames")
            total_frames = max(1, int(round(self.duration_s * fps)))
        total = int(total_frames)
        out: list[tuple[int, int]] = []
        cursor = 0
        for start, end in self.removed:
            first = max(0, min(total, int(round(start * fps))))
            last = max(0, min(total, int(round(end * fps))))
            if first > cursor:
                out.append((cursor, first))
            cursor = max(cursor, last)
        if cursor < total:
            out.append((cursor, total))
        return tuple(out)

    def effective_frame_count(self, fps: float, total_frames: Optional[int] = None) -> int:
        return sum(b - a for a, b in self.kept_frames(fps, total_frames))

    def original_frame(self, effective_frame: int, fps: float, total_frames: Optional[int] = None) -> int:
        """Shortened-axis frame index -> original frame index (clamped)."""
        kept = self.kept_frames(fps, total_frames)
        if not kept:
            return 0
        frame = max(0, int(effective_frame))
        for first, last in kept:
            if frame < last - first:
                return first + frame
            frame -= last - first
        return kept[-1][1] - 1

    def effective_frame(self, original_frame: int, fps: float, total_frames: Optional[int] = None) -> int:
        """Original frame index -> shortened-axis frame (removed frame: next kept one)."""
        kept = self.kept_frames(fps, total_frames)
        frame = int(original_frame)
        acc = 0
        for first, last in kept:
            if frame < first:
                return acc
            if frame < last:
                return acc + frame - first
            acc += last - first
        return max(0, acc - 1)

    def validate(self, duration_s: Optional[float] = None) -> None:
        """Raise ``ExportRangeError`` if nothing would be exported."""
        duration = self.duration_s if duration_s is None else duration_s
        if self.is_empty or duration is None:
            return
        if not self.kept(duration):
            raise ExportRangeError("Wycięcia usuwają cały materiał — nic nie zostanie wyeksportowane.")

    # -- serialisation (queue / JSON) --------------------------------------
    def to_dict(self) -> dict:
        return {
            "version": SCHEMA_VERSION,
            "removed": [[start, end] for start, end in self.removed],
            "duration_s": self.duration_s,
        }

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "ExportRanges":
        if not data:
            return cls()
        if int(data.get("version", SCHEMA_VERSION)) > SCHEMA_VERSION:
            raise ExportRangeError("Zadanie zapisano nowszą wersją programu (nieznany format wycięć).")
        return cls.from_removed(data.get("removed") or (), data.get("duration_s"))


# -- queue snapshot helpers --------------------------------------------------
QUEUE_KEY = "_export_ranges"
LEGACY_AMD_KEY = "_amd_cut_regions"


def snapshot_into_options(options: dict, cut_regions: Iterable[Sequence[float]], duration_s: Optional[float]) -> ExportRanges:
    """Freeze the current cuts into a queue job's options (deep, JSON-friendly)."""
    ranges = ExportRanges.from_removed(cut_regions, duration_s)
    options[QUEUE_KEY] = ranges.to_dict()
    # Older builds / tests read the AMD-only key; keep it as a mirror.
    options[LEGACY_AMD_KEY] = [(s, e) for s, e in ranges.removed]
    return ranges


def restore_from_options(options: dict) -> list[tuple[float, float]]:
    """Cuts frozen with a queue job, as controller-style tuples.

    Jobs without any snapshot (created before this contract) export the whole
    material, exactly as before.
    """
    data = options.get(QUEUE_KEY)
    if data:
        return [tuple(r) for r in ExportRanges.from_dict(data).removed]
    legacy = options.get(LEGACY_AMD_KEY)
    if legacy:
        return [tuple(r) for r in normalize_regions(legacy)]
    return []


# -- backend support ---------------------------------------------------------
def cut_support(encoder: str, *, intel_native_routed: bool = False) -> tuple[bool, str]:
    """Does ``encoder`` honour removed regions?  ``(ok, message)``.

    Never answers "ignore the cuts": either the backend applies them or the
    export has to be refused/re-routed *before* it starts.
    """
    enc = str(encoder or "").lower()
    if enc in ("amd", "amd_native", "nv", "nvidia", "cpu"):
        return True, ""
    if enc == "intel":
        # Native DLL decodes sequentially without a seek ABI; the exporter
        # re-routes cut exports to the FFmpeg QSV (hardware) pipeline.
        return True, ("Intel Native nie obsługuje wycięć — eksport z wycięciami "
                      "zostanie wykonany przez FFmpeg QSV (sprzętowo).")
    if enc == "generic":
        return True, ("Generic D3D11 wykona wycięcia sprzętowo, jeśli adapter i enkoder "
                      "przejdą weryfikację; w przeciwnym razie użyje CPU (x265) z podaniem przyczyny.")
    return False, f"Backend '{encoder}' nie obsługuje wycięć — eksport zablokowany."
