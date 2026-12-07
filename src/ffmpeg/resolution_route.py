"""Which backend can honour the requested resolutions? (NVIDIA Native D3D11 vs Generic D3D11).

NVIDIA Native D3D11 is a fixed 3840x2160 pipeline: pipeline configuration, HUD canvas geometry, Direct2D static caches,
decoder surface checks and NVENC session all assume 4K. It therefore supports exactly: source 3840x2160 -> export 3840x2160.
Every other combination (1080p source, 1080p export, upscaling, 8K, portrait...) is routed to Generic D3D11, which
decodes with D3D11VA, composites on the GPU and encodes with NVENC (hevc_nvenc) at arbitrary input/output sizes.
The route is never silent: callers get a user-facing notice, and the CPU is never chosen.

Dimensions are the VISIBLE display size reported by ffprobe (width/height), after container rotation of 90/270 degrees.
Never the decoder's coded/aligned surface size (a 1080p stream is coded as 1920x1088).
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

NATIVE_SIZE = (3840, 2160)
NATIVE_BACKENDS = ("native_d3d11", "NVIDIA Native D3D11")

_CACHE: dict[tuple[str, float, int], tuple[int, int]] = {}


@dataclass(frozen=True)
class RouteDecision:
    encoder: str                     # backend that will actually run ("nv" or "generic")
    changed: bool
    reason: str = ""                 # technical, for logs
    notice: str = ""                 # user-facing (Polish)
    source_sizes: tuple = ()
    output_size: Optional[tuple] = None
    error: str = ""                  # non-empty: no hardware backend can keep the selection; refuse BEFORE export


def visible_size(ffprobe_exe: str, path: str | Path) -> Optional[tuple[int, int]]:
    """Visible video size (rotation-aware) from ffprobe; cached per (path, mtime, size)."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p), st.st_mtime, st.st_size)
    if key in _CACHE:
        return _CACHE[key]
    try:
        r = subprocess.run([str(ffprobe_exe), "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height:stream_side_data=rotation:stream_tags=rotate", "-of", "json", str(p)],
                           capture_output=True, text=True, timeout=20)
        stream = json.loads(r.stdout)["streams"][0]
    except Exception:
        return None
    w, h = int(stream["width"]), int(stream["height"])
    rot = 0
    for sd in stream.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"])))
    if not rot:
        try:
            rot = int((stream.get("tags") or {}).get("rotate", 0))
        except Exception:
            rot = 0
    if abs(rot) % 180 == 90:
        w, h = h, w
    _CACHE[key] = (w, h)
    return w, h


def output_size(resolution_name: str, source: tuple[int, int]) -> tuple[int, int]:
    from src.ffmpeg.command_builder import RESOLUTION_MAP
    target = RESOLUTION_MAP.get(str(resolution_name or "source").strip().lower())
    return tuple(target) if target else tuple(source)


def native_supported(sources: Iterable[tuple[int, int]], out: tuple[int, int]) -> bool:
    return all(tuple(s) == NATIVE_SIZE for s in sources) and tuple(out) == NATIVE_SIZE


def intel_native_supported(sources: Iterable[tuple[int, int]], out: tuple[int, int]) -> bool:
    """Intel Native D3D11: 3840x2160 input; the D3D11 Video Processor scales on the GPU to any even
    output size up to 3840x2160 (4K, 1080p, 720p, 480p). Upscaling (5.3K/8K) is not supported."""
    w, h = (int(v) for v in out)
    return (all(tuple(s) == NATIVE_SIZE for s in sources)
            and 64 <= w <= NATIVE_SIZE[0] and 64 <= h <= NATIVE_SIZE[1] and w % 2 == 0 and h % 2 == 0)


def decide(encoder: str, nvidia_backend: str, sources: list[tuple[int, int]], resolution_name: str,
           codec: str = "", *, clips=None, cut_regions=None, color_caps: int | None = None) -> RouteDecision:
    """`encoder` must already be resolved (not "auto"). Routes NVIDIA Native & Intel Native when needed."""
    enc = str(encoder or "").strip().lower()
    if enc == "intel":
        return _decide_intel(sources, resolution_name, codec,
                             clips=clips, cut_regions=cut_regions, color_caps=color_caps)
    if enc not in ("nv", "nvidia") or (nvidia_backend and nvidia_backend not in NATIVE_BACKENDS):
        return RouteDecision(enc, False)
    if not sources:
        return RouteDecision(enc, False)
    out = output_size(resolution_name, sources[0])
    if native_supported(sources, out):
        return RouteDecision(enc, False, source_sizes=tuple(sources), output_size=out)
    src_txt = ", ".join(f"{w}x{h}" for w, h in dict.fromkeys(tuple(s) for s in sources))
    reason = f"native_d3d11 supports only {NATIVE_SIZE[0]}x{NATIVE_SIZE[1]} -> {NATIVE_SIZE[0]}x{NATIVE_SIZE[1]}; source={src_txt} output={out[0]}x{out[1]}"
    src_pl = src_txt.replace("x", "×")
    notice = (f"NVIDIA Native D3D11 obsługuje wyłącznie źródło i eksport 3840×2160 (źródło: {src_pl}, eksport: {out[0]}×{out[1]}). "
              f"Eksport wykonuje Generic D3D11: dekodowanie D3D11VA i kodowanie NVENC na karcie NVIDIA (bez CPU), z wybraną rozdzielczością.")
    return RouteDecision("generic", True, reason, notice, tuple(sources), out)


GENERIC_INTEL_CODECS = ("hevc", "hevc_sdr")   # Generic D3D11 on Intel encodes hevc_qsv Main / Main10 (VBR)
_INTEL_CODEC_LABELS = {"hevc": "HEVC Main10", "h264": "H.264", "av1": "AV1", "hevc_sdr": "HEVC 8-bit SDR"}


def normalize_intel_codec(codec: str) -> str:
    c = str(codec or "hevc").strip().lower().removesuffix("_qsv")
    return {"avc": "h264", "h265": "hevc"}.get(c, c)


def _probe_intel_color_caps() -> int:
    try:
        from src.ffmpeg.intel_native_exporter import _load_native_intel_dll
        from src.ffmpeg.intel_color import native_color_caps
        return native_color_caps(_load_native_intel_dll())
    except Exception:
        return 0


def _decide_intel(
    sources: list[tuple[int, int]],
    resolution_name: str,
    codec: str = "",
    *,
    clips=None,
    cut_regions=None,
    color_caps: int | None = None,
) -> RouteDecision:
    """Intel Native D3D11 for 4K sources at any output size <= 4K without cuts when DLL supports the colour plan.
    Otherwise Generic D3D11 with Intel QSV ONLY when it keeps the selected codec and colour signal safely.
    Never silent, never CPU, never a codec/HLG mismatch."""
    c = normalize_intel_codec(codec)
    if not sources:
        return RouteDecision("intel", False)
    out = output_size(resolution_name, sources[0])
    src_txt = ", ".join(f"{w}x{h}" for w, h in dict.fromkeys(tuple(s) for s in sources))
    src_pl = src_txt.replace("x", "\u00d7")
    label = _INTEL_CODEC_LABELS.get(c, c)

    color_error = ""
    if clips:
        from src.ffmpeg.intel_color import (
            IntelColorUnsupported,
            can_generic_d3d11_handle_intel,
            plan_intel_native_color,
        )
        caps = _probe_intel_color_caps() if color_caps is None else int(color_caps)
        try:
            plan_intel_native_color(c, clips, caps)
        except IntelColorUnsupported as exc:
            color_error = str(exc)

    size_ok = intel_native_supported(sources, out)
    cuts_ok = not bool(cut_regions)
    if size_ok and cuts_ok and not color_error:
        return RouteDecision("intel", False, source_sizes=tuple(sources), output_size=out)

    reasons = []
    if not cuts_ok:
        reasons.append("cut_regions active (Intel Native is sequential without seek ABI)")
    if not size_ok:
        reasons.append(
            f"intel native_d3d11 supports {NATIVE_SIZE[0]}x{NATIVE_SIZE[1]} input -> output <= "
            f"{NATIVE_SIZE[0]}x{NATIVE_SIZE[1]}; source={src_txt} output={out[0]}x{out[1]}"
        )
    if color_error:
        reasons.append(color_error)
    reason = "; ".join(reasons)

    generic_ok = False
    generic_why = ""
    if c in GENERIC_INTEL_CODECS:
        if out[0] >= 64 and out[1] >= 64 and (out[0] % 2 == 0) and (out[1] % 2 == 0) and all(w >= 64 and h >= 64 for w, h in sources):
            if clips:
                from src.ffmpeg.intel_color import can_generic_d3d11_handle_intel
                generic_ok, generic_why = can_generic_d3d11_handle_intel(c, clips)
            else:
                generic_ok = True
        else:
            generic_why = f"Nieprawidłowa rozdzielczość dla Generic D3D11 ({out[0]}\u00d7{out[1]})."
    else:
        generic_why = f"Generic D3D11 (Intel QSV) nie obsługuje kodeka {label} (wyłącznie HEVC)."

    if generic_ok:
        if not cuts_ok:
            why_pl = f"wycięcia A/B ({len(cut_regions)} cięć) nie są obsługiwane w trybie Intel Native"
        elif color_error:
            why_pl = "załadowany runtime Intel Native nie obsługuje wybranej konfiguracji koloru SDR"
        else:
            why_pl = (
                f"Intel Native D3D11 obsługuje wyłącznie źródło 3840\u00d72160 i eksport do 3840\u00d72160 "
                f"(źródło: {src_pl}, eksport: {out[0]}\u00d7{out[1]})"
            )
        notice = (
            f"{why_pl}. Eksport wykonuje Generic D3D11: dekodowanie D3D11VA i sprzętowe kodowanie "
            f"Intel QSV (hevc_qsv), kodek {label}, bez CPU, w wybranej rozdzielczości {out[0]}\u00d7{out[1]}."
        )
        return RouteDecision("generic", True, reason + f"; codec={c} kept", notice, tuple(sources), out)

    if not size_ok and not cuts_ok:
        pass
    error = (
        f"Intel: kombinacja {label} + źródło {src_pl} + eksport {out[0]}\u00d7{out[1]}"
        + (" z wycięciami A/B" if not cuts_ok else "")
        + f" jest niedostępna sprzętowo. {color_error or reason} {generic_why} "
        + "Kodek nie zostanie zmieniony i eksport nie został rozpoczęty."
    ).strip()
    return RouteDecision("intel", False, reason + f"; generic rejected: {generic_why}", "", tuple(sources), out, error)
