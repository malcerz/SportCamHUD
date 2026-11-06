"""tests/test_export_queue_scheduler_lifecycle.py — testy cyklu życia harmonogramu kolejki eksportu.

Weryfikuje scenariusze A–L wymagane po zgłoszeniu:
"kolejka automatycznie uruchamia nowy eksport po zakończeniu poprzedniej serii"

Scenariusze:
  A: Dodanie do nieuruchomionej kolejki -> status queued, brak startu.
  B: Start kolejki -> sekwencyjne wykonanie zadań serii.
  C: Dodanie zadania podczas aktywnej serii -> dołączenie do bieżącej serii.
  D: Zakończenie ostatniego zadania -> automatyczne przejście w stan paused/idle (drain).
  E: Dodanie zadania po zakończeniu całej serii -> status queued, ZERO startu.
  F: Kolejny Start po dodaniu -> wykonanie nowej serii i ponowny auto-pause.
  G: Pauza w trakcie renderu -> aktywny eksport dobiega końca, kolejne oczekują.
  H: Błąd ostatniego zadania -> auto-pause po zakończeniu serii błędów.
  I: STOP i anulowanie aktywnego eksportu -> stan paused, brak autostartu kolejnych.
  J: Restart aplikacji / przeładowanie kolejki -> brak samoczynnego eksportu.
  K: Współbieżność (race condition): add_job i kończenie poprzedniego zadania.
  L: YouTube upload (jeśli aktywny) -> auto-pause dopiero po zakończeniu uploadu.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.gui.export_queue import ExportJob, ExportQueue


def make_queue(tmp_path: Path) -> ExportQueue:
    """Stwórz świeżą instancję ExportQueue w izolowanym katalogu."""
    q = ExportQueue(appdata_dir=tmp_path)
    q._jobs = []
    q._active_render_id = None
    q._active_upload_id = None
    q._paused = True
    q._stopped = False
    return q


def make_job(name: str = "test", **kwargs) -> ExportJob:
    defaults = dict(
        video_paths=[f"Video/{name}.mp4"],
        fit_path=f"Video/{name}.fit",
        gpx_path="",
        layout={"indicators": {}},
        options={"encoder": "amd", "bitrate": "40M"},
        output_path=f"out_{name}.mp4",
    )
    defaults.update(kwargs)
    return ExportJob(**defaults)


# ── Scenariusz A: Dodanie do nieuruchomionej kolejki ─────────────────────────

def test_scenario_a_add_job_to_unstarted_queue_does_not_start(tmp_path):
    q = make_queue(tmp_path)
    job = make_job("job_a")
    dispatched = []

    q.set_render_callback(lambda j: dispatched.append(j.job_id))
    q.add_job(job)

    # Daj schedulerowi czas na ewentualny (błędny) start
    time.sleep(0.3)

    assert len(dispatched) == 0, "Zadanie nie powinno wystartować w nieuruchomionej kolejce"
    assert job.render_status == "queued", f"Status zadania powinien być 'queued', otrzymano: {job.render_status}"
    assert q.is_paused is True
    assert q.get_active_render_id() is None
    q.stop()


# ── Scenariusz B: Start kolejki wykonuje zadania sekwencyjnie ─────────────────

def test_scenario_b_start_queue_executes_series_sequentially(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_b1")
    j2 = make_job("job_b2")
    q.add_job(j1)
    q.add_job(j2)

    picked = []
    pick_event = threading.Event()

    def on_pick(j: ExportJob):
        picked.append(j.job_id)
        pick_event.set()

    q.set_render_callback(on_pick)
    q.start()

    assert pick_event.wait(timeout=2.0), "Job 1 nie został pobrany"
    assert picked == [j1.job_id]

    pick_event.clear()
    q.notify_render_started(j1.job_id)
    q.notify_render_done(j1.job_id, success=True)
    assert j1.render_status == "done"

    # Job 2 powinien automatycznie wystartować jako część tej samej serii
    assert pick_event.wait(timeout=2.0), "Job 2 powinien wystartować automatycznie po Job 1"
    assert picked == [j1.job_id, j2.job_id]
    q.stop()


# ── Scenariusz C: Dodanie podczas aktywnej serii -> dołączenie do serii ────────

def test_scenario_c_add_job_during_active_series_joins_series(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_c1")
    q.add_job(j1)

    picked = []
    j1_picked = threading.Event()
    j2_picked = threading.Event()

    def on_pick(j: ExportJob):
        picked.append(j.job_id)
        if j.job_id == j1.job_id:
            j1_picked.set()
        else:
            j2_picked.set()

    q.set_render_callback(on_pick)
    q.start()

    assert j1_picked.wait(timeout=2.0)
    q.notify_render_started(j1.job_id)

    # Dodaj Job 2 W TRAKCIE trwania Job 1
    j2 = make_job("job_c2")
    q.add_job(j2)
    assert j2.render_status == "queued"

    # Dokończ Job 1
    q.notify_render_done(j1.job_id, success=True)

    # Job 2 powinien dołączyć do trwającej serii i wystartować
    assert j2_picked.wait(timeout=2.0), "Job 2 dodany w trakcie serii powinien dołączyć i wystartować"
    assert picked == [j1.job_id, j2.job_id]
    q.stop()


# ── Scenariusz D: Zakończenie ostatniego zadania -> auto-pause (drain) ────────

def test_scenario_d_queue_auto_pauses_when_series_completes(tmp_path):
    signals_mock = MagicMock()
    q = ExportQueue(signals=signals_mock, appdata_dir=tmp_path)
    j1 = make_job("job_d1")
    q.add_job(j1)

    picked_event = threading.Event()
    q.set_render_callback(lambda j: picked_event.set())
    q.start()

    assert picked_event.wait(timeout=2.0)
    q.notify_render_started(j1.job_id)
    assert q.is_paused is False

    # Zakończenie ostatniego (i jedynego) zadania
    q.notify_render_done(j1.job_id, success=True)

    # Kolejka musi natychmiast lub niemal natychmiast przejść w stan paused
    deadline = time.time() + 2.0
    while time.time() < deadline and not q.is_paused:
        time.sleep(0.05)

    assert q.is_paused is True, "Kolejka powinna automatycznie przejść w stan paused po opróżnieniu"
    assert q.get_active_render_id() is None
    # Sygnał sig_queue_paused powinien zostać wyemitowany
    assert signals_mock.sig_queue_paused.emit.called
    q.stop()


# ── Scenariusz E: Dodanie po zakończeniu całej serii -> status queued, bez startu

def test_scenario_e_add_job_after_drain_remains_queued_without_export(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_e1")
    q.add_job(j1)

    picked = []
    q.set_render_callback(lambda j: picked.append(j.job_id))
    q.start()

    # Czekaj na start i dokończ j1
    deadline = time.time() + 2.0
    while time.time() < deadline and len(picked) == 0:
        time.sleep(0.05)
    assert picked == [j1.job_id]

    q.notify_render_started(j1.job_id)
    q.notify_render_done(j1.job_id, success=True)

    # Upewnij się, że kolejka jest w stanie paused
    deadline = time.time() + 2.0
    while time.time() < deadline and not q.is_paused:
        time.sleep(0.05)
    assert q.is_paused is True

    # Teraz użytkownik dodaje kolejny film przyciskiem "+ Dodaj"
    j2 = make_job("job_e2")
    q.add_job(j2)

    # Czekaj i sprawdź: film NIE MOŻE wystartować!
    time.sleep(0.5)

    assert len(picked) == 1, "Nowe zadanie dodane po zakończeniu serii NIE powinno startować samoczynnie!"
    assert j2.render_status == "queued", f"Nowe zadanie musi mieć status 'queued', ma: {j2.render_status}"
    assert q.is_paused is True
    assert q.get_active_render_id() is None
    q.stop()


# ── Scenariusz F: Kolejny Start wykonuje nową serię ──────────────────────────

def test_scenario_f_subsequent_start_executes_new_series(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_f1")
    q.add_job(j1)

    picked = []
    pick_event = threading.Event()

    def on_pick(j: ExportJob):
        picked.append(j.job_id)
        pick_event.set()

    q.set_render_callback(on_pick)
    q.start()

    assert pick_event.wait(timeout=2.0)
    q.notify_render_started(j1.job_id)
    q.notify_render_done(j1.job_id, success=True)

    # Czekaj na auto-pause
    deadline = time.time() + 2.0
    while time.time() < deadline and not q.is_paused:
        time.sleep(0.05)
    assert q.is_paused is True

    # Dodaj drugie zadanie
    pick_event.clear()
    j2 = make_job("job_f2")
    q.add_job(j2)
    time.sleep(0.2)
    assert len(picked) == 1, "Nie powinno wystartować bez Start"

    # Użytkownik klika Start
    q.start()
    assert pick_event.wait(timeout=2.0), "Po ręcznym kliknięciu Start zadanie powinno ruszyć"
    assert picked == [j1.job_id, j2.job_id]

    # Po zakończeniu j2 kolejka znów powinna się auto-zapauzować
    q.notify_render_started(j2.job_id)
    q.notify_render_done(j2.job_id, success=True)

    deadline = time.time() + 2.0
    while time.time() < deadline and not q.is_paused:
        time.sleep(0.05)
    assert q.is_paused is True
    q.stop()


# ── Scenariusz G: Pauza w trakcie renderu ─────────────────────────────────────

def test_scenario_g_pause_allows_active_to_finish_and_holds_remaining(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_g1")
    j2 = make_job("job_g2")
    q.add_job(j1)
    q.add_job(j2)

    picked = []
    pick_event = threading.Event()

    def on_pick(j: ExportJob):
        picked.append(j.job_id)
        pick_event.set()

    q.set_render_callback(on_pick)
    q.start()

    assert pick_event.wait(timeout=2.0)
    assert picked == [j1.job_id]
    q.notify_render_started(j1.job_id)

    # Użytkownik klika Pauza
    q.pause()
    assert q.is_paused is True

    # Aktywny render j1 dobiega końca
    q.notify_render_done(j1.job_id, success=True)
    assert j1.render_status == "done"

    # Czekaj i sprawdź: j2 NIE MOŻE wystartować
    time.sleep(0.4)
    assert picked == [j1.job_id], "Job 2 nie powinien startować gdy kolejka jest zapauzowana"
    assert j2.render_status == "queued"
    q.stop()


# ── Scenariusz H: Błąd ostatniego zadania -> auto-pause ──────────────────────

def test_scenario_h_error_on_last_job_drains_and_auto_pauses(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_h1")
    q.add_job(j1)

    pick_event = threading.Event()
    q.set_render_callback(lambda j: pick_event.set())
    q.start()

    assert pick_event.wait(timeout=2.0)
    q.notify_render_started(j1.job_id)

    # Błąd w renderowaniu zadania
    q.notify_render_done(j1.job_id, success=False, error_message="Encoder failed")
    assert j1.render_status == "error"

    # Kolejka powinna przejść w stan auto-paused
    deadline = time.time() + 2.0
    while time.time() < deadline and not q.is_paused:
        time.sleep(0.05)
    assert q.is_paused is True

    # Nowe zadanie dodane po błędzie nie powinno startować samo
    j2 = make_job("job_h2")
    q.add_job(j2)
    time.sleep(0.3)
    assert j2.render_status == "queued"
    assert q.get_active_render_id() is None
    q.stop()


# ── Scenariusz I: STOP i anulowanie ──────────────────────────────────────────

def test_scenario_i_stop_and_cancellation_preserves_paused_state(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_i1")
    j2 = make_job("job_i2")
    q.add_job(j1)
    q.add_job(j2)

    pick_event = threading.Event()
    q.set_render_callback(lambda j: pick_event.set())
    q.start()

    assert pick_event.wait(timeout=2.0)
    q.notify_render_started(j1.job_id)

    # Kliknięcie STOP
    q.cancel_active_render("Użytkownik kliknął STOP")
    assert j1.render_status == "cancelled"
    assert q.is_paused is True

    # Job 2 nie powinien startować
    time.sleep(0.4)
    assert j2.render_status == "queued"
    assert q.get_active_render_id() is None
    q.stop()


# ── Scenariusz J: Restart aplikacji -> brak samoczynnego eksportu ─────────────

def test_scenario_j_app_restart_does_not_autostart_queued_jobs(tmp_path):
    # Krok 1: Stwórz i zapisz kolejkę z oczekującym zadaniem
    q1 = make_queue(tmp_path)
    j1 = make_job("job_j1")
    q1.add_job(j1)
    q1.stop()

    # Krok 2: Symulacja restartu aplikacji - nowa instancja ExportQueue
    dispatched = []
    q2 = ExportQueue(appdata_dir=tmp_path)
    q2.set_render_callback(lambda j: dispatched.append(j.job_id))

    # Czekaj i upewnij się, że scheduler NIE wystartował samoczynnie
    time.sleep(0.5)

    assert q2.is_paused is True
    assert len(dispatched) == 0
    jobs = q2.get_jobs()
    assert len(jobs) == 1
    assert jobs[0].render_status == "queued"
    q2.stop()


# ── Scenariusz K: Wyścig (concurrency) add_job i kończenie zadania ───────────

def test_scenario_k_concurrency_race_add_job_and_notify_done(tmp_path):
    q = make_queue(tmp_path)
    j1 = make_job("job_k1")
    q.add_job(j1)

    picked = []
    q.set_render_callback(lambda j: picked.append(j.job_id))
    q.start()

    deadline = time.time() + 2.0
    while time.time() < deadline and len(picked) == 0:
        time.sleep(0.02)
    assert picked == [j1.job_id]

    q.notify_render_started(j1.job_id)

    # Uruchom współbieżne notify_done i add_job
    barrier = threading.Barrier(2)
    j2 = make_job("job_k2")

    def worker_finish():
        barrier.wait()
        q.notify_render_done(j1.job_id, success=True)

    def worker_add():
        barrier.wait()
        q.add_job(j2)

    t1 = threading.Thread(target=worker_finish)
    t2 = threading.Thread(target=worker_add)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Stan musi być spójny: albo j2 dołączyło do serii i wystartowało,
    # albo j2 zostało dodane po zakończeniu i oczekuje (queued).
    time.sleep(0.5)
    with q._lock:
        st = j2.render_status
        is_p = q._paused
    assert st in ("queued", "preparing", "running", "done")
    if st == "queued":
        assert is_p is True, "Jeśli zadanie oczekuje, kolejka musi być zapauzowana"
    q.stop()


# ── Scenariusz L: YouTube upload -> auto-pause dopiero po uploadzie ───────────

def test_scenario_l_youtube_upload_drains_only_after_upload_done(tmp_path, monkeypatch):
    import src.gui.export_queue as eq
    monkeypatch.setattr(eq, "ENABLE_YOUTUBE_UPLOAD", True)

    q = make_queue(tmp_path)
    j = make_job("job_l", yt_enabled=True)
    q.add_job(j)

    picked = []
    q.set_render_callback(lambda job: picked.append(job.job_id))

    # Mock uploader aby nie łączył się z Google API
    mock_upload = MagicMock(return_value="fake_video_id_123")
    monkeypatch.setattr(eq.YouTubeUploader, "upload", mock_upload)

    q.start()

    deadline = time.time() + 2.0
    while time.time() < deadline and len(picked) == 0:
        time.sleep(0.02)
    assert picked == [j.job_id]

    # Zakończenie renderu -> start uploadu
    q.notify_render_started(j.job_id)
    q.notify_render_done(j.job_id, success=True)

    # Czekaj na zakończenie uploadu i auto-pause
    deadline = time.time() + 3.0
    while time.time() < deadline and not q.is_paused:
        time.sleep(0.05)

    assert j.render_status == "done"
    assert j.upload_status == "done"
    assert j.yt_video_id == "fake_video_id_123"
    assert q.is_paused is True, "Po zakończeniu zarówno renderu jak i uploadu kolejka musi przejść w auto-pause"

    # Nowe zadanie dodane po całym procesie nie może wystartować samo
    j2 = make_job("job_l2")
    q.add_job(j2)
    time.sleep(0.3)
    assert j2.render_status == "queued"
    assert len(picked) == 1
    q.stop()
