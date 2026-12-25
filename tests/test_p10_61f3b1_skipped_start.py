"""P10.61F3B1: HUD of a GoPro film whose first second was trimmed off.

The anchor rule reads a first STMP below 2 s as the start of the recording.  A trim of one to two seconds leaves the
second telemetry sample (STMP 1.0 s) in front: the HUD ran one second behind the picture.
"""
import importlib.util
import struct
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src import multifile
from src.mp4_edit_list import telemetry_lead_s
from src.telemetry_gpmf_new import parse_gpmf

_spec = importlib.util.spec_from_file_location("av_check", Path(__file__).parents[1] / "tools" / "multiclip_av_check.py")
kit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kit)
START = datetime(2026, 1, 1, 10, 9, 0, 17000)          # clip 9 of the check material


def _film(path, samples, wide=False):
    """A file with nothing but a telemetry track; wide: 64-bit chunk offsets."""
    head = kit._box(b"ftyp", b"isom\0\0\0\0")
    offsets, at = [], len(head) + 8
    for sample in samples:
        offsets.append(at)
        at += len(sample)
    where = (kit._box(b"co64", struct.pack(f">2I{len(offsets)}Q", 0, len(offsets), *offsets)) if wide
             else kit._table(b"stco", len(offsets), *offsets))
    stbl = kit._box(b"stbl", kit._box(b"stsd", struct.pack(">2I", 0, 1), kit._box(b"gpmd", b"\0" * 8)),
                    kit._table(b"stts", 1, len(samples), 1001), kit._table(b"stsz", 0, len(samples), *map(len, samples)), where)
    trak = kit._box(b"trak", kit._box(b"mdia", kit._table(b"mdhd", 0, 0, 1000, 1001 * len(samples)),
                                      kit._box(b"hdlr", b"\0" * 8, b"meta", b"\0" * 13), kit._box(b"minf", stbl)))
    path.write_bytes(head + kit._box(b"mdat", *samples) + kit._box(b"moov", kit._table(b"mvhd", 0, 0, 1000, 5000), trak))
    return path


@pytest.mark.parametrize("wide", [False, True])
@pytest.mark.parametrize("first", [0, 1, 2, 5])
def test_anchor_and_lead_give_the_time_of_the_first_stored_sample(tmp_path, first, wide):
    samples = [kit._gps_payload(9, first + i) for i in range(3)]
    anchor = multifile._first_absolute_time_from_parsed([item for s in samples for item in parse_gpmf(s)]).absolute_start_dt
    lead = telemetry_lead_s(_film(tmp_path / "film.mp4", samples, wide))
    assert (lead != 0.0) == (first == 1)                # recordings as written and later trims keep their old value
    start = anchor + timedelta(seconds=lead)
    assert abs((start - START).total_seconds() - first * 1.001) < 0.002


def test_camera_files_time_warp_and_unreadable_samples_are_left_alone(tmp_path):
    def stamped(*seconds):
        out = []
        for value in seconds:
            sample = kit._gps_payload(9, 0)
            head = b"STMPJ" + struct.pack(">BH", 8, 1)
            assert sample.count(head) == 2              # one per stream: GPS and ISO
            parts = sample.split(head)
            stamp = struct.pack(">Q", round(value * 1e6))
            out.append(head.join([parts[0], *(stamp + part[8:] for part in parts[1:])]))
        return out
    assert telemetry_lead_s(_film(tmp_path / "camera.mp4", stamped(0.1057, 1.1068))) == 0.0
    assert telemetry_lead_s(_film(tmp_path / "timewarp.mp4", stamped(1.0, 11.0))) == 0.0
    assert telemetry_lead_s(_film(tmp_path / "trimmed.mp4", stamped(1.0394, 2.0405))) == pytest.approx(1.0394)
    assert telemetry_lead_s(_film(tmp_path / "broken.mp4", [b"\xff" * 40, b"\xff" * 40])) == 0.0
