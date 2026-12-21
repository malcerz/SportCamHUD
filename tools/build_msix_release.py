"""Build a Windows x64 MSIX package for SportCamHUD from a verified git commit (P10.58A).

Reuses ``tools/build_portable_release.py`` to stage the clean application code,
bundled CPython runtime, and pinned native/FFmpeg binaries from git + verified
runtime manifests (no SFX installer, no console window, no private user data).

Usage (local developer test build with temporary dev identity & self-signed cert):
    py -3.14 -B tools/build_msix_release.py --commit HEAD --self-signed-dev

Usage (Partner Center production build with real Partner Center identity):
    py -3.14 -B tools/build_msix_release.py --commit HEAD ^
        --identity-name <PartnerCenterIdentityName> ^
        --publisher "<PartnerCenterPublisherCN>" ^
        --publisher-display-name "<PartnerCenterPublisherDisplayName>" ^
        --version 1.17.5.0
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_portable_release as portable  # noqa: E402
from runtime_dist_check import verify_licenses  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
MSIX_LAUNCHER_C = REPO / "tools" / "msix_launcher" / "SportCamHUDMsixLauncher.c"
MSIX_LAUNCHER_CS = REPO / "tools" / "msix_launcher" / "SportCamHUDMsixLauncher.cs"
MANIFEST_WIN32 = REPO / "tools" / "sfx_launcher" / "SportCamHUD.exe.manifest"
APP_ICON = REPO / "assets" / "SportCam.ico"
APPX_TEMPLATE = REPO / "packaging" / "microsoft_store" / "AppxManifest.template.xml"
STORE_ASSETS_DIR = REPO / "packaging" / "microsoft_store" / "Assets"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
GENERIC_DLL_REL = "runtime/generic/bin/sc_h_d3d11_generic.dll"
GENERIC_DLL_EXPECTED_SHA256 = "8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053"

# PySide6 modules and plugin directories actually used at runtime (including transitive deps of QtWebEngineWidgets).
MSIX_KEEP_PYSIDE_PYDS = {
    "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "QtNetwork.pyd", "QtSvg.pyd",
    "QtOpenGL.pyd", "QtOpenGLWidgets.pyd", "QtMultimedia.pyd", "QtMultimediaWidgets.pyd",
    "QtWebEngineCore.pyd", "QtWebEngineWidgets.pyd", "QtWebChannel.pyd",
    "QtPrintSupport.pyd", "QtPositioning.pyd",
}
MSIX_KEEP_PYSIDE_PLUGIN_DIRS = {
    "platforms", "styles", "imageformats", "iconengines",
    "networkinformation", "tls", "multimedia", "generic",
}
MSIX_KEEP_PYSIDE_EXES = {"QtWebEngineProcess.exe"}
MSIX_KEEP_WEBENGINE_LOCALES = {"en-US.pak", "pl.pak"}
MSIX_PRUNE_TRANSLATION_PREFIXES = (
    "designer_", "linguist_", "assistant_", "qtdeclarative_",
    "qtconnectivity_", "qtlocation_", "qtserialport_", "qtwebsockets_",
)

DEFAULT_DEV_IDENTITY_NAME = "SportCamHUD.LocalDev"
DEFAULT_DEV_PUBLISHER = "CN=SportCamHUD-LocalDev-Test"
DEFAULT_DEV_PUBLISHER_DISPLAY = "SportCamHUD Local Dev (Not for Store)"

LICENSE_TREES = (
    ("LICENSE", "LICENSE"),
    ("THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt"),
    ("SOURCE_PROVENANCE_MANIFEST.json", "SOURCE_PROVENANCE_MANIFEST.json"),
    ("licenses", "licenses"),
    ("runtime/amd/licenses", "runtime/amd/licenses"),
    ("runtime/intel/licenses", "runtime/intel/licenses"),
    ("runtime/nvidia/licenses", "runtime/nvidia/licenses"),
    ("runtime/common/licenses", "runtime/common/licenses"),
    ("runtime/generic/redistribution", "runtime/generic/redistribution"),
    ("third_party/gpmf-parser/LICENSE-APACHE", "third_party/gpmf-parser/LICENSE-APACHE"),
    ("third_party/gpmf-parser/LICENSE-MIT", "third_party/gpmf-parser/LICENSE-MIT"),
    ("third_party/gpmf-parser/LICENSE.txt", "third_party/gpmf-parser/LICENSE.txt"),
    ("third_party/ffmpeg-headers/COPYING.LGPLv2.1", "third_party/ffmpeg-headers/COPYING.LGPLv2.1"),
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(8 << 20):
            h.update(chunk)
    return h.hexdigest()


def find_sdk_tool(exe_name: str) -> Path:
    kit_root = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
    if kit_root.is_dir():
        cands = sorted(kit_root.glob(f"10.*/x64/{exe_name}"))
        if cands:
            return cands[-1]
        cands_flat = sorted(kit_root.glob(f"x64/{exe_name}"))
        if cands_flat:
            return cands_flat[-1]
    which = shutil.which(exe_name)
    if which:
        return Path(which)
    raise RuntimeError(f"Windows SDK tool not found: {exe_name}")


def to_four_part_version(app_version: str) -> str:
    parts = [int(p) for p in re.findall(r"\d+", app_version)]
    while len(parts) < 4:
        parts.append(0)
    return ".".join(str(p) for p in parts[:4])


def copy_license_trees(target: Path) -> list[str]:
    copied: list[str] = []
    for src_rel, dst_rel in LICENSE_TREES:
        src = REPO / src_rel
        dst = target / dst_rel
        if src.is_dir():
            for item in sorted(src.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(src)
                    out = dst / rel
                    out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, out)
                    copied.append(out.relative_to(target).as_posix())
        elif src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(dst.relative_to(target).as_posix())
    return copied


def find_vcvars64() -> Path:
    vswhere = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")
    if vswhere.is_file():
        res = subprocess.run(
            [str(vswhere), "-latest", "-products", "*", "-property", "installationPath"],
            capture_output=True, text=True, timeout=30,
        )
        if res.returncode == 0 and res.stdout.strip():
            cand = Path(res.stdout.strip().splitlines()[0]) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
            if cand.is_file():
                return cand
    for cand in (
        Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvars64.bat"),
    ):
        if cand.is_file():
            return cand
    raise RuntimeError("MSVC vcvars64.bat not found (required for native MSIX launcher)")


def render_launcher_manifest(work_dir: Path, version_4part: str) -> Path:
    raw = MANIFEST_WIN32.read_text(encoding="utf-8")
    rendered = re.sub(
        r'(<assemblyIdentity\s+version=")([^"]+)(")',
        rf"\g<1>{version_4part}\g<3>",
        raw,
        count=1,
    )
    for required in (
        ">true/pm</dpiAware>",
        ">PerMonitorV2, PerMonitor</dpiAwareness>",
        'level="asInvoker"',
    ):
        if required not in rendered:
            raise RuntimeError(f"Rendered launcher manifest missing required entry: {required}")
    out = work_dir / "SportCamHUD.exe.manifest"
    out.write_text(rendered, encoding="utf-8", newline="\n")
    return out


def verify_launcher_pe_and_manifest(exe_path: Path, work_dir: Path) -> dict[str, Any]:
    import pefile
    pe = pefile.PE(str(exe_path), fast_load=False)
    subsystem = int(pe.OPTIONAL_HEADER.Subsystem)
    clr_dir = pe.OPTIONAL_HEADER.DATA_DIRECTORY[14]
    clr_rva, clr_size = int(clr_dir.VirtualAddress), int(clr_dir.Size)
    checksum = int(pe.OPTIONAL_HEADER.CheckSum)
    dll_chars = int(pe.OPTIONAL_HEADER.DllCharacteristics)
    pe.close()
    if subsystem != 2:
        raise RuntimeError(f"SportCamHUD.exe PE Subsystem={subsystem} != 2 (WINDOWS_GUI)")
    if clr_rva != 0 or clr_size != 0:
        raise RuntimeError(f"Expected native PE launcher (CLR dir=0), got ({clr_rva}, {clr_size})")
    if checksum == 0:
        raise RuntimeError("SportCamHUD.exe PE CheckSum is 0 (expected /RELEASE checksum)")

    mt = find_sdk_tool("mt.exe")
    extracted = work_dir / "extracted_launcher.manifest"
    r1 = subprocess.run([str(mt), f"-inputresource:{exe_path};#1", f"-out:{extracted}"], capture_output=True, text=True, timeout=60)
    if r1.returncode != 0 or not extracted.is_file():
        raise RuntimeError(f"mt.exe failed to extract manifest from {exe_path}:\n{r1.stdout}\n{r1.stderr}")
    r2 = subprocess.run([str(mt), "-manifest", str(extracted), "-validate_manifest"], capture_output=True, text=True, timeout=60)
    if r2.returncode != 0:
        raise RuntimeError(f"mt.exe manifest validation failed:\n{r2.stdout}\n{r2.stderr}")
    xml_text = extracted.read_text(encoding="utf-8", errors="replace")
    for token in ("true/pm", "PerMonitorV2", "PerMonitor", "asInvoker"):
        if token not in xml_text:
            raise RuntimeError(f"Extracted PE manifest missing '{token}'")
    return {
        "native_pe": True,
        "subsystem": subsystem,
        "checksum": hex(checksum),
        "dll_characteristics": hex(dll_chars),
        "manifest_validated": True,
        "manifest_size": extracted.stat().st_size,
    }


def compile_msix_launcher(target: Path, *, work_dir: Path | None = None, version_4part: str = "1.0.0.0") -> tuple[Path, dict[str, Any]]:
    if not MSIX_LAUNCHER_C.is_file():
        raise RuntimeError(f"Missing native MSIX launcher source: {MSIX_LAUNCHER_C}")
    vcvars = find_vcvars64()
    wdir = work_dir or (target.parent / "work")
    wdir.mkdir(parents=True, exist_ok=True)
    out_exe = target / "SportCamHUD.exe"

    vparts = [int(x) for x in version_4part.split(".")[:4]]
    while len(vparts) < 4:
        vparts.append(0)
    vcomma = ",".join(str(x) for x in vparts)

    manifest_path = render_launcher_manifest(wdir, version_4part)
    rc_path = wdir / "SportCamHUDMsixLauncher.rc"
    res_path = wdir / "SportCamHUDMsixLauncher.res"
    obj_path = wdir / "SportCamHUDMsixLauncher.obj"
    icon_escaped = str(APP_ICON).replace("\\", "\\\\")

    rc_content = (
        f'#include <winver.h>\n'
        f'1 ICON "{icon_escaped}"\n'
        f'VS_VERSION_INFO VERSIONINFO\n'
        f' FILEVERSION {vcomma}\n'
        f' PRODUCTVERSION {vcomma}\n'
        f' FILEFLAGSMASK 0x3fL\n'
        f' FILEFLAGS 0x0L\n'
        f' FILEOS VOS__WINDOWS32\n'
        f' FILETYPE VFT_APP\n'
        f' FILESUBTYPE 0x0L\n'
        f'BEGIN\n'
        f'    BLOCK "StringFileInfo"\n'
        f'    BEGIN\n'
        f'        BLOCK "040904b0"\n'
        f'        BEGIN\n'
        f'            VALUE "CompanyName", "SportCamHUD"\n'
        f'            VALUE "FileDescription", "SportCamHUD"\n'
        f'            VALUE "FileVersion", "{version_4part}"\n'
        f'            VALUE "InternalName", "SportCamHUD.exe"\n'
        f'            VALUE "OriginalFilename", "SportCamHUD.exe"\n'
        f'            VALUE "ProductName", "SportCamHUD"\n'
        f'            VALUE "ProductVersion", "{version_4part}"\n'
        f'        END\n'
        f'    END\n'
        f'    BLOCK "VarFileInfo"\n'
        f'    BEGIN\n'
        f'        VALUE "Translation", 0x409, 1200\n'
        f'    END\n'
        f'END\n'
    )
    rc_path.write_text(rc_content, encoding="utf-8", newline="\n")

    cmd_path = wdir / "build_launcher.cmd"
    cmd_content = (
        f'@echo off\r\n'
        f'call "{vcvars}" >nul || exit /b %errorlevel%\r\n'
        f'rc.exe /nologo /l 0x0409 /fo "{res_path}" "{rc_path}" || exit /b %errorlevel%\r\n'
        f'cl.exe /nologo /O2 /MT /W3 /DUNICODE /D_UNICODE /c "{MSIX_LAUNCHER_C}" /Fo"{obj_path}" || exit /b %errorlevel%\r\n'
        f'link.exe /nologo /SUBSYSTEM:WINDOWS /MACHINE:X64 /RELEASE '
        f'/DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT '
        f'/MANIFEST:EMBED /MANIFESTUAC:NO /MANIFESTINPUT:"{manifest_path}" '
        f'/OUT:"{out_exe}" "{obj_path}" "{res_path}" '
        f'kernel32.lib user32.lib shell32.lib || exit /b %errorlevel%\r\n'
    )
    cmd_path.write_text(cmd_content, encoding="utf-8")
    res = subprocess.run(["cmd.exe", "/d", "/c", str(cmd_path)], capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise RuntimeError(f"Native MSIX launcher build failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")
    check = verify_launcher_pe_and_manifest(out_exe, wdir)
    return out_exe, check


def copy_store_assets(target: Path) -> list[str]:
    if not STORE_ASSETS_DIR.is_dir():
        raise RuntimeError(f"Missing Store assets directory: {STORE_ASSETS_DIR}")
    dst_dir = target / "Assets"
    dst_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for p in sorted(STORE_ASSETS_DIR.glob("*.png")):
        if p.name == "StoreListing_300x300.png":
            continue
        shutil.copy2(p, dst_dir / p.name)
        copied.append(f"Assets/{p.name}")
    for required in ("StoreLogo.png", "Square44x44Logo.png", "Square150x150Logo.png", "Wide310x150Logo.png", "LargeTile.png"):
        if not (dst_dir / required).is_file():
            raise RuntimeError(f"Missing required MSIX asset: Assets/{required}")
    return copied


def render_appx_manifest(
    target: Path,
    *,
    identity_name: str,
    publisher: str,
    publisher_display_name: str,
    version_4part: str,
) -> Path:
    raw = APPX_TEMPLATE.read_text(encoding="utf-8")
    rendered = (
        raw.replace("{{IDENTITY_NAME}}", html.escape(identity_name, quote=True))
        .replace("{{PUBLISHER}}", html.escape(publisher, quote=True))
        .replace("{{PUBLISHER_DISPLAY_NAME}}", html.escape(publisher_display_name, quote=False))
        .replace("{{VERSION}}", html.escape(version_4part, quote=True))
    )
    if "{{" in rendered or "}}" in rendered:
        raise RuntimeError("Unresolved placeholder in AppxManifest.xml")
    out = target / "AppxManifest.xml"
    out.write_text(rendered, encoding="utf-8", newline="\n")
    return out


def generate_pri(target: Path, work_dir: Path) -> Path | None:
    try:
        makepri = find_sdk_tool("makepri.exe")
    except RuntimeError:
        return None
    priconfig = work_dir / "priconfig.xml"
    pri_out = target / "resources.pri"
    cmd_cfg = [str(makepri), "createconfig", "/cf", str(priconfig), "/dq", "en-US_pl-PL", "/o"]
    r1 = subprocess.run(cmd_cfg, capture_output=True, text=True, timeout=60)
    if r1.returncode != 0:
        raise RuntimeError(f"makepri createconfig failed ({r1.returncode}): {r1.stdout}\n{r1.stderr}")
    cmd_new = [
        str(makepri),
        "new",
        "/pr",
        str(target),
        "/cf",
        str(priconfig),
        "/mn",
        str(target / "AppxManifest.xml"),
        "/of",
        str(pri_out),
        "/o",
    ]
    r2 = subprocess.run(cmd_new, capture_output=True, text=True, timeout=120)
    if r2.returncode != 0:
        raise RuntimeError(f"makepri new failed ({r2.returncode}): {r2.stdout}\n{r2.stderr}")
    return pri_out


def prune_msix_stage(stage: Path) -> dict[str, Any]:
    """Remove verified unused dev tools, debug resources, and unreferenced Qt modules from MSIX stage only.

    Leaves ``tools/build_portable_release.py`` and all public EXE / portable builds untouched.
    Never removes license files, ``dist-info``, or Corresponding Source documentation.
    """
    import pefile

    removed_entries: list[dict[str, Any]] = []
    by_category: dict[str, dict[str, int]] = {}

    def _drop_path(path: Path, category: str, reason: str) -> None:
        if not path.exists():
            return
        files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())
        for f in files:
            sz = f.stat().st_size
            rel = f.relative_to(stage).as_posix()
            removed_entries.append({"path": rel, "size": sz, "category": category, "reason": reason})
            stat = by_category.setdefault(category, {"files": 0, "bytes": 0})
            stat["files"] += 1
            stat["bytes"] += sz
        if path.is_file():
            path.unlink()
        else:
            shutil.rmtree(path)

    py_root = stage / "python"
    site = py_root / "Lib" / "site-packages"
    pyside = site / "PySide6"
    shiboken = site / "shiboken6"

    # 1. Unused Python CLI scripts and venv templates
    _drop_path(py_root / "Scripts", "python_scripts", "Unused CLI wrappers (pyside6-*, f2py, numpy-config, etc.)")
    _drop_path(py_root / "Lib" / "venv", "python_venv", "Unused venv templates, launchers, Activate.ps1")

    # 2. Unused Tcl/Tk runtime (tkinter is already excluded)
    for name in ("_tkinter.pyd", "tcl90.dll", "tcl9tk90.dll"):
        _drop_path(py_root / "DLLs" / name, "tcltk", "tkinter is excluded and unused by SportCamHUD")

    # 3. Unused numpy/f2py codegen
    _drop_path(site / "numpy" / "f2py", "numpy_f2py", "Unused Fortran-to-Python code generator")

    # 4. PySide6 dev tools, headers, metatypes, typesystems, glue, docs, CMake/lib/pyi
    for sub, reason in (
        ("scripts", "PySide6 deploy/project/build helper scripts"),
        ("metatypes", "Qt build-time metatype JSON files"),
        ("include", "Qt/PySide6 C++ headers"),
        ("typesystems", "shiboken6 build-time typesystems"),
        ("glue", "shiboken6 build-time glue code"),
        ("doc", "PySide6 developer documentation"),
        ("lib", "PySide6 static/import libraries"),
    ):
        _drop_path(pyside / sub, "pyside_dev", reason)

    if pyside.is_dir():
        for exe in sorted(pyside.glob("*.exe")):
            if exe.name not in MSIX_KEEP_PYSIDE_EXES:
                _drop_path(exe, "pyside_dev_exes", "Unused Qt developer executable")
        for pat in ("*.pyi", "*.lib"):
            for f in sorted(pyside.glob(pat)):
                _drop_path(f, "pyside_dev", f"Unused {pat} developer file")

    # 5. shiboken6 build-time/dev files (keep runtime DLLs/PYDs/PY)
    if shiboken.is_dir():
        for sub in ("include", "doc", "lib"):
            _drop_path(shiboken / sub, "shiboken_dev", "Unused shiboken6 developer files")
        for f in sorted(shiboken.rglob("*")):
            if f.is_file() and (f.suffix.lower() in (".cmake", ".pyi", ".lib")):
                _drop_path(f, "shiboken_dev", "Unused shiboken6 CMake/typing/import lib")

    # 6. QtWebEngine debug resources (only needed for Debug Qt builds)
    res_dir = pyside / "resources"
    if res_dir.is_dir():
        for f in sorted(res_dir.iterdir()):
            if f.is_file() and (".debug." in f.name.lower()):
                _drop_path(f, "webengine_debug", "Debug-only QtWebEngine resource package")

    # 7. Unused QML directory (app uses QWidgets + QWebEngineWidgets, not QML)
    _drop_path(pyside / "qml", "qt_qml", "Unused QML runtime modules (QWebEngineWidgets uses QWidgets)")

    # 8. Unused PySide6 plugin subdirs and qpdf imageformat plugin
    plugins_dir = pyside / "plugins"
    if plugins_dir.is_dir():
        for sub in sorted(plugins_dir.iterdir()):
            if sub.is_dir() and sub.name not in MSIX_KEEP_PYSIDE_PLUGIN_DIRS:
                _drop_path(sub, "qt_plugins_unused", f"Unused Qt plugin group: {sub.name}")
        _drop_path(plugins_dir / "imageformats" / "qpdf.dll", "qt_plugins_unused", "Unused QtPdf image format plugin")

    # 9. Unused PySide6 .pyd bindings
    if pyside.is_dir():
        for pyd in sorted(pyside.glob("*.pyd")):
            if pyd.name not in MSIX_KEEP_PYSIDE_PYDS:
                _drop_path(pyd, "qt_pyds_unused", f"Unused PySide6 binding: {pyd.name}")

    # 10. Unused PySide6 root DLLs via exact transitive PE import closure
    if pyside.is_dir():
        dll_map = {p.name.lower(): p for p in pyside.glob("*.dll")}
        roots: list[Path] = [pyside / name for name in MSIX_KEEP_PYSIDE_PYDS if (pyside / name).is_file()]
        for exe_name in MSIX_KEEP_PYSIDE_EXES:
            ep = pyside / exe_name
            if ep.is_file():
                roots.append(ep)
        if plugins_dir.is_dir():
            for p in plugins_dir.rglob("*.dll"):
                if p.is_file():
                    roots.append(p)

        def _pe_imports(path: Path) -> list[str]:
            try:
                pe = pefile.PE(str(path), fast_load=True)
                pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
                res = [e.dll.decode("ascii", "ignore").lower() for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])]
                pe.close()
                return res
            except Exception:
                return []

        seen_dlls: set[Path] = set()
        queue = list(roots)
        visited: set[Path] = set()
        while queue:
            cur = queue.pop()
            if cur in visited:
                continue
            visited.add(cur)
            for imp in _pe_imports(cur):
                target_dll = dll_map.get(imp)
                if target_dll is not None and target_dll not in seen_dlls:
                    seen_dlls.add(target_dll)
                    queue.append(target_dll)

        for dll_path in sorted(dll_map.values()):
            if dll_path not in seen_dlls:
                _drop_path(dll_path, "qt_dlls_unused", f"Not in transitive PE import closure: {dll_path.name}")

    # 11. Dev-tool translations and non-en/pl QtWebEngine locales
    trans_dir = pyside / "translations"
    if trans_dir.is_dir():
        for f in sorted(trans_dir.glob("*.qm")):
            if f.name.startswith(MSIX_PRUNE_TRANSLATION_PREFIXES):
                _drop_path(f, "qt_translations_unused", f"Unused Qt tool/module translation: {f.name}")
        locales_dir = trans_dir / "qtwebengine_locales"
        if locales_dir.is_dir():
            for f in sorted(locales_dir.glob("*.pak")):
                if f.name not in MSIX_KEEP_WEBENGINE_LOCALES:
                    _drop_path(f, "qtwebengine_locales_unused", f"Non-en/pl WebEngine locale: {f.name}")

    # 12. Clean up empty dirs left under python/
    if py_root.is_dir():
        for d in sorted((p for p in py_root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                if not any(d.iterdir()):
                    d.rmdir()
            except OSError:
                pass

    total_files = len(removed_entries)
    total_bytes = sum(e["size"] for e in removed_entries)
    return {
        "files_removed": total_files,
        "bytes_removed": total_bytes,
        "mib_removed": round(total_bytes / (1024 * 1024), 2),
        "by_category": {
            k: {"files": v["files"], "bytes": v["bytes"], "mib": round(v["bytes"] / (1024 * 1024), 2)}
            for k, v in sorted(by_category.items(), key=lambda kv: -kv[1]["bytes"])
        },
        "removed_entries": removed_entries,
    }


def verify_msix_stage_clean(target: Path) -> None:
    pycache = [p.relative_to(target).as_posix() for p in target.rglob("*") if "__pycache__" in p.parts or p.suffix == ".pyc"]
    if pycache:
        raise RuntimeError(f"Disallowed __pycache__/.pyc in MSIX stage: {pycache[:10]}")
    for forbidden in ("Start_SportCamHUD.cmd",):
        fp = target / forbidden
        if fp.exists():
            fp.unlink()
    generic_dll = target / GENERIC_DLL_REL
    if generic_dll.is_file():
        actual_sha = sha256_file(generic_dll)
        if actual_sha != GENERIC_DLL_EXPECTED_SHA256:
            raise RuntimeError(f"Generic DLL SHA-256 mismatch: {actual_sha} != {GENERIC_DLL_EXPECTED_SHA256}")
    try:
        import pefile
        pe = pefile.PE(str(target / "SportCamHUD.exe"), fast_load=True)
        subsystem = pe.OPTIONAL_HEADER.Subsystem
        pe.close()
        if subsystem != 2:
            raise RuntimeError(f"SportCamHUD.exe PE Subsystem={subsystem} != 2 (WINDOWS_GUI)")
    except ImportError:
        pass


def create_dev_cert_pfx(publisher: str, out_pfx: Path, password: str) -> str:
    """Create a temporary self-signed code-signing cert in CurrentUser\\My and export to PFX outside repo."""
    out_pfx.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        f"$cert = New-SelfSignedCertificate -Type Custom -Subject '{publisher}' "
        f"-KeyUsage DigitalSignature -FriendlyName 'SportCamHUD Local Dev Test' "
        f"-CertStoreLocation 'Cert:\\CurrentUser\\My' "
        f"-TextExtension @('2.5.29.37={{text}}1.3.6.1.5.5.7.3.3', '2.5.29.19={{text}}'); "
        f"$pwd = ConvertTo-SecureString -String '{password}' -Force -AsPlainText; "
        f"Export-PfxCertificate -Cert $cert -FilePath '{out_pfx}' -Password $pwd | Out-Null; "
        f"Write-Output $cert.Thumbprint"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to create local dev certificate:\n{res.stdout}\n{res.stderr}")
    return res.stdout.strip().splitlines()[-1].strip()


def sign_msix(msix_path: Path, *, pfx: Path | None = None, pfx_password: str = "", thumbprint: str = "") -> None:
    signtool = find_sdk_tool("signtool.exe")
    cmd = [str(signtool), "sign", "/fd", "SHA256"]
    if pfx is not None:
        cmd += ["/f", str(pfx)]
        if pfx_password:
            cmd += ["/p", pfx_password]
    elif thumbprint:
        cmd += ["/sha1", thumbprint]
    else:
        raise ValueError("Either pfx or thumbprint is required for signing")
    cmd.append(str(msix_path))
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        raise RuntimeError(f"signtool failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")


def build_msix(
    *,
    commit: str,
    out_dir: Path,
    identity_name: str,
    publisher: str,
    publisher_display_name: str,
    version_override: str | None = None,
    with_python: bool = True,
    use_makepri: bool = True,
    pfx: Path | None = None,
    pfx_password: str = "",
    cert_thumbprint: str = "",
    self_signed_dev: bool = False,
    dev_pfx_out: Path | None = None,
) -> dict[str, Any]:
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RuntimeError(f"SAFETY STOP: out_dir {out_dir} exists and is not empty")
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / "stage"
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)

    stage_info = portable.build(commit, stage, with_python=with_python)
    app_version = stage_info["app_version"]
    version_4part = version_override or to_four_part_version(app_version)

    pruning_info = prune_msix_stage(stage) if with_python else {"files_removed": 0, "bytes_removed": 0, "mib_removed": 0.0, "by_category": {}, "removed_entries": []}
    if with_python:
        if not (stage / "python/Lib/site-packages/PySide6/translations/qtbase_pl.qm").is_file():
            raise RuntimeError("Bundled PySide6 lost qtbase_pl.qm after MSIX pruning")
        post_prune_scan = portable.verify_bundled_imports(stage)
    else:
        post_prune_scan = None

    licenses_copied = copy_license_trees(stage)
    launcher_exe, launcher_check = compile_msix_launcher(stage, work_dir=work, version_4part=version_4part)
    assets_copied = copy_store_assets(stage)
    render_appx_manifest(
        stage,
        identity_name=identity_name,
        publisher=publisher,
        publisher_display_name=publisher_display_name,
        version_4part=version_4part,
    )
    verify_msix_stage_clean(stage)
    lic_problems = verify_licenses(stage, require_python_license=with_python)
    if lic_problems:
        raise RuntimeError("MSIX license compliance gate failed:\n" + "\n".join(lic_problems))

    pri_path = generate_pri(stage, work) if use_makepri else None

    # Inventory the finished stage, including the GUI launcher and PRI.
    inventory = stage / "portable_manifest.json"
    manifest = json.loads(inventory.read_text(encoding="utf-8"))
    files = [
        {"path": f.relative_to(stage).as_posix(), "size": f.stat().st_size,
         "sha256": sha256_file(f)}
        for f in sorted(stage.rglob("*")) if f.is_file() and f != inventory
    ]
    manifest.update(files=files, file_count=len(files) + 1,
                    total_bytes=sum(f["size"] for f in files))
    manifest["key_sha256"].pop("Start_SportCamHUD.cmd", None)
    manifest["msix_pruning"] = {
        "files_removed": pruning_info["files_removed"],
        "bytes_removed": pruning_info["bytes_removed"],
        "mib_removed": pruning_info["mib_removed"],
        "by_category": pruning_info["by_category"],
    }
    inventory.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    (out_dir / "msix_excluded_files.json").write_text(
        json.dumps(pruning_info, indent=2), encoding="utf-8"
    )

    msix_name = f"SportCamHUD-{version_4part}-x64.msix"
    msix_path = out_dir / msix_name
    makeappx = find_sdk_tool("makeappx.exe")
    res = subprocess.run(
        [str(makeappx), "pack", "/d", str(stage), "/p", str(msix_path), "/o"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if res.returncode != 0:
        raise RuntimeError(f"makeappx pack failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")

    signed_with: str | None = None
    dev_thumbprint: str | None = None
    if self_signed_dev:
        pfx_path = dev_pfx_out or (work / "SportCamHUD_LocalDev_Temp.pfx")
        pw = "SportCamHUD-Dev-Temp"
        dev_thumbprint = create_dev_cert_pfx(publisher, pfx_path, pw)
        sign_msix(msix_path, pfx=pfx_path, pfx_password=pw)
        signed_with = f"self-signed-dev:{dev_thumbprint}"
    elif pfx is not None or cert_thumbprint:
        sign_msix(msix_path, pfx=pfx, pfx_password=pfx_password, thumbprint=cert_thumbprint)
        signed_with = f"thumbprint:{cert_thumbprint}" if cert_thumbprint else f"pfx:{pfx.name}"

    msix_sha = sha256_file(msix_path)
    msix_size = msix_path.stat().st_size
    (out_dir / f"{msix_name}.sha256").write_text(f"{msix_sha}  {msix_name}\n", encoding="utf-8", newline="\n")

    info = {
        "msix": msix_name,
        "msix_path": str(msix_path),
        "msix_size": msix_size,
        "msix_sha256": msix_sha,
        "app_version": app_version,
        "msix_version": version_4part,
        "source_commit": stage_info["commit"],
        "identity_name": identity_name,
        "publisher": publisher,
        "publisher_display_name": publisher_display_name,
        "launcher_exe": launcher_exe.name,
        "launcher_check": launcher_check,
        "generic_dll_sha256": sha256_file(stage / GENERIC_DLL_REL) if (stage / GENERIC_DLL_REL).is_file() else None,
        "pruning": {
            "files_removed": pruning_info["files_removed"],
            "bytes_removed": pruning_info["bytes_removed"],
            "mib_removed": pruning_info["mib_removed"],
            "by_category": pruning_info["by_category"],
            "post_prune_import_scan": post_prune_scan,
        },
        "stage_file_count": len(files) + 1,
        "stage_total_bytes": sum(f["size"] for f in files),
        "pri_generated": pri_path is not None and pri_path.is_file(),
        "assets_count": len(assets_copied),
        "licenses_copied_count": len(licenses_copied),
        "signed": signed_with,
        "dev_cert_thumbprint": dev_thumbprint,
        "built_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (out_dir / "msix_build_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")

    # Write SHA256SUMS.txt covering produced artifacts
    sum_lines = []
    for artifact in (msix_path, out_dir / "msix_build_info.json", out_dir / "msix_excluded_files.json"):
        if artifact.is_file():
            sum_lines.append(f"{sha256_file(artifact)}  {artifact.name}")
    (out_dir / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8", newline="\n")
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description="Build SportCamHUD Windows x64 MSIX package")
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--identity-name", default=DEFAULT_DEV_IDENTITY_NAME)
    ap.add_argument("--publisher", default=DEFAULT_DEV_PUBLISHER)
    ap.add_argument("--publisher-display-name", default=DEFAULT_DEV_PUBLISHER_DISPLAY)
    ap.add_argument("--version", default=None, help="4-part MSIX version (default: <APP_VERSION>.0)")
    ap.add_argument("--no-python", action="store_true")
    ap.add_argument("--no-pri", action="store_true")
    ap.add_argument("--pfx", type=Path, default=None)
    ap.add_argument("--pfx-password", default="")
    ap.add_argument("--cert-thumbprint", default="")
    ap.add_argument("--self-signed-dev", action="store_true", help="Sign with temporary local self-signed dev cert")
    ap.add_argument("--dev-pfx-out", type=Path, default=None)
    args = ap.parse_args()

    out_dir = args.out_dir
    if out_dir is None:
        short = portable.git("rev-parse", "--short", args.commit).decode().strip()
        out_dir = REPO / "dist" / f"msix-{short}"

    info = build_msix(
        commit=args.commit,
        out_dir=out_dir.resolve(),
        identity_name=args.identity_name,
        publisher=args.publisher,
        publisher_display_name=args.publisher_display_name,
        version_override=args.version,
        with_python=not args.no_python,
        use_makepri=not args.no_pri,
        pfx=args.pfx,
        pfx_password=args.pfx_password,
        cert_thumbprint=args.cert_thumbprint,
        self_signed_dev=args.self_signed_dev,
        dev_pfx_out=args.dev_pfx_out,
    )
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
