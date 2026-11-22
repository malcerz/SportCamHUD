"""P10.33: R2 of P10.31, TEMP leak when a HUD preparation is cancelled while its model process runs.

Scenarios run in a child interpreter (tests/hud_cancel_scenarios.py) with a private TEMP, an external
timeout and a diagnostic log file, through the production prepare_in_process() path.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "tests" / "hud_cancel_scenarios.py"


def _run(name: str, tmp_path: Path, timeout: int = 420) -> str:
    private_tmp = tmp_path / "tmp"
    private_tmp.mkdir()
    log = tmp_path / f"{name}.jsonl"
    env = dict(os.environ, TEMP=str(private_tmp), TMP=str(private_tmp), PYTHONDONTWRITEBYTECODE="1",
               HUD_SCENARIO_LOG=str(log), HUD_SCENARIO_PATH=os.pathsep.join(p for p in sys.path if p))
    out_file = tmp_path / f"{name}.out"
    with open(out_file, "w", encoding="utf-8", errors="replace") as fh:
        try:
            rc = subprocess.run([sys.executable, "-s", "-E", "-B", str(SCENARIOS), name], cwd=str(ROOT), env=env,
                                stdout=fh, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            rc = "TIMEOUT"
    out = out_file.read_text(encoding="utf-8", errors="replace")
    diag = log.read_text(encoding="utf-8") if log.exists() else ""
    assert rc == 0, f"scenario {name} rc={rc}\n--- diagnostics ({log}) ---\n{diag[-3000:]}\n--- output ---\n{out[-3000:]}"
    assert "SCENARIO OK" in out, out[-3000:]
    leftovers = [p.name for p in private_tmp.glob("SportCamHUD_prepared_*")]
    assert not leftovers, f"orphaned TEMP dirs after {name}: {leftovers}"
    return diag


def test_cancel_matrix_incl_critical_window(tmp_path):
    """0.4 / 1.5 / 1.8 / 2.0 / 2.2 / 2.4 / 2.6 s, critical 2.0-2.2 s window repeated."""
    _run("timed_cancels", tmp_path)


def test_cancel_at_each_phase_of_the_worker(tmp_path):
    _run("phase_cancels", tmp_path)


def test_cancel_and_immediate_reopen(tmp_path):
    _run("cancel_then_reopen", tmp_path)


def test_two_consecutive_preparations_do_not_touch_each_other(tmp_path):
    _run("consecutive", tmp_path)


def test_worker_exception_leaves_nothing(tmp_path):
    _run("child_exception", tmp_path)


def test_timeout_leaves_nothing(tmp_path):
    _run("timeout_cancel", tmp_path)


def test_gui_shutdown_during_preparation(tmp_path):
    _run("gui_close_during_preparation", tmp_path)


def test_cancel_does_not_touch_active_export_r1_guard(tmp_path):
    _run("cancel_during_active_export", tmp_path)


# ---- in-process safety of the ownership model ---------------------------------------------------

@pytest.fixture
def private_tmp(tmp_path, monkeypatch):
    d = tmp_path / "tmp"
    d.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(d))
    return d


def test_remove_generation_dir_refuses_foreign_paths(private_tmp, tmp_path):
    from src import prepared_hud_process as ph
    victim = tmp_path / "SportCamHUD_prepared_gen_victim"      # right name, wrong parent
    victim.mkdir()
    (victim / "keep.txt").write_text("user data")
    assert ph._remove_generation_dir(victim) is False and (victim / "keep.txt").exists()
    other = private_tmp / "somebody_elses"                       # right parent, wrong name
    other.mkdir()
    assert ph._remove_generation_dir(other) is False and other.is_dir()


def test_remove_generation_dir_does_not_follow_links(private_tmp, tmp_path):
    from src import prepared_hud_process as ph
    outside = tmp_path / "persistent_cache"
    outside.mkdir()
    (outside / "tile.png").write_text("tile")
    root = private_tmp / "SportCamHUD_prepared_gen_x"
    root.mkdir()
    (root / "inner").mkdir()
    (root / "inner" / "f.bin").write_text("x")
    link = root / "link_to_cache"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    assert ph._remove_generation_dir(root) is True
    assert not root.exists()
    assert (outside / "tile.png").read_text() == "tile", "followed a junction out of the generation directory"
    # and a generation dir that is itself a junction is refused
    target = tmp_path / "other_dir"
    target.mkdir()
    (target / "k.txt").write_text("k")
    jroot = private_tmp / "SportCamHUD_prepared_gen_junction"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(jroot), str(target)], check=True, capture_output=True)
    assert ph._remove_generation_dir(jroot) is False
    assert (target / "k.txt").exists()
    os.rmdir(jroot)


def test_child_reported_path_outside_generation_is_never_removed(private_tmp, tmp_path):
    from src import prepared_hud_process as ph
    from src.prepared_hud_frames import HUDNotReady, PreparedHUDFrameProvider
    victim = tmp_path / "users_documents"
    victim.mkdir()
    (victim / "thesis.docx").write_text("important")
    root = private_tmp / "SportCamHUD_prepared_gen_root"
    root.mkdir()
    prov = PreparedHUDFrameProvider.__new__(PreparedHUDFrameProvider)
    prov.__setstate__.__func__  # noqa: B018 (exists)
    import threading
    prov._lock = threading.RLock()
    prov._consumers, prov._closed, prov._cleanup_pending, prov._owner_root = set(), False, False, None
    prov._source_provider, prov.cache, prov._snapshot = None, None, str(victim / "hud_frames.pickle")
    prov._temp_dir = victim                                    # what a hostile/buggy child could report
    with pytest.raises(HUDNotReady):
        ph._adopt_child_provider(prov, root)
    assert (victim / "thesis.docx").read_text() == "important"
    assert prov._temp_dir is None


def test_unconfirmed_worker_exit_keeps_data_and_reports_error(private_tmp, monkeypatch):
    """terminate() that cannot be confirmed: keep the generation directory, raise, never delete."""
    import multiprocessing as mp
    import time
    from src import prepared_hud_process as ph
    from src.ffmpeg import intel_native_exporter as ine
    from src.prepared_hud_frames import HUDNotReady
    from tests.test_temp_dir_lifecycle import _hud_test_ctx

    class StuckProcess:
        exitcode = None
        def __init__(self, *a, **k): pass
        def start(self): pass
        def is_alive(self): return True
        def terminate(self): pass
        def kill(self): pass
        def join(self, timeout=None): pass

    real = mp.get_context("spawn")

    class Ctx:
        Pipe = staticmethod(real.Pipe)
        Process = StuckProcess

    monkeypatch.setattr(mp, "get_context", lambda *_a, **_k: Ctx)
    monkeypatch.setattr(ph, "_take_warm", lambda: None)
    ine.clear_hud_data_store()
    t0 = time.monotonic()
    with pytest.raises(HUDNotReady, match="nie potwierdzono"):
        ph.prepare_in_process(_hud_test_ctx(), cancelled=lambda: time.monotonic() - t0 > 0.3)
    kept = list(private_tmp.glob("SportCamHUD_prepared_gen_*"))
    assert len(kept) == 1, "data of an unconfirmed worker must be kept"
    import shutil
    shutil.rmtree(kept[0])
