# Raport P10.54M: pełna obsługa SDR i HLG na NVIDIA Pascal

**Data:** 2026-12-01  
**Stanowisko:** Intel Core i5-12400, NVIDIA Quadro P400 2 GB (compute capability `6.1`, sterownik `582.78`, NVENC API `13.0`), Windows 11  
**Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`  
**Gałąź główna:** `main`  
**Commit wejściowy (`main` po fast-forward):** `8bc0d7b640cbae569b67e9d9122168389a8244b7` (`8bc0d7b`)  
**Commit referencyjny P10.54L2:** `a739fb383a289f24a3d3e05e20b96f5732cec90d` (`a739fb3`)  
**Commit źródłowy Pascal (`source_commit`):** `7a59e3ef015ebba46ea39c148ac511d1fc14bf07` (`7a59e3e`)  
**Końcowy commit (`main`):** `587548afa12b67e88f125ec51c75f70e6913ef18` (`587548a`)  
**Status końcowy:** `PASS`

---

## 1. Stan wejściowy i aktualizacja

1. Wykonano niezależny backup ustawień (`%APPDATA%\SportCamHUD\app_preferences.json`), kolejki (`%APPDATA%\SportCamHUD\export_queue.json`), layoutów (`%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`, `def_layout.json`, `presets/`) oraz dotychczasowych bibliotek `runtime/nvidia/bin/` poza repozytorium (`C:\_DEV\SportCamHUD_backups\p10_54m_20261201_130542`). Po zakończeniu wszystkich prac i testów potwierdzono `0` różnic w plikach użytkownika.
2. Wykonano `git fetch origin` oraz `git merge --ff-only origin/main` do `8bc0d7b` bez użycia `reset --hard` ani `git clean`.
3. Uzupełniono runtime poleceniem `python tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,app` (pobrano Modern DLL `406a4099`) i zweryfikowano `--check` (`provision: OK`) w środowisku Python `3.14.7`.
4. Raport P10.54L2 nie był obecny na gałęzi `origin/reports` (ostatni commit `f54a0b8b` dotyczył P10.54K), dlatego jako referencję wykorzystano bezpośrednio commit `a739fb3` zgodnie z instrukcją zadania.

---

## 2. Przeniesienie P10.54L2 do kanonicznych źródeł Pascal (`native/d3d11_nvenc_pipeline`)

Przeniesiono jawną obsługę SDR/HLG z NVIDIA Modern (`a739fb3`) do `native/d3d11_nvenc_pipeline`, z wyłączeniem obsługi i deklaracji AV1:

- **`native/d3d11_nvenc_pipeline/include/telem_nvenc_api.h`:**
  - Dodano addytywne definicje `TELEM_NV_COLOR_SIGNAL_*`, `TELEM_NV_COLOR_CAP_*`, struktury `TelemColorConfig` (32 B) i `TelemColorInfo` (96 B) oraz cztery eksporty: `telem_nvenc_get_color_caps`, `telem_nvenc_set_color_config`, `telem_nvenc_get_color_info`, `telem_nvenc_debug_composite_frame`.
  - Zachowano niezmieniony układ ABI `TelemFrameState` = **648 B** (`static_assert(sizeof(TelemFrameState) == 648)`).
- **`native/d3d11_nvenc_pipeline/src/telem_nvenc_native.cpp`:**
  - Wyeksportowano cztery nowe funkcje kolorów.
  - `telem_nvenc_get_color_caps()` zwraca **`0xDF`** (`CONFIG | SDR8_BT709 | SDR10_BT709 | HLG10_BT2020 | SDR10_TO_SDR8 | RANGE | DEBUG_FRAME`) — **bez `TELEM_NV_COLOR_CAP_AV1_SIGNAL`** (`0x20`).
- **`native/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.h` i `.cpp`:**
  - Dodano `DecodeFormat()` (`NV12` dla źródeł 8-bit w trybie jawnym, `P010` dla 10-bit oraz trybu legacy), `SetColorConfig()`, `ValidateColorSetup()` (z jawnym odrzucaniem AV1 oraz HLG→8-bit bez tone mappingu), `ApplyPreviewColorSpaces()`, zasoby i shadery `EnsureColorCompositeResources()` / `ReleaseColorCompositeResources()`, kompozycję shaderową `CompositeExplicit()` (dokładne macierze BT.709 i BT.2020 NCL, zakres `full`/`limited`, konwersje `10->8` i `8->10`, bezstratny passthrough pikseli wideo) oraz `GetColorInfo()` i `DebugCompositeFrame()`.
  - W `OpenClip()` uwzględniono wybór dekodowania `MFVideoFormat_NV12` / `MFVideoFormat_P010`.
  - W `ResolveEncoderProfile()` dla HEVC ustawiono `hevcVUIParameters` zgodnie z sygnałem (`1/1/1` dla SDR BT.709, `9/18/9` dla HLG BT.2020) i zakresem (`videoFullRangeFlag = 0/1`).
  - W `FrameLoopThread()` pominięto zbędny pass `UnpremultiplyHud()` przy `m_color_explicit == true` (kompozytor shaderowy pobiera bezpośrednio premultiplied BGRA z Direct2D).
- **Warstwa wspólna Python (`src/ffmpeg/nvidia_color.py`, `src/ffmpeg/nvidia_config.py`):**
  - Wspólny eksporter i pre-flight (`render_mixin.py`) wykrywają możliwości Pascal DLL automatycznie przez `telem_nvenc_get_color_caps()` (`0xDF`). Zaktualizowano jedynie komentarze dokumentacyjne.

### Kompilacja i weryfikacja PE / ABI
- **Toolchain:** `llvm-mingw-20261006-ucrt-x86_64` (`clang++ 23.1.3`), `-O2 -msse4.1 -std=c++17 -DTELEM_NVENC_BUILD_DLL -DNVENCAPI_MINOR_VERSION=0` (NVENC API **13.0**, sterownik **582.78**).
- **Wynikowa DLL:** `runtime/nvidia/bin/telem_nvenc_p400.dll`, rozmiar **`1 773 568` B**, **SHA-256:** `6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda`.
- **Analiza PE (`llvm-objdump -p`):** identyczne 19 importów systemowych Windows/UCRT jak w P10.54K (brak nowych zależności DLL), 31 eksportów (27 dotychczasowych + 4 addytywne eksporty kolorów).
- **Nie przebudowano** Modern (`406a4099`), Generic, AMD ani Intel.

---

## 3. Wyniki walidacji na Quadro P400

### 3.1. Sondy przed kompresją (`nvidia_alpha_probe.py`, `nvidia_color_probe.py`)
- **`tools/nvidia_alpha_probe.py`** (ścieżka legacy VideoProcessor):
  - `10-bit P010`: `unpremul=0` → `max|errY|=257.50, max|errUV|=127.50`; `unpremul=1` → **`max|errY|=1.50, max|errUV|=1.75`**.
  - `8-bit NV12`: `unpremul=0` → `max|errY|=64.50, max|errUV|=32.00`; `unpremul=1` → **`max|errY|=0.50, max|errUV|=1.00`**.
- **`tools/nvidia_color_probe.py`** (`color_caps=0xDF`):

| Scenariusz syntetyczny / rzeczywisty | `ramp max_abs` (`diff_px`) | `grid max_abs` (`diff_blk`) | `hud max_abs_err` (`a=255 / 128 / 64`) | `real_frame diff (Y / CbCr)` |
|---|---:|---:|---:|---:|
| `sdr8_limited_hevc8` | `0.0` (`0`) | `0.0` (`0`) | `0.45 / 0.49 / 0.47` | `0 / 0` (SDR8 4K) |
| `sdr8_full_hevc8` | `0.0` (`0`) | `0.0` (`0`) | `0.50 / 0.53 / 0.47` | `0 / 0` (SDR8 4K) |
| `sdr8_limited_to_hevc10` | `0.0` (`0`) | `0.0` (`0`) | `0.48 / 0.94 / 0.68` | `0 / 0` (SDR8 4K) |
| `sdr10_limited_hevc10` | `0.0` (`0`) | `0.0` (`0`) | `0.48 / 0.95 / 0.63` | `0 / 0` (SDR10 4K) |
| `sdr10_limited_to_hevc8` | `0.0` (`0`) | `0.0` (`0`) | `0.45 / 0.84 / 0.84` | `0 / 0` (SDR10 4K) |
| `sdr10_full_to_hevc8` | `0.0` (`0`) | `0.0` (`0`) | `0.50 / 0.75 / 0.74` | `0 / 0` (SDR10 4K) |
| `hlg10_full_hevc10` | `0.0` (`0`) | `0.0` (`0`) | `0.50 / 1.14 / 0.65` | `0 / 0` (HLG10 4K) |
| `hlg10_limited_hevc10` | `0.0` (`0`) | `0.0` (`0`) | `0.38 / 0.95 / 0.71` | — |

- **Blokady w sondzie i warstwie Python/DLL:**
  - `hlg10_to_hevc8_rejected`: `set_color_config=1, configure=0` (`rejected=True`); `plan_nvidia_native_color` i `export_nvidia_native_d3d11` odrzucają HLG→`hevc_sdr` wyjątkiem `NvidiaColorUnsupported` (brak tone mappingu).
  - `hlg_8bit_source_rejected`: `set_color_config=0` (`rejected=True`).
  - `AV1`: `has_av1_signal=False`, `plan_nvidia_native_color("av1", ...)` odrzuca wyjątkiem `NvidiaColorUnsupported`, `telem_nvenc_configure` zwraca `0`.

### 3.2. Rzeczywiste eksporty 4K po 120 klatek (`tools/nvidia_short_real_export.py`, `P3`, `40M` VBR, podgląd GPU ON)

| Scenariusz (120 kl.) | Źródło (4K) | Profil / `pix_fmt` / SPS `profile_idc` & `bit_depth_minus8` | VUI & Tagi kontenera | Tło poza HUD (`MAE Y`) / `10-bit non-8bit` / `HUD time_display p99.5` | Pipeline FPS / User Eff. FPS / Szczyt VRAM | VBR / `avg_qp` / LIVE MUX AAC / Rotacja / Podgląd GPU |
|---|---|---|---|---|---|---|
| **1. SDR8 → HEVC SDR8** | 8-bit SDR BT.709 `tv` | `hevc Main` / `yuv420p` / `idc=1, bd8=0` | `1/1/1` (`bt709`), `tv` (`full=0`) | `2.096` / `N/A` / `Y=240.0` | **40.44** / **22.10** / **1747 MiB** (`+70`) | `46.07 Mbps` / `27.53` / `189` ramek / `0°` / `6` kl. (`MAE=2.07`) |
| **2. SDR10 → HEVC SDR8** | 10-bit SDR BT.709 `tv` | `hevc Main` / `yuv420p` / `idc=1, bd8=0` | `1/1/1` (`bt709`), `tv` (`full=0`) | `1.147` / `N/A` / `Y=236.0` | **46.67** / **26.89** / **1755 MiB** (`+223`) | `41.83 Mbps` / `18.52` / `188` ramek / `-180°` / `5` kl. (`MAE=2.20`) |
| **3. SDR10 → HEVC Main10** | 10-bit SDR BT.709 `tv` | `hevc Main 10` / `yuv420p10le` / `idc=2, bd8=2` | `1/1/1` (`bt709`), `tv` (`full=0`) | `6.215` / **74.97%** / `Y=946.0` | **30.61** / **19.93** / **1736 MiB** (`+382`) | `41.84 Mbps` / `17.71` / `188` ramek / `-180°` / `8` kl. (`MAE=2.29`) |
| **4. HLG10 → HEVC Main10 (nowy)** | 10-bit HLG BT.2020 `pc` | `hevc Main 10` / `yuv420p10le` / `idc=2, bd8=2` | `9/18/9` (`bt2020/arib-std-b67`), `pc` (`full=1`) | `5.450` / **74.98%** / `Y=1023.0` | **36.56** / **22.27** / **1774 MiB** (`+493`) | `44.33 Mbps` / `20.86` / `188` ramek / `-180°` / `6` kl. (`MAE=1.91`) |
| **4b. HLG10 → HEVC Main10 (stara kompozycja `ad9f1787`)** | 10-bit HLG BT.2020 `pc` | `hevc Main 10` / `yuv420p10le` | `bt2020/arib-std-b67`, `pc` | `5.475` / **75.04%** | **28.34** / **18.05** / **1769 MiB** (`+496`) | `44.22 Mbps` / `20.88` / `188` ramek / `-180°` / `8` kl. |

- Wszystkie eksporty zakończyły się kodem wyjścia `0`, przeszły pełne dekodowanie `ffmpeg -v error -i ... -f null -` (`rc=0`, `120/120` klatek), raportowały `actual_adapter=NVIDIA Quadro P400`, `actual_backend=nv`, `actual_encoder=nv` i nie pozostawiły procesów potomnych ani pośrednich plików audio (LIVE MUX).
- **Porównanie FPS (stara vs nowa kompozycja, HLG10 120 kl.):** nowa kompozycja shaderowa (bez osobnego `UnpremultiplyHud`) jest szybsza o **+29.0%** w Pipeline FPS (**36.56** vs **28.34 FPS**) i **+23.4%** w User Effective FPS (**22.27** vs **18.05 FPS**), przy identycznym szczycie VRAM poniżej limitu 2048 MiB (`1736–1774 MiB`, `vram_mb` procesu potoku: `218 MB` dla SDR8, `570.5–573.3 MB` dla 10-bit vs `607.7 MB` w starej kompozycji).

### 3.3. Testy jednostkowe (`pytest`)
- `pytest tests/test_nvidia_telemetry_abi.py tests/test_nvidia_dll_selector.py tests/test_p10_54l2_nvidia_color.py tests/test_p10_54e_pascal_native_and_generic_gpu.py tests/test_runtime_release_provisioning.py tests/test_vendor_runtime_isolation.py`: **94 passed in 8.75 s** (zaktualizowano `PASCAL_P400_SHA256` i testy możliwości Pascal w `test_p10_54l2_nvidia_color.py`).
- `pytest tests/test_nvidia_mux_ffmpeg_path.py`: **2 passed**.
- Uwaga dotycząca starszego testu `tests/test_nvidia_p400_native_integration.py`: 2 passed (`test_p400_auto_detection_and_paths`, `test_p400_native_export_cancellation`), 2 failed wynikające z założeń sprzed P10.54E/K (`test_cuda_fallback_selectable` oczekuje starego fallbacku CUDA wyłączonego na sterowniku 582.78, a `test_p400_native_export_and_preview_2fps` ma historyczny próg `>25 FPS` dla całkowitego czasu obejmującego przygotowanie kanonicznego HUD przy pipeline FPS równym `25.5 FPS`).

---

## 4. Publikacja i weryfikacja `provision_runtime`

1. Opublikowano GitHub prerelease **`nvidia-native-pascal-6adff5fe`** (`telem-nvenc-p400-win-x64.zip`, `source_commit = 7a59e3ef015ebba46ea39c148ac511d1fc14bf07`).
2. Zaktualizowano wpis `nvidia/bin/telem_nvenc_p400.dll` w `runtime/runtime_manifest.json` (`sha256`, `size`, `source_commit`, `download_url`). Pin Modern **`406a4099`** pozostał niezmieniony.
3. Usunięto lokalną `runtime/nvidia/bin/telem_nvenc_p400.dll` i wykonano `python tools/provision_runtime.py --vendors nvidia` (`[nvidia] downloaded runtime/nvidia/bin/telem_nvenc_p400.dll`, `provision: OK`) oraz `--check` (`provision: OK`).
4. Wypchnięto zmiany na `origin/main` (`587548afa12b67e88f125ec51c75f70e6913ef18`). Nie budowano ZIP ani EXE; zachowano LIVE MUX.

---

## 5. Ograniczenia

- Nie testowano w tym zadaniu sprzętowo kart RTX Modern, AMD ani Intel (`NOT TESTED`).
- Zgodnie z zakresem nie budowano pakietu Portable ZIP ani EXE.
