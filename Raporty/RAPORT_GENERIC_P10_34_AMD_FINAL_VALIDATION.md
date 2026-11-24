# P10.34 — walidacja napraw R1/R2 na AMD przed scaleniem do main

Data: 2026-11-23, stanowisko GMCTECR7 (AMD Ryzen 7 7730U, AMD Radeon (TM) Graphics, vendor 0x1002 / device 0x15E7, sterownik 31.0.21925.1001), Windows 11 Pro 10.0.26300.

**STATUS KOŃCOWY: PARTIAL.** Poprawki P10.32 (R1) i P10.33 (R2) są na AMD potwierdzone: testy jednostkowe, rzeczywiste GUI i rzeczywisty eksport AMD AMF przeszły, bez 0xC0000005, bez WinError 32 i bez wycieku TEMP ze ścieżek produkcyjnych. **Warunek „wszystkie testy PASS” nie jest jednak spełniony**: w pakiecie pozostaje 13 zastanych błędów testów. Te same 13 błędów występuje w bazie P10.30 (8f7eb1f) i w lokalnym main, więc **nie są to regresje P10.32/P10.33**. Gałęzi nie oznaczono jako gotowej do scalenia. Decyzja należy do użytkownika (patrz „Ocena gotowości do main”).

## 1. Stan wejściowy i ochrona źródeł

- Lokalne repo `C:\_DEV\SportCamHUD-generic`: gałąź `main`, HEAD `04f1c776797e0d27114340f6d0448d6a2f3596a4`, 229 pozycji w `git status --porcelain` (zastane zmiany użytkownika). Nie zmieniono niczego poza ignorowanym `scratch/` i tym raportem. Nie wykonano reset/clean/restore/stash/checkout/merge/commit/push. `def_layout.json` nietknięty (mtime 2026-11-12).
- Przed pracą nie działał żaden proces projektu. Były tylko dwa procesy `python -m http.server 8085` (inny projekt, Android), których nie ruszano.
- `git fetch origin`: `feature/unified-generic-p10-30` 8f7eb1f → **95436f3**.
- **Izolowany checkout źródeł** commita `95436f38844f1641209e753b7b267a426532c960`: `git archive 95436f3 | tar -x` do `scratch\p1034_src` (bez katalogu `runtime`, 5678 plików). Do baseline'u porównawczego tak samo powstał `scratch\p1034_base_8f7eb1f`.
- Runtime nie był kopiowany:
  - `scratch\p1034_src\runtime` to **junction** do `C:\_DEV\SportCamHUD-generic\runtime`. Śledzone pliki `runtime/` w 95436f3 są identyczne z lokalnymi (`git diff 95436f3 -- runtime` pusty).
  - `libmpv-2.dll` (nieśledzony, ignorowany przez `.gitignore`) podpięto jako **hard link** do pliku z lokalnej instalacji, SHA-256 `7079EBFB…E9AE1CA1`. Bez niego GUI z izolowanego katalogu nie przechodzi do zakładki „Projekt”; szczegóły w p. 7.

### Potwierdzone ścieżki importu i DLL (`scratch\p1034_import_check.json`)

| Element | Ścieżka faktycznie załadowana | SHA-256 |
|---|---|---|
| `src.prepared_hud_frames`, `src.prepared_hud_process`, `src.gui.qt.controller`, `render_mixin`, `generic_d3d11`, `generic_d3d11_exporter`, `runtime_paths`, `moving_map` | `C:\_DEV\SportCamHUD-generic\scratch\p1034_src\src\…` | — |
| Kod P10.32/33 obecny | `PreparedHUDFrameProvider.retain/lease` = True; `GENERATION_PREFIX`, `_make_generation_dir`, `_remove_generation_dir` obecne | — |
| `telem_d3d11_generic.dll` (ABI **2**, libav 9.0.1-full_build-www.gyan.dev) | `…\p1034_src\runtime\generic\bin\` → `C:\_DEV\SportCamHUD-generic\runtime\generic\bin\telem_d3d11_generic.dll`, 104960 B | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` (zgodny z P10.26) |
| `avcodec-63.dll` | ten sam katalog | `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` |
| `avformat-63.dll` | ten sam katalog | `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` |
| `avutil-61.dll` | ten sam katalog | `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` |
| `swresample-7.dll` | ten sam katalog | `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` |
| `telem_amd_native.dll` | `runtime\amd\bin\` (niewykorzystywana przez Generic) | `bbca75fb…54ca5f`, zgodna z `runtime_manifest.json` |
| `telem_trackup_rotate.dll` | `runtime\generic\bin\` | `8b2e9790…4403e8a7e` |

`telem_d3d11_generic.dll` nie ma wpisu w `runtime_manifest.json`. To zastany stan, nie zmieniany. W logach eksportów: `ffmpeg.exe` LIVE MUX z `…\p1034_src\runtime\common\ffmpeg\` (junction). Python: `pythoncore-3.14-64` 3.14.7, pytest 9.1.1, PySide6 6.11.1. DLL nie przebudowywano, ABI nie zmieniano, Direct2D nieaktywny (`hud=CPU_PILLOW_RGBA`).

## 2. R1 — zmiana synchronizacji w trakcie eksportu

### Testy jednostkowe
`tests/test_hud_provider_lifetime_r1.py`: **11/11 PASS** (38 s).

Pierwszy przebieg dał 1 FAIL (`test_sync_change_and_parallel_clear_during_active_export`). Był to artefakt mojego harnessu: ustawiłem `PYTHONUTF8=1`, scenariusz potomny działa z `-E` (ignoruje tę zmienną) i wypisuje polski znak w cp1250 (bajt 0xBF). Wątek czytający w teście dostał `UnicodeDecodeError`, więc `out=''`, mimo że kod wyjścia potomka był 0. Po usunięciu `PYTHONUTF8` test przechodzi. Uwaga dla testów: test jest wrażliwy na tryb UTF-8 środowiska.

### Rzeczywiste GUI (harness `scratch\p1034_harness\r1_gui_probe.py`)
Prawdziwe `AppController` + `MainWindow` (okno widoczne). Para kanoniczna `GX020079.MP4` + `GX020079.fit` (BENCHMARKS.md §1, pliki z `F:\_DEV\BikeRideHUD-amd\Video`). Layout: commitowany `def_layout.json` z 95436f3, wczytany tylko do pamięci (ma kompas i mapę). Zapis sidecara obok wideo był zablokowany, a SHA plików obok MP4/FIT przed i po jest identyczne. Generic D3D11, `TELEM_MAX_FRAMES=120` i `max_frames=120`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`.

| Faza | Wynik |
|---|---|
| A: eksport; po **pierwszej klatce podglądu GPU** emitowano `sig_sync_offset_nudge(+1.0)` (przycisk „+1 s”) | Eksport ukończony, 120/120, 0 błędów, brak 0xC0000005. Log: dwukrotnie `cleanup deferred … active consumers {'export#5'}`, czyli stary provider pozostał przypięty przez eksport. `cleaned up …gen_vqnwqtef` pojawiło się dopiero po 120/120 i zwolnieniu lease. Nowy provider gotowy po eksporcie, offset 0.0 → **+1.0 s**. |
| B: kolejny eksport | Używa nowego providera (`same_provider_as_A_old=False`). W MP4, klatka 60: A pokazuje `CZAS 00:02`, B pokazuje `CZAS 00:03` (`scratch\p1034_out\r1\r1_A_vs_B_f60_top.jpg`). Provider dla tej samej klatki: `elapsed_seconds` 28.028 → 29.028. |
| C: **STOP** (`btn_cancel`) po ~20 zakodowanych klatkach | `[RenderCancel]` USER_CANCEL, ffmpeg rc=0, `[PARTIAL KEPT] cancelled attempt kept` (plik roboczy `.tmp.mp4`, 22 klatki), docelowy MP4 nie powstał, brak fałszywego „finished”. |
| D: eksport po STOP | 120/120 OK. |

Pliki A/B/D: HEVC Main 10 3840×2160, arib-std-b67, 120 klatek wideo, 187 ramek AAC, pełny decode `ffmpeg -xerror` exit 0. Proces zakończony kodem 0, okno zamknięte poprawnie, `active_children=[]`, katalogi generacji przy wyjściu: brak.

**Pamięć/uchwyty** (RSS MB / private MB / handles / otwarte providery): loaded 673/1359/2229/1 → po A 782/1639/2317/1 → po B 789/1644/2320/1 → po C 790/1639/2320/1 → ustalone 723/1401/2320/1 → po D 813/1666/2323/1. W 4 cyklach eksportu brak trendu wzrostu uchwytów i liczby providerów; zmiany RSS mieszczą się w szumie alokatora. Krótka seria nie dowodzi braku wolnego wycieku w długich sesjach.

Uwaga: opcja `start_frame` jest dla Generic celowo ignorowana (`render_mixin.py:1649` przekazuje ją tylko dla cpu/nv). Eksporty R1 zaczynały się więc od klatki 0, nie od 840. Nie zmienia to wniosków.

**R1: PASS.**

## 3. R2 — anulowanie wczytywania

### Testy jednostkowe
`tests/test_hud_cancel_r2.py`: **12/12 PASS**. Obejmują macierz czasową z oknem krytycznym 2,0–2,2 s, anulowanie fazowe, reopen, dwa kolejne przygotowania, wyjątek workera, timeout, zamknięcie GUI, aktywny eksport, bezpieczeństwo ścieżek i niepotwierdzone wyjście. `tests/test_temp_dir_lifecycle.py`: **10/10 PASS**.

### Rzeczywista ścieżka GUI, anulowanie fazowe (harness `scratch\p1034_harness\r2_gui_probe.py`)
Harness owija z zewnątrz `prepare_in_process` i `_make_generation_dir` (źródła bez zmian). Po osiągnięciu fazy w katalogu generacji wykonuje w wątku GUI prawdziwą akcję użytkownika `window.clear_project()`; anulowanie przechodzi przez własny callback `cancelled` GUI. Zapisywany jest faktyczny stan katalogu w chwili anulowania, nie tylko czas.

| Faza żądana | Faktyczny stan przy anulowaniu | Zwolnienie katalogu generacji | Proces potomny | Projekt |
|---|---|---|---|---|
| gen_dir_empty | katalog pusty (0 plików) | tak, natychmiast | brak | niegotowy |
| provider_dir | 46 plików (41 npy + pickle, bez stanów) | tak | brak | niegotowy |
| columns_npy | 29 plików (25 npy, częściowe kolumny) | tak | brak | niegotowy |
| native_states | 48 plików (komplet z `nvidia_states.bin`, przed wynikiem) | tak | brak | niegotowy |
| snapshot_pickle | 46 plików | tak | brak | niegotowy |
| after_result (model zbudowany i opublikowany w store, GUI go nie przejęło) | 48 plików | **nie od razu**: katalog zwolniony przy następnym przygotowaniu (`cleaned up …gen_p6bw06r3` przy reopen) lub przy wyjściu | brak | niegotowy |

- **Reopen** po anulowaniach: projekt gotowy w 2,36 s, 1 katalog generacji, provider otwarty.
- **Anulowanie przygotowania w trakcie aktywnego eksportu** (sync +1 s, a w fazie provider_dir kolejne +1 s, które unieważnia przygotowanie): eksport ukończony 120/120 (wideo 120, AAC 187), katalog providera eksportu istniał przez cały czas renderowania i został zwolniony dopiero po eksporcie. Anulowany katalog generacji usunięty, pozostał tylko najnowszy.
- **Zamknięcie GUI w trakcie przygotowania**: `close()` przyjęte w 0,33 s, `cleaned up …gen_7vc1hzr8`, `active_children=[]`, katalogi generacji przy wyjściu: brak.
- WinError 32 w logach: **0**. Sonda ograniczona czasem (`Start-Process` + `WaitForExit` + `taskkill /T`); żaden przebieg nie wymagał zabicia.
- Obserwacja (zastana, nie P10.33): `clear_project()` wywołuje `_clear_caches()` bez `clear_telemetry`, więc nie zwalnia providerów ani `_HUD_DATA_STORE`, również dla gotowego projektu. Model zamkniętego projektu, w tym ten z okna after_result, trzyma do następnego przygotowania lub do wyjścia jeden katalog generacji. Retencja jest ograniczona do jednego modelu i to nie jest osierocony katalog. Okno P10.31 („katalog utworzony, wynik nie zwrócony”) jest naprawione.

**R2: PASS** (z obserwacją retencji cache po zamknięciu projektu).

## 4. Rzeczywisty eksport AMD (kanoniczny harness)

`tools/cut_export_probe.py queue generic … "[]" GX020079.MP4 --fit GX020079.fit --userdata scratch\p1034_userdata --start-frame 0 --max-frames 120` + `TELEM_MAX_FRAMES=120`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`. Bez wycięć. Layout projektu `GX020079.layout.json` z katalogu wideo został tylko odczytany (mtime bez zmian). Pierwsze uruchomienie zakończyło się na `assert "load"` z powodu braku libmpv w izolowanym katalogu (p. 7). Drugie, po podpięciu libmpv: **exit 0**.

- Routing: `requested_backend=generic`, `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `actual_adapter=AMD Radeon (TM) Graphics`, `fallback_reason=none`, `gpu_or_cpu=GPU`. Sonda `hevc_amf` = fail, `amf_native` = OK; CPU fallback nieużyty.
- HEVC **Main 10**, 3840×2160, yuv420p10le, **HLG** (arib-std-b67, bt2020/bt2020nc, range pc jak w źródle), rotacja -180 zachowana, 30000/1001.
- **VBR** 40000/50000 kb/s, VBV 80000 kbit. Średnio 48,1 Mb/s w 4-sekundowym klipie (poniżej szczytu 50). AMF QP avg/min/max 32.4/18/35.
- **Pillow AUTO RECTS**: `selected=RECTS reason=auto_amd_amf_native_pillow_validated`, 16 prostokątów, 53,2% obszaru, 7 próbek / 0 naruszeń.
- **AAC LIVE MUX**: `audio=copy` z oryginalnego MP4, bez pliku pośredniego. 187 ramek AAC LC 48 kHz stereo, audio 3,989 s / wideo 4,004 s.
- **GPU preview**: `generic_d3d11_gpu_tap` 960×540 co 15 klatek, `has_video_frame=1 has_hud=1`.
- ffprobe `-count_frames`: **120/120** klatek wideo; pełny decode `ffmpeg -xerror -map 0 -f null` **exit 0**, 0 linii błędów. Finalizacja `finish: frames=120 packets=120 rc=0`.
- Telemetria: wskaźniki `source=fit`. Mapa: `requested=auto → selected=fit`, 1586 punktów, kafelki z trwałego cache (`downloaded=0`). Satelitarna mapa z trasą i znacznikiem widoczna (`scratch\p1034_out\canon120_f90.jpg`).
- Kompas: layout projektu GX020079 nie zawiera wskaźnika kompasu, więc w eksporcie kanonicznym **nie było czego sprawdzić**. Kompas widoczny w eksportach R1 (layout `def_layout.json`, `heading_compass` w danych providera; `r1_B_f60.jpg`).

| Metryka | Wartość |
|---|---|
| QUEUE START → RENDER DONE | 06:25:29.915 → 06:25:40.305 = **10,39 s** |
| Pierwsza zakodowana klatka po utworzeniu potoku | 2426 ms |
| Pipeline FPS (aktywny) / steady_fps | **26,35** / 26,12 |
| Render FPS (pętla) | 16,31 |
| User effective FPS (cały eksport) | **11,99** |
| Workery HUD | 2 (8C/16T → 4, ograniczone wolnym RAM 3,9 GB → 2) |
| GPU Board Power (ADLX GPUPower) | śr. 30,1 W, maks. 33,0 W, **0,055 Wh** |
| CPU Package Power (Core Temp) | śr. 30,2 W, maks. 35,0 W, **0,081 Wh** |

Wynik zgodny z P10.26 (24,64 / 12,41 FPS) w granicach rozrzutu. Benchmarku 1000 klatek nie wykonywano. **Eksport AMD: PASS.**

## 5. Wyniki pytest (izolowany checkout 95436f3, `QT_QPA_PLATFORM=offscreen`)

| Zestaw | Wynik |
|---|---|
| test_hud_provider_lifetime_r1 | 11 passed |
| test_hud_cancel_r2 | 12 passed |
| test_temp_dir_lifecycle | 10 passed |
| Generic ABI v2 (test_generic_d3d11_abi_compat) | 12 passed |
| AUTO RECTS (harness P10.8 `test_p10_8_auto_rects_policy.py`, przepięty na 95436f3) | 18 passed |
| Pakiet Generic `tests/test_*generic*.py` (13 plików) | 109 passed, 4 skipped (QSV: brak GPU Intel), 0 failed; `test_generic_amd_gui_availability.py` nie zawiera testów |
| Kolejka: streaming_queue_lifecycle 33, export_queue_lifecycle 9, export_queue_scheduler_lifecycle 12 | wszystkie passed |
| Map cache: generic_merge_map_cache 10, persistent_map_cache 11, tilecache_corruption_deadlock 4 | passed |
| Map cache: test_preview_map_cache_miss | 10 passed, **1 FAIL** `[map]` (zastany), 3 skipped (baseline pikseli wymaga checkoutu Git) |
| LIVE MUX: live_av_mux 10, mp4_audio_feed 16 (+8 skip: jawnie bramkowane testy integracyjne na prywatnych nagraniach) | passed |
| LIVE MUX: test_amd_live_mux_audio_finalization | 3 passed, **12 FAIL** (zastane) |
| Wycięcia: nvidia_cut_frame_plan 29, export_ranges 26, cpu_seek_segments 13, cut_feature 16 | passed |
| test_hud_loading_real_gate | 2 passed (z libmpv; bez libmpv 1 FAIL, p. 7) |
| **Łącznie, 27 plików + AUTO RECTS** | **321 passed, 13 failed, 15 skipped** |

Żadnych błędów nie maskowano przez SKIP/XFAIL. Skipy pochodzą z zastanych warunków w testach (sprzęt, prywatne pliki, Git).

**Zastane błędy (13), identyczne w 8f7eb1f (P10.30) i w lokalnym main, więc nie regresje:**
1. `test_amd_live_mux_audio_finalization.py`, 12 testów: test wywołuje `export_amd_native_d3d11()` bez `prepared_hud_provider`, a eksporter AMD Native poprawnie zgłasza `HUDNotReady("AMD wymaga przygotowanego modelu HUD")` (`amd_native_exporter.py:2224`). Test i guard pochodzą z tego samego snapshotu 08af30a; test jest przestarzały względem kontraktu. Dotyczy AMD Native, nie Generic. Minimalna reprodukcja: `python -m pytest tests/test_amd_live_mux_audio_finalization.py::test_single_file_audio_pipe_starts_with_thread_queue`.
2. `test_preview_map_cache_miss.py::test_tiles_appear_at_same_position_after_cache_fill[map]`: po zasileniu cache kafelkami z zoom 15/16 obraz mapy ruchomej się nie zmienia (`np.any(before != after)` = False). Przyczyna nieustalona (NOT PROVEN): albo inny zoom podglądu ruchomego na tym ekranie, albo realny problem odświeżania. Reprodukcja: `python -m pytest "tests/test_preview_map_cache_miss.py::test_tiles_appear_at_same_position_after_cache_fill[map]"`.

## 6. Katalogi TEMP przed i po

`%TEMP%` = `C:\Users\Malcerz\AppData\Local\Temp`. Migawki: `scratch\p1034_temp_*.json`.

| Moment | Katalogi (SportCamHUD_prepared_* / harness / cutprobe / probe_appdata / gpu_hud_probe / hudmem / tmp*) | Razem |
|---|---|---|
| Przed testami | 987 / 44 / 72 / 13 / 24 / 1 / 39 | 1180 |
| Po wszystkich pracach | 1038 / 44 / 72 / 14 / 24 / 1 / 39 | 1232 |

Wszystkie +52 przypisano per plik testowy:
- **51 × `SportCamHUD_prepared_*` = wyciek harnessu**: fixture `prepared` w `tests/test_nvidia_cut_frame_plan.py` wywołuje `prepare_intel_hud_data()` bezpośrednio w systemowym TEMP i nigdy nie robi `provider.cleanup()`. Daje to 17 katalogów na przebieg, a były 3 przebiegi: pakiet 95436f3, przypisanie per plik i baza 8f7eb1f. To nie jest kod produkcyjny.
- **1 × `probe_appdata_*`**: tylko z przebiegu bazy **8f7eb1f**. P10.33 to naprawił; w 95436f3 `hud_load_probe` usuwa swój katalog.
- **Ścieżki produkcyjne 95436f3** (eksport kanoniczny, R1 GUI z 4 eksportami i STOP, R2 GUI, gate, AUTO RECTS): **0 nowych katalogów**.

Nowych katalogów nie usuwano, zgodnie z praktyką P10.28 (diagnostyka); można je usunąć osobnym poleceniem. Jest też retencja `pytest-of-Malcerz` (3 ostatnie basetemp) – standard pytest.

## 7. Obserwacje środowiskowe i ograniczenia

- **libmpv**: `libmpv-2.dll` jest nieśledzony (`*.dll` w `.gitignore`). Bez niego GUI wczytuje HUD i mapę do READY, ale nigdy nie przełącza się na zakładkę „Projekt” (`preview_preparing_at_end=true`). Z tego powodu `test_hud_loading_real_gate` i harness kanoniczny początkowo nie przechodziły. Dla wydania Portable libmpv musi być w pakiecie. Czysty clone bez tej DLL nie uruchomi pełnego GUI. To nie jest regresja P10.32/33.
- Testu `test_hud_provider_lifetime_r1` nie da się uruchomić z `PYTHONUTF8=1` (p. 2).
- Wskaźnik kompasu nie był sprawdzany w eksporcie kanonicznym, bo layout projektu go nie zawiera; sprawdzono go w R1.
- NVIDIA, Intel i backend CPU: **NOT TESTED** (brak sprzętu, poza zakresem zadania). Testy jednostkowe Intel QSV: skip (brak GPU Intel).
- Długotrwała stabilność pamięci: NOT PROVEN (4 cykle eksportu).

## 8. Stan procesów po testach

Każdy przebieg zakończył się terminalnie z kodem 0 (eksport kanoniczny, R1, R2, gate). Żaden nie przekroczył limitu czasu. Po zakończeniu: brak procesów python/ffmpeg/ffprobe/mpv projektu; pozostały tylko dwa zastane `python -m http.server 8085` użytkownika. `multiprocessing.active_children()` przy wyjściu GUI: puste. Brak `0xC0000005`.

## 9. GitHub

- `origin/main` = `04f1c776797e0d27114340f6d0448d6a2f3596a4` (**bez zmian**). `origin/snapshot/intel-qsv-p10-20-stable` = `a7310361`.
- `origin/feature/unified-generic-p10-30` = **`95436f38844f1641209e753b7b267a426532c960`**: 3 commity przed main (8f7eb1f P10.30, 18789ed P10.32, 95436f3 P10.33), 0 za. Merge-base = main, więc scalenie fast-forward jest możliwe.
- Kompletność: pliki potrzebne testom R1/R2 są w commicie (`tests/hud_lifetime_scenarios.py`, `tests/hud_cancel_scenarios.py`, oba pliki testów, `tools/hud_load_probe.py`). Commit nie zawiera DLL/PYD, raportów, NTFY ani prototypu `tg_gpu_hud.*`. `src/ffmpeg/generic_gpu_hud.py` jest śledzony, ale nieaktywny domyślnie (test w abi_compat PASS, eksport `hud=CPU_PILLOW_RGBA`).
- W tym zadaniu: **brak commit, push i merge.**

## 10. Ocena gotowości do main

- R1, R2, eksport AMD i pakiet Generic na 95436f3: **brak regresji względem P10.30**, naprawy potwierdzone na AMD.
- Formalny warunek zadania („wszystkie testy PASS”) **nie jest spełniony** przez 13 zastanych błędów testów (punkt 5). Dlatego gałęzi **nie oznaczono** jako gotowej do przygotowania scalenia. Możliwe ścieżki, do decyzji użytkownika:
  1. Osobne zadanie: aktualizacja przestarzałego `test_amd_live_mux_audio_finalization.py` do kontraktu `prepared_hud_provider` oraz diagnoza `test_preview_map_cache_miss[map]` (realny problem albo założenie testu), plus sprzątanie w fixture `test_nvidia_cut_frame_plan` (wyciek TEMP harnessu). Potem ponowna walidacja.
  2. Albo jawna akceptacja tych 13 błędów jako znanych i zastanych, po czym przygotowanie kontrolowanego scalenia fast-forward.

## 11. Zmienione pliki

- Kod produkcyjny, testy, DLL, layout, oryginalne nagrania: **bez zmian**.
- Nowe (prywatne, nie do Git): ten raport; `Raporty\P10_34_NTFY_CONFIRMATION.txt`; w `scratch\` (ignorowany): `p1034_src\` (checkout 95436f3, junction runtime, hard link libmpv), `p1034_base_8f7eb1f\`, `p1034_harness\` (r1_gui_probe.py, r2_gui_probe.py, test_p10_8_auto_rects_policy.py), `p1034_logs\`, `p1034_out\` (MP4, JSON, JPG), `p1034_userdata*`, skrypty `p1034_*.ps1/.py`, migawki TEMP.
- Uwaga przy ewentualnym sprzątaniu: `scratch\p1034_src\runtime` i `scratch\p1034_base_8f7eb1f\runtime` to **junction** do produkcyjnego `runtime`. Najpierw usuń samo junction (`cmd /c rmdir <ścieżka>`), dopiero potem rekurencyjnie katalog nadrzędny.

## 12. Ryzyko regresji

Niskie dla zakresu R1/R2 na AMD. Pozostałe ryzyka:
- niezweryfikowane backendy NVIDIA, Intel i CPU;
- nieustalona przyczyna FAIL mapy podglądu `[map]`;
- retencja modelu po `clear_project` (zastana, ograniczona do jednego katalogu);
- zależność GUI od nieśledzonego libmpv.

## Podsumowanie

TASK: P10.34 walidacja R1/R2 (P10.32/P10.33) na AMD, commit 95436f3
STATUS: **PARTIAL**: R1 PASS, R2 PASS, eksport AMD PASS, brak regresji; 13 zastanych FAIL testów blokuje oznaczenie „gotowe do main”
NTFY: patrz `Raporty\P10_34_NTFY_CONFIRMATION.txt`
