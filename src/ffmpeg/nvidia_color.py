"""Colour plan of NVIDIA Native D3D11/NVENC exports (P10.54L2).

Bit depth, matrix, transfer, primaries and range are decided independently (as Generic D3D11 in P10.53E):

* 8-bit SDR source      -> NV12 decode; HEVC Main (8-bit) or HEVC Main10 / AV1 10-bit, BT.709, source range;
* 10-bit SDR BT.709     -> P010 decode; HEVC Main10 / AV1 10-bit BT.709, or HEVC Main 8-bit (depth reduction);
* 10-bit HLG BT.2020    -> P010 decode; HEVC Main10 / AV1 10-bit BT.2020 HLG, source range.

A 10-bit file is never assumed to be HLG and an SDR file is never relabelled HLG. HLG -> 8-bit SDR would need
tone mapping, which the NVIDIA Native pipeline does not have, so it is refused (GUI pre-flight and exporter).
PQ/HDR10, wide-gamut SDR, unknown or inconsistent signalling and mixed segments are refused, never guessed.

The explicit colour ABI (``sc_h_nvenc_set_color_config``) is probed dynamically via ``sc_h_nvenc_get_color_caps``
(Modern DLL from P10.54L2 on; Pascal ``sc_h_nvenc_p400.dll`` from P10.54M/P10.59D3 on, without ``AV1_SIGNAL``). Older
DLLs - including historical ``telem_nvenc_p400_cull.dll`` or pre-P10.54L2/M builds - report no colour capabilities: for them
only the legacy path (10-bit HLG full range -> HEVC Main10 HLG, the behaviour they were built and validated for)
is allowed and no colour parameters are passed.
"""
from __future__ import annotations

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
from src.ffmpeg.nvidia_config import (
    NV_COLOR_CAP_AV1_SIGNAL,
    NV_COLOR_CAP_CONFIG,
    NV_COLOR_CAP_HLG10_BT2020,
    NV_COLOR_CAP_RANGE,
    NV_COLOR_CAP_SDR10_BT709,
    NV_COLOR_CAP_SDR10_TO_SDR8,
    NV_COLOR_CAP_SDR8_BT709,
    NV_COLOR_SIGNAL_HLG_BT2020,
    NV_COLOR_SIGNAL_SDR_BT709,
)

# ffmpeg names of (primaries, transfer, matrix) per signal; the same tags as Generic (COLOR_TAGS).
NV_COLOR_TAGS = {
    NV_COLOR_SIGNAL_SDR_BT709: ("bt709", "bt709", "bt709"),
    NV_COLOR_SIGNAL_HLG_BT2020: ("bt2020", "arib-std-b67", "bt2020nc"),
}
# ISO/IEC 23091-4 codes written by the DLL (VUI / AV1 sequence header).
NV_VUI_CODES = {
    NV_COLOR_SIGNAL_SDR_BT709: (1, 1, 1),
    NV_COLOR_SIGNAL_HLG_BT2020: (9, 18, 9),
}
_UNSET = ("", "unknown", "unspecified", "reserved")


class NvidiaColorUnsupported(HDRExportConfigError):
    """The requested NVIDIA Native colour combination cannot be exported correctly."""


@dataclass(frozen=True)
class NvidiaColorPlan:
    explicit: bool          # True: sc_h_nvenc_set_color_config is used (Modern DLL P10.54L2+)
    signal: int             # NV_COLOR_SIGNAL_*
    full_range: bool
    source_bits: int        # decode depth (NV12 = 8, P010 = 10)
    output_bits: int        # NVENC input / bitstream depth
    codec: str              # "HEVC" | "AV1"
    source_kind: str        # hdr_color KIND_* of the source
    source_summary: str = ""

    @property
    def tags(self) -> tuple[str, str, str]:
        return NV_COLOR_TAGS[self.signal]

    @property
    def vui(self) -> tuple[int, int, int]:
        return NV_VUI_CODES[self.signal]

    @property
    def hlg(self) -> bool:
        return self.signal == NV_COLOR_SIGNAL_HLG_BT2020

    @property
    def profile_label(self) -> str:
        if self.codec == "AV1":
            return f"AV1 Main {self.output_bits}-bit"
        return "HEVC Main10" if self.output_bits == 10 else "HEVC Main"

    @property
    def label(self) -> str:
        sig = "HLG/BT.2020" if self.hlg else "SDR/BT.709"
        return (f"{self.profile_label} {sig} {'full' if self.full_range else 'limited'} "
                f"({'P010' if self.source_bits == 10 else 'NV12'} -> {'P010' if self.output_bits == 10 else 'NV12'})")

    def mux_color_args(self) -> list[str]:
        """Container colour tags of the LIVE MUX (identical to the bitstream signalling)."""
        primaries, transfer, matrix = self.tags
        return ["-color_primaries", primaries, "-color_trc", transfer, "-colorspace", matrix,
                "-color_range", "pc" if self.full_range else "tv"]


def requested_output(codec: Any) -> tuple[str, int]:
    """(codec family, output bit depth) of a GUI/queue NVIDIA codec value."""
    c = str(codec or "").strip().lower()
    if "av1" in c:
        return "AV1", 10
    if "264" in c or "avc" in c:
        raise NvidiaColorUnsupported(
            "NVIDIA Native nie ma ścieżki H.264 (biblioteka koduje wyłącznie HEVC i AV1). "
            "Wybierz H.265 albo AV1.")
    if "sdr" in c:          # "hevc_sdr": H.265 8-bit SDR
        return "HEVC", 8
    return "HEVC", 10       # "hevc", "hevc_main10", "HEVC", "H.265 ..."


def _source_signal(info: VideoColorInfo) -> tuple[int, int, bool]:
    """(signal, source bits, full range) of one clip or NvidiaColorUnsupported with the reason."""
    summary = info.summary()
    reason = str(info.reason or "")
    if info.kind == KIND_HLG:
        if info.bit_depth != 10:
            raise NvidiaColorUnsupported(f"HLG {info.bit_depth}-bit nie jest obsługiwany (tylko 10-bit): {summary}")
        return NV_COLOR_SIGNAL_HLG_BT2020, 10, bool(info.full_range)
    if info.kind == KIND_PQ:
        raise NvidiaColorUnsupported(f"Źródło PQ/HDR10 nie jest obsługiwane przez NVIDIA Native: {summary}")
    if info.kind == KIND_SDR10:
        if info.bit_depth != 10:
            raise NvidiaColorUnsupported(f"{info.bit_depth}-bit SDR nie jest obsługiwany (tylko 8 i 10-bit): {summary}")
        tags = (info.color_primaries, info.color_transfer, info.color_space)
        if tags != NV_COLOR_TAGS[NV_COLOR_SIGNAL_SDR_BT709]:
            raise NvidiaColorUnsupported(
                "10-bit SDR wymaga pełnego oznaczenia BT.709 (primaries/transfer/macierz = bt709/bt709/bt709), "
                f"źródło ma {'/'.join(t or 'brak' for t in tags)}: {summary}")
        if info.full_range is None:
            raise NvidiaColorUnsupported(f"10-bit SDR o nieznanym zakresie (full/limited): {summary}")
        return NV_COLOR_SIGNAL_SDR_BT709, 10, bool(info.full_range)
    if info.kind == KIND_SDR8:
        if info.bit_depth != 8:
            raise NvidiaColorUnsupported(f"Nieobsługiwana głębia {info.bit_depth}-bit: {summary}")
        # 8-bit keeps the historical SDR classification (as Generic); explicit non-BT.709 tags are not relabelled.
        foreign = [f"{name}={value}" for name, value in (("primaries", info.color_primaries),
                                                         ("transfer", info.color_transfer),
                                                         ("macierz", info.color_space))
                   if value not in _UNSET and value != "bt709"]
        if foreign:
            raise NvidiaColorUnsupported(
                "8-bit SDR z oznaczeniem innym niż BT.709 (" + ", ".join(foreign) + ") — NVIDIA Native zapisuje "
                f"BT.709 i nie konwertuje macierzy: {summary}")
        return NV_COLOR_SIGNAL_SDR_BT709, 8, bool(info.full_range)
    raise NvidiaColorUnsupported(f"Nierozpoznany sygnał źródła ({info.kind}: {reason}): {summary}")


def plan_nvidia_native_color(codec: Any, clips: Iterable[VideoColorInfo], color_caps: int,
                             dll_name: str = "sc_h_nvenc_native.dll") -> NvidiaColorPlan:
    """Colour plan for all source clips, or NvidiaColorUnsupported (never a silent relabel or fallback)."""
    family, out_bits = requested_output(codec)
    clips = list(clips)
    if not clips:
        raise NvidiaColorUnsupported("Brak plików wideo do określenia sygnału koloru.")
    first = clips[0]
    signal, src_bits, full = _source_signal(first)
    key0 = (signal, src_bits, full, first.color_primaries, first.color_transfer, first.color_space)
    for info in clips[1:]:
        s, b, f = _source_signal(info)
        if (s, b, f, info.color_primaries, info.color_transfer, info.color_space) != key0:
            raise NvidiaColorUnsupported(
                f"Segmenty różnią się głębią lub sygnałem koloru: {info.summary()} vs {first.summary()}")
    hlg = signal == NV_COLOR_SIGNAL_HLG_BT2020
    if hlg and out_bits != 10:
        raise NvidiaColorUnsupported(
            "Materiał HLG (HDR, 10-bit) nie może zostać zapisany jako H.265 8-bit SDR: NVIDIA Native nie ma "
            "konwersji HDR→SDR (tone mapping), a samo obcięcie do 8 bitów dałoby błędne kolory. "
            "Wybierz H.265 Main10 lub AV1 (HLG zostanie zachowany).")
    summary = first.summary()
    caps = int(color_caps or 0)
    if not caps & NV_COLOR_CAP_CONFIG:
        # Pre-P10.54L2 DLL (incl. Pascal): only the path it was built for; no colour parameters are passed.
        if hlg and full and family == "HEVC" and out_bits == 10:
            return NvidiaColorPlan(False, signal, True, 10, 10, family, first.kind, summary)
        raise NvidiaColorUnsupported(
            f"Załadowana biblioteka NVIDIA ({dll_name}) nie obsługuje jawnej sygnalizacji koloru "
            "(brak sc_h_nvenc_get_color_caps, wymagana Modern DLL P10.54L2). Obsługuje wyłącznie HLG 10-bit "
            "(full range) → H.265 Main10 HLG; eksport tego materiału/formatu dałby błędne kolory lub oznaczenia: "
            f"{summary}")
    need = NV_COLOR_CAP_RANGE
    if hlg:
        need |= NV_COLOR_CAP_HLG10_BT2020
    elif src_bits == 8:
        need |= NV_COLOR_CAP_SDR8_BT709
    elif out_bits == 10:
        need |= NV_COLOR_CAP_SDR10_BT709
    else:
        need |= NV_COLOR_CAP_SDR10_TO_SDR8
    if family == "AV1":
        need |= NV_COLOR_CAP_AV1_SIGNAL
    if caps & need != need:
        raise NvidiaColorUnsupported(
            f"Biblioteka NVIDIA ({dll_name}) nie deklaruje wymaganej możliwości koloru "
            f"(caps=0x{caps:02X}, wymagane 0x{need:02X}): {summary}")
    return NvidiaColorPlan(True, signal, full, src_bits, out_bits, family, first.kind, summary)


def probe_clips(paths: Iterable[Any], ffmpeg_exe: Optional[str] = None) -> list[VideoColorInfo]:
    return [probe_video_color(str(getattr(p, "path", p)), ffmpeg_exe) for p in paths]


def verify_applied(plan: NvidiaColorPlan, info: Optional[dict]) -> list[str]:
    """Differences between the plan and sc_h_nvenc_get_color_info (empty = consistent)."""
    if not plan.explicit:
        return []
    if not info:
        return ["DLL nie zwróciła sc_h_nvenc_get_color_info"]
    expected = {
        "explicit_config": 1, "signal": plan.signal, "full_range": int(plan.full_range),
        "source_bit_depth": plan.source_bits, "output_bit_depth": plan.output_bits,
        "vui_primaries": plan.vui[0], "vui_transfer": plan.vui[1], "vui_matrix": plan.vui[2],
        "vui_full_range": int(plan.full_range), "codec": 1 if plan.codec == "AV1" else 0,
    }
    return [f"{k}={info.get(k)} (oczekiwano {v})" for k, v in expected.items() if info.get(k) != v]


def describe_info(info: Optional[dict]) -> str:
    if not info:
        return "n/a"
    fmt = {103: "NV12", 104: "P010"}
    return (f"explicit={info.get('explicit_config')} signal={info.get('signal')} range="
            f"{'full' if info.get('full_range') else 'limited'} decode={fmt.get(info.get('decode_format'), info.get('decode_format'))} "
            f"output={fmt.get(info.get('output_format'), info.get('output_format'))} ({info.get('output_bit_depth')}-bit) "
            f"vui={info.get('vui_primaries')}/{info.get('vui_transfer')}/{info.get('vui_matrix')} "
            f"full={info.get('vui_full_range')} compositor={'shader' if info.get('compositor') else 'videoprocessor'}")


def dll_display_name(dll: Any) -> str:
    try:
        return Path(getattr(dll, "_target_path", "") or getattr(dll, "_name", "")).name or "sc_h_nvenc_native.dll"
    except Exception:
        return "sc_h_nvenc_native.dll"
