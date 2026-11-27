# P10.35 — usunięcie 13 zastanych błędów testów i wycieku TEMP w fixture

Data: 2026-11-23, stanowisko GMCTECR7 (AMD Ryzen 7 7730U, AMD Radeon (TM) Graphics), Windows 11 Pro 10.0.26300, Python 3.14.7, pytest 9.1.1.

**STATUS KOŃCOWY: PASS** w zakresie P10.35: 13 błędów rozwiązanych, wyciek TEMP usunięty, zestaw P10.34 bez FAIL/ERROR, commit wypchnięty fast-forward.
**Jedno działanie czeka na decyzję użytkownika**: cache kafelków użytkownika został wcześniej zanieczyszczony przez stary test mapy. Szczegóły w p. 4.

## 1. Stan wejściowy i izolacja

- Lokalne `C:\_DEV\SportCamHUD-generic`: `main` @ `04f1c776797e…` z zastanymi zmianami użytkownika. Nie zmieniono w nim nic poza ignorowanym `scratch\` i tym raportem. Nie wykonano reset/clean/restore/stash/checkout/merge. Lokalna gałąź `feature/unified-generic-p10-30` (8f7eb1f) również bez zmian.
- `origin/feature/unified-generic-p10-30` = `95436f38844f1641209e753b7b267a426532c960` (zgodny z poleceniem).
- Izolowane źródła: `git archive 95436f3 | tar -x --exclude=runtime` → `scratch\p1035_src` (5678 plików).
  - `runtime` jest **junction** do `C:\_DEV\SportCamHUD-generic\runtime`.
  - `libmpv-2.dll` podpięto jako hard link.
  - Do junction nic nie zapisano.
  - DLL, ABI v2, AUTO RECTS, kodeki i Direct2D: bez zmian.
- Commit powstał bez checkoutu: tymczasowy `GIT_INDEX_FILE` (`read-tree 95436f3`, `hash-object`, `commit-tree`). Indeks i working tree `main` nietknięte. Końcówki linii zachowane jak w oryginalnych blobach (CRLF/LF; brak `.gitattributes`, `core.autocrlf=false`).

## 2. AMD Native — 12 błędów `test_amd_live_mux_audio_finalization.py`

**Przyczyna (warstwa 1):** `export_amd_native_d3d11()` od snapshotu 08af30a wymaga przygotowanego modelu HUD. Robi to `amd_native_exporter.py:2224`: `prepared_hud_provider is None` albo inne fps daje `HUDNotReady`. Testy nie przekazywały modelu, a kontrakt produkcyjny jest prawidłowy i **pozostał bez zmian**.

**Przyczyna (warstwa 2, ujawniona po przekazaniu modelu):** 6 testów nadal padało. Eksporter zapisuje każdą próbę do unikalnego pliku roboczego `<nazwa>.direct-<czas>-<id>.part` (`src/ffmpeg/attempt_output.py`). Fake muxery w testach pisały do starego `<out>.part`, więc produkcja słusznie zgłaszała „Direct MP4 output … missing or empty”.

**Przyczyna (warstwa 3, teardown):** przy wywołaniu eksportera w procesie testu `WORKER_CACHE["_telemetry_cache"]` trzymał mmapy kolumn modelu. Skutek: WinError 32 przy sprzątaniu TEMP. Produkcja uruchamia AMD Native w procesie potomnym (`AMD_RENDER_CHILD_PROCESS=1`, `render_mixin.py:2075`), którego zakończenie zwalnia tę pamięć. To nie jest wyciek produkcyjny.

**Zmiany (tylko test):**
- Fixture `prepared_hud` buduje **rzeczywisty** model produkcyjnym `prepare_intel_hud_data()`: 900 klatek, 29,97 fps, pusty layout jak w eksporcie. Nie jest to pusty mock: eksporter przechodzi prawdziwą walidację (fps, `frames >= total_frames`, `columnar_cache()`, wymagane wykresy).
- `_mux_output(cmd)`: fake muxer pisze dokładnie do ścieżki z polecenia ffmpeg.
- Teardown zwalnia referencje `WORKER_CACHE` tak, jak robi to wyjście procesu potomnego, a potem sprząta model bez `force`.
- Nowe testy:
  - `test_amd_refuses_export_without_prepared_hud_model`: brak modelu daje `HUDNotReady`, bez `telem_amd_create`, bez procesu muxera i bez pliku wyjściowego/.part;
  - `test_amd_refuses_prepared_hud_model_of_another_fps`.
- Wszystkie asercje LIVE MUX zostały zachowane. Różnica względem 95436f3 jest wyłącznie addytywna: żadna asercja nie została usunięta. Są tam testy `-thread_queue_size 512`, `-c copy`, brak concat, brak plików pośrednich audio, jeden muxer, multi-file AAC pipe, watchdog (aktywny i stall → kill), STOP storage (drain, brak kill, zachowany partial), propagacja błędów setupu i zakaz fallbacku.

Wynik: **17 passed** (12 naprawionych, 3 wcześniej przechodzące, 2 nowe).

## 3. Wyciek TEMP — `test_nvidia_cut_frame_plan.py`

**Przyczyna:** fixture `prepared` zwracał model z `prepare_intel_hud_data()` bez sprzątania. Każdy widok z `prepare_export_view()` ma własny katalog TEMP i trzyma lease `view_*` na modelu bazowym. Dlatego nawet `clear_hud_data_store()` przy kolejnej budowie tylko odraczał cleanup. Daje to 7 modeli + 10 widoków = 17 katalogów na przebieg.

**Zmiana:** nowy helper `tests/prepared_hud_lifecycle.py` (`prepared_hud_model`), a fixture jest teraz generatorem (`yield`, sprzątanie także po FAIL/wyjątku). Kolejność odpowiada własności w produkcji:
1. widoki zarejestrowane podczas testu (wrapper `prepare_export_view` przez `monkeypatch`);
2. **własny** wpis w `_HUD_DATA_STORE`, usuwany po tożsamości (bez globalnego czyszczenia);
3. model bazowy przez `cleanup()` **bez force**. Aktywny konsument odracza sprzątanie i jest zgłaszany jako błąd, a mmapy nie są mu zamykane.

Model, który był już w store przed wywołaniem (cudzy), nie jest zwalniany. Nic nie usuwa globalnie katalogów TEMP.

| Przebieg | Wynik | `[HUD TEMP] cleaned up` | deferred/error | TEMP `SportCamHUD_prepared_*` przed → po | nowe |
|---|---|---|---|---|---|
| 1 | 29 passed, exit 0 | 17 | 0 | 1038 → 1038 | 0 |
| 2 | 29 passed, exit 0 | 17 | 0 | 1038 → 1038 | 0 |
| 3 | 29 passed, exit 0 | 17 | 0 | 1038 → 1038 | 0 |

Dodatkowe sprawdzenia:
- **Celowy FAIL i wyjątek** w teście z widokami (`scratch\p1035_harness\test_fixture_cleanup_on_failure.py`): 2 failed zgodnie z oczekiwaniem, 5 sprzątnięć, 0 nowych katalogów.
- **Równoległość**: 3 jednoczesne procesy pytest (NVIDIA cut plan + AMD live mux): każdy exit 0, 46 passed, 0 nowych katalogów. pytest-xdist nie jest zainstalowany i nie instalowano go.

## 4. Mapa — `test_preview_map_cache_miss.py::test_tiles_appear_at_same_position_after_cache_fill[map]`

**Diagnoza** (`scratch\p1035_harness\map_diag.py`, instrumentacja `TileCache.get`):
- Faktyczny zoom podglądu: `_map_render_plan(800, 200, 16)` daje `effective_zoom=15` (canvas_scale 0,833, offset -1). Test wstawia z15 i z16, więc zakres i zoom są poprawne.
- Kafelki czytane przez podgląd: z15, x 18074–18078, y 10467–10471, styl `light_all`. Wszystkie 25 są w zbiorze wstawionym przez test, więc klucze i zakres geograficzny są zgodne.
- Unieważnienie działa: `content_revision` 0 → 99 po `put`, a podgląd ponownie składa siatkę (drugie odczyty kafelków).
- Mimo to `get()` zwraca `None`. Przyczyna:
  - `MovingMapRenderer.__init__` tworzy własne `TileCache(cache_dir)` (`moving_map.py:1335`), więc przez spatchowany `__init__` czyta katalog tymczasowy testu;
  - fixture zwracał `get_shared_tile_cache()`, które przy każdym wywołaniu przepina obiekt współdzielony na **skonfigurowany** katalog `load_map_tile_cache_dir()` (`moving_map.py:952–957`, `set_cache_dir`), czyli `~\.telem_map_tiles`;
  - test zapisywał więc kafelki do **trwałego cache użytkownika**, a podgląd czytał pusty cache testu.
- Mapa ruchoma a statyczna: `[static_map]` przechodził, bo czyta przez współdzielony cache, czyli również z cache użytkownika. Był więc zielony, ale niehermetyczny.

**Wniosek:** defekt izolacji fixture, nie aplikacji. W produkcji oba obiekty wskazują ten sam katalog, a odświeżanie przez `content_revision` działa. **Kod produkcyjny mapy nie został zmieniony.** Trwały cache OSM/CARTO/Esri i równoległe wczytywanie: bez zmian.

**Zmiany (tylko test):**
- `cold_cache` dodatkowo przypina `export_paths.load_map_tile_cache_dir` do `tmp_path` i sprawdza przy starcie i na końcu, że współdzielony cache nie opuścił `tmp_path`;
- helper `render()` przyjmuje opcjonalną listę trasy (renderer jest kluczowany `id(gps_track)`).

**Nowy test regresyjny** `test_preview_map_picks_up_new_tiles_in_place[north_up|track_up]` sprawdza:
- renderer czyta dokładnie ten cache, do którego trafiają kafelki;
- po `put` drugi render używa **tego samego obiektu renderera** (bez przebudowy HUD i bez `clear_moving_map_cache`);
- rewizja kafelków się zmienia, a tło pokazuje kafelki (>25% pikseli w kolorze kafelka; przed: 0);
- pozycja, rozmiar, trasa i znacznik bez zmian.

**Dowód, że test wykrywa brak odświeżenia** (`scratch\p1035_harness\test_mutation_map_refresh.py`): z zamrożonym `TileCache.content_revision` test regresyjny pada (oczekiwany AssertionError) dla obu orientacji. Bez mutacji przechodzi.

Wynik pliku: **13 passed, 3 skipped**. Skipy: baseline pikseli `git show HEAD:` wymaga checkoutu Git, a izolowany katalog nim nie jest.

### ⚠ Zanieczyszczenie cache kafelków użytkownika (do decyzji)

- W `C:\Users\Malcerz\.telem_map_tiles\tilecache.sqlite` jest **98 syntetycznych kafelków** (jednolity PNG RGBA 80,150,180; `light_all`, z15: 49 i z16: 49, okolice 54,3305 N 18,5975 E). Zapisano je przez `INSERT OR REPLACE`.
- Ostatni zapis 2026-11-23 08:06 pochodził z mojego skryptu diagnostycznego, który powtórzył kroki starego fixture, zanim ustaliłem przyczynę. Wcześniejsze przebiegi starego testu (np. P10.34, każdy `pytest` tego pliku na `main`) robiły to samo.
- Kopia `tilecache.sqlite.pre-context-c4f6….bak` (3 lis 2026) ma pod tymi kluczami prawdziwe kafelki 256×256 (niejednolite).
- Próba naprawy (backup + przywrócenie 98 wierszy) została **zablokowana przez tryb uprawnień** i **nie została wykonana**. Cache: 1759 wierszy, bez zmian od 08:06.
- Gotowy skrypt: `scratch\p1035_repair_user_tilecache.py`.
  - Domyślnie dry run; wynik: `synthetic rows=98 restorable=98`.
  - `--apply` robi nowy backup (SQLite backup API, unikalna nazwa, `integrity_check`) i w jednej transakcji przywraca tylko wiersze bajtowo równe syntetycznemu kafelkowi.
  - Uruchamiać przy zamkniętym SportCamHUD.
- W całym P10.35 po poprawce fixture żaden przebieg testów nie zmienił cache użytkownika: liczba wierszy i `max(cached_at)` sprawdzane przed i po każdym przebiegu harnessu.
- Uwaga: `main` nadal zawiera stary fixture. Uruchomienie tego pliku na `main` znów zapisze kafelki do cache użytkownika, aż do scalenia 9a3d75e.

## 5. Regresja R1/R2 (9 plików z polecenia)

`scratch\p1035_runpytest.ps1 regr_r1r2` (QT offscreen, bez PYTHONUTF8): **140 passed, 3 skipped, 0 failed, EXIT=0**, 111,5 s.
r1 11, r2 12, temp_dir_lifecycle 10, generic_d3d11_abi_compat 12, streaming_queue_lifecycle 33, live_av_mux 10, nvidia_cut_frame_plan 29, generic_merge_map_cache 10, preview_map_cache_miss 13 (+3 skip).
W logach: 0 × `WinError 32`, 0 × `0xC0000005`/3221225477, 0 × `cleanup error`. TEMP: 0 nowych. Brak podglądu HUD: nie wystąpił (`test_hud_loading_real_gate` w pakiecie: PASS, `has_frame=true`).

## 6. Pełny zestaw P10.34 (27 plików + AUTO RECTS)

Lista plików 1:1 z `scratch\p1034_logs\suite_files.txt`.

| Przebieg | Wynik | EXIT | TEMP nowe | cache użytkownika |
|---|---|---|---|---|
| suite27 (1.) | 319 passed, **1 failed**, 15 skipped | 1 | 0 | bez zmian |
| suite27_run2 | **320 passed, 0 failed, 0 error, 15 skipped** | 0 | 0 | bez zmian |
| AUTO RECTS (`test_p10_8_auto_rects_policy.py` przepięty na p1035_src) | **18 passed** | 0 | 0 | — |

**Łącznie (run2 + AUTO RECTS): 338 passed, 0 failed, 15 skipped.** Względem P10.34 (321 passed / 13 failed / 15 skipped) przybyło 13 naprawionych + 4 nowe testy.

**FAIL w 1. przebiegu, `test_hud_loading_real_gate::test_project_tab_opens_only_after_hud_ready` (zastany, niestabilny):**
- Sonda doszła do `DONE` (zakładka Projekt po 4,2 s, `has_frame=true`), ale `t_hud_inactive=null` przed `PROBE_DEADLINE=25`, więc `TimeoutError` i rc=1.
- Ten sam test padał identycznie w pakietowych przebiegach P10.34 (`p1034_logs\suite.log` i `suite_base.log`, „HUD probe exited”). Raport P10.34 liczył go z osobnego przebiegu.
- Po P10.35: w izolacji 3/3 PASS, w 2. pełnym przebiegu PASS. Plik testu ani kod GUI nie były zmieniane.
- Klasyfikacja: zależność czasowa przy obciążeniu (NOT PROVEN co do dokładnej przyczyny). Do osobnego zadania.

Skipy (udokumentowane):
- 4 × `test_generic_qsv_initialization`: brak GPU Intel;
- 5 + 3 × `test_mp4_audio_feed`: jawnie bramkowane testy na oryginalnych nagraniach GoPro;
- 3 × `test_preview_map_cache_miss`: baseline pikseli wymaga checkoutu Git.

Żadnego błędu nie zamaskowano SKIP/XFAIL.

## 7. Eksport AMD

**Nie wykonywano.** Kod produkcyjny (w tym mapy) nie został zmieniony, więc warunek „jeżeli zmieniono produkcyjny kod mapy” nie zachodzi. Ostatni rzeczywisty eksport AMD Generic 120 klatek z PASS: P10.34 na tym samym kodzie produkcyjnym. AMF, Main10 HLG, VBR, AUTO RECTS, AAC LIVE MUX i mapa: NOT TESTED w P10.35 (bez zmiany kodu).

## 8. Procesy

Każdy przebieg harnessu zakończył się terminalnie z kodem wyjścia zapisanym w logu. Żaden nie przekroczył limitu. Po pracach nie ma procesów python/ffmpeg/ffprobe/mpv projektu. Pozostały tylko dwa zastane `python -m http.server 8085` użytkownika (inny projekt), których nie ruszano.

## 9. TEMP przed i po

`%TEMP%` przed P10.35: 1038 × `SportCamHUD_prepared_*` (stan po P10.34).

Podczas diagnozy, przed poprawką teardownu AMD, moje przebiegi zostawiły 7 katalogów (08:02–08:03). Usunięto **wyłącznie te 7**: lista w `scratch\p1035_removed_debug_dirs.txt`, wybrane różnicą względem migawki `scratch\p1035_temp_before.json`. Historycznych katalogów z wcześniejszych etapów nie ruszano.

Po wszystkich pracach: 1038 (+0). Migawki per przebieg: `scratch\p1035_temp_*.json`.

## 10. Zmienione pliki (commit)

| Plik | Zmiana |
|---|---|
| `tests/prepared_hud_lifecycle.py` | nowy helper cyklu życia modelu HUD w testach |
| `tests/test_amd_live_mux_audio_finalization.py` | rzeczywisty model HUD, ścieżka .part z polecenia, teardown, 2 nowe testy HUDNotReady |
| `tests/test_nvidia_cut_frame_plan.py` | fixture `prepared` z gwarantowanym sprzątaniem |
| `tests/test_preview_map_cache_miss.py` | izolacja katalogu cache, nowy test odświeżania w miejscu |

Statystyka: 4 files changed, 272 insertions(+), 37 deletions(-). Bez kodu produkcyjnego, DLL/PYD, raportów, layoutów i danych prywatnych (grep diffu pod kątem prywatnych ścieżek: 0 trafień).

## 11. GitHub

- Commit **`9a3d75e429317f0da4cfe16805403029888192a0`**, rodzic `95436f3`.
- Push fast-forward: `95436f3..9a3d75e -> feature/unified-generic-p10-30` (bez force).
- Zdalny SHA potwierdzony `git ls-remote`: `9a3d75e429317f0da4cfe16805403029888192a0 refs/heads/feature/unified-generic-p10-30`.
- `origin/main` = `04f1c776797e…` (bez zmian).
- https://github.com/malcerz/SportCamHUD/commit/9a3d75e429317f0da4cfe16805403029888192a0
- https://github.com/malcerz/SportCamHUD/tree/feature/unified-generic-p10-30

## 12. Ocena gotowości do main

- Formalny warunek z P10.34 („wszystkie testy PASS”) jest spełniony: 0 FAIL w pełnym zestawie (run2), bez zmian produkcyjnych, R1/R2 bez regresji. Gałąź jest **gotowa do kontrolowanego scalenia fast-forward** (4 commity nad main).
- Przed lub przy scaleniu zalecane:
  1. decyzja w sprawie naprawy cache kafelków (p. 4);
  2. osobne zadanie dla niestabilnego `test_hud_loading_real_gate` (p. 6);
  3. osobne zadanie dla `tests/test_amd_direct_mp4_mux.py`: **9 FAIL z tej samej przyczyny co p. 2** (brak `prepared_hud_provider`). Plik spoza zestawu P10.34, nie zmieniano go.
- NVIDIA, Intel i CPU: NOT TESTED (brak sprzętu, poza zakresem).

## 13. Ryzyko regresji

Niskie: zmieniono wyłącznie testy.
- Helper `prepared_hud_model` podmienia `prepare_export_view` tylko w obrębie testu (`monkeypatch`).
- `_release_in_process_export_state` czyści dwa klucze `WORKER_CACHE`, co odpowiada wyjściu procesu potomnego w produkcji.

Obserwacje dla przyszłych zadań (bez zmian kodu):
- (a) `MovingMapRenderer` trzyma własne `TileCache`, więc po zmianie katalogu cache w ustawieniach w trakcie sesji istniejący renderer czyta stary katalog do czasu odtworzenia;
- (b) eksport AMD w trybie in-process (tylko testy i diagnostyka) zostawia mmapy w `WORKER_CACHE` do następnej inicjalizacji.

## Podsumowanie

- TASK: P10.35 — 13 zastanych błędów testów + wyciek TEMP fixture, baza 95436f3
- STATUS: **PASS** (z otwartą decyzją: naprawa 98 kafelków w cache użytkownika)
- CHANGED: 4 pliki testowe; kod produkcyjny bez zmian
- TESTED: AMD live mux 17/17; map cache 13 (+3 skip) + mutacja; NVIDIA cut plan 3× 29/29, 0 TEMP; regresja R1/R2 140/0 (+3 skip); pełny zestaw 320/0 (+15 skip) + AUTO RECTS 18/18
- NOT TESTED: eksport AMD (brak zmian produkcyjnych); NVIDIA/Intel/CPU
- PERFORMANCE: n/d
- RISKS: niestabilny gate test (zastany); zanieczyszczony cache kafelków użytkownika; `test_amd_direct_mp4_mux` 9 FAIL (poza zakresem)
- REPORT: ten plik
- NTFY: `Raporty\P10_35_NTFY_CONFIRMATION.txt`
