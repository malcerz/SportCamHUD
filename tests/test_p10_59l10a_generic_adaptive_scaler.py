"""Targeted tests for P10.59L10a per-task Generic D3D11 adaptive scaler selection."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from src.ffmpeg import generic_d3d11 as tg
from src.ffmpeg import generic_d3d11_exporter as gx


def _adapter(vendor_id: int = 0x1002, device_id: int = 0x15E7, name: str = "AMD Radeon (TM) Graphics") -> tg.AdapterCaps:
    info = {
        "is_software": 0,
        "d3d11_ok": 1,
        "p010_planar_views": 1,
        "nv12_planar_views": 1,
        "feature_level": 0xB100,
    }
    return tg.AdapterCaps(
        index=0,
        name=name,
        vendor_id=vendor_id,
        vendor=tg.VENDOR_NAMES.get(vendor_id, "?"),
        device_id=device_id,
        luid="00000000:0000b2f5",
        driver_version="31.0.21925.1001",
        feature_level="11_1",
        info=info,
    )


def test_dimension_scale_factors_orientation_and_aspect_ratio():
    # 4K -> 480p = 4.5x
    m_480 = gx.compute_effective_scale_factors(3840, 2160, 854, 480, rotation=180)
    assert m_480["valid"] and m_480["scaled"]
    assert m_480["max_scale"] == pytest.approx(4.5, abs=0.01)

    # 4K -> 720p = 3.0x
    m_720 = gx.compute_effective_scale_factors(3840, 2160, 1280, 720)
    assert m_720["max_scale"] == pytest.approx(3.0, abs=0.001)

    # 4K -> 1080p = 2.0x
    m_1080 = gx.compute_effective_scale_factors(3840, 2160, 1920, 1080)
    assert m_1080["max_scale"] == pytest.approx(2.0, abs=0.001)

    # 1080p -> 480p = 2.25x (<= 2.5 threshold)
    m_1080_480 = gx.compute_effective_scale_factors(1920, 1080, 854, 480)
    assert m_1080_480["max_scale"] == pytest.approx(2.25, abs=0.001)

    # 4K -> 4K unscaled
    m_4k = gx.compute_effective_scale_factors(3840, 2160, 3840, 2160, rotation=180)
    assert m_4k["valid"] and not m_4k["scaled"]

    # Portrait 9:16 (2160x3840 -> 480x854)
    m_port = gx.compute_effective_scale_factors(2160, 3840, 480, 854, rotation=0)
    assert m_port["max_scale"] == pytest.approx(4.5, abs=0.01)

    # 90-deg rotation swaps effective source orientation before scaling
    m_rot90 = gx.compute_effective_scale_factors(3840, 2160, 1080, 1920, rotation=90)
    assert (m_rot90["eff_src_w"], m_rot90["eff_src_h"]) == (2160, 3840)
    assert m_rot90["max_scale"] == pytest.approx(2.0, abs=0.001)

    # Mismatched aspect ratio (4:3 -> 16:9): uses larger axis reduction (1440/480 = 3.0)
    m_aspect = gx.compute_effective_scale_factors(1920, 1440, 854, 480)
    assert m_aspect["aspect_mismatch"] is True
    assert m_aspect["max_scale"] == pytest.approx(3.0, abs=0.001)


def test_quality_gate_keeps_lanczos_by_default_and_optin_follows_2_5_rule(monkeypatch):
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("SC_H_GENERIC_ALLOW_BILINEAR_ADAPTIVE", raising=False)

    # Production P10.59L10b: 4K -> 480p (4.5x) on tested AMD gfx90c selects box_lanczos;
    # 720p (3.0x), 1080p (2.0x), and 1080p -> 480p (2.25x) keep full lanczos.
    sc, det = gx.resolve_generic_scaler(3840, 2160, 854, 480, vendor_id=0x1002, device_id=0x15E7)
    assert sc == "box_lanczos"
    assert det["mode"] == "adaptive_box_lanczos"
    assert (det["prefilter_w"], det["prefilter_h"]) == (1920, 1080)

    sc_720_def, det_720_def = gx.resolve_generic_scaler(3840, 2160, 1280, 720, vendor_id=0x1002, device_id=0x15E7)
    assert sc_720_def == "lanczos"
    assert det_720_def["mode"] == "adaptive_threshold"

    # Explicit opt-in tests the 2.5 threshold on tested AMD gfx90c
    sc_480, det_480 = gx.resolve_generic_scaler(
        3840, 2160, 854, 480, vendor_id=0x1002, device_id=0x15E7, allow_bilinear_adaptive=True,
    )
    assert sc_480 == "bilinear"
    assert det_480["mode"] == "adaptive_bilinear_optin"

    sc_720, _ = gx.resolve_generic_scaler(
        3840, 2160, 1280, 720, vendor_id=0x1002, device_id=0x15E7, allow_bilinear_adaptive=True,
    )
    assert sc_720 == "bilinear"

    sc_1080, det_1080 = gx.resolve_generic_scaler(
        3840, 2160, 1920, 1080, vendor_id=0x1002, device_id=0x15E7, allow_bilinear_adaptive=True,
    )
    assert sc_1080 == "lanczos"
    assert det_1080["mode"] == "adaptive_threshold"

    # 1080p -> 480p (2.25 <= 2.5) MUST stay lanczos despite "480p" target size
    sc_1080_480, det_1080_480 = gx.resolve_generic_scaler(
        1920, 1080, 854, 480, vendor_id=0x1002, device_id=0x15E7, allow_bilinear_adaptive=True,
    )
    assert sc_1080_480 == "lanczos"
    assert det_1080_480["mode"] == "adaptive_threshold"

    # 4K -> 4K unscaled
    sc_4k, det_4k = gx.resolve_generic_scaler(
        3840, 2160, 3840, 2160, vendor_id=0x1002, device_id=0x15E7, allow_bilinear_adaptive=True,
    )
    assert sc_4k == "unscaled"
    assert det_4k["mode"] == "unscaled"


@pytest.mark.parametrize("vid,did", [
    (0x10DE, 0x2C05),  # NVIDIA GeForce RTX 5070 Ti
    (0x8086, 0x9A49),  # Intel Iris Xe
    (0x8086, 0x46A6),  # Intel Iris Xe (Raptor Lake)
    (0x8086, 0x4690),  # Intel UHD 770
    (0x1002, 0x73FF),  # Other AMD GPU (not tested gfx90c)
])
def test_non_target_gpus_never_receive_adaptive_bilinear(monkeypatch, vid, did):
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_SCALER", raising=False)
    sc, det = gx.resolve_generic_scaler(
        3840, 2160, 854, 480, vendor_id=vid, device_id=did, allow_bilinear_adaptive=True,
    )
    assert sc == "lanczos"
    assert det["mode"] == "default"
    assert det["tested_amd_gfx90c"] is False
    assert det["tested_box_lanczos_gpu"] is False


@pytest.mark.parametrize("vid,did", [
    (0x10DE, 0x1CB3),  # NVIDIA Quadro P400
    (0x8086, 0x4692),  # Intel UHD 730
])
def test_p400_and_uhd730_never_receive_adaptive_bilinear_optin(monkeypatch, vid, did):
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_SCALER", raising=False)
    sc_480, det_480 = gx.resolve_generic_scaler(
        3840, 2160, 854, 480, vendor_id=vid, device_id=did, allow_bilinear_adaptive=True,
    )
    assert sc_480 == "box_lanczos"
    assert det_480["mode"] == "adaptive_box_lanczos"
    assert det_480["tested_amd_gfx90c"] is False
    assert det_480["tested_box_lanczos_gpu"] is True

    sc_720, det_720 = gx.resolve_generic_scaler(
        3840, 2160, 1280, 720, vendor_id=vid, device_id=did, allow_bilinear_adaptive=True,
    )
    assert sc_720 == "lanczos"
    assert det_720["mode"] == "adaptive_threshold"


def test_explicit_env_override_is_preserved(monkeypatch):
    monkeypatch.setenv("SC_H_GENERIC_SCALER", "bilinear")
    sc, det = gx.resolve_generic_scaler(1920, 1080, 854, 480, vendor_id=0x10DE, device_id=0x1CB3)
    assert sc == "bilinear"
    assert det["mode"] == "forced"

    monkeypatch.setenv("SC_H_GENERIC_SCALER", "lanczos")
    sc2, det2 = gx.resolve_generic_scaler(
        3840, 2160, 854, 480, vendor_id=0x1002, device_id=0x15E7, allow_bilinear_adaptive=True,
    )
    assert sc2 == "lanczos"
    assert det2["mode"] == "forced"


def test_scoped_scaler_env_does_not_leak_between_tasks(monkeypatch):
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_SCALER", raising=False)

    # Job 1: bilinear
    with gx._scoped_generic_scaler_env("bilinear"):
        assert os.environ.get("SC_H_GENERIC_SCALER") == "bilinear"
        assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (True, "bilinear")

    # Immediately restored after pipeline_open scope exits
    assert "SC_H_GENERIC_SCALER" not in os.environ
    assert "TELEM_GENERIC_SCALER" not in os.environ
    assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (False, None)

    # Job 2: lanczos
    with gx._scoped_generic_scaler_env("lanczos"):
        assert os.environ.get("SC_H_GENERIC_SCALER") == "lanczos"
        assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (True, "lanczos")

    assert "SC_H_GENERIC_SCALER" not in os.environ
    assert gx._read_win32_env_exact("SC_H_GENERIC_SCALER") == (False, None)

    # Pre-existing explicit env is also preserved across scoped execution
    monkeypatch.setenv("SC_H_GENERIC_SCALER", "lanczos")
    with gx._scoped_generic_scaler_env("bilinear"):
        assert os.environ.get("SC_H_GENERIC_SCALER") == "bilinear"
    assert os.environ.get("SC_H_GENERIC_SCALER") == "lanczos"


def test_plan_generic_export_records_scaler_and_handles_missing_color_dims(monkeypatch):
    import src.ffmpeg.hdr_color as hdr

    monkeypatch.delenv("SC_H_GENERIC_FORCE_CPU", raising=False)
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_SCALER", raising=False)
    monkeypatch.delenv("SC_H_GENERIC_GPU_HUD", raising=False)

    color = SimpleNamespace(
        reason="sdr", is_hlg=False, bit_depth=8, color_range="pc",
        width=3840, height=2160, summary=lambda: "sdr8 3840x2160",
    )
    monkeypatch.setattr(hdr, "probe_video_color", lambda *a, **k: color)
    monkeypatch.setattr(
        tg, "resolve_generic_selection",
        lambda *a, **k: tg.GenericSelection(_adapter(), "hevc_amf", [], "probe passed", False),
    )

    plan_default = gx.plan_generic_export("ffmpeg", ["a.mp4"], None, {}, 854, 480, 29.97, "5M", 180, 180)
    assert plan_default.src_w == 3840 and plan_default.src_h == 2160
    assert plan_default.scaler == "box_lanczos"
    assert plan_default.scaler_detail["mode"] == "adaptive_box_lanczos"

    monkeypatch.setenv("SC_H_GENERIC_SCALER", "auto_bilinear")
    plan_optin = gx.plan_generic_export("ffmpeg", ["a.mp4"], None, {}, 854, 480, 29.97, "5M", 180, 180)
    assert plan_optin.scaler == "bilinear"
    assert plan_optin.scaler_detail["mode"] == "adaptive_bilinear_optin"

    # Mocked color without width/height must still succeed safely
    monkeypatch.delenv("SC_H_GENERIC_SCALER", raising=False)
    color_nodim = SimpleNamespace(reason="sdr", is_hlg=False, bit_depth=8, color_range="tv")
    monkeypatch.setattr(hdr, "probe_video_color", lambda *a, **k: color_nodim)
    plan_nodim = gx.plan_generic_export("ffmpeg", ["a.mp4"], None, {}, 854, 480, 29.97, "5M", 180, 180)
    assert plan_nodim.scaler == "lanczos"
