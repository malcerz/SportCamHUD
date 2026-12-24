"""Frames an MP4 edit list hides from playback.

A losslessly trimmed MP4 starts at the previous key frame and hides the frames
in front of the cut with an edit list.  ``nb_frames`` still counts them.  FFmpeg
and mpv (preview, CPU, Generic and Intel decoding, audio) skip them; the Media
Foundation source reader (AMD and NVIDIA decoding) delivers them.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Optional

import numpy as np

from src.ffmpeg.mp4_audio_feed import _find, _read


def _runs(data: bytes, dtype: str) -> np.ndarray:
    """Expand a (count, value) sample table to one value per sample."""
    count = struct.unpack_from(">I", data, 4)[0]
    table = np.frombuffer(data, dtype=[("n", ">u4"), ("v", dtype)], count=count, offset=8)
    return np.repeat(table["v"].astype(np.int64), table["n"].astype(np.int64))


def video_edit_frames(path: Path | str) -> Optional[tuple[int, int]]:
    """``(hidden leading frames, presented frames)`` of the first video track.

    ``None`` when the file has no single plain edit to apply (no edit list,
    several edits, unreadable tables); the container frame count then stands.
    """
    try:
        with open(path, "rb") as handle:
            moov = _find(handle, 0, os.path.getsize(path), [b"moov"])[0]
            movie = _read(handle, *_find(handle, *moov, [b"mvhd"])[0])
            for trak in _find(handle, *moov, [b"trak"]):
                handler = _find(handle, *trak, [b"mdia", b"hdlr"])
                if handler and _read(handle, *handler[0])[8:12] == b"vide":
                    break
            else:
                return None
            elst = _find(handle, *trak, [b"edts", b"elst"])
            if not elst:
                return None
            edits = _read(handle, *elst[0])
            if struct.unpack_from(">I", edits, 4)[0] != 1:
                return None
            duration, media_time = struct.unpack_from(">Qq" if edits[0] else ">Ii", edits, 8)
            if media_time < 0 or duration <= 0:
                return None
            media = _read(handle, *_find(handle, *trak, [b"mdia", b"mdhd"])[0])
            table = [b"mdia", b"minf", b"stbl"]
            deltas = _runs(_read(handle, *_find(handle, *trak, [*table, b"stts"])[0]), ">u4")
            offsets = _find(handle, *trak, [*table, b"ctts"])
            times = np.cumsum(deltas) - deltas
            if offsets:
                times = times + _runs(_read(handle, *offsets[0]), ">i4")
        movie_scale = struct.unpack_from(">I", movie, 20 if movie[0] else 12)[0]
        media_scale = struct.unpack_from(">I", media, 20 if media[0] else 12)[0]
        end = media_time + round(duration * media_scale / movie_scale)
        hidden = int(np.count_nonzero(times < media_time))
        return hidden, int(np.count_nonzero(times < end)) - hidden
    except (OSError, IndexError, ValueError, struct.error, ZeroDivisionError):
        return None
