"""Stress and edge-case testing for export independence from preview map preparation."""

from __future__ import annotations

import io
import subprocess
import time
from datetime import datetime, timedelta, timezone
from PIL import Image

from src.gui.qt._mixins.project_mixin import ProjectMixin
from src.project_preparation import (
    MapConsumer,
    ProjectMapPreparation,
    map_export_gate,
    map_requirements,
)


class _DummySignals:
    class _DummySig:
        def emit(self, *a, **kw):
            pass

    def __init__(self):
        self.sig_map_progress = self._DummySig()
        self.sig_map_status = self._DummySig()
        self.sig_map_ready = self._DummySig()
        self.sig_export_readiness_changed = self._DummySig()
        self.sig_progress = self._DummySig()
        self.sig_compass_prepared = self._DummySig()
        self.sig_map_consent_requested = self._DummySig()


class _TestController(ProjectMixin):
    def __init__(self):
        self.signals = _DummySignals()
        self.project_ready = True
        self._project_loading = False
        self._preview_telemetry_loading = False
        self._preview_target_w = 960
        self._preview_target_h = 540
        self.layout = {
            "indicators": {
                "track_map": {
                    "form": "map",
                    "enabled": True,
                    "map_style": "satellite",
                    "size": 0.2,
                    "zoom": 14,
                    "map_orientation": "north_up",
                }
            }
        }
        t0 = datetime(2026, 11, 2, 14, 55, 8, tzinfo=timezone.utc)
        self.track = [(t0, 50.0, 20.0), (datetime(2026, 11, 2, 14, 56, 8, tzinfo=timezone.utc), 50.01, 20.01)]
        self.video_paths = ["test.mp4"]
        self.fit_path = "test.fit"
        self.gpx_path = None
        self.video_timeline = None
        self.video_duration_s = 60.0
        self._hud_status = ("ready", "")

    def _project_map_gps_track(self):
        return self.track

    def _project_map_export_target(self):
        return "intel", 3840, 2560

    def _project_map_window(self):
        return None

    def _hud_data_readiness(self):
        return self._hud_status


def test_export_runs_while_preview_actively_fetching(tmp_path, monkeypatch):
    """Confirm export can start and is READY when export tiles are present,
    even while preview is actively fetching or resizing.
    """
    from src import export_paths as ep
    monkeypatch.setattr(ep, "load_map_tile_cache_dir", lambda: tmp_path / "cache")
    from src.integrations import credential_store as creds
    monkeypatch.setattr(creds, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations import esri as esri_module
    monkeypatch.setattr(esri_module, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations.esri import esri_client, get_esri_user_context
    esri_client._validated_key = "fake_esri_key"

    ctrl = _TestController()
    mgr = ProjectMapPreparation.instance()
    mgr.cancel()

    # Pre-populate export tiles
    reqs_export = map_requirements(ctrl.layout, ctrl.track, [MapConsumer("export:intel", 2560)])
    export_tiles = reqs_export[0].tiles

    buf = io.BytesIO()
    Image.new("RGB", (1, 1), color=(100, 150, 200)).save(buf, "PNG")
    valid_png = buf.getvalue()

    from src.moving_map import get_shared_tile_cache
    cache = get_shared_tile_cache()
    uctx = get_esri_user_context()
    t_now = time.time()
    for z, x, y in export_tiles:
        cache.put(z, x, y, "satellite", valid_png, user_context=uctx,
                  cached_at=t_now, expires_at=t_now + 3600)

    # Export gate is fully satisfied
    gate_ok, _, _ = map_export_gate(ctrl.layout, ctrl.track, "intel", 3840, hud_w=2560)
    assert gate_ok is True

    # Simulate preview actively fetching in background (mgr.state == 'preparing')
    mgr.state = "preparing"
    mgr.required = 100
    mgr.prepared = 15
    mgr.signature = ("fake_preview_sig", 123)

    # 1. Verify export readiness is immediately ready
    state, reason = ctrl.export_readiness_state()
    assert state == "ready", f"Expected ready, got {state}: {reason}"
    assert ctrl.export_readiness()[0] is True

    # 2. Verify export remains blocked if export tiles are missing
    cache.clear()
    state, reason = ctrl.export_readiness_state()
    assert state == "preparing"
    assert "przygotowanie mapy" in reason
    assert ctrl.export_readiness()[0] is False


def test_multiple_export_readiness_calls_idempotent(tmp_path, monkeypatch):
    """Confirm multiple consecutive calls to export_readiness_state
    do NOT initiate new, redundant generations of map preparation.
    """
    from src import export_paths as ep
    monkeypatch.setattr(ep, "load_map_tile_cache_dir", lambda: tmp_path / "cache")
    from src.integrations import credential_store as creds
    monkeypatch.setattr(creds, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations import esri as esri_module
    monkeypatch.setattr(esri_module, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations.esri import esri_client, get_esri_user_context
    esri_client._validated_key = "fake_esri_key"

    ctrl = _TestController()
    mgr = ProjectMapPreparation.instance()
    mgr.cancel()

    # Pre-populate export tiles
    reqs_export = map_requirements(ctrl.layout, ctrl.track, [MapConsumer("export:intel", 2560)])
    export_tiles = reqs_export[0].tiles

    buf = io.BytesIO()
    Image.new("RGB", (1, 1), color=(100, 150, 200)).save(buf, "PNG")
    valid_png = buf.getvalue()

    from src.moving_map import get_shared_tile_cache
    cache = get_shared_tile_cache()
    uctx = get_esri_user_context()
    t_now = time.time()
    for z, x, y in export_tiles:
        cache.put(z, x, y, "satellite", valid_png, user_context=uctx,
                  cached_at=t_now, expires_at=t_now + 3600)

    # Initial state
    mgr.state = "ready"
    mgr.signature = ctrl._project_map_signature()
    initial_gen = mgr.generation

    # Call export_readiness_state 50 times in rapid succession
    for i in range(50):
        state, reason = ctrl.export_readiness_state()
        assert state == "ready"

    # Generation count must NOT have increased!
    assert mgr.generation == initial_gen, f"Generation increased from {initial_gen} to {mgr.generation}!"


def test_export_blocked_when_export_tiles_missing_even_if_preview_ready(tmp_path, monkeypatch):
    """Confirm that export is strictly blocked when export tiles are missing,
    even if the preview signature is 'ready'.
    """
    from src import export_paths as ep
    monkeypatch.setattr(ep, "load_map_tile_cache_dir", lambda: tmp_path / "cache")
    from src.integrations import credential_store as creds
    monkeypatch.setattr(creds, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations import esri as esri_module
    monkeypatch.setattr(esri_module, "get_map_api_key", lambda name: "fake_esri_key")
    from src.integrations.esri import esri_client
    esri_client._validated_key = "fake_esri_key"

    ctrl = _TestController()
    mgr = ProjectMapPreparation.instance()
    mgr.cancel()

    from src.moving_map import get_shared_tile_cache
    cache = get_shared_tile_cache()
    cache.clear()

    # Even if mgr reports ready (e.g. from an older preview-only generation)
    mgr.state = "ready"
    mgr.signature = ("preview_only", 1)

    state, reason = ctrl.export_readiness_state()
    assert state in ("preparing", "failed")
    assert ctrl.export_readiness()[0] is False


def test_export_executes_while_preview_thread_fetching(tmp_path, monkeypatch):
    """Confirm that an actual export (stream_overlay_to_ffmpeg) executes and completes
    successfully while a background worker is actively simulating preview tile fetching.
    """
    import threading
    from pathlib import Path
    from src.runtime_paths import get_ffmpeg_exe
    from src.ffmpeg.streaming import stream_overlay_to_ffmpeg
    from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data
    from src.telemetry_processed_cache import LazySampleList
    import numpy as np

    ffmpeg_exe = get_ffmpeg_exe()
    # A short 1080p30 clip with sound, made by the bundled FFmpeg.
    source_video = tmp_path / "source.mp4"
    subprocess.run(
        [str(ffmpeg_exe), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=1",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(source_video)],
        check=True, timeout=60,
    )
    assert source_video.is_file(), f"Source video missing: {source_video}"

    out_file = tmp_path / "export_while_preview_active.mp4"

    t0 = datetime(2026, 10, 16, 11, 0, 0, tzinfo=timezone.utc)
    track = [(t0 + timedelta(seconds=i), 52.2297 + 0.000001 * i, 21.0122 + 0.000001 * i) for i in range(10)]
    speed = [(t0 + timedelta(seconds=i), float(i * 5)) for i in range(10)]

    layout = {
        "indicators": {
            "track_map": {
                "form": "map",
                "enabled": True,
                "map_style": "custom",
                "map_shape": "rectangle",
                "map_orientation": "north_up",
                "zoom": 13,
                "size": 25.0,
                "x": 10.0,
                "y": 10.0,
                "show_attribution": True,
            }
        },
        "_indicator_availability": {"track_map": True},
    }

    # Prepare export map tiles.  They go to the (isolated) disk cache that the HUD processes read
    # themselves; Esri imagery is bound to a key from the Credential Manager, which a test never has.
    from src.project_preparation import (
        map_consumers,
        map_requirements,
        map_signature,
        ProjectMapPreparation,
        map_export_gate,
    )
    from src.moving_map import get_shared_tile_cache
    cache = get_shared_tile_cache()
    t_now = time.time()

    # Pre-populate export tiles (consumer "export:cpu")
    reqs_export = map_requirements(layout, track, [MapConsumer("export:cpu", 1920)])
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), color=(80, 120, 160)).save(buf, "PNG")
    valid_png = buf.getvalue()
    for z, x, y in reqs_export[0].tiles:
        cache.put(z, x, y, "custom", valid_png, cached_at=t_now, expires_at=t_now + 3600)

    gate_ok, gate_msg, _ = map_export_gate(layout, track, "cpu", 1920, hud_w=1920)
    assert gate_ok is True, f"Gate failed: {gate_msg}"

    # Build prepared HUD data provider
    font_path = r"C:\Windows\Fonts\arial.ttf"
    assert Path(font_path).exists()
    axis = np.zeros((4, 2))

    ctx = dict(
        layout=layout,
        video_timeline=None,
        start_dt_utc=t0,
        duration_s=0.5,
        fit_data={},
        speed_samples=speed,
        track_samples=track,
        alt_samples=[],
        iso_samples=None,
        exposure_samples=None,
        temperature_samples=None,
        gpx_speed_samples=None,
        gpx_track_samples=None,
        gpx_alt_samples=None,
        gpx_power_samples=None,
        gpx_atemp_samples=None,
        gpx_hr_samples=None,
        gpx_cad_samples=None,
        gps_track=track,
        overlay_w=1920,
        overlay_h=1080,
        font_path=font_path,
        max_distance_m=0,
        tz_offset_hours=2,
        target_fps=30.0,
        total_frames=15,
        effective_rotation=0,
        hud_rotate_180=False,
        field_samples={
            "compass_hybrid_samples": LazySampleList(axis, tz_aware=False),
            "speed_samples": speed,
            "track_samples": track,
            "lean_timelines": {},
        },
    )

    hud_data = prepare_intel_hud_data(ctx)
    provider = hud_data["provider"]

    # Start a background thread simulating active preview tile fetching
    preview_stop = threading.Event()
    def _preview_worker():
        while not preview_stop.is_set():
            time.sleep(0.01)
    t_preview = threading.Thread(target=_preview_worker, name="ActivePreviewSimulator")
    t_preview.start()

    try:
        # Run export while preview worker is running
        frames_done = stream_overlay_to_ffmpeg(
            ffmpeg_exe=ffmpeg_exe,
            input_files=[str(source_video)],
            output_file=str(out_file),
            duration_s=0.5,
            start_dt_utc=t0,
            tz_offset_hours=2,
            speed_samples=speed,
            track_samples=track,
            alt_samples=[],
            font_path=font_path,
            layout=layout,
            field_samples=ctx["field_samples"],
            target_fps=30.0,
            update_rate_step=1,
            workers=2,
            encoder="cpu",
            gpu=0,
            video_bitrate="10M",
            resolution_name="1080p",
            render_w=1920,
            render_h=1080,
            overlay_w=1920,
            overlay_h=1080,
            rotation_degrees=0,
            container_rotation=0,
            gps_track=track,
            prepared_hud_provider=provider,
        )
        assert frames_done == 15, f"Expected 15 frames, got {frames_done}"
        assert out_file.exists() and out_file.stat().st_size > 0
    finally:
        preview_stop.set()
        t_preview.join(timeout=2.0)
