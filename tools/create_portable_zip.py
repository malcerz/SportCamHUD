"""Create distribution ZIP archive for SportCamHUD portable."""

import os
import sys
import time
import zipfile
from pathlib import Path

from runtime_dist_check import verify_dist_assets

REPO_ROOT = Path(r"C:\_DEV\SportCamHUD-generic").resolve()
SOURCE_DIR = REPO_ROOT / "dist" / "SportCamHUD"
ZIP_PATH = REPO_ROOT / "dist" / "SportCamHUD-1.15-win64-portable.zip"


def create_zip():
    print(f"=== Creating Portable Release ZIP ===")
    print(f"Source: {SOURCE_DIR}")
    print(f"Output: {ZIP_PATH}")

    if not SOURCE_DIR.exists():
        print(f"ERROR: Source directory {SOURCE_DIR} does not exist!")
        sys.exit(1)

    problems = verify_dist_assets(SOURCE_DIR)
    if problems:
        raise SystemExit("\n".join(problems))

    if ZIP_PATH.exists():
        print("Removing existing zip file...")
        ZIP_PATH.unlink()

    t0 = time.time()
    file_count = 0
    total_uncompressed = 0

    # Count total files first
    all_files = []
    for root, _, files in os.walk(SOURCE_DIR):
        for f in files:
            p = Path(root) / f
            all_files.append(p)
            total_uncompressed += p.stat().st_size

    print(f"Compressing {len(all_files)} files ({total_uncompressed / (1024*1024):.1f} MB uncompressed)...")

    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in all_files:
            rel = p.relative_to(SOURCE_DIR)
            arcname = Path("SportCamHUD") / rel
            zf.write(p, arcname=str(arcname))
            file_count += 1
            if file_count % 200 == 0 or file_count == len(all_files):
                print(f"  [{file_count}/{len(all_files)}] files added...", flush=True)

    elapsed = time.time() - t0
    zip_size = ZIP_PATH.stat().st_size
    zip_mb = zip_size / (1024 * 1024)
    zip_gb = zip_size / (1024 * 1024 * 1024)

    print(f"\nZIP Creation Complete in {elapsed:.1f}s!")
    print(f"ZIP Path: {ZIP_PATH}")
    print(f"ZIP Size: {zip_mb:.2f} MB ({zip_gb:.2f} GB)")


if __name__ == "__main__":
    create_zip()
