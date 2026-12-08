"""Provision the non-git runtime binaries of a checkout, SHA-256 verified.

Git holds sources and manifests (no DLL is tracked; *.dll is ignored):
  runtime/runtime_manifest.json                       common + vendor + Generic native runtime (size/SHA-256)
  runtime/generic/ffmpeg_runtime_manifest.json        FFmpeg 9.0.1 NVENC 13.1 DLLs of Generic D3D11 (default)
  runtime/generic/ffmpeg_runtime_pascal_manifest.json FFmpeg 9.0.1 NVENC 13.0 DLLs (Pascal / driver < 610)
plus PINNED_EXTRA below (repo-root files: libmpv, graphic assets).

For every listed file that is missing the script, in this order:
  1. verifies a file already in place (never overwrites a different working file, except the NVIDIA
     Native DLL pin which is replaced from its release when stale - historic behaviour);
  2. copies it from --from SOURCE (another installation or an unpacked release with the same layout);
  3. extracts it from the pinned GitHub Release package named by ``download_url`` - from a local mirror
     of release assets (--release-dir) or from GitHub (private repository: GH_TOKEN or the Git
     credential helper). Packages are zips with ``manifest.json`` listing size/SHA-256 of every member
     (``sportcamhud_runtime_package_v1``, written by tools/make_runtime_release.py) or the single-file
     NVIDIA format. Every byte is checked against the repository pin before it is written.

GitHub Releases are the durable source. GitHub Actions artifacts expire (retention-days: 90 in
build-pascal-ffmpeg-nvenc13.yml), so the Actions download of the Pascal FFmpeg runtime is used only when
--pascal-gh-run is given explicitly.

An entry with ``provided_by`` is satisfied by the identical file at that runtime path (the Intel FFmpeg
DLLs live in runtime/generic/bin in the working tree).

Reproducing binaries without an existing installation:
    * Intel Native DLL:   python tools/build_intel_native.py --fetch --verify --install
    * Pascal FFmpeg DLLs: python tools/build_generic_ffmpeg_nvenc13.py --fetch --build --verify --install

Usage:
    python tools/provision_runtime.py [--from C:\\path\\to\\SportCamHUD] [--release-dir DIR]
        [--vendors common,amd,intel,nvidia,generic,generic_pascal,app] [--check] [--no-download]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

NVIDIA_DLL = "nvidia/bin/telem_nvenc_native.dll"

ROOT = Path(__file__).resolve().parent.parent
GH_REPO = "malcerz/SportCamHUD"
RELEASE_PREFIX = f"https://github.com/{GH_REPO}/releases/download/"
DEFAULT_PASCAL_GH_REPO = GH_REPO
DEFAULT_PASCAL_GH_BRANCH = "fix/p10-38-p400-nvenc13"
DEFAULT_PASCAL_GH_WORKFLOW = "build-pascal-ffmpeg-nvenc13.yml"
DEFAULT_PASCAL_GH_ARTIFACT = "ffmpeg-9.0.1-nvenc13-pascal-win64"
PACKAGE_SCHEMA = "sportcamhud_runtime_package_v1"
RUNTIME_RELEASE_TAG = "runtime-p10-48"
VENDORS = ("common", "amd", "intel", "nvidia", "generic")

# Repo-root runtime files that are not part of runtime/runtime_manifest.json.
# libmpv-2.dll: GUI preview player (download_mpv.py fetches mpv-dev builds; this pins the validated build).
# wzor/rower_ico.png: bicycle icon of the lean (tilt) HUD indicator (src/indicators/lean.py).
PINNED_EXTRA = [
    {"path": "libmpv-2.dll", "vendor": "app", "size": 119725568,
     "sha256": "7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1",
     "download_url": f"{RELEASE_PREFIX}{RUNTIME_RELEASE_TAG}/sportcamhud-runtime-app-win-x64.zip"},
    {"path": "wzor/rower_ico.png", "vendor": "app", "size": 5009,
     "sha256": "5df0fc1fd26bea117d03ea8835a64a8147ec91df81f0567772c3b4e9eb75d488",
     "download_url": f"{RELEASE_PREFIX}{RUNTIME_RELEASE_TAG}/sportcamhud-runtime-app-win-x64.zip"},
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _host_needs_pascal_ffmpeg() -> bool:
    """Return True when the local machine has an NVIDIA Pascal GPU or driver < 610."""
    try:
        startupinfo = None
        if sys.platform == "win32":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,compute_cap,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5, startupinfo=startupinfo,
        )
        if res.returncode != 0:
            return False
        for line in res.stdout.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 2:
                continue
            name = parts[0]
            cap_m = re.fullmatch(r"(\d+)\.(\d+)", parts[1]) if len(parts) >= 2 else None
            drv_m = re.match(r"(\d+)", parts[2]) if len(parts) >= 3 else None
            if cap_m and int(cap_m.group(1)) <= 6:
                return True
            if re.search(r"\b(P400|P600|P620|P1000|P2000|P4000|P5000|P6000|GP10\d|GTX\s*10\d\d)\b", name, re.I):
                return True
            if drv_m and int(drv_m.group(1)) < 610:
                return True
    except Exception:
        return False
    return False


def matches(path: Path, entry: dict) -> bool:
    return (path.is_file() and path.stat().st_size == entry["size"]
            and sha256(path) == entry["sha256"])


def verify_nvidia_package(package, entry: dict) -> bytes:
    name = Path(entry.get("path") or NVIDIA_DLL).name
    with zipfile.ZipFile(package) as archive:
        if (sorted(archive.namelist()) != sorted([name, "manifest.json"])
                or archive.getinfo(name).file_size != entry["size"]
                or archive.getinfo("manifest.json").file_size > 4096):
            raise ValueError("Invalid NVIDIA DLL package layout or size")
        manifest = json.loads(archive.read("manifest.json"))
        expected = {key: entry[key] for key in ("size", "sha256", "source_commit") if key in entry}
        if not isinstance(manifest, dict) or manifest.get("file") != name or any(
                manifest.get(key) != value for key, value in expected.items()):
            raise ValueError("NVIDIA package manifest does not match the repository pin")
        dll = archive.read(name)
    if len(dll) != entry["size"] or hashlib.sha256(dll).hexdigest() != entry["sha256"]:
        raise ValueError("NVIDIA DLL SHA-256/size mismatch")
    return dll


def package_member(entry: dict) -> str:
    """Name of the entry inside a runtime package: its repository-relative path."""
    return entry.get("package_member") or entry["path"]


def extract_from_package(package, entry: dict) -> bytes:
    """Bytes of ``entry`` from a runtime release package, verified against the repository pin."""
    with zipfile.ZipFile(package) as archive:
        names = archive.namelist()
        if "manifest.json" not in names or archive.getinfo("manifest.json").file_size > (1 << 16):
            raise ValueError("runtime package has no (or an oversized) manifest.json")
        manifest = json.loads(archive.read("manifest.json"))
        if isinstance(manifest, dict) and "file" in manifest:
            return verify_nvidia_package(package, entry)
        if not isinstance(manifest, dict) or manifest.get("schema") != PACKAGE_SCHEMA:
            raise ValueError("unknown runtime package schema")
        files = manifest.get("files") or {}
        if sorted(names) != sorted([*files, "manifest.json"]):
            raise ValueError("runtime package members differ from its manifest")
        member = package_member(entry)
        meta = files.get(member)
        if meta is None:
            raise ValueError(f"{member} is not in the runtime package")
        if meta.get("size") != entry["size"] or meta.get("sha256") != entry["sha256"]:
            raise ValueError(f"runtime package pin for {member} differs from the repository manifest")
        if archive.getinfo(member).file_size != entry["size"]:
            raise ValueError(f"runtime package member {member} has the wrong size")
        data = archive.read(member)
    if len(data) != entry["size"] or _sha256_bytes(data) != entry["sha256"]:
        raise ValueError(f"SHA-256/size mismatch for {member} in the runtime package")
    return data


def github_token(repo: str = GH_REPO) -> str:
    if token := os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        return token
    try:
        result = subprocess.run(
            ["git", "credential", "fill"],
            input=f"protocol=https\nhost=github.com\npath={repo}.git\n\n",
            capture_output=True, text=True, check=True, timeout=15,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
        )
        for line in result.stdout.splitlines():
            if line.startswith("password=") and line[9:]:
                return line[9:]
    except (OSError, subprocess.SubprocessError):
        pass
    raise ValueError("GitHub access required to download the pinned runtime "
                     "(use GH_TOKEN, the Git credential helper, --from or --release-dir)")


def _split_release_url(url: str) -> tuple[str, str]:
    if not url.startswith(RELEASE_PREFIX):
        raise ValueError(f"Invalid release URL: {url}")
    parts = url[len(RELEASE_PREFIX):].split("/")
    if len(parts) != 2 or not all(parts):
        raise ValueError(f"Invalid release URL: {url}")
    return parts[0], parts[1]


def download_release_asset(url: str, limit: int) -> bytes:
    """Download one asset of a GitHub release (authenticated API when token available, or anonymous public URL)."""
    tag, name = _split_release_url(url)
    try:
        token = github_token()
    except ValueError:
        token = ""
    if token:
        api = f"https://api.github.com/repos/{GH_REPO}/releases"
        metadata = urllib.request.Request(f"{api}/tags/{tag}", headers={"Accept": "application/vnd.github+json"})
        metadata.add_unredirected_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(metadata, timeout=30) as response:
            assets = json.load(response)["assets"]
        asset = next((a for a in assets if a["name"] == name and a["state"] == "uploaded"), None)
        if asset is None:
            raise ValueError(f"{name} missing from GitHub release {tag}")
        if not 0 < asset["size"] <= limit:
            raise ValueError(f"{name} exceeds the expected size")
        request = urllib.request.Request(f"{api}/assets/{int(asset['id'])}", headers={"Accept": "application/octet-stream"})
        request.add_unredirected_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(request, timeout=600) as response:
            package = response.read(limit + 1)
        if len(package) != asset["size"]:
            raise ValueError(f"{name} download size differs from GitHub asset metadata")
        return package

    request = urllib.request.Request(url, headers={"User-Agent": "SportCamHUD-provision"})
    with urllib.request.urlopen(request, timeout=600) as response:
        package = response.read(limit + 1)
    if len(package) > limit or not package:
        raise ValueError(f"{name} anonymous download size invalid")
    return package


def download_nvidia_package(entry: dict) -> bytes:
    return download_release_asset(entry["download_url"], entry["size"] + 65536)


class PackageSource:
    """Release packages by URL: from a local mirror directory or GitHub, each fetched once per run."""

    def __init__(self, release_dir: Path | None, allow_download: bool, all_entries: list[dict]):
        self.release_dir = release_dir
        self.allow_download = allow_download
        self._cache: dict[str, bytes] = {}
        self._limits: dict[str, int] = {}
        for e in all_entries:
            if e.get("download_url"):
                self._limits[e["download_url"]] = self._limits.get(e["download_url"], 1 << 20) + e["size"]

    def available(self, entry: dict) -> bool:
        return bool(entry.get("download_url")) and (self.release_dir is not None or self.allow_download)

    def get(self, url: str) -> bytes:
        if url not in self._cache:
            _, name = _split_release_url(url)
            if self.release_dir is not None:
                path = self.release_dir / name
                if not path.is_file():
                    raise ValueError(f"{name} not in --release-dir {self.release_dir}")
                if path.stat().st_size > self._limits.get(url, 1 << 20):
                    raise ValueError(f"{name} exceeds the expected size")
                self._cache[url] = path.read_bytes()
            elif self.allow_download:
                self._cache[url] = download_release_asset(url, self._limits.get(url, 1 << 20))
            else:
                raise ValueError("downloads disabled")
        return self._cache[url]


def _write_atomic(dst: Path, data: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".provision-") as tmp:
        staged = Path(tmp) / dst.name
        staged.write_bytes(data)
        staged.replace(dst)


def provision_from_package(entry: dict, dst: Path, packages: PackageSource) -> str:
    data = extract_from_package(io.BytesIO(packages.get(entry["download_url"])), entry)
    _write_atomic(dst, data)
    return "downloaded" if packages.release_dir is None else "extracted"


def provision_nvidia(entry: dict, dst: Path, packages: PackageSource | None = None) -> str:
    if matches(dst, entry):
        return "ok"
    if packages is not None:
        return provision_from_package(entry, dst, packages)
    dll = verify_nvidia_package(io.BytesIO(download_nvidia_package(entry)), entry)
    _write_atomic(dst, dll)
    return "downloaded"


def entries() -> list[dict]:
    out = []
    manifest = json.loads((ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    for vendor in VENDORS:
        for e in manifest.get(vendor, []):
            out.append({**e, "path": "runtime/" + e["path"], "vendor": vendor,
                        "required": e.get("required", True),
                        "provided_by": "runtime/" + e["provided_by"] if e.get("provided_by") else None})
    generic = json.loads((ROOT / "runtime" / "generic" / "ffmpeg_runtime_manifest.json").read_text(encoding="utf-8"))
    for name, e in generic["files"].items():
        out.append({"path": "runtime/generic/bin/" + name, "vendor": "generic", "size": e["size"],
                    "sha256": e["sha256"], "required": True,
                    **({"download_url": generic["download_url"]} if generic.get("download_url") else {})})
    pascal_manifest = ROOT / "runtime" / "generic" / "ffmpeg_runtime_pascal_manifest.json"
    if pascal_manifest.is_file():
        gp = json.loads(pascal_manifest.read_text(encoding="utf-8"))
        for name, e in gp["files"].items():
            out.append({"path": "runtime/generic/bin_pascal/" + name, "vendor": "generic_pascal",
                        "size": e["size"], "sha256": e["sha256"], "required": False,
                        **({"download_url": gp["download_url"]} if gp.get("download_url") else {})})
    out.extend(dict(e, required=True) for e in PINNED_EXTRA)
    # entries satisfied by another runtime path come last, after that path has been provisioned
    return sorted(out, key=lambda e: bool(e.get("provided_by")))


def _copy_from_zip(zf: zipfile.ZipFile, rel_path: str, dst: Path, size: int | None, expected_sha: str) -> str:
    name = Path(rel_path).name
    names = zf.namelist()
    candidates = [rel_path, f"dist/bin/{name}", f"bin/{name}", name]
    member = next((c for c in candidates if c in names), None)
    if member is None:
        member = next((m for m in names if m.endswith((f"/dist/bin/{name}", f"/bin/{name}"))), None)
    if member is None:
        return f"MISSING in zip ({rel_path})"
    data = zf.read(member)
    if (size and len(data) != size) or _sha256_bytes(data) != expected_sha:
        return f"REFUSED: {member} in zip does not match the manifest"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return "copied"


def _copy_from_dir(source: Path, rel_path: str, dst: Path, size: int | None, expected_sha: str,
                   extra_subdirs: tuple[str, ...] = ()) -> str:
    name = Path(rel_path).name
    candidates = [source / rel_path] + [source / sub / name for sub in extra_subdirs]
    src = next((c for c in candidates if c.exists()), candidates[0])
    if not src.exists():
        return f"MISSING in source ({src})"
    if (size and src.stat().st_size != size) or sha256(src) != expected_sha:
        return f"REFUSED: {src} does not match the manifest"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return "copied"


def _download_pascal_from_url(url: str, tmp_dir: Path) -> Path:
    dst = tmp_dir / "pascal_runtime.zip"
    part = dst.with_suffix(".zip.part")
    print(f"[provision] downloading Pascal runtime from {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "SportCamHUD-provision"})
    with urllib.request.urlopen(req, timeout=180) as resp, open(part, "wb") as f:
        shutil.copyfileobj(resp, f, 1 << 20)
    part.replace(dst)
    return dst


def _download_pascal_from_gh_actions(
    repo: str,
    branch: str,
    workflow: str,
    artifact_name: str,
    run_id: str | None,
    tmp_dir: Path,
) -> Path:
    """Fallback only: Actions artifacts expire (retention-days: 90); the release package is the durable source."""
    gh = shutil.which("gh")
    if gh:
        target_run = run_id
        if not target_run or target_run == "latest":
            cmd = [
                gh, "run", "list", "-R", repo, "--workflow", workflow,
                "--status", "success", "--limit", "10",
                "--json", "databaseId,headBranch,headSha,createdAt",
            ]
            if branch:
                cmd.extend(["--branch", branch])
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if res.returncode != 0:
                raise RuntimeError(f"gh run list failed: {res.stderr.strip() or res.stdout.strip()}")
            runs = json.loads(res.stdout or "[]")
            if not runs:
                raise RuntimeError(
                    f"No successful GitHub Actions runs found for {repo} workflow={workflow} branch={branch}"
                )
            target_run = str(runs[0]["databaseId"])
            print(
                f"[provision] found GitHub Actions run {target_run} "
                f"(branch={runs[0].get('headBranch')}, sha={str(runs[0].get('headSha', ''))[:8]})",
                flush=True,
            )
        dl_dir = tmp_dir / "gh_artifact"
        dl_dir.mkdir(parents=True, exist_ok=True)
        dl_cmd = [gh, "run", "download", target_run, "-R", repo, "-n", artifact_name, "-D", str(dl_dir)]
        res = subprocess.run(dl_cmd, capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            raise RuntimeError(f"gh run download failed: {res.stderr.strip() or res.stdout.strip()}")
        zips = sorted(dl_dir.glob("*.zip"))
        if len(zips) == 1 and not (dl_dir / "dist" / "bin" / "avcodec-63.dll").is_file():
            return zips[0]
        return dl_dir

    token = github_token(repo)
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "SportCamHUD-provision",
    }
    target_run = run_id
    if not target_run or target_run == "latest":
        q = f"status=success&per_page=5" + (f"&branch={branch}" if branch else "")
        runs_url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?{q}"
        req = urllib.request.Request(runs_url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            runs = json.loads(r.read().decode("utf-8")).get("workflow_runs", [])
        if not runs:
            raise RuntimeError(f"No successful runs for {repo}/{workflow} branch={branch}")
        target_run = str(runs[0]["id"])
    arts_url = f"https://api.github.com/repos/{repo}/actions/runs/{target_run}/artifacts"
    with urllib.request.urlopen(urllib.request.Request(arts_url, headers=headers), timeout=30) as r:
        arts = json.loads(r.read().decode("utf-8")).get("artifacts", [])
    art = next((a for a in arts if a.get("name") == artifact_name and not a.get("expired")), None)
    if art is None:
        raise RuntimeError(f"Artifact '{artifact_name}' not found (or expired) in run {target_run}")
    zip_dst = tmp_dir / f"{artifact_name}.zip"
    download_headers = {key: value for key, value in headers.items() if key != "Authorization"}
    request = urllib.request.Request(art["archive_download_url"], headers=download_headers)
    # GitHub redirects to signed storage, which must not receive the API token.
    request.add_unredirected_header("Authorization", headers["Authorization"])
    with urllib.request.urlopen(request, timeout=300) as r, open(zip_dst, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    return zip_dst


def _has_pascal_source(path: Path | None) -> bool:
    if path is None or not path.exists():
        return False
    if path.is_file() and path.suffix.lower() == ".zip":
        return True
    return any(
        (path / sub / "avcodec-63.dll").is_file()
        for sub in ("runtime/generic/bin_pascal", "dist/bin", "bin", "")
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="source", help="installation directory (or .zip for generic_pascal) with the same layout")
    ap.add_argument("--pascal-from", dest="pascal_source",
                    help="optional separate directory or .zip package for runtime/generic/bin_pascal")
    ap.add_argument("--release-dir", default="",
                    help="local directory with the GitHub release assets named by download_url (offline mirror)")
    ap.add_argument("--pascal-url", default="", help="optional URL to a Pascal FFmpeg NVENC 13.0 .zip package")
    ap.add_argument("--pascal-gh-run", default="",
                    help="GitHub Actions run ID (or 'latest') - fallback for the Pascal FFmpeg artifact, which "
                         "expires after 90 days; by default the GitHub release package is used")
    ap.add_argument("--pascal-gh-repo", default=DEFAULT_PASCAL_GH_REPO)
    ap.add_argument("--pascal-gh-branch", default=DEFAULT_PASCAL_GH_BRANCH)
    ap.add_argument("--pascal-gh-workflow", default=DEFAULT_PASCAL_GH_WORKFLOW)
    ap.add_argument("--pascal-gh-artifact", default=DEFAULT_PASCAL_GH_ARTIFACT)
    ap.add_argument("--no-download", action="store_true",
                    help="never contact GitHub (local sources and --release-dir only)")
    ap.add_argument("--vendors", default="common,amd,generic,app",
                    help="comma list of common, amd, intel, nvidia, generic, generic_pascal, app")
    ap.add_argument("--check", action="store_true", help="only verify, copy nothing")
    args = ap.parse_args()
    wanted = {v.strip() for v in args.vendors.split(",") if v.strip()}
    pascal_needed = ("generic_pascal" in wanted) or ("generic" in wanted and _host_needs_pascal_ffmpeg())
    if pascal_needed:
        wanted.add("generic_pascal")
    source = Path(args.source) if args.source else None
    pascal_source = Path(args.pascal_source) if args.pascal_source else (source if _has_pascal_source(source) else None)

    all_entries = entries()
    packages = PackageSource(Path(args.release_dir).resolve() if args.release_dir else None,
                             not args.no_download, all_entries)
    pascal_missing = any(
        e["vendor"] == "generic_pascal" and not (ROOT / e["path"]).exists()
        for e in all_entries
        if e["vendor"] in wanted
    )

    tmp_download_dir: Path | None = None
    try:
        if (not args.check and pascal_missing and pascal_source is None and not args.no_download
                and (args.pascal_url or args.pascal_gh_run)):
            tmp_download_dir = Path(tempfile.mkdtemp(prefix="sportcam_pascal_dl_"))
            try:
                if args.pascal_url:
                    pascal_source = _download_pascal_from_url(args.pascal_url, tmp_download_dir)
                else:
                    pascal_source = _download_pascal_from_gh_actions(
                        repo=args.pascal_gh_repo,
                        branch=args.pascal_gh_branch,
                        workflow=args.pascal_gh_workflow,
                        artifact_name=args.pascal_gh_artifact,
                        run_id=args.pascal_gh_run,
                        tmp_dir=tmp_download_dir,
                    )
            except Exception as exc:
                print(f"[provision] WARNING: download of generic_pascal failed: {exc}", flush=True)

        failures = 0
        for e in all_entries:
            if e["vendor"] not in wanted:
                continue
            is_required = e["required"] or (e["vendor"] == "generic_pascal" and pascal_needed)
            dst = ROOT / e["path"]
            if (e["vendor"] == "nvidia" and dst.exists() and not args.check and packages.available(e)
                    and not matches(dst, e)):
                # historic behaviour: a stale NVIDIA Native DLL is replaced by its pinned release build
                try:
                    state = provision_nvidia(e, dst, packages)
                except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError) as exc:
                    state = f"REFUSED: {exc}"
            else:
                state = "ok"
                if not dst.exists() and e.get("provided_by") and (ROOT / e["provided_by"]).exists():
                    dst = ROOT / e["provided_by"]                     # same file at the shared location
                if not dst.exists():
                    src_root = pascal_source if e["vendor"] == "generic_pascal" else source
                    if args.check:
                        state = "MISSING"
                    elif src_root is None:
                        state = "MISSING (no --from)"
                    elif src_root.is_file() and src_root.suffix.lower() == ".zip":
                        with zipfile.ZipFile(src_root) as zf:
                            state = _copy_from_zip(zf, e["path"], dst, e["size"], e["sha256"])
                    else:
                        extra = ("dist/bin", "bin", "") if e["vendor"] == "generic_pascal" else ()
                        state = _copy_from_dir(src_root, e["path"], dst, e["size"], e["sha256"], extra_subdirs=extra)
                    if state != "copied" and packages.available(e):
                        try:
                            state = provision_from_package(e, dst, packages)
                        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError) as exc:
                            state = f"{state}; release REFUSED: {exc}"
                if dst.exists() and state in ("ok", "copied", "downloaded", "extracted"):
                    if (e["size"] and dst.stat().st_size != e["size"]) or sha256(dst) != e["sha256"]:
                        state = "HASH MISMATCH"
            if state not in ("ok", "copied", "downloaded", "extracted") and is_required:
                failures += 1
            print(f"[{e['vendor']:14}] {state:10} {e['path']}")
        print(f"provision: {'OK' if failures == 0 else f'{failures} problem(s)'}")
        return 0 if failures == 0 else 1
    finally:
        if tmp_download_dir is not None:
            shutil.rmtree(tmp_download_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
