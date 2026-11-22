"""Subprocess scenarios for P10.33 (R2: TEMP leak when a HUD preparation is cancelled).

Run as ``python tests/hud_cancel_scenarios.py <name>`` by test_hud_cancel_r2.py.
Everything goes through the PRODUCTION path: ``prepare_in_process`` (spawned model process, generation
directory owned by the parent, terminate() on cancel), the real ``clear_hud_data_store`` and, for R1
protection, the real lease wrapper of P10.32. The parent TEMP is private to the scenario, so "no new
SportCamHUD_prepared_* directory" is exact. Diagnostics go to HUD_SCENARIO_LOG (JSON lines).
"""
from __future__ import annotations

import json
import multiprocessing
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.extend(p for p in os.environ.get("HUD_SCENARIO_PATH", "").split(os.pathsep) if p and p not in sys.path)

LOG = os.environ.get("HUD_SCENARIO_LOG")


def log(**kw):
    line = json.dumps(dict(t=round(time.monotonic() - T0, 3), **kw), default=str, ensure_ascii=False)
    print(line, flush=True)
    if LOG:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


T0 = time.monotonic()


def expect(cond, msg):
    if not cond:
        log(ev="SCENARIO_FAIL", msg=msg)
        print("SCENARIO FAIL:", msg, flush=True)
        sys.exit(3)


def tdirs():
    return {p.name for p in Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*")}


def children():
    return [p.name for p in multiprocessing.active_children()]


def _imports():
    global ine, ph, HUDNotReady, L
    from src.ffmpeg import intel_native_exporter as ine  # noqa: F401
    from src import prepared_hud_process as ph  # noqa: F401
    from src.prepared_hud_frames import HUDNotReady  # noqa: F401
    from tests import hud_lifetime_scenarios as L  # noqa: F401
    L._imports()


def settle(label, before, created, outcome, extra=None):
    left = tdirs() - before
    kids = children()
    log(ev="attempt", label=label, outcome=outcome, before=len(before), created=sorted(created),
        released=sorted(created - left), left=sorted(left), children=kids, **(extra or {}))
    expect(not left, f"{label}: orphaned TEMP dirs {sorted(left)}")
    expect(not kids, f"{label}: child processes alive {kids}")


def cancel_attempt(label, predicate, ctx=None):
    """One real preparation cancelled by ``predicate(t0, calls, new_dirs)``; completed results are released like the GUI does."""
    ine.clear_hud_data_store()
    before = tdirs()
    created, calls, t0 = set(), [0], time.monotonic()

    def cancelled():
        calls[0] += 1
        new = tdirs() - before
        created.update(new)
        return predicate(time.monotonic() - t0, calls[0], new)

    outcome = "?"
    try:
        data = ph.prepare_in_process(ctx or L.sync_ctx(0), cancelled=cancelled)
        outcome = "completed"                                     # built before the cancel point
        ine.clear_hud_data_store()                                # eviction: nothing consumes it
        for p in (data.get("export_provider"), data["provider"]):
            if p is not None:
                p.cleanup()
    except HUDNotReady as exc:
        outcome = "cancelled"
    settle(label, before, created, outcome)
    return outcome


def timed_cancels():
    """The P10.31 matrix, including the 2.0-2.2 s window several times."""
    for d in (0.4, 1.5, 1.8, 2.0, 2.2, 2.4, 2.6):
        cancel_attempt(f"t={d}", lambda el, n, new, d=d: el >= d)
    for rep in range(3):
        for d in (2.0, 2.1, 2.2):
            cancel_attempt(f"critical t={d} #{rep + 1}", lambda el, n, new, d=d: el >= d)
    print("SCENARIO OK", flush=True)


def phase_cancels():
    """Cancels pinned to the state of the generation directory instead of the clock."""
    # before the worker could create anything: cancel at the very first check inside the loop
    o = cancel_attempt("before_dir_created (first loop check)", lambda el, n, new: n >= 2)
    # immediately: even before the generation directory exists
    cancel_attempt("before_start (check 1)", lambda el, n, new: True)

    def seen(pattern):
        def pred(el, n, new):
            return any(list((Path(tempfile.gettempdir()) / d).glob(pattern)) for d in new)
        return pred
    cancel_attempt("provider_dir_created", lambda el, n, new: any(
        (Path(tempfile.gettempdir()) / d).is_dir() and any((Path(tempfile.gettempdir()) / d).iterdir()) for d in new))
    cancel_attempt("column_files_written (mmap source)", seen("**/columns/**/*.npy"))
    cancel_attempt("native_states_written (build done)", seen("**/nvidia_states.bin"))
    cancel_attempt("snapshot_pickle_written", seen("**/hud_frames.pickle"))
    print("SCENARIO OK", flush=True)


def cancel_then_reopen():
    """Cancel, then immediately prepare the next one while the old worker is being stopped."""
    ine.clear_hud_data_store()
    before = tdirs()
    t0 = time.monotonic()
    state = {"cancel": False}
    out = {}

    def first():
        try:
            ph.prepare_in_process(L.sync_ctx(0), cancelled=lambda: state["cancel"])
            out["a"] = "completed"
        except HUDNotReady:
            out["a"] = "cancelled"

    def second():
        data = ph.prepare_in_process(L.sync_ctx(1))
        out["b"] = data

    a = threading.Thread(target=first)
    a.start()
    end = time.monotonic() + 60
    while time.monotonic() < end:                            # the model process has created its provider dir
        gen = [Path(tempfile.gettempdir()) / d for d in tdirs() - before]
        if any(any(g.iterdir()) for g in gen if g.is_dir()):
            break
        time.sleep(0.01)
    state["cancel"] = True
    b = threading.Thread(target=second)
    b.start()                                                # re-open at once: waits for the old generation
    a.join(60)
    b.join(120)
    expect(not a.is_alive() and not b.is_alive(), "threads did not finish")
    data = out["b"]
    prov = data["export_provider"]
    for i in range(prov.frames):
        prov.frame(i)                                        # the NEW generation is intact and readable
    mine = tdirs() - before
    log(ev="reopen", a=out.get("a"), dirs_while_b_ready=sorted(mine))
    expect(out.get("a") == "cancelled", f"first generation was not cancelled: {out.get('a')}")
    expect(len(mine) == 1, f"expected only the new generation dir, got {sorted(mine)}")
    ine.clear_hud_data_store()
    for p in (data.get("export_provider"), data["provider"]):
        p.cleanup()
    settle("reopen", before, mine, "ok")
    print("SCENARIO OK", flush=True)


def consecutive():
    ine.clear_hud_data_store()
    before = tdirs()
    d0 = ph.prepare_in_process(L.sync_ctx(0))
    dir0 = d0["provider"]._temp_dir
    root0 = d0["provider"]._owner_root
    d1 = ph.prepare_in_process(L.sync_ctx(1))                # evicts generation 0 (nobody consumes it)
    expect(not dir0.exists() and not root0.exists(), "first generation survived its eviction")
    prov1 = d1["provider"]
    for i in range(prov1.frames):
        prov1.frame(i)
    root1 = prov1._owner_root
    expect(root1.is_dir() and prov1._temp_dir.is_dir(), "second generation was damaged by the first")
    ine.clear_hud_data_store()
    expect(not root1.exists(), "second generation not released")
    settle("consecutive", before, set(), "ok")
    print("SCENARIO OK", flush=True)


def child_exception():
    ine.clear_hud_data_store()
    before = tdirs()
    ctx = L.sync_ctx(0)
    ctx["total_frames"] = -5                                 # the model process fails
    try:
        ph.prepare_in_process(ctx)
        expect(False, "expected HUDNotReady")
    except HUDNotReady as exc:
        log(ev="child_exception", msg=str(exc)[:200])
    settle("child_exception", before, set(), "error")
    print("SCENARIO OK", flush=True)


def timeout_cancel():
    """A deadline expressed through the cancel hook (the same production path)."""
    for d in (0.3, 2.1):
        deadline = time.monotonic() + d
        ine.clear_hud_data_store()
        before = tdirs()
        try:
            ph.prepare_in_process(L.sync_ctx(0), cancelled=lambda: time.monotonic() > deadline)
            outcome = "completed"
            ine.clear_hud_data_store()
        except HUDNotReady:
            outcome = "timeout"
        settle(f"timeout {d}s", before, set(), outcome)
    print("SCENARIO OK", flush=True)


def gui_close_during_preparation():
    """MainWindow.closeEvent path: cleanup_temporary_resources() while a preparation is still running."""
    import importlib
    from types import SimpleNamespace
    mod = importlib.import_module("src.gui.qt.controller")
    fn = next(getattr(o, "cleanup_temporary_resources") for o in vars(mod).values()
              if isinstance(o, type) and hasattr(o, "cleanup_temporary_resources"))
    for delay in (0.5, 2.1):
        ine.clear_hud_data_store()
        before = tdirs()
        state = object()
        shell = SimpleNamespace(_hud_data_state=state, _prepared_hud_provider=None,
                                _prepared_hud_export_provider=None, _preview_previous_hud_provider=None)
        res = {}

        def work():
            try:
                ph.prepare_in_process(L.sync_ctx(0), cancelled=lambda: shell._hud_data_state is not state)
                res["o"] = "completed"
            except HUDNotReady:
                res["o"] = "cancelled"

        th = threading.Thread(target=work, daemon=True, name="ProjectHudDataPrepare")
        th.start()
        time.sleep(delay)
        t = time.monotonic()
        fn(shell)                                            # shutdown: cancel, wait for the worker, then release
        log(ev="gui_close", delay=delay, waited_s=round(time.monotonic() - t, 2), thread_alive=th.is_alive(),
            outcome=res.get("o"))
        expect(not th.is_alive(), "preparation thread still running after shutdown cleanup")
        settle(f"gui_close at {delay}s", before, set(), res.get("o"))
    print("SCENARIO OK", flush=True)


def cancel_during_active_export():
    """R1 protection: cancelling generation B must not touch the active export of generation A."""
    ine.clear_hud_data_store()
    before = tdirs()
    gui = L.make_gui()
    gui.adopt(ph.prepare_in_process(L.sync_ctx(0)))
    prov = gui._prepared_hud_export_provider
    d = prov._temp_dir
    exp = L.start_export(gui)
    for delay in (0.4, 2.0, 2.2):
        ctx = L.sync_ctx(5)
        t0 = time.monotonic()
        try:
            data = ph.prepare_in_process(ctx, cancelled=lambda: time.monotonic() - t0 >= delay)
            # finished first: it would evict A (deferred because of the export lease)
            gui.adopt(data)
            outcome = "completed"
        except HUDNotReady:
            outcome = "cancelled"
        log(ev="export_vs_cancel", delay=delay, outcome=outcome, export_error=repr(exp.error),
            export_dir_exists=d.is_dir())
        expect(exp.error is None, f"export failed: {exp.error!r}")
        expect(d.is_dir() and not prov.is_closed(), "active export's data was removed")
        if outcome == "completed":
            break
    exp.stop_evt.set()
    exp.join(30)
    expect(exp.error is None, f"export error {exp.error!r}")
    gui._prepared_hud_provider = gui._prepared_hud_export_provider = None
    ine.clear_hud_data_store()
    settle("cancel during active export", before, set(), "ok")
    print("SCENARIO OK", flush=True)


SCENARIOS = {f.__name__: f for f in (timed_cancels, phase_cancels, cancel_then_reopen, consecutive,
                                     child_exception, timeout_cancel, gui_close_during_preparation,
                                     cancel_during_active_export)}

if __name__ == "__main__":
    multiprocessing.freeze_support()
    _imports()
    SCENARIOS[sys.argv[1]]()
