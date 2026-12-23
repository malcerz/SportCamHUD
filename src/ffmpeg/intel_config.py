"""Intel platform production configuration governance and single source of truth.

Centralizes validated production defaults for:
- Multi-Rect HUD upload (DEFAULT_INTEL_HUD_MULTIRECT = True)
- HUD worker count (DEFAULT_INTEL_HUD_WORKERS = 4)
- HUD prefetch depth (DEFAULT_INTEL_HUD_PREFETCH = 8)
- HUD texture ring depth (DEFAULT_INTEL_HUD_TEXTURE_RING = 1)
- Video Processor output ring depth (DEFAULT_INTEL_VP_RING = 8)
- oneVPL asynchronous encode depth (DEFAULT_INTEL_ENCODE_ASYNC = 8)

Semantics:
- Unset environment variables resolve to production defaults.
- SC_H_INTEL_HUD_MULTIRECT=0 / false / off explicitly disables Multi-Rect.
- SC_H_INTEL_HUD_WORKERS=<n> explicitly overrides worker count.
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple, Optional

# Validated production defaults (One Source of Truth)
DEFAULT_INTEL_HUD_MULTIRECT: bool = True
DEFAULT_INTEL_HUD_WORKERS: int = 4
DEFAULT_INTEL_LOW_TDP_HUD_WORKERS: int = 2
DEFAULT_INTEL_HUD_PREFETCH: int = 8
DEFAULT_INTEL_HUD_TEXTURE_RING: int = 1
DEFAULT_INTEL_VP_RING: int = 8
DEFAULT_INTEL_ENCODE_ASYNC: int = 8

# Explicit allowlist of empirically benchmarked low-TDP Intel mobile CPUs where
# 2 HUD workers were proven to outperform 4 workers on both FPS and FPS/W.
# Untested Intel CPUs (including other U-series, H/HX/HK, desktop, Arc) stay on
# the safe 4-worker default until individually benchmarked.
_VERIFIED_LOW_TDP_INTEL_CPU_RE = re.compile(
    r"\bi7-1265U\b",
    re.IGNORECASE,
)


def _detect_host_cpu_name() -> str:
    """Return raw host CPU model string (Windows registry with platform fallback)."""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        )
        val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        winreg.CloseKey(key)
        raw = str(val).strip()
        if raw:
            return raw
    except Exception:
        pass
    try:
        import platform
        return (platform.processor() or "").strip()
    except Exception:
        return ""


def is_verified_low_tdp_intel_cpu(cpu_name: Optional[str] = None) -> bool:
    """Return True only for empirically benchmarked low-TDP Intel CPUs (currently i7-1265U).

    Does NOT extrapolate to untested Intel U-series, desktop, H/HX/HK, or Arc
    configurations; all untested CPUs safely retain DEFAULT_INTEL_HUD_WORKERS (4).
    """
    raw = _detect_host_cpu_name() if cpu_name is None else str(cpu_name)
    if not raw:
        return False
    clean = re.sub(r"\s+", " ", raw.replace("(R)", "").replace("(TM)", "")).strip()
    if "intel" not in clean.lower():
        return False
    return bool(_VERIFIED_LOW_TDP_INTEL_CPU_RE.search(clean))


def get_intel_hud_multirect() -> bool:
    """Resolve Multi-Rect HUD upload setting.
    
    Semantics:
    - SC_H_INTEL_HUD_MULTIRECT / TELEM_INTEL_HUD_MULTIRECT unset -> production default True
    - ...=0 / false / no / off -> explicit diagnostic override False
    - ...=1 / true / yes / on -> True
    """
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_HUD_MULTIRECT")
    if raw is None:
        return DEFAULT_INTEL_HUD_MULTIRECT
    val = raw.strip().lower()
    if val in ("0", "false", "no", "off"):
        return False
    if val in ("1", "true", "yes", "on"):
        return True
    return DEFAULT_INTEL_HUD_MULTIRECT


def get_intel_hud_workers(cpu_name: Optional[str] = None) -> int:
    """Resolve HUD worker process count.
    
    Semantics:
    - explicit valid SC_H_INTEL_HUD_WORKERS / TELEM_INTEL_HUD_WORKERS -> override default
    - empirically benchmarked low-TDP Intel CPU (i7-1265U) -> 2 workers
    - all other / untested Intel CPUs -> production default 4
    """
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_HUD_WORKERS")
    if raw is not None and raw.strip().isdigit():
        val = int(raw.strip())
        if val > 0:
            return val
    if is_verified_low_tdp_intel_cpu(cpu_name):
        return DEFAULT_INTEL_LOW_TDP_HUD_WORKERS
    return DEFAULT_INTEL_HUD_WORKERS


def get_intel_hud_prefetch(workers: int | None = None) -> int:
    """Resolve HUD prefetch / in-flight queue depth."""
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_HUD_PREFETCH")
    if raw is not None and raw.strip().isdigit():
        val = int(raw.strip())
        if val > 0:
            return val
    w = workers if workers is not None else get_intel_hud_workers()
    return max(DEFAULT_INTEL_HUD_PREFETCH, w * 2)


def get_intel_hud_texture_ring() -> int:
    """Resolve HUD texture ring depth."""
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_HUD_RING_DEPTH")
    if raw is not None and raw.strip().isdigit():
        val = int(raw.strip())
        if val > 0:
            return val
    return DEFAULT_INTEL_HUD_TEXTURE_RING


def get_intel_vp_ring() -> int:
    """Resolve Video Processor ring depth."""
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_VP_RING_DEPTH")
    if raw is not None and raw.strip().isdigit():
        val = int(raw.strip())
        if val > 0:
            return min(8, val)
    return DEFAULT_INTEL_VP_RING


def get_intel_encode_async() -> int:
    """Resolve oneVPL encode async depth."""
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_MFX_ASYNC_DEPTH")
    if raw is not None and raw.strip().isdigit():
        val = int(raw.strip())
        if val > 0:
            return val
    return DEFAULT_INTEL_ENCODE_ASYNC


def get_intel_hw_decode() -> bool:
    """Resolve HEVC hardware decode setting."""
    from src.sc_h_env import sc_h_env

    raw = sc_h_env("INTEL_HEVC_HW_DECODE")
    if raw is None:
        return True
    return raw.strip().lower() not in ("0", "false", "no", "off")


class IntelProductionConfig(NamedTuple):
    multirect: bool
    hud_workers: int
    hud_prefetch: int
    hud_texture_ring: int
    vp_ring: int
    encode_async: int
    hw_decode: bool
    preview: bool

    def format_log(self) -> str:
        mr_str = "TRUE" if self.multirect else "FALSE"
        hw_str = "TRUE" if self.hw_decode else "FALSE"
        prev_str = "TRUE" if self.preview else "FALSE"
        return (
            f"INTEL_PRODUCTION_CONFIG: "
            f"multirect={mr_str} "
            f"hud_workers={self.hud_workers} "
            f"hud_prefetch={self.hud_prefetch} "
            f"hud_texture_ring={self.hud_texture_ring} "
            f"vp_ring={self.vp_ring} "
            f"encode_async={self.encode_async} "
            f"hw_decode={hw_str} "
            f"preview={prev_str}"
        )


def resolve_intel_production_config(preview: bool = False) -> IntelProductionConfig:
    """Resolve effective Intel production configuration."""
    workers = get_intel_hud_workers()
    return IntelProductionConfig(
        multirect=get_intel_hud_multirect(),
        hud_workers=workers,
        hud_prefetch=get_intel_hud_prefetch(workers),
        hud_texture_ring=get_intel_hud_texture_ring(),
        vp_ring=get_intel_vp_ring(),
        encode_async=get_intel_encode_async(),
        hw_decode=get_intel_hw_decode(),
        preview=preview,
    )


from src.ffmpeg.encoder_profile import EncoderProfile, DEFAULT_ENCODER_PROFILE, resolve_encoder_profile

# Intel oneVPL TargetUsage symbolic mapping
MFX_TARGETUSAGE_BEST_QUALITY: int = 1
MFX_TARGETUSAGE_BALANCED: int = 4
MFX_TARGETUSAGE_BEST_SPEED: int = 7

TARGET_USAGE_SYMBOLS: dict[int, str] = {
    1: "BEST_QUALITY",
    2: "QUALITY_2",
    3: "QUALITY_3",
    4: "BALANCED",
    5: "SPEED_5",
    6: "SPEED_6",
    7: "BEST_SPEED",
}

# Production baseline TargetUsages (Mandatory: BALANCED MUST BE CURRENT PRODUCTION)
CURRENT_H264_TARGET_USAGE: int = 7
CURRENT_HEVC_TARGET_USAGE: int = 7
CURRENT_AV1_TARGET_USAGE: int = 7

# Centralized Codec + Profile -> TargetUsage resolver map
INTEL_CODEC_PROFILE_TARGET_USAGE: dict[str, dict[EncoderProfile, int]] = {
    "h264": {
        EncoderProfile.FAST: MFX_TARGETUSAGE_BEST_SPEED,      # 7
        EncoderProfile.BALANCED: MFX_TARGETUSAGE_BALANCED,    # 4
        EncoderProfile.QUALITY: MFX_TARGETUSAGE_BEST_QUALITY,  # 1
    },
    "hevc": {
        EncoderProfile.FAST: MFX_TARGETUSAGE_BEST_SPEED,      # 7
        EncoderProfile.BALANCED: MFX_TARGETUSAGE_BALANCED,    # 4
        EncoderProfile.QUALITY: MFX_TARGETUSAGE_BEST_QUALITY,  # 1
    },
    "av1": {
        EncoderProfile.FAST: MFX_TARGETUSAGE_BEST_SPEED,      # 7
        EncoderProfile.BALANCED: MFX_TARGETUSAGE_BALANCED,    # 4
        EncoderProfile.QUALITY: MFX_TARGETUSAGE_BEST_QUALITY,  # 1
    },
}


def resolve_intel_target_usage(codec: str, profile: str | EncoderProfile | None) -> int:
    """Resolve effective oneVPL TargetUsage for a given Intel codec and profile.
    
    Environment variable SC_H_INTEL_TARGET_USAGE (with TELEM_INTEL_TARGET_USAGE fallback)
    provides an immediate diagnostic override.
    Unset environment falls back to the canonical codec-profile mapping.
    """
    from src.sc_h_env import sc_h_env

    raw_env = sc_h_env("INTEL_TARGET_USAGE")
    if raw_env is not None and raw_env.strip().isdigit():
        val = int(raw_env.strip())
        if 1 <= val <= 7:
            return val
    
    c = str(codec).strip().lower()
    if c in ("h264", "h264_qsv", "avc", "h264_nv12"):
        c_key = "h264"
    elif c in ("hevc", "hevc_qsv", "h265"):
        c_key = "hevc"
    else:
        c_key = "av1"
    
    prof_enum = resolve_encoder_profile(profile)
    return INTEL_CODEC_PROFILE_TARGET_USAGE.get(c_key, {}).get(prof_enum, 7)


class IntelEncoderEffectiveConfig(NamedTuple):
    profile: EncoderProfile
    codec: str
    target_usage: int
    target_usage_name: str
    bitrate: str
    resolution: str
    bit_depth: int
    hdr: str

    def format_log(self) -> str:
        return (
            f"INTEL_ENCODER_PROFILE: "
            f"profile={self.profile.value} "
            f"codec={self.codec.lower()} "
            f"target_usage={self.target_usage} ({self.target_usage_name}) "
            f"bitrate={self.bitrate} "
            f"resolution={self.resolution} "
            f"bit_depth={self.bit_depth} "
            f"hdr={self.hdr}"
        )


class IntelVbrConfig(NamedTuple):
    target_kbps: int
    max_kbps: int
    buffer_kb: int
    initial_delay_kb: int
    multiplier: int

    def ffmpeg_args(self) -> list[str]:
        return ["-b:v", str(self.target_kbps * 1000), "-maxrate", str(self.max_kbps * 1000),
                "-bufsize", str(self.buffer_kb * 8000), "-rc_init_occupancy", str(self.initial_delay_kb * 8000)]


def resolve_intel_vbr(bitrate: str) -> IntelVbrConfig:
    """VBR: 125% peak, two seconds of target-rate VBV, half-full initially.

    40M retains the previous native 10000 KB / 5000 KB buffer defaults.
    Values use decimal kbps/KB, matching oneVPL and FFmpeg's bit units.
    """
    import re
    import math
    from decimal import Decimal
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kKmMgG]?)\s*", str(bitrate))
    if not match:
        raise ValueError(f"Intel VBR: nieprawidłowy bitrate {bitrate!r}")
    bps = Decimal(match[1]) * {"": 1, "k": 1000, "m": 1000000, "g": 1000000000}[match[2].lower()]
    target = int(bps / 1000)
    if target < 1 or target > 10000000:
        raise ValueError("Intel VBR: bitrate poza zakresem 1 kbps..10 Gbps")
    peak = max(target + 1, math.ceil(target * 1.25))
    buffer = max(1, math.ceil(target / 4))
    initial = max(1, math.ceil(buffer / 2))
    multiplier = max(1, math.ceil(max(target, peak, buffer, initial) / 65535))
    return IntelVbrConfig(target, peak, buffer, initial, multiplier)


def intel_ffmpeg_preset(profile: str | EncoderProfile | None) -> str:
    return {EncoderProfile.FAST: "veryfast", EncoderProfile.BALANCED: "medium",
            EncoderProfile.QUALITY: "veryslow"}[resolve_encoder_profile(profile)]


def resolve_intel_encoder_config(
    codec: str,
    profile: str | EncoderProfile | None,
    bitrate: str = "40M",
    width: int = 3840,
    height: int = 2160,
) -> IntelEncoderEffectiveConfig:
    """Resolve full effective Intel encoder configuration."""
    c = str(codec).strip().lower()
    if c in ("h264", "h264_qsv", "avc", "h264_nv12"):
        norm_codec = "h264"
        bit_depth = 8
        hdr = "NO"
    elif c in ("hevc", "hevc_qsv", "h265"):
        norm_codec = "hevc"
        bit_depth = 10
        hdr = "YES"
    else:
        norm_codec = "av1"
        bit_depth = 10
        hdr = "YES"

    prof = resolve_encoder_profile(profile)
    tu = resolve_intel_target_usage(norm_codec, prof)
    tu_name = TARGET_USAGE_SYMBOLS.get(tu, f"TU_{tu}")
    res_str = f"{width}x{height}"
    b_str = str(bitrate).strip() if bitrate else "40M"

    return IntelEncoderEffectiveConfig(
        profile=prof,
        codec=norm_codec,
        target_usage=tu,
        target_usage_name=tu_name,
        bitrate=b_str,
        resolution=res_str,
        bit_depth=bit_depth,
        hdr=hdr,
    )
