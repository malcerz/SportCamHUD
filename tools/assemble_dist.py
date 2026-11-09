"""Assemble dist/SportCamHUD portable package."""

import json
import os
import shutil
import sys
from pathlib import Path

from runtime_dist_check import is_dead_backup, verify_dist

REPO_ROOT = Path(r"C:\_DEV\SportCamHUD-generic").resolve()
NUITKA_DIST = REPO_ROOT / "build" / "nuitka" / "SportCamHUD.dist"
TARGET_DIST = REPO_ROOT / "dist" / "SportCamHUD"

DENYLIST_FILE_EXTS = {".bak", ".prev", ".exp", ".lib", ".pdb", ".pyc", ".obj"}
DENYLIST_DIR_NAMES = {"__pycache__", ".pytest_cache", "scratch", "Raporty", "tests"}


def should_exclude_dir(dir_path: Path) -> bool:
    name = dir_path.name.lower()
    if name in DENYLIST_DIR_NAMES:
        return True
    for part in dir_path.parts:
        if part.lower() in DENYLIST_DIR_NAMES:
            return True
    return False


def should_exclude_file(file_path: Path) -> bool:
    name = file_path.name.lower()
    if file_path.suffix.lower() in DENYLIST_FILE_EXTS:
        return True
    # exclude backup patterns like .bak_... and dead binary copies (x.dll.before-preview-..., x.dll.prev)
    if ".bak_" in name or ".prev_" in name or is_dead_backup(name):
        return True
    for part in file_path.parts:
        if part.lower() in DENYLIST_DIR_NAMES:
            return True
    return False


def copy_file(src: Path, dst: Path):
    if should_exclude_file(src):
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def copy_tree(src_dir: Path, dst_dir: Path):
    if not src_dir.exists():
        print(f"[WARN] Source dir does not exist: {src_dir}")
        return
    for root, dirs, files in os.walk(src_dir):
        # Prune excluded directories in-place
        dirs[:] = [d for d in dirs if not should_exclude_dir(Path(root) / d)]
        rel = Path(root).relative_to(src_dir)
        target_sub = dst_dir / rel
        for f in files:
            p = Path(root) / f
            if not should_exclude_file(p):
                copy_file(p, target_sub / f)


def main():
    print(f"=== Assembling SportCamHUD Portable Distribution ===")
    print(f"Source Nuitka dist: {NUITKA_DIST}")
    print(f"Target dist:        {TARGET_DIST}")

    if not NUITKA_DIST.exists():
        print(f"ERROR: Nuitka dist not found at {NUITKA_DIST}")
        sys.exit(1)

    if TARGET_DIST.exists():
        print("Cleaning previous target dist...")
        shutil.rmtree(TARGET_DIST)

    TARGET_DIST.mkdir(parents=True, exist_ok=True)

    # 1. Copy Nuitka compiled distribution
    print("Copying compiled binaries and Python runtime...")
    copy_tree(NUITKA_DIST, TARGET_DIST)

    # 2. Copy root libmpv-2.dll
    mpv_dll = REPO_ROOT / "libmpv-2.dll"
    if mpv_dll.exists():
        print("Copying libmpv-2.dll...")
        copy_file(mpv_dll, TARGET_DIST / "libmpv-2.dll")
    else:
        print("ERROR: libmpv-2.dll not found in root!")
        sys.exit(1)

    # 3. Copy def_layout.json
    def_layout = REPO_ROOT / "def_layout.json"
    if def_layout.exists():
        print("Copying def_layout.json...")
        copy_file(def_layout, TARGET_DIST / "def_layout.json")

    # 4. Copy presets
    presets_dir = REPO_ROOT / "presets"
    if presets_dir.exists():
        print("Copying presets...")
        copy_tree(presets_dir, TARGET_DIST / "presets")

    # 5. Copy assets (SportCam.ico, SportCam_source.png)
    assets_dir = REPO_ROOT / "assets"
    if assets_dir.exists():
        print("Copying assets...")
        copy_tree(assets_dir, TARGET_DIST / "assets")

    # 6. Copy wzor/rower_ico.png
    rower_ico = REPO_ROOT / "wzor" / "rower_ico.png"
    if rower_ico.exists():
        print("Copying wzor/rower_ico.png...")
        copy_file(rower_ico, TARGET_DIST / "wzor" / "rower_ico.png")

    # 7. Copy third_party font
    font_file = REPO_ROOT / "third_party" / "Digital-7 Mono PL.ttf"
    if font_file.exists():
        print("Copying third_party/Digital-7 Mono PL.ttf...")
        copy_file(font_file, TARGET_DIST / "third_party" / "Digital-7 Mono PL.ttf")

    # 8. Copy src/assets/icons
    icons_dir = REPO_ROOT / "src" / "assets" / "icons"
    if icons_dir.exists():
        print("Copying src/assets/icons...")
        copy_tree(icons_dir, TARGET_DIST / "src" / "assets" / "icons")

    # 9. Copy runtime/
    runtime_src = REPO_ROOT / "runtime"
    runtime_dst = TARGET_DIST / "runtime"
    print("Copying runtime directories (common, nvidia, amd, intel, generic)...")
    copy_tree(runtime_src, runtime_dst)

    # 10. Generate build_meta.json
    build_meta = {
        "app_name": "SportCamHUD",
        "version": "1.15",
        "commit": "generic-1.15",
        "build_date": "2026-11-07",
        "compiler": "Nuitka 4.3.4 (MinGW64 GCC 15.2.0)",
        "target": "Windows 11 x64 Portable",
    }
    with open(TARGET_DIST / "build_meta.json", "w", encoding="utf-8") as f:
        json.dump(build_meta, f, indent=2)

    # Calculate total size and file count
    total_size = 0
    file_count = 0
    for root, _, files in os.walk(TARGET_DIST):
        for f in files:
            fp = Path(root) / f
            total_size += fp.stat().st_size
            file_count += 1

    size_mb = total_size / (1024 * 1024)
    size_gb = total_size / (1024 * 1024 * 1024)
    print(f"\nAssembly complete!")
    print(f"Total files: {file_count}")
    print(f"Total size:  {size_mb:.2f} MB ({size_gb:.2f} GB)")

    # 11. Verify the staged runtime against the manifests (pinned Intel DLL, no dead backups)
    check = verify_dist(TARGET_DIST)
    print(f"Runtime check: {check['manifest_files_checked']} manifest files verified, "
          f"Intel DLL {check['intel'].get('sha256', 'MISSING')}")
    for note in check["notes"]:
        print(f"  note: {note}")
    if not check["ok"]:
        for problem in check["problems"]:
            print(f"ERROR: {problem}")
        sys.exit(1)


if __name__ == "__main__":
    main()
