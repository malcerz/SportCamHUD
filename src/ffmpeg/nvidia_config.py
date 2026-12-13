"""NVIDIA Configuration, Profiles, and Native D3D11/NVENC Bindings.

Provides:
- Canonical NvidiaBackend identifiers (Single Source of Truth).
- Canonical GUI profiles and NVENC preset resolution.
- Native ctypes bindings and structures for sc_h_nvenc_native.dll (Modern) and sc_h_nvenc_p400.dll (Pascal).
- Capability detection for NVIDIA Native D3D11 without crashes.
"""

from __future__ import annotations

import os
import sys
import ctypes
from dataclasses import dataclass, asdict
from ctypes import wintypes
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Tuple
import subprocess


class NvidiaBackend(str, Enum):
    NVIDIA_LEGACY_CUDA = "NVIDIA_LEGACY_CUDA"
    NVIDIA_NATIVE_D3D11 = "NVIDIA_NATIVE_D3D11"


# Canonical Production Profiles
LOCKED_PROFILES = {
    "HEVC_FAST": {
        "codec": 0,          # SC_H_CODEC_HEVC
        "quality_mode": 0,   # SC_H_QMODE_FAST
        "preset_p1_to_p7": 1,
        "ffmpeg_fmt": "hevc",
        "vtag": "hvc1",
        "name": "HEVC — Fast",
        "gui_label": "HEVC Fast (Wysoka wydajność, P1)",
    },
    "HEVC_BALANCED": {
        "codec": 0,
        "quality_mode": 1,   # SC_H_QUALITY_QUALITY
        "preset_p1_to_p7": 3,
        "ffmpeg_fmt": "hevc",
        "vtag": "hvc1",
        "name": "HEVC — Balanced",
        "gui_label": "HEVC Balanced (P3, Fast HQ)",
    },
    "HEVC_QUALITY": {
        "codec": 0,
        "quality_mode": 1,   # SC_H_QUALITY_QUALITY
        "preset_p1_to_p7": 5,
        "ffmpeg_fmt": "hevc",
        "vtag": "hvc1",
        "name": "HEVC — Quality",
        "gui_label": "HEVC Quality (Zbalansowana jakość, P5/HQ)",
    },
    "HEVC_MAX": {
        "codec": 0,
        "quality_mode": 2,   # SC_H_QUALITY_MAX
        "preset_p1_to_p7": 7,
        "ffmpeg_fmt": "hevc",
        "vtag": "hvc1",
        "name": "HEVC — Max Quality",
        "gui_label": "HEVC Max Quality (Maksymalna jakość sprzętowa)",
    },
    "AV1_FAST": {
        "codec": 1,          # SC_H_CODEC_AV1
        "quality_mode": 0,   # SC_H_QUALITY_FAST
        "preset_p1_to_p7": 1,
        "ffmpeg_fmt": "obu",
        "vtag": "av01",
        "name": "AV1 — Fast",
        "gui_label": "AV1 Fast (P1)",
    },
    "AV1_BALANCED": {
        "codec": 1,
        "quality_mode": 1,   # SC_H_QUALITY_QUALITY
        "preset_p1_to_p7": 3,
        "ffmpeg_fmt": "obu",
        "vtag": "av01",
        "name": "AV1 — Balanced",
        "gui_label": "AV1 Balanced (P3, Fast HQ)",
    },
    "AV1_QUALITY": {
        "codec": 1,
        "quality_mode": 1,   # SC_H_QUALITY_QUALITY
        "preset_p1_to_p7": 5,
        "ffmpeg_fmt": "obu",
        "vtag": "av01",
        "name": "AV1 — Quality",
        "gui_label": "AV1 Quality (Zbalansowana jakość, P5/HQ)",
    },
    "AV1_MAX": {
        "codec": 1,
        "quality_mode": 2,   # SC_H_QUALITY_MAX
        "preset_p1_to_p7": 7,
        "ffmpeg_fmt": "obu",
        "vtag": "av01",
        "name": "AV1 — Max Quality",
        "gui_label": "AV1 Max Quality (P7, Maksymalna jakość sprzętowa)",
    },
    "H264_FAST": {
        "codec": 2,          # SC_H_CODEC_H264
        "quality_mode": 0,   # SC_H_QUALITY_FAST
        "preset_p1_to_p7": 1,
        "ffmpeg_fmt": "h264",
        "vtag": "avc1",
        "name": "H.264 — Fast",
        "gui_label": "H.264 Fast (Wysoka wydajność, P1)",
    },
    "H264_BALANCED": {
        "codec": 2,
        "quality_mode": 1,   # SC_H_QUALITY_QUALITY
        "preset_p1_to_p7": 3,
        "ffmpeg_fmt": "h264",
        "vtag": "avc1",
        "name": "H.264 — Balanced",
        "gui_label": "H.264 Balanced (P3, Fast HQ)",
    },
    "H264_QUALITY": {
        "codec": 2,
        "quality_mode": 1,   # SC_H_QUALITY_QUALITY
        "preset_p1_to_p7": 5,
        "ffmpeg_fmt": "h264",
        "vtag": "avc1",
        "name": "H.264 — Quality",
        "gui_label": "H.264 Quality (Zbalansowana jakość, P5/HQ)",
    },
    "H264_MAX": {
        "codec": 2,
        "quality_mode": 2,   # SC_H_QUALITY_MAX
        "preset_p1_to_p7": 7,
        "ffmpeg_fmt": "h264",
        "vtag": "avc1",
        "name": "H.264 — Max Quality",
        "gui_label": "H.264 Max Quality (Maksymalna jakość sprzętowa)",
    },
}


def resolve_nvidia_preset(gui_quality: str, log: bool = True) -> dict:
    """Resolve GUI quality slider/config to canonical NVIDIA preset and metadata.

    Mapping:
        Szybki / Fast -> P1 (source: slider)
        Zbalansowany / Balanced -> P3 (source: slider)
        Jakość / Quality -> P5 (source: default), or overridden via TELEM_NVIDIA_QUALITY_PRESET (1..7)

    Invalid override values (<1, >7, text, empty) trigger fallback to P5 with diagnostic log.
    """
    q_norm = str(gui_quality).strip().lower()

    if q_norm in ("p1", "fast", "szybki", "speed"):
        gui_label = "Fast"
        preset = "P1"
        source = "slider"
        log_line = "[NVIDIA PRESET] gui=Fast preset=P1 source=slider"
        if log:
            print(log_line, flush=True)
        return {
            "gui_label": gui_label,
            "preset": preset,
            "ffmpeg_preset": "p1",
            "preset_num": 1,
            "source": source,
            "log_line": log_line,
        }

    if q_norm in ("p3", "balanced", "zbalansowany", "standard"):
        gui_label = "Balanced"
        preset = "P3"
        source = "slider"
        log_line = "[NVIDIA PRESET] gui=Balanced preset=P3 source=slider"
        if log:
            print(log_line, flush=True)
        return {
            "gui_label": gui_label,
            "preset": preset,
            "ffmpeg_preset": "p3",
            "preset_num": 3,
            "source": source,
            "log_line": log_line,
        }

    if q_norm in ("max quality", "max", "p7"):
        return {"gui_label": "Max Quality", "preset": "P7", "ffmpeg_preset": "p7",
                "preset_num": 7, "source": "explicit", "log_line": "[NVIDIA PRESET] gui=Max Quality preset=P7 source=explicit"}

    # Quality position (Jakość / P5 / Quality)
    from src.sc_h_env import sc_h_env

    gui_label = "Quality"
    env_val = sc_h_env("NVIDIA_QUALITY_PRESET")

    if env_val is None:
        preset = "P5"
        source = "default"
        log_line = "[NVIDIA PRESET] gui=Quality preset=P5 source=default"
        if log:
            print(log_line, flush=True)
        return {
            "gui_label": gui_label,
            "preset": preset,
            "ffmpeg_preset": "p5",
            "preset_num": 5,
            "source": source,
            "log_line": log_line,
        }

    # Environment variable is present -> validate 1..7
    clean_val = env_val.strip()
    preset_num: Optional[int] = None

    if clean_val.isdigit():
        val_int = int(clean_val)
        if 1 <= val_int <= 7:
            preset_num = val_int
    elif clean_val.upper().startswith("P") and clean_val[1:].isdigit():
        val_int = int(clean_val[1:])
        if 1 <= val_int <= 7:
            preset_num = val_int

    if preset_num is not None:
        preset = f"P{preset_num}"
        source = "TELEM_NVIDIA_QUALITY_PRESET"
        log_line = f"[NVIDIA PRESET] gui=Quality preset={preset} source=TELEM_NVIDIA_QUALITY_PRESET"
        if log:
            print(log_line, flush=True)
        return {
            "gui_label": gui_label,
            "preset": preset,
            "ffmpeg_preset": f"p{preset_num}",
            "preset_num": preset_num,
            "source": source,
            "log_line": log_line,
        }

    # Fallback for invalid TELEM_NVIDIA_QUALITY_PRESET value
    invalid_msg = f"[NVIDIA PRESET] invalid TELEM_NVIDIA_QUALITY_PRESET='{env_val}' -> fallback P5"
    print(invalid_msg, flush=True)
    preset = "P5"
    source = "default"
    log_line = "[NVIDIA PRESET] gui=Quality preset=P5 source=default"
    if log:
        print(log_line, flush=True)
    return {
        "gui_label": gui_label,
        "preset": preset,
        "ffmpeg_preset": "p5",
        "preset_num": 5,
        "source": source,
        "log_line": log_line,
    }


def resolve_nvidia_profile(codec: str, quality: str) -> str:
    """Resolve logical (codec, quality) pair to canonical locked profile name."""
    c_norm = str(codec).strip().upper()
    p_info = resolve_nvidia_preset(quality, log=False)
    p_num = p_info["preset_num"]

    if "AV1" in c_norm:
        if p_num == 1:
            return "AV1_FAST"
        elif p_num == 3:
            return "AV1_BALANCED"
        elif p_num >= 7:
            return "AV1_MAX"
        else:
            return "AV1_QUALITY"
    elif "264" in c_norm or "AVC" in c_norm:
        if p_num == 1:
            return "H264_FAST"
        elif p_num == 3:
            return "H264_BALANCED"
        elif p_num >= 7:
            return "H264_MAX"
        else:
            return "H264_QUALITY"
    else:  # HEVC
        if p_num == 1:
            return "HEVC_FAST"
        elif p_num == 3:
            return "HEVC_BALANCED"
        elif p_num >= 7:
            return "HEVC_MAX"
        else:
            return "HEVC_QUALITY"


@dataclass
class NvencFeatureCaps:
    encoder: str
    preset_p5: bool = True
    preset_p7: bool = True
    tune_uhq: bool = True
    spatial_aq: bool = True
    temporal_aq: bool = True
    rc_lookahead_16: bool = True
    rc_lookahead_32: bool = True
    b_ref_middle: bool = True


_NVENC_CAPS_CACHE: dict[Tuple[str, int, str], NvencFeatureCaps] = {}


def invalidate_nvenc_caps_cache() -> None:
    """Clear cached NVENC capability probe results."""
    global _NVENC_CAPS_CACHE
    _NVENC_CAPS_CACHE.clear()


def query_nvenc_encoder_capabilities(
    encoder: str,
    ffmpeg_exe: Optional[Path | str] = None,
    gpu: int = 0,
    force_refresh: bool = False,
) -> NvencFeatureCaps:
    """Probe hardware NVENC capabilities for a specific encoder and GPU without hardcoding.

    Executes a fast-path probe for modern GPUs (RTX 30xx/40xx/50xx) in ~0.08s.
    If the full feature set fails (e.g. on Pascal/Turing), granular micro-probes
    determine exact feature support (temporal AQ, tune UHQ, B-ref middle, lookahead, presets).
    Results are cached in memory per (ffmpeg_exe, gpu, encoder).
    """
    global _NVENC_CAPS_CACHE

    if ffmpeg_exe is None:
        try:
            from src.runtime_paths import get_nvidia_ffmpeg_exe
            ffmpeg_path = Path(get_nvidia_ffmpeg_exe()).resolve()
        except Exception:
            ffmpeg_path = Path("ffmpeg")
    else:
        ffmpeg_path = Path(ffmpeg_exe).resolve()

    enc_norm = str(encoder).strip().lower()
    cache_key = (str(ffmpeg_path).lower(), int(gpu), enc_norm)

    if not force_refresh and cache_key in _NVENC_CAPS_CACHE:
        return _NVENC_CAPS_CACHE[cache_key]

    si = None
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW

    def _probe_nvenc(extra_args: list[str]) -> bool:
        cmd = [
            str(ffmpeg_path), "-y",
            "-f", "lavfi", "-i", "color=c=black:s=352x288:d=0.1",
            "-c:v", enc_norm,
            "-gpu", str(gpu),
            *extra_args,
            "-frames:v", "1",
            "-f", "null", "-",
        ]
        try:
            r = subprocess.run(
                cmd,
                capture_output=True,
                timeout=5,
                startupinfo=si,
            )
            return r.returncode == 0
        except Exception:
            return False

    # 1. Fast-Path Probe: Try full Max Quality feature set
    full_max_args = [
        "-preset", "p7",
        "-tune", "uhq",
        "-rc", "vbr",
        "-rc-lookahead", "32",
        "-spatial-aq", "1",
        "-temporal-aq", "1",
        "-b_ref_mode", "middle",
    ]
    if _probe_nvenc(full_max_args):
        caps = NvencFeatureCaps(
            encoder=enc_norm,
            preset_p5=True,
            preset_p7=True,
            tune_uhq=True,
            spatial_aq=True,
            temporal_aq=True,
            rc_lookahead_16=True,
            rc_lookahead_32=True,
            b_ref_middle=True,
        )
        _NVENC_CAPS_CACHE[cache_key] = caps
        return caps

    # 2. Granular Micro-Probes:
    p5_ok = _probe_nvenc(["-preset", "p5", "-tune", "hq"])
    p7_ok = _probe_nvenc(["-preset", "p7", "-tune", "hq"])
    uhq_ok = _probe_nvenc(["-preset", "p1", "-tune", "uhq"])
    spatial_ok = _probe_nvenc(["-preset", "p1", "-tune", "hq", "-spatial-aq", "1"])
    temporal_ok = _probe_nvenc(["-preset", "p1", "-tune", "hq", "-temporal-aq", "1"])
    la16_ok = _probe_nvenc(["-preset", "p1", "-tune", "hq", "-rc-lookahead", "16"])
    la32_ok = _probe_nvenc(["-preset", "p1", "-tune", "hq", "-rc-lookahead", "32"])
    bref_ok = _probe_nvenc(["-preset", "p1", "-tune", "hq", "-b_ref_mode", "middle"])

    caps = NvencFeatureCaps(
        encoder=enc_norm,
        preset_p5=p5_ok,
        preset_p7=p7_ok,
        tune_uhq=uhq_ok,
        spatial_aq=spatial_ok,
        temporal_aq=temporal_ok,
        rc_lookahead_16=la16_ok,
        rc_lookahead_32=la32_ok,
        b_ref_middle=bref_ok,
    )
    _NVENC_CAPS_CACHE[cache_key] = caps
    return caps


def resolve_nvenc_ffmpeg_params(
    codec: str,
    quality: str,
    is_10bit: bool = False,
    log: bool = True,
    ffmpeg_exe: Optional[Path | str] = None,
    gpu: int = 0,
    caps_override: Optional[NvencFeatureCaps] = None,
) -> dict:
    """Resolve logical (codec, quality) pair to FFmpeg NVENC command arguments.

    Respects hardware capability limits discovered via capability probe.
    Ensures modern GPUs (e.g. RTX 5070) retain full features while older GPUs (e.g. Pascal P400)
    gracefully omit unsupported features without failing initialization.
    The command builder adds the user bitrate and VBV limits. Leave CQ unset:
    a positive CQ makes NVENC ignore the average bitrate and VBV buffer size.
    """
    preset_info = resolve_nvidia_preset(quality, log=log)
    profile_name = resolve_nvidia_profile(codec, quality)
    c_norm = str(codec).strip().upper()
    preset_p = preset_info["ffmpeg_preset"]

    if "AV1" in c_norm:
        enc_name = "av1_nvenc"
        vtag = "av01"
    elif "264" in c_norm or "AVC" in c_norm:
        enc_name = "h264_nvenc"
        vtag = "avc1"
    else:  # HEVC
        enc_name = "hevc_nvenc"
        vtag = "hvc1"

    if caps_override is not None:
        caps = caps_override
    else:
        caps = query_nvenc_encoder_capabilities(enc_name, ffmpeg_exe=ffmpeg_exe, gpu=gpu)

    args = ["-c:v", enc_name]

    if preset_info["preset_num"] >= 7:
        preset = "p7" if caps.preset_p7 else ("p5" if caps.preset_p5 else "p1")
        tune = "uhq" if caps.tune_uhq else "hq"
        args.extend(["-preset", preset, "-tune", tune, "-rc", "vbr"])
        if caps.rc_lookahead_32:
            args.extend(["-rc-lookahead", "32"])
        elif caps.rc_lookahead_16:
            args.extend(["-rc-lookahead", "8" if preset == "p3" else "16"])
        if caps.spatial_aq:
            args.extend(["-spatial-aq", "1"])
        if caps.temporal_aq:
            args.extend(["-temporal-aq", "1"])
        if caps.b_ref_middle:
            args.extend(["-b_ref_mode", "middle"])
    elif preset_info["preset_num"] != 1:
        preset = preset_p if preset_info["preset_num"] < 5 or caps.preset_p5 else "p1"
        args.extend(["-preset", preset, "-tune", "hq", "-rc", "vbr"])
        if caps.rc_lookahead_16:
            args.extend(["-rc-lookahead", "8" if preset == "p3" else "16"])
        if caps.spatial_aq:
            args.extend(["-spatial-aq", "1"])
        if caps.temporal_aq and preset != "p3":
            args.extend(["-temporal-aq", "1"])
    else:  # Fast
        args.extend(["-preset", "p1", "-tune", "hq", "-rc", "vbr"])

    if "264" in c_norm or "AVC" in c_norm:
        args.extend(["-profile:v", "high"])
    elif is_10bit and enc_name == "hevc_nvenc":
        args.extend(["-profile:v", "main10"])

    return {
        "profile_name": profile_name,
        "encoder": enc_name,
        "vtag": vtag,
        "ffmpeg_args": args,
        "is_10bit": is_10bit,
        "preset": preset_info["preset"],
        "preset_source": preset_info["source"],
        "caps": caps,
    }


def get_native_dll_path() -> Path:
    """Locate the active NVIDIA native DLL (sc_h_nvenc_native.dll or sc_h_nvenc_p400.dll)."""
    from src.runtime_paths import get_nvidia_native_dll
    return get_nvidia_native_dll()


def _resolve_expected_nvidia_variant(target: Path, selection: Any = None) -> str:
    """Determine expected NVIDIA DLL variant ('modern', 'pascal', 'legacy_pascal', 'legacy_modern') without guessing ABI from export prefixes."""
    name = target.name.lower()
    if name.startswith("sc_h_nvenc_p400"):
        return "pascal"
    if name == "sc_h_nvenc_native.dll":
        return "modern"
    if name.startswith("telem_nvenc_p400"):
        return "legacy_pascal"
    if name == "telem_nvenc_native.dll":
        return "legacy_modern"

    if selection is None:
        try:
            from src.runtime_paths import resolve_nvidia_native_dll_selection
            selection = resolve_nvidia_native_dll_selection()
        except Exception:
            selection = None

    if selection is not None:
        sel_var = getattr(selection, "variant", "")
        sel_arch = getattr(selection, "arch", "")
        sel_reason = str(getattr(selection, "reason", "") or "").lower()
        if sel_var in ("pascal", "pascal-cull") or sel_arch == "pascal" or "=p400" in sel_reason or "=pascal" in sel_reason:
            return "pascal"
        if sel_var == "modern" or sel_arch == "modern" or "=native" in sel_reason or "=rtx" in sel_reason or "=modern" in sel_reason:
            return "modern"

    try:
        from src.runtime_paths import classify_nvidia_architecture, detect_nvidia_gpus
        gpus = detect_nvidia_gpus()
        archs = {classify_nvidia_architecture(g) for g in gpus}
        if archs == {"pascal"}:
            return "pascal"
        if archs == {"modern"}:
            return "modern"
    except Exception:
        pass
    raise RuntimeError(
        f"Nie można jednoznacznie określić wariantu ABI dla biblioteki NVIDIA '{target.name}'. "
        "Użyj kanonicznej nazwy sc_h_nvenc_native.dll / sc_h_nvenc_p400.dll lub ustaw SC_H_NVENC_VARIANT."
    )


def _validate_loaded_nvidia_dll(dll: Any, target: Path, expected_variant: str) -> tuple[str, int]:
    """Validate loaded NVIDIA DLL against ``expected_variant`` and return ``(symbol_prefix, frame_state_size)``."""
    if expected_variant in ("pascal", "modern") and hasattr(dll, "telem_nvenc_create") and not hasattr(dll, "sc_h_nvenc_create"):
        raise RuntimeError(f"Odrzucono przestarzałą bibliotekę telem_nvenc zamiast sc_h_nvenc: {target.name}")

    if expected_variant == "pascal":
        if not hasattr(dll, "sc_h_nvenc_create"):
            raise RuntimeError(f"Biblioteka NVIDIA Pascal {target.name} nie posiada wymaganego eksportu sc_h_nvenc_create")
        if (
            hasattr(dll, "sc_h_nvenc_get_stream_caps")
            or hasattr(dll, "sc_h_nvenc_set_stream_config")
            or hasattr(dll, "sc_h_nvenc_metric_values_version")
            or hasattr(dll, "sc_h_nvenc_add_font")
        ):
            raise RuntimeError(
                f"Odrzucono niezgodny wariant DLL dla Pascal (oczekiwano sc_h_nvenc_p400 ABI 648 B / SDK 13.0): {target.name}"
            )
        if not hasattr(dll, "sc_h_nvenc_get_color_caps"):
            raise RuntimeError(f"Biblioteka NVIDIA Pascal {target.name} nie posiada eksportu sc_h_nvenc_get_color_caps")
        dll.sc_h_nvenc_get_color_caps.restype = ctypes.c_uint32
        dll.sc_h_nvenc_get_color_caps.argtypes = []
        color_caps = int(dll.sc_h_nvenc_get_color_caps())
        if color_caps & NV_COLOR_CAP_AV1_SIGNAL:
            raise RuntimeError(
                f"Odrzucono niezgodny wariant DLL dla Pascal (wykryto NV_COLOR_CAP_AV1_SIGNAL w caps=0x{color_caps:X}): {target.name}"
            )
        return "sc_h_nvenc_", SC_H_FRAME_STATE_LEGACY_SIZE

    if expected_variant == "modern":
        if not hasattr(dll, "sc_h_nvenc_create"):
            raise RuntimeError(f"Biblioteka NVIDIA Modern {target.name} nie posiada wymaganego eksportu sc_h_nvenc_create")
        if not hasattr(dll, "sc_h_nvenc_get_stream_caps"):
            raise RuntimeError(
                f"Odrzucono niezgodny wariant DLL dla Modern (brak sc_h_nvenc_get_stream_caps, ABI 656 B / SDK 13.1): {target.name}"
            )
        if hasattr(dll, "sc_h_nvenc_get_color_caps"):
            dll.sc_h_nvenc_get_color_caps.restype = ctypes.c_uint32
            dll.sc_h_nvenc_get_color_caps.argtypes = []
            color_caps = int(dll.sc_h_nvenc_get_color_caps())
            if not (color_caps & NV_COLOR_CAP_AV1_SIGNAL):
                raise RuntimeError(
                    f"Odrzucono niezgodny wariant DLL dla Modern (brak NV_COLOR_CAP_AV1_SIGNAL w caps=0x{color_caps:X}): {target.name}"
                )
        return "sc_h_nvenc_", ctypes.sizeof(ScHFrameState)

    if expected_variant == "legacy_pascal":
        if hasattr(dll, "sc_h_nvenc_create") or hasattr(dll, "telem_nvenc_get_stream_caps"):
            raise RuntimeError(f"Biblioteka {target.name} nie spełnia kontraktu legacy Pascal (telem_nvenc_*)")
        if not hasattr(dll, "telem_nvenc_create"):
            raise RuntimeError(f"Biblioteka Pascal {target.name} nie posiada eksportu telem_nvenc_create")
        return "telem_nvenc_", SC_H_FRAME_STATE_LEGACY_SIZE

    # legacy_modern (diagnostic override only)
    if not hasattr(dll, "telem_nvenc_create") or not hasattr(dll, "telem_nvenc_get_stream_caps"):
        raise RuntimeError(f"Biblioteka {target.name} nie spełnia kontraktu legacy Modern (telem_nvenc_*)")
    return "telem_nvenc_", ctypes.sizeof(ScHFrameState)


def is_nvidia_native_available() -> Tuple[bool, str]:
    """Check whether NVIDIA Native D3D11/NVENC pipeline is available on this system."""
    if sys.platform != "win32":
        return False, "Obsługa dostępna tylko na platformie Windows."

    from src.runtime_paths import (
        NvidiaDllSelectionError,
        resolve_nvidia_native_dll_selection,
        activate_vendor_dll_directory,
        log_runtime_diagnostic,
    )

    try:
        sel = resolve_nvidia_native_dll_selection()
        if sel.error:
            raise NvidiaDllSelectionError(sel.error)
        assert sel.path is not None
        dll_path = sel.path
    except NvidiaDllSelectionError as ex:
        return False, str(ex)
    if not dll_path.exists():
        return False, f"Brak biblioteki {dll_path.name} ({dll_path})"

    try:
        from src.sc_h_env import sc_h_sync_dll_env

        expected_variant = _resolve_expected_nvidia_variant(dll_path, sel)
        activate_vendor_dll_directory("nvidia")
        log_runtime_diagnostic("nvidia", dll_path)
        sc_h_sync_dll_env()
        dll = ctypes.CDLL(str(dll_path))
        _validate_loaded_nvidia_dll(dll, dll_path, expected_variant)
        return True, "Dostępny"
    except RuntimeError as ex:
        return False, str(ex)
    except Exception as ex:
        return False, f"Błąd ładowania DLL: {ex}"


_NV_ENC_CODEC_GUID_BYTES: dict[str, bytes] = {
    # NV_ENC_CODEC_H264_GUID {6BC82762-4E63-4ca4-AA85-1E50F321F6BF}
    "h264": b"\x62\x27\xc8\x6b\x63\x4e\xa4\x4c\xaa\x85\x1e\x50\xf3\x21\xf6\xbf",
    # NV_ENC_CODEC_HEVC_GUID {790CDC88-4522-4d7b-9425-BDA9975F7603}
    "hevc": b"\x88\xdc\x0c\x79\x22\x45\x7b\x4d\x94\x25\xbd\xa9\x97\x5f\x76\x03",
    # NV_ENC_CODEC_AV1_GUID {0A352289-0AA7-4759-862D-5D15CD16D254}
    "av1": b"\x89\x22\x35\x0a\xa7\x0a\x59\x47\x86\x2d\x5d\x15\xcd\x16\xd2\x54",
}


def _probe_native_dll_codecs(dll_path: Optional[Path]) -> dict[str, bool]:
    """Determine which codecs are actually compiled into the selected Native DLL."""
    if dll_path is None or not dll_path.is_file():
        # Mocked availability without an on-disk DLL: HEVC/AV1 come from d3d11_nvenc_pipeline; H.264 is absent.
        return {"h264": False, "hevc": True, "av1": True}
    try:
        raw = dll_path.read_bytes()
    except OSError:
        return {"h264": False, "hevc": True, "av1": True}
    return {codec: (guid_bytes in raw) for codec, guid_bytes in _NV_ENC_CODEC_GUID_BYTES.items()}


def _probe_gpu_nvenc_codec_guids() -> Optional[dict[str, bool]]:
    """Query hardware NVENC codec GUIDs directly via nvEncodeAPI64.dll + DXGI/D3D11 on NVIDIA GPU."""
    if sys.platform != "win32":
        return None
    import struct

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        def to_bytes(self) -> bytes:
            return struct.pack("<IHH8B", self.Data1, self.Data2, self.Data3, *self.Data4)

    class _LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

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
            ("AdapterLuid", _LUID),
            ("Flags", wintypes.UINT),
        ]

    class _OPEN_PARAMS(ctypes.Structure):
        _fields_ = [
            ("version", ctypes.c_uint32),
            ("deviceType", ctypes.c_uint32),
            ("device", ctypes.c_void_p),
            ("reserved", ctypes.c_void_p),
            ("apiVersion", ctypes.c_uint32),
            ("reserved1", ctypes.c_uint32 * 253),
            ("reserved2", ctypes.c_void_p * 64),
        ]

    def _vtbl(obj: ctypes.c_void_p):
        return ctypes.cast(
            ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p)).contents,
            ctypes.POINTER(ctypes.c_void_p),
        )

    def _release(obj: Optional[ctypes.c_void_p]) -> None:
        if obj and obj.value:
            try:
                ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(_vtbl(obj)[2])(obj)
            except Exception:
                pass

    factory = ctypes.c_void_p()
    nv_adapter = ctypes.c_void_p()
    dev = ctypes.c_void_p()
    ctx = ctypes.c_void_p()
    enc = ctypes.c_void_p()
    destroy_enc = None
    try:
        dxgi = ctypes.WinDLL("dxgi.dll")
        d3d11 = ctypes.WinDLL("d3d11.dll")
        nvenc = ctypes.WinDLL("nvEncodeAPI64.dll")

        iid_factory1 = _GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
        if dxgi.CreateDXGIFactory1(ctypes.byref(iid_factory1), ctypes.byref(factory)) != 0:
            return None

        enum_adapters1 = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(_vtbl(factory)[12])
        idx = 0
        while True:
            ad = ctypes.c_void_p()
            if enum_adapters1(factory, idx, ctypes.byref(ad)) != 0:
                break
            desc = _DXGI_ADAPTER_DESC1()
            get_desc1 = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(_DXGI_ADAPTER_DESC1))(_vtbl(ad)[10])
            if get_desc1(ad, ctypes.byref(desc)) == 0 and desc.VendorId == 0x10DE:
                nv_adapter = ad
                break
            _release(ad)
            idx += 1

        if not nv_adapter.value:
            return None

        fl = ctypes.c_uint32(0)
        if d3d11.D3D11CreateDevice(nv_adapter, 0, None, 0, None, 0, 7, ctypes.byref(dev), ctypes.byref(fl), ctypes.byref(ctx)) != 0:
            return None

        max_ver = ctypes.c_uint32(0)
        if nvenc.NvEncodeAPIGetMaxSupportedVersion(ctypes.byref(max_ver)) != 0:
            return None
        api_ver = (max_ver.value >> 4) | ((max_ver.value & 0xF) << 24)
        struct_ver = lambda v: (api_ver | (v << 16) | (0x7 << 28)) & 0xFFFFFFFF

        fn_list = (ctypes.c_void_p * 320)()
        ctypes.cast(fn_list, ctypes.POINTER(ctypes.c_uint32))[0] = struct_ver(2)
        if nvenc.NvEncodeAPICreateInstance(fn_list) != 0:
            return None

        op = _OPEN_PARAMS()
        op.version = struct_ver(1)
        op.deviceType = 0  # NV_ENC_DEVICE_TYPE_DIRECTX
        op.device = dev
        op.apiVersion = api_ver

        open_ex = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.POINTER(_OPEN_PARAMS), ctypes.POINTER(ctypes.c_void_p))(fn_list[30])
        if open_ex(ctypes.byref(op), ctypes.byref(enc)) != 0 or not enc.value:
            return None

        destroy_enc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p)(fn_list[28])
        get_cnt = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))(fn_list[2])
        get_guids = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32))(fn_list[5])

        cnt = ctypes.c_uint32(0)
        if get_cnt(enc, ctypes.byref(cnt)) != 0 or cnt.value == 0:
            return None
        guids = (_GUID * cnt.value)()
        got = ctypes.c_uint32(0)
        if get_guids(enc, guids, cnt.value, ctypes.byref(got)) != 0:
            return None

        raw_guids = {g.to_bytes() for g in guids[:got.value]}
        return {codec: (guid_bytes in raw_guids) for codec, guid_bytes in _NV_ENC_CODEC_GUID_BYTES.items()}
    except Exception:
        return None
    finally:
        if enc.value and destroy_enc is not None:
            try:
                destroy_enc(enc)
            except Exception:
                pass
        _release(ctx)
        _release(dev)
        _release(nv_adapter)
        _release(factory)


def _fallback_gpu_nvenc_codecs() -> dict[str, bool]:
    """Conservative GPU NVENC codec support derived from NVIDIA compute capability / model."""
    try:
        from src.runtime_paths import detect_nvidia_gpus, is_nvidia_p400_detected
        gpus = detect_nvidia_gpus()
        if not gpus:
            p400 = is_nvidia_p400_detected()
            return {"h264": True, "hevc": True, "av1": False if p400 else False}
        has_av1 = any(
            (g.compute_cap is not None and g.compute_cap >= (8, 9))
            or ("rtx 40" in g.name.lower() or "rtx 50" in g.name.lower() or "ada" in g.name.lower() or "blackwell" in g.name.lower())
            for g in gpus
        )
        return {"h264": True, "hevc": True, "av1": has_av1}
    except Exception:
        return {"h264": True, "hevc": True, "av1": False}


def probe_nvidia_native_capabilities(dll_path: Optional[Path] = None) -> dict[str, Any]:
    """Probe actual codec capabilities of the selected NVIDIA Native DLL and GPU.

    Separated from external FFmpeg/CUDA probing so Pascal / driver < 610 hosts
    report accurate Native D3D11 codec availability without requiring NVENC 13.1.
    """
    avail, msg = is_nvidia_native_available()
    if not avail:
        return {
            "available": False,
            "reason": msg,
            "dll_path": None,
            "h264": False,
            "hevc": False,
            "av1": False,
            "codecs": [],
        }

    resolved_dll: Optional[Path] = dll_path
    if resolved_dll is None:
        try:
            resolved_dll = get_native_dll_path()
        except Exception:
            resolved_dll = None

    dll_caps = _probe_native_dll_codecs(resolved_dll)
    gpu_caps = _probe_gpu_nvenc_codec_guids()
    if gpu_caps is None:
        gpu_caps = _fallback_gpu_nvenc_codecs()

    h264_ok = bool(dll_caps.get("h264") and gpu_caps.get("h264"))
    hevc_ok = bool(dll_caps.get("hevc") and gpu_caps.get("hevc"))
    av1_ok = bool(dll_caps.get("av1") and gpu_caps.get("av1"))

    codecs: list[str] = []
    if h264_ok:
        codecs.append("H.264")
    if hevc_ok:
        codecs.append("H.265")
    if av1_ok:
        codecs.append("AV1")

    return {
        "available": bool(codecs),
        "reason": msg if codecs else "Natywna biblioteka NVIDIA DLL nie obsługuje żadnego kodeka na tym GPU",
        "dll_path": str(resolved_dll) if resolved_dll else None,
        "h264": h264_ok,
        "hevc": hevc_ok,
        "av1": av1_ok,
        "codecs": codecs,
    }


# ==============================================================================
# CTYPES STRUCTURES & BINDINGS
# ==============================================================================

class ScHVideoClipDesc(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("path", ctypes.c_wchar * 512),
        ("frame_count", ctypes.c_uint32),
        ("duration_sec", ctypes.c_double),
        ("fps_num", ctypes.c_uint32),
        ("fps_den", ctypes.c_uint32),
        ("global_start_frame", ctypes.c_uint32),
        ("global_start_time", ctypes.c_double),
    ]


class ScHFrameState(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("frame_index", ctypes.c_uint32),
        ("timestamp_sec", ctypes.c_double),
        ("speed_kmh", ctypes.c_float),
        ("heart_rate_bpm", ctypes.c_float),
        ("cadence_rpm", ctypes.c_float),
        ("power_w", ctypes.c_float),
        ("distance_km", ctypes.c_float),
        ("altitude_m", ctypes.c_float),
        ("solar_pct", ctypes.c_float),
        ("garmin_battery_pct", ctypes.c_float),
        ("gopro_battery_pct", ctypes.c_float),
        ("temperature_c", ctypes.c_float),
        ("iso", ctypes.c_float),
        ("exposure_denom", ctypes.c_float),
        ("avg_speed_kmh", ctypes.c_float),
        ("elapsed_sec", ctypes.c_double),
        ("activity_progress", ctypes.c_float),
        ("time_display_date", ctypes.c_char * 32),
        ("time_display_time", ctypes.c_char * 32),
        ("time_display_elapsed", ctypes.c_char * 32),
        ("time_display_avg_speed", ctypes.c_char * 32),
        ("speed_str", ctypes.c_char * 32),
        ("hr_str", ctypes.c_char * 32),
        ("cad_str", ctypes.c_char * 32),
        ("power_str", ctypes.c_char * 32),
        ("distance_str", ctypes.c_char * 32),
        ("altitude_str", ctypes.c_char * 32),
        ("solar_str", ctypes.c_char * 32),
        ("garmin_battery_str", ctypes.c_char * 32),
        ("gopro_battery_str", ctypes.c_char * 32),
        ("temp_str", ctypes.c_char * 32),
        ("iso_str", ctypes.c_char * 32),
        ("exposure_str", ctypes.c_char * 32),
        ("map_latitude", ctypes.c_double),
        ("map_longitude", ctypes.c_double),
        ("map_heading_deg", ctypes.c_float),
        ("has_map_heading", ctypes.c_int32),
        ("lean_roll_deg", ctypes.c_float),
        ("lean_str", ctypes.c_char * 32),
        # Garmin FIT ambient temperature (fit_temperature_text). ABI of sc_h_nvenc_native.dll
        # (src/native/nvidia/d3d11_nvenc_modern): sizeof == 656. The Pascal sc_h_nvenc_p400*.dll has no
        # such tail (sizeof == 648) - see telemetry_array_for_dll().
        ("fit_temperature_c", ctypes.c_float),
        ("has_fit_temperature", ctypes.c_int32),
    ]


SC_H_FRAME_STATE_LEGACY_SIZE = 648  # src/native/nvidia/d3d11_nvenc_pascal (Pascal sc_h_nvenc_p400*.dll)


def telemetry_array_for_dll(dll: Any, states: Any, count: int) -> Any:
    """Return a telemetry buffer laid out exactly as ``dll`` expects.

    sc_h_nvenc_native.dll uses the 656-byte ScHFrameState; the Pascal DLLs were built from the
    older header (648 bytes, no FIT-temperature tail) and read ``count * 648`` bytes. Passing the
    656-byte array to them would desynchronise every state after the first.
    """
    frame_size = getattr(dll, "_sc_h_frame_state_size", None)
    if frame_size is not None:
        is_pascal = int(frame_size) == SC_H_FRAME_STATE_LEGACY_SIZE
    else:
        variant = str(getattr(dll, "_sc_h_variant", "") or "").lower()
        if variant in ("pascal", "legacy_pascal"):
            is_pascal = True
        elif variant in ("modern", "legacy_modern"):
            is_pascal = False
        else:
            target = str(getattr(dll, "_target_path", "") or "").lower()
            is_pascal = ("sc_h_nvenc_p400" in target) or ("telem_nvenc_p400" in target)
    if not is_pascal:
        return states
    import numpy as np
    full = ctypes.sizeof(ScHFrameState)
    raw = np.frombuffer(states, dtype=np.uint8, count=count * full).reshape(count, full)
    packed = np.ascontiguousarray(raw[:, :SC_H_FRAME_STATE_LEGACY_SIZE])
    legacy = (ctypes.c_char * packed.size)()
    ctypes.memmove(legacy, packed.ctypes.data, packed.size)
    return legacy


class ScHTextStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("font_size", ctypes.c_float),
        ("text_color", ctypes.c_uint32),
        ("outline_color", ctypes.c_uint32),
        ("outline_width", ctypes.c_float),
        ("label", ctypes.c_wchar * 64),
        ("unit", ctypes.c_wchar * 32),
        ("icon_name", ctypes.c_char * 32),
        ("icon_size", ctypes.c_float),
        ("telemetry_field", ctypes.c_int32),
        ("canvas_x", ctypes.c_float),
        ("canvas_y", ctypes.c_float),
        ("icon_offset_y", ctypes.c_float),
        ("text_offset_y", ctypes.c_float),
        ("ref_text", ctypes.c_int32),
        ("icon_x", ctypes.c_float),
        ("icon_y", ctypes.c_float),
        ("text_x", ctypes.c_float),
        ("text_y", ctypes.c_float),
        ("stroke", ctypes.c_float),
    ]


class ScHTimeDisplayStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("global_font_size", ctypes.c_float),
        ("outline_width", ctypes.c_float),
        ("show_date", ctypes.c_int32),
        ("show_time", ctypes.c_int32),
        ("show_elapsed", ctypes.c_int32),
        ("show_avg_speed", ctypes.c_int32),
        ("date_label", ctypes.c_wchar * 32),
        ("time_label", ctypes.c_wchar * 32),
        ("elapsed_label", ctypes.c_wchar * 32),
        ("avg_speed_label", ctypes.c_wchar * 32),
        ("date_color", ctypes.c_uint32),
        ("time_color", ctypes.c_uint32),
        ("elapsed_color", ctypes.c_uint32),
        ("avg_speed_color", ctypes.c_uint32),
        ("date_font_size", ctypes.c_float),
        ("time_font_size", ctypes.c_float),
        ("elapsed_font_size", ctypes.c_float),
        ("avg_speed_font_size", ctypes.c_float),
        ("icon_name", ctypes.c_char * 32),
        ("icon_size", ctypes.c_float),
        ("canvas_x", ctypes.c_float),
        ("canvas_y", ctypes.c_float),
        ("line_spacing", ctypes.c_float),
    ]


class ScHBarStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("title_font_size", ctypes.c_float),
        ("range_font_size", ctypes.c_float),
        ("value_font_size", ctypes.c_float),
        ("outline_width", ctypes.c_float),
        ("title", ctypes.c_wchar * 64),
        ("unit", ctypes.c_wchar * 32),
        ("show_label", ctypes.c_int32),
        ("show_range", ctypes.c_int32),
        ("show_value", ctypes.c_int32),
        ("show_mid", ctypes.c_int32),
        ("show_tick_labels", ctypes.c_int32),
        ("range_units", ctypes.c_int32),
        ("major_divisions", ctypes.c_int32),
        ("minor_per_major", ctypes.c_int32),
        ("major_step", ctypes.c_float),
        ("min_val", ctypes.c_float),
        ("max_val", ctypes.c_float),
        ("track_color", ctypes.c_uint32),
        ("tick_color", ctypes.c_uint32),
        ("text_color", ctypes.c_uint32),
        ("dim_text_color", ctypes.c_uint32),
        ("marker_color", ctypes.c_uint32),
        ("marker_border_color", ctypes.c_uint32),
        ("track_width", ctypes.c_float),
        ("major_len", ctypes.c_float),
        ("minor_len", ctypes.c_float),
        ("marker_size", ctypes.c_float),
        ("marker_style", ctypes.c_int32),
        ("telemetry_field", ctypes.c_int32),
        ("track_canvas_x", ctypes.c_float),
        ("track_canvas_y", ctypes.c_float),
        ("track_len", ctypes.c_float),
        ("title_canvas_x", ctypes.c_float),
        ("title_canvas_y", ctypes.c_float),
        ("range_canvas_y", ctypes.c_float),
        ("value_canvas_y", ctypes.c_float),
        ("value_offset_x", ctypes.c_float),
        ("value_offset_y", ctypes.c_float),
        ("tick_width", ctypes.c_float),
        ("marker_radius_px", ctypes.c_float),
        ("marker_border_px", ctypes.c_float),
        ("tick_label_gap", ctypes.c_float),
        ("value_decimals", ctypes.c_int32),
        ("range_decimals", ctypes.c_int32),
        ("raster_x0", ctypes.c_float),
        ("raster_y0", ctypes.c_float),
        ("raster_x1", ctypes.c_float),
        ("raster_y1", ctypes.c_float),
        ("title_anchor_v", ctypes.c_int32),
        ("value_suffix", ctypes.c_wchar * 16),
    ]


class ScHSegmentBarStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("label_font_size", ctypes.c_float),
        ("value_font_size", ctypes.c_float),
        ("range_font_size", ctypes.c_float),
        ("outline_width", ctypes.c_float),
        ("label", ctypes.c_wchar * 64),
        ("unit", ctypes.c_wchar * 32),
        ("segments", ctypes.c_int32),
        ("gap", ctypes.c_float),
        ("radius", ctypes.c_float),
        ("min_val", ctypes.c_float),
        ("max_val", ctypes.c_float),
        ("active_color", ctypes.c_uint32),
        ("inactive_color", ctypes.c_uint32),
        ("text_color", ctypes.c_uint32),
        ("dim_color", ctypes.c_uint32),
        ("grow_height", ctypes.c_int32),
        ("grow_start", ctypes.c_float),
        ("telemetry_field", ctypes.c_int32),
        ("active_color_start", ctypes.c_uint32),
        ("active_color_end", ctypes.c_uint32),
        ("seg_canvas_x", ctypes.c_float),
        ("seg_canvas_y", ctypes.c_float),
        ("seg_width", ctypes.c_float),
        ("seg_height", ctypes.c_float),
        ("value_canvas_x", ctypes.c_float),
        ("value_canvas_y", ctypes.c_float),
        ("label_canvas_x", ctypes.c_float),
        ("label_canvas_y", ctypes.c_float),
        ("show_value", ctypes.c_int32),
        ("show_label", ctypes.c_int32),
        ("show_min", ctypes.c_int32),
        ("show_max", ctypes.c_int32),
        ("ref_seg", ctypes.c_int32),
        ("raster_x0", ctypes.c_float),
        ("raster_y0", ctypes.c_float),
        ("raster_x1", ctypes.c_float),
        ("raster_y1", ctypes.c_float),
        ("seg_x0", ctypes.c_float),
        ("seg_bottom", ctypes.c_float),
        ("seg_area_h", ctypes.c_float),
        ("seg_w_f", ctypes.c_float),
        ("seg_gap", ctypes.c_float),
        ("seg_radius", ctypes.c_float),
        ("shadow_off", ctypes.c_float),
        ("value_x", ctypes.c_float),
        ("value_y", ctypes.c_float),
        ("value_anchor_h", ctypes.c_int32),
        ("label_x", ctypes.c_float),
        ("label_y", ctypes.c_float),
        ("label_anchor_h", ctypes.c_int32),
        ("label_anchor_v", ctypes.c_int32),
        ("range_y", ctypes.c_float),
        ("range_left_x", ctypes.c_float),
        ("range_right_x", ctypes.c_float),
        ("text_stroke", ctypes.c_float),
        ("value_decimals", ctypes.c_int32),
        ("value_suffix", ctypes.c_wchar * 16),
        ("min_text", ctypes.c_wchar * 16),
        ("max_text", ctypes.c_wchar * 16),
    ]


class ScHGaugeStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("gauge_font_size", ctypes.c_float),
        ("value_font_size", ctypes.c_float),
        ("unit_font_size", ctypes.c_float),
        ("outline_width", ctypes.c_float),
        ("unit", ctypes.c_wchar * 32),
        ("min_val", ctypes.c_float),
        ("max_val", ctypes.c_float),
        ("start_deg", ctypes.c_float),
        ("sweep_deg", ctypes.c_float),
        ("ticks", ctypes.c_int32),
        ("step_val", ctypes.c_float),
        ("major_intervals", ctypes.c_int32),
        ("sub_ticks_count", ctypes.c_int32),
        ("needle_color", ctypes.c_uint32),
        ("needle_length", ctypes.c_float),
        ("needle_width", ctypes.c_float),
        ("tick_color", ctypes.c_uint32),
        ("text_color", ctypes.c_uint32),
        ("telemetry_field", ctypes.c_int32),
        ("text_offset_x", ctypes.c_float),
        ("text_offset_y", ctypes.c_float),
        ("ref_compass", ctypes.c_int32),
        ("rose_mode", ctypes.c_int32),
        ("ring_color", ctypes.c_uint32),
        ("dial_tick_color", ctypes.c_uint32),
        ("heading_color", ctypes.c_uint32),
        ("ring_r", ctypes.c_float),
        ("ring_width", ctypes.c_float),
        ("tick_w_minor", ctypes.c_float),
        ("tick_w_major", ctypes.c_float),
        ("tick_len_minor", ctypes.c_float),
        ("tick_len_major", ctypes.c_float),
        ("tick_step_deg", ctypes.c_float),
        ("ticks_per_major", ctypes.c_int32),
        ("label_radius", ctypes.c_float),
        ("cardinal_stroke", ctypes.c_float),
        ("needle_tip", ctypes.c_float),
        ("needle_base", ctypes.c_float),
        ("needle_half_w", ctypes.c_float),
        ("marker_r", ctypes.c_float),
        ("shadow_dx", ctypes.c_float),
        ("shadow_dy", ctypes.c_float),
        ("shadow_blur", ctypes.c_float),
        ("shadow_opacity", ctypes.c_float),
        ("heading_dy", ctypes.c_float),
        ("heading_stroke", ctypes.c_float),
        ("show_cardinals", ctypes.c_int32),
        ("show_heading", ctypes.c_int32),
        ("ref_speed", ctypes.c_int32),
        ("tile_x", ctypes.c_float),
        ("tile_y", ctypes.c_float),
        ("ss", ctypes.c_float),
        ("radius_ss", ctypes.c_float),
        ("maj_len_ss", ctypes.c_float),
        ("maj_w_ss", ctypes.c_float),
        ("mid_len_ss", ctypes.c_float),
        ("mid_w_ss", ctypes.c_float),
        ("min_len_ss", ctypes.c_float),
        ("min_w_ss", ctypes.c_float),
        ("label_stroke_ss", ctypes.c_float),
        ("needle_r_in", ctypes.c_float),
        ("needle_r_out", ctypes.c_float),
        ("value_cx", ctypes.c_float),
        ("value_py", ctypes.c_float),
        ("value_stroke", ctypes.c_float),
        ("dial_s_dist_ss", ctypes.c_float),
        ("dial_s_len_ss", ctypes.c_float),
        ("dial_blur_ss", ctypes.c_float),
        ("needle_s_dist", ctypes.c_float),
        ("needle_s_len", ctypes.c_float),
        ("shadow_fade", ctypes.c_float),
        ("speed_shadow_opacity", ctypes.c_float),
    ]


class ScHChartStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("header_font_size", ctypes.c_float),
        ("axis_font_size", ctypes.c_float),
        ("value_font_size", ctypes.c_float),
        ("outline_width", ctypes.c_float),
        ("label", ctypes.c_wchar * 64),
        ("unit", ctypes.c_wchar * 32),
        ("min_val", ctypes.c_float),
        ("max_val", ctypes.c_float),
        ("line_color", ctypes.c_uint32),
        ("fill_color", ctypes.c_uint32),
        ("fill_alpha", ctypes.c_float),
        ("grid_color", ctypes.c_uint32),
        ("text_color", ctypes.c_uint32),
        ("show_grid", ctypes.c_int32),
        ("show_x_axis", ctypes.c_int32),
        ("show_y_axis", ctypes.c_int32),
        ("label_count", ctypes.c_int32),
        ("telemetry_field", ctypes.c_int32),
        ("plot_canvas_x1", ctypes.c_float),
        ("plot_canvas_y1", ctypes.c_float),
        ("plot_canvas_x2", ctypes.c_float),
        ("plot_canvas_y2", ctypes.c_float),
        ("header_canvas_x", ctypes.c_float),
        ("header_canvas_y", ctypes.c_float),
        ("value_canvas_x", ctypes.c_float),
        ("value_canvas_y", ctypes.c_float),
        ("ref_chart", ctypes.c_int32),
        ("plot_top", ctypes.c_float),
        ("plot_bottom", ctypes.c_float),
        ("cursor_w", ctypes.c_float),
        ("dot_r", ctypes.c_float),
        ("dot_outline_color", ctypes.c_uint32),
        ("value_right_x", ctypes.c_float),
        ("value_top_y", ctypes.c_float),
        ("value_decimals", ctypes.c_int32),
        ("text_stroke", ctypes.c_float),
        ("clip_left", ctypes.c_float),
        ("clip_top", ctypes.c_float),
        ("clip_right", ctypes.c_float),
        ("clip_bottom", ctypes.c_float),
        ("value_suffix", ctypes.c_wchar * 16),
    ]


class ScHMapStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("canvas_x", ctypes.c_float),
        ("canvas_y", ctypes.c_float),
        ("width", ctypes.c_float),
        ("height", ctypes.c_float),
        ("zoom", ctypes.c_int32),
        ("rotate_map", ctypes.c_int32),
        ("alpha", ctypes.c_float),
        ("track_width", ctypes.c_float),
        ("track_color", ctypes.c_uint32),
        ("marker_radius", ctypes.c_float),
        ("marker_color", ctypes.c_uint32),
        ("marker_border_color", ctypes.c_uint32),
        ("border_color", ctypes.c_uint32),
        ("border_width", ctypes.c_float),
        ("corner_radius", ctypes.c_float),
        ("marker_style", ctypes.c_int32),
        ("attribution_text", ctypes.c_wchar * 256),
        ("has_pitch", ctypes.c_int32),
        ("pitch_h", ctypes.c_float * 9),
    ]


class ScHLeanStyle(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("font_family", ctypes.c_wchar * 64),
        ("title_font_size", ctypes.c_float),
        ("value_font_size", ctypes.c_float),
        ("outline_width", ctypes.c_float),
        ("title", ctypes.c_wchar * 64),
        ("unit", ctypes.c_wchar * 32),
        ("show_label", ctypes.c_int32),
        ("show_value", ctypes.c_int32),
        ("max_angle", ctypes.c_float),
        ("sensitivity", ctypes.c_float),
        ("calibration", ctypes.c_float),
        ("invert_axis", ctypes.c_int32),
        ("size_px", ctypes.c_float),
        ("text_color", ctypes.c_uint32),
        ("telemetry_field", ctypes.c_int32),
        ("decimals", ctypes.c_int32),
        ("text_offset_x", ctypes.c_float),
        ("text_offset_y", ctypes.c_float),
        ("ref_lean", ctypes.c_int32),
        ("raster_x", ctypes.c_float),
        ("raster_y", ctypes.c_float),
        ("graphic_w", ctypes.c_float),
        ("graphic_h", ctypes.c_float),
        ("graphic_left", ctypes.c_float),
        ("graphic_top", ctypes.c_float),
        ("pivot_x", ctypes.c_float),
        ("pivot_y", ctypes.c_float),
        ("value_x", ctypes.c_float),
        ("value_y", ctypes.c_float),
        ("value_stroke", ctypes.c_float),
        ("shadow_dx", ctypes.c_float),
        ("shadow_dy", ctypes.c_float),
        ("shadow_opacity", ctypes.c_float),
    ]


class ScHIndicatorStyle(ctypes.Union):
    _pack_ = 1
    _fields_ = [
        ("text", ScHTextStyle),
        ("time_display", ScHTimeDisplayStyle),
        ("bar", ScHBarStyle),
        ("segment_bar", ScHSegmentBarStyle),
        ("gauge", ScHGaugeStyle),
        ("chart", ScHChartStyle),
        ("map", ScHMapStyle),
        ("lean", ScHLeanStyle),
    ]


class ScHIndicatorDesc(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("type", ctypes.c_int32),
        ("key", ctypes.c_char * 64),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("width", ctypes.c_float),
        ("height", ctypes.c_float),
        ("rotation", ctypes.c_float),
        ("alpha", ctypes.c_float),
        ("z_order", ctypes.c_int32),
        ("style", ScHIndicatorStyle),
        ("fx_opacity", ctypes.c_float),
        ("fx_blur", ctypes.c_float),
        ("fx_steps", ctypes.c_int32),
        ("fx_dx", ctypes.c_float * 32),
        ("fx_dy", ctypes.c_float * 32),
        ("fx_w", ctypes.c_float * 32),
    ]


class ScHEncoderConfig(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("codec", ctypes.c_uint32),
        ("quality_mode", ctypes.c_uint32),
        ("bit_depth", ctypes.c_uint32),
        ("bitrate_bps", ctypes.c_uint32),
        ("max_bitrate_bps", ctypes.c_uint32),
        ("vbv_size_bits", ctypes.c_uint32),
        ("gop_length", ctypes.c_uint32),
        ("b_frames", ctypes.c_uint32),
        ("multipass", ctypes.c_uint32),
        ("enable_lookahead", ctypes.c_uint32),
        ("lookahead_depth", ctypes.c_uint32),
        ("enable_aq", ctypes.c_uint32),
        ("aq_strength", ctypes.c_uint32),
        ("enable_temporal_aq", ctypes.c_uint32),
        ("enable_compression_analysis", ctypes.c_uint32),
        ("compression_csv_path", ctypes.c_wchar * 512),
    ]


class ScHNvencConfig(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("width", ctypes.c_uint32),
        ("height", ctypes.c_uint32),
        ("fps_num", ctypes.c_uint32),
        ("fps_den", ctypes.c_uint32),
        ("ring_size", ctypes.c_uint32),
        ("bit_depth", ctypes.c_uint32),
        ("preset_p1_to_p7", ctypes.c_uint32),
        ("tuning_info", ctypes.c_uint32),
        ("async_nvenc", ctypes.c_int32),
        ("enable_debug_layer", ctypes.c_int32),
        ("encoder_config", ScHEncoderConfig),
    ]


# P10.54L2 (additive ABI, telem_nvenc_api.h): explicit colour signal of the NVIDIA Native export.
NV_COLOR_SIGNAL_SDR_BT709 = 1
NV_COLOR_SIGNAL_HLG_BT2020 = 2
NV_COLOR_CAP_CONFIG = 0x01
NV_COLOR_CAP_SDR8_BT709 = 0x02
NV_COLOR_CAP_SDR10_BT709 = 0x04
NV_COLOR_CAP_HLG10_BT2020 = 0x08
NV_COLOR_CAP_SDR10_TO_SDR8 = 0x10
NV_COLOR_CAP_AV1_SIGNAL = 0x20
NV_COLOR_CAP_RANGE = 0x40
NV_COLOR_CAP_DEBUG_FRAME = 0x80


class ScHColorConfig(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("signal", ctypes.c_uint32),
        ("full_range", ctypes.c_uint32),
        ("source_bit_depth", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 4),
    ]


class ScHColorInfo(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("explicit_config", ctypes.c_uint32),
        ("signal", ctypes.c_uint32),
        ("full_range", ctypes.c_uint32),
        ("source_bit_depth", ctypes.c_uint32),
        ("output_bit_depth", ctypes.c_uint32),
        ("decode_format", ctypes.c_uint32),
        ("output_format", ctypes.c_uint32),
        ("vp_color_space_video", ctypes.c_uint32),
        ("vp_color_space_hud", ctypes.c_uint32),
        ("vp_color_space_output", ctypes.c_uint32),
        ("vui_primaries", ctypes.c_uint32),
        ("vui_transfer", ctypes.c_uint32),
        ("vui_matrix", ctypes.c_uint32),
        ("vui_full_range", ctypes.c_uint32),
        ("codec", ctypes.c_uint32),
        ("compositor", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 7),
    ]


def native_color_caps(dll: Any) -> int:
    """SC_H_NV_COLOR_CAP_* bits of a loaded NVIDIA Native DLL; 0 for legacy builds without colour caps."""
    fn = getattr(dll, "sc_h_nvenc_get_color_caps", None)
    if fn is None:
        return 0
    try:
        return int(fn())
    except Exception:
        return 0


def query_native_color_info(dll: Any, handle: Any) -> Optional[dict]:
    """Colour setup the configured pipeline applied (None for DLLs without sc_h_nvenc_get_color_info)."""
    fn = getattr(dll, "sc_h_nvenc_get_color_info", None)
    if not handle or fn is None:
        return None
    info = ScHColorInfo(struct_size=ctypes.sizeof(ScHColorInfo))
    if not fn(handle, ctypes.byref(info)):
        return None
    return {name: int(getattr(info, name)) for name, _ in ScHColorInfo._fields_ if name != "reserved"}


# P10.56G (additive): timestamped NUT stream capability and configuration.
NV_STREAM_CAP_NUT_TIMESTAMPS = 0x01
NV_STREAM_MODE_RAW = 0
NV_STREAM_MODE_NUT = 1


class ScHNvStreamConfig(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("mode", ctypes.c_uint32),
        ("write_header", ctypes.c_uint32),
        ("pts_offset", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 4),
    ]


class NvidiaStreamTimestampUnsupported(RuntimeError):
    """Raised when a non-Pascal NVIDIA Native DLL lacks timestamped stream support."""


def native_stream_caps(dll: Any) -> int:
    """SC_H_NV_STREAM_CAP_* bits of a loaded NVIDIA Native DLL; 0 for Pascal/legacy builds."""
    fn = getattr(dll, "sc_h_nvenc_get_stream_caps", None)
    if fn is None:
        return 0
    try:
        return int(fn())
    except Exception:
        return 0


def resolve_native_stream_transport(dll: Any, dll_path: Path | str, spec: Optional[dict] = None) -> tuple[bool, int]:
    """Decide whether NVIDIA Native exports use NUT timestamped framing or Pascal raw+setts.

    Returns ``(use_nut, stream_caps)``.  Any non-Pascal DLL without
    ``SC_H_NV_STREAM_CAP_NUT_TIMESTAMPS`` raises loudly instead of silently
    corrupting B-frame PTS/DTS in the MP4 container.  The Pascal DLL
    (``sc_h_nvenc_p400*.dll``) is hardware-limited to ``NUM_MAX_BFRAMES == 0``
    and keeps the raw stream + setts timestamp path.
    """
    caps = native_stream_caps(dll)
    if caps & NV_STREAM_CAP_NUT_TIMESTAMPS:
        return True, caps
    name = Path(dll_path).name.lower() if dll_path else ""
    variant = str(getattr(dll, "_sc_h_variant", "") or "").lower()
    if variant in ("pascal", "legacy_pascal") or name.startswith(("sc_h_nvenc_p400", "telem_nvenc_p400")):
        return False, caps
    codec_id = int((spec or {}).get("codec", 0))
    preset = int((spec or {}).get("preset_p1_to_p7", 0))
    raise NvidiaStreamTimestampUnsupported(
        f"Załadowana biblioteka NVIDIA Native ({Path(dll_path).name or 'unknown'}) nie obsługuje strumienia z prawidłowymi "
        f"znacznikami czasu PTS/DTS (brak sc_h_nvenc_get_stream_caps; codec={codec_id}, preset=P{preset}). "
        f"Zaktualizuj runtime NVIDIA Native przed eksportem."
    )


class ScHProgressInfo(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("completed_frames", ctypes.c_uint32),
        ("total_frames", ctypes.c_uint32),
        ("elapsed_sec", ctypes.c_double),
        ("current_fps", ctypes.c_double),
        ("is_active", ctypes.c_int32),
        ("is_cancelled", ctypes.c_int32),
        ("is_finished", ctypes.c_int32),
        ("error_code", ctypes.c_int32),
        ("error_message", ctypes.c_char * 256),
    ]


class ScHPipelineStats(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("completed_frames", ctypes.c_uint32),
        ("wall_time_sec", ctypes.c_double),
        ("throughput_fps", ctypes.c_double),
        ("total_bitstream_bytes", ctypes.c_uint64),
        ("bitrate_mbps", ctypes.c_double),
        ("avg_latency_ms", ctypes.c_double),
        ("median_latency_ms", ctypes.c_double),
        ("p95_latency_ms", ctypes.c_double),
        ("p99_latency_ms", ctypes.c_double),
        ("max_latency_ms", ctypes.c_double),
        ("decode_acquire_ms", ctypes.c_double),
        ("telemetry_lookup_ms", ctypes.c_double),
        ("hud_d2d_ms", ctypes.c_double),
        ("vp_composite_ms", ctypes.c_double),
        ("nvenc_submit_ms", ctypes.c_double),
        ("bitstream_handling_ms", ctypes.c_double),
        ("ram_start_bytes", ctypes.c_uint64),
        ("ram_peak_bytes", ctypes.c_uint64),
        ("ram_end_bytes", ctypes.c_uint64),
        ("vram_budget_bytes", ctypes.c_uint64),
        ("vram_usage_bytes", ctypes.c_uint64),
        ("clip_switch_ms", ctypes.c_double),
    ]


class ScHMapCacheStats(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("total_tiles", ctypes.c_uint32),
        ("decoded_tiles", ctypes.c_uint32),
        ("cache_hits", ctypes.c_uint32),
        ("cache_misses", ctypes.c_uint32),
        ("vram_bytes", ctypes.c_uint64),
        ("peak_vram_bytes", ctypes.c_uint64),
    ]


class ScHCompressionStats(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("is_active", ctypes.c_uint32),
        ("is_av1", ctypes.c_uint32),
        ("frames_analyzed", ctypes.c_uint32),
        ("current_qp", ctypes.c_uint32),
        ("current_frame_type", ctypes.c_char),
        ("current_bitrate_mbps", ctypes.c_double),
        ("mean_qp", ctypes.c_double),
        ("median_qp", ctypes.c_double),
        ("p10_qp", ctypes.c_double),
        ("p50_qp", ctypes.c_double),
        ("p90_qp", ctypes.c_double),
        ("p95_qp", ctypes.c_double),
        ("min_qp", ctypes.c_uint32),
        ("max_qp", ctypes.c_uint32),
        ("i_frame_count", ctypes.c_uint32),
        ("p_frame_count", ctypes.c_uint32),
        ("b_frame_count", ctypes.c_uint32),
        ("i_frame_mean_qp", ctypes.c_double),
        ("p_frame_mean_qp", ctypes.c_double),
        ("b_frame_mean_qp", ctypes.c_double),
        ("total_encoded_bytes", ctypes.c_uint64),
        ("mean_bytes_per_frame", ctypes.c_double),
        ("peak_bitrate_mbps", ctypes.c_double),
        ("average_bitrate_mbps", ctypes.c_double),
        ("qp_histogram", ctypes.c_uint32 * 256),
    ]

    @property
    def avg_qp(self) -> float:
        return float(self.mean_qp)


_LOADED_DLL: Optional[ctypes.CDLL] = None


def query_native_adapter(dll: ctypes.CDLL, handle: Any) -> Optional[dict]:
    """Adapter the configured native pipeline actually runs on (None for DLLs without the export)."""
    fn = getattr(dll, "sc_h_nvenc_get_adapter_info", None)
    if not handle or fn is None:
        return None
    name = ctypes.create_unicode_buffer(128)
    vendor, device, luid = ctypes.c_uint32(0), ctypes.c_uint32(0), ctypes.c_uint64(0)
    if not fn(handle, name, len(name), ctypes.byref(vendor), ctypes.byref(device),
                                            ctypes.byref(luid)):
        return None
    return {"name": name.value.strip(), "vendor_id": int(vendor.value), "device_id": int(device.value),
            "luid": f"{int(luid.value):016x}"}


def _bind_nvidia_symbol(dll: Any, prefix: str, suffix: str, restype: Any, argtypes: list[Any], *, required: bool) -> Any:
    sym_name = f"{prefix}{suffix}"
    fn = getattr(dll, sym_name, None)
    if fn is None:
        if required:
            raise RuntimeError(f"Biblioteka NVIDIA nie posiada wymaganego eksportu {sym_name}")
        return None
    fn.restype = restype
    fn.argtypes = argtypes
    sc_name = f"sc_h_nvenc_{suffix}"
    if sym_name != sc_name:
        setattr(dll, sc_name, fn)
    return fn


def load_native_pipeline(dll_path: Optional[Path] = None) -> ctypes.CDLL:
    """Load and bind sc_h_nvenc_native.dll (Modern) or sc_h_nvenc_p400.dll (Pascal) with full signatures."""
    global _LOADED_DLL

    selection = None
    if dll_path is None:
        from src.runtime_paths import NvidiaDllSelectionError, resolve_nvidia_native_dll_selection
        selection = resolve_nvidia_native_dll_selection()
        if selection.error:
            raise NvidiaDllSelectionError(selection.error)
        assert selection.path is not None
        target = selection.path
    else:
        target = Path(dll_path)

    if not target.exists():
        raise FileNotFoundError(f"NVIDIA native DLL not found at: {target}")

    target_resolved = str(target.resolve())
    if _LOADED_DLL is not None:
        if getattr(_LOADED_DLL, "_target_path", None) == target_resolved:
            return _LOADED_DLL

    expected_variant = _resolve_expected_nvidia_variant(target, selection)

    from src.runtime_paths import activate_vendor_dll_directory, log_runtime_diagnostic
    from src.sc_h_env import sc_h_sync_dll_env
    activate_vendor_dll_directory("nvidia")
    log_runtime_diagnostic("nvidia", target)
    sc_h_sync_dll_env()

    dll = ctypes.CDLL(target_resolved)
    dll._target_path = target_resolved

    prefix, frame_state_size = _validate_loaded_nvidia_dll(dll, target, expected_variant)
    dll._sc_h_variant = expected_variant
    dll._sc_h_symbol_prefix = prefix
    dll._sc_h_frame_state_size = frame_state_size

    # Lifecycle & Configuration
    _bind_nvidia_symbol(dll, prefix, "create", ctypes.c_void_p, [], required=True)
    _bind_nvidia_symbol(dll, prefix, "configure", ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ScHNvencConfig)], required=True)
    _bind_nvidia_symbol(dll, prefix, "open_video", ctypes.c_int, [ctypes.c_void_p, ctypes.c_wchar_p], required=True)
    _bind_nvidia_symbol(dll, prefix, "set_video_sequence", ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ScHVideoClipDesc), ctypes.c_uint32], required=True)
    # c_void_p: buffer layout depends on DLL generation (656 B Modern vs 648 B Pascal, see telemetry_array_for_dll)
    _bind_nvidia_symbol(dll, prefix, "set_telemetry", ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32], required=True)
    _bind_nvidia_symbol(dll, prefix, "set_indicators", ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ScHIndicatorDesc), ctypes.c_uint32], required=True)
    _bind_nvidia_symbol(dll, prefix, "set_hud_rotation", None, [ctypes.c_void_p, ctypes.c_int], required=False)
    _bind_nvidia_symbol(dll, prefix, "set_chart_samples", ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_float), ctypes.c_uint32], required=True)
    _bind_nvidia_symbol(dll, prefix, "metric_values_version", ctypes.c_int, [], required=False)
    _bind_nvidia_symbol(dll, prefix, "add_font", ctypes.c_int, [ctypes.c_void_p, ctypes.c_wchar_p], required=False)
    _bind_nvidia_symbol(
        dll, prefix, "get_adapter_info", ctypes.c_int,
        [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64)],
        required=False,
    )
    _bind_nvidia_symbol(
        dll, prefix, "debug_alpha_probe", ctypes.c_int,
        [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32, ctypes.POINTER(ctypes.c_float)],
        required=False,
    )
    _bind_nvidia_symbol(dll, prefix, "get_color_caps", ctypes.c_uint32, [], required=False)
    _bind_nvidia_symbol(dll, prefix, "set_color_config", ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ScHColorConfig)], required=False)
    _bind_nvidia_symbol(dll, prefix, "get_color_info", ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ScHColorInfo)], required=False)
    _bind_nvidia_symbol(
        dll, prefix, "debug_composite_frame", ctypes.c_int,
        [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32],
        required=False,
    )
    _bind_nvidia_symbol(dll, prefix, "get_stream_caps", ctypes.c_uint32, [], required=(expected_variant in ("modern", "legacy_modern")))
    _bind_nvidia_symbol(dll, prefix, "set_stream_config", ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ScHNvStreamConfig)], required=(expected_variant in ("modern", "legacy_modern")))
    _bind_nvidia_symbol(
        dll, prefix, "set_chart_static", ctypes.c_int,
        [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_float, ctypes.c_float],
        required=False,
    )
    _bind_nvidia_symbol(
        dll, prefix, "set_gauge_needle_style", ctypes.c_int,
        [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_float, ctypes.c_float, ctypes.c_uint32],
        required=False,
    )
    _bind_nvidia_symbol(
        dll, prefix, "set_map_route", ctypes.c_int,
        [ctypes.c_void_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.c_uint32],
        required=True,
    )
    _bind_nvidia_symbol(
        dll, prefix, "preload_map_tile", ctypes.c_int,
        [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32],
        required=True,
    )

    # Visual Parity & Fast Memory Readback
    _bind_nvidia_symbol(dll, prefix, "render_hud_frame_to_file", ctypes.c_int, [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p], required=True)
    _bind_nvidia_symbol(
        dll, prefix, "render_hud_frame_to_buffer", ctypes.c_int,
        [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)],
        required=True,
    )

    # Execution & Control
    _bind_nvidia_symbol(dll, prefix, "start_export", ctypes.c_int, [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int], required=True)
    _bind_nvidia_symbol(dll, prefix, "cancel", None, [ctypes.c_void_p], required=True)
    _bind_nvidia_symbol(dll, prefix, "wait_completion", ctypes.c_int, [ctypes.c_void_p, ctypes.c_uint32], required=True)

    # Monitoring & Stats
    _bind_nvidia_symbol(dll, prefix, "get_progress", None, [ctypes.c_void_p, ctypes.POINTER(ScHProgressInfo)], required=True)
    _bind_nvidia_symbol(dll, prefix, "get_stats", None, [ctypes.c_void_p, ctypes.POINTER(ScHPipelineStats)], required=True)
    _bind_nvidia_symbol(dll, prefix, "get_map_cache_stats", None, [ctypes.c_void_p, ctypes.POINTER(ScHMapCacheStats)], required=True)
    _bind_nvidia_symbol(dll, prefix, "get_compression_stats", None, [ctypes.c_void_p, ctypes.POINTER(ScHCompressionStats)], required=True)
    _bind_nvidia_symbol(dll, prefix, "export_compression_csv", ctypes.c_int, [ctypes.c_void_p, ctypes.c_wchar_p], required=True)

    # Live Render Preview Tap (Stage 8L.4)
    _bind_nvidia_symbol(dll, prefix, "set_preview_tap", ctypes.c_int, [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_double], required=True)
    _bind_nvidia_symbol(
        dll, prefix, "poll_preview_frame", ctypes.c_int,
        [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_double)],
        required=True,
    )

    # Cleanup
    _bind_nvidia_symbol(dll, prefix, "close_video", None, [ctypes.c_void_p], required=True)
    _bind_nvidia_symbol(dll, prefix, "destroy", None, [ctypes.c_void_p], required=True)

    _LOADED_DLL = dll
    return dll


# Diagnostic compatibility aliases for legacy probe scripts
TelemFrameState = ScHFrameState
TelemIndicatorDesc = ScHIndicatorDesc
