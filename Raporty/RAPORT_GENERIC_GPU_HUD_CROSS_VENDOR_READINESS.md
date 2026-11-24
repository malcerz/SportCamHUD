# Raport: P1 — walidacja przenośności Generic GPU HUD Direct2D na AMD i Intel

- **Data:** 2026-11-16
- **Repozytorium / Gałąź / Commit bazowy:** `C:\_DEV\SportCamHUD-generic`, `main`, `04f1c776797e0d27114340f6d0448d6a2f3596a4` (working tree z zastanymi niezatwierdzonymi zmianami; brak stagingu, commitów i pusha)
- **Środowisko sprzętowe:** AMD Ryzen 9 5950X + NVIDIA GeForce RTX 5070 Ti (Windows 11, brak fizycznych kart AMD i Intel)
- **Status końcowy:** **PARTIAL** — audyt przenośności, izolowana budowa `clang-mingw`, testy ABI, jednostkowe, bezpieczeństwa builda, fallbacku oraz syntetyczne renderowanie WARP (`1920x1080`, `1280x720` rot180 legacy + Qt shutdown) zakończone powodzeniem (`exit=0`); **MSVC build: BLOCKED** (brak narzędzi C++ x64 / Windows SDK w VS 2026); **AMD Radeon i Intel UHD/Iris Xe: `NOT TESTED`** (brak sprzętu).

GPU HUD pozostaje **domyślnie wyłączony** (`TELEM_GENERIC_GPU_HUD` OFF). Produkcyjna DLL (`runtime/generic/bin/telem_d3d11_generic.dll`), `runtime/generic/ffmpeg_runtime_manifest.json`, `def_layout.json` oraz backendy NVIDIA/AMD/Intel Native pozostały nienaruszone. Nie uruchomiono żadnych nowych eksportów na RTX.

---

## 1. Wynik audytu zależności i przenośności (ETAP 1)

Przeanalizowano kod `src/native/generic/d3d11_generic/tg_gpu_hud.h/.cpp`, `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp`, współdzielone klasy wskaźników `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/*.cpp`, warstwę Pythona `src/ffmpeg/generic_gpu_hud.py`, `src/ffmpeg/generic_d3d11.py`, `src/ffmpeg/generic_d3d11_exporter.py`, `src/ffmpeg/streaming.py` oraz tabelę importów/eksportów zbudowanej izolowanej DLL (`scratch/generic_gpu_hud_cross_vendor_20261116/binary_audit.json`).

### 1.1 Zależności Direct2D / DirectWrite / WIC i brak powiązań z NVIDIA
- **Brak zależności od CUDA, NVENC i NVML w rendererze:** przeszukanie źródeł `tg_gpu_hud.*` i `indicators/*.{h,cpp}` potwierdziło brak jakichkolwiek odwołań do CUDA, NVENC, NVML lub NVCUVID. Jedynym współdzielonym nagłówkiem z katalogu `nvidia` jest neutralny kontrakt POD C `telem_nvenc_api.h` (`TelemFrameState`, `TelemIndicatorDesc`).
- **Tabela importów PE (`x86_64`) izolowanej DLL (`build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll`):**
  - Systemowe API Windows: `d3d11.dll`, `dxgi.dll`, `d2d1.dll`, `DWrite.dll`, `GDI32.dll`, `ole32.dll`, `KERNEL32.dll`, `api-ms-win-crt-*.dll` (UCRT).
  - Runtime FFmpeg (wyłącznie z `runtime/generic/bin/`): `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`.
  - Brak importów `nv*`, `cuda*`, `amf*`, `libmfx*` / `vpl*` (AMF dla `amf_native` jest ładowane dynamicznie przez `LoadLibraryW(L"amfrt64.dll")` tylko przy wyborze enkodera `amf_native`; `d3d11.dll`/`d2d1.dll`/`DWrite.dll`/`d3dcompiler_47.dll` pochodzą z systemu Windows).
- **WIC (Windows Imaging Component):** `IconCache::Init()` i `MapIndicator::DecodeTileToBitmap()` tworzą `CLSID_WICImagingFactory` przez `CoCreateInstance(..., CLSCTX_INPROC_SERVER)` i dekodują obrazy do `GUID_WICPixelFormat32bppPBGRA`.
  - *Uwaga porządkowa:* `icon_cache.cpp` ma w listach ścieżek awaryjnych stare wpisy (`C:/_DEV/SportCamHUD/...`, `H:/_Dev/BikeRideHUD/...`) po względnym `src/assets/icons/png/`. Przy uruchomieniu z katalogu projektu lub z `upload_ref_text_icons` nie stanowi to blokady, lecz warto posprzątać przed wdrożeniem produkcyjnym.

### 1.2 Urządzenie D3D11, `BGRA_SUPPORT`, `B8G8R8A8_UNORM` i premultiplied alpha
- `create_device()` w `telem_d3d11_generic.cpp` tworzy urządzenie na adapterze DXGI wybranym przez `open_device()` z flagą `D3D11_CREATE_DEVICE_BGRA_SUPPORT` (oraz `D3D11_CREATE_DEVICE_VIDEO_SUPPORT`, z fallbackiem bez flagi video i bez FL 11.1 na starszych runtime'ach), a `ID3D10Multithread::SetMultithreadProtected(TRUE)` jest włączone na kontekście.
- W trybie `p->gpu_hud` (`create_compositor()`, linia 1460):
  - `hud_tex` powstaje z formatem `DXGI_FORMAT_B8G8R8A8_UNORM` i flagami `D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_RENDER_TARGET`.
  - `tg_gpu_hud_create()` pobiera `IDXGIDevice` z tego samego urządzenia D3D11, tworzy `ID2D1Device` (`D2D1CreateDevice`), `ID2D1DeviceContext`, pobiera `IDXGISurface1` z `hud_tex` i tworzy docelową bitmapę `ID2D1Bitmap1` z `DXGI_FORMAT_B8G8R8A8_UNORM` oraz `D2D1_ALPHA_MODE_PREMULTIPLIED`.
  - Kompozytor HLSL kompiluje `PS_Y` i `PS_UV` z `TG_HUD_PREMUL=1`, dzięki czemu `hud_at()` wykonuje odprzemnożenie `v.rgb = saturate(v.rgb / v.a)` (dla `v.a > 0.5/255.0`) przed konwersją BT.2020/BT.709 i mieszaniem z płaszczyznami YUV.

### 1.3 Obsługa Direct2D przy różnych sterownikach i zwalnianie zasobów
- `tg_enumerate_adapters()` sonduje `info->d2d_ok = test_d2d(dev)`, ale `test_d2d()` sprawdza jedynie D2D 1.0 (`D2D1CreateFactory` + `CreateDxgiSurfaceRenderTarget`), natomiast właściwy renderer GPU HUD używa D2D 1.1 (`D2D1CreateDevice`, `ID2D1DeviceContext`), efektów D2D (`CLSID_D2D1Shadow`, `CLSID_D2D1ColorMatrix`, `CLSID_D2D13DPerspectiveTransform`), `DWriteCreateFactory(DWRITE_FACTORY_TYPE_ISOLATED)` (`IDWriteFactory3`) oraz WIC. W razie braku którejkolwiek z tych funkcji na docelowym sterowniku `tg_gpu_hud_create()` lub `SetIndicators()` zgłosi błąd w runtime zamiast przełączyć się po cichu na CPU.
- **Zwalnianie zasobów (`tg_gpu_hud_destroy`):** utrzymuje procesowe MTA przez `CoIncrementMTAUsage` / `CoDecrementMTAUsage` (bezpieczne między wątkami open/step/finish), jawne `LoadLibraryW`/`FreeLibrary` dla `d2d1.dll` i `dwrite.dll` po zniszczeniu obiektów COM i destruktorach cache'ów oraz `DWRITE_FACTORY_TYPE_ISOLATED`. `release_pipeline()` wywołuje `tg_gpu_hud_destroy(&p->gpu_hud_ctx)` przed zwolnieniem `hud_srv`, `hud_tex`, `ctx` i `dev`.
- **Uwaga o proporcjach obrazu:** `tg_gpu_hud_render_frame()` skaluje układ współrzędnych 3840×2160 macierzą `Scale(hud_w/3840.0f, hud_h/2160.0f)` — poprawne dla formatów 16:9 (`3840x2160`, `1920x1080`, `1280x720`), ale dla proporcji innych niż 16:9 (np. wideo pionowe) spowodowałoby rozciągnięcie niejednorodne.

### 1.4 HEVC Main10 / HLG oraz współpraca z enkoderami AMD i Intel (audyt kodu)
- Kompozytor Generic renderuje warstwę końcową do `DXGI_FORMAT_P010` (`main10=1`, HLG BT.2020 `arib-std-b67`) lub `DXGI_FORMAT_NV12` (`main10=0`, BT.709) niezależnie od trybu HUD (`GPU_D2D1` vs `CPU_PILLOW_RGBA`) i przekazuje te same powierzchnie D3D11/QSV/AMF do enkodera.
- **AMD (`hevc_amf` / `amf_native`):** w kodzie `amf_native` (`amf_open` / `amf_submit`) używa `AMF_RING` tekstur `P010`/`NV12` na tym samym `ID3D11Device` oraz `g_base_array=true` (odczyt bezpośrednio z SRV dekodera D3D11VA); `hevc_amf` używa `AV_PIX_FMT_D3D11` z `av_hwframe_ctx`. Współpraca obu z `GPU_D2D1` nie była weryfikowana na sprzęcie AMD (`NOT TESTED`).
- **Intel (`hevc_qsv`):** wymaga wyprowadzenia kontekstu `AV_HWDEVICE_TYPE_QSV` / `AV_PIX_FMT_QSV` (`AV_HWFRAME_MAP_DIRECT`) oraz patchy IAT z `generic_d3d11.py` (`qsv_loader_isolation`, `d3d11_bind_fix`). Weryfikacja w tym zadaniu potwierdziła, że `_install_qsv_compatibility_hooks()` aktywuje się poprawnie również na izolowanej DLL `clang-mingw` (`[GENERIC D3D11] Intel QSV compatibility hooks active: qsv_loader_isolation, d3d11_bind_fix`), lecz sam eksport QSV pozostaje `NOT TESTED`.

---

## 2. Status budowy MSVC i izolowanej DLL testowej (ETAP 2)

| Ścieżka budowy | Status | Szczegóły |
|---|---|---|
| **Produkcyjny toolchain MSVC (`tools/build_generic_d3d11.py`)** | **BLOCKED (exit `1`)** | Skrypt rozszerzono o wykrywanie przez `vswhere.exe`, flagę `--gpu-hud` wymagającą izolowanego `--output-dir` poza `runtime/`, `--vcvars` oraz zapis `.build.json`. Na tej maszynie zainstalowane jest Visual Studio Community 2026 (`18.7.11903.348` w `H:\Dysk512\VS`) **bez** komponentu `Microsoft.VisualStudio.Component.VC.Tools.x86.x64` (`vcvars64.bat`) ani Windows SDK. Kompilacja MSVC kończy się komunikatem: `MSVC x64 C++ tools/vcvars64.bat not found (an IDE-only installation is insufficient)`. |
| **Izolowana budowa `clang-mingw` (`tools/build_generic_d3d11_clang.py`)** | **PASS (exit `0`)** | Zbudowano do izolowanego katalogu `build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll` (SHA-256: `bd48b42d2c25195dc2c9bdbafc716d12f24956bcc2b4a327336ed137107636ff`, plik pochodzenia `telem_d3d11_generic.build.json`). |
| **Kontrola ABI (`tg_verify_libav_abi`)** | **PASS (`rc=0`)** | `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`. |
| **Eksporty i zależności** | **PASS** | 31 eksportów (16 bazowych Generic ABI v2 + 15 addytywnych `tg_hud_*`); maszyna PE `0x8664`; zero zależności od `nv*`/CUDA/NVML. |
| **Manifesty i produkcyjna DLL** | **UNTOUCHED / UWAGA** | `runtime/generic/bin/telem_d3d11_generic.dll` (`12bfc1be...3eca`) oraz `runtime/generic/ffmpeg_runtime_manifest.json` (`fa54164e...8addb`) pozostały niezmienione. Uwaga: `runtime/runtime_manifest.json` nadal nie obejmuje sekcji `generic`, a test `test_portable_runtime_manifest` zgłasza brak `runtime/intel/bin/avcodec-63.dll` na dysku. |

---

## 3. Dostępne adaptery GPU na maszynie agenta

- **OS (`Win32_VideoController`):**
  1. `NVIDIA GeForce RTX 5070 Ti` (`PCI\VEN_10DE&DEV_2C05&SUBSYS_53101462&REV_A1`, sterownik `32.0.16.1088`)
  2. `Microsoft Remote Display Adapter`
  3. `USB Mobile Monitor Virtual Display`
- **DXGI (`tg_enumerate_adapters()` na izolowanej DLL):**
  - Indeksy `0, 1, 2`: `NVIDIA GeForce RTX 5070 Ti` (`vendor=0x10de`, `is_software=0`, `d3d11_ok=1`, `feature_level=0xb100`, `d2d_ok=1`, `p010_planar_views=1`, `nv12_planar_views=1`)
  - Indeks `3`: `Microsoft Basic Render Driver` (`vendor=0x1414`, `is_software=1`, `d3d11_ok=1`, `feature_level=0xb100`, `video_device_ok=0`)
- **Adaptery AMD (`0x1002`/`0x1022`) i Intel (`0x8086`):** **0 wykrytych**.

---

## 4. Wyniki testów WARP (syntetyczny render offscreen Direct2D)

Wszystkie próby WARP uruchomiono jawnie na `D3D_DRIVER_TYPE_WARP` (`Microsoft Basic Render Driver`, `vendor=0x1414`, `feature=0xb000`) z izolowaną DLL `build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll`:

| Test / Sonda | Konfiguracja | Exit code | Wynik |
|---|---|---:|---|
| `tools/generic_gpu_hud_portability_probe.py` (`warp_1080`) | `1920x1080`, `rot180=False`, pełny layout | `0` | **PASS** — 17/17 wskaźników, 25 syntetycznych kafelków mapy, `changed_pixels=81621`, `premultiplied_alpha=PASS`, `init_failure_and_recovery=PASS` (`TELEM_GENERIC_TEST_D2D_FAIL=1` -> fail i powrót), `remove_indicators_clears_target=PASS`. *(Pierwsza próba z 16 wskaźnikami z `def_layout` miała wyłączony `track_map` w tym trybie; po poprawce sondy lub z tymczasową obsługą mapy potwierdzono 17/17).* |
| `tools/generic_gpu_hud_portability_probe.py --legacy --rot180 --qt-smoke` (`warp_720_legacy_qt`) | `1280x720`, `rot180=True`, stary layout (usunięte pola `needle_tip_width`, `show_marker`, `marker_size`, `marker_color`), pętla `QApplication` + `shiboken6.delete` | `0` | **PASS** — 17/17 wskaźników, 25 kafelków, `changed_pixels=36078`, `premultiplied_alpha=PASS`, `init_failure_and_recovery=PASS`, `remove_indicators_clears_target=PASS`, `QT_WARP_SHUTDOWN_OK worker_joined=1`. |
| `tools/generic_gpu_hud_offscreen_probe.py` (`warp_gauge_battery`) | `3840x2160`, WARP, syntetyczne stany prędkości i baterii | `0` | **PASS** — wyprodukowano `state_00/01.bgra_premul` i `probe.json`; potwierdzono aktywację hooków QSV przy ładowaniu DLL. |

*Ograniczenie testu WARP:* testuje wyłącznie offscreen rendering Direct2D/DirectWrite/WIC (`video_encoding="NOT TESTED"`, wykresy w sondzie przenośności używają natywnego renderera D2D zamiast statycznych bitmap Pillow z `apply_ref_charts_to_native`).

---

## 5. Wyniki testów AMD i Intel (ETAP 3)

- **AMD Radeon:** **NOT TESTED** — brak adaptera AMD na maszynie agenta. Uruchomienie preflightu `tools/validate_generic_gpu_hud_vendor.ps1 -Vendor AMD -Dll build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll -CheckOnly` zwróciło jawnie `AMD NOT TESTED: expected exactly one matching hardware adapter entry; found 0. No export started.` z kodem wyjścia `2`.
- **Intel UHD / Iris Xe:** **NOT TESTED** — brak adaptera Intel na maszynie agenta. Preflight `tools/validate_generic_gpu_hud_vendor.ps1 -Vendor Intel -Dll build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll -CheckOnly` zwrócił jawnie `Intel NOT TESTED: expected exactly one matching hardware adapter entry; found 0. No export started.` z kodem wyjścia `2`.
- **RTX 5070 Ti:** zgodnie z ograniczeniem nie uruchamiano nowych eksportów ani benchmarków w tym zadaniu.

### Gotowa procedura testowa dla komputerów docelowych (AMD i Intel)
1. Skopiować repozytorium wraz z izolowaną DLL `build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll` (lub na maszynie z MSVC Build Tools zbudować izolowaną DLL komendą: `python tools/build_generic_d3d11.py --gpu-hud --output-dir build/generic_gpu_hud_cross_vendor_msvc`).
2. Sprawdzić wykrycie pojedynczego adaptera bez uruchamiania eksportu:
   - AMD: `powershell -NoProfile -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor AMD -Dll <ścieżka_izolowanej_DLL> -CheckOnly`
   - Intel: `powershell -NoProfile -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor Intel -Dll <ścieżka_izolowanej_DLL> -CheckOnly`
3. Wykonać dokładnie **jeden** krótki eksport (120 klatek, kanoniczna para MP4+FIT, nowy pusty katalog wynikowy):
   - `powershell -NoProfile -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor <AMD|Intel> -Dll <ścieżka_izolowanej_DLL> -Video <MP4> -Fit <FIT> -OutputDir <katalog_wynikowy>`
   Skrypt wymusza `TELEM_GENERIC_GPU_HUD=1`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `TELEM_GENERIC_ALLOW_MF=0`, izolowaną konfigurację, zrzuty klatek `0,59,60,119`, sprawdza brak osieroconych procesów potomnych, weryfikuje `actual_backend=generic_d3d11`, `actual_encoder` (`hevc_amf`/`amf_native` lub `hevc_qsv`), `hud_render_mode=GPU_D2D1`, `indicators_active=17`, `ffprobe` (120 klatek, HEVC Main 10, `yuv420p10le`, `arib-std-b67`, audio) oraz obecność `GENERIC D3D11 LIVE MUX`.
4. Na AMD po pierwszym teście z `hevc_amf` można w osobnym zadaniu zweryfikować także `TELEM_GENERIC_ENCODER=amf_native` (z `TELEM_GENERIC_DECODE_SRV`).
5. Przed ogłoszeniem `PASS` obejrzeć wygenerowane zrzuty w `<katalog_wynikowy>/dump/` pod kątem rotacji, mapy, RPM, kompasu, wykresów, wskazówki prędkościomierza i baterii.

---

## 6. Poprawność obrazu HUD

- **Inspekcja wizualna WARP (`warp_1080/warp_1.png` i `warp_720_legacy_qt/warp_1.png`):**
  - Wszystkie 17 wskaźników (`time_display`, `track_map` z atrybucją Esri i znacznikiem, `EXP/ISO/GP/BAT`, `DIST`, `GARMIN BATTERY`, `SOLAR`, `COMPASS`, `lean_indicator`, `ALT`, `CADENCE`, `SPEED`, `POWER`, `HEART RATE`, `TEMP`) są wyraźne, poprawnie przeskalowane dla `1920x1080` (`rot=0`) oraz `1280x720` (`rot=180`).
  - Na `warp_1080` wskazówka prędkościomierza ma kształt trapezu i czerwoną kropkę osi, a wszystkie 20 segmentów baterii przy 100% są aktywne; na `warp_720_legacy_qt` (stary layout bez `needle_tip_width`/`show_marker`) wskazówka zachowuje ostro zakończony trójkąt bez kropki osi i pełną czytelność po obrocie 180°.
- **Niezmienniki liczbowe WARP:** w obu próbach zweryfikowano `rgb <= alpha + 1` (premultiplied alpha), brak pikseli po usunięciu wskaźników (`tg_hud_set_indicators(None, 0)`), brak pikseli na pustej klatce przed ustawieniem wskaźników.
- **Poprawność kompozytu na realnym wideo AMD/Intel:** `NOT TESTED`.

---

## 7. Poprawność rzeczywistego kodowania

- **Kodowanie AMD (`hevc_amf`, `amf_native`) z GPU HUD:** `NOT TESTED` (brak sprzętu AMD).
- **Kodowanie Intel (`hevc_qsv`) z GPU HUD:** `NOT TESTED` (brak sprzętu Intel).
- **Kodowanie RTX (`hevc_nvenc`):** w tym zadaniu nie uruchamiano eksportów zgodnie z limitem (poprzednie raporty potwierdziły 4K HEVC Main10/HLG + LIVE MUX).

---

## 8. Status cyklu życia, fallbacku i testów jednostkowych (ETAP 4)

| Wymaganie | Status | Dowód |
|---|---|---|
| **Jawny błąd przy niedostępnym Direct2D w wymuszonym GPU HUD** | **PASS (offscreen + wrapper + przegląd kodu)** | `generic_gpu_hud_portability_probe.py`: `TELEM_GENERIC_TEST_D2D_FAIL=1` wymusza `tg_hud_offscreen_open == 0`, a po zdjęciu flagi ponowne otwarcie działa; `tests/test_generic_gpu_hud_prototype.py::test_refuses_when_dll_lacks_gpu_hud` (PASS) potwierdza `RuntimeError`. W `tg_pipeline_open` niepowodzenie `tg_gpu_hud_create` zwraca `TG_ERR_SHADERS`, a `GenericD3D11Process.__init__` rzuca `RuntimeError` bez przejścia na CPU (w pełnym `tg_pipeline_open` zweryfikowane na poziomie kodu, nie osobnym eksportem). |
| **Brak cichego przełączenia sprzętowego enkodera na CPU** | **PASS** | `tests/test_generic_nvenc_and_cpu_power_fix.py` (`test_generic_no_silent_cpu_fallback_logs_exact_reason` i pozostałe 7 testów PASS) oraz `tests/test_export_hud_report_backends.py::test_generic_d3d11_path` / `test_generic_fallback_to_cpu_path` (PASS; jeden niezwiązany test `test_fit_text_indicator_ignores_configured_source_reproduction` w tym pliku zawiódł). `tools/validate_generic_gpu_hud_vendor.ps1` dodatkowo wymusza `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0` i `TELEM_GENERIC_ALLOW_MF=0`. |
| **Brak regresji klasycznej ścieżki Pillow i izolacji** | **PASS** | `TELEM_GENERIC_GPU_HUD` domyślnie OFF; produkcyjna DLL bez eksportów `tg_hud_*` (`test_production_dll_untouched_and_prototype_dll_exports` PASS); `tests/test_cpu_p0_correctness.py` + `tests/test_cpu_p08_hud_determinism.py` (4 passed); `tests/test_generic_eof_sentinel_cancel.py` (4 passed). |
| **Zgodność ze starymi layoutami i brak zależności od 4K** | **PASS (WARP offscreen)** | `warp_720_legacy_qt` (`1280x720`, `rot180`, usunięte pola wskazówki/kropki) oraz `warp_1080` (`1920x1080`) przeszły z kodem `0`. |
| **Poprawne zamykanie Qt i Direct2D** | **PASS** | `generic_gpu_hud_portability_probe.py --qt-smoke` -> `QT_WARP_SHUTDOWN_OK worker_joined=1` (exit `0`), oraz `tests/test_qt_teardown_regression.py` + `tests/test_shutdown_lifecycle.py` (5 passed). |
| **Bezpieczeństwo builderów i `py_compile`** | **PASS** | `pytest tests/test_generic_gpu_hud_prototype.py tests/test_generic_gpu_hud_gauge_battery.py tests/test_generic_gpu_hud_build_safety.py -v` -> **12 passed in 5.11s**; `python -m py_compile` na wszystkich zmodyfikowanych plikach Pythona -> exit `0`. |

Po zakończeniu wszystkich testów sprawdzono brak pozostałych procesów `ffmpeg.exe` / `ffprobe.exe` oraz zgodność SHA-256 chronionych plików (`AGENTS.md`, `def_layout.json`, `runtime/generic/bin/telem_d3d11_generic.dll`, `runtime/generic/ffmpeg_runtime_manifest.json`).

---

## 9. Dokładne blokady przed wdrożeniem produkcyjnym

1. **Brak weryfikacji sprzętowej na AMD Radeon** (`hevc_amf`, `amf_native` z `TELEM_GENERIC_DECODE_SRV`, Main10/HLG, `d2d_ok`, stabilność D2D1.1/DirectWrite/WIC na sterownikach Adrenalin).
2. **Brak weryfikacji sprzętowej na Intel UHD / Iris Xe** (`hevc_qsv`, działanie hooków IAT QSV na docelowej DLL z GPU HUD, Main10/HLG, `d2d_ok`).
3. **Brak zbudowanej produkcyjnej DLL w MSVC** na maszynie deweloperskiej (brak pakietu C++ x64 i Windows SDK w instalacji VS 2026) oraz brak włączenia `generic` do `runtime/runtime_manifest.json` (plus obecny błąd `test_portable_runtime_manifest` przez brak kopii `avcodec-63.dll` w `runtime/intel/bin/`).
4. **Ograniczona sonda `test_d2d()` w `tg_enumerate_adapters()`:** sprawdza jedynie D2D 1.0 (`ID2D1Factory`), podczas gdy GPU HUD wymaga D2D 1.1, efektów D2D (`CLSID_D2D1Shadow`, `CLSID_D2D1ColorMatrix`, `CLSID_D2D13DPerspectiveTransform`), `IDWriteFactory3` oraz WIC.
5. **Skalowanie nie-16:9 oraz `apply_ref_charts_to_native` w eksportach poniżej 4K:** macierz `Scale(hud_w/3840, hud_h/2160)` zakłada proporcje 16:9; eksport wideo z `apply_ref_charts_to_native` przy rozdzielczości wyjściowej innej niż 4K nie był w tym zadaniu uruchamiany (na WARP działała ścieżka natywnych wykresów).
6. **Otwarte punkty z poprzednich raportów:** brak testu ponownego eksportu / anulowania w tej samej sesji GUI w trybie GPU HUD, zewnętrzny przyrost uchwytów w `nvspcap64.dll` na RTX przy wielokrotnym otwieraniu D2D oraz brak testu uruchomieniowego DLL NVIDIA Native po dodaniu opt-in setterów w `indicators/`.

---

## 10. Podsumowanie końcowe

| Obszar | Status |
|---|---|
| Audyt zależności, ABI i brak powiązań z NVIDIA | **PASS** |
| Budowa izolowana `clang-mingw` (`build/generic_gpu_hud_cross_vendor_clang/`) | **PASS** |
| Budowa produkcyjna MSVC | **BLOCKED** (brak narzędzi C++ x64 / Windows SDK w VS 2026) |
| Syntetyczny render offscreen WARP (`1920x1080`, `1280x720` legacy rot180 + Qt) | **PASS** |
| Fallback, brak cichego CPU fallbacku, bezpieczeństwo builda, klasyczne Pillow | **PASS** |
| **AMD Radeon (rzeczywisty eksport 120 kl.)** | **NOT TESTED** |
| **Intel UHD / Iris Xe (rzeczywisty eksport 120 kl.)** | **NOT TESTED** |
| **Całość** | **PARTIAL** |
