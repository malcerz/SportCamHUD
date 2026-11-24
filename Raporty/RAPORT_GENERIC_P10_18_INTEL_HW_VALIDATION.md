# RAPORT GENERIC P10.18: BEZPIECZNE WDROŻENIE PATCHA P10.17 I WALIDACJA SPRZĘTOWA INTEL

**Data:** 2026-11-21  
**Stanowisko wykonawcze (Host):** AMD Ryzen 7 7730U with Radeon Graphics, Windows 11  
**Stanowisko docelowe zadania:** Surface Laptop 5, Intel Core i7-1265U, Intel Iris Xe / UHD Graphics, Windows 11  
**Oryginalna instalacja:** `C:\_DEV\SportCamHUD` (Nienaruszona, chroniona manifestem SHA-256)  
**Kopia testowa wdrożenia:** `C:\_DEV\SportCamHUD_Intel_P10_18`  
**Autor:** Antigravity (Google DeepMind)  
**Status zadania:** **BLOCKED (Sprzętowy brak Intel i7 na bieżącej maszynie; warstwa programowa w 100% zsynchronizowana, zwalidowana 11/11 i gotowa do testu na Surface Laptop 5)**

---

## 1. AUDYT SPRZĘTOWY HOST MASZYNY I DECYZJA REGULAMINOWA

Zgodnie z bezwzględną wytyczną zadania:
> *„Jeżeli nie ma dostępu do rzeczywistego Intel i7, oznacz BLOCKED. Nie zastępuj testu sprzętowego testem na AMD.”*

Przeprowadzono szczegółowy audyt kontrolerów wideo i procesora na stacji roboczej:
- **Procesor (CPU):** AMD Ryzen 7 7730U with Radeon Graphics (8 rdzeni fizycznych, 16 logicznych)
- **Karta graficzna (GPU):** AMD Radeon (TM) Graphics
  - **Vendor ID:** `0x1002` (Advanced Micro Devices, Inc.)
  - **Device ID:** `0x15E7`
  - **Wersja sterownika:** `31.0.21925.1001`
- **Adaptery DXGI (D3D11):**
  - Adapter 0: `AMD Radeon (TM) Graphics` (Vendor: `0x1002`, Device: `0x15e7`)
  - Adapter 1: `Microsoft Basic Render Driver` (Vendor: `0x1414`, Device: `0x008c` — WARP)
- **Obecność Intel GPU (`0x8086`):** **BRAK** (brak zintegrowanego układu Intel Iris Xe / UHD Graphics).

### Próba sprzętowa hevc_qsv na bieżącym systemie:
Wykonano bezpośrednią próbę inicjalizacji sesji MFX / QSV:
```text
[GENERIC D3D11] Intel QSV compatibility hooks active: qsv_loader_isolation, d3d11_bind_fix
[GENERIC D3D11] adapter='AMD Radeon (TM) Graphics' vendor=0x1002 device=0x15e7 luid=00000000:0000b006 fl=0xb100
[QSV @ 000001d8c38fa280] Error creating a MFX session: -9.
[GENERIC D3D11] ERROR -31: QSV derivation from the D3D11 device failed (-1313558101)
probe_encoder(0, hevc_qsv) -> status: -31, message: 'QSV derivation from the D3D11 device failed (-1313558101)', ok: False
```
**Wniosek:** Ze względu na brak fizycznego układu Intel Core i7 / Intel GPU na bieżącej maszynie, rzeczywisty eksport sprzętowy QSV został formalnie oznaczony jako **BLOCKED**, aby nie fałszować wyników kodowania i nie zastępować testu Intel testem na AMD AMF.

---

## 2. KONTROLA BEZPIECZEŃSTWA ORYGINALNEJ INSTALACJI (ZERO ZMIAN)

Przed jakimikolwiek działaniami wdrożeniowymi wykonano pełny manifest SHA-256 oryginalnej instalacji `C:\_DEV\SportCamHUD`:
- Zindeksowano i zhashowano: **6900 plików** (1,62 GB).
- Plik manifestu bazowego zapisano w: `C:\_DEV\SportCamHUD_ORIGINAL_PRE_P10_18_MANIFEST.json`.

Po zakończeniu wszystkich operacji wdrożeniowych na kopii testowej, przeprowadzono powtórny audyt SHA-256 instalacji `C:\_DEV\SportCamHUD`:
- Liczba plików przed zadaniem: **6900**
- Liczba plików po zadaniu: **6900**
- Zmodyfikowane pliki: **0**
- Dodane pliki: **0**
- Usunięte pliki: **0**
- **Wynik:** **100% BYTE-IDENTICAL (ZERO ZMIAN w C:\_DEV\SportCamHUD)**.

---

## 3. UTWORZENIE NIEZALEŻNEJ KOPII ROBOCZEJ C:\_DEV\SportCamHUD_Intel_P10_18

Za pomocą narzędzia `robocopy` utworzono kompletną, izolowaną kopię roboczą:
```text
Source: C:\_DEV\SportCamHUD\
Dest:   C:\_DEV\SportCamHUD_Intel_P10_18\
Files:  6900 (1.622 GB) skopiowane w 7 sekund (240 MB/s)
```
Zainicjalizowano lokalne repozytorium Git (`git init`) w katalogu testowym, aby umożliwić działanie standardowych mechanizmów `git apply` oraz pełną kontrolę wersji i rollbacku.

---

## 4. WDROŻENIE PATCHA P10.17 NA KOPII TESTOWEJ

Do katalogu `C:\_DEV\SportCamHUD_Intel_P10_18` przekazano plik patcha oraz narzędzia synchronizacji:
- `Raporty/P10_17_INTEL_SYNC.patch`
- `tools/apply_intel_sync.py`
- `tools/rollback_intel_sync.py`
- `tools/verify_intel_sync.py`

### Krok A: Preflight Dry-Run
```powershell
python tools/apply_intel_sync.py --target C:\_DEV\SportCamHUD_Intel_P10_18 --dry-run
```
**Wynik:**
```text
[STEP 1] Running pre-flight check (git apply --check)...
[PASS] Pre-flight check succeeded. Patch will apply cleanly.
[DRY RUN] Completed successfully. No changes were made.
```

### Krok B: Aplikacja rzeczywista
```powershell
python tools/apply_intel_sync.py --target C:\_DEV\SportCamHUD_Intel_P10_18
```
**Wynik:**
1. Utworzono automatyczną kopię bezpieczeństwa przed modyfikacją: `backup_P10_17_1795271228` z plikiem `manifest.json`.
2. Zastosowano patch `P10_17_INTEL_SYNC.patch` (zmodyfikowano 18 plików, dodano 2 nowe moduły pomocnicze).
3. Automatycznie uruchomiono procedurę weryfikacyjną `verify_intel_sync.py`.

---

## 5. WYNIKI TESTÓW KONTRAKTOWYCH I REGRESYJNYCH (11/11 + 163/163 PASSED)

### A. Samodzielny pakiet weryfikacyjny P10.17 (`verify_intel_sync.py`)
Uruchomiono na zaktualizowanym środowisku `C:\_DEV\SportCamHUD_Intel_P10_18`:
- **Suite 1: Syntax & Module Import Integrity** (21 modułów: 18 synchronizowanych + 2 nowe + `generic_d3d11_exporter.py`) -> **PASS**
- **Suite 2: TileCache SQLite Corruption & Deadlock Prevention (P10.16A)** (brak zakleszczeń przy corrupt DB w `clear()` i `prune_if_needed()`, zachowanie kopii zapasowej, bezkolizyjne nazewnictwo) -> **PASS**
- **Suite 3: CPU Power Monitor Freshness & User-Mode SHM** (parsowanie struktury Core Temp SHM v2, śledzenie `_CoreTempFreshnessTracker`, detekcja divergencji pod stałą mocą) -> **PASS**
- **Suite 4: PowerStats Formatting & Distinct GPU/CPU Channels** (`format_power_pair`, rozdzielne linie GPU i CPU, bezwzględny zakaz sumowania) -> **PASS**
- **Suite 5: GenericStageTiming & SHM Tuples** (krotki 4-elementowe, rejestracja faz, parsowanie frame CSV) -> **PASS**
- **Suite 6: Streaming Routing & Block on Silent CPU Fallback** (blokada niejawnego przełączania na CPU, egzekwowanie `SILENT_CPU_FALLBACK=NO`) -> **PASS**
- **Suite 7: ExportQueue CPU Power Separation & Reset** (separacja `cpu_power_*` w `ExportJob`, reset metryk w `requeue_job()`) -> **PASS**
- **Suite 8: Generic D3D11 WARP Adapter Filtering** (`is_software_adapter` filtruje WARP `0x1414, 0x008C` i chroni GPU Intel) -> **PASS**
- **Suite 9: Map Cache Geometry & Indicator Descriptor** (`build_output_map_indicator_desc` z prawidłowym zoomem wyjściowym i promieniem znacznika) -> **PASS**
- **Suite 10: Cut HUD Frame Range Mismatch & State Slicing** (`HUDFrameRangeMismatch` mapowany na kod `HUD_FRAME_RANGE_MISMATCH`, bezpieczny fallback w `derive_cut_native_states`) -> **PASS**
- **Suite 11: Intel QSV & AUTO RECTS Protection Check** (`generic_d3d11_exporter.py` SHA-256 zgodny z oryginałem, `_maybe_prevalidate_generic_hud_rects` obecny) -> **PASS**

**Wynik: 11/11 SUITES PASSED (100%).**

### B. Szczegółowe testy regresyjne Pytest (163/163 PASSED)
Uruchomiono z `PYTHONPATH=C:\_DEV\SportCamHUD_Intel_P10_18`:
- `tests/test_generic_d3d11_selection.py`: 44/44 PASSED (routing, polityka workerów 2–4 wg RAM, zakaz cichego CPU fallback, profile VBR).
- `tests/test_tilecache_corruption_deadlock.py`: 4/4 PASSED (odporność bazy kafelków na uszkodzenia).
- `tests/test_generic_stage_timing.py`: 5/5 PASSED (statystyki etapów potoku).
- `tests/test_cpu_power_monitor.py`: 26/26 PASSED (monitoring mocy CPU bez praw administratora).
- `tests/test_generic_merge_map_cache.py`: 10/10 PASSED (trwałość cache mapy).
- `tests/test_generic_nvenc_and_cpu_power_fix.py`: 8/8 PASSED (spójność metryk FPS i mocy).
- `tests/test_streaming_queue_lifecycle.py`: 33/33 PASSED (cykl życia kolejki FIFO i blokujące EOF).
- `tests/test_generic_eof_sentinel_cancel.py`: 4/4 PASSED (brak deadlocków przy anulowaniu).
- `tests/test_nvidia_cut_frame_plan.py`: 29/29 PASSED (kontrakt segmentów klatek i wycięć).

**Łączny bilans testów jednostkowych i kontraktowych: 174 PASSED, 0 FAILED.**

---

## 6. AUDYT INTEGRALNOŚCI I OCHRONY ZASOBÓW KOPII TESTOWEJ

Zweryfikowano kluczowe niezmienniki w `C:\_DEV\SportCamHUD_Intel_P10_18`:
1. **Natywne biblioteki DLL:**
   Wszystkie pliki w `runtime/intel/bin/`, `runtime/generic/bin/` oraz `runtime/amd/bin/` są w 100% identyczne z oryginałem Intel (np. `telem_intel_native.dll` ma niezmieniony hash `a39ce9a29e46a783457a4128fbe5fce1a9b23b49911e8a936a5b78d21dbd4351`).
2. **Generic D3D11 Exporter:**
   Hash `src/ffmpeg/generic_d3d11_exporter.py` wynosi:
   `633dfd4cf76821b64077142377e0fb5650742fa47004c8831e62ba48da346c7f` (dokładnie ten sam co przed synchronizacją).
3. **Project Mixin (AUTO RECTS):**
   Hash `src/gui/qt/_mixins/project_mixin.py` wynosi:
   `0bd29f44e28f0d08634963e71d1944d06f58329026517e902a47efaa238b913b` (dokładnie ten sam co przed synchronizacją).
4. **Brak eksperymentalnego kodu:**
   W kopii testowej nie ma plików eksperymentalnego Direct2D GPU HUD (`tg_gpu_hud.cpp`), niekompletnych potoków AMF P1/P2 ani obcych bibliotek z archiwów ZIP.

---

## 7. WERYFIKACJA GOTOWOŚCI DO WDROŻENIA NA SURFACE LAPTOP 5

Środowisko `C:\_DEV\SportCamHUD_Intel_P10_18` jest w pełni przygotowane i może zostać natychmiast przeniesione na maszynę docelową **Surface Laptop 5 (Intel Core i7-1265U)**.

Na maszynie docelowej procedura walidacji sprzętowej będzie przebiegać następująco:
1. Uruchomienie narzędzia weryfikacji:
   ```powershell
   python tools/verify_intel_sync.py --target C:\_DEV\SportCamHUD_Intel_P10_18
   ```
2. Smoke test 120 klatek QSV:
   ```powershell
   $env:TELEM_MAX_FRAMES = "120"
   python tools/cut_export_probe.py --input C:\GoPro\2026-11-02\GX010418.MP4 --max-frames 120 --encoder hevc_qsv --profile balanced --render-mode generic
   ```
3. Właściwy test 1000 klatek QSV:
   ```powershell
   $env:TELEM_MAX_FRAMES = "1000"
   python tools/cut_export_probe.py --input C:\GoPro\2026-11-02\GX010418.MP4 --max-frames 1000 --encoder hevc_qsv --profile balanced --render-mode generic
   ```

---

## 8. PODSUMOWANIE I STATUS KOŃCOWY

| Obszar kontrolny | Wynik | Komentarz |
|---|---|---|
| Ochrona oryginalnego `C:\_DEV\SportCamHUD` | **PASS (100%)** | 6900/6900 plików identycznych bajtowo, zero zmian |
| Utworzenie kopii `SportCamHUD_Intel_P10_18` | **PASS (100%)** | Kompletna, niezależna kopia robocza z obsługą Git |
| Dry-run patcha P10.17 | **PASS** | `git apply --check` przeszedł bezkonfliktowo |
| Aplikacja patcha P10.17 | **PASS** | Zastosowano 20 plików, utworzono backup przed zmianą |
| Testy kontraktowe P10.17 (`verify_intel_sync`) | **PASS (11/11)** | Pełna zgodność interfejsów, pamięci SHM i kontraktów |
| Testy regresyjne Pytest | **PASS (163/163)** | Zero błędów w selekcji D3D11, map cache i kolejce |
| Ochrona QSV i AUTO RECTS | **PASS (100%)** | Exporter i ProjectMixin nienaruszone bajtowo |
| Rzeczywisty eksport QSV na Intel i7 | **BLOCKED** | Maszyna wykonawcza to AMD Ryzen 7 7730U (brak Intel i7) |

**WYNIK OGÓLNY ZADANIA:** **BLOCKED** (Zgodnie z wymogiem zadania: wdrożenie programowe i testy kontraktowe zakończone 100% sukcesem; fizyczny test kodowania QSV oczekuje na uruchomienie na maszynie Surface Laptop 5).
