"""P10.59L6 tests: separation of distribution/user layout, font & graphic retention, and Apply script."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def test_unpackaged_user_layout_keeps_private_font_across_distribution_update(tmp_path, monkeypatch):
    from src import config_paths, msix_runtime, runtime_paths

    app_root = tmp_path / "app"
    app_root.mkdir()
    dist_layout = {"indicators": {"speed_text": {"enabled": True, "font": "Arial"}}}
    (app_root / "def_layout.json").write_text(json.dumps(dist_layout, indent=2), encoding="utf-8")

    local = tmp_path / "local"
    roaming = tmp_path / "roaming"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.delenv("SC_H_CONFIG_DIR", raising=False)
    monkeypatch.delenv("TELEM_CONFIG_DIR", raising=False)
    monkeypatch.setattr(runtime_paths, "_APP_ROOT", app_root)
    monkeypatch.setattr(msix_runtime, "get_current_package_full_name", lambda: "")

    # Initial boot seeds user layout from distribution template
    user_layout_path = config_paths.default_layout_path(app_root)
    assert user_layout_path == local / "SportCamHUD" / "config" / "def_layout.json"
    assert config_paths.distribution_layout_path(app_root) == app_root / "def_layout.json"

    # User customizes private font (Digital-7) and preset in per-user dirs
    custom_layout = json.loads(user_layout_path.read_text(encoding="utf-8"))
    custom_layout["indicators"]["speed_text"]["font"] = "Digital-7 Mono PL"
    user_layout_path.write_text(json.dumps(custom_layout, indent=2), encoding="utf-8")

    user_presets = msix_runtime.get_user_presets_dir(packaged=False)
    user_presets.mkdir(parents=True, exist_ok=True)
    user_preset = user_presets / "my_digital7_preset.json"
    user_preset.write_text(json.dumps({"indicators": {"speed_text": {"font": "Digital-7 Mono PL"}}}), encoding="utf-8")

    # Distribution template is replaced by update with Arial again
    dist_update = {"indicators": {"speed_text": {"enabled": True, "font": "Arial"}}, "new_field": 123}
    (app_root / "def_layout.json").write_text(json.dumps(dist_update, indent=2), encoding="utf-8")

    # Reloading user default layout preserves user's Digital-7 font and preset
    resolved_after = config_paths.default_layout_path(app_root)
    assert resolved_after == user_layout_path
    loaded = json.loads(resolved_after.read_text(encoding="utf-8"))
    assert loaded["indicators"]["speed_text"]["font"] == "Digital-7 Mono PL"
    assert json.loads(user_preset.read_text(encoding="utf-8"))["indicators"]["speed_text"]["font"] == "Digital-7 Mono PL"

    # Digital-7 font binaries must NOT be shipped in the distribution repo
    assert not any("digital-7" in p.name.lower() for p in REPO.rglob("*.ttf"))
    assert not any("digital-7" in p.name.lower() for p in REPO.rglob("*.otf"))


def test_msix_migration_prefers_unpackaged_local_user_layout_and_presets(tmp_path, monkeypatch):
    from src import msix_runtime

    app_root = tmp_path / "pkg"
    (app_root / "presets").mkdir(parents=True)
    (app_root / "def_layout.json").write_text('{"font":"Arial"}\n', encoding="utf-8")

    gh_roaming = tmp_path / "gh_roaming" / "SportCamHUD"
    gh_local = tmp_path / "gh_local" / "SportCamHUD"
    gh_install = tmp_path / "gh_install"
    gh_roaming.mkdir(parents=True)
    (gh_local / "config").mkdir(parents=True)
    (gh_local / "presets").mkdir(parents=True)
    gh_install.mkdir(parents=True)

    (gh_install / "def_layout.json").write_text('{"font":"Arial"}\n', encoding="utf-8")
    (gh_local / "config" / "def_layout.json").write_text('{"font":"Digital-7 Mono PL"}\n', encoding="utf-8")
    (gh_local / "presets" / "user_ride.json").write_text('{"font":"Digital-7 Mono PL"}\n', encoding="utf-8")
    (gh_roaming / "app_preferences.json").write_text(
        json.dumps({"startup_preset": str(gh_local / "presets" / "user_ride.json")}),
        encoding="utf-8",
    )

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
    assert "def_layout.json (github-user)" in res["copied"]
    assert res["presets_copied"] == ["user_ride.json"]
    assert json.loads((st_local / "config" / "def_layout.json").read_text(encoding="utf-8"))["font"] == "Digital-7 Mono PL"
    assert json.loads((st_roaming / "app_preferences.json").read_text(encoding="utf-8"))["startup_preset"] == str(
        st_local / "presets" / "user_ride.json"
    )


def _build_minimal_sfx(out_dir: Path, *, version: str, commit: str, wzor_bytes: bytes) -> Path:
    import hashlib
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / "stage"
    stage.mkdir()
    base = Path(sys.base_prefix)
    py_dir = stage / "python"
    py_dir.mkdir(parents=True, exist_ok=True)
    for name in ("python.exe", "python314.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        src = base / name
        if src.is_file():
            shutil.copy2(src, py_dir / name)
    lib_dir = base / "Lib"
    with zipfile.ZipFile(py_dir / "python314.zip", "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in lib_dir.rglob("*.py"):
            rel = f.relative_to(lib_dir).as_posix()
            if rel.startswith((
                "test/", "tests/", "idlelib/", "tkinter/", "turtledemo/",
                "ensurepip/", "site-packages/", "venv/", "unittest/", "pydoc_data/",
            )):
                continue
            zf.write(f, rel)

    (stage / "src").mkdir()
    (stage / "src" / "__init__.py").write_bytes(b"")
    (stage / "src" / "version.py").write_text(f"APP_VERSION = '{version}'\n", encoding="utf-8")
    (stage / "SportCamHUD.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
    (stage / "build_meta.json").write_text(json.dumps({"commit": commit[:7]}), encoding="utf-8")
    (stage / "def_layout.json").write_text(json.dumps({"indicators": {}, "shipped": version}), encoding="utf-8")
    (stage / "presets").mkdir()
    (stage / "presets" / "builtin.json").write_text(json.dumps({"preset": version}), encoding="utf-8")
    (stage / "wzor").mkdir()
    (stage / "wzor" / "rower_ico.png").write_bytes(wzor_bytes)

    sys.path.insert(0, str(REPO / "tools"))
    from runtime_dist_check import REQUIRED_LICENSE_FILES
    for rel in REQUIRED_LICENSE_FILES:
        src_lic = REPO / rel
        dst_lic = stage / rel
        dst_lic.parent.mkdir(parents=True, exist_ok=True)
        dst_lic.write_bytes(src_lic.read_bytes() if src_lic.is_file() else b"placeholder")
    if not (py_dir / "LICENSE.txt").is_file():
        py_lic = REPO / "python" / "LICENSE.txt"
        (py_dir / "LICENSE.txt").write_bytes(py_lic.read_bytes() if py_lic.is_file() else b"PSF")

    manifest_files = []
    total = 0
    for p in sorted(stage.rglob("*")):
        if p.is_file():
            rel = p.relative_to(stage).as_posix()
            size = p.stat().st_size
            total += size
            entry: dict[str, object] = {"path": rel, "size": size}
            if not rel.startswith("python/"):
                entry["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
            manifest_files.append(entry)
    (stage / "portable_manifest.json").write_text(
        json.dumps({"schema": "sportcamhud_portable_manifest_v3", "source_commit": commit, "app_version": version,
                    "total_bytes": total, "files": manifest_files}, indent=2),
        encoding="utf-8",
    )
    zip_name = f"SportCamHUD-{version}-win64-portable.zip"
    zip_path = out_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, f"SportCamHUD/{p.relative_to(stage).as_posix()}")
    zip_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    sha_file = out_dir / f"{zip_name}.sha256"
    sha_file.write_text(f"{zip_sha}  {zip_name}\n", encoding="utf-8")
    exe_out = out_dir / "exe"
    exe_name = f"SportCamHUD-{version}-win64.exe"
    res = subprocess.run(
        [sys.executable, str(REPO / "tools" / "build_sfx_exe.py"),
         "--zip", str(zip_path), "--sha256-file", str(sha_file),
         "--out-dir", str(exe_out), "--name", exe_name, "--file-version", f"{version}.0"],
        capture_output=True, text=True, timeout=120,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    return exe_out / exe_name


def test_sfx_autoupdate_preserves_custom_font_layout_presets_and_graphics(tmp_path, monkeypatch):
    roaming = tmp_path / "roaming"
    local = tmp_path / "local"
    install_dir = local / "Programs" / "SportCamHUD"
    start_menu = roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("SPORTCAMHUD_INSTALL_DIR", str(install_dir))
    monkeypatch.setenv("SPORTCAMHUD_START_MENU_DIR", str(start_menu))
    shipped_icon = (REPO / "wzor" / "rower_ico.png").read_bytes()

    exe_v1 = _build_minimal_sfx(
        tmp_path / "v1", version="1.18.0", commit="1111111111111111111111111111111111111111", wzor_bytes=shipped_icon
    )
    exe_v2 = _build_minimal_sfx(
        tmp_path / "v2", version="1.19.0", commit="2222222222222222222222222222222222222222", wzor_bytes=shipped_icon
    )

    assert subprocess.run([str(exe_v1), "--sfx-extract-only", "--sfx-quiet"], timeout=60).returncode == 0
    # User customizes private config def_layout.json, legacy install def_layout.json, preset, graphic, and font file
    private_cfg = local / "SportCamHUD" / "config" / "def_layout.json"
    private_cfg.parent.mkdir(parents=True, exist_ok=True)
    private_cfg.write_text('{"indicators":{"speed_text":{"font":"Digital-7 Mono PL"}}}', encoding="utf-8")
    (install_dir / "def_layout.json").write_text('{"indicators":{"speed_text":{"font":"Digital-7"}}}', encoding="utf-8")
    (install_dir / "presets" / "custom_user.json").write_text('{"custom":1}', encoding="utf-8")
    custom_gfx = install_dir / "wzor" / "custom_club_logo.png"
    custom_gfx.write_bytes(b"USER-GRAPHIC-PNG")
    custom_font = install_dir / "fonts" / "custom_user_font.ttf"
    custom_font.parent.mkdir(parents=True, exist_ok=True)
    custom_font.write_bytes(b"USER-FONT-DATA")

    r_upd = subprocess.run([str(exe_v2), "--sfx-update", "--sfx-quiet"], capture_output=True, text=True, timeout=60)
    assert r_upd.returncode == 0, r_upd.stdout + r_upd.stderr

    assert json.loads(private_cfg.read_text(encoding="utf-8"))["indicators"]["speed_text"]["font"] == "Digital-7 Mono PL"
    assert json.loads((install_dir / "def_layout.json").read_text(encoding="utf-8"))["indicators"]["speed_text"]["font"] == "Digital-7"
    assert (install_dir / "presets" / "custom_user.json").read_text(encoding="utf-8") == '{"custom":1}'
    assert custom_gfx.read_bytes() == b"USER-GRAPHIC-PNG"
    assert custom_font.read_bytes() == b"USER-FONT-DATA"
    # Canonical shipped asset stays intact
    assert (install_dir / "wzor" / "rower_ico.png").read_bytes() == shipped_icon


def test_apply_script_existing_checkout_and_clone_fresh_offline(tmp_path):
    apply_ps1 = REPO / "tools" / "Apply_P10_59L4_Validation.ps1"
    assert apply_ps1.is_file()

    # Build a small isolated source git repository (with real signed local python DLLs available offline)
    src_repo = tmp_path / "src_repo"
    src_repo.mkdir()
    (src_repo / "def_layout.json").write_text('{"indicators":{"speed_text":{"font":"Arial"}}}', encoding="utf-8")
    (src_repo / "wzor").mkdir()
    (src_repo / "wzor" / "rower_ico.png").write_bytes(b"SHIPPED")
    subprocess.run(["git", "init", "-b", "main", str(src_repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(src_repo), "config", "user.email", "test@local"], check=True)
    subprocess.run(["git", "-C", str(src_repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(src_repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(src_repo), "commit", "-m", "init"], check=True, capture_output=True)

    # Incremental update ZIP overriding def_layout.json with Arial
    bundle = tmp_path / "inc_update.zip"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("def_layout.json", '{"indicators":{"speed_text":{"font":"Arial"}}}')
        zf.writestr("wzor/rower_ico.png", b"SHIPPED-V2")

    # Case A: Existing checkout with missing msvcp140/vcruntime140/vcruntime140_1/python3*.dll
    # and user customizations (dirty def_layout.json with private font + extra graphic in wzor/)
    existing = tmp_path / "existing_checkout"
    subprocess.run(["git", "clone", str(src_repo), str(existing)], check=True, capture_output=True)
    (existing / "runtime" / "generic" / "bin").mkdir(parents=True)
    (existing / "def_layout.json").write_text('{"indicators":{"speed_text":{"font":"Digital-7 Mono PL"}}}', encoding="utf-8")
    (existing / "wzor" / "my_icon.png").write_bytes(b"CUSTOM-ICON")

    iso_local = tmp_path / "iso_local"
    iso_roaming = tmp_path / "iso_roaming"
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(iso_local)
    env["APPDATA"] = str(iso_roaming)

    res_exist = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(apply_ps1),
            "-TargetPath",
            str(existing),
            "-SourceRepo",
            str(REPO),
            "-BundleZip",
            str(bundle),
            "-SkipDistCheck",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=90,
    )
    assert res_exist.returncode == 0, res_exist.stdout + res_exist.stderr

    # All required app-local DLLs provisioned offline
    for dll in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "python3.dll"):
        assert (existing / "python" / dll).is_file(), f"Missing python/{dll}"
    assert any(p.name.lower().startswith("python3") and p.name.lower() != "python3.dll" for p in (existing / "python").glob("python3*.dll"))
    for dll in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        assert (existing / "runtime" / "generic" / "bin" / dll).is_file(), f"Missing generic/bin/{dll}"

    # User's private font was migrated cleanly to isolated LOCALAPPDATA/SportCamHUD/config/def_layout.json
    migrated_user_layout = iso_local / "SportCamHUD" / "config" / "def_layout.json"
    assert migrated_user_layout.is_file()
    assert json.loads(migrated_user_layout.read_text(encoding="utf-8"))["indicators"]["speed_text"]["font"] == "Digital-7 Mono PL"
    # Custom wzor graphic kept, shipped wzor updated
    assert (existing / "wzor" / "my_icon.png").read_bytes() == b"CUSTOM-ICON"
    assert (existing / "wzor" / "rower_ico.png").read_bytes() == b"SHIPPED-V2"

    # Case B: -CloneFresh ALSO provisions required DLLs offline and preserves private LOCALAPPDATA user layout
    fresh = tmp_path / "fresh_clone"
    res_fresh = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(apply_ps1),
            "-CloneFresh",
            "-TargetPath",
            str(fresh),
            "-SourceRepo",
            str(src_repo),
            "-Branch",
            "main",
            "-SkipDistCheck",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=90,
    )
    assert res_fresh.returncode == 0, res_fresh.stdout + res_fresh.stderr
    for dll in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "python3.dll"):
        assert (fresh / "python" / dll).is_file(), f"Missing fresh python/{dll}"
    assert any(p.name.lower().startswith("python3") and p.name.lower() != "python3.dll" for p in (fresh / "python").glob("python3*.dll"))
    # User's Digital-7 font in LOCALAPPDATA stayed untouched after fresh clone
    assert json.loads(migrated_user_layout.read_text(encoding="utf-8"))["indicators"]["speed_text"]["font"] == "Digital-7 Mono PL"


def test_apply_script_prefers_py314_checks_test_exit_code_and_protects_bundle_history(tmp_path):
    apply_ps1 = REPO / "tools" / "Apply_P10_59L4_Validation.ps1"

    # Build a repo with c0 -> c1 -> c2, and an incremental bundle c1..c2
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(upstream)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(upstream), "config", "user.email", "test@local"], check=True)
    subprocess.run(["git", "-C", str(upstream), "config", "user.name", "Test"], check=True)
    (upstream / "a.txt").write_text("c0\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(upstream), "add", "."], check=True)
    subprocess.run(["git", "-C", str(upstream), "commit", "-m", "c0"], check=True, capture_output=True)
    c0 = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()

    # Clone behind_repo at c0 BEFORE c1/c2 exist so c1 is genuinely missing from its object database
    behind_repo = tmp_path / "behind"
    subprocess.run(["git", "clone", str(upstream), str(behind_repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(behind_repo), "remote", "remove", "origin"], check=True, capture_output=True)

    (upstream / "a.txt").write_text("c1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(upstream), "add", "."], check=True)
    subprocess.run(["git", "-C", str(upstream), "commit", "-m", "c1"], check=True, capture_output=True)
    c1 = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()

    (upstream / "a.txt").write_text("c2\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(upstream), "add", "."], check=True)
    subprocess.run(["git", "-C", str(upstream), "commit", "-m", "c2"], check=True, capture_output=True)
    c2 = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()

    inc_bundle = tmp_path / "inc_c1_to_c2.bundle"
    subprocess.run(["git", "-C", str(upstream), "bundle", "create", str(inc_bundle), f"{c1}..main"], check=True, capture_output=True)

    full_bundle = tmp_path / "full_c0_to_c2.bundle"
    subprocess.run(["git", "-C", str(upstream), "bundle", "create", str(full_bundle), f"{c0}..main"], check=True, capture_output=True)

    # Put a fake python 3.10 shim at the front of PATH
    fake_bin = tmp_path / "fake_py310"
    fake_bin.mkdir()
    (fake_bin / "python.cmd").write_text(
        "@echo off\r\n"
        "echo 3.10.11\r\n"
        "exit /b 1\r\n",
        encoding="ascii",
    )

    iso_local = tmp_path / "iso_local"
    iso_roaming = tmp_path / "iso_roaming"
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(iso_local)
    env["APPDATA"] = str(iso_roaming)
    env["PATH"] = f"{fake_bin};{env.get('PATH', '')}"

    # 1. Missing base commit c1 in checkout at c0 -> must fail cleanly without touching HEAD
    res_missing_base = subprocess.run(
        [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(apply_ps1),
            "-TargetPath", str(behind_repo), "-GitBundle", str(inc_bundle),
            "-ExpectedBaseCommit", c1, "-ExpectedTargetCommit", c2, "-SkipDistCheck",
        ],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert res_missing_base.returncode != 0
    assert c1 in (res_missing_base.stdout + res_missing_base.stderr)
    assert subprocess.check_output(["git", "-C", str(behind_repo), "rev-parse", "HEAD"], text=True).strip() == c0

    # 2. Divergent local commit on main -> refuses to force merge without -ValidationBranch
    div_repo = tmp_path / "divergent"
    subprocess.run(["git", "clone", str(upstream), str(div_repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(div_repo), "reset", "--hard", c0], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(div_repo), "config", "user.email", "test@local"], check=True)
    subprocess.run(["git", "-C", str(div_repo), "config", "user.name", "Test"], check=True)
    (div_repo / "local_only.txt").write_text("local\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(div_repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(div_repo), "commit", "-m", "local_div"], check=True, capture_output=True)
    local_head = subprocess.check_output(["git", "-C", str(div_repo), "rev-parse", "HEAD"], text=True).strip()

    res_div_refuse = subprocess.run(
        [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(apply_ps1),
            "-TargetPath", str(div_repo), "-GitBundle", str(full_bundle),
            "-ExpectedBaseCommit", c0, "-ExpectedTargetCommit", c2, "-SkipDistCheck",
        ],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert res_div_refuse.returncode != 0
    assert subprocess.check_output(["git", "-C", str(div_repo), "rev-parse", "HEAD"], text=True).strip() == local_head

    # 3. With -ValidationBranch, main stays untouched at local_head while validation branch moves to c2
    #    AND test runner uses Python 3.14+ (ignoring fake python 3.10) and fails when a test fails.
    (div_repo / "tests").mkdir()
    failing_test = div_repo / "tests" / "test_fail.py"
    failing_test.write_text("import sys\ndef test_py314_and_fail():\n    assert sys.version_info[:2] >= (3, 14)\n    assert False\n", encoding="utf-8")
    res_fail_test = subprocess.run(
        [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(apply_ps1),
            "-TargetPath", str(div_repo), "-GitBundle", str(full_bundle),
            "-ExpectedBaseCommit", c0, "-ExpectedTargetCommit", c2,
            "-ValidationBranch", "validation/test", "-SkipDistCheck",
            "-TestModules", "tests/test_fail.py",
        ],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert res_fail_test.returncode != 0
    assert subprocess.check_output(["git", "-C", str(div_repo), "rev-parse", "refs/heads/main"], text=True).strip() == local_head
    assert subprocess.check_output(["git", "-C", str(div_repo), "rev-parse", "HEAD"], text=True).strip() == c2

    # Passing test exits 0 on Python 3.14+
    passing_test = div_repo / "tests" / "test_pass.py"
    passing_test.write_text("import sys\ndef test_py314_ok():\n    assert sys.version_info[:2] >= (3, 14)\n", encoding="utf-8")
    res_pass = subprocess.run(
        [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(apply_ps1),
            "-TargetPath", str(div_repo), "-GitBundle", str(full_bundle),
            "-ExpectedBaseCommit", c0, "-ExpectedTargetCommit", c2,
            "-SkipDistCheck", "-TestModules", "tests/test_pass.py",
        ],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert res_pass.returncode == 0, res_pass.stdout + res_pass.stderr
