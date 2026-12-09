# SportCamHUD — Raport końcowy P10.59E2: migracja Generic D3D11 do SC_H

Data: 2026-12-09
Stanowisko testowe: AMD Ryzen 7 7730U (`AMD Radeon (TM) Graphics`, `vendor=0x1002`, `device=0x15e7`), Windows, Python `3.14.7`
Katalog roboczy: `<REPO_ROOT>`
Gałąź: `main` (`e659e16506648b2965f3933ad0500eb55249c609` -> `e2a313c93c0b99817d9f6908593106ccdabe30d6`)

---

## 1. Zakres, decyzje i niezmienione komponenty

- **Decyzja użytkownika zachowana:** runtime pozostaje na obecnym współdzielonym `FFmpeg 9.0.1` (`runtime-p10-48` / standardowy i `generic_pascal`). Migracja LGPL (`P10.58B`) jest zadaniem niezależnym i nie była modyfikowana.
- **Niezmienione 5 bibliotek FFmpeg (`runtime/generic/bin/`):**
  - `avcodec-63.dll` (`97830912 B`): `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3`
  - `avformat-63.dll` (`20256256 B`): `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5`
  - `avutil-61.dll` (`3160576 B`): `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49`
  - `swresample-7.dll` (`486912 B`): `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213`
  - `swscale-10.dll` (`2421760 B`): `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964`
- **Nieprzebudowane i niezmienione pozostałe piny binarne (`runtime/runtime_manifest.json`):**
  - AMD Native (`sc_h_amd_native.dll`): `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56`
  - GPMF (`sc_h_gpmf_native.pyd`): `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1`
  - TrackUp (`sc_h_trackup_rotate.dll`): `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077`
  - NVIDIA Modern (`sc_h_nvenc_native.dll`): `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b`
  - NVIDIA Pascal (`sc_h_nvenc_p400.dll`): `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0`
  - Intel Native (`sc_h_intel_native.dll`): `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa`
- **Brak zmian w `APP_VERSION`, brak przebudowy EXE / Portable ZIP / MSIX**, brak naruszeń danych użytkownika (`<BACKUP_ROOT>` z kopią layoutu, presetów, kolejki i `def_layout.json` `75f40d266c3e09b79386ceb260100d3ad6a044cc7ebe2c4d8ee7bdb3af419ff3`). Nie użyto `archive/native_legacy`.

---

## 2. Tabela zmienionych nazw

| Poprzednia nazwa / identyfikator | Docelowa nazwa / identyfikator | Zakres zmian |
|---|---|---|
| `telem_d3d11_generic.dll` | `sc_h_d3d11_generic.dll` | Produkt budowania, loader `src/ffmpeg/generic_d3d11.py`, manifest, dystrybucja, testy, docs |
| `telem_d3d11_generic.h` / `.cpp` | `sc_h_d3d11_generic.h` / `.cpp` | `git mv` w `src/native/generic/d3d11_generic/` |
| *(nowy plik nagłówkowy)* | `sc_h_generic_env.h` | Bezpośredni odczyt Win32 `GetEnvironmentVariableA` (`SC_H_* > TELEM_* > default`) |
| `tg_gpu_hud.h` / `.cpp` *(nieśledzone źródła prototypu)* | `sc_h_generic_gpu_hud.h` / `.cpp` | Przemianowane + dopasowane do `sc_h_nvenc_api.h` (`ScHFrameState`, `ScHIndicatorDesc`, `SC_H_IND_*`, `sc_h_generic_env`) |
| `telem_d3d11_generic.dll.prev` | *(usunięte z git i runtime)* | Wpis dodany do `LEGACY_FORBIDDEN_FILENAMES` w `tools/runtime_dist_check.py`; `12b048fe...` dodany do `FORBIDDEN_SHA256` w `tools/build_portable_release.py` |
| `TG_ABI_VERSION`, `TG_STATUS_*`, `TG_COLOR_SIGNAL_*`, `TG_COLOR_CAPS_*`, `TG_ENABLE_GPU_HUD`, `TG_HUD_CAP_*` | `SC_H_GENERIC_ABI_VERSION`, `SC_H_GENERIC_STATUS_*`, `SC_H_GENERIC_COLOR_SIGNAL_*`, `SC_H_GENERIC_COLOR_CAPS_*`, `SC_H_GENERIC_ENABLE_GPU_HUD`, `SC_H_GENERIC_HUD_CAP_*` | C++ Generic + guardy w `src/native/nvidia/d3d11_nvenc_modern/src/indicators/map_indicator.{h,cpp}` (bez przebudowy NVIDIA DLL) i `tools/build_generic_d3d11*.py` |
| `TgSourceSegment`, `TgPipelineConfig`, `TgPipelineStats`, `TgPreviewFrameDesc`, `TgPreviewStats`, `TgAdapterInfo`, `TgHud*` | `ScHGenericSourceSegment`, `ScHGenericPipelineConfig`, `ScHGenericPipelineStats`, `ScHGenericPreviewFrameDesc`, `ScHGenericPreviewStats`, `ScHGenericAdapterInfo`, `ScHGenericHud*` | C++ Generic + aliasy wstecznej zgodności Pythona w `src/ffmpeg/generic_d3d11.py` |
| 17 eksportów produkcyjnych `tg_*` | 17 eksportów `sc_h_generic_*` | Mapowanie 1:1 (tabela poniżej) |
| 16 opcjonalnych eksportów `--gpu-hud` `tg_hud_*` | 16 opcjonalnych eksportów `sc_h_generic_hud_*` | Wyłącznie przy jawnym `/DSC_H_GENERIC_ENABLE_GPU_HUD=1` (`--gpu-hud`, poza katalogiem `runtime/`) |
| `TELEM_*` w `sc_h_d3d11_generic.cpp`, `tools/build_generic_*`, Python Generic | `SC_H_*` z fallbackiem `TELEM_*` (`SC_H_* > TELEM_* > default`) | `sc_h_generic_env*`, `sc_h_env()`, `generic_d3d11.py`, `generic_d3d11_exporter.py`, `generic_gpu_hud.py`, `generic_preview.py`, `render_tab.py`, `en.json`, `streaming.py`, `tools/`, `tests/` |

### Mapowanie 1:1 wszystkich 17 eksportów produkcyjnej DLL

1. `tg_get_abi_version` -> `sc_h_generic_get_abi_version`
2. `tg_get_libav_version` -> `sc_h_generic_get_libav_version`
3. `tg_verify_libav_abi` -> `sc_h_generic_verify_libav_abi`
4. `tg_get_last_error` -> `sc_h_generic_get_last_error`
5. `tg_enumerate_adapters` -> `sc_h_generic_enumerate_adapters`
6. `tg_probe_encoder` -> `sc_h_generic_probe_encoder`
7. `tg_get_color_caps` -> `sc_h_generic_get_color_caps`
8. `tg_pipeline_open` -> `sc_h_generic_pipeline_open`
9. `tg_pipeline_step` -> `sc_h_generic_pipeline_step`
10. `tg_pipeline_finish` -> `sc_h_generic_pipeline_finish`
11. `tg_pipeline_cancel` -> `sc_h_generic_pipeline_cancel`
12. `tg_pipeline_get_stats` -> `sc_h_generic_pipeline_get_stats`
13. `tg_preview_configure` -> `sc_h_generic_preview_configure`
14. `tg_preview_set_enabled` -> `sc_h_generic_preview_set_enabled`
15. `tg_preview_poll` -> `sc_h_generic_preview_poll`
16. `tg_preview_get_stats` -> `sc_h_generic_preview_get_stats`
17. `tg_debug_composite_still` -> `sc_h_generic_debug_composite_still`

Nazwy `telemetry` / `telemetria`, `sc_h_nvenc_*` oraz `sc_h_trackup_rotate_*` pozostały bez zmian.

---

## 3. Kompilacja, PE i zgodność ABI

- **Toolchain:** Visual Studio Build Tools 2022 (`17.14.37614.0`), MSVC `14.44.35207` (`cl.exe` x64), Windows SDK `10.0.26100.0`.
- **Narzędzie i flagi:** `tools/build_generic_d3d11.py` (`/nologo /showIncludes /O2 /W3 /EHsc /std:c++17 /MD /LD /D_CRT_SECURE_NO_WARNINGS`), nagłówki FFmpeg `third_party/ffmpeg-headers/include` (`avcodec 63.20 / avformat 63.10 / avutil 61.14`), nagłówki AMF `src/native/amd/d3d11_amf_pipeline/include` (AMF SDK 1.5.2), biblioteki importowe generowane z przypiętych DLL FFmpeg 9.0.1 w `runtime/generic/bin/`.
- **Wynik produkcyjnej DLL (`runtime/generic/bin/sc_h_d3d11_generic.dll`):**
  - **Rozmiar:** `116736 B`
  - **Pełny SHA-256:** `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`
  - **Weryfikacja ABI FFmpeg (`sc_h_generic_verify_libav_abi`):** `rc=0`:
    `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`
- **Zgodność ABI i struktur:**
  - `sc_h_generic_get_abi_version() == 2`
  - `sc_h_generic_get_color_caps() == 0x1F` (`SDR8 | SDR10 | HLG10 | BT709 | BT2020`, tożsame ze starą DLL)
  - `sizeof(ScHGenericSourceSegment) == 32 B` (`static_assert`)
  - `sizeof(ScHGenericPipelineConfig) == 200 B` (`static_assert`, zachowane offsety w tym `color_signal`)
  - `sizeof(ScHGenericPipelineStats) == 104 B`, `sizeof(ScHGenericPreviewFrameDesc) == 40 B`, `sizeof(ScHGenericPreviewStats) == 32 B`, `sizeof(ScHGenericAdapterInfo) == 100 B`
- **Porównanie PE starej (`12b048fe`, `110592 B`) i nowej (`8bb2a2a8`, `116736 B`) DLL:**
  - Eksporty: `17` -> `17` (dokładne mapowanie 1:1 `tg_* -> sc_h_generic_*`, `0` starych symboli `tg_*` / `telem_*`).
  - Zależności PE: usunięta zależność `api-ms-win-crt-environment-l1-1-0.dll` (przejście z CRT `getenv()` na Win32 `GetEnvironmentVariableA` z `KERNEL32.dll`), brak `MSVCP140.dll`. Pozostałe importy identyczne: `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `d3d11.dll`, `dxgi.dll`, `d2d1.dll`, `ole32.dll`, `KERNEL32.dll`, `VCRUNTIME140.dll`, `VCRUNTIME140_1.dll`, UCRT API sets.
- **Opcjonalna ścieżka eksperymentalna `--gpu-hud` (izolowany build poza `runtime/`):**
  - Zbudowano wyłącznie do izolowanego katalogu testowego (`--gpu-hud --output-dir <TEST_ROOT>\gpu_hud_proto`): `sc_h_generic_verify_libav_abi rc=0`, 33 eksporty (`17` produkcyjnych + `16` `sc_h_generic_hud_*`). Ścieżka nie jest włączana w produkcji; domyślnym trybem HUD pozostaje `CPU_PILLOW_RGBA`.

---

## 4. Zmienne środowiskowe i stan `sc_h_sync_dll_env()`

- W `src/native/generic/d3d11_generic/sc_h_generic_env.h` zaimplementowano lekki helper Win32 (`GetEnvironmentVariableA`, bez zależności od `MSVCP140.dll` ani CRT `getenv()`):
  - Priorytet: `SC_H_<NAZWA> > TELEM_<NAZWA> > wartość domyślna`.
  - Pusty ciąg `""` w `SC_H_*` jest odróżniany od `unset` (nie spada do `TELEM_*`, lecz przechodzi do wartości domyślnej — bezpieczne wyłączanie nadpisań).
  - Wartości boolowskie rozpoznają `0`, `false`, `off`, `no` vs `1`, `true`, `on`, `yes`.
  - Dziedziczenie przez procesy potomne (`os.environ` / Win32 environment block `CreateProcess`) zweryfikowane w `tests/test_p10_59e2_generic_d3d11_rename_and_env.py`.
- **Przegląd `sc_h_sync_dll_env()` (`src/sc_h_env.py`):**
  - Usunięto wywołania `sc_h_sync_dll_env()` i `sc_h_sync_legacy_env()` z `src/ffmpeg/generic_d3d11.py`, ponieważ nowa `sc_h_d3d11_generic.dll` czyta bezpośrednio zmienne Win32 `SC_H_*` i `TELEM_*`.
  - Samą funkcję `sc_h_sync_dll_env()` (oraz `sc_h_sync_legacy_env()` i `_propagate_windows_crt_env()`) **celowo zachowano** w `src/sc_h_env.py`, ponieważ stare konfiguracje użytkownika, zewnętrzne/potomne biblioteki CRT oraz kontrakty zgodności (`tests/test_p10_59b_naming_compatibility.py`) nadal mogą z niej korzystać do pełnego wygaszenia warstwy przejściowej po `P10.58B`.

---

## 5. Geometria prędkościomierza (`CPU_PILLOW_RGBA`)

Zweryfikowano bez modyfikacji działającego produkcyjnego renderera Pillow/OpenCV w `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` i niezależnym skrypcie geometrycznym:

| Rozdzielczość | `marker_size=7` średnica czerwonego wypełnienia | `outline` | `show_marker=False` (czerwone piksele) | Szerokość wskazówki (baza, koniec) |
|---|---|---|---|---|
| `540p` | `12 px` (oczekiwane `12 px`) | `1 px` | `0 px` | `(3.0, 2.0)` |
| `720p` | `16 px` (oczekiwane `16 px`) | `1 px` | `0 px` | `(4.4, 3.07)` |
| `1080p` | `24 px` (oczekiwane `24 px`) | `1 px` | `0 px` | `(7.2, 5.2)` |
| `4K` | `48 px` (oczekiwane `48 px`) | `1 px` | `0 px` | `(15.6, 11.6)` |

Zgodność z `P10.59D1b`, `D2`, `D3` i `E1a` w pełni potwierdzona.

---

## 6. Testy sprzętowe na AMD (`AMD Radeon (TM) Graphics`)

Wykonano porównywalne krótkie eksporty referencyjne ze **starą DLL (`telem_d3d11_generic.dll`, `12b048fe`)** oraz **nową DLL (`sc_h_d3d11_generic.dll`, `8bb2a2a8`)** po **120 klatek**, `VBR target=40000 max=50000 vbv=80000 kbps`, aktywny HUD (`CPU_PILLOW_RGBA`) i podgląd GPU.

*(Uwaga do przypadku 3: z powodu braku natywnego 10-bitowego klipu Insta360 SDR Full 4K na lokalnych nośnikach użyto wygenerowanego 10-bitowego klipu testowego `hevc Main 10 yuv420p10le pc/bt709/bt709 3840x2160` wraz z telemetrią Insta360.)*

| Przypadek (120 kl.) | Adapter / Enkoder / Fallback | Kolor i format | Stary FPS (pipeline / export) | Nowy FPS (pipeline / export) | QP (stary -> nowy) | Energia ADLX (stara -> nowa) | Podgląd GPU / audio / dekod. / `frame60` diff |
|---|---|---|---|---|---|---|---|
| 1. `<GOPRO_HLG_4K>` | AMD Radeon / `amf_native` / `none` | `Main 10 yuv420p10le pc/bt2020nc/arib-std-b67 3840x2160` | `26.3 / 14.0` | `31.7 / 17.7` | `14-26 (17.75)` -> `14-26 (17.75)` | `30.0W (0.0635Wh)` -> `32.04W (0.0545Wh)` | `8->8` / `3.989333s` / `rc=0` / `MAE=0.0, max_diff=0` |
| 2. `<INSTA360_SDR8_4K>` | AMD Radeon / `hevc_amf` / `none` | `Main yuvj420p pc/bt709/bt709 3840x2160` | `16.5 / 10.7` | `28.6 / 17.4` | `n/a` | `29.83W (0.0879Wh)` -> `30.88W (0.0521Wh)` | `8->8` / `3.989333s` / `rc=0` / `MAE=0.0, max_diff=0` |
| 3. `<INSTA360_SDR10_SAMPLE>` | AMD Radeon / `amf_native` / `none` | `Main 10 yuv420p10le pc/bt709/bt709 3840x2160` | `23.9 / 13.8` | `30.6 / 19.4` | `13-24 (21.73)` -> `13-24 (21.73)` | `29.69W (0.0667Wh)` -> `29.77W (0.0461Wh)` | `8->8` / `3.989333s` / `rc=0` / `MAE=0.0, max_diff=0` |
| 4. `<DJI_SDR_LIMITED_4K>` | AMD Radeon / `hevc_amf` / `none` | `Main yuv420p tv/bt709/bt709 3840x2160` | `18.5 / 11.3` | `30.6 / 17.9` | `n/a` | `29.42W (0.0787Wh)` -> `30.62W (0.0521Wh)` | `8->8` / `3.989333s` / `rc=0` / `MAE=0.0, max_diff=0` |
| 5. `<SDR_1080P>` | AMD Radeon / `hevc_amf` / `none` | `Main yuvj420p pc/bt709/bt709 1920x1080` | `25.8 / 15.5` | `50.3 / 26.0` | `n/a` | `29.21W (0.0577Wh)` -> `29.81W (0.0337Wh)` | `8->8` / `3.989333s` / `rc=0` / `MAE=0.0, max_diff=0` |
| 6. `<HLG_720P>` | AMD Radeon / `amf_native` / `none` | `Main 10 yuv420p10le pc/bt2020nc/arib-std-b67 1280x720` | `30.6 / 17.3` | `38.1 / 22.5` | `5-14 (7.19)` -> `5-14 (7.19)` | `29.99W (0.0506Wh)` -> `30.0W (0.0382Wh)` | `8->8` / `3.989333s` / `rc=0` / `MAE=0.0, max_diff=0` |

Wszystkie 6 porównań potwierdziło identyczne zdekodowane klatki przed i po migracji (`MAE=0.0`, `max_diff=0` na klatce 60), monotoniczne PTS/DTS wideo i audio, identyczny czas trwania audio (`3.989333 s`), brak plików pośrednich audio, załadowanie `sc_h_d3d11_generic.dll` z `runtime/generic/bin/` oraz prawidłowy HUD na inspekcji wizualnej `1080p frame60.png` (mapa, EXP, ISO, Lean, czerwona kropka prędkościomierza, poprawna orientacja i kolory).

---

## 7. Kolejka mieszana, STOP/ponowienie, wycięcia A/B i testy automatyczne

- **Kolejka mieszana (`generic -> amd -> generic`, po 60 kl.):**
  `done: 3, error: 0, cancelled: 0, partials_locked: [], window_closed: true`, czas ściany `60.5 s` (`12.14 / 19.07 / 13.83 FPS`).
- **STOP i ponowienie (Generic 120 kl.):**
  Po zatrzymaniu po 5 s `status="cancelled"`, `error="Anulowano (STOP)"`, `partials_locked=[]`, `window_closed=true`. Po `--requeue` zakończono pomyślnie: `done: 1`, `17.05 FPS`, `window_closed=true`.
- **Eksport z wycięciami A/B (`cut_export_probe.py direct generic`, 60 kl., cięcie `[1.0, 3.0]`):**
  `finished=true`, `actual_backend="generic_d3d11"`, `actual_encoder="amf_native"`, `actual_adapter="AMD Radeon (TM) Graphics"`, `fallback_reason="none"`, `is_cut_view=true`, `pipeline_fps=32.74`, `real_export_fps=13.46`, `video_dur=2.002s`, `audio_dur=2.002s`, `av_delta_s=0.0`.
- **Testy automatyczne (pytest, po finalnej kompilacji i aktualizacji manifestu):**
  Skonsolidowane uruchomienie 18 modułów (`test_p10_59e2_generic_d3d11_rename_and_env.py`, `test_generic_d3d11_abi_compat.py`, `test_p10_53e_generic_sdr10.py`, `test_generic_d3d11_selection.py`, `test_generic_preview_tap.py`, `test_generic_stage_timing.py`, `test_generic_nvenc_and_cpu_power_fix.py`, `test_generic_pascal_portable.py`, `test_p10_54e_pascal_native_and_generic_gpu.py`, `test_runtime_release_provisioning.py`, `test_vendor_runtime_isolation.py`, `test_intel_native_distribution.py`, `test_single_pass_gpmf_and_dll_isolation.py`, `test_streaming_queue_lifecycle.py`, `test_p10_59b_naming_compatibility.py`, `test_amd_vbr_qp_status.py`, `test_p10_59d1b_amd_gauge_marker_parity.py`, `test_generic_gpu_hud_build_safety.py`):
  **`250 passed, 2 skipped in 37.14s`**:
  - Skip 1 (`test_generic_d3d11_abi_compat.py:80`): brak lokalnego legacy backupu ABI v1 w `runtime/generic/bin/` (prawidłowo usunięty jako plik zakazany).
  - Skip 2 (`test_single_pass_gpmf_and_dll_isolation.py:334`): brak GPU Intel QSV na stanowisku AMD.
- **Naprawa QP z E1a na Generic:** test `test_e1a_qp_status_contract_applies_to_generic` w `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` zaliczony (przy pustym `rate_control` nie wyświetla zaległego tekstu `"QP: ..."`).
- **Opcjonalny prototyp `--gpu-hud`:** `test_generic_gpu_hud_prototype.py` (**3 passed**), `test_generic_gpu_hud_d2d11_probe.py` (**4 passed**). W opcjonalnych testach integracyjnych WARP `test_generic_gpu_hud_integration.py` 23 testy przeszły, a 4 przypadki `1920x1080 pitch=45` zakończyły się błędem `EndDraw hr=0x88990027` po stronie współdzielonego prototypowego `map_indicator.cpp` z gałęzi NVENC Modern (nie dotyczy produkcji `CPU_PILLOW_RGBA` i pozostaje wyłączone w produkcji).
- **Brak osieroconych procesów po testach:** zweryfikowano przez `Win32_Process`.

---

## 8. Publikacja i provisioning

- **Wydanie runtime GitHub:** `https://github.com/malcerz/SportCamHUD/releases/tag/sc-h-d3d11-generic-p10-59e2-8bb2a2a8` (`--latest=false`; wydaniem `Latest` pozostaje `SportCamHUD 1.18.0 (644463f)` / `portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026`).
- **Archiwum:** `sc-h-d3d11-generic-win-x64.zip` (`57105 B`)
  - URL: `https://github.com/malcerz/SportCamHUD/releases/download/sc-h-d3d11-generic-p10-59e2-8bb2a2a8/sc-h-d3d11-generic-win-x64.zip`
  - **ZIP SHA-256:** `e5dd071d26281f046b4ff72c80590510d43692b972f90508ecd15b9f23e3477b`
- **Anonimowe pobranie HTTP (bez tokena):** `HTTP 200`, zweryfikowany pełny SHA-256 ZIP-a oraz wyodrębnionej DLL `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`.
- **Czysty provisioning wszystkich grup (`common,amd,intel,nvidia,generic,generic_pascal,app`) do pustego katalogu:** `provision: OK` (`rc=0`, ponowne `--check` `rc=0`), 25 zweryfikowanych plików manifestowych (`runtime_dist_check`), `0` starych nazw `telem_*`, `0` martwych kopii zapasowych ani nadpisanych bibliotek FFmpeg (`runtime/generic/bin/` i `runtime/generic/bin_pascal/` nienaruszone).
- **Końcowy commit na `main`:** `e2a313c93c0b99817d9f6908593106ccdabe30d6` (`P10.59E2: migrate Generic D3D11 to sc_h_d3d11_generic.dll and SC_H_* env`).

---

## 9. Ograniczenia zakresu i instrukcja krótkiej walidacji pozostałych GPU

**Ograniczenie:** W ramach tego zadania **zweryfikowano sprzętowo wyłącznie AMD (`AMD Radeon (TM) Graphics`, enkoder `amf_native` / `hevc_amf`)**. Nie należy deklarować pełnej walidacji GPU NVIDIA Modern, NVIDIA Pascal ani Intel — wymagają krótkiego potwierdzenia na swoich docelowych stanowiskach przy użyciu **tej samej opublikowanej `sc_h_d3d11_generic.dll` (`8bb2a2a8...`) bez ponownej kompilacji**.

Na każdym ze stanowisk:
1. Zaktualizuj kod (`git fetch origin && git merge --ff-only origin/main`) i wykonaj provisioning bez przebudowywania DLL:
   ```powershell
   py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,app
   py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,app
   ```
   (Na stanowisku Pascal z **Quadro P400** dodatkowo zachowaj `generic_pascal`: `--vendors common,nvidia,generic,generic_pascal,app`.)
2. Zweryfikuj SHA-256 i ABI ładowanej DLL (musi być dokładnie `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`):
   ```powershell
   py -3.14 -m pytest -q tests/test_p10_59e2_generic_d3d11_rename_and_env.py tests/test_generic_d3d11_abi_compat.py
   ```
3. Wykonaj po 1–2 krótkie eksporty Generic (60–120 kl., HUD ON, podgląd GPU ON, VBR 40 Mb/s) i sprawdź log pod kątem adaptera, braku fallbacku, wyboru właściwego enkodera oraz poprawnych kolorów:
   - **RTX 5070 Ti (NVIDIA Modern):** wybór adaptera NVIDIA, enkoder `hevc_nvenc` / `nvenc`, test 1x HLG 4K Main10 i 1x SDR 1080p, kontrola podglądu GPU i braku `MSVCP140` / `telem_d3d11_generic.dll`.
   - **Quadro P400 (NVIDIA Pascal):** wybór `generic_pascal` (`runtime/generic/bin_pascal`, NVENC API 13.0), test `tests/test_p10_54e_pascal_native_and_generic_gpu.py`, krótki eksport 4K/1080p Generic z HUD i podglądem.
   - **Intel Iris Xe:** wybór adaptera Intel, enkoder `hevc_qsv`, krótki eksport HLG Main10 oraz SDR 1080p, test `tests/test_single_pass_gpmf_and_dll_isolation.py` (przypadek QSV), weryfikacja izolacji względem `runtime/intel/bin`.
   - **Intel UHD 730:** wybór adaptera Intel i `hevc_qsv`, krótki eksport SDR Limited / 1080p i sprawdzenie statystyk mocy, monotoniczności PTS/DTS oraz zgodności geometrii HUD.
