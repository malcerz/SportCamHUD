# Raport: P1 — pełny probe Direct2D 1.1, kontrola toolchaina MSVC i preflight AMD/Intel

- **Data:** 2026-11-16
- **Repozytorium / Gałąź / Commit bazowy:** `C:\_DEV\SportCamHUD-generic`, `main`, `04f1c776797e0d27114340f6d0448d6a2f3596a4` (zastane niezatwierdzone zmiany zachowane; zero stagingu, commitów i pusha)
- **Środowisko sprzętowe:** AMD Ryzen 9 5950X + NVIDIA GeForce RTX 5070 Ti (Windows 11; brak fizycznych GPU AMD i Intel)
- **Status końcowy:** **PARTIAL** — probe Direct2D 1.1 / DirectWrite / WIC, zgodność ABI, izolowana kompilacja `clang-mingw`, testy WARP 1080p, wymuszona awaria D2D z cleanupem i preflight `validate_generic_gpu_hud_vendor.ps1` zakończone powodzeniem (`28 passed`, exit `0`); kompilacja **MSVC: BLOCKED** (brak pakietu C++ x64 i Windows SDK na tej maszynie); rzeczywisty sprzęt **AMD i Intel: `NOT TESTED`**.

Wykonano **0** eksportów MP4. GPU HUD pozostaje domyślnie wyłączony. Produkcyjna DLL (`runtime/generic/bin/telem_d3d11_generic.dll`, SHA-256 `12bfc1be...3eca`), `runtime/generic/ffmpeg_runtime_manifest.json`, `runtime/runtime_manifest.json`, `def_layout.json` oraz backendy NVIDIA/AMD/Intel Native pozostały nietknięte.

---

## 1. Przyczyna niepełnego probe przed poprawką

Dotychczasowy `test_d2d(ID3D11Device* dev)` w `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` weryfikował wyłącznie **Direct2D 1.0** (`D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED)` + `CreateDxgiSurfaceRenderTarget` na teksturze `B8G8R8A8_UNORM`), co dawało `d2d_ok=1` nawet wtedy, gdyby brakowało komponentów rzeczywiście wymaganych przez Generic GPU HUD:
- `IDXGIDevice` + `D2D1CreateDevice` + `ID2D1DeviceContext` (**Direct2D 1.1**),
- docelowej bitmapy `ID2D1Bitmap1` (`DXGI_FORMAT_B8G8R8A8_UNORM`, `D2D1_ALPHA_MODE_PREMULTIPLIED`, `D2D1_BITMAP_OPTIONS_TARGET`),
- wymaganych efektów D2D (`CLSID_D2D1Shadow`, `CLSID_D2D12DAffineTransform`, `CLSID_D2D1ColorMatrix`, `CLSID_D2D13DTransform`),
- **DirectWrite** (`DWriteCreateFactory(DWRITE_FACTORY_TYPE_ISOLATED)` + `IDWriteFactory3` używane przez `FontCache`),
- **WIC** (`CLSID_WICImagingFactory` + `IWICFormatConverter` pod MTA używane przez `IconCache` i `MapIndicator`),
- flagi `D3D11_CREATE_DEVICE_BGRA_SUPPORT` na urządzeniu wybranego adaptera oraz wkompilowanej obsługi `TG_ENABLE_GPU_HUD`.

Dodatkowo wcześniejszy `tools/validate_generic_gpu_hud_vendor.ps1` sprawdzał jedynie liczbę wpisów DXGI dla vendora (co przy kilku wyjściach/monitorach na jednym GPU daje fałszywą wieloznaczność), nie weryfikował gotowości GPU HUD na wybranym adapterze i wymuszał dokładnie `17` wskaźników niezależnie od layoutu.

---

## 2. Nowy zakres wykrywania możliwości i obsługa błędów

### 2.1 Probe per adapter w `telem_d3d11_generic.cpp` (`probe_d2d_capabilities`)
Dla **każdego** adaptera DXGI wyliczonego w `tg_enumerate_adapters()` — na `ID3D11Device` utworzonym na tym konkretnym adapterze (`create_device(adapter, ...)`) — probe sprawdza i rozróżnia trzy poziomy:
1. **D3D11 działa (`d3d11_ok`, `feature_level`, `compositor_ok`):** urządzenie D3D11 na wybranym adapterze, widoki planarne `NV12`/`P010` oraz `D3D11_CREATE_DEVICE_BGRA_SUPPORT` + tekstura `DXGI_FORMAT_B8G8R8A8_UNORM` (`TG_HUD_CAP_D3D11_BGRA`).
2. **Podstawowe Direct2D 1.0 działa (`d2d_ok`):** `D2D1CreateFactory` + `CreateDxgiSurfaceRenderTarget`.
3. **Pełny Generic GPU HUD dostępny (`d2d11_ok`, `gpu_hud_ok`, `gpu_hud_caps`):**
   - `TG_HUD_CAP_D3D11_BGRA` (`1<<0`): flaga `D3D11_CREATE_DEVICE_BGRA_SUPPORT` i tekstura `B8G8R8A8_UNORM` RT/SRV + `IDXGISurface1`,
   - `TG_HUD_CAP_DXGI_DEVICE` (`1<<1`): `IDXGIDevice` z wybranego `ID3D11Device`,
   - `TG_HUD_CAP_D2D1_DEVICE` (`1<<2`): `D2D1CreateDevice` (`d2d1.dll`),
   - `TG_HUD_CAP_D2D1_CONTEXT` (`1<<3`): `ID2D1Device::CreateDeviceContext`,
   - `TG_HUD_CAP_D2D1_TARGET` (`1<<4`): `CreateBitmapFromDxgiSurface` (`B8G8R8A8_UNORM`, `D2D1_ALPHA_MODE_PREMULTIPLIED`, `D2D1_BITMAP_OPTIONS_TARGET`),
   - `TG_HUD_CAP_D2D1_EFFECTS` (`1<<5`): `CLSID_D2D1Shadow`, `CLSID_D2D12DAffineTransform`, `CLSID_D2D1ColorMatrix`, `CLSID_D2D13DTransform`,
   - `TG_HUD_CAP_DWRITE` (`1<<6`): `DWriteCreateFactory(DWRITE_FACTORY_TYPE_ISOLATED)` + `IDWriteFactory3`,
   - `TG_HUD_CAP_WIC` (`1<<7`): `CLSID_WICImagingFactory` + `IWICFormatConverter` pod MTA (`CoIncrementMTAUsage`/`CoDecrementMTAUsage` z fallbackiem `CoInitializeEx`),
   - `TG_HUD_CAP_COMPILED_IN` (`1<<8`): kod zbudowany z `-DTG_ENABLE_GPU_HUD=1`.

### 2.2 Zgodność ABI `TgAdapterInfo` i zwalnianie zasobów
- Nowe pola `d2d11_ok`, `gpu_hud_ok`, `gpu_hud_caps` umieszczono w dotychczasowym `reserved[16]` (pozostało `reserved[13]`), dzięki czemu **`sizeof(TgAdapterInfo)` i wszystkie offsety pozostały identyczne** z ABI v2 produkcyjnej DLL.
- Wszystkie obiekty COM, efekty, bitmapa, konteksty, biblioteki `d2d1.dll`/`dwrite.dll`/`ole32.dll` i cookie MTA są zwalniane w odwrotnej kolejności przed wyjściem z `probe_d2d_capabilities()`; przed zwolnieniem kontekstu D3D11 w `tg_enumerate_adapters()` wykonywane jest `ClearState(); Flush();`.

### 2.3 Wymuszony GPU HUD bez cichego przełączenia na Pillow
- W `tg_gpu_hud_create()` (`src/native/generic/d3d11_generic/tg_gpu_hud.cpp`) dodano weryfikację `D3D11_CREATE_DEVICE_BGRA_SUPPORT`, formatu tekstury HUD, efektów D2D oraz `IDWriteFactory3` oraz raportowanie konkretnej przyczyny przez `tg_gpu_hud_last_error()` do `g_last_error` w `create_compositor()`.
- W `src/ffmpeg/generic_gpu_hud.py` dodano `GenericGpuHudError(RuntimeError)` i `verify_gpu_hud_readiness(lib, adapter)`, wywoływane w `plan_generic_export()` (`src/ffmpeg/generic_d3d11_exporter.py`), gdy `TELEM_GENERIC_GPU_HUD=1`. Ponieważ `GenericGpuHudError` nie dziedziczy po `GenericFallback`, brak wsparcia w DLL lub na wybranym adapterze natychmiast przerywa inicjalizację z podaniem brakujących komponentów i **nigdy nie przełącza na Pillow ani CPU**.

---

## 3. Wyniki WARP i testów wymuszonej awarii Direct2D

- **WARP offscreen 1080p (`tools/generic_gpu_hud_portability_probe.py ... --size 1920x1080 --driver warp`):**
  - Exit code: **`0`** (`Microsoft Basic Render Driver`, `vendor=0x1414`, `feature=0xb000`).
  - `active_count=17`, `synthetic_tiles=25`, `changed_pixels=81619`, `premultiplied_alpha=PASS`, `remove_indicators_clears_target=PASS`.
  - Wymuszona awaria `TELEM_GENERIC_TEST_D2D_FAIL=1`: `[GENERIC HUD OFFSCREEN] create failed: Direct2D 1.1 fault injected (TELEM_GENERIC_TEST_D2D_FAIL=1)`, otwarcie zwróciło `0`, po zdjęciu flagi ponowne otwarcie i render przeszły (`init_failure_and_recovery=PASS`).
  - Inspekcja wizualna `scratch/generic_gpu_hud_d2d11_probe_20261116/warp_1080/warp_1.png`: wszystkie 17 wskaźników czytelne i poprawnie rozmieszczone.
- **Test wielokrotnego cleanupu na WARP (5 cykli `TELEM_GENERIC_TEST_D2D_FAIL=1` -> fail -> recovery -> `tg_hud_offscreen_close`):**
  - Liczba uchwytów procesu: `before=461`, `after=461`, **`delta=0`** (brak wycieku uchwytów po naszej ścieżce fail/recovery/cleanup).
  - 5-krotne wywołanie `tg_enumerate_adapters()` zakończone bez błędu (`before=429`, `after=459`, `delta=+30` = znane `+2` uchwyty/wywołanie z `nvspcap64.dll` na 3 wpisach RTX HW D2D).
- **Testy jednostkowe (`pytest` — 6 plików, bez pełnego `pytest`):**
  - `python -m pytest tests/test_generic_gpu_hud_d2d11_probe.py tests/test_generic_gpu_hud_prototype.py tests/test_generic_gpu_hud_gauge_battery.py tests/test_generic_gpu_hud_build_safety.py tests/test_generic_nvenc_and_cpu_power_fix.py tests/test_generic_eof_sentinel_cancel.py -v` -> **`28 passed in 16.02s`**, exit code **`0`**.
  - `test_d2d11_probe_failure_distinguishes_tiers_and_refuses_pillow_fallback`: przy `TELEM_GENERIC_TEST_D2D_FAIL=1` probe na RTX raportuje `d3d11_ok=1`, `basic_d2d_ok=True`, `d2d11_ok=False`, `gpu_hud_ok=False`, `gpu_hud_tier='basic_d2d_only'`, a `verify_gpu_hud_readiness()` rzuca `GenericGpuHudError` z listą brakujących możliwości i komunikatem `"Pillow fallback is disabled"`.

---

## 4. Dostępne toolchainy i status kompilacji

### 4.1 Wykryte instalacje na komputerze (bez modyfikacji systemu/VS)
Przeszukano `vswhere.exe -all -products *`, standardowe katalogi `Program Files` / `Program Files (x86)` dla VS 2019/2022/2026/BuildTools, `Windows Kits\10`, wpisy rejestru `Installed Roots` i `SxS\VS7`, zmienne środowiskowe oraz `PATH` (`tools/build_generic_d3d11.py --check-toolchain`):
- **Visual Studio Community 2026 (`18.7.11903.348`, `H:\Dysk512\VS`):** zawiera jedynie IDE oraz `VC\Redist\MSVC\14.51.36231`; **brak** `VC\Tools\MSVC`, `cl.exe`, `vcvars64.bat`, `link.exe`, `lib.exe`, `dumpbin.exe`.
- **`C:\Program Files (x86)\Microsoft Visual Studio\2019`:** pusty katalog.
- **Visual Studio / Build Tools 2022:** nie zainstalowane.
- **`C:\Program Files (x86)\Windows Kits\10`:** zawiera wyłącznie `UnionMetadata\Facade\Windows.WinMD`; **brak** katalogów `Include/` (`d2d1_1.h`, `dwrite_3.h`, `wincodec.h`) i `Lib/` (`d2d1.lib`, `d3d11.lib`), brak klucza `KitsRoot10` w rejestrze.
- **Dostępne toolchainy GNU/LLVM:**
  - WinLibs LLVM/MinGW UCRT x64 (`clang++.EXE`, `g++.exe`, `gendef.exe`, `dlltool.exe` w `WinGet\Packages\BrechtSanders.WinLibs.POSIX.UCRT.LLVM...`),
  - `scratch\toolchains\llvm\llvm-mingw-20261006-ucrt-x86_64`.

### 4.2 Status kompilacji MSVC — **BLOCKED (exit `1`)**
`python tools/build_generic_d3d11.py --gpu-hud --output-dir build/generic_gpu_hud_cross_vendor_msvc` zakończono kodem **`1`** z komunikatem:
`MSVC x64 C++ toolchain incomplete; missing: vcvars64.bat (Microsoft.VisualStudio.Component.VC.Tools.x86.x64), cl.exe x64 compiler, Windows 10/11 SDK (um headers/x64 libs, e.g. d2d1_1.h / d2d1.lib), link.exe, lib.exe, dumpbin.exe`.
Niczego nie instalowano ani nie zmieniano w konfiguracji VS.

### 4.3 Status kompilacji `clang-mingw` — **PASS (exit `0`)**
Zbudowano obie izolowane biblioteki testowe (bez ruszania `runtime/`):
- `build/generic_d3d11_clang/telem_d3d11_generic.dll`: SHA-256 `322457f63ecb0173124c760835bf8de8cdb456cc5b7b21e1b58eed6befd7c25e`, `tg_verify_libav_abi rc=0`
- `build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll`: SHA-256 `67d78154778d76642496e3bc3a85a29954842f318eacc15e28d06b87062b2c6a`, `tg_verify_libav_abi rc=0`

---

## 5. Wynik kontroli ABI, zależności i pakowania

Zweryfikowano `build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll` (`scratch/generic_gpu_hud_d2d11_probe_20261116/binary_and_probe_audit.json`):
- **Architektura PE:** `0x8664` (x64).
- **Bazowe ABI Generic v2:** `tg_get_abi_version() == 2`; produkcyjna DLL (`runtime/generic/bin/telem_d3d11_generic.dll`) zachowuje pełną zgodność z rozszerzonym `TgAdapterInfo` (test `test_adapter_info_abi_compatible_with_production_and_isolated_dll` PASS).
- **Eksporty:** `31` symboli (`16` bazowych + `15` addytywnych `tg_hud_*`; `tg_hud_is_supported() == 1`).
- **FFmpeg ABI & separacja runtime:** `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`. Wszystkie załadowane DLL FFmpeg (`avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `swresample-7.dll`) pochodzą wyłącznie z `runtime/generic/bin/`.
- **Importy:** `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `d2d1.dll`, `d3d11.dll`, `DWrite.dll`, `dxgi.dll`, `GDI32.dll`, `KERNEL32.dll`, `ole32.dll`, `api-ms-win-crt-*.dll`. Brak jakichkolwiek zależności od CUDA, NVENC, NVML czy NVCUVID.
- **Zgodność z wyborem AMD AMF / Intel QSV:** przy ładowaniu izolowanej DLL `clang-mingw` aktywują się hooki QSV (`[GENERIC D3D11] Intel QSV compatibility hooks active: qsv_loader_isolation, d3d11_bind_fix`); logika `VENDOR_ENCODERS` (`hevc_amf`/`amf_native` dla `0x1002`/`0x1022`, `hevc_qsv` dla `0x8086`) pozostała nienaruszona.
- **Problemy pakowania (bez zmian w manifestach):**
  1. `runtime/runtime_manifest.json` nie zawiera jeszcze sekcji `generic`, a istniejący test `test_portable_runtime_manifest` zgłasza brak `runtime/intel/bin/avcodec-63.dll` (w runtime współdzielonym z `generic/bin/`).
  2. Brak kopii testowej zbudowanej toolchainem MSVC do czasu doinstalowania C++ x64 Build Tools i Windows 10/11 SDK na stanowisku budującym.

---

## 6. Gotowość narzędzia testowego AMD / Intel (`tools/validate_generic_gpu_hud_vendor.ps1`)

Skrypt zaktualizowano i zweryfikowano:
- **Deduplikacja fizycznego GPU:** używa `group_physical_adapters()` (`src/ffmpeg/generic_d3d11.py`), grupując zduplikowane wpisy DXGI tego samego fizycznego GPU po tożsamości PCI (`vendor_id`, `device_id`, `subsys_id`, `revision`, `name`, `dedicated_video_memory`), zamiast odrzucać konfiguracje wielomonitorowe/wirtualne (na maszynie testowej 3 wpisy DXGI RTX 5070 Ti poprawnie redukują się do 1 fizycznego GPU).
- **Weryfikacja pełnych możliwości GPU HUD:** sprawdza `dll_supports_gpu_hud` oraz `explain_gpu_hud_support` (`d3d11_ok`, `compositor_ok`, `d2d_ok`, `d2d11_ok`, `gpu_hud_ok`, `gpu_hud_tier`), wypisuje rzeczywistego vendora, nazwę adaptera, indeks, LUID i wersję sterownika.
- **Rozróżnienie statusów i kodów wyjścia:**
  - `0` — `CheckOnly` gotowy (`$Vendor NOT TESTED (CheckOnly)`) lub eksport zakończony przed przeglądem `dump/`,
  - `1` — `FAIL` (błąd preflightu, eksportu, osierocone procesy, niezgodny backend/enkoder, błędny `ffprobe` lub brak `LIVE MUX`),
  - `2` — `NOT TESTED` (0 fizycznych adapterów danego vendora lub >1 różne fizyczne GPU bez `-AdapterIndex`),
  - `3` — `UNSUPPORTED` (adapter jest obecny, ale brak `d3d11_ok`/`compositor_ok`/`gpu_hud_ok` lub DLL nie ma `tg_hud_is_supported`; eksport nie jest uruchamiany).
- **Brak sztywnego wymogu 17 wskaźników:** weryfikuje `hud_render_mode == 'GPU_D2D1'`, `gpu_hud_active == true`, `indicators_submitted > 0` oraz `indicators_active == indicators_submitted`.
- **Wynik preflightu na maszynie agenta:**
  - `AMD`: exit **`2`** (`AMD NOT TESTED: 0 physical AMD adapters found (present hardware: NVIDIA:NVIDIA GeForce RTX 5070 Ti@0; ...)`).
  - `Intel`: exit **`2`** (`Intel NOT TESTED: 0 physical Intel adapters found (present hardware: NVIDIA:NVIDIA GeForce RTX 5070 Ti@0; ...)`).
  - Naprawiono również przekazywanie wielolinijkowego skryptu Pythona w PowerShellu przez stdin (`$code | & python - $Vendor`), eliminując ucinanie cudzysłowów przez parser argumentów Windows.

---

## 7. Zmienione pliki i artefakty

| Plik | Zmiana |
|---|---|
| `src/native/generic/d3d11_generic/telem_d3d11_generic.h` | Pola `d2d11_ok`, `gpu_hud_ok`, `gpu_hud_caps` w `reserved[16]` (bez zmiany `sizeof(TgAdapterInfo)`), flagi `TG_HUD_CAP_*` |
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` | `probe_d2d_capabilities()` (D3D11 BGRA, D2D1.0, D2D1.1, bitmapa BGRA premul, 4 efekty, DirectWrite ISOLATED/Factory3, WIC pod MTA, pełny cleanup); szczegółowy błąd `tg_gpu_hud_last_error()` w `create_compositor()` |
| `src/native/generic/d3d11_generic/tg_gpu_hud.h` / `.cpp` | `tg_gpu_hud_last_error()`, kontrola `BGRA_SUPPORT`, formatu tekstury, efektów D2D i `IDWriteFactory3`, logowanie przyczyny w offscreen |
| `src/ffmpeg/generic_d3d11.py` | Rozszerzenie `TgAdapterInfo` bez zmiany rozmiaru, `AdapterCaps.{basic_d2d_ok,d2d11_ok,gpu_hud_ok,gpu_hud_tier,gpu_hud_missing_caps}`, `explain_gpu_hud_support()`, `group_physical_adapters()` |
| `src/ffmpeg/generic_gpu_hud.py` / `generic_d3d11_exporter.py` | `GenericGpuHudError`, `verify_gpu_hud_readiness()` w `plan_generic_export()` — jawna odmowa bez fallbacku Pillow/CPU |
| `tools/build_generic_d3d11.py` | `inspect_msvc_toolchain()` i `--check-toolchain` (raport brakujących składników bez modyfikacji VS) |
| `tools/validate_generic_gpu_hud_vendor.ps1` | Deduplikacja fizycznego GPU, kontrola pełnego GPU HUD, rozróżnienie `NOT TESTED`/`UNSUPPORTED`/`FAIL`, elastyczne sprawdzanie liczby wskaźników, `stdin` do `python -` |
| `tests/test_generic_gpu_hud_d2d11_probe.py` | 4 nowe testy probe D2D1.1, ABI, odmowy fallbacku Pillow, deduplikacji DXGI i preflightu |
| `build/generic_d3d11_clang/` i `build/generic_gpu_hud_cross_vendor_clang/` | Przebudowane izolowane DLL `clang-mingw` (`ABI_OK`) |
| `scratch/generic_gpu_hud_d2d11_probe_20261116/` | Backupy przed zmianami, logi/PNG WARP 1080p, `binary_and_probe_audit.json` |

---

## 8. Rzeczywiste blokady i status końcowy

1. **Brak sprzętu AMD Radeon i Intel UHD/Iris Xe na maszynie agenta** (`NOT TESTED`) — rzeczywiste testy eksportu 120 klatek wymagają uruchomienia `tools/validate_generic_gpu_hud_vendor.ps1` na docelowych komputerach AMD i Intel.
2. **Brak kompilatora MSVC C++ x64 i Windows 10/11 SDK na maszynie agenta** (`MSVC: BLOCKED`).

- **Ocena etapu:** **PARTIAL** (wszystkie programowe blokady po stronie probe Direct2D 1.1, wymuszenia błędów bez cichego fallbacku, ABI, kontroli toolchaina oraz preflightu AMD/Intel zostały zamknięte i zweryfikowane; do pełnego zamknięcia P1 brakuje jedynie kompilacji na maszynie z MSVC oraz wykonania po jednym krótkim eksporcie na prawdziwym GPU AMD i Intel).
