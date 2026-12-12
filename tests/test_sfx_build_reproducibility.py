"""Regression tests for SFX EXE build reproducibility and safety (P10.54D)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
BUILD_SFX = REPO / "tools" / "build_sfx_exe.py"
LAUNCHER_CS = REPO / "tools" / "sfx_launcher" / "SportCamHUDLauncher.cs"
MANIFEST_XML = REPO / "tools" / "sfx_launcher" / "SportCamHUD.exe.manifest"
ICON_ICO = REPO / "assets" / "SportCam.ico"


def test_sfx_sources_exist_and_contain_no_private_data() -> None:
    for path in (BUILD_SFX, LAUNCHER_CS, MANIFEST_XML, ICON_ICO):
        assert path.is_file(), f"Missing required SFX build input: {path}"
    for path in (BUILD_SFX, LAUNCHER_CS, MANIFEST_XML):
        text = path.read_text(encoding="utf-8")
        for pat in (r"Malcerz", r"C:\\_DEV", r"adramelech", r"ghp_", r"github_pat_", r"API_KEY", r"SECRET"):
            assert not re.search(pat, text, re.IGNORECASE), f"Private/secret token {pat} found in {path}"
    cs_text = LAUNCHER_CS.read_text(encoding="utf-8")
    for net_api in ("WebClient", "HttpClient", "WebRequest", "Socket"):
        assert net_api not in cs_text, f"Unexpected network API {net_api} in {LAUNCHER_CS}"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows .NET Framework csc.exe SFX test")
def test_build_sfx_exe_synthetic_roundtrip_and_tamper_rejection(tmp_path: Path) -> None:
    sample_py = b"print('ok')\n"
    sample_sha = hashlib.sha256(sample_py).hexdigest()
    build_meta = json.dumps({"commit": "0123456"}).encode("utf-8")
    from runtime_dist_check import LEAN_ICON, REQUIRED_LICENSE_FILES  # noqa: E402
    lean_bytes = (REPO / LEAN_ICON).read_bytes()
    manifest_files = [
        {"path": "SportCamHUD.py", "size": len(sample_py), "sha256": sample_sha},
        {"path": "build_meta.json", "size": len(build_meta), "sha256": hashlib.sha256(build_meta).hexdigest()},
        {"path": "python/python.exe", "size": 2},
        {"path": "src/marker.txt", "size": 2},
        {"path": LEAN_ICON, "size": len(lean_bytes), "sha256": hashlib.sha256(lean_bytes).hexdigest()},
    ]
    py_lic = (REPO / "python" / "LICENSE.txt").read_bytes() if (REPO / "python" / "LICENSE.txt").is_file() else b"PSF"
    manifest_files.append({"path": "python/LICENSE.txt", "size": len(py_lic)})
    lic_payloads: list[tuple[str, bytes]] = []
    for rel in REQUIRED_LICENSE_FILES:
        src_lic = REPO / rel
        raw = src_lic.read_bytes() if src_lic.is_file() else b"placeholder"
        lic_payloads.append((rel, raw))
        manifest_files.append({"path": rel, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})

    manifest = json.dumps({
        "schema": "sportcamhud_portable_manifest_v3",
        "app_version": "1.15",
        "source_commit": "0123456789abcdef0123456789abcdef01234567",
        "files": manifest_files,
    }).encode("utf-8")

    zip_path = tmp_path / "synthetic-portable.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("SportCamHUD/SportCamHUD.py", sample_py)
        zf.writestr("SportCamHUD/build_meta.json", build_meta)
        zf.writestr("SportCamHUD/python/python.exe", b"MZ")
        zf.writestr("SportCamHUD/python/LICENSE.txt", py_lic)
        zf.writestr("SportCamHUD/src/marker.txt", b"ok")
        zf.writestr(f"SportCamHUD/{LEAN_ICON}", lean_bytes)
        zf.writestr("SportCamHUD/portable_manifest.json", manifest)
        for rel, raw in lic_payloads:
            zf.writestr(f"SportCamHUD/{rel}", raw)

    zip_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    sha_file = tmp_path / "synthetic-portable.zip.sha256"
    sha_file.write_text(f"{zip_sha}  {zip_path.name}\n", encoding="utf-8")

    out_dir = tmp_path / "exe_out"
    res = subprocess.run(
        [sys.executable, str(BUILD_SFX), "--zip", str(zip_path), "--sha256-file", str(sha_file),
         "--out-dir", str(out_dir), "--name", "SportCamHUD-synthetic.exe"],
        cwd=str(REPO), capture_output=True, text=True, timeout=120,
    )
    assert res.returncode == 0, res.stdout + res.stderr

    exe_path = out_dir / "SportCamHUD-synthetic.exe"
    exe_bytes = exe_path.read_bytes()
    pe_off = struct.unpack("<I", exe_bytes[0x3C:0x40])[0]
    assert struct.unpack("<H", exe_bytes[pe_off + 4:pe_off + 6])[0] == 0x8664
    assert struct.unpack("<H", exe_bytes[pe_off + 24 + 68:pe_off + 24 + 70])[0] == 2
    assert exe_bytes.endswith(b"SCHUD-SFX-PAYLD1")

    install_dir = tmp_path / "installed" / "SportCamHUD"
    verify_json = tmp_path / "verify.json"
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(tmp_path / "localappdata")
    env["SPORTCAMHUD_INSTALL_DIR"] = str(install_dir)

    r_ext = subprocess.run(
        [str(exe_path), "--sfx-extract-only", f"--sfx-verify={verify_json}", "--sfx-quiet"],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_ext.returncode == 0, r_ext.stdout + r_ext.stderr
    assert json.loads(verify_json.read_text(encoding="utf-8"))["rc"] == 0
    assert (install_dir / "SportCamHUD.py").read_bytes() == sample_py

    # Tamper 1 payload byte and verify clean rejection before touching files
    tampered = tmp_path / "tampered.exe"
    buf = bytearray(exe_bytes)
    buf[-100] ^= 0xFF
    tampered.write_bytes(bytes(buf))
    bad_dir = tmp_path / "tampered_install"
    env["SPORTCAMHUD_INSTALL_DIR"] = str(bad_dir)
    r_bad = subprocess.run(
        [str(tampered), "--sfx-extract-only", "--sfx-quiet"],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_bad.returncode == 2
    assert not (bad_dir / "SportCamHUD.py").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows .NET Framework csc.exe SFX test")
def test_build_sfx_exe_rejects_internal_test_without_flag(tmp_path: Path) -> None:
    from runtime_dist_check import LEAN_ICON, REQUIRED_LICENSE_FILES  # noqa: E402

    sample_py = b"print('ok')\n"
    build_meta = json.dumps({"commit": "0123456"}).encode("utf-8")
    lean_bytes = (REPO / LEAN_ICON).read_bytes()
    manifest = json.dumps({
        "schema": "sportcamhud_portable_manifest_v3",
        "app_version": "1.18.1",
        "source_commit": "0123456789abcdef0123456789abcdef01234567",
        "internal_test_only": True,
        "public_release_allowed": False,
        "files": [],
    }).encode("utf-8")
    zip_path = tmp_path / "internal-test.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("SportCamHUD/SportCamHUD.py", sample_py)
        zf.writestr("SportCamHUD/build_meta.json", build_meta)
        zf.writestr(f"SportCamHUD/{LEAN_ICON}", lean_bytes)
        zf.writestr("SportCamHUD/portable_manifest.json", manifest)
        for rel in REQUIRED_LICENSE_FILES:
            src = REPO / rel
            if not src.is_file() and rel.startswith("runtime/common/telemetry/telemetry_parser/"):
                src = REPO / rel.replace("runtime/common/telemetry/telemetry_parser/", "runtime/telemetry_parser/", 1)
            zf.writestr(f"SportCamHUD/{rel}", src.read_bytes())
    sha_file = tmp_path / "internal-test.zip.sha256"
    sha_file.write_text(f"{hashlib.sha256(zip_path.read_bytes()).hexdigest()}  {zip_path.name}\n", encoding="utf-8")

    out_dir = tmp_path / "blocked_out"
    res = subprocess.run(
        [sys.executable, str(BUILD_SFX), "--zip", str(zip_path), "--sha256-file", str(sha_file),
         "--out-dir", str(out_dir), "--name", "blocked.exe"],
        cwd=str(REPO), capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 1
    assert "INTERNAL TEST ONLY" in res.stdout + res.stderr
    assert not (out_dir / "blocked.exe").exists()
