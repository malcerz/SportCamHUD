# Raport P10.54K: naprawa kompozycji alfa NVIDIA Pascal

**Data:** 2026-12-01  
**Stanowisko:** Intel Core i5-12400, NVIDIA Quadro P400 2 GB (compute capability `6.1`, sterownik `582.78`, NVENC API `13.0`), Windows 11  
**Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`  
**Gałąź główna:** `main`  
**Commit wejściowy (`main` po fast-forward):** `dacacd63d3bc677f842a2e4d791a7dc299db12a5` (`dacacd6`)  
**Commit źródłowy Pascal (`source_commit`):** `9705d61e7b4a470f1eb907ff3c83050d704c170e` (`9705d61`)  
**Końcowy commit (`main`):** `ca7f51f27e80fb0e646def683905477b3a63062c` (`ca7f51f`)  
**Status końcowy:** `PASS`

---

## 1. Stan wejściowy i aktualizacja

1. Wykonano kopię zapasową ustawień (`app_preferences.json`), kolejki (`export_queue.json`), layoutów (`def_layout.json`, `presets/`, `active_layout.json`) oraz wcześniejszych bibliotek `runtime/nvidia/bin/` poza drzewem repozytorium. Po zakończeniu wszystkich testów potwierdzono brak jakichkolwiek zmian w plikach użytkownika (`Compare-Object` = 0 różnic).
2. Wykonano `git fetch origin` oraz `git merge --ff-only origin/main` do `dacacd6` bez użycia `reset --hard` ani `git clean`.
3. Uruchomiono `python tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,app` (pobrano zaktualizowany pin NVIDIA Modern `67f73fe8` z P10.54J), a następnie `python tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` → `provision: OK`.
4. Uwaga dotycząca raportu referencyjnego: plik `RAPORT_GENERIC_P10_54J_NVIDIA_NATIVE_ALPHA_FIX.md` nie znajdował się na gałęzi `origin/reports` ani w lokalnym drzewie roboczym; przeniesienie poprawki oparto bezpośrednio na zweryfikowanych commitach `b5eb326` i `dacacd6` na `main` oraz narzędziu `tools/nvidia_alpha_probe.py`.

---

## 2. Diagnoza i przeniesienie poprawki (P10.54J → Pascal)

### Przyczyna problemu
Direct2D renderuje warstwę HUD do tekstury `DXGI_FORMAT_B8G8R8A8_UNORM` w trybie premultiplied alpha (`D2D1_ALPHA_MODE_PREMULTIPLIED`), natomiast `ID3D11VideoContext::VideoProcessorBlt` z włączonym `VideoProcessorSetStreamAlpha(..., TRUE, 1.0f)` traktuje kanał RGB warstwy HUD jako **straight alpha**. W rezultacie każdy półprzezroczysty piksel (wypełnienia wykresów, mapa z `opacity < 1.0`, półprzezroczyste tła i krawędzie antyaliasowanego tekstu/cieni) był mnożony przez alfa dwukrotnie i wychodził nienaturalnie ciemny.

### Zakres zmian w kanonicznych źródłach Pascal (`native/d3d11_nvenc_pipeline`)
Przebudowano **wyłącznie** `telem_nvenc_p400.dll` (bez przebudowy Modern, Generic, AMD ani Intel; pin NVIDIA Modern `67f73fe8` z P10.54J pozostał nietknięty):
- **`native/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.h` i `.cpp`:**
  - Dodano `EnsureUnpremultiplyResources()`, `UnpremultiplyHud(int slot)` oraz `ReleaseUnpremultiplyResources()` (kopiowanie slotu HUD do jednej tekstury scratch `m_pUnpremulScratch` oraz pełnoekranowy pixel shader `c.rgb / c.a`, dla `a <= 0` → `0`, alfa bez zmian; w `RenderHud()` slot jest czyszczony i rysowany od nowa w każdej klatce).
  - Ładowanie `d3dcompiler_47.dll` odbywa się dynamicznie w runtime (`LoadLibraryA` + `GetProcAddress("D3DCompile")`), bez zmiany tabeli importów DLL.
  - Zachowano przełącznik diagnostyczny `TELEM_NV_HUD_UNPREMULTIPLY=0` przywracający tryb legacy do testów A/B.
  - Ścieżka podglądu GPU (`PreviewTap` / `PollPreviewFrame`) pozostała nienaruszona.
  - Dodano `GetAdapterInfo()` (raportowanie rzeczywiście wybranego adaptera DXGI w `actual_adapter`) oraz `DebugAlphaProbe()` dla `tools/nvidia_alpha_probe.py`.
- **`native/d3d11_nvenc_pipeline/include/telem_nvenc_api.h` i `src/telem_nvenc_native.cpp`:**
  - Zachowano dotychczasowy **648-bajtowy** układ `TelemFrameState` (dodano `static_assert(sizeof(TelemFrameState) == 648)` oraz test jednostkowy w `tests/test_nvidia_telemetry_abi.py`).
  - Dodano wyłącznie addytywne eksporty: `telem_nvenc_get_adapter_info` oraz `telem_nvenc_debug_alpha_probe`.
- **`native/d3d11_nvenc_pipeline/src/indicators/indicator_base.h` i `map_indicator.cpp`:**
  - Uzupełniono brakujące deklaracje wirtualne `GetStraightBounds`, `GetAlphaScale`, `GetFixedBounds` w `IndicatorBase` (wymagane przez `map_indicator.h`) oraz usunięto osierocone odwołanie `g_hud_straight_output` w `map_indicator.cpp`, dzięki czemu półprzezroczysta warstwa mapy zachowuje swoją właściwą alfę.

### Kompilacja i zgodność ABI / API
- **Toolchain:** `llvm-mingw-20261006-ucrt-x86_64` (`clang++ 23.1.3`), flagi `-O2 -msse4.1 -std=c++17 -DTELEM_NVENC_BUILD_DLL -DNVENCAPI_MINOR_VERSION=0` (zgodność z **NVENC API 13.0** i sterownikiem **582.78**).
- **Wynikowa DLL:** `runtime/nvidia/bin/telem_nvenc_p400.dll`, rozmiar `1 757 184` B, **SHA-256:** `ad9f178773364d60fb50c40bd2c3bd852aeed847d76dec194e8eee091ac92451`.
- **Importy i eksporty PE (`llvm-objdump`):** identyczny zestaw importów systemowych Windows/UCRT (brak nowych zależności DLL), zachowane wszystkie 25 dotychczasowych eksportów oraz 2 nowe eksporty addytywne.

---

## 3. Wyniki walidacji

### 3.1. Sonda przed kompresją (`tools/nvidia_alpha_probe.py`)
Pomiar bezpośrednio na wyjściu `VideoProcessorBlt` przed NVENC dla łat 0%, 25%, 50%, 75%, 100% (biała i czerwona):

| Tryb | Format wyjściowy | Tło (Y, U, V) | `max \|errY\|` | `max \|errUV\|` | Uwagi |
|---|---|---|---:|---:|---|
| Stary (`unpremultiply=0`, 10-bit) | `P010` | `[400, 512, 512]` | **257.50** | **127.50** | Biała 25%: `Y=364.0` vs `555.75` (ciemniejsza od tła `400.0`) |
| Nowy (`unpremultiply=1`, 10-bit) | `P010` | `[400, 512, 512]` | **1.50** | **1.75** | Biała 25%: `Y=556.0` vs `555.75` (`err=+0.25`) |
| Stary (`unpremultiply=0`, 8-bit) | `NV12` | `[100, 127, 127]` | **64.50** | **32.00** | Biała 50%: `Y=113.0` vs `177.50` (`err=-64.50`) |
| Nowy (`unpremultiply=1`, 8-bit) | `NV12` | `[100, 127, 127]` | **0.50** | **1.00** | Biała 50%: `Y=177.0` vs `177.50` (`err=-0.50`) |

Adapter raportowany przez `telem_nvenc_get_adapter_info`: `NVIDIA Quadro P400` (`vendor=0x10DE`, `device=0x1CB3`).

### 3.2. Krótkie rzeczywiste eksporty HEVC 4K HLG (120 klatek, kanoniczny harness)
Narzędzie: `tools/generic_d3d11_real_export.py` w izolowanych katalogach użytkownika, materiał 4K HLG 10-bit (`3840x2160`, `yuv420p10le`, `arib-std-b67`, `bt2020`, `30000/1001`, rotacja `-180`), `def_layout.json` (wykresy `fit_heart_rate_text` i `fit_cadence_text` z `fill_alpha=150`, mapa `track_map` z `opacity=0.85`, kompas `0.9`, wskaźniki i cienie tekstu), `hevc_main10`, `P3`, `40M` VBR, podgląd GPU ON (`960x540 @ 2.0 FPS`).

| Parametr | Stara DLL (`9ae958ea`) | Nowa DLL (`ad9f1787`, domyślne `unpremul=1`) | Nowa DLL (`TELEM_NV_HUD_UNPREMULTIPLY=0`) |
|---|---|---|---|
| Kod wyjścia harnessu / dekodowania `ffmpeg` | `0` / `0` (120/120 kl.) | `0` / `0` (120/120 kl.) | `0` |
| Tryb kompozycji (`[NV ALPHA]`) | brak (legacy) | `straight (gpu-unpremultiply)` | `premultiplied-legacy` |
| `actual_adapter` w statystykach i popupie | `""` (brak) | **`NVIDIA Quadro P400`** | **`NVIDIA Quadro P400`** |
| Pipeline FPS (Active) | **26.77 FPS** (`4.48 s`) | **23.61 FPS** (`5.08 s`, -11.8% vs stara) | **29.67 FPS** (`4.04 s`) |
| User Effective FPS | **16.44 FPS** (`7.30 s`) | **15.80 FPS** (`7.59 s`, -3.9% vs stara) | **17.58 FPS** (`6.83 s` render+mux) |
| Szczyt VRAM P400 (`nvidia-smi` / 2048 MiB) | `1796 MiB` (`+236 MiB`) | `1792 MiB` (`+291 MiB`) | `1797 MiB` (`+288 MiB`) |
| VRAM procesu potoku (`vram_mb`) | `599.9 MB` | `599.9 MB` | `599.9 MB` |
| VBR / rozmiar / `avg_qp` | `43.14 Mbps` / `21.72 MB` / `22.19` | `43.10 Mbps` / `21.71 MB` / `22.22` | `avg_qp = 22.19` |
| Orientacja (`displaymatrix`) & LIVE MUX | `rot=-180`, AAC LC `188` ramek | `rot=-180`, AAC LC `188` ramek | zachowane |
| Podgląd GPU | `polled=8 / displayed=8` | `polled=10 / displayed=10` | aktywny |

### 3.3. Weryfikacja wizualna i pikselowa (klatka 60, przed i po)
- **Półprzezroczyste wykresy, mapa, tła i tekst:** w `cad_chart` średnia RGB wzrosła z `[84.0, 83.8, 80.4]` do `[93.2, 92.8, 84.7]` (`MAE=8.44`), w `hr_chart` kanał R z `137.7` do `146.8` (`MAE=4.11`), a na mapie (`opacity=0.85`) średnia wzrosła z `[63.5, 65.6, 55.3]` do `[70.9, 73.5, 61.3]` (`MAE=7.62`), eliminując przyciemnienie i uzyskując zgodność z podglądem GPU (`960x540` `preview_first.bgra` we właściwej orientacji).
- **Brak zmian poza HUD:** w środkowym obszarze tła poza elementami HUD `MAE = 1.087` (wyłącznie naturalna różnica kwantyzacji HEVC przy 43 Mbps).
- **Procesy po zakończeniu:** brak wiszących procesów `python`, `ffmpeg`, `ffprobe` lub `SportCamHUD`.

### 3.4. Testy jednostkowe
- `pytest tests/test_nvidia_telemetry_abi.py tests/test_nvidia_dll_selector.py tests/test_p10_54e_pascal_native_and_generic_gpu.py tests/test_runtime_release_provisioning.py tests/test_vendor_runtime_isolation.py`: **63 passed in 7.50 s**.

---

## 4. Publikacja i weryfikacja `provision_runtime`

1. Opublikowano GitHub prerelease **`nvidia-native-pascal-ad9f1787`** z paczką `telem-nvenc-p400-win-x64.zip` (`telem_nvenc_p400.dll` + `manifest.json`, `source_commit = 9705d61e7b4a470f1eb907ff3c83050d704c170e`).
2. Zaktualizowano wyłącznie wpis `nvidia/bin/telem_nvenc_p400.dll` w `runtime/runtime_manifest.json` oraz `PASCAL_P400_SHA256` w `tests/test_nvidia_dll_selector.py`. Pin NVIDIA Modern z P10.54J (`67f73fe8`) pozostał niezmieniony.
3. Usunięto lokalną `runtime/nvidia/bin/telem_nvenc_p400.dll` i wykonano `python tools/provision_runtime.py --vendors nvidia` → `[nvidia] downloaded runtime/nvidia/bin/telem_nvenc_p400.dll`, `provision: OK`; następnie `--check` → `provision: OK`.
4. Wypchnięto commity na `origin/main` (bez force push); końcowy SHA: `ca7f51f27e80fb0e646def683905477b3a63062c`. Nie budowano ZIP ani EXE aplikacji; zachowano LIVE MUX.

---

## 5. Ograniczenia i zakres nieobjęty zadaniem

- Nie rozwiązywano problemu NVIDIA Native SDR8 (zgodnie z zakresem zadania).
- Nie uruchamiano pełnych wielominutowych benchmarków ani testów dla Modern/Generic/AMD/Intel (`NOT TESTED` w tym zadaniu).
