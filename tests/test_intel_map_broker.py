import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from PIL import Image
from src.integrations import esri
from src.ffmpeg.intel_map_broker import ExportMapBroker, request_tiles


def test_broker_deduplicates_workers_and_late_route_tiles(monkeypatch):
    monkeypatch.setattr(esri, "get_map_api_key", lambda _: "session-key")
    client = esri.EsriClient()
    client._validated_key = "session-key"
    client.attribution = "Powered by Esri | test"
    raw = io.BytesIO()
    Image.new("RGB", (256, 256), (1, 2, 3)).save(raw, format="PNG")
    requests = []
    lock = threading.Lock()
    def fetch(url, key, extra_headers=None, return_headers=False, **kwargs):
        # Current EsriClient._request contract: tile fetches ask for (data, headers).
        with lock:
            requests.append(url)
        time.sleep(.005)
        headers = {"Content-Type": "image/png", "Cache-Control": "max-age=86400"}
        return (raw.getvalue(), headers) if return_headers else raw.getvalue()
    monkeypatch.setattr(client, "_request", fetch)
    broker = ExportMapBroker(client)
    endpoint = (broker.address, broker.authkey)
    try:
        with ThreadPoolExecutor(4) as pool:
            # Disjoint later grids represent traversing the route, not frame zero.
            for section in range(20):
                keys = [(16, 2000 + section * 3 + x, 3000) for x in range(3)]
                started = time.perf_counter()
                broker.warm(keys)
                assert time.perf_counter() - started < .1
                seeds = list(pool.map(lambda _: request_tiles(endpoint, keys), range(4)))
                assert all(len(seed["tiles"]) == 3 for seed in seeds)
                assert all(seed["attribution"] == client.attribution for seed in seeds)
        assert len(requests) == len(set(requests)) == 60
    finally:
        broker.close()


def test_missing_tiles_fail_explicitly(monkeypatch):
    monkeypatch.setattr(esri, "get_map_api_key", lambda _: None)
    broker = ExportMapBroker(esri.EsriClient())
    try:
        with pytest.raises(RuntimeError, match="unavailable"):
            request_tiles((broker.address, broker.authkey), [(16, 2, 3)])
    finally:
        broker.close()


def test_batch_rate_limit_preserves_backoff(monkeypatch):
    monkeypatch.setattr(esri, "get_map_api_key", lambda _: "session-key")
    client = esri.EsriClient()
    client._validated_key = "session-key"
    calls = []
    def limited(url, key, extra_headers=None, return_headers=False, **kwargs):
        calls.append(url)
        raise esri.EsriError(esri.error_message(429))
    monkeypatch.setattr(client, "_request", limited)
    assert client.fetch_tiles([(16, 2, 3)]) == 0
    assert client._retry_at > time.monotonic()
    assert client.fetch_tiles([(16, 2, 3)]) == 0
    assert len(calls) == 1
