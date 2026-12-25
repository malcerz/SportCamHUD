"""P10.61F3B1: NVIDIA Native and a joined clip whose ending is hidden by its MP4 edit list.

The decoder reads a clip to the end of its data.  The hidden frames were exported, and the picture of every later clip
came that much behind its sound and HUD.
"""
import importlib.util
import struct
from pathlib import Path

import pytest

from src.ffmpeg.nvidia_cut_plan import decoder_index_map, plan_audio_segments, plan_native_export
from src.mp4_edit_list import hidden_tail_frames, video_edit_frames

FPS = 30000 / 1001
_spec = importlib.util.spec_from_file_location("av_check", Path(__file__).parents[1] / "tools" / "multiclip_av_check.py")
kit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kit)


def _film(path, stored, *edits):
    elst = kit._box(b"edts", kit._table(b"elst", len(edits), *(v for d, m in edits for v in (d, m, 0x10000)))) if edits else b""
    media = kit._box(b"mdia", kit._table(b"mdhd", 0, 0, 30000, stored * 1001), kit._box(b"hdlr", b"\0" * 8, b"vide", b"\0" * 13),
                     kit._box(b"minf", kit._box(b"stbl", kit._table(b"stts", 1, stored, 1001))))
    path.write_bytes(kit._box(b"ftyp", b"isom\0\0\0\0") + kit._box(b"moov", kit._table(b"mvhd", 0, 0, 1000, 9000), kit._box(b"trak", elst, media)))
    return path


@pytest.mark.parametrize("edits,lead,shown,tail", [
    ((), None, None, 0),                                     # no edit list
    (((2769, 0),), 0, 83, 0),                                # as recorded
    (((2369, 0),), 0, 71, 12),
    (((1668, 20020),), 20, 50, 13),
])
def test_frames_of_an_edit_list(tmp_path, edits, lead, shown, tail):
    film = _film(tmp_path / "film.mp4", 83, *edits)
    assert video_edit_frames(film) == (None if lead is None else (lead, shown))
    assert hidden_tail_frames(film) == tail


class _Clip:
    def __init__(self, path, start, count):
        self.path, self.global_start_frame, self.frame_count, self.duration_sec = path, start, count, count / FPS


@pytest.mark.parametrize("cut", [None, (100, 120)])
def test_plan_skips_hidden_starts_and_endings(cut):
    shown, leads, tails = [91, 71, 80, 77], [0, 0, 20, 0], [0, 12, 50, 0]
    clips, truth, at = [], [], 0
    for i, (n, h, t) in enumerate(zip(shown, leads, tails)):
        clips.append(_Clip(f"{i}.mp4", at, h + n + t))
        truth += range(at + h, at + h + n)
        at += h + n + t
    view = None if cut is None else [i for i in range(sum(shown)) if not cut[0] <= i < cut[1]]
    want = truth if view is None else [truth[i] for i in view]
    plan = plan_native_export(provider_frames=len(want), source_frames=at, index_map=decoder_index_map(view, shown, leads, tails))
    assert [s.src_start + i for s in plan.segments for i in range(s.count)] == want
    sound = plan_audio_segments(plan, clips, FPS, leads)
    assert sum(s.fill_to_s for s in sound) * FPS == pytest.approx(len(want))
    assert all(s.duration_s is not None for s in sound if s.path in ("1.mp4", "2.mp4"))       # ends before the hidden part
    assert next(s for s in sound if s.path == "2.mp4").start_s == pytest.approx(0)
