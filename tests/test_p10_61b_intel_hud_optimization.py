"""Unit & regression tests for P10.61B Intel Native HUD performance optimizations."""
from __future__ import annotations

import math
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
from PIL import Image

from src import moving_map
from src.ffmpeg.intel_multirect_planner import PaintBoundsTracker
from src.ffmpeg.intel_native_exporter import _has_any_active_hud_indicator
from src.indicators.helpers import apply_map_opacity
from src.monitoring.intel_periodic_diag import IntelPeriodicDiagnostics
from src.project_preparation import MapRequirement, ProjectMapPreparation, contract


def test_trackup_fast_process_local_and_fallback(monkeypatch):
    monkeypatch.delenv("SC_H_HUD_TRACKUP_FAST", raising=False)
    monkeypatch.delenv("TELEM_HUD_TRACKUP_FAST", raising=False)
    try:
        moving_map.set_trackup_fast_enabled(False)
        assert moving_map._fast_rotate_function() is False
        assert moving_map.probe_trackup_rotate_impl()["implementation"] == "pillow"

        moving_map.set_trackup_fast_enabled(True)
        info = moving_map.probe_trackup_rotate_impl()
        # DLL may be present (native_avx2/native_scalar) or absent (pillow fallback)
        assert info["implementation"] in ("native_avx2", "native_scalar", "pillow")

        # Simulated missing DLL must safely fall back to Pillow with identical pixels
        rng = np.random.default_rng(7)
        arr = rng.integers(0, 256, (182, 182, 4), dtype=np.uint8)
        img = Image.fromarray(arr, "RGBA")
        moving_map.set_trackup_fast_enabled(False)
        ref = moving_map._rotate_track_up_viewport(img, 37.85, 128)

        monkeypatch.setattr(moving_map, "_resolve_trackup_rotate_dll_path", lambda: moving_map.Path("/nonexistent/missing.dll"))
        moving_map.set_trackup_fast_enabled(True)
        assert moving_map._fast_rotate_function() is False
        fb = moving_map._rotate_track_up_viewport(img, 37.85, 128)
        assert np.array_equal(np.asarray(ref), np.asarray(fb))
    finally:
        moving_map.set_trackup_fast_enabled(None)


def test_trackup_native_vs_pillow_bit_exact_when_dll_present(monkeypatch):
    monkeypatch.delenv("SC_H_HUD_TRACKUP_FAST", raising=False)
    monkeypatch.delenv("TELEM_HUD_TRACKUP_FAST", raising=False)
    try:
        moving_map.set_trackup_fast_enabled(True)
        if not moving_map._fast_rotate_function():
            pytest.skip("sc_h_trackup_rotate.dll not present in test environment")

        rng = np.random.default_rng(99)
        for out_sz in (128, 256):
            w_sz = moving_map.track_up_working_size(out_sz)
            arr = rng.integers(0, 256, (w_sz, w_sz, 4), dtype=np.uint8)
            for alpha in (255, 128, 0):
                arr[..., 3] = alpha
                img = Image.fromarray(arr, "RGBA")
                for angle in (0.0, 15.3, 90.0, 134.25, 223.71, 359.99):
                    moving_map.set_trackup_fast_enabled(False)
                    ref = moving_map._rotate_track_up_viewport(img, angle, out_sz)
                    moving_map.set_trackup_fast_enabled(True)
                    nat = moving_map._rotate_track_up_viewport(img, angle, out_sz)
                    diff = int(np.max(np.abs(np.asarray(ref, dtype=np.int16) - np.asarray(nat, dtype=np.int16))))
                    assert diff == 0, f"Mismatch out_sz={out_sz} alpha={alpha} angle={angle} diff={diff}"
    finally:
        moving_map.set_trackup_fast_enabled(None)


def test_apply_map_opacity_lut_bit_exact():
    rng = np.random.default_rng(42)
    arr = rng.integers(0, 256, (96, 96, 4), dtype=np.uint8)
    src = Image.fromarray(arr, "RGBA")
    for raw_op in (0.0, 0.25, 0.8, 1.0, 8.0, 75.0):
        out = apply_map_opacity(src, raw_op)
        op = raw_op / 10.0 if 1.0 < raw_op <= 10.0 else (raw_op / 100.0 if 10.0 < raw_op <= 100.0 else raw_op)
        op = max(0.0, min(1.0, op))
        expected = arr.copy()
        if op < 1.0:
            expected[..., 3] = np.array([int(round(p * op)) for p in range(256)], dtype=np.uint8)[arr[..., 3]]
        assert np.array_equal(np.asarray(out), expected)


def test_map_prepare_schedule_blocked_during_active_export():
    mgr = ProjectMapPreparation()
    req = MapRequirement(key="track_map", style="light_all", provider="osm", tiles=frozenset(), per_consumer={})
    contract.begin_export("test_p10_61b")
    try:
        scheduled = mgr.schedule("sig-during-export", [req])
        assert scheduled is False
        assert mgr.state == "idle"
        assert contract.summary()["violations"] == 0
    finally:
        contract.end_export()


def test_preview_zoom_bucket_blocked_during_export():
    from src.gui.qt._mixins.preview_mixin import PreviewMixin

    class _Dummy(PreviewMixin):
        def __init__(self):
            self.project_ready = True
            self._rendering = True
            self._playing = True
            self.video_path = None
            self._preview_target_w = 900
            self._preview_target_h = 500
            self._preview_dpr = 1.0
            self.prefetch_calls = []

        def _trigger_map_background_prefetch(self, reason: str = "") -> None:
            self.prefetch_calls.append(reason)

    d = _Dummy()
    # Crosses 960px bucket boundary while _rendering=True -> must NOT schedule prefetch
    d.set_preview_target_size(1920, 1080, dpr=1.0)
    assert d.prefetch_calls == []

    # When not rendering and export not active -> bucket crossing schedules prefetch
    d._rendering = False
    d.set_preview_target_size(800, 450, dpr=1.0)
    assert d.prefetch_calls == ["preview_zoom_bucket"]


def test_has_any_active_hud_indicator():
    assert _has_any_active_hud_indicator({}) is False
    assert _has_any_active_hud_indicator({"indicators": {}, "custom_texts": []}) is False
    assert _has_any_active_hud_indicator({
        "indicators": {
            "speed_text": {"enabled": False},
            "track_map": {"enabled": False},
        },
        "custom_texts": [],
    }) is False
    assert _has_any_active_hud_indicator({
        "indicators": {"speed_text": {"enabled": True}},
        "_indicator_availability": {"speed_text": False},
    }) is False
    assert _has_any_active_hud_indicator({
        "indicators": {
            "time_display": {
                "enabled": True,
                "show_date": False, "show_time": False,
                "show_elapsed": False, "show_avg_speed": False,
            }
        }
    }) is False
    assert _has_any_active_hud_indicator({
        "indicators": {"speed_text": {"enabled": True}},
        "_indicator_availability": {"speed_text": True},
    }) is True
    assert _has_any_active_hud_indicator({
        "indicators": {},
        "custom_texts": [{"enabled": True, "text": "GoPro"}],
    }) is True


def test_paint_bounds_tracker_exact_tokens_skip_unchanged():
    tracker = PaintBoundsTracker(2560, 1440)
    b0 = {"static_a": (10, 10, 100, 40), "dyn_b": (500, 500, 200, 200)}
    t0 = {"static_a": b"01234567", "dyn_b": None}
    # Frame 0 always uploads full frame
    assert tracker.observe(b0, policy="COST", tokens=t0) == [(0, 0, 2560, 1440)]
    # Frame 1: static_a unchanged, dyn_b dynamic -> only dyn_b rect uploaded
    rects = tracker.observe(b0, policy="COST", tokens=t0)
    assert len(rects) == 1
    assert rects[0][0] >= 480 and rects[0][1] >= 480
    # Frame 2: static_a token changes -> both uploaded
    t2 = {"static_a": b"abcdefgh", "dyn_b": None}
    rects2 = tracker.observe(b0, policy="COST", tokens=t2)
    assert len(rects2) == 2
    # Frame 3: all static and unchanged -> 0 dirty rects
    t3 = {"static_a": b"abcdefgh", "dyn_b": b"zzzzzzzz"}
    tracker.observe(b0, policy="COST", tokens=t3)
    assert tracker.observe(b0, policy="COST", tokens=t3) == []


def test_intel_periodic_diag_format_and_na_handling():
    diag = IntelPeriodicDiagnostics(interval_s=10.0)
    # No hardware samples yet -> unavailable fields must be N/A
    stats1 = SimpleNamespace(decoded_frames=100, total_upload_hud_ms=200.0, total_blt_ms=250.0, total_sync_ms=3000.0)
    stage1 = SimpleNamespace(frames=100, slot_wait_ms=2100.0)
    line1 = diag.format_tick(
        frames_rendered=100, total_frames=1000, elapsed_s=10.0, window_s=10.0, window_frames=100,
        total_hud_wait_s=0.3, native_stats=stats1, stage_timing=stage1,
    )
    assert "[INTEL DIAG 10s]" in line1
    assert "frame=100/1000" in line1
    assert "interval_fps=10.00" in line1
    assert "hud_wait=3.00ms" in line1
    assert "upload=2.00ms" in line1
    assert "blt=2.50ms" in line1
    assert "sync=30.00ms" in line1
    assert "slot_wait=21.00ms" in line1
    assert "pkg_power=N/A" in line1
    assert "temp=N/A" in line1
    assert "perf_limit_flags=N/A" in line1

    # With IntelPackageSoC power populated -> explicit package label (never GPU-only)
    diag._latest_hw = {
        "cpu_pct": 46.1,
        "gpu_3d": 90.2,
        "gpu_vdbox": 50.0,
        "gpu_vp": 9.5,
        "pkg_power_w": 14.95,
        "pkg_power_label": "IntelPackageSoC",
        "temp_c": 54.0,
        "cpu_freq": 2408.0,
        "cpu_perf": 55.0,
        "perf_limit": 89.0,
        "perf_limit_flags": 2.0,
    }
    stats2 = SimpleNamespace(decoded_frames=200, total_upload_hud_ms=350.0, total_blt_ms=450.0, total_sync_ms=5800.0)
    stage2 = SimpleNamespace(frames=200, slot_wait_ms=4000.0)
    line2 = diag.format_tick(
        frames_rendered=200, total_frames=1000, elapsed_s=20.0, window_s=10.0, window_frames=100,
        total_hud_wait_s=0.4, native_stats=stats2, stage_timing=stage2,
    )
    assert "hud_wait=1.00ms" in line2
    assert "upload=1.50ms" in line2
    assert "sync=28.00ms" in line2
    assert "slot_wait=19.00ms" in line2
    assert "pkg_power=14.95W(IntelPackageSoC)" in line2
    assert "perf_limit_flags=2" in line2
