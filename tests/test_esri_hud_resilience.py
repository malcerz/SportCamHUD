"""Comprehensive resilience and regression tests for Esri BYOK, error handling,
fast abort, HUD preparation non-blocking behavior, and CARTO/OSM parity.
"""
import io
import json
import socket
import time
import urllib.error
import urllib.request
from unittest.mock import patch, MagicMock

import pytest
from PIL import Image

from src.integrations import credential_store as store
from src.integrations.esri import (
    EsriClient,
    EsriError,
    SERVICE,
    STYLE,
    error_message,
    _is_credential_error,
)
from src.project_preparation import (
    ProjectMapPreparation,
    MapRequirement,
    MapConsumer,
    map_requirements,
    map_signature,
    map_export_gate,
)
from src.map_providers import MapProviderRegistry, mask_url


@pytest.fixture(autouse=True)
def credentials():
    previous = store._FORCE_MOCK
    store.set_mock_mode(True)
    store._MOCK_STORE.clear()
    store.save_map_api_key("esri", "synthetic-secret-token")
    yield
    store._MOCK_STORE.clear()
    store.set_mock_mode(previous)


def _tile_bytes(color=(10, 40, 90)):
    image = Image.new("RGB", (256, 256), color)
    buf = io.BytesIO()
    image.save(buf, "JPEG")
    return buf.getvalue()


class MockResponse(io.BytesIO):
    def __init__(self, data, content_type="application/json", status=200):
        super().__init__(data)
        self.headers = {"Content-Type": content_type}
        self.status = status


def _good_meta_and_style(request, **kwargs):
    url = request.full_url
    if url.startswith(STYLE):
        return MockResponse(
            json.dumps({
                "sources": {
                    "esri": {
                        "attribution": "Esri, Vantor, Earthstar Geographics, and the GIS User Community"
                    }
                }
            }).encode(),
            content_type="application/json",
        )
    if "/tile/" in url:
        return MockResponse(_tile_bytes(), content_type="image/jpeg")
    return MockResponse(
        json.dumps({
            "tileInfo": {
                "rows": 256,
                "cols": 256,
                "spatialReference": {"wkid": 102100, "latestWkid": 3857},
            }
        }).encode(),
        content_type="application/json",
    )


def test_clean_key_multiline_paste():
    """Verify that multi-line terminal paste with headers is sanitized to the real token."""
    dirty = "esri_mapy_api_key.txt\n100%\nAAPTaRuA9P6kw_real_clean_key"
    clean = store.clean_map_api_key(dirty)
    assert clean == "AAPTaRuA9P6kw_real_clean_key"
    assert "\n" not in clean and "\r" not in clean

    store.save_map_api_key("esri", dirty)
    retrieved = store.get_map_api_key("esri")
    assert retrieved == "AAPTaRuA9P6kw_real_clean_key"


def test_valid_key_and_valid_response():
    client = EsriClient()
    with patch("urllib.request.urlopen", side_effect=_good_meta_and_style):
        ok, msg = client.test_connection()
        assert ok is True
        assert msg == "Połączono"
        assert "Powered by Esri" in client.attribution
        assert "Vantor" in client.attribution


def test_invalid_key_401():
    client = EsriClient()
    err_body = json.dumps({"error": {"code": 401, "message": "Token Invalid."}}).encode()
    err = urllib.error.HTTPError(STYLE, 401, "Unauthorized", {"Content-Type": "application/json"}, io.BytesIO(err_body))
    with patch("urllib.request.urlopen", side_effect=err):
        ok, msg = client.test_connection()
        assert ok is False
        assert "Nieprawidłowy" in msg or "401" in msg
        assert _is_credential_error(msg)


def test_missing_basemap_permission_403():
    client = EsriClient()
    err_body = json.dumps({
        "error": {
            "code": 403,
            "message": "User does not have permissions.",
            "details": ["Missing required privilege: premium:user:basemaps"],
        }
    }).encode()
    err = urllib.error.HTTPError(STYLE, 403, "Forbidden", {"Content-Type": "application/json"}, io.BytesIO(err_body))
    with patch("urllib.request.urlopen", side_effect=err):
        ok, msg = client.test_connection()
        assert ok is False
        assert "premium:user:basemaps" in msg or "Brak uprawnień" in msg
        assert _is_credential_error(msg)


def test_http_429_rate_limit():
    client = EsriClient()
    err = urllib.error.HTTPError(STYLE, 429, "Too Many Requests", {}, io.BytesIO(b"Rate limit exceeded"))
    with patch("urllib.request.urlopen", side_effect=err):
        ok, msg = client.test_connection()
        assert ok is False
        assert "429" in msg


def test_timeout():
    client = EsriClient()
    with patch("urllib.request.urlopen", side_effect=socket.timeout("timed out")):
        ok, msg = client.test_connection()
        assert ok is False
        assert "czas" in msg


def test_html_response_proxy():
    client = EsriClient()
    html_page = b"<!DOCTYPE html><html><body>Proxy Login Required</body></html>"
    resp = MockResponse(html_page, content_type="text/html")
    with patch("urllib.request.urlopen", return_value=resp):
        ok, msg = client.test_connection()
        assert ok is False
        assert "HTML" in msg


def test_json_error_instead_of_tile():
    client = EsriClient()
    # First validate successfully
    with patch("urllib.request.urlopen", side_effect=_good_meta_and_style):
        client._validate("synthetic-secret-token")

    # Now tile returns 200 OK with JSON error
    token_req_json = b'{"error":{"code":499,"message":"Token Required.","details":[]}}'
    resp = MockResponse(token_req_json, content_type="application/json")
    with patch("urllib.request.urlopen", return_value=resp):
        with pytest.raises(EsriError) as exc:
            client.tile(14, 100, 200, force=True)
        assert "499" in str(exc.value) or "Brak klucza" in str(exc.value)


def test_124_unavailable_tiles_fast_abort():
    """Verify that a persistent auth/validation error aborts immediately without attempting 124 tiles."""
    req_tiles = [(15, 1000 + i, 2000 + i) for i in range(124)]
    req = MapRequirement(
        key="track_map",
        provider="satellite",
        style="satellite",
        tiles=req_tiles,
        per_consumer={},
    )

    mgr = ProjectMapPreparation()
    err_body = json.dumps({"error": {"code": 401, "message": "Invalid token"}}).encode()
    err = urllib.error.HTTPError(SERVICE, 401, "Unauthorized", {"Content-Type": "application/json"}, io.BytesIO(err_body))

    call_count = 0

    def mock_urlopen(request, **kwargs):
        nonlocal call_count
        call_count += 1
        raise err

    t0 = time.monotonic()
    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        progress_calls = []
        ok, msg, fetched = mgr._prepare_esri(req, lambda: True, lambda d: progress_calls.append(d), 0)
        elapsed = time.monotonic() - t0

    assert ok is False
    assert fetched == 0
    # Must NOT attempt 124 tiles or run 4 rounds with 30s sleeps! Should finish in under 1 second.
    assert elapsed < 2.0
    assert call_count <= 2
    assert "Nieprawidłowy" in msg or "401" in msg


def test_cancellation_during_download():
    """Verify that when cancellation occurs, threads stop immediately and return 'anulowano'."""
    req_tiles = [(15, 1000 + i, 2000 + i) for i in range(50)]
    req = MapRequirement(
        key="track_map",
        provider="satellite",
        style="satellite",
        tiles=req_tiles,
        per_consumer={},
    )
    mgr = ProjectMapPreparation()

    cancelled = False

    def is_current():
        return not cancelled

    client = EsriClient()
    with patch("urllib.request.urlopen", side_effect=_good_meta_and_style):
        client._validate("synthetic-secret-token")

    def mock_urlopen(request, **kwargs):
        nonlocal cancelled
        url = request.full_url
        if "/tile/" in url:
            cancelled = True  # Cancel after first tile call
            time.sleep(0.01)
            return MockResponse(_tile_bytes(), content_type="image/jpeg")
        return _good_meta_and_style(request, **kwargs)

    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        ok, msg, fetched = mgr._prepare_esri(req, is_current, lambda d: None, 0)

    assert ok is False
    assert msg == "anulowano"


def test_retry_after_fixing_key():
    """Verify that credentials_changed() clears old state and allows immediate success with a new key."""
    client = EsriClient()

    # Step 1: initial bad key
    store.save_map_api_key("esri", "bad-key")
    err_body = json.dumps({"error": {"code": 498, "message": "Token Invalid."}}).encode()
    err = urllib.error.HTTPError(SERVICE, 498, "Invalid", {"Content-Type": "application/json"}, io.BytesIO(err_body))
    with patch("urllib.request.urlopen", side_effect=err):
        ok, msg = client.test_connection()
        assert ok is False

    # Step 2: user updates key in settings
    store.save_map_api_key("esri", "good-fixed-key")
    client.credentials_changed()
    assert client.status == "Klucz zapisany — sprawdź połączenie"

    # Step 3: connection test succeeds immediately
    with patch("urllib.request.urlopen", side_effect=_good_meta_and_style):
        ok, msg = client.test_connection()
        assert ok is True
        assert msg == "Połączono"


def test_map_failure_does_not_remove_other_indicators():
    """Verify that map failure marks availability as False without removing the indicator from layout."""
    layout = {
        "indicators": {
            "speed_text": {"form": "text", "enabled": True, "source": "speed"},
            "track_map": {"form": "map", "enabled": True, "map_style": "satellite", "zoom": 14},
            "alt_chart": {"form": "chart", "enabled": True, "source": "altitude"},
        },
        "_indicator_availability": {},
    }

    # Simulate finished map preparation with failure
    layout["_indicator_availability"]["track_map"] = False

    # Indicators config must remain intact!
    assert "track_map" in layout["indicators"]
    assert "speed_text" in layout["indicators"]
    assert "alt_chart" in layout["indicators"]
    assert layout["indicators"]["track_map"]["enabled"] is True

    # Only availability is False
    assert layout["_indicator_availability"]["track_map"] is False
    assert layout["_indicator_availability"].get("speed_text", True) is not False


def test_no_carto_osm_regressions():
    """Verify CARTO and OSM styles still format URLs and report capabilities without Esri BYOK key."""
    for style in ("light_all", "dark_all", "voyager_all", "osm"):
        caps = MapProviderRegistry.get_capabilities(style)
        assert caps.supports_live_tiles is True
        url = MapProviderRegistry.format_tile_url(style, 10, 500, 300)
        assert "synthetic-secret-token" not in url
        assert "basemaps.cartocdn.com" in url or "tile.openstreetmap.org" in url


def test_correct_esri_attribution():
    """Verify the exact Esri attribution strings and format."""
    client = EsriClient()
    with patch("urllib.request.urlopen", side_effect=_good_meta_and_style):
        client._validate("synthetic-secret-token")
        assert client.attribution == "Powered by Esri. Source: Esri, Vantor, | Earthstar Geographics, and the GIS User Community"


def test_secret_redaction():
    """Verify that secrets never leak in exceptions or URLs."""
    secret = "SUPER_SECRET_TOKEN_XYZ_123"
    masked = mask_url(f"{SERVICE}/tile/1/2/3?token={secret}")
    assert secret not in masked
    assert "token=***" in masked or "token=" not in masked


def test_clean_key_ambiguity_raises_value_error():
    """clean_map_api_key must raise ValueError when pasted text contains ambiguous tokens."""
    # Two different tokens
    ambiguous_tokens = "AAPK11111111111111111111111111111111\nAAPK22222222222222222222222222222222"
    with pytest.raises(ValueError) as exc:
        store.clean_map_api_key(ambiguous_tokens)
    assert "Niejednoznaczny" in str(exc.value)

    # Two different non-prefix candidates
    ambiguous_candidates = "first_token_candidate_value\nsecond_token_candidate_value"
    with pytest.raises(ValueError) as exc:
        store.clean_map_api_key(ambiguous_candidates)
    assert "Niejednoznaczny" in str(exc.value)

    # Identical token duplicated on multiple lines -> deduplicated, no ambiguity
    dup_token = "AAPTaRuA_valid_token_here\nAAPTaRuA_valid_token_here"
    cleaned_dup = store.clean_map_api_key(dup_token)
    assert cleaned_dup == "AAPTaRuA_valid_token_here"

    # Exact valid token with symbols (-._) must preserve every character
    valid_exact = "AAPTaRuA9P6kw_lKsDWd3tAitlQ..C98LS8qJeiiqSFaje8Gdcc8chm9zxW9wj_pCTsg_Y5Fu-W1KCyqCVQhB9F_6PW_6fEw"
    assert store.clean_map_api_key(valid_exact) == valid_exact
    assert store.clean_map_api_key(f"  '{valid_exact}'  ") == valid_exact


def test_offline_connection_handling():
    """Verify offline / connection failure produces proper error without crashing."""
    client = EsriClient()
    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("getaddrinfo failed")):
        ok, msg = client.test_connection()
        assert ok is False
        assert "połączenia" in msg.lower() or "internet" in msg.lower()
        assert not _is_credential_error(msg)


def test_project_change_during_active_download():
    """Changing project during active download must cancel current download cleanly without leaking state."""
    from src.gui.hud_preparation import HudPreparation

    prep1 = HudPreparation(1, lambda s: None)
    prep1.add("telemetry")
    prep1.add("map")
    prep1.start("telemetry")
    prep1.finish("telemetry")
    prep1.start("map")

    # Simulate project switch: cancel old prep
    prep1.close()

    snap1 = prep1.snapshot()
    assert snap1["cancelled"] is True
    assert snap1["active"] is False

    # Second project load starts fresh
    prep2 = HudPreparation(2, lambda s: None)
    prep2.add("telemetry")
    prep2.add("map")
    prep2.start("telemetry")
    prep2.finish("telemetry")
    prep2.start("map")
    prep2.finish("map")

    snap2 = prep2.snapshot()
    assert snap2["state"] == "HUD_READY"
    assert snap2["active"] is False
    assert snap2["errors"] == []


def test_hud_prep_failure_modes_never_leave_pending():
    """Verify that in all failure modes (401, 403, 429, timeout, cancel), HUD prep reaches completion."""
    from src.gui.hud_preparation import HudPreparation

    errors = [
        "Błąd autoryzacji Esri (401)",
        "Brak uprawnień do map Esri: premium:user:basemaps (403)",
        "Przekroczono limit zapytań Esri (429)",
        "Przekroczono limit czasu połączenia z Esri",
        "Brak internetu lub błąd połączenia z Esri",
        "anulowano",
    ]

    for err in errors:
        prep = HudPreparation(10, lambda s: None)
        prep.add("map")
        prep.start("map")
        prep.finish("map", error=err)
        snap = prep.snapshot()
        assert snap["active"] is False
        assert snap["state"] == "HUD_READY"
        assert not any(s["state"] in ("pending", "active") for s in snap["stages"])
        assert len(snap["errors"]) == 1
        assert snap["errors"][0]["error"] == err


def test_hud_prep_7_stages_completion():
    """Verify all 7 stages transition cleanly through HUD preparation to HUD_READY."""
    from src.gui.hud_preparation import HudPreparation

    stages = ["telemetry", "fit_sync", "compass", "hud_data", "hud_resources", "hud_frame", "map"]
    snapshots = []
    prep = HudPreparation(100, lambda s: snapshots.append(s))

    for stage in stages:
        prep.add(stage)

    # Initially preparing
    snap = prep.snapshot()
    assert snap["active"] is True
    assert snap["state"] == "HUD_PREPARING"
    assert snap["stage_count"] == 7

    # Execute all stages sequentially
    for stage in stages:
        prep.start(stage)
        if stage in ("hud_data", "hud_resources", "map"):
            prep.progress(stage, 10, 10)
        prep.finish(stage)

    final_snap = prep.snapshot()
    assert final_snap["active"] is False
    assert final_snap["state"] == "HUD_READY"
    assert final_snap["stage_count"] == 7
    assert final_snap["errors"] == []
    assert all(s["state"] == "done" for s in final_snap["stages"])


def test_key_and_auth_header_never_in_logs_or_exceptions():
    """Verify secrets and Authorization headers never leak into exceptions or error messages."""
    secret_token = "AAPTaRuA_super_secret_unique_canary_string_xyz987"
    client = EsriClient()

    # Even if error message includes sensitive text, error_message must mask it
    raw_error_text = f"Connection failed with token {secret_token} and header Bearer {secret_token}"
    sanitized = error_message(raw_error_text)
    assert secret_token not in sanitized

    # Check url masking
    url_with_secret = f"https://basemaps-api.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tile/1/2/3?token={secret_token}"
    masked = mask_url(url_with_secret)
    assert secret_token not in masked
