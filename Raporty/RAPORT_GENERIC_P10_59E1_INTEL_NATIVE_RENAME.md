# SportCamHUD — P10.59E1: migracja Intel Native do `SC_H` (analiza, przygotowanie i wstrzymanie przebudowy)

- **Data:** 2026-12-09
- **Katalog:** `<REPO_ROOT>`
- **Gałąź:** `main`
- **Stan początkowy (`HEAD` przed zadaniem):** `47728346aa53dff77d6169e684dd3664685c0f4e`
- **Stan końcowy (`main` po fast-forward, bez nowych commitów):** `3aa0851ceddd7a18b3d91d831b4d77cbbc9a3f37`
- **Stanowisko:** Windows, Intel Core i7-1265U / `Intel(R) Iris(R) Xe Graphics` (sterownik `32.0.101.7085`), Python `3.14.8` (`py -3.14`)
- **Status końcowy:** **HOLD / PARTIAL (analiza i przygotowanie wykonane; przebudowa produkcyjna wstrzymana przed decyzją ws. FFmpeg / P10.58B LGPL)**
- **Gotowość do P10.59E2:** **NIE (wstrzymane do decyzji użytkownika ws. docelowego runtime FFmpeg i ukończenia przebudowy/publikacji P10.59E1)**

---

## 1. Docelowy runtime FFmpeg i powód wstrzymania przebudowy produkcyjnej

Zgodnie z punktem 1 zlecenia (*„Przed przebudową ustal docelowy runtime FFmpeg na podstawie zakończonego P10.58B i decyzji użytkownika. Nie wdrażaj samodzielnie zmian licencyjnych. Jeżeli decyzja nie została podjęta, wykonaj analizę i przygotowanie, ale wstrzymaj przebudowę produkcyjną.”*) sprawdzono stan prac P10.58B oraz bieżący runtime:

1. **Brak zakończonego P10.58B (LGPL):**
   - W katalogu `<REPORTS_DIR>`, na gałęzi `origin/reports` (`ac8a951..e0c8fd1`), w gałęziach/tagach repozytorium (`malcerz/SportCamHUD`) oraz w GitHub Releases nie ma raportu `P10.58B`, commitu ani opublikowanych bibliotek FFmpeg LGPL.
   - Wcześniejsze raporty (`P10.59A`, `P10.59C`, `P10.59D1`, `P10.59D3`) wskazują P10.58B jako odrębny, niezakończony eksperyment i wprost zalecają zsynchronizowanie przebudowy `telem_intel_native.dll` oraz `telem_d3d11_generic.dll` z migracją LGPL z P10.58B.
2. **Bieżący runtime FFmpeg w manifeście (`3aa0851`):**
   - `runtime/runtime_manifest.json` i `runtime/generic/ffmpeg_runtime_manifest.json` nadal wskazują `runtime-p10-48` (`ffmpeg.exe` `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133`, `ffprobe.exe` `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3`) oraz współdzielone biblioteki `FFmpeg 9.0.1 full_build-shared`:
     - `avcodec-63.dll`: `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` (`97 830 912 B`)
     - `avformat-63.dll`: `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` (`20 256 256 B`)
     - `avutil-61.dll`: `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` (`3 160 576 B`)
     - `swresample-7.dll`: `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` (`486 912 B`)
     - `swscale-10.dll`: `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964` (`2 421 760 B`)
   - Bezpośrednie wywołanie `avutil_license()` z `runtime/generic/bin/avutil-61.dll` zwróciło: **`GPL version 3 or later`**.
   - Inspekcja tabeli importów PE bieżącej `runtime/intel/bin/telem_intel_native.dll` (`pefile`) potwierdziła bezpośrednie importy z `avformat-63.dll` (4 symbole), `avcodec-63.dll` (11 symboli) oraz `avutil-61.dll` (9 symboli).
3. **Wniosek i decyzja wymagana od użytkownika:**
   - Docelowy runtime FFmpeg dla przebudowy `sc_h_intel_native.dll` nie został jeszcze dostarczony przez P10.58B ani zatwierdzony przez użytkownika.
   - Zgodnie z instrukcją wykonano pełne przygotowanie i analizę techniczną, **wstrzymując** przebudowę produkcyjną, publikację wydania runtime, aktualizację `runtime_manifest.json` oraz commit/push na `main` do czasu decyzji użytkownika:
     - **Opcja A:** najpierw zakończyć i opublikować P10.58B (FFmpeg LGPL), a następnie wykonać jedną produkcyjną przebudowę `sc_h_intel_native.dll` w P10.59E1 przeciw docelowym bibliotekom LGPL;
     - **Opcja B:** świadomie zatwierdzić tymczasową przebudowę `sc_h_intel_native.dll` przeciw obecnemu runtime `FFmpeg 9.0.1 full_build-shared` (`runtime-p10-48`, GPLv3) bez zmian licencyjnych, z perspektywą ponownej przebudowy po P10.58B.

---

## 2. Przygotowanie, backup i synchronizacja runtime

- **Kopia zapasowa:** `<BACKUP_DIR>`
  - Zabezpieczono: `%APPDATA%\SportCamHUD` (`app_preferences.json` `58501624...`, `export_queue.json` `341d05da...`, `qp_analysis/`), `%LOCALAPPDATA%\SportCamHUD\session`, `def_layout.json` (`75f40d266c3e09b79386ceb260100d3ad6a044cc7ebe2c4d8ee7bdb3af419ff3`), `presets/`, migawkę `git_status_before.txt` / `git_head_before.txt` oraz 7 dotychczasowych bibliotek `runtime/`.
- **Synchronizacja Git:**
  - `git fetch origin`
  - `git merge --ff-only origin/main` (`4772834` → `3aa0851ceddd7a18b3d91d831b4d77cbbc9a3f37`), bez `git reset --hard` i bez `git clean`.
  - Drzewo robocze zachowało wyłącznie wcześniejsze nieśledzone artefakty w `Raporty/`, bez żadnych modyfikacji plików śledzonych.
- **Synchronizacja runtime wg manifestu:**
  - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` oraz `--check` → **`provision: OK`** (opcjonalne `libwinpthread-1.dll`, `avdevice-63.dll`, `avfilter-12.dll` mają `required: false`).
  - Zweryfikowane sumy kontrolne aktywnych 7 bibliotek w `runtime/`:
    - `runtime/amd/bin/sc_h_amd_native.dll`: `976dbb90`
    - `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd`: `b22f539d`
    - `runtime/generic/bin/sc_h_trackup_rotate.dll`: `9a521957`
    - `runtime/nvidia/bin/sc_h_nvenc_native.dll`: `13b67e50`
    - `runtime/nvidia/bin/sc_h_nvenc_p400.dll`: `f0ff449e`
    - `runtime/intel/bin/telem_intel_native.dll`: `7cc71ac2`
    - `runtime/generic/bin/telem_d3d11_generic.dll`: `12b048fe`

---

## 3. Tabela planowanych zmian nazw (analiza pełnego zakresu, niewdrożona)

Słowa `telemetry` / `telemetria`, komponenty zewnętrzne (`FFmpeg`, `oneVPL`, `telemetry_parser`) oraz warstwa kompatybilności potrzebna Generic D3D11 pozostają bez zmian.

| Kategoria | Obecna nazwa | Docelowa nazwa (`SC_H`) | Główne pliki / zakres |
| --- | --- | --- | --- |
| Biblioteka DLL Intel Native | `telem_intel_native.dll` | `sc_h_intel_native.dll` | `runtime/intel/bin/`, `runtime_manifest.json`, `src/runtime_paths.py`, `src/ffmpeg/intel_color.py`, `src/ffmpeg/intel_native_exporter.py`, `tools/build_intel_native.py`, `tools/intel_native_build_pins.json`, `tools/build_portable_release.py`, `tools/runtime_dist_check.py`, `packaging/microsoft_store/*.md`, `tests/` |
| Kanoniczne źródło C | `src/native/intel/d3d11_intel_pipeline/telem_intel_native.c` | `src/native/intel/d3d11_intel_pipeline/sc_h_intel_native.c` | `git mv`, `tools/intel_native_build_pins.json`, `build_native_intel.py`, `tests/` |
| Archiwum dystrybucji runtime | `sportcamhud-runtime-intel-native-win-x64.zip` | `sc-h-intel-native-win-x64.zip` | GitHub Releases (`make_latest=false`), `runtime_manifest.json`, narzędzia pakowania |
| Helper zmiennych środowiskowych w C | Bezpośrednie `getenv("TELEM_INTEL_*")` (18 wywołań / 14 unikalnych nazw) | `sc_h_intel_env("SC_H_INTEL_*", "TELEM_INTEL_*")` w `sc_h_intel_env.h` (`GetEnvironmentVariableA`, priorytet `SC_H_*` > `TELEM_*` > domyślna) | `sc_h_intel_native.c`: `DECODER_THREADS`, `DUAL_DEVICE`, `VP_RING_DEPTH`, `HUD_STAGED_RING`, `CONTENTION_INSTRUMENTATION`, `TARGET_USAGE`, `FORCE_SERIAL_7D`, `MFX_ASYNC_DEPTH`, `APP_DRAIN_WATERMARK`, `LATE_DRAIN`, `DIRECT_VP_SURFACE`, `HEVC_HW_DECODE`, `DISABLE_STAGING_RING`, `TOPOLOGY`, `SHARED_RING_SLOTS` |
| Named pipe LIVE MUX Intel | `\\.\pipe\telem_intel_live_<pid>_<ts>` | `\\.\pipe\sc_h_intel_live_<pid>_<ts>` | `src/ffmpeg/intel_native_exporter.py` |
| Pozostałe `TELEM_*` w Pythonie / narzędziach / testach Intel | `TELEM_INTEL_*` (komentarze, logi, skrypty narzędziowe, asercje testowe) | `SC_H_INTEL_*` (przez `src/sc_h_env.py`, z zachowaniem kompatybilności `TELEM_*`) | `src/ffmpeg/intel_config.py`, `src/ffmpeg/intel_native_exporter.py`, `src/ffmpeg/streaming.py`, `tools/*intel*`, `tests/test_intel_*` |

---

## 4. Zgodność ABI i weryfikacja kompilacji bazowej

- **Eksporty PE (`telem_intel_native.dll` `7cc71ac2`):** potwierdzono dokładnie **38 eksportów** (`9` × `intel_d3d11_*`, `28` × `intel_native_*`, `1` × `intel_preview_*`). Żaden eksport nie zawiera przedrostka `telem`, więc wszystkie 38 nazw pozostają bez zmian.
- **Zgodność ABI kolorów i struktur:** `intel_native_get_color_caps() == 0xFF`; struktury `IntelColorConfig`, `IntelColorInfo`, `IntelNativePipelineStats`, `IntelStageTiming`, `IntelCapabilityInfo`, `IntelEncoderInfo` pozostają z identycznymi rozmiarami, offsetami i konwencjami wywołania.
- **Konfiguracja kompilacji i test reprodukcyjny bazy (`tools/build_intel_native.py --verify`):**
  - Toolchain: `LLVM-MinGW 20261006 ucrt-x86_64`, `clang version 23.1.3`
  - Nagłówki oneVPL: `libvpl` commit `674d015bcb294bc39fa276e99a652ea045423e82` (`api_tree_sha256 = 3b343cb3...`)
  - Nagłówki FFmpeg: `third_party/ffmpeg-headers/include` (`commit e9b3c55f`, `tree_sha256 = ae57b0d5...`)
  - Importowane DLL FFmpeg: `avformat-63.dll` (`8c061578`), `avcodec-63.dll` (`f958e8ae`), `avutil-61.dll` (`e2894564`)
  - Wynik próby reprodukcyjnej bazy w katalogu tymczasowym (`scratch/p10_59e1_verify_baseline`, następnie usunięty): **`MATCH`** (`7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9`, `281 600 B`, `problems: []`).
- **Pełny SHA-256 nowej `sc_h_intel_native.dll`:** **BRAK — przebudowa wstrzymana**.

---

## 5. Zgodność prędkościomierza (potwierdzenie)

Analiza kodu wykazała, że Intel Native (`src/ffmpeg/intel_native_exporter.py` → `src/ffmpeg/worker_cache.py` → `src/overlay_renderer.py` → `src/indicators/compositor.py` → `src/indicators/gauge.py::_render_gauge_indicator`) **korzysta już bezpośrednio z poprawionego w P10.59D1b wspólnego renderera Pillow/OpenCV** (`resolve_gauge_marker_radius_px()`, `resolve_gauge_marker_outline_px()`, `resolve_gauge_needle_render_widths_px()`). HUD renderowany jest w Pythonie na rastrze `2560×1440` (`intel_native_exporter_overlay_size()`, `min_dim = 1440`), a następnie skalowany sprzętowo przez D3D11 VideoProcessor / shader SDR do rozdzielczości docelowej (`1.5×` dla 4K, `0.75×` dla 1080p, `0.5×` dla 720p).

Bezpośrednie pomiary wspólnego renderera (`def_layout.json` → `speed_text`, `max_val=35`, `auto_scale=False`, prędkość `20 km/h`):

| Rozdzielczość / raster (`min_dim`) | Kafelek | Promień / obrys (`mr` / `mo`) | Średnica wypełnienia / zewn. (`px`, `%` kafelka) | Szerokość wskazówki `b / m / t` (`px`) |
| --- | --- | --- | --- | --- |
| Podgląd `960×540` (`540`) | `194×194` | `7` / `1` px | `12 px` (`6.19%`) / `14 px` | `4.27 / 3.80 / 3.88` |
| Eksport `1280×720` (`720`) | `259×259` | `9` / `1` px | `16 px` (`6.18%`) / `18 px` | `5.61 / 4.90 / 5.01` |
| Eksport `1920×1080` (`1080`) | `388×388` | `14` / `2` px | `24 px` (`6.19%`) / `28 px` | `8.48 / 7.59 / 7.17` |
| Raster Intel HUD `2560×1440` (`1440`) | `518×518` | `19` / `3` px | `32 px` (`6.18%`) / `38 px` | `10.93 / 10.06 / 8.83` |
| Eksport `3840×2160` (`2160`) | `777×777` | `28` / `4` px | `48 px` (`6.18%`) / `56 px` | `16.62 / 14.86 / 13.06` |

Warianty parametrów przy `20 km/h` (`540p` / `1440p` raster Intel HUD / `4K`):
- `marker_size=3`: wypełnienie `4` / `10` / `16 px` (`2.06%` / `1.93%` / `2.06%`)
- `marker_size=7`: wypełnienie `12` / `32` / `48 px` (`6.19%` / `6.18%` / `6.18%`)
- `marker_size=12`: wypełnienie `22` / `58` / `88 px` (`11.34%` / `11.20%` / `11.33%`)
- `needle_tip_width=0`: `4.09 / 2.74 / 2.26 px` (`540p`), `10.51 / 6.35 / 2.11 px` (`1440p`), `15.53 / 8.95 / 2.48 px` (`4K`)
- `needle_tip_width=4`: `4.62 / 5.87 / 7.70 px` (`540p`), `12.09 / 15.22 / 19.25 px` (`1440p`), `18.03 / 22.86 / 28.15 px` (`4K`)
- `show_marker=False`: wypełnienie `0 px` i obrys `0 px` we wszystkich rozdzielczościach.

---

## 6. Testy bazowe, stan stanowiska Iris Xe i testy wstrzymane

- **Sonda możliwości sprzętowych (`query_intel_capabilities()`):**
  - `H264_AVAILABLE=True` (`H264_8BIT=True`), `HEVC_AVAILABLE=True` (`HEVC_8BIT=True`, `HEVC_10BIT=True`), `AV1_AVAILABLE=False` (`AV1_10BIT=False`).
  - `<SMB_MEDIA_INSTA360>` dostępny (`True`); `<SMB_MEDIA_GOPRO>` niedostępny (`False`) w bieżącym mapowaniu sieciowym.
- **Testy bazowe `pytest` na `3aa0851`:**
  1. Zestaw 8 plików (`test_p10_59d1b_amd_gauge_marker_parity.py`, `test_gauge_needle_width_parity.py`, `test_gauge_rendering.py`, `test_p10_58g_intel_sdr.py`, `test_intel_native_distribution.py`, `test_intel_native_resolution.py`, `test_intel_preview_color.py`, `test_p10_59b_naming_compatibility.py`): **`108 passed` (`13.99s`)**.
  2. Zestaw 25 plików Intel ABI / kolory / kolejka / routing / provisioning (`test_intel_native_1a..8c`, `test_intel_native_distribution`, `test_intel_native_resolution`, `test_intel_preview_color`, `test_intel_codec_capability_filter`, `test_intel_queue_native_fallback_hwdownload`, `test_p10_58g_intel_sdr`, `test_p10_58g2_queue_cut_shutdown`, `test_runtime_release_provisioning`, `test_vendor_runtime_isolation`, `test_resolution_route`, `test_intel_encoder_flush_contract`, `test_intel_multirect_addressing`, `test_intel_vbr_control`): **`197 passed, 2 skipped, 2 failed` (`19.42s`)**.
     - 2 przedistniejące niepowodzenia na bazie `3aa0851`:
       1. `tests/test_intel_native_7h.py::test_intel_native_7h_env_controls` — test sprawdza obecność napisu `"TELEM_INTEL_HUD_WORKERS"` w kodzie `export_intel_native_d3d11()`, podczas gdy odczyt został przeniesiony do `intel_config.py` i zmigrowany do `sc_h_env("INTEL_HUD_WORKERS")` w P10.59B.
       2. `tests/test_intel_vbr_control.py::test_progress_does_not_display_legacy_saved_quantizer_data` — przedistniejąca niezgodność w `format_render_progress_status` wyświetlającym `QP: 22`.
- **Niewykonane (wstrzymane do decyzji ws. FFmpeg runtime i przebudowy `sc_h_intel_native.dll`):**
  - Kompilacja produkcyjna `sc_h_intel_native.dll` i testy izolowanego runtime dla nowej DLL: **HELD / NOT RUN**.
  - Rzeczywiste eksporty sprzętowe 120 kl. (SDR/HLG/Generic/1080p/720p), pomiary FPS i energii SoC/RAPL: **HELD / NOT RUN**.
  - Kolejka 3×60 kl., STOP/ponowienie i eksport z wycięciami A/B dla nowej DLL: **HELD / NOT RUN**.
  - Publikacja wydania runtime `sc-h-intel-native-win-x64.zip`, aktualizacja `runtime_manifest.json` i commit/push na `main`: **HELD / NOT RUN**.

---

## 7. Ograniczenia, linki i commit końcowy

- **Link do wydania runtime:** brak (publikacja wstrzymana).
- **Końcowy commit na `main`:** `3aa0851ceddd7a18b3d91d831b4d77cbbc9a3f37` (bez zmian po fast-forward).
- **Kluczowe ograniczenie / bloker:** brak zakończonego P10.58B (LGPL FFmpeg) oraz brak decyzji użytkownika dotyczącej docelowego runtime FFmpeg, przez co przebudowa produkcyjna `sc_h_intel_native.dll` została wstrzymana zgodnie z punktem 1 zlecenia.
- **Dodatkowe obserwacje stanowiska:**
  - `<SMB_MEDIA_GOPRO>` było niedostępne z tego stanowiska (`Test-Path` = `False`) w chwili kontroli.
  - Dwa przedistniejące niepowodzenia w testach bazowych na `3aa0851` (`test_intel_native_7h_env_controls`, `test_progress_does_not_display_legacy_saved_quantizer_data`).
- **Gotowość do P10.59E2:** **NIE / WSTRZYMANE** — najpierw wymagana jest decyzja ws. docelowego runtime FFmpeg (zakończenie P10.58B LGPL lub zgoda na tymczasową przebudowę na obecnym `runtime-p10-48`), a następnie ukończenie przebudowy, testów sprzętowych, kolejki i publikacji `sc_h_intel_native.dll` w P10.59E1.
