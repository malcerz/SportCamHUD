# P10.57D3 — naprawa race condition kolejki eksportu

Data: 2026-12-04 · Gałąź: `main` · Katalog: `C:\_DEV\SportCamHUD-generic`
Commit wejściowy: `056ef8bc154236f089c6fb2c65fc6840a979fe5c` · **Commit końcowy: `f8da54796f70d395fbf2e614c1ea3b7172eaeb44`** (push na `origin/main`)
Sprzęt: NVIDIA GeForce RTX 5070 Ti (jedna aktywna karta) · Python **3.14.6** · DLL NVIDIA Modern `c7ca0ec8` (bez przebudowy)

## Status końcowy: **PASS** (z ograniczeniami opisanymi w sekcji 8)

- Testy deterministyczne: **16/16 PASS**; zestaw ukierunkowany: **179 passed, 2 skipped, 5 deselected (zastane porażki z HEAD), exit code = 0**.
- Rzeczywiste kolejki: 7 przebiegów, **0× `Render start rejected (busy)`**, **0 podwójnych startów**, **0 zawieszonych zadań**, każde prawidłowe zadanie wystartowało dokładnie raz na próbę i zakończyło się poprawnym MP4 (60 klatek, audio AAC).
- Dodatkowo znaleziony i naprawiony zastany błąd **Retry po STOP** (walidacja starego, częściowego pliku MP4 zamiast nowego).

---

## 1. Stan wejściowy i zabezpieczenie danych

- `git fetch origin` → `main` równy `origin/main` (`056ef8b`), fast-forward niepotrzebny. Runtime zgodny z manifestem (zweryfikowany w P10.57D2; DLL/PYD nie zmieniane).
- Lokalne zmiany użytkownika (`def_layout.json`, nieśledzone raporty) pozostawione nietknięte; niezależny backup: `K:\SportCamHUD_backup\P10_57D3_20261204_142147\` (`def_layout.json` + `def_layout.diff`), SHA-256 `BA4EEB38…019B` zgodny przed i po pracach.
- Brak `reset --hard`, `git clean`, `stash`. Commit zawiera wyłącznie 5 nazwanych plików.

## 2. Przyczyna (potwierdzona reprodukcją na HEAD)

1. **Brak atomowości przejścia terminalnego** — `ExportQueue.notify_render_done` było wołane dla jednego eksportu z 3 miejsc: wątek `TeleM-RenderWorker` (`_notify_queue`), `RenderTab._end_render()` (sygnał `completed`) i `RenderTab._on_finished()`. Sprawdzenie `already_done` było pod blokadą, ale zapis `render_status` — poza nią; dwa wątki mogły oba wykonać przejście.
2. **Zwolnienie slotu bez sprawdzenia właściciela** — `self._active_render_id = None` bez warunku `== job_id`: spóźnione zakończenie zadania N zerowało slot zadania N+1 → scheduler podejmował N+2 → dwa dispatch’e naraz → drugi odrzucony „busy”.
3. **Dispatch przed zakończeniem GUI** — slot zwalniał się w chwili wywołania z wątku workera, zanim `MainThread` wykonał `_end_render()` (`self._rendering = False`); `sig_queue_dispatch_render` mógł zostać obsłużony wcześniej → `_start_render` widział `_rendering=True`.
4. Dodatkowe ścieżki: spóźniony `notify_render_progress(phase="render")` mógł przywrócić zakończone zadanie do `running`; spóźniony `notify_render_started` po Retry nadpisywał stan; brak rozróżnienia prób po Retry.

**Reprodukcja deterministyczna (skrypt ad hoc, czysty HEAD vs poprawka; worker zatrzymany między bramką a zapisem stanu):**

| Kod | `RENDER DONE` dla zadania 1 | Dispatch’e |
|---|---|---|
| HEAD `056ef8b` | **2** | **[1, 2, 3]** — zadania 2 i 3 podjęte jednocześnie (dokładnie mechanizm z P10.57D2 §3.3) |
| Po poprawce | **1** | [1, 2] |

## 3. Architektura naprawy i właściciel stanu kolejki

**Właścicielem stanu jest `ExportQueue`** (`self._lock`); GUI i worker jedynie zgłaszają zdarzenia ze swoim numerem próby.

- **`ExportJob.render_attempt`** — rośnie przy każdym podjęciu zadania przez scheduler (także po Retry; pole persystowane, addytywne).
- **`_RenderSlot(job_id, attempt)`** — jedyny slot renderu. Zwolnienie (`_maybe_release_slot_locked`) wyłącznie przez próbę-właściciela, gdy: `terminal` ∧ brak trwającej analizy QP ∧ (w trybie `host_release`) **worker zakończył wątek** (`notify_worker_exited`, ostatnia instrukcja `finally` workera) ∧ **GUI potwierdziło bezczynność** (`notify_host_released`, po pełnym `_end_render()`).
- **Kanoniczne przejście terminalne** `notify_render_done(..., attempt=)` — werdykt pod blokadą: `transition` (dokładnie jedno na próbę; stan ustawiany atomowo) / `duplicate` (tylko scalenie statystyk tej samej próby) / `stale` (starsza próba lub zadanie ponownie w kolejce — ignorowane). Bez I/O, GUI i callbacków pod blokadą (persist, sygnały Qt, start QP, `pause`, budzenie schedulera — po zwolnieniu blokady).
- **Analiza QP** — token przebiegu (`_qp_active`); zakończenie zajmowane atomowo, duplikaty/stare tokeny ignorowane; slot trzymany do końca QP (kontrakt kolejki zachowany).
- **Watchdog startu** — w trybie GUI tymczasowy (status błędu widoczny, slot nie jest odbierany GUI; start workera go cofa); w trybie bez hosta — jak dotąd (terminalny).
- **GUI (`render_tab.py`)**: `set_render_callback(..., host_release=True)`; payload dispatchu `(job, attempt)`; nieaktualny dispatch odrzucany (`QUEUE STALE DISPATCH`); `_end_render()` → `_end_render_body()` + `_queue_host_settle()` na samym końcu (ack wstrzymany w trakcie `_end_render`); ack także po każdym terminalnym `sig_queue_job_updated`, gdy zakładka jest bezczynna; `_on_finished` księguje statystyki na id/próbę z wątku workera; **STOP** anuluje właściciela slotu, który jeszcze nie renderuje (oczekiwanie na projekt / dispatch w drodze).
- **Zamykanie aplikacji (`main_window.py`)**: `pause()` na początku `closeEvent` (żaden job nie wystartuje podczas zamykania), `stop()` + `wait_qp_idle(3 s)` po akceptacji.
- **Bez zmian**: ścieżka bez wycięć/wycięcia, silniki renderu/kodowania, jakość, VBR/QP, NUT, PTS/DTS, LIVE MUX, YouTube upload (osobny slot `_active_upload_id`, nietknięty), poprawka nakładki HUD z P10.57D.
- **Brak sleep / sztucznych opóźnień / zwiększonych timeoutów / auto-ponowień „busy”.**

### Dodatkowa poprawka (zastany błąd ujawniony przez Retry po STOP)
`render_mixin.py`: po zmianie nazwy wyjścia przy kolizji (`out.mp4` → `out_001.mp4`) aktualizowane było `options["output"]`, ale nie `options["_resolved_output_path"]`, z którego korzysta końcowa walidacja MP4 i kontrola GPMF. Retry po STOP walidował **częściowy plik anulowanej próby** → `OUTPUT_VALIDATION_FAILED: moov atom not found` (przebieg `R5a_..._FIRST_validationbug`). Poprawka: 1 przypisanie po zmianie nazwy.

## 4. Zmienione pliki

| Plik | Zakres |
|---|---|
| `src/gui/export_queue.py` | `render_attempt`, `_RenderSlot`, kanoniczne przejście, `notify_worker_exited` / `notify_host_released` / `active_attempt` / `slot_awaiting_host` / `is_current_attempt`, token QP, ochrona postępu/startu, watchdog |
| `src/gui/qt/tabs/render_tab.py` | host_release, payload `(job, attempt)`, numer próby we wszystkich ścieżkach błędów, `_queue_host_settle`, `_end_render` wrapper, `_on_finished`, STOP |
| `src/gui/qt/_mixins/render_mixin.py` | numer próby w callbackach workera, `notify_worker_exited` w `finally`, `_resolved_output_path` po kolizji |
| `src/gui/qt/main_window.py` | pause/stop kolejki przy zamykaniu |
| `tests/test_p10_57d3_queue_race.py` | 16 testów deterministycznych (nowy) |

## 5. Testy deterministyczne (`tests/test_p10_57d3_queue_race.py`, bariery i eventy, bez losowych opóźnień)

| Scenariusz | Testy | Wynik |
|---|---|---|
| Równoczesne `notify_render_done` z 2 i 3 wątków (bariera) | `test_concurrent_done_from_several_threads_has_one_transition[2,3]`, `test_many_rounds_of_three_concurrent_callers` (60 rund × 3 wątki) | PASS — 1× `RENDER DONE`, n−1 duplikatów, 1 dispatch/próbę, statystyki wszystkich callbacków zachowane |
| Okno TOCTOU z P10.57D2 (worker zatrzymany po decyzji) | `test_toctou_window_second_caller_sees_terminal_state` | PASS |
| Spóźniony callback po starcie następnego zadania | `test_late_callbacks_never_touch_the_next_job` | PASS — slot zadania 2 nienaruszony |
| Callback poprzedniej próby po Retry | `test_previous_attempt_callbacks_after_retry_are_ignored` | PASS — 3 callbacki próby 1 odrzucone jako stale; próba 2 kończy się normalnie |
| Opóźnione `_end_render()` | `test_dispatch_waits_for_delayed_end_render`, `test_host_ack_before_worker_exit_still_waits_for_worker`, `test_host_ack_is_refused_before_the_terminal_state`, `test_full_threaded_sequence_without_busy` (scheduler + wątek „GUI” + workery, GUI wstrzymane po każdym workerze) | PASS — 0 odrzuceń busy, 1 start/zadanie |
| Podwójne zakończenie analizy QP | `test_double_qp_completion_is_applied_once` | PASS — 1× `QP ANALYSIS DONE`, następny eksport dopiero po QP |
| Anulowanie podczas przejścia | `test_cancel_during_transition_keeps_finished_job_and_holds_next`, `test_stop_between_pick_and_gui_dispatch_never_starts_the_job` | PASS |
| Usuwanie/Retry aktywnego, wyjątek callbacku, watchdog | `test_remove_and_requeue_refused_until_slot_released`, `test_callback_exception_releases_slot_once`, `test_provisional_watchdog_error_is_revived_by_worker_start` | PASS |

**Zestaw ukierunkowany** (kolejka, synchronizacja, QP, przygotowanie HUD; 21 plików testów): `py -3.14 -m pytest` → **179 passed, 2 skipped, 5 deselected, exit code 0** (18 s).
Odznaczone — **porażki zastane, odtworzone identycznie na czystym HEAD `056ef8b`** (kopia `git archive` na K:): `test_intel_av1_quantizer.py` ×2 (oczekują, że `average_qp` nie jest zapisywane — kod tego nigdy nie robił), `test_qp_post_export_and_progress.py::test_checkbox_default_off_row_and_persistence` (układ checkboxa), `test_dynamic_export_backends.py::test_case_g/h` (lista kodeków NVIDIA). Niezwiązane z kolejką; poza zakresem.

## 6. Rzeczywiste kolejki

Harness: `queue_overlay_probe.py` z P10.57D2 (kopia rozszerzona o statystyki/QP/STOP-Retry/błąd i auto-zamykanie okien modalnych: `K:\SportCamHUD_tests\P10_57D3\queue_probe_d3.py`; bazuje na kanonicznym `tools/queue_restart_harness.py` — izolowane APPDATA/LOCALAPPDATA, offscreen Qt, prawdziwe AppController/MainWindow/RenderTab). Para kanoniczna `Video/GX020079.MP4` + `Video/GX020079.fit`, 60 klatek, 4K HLG, podgląd HUD włączony. Każdy przebieg = osobny proces z twardym timeoutem; po każdym: kod wyjścia, ffprobe (`-count_frames`), zliczenie zdarzeń kolejki, kontrola procesów potomnych. **Żaden przebieg nie używał dodatkowego tracingu** (`TELEM_QUEUE_TRACE` nieustawione; tylko standardowe logi produkcyjne).

| Przebieg | Kolejność / scenariusz | Wynik | Exit | busy | PICK | RENDER DONE | duplikaty zignorowane | max dispatch / done na próbę | Procesy pozostawione |
|---|---|---|---|---|---|---|---|---|---|
| R1 | NV AV1 → NV HEVC → Generic → CPU (+ ponowne wczytanie filmu) | 4/4 done | 0 | 0 | 4 | 4 | 8 | 1 / 1 | brak |
| R2 | NV AV1 → NV HEVC → Generic → CPU | 4/4 done | 0 | 0 | 4 | 4 | 8 | 1 / 1 | brak |
| R3 | **odwrócona**: CPU → Generic → NV HEVC → NV AV1 | 4/4 done | 0 | 0 | 4 | 4 | 8 | 1 / 1 | brak |
| R4 | jak R1, **analiza QP** na zad. 1, 3, 4 | 4/4 done, 3× QP start/done | 0 | 0 | 4 | 4 | 8 | 1 / 1 | brak |
| R5a | CPU → NV AV1 → Generic, **STOP w trakcie renderu CPU (6 s) + Retry** | cancelled → próba 2 done; 3/3 done | 0 | 0 | 4 | 4 | 7 | 1 / 1 | brak |
| R5b | NV AV1 → NV HEVC, **STOP podczas wczytywania projektu (0,8 s) + Retry** | cancelled (bez startu workera) → próba 2 done; 2/2 done | 0 | 0 | 3 | 3 | 4 | 1 / 1 | brak |
| R6 | NV AV1 → **zadanie z błędem** (brak pliku źródłowego) → Generic | done, error, done (kolejka kontynuuje zgodnie z polityką) | 0 | 0 | 3 | 3 | 4 | 1 / 1 | brak |

W każdym przebiegu: `QUEUE DISPATCH FAILED = 0`, `_start_render: busy = 0`, `Traceback = 0` (poza oczekiwanym anulowaniem w R5a), brak `*.tmp`/`*.part`, nakładka HUD po każdym zadaniu i po 5 s od końca kolejki: `preview_preparing_active=False`, `preparing_timer_active=False`, `stuck_overlay=False`; po ponownym wczytaniu filmu (R1) — nakładka nie zawisa.

**ffprobe** — każde prawidłowe zadanie: `3840x2160`, `yuv420p10le`, **60 klatek**, audio **AAC** (LIVE MUX). NV AV1 → `av1`; NV HEVC, Generic (`hevc_nvenc`), CPU (`libx265`) → `hevc`.

Przykładowe statystyki (R1; pozostałe w `analysis.json` każdego przebiegu):

| Zadanie | FPS | Rzeczywisty enkoder | GPU Board Power avg [W] / energia [Wh] | CPU Package Power |
|---|---|---|---|---|
| NV AV1 | 249.6 | NVIDIA Native (`nv`) | 42.21 / 0.0251 | brak źródła (pominięte) |
| NV HEVC Main10 | 255.1 | NVIDIA Native (`nv`) | 48.50 / 0.0134 | brak źródła |
| Generic D3D11 | 25.6 | `hevc_nvenc` | 43.35 / 0.0500 | brak źródła |
| CPU | 5.9 | `libx265` | — | brak źródła |

> FPS to średnia potoku zadania z kolejki (60 klatek, krótki test funkcjonalny) — **nie benchmark**; nie porównywać z wynikami wydajnościowymi.

**Pierwsze podejście R5a** (`R5a_stop_render_retry_FIRST_validationbug`): kolejka zakończyła się poprawnie z punktu widzenia stanu (STOP → cancelled → Retry → kolejne zadania), ale Retry CPU skończył się `OUTPUT_VALIDATION_FAILED` (zastany błąd ścieżki — sekcja 3), a modalny `QMessageBox` z `MainWindow._on_error` zablokował pętlę probe w trybie offscreen (diagnoza: zrzut stosów przez `sys.remote_exec` Pythona 3.14). Proces zakończono, błąd naprawiono, probe dostał auto-zamykanie okien modalnych; ponowny R5a — PASS (`modal_boxes=0`).

## 7. Zachowanie statystyk i analizy QP

- Statystyki per zadanie (FPS potoku, efektywny FPS, czasy, kodek, `actual_encoder`, `actual_adapter`, GPU Board Power W/Wh, CPU Package Power W/Wh gdy dostępne) — scalane z **każdego** zaakceptowanego callbacku tej samej próby (jak dotąd: niezerowe wartości nadpisują); callbacki nieaktualnych prób nie mogą ich zmienić. Potwierdzone testem 3-wątkowym (enkoder z workera + moc z `_on_finished`) i rzeczywistymi przebiegami (powyżej). CPU Package Power niedostępne w tej sesji (brak działającego Core Temp) — zgodnie z zasadami pominięte, bez estymacji.
- Analiza QP: w R4 następny `QUEUE PICK JOB` zawsze **po** `QP ANALYSIS DONE` (np. Generic: QP 14:40:14.248→16.294, następny PICK 16.300). Statusy `unavailable` to prawidłowe werdykty analizatora: AV1 nieobsługiwany; HEVC z `cu_qp_delta` (QP per-CU) — analizator nie prezentuje bazowego Slice QP jako QP. Nie jest to skutek zmian; MP4 nienaruszone.

## 8. Ograniczenia / NOT TESTED / ryzyko regresji

- **NOT TESTED**: AMD Native, Intel Native/QSV, NVIDIA Pascal (`telem_nvenc_p400*.dll`) — brak sprzętu; zmiana dotyczy wspólnej warstwy kolejki/GUI (niezależnej od backendu), ale nie jest potwierdzona na tych GPU.
- NOT TESTED: realne zamknięcie okna z aktywną kolejką/QP (zmiana `closeEvent` sprawdzona tylko przez `win.close()` na końcu każdego probe, bez aktywnego zadania); upload YouTube (funkcja wyłączona flagami; ścieżka nietknięta, test scenariusza L przechodzi).
- Zachowanie zastane, nie zmieniane: anulowany eksport pozostawia częściowy `out.mp4`, Retry zapisuje do `out_001.mp4`; błąd zadania z kolejki nadal może wyświetlić modalne okno błędu w GUI.
- Ryzyko regresji: **niskie–średnie**. Kolejne zadanie startuje teraz dopiero po zakończeniu wątku workera i `_end_render()` — jeśli jakaś przyszła ścieżka GUI nie wywoła `_end_render()` ani nie stanie się bezczynna, slot pozostanie zajęty (widoczne jako trwające zadanie, nie jako błędny start). Wszystkie obecne ścieżki terminalne GUI są pokryte (sukces, anulowanie, błąd, odrzucenie, walidacja, wczytywanie projektu, STOP, nieaktualny dispatch).
- Nie wykonywano benchmarków, pełnego pytest, budowy EXE/Portable ZIP ani przebudowy DLL/PYD.

## 9. Artefakty (lokalne, nie w repozytorium)

- `K:\SportCamHUD_tests\P10_57D3\` — logi `R*.log`, `R*/probe_report.json`, `R*/analysis.json`, wyniki MP4, `pytest_final.txt`, `queue_probe_d3.py`, `analyze_run.py`, `run_probe.ps1`, `R5a_stacks.txt`.
- Backup: `K:\SportCamHUD_backup\P10_57D3_20261204_142147\`.
