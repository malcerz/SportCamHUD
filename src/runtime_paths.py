"""SportCamHUD Central Runtime Path and Vendor Isolation Resolver.

Provides canonical, isolated runtime path resolution for:
- Common runtime (FFmpeg, telemetry parsers, shared licenses)
- AMD runtime (AMF native pipeline, AMD-specific dependencies)
- Intel runtime (Intel D3D11/oneVPL native pipeline, FFmpeg shared runtime dependencies)
- NVIDIA runtime (NVENC native pipeline, NVIDIA-specific dependencies)

Enforces strict vendor isolation:
- No cross-vendor DLL directory additions.
- No cross-vendor runtime binary loading.
- No lookups in legacy source build directories or external checkouts.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, List, NamedTuple, Optional, Tuple


_APP_ROOT: Optional[Path] = None
_ACTIVE_DLL_DIRS: dict[str, list[Any]] = {}


def get_app_root() -> Path:
    """Return the canonical application root directory."""
    global _APP_ROOT
    if _APP_ROOT is None:
        if getattr(sys, "frozen", False):
            _APP_ROOT = Path(sys.executable).resolve().parent
        else:
            _APP_ROOT = Path(__file__).resolve().parent.parent
    return _APP_ROOT


def set_app_root(root: Path | str) -> None:
    """Set or override application root (primarily for testing/harness)."""
    global _APP_ROOT
    _APP_ROOT = Path(root).resolve()


def get_runtime_dir() -> Path:
    """Return the base runtime directory (<app_root>/runtime)."""
    return get_app_root() / "runtime"


def get_common_runtime_dir() -> Path:
    """Return the common runtime directory (<app_root>/runtime/common)."""
    return get_runtime_dir() / "common"


def get_common_runtime() -> Path:
    """Alias for get_common_runtime_dir."""
    return get_common_runtime_dir()


def get_amd_runtime_dir() -> Path:
    """Return the AMD-specific runtime directory (<app_root>/runtime/amd)."""
    return get_runtime_dir() / "amd"


def get_amd_runtime() -> Path:
    """Alias for get_amd_runtime_dir."""
    return get_amd_runtime_dir()


def get_intel_runtime_dir() -> Path:
    """Return the Intel-specific runtime directory (<app_root>/runtime/intel)."""
    return get_runtime_dir() / "intel"


def get_intel_runtime() -> Path:
    """Alias for get_intel_runtime_dir."""
    return get_intel_runtime_dir()


def get_nvidia_runtime_dir() -> Path:
    """Return the NVIDIA-specific runtime directory (<app_root>/runtime/nvidia)."""
    return get_runtime_dir() / "nvidia"


def get_nvidia_runtime() -> Path:
    """Alias for get_nvidia_runtime_dir."""
    return get_nvidia_runtime_dir()


def get_amd_native_dll() -> Path:
    """Return canonical path to sc_h_amd_native.dll."""
    from src.sc_h_env import sc_h_env

    override = (sc_h_env("AMD_NATIVE_DLL", "") or "").strip()
    if override:
        return Path(override).resolve()
    return get_amd_runtime_dir() / "bin" / "sc_h_amd_native.dll"


def get_intel_native_dll() -> Path:
    """Return canonical path to telem_intel_native.dll."""
    from src.sc_h_env import sc_h_env

    override = (sc_h_env("INTEL_NATIVE_DLL", "") or "").strip()
    if override:
        return Path(override).resolve()
    return get_intel_runtime_dir() / "bin" / "telem_intel_native.dll"


_DETECTED_NVIDIA_MODEL: Optional[str] = None


def detect_nvidia_gpu_model() -> str:
    """Detect NVIDIA GPU model name (e.g. 'Quadro P400', 'GeForce RTX 3080'). Cached."""
    global _DETECTED_NVIDIA_MODEL
    if _DETECTED_NVIDIA_MODEL is not None:
        return _DETECTED_NVIDIA_MODEL
    model = ""
    # 1. Try fast nvidia-smi query (~0.05s)
    try:
        startupinfo = None
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=1,
            startupinfo=startupinfo,
        )
        if res.returncode == 0 and res.stdout.strip():
            model = res.stdout.strip().splitlines()[0].strip()
    except Exception:
        pass

    # 2. Fallback to PowerShell / CIM / WMI if nvidia-smi unavailable
    if not model and sys.platform == "win32":
        try:
            from src.gui.qt.mpv_hwdec import detect_gpu_adapters
            for adapter in detect_gpu_adapters():
                if adapter.get("vendor") == "nv":
                    model = adapter.get("name", "")
                    break
        except Exception:
            pass

    _DETECTED_NVIDIA_MODEL = model
    return model


def is_nvidia_p400_detected() -> bool:
    """Return True if the detected NVIDIA GPU is a Quadro P400 or Pascal GP107."""
    model = detect_nvidia_gpu_model().lower()
    return "p400" in model or "gp107" in model


# --------------------------------------------------------------------------------------
# NVIDIA native DLL selection (P1.3 / P10.59D2 / P10.59D3): by real GPU architecture, never by "not a P400".
#   Pascal and older (compute capability <= 6.x)  -> sc_h_nvenc_p400.dll    (Pascal build, 648 B ABI, SDK 13.0)
#   Volta/Turing/Ampere/Ada/Blackwell (>= 7.0)    -> sc_h_nvenc_native.dll  (Modern build, 656 B ABI, SDK 13.1)
# A missing/unknown/mixed configuration is reported, the other generation's DLL is never used silently.
# --------------------------------------------------------------------------------------
NVIDIA_PASCAL_DLL_NAME = "sc_h_nvenc_p400.dll"
NVIDIA_PASCAL_CULL_DLL_NAME = "sc_h_nvenc_p400_cull.dll"
NVIDIA_MODERN_DLL_NAME = "sc_h_nvenc_native.dll"

# Production rollout toggle for Quadro P400 route-culled DLL (P1.6).
# Kept False until final user acceptance; when True (or when SC_H_NVENC_P400_CULL=1 / TELEM_NVENC_P400_CULL=1),
# Quadro P400 selects sc_h_nvenc_p400_cull.dll with automatic fallback to sc_h_nvenc_p400.dll.
NVIDIA_P400_ENABLE_CULL_DEFAULT: bool = False


class NvidiaDllSelectionError(RuntimeError):
    """The NVIDIA native DLL for this machine cannot be determined or is missing."""


class NvidiaGpuInfo(NamedTuple):
    name: str
    compute_cap: Optional[Tuple[int, int]]   # (major, minor) or None when the driver does not report it
    source: str                              # "nvidia-smi" | "cuda" | "wmi"


class NvidiaDllSelection(NamedTuple):
    path: Optional[Path]
    variant: str                 # "pascal" | "modern" | "override" | "variant-env" | "error"
    arch: str                    # "pascal" | "modern" | "unknown" | "n/a"
    gpu: str                     # description of the GPU(s) the decision was based on
    reason: str
    error: str = ""


_PASCAL_NAME_RE = re.compile(
    r"\b(GTX\s*10\d\d|GT\s*10\d\d|TITAN\s*X\s*\(?Pascal|TITAN\s*Xp|Quadro\s*P\d{3,4}|Tesla\s*P\d+|GP10\d)\b", re.I)
_MODERN_NAME_RE = re.compile(r"\b(RTX|GTX\s*16\d\d|TITAN\s*RTX|TITAN\s*V|Tesla\s*V100|Quadro\s*GV100|GV100)\b", re.I)

_NVIDIA_GPU_CACHE: Optional[List[NvidiaGpuInfo]] = None


def _hidden_startupinfo():
    if os.name != "nt":
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = subprocess.SW_HIDE
    return si


def _query_nvidia_gpus_smi() -> List[NvidiaGpuInfo]:
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,compute_cap", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5, startupinfo=_hidden_startupinfo(),
        )
    except Exception:
        return []
    if res.returncode != 0:
        return []
    gpus: List[NvidiaGpuInfo] = []
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        name, _, cap = line.rpartition(",")
        name, cap = name.strip(), cap.strip()
        m = re.fullmatch(r"(\d+)\.(\d+)", cap)
        if not name:           # older drivers reject compute_cap and print only an error/one column
            continue
        gpus.append(NvidiaGpuInfo(name, (int(m.group(1)), int(m.group(2))) if m else None, "nvidia-smi"))
    return gpus


def _query_nvidia_gpus_cuda() -> List[NvidiaGpuInfo]:
    """Driver API (nvcuda.dll): compute capability without spawning a process."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        cuda = ctypes.WinDLL("nvcuda.dll")
        if cuda.cuInit(0) != 0:
            return []
        count = ctypes.c_int(0)
        if cuda.cuDeviceGetCount(ctypes.byref(count)) != 0:
            return []
        gpus: List[NvidiaGpuInfo] = []
        for i in range(count.value):
            dev = ctypes.c_int(0)
            if cuda.cuDeviceGet(ctypes.byref(dev), i) != 0:
                continue
            name = ctypes.create_string_buffer(256)
            cuda.cuDeviceGetName(name, 256, dev)
            major, minor = ctypes.c_int(0), ctypes.c_int(0)
            ok = (cuda.cuDeviceGetAttribute(ctypes.byref(major), 75, dev) == 0
                  and cuda.cuDeviceGetAttribute(ctypes.byref(minor), 76, dev) == 0)
            gpus.append(NvidiaGpuInfo(name.value.decode("utf-8", "replace"), (major.value, minor.value) if ok else None, "cuda"))
        return gpus
    except Exception:
        return []


def detect_nvidia_gpus(refresh: bool = False) -> List[NvidiaGpuInfo]:
    """All NVIDIA GPUs with name and compute capability (nvidia-smi, then the CUDA driver API). Cached."""
    global _NVIDIA_GPU_CACHE
    if _NVIDIA_GPU_CACHE is not None and not refresh:
        return _NVIDIA_GPU_CACHE
    gpus = _query_nvidia_gpus_smi()
    if not gpus or any(g.compute_cap is None for g in gpus):
        cuda_gpus = _query_nvidia_gpus_cuda()
        if cuda_gpus:
            if not gpus or len(cuda_gpus) == len(gpus):
                gpus = cuda_gpus if not gpus else [
                    g if g.compute_cap is not None else c for g, c in zip(gpus, cuda_gpus)]
    _NVIDIA_GPU_CACHE = gpus
    return gpus


def classify_nvidia_architecture(gpu: NvidiaGpuInfo) -> str:
    """'pascal' (Pascal and older), 'modern' (Volta and newer) or 'unknown'.

    Compute capability is authoritative (6.x = Pascal GP10x, 7.0 Volta, 7.5 Turing, 8.x Ampere/Ada, 9.x Hopper,
    10.x/12.x Blackwell). The name is used only when the driver reports no capability, and only for positively
    recognised families: an unrecognised card is 'unknown', not 'modern'.
    """
    if gpu.compute_cap is not None:
        return "pascal" if gpu.compute_cap[0] <= 6 else "modern"
    if _PASCAL_NAME_RE.search(gpu.name):
        return "pascal"
    if _MODERN_NAME_RE.search(gpu.name):
        return "modern"
    return "unknown"


def resolve_nvidia_native_dll_selection(refresh: bool = False) -> NvidiaDllSelection:
    """Decide which NVIDIA native DLL (sc_h_nvenc_native / sc_h_nvenc_p400) belongs to this machine."""
    from src.sc_h_env import sc_h_env

    bin_dir = get_nvidia_runtime_dir() / "bin"
    override = (sc_h_env("NVENC_DLL_OVERRIDE", "") or "").strip()
    if override:
        return NvidiaDllSelection(Path(override).resolve(), "override", "n/a", "", "SC_H_NVENC_DLL_OVERRIDE")
    variant = (sc_h_env("NVENC_VARIANT", "") or "").strip().lower()
    if variant in ("p400", "pascal"):
        return NvidiaDllSelection(bin_dir / NVIDIA_PASCAL_DLL_NAME, "variant-env", "n/a", "", "SC_H_NVENC_VARIANT=" + variant)
    if variant in ("p400_cull", "pascal_cull", "cull"):
        cull_p = bin_dir / NVIDIA_PASCAL_CULL_DLL_NAME
        if cull_p.exists():
            return NvidiaDllSelection(cull_p, "variant-env", "n/a", "", "SC_H_NVENC_VARIANT=" + variant)
        return NvidiaDllSelection(bin_dir / NVIDIA_PASCAL_DLL_NAME, "variant-env", "n/a", "", "SC_H_NVENC_VARIANT=" + variant + " (fallback to sc_h_nvenc_p400.dll)")
    if variant in ("native", "rtx", "modern"):
        return NvidiaDllSelection(bin_dir / NVIDIA_MODERN_DLL_NAME, "variant-env", "n/a", "", "SC_H_NVENC_VARIANT=" + variant)

    gpus = detect_nvidia_gpus(refresh)
    if not gpus:
        return NvidiaDllSelection(None, "error", "n/a", "", "no NVIDIA GPU detected",
                                  "Nie wykryto karty NVIDIA (nvidia-smi / sterownik CUDA niedostępne) - nie można wybrać biblioteki sc_h_nvenc.")
    desc = "; ".join(f"{g.name} (cc {g.compute_cap[0]}.{g.compute_cap[1]})" if g.compute_cap else f"{g.name} (cc ?)" for g in gpus)
    archs = {classify_nvidia_architecture(g) for g in gpus}
    if "unknown" in archs:
        return NvidiaDllSelection(None, "error", "unknown", desc, "architecture not recognised",
                                  f"Nie rozpoznano architektury GPU NVIDIA: {desc}. Ustaw jawnie SC_H_NVENC_VARIANT=p400 (Pascal) "
                                  f"albo SC_H_NVENC_VARIANT=native (Turing i nowsze).")
    if len(archs) > 1:
        return NvidiaDllSelection(None, "error", "mixed", desc, "mixed architectures",
                                  f"W systemie są karty NVIDIA różnych generacji ({desc}). Ustaw jawnie SC_H_NVENC_VARIANT=p400 albo native.")
    arch = archs.pop()
    if arch == "pascal":
        cull_env = (sc_h_env("NVENC_P400_CULL", "") or "").strip().lower()
        is_p400_family = all(("p400" in g.name.lower() or "gp107" in g.name.lower()) for g in gpus)
        use_p400_cull = (
            cull_env in ("1", "true", "yes", "on")
            or (NVIDIA_P400_ENABLE_CULL_DEFAULT and is_p400_family and cull_env not in ("0", "false", "no", "off"))
        )
        cull_path = bin_dir / NVIDIA_PASCAL_CULL_DLL_NAME
        if use_p400_cull and cull_path.exists():
            return NvidiaDllSelection(cull_path, "pascal-cull", arch, desc, "GPU architecture pascal (P400 route cull)")
    name = NVIDIA_PASCAL_DLL_NAME if arch == "pascal" else NVIDIA_MODERN_DLL_NAME
    path = bin_dir / name
    reason = f"GPU architecture {arch}"
    if not path.exists():
        return NvidiaDllSelection(path, "error", arch, desc, reason,
                                  f"Brak biblioteki {name} wymaganej dla GPU '{desc}' (architektura: {arch}): {path}. "
                                  f"Inna generacja biblioteki nie zostanie użyta zamiast niej.")
    return NvidiaDllSelection(path, arch, arch, desc, reason)


def get_nvidia_native_dll_if_any() -> Optional[Path]:
    """Path of the DLL selected for this GPU, or None when there is none (missing / unknown architecture)."""
    sel = resolve_nvidia_native_dll_selection()
    if sel.error or sel.path is None:
        return None
    return sel.path if sel.path.exists() else None


def get_nvidia_native_p400_dll() -> Path:
    """Return canonical path to sc_h_nvenc_p400.dll (Pascal build)."""
    from src.sc_h_env import sc_h_env

    override = (sc_h_env("NVENC_DLL_OVERRIDE", "") or "").strip()
    if override:
        return Path(override).resolve()
    return get_nvidia_runtime_dir() / "bin" / NVIDIA_PASCAL_DLL_NAME


def get_nvidia_native_dll() -> Path:
    """Return the NVIDIA native DLL for this machine's GPU architecture.

    Raises NvidiaDllSelectionError (clear message) when the architecture is unknown/mixed or the required DLL is missing.
    """
    sel = resolve_nvidia_native_dll_selection()
    if sel.error:
        raise NvidiaDllSelectionError(sel.error)
    assert sel.path is not None
    return sel.path


def get_common_ffmpeg_exe() -> Path:
    """Return canonical path to common ffmpeg.exe (Intel, AMD, CPU)."""
    common_exe = get_common_runtime_dir() / "ffmpeg" / "ffmpeg.exe"
    if common_exe.exists():
        return common_exe
    root_exe = get_app_root() / "ffmpeg.exe"
    if root_exe.exists():
        return root_exe
    return common_exe


def get_common_ffprobe_exe() -> Path:
    """Return canonical path to common ffprobe.exe (Intel, AMD, CPU)."""
    common_exe = get_common_runtime_dir() / "ffmpeg" / "ffprobe.exe"
    if common_exe.exists():
        return common_exe
    root_exe = get_app_root() / "ffprobe.exe"
    if root_exe.exists():
        return root_exe
    return common_exe


def get_nvidia_ffmpeg_exe() -> Path:
    """Return canonical path to NVIDIA vendor-isolated ffmpeg.exe (falling back to common if absent)."""
    from src.sc_h_env import sc_h_env

    override = (sc_h_env("NVIDIA_FFMPEG_EXE", "") or "").strip()
    if override:
        return Path(override).resolve()
    nv_exe = get_nvidia_runtime_dir() / "ffmpeg" / "ffmpeg.exe"
    if nv_exe.exists():
        return nv_exe
    return get_common_ffmpeg_exe()


def get_nvidia_ffprobe_exe() -> Path:
    """Return canonical path to NVIDIA vendor-isolated ffprobe.exe (falling back to common if absent)."""
    from src.sc_h_env import sc_h_env

    override = (sc_h_env("NVIDIA_FFPROBE_EXE", "") or "").strip()
    if override:
        return Path(override).resolve()
    nv_probe = get_nvidia_runtime_dir() / "ffmpeg" / "ffprobe.exe"
    if nv_probe.exists():
        return nv_probe
    return get_common_ffprobe_exe()


def get_ffmpeg_exe(vendor: Optional[str] = None) -> Path:
    """Return canonical path to ffmpeg.exe, routing to vendor-specific binary if requested."""
    if vendor and str(vendor).strip().lower() in ("nv", "nvidia"):
        return get_nvidia_ffmpeg_exe()
    return get_common_ffmpeg_exe()


def get_ffprobe_exe(vendor: Optional[str] = None) -> Path:
    """Return canonical path to ffprobe.exe, routing to vendor-specific binary if requested."""
    if vendor and str(vendor).strip().lower() in ("nv", "nvidia"):
        return get_nvidia_ffprobe_exe()
    return get_common_ffprobe_exe()


def get_telemetry_parser_dir() -> Path:
    """Return canonical directory containing the DJI telemetry parser runtime."""
    common_p = get_common_runtime_dir() / "telemetry" / "telemetry_parser"
    if common_p.exists():
        return common_p
    return get_runtime_dir() / "telemetry_parser"


def get_native_source_dir(vendor: str) -> Path:
    """Return canonical source directory for a vendor native pipeline."""
    v = vendor.lower()
    return get_app_root() / "src" / "native" / v


def compute_file_sha256(file_path: Path | str) -> str:
    """Compute and return hexadecimal SHA256 of a file."""
    p = Path(file_path)
    if not p.is_file():
        return "missing"
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1048576):
            h.update(chunk)
    return h.hexdigest()


def activate_vendor_dll_directory(vendor: str) -> list[Any]:
    """Add ONLY the selected vendor and common directories to Windows DLL search path.

    Strictly forbids loading foreign vendor directories (e.g. AMD when Intel is active).
    Returns list of directory handles added.
    """
    v = vendor.lower()
    if v not in {"amd", "intel", "nvidia", "common"}:
        raise ValueError(f"Unknown vendor for DLL isolation: {vendor}")

    if not hasattr(os, "add_dll_directory"):
        return []

    if v in _ACTIVE_DLL_DIRS and _ACTIVE_DLL_DIRS[v]:
        return _ACTIVE_DLL_DIRS[v]

    handles: list[Any] = []

    # 1. Common runtime directories (FFmpeg / telemetry / shared generic FFmpeg DLLs) if relevant
    common_bin = get_common_runtime_dir() / "ffmpeg"
    if common_bin.exists():
        try:
            handles.append(os.add_dll_directory(str(common_bin.resolve())))
        except Exception:
            pass

    generic_bin = get_runtime_dir() / "generic" / "bin"
    if generic_bin.exists():
        try:
            handles.append(os.add_dll_directory(str(generic_bin.resolve())))
        except Exception:
            pass

    # 2. Selected vendor bin directory ONLY
    if v == "amd":
        vendor_bin = get_amd_runtime_dir() / "bin"
    elif v == "intel":
        vendor_bin = get_intel_runtime_dir() / "bin"
    elif v == "nvidia":
        vendor_bin = get_nvidia_runtime_dir() / "bin"
    else:
        vendor_bin = None

    if vendor_bin is not None and vendor_bin.exists():
        try:
            handles.append(os.add_dll_directory(str(vendor_bin.resolve())))
        except Exception:
            pass

    _ACTIVE_DLL_DIRS[v] = handles
    return handles


def log_runtime_diagnostic(backend: str, native_dll: Optional[Path | str] = None) -> None:
    """Print standard runtime isolation diagnostic block."""
    b = backend.lower()
    app_root = get_app_root()
    if b == "amd":
        runtime_dir = get_amd_runtime_dir() / "bin"
        dll = Path(native_dll) if native_dll else get_amd_native_dll()
    elif b == "intel":
        runtime_dir = get_intel_runtime_dir() / "bin"
        dll = Path(native_dll) if native_dll else get_intel_native_dll()
    elif b == "nvidia":
        runtime_dir = get_nvidia_runtime_dir() / "bin"
        dll = Path(native_dll) if native_dll else get_nvidia_native_dll()
    else:
        runtime_dir = get_common_runtime_dir()
        dll = Path(native_dll) if native_dll else Path("")

    sha = compute_file_sha256(dll) if dll and dll.exists() else "not_found"

    print("[RUNTIME]", flush=True)
    print(f"backend={b}", flush=True)
    print(f"app_root={app_root}", flush=True)
    print(f"vendor_runtime={runtime_dir}", flush=True)
    print(f"native_dll={dll}", flush=True)
    print(f"sha256={sha}", flush=True)
