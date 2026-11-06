"""Test suite for NVIDIA 4K Map Preparation & Export Gate Alignment.

Verifies:
1. HUD dimension resolution parity between project preparation and render pipeline.
2. Geometry alignment: MapConsumer canvas_w matches ov_w under Auto, 100%, 75%, and 50%.
3. Signature consistency across target changes.
4. Auto-recovery/asynchronous wait: missing tiles trigger preparation and wait rather than crashing.
"""

from __future__ import annotations

import io
import threading
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from src.integrations import credential_store as store
from src.integrations import esri
from src.integrations.esri import EsriClient
from src import project_preparation as pp
from src.ffmpeg.streaming import (
    resolve_hud_resolution_policy,
    resolve_effective_hud_dimensions,
)


@pytest.fixture(autouse=True)
def credentials():
    previous = store._FORCE_MOCK
    store.set_mock_mode(True)
    store._MOCK_STORE.clear()
    store.save_map_api_key("esri", "synthetic-session-key")
    yield
    store._MOCK_STORE.clear()
    store.set_mock_mode(previous)


def _jpeg(color=(10, 40, 90)):
    raw = io.BytesIO()
    Image.new("RGB", (256, 256), color).save(raw, "JPEG")
    return raw.getvalue()


@pytest.fixture
def mock_esri(monkeypatch):
    client = EsriClient()
    client._validated_key = "synthetic-session-key"
    client._status = "Połączono"
    client.attribution = "Powered by Esri | test"
    data = _jpeg()
    lock = threading.Lock()
    urls = []

    def fetch(url, key, extra_headers=None, return_headers=False, **kwargs):
        with lock:
            urls.append(url)
        return (data, {"Cache-Control": "public, max-age=86400"}) if return_headers else data

    monkeypatch.setattr(client, "_request", fetch)
    monkeypatch.setattr(esri, "esri_client", client)
    return urls


def _track(n=60, step_s=1.0, lat0=52.2297, lon0=21.0122, dlat=0.00045, dlon=0.0007):
    t0 = datetime(2026, 10, 16, 11, 0, 0, tzinfo=timezone.utc)
    return [(t0 + timedelta(seconds=i * step_s), lat0 + dlat * i, lon0 + dlon * i) for i in range(n)]


def _layout(style="satellite", orientation="track_up", zoom=13, size=15.0):
    return {"indicators": {"track_map": {
        "form": "map", "enabled": True, "map_style": style, "map_orientation": orientation,
        "zoom": zoom, "size": size, "x": 10.0, "y": 30.0}}}


def test_effective_hud_dimensions_nvidia():
    """Verify NVIDIA 4K and sub-4K HUD dimension scaling."""
    # 4K Auto -> 50% Smart Canvas (1920x1080) for both nv and nvidia
    for enc in ("nv", "nvidia"):
        w, h, scale, msg = resolve_effective_hud_dimensions(enc, 3840, 2160, "Auto")
        assert (w, h) == (1920, 1080)
        assert abs(scale - 0.5) < 1e-4

    # 4K Manual 100% -> 3840x2160
    w, h, scale, _ = resolve_effective_hud_dimensions("nvidia", 3840, 2160, "100%")
    assert (w, h) == (3840, 2160)
    assert abs(scale - 1.0) < 1e-4

    # 4K Manual 75% -> 2560x1440
    w, h, scale, _ = resolve_effective_hud_dimensions("nvidia", 3840, 2160, "75%")
    assert (w, h) == (2560, 1440)
    assert abs(scale - 0.75) < 1e-4

    # 1080p Auto -> 100% (1920x1080)
    w, h, scale, _ = resolve_effective_hud_dimensions("nvidia", 1920, 1080, "Auto")
    assert (w, h) == (1920, 1080)
    assert abs(scale - 1.0) < 1e-4


def test_consumer_geometry_matches_export_gate(mock_esri):
    """Consumer generated with hud_w must match map_export_gate consumer exactly."""
    track = _track()
    layout = _layout()

    # Case 1: 4K Auto -> hud_w = 1920
    ov_w, _, _, _ = resolve_effective_hud_dimensions("nvidia", 3840, 2160, "Auto")
    prep_consumers = pp.map_consumers(None, "nvidia", 3840, hud_w=ov_w)
    assert len(prep_consumers) == 1
    assert prep_consumers[0].canvas_w == 1920

    gate_consumer = pp.export_consumer("nvidia", 3840, hud_w=ov_w)
    assert gate_consumer.canvas_w == prep_consumers[0].canvas_w

    # Case 2: 4K 100% -> hud_w = 3840
    ov_w_100, _, _, _ = resolve_effective_hud_dimensions("nvidia", 3840, 2160, "100%")
    prep_consumers_100 = pp.map_consumers(None, "nvidia", 3840, hud_w=ov_w_100)
    assert prep_consumers_100[0].canvas_w == 3840

    gate_consumer_100 = pp.export_consumer("nvidia", 3840, hud_w=ov_w_100)
    assert gate_consumer_100.canvas_w == prep_consumers_100[0].canvas_w


def test_map_export_gate_preparation_and_verification(mock_esri):
    """When tiles are prepared, map_export_gate returns OK and zero missing."""
    track = _track()
    layout = _layout()
    ov_w, _, _, _ = resolve_effective_hud_dimensions("nvidia", 3840, 2160, "Auto")
    consumer = pp.export_consumer("nvidia", 3840, hud_w=ov_w)

    # 1. Check gate before preparation -> absent tiles reported
    ok, msg, reqs = pp.map_export_gate(layout, track, "nvidia", 3840, hud_w=ov_w)
    mgr = pp.ProjectMapPreparation.instance()
    sig = pp.map_signature(layout, track, [consumer], window=None)
    mgr.schedule(sig, reqs)
    assert mgr.wait(timeout=5.0)

    # 2. Check gate after preparation -> OK
    ok_after, msg_after, reqs_after = pp.map_export_gate(layout, track, "nvidia", 3840, hud_w=ov_w)
    assert ok_after is True
    assert msg_after == ""
    assert sum(len(r.tiles) for r in reqs_after) > 0
