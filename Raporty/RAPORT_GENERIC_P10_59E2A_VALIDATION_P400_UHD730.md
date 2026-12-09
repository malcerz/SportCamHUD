# SportCamHUD — P10.59E2a: końcowa walidacja Generic D3D11 (Quadro P400 + Intel UHD 730)

- **Data:** 2026-12-09
- **Stanowisko:** stanowisko robocze (Quadro P400 + Intel UHD 730)
- **CPU:** `12th Gen Intel(R) Core(TM) i5-12400` (12 wątków), `31.7 GB` RAM, Windows 11 Build `10.0.26300` AMD64, Python `3.14.7` (`py -3.14`)
- **GPU i sterowniki:**
  - **NVIDIA Quadro P400** (`PCI\VEN_10DE&DEV_1CB3`, Pascal GP107, `cc 6.1`, `2048 MiB` VRAM, LUID `00000000:0000c7b9`) — sterownik `32.0.15.8278` (`582.78`, 2026-06-25, max NVENC API `13.0`)
  - **Intel(R) UHD Graphics 730** (`PCI\VEN_8086&DEV_4692`, LUID `00000000:0000d8cb`) — sterownik `32.0.101.7092` (2026-09-03)
  - *(Adapter sesji zdalnej: `Microsoft Remote Display Adapter`, `10.0.26100.10068`)*
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / aktualny commit:** `main` @ `e2a313c93c0b99817d9f6908593106ccdabe30d6` (fast-forward z `3aa0851`)
- **Pełny SHA-256 `sc_h_d3d11_generic.dll`:** `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`
- **Status końcowy:** **PARTIAL** *(sprzętowa walidacja Generic D3D11 na Quadro P400 i Intel UHD 730, współistnienie Pascal Native, geometria prędkościomierza oraz test kolejki STOP/ponowienie — **PASS**; środowiskowe braki lokalne w `pytest`: brak opcjonalnego `pefile` blokujący kolekcję `test_p10_59e2_generic_d3d11_rename_and_env.py`, nieusunięta z dysku historyczna `runtime/intel/bin/telem_intel_native.dll` powodująca `FAIL` w `test_intel_runtime_isolated` oraz pominięcie `test_canonical_export_60_frames_intel_qsv` z powodu ścieżki `<C_MEDIA_ROOT>\GX010418.MP4`)*
- **Gotowość do wydania `1.19.0`:** **TAK dla pary Quadro P400 + Intel UHD 730** *(po uwzględnieniu walidacji z RTX 5070 Ti i Surface Iris Xe oraz przy czystym pakowaniu dystrybucji bez lokalnych pozostałości `telem_*`)*

---

## 1. Zabezpieczenie danych, aktualizacja i provisioning runtime

1. **Kopia zapasowa przed aktualizacją:** utworzono w `<BACKUP_DIR>` kopię `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`), `%LOCALAPPDATA%\SportCamHUD\{session,logs,remote_telemetry}`, `def_layout.json` oraz `presets\`.
   - Po wszystkich testach zweryfikowano sumy SHA-256 względem kopii zapasowej — **`0` modyfikacji** (`app_preferences.json` `55197567...`, `export_queue.json` `62B40310...`, `def_layout.json` `75F40D26...`, `active_layout.json` `2411722B...`).
2. **Aktualizacja `main`:** `git fetch origin` + `git merge --ff-only origin/main` (`3aa0851` → `e2a313c93c0b99817d9f6908593106ccdabe30d6`). Nie użyto `git reset --hard`, `git clean` ani przebudowy jakiejkolwiek biblioteki.
3. **Synchronizacja runtime:**
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`; pobrano `runtime/intel/bin/sc_h_intel_native.dll` oraz `runtime/generic/bin/sc_h_d3d11_generic.dll`; opcjonalne `runtime/intel/bin/avdevice-63.dll` i `avfilter-12.dll` oznaczone jako `MISSING`).
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` → `provision: OK` (`rc=0`).

---

## 2. Kontrola wszystkich 7 bibliotek `sc_h_*` i środowiska Generic

| Biblioteka | Ścieżka | Rozmiar (B) | Skrót SHA-256 | Pełny SHA-256 | Weryfikacja załadowania |
|---|---|---:|---|---|---|
| `sc_h_amd_native.dll` | `runtime/amd/bin/sc_h_amd_native.dll` | `323 584` | `976dbb90` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | `ctypes.CDLL` w izolacji (`runtime/amd/bin/`) |
| `sc_h_gpmf_native.pyd` | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `685 568` | `b22f539d` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | `is_native_gpmf_available() == True` |
| `sc_h_trackup_rotate.dll` | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `15 872` | `9a521957` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | `src/moving_map.py` (`_fast_rotate_function`) |
| `sc_h_nvenc_native.dll` | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `4 033 478` | `13b67e50` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | Obecna i zgodna z manifestem (nieładowana na Pascal) |
| `sc_h_nvenc_p400.dll` | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `1 780 736` | `f0ff449e` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | `is_nvidia_native_available() == True`, `color_caps=0xDF` |
| `sc_h_intel_native.dll` | `runtime/intel/bin/sc_h_intel_native.dll` | `283 136` | `7110b6c8` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | `ctypes.CDLL` w izolacji (`runtime/intel/bin/`), `color_caps=0xFF` |
| `sc_h_d3d11_generic.dll` | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `116 736` | `8bb2a2a8` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | `load_generic_dll()` (`runtime/generic/bin/`) |

### Weryfikacja ABI i konfiguracji Generic D3D11

- **ABI:** `sc_h_generic_get_abi_version() == 2`
- **Rozmiar konfiguracji:** `sizeof(ScHGenericPipelineConfig) == 200 B`
- **Eksporty PE (`sc_h_d3d11_generic.dll`):** dokładnie `17` eksportów `sc_h_generic_*`, **`0`** symboli `tg_*` / `telem_*` / `sc_h_generic_hud_*`.
- **Color capabilities (`sc_h_generic_get_color_caps()`):** zwraca **`0x0F`** (`SC_H_GENERIC_COLOR_CAP_SDR8_BT709=0x1 | HLG10_BT2020=0x2 | SDR10_BT709=0x4 | SIGNAL_FIELD=0x8`).
  - *Rozbieżność dokumentacyjna względem raportu E2:* raport E2 błędnie wpisał w opisie `0x1F` (wylistowując 5 składników), podczas gdy nagłówek `sc_h_d3d11_generic.h`, opublikowana DLL `8bb2a2a8` oraz test `tests/test_p10_59e2_generic_d3d11_rename_and_env.py:78` zgodnie definiują i wymagają `0x0F`.
- **Weryfikacja ABI FFmpeg (`sc_h_generic_verify_libav_abi()`):** `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (n9.0.1) headers 63.20/63.10/61.14`.
- **Selekcja `generic_pascal` i NVENC 13.0:** automatyczny wybór `variant=pascal`, `dir=<REPO_ROOT>\runtime\generic\bin_pascal` z uzasadnieniem `NVIDIA Pascal GPU (Quadro P400)`. Zweryfikowane mapowanie pamięci procesu (`psutil`): wszystkie 5 DLL FFmpeg (`avutil-61`, `swresample-7`, `swscale-10`, `avcodec-63`, `avformat-63`) załadowane wyłącznie z `runtime\generic\bin_pascal\`.
- **Ochrona przed legacy i GPU HUD:** `0` bibliotek `telem_*.dll` załadowanych w procesie (`psutil.memory_maps`); `generic_gpu_hud_enabled() == False`; `dll_supports_gpu_hud() == False`; `gpu_hud_ok == 0` na wszystkich adapterach DXGI; domyślny renderer HUD: **`CPU_PILLOW_RGBA`**.
- **Pozostałości dyskowe `telem_*`:** na dysku w `runtime/` leżą historyczne, nieśledzone przez git pliki z wcześniejszych prac (`telem_amd_native.dll`, `telem_gpmf_native.pyd`, `telem_d3d11_generic.dll*`, `telem_trackup_rotate.*`, `telem_intel_native.dll*`). Nie są ładowane w runtime, lecz ich obecność wywołuje błąd testu izolacji (`test_intel_runtime_isolated`, sekcja 5).

---

## 3. Wyniki eksportów kanonicznych (120 klatek, VBR `40M`, HUD ON, podgląd GPU ON)

Wszystkie próby wykonano w izolacji katalogów użytkownika (`user_data_isolation.py`, `QT_QPA_PLATFORM=offscreen`, `export_logging_enabled=true`) przez kanoniczny harness `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` z układem `def_layout.json`.

| Eksport (120 kl.) | Adapter / Backend / Enkoder / Fallback | Kolor i zakres | VBR (`target/max/buf` kbps, rozmiary pakietów, `avg_qp`) | PTS/DTS, LIVE MUX, `av_delta`, pliki audio | `decode -xerror`, orientacja (`0°` vs `180°`) | Podgląd GPU (`960x540`) | FPS (`pipeline` / `real` / `eff`) i moc |
|---|---|---|---|---|---|---|---|
| **1. Generic P400 — GoPro HLG Main10 4K** (`<GOPRO_HLG_4K>` + `<FIT_FILE>`) | `NVIDIA Quadro P400` / `generic_d3d11` / `hevc_nvenc` (`bin_pascal` NVENC 13.0) / `none` (`D3D11VA`, `zero_copy=1/1`) | `hevc Main 10`, `yuv420p10le`, `3840x2160`, `pc / bt2020nc / arib-std-b67 / bt2020`, `rot=-180` | `40000/50000/80000`, `42 512.11 kbps`, `120/120` unikalnych (`113 129..1 132 921 B`), QP `n/a` | Mono `true` (`120v/187a`), `187/187` MD5 OK, `0.0147 s`, `0` plików | `rc=0`, `0.9978` vs `0.2731` (prawidłowa) | `8/8` (`1.15/s`, `green_dom=4.73`, HUD OK) | `17.59 / 10.03 / 7.33` (`wall=16.37 s`, VRAM peak `1141.1 MB`, NVML `N/A` na P400) |
| **2. Generic P400 — 1080p** (`<GOPRO_HLG_4K>` + `<FIT_FILE>`) | `NVIDIA Quadro P400` / `generic_d3d11` / `hevc_nvenc` (`bin_pascal` NVENC 13.0) / `none` (`D3D11VA`, `zero_copy=1/1`) | `hevc Main 10`, `yuv420p10le`, `1920x1080`, `pc / bt2020nc / arib-std-b67 / bt2020`, `rot=-180` | `40000/50000/80000`, `43 935.31 kbps`, `119/120` unikalnych (`132 919..859 982 B`), QP `n/a` | Mono `true` (`120v/187a`), `187/187` MD5 OK, `0.0147 s`, `0` plików | `rc=0`, `0.9978` vs `0.2719` (prawidłowa) | `8/8` (`3.99/s`, `green_dom=4.72`, HUD OK) | `60.95 / 20.45 / 12.34` (`wall=9.72 s`, VRAM peak `864.3 MB`, NVML `N/A` na P400) |
| **3. Generic UHD 730 — SDR Limited 1080p** (`<SDR_LIMITED_1080P>` + `<FIT_FILE>`) | `Intel(R) UHD Graphics 730` / `generic_d3d11` / `hevc_qsv` / `none` (`D3D11VA`, `zero_copy=1/1`) | `hevc Main`, `yuv420p`, `1920x1080`, `tv (Limited) / bt709 / bt709 / bt709` | `40000/50000/80000`, `39 545.62 kbps`, `120/120` unikalnych (`119 140..543 345 B`), QP `n/a` | Mono `true` (`120v/188a`), `188/188` MD5 OK, `0.0107 s`, `0` plików | `rc=0`, `0.9856` vs `0.0360` (prawidłowa) | `8/8` (`3.08/s`, `green_dom=-11.51`, HUD OK) | `45.15 / 18.40 / 10.41` (`wall=11.53 s`, Intel Level Zero SoC/RAPL: śr. `64.58 W`, max `66.31 W`, `0.2037 Wh`, `22` próbki) |
| **4. Pascal Native HEVC — kontrola współistnienia** (`<GOPRO_HLG_4K>` + `<FIT_FILE>`) | `NVIDIA Quadro P400` / `nv` (`sc_h_nvenc_p400.dll` `f0ff449e`, `caps=0xDF`) / `nv` (`P3`) / `none` | `hevc Main 10`, `yuv420p10le`, `3840x2160`, `pc / bt2020nc / arib-std-b67 / bt2020`, `rot=-180` | `45 758.74 kbps`, `120/120` unikalnych (`147 656..1 086 488 B`), **`avg_qp=29.57`** | Mono `true` (`120v/188a`), `188/188` MD5 OK, `0.0067 s`, `0` plików | `rc=0`, `0.9976` vs `0.2688` (prawidłowa) | `10/10` (`1.87/s`, `green_dom=5.86`, HUD OK) | `22.42 / 22.42 / 12.43` (`wall=9.65 s`, VRAM `572.6 MB`, NVML `N/A` na P400) |

- **Inspekcja wizualna:** dla wszystkich 4 eksportów potwierdzono poprawne kolory SDR/HLG (brak zielonego zafarbu, prawidłowe zachowanie Full/Limited Range), właściwą orientację, czytelną mapę satelitarną z trasą, prędkościomierz z czerwoną kropką i obrysem, wykresy kadencji i tętna oraz wskaźniki wysokości, mocy, dystansu, baterii, kompasu i przechyłu.
- **Rozróżnienie adapterów:** jawny wybór `NVIDIA Quadro P400` (`index=0`, LUID `00000000:0000c7b9`) vs `Intel(R) UHD Graphics 730` (`index=1`, LUID `00000000:0000d8cb`) przebiegł bez przypadkowego przełączenia ani ukrytego fallbacku.
- **Brak plików pośrednich audio:** `0` plików `.aac`, `.adts`, `.m4a`, `.wav`, `.mp3` we wszystkich katalogach wyjściowych.

---

## 4. Pomiary geometrii prędkościomierza (`marker_size=7`, `CPU_PILLOW_RGBA`)

Zmierzono zarówno wynik funkcji `resolve_gauge_marker_outline_px(min_dim)`, jak i piksele wynikowej tekstury RGBA z `compose_overlay(..., gpu_capture_keys={"speed_text"})` (krawędź dolna i prawa bez przysłonięcia przez wskazówkę):

| Rozdzielczość | `resolve_gauge_marker_radius_px(7, h)` | Średnica czerwonego wypełnienia (`R>200, G<40, B<40, A>200`) | `resolve_gauge_marker_outline_px(h)` | Rzeczywisty obrys w teksturze RGBA (`A >= 253` + antyaliasing) | Szerokość wskazówki `(baza, koniec)` |
|---|---:|---|---:|---|---|
| `540p` (`960x540`) | `7` | `12×12 px` (oczekiwane `12 px`) | **`1 px`** | **`1 px`** (offset `7`: `(159,97,97,255)` + krawędź AA `A=64`) | `(3.0, 2.0)` |
| `720p` (`1280x720`) | `9` | `16×16 px` (oczekiwane `16 px`) | **`1 px`** | **`1 px`** (offset `9`: `(160,95,95,255)` + krawędź AA `A=65`) | `(4.4, 3.07)` |
| `1080p` (`1920x1080`) | `14` | `24×24 px` (oczekiwane `24 px`) | **`2 px`** | **`2 px`** (offsety `12..13`: `(154,88,88,253)`, `(118,132,132,255)` + AA `A=65`) | `(7.2, 5.2)` |
| `4K` (`3840x2160`) | `28` | `48×48 px` (oczekiwane `48 px`) | **`4 px`** | **`4 px`** (offsety `24..27`: `(154,90,90,255)..(125,125,125,255)` + AA `A=65`) | `(15.6, 11.6)` |

**Ustalenie:** **Raport E2 błędnie podał stały obrys `1 px` w tabeli dla wszystkich czterech rozdzielczości.** Rzeczywisty renderer `CPU_PILLOW_RGBA` oraz funkcja `resolve_gauge_marker_outline_px()` produkują dokładnie oczekiwane wartości: `1 px` (540p), `1 px` (720p), `2 px` (1080p) oraz `4 px` (4K).

---

## 5. Testy automatyczne i test kolejki Generic (STOP / ponowienie)

| Zestaw / przypadek testowy | Wynik | Szczegóły |
|---|---|---|
| `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` (`pytest`) | **COLLECTION ERROR** | `ModuleNotFoundError: No module named 'pefile'` w `py -3.14` na stanowisku (`pefile` jest w opcjonalnej grupie `[project.optional-dependencies].tools` w `pyproject.toml`). Wszystkie kontrakty tego modułu zweryfikowano niezależnie w Pythonie (17 eksportów PE, ABI `2`, `200 B`, `0x0F`, `ABI_OK`, pierwszeństwo Win32 `SC_H_* > TELEM_* > default` w `9/9` przypadkach, geometria prędkościomierza). |
| `tests/test_generic_d3d11_abi_compat.py` | **11 passed, 1 skipped** | Pominięto `test_backup_dll_is_abi_v1_and_detected` (brak legacy backupu ABI v1 w tym teście). |
| `tests/test_generic_d3d11_selection.py` | **36 passed** | — |
| `tests/test_generic_preview_tap.py` | **14 passed** | — |
| `tests/test_runtime_release_provisioning.py` | **6 passed** | — |
| `tests/test_vendor_runtime_isolation.py` | **14 passed, 1 failed** | **`test_intel_runtime_isolated` FAILED**: na dysku istnieje pozostałość sprzed migracji `runtime/intel/bin/telem_intel_native.dll` (`provision_runtime.py` nie usuwa nieśledzonych plików legacy `telem_*`). |
| `tests/test_p10_54e_pascal_native_and_generic_gpu.py` | **8 passed** | — |
| `tests/test_single_pass_gpmf_and_dll_isolation.py -k "intel_qsv or all_vendor_dll_isolation"` | **6 passed, 1 skipped** | `6/6` scenariuszy izolacji DLL **PASS**; `test_canonical_export_60_frames_intel_qsv` **SKIPPED** (hardcoded ścieżka `<C_MEDIA_ROOT>\GX010418.MP4` nie istnieje na tym stanowisku; eksport QSV na UHD 730 zweryfikowano sprzętowo w Eksport 3). |
| Kolejka Generic STOP + ponowienie (`tools/queue_restart_harness.py`, `Quadro P400`, 120 kl.) | **PASS** | STOP po 6 s: `status="cancelled"`, `error="Anulowano"`, `partials_locked=[]`, `window_closed=True`, `wall_s=10.1 s`. Ponowienie (`--requeue`): `status="done"`, `exists=True`, `fps=10.93`, `window_closed=True`, `wall_s=20.6 s`. |
| Procesy potomne po testach | **PASS** | `Get-Process` dla `python*`, `ffmpeg*`, `ffprobe*`, `mpv*`, `SportCam*`: **0** aktywnych procesów. |

---

## 6. Wykryte problemy i rekomendowane poprawki (bez zmian kodu w tym zadaniu)

1. **Pozostałości historycznych bibliotek `telem_*` w `runtime/` po `provision_runtime.py`:**
   - *Przyczyna:* `tools/provision_runtime.py` pobiera i weryfikuje pliki `sc_h_*` z manifestu, lecz nie usuwa ani nie ostrzega o starszych, nieśledzonych plikach `telem_*.dll` / `telem_*.pyd` pozostałych na dysku po wcześniejszych wersjach, przez co lokalnie zawodzi `tests/test_vendor_runtime_isolation.py::test_intel_runtime_isolated`.
   - *Propozycja poprawki:* dodać w `tools/provision_runtime.py` opcjonalną flagę `--prune-legacy` (lub ostrzeżenie w `--check`) raportującą/usuwającą znane nazwy z `LEGACY_FORBIDDEN_FILENAMES` w `runtime/`.
2. **Brak `pefile` w podstawowym środowisku `py -3.14` na stanowisku:**
   - *Przyczyna:* `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` importuje `pefile` na poziomie modułu, podczas gdy `pefile` widnieje w `pyproject.toml` pod opcjonalnym `[tools]`.
   - *Propozycja poprawki:* przenieść `import pefile` do testu używającego `pefile` (lub użyć `pytest.importorskip("pefile")` / dodać `pefile` do `[dev]`), aby pozostałe testy w tym pliku mogły wykonać się bez `pefile`.
3. **Hardcoded ścieżka `GX010418.MP4` w `tests/test_single_pass_gpmf_and_dll_isolation.py`:**
   - *Przyczyna:* test `test_canonical_export_60_frames_intel_qsv` pomija stanowiska Intel posiadające inne ścieżki materiałów testowych.
   - *Propozycja poprawki:* odczytywać ścieżkę źródła ze zmiennej środowiskowej (np. `SC_H_TEST_MEDIA_HLG`) z fallbackiem do znanych lokalizacji testowych.
4. **Nieścisłości w raporcie E2 (`RAPORT_GENERIC_P10_59E2_GENERIC_D3D11_RENAME.md`):**
   - W sekcji 3 podano `color_caps == 0x1F` zamiast rzeczywistego `0x0F`.
   - W sekcji 5 podano stały obrys `1 px` dla `540p..4K` zamiast rzeczywistego `1 / 1 / 2 / 4 px`.
