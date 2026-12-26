"""GPL-3.0-or-later license, provenance, UI About dialog, and distribution gate tests (P10.59L)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

REPO = Path(__file__).resolve().parents[1]
TOOLS = REPO / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def test_root_license_is_unmodified_gplv3_and_pyproject_declares_gpl_3_0_or_later() -> None:
    lic = REPO / "LICENSE"
    assert lic.is_file()
    text = lic.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) == 674
    assert "GNU GENERAL PUBLIC LICENSE" in lines[0]
    assert "Version 3, 29 June 2007" in lines[1]
    assert "Copyright (C) 2007 Free Software Foundation, Inc." in lines[3]
    assert "Everyone is permitted to copy and distribute verbatim copies" in lines[4]

    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["license"] == "GPL-3.0-or-later"
    assert any("GPLv3+" in c for c in pyproject["project"]["classifiers"])


def test_readmes_and_notices_declare_gplv3_and_preserve_third_party_copyrights() -> None:
    for name in ("README.md", "README_PL.md"):
        content = (REPO / name).read_text(encoding="utf-8")
        assert "GPL-3.0-or-later" in content
        assert "Corresponding Source" in content
        assert "THIRD_PARTY_NOTICES.txt" in content

    notices = (REPO / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    assert "GPL-3.0-or-later" in notices
    assert "Corresponding Source" in notices
    assert "FFmpeg" in notices and "libmpv" in notices and "PySide6" in notices
    assert "Digital-7 Mono PL.ttf" in notices and "excluded from all current source and binary" in notices


def test_source_provenance_manifest_pins_and_no_private_data() -> None:
    raw = (REPO / "SOURCE_PROVENANCE_MANIFEST.json").read_text(encoding="utf-8")
    for pat in (r"C:\\Users\\", r"adramelech", r"ghp_", r"github_pat_"):
        assert not re.search(pat, raw, re.IGNORECASE)
    data = json.loads(raw)
    assert data["project"]["license"] == "GPL-3.0-or-later"

    expected_pins = {
        "runtime/amd/bin/sc_h_amd_native.dll": "976dbb90",
        "runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd": "d5841598",
        "runtime/generic/bin/sc_h_trackup_rotate.dll": "9a521957",
        "runtime/nvidia/bin/sc_h_nvenc_native.dll": "13b67e50",
        "runtime/nvidia/bin/sc_h_nvenc_p400.dll": "f0ff449e",
        "runtime/intel/bin/sc_h_intel_native.dll": "3adb5966",
        "runtime/generic/bin/sc_h_d3d11_generic.dll": "8cd36776",
    }
    by_path = {b["path"]: b for b in data["binaries"]}
    for path, prefix in expected_pins.items():
        assert path in by_path
        assert by_path[path]["sha256"].startswith(prefix)
        assert by_path[path]["corresponding_source_status"] == "COMPLETE_IN_REPO"

    assert by_path["runtime/generic/bin/sc_h_d3d11_generic.dll"]["native_source_snapshot"] == "8ddd9251c45e62638e585a977096b885bbb52648"
    assert by_path["runtime/generic/bin/sc_h_d3d11_generic.dll"]["size"] == 120320
    generic_inputs = {i.get("path") for i in by_path["runtime/generic/bin/sc_h_d3d11_generic.dll"]["third_party_inputs"]}
    assert "third_party/ffmpeg-headers" in generic_inputs
    assert "src/native/amd/d3d11_amf_pipeline/include/AMF" in generic_inputs
    assert by_path["runtime/generic/bin/sc_h_d3d11_generic.dll"]["planned_runtime_package"]["status"] == "PUBLISHED"
    assert "p10-59l10b-8cd36776" in by_path["runtime/generic/bin/sc_h_d3d11_generic.dll"]["planned_runtime_package"]["download_url"]

    gpmf = by_path["runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd"]
    assert gpmf["native_source_snapshot"] == "3b40c81833bfcee0f7a090529c9e491c670945ae"
    assert gpmf["size"] == 731136
    assert "p10-61e3a-d5841598" in gpmf["planned_runtime_package"]["download_url"]

    assert by_path["runtime/generic/bin_pascal/*"]["corresponding_source_status"] == "PINNED_REPRODUCIBLE_IN_REPO"
    assert by_path["runtime/common/ffmpeg/*"]["corresponding_source_status"] == "PINNED_REPRODUCIBLE_IN_REPO"
    assert by_path["runtime/generic/bin/av*.dll (+ provided_by for runtime/intel/bin)"]["corresponding_source_status"] == "PINNED_REPRODUCIBLE_IN_REPO"
    assert by_path["libmpv-2.dll"]["corresponding_source_status"] == "COMPLETE_IN_COMPANION_ARCHIVE"
    assert by_path["libmpv-2.dll"]["sha256"] == "1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2"
    assert by_path["libmpv-2.dll"]["build_script"] == "tools/build_libmpv_gpl.py"
    assert by_path["libmpv-2.dll"]["source_lock"] == "tools/libmpv_gpl_sources.lock.json"
    assert by_path["libmpv-2.dll"]["source_archive"]["name"] == "libmpv-gpl-win64-corresponding-source.zip"
    assert by_path["libmpv-2.dll"]["source_archive"]["sha256"] == "8cd2866c073ca955570520e26b5541866f8aa3b58a250321becd7a96fc9facaa"


def test_about_dialog_opens_from_settings_and_shows_gpl_info() -> None:
    from src.gui.qt.about_dialog import AboutDialog
    from src.gui.qt.license_dialog import LicenseDialog, license_documents
    from src.gui.qt.tabs.settings_tab import SettingsTab

    _app = QApplication.instance() or QApplication([])

    docs = license_documents(REPO)
    labels = {lbl for lbl, _ in docs}
    assert "LICENSE" in labels
    assert "THIRD_PARTY_NOTICES.txt" in labels
    assert "licenses/LGPL-3.0.txt" in labels

    tab = SettingsTab()
    tab.base_dir = REPO
    tab.show()
    assert tab._about_window is None
    QTest.mouseClick(tab.btn_about, Qt.LeftButton)
    about = tab._about_window
    assert isinstance(about, AboutDialog) and about.isVisible() and not about.isModal()
    txt = about.summary.toPlainText()
    assert "GPL-3.0-or-later" in txt
    assert "Copyright (C) 2024-2026 Malcerz" in txt
    assert "THIRD_PARTY_NOTICES.txt" in txt

    QTest.mouseClick(about.btn_open_licenses, Qt.LeftButton)
    assert isinstance(tab._license_window, LicenseDialog) and tab._license_window.isVisible()
    tab.shutdown()


def test_verify_licenses_blocks_missing_or_tampered_documents(tmp_path: Path) -> None:
    import runtime_dist_check as rdc

    dist = tmp_path / "dist"
    dist.mkdir()
    for rel in rdc.REQUIRED_LICENSE_FILES:
        dst = dist / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        src = REPO / rel
        if not src.is_file() and rel.startswith("runtime/common/telemetry/telemetry_parser/"):
            src = REPO / rel.replace("runtime/common/telemetry/telemetry_parser/", "runtime/telemetry_parser/", 1)
        dst.write_bytes(src.read_bytes())
    (dist / "python").mkdir()
    (dist / "python" / "LICENSE.txt").write_text("PSF", encoding="utf-8")

    assert rdc.verify_licenses(dist) == []

    # Remove GPL-2.0 text -> must fail
    (dist / "licenses" / "GPL-2.0.txt").unlink()
    problems = rdc.verify_licenses(dist)
    assert any("licenses/GPL-2.0.txt" in p for p in problems)

    # Tamper LICENSE -> must fail
    (dist / "licenses" / "GPL-2.0.txt").write_text("restored", encoding="utf-8")
    (dist / "LICENSE").write_text("Proprietary license", encoding="utf-8")
    problems2 = rdc.verify_licenses(dist)
    assert any("GNU General Public License Version 3" in p for p in problems2)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows SFX license gate test")
def test_build_sfx_exe_blocks_zip_without_required_licenses(tmp_path: Path) -> None:
    sample_py = b"print('ok')\n"
    manifest = json.dumps({
        "schema": "sportcamhud_portable_manifest_v3",
        "app_version": "1.18.0",
        "source_commit": "0123456789abcdef0123456789abcdef01234567",
    }).encode("utf-8")
    meta = json.dumps({"commit": "0123456"}).encode("utf-8")
    zip_path = tmp_path / "missing-lic.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("SportCamHUD/SportCamHUD.py", sample_py)
        zf.writestr("SportCamHUD/build_meta.json", meta)
        zf.writestr("SportCamHUD/portable_manifest.json", manifest)
    sha_file = tmp_path / "missing-lic.zip.sha256"
    sha_file.write_text(hashlib.sha256(zip_path.read_bytes()).hexdigest() + "  missing-lic.zip\n", encoding="utf-8")

    res = subprocess.run(
        [sys.executable, str(TOOLS / "build_sfx_exe.py"),
         "--zip", str(zip_path), "--sha256-file", str(sha_file),
         "--out-dir", str(tmp_path / "out"), "--name", "blocked.exe"],
        cwd=str(REPO), capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 1
    assert "License compliance check failed" in res.stdout + res.stderr
    assert not (tmp_path / "out" / "blocked.exe").exists()


def test_corresponding_source_archiver_succeeds_with_complete_manifest(tmp_path: Path) -> None:
    import create_corresponding_source_archives as ccsa

    report = ccsa.build_archives(tmp_path / "strict", audit_only=False)
    assert report["ready_for_gpl_binary_release"] is True
    assert report["blocked_assets"] == []
    assert report["blocked_binaries"] == []
    assert (tmp_path / "strict" / report["source_archive"]["path"]).is_file()
    assert (tmp_path / "strict" / report["bin_pascal_source_manifest"]).is_file()
    assert (tmp_path / "strict" / report["ffmpeg_gpl_source_manifest"]).is_file()

def test_committed_release_assets_and_private_layout_isolation(tmp_path: Path) -> None:
    from build_portable_release import export_commit
    from create_source_archive import create_source_archive
    from runtime_dist_check import LEAN_ICON, LEAN_ICON_SHA256, verify_dist_assets

    dist = tmp_path / "portable"
    export_commit("HEAD", dist)
    assert verify_dist_assets(dist) == []
    assert json.loads((dist / "def_layout.json").read_bytes())["global"]["font"] == "Arial"
    manifest = json.loads((dist / "SOURCE_PROVENANCE_MANIFEST.json").read_bytes())
    lean = next(a for a in manifest["repository_assets_audit"] if a["path"] == LEAN_ICON)
    assert lean["sha256"] == LEAN_ICON_SHA256
    assert (dist / LEAN_ICON).stat().st_size == lean["size"]

    source = tmp_path / "source.zip"
    create_source_archive(REPO, source)
    with zipfile.ZipFile(source) as archive:
        assert json.loads(archive.read("def_layout.json"))["global"]["font"] == "Arial"
        assert hashlib.sha256(archive.read(LEAN_ICON)).hexdigest() == LEAN_ICON_SHA256
        assert "third_party/Digital-7 Mono PL.ttf" not in archive.namelist()
        assert "Ico/rewer1.png" not in archive.namelist()

    (dist / LEAN_ICON).write_bytes(b"old or unverified")
    (dist / "Digital-7 Mono PL.ttf").touch()
    problems = verify_dist_assets(dist)
    assert any(LEAN_ICON in x for x in problems)
    assert any("Digital-7 Mono PL.ttf" in x for x in problems)
