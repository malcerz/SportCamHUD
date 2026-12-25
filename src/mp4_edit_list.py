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


def _edit_frames(path: Path | str) -> Optional[tuple[int, int, int]]:
    """``(hidden leading frames, presented frames, hidden frames behind them)`` of the first video track.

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
        hidden, ended = int(np.count_nonzero(times < media_time)), int(np.count_nonzero(times < end))
        return hidden, ended - hidden, len(times) - ended
    except (OSError, IndexError, ValueError, struct.error, ZeroDivisionError):
        return None


def video_edit_frames(path: Path | str) -> Optional[tuple[int, int]]:
    """``(hidden leading frames, presented frames)`` of the first video track, None as in ``_edit_frames``."""
    frames = _edit_frames(path)
    return frames[:2] if frames else None


def hidden_tail_frames(path: Path | str) -> int:
    """Frames stored behind the last one on screen (an ending trimmed without re-encoding)."""
    return (_edit_frames(path) or (0, 0, 0))[2]


def hides_lead_frames(path: Path | str) -> bool:
    """True for a file trimmed without re-encoding inside a group of pictures."""
    return (video_edit_frames(path) or (0, 0))[0] > 0


def exact_audio_seek_args(path: Path | str) -> list[str]:
    """FFmpeg options for such a file when it is opened with ``-ss``, placed before ``-i``.

    After a seek FFmpeg skips the hidden lead of the sound once more: a kept range after a cut began with sound from
    up to that much later and ended in silence.  Without the skip the time stamps alone select the range (P10.61F3B)."""
    return ["-flags2:a", "+skip_manual"] if hides_lead_frames(path) else []


def _skipped_start_s(handle: BinaryIO, trak: tuple[int, int]) -> float:
    """Recording time of the first GPMF sample when the anchor rule takes that sample for the start of a recording.

    The rule (src/multifile.py, the same in the native parser) reads a first STMP below CHAPTER_STMP_MIN_S as a
    recording that starts at zero.  Cameras write 0 to 0.11 s there; one second or more is the second sample of a
    recording whose first one was trimmed off, and the HUD ran that much behind the picture (P10.61F3B1)."""
    from src.multifile import CHAPTER_STMP_MIN_S, REALTIME_STMP_MIN_S, _stmp_time_base, _to_number
    from src.telemetry_gpmf_new import parse_gpmf
    table = [b"mdia", b"minf", b"stbl"]
    sizes = _read(handle, *_find(handle, *trak, [*table, b"stsz"])[0])
    fixed, count = struct.unpack_from(">II", sizes, 4)
    small = _find(handle, *trak, [*table, b"stco"])
    chunks = _read(handle, *(small or _find(handle, *trak, [*table, b"co64"]))[0])
    # GoPro stores one sample per chunk; two samples tell real time from TimeWarp.
    parsed = []
    for i in range(min(2, count, struct.unpack_from(">I", chunks, 4)[0])):
        handle.seek(struct.unpack_from(">I" if small else ">Q", chunks, 8 + (4 if small else 8) * i)[0])
        parsed.append(parse_gpmf(handle.read(fixed or struct.unpack_from(">I", sizes, 12 + 4 * i)[0])))
    stamps = [_to_number(value) for key, value in (parsed[0] if parsed else []) if key == "STMP"]
    first_s = min((v for v in stamps if v is not None), default=0.0) / 1e6
    realtime = _stmp_time_base([item for sample in parsed for item in sample])[1]
    return first_s if realtime and REALTIME_STMP_MIN_S <= first_s < CHAPTER_STMP_MIN_S else 0.0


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
        if _read(handle, *formats[0])[12:16] == b"gpmd":
            try:
                lead += _skipped_start_s(handle, trak)
            except (OSError, IndexError, ValueError, TypeError, struct.error):
                pass                                        # unreadable sample: the tables alone decide
    return lead if abs(lead) >= 0.001 else 0.0


def telemetry_lead_s(path: Path | str) -> float:
    """Seconds from the anchor of the camera telemetry (its first sample) to the first frame on screen.

    0.0 for a recording as the camera wrote it, a file without a GoPro/DJI
    telemetry track, or one whose tables cannot be read.
    """
    try:
        stat = os.stat(path)
        return _telemetry_lead(str(path), stat.st_size, stat.st_mtime_ns)
    except (OSError, IndexError, ValueError, struct.error, ZeroDivisionError):
        return 0.0
