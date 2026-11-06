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


def decide(encoder: str, nvidia_backend: str, sources: list[tuple[int, int]], resolution_name: str) -> RouteDecision:
    """`encoder` must already be resolved (not "auto"). Only NVIDIA Native D3D11 is ever re-routed."""
    enc = str(encoder or "").strip().lower()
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
