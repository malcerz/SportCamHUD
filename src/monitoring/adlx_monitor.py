"""ADLX power sampling; no subprocesses or privileged driver required.

Uses the stable C ABI of AMD ADLX ISystem and IPerformanceMonitoring.  All
interfaces are owned by the sampler thread and released before termination.
"""
from __future__ import annotations

import ctypes as C
import math
import os
import threading
import time

_P = C.c_void_p
_I = C.c_int
_U = C.c_uint
_B = C.c_ubyte
_D = C.c_double


def _method(obj, slot, restype, *argtypes):
    table = C.cast(obj, C.POINTER(C.POINTER(_P))).contents
    return C.WINFUNCTYPE(restype, _P, *argtypes)(table[slot])


def _call(obj, slot, *args, types=()):
    return _method(obj, slot, _I, *types)(obj, *args)


def _release(obj):
    if obj and obj.value:
        _call(obj, 1)
        obj.value = None


class _ADLX:
    def __init__(self, expected_name):
        self.dll = None
        self.initialized = False
        self.system, self.gpus, self.gpu, self.service = _P(), _P(), _P(), _P()
        self.name = ""
        self.kind = ""
        self.integrated = False
        try:
            self.dll = C.CDLL("amdadlx64.dll")
            version = C.c_uint64()
            self.dll.ADLXQueryFullVersion.argtypes = [C.POINTER(C.c_uint64)]
            self.dll.ADLXQueryFullVersion.restype = _I
            rc = self.dll.ADLXQueryFullVersion(C.byref(version))
            if rc != 0:
                raise RuntimeError(f"ADLXQueryFullVersion={rc}")
            self.dll.ADLXInitialize.argtypes = [C.c_uint64, C.POINTER(_P)]
            self.dll.ADLXInitialize.restype = _I
            rc = self.dll.ADLXInitialize(version.value, C.byref(self.system))
            if rc != 0:
                raise RuntimeError(f"ADLXInitialize={rc}")
            self.initialized = True
            self._check(_call(self.system, 1, C.byref(self.gpus), types=(C.POINTER(_P),)), "GetGPUs")
            size = _method(self.gpus, 3, _U)(self.gpus)
            # Without an unambiguous mapping, never guess between two AMD GPUs.
            if size != 1:
                raise RuntimeError(f"ADLX GPU count={size}; identity ambiguous")
            start = _method(self.gpus, 5, _U)(self.gpus)
            self._check(_call(self.gpus, 11, start, C.byref(self.gpu), types=(_U, C.POINTER(_P))), "GPU.At")
            name = C.c_char_p()
            self._check(_call(self.gpu, 7, C.byref(name), types=(C.POINTER(C.c_char_p),)), "GPU.Name")
            self.name = (name.value or b"").decode("utf-8", "replace")
            if not expected_name or self.name.casefold() != expected_name.strip().casefold():
                raise RuntimeError(f"ADLX GPU mismatch: {self.name!r} vs {expected_name!r}")
            gpu_type = _I()
            self._check(_call(self.gpu, 5, C.byref(gpu_type), types=(C.POINTER(_I),)), "GPU.Type")
            self.integrated = gpu_type.value == 1
            self._check(_call(self.system, 9, C.byref(self.service), types=(C.POINTER(_P),)), "GetPerformanceMonitoringServices")
            support = _P()
            self._check(_call(self.service, 21, self.gpu, C.byref(support), types=(_P, C.POINTER(_P))), "GetSupportedGPUMetrics")
            try:
                power, board = _B(), _B()
                rp = _call(support, 8, C.byref(power), types=(C.POINTER(_B),))
                rb = _call(support, 9, C.byref(board), types=(C.POINTER(_B),))
                print(f"[ADLX] GPU={self.name} type={gpu_type.value} GPUPower support={power.value} rc={rp}; TotalBoardPower support={board.value} rc={rb}", flush=True)
                if not self.integrated and rb == 0 and board.value:
                    self.kind, self.slot = "Total Board Power", 10
                elif rp == 0 and power.value:
                    self.kind, self.slot = "ADLX GPUPower", 9
                elif rb == 0 and board.value:
                    self.kind, self.slot = "ADLX Total Board Power", 10
                else:
                    raise RuntimeError(f"no supported power metric (GPUPower rc={rp}, board rc={rb})")
            finally:
                _release(support)
        except Exception:
            self.close()
            raise

    @staticmethod
    def _check(rc, operation):
        if rc != 0:
            raise RuntimeError(f"{operation}={rc}")

    def read(self):
        metrics = _P()
        self._check(_call(self.service, 18, self.gpu, C.byref(metrics), types=(_P, C.POINTER(_P))), "GetCurrentGPUMetrics")
        try:
            watts = _D()
            self._check(_call(metrics, self.slot, C.byref(watts), types=(C.POINTER(_D),)), self.kind)
            if not math.isfinite(watts.value) or watts.value < 0:
                raise ValueError("invalid power sample")
            return watts.value
        finally:
            _release(metrics)

    def close(self):
        for obj in (self.service, self.gpu, self.gpus):
            _release(obj)
        if self.initialized:
            self.dll.ADLXTerminate.restype = _I
            rc = self.dll.ADLXTerminate()
            print(f"[ADLX] Terminate={rc}", flush=True)
            self.initialized = False


class AdlxPowerMonitor:
    def __init__(self, sample_hz=2.0):
        from src.sc_h_env import sc_h_env

        self.enabled = (sc_h_env("POWER_MONITOR", "1") or "1").strip() != "0"
        self.interval = 1 / min(5.0, max(1.0, float(sample_hz)))
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.active = False
        self.name = self.kind = self.error = ""
        self.current_w = self.avg_w = self.max_w = self.energy_wh = 0.0
        self.samples = 0
        self._integrated_ws = self._sampled_s = 0.0
        self._last_t = None
        self._latest_valid = False
        self.start_mono = 0.0

    def start(self, expected_name):
        if not self.enabled or self._thread is not None or self._stop.is_set():
            return False
        self.start_mono = time.monotonic()
        self._thread = threading.Thread(target=self._run, args=(expected_name,), name="AdlxPowerMonitor", daemon=True)
        self._thread.start()
        return True

    def _accept(self, watts, t):
        with self._lock:
            if self._last_t is not None:
                dt = max(0.0, t - self._last_t)
                self._integrated_ws += (self.current_w + watts) * 0.5 * dt
                self._sampled_s += dt
                self.energy_wh = self._integrated_ws / 3600
                self.avg_w = self._integrated_ws / self._sampled_s if self._sampled_s else watts
            else:
                self.avg_w = watts if not self.samples else self.avg_w
            self.current_w, self.max_w = watts, max(self.max_w, watts)
            self.samples += 1
            self._last_t = t
            self._latest_valid = True
            self.error = ""

    def _run(self, expected_name):
        backend = None
        try:
            backend = _ADLX(expected_name)
            with self._lock:
                self.name, self.kind, self.active = backend.name, backend.kind, True
            while not self._stop.is_set():
                try:
                    watts = backend.read()
                    self._accept(watts, time.monotonic())
                except Exception as exc:
                    with self._lock:
                        self.error, self._last_t, self._latest_valid = str(exc), None, False
                    print(f"[ADLX] sample error: {exc}", flush=True)
                self._stop.wait(self.interval)
        except Exception as exc:
            with self._lock:
                self.error = str(exc)
            print(f"[ADLX] unavailable: {exc}", flush=True)
        finally:
            if backend:
                backend.close()

    def get_stats(self):
        with self._lock:
            return dict(active=self.active, gpu_name=self.name, measurement=self.kind,
                        current_w=round(self.current_w, 2), avg_w=round(self.avg_w, 2),
                        max_w=round(self.max_w, 2), energy_wh=round(self.energy_wh, 4),
                        energy_source="integrated_power", samples=self.samples, error=self.error,
                        latest_valid=self._latest_valid,
                        elapsed_s=round(time.monotonic()-self.start_mono, 2) if self.start_mono else 0)

    def format_status(self, translate=None):
        s = self.get_stats()
        if s["error"] and not s["latest_valid"]:
            msg = "ADLX: pomiar niedostępny"
            return translate(msg) if translate is not None else msg
        if not s["active"] or not s["samples"] or not s["latest_valid"]:
            return ""
        if translate is None:
            return f"{s['measurement']}: {s['current_w']:.0f}W (śr {s['avg_w']:.0f}W, max {s['max_w']:.0f}W, {s['energy_wh']:.2f}Wh)"
        return translate(
            "{0}: {1}W (śr {2}W, max {3}W, {4}Wh)",
            s["measurement"], f"{s['current_w']:.0f}", f"{s['avg_w']:.0f}",
            f"{s['max_w']:.0f}", f"{s['energy_wh']:.2f}",
        )

    def stop(self):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        stats = self.get_stats()
        if self._thread and self._thread.is_alive():
            print("[ADLX] sampler still stopping; cleanup remains on sampler thread", flush=True)
        return stats
