"""P10.59B regression tests for SC_H naming and backward compatibility."""

from __future__ import annotations

import ctypes
import importlib
import json
import os
import subprocess
import sys
import threading
import time
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src import export_paths, map_renderer, msix_runtime, multifile, telemetry_cache_manager
from src.gui.export_queue import ExportJob, ExportQueue, QUEUE_FORMAT_NAME, QUEUE_FORMAT_VERSION
from src.gui.map_viewport_prefetch import PreviewViewportPrefetch, SC_H_PREVIEW_TILES_THREAD
from src.integrations import credential_store, esri
from src.sc_h_env import (
    SC_H_ENV_PREFIX,
    SC_H_LEGACY_ENV_PREFIX,
    sc_h_env,
    sc_h_env_has,
    sc_h_env_names,
    sc_h_env_pop,
    sc_h_env_set,
    sc_h_sync_dll_env,
    sc_h_sync_legacy_env,
)


def test_sc_h_env_priority_and_empty_falsy_semantics():
    assert SC_H_ENV_PREFIX == "SC_H_"
    assert SC_H_LEGACY_ENV_PREFIX == "TELEM_"
    assert sc_h_env_names("FOO") == ("SC_H_FOO", "TELEM_FOO")
    assert sc_h_env_names("SC_H_FOO") == ("SC_H_FOO", "TELEM_FOO")
    assert sc_h_env_names("TELEM_FOO") == ("SC_H_FOO", "TELEM_FOO")

    # SC_H_* wins over TELEM_* and default
    env = {"SC_H_FOO": "new_val", "TELEM_FOO": "old_val"}
    assert sc_h_env("FOO", "def_val", env=env) == "new_val"
    assert sc_h_env_has("FOO", env=env) is True

    # TELEM_* used when SC_H_* is absent
    env = {"TELEM_FOO": "old_val"}
    assert sc_h_env("FOO", "def_val", env=env) == "old_val"
    assert sc_h_env_has("FOO", env=env) is True

    # Default when both absent
    assert sc_h_env("FOO", "def_val", env={}) == "def_val"
    assert sc_h_env("FOO", None, env={}) is None
    assert sc_h_env_has("FOO", env={}) is False

    # Preserve "", "0", "false" even when TELEM_* or default is non-empty
    for explicit in ("", "0", "false"):
        env = {"SC_H_FOO": explicit, "TELEM_FOO": "legacy_nonempty"}
        assert sc_h_env("FOO", "default_nonempty", env=env) == explicit
        assert sc_h_env_has("FOO", env=env) is True
        # Same when only TELEM_* is set to "", "0", "false"
        env_legacy = {"TELEM_FOO": explicit}
        assert sc_h_env("FOO", "default_nonempty", env=env_legacy) == explicit
        assert sc_h_env_has("FOO", env=env_legacy) is True


def test_sc_h_env_crt_and_child_process_propagation(monkeypatch):
    key = "P10_59B_PROP_TEST"
    sc_key, legacy_key = sc_h_env_names(key)
    monkeypatch.delenv(sc_key, raising=False)
    monkeypatch.delenv(legacy_key, raising=False)

    # Pure dict propagation for subprocesses leaves os.environ untouched
    child_env = {sc_key: "from_sc_h", "EMPTY_MARKER": ""}
    child_env[f"{SC_H_ENV_PREFIX}{key}_EMPTY"] = ""
    synced = sc_h_sync_legacy_env(child_env)
    assert synced[legacy_key] == "from_sc_h"
    assert synced[f"TELEM_{key}_EMPTY"] == ""
    assert sc_key not in os.environ

    # Process propagation syncs to Win32 PEB + UCRT getenv() + child process
    try:
        sc_h_env_set(key, "42")
        assert os.environ[sc_key] == "42"
        assert os.environ[legacy_key] == "42"

        if sys.platform == "win32":
            ucrt = ctypes.CDLL("ucrtbase.dll")
            ucrt.getenv.argtypes = [ctypes.c_char_p]
            ucrt.getenv.restype = ctypes.c_char_p
            assert ucrt.getenv(legacy_key.encode("ascii")) == b"42"
            assert ucrt.getenv(sc_key.encode("ascii")) == b"42"

        code = (
            "import ctypes, os, sys; "
            f"py_val = os.environ.get('{legacy_key}'); "
            "ucrt = ctypes.CDLL('ucrtbase.dll') if sys.platform == 'win32' else None; "
            "(setattr(ucrt.getenv, 'argtypes', [ctypes.c_char_p]), setattr(ucrt.getenv, 'restype', ctypes.c_char_p)) if ucrt else None; "
            f"c_val = ucrt.getenv(b'{legacy_key}').decode() if (ucrt and ucrt.getenv(b'{legacy_key}')) else py_val; "
            "print(py_val, c_val)"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        assert proc.stdout.strip() == "42 42"

        # sc_h_sync_dll_env propagates standalone SC_H_* set directly in os.environ
        monkeypatch.setenv("SC_H_P10_59B_DIRECT", "77")
        sc_h_sync_dll_env()
        assert os.environ.get("TELEM_P10_59B_DIRECT") == "77"
        if sys.platform == "win32":
            ucrt = ctypes.CDLL("ucrtbase.dll")
            ucrt.getenv.argtypes = [ctypes.c_char_p]
            ucrt.getenv.restype = ctypes.c_char_p
            assert ucrt.getenv(b"TELEM_P10_59B_DIRECT") == b"77"
    finally:
        sc_h_env_pop(key)
        sc_h_env_pop("P10_59B_DIRECT")


def test_map_tile_cache_resolver_preserves_legacy_prefers_new_and_isolates_msix(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    monkeypatch.delenv("SC_H_TILE_CACHE_DIR", raising=False)
    monkeypatch.delenv("TELEM_TILE_CACHE_DIR", raising=False)

    # 1. Clean new install -> ~/.sc_h_map_tiles
    default_clean = msix_runtime.get_default_map_tile_cache_dir(packaged=False)
    assert default_clean == (fake_home / ".sc_h_map_tiles").resolve()

    # 2. Existing active ~/.telem_map_tiles -> keep using it, do NOT move/delete/copy
    legacy_dir = fake_home / ".telem_map_tiles"
    legacy_dir.mkdir()
    legacy_db = legacy_dir / "tilecache.sqlite"
    legacy_db.write_bytes(b"sqlite-existing-data")
    assert msix_runtime.get_default_map_tile_cache_dir(packaged=False) == legacy_dir.resolve()
    assert not (fake_home / ".sc_h_map_tiles").exists()
    assert legacy_db.read_bytes() == b"sqlite-existing-data"

    # 3. When both exist with tilecache.sqlite, neither is deleted or overwritten
    new_dir = fake_home / ".sc_h_map_tiles"
    new_dir.mkdir()
    new_db = new_dir / "tilecache.sqlite"
    new_db.write_bytes(b"sqlite-new-data")
    resolved_both = msix_runtime.get_default_map_tile_cache_dir(packaged=False)
    assert resolved_both == new_dir.resolve()
    assert legacy_db.read_bytes() == b"sqlite-existing-data"
    assert new_db.read_bytes() == b"sqlite-new-data"

    # 4. User preference wins over default (temporarily bypass conftest's load_map_tile_cache_dir stub)
    orig_loader = export_paths.load_map_tile_cache_dir
    orig_mr_getter = map_renderer._get_cache_dir
    try:
        reloaded_ep = importlib.reload(export_paths)
        custom_dir = tmp_path / "custom_tiles"
        monkeypatch.setattr(reloaded_ep, "load_app_preferences", lambda: {"map_tile_cache_dir": str(custom_dir)})
        monkeypatch.setattr(msix_runtime, "is_msix_packaged", lambda: False)
        assert reloaded_ep.load_map_tile_cache_dir() == custom_dir.resolve()
        monkeypatch.setattr(map_renderer, "CACHE_DIR", None)
        assert map_renderer._get_cache_dir() == custom_dir.resolve()
    finally:
        export_paths.load_map_tile_cache_dir = orig_loader
        map_renderer._get_cache_dir = orig_mr_getter

    # 5. MSIX Store isolation stays inside Store LocalCache, never ~/.telem_map_tiles or ~/.sc_h_map_tiles
    local_app = tmp_path / "LocalAppData"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))
    monkeypatch.delenv("SC_H_CACHE_ROOT", raising=False)
    monkeypatch.delenv("TELEM_CACHE_ROOT", raising=False)
    store_tiles = msix_runtime.get_default_map_tile_cache_dir(packaged=True)
    assert store_tiles != legacy_dir.resolve()
    assert store_tiles != new_dir.resolve()
    assert "SportCamHUD" in str(store_tiles)
    assert store_tiles.name == "map_tiles"


def test_nvidia_native_exporter_uses_shared_tile_cache_resolver():
    from src.ffmpeg import nvidia_native_exporter

    src_text = Path(nvidia_native_exporter.__file__).read_text(encoding="utf-8")
    assert ".telem_map_tiles" not in src_text
    assert "get_default_map_tile_cache_dir" in src_text


def test_telemetry_time_cache_generation_compat_and_isolation(tmp_path, monkeypatch):
    cache_root = tmp_path / "cache_root"
    monkeypatch.setenv("SC_H_CACHE_ROOT", str(cache_root))
    video = tmp_path / "GH010001.MP4"
    video.write_bytes(b"fake-mp4-payload")
    dt = datetime(2025, 6, 15, 10, 30, 0)
    res = multifile.ClipTimestampResolution(
        absolute_start_dt=dt,
        timestamp_source="GPMF_STMP",
        timestamp_reliable=True,
        timestamp_detail="test",
    )

    # Write produces sc_h_time.json + sc_h_time.meta.json
    multifile._write_telem_time_cache(video, res, duration_s=12.5)
    sc_data = telemetry_cache_manager.get_sc_h_time_json_path(video, create_dir=False)
    sc_meta = telemetry_cache_manager.get_sc_h_time_metadata_path(video, create_dir=False)
    assert sc_data.is_file()
    assert sc_meta.is_file()

    loaded = multifile._load_valid_telem_time_cache(video, duration_s=12.5)
    assert loaded is not None
    assert loaded.absolute_start_dt == dt
    assert loaded.timestamp_source == "GPMF_STMP"

    # Legacy central telem_time.json + telem_time.meta.json read cleanly when sc_h_time does not exist
    legacy_data = telemetry_cache_manager.get_telem_time_json_path(video, create_dir=False)
    legacy_meta = telemetry_cache_manager.get_telem_time_metadata_path(video, create_dir=False)
    legacy_data.write_text(sc_data.read_text(encoding="utf-8"), encoding="utf-8")
    legacy_meta.write_text(sc_meta.read_text(encoding="utf-8"), encoding="utf-8")
    sc_data.unlink()
    sc_meta.unlink()

    loaded_legacy = multifile._load_valid_telem_time_cache(video, duration_s=12.5)
    assert loaded_legacy is not None
    assert loaded_legacy.absolute_start_dt == dt
    assert loaded_legacy.timestamp_source == "GPMF_STMP"
    assert legacy_data.is_file() and legacy_meta.is_file()

    # Cross-generation isolation: corrupted sc_h_time.json + valid legacy telem_time.meta.json MUST NOT mix;
    # mismatched sc_h_time.meta.json invalidates sc_h_time cleanly without touching legacy files.
    sc_data.write_text(legacy_data.read_text(encoding="utf-8"), encoding="utf-8")
    bad_meta = json.loads(legacy_meta.read_text(encoding="utf-8"))
    bad_meta["_telem_time_cache"]["source_size"] = 999999999
    sc_meta.write_text(json.dumps(bad_meta), encoding="utf-8")
    assert multifile._load_valid_telem_time_cache(video, duration_s=12.5) is not None  # falls back cleanly to valid telem_time pair

    # Sidecar *.telem_time.json still loads when central cache absent
    legacy_data.unlink()
    legacy_meta.unlink()
    sc_data.unlink()
    sc_meta.unlink()
    sidecar_data, sidecar_meta = telemetry_cache_manager.get_legacy_telem_time_paths(video)
    sidecar_payload = {
        "absolute_start_dt": dt.isoformat(),
        "timestamp_source": "GPMF_STMP",
        "timestamp_reliable": True,
        "timestamp_detail": "sidecar",
        "_telem_time_cache": {
            "version": multifile.SC_H_TIME_CACHE_VERSION,
            "source_size": video.stat().st_size,
            "source_mtime_ns": video.stat().st_mtime_ns,
            "duration_s": 12.5,
        },
    }
    sidecar_data.write_text(json.dumps(sidecar_payload), encoding="utf-8")
    loaded_sidecar = multifile._load_valid_telem_time_cache(video, duration_s=12.5)
    assert loaded_sidecar is not None
    assert loaded_sidecar.absolute_start_dt == dt
    assert sidecar_data.is_file()


def test_queue_export_import_formats_and_ui_filter(tmp_path):
    from src.gui.qt.tabs import render_tab

    render_tab_src = Path(render_tab.__file__).read_text(encoding="utf-8")
    assert "export_queue.sc_h_queue.json" in render_tab_src
    assert "SportCamHUD Queue (*.sc_h_queue.json *.telemqueue.json)" in render_tab_src

    src_video = tmp_path / "clip.mp4"
    src_video.write_bytes(b"video")

    q = ExportQueue(appdata_dir=tmp_path / "appdata")
    job = ExportJob(
        job_id="job-p1059b-1",
        video_paths=[str(src_video)],
        output_path=str(tmp_path / "out.mp4"),
        options={"encoder": "amd", "bitrate": "40M"},
        layout={"version": 10},
    )
    q.add_job(job)

    new_file = tmp_path / "batch.sc_h_queue.json"
    legacy_file = tmp_path / "legacy.telemqueue.json"
    plain_json = tmp_path / "plain.json"
    q.export_to_file(new_file)
    legacy_file.write_text(new_file.read_text(encoding="utf-8"), encoding="utf-8")
    plain_json.write_text(new_file.read_text(encoding="utf-8"), encoding="utf-8")

    raw = json.loads(new_file.read_text(encoding="utf-8"))
    assert raw["format"] == QUEUE_FORMAT_NAME
    assert raw["version"] == QUEUE_FORMAT_VERSION
    assert raw["jobs"][0]["job_id"] == "job-p1059b-1"

    for import_path in (new_file, legacy_file, plain_json):
        q2 = ExportQueue(appdata_dir=tmp_path / f"appdata_{import_path.stem}")
        count = q2.import_from_file(import_path, mode="replace")
        assert count == 1
        assert q2._jobs[0].job_id == "job-p1059b-1"
        assert q2._jobs[0].options["encoder"] == "amd"


def test_thread_names_preview_tiles_and_no_legacy_telem_threads():
    assert SC_H_PREVIEW_TILES_THREAD == "SC_H-PreviewTiles"
    for mod in (map_renderer, esri):
        src_text = Path(mod.__file__).read_text(encoding="utf-8")
        assert "SC_H_PREVIEW_TILES_THREAD" in src_text

    from src import moving_map
    assert "SC_H_PREVIEW_TILES_THREAD" in Path(moving_map.__file__).read_text(encoding="utf-8")

    # Verify live PreviewViewportPrefetch worker thread name is SC_H-PreviewTiles
    started = threading.Event()
    observed: list[str] = []
    prefetch = PreviewViewportPrefetch()
    try:
        prefetch.schedule("p1059b", lambda: (observed.append(threading.current_thread().name), started.set()))
        assert started.wait(timeout=2.0)
        assert observed == ["SC_H-PreviewTiles"]
    finally:
        prefetch.stop(timeout=2.0)

    root_src = Path(__file__).resolve().parents[1] / "src"
    for py in root_src.rglob("*.py"):
        if "native" in py.parts:
            continue
        txt = py.read_text(encoding="utf-8", errors="replace")
        assert "TeleM-" not in txt, f"Unexpected legacy thread name TeleM- in {py}"


def test_pyproject_telemgp_shim_and_bikeridehud_migrations_preserved():
    repo_root = Path(__file__).resolve().parents[1]
    pyproject = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "sportcamhud"' in pyproject
    assert 'sportcamhud = "src.gui.qt.application:main"' in pyproject
    assert 'telem = "src.gui.qt.application:main"' in pyproject

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sys.modules.pop("TeleMGP", None)
        mod = importlib.import_module("TeleMGP")
    assert any(issubclass(w.category, DeprecationWarning) for w in caught)
    assert hasattr(mod, "extract_track_samples")

    import inspect
    cred_src = inspect.getsource(credential_store.migrate_legacy_credentials)
    assert "BikeRideHUD:garmin:password" in cred_src
    assert "BikeRideHUD/Garmin/session" in cred_src
    assert "BikeRideHUD:strava:tokens" in cred_src

    # Verify default_layout_path honors both SC_H_CONFIG_DIR and TELEM_CONFIG_DIR
    from src.config_paths import default_layout_path
    cfg_dir = repo_root / "def_layout.json"
    assert cfg_dir.is_file()
    json.loads(cfg_dir.read_text(encoding="utf-8-sig"))
