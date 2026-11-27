"""Local (wall-clock) time for the HUD clock, file names and GUI info.

Internal timestamps in SportCamHUD are UTC (naive datetimes are naive-UTC,
see ``multifile._as_naive_utc``).  The local time shown to the user is derived
*per instant* from a real time zone, so daylight-saving time follows the date
of the recording, not the date of the export.

A "timezone spec" is what flows through the render pipeline in the historic
``tz_offset_hours`` parameters.  It is picklable and JSON-serialisable:

* ``"Europe/Warsaw"`` (any IANA key)      -> ``zoneinfo.ZoneInfo`` (DST aware)
* ``"system"`` / ``None``                 -> the operating system zone
* ``int`` / ``float``                     -> legacy fixed offset in hours
  (kept only for compatibility with old callers and caches; never DST aware)

Resolution of the zone used for display (``resolve_display_timezone``):

1. environment ``SPORTCAMHUD_TIMEZONE`` (IANA key, ``system`` or ``UTC``),
2. layout ``global.display_timezone`` / ``display_timezone``,
3. the operating system zone, mapped to its IANA key when it can be
   identified (Windows registry ``TimeZoneKeyName``, ``TZ``), otherwise
   ``"system"`` (``datetime.astimezone()``, which applies the OS DST rules).

Nothing here hardcodes Poland: Europe/Warsaw is merely what a Polish Windows
installation resolves to.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from typing import Any, Optional, Union

TZ_ENV = "SPORTCAMHUD_TIMEZONE"
SYSTEM = "system"

TzSpec = Union[str, int, float, tzinfo, None]

# CLDR windowsZones "001" territory mapping for the Windows zones users of the
# application are realistically in.  An unknown zone falls back to "system".
_WINDOWS_TO_IANA = {
    "UTC": "UTC",
    "Coordinated Universal Time": "UTC",
    "GMT Standard Time": "Europe/London",
    "Greenwich Standard Time": "Atlantic/Reykjavik",
    "W. Europe Standard Time": "Europe/Berlin",
    "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw",
    "Romance Standard Time": "Europe/Paris",
    "GTB Standard Time": "Europe/Bucharest",
    "E. Europe Standard Time": "Europe/Chisinau",
    "FLE Standard Time": "Europe/Kiev",
    "Kaliningrad Standard Time": "Europe/Kaliningrad",
    "Belarus Standard Time": "Europe/Minsk",
    "Russian Standard Time": "Europe/Moscow",
    "Turkey Standard Time": "Europe/Istanbul",
    "Israel Standard Time": "Asia/Jerusalem",
    "Egypt Standard Time": "Africa/Cairo",
    "South Africa Standard Time": "Africa/Johannesburg",
    "Morocco Standard Time": "Africa/Casablanca",
    "Arabian Standard Time": "Asia/Dubai",
    "India Standard Time": "Asia/Calcutta",
    "SE Asia Standard Time": "Asia/Bangkok",
    "Singapore Standard Time": "Asia/Singapore",
    "China Standard Time": "Asia/Shanghai",
    "Tokyo Standard Time": "Asia/Tokyo",
    "Korea Standard Time": "Asia/Seoul",
    "W. Australia Standard Time": "Australia/Perth",
    "AUS Eastern Standard Time": "Australia/Sydney",
    "New Zealand Standard Time": "Pacific/Auckland",
    "Hawaiian Standard Time": "Pacific/Honolulu",
    "Alaskan Standard Time": "America/Anchorage",
    "Pacific Standard Time": "America/Los_Angeles",
    "US Mountain Standard Time": "America/Phoenix",
    "Mountain Standard Time": "America/Denver",
    "Central Standard Time": "America/Chicago",
    "Canada Central Standard Time": "America/Regina",
    "Eastern Standard Time": "America/New_York",
    "Atlantic Standard Time": "America/Halifax",
    "E. South America Standard Time": "America/Sao_Paulo",
    "Argentina Standard Time": "America/Buenos_Aires",
}


@lru_cache(maxsize=64)
def _zone(key: str) -> Optional[tzinfo]:
    if key.upper() == "UTC":
        return timezone.utc
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(key)
    except Exception:
        return None


def zoneinfo_available() -> bool:
    """True when the IANA database (OS or ``tzdata`` package) is usable."""
    return _zone("Europe/Warsaw") is not None and _zone("America/New_York") is not None


def tzdata_version() -> str:
    """Version of the bundled ``tzdata`` package (Windows has no system zoneinfo)."""
    try:
        import tzdata  # shipped with the portable runtime (tools/build_portable_release.py)
        return str(getattr(tzdata, "IANA_VERSION", "?"))
    except Exception:
        return "missing"


def _windows_zone_name() -> Optional[str]:
    if os.name != "nt":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as key:
            return str(winreg.QueryValueEx(key, "TimeZoneKeyName")[0]).strip("\x00 ") or None
    except Exception:
        return None


def _matches_system(zone: tzinfo) -> bool:
    """The mapped zone must agree with the OS on the current offsets."""
    try:
        for probe in (datetime(datetime.now().year, 1, 15, 12, tzinfo=timezone.utc),
                      datetime(datetime.now().year, 7, 15, 12, tzinfo=timezone.utc)):
            if probe.astimezone(zone).utcoffset() != probe.astimezone().utcoffset():
                return False
        return True
    except Exception:
        return False


@lru_cache(maxsize=1)
def system_timezone_key() -> str:
    """IANA key of the OS zone, or ``"system"`` when it cannot be identified."""
    tz_env = (os.environ.get("TZ") or "").strip()
    if tz_env and "/" in tz_env and _zone(tz_env) is not None:
        return tz_env
    win = _windows_zone_name()
    if win:
        iana = _WINDOWS_TO_IANA.get(win)
        zone = _zone(iana) if iana else None
        if zone is not None and _matches_system(zone):
            print(f"[TIMEZONE] system zone {win!r} -> {iana} (tzdata {tzdata_version()})", flush=True)
            return iana
    print(f"[TIMEZONE] system zone {win!r} not mapped to IANA (zoneinfo "
          f"{'ok' if zoneinfo_available() else 'unavailable'}, tzdata {tzdata_version()}); "
          f"using OS rules via astimezone()", flush=True)
    return SYSTEM


def normalize_spec(spec: TzSpec) -> TzSpec:
    """Validate a spec; an unknown IANA key degrades to the system zone."""
    if spec is None:
        return SYSTEM
    if isinstance(spec, bool):
        return SYSTEM
    if isinstance(spec, (int, float, tzinfo)):
        return spec
    text = str(spec).strip()
    if not text or text.lower() in ("system", "local", "auto"):
        return SYSTEM
    if _zone(text) is None:
        why = "unknown zone" if zoneinfo_available() else f"IANA database unavailable (tzdata {tzdata_version()})"
        print(f"[TIMEZONE] Cannot use time zone {text!r}: {why}; using the system zone", flush=True)
        return SYSTEM
    return "UTC" if text.upper() == "UTC" else text


def resolve_display_timezone(layout: Any = None) -> TzSpec:
    """Zone used for the HUD clock / local dates (see module docstring)."""
    env = (os.environ.get(TZ_ENV) or "").strip()
    if env:
        return normalize_spec(env)
    if isinstance(layout, dict):
        configured = layout.get("display_timezone")
        if not configured and isinstance(layout.get("global"), dict):
            configured = layout["global"].get("display_timezone")
        if configured:
            return normalize_spec(configured)
    return system_timezone_key()


def _as_aware_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def to_local(dt: datetime, spec: TzSpec) -> datetime:
    """UTC instant (naive = UTC) -> naive local wall-clock time."""
    if isinstance(spec, (int, float)) and not isinstance(spec, bool):
        base = dt.replace(tzinfo=None) if dt.tzinfo is None else _as_aware_utc(dt).replace(tzinfo=None)
        return base + timedelta(hours=float(spec))
    utc = _as_aware_utc(dt)
    spec = normalize_spec(spec)
    zone = spec if isinstance(spec, tzinfo) else (None if spec == SYSTEM else _zone(spec))
    try:
        local = utc.astimezone(zone) if zone is not None else utc.astimezone()
    except (OverflowError, OSError, ValueError):
        local = utc
    return local.replace(tzinfo=None)


def utc_offset(dt: datetime, spec: TzSpec) -> timedelta:
    """Offset (local - UTC) in effect at the UTC instant *dt*."""
    utc = _as_aware_utc(dt).replace(tzinfo=None)
    return to_local(dt, spec) - utc


def offset_label(offset: timedelta) -> str:
    total = int(offset.total_seconds() // 60)
    if total == 0:
        return "UTC"
    sign = "+" if total > 0 else "-"
    hours, minutes = divmod(abs(total), 60)
    return f"UTC{sign}{hours}" if not minutes else f"UTC{sign}{hours}:{minutes:02d}"


def describe(spec: TzSpec) -> str:
    spec = normalize_spec(spec)
    if isinstance(spec, (int, float)):
        return f"fixed {float(spec):+.2f}h"
    if isinstance(spec, tzinfo):
        return str(spec)
    return spec


def cache_token(spec: TzSpec) -> str:
    """Stable identity of a spec for cache keys (``system`` includes its rules)."""
    spec = normalize_spec(spec)
    if isinstance(spec, (int, float)):
        return f"fixed:{float(spec):.4f}"
    if isinstance(spec, tzinfo):
        return f"tzinfo:{spec}"
    if spec == SYSTEM:
        year = datetime.now().year
        offs = [utc_offset(datetime(year, m, 15, 12), SYSTEM).total_seconds() for m in (1, 7)]
        return f"system:{_windows_zone_name() or os.environ.get('TZ', '')}:{offs[0]:.0f}:{offs[1]:.0f}"
    return f"iana:{spec}"


def spec_to_json(spec: TzSpec) -> Union[str, float]:
    spec = normalize_spec(spec)
    if isinstance(spec, (int, float)):
        return float(spec)
    if isinstance(spec, tzinfo):
        return str(getattr(spec, "key", None) or SYSTEM)
    return spec


def local_texts(dt: datetime, spec: TzSpec) -> tuple[str, str]:
    """``("%Y-%m-%d", "%H:%M:%S")`` of the local time of UTC instant *dt*."""
    local = to_local(dt, spec)
    return local.strftime("%Y-%m-%d"), local.strftime("%H:%M:%S")
