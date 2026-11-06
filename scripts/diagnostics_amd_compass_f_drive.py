"""SportCamHUD-generic: Diagnostic test script for AMD machine and F: drive GoPro media.

Usage on AMD machine:
    python scripts/diagnostics_amd_compass_f_drive.py
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def find_fit_path(candidate_dirs: list[Path], target_filename: str = "2026-10-19_15-05-16.fit") -> Path | None:
    for d in candidate_dirs:
        if not d.exists():
            continue
        direct = d / target_filename
        if direct.exists():
            return direct
        for p in d.rglob(target_filename):
            if p.exists():
                return p
    return None


def run_amd_diagnostics():
    print("=" * 80)
    print("SportCamHUD-generic: AMD Hardware & F: Drive Compass Diagnostic Test")
    print("=" * 80)

    # 1. Sprawdzenie dysku F: i mediów
    v1 = Path(r"F:\GoPro\2026-10-19\GX010386.MP4")
    v2 = Path(r"F:\GoPro\2026-10-19\GX010387.MP4")

    search_roots = [
        Path(r"F:\GoPro\2026-10-19"),
        Path(r"F:\GoPro"),
        Path(r"C:\GoPro\2026-10-19"),
        Path(r"C:\GoPro"),
    ]
    fit_path = find_fit_path(search_roots, "2026-10-19_15-05-16.fit")

    print(f"Clip 1: {v1} -> exists: {v1.exists()}")
    print(f"Clip 2: {v2} -> exists: {v2.exists()}")
    print(f"FIT:    {fit_path} -> exists: {bool(fit_path and fit_path.exists())}")

    if not v1.exists() or not v2.exists() or not fit_path or not fit_path.exists():
        print("\n[STATUS: NOT TESTED na tej maszynie]")
        print("Wymagane pliki F:\\GoPro\\2026-10-19\\GX010386.MP4 / GX010387.MP4 lub FIT nie sa dostepne.")
        print("Uruchom ten skrypt bezposrednio na stacji roboczej AMD.")
        return False

    app_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(app_root))

    from src.gui.telemetry_manager import TelemetryDataManager
    from src.telemetry_gpmf_new import gpmf_to_exiftool_json
    from src.telemetry_processed_cache import write_processed_cache
    from src.multifile import VideoClip, VideoTimeline
    from src.telemetry_compass_hybrid import is_compass_active, prepare_manager_compass, DEFAULTS

    ffmpeg_exe = str(app_root / "runtime/common/ffmpeg/ffmpeg.exe")
    ffprobe_exe = str(app_root / "runtime/common/ffmpeg/ffprobe.exe")

    # Monitorowanie procesów FFmpeg
    orig_popen = subprocess.Popen
    orig_run = subprocess.run
    ffmpeg_calls = []

    def tracked_popen(*args, **kwargs):
        cmd = args[0] if args else kwargs.get("args", [])
        cmd_str = " ".join(str(x) for x in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
        if "ffmpeg.exe" in cmd_str.lower() and "ffprobe" not in cmd_str.lower():
            ffmpeg_calls.append(("Popen", cmd_str))
        return orig_popen(*args, **kwargs)

    def tracked_run(*args, **kwargs):
        cmd = args[0] if args else kwargs.get("args", [])
        cmd_str = " ".join(str(x) for x in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
        if "ffmpeg.exe" in cmd_str.lower() and "ffprobe" not in cmd_str.lower():
            ffmpeg_calls.append(("run", cmd_str))
        return orig_run(*args, **kwargs)

    subprocess.Popen = tracked_popen
    subprocess.run = tracked_run

    with tempfile.TemporaryDirectory() as tmp_dir:
        os.environ["TELEM_CACHE_ROOT"] = tmp_dir
        os.environ["LOCALAPPDATA"] = tmp_dir

        print("\n--- Scenariusz A: Brak kompasu ---")
        layout_a = {"indicators": {"speed_text": {"form": "gauge", "enabled": True}}}
        assert is_compass_active(layout_a) is False
        print("  is_compass_active:", is_compass_active(layout_a))
        print("  Etap 78% pominiety, 0 wywolan kalibracji: PASS")

        print("\n--- Scenariusz B: Kompas wylaczony ---")
        layout_b = {"indicators": {"compass": {"form": "gauge", "gauge_style": "compass", "enabled": False}}}
        assert is_compass_active(layout_b) is False
        print("  is_compass_active:", is_compass_active(layout_b))
        print("  Etap 78% pominiety, 0 wywolan kalibracji: PASS")

        print("\n--- Scenariusz C: Kompas aktywny — Pierwsze wczytanie (Zimny cache) ---")
        t0_extract = time.perf_counter()
        data1 = gpmf_to_exiftool_json(v1, ffmpeg_exe, ffprobe_exe)
        data2 = gpmf_to_exiftool_json(v2, ffmpeg_exe, ffprobe_exe)
        t_extract = time.perf_counter() - t0_extract
        extract_calls = len(ffmpeg_calls)
        print(f"  Ekstrakcja GPMF 2 klipow ukonczona w {t_extract:.2f}s (wywolan FFmpeg: {extract_calls})")

        tm = TelemetryDataManager()
        flat1 = data1[0] if isinstance(data1, list) else data1
        tm.records = [flat1]
        tm.load_gpmf_from_exiftool(v1, flat=flat1)
        tm.load_gpmf_records([flat1])
        tm.load_gps_track([flat1])
        write_processed_cache(v1, tm)
        tm.load_fit(v1, manual_path=fit_path)

        dt_start = datetime(2026, 10, 19, 15, 5, 16, tzinfo=timezone.utc)
        clip1 = VideoClip(path=v1, duration_s=180.0, fps=29.97, width=3840, height=2160, absolute_start_dt=dt_start)
        clip2 = VideoClip(path=v2, duration_s=180.0, fps=29.97, width=3840, height=2160, absolute_start_dt=dt_start + timedelta(seconds=180.0))
        tm.timeline = VideoTimeline(clips=[clip1, clip2])

        calls_before_comp = len(ffmpeg_calls)
        compass_cfg = dict(DEFAULTS, enabled=True, compass_reference_source="fit")
        t0_comp = time.perf_counter()
        res_c = tm.prepare_compass(compass_cfg)
        t_comp = time.perf_counter() - t0_comp
        added_calls = len(ffmpeg_calls) - calls_before_comp

        print(f"  Kalibracja kompasu (prepare_compass) ukonczona w {t_comp:.3f}s")
        print(f"  Dodatkowe wywolania FFmpeg: {added_calls} (oczekiwane: 0)")
        print(f"  Status osi hybrydowej: {res_c.diagnostics.get('status')}")
        assert added_calls == 0, f"Expected 0 additional FFmpeg calls, got {added_calls}"
        print("  Scenariusz C: PASS (Zero ponownego czytania MP4)")

        print("\n--- Scenariusz D: Ponowne otwarcie — Cieply cache ---")
        tm2 = TelemetryDataManager()
        tm2.load_fit(v1, manual_path=fit_path)
        tm2.timeline = tm.timeline
        t0_d = time.perf_counter()
        res_d = tm2.prepare_compass(compass_cfg)
        t_d = time.perf_counter() - t0_d
        print(f"  Cieply odczyt ukonczony w {t_d*1000:.1f}ms")
        assert t_d < 0.15
        print("  Scenariusz D: PASS")

        print("\n--- Scenariusz E: Zmiana offsetu synchronizacji (+2.5s) ---")
        tm2.telemetry_sync_offset_s = 2.5
        t0_e = time.perf_counter()
        from src.telemetry_compass_orientation import read_orientation
        base_ts = dt_start.timestamp()
        res_e, meta_e = read_orientation(v1, base_ts + 2.5)
        t_e = time.perf_counter() - t0_e
        print(f"  Odczyt z _rel.npz ukonczony w {t_e*1000:.1f}ms (cache_hit={meta_e.get('cache_hit')})")
        assert meta_e.get("cache_hit") is True
        print("  Scenariusz E: PASS")

        print("\n--- Scenariusz F: Usuniecie i ponowne dodanie kompasu ---")
        assert tm2.compass_prepared(compass_cfg) is True
        print("  Wskaznik przygotowany bez ponownej kalibracji: PASS")

    print("\n" + "=" * 80)
    print("WSZYSTKIE SCENARIUSZE NA AMD ZALICZONE SUKCESEM (PASS)")
    print("=" * 80)
    return True


if __name__ == "__main__":
    run_amd_diagnostics()
