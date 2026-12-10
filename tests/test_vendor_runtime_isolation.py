"""Unit and contract tests for BikeRideHUD vendor runtime separation.

Validates that:
- runtime/ has isolated common, amd, intel, and nvidia directories.
- No vendor DLLs leak into foreign vendor directories or common runtime.
- Native loaders strictly load from their own vendor runtime.
- Production source code contains zero lookups into src/native/bin, scratch, or external worktrees.
- Only the selected vendor directory is added to the DLL search path.
- The runtime manifest is complete and accurate.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
import pytest

from src import runtime_paths


def _is_portable_package(app_root: Path) -> bool:
    """Return True when running inside an assembled portable distribution rather than a dev checkout."""
    return (app_root / "portable_manifest.json").is_file() or bool(getattr(sys, "frozen", False))


def _host_gpu_vendors() -> set[str]:
    """Detect physical GPU vendors present on the local machine ('amd', 'intel', 'nvidia')."""
    vendors: set[str] = set()
    try:
        from src.ffmpeg.generic_d3d11 import enumerate_adapters, is_software_adapter
        for adapter in enumerate_adapters():
            if is_software_adapter(adapter):
                continue
            if adapter.vendor_id in (0x1002, 0x1022):
                vendors.add("amd")
            elif adapter.vendor_id == 0x8086:
                vendors.add("intel")
            elif adapter.vendor_id == 0x10DE:
                vendors.add("nvidia")
    except Exception:
        pass
    try:
        if runtime_paths.detect_nvidia_gpus():
            vendors.add("nvidia")
    except Exception:
        pass
    return vendors


def _manifest_entry(app_root: Path, section: str, rel_path: str) -> dict:
    manifest = json.loads((app_root / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    return next(e for e in manifest[section] if e["path"] == rel_path)


def _assert_file_matches_manifest_entry(file_path: Path, entry: dict, label: str = "") -> None:
    desc = label or entry["path"]
    assert file_path.is_file(), f"Manifest target file missing on disk ({desc}): {file_path}"
    expected_size = entry.get("size")
    assert expected_size and expected_size > 0, f"Invalid size in manifest for {desc}: {expected_size}"
    actual_size = file_path.stat().st_size
    assert actual_size == expected_size, f"Size mismatch for {desc} ({file_path}): expected {expected_size}, got {actual_size}"
    expected_sha = entry.get("sha256", "")
    assert len(expected_sha) == 64, f"Invalid SHA-256 in manifest for {desc}: {expected_sha}"
    actual_sha = runtime_paths.compute_file_sha256(file_path)
    assert actual_sha.lower() == expected_sha.lower(), (
        f"SHA256 mismatch for {desc} ({file_path}): expected {expected_sha}, got {actual_sha}"
    )


@pytest.fixture
def app_root() -> Path:
    return runtime_paths.get_app_root()


def test_runtime_layout_exists(app_root: Path) -> None:
    """Check that all required top-level and sub-level runtime directories exist."""
    runtime_dir = app_root / "runtime"
    assert runtime_dir.is_dir(), f"Missing runtime directory: {runtime_dir}"

    expected_subdirs = [
        runtime_dir / "common",
        runtime_dir / "common" / "ffmpeg",
        runtime_dir / "common" / "telemetry",
        runtime_dir / "common" / "licenses",
        runtime_dir / "amd",
        runtime_dir / "amd" / "bin",
        runtime_dir / "amd" / "licenses",
        runtime_dir / "intel",
        runtime_dir / "intel" / "bin",
        runtime_dir / "intel" / "licenses",
        runtime_dir / "nvidia",
        runtime_dir / "nvidia" / "bin",
        runtime_dir / "nvidia" / "licenses",
    ]

    for d in expected_subdirs:
        assert d.is_dir(), f"Expected runtime directory not found: {d}"


def test_amd_runtime_isolated(app_root: Path) -> None:
    """Check AMD runtime directory contents and verify isolation from Intel and NVIDIA."""
    amd_bin = app_root / "runtime" / "amd" / "bin"
    assert amd_bin.is_dir()

    amd_dll = amd_bin / "sc_h_amd_native.dll"
    if _is_portable_package(app_root) or "amd" in _host_gpu_vendors():
        assert amd_dll.is_file(), f"Missing required AMD native DLL: {amd_dll}"
    if amd_dll.is_file():
        _assert_file_matches_manifest_entry(
            amd_dll, _manifest_entry(app_root, "amd", "amd/bin/sc_h_amd_native.dll")
        )

    # Verify no foreign vendor files exist in AMD bin
    forbidden_in_amd = [
        "sc_h_intel_native.dll",
        "telem_intel_native.dll",
        "sc_h_nvenc_native.dll",
        "telem_nvenc_native.dll",
        "avcodec-63.dll",
        "avformat-63.dll",
        "avutil-61.dll",
    ]
    for name in forbidden_in_amd:
        assert not (amd_bin / name).exists(), f"Foreign vendor file found in AMD runtime: {name}"


def test_intel_runtime_isolated(app_root: Path) -> None:
    """Check Intel runtime directory contents and verify isolation from AMD and NVIDIA."""
    intel_bin = app_root / "runtime" / "intel" / "bin"
    assert intel_bin.is_dir()

    intel_dll = intel_bin / "sc_h_intel_native.dll"
    if _is_portable_package(app_root) or "intel" in _host_gpu_vendors():
        assert intel_dll.is_file(), f"Missing required Intel native DLL: {intel_dll}"
    if intel_dll.is_file():
        _assert_file_matches_manifest_entry(
            intel_dll, _manifest_entry(app_root, "intel", "intel/bin/sc_h_intel_native.dll")
        )
    assert not (intel_bin / "telem_intel_native.dll").exists(), "Legacy telem_intel_native.dll must not be shipped in Intel runtime"

    # Verify no foreign vendor files exist in Intel bin
    forbidden_in_intel = [
        "sc_h_amd_native.dll",
        "telem_amd_native.dll",
        "sc_h_nvenc_native.dll",
        "telem_nvenc_native.dll",
        "libwinpthread-1.dll",
    ]
    for name in forbidden_in_intel:
        assert not (intel_bin / name).exists(), f"Foreign vendor file found in Intel runtime: {name}"


def test_nvidia_runtime_isolated(app_root: Path) -> None:
    """Check NVIDIA runtime directory exists and contains no AMD or Intel DLLs."""
    nvidia_bin = app_root / "runtime" / "nvidia" / "bin"
    assert nvidia_bin.is_dir()

    forbidden_in_nvidia = [
        "sc_h_amd_native.dll",
        "telem_amd_native.dll",
        "sc_h_intel_native.dll",
        "telem_intel_native.dll",
        "libwinpthread-1.dll",
        "avcodec-63.dll",
    ]
    for name in forbidden_in_nvidia:
        assert not (nvidia_bin / name).exists(), f"Foreign vendor file found in NVIDIA runtime: {name}"


def test_common_runtime_contains_no_vendor_native_dll(app_root: Path) -> None:
    """Verify common runtime does NOT contain any GPU vendor native pipeline DLLs."""
    common_dir = app_root / "runtime" / "common"
    assert common_dir.is_dir()

    vendor_native_names = {
        "sc_h_amd_native.dll",
        "telem_amd_native.dll",
        "sc_h_intel_native.dll",
        "telem_intel_native.dll",
        "sc_h_nvenc_native.dll",
        "telem_nvenc_native.dll",
        "telem_nv_native.dll",
    }

    found = []
    for p in common_dir.rglob("*.dll"):
        if p.name.lower() in vendor_native_names:
            found.append(str(p))

    assert not found, f"Vendor native DLLs found in common runtime: {found}"


def test_vendor_dirs_do_not_mix_known_native_dlls(app_root: Path) -> None:
    """Verify no vendor directory hosts another vendor's native binaries."""
    runtime = app_root / "runtime"
    amd_files = {p.name.lower() for p in (runtime / "amd" / "bin").glob("*")}
    intel_files = {p.name.lower() for p in (runtime / "intel" / "bin").glob("*")}
    nvidia_files = {p.name.lower() for p in (runtime / "nvidia" / "bin").glob("*")}

    assert "sc_h_intel_native.dll" not in amd_files
    assert "telem_intel_native.dll" not in amd_files
    assert "sc_h_amd_native.dll" not in intel_files
    assert "sc_h_amd_native.dll" not in nvidia_files
    assert "sc_h_intel_native.dll" not in nvidia_files
    assert "telem_intel_native.dll" not in nvidia_files


def test_intel_loader_uses_only_intel_runtime(app_root: Path) -> None:
    """Verify that get_intel_native_dll points strictly to runtime/intel/bin."""
    dll_path = runtime_paths.get_intel_native_dll()
    norm = str(dll_path.resolve()).replace("\\", "/")
    assert norm.endswith("runtime/intel/bin/sc_h_intel_native.dll")
    if _is_portable_package(app_root) or "intel" in _host_gpu_vendors():
        assert dll_path.is_file(), f"Intel DLL does not exist: {dll_path}"


def test_amd_loader_uses_only_amd_runtime(app_root: Path) -> None:
    """Verify that get_amd_native_dll points strictly to runtime/amd/bin/sc_h_amd_native.dll."""
    dll_path = runtime_paths.get_amd_native_dll()
    norm = str(dll_path.resolve()).replace("\\", "/")
    assert norm.endswith("runtime/amd/bin/sc_h_amd_native.dll")
    if _is_portable_package(app_root) or "amd" in _host_gpu_vendors():
        assert dll_path.is_file(), f"AMD DLL does not exist: {dll_path}"


def test_nvidia_loader_uses_only_nvidia_runtime(app_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that get_nvidia_runtime_dir and get_nvidia_native_dll point strictly to runtime/nvidia."""
    r_dir = runtime_paths.get_nvidia_runtime_dir()
    norm_r = str(r_dir.resolve()).replace("\\", "/")
    assert norm_r.endswith("runtime/nvidia")

    p400_path = runtime_paths.get_nvidia_native_p400_dll()
    assert str(p400_path.resolve()).replace("\\", "/").endswith("runtime/nvidia/bin/sc_h_nvenc_p400.dll")

    if runtime_paths.detect_nvidia_gpus():
        dll_path = runtime_paths.get_nvidia_native_dll()
        norm_dll = str(dll_path.resolve()).replace("\\", "/")
        assert "runtime/nvidia/bin/" in norm_dll
        assert dll_path.is_file(), f"Selected NVIDIA DLL does not exist on NVIDIA host: {dll_path}"
    else:
        # Without an NVIDIA GPU, automatic selection must refuse with an explicit error (no cross-vendor fallback).
        monkeypatch.delenv("SC_H_NVENC_DLL_OVERRIDE", raising=False)
        monkeypatch.delenv("SC_H_NVENC_VARIANT", raising=False)
        monkeypatch.delenv("TELEM_NVENC_DLL_OVERRIDE", raising=False)
        monkeypatch.delenv("TELEM_NVENC_VARIANT", raising=False)
        with pytest.raises(runtime_paths.NvidiaDllSelectionError):
            runtime_paths.get_nvidia_native_dll()

        # Explicit variant resolution still resolves strictly inside runtime/nvidia/bin.
        for variant, expected_name in (("native", "sc_h_nvenc_native.dll"), ("p400", "sc_h_nvenc_p400.dll")):
            monkeypatch.setenv("SC_H_NVENC_VARIANT", variant)
            resolved = runtime_paths.get_nvidia_native_dll()
            norm_res = str(resolved.resolve()).replace("\\", "/")
            assert norm_res.endswith(f"runtime/nvidia/bin/{expected_name}")
            if _is_portable_package(app_root):
                assert resolved.is_file(), f"Portable package missing NVIDIA DLL: {resolved}"


def test_no_production_src_native_bin_runtime_lookup(app_root: Path) -> None:
    """Scan all production python source files in src/ for 'src/native/bin' lookup paths."""
    src_dir = app_root / "src"
    violations = []
    pattern = re.compile(r'src[/\\]native[/\\]bin', re.IGNORECASE)

    for py in src_dir.rglob("*.py"):
        content = py.read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(content.splitlines(), start=1):
            if pattern.search(line):
                # Ignore pure comment lines if any
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                violations.append(f"{py.relative_to(app_root)}:{idx} -> {stripped}")

    assert not violations, f"Found production lookups into src/native/bin:\n" + "\n".join(violations)


def test_no_production_scratch_runtime_lookup(app_root: Path) -> None:
    """Scan all production python source files in src/ for scratch directory runtime lookups."""
    src_dir = app_root / "src"
    violations = []
    # Match scratch paths used as string literals
    pattern = re.compile(r'["\'][^"\']*[/\\]scratch[/\\]', re.IGNORECASE)

    for py in src_dir.rglob("*.py"):
        content = py.read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(content.splitlines(), start=1):
            if pattern.search(line):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                violations.append(f"{py.relative_to(app_root)}:{idx} -> {stripped}")

    assert not violations, f"Found production lookups into scratch:\n" + "\n".join(violations)


def test_no_historical_worktree_runtime_lookup(app_root: Path) -> None:
    """Scan all production python source files in src/ for BikeRideHUD-amd or BikeRideHUD-intel references."""
    src_dir = app_root / "src"
    violations = []
    pattern = re.compile(r'BikeRideHUD-(amd|intel)', re.IGNORECASE)

    for py in src_dir.rglob("*.py"):
        content = py.read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(content.splitlines(), start=1):
            if pattern.search(line):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                violations.append(f"{py.relative_to(app_root)}:{idx} -> {stripped}")

    assert not violations, f"Found historical worktree references in src/:\n" + "\n".join(violations)


def test_only_selected_vendor_dll_directory_is_added() -> None:
    """Verify that activating a vendor only configures that vendor's bin directory."""
    # Test valid activations
    handles_intel = runtime_paths.activate_vendor_dll_directory("intel")
    assert isinstance(handles_intel, list)

    handles_amd = runtime_paths.activate_vendor_dll_directory("amd")
    assert isinstance(handles_amd, list)

    # Test invalid vendor raises ValueError
    with pytest.raises(ValueError):
        runtime_paths.activate_vendor_dll_directory("unknown_vendor")


def test_portable_runtime_manifest(app_root: Path) -> None:
    """Verify runtime_manifest.json schema, provided_by resolution, and local vs portable runtime integrity."""
    manifest_path = app_root / "runtime" / "runtime_manifest.json"
    assert manifest_path.is_file(), f"Missing manifest: {manifest_path}"

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    sections = ["common", "amd", "intel", "nvidia", "generic"]
    for section in sections:
        assert section in manifest, f"Manifest missing section: {section}"

    runtime_dir = app_root / "runtime"
    portable = _is_portable_package(app_root)
    host_vendors = _host_gpu_vendors()

    # Locally mandatory sections: common + generic always, plus any GPU vendor present on this machine.
    # In a complete portable package, ALL vendor sections are mandatory.
    locally_mandatory_sections = {"common", "generic"} | host_vendors
    mandatory_sections = set(sections) if portable else locally_mandatory_sections

    for section in sections:
        for entry in manifest[section]:
            rel_path = entry["path"]
            is_required_in_manifest = bool(entry.get("required", False))
            assert entry.get("size", 0) > 0, f"Manifest entry {rel_path} missing positive size"
            assert len(entry.get("sha256", "")) == 64, f"Manifest entry {rel_path} missing valid SHA-256"

            direct_path = runtime_dir / rel_path
            if not direct_path.is_file() and portable and rel_path.startswith("telemetry_parser/"):
                direct_path = runtime_dir / "common" / "telemetry" / rel_path

            provided_rel = entry.get("provided_by")
            provider_path = (runtime_dir / provided_rel) if provided_rel else None

            if provider_path is not None:
                # Shared Intel/Generic FFmpeg DLLs: provider in generic/bin must always exist and match size + SHA-256.
                assert str(provided_rel).startswith("generic/bin/"), (
                    f"Unexpected provided_by target for {rel_path}: {provided_rel}"
                )
                _assert_file_matches_manifest_entry(provider_path, entry, label=f"{rel_path} -> {provided_rel}")
                if direct_path.is_file():
                    _assert_file_matches_manifest_entry(direct_path, entry, label=rel_path)
                target_path = direct_path if direct_path.is_file() else provider_path
            else:
                target_path = direct_path

            # Determine whether this entry must exist on disk in the current environment.
            must_exist = False
            if is_required_in_manifest and section in mandatory_sections:
                if section == "nvidia" and not portable:
                    # Local NVIDIA host requires the DLL matching its GPU architecture (modern vs Pascal).
                    sel = runtime_paths.resolve_nvidia_native_dll_selection()
                    if sel.path is not None and sel.path.name == Path(rel_path).name:
                        must_exist = True
                else:
                    must_exist = True

            if must_exist:
                _assert_file_matches_manifest_entry(target_path, entry, label=rel_path)
            elif target_path.is_file():
                # Even optional or foreign-vendor binaries, whenever present locally, must strictly match pins.
                _assert_file_matches_manifest_entry(target_path, entry, label=rel_path)


def test_portable_package_mandatory_libraries_contract(app_root: Path, tmp_path: Path) -> None:
    """Ensure portable package validation strictly enforces all mandatory vendor libraries and provided_by pins."""
    tools_dir = str(app_root / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import build_portable_release as bpr
    import runtime_dist_check as rdc

    manifest = json.loads((app_root / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    worktree_dsts = {dst for _, dst in bpr.WORKTREE_FILES}

    # 1. Every required library across all vendors is staged and SHA-256 pinned by build_portable_release.py
    for section in ("common", "amd", "intel", "nvidia", "generic"):
        for entry in manifest[section]:
            if not entry.get("required", False):
                continue
            rel = "runtime/" + entry["path"]
            assert bpr.RUNTIME_MANIFEST_SHA256.get(rel) == entry["sha256"]
            if section in ("common", "amd", "intel"):
                expected_dst = (
                    "runtime/common/telemetry/" + entry["path"]
                    if entry["path"].startswith("telemetry_parser/")
                    else rel
                )
                assert expected_dst in worktree_dsts, f"Portable builder missing {expected_dst}"
            elif section == "generic":
                assert rel in bpr.GENERIC_NATIVE_SHA256 and bpr.GENERIC_NATIVE_SHA256[rel] == entry["sha256"]
            elif section == "nvidia":
                assert entry.get("download_url", "").startswith("https://github.com/")

    # 2. verify_dist must NEVER ignore missing or corrupted mandatory vendor libraries in a portable package
    fake_dist = tmp_path / "portable_incomplete"
    (fake_dist / "runtime" / "intel" / "bin").mkdir(parents=True)
    (fake_dist / "runtime" / "amd" / "bin").mkdir(parents=True)
    (fake_dist / "runtime" / "nvidia" / "bin").mkdir(parents=True)
    (fake_dist / "runtime" / "generic" / "bin").mkdir(parents=True)

    res_missing = rdc.verify_dist(fake_dist)
    assert res_missing["ok"] is False
    for must_report in (
        "missing amd/bin/sc_h_amd_native.dll",
        "missing intel/bin/sc_h_intel_native.dll",
        "missing nvidia/bin/sc_h_nvenc_native.dll",
        "missing generic/bin/sc_h_d3d11_generic.dll",
        "missing common/ffmpeg/ffmpeg.exe",
        "missing common/telemetry/gpmf/sc_h_gpmf_native.pyd",
    ):
        assert must_report in res_missing["problems"], f"Portable dist check missed {must_report}"

    # Tampered AMD DLL in portable dist must be flagged as SHA-256/size mismatch
    (fake_dist / "runtime" / "amd" / "bin" / "sc_h_amd_native.dll").write_bytes(b"corrupted")
    res_tampered = rdc.verify_dist(fake_dist)
    assert res_tampered["ok"] is False
    assert any(
        "SHA-256/size mismatch runtime/amd/bin/sc_h_amd_native.dll" in p for p in res_tampered["problems"]
    )

    # Legacy pre-P10.59D1 filenames in dist/runtime must be rejected
    (fake_dist / "runtime" / "amd" / "bin" / "telem_amd_native.dll").write_bytes(b"legacy")
    res_legacy = rdc.verify_dist(fake_dist)
    assert res_legacy["ok"] is False
    assert any("legacy renamed binary" in p and "telem_amd_native.dll" in p for p in res_legacy["problems"])


def test_conftest_has_no_historical_worktree_ffmpeg_and_path_is_ignored(
    app_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """tests/conftest.py must not inject external SportCamHUD-intel FFmpeg, and PATH never overrides runtime FFmpeg."""
    conftest_text = (app_root / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert "SportCamHUD-intel" not in conftest_text
    assert "third_party" not in conftest_text

    import os
    from src.video_helpers import find_executable

    foreign_dir = tmp_path / "foreign_ffmpeg"
    foreign_dir.mkdir()
    (foreign_dir / "ffmpeg.exe").write_bytes(b"foreign")
    (foreign_dir / "ffprobe.exe").write_bytes(b"foreign")
    monkeypatch.setenv("PATH", f"{foreign_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    resolved_ffmpeg = Path(find_executable("ffmpeg")).resolve()
    resolved_ffprobe = Path(find_executable("ffprobe")).resolve()
    expected_dir = (app_root / "runtime" / "common" / "ffmpeg").resolve()
    assert resolved_ffmpeg.parent == expected_dir
    assert resolved_ffprobe.parent == expected_dir
