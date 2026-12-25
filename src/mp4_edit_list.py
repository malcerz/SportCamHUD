"""Frames an MP4 edit list hides from playback.

A losslessly trimmed MP4 starts at the previous key frame and hides the frames
in front of the cut with an edit list.  ``nb_frames`` still counts them.  FFmpeg
and mpv (preview, CPU, Generic and Intel decoding, audio) skip them; the Media
Foundation source reader (AMD and NVIDIA decoding) delivers them.

The camera telemetry track is trimmed the same way: its first sample belongs to
the first stored frame (or the start of its metadata block), not to the first
frame on screen.  ``telemetry_lead_s`` is the time between the two.
"""
from __future__ import annotations

import os
import struct
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Optional

import numpy as np

from src.ffmpeg.mp4_audio_feed import _find, _read

_TELEMETRY_FORMATS = (b"gpmd", b"djmd")


def _runs(data: bytes, dtype: str) -> np.ndarray:
    """Expand a (count, value) sample table to one value per sample."""
    count = struct.unpack_from(">I", data, 4)[0]
    table = np.frombuffer(data, dtype=[("n", ">u4"), ("v", dtype)], count=count, offset=8)
    return np.repeat(table["v"].astype(np.int64), table["n"].astype(np.int64))


def _timescale(header: bytes) -> int:
    """Timescale of an ``mvhd`` or ``mdhd`` box."""
    return struct.unpack_from(">I", header, 20 if header[0] else 12)[0]


def _edits(handle: BinaryIO, trak: tuple[int, int]) -> list[tuple[int, int]]:
    """``(duration, media_time)`` of every edit of a track; media_time -1 is an empty edit."""
    elst = _find(handle, *trak, [b"edts", b"elst"])
    if not elst:
        return []
    data = _read(handle, *elst[0])
    entry, size = (">Qq", 20) if data[0] else (">Ii", 12)
    return [struct.unpack_from(entry, data, 8 + size * i) for i in range(struct.unpack_from(">I", data, 4)[0])]


def _video_track(handle: BinaryIO, moov: tuple[int, int]) -> Optional[tuple[int, int]]:
    for trak in _find(handle, *moov, [b"trak"]):
        handler = _find(handle, *trak, [b"mdia", b"hdlr"])
        if handler and _read(handle, *handler[0])[8:12] == b"vide":
            return trak
    return None


def _composition_times(handle: BinaryIO, trak: tuple[int, int]) -> np.ndarray:
    table = [b"mdia", b"minf", b"stbl"]
    deltas = _runs(_read(handle, *_find(handle, *trak, [*table, b"stts"])[0]), ">u4")
    times = np.cumsum(deltas) - deltas
    offsets = _find(handle, *trak, [*table, b"ctts"])
    return times + _runs(_read(handle, *offsets[0]), ">i4") if offsets else times


def video_edit_frames(path: Path | str) -> Optional[tuple[int, int]]:
    """``(hidden leading frames, presented frames)`` of the first video track.

    ``None`` when the file has no single plain edit to apply (no edit list,
    several edits, unreadable tables); the container frame count then stands.
    """
    try:
        with open(path, "rb") as handle:
            moov = _find(handle, 0, os.path.getsize(path), [b"moov"])[0]
            movie_scale = _timescale(_read(handle, *_find(handle, *moov, [b"mvhd"])[0]))
            trak = _video_track(handle, moov)
            edits = _edits(handle, trak) if trak else []
            if len(edits) != 1:
                return None
            duration, media_time = edits[0]
            if media_time < 0 or duration <= 0:
                return None
            media_scale = _timescale(_read(handle, *_find(handle, *trak, [b"mdia", b"mdhd"])[0]))
            times = _composition_times(handle, trak)
        end = media_time + round(duration * media_scale / movie_scale)
        hidden = int(np.count_nonzero(times < media_time))
        return hidden, int(np.count_nonzero(times < end)) - hidden
    except (OSError, IndexError, ValueError, struct.error, ZeroDivisionError):
        return None


def hides_lead_frames(path: Path | str) -> bool:
    """True for a file trimmed without re-encoding inside a group of pictures."""
    return (video_edit_frames(path) or (0, 0))[0] > 0


def exact_audio_seek_args(path: Path | str) -> list[str]:
    """FFmpeg options for such a file when it is opened with ``-ss``, placed before ``-i``.

    After a seek FFmpeg skips the hidden lead of the sound once more: a kept range after a cut began with sound from
    up to that much later and ended in silence.  Without the skip the time stamps alone select the range (P10.61F3B)."""
    return ["-flags2:a", "+skip_manual"] if hides_lead_frames(path) else []


@lru_cache(maxsize=256)
def _telemetry_lead(path: str, _size: int, _mtime_ns: int) -> float:
    with open(path, "rb") as handle:
        moov = _find(handle, 0, os.path.getsize(path), [b"moov"])[0]
        movie_scale = _timescale(_read(handle, *_find(handle, *moov, [b"mvhd"])[0]))
        for trak in _find(handle, *moov, [b"trak"]):
            formats = _find(handle, *trak, [b"mdia", b"minf", b"stbl", b"stsd"])
            if formats and _read(handle, *formats[0])[12:16] in _TELEMETRY_FORMATS:
                break
        else:
            return 0.0
        edits = _edits(handle, trak)
        delay = 0
        while edits and edits[0][1] == -1:                   # empty edit: the track starts later
            delay += edits.pop(0)[0]
        if len(edits) > 1:
            return 0.0
        scale = _timescale(_read(handle, *_find(handle, *trak, [b"mdia", b"mdhd"])[0]))
        lead = (edits[0][1] / scale if edits else 0.0) - delay / movie_scale
        # The first frame on screen may start up to one frame after the edit point.
        video = _video_track(handle, moov)
        edits = _edits(handle, video) if video else []
        if len(edits) == 1 and edits[0][1] > 0:
            times = _composition_times(handle, video)
            shown = times[times >= edits[0][1]]
            if len(shown):
                scale = _timescale(_read(handle, *_find(handle, *video, [b"mdia", b"mdhd"])[0]))
                lead += (int(shown.min()) - edits[0][1]) / scale
    return lead if abs(lead) >= 0.001 else 0.0


def telemetry_lead_s(path: Path | str) -> float:
    """Seconds from the start of the camera telemetry track to the first frame on screen.

    0.0 for a recording as the camera wrote it, a file without a GoPro/DJI
    telemetry track, or one whose tables cannot be read.
    """
    try:
        stat = os.stat(path)
        return _telemetry_lead(str(path), stat.st_size, stat.st_mtime_ns)
    except (OSError, IndexError, ValueError, struct.error, ZeroDivisionError):
        return 0.0
