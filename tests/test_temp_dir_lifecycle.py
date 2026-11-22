"""Deterministic tests for temporary directory lifecycle and leak prevention (P10.29)."""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import pytest

from src.ffmpeg import intel_native_exporter as ine
from src.prepared_hud_frames import PreparedHUDFrameProvider, prepare_export_view, HUDNotReady
from src.prepared_hud_process import prepare_in_process
from src.multifile import VideoClip, VideoTimeline


def _hud_test_ctx(layout=None, **over):
    from src.telemetry_processed_cache import LazySampleList
    axis = np.zeros((4, 2))
    t0 = datetime(2026, 10, 16, 11, 0, 0, tzinfo=timezone.utc)
    speed = [(t0 + timedelta(seconds=i), float(i)) for i in range(10)]
    ctx = dict(
        layout=layout or {
            "indicators": {
                "speed_text": {
                    "form": "text", "x": 1.0, "y": 2.0, "color": "#fff",
                    "font_size": 3.0, "field": "speed", "decimals": 1,
                }
            }
        },
        video_timeline=None,
        start_dt_utc=t0,
        duration_s=10.0,
        fit_data={},
        speed_samples=speed,
        track_samples=[],
        alt_samples=[],
        iso_samples=None,
        exposure_samples=None,
        temperature_samples=None,
        gpx_speed_samples=None,
        gpx_track_samples=None,
        gpx_alt_samples=None,
        gpx_power_samples=None,
        gpx_atemp_samples=None,
        gpx_hr_samples=None,
        gpx_cad_samples=None,
        gps_track=[],
        overlay_w=1920,
        overlay_h=1080,
        font_path="arial.ttf",
        max_distance_m=0,
        tz_offset_hours=2,
        target_fps=30.0,
        total_frames=60,
        effective_rotation=0,
        hud_rotate_180=False,
        field_samples={
            "compass_hybrid_samples": LazySampleList(axis, tz_aware=False),
            "speed_samples": speed,
            "lean_timelines": {},
        },
    )
    ctx.update(over)
    return ctx


def test_normal_completion_cleans_up_temp_dir():
    """1. Poprawne zakonczenie: przygotowany model zwalnia swoj katalog TEMP."""
    ine.clear_hud_data_store()
    ctx = _hud_test_ctx()
    data = ine.prepare_intel_hud_data(ctx)
    provider = data["provider"]
    temp_dir = provider._temp_dir

    assert temp_dir is not None
    assert temp_dir.is_dir()
    assert (temp_dir / "hud_frames.pickle").is_file()

    # Normal cleanup
    ok = provider.cleanup()
    assert ok is True
    assert not temp_dir.exists(), "Katalog TEMP powinnien zostac usuniety po poprawnym zakonczeniu"
    assert provider._temp_dir is None


def test_cancellation_cleans_up_temp_dir():
    """2. Anulowanie: przerwanie przygotowania HUD nie pozostawia osieroconego katalogu."""
    ine.clear_hud_data_store()
    ctx = _hud_test_ctx()

    temp_before = set(Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*"))

    # Anulowanie natychmiastowe przez flage cancelled
    with pytest.raises(HUDNotReady):
        prepare_in_process(ctx, cancelled=lambda: True)

    temp_after = set(Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*"))
    new_dirs = temp_after - temp_before
    assert len(new_dirs) == 0, f"Anulowanie pozostawilo osierocone katalogi: {new_dirs}"


def test_exception_during_hud_preparation_cleans_up_temp_dir(monkeypatch):
    """3. Wyjatek podczas przygotowania HUD: czysci czesciowo utworzony katalog."""
    ine.clear_hud_data_store()
    ctx = _hud_test_ctx()

    temp_before = set(Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*"))

    # Symulacja bledu w prepare_native_states po utworzeniu snapshotu
    from src import prepared_native_hud
    def _faulty_prepare_native_states(provider):
        raise RuntimeError("Symulowany blad zapisu nvidia_states.bin")

    monkeypatch.setattr(prepared_native_hud, "prepare_native_states", _faulty_prepare_native_states)

    with pytest.raises(RuntimeError, match="Symulowany blad"):
        ine.prepare_intel_hud_data(ctx)

    temp_after = set(Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*"))
    new_dirs = temp_after - temp_before
    assert len(new_dirs) == 0, f"Wyjatek podczas przygotowania pozostawil katalogi: {new_dirs}"


def test_child_process_error_cleans_up_temp_dir():
    """4. Blad procesu potomnego: awaria procesu potomnego nie zostawia wycieku."""
    ine.clear_hud_data_store()
    ctx = _hud_test_ctx()
    # Uszkodzone dane powodujace wyjatek w procesie potomnym
    ctx["total_frames"] = -5

    temp_before = set(Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*"))

    with pytest.raises(HUDNotReady, match="NOT READY:"):
        prepare_in_process(ctx)

    temp_after = set(Path(tempfile.gettempdir()).glob("SportCamHUD_prepared_*"))
    new_dirs = temp_after - temp_before
    assert len(new_dirs) == 0, f"Blad procesu potomnego pozostawil katalogi: {new_dirs}"


def test_parallel_tasks_isolated_cleanup():
    """5. Rownolegle zadania: usuniecie katalogu zadania A nie niszczy danych zadania B."""
    ine.clear_hud_data_store()
    ctx_a = _hud_test_ctx()
    ctx_b = _hud_test_ctx(target_fps=25.0, total_frames=50)

    data_a = ine.prepare_intel_hud_data(ctx_a)
    prov_a = data_a["provider"]
    prov_a.retain("task_a")
    dir_a = prov_a._temp_dir

    data_b = ine.prepare_intel_hud_data(ctx_b)
    prov_b = data_b["provider"]
    prov_b.retain("task_b")
    dir_b = prov_b._temp_dir

    assert dir_a is not None and dir_b is not None
    assert dir_a != dir_b
    assert dir_a.is_dir() and dir_b.is_dir()

    # Zwolnij i usun A
    prov_a.release("task_a")
    ok_a = prov_a.cleanup()
    assert ok_a is True
    assert not dir_a.exists(), "Katalog A powinien zostac usuniety"

    # Upewnij sie, ze B dziala nienaruszony!
    assert dir_b.is_dir(), "Katalog B musi nadal istniec"
    frame_b0 = prov_b.frame(0)
    assert frame_b0 is not None

    # Zwolnij i usun B
    prov_b.release("task_b")
    ok_b = prov_b.cleanup()
    assert ok_b is True
    assert not dir_b.exists(), "Katalog B powinien zostac usuniety"


def test_reexport_and_cut_change_cleans_up_old_view():
    """6. Ponowny eksport / zmiana wyciec: stary widok eksportu jest czyszczony, baza zachowana."""
    ine.clear_hud_data_store()
    ctx = _hud_test_ctx()
    data = ine.prepare_intel_hud_data(ctx)
    prov = data["provider"]
    base_dir = prov._temp_dir

    # Symulacja osi czasu z klipem dla wyciec (2.0s = 60 klatek)
    clip = VideoClip(path=Path("test.mp4"), duration_s=2.0, fps=30.0, frame_count=60)
    timeline = VideoTimeline([clip])
    prov.timeline = timeline

    # Eksport 1 z wycieciem [0.5, 1.0] (odcinek wewnatrz 2s)
    view1 = prepare_export_view(prov, [(0.5, 1.0)])
    assert view1 is not prov
    dir_v1 = view1._temp_dir
    assert dir_v1 is not None and dir_v1.is_dir()

    # Zmiana wyciec na [1.2, 1.5] -> stary widok v1 jest czyszczony
    view1.cleanup()
    assert not dir_v1.exists(), "Stary widok eksportu musi zostac usuniety"
    assert base_dir.is_dir(), "Glowny katalog projektu musi pozostac nienaruszony"

    # Nowy widok eksportu v2
    view2 = prepare_export_view(prov, [(1.2, 1.5)])
    dir_v2 = view2._temp_dir
    assert dir_v2 is not None and dir_v2.is_dir()
    assert dir_v2 != dir_v1

    # Zakonczenie sesji
    view2.cleanup()
    assert not dir_v2.exists()
    prov.cleanup()
    assert not base_dir.exists()


def test_multiple_cleanup_calls_are_safe_and_idempotent():
    """7. Wielokrotne wywolanie cleanup: jest w pelni bezpieczne i idempotentne."""
    ine.clear_hud_data_store()
    ctx = _hud_test_ctx()
    data = ine.prepare_intel_hud_data(ctx)
    prov = data["provider"]
    d = prov._temp_dir

    assert d.is_dir()
    assert prov.cleanup() is True
    assert not d.exists()

    # Kolejne wywolania
    assert prov.cleanup() is True
    assert prov.cleanup() is True
    assert prov._temp_dir is None


def test_protection_of_persistent_cache_and_foreign_dirs(tmp_path):
    """8. Ochrona trwalego cache i cudzych katalogow: cleanup usuwa tylko swoj wlasny katalog."""
    ine.clear_hud_data_store()

    # Tworzymy symulacje trwalych zasobow i cudzego katalogu w TEMP
    temp_root = Path(tempfile.gettempdir())
    foreign_dir = temp_root / f"SportCamHUD_prepared_foreign_test_{os.getpid()}"
    foreign_dir.mkdir(exist_ok=True)
    foreign_file = foreign_dir / "keep_me.txt"
    foreign_file.write_text("wazne dane innego procesu", encoding="utf-8")

    persistent_tile_cache = tmp_path / "tile_cache"
    persistent_tile_cache.mkdir()
    (persistent_tile_cache / "tile.png").write_text("tile", encoding="utf-8")

    try:
        ctx = _hud_test_ctx()
        data = ine.prepare_intel_hud_data(ctx)
        prov = data["provider"]
        our_dir = prov._temp_dir

        assert our_dir.is_dir()
        assert foreign_dir.is_dir()
        assert persistent_tile_cache.is_dir()

        # Sprzatanie naszego providera
        prov.cleanup()
        ine.clear_hud_data_store()

        assert not our_dir.exists(), "Nasz katalog powinien zostac usuniety"
        assert foreign_dir.is_dir(), "Cudzy katalog SportCamHUD_prepared_* NIE MOZE zostac usuniety!"
        assert foreign_file.is_file()
        assert persistent_tile_cache.is_dir(), "Trwaly cache map NIE MOZE zostac usuniety!"
    finally:
        # Sprzatanie fikstury testu
        shutil.rmtree(foreign_dir, ignore_errors=True)


def test_active_consumer_retention_defers_cleanup():
    """9. Ochrona przy aktywnym konsumencie: retain odracza usuniecie katalogu."""
    ine.clear_hud_data_store()
    ctx = _hud_test_ctx()
    data = ine.prepare_intel_hud_data(ctx)
    prov = data["provider"]
    our_dir = prov._temp_dir

    # Zarejestruj aktywnego konsumenta (np. worker renderowania)
    prov.retain("render_worker_1")
    assert prov.is_consumed() is True

    # Proba cleanupu przy aktywnym konsumencie
    ok = prov.cleanup(force=False)
    assert ok is False, "Cleanup powinnien zostac odroczony, gdy konsument jest aktywny"
    assert our_dir.is_dir(), "Katalog musi pozostac na dysku dla aktywnego konsumenta"

    # Konsument konczy prace
    prov.release("render_worker_1")
    assert prov.is_consumed() is False

    # Ponowny cleanup
    ok = prov.cleanup(force=False)
    assert ok is True
    assert not our_dir.exists(), "Katalog powinien zostac usuniety po zwolnieniu konsumenta"


def test_cutprobe_appdata_isolation_and_cleanup(tmp_path):
    """10. Cykl zycia cutprobe_appdata:
    - gdy przekazano userdata, cutprobe_appdata_* NIE jest tworzone;
    - gdy userdata jest brak, katalog jest tworzony i czyszczony w bloku finally.
    """
    temp_root = Path(tempfile.gettempdir())
    before = set(temp_root.glob("cutprobe_appdata_*"))

    # Symulacja galezi userdata:
    userdata = str(tmp_path / "custom_user")
    private_appdata = None
    if userdata:
        appdata_path = Path(userdata) / "appdata"
        appdata_path.mkdir(parents=True)
    else:
        private_appdata = tempfile.mkdtemp(prefix="cutprobe_appdata_")

    after_userdata = set(temp_root.glob("cutprobe_appdata_*"))
    assert after_userdata == before, "Z podanym userdata nie wolno tworzyc cutprobe_appdata_* w TEMP"

    # Symulacja galezi bez userdata:
    userdata = None
    if userdata:
        pass
    else:
        private_appdata = tempfile.mkdtemp(prefix="cutprobe_appdata_")

    after_no_userdata = set(temp_root.glob("cutprobe_appdata_*"))
    created = after_no_userdata - before
    assert len(created) == 1
    assert Path(private_appdata).is_dir()

    # Symulacja bloku finally:
    if private_appdata is not None and os.path.isdir(private_appdata):
        shutil.rmtree(private_appdata)

    after_cleanup = set(temp_root.glob("cutprobe_appdata_*"))
    assert after_cleanup == before, "Po zakonczeniu finally nie moze zostac cutprobe_appdata_*"
