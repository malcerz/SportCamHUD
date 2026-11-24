# SportCamHUD-generic — P1: Optymalizacja serializacji Generic Direct2D + AMF

**Data:** 2026-11-19  
**Stanowisko deweloperskie:** RTX 5070 Ti (Windows 11 x64, CPython 3.14.6 x64, `clang-mingw` WinLibs LLVM UCRT)  
**Baza:** scalone źródła RC2 (`git HEAD 04f1c776797e0d27114340f6d0448d6a2f3596a4` + bieżące źródła robocze)  
**Status deweloperski / pakietu:** **PASS** (instrumentacja + eksperyment `NONBLOCKING_COLLECT` + deterministyczne testy + weryfikacja pakietu)  
**Status sprzętowy AMD:** **NOT TESTED** (brak fizycznego GPU AMD na stanowisku deweloperskim; testy A/B na AMD do wykonania z wygenerowanego pakietu)

---

## 1. Stan wejściowy i diagnoza serializacji Direct2D + AMF

### Referencyjne wyniki AMD RC2 (Pillow vs Direct2D)

| Metryka | Pillow (RC2) | Direct2D (RC2) |
|---|---:|---:|
| Pipeline FPS | 32,15 | 18,19 |
| Steady FPS | 35,48 | 17,45 |
| `gpu_total_ms` | 24,44 ms | 14,59 ms |
| `gpu_idle_gap_ms` | 3,71 ms | 41,85 ms |
| `hud_upload_ms` steady | 9,06 ms | 30,10 ms |
| AMF `collect_ms` steady | 0,79 ms | 25,80 ms |
| D3D11 `Flush` | 15,78 ms | 0,12 ms |
| `AMF_RING` / `inflight` / `AMF_INPUT_FULL` | 8 / 6 / 0 | 8 / 6 / 0 |

### Diagnoza przyczyny blokowania

1. W RC2 `amf_open()` ustawia na stałe `AMF_VIDEO_ENCODER_HEVC_QUERY_TIMEOUT = 50` ms, a `amf_collect(p, false)` wraca natychmiast (`if (!block && p->amf_query_timeout) return TG_OK;`), więc nieblokujące odbieranie gotowych pakietów nie odbywa się nigdy.
2. W `amf_submit()` po każdym `SubmitInput()` pętla wymusza blokujące `amf_collect(p, true)` gdy `inflight >= AMF_RING - 2` (`>= 6` przy `AMF_RING=8`), choć w pierścieniu pozostają wolne sloty i choć w `tg_pipeline_step()` kolejna klatka najpierw dekoduje wideo i renderuje Direct2D HUD na niezależnej teksturze `p->hud_tex` zanim zażąda powierzchni z `amf_tex[AMF_RING]`.
3. W trybie Direct2D `EndDraw` opróżnia kolejkę komend (stąd `D3D11 Flush = 0,12 ms`), po czym `amf_submit()` natychmiast blokuje wątek główny w `QueryOutput` na `25,80 ms/klatkę` zamiast rozpocząć dekodowanie i renderowanie Direct2D kolejnej klatki równolegle z kodowaniem VCN.
4. Dodatkowo w `tg_pipeline_step()` wyniki `draw_ms` i `flush_ms` zwracane przez `tg_gpu_hud_render_frame()` nie były dotąd zapisywane do `frames.csv` ani statystyk, a `FontCache` nie zliczał trafień/chybień i kosztu tworzenia geometrii.

### Semantyka `AMF_VIDEO_ENCODER_HEVC_QUERY_TIMEOUT` w AMF SDK i runtime

- W `src/native/amd/d3d11_amf_pipeline/include/AMF/components/VideoEncoderHEVC.h` (AMF SDK 1.5.2):
  - `AMF_VIDEO_ENCODER_HEVC_QUERY_TIMEOUT` (`L"HevcQueryTimeout"`, `amf_int64`, domyślnie `0` = no wait, ms) jest w sekcji *Dynamic properties - can be set at any time*.
  - `AMF_VIDEO_ENCODER_HEVC_CAP_QUERY_TIMEOUT_SUPPORT` (`L"HevcQueryTimeoutSupport"`, `amf_bool`) raportuje wsparcie w `AMFCaps`.
- Ponieważ część wersji runtime AMF może nie honorować dynamicznej zmiany timeoutu po `Init()`:
  - W trybie `TELEM_GENERIC_AMF_NONBLOCKING_COLLECT=1` (tylko Generic D3D11 + `amf_native` + Direct2D) `amf_open()` ustawia `HevcQueryTimeout = 0` **przed `Init()`** — gwarantuje to, że nieblokujące `QueryOutput` nigdy nie zablokuje w sterowniku.
  - Po `Init()` wykonywana jest jednorazowa weryfikacja dynamicznego przełączania (`SetProperty(50)` -> `GetProperty == 50` -> `SetProperty(0)` -> `GetProperty == 0`).
  - Podczas wymuszonego blokującego oczekiwania: jeśli runtime wspiera dynamiczne przełączanie, timeout jest tymczasowo ustawiany na `50 ms` (z RAII przywracaniem do `0` przy wyjściu); w przeciwnym razie `QueryOutput` działa z timeoutem `0` i `Sleep(1)` przy `AMF_REPEAT` (**zero busy-wait**).

---

## 2. Architektura zmian

### 2.1. Instrumentacja (bez niekompatybilnej zmiany ABI)

- **`hud_profile_counters.h` + `font_cache.cpp`**: lekkie liczniki per-frame podpinane przez Win32 TLS (`HudFontCacheFrameStats`) wyłącznie na czas `tg_gpu_hud_render_frame()`. Gdy wskaźnik TLS jest `nullptr` (NVIDIA Native / poza renderem klatki), zachowanie i koszt są niezmienione. Zliczane są trafienia/chybienia `m_formats`, `s_geomCache`, `s_baselineCache` oraz liczba i czas (`geom_create_ms`, QPC tylko na miss) tworzenia geometrii.
- **`tg_gpu_hud.h` + `tg_gpu_hud.cpp`**: zachowano niezmienioną sygnaturę `tg_gpu_hud_render_frame(h, output_frame_index, &draw_ms, &flush_ms)` i dodano wewnętrzne `TgGpuHudFrameMetrics` (`begin_ms`, `draw_ms`, `enddraw_ms`, `font_hits`, `font_misses`, `geom_creates`, `geom_create_ms`) pobierane przez `tg_gpu_hud_get_last_frame_metrics()`.
- **`telem_d3d11_generic.h` + `telem_d3d11_generic.cpp`**:
  - **Publiczne ABI pozostaje w wersji 2** (`TG_ABI_VERSION == 2`, `sizeof(TgPipelineStats)` niezmienione).
  - Dodano addytywną strukturę `TgAmfP1Stats` (z `struct_size`) oraz addytywny eksport `tg_pipeline_get_p1_stats(TgAmfP1Stats* out)` (identyczny wzorzec jak istniejący `tg_preview_get_stats`).
  - Do `frames.csv` dopisano na końcu wiersza kolumny: `d2d_begin_ms`, `d2d_draw_ms`, `d2d_enddraw_ms`, `font_cache_hits`, `font_cache_misses`, `geom_creates`, `geom_create_ms`, `amf_query_calls`, `amf_query_block_ms`, `amf_immediate_packets`, `amf_wait_reason`.
- **Python (`generic_d3d11.py`, `generic_d3d11_exporter.py`, `generic_stage_timing.py`, `validate_generic_gpu_hud_vendor.ps1`)**:
  - Warunkowe bindowanie `tg_pipeline_get_p1_stats` i zapis `stats["amf_p1"]` w `generic_stats.json`.
  - Obsługa nowych kolumn w `parse_frame_csv()` z pełną kompatybilnością dla starszych plików `frames.csv`.
  - Harness `validate_generic_gpu_hud_vendor.ps1` zapisuje `$out/frames.csv` i udostępnia przełącznik `-NonblockingCollect`.

### 2.2. Eksperymentalny tryb `TELEM_GENERIC_AMF_NONBLOCKING_COLLECT=1`

- Wydzielono wspólną, deterministyczną maszynę stanów w `src/native/generic/d3d11_generic/tg_amf_collect.h`, współdzieloną 1:1 między `telem_d3d11_generic.cpp` i natywnym testem C++.
- **Zakres aktywacji:** domyślnie **OFF** (`0`). Aktywuje się wyłącznie dla `Generic D3D11 + amf_native + Direct2D` (`p->amf && p->gpu_hud && TELEM_GENERIC_AMF_NONBLOCKING_COLLECT=1`). Ustawienie flagi dla Pillow jest jawnie logowane i ignorowane.
- **Przepływ jedno-wątkowy w trybie `=1`:**
  1. W `amf_submit()`: po `SubmitInput` (z pełną obsługą `AMF_INPUT_FULL` -> blokujący odbiór 1 pakietu + retry) wywoływane jest wyłącznie **nieblokujące** `tg_amf_collect_packets(block=false)`, które odbiera wszystkie aktualnie gotowe pakiety (`immediate_packets`) i natychmiast wraca przy pierwszym `AMF_REPEAT` / `AMF_NEED_MORE_INPUT`.
  2. Wątek główny od razu przechodzi do kolejnej klatki: dekoduje ją i renderuje Direct2D HUD (`p->hud_tex`) równolegle z pracą sprzętowego enkodera AMF VCN.
  3. W `amf_next_surface()`: najpierw wywoływane jest nieblokujące `tg_amf_collect_packets(block=false)` (zbiera pakiety ukończone podczas dekodowania i Direct2D). Blokujące oczekiwanie (`TG_AMF_WAIT_SURFACE_RING`) następuje **wyłącznie**, jeśli `submitted - received >= AMF_RING - 1` (`>= 7`), gwarantując brak nadpisania powierzchni w użyciu przez AMF.
  4. W `amf_flush()`: `Drain()` obsługuje ponawianie przy `AMF_INPUT_FULL` (z odbiorem pakietów `TG_AMF_WAIT_DRAIN`), a następnie zbiera wszystkie pozostałe pakiety aż do `AMF_EOF`.
- **Zachowane niezmienniki:** `AMF_RING=8`, kolejność FIFO i PTS/DTS, zero-copy D3D11, LIVE MUX, brak zmian w Pillow / NVIDIA / Intel / Native, brak zmian w `FontCache`, geometrii wskaźników, `D3D11 Flush`, VBR ani FFmpeg runtime.

---

## 3. Zmienione i dodane pliki

- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/hud_profile_counters.h` (edycja: TLS liczniki `HudFontCacheFrameStats`)
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/font_cache.cpp` (edycja: zliczanie hit/miss/geom_create_ms przy aktywnym TLS)
- `src/native/generic/d3d11_generic/tg_gpu_hud.h` (edycja: `TgGpuHudFrameMetrics`, `tg_gpu_hud_get_last_frame_metrics`)
- `src/native/generic/d3d11_generic/tg_gpu_hud.cpp` (edycja: pomiar `begin_ms`, podpięcie TLS `FontCache`, zapis `last_metrics`)
- `src/native/generic/d3d11_generic/tg_amf_collect.h` (nowy: wspólny kontroler AMF submit/collect/drain)
- `src/native/generic/d3d11_generic/telem_d3d11_generic.h` (edycja: addytywne `TG_AMF_WAIT_*` i `TgAmfP1Stats`)
- `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` (edycja: integracja `tg_amf_collect.h`, `tg_pipeline_get_p1_stats`, rozszerzenie `frames.csv` i logów)
- `src/ffmpeg/generic_d3d11.py` (edycja: `TgAmfP1Stats` + warunkowe bindowanie `tg_pipeline_get_p1_stats`)
- `src/ffmpeg/generic_d3d11_exporter.py` (edycja: odczyt `amf_p1` do `stats` i `generic_stats.json`)
- `src/ffmpeg/generic_stage_timing.py` (edycja: parsowanie kolumn P1 w `parse_frame_csv`)
- `tools/validate_generic_gpu_hud_vendor.ps1` (edycja: `-NonblockingCollect` i zapis `frames.csv`)
- `tests/native/test_amf_nonblocking_collect.cpp` (nowy: 9 deterministycznych scenariuszy C++)
- `tests/test_generic_amf_p1_nonblocking.py` (nowy: runner pytest dla testów C++, ABI i CSV)

Produkcyjne `runtime/generic/bin/telem_d3d11_generic.dll`, `def_layout.json` oraz oryginalny `SportCamHUD_Generic_GPU_HUD_RC2.zip` pozostały nienaruszone.

---

## 4. Kompilacja, ABI i wyniki testów

### 4.1. Izolowana kompilacja DLL

- Polecenie: `tools/build_generic_d3d11_clang.py --gpu-hud --output-dir build/generic_amf_p1_20261119`
- Exit code: **0**
- Artefakt: `build/generic_amf_p1_20261119/telem_d3d11_generic.dll`
- **SHA-256 DLL:** `82e227f219db8baebee0a9741077c61ebee224e31fe323178fa7fdb0d351bc39`
- `tg_verify_libav_abi`: **rc=0** (`ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101`)
- Kontrola PE (`llvm-readobj`): x86-64, **33 eksporty `tg_*`** (wszystkie 16 `tg_hud_*`, wszystkie istniejące `tg_pipeline_*`/`tg_preview_*` + `tg_pipeline_get_p1_stats`), czyste zależności systemowe + pinned FFmpeg (brak `libstdc++-6.dll` / `libwinpthread-1.dll`).

### 4.2. Deterministyczne testy P1 i regresje na RTX (ZERO eksportów MP4)

| Zestaw testów | Wynik | Exit | Uwagi |
|---|---|---:|---|
| `tests/test_generic_amf_p1_nonblocking.py` (9 scenariuszy C++ + ABI + `frames.csv`) | **3/3 PASS** | 0 | Kolejność pakietów, brak wolnych powierzchni, `AMF_REPEAT`, `AMF_INPUT_FULL`, anulowanie, awaria `WriteFile`, watchdog timeout, EOF/drain (w tym `Drain -> AMF_INPUT_FULL`), brak re-użycia zajętej powierzchni |
| `tests/test_generic_gpu_hud_integration.py` (na izolowanej DLL P1) | **PASS** | 0 | Pełna regresja offscreen Direct2D/WARP, geometria mapy, shape, pitch, obrót, struktury |
| `tests/test_generic_d3d11_selection.py` + `tests/test_generic_gpu_hud_d2d11_probe.py` | **PASS** | 0 | Routing Generic, probe D2D1.1, grupowanie DXGI, VBR, ABI v1/v2 |
| `validate_generic_gpu_hud_vendor.ps1 -Vendor NVIDIA -CheckOnly` (Direct2D i Pillow) | **PASS** | 0 | `RTX 5070 Ti`, `tier=full_gpu_hud`, 0 eksportów |
| Rozpakowany pakiet `SportCamHUD_RC2_AMF_P1_TEST`: `verify_generic_gpu_hud_rc2.py` | **PASS** | 0 | 642/642 pliki SHA-256, `ABI_OK`, `gpu_hud_default_enabled=false`, `exports_executed=0` |
| Rozpakowany pakiet `SportCamHUD_RC2_AMF_P1_TEST`: `pytest tests/test_generic_amf_p1_nonblocking.py` | **3/3 PASS** | 0 | Pełna weryfikacja na rozpakowanym drzewie |
| Fizyczny eksport AMD A/B (`=0` vs `=1`) | **NOT TESTED** | — | Do wykonania na maszynie AMD |

*Uwaga dot. 4 niepowodzeń w szerszym przebiegu testów repozytorium (niezwiązanych ze zmianami P1):* `test_streaming_eof_sentinel_uses_blocking_put_helper` w `test_generic_stage_timing.py` (pre-existing w niemodyfikowanym `streaming.py`) oraz 3 testy `test_cross_vendor_encoder_rejected_before_any_preflight_or_export` w `test_generic_gpu_hud_rc1_tools.py` (lokalna polityka PowerShell ExecutionPolicy odrzuca uruchomienie niepodpisanego `.ps1` bez `-ExecutionPolicy Bypass`).

---

## 5. Pakiet dla AMD i integralność

- **Plik:** `C:\_DEV\SportCamHUD-packages\SportCamHUD_RC2_AMF_P1_TEST.zip`
- **Rozmiar:** `258 058 571 B`
- **SHA-256 ZIP:** `5597824a892e3080008b27910e3f2cb93cde44f87aac8df34c3ebe2be2bb2cdc` (zapisany również w `.sha256`)
- **SHA-256 DLL w pakiecie:** `82e227f219db8baebee0a9741077c61ebee224e31fe323178fa7fdb0d351bc39`
- **Zawartość:** 643 pozycje (642 pliki objęte `SHA256SUMS.json` + sam manifest), w tym `README-AMF-P1-TEST.md` oraz `RC2_AMF_P1_VERSION.json`.
- **Oryginalny RC2:** `SportCamHUD_Generic_GPU_HUD_RC2.zip` nienaruszony (`SHA-256: 52350c24b86a76976a6b1cc335d566f8bd9c794ac1da73c1c7c265c0a4dff908`).
- Niezależne rozpakowanie potwierdziło CRC (`testzip() == None`), brak kolizji ścieżek i zgodność SHA-256 wszystkich 642 plików.

---

## 6. Instrukcja testowania A/B na fizycznej karcie AMD

Po przeniesieniu i rozpakowaniu `SportCamHUD_RC2_AMF_P1_TEST.zip` na komputerze AMD:

```powershell
cd C:\sciezka\do\SportCamHUD_RC2_AMF_P1_TEST
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-rc2.txt
.\.venv\Scripts\python.exe tools/verify_generic_gpu_hud_rc2.py
```

Następnie w PowerShell (używając potwierdzonej pary materiałów i tego samego layoutu):

```powershell
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"
$Video  = "F:\_DEV\BikeRideHUD-amd\Video\GX020079.mp4"
$Fit    = "F:\_DEV\BikeRideHUD-amd\Video\GX020079.fit"
$Layout = "C:\sciezka\do\layout_testowego.json"
$Dll    = "build/generic_amf_p1_20261119/telem_d3d11_generic.dll"

# Preflight (bez eksportu)
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 `
  -Vendor AMD -Encoder amf_native -HudRenderer Direct2D -Dll $Dll -CheckOnly

# Przebieg A: Baseline (NONBLOCKING_COLLECT=0)
$env:TELEM_GENERIC_AMF_NONBLOCKING_COLLECT = "0"
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 `
  -Vendor AMD -Encoder amf_native -HudRenderer Direct2D -Dll $Dll `
  -Video $Video -Fit $Fit -Layout $Layout -OutputDir "C:\Test\amd_p1_ab_nb0" `
  -MaxFrames 120 -NoDebugDump

# Przebieg B: Eksperyment (NONBLOCKING_COLLECT=1)
$env:TELEM_GENERIC_AMF_NONBLOCKING_COLLECT = "1"
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 `
  -Vendor AMD -Encoder amf_native -HudRenderer Direct2D -Dll $Dll `
  -Video $Video -Fit $Fit -Layout $Layout -OutputDir "C:\Test\amd_p1_ab_nb1" `
  -MaxFrames 120 -NoDebugDump -NonblockingCollect
```

### Kryteria oceny wyników A/B

Porównaj w `amd_p1_ab_nb0` vs `amd_p1_ab_nb1`:
1. `summary.json`: `pipeline_fps`, `session_fps`, `frames=120`, `main10=true`, `live_mux=true`, `exit_code=0`, `orphans=0`.
2. `generic_stats.json` -> `stats.amf_p1`: `query_timeout_cap`, `query_timeout_dynamic`, `sum_query_block_ms`, `immediate_packets`, `wait_surface_ring_count`, `wait_backpressure_count`, `sum_d2d_draw_ms`, `sum_d2d_enddraw_ms`, `font_cache_hits/misses`, `geom_creates/sum_geom_create_ms`.
3. `frames.csv`: spadek `collect_ms` / `amf_query_block_ms` oraz udział `amf_wait_reason=none` vs `surface_ring`.

---

## 7. Ryzyka i ograniczenia

- **Dynamiczne `HevcQueryTimeout` na starszym runtime AMD (np. 1.4.31):** jeśli sterownik nie obsługuje dynamicznej zmiany `0 <-> 50 ms` po `Init()`, kod automatycznie przełącza blokujące oczekiwanie na `Sleep(1)` (brak busy-wait, ale możliwy drobny narzut 1 ms tylko w chwilach pełnego pierścienia). Wartość `query_timeout_dynamic` w `amf_p1` ujawni to jednoznacznie na realnym sprzęcie.
- **Wąskie gardło po stronie Direct2D `EndDraw`:** jeśli `d2d_enddraw_ms` nadal zajmuje ~30 ms na AMD i jest głównym limiterem nawet bez blokującego `QueryOutput`, nowa instrumentacja (`d2d_begin_ms`, `d2d_draw_ms`, `d2d_enddraw_ms`, `font_cache_*`, `geom_create_ms`) wskaże dokładnie kolejny etap optymalizacji (P2).
- **Brak weryfikacji sprzętowej AMD na tym stanowisku:** rzeczywisty zysk FPS i brak regresji wizualnych/AV na AMD wymagają uruchomienia powyższego testu A/B.

---

## 8. ntfy

**MalcerzPOP** · HTTP **200** · ID **HR7arrCNUCnd** (`2026-11-19`, potwierdzone odpowiedzią JSON z `ntfy.sh`).
