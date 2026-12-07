"""Intel CPU / SoC / GPU Power and Energy Monitor for Windows.

Monitors instantaneous power (W), time-weighted average power (W), peak power (W),
and cumulative energy consumption (Wh) during video export.

Key Features & Guarantees:
- Intel Level Zero Sysman API (ze_loader.dll):
  - Enumerates Intel drivers and devices, matching against the active export adapter.
  - Inspects power domain properties via zesPowerGetProperties + zes_power_ext_properties_t.
  - Recognizes specific power domains (CARD, PACKAGE, GPU, MEMORY, STACK).
  - Strictly prevents double-counting / summing of overlapping power domains.
  - Uses modern zesInit(0) Sysman initialization (no deprecated ZES_ENABLE_SYSMAN).
  - Explicitly reports the true device name, domain, and measurement scope without guessing.
- Lightweight System Battery Fallback (powrprof.dll / CallNtPowerInformation):
  - In-process native C call with zero subprocess overhead (eliminates PowerShell / WMI spawning).
  - Explicitly distinguishes whole-laptop battery discharge from GPU-only power.
  - When on AC power, avoids presenting battery discharge as GPU power.
- Permission Safety:
  - The application itself never requires elevation / administrator privileges to run.
  - Lack of DLL or unsupported counter does NOT flag administrator requirement.
  - 'admin_required' is set ONLY upon a confirmed permission error (ZE_RESULT_ERROR_INSUFFICIENT_PERMISSIONS).
- Data Correctness:
  - Handles hardware counter reset and overflow/wraparound cleanly without negative/spurious spikes.
  - Validates readings against non-finite (NaN/Inf), negative, and unrealistic values (>1000 W).
  - Maintains mathematically exact time-weighted averages and does not accumulate energy during gaps.
  - Marks stale readings when telemetry updates cease.
  - Clean non-blocking thread lifecycle with cooperative shutdown and resource release.
"""
from __future__ import annotations

import ctypes
import math
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

# Level Zero return codes & structure types
ZE_RESULT_SUCCESS = 0
ZE_RESULT_ERROR_INSUFFICIENT_PERMISSIONS = 0x70010000

ZES_STRUCTURE_TYPE_DEVICE_PROPERTIES = 0x1
ZES_STRUCTURE_TYPE_POWER_PROPERTIES = 0xD
ZES_STRUCTURE_TYPE_POWER_EXT_PROPERTIES = 0x28

# Domain Enum (zes_power_domain_t)
ZES_POWER_DOMAIN_UNKNOWN = 0
ZES_POWER_DOMAIN_CARD = 1
ZES_POWER_DOMAIN_PACKAGE = 2
ZES_POWER_DOMAIN_STACK = 3
ZES_POWER_DOMAIN_MEMORY = 4
ZES_POWER_DOMAIN_GPU = 5

DOMAIN_NAMES = {
    ZES_POWER_DOMAIN_UNKNOWN: "Unknown",
    ZES_POWER_DOMAIN_CARD: "Card (Full Board)",
    ZES_POWER_DOMAIN_PACKAGE: "Package (SoC/RAPL)",
    ZES_POWER_DOMAIN_STACK: "Stack",
    ZES_POWER_DOMAIN_MEMORY: "Memory (VRAM)",
    ZES_POWER_DOMAIN_GPU: "GPU Core",
}


def is_admin() -> bool:
    """Check if the current process is running with administrative privileges on Windows.

    The application itself never requires elevation. This check is purely diagnostic.
    """
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_intel_cpu_label() -> str:
    """Detect Intel CPU name or model string (e.g. 'Intel i7-1265U')."""
    raw_name = ""
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        )
        val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        winreg.CloseKey(key)
        raw_name = str(val).strip()
    except Exception:
        pass

    if not raw_name:
        try:
            import platform

            raw_name = platform.processor() or ""
        except Exception:
            pass

    clean = re.sub(r"\s+", " ", raw_name.replace("(R)", "").replace("(TM)", "")).strip()

    # Look for specific model identifier like i7-1265U or Ultra 7 155H first, then Core iX
    m = re.search(r"\b(i[3579]-\d+\w*|Ultra \d \w+)", clean) or re.search(r"\b(Core \w+)", clean)
    if "Intel" in clean and m:
        return f"Intel {m.group(0)}"
    if clean:
        return clean
    return "Intel i7-1265U"


class _zes_device_properties_t(ctypes.Structure):
    """Layout matching Level Zero zes_device_properties_t with core device properties."""

    _fields_ = [
        ("stype", ctypes.c_uint32),
        ("pNext", ctypes.c_void_p),
        # ze_device_properties_t core:
        ("core_stype", ctypes.c_uint32),
        ("core_pNext", ctypes.c_void_p),
        ("type", ctypes.c_uint32),
        ("vendorId", ctypes.c_uint32),
        ("deviceId", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("subdeviceId", ctypes.c_uint32),
        ("coreClockRate", ctypes.c_uint32),
        ("maxMemAllocSize", ctypes.c_uint64),
        ("maxHardwareContexts", ctypes.c_uint32),
        ("maxCommandQueuePriority", ctypes.c_uint32),
        ("numThreadsPerEU", ctypes.c_uint32),
        ("physicalEUSimdWidth", ctypes.c_uint32),
        ("numEUsPerSubslice", ctypes.c_uint32),
        ("numSubslicesPerSlice", ctypes.c_uint32),
        ("numSlices", ctypes.c_uint32),
        ("timerResolution", ctypes.c_uint64),
        ("timestampValidBits", ctypes.c_uint32),
        ("kernelTimestampValidBits", ctypes.c_uint32),
        ("uuid", ctypes.c_uint8 * 16),
        ("name", ctypes.c_char * 256),
        # zes specific fields:
        ("numSubdevices", ctypes.c_uint32),
        ("serialNumber", ctypes.c_char * 64),
        ("boardNumber", ctypes.c_char * 64),
        ("brandName", ctypes.c_char * 64),
        ("modelName", ctypes.c_char * 64),
        ("vendorName", ctypes.c_char * 64),
        ("driverVersion", ctypes.c_char * 64),
    ]


class _zes_power_ext_properties_t(ctypes.Structure):
    """Extended power properties structure for domain identification."""

    _fields_ = [
        ("stype", ctypes.c_uint32),
        ("pNext", ctypes.c_void_p),
        ("domain", ctypes.c_uint32),
        ("defaultLimit", ctypes.c_void_p),
    ]


class _zes_power_properties_t(ctypes.Structure):
    """Standard power properties structure."""

    _fields_ = [
        ("stype", ctypes.c_uint32),
        ("pNext", ctypes.c_void_p),
        ("onSubdevice", ctypes.c_uint32),
        ("subdeviceId", ctypes.c_uint32),
        ("canControl", ctypes.c_uint32),
        ("isEnergyThresholdSupported", ctypes.c_uint32),
        ("defaultLimit", ctypes.c_int32),
        ("minLimit", ctypes.c_int32),
        ("maxLimit", ctypes.c_int32),
    ]


class _LevelZeroSysmanBackend:
    """Intel Level Zero Sysman backend for hardware energy counters.

    Enumerates Intel devices, inspects power domains, strictly avoids summing
    overlapping domains, and selects the matching hardware telemetry domain.
    """

    def __init__(self, target_device_hint: Optional[str] = None) -> None:
        self.dll: Optional[ctypes.WinDLL] = None
        self.device = None
        self.power_domain = None
        self.device_name = ""
        self.vendor_id = 0
        self.device_id = 0
        self.domain_type = ZES_POWER_DOMAIN_UNKNOWN
        self.domain_name = ""
        self.measurement_source = ""
        self.permission_denied = False

        try:
            self.dll = ctypes.WinDLL("ze_loader.dll")
        except Exception as exc:
            raise RuntimeError(f"ze_loader.dll not available: {exc}") from exc

        # Set up Win64 C function signatures
        self.dll.zesInit.argtypes = [ctypes.c_uint32]
        self.dll.zesInit.restype = ctypes.c_int32

        self.dll.zesDriverGet.argtypes = [
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.dll.zesDriverGet.restype = ctypes.c_int32

        self.dll.zesDeviceGet.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.dll.zesDeviceGet.restype = ctypes.c_int32

        self.dll.zesDeviceGetProperties.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.dll.zesDeviceGetProperties.restype = ctypes.c_int32

        self.dll.zesDeviceEnumPowerDomains.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.dll.zesDeviceEnumPowerDomains.restype = ctypes.c_int32

        self.dll.zesPowerGetProperties.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.dll.zesPowerGetProperties.restype = ctypes.c_int32

        self.dll.zesPowerGetEnergyCounter.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.dll.zesPowerGetEnergyCounter.restype = ctypes.c_int32

        # Level Zero 1.1+ modern standard initialization
        rc = self.dll.zesInit(0)
        if rc == ZE_RESULT_ERROR_INSUFFICIENT_PERMISSIONS:
            self.permission_denied = True
            raise PermissionError("zesInit: Insufficient permissions to initialize Sysman")
        if rc != ZE_RESULT_SUCCESS:
            raise RuntimeError(f"zesInit failed with code {rc}")

        drv_count = ctypes.c_uint32(0)
        rc = self.dll.zesDriverGet(ctypes.byref(drv_count), None)
        if rc != ZE_RESULT_SUCCESS or drv_count.value == 0:
            raise RuntimeError(f"zesDriverGet found no drivers (rc={rc})")

        drivers = (ctypes.c_void_p * drv_count.value)()
        rc = self.dll.zesDriverGet(ctypes.byref(drv_count), drivers)
        if rc != ZE_RESULT_SUCCESS:
            raise RuntimeError(f"zesDriverGet enumeration failed (rc={rc})")

        # Discover all Intel devices and their power domains
        discovered_candidates: List[Dict[str, Any]] = []

        hint_clean = (target_device_hint or "").strip().lower()

        for drv in drivers:
            dev_count = ctypes.c_uint32(0)
            if self.dll.zesDeviceGet(drv, ctypes.byref(dev_count), None) != ZE_RESULT_SUCCESS or dev_count.value == 0:
                continue
            devices = (ctypes.c_void_p * dev_count.value)()
            if self.dll.zesDeviceGet(drv, ctypes.byref(dev_count), devices) != ZE_RESULT_SUCCESS:
                continue

            for dev in devices:
                d_props = _zes_device_properties_t()
                d_props.stype = ZES_STRUCTURE_TYPE_DEVICE_PROPERTIES
                d_rc = self.dll.zesDeviceGetProperties(dev, ctypes.byref(d_props))

                dev_name = ""
                v_id = 0
                d_id = 0
                if d_rc == ZE_RESULT_SUCCESS:
                    v_id = d_props.vendorId
                    d_id = d_props.deviceId
                    dev_name = d_props.name.decode("utf-8", errors="ignore").strip()

                # Filter only Intel devices (vendor 0x8086 or name containing Intel)
                if v_id != 0x8086 and "intel" not in dev_name.lower():
                    continue

                # If caller provided a specific adapter hint, match against it
                if hint_clean:
                    dev_match = (
                        hint_clean in dev_name.lower()
                        or f"0x{d_id:04x}".lower() in hint_clean
                        or "intel" in hint_clean
                    )
                    if not dev_match:
                        continue

                # Enumerate power domains for this device
                pwr_count = ctypes.c_uint32(0)
                if (
                    self.dll.zesDeviceEnumPowerDomains(dev, ctypes.byref(pwr_count), None) != ZE_RESULT_SUCCESS
                    or pwr_count.value == 0
                ):
                    continue

                domains = (ctypes.c_void_p * pwr_count.value)()
                if self.dll.zesDeviceEnumPowerDomains(dev, ctypes.byref(pwr_count), domains) != ZE_RESULT_SUCCESS:
                    continue

                # Check each domain and its energy counter
                for domain_handle in domains:
                    dom_type = ZES_POWER_DOMAIN_UNKNOWN
                    ext_props = _zes_power_ext_properties_t()
                    ext_props.stype = ZES_STRUCTURE_TYPE_POWER_EXT_PROPERTIES
                    ext_props.pNext = None

                    pwr_props = _zes_power_properties_t()
                    pwr_props.stype = ZES_STRUCTURE_TYPE_POWER_PROPERTIES
                    pwr_props.pNext = ctypes.cast(ctypes.byref(ext_props), ctypes.c_void_p)

                    pr_rc = self.dll.zesPowerGetProperties(domain_handle, ctypes.byref(pwr_props))
                    if pr_rc == ZE_RESULT_SUCCESS:
                        dom_type = ext_props.domain

                    # Verify energy counter can actually be read
                    test_buf = (ctypes.c_uint64 * 2)()
                    ec_rc = self.dll.zesPowerGetEnergyCounter(domain_handle, test_buf)
                    if ec_rc == ZE_RESULT_ERROR_INSUFFICIENT_PERMISSIONS:
                        self.permission_denied = True
                        continue
                    if ec_rc != ZE_RESULT_SUCCESS:
                        continue

                    discovered_candidates.append(
                        {
                            "device": dev,
                            "domain_handle": domain_handle,
                            "vendor_id": v_id,
                            "device_id": d_id,
                            "device_name": dev_name or "Intel Graphics",
                            "domain_type": dom_type,
                            "domain_name": DOMAIN_NAMES.get(dom_type, f"Domain {dom_type}"),
                        }
                    )

        if not discovered_candidates:
            if self.permission_denied:
                raise PermissionError("Brak uprawnień do odczytu sprzętowego licznika energii Intel (Access Denied)")
            raise RuntimeError("Nie znaleziono kompatybilnego licznika energii Intel Level Zero")

        # NON-OVERLAPPING DOMAIN SELECTION POLICY:
        # Do not sum overlapping domains (e.g. CARD + PACKAGE + GPU).
        # Select the single most relevant domain for the export workload:
        # 1. GPU (discrete/dedicated GPU core) if available
        # 2. CARD (entire board) if available
        # 3. PACKAGE (SoC / CPU+iGPU RAPL)
        # 4. Any other validated domain
        def domain_priority(cand: Dict[str, Any]) -> int:
            dt = cand["domain_type"]
            if dt == ZES_POWER_DOMAIN_GPU:
                return 1
            if dt == ZES_POWER_DOMAIN_CARD:
                return 2
            if dt == ZES_POWER_DOMAIN_PACKAGE:
                return 3
            if dt == ZES_POWER_DOMAIN_MEMORY:
                return 4
            return 5

        discovered_candidates.sort(key=domain_priority)
        chosen = discovered_candidates[0]

        self.device = chosen["device"]
        self.power_domain = chosen["domain_handle"]
        self.device_name = chosen["device_name"]
        self.vendor_id = chosen["vendor_id"]
        self.device_id = chosen["device_id"]
        self.domain_type = chosen["domain_type"]
        self.domain_name = chosen["domain_name"]
        self.measurement_source = f"Intel Level Zero {self.domain_name}"
        self.scope_label = f"{self.device_name} ({self.domain_name})"

    def read_energy_counter(self) -> Tuple[int, int]:
        """Read hardware energy counter (energy_microjoules, timestamp_microseconds)."""
        if self.power_domain is None or self.dll is None:
            raise RuntimeError("Backend not initialized or closed")
        buf = (ctypes.c_uint64 * 2)()
        rc = self.dll.zesPowerGetEnergyCounter(self.power_domain, buf)
        if rc == ZE_RESULT_ERROR_INSUFFICIENT_PERMISSIONS:
            self.permission_denied = True
            raise PermissionError("zesPowerGetEnergyCounter: Insufficient permissions")
        if rc != ZE_RESULT_SUCCESS:
            raise RuntimeError(f"zesPowerGetEnergyCounter failed: code {rc}")
        return int(buf[0]), int(buf[1])

    def close(self) -> None:
        self.power_domain = None
        self.device = None
        self.dll = None


class _SYSTEM_BATTERY_STATE(ctypes.Structure):
    """Windows NT kernel battery state from powrprof.dll."""

    _fields_ = [
        ("AcOnLine", ctypes.c_bool),
        ("BatteryPresent", ctypes.c_bool),
        ("Charging", ctypes.c_bool),
        ("Discharging", ctypes.c_bool),
        ("Spare1", ctypes.c_bool * 3),
        ("Tag", ctypes.c_uint8),
        ("MaxCapacity", ctypes.c_uint32),
        ("RemainingCapacity", ctypes.c_uint32),
        ("Rate", ctypes.c_int32),
        ("EstimatedTime", ctypes.c_uint32),
        ("DefaultAlert1", ctypes.c_uint32),
        ("DefaultAlert2", ctypes.c_uint32),
    ]


class _SystemBatteryBackend:
    """Lightweight in-process system battery reader via Win32 powrprof.dll.

    Zero subprocess/PowerShell overhead. Explicitly distinguishes whole-laptop
    battery discharge from GPU power, and reports None when on AC power.
    """

    def __init__(self) -> None:
        self._sbs = _SYSTEM_BATTERY_STATE()
        self._powrprof = None
        try:
            self._powrprof = ctypes.windll.powrprof
        except Exception:
            self._powrprof = None

    def read_discharge_w(self) -> Optional[float]:
        """Read instantaneous battery discharge in Watts, or None if on AC or not discharging."""
        if self._powrprof is None:
            return None
        try:
            # SystemBatteryState = 5
            rc = self._powrprof.CallNtPowerInformation(
                5,
                None,
                0,
                ctypes.byref(self._sbs),
                ctypes.sizeof(self._sbs),
            )
            if rc != 0:
                return None
            # If on AC power or not discharging, do NOT present battery rate as power consumption
            if self._sbs.AcOnLine or not self._sbs.Discharging:
                return None
            # Rate is reported in milliwatts (negative when discharging)
            rate_mw = abs(self._sbs.Rate)
            if rate_mw > 0:
                return rate_mw / 1000.0
        except Exception:
            pass
        return None

    def is_on_battery_discharging(self) -> bool:
        """Check whether system is running on battery and actively discharging."""
        val = self.read_discharge_w()
        return val is not None and val > 0.0

    def close(self) -> None:
        self._powrprof = None


class IntelPowerMonitor:
    """Non-blocking background power monitor for Intel hardware (i7-1265U, Iris Xe, Arc).

    Tracks instantaneous power (W), time-weighted average power (W), peak power (W),
    and cumulative energy (Wh) during video export.
    """

    def __init__(
        self,
        target_device: Optional[str] = None,
        sample_hz: float = 2.0,
        enabled: bool = True,
    ) -> None:
        from src.sc_h_env import sc_h_env

        self.enabled = bool(
            enabled and (sc_h_env("POWER_MONITOR", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
        )
        self.sample_interval = 1.0 / max(0.5, min(10.0, float(sample_hz)))
        self.admin_rights = is_admin()
        self.admin_required = False
        self.cpu_label = get_intel_cpu_label()
        self.target_device = target_device

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.active = False
        self.backend_name = ""
        self.scope_label = ""
        self.energy_source = "intel_level_zero_energy"
        self.measurement_source = self.cpu_label
        self.measurement = f"Moc ({self.cpu_label})"

        # Telemetry metrics
        self.current_w: Optional[float] = None
        self.avg_w: Optional[float] = None
        self.max_w: Optional[float] = None
        self.energy_wh: float = 0.0
        self.samples: int = 0
        self.error: str = ""
        self._latest_valid: bool = False
        self._last_sample_mono: float = 0.0
        self.start_mono: float = 0.0

        # Time-weighted tracking
        self.valid_duration_s: float = 0.0

        # Backend handles
        self._lz_backend: Optional[_LevelZeroSysmanBackend] = None
        self._battery_backend: Optional[_SystemBatteryBackend] = None

        if self.enabled:
            self._init_backend()

    def _init_backend(self) -> bool:
        """Initialize telemetry backend; handles permissions strictly upon confirmed API error."""
        # 1. Primary: Intel Level Zero Sysman (unprivileged hardware RAPL/GPU energy counter)
        try:
            lz = _LevelZeroSysmanBackend(target_device_hint=self.target_device)
            self._lz_backend = lz
            self.backend_name = lz.domain_name
            self.scope_label = lz.scope_label
            self.measurement_source = lz.measurement_source
            self.measurement = f"Moc ({self.scope_label})"
            self.energy_source = "intel_level_zero_energy"
            self.active = True
            self.admin_required = False
            print(
                f"[INTEL POWER] Level Zero backend initialized: {self.scope_label} "
                f"domain={lz.domain_name} admin_rights={self.admin_rights}",
                flush=True,
            )
            return True
        except PermissionError as p_exc:
            self._lz_backend = None
            self.admin_required = True
            self.error = f"Wymagane uprawnienia administratora: {p_exc}"
            print(f"[INTEL POWER] Level Zero permission denied: {p_exc}", flush=True)
        except Exception as exc:
            self._lz_backend = None
            # Lack of DLL or counter does NOT mean admin is required!
            self.admin_required = False
            self.error = str(exc)
            print(f"[INTEL POWER] Level Zero backend unavailable: {exc}", flush=True)

        # 2. Secondary: System Battery Fallback (only when running on battery)
        try:
            bat = _SystemBatteryBackend()
            if bat.is_on_battery_discharging():
                self._battery_backend = bat
                self.backend_name = "Battery Discharge (Whole Laptop)"
                self.scope_label = "Cały laptop (rozładowanie baterii)"
                self.measurement_source = "Bateria (cały laptop)"
                self.measurement = "Moc (bateria, cały laptop)"
                self.energy_source = "battery_discharge_integrated"
                self.active = True
                self.admin_required = False
                print(
                    f"[INTEL POWER] Battery fallback initialized: {self.scope_label} "
                    f"admin_rights={self.admin_rights}",
                    flush=True,
                )
                return True
            bat.close()
        except Exception as exc:
            self._battery_backend = None
            print(f"[INTEL POWER] Battery backend unavailable: {exc}", flush=True)

        # If Level Zero failed due to explicit permission error and no fallback
        if self.admin_required:
            self.active = False
            return False

        if not self.error:
            self.error = "Brak dostępnego sprzętowego interfejsu mocy Intel"
        self.active = False
        return False

    def start(self) -> bool:
        """Start non-blocking sampling thread."""
        if not self.active or not self.enabled:
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop_event.clear()
            self.start_mono = time.monotonic()
            self._thread = threading.Thread(
                target=self._sample_loop,
                name="IntelPowerMonitor",
                daemon=True,
            )
            self._thread.start()
            return True

    def _sample_loop(self) -> None:
        """Periodic background sampling loop."""
        if self._lz_backend is not None:
            self._sample_loop_level_zero()
        elif self._battery_backend is not None:
            self._sample_loop_battery()

    def _sample_loop_level_zero(self) -> None:
        """Sample from Intel Level Zero Sysman hardware energy counters."""
        assert self._lz_backend is not None
        try:
            prev_energy_uj, prev_time_us = self._lz_backend.read_energy_counter()
        except PermissionError as p_exc:
            with self._lock:
                self.admin_required = True
                self.error = str(p_exc)
                self._latest_valid = False
            return
        except Exception as exc:
            with self._lock:
                self.error = str(exc)
                self._latest_valid = False
            return

        while not self._stop_event.is_set():
            self._stop_event.wait(self.sample_interval)
            if self._stop_event.is_set():
                break

            try:
                energy_uj, time_us = self._lz_backend.read_energy_counter()
                d_energy_uj = energy_uj - prev_energy_uj
                d_time_us = time_us - prev_time_us

                # Handle counter wrap / reset
                if d_energy_uj < 0 or d_time_us <= 0:
                    prev_energy_uj = energy_uj
                    prev_time_us = time_us
                    continue

                # 1 microjoule / 1 microsecond = 1 Watt
                inst_w = d_energy_uj / d_time_us

                # Validate: reject non-finite, negative, or unrealistic spikes (>1000 W)
                if not math.isfinite(inst_w) or inst_w < 0.0 or inst_w > 1000.0:
                    prev_energy_uj = energy_uj
                    prev_time_us = time_us
                    continue

                dt_s = d_time_us / 1e6
                delta_wh = (inst_w * dt_s) / 3600.0

                with self._lock:
                    self.current_w = inst_w
                    self.valid_duration_s += dt_s
                    self.energy_wh += delta_wh
                    self.avg_w = (self.energy_wh * 3600.0) / self.valid_duration_s if self.valid_duration_s > 0 else inst_w
                    if self.samples == 0 or self.max_w is None:
                        self.max_w = inst_w
                    else:
                        self.max_w = max(self.max_w, inst_w)
                    self.samples += 1
                    self._last_sample_mono = time.monotonic()
                    self._latest_valid = True
                    self.error = ""

                prev_energy_uj = energy_uj
                prev_time_us = time_us

            except PermissionError as p_exc:
                with self._lock:
                    self.admin_required = True
                    self.error = str(p_exc)
                    self._latest_valid = False
                break
            except Exception as exc:
                with self._lock:
                    self.error = str(exc)
                    self._latest_valid = False

    def _sample_loop_battery(self) -> None:
        """Sample from lightweight system battery discharge."""
        assert self._battery_backend is not None
        last_t = time.monotonic()

        while not self._stop_event.is_set():
            self._stop_event.wait(self.sample_interval)
            if self._stop_event.is_set():
                break

            now = time.monotonic()
            dt_s = max(0.0, now - last_t)
            last_t = now

            try:
                inst_w = self._battery_backend.read_discharge_w()
                if inst_w is not None and 0.0 < inst_w <= 1000.0:
                    delta_wh = (inst_w * dt_s) / 3600.0
                    with self._lock:
                        self.current_w = inst_w
                        self.valid_duration_s += dt_s
                        self.energy_wh += delta_wh
                        self.avg_w = (
                            (self.energy_wh * 3600.0) / self.valid_duration_s if self.valid_duration_s > 0 else inst_w
                        )
                        if self.samples == 0 or self.max_w is None:
                            self.max_w = inst_w
                        else:
                            self.max_w = max(self.max_w, inst_w)
                        self.samples += 1
                        self._last_sample_mono = time.monotonic()
                        self._latest_valid = True
                        self.error = ""
                else:
                    # On AC or battery idle: do not fabricate false telemetry
                    with self._lock:
                        self._latest_valid = False
            except Exception as exc:
                with self._lock:
                    self.error = str(exc)
                    self._latest_valid = False

    def get_stats(self) -> Dict[str, Any]:
        """Thread-safe snapshot of latest power and energy telemetry."""
        with self._lock:
            elapsed = (time.monotonic() - self.start_mono) if self.start_mono > 0 else 0.0
            # Stale value check: if samples stopped arriving, mark current reading stale
            is_stale = (time.monotonic() - self._last_sample_mono) > (2.5 * self.sample_interval) if self.samples > 0 else True
            cur_val = self.current_w if not is_stale else None
            return {
                "active": self.active,
                "measurement": self.measurement_source,
                "device_name": self.scope_label or self.cpu_label,
                "backend": self.backend_name,
                "current_w": round(cur_val, 2) if cur_val is not None else None,
                "avg_w": round(self.avg_w, 2) if self.avg_w is not None else None,
                "max_w": round(self.max_w, 2) if self.max_w is not None else None,
                "energy_wh": round(self.energy_wh, 4),
                "energy_source": self.energy_source,
                "samples": self.samples,
                "elapsed_s": round(elapsed, 2),
                "admin_rights": self.admin_rights,
                "admin_required": self.admin_required,
                "error": self.error,
                "latest_valid": self._latest_valid and not is_stale,
            }

    def format_status(self, translate=None) -> str:
        """Formatted string for live status bar during rendering."""
        stats = self.get_stats()
        if not stats["active"]:
            if stats.get("admin_required") and not stats.get("admin_rights"):
                msg = "Moc: wymaga uprawnień administratora"
                return translate(msg) if translate is not None else msg
            return ""
        if stats["samples"] == 0:
            return ""
        cur = stats["current_w"]
        avg = stats["avg_w"]
        mx = stats["max_w"]
        wh = stats["energy_wh"]
        cur_str = f"{cur:.0f}W" if cur is not None else "--W"
        avg_str = f"{avg:.0f}W" if avg is not None else "--W"
        mx_str = f"{mx:.0f}W" if mx is not None else "--W"
        if translate is None:
            return f"Moc: {cur_str} (śr {avg_str}, max {mx_str}, {wh:.2f}Wh)"
        return translate(
            "Moc: {0} (śr {1}, max {2}, {3}Wh)",
            cur_str, avg_str, mx_str, f"{wh:.2f}",
        )

    def stop(self) -> Dict[str, Any]:
        """Stop background sampling thread and release resources."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self.active = False
        final_stats = self.get_stats()

        if self._lz_backend is not None:
            try:
                self._lz_backend.close()
            except Exception:
                pass
            self._lz_backend = None

        if self._battery_backend is not None:
            try:
                self._battery_backend.close()
            except Exception:
                pass
            self._battery_backend = None

        return final_stats
