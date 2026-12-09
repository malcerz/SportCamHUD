"""Intel Native distribution: build pins, manifest consistency, dead-backup filter."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from runtime_dist_check import is_dead_backup, verify_dist  # noqa: E402

PINS = json.loads((ROOT / "tools" / "intel_native_build_pins.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))


def _intel(path):
    return next(e for e in MANIFEST["intel"] if e["path"] == path)


def test_pins_match_runtime_manifest():
    entry = _intel(PINS["output"]["runtime_path"])
    assert entry["sha256"] == PINS["output"]["sha256"]
    assert entry["size"] == PINS["output"]["size"]


def test_pinned_source_is_the_checked_in_source():
    # A changed sc_h_intel_native.c needs a new DLL pin (manifest + pins file).
    src = ROOT / PINS["source"]["path"]
    assert hashlib.sha256(src.read_bytes()).hexdigest() == PINS["source"]["sha256"]


def test_pinned_ffmpeg_headers_tree():
    from build_intel_native import tree_sha256
    digest, count = tree_sha256(ROOT / PINS["ffmpeg_headers"]["path"])
    assert (digest, count) == (PINS["ffmpeg_headers"]["tree_sha256"], PINS["ffmpeg_headers"]["tree_files"])


def test_intel_ffmpeg_entries_point_to_identical_generic_files():
    generic = json.loads((ROOT / "runtime/generic/ffmpeg_runtime_manifest.json").read_text(encoding="utf-8"))["files"]
    provided = [e for e in MANIFEST["intel"] if e.get("provided_by")]
    assert {Path(e["path"]).name for e in provided} >= {"avformat-63.dll", "avcodec-63.dll", "avutil-61.dll", "swresample-7.dll"}
    for e in provided:
        name = Path(e["provided_by"]).name
        assert e["provided_by"] == "generic/bin/" + name
        assert generic[name]["sha256"] == e["sha256"] and generic[name]["size"] == e["size"]


@pytest.mark.parametrize("name", [
    "telem_intel_native.dll.before-preview-20261026", "telem_intel_native.dll.bak_slice_qp_v1",
    "telem_d3d11_generic.dll.prev", "x.dll.bak", "telem_amd_native.dll.golden-5R", "ffmpeg.exe.old",
])
def test_dead_backups_detected(name):
    assert is_dead_backup(name)


@pytest.mark.parametrize("name", [
    "sc_h_intel_native.dll", "telem_intel_native.dll", "libc++.dll.a", "oleacc.dll.tlb",
    "SportCamHUD.exe.manifest", "avcodec-63.dll", "telem_gpmf_native.pyd", "python3.dll",
])
def test_regular_files_kept(name):
    assert not is_dead_backup(name)


def test_verify_dist_flags_backup_and_missing_intel_dll(tmp_path):
    (tmp_path / "runtime/intel/bin").mkdir(parents=True)
    (tmp_path / "runtime/intel/bin/telem_intel_native.dll.before-preview-20261026").write_bytes(b"old")
    result = verify_dist(tmp_path)
    assert not result["ok"]
    assert any("dead backup" in p for p in result["problems"])
    assert any("missing intel/bin/sc_h_intel_native.dll" in p for p in result["problems"])


def test_verify_dist_rejects_wrong_intel_dll(tmp_path):
    (tmp_path / "runtime/intel/bin").mkdir(parents=True)
    (tmp_path / "runtime/intel/bin/sc_h_intel_native.dll").write_bytes(b"not the release build")
    result = verify_dist(tmp_path)
    assert any("mismatch runtime/intel/bin/sc_h_intel_native.dll" in p for p in result["problems"])
