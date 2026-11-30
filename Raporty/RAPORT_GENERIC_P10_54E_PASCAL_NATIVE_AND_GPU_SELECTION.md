# Raport P10.54E: NVIDIA Pascal Native i wybór adaptera Generic

**Data:** 2026-11-30  
**Stanowisko:** Intel Core i5-12400 (6C/12T), Intel UHD Graphics 730, NVIDIA Quadro P400 2 GB (sterownik `582.78`), 31.7 GiB RAM, Windows  
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`  
**Gałąź główna:** `main`  
**Początkowy SHA (`main` przed aktualizacją):** `11c0022e2c552380010fb746be57d24e38d475c7` (`11c0022`)  
**SHA po fast-forward do `origin/main`:** `1c9117aec431d0f89304ddcf0f0fe28bdcb1d9e3` (`1c9117a`, zawiera wymagany `cab4a7791a0246faae416308a88bb0b2cdaffaa7`)  
**Końcowy SHA (`main` po publikacji P10.54E):** `01a447d8212fe7eaea5f3251591992e40e2ebee0` (`01a447d`)

---

## 0. Obowiązkowa aktualizacja repozytorium i weryfikacja runtime

1. Sprawdzono stan początkowy w `C:\_DEV\SportCamHUD-generic`: brak zmodyfikowanych plików śledzonych, `HEAD = 11c0022e2c552380010fb746be57d24e38d475c7`.
2. Wykonano kopię zapasową ustawień, kolejki i layoutu użytkownika (`app_preferences.json`, `export_queue.json`, `def_layout.json`, `presets`) poza drzewem repozytorium; po wszystkich testach potwierdzono brak jakichkolwiek zmian w tych plikach (`Compare-Object` bez różnic).
3. Wykonano `git fetch origin` oraz `git merge --ff-only origin/main` -> `1c9117aec431d0f89304ddcf0f0fe28bdcb1d9e3` (`cab4a7791a0246faae416308a88bb0b2cdaffaa7` jest przodkiem).
4. Zweryfikowano biblioteki runtime poleceniem `python tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` -> `provision: OK`.

---

## 1. Przyczyna „Brak NVENC” w NVIDIA Native D3D11 i naprawa

### Przyczyna źródłowa
1. W `src/ffmpeg/backend_capabilities.py` funkcja `_probe_nvidia_environment()` sondowała kodeki NVENC wyłącznie przez zewnętrzny `ffmpeg.exe` (`_test_encoder("h264_nvenc" / "hevc_nvenc" / "av1_nvenc", ffmpeg_exe)`).
2. Wspólny `runtime/common/ffmpeg/ffmpeg.exe` (FFmpeg 9.0.1) jest zbudowany pod **NVENC API 13.1** (wymagany sterownik `>= 610`). Na Quadro P400 ze sterownikiem **582.78 (NVENC API 13.0)** wszystkie trzy próby FFmpeg/CUDA zwracały błąd, dając `nvidia_h264_nvenc=False`, `nvidia_hevc_nvenc=False`, `nvidia_av1_nvenc=False`, `nvidia_legacy_cuda=False` i `nvidia_codecs=[]`.
3. Choć `is_nvidia_native_available()` poprawnie ładowało `runtime/nvidia/bin/telem_nvenc_p400.dll` (`nvidia_native_d3d11=True`), metoda `RenderTab._populate_nvidia_codecs()` w `src/gui/qt/tabs/render_tab.py` odczytywała wyłącznie flagi FFmpeg/CUDA (`caps.nvidia_av1_nvenc`, `caps.nvidia_hevc_nvenc`, `caps.nvidia_h264_nvenc`), ignorując `nvidia_native_d3d11`. W efekcie lista kodeków była pusta i wyświetlała `Brak NVENC`, a `hardware_info.py` wypisywało `Dostępne (NVENC: )`.
4. Inspekcja binarnych GUID-ów w `telem_nvenc_p400.dll` oraz `telem_nvenc_native.dll` i `telem_nvenc_api.h` potwierdziła, że obie natywne DLL implementują wyłącznie `NV_ENC_CODEC_HEVC_GUID` (`TELEM_CODEC_HEVC = 0`) oraz `NV_ENC_CODEC_AV1_GUID` (`TELEM_CODEC_AV1 = 1`), natomiast nie implementują `NV_ENC_CODEC_H264_GUID` (H.264).

### Wdrożona naprawa
- **`src/ffmpeg/nvidia_config.py`:** dodano `probe_nvidia_native_capabilities()`, która:
  - weryfikuje dostępność i załadowanie właściwej natywnej DLL (`telem_nvenc_p400.dll` dla Pascal, `telem_nvenc_native.dll` dla RTX/Modern),
  - sprawdza rzeczywiste kodeki wkompilowane w wybraną Native DLL (`_probe_native_dll_codecs`),
  - sonduje sprzętowe GUID-y enkodera GPU bezpośrednio przez `nvEncodeAPI64.dll` (`NvEncodeAPIGetMaxSupportedVersion` + DXGI/D3D11 `nvEncOpenEncodeSessionEx` + `nvEncGetEncodeGUIDs`, z fallbackiem opartym o `compute_cap` gdy warstwa sterownika jest mockowana w testach),
  - wyznacza część wspólną możliwości Native DLL i GPU.
- **`src/ffmpeg/backend_capabilities.py`:** rozdzielono flagi CUDA FFmpeg (`nvidia_h264_nvenc`, `nvidia_hevc_nvenc`, `nvidia_av1_nvenc`, `nvidia_legacy_cuda`) od flag NVIDIA Native (`nvidia_native_h264`, `nvidia_native_hevc`, `nvidia_native_av1`, `nvidia_native_codecs`), zachowując kompatybilność wsteczną istniejącego kontraktu `_probe_nvidia_environment` oraz dokładny opis `nvidia_reason` / `nvidia_codecs`.
- **`src/gui/qt/tabs/render_tab.py`:** `_populate_nvidia_codecs()` wybiera zestaw możliwości odpowiadający aktywnemu `cmb_nvidia_backend` (`native_d3d11` vs `legacy_cuda`) i odświeża się przy zmianie backendu NVIDIA.

**Efekt na Quadro P400 (582.78):**
- `Backend NVIDIA`: wyłącznie `NVIDIA Native D3D11` (`legacy_cuda` niedostępne przy wymaganym NVENC 13.1),
- `Koder wideo`: `H.265 — Main10 / HDR (Zalecany)` i `H.265 — 8-bit SDR`,
- `H.264`: nieoferowane w Native D3D11 (brak wsparcia w Native DLL),
- `AV1`: nieoferowane (brak enkodera AV1 na P400),
- `hardware_info`: `Dostępne (NVENC: H.265)`.
- Na nowoczesnych kartach RTX (Ada/Blackwell + `telem_nvenc_native.dll`): zachowane HEVC + AV1 w Native oraz pełna oferta CUDA.

---

## 2. Wybór GPU w backendzie Generic

- **GUI (`src/gui/qt/tabs/render_tab.py`):** bezpośrednio pod `Encoder:` dodano wiersz `Karta graficzna:` (`lbl_generic_adapter` + `cmb_generic_adapter`). Wiersz jest widoczny wyłącznie wtedy, gdy wybrano `generic` oraz wykryto co najmniej 2 sprzętowe adaptery D3D11 (`enumerate_adapters()`, z pominięciem `Microsoft Basic Render Driver`). Na stanowisku testowym lista zawiera: `Auto`, `NVIDIA Quadro P400`, `Intel UHD Graphics 730`.
- **Trwały identyfikator i dobór (`src/ffmpeg/generic_d3d11.py`):**
  - Dodano `encode_adapter_selector()` (`v1|<vendor_id>|<device_id>|<luid>|<raw_name>`) oraz `parse_adapter_selector()` — wybór nie opiera się wyłącznie na indeksie DXGI i jest odporny na zmianę LUID/indeksu po restarcie.
  - `select_adapter()` obsługuje `auto`, strukturę `v1|...`, LUID, nazwę oczyszczoną (`Intel UHD Graphics 730` -> `Intel(R) UHD Graphics 730`), vendor i indeks.
  - `resolve_generic_selection()`:
    - w trybie `Auto` zachowuje dotychczasową kolejność DXGI, ale jeśli pierwszy adapter nie przejdzie wymagań kompozytora lub sondy enkodera, automatycznie sprawdza następny obsługiwany adapter sprzętowy;
    - przy wyborze ręcznym sonduje wyłącznie wybrany adapter i nigdy nie przełącza po cichu na inną kartę.
- **Pojedyncze GPU i przekazywanie wyboru (`generic_d3d11_exporter.py`, `streaming.py`, `render_mixin.py`, `preset_mixin.py`):** dekodowanie D3D11VA, kompozycja HUD i kodowanie w `telem_d3d11_generic.dll` działają na jednym wybranym adapterze (przekazano także `luid_low`/`luid_high` w `TgPipelineConfig`). Wybór zapisywany jest w opcjach eksportu, w `export_settings` sesji (`preset_mixin.py`) i w opcjach zadania kolejki (`ExportJob.options`), a także używany przy starcie monitora mocy.
- **Prezentacja wybranego GPU i enkodera (`export_queue.py`, `render_tab.py`, `export_log.py`):**
  - `ExportJob` przechowuje `actual_adapter` i `actual_encoder`; podsumowanie kolejki (`_queue_job_text`) pokazuje je zarówno na wierszu, jak i w rozwiniętych szczegółach.
  - Statystyki eksportu (`lbl_stats` oraz okno końcowe `_show_export_finished_popup`) wyświetlają faktycznie wybrany model GPU i enkoder.
  - `export.log` zapisuje żądany `GPU Adapter:` w `[EXPORT CONFIGURATION]` oraz `Selected GPU:`, `Selected Encoder:` i `actual_adapter=` w sekcji podsumowania.

---

## 3. Faktycznie używane biblioteki runtime

| Ścieżka | Biblioteka natywna / FFmpeg | SHA-256 / Wersja |
|---|---|---|
| NVIDIA Native Pascal | `runtime/nvidia/bin/telem_nvenc_p400.dll` + `nvEncodeAPI64.dll` (sterownik `582.78`, NVENC 13.0) + `runtime/common/ffmpeg/ffmpeg.exe` (mux) | `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` |
| Generic D3D11 | `runtime/generic/bin/telem_d3d11_generic.dll` (ABI v2, MSVC) | `12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495` |
| Generic FFmpeg runtime (Pascal host) | `runtime/generic/bin_pascal/{avcodec-63,avformat-63,avutil-61,swresample-7,swscale-10}.dll` (FFmpeg 9.0.1 NVENC 13.0) + `runtime/common/ffmpeg/ffmpeg.exe` (mux) | Zgodne z `tools/provision_runtime.py --check` (`provision: OK`) |

---

## 4. Wyniki testów 120 klatek (4K HLG)

**Materiał i konfiguracja:** `D:\GoPro\2026-10-29\GX010409.MP4` (3840x2160, HEVC Main 10, `yuv420p10le`, `arib-std-b67` HLG, `bt2020`, `30000/1001`, rotacja `-180`), `D:\GoPro\2026-10-29\2026-10-29_14-54-16.fit`, `def_layout.json`, `40M` VBR, `120` klatek, podgląd GPU ON (`960x540 @ 2.0 FPS`), wykonanie przez kanoniczny harness `tools/generic_d3d11_real_export.py` w izolowanych katalogach użytkownika.

| Parametr | NVIDIA Native Pascal HEVC (`P3`) | Generic — Quadro P400 (`balanced` / `p4`) | Generic — Intel UHD 730 (`balanced` / `medium`) |
|---|---|---|---|
| Wybrany adapter GPU | `NVIDIA Quadro P400` (`telem_nvenc_p400.dll`) | `NVIDIA Quadro P400` (`0x10de:0x1cb3`, `luid=00000000:0000bd65`) | `Intel(R) UHD Graphics 730` (`0x8086:0x4692`, `luid=00000000:0000ce35`) |
| Enkoder | `NVENC` (Native D3D11, `P3`) | `hevc_nvenc` (`preset=p4`, `D3D11`) | `hevc_qsv` (`preset=medium`, `D3D11`) |
| Pipeline FPS (Active) | **27.58 FPS** | **49.56 FPS** (`steady_fps=49.15`) | **16.60 FPS** (`steady_fps=16.46`) |
| Render FPS (Loop) | **27.58 FPS** | **22.88 FPS** | **11.31 FPS** |
| User Effective FPS | **18.09 FPS** | **16.94 FPS** | **8.96 FPS** |
| Czas renderu / Całkowity wall (sesja) | 4.35 s / 6.63 s (proces 16.87 s) | 2.42 s / 7.08 s (proces 15.43 s) | 7.23 s / 13.39 s (proces 21.88 s) |
| Podgląd GPU | 8 klatek (`2073600 B`), 1.884 upd/s, `polled=8/displayed=8` | 8 klatek (`2073600 B`), 3.303 upd/s, `offered=8/ready=8/dropped=0` | 8 klatek (`2073600 B`), 1.103 upd/s, `offered=8/ready=8/dropped=0` |
| Zero-copy | Natywny D3D11->NVENC ring (`frames_source=nvidia_dll`) | `zero_copy_decode=1`, `zero_copy_encode=1` | `zero_copy_decode=1`, `zero_copy_encode=1` |
| Orientacja (`ffprobe`) | 3840x2160, `rotation: -180` (zweryfikowana macierz 180) | 3840x2160, `rotation: -180` (`displaymatrix` zweryfikowany) | 3840x2160, `rotation: -180` (`displaymatrix` zweryfikowany) |
| VBR & kolor (`ffprobe`) | `40000/50000 kbps`, avg `43.37 Mbps` (`21.74 MB`), `Main 10`, `arib-std-b67`/`bt2020` | `40000/50000 kbps`, avg `43.67 Mbps` (`21.86 MB`), `Main 10`, `arib-std-b67`/`bt2020` | `40000/50000 kbps`, avg `42.33 Mbps` (`21.19 MB`), `Main 10`, `arib-std-b67`/`bt2020` |
| LIVE MUX | `audio=copy`, `has_audio=True` (AAC LC, 188 ramek) | `audio=copy`, `has_audio=True` (AAC LC, 187 ramek) | `audio=copy`, `has_audio=True` (AAC LC, 187 ramek) |
| Szczyt RAM drzewa SportCamHUD | 2903.0 MB RSS (3622.3 MB commit, 5 proc.) | 2210.7 MB RSS (3546.6 MB commit, 8 proc., 3 HUD workery) | 3015.5 MB RSS (4203.9 MB commit, 9 proc., 3 HUD workery) |
| Szczyt VRAM P400 (`nvidia-smi` / DXGI) | 1713.0 MiB / 2048 MiB | 1628.0 MiB / 2048 MiB (DXGI `1109.3 MB` / `1752.8 MB`) | P400 idle `1418.0 MiB` (UHD DXGI `1233.1 MB` / `16211.4 MB` shared) |

### Analiza porównawcza P400 vs UHD 730 oraz zużycia RAM/VRAM
- **Wydajność:** Generic na **Quadro P400** (`hevc_nvenc`) jest **2.02x szybszy** w `Render FPS` (**22.88 vs 11.31 FPS**) i **2.99x szybszy** w aktywnym potoku DLL (**49.56 vs 16.60 FPS**) od **Intel UHD 730** (`hevc_qsv`), co uzasadnia zachowanie kolejności `Auto` z preferencją P400 jako pierwszego adaptera i fallbackiem na UHD 730 w razie niepowodzenia sondy.
- **Zużycie RAM:** przed uruchomieniem testów pamięć systemowa była już obciążona w **~77–80.6%** (~24.5–25.5 GiB z 31.7 GiB) przez procesy tła systemu i aplikacji użytkownika (`MemCompression` ~1.57 GB, `dwm.exe` ~791 MB, `java.exe` x3 ~1.93 GB, `comet.exe` x5 ~2.25 GB, `Spotify.exe` ~496 MB, `firefox.exe` ~440 MB). Całe drzewo procesów SportCamHUD (GUI + 3 workery HUD + FFmpeg muxer) pobierało w szczycie jedynie **2.16–2.94 GiB RSS** (~7–9% całkowitej pamięci RAM). Potwierdza to, że obserwowane na zrzucie `29.6/31.7 GB (93%)` wynikało głównie z obciążenia hosta aplikacjami tła z dodatkiem ~2–3 GB po stronie SportCamHUD; nie ma podstaw do zmian optymalizacyjnych w alokatorze pamięci.
- **VRAM:** w spoczynku pulpit zajmował `1388 MiB / 2048 MiB` na P400; eksport na P400 zużywał bezpiecznie ok. +240–325 MiB ponad idle, a eksport na UHD 730 nie alokował enkoderowego VRAM na P400.

---

## 5. Testy jednostkowe

- `tests/test_p10_54e_pascal_native_and_generic_gpu.py`: **8 passed** (NVIDIA Native Pascal vs RTX, separacja od CUDA, brak `Brak NVENC`, widoczność i pozycja `Karta graficzna`, odporny selektor adaptera, Auto fallback na kolejny adapter, brak cichego przełączania przy ręcznym wyborze, kolejka i `export.log`).
- Rozszerzony regresyjny przebieg `pytest` (14 plików testowych, `208` testów): **206 passed, 1 skipped** (`test_real_host_nvenc_caps_probing_p400` — CUDA FFmpeg wymaga NVENC 13.1), **1 failed** niezwiązany z zakresem zadania (`tests/test_amd_vbr_qp_status.py::test_non_amd_status_never_shows_qp`).
