"""
Tests for Generic D3D11 ABI compatibility (ABI v1 vs ABI v2), struct layouts,
and safety guarantees.
"""
from __future__ import annotations

import ctypes
from pathlib import Path
import pytest

from src.ffmpeg.generic_d3d11 import (
    ABI_VERSION,
    ScHGenericSourceSegment,
    ScHGenericPipelineConfig,
    load_generic_dll,
    loaded_generic_abi,
)
from src.ffmpeg.generic_d3d11_exporter import GenericFallback, plan_generic_export
from src.multifile import VideoClip, VideoTimeline


def test_sc_h_generic_source_segment_layout():
    """Verify ScHGenericSourceSegment size and offsets match C++ struct layout."""
    assert ctypes.sizeof(ScHGenericSourceSegment) == 32
    assert ScHGenericSourceSegment.struct_size.offset == 0
    assert ScHGenericSourceSegment.input_path.offset == 8
    assert ScHGenericSourceSegment.first_frame.offset == 16
    assert ScHGenericSourceSegment.frame_count.offset == 24


def test_sc_h_generic_pipeline_config_layout():
    """Verify ScHGenericPipelineConfig size and offsets for ABI v1 and v2."""
    assert ctypes.sizeof(ScHGenericPipelineConfig) == 200
    assert ScHGenericPipelineConfig.struct_size.offset == 0
    assert ScHGenericPipelineConfig.abi_version.offset == 4
    # Up to reserved[16], offset is 184 (the ABI v1 size)
    assert ScHGenericPipelineConfig.segment_count.offset == 184
    assert ScHGenericPipelineConfig.segments.offset == 192


def test_current_dll_is_abi_v2():
    """Verify that current production DLL reports ABI version 2."""
    lib = load_generic_dll()
    abi = lib.sc_h_generic_get_abi_version()
    assert abi == 2
    assert loaded_generic_abi() == 2


def test_backup_dll_is_abi_v1_and_detected():
    """Verify that any pre-v2 Generic DLL backup present locally reports ABI 1 and is recognized safely."""
    import json
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    gen_bin = root / "runtime" / "generic" / "bin"
    candidates = [
        p for p in sorted(gen_bin.glob("sc_h_d3d11_generic.dll*"))
        if p.is_file() and p.name.lower() != "sc_h_d3d11_generic.dll"
    ] if gen_bin.is_dir() else []

    abi_v1_found = None
    for cand in candidates:
        probe = (
            "import ctypes, json, os, sys; "
            f"sys.path.insert(0, {str(root)!r}); "
            f"os.environ['SC_H_GENERIC_DLL_OVERRIDE'] = {str(cand.resolve())!r}; "
            "from src.ffmpeg.generic_d3d11 import load_generic_dll, loaded_generic_abi; "
            "lib = load_generic_dll(); "
            "print(json.dumps({'abi': int(lib.sc_h_generic_get_abi_version()), 'loaded_abi': int(loaded_generic_abi())}))"
        )
        res = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=30)
        if res.returncode == 0 and res.stdout.strip():
            info = json.loads(res.stdout.strip().splitlines()[-1])
            if info.get("abi") == 1:
                abi_v1_found = info
                break

    if abi_v1_found is None:
        pytest.skip("No ABI v1 Generic DLL backup binary present in local runtime/generic/bin")
    assert abi_v1_found == {"abi": 1, "loaded_abi": 1}


def test_abi_v1_falls_back_cleanly_on_cuts(monkeypatch):
    """When an ABI v1 DLL is loaded, plan_generic_export with cuts raises GenericFallback."""
    monkeypatch.setattr("src.ffmpeg.generic_d3d11.loaded_generic_abi", lambda: 1)
    monkeypatch.setattr("src.ffmpeg.kept_segments.plan_kept_segments", lambda *a, **k: ["dummy_segment"])
    clip = VideoClip(Path("dummy.mp4"), duration_s=10.0, fps=30.0)
    timeline = VideoTimeline([clip])
    layout = {"cut_regions": [[2.0, 4.0]]}
    with pytest.raises(GenericFallback) as exc_info:
        plan_generic_export(
            ffmpeg_exe="ffmpeg",
            input_files=[Path("dummy.mp4")],
            video_timeline=timeline,
            layout=layout,
            render_w=1920,
            render_h=1080,
            target_fps=30.0,
            video_bitrate="10M",
            container_rotation=0,
            rotation_degrees=0,
        )
    assert "ABI 1 nie obsługuje natywnych wycięć" in str(exc_info.value)


def test_invalid_abi_raises_runtime_error(monkeypatch):
    """When DLL reports unsupported ABI (e.g. 0 or 3), load_generic_dll raises RuntimeError."""
    from unittest.mock import MagicMock
    monkeypatch.setenv("SC_H_GENERIC_FFMPEG_VARIANT", "default")
    monkeypatch.setattr("src.ffmpeg.generic_d3d11._lib", None)
    mock_lib = MagicMock()
    mock_lib.sc_h_generic_get_abi_version.return_value = 99
    monkeypatch.setattr(ctypes, "CDLL", lambda *a, **k: mock_lib)
    monkeypatch.setattr("src.ffmpeg.generic_d3d11._module_path", lambda name: str(Path("runtime/generic/bin").resolve() / name))
    monkeypatch.setattr("src.ffmpeg.generic_d3d11._install_qsv_compatibility_hooks", lambda h: None)
    monkeypatch.setattr("os.add_dll_directory", lambda p: None)
    with pytest.raises(RuntimeError) as exc_info:
        load_generic_dll()
    assert "Generic D3D11 ABI 99" in str(exc_info.value)


def test_abi_v1_allows_uncut_export(monkeypatch):
    """When an ABI v1 DLL is loaded without cuts, plan_generic_export succeeds without fallback."""
    from src.ffmpeg.hdr_color import VideoColorInfo
    dummy_color = VideoColorInfo(
        path="dummy.mp4",
        kind="sdr",
        codec="h264",
        bit_depth=8,
        color_range="tv",
        full_range=False,
        reason="ok",
    )
    monkeypatch.setattr("src.ffmpeg.hdr_color.probe_video_color", lambda *a, **k: dummy_color)
    monkeypatch.setattr("src.ffmpeg.generic_d3d11.loaded_generic_abi", lambda: 1)
    clip = VideoClip(Path("dummy.mp4"), duration_s=10.0, fps=30.0)
    timeline = VideoTimeline([clip])
    layout = {"cut_regions": []}
    plan = plan_generic_export(
        ffmpeg_exe="ffmpeg",
        input_files=[Path("dummy.mp4")],
        video_timeline=timeline,
        layout=layout,
        render_w=1920,
        render_h=1080,
        target_fps=30.0,
        video_bitrate="10M",
        container_rotation=0,
        rotation_degrees=0,
    )
    assert plan.segments is None or len(plan.segments) == 0


def test_abi_v2_empty_cuts_path(monkeypatch):
    """Empty cut set with ABI v2 does not generate segments and preserves legacy decode path."""
    from src.ffmpeg.hdr_color import VideoColorInfo
    dummy_color = VideoColorInfo(
        path="dummy.mp4",
        kind="sdr",
        codec="h264",
        bit_depth=8,
        color_range="tv",
        full_range=False,
        reason="ok",
    )
    monkeypatch.setattr("src.ffmpeg.hdr_color.probe_video_color", lambda *a, **k: dummy_color)
    clip = VideoClip(Path("dummy.mp4"), duration_s=10.0, fps=30.0)
    timeline = VideoTimeline([clip])
    layout = {"cut_regions": []}
    plan = plan_generic_export(
        ffmpeg_exe="ffmpeg",
        input_files=[Path("dummy.mp4")],
        video_timeline=timeline,
        layout=layout,
        render_w=1920,
        render_h=1080,
        target_fps=30.0,
        video_bitrate="10M",
        container_rotation=0,
        rotation_degrees=0,
    )
    assert plan.segments is None or len(plan.segments) == 0


def test_abi_v2_single_cut_path(monkeypatch):
    """ABI v2 with a single cut produces 2 segments with correct ctypes layout."""
    from src.ffmpeg.hdr_color import VideoColorInfo
    from src.ffmpeg.kept_segments import KeptSegment
    dummy_color = VideoColorInfo(
        path="dummy.mp4",
        kind="sdr",
        codec="h264",
        bit_depth=8,
        color_range="tv",
        full_range=False,
        reason="ok",
    )
    monkeypatch.setattr("src.ffmpeg.hdr_color.probe_video_color", lambda *a, **k: dummy_color)
    fake_segments = [
        KeptSegment(path="dummy.mp4", first=0, frames=60, output_first=0, fps=30.0, has_audio=True),
        KeptSegment(path="dummy.mp4", first=120, frames=180, output_first=60, fps=30.0, has_audio=True),
    ]
    monkeypatch.setattr("src.ffmpeg.kept_segments.plan_kept_segments", lambda *a, **k: fake_segments)
    clip = VideoClip(Path("dummy.mp4"), duration_s=10.0, fps=30.0)
    timeline = VideoTimeline([clip])
    layout = {"cut_regions": [[2.0, 4.0]]}
    plan = plan_generic_export(
        ffmpeg_exe="ffmpeg",
        input_files=[Path("dummy.mp4")],
        video_timeline=timeline,
        layout=layout,
        render_w=1920,
        render_h=1080,
        target_fps=30.0,
        video_bitrate="10M",
        container_rotation=0,
        rotation_degrees=0,
    )
    assert plan.segments is not None
    assert len(plan.segments) == 2
    # Verify conversion to ctypes array
    paths = [s.path.encode("utf-8") for s in plan.segments]
    c_segments = (ScHGenericSourceSegment * len(plan.segments))()
    for i, seg in enumerate(plan.segments):
        c_segments[i] = ScHGenericSourceSegment(ctypes.sizeof(ScHGenericSourceSegment), paths[i], seg.first, seg.frames)
        assert c_segments[i].struct_size == 32
        assert c_segments[i].input_path == b"dummy.mp4"
        assert c_segments[i].first_frame == seg.first
        assert c_segments[i].frame_count == seg.frames


def test_abi_v2_multiple_cuts_path(monkeypatch):
    """ABI v2 with multiple cuts produces N segments with valid ctypes structures."""
    from src.ffmpeg.hdr_color import VideoColorInfo
    from src.ffmpeg.kept_segments import KeptSegment
    dummy_color = VideoColorInfo(
        path="dummy.mp4",
        kind="sdr",
        codec="h264",
        bit_depth=8,
        color_range="tv",
        full_range=False,
        reason="ok",
    )
    monkeypatch.setattr("src.ffmpeg.hdr_color.probe_video_color", lambda *a, **k: dummy_color)
    fake_segments = [
        KeptSegment(path="dummy.mp4", first=0, frames=30, output_first=0, fps=30.0, has_audio=True),
        KeptSegment(path="dummy.mp4", first=60, frames=30, output_first=30, fps=30.0, has_audio=True),
        KeptSegment(path="dummy.mp4", first=120, frames=60, output_first=60, fps=30.0, has_audio=True),
    ]
    monkeypatch.setattr("src.ffmpeg.kept_segments.plan_kept_segments", lambda *a, **k: fake_segments)
    clip = VideoClip(Path("dummy.mp4"), duration_s=10.0, fps=30.0)
    timeline = VideoTimeline([clip])
    layout = {"cut_regions": [[1.0, 2.0], [3.0, 4.0]]}
    plan = plan_generic_export(
        ffmpeg_exe="ffmpeg",
        input_files=[Path("dummy.mp4")],
        video_timeline=timeline,
        layout=layout,
        render_w=1920,
        render_h=1080,
        target_fps=30.0,
        video_bitrate="10M",
        container_rotation=0,
        rotation_degrees=0,
    )
    assert plan.segments is not None
    assert len(plan.segments) == 3
    paths = [s.path.encode("utf-8") for s in plan.segments]
    c_segments = (ScHGenericSourceSegment * len(plan.segments))()
    for i, seg in enumerate(plan.segments):
        c_segments[i] = ScHGenericSourceSegment(ctypes.sizeof(ScHGenericSourceSegment), paths[i], seg.first, seg.frames)
        assert c_segments[i].struct_size == 32
        assert c_segments[i].frame_count == seg.frames


def test_abi_v2_multiple_files_path(monkeypatch):
    """ABI v2 with multiple files preserves file paths per segment across files."""
    from src.ffmpeg.hdr_color import VideoColorInfo
    from src.ffmpeg.kept_segments import KeptSegment
    dummy_color = VideoColorInfo(
        path="clip1.mp4",
        kind="sdr",
        codec="h264",
        bit_depth=8,
        color_range="tv",
        full_range=False,
        reason="ok",
    )
    monkeypatch.setattr("src.ffmpeg.hdr_color.probe_video_color", lambda *a, **k: dummy_color)
    fake_segments = [
        KeptSegment(path="clip1.mp4", first=0, frames=150, output_first=0, fps=30.0, has_audio=True),
        KeptSegment(path="clip2.mp4", first=0, frames=150, output_first=150, fps=30.0, has_audio=True),
    ]
    monkeypatch.setattr("src.ffmpeg.kept_segments.plan_kept_segments", lambda *a, **k: fake_segments)
    c1 = VideoClip(Path("clip1.mp4"), duration_s=5.0, fps=30.0)
    c2 = VideoClip(Path("clip2.mp4"), duration_s=5.0, fps=30.0)
    timeline = VideoTimeline([c1, c2])
    layout = {"cut_regions": []}
    plan = plan_generic_export(
        ffmpeg_exe="ffmpeg",
        input_files=[Path("clip1.mp4"), Path("clip2.mp4")],
        video_timeline=timeline,
        layout=layout,
        render_w=1920,
        render_h=1080,
        target_fps=30.0,
        video_bitrate="10M",
        container_rotation=0,
        rotation_degrees=0,
    )
    assert plan.segments is not None
    assert len(plan.segments) == 2
    assert plan.segments[0].path == "clip1.mp4"
    assert plan.segments[1].path == "clip2.mp4"
    paths = [s.path.encode("utf-8") for s in plan.segments]
    c_segments = (ScHGenericSourceSegment * len(plan.segments))()
    for i, seg in enumerate(plan.segments):
        c_segments[i] = ScHGenericSourceSegment(ctypes.sizeof(ScHGenericSourceSegment), paths[i], seg.first, seg.frames)
        assert c_segments[i].struct_size == 32
        assert c_segments[i].input_path == paths[i]


def test_generic_direct2d_prototype_not_activated_by_default(monkeypatch):
    """Verify that experimental Direct2D HUD is not activated by default and production DLL lacks it."""
    from src.ffmpeg.generic_d3d11 import load_generic_dll, enumerate_adapters
    from src.ffmpeg.generic_gpu_hud import generic_gpu_hud_enabled, dll_supports_gpu_hud

    # 1. Environment flag is OFF by default
    monkeypatch.delenv("SC_H_GENERIC_GPU_HUD", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_GPU_HUD", raising=False)
    assert generic_gpu_hud_enabled() is False

    # 2. Production DLL does not expose Direct2D HUD entrypoints
    lib = load_generic_dll()
    assert dll_supports_gpu_hud(lib) is False
    assert not hasattr(lib, "sc_h_generic_hud_is_supported")

    # 3. Adapter probe confirms gpu_hud_ok is False
    adapters = enumerate_adapters()
    assert len(adapters) > 0
    for a in adapters:
        assert a.gpu_hud_ok is False



