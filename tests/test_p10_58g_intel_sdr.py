"""Targeted unit tests for Intel Native SDR P10.58G validation, routing, fallback & preview."""
from __future__ import annotations

import pytest
import numpy as np

from src.ffmpeg.hdr_color import KIND_HLG, KIND_PQ, KIND_SDR10, KIND_SDR8, VideoColorInfo
from src.ffmpeg.intel_color import (
    INTEL_COLOR_SIGNAL_HLG_BT2020,
    INTEL_COLOR_SIGNAL_SDR_BT709,
    IntelColorUnsupported,
    can_generic_d3d11_handle_intel,
    plan_intel_native_color,
)
from src.ffmpeg import resolution_route as rr
from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd
from src.ffmpeg.intel_preview import p010_preview_bgra


FULL_CAPS = 0xFF
UHD = (3840, 2160)
FHD = (1920, 1080)


def _clip(kind: str, bits: int, full: bool, primaries: str = "bt709", trc: str = "bt709", space: str = "bt709"):
    return VideoColorInfo(
        path="clip.mp4",
        kind=kind,
        pix_fmt="yuvj420p" if (bits == 8 and full) else ("yuv420p" if bits == 8 else "yuv420p10le"),
        bit_depth=bits,
        color_primaries=primaries,
        color_transfer=trc,
        color_space=space,
        color_range="pc" if full else "tv",
        full_range=full,
        codec="hevc",
        width=3840,
        height=2160,
        reason="",
    )


def test_color_plans_cover_sdr8_sdr10_and_hlg():
    sdr8_full = _clip(KIND_SDR8, 8, True)
    sdr10_lim = _clip(KIND_SDR10, 10, False)
    hlg10 = _clip(KIND_HLG, 10, True, "bt2020", "arib-std-b67", "bt2020nc")

    p1 = plan_intel_native_color("hevc_sdr", [sdr8_full], FULL_CAPS)
    assert (p1.signal, p1.full_range, p1.source_bits, p1.output_bits) == (INTEL_COLOR_SIGNAL_SDR_BT709, True, 8, 8)
    assert p1.mux_color_args() == ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "pc"]

    p2 = plan_intel_native_color("hevc", [sdr8_full], FULL_CAPS)
    assert (p2.signal, p2.full_range, p2.source_bits, p2.output_bits) == (INTEL_COLOR_SIGNAL_SDR_BT709, True, 8, 10)

    p3 = plan_intel_native_color("hevc_sdr", [sdr10_lim], FULL_CAPS)
    assert (p3.signal, p3.full_range, p3.source_bits, p3.output_bits) == (INTEL_COLOR_SIGNAL_SDR_BT709, False, 10, 8)

    p4 = plan_intel_native_color("hevc", [sdr10_lim], FULL_CAPS)
    assert (p4.signal, p4.full_range, p4.source_bits, p4.output_bits) == (INTEL_COLOR_SIGNAL_SDR_BT709, False, 10, 10)
    assert "-color_range" in p4.mux_color_args() and "tv" in p4.mux_color_args()

    p5 = plan_intel_native_color("hevc", [hlg10], FULL_CAPS)
    assert (p5.signal, p5.full_range, p5.source_bits, p5.output_bits) == (INTEL_COLOR_SIGNAL_HLG_BT2020, True, 10, 10)


def test_color_safety_refuses_pq_hlg_to_hevc8_and_old_dll():
    hlg10 = _clip(KIND_HLG, 10, True, "bt2020", "arib-std-b67", "bt2020nc")
    pq10 = _clip(KIND_PQ, 10, False, "bt2020", "smpte2084", "bt2020nc")
    sdr8 = _clip(KIND_SDR8, 8, True)

    with pytest.raises(IntelColorUnsupported):
        plan_intel_native_color("hevc_sdr", [hlg10], FULL_CAPS)
    with pytest.raises(IntelColorUnsupported):
        plan_intel_native_color("hevc", [pq10], FULL_CAPS)
    # Old DLL (caps=0) refuses SDR, keeps HLG Main10 allowed
    with pytest.raises(IntelColorUnsupported):
        plan_intel_native_color("hevc_sdr", [sdr8], 0)
    with pytest.raises(IntelColorUnsupported):
        plan_intel_native_color("hevc", [sdr8], 0)
    assert plan_intel_native_color("hevc", [hlg10], 0).explicit is False


def test_routing_intel_cuts_and_old_dll_fallback_to_generic():
    sdr8 = _clip(KIND_SDR8, 8, True)
    sdr10 = _clip(KIND_SDR10, 10, False)

    # Normal 4K SDR -> stays on Intel Native
    d_ok = rr.decide("intel", "", [UHD], "4k", codec="hevc_sdr", clips=[sdr8], color_caps=FULL_CAPS)
    assert not d_ok.changed and d_ok.encoder == "intel" and not d_ok.error

    # A/B cuts with hevc_sdr on 8-bit SDR -> explicit fallback to Generic
    d_cut = rr.decide("intel", "", [UHD], "4k", codec="hevc_sdr", clips=[sdr8], cut_regions=[(1.0, 2.0)], color_caps=FULL_CAPS)
    assert d_cut.changed and d_cut.encoder == "generic" and "Generic D3D11" in d_cut.notice and not d_cut.error

    # Old DLL (caps=0) + 10-bit SDR -> explicit fallback to Generic
    d_old = rr.decide("intel", "", [UHD], "4k", codec="hevc", clips=[sdr10], color_caps=0)
    assert d_old.changed and d_old.encoder == "generic" and not d_old.error

    # 8->10 SDR + A/B cuts -> Generic cannot convert bit depth, so refused cleanly without changing codec/depth
    d_bad = rr.decide("intel", "", [UHD], "4k", codec="hevc", clips=[sdr8], cut_regions=[(1.0, 2.0)], color_caps=FULL_CAPS)
    assert not d_bad.changed and d_bad.error


def test_legacy_qsv_fallback_fixes_180_rotation_and_sdr_vui():
    cmd, fc = _build_stream_ffmpeg_cmd(
        ffmpeg_exe="ffmpeg.exe",
        input_args=["-hwaccel", "qsv", "-noautorotate", "-i", "in.mp4"],
        output_file="out.mp4",
        overlay_w=2560,
        overlay_h=1440,
        stream_w=3840,
        stream_h=2160,
        generation_fps=30.0,
        encoder="intel",
        gpu=0,
        video_bitrate="40M",
        render_w=3840,
        render_h=2160,
        resolution_name="source",
        container_rotation=180,
        rotation_degrees=180,
        hwaccel="qsv",
        intel_gpu_resident=False,
        intel_gpu_compositor=False,
        intel_cpu_download_format="nv12",
        intel_cpu_software_decode=False,
        intel_codec="hevc_sdr",
    )
    assert "hwdownload,format=nv12,vflip,hflip[base]" in fc
    assert "rotate=0" in cmd

    # 10-bit SDR p010le must never be tagged HLG BT.2020 when intel_sdr_source=True
    cmd10, fc10 = _build_stream_ffmpeg_cmd(
        ffmpeg_exe="ffmpeg.exe",
        input_args=["-i", "in.mp4"],
        output_file="out.mp4",
        overlay_w=2560,
        overlay_h=1440,
        stream_w=3840,
        stream_h=2160,
        generation_fps=30.0,
        encoder="intel",
        gpu=0,
        video_bitrate="40M",
        render_w=3840,
        render_h=2160,
        resolution_name="source",
        container_rotation=0,
        rotation_degrees=0,
        hwaccel=None,
        intel_gpu_resident=False,
        intel_gpu_compositor=False,
        intel_cpu_download_format="p010le",
        intel_cpu_software_decode=True,
        intel_codec="hevc",
        intel_sdr_source=True,
    )
    assert "arib-std-b67" not in " ".join(cmd10)
    assert "bt709" in cmd10
    assert "tonemap=" not in fc10


def test_p010_preview_sdr_full_and_limited():
    w, h = 16, 16
    buf_full = np.empty((h + h // 2, w), dtype=np.uint16)
    buf_full[:h, :] = 1023 << 6
    buf_full[h:, :] = 512 << 6
    bgra_full = p010_preview_bgra(buf_full.tobytes(), w, h, w, h, hlg=False, full_range=True)
    assert np.all(bgra_full[..., :3] >= 254)

    buf_lim = np.empty((h + h // 2, w), dtype=np.uint16)
    buf_lim[:h, :] = 940 << 6
    buf_lim[h:, :] = 512 << 6
    bgra_lim = p010_preview_bgra(buf_lim.tobytes(), w, h, w, h, hlg=False, full_range=False)
    assert np.all(bgra_lim[..., :3] >= 254)
