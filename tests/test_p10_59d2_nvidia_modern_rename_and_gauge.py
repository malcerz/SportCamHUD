"""P10.59D2 regression tests: NVIDIA Modern SC_H rename, Pascal interop, and speedometer geometry."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import runtime_paths as rp
from src.ffmpeg import nvidia_config as nc
from src.ffmpeg.generic_gpu_hud import gauge_needle_style
from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators, upload_gauge_needle_styles_to_native
from src.indicators.gauge import (
    resolve_gauge_marker_outline_px,
    resolve_gauge_marker_radius_px,
    resolve_gauge_needle_render_widths_px,
)

ROOT = Path(__file__).resolve().parents[1]
MODERN_DLL = ROOT / "runtime/nvidia/bin/sc_h_nvenc_native.dll"
PASCAL_DLL = ROOT / "runtime/nvidia/bin/sc_h_nvenc_p400.dll"

MODERN_36_EXPORTS = (
    "sc_h_nvenc_add_font",
    "sc_h_nvenc_cancel",
    "sc_h_nvenc_close_video",
    "sc_h_nvenc_configure",
    "sc_h_nvenc_create",
    "sc_h_nvenc_debug_alpha_probe",
    "sc_h_nvenc_debug_composite_frame",
    "sc_h_nvenc_destroy",
    "sc_h_nvenc_export_compression_csv",
    "sc_h_nvenc_get_adapter_info",
    "sc_h_nvenc_get_color_caps",
    "sc_h_nvenc_get_color_info",
    "sc_h_nvenc_get_compression_stats",
    "sc_h_nvenc_get_map_cache_stats",
    "sc_h_nvenc_get_progress",
    "sc_h_nvenc_get_stats",
    "sc_h_nvenc_get_stream_caps",
    "sc_h_nvenc_metric_values_version",
    "sc_h_nvenc_open_video",
    "sc_h_nvenc_poll_preview_frame",
    "sc_h_nvenc_preload_map_tile",
    "sc_h_nvenc_render_hud_frame_to_buffer",
    "sc_h_nvenc_render_hud_frame_to_file",
    "sc_h_nvenc_set_chart_samples",
    "sc_h_nvenc_set_chart_static",
    "sc_h_nvenc_set_color_config",
    "sc_h_nvenc_set_gauge_needle_style",
    "sc_h_nvenc_set_hud_rotation",
    "sc_h_nvenc_set_indicators",
    "sc_h_nvenc_set_map_route",
    "sc_h_nvenc_set_preview_tap",
    "sc_h_nvenc_set_stream_config",
    "sc_h_nvenc_set_telemetry",
    "sc_h_nvenc_set_video_sequence",
    "sc_h_nvenc_start_export",
    "sc_h_nvenc_wait_completion",
)


def _read_pe_exports(dll_path: Path) -> set[str]:
    import struct
    data = dll_path.read_bytes()
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    assert data[pe_off:pe_off + 4] == b"PE\0\0"
    num_sections = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt_off = pe_off + 24
    magic = struct.unpack_from("<H", data, opt_off)[0]
    exp_rva, _ = struct.unpack_from("<II", data, opt_off + (112 if magic == 0x20B else 96))
    sec_off = opt_off + opt_size
    sections = []
    for i in range(num_sections):
        s_off = sec_off + i * 40
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", data, s_off + 8)
        sections.append((vaddr, max(vsize, rsize), rptr))

    def rva_to_off(rva: int) -> int:
        for va, span, rp in sections:
            if va <= rva < va + span:
                return rp + (rva - va)
        raise ValueError(f"Unmapped RVA 0x{rva:x}")

    exp_off = rva_to_off(exp_rva)
    _, _, _, _, _, _, num_names, _, names_rva = struct.unpack_from("<IIIIIIIII", data, exp_off)
    names_off = rva_to_off(names_rva)
    exports = set()
    for i in range(num_names):
        name_rva = struct.unpack_from("<I", data, names_off + i * 4)[0]
        no = rva_to_off(name_rva)
        end = data.index(b"\0", no)
        exports.add(data[no:end].decode("ascii"))
    return exports


def test_modern_dll_has_all_36_sc_h_exports_and_no_legacy_telem_exports():
    if not MODERN_DLL.is_file():
        pytest.skip("Modern DLL not built/provisioned")
    exports = _read_pe_exports(MODERN_DLL)
    assert len(exports) == 36
    assert exports == set(MODERN_36_EXPORTS)
    assert not any(n.startswith("telem_nvenc_") for n in exports)


def test_pascal_dll_exports_32_sc_h_symbols_and_no_legacy_telem():
    if not PASCAL_DLL.is_file():
        pytest.skip("Pascal DLL not provisioned")
    exports = _read_pe_exports(PASCAL_DLL)
    assert len(exports) == 32
    assert not any(n.startswith("telem_nvenc_") for n in exports)
    dll = nc.load_native_pipeline(PASCAL_DLL)
    assert dll.sc_h_nvenc_get_color_caps() == 0xDF
    assert hasattr(dll, "sc_h_nvenc_create")
    assert hasattr(dll, "sc_h_nvenc_set_gauge_needle_style")
    assert not hasattr(dll, "sc_h_nvenc_get_stream_caps")


def test_cross_variant_dll_mismatch_is_rejected_without_loading(tmp_path):
    if not (MODERN_DLL.is_file() and PASCAL_DLL.is_file()):
        pytest.skip("Modern or Pascal DLL missing")
    code = """
import pathlib, sys
from src.ffmpeg.nvidia_config import load_native_pipeline
load_native_pipeline(sys.argv[1])
"""
    fake_modern = tmp_path / "sc_h_nvenc_native.dll"
    shutil.copy2(PASCAL_DLL, fake_modern)
    r1 = subprocess.run([sys.executable, "-c", code, str(fake_modern)], cwd=str(ROOT), capture_output=True, text=True)
    assert r1.returncode != 0
    assert "sc_h_nvenc" in (r1.stderr + r1.stdout)

    fake_pascal = tmp_path / "sc_h_nvenc_p400.dll"
    shutil.copy2(MODERN_DLL, fake_pascal)
    r2 = subprocess.run([sys.executable, "-c", code, str(fake_pascal)], cwd=str(ROOT), capture_output=True, text=True)
    assert r2.returncode != 0
    assert "Pascal" in (r2.stderr + r2.stdout)


def test_sc_h_env_priority_and_telem_fallback(monkeypatch, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "sc_h_nvenc_native.dll").write_bytes(b"m")
    (bin_dir / "sc_h_nvenc_p400.dll").write_bytes(b"p")
    monkeypatch.setattr(rp, "get_nvidia_runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(rp, "detect_nvidia_gpus", lambda refresh=False: [rp.NvidiaGpuInfo("RTX 5070 Ti", (12, 0), "test")])
    for var in ("SC_H_NVENC_VARIANT", "TELEM_NVENC_VARIANT", "SC_H_NVENC_DLL_OVERRIDE", "TELEM_NVENC_DLL_OVERRIDE"):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setenv("TELEM_NVENC_VARIANT", "p400")
    assert rp.get_nvidia_native_dll().name == "sc_h_nvenc_p400.dll"

    monkeypatch.setenv("SC_H_NVENC_VARIANT", "modern")
    assert rp.get_nvidia_native_dll().name == "sc_h_nvenc_native.dll"


def test_speed_gauge_unified_geometry_helpers_match_pillow_across_resolutions():
    cfg = {
        "form": "gauge", "enabled": True, "x": 50.0, "y": 85.0, "size": 15.0,
        "needle_width": 2, "needle_tip_width": 1,
        "show_marker": True, "marker_size": 7, "marker_color": "#FF0000",
    }
    assert resolve_gauge_marker_radius_px(7, 540) == 7.0
    assert resolve_gauge_marker_radius_px(7, 2160) == 28.0
    assert resolve_gauge_marker_outline_px(540) == 1.0
    assert resolve_gauge_marker_outline_px(2160) == 4.0

    for min_dim, expected_r, expected_base, expected_tip in (
        (540, 7.0, 3.0, 2.0),
        (720, 9.0, 4.4, 3.066666666666667),
        (1080, 14.0, 7.2, 5.2),
        (2160, 28.0, 15.6, 11.6),
    ):
        bw, tw = resolve_gauge_needle_render_widths_px(2, 1, min_dim)
        tip, mr, argb = gauge_needle_style(cfg, min_dim)
        assert abs(bw - expected_base) < 1e-9
        assert abs(tw - expected_tip) < 1e-9
        assert abs(tip - expected_tip) < 1e-9
        assert abs(mr - expected_r) < 1e-9
        assert argb == 0xFFFF0000

    # Variant checks: tip=0 sharp, marker=0 when show_marker=False, double-scaling prevented
    assert gauge_needle_style(dict(cfg, show_marker=False), 2160)[1] == 0.0
    assert abs(gauge_needle_style(dict(cfg, needle_tip_width=0), 2160)[0] - 0.0) < 1e-9

    layout = {"global": {}, "indicators": {"speed_text": cfg}}
    inds = build_canonical_indicators(layout, {"speed_text": (0.0, 35.0)}, canvas_w=3840, canvas_h=2160)
    speed_desc = next(d for d in inds if d.key == b"speed_text")
    assert abs(speed_desc.style.gauge.needle_width - 15.6) < 1e-5

    sent = []
    modern_dll = SimpleNamespace(sc_h_nvenc_set_gauge_needle_style=lambda h, k, tip, mr, c: sent.append(("modern", k, tip, mr, c)) or 1)
    pascal_dll = SimpleNamespace(sc_h_nvenc_set_gauge_needle_style=lambda h, k, tip, mr, c: sent.append(("pascal", k, tip, mr, c)) or 1)
    assert upload_gauge_needle_styles_to_native(modern_dll, object(), layout, inds) == 1
    assert upload_gauge_needle_styles_to_native(pascal_dll, object(), layout, inds) == 1
    assert sent[0][0] == "modern" and sent[1][0] == "pascal"
    assert abs(sent[0][2] - 11.6) < 1e-5 and sent[0][3] == 28.0
    assert abs(sent[1][2] - 11.6) < 1e-5 and sent[1][3] == 28.0
