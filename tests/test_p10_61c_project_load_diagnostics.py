"""Unit tests for P10.61C: Project Load Diagnostics & Intel Optimization Integration."""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path
from unittest.mock import patch

import pytest


def test_project_load_logging_preference_default_and_independence(tmp_path, monkeypatch):
    """Default is OFF, persists cleanly, and is independent of export_logging_enabled."""
    from src import export_paths

    prefs_file = tmp_path / "app_preferences.json"
    monkeypatch.setattr(export_paths, "preferences_path", lambda: prefs_file)

    assert export_paths.load_project_load_logging_enabled() is False
    assert export_paths.load_export_logging_enabled() is False

    # Enabling export logging must NOT enable project load logging
    export_paths.update_app_preferences({"export_logging_enabled": True})
    assert export_paths.load_export_logging_enabled() is True
    assert export_paths.load_project_load_logging_enabled() is False

    # Enabling project load logging persists and stays independent when export logging turns off
    export_paths.save_project_load_logging_enabled(True)
    assert export_paths.load_project_load_logging_enabled() is True
    export_paths.update_app_preferences({"export_logging_enabled": False})
    assert export_paths.load_export_logging_enabled() is False
    assert export_paths.load_project_load_logging_enabled() is True


def test_translations_pl_en_for_project_load_toggle():
    """EN translation matches exact specification: 'Save project loading logs'."""
    en_path = Path(__file__).resolve().parents[1] / "src" / "gui" / "qt" / "translations" / "en.json"
    data = json.loads(en_path.read_text(encoding="utf-8"))
    assert data.get("Zapisuj logi wczytywania projektu") == "Save project loading logs"


def test_disabled_creates_no_files_and_keeps_hud_profile_off(tmp_path, monkeypatch):
    """When disabled, no log file is created and hud_profile stays off."""
    from src import hud_profile, project_load_log

    monkeypatch.delenv("SC_H_FORCE_PROJECT_LOAD_LOGS", raising=False)
    monkeypatch.delenv("SPORTCAMHUD_FORCE_PROJECT_LOAD_LOGS", raising=False)
    monkeypatch.setenv("SC_H_PROJECT_LOAD_LOG_DIR", str(tmp_path))

    video = tmp_path / "GX010523.MP4"
    video.write_bytes(b"\x00" * 16)

    sess = project_load_log.begin_project_load_session(
        generation=101,
        video_paths=[video],
        enabled=False,
    )
    assert sess is None
    assert project_load_log.is_load_logging_active() is False
    assert hud_profile.is_enabled() is bool(hud_profile.ENV_ENABLED)
    assert list(tmp_path.glob("*.log")) == []


def test_merge_intervals_non_overlapping_math():
    """Overlapping parallel spans must merge via union, never naive sum."""
    from src.project_load_log import merge_intervals_ns

    ms = 1_000_000
    # [0..100ms] and [40..160ms] overlap -> union = 160ms; [200..250ms] disjoint -> +50ms = 210ms
    intervals = [
        (0 * ms, 100 * ms),
        (40 * ms, 160 * ms),
        (200 * ms, 250 * ms),
        (50 * ms, 80 * ms),  # fully nested
    ]
    assert merge_intervals_ns(intervals) == 210 * ms
    assert merge_intervals_ns([]) == 0


def test_privacy_redaction_secrets_and_raw_gps():
    """API keys, auth tokens, and raw GPS coordinates must be redacted."""
    from src.project_load_log import sanitize_load_log_text

    raw = (
        "url=https://example.com/tiles?api_key=SUPERSECRET123&token=ABC999 "
        "Authorization: Bearer MY_JWT_TOKEN "
        "lat=52.22977 lon=21.01178 first_gps=(52.22977, 21.01178) "
        "point=[49.123456, 19.987654]"
    )
    cleaned = sanitize_load_log_text(raw)
    assert "SUPERSECRET123" not in cleaned
    assert "ABC999" not in cleaned
    assert "MY_JWT_TOKEN" not in cleaned
    assert "52.22977" not in cleaned
    assert "21.01178" not in cleaned
    assert "49.123456" not in cleaned
    assert "19.987654" not in cleaned
    assert "[REDACTED]" in cleaned
    assert "[GPS_REDACTED]" in cleaned


def test_readonly_and_msix_fallback_to_user_logs_dir(tmp_path, monkeypatch):
    """When media directory cannot be written, reservation falls back to get_user_logs_dir()."""
    from src import project_load_log

    monkeypatch.delenv("SC_H_PROJECT_LOAD_LOG_DIR", raising=False)
    monkeypatch.delenv("SPORTCAMHUD_PROJECT_LOAD_LOG_DIR", raising=False)

    fallback_dir = tmp_path / "user_logs"
    monkeypatch.setattr(project_load_log, "get_user_logs_dir", lambda: fallback_dir)

    media_dir = tmp_path / "readonly_media"
    media_dir.mkdir()
    video = media_dir / "GX010523.MP4"
    video.write_bytes(b"mp4")

    # Simulate OSError when touching inside media_dir
    real_touch = Path.touch

    def fake_touch(self, *args, **kwargs):
        if self.parent == media_dir:
            raise PermissionError("Read-only directory")
        return real_touch(self, *args, **kwargs)

    monkeypatch.setattr(Path, "touch", fake_touch)

    reserved = project_load_log.reserve_project_load_log_path(video)
    assert reserved is not None
    assert reserved.parent == fallback_dir
    assert reserved.name == "GX010523.load.log"

    # Second reservation gets unique .load.2.log
    reserved2 = project_load_log.reserve_project_load_log_path(video)
    assert reserved2 is not None
    assert reserved2.parent == fallback_dir
    assert reserved2.name == "GX010523.load.2.log"


def test_full_session_report_milestones_parsers_mp4_opens_and_child_spans(tmp_path, monkeypatch):
    """End-to-end session records all required sections, milestones, and detects repeated work."""
    from src import hud_profile, project_load_log

    monkeypatch.setenv("SC_H_PROJECT_LOAD_LOG_DIR", str(tmp_path))
    video = tmp_path / "GX010523.MP4"
    video.write_bytes(b"\x00" * 1024)
    fit = tmp_path / "activity.fit"
    fit.write_bytes(b"\x00" * 512)

    sess = project_load_log.begin_project_load_session(
        generation=1,
        video_paths=[video],
        fit_path=str(fit),
        backend="intel",
        enabled=True,
    )
    assert sess is not None
    assert project_load_log.is_load_logging_active() is True
    assert hud_profile.is_enabled() is True

    sess.set_media_info(
        width=3840, height=2160, fps=29.97, duration_s=120.0,
        codec="hevc", pix_fmt="yuv420p10le", color_kind="hlg", rotation=0,
    )
    sess.set_preview_info(engine="mpv", hwdec="d3d11va")

    # Record instrumented MP4 opens (multiple -> triggers repeated-work detector)
    project_load_log.record_mp4_open(video, "video_helpers.ffprobe_stream_info", "stream_info", parser="ffprobe")
    project_load_log.record_mp4_open(video, "telemetry_native_gpmf.extract_gpmf_native", "gpmf_full_extract", parser="native_cpp")
    project_load_log.record_subprocess("ffprobe.exe", "ffprobe_stream_info", 42.5, rc=0, target=str(video))
    project_load_log.record_subprocess("ffprobe.exe", "hdr_color_classify", 38.1, rc=0, target=str(video))

    # Record parser & cache events (write + immediate read triggers warning)
    project_load_log.record_parser("GPMF", "native_cpp(sc_h_gpmf_native)", samples=1800, detail="full")
    project_load_log.record_cache_event("telemetry_npz", "MISS", source=str(video))
    project_load_log.record_cache_event("telemetry_npz", "WRITE", source=str(video), bytes_size=250000, wall_ms=12.4)
    project_load_log.record_cache_event("telemetry_npz", "HIT", source=str(video), bytes_size=250000, wall_ms=6.2)
    project_load_log.record_map_stats(required=12, cached=10, downloaded=2, missing=0, provider="carto/light_all", network_allowed=True, wall_ms=85.0)

    # Record hud_profile span + child HUD process span
    tok = hud_profile.start("lean.compute", axis="y")
    time.sleep(0.005)
    hud_profile.stop(tok, samples=5000)

    t0_ns = time.perf_counter_ns()
    sess.ingest_child_hud_events([
        {"name": "child.import_model", "t0_ns": t0_ns, "t1_ns": t0_ns + 50_000_000, "wall_ns": 50_000_000, "cpu_ns": 30_000_000, "thread": "MainThread", "pid": os.getpid() + 999, "meta": {}},
    ])

    # Record milestones
    project_load_log.record_milestone("first_visible_frame", detail="mpv vo-configured", generation=1)
    project_load_log.record_milestone("basic_telemetry_ready", detail="gps=1800", generation=1)
    project_load_log.record_milestone("ui_interactive", detail="Project tab ready", generation=1)
    project_load_log.record_milestone("hud_prep_done", detail="HUD prepared", generation=1)
    project_load_log.record_milestone("export_ready", detail="READY", generation=1)
    project_load_log.record_milestone("background_tasks_done", detail="settled", generation=1)

    log_path = project_load_log.finalize_project_load_session(generation=1, status="READY")
    assert log_path is not None and log_path.is_file()
    assert project_load_log.is_load_logging_active() is False
    assert hud_profile.is_enabled() is bool(hud_profile.ENV_ENABLED)

    text = log_path.read_text(encoding="utf-8")
    assert "Project Load Diagnostic Log (P10.61C)" in text
    assert "Session Status    : READY" in text
    assert "First visible video frame" in text
    assert "Basic telemetry available" in text
    assert "UI interactive / ready" in text
    assert "HUD preparation complete" in text
    assert "Export READY" in text
    assert "Background tasks complete" in text
    assert "native_cpp(sc_h_gpmf_native)" in text
    assert "Does NOT count OS-wide kernel handles" in text
    assert "File 'GX010523.MP4': 2 instrumented opens" in text
    assert "Subprocess ffprobe.exe invoked 2x on 'GX010523.MP4'" in text
    assert "written and re-read in the same load session" in text
    assert "child.import_model" in text
    assert "SUMMARY — SLOWEST OPERATIONS & TOTAL LOAD TIME" in text


def test_supersede_cancel_and_error_lifecycle(tmp_path, monkeypatch):
    """Switching project mid-load finalizes prior log as SUPERSEDED; cancel/error finalize cleanly."""
    from src import project_load_log

    monkeypatch.setenv("SC_H_PROJECT_LOAD_LOG_DIR", str(tmp_path))
    v1 = tmp_path / "CLIP1.MP4"
    v2 = tmp_path / "CLIP2.MP4"
    v1.write_bytes(b"1")
    v2.write_bytes(b"2")

    s1 = project_load_log.begin_project_load_session(generation=10, video_paths=[v1], enabled=True)
    assert s1 is not None and s1.log_path is not None
    p1 = s1.log_path

    # Switching project mid-load supersedes generation 10
    s2 = project_load_log.begin_project_load_session(generation=11, video_paths=[v2], enabled=True)
    assert s2 is not None and s2.log_path is not None
    p2 = s2.log_path
    assert "Session Status    : SUPERSEDED" in p1.read_text(encoding="utf-8")

    # Cancelling generation 11 finalizes as CANCELLED
    project_load_log.record_milestone("cancelled", detail="user clicked clear")
    project_load_log.finalize_project_load_session(generation=11, status="CANCELLED", reason="user cancelled")
    assert "Session Status    : CANCELLED" in p2.read_text(encoding="utf-8")

    # Error finalization
    s3 = project_load_log.begin_project_load_session(generation=12, video_paths=[v1], enabled=True)
    assert s3 is not None and s3.log_path is not None
    project_load_log.record_error("MP4", "corrupt moov atom")
    project_load_log.finalize_project_load_session(generation=12, status="ERROR", reason="corrupt moov atom")
    t3 = s3.log_path.read_text(encoding="utf-8")
    assert "Session Status    : ERROR" in t3
    assert "corrupt moov atom" in t3
