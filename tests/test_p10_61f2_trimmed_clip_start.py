"""P10.61F2: the HUD of a losslessly trimmed MP4 belongs to the picture on screen."""
import struct
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src import multifile
from src.mp4_edit_list import telemetry_lead_s

FPS = 30000 / 1001
FRAME = 1001


# ── Sample tables written by hand (no recording needed) ──────────────────────

def _box(kind, *parts):
    data = b"".join(parts)
    return struct.pack(">I4s", 8 + len(data), kind) + data


def _full(kind, *values):
    return _box(kind, b"\0\0\0\0", *(struct.pack(">I", v & 0xFFFFFFFF) for v in values))


def _trak(handler, fmt, scale, count, delta, edits=(), offset=None):
    stbl = [_box(b"stsd", b"\0\0\0\0", struct.pack(">I", 1), _box(fmt, b"\0" * 8)), _full(b"stts", 1, count, delta)]
    if offset is not None:
        stbl.append(_full(b"ctts", 1, count, offset))
    media = _box(b"mdia", _full(b"mdhd", 0, 0, scale, count * delta), _box(b"hdlr", b"\0" * 8, handler, b"\0" * 13),
                 _box(b"minf", _box(b"stbl", *stbl)))
    parts = [_full(b"elst", len(edits), *(v for d, m in edits for v in (d, m, 0x10000)))] if edits else []
    return _box(b"trak", *([_box(b"edts", *parts)] if parts else []), media)


def _mp4(path, *traks):
    path.write_bytes(_box(b"ftyp", b"isom\0\0\0\0") + _box(b"moov", _full(b"mvhd", 0, 0, 1000, 10_000), *traks))
    return path


def _video(edits=(), offset=None):
    return _trak(b"vide", b"hvc1", 30000, 141, FRAME, edits, offset)


@pytest.mark.parametrize("video,telemetry,frames", [
    (_video([(4705, 0)]), _trak(b"meta", b"gpmd", 1000, 5, 1001), 0),                       # as recorded
    (_video([(3720, 29530)]), _trak(b"meta", b"gpmd", 1000, 5, 1001, [(4021, 984)]), 30),    # GOP of 30 hidden
    (_video([(4688, 500)]), _trak(b"meta", b"gpmd", 1000, 5, 1001, [(4988, 17)]), 1),        # one frame hidden
    (_video([(3720, 29530)]), _trak(b"meta", b"djmd", 30000, 141, FRAME, [(3720, 29530)]), 30),   # DJI, per frame
    (_video([(4705, 2002)], 2002), _trak(b"meta", b"gpmd", 1000, 5, 1001), 0),               # B-frame delay only
    (_video([(4705, 0)]), _trak(b"meta", b"gpmd", 1000, 4, 1001, [(1001, -1), (4004, 0)]), -30),  # telemetry starts later
    (_video([(3720, 29530)]), b"", 0),                                                        # no telemetry track
])
def test_telemetry_lead_is_the_time_to_the_first_frame_on_screen(tmp_path, video, telemetry, frames):
    clip = _mp4(tmp_path / "clip.mp4", video, telemetry)
    assert telemetry_lead_s(clip) * FPS == pytest.approx(frames, abs=0.02)
    if frames == 0:
        assert telemetry_lead_s(clip) == 0.0


def test_unreadable_files_have_no_lead(tmp_path):
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"\0\0\0\x10ftypisom\0\0\0\0")
    assert telemetry_lead_s(broken) == telemetry_lead_s(tmp_path / "missing.mp4") == 0.0


def test_clip_start_is_the_time_of_its_first_frame_with_and_without_cache(tmp_path, monkeypatch):
    anchor = datetime(2026, 6, 1, 10, 0, 0)
    calls = []

    def from_gpmf(path, *_args, **_kwargs):
        calls.append(Path(path).name)
        return multifile.ClipTimestampResolution(anchor, None, multifile.TIMESTAMP_SOURCE_GPMF_GPS9, True, "test",
                                                 multifile.TIMESTAMP_QUALITY_EXACT)
    monkeypatch.setattr(multifile, "_resolve_from_gpmf", from_gpmf)
    gpmd = _trak(b"meta", b"gpmd", 1000, 5, 1001, [(4021, 984)])
    trimmed = _mp4(tmp_path / "trimmed.mp4", _video([(3720, 29530)]), gpmd)
    plain = _mp4(tmp_path / "plain.mp4", _video([(4705, 0)]), _trak(b"meta", b"gpmd", 1000, 5, 1001))
    for _ in range(2):                                              # memory cache
        assert multifile.resolve_clip_timestamp(plain, duration_s=4.7).absolute_start_dt == anchor
        start = multifile.resolve_clip_timestamp(trimmed, duration_s=3.7).absolute_start_dt
        assert (start - anchor).total_seconds() * FPS == pytest.approx(30, abs=0.02)
    multifile.clear_time_resolution_cache()                         # disk cache
    assert multifile.resolve_clip_timestamp(trimmed, duration_s=3.7).absolute_start_dt == start
    assert calls == ["plain.mp4", "trimmed.mp4"]


def test_processed_cache_of_a_trimmed_file_is_not_an_anchor(tmp_path, monkeypatch):
    """That cache holds the first frame's time already: using it would add the lead twice."""
    anchor = datetime(2026, 6, 1, 10, 0, 0)
    from src import telemetry_processed_cache
    monkeypatch.setattr(telemetry_processed_cache, "read_processed_cache",
                        lambda _p: {"start_dt_utc": anchor + timedelta(seconds=1.001)})
    monkeypatch.setattr(multifile, "_resolve_from_gpmf", lambda *_a, **_k: multifile.ClipTimestampResolution(
        anchor, None, multifile.TIMESTAMP_SOURCE_GPMF_GPS9, True, "test", multifile.TIMESTAMP_QUALITY_EXACT))
    clip = _mp4(tmp_path / "again.mp4", _video([(3720, 29530)]), _trak(b"meta", b"gpmd", 1000, 5, 1001, [(4021, 984)]))
    start = multifile.resolve_clip_timestamp(clip, duration_s=3.7).absolute_start_dt
    assert (start - anchor).total_seconds() == pytest.approx(1.001, abs=0.001)
