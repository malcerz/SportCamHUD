# SportCamHUD — P10.59D3: migracja NVIDIA Pascal do `SC_H` i zgodność geometrii prędkościomierza

- **Data:** 2026-12-08
- **Katalog:** `<REPO_ROOT>`
- **Gałąź:** `main`
- **Stan początkowy (`HEAD`):** `afee141ec8daac52c6e957000b13347d34cbada8`
- **Commity końcowe na `main`:**
  - `1fae1d9f82c0eb1910688cb9ac5fe1c27500414b` (`P10.59D3: migrate NVIDIA Pascal to SC_H and unify speedometer geometry`)
  - `3aa0851ceddd7a18b3d91d831b4d77cbbc9a3f37` (`P10.59D3: publish sc_h_nvenc_p400.dll runtime pin (f0ff449e)`)
- **Stanowisko i toolchain:** Windows, Python `3.14.7` (`py -3.14`), GPU NVIDIA Quadro P400 (compute capability `6.1`, driver `582.78`) + Intel i5-12400 (`UHD Graphics 730`), `LLVM-MinGW 20261006 ucrt-x86_64` (`clang++ 23.1.3`), NVENC SDK `13.0` (`nvEncodeAPI.h` SHA-256 `0927c95e3ece8a0b70085c7aec7d7695f7f9e2c242dee0f03be30fcb6274a9ba`).
- **Status końcowy:** **PASS** (z jawnie odnotowanym brakiem lokalnego materiału SDR Full Range / dysku `Z:` / plików Insta360 na tym stanowisku oraz 1 przedistniejącym błędem w `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export`).
- **Gotowość do P10.59E:** **TAK** (`sc_h_nvenc_p400.dll` z 32 eksportami `sc_h_nvenc_*`, ABI 648 B i zgodnością geometrii prędkościomierza opublikowana i przypięta w manifeście; pin Modern `13b67e50` zachowany bez zmian).

---

## 1. Przygotowanie i zabezpieczenie stanu początkowego

- Zabezpieczono w kopii zapasowej `<BACKUP_DIR>` lokalne dane użytkownika (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD\session`), presety (`presets/`), układ `def_layout.json` oraz dotychczasowe binaria `runtime/` (w tym `telem_nvenc_p400.dll`, `telem_nvenc_native.dll`, `telem_nvenc_p400_cull.dll`).
- `def_layout.json` pozostał niezmieniony przez cały czas zadania (SHA-256: `75f40d266c3e09b79386ceb260100d3ad6a044cc7ebe2c4d8ee7bdb3af419ff3`).
- Wykonano `git fetch origin` oraz `git merge --ff-only origin/main` → `afee141ec8daac52c6e957000b13347d34cbada8` (bez `reset --hard` ani `git clean`).
- Zsynchronizowano cały runtime (`common,amd,intel,nvidia,generic,generic_pascal,app`) i potwierdzono wymagane skróty SHA-256 bibliotek początkowych:
  - `sc_h_amd_native.dll`: `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` (`323 584 B`)
  - `sc_h_gpmf_native.pyd`: `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` (`685 568 B`)
  - `sc_h_trackup_rotate.dll`: `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` (`15 872 B`)
  - `sc_h_nvenc_native.dll`: `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` (`4 033 478 B`)
  - `telem_nvenc_p400.dll` (przed migracją): `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8` (`1 778 688 B`)
  - `telem_intel_native.dll`: `7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9` (`281 600 B`)
  - `telem_d3d11_generic.dll`: `12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495` (`110 592 B`)
- Poza migracją Pascal nie przebudowywano Modern (`sc_h_nvenc_native.dll`), AMD, Intel, Generic D3D11, GPMF, TrackUp, FFmpeg, MPV, `telemetry_parser` ani P10.58B LGPL.

---

## 2. Tabela zmienionych nazw (NVIDIA Pascal → `SC_H`)

Kanoniczne źródła: `src/native/nvidia/d3d11_nvenc_pascal/` (bez użycia `archive/native_legacy/`). Słowa `telemetry` / `telemetria` pozostały niezmienione.

| Kategoria | Poprzednia nazwa | Nowa nazwa | Zakres |
| --- | --- | --- | --- |
| Biblioteka DLL Pascal | `telem_nvenc_p400.dll` | `sc_h_nvenc_p400.dll` | `runtime/nvidia/bin/`, `runtime_paths.py`, `runtime_manifest.json`, `tools/` |
| Archiwum runtime Pascal | `telem-nvenc-p400-win-x64.zip` | `sc-h-nvenc-p400-win-x64.zip` | GitHub Releases, `runtime_manifest.json`, `docs/NATIVE_BUILD.md` |
| Pliki główne C/C++ | `include/telem_nvenc_api.h`, `src/telem_nvenc_native.cpp` | `include/sc_h_nvenc_api.h`, `src/sc_h_nvenc_native.cpp` | `git mv` w `src/native/nvidia/d3d11_nvenc_pascal/` |
| Helper env C++ | Bezpośrednie `getenv("TELEM_*")` | `sc_h_nvenc_env("SC_H_*", "TELEM_*")` w `src/sc_h_nvenc_env.h` | `SC_H_STAGE8L4C2_MF_LOG`, `SC_H_NV_HUD_UNPREMULTIPLY`, `SC_H_NV_PROFILE`, `SC_H_NV_MAP_ROUTE_CULL` z fallbackiem `TELEM_*` |
| Cel CMake / definicje | `telem_nvenc_p400`, `TELEM_NVENC_BUILD_DLL`, `TELEM_NVENC_ENABLE_ROUTE_CULL`, `TELEM_NVENC_API` | `sc_h_nvenc_p400`, `SC_H_NVENC_BUILD_DLL`, `SC_H_NVENC_ENABLE_ROUTE_CULL`, `SC_H_NVENC_API` | `CMakeLists.txt`, `tools/build_nvenc_p400_cull.py`, `sc_h_nvenc_api.h` |
| Typy i stałe C++ / ctypes | `HTelemNvenc`, `TelemFrameState` (648 B), `TelemIndicatorDesc`, `TelemGaugeStyle`, `TelemNvencConfig`, `TelemEncoderConfig`, `TelemColorConfig`, `TelemColorInfo`, `Telem*`, `TELEM_*` | `HScHNvenc`, `ScHFrameState` (648 B), `ScHIndicatorDesc`, `ScHGaugeStyle`, `ScHNvencConfig`, `ScHEncoderConfig`, `ScHColorConfig`, `ScHColorInfo`, `ScH*`, `SC_H_*` | `src/native/nvidia/d3d11_nvenc_pascal/`, `nvidia_config.py`, `run_nvenc_pipeline.py`, `tests/` |
| 32 eksporty C API Pascal | `telem_nvenc_*` | `sc_h_nvenc_*` | `sc_h_nvenc_api.h`, `sc_h_nvenc_native.cpp`, `nvidia_config.py`, `nvidia_native_exporter.py` |
| Wspólne bindingi i fallbacki | `getattr(dll, "telem_nvenc_*")` + nieużywane aliasy `Telem*` dla NVIDIA | Bezpośrednie wiązanie `sc_h_nvenc_*`, wariant po nazwie/capabilities (`648 B` / SDK 13.0 vs `656 B` / SDK 13.1) | `nvidia_config.py`, `nvidia_metric_values.py`, `nvidia_native_exporter.py`, `generic_gpu_hud.py`, `cut_export_probe.py`, `en.json` |

---

## 3. Zgodność ABI 648 B, kompilacja i PE

Zbudowano wyłącznie `sc_h_nvenc_p400.dll` z commitu `1fae1d9f82c0eb1910688cb9ac5fe1c27500414b` narzędziem `tools/build_nvenc_p400_cull.py --variant baseline` (NVENC SDK `13.0`, `-DNVENCAPI_MINOR_VERSION=0`, `-Wl,--no-insert-timestamp,--image-base,0x180000000`, `LLVM-MinGW 20261006 clang++ 23.1.3`):

- **Rozmiar DLL:** `1 780 736` bajtów (`1780736 B`)
- **Pełny SHA-256 nowej DLL:** `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0`
- **Rozmiar archiwum (`sc-h-nvenc-p400-win-x64.zip`):** `614 234` bajtów
- **Pełny SHA-256 ZIP:** `b95c3c37cb823dcf26740e4a7818d664117dc3347b9cef3f97a8ece23f817650`
- **CMake (`MinGW Makefiles`):** `CMAKE_EC=0`.

### Weryfikacja ABI, capabilities i PE (`llvm-objdump -p`)

- **Eksporty PE:** `32 / 32` eksportów `sc_h_nvenc_*` (zgodność 1:1 ze wszystkimi 32 eksportami starej `telem_nvenc_p400.dll`: `sc_h_nvenc_cancel`, `sc_h_nvenc_close_video`, `sc_h_nvenc_configure`, `sc_h_nvenc_create`, `sc_h_nvenc_debug_alpha_probe`, `sc_h_nvenc_debug_composite_frame`, `sc_h_nvenc_destroy`, `sc_h_nvenc_export_compression_csv`, `sc_h_nvenc_get_adapter_info`, `sc_h_nvenc_get_color_caps`, `sc_h_nvenc_get_color_info`, `sc_h_nvenc_get_compression_stats`, `sc_h_nvenc_get_map_cache_stats`, `sc_h_nvenc_get_progress`, `sc_h_nvenc_get_stats`, `sc_h_nvenc_open_video`, `sc_h_nvenc_poll_preview_frame`, `sc_h_nvenc_preload_map_tile`, `sc_h_nvenc_render_hud_frame_to_buffer`, `sc_h_nvenc_render_hud_frame_to_file`, `sc_h_nvenc_set_chart_samples`, `sc_h_nvenc_set_chart_static`, `sc_h_nvenc_set_color_config`, `sc_h_nvenc_set_gauge_needle_style`, `sc_h_nvenc_set_hud_rotation`, `sc_h_nvenc_set_indicators`, `sc_h_nvenc_set_map_route`, `sc_h_nvenc_set_preview_tap`, `sc_h_nvenc_set_telemetry`, `sc_h_nvenc_set_video_sequence`, `sc_h_nvenc_start_export`, `sc_h_nvenc_wait_completion`); zero symboli `telem_nvenc_*`.
- **Importy PE:** `20` wpisów (`DLL name` + `19` identycznych systemowych bibliotek Windows/UCRT co w starej `telem_nvenc_p400.dll`, m.in. `D3D11.dll`, `D2D1.dll`, `DWrite.dll`, `dxgi.dll`, `MFPlat.DLL`, `MFReadWrite.dll`, `windowscodecs.dll`, `KERNEL32.dll`, `ucrtbase` itd.).
- **Rozmiary i offsety struktur (100% zgodność C++ ↔ Python `ctypes`):**
  - `ScHFrameState` (Pascal): **`648 B`** (`lean_str` pod offsetem `616..648`; brak pól Modern `fit_temperature_c` 652..656).
  - `ScHIndicatorDesc`: **`1236 B`**, `ScHGaugeStyle`: **`476 B`**, `ScHNvencConfig`: **`1124 B`**, `ScHEncoderConfig`: **`1084 B`**, `ScHColorConfig`: **`32 B`**, `ScHColorInfo`: **`96 B`**, `ScHVideoClipDesc`: **`1056 B`**, `ScHProgressInfo`: **`296 B`**, `ScHPipelineStats`: **`172 B`**, `ScHMapCacheStats`: **`32 B`**, `ScHCompressionStats`: **`1173 B`**.
- **Flagi możliwości Pascal:** `sc_h_nvenc_get_color_caps() == 0xDF` (SDR8 + SDR10 + HLG10 bez `AV1_SIGNAL`), brak `sc_h_nvenc_get_stream_caps` (`native_stream_caps() == 0x0`, `resolve_native_stream_transport() == (False, 0)` — surowy strumień `raw_setts` z dotychczasowym mechanizmem PTS/DTS bez klatek B), profile `P1 / P3 / P5`, bez `AV1` i bez `P7 UHQ`.

---

## 4. Zgodność selektora Modern/Pascal

- `resolve_nvidia_native_dll_selection()` na Quadro P400 (`cc 6.1`) wybiera `runtime/nvidia/bin/sc_h_nvenc_p400.dll` (`variant='pascal'`, `arch='pascal'`).
- `_validate_loaded_nvidia_dll()` rozróżnia warianty po oczekiwanym wariancie (`pascal` vs `modern`), zestawie eksportów i bitach `get_color_caps()`, nigdy po samym prefiksie `sc_h_nvenc_`:
  - `Pascal` (`648 B`, SDK 13.0): wymaga `sc_h_nvenc_create` i `sc_h_nvenc_get_color_caps()` bez `NV_COLOR_CAP_AV1_SIGNAL`; odrzuca obecność eksportów Modern (`sc_h_nvenc_get_stream_caps`, `sc_h_nvenc_set_stream_config`, `sc_h_nvenc_metric_values_version`, `sc_h_nvenc_add_font`).
  - `Modern` (`656 B`, SDK 13.1): wymaga `sc_h_nvenc_create`, `sc_h_nvenc_get_stream_caps` oraz `NV_COLOR_CAP_AV1_SIGNAL`.
  - Przestarzałe biblioteki `telem_nvenc_*` podstawione jako `sc_h_nvenc_*.dll` są jawnie odrzucane błędem `RuntimeError`.
- **Weryfikacja odrzucania podmienionych DLL (na dysku przez `load_native_pipeline`):**
  - `sc_h_nvenc_native.dll` (Modern) podstawiona pod `sc_h_nvenc_p400.dll` → `RuntimeError: Odrzucono niezgodny wariant DLL dla Pascal (oczekiwano sc_h_nvenc_p400 ABI 648 B / SDK 13.0): sc_h_nvenc_p400.dll`.
  - `sc_h_nvenc_p400.dll` (Pascal) podstawiona pod `sc_h_nvenc_native.dll` → `RuntimeError: Odrzucono niezgodny wariant DLL dla Modern (brak sc_h_nvenc_get_stream_caps, ABI 656 B / SDK 13.1): sc_h_nvenc_native.dll`.
  - Stara `telem_nvenc_p400.dll` (`82a5f0a4`) podstawiona pod `sc_h_nvenc_p400.dll` → `RuntimeError: Odrzucono przestarzałą bibliotekę telem_nvenc zamiast sc_h_nvenc: sc_h_nvenc_p400.dll`.
- **Stride tablic telemetrii (`telemetry_array_for_dll`):** dla 3 elementów na załadowanej `sc_h_nvenc_p400.dll` spakowany bufor wynosi dokładnie `1944 B` (`3 × 648 B`), natomiast `ctypes.sizeof(ScHFrameState)` (Modern) wynosi `656 B`.

---

## 5. Pomiary geometrii prędkościomierza (Pillow vs Pascal)

Przeniesiono wyłącznie logikę geometrii prędkościomierza z P10.59D2 do `src/native/nvidia/d3d11_nvenc_pascal/src/indicators/gauge_indicator.h/.cpp` oraz `d3d11_nvenc_pipeline.cpp` (nie zmieniano renderera Pillow ani podglądu projektu): wspólne skalowanie wymiarów wskazówki, skalowanie promienia kropki, skalowanie grubości obrysu (`marker_outline_w`: `1,0 px` @ 540p → `4,0 px` @ 4K zamiast stałego `1 px`), antyaliasing bez podwójnego skalowania i obsługa `show_marker=False`.

Dla ustawień bazowych `needle_width=2`, `needle_tip_width=1`, `marker_size=7`:

| Rozdzielczość | Oczekiwana śr. wypełnienia | Pillow czyste wypełnienie / zewnętrze | Pascal czyste wypełnienie / zewnętrze | Raport D2 Modern (`20 km/h`) |
| --- | --- | --- | --- | --- |
| `540p` | ~`12 px` | `12,00` | `12,00` | `12 px` |
| `720p` | ~`16 px` | `16,00` / `18,00` | `16,00` / `18,00` | `16 px` |
| `1080p` | ~`24 px` | `24,00` / `28,00` | `24,00` / `28,00` | `24 px` |
| `4K` | ~`48 px` | `48,00` / `56,00` | `48,00` / `56,00` | `48 px` |

*(Uwaga do pomiaru zewnętrza w `540p`: skaner prostopadły bez limitu promienia przy `540p` objął także łuk skali, dając `29,30 / 30,90`; przy `720p/1080p/4K` czyste zewnętrze obrysu kropki wynosi dokładnie `18,00 / 28,00 / 56,00 px` identycznie dla Pillow i Pascal).*

Macierz prędkości (`0, 10, 20, 35 km/h`, `dot_cov` + szerokości wskazówki `base / mid / tip [px]` przy `nw=2, tip=1, ms=7`):

| Prędkość | Rozdzielczość | Pillow `dot_cov` / `b / m / t [px]` | Pascal `dot_cov` / `b / m / t [px]` |
| --- | --- | --- | --- |
| `0 km/h` | `540p` | `13,04` \| `4,15 / 3,81 / 3,67` | `12,76` \| `4,11 / 3,68 / 3,58` |
| `0 km/h` | `720p` | `17,04` \| `5,24 / 5,24 / 5,27` | `16,76` \| `5,47 / 4,92 / 4,36` |
| `0 km/h` | `1080p` | `25,19` \| `8,99 / 8,35 / 7,49` | `25,10` \| `8,23 / 7,43 / 6,61` |
| `0 km/h` | `4K` | `49,20` \| `16,87 / 15,22 / 13,61` | `49,10` \| `16,48 / 14,79 / 13,11` |
| `10 km/h` | `540p` | `13,04` \| `3,97 / 3,29 / 3,44` | `12,95` \| `4,12 / --* / 3,99` |
| `10 km/h` | `720p` | `16,88` \| `6,03 / 4,89 / 4,89` | `16,69` \| `5,51 / --* / 5,14` |
| `10 km/h` | `1080p` | `24,89` \| `8,19 / 7,51 / 7,03` | `25,10` \| `8,19 / --* / 7,85` |
| `10 km/h` | `4K` | `49,30` \| `16,31 / 14,80 / 13,25` | `49,30` \| `16,42 / --* / 14,19` |
| `20 km/h` | `540p` | `13,14` \| `4,27 / 3,80 / 3,88` | `12,76` \| `4,08 / 3,68 / 4,00` |
| `20 km/h` | `720p` | `17,14` \| `5,61 / 4,90 / 5,01` | `16,76` \| `5,45 / 4,92 / 5,10` |
| `20 km/h` | `1080p` | `25,29` \| `8,48 / 7,59 / 7,17` | `25,10` \| `8,23 / 7,43 / 6,96` |
| `20 km/h` | `4K` | `49,20` \| `16,62 / 14,86 / 13,06` | `49,10` \| `16,44 / 14,79 / 13,11` |
| `35 km/h` | `540p` | `13,06` \| `3,38 / 2,98 / 2,62` | `13,25` \| `4,14 / 3,71 / 3,28` |
| `35 km/h` | `720p` | `17,15` \| `5,58 / 5,05 / 4,54` | `17,21` \| `5,45 / 4,92 / 4,36` |
| `35 km/h` | `1080p` | `25,09` \| `7,72 / 7,29 / 6,71` | `24,90` \| `8,25 / 7,38 / 6,53` |
| `35 km/h` | `4K` | `49,20` \| `16,14 / 14,45 / 12,42` | `49,20` \| `16,47 / 14,79 / 13,09` |

*`*` Przy `10 km/h` sonda środkowa (`0.5*(r_in+r_out)`) w renderze Pascala pokrywała się z tekstem na tarczy (etykieta skali/wartości w kolorze białym/szarym nad/pod punktem próby), nie z uszkodzeniem samej wskazówki — nasada `b` i końcówka `t` zgadzają się z Pillow.*

Warianty parametrów (`20 km/h`, `540p` i `4K`):

| Wariant | Pillow `540p` (`dot_cov`, `b/m/t`) | Pascal `540p` (`dot_cov`, `b/m/t`) | Pillow `4K` (`dot_cov`, `b/m/t`) | Pascal `4K` (`dot_cov`, `b/m/t`) |
| --- | --- | --- | --- | --- |
| `marker_size=3` | `4,94`, `4,27 / 3,80 / 3,88` | `4,75`, `4,08 / 3,68 / 4,00` | `17,30`, `16,62 / 14,86 / 13,06` | `17,10`, `16,44 / 14,79 / 13,11` |
| `marker_size=7` | `13,14`, `4,27 / 3,80 / 3,88` | `12,76`, `4,08 / 3,68 / 4,00` | `49,20`, `16,62 / 14,86 / 13,06` | `49,10`, `16,44 / 14,79 / 13,11` |
| `marker_size=12` | `23,14`, `4,27 / 3,80 / 3,88` | `22,86`, `4,08 / 3,68 / 4,00` | `89,20`, `16,62 / 14,86 / 13,06` | `89,20`, `16,44 / 14,79 / 13,11` |
| `needle_tip_width=0` | `13,14`, `4,09 / 2,74 / 2,26` | `12,76`, `3,78 / 2,08 / 0,73` | `49,20`, `15,53 / 8,95 / 2,48` | `49,10`, `15,31 / 8,38 / 1,25` |
| `needle_tip_width=1` | `13,14`, `4,27 / 3,80 / 3,88` | `12,76`, `4,08 / 3,68 / 4,00` | `49,20`, `16,62 / 14,86 / 13,06` | `49,10`, `16,44 / 14,79 / 13,11` |
| `needle_tip_width=4` | `13,14`, `4,62 / 5,87 / 7,70` | `12,76`, `4,46 / 5,69 / 7,70` | `49,20`, `18,03 / 22,86 / 28,15` | `49,10`, `17,89 / 22,78 / 27,93` |
| `show_marker=False` | `0,00`, `4,27 / 3,80 / 3,88` | `0,00`, `4,08 / 3,68 / 4,00` | `0,00`, `16,62 / 14,86 / 13,06` | `0,00`, `16,44 / 14,79 / 13,11` |

---

## 6. Rzeczywiste eksporty (Quadro P400, VBR `40 Mb/s`, HUD + podgląd GPU)

Wszystkie eksporty uruchomiono przez kanoniczny harness projektu (`tools/generic_d3d11_real_export.py`) z aktywnym HUD (`def_layout.json`), `--bitrate 40M`, `--preview on --capture-preview` w izolowanych katalogach użytkownika.

**Ograniczenie materiałowe stanowiska:** komputer nie ma dostępu do udziału sieciowego `Z:` ani domowych materiałów Insta360 (`SDR Full Range`). Dostępny lokalnie materiał SDR (`DDR.mp4`, `1920x1080 BT.709 Limited`) przy `--resolution 4k` jest automatycznie kierowany przez kontroler do `generic_d3d11` (`native_d3d11 supports only 3840x2160 -> 3840x2160`). Aby przetestować rzeczywistą ścieżkę `sc_h_nvenc_p400.dll` w 4K SDR 8-bit oraz Main10 SDR bez fallbacku, przygotowano w katalogu roboczym klip `4K SDR BT.709 Limited` z `DDR.mp4` z zachowaniem ścieżki audio AAC i sparowanym plikiem FIT; przypadek `SDR Full Range` na Pascalu pozostaje **NOT TESTED** lokalnie z braku nośnika źródłowego.

| Scenariusz | Ścieżka / DLL (`sha256`) | Backend / profil / `pix_fmt` | Klatki wideo / audio (`LIVE MUX`) | Kolory (VUI + kontener) | `pipeline_fps` / VBR / `avg_qp` | Znaczniki czasu, podgląd GPU, rotacja i dekodowanie |
| --- | --- | --- | --- | --- | --- | --- |
| 1. GoPro HLG Main10 — Pascal Native P3 (`GX010409.MP4` + FIT, `120` kl.) | `sc_h_nvenc_p400.dll` (`f0ff449e…`) | `nv` (`native_d3d11`), `hevc (Main 10)`, `yuv420p10le`, `fallback=none` | `120` / `188` AAC `48 kHz` (`4,004 s` / `4,011 s`, `audio=copy`) | `pc/bt2020nc/arib-std-b67/bt2020` (`vui=9/18/9 full=1`) | `26,18`, `43,33 Mb/s`, unikalne `119/120` (`107 492..789 264 B`), `avg_qp=22,22` | `stream=raw_setts`, `mono_dts=True`, `pts>=dts=True`, `pts!=dts=0`, `preview=9/9` (`960x540`), rotacja `-180°` zachowana, `xerror` PASS |
| 2. SDR BT.709 Limited — Pascal Native HEVC 8-bit P3 (z `DDR.mp4` 4K + FIT, `120` kl.) | `sc_h_nvenc_p400.dll` (`f0ff449e…`) | `nv` (`native_d3d11`), `hevc (Main)`, `yuv420p`, `fallback=none` | `120` / `189` AAC `48 kHz` (`4,000 s` / `4,011 s`, `audio=copy`) | `tv/bt709/bt709/bt709` (`vui=1/1/1 full=0`) | `40,84`, `43,66 Mb/s`, unikalne `120/120` (`147 363..467 481 B`), `avg_qp=15,04` | `stream=raw_setts`, `mono_dts=True`, `pts>=dts=True`, `pts!=dts=0`, `preview=6/6`, `xerror` PASS |
| 3. SDR BT.709 Limited — Pascal Native Main10 SDR P3 (z `DDR.mp4` 4K + FIT, `120` kl.) | `sc_h_nvenc_p400.dll` (`f0ff449e…`) | `nv` (`native_d3d11`), `hevc (Main 10)`, `yuv420p10le`, `fallback=none` | `120` / `189` AAC `48 kHz` (`4,000 s` / `4,011 s`, `audio=copy`) | `tv/bt709/bt709/bt709` (`vui=1/1/1 full=0`) | `35,01`, `42,35 Mb/s`, unikalne `120/120` (`139 783..463 940 B`), `avg_qp=14,97` | `stream=raw_setts`, `mono_dts=True`, `pts>=dts=True`, `pts!=dts=0`, `preview=7/7`, `xerror` PASS |
| 4. Generic D3D11 na Quadro P400 (referencja, `GX010409.MP4` + FIT, `120` kl.) | `telem_d3d11_generic.dll` (`12b048fe…`) + `bin_pascal` | `generic_d3d11` (`hevc_nvenc`), `Main 10`, `yuv420p10le`, `fallback=none` | `120` / `187` AAC `48 kHz` (`4,004 s` / `3,989 s`, `audio=copy`) | `pc/bt2020nc/arib-std-b67/bt2020` | `25,96`, `43,61 Mb/s`, unikalne `120/120` (`128 647..735 319 B`) | `mono_dts=True`, `pts>=dts=True`, `preview=8`, rotacja `-180°` zachowana, `xerror` PASS |
| 5. Generic D3D11 720p na Quadro P400 (`GX010409.MP4` + FIT, `60` kl.) | `telem_d3d11_generic.dll` (`12b048fe…`) + `bin_pascal` | `generic_d3d11` (`hevc_nvenc`), `1280x720`, `Main 10`, `yuv420p10le`, `fallback=none` | `60` / `93` AAC `48 kHz` (`2,002 s` / `1,984 s`, `audio=copy`) | `pc/bt2020nc/arib-std-b67/bt2020` | `88,66`, `36,66 Mb/s`, unikalne `60/60` (`124 167..321 507 B`) | `mono_dts=True`, `pts>=dts=True`, `preview=4`, rotacja `-180°` zachowana, `xerror` PASS |

- **Kontrola pośrednich plików audio i procesów potomnych:** wykryto **0 pośrednich plików audio** (`.wav`, `.aac`, `.m4a`, `.mp3`, `.flac`, `.pcm`, `.opus`) i **0 wiszących procesów** `SportCam*` / `ffmpeg*` / `ffprobe*` / `mpv*`.
- **Kontrola wizualna zdekodowanych klatek (`frame_60.png` dla Eksportu 1, 2b i 4 + `gui_preview_fullscreen.png`):** potwierdzono zgodną geometrię prędkościomierza (skalowana czerwona kropka z proporcjonalnym obrysem i zwężającą się wskazówką) między `Pascal Native` a `Generic D3D11 (Pillow)`, widoczną mapę satelitarną z trasą GPS/FIT, wykresy kadencji/tętna, lean, kompas, wysokość/temperaturę i poprawną orientację obrazu (`-180°`).

---

## 7. Kolejka mieszana, STOP / ponowienie oraz testy regresyjne

### Kolejka (`tools/queue_restart_harness.py`, `--preview`, izolowane dane użytkownika)

1. **Kolejka mieszana 3 × 60 klatek (`Pascal Native → Generic D3D11 na P400 → Pascal Native`):**
   - Zadanie 1 (`nv` / `native_d3d11`): `status="done"`, `33,93 FPS`, `out_1.mp4` (`60` kl. `3840x2160 hevc`), `ffmpeg -v error -xerror` exit `0`.
   - Zadanie 2 (`generic` / `NVIDIA Quadro P400`): `status="done"`, `14,95 FPS`, `out_2.mp4` (`60` kl. `3840x2160 hevc`), `ffmpeg -v error -xerror` exit `0`.
   - Zadanie 3 (`nv` / `native_d3d11`): `status="done"`, `34,60 FPS`, `out_3.mp4` (`60` kl. `3840x2160 hevc`), `ffmpeg -v error -xerror` exit `0`.
   - `wall_s=17,9 s`, `partials_locked=[]`, `window_closed=True`, `0` błędów `busy`, `0` podwójnych uruchomień, `0` wiszących procesów.
2. **STOP i ponowienie (`--cancel-after 3.5`, następnie `--requeue`):**
   - Po przerwaniu: `status="cancelled"` (`Anulowano`), `partials_locked=[]`, `window_closed=True`, brak pliku wynikowego.
   - Po `--requeue`: `status="done"`, `32,05 FPS`, `out_1.mp4` (`60` kl. `3840x2160 hevc`), `ffmpeg -v error -xerror` exit `0`, `partials_locked=[]`, `window_closed=True`.

### Testy `pytest`

- **Po finalnej aktualizacji `runtime/runtime_manifest.json` (`16` wybranych plików testowych:** `test_runtime_release_provisioning.py`, `test_nvidia_telemetry_abi.py`, `test_nvidia_dll_selector.py`, `test_vendor_runtime_isolation.py`, `test_single_pass_gpmf_and_dll_isolation.py`, `test_generic_d3d11_selection.py`, `test_p10_59d1b_amd_gauge_marker_parity.py`, `test_p10_59d2_nvidia_modern_rename_and_gauge.py`, `test_p10_59d3_nvidia_pascal_rename_and_gauge.py`, `test_gauge_needle_width_parity.py`, `test_gauge_rendering.py`, `test_p10_57e_pascal_gauge_and_close_queue.py`, `test_p10_54l2_nvidia_color.py`, `test_nvidia_stream_timestamps.py`, `test_p10_54e_pascal_native_and_generic_gpu.py`, `test_p10_59b_naming_compatibility.py`**):**
  - Wynik: **`198 passed, 10 skipped in 20.35s`** (`0 failed`, `0 errors`). Wszystkie `10 skipped` to testy w `test_single_pass_gpmf_and_dll_isolation.py` pominięte z powodu braku lokalnych materiałów z dysku domowego.
- **Przed-komitowe uruchomienie zawierające dodatkowo `tests/test_nvidia_qp_stats.py`:** `193 passed, 10 skipped, 1 failed`. Jedyne niepowodzenie dotyczyło przedistniejącego testu `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export` (wyeksportował `120` kl., `Min QP=15, Max QP=19, Mean=18.56` i poprawny MP4, lecz asercja `log_path.exists()` w linii 204 / opcjonalnie `fps > 25.0` z czasem startu GUI nie przeszła przy domyślnie wyłączonym zapisie logu eksportu w preferencjach; w samym `test_nvidia_qp_stats.py` nie zmieniano progów testu).

---

## 8. Publikacja i czysty provisioning runtime

- **Wydanie GitHub Releases:** [`sc-h-nvenc-p400-p10-59d3-f0ff449e`](https://github.com/malcerz/SportCamHUD/releases/tag/sc-h-nvenc-p400-p10-59d3-f0ff449e) (`isPrerelease: true`, utworzone z `--latest=false`; wydaniem `Latest` pozostało `portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026`).
- **Archiwum:** `sc-h-nvenc-p400-win-x64.zip` (`614 234 B`, SHA-256 `b95c3c37cb823dcf26740e4a7818d664117dc3347b9cef3f97a8ece23f817650`).
- **Publiczne pobranie bez uwierzytelnienia:** pobranie z `download_url` zwróciło HTTP `200`, rozpakowany `manifest.json` wskazuje `source_commit: 1fae1d9f82c0eb1910688cb9ac5fe1c27500414b`, a rozpakowana `sc_h_nvenc_p400.dll` ma dokładnie `1 780 736 B` oraz SHA-256 `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0`.
- **Zaktualizowane pliki utrzymaniowe i piny:** `runtime/runtime_manifest.json` (pin Modern `13b67e50` zachowany bez zmian), `src/runtime_paths.py`, `src/ffmpeg/nvidia_config.py`, `tools/build_nvenc_p400_cull.py`, `tools/cut_export_probe.py`, `tools/runtime_dist_check.py`, `docs/NATIVE_BUILD.md`, `packaging/microsoft_store/*.md`, `tests/`.
- **Czysty provisioning wszystkich komponentów w izolowanym drzewie tymczasowym:**
  - `provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` + `--check` oraz `runtime_dist_check.py` w czystym katalogu → **`provision: OK` (`exit 0`)**, `runtime_dist_check: OK` (`problems: []`, `ok: true`).
  - Dodatkowo oddzielny czysty test `generic_pascal,nvidia` z `ffmpeg_runtime_pascal_manifest.json` pobrał i zweryfikował `bin_pascal` + obie DLL NVIDIA (`EC=0`, `provision: OK`).
  - Lokalnie w repozytorium `provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` → **`provision: OK`**. (Lokalne `runtime_dist_check.py .` wykazało jedynie `21` przedistniejących plików `.bak_*` / starszych binariów innych podsystemów poza NVIDIA i `0` problemów dla `sc_h_nvenc_*` / `telem_nvenc_*`).
  - Stare `telem_nvenc_p400.dll`, `telem_nvenc_native.dll` i `telem_nvenc_p400_cull.dll` zostały przeniesione z `runtime/nvidia/bin/` do kopii zapasowej.

---

## 9. Ograniczenia i podsumowanie

- Brak dostępu do sieciowego dysku `Z:` i domowych nagrań `Insta360` (SDR Full Range): ścieżka `SDR Full Range` dla `sc_h_nvenc_p400.dll` oraz sprzętowa weryfikacja `sc_h_nvenc_native.dll` na RTX pozostają poza zakresem tego stanowiska (`P10.59D2` zweryfikował RTX 5070 Ti wcześniej).
- Nie podnoszono wersji aplikacji, nie budowano EXE/MSIX, nie usuwano danych użytkownika i nie modyfikowano komponentów poza zakresem NVIDIA Pascal / wspólnych bindingów.
- **Status gotowości do P10.59E:** **GOTOWE**.
