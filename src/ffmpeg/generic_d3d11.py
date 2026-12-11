"""ctypes binding of runtime/generic/bin/sc_h_d3d11_generic.dll (ABI 2).

Generic D3D11 is the vendor-neutral backend for GPUs without a dedicated
native backend.  This module owns:

* loading the DLL from ``runtime/generic/bin`` only (runtime separation),
* the DXGI adapter capability matrix,
* encoder selection by *real* probes: the encoder is opened on the selected
  adapter with the export's parameters and must emit a Main10 SPS when Main10
  is required.  A name present in FFmpeg is never taken as proof.

Diagnostic selection only (P0): nothing here is used by automatic backend
resolution.
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

ABI_VERSION = 2
DLL_NAME = "sc_h_d3d11_generic.dll"
FFMPEG_RUNTIME = ("avcodec-63.dll", "avformat-63.dll", "avutil-61.dll")
FFMPEG_PRELOAD_ORDER = ("avutil-61.dll", "swresample-7.dll", "swscale-10.dll", "avcodec-63.dll", "avformat-63.dll")
_NVENC_13_1_MIN_DRIVER_MAJOR = 610


class PascalRuntimeMissingError(FileNotFoundError):
    """Raised when Pascal / R580 hardware requires runtime/generic/bin_pascal and it is missing or incomplete."""

VENDOR_NAMES = {0x10DE: "NVIDIA", 0x1002: "AMD", 0x1022: "AMD", 0x8086: "Intel", 0x1414: "Microsoft"}
# Vendor-native encoder first.  Media Foundation is opt-in only
# (SC_H_GENERIC_ALLOW_MF=1): on AMD 31.0.21925, once AMF had been initialised
# in the process, hevc_mf opened Main10 with D3D11 input and then blocked on
# the first encode; a hung native probe cannot be cancelled safely.
VENDOR_ENCODERS = {0x10DE: ["hevc_nvenc"], 0x1002: ["hevc_amf", "amf_native"],
                   0x1022: ["hevc_amf", "amf_native"], 0x8086: ["hevc_qsv"]}


def optional_encoders() -> list[str]:
    from src.sc_h_env import sc_h_env

    return ["hevc_mf"] if (sc_h_env("GENERIC_ALLOW_MF", "") or "").strip() == "1" else []

D3D11_FORMAT_SUPPORT_TEXTURE2D = 0x20
D3D11_FORMAT_SUPPORT_RENDER_TARGET = 0x4000
D3D11_FORMAT_SUPPORT_SHADER_LOAD = 0x100

SC_H_GENERIC_HUD_CAP_D3D11_BGRA = 1 << 0
SC_H_GENERIC_HUD_CAP_DXGI_DEVICE = 1 << 1
SC_H_GENERIC_HUD_CAP_D2D1_DEVICE = 1 << 2
SC_H_GENERIC_HUD_CAP_D2D1_CONTEXT = 1 << 3
SC_H_GENERIC_HUD_CAP_D2D1_TARGET = 1 << 4
SC_H_GENERIC_HUD_CAP_D2D1_EFFECTS = 1 << 5
SC_H_GENERIC_HUD_CAP_DWRITE = 1 << 6
SC_H_GENERIC_HUD_CAP_WIC = 1 << 7
SC_H_GENERIC_HUD_CAP_COMPILED_IN = 1 << 8

SC_H_GENERIC_HUD_CAP_LABELS = (
    (SC_H_GENERIC_HUD_CAP_D3D11_BGRA, "D3D11_BGRA_SUPPORT"),
    (SC_H_GENERIC_HUD_CAP_DXGI_DEVICE, "IDXGIDevice"),
    (SC_H_GENERIC_HUD_CAP_D2D1_DEVICE, "D2D1CreateDevice"),
    (SC_H_GENERIC_HUD_CAP_D2D1_CONTEXT, "ID2D1DeviceContext"),
    (SC_H_GENERIC_HUD_CAP_D2D1_TARGET, "D2D1_BGRA_PREMUL_TARGET"),
    (SC_H_GENERIC_HUD_CAP_D2D1_EFFECTS, "D2D1_EFFECTS"),
    (SC_H_GENERIC_HUD_CAP_DWRITE, "DirectWrite"),
    (SC_H_GENERIC_HUD_CAP_WIC, "WIC"),
    (SC_H_GENERIC_HUD_CAP_COMPILED_IN, "SC_H_GENERIC_ENABLE_GPU_HUD"),
)

# Python compatibility aliases (types only, no legacy C symbols)
TG_HUD_CAP_D3D11_BGRA = SC_H_GENERIC_HUD_CAP_D3D11_BGRA
TG_HUD_CAP_DXGI_DEVICE = SC_H_GENERIC_HUD_CAP_DXGI_DEVICE
TG_HUD_CAP_D2D1_DEVICE = SC_H_GENERIC_HUD_CAP_D2D1_DEVICE
TG_HUD_CAP_D2D1_CONTEXT = SC_H_GENERIC_HUD_CAP_D2D1_CONTEXT
TG_HUD_CAP_D2D1_TARGET = SC_H_GENERIC_HUD_CAP_D2D1_TARGET
TG_HUD_CAP_D2D1_EFFECTS = SC_H_GENERIC_HUD_CAP_D2D1_EFFECTS
TG_HUD_CAP_DWRITE = SC_H_GENERIC_HUD_CAP_DWRITE
TG_HUD_CAP_WIC = SC_H_GENERIC_HUD_CAP_WIC
TG_HUD_CAP_COMPILED_IN = SC_H_GENERIC_HUD_CAP_COMPILED_IN
TG_HUD_CAP_LABELS = SC_H_GENERIC_HUD_CAP_LABELS


class ScHGenericAdapterInfo(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32), ("index", ctypes.c_int32), ("name", ctypes.c_char * 128),
        ("vendor_id", ctypes.c_uint32), ("device_id", ctypes.c_uint32), ("subsys_id", ctypes.c_uint32),
        ("revision", ctypes.c_uint32), ("luid_low", ctypes.c_uint32), ("luid_high", ctypes.c_int32),
        ("dedicated_video_memory", ctypes.c_uint64), ("dedicated_system_memory", ctypes.c_uint64),
        ("shared_system_memory", ctypes.c_uint64), ("driver_version", ctypes.c_uint64),
        ("is_software", ctypes.c_int32), ("d3d11_ok", ctypes.c_int32), ("feature_level", ctypes.c_int32),
        ("video_device_ok", ctypes.c_int32),
        ("fmt_bgra8", ctypes.c_uint32), ("fmt_rgba8", ctypes.c_uint32), ("fmt_nv12", ctypes.c_uint32),
        ("fmt_p010", ctypes.c_uint32),
        ("nv12_planar_views", ctypes.c_int32), ("p010_planar_views", ctypes.c_int32),
        ("dec_hevc_main", ctypes.c_int32), ("dec_hevc_main10", ctypes.c_int32), ("dec_h264", ctypes.c_int32),
        ("dec_hevc_main10_4k", ctypes.c_int32), ("vp_ok", ctypes.c_int32),
        ("vp_p010_in", ctypes.c_int32), ("vp_p010_out", ctypes.c_int32), ("vp_nv12_in", ctypes.c_int32),
        ("vp_nv12_out", ctypes.c_int32), ("vp_bgra_in", ctypes.c_int32), ("d2d_ok", ctypes.c_int32),
        ("d2d11_ok", ctypes.c_int32), ("gpu_hud_ok", ctypes.c_int32), ("gpu_hud_caps", ctypes.c_uint32),
        ("reserved", ctypes.c_int32 * 13),
    ]


class ScHGenericEncoderProbe(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32), ("status", ctypes.c_int32), ("opened", ctypes.c_int32),
        ("frames_sent", ctypes.c_int32), ("packets", ctypes.c_int32), ("hw_frames_input", ctypes.c_int32),
        ("sps_found", ctypes.c_int32), ("sps_profile_idc", ctypes.c_int32),
        ("sps_bit_depth_luma", ctypes.c_int32), ("sps_bit_depth_chroma", ctypes.c_int32),
        ("accepted_bit_rate_kbps", ctypes.c_int32), ("accepted_max_rate_kbps", ctypes.c_int32),
        ("accepted_buffer_kbits", ctypes.c_int32),
        ("open_ms", ctypes.c_double), ("first_packet_ms", ctypes.c_double),
        ("message", ctypes.c_char * 256), ("amf_main10_gate_overridden", ctypes.c_int32),
        ("reserved", ctypes.c_int32 * 15),
    ]


class ScHGenericSourceSegment(ctypes.Structure):
    _fields_ = [("struct_size", ctypes.c_int32), ("input_path", ctypes.c_char_p),
                ("first_frame", ctypes.c_int64), ("frame_count", ctypes.c_int64)]


class ScHGenericPipelineConfig(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32), ("abi_version", ctypes.c_int32), ("adapter_index", ctypes.c_int32),
        ("luid_low", ctypes.c_uint32), ("luid_high", ctypes.c_int32),
        ("input_path", ctypes.c_char_p), ("encoder_name", ctypes.c_char_p),
        ("output_handle", ctypes.c_void_p), ("output_path", ctypes.c_char_p),
        ("out_width", ctypes.c_int32), ("out_height", ctypes.c_int32),
        ("hud_width", ctypes.c_int32), ("hud_height", ctypes.c_int32),
        ("main10", ctypes.c_int32), ("full_range", ctypes.c_int32),
        ("target_kbps", ctypes.c_int32), ("max_kbps", ctypes.c_int32), ("buffer_kbits", ctypes.c_int32),
        ("gop", ctypes.c_int32), ("fps_num", ctypes.c_int32), ("fps_den", ctypes.c_int32),
        ("allow_hw_decode", ctypes.c_int32), ("max_frames", ctypes.c_int32),
        # P10.53E: color_signal occupies the former reserved[0]; struct size and offsets are unchanged.
        ("quality", ctypes.c_char_p), ("color_signal", ctypes.c_int32), ("reserved", ctypes.c_int32 * 15),
        ("segment_count", ctypes.c_int32), ("segments", ctypes.POINTER(ScHGenericSourceSegment)),
    ]


# Output colour signal (sc_h_d3d11_generic.h SC_H_GENERIC_COLOR_SIGNAL_* / SC_H_GENERIC_COLOR_CAP_*, P10.53E).
COLOR_SIGNAL_LEGACY = 0       # main10 => HLG BT.2020, else SDR BT.709 (older DLLs only know this)
COLOR_SIGNAL_SDR_BT709 = 1
COLOR_SIGNAL_HLG_BT2020 = 2
COLOR_CAP_SDR8_BT709 = 1 << 0
COLOR_CAP_HLG10_BT2020 = 1 << 1
COLOR_CAP_SDR10_BT709 = 1 << 2
COLOR_CAP_SIGNAL_FIELD = 1 << 3
LEGACY_COLOR_CAPS = COLOR_CAP_SDR8_BT709 | COLOR_CAP_HLG10_BT2020


class ScHGenericRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32), ("w", ctypes.c_int32), ("h", ctypes.c_int32)]


class ScHGenericPipelineStats(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32), ("adapter_name", ctypes.c_char * 128),
        ("vendor_id", ctypes.c_uint32), ("device_id", ctypes.c_uint32),
        ("luid_low", ctypes.c_uint32), ("luid_high", ctypes.c_int32), ("feature_level", ctypes.c_int32),
        ("encoder_name", ctypes.c_char * 32), ("decoder_mode", ctypes.c_char * 32),
        ("zero_copy_decode", ctypes.c_int32), ("zero_copy_encode", ctypes.c_int32), ("main10", ctypes.c_int32),
        ("frames_decoded", ctypes.c_int32), ("frames_encoded", ctypes.c_int32), ("packets_written", ctypes.c_int32),
        ("bytes_written", ctypes.c_int64),
        ("t_device_ms", ctypes.c_double), ("t_decoder_open_ms", ctypes.c_double),
        ("t_encoder_open_ms", ctypes.c_double), ("t_open_total_ms", ctypes.c_double),
        ("t_first_decoded_ms", ctypes.c_double), ("t_first_encoded_ms", ctypes.c_double),
        ("sum_decode_ms", ctypes.c_double), ("sum_upload_base_ms", ctypes.c_double),
        ("sum_hud_upload_ms", ctypes.c_double), ("sum_composite_ms", ctypes.c_double),
        ("sum_encode_send_ms", ctypes.c_double), ("sum_encode_receive_ms", ctypes.c_double),
        ("sum_write_ms", ctypes.c_double), ("max_step_ms", ctypes.c_double),
        ("hud_upload_bytes", ctypes.c_int64), ("base_upload_bytes", ctypes.c_int64),
        ("encoder_eagain", ctypes.c_int32), ("t_finish_ms", ctypes.c_double),
        ("vram_current_usage", ctypes.c_uint64), ("vram_peak_usage", ctypes.c_uint64),
        ("vram_budget", ctypes.c_uint64),
        ("accepted_bit_rate_kbps", ctypes.c_int32), ("accepted_max_rate_kbps", ctypes.c_int32),
        ("accepted_buffer_kbits", ctypes.c_int32),
        ("sps_profile_idc", ctypes.c_int32), ("sps_bit_depth_luma", ctypes.c_int32),
        ("amf_main10_gate_overridden", ctypes.c_int32),
        ("amf_ring", ctypes.c_int32), ("amf_inflight_max", ctypes.c_int32), ("amf_input_full", ctypes.c_int32),
        ("amf_query_timeout", ctypes.c_int32),
        ("qp_samples", ctypes.c_int32), ("qp_min", ctypes.c_int32), ("qp_max", ctypes.c_int32),
        ("sum_amf_wait_ms", ctypes.c_double), ("qp_sum", ctypes.c_double),
        ("amf_runtime_version", ctypes.c_uint64),
        ("color_signal", ctypes.c_int32),  # P10.53E: former reserved[0]; 0 from an older DLL
        ("reserved", ctypes.c_int32 * 1),
    ]


class ScHGenericPreviewConfig(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
        ("every_n_frames", ctypes.c_int32), ("rot180", ctypes.c_int32), ("enabled", ctypes.c_int32),
        ("reserved", ctypes.c_int32 * 10),
    ]


class ScHGenericPreviewFrame(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
        ("frame_index", ctypes.c_int32), ("sequence", ctypes.c_int64), ("reserved", ctypes.c_int32 * 4),
    ]


class ScHGenericPreviewStats(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32), ("offered", ctypes.c_int32), ("captured", ctypes.c_int32),
        ("ready", ctypes.c_int32), ("dropped_busy", ctypes.c_int32), ("errors", ctypes.c_int32),
        ("polled", ctypes.c_int32), ("disabled_after_errors", ctypes.c_int32),
        ("sum_capture_cpu_ms", ctypes.c_double), ("max_capture_cpu_ms", ctypes.c_double),
        ("sum_collect_cpu_ms", ctypes.c_double), ("reserved", ctypes.c_int32 * 8),
    ]


TgAdapterInfo = ScHGenericAdapterInfo
TgEncoderProbe = ScHGenericEncoderProbe
TgSourceSegment = ScHGenericSourceSegment
TgPipelineConfig = ScHGenericPipelineConfig
TgRect = ScHGenericRect
TgPipelineStats = ScHGenericPipelineStats
TgPreviewConfig = ScHGenericPreviewConfig
TgPreviewFrame = ScHGenericPreviewFrame
TgPreviewStats = ScHGenericPreviewStats


def struct_to_dict(s: ctypes.Structure) -> dict:
    out = {}
    for name, _ in s._fields_:
        if name in ("reserved", "struct_size"):
            continue
        v = getattr(s, name)
        out[name] = v.decode("utf-8", "replace") if isinstance(v, bytes) else v
    return out


def runtime_dir() -> Path:
    from src.runtime_paths import get_runtime_dir
    return Path(get_runtime_dir()) / "generic" / "bin"


def pascal_ffmpeg_runtime_dir() -> Path:
    """Return the optional NVENC API 13.0 FFmpeg runtime directory for Pascal / R580 drivers."""
    from src.runtime_paths import get_runtime_dir
    return Path(get_runtime_dir()) / "generic" / "bin_pascal"


def _detect_nvidia_driver_version() -> Optional[tuple[int, ...]]:
    """Query the installed NVIDIA driver version tuple (e.g. (582, 78)) or None."""
    try:
        import re
        import subprocess
        from src.runtime_paths import _hidden_startupinfo
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5, startupinfo=_hidden_startupinfo(),
        )
        if res.returncode != 0:
            return None
        for line in res.stdout.splitlines():
            m = re.search(r"(\d+(?:\.\d+)+)", line.strip())
            if m:
                return tuple(int(p) for p in m.group(1).split("."))
    except Exception:
        pass
    return None


def _missing_pascal_dlls(pascal_dir: Path) -> list[str]:
    """Return any FFmpeg 9.0.1 NVENC 13.0 DLLs missing from ``pascal_dir``."""
    return [name for name in FFMPEG_PRELOAD_ORDER if not (pascal_dir / name).is_file()]


def _raise_pascal_runtime_missing(why: str, pascal_dir: Path, missing: list[str]) -> None:
    raise PascalRuntimeMissingError(
        f"{why} requires the NVENC API 13.0 FFmpeg runtime in '{pascal_dir}', "
        f"but the following required DLL(s) are missing: {', '.join(missing)}. "
        "Refusing to fall back silently to the incompatible NVENC 13.1 runtime in runtime/generic/bin. "
        "Install the verified Pascal runtime via: "
        "'python tools/provision_runtime.py --vendors generic_pascal' "
        "(or build from pinned sources via "
        "'python tools/build_generic_ffmpeg_nvenc13.py --fetch --build --verify --install')."
    )


def resolve_ffmpeg_runtime_dir(bin_dir: Optional[Path] = None) -> tuple[Path, str, str]:
    """Select the FFmpeg shared runtime directory for Generic D3D11.

    Returns ``(ffmpeg_dir, variant, reason)`` where ``variant`` is one of
    ``'default'`` (pinned GPL FFmpeg 9.0.1 Modern in ``runtime/generic/bin``), ``'pascal'``
    (NVENC API 13.0 FFmpeg 9.0.1 in ``runtime/generic/bin_pascal``), or ``'override'``.

    Pascal/R580 hardware requires ``bin_pascal`` so that AMD, Intel STABLE, and
    RTX (driver >= 610) machines continue using the exact untouched
    ``runtime/generic/bin`` binaries required by Intel/AMD parity checks.
    Raises ``PascalRuntimeMissingError`` when Pascal/R580 requires ``bin_pascal``
    but those DLLs are absent or incomplete, instead of silently using NVENC 13.1.
    """
    from src.sc_h_env import sc_h_env

    default_dir = Path(bin_dir) if bin_dir is not None else runtime_dir()
    env_dir = (sc_h_env("GENERIC_FFMPEG_DIR", "") or "").strip()
    if env_dir:
        return Path(env_dir).resolve(), "override", "SC_H_GENERIC_FFMPEG_DIR"

    pascal_dir = pascal_ffmpeg_runtime_dir()
    variant_env = (sc_h_env("GENERIC_FFMPEG_VARIANT", "") or "").strip().lower()
    if variant_env in ("pascal", "nvenc13", "p400"):
        missing = _missing_pascal_dlls(pascal_dir)
        if missing:
            _raise_pascal_runtime_missing(f"SC_H_GENERIC_FFMPEG_VARIANT={variant_env}", pascal_dir, missing)
        return pascal_dir, "pascal", f"SC_H_GENERIC_FFMPEG_VARIANT={variant_env}"
    if variant_env in ("default", "gyan", "standard"):
        return default_dir, "default", f"SC_H_GENERIC_FFMPEG_VARIANT={variant_env}"

    try:
        from src.runtime_paths import classify_nvidia_architecture, detect_nvidia_gpus
        gpus = detect_nvidia_gpus()
    except Exception:
        gpus = []

    if gpus:
        pascal_gpu = next((g for g in gpus if classify_nvidia_architecture(g) == "pascal"), None)
        drv = _detect_nvidia_driver_version()
        drv_needs_nvenc13 = drv is not None and drv[0] < _NVENC_13_1_MIN_DRIVER_MAJOR
        if pascal_gpu is not None or drv_needs_nvenc13:
            why = (
                f"NVIDIA Pascal GPU ({pascal_gpu.name})"
                if pascal_gpu is not None
                else f"NVIDIA driver {'.'.join(map(str, drv))} < {_NVENC_13_1_MIN_DRIVER_MAJOR} (NVENC 13.0)"
            )
            missing = _missing_pascal_dlls(pascal_dir)
            if not missing:
                return pascal_dir, "pascal", why
            _raise_pascal_runtime_missing(why, pascal_dir, missing)

    return default_dir, "default", "standard FFmpeg runtime"


_lib = None
_lib_lock = threading.Lock()
_preloaded_ffmpeg_handles: list = []
_loaded_ffmpeg_info: dict[str, str] = {}


def _module_path(name: str) -> str:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k32.GetModuleHandleW.restype = wintypes.HMODULE
    k32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    h = k32.GetModuleHandleW(name)
    if not h:
        return ""
    buf = ctypes.create_unicode_buffer(1024)
    k32.GetModuleFileNameW(h, buf, 1024)
    return buf.value


class _AVBufferRef(ctypes.Structure):
    _fields_ = [
        ("buffer", ctypes.c_void_p),
        ("data", ctypes.c_void_p),
        ("size", ctypes.c_size_t),
    ]


class _AVHWDeviceContext(ctypes.Structure):
    _fields_ = [
        ("av_class", ctypes.c_void_p),
        ("type", ctypes.c_int),
        ("_pad", ctypes.c_int),
        ("hwctx", ctypes.c_void_p),
        ("free", ctypes.c_void_p),
        ("user_opaque", ctypes.c_void_p),
    ]


class _AVQSVDeviceContext(ctypes.Structure):
    _fields_ = [
        ("session", ctypes.c_void_p),
        ("loader", ctypes.c_void_p),
    ]


class _AVD3D11VAFramesContext(ctypes.Structure):
    _fields_ = [
        ("texture", ctypes.c_void_p),
        ("BindFlags", wintypes.UINT),
        ("MiscFlags", wintypes.UINT),
    ]


class _AVHWFramesContext(ctypes.Structure):
    _fields_ = [
        ("av_class", ctypes.c_void_p),
        ("device_ref", ctypes.POINTER(_AVBufferRef)),
        ("device_ctx", ctypes.POINTER(_AVHWDeviceContext)),
        ("hwctx", ctypes.c_void_p),
        ("free", ctypes.c_void_p),
        ("user_opaque", ctypes.c_void_p),
        ("pool", ctypes.c_void_p),
        ("initial_pool_size", ctypes.c_int),
        ("format", ctypes.c_int),
        ("sw_format", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
    ]


_DERIVED_FN = ctypes.WINFUNCTYPE(
    ctypes.c_int,
    ctypes.POINTER(ctypes.POINTER(_AVBufferRef)),
    ctypes.c_int,
    ctypes.POINTER(_AVBufferRef),
    ctypes.c_int,
)
_FRAME_INIT_FN = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.POINTER(_AVBufferRef))

_HOOK_REFS: list[Any] = []


def _find_iat_entries(base: int, target_dll: str, target_funcs: tuple[str, ...]) -> dict[str, int]:
    e_lfanew = ctypes.c_uint32.from_address(base + 0x3C).value
    import_dir_rva = ctypes.c_uint32.from_address(base + e_lfanew + 0x90).value
    if not import_dir_rva:
        return {}
    desc_addr = base + import_dir_rva
    found: dict[str, int] = {}
    while True:
        oft = ctypes.c_uint32.from_address(desc_addr).value
        ft = ctypes.c_uint32.from_address(desc_addr + 0x10).value
        name_rva = ctypes.c_uint32.from_address(desc_addr + 0x0C).value
        if ft == 0 and name_rva == 0:
            break
        dll_name = ctypes.string_at(base + name_rva).decode("ascii", "ignore")
        if target_dll.lower() in dll_name.lower():
            thunk_rva = oft if oft else ft
            iat_rva = ft
            idx = 0
            while True:
                orig_thunk = ctypes.c_uint64.from_address(base + thunk_rva + idx * 8).value
                if orig_thunk == 0:
                    break
                if not (orig_thunk & 0x8000000000000000):
                    fname = ctypes.string_at(base + orig_thunk + 2).decode("ascii", "ignore")
                    if fname in target_funcs:
                        found[fname] = base + iat_rva + idx * 8
                idx += 1
        desc_addr += 20
    return found


def _install_qsv_compatibility_hooks(lib_handle: int) -> None:
    """Apply surgical in-memory IAT patches to sc_h_d3d11_generic.dll:
    1) av_hwdevice_ctx_create_derived: Clear qsv_hwctx.loader = NULL when deriving AV_HWDEVICE_TYPE_QSV.
       avutil-61.dll and avcodec-63.dll statically link separate oneVPL dispatchers.
       When loader is NULL, avcodec creates its own hardware MFX session (MFXLoad/API 2.15)
       avoiding MFX_ERR_NOT_FOUND (-9).
    2) av_hwframe_ctx_init: Clear D3D11_BIND_DECODER (0x200) from BindFlags.
       Intel Iris Xe driver rejects D3D11_BIND_RENDER_TARGET | D3D11_BIND_DECODER with E_INVALIDARG (0x80070057).
       Intel Native encoder operates without D3D11_BIND_DECODER.
    """
    from src.sc_h_env import sc_h_env

    if (sc_h_env("GENERIC_DISABLE_QSV_HOOKS", "") or "").strip() == "1":
        return
    try:
        entries = _find_iat_entries(lib_handle, "avutil", ("av_hwdevice_ctx_create_derived", "av_hwframe_ctx_init"))
        if not entries:
            return

        k32 = ctypes.windll.kernel32
        PAGE_READWRITE = 0x04
        old_protect = wintypes.DWORD()

        def _patch_iat(iat_addr: int, new_ptr: int) -> None:
            k32.VirtualProtect(ctypes.c_void_p(iat_addr), 8, PAGE_READWRITE, ctypes.byref(old_protect))
            ctypes.c_void_p.from_address(iat_addr).value = new_ptr
            k32.VirtualProtect(ctypes.c_void_p(iat_addr), 8, old_protect.value, ctypes.byref(old_protect))

        patched = []
        if "av_hwdevice_ctx_create_derived" in entries:
            iat_derived = entries["av_hwdevice_ctx_create_derived"]
            real_derived_addr = ctypes.c_void_p.from_address(iat_derived).value
            real_derived = _DERIVED_FN(real_derived_addr)

            @_DERIVED_FN
            def _hooked_create_derived(dst_ref_ptr, dev_type, src_ref, flags):
                ret = real_derived(dst_ref_ptr, dev_type, src_ref, flags)
                if ret == 0 and dev_type == 5:  # AV_HWDEVICE_TYPE_QSV = 5
                    try:
                        dst_ref = dst_ref_ptr.contents
                        hd = ctypes.cast(dst_ref.contents.data, ctypes.POINTER(_AVHWDeviceContext)).contents
                        qsv_hwctx = ctypes.cast(hd.hwctx, ctypes.POINTER(_AVQSVDeviceContext)).contents
                        qsv_hwctx.loader = None
                    except Exception:
                        pass
                return ret

            _patch_iat(iat_derived, ctypes.cast(_hooked_create_derived, ctypes.c_void_p).value)
            _HOOK_REFS.extend([real_derived, _hooked_create_derived])
            patched.append("qsv_loader_isolation")

        if "av_hwframe_ctx_init" in entries:
            iat_frame_init = entries["av_hwframe_ctx_init"]
            real_frame_init_addr = ctypes.c_void_p.from_address(iat_frame_init).value
            real_frame_init = _FRAME_INIT_FN(real_frame_init_addr)

            @_FRAME_INIT_FN
            def _hooked_frame_ctx_init(frames_ref):
                if frames_ref and frames_ref.contents and frames_ref.contents.data:
                    try:
                        fc = ctypes.cast(frames_ref.contents.data, ctypes.POINTER(_AVHWFramesContext)).contents
                        if fc.format == 171:  # AV_PIX_FMT_D3D11 = 171
                            fh = ctypes.cast(fc.hwctx, ctypes.POINTER(_AVD3D11VAFramesContext)).contents
                            if fh.BindFlags & 0x200:  # D3D11_BIND_DECODER = 0x200
                                fh.BindFlags &= ~0x200
                    except Exception:
                        pass
                return real_frame_init(frames_ref)

            _patch_iat(iat_frame_init, ctypes.cast(_hooked_frame_ctx_init, ctypes.c_void_p).value)
            _HOOK_REFS.extend([real_frame_init, _hooked_frame_ctx_init])
            patched.append("d3d11_bind_fix")

        if patched:
            print(f"[GENERIC D3D11] Intel QSV compatibility hooks active: {', '.join(patched)}", flush=True)
    except Exception as exc:
        print(f"[GENERIC D3D11] Warning: failed to apply QSV compatibility hooks: {exc}", flush=True)


_loaded_abi: int = 0


def loaded_generic_abi() -> int:
    global _loaded_abi
    if _lib is None:
        load_generic_dll()
    return _loaded_abi


def color_caps_of(lib) -> int:
    """SC_H_GENERIC_COLOR_CAP_* of a loaded DLL.  A DLL without ``sc_h_generic_get_color_caps`` ignores
    ScHGenericPipelineConfig.color_signal and couples Main10 to HLG: it supports 8-bit SDR and 10-bit HLG only."""
    fn = getattr(lib, "sc_h_generic_get_color_caps", None)
    if fn is None:
        return LEGACY_COLOR_CAPS
    fn.restype = ctypes.c_int
    fn.argtypes = []
    return int(fn())


def loaded_color_caps() -> int:
    return color_caps_of(load_generic_dll())


def loaded_ffmpeg_runtime_info() -> dict[str, str]:
    """Metadata for the FFmpeg runtime variant active in the current process."""
    if _lib is None:
        ffmpeg_dir, variant, reason = resolve_ffmpeg_runtime_dir()
        return {"variant": variant, "dir": str(ffmpeg_dir), "reason": reason, "loaded": "false"}
    return dict(_loaded_ffmpeg_info)


def load_generic_dll():
    """Load the DLL; refuse when the FFmpeg runtime already comes from elsewhere."""
    global _lib, _loaded_abi, _loaded_ffmpeg_info
    with _lib_lock:
        if _lib is not None:
            return _lib
        from src.sc_h_env import sc_h_env

        bin_dir = runtime_dir()
        dll_path = bin_dir / DLL_NAME
        override = (sc_h_env("GENERIC_DLL_OVERRIDE", "") or "").strip()  # A/B diagnostics: another build of the DLL
        if override:
            dll_path = Path(override)
            print(f"[GENERIC D3D11] DLL override: {dll_path}", flush=True)
        if not dll_path.exists():
            raise FileNotFoundError(f"Generic D3D11 runtime missing: {dll_path}")
        ffmpeg_dir, ffmpeg_variant, ffmpeg_reason = resolve_ffmpeg_runtime_dir(bin_dir)
        expected_ff_dir = ffmpeg_dir
        for name in FFMPEG_RUNTIME:
            loaded = _module_path(name)
            if loaded and Path(loaded).resolve().parent != expected_ff_dir.resolve():
                raise RuntimeError(f"RUNTIME_SEPARATION: {name} already loaded from {loaded}; "
                                   f"Generic D3D11 ({ffmpeg_variant}) requires {expected_ff_dir}")
        if expected_ff_dir.resolve() != bin_dir.resolve():
            if ffmpeg_variant == "pascal":
                missing = _missing_pascal_dlls(expected_ff_dir)
                if missing:
                    _raise_pascal_runtime_missing(ffmpeg_reason, expected_ff_dir, missing)
            elif not (expected_ff_dir / "avcodec-63.dll").is_file():
                raise FileNotFoundError(f"Generic D3D11 FFmpeg ({ffmpeg_variant}) runtime missing: {expected_ff_dir}")
            os.add_dll_directory(str(expected_ff_dir.resolve()))
            for name in FFMPEG_PRELOAD_ORDER:
                dep_path = expected_ff_dir / name
                if dep_path.is_file():
                    _preloaded_ffmpeg_handles.append(ctypes.CDLL(str(dep_path)))
        os.add_dll_directory(str(bin_dir))
        if override and dll_path.parent.resolve() != bin_dir.resolve():
            os.add_dll_directory(str(dll_path.parent.resolve()))
        lib = ctypes.CDLL(str(dll_path))
        required_exports = ("sc_h_generic_get_abi_version", "sc_h_generic_pipeline_open", "sc_h_generic_verify_libav_abi")
        missing_exports = [sym for sym in required_exports if not hasattr(lib, sym)]
        if missing_exports:
            raise RuntimeError(
                f"{dll_path} lacks {', '.join(missing_exports)} (legacy telem_d3d11_generic.dll ABI is not supported)"
            )
        _install_qsv_compatibility_hooks(lib._handle)
        for name in FFMPEG_RUNTIME:
            loaded = _module_path(name)
            if not loaded or Path(loaded).resolve().parent != expected_ff_dir.resolve():
                raise RuntimeError(f"RUNTIME_SEPARATION: {name} resolved to {loaded or 'nothing'}")
        print(f"[GENERIC D3D11] FFmpeg runtime: variant={ffmpeg_variant} dir={expected_ff_dir} ({ffmpeg_reason})",
              flush=True)
        lib.sc_h_generic_get_abi_version.restype = ctypes.c_int
        lib.sc_h_generic_get_last_error.restype = ctypes.c_char_p
        lib.sc_h_generic_get_libav_version.restype = ctypes.c_char_p
        lib.sc_h_generic_enumerate_adapters.argtypes = [ctypes.POINTER(ScHGenericAdapterInfo), ctypes.c_int]
        lib.sc_h_generic_probe_encoder.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                                   ctypes.c_int, ctypes.POINTER(ScHGenericEncoderProbe)]
        lib.sc_h_generic_pipeline_open.argtypes = [ctypes.POINTER(ScHGenericPipelineConfig)]
        lib.sc_h_generic_pipeline_step.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ScHGenericRect), ctypes.c_int]
        lib.sc_h_generic_pipeline_finish.argtypes = [ctypes.POINTER(ScHGenericPipelineStats)]
        lib.sc_h_generic_pipeline_get_stats.argtypes = [ctypes.POINTER(ScHGenericPipelineStats)]
        lib.sc_h_generic_pipeline_cancel.argtypes = []
        lib.sc_h_generic_pipeline_cancel.restype = None
        lib.sc_h_generic_debug_composite_still.argtypes = [ctypes.POINTER(ScHGenericPipelineConfig), ctypes.c_int, ctypes.c_void_p,
                                                           ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        # Display-only preview tap (additive exports; an older DLL simply lacks them).
        if hasattr(lib, "sc_h_generic_preview_poll"):
            lib.sc_h_generic_preview_configure.argtypes = [ctypes.POINTER(ScHGenericPreviewConfig)]
            lib.sc_h_generic_preview_set_enabled.argtypes = [ctypes.c_int]
            lib.sc_h_generic_preview_set_enabled.restype = None
            lib.sc_h_generic_preview_poll.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ScHGenericPreviewFrame)]
            lib.sc_h_generic_preview_get_stats.argtypes = [ctypes.POINTER(ScHGenericPreviewStats)]
        abi = lib.sc_h_generic_get_abi_version()
        if abi not in (1, 2):
            raise RuntimeError(f"Generic D3D11 ABI {abi}, expected 1 or {ABI_VERSION}")
        _loaded_abi = abi
        _loaded_ffmpeg_info = {
            "variant": ffmpeg_variant,
            "dir": str(expected_ff_dir),
            "reason": ffmpeg_reason,
            "loaded": "true",
        }
        _lib = lib
        return lib


def last_error(lib) -> str:
    return (lib.sc_h_generic_get_last_error() or b"").decode("utf-8", "replace")


@dataclass
class AdapterCaps:
    index: int
    name: str
    vendor_id: int
    vendor: str
    device_id: int
    luid: str
    driver_version: str
    feature_level: str
    info: dict = field(default_factory=dict)

    @property
    def compositor_ok(self) -> bool:
        i = self.info
        return bool(i["d3d11_ok"] and i["p010_planar_views"] and i["nv12_planar_views"]
                    and i["feature_level"] >= 0xA000)

    @property
    def basic_d2d_ok(self) -> bool:
        return bool(self.info.get("d2d_ok", 0))

    @property
    def d2d11_ok(self) -> bool:
        return bool(self.info.get("d2d11_ok", 0))

    @property
    def gpu_hud_ok(self) -> bool:
        return bool(self.info.get("gpu_hud_ok", 0))

    @property
    def gpu_hud_tier(self) -> str:
        if not self.info.get("d3d11_ok"):
            return "no_d3d11"
        if self.gpu_hud_ok:
            return "full_gpu_hud"
        if self.d2d11_ok:
            return "d2d11_incomplete_hud"
        if self.basic_d2d_ok:
            return "basic_d2d_only"
        return "d3d11_only"

    def gpu_hud_missing_caps(self) -> list[str]:
        caps = int(self.info.get("gpu_hud_caps", 0) or 0)
        return [label for bit, label in SC_H_GENERIC_HUD_CAP_LABELS if (caps & bit) == 0]


def explain_gpu_hud_support(adapter: AdapterCaps, lib=None) -> tuple[bool, str]:
    """Return (ready, reason) for Generic GPU HUD on ``adapter``."""
    if lib is not None and not hasattr(lib, "sc_h_generic_hud_is_supported"):
        return False, "loaded Generic D3D11 DLL lacks sc_h_generic_hud_is_supported (GPU HUD not compiled in)"
    if not adapter.info.get("d3d11_ok"):
        return False, f"adapter {adapter.name!r} failed D3D11 device creation"
    if adapter.gpu_hud_ok:
        return True, "full Generic GPU HUD ready (D3D11 BGRA + D2D1.1 + effects + DirectWrite + WIC)"
    missing = adapter.gpu_hud_missing_caps()
    return False, (
        f"tier={adapter.gpu_hud_tier} (d3d11_ok={int(bool(adapter.info.get('d3d11_ok')))}, "
        f"d2d_ok={int(adapter.basic_d2d_ok)}, d2d11_ok={int(adapter.d2d11_ok)}, "
        f"gpu_hud_ok={int(adapter.gpu_hud_ok)}); missing={','.join(missing)}"
    )


_MS_BASIC_RENDER = (0x1414, 0x008C)   # Microsoft Basic Render Driver (WARP)


def is_software_adapter(a: AdapterCaps) -> bool:
    """WARP is a software rasteriser even when DXGI does not flag it (seen next to virtual displays)."""
    return bool(a.info.get("is_software")) or (int(a.vendor_id), int(a.device_id)) == _MS_BASIC_RENDER


def group_physical_adapters(adapters: list[AdapterCaps], vendor_ids: tuple[int, ...] = ()) -> list[dict]:
    """Group DXGI adapter entries representing the same physical GPU.

    Windows multi-monitor / virtual-display setups may expose multiple DXGI entries
    with the same PCI identity (vendor_id, device_id, subsys_id, revision, name,
    dedicated_video_memory).  Returns one record per distinct physical GPU with
    the preferred DXGI entry and all matching DXGI indices.
    """
    groups: dict[tuple, list[AdapterCaps]] = {}
    for a in adapters:
        if is_software_adapter(a):
            continue
        if vendor_ids and a.vendor_id not in vendor_ids:
            continue
        key = (
            int(a.vendor_id),
            int(a.device_id),
            int(a.info.get("subsys_id", 0)),
            int(a.info.get("revision", 0)),
            a.name,
            int(a.info.get("dedicated_video_memory", 0)),
        )
        groups.setdefault(key, []).append(a)
    out = []
    for entries in groups.values():
        best = max(
            entries,
            key=lambda a: (
                int(a.gpu_hud_ok),
                int(a.compositor_ok),
                int(bool(a.info.get("d3d11_ok"))),
                -a.index,
            ),
        )
        out.append({
            "adapter": best,
            "dxgi_indices": [a.index for a in entries],
            "dxgi_luids": [a.luid for a in entries],
            "dxgi_entry_count": len(entries),
        })
    return out


def _driver_str(v: int) -> str:
    return ".".join(str((v >> s) & 0xFFFF) for s in (48, 32, 16, 0)) if v else "unknown"


def enumerate_adapters() -> list[AdapterCaps]:
    lib = load_generic_dll()
    arr = (ScHGenericAdapterInfo * 16)()
    arr[0].struct_size = ctypes.sizeof(ScHGenericAdapterInfo)
    n = lib.sc_h_generic_enumerate_adapters(arr, 16)
    if n < 0:
        raise RuntimeError(f"sc_h_generic_enumerate_adapters failed: {n} {last_error(lib)}")
    out = []
    for i in range(n):
        d = struct_to_dict(arr[i])
        out.append(AdapterCaps(
            index=d["index"], name=d["name"], vendor_id=d["vendor_id"],
            vendor=VENDOR_NAMES.get(d["vendor_id"], f"0x{d['vendor_id']:04x}"), device_id=d["device_id"],
            luid=f"{d['luid_high'] & 0xffffffff:08x}:{d['luid_low']:08x}",
            driver_version=_driver_str(d["driver_version"]),
            feature_level=f"{d['feature_level'] >> 12 & 0xf}_{d['feature_level'] >> 8 & 0xf}" if d["feature_level"] else "-",
            info=d))
    return out


def probe_encoder(adapter_index: int, encoder: str, width: int, height: int, main10: bool,
                  target_kbps: int) -> dict:
    lib = load_generic_dll()
    pr = ScHGenericEncoderProbe()
    pr.struct_size = ctypes.sizeof(ScHGenericEncoderProbe)
    lib.sc_h_generic_probe_encoder(adapter_index, encoder.encode(), width, height, int(main10), target_kbps, ctypes.byref(pr))
    d = struct_to_dict(pr)
    d.update(encoder=encoder, adapter_index=adapter_index, width=width, height=height, main10=bool(main10),
             ok=pr.status == 0)
    return d


PROBE_TIMEOUT_S = 25.0


def probe_encoder_isolated(adapter: AdapterCaps, encoder: str, width: int, height: int, main10: bool,
                           target_kbps: int, timeout_s: Optional[float] = None) -> dict:
    """``probe_encoder`` in a child process with a timeout.

    A driver or Media Foundation hang inside the probe cannot be cancelled in
    process (the native call never returns); the child is killed instead and
    the encoder counts as failed.  SC_H_GENERIC_PROBE_INPROC=1 probes in
    process (diagnostics only).
    """
    import subprocess
    import sys
    import time
    from src.sc_h_env import sc_h_env

    if (sc_h_env("GENERIC_PROBE_INPROC", "") or "").strip() == "1":
        res = probe_encoder(adapter.index, encoder, width, height, main10, target_kbps)
        res["isolated"] = False
        return res
    timeout = timeout_s or float(sc_h_env("GENERIC_PROBE_TIMEOUT_S", str(PROBE_TIMEOUT_S)) or PROBE_TIMEOUT_S)
    from src.runtime_paths import get_app_root
    cmd = [sys.executable, "-m", "src.ffmpeg.generic_d3d11", "probe", "--adapter", str(adapter.index),
           "--luid", adapter.luid, "--encoder", encoder, "--width", str(width), "--height", str(height),
           "--main10", str(int(main10)), "--kbps", str(target_kbps)]
    base = {"encoder": encoder, "adapter_index": adapter.index, "width": width, "height": height,
            "main10": bool(main10), "ok": False, "isolated": True, "sps_profile_idc": 0, "sps_bit_depth_luma": 0,
            "hw_frames_input": 0, "open_ms": 0.0, "amf_main10_gate_overridden": 0}
    t0 = time.perf_counter()
    try:
        out = subprocess.run(cmd, cwd=str(get_app_root()), capture_output=True, text=True, timeout=timeout,
                             env=os.environ.copy(),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        base.update(status=-99, message=f"probe child timed out after {timeout:.0f} s (encoder hang); killed",
                    probe_wall_ms=(time.perf_counter() - t0) * 1000.0)
        return base
    wall = (time.perf_counter() - t0) * 1000.0
    for line in reversed(out.stdout.splitlines()):
        if line.startswith("{"):
            res = json.loads(line)
            res.update(isolated=True, probe_wall_ms=wall)
            return res
    base.update(status=-98, probe_wall_ms=wall,
                message=f"probe child rc={out.returncode} without result: {(out.stderr or '')[-200:]}")
    return base


def candidate_encoders(adapter: AdapterCaps) -> list[str]:
    from src.sc_h_env import sc_h_env

    forced = (sc_h_env("GENERIC_ENCODER", "") or "").strip().lower()
    if forced:
        return [] if forced in ("none", "cpu") else [forced]
    return VENDOR_ENCODERS.get(adapter.vendor_id, []) + optional_encoders()


def format_adapter_display_name(name: str) -> str:
    """Clean DXGI adapter name for GUI/logs (e.g. 'Intel(R) UHD Graphics 730' -> 'Intel UHD Graphics 730')."""
    import re
    cleaned = re.sub(r"\((?:R|TM|C)\)", "", str(name or ""), flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def encode_adapter_selector(adapter: AdapterCaps) -> str:
    """Stable adapter identifier including hardware PCI IDs, session LUID, and name (never index-only)."""
    return f"v1|{adapter.vendor_id:04x}|{adapter.device_id:04x}|{adapter.luid.lower()}|{adapter.name}"


def parse_adapter_selector(requested: Any) -> Optional[dict]:
    """Parse structured adapter selector ('v1|vid|did|luid|name' or dict)."""
    if isinstance(requested, dict):
        return {
            "vendor_id": int(requested["vendor_id"]) if requested.get("vendor_id") is not None else None,
            "device_id": int(requested["device_id"]) if requested.get("device_id") is not None else None,
            "luid": str(requested.get("luid") or "").strip().lower(),
            "name": str(requested.get("name") or "").strip(),
        }
    req = str(requested or "").strip()
    if not req.startswith("v1|"):
        return None
    parts = req.split("|", 4)
    if len(parts) < 5:
        return None
    try:
        vid = int(parts[1], 16)
        did = int(parts[2], 16)
    except ValueError:
        return None
    return {
        "vendor_id": vid,
        "device_id": did,
        "luid": parts[3].strip().lower(),
        "name": parts[4].strip(),
    }


def list_hardware_adapters(adapters: Optional[list[AdapterCaps]] = None) -> list[AdapterCaps]:
    """Return non-software D3D11 adapters in DXGI enumeration order."""
    src_adapters = enumerate_adapters() if adapters is None else adapters
    return [a for a in src_adapters if not (a.info or {}).get("is_software")]


def is_auto_adapter_request(requested: Optional[str] = None) -> bool:
    """Return True when Generic GPU selection is in Auto mode."""
    from src.sc_h_env import sc_h_env

    req = (requested if requested is not None else (sc_h_env("GENERIC_ADAPTER", "") or "")).strip()
    return req == "" or req.lower() == "auto"


def select_adapter(adapters: list[AdapterCaps], requested: Optional[str] = None) -> Optional[AdapterCaps]:
    """``requested``: 'auto'/empty, stable 'v1|vid|did|luid|name', LUID, index, vendor, or name substring."""
    from src.sc_h_env import sc_h_env

    req = (requested if requested is not None else (sc_h_env("GENERIC_ADAPTER", "") or "")).strip()
    hardware = [a for a in adapters if not a.info["is_software"]]
    if not req or req.lower() == "auto":
        return hardware[0] if hardware else None
    if req.lower() == "warp":
        return next((a for a in adapters if a.info["is_software"]), None)

    parsed = parse_adapter_selector(req)
    if parsed is not None:
        vid, did, luid, name = parsed["vendor_id"], parsed["device_id"], parsed["luid"], parsed["name"]
        # 1. Exact hardware + LUID match (distinguishes identical GPUs within the same boot session)
        if luid:
            hit = next((a for a in hardware if a.luid.lower() == luid and a.vendor_id == vid and a.device_id == did), None)
            if hit is not None:
                return hit
        # 2. Hardware vendor_id + device_id + name (survives reboots when LUID/index change)
        clean_req = format_adapter_display_name(name).lower()
        hit = next((
            a for a in hardware
            if a.vendor_id == vid and a.device_id == did
            and (a.name.strip().lower() == name.lower() or format_adapter_display_name(a.name).lower() == clean_req)
        ), None)
        if hit is not None:
            return hit
        # 3. Hardware vendor_id + device_id
        hit = next((a for a in hardware if a.vendor_id == vid and a.device_id == did), None)
        if hit is not None:
            return hit
        # 4. Exact/normalized name fallback (only if same vendor_id or vendor_id unknown)
        if clean_req:
            return next((
                a for a in hardware
                if (vid is None or a.vendor_id == vid) and format_adapter_display_name(a.name).lower() == clean_req
            ), None)
        return None

    if req.isdigit():
        return next((a for a in adapters if a.index == int(req)), None)
    if ":" in req:
        return next((a for a in adapters if a.luid.lower() == req.lower()), None)
    low = req.lower()
    low_clean = format_adapter_display_name(req).lower()
    return next((
        a for a in hardware
        if a.vendor.lower() == low
        or low in a.name.lower()
        or (low_clean and low_clean in format_adapter_display_name(a.name).lower())
    ), None)


@dataclass
class GenericSelection:
    adapter: Optional[AdapterCaps]
    encoder: Optional[str]
    probes: list
    reason: str
    fallback_cpu: bool

    def summary(self) -> dict:
        return {
            "adapter": asdict(self.adapter) if self.adapter else None,
            "encoder": self.encoder,
            "probes": self.probes,
            "reason": self.reason,
            "fallback_cpu": self.fallback_cpu,
        }


def _probe_adapter_encoders(
    adapter: AdapterCaps,
    width: int,
    height: int,
    main10: bool,
    target_kbps: int,
    probes: list,
) -> Optional[tuple[str, str]]:
    """Run candidate encoder probes for a single adapter; return (encoder, reason_suffix) on first pass."""
    for enc in candidate_encoders(adapter):
        res = probe_encoder_isolated(adapter, enc, width, height, main10, target_kbps)
        probes.append(res)
        diag = " DIAGNOSTIC_ONLY(amf_main10_gate_override)" if res.get("amf_main10_gate_overridden") else ""
        print(f"[GENERIC D3D11 PROBE] adapter={adapter.index} '{adapter.name}' luid={adapter.luid} encoder={enc} "
              f"ok={res['ok']} sps_profile={res['sps_profile_idc']} depth={res['sps_bit_depth_luma']} "
              f"hw_input={res['hw_frames_input']} isolated={res.get('isolated')} "
              f"wall_ms={res.get('probe_wall_ms', 0):.0f} msg={res.get('message', '')}{diag}", flush=True)
        if res["ok"]:
            return enc, diag
    return None


def resolve_generic_selection(width: int, height: int, main10: bool, target_kbps: int,
                              requested_adapter: Optional[str] = None) -> GenericSelection:
    """Pick adapter + encoder before the export starts; CPU fallback when nothing passes.

    In Auto mode, keeps DXGI hardware order and checks the next hardware adapter if an earlier
    adapter fails compositor/encoder probes. In explicit/manual mode, never silently switches
    to a different adapter.
    """
    try:
        adapters = enumerate_adapters()
    except PascalRuntimeMissingError:
        raise
    except Exception as exc:
        return GenericSelection(None, None, [], f"DLL/DXGI unavailable: {exc}", True)

    if not is_auto_adapter_request(requested_adapter):
        adapter = select_adapter(adapters, requested_adapter)
        if adapter is None:
            return GenericSelection(None, None, [], f"requested D3D11 adapter unavailable: {requested_adapter}", True)
        if not adapter.compositor_ok:
            return GenericSelection(adapter, None, [], "adapter lacks D3D11 FL10+ with P010/NV12 planar views", True)
        probes: list = []
        hit = _probe_adapter_encoders(adapter, width, height, main10, target_kbps, probes)
        if hit is not None:
            enc, diag = hit
            return GenericSelection(adapter, enc, probes, "probe passed" + diag, False)
        return GenericSelection(adapter, None, probes, f"requested adapter '{adapter.name}' failed encoder probe", True)

    hardware = [a for a in adapters if not a.info["is_software"]]
    if not hardware:
        return GenericSelection(None, None, [], "no matching D3D11 adapter", True)

    probes = []
    any_compositor_ok = False
    for adapter in hardware:
        if not adapter.compositor_ok:
            print(f"[GENERIC D3D11 PROBE] skipping adapter={adapter.index} '{adapter.name}' "
                  f"luid={adapter.luid}: lacks D3D11 FL10+ with P010/NV12 planar views", flush=True)
            continue
        any_compositor_ok = True
        hit = _probe_adapter_encoders(adapter, width, height, main10, target_kbps, probes)
        if hit is not None:
            enc, diag = hit
            return GenericSelection(adapter, enc, probes, "probe passed" + diag, False)

    if not any_compositor_ok:
        return GenericSelection(hardware[0], None, probes, "adapter lacks D3D11 FL10+ with P010/NV12 planar views", True)
    last_adapter = hardware[0] if len(hardware) == 1 else None
    return GenericSelection(last_adapter, None, probes, "no hardware encoder passed the probe", True)


def capability_matrix(width: int = 3840, height: int = 2160, target_kbps: int = 40000) -> dict:
    """Full matrix for the report: every adapter, every candidate encoder, Main10 and 8-bit."""
    lib = load_generic_dll()
    adapters = enumerate_adapters()
    rows = []
    for a in adapters:
        row = {"adapter": asdict(a), "compositor_ok": a.compositor_ok, "encoders": []}
        if a.compositor_ok:
            encs = VENDOR_ENCODERS.get(a.vendor_id, []) + optional_encoders()
            for other in ("hevc_nvenc", "hevc_amf", "hevc_qsv"):
                if other not in encs:
                    encs.append(other)
            for enc in encs:
                for m10 in (True, False):
                    row["encoders"].append(probe_encoder_isolated(a, enc, width, height, m10, target_kbps))
        rows.append(row)
    return {"abi": lib.sc_h_generic_get_abi_version(), "libav": lib.sc_h_generic_get_libav_version().decode(),
            "libav_abi_check": verify_libav_abi(), "runtime_dir": str(runtime_dir()),
            "ffmpeg_runtime": loaded_ffmpeg_runtime_info(), "adapters": rows}


def verify_libav_abi() -> str:
    lib = load_generic_dll()
    lib.sc_h_generic_verify_libav_abi.argtypes = [ctypes.c_char_p, ctypes.c_int]
    buf = ctypes.create_string_buffer(1024)
    lib.sc_h_generic_verify_libav_abi(buf, len(buf))
    return buf.value.decode("utf-8", "replace")

def resolve_generic_dll_quality(profile: Any) -> str:
    """Map a profile (EncoderProfile, str or GUI text) to DLL quality string."""
    from src.ffmpeg.encoder_profile import resolve_encoder_profile, EncoderProfile
    prof = resolve_encoder_profile(profile)
    if prof == EncoderProfile.FAST:
        return "speed"
    if prof == EncoderProfile.QUALITY:
        return "quality"
    return "balanced"


def resolve_generic_encoder_preset(encoder_name: str, profile: Any) -> str:
    """Map a profile and encoder name to the actual encoder preset used."""
    from src.ffmpeg.encoder_profile import resolve_encoder_profile, EncoderProfile
    prof = resolve_encoder_profile(profile)
    enc = str(encoder_name or "").lower()
    if "qsv" in enc:
        if prof == EncoderProfile.FAST:
            return "veryfast"
        if prof == EncoderProfile.QUALITY:
            return "veryslow"
        return "medium"
    elif "nvenc" in enc:
        if prof == EncoderProfile.FAST:
            return "p2"
        if prof == EncoderProfile.QUALITY:
            return "p6"
        return "p4"
    elif "amf" in enc:
        if prof == EncoderProfile.FAST:
            return "speed"
        if prof == EncoderProfile.QUALITY:
            return "quality"
        return "balanced"
    elif "mf" in enc:
        return "default"
    else:
        from src.ffmpeg.cpu_x265 import resolve_cpu_preset
        return resolve_cpu_preset(prof)



def _main(argv: Optional[list] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m src.ffmpeg.generic_d3d11")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe", help="one encoder probe; prints one JSON line (used as an isolated child)")
    p.add_argument("--adapter", type=int, required=True)
    p.add_argument("--luid", default="")
    p.add_argument("--encoder", required=True)
    p.add_argument("--width", type=int, default=3840)
    p.add_argument("--height", type=int, default=2160)
    p.add_argument("--main10", type=int, default=1)
    p.add_argument("--kbps", type=int, default=40000)
    m = sub.add_parser("matrix", help="adapter/encoder capability matrix as JSON")
    m.add_argument("--out")
    args = ap.parse_args(argv)
    if args.cmd == "probe":
        adapters = {a.index: a for a in enumerate_adapters()}
        a = adapters.get(args.adapter)
        if a is None or (args.luid and a.luid != args.luid):
            print(json.dumps({"ok": False, "status": -10, "encoder": args.encoder, "adapter_index": args.adapter,
                              "message": f"adapter {args.adapter} / LUID {args.luid} not found in this process"}))
            return 1
        res = probe_encoder(a.index, args.encoder, args.width, args.height, bool(args.main10), args.kbps)
        res["luid"] = a.luid
        print(json.dumps(res, default=str), flush=True)
        return 0
    data = capability_matrix()
    text = json.dumps(data, indent=2, default=str)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
