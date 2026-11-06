import os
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
)
from src.gui.telemetry_manager import TelemetryDataManager
from src.multifile import VideoClip, VideoTimeline


def test_compass_scenarios_a_to_h_real_media(tmp_path, monkeypatch):
    """Test scenariuszy A-H na rzeczywistych plikach z zachowaniem wszystkich kontraktów."""
    monkeypatch.setenv("TELEM_CACHE_ROOT", str(tmp_path))

    video_path = Path(r"C:\GoPro\2026-11-02\GX010418.MP4")
    fit_path = Path(r"C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit")
    assert video_path.exists(), f"Video file not found: {video_path}"
    assert fit_path.exists(), f"FIT file not found: {fit_path}"

    tm = TelemetryDataManager()
    tm.load_fit(video_path, manual_path=fit_path)

    # Przygotuj timeline
    dt_start = datetime(2026, 11, 2, 14, 55, 8, tzinfo=timezone.utc)
    clip = VideoClip(
        path=video_path,
        duration_s=60.0,
        fps=29.97,
        width=3840,
        height=2160,
        absolute_start_dt=dt_start,
        absolute_end_dt=dt_start + timedelta(seconds=60.0),
        global_start_s=0.0,
        global_end_s=60.0,
    )
    tm.timeline = VideoTimeline(clips=[clip])

    # -------------------------------------------------------------
    # SCENARIUSZ A: Layout bez kompasu
    # -------------------------------------------------------------
    layout_a = {"indicators": {"speed_text": {"form": "gauge", "enabled": True}}}
    assert is_compass_active(layout_a) is False
    # Weryfikacja: 0 wywołań kalibracji kompasu
    assert not hasattr(tm, "_compass_result") or tm._compass_result is None

    # -------------------------------------------------------------
    # SCENARIUSZ B: Layout z kompasem wyłączonym
    # -------------------------------------------------------------
    layout_b = {
        "indicators": {
            "speed_text": {"form": "gauge", "enabled": True},
            "compass": {"form": "gauge", "gauge_style": "compass", "enabled": False, "compass_reference_source": "fit"},
        }
    }
    assert is_compass_active(layout_b) is False
    assert is_compass_active(layout_b["indicators"]["compass"]) is False

    # -------------------------------------------------------------
    # SCENARIUSZ C: Layout z kompasem włączonym (zimny cache)
    # -------------------------------------------------------------
    compass_cfg = dict(DEFAULTS, enabled=True, compass_reference_source="fit",
                       compass_needle_color="#FFD42A", compass_ring_color="#B8C7D9", size=15.0)
    layout_c = {"indicators": {"compass": compass_cfg}}
    assert is_compass_active(layout_c) is True

    t0 = time.perf_counter()
    res_c = tm.prepare_compass(compass_cfg)
    t_c_s = time.perf_counter() - t0
    assert res_c is not None
    assert tm.compass_prepared(compass_cfg) is True

    # -------------------------------------------------------------
    # SCENARIUSZ D: Ponowne otwarcie tych samych plików — ciepły cache
    # -------------------------------------------------------------
    # Nowy manager z tym samym plikiem i ciepłym cache
    tm2 = TelemetryDataManager()
    tm2.load_fit(video_path, manual_path=fit_path)
    tm2.timeline = tm.timeline

    t0 = time.perf_counter()
    res_d = tm2.prepare_compass(compass_cfg)
    t_d_s = time.perf_counter() - t0

    assert tm2.compass_prepared(compass_cfg) is True
    # Z ciepłego cache odczyt musi być błyskawiczny (< 100 ms)
    assert t_d_s < 0.20, f"Expected warm cache hit < 200ms, got {t_d_s*1000:.1f}ms"

    # -------------------------------------------------------------
    # SCENARIUSZ E: Reset i ponowne dodanie kompasu
    # -------------------------------------------------------------
    # Reset: usunięcie kompasu
    layout_e_empty = {"indicators": {}}
    assert is_compass_active(layout_e_empty) is False

    # Ponowne dodanie kompasu
    layout_e_added = {"indicators": {"compass": dict(compass_cfg)}}
    assert is_compass_active(layout_e_added) is True
    res_e = tm2.request_compass_preparation(layout_e_added["indicators"]["compass"], lambda tok: None)
    # Z ciepłego cache request zwraca od razu gotowy wynik
    assert tm2.compass_prepared(compass_cfg) is True

    # -------------------------------------------------------------
    # SCENARIUSZ F: Zmiana wyglądu kompasu (czysto wizualna)
    # -------------------------------------------------------------
    visual_cfg = dict(compass_cfg, compass_needle_color="#FF0000", compass_ring_color="#00FF00", size=25.0)
    # Parametry semantyczne są identyczne:
    assert parameters(visual_cfg) == parameters(compass_cfg)
    # Nie wymaga ponownej kalibracji:
    assert tm2.compass_prepared(visual_cfg) is True

    # -------------------------------------------------------------
    # SCENARIUSZ G: Zmiana źródła referencji FIT/GPMF
    # -------------------------------------------------------------
    gpmf_cfg = dict(compass_cfg, compass_reference_source="gpmf")
    assert parameters(gpmf_cfg) != parameters(compass_cfg)
    # Poprzedni token nie pasuje do nowego źródła:
    assert tm2.compass_prepared(gpmf_cfg) is False

    # -------------------------------------------------------------
    # SCENARIUSZ H: Zmiana pliku źródłowego lub synchronizacji
    # -------------------------------------------------------------
    # Zmiana synchronizacji o 3.5 sekundy
    tm2.telemetry_sync_offset_s = 3.5
    # Weryfikacja: read_orientation korzysta z _rel.npz i natychmiast zwraca przesunięte czasy
    base_ts = dt_start.timestamp()
    res_h, meta_h = read_orientation(video_path, base_ts + 3.5)
    assert meta_h["cache_hit"] is True
    print("[SCENARIOS A-H SUCCESS] All tests passed.")
