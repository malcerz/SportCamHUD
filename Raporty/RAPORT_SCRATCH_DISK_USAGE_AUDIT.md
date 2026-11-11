# RAPORT — Audyt katalogu `scratch` (zajętość dysku)

Data: 2026-11-07 · Repozytorium: `C:\_DEV\SportCamHUD-generic` · tylko odczyt

**Ograniczenia audytu:**

- Nic nie zostało usunięte, przeniesione ani skompresowane.
- Bez zmian kodu i Git.
- Bez uruchamiania testów i eksportów; jedynie pomiary `du`/`find`/`sha256sum` i listy procesów.

## 1. Podsumowanie

| | |
|---|---|
| aktualny rozmiar `scratch` | **1519,6 MB** (811 plików) |
| udział jednego katalogu | `gui_random_hud_forensics`: **1471,5 MB (96,8 %)**, 693 pliki |
| można bezpiecznie odzyskać | **≈ 1387,6 MB** (pkt 5.A) |
| wymaga decyzji użytkownika | **≈ 123,5 MB** (pkt 5.B) |
| zachować | **≈ 8,0 MB** (pkt 5.C) |
| status w Git | `scratch/*` w `.gitignore` (linia 32); śledzony tylko `scratch/.gitkeep` |
| pliki w użyciu | **brak**: nie działa żaden proces python / ffmpeg / ffprobe / mpv / aplikacji. Proces 44364, który trzymał dawną DLL, już nie istnieje |

## 2. Rozmiary podkatalogów i grup plików

| pozycja | pliki | MB | ostatnia zmiana |
|---|---|---|---|
| `gui_random_hud_forensics/` | 693 | 1471,53 | 2026-11-07 |
| `nvidia_dll_rollback/` | 5 | 11,28 | 2026-11-06 |
| `amd_queue_zero/` | 1 | 6,91 | 2026-11-07 (dopisywany na bieżąco) |
| `baseline_dll/` | 1 | 3,74 | 2026-11-05 |
| `map_opt/` (`user_backup/`) | 5 | 0,52 | 2026-11-06 |
| `needle_samples/` | 3 | 0,18 | 2026-11-04 |
| `stage8l4c1_logs/` | 1 | 0,04 | 2026-11-07 |
| `stage8l4c_logs/` | 2 | 0,02 | 2026-11-07 |
| `__pycache__/` | 2 | 0,01 | 2026-11-04 |
| `gui_queue_test/` | 2 | 0,01 | 2026-11-05 |
| `amd_map_background_prefetch/` | 2 | 0,00 | 2026-11-01 |
| pliki główne `*.png` (8; w tym `frame_sample.png` 23,51 MB) | 8 | 24,96 | 2026-11-04 i wcześniej |
| pliki główne `*.py` (patch_*, inspect_*, run_*, test_*) | 78 | 0,28 | 2026-11-01…05 |
| pliki główne `*.log`, `*.txt` | 3 | 0,06 | — |
| pliki główne `*.json` | 4 | 0,01 | — |

Struktura `gui_random_hud_forensics` według dni:

| dzień | pliki | MB |
|---|---|---|
| 2026-11-02 | 163 | 348,3 |
| 2026-11-05 | 235 | 305,0 |
| 2026-11-06 | 293 | 817,8 |
| 2026-11-07 | 2 | 0,4 |

## 3. TOP 30 największych plików

| # | MB | data | plik |
|---|---|---|---|
| 1 | 83,77 | 11-02 | `gui_random_hud_forensics/run9_lifecycle.jsonl` |
| 2 | 46,71 | 11-02 | `gui_random_hud_forensics/run163_lifecycle.jsonl` |
| 3 | 44,51 | 11-06 | `gui_random_hud_forensics/run432_lifecycle.jsonl` |
| 4 | 37,52 | 11-05 | `gui_random_hud_forensics/run393_lifecycle.jsonl` |
| 5 | 37,52 | 11-05 | `gui_random_hud_forensics/run169_lifecycle.jsonl` |
| 6 | 37,47 | 11-05 | `gui_random_hud_forensics/run167_lifecycle.jsonl` |
| 7 | 37,46 | 11-05 | `gui_random_hud_forensics/run184_lifecycle.jsonl` |
| 8 | 37,39 | 11-05 | `gui_random_hud_forensics/run164_lifecycle.jsonl` |
| 9 | 35,95 | 11-06 | `gui_random_hud_forensics/run431_lifecycle.jsonl` |
| 10 | 23,51 | 11-04 | `frame_sample.png` |
| 11 | 22,17 | 11-02 | `gui_random_hud_forensics/run162_lifecycle.jsonl` |
| 12 | 19,87 | 11-05 | `gui_random_hud_forensics/run181_lifecycle.jsonl` |
| 13 | 13,51 | 11-02 | `gui_random_hud_forensics/run2_lifecycle.jsonl` |
| 14 | 12,52 | 11-02 | `gui_random_hud_forensics/run18_lifecycle.jsonl` |
| 15 | 7,83 | 11-05 | `gui_random_hud_forensics/run183_lifecycle.jsonl` |
| 16 | 6,91 | 11-07 | `amd_queue_zero/queue_trace.txt` |
| 17 | 6,89 | 11-05 | `gui_random_hud_forensics/run182_lifecycle.jsonl` |
| 18 | 6,27 | 11-02 | `gui_random_hud_forensics/run19_lifecycle.jsonl` |
| 19 | 5,79 | 11-06 | `gui_random_hud_forensics/run413_lifecycle.jsonl` |
| 20 | 5,79 | 11-06 | `gui_random_hud_forensics/run415_lifecycle.jsonl` |
| 21 | 5,79 | 11-06 | `gui_random_hud_forensics/run412_lifecycle.jsonl` |
| 22 | 5,79 | 11-06 | `gui_random_hud_forensics/run414_lifecycle.jsonl` |
| 23 | 5,77 | 11-06 | `gui_random_hud_forensics/run416_lifecycle.jsonl` |
| 24 | 5,20 | 11-05 | `gui_random_hud_forensics/run176_lifecycle.jsonl` |
| 25 | 5,14 | 11-05 | `gui_random_hud_forensics/run175_lifecycle.jsonl` |
| 26 | 4,49 | 11-05 | `gui_random_hud_forensics/run166_lifecycle.jsonl` |
| 27 | 4,18 | 11-02 | `gui_random_hud_forensics/run20_lifecycle.jsonl` |
| 28 | 4,03 | 11-05 | `gui_random_hud_forensics/run180_lifecycle.jsonl` |
| 29 | 3,77 | 11-06 | `nvidia_dll_rollback/telem_nvenc_native_d9d2e7c9.dll` |
| 30 | 3,75 | 11-06 | `nvidia_dll_rollback/telem_nvenc_native_db946fc2.dll` |

## 4. Skąd biorą się dane i jakie są odniesienia

### `gui_random_hud_forensics/` — źródło 97 % zajętości

**Kto pisze.** Produkcyjna DLL NVIDIA (`src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp`, `DumpLifecycleLogs()`, linie 3106–3129, wywołanie w linii 2736) przy **każdym** eksporcie zapisuje:

- per-klatkowy log JSON (indeksy ringu, wskaźniki tekstur, znaczniki QPC, HRESULT D2D/VP/NVENC) do `scratch/gui_random_hud_forensics/runN_lifecycle.jsonl`;
- kopię do `current_lifecycle.jsonl`.

**Charakter zapisu:**

- Ścieżka jest względna wobec katalogu roboczego procesu.
- Brak przełącznika, rotacji i limitu rozmiaru.
- Numer `N` jest wyszukiwany przez `fopen` kolejnych plików od 1, więc koszt rośnie z liczbą plików.
- Wzrost: **1,47 GB w 6 dni** (692 eksporty, do 84 MB na długi eksport).

**Odniesienia.** Jedyny raport, który powołuje się na konkretne pliki: `Raporty/RAPORT_NVIDIA_HUD_D2D_REPRODUCIBILITY_AND_OPTIMIZATION.md`, linie 40 i 142. Analiza serii 1 = **run435–449** i serii 2 = **run450–464** (30 plików, 94,7 MB). Pozostałych 662 plików nie cytuje żaden raport, kod ani test.

**Po usunięciu** nowe eksporty zapełnią najpierw wolne numery (`run1`, `run2`, …). Zachowane `run435–464` nie zostaną nadpisane, bo pętla szuka pierwszego **nieistniejącego** pliku.

### Pozostałe katalogi i pliki

| pozycja | odniesienia | uwagi |
|---|---|---|
| `stage8l4c_logs/`, `stage8l4c1_logs/` | ta sama DLL, `d3d11_nvenc_pipeline.cpp:2285–2290` | nadpisywane (`"w"`) przy każdym eksporcie |
| `amd_queue_zero/queue_trace.txt` | `src/gui/export_queue.py:68` | trace kolejki, **dopisywany** przez produkcyjną kolejkę; 5 raportów AMD cytuje ścieżkę; zakończone zadania |
| `amd_map_background_prefetch/` | `src/gui/map_prefetch.py:199`, `application.py:359–368` (tryby harness) | 2 małe CSV z 11-01 |
| `nvidia_dll_rollback/` | 6 raportów (wdrożenia kompasu/Segment Bar, mapy Q) | punkty powrotu produkcyjnej DLL |
| `map_opt/user_backup/` | raporty mapy D2D, dostępności, izolacji | kopie konfiguracji użytkownika użyte do przywracania (`active_layout`, `app_preferences`, `export_queue`, `def_layout`) |
| `baseline_dll/` | 1 raport | przebudowa `90429ad8`, oznaczona w nazwie jako **NOT bit-identical** (`8821d405`); artefakt diagnostyczny |
| `run_*.py` (np. `run_all_regressions.py` – 9 raportów, `run_10_shutdown_cycles.py` – 7) | raporty | skrypty jednorazowych przebiegów |
| `patch_*.py`, `inspect_*.py`, `fix_*.py` | 0 (poza `patch_render_mixin.py` – 2) | skrypty z wcześniejszych sesji, zmiany są już w kodzie |
| `crop_gauge_*_export.png` | 1 raport każdy | wycinki porównań wizualnych |
| `frame_sample.png` (23,5 MB), `crop1/2`, `crop_intel2`, `crop_preview_needle`, `preview_flat_needle`, `needle_samples/` | 0 | obrazy z 11-04 i wcześniej; pochodzenie niepotwierdzone |
| `gui_nvidia_runtime_snapshot.json` | 2 raporty | migawka konfiguracji runtime |

**Martwe odniesienie** (odnotowane, nie naprawiane): `src/gui/qt/_mixins/render_mixin.py:1642` wskazuje skrypt `scratch/run_codex_frame01_hevc_fast.py`, którego nie ma (tylko ścieżka trybu harness).

Nic w `scratch` nie jest potrzebne do działania aplikacji ani do jej kompilacji:

- `tools/build_nvidia_native.py` buduje do `build/`;
- testy pytest korzystają z `tmp_path`.

Aplikacja tylko **tworzy** w `scratch` logi i trace.

## 5. Klasyfikacja i lista czyszczenia

### A. Bezpieczne do usunięcia — **≈ 1387,6 MB**

Pozostałości zakończonych testów i logi odtwarzane automatycznie, bez odniesień jako dowód.

| pozycja | pliki | MB | uzasadnienie |
|---|---|---|---|
| `gui_random_hud_forensics/run*_lifecycle.jsonl` **poza run435–464** | 662 | 1376,6 | logi diagnostyczne DLL z zakończonych eksportów; brak odniesień w raportach, kodzie i testach |
| `gui_random_hud_forensics/current_lifecycle.jsonl` | 1 | 0,21 | nadpisywany przy następnym eksporcie (kopia ostatniego runa) |
| `nvidia_dll_rollback/telem_nvenc_native_db946fc2_moved_inuse.dll` | 1 | 3,75 | **duplikat bajtowy** `telem_nvenc_native_db946fc2.dll` (SHA256 `db946fc28779…` w obu); proces, który go trzymał, już nie istnieje |
| `amd_queue_zero/queue_trace.txt` | 1 | 6,91 | trace produkcyjnej kolejki; odtwarzany od zera przy kolejnym zadaniu; zadania AMD, które go cytowały, są zakończone |
| `stage8l4c_logs/*`, `stage8l4c1_logs/*` | 3 | 0,06 | nadpisywane przy każdym eksporcie |
| `__pycache__/` | 2 | 0,01 | bajtkod, odtwarzalny |
| `gui_queue_test/*.log`, `export_60f_solar_speed.log`, `test_cancel_out.log`, `vpl_disp_log.txt` | 5 | 0,07 | logi zakończonych przebiegów, bez odniesień |
| **razem** | **675** | **≈ 1387,6** | |

### B. Wymaga decyzji użytkownika — **≈ 123,5 MB**

| pozycja | pliki | MB | rekomendacja |
|---|---|---|---|
| `gui_random_hud_forensics/run435–464_lifecycle.jsonl` | 30 | 94,7 | surowe dane dowodowe raportu o niestabilności D2D (seria 1 i 2); zachować, dopóki raport jest aktualny, albo zarchiwizować poza repozytorium |
| `frame_sample.png` | 1 | 23,51 | bez odniesień, pochodzenie niepotwierdzone (11-04, inna sesja); prawdopodobnie zbędny |
| `baseline_dll/…NOT_bit_identical_8821d405.dll` | 1 | 3,74 | artefakt diagnostyczny z 11-05 cytowany w 1 raporcie; nie jest punktem powrotu |
| pozostałe `*.png` + `needle_samples/` | 10 | 1,63 | wycinki porównań wizualnych (2 cytowane w raportach) |
| skrypty `*.py` (patch_*, inspect_*, fix_*, run_*, test_*) | 78 | 0,28 | znikomy rozmiar; część cytowana w raportach (`run_all_regressions.py`, `run_10_shutdown_cycles.py`); rekomendacja: zachować |

### C. Zachować — **≈ 8,0 MB**

| pozycja | MB | powód |
|---|---|---|
| `nvidia_dll_rollback/telem_nvenc_native_d9d2e7c9.dll` + `runtime_manifest_d9d2e7c9.json` | 3,78 | punkt powrotu sprzed wdrożenia mapy Q (raport wdrożenia Q) |
| `nvidia_dll_rollback/telem_nvenc_native_db946fc2.dll` + `runtime_manifest_db946fc2.json` | 3,76 | punkt powrotu sprzed wdrożenia kompasu/Segment Bar |
| `map_opt/user_backup/` | 0,52 | jedyne kopie stanu konfiguracji użytkownika używane do przywracania (w tym nadpisana wersja do analizy incydentu) |
| `amd_map_background_prefetch/`, `gui_nvidia_runtime_snapshot.json`, `incremental_hud_benchmarks.json`, pozostałe `*.json`, `.gitkeep` | 0,02 | cytowane w raportach lub wymagane przez Git |

## 6. Ryzyko ponownego zapełnienia (do osobnego zadania)

- Po wyczyszczeniu A katalog `gui_random_hud_forensics` znów urośnie o ~200–800 MB dziennie przy intensywnych testach eksportu.
- Trwałe rozwiązanie wymaga zmiany produkcyjnej DLL: logowanie opt-in (zmienna środowiskowa), rotacja lub limit, ścieżka w LOCALAPPDATA zamiast katalogu roboczego.
- Zmiana kodu była poza zakresem tego audytu.

## 7. Wynik

- **Audyt: PASS.**
- Pełna inwentaryzacja, odniesienia i klasyfikacja wykonane.
- Żaden plik nie został usunięty.
- **Bezpiecznie do odzyskania: ≈ 1387,6 MB.** Dodatkowe ≈ 123,5 MB po decyzji użytkownika.
