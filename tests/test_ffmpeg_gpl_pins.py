"""Tests for pinned GPL FFmpeg n9.0.1 lock, manifests, and license notices (P10.59L3)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


def test_ffmpeg_candidate_lock_is_gpl_without_nonfree():
    pins = json.loads((ROOT / "tools/generic_ffmpeg_nvenc13_pins.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "tools/ffmpeg_gpl_candidate_sources.lock.json").read_text(encoding="utf-8"))
    all_flags = [*pins["configure_flags"], *lock["common_configure"],
                 *lock["variants"]["cli"]["configure"], *lock["variants"]["modern"]["configure"]]
    assert "--enable-gpl" in all_flags
    assert "--enable-version3" in all_flags
    assert "--disable-autodetect" in all_flags
    assert "--enable-nonfree" not in all_flags

    # CLI must use NVENC 13.0 so Pascal R570-R580 and RTX R610+ share one safe binary
    assert lock["variants"]["cli"]["nv_codec_headers"] == "nv_codec_headers"
    assert lock["components"]["nv_codec_headers"]["nvenc_api"] == "13.0"
    # Modern shared runtime uses NVENC 13.1
    assert lock["variants"]["modern"]["nv_codec_headers"] == "modern_headers"
    assert lock["components"]["modern_headers"]["version"] == "n13.1.15.0"

    for key in ("ffmpeg", "x264", "x265", "dav1d", "zimg", "opencl_headers", "opencl_loader", "amf"):
        comp = lock["components"][key]
        assert len(comp["sha256"]) == 64
        assert comp["size"] > 0
        assert comp["license"]


def test_ffmpeg_manifests_provenance_and_pascal_unchanged():
    rt_manifest = json.loads((ROOT / "runtime/runtime_manifest.json").read_text(encoding="utf-8"))
    modern_manifest = json.loads((ROOT / "runtime/generic/ffmpeg_runtime_manifest.json").read_text(encoding="utf-8"))
    pascal_manifest = json.loads((ROOT / "runtime/generic/ffmpeg_runtime_pascal_manifest.json").read_text(encoding="utf-8"))
    prov = json.loads((ROOT / "SOURCE_PROVENANCE_MANIFEST.json").read_text(encoding="utf-8"))

    # Pascal runtime remains untouched
    assert pascal_manifest["nvenc_api"] == "13.0"
    assert pascal_manifest["files"]["avcodec-63.dll"]["sha256"].startswith("8814dd52")

    # Modern manifest matches SOURCE_PROVENANCE_MANIFEST
    prov_by_path = {b["path"]: b for b in prov["binaries"]}
    cli_prov = prov_by_path["runtime/common/ffmpeg/*"]
    mod_prov = prov_by_path["runtime/generic/bin/av*.dll (+ provided_by for runtime/intel/bin)"]
    assert cli_prov["corresponding_source_status"] == "PINNED_REPRODUCIBLE_IN_REPO"
    assert mod_prov["corresponding_source_status"] == "PINNED_REPRODUCIBLE_IN_REPO"

    for name, info in modern_manifest["files"].items():
        assert mod_prov["files"][name]["sha256"] == info["sha256"]
        assert mod_prov["files"][name]["size"] == info["size"]
    for entry in rt_manifest["common"]:
        if entry["path"].startswith("common/ffmpeg/"):
            fname = Path(entry["path"]).name
            assert cli_prov["files"][fname]["sha256"] == entry["sha256"]
            assert cli_prov["files"][fname]["size"] == entry["size"]


def test_required_ffmpeg_licenses_present():
    from runtime_dist_check import REQUIRED_LICENSE_FILES

    for rel in (
        "licenses/x264/COPYING",
        "licenses/x265/COPYING",
        "licenses/dav1d/COPYING",
        "licenses/zimg/COPYING",
        "licenses/OpenCL/LICENSE",
    ):
        assert rel in REQUIRED_LICENSE_FILES
        assert (ROOT / rel).is_file()
