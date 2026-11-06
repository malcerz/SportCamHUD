from __future__ import annotations

import os
import tempfile
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import numpy as np
import pytest

from src.telemetry_compass_hybrid import (
    hybrid_enabled,
    is_compass_active,
    parameters,
    DEFAULTS,
    HybridResult,
    prepare_manager_compass,
)
from src.telemetry_compass_orientation import (
    read_orientation,
    source_fingerprint,
    READER_VERSION,
)
from src.gui.telemetry_manager import TelemetryDataManager


def test_p0_compass_active_contract():
    """Weryfikacja kontraktu is_compass_active dla wszystkich wariantów layoutu."""
    # 1. Brak kompasu w layoucie
    layout_no_compass = {"indicators": {"speed_text": {"form": "gauge", "enabled": True}}}
    assert not is_compass_active(layout_no_compass)

    # 2. Pusty słownik lub None
    assert not is_compass_active({})
    assert not is_compass_active(None)

    # 3. Kompas wyłączony (enabled = False)
    layout_disabled = {"indicators": {"compass": {"form": "gauge", "gauge_style": "compass", "enabled": False}}}
    assert not is_compass_active(layout_disabled)

    # 4. hybrid_enabled na wyłączonym kompasie musi zwracać False
    assert not hybrid_enabled({"enabled": False, "gauge_style": "compass"})

    # 5. Kompas włączony (enabled = True)
    layout_enabled = {"indicators": {"compass": {"form": "gauge", "gauge_style": "compass", "enabled": True}}}
    assert is_compass_active(layout_enabled)

    # 6. Kompas pod inną nazwą klucza z form="compass" lub gauge_style="compass"
    layout_custom_key = {"indicators": {"my_custom_compass": {"form": "compass", "enabled": True}}}
    assert is_compass_active(layout_custom_key)

    # 7. Usunięcie kompasu
    del layout_enabled["indicators"]["compass"]
    assert not is_compass_active(layout_enabled)


def test_p0_single_pass_orientation_cache_hit_on_different_start_ts(tmp_path, monkeypatch):
    """Weryfikacja: read_orientation zapisuje cache relatywny i trafia w cache przy dowolnym start_ts."""
    cache_dir = tmp_path / "compass_orientation"
    cache_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TELEM_CACHE_ROOT", str(tmp_path))

    # Utwórz plik dummy jako źródło wideo
    dummy_video = tmp_path / "test_video.mp4"
    dummy_video.write_bytes(b"DUMMY_MP4_CONTENT_1234567890")

    # Zasymulujmy wywołanie read_orientation: pierwsze wywołanie z mockowanym ffmpeg parsującym dane
    # Zapiszmy precyzyjnie cache v2
    fp = source_fingerprint(dummy_video)
    sig = {"source": fp, "version": READER_VERSION}
    import hashlib, json
    key = hashlib.sha256(json.dumps(sig, sort_keys=True).encode()).hexdigest()
    target_npz = cache_dir / f"{key}_rel.npz"

    # Symulujemy 100 próbek CORI i GRAV o czasach relatywnych 0..10 sekund
    rel_times = np.linspace(0.0, 10.0, 100)
    q_vals = np.zeros((100, 4))
    q_vals[:, 0] = 1.0  # w=1
    cori_rel = np.column_stack((rel_times, q_vals))
    g_vals = np.zeros((100, 3))
    g_vals[:, 2] = -9.81
    grav_rel = np.column_stack((rel_times, g_vals))

    meta = {
        "signature": sig,
        "time_mode": "relative",
        "has_cori": True,
        "has_grav": True,
        "present_channels": ["ACCL", "CORI", "GRAV", "GYRO"],
        "streams": {},
        "cache_hit": False,
        "status": "ok",
    }
    np.savez_compressed(target_npz, CORI=cori_rel, GRAV=grav_rel, metadata=json.dumps(meta))

    # Wywołanie 1 z start_ts = 1000.0
    res1, meta1 = read_orientation(dummy_video, 1000.0, cache_dir=cache_dir)
    assert meta1["cache_hit"] is True
    assert np.allclose(res1["CORI"][:, 0], 1000.0 + rel_times)
    assert np.allclose(res1["GRAV"][:, 0], 1000.0 + rel_times)

    # Wywołanie 2 z INNYM start_ts = 2543.123 (np. zmiana synchronizacji FIT)
    # BEZ ponownego odczytu MP4 (musi być natychmiastowy cache HIT!)
    t0 = time.perf_counter()
    res2, meta2 = read_orientation(dummy_video, 2543.123, cache_dir=cache_dir)
    t_read_ms = (time.perf_counter() - t0) * 1000.0

    assert meta2["cache_hit"] is True
    assert np.allclose(res2["CORI"][:, 0], 2543.123 + rel_times)
    assert np.allclose(res2["GRAV"][:, 0], 2543.123 + rel_times)
    assert t_read_ms < 50.0  # Ułamek milisekundy z dysku SSD


def test_p0_negative_cache_prevents_repeated_ffmpeg_scans(tmp_path, monkeypatch):
    """Weryfikacja: plik bez CORI/GRAV jest oznaczany w cache, zapobiegając kolejnym skanom MP4."""
    cache_dir = tmp_path / "compass_orientation"
    cache_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TELEM_CACHE_ROOT", str(tmp_path))

    dummy_video = tmp_path / "no_gpmf_video.mp4"
    dummy_video.write_bytes(b"NO_GPMF_CONTENT")

    # Pierwsze wywołanie (brak gpmf stream)
    res1, meta1 = read_orientation(dummy_video, 500.0, cache_dir=cache_dir, ffprobe="non_existent_ffprobe")
    assert meta1["status"] == "no_gpmf"
    assert res1 == {}

    # Drugie wywołanie: natychmiastowy HIT z cache, nie próbuje ponownie uruchamiać ffprobe/ffmpeg
    t0 = time.perf_counter()
    res2, meta2 = read_orientation(dummy_video, 999.0, cache_dir=cache_dir, ffprobe="invalid_cmd")
    t_ms = (time.perf_counter() - t0) * 1000.0
    assert meta2["cache_hit"] is True
    assert res2 == {}
    assert t_ms < 20.0


def test_p0_visual_property_changes_do_not_invalidate_compass():
    """Weryfikacja: edycja właściwości czysto wizualnych nie unieważnia przygotowanego kompasu."""
    tm = TelemetryDataManager()
    cfg = dict(DEFAULTS, enabled=True, compass_reference_source="fit",
               compass_needle_color="#FFD42A", compass_ring_color="#B8C7D9", size=15.0)

    # Ustaw wynik przygotowanego kompasu
    axis = np.array([[100.0, 45.0], [101.0, 46.0]])
    res = HybridResult(axis)
    token = (tm._compass_generation, tuple(sorted(parameters(cfg).items())))
    tm._compass_cfg = dict(cfg)
    tm._compass_token = token
    tm._compass_result = res

    # Sprawdź stan początkowy
    assert tm.compass_prepared(cfg) is True

    # Zmień parametry wizualne (kolor, rozmiar, subticki)
    visual_cfg = dict(cfg, compass_needle_color="#FF0000", compass_ring_color="#00FF00", size=25.0)
    assert parameters(visual_cfg) == parameters(cfg)
    assert tm.compass_prepared(visual_cfg) is True  # 0 recomputed frames!

    # Dopiero zmiana źródła referencyjnego (FIT -> GPMF) zmienia parametry semantyczne
    semantic_cfg = dict(cfg, compass_reference_source="gpmf")
    assert parameters(semantic_cfg) != parameters(cfg)
    assert tm.compass_prepared(semantic_cfg) is False
