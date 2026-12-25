"""P10.48: every runtime component has a durable, pinned GitHub Release source; packages are verified."""
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_portable_release as bpr  # noqa: E402
import provision_runtime as pr  # noqa: E402

GENERIC_DLL_REL = "runtime/generic/bin/sc_h_d3d11_generic.dll"
GENERIC_DLL_SHA = "8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053"
GENERIC_DLL_SIZE = 120320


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
    for required in ("runtime/generic/bin/sc_h_d3d11_generic.dll", "runtime/generic/bin/sc_h_trackup_rotate.dll",
                     "runtime/amd/bin/sc_h_amd_native.dll", "runtime/intel/bin/sc_h_intel_native.dll",
                     "runtime/nvidia/bin/sc_h_nvenc_native.dll", "runtime/nvidia/bin/sc_h_nvenc_p400.dll",
                     "runtime/common/ffmpeg/ffmpeg.exe", "runtime/common/ffmpeg/ffprobe.exe",
                     "runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd",
                     "runtime/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd",
                     "runtime/generic/bin/avcodec-63.dll", "runtime/generic/bin_pascal/avcodec-63.dll",
                     "libmpv-2.dll"):
        assert required in names, required
    assert "wzor/rower_ico.png" not in names
    assert not any("digital-7" in n.lower() for n in names)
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
    assert "sc-h-d3d11-generic-p10-59l10b-8cd36776" in e["download_url"]
    assert e.get("release_status") == "published"

    # 2. Independent raw runtime/runtime_manifest.json check
    raw_manifest = json.loads((pr.ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    raw_entry = next(
        item for item in raw_manifest["generic"] if item["path"] == "generic/bin/sc_h_d3d11_generic.dll"
    )
    assert (raw_entry["sha256"], raw_entry["size"]) == (GENERIC_DLL_SHA, GENERIC_DLL_SIZE)
    assert raw_entry.get("source_commit") == "8ddd9251c45e62638e585a977096b885bbb52648"
    assert raw_entry.get("release_status") == "published"
    assert "p10-59e2" not in raw_entry["download_url"]

    # 3. Independent portable release builder configuration check
    assert bpr.GENERIC_NATIVE_SHA256[GENERIC_DLL_REL] == GENERIC_DLL_SHA
    assert bpr.RUNTIME_MANIFEST_SHA256[GENERIC_DLL_REL] == GENERIC_DLL_SHA

    # 4. Independent local runtime artifact check
    artifact = pr.ROOT / GENERIC_DLL_REL
    assert artifact.is_file(), f"Missing verified Generic D3D11 artifact: {artifact}"
    assert artifact.stat().st_size == GENERIC_DLL_SIZE
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == GENERIC_DLL_SHA


def test_gpmf_pin_is_the_verified_build_with_the_compass_api():
    """P10.61E3a: manifest, provenance and the local module name one build, and it has the compass API."""
    rel = "runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd"
    sha, size = "d5841598a9331a40a2be8a8e72b310b5d6c6097e2a3b217fe2517e7fd06d5df9", 731136
    source_commit = "3b40c81833bfcee0f7a090529c9e491c670945ae"
    entry = next(e for e in pr.entries() if e["path"] == rel)
    assert (entry["sha256"], entry["size"], entry["source_commit"]) == (sha, size, source_commit)
    assert "p10-61e3a-d5841598" in entry["download_url"]
    provenance = json.loads((pr.ROOT / "SOURCE_PROVENANCE_MANIFEST.json").read_text(encoding="utf-8"))
    binary = next(b for b in provenance["binaries"] if b["path"] == rel)
    assert (binary["sha256"], binary["size"], binary["native_source_snapshot"]) == (sha, size, source_commit)
    assert bpr.RUNTIME_MANIFEST_SHA256[rel] == sha

    module = pr.ROOT / rel
    assert module.is_file(), f"Missing verified GPMF module: {module}"
    assert hashlib.sha256(module.read_bytes()).hexdigest() == sha
    from src.telemetry_native_gpmf import COMPASS_API_VERSION
    child = ("import sys; sys.path.insert(0, sys.argv[1]); import sc_h_gpmf_native as m; "
             "print(m.COMPASS_API_VERSION, all(hasattr(m, n) for n in ('extract_gpmf_dict', 'extract_orientation', "
             "'integrate_gyro_attitude', 'apply_reference_correction')))")
    out = subprocess.run([sys.executable, "-c", child, str(module.parent)], capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == [str(COMPASS_API_VERSION), "True"], out.stderr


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


def test_a_portable_package_restores_a_clean_checkout(tmp_path, monkeypatch, capsys):
    """P10.61F3A1: the package keeps the DJI parser below runtime/common/telemetry, and a checkout needs its own
    copies of the FFmpeg DLLs that Intel Native shares with Generic D3D11."""
    parser = "telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd"
    package, root = tmp_path / "package", tmp_path / "checkout"
    for rel, data in {f"common/telemetry/{parser}": b"parser", "generic/bin/avcodec-63.dll": b"codec"}.items():
        (package / "runtime" / rel).parent.mkdir(parents=True, exist_ok=True)
        (package / "runtime" / rel).write_bytes(data)

    def entry(path, data, **extra):
        return {"path": "runtime/" + path, "vendor": "common", "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(), "required": True, **extra}
    monkeypatch.setattr(pr, "ROOT", root)
    monkeypatch.setattr(pr, "entries", lambda: [
        entry(parser, b"parser"), entry("generic/bin/avcodec-63.dll", b"codec"),
        entry("intel/bin/avcodec-63.dll", b"codec", provided_by="runtime/generic/bin/avcodec-63.dll")])
    monkeypatch.setattr(pr, "find_legacy_runtime", lambda *_a: [])
    argv = ["provision_runtime.py", "--no-download", "--vendors", "common"]
    monkeypatch.setattr(sys, "argv", [*argv, "--from", str(package)])
    assert pr.main() == 0, capsys.readouterr().out
    assert (root / "runtime" / parser).read_bytes() == b"parser"
    assert (root / "runtime/intel/bin/avcodec-63.dll").read_bytes() == b"codec"
    monkeypatch.setattr(sys, "argv", [*argv, "--check"])
    assert pr.main() == 0

    (root / "runtime" / parser).unlink()                            # a foreign build is refused, not installed
    (package / "runtime/common/telemetry" / parser).write_bytes(b"pars3r")
    monkeypatch.setattr(sys, "argv", [*argv, "--from", str(package)])
    assert pr.main() == 1 and not (root / "runtime" / parser).exists()
    assert "REFUSED" in capsys.readouterr().out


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

def test_app_provisioning_never_reads_withdrawn_icon_payload(tmp_path, monkeypatch):
    import io

    dll, icon = b"pinned libmpv bytes", b"withdrawn icon bytes"
    entry = _entry("libmpv-2.dll", dll, pr.PINNED_EXTRA[0]["download_url"])
    entry["range_only"] = True
    source = _package(tmp_path / "historical.zip", {"libmpv-2.dll": dll, "wzor/rower_ico.png": icon})
    payload = source.read_bytes()
    with zipfile.ZipFile(source) as archive:
        withdrawn = archive.getinfo("wzor/rower_ico.png")
        manifest = archive.getinfo("manifest.json")

    class Response(io.BytesIO):
        status = 206

    def urlopen(request, timeout):
        start, end = map(int, request.get_header("Range").removeprefix("bytes=").split("-"))
        assert end < withdrawn.header_offset or start >= manifest.header_offset
        response = Response(payload[start:end + 1])
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(payload)}"}
        return response

    monkeypatch.setattr(pr.urllib.request, "urlopen", urlopen)
    packages = pr.PackageSource(None, True, [entry])
    target = tmp_path / "app" / "libmpv-2.dll"
    assert pr.provision_from_package(entry, target, packages) == "downloaded"
    assert target.read_bytes() == dll
    assert list(target.parent.iterdir()) == [target]


def test_libmpv_gpl_pin_and_no_shinchiro_download():
    mpv_entry = next(e for e in pr.PINNED_EXTRA if e["path"] == "libmpv-2.dll")
    expected_sha = "1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2"
    old_shinchiro_sha = "7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1"
    assert mpv_entry["size"] == 64693248
    assert mpv_entry["sha256"] == expected_sha
    assert "runtime-p10-48" not in mpv_entry["download_url"]
    assert "shinchiro" not in mpv_entry["download_url"].lower()
    assert bpr.EXPECTED_SHA256["libmpv-2.dll"] == expected_sha
    assert old_shinchiro_sha in bpr.FORBIDDEN_SHA256
    dl_script = (pr.ROOT / "download_mpv.py").read_text(encoding="utf-8")
    assert "shinchiro" not in dl_script.lower()
    assert "mpv-winbuild-cmake" not in dl_script.lower()
