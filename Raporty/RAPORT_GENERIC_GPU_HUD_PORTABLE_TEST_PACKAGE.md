# Raport: Przenośny pakiet testowy Generic GPU HUD dla AMD i Intel

- **Data:** 2026-11-16
- **Repozytorium / Gałąź / Commit bazowy:** `C:\_DEV\SportCamHUD-generic`, `main`, `04f1c776797e0d27114340f6d0448d6a2f3596a4` *(pakiet spakowano z faktycznego working tree zawierającego lokalne niezacommitowane poprawki)*
- **Środowisko przygotowania:** AMD Ryzen 9 5950X + NVIDIA GeForce RTX 5070 Ti (Windows 11, Python 3.10.11 x64)
- **Pakiet wyjściowy:** `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`
- **Status przygotowania i walidacji pakietu ZIP:** **PASS** *(testy sprzętowe AMD Radeon i Intel UHD/Iris Xe: **NOT TESTED** na tej maszynie — brak sprzętu)*

Wykonano **0** eksportów MP4 na RTX. GPU HUD pozostaje domyślnie wyłączony. Produkcyjna DLL (`runtime/generic/bin/telem_d3d11_generic.dll`), `def_layout.json`, `AGENTS.md` oraz oryginalne nagrania/telemetria pozostały nietknięte.

---

## 1. Rozmiar i integralność pakietu

- **Ścieżka:** `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`
- **Rozmiar ZIP:** **`273 034 282` bajtów** (`260,39 MiB` / `273,0 MB`)
- **Rozmiar po rozpakowaniu:** **`709 227 846` bajtów** (`676,37 MiB`)
- **Liczba plików w archiwum:** **`401`** (w tym `MANIFEST_SHA256.json` i `MANIFEST_SHA256.sha256`)
- **SHA-256 pliku ZIP:** `03b63cabca6d7e40b0d7a114039ce91cfe294e377839bc4c6eefee3351eb27d7`

---

## 2. Zawartość pakietu

1. **Aktualny kod aplikacji z working tree (`src/`, pliki główne):**
   - `SportCamHUD.py`, `TeleMGP.py`, `telemetry_fit.py`, `telemetry_gpx.py`, `pyproject.toml`, `README.md`, `def_layout.json`
   - wszystkie moduły Pythona w `src/` (w tym zmodyfikowane/nowe: `src/ffmpeg/generic_gpu_hud.py`, `src/ffmpeg/generic_d3d11.py`, `src/ffmpeg/generic_d3d11_exporter.py`, `src/ffmpeg/streaming.py`, `src/ffmpeg/generic_stage_timing.py`, `src/gui/qt/main_window.py`, `src/gui/qt/_mixins/playback_mixin.py`)
   - zasoby GUI/HUD: `assets/SportCam.ico`, `presets/*.json`, `wzor/rower_ico.png`, `src/assets/icons/png/*.png`
   - źródła natywne Generic D3D11 + GPU HUD + nagłówki wskaźników/AMF (`src/native/generic/d3d11_generic/*`, `src/native/nvidia/d3d11_nvenc_pipeline/include/telem_nvenc_api.h`, `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/*`, `src/native/amd/d3d11_amf_pipeline/include/AMF/*`).
2. **Izolowana testowa DLL GPU HUD (poza `runtime/`):**
   - `test_dll/telem_d3d11_generic.dll` (kompilacja `clang-mingw`, SHA-256 `67d78154778d76642496e3bc3a85a29954842f318eacc15e28d06b87062b2c6a`)
   - `test_dll/telem_d3d11_generic.build.json`
3. **Runtime Generic i wspólny (bez mieszania bibliotek vendorów):**
   - `runtime/generic/bin/telem_d3d11_generic.dll` (nietknięta DLL produkcyjna ABI v2, SHA-256 `12bfc1be...3eca` — domyślnie bez GPU HUD)
   - `runtime/generic/bin/telem_trackup_rotate.dll`
   - `runtime/generic/bin/{avcodec-63.dll, avformat-63.dll, avutil-61.dll, swresample-7.dll, swscale-10.dll}` + `runtime/generic/ffmpeg_runtime_manifest.json`
   - `runtime/common/ffmpeg/{ffmpeg.exe, ffprobe.exe}` oraz `runtime/common/licenses/README.txt`
   - `libmpv-2.dll` w katalogu głównym (wymagane przez `MainWindow` / `python-mpv`)
   - `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` oraz `runtime/telemetry_parser/`
4. **Narzędzia testowe i dokumentacja:**
   - `tools/validate_generic_gpu_hud_vendor.ps1` (z dodanym zapisem `summary.json`)
   - `tools/cut_export_probe.py`, `tools/generic_gpu_hud_portability_probe.py`, `tools/build_generic_d3d11.py`, `tools/build_generic_d3d11_clang.py`
   - `TEST_AMD.md`, `TEST_INTEL.md`, `ENVIRONMENT_REQUIREMENTS.md`
   - `MANIFEST_SHA256.json` i `MANIFEST_SHA256.sha256`
5. **Wykluczone celowo:** brak plików `.mp4`, `.fit`, `.gpx`, `.git`, `scratch/`, `cache/`, `__pycache__/`, `.pyc`, plików logów, kopii `.bak*`, ustawień użytkownika, sekretów/tokenów oraz bibliotek `telem_amd_native.dll` / `telem_intel_native.dll` / `telem_nvenc_*.dll`.

---

## 3. Wyniki weryfikacji zależności i kompletności (po rozpakowaniu ZIP)

Rozpakowano `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` do izolowanego katalogu `scratch/generic_gpu_hud_package_20261116/extracted_verify/` i wykonano niezależną walidację (`verify_package.py`, exit code **`0`**):

| Kontrola w rozpakowanym pakiecie | Wynik | Szczegóły |
|---|---|---|
| Integralność plików vs `MANIFEST_SHA256.json` / `.sha256` | **PASS** | `401/401` plików, wszystkie rozmiary i sumy SHA-256 zgodne |
| Wykluczenie plików zakazanych i obcych DLL | **PASS** | `0` naruszeń (`.mp4`, `.fit`, `.gpx`, `.git`, `scratch`, `__pycache__`, `.bak`, vendor DLL) |
| Weryfikacja `ffmpeg_runtime_manifest.json` | **PASS** | `5/5` bibliotek FFmpeg 9.0.1 zgodnych z manifestem |
| `ffmpeg.exe -version` i `ffprobe.exe -version` | **PASS** | oba pliki wykonywalne uruchamiają się z katalogu rozpakowanego (exit `0`) |
| Importy aplikacji, `fitparse`, `telemetry_fit`, `libmpv-2.dll` | **PASS** | `SportCamHUD`, `AppController`, `MainWindow`, `playback_mixin._MPV_AVAILABLE == True`, `generic_gpu_hud_enabled() == False` |
| Render WARP 720p rot180 legacy ze ścieżek względnych | **PASS** | `generic_gpu_hud_portability_probe.py --dll test_dll/telem_d3d11_generic.dll --size 1280x720 --rot180 --legacy` → exit `0` |
| Parser parametrów `validate_generic_gpu_hud_vendor.ps1` | **PASS** | `-Vendor AMD -CheckOnly` (`rc=2`), `-Vendor Intel -CheckOnly` (`rc=2`), `-Vendor NVIDIA` (odrzucony), `-Dll runtime/...` (odrzucony komunikatem `outside runtime`), brakująca DLL (odrzucona) |

---

## 4. Status ABI i importów testowej DLL (`test_dll/telem_d3d11_generic.dll`)

- **Architektura PE:** `0x8664` (x64).
- **Importy:** `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `d2d1.dll`, `d3d11.dll`, `DWrite.dll`, `dxgi.dll`, `GDI32.dll`, `KERNEL32.dll`, `ole32.dll`, UCRT (`api-ms-win-crt-*.dll`). Brak zależności od CUDA, NVENC, NVML czy `VCRUNTIME140.dll`.
- **Eksporty:** `31` symboli (Generic ABI v2 + `15` addytywnych `tg_hud_*`; `tg_hud_is_supported() == 1`).
- **Kontrola `tg_verify_libav_abi()` w rozpakowanym pakiecie:** `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`, przy czym `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll` i `swresample-7.dll` załadowały się wyłącznie z rozpakowanego `runtime/generic/bin/`.

---

## 5. Status przygotowania testów AMD i Intel

- **AMD Radeon:** **NOT TESTED** na tej maszynie (brak fizycznego GPU AMD; preflight z rozpakowanego ZIP zwrócił `AMD NOT TESTED`, exit `2`). Pełna procedura krok po kroku w `TEST_AMD.md`.
- **Intel UHD / Iris Xe:** **NOT TESTED** na tej maszynie (brak fizycznego GPU Intel; preflight z rozpakowanego ZIP zwrócił `Intel NOT TESTED`, exit `2`). Pełna procedura krok po kroku w `TEST_INTEL.md`.
- **Tryb testowy:** używa wyłącznie istniejącego `tools/validate_generic_gpu_hud_vendor.ps1` z jawnym podaniem `-Video`, `-Fit`, `-OutputDir`, ustawieniem `TELEM_GENERIC_GPU_HUD=1`, `TELEM_GENERIC_DLL_OVERRIDE`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, izolowanym `TELEM_CONFIG_DIR`, limitem `120` klatek i zapisem `summary.json` / `result.json` / `generic_stats.json` / `ffprobe.json` / `dump/` w osobnym katalogu wynikowym.

---

## 6. Rzeczywiste wymagania środowiskowe i ograniczenia

1. **Pakiet NIE jest samowystarczalnym instalatorem bez Pythona:** docelowy komputer z Windows 10/11 x64 wymaga zainstalowanego **Pythona 3.10–3.14 x64** oraz pakietów `pip`: `PySide6`, `numpy`, `Pillow`, `opencv-python`, `fitparse`, `python-mpv`, `requests` (opcjonalnie `psutil`, `orjson`, `gpxpy`).
2. **Wymagania natywne/systemowe na docelowym komputerze:** aktualne sterowniki AMD Adrenalin lub Intel Graphics z obsługą Direct2D 1.1 + AMF/QSV HEVC Main10 oraz Microsoft Visual C++ Redistributable 2015–2022 x64 (dla `telem_trackup_rotate.dll` i `telem_gpmf_native.pyd`).
3. **Zgodność ABI `.pyd`:** `telem_gpmf_native.pyd` i `telemetry_parser.cp314-win_amd64.pyd` są skompilowane pod Python 3.14 x64; na Pythonie 3.10–3.13 parser GPMF przechodzi automatycznie na implementację czysto pythonową (wystarczającą dla MP4 + FIT), natomiast kamery DJI Action wymagają Pythona 3.14 x64.
4. **Brak weryfikacji sprzętowej AMF/QSV** na obecnym stanowisku (karta RTX 5070 Ti; zgodnie z ograniczeniem wykonano zero eksportów MP4).
5. **Uwaga z walidacji importów:** w `src/gui/qt/controller.py` (linia 59) wczesny `import mpv` przed załadowaniem `PlaybackMixin` daje lokalną flagę `controller._MPV_AVAILABLE=False`, natomiast właściwe sprawdzenie aplikacji (`MainWindow.check_mpv_availability()` z `playback_mixin._MPV_AVAILABLE`) ładuje `libmpv-2.dll` poprawnie z katalogu pakietu.

---

## 7. Podsumowanie końcowe

- **Przygotowanie i walidacja pakietu `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`:** **PASS** (`273 034 282` B, `401` plików, SHA-256 i ABI zweryfikowane po rozpakowaniu).
- **Testy sprzętowe AMD Radeon i Intel UHD/Iris Xe:** **NOT TESTED** (gotowe do uruchomienia na docelowych komputerach zgodnie z `TEST_AMD.md` i `TEST_INTEL.md`).
