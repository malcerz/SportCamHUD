"""SportCamHUD portable release packager (ETAP 5Y).

Builds a self-contained portable folder from:
  * application code and the distribution layout template exported from a
    git commit (default: HEAD) — uncommitted work-in-progress never leaks in;
  * an explicit allowlist of runtime binaries and untracked assets from the
    working tree, each verified (pinned SHA-256 where the release depends on
    an exact build);
  * optionally (default on) a bundled CPython runtime with exactly the
    dependency closure of the app's requirements, so the folder runs on a
    machine without Python.

The target must not exist (or be empty).  A manifest with commit, versions,
SHA-256 of the key binaries and the full file list is written to
``portable_manifest.json``; ``THIRD_PARTY_NOTICES.txt`` lists redistributed
components and their licences.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.metadata as md
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

from provision_runtime import NVIDIA_DLL, matches, provision_nvidia
from runtime_dist_check import verify_dist_assets, verify_licenses

REPO = Path(__file__).resolve().parents[1]

GENERIC_NATIVE_SHA256 = {
    "runtime/generic/bin/sc_h_d3d11_generic.dll": "8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053",  # P10.59L10b (box_lanczos); previous 1.19.0 8bb2a2a8 / telem_d3d11_generic.dll 12b048fe
    "runtime/generic/bin/sc_h_trackup_rotate.dll": "9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077",  # P10.59D1; previous telem_trackup_rotate.dll 8b2e9790 in runtime-p10-48
}

# Pinned production native builds (verified before copy).
EXPECTED_SHA256 = {
    # AMD Native D3D11/AMF, ABI 9, 89 exports, color features 0x7: P10.59D1a rebuild
    # (sc_h_amd_native/1.0.0+acd1ece8e94a.srcaff86146b762, MSVC 19.44 Release): Overlapped LIVE MUX I/O,
    # 15s bounded GPU waits, STOP event handling, EXACT_COMPUTE SDR + HLG preserve preserved;
    # previous telem_amd_native.dll b3004eec in release amd-native-c4abd57f76a3.
    "runtime/amd/bin/sc_h_amd_native.dll": "976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56",
    # Intel Native D3D11/oneVPL, P10.59E1a: SC_H migration + native SC_H_*>TELEM_* env, ABI preserved;
    # previous telem_intel_native.dll 7cc71ac2 (P10.58G) superseded.
    "runtime/intel/bin/sc_h_intel_native.dll": "7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa",
    # In-house GPL libmpv-2.dll (P10.59L4: mpv v0.41.0-920-gdd5d17d32 + static FFmpeg n9.0.1);
    # replaces unverified shinchiro/mpv-winbuild-cmake build 7079ebfb.
    "libmpv-2.dll": "1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2",
}
FORBIDDEN_SHA256 = {
    "7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1",  # Superseded shinchiro libmpv-2.dll without Corresponding Source
    "12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495",  # Superseded P10.53E telem_d3d11_generic.dll before SC_H migration
    "7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9",  # Superseded P10.58G telem_intel_native.dll before SC_H migration
    "b3004eec457a08643b5b41d8e630bbce1429e2f52bdc215b74e3282fd38f6272",  # Superseded P10.58D telem_amd_native.dll without bounded LIVE MUX I/O / GPU waits
    "b158f173a09a50ad5e3dcf3240ce2e4fe8bb5daaa529300232b8bf074aa6ce49",  # Intel DLL with hardcoded 4K output (1080p selection encoded 3840x2160)
    "18a0503f4eec574b9a967fb0d1d5ddea6061b6fd3fbccf6c26f8bafd2c4827bb",  # AMD DLL with QP removed (2026-10-19)
    "41658018ae4979071837dfef4e412c40a855771266380cf84595a66bf89c0cca",  # old Intel non-quantizer DLL
    "380f86b044ab61eefb60c0e1d6fd386dcfe0e95d9c12dac756a93bf8e71ea50b",  # AMD DLL before QP feedback
    "6c43f398fbb1421c6dbb21928309f996e9967afea8040c2d42af6c72ba7f29ca",  # AMD DLL before map style
    "5ad042bb8f61db32af52df2a3ea1fdd77c40b253866ce28724c6fe01e4a3c0df",  # AMD DLL before HDR (ETAP 5Y)
    "2ceb50cc4d85343237f9aaf6634c7a2d93bb8de1375388166533d71227e0761e",  # AMD DLL 5Z.2, untone-mapped HDR preview
    "e359d7784d2ff3d2b1aefb6cf56dc1ba3c38a67260fd8d87e27851ef0d55ee89",  # AMD DLL 5Z.4 before native GPU pitch
}

# Code/templates taken from the git commit.
COMMIT_PATHS = [
    "SportCamHUD.py", "TeleMGP.py", "telemetry_fit.py", "telemetry_gpx.py",
    "pyproject.toml", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.txt",
    "SOURCE_PROVENANCE_MANIFEST.json", "docs/CORRESPONDING_SOURCE.md",
    "licenses", "Start_SportCamHUD.cmd", "def_layout.json",
    "presets", "src", "wzor/rower_ico.png",
    "third_party/gpmf-parser/LICENSE-APACHE",
    "third_party/gpmf-parser/LICENSE-MIT",
    "third_party/gpmf-parser/LICENSE.txt",
    "third_party/gpmf-parser/README.md",
    "third_party/ffmpeg-headers/COPYING.LGPLv2.1",
]
COMMIT_EXCLUDE_DIRS = {"__pycache__", "sportcamhud.egg-info", "bikeridehud.egg-info"}

# Untracked runtime files from the working tree: (source, destination).
WORKTREE_FILES = [
    ("libmpv-2.dll", "libmpv-2.dll"),
    ("runtime/common/ffmpeg/ffmpeg.exe", "runtime/common/ffmpeg/ffmpeg.exe"),
    ("runtime/common/ffmpeg/ffprobe.exe", "runtime/common/ffmpeg/ffprobe.exe"),
    ("runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd", "runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd"),
    ("runtime/amd/bin/sc_h_amd_native.dll", "runtime/amd/bin/sc_h_amd_native.dll"),
    ("runtime/intel/bin/sc_h_intel_native.dll", "runtime/intel/bin/sc_h_intel_native.dll"),
    # FFmpeg 9.0.1 imported by sc_h_intel_native.dll (avformat/avcodec/avutil, avcodec -> swresample) plus swscale;
    # in the working tree they are the identical files in runtime/generic/bin (manifest "provided_by").
    # avdevice/avfilter are not imported by the Intel chain and are not shipped.
    *[(f"runtime/intel/bin/{n}", f"runtime/intel/bin/{n}") for n in (
        "avcodec-63.dll", "avformat-63.dll", "avutil-61.dll", "swresample-7.dll", "swscale-10.dll")],
    *[(f"runtime/telemetry_parser/{n}", f"runtime/common/telemetry/telemetry_parser/{n}") for n in (
        "LICENSE-APACHE", "LICENSE-MIT", "README.md",
        "telemetry_parser/__init__.py", "telemetry_parser/telemetry_parser.cp314-win_amd64.pyd")],
]
# src/assets/icons/png/*.png are the 256x256 masters src/indicators/icons.py rasterises from the tracked SVGs
# on first use (an untracked cache that differs between installations). The release renders every master
# with the same function, so the package is complete and never writes into its own folder at run time.
_ICON_CHILD = r"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, sys.argv[1])
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from pathlib import Path
from src.indicators import icons
svg, png = Path(sys.argv[1], "src/assets/icons/svg"), Path(sys.argv[1], "src/assets/icons/png")
png.mkdir(parents=True, exist_ok=True)
n = 0
for s in sorted(svg.glob("*.svg")):
    img = icons._rasterize_svg_master(s, 256)
    if img is None:
        raise SystemExit(f"cannot rasterise {s.name}")
    img.save(png / (s.stem + ".png"), "PNG")
    n += 1
print(n)
"""


def render_icon_masters(target: Path) -> dict[str, Any]:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", _ICON_CHILD, str(target)], capture_output=True, text=True,
                       cwd=str(target), timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"icon master rendering failed: {(r.stderr or r.stdout)[-800:]}")
    png_dir = target / "src/assets/icons/png"
    svgs = sorted(p.stem for p in (target / "src/assets/icons/svg").glob("*.svg"))
    if sorted(p.stem for p in png_dir.glob("*.png")) != svgs:
        raise RuntimeError("icon masters do not match the SVG set")
    # cross-check against masters already cached in this checkout (same rasteriser => identical bytes)
    mismatched = [p.name for p in (REPO / "src/assets/icons/png").glob("*.png")
                  if (png_dir / p.name).is_file() and sha256(p) != sha256(png_dir / p.name)]
    return {"rendered": len(svgs), "differs_from_worktree_cache": mismatched}

# The AMD DLL is an MSVC build (MSVCP140/VCRUNTIME140/_1); ship them app-locally
# from the Visual Studio redistributable folder (redistributable per the VS
# licence) so the DLL loads without a separately installed VC++ redist.
VC_REDIST_DLLS = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
# MSVC dev builds of sc_h_gpmf_native.pyd import MSVCP140 too (WinLibs GCC 16.2.0 static builds import only UCRT + python314.dll);
# keeping VC_REDIST next to the extension ensures any local MSVC rebuild also resolves cleanly.
VC_REDIST_DIRS = ("runtime/amd/bin", "runtime/common/telemetry/gpmf")

APP_REQUIREMENTS = ["PySide6", "numpy", "Pillow", "opencv-python", "fitparse", "orjson",
                    "python-mpv", "pyopencl", "requests", "garminconnect",
                    # src/ffmpeg/generic_hud_workers.py, shared_memory.py, amd_native_exporter.py, application.py
                    "psutil",
                    # src/local_time.py: IANA zone rules (Windows has no system zoneinfo)
                    "tzdata"]
# Imports in src/ that are allowed to be unresolvable in the bundle: POSIX-only branches, the optional
# (disabled) YouTube upload client, both guarded in the code, and the test harnesses in tools/ that
# application.py imports only for --test-* command lines (tools/ is not shipped).
OPTIONAL_IMPORTS = {"fcntl", "google", "google_auth_oauthlib", "googleapiclient", "tools"}

_IMPORT_SCAN_CHILD = r"""
import ast, importlib.util, json, sys
from pathlib import Path
pkg = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(pkg))
for extra in ("runtime/common/telemetry/gpmf", "runtime/common/telemetry/telemetry_parser"):
    sys.path.insert(0, str(pkg / extra))
mods = {}
for f in [*pkg.joinpath("src").rglob("*.py"), *pkg.glob("*.py")]:
    for node in ast.walk(ast.parse(f.read_text(encoding="utf-8", errors="replace"))):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
            [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else [])
        for n in names:
            mods.setdefault(n.split(".")[0], f.relative_to(pkg).as_posix())
missing = {}
for m, where in sorted(mods.items()):
    try:
        ok = importlib.util.find_spec(m) is not None
    except Exception:
        ok = False
    if not ok:
        missing[m] = where
print(json.dumps({"modules": len(mods), "missing": missing}))
"""


def verify_bundled_imports(target: Path) -> dict[str, Any]:
    """Every module src/ imports must resolve with the bundled interpreter alone (-s -E -B, Windows PATH)."""
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
    env["PATH"] = f"{windir}\\System32;{windir}"
    r = subprocess.run([str(target / "python" / "python.exe"), "-s", "-E", "-B", "-c", _IMPORT_SCAN_CHILD,
                        str(target)], capture_output=True, text=True, cwd=str(target), env=env, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"bundled import scan failed: {(r.stderr or r.stdout)[-800:]}")
    scan = json.loads(r.stdout.strip().splitlines()[-1])
    required_missing = {m: w for m, w in scan["missing"].items() if m not in OPTIONAL_IMPORTS}
    if required_missing:
        raise RuntimeError(f"modules imported by the application are missing from the bundle: {required_missing}")
    return {"modules": scan["modules"], "optional_missing": sorted(scan["missing"])}
PY_EXCLUDE_DIRS = {"__pycache__", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip",
                   "tcl", "Doc", "include", "libs", "Scripts", "site-packages"}

DENYLIST_EXTENSIONS = {".pdb", ".obj", ".exp", ".lib", ".ilk", ".map", ".log", ".tmp", ".bak", ".7z", ".rar"}
DENYLIST_PATTERNS = (".bak_", ".pre_quant_candidate", ".golden-", ".fresh-backup", ".dll.", ".exe.", ".pyd.")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=REPO)


def export_commit(commit: str, target: Path, *, paths: list[str] | None = None) -> str:
    full = git("rev-parse", commit).decode().strip()
    if paths is None:
        paths = list(COMMIT_PATHS)
        if git("ls-tree", "--name-only", full, "--", "README_PL.md"):
            paths.append("README_PL.md")
    data = git("archive", "--format=tar", full, *paths)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar.getmembers():
            if not m.isfile():
                continue
            parts = Path(m.name).parts
            if any(p in COMMIT_EXCLUDE_DIRS for p in parts):
                continue
            if m.name.startswith("src/native/"):
                continue
            dst = target / m.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(tar.extractfile(m).read())
    gui = target / "src/gui/qt"
    if (gui / "i18n.py").is_file():
        for language in ("pl", "en"):
            catalog = gui / "translations" / f"{language}.json"
            if not json.loads(catalog.read_text(encoding="utf-8")):
                raise RuntimeError(f"Empty GUI translation catalog: {catalog.name}")
    return full


def _runtime_manifest() -> tuple[dict[str, str], dict[str, str]]:
    """runtime/runtime_manifest.json as {repo path: sha256} and {repo path: provided_by repo path}."""
    data = json.loads((REPO / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    pinned, provided = {}, {}
    for vendor in ("common", "amd", "intel", "nvidia", "generic"):
        for e in data.get(vendor, []):
            pinned["runtime/" + e["path"]] = e["sha256"]
            if e.get("provided_by"):
                provided["runtime/" + e["path"]] = "runtime/" + e["provided_by"]
    return pinned, provided


RUNTIME_MANIFEST_SHA256, RUNTIME_PROVIDED_BY = _runtime_manifest()


def copy_checked(src_rel: str, dst_rel: str, target: Path, *, pin: str | None = None) -> None:
    src = REPO / src_rel
    if not src.is_file() and src_rel in RUNTIME_PROVIDED_BY:
        src = REPO / RUNTIME_PROVIDED_BY[src_rel]
    if not src.is_file():
        raise RuntimeError(f"Missing required runtime file: {src}")
    digest = sha256(src)
    expected = EXPECTED_SHA256.get(src_rel)
    if expected and digest != expected:
        raise RuntimeError(f"SHA-256 mismatch for {src_rel}: {digest} (expected {expected})")
    pinned = pin or RUNTIME_MANIFEST_SHA256.get(src_rel)
    if pinned and digest != pinned:
        raise RuntimeError(f"SHA-256 mismatch for {src_rel}: {digest} (runtime_manifest.json {pinned})")
    if digest in FORBIDDEN_SHA256:
        raise RuntimeError(f"Refusing superseded binary {src_rel} ({digest})")
    dst = target / dst_rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _public_source(value: str) -> str:
    """Release URL or repository-relative path of a staged binary (never an absolute build-machine path)."""
    if "(= " in value:
        return value.split("(= ", 1)[1].rstrip(")")
    if value.startswith("https://"):
        return value
    try:
        return Path(value).resolve().relative_to(REPO).as_posix()
    except ValueError:
        return Path(value).name


def find_vc_redist() -> Path:
    override = os.environ.get("SPORTCAMHUD_VC_REDIST_DIR")      # a Microsoft.VC14x.CRT folder (x64)
    if override:
        path = Path(override)
        if not all((path / n).is_file() for n in VC_REDIST_DLLS):
            raise RuntimeError(f"SPORTCAMHUD_VC_REDIST_DIR lacks {VC_REDIST_DLLS}: {path}")
        return path
    roots = [Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
             Path(os.environ.get("ProgramFiles", r"C:\Program Files"))]
    cands = []
    for root in roots:
        cands += sorted(root.glob("Microsoft Visual Studio/*/*/VC/Redist/MSVC/*/x64/Microsoft.VC14*.CRT"))
    if not cands:
        raise RuntimeError("Visual C++ redistributable folder (Microsoft.VC14x.CRT) not found")
    return cands[-1]


def dist_closure(roots: list[str]) -> list[md.Distribution]:
    seen: dict[str, Any] = {}
    stack = list(roots)
    while stack:
        name = stack.pop()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            seen[key] = None
            continue
        seen[key] = dist
        for req in dist.requires or []:
            if "extra ==" in req:
                continue
            m = re.match(r"\s*([A-Za-z0-9_.\-]+)", req)
            if m:
                marker = req.split(";", 1)[1] if ";" in req else ""
                if any(s in marker for s in ('sys_platform != "win32"', 'platform_system == "Linux"',
                                             'platform_system == "Darwin"', 'python_version < "3.1')):
                    continue
                stack.append(m.group(1))
    missing = [k for k, v in seen.items() if v is None]
    for k in missing:
        if k in {re.sub(r"[-_.]+", "-", r).lower() for r in roots}:
            raise RuntimeError(f"Required package not installed: {k}")
    return [v for v in seen.values() if v is not None]


def bundle_python(target: Path) -> dict[str, Any]:
    base = Path(sys.base_prefix)
    py_dst = target / "python"
    for root, dirs, files in os.walk(base):
        rel = Path(root).relative_to(base)
        dirs[:] = [d for d in dirs if d not in PY_EXCLUDE_DIRS]
        for f in files:
            if f.endswith((".pyc", ".pdb")):
                continue
            src = Path(root) / f
            dst = py_dst / rel / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    site = py_dst / "Lib" / "site-packages"
    dists = dist_closure(APP_REQUIREMENTS)
    for dist in dists:
        for f in dist.files or []:
            src = Path(dist.locate_file(f))
            if not src.is_file() or "__pycache__" in f.parts or src.suffix == ".pyc":
                continue
            if {"tests", "test"}.intersection(f.parts[:-1]) or f.name.startswith("test_"):
                continue
            dst = site / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    return {
        "python_version": sys.version.split()[0],
        "python_source": base.name,                     # e.g. pythoncore-3.14-64 (no user path)
        "packages": {d.metadata["Name"]: d.version for d in sorted(dists, key=lambda d: d.metadata["Name"].lower())},
    }


LAUNCHER = r"""@echo off
setlocal
pushd "%~dp0"
rem Portable runtime first (isolated: -s no user site, -E no PYTHON* env), then system Python.
if exist "python\python.exe" (
    "python\python.exe" -s -E "SportCamHUD.py" %*
) else (
    python "SportCamHUD.py" %*
)
set "APP_EXIT_CODE=%ERRORLEVEL%"
if not "%APP_EXIT_CODE%"=="0" (
    echo SportCamHUD exited with code %APP_EXIT_CODE%.
    echo Startup output is shown above. Press any key to close this window.
    pause >nul
)
popd
exit /b %APP_EXIT_CODE%
"""

NOTICES = """SportCamHUD portable — third-party components

FFmpeg (runtime/common/ffmpeg/ffmpeg.exe, ffprobe.exe): SportCamHUD pinned GPL
  FFmpeg n9.0.1 static build (tools/build_generic_ffmpeg_nvenc13.py --variant cli,
  tools/ffmpeg_gpl_candidate_sources.lock.json), configured with --enable-gpl
  --enable-version3 --enable-static -> GPLv3. Redistribution is accompanied by
  the corresponding source (https://github.com/malcerz/SportCamHUD and
  https://github.com/malcerz/SportCamHUD/releases).
FFmpeg shared libraries for the Intel backend (runtime/intel/bin/av*.dll, sw*.dll):
  SportCamHUD pinned GPL FFmpeg n9.0.1 Modern shared build (tools/build_generic_ffmpeg_nvenc13.py
  --variant modern, tools/ffmpeg_gpl_candidate_sources.lock.json) -> GPLv3.
Generic D3D11 uses the same Modern build in runtime/generic/bin and the pinned Pascal
  FFmpeg shared build in runtime/generic/bin_pascal. Source, build configuration and exact
  binaries are identified in the accompanying FFmpeg runtime manifests and SOURCE_PROVENANCE_MANIFEST.json.
libmpv (libmpv-2.dll): SportCamHUD pinned GPL build of mpv v0.41.0-920-gdd5d17d32 with
  statically linked FFmpeg 9.0.1 (tools/build_libmpv_gpl.py, tools/libmpv_gpl_sources.lock.json)
  -> GPLv3+; Corresponding Source in libmpv-gpl-win64-corresponding-source.zip.
Python (python/): Python Software Foundation License.
PySide6 / Qt 6 (python/Lib/site-packages/PySide6, shiboken6): LGPLv3 (dynamically
  linked, unmodified); Qt sources at https://download.qt.io/.
numpy (BSD), Pillow (MIT-CMU), opencv-python (Apache 2.0, bundled FFmpeg LGPL),
  fitparse (MIT), orjson (Apache 2.0/MIT), python-mpv (GPLv2+/LGPLv2.1+), pyopencl (MIT),
  requests/urllib3/idna/certifi/charset-normalizer (Apache 2.0/MIT/BSD/MPL-2.0),
  garminconnect and dependencies: see each package's dist-info in python/Lib/site-packages.
telemetry_parser (runtime/common/telemetry/telemetry_parser): MIT OR Apache-2.0.
Microsoft Visual C++ runtime (msvcp140.dll, vcruntime140*.dll in runtime/amd/bin and
  runtime/common/telemetry/gpmf):
  Visual Studio redistributable files (Microsoft.VC14x.CRT).
Fonts: none are shipped. Missing glyphs fall back to Windows system fonts (Segoe UI / Arial).
"""


AMD_ABI = 9
AMD_REQUIRED_EXPORTS = (
    "sc_h_amd_get_abi_version", "sc_h_amd_create", "sc_h_amd_process_frame", "sc_h_amd_update_map_style",
    "sc_h_amd_get_encoder_qp_feedback_diag", "sc_h_amd_set_preview_tap", "sc_h_amd_poll_preview_tap",
    "sc_h_amd_get_color_features", "sc_h_amd_get_color_pipeline", "sc_h_amd_probe_hevc_main10",
)


def verify_amd_dll(path: Path) -> dict[str, Any]:
    """Load the staged AMD DLL (with its app-local MSVC runtime) and check ABI, exports and colour features."""
    import ctypes
    import os
    handle = os.add_dll_directory(str(path.parent))
    try:
        dll = ctypes.CDLL(str(path))
        dll.sc_h_amd_get_abi_version.restype = ctypes.c_uint
        dll.sc_h_amd_get_build_info.restype = ctypes.c_char_p
        missing = [n for n in AMD_REQUIRED_EXPORTS if not hasattr(dll, n)]
        abi = int(dll.sc_h_amd_get_abi_version())
        features = int(dll.sc_h_amd_get_color_features())
        build_info = dll.sc_h_amd_get_build_info().decode("utf-8", "replace")
    finally:
        handle.close()
    if abi != AMD_ABI or missing or features & 0x7 != 0x7:
        raise RuntimeError(f"AMD DLL check failed: abi={abi} missing={missing} color_features=0x{features:x}")
    return {"abi": abi, "color_features": features, "required_exports": list(AMD_REQUIRED_EXPORTS),
            "build_info": build_info}


def build(commit: str, target: Path, with_python: bool, *, internal_test_version: str | None = None) -> dict[str, Any]:
    if target.exists() and any(target.iterdir()):
        raise RuntimeError(f"SAFETY STOP: target {target} exists and is not empty")
    if internal_test_version is not None and not re.fullmatch(r"\d+(?:\.\d+)+", internal_test_version):
        raise RuntimeError(f"Invalid --internal-test-version: {internal_test_version!r}")
    target.mkdir(parents=True, exist_ok=True)

    full_commit = export_commit(commit, target)
    runtime_manifest = json.loads(git("show", f"{full_commit}:runtime/runtime_manifest.json"))
    nvidia = next((e for e in runtime_manifest.get("nvidia", [])
                   if e["path"] == NVIDIA_DLL and e.get("download_url")), None)
    nvidia_rel = f"runtime/{NVIDIA_DLL}"
    runtime_sources = {}
    if nvidia:
        if matches(REPO / nvidia_rel, nvidia):
            # verified local copy of the pinned release build: no GitHub access needed to package
            copy_checked(nvidia_rel, nvidia_rel, target, pin=nvidia["sha256"])
            runtime_sources[nvidia_rel] = f"{REPO / nvidia_rel} (= {nvidia['download_url']})"
        else:
            provision_nvidia(nvidia, target / nvidia_rel)
            runtime_sources[nvidia_rel] = nvidia["download_url"]
    for manifest_name, subdir in (
        ("ffmpeg_runtime_manifest.json", "bin"),
        ("ffmpeg_runtime_pascal_manifest.json", "bin_pascal"),
    ):
        rel = f"runtime/generic/{manifest_name}"
        if not git("ls-tree", "--name-only", full_commit, "--", rel):
            continue
        raw = git("show", f"{full_commit}:{rel}")
        manifest = json.loads(raw)
        for name, pin in manifest["files"].items():
            path = f"runtime/generic/{subdir}/{name}"
            copy_checked(path, path, target, pin=pin["sha256"])
            runtime_sources[path] = str(REPO / path)
        (target / rel).write_bytes(raw)
    if any(path.startswith("runtime/generic/") for path in runtime_sources):
        for path, digest in GENERIC_NATIVE_SHA256.items():
            copy_checked(path, path, target, pin=digest)
            runtime_sources[path] = str(REPO / path)
    for entry in runtime_manifest.get("nvidia", []):
        path = f"runtime/{entry['path']}"
        if path == nvidia_rel:
            continue
        if (REPO / path).exists():
            if not matches(REPO / path, entry):
                raise RuntimeError(f"NVIDIA runtime does not match the pin for {full_commit}: {path}")
            copy_checked(path, path, target, pin=entry["sha256"])
            runtime_sources[path] = str(REPO / path)
        elif entry.get("download_url"):
            provision_nvidia(entry, target / path)
            runtime_sources[path] = entry["download_url"]
    for src_rel, dst_rel in WORKTREE_FILES:
        copy_checked(src_rel, dst_rel, target)
    icon_masters = render_icon_masters(target)
    vc = find_vc_redist()
    for subdir in VC_REDIST_DIRS:
        for name in VC_REDIST_DLLS:
            shutil.copy2(vc / name, target / subdir / name)
    # Manifest the release was verified against, without the historical build-machine "origin" paths.
    shipped = json.loads(git("show", f"{full_commit}:runtime/runtime_manifest.json"))
    for vendor in ("common", "amd", "intel", "nvidia", "generic"):
        for e in shipped.get(vendor, []):
            e.pop("origin", None)
    (target / "runtime/runtime_manifest.json").write_text(json.dumps(shipped, indent=2) + "\n", encoding="utf-8")

    (target / "Start_SportCamHUD.cmd").write_text(LAUNCHER.replace("\n", "\r\n"), encoding="ascii")
    if not (target / "THIRD_PARTY_NOTICES.txt").is_file():
        (target / "THIRD_PARTY_NOTICES.txt").write_text(NOTICES, encoding="utf-8")
    version_py = target / "src/version.py"
    version_text = version_py.read_text(encoding="utf-8")
    repo_app_version = re.search(r"APP_VERSION\s*=\s*'([^']+)'", version_text).group(1)
    if internal_test_version is not None:
        patched_version, replaced = re.subn(
            r"(APP_VERSION\s*=\s*')([^']+)(')",
            rf"\g<1>{internal_test_version}\g<3>",
            version_text,
            count=1,
        )
        if replaced != 1:
            raise RuntimeError("Failed to patch staged src/version.py for --internal-test-version")
        version_py.write_text(patched_version, encoding="utf-8")
        app_version = internal_test_version
    else:
        app_version = repo_app_version
    (target / "build_meta.json").write_text(json.dumps({"commit": full_commit[:7]}), encoding="utf-8")
    amd_check = verify_amd_dll(target / "runtime/amd/bin/sc_h_amd_native.dll")
    ffmpeg_version = subprocess.run([str(target / "runtime/common/ffmpeg/ffmpeg.exe"), "-hide_banner", "-version"],
                                    capture_output=True, text=True).stdout.splitlines()[:1]

    py_info = bundle_python(target) if with_python else {"python_version": None, "packages": {}}
    if with_python:
        if (target / "src/gui/qt/i18n.py").is_file():
            qt_catalog = target / "python/Lib/site-packages/PySide6/translations/qtbase_pl.qm"
            if not qt_catalog.is_file():
                raise RuntimeError("Bundled PySide6 is missing its Polish Qt catalog")
        py_info["import_scan"] = verify_bundled_imports(target)

    violations = []
    for p in target.rglob("*"):
        if p.is_file():
            rel = p.relative_to(target).as_posix()
            if p.suffix.lower() in DENYLIST_EXTENSIONS and not rel.startswith("python/"):
                violations.append(rel)
            if any(s in p.name for s in DENYLIST_PATTERNS):
                violations.append(rel)
    if violations:
        raise RuntimeError("Denylist violations:\n" + "\n".join(violations))

    license_problems = verify_licenses(target, require_python_license=with_python) + verify_dist_assets(target)
    if license_problems:
        raise RuntimeError("License compliance gate failed:\n" + "\n".join(license_problems))

    key_files = [
        "runtime/amd/bin/sc_h_amd_native.dll", "runtime/intel/bin/sc_h_intel_native.dll",
        "runtime/common/ffmpeg/ffmpeg.exe", "runtime/common/ffmpeg/ffprobe.exe", "libmpv-2.dll",
        "runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd",
        "runtime/common/telemetry/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd",
        *[f"{d}/{n}" for d in VC_REDIST_DIRS for n in VC_REDIST_DLLS],
    ]
    key_files.extend(runtime_sources)
    files = []
    total = 0
    for p in sorted(target.rglob("*")):
        if p.is_file():
            size = p.stat().st_size
            total += size
            rel = p.relative_to(target).as_posix()
            entry = {"path": rel, "size": size}
            if not rel.startswith("python/"):
                entry["sha256"] = sha256(p)
            files.append(entry)
    manifest = {
        "schema": "sportcamhud_portable_manifest_v3",
        "source_commit": full_commit,
        "app_version": app_version,
        "python": py_info,
        "build_date_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "amd_native": amd_check,
        "ffmpeg_version": ffmpeg_version[0] if ffmpeg_version else None,
        # build-machine paths are reduced to repository-relative paths / release URLs (no user names in the package)
        "binary_sources": {**{dst: src for src, dst in WORKTREE_FILES},
                           **{k: _public_source(v) for k, v in runtime_sources.items()}},
        "key_sha256": {k: sha256(target / k) for k in key_files},
        "native_modules": ["runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd",
                           "runtime/common/telemetry/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd"],
        "vc_redist_source": f"{vc.parent.parent.name}/{vc.parent.name}/{vc.name}",
        "icon_masters": icon_masters,
        "file_count": len(files) + 1,
        "total_bytes": total,
        "files": files,
    }
    if internal_test_version is not None:
        manifest["internal_test_only"] = True
        manifest["public_release_allowed"] = False
        manifest["repo_app_version"] = repo_app_version
        manifest["internal_test_notice"] = (
            "INTERNAL TEST ONLY — DO NOT PUBLISH PUBLICLY "
            "(private owner test package; not for public distribution)"
        )
    (target / "portable_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"target": str(target), "commit": full_commit, "files": len(files) + 1,
            "total_mb": round(total / 1e6, 1), "app_version": app_version,
            "internal_test_only": internal_test_version is not None,
            "python": py_info.get("python_version")}


def main() -> None:
    ap = argparse.ArgumentParser(description="SportCamHUD portable release packager")
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--target", default=str(REPO / "dist" / "portable-stage"))
    ap.add_argument("--no-python", action="store_true", help="do not bundle the Python runtime")
    ap.add_argument(
        "--internal-test-version",
        default=None,
        help="INTERNAL TEST ONLY: override staged APP_VERSION without modifying repo src/version.py; marks package non-publishable",
    )
    args = ap.parse_args()
    print(json.dumps(
        build(args.commit, Path(args.target).resolve(), not args.no_python, internal_test_version=args.internal_test_version),
        indent=2,
    ))


if __name__ == "__main__":
    main()
