"""P10.59D3 regression tests: NVIDIA Pascal SC_H rename, Modern/Pascal isolation, and gauge geometry."""
from __future__ import annotations

import ctypes
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from src import runtime_paths as rp
from src.ffmpeg import nvidia_config as nc
from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators, upload_gauge_needle_styles_to_native

ROOT = Path(__file__).resolve().parents[1]
MODERN_DLL = ROOT / "runtime/nvidia/bin/sc_h_nvenc_native.dll"
PASCAL_DLL = ROOT / "runtime/nvidia/bin/sc_h_nvenc_p400.dll"

PASCAL_32_EXPORTS = (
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
    "sc_h_nvenc_set_telemetry",
    "sc_h_nvenc_set_video_sequence",
    "sc_h_nvenc_start_export",
    "sc_h_nvenc_wait_completion",
)


def _read_pe_exports(dll_path: Path) -> set[str]:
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
        for va, span, rp_off in sections:
            if va <= rva < va + span:
                return rp_off + (rva - va)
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


def test_pascal_dll_has_exact_32_sc_h_exports_and_0xdf_caps():
    if not PASCAL_DLL.is_file():
        pytest.skip("Pascal DLL not built/provisioned")
    exports = _read_pe_exports(PASCAL_DLL)
    assert len(exports) == 32
    assert exports == set(PASCAL_32_EXPORTS)
    assert not any(n.startswith("telem_nvenc_") for n in exports)

    dll = nc.load_native_pipeline(PASCAL_DLL)
    assert dll._sc_h_variant == "pascal"
    assert dll._sc_h_frame_state_size == 648
    assert nc.native_color_caps(dll) == 0xDF
    assert nc.native_stream_caps(dll) == 0
    assert nc.resolve_native_stream_transport(dll, PASCAL_DLL, {"codec": 0, "preset_p1_to_p7": 3}) == (False, 0)


def test_pascal_and_modern_cross_swap_and_stride_checks(tmp_path):
    if not (MODERN_DLL.is_file() and PASCAL_DLL.is_file()):
        pytest.skip("Modern or Pascal DLL missing")

    code = """
import sys
from src.ffmpeg.nvidia_config import load_native_pipeline
load_native_pipeline(sys.argv[1])
"""
    fake_modern = tmp_path / "sc_h_nvenc_native.dll"
    shutil.copy2(PASCAL_DLL, fake_modern)
    r1 = subprocess.run([sys.executable, "-c", code, str(fake_modern)], cwd=str(ROOT), capture_output=True, text=True)
    assert r1.returncode != 0
    assert "Modern" in (r1.stderr + r1.stdout)

    fake_pascal = tmp_path / "sc_h_nvenc_p400.dll"
    shutil.copy2(MODERN_DLL, fake_pascal)
    r2 = subprocess.run([sys.executable, "-c", code, str(fake_pascal)], cwd=str(ROOT), capture_output=True, text=True)
    assert r2.returncode != 0
    assert "Pascal" in (r2.stderr + r2.stdout)

    # Verify telemetry stride for loaded Pascal DLL is 648 B vs 656 B for Modern
    pascal_dll = nc.load_native_pipeline(PASCAL_DLL)
    states = (nc.ScHFrameState * 3)()
    states[1].frame_index = 42
    packed = nc.telemetry_array_for_dll(pascal_dll, states, 3)
    assert ctypes.sizeof(packed) == 3 * 648
    assert int.from_bytes(bytes(packed)[648:652], "little") == 42

    modern_dll = nc.load_native_pipeline(MODERN_DLL)
    assert nc.telemetry_array_for_dll(modern_dll, states, 3) is states


def test_pascal_speedometer_scaled_marker_and_needle_geometry():
    if not PASCAL_DLL.is_file():
        pytest.skip("Pascal DLL not built/provisioned")
    if not rp.detect_nvidia_gpus():
        pytest.skip("No NVIDIA GPU detected")

    dll = nc.load_native_pipeline(PASCAL_DLL)
    base_cfg = dict(json.loads((ROOT / "def_layout.json").read_text(encoding="utf-8"))["indicators"]["speed_text"])
    base_cfg.update(max_val=35.0, auto_scale=False, shadow_enabled=False, show_value=False)

    def render_dot_solid_diameter(cfg: dict, w: int, h: int, speed_kmh: float = 20.0) -> int:
        layout = {"version": 6, "global": {"font": "Arial"}, "indicators": {"speed_text": dict(cfg)}}
        handle = dll.sc_h_nvenc_create()
        assert handle
        try:
            nv_cfg = nc.ScHNvencConfig()
            nv_cfg.width = w
            nv_cfg.height = h
            nv_cfg.fps_num = 30000
            nv_cfg.fps_den = 1001
            nv_cfg.ring_size = 2
            nv_cfg.bit_depth = 8
            nv_cfg.preset_p1_to_p7 = 3
            nv_cfg.tuning_info = 1
            nv_cfg.encoder_config.codec = 0
            nv_cfg.encoder_config.quality_mode = 1
            nv_cfg.encoder_config.bit_depth = 8
            assert dll.sc_h_nvenc_configure(handle, ctypes.byref(nv_cfg)) == 1
            inds = build_canonical_indicators(layout, {"speed_text": (0.0, 35.0)}, canvas_w=w, canvas_h=h)
            assert upload_gauge_needle_styles_to_native(dll, handle, layout, inds, min_dim=min(w, h)) == 1
            arr = (nc.ScHIndicatorDesc * len(inds))(*inds)
            assert dll.sc_h_nvenc_set_indicators(handle, arr, len(inds)) == 1
            st = (nc.ScHFrameState * 1)()
            st[0].frame_index = 0
            st[0].speed_kmh = float(speed_kmh)
            st[0].speed_str = f"{speed_kmh:.1f}".encode("ascii")
            assert dll.sc_h_nvenc_set_telemetry(handle, nc.telemetry_array_for_dll(dll, st, 1), 1) == 1

            buf = (ctypes.c_uint8 * (w * h * 4))()
            ow, oh, op = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
            assert dll.sc_h_nvenc_render_hud_frame_to_buffer(
                handle, 0, buf, len(buf), ctypes.byref(ow), ctypes.byref(oh), ctypes.byref(op)
            ) == 1
            raw = np.frombuffer(buf, dtype=np.uint8, count=oh.value * op.value).reshape(oh.value, op.value // 4, 4)[:, :ow.value, :]
            d = inds[0]
            tx, ty, tw = int(round(d.style.gauge.tile_x)), int(round(d.style.gauge.tile_y)), int(round(d.width))
            canvas = np.zeros((max(oh.value, ty + tw), max(ow.value, tx + tw), 4), dtype=np.uint8)
            canvas[:oh.value, :ow.value, :] = raw
            crop = canvas[ty:ty + tw, tx:tx + tw, :]
            cy = crop.shape[0] // 2
            cx = crop.shape[1] // 2
            row = crop[cy, :, :]  # BGRA premultiplied
            xs = np.nonzero((row[:, 2] > 200) & (row[:, 1] < 50) & (row[:, 3] > 200))[0]
            xs = xs[np.abs(xs - cx) < 60]
            return int(xs.max() - xs.min() + 1) if len(xs) else 0
        finally:
            dll.sc_h_nvenc_destroy(handle)

    assert render_dot_solid_diameter(base_cfg, 960, 540) == 12
    assert render_dot_solid_diameter(base_cfg, 1280, 720) == 16
    assert render_dot_solid_diameter(base_cfg, 1920, 1080) == 24
    assert render_dot_solid_diameter(base_cfg, 3840, 2160) == 48
    assert render_dot_solid_diameter(dict(base_cfg, marker_size=3), 3840, 2160) == 16
    assert render_dot_solid_diameter(dict(base_cfg, marker_size=12), 3840, 2160) == 88
    assert render_dot_solid_diameter(dict(base_cfg, show_marker=False), 3840, 2160) == 0
