"""P10.53H: camera model from the camera's own identifiers (GPMF MINF / DVNM), not the firmware family.

Synthetic MP4s carry the same boxes a GoPro writes: moov/udta/FIRM, moov/udta/GPMF ("Global Settings"
DEVC with FMWR + MINF) and a gpmd track whose first sample is a timed DEVC with DVNM.
Optional real-file check: set TELEM_TEST_MISSION1_MP4 to a GoPro MISSION 1 recording.
"""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.camera_identity import (
    GOPRO_FIRMWARE_VARIANT_MODELS,
    identify_camera,
    read_mp4_camera_identity,
    resolve_camera_model,
)


# ── synthetic GPMF / MP4 builders ─────────────────────────────────────────

def klv(key: str, typ: str, payload: bytes, size: int | None = None) -> bytes:
    if typ == "\x00":
        size, repeat = 1, len(payload)
    else:
        size = size or len(payload)
        repeat = len(payload) // size
    pad = (-len(payload)) % 4
    return key.encode() + typ.encode("latin1") + bytes([size]) + struct.pack(">H", repeat) + payload + b"\x00" * pad


def devc(*children: bytes) -> bytes:
    return klv("DEVC", "\x00", b"".join(children))


def text(key: str, value: str) -> bytes:
    return klv(key, "c", value.encode())


def box(typ: bytes, body: bytes) -> bytes:
    return struct.pack(">I", 8 + len(body)) + typ + body


def full_box(typ: bytes, body: bytes) -> bytes:
    return box(typ, b"\x00\x00\x00\x00" + body)


def make_mp4(path: Path, *, minf: str | None = None, fmwr: str | None = None, firm: str | None = None,
             dvnm: str | None = None, co64: bool = False) -> Path:
    udta_children = b""
    if firm is not None:
        udta_children += box(b"FIRM", firm.encode())
    glob = [klv("DVID", "L", struct.pack(">I", 1)), text("DVNM", "Global Settings")]
    if fmwr is not None:
        glob.append(text("FMWR", fmwr))
    if minf is not None:
        glob.append(text("MINF", minf))
    udta_children += box(b"GPMF", devc(*glob))

    sample = devc(klv("DVID", "L", struct.pack(">I", 1)), *( [text("DVNM", dvnm)] if dvnm is not None else []),
                  klv("STRM", "\x00", text("STNM", "Accelerometer")))
    ftyp = box(b"ftyp", b"mp41\x00\x00\x00\x00mp41")
    mdat = box(b"mdat", sample)
    sample_offset = len(ftyp) + 8

    stsd = full_box(b"stsd", struct.pack(">I", 1) + box(b"gpmd", b"\x00" * 8))
    stsz = full_box(b"stsz", struct.pack(">III", 0, 1, len(sample)))
    if co64:
        co = full_box(b"co64", struct.pack(">IQ", 1, sample_offset))
    else:
        co = full_box(b"stco", struct.pack(">II", 1, sample_offset))
    stbl = box(b"stbl", stsd + box(b"stts", b"\x00" * 8) + stsz + co)
    vid_stsd = full_box(b"stsd", struct.pack(">I", 1) + box(b"hvc1", b"\x00" * 8))
    vid_trak = box(b"trak", box(b"mdia", box(b"minf", box(b"stbl", vid_stsd))))
    gpmd_trak = box(b"trak", box(b"mdia", box(b"minf", stbl)))
    moov = box(b"moov", box(b"mvhd", b"\x00" * 100) + vid_trak + gpmd_trak + box(b"udta", udta_children))
    path.write_bytes(ftyp + mdat + moov)
    return path


# ── identifier resolution ─────────────────────────────────────────────────

def test_mission1_from_minf(tmp_path):
    p = make_mp4(tmp_path / "GX010001.MP4", minf="MISSION 1", fmwr="H26.02.04.10.00", firm="H26.02.04.10.00",
                 dvnm="MISSION 1")
    res = identify_camera(p)
    assert res["model"] == "GoPro MISSION 1"
    assert res["model_source"] == "GPMF MINF"
    assert res["firmware"] == "H26.02.04.10.00"
    assert res["raw_dvnm"] == "MISSION 1"


def test_mission1_pro_is_distinguished_by_identifier(tmp_path):
    p = make_mp4(tmp_path / "GX010002.MP4", minf="MISSION 1 PRO", fmwr="H26.02.04.10.00", dvnm="MISSION 1 PRO")
    res = identify_camera(p)
    assert res["model"] == "GoPro MISSION 1 PRO"
    assert res["firmware"] == "H26.02.04.10.00"


def test_same_firmware_different_models(tmp_path):
    """The model follows MINF, never the shared H26 firmware family."""
    a = identify_camera(make_mp4(tmp_path / "a.MP4", minf="MISSION 1", fmwr="H26.02.04.10.00"))
    b = identify_camera(make_mp4(tmp_path / "b.MP4", minf="MISSION 1 PRO", fmwr="H26.02.04.10.00"))
    assert a["model"] != b["model"]


def test_dvnm_used_without_minf(tmp_path):
    p = make_mp4(tmp_path / "GH010003.MP4", fmwr="HD8.01.02.51.00", dvnm="HERO8 Black")
    res = identify_camera(p)
    assert res["model"] == "GoPro HERO8 Black"
    assert res["model_source"] == "GPMF DVNM"


def test_dvnm_read_through_co64(tmp_path):
    p = make_mp4(tmp_path / "co64.MP4", dvnm="HERO11 Black", co64=True)
    assert read_mp4_camera_identity(p)["dvnm"] == "HERO11 Black"


def test_h26_without_identifier_is_not_hero13(tmp_path):
    p = make_mp4(tmp_path / "GX010004.MP4", firm="H26.02.04.10.00")
    res = identify_camera(p, container_firmware="H26.02.04.10.00")
    assert res["model"] == "GoPro"
    assert res["model_source"] == "unrecognized"
    assert res["firmware"] == "H26.02.04.10.00"
    assert "HERO13" not in res["model"] and "MISSION" not in res["model"]


def test_generic_dvnm_falls_back_to_unambiguous_firmware_variant(tmp_path):
    p = make_mp4(tmp_path / "GOPR0005.MP4", fmwr="HD9.01.01.60.00", dvnm="Camera")
    res = identify_camera(p)
    assert res["model"] == "GoPro HERO9 Black"
    assert res["model_source"] == "firmware"


@pytest.mark.parametrize("firmware, model", [
    ("HD6.01.02.01.00", "GoPro HERO6 Black"),
    ("HD7.01.01.90.00", "GoPro HERO7 Black"),
    ("HD8.01.02.50.00", "GoPro HERO8 Black"),
    ("HD9.01.01.60.00", "GoPro HERO9 Black"),
    ("H21.01.01.62.00", "GoPro HERO10 Black"),
    ("H22.01.02.32.00", "GoPro HERO11 Black"),
    ("H22.03.02.50.00", "GoPro HERO11 Black Mini"),
    ("H23.01.02.32.00", "GoPro HERO12 Black"),
    ("H24.01.02.02.00", "GoPro HERO13 Black"),
])
def test_firmware_variant_fallback(firmware, model):
    assert resolve_camera_model(firmware=firmware) == {"model": model, "model_source": "firmware", "firmware": firmware}


@pytest.mark.parametrize("firmware", ["H26.02.04.10.00", "H26.01.00.00.00", "H24.03.02.20.00", "H19.00.00", "XYZ"])
def test_ambiguous_or_unknown_firmware_names_no_model(firmware):
    res = resolve_camera_model(firmware=firmware)
    assert res["model"] == "GoPro" and res["model_source"] == "unrecognized" and res["firmware"] == firmware


def test_no_firmware_family_only_entries():
    assert "H26" not in GOPRO_FIRMWARE_VARIANT_MODELS
    assert all(len(k.split(".")) == 2 and k.split(".")[1] for k in GOPRO_FIRMWARE_VARIANT_MODELS)


def test_minf_beats_dvnm_and_firmware():
    res = resolve_camera_model(minf="MISSION 1", dvnm="HERO13 Black", firmware="H24.01.02.02.00")
    assert res["model"] == "GoPro MISSION 1" and res["model_source"] == "GPMF MINF"


def test_native_device_name_used_when_file_has_no_dvnm(tmp_path):
    p = make_mp4(tmp_path / "n.MP4", fmwr="H26.02.04.10.00")
    assert identify_camera(p, native_device_name="MISSION 1")["model"] == "GoPro MISSION 1"
    # the native parser's generic default is not an identifier
    assert identify_camera(p, native_device_name="GoPro")["model"] == "GoPro"


def test_firmware_source_order(tmp_path):
    p = make_mp4(tmp_path / "f.MP4", minf="MISSION 1", fmwr="H26.02.04.10.00", firm="H26.00.00.00.00")
    assert identify_camera(p, container_firmware="H26.11.11.11.11")["firmware"] == "H26.02.04.10.00"
    p2 = make_mp4(tmp_path / "f2.MP4", minf="MISSION 1", firm="H26.02.04.10.00")
    assert identify_camera(p2, container_firmware="H26.11.11.11.11")["firmware"] == "H26.02.04.10.00"


def test_non_mp4_and_missing_files(tmp_path):
    junk = tmp_path / "junk.MP4"
    junk.write_bytes(b"not an mp4 at all")
    assert identify_camera(junk)["model"] == "GoPro"
    assert identify_camera(tmp_path / "missing.MP4", container_firmware="H26.02.04.10.00")["firmware"] == "H26.02.04.10.00"


def test_python_parser_reads_same_dvnm(tmp_path):
    """The project's Python GPMF parser and the identity reader agree on the timed DVNM."""
    from src.telemetry_gpmf_new import extract_all_streams, parse_gpmf_tree

    p = make_mp4(tmp_path / "py.MP4", dvnm="MISSION 1")
    data = p.read_bytes()
    start = data.index(b"DEVC")
    end = data.index(b"moov") - 4
    devices = extract_all_streams(parse_gpmf_tree(data[start:end]))
    assert devices[0]["device_name"] == read_mp4_camera_identity(p)["dvnm"] == "MISSION 1"


# ── GUI inspector integration ─────────────────────────────────────────────

def _inspect(path: Path, firmware: str):
    from src.gui.qt.mp4_inspector import format_file_info_text, inspect_mp4

    probe = {
        "format": {"duration": "10.0", "size": str(path.stat().st_size), "tags": {"firmware": firmware}},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160,
             "avg_frame_rate": "30000/1001"},
            {"index": 3, "codec_type": "data", "codec_name": "gpmd", "codec_tag_string": "gpmd",
             "tags": {"handler_name": "GoPro MET"}},
        ],
    }
    light = {"success": True, "camera_model": "GoPro", "start_dt_utc": None, "duration_sec": 10.0}
    with patch("src.gui.qt.mp4_inspector.subprocess.run",
               return_value=MagicMock(returncode=0, stdout=json.dumps(probe), stderr="")), \
         patch("src.telemetry_native_gpmf.get_gpmf_light_metadata", return_value=light):
        info = inspect_mp4(path, ffprobe_exe="ffprobe")
    return info, format_file_info_text(info)


def test_inspector_shows_mission1_not_hero13(tmp_path):
    p = make_mp4(tmp_path / "GX010472.MP4", minf="MISSION 1", fmwr="H26.02.04.10.00", firm="H26.02.04.10.00",
                 dvnm="MISSION 1")
    info, txt = _inspect(p, "H26.02.04.10.00")
    meta = info["gpmf_meta"]
    assert meta["camera"] == "GoPro MISSION 1"
    assert meta["firmware"] == "H26.02.04.10.00"
    assert meta["camera_source"] == "GPMF MINF, firmware H26.02.04.10.00"
    assert "Model: GoPro MISSION 1 (GPMF MINF, firmware H26.02.04.10.00)" in txt
    assert "HERO13" not in txt


def test_inspector_unrecognized_model_keeps_firmware(tmp_path):
    p = make_mp4(tmp_path / "GX010999.MP4", firm="H26.02.04.10.00")
    info, txt = _inspect(p, "H26.02.04.10.00")
    assert info["gpmf_meta"]["camera"] == "GoPro"
    assert "Model: GoPro (model nierozpoznany, firmware H26.02.04.10.00)" in txt


# ── optional real recording ───────────────────────────────────────────────

@pytest.mark.skipif(not os.environ.get("TELEM_TEST_MISSION1_MP4"), reason="TELEM_TEST_MISSION1_MP4 not set")
def test_real_mission1_recording():
    res = identify_camera(os.environ["TELEM_TEST_MISSION1_MP4"])
    assert res["model"] == "GoPro MISSION 1"
    assert res["raw_minf"] == res["raw_dvnm"] == "MISSION 1"
    assert res["firmware"].startswith("H26.") and res["raw_fmwr"] == res["raw_firm"]
