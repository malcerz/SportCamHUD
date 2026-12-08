"""Central environment variable compatibility layer for SportCamHUD (SC_H_* / TELEM_*).

Priority for reads:
    1. ``SC_H_<NAME>``
    2. ``TELEM_<NAME>`` (legacy compatibility fallback)
    3. ``default``

Presence checks (``key in env``) preserve empty strings (``""``), ``"0"``,
``"false"``, and unset (``None``) semantics without falsy coercion.

Current native DLLs still read ``TELEM_*`` via C ``getenv()`` across UCRT/MSVC
CRTs and spawned child processes. Helpers here synchronize ``SC_H_*`` overrides
into ``TELEM_*`` both for child-process environment dictionaries and for
in-process Win32 / loaded-CRT environment tables before DLL load/invocation.
"""

from __future__ import annotations

import ctypes
import os
import sys
from typing import Mapping, MutableMapping

SC_H_ENV_PREFIX = "SC_H_"
SC_H_LEGACY_ENV_PREFIX = "TELEM_"

_LOADED_CRT_CANDIDATES = (
    "ucrtbase.dll",
    "api-ms-win-crt-environment-l1-1-0.dll",
    "msvcrt.dll",
    "msvcr120.dll",
    "msvcr110.dll",
    "msvcr100.dll",
)


def sc_h_env_names(name: str) -> tuple[str, str]:
    """Return ``(SC_H_<NAME>, TELEM_<NAME>)`` for a suffix or prefixed key."""
    raw = str(name).strip()
    if raw.startswith(SC_H_ENV_PREFIX):
        suffix = raw[len(SC_H_ENV_PREFIX):]
    elif raw.startswith(SC_H_LEGACY_ENV_PREFIX):
        suffix = raw[len(SC_H_LEGACY_ENV_PREFIX):]
    else:
        suffix = raw
    return f"{SC_H_ENV_PREFIX}{suffix}", f"{SC_H_LEGACY_ENV_PREFIX}{suffix}"


def sc_h_env(
    name: str,
    default: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve an env var with priority ``SC_H_*`` > ``TELEM_*`` > ``default``.

    Uses explicit membership checks so ``""``, ``"0"``, and ``"false"`` are
    treated as explicitly set values rather than falling through.
    """
    src = os.environ if env is None else env
    sc_key, legacy_key = sc_h_env_names(name)
    if sc_key in src:
        return src[sc_key]
    if legacy_key in src:
        return src[legacy_key]
    return default


def sc_h_env_has(
    name: str,
    *,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return True if either ``SC_H_<NAME>`` or ``TELEM_<NAME>`` is set."""
    src = os.environ if env is None else env
    sc_key, legacy_key = sc_h_env_names(name)
    return sc_key in src or legacy_key in src


def _propagate_windows_crt_env(key: str, value: str | None) -> None:
    """Push an env var change to Win32 PEB and every already-loaded CRT."""
    if sys.platform != "win32":
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        set_env = getattr(kernel32, "SetEnvironmentVariableW", None)
        if set_env is not None:
            set_env.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
            set_env.restype = ctypes.c_int
        get_mod = getattr(kernel32, "GetModuleHandleW", None)
        get_mod.argtypes = [ctypes.c_wchar_p]
        get_mod.restype = ctypes.c_void_p
        crt_val = "" if value is None else value
        for dll_name in _LOADED_CRT_CANDIDATES:
            handle = get_mod(dll_name) if get_mod is not None else None
            if not handle:
                continue
            try:
                crt = ctypes.CDLL(dll_name, handle=handle)
                wputenv_s = getattr(crt, "_wputenv_s", None)
                if wputenv_s is not None:
                    wputenv_s.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
                    wputenv_s.restype = ctypes.c_int
                    wputenv_s(key, crt_val)
                    continue
                putenv = getattr(crt, "_putenv", None)
                if putenv is not None:
                    putenv.argtypes = [ctypes.c_char_p]
                    putenv.restype = ctypes.c_int
                    putenv(f"{key}={crt_val}".encode("utf-8", errors="replace"))
            except OSError:
                continue
        # CRT setters interpret an empty value as deletion. Restore the exact
        # Win32 value last so native readers can distinguish empty from unset.
        if set_env is not None:
            set_env(key, value)
    except Exception:
        pass


def sc_h_env_set(
    name: str,
    value: str,
    *,
    sync_legacy: bool = True,
    propagate_crt: bool = True,
) -> None:
    """Set ``SC_H_<NAME>`` (and optionally ``TELEM_<NAME>``) in the process env."""
    sc_key, legacy_key = sc_h_env_names(name)
    text = str(value)
    os.environ[sc_key] = text
    if propagate_crt:
        _propagate_windows_crt_env(sc_key, text)
    if sync_legacy:
        os.environ[legacy_key] = text
        if propagate_crt:
            _propagate_windows_crt_env(legacy_key, text)


def sc_h_env_pop(
    name: str,
    *,
    include_legacy: bool = True,
    propagate_crt: bool = True,
) -> str | None:
    """Remove ``SC_H_<NAME>`` (and optionally ``TELEM_<NAME>``) from process env."""
    sc_key, legacy_key = sc_h_env_names(name)
    sc_val = os.environ.pop(sc_key, None)
    if propagate_crt:
        _propagate_windows_crt_env(sc_key, None)
    legacy_val = None
    if include_legacy:
        legacy_val = os.environ.pop(legacy_key, None)
        if propagate_crt:
            _propagate_windows_crt_env(legacy_key, None)
    return sc_val if sc_val is not None else legacy_val


def sc_h_sync_legacy_env(
    env: MutableMapping[str, str] | None = None,
    *,
    propagate_crt: bool = False,
) -> MutableMapping[str, str]:
    """Mirror active ``SC_H_*`` variables into ``TELEM_*`` for legacy DLLs/children.

    When ``env`` is provided (e.g. a copy passed to ``subprocess.Popen``), only
    that mapping is mutated so the parent process environment is untouched.
    When ``env`` is ``None``, updates ``os.environ`` (and Win32/loaded CRTs
    when ``propagate_crt=True``).
    """
    target: MutableMapping[str, str] = os.environ if env is None else env
    updates: list[tuple[str, str]] = []
    for key, val in list(target.items()):
        if key.startswith(SC_H_ENV_PREFIX):
            suffix = key[len(SC_H_ENV_PREFIX):]
            if not suffix:
                continue
            legacy_key = f"{SC_H_LEGACY_ENV_PREFIX}{suffix}"
            if target.get(legacy_key) != val:
                updates.append((legacy_key, val))

    for legacy_key, val in updates:
        if val == "" and env is not None:
            # On Windows CreateProcess/CRT, an empty SC_H_* should prevent a
            # stale inherited TELEM_* from reaching C getenv() in the child.
            target[legacy_key] = ""
        else:
            target[legacy_key] = val
        if env is None and propagate_crt:
            _propagate_windows_crt_env(legacy_key, val)

    if env is None and propagate_crt:
        for key, val in list(target.items()):
            if key.startswith(SC_H_ENV_PREFIX):
                _propagate_windows_crt_env(key, val)
    return target


def sc_h_sync_dll_env() -> None:
    """Propagate all active ``SC_H_*`` overrides to legacy DLLs and CRTs."""
    sc_h_sync_legacy_env(None, propagate_crt=True)
