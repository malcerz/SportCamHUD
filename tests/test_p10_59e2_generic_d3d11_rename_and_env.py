"""P10.59E2 regression tests: Generic D3D11 SC_H rename, 17 exports, ABI v2, Win32 env precedence, and speedometer parity."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ffmpeg import generic_d3d11 as tg  # noqa: E402
from src.indicators.compositor import compose_overlay  # noqa: E402
from src.indicators.gauge import (  # noqa: E402
    clear_gauge_cache,
    resolve_gauge_marker_radius_px,
    resolve_gauge_needle_render_widths_px,
)

EXPECTED_EXPORTS = sorted([
    "sc_h_generic_debug_composite_still",
    "sc_h_generic_enumerate_adapters",
    "sc_h_generic_get_abi_version",
    "sc_h_generic_get_color_caps",
    "sc_h_generic_get_last_error",
    "sc_h_generic_get_libav_version",
    "sc_h_generic_pipeline_cancel",
    "sc_h_generic_pipeline_finish",
    "sc_h_generic_pipeline_get_stats",
    "sc_h_generic_pipeline_open",
    "sc_h_generic_pipeline_step",
    "sc_h_generic_preview_configure",
    "sc_h_generic_preview_get_stats",
    "sc_h_generic_preview_poll",
    "sc_h_generic_preview_set_enabled",
    "sc_h_generic_probe_encoder",
    "sc_h_generic_verify_libav_abi",
])

FFMPEG_SHA256 = {
    "avcodec-63.dll": "3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358",
    "avformat-63.dll": "7f33dd9bb97061f062fd2459566bca8a1298718e8d00eb262a312581793b88f4",
    "avutil-61.dll": "2a2bb7a1bb0ece9c950176f9339175341466e97fb4b6fddbf7df1a77b0a29dd1",
    "swresample-7.dll": "b44091aa94607a415f479b05ef96826446500d572e4b5830d45bd24e5f22e44d",
    "swscale-10.dll": "5e426dc9c43489c26cbba7891b0e39c6131bbf6caf30c165d52a5485a6b3a556",
}


def _pefile():
    """PE checks are a release gate: a missing pefile fails these tests, never skips them,
    while every other test of this module still collects (P10.59E3)."""
    try:
        import pefile
    except ImportError:
        pytest.fail("pefile is required for the PE export/import checks: py -m pip install -e .[dev]")
    return pefile


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_sc_h_generic_dll_has_exact_17_sc_h_exports_and_abi_v2():
    dll = ROOT / "runtime" / "generic" / "bin" / "sc_h_d3d11_generic.dll"
    assert dll.is_file(), f"Missing {dll}"
    pefile = _pefile()
    pe = pefile.PE(str(dll), fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
    exports = sorted(
        sym.name.decode("ascii")
        for sym in pe.DIRECTORY_ENTRY_EXPORT.symbols
        if sym.name
    )
    pe.close()
    assert exports == EXPECTED_EXPORTS
    assert not any(name.startswith(("tg_", "telem_")) for name in exports)

    # Loaded in a fresh process: RUNTIME_SEPARATION allows one vendor's FFmpeg per process, and an earlier
    # test module (e.g. Intel Native) may already hold runtime/intel/bin/avcodec-63.dll here (P10.59E3).
    probe = (
        "import ctypes, json, sys; "
        f"sys.path.insert(0, {str(ROOT)!r}); "
        "import src.ffmpeg.generic_d3d11 as tg; "
        "lib = tg.load_generic_dll(); "
        "print(json.dumps({'abi': lib.sc_h_generic_get_abi_version(), 'caps': tg.color_caps_of(lib), "
        "'libav': tg.verify_libav_abi(), 'cfg': ctypes.sizeof(tg.ScHGenericPipelineConfig), "
        "'seg': ctypes.sizeof(tg.ScHGenericSourceSegment)}))"
    )
    res = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stdout + res.stderr
    live = json.loads(res.stdout.strip().splitlines()[-1])
    assert live["abi"] == 2
    assert live["caps"] == 0xF
    assert live["libav"].startswith("ABI_OK"), live["libav"]
    assert live["cfg"] == 200
    assert live["seg"] == 32
    assert ctypes.sizeof(tg.ScHGenericPipelineConfig) == 200
    assert ctypes.sizeof(tg.ScHGenericSourceSegment) == 32


def test_ffmpeg_shared_dll_hashes_unchanged():
    manifest_path = ROOT / "runtime" / "generic" / "ffmpeg_runtime_manifest.json"
    assert manifest_path.is_file(), f"Missing {manifest_path}"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_files = manifest.get("files") or {}
    assert set(manifest_files) == set(FFMPEG_SHA256), (
        f"Manifest file set mismatch: {sorted(manifest_files)} != {sorted(FFMPEG_SHA256)}"
    )
    gen_bin = ROOT / "runtime" / "generic" / "bin"
    for name, expected in FFMPEG_SHA256.items():
        meta = manifest_files[name]
        assert meta["sha256"].lower() == expected, f"Manifest SHA-256 drift for {name}"
        p = gen_bin / name
        assert p.is_file(), f"Missing {p}"
        assert p.stat().st_size == int(meta["size"]), f"Size changed for {name}"
        assert _sha256(p) == expected, f"Hash changed for {name}"


def test_legacy_telem_generic_dll_is_rejected_by_loader(tmp_path):
    legacy = tmp_path / "telem_d3d11_generic.dll"
    # Even if a legacy/foreign DLL exists at override path without sc_h_generic_* exports, load_generic_dll rejects it.
    legacy.write_bytes((ROOT / "runtime" / "generic" / "bin" / "sc_h_d3d11_generic.dll").read_bytes())
    # Create a tiny valid PE with no sc_h_generic_* exports by pointing override to sc_h_trackup_rotate.dll
    trackup = ROOT / "runtime" / "generic" / "bin" / "sc_h_trackup_rotate.dll"
    probe = (
        "import os, sys; "
        f"sys.path.insert(0, {str(ROOT)!r}); "
        f"os.environ['SC_H_GENERIC_DLL_OVERRIDE'] = {str(trackup)!r}; "
        "from src.ffmpeg.generic_d3d11 import load_generic_dll; "
        "load_generic_dll()"
    )
    res = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=30)
    assert res.returncode != 0
    assert "sc_h_generic_" in (res.stdout + res.stderr)


@pytest.mark.parametrize(
    ("env_overrides", "expect_dxgi_cap"),
    [
        ({}, True),
        ({"SC_H_GENERIC_TEST_D2D_FAIL": ""}, True),
        ({"SC_H_GENERIC_TEST_D2D_FAIL": "0"}, True),
        ({"SC_H_GENERIC_TEST_D2D_FAIL": "false"}, True),
        ({"SC_H_GENERIC_TEST_D2D_FAIL": "1"}, False),
        ({"TELEM_GENERIC_TEST_D2D_FAIL": "1"}, False),
        ({"SC_H_GENERIC_TEST_D2D_FAIL": "0", "TELEM_GENERIC_TEST_D2D_FAIL": "1"}, True),
        ({"SC_H_GENERIC_TEST_D2D_FAIL": "", "TELEM_GENERIC_TEST_D2D_FAIL": "1"}, True),
        ({"SC_H_GENERIC_TEST_D2D_FAIL": "false", "TELEM_GENERIC_TEST_D2D_FAIL": "1"}, True),
    ],
)
def test_native_win32_env_precedence_and_inheritance(env_overrides, expect_dxgi_cap):
    # Child process inherits ONLY os.environ (no sc_h_sync_dll_env / TELEM mirroring) and C++ reads Win32 GetEnvironmentVariableA directly.
    env = os.environ.copy()
    for k in ("SC_H_GENERIC_TEST_D2D_FAIL", "TELEM_GENERIC_TEST_D2D_FAIL"):
        env.pop(k, None)
    env.update(env_overrides)
    code = (
        "import json, sys; "
        f"sys.path.insert(0, {str(ROOT)!r}); "
        "from src.ffmpeg.generic_d3d11 import enumerate_adapters, SC_H_GENERIC_HUD_CAP_DXGI_DEVICE; "
        "ads = enumerate_adapters(); "
        "print(json.dumps([bool(a.info['gpu_hud_caps'] & SC_H_GENERIC_HUD_CAP_DXGI_DEVICE) for a in ads]))"
    )
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    caps = json.loads(res.stdout.strip().splitlines()[-1])
    assert len(caps) > 0
    assert all(c is expect_dxgi_cap for c in caps)


def test_speedometer_pillow_geometry_marker_size_7():
    layout = json.loads((ROOT / "def_layout.json").read_text(encoding="utf-8"))
    cfg = dict(layout["indicators"]["speed_text"])
    cfg.update(max_val=35.0, auto_scale=False, shadow_enabled=False, show_value=False, marker_size=7, show_marker=True)

    expected_diam = {"540p": 12, "720p": 16, "1080p": 24, "4K": 48}
    for label, (w, h, fp) in [
        ("540p", (960, 540, True)),
        ("720p", (1280, 720, False)),
        ("1080p", (1920, 1080, False)),
        ("4K", (3840, 2160, False)),
    ]:
        clear_gauge_cache()
        cap = {}
        compose_overlay(
            w, h, {"version": 6, "global": {}, "indicators": {"speed_text": dict(cfg)}},
            "", "2026-01-01", "12:00:00", None, 0.0,
            _bboxes={}, gpu_capture_keys={"speed_text"}, gpu_capture=cap,
            fast_preview=fp, reuse_canvas=False,
        )
        arr = np.asarray(cap["speed_text"]["image"])
        ys, xs = np.nonzero((arr[:, :, 0] > 200) & (arr[:, :, 1] < 40) & (arr[:, :, 2] < 40) & (arr[:, :, 3] > 200))
        diam_x = int(xs.max() - xs.min() + 1)
        diam_y = int(ys.max() - ys.min() + 1)
        assert diam_x == expected_diam[label] and diam_y == expected_diam[label]
        assert resolve_gauge_marker_radius_px(7, h) > 0
        base_w, tip_w = resolve_gauge_needle_render_widths_px(2, 1, h)
        assert base_w > tip_w > 0.0

    clear_gauge_cache()
    cap_off = {}
    compose_overlay(
        3840, 2160, {"version": 6, "global": {}, "indicators": {"speed_text": dict(cfg, show_marker=False)}},
        "", "2026-01-01", "12:00:00", None, 0.0,
        _bboxes={}, gpu_capture_keys={"speed_text"}, gpu_capture=cap_off,
        fast_preview=False, reuse_canvas=False,
    )
    arr_off = np.asarray(cap_off["speed_text"]["image"])
    assert int(((arr_off[:, :, 0] > 120) & (arr_off[:, :, 1] < 80) & (arr_off[:, :, 3] > 50)).sum()) == 0


def test_e1a_qp_status_contract_applies_to_generic(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.tabs.render_tab import RenderTab
    from src.render_progress import RenderProgressState, format_render_progress_status

    app = QApplication.instance() or QApplication([])
    assert app is not None
    tab = RenderTab()
    tab._rendering = True
    tab._render_generation_id = 1
    try:
        # Generic without live rate_control hides stale compression_text (P10.59E1a)
        snap_no_rc = RenderProgressState(
            generation_id=1, state="rendering", phase="render", frame=60, total_frames=120,
            fps=25.0, elapsed_s=2.4, compression_text="QP: 99.0", rate_control="",
        )
        assert "QP" not in format_render_progress_status(snap_no_rc)
        tab._on_render_state(snap_no_rc)
        assert "QP" not in tab.lbl_stats.text()
        # When rate_control="VBR" is reported with real QP/rate string, it renders cleanly
        snap_vbr = RenderProgressState(
            generation_id=1, state="rendering", phase="render", frame=60, total_frames=120,
            fps=25.0, elapsed_s=2.4, qp=18.0, avg_qp=17.8,
            compression_text="RC: VBR | QP: 18 | QP avg: 17.8", rate_control="VBR",
        )
        assert "RC: VBR | QP: 18 | QP avg: 17.8" in format_render_progress_status(snap_vbr)
        tab._on_render_state(snap_vbr)
        assert "RC: VBR | QP: 18 | QP avg: 17.8" in tab.lbl_stats.text()
    finally:
        tab.close()
        tab.deleteLater()

