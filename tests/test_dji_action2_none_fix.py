"""Tests for DJI Action 2 telemetry loading, manager lifecycle, and remote cache semantics.

Covers:
- test_dji_manager_exists_before_load
- test_dji_single_file_load_does_not_call_none
- test_dji_multifile_load_does_not_call_none
- test_dji_and_fit_can_coexist
- test_late_fit_attach_preserves_dji
- test_clear_then_reload_reinitializes_dji_correctly
- test_stale_dji_worker_result_is_ignored
- test_remote_fit_cache_is_not_independent_source
- test_local_auto_fit_only_exact_mp4_dir
"""

import math
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from tests.fit_fixture import write_developer_fit
from src.gui.qt.controller import AppController
from src.gui.telemetry_manager import TelemetryDataManager
from src.integrations.auto_telemetry_preflight import (
    resolve_local_fit,
    run_auto_telemetry_preflight,
)


def test_dji_manager_exists_before_load():
    """Verify AppController initializes self.telemetry as a valid TelemetryDataManager."""
    ctrl = AppController()
    assert ctrl.telemetry is not None
    assert isinstance(ctrl.telemetry, TelemetryDataManager)


def test_clear_then_reload_reinitializes_dji_correctly():
    """Verify that clear_project() preserves or re-instantiates self.telemetry instead of leaving it None."""
    ctrl = AppController()
    assert ctrl.telemetry is not None

    # Clear project
    ctrl.clear_project()
    assert ctrl.telemetry is not None
    assert isinstance(ctrl.telemetry, TelemetryDataManager)

    # The cleared manager is empty and usable at once
    assert not ctrl.telemetry.gyroscope_samples and ctrl.telemetry.camera_metadata == {}


def test_dji_single_file_load_does_not_call_none(tmp_path):
    """Verify that loading a single DJI clip does not raise 'NoneType' has no attribute 'load_dji_telemetry'."""
    ctrl = AppController()
    ctrl.clear_project()  # simulate state after user clicked clear

    video_file = tmp_path / "DJI_0010.MP4"
    video_file.write_bytes(b"\x00" * 1024)

    dummy_fields = {
        "_dji": True,
        "start_dt_utc": datetime(2026, 10, 5, 12, 0, 0, tzinfo=timezone.utc),
        "gyroscope_samples": [],
        "accelerometer_samples": [],
        "quaternion_samples": [],
        "camera_metadata": {"proto": "dvtm_ac103.proto"},
    }

    with patch.object(ctrl, "_load_single_clip_telemetry", return_value=(dummy_fields, [])):
        ctrl.video_path = video_file
        ctrl.video_paths = [video_file]
        ctrl._load_or_generate_telemetry()

    assert ctrl.telemetry is not None
    assert ctrl.telemetry.camera_metadata == {"proto": "dvtm_ac103.proto"}


def test_dji_multifile_load_does_not_call_none(tmp_path):
    """Verify loading multi-clip DJI sequence does not fail on None and merges all clips."""
    ctrl = AppController()
    ctrl.clear_project()

    clips = [tmp_path / f"DJI_001{i}.MP4" for i in range(6)]
    for c in clips:
        c.write_bytes(b"\x00" * 1024)

    def mock_single_clip(path, clip_idx=0, total_clips=1):
        return {
            "_dji": True,
            "start_dt_utc": datetime(2026, 10, 5, 12, clip_idx, 0, tzinfo=timezone.utc),
            "gyroscope_samples": [
                (datetime(2026, 10, 5, 12, clip_idx, 0, tzinfo=timezone.utc), (0.1, 0.2, 0.3))
            ],
            "accelerometer_samples": [
                (datetime(2026, 10, 5, 12, clip_idx, 0, tzinfo=timezone.utc), (0.0, 0.0, 9.81))
            ],
            "quaternion_samples": [
                (datetime(2026, 10, 5, 12, clip_idx, 0, tzinfo=timezone.utc), (1.0, 0.0, 0.0, 0.0))
            ],
            "camera_metadata": {"proto": "dvtm_ac103.proto", "clip_idx": clip_idx},
        }, []

    with patch.object(ctrl, "_load_single_clip_telemetry", side_effect=mock_single_clip):
        ctrl.video_path = clips[0]
        ctrl.video_paths = clips
        ctrl._load_or_generate_telemetry()

    assert ctrl.telemetry is not None
    # Verify all 6 clips were merged
    assert len(ctrl.telemetry.gyroscope_samples) == 6
    assert len(ctrl.telemetry.accelerometer_samples) == 6
    assert len(ctrl.telemetry.quaternion_samples) == 6
    # The array the lean indicator is computed from covers every clip as well (P10.61E3a).
    assert len(ctrl.telemetry.quaternion_array) == 6


@pytest.mark.parametrize("decoded_array", [False, True])
def test_dji_multiclip_lean_continues_after_the_first_clip(tmp_path, decoded_array):
    """P10.61E3a: lean froze at the end of clip 1 because the attitude array kept only its samples."""
    ctrl = AppController()
    start = datetime(2026, 10, 5, 12, 0, 0)

    def clip(index, degrees):
        half = math.radians(degrees) / 2
        times = [start + timedelta(seconds=60 * index + k / 10) for k in range(100)]
        epoch = [t.replace(tzinfo=timezone.utc).timestamp() for t in times]
        return {
            "quaternion_array": np.array([(t, math.cos(half), 0.0, math.sin(half), 0.0) for t in epoch])
            if decoded_array else None,
            "_dji": True, "start_dt_utc": times[0], "gyroscope_samples": [],
            "accelerometer_samples": [(t, (0.0, 0.0, 9.81)) for t in times],
            "quaternion_samples": [(t, (math.cos(half), 0.0, math.sin(half), 0.0)) for t in times],
            "quaternion_frame": "dji_ac20x_body_to_world_z_down", "camera_metadata": {},
        }

    clips = [clip(0, 5.0), clip(1, 20.0)]
    ctrl.video_paths = [tmp_path / "DJI_0001.MP4", tmp_path / "DJI_0002.MP4"]
    ctrl.video_path = ctrl.video_paths[0]
    with patch.object(ctrl, "_load_single_clip_telemetry", side_effect=lambda p, clip_idx=0, total_clips=1: (clips[clip_idx], [])):
        ctrl._load_or_generate_telemetry()

    lean = ctrl.telemetry._get_lean_roll_samples("y", 0.0)
    assert len(lean) == 200
    assert lean[0][1] == pytest.approx(-5.0, abs=0.01)
    assert lean[-1][1] == pytest.approx(-20.0, abs=0.01)


def test_dji_and_fit_can_coexist(tmp_path):
    """DJI camera data and a FIT activity added later (load_fit) live side by side in one manager."""
    tm = TelemetryDataManager()

    dji_data = {
        "gyroscope_samples": [(datetime(2026, 10, 5, 12, 0, 0), (0.1, 0.2, 0.3))],
        "accelerometer_samples": [(datetime(2026, 10, 5, 12, 0, 0), (0.0, 0.0, 9.81))],
        "quaternion_samples": [(datetime(2026, 10, 5, 12, 0, 0), (1.0, 0.0, 0.0, 0.0))],
        "camera_metadata": {"camera": "DJI Action 2"},
        "start_dt_utc": datetime(2026, 10, 5, 12, 0, 0),
    }

    tm.load_dji_telemetry(dji_data)
    assert len(tm.gyroscope_samples) == 1

    fit = write_developer_fit(tmp_path / "ride.fit")
    assert tm.load_fit(tmp_path / "DJI_0010.MP4", start_dt=dji_data["start_dt_utc"], manual_path=fit) is True

    # DJI streams remain intact
    assert len(tm.gyroscope_samples) == 1
    assert len(tm.accelerometer_samples) == 1
    assert len(tm.quaternion_samples) == 1
    assert tm.camera_metadata == {"camera": "DJI Action 2"}

    # FIT data is available alongside DJI
    assert tm.fit_data["heart_rate"]
    assert len(tm.fit_gps_track) > 1000


def test_cancelled_dji_load_leaves_no_stale_data(tmp_path):
    """A load whose cancel event is set stops in the DJI loader; nothing is attached to the manager."""
    ctrl = AppController()
    ctrl._load_cancel_event = threading.Event()
    ctrl._load_cancel_event.set()  # cancelled

    video_file = tmp_path / "DJI_0010.MP4"
    video_file.write_bytes(b"\x00" * 1024)
    ctrl.video_path = video_file
    ctrl.video_paths = [video_file]
    ctrl.ffprobe_exe = "ffprobe"
    container = {"streams": [], "format": {"tags": {"creation_time": "2026-10-05T12:00:00Z"}}}

    with patch("src.telemetry_dji.detect_camera_telemetry", return_value="dji_djmd"), \
         patch("src.media_probe_cache.probe_media_container", return_value=container), \
         pytest.raises(RuntimeError, match="cancelled"):
        ctrl._load_or_generate_telemetry()

    assert not ctrl.telemetry.gyroscope_samples
    assert ctrl.telemetry.camera_metadata == {}


def test_remote_fit_cache_is_not_independent_source(tmp_path):
    """Verify that remote cache hit presents the provider (Garmin Connect or Strava), not generic 'Cache'."""
    video_paths = [tmp_path / "DJI_0010.MP4"]
    for p in video_paths:
        p.write_bytes(b"\x00" * 1024)

    cached_fit = tmp_path / "24614281884.fit"
    cached_fit.write_bytes(b"\x00" * 1024)

    statuses = []
    def on_status(field_st, row_st, path):
        statuses.append((field_st, row_st, path))

    config = {"auto_activity_source": "garmin"}

    with patch("src.integrations.auto_telemetry_preflight.resolve_local_fit", return_value=None), \
         patch("src.integrations.auto_telemetry_preflight.remote_cache.find_cached_video_telemetry",
               return_value=("garmin", "24614281884", cached_fit)):
        res = run_auto_telemetry_preflight(video_paths, config=config, on_status=on_status)

    assert res == cached_fit
    assert len(statuses) > 0
    field_st, row_st, path = statuses[-1]

    # Verify that the provider label is Garmin Connect, not 'Znaleziono w cache'
    assert "Znaleziono w cache" not in field_st
    assert "Znaleziono w cache" not in row_st
    assert "Garmin Connect" in row_st
    assert field_st.endswith("✓")


def test_local_auto_fit_only_exact_mp4_dir(tmp_path):
    """Verify resolve_local_fit scans strictly the exact directory of the source video."""
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    other_dir = tmp_path / "other"
    other_dir.mkdir()

    video_path = video_dir / "DJI_0010.MP4"
    video_path.write_bytes(b"\x00" * 1024)

    # FIT in a different directory should NEVER be matched
    unrelated_fit = other_dir / "activity.fit"
    unrelated_fit.write_bytes(b"\x00" * 1024)

    res = resolve_local_fit([video_path])
    assert res is None
