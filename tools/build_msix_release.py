"""Build a Windows x64 MSIX package for SportCamHUD from a verified git commit (P10.58A).

Reuses ``tools/build_portable_release.py`` to stage the clean application code,
bundled CPython runtime, and pinned native/FFmpeg binaries from git + verified
runtime manifests (no SFX installer, no console window, no private user data).

Usage (local developer test build with temporary dev identity & self-signed cert):
    py -3.14 -B tools/build_msix_release.py --commit HEAD --self-signed-dev

Usage (Partner Center production build with real Partner Center identity):
    py -3.14 -B tools/build_msix_release.py --commit HEAD ^
        --identity-name <PartnerCenterIdentityName> ^
        --publisher "<PartnerCenterPublisherCN>" ^
        --publisher-display-name "<PartnerCenterPublisherDisplayName>" ^
        --version 1.17.5.0
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_portable_release as portable  # noqa: E402
from runtime_dist_check import verify_licenses  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
MSIX_LAUNCHER_CS = REPO / "tools" / "msix_launcher" / "SportCamHUDMsixLauncher.cs"
MANIFEST_WIN32 = REPO / "tools" / "sfx_launcher" / "SportCamHUD.exe.manifest"
APP_ICON = REPO / "assets" / "SportCam.ico"
APPX_TEMPLATE = REPO / "packaging" / "microsoft_store" / "AppxManifest.template.xml"
STORE_ASSETS_DIR = REPO / "packaging" / "microsoft_store" / "Assets"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")

DEFAULT_DEV_IDENTITY_NAME = "SportCamHUD.LocalDev"
DEFAULT_DEV_PUBLISHER = "CN=SportCamHUD-LocalDev-Test"
DEFAULT_DEV_PUBLISHER_DISPLAY = "SportCamHUD Local Dev (Not for Store)"

LICENSE_TREES = (
    ("LICENSE", "LICENSE"),
    ("THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt"),
    ("SOURCE_PROVENANCE_MANIFEST.json", "SOURCE_PROVENANCE_MANIFEST.json"),
    ("licenses", "licenses"),
    ("runtime/amd/licenses", "runtime/amd/licenses"),
    ("runtime/intel/licenses", "runtime/intel/licenses"),
    ("runtime/nvidia/licenses", "runtime/nvidia/licenses"),
    ("runtime/common/licenses", "runtime/common/licenses"),
    ("runtime/generic/redistribution", "runtime/generic/redistribution"),
    ("third_party/gpmf-parser/LICENSE-APACHE", "third_party/gpmf-parser/LICENSE-APACHE"),
    ("third_party/gpmf-parser/LICENSE-MIT", "third_party/gpmf-parser/LICENSE-MIT"),
    ("third_party/gpmf-parser/LICENSE.txt", "third_party/gpmf-parser/LICENSE.txt"),
    ("third_party/ffmpeg-headers/COPYING.LGPLv2.1", "third_party/ffmpeg-headers/COPYING.LGPLv2.1"),
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(8 << 20):
            h.update(chunk)
    return h.hexdigest()


def find_sdk_tool(exe_name: str) -> Path:
    kit_root = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
    if kit_root.is_dir():
        cands = sorted(kit_root.glob(f"10.*/x64/{exe_name}"))
        if cands:
            return cands[-1]
        cands_flat = sorted(kit_root.glob(f"x64/{exe_name}"))
        if cands_flat:
            return cands_flat[-1]
    which = shutil.which(exe_name)
    if which:
        return Path(which)
    raise RuntimeError(f"Windows SDK tool not found: {exe_name}")


def to_four_part_version(app_version: str) -> str:
    parts = [int(p) for p in re.findall(r"\d+", app_version)]
    while len(parts) < 4:
        parts.append(0)
    return ".".join(str(p) for p in parts[:4])


def copy_license_trees(target: Path) -> list[str]:
    copied: list[str] = []
    for src_rel, dst_rel in LICENSE_TREES:
        src = REPO / src_rel
        dst = target / dst_rel
        if src.is_dir():
            for item in sorted(src.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(src)
                    out = dst / rel
                    out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, out)
                    copied.append(out.relative_to(target).as_posix())
        elif src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(dst.relative_to(target).as_posix())
    return copied


def compile_msix_launcher(target: Path) -> Path:
    if not CSC.is_file():
        raise RuntimeError(f".NET Framework csc.exe not found: {CSC}")
    out_exe = target / "SportCamHUD.exe"
    cmd = [
        str(CSC),
        "/nologo",
        "/target:winexe",
        "/platform:x64",
        "/optimize+",
        "/codepage:65001",
        f"/win32icon:{APP_ICON}",
        f"/win32manifest:{MANIFEST_WIN32}",
        "/r:System.Windows.Forms.dll",
        f"/out:{out_exe}",
        str(MSIX_LAUNCHER_CS),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise RuntimeError(f"csc failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")
    return out_exe


def copy_store_assets(target: Path) -> list[str]:
    if not STORE_ASSETS_DIR.is_dir():
        raise RuntimeError(f"Missing Store assets directory: {STORE_ASSETS_DIR}")
    dst_dir = target / "Assets"
    dst_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for p in sorted(STORE_ASSETS_DIR.glob("*.png")):
        if p.name == "StoreListing_300x300.png":
            continue
        shutil.copy2(p, dst_dir / p.name)
        copied.append(f"Assets/{p.name}")
    for required in ("StoreLogo.png", "Square44x44Logo.png", "Square150x150Logo.png", "Wide310x150Logo.png", "LargeTile.png"):
        if not (dst_dir / required).is_file():
            raise RuntimeError(f"Missing required MSIX asset: Assets/{required}")
    return copied


def render_appx_manifest(
    target: Path,
    *,
    identity_name: str,
    publisher: str,
    publisher_display_name: str,
    version_4part: str,
) -> Path:
    raw = APPX_TEMPLATE.read_text(encoding="utf-8")
    rendered = (
        raw.replace("{{IDENTITY_NAME}}", html.escape(identity_name, quote=True))
        .replace("{{PUBLISHER}}", html.escape(publisher, quote=True))
        .replace("{{PUBLISHER_DISPLAY_NAME}}", html.escape(publisher_display_name, quote=False))
        .replace("{{VERSION}}", html.escape(version_4part, quote=True))
    )
    if "{{" in rendered or "}}" in rendered:
        raise RuntimeError("Unresolved placeholder in AppxManifest.xml")
    out = target / "AppxManifest.xml"
    out.write_text(rendered, encoding="utf-8", newline="\n")
    return out


def generate_pri(target: Path, work_dir: Path) -> Path | None:
    try:
        makepri = find_sdk_tool("makepri.exe")
    except RuntimeError:
        return None
    priconfig = work_dir / "priconfig.xml"
    pri_out = target / "resources.pri"
    cmd_cfg = [str(makepri), "createconfig", "/cf", str(priconfig), "/dq", "en-US_pl-PL", "/o"]
    r1 = subprocess.run(cmd_cfg, capture_output=True, text=True, timeout=60)
    if r1.returncode != 0:
        raise RuntimeError(f"makepri createconfig failed ({r1.returncode}): {r1.stdout}\n{r1.stderr}")
    cmd_new = [
        str(makepri),
        "new",
        "/pr",
        str(target),
        "/cf",
        str(priconfig),
        "/mn",
        str(target / "AppxManifest.xml"),
        "/of",
        str(pri_out),
        "/o",
    ]
    r2 = subprocess.run(cmd_new, capture_output=True, text=True, timeout=120)
    if r2.returncode != 0:
        raise RuntimeError(f"makepri new failed ({r2.returncode}): {r2.stdout}\n{r2.stderr}")
    return pri_out


def verify_msix_stage_clean(target: Path) -> None:
    pycache = [p.relative_to(target).as_posix() for p in target.rglob("*") if "__pycache__" in p.parts or p.suffix == ".pyc"]
    if pycache:
        raise RuntimeError(f"Disallowed __pycache__/.pyc in MSIX stage: {pycache[:10]}")
    for forbidden in ("Start_SportCamHUD.cmd",):
        fp = target / forbidden
        if fp.exists():
            fp.unlink()
    try:
        import pefile
        pe = pefile.PE(str(target / "SportCamHUD.exe"), fast_load=True)
        if pe.OPTIONAL_HEADER.Subsystem != 2:
            raise RuntimeError(f"SportCamHUD.exe PE Subsystem={pe.OPTIONAL_HEADER.Subsystem} != 2 (WINDOWS_GUI)")
    except ImportError:
        pass


def create_dev_cert_pfx(publisher: str, out_pfx: Path, password: str) -> str:
    """Create a temporary self-signed code-signing cert in CurrentUser\\My and export to PFX outside repo."""
    out_pfx.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        f"$cert = New-SelfSignedCertificate -Type Custom -Subject '{publisher}' "
        f"-KeyUsage DigitalSignature -FriendlyName 'SportCamHUD Local Dev Test' "
        f"-CertStoreLocation 'Cert:\\CurrentUser\\My' "
        f"-TextExtension @('2.5.29.37={{text}}1.3.6.1.5.5.7.3.3', '2.5.29.19={{text}}'); "
        f"$pwd = ConvertTo-SecureString -String '{password}' -Force -AsPlainText; "
        f"Export-PfxCertificate -Cert $cert -FilePath '{out_pfx}' -Password $pwd | Out-Null; "
        f"Write-Output $cert.Thumbprint"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to create local dev certificate:\n{res.stdout}\n{res.stderr}")
    return res.stdout.strip().splitlines()[-1].strip()


def sign_msix(msix_path: Path, *, pfx: Path | None = None, pfx_password: str = "", thumbprint: str = "") -> None:
    signtool = find_sdk_tool("signtool.exe")
    cmd = [str(signtool), "sign", "/fd", "SHA256"]
    if pfx is not None:
        cmd += ["/f", str(pfx)]
        if pfx_password:
            cmd += ["/p", pfx_password]
    elif thumbprint:
        cmd += ["/sha1", thumbprint]
    else:
        raise ValueError("Either pfx or thumbprint is required for signing")
    cmd.append(str(msix_path))
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        raise RuntimeError(f"signtool failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")


def build_msix(
    *,
    commit: str,
    out_dir: Path,
    identity_name: str,
    publisher: str,
    publisher_display_name: str,
    version_override: str | None = None,
    with_python: bool = True,
    use_makepri: bool = True,
    pfx: Path | None = None,
    pfx_password: str = "",
    cert_thumbprint: str = "",
    self_signed_dev: bool = False,
    dev_pfx_out: Path | None = None,
) -> dict[str, Any]:
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RuntimeError(f"SAFETY STOP: out_dir {out_dir} exists and is not empty")
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / "stage"
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)

    stage_info = portable.build(commit, stage, with_python=with_python)
    app_version = stage_info["app_version"]
    version_4part = version_override or to_four_part_version(app_version)

    licenses_copied = copy_license_trees(stage)
    launcher_exe = compile_msix_launcher(stage)
    assets_copied = copy_store_assets(stage)
    render_appx_manifest(
        stage,
        identity_name=identity_name,
        publisher=publisher,
        publisher_display_name=publisher_display_name,
        version_4part=version_4part,
    )
    verify_msix_stage_clean(stage)
    lic_problems = verify_licenses(stage, require_python_license=with_python)
    if lic_problems:
        raise RuntimeError("MSIX license compliance gate failed:\n" + "\n".join(lic_problems))

    pri_path = generate_pri(stage, work) if use_makepri else None

    # Inventory the finished stage, including the GUI launcher and PRI.
    inventory = stage / "portable_manifest.json"
    manifest = json.loads(inventory.read_text(encoding="utf-8"))
    files = [
        {"path": f.relative_to(stage).as_posix(), "size": f.stat().st_size,
         "sha256": sha256_file(f)}
        for f in sorted(stage.rglob("*")) if f.is_file() and f != inventory
    ]
    manifest.update(files=files, file_count=len(files) + 1,
                    total_bytes=sum(f["size"] for f in files))
    manifest["key_sha256"].pop("Start_SportCamHUD.cmd", None)
    inventory.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    msix_name = f"SportCamHUD-{version_4part}-x64.msix"
    msix_path = out_dir / msix_name
    makeappx = find_sdk_tool("makeappx.exe")
    res = subprocess.run(
        [str(makeappx), "pack", "/d", str(stage), "/p", str(msix_path), "/o"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if res.returncode != 0:
        raise RuntimeError(f"makeappx pack failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")

    signed_with: str | None = None
    dev_thumbprint: str | None = None
    if self_signed_dev:
        pfx_path = dev_pfx_out or (work / "SportCamHUD_LocalDev_Temp.pfx")
        pw = "SportCamHUD-Dev-Temp"
        dev_thumbprint = create_dev_cert_pfx(publisher, pfx_path, pw)
        sign_msix(msix_path, pfx=pfx_path, pfx_password=pw)
        signed_with = f"self-signed-dev:{dev_thumbprint}"
    elif pfx is not None or cert_thumbprint:
        sign_msix(msix_path, pfx=pfx, pfx_password=pfx_password, thumbprint=cert_thumbprint)
        signed_with = f"thumbprint:{cert_thumbprint}" if cert_thumbprint else f"pfx:{pfx.name}"

    msix_sha = sha256_file(msix_path)
    msix_size = msix_path.stat().st_size
    (out_dir / f"{msix_name}.sha256").write_text(f"{msix_sha}  {msix_name}\n", encoding="utf-8", newline="\n")

    info = {
        "msix": msix_name,
        "msix_path": str(msix_path),
        "msix_size": msix_size,
        "msix_sha256": msix_sha,
        "app_version": app_version,
        "msix_version": version_4part,
        "source_commit": stage_info["commit"],
        "identity_name": identity_name,
        "publisher": publisher,
        "publisher_display_name": publisher_display_name,
        "launcher_exe": launcher_exe.name,
        "pri_generated": pri_path is not None and pri_path.is_file(),
        "assets_count": len(assets_copied),
        "licenses_copied_count": len(licenses_copied),
        "signed": signed_with,
        "dev_cert_thumbprint": dev_thumbprint,
        "built_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (out_dir / "msix_build_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description="Build SportCamHUD Windows x64 MSIX package")
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--identity-name", default=DEFAULT_DEV_IDENTITY_NAME)
    ap.add_argument("--publisher", default=DEFAULT_DEV_PUBLISHER)
    ap.add_argument("--publisher-display-name", default=DEFAULT_DEV_PUBLISHER_DISPLAY)
    ap.add_argument("--version", default=None, help="4-part MSIX version (default: <APP_VERSION>.0)")
    ap.add_argument("--no-python", action="store_true")
    ap.add_argument("--no-pri", action="store_true")
    ap.add_argument("--pfx", type=Path, default=None)
    ap.add_argument("--pfx-password", default="")
    ap.add_argument("--cert-thumbprint", default="")
    ap.add_argument("--self-signed-dev", action="store_true", help="Sign with temporary local self-signed dev cert")
    ap.add_argument("--dev-pfx-out", type=Path, default=None)
    args = ap.parse_args()

    out_dir = args.out_dir
    if out_dir is None:
        short = portable.git("rev-parse", "--short", args.commit).decode().strip()
        out_dir = REPO / "dist" / f"msix-{short}"

    info = build_msix(
        commit=args.commit,
        out_dir=out_dir.resolve(),
        identity_name=args.identity_name,
        publisher=args.publisher,
        publisher_display_name=args.publisher_display_name,
        version_override=args.version,
        with_python=not args.no_python,
        use_makepri=not args.no_pri,
        pfx=args.pfx,
        pfx_password=args.pfx_password,
        cert_thumbprint=args.cert_thumbprint,
        self_signed_dev=args.self_signed_dev,
        dev_pfx_out=args.dev_pfx_out,
    )
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
