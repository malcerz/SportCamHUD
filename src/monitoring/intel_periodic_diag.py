"""Lightweight 10-second periodic diagnostics sampler for Intel Native exports.

Collects system load, GPU engine utilization (3D / VDBox / VP), Windows kernel
processor performance/limit flags, ACPI thermal zone temperature, and Intel
Level Zero Package SoC power in a low-frequency background thread so the main
render loop pays virtually zero overhead (<0.05 ms per 10-second tick).

Design guarantees:
- Unavailable metrics are always formatted as ``N/A`` (never fabricated).
- Intel Level Zero package power is explicitly labeled ``IntelPackageSoC`` and
  never conflated with GPU-only power.
- Raw Windows kernel ``perf_limit_flags`` are logged without guessing PL1/PL2.
- Disable with ``SC_H_INTEL_PERIODIC_DIAG=0``; adjust interval with
  ``SC_H_INTEL_DIAG_INTERVAL_S=<seconds>`` (default 10 s).
"""
from __future__ import annotations

import ctypes
import math
import threading
import time
from ctypes import wintypes
from typing import Any, Optional

from src.sc_h_env import sc_h_env

# PDH constants
_PDH_FMT_DOUBLE = 0x00000200
_PDH_CSTATUS_VALID_DATA = 0x00000000
_PDH_CSTATUS_NEW_DATA = 0x00000001
_PDH_MORE_DATA = 0x800007D2


class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [
        ("CStatus", wintypes.DWORD),
        ("padding", wintypes.DWORD),
        ("doubleValue", ctypes.c_double),
    ]


class _PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [
        ("szName", ctypes.c_wchar_p),
        ("FmtValue", _PDH_FMT_COUNTERVALUE),
    ]


def is_intel_periodic_diag_enabled() -> bool:
    raw = (sc_h_env("INTEL_PERIODIC_DIAG", "1") or "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def get_intel_periodic_diag_interval_s() -> float:
    raw = (sc_h_env("INTEL_DIAG_INTERVAL_S", "10") or "10").strip()
    try:
        val = float(raw)
        return max(1.0, min(300.0, val))
    except ValueError:
        return 10.0


class _PdhHardwareSampler:
    """In-process Windows PDH reader (no subprocess spawning)."""

    def __init__(self) -> None:
        self._pdh = None
        self._query = ctypes.c_void_p(0)
        self._scalar_counters: dict[str, ctypes.c_void_p] = {}
        self._array_counters: dict[str, ctypes.c_void_p] = {}
        self._primed = False
        try:
            pdh = ctypes.WinDLL("pdh.dll")
            pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            pdh.PdhOpenQueryW.restype = wintypes.DWORD
            pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            pdh.PdhAddEnglishCounterW.restype = wintypes.DWORD
            pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
            pdh.PdhCollectQueryData.restype = wintypes.DWORD
            pdh.PdhGetFormattedCounterValue.argtypes = [
                ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(_PDH_FMT_COUNTERVALUE)
            ]
            pdh.PdhGetFormattedCounterValue.restype = wintypes.DWORD
            pdh.PdhGetFormattedCounterArrayW.argtypes = [
                ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
            ]
            pdh.PdhGetFormattedCounterArrayW.restype = wintypes.DWORD
            pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
            pdh.PdhCloseQuery.restype = wintypes.DWORD

            q = ctypes.c_void_p(0)
            if pdh.PdhOpenQueryW(None, None, ctypes.byref(q)) != 0:
                return
            self._pdh = pdh
            self._query = q

            scalar_specs = {
                "cpu_freq": r"\Processor Information(_Total)\Processor Frequency",
                "cpu_perf": r"\Processor Information(_Total)\% Processor Performance",
                "perf_limit": r"\Processor Information(_Total)\% Performance Limit",
                "perf_limit_flags": r"\Processor Information(_Total)\Performance Limit Flags",
            }
            for key, path in scalar_specs.items():
                h = ctypes.c_void_p(0)
                if pdh.PdhAddEnglishCounterW(self._query, path, None, ctypes.byref(h)) == 0:
                    self._scalar_counters[key] = h

            array_specs = {
                "gpu_3d": r"\GPU Engine(*engtype_3D)\Utilization Percentage",
                "gpu_vdbox": r"\GPU Engine(*engtype_VideoDecode)\Utilization Percentage",
                "gpu_vp": r"\GPU Engine(*engtype_VideoProcessing)\Utilization Percentage",
                "temp_hp": r"\Thermal Zone Information(*)\High Precision Temperature",
                "temp_std": r"\Thermal Zone Information(*)\Temperature",
            }
            for key, path in array_specs.items():
                h = ctypes.c_void_p(0)
                if pdh.PdhAddEnglishCounterW(self._query, path, None, ctypes.byref(h)) == 0:
                    self._array_counters[key] = h

            if self._scalar_counters or self._array_counters:
                pdh.PdhCollectQueryData(self._query)
                self._primed = True
        except Exception:
            self.close()

    def _read_scalar(self, key: str) -> Optional[float]:
        h = self._scalar_counters.get(key)
        if not h or self._pdh is None:
            return None
        val = _PDH_FMT_COUNTERVALUE()
        rc = self._pdh.PdhGetFormattedCounterValue(h, _PDH_FMT_DOUBLE, None, ctypes.byref(val))
        if rc != 0 or val.CStatus not in (_PDH_CSTATUS_VALID_DATA, _PDH_CSTATUS_NEW_DATA):
            return None
        if not math.isfinite(val.doubleValue):
            return None
        return float(val.doubleValue)

    def _read_array_values(self, key: str) -> list[float]:
        h = self._array_counters.get(key)
        if not h or self._pdh is None:
            return []
        buf_size = wintypes.DWORD(0)
        item_count = wintypes.DWORD(0)
        rc = self._pdh.PdhGetFormattedCounterArrayW(
            h, _PDH_FMT_DOUBLE, ctypes.byref(buf_size), ctypes.byref(item_count), None
        )
        if rc != _PDH_MORE_DATA or buf_size.value == 0 or item_count.value == 0:
            return []
        buf = ctypes.create_string_buffer(buf_size.value)
        rc = self._pdh.PdhGetFormattedCounterArrayW(
            h, _PDH_FMT_DOUBLE, ctypes.byref(buf_size), ctypes.byref(item_count), buf
        )
        if rc != 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(_PDH_FMT_COUNTERVALUE_ITEM_W))
        out: list[float] = []
        for i in range(item_count.value):
            fv = items[i].FmtValue
            if fv.CStatus in (_PDH_CSTATUS_VALID_DATA, _PDH_CSTATUS_NEW_DATA) and math.isfinite(fv.doubleValue):
                out.append(float(fv.doubleValue))
        return out

    def sample(self) -> dict[str, Optional[float]]:
        if self._pdh is None or not self._primed:
            return {}
        try:
            if self._pdh.PdhCollectQueryData(self._query) != 0:
                return {}
        except Exception:
            return {}

        res: dict[str, Optional[float]] = {}
        for k in ("cpu_freq", "cpu_perf", "perf_limit", "perf_limit_flags"):
            res[k] = self._read_scalar(k)

        for k in ("gpu_3d", "gpu_vdbox", "gpu_vp"):
            vals = self._read_array_values(k)
            if vals:
                res[k] = min(100.0, max(0.0, sum(vals)))
            else:
                res[k] = None

        # Thermal Zone Information: High Precision Temperature is in 0.1 K; standard Temperature is in K.
        temp_c: Optional[float] = None
        hp_vals = [v for v in self._read_array_values("temp_hp") if v > 1000.0]
        if hp_vals:
            cands = [(v / 10.0) - 273.15 for v in hp_vals]
            valid_c = [c for c in cands if 0.0 < c < 130.0]
            if valid_c:
                temp_c = max(valid_c)
        if temp_c is None:
            std_vals = [v for v in self._read_array_values("temp_std") if v > 200.0]
            if std_vals:
                cands = [v - 273.15 for v in std_vals]
                valid_c = [c for c in cands if 0.0 < c < 130.0]
                if valid_c:
                    temp_c = max(valid_c)
        res["temp_c"] = temp_c
        return res

    def close(self) -> None:
        if self._pdh is not None and self._query:
            try:
                self._pdh.PdhCloseQuery(self._query)
            except Exception:
                pass
        self._pdh = None
        self._query = ctypes.c_void_p(0)
        self._scalar_counters.clear()
        self._array_counters.clear()
        self._primed = False


class IntelPeriodicDiagnostics:
    """Periodic 10s export diagnostics collector and formatter for Intel Native."""

    def __init__(
        self,
        *,
        interval_s: Optional[float] = None,
        sample_period_s: Optional[float] = None,
        power_monitor: Any = None,
    ) -> None:
        self.interval_s = float(interval_s) if interval_s is not None else get_intel_periodic_diag_interval_s()
        # Sample PDH counters on the same cadence as the 10s log interval (not every 2s)
        # so wildcard GPU Engine enumeration adds virtually zero CPU overhead.
        self._sample_period_s = max(2.0, float(sample_period_s) if sample_period_s is not None else self.interval_s)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pdh: Optional[_PdhHardwareSampler] = None
        self._power_monitor = power_monitor
        self._owns_power_monitor = False
        self._latest_hw: dict[str, Any] = {}
        self._prev_totals: dict[str, float] = {
            "frames": 0.0,
            "decoded": 0.0,
            "hud_wait_s": 0.0,
            "upload_ms": 0.0,
            "blt_ms": 0.0,
            "sync_ms": 0.0,
            "slot_wait_ms": 0.0,
            "stage_frames": 0.0,
        }

    def start(self) -> None:
        if self._thread is not None:
            return
        self._pdh = _PdhHardwareSampler()
        if self._power_monitor is None:
            try:
                from src.monitoring.intel_power_monitor import IntelPowerMonitor
                mon = IntelPowerMonitor(sample_hz=0.5)
                if mon.start():
                    self._power_monitor = mon
                    self._owns_power_monitor = True
            except Exception:
                self._power_monitor = None
        try:
            import psutil
            psutil.cpu_percent(interval=None)
        except Exception:
            pass
        self._thread = threading.Thread(
            target=self._poll_loop, name="IntelPeriodicDiag", daemon=True
        )
        self._thread.start()

    def _poll_once(self) -> None:
        snap: dict[str, Any] = {}
        try:
            import psutil
            snap["cpu_pct"] = float(psutil.cpu_percent(interval=None))
        except Exception:
            snap["cpu_pct"] = None

        if self._pdh is not None:
            snap.update(self._pdh.sample())

        if snap.get("cpu_freq") is None:
            try:
                import psutil
                f = psutil.cpu_freq()
                if f and f.current:
                    snap["cpu_freq"] = float(f.current)
            except Exception:
                pass

        pkg_w = None
        pkg_label = "IntelPackageSoC"
        if self._power_monitor is not None:
            try:
                pstats = self._power_monitor.get_stats()
                if pstats.get("active") and pstats.get("samples", 0) > 0:
                    w = pstats.get("current_w")
                    if w is None:
                        w = pstats.get("avg_w")
                    if w is not None and math.isfinite(float(w)):
                        pkg_w = float(w)
                    meas = str(pstats.get("measurement", "") or "")
                    if "GPU Core" in meas:
                        pkg_label = "IntelGPUCore"
                    elif "Card" in meas:
                        pkg_label = "IntelCard"
                    elif "Battery" in meas:
                        pkg_label = "SystemBattery"
                    else:
                        pkg_label = "IntelPackageSoC"
            except Exception:
                pkg_w = None
        snap["pkg_power_w"] = pkg_w
        snap["pkg_power_label"] = pkg_label

        with self._lock:
            self._latest_hw = snap

    def _poll_loop(self) -> None:
        # Initial short wait so PDH delta counters have a valid interval
        if not self._stop.wait(0.5):
            self._poll_once()
        while not self._stop.wait(self._sample_period_s):
            self._poll_once()

    def format_tick(
        self,
        *,
        frames_rendered: int,
        total_frames: int,
        elapsed_s: float,
        window_s: float,
        window_frames: int,
        total_hud_wait_s: float,
        native_stats: Any = None,
        stage_timing: Any = None,
    ) -> str:
        """Build one concise [INTEL DIAG 10s] log line with interval stage timings."""
        interval_fps = (window_frames / window_s) if window_s > 0 else 0.0
        avg_fps = (frames_rendered / elapsed_s) if elapsed_s > 0 else 0.0

        prev = self._prev_totals
        df = max(0, int(frames_rendered - prev["frames"]))
        hud_wait_ms = ((total_hud_wait_s - prev["hud_wait_s"]) * 1000.0 / df) if df > 0 else None
        prev["frames"] = float(frames_rendered)
        prev["hud_wait_s"] = float(total_hud_wait_s)

        upload_ms = blt_ms = sync_ms = slot_wait_ms = None
        if native_stats is not None:
            dec = float(getattr(native_stats, "decoded_frames", 0))
            d_dec = dec - prev["decoded"]
            cur_up = float(getattr(native_stats, "total_upload_hud_ms", 0.0))
            cur_blt = float(getattr(native_stats, "total_blt_ms", 0.0))
            cur_sync = float(getattr(native_stats, "total_sync_ms", 0.0))
            if d_dec > 0:
                upload_ms = max(0.0, (cur_up - prev["upload_ms"]) / d_dec)
                blt_ms = max(0.0, (cur_blt - prev["blt_ms"]) / d_dec)
                sync_ms = max(0.0, (cur_sync - prev["sync_ms"]) / d_dec)
            prev["decoded"] = dec
            prev["upload_ms"] = cur_up
            prev["blt_ms"] = cur_blt
            prev["sync_ms"] = cur_sync

        if stage_timing is not None:
            sf = float(getattr(stage_timing, "frames", 0))
            d_sf = sf - prev["stage_frames"]
            cur_sw = float(getattr(stage_timing, "slot_wait_ms", 0.0))
            if d_sf > 0:
                slot_wait_ms = max(0.0, (cur_sw - prev["slot_wait_ms"]) / d_sf)
            prev["stage_frames"] = sf
            prev["slot_wait_ms"] = cur_sw

        with self._lock:
            hw = dict(self._latest_hw)

        def _fmt(val: Any, suffix: str = "", digits: int = 1) -> str:
            if val is None or (isinstance(val, float) and not math.isfinite(val)):
                return "N/A"
            return f"{float(val):.{digits}f}{suffix}"

        pkg_w = hw.get("pkg_power_w")
        pkg_str = f"{pkg_w:.2f}W({hw.get('pkg_power_label', 'IntelPackageSoC')})" if pkg_w is not None else "N/A"
        freq = hw.get("cpu_freq")
        freq_str = f"{int(round(freq))}MHz" if freq is not None else "N/A"
        flags = hw.get("perf_limit_flags")
        flags_str = f"{int(round(flags))}" if flags is not None else "N/A"

        return (
            f"[INTEL DIAG 10s] frame={frames_rendered}/{total_frames} "
            f"interval_fps={interval_fps:.2f} avg_fps={avg_fps:.2f} "
            f"hud_wait={_fmt(hud_wait_ms, 'ms', 2)} "
            f"upload={_fmt(upload_ms, 'ms', 2)} "
            f"blt={_fmt(blt_ms, 'ms', 2)} "
            f"sync={_fmt(sync_ms, 'ms', 2)} "
            f"slot_wait={_fmt(slot_wait_ms, 'ms', 2)} "
            f"cpu={_fmt(hw.get('cpu_pct'), '%', 1)} "
            f"gpu_3d={_fmt(hw.get('gpu_3d'), '%', 1)} "
            f"gpu_vdbox={_fmt(hw.get('gpu_vdbox'), '%', 1)} "
            f"gpu_vp={_fmt(hw.get('gpu_vp'), '%', 1)} "
            f"pkg_power={pkg_str} "
            f"temp={_fmt(hw.get('temp_c'), 'C', 1)} "
            f"cpu_freq={freq_str} "
            f"cpu_perf={_fmt(hw.get('cpu_perf'), '%', 1)} "
            f"perf_limit={_fmt(hw.get('perf_limit'), '%', 1)} "
            f"perf_limit_flags={flags_str}"
        )

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        if self._pdh is not None:
            self._pdh.close()
            self._pdh = None
        if self._owns_power_monitor and self._power_monitor is not None:
            try:
                self._power_monitor.stop()
            except Exception:
                pass
            self._power_monitor = None
            self._owns_power_monitor = False
