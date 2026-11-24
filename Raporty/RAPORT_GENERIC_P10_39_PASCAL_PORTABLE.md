# Raport P10.39: Przenośna zgodność NVIDIA Pascal i bezpieczny cleanup TEMP (SportCamHUD Generic D3D11)

- **Etap:** `P10.39`
- **Gałąź robocza:** `fix/p10-38-p400-nvenc13` (baza: `main` `b6e4b81313467c5d531a69bd3a1d963d870077ef`)
- **Środowisko izolowane testu końcowego:** `C:\_DEV\SportCamHUD-p10-39-clean` (czysty `git clone` z `fix/p10-38-p400-nvenc13`, bez junctionów do prywatnych katalogów kompilacji)
- **Katalog rozwojowy gałęzi:** `C:\_DEV\SportCamHUD-p10-38-p400`
- **Sprzęt testowy:** NVIDIA Quadro P400 (`driver 32.0.15.8278` / R580 `582.78`, CC `6.1`, LUID `00000000:0000bd65`) + Intel UHD Graphics 730 (host `DellUCK`)
- **Status rekomendacji:** **GOTOWA DO WALIDACJI MIĘDZYPLATFORMOWEJ (PASS na stanowisku P400)** — nie scalono do `main`.

---

## 1. Architektura przenośności i sposób odtwarzania runtime na czystym stanowisku

### Dlaczego wariant Pascal został wydzielony (`runtime/generic/bin_pascal`)
Audyt w P10.39 wykazał, że `runtime/runtime_manifest.json` (wpisy Intel Native z `"provided_by": "generic/bin/..."`), `tests/test_intel_native_distribution.py`, `tests/test_single_pass_gpmf_and_dll_isolation.py` oraz `tools/runtime_dist_check.py` wymagają zachowania w `runtime/generic/bin` oryginalnych bibliotek `gyan.dev` FFmpeg 9.0.1 (`NVENC 13.1`). Jednocześnie karty NVIDIA Pascal kończą wsparcie na gałęzi sterowników R580 (maks. `NVENC API 13.0`), a zgodność bibliotek NVENC 13.0 na RTX 5070 Ti i AMD nie była jeszcze testowana na fizycznym sprzęcie.

Wprowadzono automatyczny wybór wariantu FFmpeg w `src/ffmpeg/generic_d3d11.py` (`resolve_ffmpeg_runtime_dir()` + preload w `load_generic_dll()`):
- **Domyślnie (`runtime/generic/bin`):** przywrócone dokładnie hasze `gyan.dev` 9.0.1 w `runtime/generic/ffmpeg_runtime_manifest.json` — używane na AMD, Intel oraz NVIDIA ze sterownikiem `>= 610.00` (lub przy wymuszeniu `TELEM_GENERIC_FFMPEG_VARIANT=default`).
- **Wariant Pascal / R580 (`runtime/generic/bin_pascal`):** manifest `runtime/generic/ffmpeg_runtime_pascal_manifest.json` — wybierany automatycznie, gdy wykryto GPU NVIDIA Pascal (`compute_cap <= 6.x` lub model Pascal) albo sterownik NVIDIA `< 610` oraz obecny jest `runtime/generic/bin_pascal/avcodec-63.dll` (lub przez `TELEM_GENERIC_FFMPEG_VARIANT=pascal`).
- `load_generic_dll()` przed załadowaniem `runtime/generic/bin/telem_d3d11_generic.dll` weryfikuje `RUNTIME_SEPARATION` i ładuje `FFMPEG_PRELOAD_ORDER` (`avutil-61.dll`, `swresample-7.dll`, `swscale-10.dll`, `avcodec-63.dll`, `avformat-63.dll`) bezpośrednio z wybranego katalogu FFmpeg. Produkcyjne punkty wejścia (`SportCamHUD.py`, `TeleMGP.py`, `src/gui/qt/application.py`) wywołują `load_generic_dll()` przed importem `PySide6`.

### Odtwarzanie runtime na czystym stanowisku (zero lokalnych ścieżek)
1. **Opcja A — Provisioning zweryfikowany SHA-256 (z istniejącej instalacji / paczki release / zip):**
   ```powershell
   py -3.14 tools/provision_runtime.py --from <katalog_instalacji> --pascal-from <paczka_lub_zip_nvenc13> --vendors common,amd,intel,nvidia,generic,generic_pascal,app
   py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,generic,generic_pascal,app
   ```
   Na stanowisku z GPU Pascal / sterownikiem `< 610` użycie samego `--vendors common,amd,generic,app` również automatycznie włącza weryfikację/staging `generic_pascal`.
2. **Opcja B — Powtarzalna kompilacja ze źródeł (pinowane źródła upstream):**
   Wszystkie zależności są jawnie zadeklarowane w `tools/generic_ffmpeg_nvenc13_pins.json` (`FFmpeg n9.0.1` commit `bf1b838f2ab88b4f8fd83443325c782ea0e0f7fa`, `nv-codec-headers n13.0.19.1` commit `88fee5c37318c991a8762d423530f91681e32e3a`, `libvpl 2.17` commit `674d015bcb294bc39fa276e99a652ea045423e82`, `x265 4.1` commit `1d117bed4747758b51bd2c124d738527e30392cb`, `zlib 1.3.1`, nagłówki `AMF` commit `57ee0cfb0e1a08d9041f77435653794c1b012be0`, `llvm-mingw-20261006-ucrt-x86_64`, `nasm 2.16.03`):
   ```powershell
   py -3.14 tools/build_generic_ffmpeg_nvenc13.py --fetch --build --verify --install
   ```
   *(Wymagane narzędzia: Python 3.11+, Git, CMake oraz dostęp do sieci lub cache `--archives DIR`.)*
3. **Biblioteki natywne Generic (`telem_d3d11_generic.dll`, `telem_trackup_rotate.dll`):** pozostają w `runtime/generic/bin/` (poza manifestem FFmpeg — budowane przez `tools/build_generic_d3d11.py` / `tools/build_generic_d3d11_clang.py` lub kopiowane ze źródła `main`).

---

## 2. Lista DLL i sumy SHA-256

### Wariant Pascal NVENC 13.0 (`runtime/generic/bin_pascal`, `runtime/generic/ffmpeg_runtime_pascal_manifest.json`)
Audyt PE (`llvm-readobj --needed-libs` oraz wbudowany parser PE w `build_generic_ffmpeg_nvenc13.py`) potwierdził brak zewnętrznych zależności MinGW/Clang (`libc++.dll`, `libunwind.dll`, `libwinpthread-1.dll`, `zlib1.dll`, `libx265.dll`, `libvpl.dll` nie są wymagane w runtime).

| Plik | Rozmiar [B] | SHA-256 | Przeznaczenie |
|---|---:|---|---|
| `avcodec-63.dll` | `30876672` | `5b094ec806c63f97c53773d601b46a709b76b385a06f5b8f39d27b4618861097` | FFmpeg 9.0.1 avcodec (NVENC API 13.0, min. sterownik 570.00) |
| `avformat-63.dll` | `2620928` | `dd46ed6a7bbc9325a52c8dcc7f3694a4581cfb80a7b971edced33d251b572bed` | FFmpeg 9.0.1 avformat (demux/mux MP4 + LIVE MUX audio) |
| `avutil-61.dll` | `1978880` | `e1c7ded3193b45fe4b0706e0faf48a152a457b6d3007a79f6d44e59c9a026b31` | FFmpeg 9.0.1 avutil (`hwcontext_d3d11va`, `hwcontext_cuda`, `hwcontext_qsv`) |
| `swresample-7.dll` | `143872` | `7cb471bdc0afe9b28327d7bee8a348cdf35e06dee9b7e0bce569c3b797a6213d` | FFmpeg 9.0.1 swresample |
| `swscale-10.dll` | `1756672` | `24388509eee356da298d3f4a612bf7143cb19743a8d6e57d8f9e3c9dc1283546` | FFmpeg 9.0.1 swscale |

### Domyślny katalog `runtime/generic/bin` (zachowany bez zmian względem `main`)
| Plik | Rozmiar [B] | SHA-256 | Rola |
|---|---:|---|---|
| `avcodec-63.dll` | `97830912` | `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` | `gyan.dev` 9.0.1 (`provided_by` dla Intel Native) |
| `avformat-63.dll` | `20256256` | `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` | `gyan.dev` 9.0.1 (`provided_by` dla Intel Native) |
| `avutil-61.dll` | `3160576` | `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` | `gyan.dev` 9.0.1 (`provided_by` dla Intel Native) |
| `swresample-7.dll` | `486912` | `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` | `gyan.dev` 9.0.1 (`provided_by` dla Intel Native) |
| `swscale-10.dll` | `2421760` | `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964` | `gyan.dev` 9.0.1 (`provided_by` dla Intel Native) |
| `telem_d3d11_generic.dll` | `104960` | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` | Pipeline Generic D3D11 (ABI 2) |
| `telem_trackup_rotate.dll` | `15872` | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` | Natywna rotacja Track-Up |

---

## 3. Wyniki testów na czystym checkout (`C:\_DEV\SportCamHUD-p10-39-clean`)

| Test / Weryfikacja | Wynik | Szczegóły |
|---|---|---|
| `provision_runtime.py --check --vendors common,amd,intel,generic,generic_pascal,app` | **PASS** | Wszystkie 23 pliki manifestu (`ok`), zero błędów |
| `build_generic_ffmpeg_nvenc13.py --check-pins` & `--from-dist runtime/generic/bin_pascal --verify --strict-hash` | **PASS** | `pins_ok=true`, `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (n9.0.1)`, brak zakazanych importów |
| Produkcyjny start GUI (`import SportCamHUD` -> `load_generic_dll()` przed `PySide6` + `MainWindow`) | **PASS** | Załadowano `bin_pascal`, `GUI_PRELOAD_ABI: 2`, `GUI_MAINWINDOW_OK` |
| `py -3.14 -m src.ffmpeg.generic_d3d11 matrix` | **PASS** | `abi=2`, `ffmpeg_runtime.variant=pascal`, P400 `hevc_nvenc` Main10 & Main8 `status=0, ok=true, sps_profile_idc=2/1` |
| `pytest` (`tests/test_generic_*.py`, `test_intel_native_distribution.py`, `test_single_pass_gpmf_and_dll_isolation.py`) | **PASS / SKIP** | `test_generic_*` + `test_intel_native_distribution.py`: 140+ PASSED (0 FAIL); `test_single_pass_gpmf_and_dll_isolation.py` po doprovisionowaniu `nvidia`: `6 passed, 9 skipped` (pominięcia wyłącznie przez brak opcjonalnych klipów C:\GoPro lub historycznych `.bak`) |
| `verify_intel_sync.py` (Suite 1–10 / Suite 11) | **PARTIAL / PRE-EXISTING** | Suites 1–10 PASS; Suite 11 FAIL z powodu pre-istniejącego w `main` nieaktualnego hasha `generic_d3d11_exporter.py` (plik niezmieniany w P10.38/P10.39) |
| Eksport **120 klatek** P400 4K HEVC Main10 HLG (`TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `TELEM_GENERIC_ADAPTER=nvidia`) | **PASS** | `exit_code=0`, `actual_encoder=hevc_nvenc`, `fallback_reason=none`, `ffprobe`: 120 HEVC Main10 (`bt2020nc/arib-std-b67`, rot `-180`) + 187 AAC (`48 kHz` stereo, LIVE MUX), `DECODE_NVENC_120_RC=0` |
| Eksport **1000 klatek** P400 4K HEVC Main10 HLG (`TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `TELEM_GENERIC_ADAPTER=nvidia`) | **PASS** | `exit_code=0`, `actual_encoder=hevc_nvenc`, `fallback_reason=none`, `ffprobe`: 1000 HEVC Main10 (`3840x2160`, rot `-180`, `39.78 Mbps`) + 1564 AAC (`LIVE MUX`), `DECODE_NVENC_1000_RC=0` |
| Weryfikacja wizualna HUD & GPU preview (`frame_500.png`, `preview_first.png`, `gui_preview_label.png`) | **PASS** | Mapa ESRI, kompas, prędkościomierz/moc, wykresy kadencji i tętna, wysokościomierz, termometr, bateria, orientacja i podgląd HLG tone-mapped zgodne z `def_layout.json` |
| Eksport **anulowany (`--cancel-at-frame 40`)** + test jednostkowy cleanupu | **PASS** | `CANCEL_RC=0`, `render_worker_alive_at_end=false`, TEMP posprzątany natychmiast po anulowaniu |
| Bonus współistnienia na Intel UHD 730 z `bin_pascal` (`clean_p400_120f`, `clean_p400_1000f`) | **PASS** | Bez wymuszenia `TELEM_GENERIC_ADAPTER=nvidia` eksport wybrał `Intel UHD 730` (`hevc_qsv`, `19.12 steady_fps`, `DECODE_120_RC=0`) przy załadowanym `bin_pascal` |

---

## 4. Wyniki FPS i zasobów vs P10.38 (Quadro P400, 4K HEVC Main10 HLG, profil `balanced`)

| Metryka | P10.38 (120f) | P10.39 czysty (120f) | P10.38 (1000f) | P10.39 czysty (1000f) |
|---|---:|---:|---:|---:|
| Adapter / enkoder | Quadro P400 / `hevc_nvenc` | Quadro P400 / `hevc_nvenc` | Quadro P400 / `hevc_nvenc` | Quadro P400 / `hevc_nvenc` |
| `pipeline_fps` | `23.67` | **`44.11`** | `23.65` | **`39.28`** |
| `real_export_fps` | `16.46` | **`23.82`** | `22.31` | **`36.07`** |
| `user_effective_fps` | `12.67` | **`18.25`** | `21.51` | **`34.14`** |
| Czas `wall_s` (`supervise` `wall_s`) | — (`19.7 s`) | `6.58 s` (`18.7 s`) | — (`58.1 s`) | `30.09 s` (`41.2 s`) |
| `vram_peak_usage` [MB / budget MB] | `1067.6` | `1010.6 / 1752.8` | `1072.0` | `1056.6 / 1752.8` |
| GPU Encode PDH (śr / max) | — | `34.2%` | `71.8% / 85.7%` | `59.9% / 73.9%` |
| GPU Decode / 3D PDH (śr / max) | — | dec `18.5%`, 3D `26.8%` | dec `29.5% / 55.3%`, 3D `62.8% / 100.8%` | dec `38.3% / 46.0%`, 3D `74.3% / 91.7%` |
| Pomiar mocy GPU (`NVIDIA NVML`) | brak próbek na P400 | brak próbek (`samples=0`, nie blokuje eksportu) | brak próbek (`samples=0`) | brak próbek (`samples=0`, nie blokuje eksportu) |

---

## 5. Stan TEMP i procesów po testach

- W `tools/generic_d3d11_real_export.py` dodano `finalize_harness_session()` w bloku `try...finally` (plus obsługę `SIGTERM`), która w razie zakończenia, błędu, timeoutu lub anulowania: zatrzymuje aktywny worker (`sig_render_cancel_requested` + `tg_pipeline_cancel`), czeka na zakończenie wątków przygotowania HUD (`wait_for_preparations`), wywołuje `win.close()`, `ctrl.cleanup_temporary_resources()`, `clear_hud_data_store()`, `shiboken6.delete(win)`, `app.exec()`, `gc.collect()` i usuwa wyłącznie katalogi `SportCamHUD_prepared_*` utworzone przez bieżący kontroler.
- Weryfikacja różnicowa `%TEMP%\SportCamHUD_prepared_*` z katalogiem wartowniczym `SportCamHUD_prepared_historical_sentinel`:
  - po 120f: `TEMP_NEW_NVENC_120=` (0 nowych), `TEMP_DELETED_HISTORICAL_NVENC_120=` (0 usuniętych historycznych), `SENTINEL_EXISTS_NVENC_120=True`;
  - po 1000f: `TEMP_NEW_NVENC_1000=` (0 nowych), `TEMP_DELETED_HISTORICAL_NVENC_1000=` (0 usuniętych historycznych), `SENTINEL_EXISTS_NVENC_1000=True`;
  - po `--cancel-at-frame 40`: `TEMP_NEW_CANCEL=` (0 nowych), `TEMP_DELETED_HISTORICAL_CANCEL=` (0 usuniętych historycznych).
- Kontrola procesów po zakończeniu testów: **0** osieroconych procesów `SportCam*`, `ffmpeg.exe`, `ffprobe.exe`.

---

## 6. Wpływ na inne GPU i testy pozostające do wykonania

- **Intel STABLE (QSV):** brak regresji — `runtime/generic/bin` nadal zawiera dokładnie `gyan.dev` 9.0.1 zgodne z `runtime_manifest.json` (`provided_by`), a na tym samym hoście przetestowano dodatkowo pełne 120f/1000f na `Intel UHD 730` nawet przy aktywnym `bin_pascal` oraz komplet testów `test_generic_qsv_initialization.py` i `test_intel_native_distribution.py`.
- **RTX 5070 Ti (Blackwell) i AMD Radeon:** bez wpływu na maszynach ze sterownikiem `>= 610` lub bez GPU Pascal (`resolve_ffmpeg_runtime_dir` wybiera standardowy `runtime/generic/bin`). Nadal pozostają do wykonania fizyczne testy walidacyjne na docelowych stanowiskach:
  1. RTX 5070 Ti: potwierdzenie wyboru wariantu (`default` przy sterowniku `>= 610`, opcjonalnie test `TELEM_GENERIC_FFMPEG_VARIANT=pascal`), eksport 4K Main10 HLG i brak regresji `telem_nvenc_native.dll`.
  2. AMD (AMF / `telem_amd_native.dll` + Generic D3D11): eksport i `test_single_pass_gpmf_and_dll_isolation.py` na fizycznym GPU AMD.
  3. Ewentualna pełna kompilacja od zera `build_generic_ffmpeg_nvenc13.py --fetch --build` na stanowisku referencyjnym/CI z CMake + Git.

---

## 7. Rekomendacja końcowa

**TAK — poprawka jest kompletna, przenośna i gotowa do walidacji międzyplatformowej (RTX 5070 Ti / AMD).**  
Nie scalono do `main`; wszystkie zmiany znajdują się wyłącznie na gałęzi `fix/p10-38-p400-nvenc13`.
