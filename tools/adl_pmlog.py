"""AMD ADL PMLog reader (ctypes, read-only): GPU/SoC clocks, activity, temperatures.

P2.B diagnostics: lets the supervisor record real clock and temperature
readings instead of guessing.  Uses ADL2_New_QueryPMLogData_Get from the
driver's atiadlxx.dll; nothing is written to the driver.  Sensor indices are
ADLSensorType from the ADL SDK (adl_defines.h).  When the driver does not
report a sensor it is simply absent (NOT MEASURED).
"""
from __future__ import annotations

import ctypes
import time

ADL_MAX_SENSORS = 256
SENSORS = {
    1: "gfxclk_mhz", 2: "memclk_mhz", 3: "socclk_mhz", 4: "uvdclk1_mhz", 5: "uvdclk2_mhz", 6: "vceclk_mhz",
    7: "vcnclk_mhz", 8: "temp_edge_c", 17: "soc_power_w", 19: "gfx_activity_pct", 20: "mem_activity_pct",
    23: "asic_power_w", 27: "temp_hotspot_c", 28: "temp_gfx_c", 29: "temp_soc_c", 30: "gfx_power_w",
    32: "temp_cpu_c", 33: "cpu_power_w", 34: "cpuclk_mhz", 35: "throttler_status", 36: "vcn1clk1_mhz",
    37: "vcn1clk2_mhz", 44: "fclk_mhz", 47: "sstotal_powerlimit_w", 48: "ssapu_powerlimit_w",
}


class ADLSingleSensorData(ctypes.Structure):
    _fields_ = [("supported", ctypes.c_int), ("value", ctypes.c_int)]


class ADLPMLogDataOutput(ctypes.Structure):
    _fields_ = [("size", ctypes.c_int), ("sensors", ADLSingleSensorData * ADL_MAX_SENSORS)]


_keep: list = []
MALLOC = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_int)


@MALLOC
def _adl_malloc(size: int) -> int:
    buf = ctypes.create_string_buffer(size)
    _keep.append(buf)
    return ctypes.addressof(buf)


class AdlPmLog:
    def __init__(self) -> None:
        self.adl = ctypes.WinDLL("atiadlxx.dll")
        self.ctx = ctypes.c_void_p()
        if self.adl.ADL2_Main_Control_Create(_adl_malloc, 1, ctypes.byref(self.ctx)) != 0:
            raise OSError("ADL2_Main_Control_Create failed")
        self.adl.ADL2_New_QueryPMLogData_Get.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                                         ctypes.POINTER(ADLPMLogDataOutput)]
        n = ctypes.c_int(0)
        self.adl.ADL2_Adapter_NumberOfAdapters_Get(self.ctx, ctypes.byref(n))
        self.adapter = None
        for i in range(max(1, n.value)):
            out = ADLPMLogDataOutput()
            if self.adl.ADL2_New_QueryPMLogData_Get(self.ctx, i, ctypes.byref(out)) == 0:
                self.adapter = i
                break
        if self.adapter is None:
            raise OSError("ADL2_New_QueryPMLogData_Get: no adapter answered")

    def sample(self) -> dict:
        out = ADLPMLogDataOutput()
        r = {"epoch": time.time()}
        if self.adl.ADL2_New_QueryPMLogData_Get(self.ctx, self.adapter, ctypes.byref(out)) != 0:
            r["adl_error"] = True
            return r
        for idx, name in SENSORS.items():
            s = out.sensors[idx]
            if s.supported:
                r[name] = s.value
        return r

    def close(self) -> None:
        self.adl.ADL2_Main_Control_Destroy(self.ctx)


if __name__ == "__main__":
    a = AdlPmLog()
    print("adapter", a.adapter)
    for _ in range(3):
        print(a.sample())
        time.sleep(0.5)
    a.close()
