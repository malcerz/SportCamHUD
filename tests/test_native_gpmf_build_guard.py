"""Verify native GPMF unified GPSFix/DOP filtering and build script safety guards (P10.53C)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BINDINGS = ROOT / "src" / "native" / "common" / "gpmf" / "gpmf_bindings.cpp"
EXTRACTOR = ROOT / "src" / "native" / "common" / "gpmf" / "gpmf_extractor.cpp"
MACRO = "TELEM_GPMF_EXPERIMENTAL_GPSFIX_FILTER"


def _load_build_module():
    spec = importlib.util.spec_from_file_location("build_native_gpmf_under_test", ROOT / "build_native_gpmf.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_unified_gpsfix_filter_is_active_in_production_native_gpmf():
    bindings_text = BINDINGS.read_text(encoding="utf-8")
    extractor_text = EXTRACTOR.read_text(encoding="utf-8")
    assert MACRO not in bindings_text, "old experimental macro must be retired in favor of unified P10.53C filter"
    assert '"gps_filter_version"' in bindings_text
    assert '"p10_53c_v1"' in bindings_text
    assert '"gps_quality"' in bindings_text
    assert '"gps_fix_samples"' in bindings_text
    assert '"gps_dop_samples"' in bindings_text
    assert "IsValidFix2D" in extractor_text
    assert "IsValidFix3D" in extractor_text
    assert "IsValidDop" in extractor_text


class _Recorder:
    def __init__(self):
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)

        class _Result:
            returncode, stdout, stderr = 0, "", ""
        return _Result()


def test_standard_build_does_not_define_the_experimental_macro(tmp_path, monkeypatch):
    module = _load_build_module()
    recorder = _Recorder()
    monkeypatch.setattr(module.subprocess, "run", recorder)
    module.build(tmp_path / "std")
    assert len(recorder.commands) == 1
    assert MACRO not in recorder.commands[0]


def test_experimental_build_is_explicit_and_never_targets_runtime(tmp_path, monkeypatch):
    module = _load_build_module()
    recorder = _Recorder()
    monkeypatch.setattr(module.subprocess, "run", recorder)
    module.build(tmp_path / "exp", experimental_gpsfix_filter=True)
    assert f"/D{MACRO}" in recorder.commands[0]
    with pytest.raises(SystemExit):
        module.build(ROOT / "runtime" / "common" / "telemetry" / "gpmf", experimental_gpsfix_filter=True)
    assert len(recorder.commands) == 1                  # the refused build never reached the compiler
