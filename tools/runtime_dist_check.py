"""Verify the runtime/ tree of an assembled portable distribution.

Checks, against runtime/runtime_manifest.json and
runtime/generic/ffmpeg_runtime_manifest.json:

  * every manifest file present in the distribution has the pinned SHA-256/size;
  * every required file is present (or, for an entry with ``provided_by``, the
    identical file is present at that path);
  * sc_h_intel_native.dll is the pinned build and each of its FFmpeg imports
    (recursively) resolves inside the vendor DLL directories the loader adds;
  * no superseded binary (build_portable_release.FORBIDDEN_SHA256);
  * no pre-SC_H library anywhere in the package, by name (``telem_*.dll`` /
    ``telem_gpmf_native.pyd``) or by content (any build pinned under an old
    name, provision_runtime.LEGACY_RUNTIME);
  * no dead backups such as ``*.dll.bak_*``, ``*.dll.prev`` or
    ``*.dll.before-preview-*`` anywhere in the distribution.

The PE import checks need ``pefile``; without it the check FAILS (release gate)
unless ``--allow-missing-pefile`` is given explicitly (development only).

Usage:
    python tools/runtime_dist_check.py DIST_DIR [--load-intel] [--json OUT] [--allow-missing-pefile]
--load-intel loads the staged Intel DLL in a child process with only the
loader's DLL directories and checks the exports used by the exporter.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

INTEL_DLL = "intel/bin/sc_h_intel_native.dll"
# Directories activate_vendor_dll_directory("intel") adds (src/runtime_paths.py).
INTEL_DLL_DIRS = ("intel/bin", "generic/bin", "common/ffmpeg")
INTEL_REQUIRED_EXPORTS = ("intel_native_pipeline_init_multi_ex", "intel_native_set_output_size")
# x.dll.<anything> except legitimate companions (import library, type library, manifest, config, MUI)
_BACKUP_RE = re.compile(r"\.(dll|exe|pyd)\.(?!(a|tlb|manifest|config|mui)$)", re.IGNORECASE)


def is_dead_backup(name: str) -> bool:
    """A copy of a binary kept next to it (``x.dll.bak_..``, ``x.dll.prev``, ``x.dll.before-..``)."""
    n = name.lower()
    return bool(_BACKUP_RE.search(n)) or ".bak_" in n or ".prev_" in n or n.endswith((".bak", ".prev"))


LEGACY_FORBIDDEN_FILENAMES = {
    "telem_amd_native.dll",
    "telem_intel_native.dll",
    "telem_nvenc_native.dll",
    "telem_nvenc_p400.dll",
    "telem_nvenc_p400_cull.dll",
    "telem_gpmf_native.pyd",
    "telem_trackup_rotate.dll",
    "telem_d3d11_generic.dll",
    "telem_d3d11_generic_nobind.dll",
}


def _legacy_sha256() -> set[str]:
    """Every historical build pinned under a pre-SC_H name (provision_runtime.LEGACY_RUNTIME)."""
    try:
        from provision_runtime import LEGACY_RUNTIME
    except Exception:                                  # pragma: no cover - provisioning not importable
        return set()
    return {digest for _, known in LEGACY_RUNTIME.values() for digest in known}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _imports(path: Path) -> list[str]:
    import pefile
    pe = pefile.PE(str(path), fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    return [e.dll.decode() for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])]


REQUIRED_LICENSE_FILES = (
    "LICENSE",
    "THIRD_PARTY_NOTICES.txt",
    "SOURCE_PROVENANCE_MANIFEST.json",
    "licenses/GPL-3.0.txt",
    "licenses/GPL-2.0.txt",
    "licenses/LGPL-3.0.txt",
    "licenses/LGPL-2.1.txt",
    "licenses/FFmpeg/LICENSE.md",
    "licenses/FFmpeg/CREDITS",
    "licenses/x264/COPYING",
    "licenses/x265/COPYING",
    "licenses/dav1d/COPYING",
    "licenses/zimg/COPYING",
    "licenses/OpenCL/LICENSE",
    "licenses/AMF/LICENSE.txt",
    "licenses/nv-codec-headers/LICENSE.txt",
    "licenses/libvpl/LICENSE",
    "licenses/zlib/LICENSE",
    "licenses/stb/LICENSE",
    "licenses/siphash24/LICENSE",
    "licenses/MSVC_REDIST.txt",
    "licenses/Qt_PySide6.txt",
    "runtime/common/telemetry/telemetry_parser/LICENSE-APACHE",
    "runtime/common/telemetry/telemetry_parser/LICENSE-MIT",
    "third_party/gpmf-parser/LICENSE-APACHE",
    "third_party/gpmf-parser/LICENSE-MIT",
    "third_party/gpmf-parser/LICENSE.txt",
    "third_party/ffmpeg-headers/COPYING.LGPLv2.1",
)


LEAN_ICON = "wzor/rower_ico.png"
LEAN_ICON_SHA256 = "106ef883ea32ca4f86fd92eccb07d0b12982e14feebf83aefa9672a666cec7b9"
EXCLUDED_ASSET_HASHES = {
    36540: "012017d083db2368ad66918749ca0dbfc34d70a53fdaf0a5605976ca8d913dbc",  # private font
    5009: "5df0fc1fd26bea117d03ea8835a64a8147ec91df81f0567772c3b4e9eb75d488",  # old Lean icon
}


def excluded_release_font(name: str) -> bool:
    path = Path(name)
    stem = re.sub(r"[ _-]", "", path.stem.lower())
    return path.suffix.lower() in {".ttf", ".otf", ".ttc"} and stem.startswith(
        ("digital7", "dseg", "arial")
    )


def verify_release_assets(sizes, read_bytes) -> list[str]:
    """Check unpacked and archived release files with the same asset rules."""
    problems = []
    if LEAN_ICON not in sizes or hashlib.sha256(read_bytes(LEAN_ICON)).hexdigest() != LEAN_ICON_SHA256:
        problems.append(f"missing or incorrect canonical asset: {LEAN_ICON}")
    for name, size in sizes.items():
        forbidden_hash = EXCLUDED_ASSET_HASHES.get(size)
        if excluded_release_font(name) or (
            forbidden_hash and hashlib.sha256(read_bytes(name)).hexdigest() == forbidden_hash
        ):
            problems.append(f"excluded asset in distribution: {name}")
    return problems


def verify_dist_assets(dist: Path) -> list[str]:
    sizes = {p.relative_to(dist).as_posix(): p.stat().st_size for p in dist.rglob("*") if p.is_file()}
    return verify_release_assets(sizes, lambda name: (dist / name).read_bytes())


def verify_licenses(dist: Path, *, require_python_license: bool | None = None) -> list[str]:
    """Verify that all required application and third-party license documents exist in ``dist``."""
    problems: list[str] = []
    for rel in REQUIRED_LICENSE_FILES:
        if not (dist / rel).is_file():
            problems.append(f"missing required license document: {rel}")

    lic = dist / "LICENSE"
    if lic.is_file():
        txt = lic.read_text(encoding="utf-8", errors="replace")
        if "GNU GENERAL PUBLIC LICENSE" not in txt or "Version 3, 29 June 2007" not in txt:
            problems.append("LICENSE does not contain GNU General Public License Version 3")

    notices = dist / "THIRD_PARTY_NOTICES.txt"
    if notices.is_file():
        ntxt = notices.read_text(encoding="utf-8", errors="replace")
        if "GPL-3.0-or-later" not in ntxt or "Corresponding Source" not in ntxt:
            problems.append("THIRD_PARTY_NOTICES.txt missing GPL-3.0-or-later or Corresponding Source offer")

    prov = dist / "SOURCE_PROVENANCE_MANIFEST.json"
    if prov.is_file():
        try:
            pdata = json.loads(prov.read_text(encoding="utf-8"))
            if pdata.get("project", {}).get("license") != "GPL-3.0-or-later":
                problems.append("SOURCE_PROVENANCE_MANIFEST.json project.license != GPL-3.0-or-later")
        except Exception as exc:
            problems.append(f"invalid SOURCE_PROVENANCE_MANIFEST.json: {exc}")

    has_python = (dist / "python").is_dir() if require_python_license is None else require_python_license
    if has_python and not (dist / "python" / "LICENSE.txt").is_file():
        problems.append("missing required license document: python/LICENSE.txt")
    return problems


def verify_dist(dist: Path, *, require_pe: bool = True, dev_tree: bool = False) -> dict:
    """Check an assembled distribution; with ``require_pe`` (release default) a missing pefile is a problem.

    The PE import checks are part of the release gate: they are never silently skipped. Only an explicit
    ``require_pe=False`` (``--allow-missing-pefile``, development use) downgrades them to a note.
    When ``dev_tree=True`` (``--dev-tree``), only the active ``runtime/`` tree and root runtime binaries
    are scanned so working-tree artifacts (``dist/``, ``.pytest_cache/``, ``Raporty/``, ``src/``,
    ``tests/``) do not trigger false positives; release gating on an assembled package keeps ``dev_tree=False``.
    """
    runtime = dist / "runtime"
    problems: list[str] = []
    notes: list[str] = []
    try:
        import pefile  # noqa: F401
    except ImportError:
        (problems if require_pe else notes).append(
            "pefile not installed: PE import checks (Intel FFmpeg imports, native import closure) cannot run "
            "(pip install pefile, or 'pip install -e .[dev]')")
    checked = 0
    manifest = json.loads((REPO / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    for vendor in ("common", "amd", "intel", "nvidia", "generic"):
        for e in manifest.get(vendor, []):
            p = runtime / e["path"]
            if not p.is_file() and e.get("provided_by"):
                p = runtime / e["provided_by"]
            if not p.is_file() and e["path"].startswith("telemetry_parser/"):
                # portable layout (build_portable_release.py, src/runtime_paths.get_telemetry_parser_dir)
                p = runtime / "common" / "telemetry" / e["path"]
            if not p.is_file():
                (problems if e.get("required", True) else notes).append(f"missing {e['path']}")
                continue
            checked += 1
            if sha256(p) != e["sha256"] or (e.get("size") and p.stat().st_size != e["size"]):
                # required entries are release pins (hard failure); optional ones are reported
                (problems if e.get("required", True) else notes).append(
                    f"SHA-256/size mismatch {p.relative_to(dist).as_posix()} (manifest {e['sha256'][:12]}"
                    f"{'' if e.get('required', True) else ', optional entry'})")
    generic_bin = runtime / "generic" / "bin"
    if generic_bin.is_dir():
        generic = json.loads((REPO / "runtime" / "generic" / "ffmpeg_runtime_manifest.json").read_text(encoding="utf-8"))
        for name, e in generic["files"].items():
            p = generic_bin / name
            if not p.is_file():
                problems.append(f"missing generic/bin/{name}")
                continue
            checked += 1
            if sha256(p) != e["sha256"] or p.stat().st_size != e["size"]:
                problems.append(f"SHA-256/size mismatch generic/bin/{name}")
    generic_pascal_bin = runtime / "generic" / "bin_pascal"
    pascal_manifest = REPO / "runtime" / "generic" / "ffmpeg_runtime_pascal_manifest.json"
    if generic_pascal_bin.is_dir() and pascal_manifest.is_file():
        generic_p = json.loads(pascal_manifest.read_text(encoding="utf-8"))
        for name, e in generic_p["files"].items():
            p = generic_pascal_bin / name
            if not p.is_file():
                problems.append(f"missing generic/bin_pascal/{name}")
                continue
            checked += 1
            if sha256(p) != e["sha256"] or p.stat().st_size != e["size"]:
                problems.append(f"SHA-256/size mismatch generic/bin_pascal/{name}")
    try:
        from provision_runtime import PINNED_EXTRA
    except Exception:                                  # pragma: no cover - provisioning not importable
        PINNED_EXTRA = []
    for e in PINNED_EXTRA:
        p = dist / e["path"]
        if not p.is_file():
            problems.append(f"missing {e['path']}")
            continue
        checked += 1
        if sha256(p) != e["sha256"] or (e.get("size") and p.stat().st_size != e["size"]):
            problems.append(f"SHA-256/size mismatch {e['path']} (manifest {e['sha256'][:12]})")

    intel = runtime / INTEL_DLL
    intel_info = {"present": intel.is_file()}
    if intel.is_file():
        intel_info["sha256"] = sha256(intel)
        resolved, missing, stack, seen = {}, [], [intel], set()
        try:
            while stack:
                for dep in _imports(stack.pop()):
                    if not dep.lower().startswith(("av", "sw", "post")) or dep.lower() in seen:
                        continue
                    seen.add(dep.lower())
                    hit = next((runtime / d / dep for d in INTEL_DLL_DIRS if (runtime / d / dep).is_file()), None)
                    if hit is None:
                        missing.append(dep)
                    else:
                        resolved[dep] = hit.relative_to(dist).as_posix()
                        stack.append(hit)
            intel_info.update(ffmpeg_imports=resolved)
            problems += [f"Intel Native import {d} not found in {INTEL_DLL_DIRS}" for d in missing]
        except ImportError:
            pass                                       # reported once above (problem or explicit note)
        except Exception as exc:
            problems.append(f"cannot read the imports of {INTEL_DLL}: {exc}")

    try:
        from build_portable_release import FORBIDDEN_SHA256
    except Exception:                                  # pragma: no cover - packager not importable
        FORBIDDEN_SHA256 = set()
    legacy_sha256 = _legacy_sha256()
    backups, forbidden, legacy_names, legacy_content = [], [], [], []
    dev_skipped = 0
    for p in sorted(dist.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(dist).as_posix()
        if dev_tree and not (rel.startswith("runtime/") or p.parent == dist):
            dev_skipped += 1
            continue
        if is_dead_backup(p.name):
            backups.append(rel)
        # anywhere in the package (not only runtime/): the old names must not ship at all
        if p.name.lower() in LEGACY_FORBIDDEN_FILENAMES:
            legacy_names.append(rel)
        if p.suffix.lower() in (".dll", ".exe", ".pyd") and not rel.startswith("python/"):
            digest = sha256(p)
            if digest in FORBIDDEN_SHA256:
                forbidden.append(rel)
            elif digest in legacy_sha256:
                legacy_content.append(rel)             # a pre-SC_H build shipped under another name
    if dev_tree:
        notes.append(f"dev-tree scope: checked runtime/ and root binaries; skipped {dev_skipped} non-runtime workspace files")
    elif (dist / ".git").exists():
        notes.append("target appears to be a git workspace; run on a clean staged dist for release gating or pass --dev-tree for workspace runtime check")
    problems += [f"dead backup in distribution: {b}" for b in backups]
    problems += [f"legacy renamed binary in distribution: {l}" for l in legacy_names]
    problems += [f"superseded binary in distribution: {f}" for f in forbidden]
    problems += [f"pre-SC_H legacy build in distribution: {f}" for f in legacy_content]
    closure = native_import_closure(dist, dev_tree=dev_tree)
    problems += closure["problems"]
    notes += closure["notes"]
    if not dev_tree:
        problems += verify_licenses(dist) + verify_dist_assets(dist)
    return {"dist": str(dist), "ok": not problems, "scope": "dev_tree" if dev_tree else "clean_dist",
            "manifest_files_checked": checked, "intel": intel_info,
            "native_imports_checked": closure["checked"], "problems": problems, "notes": notes}


# Not part of Windows: must be shipped app-locally even when this build machine has them in System32
# (VC++ redistributable, Python). Everything else must be a Windows/driver DLL (System32) or an API set.
APP_LOCAL_REQUIRED = {"msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "python3.dll", "python314.dll"}


def native_import_closure(dist: Path, *, dev_tree: bool = False) -> dict:
    """Every import of every shipped DLL/PYD (outside python/) resolves inside the distribution or Windows."""
    problems, notes, checked = [], [], 0
    try:
        import pefile  # noqa: F401
    except ImportError:                                # verify_dist reports the missing pefile once
        return {"problems": [], "notes": [], "checked": 0}
    system32 = Path(__import__("os").environ.get("SystemRoot", r"C:\Windows")) / "System32"
    runtime = dist / "runtime"
    common_dirs = [dist / "python", dist, runtime / "common" / "ffmpeg", runtime / "generic" / "bin"]
    for p in sorted(dist.rglob("*")):
        rel = p.relative_to(dist).as_posix()
        if dev_tree and not (rel.startswith("runtime/") or p.parent == dist):
            continue
        if not p.is_file() or p.suffix.lower() not in (".dll", ".pyd") or rel.startswith("python/"):
            continue
        dirs = [p.parent, *common_dirs]
        try:
            imports = _imports(p)
        except Exception as exc:
            notes.append(f"cannot read imports of {rel}: {exc}")
            continue
        checked += 1
        for dep in imports:
            d = dep.lower()
            if d.startswith(("api-ms-win-", "ext-ms-win-")):
                continue
            if any((x / dep).is_file() for x in dirs):
                continue
            if d not in APP_LOCAL_REQUIRED and (system32 / dep).is_file():
                continue
            problems.append(f"{rel} imports {dep}, which is neither shipped next to it/in the loader "
                            f"directories nor a Windows DLL")
    return {"problems": problems, "notes": notes, "checked": checked}


_LOAD_CHILD = r"""
import ctypes, json, os, sys
rt = sys.argv[1]
handles = [os.add_dll_directory(os.path.join(rt, d)) for d in sys.argv[3].split(";") if os.path.isdir(os.path.join(rt, d))]
lib = ctypes.CDLL(os.path.join(rt, sys.argv[2]))
print(json.dumps({"loaded": True, "missing_exports": [n for n in sys.argv[4].split(";") if not hasattr(lib, n)]}))
"""


def load_intel(dist: Path) -> dict:
    """Load the staged Intel DLL in an isolated child (no PATH, only the loader's directories)."""
    env = {k: v for k, v in __import__("os").environ.items() if k.upper() not in ("PATH", "PYTHONPATH")}
    env["PATH"] = r"C:\Windows\System32;C:\Windows"
    r = subprocess.run([sys.executable, "-I", "-c", _LOAD_CHILD, str(dist / "runtime"), INTEL_DLL,
                        ";".join(INTEL_DLL_DIRS), ";".join(INTEL_REQUIRED_EXPORTS)],
                       capture_output=True, text=True, env=env, cwd=str(dist))
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"loaded": False, "error": (r.stderr or r.stdout).strip()[-500:]}


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify the runtime tree of a portable distribution")
    ap.add_argument("dist")
    ap.add_argument("--load-intel", action="store_true")
    ap.add_argument("--json", default="")
    ap.add_argument("--allow-missing-pefile", action="store_true",
                    help="development only: report a missing pefile as a note instead of failing")
    ap.add_argument("--dev-tree", action="store_true",
                    help="development only: check active runtime/ and root binaries, skipping workspace dirs (.git, dist/, Raporty/, src/, tests/)")
    args = ap.parse_args()
    dist = Path(args.dist).resolve()
    result = verify_dist(dist, require_pe=not args.allow_missing_pefile, dev_tree=args.dev_tree)
    if args.load_intel:
        result["intel_load"] = load_intel(dist)
        if not result["intel_load"].get("loaded") or result["intel_load"].get("missing_exports"):
            result["problems"].append(f"Intel DLL load check failed: {result['intel_load']}")
            result["ok"] = False
    text = json.dumps(result, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")
    print(f"runtime_dist_check: {'OK' if result['ok'] else str(len(result['problems'])) + ' problem(s)'}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
