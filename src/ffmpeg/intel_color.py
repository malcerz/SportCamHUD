"""Colour plan & capability validation for Intel Native D3D11/oneVPL exports (P10.58G).

Bit depth, colour primaries, transfer characteristics, matrix coefficients and
signal range are decided independently:

* 8-bit SDR source      -> NV12 decode; HEVC Main (8-bit), HEVC Main10 (10-bit),
                           or H.264 (8-bit) BT.709, preserving source range;
* 10-bit SDR BT.709     -> P010 decode; HEVC Main10 (10-bit), HEVC Main (8-bit),
                           or H.264 (8-bit) BT.709, preserving source range;
* 10-bit HLG BT.2020    -> P010 decode; HEVC Main10 / AV1 10-bit BT.2020 HLG
                           (existing HLG pipeline preserved unchanged).

SDR sources are NEVER labelled as HLG BT.2020, and HLG sources are NEVER
exported as HEVC 8-bit SDR without tone mapping.  PQ/HDR10, wide-gamut SDR,
unknown/ambiguous signalling and mixed segments are refused with clear PL/EN
diagnostics.

The explicit colour ABI (``intel_native_set_color_config``) is probed via
``intel_native_get_color_caps``.  Older DLLs without that export report
``caps=0`` and are allowed only for legacy 10-bit HLG full-range exports.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

from src.ffmpeg.hdr_color import (
    HDRExportConfigError,
    KIND_HLG,
    KIND_PQ,
    KIND_SDR10,
    KIND_SDR8,
    VideoColorInfo,
    probe_video_color,
)

INTEL_COLOR_SIGNAL_LEGACY = 0
INTEL_COLOR_SIGNAL_SDR_BT709 = 1
INTEL_COLOR_SIGNAL_HLG_BT2020 = 2

INTEL_COLOR_CAP_CONFIG = 1 << 0
INTEL_COLOR_CAP_SDR8_BT709 = 1 << 1
INTEL_COLOR_CAP_SDR10_BT709 = 1 << 2
INTEL_COLOR_CAP_SDR10_TO_SDR8 = 1 << 3
INTEL_COLOR_CAP_SDR8_TO_SDR10 = 1 << 4
INTEL_COLOR_CAP_HLG10_BT2020 = 1 << 5
INTEL_COLOR_CAP_RANGE = 1 << 6
INTEL_COLOR_CAP_PREVIEW_SDR = 1 << 7

INTEL_COLOR_TAGS = {
    INTEL_COLOR_SIGNAL_SDR_BT709: ("bt709", "bt709", "bt709"),
    INTEL_COLOR_SIGNAL_HLG_BT2020: ("bt2020", "arib-std-b67", "bt2020nc"),
}
INTEL_VUI_CODES = {
    INTEL_COLOR_SIGNAL_SDR_BT709: (1, 1, 1),
    INTEL_COLOR_SIGNAL_HLG_BT2020: (9, 18, 9),
}
_UNSET = ("", "unknown", "unspecified", "reserved")


class IntelColorConfig(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("signal", ctypes.c_uint32),
        ("full_range", ctypes.c_uint32),
        ("source_bit_depth", ctypes.c_uint32),
        ("output_bit_depth", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 3),
    ]


class IntelColorInfo(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("explicit_config", ctypes.c_uint32),
        ("signal", ctypes.c_uint32),
        ("full_range", ctypes.c_uint32),
        ("source_bit_depth", ctypes.c_uint32),
        ("output_bit_depth", ctypes.c_uint32),
        ("decode_format", ctypes.c_uint32),
        ("output_format", ctypes.c_uint32),
        ("vui_primaries", ctypes.c_uint32),
        ("vui_transfer", ctypes.c_uint32),
        ("vui_matrix", ctypes.c_uint32),
        ("vui_full_range", ctypes.c_uint32),
        ("compositor_mode", ctypes.c_uint32),
        ("rotation_deg", ctypes.c_uint32),
        ("preview_mode", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 1),
    ]


class IntelColorUnsupported(HDRExportConfigError):
    """The requested Intel Native colour combination cannot be exported safely."""


@dataclass(frozen=True)
class IntelColorPlan:
    explicit: bool
    signal: int
    full_range: bool
    source_bits: int
    output_bits: int
    codec: str               # "HEVC" | "H264" | "AV1"
    codec_key: str           # "hevc" | "hevc_sdr" | "h264" | "av1"
    source_kind: str         # hdr_color KIND_*
    source_summary: str = ""

    @property
    def tags(self) -> tuple[str, str, str]:
        return INTEL_COLOR_TAGS[self.signal]

    @property
    def vui(self) -> tuple[int, int, int]:
        return INTEL_VUI_CODES[self.signal]

    @property
    def hlg(self) -> bool:
        return self.signal == INTEL_COLOR_SIGNAL_HLG_BT2020

    @property
    def profile_label(self) -> str:
        if self.codec == "AV1":
            return f"AV1 Main {self.output_bits}-bit"
        if self.codec == "H264":
            return "H.264 High 8-bit"
        return "HEVC Main10" if self.output_bits == 10 else "HEVC Main"

    @property
    def label(self) -> str:
        sig = "HLG/BT.2020" if self.hlg else "SDR/BT.709"
        return (
            f"{self.profile_label} {sig} {'full' if self.full_range else 'limited'} "
            f"({'P010' if self.source_bits == 10 else 'NV12'} -> "
            f"{'P010' if self.output_bits == 10 else 'NV12'})"
        )

    def mux_color_args(self) -> list[str]:
        primaries, transfer, matrix = self.tags
        return [
            "-color_primaries", primaries,
            "-color_trc", transfer,
            "-colorspace", matrix,
            "-color_range", "pc" if self.full_range else "tv",
        ]


def requested_intel_output(codec: Any) -> tuple[str, int, str]:
    """Return ``(codec_family, output_bit_depth, normalized_key)`` for an Intel codec value."""
    c = str(codec or "hevc").strip().lower().removesuffix("_qsv")
    c = {"avc": "h264", "h265": "hevc"}.get(c, c)
    if c == "av1":
        return "AV1", 10, "av1"
    if c in ("h264", "h264_nv12"):
        return "H264", 8, "h264"
    if c == "hevc_sdr":
        return "HEVC", 8, "hevc_sdr"
    return "HEVC", 10, "hevc"


def _source_signal(info: VideoColorInfo) -> tuple[int, int, bool]:
    summary = info.summary()
    reason = str(info.reason or "")
    if info.kind == KIND_HLG:
        if info.bit_depth != 10:
            raise IntelColorUnsupported(
                f"HLG {info.bit_depth}-bit nie jest obsługiwany (tylko 10-bit) / "
                f"HLG {info.bit_depth}-bit is unsupported (10-bit only): {summary}"
            )
        return INTEL_COLOR_SIGNAL_HLG_BT2020, 10, bool(info.full_range)
    if info.kind == KIND_PQ:
        raise IntelColorUnsupported(
            f"Źródło PQ/HDR10 nie jest obsługiwane przez Intel Native / "
            f"PQ/HDR10 source is not supported by Intel Native: {summary}"
        )
    if info.kind == KIND_SDR10:
        if info.bit_depth != 10:
            raise IntelColorUnsupported(
                f"{info.bit_depth}-bit SDR nie jest obsługiwany / unsupported bit depth: {summary}"
            )
        tags = (info.color_primaries, info.color_transfer, info.color_space)
        if tags != INTEL_COLOR_TAGS[INTEL_COLOR_SIGNAL_SDR_BT709]:
            raise IntelColorUnsupported(
                "10-bit SDR wymaga pełnego oznaczenia BT.709 (bt709/bt709/bt709) / "
                "10-bit SDR requires full BT.709 signalling, source has "
                f"{'/'.join(t or 'brak' for t in tags)}: {summary}"
            )
        if info.full_range is None:
            raise IntelColorUnsupported(
                f"10-bit SDR o nieznanym zakresie (full/limited) / unknown range: {summary}"
            )
        return INTEL_COLOR_SIGNAL_SDR_BT709, 10, bool(info.full_range)
    if info.kind == KIND_SDR8:
        if info.bit_depth != 8:
            raise IntelColorUnsupported(
                f"Nieobsługiwana głębia {info.bit_depth}-bit / unsupported bit depth: {summary}"
            )
        foreign = [
            f"{name}={value}"
            for name, value in (
                ("primaries", info.color_primaries),
                ("transfer", info.color_transfer),
                ("macierz", info.color_space),
            )
            if value not in _UNSET and value != "bt709"
        ]
        if foreign:
            raise IntelColorUnsupported(
                "8-bit SDR z oznaczeniem innym niż BT.709 (" + ", ".join(foreign) + ") — "
                "Intel Native zapisuje BT.709 i nie konwertuje macierzy / non-BT.709 8-bit SDR unsupported: "
                f"{summary}"
            )
        return INTEL_COLOR_SIGNAL_SDR_BT709, 8, bool(info.full_range)
    raise IntelColorUnsupported(
        f"Nierozpoznany sygnał źródła ({info.kind}: {reason}) / Unrecognized source colour signal: {summary}"
    )


def plan_intel_native_color(
    codec: Any,
    clips: Iterable[VideoColorInfo],
    color_caps: int,
    dll_name: str = "telem_intel_native.dll",
) -> IntelColorPlan:
    """Validate source clips + output codec against Intel Native DLL colour capabilities."""
    family, out_bits, codec_key = requested_intel_output(codec)
    clips = list(clips)
    if not clips:
        raise IntelColorUnsupported("Brak plików wideo do określenia sygnału koloru / No video files to probe.")
    first = clips[0]
    signal, src_bits, full = _source_signal(first)
    key0 = (signal, src_bits, full, first.color_primaries, first.color_transfer, first.color_space)
    for info in clips[1:]:
        s, b, f = _source_signal(info)
        if (s, b, f, info.color_primaries, info.color_transfer, info.color_space) != key0:
            raise IntelColorUnsupported(
                f"Segmenty różnią się głębią lub sygnałem koloru / Segment colour mismatch: "
                f"{info.summary()} vs {first.summary()}"
            )

    hlg = signal == INTEL_COLOR_SIGNAL_HLG_BT2020
    if hlg and family == "HEVC" and out_bits != 10:
        raise IntelColorUnsupported(
            "Materiał HLG (HDR, 10-bit) nie może być zapisany jako HEVC 8-bit SDR bez tone mappingu; "
            "wybierz H.265 Main10 aby zachować HLG / "
            "HLG HDR 10-bit source cannot be exported as HEVC 8-bit SDR without tone mapping; choose H.265 Main10."
        )

    summary = first.summary()
    caps = int(color_caps or 0)
    if not (caps & INTEL_COLOR_CAP_CONFIG):
        # Legacy DLL (pre-P10.58G): only supports HLG 10-bit full-range (or H.264 legacy VP tonemap).
        if hlg and full and family in ("HEVC", "AV1") and out_bits == 10:
            return IntelColorPlan(False, signal, True, 10, 10, family, codec_key, first.kind, summary)
        if hlg and family == "H264":
            return IntelColorPlan(False, INTEL_COLOR_SIGNAL_SDR_BT709, False, 10, 8, family, codec_key, first.kind, summary)
        raise IntelColorUnsupported(
            f"Załadowana biblioteka Intel ({dll_name}) nie obsługuje trybu SDR (wymaga aktualizacji runtime P10.58G) / "
            f"Loaded Intel library ({dll_name}) lacks SDR colour ABI: {summary}"
        )

    if hlg and family == "H264":
        # Legacy D3D11 VP HLG -> BT.709 Studio NV12 for H.264
        return IntelColorPlan(False, INTEL_COLOR_SIGNAL_SDR_BT709, False, 10, 8, family, codec_key, first.kind, summary)

    need = INTEL_COLOR_CAP_RANGE
    if hlg:
        need |= INTEL_COLOR_CAP_HLG10_BT2020
    else:
        need |= INTEL_COLOR_CAP_PREVIEW_SDR
        if src_bits == 8 and out_bits == 8:
            need |= INTEL_COLOR_CAP_SDR8_BT709
        elif src_bits == 10 and out_bits == 10:
            need |= INTEL_COLOR_CAP_SDR10_BT709
        elif src_bits == 10 and out_bits == 8:
            need |= INTEL_COLOR_CAP_SDR10_TO_SDR8
        else:
            need |= INTEL_COLOR_CAP_SDR8_TO_SDR10

    if (caps & need) != need:
        raise IntelColorUnsupported(
            f"Biblioteka Intel ({dll_name}) nie deklaruje wymaganej możliwości koloru "
            f"(caps=0x{caps:02X}, wymagane 0x{need:02X}) / Missing Intel colour capability: {summary}"
        )

    return IntelColorPlan(True, signal, full, src_bits, out_bits, family, codec_key, first.kind, summary)


def can_generic_d3d11_handle_intel(
    codec: Any,
    clips: Iterable[VideoColorInfo],
    rotation_deg: int = 0,
) -> tuple[bool, str]:
    """Check whether Generic D3D11 (hevc_qsv) can execute an Intel request without changing codec/bit-depth/signal."""
    family, out_bits, codec_key = requested_intel_output(codec)
    if family != "HEVC":
        return False, (
            f"Generic D3D11 (Intel QSV) obsługuje wyłącznie HEVC (wybrano {family}) / "
            f"Generic D3D11 only supports HEVC (requested {family})."
        )
    rot = int(rotation_deg or 0) % 360
    if rot not in (0, 180):
        return False, (
            f"Generic D3D11 nie obsługuje rotacji {rot}° / Generic D3D11 does not support {rot}° rotation."
        )
    clips_list = list(clips)
    if not clips_list:
        return False, "Brak plików źródłowych / No source clips."
    try:
        first = clips_list[0]
        signal, src_bits, full = _source_signal(first)
        for info in clips_list[1:]:
            s, b, f = _source_signal(info)
            if (s, b, f, info.color_primaries, info.color_transfer, info.color_space) != (
                signal, src_bits, full, first.color_primaries, first.color_transfer, first.color_space
            ):
                return False, "Segmenty mają niespójne parametry koloru / Segments differ in colour properties."
    except IntelColorUnsupported as exc:
        return False, str(exc)

    if signal == INTEL_COLOR_SIGNAL_HLG_BT2020 and out_bits != 10:
        return False, (
            "Generic D3D11 nie konwertuje HLG do 8-bit SDR / Generic D3D11 does not tone-map HLG to 8-bit SDR."
        )
    if signal == INTEL_COLOR_SIGNAL_SDR_BT709 and src_bits != out_bits:
        return False, (
            f"Generic D3D11 zachowuje głębię źródła ({src_bits}-bit) i nie konwertuje {src_bits}→{out_bits}-bit "
            f"(wybrano {codec_key}) / Generic D3D11 preserves source {src_bits}-bit depth."
        )
    return True, ""


def probe_intel_clips(paths: Iterable[Any], ffmpeg_exe: Optional[str] = None) -> list[VideoColorInfo]:
    return [probe_video_color(str(getattr(p, "path", p)), ffmpeg_exe) for p in paths]


def native_color_caps(lib: Any) -> int:
    if lib is None or not hasattr(lib, "intel_native_get_color_caps"):
        return 0
    fn = lib.intel_native_get_color_caps
    fn.argtypes = []
    fn.restype = ctypes.c_uint32
    return int(fn())


def query_native_color_info(lib: Any) -> Optional[dict[str, int]]:
    if lib is None or not hasattr(lib, "intel_native_get_color_info"):
        return None
    fn = lib.intel_native_get_color_info
    fn.argtypes = [ctypes.POINTER(IntelColorInfo)]
    fn.restype = ctypes.c_int
    info = IntelColorInfo()
    info.struct_size = ctypes.sizeof(IntelColorInfo)
    if fn(ctypes.byref(info)) != 0:
        return None
    return {name: int(getattr(info, name)) for name, _ in IntelColorInfo._fields_ if name != "reserved"}


def verify_intel_color_applied(plan: IntelColorPlan, info: Optional[dict[str, int]]) -> list[str]:
    """Compare planned Intel colour parameters against ``intel_native_get_color_info``."""
    if not plan.explicit:
        return []
    if not info:
        return ["DLL nie zwróciła intel_native_get_color_info"]
    expected = {
        "explicit_config": 1,
        "signal": plan.signal,
        "full_range": int(plan.full_range),
        "source_bit_depth": plan.source_bits,
        "output_bit_depth": plan.output_bits,
        "vui_primaries": plan.vui[0],
        "vui_transfer": plan.vui[1],
        "vui_matrix": plan.vui[2],
        "vui_full_range": int(plan.full_range),
    }
    return [f"{k}={info.get(k)} (oczekiwano {v})" for k, v in expected.items() if info.get(k) != v]
