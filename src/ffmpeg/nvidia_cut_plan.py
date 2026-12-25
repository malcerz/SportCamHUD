"""Frame-index contract of a NVIDIA Native D3D11 export (with or without removed regions).

Two frame axes exist and must never be mixed:

* SOURCE frame ``s``  - index on the uncut project timeline (all clips concatenated).
  The DLL decodes by it (``sc_h_nvenc_start_export(start_frame=s, ...)``) and reads the
  telemetry row ``table[s]`` for the frame it has just decoded.
* OUTPUT frame ``o``  - index of the frame in the exported MP4 (the timeline left after
  the cuts).  The prepared HUD view (``prepare_export_view``) has exactly one record per
  output frame; its ``frame_index_map`` gives ``s = map[o]``.

The DLL has no cut ABI: one ``start_export`` renders one contiguous SOURCE range.  An export
with cuts is therefore a list of contiguous segments, each rendered by its own
``start_export`` into the same live-mux pipe.  The telemetry table handed to the DLL is
addressed by SOURCE frame and carries the OUTPUT record: ``table[map[o]] = view_state[o]``.
``view_state[o].frame_index == o`` selects the per-frame channels (``<key>#value``,
``compass#heading``, chart cursors), which are uploaded from the view in OUTPUT order.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
from typing import Any, Optional, Sequence

import numpy as np

from src.prepared_hud_frames import HUDFrameRangeMismatch


@dataclass(frozen=True)
class NativeSegment:
    """``count`` consecutive frames: OUTPUT ``out_start..`` == SOURCE ``src_start..``."""

    out_start: int
    src_start: int
    count: int


@dataclass(frozen=True)
class NativeExportPlan:
    segments: tuple[NativeSegment, ...]
    out_start: int          # first exported OUTPUT frame (== provider record index)
    export_frames: int      # frames written to the MP4
    provider_frames: int    # records of the prepared HUD model
    source_frames: int      # frames of the uncut source timeline
    cut: bool               # True when the provider is a cut view (frame_index_map)

    @property
    def table_rows(self) -> int:
        """Rows of the SOURCE-addressed telemetry table the DLL needs."""
        return max((seg.src_start + seg.count for seg in self.segments), default=0)

    def describe(self) -> str:
        segs = " ".join(f"[out {s.out_start}..{s.out_start + s.count - 1} <- src {s.src_start}..{s.src_start + s.count - 1}]"
                        for s in self.segments[:8])
        more = f" (+{len(self.segments) - 8} more)" if len(self.segments) > 8 else ""
        return (f"cut={int(self.cut)} source_frames={self.source_frames} provider_frames={self.provider_frames} "
                f"out_start={self.out_start} export_frames={self.export_frames} segments={len(self.segments)} {segs}{more}")


def provider_index_map(provider: Any) -> Optional[np.ndarray]:
    """OUTPUT->SOURCE frame map of a cut view, or None for an uncut provider."""
    path = getattr(provider, "frame_index_map", None)
    if not path:
        return None
    return np.asarray(np.load(path, mmap_mode="r"), dtype=np.int64)


def provider_source_frames(provider: Any) -> Optional[int]:
    """Frames of the uncut prepared model a cut view points into (None if unknown)."""
    source = getattr(getattr(provider, "cache", None), "source", None)
    frames = getattr(source, "frames", None)
    return int(frames) if frames else None


def decoder_index_map(index_map: Optional[Sequence[int]], clip_frames: Sequence[int],
                      hidden_leads: Sequence[int], hidden_tails: Optional[Sequence[int]] = None) -> np.ndarray:
    """OUTPUT -> decoder frame map for clips whose MP4 edit list hides frames at the start or at the end.

    The timeline counts presented frames; Media Foundation also delivers the hidden ones.
    """
    frames = np.asarray(clip_frames, dtype=np.int64)
    skipped = np.cumsum(hidden_leads)
    if hidden_tails is not None:                    # an ending moves only the clips behind it
        skipped = skipped + np.cumsum(hidden_tails) - np.asarray(hidden_tails)
    decoded = np.arange(int(frames.sum()), dtype=np.int64) + np.repeat(skipped, frames)
    return decoded if index_map is None else decoded[np.asarray(index_map, dtype=np.int64)]


def plan_native_export(*, provider_frames: int, source_frames: int, index_map: Optional[Sequence[int]] = None,
                       start_frame: int = 0, max_frames: Optional[int] = None) -> NativeExportPlan:
    """Resolve ``start_frame``/``max_frames`` to contiguous SOURCE segments.

    ``start_frame`` and ``max_frames`` are on the OUTPUT axis (what the user sees and what
    the MP4 contains).  Without cuts both axes are identical.
    Raises ``HUDFrameRangeMismatch`` naming the actual ranges when the prepared model,
    the frame map and the source timeline do not describe the same export.
    """
    provider_frames, source_frames, start = int(provider_frames), int(source_frames), int(start_frame)
    if provider_frames < 1 or source_frames < 1:
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: pusty zakres (model HUD: {provider_frames} klatek, źródło: {source_frames} klatek)")
    if start < 0:
        raise HUDFrameRangeMismatch(f"FRAME RANGE MISMATCH: start_frame={start} jest ujemny")
    limit = None if max_frames is None else int(max_frames)

    if index_map is None:
        count = source_frames - start if limit is None else min(limit, source_frames - start)
        if count <= 0:
            raise HUDFrameRangeMismatch(
                f"FRAME RANGE MISMATCH: start_frame={start} leży poza źródłem ({source_frames} klatek)")
        if start + count > provider_frames:
            raise HUDFrameRangeMismatch(
                f"FRAME RANGE MISMATCH: eksport wymaga klatek {start}..{start + count - 1} osi źródłowej "
                f"({source_frames} klatek), a model HUD ma {provider_frames} klatek i nie ma mapy klatek "
                f"(frame_index_map). Model HUD opisuje inną oś czasu niż dekodowane wideo "
                f"- np. widok po wycięciach podany jako model pełnego filmu.")
        return NativeExportPlan((NativeSegment(start, start, count),), start, count, provider_frames, source_frames, False)

    mapping = np.asarray(index_map, dtype=np.int64)
    if mapping.ndim != 1 or len(mapping) != provider_frames:
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: mapa klatek po wycięciach ma {mapping.size} pozycji, "
            f"a model HUD {provider_frames} klatek")
    lo, hi = int(mapping.min()), int(mapping.max())
    if lo < 0 or hi >= source_frames:
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: mapa klatek po wycięciach wskazuje klatki źródłowe {lo}..{hi}, "
            f"a źródło ma {source_frames} klatek (0..{source_frames - 1})")
    steps = np.diff(mapping)
    if len(steps) and int(steps.min()) < 0:
        at = int(np.argmin(steps))
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: mapa klatek po wycięciach cofa się w czasie "
            f"(klatka wynikowa {at} -> źródłowa {int(mapping[at])}, {at + 1} -> {int(mapping[at + 1])})")
    available = provider_frames - start
    if available <= 0:
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: start_frame={start} leży poza materiałem po wycięciach ({provider_frames} klatek)")
    count = available if limit is None else min(limit, available)
    if count <= 0:
        raise HUDFrameRangeMismatch(f"FRAME RANGE MISMATCH: max_frames={limit} nie zostawia żadnej klatki")
    window = mapping[start:start + count]
    breaks = np.flatnonzero(np.diff(window) != 1) + 1
    bounds = [0, *breaks.tolist(), count]
    segments = tuple(NativeSegment(start + a, int(window[a]), b - a) for a, b in zip(bounds[:-1], bounds[1:]))
    return NativeExportPlan(segments, start, count, provider_frames, source_frames, True)


def build_state_table(plan: NativeExportPlan, output_states: Any, state_type: Any) -> Any:
    """SOURCE-addressed telemetry table: ``table[src] = output_states[out - plan.out_start]``.

    ``output_states`` holds the provider records ``[plan.out_start, plan.out_start + export_frames)``.
    Rows of removed regions stay zero; the DLL never reads them (it only decodes the segments).
    """
    size = ctypes.sizeof(state_type)
    records = np.frombuffer(output_states, dtype=np.uint8)
    if records.size != plan.export_frames * size:
        raise HUDFrameRangeMismatch(
            f"FRAME RANGE MISMATCH: odczytano {records.size // size} stanów HUD, plan eksportu ma {plan.export_frames} klatek")
    records = records.reshape(plan.export_frames, size)
    table = np.zeros((plan.table_rows, size), dtype=np.uint8)
    for seg in plan.segments:
        first = seg.out_start - plan.out_start
        table[seg.src_start:seg.src_start + seg.count] = records[first:first + seg.count]
    return (state_type * plan.table_rows).from_buffer_copy(table.tobytes())


def plan_audio_segments(plan: NativeExportPlan, clips: Sequence[Any], fps: float,
                        hidden_leads: Optional[Sequence[int]] = None) -> list:
    """Source-local audio ranges of exactly the frames in ``plan`` (frame domain, like the video).

    ``clips`` are the SOURCE clip descriptors (``path``, ``global_start_frame``, ``frame_count``,
    ``duration_sec``) the DLL decodes. ``hidden_leads`` are frames the DLL decodes but the
    audio time axis does not contain (MP4 edit lists).

    ``fill_to_s`` is the length of the range's video: the sound of a clip rarely ends with its picture (GoPro:
    about 20 ms earlier), and joined end to end the difference added up from clip to clip.
    """
    from src.ffmpeg.live_mux_common import AudioSegment

    out: list = []
    for seg in plan.segments:
        seg_end = seg.src_start + seg.count
        for clip, hidden in zip(clips, hidden_leads or [0] * len(clips)):
            clip_start = int(clip.global_start_frame)
            clip_end = clip_start + int(clip.frame_count)
            first, last = max(seg.src_start, clip_start), min(seg_end, clip_end)
            if first >= last:
                continue
            local_start_s = (first - clip_start) / fps
            local_end_s = (last - clip_start) / fps
            reaches_end = last == clip_end and local_end_s >= float(clip.duration_sec) - 1e-6
            out.append(AudioSegment(path=str(clip.path), start_s=local_start_s - hidden / fps,
                                    duration_s=None if reaches_end else local_end_s - local_start_s,
                                    fill_to_s=(last - first) / fps))
    return out
