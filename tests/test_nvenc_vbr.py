"""Bitrate-driven VBR must leave NVENC quantization dynamic."""

import pytest

from src.ffmpeg import nvidia_config, second_pass
from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd


def assert_vbr(args):
    assert set(args).isdisjoint({"-cq", "-qp", "-init_qpI", "-init_qpP", "-init_qpB"})
    for flag, value in {
        "-rc": "vbr", "-b:v": "40M", "-maxrate": "40M", "-bufsize": "80M",
    }.items():
        assert args.count(flag) == 1
        assert args[args.index(flag) + 1] == value


@pytest.mark.parametrize(("quality", "preset"), [
    ("Fast", "p1"), ("Balanced", "p3"), ("Quality", "p5"), ("Max Quality", "p7"),
])
@pytest.mark.parametrize(("codec", "encoder", "profile"), [
    ("h264", "h264_nvenc", "high"),
    ("hevc_sdr", "hevc_nvenc", None),
    ("hevc_main10", "hevc_nvenc", "main10"),
    ("av1", "av1_nvenc", None),
])
def test_nvenc_stream_uses_bitrate_driven_vbr(monkeypatch, quality, preset, codec, encoder, profile):
    for name in ("SC_H_NVIDIA_QUALITY_PRESET", "TELEM_NVIDIA_QUALITY_PRESET"):
        monkeypatch.delenv(name, raising=False)

    def probe(encoder_name, **kwargs):
        return nvidia_config.NvencFeatureCaps(encoder=encoder_name, preset_p5=True, preset_p7=True)

    monkeypatch.setattr(nvidia_config, "query_nvenc_encoder_capabilities", probe)
    args, _ = _build_stream_ffmpeg_cmd(
        "ffmpeg.exe", ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", "in.mp4"],
        "out.mp4", encoder="nv", hwaccel="cuda", video_bitrate="40M",
        resolution_name="1080p", render_w=1920, render_h=1080,
        nvidia_codec=codec, nvidia_quality=quality, is_10bit=codec == "hevc_main10",
    )

    assert_vbr(args)
    assert args[args.index("-c:v") + 1] == encoder
    assert args[args.index("-preset") + 1] == preset
    if profile is not None:
        assert args[args.index("-profile:v") + 1] == profile


def test_nvenc_second_pass_uses_bitrate_driven_vbr(monkeypatch):
    commands = []
    monkeypatch.setattr(second_pass, "detect_gpu_decoder", lambda *args, **kwargs: "cuda")

    def run(args):
        commands.append(args)
        return second_pass.subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(second_pass.subprocess, "run", run)
    second_pass.apply_overlay_video(
        "ffmpeg.exe", ["in.mp4"], "hud.mp4", "out.mp4", "nv", 0, 30, video_bitrate="40M",
    )

    args, = commands
    assert_vbr(args)
    assert args[args.index("-c:v") + 1] == "hevc_nvenc"
