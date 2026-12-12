"""Build the single-file SportCamHUD Windows x64 EXE from a verified portable ZIP (P10.54A).

The EXE is: [.NET Framework 4.x launcher stub][portable ZIP, byte-for-byte][trailer].
The ZIP is not repacked, so the payload SHA-256 equals the published portable ZIP SHA-256.
Nothing is rebuilt: Python runtime, DLLs and telemetry parsers come unchanged from the ZIP.

Usage:
    python tools/build_sfx_exe.py --zip <portable.zip> --sha256-file <portable.zip.sha256> \
        --out-dir <dir> [--name SportCamHUD-1.18.0-win64.exe]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LAUNCHER_DIR = REPO_ROOT / "tools" / "sfx_launcher"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
MAGIC = b"SCHUD-SFX-PAYLD1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime_dist_check import REQUIRED_LICENSE_FILES, verify_release_assets  # noqa: E402


def verify_zip_licenses(zf: zipfile.ZipFile, names: list[str]) -> list[str]:
    """Verify that the input portable ZIP contains all required GPL/third-party license files."""
    name_set = set(names)
    problems: list[str] = []
    for rel in REQUIRED_LICENSE_FILES:
        member = f"SportCamHUD/{rel}"
        if member not in name_set:
            problems.append(f"missing {member}")
    if "SportCamHUD/LICENSE" in name_set:
        lic_txt = zf.read("SportCamHUD/LICENSE").decode("utf-8", errors="replace")
        if "GNU GENERAL PUBLIC LICENSE" not in lic_txt or "Version 3, 29 June 2007" not in lic_txt:
            problems.append("SportCamHUD/LICENSE does not contain GNU GPL v3")
    if "SportCamHUD/THIRD_PARTY_NOTICES.txt" in name_set:
        ntxt = zf.read("SportCamHUD/THIRD_PARTY_NOTICES.txt").decode("utf-8", errors="replace")
        if "GPL-3.0-or-later" not in ntxt or "Corresponding Source" not in ntxt:
            problems.append("SportCamHUD/THIRD_PARTY_NOTICES.txt missing GPL-3.0-or-later or Corresponding Source")
    has_python = any(n.startswith("SportCamHUD/python/") for n in names)
    if has_python and "SportCamHUD/python/LICENSE.txt" not in name_set:
        problems.append("missing SportCamHUD/python/LICENSE.txt")
    return problems


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True, type=Path)
    ap.add_argument("--sha256-file", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--name", default="SportCamHUD-1.18.0-win64.exe")
    ap.add_argument("--file-version", default="1.18.0.0")
    ap.add_argument(
        "--allow-internal-test",
        action="store_true",
        help="Required to wrap an INTERNAL TEST ONLY portable ZIP; never for public GitHub Releases",
    )
    args = ap.parse_args()

    expected = args.sha256_file.read_text(encoding="utf-8").split()[0].lower()
    payload_sha = sha256_file(args.zip)
    if payload_sha != expected:
        print(f"[!] ZIP SHA-256 mismatch: {payload_sha} != {expected}")
        return 1
    print(f"[*] payload sha256 OK {payload_sha} ({args.zip.stat().st_size} B)")

    with zipfile.ZipFile(args.zip) as z:
        bad = z.testzip()
        if bad:
            print(f"[!] ZIP CRC error in {bad}")
            return 1
        manifest = json.loads(z.read("SportCamHUD/portable_manifest.json"))
        meta = json.loads(z.read("SportCamHUD/build_meta.json"))
        names = [n for n in z.namelist() if not n.endswith("/")]
        lic_problems = verify_zip_licenses(z, names)
        sizes = {n.removeprefix("SportCamHUD/"): z.getinfo(n).file_size
                 for n in names if n.startswith("SportCamHUD/")}
        lic_problems += verify_release_assets(sizes, lambda name: z.read(f"SportCamHUD/{name}"))
        if lic_problems:
            print("[!] License compliance check failed for input portable ZIP:")
            for p in lic_problems:
                print(f"    - {p}")
            return 1
    is_internal_test = bool(manifest.get("internal_test_only"))
    if is_internal_test and not args.allow_internal_test:
        print("[!] Refusing to build SFX from INTERNAL TEST ONLY ZIP without --allow-internal-test")
        return 1
    app_version = manifest["app_version"]
    commit_full = manifest["source_commit"]
    commit = meta["commit"]
    if not commit_full.startswith(commit):
        print(f"[!] commit mismatch manifest={commit_full} build_meta={commit}")
        return 1
    if not all(n.startswith("SportCamHUD/") for n in names):
        print("[!] ZIP entries outside SportCamHUD/")
        return 1
    build_id = f"{app_version}-{commit}-{payload_sha[:16]}"
    if is_internal_test:
        product_version = f"{app_version} (INTERNAL TEST ONLY, commit {commit})"
        print("[*] WARNING: INTERNAL TEST ONLY build — DO NOT PUBLISH PUBLICLY")
    else:
        product_version = f"{app_version} (portable P10.54, commit {commit})"
    print(f"[*] app_version={app_version} commit={commit_full} build_id={build_id} entries={len(names)}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    work = args.out_dir / "build"
    work.mkdir(exist_ok=True)
    build_info = work / "BuildInfo.cs"
    build_info.write_text(
        "// Generated by tools/build_sfx_exe.py - do not edit.\n"
        "static class BuildInfo\n{\n"
        f'    public const string AppVersion = "{app_version}";\n'
        f'    public const string SourceCommit = "{commit_full}";\n'
        f'    public const string BuildId = "{build_id}";\n'
        f'    public const string PayloadSha256 = "{payload_sha}";\n'
        f'    public const string FileVersion = "{args.file_version}";\n'
        f'    public const string ProductVersion = "{product_version}";\n'
        "}\n",
        encoding="utf-8",
    )

    # Same file name as the final EXE so the VERSIONINFO OriginalFilename/InternalName match it.
    stub = work / args.name
    cmd = [
        str(CSC), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
        f"/win32icon:{REPO_ROOT / 'assets' / 'SportCam.ico'}",
        f"/win32manifest:{LAUNCHER_DIR / 'SportCamHUD.exe.manifest'}",
        "/r:System.IO.Compression.dll", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
        "/r:System.Web.Extensions.dll",
        f"/out:{stub}",
        str(LAUNCHER_DIR / "SportCamHUDLauncher.cs"), str(build_info),
    ]
    print("[*] " + " ".join(cmd))
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    print(res.stdout + res.stderr)
    if res.returncode != 0:
        print(f"[!] csc failed rc={res.returncode}")
        return res.returncode

    out = args.out_dir / args.name
    payload_len = args.zip.stat().st_size
    with out.open("wb") as dst:
        dst.write(stub.read_bytes())
        with args.zip.open("rb") as src:
            for chunk in iter(lambda: src.read(8 << 20), b""):
                dst.write(chunk)
        dst.write(struct.pack("<q", payload_len) + MAGIC)
    exe_sha = sha256_file(out)
    (args.out_dir / (args.name + ".sha256")).write_text(f"{exe_sha}  {args.name}\n", encoding="utf-8", newline="\n")
    info = {
        "exe": args.name,
        "exe_size": out.stat().st_size,
        "exe_sha256": exe_sha,
        "stub_size": stub.stat().st_size,
        "stub_sha256": sha256_file(stub),
        "payload_name": args.zip.name,
        "payload_size": payload_len,
        "payload_sha256": payload_sha,
        "build_id": build_id,
        "app_version": app_version,
        "source_commit": commit_full,
        "file_version": args.file_version,
        "product_version": product_version,
        "mechanism": ".NET Framework 4.x launcher stub + stored portable ZIP payload + trailer; one-time extraction to %LOCALAPPDATA%\\Programs\\SportCamHUD",
        "internal_test_only": is_internal_test,
        "public_release_allowed": not is_internal_test,
        "built_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if is_internal_test:
        info["internal_test_notice"] = manifest.get(
            "internal_test_notice",
            "INTERNAL TEST ONLY — DO NOT PUBLISH PUBLICLY",
        )
    (args.out_dir / "sfx_build_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
