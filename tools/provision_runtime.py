"""Provision the non-git runtime binaries of a checkout, SHA-256 verified.

Git holds sources and two manifests (no DLL is tracked; *.dll is ignored):
  runtime/runtime_manifest.json                   common + vendor runtime (size/SHA-256)
  runtime/generic/ffmpeg_runtime_manifest.json    FFmpeg 9.0.1 DLLs of Generic D3D11
plus PINNED_EXTRA below (repo-root files).  This script copies every listed
file that is missing from --from SOURCE (another installation or an unpacked
release with the same layout) and refuses any file whose size or SHA-256
differs.  Files already present are verified, never overwritten.  An entry
with ``provided_by`` is satisfied by the identical file at that runtime path
(the Intel FFmpeg DLLs live in runtime/generic/bin in the working tree).
The Intel Native DLL can also be rebuilt bit-identically from source:
    python tools/build_intel_native.py --fetch --verify --install

Usage:
    python tools/provision_runtime.py --from C:\\path\\to\\SportCamHUD [--vendors common,amd,generic,app] [--check]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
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
    out.extend(dict(e, required=True) for e in PINNED_EXTRA)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="source", help="installation with the same layout to copy from")
    ap.add_argument("--vendors", default="common,amd,generic,app",
                    help="comma list of common, amd, intel, nvidia, generic, app")
    ap.add_argument("--check", action="store_true", help="only verify, copy nothing")
    args = ap.parse_args()
    wanted = {v.strip() for v in args.vendors.split(",") if v.strip()}
    source = Path(args.source) if args.source else None
    failures = 0
    for e in entries():
        if e["vendor"] not in wanted:
            continue
        dst = ROOT / e["path"]
        state = "ok"
        if not dst.exists() and e.get("provided_by") and (ROOT / e["provided_by"]).exists():
            dst = ROOT / e["provided_by"]                     # same file at the shared location
        if not dst.exists():
            if args.check or source is None:
                state = "MISSING"
            else:
                src = source / e["path"]
                if not src.exists():
                    state = f"MISSING in source ({src})"
                elif (e["size"] and src.stat().st_size != e["size"]) or sha256(src) != e["sha256"]:
                    state = f"REFUSED: {src} does not match the manifest"
                else:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    state = "copied"
        if dst.exists() and state in ("ok", "copied"):
            if (e["size"] and dst.stat().st_size != e["size"]) or sha256(dst) != e["sha256"]:
                state = "HASH MISMATCH"
        if state not in ("ok", "copied") and e["required"]:
            failures += 1
        print(f"[{e['vendor']:7}] {state:10} {e['path']}")
    print(f"provision: {'OK' if failures == 0 else f'{failures} problem(s)'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
