"""Comprehensive isolated tests for AutoUpdate, SFX launcher, rollback, and PL/EN UI (P10.57A)."""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import zipfile
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from src import auto_update
from src.export_paths import load_app_preferences, update_app_preferences

REPO = Path(__file__).resolve().parent.parent
BUILD_SFX = REPO / "tools" / "build_sfx_exe.py"

DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def minimal_py_runtime(tmp_path_factory) -> Path:
    """Create a tiny self-contained Python 3.14 runtime (~8 MB) for real SFX EXE builds."""
    rt_dir = tmp_path_factory.mktemp("min_py_rt")
    base = Path(sys.base_prefix)
    for name in ("python.exe", "python314.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        src = base / name
        if src.is_file():
            shutil.copy2(src, rt_dir / name)
    lib_dir = base / "Lib"
    with zipfile.ZipFile(rt_dir / "python314.zip", "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in lib_dir.rglob("*.py"):
            rel = f.relative_to(lib_dir).as_posix()
            if rel.startswith((
                "test/", "tests/", "idlelib/", "tkinter/", "turtledemo/",
                "ensurepip/", "site-packages/", "venv/", "unittest/", "pydoc_data/",
            )):
                continue
            zf.write(f, rel)
    return rt_dir


def _build_real_sfx_package(
    out_dir: Path,
    rt_dir: Path,
    *,
    version: str,
    commit: str,
    entry_script: str,
    extra_files: dict[str, bytes] | None = None,
) -> tuple[Path, Path, Path, str]:
    """Build a real portable ZIP, portable_manifest.json, SHA256SUMS.txt, and SFX EXE."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / "stage"
    stage.mkdir()

    for item in rt_dir.iterdir():
        dst = stage / "python" / item.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, dst)

    (stage / "src").mkdir()
    (stage / "src" / "__init__.py").write_bytes(b"")
    (stage / "src" / "version.py").write_text(f"APP_VERSION = '{version}'\n", encoding="utf-8")
    (stage / "SportCamHUD.py").write_text(entry_script, encoding="utf-8")
    (stage / "build_meta.json").write_text(json.dumps({"commit": commit[:7]}), encoding="utf-8")
    (stage / "def_layout.json").write_text(json.dumps({"indicators": {}, "shipped": version}), encoding="utf-8")
    (stage / "presets").mkdir()
    (stage / "presets" / "builtin.json").write_text(json.dumps({"preset": version}), encoding="utf-8")

    sys.path.insert(0, str(REPO / "tools"))
    from runtime_dist_check import LEAN_ICON, REQUIRED_LICENSE_FILES  # noqa: E402
    for rel in REQUIRED_LICENSE_FILES:
        src_lic = REPO / rel
        dst_lic = stage / rel
        dst_lic.parent.mkdir(parents=True, exist_ok=True)
        dst_lic.write_bytes(src_lic.read_bytes() if src_lic.is_file() else b"placeholder")
    lean_dst = stage / LEAN_ICON
    lean_dst.parent.mkdir(parents=True, exist_ok=True)
    lean_dst.write_bytes((REPO / LEAN_ICON).read_bytes())
    if not (stage / "python" / "LICENSE.txt").is_file():
        py_lic = REPO / "python" / "LICENSE.txt"
        (stage / "python" / "LICENSE.txt").write_bytes(py_lic.read_bytes() if py_lic.is_file() else b"PSF")

    for rel, content in (extra_files or {}).items():
        p = stage / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)

    manifest_files = []
    total = 0
    for p in sorted(stage.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(stage).as_posix()
        size = p.stat().st_size
        total += size
        entry: dict[str, object] = {"path": rel, "size": size}
        if not rel.startswith("python/"):
            entry["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
        manifest_files.append(entry)

    manifest_obj = {
        "schema": "sportcamhud_portable_manifest_v3",
        "source_commit": commit,
        "app_version": version,
        "total_bytes": total,
        "files": manifest_files,
    }
    manifest_bytes = json.dumps(manifest_obj, indent=2).encode("utf-8")
    (stage / "portable_manifest.json").write_bytes(manifest_bytes)

    zip_name = f"SportCamHUD-{version}-win64-portable.zip"
    zip_path = out_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, f"SportCamHUD/{p.relative_to(stage).as_posix()}")

    zip_sha = auto_update.sha256_file(zip_path)
    zip_sha_file = out_dir / f"{zip_name}.sha256"
    zip_sha_file.write_text(f"{zip_sha}  {zip_name}\n", encoding="utf-8")

    exe_name = f"SportCamHUD-{version}-win64.exe"
    exe_out_dir = out_dir / "exe"
    file_ver_parts = [p for p in version.split(".")]
    while len(file_ver_parts) < 4:
        file_ver_parts.append("0")
    res = subprocess.run(
        [
            sys.executable,
            str(BUILD_SFX),
            "--zip", str(zip_path),
            "--sha256-file", str(zip_sha_file),
            "--out-dir", str(exe_out_dir),
            "--name", exe_name,
            "--file-version", ".".join(file_ver_parts[:4]),
        ],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert res.returncode == 0, res.stdout + res.stderr

    exe_path = exe_out_dir / exe_name
    exe_sha = auto_update.sha256_file(exe_path)
    manifest_path = stage / "portable_manifest.json"
    sums_path = exe_out_dir / "SHA256SUMS.txt"
    sums_path.write_text(
        f"{exe_sha}  {exe_name}\n"
        f"{zip_sha}  {zip_name}\n"
        f"{auto_update.sha256_file(manifest_path)}  portable_manifest.json\n",
        encoding="utf-8",
    )
    return exe_path, sums_path, manifest_path, exe_sha


class _LocalReleaseServer:
    """In-process loopback HTTP server mimicking GitHub Releases API + asset downloads."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, bytes, dict[str, str]]] = {}
        self.truncate_path: str | None = None
        self.truncate_limit: int = 0
        self.requests: list[tuple[str, dict[str, str]]] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                item = outer.routes.get(self.path)
                if item is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                code, body, headers = item
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k, v)
                if code == 200 and outer.truncate_path == self.path:
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body[: outer.truncate_limit])
                    return
                if code == 200:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if code == 200:
                    self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        class ThreadingHTTP(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True

        self._srv = ThreadingHTTP(("127.0.0.1", 0), Handler)
        self.port = self._srv.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *args):
        self._srv.shutdown()
        self._srv.server_close()

    def set_json(self, path: str, obj: object, status: int = 200) -> None:
        self.routes[path] = (
            status,
            json.dumps(obj).encode("utf-8"),
            {"Content-Type": "application/json"},
        )

    def set_bytes(self, path: str, data: bytes, status: int = 200) -> None:
        self.routes[path] = (
            status,
            data,
            {"Content-Type": "application/octet-stream"},
        )

    def set_redirect(self, path: str, location: str, status: int = 302) -> None:
        self.routes[path] = (status, b"", {"Location": location})


def _make_release_json(
    origin: str,
    *,
    tag_name: str,
    name: str,
    version: str,
    exe_size: int,
    draft: bool = False,
    prerelease: bool = False,
    body: str = "Bugfixes and AutoUpdate.",
    exe_name: str | None = None,
    include_sha: bool = True,
) -> dict:
    asset_exe = exe_name or f"SportCamHUD-{version}-win64.exe"
    assets = [
        {
            "name": asset_exe,
            "size": exe_size,
            "state": "uploaded",
            "browser_download_url": f"{origin}/download/{tag_name}/{asset_exe}",
        }
    ]
    if include_sha:
        assets.append({
            "name": "SHA256SUMS.txt",
            "size": 128,
            "state": "uploaded",
            "browser_download_url": f"{origin}/download/{tag_name}/SHA256SUMS.txt",
        })
    return {
        "tag_name": tag_name,
        "name": name,
        "draft": draft,
        "prerelease": prerelease,
        "body": body,
        "published_at": "2026-12-03T18:00:00Z",
        "assets": assets,
    }


def _snapshot_tree(paths: list[Path]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for p in paths:
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file():
                    hashes[str(f)] = auto_update.sha256_file(f)
        elif p.is_file():
            hashes[str(p)] = auto_update.sha256_file(p)
    return hashes


# ---------------------------------------------------------------------------
# Unit & security tests
# ---------------------------------------------------------------------------

def test_numeric_version_comparison():
    assert auto_update.compare_versions("1.17.10", "1.17.2") > 0
    assert auto_update.compare_versions("1.17.2", "1.17.10") < 0
    assert auto_update.compare_versions("1.18", "1.17.9") > 0
    assert auto_update.compare_versions("1.17", "1.17.0") == 0
    assert auto_update.compare_versions("v1.17.2", "1.17.2") == 0
    assert auto_update.parse_version("1.17.2-rc1") is None
    assert auto_update.parse_version("1.17.2-beta") is None


def test_release_filtering_ignores_dll_runtime_prerelease_and_draft():
    origin = "https://github.com/malcerz/SportCamHUD"
    # 1. Exact real-world NVIDIA DLL release format (nvidia-native-ts-75a6616)
    dll_release = {
        "tag_name": "nvidia-native-ts-75a6616",
        "name": "NVIDIA Native Modern DLL P10.56G (037a9ded)",
        "draft": False,
        "prerelease": False,
        "assets": [{
            "name": "sc-h-nvenc-native-win-x64.zip",
            "size": 1015462,
            "state": "uploaded",
            "browser_download_url": f"{origin}/releases/download/nvidia-native-ts-75a6616/sc-h-nvenc-native-win-x64.zip",
        }],
    }
    st, info, _ = auto_update.parse_release_payload(dll_release, current_version="1.17.1")
    assert st == "ignored_non_app" and info is None

    # 2. Prerelease and Draft releases ignored
    pre_rel = {
        "tag_name": "portable-1.18.0-abcdef1",
        "name": "SportCamHUD 1.18.0",
        "draft": False,
        "prerelease": True,
        "assets": [
            {"name": "SportCamHUD-1.18.0-win64.exe", "size": 1000, "state": "uploaded",
             "browser_download_url": f"{origin}/releases/download/portable-1.18.0-abcdef1/SportCamHUD-1.18.0-win64.exe"},
            {"name": "SHA256SUMS.txt", "size": 100, "state": "uploaded",
             "browser_download_url": f"{origin}/releases/download/portable-1.18.0-abcdef1/SHA256SUMS.txt"},
        ],
    }
    assert auto_update.parse_release_payload(pre_rel, current_version="1.17.2")[0] == "ignored_non_app"

    draft_rel = dict(pre_rel, prerelease=False, draft=True)
    assert auto_update.parse_release_payload(draft_rel, current_version="1.17.2")[0] == "ignored_non_app"

    # 3. Runtime tag ignored even if it had an unexpected exe
    runtime_rel = dict(pre_rel, prerelease=False, tag_name="runtime-1.18.0")
    assert auto_update.parse_release_payload(runtime_rel, current_version="1.17.2")[0] == "ignored_non_app"


def test_security_https_repo_redirect_and_no_token():
    # Reject non-HTTPS, foreign repo, and foreign redirect
    with pytest.raises(auto_update.UpdateError):
        auto_update.validate_remote_url("http://api.github.com/repos/malcerz/SportCamHUD/releases/latest", kind="api")
    with pytest.raises(auto_update.UpdateError):
        auto_update.validate_remote_url("https://api.github.com/repos/other/SportCamHUD/releases/latest", kind="api")
    with pytest.raises(auto_update.UpdateError):
        auto_update.validate_remote_url("https://github.com/other/SportCamHUD/releases/download/v1/a.exe", kind="asset_initial")
    with pytest.raises(auto_update.UpdateError):
        auto_update.validate_remote_url("https://evil.example.com/payload.exe", kind="asset_redirect")
    with pytest.raises(auto_update.UpdateError):
        auto_update.validate_remote_url("http://objects.githubusercontent.com/payload.exe", kind="asset_redirect")

    # Official GitHub download + CDN redirect allowed
    auto_update.validate_remote_url(
        "https://github.com/malcerz/SportCamHUD/releases/download/v1.17.2/SportCamHUD-1.17.2-win64.exe",
        kind="asset_initial",
    )
    auto_update.validate_remote_url(
        "https://objects.githubusercontent.com/github-production-release-asset/12345",
        kind="asset_redirect",
    )

    # Confirm no token headers are sent even if GH_TOKEN is present in env
    with _LocalReleaseServer() as srv:
        srv.set_json(
            "/repos/malcerz/SportCamHUD/releases/latest",
            _make_release_json(srv.origin, tag_name="v1.17.2", name="SportCamHUD 1.17.2", version="1.17.2", exe_size=100),
        )
        old_tok = os.environ.get("GH_TOKEN")
        os.environ["GH_TOKEN"] = "ghp_should_never_be_sent"
        try:
            mgr = auto_update.AutoUpdateManager(
                current_version="1.17.2",
                api_url=f"{srv.origin}/repos/malcerz/SportCamHUD/releases/latest",
            )
            res = mgr.check_now(manual=True)
            assert res.status == "up_to_date"
            assert srv.requests
            assert "authorization" not in srv.requests[0][1]
        finally:
            if old_tok is None:
                os.environ.pop("GH_TOKEN", None)
            else:
                os.environ["GH_TOKEN"] = old_tok


def test_24h_throttle_and_network_errors_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))

    # Default enabled ON, never checked yet -> should auto check
    assert auto_update.load_auto_update_settings()["enabled"] is True
    assert auto_update.should_auto_check() is True

    # Checked 2 hours ago -> skip auto check
    two_hours_ago = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    update_app_preferences({"auto_update_last_check_utc": two_hours_ago})
    assert auto_update.should_auto_check() is False

    # Checked 25 hours ago -> run auto check
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    update_app_preferences({"auto_update_last_check_utc": day_ago})
    assert auto_update.should_auto_check() is True

    # Disabled -> never auto check
    auto_update.save_auto_update_enabled(False)
    assert auto_update.should_auto_check() is False

    # Network failure / rate limit 403 does not raise or crash
    with _LocalReleaseServer() as srv:
        srv.set_json("/repos/malcerz/SportCamHUD/releases/latest", {"message": "rate limit"}, status=403)
        mgr = auto_update.AutoUpdateManager(
            current_version="1.17.2",
            api_url=f"{srv.origin}/repos/malcerz/SportCamHUD/releases/latest",
            updates_root=tmp_path / "updates",
            install_dir=tmp_path / "install",
        )
        res = mgr.check_now(manual=True)
        assert res.status == "error"
        assert "limit" in res.error.lower()

    # Unreachable loopback port ("no internet") handled gracefully
    mgr_offline = auto_update.AutoUpdateManager(
        current_version="1.17.2",
        api_url="http://127.0.0.1:9/repos/malcerz/SportCamHUD/releases/latest",
        updates_root=tmp_path / "updates",
        install_dir=tmp_path / "install",
    )
    res_off = mgr_offline.check_now(manual=True)
    assert res_off.status == "error"
    assert res_off.error


def test_download_failures_bad_sha_truncated_disk_full_and_redirect_rejection(tmp_path, minimal_py_runtime, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))

    exe_v2, sums_v2, manifest_v2, sha_v2 = _build_real_sfx_package(
        tmp_path / "pkg_v2",
        minimal_py_runtime,
        version="1.17.3",
        commit="2222222222222222222222222222222222222222",
        entry_script="print('ok')\n",
    )
    exe_bytes = exe_v2.read_bytes()

    with _LocalReleaseServer() as srv:
        srv.set_json(
            "/repos/malcerz/SportCamHUD/releases/latest",
            _make_release_json(
                srv.origin,
                tag_name="portable-1.17.3-2222222",
                name="SportCamHUD 1.17.3",
                version="1.17.3",
                exe_size=len(exe_bytes),
            ),
        )
        srv.set_bytes("/download/portable-1.17.3-2222222/SportCamHUD-1.17.3-win64.exe", exe_bytes)
        srv.set_bytes("/download/portable-1.17.3-2222222/SHA256SUMS.txt", sums_v2.read_bytes())

        # 1. Insufficient disk space -> blocked before creating .part
        mgr_low_disk = auto_update.AutoUpdateManager(
            current_version="1.17.2",
            api_url=f"{srv.origin}/repos/malcerz/SportCamHUD/releases/latest",
            updates_root=tmp_path / "updates",
            install_dir=tmp_path / "install",
            disk_usage_fn=lambda _p: DiskUsage(10_000_000_000, 9_900_000_000, 100_000_000),
        )
        check = mgr_low_disk.check_now(manual=True)
        assert check.status == "update_available" and check.update is not None
        with pytest.raises(auto_update.UpdateError, match="miejsca"):
            mgr_low_disk.download_and_verify(check.update)
        assert not (tmp_path / "updates" / f"{check.update.asset_name}.part").exists()

        # 2. Bad SHA-256 -> .part rejected and deleted, never promoted to .exe
        bad_sha = ("0" * 64) + f"  {check.update.asset_name}\n"
        srv.set_bytes("/download/portable-1.17.3-2222222/SHA256SUMS.txt", bad_sha.encode("utf-8"))
        mgr = auto_update.AutoUpdateManager(
            current_version="1.17.2",
            api_url=f"{srv.origin}/repos/malcerz/SportCamHUD/releases/latest",
            updates_root=tmp_path / "updates",
            install_dir=tmp_path / "install",
        )
        with pytest.raises(auto_update.UpdateError, match="SHA-256"):
            mgr.download_and_verify(check.update)
        assert not (tmp_path / "updates" / check.update.asset_name).exists()
        assert not (tmp_path / "updates" / f"{check.update.asset_name}.part").exists()

        # 3. Interrupted / truncated download -> .part deleted, no .exe
        srv.set_bytes("/download/portable-1.17.3-2222222/SHA256SUMS.txt", sums_v2.read_bytes())
        srv.truncate_path = "/download/portable-1.17.3-2222222/SportCamHUD-1.17.3-win64.exe"
        srv.truncate_limit = len(exe_bytes) // 2
        with pytest.raises(auto_update.UpdateError, match="niekompletne|przerwane"):
            mgr.download_and_verify(check.update)
        assert not (tmp_path / "updates" / check.update.asset_name).exists()
        assert not (tmp_path / "updates" / f"{check.update.asset_name}.part").exists()

        # 4. Disallowed redirect -> rejected
        srv.truncate_path = None
        srv.set_redirect("/download/portable-1.17.3-2222222/SportCamHUD-1.17.3-win64.exe", "https://evil.example.com/bad.exe")
        with pytest.raises(auto_update.UpdateError, match="host"):
            mgr.download_and_verify(check.update)


# ---------------------------------------------------------------------------
# Real two-package AutoUpdate, preservation, rollback, and anti-downgrade
# ---------------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="Windows SFX AutoUpdate end-to-end test")
def test_real_two_package_autoupdate_preserves_userdata_and_prevents_downgrade(tmp_path, minimal_py_runtime, monkeypatch):
    roaming = tmp_path / "roaming"
    local = tmp_path / "local"
    install_dir = local / "Programs" / "SportCamHUD"
    start_menu = roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("SPORTCAMHUD_INSTALL_DIR", str(install_dir))
    monkeypatch.setenv("SPORTCAMHUD_START_MENU_DIR", str(start_menu))

    # Build v1.17.2 (initial) and v1.17.3 (target update) real SFX EXEs
    v1_script = (
        "import os, pathlib, sys\n"
        "marker = os.environ.get('SPORTCAMHUD_STARTUP_MARKER')\n"
        "if marker:\n"
        "    pathlib.Path(marker).write_text('ok', encoding='utf-8')\n"
        "pathlib.Path(os.environ['TEST_RUN_LOG']).write_text('v1.17.2', encoding='utf-8')\n"
    )
    v2_script = (
        "import os, pathlib, sys, time\n"
        "marker = os.environ.get('SPORTCAMHUD_STARTUP_MARKER')\n"
        "if marker:\n"
        "    pathlib.Path(marker).write_text('ok', encoding='utf-8')\n"
        "cleanup = os.environ.get('SPORTCAMHUD_CLEANUP_INSTALLER')\n"
        "if cleanup:\n"
        "    for _ in range(30):\n"
        "        try:\n"
        "            p = pathlib.Path(cleanup)\n"
        "            if p.exists():\n"
        "                p.unlink()\n"
        "            break\n"
        "        except OSError:\n"
        "            time.sleep(0.2)\n"
        "pathlib.Path(os.environ['TEST_RUN_LOG']).write_text('v1.17.3', encoding='utf-8')\n"
    )

    exe_v1, _, _, _ = _build_real_sfx_package(
        tmp_path / "build_v1",
        minimal_py_runtime,
        version="1.17.2",
        commit="1111111111111111111111111111111111111111",
        entry_script=v1_script,
    )
    exe_v2, sums_v2, manifest_v2, sha_v2 = _build_real_sfx_package(
        tmp_path / "build_v2",
        minimal_py_runtime,
        version="1.17.3",
        commit="2222222222222222222222222222222222222222",
        entry_script=v2_script,
    )

    # 1. Install v1.17.2 into isolated %LOCALAPPDATA%\Programs\SportCamHUD
    r1 = subprocess.run([str(exe_v1), "--sfx-extract-only", "--sfx-quiet"], capture_output=True, text=True, timeout=60)
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert r1.stdout == "" and r1.stderr == ""  # 0 B console output
    assert (install_dir / "SportCamHUD.exe").is_file()
    assert (start_menu / "SportCamHUD.lnk").is_file()

    # 2. Populate user data (prefs, def_layout + custom_texts, modified & custom presets,
    #    export_queue, telemetry_sync, map cache, integrations) and snapshot SHA-256s.
    prefs_file = roaming / "SportCamHUD" / "app_preferences.json"
    prefs_file.parent.mkdir(parents=True, exist_ok=True)
    prefs_file.write_text(json.dumps({"ui_language": "Polski", "auto_update_enabled": True}), encoding="utf-8")

    queue_file = roaming / "SportCamHUD" / "export_queue.json"
    queue_file.write_text(json.dumps({"jobs": [{"job_id": "j1", "status": "pending"}]}), encoding="utf-8")

    def_layout = install_dir / "def_layout.json"
    def_layout.write_text(json.dumps({
        "indicators": {"custom_speed": {"form": "text", "enabled": True}},
        "custom_texts": [{"text": "Moj Własny Napis", "x": 100, "y": 50}],
        "integrations": {"auto_activity_source": "garmin"},
    }), encoding="utf-8")

    mod_preset = install_dir / "presets" / "builtin.json"
    mod_preset.write_text(json.dumps({"user_edited": True}), encoding="utf-8")
    custom_preset = install_dir / "presets" / "my_custom.json"
    custom_preset.write_text(json.dumps({"custom": True}), encoding="utf-8")

    sync_file = local / "SportCamHUD" / "session" / "telemetry_sync.json"
    sync_file.parent.mkdir(parents=True, exist_ok=True)
    sync_file.write_text(json.dumps({"entries": {"abc": {"offset_s": 1.25}}}), encoding="utf-8")

    map_cache_dir = local / "SportCamHUD" / "map_cache"
    map_cache_dir.mkdir(parents=True, exist_ok=True)
    (map_cache_dir / "tile_12_34.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKE_TILE")

    integ_file = local / "SportCamHUD" / "garmin_sso_real_test.json"
    integ_file.write_text(json.dumps({"token": "preserved"}), encoding="utf-8")

    watched = [prefs_file, queue_file, def_layout, mod_preset, custom_preset, sync_file, map_cache_dir, integ_file]
    before_hashes = _snapshot_tree(watched)

    # 3. Serve v1.17.3 via local release server and perform real AutoUpdate
    exe_v2_bytes = exe_v2.read_bytes()
    updates_root = local / "SportCamHUD" / "updates"
    with _LocalReleaseServer() as srv:
        srv.set_json(
            "/repos/malcerz/SportCamHUD/releases/latest",
            {
                **_make_release_json(
                    srv.origin,
                    tag_name="portable-1.17.3-2222222",
                    name="SportCamHUD 1.17.3",
                    version="1.17.3",
                    exe_size=len(exe_v2_bytes),
                ),
                "assets": [
                    {
                        "name": "SportCamHUD-1.17.3-win64.exe",
                        "size": len(exe_v2_bytes),
                        "state": "uploaded",
                        "browser_download_url": f"{srv.origin}/download/portable-1.17.3-2222222/SportCamHUD-1.17.3-win64.exe",
                    },
                    {
                        "name": "SHA256SUMS.txt",
                        "size": sums_v2.stat().st_size,
                        "state": "uploaded",
                        "browser_download_url": f"{srv.origin}/download/portable-1.17.3-2222222/SHA256SUMS.txt",
                    },
                    {
                        "name": "portable_manifest.json",
                        "size": manifest_v2.stat().st_size,
                        "state": "uploaded",
                        "browser_download_url": f"{srv.origin}/download/portable-1.17.3-2222222/portable_manifest.json",
                    },
                ],
            },
        )
        srv.set_bytes("/download/portable-1.17.3-2222222/SportCamHUD-1.17.3-win64.exe", exe_v2_bytes)
        srv.set_bytes("/download/portable-1.17.3-2222222/SHA256SUMS.txt", sums_v2.read_bytes())
        srv.set_bytes("/download/portable-1.17.3-2222222/portable_manifest.json", manifest_v2.read_bytes())

        mgr = auto_update.AutoUpdateManager(
            current_version="1.17.2",
            api_url=f"{srv.origin}/repos/malcerz/SportCamHUD/releases/latest",
            updates_root=updates_root,
            install_dir=install_dir,
        )
        res = mgr.check_now(manual=True)
        assert res.status == "update_available" and res.update is not None

        progress_events: list[tuple[int, int, float, str]] = []
        verified_exe = mgr.download_and_verify(res.update, on_progress=lambda d, t, s, st: progress_events.append((d, t, s, st)))
        assert verified_exe.is_file()
        assert progress_events and progress_events[-1][3] == "verifying"

        run_log = tmp_path / "run_log.txt"
        monkeypatch.setenv("TEST_RUN_LOG", str(run_log))
        proc = mgr.launch_verified_installer(
            verified_exe,
            expected_version="1.17.3",
            expected_size=len(exe_v2_bytes),
            quiet=True,
            wait_pid=0,
        )
        proc.wait(timeout=60)
        assert proc.returncode == 0

    # Wait briefly for relaunched v1.17.3 child to finish writing run_log and deleting installer EXE
    for _ in range(40):
        if run_log.is_file() and not verified_exe.exists():
            break
        time.sleep(0.2)

    assert run_log.read_text(encoding="utf-8") == "v1.17.3"
    assert not verified_exe.exists(), "Downloaded update installer must be cleaned up after success"
    assert not (install_dir.parent / ".SportCamHUD.backup").exists()
    assert not (install_dir.parent / ".SportCamHUD.stage").exists()

    install_marker = json.loads((install_dir / ".sfx_install.json").read_text(encoding="utf-8"))
    assert install_marker["app_version"] == "1.17.3"

    # Note: check_now() updates app_preferences.json (auto_update_last_check_utc), so compare user keys + all other files!
    after_hashes = _snapshot_tree([queue_file, def_layout, mod_preset, custom_preset, sync_file, map_cache_dir, integ_file])
    for k, v in after_hashes.items():
        assert before_hashes[k] == v, f"User file modified during AutoUpdate: {k}"
    assert json.loads(prefs_file.read_text(encoding="utf-8"))["ui_language"] == "Polski"

    # 4. Persistent stub SportCamHUD.exe in install_dir launches v1.17.3 directly
    run_log.unlink()
    r_stub = subprocess.run([str(install_dir / "SportCamHUD.exe")], capture_output=True, text=True, timeout=30)
    assert r_stub.returncode == 0
    assert r_stub.stdout == "" and r_stub.stderr == ""
    assert run_log.read_text(encoding="utf-8") == "v1.17.3"

    # 5. Anti-downgrade: running older AutoUpdate-capable v1.17.2 launcher does NOT overwrite v1.17.3!
    run_log.unlink()
    r_old = subprocess.run([str(exe_v1), "--sfx-quiet"], capture_output=True, text=True, timeout=30)
    assert r_old.returncode == 0
    assert json.loads((install_dir / ".sfx_install.json").read_text(encoding="utf-8"))["app_version"] == "1.17.3"
    assert run_log.read_text(encoding="utf-8") == "v1.17.3"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows SFX rollback test")
def test_rollback_on_new_version_startup_failure_and_preserves_userdata(tmp_path, minimal_py_runtime, monkeypatch):
    roaming = tmp_path / "roaming"
    local = tmp_path / "local"
    install_dir = local / "Programs" / "SportCamHUD"
    start_menu = roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("SPORTCAMHUD_INSTALL_DIR", str(install_dir))
    monkeypatch.setenv("SPORTCAMHUD_START_MENU_DIR", str(start_menu))

    v1_script = (
        "import os, pathlib\n"
        "pathlib.Path(os.environ['TEST_ROLLBACK_LOG']).write_text('v1.17.2-alive', encoding='utf-8')\n"
    )
    # Broken v1.17.3 crashes immediately before writing startup marker!
    v2_broken_script = "import sys\nsys.exit(42)\n"

    exe_v1, _, _, _ = _build_real_sfx_package(
        tmp_path / "rb_v1",
        minimal_py_runtime,
        version="1.17.2",
        commit="1111111111111111111111111111111111111111",
        entry_script=v1_script,
    )
    exe_v2_broken, _, _, _ = _build_real_sfx_package(
        tmp_path / "rb_v2",
        minimal_py_runtime,
        version="1.17.3",
        commit="3333333333333333333333333333333333333333",
        entry_script=v2_broken_script,
    )

    assert subprocess.run([str(exe_v1), "--sfx-extract-only", "--sfx-quiet"], check=False, timeout=60).returncode == 0
    (install_dir / "def_layout.json").write_text('{"custom":"keep_me"}', encoding="utf-8")
    (install_dir / "presets" / "mine.json").write_text('{"mine":1}', encoding="utf-8")
    before = _snapshot_tree([install_dir / "def_layout.json", install_dir / "presets" / "mine.json"])

    # Run broken v1.17.3 -> must detect startup failure and roll back to v1.17.2!
    r_fail = subprocess.run([str(exe_v2_broken), "--sfx-update", "--sfx-relaunch", "--sfx-quiet"], capture_output=True, text=True, timeout=60)
    assert r_fail.returncode != 0

    marker = json.loads((install_dir / ".sfx_install.json").read_text(encoding="utf-8"))
    assert marker["app_version"] == "1.17.2"
    assert not (install_dir.parent / ".SportCamHUD.backup").exists()
    assert not (install_dir.parent / ".SportCamHUD.failed").exists()
    assert _snapshot_tree([install_dir / "def_layout.json", install_dir / "presets" / "mine.json"]) == before

    # Restored v1.17.2 still launches and runs cleanly!
    rb_log = tmp_path / "rb_log.txt"
    monkeypatch.setenv("TEST_ROLLBACK_LOG", str(rb_log))
    assert subprocess.run([str(install_dir / "SportCamHUD.exe")], timeout=30).returncode == 0
    assert rb_log.read_text(encoding="utf-8") == "v1.17.2-alive"


# ---------------------------------------------------------------------------
# GUI Settings, Banner, Export Deferral, Unsaved Prompt, and PL/EN i18n
# ---------------------------------------------------------------------------

def test_gui_update_banner_export_deferral_and_settings_pl_en(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("SPORTCAMHUD_DISABLE_AUTO_UPDATE", "1")

    from src.gui.qt.main_window import MainWindow

    win = MainWindow()
    try:
        # 1. Settings tab has Updates section BEFORE Licenses button
        settings = win._settings_tab
        assert hasattr(settings, "updates_group")
        assert settings.chk_auto_update.isChecked() is True
        assert settings.lbl_app_version.text()
        assert settings.btn_check_updates.isEnabled()
        assert settings.btn_install_update.isHidden()

        layout_widgets = []
        vbox = settings.settings_content.layout()
        for i in range(vbox.count()):
            item = vbox.itemAt(i)
            if item.widget() is not None:
                layout_widgets.append(item.widget())
        assert layout_widgets.index(settings.updates_group) > layout_widgets.index(settings.map_cache_group)

        # 2. Central widget invariant preserved (QMainWindow.centralWidget is tabs)
        assert win.centralWidget() is win.tabs

        # 3. Update notification shown non-blockingly with current, available, changelog, size, Update, Later
        info = auto_update.UpdateInfo(
            current_version="1.17.2",
            available_version="1.17.3",
            tag_name="portable-1.17.3-abcdef0",
            release_name="SportCamHUD 1.17.3",
            changelog="- New feature A\n- Fix B",
            published_at="2026-12-03T18:00:00Z",
            asset_name="SportCamHUD-1.17.3-win64.exe",
            asset_size=650 * 1024 * 1024,
            download_url="https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.3-abcdef0/SportCamHUD-1.17.3-win64.exe",
            sha256_url="https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.3-abcdef0/SHA256SUMS.txt",
        )
        res = auto_update.UpdateCheckResult(
            status="update_available",
            checked_at_utc="2026-12-03T18:05:00Z",
            update=info,
        )
        win._on_update_check_done(res)
        assert not win.update_banner.isHidden()
        assert "1.17.2" in win.update_banner.lbl_summary.text()
        assert "1.17.3" in win.update_banner.lbl_summary.text()
        assert "650.0 MB" in win.update_banner.lbl_summary.text()
        assert "New feature A" in win.update_banner.txt_notes.toPlainText()
        assert not settings.btn_install_update.isHidden()

        # 4. Clicking "Later" hides banner without blocking work
        win.update_banner.btn_later.click()
        assert win.update_banner.isHidden()

        # 5. Export active -> verified installer installation is deferred, never interrupts export
        win._render_state_active = True
        fake_exe = tmp_path / "SportCamHUD-1.17.3-win64.exe"
        fake_exe.write_bytes(b"MZ")
        called_launch = []
        monkeypatch.setattr(win._update_manager, "launch_verified_installer", lambda *a, **kw: called_launch.append(a))
        win._proceed_with_verified_installer(fake_exe, info)
        assert called_launch == []
        assert win._update_manager.is_install_deferred is True
        assert not win.update_banner.isHidden()
        win._deferred_poll_timer.stop()
    finally:
        win.close()


@pytest.mark.parametrize("language", ["pl", "en"])
def test_updates_ui_localized_pl_and_en(language: str, tmp_path: Path):
    code = r"""
import os, sys
from PySide6.QtWidgets import QApplication
from src.export_paths import update_app_preferences
from src.gui.qt.i18n import install_language
from src.gui.qt.tabs.settings_tab import SettingsTab
from src.gui.qt.widgets.update_banner import UpdateBanner
from src.auto_update import UpdateInfo

lang = sys.argv[1]
update_app_preferences({"ui_language": "Polski" if lang == "pl" else "English"})
app = QApplication([])
assert install_language(app) == lang

tab = SettingsTab()
banner = UpdateBanner()
info = UpdateInfo(
    current_version="1.17.2",
    available_version="1.17.3",
    tag_name="v1.17.3",
    release_name="SportCamHUD 1.17.3",
    changelog="Test notes",
    published_at="2026-12-03T18:00:00Z",
    asset_name="SportCamHUD-1.17.3-win64.exe",
    asset_size=100 * 1024 * 1024,
    download_url="https://github.com/malcerz/SportCamHUD/releases/download/v1.17.3/SportCamHUD-1.17.3-win64.exe",
    sha256_url="https://github.com/malcerz/SportCamHUD/releases/download/v1.17.3/SHA256SUMS.txt",
)
banner.show_update_available(info)

if lang == "en":
    assert tab.updates_group.title() == "Updates"
    assert tab.chk_auto_update.text() == "Automatically check for updates"
    assert tab.btn_check_updates.text() == "Check for updates"
    assert tab.lbl_last_update_check.text() == "Never"
    assert banner.btn_update.text() == "Update"
    assert banner.btn_later.text() == "Later"
    assert "update available" in banner.lbl_summary.text().lower()
else:
    assert tab.updates_group.title() == "Aktualizacje"
    assert tab.chk_auto_update.text() == "Automatycznie sprawdzaj aktualizacje"
    assert tab.btn_check_updates.text() == "Sprawdź aktualizacje"
    assert tab.lbl_last_update_check.text() == "Nigdy"
    assert banner.btn_update.text() == "Aktualizuj"
    assert banner.btn_later.text() == "Później"
    assert "dostępna aktualizacja" in banner.lbl_summary.text().lower()
tab.close()
banner.close()
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1", APPDATA=str(tmp_path), LOCALAPPDATA=str(tmp_path / "local"))
    res = subprocess.run([sys.executable, "-c", code, language], capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
    assert res.returncode == 0, res.stdout + res.stderr
