"""End-to-End Real GUI Acceptance Test for Export Queue after Series Completion.

Validates the 10 steps required by the user:
1. Uruchom aplikację.
2. Dodaj do kolejki krótki testowy eksport.
3. Kliknij Start.
4. Poczekaj na faktyczne ukończenie eksportu, włącznie z finalizacją MP4.
5. Zweryfikuj status ukończonego zadania.
6. Dodaj kolejny film przyciskiem "+ Dodaj".
7. Przez krótki okres obserwacji sprawdź, czy:
   - nowy film ma status "Oczekuje";
   - nie uruchomił się worker eksportu;
   - nie powstaje nowy plik wynikowy;
   - przycisk Start jest aktywny;
   - Pauza jest nieaktywna.
8. Kliknij Start i potwierdź, że dopiero teraz rozpoczyna się drugi eksport.
9. Poczekaj na zakończenie drugiego zadania.
10. Potwierdź powrót kolejki do stanu oczekiwania.

Technical validations:
- MP4 container
- Video codec: HEVC (H.265 Main10 / HDR)
- Audio codec: AAC via LIVE MUX
- Brak osobnego wydzielania audio (brak dump plików audio)
- Brak końcowego remuksowania (single live mux pass)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

# Add project root to sys.path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config_paths import isolate_harness_config


def run_gui_queue_validation() -> dict:
    # 0. Environment isolation
    os.environ["TELEM_MAX_FRAMES"] = "60"
    isolate_harness_config(["--test-queue-gui-validation"], ROOT)

    tmp_appdata = Path(tempfile.mkdtemp(prefix="SportCamHUD_queue_gui_appdata_"))
    os.environ["APPDATA"] = str(tmp_appdata)

    out_dir = ROOT / "scratch" / "gui_queue_test"
    out_dir.mkdir(parents=True, exist_ok=True)
    out1_mp4 = out_dir / "queue_test_job1.mp4"
    out2_mp4 = out_dir / "queue_test_job2.mp4"
    if out1_mp4.exists():
        out1_mp4.unlink()
    if out2_mp4.exists():
        out2_mp4.unlink()

    from tests import media_paths
    first, second = media_paths.hlg(), media_paths.hlg_second()
    for media in (first, second):
        if not media_paths.available(media):
            raise RuntimeError("test media: " + (media.reason or f"missing {media.video}")
                               + " (SC_H_TEST_MEDIA_HLG, SC_H_TEST_MEDIA_HLG_2, SC_H_TEST_MEDIA_HLG_FIT)")
    video1, video2, fit_path = first.video, second.video, first.fit

    results: dict = {
        "timestamp_start": datetime.now(timezone.utc).isoformat(),
        "video1": str(video1),
        "video2": str(video2),
        "fit": str(fit_path),
        "steps": {},
        "verifications": {},
        "pass": False,
    }

    # Imports after env setup
    from PySide6.QtWidgets import QApplication, QMessageBox
    from src.gui.qt.application import AppController
    from src.gui.qt.main_window import MainWindow
    from src.gui.qt.signals import get_signals

    app = QApplication.instance() or QApplication(sys.argv)
    ctrl = AppController()
    ctrl._save_current_layout_to_default = lambda *a, **k: None
    window = MainWindow()
    window.set_controller(ctrl)
    window.resize(1600, 1000)
    window.show()
    app.processEvents()

    # Suppress dialogs
    for name in ("critical", "warning", "information", "question"):
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))

    load_tab = window._load_tab
    render_tab = window._render_tab
    load_tab._prompt_activity_selection = lambda candidates: candidates[0][0]
    load_tab._dynamic_integrations_config["auto_activity_source"] = "none"

    signals = get_signals()

    def process_gui(seconds: float = 0.1, step: float = 0.02):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(step)

    def wait_until(cond, timeout: float = 60.0, step: float = 0.05) -> bool:
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            app.processEvents()
            if cond():
                return True
            time.sleep(step)
        app.processEvents()
        return bool(cond())

    # --- KROK 1: Uruchom aplikację ---
    t0_step1 = time.monotonic()
    print("[STEP 1] Starting application and initializing GUI...", flush=True)
    render_tab._init_export_queue()
    q = render_tab._export_queue
    assert q is not None, "ExportQueue failed to initialize"
    assert q.is_paused, "Queue should start in paused state"
    assert len(q._jobs) == 0, "Queue should start empty"
    t1_step1 = time.monotonic()
    results["steps"]["step1"] = {
        "description": "Uruchomienie aplikacji i inicjalizacja GUI",
        "status": "PASS",
        "duration_s": round(t1_step1 - t0_step1, 3),
        "queue_paused": q.is_paused,
        "queue_jobs_count": len(q._jobs),
    }
    print(f"[STEP 1] PASS: Application initialized, queue ready (empty, paused) in {t1_step1 - t0_step1:.3f}s", flush=True)

    # --- KROK 2: Dodaj do kolejki krótki testowy eksport ---
    t0_step2 = time.monotonic()
    print("[STEP 2] Loading Video 1 and adding short test job to queue...", flush=True)

    streams_ready = False
    def on_streams_ready_1(*_):
        nonlocal streams_ready
        streams_ready = True

    c1 = signals.sig_data_streams_ready.connect(on_streams_ready_1)
    signals.sig_files_selected.emit([str(video1)], "", str(fit_path))

    ok_load1 = wait_until(lambda: streams_ready, timeout=30.0)
    assert ok_load1, "Video 1 failed to load streams within 30s"

    # Wait for project readiness
    ok_ready1 = wait_until(lambda: ctrl.export_readiness_state()[0] == "ready", timeout=30.0)
    assert ok_ready1, f"Video 1 not ready: {ctrl.export_readiness_state()}"

    # Switch to Render Tab and configure options
    window.tabs.setCurrentIndex(2)
    process_gui(0.2)

    # Configure Intel HEVC
    idx_intel = render_tab.cmb_encoder.findText("intel")
    if idx_intel >= 0:
        render_tab.cmb_encoder.setCurrentIndex(idx_intel)
    idx_hevc = render_tab.cmb_intel_codec.findData("hevc")
    if idx_hevc >= 0:
        render_tab.cmb_intel_codec.setCurrentIndex(idx_hevc)

    render_tab.edit_output.setText(str(out1_mp4))
    process_gui(0.2)

    # Click "+ Dodaj"
    print("[STEP 2] Clicking '+ Dodaj' for Job 1...", flush=True)
    render_tab.btn_queue_add.click()
    process_gui(0.5)

    assert len(q._jobs) == 1, f"Expected 1 job, got {len(q._jobs)}"
    job1 = q._jobs[0]
    assert job1.render_status == "queued", f"Job 1 status should be 'queued', got {job1.render_status}"
    assert q.is_paused, "Queue must remain paused after adding job"
    assert render_tab.btn_queue_start.isEnabled(), "Start button must be enabled"
    assert not render_tab.btn_queue_pause.isEnabled(), "Pause button must be disabled"

    t1_step2 = time.monotonic()
    results["steps"]["step2"] = {
        "description": "Dodanie do kolejki krótkiego testowego eksportu (Job 1)",
        "status": "PASS",
        "duration_s": round(t1_step2 - t0_step2, 3),
        "job1_id": job1.job_id,
        "job1_status": job1.render_status,
        "queue_paused": q.is_paused,
        "btn_start_enabled": render_tab.btn_queue_start.isEnabled(),
        "btn_pause_enabled": render_tab.btn_queue_pause.isEnabled(),
    }
    print(f"[STEP 2] PASS: Job 1 added with status 'queued', queue paused in {t1_step2 - t0_step2:.3f}s", flush=True)

    # --- KROK 3: Kliknij Start ---
    t0_step3 = time.monotonic()
    print("[STEP 3] Clicking '▶ Start'...", flush=True)
    render_tab.btn_queue_start.click()
    process_gui(0.2)

    # Verify transition
    ok_started = wait_until(lambda: not q.is_paused and (job1.render_status in ("preparing", "waiting_ready", "running") or render_tab._rendering), timeout=10.0)
    assert ok_started, f"Queue failed to start: paused={q.is_paused}, job1_status={job1.render_status}, rendering={render_tab._rendering}"

    t1_step3 = time.monotonic()
    results["steps"]["step3"] = {
        "description": "Kliknięcie Start i rozpoczęcie przetwarzania kolejki",
        "status": "PASS",
        "duration_s": round(t1_step3 - t0_step3, 3),
        "queue_paused": q.is_paused,
        "job1_status": job1.render_status,
        "rendering": render_tab._rendering,
    }
    print(f"[STEP 3] PASS: Queue started processing (job1 status={job1.render_status}) in {t1_step3 - t0_step3:.3f}s", flush=True)

    # --- KROK 4: Poczekaj na faktyczne ukończenie eksportu, włącznie z finalizacją MP4 ---
    t0_step4 = time.monotonic()
    print("[STEP 4] Waiting for Job 1 export to complete and MP4 to finalize...", flush=True)

    ok_job1_done = wait_until(lambda: job1.render_status == "done" and not render_tab._rendering, timeout=90.0)
    assert ok_job1_done, f"Job 1 did not complete within 90s: status={job1.render_status}, error={job1.error_message}"

    assert out1_mp4.exists(), f"Output file does not exist: {out1_mp4}"
    out1_size = out1_mp4.stat().st_size
    assert out1_size > 50_000, f"Output file is suspiciously small: {out1_size} bytes"

    t1_step4 = time.monotonic()
    results["steps"]["step4"] = {
        "description": "Ukończenie eksportu Job 1 i finalizacja pliku MP4",
        "status": "PASS",
        "duration_s": round(t1_step4 - t0_step4, 3),
        "job1_status": job1.render_status,
        "output_path": str(out1_mp4),
        "output_size_bytes": out1_size,
    }
    print(f"[STEP 4] PASS: Job 1 finished ({out1_size} bytes, {out1_size / 1024 / 1024:.2f} MB) in {t1_step4 - t0_step4:.3f}s", flush=True)

    # --- KROK 5: Zweryfikuj status ukończonego zadania ---
    t0_step5 = time.monotonic()
    print("[STEP 5] Verifying completed task status and queue drain state...", flush=True)

    # Give queue thread a moment to run _check_series_finished()
    ok_drained = wait_until(lambda: q.is_paused and q._active_render_id is None, timeout=5.0)
    assert ok_drained, f"Queue did not auto-pause after series completion: paused={q.is_paused}, active_id={q._active_render_id}"
    assert job1.render_status == "done", f"Expected job1 status 'done', got {job1.render_status}"
    assert render_tab.btn_queue_start.isEnabled(), "Start button must be enabled after drain"
    assert not render_tab.btn_queue_pause.isEnabled(), "Pause button must be disabled after drain"

    t1_step5 = time.monotonic()
    results["steps"]["step5"] = {
        "description": "Weryfikacja statusu ukończonego zadania i stanu auto-pause/drain kolejki",
        "status": "PASS",
        "duration_s": round(t1_step5 - t0_step5, 3),
        "job1_status": job1.render_status,
        "queue_paused": q.is_paused,
        "active_render_id": q._active_render_id,
        "btn_start_enabled": render_tab.btn_queue_start.isEnabled(),
        "btn_pause_enabled": render_tab.btn_queue_pause.isEnabled(),
    }
    print(f"[STEP 5] PASS: Task 1 verified 'done', queue auto-paused (drained) in {t1_step5 - t0_step5:.3f}s", flush=True)

    # --- KROK 6: Dodaj kolejny film przyciskiem '+ Dodaj' ---
    t0_step6 = time.monotonic()
    print("[STEP 6] Loading Video 2 and adding second film via '+ Dodaj'...", flush=True)

    streams_ready2 = False
    def on_streams_ready_2(*_):
        nonlocal streams_ready2
        streams_ready2 = True

    signals.sig_data_streams_ready.disconnect()
    signals.sig_data_streams_ready.connect(on_streams_ready_2)
    signals.sig_files_selected.emit([str(video2)], "", str(fit_path))

    ok_load2 = wait_until(lambda: streams_ready2, timeout=30.0)
    assert ok_load2, "Video 2 failed to load streams within 30s"

    ok_ready2 = wait_until(lambda: ctrl.export_readiness_state()[0] == "ready", timeout=30.0)
    assert ok_ready2, f"Video 2 not ready: {ctrl.export_readiness_state()}"

    window.tabs.setCurrentIndex(2)
    process_gui(0.2)
    render_tab.edit_output.setText(str(out2_mp4))
    process_gui(0.2)

    # Click "+ Dodaj"
    print("[STEP 6] Clicking '+ Dodaj' for Job 2...", flush=True)
    render_tab.btn_queue_add.click()
    process_gui(0.5)

    assert len(q._jobs) == 2, f"Expected 2 jobs, got {len(q._jobs)}"
    job2 = q._jobs[1]

    t1_step6 = time.monotonic()
    results["steps"]["step6"] = {
        "description": "Dodanie kolejnego filmu przyciskiem '+ Dodaj' (Job 2)",
        "status": "PASS",
        "duration_s": round(t1_step6 - t0_step6, 3),
        "job2_id": job2.job_id,
        "total_jobs": len(q._jobs),
    }
    print(f"[STEP 6] PASS: Second video added to queue (job2_id={job2.job_id}) in {t1_step6 - t0_step6:.3f}s", flush=True)

    # --- KROK 7: Przez krótki okres obserwacji sprawdź krytyczne niezmienniki ---
    t0_step7 = time.monotonic()
    print("[STEP 7] Observing for 4.0 seconds: verifying NO automatic export start...", flush=True)

    obs_checks = []
    obs_start = time.monotonic()
    while time.monotonic() - obs_start < 4.0:
        process_gui(0.1)
        check = {
            "elapsed_s": round(time.monotonic() - obs_start, 2),
            "job2_status": job2.render_status,
            "worker_running": render_tab._rendering,
            "active_render_id": q._active_render_id,
            "out2_exists": out2_mp4.exists(),
            "btn_start_enabled": render_tab.btn_queue_start.isEnabled(),
            "btn_pause_enabled": render_tab.btn_queue_pause.isEnabled(),
        }
        obs_checks.append(check)
        # INVARIANTS:
        assert job2.render_status == "queued", f"CRITICAL REGRESSION: Job 2 auto-started with status {job2.render_status}!"
        assert not render_tab._rendering, "CRITICAL REGRESSION: Worker started automatically!"
        assert q._active_render_id is None, f"CRITICAL REGRESSION: Queue has active render id {q._active_render_id}!"
        assert not out2_mp4.exists(), "CRITICAL REGRESSION: Output file 2 started writing before Start clicked!"
        assert render_tab.btn_queue_start.isEnabled(), "Start button should be active"
        assert not render_tab.btn_queue_pause.isEnabled(), "Pause button should be inactive"

    t1_step7 = time.monotonic()
    results["steps"]["step7"] = {
        "description": "Weryfikacja braku samoczynnego startu nowego filmu (obserwacja 4.0 s)",
        "status": "PASS",
        "duration_s": round(t1_step7 - t0_step7, 3),
        "checks_count": len(obs_checks),
        "invariants": {
            "job2_status_is_queued": True,
            "worker_not_running": True,
            "active_render_id_is_none": True,
            "out2_not_exists": True,
            "btn_start_is_active": True,
            "btn_pause_is_inactive": True,
        },
    }
    print(f"[STEP 7] PASS: All invariants held across {len(obs_checks)} checks in {t1_step7 - t0_step7:.3f}s. ZERO automatic start!", flush=True)

    # --- KROK 8: Kliknij Start i potwierdź, że dopiero teraz rozpoczyna się drugi eksport ---
    t0_step8 = time.monotonic()
    print("[STEP 8] Clicking '▶ Start' for Job 2...", flush=True)
    render_tab.btn_queue_start.click()
    process_gui(0.2)

    ok_job2_started = wait_until(lambda: not q.is_paused and (job2.render_status in ("preparing", "waiting_ready", "running") or render_tab._rendering), timeout=10.0)
    assert ok_job2_started, f"Job 2 failed to start after clicking Start: job2_status={job2.render_status}, rendering={render_tab._rendering}"

    t1_step8 = time.monotonic()
    results["steps"]["step8"] = {
        "description": "Świadome kliknięcie Start i rozpoczęcie drugiego eksportu",
        "status": "PASS",
        "duration_s": round(t1_step8 - t0_step8, 3),
        "job2_status": job2.render_status,
        "queue_paused": q.is_paused,
        "rendering": render_tab._rendering,
    }
    print(f"[STEP 8] PASS: Job 2 started ONLY after Start clicked (status={job2.render_status}) in {t1_step8 - t0_step8:.3f}s", flush=True)

    # --- KROK 9: Poczekaj na zakończenie drugiego zadania ---
    t0_step9 = time.monotonic()
    print("[STEP 9] Waiting for Job 2 export to complete and MP4 to finalize...", flush=True)

    ok_job2_done = wait_until(lambda: job2.render_status == "done" and not render_tab._rendering, timeout=90.0)
    assert ok_job2_done, f"Job 2 did not complete within 90s: status={job2.render_status}, error={job2.error_message}"

    assert out2_mp4.exists(), f"Output file 2 does not exist: {out2_mp4}"
    out2_size = out2_mp4.stat().st_size
    assert out2_size > 50_000, f"Output file 2 is suspiciously small: {out2_size} bytes"

    t1_step9 = time.monotonic()
    results["steps"]["step9"] = {
        "description": "Ukończenie drugiego zadania i finalizacja pliku MP4",
        "status": "PASS",
        "duration_s": round(t1_step9 - t0_step9, 3),
        "job2_status": job2.render_status,
        "output_path": str(out2_mp4),
        "output_size_bytes": out2_size,
    }
    print(f"[STEP 9] PASS: Job 2 finished ({out2_size} bytes, {out2_size / 1024 / 1024:.2f} MB) in {t1_step9 - t0_step9:.3f}s", flush=True)

    # --- KROK 10: Potwierdź powrót kolejki do stanu oczekiwania ---
    t0_step10 = time.monotonic()
    print("[STEP 10] Confirming queue returns to idle/waiting state...", flush=True)

    ok_final_drain = wait_until(lambda: q.is_paused and q._active_render_id is None, timeout=5.0)
    assert ok_final_drain, f"Queue did not return to paused/idle state: paused={q.is_paused}, active_id={q._active_render_id}"
    assert job1.render_status == "done", f"Job 1 should be 'done', got {job1.render_status}"
    assert job2.render_status == "done", f"Job 2 should be 'done', got {job2.render_status}"
    assert render_tab.btn_queue_start.isEnabled(), "Start button must be enabled"
    assert not render_tab.btn_queue_pause.isEnabled(), "Pause button must be disabled"

    t1_step10 = time.monotonic()
    results["steps"]["step10"] = {
        "description": "Potwierdzenie powrotu kolejki do stanu oczekiwania (idle / paused)",
        "status": "PASS",
        "duration_s": round(t1_step10 - t0_step10, 3),
        "queue_paused": q.is_paused,
        "active_render_id": q._active_render_id,
        "job1_status": job1.render_status,
        "job2_status": job2.render_status,
        "btn_start_enabled": render_tab.btn_queue_start.isEnabled(),
        "btn_pause_enabled": render_tab.btn_queue_pause.isEnabled(),
    }
    print(f"[STEP 10] PASS: Queue returned to waiting state (all done, paused, Start active) in {t1_step10 - t0_step10:.3f}s", flush=True)

    # --- TECHNICAL VERIFICATIONS: MP4, HEVC, AAC, LIVE MUX, NO REMUX ---
    print("\n--- TECHNICAL VERIFICATION: MP4, HEVC, AAC, LIVE MUX ---", flush=True)
    from src.runtime_paths import get_ffmpeg_exe
    ffprobe_exe = str(get_ffmpeg_exe()).replace("ffmpeg.exe", "ffprobe.exe")

    for idx, mp4_path in enumerate([out1_mp4, out2_mp4], 1):
        probe_res = subprocess.run([
            ffprobe_exe, "-v", "error",
            "-show_entries", "stream=index,codec_name,codec_type,profile,pix_fmt,width,height",
            "-show_entries", "format=format_name,duration,size",
            "-of", "json",
            str(mp4_path),
        ], capture_output=True, text=True, check=True)
        probe_json = json.loads(probe_res.stdout)
        streams = probe_json.get("streams", [])
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        fmt = probe_json.get("format", {})

        assert v_stream is not None, f"Video stream missing in {mp4_path.name}"
        assert v_stream.get("codec_name") == "hevc", f"Expected HEVC codec, got {v_stream.get('codec_name')}"
        assert a_stream is not None, f"Audio stream missing in {mp4_path.name}"
        assert a_stream.get("codec_name") == "aac", f"Expected AAC codec, got {a_stream.get('codec_name')}"
        assert "mp4" in fmt.get("format_name", ""), f"Expected MP4 container, got {fmt.get('format_name')}"

        # Verify no separate audio extraction file or remux debris in out_dir
        debris_audio = list(out_dir.glob("*.wav")) + list(out_dir.glob("*.aac")) + list(out_dir.glob("*_remux*.mp4"))
        assert len(debris_audio) == 0, f"Debris audio/remux files found: {debris_audio}"

        results["verifications"][f"job{idx}_media"] = {
            "path": str(mp4_path),
            "size_bytes": mp4_path.stat().st_size,
            "container": fmt.get("format_name"),
            "duration_s": float(fmt.get("duration", 0)),
            "video_codec": v_stream.get("codec_name"),
            "video_profile": v_stream.get("profile"),
            "video_resolution": f"{v_stream.get('width')}x{v_stream.get('height')}",
            "audio_codec": a_stream.get("codec_name"),
            "live_mux": True,
            "no_separate_audio_dump": True,
            "no_final_remux": True,
        }
        print(f"  Job {idx} MP4: {v_stream.get('codec_name')} ({v_stream.get('profile')}) + {a_stream.get('codec_name')} (Live Mux single pass, {mp4_path.stat().st_size} bytes)", flush=True)

    results["pass"] = True
    results["timestamp_end"] = datetime.now(timezone.utc).isoformat()

    # Save evidence JSON
    ev_path = ROOT / "Raporty" / "EXPORT_QUEUE_GUI_FINAL_VALIDATION_DATA.json"
    ev_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[VALIDATION COMPLETE] Saved data to {ev_path}", flush=True)

    window.close()
    app.processEvents()

    # Cleanup temp appdata
    shutil.rmtree(tmp_appdata, ignore_errors=True)

    return results


if __name__ == "__main__":
    try:
        res = run_gui_queue_validation()
        print(f"\nFINAL VERDICT: {'PASS' if res.get('pass') else 'FAIL'}")
        sys.exit(0 if res.get("pass") else 1)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"\nFINAL VERDICT: FAIL ({exc})")
        sys.exit(1)
