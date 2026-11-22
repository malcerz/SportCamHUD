"""EOF sentinel vs. cancel / closed receiver (P0 follow-up of the queue.Full fix).

The blocking ``_put_frame(None)`` that replaced ``pipe_queue.put_nowait(None)`` must
deliver the sentinel behind a full queue on a normal EOF, and must never hang when
the export is cancelled or the receiver (pipe writer) is gone.

``_put_frame`` is a closure of the streaming loop, so its real source is extracted
from ``src/ffmpeg/streaming.py`` and run against the real ``_pipe_writer_thread``.
"""
from __future__ import annotations

import ast
import queue
import textwrap
import threading
import time
from pathlib import Path

import pytest

from src.ffmpeg import streaming

QUEUE_SIZE = 8
BOUND_S = 3.0


def _real_put_frame(ns: dict):
    src = Path(streaming.__file__).read_text(encoding="utf-8")
    node = next(n for n in ast.walk(ast.parse(src))
                if isinstance(n, ast.FunctionDef) and n.name == "_put_frame")
    code = textwrap.dedent(ast.get_source_segment(src, node))
    ns.update({"queue": queue, "time": time, "Any": object, "_generic_stage_timer": None})
    exec(compile(code, "streaming.py::_put_frame", "exec"), ns)
    return ns["_put_frame"]


class _Sink:
    def __init__(self, delay=0.0, gate=None, exc=None):
        self.delay, self.gate, self.exc, self.items = delay, gate, exc, []
        self.entered = threading.Event()

    def write(self, data):
        self.entered.set()
        if self.gate is not None:
            self.gate.wait()
        if self.exc is not None:
            raise self.exc
        if self.delay:
            time.sleep(self.delay)
        self.items.append(bytes(data))


def _setup(sink):
    q: queue.Queue = queue.Queue(maxsize=QUEUE_SIZE)
    done, failed, discard, cancel = (threading.Event() for _ in range(4))
    stats = {"first_frame_time": None, "last_frame_time": None, "frames_written": 0}
    writer = threading.Thread(target=streaming._pipe_writer_thread,
                              args=(q, sink, done, None, stats, None, failed, discard, None), daemon=True)
    ns = {"pipe_queue": q, "writer_failed": failed, "cancel_event": cancel, "writer_t": writer,
          "_note_cancel": lambda: 0.0, "shm_pool": None,
          "pipe_producer": streaming._PipeQueueProducer(q, writer, done, failed, discard, stats, cancel)}
    return q, done, failed, discard, cancel, writer, _real_put_frame(ns)


def _bounded(fn, *a):
    out = {}
    def call():
        try:
            out["r"] = fn(*a)
        except BaseException as exc:
            out["r"] = exc
    t = threading.Thread(target=call)
    t0 = time.perf_counter()
    t.start()
    t.join(BOUND_S)
    return t.is_alive(), out.get("r"), time.perf_counter() - t0


def test_eof_sentinel_waits_behind_full_queue_and_keeps_every_frame():
    # No-HUD producer is far faster than the consumer: the queue is full at EOF
    # (the exact queue.Full scenario of the 118/180 run).
    sink = _Sink(delay=0.01)
    q, done, failed, discard, cancel, writer, put = _setup(sink)
    writer.start()
    for i in range(40):
        assert put(bytes([i]))
    hung, ok, _ = _bounded(put, None)
    assert not hung and ok is True
    done.set()
    writer.join(BOUND_S)
    assert not writer.is_alive()
    assert sink.items == [bytes([i]) for i in range(40)]
    assert not failed.is_set()


def test_eof_sentinel_returns_on_cancel_with_blocked_receiver():
    gate = threading.Event()
    sink = _Sink(gate=gate)
    q, done, failed, discard, cancel, writer, put = _setup(sink)
    writer.start()
    q.put_nowait(b"x")
    assert sink.entered.wait(BOUND_S)
    while True:  # receiver stuck in write(): fill the queue completely
        try:
            q.put_nowait(b"x")
        except queue.Full:
            break
    threading.Timer(0.2, cancel.set).start()
    hung, ok, dt = _bounded(put, None)
    assert not hung and ok is False and dt < 1.5
    discard.set(); done.set(); gate.set()
    writer.join(BOUND_S)
    assert not writer.is_alive()


def test_eof_sentinel_returns_when_receiver_closed_pipe():
    sink = _Sink(exc=BrokenPipeError("receiver closed"))
    q, done, failed, discard, cancel, writer, put = _setup(sink)
    for _ in range(QUEUE_SIZE):
        q.put_nowait(b"x")
    writer.start()
    writer.join(BOUND_S)
    assert not writer.is_alive() and failed.is_set()
    while True:
        try:
            q.put_nowait(b"x")
        except queue.Full:
            break
    hung, ok, dt = _bounded(put, None)
    assert not hung and isinstance(ok, (BrokenPipeError, RuntimeError)) and dt < 1.0


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_eof_sentinel_returns_when_receiver_thread_died_unexpectedly():
    # A receiver that dies with a non-OSError never sets writer_failed.
    sink = _Sink(exc=ValueError("unexpected receiver failure"))
    q, done, failed, discard, cancel, writer, put = _setup(sink)
    for _ in range(QUEUE_SIZE):
        q.put_nowait(b"x")
    writer.start()
    writer.join(BOUND_S)
    assert not writer.is_alive()
    while True:
        try:
            q.put_nowait(b"x")
        except queue.Full:
            break
    hung, ok, dt = _bounded(put, None)
    assert not hung, "blocking EOF sentinel hangs forever when the receiver thread is dead"
    assert isinstance(ok, ValueError) and str(ok) == "unexpected receiver failure"
