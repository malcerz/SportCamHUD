"""Intel start-up map seed: late channel and credential-bound session seed."""
from __future__ import annotations

import io

from PIL import Image

from src.ffmpeg.shared_memory import LateSeedChannel, read_late_seed
from src.integrations import esri


def test_late_seed_channel_roundtrip_and_release():
    channel = LateSeedChannel(1 << 16)
    try:
        assert read_late_seed(channel.name, 0.05) is None  # not yet published -> timeout
        channel.publish({"tiles": {(1, 2, 3): b"x"}})
        assert read_late_seed(channel.name, 1.0) == {"tiles": {(1, 2, 3): b"x"}}
    finally:
        channel.close()
    empty = LateSeedChannel(1 << 16)
    try:
        empty.publish(None)  # failed fetch still releases waiting workers at once
        assert read_late_seed(empty.name, 5.0) is None
        oversized = LateSeedChannel(64)
        oversized.publish({"data": b"y" * 1024})
        assert read_late_seed(oversized.name, 1.0) is None
        oversized.close()
    finally:
        empty.close()


def _tile_bytes() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (256, 256), (10, 20, 30)).save(out, format="JPEG")
    return out.getvalue()


def test_session_seed_requires_same_credential(monkeypatch):
    """A worker accepts a session seed only for the same credential.

    Current contract: EsriClient.session_seed() publishes only tiles that are also in the persistent
    shared tile cache, and cached_image() is disk-authoritative (the Esri user_context of the key is
    re-checked on every read).  The tile is therefore stored in the (test-isolated, conftest) shared
    cache under the worker key's user_context, as the producing process does after a fetch.
    """
    import hashlib
    from src.integrations import credential_store
    from src.moving_map import get_shared_tile_cache
    client = esri.EsriClient()
    monkeypatch.setattr(esri, "get_map_api_key", lambda provider: "worker-key")
    monkeypatch.setattr(credential_store, "get_map_api_key", lambda provider: "worker-key")
    get_shared_tile_cache().put(16, 1, 2, "satellite", _tile_bytes(),
                                user_context=esri.get_esri_user_context())
    seed = {"key_sha256": hashlib.sha256(b"other-key").hexdigest(), "attribution": "A",
            "tiles": {(16, 1, 2): _tile_bytes()}}
    assert client.apply_session_seed(seed) == 0
    assert client.cached_image(16, 1, 2) is None
    seed["key_sha256"] = hashlib.sha256(b"worker-key").hexdigest()
    assert client.apply_session_seed(seed) == 1
    assert client.cached_image(16, 1, 2).size == (256, 256)
    assert client.attribution == "A"
