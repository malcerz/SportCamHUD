# P10.9 — kontrola główna Generic po integracji Intel AUTO RECTS

**Wynik: BLOCKED** (analiza statyczna wykonana; testy, git i kolejka AMD NIE zostały uruchomione).

## 1. Zakres i ograniczenia tej sesji

Sesja miała tylko odczyt/kopiowanie plików z `C:\_DEV\SportCamHUD-generic` (brak powłoki na komputerze).
Nie uruchomiono: `git status`, `pytest`, harnessu `tools/cut_export_probe.py`, eksportu 120 klatek, ntfy.
Zapis do repozytorium (poprawione testy, ten raport) został odrzucony przez system uprawnień — pliki są dołączone osobno.
W repozytorium **nic nie zmieniono**. Nie wykonano żadnej operacji git.

- Stan git/HEAD/status: nie zweryfikowano w tej sesji; przyjęto za P10.8 (`main` @ `04f1c77`, 39 plików `M`).
- Intel AUTO RECTS: patch obecny w `generic_d3d11_exporter.py` wg P10.8 (nie sprawdzano ponownie wykonaniem testów).
- Test kolejki AMD: **BLOCKED** (brak możliwości uruchomienia kanonicznego harnessu; nie pozorowano).

## 2. Przyczyny błędów (analiza statyczna, nieweryfikowana uruchomieniem)

| Test | Ocena | Przyczyna |
|---|---|---|
| `test_generic_stage_timing::test_streaming_eof_sentinel_uses_blocking_put_helper` | **test nieaktualny** | Szuka literału `if not _put_frame(None):`. Streaming używa teraz `pipe_producer.finish()` (blokujące `put(None)` z watchdogiem). Zachowanie pokrywa nowszy `test_generic_eof_sentinel_cancel.py`. Poprawka testu w załączniku. |
| `test_generic_stage_timing::test_generic_worker_selection_does_not_leak_31_worker_floor` | **prawdopodobny defekt aplikacji** | `streaming.py:2588` woła `generic_hud_workers_for_this_machine(overlay_w, overlay_h, base=workers)`; test wymaga braku `base=workers`. Dla Generic `workers` bywa `max(1, cpu_n-1)` (np. 15 na 16T), a `choose_generic_hud_workers` nigdy nie schodzi poniżej `base` → ~15 workerów × ~0,9 GB. Nie zmieniono (kod produkcyjny, `streaming.py` ma zmiany użytkownika). |
| `test_generic_stage_timing::test_render_frame_shm_job_tuple_shape_off_vs_on` | **prawdopodobnie brakująca funkcja** | `shared_memory.render_frame_shm_job` nie obsługuje 6-elementowego zadania z flagą stage-timing (zwraca zawsze krotkę 2/3-elementową); `GenericStageTimer` istnieje, ale nie jest podłączony w `streaming.py`/`generic_d3d11_exporter.py`. Opcjonalna diagnostyka (domyślnie wyłączona), nie wpływa na eksport. |
| `test_generic_p1_profiles_preview_power::test_generic_profile_slider_visibility_and_choices` | **test zależny od sprzętu** | `setCurrentText("intel")` — na AMD backend „intel” nie jest na liście (`get_available_backends`), więc combo zostaje na „generic”, widget nie jest ukryty. Poprawka testu w załączniku (wybór dowolnego istniejącego backendu innego niż generic). |
| `test_generic_gpu_hud_d2d11_probe::test_validate_vendor_script_preflight_status_codes` | **niepewne** | Test wymaga `exit 2` dla AMD i Intel. `exit 2` skrypt zwraca tylko gdy 0 fizycznych adapterów lub >1 różnych GPU danego vendora; na maszynie z jedną iGPU AMD wynik dla AMD to 0 (CheckOnly) lub 3 → test zakłada konkretny sprzęt. Nie zmieniano bez uruchomienia (możliwa też inna przyczyna, np. Python w PATH dla PowerShell). |
| błąd importu `build_output_map_indicator_desc` (`test_generic_merge_map_cache.py`) | **brakujący symbol** | `generic_gpu_hud.py` importuje tylko `build_map_indicator_desc`; brak `build_output_map_indicator_desc` (oraz do sprawdzenia `preload_persistent_map_tiles`). Test (18.11) jest nowszy niż `generic_gpu_hud.py` (15.11). Prawdziwy brak w src — nie tworzono atrapy. |
| błąd importu `format_power_pair` (`test_generic_nvenc_and_cpu_power_fix.py`) | **brakująca funkcja** | `power_stats.py` ma tylko `format_power`; test wymaga `format_power_pair(gpu, cpu, compact, separator)` (osobne linie GPU/CPU, bez sumowania). Test (14.11) nowszy niż `power_stats.py` (13.11). Nie tworzono atrapy. |

**Wniosek ogólny (hipoteza do sprawdzenia przez użytkownika):** w kilku przypadkach testy są nowsze niż odpowiadające im pliki `src`, co sugeruje, że część `src` pochodzi ze starszego stanu (nadpisanie kopią Intel / przywracanie repo 20:35–21:46) i mogły zginąć niezatwierdzone prace z 14–18.11. Szybkie sprawdzenie:
`git grep -n "format_power_pair\|build_output_map_indicator_desc\|_generic_stage_timer" HEAD -- src` oraz `git diff HEAD --stat -- src/ffmpeg/streaming.py src/ffmpeg/shared_memory.py src/monitoring/power_stats.py src/ffmpeg/generic_gpu_hud.py`.

## 3. Zmiany (przygotowane, NIEZASTOSOWANE w repo)

- `tests/test_generic_stage_timing.py` — asercja sentinela: `pipe_producer.finish()` obecne, `put_nowait(None)` nieobecne.
- `tests/test_generic_p1_profiles_preview_power.py` — wybór istniejącego backendu innego niż generic zamiast stałego „intel”.
Obie zmiany sprawdzone tylko składniowo (`py_compile`); nie uruchomione pod pytest. Zachowują wymaganie testu; nie usunięto ani nie oznaczono skip/xfail żadnego testu. Kod produkcyjny: bez zmian.

## 4. Wyniki pytest

Nie uruchomiono. Stan odniesienia z P10.8: 111 passed, 5 failed, 21 skipped, 2 errors (identycznie bez patcha Intel). Brak danych, czy Intel/AMD AUTO RECTS nadal przechodzą (poprzednio 18/18 w izolowanym zestawie P10.8).

## 5. Gotowość do pakietu portable

**Nie potwierdzona.** Do rozstrzygnięcia przed pakietem: (a) workery Generic (`base=workers`), (b) brakujące `format_power_pair` / `build_output_map_indicator_desc` / podłączenie stage-timing, (c) wyjaśnienie, czy `src` nie zostało cofnięte względem testów. Test kolejki AMD i końcowy pytest nadal do wykonania lokalnie.

## 6. ntfy

Nie wysłano (brak dostępu do sieci/powłoki w tej sesji). Potwierdzenia ntfy w Raportach brak.
