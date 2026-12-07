"""Lightweight per-window export performance sampler (diagnostics only, no effect on rendering).

Every ``interval_s`` (default 10 s, TELEM_EXPORT_PERF_INTERVAL_S) it records, for the window just ended:
instantaneous FPS, process/system CPU, output growth (disk write MB/s) and - when NVML answers - GPU,
NVENC and decoder utilisation, SM/memory clocks, temperature, power, VRAM, PCIe throughput and the
clock-throttle reason mask. One log line per window plus a summary; nothing is stored per frame.

Disable with TELEM_EXPORT_PERF=0. Reads NVML through the existing NvmlPowerMonitor device selection
(read-only; the power monitor itself is not touched).
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import byref, c_uint, c_ulonglong
from pathlib import Path
from typing import Callable, Optional

_THROTTLE_BITS = {
    0x1: "gpu_idle", 0x2: "app_clocks", 0x4: "sw_power_cap", 0x8: "hw_slowdown", 0x10: "sync_boost",
    0x20: "sw_thermal", 0x40: "hw_thermal", 0x80: "hw_power_brake", 0x100: "display_clocks",
}


class _Mem(ctypes.Structure):
    _fields_ = [("total", c_ulonglong), ("free", c_ulonglong), ("used", c_ulonglong)]


class _Util(ctypes.Structure):
    _fields_ = [("gpu", c_uint), ("memory", c_uint)]


def enabled() -> bool:
    from src.sc_h_env import sc_h_env

    return (sc_h_env("EXPORT_PERF", "1") or "1").strip().lower() not in ("0", "false", "no", "off")


class ExportPerfSampler:
    def __init__(self, get_done: Callable[[], int], output_path: Optional[Path] = None, label: str = "",
                 interval_s: Optional[float] = None, log: Callable[..., None] = print) -> None:
        from src.sc_h_env import sc_h_env

        self._get_done = get_done
        self._out = Path(output_path) if output_path else None
        self._label = label
        self._interval = float(interval_s or sc_h_env("EXPORT_PERF_INTERVAL_S", "10") or 10)
        self._log = log
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.windows: list[dict] = []
        self._nv = None
        self._h = None
        self._proc = None
        try:
            import psutil
            self._proc = psutil.Process()
            self._proc.cpu_percent(None)
            psutil.cpu_percent(None)
        except Exception:
            self._proc = None
        try:
            from src.monitoring.nvml_monitor import NvmlPowerMonitor
            mon = NvmlPowerMonitor()
            if mon.active:
                self._nv, self._h = mon._nvml, mon._device_handle
        except Exception:
            self._nv = self._h = None

    def start(self) -> None:
        self._t0 = time.perf_counter()
        self._thread = threading.Thread(target=self._run, name="ExportPerfSampler", daemon=True)
        self._thread.start()

    def stop(self) -> list[dict]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._summary()
        return self.windows

    def _nvml_sample(self) -> dict:
        d: dict = {}
        nv, h = self._nv, self._h
        if nv is None:
            return d

        def call(name, *args):
            try:
                return getattr(nv, name)(h, *args) == 0
            except Exception:
                return False
        u = _Util()
        if call("nvmlDeviceGetUtilizationRates", byref(u)):
            d["gpu_util"], d["mem_util"] = u.gpu, u.memory
        enc, us = c_uint(), c_uint()
        if call("nvmlDeviceGetEncoderUtilization", byref(enc), byref(us)):
            d["enc_util"] = enc.value
        dec = c_uint()
        if call("nvmlDeviceGetDecoderUtilization", byref(dec), byref(us)):
            d["dec_util"] = dec.value
        for key, kind in (("clk_gr", 0), ("clk_sm", 1), ("clk_mem", 2)):
            v = c_uint()
            if call("nvmlDeviceGetClockInfo", c_uint(kind), byref(v)):
                d[key] = v.value
        t = c_uint()
        if call("nvmlDeviceGetTemperature", c_uint(0), byref(t)):
            d["temp_c"] = t.value
        p = c_uint()
        if call("nvmlDeviceGetPowerUsage", byref(p)):
            d["power_w"] = round(p.value / 1000.0, 1)
        m = _Mem()
        if call("nvmlDeviceGetMemoryInfo", byref(m)):
            d["vram_used_mb"] = int(m.used / (1024 * 1024))
        r = c_ulonglong()
        if call("nvmlDeviceGetCurrentClocksThrottleReasons", byref(r)):
            d["throttle"] = [n for bit, n in _THROTTLE_BITS.items() if r.value & bit and bit != 0x1] or []
        for key, kind in (("pcie_tx_kbs", 0), ("pcie_rx_kbs", 1)):
            v = c_uint()
            if call("nvmlDeviceGetPcieThroughput", c_uint(kind), byref(v)):
                d[key] = v.value
        return d

    def _thread_times(self) -> dict:
        try:
            return {t.id: t.user_time + t.system_time for t in self._proc.threads()} if self._proc else {}
        except Exception:
            return {}

    def _out_size(self) -> int:
        try:
            return self._out.stat().st_size if self._out is not None else 0
        except OSError:
            return 0

    def _run(self) -> None:
        t_prev = time.perf_counter()
        done_prev = self._get_done()
        size_prev = self._out_size()
        read_prev = self._proc.io_counters().read_bytes if self._proc is not None else 0
        thr_prev = self._thread_times()
        while not self._stop.wait(self._interval):
            now = time.perf_counter()
            done = self._get_done()
            dt = max(1e-6, now - t_prev)
            w: dict = {"t_s": round(now - self._t0, 1),
                       "frames": [done_prev, done], "fps": round((done - done_prev) / dt, 1)}
            size = self._out_size()
            w["out_mb_s"] = round((size - size_prev) / dt / 1e6, 1)
            if self._proc is not None:
                try:
                    import psutil
                    w["cpu_proc_pct"] = round(self._proc.cpu_percent(None), 0)
                    w["cpu_sys_pct"] = round(psutil.cpu_percent(None), 0)
                    rb = self._proc.io_counters().read_bytes
                    w["read_mb_s"] = round((rb - read_prev) / dt / 1e6, 1)
                    read_prev = rb
                    freq = psutil.cpu_freq()
                    if freq:
                        w["cpu_mhz"] = int(freq.current)
                    thr = self._thread_times()
                    top = sorted(((thr[t] - thr_prev.get(t, 0.0)) / dt * 100.0, t) for t in thr)[-3:]
                    w["top_threads_pct"] = [round(v) for v, _ in reversed(top)]
                    thr_prev = thr
                except Exception:
                    pass
            w.update(self._nvml_sample())
            self.windows.append(w)
            self._log(f"[EXPORT PERF] {self._label} " + " ".join(f"{k}={v}" for k, v in w.items()), flush=True)
            t_prev, done_prev, size_prev = now, done, size

    def _summary(self) -> None:
        if not self.windows:
            return
        fps = [w["fps"] for w in self.windows]
        self._log(f"[EXPORT PERF SUMMARY] {self._label} windows={len(fps)} fps first={fps[0]} min={min(fps)} "
                  f"max={max(fps)} last={fps[-1]}", flush=True)
