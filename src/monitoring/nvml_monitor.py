"""NVML GPU Power and Energy Monitor for NVIDIA GPUs.

Queries instantaneous power via NVML (nvmlDeviceGetPowerUsage) in milliwatts,
computes a time-weighted average and peak, and uses the NVML energy counter
when available, falling back to trapezoidal integration in Watt-hours (Wh).

Non-blocking background thread: export pipeline execution is never blocked.
Unambiguous GPU identification: matches DXGI adapter name / PCI Bus ID.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import byref, c_char, c_char_p, c_uint, create_string_buffer, Structure
from typing import Any, Optional


class _NvmlPciInfo(Structure):
    _fields_ = [
        ("busIdLegacy", c_char * 16),
        ("domain", c_uint),
        ("bus", c_uint),
        ("device", c_uint),
        ("pciDeviceId", c_uint),
        ("pciSubSystemId", c_uint),
        ("busId", c_char * 32),
    ]


class NvmlPowerMonitor:
    """Non-blocking background thread sampling NVIDIA GPU power consumption."""

    def __init__(
        self,
        target_gpu_name: Optional[str] = None,
        target_pci_bus: Optional[str] = None,
        sample_hz: float = 5.0,
        enabled: bool = True,
    ) -> None:
        from src.sc_h_env import sc_h_env

        self.enabled = bool(enabled and (sc_h_env("POWER_MONITOR", "1") or "1").strip() != "0")
        self.sample_interval = 1.0 / max(0.5, float(sample_hz))
        self.target_gpu_name = (target_gpu_name or "").strip().lower()
        self.target_pci_bus = (target_pci_bus or "").strip().lower()

        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._nvml: Optional[ctypes.WinDLL] = None
        self._device_handle = None
        self.gpu_name = ""
        self.pci_bus_id = ""

        # Metrics
        self.current_w: float = 0.0
        self.avg_w: float = 0.0
        self.max_w: float = 0.0
        self.energy_wh: float = 0.0
        self.samples: int = 0
        self.start_mono: float = 0.0
        self.last_sample_mono: float = 0.0
        self.active: bool = False
        self._integrated_ws = 0.0
        self._sampled_s = 0.0
        self._energy_start_mj: Optional[int] = None
        self.energy_source = "integrated_power"

        if self.enabled:
            self._init_nvml()

    def _init_nvml(self) -> bool:
        try:
            self._nvml = ctypes.WinDLL("nvml.dll")
            rc = self._nvml.nvmlInit_v2()
            if rc != 0:
                self._nvml = None
                return False

            count = c_uint()
            rc = self._nvml.nvmlDeviceGetCount_v2(byref(count))
            if rc != 0 or count.value == 0:
                return False

            candidates = []

            for i in range(count.value):
                h = ctypes.c_void_p()
                if self._nvml.nvmlDeviceGetHandleByIndex_v2(i, byref(h)) != 0:
                    continue
                name_buf = create_string_buffer(64)
                self._nvml.nvmlDeviceGetName(h, name_buf, 64)
                dev_name = name_buf.value.decode("utf-8", "replace")

                pci = _NvmlPciInfo()
                self._nvml.nvmlDeviceGetPciInfo_v3(h, byref(pci))
                dev_bus = pci.busId.decode("utf-8", "replace")

                if self.target_pci_bus:
                    matches = self.target_pci_bus == dev_bus.lower()
                elif self.target_gpu_name:
                    matches = self.target_gpu_name == dev_name.lower()
                else:
                    matches = True
                if matches:
                    candidates.append((h, dev_name, dev_bus))

            # An ambiguous or unmatched identity must never silently select index 0.
            if len(candidates) == 1:
                self._device_handle, self.gpu_name, self.pci_bus_id = candidates[0]
                self.active = True
                return True

        except Exception as exc:
            # Non-critical: system without NVML or driver error
            self._nvml = None
            self.active = False
            return False

        return False

    def start(self) -> bool:
        if not self.active or self._device_handle is None or self._nvml is None:
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop_event.clear()
            self.start_mono = time.monotonic()
            self.last_sample_mono = self.start_mono
            self._thread = threading.Thread(target=self._sample_loop, name="NvmlPowerMonitor", daemon=True)
            self._thread.start()
            return True

    def _sample_loop(self) -> None:
        power_mw = c_uint()
        while not self._stop_event.is_set():
            t_now = time.monotonic()
            rc = self._nvml.nvmlDeviceGetPowerUsage(self._device_handle, byref(power_mw))
            if rc == 0:
                p_w = power_mw.value / 1000.0
                energy_mj = ctypes.c_ulonglong()
                try:
                    energy_ok = self._nvml.nvmlDeviceGetTotalEnergyConsumption(
                        self._device_handle, byref(energy_mj)) == 0
                except (AttributeError, OSError):
                    energy_ok = False
                with self._lock:
                    if self.samples == 0:
                        self.max_w = p_w
                        self.avg_w = p_w
                        if energy_ok:
                            self._energy_start_mj = energy_mj.value
                    else:
                        if p_w > self.max_w:
                            self.max_w = p_w
                        dt = max(0.0, t_now - self.last_sample_mono)
                        self._integrated_ws += (self.current_w + p_w) * 0.5 * dt
                        self._sampled_s += dt
                        if self._sampled_s:
                            self.avg_w = self._integrated_ws / self._sampled_s
                        if energy_ok and self._energy_start_mj is not None and energy_mj.value >= self._energy_start_mj:
                            self.energy_wh = (energy_mj.value - self._energy_start_mj) / 3600000.0
                            self.energy_source = "nvml_total_energy"
                        else:
                            self._energy_start_mj = None
                            self.energy_wh = self._integrated_ws / 3600.0
                            self.energy_source = "integrated_power"
                    self.current_w = p_w
                    self.samples += 1
                    self.last_sample_mono = t_now

            self._stop_event.wait(self.sample_interval)

    def get_stats(self) -> dict[str, Any]:
        """Thread-safe snapshot of latest power and energy statistics."""
        with self._lock:
            elapsed = (time.monotonic() - self.start_mono) if self.start_mono > 0 else 0.0
            return {
                "active": self.active,
                "gpu_name": self.gpu_name,
                "pci_bus_id": self.pci_bus_id,
                "current_w": round(self.current_w, 2),
                "avg_w": round(self.avg_w, 2),
                "max_w": round(self.max_w, 2),
                "energy_wh": round(self.energy_wh, 4),
                "energy_source": self.energy_source,
                "samples": self.samples,
                "elapsed_s": round(elapsed, 2),
            }

    def format_status(self, translate=None) -> str:
        """Formatted string for status bar: e.g. 'Moc: 45W (śr 42W, max 68W, 0.12Wh)'."""
        stats = self.get_stats()
        if not stats["active"] or stats["samples"] == 0:
            return ""
        cur = stats["current_w"]
        avg = stats["avg_w"]
        mx = stats["max_w"]
        wh = stats["energy_wh"]
        if translate is None:
            return f"Moc: {cur:.0f}W (śr {avg:.0f}W, max {mx:.0f}W, {wh:.2f}Wh)"
        return translate(
            "Moc: {0}W (śr {1}W, max {2}W, {3}Wh)",
            f"{cur:.0f}", f"{avg:.0f}", f"{mx:.0f}", f"{wh:.2f}",
        )

    def stop(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        final_stats = self.get_stats()
        if self._nvml is not None:
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                pass
            self._nvml = None
        self.active = False
        return final_stats
