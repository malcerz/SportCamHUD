"""The standard native GPMF build keeps the production speed logic; the GPSFix filter is opt-in and sandboxed."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BINDINGS = ROOT / "src" / "native" / "common" / "gpmf" / "gpmf_bindings.cpp"
MACRO = "TELEM_GPMF_EXPERIMENTAL_GPSFIX_FILTER"


def _load_build_module():
    spec = importlib.util.spec_from_file_location("build_native_gpmf_under_test", ROOT / "build_native_gpmf.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_gpsfix_filter_exists_only_inside_the_experimental_macro_block():
    text = BINDINGS.read_text(encoding="utf-8")
    block = re.search(rf"#ifdef {MACRO}\s*\n(.*?)#else\s*\n(.*?)#endif", text, re.S)
    assert block, "speed filter must be wrapped in #ifdef/#else/#endif"
    experimental, production = block.group(1), block.group(2)
    assert "pt.fix == 2" in experimental
    assert "pt.fix" not in production
    assert "pt.speed3d > 1e-4" in production            # production logic: speed3d, else speed2d
    assert text.count("pt.fix") == experimental.count("pt.fix")      # no filter anywhere else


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
