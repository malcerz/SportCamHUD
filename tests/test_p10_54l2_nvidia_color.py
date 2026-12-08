"""P10.54L2: NVIDIA Native colour plan, additive colour ABI and Pascal/legacy compatibility."""
from __future__ import annotations

import ctypes
import re
from pathlib import Path

import pytest

from src.ffmpeg import nvidia_config as nc
from src.ffmpeg.hdr_color import classify_stream
from src.ffmpeg.nvidia_color import (
    NvidiaColorUnsupported,
    plan_nvidia_native_color,
    requested_output,
    verify_applied,
)

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "src/native/nvidia/d3d11_nvenc_modern/include/sc_h_nvenc_api.h"
PASCAL_HEADER = ROOT / "src/native/nvidia/d3d11_nvenc_pascal/include/sc_h_nvenc_api.h"
ALL_CAPS = 0xFF
PASCAL_CAPS = ALL_CAPS & ~nc.NV_COLOR_CAP_AV1_SIGNAL


def clip(pix_fmt="yuv420p10le", prim="bt709", trc="bt709", space="bt709", rng="tv", name="a.mp4"):
    return classify_stream({"codec_name": "hevc", "pix_fmt": pix_fmt, "color_primaries": prim,
                            "color_transfer": trc, "color_space": space, "color_range": rng,
                            "width": 3840, "height": 2160}, name)


HLG = dict(prim="bt2020", trc="arib-std-b67", space="bt2020nc", rng="pc")


# --- ABI parity -------------------------------------------------------------------------------------------

def test_struct_sizes():
    assert ctypes.sizeof(nc.ScHColorConfig) == 32
    assert ctypes.sizeof(nc.ScHColorInfo) == 96
    # existing structures are unchanged (the colour ABI is additive)
    assert ctypes.sizeof(nc.ScHNvencConfig) == 40 + ctypes.sizeof(nc.ScHEncoderConfig)


def _header_struct_fields(header: Path, name: str) -> list[str]:
    text = header.read_text(encoding="utf-8")
    alt_name = name.replace("ScH", "Telem", 1) if name.startswith("ScH") else name.replace("Telem", "ScH", 1)
    body = re.search(rf"typedef struct (?:{name}|{alt_name}) \{{(.*?)\}} (?:{name}|{alt_name});", text, re.S).group(1)
    return [m.group(1) for m in re.finditer(r"^\s*uint32_t\s+(\w+)(?:\[\d+\])?;", body, re.M)]


@pytest.mark.parametrize("header", [HEADER, PASCAL_HEADER], ids=["modern", "pascal"])
@pytest.mark.parametrize("name", ["ScHColorConfig", "ScHColorInfo"])
def test_struct_fields_match_header(header, name):
    assert _header_struct_fields(header, name) == [f for f, _ in getattr(nc, name)._fields_]


@pytest.mark.parametrize("header", [HEADER, PASCAL_HEADER], ids=["modern", "pascal"])
def test_constants_match_header(header):
    text = header.read_text(encoding="utf-8")
    defs = {m.group(1): int(m.group(2), 16) if m.group(2).startswith("0x") else int(m.group(2))
            for m in re.finditer(r"#define (?:SC_H|TELEM)_(NV_COLOR_\w+)\s+(0x[0-9A-Fa-f]+|\d+)u", text)}
    py = {k: v for k, v in vars(nc).items() if k.startswith("NV_COLOR_")}
    assert defs == py


@pytest.mark.parametrize("header,prefix,macro", [
    (HEADER, "sc_h_nvenc_", "SC_H_NVENC_API"),
    (PASCAL_HEADER, "sc_h_nvenc_", "SC_H_NVENC_API"),
], ids=["modern", "pascal"])
def test_exports_declared_in_header(header, prefix, macro):
    text = header.read_text(encoding="utf-8")
    for suffix in ("get_color_caps", "set_color_config", "get_color_info", "debug_composite_frame"):
        fn = f"{prefix}{suffix}"
        assert re.search(rf"{macro}\s+\w+\s+{fn}\(", text), fn


# --- plan -------------------------------------------------------------------------------------------------

def test_requested_output():
    assert requested_output("hevc_sdr") == ("HEVC", 8)
    assert requested_output("hevc_main10") == ("HEVC", 10)
    assert requested_output("HEVC") == ("HEVC", 10)
    assert requested_output("av1") == ("AV1", 10)
    with pytest.raises(NvidiaColorUnsupported):
        requested_output("h264")


def test_sdr8_to_hevc8():
    p = plan_nvidia_native_color("hevc_sdr", [clip("yuv420p", rng="tv")], ALL_CAPS)
    assert (p.explicit, p.signal, p.full_range, p.source_bits, p.output_bits, p.codec) == (True, 1, False, 8, 8, "HEVC")
    assert p.mux_color_args() == ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                                  "-color_range", "tv"]


def test_sdr8_full_range_kept():
    p = plan_nvidia_native_color("hevc_sdr", [clip("yuvj420p", rng="pc")], ALL_CAPS)
    assert p.full_range and p.mux_color_args()[-1] == "pc"


@pytest.mark.parametrize("codec,out_bits,fam", [("hevc_sdr", 8, "HEVC"), ("hevc_main10", 10, "HEVC"), ("av1", 10, "AV1")])
def test_sdr10(codec, out_bits, fam):
    p = plan_nvidia_native_color(codec, [clip()], ALL_CAPS)
    assert (p.signal, p.source_bits, p.output_bits, p.codec, p.tags) == (1, 10, out_bits, fam, ("bt709",) * 3)


@pytest.mark.parametrize("codec,fam", [("hevc_main10", "HEVC"), ("av1", "AV1")])
def test_hlg10_kept_hlg(codec, fam):
    p = plan_nvidia_native_color(codec, [clip(**HLG)], ALL_CAPS)
    assert (p.signal, p.full_range, p.source_bits, p.output_bits, p.codec) == (2, True, 10, 10, fam)
    assert p.tags == ("bt2020", "arib-std-b67", "bt2020nc") and p.vui == (9, 18, 9)


def test_sdr10_never_relabelled_hlg():
    p = plan_nvidia_native_color("hevc_main10", [clip()], ALL_CAPS)
    assert not p.hlg and p.vui == (1, 1, 1)


def test_hlg_to_sdr8_refused():
    with pytest.raises(NvidiaColorUnsupported, match="tone mapping"):
        plan_nvidia_native_color("hevc_sdr", [clip(**HLG)], ALL_CAPS)


@pytest.mark.parametrize("kwargs,match", [
    (dict(prim="bt2020", trc="smpte2084", space="bt2020nc"), "PQ"),
    (dict(prim="bt2020", trc="bt709", space="bt2020nc"), "Nierozpoznany"),       # wide gamut SDR / Log
    (dict(pix_fmt="yuv420p", **HLG), "Nierozpoznany"),                            # 8-bit HLG tags (ambiguous)
    (dict(prim="bt709", trc="bt709", space="bt709", rng=""), "zakresie"),
    (dict(prim="bt709", trc="bt709", space="smpte170m"), "bt709/bt709/smpte170m"),
    (dict(pix_fmt="yuv420p", prim="smpte170m", trc="smpte170m", space="smpte170m"), "innym niż BT.709"),
])
def test_refused_sources(kwargs, match):
    with pytest.raises(NvidiaColorUnsupported, match=match):
        plan_nvidia_native_color("hevc_main10", [clip(**kwargs)], ALL_CAPS)


def test_mixed_segments_refused():
    with pytest.raises(NvidiaColorUnsupported, match="Segmenty"):
        plan_nvidia_native_color("hevc_main10", [clip(), clip(**HLG, name="b.mp4")], ALL_CAPS)


def test_legacy_dll_only_hlg_hevc10_without_colour_parameters():
    """Legacy pre-P10.54L2 DLL: nothing is passed, nothing it cannot do is declared."""
    p = plan_nvidia_native_color("hevc_main10", [clip(**HLG)], 0, "telem_nvenc_p400_cull.dll")
    assert not p.explicit and (p.signal, p.output_bits) == (2, 10)
    assert verify_applied(p, None) == []
    for codec, c in (("hevc_sdr", clip("yuv420p")), ("hevc_main10", clip()), ("av1", clip(**HLG)),
                     ("hevc_main10", clip(**dict(HLG, rng="tv")))):
        with pytest.raises(NvidiaColorUnsupported, match="telem_nvenc_p400_cull.dll"):
            plan_nvidia_native_color(codec, [c], 0, "telem_nvenc_p400_cull.dll")


def test_missing_capability_bit_refused():
    caps = ALL_CAPS & ~nc.NV_COLOR_CAP_SDR10_TO_SDR8
    with pytest.raises(NvidiaColorUnsupported, match="możliwości"):
        plan_nvidia_native_color("hevc_sdr", [clip()], caps)
    assert plan_nvidia_native_color("hevc_main10", [clip()], caps).output_bits == 10


def test_verify_applied():
    p = plan_nvidia_native_color("hevc_sdr", [clip()], ALL_CAPS)
    good = dict(explicit_config=1, signal=1, full_range=0, source_bit_depth=10, output_bit_depth=8,
                vui_primaries=1, vui_transfer=1, vui_matrix=1, vui_full_range=0, codec=0)
    assert verify_applied(p, good) == []
    assert verify_applied(p, dict(good, vui_transfer=18))
    assert verify_applied(p, None)


# --- real DLLs ----------------------------------------------------------------------------------------------

def _load_color_dll(filename: str, min_label: str):
    path = ROOT / "runtime/nvidia/bin" / filename
    if not path.is_file():
        pytest.skip(f"{filename} not provisioned")
    dll = ctypes.CDLL(str(path))
    if not (hasattr(dll, "sc_h_nvenc_get_color_caps") or hasattr(dll, "telem_nvenc_get_color_caps")):
        pytest.skip(f"{filename} predates {min_label}")
    return nc.load_native_pipeline(path)


def _assert_color_config_validation(dll, prefix: str) -> None:
    create = getattr(dll, f"{prefix}create")
    set_color_cfg = getattr(dll, f"{prefix}set_color_config")
    destroy = getattr(dll, f"{prefix}destroy")
    h = create()
    try:
        def cfg(**kw):
            base = dict(struct_size=32, signal=1, full_range=0, source_bit_depth=10)
            base.update(kw)
            return nc.ScHColorConfig(**base)
        assert not set_color_cfg(h, ctypes.byref(cfg(struct_size=16)))
        assert not set_color_cfg(h, ctypes.byref(cfg(signal=7)))
        assert not set_color_cfg(h, ctypes.byref(cfg(signal=2, source_bit_depth=8)))
        assert not set_color_cfg(h, ctypes.byref(cfg(full_range=2)))
        bad = cfg()
        bad.reserved[0] = 1
        assert not set_color_cfg(h, ctypes.byref(bad))
        assert set_color_cfg(h, ctypes.byref(cfg()))
        # before configure there is no applied colour setup
        assert nc.query_native_color_info(dll, h) is None
    finally:
        destroy(h)


def test_modern_dll_caps_and_validation():
    dll = _load_color_dll("sc_h_nvenc_native.dll", "P10.54L2")
    assert nc.native_color_caps(dll) == ALL_CAPS
    _assert_color_config_validation(dll, "sc_h_nvenc_")


def test_pascal_dll_caps_and_av1_rejected():
    """P10.54M / P10.59D3: Pascal DLL supports SDR8/SDR10/HLG10 HEVC and full/limited range, never AV1_SIGNAL."""
    p = plan_nvidia_native_color("hevc_sdr", [clip("yuv420p", rng="tv")], PASCAL_CAPS, "sc_h_nvenc_p400.dll")
    assert p.explicit and (p.signal, p.source_bits, p.output_bits) == (1, 8, 8)
    assert plan_nvidia_native_color("hevc_sdr", [clip()], PASCAL_CAPS, "sc_h_nvenc_p400.dll").output_bits == 8
    assert plan_nvidia_native_color("hevc_main10", [clip()], PASCAL_CAPS, "sc_h_nvenc_p400.dll").output_bits == 10
    assert plan_nvidia_native_color("hevc_main10", [clip(**HLG)], PASCAL_CAPS, "sc_h_nvenc_p400.dll").hlg
    with pytest.raises(NvidiaColorUnsupported, match="tone mapping"):
        plan_nvidia_native_color("hevc_sdr", [clip(**HLG)], PASCAL_CAPS, "sc_h_nvenc_p400.dll")
    with pytest.raises(NvidiaColorUnsupported, match="możliwości"):
        plan_nvidia_native_color("av1", [clip(**HLG)], PASCAL_CAPS, "sc_h_nvenc_p400.dll")

    dll = _load_color_dll("sc_h_nvenc_p400.dll", "P10.54M")
    caps = nc.native_color_caps(dll)
    assert caps == PASCAL_CAPS
    assert not (caps & nc.NV_COLOR_CAP_AV1_SIGNAL)
    _assert_color_config_validation(dll, "sc_h_nvenc_")
