"""Unit tests for portable Generic D3D11 Pascal (NVENC 13.0) selection, provisioning, and cleanup."""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


def test_default_ffmpeg_manifest_matches_intel_provided_by():
    """runtime/generic/ffmpeg_runtime_manifest.json must be pinned GPL 9.0.1 and match Intel provided_by."""
    generic = json.loads((ROOT / "runtime/generic/ffmpeg_runtime_manifest.json").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "runtime/runtime_manifest.json").read_text(encoding="utf-8"))
    assert "9.0.1" in generic["source"] and "gyan.dev" not in generic["source"].lower()
    for entry in manifest["intel"]:
        if entry.get("provided_by"):
            name = Path(entry["provided_by"]).name
            assert generic["files"][name]["sha256"] == entry["sha256"]
            assert generic["files"][name]["size"] == entry["size"]


def test_pascal_manifest_matches_pins_and_provision_entries():
    pascal = json.loads((ROOT / "runtime/generic/ffmpeg_runtime_pascal_manifest.json").read_text(encoding="utf-8"))
    pins = json.loads((ROOT / "tools/generic_ffmpeg_nvenc13_pins.json").read_text(encoding="utf-8"))
    assert pascal["nvenc_api"] == "13.0"
    assert set(pascal["files"].keys()) == set(pins["runtime_files"])

    import provision_runtime
    p_entries = [e for e in provision_runtime.entries() if e["vendor"] == "generic_pascal"]
    assert {Path(e["path"]).name for e in p_entries} == set(pins["runtime_files"])
    for e in p_entries:
        name = Path(e["path"]).name
        assert e["path"] == f"runtime/generic/bin_pascal/{name}"
        assert e["sha256"] == pascal["files"][name]["sha256"]


@pytest.mark.parametrize(
    ("gpus", "driver", "env", "expected_variant"),
    [
        ([("Quadro P400", (6, 1))], (582, 78), {}, "pascal"),
        ([("NVIDIA GeForce RTX 5070 Ti", (12, 0))], (615, 0), {}, "default"),
        ([("NVIDIA GeForce RTX 5070 Ti", (12, 0))], (582, 78), {}, "pascal"),
        ([], None, {}, "default"),
        ([("Quadro P400", (6, 1))], (582, 78), {"SC_H_GENERIC_FFMPEG_VARIANT": "default"}, "default"),
        ([("NVIDIA GeForce RTX 5070 Ti", (12, 0))], (615, 0), {"SC_H_GENERIC_FFMPEG_VARIANT": "pascal"}, "pascal"),
    ],
)
def test_resolve_ffmpeg_runtime_dir_variants(tmp_path, monkeypatch, gpus, driver, env, expected_variant):
    from src.runtime_paths import NvidiaGpuInfo
    from src.ffmpeg import generic_d3d11 as tg

    rt = tmp_path / "runtime"
    (rt / "generic" / "bin").mkdir(parents=True)
    (rt / "generic" / "bin_pascal").mkdir(parents=True)
    for name in tg.FFMPEG_PRELOAD_ORDER:
        (rt / "generic" / "bin_pascal" / name).write_bytes(b"nvenc13")

    monkeypatch.delenv("SC_H_GENERIC_FFMPEG_DIR", raising=False)
    monkeypatch.delenv("SC_H_GENERIC_FFMPEG_VARIANT", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_FFMPEG_DIR", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_FFMPEG_VARIANT", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)

    monkeypatch.setattr("src.runtime_paths.get_runtime_dir", lambda: rt)
    monkeypatch.setattr(
        "src.runtime_paths.detect_nvidia_gpus",
        lambda refresh=False: [NvidiaGpuInfo(name, cap, "mock") for name, cap in gpus],
    )
    monkeypatch.setattr(tg, "_detect_nvidia_driver_version", lambda: driver)

    ff_dir, variant, _reason = tg.resolve_ffmpeg_runtime_dir()
    assert variant == expected_variant
    if expected_variant == "pascal":
        assert ff_dir == rt / "generic" / "bin_pascal"
    else:
        assert ff_dir == rt / "generic" / "bin"


def test_pascal_missing_bin_pascal_raises_explicit_error_instead_of_nvenc13_1(tmp_path, monkeypatch):
    from src.runtime_paths import NvidiaGpuInfo
    from src.ffmpeg import generic_d3d11 as tg

    rt = tmp_path / "runtime"
    (rt / "generic" / "bin").mkdir(parents=True)
    (rt / "generic" / "bin" / "sc_h_d3d11_generic.dll").write_bytes(b"stub")
    (rt / "generic" / "bin" / "avcodec-63.dll").write_bytes(b"nvenc13.1")

    monkeypatch.delenv("SC_H_GENERIC_FFMPEG_DIR", raising=False)
    monkeypatch.delenv("SC_H_GENERIC_FFMPEG_VARIANT", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_FFMPEG_DIR", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_FFMPEG_VARIANT", raising=False)
    monkeypatch.setattr("src.runtime_paths.get_runtime_dir", lambda: rt)
    monkeypatch.setattr(
        "src.runtime_paths.detect_nvidia_gpus",
        lambda refresh=False: [NvidiaGpuInfo("Quadro P400", (6, 1), "mock")],
    )
    monkeypatch.setattr(tg, "_detect_nvidia_driver_version", lambda: (582, 78))
    monkeypatch.setattr(tg, "_lib", None)

    with pytest.raises(tg.PascalRuntimeMissingError) as exc_info:
        tg.resolve_ffmpeg_runtime_dir()
    msg = str(exc_info.value)
    assert "bin_pascal" in msg
    assert "NVENC 13.1" in msg
    assert "provision_runtime.py" in msg

    with pytest.raises(tg.PascalRuntimeMissingError):
        tg.resolve_generic_selection(3840, 2160, True, 40000)


def test_package_bin_dir_and_provision_from_package(tmp_path, monkeypatch):
    import build_generic_ffmpeg_nvenc13 as builder
    import provision_runtime

    fake_bin = tmp_path / "dist_bin"
    fake_bin.mkdir()
    pins = builder.load_pins()
    expected = {}
    for idx, name in enumerate(pins["runtime_files"]):
        data = f"dll-payload-{name}-{idx}".encode("utf-8")
        (fake_bin / name).write_bytes(data)
        expected[name] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    pkg_dir = tmp_path / "pkg_dir"
    pkg_zip = tmp_path / "pkg.zip"
    rep = builder.package_bin_dir(fake_bin, package_dir=pkg_dir, package_zip=pkg_zip)
    assert rep["files"] == expected
    assert (pkg_dir / "SHA256SUMS.txt").is_file()
    assert (pkg_dir / "PROVENANCE.md").is_file()
    assert (pkg_dir / "LICENSES_NOTICE.md").is_file()
    assert (pkg_dir / "ffmpeg_runtime_pascal_manifest.json").is_file()
    assert pkg_zip.is_file()

    # Verify provision_runtime stages and validates hashes from the package zip
    rt_root = tmp_path / "checkout"
    (rt_root / "runtime" / "generic").mkdir(parents=True)
    monkeypatch.setattr(provision_runtime, "ROOT", rt_root)
    monkeypatch.setattr(
        provision_runtime,
        "entries",
        lambda: [
            {
                "path": f"runtime/generic/bin_pascal/{name}",
                "vendor": "generic_pascal",
                "size": meta["size"],
                "sha256": meta["sha256"],
                "required": False,
            }
            for name, meta in expected.items()
        ],
    )
    monkeypatch.setattr(
        sys, "argv",
        ["provision_runtime.py", "--pascal-from", str(pkg_zip), "--vendors", "generic_pascal"],
    )
    assert provision_runtime.main() == 0
    for name, meta in expected.items():
        staged = rt_root / "runtime" / "generic" / "bin_pascal" / name
        assert staged.is_file()
        assert hashlib.sha256(staged.read_bytes()).hexdigest() == meta["sha256"]


def test_provision_copy_from_zip_verifies_sha256(tmp_path):
    import provision_runtime

    payload = b"dummy-pascal-dll-content"
    digest = hashlib.sha256(payload).hexdigest()
    zip_path = tmp_path / "pkg.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("dist/bin/avcodec-63.dll", payload)
        zf.writestr("dist/bin/bad.dll", b"tampered")

    dst_ok = tmp_path / "out" / "avcodec-63.dll"
    dst_bad = tmp_path / "out" / "bad.dll"
    with zipfile.ZipFile(zip_path) as zf:
        assert provision_runtime._copy_from_zip(
            zf, "runtime/generic/bin_pascal/avcodec-63.dll", dst_ok, len(payload), digest
        ) == "copied"
        assert dst_ok.read_bytes() == payload
        bad_res = provision_runtime._copy_from_zip(
            zf, "runtime/generic/bin_pascal/bad.dll", dst_bad, len(payload), digest
        )
        assert bad_res.startswith("REFUSED:")
        assert not dst_bad.exists()


def test_real_export_finalize_cleans_only_run_owned_temp_dirs(tmp_path, monkeypatch):
    import generic_d3d11_real_export as harness

    historical_dir = tmp_path / "SportCamHUD_prepared_gen_historical"
    historical_dir.mkdir()
    (historical_dir / "keep.txt").write_text("historical", encoding="utf-8")

    owned_dir = tmp_path / "SportCamHUD_prepared_gen_current"
    owned_dir.mkdir()
    (owned_dir / "temp.bin").write_bytes(b"123")

    class AliveThread:
        def __init__(self):
            self.alive = True
        def is_alive(self):
            return self.alive

    worker = AliveThread()
    cleanup_calls = []

    ctrl = SimpleNamespace(
        render_worker_thread=worker,
        _active_render_generation_id=7,
        _prepared_hud_provider=SimpleNamespace(generation_dir=owned_dir),
        _prepared_hud_export_provider=None,
        _preview_previous_hud_provider=None,
        signals=SimpleNamespace(
            sig_render_cancel_requested=SimpleNamespace(emit=lambda _req: setattr(worker, "alive", False))
        ),
        cleanup_temporary_resources=lambda: cleanup_calls.append("cleaned"),
    )
    app = SimpleNamespace(processEvents=lambda: None, exec=lambda: 0, quit=lambda: None)
    win = SimpleNamespace(close=lambda: True)

    monkeypatch.setattr("shiboken6.isValid", lambda _w: False)
    monkeypatch.setattr("PySide6.QtCore.QCoreApplication.sendPostedEvents", lambda *a: None)
    monkeypatch.setattr("PySide6.QtCore.QTimer.singleShot", lambda *a: None)
    monkeypatch.setattr("src.ffmpeg.intel_native_exporter.clear_hud_data_store", lambda: cleanup_calls.append("cleared"))
    monkeypatch.setattr("src.prepared_hud_process.wait_for_preparations", lambda _t: True)

    harness.finalize_harness_session(app, ctrl, win)

    assert not worker.alive
    assert cleanup_calls[:2] == ["cleaned", "cleared"]
    assert not owned_dir.exists()
    assert historical_dir.is_dir()
    assert (historical_dir / "keep.txt").read_text(encoding="utf-8") == "historical"
