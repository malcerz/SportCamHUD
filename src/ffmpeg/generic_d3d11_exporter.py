"""Generic D3D11 export path (diagnostic selection, P0).

The HUD producer is the CPU reference path of ``stream_overlay_to_ffmpeg``
unchanged: same Pillow workers, canvas, rotation contract and SHM transport.
Only the FFmpeg child (decode + overlay + x265) is replaced by
``GenericD3D11Process``, a process-like adapter:

    RGBA HUD frame (stdin.buffer.write)
      -> sc_h_d3d11_generic.dll: D3D11VA decode, shader composite, HW encode
      -> Annex-B HEVC written straight into the stdin pipe of the live-mux
         FFmpeg (-c:v copy + audio copied from the original MP4, one pass).

``plan_generic_export`` decides before anything starts whether the source,
adapter and encoder qualify; otherwise the caller continues on the existing
CPU x265 path (the fallback) and logs why.
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import math
import msvcrt
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterator, Optional

from src.ffmpeg import generic_d3d11 as tg


# Adaptive scaler gating (P10.59L10a/L10b/L10f): box_lanczos auto-selection is strictly
# restricted to hardware-verified GPUs; RTX 5070 Ti, Iris Xe, and other GPUs keep lanczos.
_AMD_VENDOR_ID = 0x1002
_AMD_GFX90C_TESTED_DEVICE_IDS = frozenset({0x15E7})
_BOX_LANCZOS_VERIFIED_GPUS: dict[tuple[int, int], str] = {
    (0x1002, 0x15E7): "amd_gfx90c",
    (0x10DE, 0x1CB3): "nvidia_quadro_p400",
    (0x8086, 0x4692): "intel_uhd_730",
}
_GENERIC_ADAPTIVE_DOWNSCALE_THRESHOLD = 2.5
_GENERIC_BOX_LANCZOS_DOWNSCALE_THRESHOLD = 3.5
_GENERIC_SCALER_OPEN_LOCK = threading.Lock()


@dataclass
class GenericPlan:
    input_path: str
    adapter_index: int
    adapter_name: str
    encoder: str
    main10: bool
    full_range: bool
    out_w: int
    out_h: int
    fps_num: int
    fps_den: int
    target_kbps: int
    max_kbps: int
    buffer_kbits: int
    rotation: int
    selection: dict = field(default_factory=dict)
    # True when the passing probe needed SC_H_GENERIC_AMF_MAIN10_GATE=override:
    # such exports are diagnostics, never production results.
    diagnostic_only: bool = False
    encoder_profile: str = "balanced"
    segments: list = field(default_factory=list)
    # P10.53E: output colour signal, independent of the bit depth (main10).  "" = legacy coupling
    # (main10 => HLG BT.2020, else SDR BT.709), kept for plans built before the field existed.
    color_signal: str = ""
    # P10.59L10a: per-task scaler selection and source dimensions (no global env leakage).
    src_w: int = 0
    src_h: int = 0
    scaler: str = ""
    scaler_detail: dict = field(default_factory=dict)

    @property
    def signal(self) -> str:
        if self.color_signal:
            return self.color_signal
        return COLOR_HLG_BT2020 if self.main10 else COLOR_SDR_BT709

    @property
    def hlg(self) -> bool:
        return self.signal == COLOR_HLG_BT2020

    @property
    def format_label(self) -> str:
        """Main10/HLG, Main10/SDR BT.709 or Main/SDR BT.709 (logs and GUI)."""
        return f"{'Main10' if self.main10 else 'Main'}/{'HLG' if self.hlg else 'SDR BT.709'}"


COLOR_SDR_BT709 = "sdr_bt709"
COLOR_HLG_BT2020 = "hlg_bt2020"
# Encoder VUI / MP4 colour tags per signal (ffmpeg names).
COLOR_TAGS = {
    COLOR_SDR_BT709: ("bt709", "bt709", "bt709"),           # primaries, transfer, matrix
    COLOR_HLG_BT2020: ("bt2020", "arib-std-b67", "bt2020nc"),
}


class GenericFallback(Exception):
    """The Generic D3D11 path cannot honour this export; use the CPU path."""


def resolve_generic_color(color: Any, color_caps: Any = None) -> tuple[bool, str]:
    """(main10, colour signal) for one source clip, or GenericFallback with the reason.

    Bit depth and transfer are decided separately (P10.53E): 8-bit SDR -> Main/BT.709 (unchanged), 10-bit SDR
    with complete BT.709 signalling -> Main10/BT.709, 10-bit HLG BT.2020 -> Main10/HLG.  A 10-bit file is never
    assumed to be HLG; PQ/HDR10, wide-gamut SDR, incomplete tags or an unknown range are refused, never guessed.
    The video codes are composited unchanged, so the output keeps the source's signalling.  ``color_caps``
    (int or zero-argument callable) is the loaded DLL's SC_H_GENERIC_COLOR_CAP_* mask; it is only consulted for 10-bit SDR.
    """
    from src.ffmpeg.hdr_color import KIND_PQ, KIND_SDR10
    summary = color.summary() if callable(getattr(color, "summary", None)) else str(color)
    reason = str(getattr(color, "reason", "") or "")
    if reason.startswith("ffprobe"):
        raise GenericFallback(f"source colour unknown: {reason}")
    depth = int(getattr(color, "bit_depth", 0) or 0)
    kind = getattr(color, "kind", None)
    if getattr(color, "is_hlg", False):
        if depth < 10 or color.color_primaries != "bt2020" or color.color_space != "bt2020nc":
            raise GenericFallback(f"unsupported HLG signalling: {summary}")
        return True, COLOR_HLG_BT2020
    if kind == KIND_PQ:
        raise GenericFallback(f"PQ/HDR10 source not supported by Generic D3D11 (no PQ pipeline): {summary}")
    if depth <= 8:
        return False, COLOR_SDR_BT709
    if kind != KIND_SDR10:
        raise GenericFallback(f"{depth}-bit source not recognised as SDR or HLG ({kind or 'unknown'}: {reason}): {summary}")
    if depth != 10:
        raise GenericFallback(f"{depth}-bit SDR source not supported (10-bit only): {summary}")
    tags = (getattr(color, "color_primaries", ""), getattr(color, "color_transfer", ""),
            getattr(color, "color_space", ""))
    if tags != COLOR_TAGS[COLOR_SDR_BT709]:
        raise GenericFallback("10-bit SDR requires complete BT.709 signalling (primaries/transfer/matrix = "
                              f"bt709/bt709/bt709), source has {'/'.join(t or 'brak' for t in tags)}: {summary}")
    if getattr(color, "full_range", None) is None and getattr(color, "color_range", "") not in ("tv", "pc"):
        raise GenericFallback(f"10-bit SDR with unknown range (full/limited): {summary}")
    caps = color_caps() if callable(color_caps) else color_caps
    if caps is None or not int(caps) & tg.COLOR_CAP_SDR10_BT709:
        raise GenericFallback(
            "załadowana biblioteka sc_h_d3d11_generic.dll nie obsługuje 10-bit SDR (brak sc_h_generic_get_color_caps / "
            "SC_H_GENERIC_COLOR_CAP_SDR10_BT709; wymagana wersja P10.53E) — eksport nie zmieni HLG ani nie obniży do 8-bit")
    return True, COLOR_SDR_BT709


def generic_source_color(clips: list[str], ffmpeg_exe: str) -> tuple[bool, str, bool, Any]:
    """Probe every clip; all must share bit depth, signal, tags and range.  (main10, signal, full_range, first)."""
    from src.ffmpeg.hdr_color import probe_video_color
    caps_cache: list[int] = []

    def caps() -> int:
        if not caps_cache:
            try:
                caps_cache.append(tg.loaded_color_caps())
            except Exception as exc:
                raise GenericFallback(f"Generic D3D11 DLL niedostępny: {exc}")
        return caps_cache[0]

    first = None
    decision = None
    key0 = None
    for clip in clips:
        color = probe_video_color(clip, ffmpeg_exe)
        main10, signal = resolve_generic_color(color, caps)
        key = (main10, signal, getattr(color, "color_primaries", None), getattr(color, "color_transfer", None),
               getattr(color, "color_space", None), getattr(color, "color_range", None))
        if first is None:
            first, decision, key0 = color, (main10, signal), key
        elif key != key0:
            other = color.summary() if callable(getattr(color, "summary", None)) else str(clip)
            raise GenericFallback(f"segments differ in bit depth / colour signalling: {other} vs "
                                  f"{first.summary() if callable(getattr(first, 'summary', None)) else clips[0]}")
    return decision[0], decision[1], getattr(first, "color_range", "") == "pc", first


def generic_vbr(video_bitrate: Any) -> tuple[int, int, int]:
    """(target kbps, peak kbps, VBV kbit): 125% peak, two seconds of VBV."""
    from src.ffmpeg.cpu_x265 import parse_bitrate_kbps
    target = parse_bitrate_kbps(video_bitrate)
    if not target:
        raise GenericFallback(f"bitrate {video_bitrate!r} is not parseable")
    return target, max(target + 1, math.ceil(target * 1.25)), target * 2


def fps_fraction(target_fps: float) -> Fraction:
    if abs(target_fps - 29.97) < 0.01 or abs(target_fps - 29.97003) < 0.01:
        return Fraction(30000, 1001)
    return Fraction(target_fps).limit_denominator(1001)


def compute_effective_scale_factors(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    rotation: int = 0,
) -> dict[str, Any]:
    """Compute effective downscale ratios from actual dimensions, orientation, and aspect ratio."""
    sw = int(src_w or 0)
    sh = int(src_h or 0)
    ow = int(out_w or 0)
    oh = int(out_h or 0)
    rot = int(rotation or 0) % 360
    if sw <= 0 or sh <= 0 or ow <= 0 or oh <= 0:
        return {
            "valid": False,
            "scaled": False,
            "src_w": sw,
            "src_h": sh,
            "eff_src_w": sw,
            "eff_src_h": sh,
            "out_w": ow,
            "out_h": oh,
            "rotation": rot,
            "scale_x": 1.0,
            "scale_y": 1.0,
            "max_scale": 1.0,
            "aligned_scale": 1.0,
            "src_aspect": None,
            "out_aspect": None,
            "aspect_mismatch": False,
        }
    eff_sw, eff_sh = (sh, sw) if rot in (90, 270) else (sw, sh)
    scaled = (eff_sw != ow) or (eff_sh != oh)
    scale_x = eff_sw / float(ow)
    scale_y = eff_sh / float(oh)
    max_scale = max(scale_x, scale_y)
    aligned_scale = max(
        max(eff_sw, eff_sh) / float(max(ow, oh)),
        min(eff_sw, eff_sh) / float(min(ow, oh)),
    )
    src_aspect = eff_sw / float(eff_sh)
    out_aspect = ow / float(oh)
    aspect_mismatch = abs(src_aspect - out_aspect) > 0.05
    return {
        "valid": True,
        "scaled": scaled,
        "src_w": sw,
        "src_h": sh,
        "eff_src_w": eff_sw,
        "eff_src_h": eff_sh,
        "out_w": ow,
        "out_h": oh,
        "rotation": rot,
        "scale_x": round(scale_x, 4),
        "scale_y": round(scale_y, 4),
        "max_scale": round(max_scale, 4),
        "aligned_scale": round(aligned_scale, 4),
        "src_aspect": round(src_aspect, 4),
        "out_aspect": round(out_aspect, 4),
        "aspect_mismatch": aspect_mismatch,
    }


def resolve_generic_scaler(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    *,
    rotation: int = 0,
    vendor_id: int = 0,
    device_id: int = 0,
    forced_env: Optional[str] = None,
    allow_bilinear_adaptive: Optional[bool] = None,
) -> tuple[str, dict[str, Any]]:
    """Select per-task Generic base scaler from actual dimensions and target GPU.

    Preserves explicit ``SC_H_GENERIC_SCALER`` / ``TELEM_GENERIC_SCALER`` overrides
    (``lanczos``, ``bilinear``, ``box_lanczos``).
    Gated strictly to hardware-verified GPUs for automatic ``box_lanczos``:
    - AMD gfx90c (0x1002:0x15e7), NVIDIA Quadro P400 (0x10DE:0x1CB3), Intel UHD 730 (0x8086:0x4692):
      large downscales (effective scale > 3.5 and both axes >= 2.0, e.g. 4K -> 480p)
      select ``box_lanczos`` (2x hardware box prefilter + Lanczos-3, P10.59L10b/L10f).
    - Moderate downscales (4K -> 720p at 3.0x, 4K -> 1080p at 2.0x, 1080p -> 480p at 2.25x)
      keep full ``lanczos`` (unless AMD gfx90c opts into ``auto_bilinear`` >2.5x).
    - RTX 5070 Ti, Iris Xe, and all other GPUs keep ``lanczos`` by default.
    """
    from src.sc_h_env import sc_h_env

    metrics = compute_effective_scale_factors(src_w, src_h, out_w, out_h, rotation=rotation)
    vid = int(vendor_id or 0)
    did = int(device_id or 0)
    is_tested_amd = (vid == _AMD_VENDOR_ID and did in _AMD_GFX90C_TESTED_DEVICE_IDS)
    box_lanczos_gpu_tag = _BOX_LANCZOS_VERIFIED_GPUS.get((vid, did), "")
    is_box_lanczos_gpu = bool(box_lanczos_gpu_tag)

    if forced_env is None:
        raw_env = sc_h_env("GENERIC_SCALER", "") or ""
    else:
        raw_env = str(forced_env)
    forced_norm = raw_env.strip().lower()

    if allow_bilinear_adaptive is None:
        opt_in = (sc_h_env("GENERIC_ALLOW_BILINEAR_ADAPTIVE", "") or "").strip().lower() in ("1", "true", "yes", "on")
    else:
        opt_in = bool(allow_bilinear_adaptive)

    pre_w = (metrics["eff_src_w"] + 1) // 2 if metrics["valid"] else 0
    pre_h = (metrics["eff_src_h"] + 1) // 2 if metrics["valid"] else 0
    post_sx = round(metrics["scale_x"] * 0.5, 4) if metrics["valid"] else 1.0
    post_sy = round(metrics["scale_y"] * 0.5, 4) if metrics["valid"] else 1.0
    base_detail = {
        **metrics,
        "vendor_id": f"0x{vid:04x}",
        "device_id": f"0x{did:04x}",
        "tested_amd_gfx90c": is_tested_amd,
        "tested_box_lanczos_gpu": is_box_lanczos_gpu,
        "box_lanczos_gpu_tag": box_lanczos_gpu_tag,
        "threshold": _GENERIC_BOX_LANCZOS_DOWNSCALE_THRESHOLD,
        "bilinear_optin_threshold": _GENERIC_ADAPTIVE_DOWNSCALE_THRESHOLD,
        "env_raw": forced_norm or "auto",
        "prefilter_w": 0,
        "prefilter_h": 0,
        "post_prefilter_scale_x": metrics["scale_x"],
        "post_prefilter_scale_y": metrics["scale_y"],
    }

    def _with_box_meta(detail: dict[str, Any], sel: str) -> dict[str, Any]:
        if sel == "box_lanczos" and metrics["valid"] and metrics["scaled"]:
            return {
                **detail,
                "prefilter_w": pre_w,
                "prefilter_h": pre_h,
                "post_prefilter_scale_x": post_sx,
                "post_prefilter_scale_y": post_sy,
            }
        return detail

    if forced_norm in ("bilinear", "lanczos", "lanczos3", "box_lanczos", "box-lanczos"):
        if forced_norm == "bilinear":
            chosen = "bilinear"
        elif forced_norm in ("box_lanczos", "box-lanczos"):
            chosen = "box_lanczos"
        else:
            chosen = "lanczos"
        return chosen, _with_box_meta(
            {**base_detail, "mode": "forced", "reason": f"forced_by_env:{forced_norm}", "selected": chosen},
            chosen,
        )

    if forced_norm in ("auto_bilinear", "adaptive_bilinear"):
        opt_in = True
    elif forced_norm not in ("", "auto"):
        return "lanczos", {**base_detail, "mode": "default", "reason": f"unknown_env_fallback:{forced_norm}", "selected": "lanczos"}

    if not metrics["valid"]:
        return "lanczos", {**base_detail, "mode": "default", "reason": "unknown_source_dimensions", "selected": "lanczos"}

    if not metrics["scaled"]:
        return "unscaled", {**base_detail, "mode": "unscaled", "reason": "dimensions_match_no_scaling", "selected": "unscaled"}

    if not is_box_lanczos_gpu:
        return "lanczos", {**base_detail, "mode": "default", "reason": "non_target_gpu_keep_lanczos", "selected": "lanczos"}

    effective_scale = max(float(metrics["max_scale"]), float(metrics["aligned_scale"]))
    min_axis_scale = min(float(metrics["scale_x"]), float(metrics["scale_y"]))

    if opt_in and is_tested_amd and effective_scale > _GENERIC_ADAPTIVE_DOWNSCALE_THRESHOLD:
        return "bilinear", {
            **base_detail,
            "mode": "adaptive_bilinear_optin",
            "reason": f"amd_gfx90c_scale_gt_2.5_optin({effective_scale:.3f})",
            "selected": "bilinear",
        }

    if effective_scale > _GENERIC_BOX_LANCZOS_DOWNSCALE_THRESHOLD and min_axis_scale >= 2.0:
        return "box_lanczos", _with_box_meta({
            **base_detail,
            "mode": "adaptive_box_lanczos",
            "reason": f"{box_lanczos_gpu_tag}_large_downscale_gt_3.5({effective_scale:.3f})",
            "selected": "box_lanczos",
        }, "box_lanczos")

    return "lanczos", {
        **base_detail,
        "mode": "adaptive_threshold",
        "reason": f"scale_le_3.5_or_min_axis_lt_2.0({effective_scale:.3f},min={min_axis_scale:.3f})",
        "selected": "lanczos",
    }


def _read_win32_env_exact(name: str) -> tuple[bool, Optional[str]]:
    if sys.platform != "win32":
        return (name in os.environ, os.environ.get(name))
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_env = kernel32.GetEnvironmentVariableW
        get_env.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        get_env.restype = ctypes.c_uint32
        kernel32.SetLastError(0)
        needed = get_env(name, None, 0)
        err = ctypes.get_last_error()
        if needed == 0:
            if err == 0:
                return True, ""
            return False, None
        buf = ctypes.create_unicode_buffer(needed + 1)
        copied = get_env(name, buf, needed + 1)
        if copied == 0 and ctypes.get_last_error() == 203:  # ERROR_ENVVAR_NOT_FOUND
            return False, None
        return True, buf.value
    except Exception:
        return (name in os.environ, os.environ.get(name))


@contextlib.contextmanager
def _scoped_generic_scaler_env(scaler: str) -> Iterator[None]:
    """Apply ``SC_H_GENERIC_SCALER`` only for ``sc_h_generic_pipeline_open`` and restore prior env."""
    from src.sc_h_env import _propagate_windows_crt_env, sc_h_env_set

    norm = str(scaler).strip().lower()
    if norm == "bilinear":
        desired = "bilinear"
    elif norm in ("box_lanczos", "box-lanczos"):
        desired = "box_lanczos"
    else:
        desired = "lanczos"
    with _GENERIC_SCALER_OPEN_LOCK:
        py_sc_present = "SC_H_GENERIC_SCALER" in os.environ
        py_sc_val = os.environ.get("SC_H_GENERIC_SCALER")
        py_leg_present = "TELEM_GENERIC_SCALER" in os.environ
        py_leg_val = os.environ.get("TELEM_GENERIC_SCALER")
        w32_sc_present, w32_sc_val = _read_win32_env_exact("SC_H_GENERIC_SCALER")
        w32_leg_present, w32_leg_val = _read_win32_env_exact("TELEM_GENERIC_SCALER")
        try:
            sc_h_env_set("GENERIC_SCALER", desired, sync_legacy=True, propagate_crt=True)
            yield
        finally:
            if py_sc_present and py_sc_val is not None:
                os.environ["SC_H_GENERIC_SCALER"] = py_sc_val
            else:
                os.environ.pop("SC_H_GENERIC_SCALER", None)
            if py_leg_present and py_leg_val is not None:
                os.environ["TELEM_GENERIC_SCALER"] = py_leg_val
            else:
                os.environ.pop("TELEM_GENERIC_SCALER", None)
            _propagate_windows_crt_env("SC_H_GENERIC_SCALER", w32_sc_val if w32_sc_present else None)
            _propagate_windows_crt_env("TELEM_GENERIC_SCALER", w32_leg_val if w32_leg_present else None)


def plan_generic_export(
    ffmpeg_exe: str,
    input_files: Any,
    video_timeline: Any,
    layout: dict,
    render_w: int,
    render_h: int,
    target_fps: float,
    video_bitrate: Any,
    container_rotation: int,
    rotation_degrees: int,
    encoder_profile: str = "balanced",
    requested_adapter: Optional[str] = None,
) -> GenericPlan:
    """Raises GenericFallback with the reason when the CPU path must be used."""
    from src.sc_h_env import sc_h_env

    if (sc_h_env("GENERIC_FORCE_CPU", "") or "").strip() == "1":
        raise GenericFallback("SC_H_GENERIC_FORCE_CPU=1 (diagnostic)")
    clips = ([str(c.path) for c in video_timeline.clips]
             if video_timeline is not None and getattr(video_timeline, "clip_count", 0)
             else ([str(p) for p in input_files] if isinstance(input_files, (list, tuple)) else [str(input_files)]))
    segments = []
    if layout.get("cut_regions") or len(clips) > 1:
        if video_timeline is None:
            raise GenericFallback("native segments require the project VideoTimeline")
        from src.ffmpeg.kept_segments import plan_kept_segments
        segments = plan_kept_segments(video_timeline, layout.get("cut_regions") or [], target_fps, ffmpeg_exe)
        if any(abs(float(c.fps) - target_fps) > 0.001 for c in video_timeline.clips):
            raise GenericFallback("native segments require matching CFR source rates")
        try:
            loaded_abi = tg.loaded_generic_abi()
        except Exception as exc:
            raise GenericFallback(f"Generic D3D11 DLL niedostępny: {exc}")
        if loaded_abi < 2:
            raise GenericFallback(
                f"Generic D3D11 DLL w wersji ABI {loaded_abi} nie obsługuje natywnych wycięć (wymaga ABI v2) — "
                "eksport z wycięciami zostanie wykonany ścieżką CPU (x265)."
            )
    rotation = int(container_rotation or 0) % 360
    if rotation not in (0, 180) or int(rotation_degrees or 0) % 360 not in (0, rotation):
        raise GenericFallback(f"rotation container={container_rotation} user={rotation_degrees} not supported in P0")

    main10, color_signal, full_range, _color = generic_source_color(clips, ffmpeg_exe)
    print(f"[GENERIC D3D11 COLOR] source={getattr(_color, 'kind', '?')} main10={int(main10)} "
          f"signal={color_signal} tags={'/'.join(COLOR_TAGS[color_signal])} range={'pc' if full_range else 'tv'}",
          flush=True)

    target, peak, vbv = generic_vbr(video_bitrate)
    if requested_adapter is not None and str(requested_adapter).strip() != "":
        sel = tg.resolve_generic_selection(render_w, render_h, main10, target, str(requested_adapter).strip())
    else:
        sel = tg.resolve_generic_selection(render_w, render_h, main10, target)
    summary = sel.summary()
    print(f"[GENERIC D3D11 SELECTION] {json.dumps(summary, default=str)}", flush=True)
    if sel.fallback_cpu or not sel.encoder:
        need = ("HEVC Main10 (HLG preserve)" if color_signal == COLOR_HLG_BT2020 else "HEVC Main10 (10-bit SDR BT.709)") \
            if main10 else "HEVC Main"
        raise GenericFallback(f"{sel.reason}; required {need}")
    from src.ffmpeg.generic_gpu_hud import generic_gpu_hud_enabled, verify_gpu_hud_readiness
    if generic_gpu_hud_enabled():
        verify_gpu_hud_readiness(tg.load_generic_dll(), sel.adapter)
    fps = fps_fraction(target_fps)
    diagnostic_only = any(p.get("ok") and p.get("amf_main10_gate_overridden") for p in sel.probes)
    if diagnostic_only:
        print("[GENERIC D3D11] DIAGNOSTIC ONLY: hevc_amf Main10 passed only with "
              "SC_H_GENERIC_AMF_MAIN10_GATE=override; not a production result", flush=True)
    src_w = int(getattr(_color, "width", 0) or 0)
    src_h = int(getattr(_color, "height", 0) or 0)
    scaler, scaler_detail = resolve_generic_scaler(
        src_w, src_h, render_w, render_h,
        rotation=rotation,
        vendor_id=int(getattr(sel.adapter, "vendor_id", 0) or 0),
        device_id=int(getattr(sel.adapter, "device_id", 0) or 0),
    )
    pre_str = (
        f"{scaler_detail.get('prefilter_w')}x{scaler_detail.get('prefilter_h')}"
        if scaler_detail.get("prefilter_w")
        else "none"
    )
    print(f"[GENERIC D3D11 SCALER] selected={scaler} src={src_w}x{src_h} prefilter={pre_str} out={render_w}x{render_h} "
          f"scale={scaler_detail.get('scale_x')}x{scaler_detail.get('scale_y')} max_scale={scaler_detail.get('max_scale')} "
          f"post_prefilter={scaler_detail.get('post_prefilter_scale_x')}x{scaler_detail.get('post_prefilter_scale_y')} "
          f"mode={scaler_detail.get('mode')} reason={scaler_detail.get('reason')} vendor={scaler_detail.get('vendor_id')} "
          f"device={scaler_detail.get('device_id')}", flush=True)
    return GenericPlan(
        input_path=str(Path(clips[0]).resolve()), adapter_index=sel.adapter.index, adapter_name=sel.adapter.name,
        encoder=sel.encoder, main10=main10, full_range=full_range, out_w=render_w, out_h=render_h,
        fps_num=fps.numerator, fps_den=fps.denominator, target_kbps=target, max_kbps=peak, buffer_kbits=vbv,
        rotation=rotation, selection=summary, diagnostic_only=diagnostic_only,
        encoder_profile=encoder_profile, segments=segments, color_signal=color_signal,
        src_w=src_w, src_h=src_h, scaler=scaler, scaler_detail=scaler_detail)


def _audio_duration_s(ffprobe: str, path: str) -> Optional[float]:
    from src.ffmpeg.live_av_mux import audio_stream_duration_s
    return audio_stream_duration_s(ffprobe, path)


def _last_frame_ts_args(ts_args: list[str], plan: GenericPlan, total_frames: int, audio_dur: Optional[float]) -> list[str]:
    """Keep the final frame of a film whose audio ends inside it (see live_av_mux.last_frame_ts_args)."""
    from src.ffmpeg.live_av_mux import last_frame_ts_args
    return last_frame_ts_args(ts_args, plan.fps_num, plan.fps_den, total_frames, audio_dur)


def build_mux_cmd(ffmpeg_exe: str, plan: GenericPlan, output_file: str, duration_s: float,
                  inline_gpmf_plan: Any = None, total_frames: int = 0,
                  preview_port: Optional[int] = None, preview_fps: float = 2.0,
                  preview_w: int = 960, preview_h: int = 540) -> tuple[list[str], str]:
    from src.ffmpeg.gpmf_export import inline_gpmf_mux_args
    from src.ffmpeg.live_av_mux import AudioSegment, build_live_audio_inputs, raw_video_timestamp_args, shortest_args
    from src.mp4_edit_list import exact_audio_seek_args

    ffprobe = str(Path(ffmpeg_exe).with_name("ffprobe.exe"))
    audio_segments = ([AudioSegment(path=s.path, start_s=s.start, duration_s=s.duration) for s in plan.segments]
                      if plan.segments else [AudioSegment(path=plan.input_path)])
    audio = build_live_audio_inputs(audio_segments, first_input_index=1,
                                    ffprobe_exe=ffprobe if os.path.exists(ffprobe) else "ffprobe")
    if plan.segments:
        from src.ffmpeg.live_mux_common import LiveAudioInputs
        if any(s.has_audio for s in plan.segments):
            args, graphs = [], []
            rate = Fraction(plan.fps_num, plan.fps_den)
            for i, s in enumerate(plan.segments):
                samples = round((s.output_first+s.frames)*48000/rate) - round(s.output_first*48000/rate)
                if s.has_audio:
                    # Seeking to 0 skips the AAC priming packet in front of a clip cut or encoded by
                    # FFmpeg; the sound of the whole clip would then start one packet (21 ms) early.
                    seek = [*exact_audio_seek_args(s.path), '-ss', f'{s.start:.9f}'] if s.start > 0 else []
                    args += [*seek, '-t', f'{s.duration:.9f}', '-i', s.path]
                else:
                    args += ['-f', 'lavfi', '-t', f'{s.duration:.9f}', '-i', 'anullsrc=r=48000:cl=stereo']
                graphs.append(f'[{i+1}:a]aresample=48000,aformat=channel_layouts=stereo,'
                              f'apad,atrim=end_sample={samples},asetpts=N/SR/TB[as{i}]')
            graphs.append(''.join(f'[as{i}]' for i in range(len(plan.segments))) +
                          f'concat=n={len(plan.segments)}:v=0:a=1,asettb=1/48000,asetpts=N[aout]')
            audio = LiveAudioInputs(input_args=args, map_args=['-filter_complex', ';'.join(graphs), '-map', '[aout]'],
                                    codec_args=['-c:a', 'aac', '-b:a', '192k'], input_count=len(plan.segments),
                                    mode='retained_segments_live')
        else:
            audio = LiveAudioInputs()
    gpmf_inputs, gpmf_maps = inline_gpmf_mux_args(inline_gpmf_plan, 1 + audio.input_count)
    ts_args = raw_video_timestamp_args(ffmpeg_exe, "hevc", plan.fps_num, plan.fps_den, required=True)
    shortest = [] if gpmf_maps else ["-shortest"]
    if audio.has_audio and not gpmf_maps and total_frames:
        if plan.segments:
            rate = Fraction(plan.fps_num, plan.fps_den)
            last_seg = plan.segments[-1]
            total_samples = round((last_seg.output_first + last_seg.frames) * 48000 / rate)
            seg_audio_dur = total_samples / 48000.0
            ts_args = _last_frame_ts_args(ts_args, plan, total_frames, seg_audio_dur)
        else:
            audio_dur = _audio_duration_s(ffprobe, plan.input_path)
            ts_args = _last_frame_ts_args(ts_args, plan, total_frames, audio_dur)
            shortest = shortest_args(plan.fps_num, plan.fps_den, total_frames, audio_dur)
    primaries, transfer, matrix = COLOR_TAGS[plan.signal]  # P10.53E: follows the signal, not the bit depth
    color = ["-color_primaries", primaries, "-color_trc", transfer, "-colorspace", matrix,
             "-color_range", "pc" if plan.full_range else "tv"]
    cmd = [
        ffmpeg_exe, "-y", "-nostats", "-v", "warning", "-progress", "pipe:1",
        *(["-display_rotation:v:0", str(plan.rotation)] if plan.rotation else []),
        "-r", f"{plan.fps_num}/{plan.fps_den}", "-f", "hevc", *ts_args, "-i", "pipe:0",
        *audio.input_args, *gpmf_inputs,
        "-map", "0:v:0", *audio.map_args, *gpmf_maps,
        "-c:v", "copy", *(audio.codec_args if audio.has_audio else ["-an"]),
        *shortest,
        "-t", f"{duration_s:.6f}",
        *color, "-tag:v", "hvc1",
        str(output_file),
    ]
    if preview_port is not None:
        cmd.extend([
            "-map", "0:v:0",
            "-vf", f"fps={float(preview_fps):g},scale={int(preview_w)}:{int(preview_h)}",
            "-pix_fmt", "bgra",
            "-f", "rawvideo",
            f"tcp://127.0.0.1:{int(preview_port)}",
        ])
    return cmd, audio.mode if audio.has_audio else "none"


def _merge_boxes_to_rects(
    boxes: list[tuple[int, int, int, int]],
    width: int,
    height: int,
    grid: int = 16,
) -> list[tuple[int, int, int, int]]:
    """Union bounding boxes (x1, y1, x2, y2) on a ``grid`` px grid into non-overlapping (x, y, w, h) rects."""
    import numpy as np

    gw, gh = (width + grid - 1) // grid, (height + grid - 1) // grid
    cells = np.zeros((gh, gw), dtype=bool)
    for x1, y1, x2, y2 in boxes:
        if x2 <= x1 or y2 <= y1:
            continue
        cx1 = max(0, x1 // grid)
        cy1 = max(0, y1 // grid)
        cx2 = min(gw, (x2 + grid - 1) // grid)
        cy2 = min(gh, (y2 + grid - 1) // grid)
        if cx2 > cx1 and cy2 > cy1:
            cells[cy1:cy2, cx1:cx2] = True
    rects: list[tuple[int, int, int, int]] = []
    open_runs: dict[tuple[int, int], int] = {}
    for cy in range(gh + 1):
        runs = set()
        if cy < gh:
            row = cells[cy]
            cx = 0
            while cx < gw:
                if row[cx]:
                    start = cx
                    while cx < gw and row[cx]:
                        cx += 1
                    runs.add((start, cx))
                else:
                    cx += 1
        for run in list(open_runs):
            if run not in runs:
                y0 = open_runs.pop(run) * grid
                x0 = run[0] * grid
                rects.append((x0, y0, min(width, run[1] * grid) - x0, min(height, cy * grid) - y0))
        for run in runs:
            open_runs.setdefault(run, cy)
    return rects


def _extract_telemetry_ranges(provider: Any) -> dict[str, tuple[float, float]]:
    """Extract observed (min, max) numeric ranges from a PreparedHUDFrameProvider cache."""
    if provider is None:
        return {}
    cache = getattr(provider, "cache", None)
    if cache is None:
        return {}
    import numpy as np

    ranges: dict[str, tuple[float, float]] = {}
    cols = getattr(cache, "columns", None)
    if isinstance(cols, dict):
        for col_name, arr in cols.items():
            try:
                a = np.asarray(arr, dtype=np.float64)
                finite = a[np.isfinite(a)]
                if finite.size > 0:
                    ranges[str(col_name)] = (float(np.min(finite)), float(np.max(finite)))
            except Exception:
                continue
        return ranges

    records = getattr(cache, "records", None)
    static = getattr(cache, "static", None)
    if not records:
        return ranges

    scalar_map = {
        "speed": "speed_value",
        "dist": "distance_m",
        "alt": "alt_value",
        "iso": "iso_value",
        "exposure": "exposure_value",
        "temp": "temp_value",
        "heading_compass": "compass_heading_value",
        "slope": "slope_value",
    }
    for cname, attr in scalar_map.items():
        vals = [float(v) for r in records if (v := getattr(r, attr, None)) is not None]
        if vals:
            ranges[cname] = (min(vals), max(vals))

    std_names = ("power", "atemp", "hr", "cad", "battery")
    for idx, name in enumerate(std_names):
        vals = [
            float(r.std_vals[idx])
            for r in records
            if len(getattr(r, "std_vals", ())) > idx and r.std_vals[idx] is not None
        ]
        if vals:
            ranges[f"std_{name}"] = (min(vals), max(vals))

    if static is not None:
        for group, keys_attr, vals_attr in (
            ("fit", "fit_keys", "fit_vals"),
            ("dyn", "dynamic_keys", "dynamic_vals"),
            ("lean", "lean_keys", "lean_vals"),
        ):
            keys = getattr(static, keys_attr, ()) or ()
            for idx, k in enumerate(keys):
                vals = [
                    float(v)
                    for r in records
                    if (arr := getattr(r, vals_attr, None)) is not None and len(arr) > idx and (v := arr[idx]) is not None
                ]
                if vals:
                    ranges[f"{group}_{k}"] = (min(vals), max(vals))
    return ranges


_SUPPORTED_GENERIC_RECT_FORMS = frozenset({
    "text", "bar", "segment_bar", "ruler", "gauge", "compass", "lean", "chart",
    "map", "static_map", "moving_map", "time_display",
    "TEXT", "SUWAK", "LICZNIK",
})

_VALIDATED_HUD_RECTS_LOCK = threading.Lock()
_VALIDATED_HUD_RECTS_CACHE: dict[tuple, tuple[Optional[list[tuple[int, int, int, int]]], dict[str, Any]]] = {}
_PREVAL_LOCK = threading.Lock()
_PREVAL_INFLIGHT: dict[tuple, threading.Event] = {}


def _resolve_generic_hud_font_path(font_path: Optional[str]) -> Optional[str]:
    from src.gui.layout_manager import resolve_font_path

    return resolve_font_path(font_path or "Arial") or None


def _font_signature(font_path: Optional[str]) -> tuple[str, int, int]:
    resolved = _resolve_generic_hud_font_path(font_path)
    if not resolved:
        return (str(font_path or ""), -1, -1)
    try:
        st = os.stat(resolved)
        return (os.path.normcase(os.path.abspath(resolved)), int(st.st_size), int(st.st_mtime_ns))
    except OSError:
        return (os.path.normcase(os.path.abspath(resolved)), -1, -1)


def _layout_hud_signature(layout: dict) -> str:
    import hashlib
    if isinstance(layout, dict) and "cut_regions" in layout:
        clean = {k: v for k, v in layout.items() if k != "cut_regions"}
    else:
        clean = layout
    return hashlib.sha256(
        json.dumps(clean, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


_NUMERIC_TEXT_PROBE_RANGE = (-888.8, 8888.8)


def _hud_widget_range(
    key: str,
    cfg: dict,
    telemetry_ranges: Optional[dict[str, tuple[float, float]]] = None,
    auto_ranges: Optional[dict[str, tuple[float, float]]] = None,
) -> tuple[float, float]:
    if auto_ranges and key in auto_ranges:
        lo, hi = float(auto_ranges[key][0]), float(auto_ranges[key][1])
    else:
        lo = float(cfg.get("min_val", 0.0) if cfg.get("min_val") is not None else 0.0)
        hi = float(cfg.get("max_val", 100.0) if cfg.get("max_val") is not None else 100.0)
    if telemetry_ranges:
        col_map = {
            "speed_visual": "speed", "speed_text": "speed",
            "dist_visual": "dist", "dist_text": "dist",
            "alt_visual": "alt", "alt_text": "alt",
            "iso_text": "iso", "exposure_text": "exposure", "temp_text": "temp",
            "compass": "heading_compass", "slope_text": "slope",
            "power_text": "std_power", "atemp_text": "std_atemp",
            "hr_text": "std_hr", "cad_text": "std_cad", "battery_text": "std_battery",
        }
        cnames = [f"ind_{key}", f"fit_{key}", f"dyn_{key}", f"lean_{key}"]
        if key in col_map:
            cnames.insert(0, col_map[key])
        for cn in cnames:
            if cn in telemetry_ranges:
                tlo, thi = telemetry_ranges[cn]
                if key in ("dist_visual", "dist_text", "fit_distance_text"):
                    tlo, thi = tlo / 1000.0, thi / 1000.0
                lo = min(lo, float(tlo))
                hi = max(hi, float(thi))
                break
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


def _build_rect_cache_keys(
    layout: dict,
    width: int,
    height: int,
    rot180: bool,
    font_path: Optional[str],
    grid: int,
    pad: int,
    max_area_pct: float,
    telemetry_ranges: Optional[dict[str, tuple[float, float]]],
    auto_ranges: Optional[dict[str, tuple[float, float]]],
) -> tuple[tuple, tuple]:
    layout_sig = _layout_hud_signature(layout)
    font_sig = _font_signature(font_path)
    auto_sig = tuple(sorted((k, round(float(v[0]), 3), round(float(v[1]), 3)) for k, v in (auto_ranges or {}).items()))
    tel_sig = tuple(sorted((k, round(float(v[0]), 3), round(float(v[1]), 3)) for k, v in (telemetry_ranges or {}).items()))
    base_key = (
        layout_sig, int(width), int(height), bool(rot180), font_sig,
        int(grid), int(pad), round(float(max_area_pct), 4), auto_sig,
    )
    return base_key + (tel_sig,), base_key


def _ranges_covered(
    layout: dict,
    probed_ranges: Optional[dict[str, tuple[float, float]]],
    telemetry_ranges: Optional[dict[str, tuple[float, float]]],
    auto_ranges: Optional[dict[str, tuple[float, float]]],
) -> bool:
    if not isinstance(probed_ranges, dict) or not isinstance(layout, dict):
        return False
    indicators = layout.get("indicators") or {}
    avail = layout.get("_indicator_availability")
    for key, cfg in indicators.items():
        if not isinstance(cfg, dict) or not cfg.get("enabled", True):
            continue
        if avail is not None and not avail.get(key, True):
            continue
        if key == "time_display":
            continue
        form = str(cfg.get("form", "text") or "text")
        if form in ("map", "static_map", "moving_map"):
            continue
        if key not in probed_ranges:
            return False
        plo, phi = probed_ranges[key]
        req_lo, req_hi = _hud_widget_range(key, cfg, telemetry_ranges, auto_ranges)
        if req_lo < plo - 1e-6 or req_hi > phi + 1e-6:
            return False
    return True


def _extract_ctx_telemetry_ranges(ctx: Optional[dict]) -> dict[str, tuple[float, float]]:
    """Best-effort min/max extraction from GUI HUD preparation ctx (without waiting for PreparedHUD)."""
    if not isinstance(ctx, dict):
        return {}
    ranges: dict[str, tuple[float, float]] = {}

    def _minmax(samples: Any, col: int = 1) -> Optional[tuple[float, float]]:
        if not samples:
            return None
        lo = None
        hi = None
        for row in samples:
            try:
                v = row[col] if isinstance(row, (tuple, list)) else row
                if v is None:
                    continue
                fv = float(v)
                if lo is None or fv < lo:
                    lo = fv
                if hi is None or fv > hi:
                    hi = fv
            except Exception:
                continue
        return (lo, hi) if lo is not None and hi is not None else None

    for key, sample_key, col in (
        ("speed", "speed_samples", 1),
        ("alt", "alt_samples", 1),
        ("iso", "iso_samples", 1),
        ("exposure", "exposure_samples", 1),
        ("temp", "temperature_samples", 1),
    ):
        mm = _minmax(ctx.get(sample_key), col)
        if mm is not None:
            ranges[key] = mm

    track = ctx.get("track_samples")
    if track:
        try:
            d0 = float(track[0][1])
            d1 = float(track[-1][1])
            ranges["dist"] = (min(0.0, d0, d1), max(0.0, d0, d1))
        except Exception:
            pass
    elif ctx.get("max_distance_m"):
        try:
            ranges["dist"] = (0.0, max(0.0, float(ctx["max_distance_m"])))
        except Exception:
            pass

    fit = ctx.get("fit_data") or {}
    if isinstance(fit, dict):
        std_alias = {
            "power": "std_power", "atemp": "std_atemp", "heart_rate": "std_hr",
            "hr": "std_hr", "cadence": "std_cad", "cad": "std_cad",
            "battery": "std_battery", "bat": "std_battery",
        }
        for fit_key, series in fit.items():
            if not isinstance(series, (list, tuple)) or not series:
                continue
            mm = _minmax(series, 1)
            if mm is None:
                continue
            fk = str(fit_key)
            cname = std_alias.get(fk)
            if cname and cname not in ranges:
                ranges[cname] = mm
            ranges.setdefault(f"fit_{fk}", mm)
            ranges.setdefault(f"fit_fit_{fk}_text", mm)
    return ranges


def lookup_cached_generic_hud_rects(
    layout: dict,
    width: int,
    height: int,
    rot180: bool,
    font_path: Optional[str] = None,
    telemetry_ranges: Optional[dict[str, tuple[float, float]]] = None,
    auto_ranges: Optional[dict[str, tuple[float, float]]] = None,
    grid: int = 16,
    pad: int = 32,
    max_area_pct: float = 85.0,
) -> tuple[bool, Optional[list[tuple[int, int, int, int]]], Optional[dict[str, Any]]]:
    """O(1) non-blocking cache lookup. Returns ``(hit, rects, report)``."""
    if not isinstance(layout, dict) or width <= 0 or height <= 0:
        return False, None, None
    t0 = time.perf_counter()
    try:
        cache_key, base_key = _build_rect_cache_keys(
            layout, width, height, rot180, font_path, grid, pad, max_area_pct, telemetry_ranges, auto_ranges
        )
    except Exception:
        return False, None, None
    with _VALIDATED_HUD_RECTS_LOCK:
        cached_entry = _VALIDATED_HUD_RECTS_CACHE.get(cache_key)
        if cached_entry is None:
            for entry in _VALIDATED_HUD_RECTS_CACHE.values():
                c_rects, c_rep = entry
                if c_rep.get("_base_key") == base_key and c_rep.get("validated"):
                    if _ranges_covered(layout, c_rep.get("probed_ranges"), telemetry_ranges, auto_ranges):
                        cached_entry = entry
                        break
    if cached_entry is None:
        return False, None, None
    c_rects, c_rep = cached_entry
    rep_copy = {k: v for k, v in c_rep.items() if k != "_base_key"}
    rep_copy["cached"] = True
    rep_copy["validation_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return True, (list(c_rects) if c_rects is not None else None), rep_copy


_AMD_PREVAL_LOCK = threading.Lock()
_AMD_PREVAL_ELIGIBLE: Optional[bool] = None
_INTEL_PREVAL_ELIGIBLE: Optional[bool] = None


def _is_amd_amf_native_eligible() -> bool:
    global _AMD_PREVAL_ELIGIBLE
    with _AMD_PREVAL_LOCK:
        cached = _AMD_PREVAL_ELIGIBLE
    if cached is not None:
        return cached
    eligible = False
    try:
        from src.ffmpeg.generic_d3d11 import candidate_encoders, enumerate_adapters, select_adapter
        adapters = enumerate_adapters()
        adapter = select_adapter(adapters)
        eligible = bool(
            adapter is not None
            and int(adapter.vendor_id) == 0x1002
            and bool(adapter.compositor_ok)
            and "amf_native" in candidate_encoders(adapter)
        )
    except Exception:
        eligible = False
    with _AMD_PREVAL_LOCK:
        _AMD_PREVAL_ELIGIBLE = eligible
    return eligible


def _is_intel_qsv_eligible() -> bool:
    """Check prevalidation eligibility in the worker, without probing on the GUI thread."""
    global _INTEL_PREVAL_ELIGIBLE
    if _INTEL_PREVAL_ELIGIBLE is not None:
        return _INTEL_PREVAL_ELIGIBLE
    try:
        from src.ffmpeg.generic_d3d11 import candidate_encoders, enumerate_adapters, select_adapter
        adapter = select_adapter(enumerate_adapters())
        # The adapter does not change within a session; without this every readiness event on an
        # NVIDIA host created D3D11 devices again (~280 ms in the driver, P10.61F2).
        _INTEL_PREVAL_ELIGIBLE = bool(adapter is not None and int(adapter.vendor_id) == 0x8086
                                      and adapter.compositor_ok and "hevc_qsv" in candidate_encoders(adapter))
        return _INTEL_PREVAL_ELIGIBLE
    except Exception:
        return False


def prevalidate_generic_hud_rects_async(
    layout: dict,
    width: int,
    height: int,
    rot180: bool,
    font_path: Optional[str] = None,
    telemetry_ranges: Optional[dict[str, tuple[float, float]]] = None,
    auto_ranges: Optional[dict[str, tuple[float, float]]] = None,
    grid: int = 16,
    pad: int = 32,
    max_area_pct: float = 85.0,
    require_amd: bool = False,
    require_auto: bool = False,
) -> bool:
    """Ensure rect validation runs in a background daemon thread without blocking callers.

    Returns ``True`` if a matching validated entry is already cached, ``False`` if
    validation was queued or is already running in the background.
    """
    if not isinstance(layout, dict) or width <= 0 or height <= 0:
        return False
    if require_amd and _AMD_PREVAL_ELIGIBLE is False:
        return False
    if require_auto and _AMD_PREVAL_ELIGIBLE is False and _INTEL_PREVAL_ELIGIBLE is False:
        return False
    hit, _, _ = lookup_cached_generic_hud_rects(
        layout, width, height, rot180=rot180, font_path=font_path,
        telemetry_ranges=telemetry_ranges, auto_ranges=auto_ranges,
        grid=grid, pad=pad, max_area_pct=max_area_pct,
    )
    if hit:
        return True
    try:
        cache_key, _ = _build_rect_cache_keys(
            layout, width, height, rot180, font_path, grid, pad, max_area_pct, telemetry_ranges, auto_ranges
        )
    except Exception:
        return False

    import copy
    layout_snap = copy.deepcopy(layout)
    tel_snap = dict(telemetry_ranges) if telemetry_ranges else None
    auto_snap = dict(auto_ranges) if auto_ranges else None

    with _PREVAL_LOCK:
        if cache_key in _PREVAL_INFLIGHT:
            return False
        done_ev = threading.Event()
        _PREVAL_INFLIGHT[cache_key] = done_ev

    def _run() -> None:
        try:
            if require_amd and not _is_amd_amf_native_eligible():
                return
            if require_auto and not (_is_amd_amf_native_eligible() or _is_intel_qsv_eligible()):
                return
            rects, rep = build_and_validate_generic_hud_rects(
                layout_snap, width, height, rot180=rot180, font_path=font_path,
                grid=grid, pad=pad, telemetry_ranges=tel_snap, auto_ranges=auto_snap,
                max_area_pct=max_area_pct,
            )
            print(
                f"[GENERIC HUD RECTS PREVAL] done validated={rep.get('validated')} "
                f"reason={rep.get('reason')} size={width}x{height} rot180={bool(rot180)} "
                f"rects={rep.get('rect_count', 0)} area={rep.get('area_pct', 100.0):.1f}% "
                f"ms={rep.get('validation_ms', 0.0)}",
                flush=True,
            )
        except Exception as exc:
            print(f"[GENERIC HUD RECTS PREVAL] error={exc!r}", flush=True)
        finally:
            done_ev.set()
            with _PREVAL_LOCK:
                _PREVAL_INFLIGHT.pop(cache_key, None)

    threading.Thread(target=_run, name="GenericHudRectPreval", daemon=True).start()
    return False


def maybe_prevalidate_generic_hud_rects_for_ctx(
    ctx: Optional[dict],
    target_w: int,
    target_h: int,
    provider: Any = None,
) -> None:
    """Trigger background rect pre-validation alongside GUI HUD/video preparation."""
    from src.sc_h_env import sc_h_env

    if not isinstance(ctx, dict) or target_w <= 0 or target_h <= 0:
        return
    env_raw = (sc_h_env("GENERIC_HUD_RECTS", "") or "").strip().lower()
    if env_raw in ("0", "false", "off", "full"):
        return
    if (sc_h_env("GENERIC_GPU_HUD", "") or "").strip().lower() in ("1", "true", "on"):
        return
    try:
        if generic_hud_mode() != "full":
            return
    except ValueError:
        return
    layout = ctx.get("layout")
    if not isinstance(layout, dict):
        return
    tel_ranges = _extract_telemetry_ranges(provider) if provider is not None else _extract_ctx_telemetry_ranges(ctx)
    prevalidate_generic_hud_rects_async(
        layout=layout,
        width=int(target_w),
        height=int(target_h),
        rot180=bool(ctx.get("hud_rotate_180")),
        font_path=ctx.get("font_path"),
        telemetry_ranges=tel_ranges or None,
        require_auto=True,
    )


def build_and_validate_generic_hud_rects(
    layout: dict,
    width: int,
    height: int,
    rot180: bool,
    font_path: Optional[str] = None,
    grid: int = 16,
    pad: int = 32,
    telemetry_ranges: Optional[dict[str, tuple[float, float]]] = None,
    auto_ranges: Optional[dict[str, tuple[float, float]]] = None,
    max_area_pct: float = 85.0,
) -> tuple[Optional[list[tuple[int, int, int, int]]], dict[str, Any]]:
    """Compute and prove non-overlapping HUD upload rectangles using real Pillow probes.

    Measures rendered RGBA widget extents across min / max / negative / rotary /
    missing / custom-text probe sweeps, handles top-left ``map``/``static_map``
    and centered ``custom_texts`` anchoring accurately, applies safety padding
    (>= 40 px), and verifies zero pixels (all 4 RGBA channels) fall outside the
    merged rectangle mask.  Returns ``(rects, report)``; ``rects`` is ``None``
    on any failure (triggering safe full-canvas fallback).
    """
    report: dict[str, Any] = {
        "validated": False,
        "reason": "uninitialized",
        "width": int(width),
        "height": int(height),
        "rot180": bool(rot180),
        "pad": int(pad),
        "grid": int(grid),
        "probe_frames": 0,
        "violating_pixels": 0,
        "rect_count": 0,
        "area_pct": 100.0,
        "widgets": [],
        "cached": False,
        "validation_ms": 0.0,
    }
    if not isinstance(layout, dict) or width <= 0 or height <= 0:
        report["reason"] = "invalid_layout_or_dimensions"
        return None, report

    t_val0 = time.perf_counter()
    hit, c_rects, c_rep = lookup_cached_generic_hud_rects(
        layout, width, height, rot180=rot180, font_path=font_path,
        telemetry_ranges=telemetry_ranges, auto_ranges=auto_ranges,
        grid=grid, pad=pad, max_area_pct=max_area_pct,
    )
    if hit and c_rep is not None:
        return c_rects, c_rep

    try:
        cache_key, base_key = _build_rect_cache_keys(
            layout, width, height, rot180, font_path, grid, pad, max_area_pct, telemetry_ranges, auto_ranges
        )
    except Exception:
        cache_key, base_key = None, None

    try:
        import numpy as np
        from PIL import Image
        from src.indicators.compositor import compose_overlay, _effective_indicator_cfg, _REMOVED_LEGACY_KEYS
        from src.indicators.helpers import apply_map_pitch, apply_map_shape, s as scale_px
        from src.indicators.rotated_paste import rotated_paste
        from src.map_attribution import apply_map_attribution
    except Exception as exc:
        report["reason"] = f"import_failed:{exc!r}"
        return None, report

    font_path = _resolve_generic_hud_font_path(font_path)
    if not font_path or not os.path.exists(str(font_path)):
        report["reason"] = "font_not_found"
        return None, report

    indicators = layout.get("indicators") or {}
    custom_texts = layout.get("custom_texts") or []
    avail = layout.get("_indicator_availability")

    active_non_map_keys: list[str] = []
    active_dynamic_keys: list[str] = []
    active_map_keys: list[str] = []
    for key, cfg in indicators.items():
        if key in _REMOVED_LEGACY_KEYS:
            continue
        if not isinstance(cfg, dict) or not cfg.get("enabled", True):
            continue
        if avail is not None and not avail.get(key, True):
            continue
        form = str(cfg.get("form", "time_display" if key == "time_display" else "text") or "text")
        if form not in _SUPPORTED_GENERIC_RECT_FORMS:
            report["reason"] = f"unsupported_form:{key}:{form}"
            return None, report
        report["widgets"].append(key)
        if key != "time_display" and form in ("map", "static_map", "moving_map"):
            active_map_keys.append(key)
        else:
            active_non_map_keys.append(key)
            if key != "time_display" and form != "chart":
                active_dynamic_keys.append(key)

    active_ct_keys: list[str] = []
    for idx, ct_cfg in enumerate(custom_texts):
        if isinstance(ct_cfg, dict) and ct_cfg.get("enabled", True) and str(ct_cfg.get("text", "")):
            ctk = f"custom_text:{idx}"
            active_ct_keys.append(ctk)
            report["widgets"].append(ctk)

    if not report["widgets"]:
        report["reason"] = "no_active_widgets"
        return None, report

    render_keys_full = set(active_non_map_keys) | set(active_ct_keys)
    render_keys_dyn = set(active_dynamic_keys)

    probed_ranges: dict[str, tuple[float, float]] = {}

    def _range_for(key: str, cfg: dict) -> tuple[float, float]:
        lo, hi = _hud_widget_range(key, cfg, telemetry_ranges, auto_ranges)
        form = str(cfg.get("form", "text") or "text")
        if key == "compass" or form == "compass":
            probed_ranges[key] = (min(lo, 0.0), max(hi, 360.0))
        elif form == "lean" or key == "lean_indicator":
            max_ang = abs(float(cfg.get("max_angle", 60.0) or 60.0))
            probed_ranges[key] = (min(lo, -max_ang), max(hi, max_ang))
        elif form in ("bar", "segment_bar", "ruler", "gauge", "SUWAK", "chart"):
            probed_ranges[key] = (lo, hi)
        elif key != "time_display":
            probed_ranges[key] = (min(lo, _NUMERIC_TEXT_PROBE_RANGE[0]), max(hi, _NUMERIC_TEXT_PROBE_RANGE[1]))
        else:
            probed_ranges[key] = (lo, hi)
        return lo, hi

    probe_specs = [
        {
            "label": "min_zero_short", "full": True, "frac": 0.0,
            "date": "2020-01-01", "time": "00:00:00", "elapsed": 0.0, "avg_speed": 0.0,
            "speed": 0.0, "dist": 0.0, "alt": 0.0, "iso": 100.0, "exp": 30.0, "temp": 0.0,
            "power": 0.0, "atemp": 0.0, "hr": 0.0, "cad": 0.0, "bat": 0.0,
            "heading": 0.0, "lean": -60.0, "slope": 0.0, "pos": 0.0, "missing": False,
        },
        {
            "label": "max_wide_positive", "full": True, "frac": 1.0,
            "date": "2026-12-31", "time": "23:59:59", "elapsed": 359999.9, "avg_speed": 199.9,
            "speed": 999.9, "dist": 999999.9, "alt": 8888.8, "iso": 12800.0, "exp": 8000.0, "temp": 88.8,
            "power": 9999.0, "atemp": 88.8, "hr": 220.0, "cad": 250.0, "bat": 100.0,
            "heading": 359.0, "lean": 60.0, "slope": 99.9, "pos": 1.0, "missing": False,
        },
        {
            "label": "negative_and_quarter", "full": False, "frac": 0.25,
            "date": "2026-08-18", "time": "12:34:56", "elapsed": 8888.8, "avg_speed": 88.8,
            "speed": 88.8, "dist": 88888.8, "alt": -888.8, "iso": 800.0, "exp": 500.0, "temp": -88.8,
            "power": 888.0, "atemp": -88.8, "hr": 188.0, "cad": 188.0, "bat": 88.0,
            "heading": 135.0, "lean": -30.0, "slope": -88.8, "pos": 0.25, "missing": False,
        },
        {
            "label": "three_quarter_and_missing", "full": False, "frac": 0.75,
            "date": "2026-10-28", "time": "18:45:00", "elapsed": 43210.0, "avg_speed": 45.6,
            "speed": 45.6, "dist": 45678.0, "alt": 456.7, "iso": 400.0, "exp": 240.0, "temp": 24.5,
            "power": 456.0, "atemp": 24.5, "hr": 165.0, "cad": 95.0, "bat": 50.0,
            "heading": None, "lean": 30.0, "slope": None, "pos": 0.75, "missing": True,
        },
        {
            "label": "rotary_mid_225", "full": False, "frac": 0.5,
            "date": "2026-11-20", "time": "09:30:15", "elapsed": 1234.5, "avg_speed": 32.1,
            "speed": 50.0, "dist": 50000.0, "alt": 500.0, "iso": 1600.0, "exp": 1000.0, "temp": 15.0,
            "power": 300.0, "atemp": 15.0, "hr": 140.0, "cad": 90.0, "bat": 75.0,
            "heading": 225.0, "lean": 0.0, "slope": 12.3, "pos": 0.5, "missing": False,
        },
        {
            "label": "rotary_sweep_315", "full": False, "frac": 0.1,
            "date": "2026-05-05", "time": "05:05:05", "elapsed": 555.5, "avg_speed": 55.5,
            "speed": 155.5, "dist": 15555.0, "alt": 1555.5, "iso": 3200.0, "exp": 2000.0, "temp": 5.5,
            "power": 555.0, "atemp": 5.5, "hr": 155.0, "cad": 155.0, "bat": 55.0,
            "heading": 315.0, "lean": -45.0, "slope": -15.5, "pos": 0.1, "missing": False,
        },
    ]

    chart_data: dict[str, list[float]] = {}
    for key in active_non_map_keys:
        cfg = indicators.get(key, {})
        if cfg.get("form") == "chart":
            lo, hi = _range_for(key, cfg)
            chart_data[key] = [lo + (hi - lo) * ((i % 20) / 19.0) for i in range(60)]

    union_nonzero = np.zeros((height, width), dtype=bool)
    widget_boxes: dict[str, tuple[int, int, int, int]] = {}
    extra_pad = max(int(pad), 40)
    probe_count = 0

    def _expand_widget_box(wkey: str, bx1: int, by1: int, bx2: int, by2: int) -> None:
        if wkey in widget_boxes:
            ox1, oy1, ox2, oy2 = widget_boxes[wkey]
            widget_boxes[wkey] = (min(ox1, bx1), min(oy1, by1), max(ox2, bx2), max(oy2, by2))
        else:
            widget_boxes[wkey] = (bx1, by1, bx2, by2)

    _builtin_known_keys = frozenset({
        "speed_visual", "speed_text", "dist_visual", "dist_text",
        "alt_visual", "alt_text", "iso_text", "exposure_text", "temp_text",
        "power_text", "atemp_text", "hr_text", "cad_text", "battery_text",
        "slope_text", "lean_indicator", "compass", "track_map",
    })

    probe_canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    try:
        for spec in probe_specs:
            keys_here = render_keys_full if spec["full"] else render_keys_dyn
            if not keys_here:
                continue
            ind_vals: dict[str, Any] = {}
            extra_ind: dict[str, tuple[Any, str, str]] = {}
            frac = spec["frac"]
            for key in keys_here:
                if key == "time_display" or key.startswith("custom_text:"):
                    continue
                cfg = indicators.get(key, {})
                form = str(cfg.get("form", "text"))
                lo, hi = _range_for(key, cfg)
                if key == "compass" or form == "compass":
                    val = spec["heading"]
                elif key == "slope_text":
                    val = spec["slope"]
                elif form == "lean" or key == "lean_indicator":
                    max_ang = abs(float(cfg.get("max_angle", 60.0) or 60.0))
                    val = spec["lean"] * (max_ang / 60.0)
                elif form in ("bar", "segment_bar", "ruler", "gauge", "SUWAK"):
                    if spec["label"] == "max_wide_positive":
                        val = max(hi, spec["speed"] if "speed" in key else hi)
                    elif spec["label"] == "negative_and_quarter":
                        val = lo + frac * (hi - lo) if lo >= 0 else min(lo, -88.8)
                    else:
                        val = lo + frac * (hi - lo)
                else:
                    if spec["label"] == "max_wide_positive":
                        val = max(hi, 8888.8)
                    elif spec["label"] == "negative_and_quarter":
                        val = min(lo, -888.8)
                    elif spec["missing"]:
                        val = None
                    else:
                        val = lo + frac * (hi - lo)
                raw_val = None if val is None else (float(val) * 1000.0 if ("distance" in key or "dist_" in key) else float(val))
                if key in _builtin_known_keys:
                    ind_vals[key] = raw_val
                else:
                    if val is not None:
                        ind_vals[key] = float(val)
                    unit = str(cfg.get("unit", "") or "")
                    label = str(cfg.get("label", key) or key)
                    extra_ind[key] = (raw_val, unit, label)

            if probe_count > 0:
                probe_canvas.paste((0, 0, 0, 0), (0, 0, width, height))
            tight_map: dict[str, Any] = {}
            compose_overlay(
                width, height, layout, font_path,
                date_text=spec["date"],
                time_text=spec["time"],
                speed_value=spec["speed"],
                distance_m=spec["dist"],
                max_distance_m=max(100000.0, spec["dist"]),
                alt_value=spec["alt"],
                min_alt=-1000.0,
                max_alt=8888.8,
                iso_value=spec["iso"],
                exposure_value=spec["exp"],
                temp_value=spec["temp"],
                indicator_values=ind_vals,
                max_speed_kmh=999.9,
                power_value=spec["power"],
                atemp_value=spec["atemp"],
                hr_value=spec["hr"],
                cad_value=spec["cad"],
                battery_value=spec["bat"],
                _tight_bboxes=tight_map,
                chart_data=chart_data or None,
                current_position=spec["pos"],
                extra_indicators=extra_ind,
                elapsed_seconds=spec["elapsed"],
                avg_speed_kmh=spec["avg_speed"],
                fast_preview=False,
                reuse_canvas=False,
                target_image=probe_canvas,
                render_keys=keys_here,
                auto_ranges=auto_ranges,
                rot180=rot180,
                indicator_availability=avail,
            )
            for wkey, info in tight_map.items():
                rect_val = info.get("rect") if isinstance(info, dict) else None
                if rect_val:
                    tx, ty, tw, th = rect_val
                    _expand_widget_box(wkey, tx, ty, tx + tw, ty + th)
            u32 = np.asarray(probe_canvas).view(np.uint32).reshape(height, width)
            union_nonzero |= (u32 != 0)
            probe_count += 1

        # Offline exact geometric+styled footprint for active maps (top-left anchored)
        for mkey in active_map_keys:
            mcfg = _effective_indicator_cfg(mkey, indicators[mkey])
            map_w = max(1, scale_px(mcfg.get("size", 0.1), width))
            rx = scale_px(mcfg.get("x", 0.0), width)
            ry = scale_px(mcfg.get("y", 0.0), height)
            m_img = Image.new("RGBA", (map_w, map_w), (255, 255, 255, 255))
            m_img = apply_map_pitch(m_img, mcfg.get("pitch"))
            m_img = apply_map_shape(
                m_img, mcfg.get("map_shape", "square"),
                mcfg.get("map_corner_radius", 16), mcfg.get("map_border_width", 0),
                mcfg.get("map_border_color", "#FFFFFF"), min(width, height) / 1080.0,
            )
            m_img = apply_map_attribution(
                m_img, mcfg.get("map_style", "light_all"), mcfg,
                shape_scale=min(width, height) / 1080.0,
            )
            if probe_count > 0:
                probe_canvas.paste((0, 0, 0, 0), (0, 0, width, height))
            m_rot = int(mcfg.get("rotation", 0) or 0)
            m_tight: dict[str, Any] = {}
            rotated_paste(
                probe_canvas, m_img, rx + m_img.width / 2.0, ry + m_img.height / 2.0, m_rot,
                tight_bboxes=m_tight, tight_key=mkey, canvas_rot180=rot180, canvas_size=(width, height),
            )
            u32 = np.asarray(probe_canvas).view(np.uint32).reshape(height, width)
            union_nonzero |= (u32 != 0)
            probe_count += 1
            mbbox = (m_tight.get(mkey) or {}).get("rect") or probe_canvas.getbbox()
            if mbbox and len(mbbox) == 4:
                if mkey in m_tight and (m_tight.get(mkey) or {}).get("rect"):
                    tx, ty, tw, th = mbbox
                    _expand_widget_box(mkey, tx, ty, tx + tw, ty + th)
                else:
                    tx1, ty1, tx2, ty2 = mbbox
                    _expand_widget_box(mkey, tx1, ty1, tx2, ty2)
            else:
                report["reason"] = f"map_probe_empty:{mkey}"
                return None, report
    except Exception as exc:
        report["reason"] = f"probe_exception:{exc!r}"
        return None, report

    report["probe_frames"] = probe_count
    candidate_boxes = [
        (
            max(0, x1 - extra_pad),
            max(0, y1 - extra_pad),
            min(width, x2 + extra_pad),
            min(height, y2 + extra_pad),
        )
        for (x1, y1, x2, y2) in widget_boxes.values()
    ]
    if not candidate_boxes:
        report["reason"] = "empty_candidate_boxes"
        return None, report

    rects = _merge_boxes_to_rects(candidate_boxes, width, height, grid=grid)
    if not rects:
        report["reason"] = "empty_merged_rects"
        return None, report

    mask = np.zeros((height, width), dtype=bool)
    area_px = 0
    for rx, ry, rw, rh in rects:
        if rw <= 0 or rh <= 0 or rx < 0 or ry < 0 or rx + rw > width or ry + rh > height:
            report["reason"] = f"rect_out_of_bounds:{(rx, ry, rw, rh)}"
            return None, report
        if np.any(mask[ry:ry + rh, rx:rx + rw]):
            report["reason"] = f"rect_overlap:{(rx, ry, rw, rh)}"
            return None, report
        mask[ry:ry + rh, rx:rx + rw] = True
        area_px += rw * rh

    area_pct = 100.0 * float(area_px) / float(width * height)
    report["rect_count"] = len(rects)
    report["area_pct"] = round(area_pct, 3)

    violating = int(np.count_nonzero(union_nonzero & (~mask)))
    report["violating_pixels"] = violating
    report["validation_ms"] = round((time.perf_counter() - t_val0) * 1000.0, 2)
    if violating > 0:
        report["reason"] = f"probe_pixels_outside_rects:{violating}"
        return None, report

    if area_pct > float(max_area_pct):
        report["reason"] = f"area_above_threshold:{area_pct:.1f}%>{max_area_pct:.1f}%"
        return None, report

    report["validated"] = True
    report["reason"] = "validated"
    report["probed_ranges"] = dict(probed_ranges)
    if cache_key is not None:
        stored_report = dict(report)
        stored_report["_base_key"] = base_key
        with _VALIDATED_HUD_RECTS_LOCK:
            if len(_VALIDATED_HUD_RECTS_CACHE) > 32:
                _VALIDATED_HUD_RECTS_CACHE.clear()
            _VALIDATED_HUD_RECTS_CACHE[cache_key] = (list(rects), stored_report)
    return rects, report


def layout_hud_rects(layout: dict, width: int, height: int, rot180: bool, font_path: Optional[str] = None,
                     grid: int = 16, pad: int = 32) -> list[tuple[int, int, int, int]]:
    """Non-overlapping (x, y, w, h) rectangles covering every widget box of the layout.

    Uses ``build_and_validate_generic_hud_rects`` with real Pillow widget
    probes across min/max/negative/rotary/map sweeps.  Returns ``[]`` if the
    layout cannot be safely validated (causing callers to use full-canvas upload).
    """
    rects, _ = build_and_validate_generic_hud_rects(
        layout, width, height, rot180=rot180, font_path=font_path, grid=grid, pad=pad, max_area_pct=100.0
    )
    return rects or []


def select_generic_hud_rects(
    plan: Optional[GenericPlan],
    layout: dict,
    stream_w: int,
    stream_h: int,
    overlay_w: int,
    overlay_h: int,
    hud_x: int,
    hud_y: int,
    is_no_hud: bool,
    is_gpu_hud: bool,
    rot180: bool,
    font_path: Optional[str] = None,
    provider: Any = None,
    auto_ranges: Optional[dict[str, tuple[float, float]]] = None,
    nonblocking: Optional[bool] = None,
) -> tuple[Optional[list[tuple[int, int, int, int]]], dict[str, Any]]:
    """Select validated Pillow HUD rectangles for AMD/amf_native or Intel/hevc_qsv Generic.

    Auto-enables ONLY when ALL of the following hold:
      - ``plan is not None`` (Generic D3D11)
      - AMD vendor 0x1002 with amf_native, or Intel vendor 0x8086 with hevc_qsv
      - Pillow HUD (not Direct2D GPU HUD and ``generic_hud_mode() == "full"``)
      - Full-canvas HUD region with active widgets (not no-HUD)
      - Layout passes ``build_and_validate_generic_hud_rects`` completeness audit.

    In default ``auto`` mode (``nonblocking=True``), export NEVER blocks waiting
    for validation: if background pre-validation has not yet produced a valid
    matching entry, export immediately uses ``FULL_CANVAS`` while queuing
    pre-validation asynchronously.

    ``SC_H_GENERIC_HUD_RECTS=0`` always forces full-canvas upload.
    ``SC_H_GENERIC_HUD_RECTS=1`` explicitly requests rects (blocking if uncached).
    """
    from src.sc_h_env import sc_h_env

    env_raw = (sc_h_env("GENERIC_HUD_RECTS", "") or "").strip().lower()
    adapter = (plan.selection or {}).get("adapter") if plan is not None and isinstance(plan.selection, dict) else {}
    vendor_id = int((adapter or {}).get("vendor_id") or 0)
    hud_mode = generic_hud_mode()
    full_canvas_roi = (hud_x, hud_y, stream_w, stream_h) == (0, 0, overlay_w, overlay_h)

    decision: dict[str, Any] = {
        "env": env_raw or "auto",
        "vendor_id": f"0x{vendor_id:04x}" if vendor_id else "0x0000",
        "encoder": plan.encoder if plan is not None else None,
        "gpu_hud": bool(is_gpu_hud),
        "hud_mode": hud_mode,
        "full_canvas_roi": bool(full_canvas_roi),
        "is_no_hud": bool(is_no_hud),
        "selected": "FULL_CANVAS",
        "reason": "uninitialized",
    }

    if env_raw in ("0", "false", "off", "full"):
        decision["reason"] = "forced_full_by_env"
        return None, decision

    explicit_on = env_raw in ("1", "true", "on")
    if not explicit_on and env_raw not in ("", "auto"):
        decision["reason"] = f"unknown_env_value:{env_raw}"
        return None, decision

    if plan is None:
        decision["reason"] = "not_generic_d3d11"
        return None, decision
    if is_no_hud:
        decision["reason"] = "no_hud"
        return None, decision
    if not full_canvas_roi:
        decision["reason"] = "non_full_canvas_roi"
        return None, decision
    if is_gpu_hud or hud_mode != "full":
        decision["reason"] = f"non_pillow_hud(gpu_hud={is_gpu_hud},mode={hud_mode})"
        return None, decision

    if not explicit_on:
        if vendor_id == 0x1002:
            if plan.encoder != "amf_native":
                decision["reason"] = f"encoder_not_amf_native:{plan.encoder}"
                return None, decision
        elif vendor_id == 0x8086:
            if plan.encoder != "hevc_qsv":
                decision["reason"] = f"encoder_not_hevc_qsv:{plan.encoder}"
                return None, decision
        else:
            decision["reason"] = f"non_amd_vendor:{decision['vendor_id']}"
            return None, decision

    tel_ranges = _extract_telemetry_ranges(provider)
    use_nonblocking = (not explicit_on) if nonblocking is None else bool(nonblocking)

    if use_nonblocking:
        hit, rects, val_report = lookup_cached_generic_hud_rects(
            layout, stream_w, stream_h, rot180=rot180, font_path=font_path,
            telemetry_ranges=tel_ranges, auto_ranges=auto_ranges,
        )
        if not hit:
            try:
                _, base_key = _build_rect_cache_keys(
                    layout, stream_w, stream_h, rot180, font_path, 16, 32, 85.0, tel_ranges, auto_ranges
                )
            except Exception:
                base_key = None
            with _PREVAL_LOCK:
                pending = any(
                    k[:len(base_key)] == base_key for k in _PREVAL_INFLIGHT
                ) if base_key is not None else False
            prevalidate_generic_hud_rects_async(
                layout, stream_w, stream_h, rot180=rot180, font_path=font_path,
                telemetry_ranges=tel_ranges, auto_ranges=auto_ranges,
            )
            decision["reason"] = (
                "prevalidation_pending_nonblocking" if pending else "prevalidation_cold_nonblocking"
            )
            return None, decision
    else:
        rects, val_report = build_and_validate_generic_hud_rects(
            layout, stream_w, stream_h, rot180=rot180, font_path=font_path,
            telemetry_ranges=tel_ranges, auto_ranges=auto_ranges,
        )

    decision["validation"] = val_report
    if not rects:
        decision["reason"] = f"fallback_validation:{(val_report or {}).get('reason')}"
        return None, decision

    decision["selected"] = "RECTS"
    decision["reason"] = ("explicit_validated" if explicit_on else
                          "auto_intel_hevc_qsv_pillow_validated" if vendor_id == 0x8086 else
                          "auto_amd_amf_native_pillow_validated")
    return rects, decision


# P2.B diagnostic HUD modes (SC_H_GENERIC_HUD_MODE); never set by the application.
#   full          - every frame uploaded whole (default, production behaviour)
#   none          - no HUD at all: no upload, the DLL compiles the no-HUD shader
#   static        - the first HUD frame uploaded once, later frames reuse the texture
#   static_upload - the first HUD frame kept and re-uploaded whole every frame
HUD_MODES = ("full", "none", "static", "static_upload")


def generic_hud_mode() -> str:
    from src.sc_h_env import sc_h_env

    mode = (sc_h_env("GENERIC_HUD_MODE", "") or "").strip().lower() or "full"
    if mode not in HUD_MODES:
        raise ValueError(f"SC_H_GENERIC_HUD_MODE={mode!r}; expected one of {HUD_MODES}")
    return mode


def _pct(values: list[float]) -> dict:
    s = sorted(values)
    if not s:
        return {"n": 0}
    return {"mean": sum(s) / len(s), "p50": s[len(s) // 2], "p95": s[int((len(s) - 1) * 0.95)], "max": s[-1],
            "n": len(s)}


class _Stdin:
    """``process.stdin`` / ``process.stdin.buffer`` of the adapter."""

    def __init__(self, owner: "GenericD3D11Process") -> None:
        self._owner = owner
        self.buffer = self

    def write(self, data: Any) -> int:
        return self._owner._write_frame(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self._owner._close_input()


class GenericD3D11Process:
    """Popen-compatible stand-in for the CPU path's FFmpeg child."""

    def __init__(self, plan: GenericPlan, ffmpeg_exe: str, output_file: str, duration_s: float,
                 total_frames: int, hud_w: int, hud_h: int, inline_gpmf_plan: Any = None,
                 hud_rects: Optional[list] = None,
                 preview_port: Optional[int] = None, preview_fps: float = 2.0,
                 preview_w: int = 960, preview_h: int = 540, preview_tap: Any = None,
                 gpu_hud: bool = False) -> None:
        self.plan = plan
        self.gpu_hud = bool(gpu_hud)
        self.gpu_hud_summary: Optional[dict] = None
        # Post-composite GPU preview tap (GenericNativePreviewTap); preview_port is the legacy
        # FFmpeg re-decode branch, kept only for explicit A/B diagnostics (SC_H_GENERIC_PREVIEW_MODE=ffmpeg).
        self._preview_tap = preview_tap
        self.total_frames = total_frames
        self.hud_w, self.hud_h = hud_w, hud_h
        self.frame_bytes = hud_w * hud_h * 4
        # HUD upload rectangles (None/empty = whole canvas every frame).
        self._rects = None
        self._n_rects = 0
        self.rect_area_pct = 100.0
        if hud_rects:
            self._rects = (tg.ScHGenericRect * len(hud_rects))(*[tg.ScHGenericRect(*r) for r in hud_rects])
            self._n_rects = len(hud_rects)
            self.rect_area_pct = 100.0 * sum(r[2] * r[3] for r in hud_rects) / float(hud_w * hud_h)
        self._audit_mask = None
        self.audit = {"frames": 0, "violating_frames": 0, "violating_pixels": 0, "ms": 0.0}
        self.hud_mode = generic_hud_mode()
        self._static_hud: Optional[bytearray] = None
        # Time the adapter waited for the next HUD frame (end of one step to the
        # next write): the CPU producer side of the pipeline.
        self.producer_gap_ms: list[float] = []
        self._t_step_end: Optional[float] = None
        from src.sc_h_env import sc_h_env

        if self._rects is not None and (sc_h_env("GENERIC_HUD_RECT_AUDIT", "") or "").strip() == "1":
            import numpy as np
            outside = np.ones((hud_h, hud_w), dtype=bool)
            for x, y, w, h in hud_rects:
                outside[y:y + h, x:x + w] = False
            self._audit_mask = outside
        if self.hud_mode != "full":
            print(f"[GENERIC D3D11 HUD MODE] {self.hud_mode.upper()} (DIAGNOSTIC ONLY, P2.B)", flush=True)
        if self.gpu_hud:
            print("[GENERIC D3D11 HUD] mode=GPU_D2D1 (direct GPU Direct2D target, 0 CPU->GPU frame bytes)",
                  flush=True)
        else:
            print(f"[GENERIC D3D11 HUD UPLOAD] mode={'RECTS' if self._rects is not None else 'FULL_CANVAS'} "
                  f"rects={self._n_rects} area={self.rect_area_pct:.1f}% "
                  f"bytes/frame={int(self.frame_bytes * self.rect_area_pct / 100)} "
                  f"audit={'ON' if self._audit_mask is not None else 'OFF'}", flush=True)
        self._lock = threading.Lock()
        self._closed = False
        self._failed: Optional[str] = None
        self._eof = False
        self.frames_in = 0
        self.stats: dict = {}
        self.t_create = time.perf_counter()
        self.step_ms: list[float] = []

        cmd, audio_mode = build_mux_cmd(ffmpeg_exe, plan, output_file, duration_s, inline_gpmf_plan, total_frames,
                                        preview_port=preview_port, preview_fps=preview_fps,
                                        preview_w=preview_w, preview_h=preview_h)
        print(f"[GENERIC D3D11 LIVE MUX] audio={audio_mode} cmd={' '.join(cmd)}", flush=True)
        self._mux = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     universal_newlines=True,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.pid = self._mux.pid
        self.stdout = self._mux.stdout
        self.stdin = _Stdin(self)
        out_handle = msvcrt.get_osfhandle(self._mux.stdin.fileno())

        self._lib = tg.load_generic_dll()
        if self.gpu_hud:
            from src.ffmpeg.generic_gpu_hud import dll_supports_gpu_hud
            if not dll_supports_gpu_hud(self._lib):
                self._kill_mux()
                raise RuntimeError("SC_H_GENERIC_GPU_HUD=1 requested, but loaded DLL lacks sc_h_generic_hud_is_supported")
        dll_abi = self._lib.sc_h_generic_get_abi_version()
        cfg = tg.ScHGenericPipelineConfig()
        if dll_abi == 1:
            cfg.struct_size = 184
            cfg.abi_version = 1
        else:
            cfg.struct_size = ctypes.sizeof(tg.ScHGenericPipelineConfig)
            cfg.abi_version = 2
        cfg.adapter_index = plan.adapter_index
        _ad_info = ((plan.selection or {}).get("adapter") or {}).get("info") or {}
        if _ad_info:
            cfg.luid_low = int(_ad_info.get("luid_low", 0) or 0)
            cfg.luid_high = int(_ad_info.get("luid_high", 0) or 0)
        self._input_b = plan.input_path.encode("utf-8")
        self._encoder_b = plan.encoder.encode()
        from src.ffmpeg.encoder_profile import resolve_encoder_profile
        from src.ffmpeg.generic_d3d11 import resolve_generic_dll_quality, resolve_generic_encoder_preset
        req_profile = resolve_encoder_profile(getattr(plan, "encoder_profile", "balanced"))
        dll_quality = resolve_generic_dll_quality(req_profile)
        actual_preset = resolve_generic_encoder_preset(plan.encoder, req_profile)
        self._quality_b = dll_quality.encode()
        print(f"[GENERIC ENCODER PROFILE] requested_profile={req_profile.value} actual_encoder_preset={actual_preset}", flush=True)
        target_usage = {"veryfast": 7, "medium": 4, "veryslow": 1}.get(actual_preset, "n/a")
        print(f"[GENERIC D3D11 PROFILE] requested_backend=generic; actual_encoder={plan.encoder}; "
              f"actual_adapter={plan.adapter_name}; actual_profile={req_profile.value}; "
              f"target_usage={target_usage}; format=HEVC; bit_depth={10 if plan.main10 else 8}; "
              f"fallback_used=false", flush=True)
        cfg.input_path = self._input_b
        cfg.encoder_name = self._encoder_b
        cfg.output_handle = out_handle
        cfg.out_width, cfg.out_height = plan.out_w, plan.out_h
        cfg.hud_width, cfg.hud_height = hud_w, hud_h
        cfg.main10 = int(plan.main10)
        cfg.full_range = int(plan.full_range)
        # P10.53E: explicit colour signal for a DLL that reports SC_H_GENERIC_COLOR_CAP_SIGNAL_FIELD; an older DLL keeps
        # the legacy field value 0 (main10 => HLG), which plan_generic_export only allows for 8-bit SDR / HLG.
        color_caps = tg.color_caps_of(self._lib)
        self._color_signal_requested = 0
        if color_caps & tg.COLOR_CAP_SIGNAL_FIELD:
            self._color_signal_requested = (tg.COLOR_SIGNAL_HLG_BT2020 if plan.hlg else tg.COLOR_SIGNAL_SDR_BT709)
        elif plan.main10 and not plan.hlg:
            self._kill_mux()
            raise RuntimeError("Generic D3D11 DLL without colour-signal support cannot encode 10-bit SDR "
                               "(it would signal HLG); requires the P10.53E DLL")
        cfg.color_signal = self._color_signal_requested
        print(f"[GENERIC D3D11 COLOR] dll_color_caps=0x{color_caps:x} color_signal={cfg.color_signal} "
              f"format={plan.format_label} range={'full' if plan.full_range else 'limited'}", flush=True)
        cfg.target_kbps, cfg.max_kbps, cfg.buffer_kbits = plan.target_kbps, plan.max_kbps, plan.buffer_kbits
        cfg.gop = int(round(2 * plan.fps_num / plan.fps_den))
        cfg.fps_num, cfg.fps_den = plan.fps_num, plan.fps_den
        from src.sc_h_env import sc_h_env

        cfg.allow_hw_decode = 0 if sc_h_env("GENERIC_HW_DECODE", "1") == "0" else 1
        cfg.max_frames = total_frames
        cfg.quality = self._quality_b
        if plan.segments and dll_abi >= 2:
            self._segment_paths = [s.path.encode("utf-8") for s in plan.segments]
            self._segments = (tg.ScHGenericSourceSegment * len(plan.segments))()
            for i, segment in enumerate(plan.segments):
                self._segments[i] = tg.ScHGenericSourceSegment(ctypes.sizeof(tg.ScHGenericSourceSegment), self._segment_paths[i],
                                                                segment.first, segment.frames)
            cfg.segment_count = len(plan.segments)
            cfg.segments = self._segments
        else:
            cfg.segment_count = 0
            cfg.segments = None
        self._resolved_scaler = str(getattr(plan, "scaler", "") or "").strip().lower()
        self._resolved_scaler_detail = dict(getattr(plan, "scaler_detail", None) or {})
        if not self._resolved_scaler:
            _sel_ad = ((plan.selection or {}).get("adapter") or {})
            self._resolved_scaler, self._resolved_scaler_detail = resolve_generic_scaler(
                int(getattr(plan, "src_w", 0) or 0),
                int(getattr(plan, "src_h", 0) or 0),
                int(plan.out_w),
                int(plan.out_h),
                rotation=int(getattr(plan, "rotation", 0) or 0),
                vendor_id=int(_sel_ad.get("vendor_id", 0) or 0),
                device_id=int(_sel_ad.get("device_id", 0) or 0),
            )
        t0 = time.perf_counter()
        with _scoped_generic_scaler_env(self._resolved_scaler):
            rc = self._lib.sc_h_generic_pipeline_open(ctypes.byref(cfg))
        self.open_ms = (time.perf_counter() - t0) * 1000.0
        if rc != 0:
            err = tg.last_error(self._lib)
            self._kill_mux()
            raise RuntimeError(f"Generic D3D11 pipeline open failed ({rc}): {err}")
        st = tg.ScHGenericPipelineStats()
        st.struct_size = ctypes.sizeof(tg.ScHGenericPipelineStats)
        self._lib.sc_h_generic_pipeline_get_stats(ctypes.byref(st))
        info = tg.struct_to_dict(st)
        self.pipeline_info = info
        if self._color_signal_requested and int(info.get("color_signal", 0)) != self._color_signal_requested:
            self._lib.sc_h_generic_pipeline_cancel()
            self._lib.sc_h_generic_pipeline_finish(None)
            self._kill_mux()
            raise RuntimeError(f"Generic D3D11 applied color_signal={info.get('color_signal')} instead of "
                               f"{self._color_signal_requested} ({plan.format_label})")
        if self._preview_tap is not None:
            try:
                self._preview_tap.attach(self._lib, plan.fps_num, plan.fps_den, plan.rotation == 180)
            except Exception as exc:  # the preview must never abort the export
                print(f"[GENERIC PREVIEW] attach failed: {exc!r} (export continues without preview)", flush=True)
        _hud_lbl = "GPU_D2D1" if self.gpu_hud else "CPU_PILLOW_RGBA"
        print(f"[GENERIC D3D11] renderer=GENERIC_D3D11_SHADER hud={_hud_lbl} adapter='{info['adapter_name']}' "
              f"vendor=0x{info['vendor_id']:04x} luid={info['luid_high'] & 0xffffffff:08x}:{info['luid_low']:08x} "
              f"fl=0x{info['feature_level']:x} decoder={info['decoder_mode']} encoder={info['encoder_name']} "
              f"profile={plan.format_label} zero_copy_decode={info['zero_copy_decode']} "
              f"zero_copy_encode={info['zero_copy_encode']} amf_gate_override={info['amf_main10_gate_overridden']} "
              f"open_ms={self.open_ms:.1f} vbr={plan.target_kbps}/{plan.max_kbps}kbps vbv={plan.buffer_kbits}kbit",
              flush=True)

    # -- frames ---------------------------------------------------------------
    def _write_frame(self, data: Any) -> int:
        if self._failed:
            raise BrokenPipeError(self._failed)
        if self._eof:
            return len(data)
        t_in = time.perf_counter()
        if self._t_step_end is not None:
            self.producer_gap_ms.append((t_in - self._t_step_end) * 1000.0)
        mv = memoryview(data)
        mode = self.hud_mode
        if not (mode == "none" or self.gpu_hud) and mv.nbytes != self.frame_bytes:
            self._failed = f"HUD frame of {mv.nbytes} bytes, expected {self.frame_bytes}"
            raise BrokenPipeError(self._failed)
        buf = None
        if self.gpu_hud:
            buf = None
        elif mode == "static_upload":
            if self._static_hud is None:
                self._static_hud = bytearray(mv)  # one copy; every step re-uploads this bitmap
            buf = (ctypes.c_char * len(self._static_hud)).from_buffer(self._static_hud)
        elif mode == "full" or (mode == "static" and self.frames_in == 0):
            if mv.readonly:
                buf = (ctypes.c_char * mv.nbytes).from_buffer_copy(mv)
            else:
                buf = (ctypes.c_char * mv.nbytes).from_buffer(mv)
        if self._audit_mask is not None and mode == "full" and not self.gpu_hud:
            import numpy as np
            ta = time.perf_counter()
            alpha = np.frombuffer(mv, dtype=np.uint8).reshape(self.hud_h, self.hud_w, 4)[..., 3]
            bad = int(np.count_nonzero(alpha[self._audit_mask]))
            self.audit["frames"] += 1
            if bad:
                self.audit["violating_frames"] += 1
                self.audit["violating_pixels"] += bad
                print(f"[GENERIC D3D11 HUD AUDIT] frame={self.frames_in} pixels_outside_rects={bad}", flush=True)
            self.audit["ms"] += (time.perf_counter() - ta) * 1000.0
        t0 = time.perf_counter()
        # addressof, not ctypes.cast: the cast result forms a reference cycle that keeps the exported
        # SHM buffer alive until the cyclic GC runs (BufferError at SharedFramePool.close)
        rc = self._lib.sc_h_generic_pipeline_step(ctypes.addressof(buf) if buf is not None else None,
                                        self.hud_w * 4, self._rects, self._n_rects)
        self._t_step_end = time.perf_counter()
        self.step_ms.append((self._t_step_end - t0) * 1000.0)
        del buf
        if rc == 1:
            self._eof = True
            print(f"[GENERIC D3D11] source EOF after {self.frames_in} frames", flush=True)
            return mv.nbytes
        if rc != 0:
            self._failed = f"sc_h_generic_pipeline_step failed ({rc}): {tg.last_error(self._lib)}"
            print(f"[GENERIC D3D11] {self._failed}", flush=True)
            raise BrokenPipeError(self._failed)
        self.frames_in += 1
        self.t_last_frame_epoch = time.time()
        if self.frames_in == 1:
            self.t_first_frame_epoch = self.t_last_frame_epoch
            self.t_first_frame = time.perf_counter()
            print(f"[GENERIC D3D11] first frame encoded {1000 * (self.t_first_frame - self.t_create):.1f} ms "
                  f"after pipeline creation", flush=True)
        if self.frames_in % 30 == 0 or self.frames_in == self.total_frames:
            el = time.perf_counter() - self.t_first_frame
            fps = (self.frames_in - 1) / el if el > 0 else 0.0
            print(f"[GENERIC D3D11 PROGRESS] frames={self.frames_in}/{self.total_frames} steady_fps={fps:.2f} "
                  f"step_ms_last={self.step_ms[-1]:.1f}", flush=True)
        return mv.nbytes

    def _finish_pipeline(self) -> int:
        # Keep the lifecycle lock through native flush/release and stats.
        # Another close/terminate must not close mux stdin while flush writes.
        with self._lock:
            if self._closed:
                return 0
            self._closed = True
            preview_stats = None
            if self._preview_tap is not None:
                try:
                    self._preview_tap.detach()
                    preview_stats = self._preview_tap.stats()
                except Exception as exc:
                    preview_stats = {"error": repr(exc)}
            st = tg.ScHGenericPipelineStats()
            st.struct_size = ctypes.sizeof(tg.ScHGenericPipelineStats)
            rc = self._lib.sc_h_generic_pipeline_finish(ctypes.byref(st))
            self.stats = tg.struct_to_dict(st)
            self.stats["finish_rc"] = rc
            self.stats["python_open_ms"] = self.open_ms
            if preview_stats is not None:
                self.stats["preview"] = preview_stats
            self.stats["hud_upload_mode"] = "RECTS" if self._rects is not None else "FULL_CANVAS"
            self.stats["hud_rects"] = self._n_rects
            if self._rects is not None:
                self.stats["hud_rect_list"] = [(r.x, r.y, r.w, r.h) for r in self._rects]
            self.stats["hud_rect_area_pct"] = round(self.rect_area_pct, 3)
            if self._audit_mask is not None:
                self.stats["hud_rect_audit"] = dict(self.audit, ms_per_frame=self.audit["ms"] / max(1, self.audit["frames"]))
            self.stats["diagnostic_only"] = self.plan.diagnostic_only or self.hud_mode != "full"
            self.stats["hud_mode"] = self.hud_mode
            self.stats["scaler"] = self._resolved_scaler
            if self._resolved_scaler_detail:
                self.stats["scaler_detail"] = self._resolved_scaler_detail
            self.stats["actual_backend"] = "generic_d3d11"
            self.stats["actual_encoder"] = self.pipeline_info["encoder_name"]
            self.stats["actual_adapter"] = self.pipeline_info["adapter_name"]
            self.stats["fallback_reason"] = "none"
            from src.ffmpeg.export_stats import summarize_generic_qp_stats
            qp_summary = summarize_generic_qp_stats(self.stats)
            self.stats["qp_samples"] = qp_summary["qp_samples"]
            self.stats["avg_qp"] = qp_summary["avg_qp"]
            self.stats["qp_avg"] = qp_summary["qp_avg"]
            self.stats["qp_min"] = qp_summary["qp_min"]
            self.stats["qp_max"] = qp_summary["qp_max"]
            if qp_summary["is_av1"]:
                self.stats["is_av1"] = True
            elif qp_summary["avg_qp"] is not None:
                self.stats["quant_metric"] = qp_summary["quant_metric"]
                self.stats["quant_source"] = qp_summary["quant_source"]
            self.stats["hud_render_mode"] = "GPU_D2D1" if self.gpu_hud else "CPU_PILLOW_RGBA"
            if self.gpu_hud_summary is not None:
                self.stats["gpu_hud"] = self.gpu_hud_summary
            self.stats["producer_gap_ms"] = _pct(self.producer_gap_ms)
            self.stats["encode_window_epoch"] = [getattr(self, "t_first_frame_epoch", None),
                                                 getattr(self, "t_last_frame_epoch", None)]
            if self.step_ms:
                s = sorted(self.step_ms)
                self.stats["python_step_ms"] = {"mean": sum(s) / len(s), "p50": s[len(s) // 2],
                                                "p95": s[int(len(s) * 0.95)], "max": s[-1], "n": len(s)}
            print(f"[GENERIC D3D11 STATS] {json.dumps(self.stats, default=str)}", flush=True)
            from src.sc_h_env import sc_h_env

            dump = sc_h_env("GENERIC_STATS_JSON")
            if dump:
                Path(dump).write_text(json.dumps({"plan": self.plan.__dict__, "stats": self.stats}, indent=2,
                                                 default=str), encoding="utf-8")
            if rc != 0 and not self._failed:
                self._failed = f"sc_h_generic_pipeline_finish failed ({rc}): {tg.last_error(self._lib)}"
            return rc

    def _close_input(self) -> None:
        try:
            self._finish_pipeline()
        except BaseException:
            # Preserve the native flush error if closing the broken pipe fails too.
            try:
                self._mux.stdin.close()
            except Exception:
                pass
            raise
        else:
            self._mux.stdin.close()

    # -- Popen surface ----------------------------------------------------------
    @property
    def returncode(self) -> Optional[int]:
        rc = self._mux.returncode
        if rc is None:
            return None
        return rc if rc != 0 or not self._failed else 1

    def poll(self) -> Optional[int]:
        self._mux.poll()
        return self.returncode

    def wait(self, timeout: Optional[float] = None) -> int:
        self._mux.wait(timeout)
        return self.returncode

    def _kill_mux(self) -> None:
        try:
            self._mux.kill()
        except Exception:
            pass

    def terminate(self) -> None:
        self._lib.sc_h_generic_pipeline_cancel()
        self._finish_pipeline()
        try:
            self._mux.terminate()
        except Exception:
            pass

    def release_native_pipeline(self) -> None:
        """Free the native pipeline when the mux exited on its own (P10.61F2).

        The DLL holds one pipeline per process.  terminate()/kill() are skipped for an FFmpeg
        that is already gone, and an unreleased pipeline made every later Generic export of the
        session fail with "pipeline already open".
        """
        if not self._closed:
            self._lib.sc_h_generic_pipeline_cancel()
            self._finish_pipeline()

    def kill(self) -> None:
        self._lib.sc_h_generic_pipeline_cancel()
        self._finish_pipeline()
        self._kill_mux()
