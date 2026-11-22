# RAPORT P10.25: ujednolicenie źródeł Generic (Intel P10.20 STABLE + main + AMD)

**Data:** 2026-11-22
**Stanowisko wykonania:** `SURFACEMAL` (i7-1265U, Intel Iris Xe). **To nie jest komputer AMD.**
**Repozytorium AMD:** odczytane wyłącznie przez udział `Z:` = `\\192.168.1.3\_dev` (`GMCTecR7`, Ryzen 7 7730U; zgodnie z raportem P10.8). Na `Z:` niczego nie zapisano.

| Obszar | Wynik |
|---|---|
| Audyt i porównanie trzech stanów | **PASS** |
| Warstwa Python (`src/**/*.py`): Intel P10.20 vs katalog AMD | **PASS: już identyczna, 0 różnic treści** |
| Integracja w katalogu AMD | **BLOCKED / nie rozpoczęta** (sekcja 2) |
| Testy kanoniczne i test AMD 120 klatek | **BLOCKED / NOT TESTED** (sekcja 7) |
| **Całość P10.25** | **BLOCKED** (audyt kompletny; integracja Pythona nie wymaga żadnej zmiany) |

## 1. Stan wejściowy

| | Wartość |
|---|---|
| A: `snapshot/intel-qsv-p10-20-stable` (GitHub) | `a7310361aca2fb96cf484c0836fb39056cd58b0f`, 2026-11-21 22:44 |
| B: `main` (GitHub) | `04f1c776797e0d27114340f6d0448d6a2f3596a4`, 2026-11-14 20:25 |
| C: katalog AMD, HEAD | `refs/heads/main` = `04f1c776…` (= origin/main) |
| Wspólny przodek A i B | `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802` |
| Gałąź Intel w klonie AMD | nie jest pobrana (brak refa; ostatni fetch 14.11) |
| `C:\_DEV\SportCamHUD-generic` na SURFACEMAL | nie jest repozytorium git; zawiera tylko `Raporty` |

`git status` na `Z:` **nie został uruchomiony** (może odświeżać indeks; inny właściciel katalogu). Zastąpiło go porównanie hashy blobów każdego pliku śledzonego w A lub B (5693 ścieżek: 5683 obecne w C, 10 brak) oraz listowanie nieśledzonych w `src, tests, tools, native, include, scripts` (64). Różnice końców linii usunięto przed porównaniem treści.

Raporty: przeczytane P10.8, P10.9, P10.11, P10.13–P10.17 (wycinki: pierwsze wiersze/kolumny), P10.23; werdykty P10.10, P10.12, P10.18–P10.22 tylko przeszukane pod kątem statusów. **Raportu P10.24 nie znaleziono** ani lokalnie w `C:\_DEV` (md/txt/json), ani wśród nazw w `Z:\SportCamHUD-generic\Raporty`.

## 2. Czy ktoś modyfikuje repozytorium

| Dowód | Wynik |
|---|---|
| Najnowszy plik w `src` / `tests` (pełny `scandir`, 0 błędów) | 21.11 12:46 |
| Najnowszy w `tools` | 21.11 14:39 |
| Najnowszy w `Raporty` | 21.11 16:07 (P10.8) |
| `.git/index.lock` | brak |
| Procesy na komputerze AMD | **nie do sprawdzenia z SURFACEMAL** |
| P10.24 | brak śladu; status **nieustalony** |

Pliki nie wskazują na trwającą pracę, ale nie widać procesów AMD ani stanu P10.24. Warunku z pkt 1/5 zadania nie da się potwierdzić, więc wykonano **wyłącznie audyt**.

## 3. Różnice A / B / C

### 3.1 Produkcyjny Python
Wszystkie pliki `src/**/*.py` z A mają w C **tę samą treść** (25 plików różni się od `main`). W żadnym z nich nie ma funkcji, klasy ani stałej modułowej obecnej w `main`, a nieobecnej w C (kontrola po nazwach, nie po zachowaniu). `main` jest funkcjonalnie starszy.

| Moduł | C vs `main` (+/-) |
|---|---|
| `ffmpeg/generic_d3d11_exporter.py` | +1120/-73 |
| `ffmpeg/streaming.py` | +343/-70 |
| `ffmpeg/generic_d3d11.py` | +119/-1 |
| `ffmpeg/generic_gpu_hud.py`, `generic_stage_timing.py`, `nvidia_cut_plan.py` | brak w `main` |
| `ffmpeg/nvidia_native_exporter.py` / `nvidia_child_process.py` / `render_errors.py` / `shared_memory.py` | +6 / +2 / +11 / +11 |
| `indicators/chart.py` / `compositor.py` | +260/-90 / +3 |
| `monitoring/cpu_power_monitor.py` / `power_stats.py` | +244/-19 / +30/-7 |
| `gui/qt/tabs/render_tab.py` / `_mixins/render_mixin.py` | +232/-44 / +126/-9 |
| `project_mixin.py` / `playback_mixin.py` / `main_window.py` / `export_queue.py` | +50 / +34 / +26/-2 / +22 |
| `export_log.py` / `render_progress.py` | +25 / +1 |
| `moving_map.py` / `prepared_native_hud.py` / `prepared_hud_frames.py` | +39/-24 / +39/-3 / +13/-2 |

### 3.2 Natywne źródła
| Plik | A vs C | B vs C | Wniosek |
|---|---|---|---|
| `telem_d3d11_generic.h` | `TG_ABI_VERSION` 1 → **2**, +25/-3 | +15/-2 | A ma nagłówek z `e8d1fe5` (bez `TgSourceSegment`, `segment_count`) |
| `telem_d3d11_generic.cpp` | +496/-30 | +383/-26 | C najpełniejsze |
| NVIDIA `gauge/map/segment_bar_indicator.{cpp,h}` | +110/-9 łącznie | to samo (A==B) | lokalne zmiany AMD 16–18.11 |
| `tg_gpu_hud.{cpp,h}` | tylko w C | tylko w C | nieśledzone, prototyp Direct2D |

### 3.3 Testy i narzędzia
13 plików `tests`/`tools` nieobecnych w A jest w C identycznych z `main`. W A brakuje też 4 plików, które w C są dalej zmienione (`tests/test_cpu_power_monitor.py`, `tests/test_hud_loading_real_gate.py`, `tools/cut_export_probe.py`, `tools/run_cpu_benchmark_matrix.py`). Testy różne między A i `main` mają w C treść `main` (wyjątek: `test_nvidia_displaymatrix_fast.py`, dodatkowo +2). Zmienione lokalnie w C: m.in. `test_generic_d3d11_selection.py` (+129/-16), `test_generic_p1_profiles_preview_power.py`, `test_export_hud_report_backends.py`, `test_etap8m7_chart_frame_clipping.py`, `build_generic_d3d11*.py`.

### 3.4 Pozostałe
- `def_layout.json`, `START_HERE.txt`, `Start_SportCamHUD*.cmd`, `THIRD_PARTY_NOTICES.txt`, `build_meta.json`: C == A, różne od `main`/brak w `main`. Pochodzą z paczki przenośnej Intel.
- `AGENTS.md`: C (stan 15.11) różni się od A i B. `agent.md`: brak w C.
- `docs/intel_p10_20_stable/*` (9 plików): tylko w A.

## 4. Co przeniesiono z Intel
**Nic nie przeniesiono i w warstwie Python nie ma czego przenosić**: AUTO RECTS AMD/Intel, routing, workery, GUI/kolejka, monitoring, map cache, wycięcia, poprawka SQLite i obsługa błędów mają w C treść z P10.20. Brakuje tylko dokumentacji `docs/intel_p10_20_stable/`.

## 5. Co zachowano z AMD/NVIDIA
Wszystko (0 zapisów): 64 pliki nieśledzone, testy, natywne źródła, Generic DLL oraz NVIDIA Pascal (`telem_nvenc_p400*.dll`, zmiany `nvidia_native_exporter.py`).

Generic DLL `telem_d3d11_generic.dll` (104 960 B, SHA-256 `12bfc1be5adf322a…`), AMD i Intel Native DLL mają na AMD i w Intel STABLE te same hashe. Nic nie kopiowano.

## 6. Konflikty i nierozwiązane problemy

| # | Problem | Status |
|---|---|---|
| 1 | ABI: źródła natywne A = ABI 1, C/`main` = ABI 2; Python akceptuje 1 lub 2, ale segmenty wycięć są w ABI 2. Nie brać C++ z gałęzi Intel; baza = C | rozstrzygnięte kierunkowo, nic nie zmieniono |
| 2 | Źródło C++ w C zawiera prototyp Direct2D GPU HUD (`TELEM_GENERIC_GPU_HUD=1`, `tg_hud_*`, 18.11). Wdrożona DLL (13.11) **nie eksportuje** `tg_hud_*` i jest starsza od źródeł. Włączyć do wspólnej linii, czy wydzielić? | **BLOCKED: decyzja użytkownika** |
| 3 | DLL nie odpowiada bieżącym źródłom C++; odtwarzalność niepotwierdzona. Nie przebudowywać bez testu | **NOT PROVEN** |
| 4 | `def_layout.json` i pliki paczki Intel (`START_HERE`, `.cmd`, `build_meta.json` = `e8d1fe5 dirty_p9_5`) w repo AMD: zachować, czy odtworzyć z `main`? | **BLOCKED: decyzja użytkownika** |
| 5 | Zgodność NVIDIA DLL z lokalnie zmienionymi źródłami wskaźników | NOT PROVEN |
| 6 | Stan P10.24 i procesy na AMD | **BLOCKED** |
| 7 | P10.12 (BLOCKED, brak RC2.zip) i P10.18 (BLOCKED na AMD; wykonany jako P10.19 na Intel) | historyczne |

W `src` (`*.py, *.cpp, *.h`) nie znaleziono ciągów `amf_p1/amf_p2`, `TgAmfP1/P2`, `AMF P1/P2`, `RC2`.

## 7. Testy

| Test | Wynik |
|---|---|
| Generic, AUTO RECTS, routing AMD/Intel/NVIDIA, GUI/kolejka, map cache, wycięcia, LIVE MUX, kończenie procesów | **NOT TESTED** (kanoniczne środowisko jest na AMD) |
| Eksport AMD 120 klatek | **NOT TESTED** (brak sprzętu; brak zmian kodu produkcyjnego, więc warunek z pkt 6 nie zachodzi) |
| Pomocniczo: parsowanie AST bez uruchamiania kodu, Python 3.15 | `src` 229/229, `tests` 453/453, `tools` 126/126 (2 `SyntaxWarning`) |

Ostatnie wyniki zgłoszone na AMD (nie powtórzone tutaj): pakiet Generic 134 passed / 21 skipped / 0 failed i polityka AUTO RECTS 18/18 (P10.8, aktualizacja 21.11 ~16:10). `src` i `tests` nie zmieniły się od 21.11 12:46, więc dotyczą obecnych źródeł. P10.8 oznacza eksport AMD na tych źródłach jako NOT RE-TESTED; najbliższy zgłoszony to P10.15 (11:55), przed zmianą `moving_map.py` (P10.16A).

## 8. Dokładny zakres zmian
- Kod, DLL, konfiguracja, git na AMD: **0 zmian**. Bez commit, push, merge, reset, clean, restore, checkout, stash.
- Nowe pliki na SURFACEMAL: ten raport i `P10_25_NTFY_CONFIRMATION.txt`.
- Tymczasowa historia bare (bez worktree) i skrypty porównawcze były w scratchpadzie sesji; usuwane po zapisie raportu.

## 9. Następny krok (na komputerze AMD)
1. Potwierdzić zakończenie P10.24 i brak procesów.
2. Uznać katalog C za bazę wspólnej linii; dodać z A tylko `docs/intel_p10_20_stable/` (jeśli potrzebne).
3. Rozstrzygnąć punkty 2 i 4 z sekcji 6.
4. Uruchomić kanoniczny harness i jeden eksport 120 klatek.

## Wynik: **BLOCKED** (audyt PASS, integracja nie rozpoczęta, testy NOT TESTED)
