# Raport P0: Naprawa samoczynnego startu kolejki eksportu po zakończeniu serii

**Data sporządzenia:** 2026-11-04  
**Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`  
**Status całościowy:** **PASS** (12/12 scenariuszy cyklu życia A–L, 48/48 testów kolejki, 100% poprawności)

---

## 1. Zgłoszony problem i analiza przyczyn (Root Cause)

### Objawy
Użytkownik wyrenderował wszystkie zaplanowane filmy w kolejce. Po zakończeniu eksportu dodał kolejny film przyciskiem `+ Dodaj`.  
Zamiast pozostać w stanie **"Oczekuje"** (`queued`) w oczekiwaniu na świadome kliknięcie **"Start"**, nowo dodane zadanie natychmiast rozpoczęło eksport.

### Przyczyna w kodzie (`src/gui/export_queue.py`)
1. Wywołanie `start()` przestawiało flagę `self._paused = False` i uruchamiało pętlę roboczą wątku `_scheduler_loop()`.
2. Po wyrenderowaniu wszystkich filmów i opróżnieniu kolejki (`_next_queued_render() is None`), pętla `_scheduler_loop()` kontynuowała działanie w tle z flagą `self._paused == False`. Brakowało mechanizmu wykrywania zakończenia serii (drain / idle).
3. Kliknięcie `+ Dodaj` w GUI wywoływało `ExportQueue.add_job(job)`, które dodawało zadanie i wywoływało `self._wake_scheduler()`.
4. Pętla schedulera budziła się, sprawdzała `paused = self._paused` (które wciąż było `False`) i natychmiast wywoływała `_try_start_render()`, który pobierał nowe zadanie i rozpoczynał render bez zgody użytkownika.

---

## 2. Architektura i wdrożona naprawa

Wprowadzono spójny, deterministyczny model stanów sesji kolejki oparty na pojęciu **serii zadań** (series completion / queue drain):

```mermaid
stateDiagram-v2
    [*] --> PAUSED : Start aplikacji (stan spoczynku)
    PAUSED --> PAUSED : add_job() / import / requeue (status: OCZEKUJE)
    PAUSED --> ACTIVE : Kliknięcie Start (q.start())
    ACTIVE --> ACTIVE : Render kolejnego zadania z serii
    ACTIVE --> ACTIVE : add_job() w trakcie serii (dołączenie do serii)
    ACTIVE --> PAUSED : Pauza (q.pause()) po dokończeniu bieżącego
    ACTIVE --> PAUSED : STOP (q.cancel_active_render())
    ACTIVE --> PAUSED : Ostatnie zadanie zakończone (AUTO-PAUSE / DRAIN)
```

### Zmiany w kodzie:

1. **Nowa metoda diagnostyczno-kontrolna `_has_active_or_pending_work()`** w [`src/gui/export_queue.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/export_queue.py):
   Sprawdza pod blokadą `self._lock`, czy w kolejce występuje:
   - aktywne zadanie renderowania (`self._active_render_id is not None`),
   - zadanie w fazie przygotowania / finalizacji (`render_status` in `("preparing", "waiting_ready", "running", "finalizing")`),
   - oczekujące zadanie renderowania (`render_status == "queued"`),
   - aktywny lub oczekujący upload YouTube (`upload_status` in `("waiting", "running")`, jeśli upload jest aktywny).

2. **Nowa metoda atomowego zakończenia serii `_check_series_finished()`**:
   Wykonywana pod blokadą `self._lock`:
   - Jeśli nie ma aktywnej ani oczekującej pracy i kolejka była aktywna (`not self._paused`):
     - Automatycznie przestawia `self._paused = True`,
     - Rejestruje zdarzenie śladu: `log_queue_trace("QUEUE DRAINED", extra="series_completed=True")`,
     - Emituje sygnał `sig_queue_paused` do warstwy GUI.

3. **Integracja punktów sprawdzania zakończenia serii**:
   - `_scheduler_loop()`: sprawdzenie po każdej próbie uruchomienia renderu i uploadu,
   - `notify_render_done()`: natychmiastowe przejście w stan `_paused = True` po sfinalizowaniu ostatniego zadania,
   - `_upload_worker()` w bloku `finally`: przejście w auto-pause po zakończeniu ostatniego uploadu serii,
   - `remove_job()`: natychmiastowe auto-pause, jeśli usunięto ostatnie oczekujące zadanie.

4. **Właściwości `is_paused` i `is_running`**:
   Wprowadzono bezpieczne wątkowo publiczne właściwości ułatwiające inspekcję stanu kolejki.

5. **Spójność kontrolek w `RenderTab`** w [`src/gui/qt/tabs/render_tab.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/tabs/render_tab.py):
   - W `_set_queue_btn_state(running=bool)` powiązano stan `self._queue_paused = not running`,
   - Po odebraniu `sig_queue_paused` przycisk **Start** staje się aktywny (`btn_queue_start.setEnabled(True)`), a przycisk **Pauza** zostaje wyłączony (`btn_queue_pause.setEnabled(False)`).

6. **Korekta stanu oczekiwania na upload**:
   - W `notify_render_done()` zadania z `yt_enabled=True` poprawnie przechodzą w stan `upload_status = "waiting"`, co naprawiło regresję w testach bazowych kolejki.

---

## 3. Zgodność z 10 wymaganymi zachowaniami

| # | Wymagane zachowanie | Implementacja i weryfikacja | Status |
|---|---|---|---|
| **1** | Dodaj do nieuruchomionej kolejki -> tylko dodanie | Zadanie otrzymuje status `queued` ("OCZEKUJE"), callback renderu nie jest wywoływany | **PASS** |
| **2** | Start -> rozpoczęcie kolejki | Kliknięcie Start przestawia `_paused = False`, pobiera pierwsze zadanie i uruchamia worker | **PASS** |
| **3** | Dodaj podczas aktywnej serii -> dołączenie do serii | Nowe zadanie dodane w trakcie renderu dołącza do `_jobs`; po zakończeniu bieżącego startuje kolejne bez klikania Start | **PASS** |
| **4** | Zakończenie ostatniego zadania -> auto-pause/idle | Po zakończeniu ostatniego zadania wywoływane jest `_check_series_finished()`, kolejka ustawia `_paused = True`, emituje `sig_queue_paused` | **PASS** |
| **5** | Dodaj po zakończeniu całej serii -> status "Oczekuje" | Dodanie zadania po drainie budzi scheduler, lecz scheduler widzi `paused == True` i ignoruje zadanie. Brak autostartu | **PASS** |
| **6** | Kolejny Start -> wykonanie nowej serii | Po kliknięciu Start nowa seria rusza, wykonuje zadania i po ich zakończeniu ponownie się auto-pauzuje | **PASS** |
| **7** | Pauza -> aktywny eksport kończy się, kolejne czekają | `q.pause()` ustawia `_paused = True`. Aktywny render kończy się i przechodzi w `done`, następne zadania pozostają w `queued` | **PASS** |
| **8** | STOP -> anulowanie aktywnego eksportu | `cancel_active_render()` oznacza zadanie jako `cancelled`, wymusza `_paused = True`. Pozostałe zadania nie startują | **PASS** |
| **9** | Restart aplikacji -> brak samoczynnego eksportu | Nowa instancja startuje z `_paused = True`. Zadania `queued` pozostają oczekujące | **PASS** |
| **10** | Import i ponowienie zakończonych zadań -> bez autostartu | `import_from_file()` i `requeue_jobs()` resetują statusy do `queued`, budzą scheduler, ale z zachowaniem `_paused == True` | **PASS** |

---

## 4. Wyniki testów automatycznych

Utworzono dedykowany zestaw testów w [`tests/test_export_queue_scheduler_lifecycle.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_export_queue_scheduler_lifecycle.py) pokrywający scenariusze A–L:

```
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_a_add_job_to_unstarted_queue_does_not_start PASSED [  8%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_b_start_queue_executes_series_sequentially PASSED [ 16%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_c_add_job_during_active_series_joins_series PASSED [ 25%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_d_queue_auto_pauses_when_series_completes PASSED [ 33%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_e_add_job_after_drain_remains_queued_without_export PASSED [ 41%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_f_subsequent_start_executes_new_series PASSED [ 50%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_g_pause_allows_active_to_finish_and_holds_remaining PASSED [ 58%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_h_error_on_last_job_drains_and_auto_pauses PASSED [ 66%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_i_stop_and_cancellation_preserves_paused_state PASSED [ 75%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_j_app_restart_does_not_autostart_queued_jobs PASSED [ 83%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_k_concurrency_race_add_job_and_notify_done PASSED [ 91%]
tests\test_export_queue_scheduler_lifecycle.py::test_scenario_l_youtube_upload_drains_only_after_upload_done PASSED [100%]
```

Pełna weryfikacja modułów kolejki:
- `tests/test_export_queue_basic.py`: **24/24 PASSED**
- `tests/test_export_queue_lifecycle.py`: **9/9 PASSED**
- `tests/test_queue_counters_and_snapshot.py`: **3/3 PASSED**
- `tests/test_export_queue_scheduler_lifecycle.py`: **12/12 PASSED**
- **Łącznie: 48 testów zakończonych wynikiem pozytywnym (100% PASS, 0 błędów, 0 ostrzeżeń).**
