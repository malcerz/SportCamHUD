"""Create Corresponding Source archives and verify provenance completeness (P10.59L).

Creates:
  1. SportCamHUD-<version>-<short_commit>-source.zip (Git-tracked sources, excluding bytecode/secrets)
  2. bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json (pinned inputs + build script + config)
  3. corresponding_source_report.json (binary -> SHA-256 -> source -> build config -> status)

Optionally fetches upstream pinned tarballs for bin_pascal and telemetry_parser into
``--out-dir/upstream_sources/`` when ``--fetch-pinned`` is passed.

Fails with exit code 1 if any binary in SOURCE_PROVENANCE_MANIFEST.json has
BLOCKED_* status unless ``--audit-only`` is explicitly specified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import create_source_archive as csa  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def load_provenance() -> dict[str, Any]:
    return json.loads((REPO / "SOURCE_PROVENANCE_MANIFEST.json").read_text(encoding="utf-8"))


def build_archives(out_dir: Path, *, fetch_pinned: bool = False, audit_only: bool = False) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    provenance = load_provenance()
    version = provenance["project"]["version"]
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    short = commit[:7]

    src_zip = out_dir / f"SportCamHUD-{version}-{short}-source.zip"
    if src_zip.exists():
        src_zip.unlink()
    archived_count = csa.create_source_archive(REPO, src_zip, commit=commit)
    src_sha = sha256_file(src_zip)

    pascal_pins = json.loads((REPO / "tools" / "generic_ffmpeg_nvenc13_pins.json").read_text(encoding="utf-8"))
    pascal_bundle = {
        "schema": "sportcamhud_bin_pascal_corresponding_source_v1",
        "build_script": "tools/build_generic_ffmpeg_nvenc13.py",
        "pins_file": "tools/generic_ffmpeg_nvenc13_pins.json",
        "runtime_manifest": "runtime/generic/ffmpeg_runtime_pascal_manifest.json",
        "configure_flags": pascal_pins["configure_flags"],
        "components": pascal_pins["components"],
    }
    pascal_manifest_path = out_dir / "bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json"
    pascal_manifest_path.write_text(json.dumps(pascal_bundle, indent=2) + "\n", encoding="utf-8")

    candidate_lock = json.loads((REPO / "tools" / "ffmpeg_gpl_candidate_sources.lock.json").read_text(encoding="utf-8"))
    candidate_bundle = {
        "schema": "sportcamhud_ffmpeg_gpl_corresponding_source_v1",
        "build_script": "tools/build_generic_ffmpeg_nvenc13.py",
        "audit_script": "tools/ffmpeg_gpl_candidate.py",
        "pins_file": "tools/generic_ffmpeg_nvenc13_pins.json",
        "source_lock_file": "tools/ffmpeg_gpl_candidate_sources.lock.json",
        "runtime_manifest": "runtime/generic/ffmpeg_runtime_manifest.json",
        "common_manifest": "runtime/runtime_manifest.json",
        "configure_flags": pascal_pins["configure_flags"],
        "common_configure": candidate_lock["common_configure"],
        "variants": candidate_lock["variants"],
        "components": {**pascal_pins["components"], **candidate_lock["components"]},
        "build_tools": candidate_lock["build_tools"],
        "toolchain_runtime_sources": candidate_lock.get("toolchain_runtime_sources", []),
    }
    candidate_manifest_path = out_dir / "ffmpeg-n9.0.1-gpl-source-manifest.json"
    candidate_manifest_path.write_text(json.dumps(candidate_bundle, indent=2) + "\n", encoding="utf-8")

    native_snapshots: list[dict[str, Any]] = []
    snap_dir = out_dir / "native_snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    for b in provenance.get("binaries", []):
        snap_commit = b.get("native_source_snapshot")
        src_loc = b.get("source_location", "")
        if snap_commit and src_loc and (REPO / src_loc).exists() and snap_commit != commit:
            snap_name = f"{Path(b['path']).stem}-{snap_commit[:8]}.zip"
            snap_zip = snap_dir / snap_name
            subprocess.run(
                ["git", "-C", str(REPO), "archive", "--format=zip", "-o", str(snap_zip), snap_commit, src_loc],
                check=True,
            )
            native_snapshots.append({
                "binary": b["path"],
                "snapshot_commit": snap_commit,
                "source_location": src_loc,
                "archive": f"native_snapshots/{snap_name}",
                "sha256": sha256_file(snap_zip),
                "size": snap_zip.stat().st_size,
            })

    fetched: list[dict[str, Any]] = []
    if fetch_pinned:
        up_dir = out_dir / "upstream_sources"
        up_dir.mkdir(parents=True, exist_ok=True)
        for key in ("zlib", "libvpl"):
            comp = pascal_pins["components"][key]
            dst = up_dir / comp["archive"]
            if not dst.is_file():
                req = urllib.request.Request(comp["url"], headers={"User-Agent": "SportCamHUD-SourceArchiver"})
                with urllib.request.urlopen(req, timeout=120) as resp:
                    dst.write_bytes(resp.read())
            actual_sha = sha256_file(dst)
            if actual_sha != comp["sha256"]:
                raise RuntimeError(f"Checksum mismatch for {comp['archive']}: {actual_sha} != {comp['sha256']}")
            fetched.append({"component": key, "archive": dst.name, "sha256": actual_sha, "size": dst.stat().st_size})

    blocked_binaries = [
        {"path": b["path"], "status": b["corresponding_source_status"], "reason": b.get("blocker_reason", "")}
        for b in provenance.get("binaries", [])
        if str(b.get("corresponding_source_status", "")).startswith("BLOCKED")
    ]
    blocked_assets = [
        {"path": a["path"], "status": a["status"], "reason": a.get("blocker_reason", "")}
        for a in provenance.get("repository_assets_audit", [])
        if str(a.get("status", "")).startswith("BLOCKED")
    ]

    report = {
        "commit": commit,
        "version": version,
        "source_archive": {"path": src_zip.name, "files": archived_count, "size": src_zip.stat().st_size, "sha256": src_sha},
        "bin_pascal_source_manifest": pascal_manifest_path.name,
        "ffmpeg_gpl_source_manifest": candidate_manifest_path.name,
        "native_snapshots": native_snapshots,
        "fetched_pinned_archives": fetched,
        "blocked_binaries": blocked_binaries,
        "blocked_assets": blocked_assets,
        "ready_for_gpl_binary_release": not blocked_binaries and not blocked_assets,
    }
    (out_dir / "corresponding_source_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not audit_only and (blocked_binaries or blocked_assets):
        raise RuntimeError(
            "Corresponding Source incomplete for GPL release: "
            + ", ".join([b["path"] for b in blocked_binaries] + [a["path"] for a in blocked_assets])
        )
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-dir", type=Path, default=REPO / "dist" / "corresponding-source")
    ap.add_argument("--fetch-pinned", action="store_true", help="Download pinned upstream tarballs for bin_pascal")
    ap.add_argument("--audit-only", action="store_true", help="Write report even when upstream third-party blockers remain")
    args = ap.parse_args()
    try:
        report = build_archives(args.out_dir.resolve(), fetch_pinned=args.fetch_pinned, audit_only=args.audit_only)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
