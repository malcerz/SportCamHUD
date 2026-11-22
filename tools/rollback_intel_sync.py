"""Rollback tool to restore an Intel installation to pre-P10.17 state.

Restores modified files from backup and removes newly introduced files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path


def sha256_file(p: Path) -> str:
    if not p.is_file():
        return "MISSING"
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def rollback_sync(target_dir: str, backup_dir: str | None = None) -> bool:
    target = Path(target_dir).resolve()

    print("=" * 70)
    print("SportCamHUD P10.17 Intel Rollback Tool")
    print(f"Target Directory: {target}")
    print("=" * 70)

    if not target.is_dir():
        print(f"[FAIL] Target directory does not exist: {target}")
        return False

    if backup_dir is None:
        # Locate latest backup_P10_17_* directory
        backups = sorted(target.glob("backup_P10_17_*"))
        if not backups:
            print(f"[FAIL] No backup_P10_17_* directory found in {target}")
            return False
        b_dir = backups[-1]
    else:
        b_dir = Path(backup_dir).resolve()

    manifest_path = b_dir / "manifest.json"
    if not manifest_path.is_file():
        print(f"[FAIL] manifest.json not found in backup directory: {b_dir}")
        return False

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    print(f"\n[STEP 1] Restoring files from backup: {b_dir}...")
    files = manifest.get("files", {})
    restored_count = 0
    removed_count = 0

    for rel, orig_hash in files.items():
        dest = target / rel
        if orig_hash is None:
            # File did not exist before sync -> remove it
            if dest.is_file():
                dest.unlink()
                print(f"  [REMOVED] {rel}")
                removed_count += 1
        else:
            # File existed -> restore from backup
            src = b_dir / rel
            if not src.is_file():
                print(f"  [FAIL] Backup copy missing for: {rel}")
                return False
            shutil.copy2(src, dest)
            curr_hash = sha256_file(dest)
            if curr_hash != orig_hash:
                print(f"  [FAIL] Hash mismatch after restore: {rel} (got {curr_hash}, expected {orig_hash})")
                return False
            print(f"  [RESTORED] {rel} (SHA-256 verified)")
            restored_count += 1

    print("\n" + "=" * 70)
    print(f"P10.17 ROLLBACK COMPLETED SUCCESSFULLY!")
    print(f"Restored files: {restored_count}")
    print(f"Removed files:  {removed_count}")
    print("=" * 70)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Rollback P10.17 patch from backup")
    parser.add_argument("--target", required=True, help="Path to Intel target installation")
    parser.add_argument("--backup", default=None, help="Specific backup directory (optional)")
    args = parser.parse_args()

    success = rollback_sync(args.target, backup_dir=args.backup)
    sys.exit(0 if success else 1)
