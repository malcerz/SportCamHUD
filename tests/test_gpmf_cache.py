"""Regression tests for the GPMF JSON cache contract."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from src.gui.qt._mixins.project_mixin import (
    GPMF_CACHE_VERSION,
    ProjectMixin,
    _gpmf_cache_metadata_path,
    _load_valid_gpmf_cache,
    _write_gpmf_cache,
)
from src.telemetry_cache_manager import get_gpmf_json_path, get_gpmf_metadata_path


def test_legacy_cache_is_invalid_and_reopen_is_hit(tmp_path, monkeypatch) -> None:
    source = tmp_path / "GX020079.mp4"
    source.write_bytes(b"mp4")
    cache = get_gpmf_json_path(source)
    # A stray JSON beside the MP4 is never used as a cache.
    source.with_suffix(".json").write_text("{}", encoding="utf-8")
    assert _load_valid_gpmf_cache(source, cache) == (None, "cache_missing")
    cache.write_text(
        json.dumps({"Doc1:GPSDateTime": "2026:08:05 04:28:04.000"}),
        encoding="utf-8",
    )

    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is None
    assert reason == "legacy_cache_no_version"

    calls = {"count": 0}

    def fake_extract(*_args, **_kwargs):
        calls["count"] += 1
        return [{
            "Doc1:GPSDateTime": "2026:08:05 04:55:50.800",
            "Doc378:GPSDateTime": "2026:08:05 04:56:28.500",
        }]

    class Signal:
        def emit(self, *_args):
            pass

    class Signals:
        sig_progress = Signal()

    class Telemetry:
        def __init__(self):
            self.records = []
            self.start_dt_utc = None
            self.flat_args = []

        def load_gpmf_from_exiftool(self, *_args, **_kwargs):
            self.flat_args.append(_kwargs.get("flat"))

        def load_gpmf_records(self, records, **_kwargs):
            self.records = records

        def load_gps_track(self, *_args, **_kwargs):
            pass

    app = ProjectMixin()
    app.video_path = source
    app.video_paths = [source]
    app.ffmpeg_exe = "ffmpeg"
    app.ffprobe_exe = "ffprobe"
    app.base_dir = tmp_path
    app.exiftool_path = "exiftool"
    app.signals = Signals()
    app.telemetry = Telemetry()

    monkeypatch.setattr(
        "src.gui.qt._mixins.project_mixin._GPMF_AVAILABLE", True,
    )
    # b"mp4" is not a video: the container rotation probe is outside this cache contract.
    monkeypatch.setattr("src.media_probe_cache.probe_media_container", lambda *_a, **_k: {"streams": [], "format": {}})
    monkeypatch.setattr(
        "src.gui.qt._mixins.project_mixin.gpmf_to_exiftool_json",
        fake_extract,
    )

    # The clip is decoded into its own manager; it must get the already flattened JSON.
    from src.gui.telemetry_manager import TelemetryDataManager
    flat_args = []
    real_load = TelemetryDataManager.load_gpmf_from_exiftool

    def spy_load(self, *args, **kwargs):
        flat_args.append(kwargs.get("flat"))
        return real_load(self, *args, **kwargs)

    monkeypatch.setattr(TelemetryDataManager, "load_gpmf_from_exiftool", spy_load)

    app._load_or_generate_telemetry()
    assert calls["count"] == 1
    assert flat_args and all(isinstance(flat, dict) for flat in flat_args)
    assert _gpmf_cache_metadata_path(cache) == get_gpmf_metadata_path(source)
    assert _gpmf_cache_metadata_path(cache).exists()

    app._load_or_generate_telemetry()
    assert calls["count"] == 1
    assert app.telemetry.records[0]["Doc1:GPSDateTime"].endswith("50.800")


def test_cache_fingerprint_and_version_invalidate(tmp_path) -> None:
    source = tmp_path / "video.mp4"
    source.write_bytes(b"source")
    stat = source.stat()
    cache = _write_gpmf_cache(source.with_suffix(".json"), source, {"Doc1:GPSDateTime": "ok"}, "gpmf")
    assert cache == get_gpmf_json_path(source)

    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is not None
    assert reason is None

    # A changed file has another cache key ...
    source.write_bytes(b"source changed")
    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is None
    assert reason == "cache_missing"
    assert get_gpmf_json_path(source) != cache
    # ... and an entry copied under that key is still refused by its own fingerprint.
    shutil.copy(cache, get_gpmf_json_path(source))
    shutil.copy(cache.with_name("gpmf.meta.json"), get_gpmf_metadata_path(source))
    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is None
    assert reason == "source_size_changed"

    source.write_bytes(b"source")
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    metadata_path = get_gpmf_metadata_path(source)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["_telem_cache"]["version"] = GPMF_CACHE_VERSION - 1
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is None
    assert reason == "cache_version_mismatch"


def test_cache_mtime_and_corrupted_json_invalidate(tmp_path) -> None:
    source = tmp_path / "video.mp4"
    source.write_bytes(b"source")
    cache = _write_gpmf_cache(source.with_suffix(".json"), source, {"Doc1:GPSDateTime": "ok"}, "gpmf")

    stat = source.stat()
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is None
    assert reason == "cache_missing"
    assert get_gpmf_json_path(source) != cache
    shutil.copy(cache, get_gpmf_json_path(source))
    shutil.copy(cache.with_name("gpmf.meta.json"), get_gpmf_metadata_path(source))
    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is None
    assert reason == "source_mtime_changed"

    cache = _write_gpmf_cache(cache, source, {"Doc1:GPSDateTime": "ok"}, "gpmf")
    assert _load_valid_gpmf_cache(source, cache)[1] is None
    cache.write_text("{broken", encoding="utf-8")
    data, reason = _load_valid_gpmf_cache(source, cache)
    assert data is None
    assert reason == "invalid_json"
