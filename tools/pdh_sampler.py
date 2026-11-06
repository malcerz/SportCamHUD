"""Minimal PDH sampler (ctypes, no pywin32): wildcard counters at ~1 Hz.

Used by generic_d3d11_supervise.py (P2.B).  English counter paths via
PdhAddEnglishCounterW work on localized Windows; wildcard instances are
re-expanded by PDH at every collect, so processes started later are included.
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

pdh = ctypes.WinDLL("pdh")
PDH_FMT_DOUBLE = 0x00000200
PDH_FMT_NOCAP100 = 0x00008000
PDH_MORE_DATA = 0x800007D2
PDH_INVALID_DATA = 0xC0000BC6
PDH_CALC_NEGATIVE_DENOMINATOR = 0x800007D6


class PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double)]


class PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", PDH_FMT_COUNTERVALUE)]


pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
pdh.PdhAddEnglishCounterW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_size_t,
                                      ctypes.POINTER(wintypes.HANDLE)]
pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
pdh.PdhGetFormattedCounterArrayW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                             ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
pdh.PdhCloseQuery.argtypes = [wintypes.HANDLE]
pdh.PdhGetFormattedCounterValue.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                            ctypes.POINTER(PDH_FMT_COUNTERVALUE)]

COUNTERS = {
    "engine": r"\GPU Engine(*)\Utilization Percentage",
    "dedicated": r"\GPU Adapter Memory(*)\Dedicated Usage",
    "shared": r"\GPU Adapter Memory(*)\Shared Usage",
    "cpu_perf": r"\Processor Information(_Total)\% Processor Performance",
    "cpu_freq": r"\Processor Information(_Total)\Processor Frequency",
    "cpu_util": r"\Processor Information(_Total)\% Processor Utility",
    "thermal": r"\Thermal Zone Information(*)\Temperature",
}
# P2.C: single-instance memory / paging counters (PdhGetFormattedCounterValue).
SCALAR_COUNTERS = {
    "mem_available_mb": r"\Memory\Available MBytes",
    "mem_committed_bytes": r"\Memory\Committed Bytes",
    "mem_commit_limit_bytes": r"\Memory\Commit Limit",
    "pages_per_s": r"\Memory\Pages/sec",
    "pages_input_per_s": r"\Memory\Pages Input/sec",
    "pages_output_per_s": r"\Memory\Pages Output/sec",
    "page_faults_per_s": r"\Memory\Page Faults/sec",
    "pagefile_usage_pct": r"\Paging File(_Total)\% Usage",
}


class PdhSampler:
    def __init__(self) -> None:
        self.query = wintypes.HANDLE()
        if pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != 0:
            raise OSError("PdhOpenQueryW failed")
        self.counters: dict[str, wintypes.HANDLE] = {}
        for key, path in COUNTERS.items():
            h = wintypes.HANDLE()
            if pdh.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(h)) == 0:
                self.counters[key] = h
        self.scalars: dict[str, wintypes.HANDLE] = {}
        for key, path in SCALAR_COUNTERS.items():
            h = wintypes.HANDLE()
            if pdh.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(h)) == 0:
                self.scalars[key] = h
        pdh.PdhCollectQueryData(self.query)

    def _scalar(self, h) -> float | None:
        v = PDH_FMT_COUNTERVALUE()
        if pdh.PdhGetFormattedCounterValue(h, PDH_FMT_DOUBLE | PDH_FMT_NOCAP100, None, ctypes.byref(v)) != 0:
            return None
        return v.doubleValue if v.CStatus in (0, 1) else None

    def _array(self, h) -> list[tuple[str, float]]:
        size = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        r = pdh.PdhGetFormattedCounterArrayW(h, PDH_FMT_DOUBLE | PDH_FMT_NOCAP100, ctypes.byref(size),
                                             ctypes.byref(count), None)
        if r & 0xFFFFFFFF != PDH_MORE_DATA:
            return []
        buf = ctypes.create_string_buffer(size.value)
        r = pdh.PdhGetFormattedCounterArrayW(h, PDH_FMT_DOUBLE | PDH_FMT_NOCAP100, ctypes.byref(size),
                                             ctypes.byref(count), buf)
        if r != 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
        out = []
        for i in range(count.value):
            it = items[i]
            if it.FmtValue.CStatus in (0, 1):  # PDH_CSTATUS_VALID_DATA / NEW_DATA
                out.append((it.szName or "", it.FmtValue.doubleValue))
        return out

    def sample(self) -> dict:
        pdh.PdhCollectQueryData(self.query)
        r = {"epoch": time.time(), "d3": 0.0, "codec": 0.0, "dec": 0.0, "enc": 0.0, "comp": 0.0, "copy": 0.0,
             "ded": 0.0, "sh": 0.0}
        for name, v in self._array(self.counters["engine"]) if "engine" in self.counters else []:
            n = name.lower()
            if n.endswith("engtype_3d"):
                r["d3"] += v
            elif "engtype_video codec" in n:
                r["codec"] += v
            elif "engtype_video decode" in n or "engtype_videodecode" in n:
                r["dec"] += v
            elif "engtype_video encode" in n or "engtype_videoencode" in n:
                r["enc"] += v
            elif "engtype_compute" in n:
                r["comp"] += v
            elif "engtype_copy" in n:
                r["copy"] += v
        for key, out in (("dedicated", "ded"), ("shared", "sh")):
            if key in self.counters:
                r[out] = sum(v for _, v in self._array(self.counters[key]))
        for key in ("cpu_perf", "cpu_freq", "cpu_util"):
            if key in self.counters:
                vals = self._array(self.counters[key])
                r[key] = vals[0][1] if vals else None
        if "thermal" in self.counters:
            vals = self._array(self.counters["thermal"])
            r["thermal_k"] = max((v for _, v in vals), default=None)
        for key, h in getattr(self, "scalars", {}).items():
            r[key] = self._scalar(h)
        r["cpu_nominal_mhz"] = r.get("cpu_freq")
        return r

    def close(self) -> None:
        pdh.PdhCloseQuery(self.query)


if __name__ == "__main__":
    s = PdhSampler()
    for _ in range(3):
        time.sleep(1.0)
        t = time.perf_counter()
        d = s.sample()
        print({k: (round(v, 1) if isinstance(v, float) else v) for k, v in d.items()},
              f"{(time.perf_counter() - t) * 1000:.0f} ms")
    s.close()
