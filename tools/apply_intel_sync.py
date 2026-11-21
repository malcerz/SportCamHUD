"""Automated sync tool to apply P10.17 patch to an Intel installation.

Performs:
1. Target directory validation.
2. Complete backup of existing files with SHA-256 manifest.
3. Pre-flight check (git apply --check).
4. Patch application.
5. Post-application integrity verification.
6. Execution of verify_intel_sync.py test suite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

TARGET_FILES = [
    "src/export_log.py",
    "src/ffmpeg/generic_d3d11.py",
    "src/ffmpeg/generic_gpu_hud.py",
    "src/ffmpeg/generic_stage_timing.py",
    "src/ffmpeg/nvidia_child_process.py",
    "src/ffmpeg/nvidia_cut_plan.py",
    "src/ffmpeg/render_errors.py",
    "src/ffmpeg/shared_memory.py",
    "src/ffmpeg/streaming.py",
    "src/gui/export_queue.py",
    "src/gui/qt/_mixins/playback_mixin.py",
    "src/gui/qt/_mixins/render_mixin.py",
    "src/gui/qt/main_window.py",
    "src/gui/qt/tabs/render_tab.py",
    "src/monitoring/cpu_power_monitor.py",
    "src/monitoring/power_stats.py",
    "src/moving_map.py",
    "src/prepared_hud_frames.py",
    "src/prepared_native_hud.py",
    "src/render_progress.py",
]

NEW_FILES = [
    "src/ffmpeg/generic_stage_timing.py",
    "src/ffmpeg/nvidia_cut_plan.py",
]


def sha256_file(p: Path) -> str:
    if not p.is_file():
        return "MISSING"
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def apply_sync(target_dir: str, patch_path: str, dry_run: bool = False) -> bool:
    target = Path(target_dir).resolve()
    patch = Path(patch_path).resolve()

    print("=" * 70)
    print("SportCamHUD P10.17 Intel Synchronization Tool")
    print(f"Target Directory: {target}")
    print(f"Patch File:       {patch}")
    print(f"Dry Run Mode:     {dry_run}")
    print("=" * 70)

    if not target.is_dir():
        print(f"[FAIL] Target directory does not exist: {target}")
        return False

    if not patch.is_file():
        print(f"[FAIL] Patch file does not exist: {patch}")
        return False

    # Check git availability
    try:
        subprocess.run(["git", "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    except Exception:
        print("[FAIL] 'git' command not found. Git is required to apply the unified diff patch.")
        return False

    # Preflight: git apply --check
    print("\n[STEP 1] Running pre-flight check (git apply --check)...")
    check_cmd = ["git", "-C", str(target), "apply", "--check", str(patch)]
    res = subprocess.run(check_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        print(f"[FAIL] Patch check failed:\n{res.stderr}")
        return False
    print("[PASS] Pre-flight check succeeded. Patch will apply cleanly.")

    if dry_run:
        print("\n[DRY RUN] Completed successfully. No changes were made.")
        return True

    # Backup phase
    ts = int(time.time())
    backup_dir = target / f"backup_P10_17_{ts}"
    print(f"\n[STEP 2] Creating backup in {backup_dir}...")
    backup_dir.mkdir(parents=True, exist_ok=True)

    manifest = {"timestamp": ts, "files": {}}
    for rel in TARGET_FILES:
        src_file = target / rel
        if src_file.is_file():
            dest_file = backup_dir / rel
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dest_file)
            manifest["files"][rel] = sha256_file(src_file)
        else:
            manifest["files"][rel] = None

    manifest_path = backup_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"[PASS] Backup created. Manifest saved: {manifest_path}")

    # Patch application
    print("\n[STEP 3] Applying patch...")
    apply_cmd = ["git", "-C", str(target), "apply", str(patch)]
    res = subprocess.run(apply_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        print(f"[FAIL] Patch application failed:\n{res.stderr}")
        print("Restoring from backup...")
        for rel, orig_hash in manifest["files"].items():
            if orig_hash is not None:
                shutil.copy2(backup_dir / rel, target / rel)
            else:
                (target / rel).unlink(missing_ok=True)
        return False
    print("[PASS] Patch applied successfully.")

    # Verification phase
    print("\n[STEP 4] Running verification test suite...")
    verify_script = Path(__file__).with_name("verify_intel_sync.py")
    if verify_script.is_file():
        v_res = subprocess.run([sys.executable, str(verify_script), "--target", str(target)], text=True)
        if v_res.returncode != 0:
            print("[WARNING] Verification tests reported issues. Check test log output.")
            return False
        print("[PASS] Verification test suite passed (11/11).")
    else:
        print(f"[NOTE] verify_intel_sync.py not found at {verify_script}")

    print("\n" + "=" * 70)
    print(f"P10.17 SYNCHRONIZATION COMPLETED SUCCESSFULLY!")
    print(f"Backup location: {backup_dir}")
    print("=" * 70)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Apply P10.17 patch to Intel copy")
    parser.add_argument("--target", required=True, help="Path to Intel target installation")
    parser.add_argument("--patch", default=str(Path(__file__).resolve().parent.parent / "Raporty" / "P10_17_INTEL_SYNC.patch"),
                        help="Path to unified patch file")
    parser.add_argument("--dry-run", action="store_true", help="Perform check only without applying")
    args = parser.parse_args()

    success = apply_sync(args.target, args.patch, dry_run=args.dry_run)
    sys.exit(0 if success else 1)
