"""Regression tests for Microsoft Store MSIX vs GitHub distribution channels (P10.58A)."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_unpackaged_detection_is_github_channel(monkeypatch):
    from src import auto_update, msix_runtime

    monkeypatch.setattr(msix_runtime, "get_current_package_full_name", lambda: "")
    assert msix_runtime.is_msix_packaged() is False
    assert msix_runtime.get_distribution_channel() == "github"
    assert auto_update.is_store_managed_updates() is False


def test_packaged_detection_is_microsoft_store_channel(monkeypatch):
    from src import auto_update, msix_runtime

    monkeypatch.setattr(
        msix_runtime,
        "get_current_package_full_name",
        lambda: "SportCamHUD_1.17.5.0_x64__testpubid",
    )
    assert msix_runtime.is_msix_packaged() is True
    assert msix_runtime.get_distribution_channel() == "microsoft_store"
    assert auto_update.is_store_managed_updates() is True


def test_msix_writable_paths_isolate_from_github_and_app_root(tmp_path, monkeypatch):
    from src import (
        config_paths,
        export_log,
        export_paths,
        msix_runtime,
        runtime_paths,
        telemetry_cache_manager,
        telemetry_sync,
    )
    from src.ffmpeg import amd_capabilities
    from src.gui import export_queue
    from src.integrations import remote_cache

    app_root = tmp_path / "readonly_pkg"
    app_root.mkdir()
    bundled_layout = app_root / "def_layout.json"
    bundled_layout.write_text('{"bundled": true}\n', encoding="utf-8")

    roaming = tmp_path / "roaming"
    local = tmp_path / "local"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("TELEM_CONFIG_DIR", raising=False)
    monkeypatch.delenv("TELEM_CACHE_ROOT", raising=False)
    monkeypatch.setattr(runtime_paths, "_APP_ROOT", app_root)

    # 1. GitHub (unpackaged) keeps app_root/def_layout.json read-only as distribution template
    # and isolates writable user def_layout.json under LOCALAPPDATA/SportCamHUD/config
    monkeypatch.setattr(msix_runtime, "get_current_package_full_name", lambda: "")
    assert export_paths.preferences_path() == roaming / "SportCamHUD" / "app_preferences.json"
    assert export_queue._appdata_dir() == roaming / "SportCamHUD"
    assert telemetry_cache_manager.get_cache_root() == local / "SportCamHUD" / "cache"
    assert export_log.get_user_logs_dir() == local / "SportCamHUD" / "logs"
    assert amd_capabilities.get_capabilities_cache_path() == local / "SportCamHUD" / "gpu_capabilities.json"
    assert remote_cache.get_remote_cache_root() == local / "SportCamHUD" / "remote_telemetry"
    assert telemetry_sync._store_path() == local / "SportCamHUD" / "session" / "telemetry_sync.json"
    assert config_paths.distribution_layout_path(app_root) == bundled_layout
    unpackaged_user_layout = config_paths.default_layout_path(app_root)
    assert unpackaged_user_layout == local / "SportCamHUD" / "config" / "def_layout.json"
    assert unpackaged_user_layout.read_text(encoding="utf-8") == '{"bundled": true}\n'
    assert bundled_layout.read_text(encoding="utf-8") == '{"bundled": true}\n'

    # 2. Store (MSIX packaged) isolates every writable path and keeps app_root read-only
    monkeypatch.setattr(
        msix_runtime,
        "get_current_package_full_name",
        lambda: "SportCamHUD_1.17.5.0_x64__testpubid",
    )
    assert export_paths.preferences_path() == roaming / "SportCamHUD" / "Store" / "app_preferences.json"
    assert export_queue._appdata_dir() == roaming / "SportCamHUD" / "Store"
    assert telemetry_cache_manager.get_cache_root() == local / "SportCamHUD" / "Store" / "cache"
    assert export_log.get_user_logs_dir() == local / "SportCamHUD" / "Store" / "logs"
    assert amd_capabilities.get_capabilities_cache_path() == local / "SportCamHUD" / "Store" / "gpu_capabilities.json"
    assert remote_cache.get_remote_cache_root() == local / "SportCamHUD" / "Store" / "remote_telemetry"
    assert telemetry_sync._store_path() == local / "SportCamHUD" / "Store" / "session" / "telemetry_sync.json"
    assert msix_runtime.get_default_map_tile_cache_dir() == (local / "SportCamHUD" / "Store" / "cache" / "map_tiles").resolve()

    user_layout = config_paths.default_layout_path(app_root)
    assert user_layout == local / "SportCamHUD" / "Store" / "config" / "def_layout.json"
    assert user_layout.read_text(encoding="utf-8") == '{"bundled": true}\n'
    assert bundled_layout.read_text(encoding="utf-8") == '{"bundled": true}\n'


def test_github_to_store_migration_is_non_destructive_and_idempotent(tmp_path, monkeypatch):
    from src import msix_runtime

    app_root = tmp_path / "pkg"
    (app_root / "presets").mkdir(parents=True)
    (app_root / "def_layout.json").write_text('{"bundled": true}\n', encoding="utf-8")
    (app_root / "presets" / "cycling_dashboard_v1.json").write_text('{"builtin": 1}\n', encoding="utf-8")

    gh_roaming = tmp_path / "gh_roaming" / "SportCamHUD"
    gh_local = tmp_path / "gh_local" / "SportCamHUD"
    gh_install = tmp_path / "gh_install"
    (gh_roaming).mkdir(parents=True)
    (gh_local / "session").mkdir(parents=True)
    (gh_install / "presets").mkdir(parents=True)

    (gh_install / "def_layout.json").write_text('{"user_layout": true}\n', encoding="utf-8")
    (gh_install / "presets" / "cycling_dashboard_v1.json").write_text('{"builtin": 1}\n', encoding="utf-8")
    (gh_install / "presets" / "my_custom.json").write_text('{"custom": 42}\n', encoding="utf-8")
    gh_prefs = {
        "ui_language": "Polski",
        "startup_preset": str(gh_install / "presets" / "my_custom.json"),
        "hud_profiles": [
            str(gh_install / "presets" / "my_custom.json"),
            str(tmp_path / "external" / "road_profile.json"),
        ],
        "map_tile_cache_dir": str((Path.home() / ".telem_map_tiles").resolve()),
        "auto_update_enabled": True,
        "auto_update_last_status": "update_available",
    }
    (gh_roaming / "app_preferences.json").write_text(json.dumps(gh_prefs), encoding="utf-8")
    (gh_roaming / "export_queue.json").write_text('{"jobs": [{"id": "j1"}]}\n', encoding="utf-8")
    (gh_local / "session" / "telemetry_sync.json").write_text('{"schema": 1}\n', encoding="utf-8")

    st_roaming = tmp_path / "st_roaming" / "SportCamHUD" / "Store"
    st_local = tmp_path / "st_local" / "SportCamHUD" / "Store"

    monkeypatch.setattr(msix_runtime, "get_current_package_full_name", lambda: "Pkg_1.0_x64__abc")
    res = msix_runtime.migrate_github_user_data_to_store(
        bundled_app_root=app_root,
        github_roaming_dir=gh_roaming,
        github_local_dir=gh_local,
        github_install_dir=gh_install,
        store_roaming_dir=st_roaming,
        store_local_dir=st_local,
        force=True,
    )
    assert "app_preferences.json" in res["copied"]
    assert "export_queue.json" in res["copied"]
    assert res["presets_copied"] == ["my_custom.json"]

    # Custom preset migrated, unmodified built-in preset NOT duplicated
    assert (st_local / "presets" / "my_custom.json").is_file()
    assert not (st_local / "presets" / "cycling_dashboard_v1.json").exists()
    # Active def_layout copied
    assert (st_local / "config" / "def_layout.json").read_text(encoding="utf-8") == '{"user_layout": true}\n'
    # Store prefs cleaned of GitHub update state and pointing to migrated preset
    migrated_prefs = json.loads((st_roaming / "app_preferences.json").read_text(encoding="utf-8"))
    assert migrated_prefs["ui_language"] == "Polski"
    assert "auto_update_enabled" not in migrated_prefs
    assert "map_tile_cache_dir" not in migrated_prefs
    assert migrated_prefs["startup_preset"] == str(st_local / "presets" / "my_custom.json")
    assert migrated_prefs["hud_profiles"] == [
        str(st_local / "presets" / "my_custom.json"),
        str(tmp_path / "external" / "road_profile.json"),
    ]

    # Source GitHub files untouched
    assert json.loads((gh_roaming / "app_preferences.json").read_text(encoding="utf-8"))["auto_update_enabled"] is True

    # Second run is idempotent and does not overwrite modified Store files
    (st_local / "config" / "def_layout.json").write_text('{"store_edited": true}\n', encoding="utf-8")
    res2 = msix_runtime.migrate_github_user_data_to_store(
        bundled_app_root=app_root,
        github_roaming_dir=gh_roaming,
        github_local_dir=gh_local,
        github_install_dir=gh_install,
        store_roaming_dir=st_roaming,
        store_local_dir=st_local,
        force=True,
    )
    assert res2.get("skipped") == "marker_exists"
    assert (st_local / "config" / "def_layout.json").read_text(encoding="utf-8") == '{"store_edited": true}\n'


def test_msix_incremental_hud_profiles_migration_after_v2_marker_preserves_store_prefs(tmp_path, monkeypatch):
    from src import msix_runtime

    app_root = tmp_path / "pkg"
    (app_root / "presets").mkdir(parents=True)
    (app_root / "def_layout.json").write_text('{"bundled": true}\n', encoding="utf-8")

    gh_roaming = tmp_path / "gh_roaming" / "SportCamHUD"
    gh_local = tmp_path / "gh_local" / "SportCamHUD"
    gh_install = tmp_path / "gh_install"
    gh_roaming.mkdir(parents=True)
    (gh_local / "presets").mkdir(parents=True)
    (gh_install / "presets").mkdir(parents=True)

    st_roaming = tmp_path / "st_roaming" / "SportCamHUD" / "Store"
    st_local = tmp_path / "st_local" / "SportCamHUD" / "Store"
    st_roaming.mkdir(parents=True)
    st_local.mkdir(parents=True)

    # Simulate an existing 1.19.1 MSIX install where v2 marker and Store prefs already exist,
    # without any hud_profiles key yet.
    (st_local / ".migrated_from_github_v2.json").write_text(
        json.dumps({"migrated_utc": "2026-12-16T20:00:00+00:00", "copied": ["app_preferences.json"]}),
        encoding="utf-8",
    )
    store_prefs_initial = {
        "ui_language": "English",
        "ui_theme": "Ciemny",
        "default_export_dir": "E:/StoreExports",
        "startup_preset": str(st_local / "presets" / "store_only.json"),
    }
    (st_roaming / "app_preferences.json").write_text(json.dumps(store_prefs_initial), encoding="utf-8")

    # GitHub side now has hud_profiles (one in gh_local/presets, one external).
    custom_gh_preset = gh_local / "presets" / "gh_route.json"
    custom_gh_preset.write_text('{"indicators": {"speed_text": {"enabled": true}}}\n', encoding="utf-8")
    ext_preset = tmp_path / "external" / "gravel.json"
    ext_preset.parent.mkdir(parents=True)
    ext_preset.write_text('{"indicators": {"fit_power_text": {"enabled": true}}}\n', encoding="utf-8")

    gh_prefs = {
        "ui_language": "Polski",
        "ui_theme": "Jasny",
        "default_export_dir": "D:/GitHubExports",
        "hud_profiles": [str(custom_gh_preset), str(ext_preset)],
    }
    (gh_roaming / "app_preferences.json").write_text(json.dumps(gh_prefs), encoding="utf-8")

    monkeypatch.setattr(msix_runtime, "get_current_package_full_name", lambda: "Pkg_1.19.2_x64__abc")
    res = msix_runtime.migrate_github_user_data_to_store(
        bundled_app_root=app_root,
        github_roaming_dir=gh_roaming,
        github_local_dir=gh_local,
        github_install_dir=gh_install,
        store_roaming_dir=st_roaming,
        store_local_dir=st_local,
        force=True,
    )
    assert res.get("migrated_incremental") == ["hud_profiles"]
    assert (st_local / "presets" / "gh_route.json").is_file()

    merged_store_prefs = json.loads((st_roaming / "app_preferences.json").read_text(encoding="utf-8"))
    # Existing Store preferences MUST NOT be overwritten
    assert merged_store_prefs["ui_language"] == "English"
    assert merged_store_prefs["ui_theme"] == "Ciemny"
    assert merged_store_prefs["default_export_dir"] == "E:/StoreExports"
    assert merged_store_prefs["startup_preset"] == str(st_local / "presets" / "store_only.json")
    assert merged_store_prefs["hud_profiles"] == [
        str(st_local / "presets" / "gh_route.json"),
        str(ext_preset),
    ]

    # If user subsequently clears hud_profiles in Store, re-running migration must NOT re-add them
    merged_store_prefs["hud_profiles"] = []
    (st_roaming / "app_preferences.json").write_text(json.dumps(merged_store_prefs), encoding="utf-8")
    res2 = msix_runtime.migrate_github_user_data_to_store(
        bundled_app_root=app_root,
        github_roaming_dir=gh_roaming,
        github_local_dir=gh_local,
        github_install_dir=gh_install,
        store_roaming_dir=st_roaming,
        store_local_dir=st_local,
        force=True,
    )
    assert res2.get("skipped") == "marker_exists"
    after_prefs = json.loads((st_roaming / "app_preferences.json").read_text(encoding="utf-8"))
    assert after_prefs["hud_profiles"] == []



def test_store_channel_disables_github_autoupdate_and_settings_ui(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from src import auto_update
    from src.gui.qt.i18n import install_language
    from src.gui.qt.tabs.settings_tab import SettingsTab

    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(auto_update, "is_store_managed_updates", lambda: True)

    assert auto_update.should_auto_check() is False
    mgr = auto_update.AutoUpdateManager()
    res = mgr.check_now(manual=True)
    assert res.status == "store_managed"

    info = auto_update.UpdateInfo(
        current_version="1.17.5",
        available_version="1.17.6",
        tag_name="portable-1.17.6",
        release_name="1.17.6",
        changelog="",
        published_at="",
        asset_name="SportCamHUD-1.17.6-win64.exe",
        asset_size=100,
        download_url="https://github.com/malcerz/SportCamHUD/releases/download/x/SportCamHUD-1.17.6-win64.exe",
        sha256_url="https://github.com/malcerz/SportCamHUD/releases/download/x/SHA256SUMS.txt",
    )
    import pytest
    with pytest.raises(auto_update.UpdateError, match="Microsoft Store"):
        mgr.download_and_verify(info)
    with pytest.raises(auto_update.UpdateError, match="Microsoft Store"):
        mgr.launch_verified_installer(tmp_path / "fake.exe", expected_sha256="a" * 64, expected_version="1.17.6", expected_size=100)

    app = QApplication.instance() or QApplication([])
    install_language(app)
    tab = SettingsTab()
    assert tab.lbl_store_updates.isHidden() is False
    assert tab.chk_auto_update.isHidden() is True
    assert tab.btn_check_updates.isHidden() is True
    assert tab.btn_install_update.isHidden() is True


def test_msix_manifest_template_and_assets_exist(tmp_path):
    import xml.etree.ElementTree as ET
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import build_msix_release as bmr

    assert bmr.to_four_part_version("1.17.5") == "1.17.5.0"
    assert bmr.to_four_part_version("1.17.5.2") == "1.17.5.2"

    manifest_path = bmr.render_appx_manifest(
        tmp_path,
        identity_name="Test.App",
        publisher="CN=TestPub",
        publisher_display_name="Test & Co",
        version_4part="1.17.5.0",
    )
    root = ET.fromstring(manifest_path.read_text(encoding="utf-8"))
    ns = {
        "m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
    }
    ident = root.find("m:Identity", ns)
    assert ident is not None
    assert ident.attrib["Name"] == "Test.App"
    assert ident.attrib["Publisher"] == "CN=TestPub"
    assert ident.attrib["Version"] == "1.17.5.0"
    assert ident.attrib["ProcessorArchitecture"] == "x64"
    assert root.find(".//rescap:Capability[@Name='runFullTrust']", ns) is not None
    assert root.find(".//m:Capability[@Name='internetClient']", ns) is not None
    bmr.copy_store_assets(tmp_path)
    assert (tmp_path / "Assets" / "Square150x150Logo.png").is_file()
    assert (tmp_path / "Assets" / "Square44x44Logo.png").is_file()
    assert (tmp_path / "Assets" / "StoreLogo.png").is_file()
    assert (tmp_path / "Assets" / "Wide310x150Logo.png").is_file()


def test_render_preparation_and_compass_never_use_relative_or_app_root_cache(tmp_path, monkeypatch):
    from src import msix_runtime, render_preparation, telemetry_compass_orientation

    local = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("TELEM_CACHE_ROOT", raising=False)
    monkeypatch.setattr(msix_runtime, "get_current_package_full_name", lambda: "Pkg_1.0_x64__abc")

    cdir = render_preparation.RenderPreparationService.get_cache_dir("abc123")
    assert cdir == local / "SportCamHUD" / "Store" / "cache" / "render_telemetry" / "abc123"
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"test")
    folder, *_ = telemetry_compass_orientation._get_orientation_cache_paths(clip)
    assert folder == local / "SportCamHUD" / "Store" / "cache" / "compass_orientation"

