"""SportCamHUD AutoUpdate engine (P10.57A).

Checks GitHub Releases over HTTPS for stable application updates, enforces a
24-hour throttle for automatic startup checks, downloads the Windows x64 SFX
installer into a ``.part`` file with progress/speed/cancellation, verifies
size, SHA-256 integrity checksum, PE/SFX trailer, and embedded manifest
version before touching the existing installation, and delegates atomic
installation with rollback to the verified SFX launcher.

No GitHub tokens are stored or required. TLS verification is never disabled.
"""

from __future__ import annotations

import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import ssl
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from src.export_paths import load_app_preferences, update_app_preferences
from src.msix_runtime import is_msix_packaged
from src.version import APP_VERSION


def is_store_managed_updates() -> bool:
    """Return True when updates are managed by the Microsoft Store (MSIX package)."""
    return is_msix_packaged()

GITHUB_REPO = "malcerz/SportCamHUD"
GITHUB_LATEST_RELEASE_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_API_RELEASE_PREFIX = f"/repos/{GITHUB_REPO}/releases"
GITHUB_WEB_DOWNLOAD_PREFIX = f"/{GITHUB_REPO}/releases/download/"
GITHUB_WEB_TAG_PREFIX = f"/{GITHUB_REPO}/releases/tag/"

ALLOWED_DOWNLOAD_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})

CHECK_INTERVAL_SECONDS = 24 * 3600
SFX_MAGIC = b"SCHUD-SFX-PAYLD1"
ZIP_ROOT = "SportCamHUD/"
DEFAULT_MARGIN_BYTES = 256 * 1024 * 1024
MAX_CHECKSUM_BYTES = 256 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_REDIRECTS = 6

_EXE_ASSET_RE = re.compile(r"^SportCamHUD-(\d+(?:\.\d+)+)-win64\.exe$")
_PRERELEASE_TAG_RE = re.compile(
    r"(?i)(?:^|[-_.])(alpha|beta|rc\d*|dev|preview|pre|snapshot|nightly)(?:[-_.]|\d|$)"
)
_NON_APP_TAG_PREFIXES = ("nvidia-", "amd-", "intel-", "generic-", "gpmf-", "runtime-")
_SHA_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")
_BARE_SHA_RE = re.compile(r"^([0-9a-fA-F]{64})\s*$")


class UpdateError(RuntimeError):
    """Domain error during update checking, verification, or staging."""


class UpdateCancelled(UpdateError):
    """Raised when the user cancels an active download."""


@dataclass(frozen=True)
class UpdateInfo:
    current_version: str
    available_version: str
    tag_name: str
    release_name: str
    changelog: str
    published_at: str
    asset_name: str
    asset_size: int
    download_url: str
    sha256_url: str
    manifest_url: str = ""
    expected_sha256: str = ""
    extracted_size: Optional[int] = None


@dataclass(frozen=True)
class UpdateCheckResult:
    status: str  # "up_to_date" | "update_available" | "ignored_non_app" | "error" | "throttled"
    checked_at_utc: str
    update: Optional[UpdateInfo] = None
    error: str = ""
    manual: bool = False


# ---------------------------------------------------------------------------
# Version parsing and numeric comparison
# ---------------------------------------------------------------------------

def parse_version(text: object) -> Optional[tuple[int, ...]]:
    """Parse a dot-separated numeric version into a normalized tuple.

    Trailing zeros are stripped so ``1.17`` and ``1.17.0`` compare equal,
    and ``1.17.10 > 1.17.2`` numerically. Non-numeric or prerelease suffixes
    return ``None`` so unstable versions are never accepted as stable.
    """
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if raw.startswith(("v", "V")):
        raw = raw[1:].strip()
    if not raw or not re.fullmatch(r"\d+(?:\.\d+)*", raw):
        return None
    parts = [int(p) for p in raw.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def compare_versions(a: object, b: object) -> int:
    """Compare two version strings numerically (-1, 0, +1)."""
    pa = parse_version(a)
    pb = parse_version(b)
    if pa is None or pb is None:
        raise ValueError(f"Invalid version for comparison: {a!r} vs {b!r}")
    length = max(len(pa), len(pb))
    for i in range(length):
        va = pa[i] if i < len(pa) else 0
        vb = pb[i] if i < len(pb) else 0
        if va < vb:
            return -1
        if va > vb:
            return 1
    return 0


def _extract_version_from_tag_or_name(tag_name: str, release_name: str) -> Optional[str]:
    """Extract canonical app version from tag_name or release title."""
    for candidate in (tag_name, release_name):
        if not candidate:
            continue
        m = re.search(r"(?:^|[^0-9.])v?(\d+\.\d+(?:\.\d+)*)(?:$|[^0-9.])", candidate)
        if m and parse_version(m.group(1)) is not None:
            return m.group(1)
    return None


# ---------------------------------------------------------------------------
# Paths and user preferences helpers
# ---------------------------------------------------------------------------

def updates_dir() -> Path:
    from src.msix_runtime import get_user_local_dir
    return get_user_local_dir() / "updates"


def default_install_dir() -> Path:
    if is_store_managed_updates():
        from src.runtime_paths import get_app_root
        return get_app_root()
    override = os.environ.get("SPORTCAMHUD_INSTALL_DIR", "").strip()
    if override:
        return Path(override).resolve()
    local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return (local / "Programs" / "SportCamHUD").resolve()


def load_auto_update_settings() -> dict[str, Any]:
    prefs = load_app_preferences()
    enabled = prefs.get("auto_update_enabled")
    if not isinstance(enabled, bool):
        enabled = True
    last_check = prefs.get("auto_update_last_check_utc")
    if not isinstance(last_check, str):
        last_check = ""
    last_status = prefs.get("auto_update_last_status")
    if not isinstance(last_status, str):
        last_status = ""
    last_error = prefs.get("auto_update_last_error")
    if not isinstance(last_error, str):
        last_error = ""
    last_version = prefs.get("auto_update_last_available_version")
    if not isinstance(last_version, str):
        last_version = ""
    return {
        "enabled": enabled,
        "last_check_utc": last_check,
        "last_status": last_status,
        "last_error": last_error,
        "last_available_version": last_version,
    }


def save_auto_update_enabled(enabled: bool) -> None:
    update_app_preferences({"auto_update_enabled": bool(enabled)})


def _parse_utc_iso(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        clean = ts.strip()
        if clean.endswith("Z"):
            clean = clean[:-1] + "+00:00"
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def should_auto_check(now_utc: Optional[datetime] = None) -> bool:
    """Return True if automatic background check should run now (ON and >= 24h elapsed)."""
    if is_store_managed_updates():
        return False
    settings = load_auto_update_settings()
    if not settings["enabled"]:
        return False
    last_dt = _parse_utc_iso(settings["last_check_utc"])
    if last_dt is None:
        return True
    now = now_utc or datetime.now(timezone.utc)
    delta_s = (now - last_dt).total_seconds()
    if delta_s < -300:
        # Clock stepped backward significantly -> allow fresh check rather than stalling indefinitely.
        return True
    return delta_s >= CHECK_INTERVAL_SECONDS


def format_last_check_local(utc_str: str) -> str:
    dt = _parse_utc_iso(utc_str)
    if dt is None:
        return ""
    try:
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return dt.strftime("%Y-%m-%d %H:%M UTC")


# ---------------------------------------------------------------------------
# Strict HTTPS URL & redirect validation
# ---------------------------------------------------------------------------

def _test_local_api_url() -> Optional[str]:
    """Allow an isolated loopback server ONLY when explicitly pointed at 127.0.0.1/localhost."""
    raw = os.environ.get("SPORTCAMHUD_TEST_UPDATE_API_URL", "").strip()
    if not raw:
        return None
    parsed = urllib.parse.urlparse(raw)
    if parsed.hostname not in ("127.0.0.1", "localhost"):
        raise UpdateError("Test update URL must target loopback only")
    if parsed.scheme not in ("http", "https"):
        raise UpdateError("Unsupported scheme in test update URL")
    return raw


def _local_origin(url: Optional[str]) -> Optional[tuple[str, str, int]]:
    if not url:
        return None
    p = urllib.parse.urlparse(url)
    if p.hostname not in ("127.0.0.1", "localhost"):
        return None
    port = p.port or (443 if p.scheme == "https" else 80)
    return (p.scheme, p.hostname, port)


def validate_remote_url(
    url: str,
    *,
    kind: str,
    allowed_local_origin: Optional[tuple[str, str, int]] = None,
) -> None:
    """Validate scheme, host, and repository path for API metadata or asset downloads.

    ``kind`` is one of ``"api"``, ``"asset_initial"``, or ``"asset_redirect"``.
    """
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    if allowed_local_origin is not None and (parsed.scheme, host, port) == allowed_local_origin:
        return

    if parsed.scheme != "https":
        raise UpdateError(f"Połączenie musi używać HTTPS: {url}")

    if kind == "api":
        if host != "api.github.com" or not parsed.path.startswith(GITHUB_API_RELEASE_PREFIX):
            raise UpdateError(f"Nieprawidłowy adres API aktualizacji: {url}")
    elif kind == "asset_initial":
        if host != "github.com" or not parsed.path.startswith(GITHUB_WEB_DOWNLOAD_PREFIX):
            raise UpdateError(f"Nieprawidłowy adres pobierania zasobu: {url}")
    elif kind == "asset_redirect":
        if host == "github.com":
            if not parsed.path.startswith(GITHUB_WEB_DOWNLOAD_PREFIX):
                raise UpdateError(f"Niedozwolone przekierowanie GitHub: {url}")
        elif host not in ALLOWED_DOWNLOAD_HOSTS:
            raise UpdateError(f"Niedozwolony host przekierowania: {host}")
    else:
        raise ValueError(f"Unknown URL validation kind: {kind}")


class _ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_local_origin: Optional[tuple[str, str, int]] = None) -> None:
        super().__init__()
        self.allowed_local_origin = allowed_local_origin
        self._hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._hops += 1
        if self._hops > MAX_REDIRECTS:
            raise UpdateError("Przekroczono limit przekierowań podczas pobierania aktualizacji.")
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        validate_remote_url(abs_url, kind="asset_redirect", allowed_local_origin=self.allowed_local_origin)
        return super().redirect_request(req, fp, code, msg, headers, abs_url)


def _build_https_opener(
    allowed_local_origin: Optional[tuple[str, str, int]] = None,
    ssl_context: Optional[ssl.SSLContext] = None,
) -> urllib.request.OpenerDirector:
    ctx = ssl_context or ssl.create_default_context()
    # Explicitly verify certificates & hostnames; never disable TLS validation.
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    handlers: list[Any] = [
        urllib.request.UnknownHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        _ValidatingRedirectHandler(allowed_local_origin=allowed_local_origin),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.HTTPSHandler(context=ctx),
    ]
    if allowed_local_origin is not None and allowed_local_origin[0] == "http":
        handlers.append(urllib.request.HTTPHandler())
    opener = urllib.request.OpenerDirector()
    for h in handlers:
        opener.add_handler(h)
    return opener


def _user_agent() -> str:
    return f"SportCamHUD/{APP_VERSION}"


# ---------------------------------------------------------------------------
# Release parsing & filtering
# ---------------------------------------------------------------------------

def parse_release_payload(
    payload: Any,
    *,
    current_version: str = APP_VERSION,
    allowed_local_origin: Optional[tuple[str, str, int]] = None,
) -> tuple[str, Optional[UpdateInfo], str]:
    """Evaluate a GitHub Releases JSON object (or list of objects).

    Returns ``(status, update_info_or_none, reason)`` where ``status`` is one of:
      - ``"update_available"``
      - ``"up_to_date"``
      - ``"ignored_non_app"``
    """
    if isinstance(payload, list):
        candidates: list[tuple[tuple[int, ...], UpdateInfo]] = []
        saw_app = False
        for item in payload:
            if not isinstance(item, dict):
                continue
            st, info, _reason = parse_release_payload(
                item,
                current_version=current_version,
                allowed_local_origin=allowed_local_origin,
            )
            if st in ("update_available", "up_to_date") and info is not None:
                saw_app = True
                ver_t = parse_version(info.available_version)
                if ver_t is not None:
                    candidates.append((ver_t, info))
        if not candidates:
            return ("ignored_non_app", None, "Brak stabilnych wydań aplikacji")
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        best = candidates[0][1]
        if compare_versions(best.available_version, current_version) > 0:
            return ("update_available", best, "")
        return ("up_to_date", best, "")

    if not isinstance(payload, dict):
        raise UpdateError("Nieprawidłowa odpowiedź API wydań")

    if payload.get("draft"):
        return ("ignored_non_app", None, "Pominięto wydanie draft")
    if payload.get("prerelease"):
        return ("ignored_non_app", None, "Pominięto wydanie prerelease")

    tag_name = str(payload.get("tag_name") or "").strip()
    release_name = str(payload.get("name") or "").strip()
    html_url = str(payload.get("html_url") or "").strip()
    if html_url and allowed_local_origin is None:
        parsed_html = urllib.parse.urlparse(html_url)
        if (
            parsed_html.scheme != "https"
            or (parsed_html.hostname or "").lower() != "github.com"
            or not parsed_html.path.startswith(GITHUB_WEB_TAG_PREFIX)
        ):
            raise UpdateError(f"Wydanie nie pochodzi z oficjalnego repozytorium {GITHUB_REPO}")

    tag_lower = tag_name.lower()
    if any(tag_lower.startswith(prefix) for prefix in _NON_APP_TAG_PREFIXES):
        return ("ignored_non_app", None, f"Pominięto wydanie runtime/DLL: {tag_name}")
    if _PRERELEASE_TAG_RE.search(tag_name) or _PRERELEASE_TAG_RE.search(release_name):
        return ("ignored_non_app", None, f"Pominięto wydanie niestabilne: {tag_name}")

    assets = payload.get("assets")
    if not isinstance(assets, list) or not assets:
        return ("ignored_non_app", None, "Wydanie nie zawiera plików instalatora")

    exe_assets: list[tuple[str, dict[str, Any]]] = []
    sha_assets: dict[str, dict[str, Any]] = {}
    manifest_asset: Optional[dict[str, Any]] = None

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        state = asset.get("state", "uploaded")
        if state and state != "uploaded":
            continue
        name = str(asset.get("name") or "").strip()
        if not name or "/" in name or "\\" in name or ".." in name:
            continue
        m_exe = _EXE_ASSET_RE.match(name)
        if m_exe:
            exe_assets.append((m_exe.group(1), asset))
        elif name == "SHA256SUMS.txt" or name.endswith(".exe.sha256"):
            sha_assets[name] = asset
        elif name == "portable_manifest.json":
            manifest_asset = asset

    if not exe_assets:
        return ("ignored_non_app", None, "Wydanie nie zawiera instalatora Windows x64 EXE")

    if len(exe_assets) != 1:
        return ("ignored_non_app", None, "Niejednoznaczna lista plików EXE w wydaniu")

    asset_version, exe_asset = exe_assets[0]
    if parse_version(asset_version) is None:
        return ("ignored_non_app", None, f"Nieprawidłowy numer wersji w nazwie pliku: {exe_asset.get('name')}")

    tag_version = _extract_version_from_tag_or_name(tag_name, release_name)
    if tag_version is None or compare_versions(tag_version, asset_version) != 0:
        return ("ignored_non_app", None, f"Niezgodność wersji tagu ({tag_version}) i instalatora ({asset_version})")

    exe_name = str(exe_asset["name"])
    exe_size = int(exe_asset.get("size") or 0)
    exe_url = str(exe_asset.get("browser_download_url") or "").strip()
    if exe_size <= 0 or not exe_url:
        return ("ignored_non_app", None, "Nieprawidłowe metadane pliku EXE")
    validate_remote_url(exe_url, kind="asset_initial", allowed_local_origin=allowed_local_origin)

    # Require published SHA-256 metadata (either per-EXE .sha256 or SHA256SUMS.txt).
    sha_asset = sha_assets.get(f"{exe_name}.sha256") or sha_assets.get("SHA256SUMS.txt")
    if sha_asset is None:
        return ("ignored_non_app", None, "Wydanie nie zawiera sum kontrolnych SHA-256")
    sha_url = str(sha_asset.get("browser_download_url") or "").strip()
    if not sha_url:
        return ("ignored_non_app", None, "Brak adresu URL pliku SHA-256")
    validate_remote_url(sha_url, kind="asset_initial", allowed_local_origin=allowed_local_origin)

    manifest_url = ""
    if manifest_asset is not None:
        m_url = str(manifest_asset.get("browser_download_url") or "").strip()
        if m_url:
            validate_remote_url(m_url, kind="asset_initial", allowed_local_origin=allowed_local_origin)
            manifest_url = m_url

    info = UpdateInfo(
        current_version=current_version,
        available_version=asset_version,
        tag_name=tag_name,
        release_name=release_name or f"SportCamHUD {asset_version}",
        changelog=str(payload.get("body") or "").strip(),
        published_at=str(payload.get("published_at") or "").strip(),
        asset_name=exe_name,
        asset_size=exe_size,
        download_url=exe_url,
        sha256_url=sha_url,
        manifest_url=manifest_url,
    )

    if compare_versions(asset_version, current_version) > 0:
        return ("update_available", info, "")
    return ("up_to_date", info, "")


def parse_sha256_for_asset(text: str, asset_name: str) -> Optional[str]:
    """Extract the expected lowercase 64-hex SHA-256 for ``asset_name``."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for line in lines:
        m = _SHA_LINE_RE.match(line)
        if m and Path(m.group(2).strip()).name == asset_name:
            return m.group(1).lower()
    if len(lines) == 1:
        m_bare = _BARE_SHA_RE.match(lines[0])
        if m_bare:
            return m_bare.group(1).lower()
    return None


# ---------------------------------------------------------------------------
# Integrity, disk space & SFX verification
# ---------------------------------------------------------------------------

class _SubStream(io.RawIOBase):
    """Read-only bounded view into an open binary file for embedded ZIP reading."""

    def __init__(self, base: io.BufferedReader, offset: int, length: int) -> None:
        self._base = base
        self._offset = offset
        self._length = length
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = self._length + offset
        else:
            raise ValueError(f"Invalid whence: {whence}")
        if target < 0:
            raise ValueError("Negative seek position")
        self._pos = min(target, self._length)
        return self._pos

    def read(self, size: int = -1) -> bytes:
        remaining = self._length - self._pos
        if remaining <= 0:
            return b""
        if size is None or size < 0 or size > remaining:
            size = remaining
        self._base.seek(self._offset + self._pos)
        data = self._base.read(size)
        self._pos += len(data)
        return data

    def readinto(self, b) -> int:
        data = self.read(len(b))
        n = len(data)
        b[:n] = data
        return n


def _unsigned_image_end(f: io.BufferedReader, file_size: int) -> int:
    f.seek(0)
    hdr = f.read(4096)
    if len(hdr) < 0x40 or hdr[:2] != b"MZ":
        raise UpdateError("Pobrany plik nie jest prawidłowym plikiem wykonywalnym Windows PE.")
    pe_off = struct.unpack_from("<I", hdr, 0x3C)[0]
    if pe_off <= 0 or pe_off + 24 + 72 > len(hdr):
        raise UpdateError("Nieprawidłowy nagłówek PE w pliku instalatora.")
    if hdr[pe_off:pe_off + 4] != b"PE\x00\x00":
        raise UpdateError("Nieprawidłowa sygnatura PE w pliku instalatora.")
    machine = struct.unpack_from("<H", hdr, pe_off + 4)[0]
    if machine != 0x8664:
        raise UpdateError(f"Instalator nie jest binarny x64 (machine=0x{machine:04x}).")
    opt = pe_off + 24
    opt_magic = struct.unpack_from("<H", hdr, opt)[0]
    subsystem = struct.unpack_from("<H", hdr, opt + 68)[0]
    if subsystem != 2:
        raise UpdateError(f"Nieprawidłowy podsystem PE instalatora (subsystem={subsystem}).")
    dir_base = opt + 112 if opt_magic == 0x20B else opt + 96
    if dir_base + 4 * 8 + 8 <= len(hdr):
        sec_off, sec_size = struct.unpack_from("<II", hdr, dir_base + 4 * 8)
        if sec_off > 0 and sec_size > 0 and sec_off + sec_size <= file_size:
            return sec_off
    return file_size


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_sfx_executable(
    exe_path: Path,
    *,
    expected_size: int,
    expected_sha256: str,
    expected_version: str,
    verify_crc: bool = True,
) -> tuple[bool, str]:
    """Verify exact size, SHA-256 checksum, PE/SFX layout, ZIP CRC, and manifest version."""
    if not exe_path.is_file():
        return (False, "Brak pobranego pliku instalatora.")
    actual_size = exe_path.stat().st_size
    if actual_size != expected_size:
        return (False, f"Niezgodny rozmiar pliku instalatora ({actual_size} != {expected_size} B).")

    actual_sha = sha256_file(exe_path)
    if actual_sha.lower() != expected_sha256.lower():
        return (False, f"Niezgodna suma kontrolna SHA-256 ({actual_sha} != {expected_sha256}).")

    try:
        with exe_path.open("rb") as f:
            end = _unsigned_image_end(f, actual_size)
            if end < 24:
                return (False, "Plik instalatora nie zawiera stopki SFX.")
            f.seek(end - 24)
            trailer = f.read(24)
            if len(trailer) != 24 or trailer[8:] != SFX_MAGIC:
                return (False, "Nieprawidłowa sygnatura SFX w pliku instalatora.")
            payload_len = struct.unpack("<q", trailer[:8])[0]
            payload_off = end - 24 - payload_len
            if payload_len <= 0 or payload_off <= 0:
                return (False, "Nieprawidłowy rozmiar ładunku SFX.")

            sub = io.BufferedReader(_SubStream(f, payload_off, payload_len))
            with zipfile.ZipFile(sub, "r") as zf:
                names = zf.namelist()
                if not names or any(not n.startswith(ZIP_ROOT) or ".." in Path(n).parts for n in names):
                    return (False, "Pakiet instalatora zawiera niedozwolone ścieżki.")
                manifest_entry = ZIP_ROOT + "portable_manifest.json"
                if manifest_entry not in names:
                    return (False, "Pakiet instalatora nie zawiera portable_manifest.json.")
                manifest = json.loads(zf.read(manifest_entry).decode("utf-8"))
                manifest_ver = str(manifest.get("app_version") or "")
                if parse_version(manifest_ver) is None or compare_versions(manifest_ver, expected_version) != 0:
                    return (
                        False,
                        f"Wersja w manifeście pakietu ({manifest_ver}) nie odpowiada oczekiwanej ({expected_version}).",
                    )
                if verify_crc:
                    bad_member = zf.testzip()
                    if bad_member is not None:
                        return (False, f"Uszkodzony wpis ZIP w instalatorze: {bad_member}")
    except UpdateError as exc:
        return (False, str(exc))
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return (False, f"Błąd weryfikacji integralności SFX: {exc}")

    return (True, "")


def check_disk_space_for_update(
    download_dir: Path,
    install_dir: Path,
    download_bytes: int,
    extracted_bytes: Optional[int] = None,
    *,
    disk_usage_fn: Callable[[Path | str], Any] = shutil.disk_usage,
) -> tuple[bool, str]:
    """Check whether enough free space exists for download + staged extraction + margin."""
    est_extracted = extracted_bytes if (extracted_bytes and extracted_bytes > 0) else max(download_bytes * 3, 1800 * 1024 * 1024)
    download_dir.mkdir(parents=True, exist_ok=True)
    install_parent = install_dir.parent if not install_dir.exists() else install_dir
    install_parent.mkdir(parents=True, exist_ok=True)

    dl_drive = os.path.splitdrive(str(download_dir.resolve()))[0].upper()
    inst_drive = os.path.splitdrive(str(install_parent.resolve()))[0].upper()

    free_dl = int(disk_usage_fn(download_dir).free)
    free_inst = int(disk_usage_fn(install_parent).free)

    if dl_drive and dl_drive == inst_drive:
        needed = download_bytes + est_extracted + DEFAULT_MARGIN_BYTES
        if free_inst < needed:
            return (
                False,
                f"Za mało wolnego miejsca na dysku {inst_drive}. "
                f"Wymagane ok. {needed // (1024 * 1024)} MB, dostępne {free_inst // (1024 * 1024)} MB.",
            )
    else:
        need_dl = download_bytes + (128 * 1024 * 1024)
        need_inst = est_extracted + DEFAULT_MARGIN_BYTES
        if free_dl < need_dl:
            return (
                False,
                f"Za mało wolnego miejsca na pobieranie ({dl_drive}). "
                f"Wymagane {need_dl // (1024 * 1024)} MB, dostępne {free_dl // (1024 * 1024)} MB.",
            )
        if free_inst < need_inst:
            return (
                False,
                f"Za mało wolnego miejsca w folderze instalacji ({inst_drive}). "
                f"Wymagane {need_inst // (1024 * 1024)} MB, dostępne {free_inst // (1024 * 1024)} MB.",
            )
    return (True, "")


# ---------------------------------------------------------------------------
# Cross-process update lock
# ---------------------------------------------------------------------------

class _ProcessUpdateLock:
    """Prevent two concurrent downloads/installations across threads and processes."""

    def __init__(self, lock_file: Path) -> None:
        self._lock_file = lock_file
        self._mutex_handle: Any = None
        self._fh: Any = None

    def acquire(self) -> bool:
        if os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                handle = k32.CreateMutexW(None, False, "Local\\SportCamHUD.AutoUpdate.Op")
                if handle:
                    wait_rc = k32.WaitForSingleObject(handle, 0)
                    if wait_rc not in (0, 0x80):  # WAIT_OBJECT_0 or WAIT_ABANDONED
                        k32.CloseHandle(handle)
                        return False
                    self._mutex_handle = handle
                    return True
            except Exception:
                pass
        # Portable fallback / test isolation via lockfile
        self._lock_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            fh = self._lock_file.open("a+b")
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            self._fh = fh
            return True
        except OSError:
            return False

    def release(self) -> None:
        if self._mutex_handle is not None and os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                k32.ReleaseMutex(self._mutex_handle)
                k32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None
        if self._fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


# ---------------------------------------------------------------------------
# AutoUpdateManager
# ---------------------------------------------------------------------------

class AutoUpdateManager:
    """Coordinates background update checks, verified downloads, and relaunch."""

    def __init__(
        self,
        *,
        current_version: str = APP_VERSION,
        api_url: Optional[str] = None,
        updates_root: Optional[Path] = None,
        install_dir: Optional[Path] = None,
        ssl_context: Optional[ssl.SSLContext] = None,
        disk_usage_fn: Callable[[Path | str], Any] = shutil.disk_usage,
    ) -> None:
        self.current_version = current_version
        env_test_url = _test_local_api_url()
        self.api_url = api_url or env_test_url or GITHUB_LATEST_RELEASE_URL
        self._allowed_local_origin = _local_origin(self.api_url)
        validate_remote_url(self.api_url, kind="api", allowed_local_origin=self._allowed_local_origin)

        self.updates_root = updates_root or updates_dir()
        self.install_dir = install_dir or default_install_dir()
        self._ssl_context = ssl_context
        self._disk_usage_fn = disk_usage_fn

        self._lock = threading.Lock()
        self._checking = False
        self._downloading = False
        self._cancel_event = threading.Event()
        self._latest_update: Optional[UpdateInfo] = None
        self._verified_installer_path: Optional[Path] = None
        self._verified_sha256: Optional[str] = None
        self._deferred_install = False

    @property
    def is_busy(self) -> bool:
        with self._lock:
            return self._checking or self._downloading

    @property
    def latest_update(self) -> Optional[UpdateInfo]:
        with self._lock:
            return self._latest_update

    @property
    def verified_installer_path(self) -> Optional[Path]:
        with self._lock:
            return self._verified_installer_path

    @property
    def is_install_deferred(self) -> bool:
        with self._lock:
            return self._deferred_install

    def set_install_deferred(self, deferred: bool) -> None:
        with self._lock:
            self._deferred_install = bool(deferred)

    def _opener(self) -> urllib.request.OpenerDirector:
        return _build_https_opener(
            allowed_local_origin=self._allowed_local_origin,
            ssl_context=self._ssl_context,
        )

    def _fetch_bytes(self, url: str, *, kind: str, max_bytes: int, timeout: float = 15.0) -> bytes:
        validate_remote_url(url, kind=kind, allowed_local_origin=self._allowed_local_origin)
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json" if kind == "api" else "application/octet-stream",
                "User-Agent": _user_agent(),
            },
        )
        opener = self._opener()
        with opener.open(req, timeout=timeout) as resp:
            final_url = resp.geturl()
            validate_remote_url(
                final_url,
                kind="api" if kind == "api" else "asset_redirect",
                allowed_local_origin=self._allowed_local_origin,
            )
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise UpdateError(f"Odpowiedź przekracza dozwolony rozmiar ({max_bytes} B).")
            return data

    def check_now(self, *, manual: bool = False) -> UpdateCheckResult:
        """Synchronously check for updates (called on a worker thread)."""
        if is_store_managed_updates():
            return UpdateCheckResult(
                status="store_managed",
                checked_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                error="",
                manual=manual,
            )
        with self._lock:
            if self._checking:
                return UpdateCheckResult(
                    status="error",
                    checked_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    error="Sprawdzanie aktualizacji już trwa.",
                    manual=manual,
                )
            self._checking = True

        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            raw = self._fetch_bytes(self.api_url, kind="api", max_bytes=2 * 1024 * 1024, timeout=12.0)
            payload = json.loads(raw.decode("utf-8"))
            status, info, reason = parse_release_payload(
                payload,
                current_version=self.current_version,
                allowed_local_origin=self._allowed_local_origin,
            )
            with self._lock:
                self._latest_update = info if status == "update_available" else None
                if status != "update_available":
                    self._verified_installer_path = None
                    self._verified_sha256 = None
                    self._deferred_install = False

            try:
                update_app_preferences({
                    "auto_update_last_check_utc": now_str,
                    "auto_update_last_status": status,
                    "auto_update_last_error": "",
                    "auto_update_last_available_version": info.available_version if (status == "update_available" and info) else "",
                })
            except OSError:
                pass

            return UpdateCheckResult(
                status=status,
                checked_at_utc=now_str,
                update=info if status == "update_available" else None,
                error="" if status != "ignored_non_app" else reason,
                manual=manual,
            )
        except urllib.error.HTTPError as exc:
            msg = f"Błąd HTTP {exc.code} podczas sprawdzania aktualizacji."
            if exc.code == 403 or exc.code == 429:
                msg = "Przekroczono limit zapytań GitHub API. Spróbuj ponownie później."
            self._record_check_error(now_str, msg)
            return UpdateCheckResult(status="error", checked_at_utc=now_str, error=msg, manual=manual)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, UpdateError) as exc:
            msg = f"Nie można sprawdzić aktualizacji: {exc}"
            self._record_check_error(now_str, msg)
            return UpdateCheckResult(status="error", checked_at_utc=now_str, error=msg, manual=manual)
        finally:
            with self._lock:
                self._checking = False

    def _record_check_error(self, now_str: str, msg: str) -> None:
        try:
            update_app_preferences({
                "auto_update_last_check_utc": now_str,
                "auto_update_last_status": "error",
                "auto_update_last_error": msg[:300],
            })
        except OSError:
            pass

    def check_async(self, *, manual: bool = False, on_done: Callable[[UpdateCheckResult], None]) -> bool:
        """Start an update check in a daemon thread; returns False if already checking."""
        with self._lock:
            if self._checking or self._downloading:
                return False

        def _worker() -> None:
            res = self.check_now(manual=manual)
            try:
                on_done(res)
            except Exception:
                pass

        threading.Thread(target=_worker, name="AutoUpdateCheck", daemon=True).start()
        return True

    def cancel_download(self) -> None:
        self._cancel_event.set()

    def download_and_verify(
        self,
        update: UpdateInfo,
        *,
        on_progress: Optional[Callable[[int, int, float, str], None]] = None,
    ) -> Path:
        """Download the update EXE to ``.part``, verify checksum & SFX integrity, and return final path."""
        if is_store_managed_updates():
            raise UpdateError("Aktualizacje tej wersji są zarządzane przez Microsoft Store.")
        with self._lock:
            if self._downloading:
                raise UpdateError("Aktualizacja jest już pobierana.")
            self._downloading = True
            self._cancel_event.clear()

        proc_lock = _ProcessUpdateLock(self.updates_root / "update.lock")
        if not proc_lock.acquire():
            with self._lock:
                self._downloading = False
            raise UpdateError("Inna instancja SportCamHUD pobiera lub instaluje aktualizację.")

        part_path = self.updates_root / f"{update.asset_name}.part"
        final_path = self.updates_root / update.asset_name
        try:
            self.updates_root.mkdir(parents=True, exist_ok=True)

            # 1. Fetch expected SHA-256 checksum
            sha_text = self._fetch_bytes(update.sha256_url, kind="asset_initial", max_bytes=MAX_CHECKSUM_BYTES).decode("utf-8", "replace")
            expected_sha = parse_sha256_for_asset(sha_text, update.asset_name)
            if not expected_sha:
                raise UpdateError(f"Brak sumy kontrolnej SHA-256 dla pliku {update.asset_name}.")

            if final_path.is_file():
                ok_existing, _ = verify_sfx_executable(
                    final_path,
                    expected_size=update.asset_size,
                    expected_sha256=expected_sha,
                    expected_version=update.available_version,
                )
                if ok_existing:
                    with self._lock:
                        self._verified_installer_path = final_path
                        self._verified_sha256 = expected_sha
                    return final_path
                final_path.unlink(missing_ok=True)

            # 2. Optionally fetch portable_manifest.json for exact extracted size & version check
            extracted_size = update.extracted_size
            if update.manifest_url:
                try:
                    m_bytes = self._fetch_bytes(update.manifest_url, kind="asset_initial", max_bytes=MAX_MANIFEST_BYTES)
                    m_json = json.loads(m_bytes.decode("utf-8"))
                    m_ver = str(m_json.get("app_version") or "")
                    if parse_version(m_ver) is None or compare_versions(m_ver, update.available_version) != 0:
                        raise UpdateError(f"Niezgodność wersji manifestu wydania ({m_ver} != {update.available_version}).")
                    total_b = m_json.get("total_bytes")
                    if isinstance(total_b, int) and total_b > 0:
                        extracted_size = total_b
                except UpdateError:
                    raise
                except Exception:
                    pass

            # 3. Check free disk space BEFORE writing .part
            ok_space, space_msg = check_disk_space_for_update(
                self.updates_root,
                self.install_dir,
                update.asset_size,
                extracted_size,
                disk_usage_fn=self._disk_usage_fn,
            )
            if not ok_space:
                raise UpdateError(space_msg)

            # 4. Stream download into .part file
            part_path.unlink(missing_ok=True)
            validate_remote_url(update.download_url, kind="asset_initial", allowed_local_origin=self._allowed_local_origin)
            req = urllib.request.Request(
                update.download_url,
                headers={"Accept": "application/octet-stream", "User-Agent": _user_agent()},
            )
            opener = self._opener()
            downloaded = 0
            t_start = time.monotonic()
            last_report_t = 0.0

            with opener.open(req, timeout=30.0) as resp:
                validate_remote_url(resp.geturl(), kind="asset_redirect", allowed_local_origin=self._allowed_local_origin)
                with part_path.open("wb") as out:
                    while True:
                        if self._cancel_event.is_set():
                            raise UpdateCancelled("Pobieranie aktualizacji zostało anulowane.")
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        downloaded += len(chunk)
                        if downloaded > update.asset_size:
                            raise UpdateError("Pobierany plik przekroczył zadeklarowany rozmiar.")
                        out.write(chunk)
                        now_t = time.monotonic()
                        if on_progress and (now_t - last_report_t >= 0.1 or downloaded == update.asset_size):
                            elapsed = max(0.05, now_t - t_start)
                            speed = downloaded / elapsed
                            on_progress(downloaded, update.asset_size, speed, "downloading")
                            last_report_t = now_t

            if self._cancel_event.is_set():
                raise UpdateCancelled("Pobieranie aktualizacji zostało anulowane.")
            if downloaded != update.asset_size:
                raise UpdateError(
                    f"Pobieranie przerwane lub niekompletne ({downloaded} / {update.asset_size} B)."
                )

            # 5. Verify downloaded .part file completely BEFORE promoting to .exe
            if on_progress:
                on_progress(downloaded, update.asset_size, 0.0, "verifying")
            ok_verify, verify_err = verify_sfx_executable(
                part_path,
                expected_size=update.asset_size,
                expected_sha256=expected_sha,
                expected_version=update.available_version,
            )
            if not ok_verify:
                raise UpdateError(verify_err)

            part_path.replace(final_path)
            with self._lock:
                self._verified_installer_path = final_path
                self._verified_sha256 = expected_sha
            return final_path
        except Exception:
            part_path.unlink(missing_ok=True)
            raise
        finally:
            proc_lock.release()
            with self._lock:
                self._downloading = False

    def download_async(
        self,
        update: UpdateInfo,
        *,
        on_progress: Optional[Callable[[int, int, float, str], None]] = None,
        on_done: Callable[[Optional[Path], Optional[Exception]], None],
    ) -> bool:
        with self._lock:
            if self._downloading:
                return False

        def _worker() -> None:
            try:
                path = self.download_and_verify(update, on_progress=on_progress)
                on_done(path, None)
            except Exception as exc:
                on_done(None, exc)

        threading.Thread(target=_worker, name="AutoUpdateDownload", daemon=True).start()
        return True

    def launch_verified_installer(
        self,
        installer_path: Path,
        *,
        expected_sha256: Optional[str] = None,
        expected_version: Optional[str] = None,
        expected_size: Optional[int] = None,
        quiet: bool = False,
        wait_pid: Optional[int] = None,
    ) -> subprocess.Popen:
        """Final pre-exec check and detached launch of the verified SFX installer."""
        if is_store_managed_updates():
            raise UpdateError("Aktualizacje tej wersji są zarządzane przez Microsoft Store.")
        if not installer_path.is_file():
            raise UpdateError("Brak zweryfikowanego pliku instalatora.")
        sha_to_check = expected_sha256 or self._verified_sha256
        if not (sha_to_check and expected_version and expected_size):
            raise UpdateError("Brak pełnych metadanych weryfikacji instalatora.")
        ok, err = verify_sfx_executable(
            installer_path,
            expected_size=expected_size,
            expected_sha256=sha_to_check,
            expected_version=expected_version,
            verify_crc=False,
        )
        if not ok:
            raise UpdateError(err)

        pid = wait_pid if wait_pid is not None else os.getpid()
        cmd = [
            str(installer_path),
            "--sfx-update",
            f"--sfx-wait-pid={pid}",
            "--sfx-relaunch",
            "--sfx-cleanup-installer",
        ]
        if quiet:
            cmd.append("--sfx-quiet")

        env = dict(os.environ)
        env["SPORTCAMHUD_INSTALL_DIR"] = str(self.install_dir)

        creation_flags = 0
        if os.name == "nt":
            creation_flags = (
                getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            )
        return subprocess.Popen(
            cmd,
            cwd=str(installer_path.parent),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creation_flags,
        )


# ---------------------------------------------------------------------------
# Post-update startup marker & installer package cleanup
# ---------------------------------------------------------------------------

def handle_post_update_startup_tasks() -> None:
    """Signal successful GUI startup to the updater and clean up old update installers."""
    if is_store_managed_updates():
        return
    marker = os.environ.pop("SPORTCAMHUD_STARTUP_MARKER", "").strip()
    if marker:
        try:
            mp = Path(marker)
            mp.parent.mkdir(parents=True, exist_ok=True)
            mp.write_text("ok\n", encoding="utf-8")
        except OSError:
            pass

    cleanup_exe = os.environ.pop("SPORTCAMHUD_CLEANUP_INSTALLER", "").strip()
    upd_dir = updates_dir()
    if cleanup_exe or upd_dir.is_dir():
        def _cleanup_worker() -> None:
            targets: list[Path] = []
            if cleanup_exe:
                targets.append(Path(cleanup_exe))
            if upd_dir.is_dir():
                for item in upd_dir.iterdir():
                    if item.is_file() and (item.name.endswith(".exe") or item.name.endswith(".part")):
                        if item not in targets:
                            targets.append(item)
            for _ in range(30):
                remaining = []
                for p in targets:
                    if not p.exists():
                        continue
                    try:
                        p.unlink()
                    except OSError:
                        remaining.append(p)
                if not remaining:
                    break
                targets = remaining
                time.sleep(0.5)

        threading.Thread(target=_cleanup_worker, name="AutoUpdateCleanup", daemon=True).start()
