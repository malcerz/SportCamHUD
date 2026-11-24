"""Provision the non-git runtime binaries of a checkout, SHA-256 verified.

Git holds sources and two manifests (no DLL is tracked; *.dll is ignored):
  runtime/runtime_manifest.json                   common + vendor runtime (size/SHA-256)
  runtime/generic/ffmpeg_runtime_manifest.json    FFmpeg 9.0.1 DLLs of Generic D3D11
plus PINNED_EXTRA below (repo-root files).  This script copies every listed
file that is missing from --from SOURCE (another installation or an unpacked
release with the same layout) and refuses any file whose size or SHA-256
differs. The modern NVIDIA DLL is fetched from its pinned GitHub release
when missing or stale. Other files already present are verified in place. An entry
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
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile
from pathlib import Path

NVIDIA_DLL = "nvidia/bin/telem_nvenc_native.dll"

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


def matches(path: Path, entry: dict) -> bool:
    return (path.is_file() and path.stat().st_size == entry["size"]
            and sha256(path) == entry["sha256"])


def verify_nvidia_package(package, entry: dict) -> bytes:
    name = Path(NVIDIA_DLL).name
    with ZipFile(package) as archive:
        if (sorted(archive.namelist()) != sorted([name, "manifest.json"])
                or archive.getinfo(name).file_size != entry["size"]
                or archive.getinfo("manifest.json").file_size > 4096):
            raise ValueError("Invalid NVIDIA DLL package layout or size")
        manifest = json.loads(archive.read("manifest.json"))
        expected = {key: entry[key] for key in ("size", "sha256", "source_commit")}
        if not isinstance(manifest, dict) or manifest.get("file") != name or any(
                manifest.get(key) != value for key, value in expected.items()):
            raise ValueError("NVIDIA package manifest does not match the repository pin")
        dll = archive.read(name)
    if len(dll) != entry["size"] or hashlib.sha256(dll).hexdigest() != entry["sha256"]:
        raise ValueError("NVIDIA DLL SHA-256/size mismatch")
    return dll


def github_token() -> str:
    if token := os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        return token
    try:
        result = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\npath=malcerz/SportCamHUD.git\n\n",
            capture_output=True, text=True, check=True, timeout=15,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
        )
        for line in result.stdout.splitlines():
            if line.startswith("password=") and line[9:]:
                return line[9:]
    except (OSError, subprocess.SubprocessError):
        pass
    raise ValueError("GitHub access required to assemble this private repository's NVIDIA runtime "
                     "(use GH_TOKEN or the Git credential helper)")


def download_nvidia_package(entry: dict) -> bytes:
    prefix = "https://github.com/malcerz/SportCamHUD/releases/download/"
    if not entry["download_url"].startswith(prefix):
        raise ValueError("Invalid NVIDIA release URL")
    tag, name = entry["download_url"][len(prefix):].split("/")
    token = github_token()
    api = "https://api.github.com/repos/malcerz/SportCamHUD/releases"
    metadata = Request(f"{api}/tags/{tag}", headers={"Accept": "application/vnd.github+json"})
    metadata.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(metadata, timeout=30) as response:
        assets = json.load(response)["assets"]
    asset = next((a for a in assets if a["name"] == name and a["state"] == "uploaded"), None)
    if asset is None:
        raise ValueError(f"NVIDIA package missing from GitHub release {tag}")
    limit = entry["size"] + 65536
    if not 0 < asset["size"] <= limit:
        raise ValueError("NVIDIA package exceeds expected size")
    request = Request(f"{api}/assets/{int(asset['id'])}", headers={"Accept": "application/octet-stream"})
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(request, timeout=30) as response:
        package = response.read(limit + 1)
    if len(package) != asset["size"]:
        raise ValueError("NVIDIA package download size differs from GitHub asset metadata")
    return package


def provision_nvidia(entry: dict, dst: Path) -> str:
    if matches(dst, entry):
        return "ok"
    package = download_nvidia_package(entry)
    dll = verify_nvidia_package(io.BytesIO(package), entry)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".nvenc-") as tmp:
        staged = Path(tmp) / dst.name
        staged.write_bytes(dll)
        staged.replace(dst)
    return "downloaded"


def entries() -> list[dict]:
    out = []
    manifest = json.loads((ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    for vendor in ("common", "amd", "intel", "nvidia"):
        for e in manifest.get(vendor, []):
            out.append({**e, "path": "runtime/" + e["path"], "vendor": vendor,
                        "required": e.get("required", True),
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
        if e.get("download_url"):
            try:
                if args.check:
                    state = "ok" if matches(dst, e) else "HASH MISMATCH" if dst.exists() else "MISSING"
                else:
                    state = provision_nvidia(e, dst)
            except (OSError, ValueError, BadZipFile, RuntimeError, EOFError) as exc:
                state = f"REFUSED: {exc}"
            failures += state not in ("ok", "downloaded")
            print(f"[{e['vendor']:7}] {state:10} {e['path']}")
            continue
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
