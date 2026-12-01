"""P10.54H regression tests:

1. Independent MP4 camera model, firmware, recording date, and light GPMF telemetry
   in mp4_inspector / LoadTab (never blocked when native GPMF parser fails, never
   falls back to file mtime, preserves DST-aware local timezone, GoPro/MISSION 1 PRO/DJI).
2. Independent per-field FIT chart activity bounds, trailing sensor dropouts,
   video span awareness, 0 RPM preservation, and pause-cache roundtrip parity.
"""

from __future__ import annotations

import json
import os
import struct
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.gui.qt.mp4_inspector import format_file_info_text, inspect_mp4
from src.indicators.chart_builder import (
    ChartHistory,
    build_chart_data,
    compute_fit_activity_range,
)
from src.render_telemetry_cache import RenderTelemetryStatic
from src.telemetry_active_time import ActiveTimeMapper
from tests.test_p10_53h_camera_identity import box, devc, full_box, klv, make_mp4, text


def _probe_json(
    path: Path,
    *,
    firmware: str = "",
    creation_time: str = "",
    gpmf: bool = True,
    encoder: str = "",
) -> dict:
    tags = {}
    if firmware:
        tags["firmware"] = firmware
    if creation_time:
        tags["creation_time"] = creation_time
    if encoder:
        tags["encoder"] = encoder
    streams = [
        {
            "index": 0,
            "codec_type": "video",
            "codec_name": "hevc",
            "width": 3840,
            "height": 2160,
            "avg_frame_rate": "30000/1001",
        }
    ]
    if gpmf:
        streams.append(
            {
                "index": 3,
                "codec_type": "data",
                "codec_name": "gpmd",
                "codec_tag_string": "gpmd",
                "tags": {"handler_name": "GoPro MET"},
            }
        )
    return {
        "format": {"duration": "60.0", "size": str(path.stat().st_size if path.exists() else 1000), "tags": tags},
        "streams": streams,
    }


def _make_mp4_with_gps9(
    path: Path,
    *,
    minf: str,
    dvnm: str,
    fmwr: str,
    gps_utc: datetime,
    stmp_us: int = 500_000,
) -> Path:
    """Create a synthetic MP4 with MINF/DVNM/FMWR and a first gpmd GPS9 sample."""
    epoch_2000 = datetime(2000, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    delta = gps_utc.astimezone(timezone.utc) - epoch_2000
    days = delta.days
    secs_scaled = int(round((delta.seconds + delta.microseconds / 1e6) * 1000.0))
    # GPS9 struct: >lllllllHH = 32 bytes (lat*1e7, lon*1e7, alt, 2D, 3D, days, secs*1000, dop*100, fix)
    gps9_rec = struct.pack(">lllllllHH", 543_634_063, 186_296_479, 0, 0, 0, days, secs_scaled, 9999, 0)

    udta_children = box(b"FIRM", fmwr.encode()) + box(
        b"GPMF",
        devc(klv("DVID", "L", struct.pack(">I", 1)), text("DVNM", "Global Settings"), text("FMWR", fmwr), text("MINF", minf)),
    )
    sample = devc(
        klv("DVID", "L", struct.pack(">I", 1)),
        text("DVNM", dvnm),
        klv(
            "STRM",
            "\x00",
            klv("STMP", "J", struct.pack(">Q", stmp_us))
            + text("TYPE", "lllllllSS")
            + klv("SCAL", "l", struct.pack(">9i", 10_000_000, 10_000_000, 10, 1000, 100, 1, 1000, 100, 1), size=4)
            + klv("GPS9", "?", gps9_rec, size=32),
        ),
    )
    ftyp = box(b"ftyp", b"mp41\x00\x00\x00\x00mp41")
    mdat = box(b"mdat", sample)
    sample_offset = len(ftyp) + 8
    stsd = full_box(b"stsd", struct.pack(">I", 1) + box(b"gpmd", b"\x00" * 8))
    stsz = full_box(b"stsz", struct.pack(">III", 0, 1, len(sample)))
    stco = full_box(b"stco", struct.pack(">II", 1, sample_offset))
    stbl = box(b"stbl", stsd + box(b"stts", b"\x00" * 8) + stsz + stco)
    vid_stsd = full_box(b"stsd", struct.pack(">I", 1) + box(b"hvc1", b"\x00" * 8))
    moov = box(
        b"moov",
        box(b"mvhd", b"\x00" * 100)
        + box(b"trak", box(b"mdia", box(b"minf", box(b"stbl", vid_stsd))))
        + box(b"trak", box(b"mdia", box(b"minf", stbl)))
        + box(b"udta", udta_children),
    )
    path.write_bytes(ftyp + mdat + moov)
    return path


# ── Part 1: Independent MP4 metadata reading ──────────────────────────────


def test_camera_and_date_succeed_when_native_gpmf_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("SPORTCAMHUD_TIMEZONE", "Europe/Warsaw")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    mp4 = _make_mp4_with_gps9(
        tmp_path / "GX010477.MP4",
        minf="MISSION 1",
        dvnm="MISSION 1",
        fmwr="H26.02.04.10.00",
        gps_utc=datetime(2026, 11, 30, 14, 3, 20, 500_000, tzinfo=timezone.utc),
        stmp_us=630_463,
    )
    probe = _probe_json(mp4, firmware="H26.02.04.10.00", creation_time="2026-11-30T14:03:23Z")

    for light_side_effect in (None, RuntimeError("native parser disabled")):
        with patch("src.gui.qt.mp4_inspector.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(probe), stderr="")), \
             patch("src.telemetry_native_gpmf.get_gpmf_light_metadata",
                   side_effect=light_side_effect if isinstance(light_side_effect, Exception) else None,
                   return_value=None if light_side_effect is None else None):
            info = inspect_mp4(mp4, ffprobe_exe="ffprobe")

        meta = info["gpmf_meta"]
        assert info["gpmf"] is True
        assert meta["camera"] == "GoPro MISSION 1"
        assert meta["firmware"] == "H26.02.04.10.00"
        assert meta["camera_source"] == "GPMF MINF, firmware H26.02.04.10.00"
        assert meta["date"] == "2026-11-30 15:03:19"
        assert meta["timezone"] == "UTC+1"
        assert meta["date_source"] == "GPMF (GPS)"


def test_dst_and_creation_time_fallback_without_gps_or_mtime(tmp_path, monkeypatch):
    monkeypatch.setenv("SPORTCAMHUD_TIMEZONE", "Europe/Warsaw")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    mp4 = make_mp4(tmp_path / "GX010500.MP4", minf="MISSION 1 PRO", fmwr="H26.02.04.10.00", dvnm="MISSION 1 PRO")
    # Set file mtime to something completely different (2025-01-01) to prove mtime is never used.
    jan_ts = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    os.utime(mp4, (jan_ts, jan_ts))

    # Summer recording date -> DST UTC+2 in Europe/Warsaw
    probe_summer = _probe_json(mp4, firmware="H26.02.04.10.00", creation_time="2026-07-15T10:00:00Z")
    with patch("src.gui.qt.mp4_inspector.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(probe_summer), stderr="")), \
         patch("src.telemetry_native_gpmf.get_gpmf_light_metadata", return_value=None):
        info = inspect_mp4(mp4, ffprobe_exe="ffprobe")
    meta = info["gpmf_meta"]
    assert meta["camera"] == "GoPro MISSION 1 PRO"
    assert meta["date"] == "2026-07-15 12:00:00"
    assert meta["timezone"] == "UTC+2"
    assert meta["date_source"] == "MP4 (creation_time)"

    # No creation_time and no GPS9 -> date stays None, NEVER mtime (2025-01-01), camera stays valid!
    probe_nodate = _probe_json(mp4, firmware="H26.02.04.10.00", creation_time="")
    with patch("src.gui.qt.mp4_inspector.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(probe_nodate), stderr="")), \
         patch("src.telemetry_native_gpmf.get_gpmf_light_metadata", return_value=None):
        info2 = inspect_mp4(mp4, ffprobe_exe="ffprobe")
    assert info2["gpmf_meta"]["camera"] == "GoPro MISSION 1 PRO"
    assert info2["gpmf_meta"]["date"] is None


def test_camera_identity_failure_does_not_block_date_or_older_gopro_or_dji(tmp_path, monkeypatch):
    monkeypatch.setenv("SPORTCAMHUD_TIMEZONE", "Europe/Warsaw")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))

    # 1) identify_camera raises -> date still works, firmware preserved
    mp4 = make_mp4(tmp_path / "GH010001.MP4", fmwr="HD8.01.02.51.00", dvnm="HERO8 Black")
    probe_gp = _probe_json(mp4, firmware="HD8.01.02.51.00", creation_time="2026-11-30T14:00:00Z")
    with patch("src.gui.qt.mp4_inspector.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(probe_gp), stderr="")), \
         patch("src.telemetry_native_gpmf.get_gpmf_light_metadata", return_value=None), \
         patch("src.gui.qt.mp4_inspector.identify_camera", side_effect=OSError("boom")):
        info = inspect_mp4(mp4, ffprobe_exe="ffprobe")
    assert info["gpmf_meta"]["date"] == "2026-11-30 15:00:00"
    assert info["gpmf_meta"]["firmware"] == "HD8.01.02.51.00"
    assert "HERO13" not in info["gpmf_meta"]["camera"]

    # 2) Older GoPro normal inspection without native GPMF parser
    with patch("src.gui.qt.mp4_inspector.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(probe_gp), stderr="")), \
         patch("src.telemetry_native_gpmf.get_gpmf_light_metadata", return_value=None):
        info_gp = inspect_mp4(mp4, ffprobe_exe="ffprobe")
    assert info_gp["gpmf_meta"]["camera"] == "GoPro HERO8 Black"
    assert info_gp["gpmf_meta"]["date"] == "2026-11-30 15:00:00"

    # 3) DJI djmd clip (gpmf=False) -> shows DJI model and recording date
    dji_mp4 = tmp_path / "DJI_0001.MP4"
    dji_mp4.write_bytes(b"dji")
    dji_probe = {
        "format": {"duration": "30.0", "size": "1000", "tags": {"creation_time": "2026-10-06T04:22:40Z", "encoder": "DJI OsmoAction6"}},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160, "avg_frame_rate": "30000/1001"},
            {"index": 2, "codec_type": "data", "codec_name": "bin_data", "codec_tag_string": "djmd", "tags": {"handler_name": "CAM meta"}},
        ],
    }
    with patch("src.gui.qt.mp4_inspector.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(dji_probe), stderr="")), \
         patch("src.telemetry_dji_ac20x.read_header", return_value={"product_name": "Osmo Action 6", "product_firmware_version": "01.02.03"}):
        info_dji = inspect_mp4(dji_mp4, ffprobe_exe="ffprobe")
    assert info_dji["gpmf"] is False
    assert info_dji["gpmf_meta"]["camera"] == "DJI Osmo Action 6"
    assert info_dji["gpmf_meta"]["date"] == "2026-10-06 06:22:40"
    assert info_dji["gpmf_meta"]["timezone"] == "UTC+2"
    txt_dji = format_file_info_text(info_dji)
    assert "DJI Osmo Action 6" in txt_dji
    assert "2026-10-06 06:22:40" in txt_dji


# ── Part 2: FIT chart bounds, trailing dropouts, and pause-cache parity ───


def test_fit_chart_trailing_dropout_clamped_per_field_without_affecting_other_sensors():
    t0 = datetime(2026, 11, 30, 14, 3, 17)
    # Ride ends at +3800s (~15:06 UTC); GPS/speed/alt keep running +15000s (until 19:21 UTC)
    hr_samples = [(t0 + timedelta(seconds=s), float(90 + (s % 30))) for s in range(0, 4170, 5)]
    cad_samples = [(t0 + timedelta(seconds=s), 0.0 if s % 20 == 4 else 72.0) for s in range(4, 3815, 5)]
    speed_samples = [(t0 + timedelta(seconds=s), 20.0) for s in range(0, 19100, 10)]

    assert any(v == 0.0 for _, v in cad_samples), "0 RPM samples must remain present"

    layout = {
        "charts_skip_pauses": False,
        "indicators": {
            "fit_heart_rate_text": {"enabled": True, "form": "chart", "source": "fit", "chart_time_scope": "activity"},
            "fit_cadence_text": {"enabled": True, "form": "chart", "source": "fit", "chart_time_scope": "activity"},
            "speed_text": {"enabled": True, "form": "chart", "source": "fit", "chart_time_scope": "activity"},
        },
    }
    fit_data = {"heart_rate": hr_samples, "cadence": cad_samples, "speed": speed_samples}
    fit_range = compute_fit_activity_range(fit_data)
    assert fit_range == (speed_samples[0][0], speed_samples[-1][0])

    # Video covers 14:39:32 .. 15:05:43 (inside HR & cadence span)
    vid_start = t0 + timedelta(seconds=2175)
    vid_end = t0 + timedelta(seconds=3746)

    def get_samples(src):
        return (speed_samples, [], []) if src == "fit" else ([], [], [])

    def resolve_samples(field, src="fit", key=None):
        return {
            "heart_rate": hr_samples, "hr": hr_samples,
            "cadence": cad_samples, "cad": cad_samples,
            "speed": speed_samples,
        }.get(field, [])

    cd = build_chart_data(
        layout, get_samples, resolve_samples,
        start_dt_utc=vid_start, end_dt_utc=vid_end,
        source_activity_ranges={"fit": fit_range},
    )

    # HR & cadence must NOT be squashed across 19,100s!
    assert cd["fit_heart_rate_text"].chart_end_dt == hr_samples[-1][0]
    assert cd["fit_cadence_text"].chart_end_dt == cad_samples[-1][0]
    assert any(v == 0.0 for v in cd["fit_cadence_text"])
    # Speed still spans its full valid samples up to 19,100s independently.
    assert cd["speed_text"].chart_end_dt == speed_samples[-1][0]


def test_fit_chart_extends_to_video_end_when_sensor_dies_before_video_end():
    t0 = datetime(2026, 11, 30, 14, 0, 0)
    hr_samples = [(t0 + timedelta(seconds=s), 120.0) for s in range(0, 1000, 10)]  # ends at +990s
    speed_samples = [(t0 + timedelta(seconds=s), 25.0) for s in range(0, 10000, 10)]  # ends at +9990s
    vid_start = t0 + timedelta(seconds=200)
    vid_end = t0 + timedelta(seconds=1500)  # video ends at +1500s (after HR, well before 9990s)

    layout = {
        "indicators": {
            "fit_heart_rate_text": {"enabled": True, "form": "chart", "source": "fit", "chart_time_scope": "activity"},
        }
    }
    cd = build_chart_data(
        layout,
        lambda s: (speed_samples, [], []),
        lambda f, s="fit", k=None: hr_samples,
        start_dt_utc=vid_start,
        end_dt_utc=vid_end,
        source_activity_ranges={"fit": (t0, speed_samples[-1][0])},
    )
    assert cd["fit_heart_rate_text"].chart_end_dt == vid_end


def test_chart_history_skip_pauses_roundtrip_in_render_telemetry_static():
    t0 = datetime(2026, 11, 30, 14, 3, 21)
    ch = ChartHistory(
        [70.0, 80.0],
        [t0, t0 + timedelta(seconds=10)],
        chart_start_dt=t0,
        chart_end_dt=t0 + timedelta(seconds=10),
        time_scope="activity",
        skip_pauses=True,
        base_start_dt=t0,
    )
    static = RenderTelemetryStatic(chart_data={"fit_cadence_text": ch})
    reloaded = RenderTelemetryStatic.from_dict(static.to_dict())
    ch2 = reloaded.chart_data["fit_cadence_text"]
    assert ch2.skip_pauses is True
    assert ch2.base_start_dt == t0
    assert ch2.chart_start_dt == t0
    assert ch2.chart_end_dt == t0 + timedelta(seconds=10)
