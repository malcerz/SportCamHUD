# Raport: Audyt i uzupełnienie obsługi NVIDIA Pascal (Quadro P400) w pakiecie Generic GPU HUD RC1

- **Data:** 2026-11-18
- **Główne repozytorium:** `C:\_DEV\SportCamHUD-generic` (`HEAD: 04f1c77`)
- **Pakiet testowy RC1:** `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1` (`Generic-GPU-HUD-RC1-2026-11-17`, `git_head: e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802`)
- **Stanowisko sprzętowe:** NVIDIA Quadro P400 (Pascal GP107, Compute Capability `6.1`, `PCI\VEN_10DE&DEV_1CB3`, sterownik `582.78` / `32.0.15.8278`, NVENC API `13.0`)
- **Status końcowy:** **PARTIAL / FAIL (Generic D3D11 na P400: BLOCKED)**
  - **Audyt różnic + poprawa skryptu pakującego + weryfikacja integralności RC1:** **PASS**
  - **Preflight i eksport Generic D3D11 + `hevc_nvenc` (A Pillow / B Direct2D) na Quadro P400:** **FAIL / BLOCKED** przez brak w repozytorium biblioteki `avcodec-63.dll` (FFmpeg 9.0.1) skompilowanej pod NVENC API `13.0` oraz brak integracji między `telem_nvenc_p400.dll` (NVIDIA Native) a potokiem Generic D3D11 (`telem_d3d11_generic.dll`).

---

## 1. Wynik audytu różnic: `SportCamHUD-generic` vs `SportCamHUD_Generic_GPU_HUD_RC1`

### 1.1. Co faktycznie znajduje się już w RC1 (identyczne z głównym repozytorium)

Porównanie plików w `src/`, `runtime/`, `tools/`, `tests/` i `third_party/` wykazało, że **pakiet RC1 nie pominął** plików natywnej obsługi Quadro P400 ani logiki detekcji/wyboru z `SportCamHUD-generic`:

| Element | Ścieżka | Status w `SportCamHUD-generic` vs `RC1` |
|---|---|---|
| DLL NVIDIA Native Pascal | `runtime/nvidia/bin/telem_nvenc_p400.dll` (`1 745 920` B, SHA-256 `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3`) | **Obecna i bajtowo identyczna w RC1** |
| DLL NVIDIA Native Pascal (cull) | `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` (`1 797 120` B, SHA-256 `ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234`) | **Obecna i bajtowo identyczna w RC1** |
| DLL NVIDIA Native Turing+ | `runtime/nvidia/bin/telem_nvenc_native.dll` (`3 975 639` B, SHA-256 `790de0e9a88535d16b7d6f9b89cf42ccd91170262b188d7f2d063d4b012ced0c`) | **Obecna i bajtowo identyczna w RC1** |
| Detekcja GPU i wybór DLL/FFmpeg | `src/runtime_paths.py` (`detect_nvidia_gpu_model`, `is_nvidia_p400_detected`, `detect_nvidia_gpus`, `classify_nvidia_architecture`, `resolve_nvidia_native_dll_selection`, `get_nvidia_ffmpeg_exe`) | **Obecny i bajtowo identyczny w RC1** |
| Konfiguracja i legacy ABI 648 B | `src/ffmpeg/nvidia_config.py` (`TELEM_FRAME_STATE_LEGACY_SIZE = 648`, `telemetry_array_for_dll`, `is_nvidia_native_available`) | **Obecny i bajtowo identyczny w RC1** |
| Limity rozdzielczości i zdolności P400 | `src/ffmpeg/backend_capabilities.py`, `src/ffmpeg/detection.py` | **Obecne i bajtowo identyczne w RC1** |
| Manifesty runtime | `runtime/runtime_manifest.json`, `runtime/generic/ffmpeg_runtime_manifest.json` | **Obecne i bajtowo identyczne w RC1** |
| Wspólny FFmpeg CLI | `runtime/common/ffmpeg/ffmpeg.exe` (`2026-08-17-git-426841da9d-full_build-www.gyan.dev`, `libavcodec 63.8.101`) | **Obecny i bajtowo identyczny w RC1** |
| Współdzielony runtime Generic FFmpeg 9.0.1 | `runtime/generic/bin/{avcodec-63.dll, avformat-63.dll, avutil-61.dll, swresample-7.dll, swscale-10.dll}` | **Obecny i bajtowo identyczny w RC1** |

### 1.2. Brakujące pliki i przyczyna ich braku w RC1 oraz w głównym repozytorium

1. **Brak Pascal-kompatybilnego FFmpeg (`runtime/nvidia/ffmpeg/ffmpeg.exe` oraz `avcodec-63.dll` z NVENC API `13.0`):**
   - Katalog `runtime/nvidia/ffmpeg/` (wspomniany w historycznym raporcie z 2026-10-01 [`RAPORT_NVIDIA_P400_FFMPEG_81_SDK13.md`](file:///C:/_DEV/SportCamHUD-generic/Raporty/RAPORT_NVIDIA_P400_FFMPEG_81_SDK13.md) dla starego repozytorium `BikeRideHUD-main-new` i wywoływany przez `get_nvidia_ffmpeg_exe()` w `src/runtime_paths.py`) **nie istnieje również w głównym repozytorium `C:\_DEV\SportCamHUD-generic`** (sprawdzono całe drzewo `C:\_DEV\SportCamHUD-generic`, w tym `runtime/`, `dist/`, `build/`, `scratch/`, `cache/` oraz historię `git`).
   - Wspólny plik `C:\_DEV\SportCamHUD-generic\runtime\common\ffmpeg\ffmpeg.exe` (`2026-08-17`) po uruchomieniu na P400 zwraca ten sam błąd NVENC API:
     `Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0` / `The minimum required Nvidia driver for nvenc is 610.00 or newer`.
   - Współdzielona biblioteka `runtime/generic/bin/avcodec-63.dll` (`9.0.1-full_build-www.gyan.dev`, `63.1.101`) w obu katalogach również zawiera ten sam wymóg (`610.00` / NVENC API `13.1`).
2. **Opcjonalne narzędzia/testy Pascala obecne w głównym repozytorium, ale pominięte przez listę w `package_generic_gpu_hud_rc1.py`:**
   - `tools/build_nvenc_p400_cull.py`, `tests/test_nvidia_dll_selector.py`, `tests/test_nvidia_p400_native_integration.py` (nie są plikami runtime, lecz dotyczyły wyłącznie NVIDIA Native P400).
   - **Przyczyna:** `tools/package_generic_gpu_hud_rc1.py` pakuje cały `runtime/**` (wykluczając `.bak`, `.before`, `.prev`, `nobind`), natomiast listy `tools` i `tests` były wpisane na sztywno pod kątem Generic D3D11, a sam skrypt nie sprawdzał obecności `telem_nvenc_p400.dll`, opcjonalnego `runtime/nvidia/ffmpeg/` ani wersji NVENC API wymaganej przez `runtime/generic/bin/avcodec-63.dll`.
3. **Dodatkowa obserwacja audytowa w `runtime/runtime_manifest.json`:**
   - Wpis `nvidia/bin/telem_nvenc_p400.dll` wskazuje SHA-256 `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` (`1 783 808` B), podczas gdy na dysku w obu katalogach znajduje się plik o SHA-256 `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` (`1 745 920` B), a `telem_nvenc_p400_cull.dll` nie figuruje w manifeście.

---

## 2. Architektura: NVIDIA Native vs Generic D3D11 / Generic GPU HUD na P400

**Istniejąca obsługa Quadro P400 w `SportCamHUD-generic` działa WYŁĄCZNIE w backendzie NVIDIA Native (`encoder="nv"`), a NIE w Generic D3D11 (`encoder="generic"`).**

1. **Jak działa NVIDIA Native na P400 (`encoder="nv"`):**
   - `src/runtime_paths.py::resolve_nvidia_native_dll_selection()` wykrywa przez `nvidia-smi` / CUDA GPU `Quadro P400 (cc 6.1)` -> `arch="pascal"` -> wybiera `runtime/nvidia/bin/telem_nvenc_p400.dll`.
   - `is_nvidia_native_available()` w RC1 ładuje ją poprawnie (`is_nvidia_native_available: (True, 'Dostępny')`).
   - `telem_nvenc_p400.dll` eksportuje 25 symboli `telem_nvenc_*`, używa 648-bajtowego `TelemFrameState`, dekoduje i renderuje własny HUD D2D w C++ oraz wywołuje **NVENC API 13.0 bezpośrednio ze sterownika** (`nvEncodeAPI` skompilowane z `-DNVENCAPI_MINOR_VERSION=0`), a `ffmpeg.exe` wykorzystuje wyłącznie do końcowego/live muksu (`-c:v copy`).
2. **Jak działa Generic D3D11 / Generic GPU HUD (`encoder="generic"`):**
   - Ładuje `build/generic_gpu_hud_rc1/telem_d3d11_generic.dll` (eksporty `tg_*`, ABI v2 + `tg_hud_*`), która importuje `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll` **wyłącznie** z `runtime/generic/bin/` (egzekwowane przez `load_generic_dll()` / `RUNTIME_SEPARATION` oraz `tg_verify_libav_abi()`).
   - `telem_d3d11_generic.dll` **nie używa ani `telem_nvenc_p400.dll`, ani zewnętrznego `ffmpeg.exe` do kodowania wideo** — otwiera enkoder `hevc_nvenc` bezpośrednio przez `avcodec_find_encoder_by_name("hevc_nvenc")` -> `avcodec_open2(...)` w bibliotece `runtime/generic/bin/avcodec-63.dll`.
   - Historyczny build FFmpeg 8.1.2 (NVENC 13.0) z raportu 2026-10-01 ma starszą wersję ABI (`avcodec-62`), więc nawet gdyby istniał na dysku, nie pasowałby do `telem_d3d11_generic.dll` (wymaga `avcodec-63.dll` 63.x).
3. **Dokładny brakujący element integracji:**
   - Aby `Generic D3D11` (`hevc_nvenc`) mógł kodować na Pascalu (Quadro P400, sterownik `582.78`, NVENC API `13.0`), `runtime/generic/bin/avcodec-63.dll` musiałaby zostać zbudowana z nagłówkami `nv-codec-headers` kompatybilnymi z NVENC API `13.0` (lub `telem_d3d11_generic.cpp` musiałaby posiadać własną bezpośrednią implementację NVENC 13.0 jak `amf_native` dla AMD — czego w repozytorium nie ma i czego zgodnie z ograniczeniami nie wolno tworzyć ani kompilować).
   - Istniejąca `telem_nvenc_p400.dll` nie może zostać użyta w Generic GPU HUD, ponieważ implementuje zamknięty potok NVIDIA Native (`telem_nvenc_*`, Media Foundation + D3D11 + NVENC) zamiast interfejsu enkodera `tg_*` / `avcodec-63.dll`.

---

## 3. Uzupełnienie i poprawa skryptu pakującego RC1

Zgodnie z zakresem zadania zaktualizowano skrypt pakujący oraz test narzędziowy w `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1` (nie modyfikowano produkcyjnych DLL, nie usunięto żadnego FFmpeg, nie zmieniono `def_layout.json`):

1. [`C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1\tools\package_generic_gpu_hud_rc1.py`](file:///C:/_DEV/SportCamHUD_Generic_GPU_HUD_RC1/tools/package_generic_gpu_hud_rc1.py):
   - Dodano jawne listy `PASCAL_REQUIRED_RUNTIME` (`runtime/nvidia/bin/telem_nvenc_p400.dll`, `runtime/runtime_manifest.json`), `PASCAL_OPTIONAL_RUNTIME` (`telem_nvenc_p400_cull.dll`, `runtime/nvidia/ffmpeg/{ffmpeg,ffprobe}.exe`), `PASCAL_OPTIONAL_TOOLS` (`tools/build_nvenc_p400_cull.py`) oraz `PASCAL_OPTIONAL_TESTS` (`tests/test_nvidia_dll_selector.py`, `tests/test_nvidia_p400_native_integration.py`).
   - Wymuszono twardy błąd przy budowie RC, gdyby brakowało `runtime/nvidia/bin/telem_nvenc_p400.dll` lub `runtime/runtime_manifest.json`.
   - Dodano funkcję `inspect_pascal_runtime_support(root)`, która sprawdza obecność artefaktów Pascala oraz wykrywa wymóg NVENC API `13.1` (`610.00`) w `runtime/generic/bin/avcodec-63.dll` i zapisuje sekcję `pascal_support` do `RC1_VERSION.json`.
2. [`C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1\tests\test_generic_gpu_hud_rc1_tools.py`](file:///C:/_DEV/SportCamHUD_Generic_GPU_HUD_RC1/tests/test_generic_gpu_hud_rc1_tools.py):
   - Dodano test `test_package_script_tracks_pascal_runtime_and_avcodec_api_gate`.
3. [`C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1\SHA256SUMS.json`](file:///C:/_DEV/SportCamHUD_Generic_GPU_HUD_RC1/SHA256SUMS.json):
   - Zaktualizowano dwie sumy kontrolne dla zmodyfikowanych plików narzędziowych/testowych, aby weryfikator pakietu zachował pełną spójność:
     - `tools/package_generic_gpu_hud_rc1.py`: `64e5a6bf...8d0a195` -> `bdfa06f63a1cea608967bfcdd0365e420d6f0de116ab2b7ebb7b249de18cc770`
     - `tests/test_generic_gpu_hud_rc1_tools.py`: `f2232763...2a90614` -> `bd234eda61f34ee2ed852fc37dfd8b071c921303af5d62104e586c3dbef5d7ba`

---

## 4. Wyniki weryfikacji i preflightu na Quadro P400

### 4.1. Integralność pakietu i testy jednostkowe narzędzi

- `python -m pytest tests/test_generic_gpu_hud_rc1_tools.py -v` (w RC1): **`20 passed in 1.37s`** (`exit=0`).
- `python tools/verify_generic_gpu_hud_rc1.py`: **`PASS`** (`files_verified=594`, `abi="ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14 "`, `generic_abi=2`, `gpu_hud_supported=true`, `gpu_hud_default_enabled=false`).

### 4.2. Rzeczywisty wybór adaptera, DLL, FFmpeg i wynik preflightu sprzętowego

- **Adapter DXGI (`validate_generic_gpu_hud_vendor.ps1 -Vendor NVIDIA -AdapterIndex 0 -CheckOnly`):**
  - `TARGET vendor=NVIDIA adapter=NVIDIA Quadro P400 index=0 luid=00000000:0000c11e driver=32.0.15.8278 dxgi_entries=1 d3d11=True compositor=True d2d10=True d2d11=True gpu_hud=True tier=full_gpu_hud`
  - Preflight D3D11 / Direct2D 1.1 / DirectWrite / WIC: **`READY`** (sam `-CheckOnly` nie otwiera enkodera `hevc_nvenc`).
- **Preflight sprzętowego kodowania HEVC Main10 (`python -m src.ffmpeg.generic_d3d11 probe --adapter 0 --encoder hevc_nvenc --width 3840 --height 2160 --main10 1 --kbps 40000`):**
  - Wybrana DLL Generic: `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1\build\generic_gpu_hud_rc1\telem_d3d11_generic.dll`
  - Załadowane runtime FFmpeg: `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1\runtime\generic\bin\avcodec-63.dll` (`9.0.1-full_build-www.gyan.dev`)
  - Log `libavcodec` i wynik `tg_probe_encoder`:
    ```text
    [hevc_nvenc @ ...] Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0
    [hevc_nvenc @ ...] The minimum required Nvidia driver for nvenc is 610.00 or newer
    [GENERIC D3D11] ERROR -32: avcodec_open2(hevc_nvenc, p010le 3840x2160) failed: Function not implemented
    ```
  - Status preflightu kodowania HEVC Main10: **`FAIL`** (`status=-32`, `ok=false`, `opened=0`).
- **Wybór dla NVIDIA Native (`src.runtime_paths`):**
  - `detect_nvidia_gpus()` -> `Quadro P400`, `compute_cap=(6, 1)`
  - `resolve_nvidia_native_dll_selection()` -> `telem_nvenc_p400.dll` (`variant='pascal'`)
  - `get_nvidia_ffmpeg_exe()` -> fallback do `runtime/common/ffmpeg/ffmpeg.exe` (bo `runtime/nvidia/ffmpeg/` nie istnieje).

### 4.3. Eksporty A (Pillow) i B (Direct2D) oraz walidacja MP4

- **Test A (`Generic D3D11 + Pillow`):** **NIEURUCHOMIONY** (zablokowany na etapie preflightu `avcodec_open2(hevc_nvenc)` w `plan_generic_export`, `CPU/MF fallback` oraz przełączenie na `NVIDIA Native` zabronione).
- **Test B (`Generic D3D11 + Direct2D`):** **NIEURUCHOMIONY** (brak możliwości otwarcia sprzętowego enkodera `hevc_nvenc` w Generic D3D11 na P400 ze sterownikiem `582.78`).
- **FPS Pillow / Direct2D:** `N/D` / `N/D`
- **Faktyczny backend i enkoder (Generic):** `generic_d3d11` / `hevc_nvenc` -> `FAIL` w `probe_encoder` (`avcodec_open2`, status `-32`)
- **Wynik walidacji MP4:** `N/D` (nie wygenerowano pliku MP4)
- **Osierocone procesy:** `0` (`ffmpeg` / `ffprobe` nieaktywne)
- **Nienaruszoność plików bazowych:** zweryfikowano SHA-256 `runtime/generic/bin/telem_d3d11_generic.dll` (`12BFC1BE...`), `runtime/nvidia/bin/telem_nvenc_p400.dll` (`9AE958EA...`) oraz `def_layout.json` w obu katalogach.

---

## 5. Pozostałe blokady i zalecenia

1. **Blokada główna (NVENC API 13.1 vs 13.0 w `avcodec-63.dll`):**
   - Dołączony do `Generic D3D11` runtime FFmpeg 9.0.1 (`runtime/generic/bin/avcodec-63.dll`) wymaga NVENC API `13.1` (sterownik `>= 610.00`), którego sterownik `582.78` dla architektury Pascal (Quadro P400) nie udostępnia (ma API `13.0`), a sterowniki `610.00+` nie obsługują Pascala.
2. **Możliwe drogi rozwiązania (poza zakresem obecnych ograniczeń — bez kompilacji FFmpeg i bez przebudowy architektury):**
   - Jeśli Generic D3D11 + Generic GPU HUD ma wspierać karty NVIDIA Pascal (`582.78` / NVENC `13.0`), wymagane jest dostarczenie zgodnego z ABI `63/63/61` zestawu DLL `avcodec-63.dll` skompilowanego z `nv-codec-headers` dla API `<= 13.0` (np. osobny wariant w `runtime/generic/` wybierany przy wykryciu `arch == "pascal"`), **albo** dodanie w `telem_d3d11_generic.cpp` bezpośredniego enkodera NVENC API `13.0` na D3D11 (analogicznie do `amf_native`).
   - Do tego czasu na Quadro P400 produkcyjnym backendem sprzętowym pozostaje **NVIDIA Native (`telem_nvenc_p400.dll`)**, a dla Generic D3D11 status P400 to **FAIL / UNSUPPORTED**.
