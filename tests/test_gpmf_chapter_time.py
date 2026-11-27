"""P10.51: clip time anchor of GoPro chapter files (session-relative STMP).

Synthetic GPMF parses cover the rule; the real-file tests (skipped when the
footage is absent) pin the native and Python parsers to the same UTC anchor.
"""
from __future__ import annotations

import importlib
import json
import struct
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.multifile import (
    GPMF_ANCHOR_RULE,
    TIMESTAMP_QUALITY_ESTIMATED,
    TIMESTAMP_QUALITY_EXACT,
    TIMESTAMP_SOURCE_GPMF_GPS9,
    TIMESTAMP_SOURCE_GPMF_GPSU,
    _first_absolute_time_from_parsed,
    _parse_gpsu_datetime,
    _stmp_time_base,
)

ROOT = Path(__file__).resolve().parents[1]
GPS_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)
_SCAL = (10000000, 10000000, 1000, 1000, 100, 1, 1000, 100, 1)


def _gps9(samples):
    out = b""
    for dt, lat, lon in samples:
        diff = dt.replace(tzinfo=timezone.utc) - GPS_EPOCH
        out += struct.pack(">iiiiiiiHH", int(lat * 1e7), int(lon * 1e7), 10000, 5000, 500,
                           diff.days, int(round((diff.seconds + diff.microseconds / 1e6) * 1000)), 200, 3)
    return out


def _payload(stmps, gps=None, gps_stmp=None):
    """One GPMF payload (DEVC): sensor STMPs, then an optional GPS9 stream."""
    out = [("DVID", 1)]
    for s in stmps:
        out += [("STMP", s), ("STNM", "Accelerometer"), ("ACCL", b"")]
    if gps is not None:
        out += [("STMP", gps_stmp), ("STNM", "GPS"), ("TYPE", b"lllllllSS"), ("SCAL", _SCAL), ("GPS9", _gps9(gps))]
    return out


def _near(a, b, us=2):
    return a is not None and abs((a - b).total_seconds()) <= us * 1e-6


NO_FIX = [(datetime(2026, 1, 1), 0.0, 0.0)] * 10


class TestStmpTimeBase:
    def test_first_chapter_is_file_local(self):
        assert _stmp_time_base(_payload([87838, 85527]) + _payload([1087000])) == (0.0, True)

    def test_chapter_offset_is_min_stmp_of_payload0(self):
        off, rt = _stmp_time_base(_payload([1793868257, 1793837184]) + _payload([1794871000]))
        assert off == pytest.approx(1793.837184) and rt is True

    def test_timelapse_is_not_realtime(self):
        assert _stmp_time_base(_payload([1, 57623964]) + _payload([57623965 + 57_000_000]))[1] is False

    def test_single_payload(self):
        assert _stmp_time_base(_payload([5_000_000])) == (5.0, True)


class TestChapterAnchor:
    def test_second_chapter_uses_its_own_start(self):
        # GX020414 numbers: payload-0 GPS9 STMP 1793.868800 s, session offset 1793.837184 s
        fix = datetime(2026, 11, 1, 13, 21, 31, 499000)
        parsed = (_payload([1793868257, 1793837184], [(fix, 54.35, 18.6)], 1793868800)
                  + _payload([1794871000]))
        res = _first_absolute_time_from_parsed(parsed, duration_s=835.5)
        assert res.timestamp_source == TIMESTAMP_SOURCE_GPMF_GPS9
        assert res.timestamp_quality == TIMESTAMP_QUALITY_EXACT
        assert _near(res.absolute_start_dt, datetime(2026, 11, 1, 13, 21, 31, 467384))
        assert GPMF_ANCHOR_RULE in res.timestamp_detail

    def test_delayed_first_fix_is_not_the_first_frame(self):
        # GX010413: no position until payload 79, sample 7 (STMP 79.137952 s)
        fix = datetime(2026, 11, 1, 11, 57, 45, 100000)
        parsed = _payload([87838], NO_FIX, 206805) + _payload([1104000], NO_FIX, 1104607)
        parsed += _payload([79100000], [*NO_FIX[:7], (fix, 54.4, 18.6)], 79137952)
        res = _first_absolute_time_from_parsed(parsed, duration_s=1921.9)
        assert _near(res.absolute_start_dt, fix - timedelta(seconds=79.837952))
        assert res.absolute_start_dt != fix

    def test_delayed_fix_in_a_second_chapter(self):
        fix = datetime(2026, 11, 1, 13, 22, 1)
        parsed = _payload([1793837184], NO_FIX, 1793868800) + _payload([1794871000], NO_FIX, 1794871680)
        parsed += _payload([1823837184], [(fix, 54.3, 18.6)], 1823868800)
        res = _first_absolute_time_from_parsed(parsed, duration_s=835.5)
        assert _near(res.absolute_start_dt, fix - timedelta(seconds=30.031616))

    def test_timelapse_takes_gps_time_as_start(self):
        fix = datetime(2021, 8, 26, 20, 11, 37)
        parsed = _payload([1], [(fix, 54.3, 18.6)], 57623964) + _payload([57623965 + 57_000_000])
        res = _first_absolute_time_from_parsed(parsed, duration_s=16.3)
        assert res.absolute_start_dt == fix and res.timestamp_quality == TIMESTAMP_QUALITY_ESTIMATED


class TestGpsu:
    def test_gpsu_string_format(self):
        assert _parse_gpsu_datetime("210811143506.394") == datetime(2021, 8, 11, 14, 35, 6, 394000, tzinfo=timezone.utc)
        assert _parse_gpsu_datetime(b"260101000059.999") == datetime(2026, 1, 1, 0, 0, 59, 999000, tzinfo=timezone.utc)
        assert _parse_gpsu_datetime("garbage") is None

    def test_gpsu_chapter_uses_stmp_position(self):
        # GX020387 (HERO8): session offset 708.723021 s, GPS5 STRM STMP 708.780672 s
        parsed = [("DVID", 1), ("STMP", 708723021), ("ACCL", b""),
                  ("STMP", 708780672), ("GPSF", 3), ("GPSU", "210811143506.394"), ("GPS5", b""),
                  ("DVID", 1), ("STMP", 709750000), ("ACCL", b"")]
        res = _first_absolute_time_from_parsed(parsed, duration_s=29.0)
        assert res.timestamp_source == TIMESTAMP_SOURCE_GPMF_GPSU
        assert _near(res.absolute_start_dt, datetime(2021, 8, 11, 14, 35, 6, 336349))

    def test_gpsu_outside_gps5_stream_is_ignored(self):
        res = _first_absolute_time_from_parsed([("DVID", 1), ("STMP", 1), ("GPSU", "210811143506.394"),
                                                ("STMP", 2), ("ACCL", b"")])
        assert res.absolute_start_dt is None


# ── Real footage: native and Python parsers give the same UTC anchor ─────────

REAL = {  # path: (expected UTC anchor, duration of the previous chapter or None)
    "K:/GoPro/_Test/GX010413.mp4": "2026-11-01 11:56:25.262",
    "K:/GoPro/_Test/GX010414.mp4": "2026-11-01 12:51:37.703",
    "K:/GoPro/_Test/GX020414.mp4": "2026-11-01 13:21:31.467",
    "Video/GX020079.mp4": "2026-08-05 04:55:50.739",
    "K:/GoPro/GX020387.MP4": "2021-08-11 14:35:06.336",
    "K:/GoPro/GH010442.MP4": "2021-08-26 20:11:37.935",
}
_FF = ROOT / "runtime" / "common" / "ffmpeg"


def _path(p: str) -> Path:
    return Path(p) if Path(p).is_absolute() else ROOT / p


def _fmt(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _duration(path: Path) -> float:
    out = subprocess.run([str(_FF / "ffprobe.exe"), "-v", "error", "-show_entries", "format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, timeout=60).stdout
    return float(json.loads(out)["format"]["duration"])


def _native():
    sys.path.insert(0, str(ROOT / "runtime" / "common" / "telemetry" / "gpmf"))
    try:
        return importlib.import_module("telem_gpmf_native")
    except ImportError:
        return None


@pytest.mark.parametrize("video", list(REAL))
def test_real_python_parser_anchor(video):
    path = _path(video)
    if not path.is_file() or not (_FF / "ffmpeg.exe").is_file():
        pytest.skip("footage or bundled FFmpeg not available")
    from src.telemetry_gpmf_new import extract_gpmf, parse_gpmf
    parsed = parse_gpmf(extract_gpmf(path, str(_FF / "ffmpeg.exe"), str(_FF / "ffprobe.exe")))
    res = _first_absolute_time_from_parsed(parsed, duration_s=_duration(path))
    ts = res.absolute_start_dt.replace(tzinfo=timezone.utc).timestamp()
    assert _fmt(ts) == REAL[video]


@pytest.mark.parametrize("video", list(REAL))
def test_real_native_parser_anchor(video):
    path = _path(video)
    mod = _native()
    if not path.is_file() or mod is None:
        pytest.skip("footage or native GPMF module (CPython 3.14) not available")
    light = mod.extract_gpmf_dict(str(path), True)
    full = mod.extract_gpmf_dict(str(path), False)
    if not light.get("anchor_method"):
        pytest.fail("runtime GPMF module predates the P10.51 chapter anchor")
    assert _fmt(light["start_dt_utc"]) == _fmt(full["start_dt_utc"]) == REAL[video]


def test_real_chapters_are_contiguous():
    first, second = _path("K:/GoPro/_Test/GX010414.mp4"), _path("K:/GoPro/_Test/GX020414.mp4")
    if not (first.is_file() and second.is_file()):
        pytest.skip("footage not available")
    end_first = datetime.strptime(REAL[str(first).replace("\\", "/")], "%Y-%m-%d %H:%M:%S.%f") + timedelta(
        seconds=_duration(first))
    start_second = datetime.strptime(REAL["K:/GoPro/_Test/GX020414.mp4"], "%Y-%m-%d %H:%M:%S.%f")
    assert abs((start_second - end_first).total_seconds()) < 0.2


def test_activity_covering_a_mid_ride_chapter_is_offered_not_discarded():
    # GX020414 alone: 13:21:31 - 13:35:27 UTC inside a FIT 11:56:20 - 13:45:51
    from src.integrations.activity_matcher import SELECTION_THRESHOLD, rank_and_evaluate_candidates
    from src.integrations.activity_provider import ActivityCandidate
    utc = timezone.utc
    fit = ActivityCandidate(activity_id="x", provider="local", name="ride.fit", sport_type="FIT",
                            start_dt=datetime(2026, 11, 1, 11, 56, 20, tzinfo=utc),
                            end_dt=datetime(2026, 11, 1, 13, 45, 51, tzinfo=utc), duration_s=6571.0)
    decision, ranked = rank_and_evaluate_candidates(
        [fit], datetime(2026, 11, 1, 13, 21, 31, tzinfo=utc), datetime(2026, 11, 1, 13, 35, 27, tzinfo=utc))
    assert decision == "NEEDS_SELECTION" and ranked[0][1] >= SELECTION_THRESHOLD
    # a partial overlap keeps the old scoring (no floor)
    decision, _ = rank_and_evaluate_candidates(
        [fit], datetime(2026, 11, 1, 13, 40, 0, tzinfo=utc), datetime(2026, 11, 1, 14, 40, 0, tzinfo=utc))
    assert decision == "NO_MATCH"
