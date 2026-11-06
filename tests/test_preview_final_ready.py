import copy
import hashlib
import json
import pickle
from datetime import datetime, timedelta
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from src.config_paths import default_layout_path, isolate_harness_config
from src.ffmpeg.intel_multirect_planner import PaintBoundsTracker
from src.indicators.compositor import compose_overlay
from src.prepared_hud_frames import PreparedHUDFrameProvider


def test_harness_config_is_a_private_copy(tmp_path, monkeypatch):
    # isolate_harness_config() writes os.environ directly; pre-registering the variable with monkeypatch makes the
    # fixture restore the original state afterwards (previously TELEM_CONFIG_DIR leaked into later tests).
    monkeypatch.setenv("TELEM_CONFIG_DIR", str(tmp_path))
    original = tmp_path / "def_layout.json"
    raw = b'{"global":{"font":"private"}}'
    original.write_bytes(raw)
    directory = isolate_harness_config(["--test-intel-export", "--layout", str(original)], tmp_path)
    monkeypatch.setenv("TELEM_CONFIG_DIR", str(directory))
    private = default_layout_path(tmp_path)
    assert private != original and private.read_bytes() == raw
    private.write_text("{}")
    assert original.read_bytes() == raw


@pytest.mark.parametrize("rot180", [False, True])
def test_paint_regions_cover_top_labels_motion_effects_and_removal(rot180):
    source = json.loads((Path(__file__).parent / "fixtures" / "frozen_layout.json").read_text(encoding="utf-8"))
    cfg = copy.deepcopy(source["indicators"]["alt_text"])
    cfg.update(enabled=True, x=20, y=35, size=30, form="bar", value_position="top",
               shadow_enabled=True, outline_enabled=True, shadow_distance=3, shadow_length=4)
    layout = {"global": {"text_outline": 1}, "indicators": {"alt_text": cfg}}
    tracker = PaintBoundsTracker(640, 360)
    gpu = np.zeros((360, 640, 4), np.uint8)
    for frame in range(300):
        if frame == 100: cfg["x"] += 8
        if frame == 200: cfg["enabled"] = False
        boxes = {}
        img = compose_overlay(640, 360, layout, "C:/Windows/Fonts/arial.ttf", "", "",
                              0, 0, 1000, float(frame % 71), 0, 100,
                              indicator_values={"alt_text": float(frame % 71)},
                              _bboxes=boxes, rot180=rot180)
        current = np.asarray(img)
        for left, top, right, bottom in tracker.observe(boxes):
            gpu[top:bottom, left:right] = current[top:bottom, left:right]
        assert np.array_equal(gpu, current), (frame, boxes)


def test_bad_metadata_falls_back_to_full_and_recovers():
    tracker = PaintBoundsTracker(128, 96)
    assert tracker.observe(None) == [(0, 0, 128, 96)]
    assert tracker.observe({"x": (1, float("nan"), 2, 3)}) == [(0, 0, 128, 96)]
    assert tracker.observe({"x": (1, 1, 2, 3)}) == [(0, 0, 128, 96)]


def test_prepared_provider_prefix_snapshot_and_values():
    from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data, prepared_intel_hud_data
    from tests.test_prepare_on_load_contract import _hud_ctx
    ctx, _ = _hud_ctx()
    data = prepare_intel_hud_data(ctx)
    provider = data["provider"]
    assert prepared_intel_hud_data(dict(ctx, total_frames=100, duration_s=100/ctx["target_fps"])) is data
    assert provider.at_time(1.0) == provider.frame(provider.frame_index(1.0))
    payload = pickle.dumps(provider)
    assert len(payload) < 2000
    restored = pickle.loads(payload)
    for frame in (0, 10, provider.frames//2, provider.frames-1):
        assert restored.frame(frame) == provider.frame(frame)


def test_preview_lean_uses_explicit_smoothing_configuration(monkeypatch):
    from src.gui.telemetry_manager import TelemetryDataManager
    manager = TelemetryDataManager()
    t0 = datetime(2026, 10, 16, 11)
    seen = []
    def prepared(axis, smoothing):
        seen.append((axis, smoothing))
        return [(t0, smoothing), (t0+timedelta(seconds=1), smoothing)]
    monkeypatch.setattr(manager, "_get_lean_roll_samples", prepared)
    value = manager.resolve_value("lean_roll_y", t0+timedelta(seconds=.5),
                                  source="gpmf", indicator_key="lean_indicator",
                                  indicator_config={"axis":"y", "lean_smoothing_s": .9})
    assert value == .9 and seen == [("y", .9)]



def test_prepared_lean_offset_availability_and_native_snapshot():
    from tests.test_prepare_on_load_contract import _hud_ctx
    from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data
    from src.prepared_native_hud import native_states
    layout = {"indicators": {"lean_indicator": {"enabled": True, "form": "lean", "source": "gyro",
              "axis": "y", "lean_smoothing_s": .9, "lean_sync_ms": 500}}}
    ctx, _ = _hud_ctx(layout=layout)
    start = ctx["start_dt_utc"]
    ctx["field_samples"]["lean_timelines"] = {"y_0.90": [(start+timedelta(seconds=i), float(i)) for i in range(11)]}
    data = prepare_intel_hud_data(ctx)
    provider = data["provider"]
    frame = provider.frame(30)
    assert frame["indicator_availability"]["lean_indicator"]
    assert frame["extra_indicators"]["lean_indicator"][0] == pytest.approx(30/ctx["target_fps"]-.5, abs=1e-6)
    restored = pickle.loads(pickle.dumps(provider))
    for index in range(provider.frames):
        assert restored.frame(index) == provider.frame(index)
    states = native_states(restored, 30, 1)
    assert states[0].altitude_m == pytest.approx(provider.frame(30)["alt_value"] or 0)
    assert states[0].timestamp_sec == pytest.approx(30/provider.fps)


def test_amd_and_nvidia_reject_missing_prepared_model_before_loading_dll():
    from src.ffmpeg.amd_native_exporter import export_amd_native_d3d11
    from src.ffmpeg.nvidia_native_exporter import export_nvidia_native_d3d11
    from src.prepared_hud_frames import HUDNotReady
    with pytest.raises(HUDNotReady):
        export_nvidia_native_d3d11(input_files=[], output_file="unused.mp4", layout={}, telemetry=None)
    with pytest.raises(HUDNotReady):
        export_amd_native_d3d11(ffmpeg_exe="", input_files=[], output_file="unused.mp4", duration_s=1,
            video_width=3840, video_height=2160, start_dt_utc=None, tz_offset_hours=0,
            speed_samples=[], track_samples=[], alt_samples=[], font_path="", layout={}, field_samples={})


def test_isolated_preparation_returns_mapped_model_and_exact_worker_records(monkeypatch):
    from tests.test_prepare_on_load_contract import _hud_ctx
    from src.prepared_hud_process import prepare_in_process
    from src.ffmpeg import intel_native_exporter as model
    from src.render_telemetry_cache import RenderTelemetryCache
    monkeypatch.setattr(model, "_HUD_DATA_STORE", {})
    ctx, _ = _hud_ctx()
    data = prepare_in_process(ctx)
    cache = data["provider"].cache
    assert isinstance(cache, RenderTelemetryCache)
    view = cache.worker_view()
    for index in range(cache.frames):
        view.records[index] = cache.record(index)
        assert view.lookup(index) == cache.lookup(index)
        view.records.pop(index)
    assert model.prepared_intel_hud_data(ctx) is data


def test_isolated_model_reads_mapped_input_view_at_correct_offset(tmp_path, monkeypatch):
    from tests.test_prepare_on_load_contract import _hud_ctx
    from src.telemetry_processed_cache import LazySampleList
    from src.prepared_hud_process import prepare_in_process
    from src.ffmpeg import intel_native_exporter as model
    monkeypatch.setattr(model, "_HUD_DATA_STORE", {})
    ctx, _ = _hud_ctx()
    start = ctx["start_dt_utc"].timestamp()
    path = tmp_path / "speed.npy"
    np.save(path, np.array([[start+i, float(i)] for i in range(10)], dtype=np.float64))
    samples = LazySampleList(np.load(path, mmap_mode="r")[1:], tz_aware=False)
    ctx["speed_samples"] = samples
    ctx["field_samples"]["speed_samples"] = samples
    data = prepare_in_process(ctx)
    assert data["provider"].frame(299)["speed_value"] == 9.0


def test_mapped_compass_falls_back_to_gps_and_preserves_zero_degrees():
    from src.render_telemetry_cache import RenderTelemetryCache, RenderTelemetryStatic
    static = RenderTelemetryStatic(heading_keys=("compass",), heading_units={"compass":"deg"},
                                   heading_labels={"compass":"Compass"})
    cache = RenderTelemetryCache(frames=2, fps=30, base_dt=datetime(2026,10,16), tz_offset_hours=0,
        columns={"heading":np.array([45.,0.]),"heading_compass":np.array([np.nan,np.nan])},
        string_tables={}, static=static)
    # Contract (RAPORT_COMPASS_GPMF_SINGLE_PASS...): when a ``heading_compass`` column exists, its NaN gaps stay
    # empty and are never silently replaced by GPS heading; without that column the GPS heading is the fallback.
    legacy = RenderTelemetryCache(frames=2, fps=30, base_dt=datetime(2026,10,16), tz_offset_hours=0,
        columns={"heading":np.array([45.,0.])}, string_tables={}, static=static)
    for index, angle in enumerate((45.,0.)):
        assert legacy.lookup(index)["extra_indicators"]["compass"][0] == angle
        assert cache.lookup(index)["extra_indicators"]["compass"][0] is None
        assert cache.lookup(index)["heading_compass"] is None
        worker = legacy.worker_view()
        worker.records[index] = legacy.record(index)
        assert worker.lookup(index) == legacy.lookup(index)


@pytest.mark.xfail(strict=True, reason="KNOWN PRODUCT INCONSISTENCY: TelemetryFrameCache.lookup (telemetry_precompute.py:211) still "
                   "substitutes GPS heading for a missing heading_compass, while RenderTelemetryCache keeps the gap (None).")
def test_worker_view_keeps_compass_gap_like_main_cache():
    from src.render_telemetry_cache import RenderTelemetryCache, RenderTelemetryStatic
    static = RenderTelemetryStatic(heading_keys=("compass",), heading_units={"compass":"deg"},
                                   heading_labels={"compass":"Compass"})
    cache = RenderTelemetryCache(frames=1, fps=30, base_dt=datetime(2026,10,16), tz_offset_hours=0,
        columns={"heading":np.array([45.]),"heading_compass":np.array([np.nan])}, string_tables={}, static=static)
    worker = cache.worker_view()
    worker.records[0] = cache.record(0)
    assert worker.lookup(0) == cache.lookup(0)


def test_clip_frame_grid_and_retained_view_share_preview_values():
    from tests.test_prepare_on_load_contract import _hud_ctx
    from src.multifile import VideoClip, VideoTimeline
    from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data
    base = datetime(2026,10,16,11)
    timeline = VideoTimeline.from_clips([
        VideoClip(path=Path("a.mp4"), duration_s=.15, fps=10, absolute_start_dt=base),
        VideoClip(path=Path("b.mp4"), duration_s=.25, fps=10, absolute_start_dt=base+timedelta(seconds=5)),
    ], base_dt=base)
    assert timeline.frame_to_absolute(2,10) == base+timedelta(seconds=5)
    ctx, _ = _hud_ctx(video_timeline=timeline, target_fps=10,
        total_frames=sum(timeline.output_frame_counts(10)), start_dt_utc=base)
    ctx["layout"]["cut_regions"] = [(0,.09)]
    data = prepare_intel_hud_data(ctx)
    preview, export = data["provider"], data["export_provider"]
    assert export is not preview
    assert export.columnar_manifest == preview.columnar_manifest
    assert export.frame_index(0) == 0
    assert export.frame(0) == preview.frame(1)
    restored = pickle.loads(pickle.dumps(export))
    for index in range(export.frames):
        assert restored.frame(index) == export.frame(index)
        worker = restored.cache.worker_view()
        worker.records[index] = restored.cache.record(index)
        assert worker.lookup(index) == export.frame(index)
