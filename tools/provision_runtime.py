"""Provision the non-git runtime binaries of a checkout, SHA-256 verified.

Git holds sources and manifests (no DLL is tracked; *.dll is ignored):
  runtime/runtime_manifest.json                       common + vendor + Generic native runtime (size/SHA-256)
  runtime/generic/ffmpeg_runtime_manifest.json        FFmpeg 9.0.1 NVENC 13.1 DLLs of Generic D3D11 (default)
  runtime/generic/ffmpeg_runtime_pascal_manifest.json FFmpeg 9.0.1 NVENC 13.0 DLLs (Pascal / driver < 610)
plus PINNED_EXTRA below (repo-root files: libmpv).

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

An entry with ``provided_by`` is the identical file at that runtime path (the FFmpeg DLLs of Intel Native are
those of runtime/generic/bin): it is copied from there when its own place is empty. ``--check`` accepts either.

Reproducing binaries without an existing installation:
    * Intel Native DLL:   python tools/build_intel_native.py --fetch --verify --install
    * Pascal FFmpeg DLLs: python tools/build_generic_ffmpeg_nvenc13.py --fetch --build --verify --install

Superseded pre-SC_H libraries (telem_*.dll / telem_gpmf_native.pyd, renamed in P10.59D1-E2) are never
loaded, but provisioning does not remove untracked files, so an updated runtime keeps them. Every run
(including --check) reports them; nothing is ever deleted. ``--archive-legacy`` moves only exactly
recognised ones (known path + historically pinned SHA-256, untracked by Git, not a link, not in use,
current replacement present and matching the manifest) into a new dated directory outside the
repository, with ``archive_manifest.json`` (original paths, sizes, full SHA-256). Anything else is
reported and left in place.

Usage:
    python tools/provision_runtime.py [--from C:\\path\\to\\SportCamHUD] [--release-dir DIR]
        [--vendors common,amd,intel,nvidia,generic,generic_pascal,app] [--check] [--no-download]
        [--archive-legacy [--archive-dir DIR]]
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

NVIDIA_DLL = "nvidia/bin/sc_h_nvenc_native.dll"

ROOT = Path(__file__).resolve().parent.parent
GH_REPO = "malcerz/SportCamHUD"
RELEASE_PREFIX = f"https://github.com/{GH_REPO}/releases/download/"
DEFAULT_PASCAL_GH_REPO = GH_REPO
DEFAULT_PASCAL_GH_BRANCH = "fix/p10-38-p400-nvenc13"
DEFAULT_PASCAL_GH_WORKFLOW = "build-pascal-ffmpeg-nvenc13.yml"
DEFAULT_PASCAL_GH_ARTIFACT = "ffmpeg-9.0.1-nvenc13-pascal-win64"
PACKAGE_SCHEMA = "sportcamhud_runtime_package_v1"
RUNTIME_RELEASE_TAG = "runtime-p10-48"
LIBMPV_RELEASE_TAG = "runtime-p10-59l4"
VENDORS = ("common", "amd", "intel", "nvidia", "generic")

# Repo-root runtime files that are not part of runtime/runtime_manifest.json.
# libmpv-2.dll: GUI preview player built in-house from pinned GPL sources
# (tools/build_libmpv_gpl.py + tools/libmpv_gpl_sources.lock.json).
PINNED_EXTRA = [
    {"path": "libmpv-2.dll", "vendor": "app", "size": 64693248,
     "sha256": "1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2",
     "download_url": f"{RELEASE_PREFIX}{LIBMPV_RELEASE_TAG}/sportcamhud-runtime-app-win-x64.zip"},
]


# Pre-SC_H names of the seven native libraries (P10.59D1-E2): runtime path -> (current replacement, every
# build ever pinned under the old name in runtime/runtime_manifest.json or tools/build_portable_release.py,
# sha256 -> size). Only files at exactly these paths (or their ``.prev`` / ``.bak*`` / ``.before-*``
# copies in the same directory) whose content is one of these builds are archived.
LEGACY_RUNTIME: dict[str, tuple[str, dict[str, int | None]]] = {
    "runtime/amd/bin/telem_amd_native.dll": ("runtime/amd/bin/sc_h_amd_native.dll", {
        "bbca75fbd0dfc5d7cbb61922e92f8d5f049b4305dd18335315667e6e5e54ca5f": 297984,
        "87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd": 299008,
        "b3004eec457a08643b5b41d8e630bbce1429e2f52bdc215b74e3282fd38f6272": 313344,
        # superseded AMD builds listed in build_portable_release.FORBIDDEN_SHA256 (size not recorded: None)
        "18a0503f4eec574b9a967fb0d1d5ddea6061b6fd3fbccf6c26f8bafd2c4827bb": 1884160,
        "380f86b044ab61eefb60c0e1d6fd386dcfe0e95d9c12dac756a93bf8e71ea50b": None,
        "6c43f398fbb1421c6dbb21928309f996e9967afea8040c2d42af6c72ba7f29ca": None,
        "5ad042bb8f61db32af52df2a3ea1fdd77c40b253866ce28724c6fe01e4a3c0df": None,
        "2ceb50cc4d85343237f9aaf6634c7a2d93bb8de1375388166533d71227e0761e": None,
        "e359d7784d2ff3d2b1aefb6cf56dc1ba3c38a67260fd8d87e27851ef0d55ee89": None,
    }),
    "runtime/common/telemetry/gpmf/telem_gpmf_native.pyd": ("runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd", {
        "befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1": 670720,
        "a47757fcdf26d680a5455f024ea64976d0c923f81184bb83d06391d0afcbdaa0": 392704,
        "178ad2de77afa72a065bac0b41e9d1dee48080ce8b216b91e33f34a433101f98": 685568,
        "52bfceb3ca23bcb50e7bd946f6f863aba0a3ccf425187d65af913fafd80a944a": 403456,
    }),
    "runtime/generic/bin/telem_d3d11_generic.dll": ("runtime/generic/bin/sc_h_d3d11_generic.dll", {
        "12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495": 110592,
        "12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca": 104960,
        # ABI v1 build kept as telem_d3d11_generic.dll.prev (removed from runtime/ in P10.59E2)
        "b5d74cdf05974738803cf24a98ef33eb46cf9531e190a3eeaac2dbc6a7c1b123": 94720,
    }),
    # unbound diagnostic variant removed from runtime/ in P10.59E2
    "runtime/generic/bin/telem_d3d11_generic_nobind.dll": ("runtime/generic/bin/sc_h_d3d11_generic.dll", {
        "633e55eba4a0d2162118c64f5d27409af36fda5ec72a633c503cee8b23f2f47f": 683299,
    }),
    "runtime/generic/bin/telem_trackup_rotate.dll": ("runtime/generic/bin/sc_h_trackup_rotate.dll", {
        "8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e": 15872,
    }),
    "runtime/intel/bin/telem_intel_native.dll": ("runtime/intel/bin/sc_h_intel_native.dll", {
        "7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9": 281600,
        "fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106": 254976,
        "dafa1b9b42dc2af1df23411d5e5d9f9e66556512a3130eb5794e7483cc29c14c": 247808,
        # superseded Intel builds listed in build_portable_release.FORBIDDEN_SHA256 (size not recorded: None)
        "b158f173a09a50ad5e3dcf3240ce2e4fe8bb5daaa529300232b8bf074aa6ce49": None,
        "41658018ae4979071837dfef4e412c40a855771266380cf84595a66bf89c0cca": None,
    }),
    "runtime/nvidia/bin/telem_nvenc_native.dll": ("runtime/nvidia/bin/sc_h_nvenc_native.dll", {
        "406a4099020ae0b372133d8733446a16c6ce83c1e5fcfc53a29ad56d1a4ffe06": 4006029,
        "050b3d3d282b42e8c8192d85a0faae2aa93aafa75e2489092fcec3c6159d4bb1": 4018638,
        "e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3": 3980116,
        "c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a": 4028460,
        "037a9dede0fc12cd16eb2a1655c0410f3660fb5e73cab1767afb964a12534e52": 4015109,
        "67f73fe829be0581195f21e2ed55eb756c4c8a80b1233a1fb26c963c66722b06": 3989262,
        "d9d2e7c913b9568315a2292ea9f8d834635b42107fa1b41b51673ae090da33c1": 3955304,
        "b7dedb9a8d19cd777483e70414fdd931d4419790032023fe364011f03ed1e919": 3973199,
        "db946fc2877964f67367207f67293c6483d4767e90abdafd0100749c925453d1": 3930200,
        "790de0e9a88535d16b7d6f9b89cf42ccd91170262b188d7f2d063d4b012ced0c": 3975639,
        "0d515ebfc92f6738cd07516d455d5b70e5a412140ede4e0dedc9613808b1514b": 3980116,
    }),
    "runtime/nvidia/bin/telem_nvenc_p400.dll": ("runtime/nvidia/bin/sc_h_nvenc_p400.dll", {
        "9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3": 1745920,
        "b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b": 1783808,
        "82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8": 1778688,
        "ad9f178773364d60fb50c40bd2c3bd852aeed847d76dec194e8eee091ac92451": 1757184,
        "6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda": 1773568,
    }),
    # Pascal culling variant (never pinned in the manifest; build removed from runtime/ in P10.59E2)
    "runtime/nvidia/bin/telem_nvenc_p400_cull.dll": ("runtime/nvidia/bin/sc_h_nvenc_p400.dll", {
        "ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234": 1797120,
    }),
}
_LEGACY_COPY_SUFFIX = re.compile(r"^\.(prev|bak(_[\w.-]+)?|before-[\w.-]+)$", re.IGNORECASE)
LEGACY_ARCHIVE_SCHEMA = "sportcamhud_legacy_runtime_archive_v1"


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


class ReleaseZipRanges(io.RawIOBase):
    """Seekable release ZIP access without fetching unrelated member payloads."""

    def __init__(self, url: str, limit: int):
        _split_release_url(url)
        self.url = url
        self.position = 0
        _, self.size = self._fetch("0-0", 1)
        if not 0 < self.size <= limit:
            raise ValueError("runtime ZIP exceeds the expected size")

    def _fetch(self, byte_range: str, length: int) -> tuple[bytes, int]:
        # A distinct URL per range prevents a redirect cache from mixing responses.
        request = urllib.request.Request(
            f"{self.url}?provision-range={byte_range}",
            headers={"Range": f"bytes={byte_range}", "User-Agent": "SportCamHUD-provision"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            span = re.fullmatch(r"bytes (\d+-\d+)/(\d+)", response.headers.get("Content-Range", ""))
            if response.status != 206 or span is None or span[1] != byte_range:
                raise ValueError("ZIP byte ranges unavailable; use --from or --release-dir")
            data = response.read(length + 1)
        if len(data) != length:
            raise ValueError("runtime ZIP range size mismatch")
        return data, int(span[2])

    def tell(self) -> int:
        return self.position

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        start = (0, self.position, self.size)[whence]
        if start + offset < 0:
            raise OSError("negative ZIP offset")
        self.position = start + offset
        return self.position

    def read(self, size: int = -1) -> bytes:
        end = self.size if size < 0 else min(self.position + size, self.size)
        if end <= self.position:
            return b""
        data, total = self._fetch(f"{self.position}-{end - 1}", end - self.position)
        if total != self.size:
            raise ValueError("runtime ZIP size changed between requests")
        self.position = end
        return data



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
    url = entry["download_url"]
    if entry.get("range_only") and packages.release_dir is None and packages.allow_download:
        # The historical app ZIP also contains a withdrawn icon. Read the
        # directory, manifest and pinned libmpv member only.
        with ReleaseZipRanges(url, entry["size"] + (1 << 20)) as archive:
            data = extract_from_package(archive, entry)
    else:
        data = extract_from_package(io.BytesIO(packages.get(url)), entry)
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


def _source_names(rel_path: str) -> list[str]:
    """Places of a runtime file in a source tree: as in the repository, then as in the portable package."""
    parser = "runtime/telemetry_parser/"
    return [rel_path, *(["runtime/common/telemetry/telemetry_parser/" + rel_path[len(parser):]]
                        if rel_path.startswith(parser) else [])]


def _copy_from_zip(zf: zipfile.ZipFile, rel_path: str, dst: Path, size: int | None, expected_sha: str) -> str:
    name = Path(rel_path).name
    names = zf.namelist()
    candidates = [*_source_names(rel_path), f"dist/bin/{name}", f"bin/{name}", name]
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
    candidates = [source / rel for rel in _source_names(rel_path)] + [source / sub / name for sub in extra_subdirs]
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


def _is_link(path: Path) -> bool:
    """Symlink, junction or any other reparse point (never followed or moved)."""
    try:
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            return True
        attrs = getattr(os.lstat(path), "st_file_attributes", 0)
        return bool(attrs & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    except OSError:
        return True


def _file_in_use(path: Path) -> str | None:
    """None when no process holds ``path``; otherwise the reason it cannot be moved now.

    A DLL mapped by a running process can still be renamed on Windows, so this is checked explicitly:
    an exclusive read/write open (OPEN_EXISTING, nothing written) fails with a sharing violation while
    any process has the file open or mapped as an image.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    generic_read_write, open_existing, normal = 0x80000000 | 0x40000000, 3, 0x80
    handle = kernel32.CreateFileW(str(path), generic_read_write, 0, None, open_existing, normal, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        error = ctypes.get_last_error()
        if error in (32, 33, 1224):  # sharing violation, lock violation, user-mapped file
            return f"in use (Win32 error {error})"
        return f"cannot verify that it is unused (Win32 error {error})"
    kernel32.CloseHandle(handle)
    return None


def _git_tracked(root: Path, rel_paths: list[str]) -> set[str] | None:
    """Repository-relative paths among ``rel_paths`` tracked by Git; None when Git cannot tell."""
    if not rel_paths:
        return set()
    try:
        result = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", *rel_paths],
                                capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return {p for p in result.stdout.decode("utf-8", "replace").split("\0") if p}


def find_legacy_runtime(root: Path | None = None, all_entries: list[dict] | None = None) -> list[dict]:
    """Every superseded pre-SC_H library under runtime/, classified; nothing is changed.

    ``archivable`` is True only for a file at an exactly known path (or a ``.prev`` / ``.bak*`` /
    ``.before-*`` copy of it in the same directory) whose content is a known historical build, that Git
    does not track, that is not a link, that no process holds, and whose current replacement is present
    and matches the manifest. ``reason`` says why anything else is left in place.
    """
    root = ROOT if root is None else root
    pins = {e["path"]: e for e in (all_entries if all_entries is not None else entries())}
    found = []
    for legacy_rel, (replacement_rel, known) in LEGACY_RUNTIME.items():
        directory = root / Path(legacy_rel).parent
        if not directory.is_dir() or _is_link(directory):
            continue
        base = Path(legacy_rel).name
        for p in sorted(directory.iterdir()):
            name = p.name
            if name.lower() == base.lower():
                kind = "legacy"
            elif name.lower().startswith(base.lower()) and _LEGACY_COPY_SUFFIX.match(name[len(base):]):
                kind = "legacy_copy"
            else:
                continue
            rel = (Path(legacy_rel).parent / name).as_posix()
            item = {"path": rel, "kind": kind, "replacement": replacement_rel, "archivable": False}
            if _is_link(p) or not p.is_file():
                item["reason"] = "link or not a regular file"
                found.append(item)
                continue
            item["size"] = p.stat().st_size
            item["sha256"] = sha256(p)
            if item["sha256"] not in known or known[item["sha256"]] not in (None, item["size"]):
                item["reason"] = "unknown binary (not a pinned historical build)"
            found.append(item)
    tracked = _git_tracked(root, [i["path"] for i in found])
    for item in found:
        if "reason" in item:
            continue
        if tracked is None:
            item["reason"] = "Git tracking could not be verified"
            continue
        if item["path"] in tracked:
            item["reason"] = "tracked by Git"
            continue
        pin = pins.get(item["replacement"])
        replacement = root / item["replacement"]
        if pin is None:
            item["reason"] = f"replacement {item['replacement']} is not in the manifest"
            continue
        if not matches(replacement, pin):
            item["reason"] = f"replacement {item['replacement']} missing or not the pinned build"
            continue
        item["replacement_sha256"] = pin["sha256"]
        in_use = _file_in_use(root / item["path"])
        if in_use:
            item["reason"] = in_use
            continue
        item["archivable"] = True
    return found


def report_legacy_runtime(found: list[dict]) -> None:
    for item in found:
        state = "ARCHIVABLE" if item["archivable"] else "KEPT"
        digest = f" sha256={item['sha256'][:12]}" if item.get("sha256") else ""
        why = "" if item["archivable"] else f" ({item['reason']})"
        print(f"[{'legacy':14}] {state:10} {item['path']}{digest}{why}")
    if found:
        archivable = sum(1 for i in found if i["archivable"])
        print(f"legacy: {len(found)} superseded pre-SC_H file(s) in runtime/ (never loaded); "
              f"{archivable} archivable with --archive-legacy, nothing is deleted")


def default_archive_dir(root: Path | None = None) -> Path:
    root = ROOT if root is None else root
    return root.parent / "_sc_h_legacy_runtime_archive"


def archive_legacy_runtime(found: list[dict], archive_dir: Path, root: Path | None = None) -> dict:
    """Move the archivable files into a new dated directory under ``archive_dir`` (outside the repo).

    The archive manifest (original absolute and repository paths, size, full SHA-256, replacement pin) is
    written before the first move and rewritten with the outcome; each move is verified by SHA-256.
    """
    import datetime
    root = (ROOT if root is None else root).resolve()
    archive_dir = archive_dir.resolve()
    for forbidden in (root, root / "runtime"):
        if archive_dir == forbidden or forbidden in archive_dir.parents:
            raise ValueError(f"archive directory {archive_dir} must be outside {root}")
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    target = archive_dir / f"legacy_runtime_{stamp}"
    target.mkdir(parents=True, exist_ok=False)            # never reuse or overwrite an earlier archive
    try:
        commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                                text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        commit = ""
    record = {"schema": LEGACY_ARCHIVE_SCHEMA, "created": stamp, "repository": str(root),
              "repository_commit": commit, "archive": str(target), "files": [],
              "kept": [{k: i.get(k) for k in ("path", "size", "sha256", "reason")} for i in found
                       if not i["archivable"]]}
    todo = [i for i in found if i["archivable"]]
    for item in todo:
        record["files"].append({"original_path": str(root / item["path"]), "repository_path": item["path"],
                                "archived_path": str(target / item["path"]), "size": item["size"],
                                "sha256": item["sha256"], "replacement": item["replacement"],
                                "replacement_sha256": item["replacement_sha256"], "status": "planned"})
    manifest_path = target / "archive_manifest.json"
    manifest_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    for entry in record["files"]:
        src, dst = Path(entry["original_path"]), Path(entry["archived_path"])
        # re-verify immediately before the move: same content, still unused, still not a link
        if _is_link(src) or not src.is_file() or sha256(src) != entry["sha256"]:
            entry["status"] = "skipped: changed since the scan"
            continue
        if reason := _file_in_use(src):
            entry["status"] = f"skipped: {reason}"
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            entry["status"] = "skipped: archive target exists"
            continue
        try:
            os.rename(src, dst)                           # same volume: atomic move
        except OSError:
            shutil.copy2(src, dst)                        # other volume: copy, verify, then remove
            if sha256(dst) != entry["sha256"]:
                dst.unlink()
                entry["status"] = "skipped: copy verification failed"
                continue
            src.unlink()
        entry["status"] = "archived" if sha256(dst) == entry["sha256"] else "archived: VERIFY FAILED"
        manifest_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    manifest_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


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
    ap.add_argument("--archive-legacy", action="store_true",
                    help="after provisioning, move exactly recognised superseded telem_* libraries out of "
                         "runtime/ into a dated archive directory (never deletes)")
    ap.add_argument("--archive-dir", default="",
                    help="parent directory for --archive-legacy (outside the repository); default: "
                         "<repository parent>/_sc_h_legacy_runtime_archive")
    args = ap.parse_args()
    if args.archive_legacy and args.check:
        ap.error("--archive-legacy changes runtime/; it cannot be combined with --check")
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
                shared = ROOT / e["provided_by"] if e.get("provided_by") else None
                if shared is not None and not dst.exists() and shared.exists():
                    if args.check:
                        dst = shared                                  # same file at the shared location
                    elif matches(shared, e):
                        state = _copy_from_dir(ROOT, e["provided_by"], dst, e["size"], e["sha256"])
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
        legacy = find_legacy_runtime(ROOT, all_entries)
        report_legacy_runtime(legacy)
        if args.archive_legacy:
            if failures:
                print("legacy archive: SKIPPED (provisioning problems; replacements must verify first)")
            elif not any(i["archivable"] for i in legacy):
                print("legacy archive: nothing to archive")
            else:
                archive_root = Path(args.archive_dir) if args.archive_dir else default_archive_dir(ROOT)
                record = archive_legacy_runtime(legacy, archive_root, ROOT)
                for f in record["files"]:
                    print(f"[{'legacy':14}] {f['status']:10} {f['repository_path']} -> {f['archived_path']}")
                print(f"legacy archive: {sum(f['status'] == 'archived' for f in record['files'])} moved; "
                      f"manifest {Path(record['archive']) / 'archive_manifest.json'}")
                if any(f["status"] != "archived" for f in record["files"]):
                    failures += 1
        print(f"provision: {'OK' if failures == 0 else f'{failures} problem(s)'}")
        return 0 if failures == 0 else 1
    finally:
        if tmp_download_dir is not None:
            shutil.rmtree(tmp_download_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
