"""P10.57D3: export queue race conditions between jobs.

Deterministic regression tests (barriers/events, no random sleeps) for:
- concurrent notify_render_done from 2–3 threads (worker + GUI _end_render + GUI _on_finished);
- a late callback after the next job has started;
- a callback of the previous attempt after Retry;
- a delayed GUI _end_render() (dispatch must wait for the GUI idle ack);
- a double completion of the post-export QP analysis;
- cancellation during the transition between jobs.
Every test asserts exactly one effective terminal transition and one dispatch per attempt.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

import src.gui.export_queue as eq
from src.gui.export_queue import ExportJob, ExportQueue


# ── helpers ────────────────────────────────────────────────────────────────

class TraceLog:
    """Captures log_queue_trace events (the canonical lifecycle log)."""

    def __init__(self):
        self.events: list[tuple[str, str, str]] = []
        self._lock = threading.Lock()

    def __call__(self, event, *, job_id="", output_path="", input_videos=None, extra=""):
        with self._lock:
            self.events.append((event, job_id, extra))

    def count(self, event, job_id=None):
        with self._lock:
            return sum(1 for e, j, _ in self.events if e == event and (job_id is None or j == job_id))


@pytest.fixture
def trace(monkeypatch):
    t = TraceLog()
    monkeypatch.setattr(eq, "log_queue_trace", t)
    return t


def make_job(tmp_path, name, **kw):
    out = tmp_path / f"out_{name}.mp4"
    return ExportJob(video_paths=[str(tmp_path / f"{name}.mp4")], layout={"indicators": {}},
                     options={"encoder": "cpu"}, output_path=str(out), **kw)


class Host:
    """Records dispatches like RenderTab._queue_render_callback (job + its attempt)."""

    def __init__(self):
        self.dispatched: list[tuple[str, int]] = []

    def __call__(self, job):
        self.dispatched.append((job.job_id, job.render_attempt))


def make_queue(tmp_path, host_release=True):
    q = ExportQueue(appdata_dir=tmp_path)
    host = Host()
    q.set_render_callback(host, host_release=host_release)
    q._paused = False
    return q, host


def finish_attempt(q, job, attempt, **kw):
    """Normal end of one attempt: worker done → worker exit → GUI idle ack."""
    q.notify_render_done(job.job_id, success=True, attempt=attempt, **kw)
    q.notify_worker_exited(job.job_id, attempt)
    q.notify_host_released(job.job_id, attempt)


# ── 1. concurrent notify_render_done ───────────────────────────────────────

@pytest.mark.parametrize("n_threads", [2, 3])
def test_concurrent_done_from_several_threads_has_one_transition(tmp_path, trace, n_threads):
    q, host = make_queue(tmp_path)
    j1, j2 = make_job(tmp_path, "a"), make_job(tmp_path, "b")
    q.add_job(j1)
    q.add_job(j2)
    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1)]
    q.notify_render_started(j1.job_id, 1)

    barrier = threading.Barrier(n_threads)
    kinds = [dict(average_fps=191.3, actual_encoder="av1_nvenc"),            # worker
             dict(elapsed_s=2.5, average_fps=190.0),                          # GUI _end_render
             dict(power=SimpleNamespace(avg_w=120.0, max_w=150.0, energy_wh=0.1,
                                        source="NVML", samples=10, partial=False))]  # GUI _on_finished

    def call(i):
        barrier.wait()
        q.notify_render_done(j1.job_id, success=True, attempt=1, **kinds[i])

    threads = [threading.Thread(target=call, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert trace.count("RENDER DONE", j1.job_id) == 1
    assert trace.count("QUEUE DUPLICATE DONE", j1.job_id) == n_threads - 1
    assert j1.render_status == "done"
    # The slot is still owned by j1 until the worker exited and the GUI acked.
    assert q.get_active_render_id() == j1.job_id
    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1)]
    q.notify_worker_exited(j1.job_id, 1)
    q.notify_host_released(j1.job_id, 1)
    q._try_start_render()
    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1), (j2.job_id, 1)]
    # statistics of every accepted callback of the attempt are kept
    assert j1.actual_encoder == "av1_nvenc"
    if n_threads == 3:
        assert j1.power_avg_w == 120.0 and j1.power_source == "NVML"


def test_toctou_window_second_caller_sees_terminal_state(tmp_path, trace, monkeypatch):
    """P10.57D2 §3.3: the 2nd caller entered between the gate and the status write."""
    q, host = make_queue(tmp_path, host_release=False)
    j1, j2, j3 = (make_job(tmp_path, n) for n in "xyz")
    for j in (j1, j2, j3):
        q.add_job(j)
    q._try_start_render()
    q.notify_render_started(j1.job_id, 1)

    in_post = threading.Event()
    release = threading.Event()
    orig_persist = q._persist
    first = {"done": False}

    def blocking_persist():
        if threading.current_thread().name == "worker" and not first["done"]:
            first["done"] = True
            in_post.set()          # the worker is past the atomic decision, before persist
            assert release.wait(5)
        orig_persist()

    monkeypatch.setattr(q, "_persist", blocking_persist)
    worker = threading.Thread(target=lambda: q.notify_render_done(j1.job_id, success=True, attempt=1),
                              name="worker")
    worker.start()
    assert in_post.wait(5)
    # GUI thread now runs its own completion while the worker is paused.
    q.notify_render_done(j1.job_id, success=True, attempt=1)
    release.set()
    worker.join(5)
    assert trace.count("RENDER DONE", j1.job_id) == 1
    q._try_start_render()
    q._try_start_render()
    # exactly one next job, j3 is not started on top of j2
    assert host.dispatched == [(j1.job_id, 1), (j2.job_id, 1)]
    assert j3.render_status == "queued"


def test_many_rounds_of_three_concurrent_callers(tmp_path, trace):
    q, host = make_queue(tmp_path)
    jobs = [make_job(tmp_path, f"r{i}") for i in range(60)]
    for j in jobs:
        q.add_job(j)
    for j in jobs:
        q._try_start_render()
        assert q.get_active_render_id() == j.job_id
        barrier = threading.Barrier(3)

        def call():
            barrier.wait()
            q.notify_render_done(j.job_id, success=True, attempt=1)

        ts = [threading.Thread(target=call) for _ in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(5)
        q._try_start_render()   # must not dispatch while the slot is held
        q.notify_worker_exited(j.job_id, 1)
        q.notify_host_released(j.job_id, 1)
    assert [d[0] for d in host.dispatched] == [j.job_id for j in jobs]
    assert all(trace.count("RENDER DONE", j.job_id) == 1 for j in jobs)
    assert all(j.render_status == "done" for j in jobs)


# ── 2. late callback after the next job started ────────────────────────────

def test_late_callbacks_never_touch_the_next_job(tmp_path, trace):
    q, host = make_queue(tmp_path)
    j1, j2 = make_job(tmp_path, "a"), make_job(tmp_path, "b")
    q.add_job(j1)
    q.add_job(j2)
    q._try_start_render()
    q.notify_render_started(j1.job_id, 1)
    finish_attempt(q, j1, 1)
    q._try_start_render()
    assert host.dispatched[-1] == (j2.job_id, 1)
    assert q.get_active_render_id() == j2.job_id

    # Late duplicates of j1 (with and without attempt), late progress/start/exit.
    q.notify_render_done(j1.job_id, success=True, attempt=1, average_fps=12.0)
    q.notify_render_done(j1.job_id, success=False, error_message="late")
    q.notify_render_progress(j1.job_id, 0.4, phase="render")
    q.notify_render_started(j1.job_id, 1)
    q.notify_worker_exited(j1.job_id, 1)
    q.notify_host_released(j1.job_id, 1)

    assert j1.render_status == "done" and j1.render_error == ""
    assert q.get_active_render_id() == j2.job_id
    assert j2.render_status == "preparing"
    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1), (j2.job_id, 1)]
    assert trace.count("RENDER DONE", j1.job_id) == 1


# ── 3. callback of the previous attempt after Retry ────────────────────────

def test_previous_attempt_callbacks_after_retry_are_ignored(tmp_path, trace):
    q, host = make_queue(tmp_path)
    j1 = make_job(tmp_path, "retry")
    q.add_job(j1)
    q._try_start_render()
    q.notify_render_started(j1.job_id, 1)
    q.notify_render_done(j1.job_id, success=False, error_message="encoder failed", attempt=1)
    q.notify_worker_exited(j1.job_id, 1)
    q.notify_host_released(j1.job_id, 1)
    assert j1.render_status == "error"

    assert q.requeue_job(j1.job_id)                      # Retry
    assert j1.render_status == "queued"
    # A late success of attempt 1 must not complete the requeued job.
    q.notify_render_done(j1.job_id, success=True, attempt=1, average_fps=99.0)
    q.notify_render_started(j1.job_id, 1)
    q.notify_render_progress(j1.job_id, 0.5, phase="render")
    assert j1.render_status == "queued" and j1.average_fps == 0.0

    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1), (j1.job_id, 2)]
    q.notify_render_started(j1.job_id, 2)
    # Attempt 1 callbacks during attempt 2.
    q.notify_render_done(j1.job_id, success=False, error_message="stale", attempt=1)
    q.notify_worker_exited(j1.job_id, 1)
    assert j1.render_status == "running"
    assert q.get_active_render_id() == j1.job_id
    finish_attempt(q, j1, 2, average_fps=50.0)
    assert j1.render_status == "done" and j1.average_fps == 50.0
    assert q.get_active_render_id() is None
    assert trace.count("RENDER DONE", j1.job_id) == 2   # one per attempt
    assert trace.count("QUEUE STALE CALLBACK", j1.job_id) == 3   # done, start, done of attempt 1


# ── 4. delayed GUI _end_render() ───────────────────────────────────────────

class FakeGui:
    """Minimal model of RenderTab: rejects a start while _rendering (the old 'busy')."""

    def __init__(self, q):
        self.q = q
        self._rendering = False
        self._cancelling = False
        self._in_end_render = False
        self._queue_wait = None
        self._active_queue_job_id = None
        self._export_queue = q
        self.rejected: list[str] = []
        self.started: list[tuple[str, int]] = []

    def start(self, job, attempt):
        if self._rendering:
            self.rejected.append(job.job_id)
            return False
        self._rendering = True
        self._active_queue_job_id = job.job_id
        self.started.append((job.job_id, attempt))
        return True


def test_dispatch_waits_for_delayed_end_render(tmp_path, trace):
    from src.gui.qt.tabs.render_tab import RenderTab

    q, host = make_queue(tmp_path)
    gui = FakeGui(q)
    j1, j2 = make_job(tmp_path, "a"), make_job(tmp_path, "b")
    q.add_job(j1)
    q.add_job(j2)
    q._try_start_render()
    assert gui.start(j1, 1)
    q.notify_render_started(j1.job_id, 1)

    # The worker finishes and exits BEFORE the GUI processes its terminal signal.
    q.notify_render_done(j1.job_id, success=True, attempt=1)
    q.notify_worker_exited(j1.job_id, 1)
    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1)], "next job dispatched before the GUI was idle"
    # A settle attempt while the GUI still renders j1 does not release the slot.
    RenderTab._queue_host_settle(gui)
    assert q.get_active_render_id() == j1.job_id

    # Delayed _end_render: dispatch must not happen while its body runs.
    seen_during_body = []

    def end_render_body():
        gui._rendering = False
        gui._active_queue_job_id = None
        q.notify_render_done(j1.job_id, success=True, attempt=1, elapsed_s=2.0)
        RenderTab._queue_host_settle(gui)      # direct Qt signal path inside _end_render
        q._try_start_render()
        seen_during_body.append(list(host.dispatched))

    gui._end_render_body = end_render_body
    gui._queue_host_settle = lambda: RenderTab._queue_host_settle(gui)
    RenderTab._end_render(gui)
    assert seen_during_body == [[(j1.job_id, 1)]]
    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1), (j2.job_id, 1)]
    assert gui.start(j2, 1) and gui.rejected == []


def test_host_ack_before_worker_exit_still_waits_for_worker(tmp_path, trace):
    q, host = make_queue(tmp_path)
    j1, j2 = make_job(tmp_path, "a"), make_job(tmp_path, "b")
    q.add_job(j1)
    q.add_job(j2)
    q._try_start_render()
    q.notify_render_started(j1.job_id, 1)
    q.notify_render_done(j1.job_id, success=True, attempt=1)
    assert q.notify_host_released(j1.job_id, 1) is False
    q._try_start_render()
    assert len(host.dispatched) == 1
    assert q.notify_worker_exited(j1.job_id, 1) is True
    q._try_start_render()
    assert host.dispatched[-1] == (j2.job_id, 1)


def test_host_ack_is_refused_before_the_terminal_state(tmp_path, trace):
    q, host = make_queue(tmp_path)
    j1 = make_job(tmp_path, "a")
    q.add_job(j1)
    q._try_start_render()
    assert q.notify_host_released(j1.job_id, 1) is False
    assert q.get_active_render_id() == j1.job_id


def test_full_threaded_sequence_without_busy(tmp_path, trace):
    """Scheduler thread + GUI event thread + worker threads; GUI is gated after each worker."""
    import queue as stdq

    q = ExportQueue(appdata_dir=tmp_path)
    gui_events: stdq.Queue = stdq.Queue()
    gui = FakeGui(q)
    jobs = [make_job(tmp_path, f"t{i}") for i in range(4)]
    worker_exited = {j.job_id: threading.Event() for j in jobs}
    gate = threading.Event()
    synced = threading.Event()

    def worker(job, attempt):
        q.notify_render_started(job.job_id, attempt)
        gui_events.put(("end", job, attempt))                  # sig_render_state(completed)
        q.notify_render_done(job.job_id, success=True, attempt=attempt, average_fps=60.0)
        gui_events.put(("finished", job, attempt))             # sig_render_finished
        q.notify_worker_exited(job.job_id, attempt)
        worker_exited[job.job_id].set()

    def gui_loop():
        while True:
            ev = gui_events.get()
            if ev is None:
                return
            kind, job, attempt = ev
            if kind == "dispatch":
                if q.is_current_attempt(job.job_id, attempt) and gui.start(job, attempt):
                    threading.Thread(target=worker, args=(job, attempt)).start()
            elif kind == "end":
                assert gate.wait(5)                            # GUI busy: _end_render is late
                gate.clear()
                gui._rendering = False
                gui._active_queue_job_id = None
                q.notify_render_done(job.job_id, success=True, attempt=attempt, elapsed_s=1.0)
                q.notify_host_released(job.job_id, attempt)
            elif kind == "finished":
                q.notify_render_done(job.job_id, success=True, attempt=attempt)
            elif kind == "sync":
                synced.set()

    q.set_render_callback(lambda job: gui_events.put(("dispatch", job, job.render_attempt)), host_release=True)
    for j in jobs:
        q.add_job(j)
    t_gui = threading.Thread(target=gui_loop)
    t_gui.start()
    q.start()
    try:
        for j in jobs:
            assert worker_exited[j.job_id].wait(10)
            # Worker done + exited, GUI not yet idle: nothing else may have been started.
            assert [s[0] for s in gui.started][-1] == j.job_id
            assert q.get_active_render_id() == j.job_id
            gate.set()
        gui_events.put(("sync", None, None))   # FIFO: every earlier GUI event is processed
        assert synced.wait(10)
        assert all(j.render_status == "done" for j in jobs)
        assert q.get_active_render_id() is None
    finally:
        q.stop()
        gui_events.put(None)
        t_gui.join(5)
    assert gui.rejected == []
    assert gui.started == [(j.job_id, 1) for j in jobs]
    assert all(trace.count("RENDER DONE", j.job_id) == 1 for j in jobs)


# ── 5. double completion of the QP analysis ────────────────────────────────

def test_double_qp_completion_is_applied_once(tmp_path, trace, monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def fake_analysis(path, *, job_id, cancel_event, progress_cb, report_dir, total_frames_cb):
        started.set()
        assert release.wait(5)
        return {"status": "done", "avg": 24.0, "frames": 60}

    monkeypatch.setattr("src.qp_post_export.run_post_export_qp_analysis", fake_analysis)
    monkeypatch.setattr("src.export_log.log_post_export_qp", lambda *a, **k: None)
    q, host = make_queue(tmp_path)
    j1 = make_job(tmp_path, "qp", qp_analysis_enabled=True)
    j2 = make_job(tmp_path, "next")
    q.add_job(j1)
    q.add_job(j2)
    q._try_start_render()
    q.notify_render_started(j1.job_id, 1)
    q.notify_render_done(j1.job_id, success=True, attempt=1)
    q.notify_worker_exited(j1.job_id, 1)
    q.notify_host_released(j1.job_id, 1)
    assert started.wait(5)
    assert j1.render_status == "qp_analysis"
    token = q._qp_active[1]
    q._try_start_render()
    assert len(host.dispatched) == 1, "next export started during the QP analysis"

    # Two completions of the same QP run race (barrier), plus the real worker later.
    barrier = threading.Barrier(2)
    results = []

    def complete():
        barrier.wait()
        results.append(q._finish_qp_analysis(j1, token, {"status": "done", "avg": 24.0, "frames": 60}))

    ts = [threading.Thread(target=complete) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(5)
    release.set()
    assert q.wait_qp_idle(5)
    assert sorted(results) == [False, True]
    assert trace.count("QP ANALYSIS DONE", j1.job_id) == 1
    assert j1.render_status == "done" and j1.qp_analysis_status == "done"
    q._try_start_render()
    q._try_start_render()
    assert host.dispatched == [(j1.job_id, 1), (j2.job_id, 1)]
    # a stale token of an earlier run is ignored as well
    assert q._finish_qp_analysis(j1, token - 1, {"status": "error"}) is False
    assert j1.qp_analysis_status == "done"


# ── 6. cancel during the transition between jobs ──────────────────────────

def test_cancel_during_transition_keeps_finished_job_and_holds_next(tmp_path, trace):
    q, host = make_queue(tmp_path)
    j1, j2 = make_job(tmp_path, "a"), make_job(tmp_path, "b")
    q.add_job(j1)
    q.add_job(j2)
    q._try_start_render()
    q.notify_render_started(j1.job_id, 1)
    q.notify_render_done(j1.job_id, success=True, attempt=1)       # worker done, GUI not idle yet
    assert q.cancel_active_render("STOP") is True                  # STOP arrives in the gap
    assert j1.render_status == "done"                              # never rewritten to cancelled
    q.notify_worker_exited(j1.job_id, 1)
    q.notify_host_released(j1.job_id, 1)
    assert q.get_active_render_id() is None
    assert q.is_paused                      # STOP paused the queue: the scheduler picks nothing
    assert j2.render_status == "queued" and host.dispatched == [(j1.job_id, 1)]
    assert trace.count("RENDER DONE", j1.job_id) == 1


def test_stop_between_pick_and_gui_dispatch_never_starts_the_job(tmp_path, trace):
    from src.gui.qt.tabs.render_tab import RenderTab

    q, host = make_queue(tmp_path)
    j1 = make_job(tmp_path, "a")
    q.add_job(j1)
    q._try_start_render()
    pending = q.active_attempt()
    assert pending == (j1.job_id, 1)
    # GUI STOP before the dispatch signal is processed.
    q.pause()
    q.notify_render_done(j1.job_id, success=False, cancelled=True, error_message="Anulowano (STOP)", attempt=1)
    settled = []
    rt = SimpleNamespace(_export_queue=q, _queue_host_settle=lambda: settled.append(
        q.notify_host_released(*q.slot_awaiting_host())))
    RenderTab._dispatch_queue_job_render(rt, (j1, 1))              # stale dispatch: dropped
    assert settled == [True]
    assert j1.render_status == "cancelled"
    assert q.get_active_render_id() is None
    assert trace.count("QUEUE STALE DISPATCH", j1.job_id) == 1


def test_remove_and_requeue_refused_until_slot_released(tmp_path, trace):
    q, host = make_queue(tmp_path)
    j1 = make_job(tmp_path, "a")
    q.add_job(j1)
    q._try_start_render()
    q.notify_render_started(j1.job_id, 1)
    q.notify_render_done(j1.job_id, success=False, error_message="boom", attempt=1)
    assert q.remove_job(j1.job_id) is False
    assert q.requeue_jobs([j1.job_id]) == []
    q.notify_worker_exited(j1.job_id, 1)
    q.notify_host_released(j1.job_id, 1)
    assert q.requeue_jobs([j1.job_id]) == [j1.job_id]


def test_callback_exception_releases_slot_once(tmp_path, trace):
    q = ExportQueue(appdata_dir=tmp_path)

    def broken(job):
        raise RuntimeError("dispatch failed")

    q.set_render_callback(broken, host_release=True)
    j1 = make_job(tmp_path, "a")
    q.add_job(j1)
    q._try_start_render()
    assert j1.render_status == "error" and "dispatch failed" in j1.render_error
    assert q.get_active_render_id() is None
    assert trace.count("RENDER DONE", j1.job_id) == 1


def test_provisional_watchdog_error_is_revived_by_worker_start(tmp_path, trace):
    q, host = make_queue(tmp_path)
    j1 = make_job(tmp_path, "slow")
    q.add_job(j1)
    q._try_start_render()
    q._on_start_watchdog(j1, 11.0)
    assert j1.render_status == "error" and j1.render_error == eq.WATCHDOG_START_ERROR
    assert q.get_active_render_id() == j1.job_id           # GUI still owns the attempt
    q.notify_render_started(j1.job_id, 1)
    assert j1.render_status == "running" and j1.render_error == ""
    finish_attempt(q, j1, 1)
    assert j1.render_status == "done"
    assert q.get_active_render_id() is None
