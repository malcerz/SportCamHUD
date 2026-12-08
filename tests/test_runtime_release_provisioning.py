"""P10.48: every runtime component has a durable, pinned GitHub Release source; packages are verified."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_portable_release as bpr  # noqa: E402
import provision_runtime as pr  # noqa: E402

GENERIC_DLL_REL = "runtime/generic/bin/telem_d3d11_generic.dll"
GENERIC_DLL_SHA = "12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495"
GENERIC_DLL_SIZE = 110592


def _entry(path, data, url):
    return {"path": path, "vendor": "generic", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "required": True, "download_url": url}


def _package(zip_path, members, manifest_files=None):
    files = manifest_files or {m: {"size": len(d), "sha256": hashlib.sha256(d).hexdigest()} for m, d in members.items()}
    with zipfile.ZipFile(zip_path, "w") as zf:
        for m, d in members.items():
            zf.writestr(m, d)
        zf.writestr("manifest.json", json.dumps({"schema": pr.PACKAGE_SCHEMA, "files": files}))
    return zip_path


def test_every_shipped_component_has_a_release_source():
    names = {e["path"] for e in pr.entries()}
    for required in ("runtime/generic/bin/telem_d3d11_generic.dll", "runtime/generic/bin/sc_h_trackup_rotate.dll",
                     "runtime/amd/bin/sc_h_amd_native.dll", "runtime/intel/bin/telem_intel_native.dll",
                     "runtime/nvidia/bin/telem_nvenc_native.dll", "runtime/nvidia/bin/telem_nvenc_p400.dll",
                     "runtime/common/ffmpeg/ffmpeg.exe", "runtime/common/ffmpeg/ffprobe.exe",
                     "runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd",
                     "runtime/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd",
                     "runtime/generic/bin/avcodec-63.dll", "runtime/generic/bin_pascal/avcodec-63.dll",
                     "libmpv-2.dll", "wzor/rower_ico.png"):
        assert required in names, required
    for e in pr.entries():
        if e.get("provided_by") or not e["required"] and "not shipped" in e.get("purpose", ""):
            continue                       # identical file at another pinned path / optional, not shipped
        assert e.get("download_url", "").startswith(pr.RELEASE_PREFIX), e["path"]
        assert "/actions/" not in e["download_url"]


def test_generic_dll_pin_is_the_verified_build():
    # 1. Provisioning manifest entries() check
    e = next(e for e in pr.entries() if e["path"] == GENERIC_DLL_REL)
    assert (e["sha256"], e["size"]) == (GENERIC_DLL_SHA, GENERIC_DLL_SIZE)
    assert e.get("download_url", "").startswith(pr.RELEASE_PREFIX)

    # 2. Independent raw runtime/runtime_manifest.json check
    raw_manifest = json.loads((pr.ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    raw_entry = next(
        item for item in raw_manifest["generic"] if item["path"] == "generic/bin/telem_d3d11_generic.dll"
    )
    assert (raw_entry["sha256"], raw_entry["size"]) == (GENERIC_DLL_SHA, GENERIC_DLL_SIZE)

    # 3. Independent portable release builder configuration check
    assert bpr.GENERIC_NATIVE_SHA256[GENERIC_DLL_REL] == GENERIC_DLL_SHA
    assert bpr.RUNTIME_MANIFEST_SHA256[GENERIC_DLL_REL] == GENERIC_DLL_SHA

    # 4. Independent local runtime artifact check
    artifact = pr.ROOT / GENERIC_DLL_REL
    assert artifact.is_file(), f"Missing verified Generic D3D11 artifact: {artifact}"
    assert artifact.stat().st_size == GENERIC_DLL_SIZE
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == GENERIC_DLL_SHA


def test_extract_verifies_members_and_pins(tmp_path):
    url = pr.RELEASE_PREFIX + "runtime-x/pkg.zip"
    good, other = b"generic-dll", b"trackup"
    e = _entry("runtime/generic/bin/a.dll", good, url)
    pkg = _package(tmp_path / "pkg.zip", {e["path"]: good, "runtime/generic/bin/b.dll": other})
    assert pr.extract_from_package(pkg, e) == good

    tampered = _package(tmp_path / "t.zip", {e["path"]: b"generic-dlX"},
                        {e["path"]: {"size": e["size"], "sha256": e["sha256"]}})
    with pytest.raises(ValueError, match="mismatch"):
        pr.extract_from_package(tampered, e)

    repinned = _package(tmp_path / "r.zip", {e["path"]: b"another-build"})
    with pytest.raises(ValueError, match="differs from the repository"):
        pr.extract_from_package(repinned, e)

    extra = tmp_path / "x.zip"
    _package(extra, {e["path"]: good})
    with zipfile.ZipFile(extra, "a") as zf:
        zf.writestr("payload.exe", b"unlisted")
    with pytest.raises(ValueError, match="members differ"):
        pr.extract_from_package(extra, e)


def test_release_dir_provisions_missing_files_without_network(tmp_path, monkeypatch):
    url = pr.RELEASE_PREFIX + "runtime-x/pkg.zip"
    data = {"runtime/generic/bin/a.dll": b"aaa", "wzor/rower_ico.png": b"png"}
    ents = [dict(_entry(p, d, url), vendor="app" if p.endswith(".png") else "generic") for p, d in data.items()]
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    _package(mirror / "pkg.zip", data)
    root = tmp_path / "checkout"
    root.mkdir()
    keep = root / "runtime/generic/bin/keep.dll"            # a different working file is never overwritten
    keep.parent.mkdir(parents=True)
    keep.write_bytes(b"local")
    ents.append(dict(_entry("runtime/generic/bin/keep.dll", b"pinned", url)))
    monkeypatch.setattr(pr, "ROOT", root)
    monkeypatch.setattr(pr, "entries", lambda: ents)
    monkeypatch.setattr(pr, "download_release_asset", lambda *a: pytest.fail("network used"))
    monkeypatch.setattr(sys, "argv", ["provision_runtime.py", "--release-dir", str(mirror), "--no-download",
                                      "--vendors", "generic,app"])
    assert pr.main() == 1                                   # keep.dll: HASH MISMATCH reported, not replaced
    for p, d in data.items():
        assert (root / p).read_bytes() == d
    assert keep.read_bytes() == b"local"


def test_gpmf_toolchain_pinned_gcc_16_2_0_and_no_old_manifest_names():
    build_gpmf = (pr.ROOT / "tools" / "build_gpmf_native.py").read_text(encoding="utf-8")
    assert "16.2.0" in build_gpmf
    assert "WinLibs GCC 16.2.0 UCRT r1 x86_64" in build_gpmf
    manifest_text = (pr.ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8")
    manifest = json.loads(manifest_text)
    paths = {e["path"] for vendor in ("common", "amd", "intel", "nvidia", "generic") for e in manifest.get(vendor, [])}
    assert "amd/bin/sc_h_amd_native.dll" in paths
    assert "common/telemetry/gpmf/sc_h_gpmf_native.pyd" in paths
    assert "generic/bin/sc_h_trackup_rotate.dll" in paths
    assert "amd/bin/telem_amd_native.dll" not in paths
    assert "common/telemetry/gpmf/telem_gpmf_native.pyd" not in paths
    assert "generic/bin/telem_trackup_rotate.dll" not in paths


def test_pascal_actions_artifact_is_not_the_default_source(monkeypatch, tmp_path):
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    missing = {"path": "runtime/generic/bin_pascal/avcodec-63.dll", "vendor": "generic_pascal", "size": 3,
               "sha256": "0" * 64, "required": False}
    monkeypatch.setattr(pr, "entries", lambda: [missing])
    monkeypatch.setattr(pr, "_download_pascal_from_gh_actions", lambda **k: pytest.fail("expiring artifact used"))
    monkeypatch.setattr(sys, "argv", ["provision_runtime.py", "--vendors", "generic_pascal"])
    assert pr.main() == 1                                   # reported missing, Actions never contacted
