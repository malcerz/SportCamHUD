"""Opt-in HUD worker profiling (Generic P2.D). Inert unless TELEM_GENERIC_HUD_PROFILE is set.

TELEM_GENERIC_HUD_PROFILE=<path prefix>  each worker appends rows to <prefix>.<pid>.jsonl:
  {"i": frame, "t": render_ms, "k": {widget breakdown, ms}}              every frame
  {"m": {...}}  worker memory (working set / private bytes), every 30 frames
  {"c": {...}}  sizes of module-level containers / lru_caches in ``src.*`` + WORKER_CACHE, every 150 frames
  {"tm": [...]} tracemalloc growth vs. frame 60 (only with TELEM_GENERIC_HUD_PROFILE_TRACEMALLOC=1)
Rows are buffered and flushed every 50 frames (no per-call logging).
"""
from __future__ import annotations

import ctypes
import gc
import json
import os
import sys
import time
from ctypes import wintypes

from src.sc_h_env import sc_h_env

_PREFIX = (sc_h_env("GENERIC_HUD_PROFILE", "") or "").strip()
_TRACEMALLOC = sc_h_env("GENERIC_HUD_PROFILE_TRACEMALLOC") == "1"
_rows: list[str] = []
_n = 0
_path: str | None = None
_tm_base = None


def enabled() -> bool:
    return bool(_PREFIX)


# TELEM_GENERIC_HUD_PROFILE_CPROFILE="300-360,800-860": one cProfile per range, accumulated over the frames of
# that range a worker renders; the top functions (cumulative and own time) are written when the range ends.
def _parse_ranges(text: str):
    out = []
    for part in text.split(","):
        lo, _, hi = part.strip().partition("-")
        if lo.isdigit():
            out.append((int(lo), int(hi) if hi.isdigit() else int(lo)))
    return out


_CPROF_RANGES = _parse_ranges(sc_h_env("GENERIC_HUD_PROFILE_CPROFILE", "") or "")
_cprof: dict = {}


def cprofile_begin(index: int) -> None:
    for lo, hi in _CPROF_RANGES:
        if lo <= index <= hi:
            import cProfile
            pr = _cprof.get((lo, hi))
            if pr is None:
                pr = _cprof[(lo, hi)] = [cProfile.Profile(), 0]
            pr[0].enable()
            pr[1] += 1
            return


def cprofile_end(index: int) -> None:
    for (lo, hi), pr in list(_cprof.items()):
        if lo <= index <= hi:
            pr[0].disable()
            if index >= hi - 3:       # frames of one worker are interleaved: dump near the end of the range
                _cprof_dump(lo, hi, pr)
                del _cprof[(lo, hi)]
            return


def _cprof_dump(lo: int, hi: int, pr) -> None:
    import io
    import pstats
    os.makedirs(os.path.dirname(os.path.abspath(_PREFIX)), exist_ok=True)
    for sort in ("cumulative", "tottime"):
        buf = io.StringIO()
        buf.write(f"frames {lo}-{hi}, {pr[1]} frames profiled in this worker\n")
        pstats.Stats(pr[0], stream=buf).sort_stats(sort).print_stats(40)
        with open(f"{_PREFIX}.{os.getpid()}.cprofile_{lo}-{hi}_{sort}.txt", "w", encoding="utf-8") as f:
            f.write(buf.getvalue())


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t), ("PrivateUsage", ctypes.c_size_t)]


def _memory() -> dict:
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(pmc)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return {"ws_mb": round(pmc.WorkingSetSize / 1048576, 1), "private_mb": round(pmc.PrivateUsage / 1048576, 1),
            "faults": pmc.PageFaultCount, "gc": list(gc.get_count()), "gc_objs": len(gc.get_objects())}


def _cache_sizes() -> dict:
    """Largest module-level containers and lru_caches under ``src`` (finds unbounded caches without guessing names)."""
    out = {}
    for name, mod in list(sys.modules.items()):
        if not name.startswith("src") or mod is None:
            continue
        for attr, val in list(getattr(mod, "__dict__", {}).items()):
            try:
                if hasattr(val, "cache_info") and hasattr(val, "cache_clear"):
                    size = val.cache_info().currsize
                elif isinstance(val, (dict, list, set, tuple)) or type(val).__name__ in ("OrderedDict", "deque", "defaultdict"):
                    size = len(val)
                else:
                    continue
            except Exception:
                continue
            if size >= 20:
                out[f"{name}.{attr}"] = size
    try:
        from src.ffmpeg.worker_cache import WORKER_CACHE
        for k, v in WORKER_CACHE.items():
            if isinstance(v, (dict, list, set)) and len(v) >= 20:
                out[f"WORKER_CACHE.{k}"] = len(v)
    except Exception:
        pass
    return dict(sorted(out.items(), key=lambda kv: -kv[1])[:25])


_notes: dict = {}


def note(name: str, full_px: int, content_px: int) -> None:
    """Aggregate (calls, full pixels, content pixels) per name; emitted as {"x": ...} every 150 frames."""
    e = _notes.setdefault(name, [0, 0, 0])
    e[0] += 1
    e[1] += full_px
    e[2] += content_px


def _flush() -> None:
    global _rows, _path
    if not _rows:
        return
    if _path is None:
        _path = f"{_PREFIX}.{os.getpid()}.jsonl"
        os.makedirs(os.path.dirname(os.path.abspath(_path)), exist_ok=True)
    with open(_path, "a", encoding="utf-8") as f:
        f.write("\n".join(_rows) + "\n")
    _rows = []


def record(index: int, render_ms: float, breakdown: dict | None) -> None:
    global _n, _tm_base
    _n += 1
    k = {key: round(v, 2) for key, v in (breakdown or {}).items() if isinstance(v, (int, float))}
    _rows.append(json.dumps({"i": index, "n": _n, "t": round(render_ms, 2), "k": k}, separators=(",", ":")))
    if _n == 1 or _n % 30 == 0:
        _rows.append(json.dumps({"i": index, "n": _n, "wall": round(time.time(), 2), "m": _memory()}, separators=(",", ":")))
    if _n == 1 or _n % 150 == 0:
        _rows.append(json.dumps({"i": index, "n": _n, "c": _cache_sizes()}, separators=(",", ":")))
        if _notes:
            _rows.append(json.dumps({"i": index, "n": _n, "x": _notes}, separators=(",", ":")))
    if _TRACEMALLOC:
        import tracemalloc
        if not tracemalloc.is_tracing():
            tracemalloc.start(8)
        if _n == 60:
            _tm_base = tracemalloc.take_snapshot()
        elif _tm_base is not None and _n % 300 == 0:
            snap = tracemalloc.take_snapshot()
            top = snap.compare_to(_tm_base, "lineno")[:12]
            cur, peak = tracemalloc.get_traced_memory()
            _rows.append(json.dumps({"i": index, "n": _n, "tm": [
                {"loc": f"{s.traceback[0].filename.split('SportCamHUD-generic')[-1]}:{s.traceback[0].lineno}",
                 "diff_kb": round(s.size_diff / 1024, 1), "kb": round(s.size / 1024, 1), "cnt": s.count_diff}
                for s in top], "traced_mb": round(cur / 1048576, 2)}, separators=(",", ":")))
    if _n % 50 == 0:
        _flush()
