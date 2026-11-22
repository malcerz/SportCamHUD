"""Subprocess scenarios for P10.32 (HUD provider lifetime, R1 of P10.31).

Run as ``python tests/hud_lifetime_scenarios.py <name>`` by test_hud_provider_lifetime_r1.py.
Why a subprocess: reading a closed NumPy memmap is an access violation (0xC0000005), which would
kill pytest itself. A failing scenario is therefore a non-zero exit code of the child.

Every scenario goes through the production objects: ``prepare_in_process`` (child model process,
mmap-backed provider as in the GUI), the real ``clear_hud_data_store`` and the real
``RenderMixin._render_pipeline`` lease wrapper (the only code that registers the export as consumer).
"""
from __future__ import annotations

import os
import random
import sys
import tempfile
import threading
import time
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# the test module of the lifecycle tests imports pytest: reuse the parent's search path (appended last)
sys.path.extend(p for p in os.environ.get("HUD_SCENARIO_PATH", "").split(os.pathsep) if p and p not in sys.path)


def _imports():
    global ine, prepare_in_process, HUDNotReady, HUDProviderClosed, prepare_export_view, np
    global _hud_test_ctx, RenderMixin
    import numpy as np  # noqa: F401
    from src.ffmpeg import intel_native_exporter as ine  # noqa: F401
    from src.prepared_hud_process import prepare_in_process  # noqa: F401
    from src.prepared_hud_frames import (HUDNotReady, HUDProviderClosed,  # noqa: F401
                                         prepare_export_view)
    from tests.test_temp_dir_lifecycle import _hud_test_ctx  # noqa: F401
    from src.gui.qt._mixins.render_mixin import RenderMixin  # noqa: F401


def prepared_dirs():
    return set(Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*"))


def sync_ctx(seconds: int):
    """The model of another FIT sync offset: other telemetry grid -> other fingerprint."""
    ctx = _hud_test_ctx()
    ctx["start_dt_utc"] = ctx["start_dt_utc"] + timedelta(seconds=seconds)
    return ctx


def is_mmap_backed(provider) -> bool:
    cols = getattr(provider.cache, "columns", None) or {}
    return any(getattr(a, "_mmap", None) is not None for a in cols.values())


def make_gui():
    class _Gui(RenderMixin):
        def __init__(self):
            self._prepared_hud_provider = None
            self._prepared_hud_export_provider = None

        def _render_pipeline_body(self, options):
            provider = self._lease_job_hud_provider(options)
            return options["body"](provider)

        def adopt(self, data):
            self._prepared_hud_provider = data["provider"]
            self._prepared_hud_export_provider = data.get("export_provider", data["provider"])

        def edit_sync(self, ctx):
            """What a sync nudge does in the GUI: drop the model, rebuild, evict the old one."""
            old_export = self._prepared_hud_export_provider
            old_base = self._prepared_hud_provider
            self._prepared_hud_provider = None
            self._prepared_hud_export_provider = None
            if old_export is not None and old_export is not old_base:
                old_export.cleanup()                       # controller._clear_caches
            data = prepare_in_process(ctx)                 # real child process + clear_hud_data_store()
            self.adopt(data)
            return data

    return _Gui()


class ExportThread(threading.Thread):
    """An export through the real lease wrapper that keeps reading memmap data until told to stop."""

    def __init__(self, gui, mode="loop", fail=None):
        super().__init__(name="FakeExport", daemon=True)
        self.gui, self.mode, self.fail = gui, mode, fail
        self.started, self.stop_evt = threading.Event(), threading.Event()
        self.reads, self.error, self.result, self.provider = 0, None, None, None

    def body(self, provider):
        self.provider = provider
        while not self.stop_evt.is_set():
            for i in range(provider.frames):
                provider.frame(i)                           # streaming._submit_audited -> lookup
                self.reads += 1
                if self.reads == 5:
                    self.started.set()
                if self.fail is not None and self.reads == self.fail:
                    raise RuntimeError("simulated exporter failure")
                if self.stop_evt.is_set():
                    break
        return {"reads": self.reads}

    def run(self):
        try:
            self.result = self.gui._render_pipeline({"body": self.body})
        except BaseException as exc:  # noqa: BLE001
            self.error = exc
            self.started.set()


def start_export(gui, **kw):
    t = ExportThread(gui, **kw)
    t.start()
    assert t.started.wait(30), "export did not start reading"
    return t


def churn_store(stop_evt):
    while not stop_evt.is_set():
        ine.clear_hud_data_store()
        time.sleep(0.001)


def expect(cond, msg):
    if not cond:
        print("SCENARIO FAIL:", msg, flush=True)
        sys.exit(3)


# ------------------------------------------------------------------ scenarios

def sync_change_during_export():
    """R1: +1 s sync (several times) + parallel clear_hud_data_store while the exporter reads memmaps."""
    ine.clear_hud_data_store()
    before = prepared_dirs()
    gui = make_gui()
    data0 = prepare_in_process(sync_ctx(0))
    gui.adopt(data0)
    prov0 = gui._prepared_hud_export_provider
    expect(is_mmap_backed(prov0), "production provider is not mmap-backed")
    dir0 = prov0._temp_dir
    exp = start_export(gui)
    expect(prov0.is_consumed(), "the export did not register as a consumer")

    churn_stop = threading.Event()
    churners = [threading.Thread(target=churn_store, args=(churn_stop,), daemon=True) for _ in range(2)]
    for c in churners:
        c.start()
    last = None
    for step in (1, 2, 3):                                  # several sync changes while rendering
        last = gui.edit_sync(sync_ctx(step))
        reads = exp.reads
        time.sleep(0.15)
        expect(exp.error is None, f"exporter failed after sync step {step}: {exp.error!r}")
        expect(exp.reads > reads, "exporter stopped reading after a sync change")
        expect(dir0.is_dir(), "TEMP of the active export was removed by a sync change")
        if step == 2:                                       # the last edit runs without extra eviction noise
            churn_stop.set()
            for c in churners:
                c.join()
    # clear_hud_data_store() ran concurrently: the active export's data must still be readable.
    expect(prov0.cache is not None and not prov0.is_closed(), "active provider was closed")
    exp.stop_evt.set()
    exp.join(30)
    expect(exp.error is None and exp.result and exp.result["reads"] > 0, f"export result {exp.result} {exp.error!r}")
    expect(not prov0.is_consumed(), "lease not released after the export")
    expect(not dir0.exists(), "old TEMP dir was not removed after the last consumer released it")
    expect(prov0.is_closed(), "evicted provider was not closed after release")

    # the newest sync is available for the next export, and re-exports fine
    again = ine.prepared_intel_hud_data(sync_ctx(3))
    expect(again is not None and again["provider"] is last["provider"], "new sync not available to the next export")
    exp2 = start_export(gui)
    time.sleep(0.1)
    expect(exp2.error is None, f"re-export failed: {exp2.error!r}")
    exp2.stop_evt.set()
    exp2.join(30)
    expect(exp2.error is None, f"re-export failed: {exp2.error!r}")
    gui._prepared_hud_provider = gui._prepared_hud_export_provider = None
    ine.clear_hud_data_store()
    expect(prepared_dirs() == before, f"orphaned TEMP dirs: {prepared_dirs() - before}")
    print("SCENARIO OK", flush=True)


def stop_and_error_during_read():
    """STOP / exporter error in the middle of reading HUD: leases are always released."""
    ine.clear_hud_data_store()
    before = prepared_dirs()
    gui = make_gui()
    gui.adopt(prepare_in_process(sync_ctx(0)))
    prov = gui._prepared_hud_export_provider
    # STOP while reading, with the model being replaced at the same time
    exp = start_export(gui)
    gui.edit_sync(sync_ctx(1))
    exp.stop_evt.set()
    exp.join(30)
    expect(exp.error is None, f"STOP path raised {exp.error!r}")
    expect(not prov.is_consumed(), "lease leaked after STOP")
    expect(prov.is_closed(), "evicted provider not freed after STOP")
    # exporter exception in the middle of reading
    prov1 = gui._prepared_hud_export_provider
    exp = start_export(gui, fail=40)
    exp.join(30)
    expect(isinstance(exp.error, RuntimeError), f"expected the simulated failure, got {exp.error!r}")
    expect(not prov1.is_consumed(), "lease leaked after an exporter error")
    expect(not prov1.is_closed(), "current provider must survive a failed export")
    gui._prepared_hud_provider = gui._prepared_hud_export_provider = None
    ine.clear_hud_data_store()
    expect(prepared_dirs() == before, f"orphaned TEMP dirs: {prepared_dirs() - before}")
    print("SCENARIO OK", flush=True)


def shared_by_export_and_preview():
    """Export and preview share one provider: the TEMP dir goes away only after the last consumer."""
    ine.clear_hud_data_store()
    before = prepared_dirs()
    gui = make_gui()
    gui.adopt(prepare_in_process(sync_ctx(0)))
    prov = gui._prepared_hud_provider
    d = prov._temp_dir
    exp = start_export(gui)
    preview = prov.lease("preview")
    preview.__enter__()
    gui.edit_sync(sync_ctx(1))                               # evicts it from the store, drops the GUI refs
    ine.clear_hud_data_store()
    expect(d.is_dir() and not prov.is_closed(), "shared provider was closed under two consumers")
    prov.at_time(0.5)                                         # the preview can still read
    exp.stop_evt.set()
    exp.join(30)
    expect(exp.error is None, f"export error {exp.error!r}")
    expect(d.is_dir(), "TEMP removed while the preview still held the provider")
    prov.at_time(0.5)
    preview.__exit__(None, None, None)
    expect(not d.exists() and prov.is_closed(), "TEMP not removed after the LAST consumer")
    try:
        with prov.lease("preview"):
            expect(False, "lease on a closed provider must fail")
    except HUDProviderClosed:
        pass
    gui._prepared_hud_provider = gui._prepared_hud_export_provider = None
    ine.clear_hud_data_store()
    expect(prepared_dirs() == before, f"orphaned TEMP dirs: {prepared_dirs() - before}")
    print("SCENARIO OK", flush=True)


def export_view_keeps_base():
    """A cut view maps the base columns: evicting the base only defers its cleanup."""
    from src.multifile import VideoClip, VideoTimeline
    ine.clear_hud_data_store()
    before = prepared_dirs()
    data = ine.prepare_intel_hud_data(sync_ctx(0))
    base = data["provider"]
    base.cache = base.columnar_cache()                       # mmap-backed, like the child's result
    base.timeline = VideoTimeline([VideoClip(path=Path("t.mp4"), duration_s=2.0, fps=30.0, frame_count=60)])
    view = prepare_export_view(base, [(0.5, 1.0)])
    base_dir = base._temp_dir
    ine.clear_hud_data_store()                               # evicts base (and its entry)
    expect(base_dir.is_dir() and not base.is_closed(), "base closed under a live export view")
    for i in range(view.frames):
        view.frame(i)
    expect(view.cleanup() is True, "view cleanup failed")
    expect(not base_dir.exists() and base.is_closed(), "base not cleaned after its last view")
    expect(prepared_dirs() == before, f"orphaned TEMP dirs: {prepared_dirs() - before}")
    print("SCENARIO OK", flush=True)


def gui_close():
    """GUI shutdown: consumers stop first, then the model is released; an unfinished consumer only defers."""
    import importlib
    controller_mod = importlib.import_module("src.gui.qt.controller")
    cleanup_temporary_resources = None
    for name in dir(controller_mod):
        obj = getattr(controller_mod, name)
        if isinstance(obj, type) and hasattr(obj, "cleanup_temporary_resources"):
            cleanup_temporary_resources = obj.cleanup_temporary_resources
            break
    expect(cleanup_temporary_resources is not None, "no controller with cleanup_temporary_resources")
    from types import SimpleNamespace
    ine.clear_hud_data_store()
    before = prepared_dirs()
    for consumer_stops_first in (True, False):
        gui = make_gui()
        data = prepare_in_process(sync_ctx(0))
        gui.adopt(data)
        prov = gui._prepared_hud_provider
        d = prov._temp_dir
        exp = start_export(gui)
        shell = SimpleNamespace(_prepared_hud_provider=gui._prepared_hud_provider,
                                _prepared_hud_export_provider=gui._prepared_hud_export_provider,
                                _preview_previous_hud_provider=None)
        if consumer_stops_first:                              # MainWindow.closeEvent: cancel_render_and_wait()
            exp.stop_evt.set()
            exp.join(30)
            expect(not prov.is_consumed(), "export still registered after it stopped")
            cleanup_temporary_resources(shell)
            expect(not d.exists(), "TEMP survived a clean shutdown")
        else:                                                 # a consumer that has not stopped yet
            cleanup_temporary_resources(shell)
            expect(d.is_dir() and not prov.is_closed(), "shutdown closed data of a live consumer (no force!)")
            exp.stop_evt.set()
            exp.join(30)
            expect(exp.error is None, f"export error {exp.error!r}")
            expect(not d.exists(), "TEMP orphaned after the late consumer finished")
        ine.clear_hud_data_store()
    expect(prepared_dirs() == before, f"orphaned TEMP dirs: {prepared_dirs() - before}")
    print("SCENARIO OK", flush=True)


def retain_cleanup_race():
    """retain / read / release vs cleanup from another thread: never a read on closed data."""
    rnd = random.Random(1032)
    ine.clear_hud_data_store()
    before = prepared_dirs()
    got = missed = 0
    for it in range(40):
        ine.clear_hud_data_store()
        prov = ine.prepare_intel_hud_data(sync_ctx(it))["provider"]
        prov.cache = prov.columnar_cache()                   # mmap-backed
        d = prov._temp_dir
        delay = rnd.random() * 0.004
        outcome = {}

        def consumer():
            try:
                with prov.lease("consumer"):
                    n = 0
                    for _ in range(20):
                        for i in range(prov.frames):
                            prov.frame(i)
                            n += 1
                    outcome["reads"] = n
            except HUDProviderClosed:
                outcome["closed"] = True

        def evictor():
            time.sleep(delay)
            prov.cleanup()                                   # non-force, as clear_hud_data_store does

        a, b = threading.Thread(target=consumer), threading.Thread(target=evictor)
        a.start(); b.start(); a.join(); b.join()
        expect(("reads" in outcome) != ("closed" in outcome), f"inconsistent outcome {outcome}")
        got += "reads" in outcome
        missed += "closed" in outcome
        expect(prov.is_closed() and not d.exists() and not prov.is_consumed(), "provider/TEMP not released")
    ine.clear_hud_data_store()
    expect(prepared_dirs() == before, f"orphaned TEMP dirs: {prepared_dirs() - before}")
    print(f"SCENARIO OK leased={got} refused={missed}", flush=True)


SCENARIOS = {
    "sync_change_during_export": sync_change_during_export,
    "stop_and_error_during_read": stop_and_error_during_read,
    "shared_by_export_and_preview": shared_by_export_and_preview,
    "export_view_keeps_base": export_view_keeps_base,
    "gui_close": gui_close,
    "retain_cleanup_race": retain_cleanup_race,
}

if __name__ == "__main__":
    _imports()
    SCENARIOS[sys.argv[1]]()
