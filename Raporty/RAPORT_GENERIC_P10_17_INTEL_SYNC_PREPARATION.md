# RAPORT GENERIC P10.17: PRZYGOTOWANIE BEZPIECZNEJ SYNCHRONIZACJI POPRAWEK AMD → INTEL i7

**Data:** 2026-11-21  
**Stanowisko źródłowe:** AMD Ryzen 7 7730U, Radeon Vega, Windows 11 (`C:\_DEV\SportCamHUD-generic`)  
**Stanowisko docelowe / Referencja:** Intel Core i7, Intel UHD Graphics (`C:\_DEV\SportCamHUD`)  
**Autor:** Antigravity (Google DeepMind)  
**Status:** SUKCES (Gotowy do bezpiecznego wdrożenia, w pełni przetestowany w piaskownicy)

---

## 1. CEL I ZAKRES ETAPU P10.17

Głównym celem etapu P10.17 było przygotowanie minimalnego, w pełni bezpiecznego pakietu synchronizacyjnego, przenoszącego zweryfikowane poprawki odzyskane w etapach P10.11–P10.16A z repozytorium AMD do działającej kopii Intel, przy bezwzględnym zachowaniu sprawdzonego eksportu Generic Intel QSV oraz natywnych backendów.

### Główne założenia i reguły bezpieczeństwa:
1. **Nietknięta instalacja Intel:** Oryginalny katalog roboczy `C:\_DEV\SportCamHUD` nie został nadpisany ani zmodyfikowany podczas przygotowań. Wszelkie próby aplikowania i wycofywania zmian przeprowadzono w odizolowanej piaskownicy (`C:\_DEV\SportCamHUD_Intel_Sync_Sandbox`).
2. **Brak operacji destrukcyjnych Git:** W repozytorium `C:\_DEV\SportCamHUD-generic` nie wykonano żadnych poleceń `git reset`, `restore`, `clean`, `checkout`, `stash`, `pull`, `commit` ani `push`.
3. **Selektywny patch źródłowy:** Synchronizacja dotyczy wyłącznie stabilnych plików warstwy Python (`src/`) oraz dedykowanych narzędzi weryfikacyjnych.
4. **Bezwzględna ochrona DLL:** Wszystkie biblioteki DLL w `runtime/` (w tym `telem_intel_native.dll`, `telem_d3d11_generic.dll`, biblioteki FFmpeg) pozostały w 100% nienaruszone (są bajtowo identyczne na obu maszynach).
5. **Wykluczenie eksperymentów:** Całkowicie wykluczono eksperymentalny Direct2D GPU HUD RC2, nieukończone potoki AMF P1/P2 oraz alternatywne DLL z archiwum `native.zip`.

---

## 2. POTWIERDZENIE POPRAWEK P10.16 I P10.16A NA STANOWISKU AMD

Przed przystąpieniem do przygotowania patcha zweryfikowano obecność i poprawność najnowszych poprawek na stanowisku AMD:
- **P10.16A (TileCache deadlock fix):** W pliku `src/moving_map.py` potwierdzono metody `_repair_corrupt_db_locked`, bezpieczne naprawianie bazy SQLite bez ponownego przejmowania `self._lock` w `clear()` i `prune_if_needed()`, a także prawidłową kolejność blokad z klientem Esri (`clear_ram()` po zwolnieniu blokady cache).
- **P10.16 (Test fixes):** Potwierdzono usunięcie fałszywych błędów i aktualizację semantyki testów w `tests/test_generic_stage_timing.py`, `tests/test_generic_p1_profiles_preview_power.py` oraz `tests/test_generic_gpu_hud_d2d11_probe.py`.
- **Wynik testów regresyjnych:**
  - `tests/test_tilecache_corruption_deadlock.py`: 4/4 PASSED
  - `tests/test_generic_stage_timing.py`: 5/5 PASSED
  - `tests/test_generic_p1_profiles_preview_power.py`: 8/8 PASSED
  - `tests/test_generic_gpu_hud_d2d11_probe.py`: 4/4 PASSED
  - Dodatkowe testy rdzenne (`test_generic_merge_map_cache.py`, `test_generic_nvenc_and_cpu_power_fix.py`, `test_generic_eof_sentinel_cancel.py`, `test_streaming_queue_lifecycle.py`, `test_cpu_power_monitor.py`, `test_generic_d3d11_selection.py`): **125/125 PASSED w 10.39s**.
  - **Łącznie: 146 passed, 0 failed.**

---

## 3. ANALIZA PORÓWNAWCZA 18 MODUŁÓW I NOWYCH ZALEŻNOŚCI

Porównanie `C:\_DEV\SportCamHUD-generic\src` z `C:\_DEV\SportCamHUD\src` wykazało dokładnie 18 różniących się modułów produkcyjnych oraz 2 nowe, niezbędne moduły pomocnicze:

| Lp. | Moduł | Status | Linie (+ / -) | Zakres stabilnych poprawek |
|---|---|---|---|---|
| 1 | `src/export_log.py` | Zmodyfikowany | +25 / -0 | Metryki potoku (`pipeline_fps`, `startup_seconds`), odrębne logowanie `cpu_power_monitoring`, `Encoder Routing` (requested, backend, actual, fallback_reason). |
| 2 | `src/ffmpeg/generic_d3d11.py` | Zmodyfikowany | +9 / -1 | `is_software_adapter()` — filtrowanie adaptera WARP (`0x1414, 0x008C`) w `group_physical_adapters()`. |
| 3 | `src/ffmpeg/generic_gpu_hud.py` | Zmodyfikowany | +33 / -0 | `build_output_map_indicator_desc` (geometria referencyjna i zoom wyjściowy) oraz `preload_persistent_map_tiles` (preloading z SQLite). |
| 4 | `src/ffmpeg/generic_stage_timing.py` | **Nowy plik** | +240 / -0 | Profiler etapów potoku `GenericStageTimer`, obsługa krotek 4-elementowych, statystyki faz i generowanie CSV. |
| 5 | `src/ffmpeg/nvidia_child_process.py` | Zmodyfikowany | +2 / -0 | Przekazywanie `source_video_timeline` dla ciętych projektów. |
| 6 | `src/ffmpeg/nvidia_cut_plan.py` | **Nowy plik** | +150 / -0 | Kontrakt osi klatek źródłowych/wynikowych dla materiałów z wycięciami (`NativeExportPlan`, `plan_native_export`). |
| 7 | `src/ffmpeg/render_errors.py` | Zmodyfikowany | +11 / -0 | Mapowanie wyjątku `HUDFrameRangeMismatch` na kod błędu `HUD_FRAME_RANGE_MISMATCH`. |
| 8 | `src/ffmpeg/shared_memory.py` | Zmodyfikowany | +11 / -0 | Obsługa zadań 6-elementowych w workerze SHM i zwracanie 4-elementowej krotki z timingami etapu. |
| 9 | `src/ffmpeg/streaming.py` | Zmodyfikowany | +133 / -26 | Jawny routing CPU, blokada cichego fallbacku (`SILENT_CPU_FALLBACK=NO`), usunięcie sztucznego progu 31 workerów, rejestracja metryk potoku, integracja `GenericStageTimer`. |
| 10 | `src/gui/export_queue.py` | Zmodyfikowany | +22 / -0 | Wydzielone pola `cpu_power_*` w `ExportJob`, reset pomiarów CPU przy ponawianiu zadania, obsługa parametru `cpu_power`. |
| 11 | `src/gui/qt/_mixins/playback_mixin.py` | Zmodyfikowany | +34 / -0 | Metoda `shutdown_playback()` — bezpieczne zatrzymywanie timerów, playera MPV i dołączanie workera kompozycji podglądu z timeoutem. |
| 12 | `src/gui/qt/_mixins/render_mixin.py` | Zmodyfikowany | +126 / -9 | Spójność `final_fps` między popupem a logiem, `_final_cpu_power_snapshot`, przekazywanie `_routing_info`, przekazywanie `source_video_timeline`. |
| 13 | `src/gui/qt/main_window.py` | Zmodyfikowany | +26 / -2 | Bezpieczny `closeEvent` — odroczenie zamknięcia okna do czasu zakończenia wątków renderowania/podglądu, wywołanie `shutdown_playback()`. |
| 14 | `src/gui/qt/tabs/render_tab.py` | Zmodyfikowany | +232 / -44 | Etykieta ostrzeżenia trybu CPU (`lbl_cpu_mode_warning`), obsługa `resolved_encoder="cpu"`, integracja `_cpu_power_monitor`, `pipeline_fps` w podsumowaniu, niesumowane formatowanie mocy. |
| 15 | `src/monitoring/cpu_power_monitor.py` | Zmodyfikowany | +244 / -19 | Bezuprawnieniowy odczyt Core Temp SHM (`GetCoreTempInfo`), `_CoreTempFreshnessTracker`, detekcja zawieszonych danych `StaleCpuPowerError`, odrzucanie niepotwierdzonych próbek. |
| 16 | `src/monitoring/power_stats.py` | Zmodyfikowany | +30 / -7 | `is_cpu_power_snapshot`, `format_power_pair` (rozdzielne linie mocy CPU i GPU, zakaz sumowania). |
| 17 | `src/moving_map.py` | Zmodyfikowany | +39 / -24 | Poprawka P10.16A — `_repair_corrupt_db_locked`, brak deadlocka przy uszkodzonej bazie kafelków, zwolnienie blokady przed czyszczeniem klienta Esri. |
| 18 | `src/prepared_hud_frames.py` | Zmodyfikowany | +13 / -2 | Klasa wyjątku `HUDFrameRangeMismatch`, wywołanie `derive_cut_native_states()` dla wycięć. |
| 19 | `src/prepared_native_hud.py` | Zmodyfikowany | +39 / -3 | Funkcja `derive_cut_native_states()` (szybkie wycinanie stanów HUD z gotowego snapshotu bez ponownego przeliczania klatek), rzucanie `HUDFrameRangeMismatch`. |
| 20 | `src/render_progress.py` | Zmodyfikowany | +1 / -0 | Dodanie pola `cpu_power_snapshot: object | None = None` do `RenderProgressState`. |

---

## 4. OCHRONA KLUCZOWYCH MECHANIZMÓW PRODUKCYJNYCH

W procesie synchronizacji wdrożono ścisłą ochronę krytycznych modułów i interfejsów:

1. **Generic Intel QSV (`src/ffmpeg/generic_d3d11_exporter.py`):**
   - SHA-256 AMD: `633dfd4cf76821b64077142377e0fb5650742fa47004c8831e62ba48da346c7f`
   - SHA-256 Intel: `633dfd4cf76821b64077142377e0fb5650742fa47004c8831e62ba48da346c7f`
   - **Plik jest w 100% bajtowo identyczny na obu stanowiskach i NIE jest modyfikowany przez patch.**
   - Eksport Intel QSV, logika detekcji adaptera Intel oraz parametry kodowania pozostają w nienaruszonym stanie.

2. **AMD / Intel AUTO RECTS (`src/gui/qt/_mixins/project_mixin.py`):**
   - SHA-256 AMD: `0bd29f44e28f0d08634963e71d1944d06f58329026517e902a47efaa238b913b`
   - SHA-256 Intel: `0bd29f44e28f0d08634963e71d1944d06f58329026517e902a47efaa238b913b`
   - Kontrakt prewalidacji prostokątów HUD (`_maybe_prevalidate_generic_hud_rects`) jest w 100% zachowany.

3. **Formaty i kodeki (Main10 HLG, VBR, LIVE MUX AAC):**
   - W `streaming.py` zachowano pełną obsługę 10-bitowego koloru HLG (`bit_depth=10`), regułę stałego VBR dla natywnych backendów oraz strumieniowanie audio bez transkodowania (`LIVE MUX AAC`).

4. **Podgląd GPU i bezpieczeństwo Qt/MPV:**
   - Nowa funkcja `shutdown_playback()` w `playback_mixin.py` oraz obsługa w `main_window.py` eliminują awarie i zawieszenia Qt przy zamykaniu okna podglądu lub aplikacji.

5. **NVIDIA Pascal RC1 & wycięcia:**
   - Poprawne przekazywanie osi klatek źródłowych (`source_video_timeline`) i kontrakt `NativeExportPlan` gwarantują stabilność eksportu dla projektów ciętych na backendzie NVIDIA.

6. **Całkowity brak eksperymentalnego kodu:**
   - W module `generic_gpu_hud.py` przeniesiono wyłącznie funkcje pomocnicze cache kafelków (`build_output_map_indicator_desc`, `preload_persistent_map_tiles`). Nie włączono eksperymentalnego renderera GPU HUD Direct2D ani AMF P1/P2.

---

## 5. PAKIET SYNCHRONIZACYJNY I NARZĘDZIA

Przygotowano kompletny zestaw plików gotowych do przeniesienia na maszynę Intel i7:

1. **Plik patcha:**
   `C:\_DEV\SportCamHUD-generic\Raporty\P10_17_INTEL_SYNC.patch` (117 539 bajtów, 2441 linii, format Git unified diff).
2. **Narzędzie wdrażania:**
   `C:\_DEV\SportCamHUD-generic\tools\apply_intel_sync.py`
3. **Narzędzie wycofywania zmian (rollback):**
   `C:\_DEV\SportCamHUD-generic\tools\rollback_intel_sync.py`
4. **Narzędzie weryfikacji i testów bez GPU:**
   `C:\_DEV\SportCamHUD-generic\tools\verify_intel_sync.py`

---

## 6. WERYFIKACJA W PIASKOWNICY (11/11 PAKIETÓW TESTOWYCH)

W odizolowanej piaskownicy `C:\_DEV\SportCamHUD_Intel_Sync_Sandbox` przeprowadzono pełny cykl testowy:
1. `git apply --check` – **PASSED** (brak konfliktów).
2. Aplikacja patcha – **PASSED** (wszystkie 20 plików zmodyfikowane lub utworzone).
3. Test integralności tekstowej – **20/20 plików TEXT IDENTICAL** w stosunku do AMD.
4. Uruchomienie narzędzia weryfikacyjnego: `python tools/verify_intel_sync.py --target C:\_DEV\SportCamHUD_Intel_Sync_Sandbox`:
   - **Suite 1: Syntax & Module Import Integrity** (21 modułów) -> **PASS**
   - **Suite 2: TileCache SQLite Corruption & Deadlock Prevention (P10.16A)** -> **PASS**
   - **Suite 3: CPU Power Monitor Freshness & User-Mode SHM** -> **PASS**
   - **Suite 4: PowerStats Formatting & Distinct GPU/CPU Channels** -> **PASS**
   - **Suite 5: GenericStageTiming & SHM Tuples** -> **PASS**
   - **Suite 6: Streaming Routing & Block on Silent CPU Fallback** -> **PASS**
   - **Suite 7: ExportQueue CPU Power Separation & Reset** -> **PASS**
   - **Suite 8: Generic D3D11 WARP Adapter Filtering** -> **PASS**
   - **Suite 9: Map Cache Geometry & Indicator Descriptor** -> **PASS**
   - **Suite 10: Cut HUD Frame Range Mismatch & State Slicing** -> **PASS**
   - **Suite 11: Intel QSV & AUTO RECTS Protection Check** -> **PASS**
   - **Wynik łączny: 11/11 SUITES PASSED (100%).**
5. Test procedury wycofywania zmian (`tools/rollback_intel_sync.py`):
   - Przywrócono 18 plików do stanu wyjściowego Intel z pełną weryfikacją SHA-256.
   - Usunięto 2 nowo utworzone pliki.
   - Potwierdzono 100% powrót do stanu bazowego.

---

## 7. INSTRUKCJA WDROŻENIA KROK PO KROKU NA STANOWISKU INTEL i7

Aby wdrożyć synchronizację na stanowisku Intel i7:

### Krok 1: Przygotowanie i zabezpieczenie kopii
Zaleca się wdrożenie w nowym katalogu roboczym (np. `C:\_DEV\SportCamHUD_Intel_Synced`) lub bezpośrednio w istniejącym po wykonaniu kopii bezpieczeństwa:
```powershell
# Opcjonalnie: skopiowanie oryginalnego SportCamHUD do nowego katalogu roboczego
Copy-Item -Recurse C:\_DEV\SportCamHUD C:\_DEV\SportCamHUD_Intel_P10_17
```

### Krok 2: Skopiowanie patcha i narzędzi
Skopiuj na maszynę Intel następujące pliki:
- `Raporty\P10_17_INTEL_SYNC.patch`
- `tools\apply_intel_sync.py`
- `tools\rollback_intel_sync.py`
- `tools\verify_intel_sync.py`

### Krok 3: Test próbny (Dry Run)
Uruchom test bez wprowadzania zmian:
```powershell
python tools/apply_intel_sync.py --target C:\_DEV\SportCamHUD --dry-run
```
Oczekiwany komunikat: `[PASS] Pre-flight check succeeded. Patch will apply cleanly.`

### Krok 4: Wdrożenie z automatyczną kopią zapasową
Uruchom aplikator:
```powershell
python tools/apply_intel_sync.py --target C:\_DEV\SportCamHUD
```
Narzędzie automatycznie:
1. Sprawdzi zgodność plików.
2. Utworzy katalog kopii zapasowej `backup_P10_17_<timestamp>` z manifestem SHA-256.
3. Zaaplikuje patch.
4. Uruchomi pełny zestaw 11 testów weryfikacyjnych.

---

## 8. PROCEDURA ROLLBACKU (WYCOFANIA ZMIAN)

W razie potrzeby natychmiastowego powrotu do stanu poprzedniego:

### Opcja A: Automatyczny rollback z kopii zapasowej (zalecany)
```powershell
python tools/rollback_intel_sync.py --target C:\_DEV\SportCamHUD
```
Narzędzie odczyta `manifest.json`, przywróci 18 plików ze zweryfikowanymi hashami SHA-256 i usunie 2 nowo dodane moduły.

### Opcja B: Odwrócenie patcha przez Git
Jeśli katalog docelowy jest pod kontrolą Git:
```powershell
git -C C:\_DEV\SportCamHUD apply --reverse Raporty/P10_17_INTEL_SYNC.patch
```

---

## 9. PODSUMOWANIE

Zadanie P10.17 zostało zrealizowane w pełnym zakresie:
- Przygotowano minimalny, selektywny patch `P10_17_INTEL_SYNC.patch` obejmujący 18 modułów i 2 nowe pliki pomocnicze.
- Zagwarantowano nienaruszalność Generic Intel QSV (`generic_d3d11_exporter.py` identyczny bajtowo) oraz AUTO RECTS.
- Wykluczono wszelkie eksperymenty (Direct2D GPU HUD, AMF P1/P2, obce DLL).
- Przygotowano i zweryfikowano w piaskownicy narzędzia `apply_intel_sync.py`, `rollback_intel_sync.py` oraz `verify_intel_sync.py` (11/11 testów zaliczonych).
- Oryginalna instalacja `C:\_DEV\SportCamHUD` pozostała w nienaruszonym stanie.
