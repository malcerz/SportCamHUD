"""Opt-in HUD preparation profiler (``SPORTCAMHUD_HUD_PROFILE=1``).

Diagnostic only. When the variable is not ``1`` every helper returns at once
(``start`` returns ``None``), so production behaviour and timing are unchanged.

``start``/``stop`` record nested spans (wall ``perf_counter_ns`` — QPC, shared
by processes on Windows — and the calling thread's CPU ``thread_time_ns``).
``draw`` aggregates per-indicator draw times (first draw kept separately), so
nothing is logged per frame.  Each process writes one JSON file into
``SPORTCAMHUD_HUD_PROFILE_OUT`` on ``flush()`` (also registered at exit).
"""
from __future__ import annotations

import atexit
import json
import os
import threading
import time

ENV_ENABLED = os.environ.get("SPORTCAMHUD_HUD_PROFILE", "").strip() == "1"
ENABLED = ENV_ENABLED

_lock = threading.Lock()
_local = threading.local()
_events: list[dict] = []
_draws: dict[str, dict] = {}
_ids = iter(range(1, 1 << 62))
_session_sink = None
_child_capture_enabled = False
_child_events: list[dict] = []


def is_enabled() -> bool:
    """Return True when either env-based HUD_PROFILE or a load-log sink is active."""
    return bool(ENABLED)


def set_session_sink(sink) -> None:
    """Attach or clear a project-load-log session sink (thread-safe).

    When neither ``SPORTCAMHUD_HUD_PROFILE=1`` nor a sink is active,
    ``ENABLED`` is ``False`` and ``start``/``mark``/``draw`` return immediately.
    """
    global _session_sink, ENABLED
    with _lock:
        _session_sink = sink
        ENABLED = bool(ENV_ENABLED or _session_sink is not None or _child_capture_enabled)


def enable_child_capture() -> None:
    """Enable lightweight in-memory span capture inside a spawned HUD worker."""
    global _child_capture_enabled, ENABLED
    with _lock:
        _child_capture_enabled = True
        _child_events.clear()
        ENABLED = True


def take_child_events() -> list[dict]:
    """Drain captured child spans and restore default disabled state if env is off."""
    global _child_capture_enabled, ENABLED
    with _lock:
        out = list(_child_events)
        _child_events.clear()
        _child_capture_enabled = False
        ENABLED = bool(ENV_ENABLED or _session_sink is not None)
        return out


def start(name: str, **meta):
    """Open a span; returns a token for ``stop`` (``None`` when disabled)."""
    if not ENABLED:
        return None
    stack = getattr(_local, "stack", None)
    if stack is None:
        stack = _local.stack = []
    token = {"id": next(_ids), "name": name, "parent": stack[-1]["id"] if stack else None,
             "pid": os.getpid(), "thread": threading.current_thread().name,
             "t0": time.perf_counter_ns(), "cpu0": time.thread_time_ns(), "meta": meta}
    stack.append(token)
    return token


def stop(token, **meta) -> None:
    if token is None:
        return
    t1 = time.perf_counter_ns()
    cpu1 = time.thread_time_ns()
    stack = getattr(_local, "stack", [])
    if stack and stack[-1] is token:
        stack.pop()
    elif token in stack:
        stack.remove(token)
    token["meta"].update(meta)
    event = {"id": token["id"], "name": token["name"], "parent": token["parent"], "pid": token["pid"],
             "thread": token["thread"], "t0_ns": token["t0"], "t1_ns": t1, "wall_ns": t1 - token["t0"],
             "cpu_ns": cpu1 - token["cpu0"], "meta": token["meta"]}
    with _lock:
        if ENV_ENABLED:
            _events.append(event)
        if _child_capture_enabled:
            _child_events.append(event)
        sink = _session_sink
    if sink is not None:
        try:
            sink.record_hud_profile_span(event)
        except Exception:
            pass


def mark(name: str, **meta) -> None:
    """Instant milestone (critical-path timeline)."""
    if not ENABLED:
        return
    event = {"id": next(_ids), "name": name, "parent": None, "pid": os.getpid(),
             "thread": threading.current_thread().name, "t0_ns": time.perf_counter_ns(),
             "wall_ns": 0, "cpu_ns": 0, "meta": meta, "mark": True}
    with _lock:
        if ENV_ENABLED:
            _events.append(event)
        if _child_capture_enabled:
            _child_events.append(event)
        sink = _session_sink
    if sink is not None:
        try:
            sink.record_hud_profile_mark(event)
        except Exception:
            pass


def draw(key: str, elapsed_ns: int, form: str = "") -> None:
    """Aggregate one indicator draw; the first draw is kept separately."""
    if not ENV_ENABLED:
        return
    with _lock:
        entry = _draws.get(key)
        if entry is None:
            _draws[key] = {"form": form, "first_ns": int(elapsed_ns), "first_t0_ns": time.perf_counter_ns(),
                           "count": 0, "sum_ns": 0, "max_ns": 0}
            return
        entry["count"] += 1
        entry["sum_ns"] += int(elapsed_ns)
        entry["max_ns"] = max(entry["max_ns"], int(elapsed_ns))


def flush() -> None:
    if not ENV_ENABLED:
        return
    out = os.environ.get("SPORTCAMHUD_HUD_PROFILE_OUT")
    if not out:
        return
    with _lock:
        data = {"pid": os.getpid(), "process_cpu_ns": time.process_time_ns(),
                "flush_t_ns": time.perf_counter_ns(), "events": list(_events), "draws": dict(_draws)}
    try:
        os.makedirs(out, exist_ok=True)
        path = os.path.join(out, f"hud_profile_{os.getpid()}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, default=str)
    except OSError:
        pass


if ENV_ENABLED:
    atexit.register(flush)
