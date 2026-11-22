"""P10.32: HUD provider lifetime (R1 of P10.31: use-after-close of NumPy memmap during export).

Scenarios run in a child process (tests/hud_lifetime_scenarios.py) because the original defect is an
access violation, not an exception. They use the production path: prepare_in_process (mmap-backed
provider), the real clear_hud_data_store and the real RenderMixin lease wrapper.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.ffmpeg import intel_native_exporter as ine
from src.prepared_hud_frames import HUDProviderClosed, lease_providers

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "tests" / "hud_lifetime_scenarios.py"


def _run(name: str, tmp_path: Path) -> str:
    env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path), PYTHONDONTWRITEBYTECODE="1",
               HUD_SCENARIO_PATH=os.pathsep.join(p for p in sys.path if p))
    proc = subprocess.run([sys.executable, "-s", "-E", "-B", str(SCENARIOS), name], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=300)
    out = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode == 0, (f"scenario {name} rc={proc.returncode:#x} "
                                  f"(0xC0000005 = use-after-close)\n{out[-4000:]}")
    assert "SCENARIO OK" in out, out[-4000:]
    return out


def test_sync_change_and_parallel_clear_during_active_export(tmp_path):
    """R1: sync change(s) + parallel clear_hud_data_store() while the exporter reads memmap data."""
    _run("sync_change_during_export", tmp_path)


def test_stop_and_exporter_error_during_hud_read(tmp_path):
    _run("stop_and_error_during_read", tmp_path)


def test_provider_shared_by_export_and_preview(tmp_path):
    _run("shared_by_export_and_preview", tmp_path)


def test_cut_view_keeps_evicted_base_alive(tmp_path):
    _run("export_view_keeps_base", tmp_path)


def test_gui_shutdown_stops_consumers_before_release(tmp_path):
    _run("gui_close", tmp_path)


def test_retain_cleanup_race_never_reads_closed_data(tmp_path):
    _run("retain_cleanup_race", tmp_path)


# ---- in-process contract of the provider API ---------------------------------------------------

def _provider():
    from tests.test_temp_dir_lifecycle import _hud_test_ctx
    ine.clear_hud_data_store()
    return ine.prepare_intel_hud_data(_hud_test_ctx())["provider"]


def test_release_of_last_consumer_completes_deferred_cleanup():
    prov = _provider()
    d = prov._temp_dir
    t1, t2 = prov.retain("a"), prov.retain("b")
    assert prov.cleanup() is False and d.is_dir()           # eviction while consumed: deferred
    prov.release(t1)
    assert d.is_dir(), "first release must not remove the dir"
    prov.release(t2)
    assert not d.exists() and prov.is_closed(), "last release must finish the deferred cleanup"


def test_release_without_pending_cleanup_keeps_provider():
    prov = _provider()
    with prov.lease("x"):
        pass
    assert not prov.is_closed() and prov._temp_dir.is_dir()
    assert prov.cleanup() is True


def test_retain_on_closed_provider_is_refused():
    prov = _provider()
    assert prov.cleanup() is True
    with pytest.raises(HUDProviderClosed):
        prov.retain("late")
    with pytest.raises(HUDProviderClosed):
        with prov.lease("late"):
            pass


def test_lease_providers_releases_on_exception_and_dedups():
    from contextlib import ExitStack
    prov = _provider()
    with pytest.raises(RuntimeError):
        with ExitStack() as stack:
            lease_providers(stack, "job", prov, prov, None)
            assert len(prov._consumers) == 1
            raise RuntimeError("boom")
    assert not prov.is_consumed()
    assert prov.cleanup() is True


def test_force_cleanup_is_not_used_by_store_eviction():
    prov = _provider()
    d = prov._temp_dir
    with prov.lease("export"):
        ine.clear_hud_data_store()
        assert d.is_dir() and not prov.is_closed()
    assert not d.exists()
