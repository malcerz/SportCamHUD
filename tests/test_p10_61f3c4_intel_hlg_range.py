"""P10.61F3C4: Intel Native keeps the range of an HLG source in the picture header (VUI) and in the MP4 container."""
from __future__ import annotations

import ctypes
import re
import subprocess
from pathlib import Path

import pytest

from src.ffmpeg.hdr_color import KIND_HLG, VideoColorInfo
from src.ffmpeg.intel_color import (
    INTEL_COLOR_SIGNAL_HLG_BT2020,
    INTEL_COLOR_SIGNAL_SDR_BT709,
    IntelColorUnsupported,
    IntelColorConfig,
    IntelColorInfo,
    plan_intel_native_color,
    verify_intel_color_applied,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/native/intel/d3d11_intel_pipeline/sc_h_intel_native.c"
EXPORTER = ROOT / "src/ffmpeg/intel_native_exporter.py"
H264, HEVC = 1, 2


def _hlg(full: bool) -> VideoColorInfo:
    return VideoColorInfo(path="clip.mp4", kind=KIND_HLG, pix_fmt="yuv420p10le", bit_depth=10, color_primaries="bt2020",
                          color_transfer="arib-std-b67", color_space="bt2020nc", color_range="pc" if full else "tv",
                          full_range=full, codec="hevc", width=3840, height=2160, reason="")


@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("caps", [0, 0xFF])
def test_hlg_to_h264_needs_tone_mapping(full, caps):
    with pytest.raises(IntelColorUnsupported, match="HEVC Main10"):
        plan_intel_native_color("h264", [_hlg(full)], caps)


@pytest.mark.parametrize("full", [False, True])
def test_the_check_still_refuses_a_dll_with_the_other_range(full):
    plan = plan_intel_native_color("hevc", [_hlg(full)], 0xFF)
    info = dict(explicit_config=1, signal=plan.signal, full_range=int(full), source_bit_depth=10, output_bit_depth=10,
                vui_primaries=9, vui_transfer=18, vui_matrix=9, vui_full_range=int(full))
    assert verify_intel_color_applied(plan, info) == []
    assert verify_intel_color_applied(plan, dict(info, vui_full_range=int(not full))) == [
        f"vui_full_range={int(not full)} (oczekiwano {int(full)})"]


def test_no_range_is_hard_coded_for_the_container():
    # The HLG branch wrote "pc" for every source: the MP4 colr box then contradicted the picture header.
    ranges = re.findall(r'"-color_range",\s*([^\r\n]+?),?\s*[\r\n]', EXPORTER.read_text(encoding="utf-8"))
    assert len(ranges) >= 2 and set(ranges) == {'"pc" if color_plan.full_range else "tv"'}


def test_native_range_expression():
    """The C rule itself: H.264 output is set to studio range, HEVC/AV1 HLG follows the source, 1 without a config."""
    text = SOURCE.read_text(encoding="utf-8", errors="replace")
    branch = text[text.index("vsi.VideoFormat = 5;"):text.index("mfxExtBuffer* extBuffers[1] = { (mfxExtBuffer*)&vsi };")]
    rule = " ".join(re.findall(r"vsi\.VideoFullRange = ([^;]+);", branch)[1].split())
    assert rule == "(codec_id == INTEL_CODEC_H264) ? 0 : (g_pipe.color_explicit ? (g_pipe.color_cfg.full_range ? 1 : 0) : 1)"


def _intel_dll():
    from src.runtime_paths import activate_vendor_dll_directory, get_intel_native_dll
    path = get_intel_native_dll()
    if not path.is_file():
        pytest.skip("Intel Native DLL is not provisioned")
    activate_vendor_dll_directory("intel")
    dll = ctypes.CDLL(str(path))
    dll.intel_native_pipeline_init_multi_ex.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_char_p] + [ctypes.c_int] * 4
    return dll


@pytest.mark.parametrize("signal,codec,full,vui", [
    (INTEL_COLOR_SIGNAL_HLG_BT2020, HEVC, 0, (0, 9, 18, 9)),
    (INTEL_COLOR_SIGNAL_HLG_BT2020, HEVC, 1, (1, 9, 18, 9)),
    (INTEL_COLOR_SIGNAL_SDR_BT709, HEVC, 0, (0, 1, 1, 1)),
    (INTEL_COLOR_SIGNAL_SDR_BT709, HEVC, 1, (1, 1, 1, 1)),
    (None, HEVC, 1, (1, 9, 18, 9)),       # callers without a colour config keep the old result
    (None, H264, 0, (0, 1, 1, 1)),
])
def test_real_dll_reports_the_requested_range(tmp_path, signal, codec, full, vui):
    """Needs an Intel GPU: opens the real decoder and encoder on a two-frame 4K Main10 clip."""
    dll = _intel_dll()
    if dll.intel_d3d11_vp_init() != 0:
        pytest.skip("no Intel GPU")
    dll.intel_d3d11_vp_cleanup()
    clip = tmp_path / "clip.mp4"
    subprocess.run([str(ROOT / "runtime/common/ffmpeg/ffmpeg.exe"), "-v", "error", "-f", "lavfi", "-i", "color=gray:s=3840x2160:r=30",
                    "-frames:v", "2", "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error",
                    str(clip)], check=True)
    if signal is None:
        dll.intel_native_set_color_config(None)
    else:
        config = IntelColorConfig(ctypes.sizeof(IntelColorConfig), signal, full, 10, 10)
        assert dll.intel_native_set_color_config(ctypes.byref(config)) == 0
    paths = (ctypes.c_char_p * 1)(str(clip).encode("utf-8"))
    try:
        assert dll.intel_native_pipeline_init_multi_ex(paths, 1, str(tmp_path / "out.bin").encode("utf-8"), 20000, 25000, 2, codec) == 0
        info = IntelColorInfo(struct_size=ctypes.sizeof(IntelColorInfo))
        assert dll.intel_native_get_color_info(ctypes.byref(info)) == 0
        assert (info.vui_full_range, info.vui_primaries, info.vui_transfer, info.vui_matrix) == vui
    finally:
        dll.intel_native_pipeline_cancel()
        dll.intel_native_pipeline_finish()
        dll.intel_d3d11_vp_cleanup()
