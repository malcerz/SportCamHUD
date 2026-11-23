"""Provision the non-git runtime binaries of a checkout, SHA-256 verified.

Git holds sources and manifests (no DLL is tracked; *.dll is ignored):
  runtime/runtime_manifest.json                       common + vendor runtime (size/SHA-256)
  runtime/generic/ffmpeg_runtime_manifest.json        FFmpeg 9.0.1 DLLs of Generic D3D11 (default)
  runtime/generic/ffmpeg_runtime_pascal_manifest.json FFmpeg 9.0.1 NVENC 13.0 DLLs (Pascal / driver < 610)
plus PINNED_EXTRA below (repo-root files).  This script copies every listed
file that is missing from --from SOURCE (another installation or an unpacked
release with the same layout) and refuses any file whose size or SHA-256
differs.  Files already present are verified, never overwritten.  An entry
with ``provided_by`` is satisfied by the identical file at that runtime path
(the Intel FFmpeg DLLs live in runtime/generic/bin in the working tree).

Reproducing binaries without an existing installation:
    * Intel Native DLL:   python tools/build_intel_native.py --fetch --verify --install
    * Pascal FFmpeg DLLs: python tools/build_generic_ffmpeg_nvenc13.py --fetch --build --verify --install

Usage:
    python tools/provision_runtime.py --from C:\\path\\to\\SportCamHUD [--vendors common,amd,generic,generic_pascal,app] [--check]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Repo-root runtime files that are not part of runtime/runtime_manifest.json.
# libmpv-2.dll: GUI preview player (download_mpv.py fetches mpv-dev builds;
# this pins the build the application is validated with).
PINNED_EXTRA = [
    {"path": "libmpv-2.dll", "vendor": "app", "size": 119725568,
     "sha256": "7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1"},
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _host_needs_pascal_ffmpeg() -> bool:
    """Return True when the local machine has an NVIDIA Pascal GPU or driver < 610."""
    try:
        startupinfo = None
        if sys.platform == "win32":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,compute_cap,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5, startupinfo=startupinfo,
        )
        if res.returncode != 0:
            return False
        for line in res.stdout.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 2:
                continue
            name = parts[0]
            cap_m = re.fullmatch(r"(\d+)\.(\d+)", parts[1]) if len(parts) >= 2 else None
            drv_m = re.match(r"(\d+)", parts[2]) if len(parts) >= 3 else None
            if cap_m and int(cap_m.group(1)) <= 6:
                return True
            if re.search(r"\b(P400|P600|P620|P1000|P2000|P4000|P5000|P6000|GP10\d|GTX\s*10\d\d)\b", name, re.I):
                return True
            if drv_m and int(drv_m.group(1)) < 610:
                return True
    except Exception:
        return False
    return False


def entries() -> list[dict]:
    out = []
    manifest = json.loads((ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    for vendor in ("common", "amd", "intel", "nvidia"):
        for e in manifest.get(vendor, []):
            out.append({"path": "runtime/" + e["path"], "vendor": vendor, "size": e.get("size"),
                        "sha256": e["sha256"], "required": e.get("required", True),
                        "provided_by": "runtime/" + e["provided_by"] if e.get("provided_by") else None})
    generic = json.loads((ROOT / "runtime" / "generic" / "ffmpeg_runtime_manifest.json").read_text(encoding="utf-8"))
    for name, e in generic["files"].items():
        out.append({"path": "runtime/generic/bin/" + name, "vendor": "generic", "size": e["size"],
                    "sha256": e["sha256"], "required": True})
    pascal_manifest = ROOT / "runtime" / "generic" / "ffmpeg_runtime_pascal_manifest.json"
    if pascal_manifest.is_file():
        gp = json.loads(pascal_manifest.read_text(encoding="utf-8"))
        for name, e in gp["files"].items():
            out.append({"path": "runtime/generic/bin_pascal/" + name, "vendor": "generic_pascal",
                        "size": e["size"], "sha256": e["sha256"], "required": False})
    out.extend(dict(e, required=True) for e in PINNED_EXTRA)
    return out


def _copy_from_zip(zf: zipfile.ZipFile, rel_path: str, dst: Path, size: int | None, expected_sha: str) -> str:
    name = Path(rel_path).name
    candidates = [rel_path, f"dist/bin/{name}", f"bin/{name}", name]
    member = next((c for c in candidates if c in zf.namelist()), None)
    if member is None:
        return f"MISSING in zip ({rel_path})"
    data = zf.read(member)
    if (size and len(data) != size) or _sha256_bytes(data) != expected_sha:
        return f"REFUSED: {member} in zip does not match the manifest"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return "copied"


def _copy_from_dir(source: Path, rel_path: str, dst: Path, size: int | None, expected_sha: str,
                   extra_subdirs: tuple[str, ...] = ()) -> str:
    name = Path(rel_path).name
    candidates = [source / rel_path] + [source / sub / name for sub in extra_subdirs]
    src = next((c for c in candidates if c.exists()), candidates[0])
    if not src.exists():
        return f"MISSING in source ({src})"
    if (size and src.stat().st_size != size) or sha256(src) != expected_sha:
        return f"REFUSED: {src} does not match the manifest"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return "copied"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="source", help="installation directory (or .zip for generic_pascal) with the same layout")
    ap.add_argument("--pascal-from", dest="pascal_source",
                    help="optional separate directory or .zip package for runtime/generic/bin_pascal")
    ap.add_argument("--vendors", default="common,amd,generic,app",
                    help="comma list of common, amd, intel, nvidia, generic, generic_pascal, app")
    ap.add_argument("--check", action="store_true", help="only verify, copy nothing")
    args = ap.parse_args()
    wanted = {v.strip() for v in args.vendors.split(",") if v.strip()}
    pascal_needed = ("generic_pascal" in wanted) or ("generic" in wanted and _host_needs_pascal_ffmpeg())
    if pascal_needed:
        wanted.add("generic_pascal")
    source = Path(args.source) if args.source else None
    pascal_source = Path(args.pascal_source) if args.pascal_source else source
    failures = 0
    for e in entries():
        if e["vendor"] not in wanted:
            continue
        is_required = e["required"] or (e["vendor"] == "generic_pascal" and pascal_needed)
        dst = ROOT / e["path"]
        state = "ok"
        if not dst.exists() and e.get("provided_by") and (ROOT / e["provided_by"]).exists():
            dst = ROOT / e["provided_by"]                     # same file at the shared location
        if not dst.exists():
            src_root = pascal_source if e["vendor"] == "generic_pascal" else source
            if args.check or src_root is None:
                state = "MISSING"
            elif src_root.is_file() and src_root.suffix.lower() == ".zip":
                with zipfile.ZipFile(src_root) as zf:
                    state = _copy_from_zip(zf, e["path"], dst, e["size"], e["sha256"])
            else:
                extra = ("dist/bin", "bin") if e["vendor"] == "generic_pascal" else ()
                state = _copy_from_dir(src_root, e["path"], dst, e["size"], e["sha256"], extra_subdirs=extra)
        if dst.exists() and state in ("ok", "copied"):
            if (e["size"] and dst.stat().st_size != e["size"]) or sha256(dst) != e["sha256"]:
                state = "HASH MISMATCH"
        if state not in ("ok", "copied") and is_required:
            failures += 1
        print(f"[{e['vendor']:14}] {state:10} {e['path']}")
    print(f"provision: {'OK' if failures == 0 else f'{failures} problem(s)'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
