"""Esri BYOK transport. No secret-bearing URL or server error text escapes here.

Call network methods only from workers. Credentials are read on each request so
replacement/deletion takes effect without restarting. No persistent tile cache.
"""
from __future__ import annotations

import io
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from PIL import Image
from src.integrations.credential_store import get_map_api_key


def get_esri_user_context() -> str:
    """Non-reversible fingerprint of the active Esri API key to isolate user context without storing secrets."""
    from src.integrations.credential_store import get_map_api_key, clean_map_api_key
    key = get_map_api_key("esri")
    if not key:
        return "anonymous"
    clean = clean_map_api_key(key)
    if not clean:
        return "anonymous"
    import hashlib
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]


def parse_http_cache_headers(headers) -> tuple[float | None, str | None, str | None, bool, bool]:
    """Conservative HTTP freshness, accounting for Date and Age."""
    import email.utils
    now = time.time()
    headers = headers or {}
    values = {str(k).lower(): str(v) for k, v in headers.items()}
    directives = {}
    for item in values.get('cache-control', '').split(','):
        name, sep, value = item.strip().partition('=')
        if name:
            directives[name.strip().lower()] = value.strip().strip('"') if sep else None
    no_store, no_cache = 'no-store' in directives, 'no-cache' in directives
    def date(name):
        try:
            return email.utils.parsedate_to_datetime(values[name]).timestamp()
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
    server_date = date('date')
    try:
        age = max(0.0, float(values.get('age', '0')))
    except ValueError:
        age = 0.0
    age = max(age, max(0.0, now - server_date) if server_date is not None else 0.0)
    lifetime = None
    try:
        lifetime = max(0.0, float(directives['max-age']))
    except (KeyError, ValueError, TypeError):
        exp = date('expires')
        if exp is not None:
            lifetime = max(0.0, exp - (server_date if server_date is not None else now))
    expiry = now - 1 if no_cache or lifetime is None else now + lifetime - age
    return expiry, values.get('etag'), values.get('last-modified'), no_store, no_cache

SERVICE = "https://ibasemaps-api.arcgis.com/arcgis/rest/services/World_Imagery/MapServer"
STYLE = "https://basemapstyles-api.arcgis.com/arcgis/rest/services/styles/v2/styles/arcgis/imagery/standard"
INSTRUCTIONS = "https://developers.arcgis.com/documentation/security-and-authentication/api-key-authentication/"


class EsriError(Exception):
    """Contains only an allowlisted, user-facing message."""


def error_message(code: Any, message: str = "") -> str:
    # Inspect but never display raw responses: proxies can echo credentials.
    if isinstance(code, str) and not message:
        message = code
        code = 0
    else:
        try:
            code = int(code)
        except (ValueError, TypeError):
            code = 0
    msg_low = str(message).lower()
    if "expir" in msg_low:
        return "Klucz wygasł"
    if "basemap" in msg_low or "premium:user:basemaps" in msg_low:
        return "Brak uprawnień do map bazowych Esri (wymagane uprawnienie premium:user:basemaps)"
    if code == 401 or "token invalid" in msg_low or "invalid token" in msg_low:
        return "Nieprawidłowy klucz Esri (HTTP 401)"
    if code == 403:
        if "privilege" in msg_low or "permission" in msg_low or "scope" in msg_low:
            return "Brak uprawnień do map bazowych Esri (wymagane uprawnienie premium:user:basemaps)"
        return "Brak uprawnień Esri (HTTP 403)"
    if code == 498:
        return "Nieprawidłowy klucz lub klucz wygasł (błąd 498)"
    if code == 499:
        return "Brak klucza (wymagana autoryzacja Esri, błąd 499)"
    if code == 400:
        return "Nieprawidłowe żądanie (HTTP 400)"
    if code == 429:
        return "Limit zapytań Esri (HTTP 429) — spróbuj później"
    if code >= 500:
        return "Błąd usługi Esri (HTTP 5xx)"
    return f"Błąd odpowiedzi Esri ({code})" if code else "Nieprawidłowa odpowiedź Esri"


class EsriClient:
    def __init__(self):
        self._fetch_lock = threading.Lock()
        self._lock = threading.RLock()
        self.generation = 0
        self._validated_key = None
        self._status = "Brak klucza"
        self._retry_at = 0.0
        self.attribution = ""
        # (z, x, y) -> (encoded bytes, decoded RGBA or None). Session memory
        # only. Tiles pinned by the project preparation (the exact set the
        # Preview/export of the loaded project displays) are never evicted;
        # all other tiles keep the bounded 256-entry FIFO.
        self._tiles = {}
        self._pinned = set()
        self._decoded = []  # FIFO of keys whose RGBA is kept decoded
        self.layout_error = ""
        self.last_fetch_failure = ""

    def clear_ram(self):
        """Purge all in-memory tile buffers and decoded RGBA images."""
        with self._lock:
            self._tiles.clear()
            self._pinned.clear()
            self._decoded.clear()

    def credentials_changed(self):
        # Never wait on the network lock in the GUI thread.
        self.generation += 1
        self._validated_key = None
        self._retry_at = 0.0
        self.attribution = ""
        self._tiles.clear()
        self._pinned = set()
        self._decoded = []
        self.layout_error = ""
        self._status = "Klucz zapisany — sprawdź połączenie" if get_map_api_key("esri") else "Brak klucza"

    @property
    def status(self):
        if not get_map_api_key("esri"):
            return "Brak klucza — Ustawienia → Integracje → Esri World Imagery"
        if self._status == "Brak klucza":
            return "Klucz zapisany — sprawdź połączenie"
        return self._status + (" — " + self.layout_error if self.layout_error else "")

    # ── session tile store ─────────────────────────────────────────────
    _UNPINNED_LIMIT = 256
    _DECODED_LIMIT = 256

    def _store(self, tile_key, data, rgba=None):
        """Insert one tile; caller holds ``_lock``."""
        tile_key = (int(tile_key[0]), int(tile_key[1]), int(tile_key[2]))
        if tile_key not in self._tiles and tile_key not in self._pinned:
            unpinned = [k for k in self._tiles if k not in self._pinned]
            while len(unpinned) >= self._UNPINNED_LIMIT:
                self._drop(unpinned.pop(0))
        self._tiles[tile_key] = (data, None)
        if rgba is not None:
            self._keep_decoded(tile_key, rgba)

    def _drop(self, tile_key):
        self._tiles.pop(tile_key, None)
        if tile_key in self._decoded:
            self._decoded.remove(tile_key)

    def _keep_decoded(self, tile_key, rgba):
        data = self._tiles[tile_key][0]
        self._tiles[tile_key] = (data, rgba)
        if tile_key in self._decoded:
            self._decoded.remove(tile_key)
        self._decoded.append(tile_key)
        while len(self._decoded) > self._DECODED_LIMIT:
            old = self._decoded.pop(0)
            if old in self._tiles:
                self._tiles[old] = (self._tiles[old][0], None)

    def pin(self, keys):
        """Replace the pinned set: the exact tiles of the prepared project."""
        with self._lock:
            self._pinned = {(int(z), int(x), int(y)) for z, x, y in keys}

    def pinned_count(self):
        with self._lock:
            return len(self._pinned)

    def has_tiles(self, keys, *, fresh_only=False):
        """Network-free: which of ``keys`` this session or the disk cache holds for the current key.

        By default a stored tile counts while it is usable (key-bound, within
        the 30-day ``cache_max_age``), even after its short HTTP max-age; with
        ``fresh_only`` only tiles that need no revalidation count.
        """
        key = get_map_api_key("esri")
        if not key:
            return set()
        if not self._validated_key or self._validated_key != key:
            # Offline start: the persistent disk cache of this key (its
            # user_context hash) stays usable without contacting Esri.
            if fresh_only:
                return set()
            return self._disk_usable_keys(keys)
        with self._lock:
            have = set()
            to_check_disk = []
            for z, x, y in keys:
                tk = (int(z), int(x), int(y))
                to_check_disk.append(tk)
            if to_check_disk:
                try:
                    from src.moving_map import get_shared_tile_cache
                    cache = get_shared_tile_cache()
                    uctx = get_esri_user_context()
                    batch_meta = cache.get_tiles_metadata_batch(
                        to_check_disk, "satellite", user_context=uctx, include_data=True
                    )
                    for tk in to_check_disk:
                        meta = batch_meta.get(tk)
                        if meta and meta.get("user_context") == uctx and meta.get("data"):
                            if fresh_only:
                                ok = not cache._is_expired("satellite", meta.get("cached_at"), meta.get("expires_at"))
                            else:
                                ok = cache._is_usable("satellite", meta.get("cached_at"), meta.get("expires_at"))
                            if ok:
                                self._store(tk, meta["data"])
                                have.add(tk)
                except Exception:
                    pass
            return have

    def _disk_usable_keys(self, keys):
        """Usable disk tiles of the current key without a validated session (no network)."""
        have = set()
        try:
            from src.moving_map import get_shared_tile_cache
            cache = get_shared_tile_cache()
            uctx = get_esri_user_context()
            batch_meta = cache.get_tiles_metadata_batch(
                keys, "satellite", user_context=uctx, include_data=False
            )
            for tk, meta in batch_meta.items():
                if (meta and meta.get("user_context") == uctx and meta.get("has_data")
                        and cache._is_usable("satellite", meta.get("cached_at"), meta.get("expires_at"))):
                    have.add(tk)
        except Exception:
            pass
        return have

    def _stale_disk_data(self, z, x, y):
        """Stored bytes of a usable (possibly HTTP-stale) tile of the current key, else None."""
        try:
            from src.moving_map import get_shared_tile_cache
            cache = get_shared_tile_cache()
            meta = cache.get_tile_metadata(int(z), int(x), int(y), "satellite")
            if (meta and meta.get("user_context") == get_esri_user_context() and meta.get("data")
                    and cache._is_usable("satellite", meta.get("cached_at"), meta.get("expires_at"))):
                return meta["data"]
        except Exception:
            pass
        return None

    def session_bytes(self, keys=None):
        with self._lock:
            items = self._tiles.items() if keys is None else (
                (k, self._tiles[k]) for k in keys if k in self._tiles)
            return sum(len(value[0]) for _, value in items)

    def _request(self, url, key, extra_headers=None, return_headers=False, **kwargs):
        # Prepare-on-load contract: an export never touches the network.
        from src.project_preparation import contract, ExportNetworkForbidden
        try:
            contract.guard_network("esri")
        except ExportNetworkForbidden as exc:
            raise EsriError(str(exc)) from None
        # Respect user's map online/offline preference as well.
        from src.moving_map import is_map_network_allowed
        if not is_map_network_allowed():
            raise EsriError("Pobieranie kafelków map z internetu jest wyłączone (tryb tylko z lokalnego cache)")

        from src.integrations.credential_store import clean_map_api_key
        key = clean_map_api_key(key)
        if not key:
            raise EsriError("Brak klucza")
        if "\n" in key or "\r" in key or " " in key:
            raise EsriError("Nieprawidłowy format klucza (niedozwolone znaki)")

        # The World Imagery MapServer did not accept Bearer headers in live
        # probes (499); its documented transport is a token query parameter.
        # The style service supports Bearer and echoToken=false.
        if url.startswith(SERVICE):
            url += ("&" if "?" in url else "?") + "token=" + quote(key, safe="")
        req_headers = {"Authorization": "Bearer " + key, "User-Agent": "SportCamHUD/1.0"}
        if extra_headers:
            req_headers.update(extra_headers)
        opener = kwargs.get("opener")
        from src.gui.map_viewport_prefetch import SC_H_PREVIEW_TILES_THREAD
        if opener is None and threading.current_thread().name == SC_H_PREVIEW_TILES_THREAD:
            from src.gui.map_viewport_prefetch import preview_viewport_prefetch
            opener = preview_viewport_prefetch.opener
        request = urllib.request.Request(url, headers=req_headers)
        open_call = opener.open if opener is not None else urllib.request.urlopen
        try:
            with open_call(request, timeout=8) as response:
                headers = getattr(response, "headers", None)
                ct = (headers.get("Content-Type", "") if headers else "").lower()
                data = response.read()
            if "text/html" in ct or data.lstrip().lower().startswith((b"<!doctype", b"<html", b"<head", b"<body")):
                raise EsriError("Odpowiedź HTML (błąd proxy lub logowanie w sieci)")
            if data.lstrip().startswith(b"{"):
                try:
                    body = json.loads(data)
                except Exception:
                    raise EsriError("Uszkodzona odpowiedź JSON z serwera Esri") from None
                if isinstance(body, dict) and "error" in body:
                    err = body["error"] or {}
                    msg = str(err.get("message", ""))
                    details = " ".join(str(d) for d in err.get("details", []))
                    combined = f"{msg} {details}"
                    raise EsriError(error_message(int(err.get("code", 0)), combined))
            if return_headers:
                return data, headers
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and return_headers:
                return None, getattr(exc, "headers", None)
            err_data = b""
            try:
                err_data = exc.read()
            except Exception:
                pass
            exc_h = getattr(exc, "headers", None)
            ct = (exc_h.get("Content-Type", "") if exc_h else "").lower()
            if "text/html" in ct or err_data.lstrip().lower().startswith((b"<!doctype", b"<html")):
                raise EsriError(f"Błąd HTTP {exc.code} (odpowiedź HTML — możliwe proxy lub błąd bramy)") from None
            combined = str(exc.reason or "")
            code = exc.code
            if err_data.lstrip().startswith(b"{"):
                try:
                    parsed = json.loads(err_data)
                    if isinstance(parsed, dict) and "error" in parsed:
                        err_obj = parsed["error"] or {}
                        code = int(err_obj.get("code", exc.code))
                        combined = f"{err_obj.get('message', '')} {' '.join(str(d) for d in err_obj.get('details', []))}"
                except Exception:
                    pass
            raise EsriError(error_message(code, combined)) from None
        except (socket.timeout, TimeoutError):
            raise EsriError("Przekroczono czas połączenia z Esri") from None
        except urllib.error.URLError:
            raise EsriError("Brak internetu lub błąd połączenia z Esri") from None
        except EsriError:
            raise
        except ValueError as exc:
            raise EsriError("Nieprawidłowy format klucza lub nagłówka żądania") from None
        except Exception as exc:
            from src.sc_h_env import sc_h_env
            if sc_h_env("ESRI_TRACE") == "1":  # diagnostics only; the URL token is not printed
                import traceback
                print("[ESRI TRACE] " + "".join(traceback.format_exception_only(type(exc), exc)).strip()
                      .replace(quote(key, safe=""), "<token>"), flush=True)
                traceback.print_tb(exc.__traceback__)
            raise EsriError(f"Błąd odpowiedzi Esri ({type(exc).__name__})") from None

    def _validate(self, key, opener=None):
        if self._validated_key == key:
            return
        from src.integrations.credential_store import clean_map_api_key
        key = clean_map_api_key(key)
        if not key:
            raise EsriError("Brak klucza")
        kw = {"opener": opener} if opener is not None else {}
        raw_meta = self._request(SERVICE + "?f=json", key, **kw)
        try:
            metadata = json.loads(raw_meta)
        except Exception:
            raise EsriError("Uszkodzona odpowiedź JSON z serwera Esri")
        if not isinstance(metadata, dict):
            raise EsriError("Nieobsługiwany format metadanych Esri")
        info = metadata.get("tileInfo", {})
        sr = info.get("spatialReference", {})
        if (info.get("rows"), info.get("cols")) != (256, 256) or sr.get("latestWkid", sr.get("wkid")) not in (3857, 102100):
            raise EsriError("Nieobsługiwany układ kafelków Esri")
        raw_style = self._request(STYLE + "?f=json&echoToken=false", key, **kw)
        try:
            style = json.loads(raw_style)
        except Exception:
            raise EsriError("Uszkodzony styl Esri")
        if not isinstance(style, dict):
            raise EsriError("Nieobsługiwany format stylu Esri")
        # Only take attribution, never retain a style document (may contain a token).
        from html import unescape
        import re
        credits = [source.get("attribution", "") for source in style.get("sources", {}).values() if isinstance(source, dict)]
        credits = list(dict.fromkeys(unescape(re.sub(r"<[^>]*>", "", c)).strip() for c in credits if c))
        credit = "; ".join(credits) or metadata.get("copyrightText", "")
        if not credit or key in credit:
            raise EsriError("Brak poprawnej atrybucji Esri")
        if "Vantor" in credit and "Earthstar" in credit:
            self.attribution = "Powered by Esri. Source: Esri, Vantor, | Earthstar Geographics, and the GIS User Community"
        else:
            self.attribution = "Powered by Esri | " + credit
        self._validated_key = key

    def tile(self, z, x, y, *, force=False, opener=None):
        with self._lock:
            key = get_map_api_key("esri")
            if not key:
                self._status = "Brak klucza"
                raise EsriError(self.status)
            if not force and time.monotonic() < self._retry_at:
                stale = self._stale_disk_data(z, x, y) if not _is_credential_error(self._status) else None
                if stale is not None:
                    self._store((int(z), int(x), int(y)), stale)
                    return stale
                raise EsriError(self._status)

            from src.moving_map import get_shared_tile_cache
            cache = get_shared_tile_cache()
            uctx = get_esri_user_context()
            meta = cache.get_tile_metadata(int(z), int(x), int(y), "satellite")
            if meta and meta.get("user_context") != uctx:
                meta = None

            if not force and self._validated_key == key and meta and meta.get("user_context") == uctx:
                if not cache._is_expired("satellite", meta.get("cached_at"), meta.get("expires_at")) and meta.get("data"):
                    data = meta["data"]
                    try:
                        with Image.open(io.BytesIO(data)) as img:
                            self._store((int(z), int(x), int(y)), data, img.convert("RGBA"))
                        return data
                    except Exception:
                        pass

            from src.moving_map import is_map_network_allowed
            if not is_map_network_allowed():
                if not force and meta and meta.get("data") and cache._is_usable("satellite", meta.get("cached_at"), meta.get("expires_at")):
                    data = meta["data"]
                    self._store((int(z), int(x), int(y)), data)
                    return data
                from src.project_preparation import contract, ExportNetworkForbidden
                try:
                    contract.guard_network("esri")
                except ExportNetworkForbidden as exc:
                    raise EsriError(str(exc)) from None
                raise EsriError("Pobieranie kafelków map z internetu jest wyłączone (tryb tylko z lokalnego cache)")

            try:
                if opener is not None:
                    self._validate(key, opener=opener)
                else:
                    self._validate(key)
                url = f"{SERVICE}/tile/{int(z)}/{int(y)}/{int(x)}"
                extra_headers = {}
                if meta:
                    if meta.get("etag"):
                        extra_headers["If-None-Match"] = meta["etag"]
                    if meta.get("last_modified"):
                        extra_headers["If-Modified-Since"] = meta["last_modified"]

                req_kw = {"opener": opener} if opener is not None else {}
                res_data, res_headers = self._request(url, key, extra_headers=extra_headers, return_headers=True, **req_kw)

                if res_data is None:
                    # 304 Not Modified
                    if meta and meta.get("data"):
                        expires_at, etag, last_mod, no_store, no_cache = parse_http_cache_headers(res_headers)
                        data = meta["data"]
                        if no_store:
                            cache.delete_tile(int(z), int(x), int(y), "satellite")
                            self._drop((int(z), int(x), int(y)))
                        else:
                            cache.touch(int(z), int(x), int(y), "satellite", time.time(), expires_at, etag=etag, last_modified=last_mod)
                            if not no_cache and expires_at > time.time():
                                with Image.open(io.BytesIO(data)) as img:
                                    self._store((int(z), int(x), int(y)), data, img.convert("RGBA"))
                        self._status = "Połączono"
                        return data

                data = res_data
                with Image.open(io.BytesIO(data)) as image:
                    if image.size != (256, 256) or image.format not in ("JPEG", "PNG"):
                        raise EsriError("Nieobsługiwany format kafelka Esri")
                    image.load()

                if get_map_api_key("esri") != key:
                    raise EsriError("Klucz został zmieniony — ponów połączenie")

                self._status = "Połączono"
                expires_at, etag, last_mod, no_store, no_cache = parse_http_cache_headers(res_headers)
                if no_cache and expires_at is None:
                    expires_at = time.time()
                if no_store:
                    cache.delete_tile(int(z), int(x), int(y), "satellite")
                    self._drop((int(z), int(x), int(y)))
                else:
                    cache.put(
                        int(z), int(x), int(y), "satellite", data,
                        cached_at=time.time(),
                        expires_at=expires_at,
                        etag=etag,
                        last_modified=last_mod,
                        user_context=uctx,
                        no_store=no_store,
                    )
                if not no_store and not no_cache:
                    with Image.open(io.BytesIO(data)) as image:
                        self._store((int(z), int(x), int(y)), data, image.convert("RGBA"))
                return data
            except EsriError as exc:
                if _is_credential_error(str(exc)):
                    self.generation += 1
                    self._tiles.clear()
                    self._pinned = set()
                    self._decoded = []
                self._status = str(exc)
                self._retry_at = time.monotonic() + 30
                if not _is_credential_error(str(exc)):
                    stale = self._stale_disk_data(z, x, y)
                    if stale is not None:  # stale-if-error: keep the persistent tile
                        self._store((int(z), int(x), int(y)), stale)
                        return stale
                raise
            except Exception as exc:
                self._status = f"Błąd przetwarzania kafelka Esri ({type(exc).__name__})"
                self._retry_at = time.monotonic() + 30
                stale = self._stale_disk_data(z, x, y)
                if stale is not None:
                    self._store((int(z), int(x), int(y)), stale)
                    return stale
                raise EsriError(self._status) from None

    def fetch_tiles(self, keys, *, max_workers=6, stats=None, cancel_check=None):
        # Deduplicate overlapping startup/broker batches before checking misses.
        with self._fetch_lock:
            return self._fetch_tiles(keys, max_workers=max_workers, stats=stats, cancel_check=cancel_check)

    def _fetch_tiles(self, keys, *, max_workers=6, stats=None, cancel_check=None):
        """Fetch exactly ``keys`` [(z, x, y)] concurrently into the session cache."""
        stats = stats if stats is not None else {}
        t_begin = time.perf_counter()
        if cancel_check is not None and not cancel_check():
            return 0
        key = get_map_api_key("esri")
        if not key:
            return 0
        from src.moving_map import is_map_network_allowed
        if not is_map_network_allowed():
            usable_keys = self._disk_usable_keys(keys)
            return len(usable_keys)
        with self._lock:
            stats["lock_wait_ms"] = (time.perf_counter() - t_begin) * 1000.0
            if time.monotonic() < self._retry_at:
                return 0
            t_validate = time.perf_counter()
            try:
                self._validate(key)
            except EsriError as exc:
                self._status = str(exc)
                if _is_credential_error(str(exc)):
                    self._retry_at = time.monotonic() + 300
                else:
                    self._retry_at = time.monotonic() + 30
                return 0
            except Exception as exc:
                self._status = f"Błąd walidacji Esri ({type(exc).__name__})"
                self._retry_at = time.monotonic() + 30
                return 0
            stats["validate_ms"] = (time.perf_counter() - t_validate) * 1000.0
            generation = self.generation
            from src.moving_map import get_shared_tile_cache
            cache = get_shared_tile_cache()
            uctx = get_esri_user_context()
            to_fetch = []
            for tk in list(dict.fromkeys((int(z), int(x), int(y)) for z, x, y in keys)):
                z, x, y = tk
                meta = cache.get_tile_metadata(z, x, y, "satellite")
                if meta and meta.get("user_context") == uctx and not cache._is_expired("satellite", meta.get("cached_at"), meta.get("expires_at")):
                    if meta.get("data"):
                        self._store(tk, meta["data"])
                        continue
                to_fetch.append(tk)
            missing = to_fetch
        stats["missing"] = len(missing)
        if not missing or (cancel_check is not None and not cancel_check()):
            with self._lock:
                self._status = "Połączono"
            return len(keys)
        t_requests = time.perf_counter()

        failures = []
        abort_event = threading.Event()

        def fetch(tile_key):
            z, x, y = tile_key
            try:
                meta = cache.get_tile_metadata(z, x, y, "satellite")
                if meta and meta.get("user_context") != uctx:
                    meta = None
                extra_headers = {}
                if meta:
                    if meta.get("etag"):
                        extra_headers["If-None-Match"] = meta["etag"]
                    if meta.get("last_modified"):
                        extra_headers["If-Modified-Since"] = meta["last_modified"]
                res_data, res_headers = self._request(
                    f"{SERVICE}/tile/{z}/{y}/{x}", key, extra_headers=extra_headers, return_headers=True
                )
                if res_data is None:
                    # 304 Not Modified
                    if meta and meta.get("data"):
                        expires_at, etag, last_mod, no_store, no_cache = parse_http_cache_headers(res_headers)
                        if no_store:
                            cache.delete_tile(z, x, y, "satellite", user_context=uctx)
                        else:
                            cache.touch(z, x, y, "satellite", time.time(), expires_at, etag=etag, last_modified=last_mod, user_context=uctx)
                        return tile_key, meta["data"], None, _reusable(no_store, no_cache, expires_at)
                data = res_data
                with Image.open(io.BytesIO(data)) as image:
                    if image.size != (256, 256) or image.format not in ("JPEG", "PNG"):
                        return None
                    image.load()
                expires_at, etag, last_mod, no_store, no_cache = parse_http_cache_headers(res_headers)
                if no_cache and expires_at is None:
                    expires_at = time.time()
                if no_store:
                    cache.delete_tile(z, x, y, "satellite", user_context=uctx)
                else:
                    cache.put(
                        z, x, y, "satellite", data,
                        cached_at=time.time(),
                        expires_at=expires_at,
                        etag=etag,
                        last_modified=last_mod,
                        user_context=uctx,
                        no_store=no_store,
                    )
                return tile_key, data, None, _reusable(no_store, no_cache, expires_at)
            except (socket.timeout, TimeoutError, urllib.error.URLError) as exc:
                with results_lock:
                    failures.append(str(exc))
                return None
            except EsriError as exc:
                with results_lock:
                    failures.append(str(exc))
                    if _is_credential_error(str(exc)):
                        abort_event.set()
                return None
            except Exception as exc:
                with results_lock:
                    failures.append(f"Nieprawidłowa odpowiedź Esri ({type(exc).__name__})")
                return None

        # Plain threads: concurrent.futures is a lazy import that is not
        # callable from a worker thread under this interpreter.
        pending = list(missing)
        results = []
        results_lock = threading.Lock()

        def run():
            while True:
                if abort_event.is_set():
                    return
                if cancel_check is not None and not cancel_check():
                    return
                with results_lock:
                    if not pending or abort_event.is_set():
                        return
                    tile_key = pending.pop(0)
                result = fetch(tile_key)
                if result is not None:
                    with results_lock:
                        results.append(result)

        threads = [threading.Thread(target=run, name="EsriTileFetch", daemon=True)
                   for _ in range(max(1, min(int(max_workers), len(missing))))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        stats["requests_ms"] = (time.perf_counter() - t_requests) * 1000.0
        with self._lock:
            # Do not publish requests completed after key replacement/deletion or cancellation.
            if get_map_api_key("esri") != key or self.generation != generation or (cancel_check is not None and not cancel_check()):
                return 0
            for tile_key, data, rgba, reusable in results:
                if reusable:
                    self._store(tile_key, data, rgba)
                else:
                    self._drop(tile_key)
            if results:
                self._status = "Połączono"
            if failures:
                first_fail = failures[0]
                self.last_fetch_failure = f"{first_fail} ({len(failures)}/{len(missing)} kafelków)"
                if _is_credential_error(first_fail):
                    self._retry_at = time.monotonic() + 300
                elif results:
                    # Partial failure (single tiles timed out / refused): a
                    # short pause, so the next preparation round retries
                    # them instead of waiting out the whole budget.
                    self._retry_at = time.monotonic() + _PARTIAL_RETRY_S
                else:
                    self._retry_at = time.monotonic() + 30
                if not results:
                    self._status = first_fail
                print(f"[ESRI FETCH] failed={len(failures)}/{len(missing)} ok={len(results)} "
                      f"first={first_fail!r}", flush=True)
        stats["failed"] = len(failures)
        return len(results)

    def session_seed(self, keys):
        """Tiles of this session for export worker processes (memory only).

        Carries a key fingerprint instead of the key, so a worker accepts the
        tiles only when it reads the same credential.  Nothing is persisted.
        """
        import hashlib
        key = get_map_api_key("esri")
        with self._lock:
            if not key or self._validated_key != key:
                return None
            tiles = {}
            for z, x, y in keys:
                cached = self._tiles.get((int(z), int(x), int(y)))
                from src.moving_map import get_shared_tile_cache
                if cached and get_shared_tile_cache().has(int(z), int(x), int(y), "satellite"):
                    tiles[(int(z), int(x), int(y))] = cached[0]
            return {"key_sha256": hashlib.sha256(key.encode("utf-8")).hexdigest(),
                    "attribution": self.attribution, "generation": self.generation,
                    "tiles": tiles}

    def apply_session_seed(self, seed):
        """Install a ``session_seed`` in this process; returns installed tile count."""
        import hashlib
        if not seed or not seed.get("tiles"):
            return 0
        key = get_map_api_key("esri")
        if not key or hashlib.sha256(key.encode("utf-8")).hexdigest() != seed.get("key_sha256"):
            return 0
        with self._lock:
            installed = 0
            seeded = {(int(k[0]), int(k[1]), int(k[2])) for k in seed["tiles"]}
            # Seeded tiles are the prepared project imagery: pinned, decoded
            # lazily on first use (no per-process start-up decode of the set).
            self._pinned = set(self._pinned) | seeded
            for tile_key, data in seed["tiles"].items():
                if not isinstance(data, (bytes, bytearray)) or not data:
                    continue
                self._store(tile_key, bytes(data))
                installed += 1
            if installed:
                self._validated_key = key
                self.attribution = seed.get("attribution", "") or self.attribution
                self._status = "Połączono"
            return installed

    def cached_image(self, z, x, y):
        key = get_map_api_key("esri")
        if not key or not self._validated_key or self._validated_key != key:
            return None
        tile_key = (int(z), int(x), int(y))
        with self._lock:
            cached = None
            if cached is None:
                try:
                    from src.moving_map import get_shared_tile_cache
                    cache = get_shared_tile_cache()
                    meta = cache.get_tile_metadata(int(z), int(x), int(y), "satellite")
                    uctx = get_esri_user_context()
                    if meta and meta.get("user_context") == uctx and cache._is_usable("satellite", meta.get("cached_at"), meta.get("expires_at")):
                        if meta.get("data"):
                            self._store(tile_key, meta["data"])
                            cached = self._tiles.get(tile_key)
                except Exception:
                    pass
            if cached is None:
                return None
            rgba = cached[1]
            if rgba is None:
                try:
                    with Image.open(io.BytesIO(cached[0])) as image:
                        rgba = image.convert("RGBA")
                except Exception:
                    return None
                self._keep_decoded(tile_key, rgba)
            return rgba.copy()

    def test_connection(self):
        from src.moving_map import is_map_network_allowed
        if not is_map_network_allowed():
            return False, "Pobieranie map z internetu jest wyłączone (Ustawienia → Cache map)"
        try:
            self.tile(0, 0, 0, force=True)
            return True, "Połączono"
        except EsriError as exc:
            return False, str(exc)


_PARTIAL_RETRY_S = 2.0


def _reusable(no_store, no_cache, expires_at) -> bool:
    """May the session keep a fetched tile in memory?  (``expires_at`` may be None.)"""
    if no_store or no_cache:
        return False
    return expires_at is None or expires_at > time.time()


_CREDENTIAL_ERRORS = ("klucz", "uprawnie", "401", "403", "498", "499", "autoryzac", "format klucza", "basemap")


def _is_credential_error(message: str) -> bool:
    text = str(message or "").lower()
    return any(marker in text for marker in _CREDENTIAL_ERRORS)


esri_client = EsriClient()
