"""P10.59E1 / P10.59E1a validation tests: Intel Native SC_H rename, ABI, env priority, and gauge geometry."""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DLL_PATH = ROOT / "runtime" / "intel" / "bin" / "sc_h_intel_native.dll"
SRC_DIR = ROOT / "src" / "native" / "intel" / "d3d11_intel_pipeline"


def _pefile():
    """PE checks are a release gate: a missing pefile fails these tests, never skips them,
    while every other test of this module still collects (P10.59E3)."""
    try:
        import pefile
    except ImportError:
        pytest.fail("pefile is required for the PE export/import checks: py -m pip install -e .[dev]")
    return pefile

EXPECTED_38_EXPORTS = {
    "intel_d3d11_benchmark_staging_base_path",
    "intel_d3d11_vp_cleanup",
    "intel_d3d11_vp_composite_frame",
    "intel_d3d11_vp_get_output_frame",
    "intel_d3d11_vp_get_preview_frame",
    "intel_d3d11_vp_get_shared_handle",
    "intel_d3d11_vp_init",
    "intel_d3d11_vp_init_ex",
    "intel_d3d11_vp_release_preview",
    "intel_native_configure_vbr",
    "intel_native_get_color_caps",
    "intel_native_get_color_info",
    "intel_native_get_encoder_info",
    "intel_native_get_output_size",
    "intel_native_get_preview_bgra",
    "intel_native_measure_consumer_capacity",
    "intel_native_measure_encoder_capacity",
    "intel_native_measure_encoder_capacity_ex",
    "intel_native_measure_hud_path",
    "intel_native_measure_producer_capacity",
    "intel_native_measure_production_base_path",
    "intel_native_measure_vp_timing",
    "intel_native_pipeline_cancel",
    "intel_native_pipeline_dump_timeline",
    "intel_native_pipeline_finish",
    "intel_native_pipeline_get_stage_timing",
    "intel_native_pipeline_get_stats",
    "intel_native_pipeline_init",
    "intel_native_pipeline_init_multi",
    "intel_native_pipeline_init_multi_ex",
    "intel_native_pipeline_step",
    "intel_native_pipeline_step_regions",
    "intel_native_query_capabilities",
    "intel_native_sdr_test_composite",
    "intel_native_set_color_config",
    "intel_native_set_output_size",
    "intel_native_validate_subrect_addressing",
    "intel_preview_p010_to_bgra",
}


def test_source_renamed_and_no_legacy_getenv():
    assert (SRC_DIR / "sc_h_intel_native.c").is_file()
    assert (SRC_DIR / "sc_h_intel_env.h").is_file()
    assert not (SRC_DIR / "telem_intel_native.c").exists()
    c_src = (SRC_DIR / "sc_h_intel_native.c").read_text(encoding="utf-8")
    assert "getenv(" not in c_src
    assert 'sc_h_intel_env("' in c_src or 'sc_h_intel_env_bool("' in c_src


def test_dll_exports_38_plus_4_and_abi_structs():
    if not DLL_PATH.is_file():
        pytest.skip("Intel native DLL not present")
    pefile = _pefile()
    pe = pefile.PE(str(DLL_PATH), fast_load=True)
    pe.parse_data_directories(directories=[
        pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"],
        pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
    ])
    exports = {e.name.decode("utf-8") for e in pe.DIRECTORY_ENTRY_EXPORT.symbols if e.name}
    assert not any(n.startswith("telem_") for n in exports)
    assert exports == EXPECTED_38_EXPORTS
    assert len(exports) == 38
    imports = {imp.dll.decode("utf-8").lower() for imp in pe.DIRECTORY_ENTRY_IMPORT}
    assert {"avcodec-63.dll", "avformat-63.dll", "avutil-61.dll", "d3d11.dll", "dxgi.dll"}.issubset(imports)
    assert "libwinpthread-1.dll" not in imports

    from src.ffmpeg.intel_color import IntelColorConfig, IntelColorInfo
    from src.ffmpeg.intel_native_exporter import (
        IntelStageTiming,
        _load_native_intel_dll,
    )
    lib = _load_native_intel_dll()
    assert lib.intel_native_get_color_caps() == 0xFF
    assert ctypes.sizeof(IntelStageTiming) == 80
    assert ctypes.sizeof(IntelColorConfig) == 32
    assert ctypes.sizeof(IntelColorInfo) == 64


def test_native_win32_env_priority_and_child_inheritance():
    if not DLL_PATH.is_file():
        pytest.skip("Intel native DLL not present")
    code = r"""
import ctypes, os
from src.runtime_paths import activate_vendor_dll_directory, get_intel_native_dll
activate_vendor_dll_directory("intel")
lib = ctypes.CDLL(str(get_intel_native_dll()))
lib.intel_d3d11_vp_init()
lib.intel_d3d11_vp_cleanup()
"""
    # Smoke-verify clean child process inheritance with SC_H_* overriding TELEM_*
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env["SC_H_INTEL_DUAL_DEVICE"] = "0"
    env["TELEM_INTEL_DUAL_DEVICE"] = "1"
    env["SC_H_INTEL_VP_RING_DEPTH"] = "4"
    env["TELEM_INTEL_VP_RING_DEPTH"] = "8"
    r = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_python_env_priority_empty_zero_false(monkeypatch, tmp_path):
    import src.runtime_paths as rp
    from src.ffmpeg.intel_config import get_intel_hud_multirect, get_intel_vp_ring
    from src.sc_h_env import sc_h_env, sc_h_sync_legacy_env

    for k in ("SC_H_INTEL_HUD_MULTIRECT", "TELEM_INTEL_HUD_MULTIRECT",
              "SC_H_INTEL_VP_RING_DEPTH", "TELEM_INTEL_VP_RING_DEPTH",
              "SC_H_INTEL_NATIVE_DLL", "TELEM_INTEL_NATIVE_DLL"):
        monkeypatch.delenv(k, raising=False)

    assert sc_h_env("INTEL_HUD_MULTIRECT") is None
    assert get_intel_hud_multirect() is True

    monkeypatch.setenv("TELEM_INTEL_HUD_MULTIRECT", "0")
    assert get_intel_hud_multirect() is False

    # SC_H="" overrides TELEM="0" and resolves to default (True) in get_intel_hud_multirect
    monkeypatch.setenv("SC_H_INTEL_HUD_MULTIRECT", "")
    monkeypatch.setenv("TELEM_INTEL_HUD_MULTIRECT", "0")
    assert sc_h_env("INTEL_HUD_MULTIRECT") == ""
    assert get_intel_hud_multirect() is True

    monkeypatch.setenv("SC_H_INTEL_HUD_MULTIRECT", "1")
    monkeypatch.setenv("TELEM_INTEL_HUD_MULTIRECT", "0")
    assert get_intel_hud_multirect() is True

    monkeypatch.setenv("SC_H_INTEL_HUD_MULTIRECT", "false")
    monkeypatch.setenv("TELEM_INTEL_HUD_MULTIRECT", "1")
    assert get_intel_hud_multirect() is False

    monkeypatch.setenv("TELEM_INTEL_VP_RING_DEPTH", "6")
    assert get_intel_vp_ring() == 6
    monkeypatch.setenv("SC_H_INTEL_VP_RING_DEPTH", "3")
    assert get_intel_vp_ring() == 3

    # Compatibility sync layer for Generic D3D11 remains active
    synced = sc_h_sync_legacy_env({"SC_H_GENERIC_GPU_HUD": "0", "TELEM_GENERIC_GPU_HUD": "1"})
    assert synced["TELEM_GENERIC_GPU_HUD"] == "0"

    fake_dll = tmp_path / "sc_h_intel_native.dll"
    fake_dll.write_bytes(b"stub")
    monkeypatch.setenv("SC_H_INTEL_NATIVE_DLL", str(fake_dll))
    assert rp.get_intel_native_dll() == fake_dll


def test_speedometer_marker_and_needle_geometry_parity():
    from src.indicators.gauge import (
        resolve_gauge_marker_outline_px,
        resolve_gauge_marker_radius_px,
        resolve_gauge_needle_render_widths_px,
    )
    # Expected inner red marker fill diameter for marker_size=7: 2*(radius - outline)
    # 540p: 2*(7 - 1) = 12 px, 720p: 2*(9 - 1) = 16 px, 1080p: 2*(14 - 2) = 24 px, 4K: 2*(28 - 4) = 48 px
    for min_dim, exp_r, exp_outline, exp_fill_d in (
        (540, 7, 1, 12),
        (720, 9, 1, 16),
        (1080, 14, 2, 24),
        (2160, 28, 4, 48),
    ):
        r = resolve_gauge_marker_radius_px(7, min_dim)
        ol = resolve_gauge_marker_outline_px(min_dim)
        assert r == exp_r
        assert ol == exp_outline
        assert 2 * (r - ol) == exp_fill_d

    assert resolve_gauge_marker_radius_px(0, 2160) == 0
    assert resolve_gauge_marker_radius_px(3, 2160) < resolve_gauge_marker_radius_px(7, 2160) < resolve_gauge_marker_radius_px(12, 2160)
    bw0, tw0 = resolve_gauge_needle_render_widths_px(2, 0, 2160)
    bw1, tw1 = resolve_gauge_needle_render_widths_px(2, 1, 2160)
    bw4, tw4 = resolve_gauge_needle_render_widths_px(2, 4, 2160)
    assert bw0 == bw1 == bw4 > 0
    assert tw0 == 0.0 and 0.0 < tw1 < tw4


def test_legacy_telem_intel_native_dll_forbidden_by_dist_check():
    sys.path.insert(0, str(ROOT / "tools"))
    import runtime_dist_check as rdc
    assert "telem_intel_native.dll" in rdc.LEGACY_FORBIDDEN_FILENAMES
    assert rdc.INTEL_DLL == "intel/bin/sc_h_intel_native.dll"
