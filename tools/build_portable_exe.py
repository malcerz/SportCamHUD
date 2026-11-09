"""SportCamHUD One-Command Portable EXE Builder.

Automates the complete compilation and packaging pipeline:
1. Icon verification and creation (assets/SportCam.ico with 7 multi-resolution sizes).
2. Nuitka standalone native compilation of SportCamHUD.exe with PySide6 plugin and icon resource embedding.
3. Distribution assembly (dist/SportCamHUD) with vendor-isolated runtime binaries (FFmpeg, NVENC, AMF, Intel, Generic D3D11).
4. Creation of distributable ZIP package (dist/SportCamHUD-<version>-win64-portable.zip).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_step(step_name: str, cmd: list[str] | str, shell: bool = False) -> None:
    print(f"\n=======================================================")
    print(f"[*] STEP: {step_name}")
    print(f"=======================================================")
    if isinstance(cmd, list):
        print("Command:", " ".join(cmd))
    else:
        print("Command:", cmd)
    t0 = time.time()
    res = subprocess.run(cmd, shell=shell, cwd=REPO_ROOT)
    elapsed = time.time() - t0
    if res.returncode != 0:
        print(f"\n[!] ERROR in step '{step_name}' (exit code {res.returncode}) after {elapsed:.1f}s")
        sys.exit(res.returncode)
    print(f"[*] Step '{step_name}' completed successfully in {elapsed:.1f}s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build portable SportCamHUD standalone distribution")
    parser.add_argument("--skip-nuitka", action="store_true", help="Skip Nuitka recompilation and only run assembly/packaging")
    parser.add_argument("--skip-zip", action="store_true", help="Skip creating the distributable ZIP archive")
    args = parser.parse_args()

    t_total_start = time.time()
    print("=== SportCamHUD Portable Builder ===")
    print(f"Repository: {REPO_ROOT}")

    # 1. Verify / Build Icon
    ico_path = REPO_ROOT / "assets" / "SportCam.ico"
    png_source = REPO_ROOT / "assets" / "SportCam_source.png"
    if not ico_path.exists():
        if not png_source.exists():
            print(f"[!] Error: missing icon source at {png_source}")
            return 1
        run_step(
            "Generate Multi-Resolution Icon",
            [sys.executable, "-c", """
from PIL import Image
from pathlib import Path
root = Path(r'''""" + str(REPO_ROOT) + """''')
src = Image.open(root / 'assets' / 'SportCam_source.png')
ico_path = root / 'assets' / 'SportCam.ico'
sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
src.save(ico_path, format='ICO', sizes=sizes)
print('Generated', ico_path)
"""]
        )

    # 2. Run Nuitka Compilation
    if not args.skip_nuitka:
        nuitka_cmd = [
            sys.executable, "-m", "nuitka",
            "--standalone",
            "--enable-plugin=pyside6",
            "--windows-icon-from-ico=assets/SportCam.ico",
            "--windows-console-mode=disable",
            "--output-dir=build/nuitka",
            "--output-filename=SportCamHUD.exe",
            "--assume-yes-for-downloads",
            "--include-package=src",
            "--include-module=telemetry_fit",
            "--include-module=telemetry_gpx",
            "--include-module=TeleMGP",
            "SportCamHUD.py"
        ]
        run_step("Nuitka Standalone Compilation", nuitka_cmd)

    # 3. Assemble Portable Distribution
    run_step("Assemble Distribution Directory", [sys.executable, str(REPO_ROOT / "tools" / "assemble_dist.py")])

    # 4. Create ZIP archive
    if not args.skip_zip:
        run_step("Create Distributable ZIP Package", [sys.executable, str(REPO_ROOT / "tools" / "create_portable_zip.py")])

    total_time = time.time() - t_total_start
    print(f"\n=======================================================")
    print(f"[+] ALL BUILD STEPS COMPLETED IN {total_time:.1f}s ({total_time/60:.2f} min)")
    print(f"[+] Output Directory: {REPO_ROOT / 'dist' / 'SportCamHUD'}")
    print(f"[+] Output ZIP:       {REPO_ROOT / 'dist' / 'SportCamHUD-1.15-win64-portable.zip'}")
    print(f"=======================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
