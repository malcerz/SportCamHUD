"""Wykrywanie parametrów i możliwości sprzętowych dla GUI SportCamHUD.

Dostarcza czytelnych informacji o:
- systemie operacyjnym
- procesorze (CPU) i liczbie wątków
- pamięci RAM
- kartach graficznych (GPU)
- aktywnym akceleratorze podglądu
- obsługiwanych koderach sprzętowych (AMD, NVIDIA, Intel, CPU)
- obsługiwanych dekoderach sprzętowych (H.264, HEVC, AV1)
- maksymalnych rozdzielczościach kodowania/dekodowania
"""

from __future__ import annotations

import os
import platform
import subprocess
from dataclasses import dataclass, field
from typing import Any, Optional

from src.gui.qt.i18n import tr, tr_text


@dataclass
class HardwareCapabilitiesInfo:
    os_name: str = tr("Nieznany")
    cpu_name: str = tr("Nieznany CPU")
    cpu_threads: str = tr("Nieznane")
    ram_total: str = tr("Nieznana")
    gpus: list[str] = field(default_factory=list)
    active_preview: str = "Auto"
    enc_amd: str = tr("Nieznane")
    enc_nvidia: str = tr("Nieznane")
    enc_intel: str = tr("Nieznane")
    enc_cpu: str = tr("Dostępne (libx264 / libx265)")
    dec_h264: str = tr("Dostępne (sprzętowe)")
    dec_hevc: str = tr("Dostępne (sprzętowe)")
    dec_av1: str = tr("Dostępne (wg runtime)")
    max_decode: str = tr("Do 8K (wg runtime)")
    max_encode: str = tr("Wg sterownika / runtime")


_CACHED_HW_INFO: Optional[HardwareCapabilitiesInfo] = None


def _get_ram_string() -> str:
    try:
        import ctypes
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            gb = stat.ullTotalPhys / (1024 ** 3)
            return f"{gb:.1f} GB"
    except Exception:
        pass
    return tr("Nieznana")


def _get_cpu_info() -> tuple[str, str]:
    cpu_name = ""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        )
        name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        winreg.CloseKey(key)
        cpu_name = str(name).strip()
    except Exception:
        pass

    if not cpu_name:
        cpu_name = platform.processor() or tr("Nieznany procesor")

    threads = os.cpu_count() or 1
    threads_str = tr("{0} wątków", threads)
    return cpu_name, threads_str


_MS_BASIC_RENDER = (0x1414, 0x008C)
_DXGI_ADAPTER_FLAG_SOFTWARE = 0x2


def _format_dxgi_driver_version(umd_version: int) -> str:
    if not umd_version:
        return ""
    return ".".join(str((umd_version >> shift) & 0xFFFF) for shift in (48, 32, 16, 0))


def _registry_driver_version_for_device(vendor_id: int, device_id: int, subsys_id: int, name: str) -> str:
    """Look up driver version only for an already-confirmed active DXGI device."""
    if os.name != "nt" or not vendor_id or not device_id:
        return ""
    ven_dev = f"ven_{vendor_id:04x}&dev_{device_id:04x}"
    subsys_tag = f"subsys_{subsys_id:08x}" if subsys_id else ""
    try:
        import winreg
        base_key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}",
        )
        try:
            fallback_ver = ""
            i = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(base_key, i)
                    i += 1
                    if not subkey_name.isdigit():
                        continue
                    sub = winreg.OpenKey(base_key, subkey_name)
                    try:
                        pnp, _ = winreg.QueryValueEx(sub, "MatchingDeviceId")
                        pnp_low = str(pnp).lower()
                        if ven_dev not in pnp_low:
                            continue
                        ver, _ = winreg.QueryValueEx(sub, "DriverVersion")
                        ver_str = str(ver).strip()
                        if not ver_str:
                            continue
                        if subsys_tag and subsys_tag in pnp_low:
                            return ver_str
                        try:
                            desc, _ = winreg.QueryValueEx(sub, "DriverDesc")
                            if str(desc).strip().casefold() == name.strip().casefold():
                                fallback_ver = ver_str
                        except OSError:
                            if not fallback_ver:
                                fallback_ver = ver_str
                    except OSError:
                        pass
                    finally:
                        winreg.CloseKey(sub)
                except OSError:
                    break
            return fallback_ver
        finally:
            winreg.CloseKey(base_key)
    except Exception:
        return ""


def _enumerate_dxgi_physical_gpus() -> list[dict[str, Any]]:
    """Enumerate genuinely present physical GPU adapters via DXGI (no stale registry entries)."""
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class _DXGI_ADAPTER_DESC1(ctypes.Structure):
            _fields_ = [
                ("Description", wintypes.WCHAR * 128),
                ("VendorId", wintypes.UINT),
                ("DeviceId", wintypes.UINT),
                ("SubSysId", wintypes.UINT),
                ("Revision", wintypes.UINT),
                ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid_LowPart", wintypes.DWORD),
                ("AdapterLuid_HighPart", wintypes.LONG),
                ("Flags", wintypes.UINT),
            ]

        def _vtbl(obj: ctypes.c_void_p):
            return ctypes.cast(
                ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p)).contents,
                ctypes.POINTER(ctypes.c_void_p),
            )

        def _release(obj: ctypes.c_void_p | None) -> None:
            if obj and obj.value:
                try:
                    ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(_vtbl(obj)[2])(obj)
                except Exception:
                    pass

        dxgi = ctypes.WinDLL("dxgi.dll")
        iid_factory1 = _GUID(
            0x770AAE78, 0xF26F, 0x4DBA,
            (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87),
        )
        iid_dxgi_device = _GUID(
            0x54EC77FA, 0x1377, 0x44E6,
            (ctypes.c_ubyte * 8)(0x8C, 0x32, 0x88, 0xFD, 0x5F, 0x44, 0xC8, 0x4C),
        )

        create_factory = dxgi.CreateDXGIFactory1
        create_factory.argtypes = [ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        create_factory.restype = ctypes.c_long

        factory = ctypes.c_void_p()
        if create_factory(ctypes.byref(iid_factory1), ctypes.byref(factory)) < 0 or not factory.value:
            return []

        physical_by_key: dict[tuple, dict[str, Any]] = {}
        try:
            f_vtbl = _vtbl(factory)
            enum_adapters1 = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
            )(f_vtbl[12])

            idx = 0
            while True:
                adapter = ctypes.c_void_p()
                hr = enum_adapters1(factory, idx, ctypes.byref(adapter))
                idx += 1
                if hr < 0 or not adapter.value:
                    break
                try:
                    a_vtbl = _vtbl(adapter)
                    get_desc1 = ctypes.WINFUNCTYPE(
                        ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_DXGI_ADAPTER_DESC1)
                    )(a_vtbl[10])
                    desc = _DXGI_ADAPTER_DESC1()
                    if get_desc1(adapter, ctypes.byref(desc)) < 0:
                        continue

                    name = str(desc.Description).rstrip("\x00").strip()
                    vendor_id = int(desc.VendorId)
                    device_id = int(desc.DeviceId)
                    subsys_id = int(desc.SubSysId)
                    revision = int(desc.Revision)
                    vram = int(desc.DedicatedVideoMemory)
                    flags = int(desc.Flags)

                    if (flags & _DXGI_ADAPTER_FLAG_SOFTWARE) or (vendor_id, device_id) == _MS_BASIC_RENDER:
                        continue
                    if not name or "remote" in name.lower() or "basic" in name.lower():
                        continue

                    phys_key = (vendor_id, device_id, subsys_id, revision, name, vram)
                    if phys_key in physical_by_key:
                        continue

                    driver_version = ""
                    check_iface = ctypes.WINFUNCTYPE(
                        ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_int64)
                    )(a_vtbl[9])
                    umd = ctypes.c_int64(0)
                    if check_iface(adapter, ctypes.byref(iid_dxgi_device), ctypes.byref(umd)) >= 0 and umd.value:
                        driver_version = _format_dxgi_driver_version(int(umd.value))
                    if not driver_version:
                        driver_version = _registry_driver_version_for_device(vendor_id, device_id, subsys_id, name)

                    physical_by_key[phys_key] = {
                        "name": name,
                        "vendor_id": vendor_id,
                        "device_id": device_id,
                        "driver_version": driver_version,
                    }
                finally:
                    _release(adapter)
        finally:
            _release(factory)

        return list(physical_by_key.values())
    except Exception:
        return []


def _get_gpus() -> list[str]:
    seen: list[str] = []

    for gpu in _enumerate_dxgi_physical_gpus():
        name = gpu["name"]
        ver = gpu.get("driver_version") or ""
        drv = tr(" (sterownik {0})", ver) if ver and ver.lower() != "unknown" else ""
        seen.append(f"{name}{drv}")

    # Fallback when DXGI is unavailable (e.g. non-Windows or headless mock): probe active adapter only.
    if not seen:
        try:
            from src.ffmpeg.amd_capabilities import get_gpu_capabilities
            caps = get_gpu_capabilities()
            if caps and caps.adapter_name and caps.adapter_name != "Unknown":
                drv = tr(" (sterownik {0})", caps.driver_version) if caps.driver_version and caps.driver_version != "Unknown" else ""
                seen.append(f"{caps.adapter_name}{drv}")
        except Exception:
            pass

    if not seen:
        seen.append(tr("Wykrywanie automatyczne (DirectX / Vulkan)"))
    return seen


def get_hardware_info(force_refresh: bool = False) -> HardwareCapabilitiesInfo:
    """Zwraca spójny model informacji sprzętowych systemu."""
    global _CACHED_HW_INFO
    if _CACHED_HW_INFO is not None and not force_refresh:
        return _CACHED_HW_INFO

    info = HardwareCapabilitiesInfo()

    # OS
    info.os_name = tr("{0} {1} (kompilacja {2})", platform.system(), platform.release(), platform.version().split(".")[-1])

    # CPU & RAM
    info.cpu_name, info.cpu_threads = _get_cpu_info()
    info.ram_total = _get_ram_string()

    # GPU
    info.gpus = _get_gpus()

    # Aktywny podgląd
    try:
        from src.gui.qt.mpv_hwdec import detect_preview_vendor, vendor_label
        p_vendor = detect_preview_vendor()
        info.active_preview = f"{vendor_label(p_vendor)} (d3d11va/mpv)"
    except Exception:
        info.active_preview = "Auto (d3d11va)"

    # Enkodery (Canonical BackendCapabilities Source of Truth)
    try:
        from src.ffmpeg.backend_capabilities import query_backend_capabilities
        backend_caps = query_backend_capabilities(force_refresh=force_refresh)
        info.enc_amd = tr("Dostępne (AMF HEVC / H.264)") if backend_caps.amd_available else tr("Niedostępne")
        if backend_caps.nvidia_available:
            info.enc_nvidia = tr("Dostępne (NVENC: {0})", " / ".join(backend_caps.nvidia_codecs))
        else:
            info.enc_nvidia = tr("Niedostępne")
        info.enc_intel = tr_text(backend_caps.intel_reason) if backend_caps.intel_available else tr("Niedostępne")
        info.enc_cpu = tr_text(backend_caps.cpu_reason) if backend_caps.cpu_available else tr("Dostępne (libx265 / libx264)")
    except Exception:
        info.enc_amd = tr("Niedostępne")
        info.enc_nvidia = tr("Niedostępne")
        info.enc_intel = tr("Niedostępne")
        info.enc_cpu = tr("Dostępne (CPU)")

    # Dekodery
    try:
        from src.ffmpeg.amd_capabilities import get_gpu_capabilities
        caps = get_gpu_capabilities()
        if caps.hardware_decode_available:
            info.dec_h264 = tr("Dostępne (sprzętowe D3D11VA)")
            info.dec_hevc = tr("Dostępne (sprzętowe Main / Main10)")
            info.dec_av1 = tr("Dostępne (sprzętowe / dav1d)")
        else:
            info.dec_h264 = tr("Dostępne (D3D11VA / CPU)")
            info.dec_hevc = tr("Dostępne (D3D11VA / CPU)")
            info.dec_av1 = tr("Dostępne (dav1d)")

        # Maks. rozdzielczość
        info.max_decode = tr("Do 8K (7680×4320)")
        if caps.max_encode_width and caps.max_encode_height:
            info.max_encode = tr("Do {0}×{1} (AMF HEVC)", caps.max_encode_width, caps.max_encode_height)
        else:
            info.max_encode = tr("Do 4K / wg sterownika")
    except Exception:
        info.dec_h264 = tr("Dostępne (sprzętowe)")
        info.dec_hevc = tr("Dostępne (sprzętowe)")
        info.dec_av1 = tr("Dostępne (wg runtime)")
        info.max_decode = tr("Do 8K (wg runtime)")
        info.max_encode = tr("Wg sterownika / runtime")

    _CACHED_HW_INFO = info
    return info
