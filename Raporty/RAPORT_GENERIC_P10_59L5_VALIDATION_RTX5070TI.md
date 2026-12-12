# SportCamHUD — P10.59L5: walidacja końcowego runtime GPL na NVIDIA RTX 5070 Ti (`RTX5070TI-WORKSTATION`)

- **Data:** 2026-12-12
- **Stanowisko:** `RTX5070TI-WORKSTATION` — Windows 11 (`Windows 10 Pro` 26H2, Build `26300.9818`)
- **CPU:** `AMD Ryzen 9 5950X 16-Core Processor` (`16` rdzeni / `32` wątki)
- **GPU i sterownik:** `NVIDIA GeForce RTX 5070 Ti` (`VEN_10DE&DEV_2C05`, LUID `00000000:000149c6`, PCI `00000000:2D:00.0`, VRAM `16303 MiB`), sterownik NVIDIA **`610.88`** (WDDM `32.0.16.1088`)
- **Środowisko Python:** Python `3.14.6` x64 (`pefile 2024.8.26`, `cryptography 51.0.1`, `pytest 9.1.1`)
- **Katalog projektu:** `<REPO_ROOT>`
- **Gałąź / wymagany commit:** `main` → fast-forward z `248dee8de090065091b5cf8d92ae19bc2bf95b7b` do **`347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`** (`10` commitów przed `origin/main`)
- **Wersja aplikacji (`pyproject.toml`):** `1.18.0` (niezmieniona)
- **Status stanowiska:** **`PASS`** *(pełna walidacja runtime GPL, podglądu `libmpv` na HLG/SDR/H.264/AV1, eksportów `Generic D3D11`, `NVIDIA Native` HEVC/AV1 oraz `CUDA` `overlay_cuda`/`scale_cuda`, wycięć A/B, STOP+ponowienia, domknięcia E3a oraz wymaganych testów `pytest`)*
- **Gotowość stanowiska do wydania `1.19.0`:** **TAK (`READY`) dla NVIDIA RTX 5070 Ti (`RTX5070TI-WORKSTATION`)** *(globalna gotowość wydania `1.19.0` wymaga jeszcze domknięcia walidacji na stanowisku DELLUCK Quadro P400 + UHD 730; Surface Iris Xe posiada osobny raport `PASS`)*

---

## 1. Aktualizacja stanowiska i zabezpieczenie danych

1. **Kopia zapasowa przed aktualizacją:** utworzono w `<EXTERNAL_BACKUP_DIR>\`, obejmującą:
   - `def_layout.json` (`SHA-256: BA4EEB388EE2B1721712A78E3E759102DFDAF2457005C623982EFA328D41019B`) i `def_layout.patch`,
   - `presets\`,
   - `%APPDATA%\SportCamHUD\{app_preferences.json,export_queue.json}`,
   - `%LOCALAPPDATA%\SportCamHUD\{logs,remote_telemetry,session,updates}` (z wyłączeniem 3.14 GiB cache kafelków map),
   - dotychczasowy `libmpv-2.dll`, `runtime\common\ffmpeg`, `runtime\generic\bin`, `runtime\intel\bin`,
   - stan Git (`git_status.txt`, `git_head.txt`).
2. **Synchronizacja Git i weryfikacja paczki walidacyjnej:**
   - Wykonano `git fetch origin` (pobrano aktualizacje zdalne bez cofania lokalnej gałęzi `main` do `origin/main`, bez `git reset --hard` i bez `git clean`).
   - Zweryfikowano `<VALIDATION_SHARE>\SportCamHUD-P10.59L4-cross-gpu-validation.zip`: rozmiar **`242 283 678 B`**, SHA-256 **`6043765e55c033db5aaab2626792cd6fc61a2f357ccaf0a54bd5a3e47061bec1`** (**MATCH**).
   - Zainstalowano wymagane zależności testowe w Pythonie `3.14`: `pefile==2024.8.26`, `cryptography==51.0.1` (rozwiązanie braku `pefile` z wcześniejszych raportów E2a/E3a).
3. **Zastosowanie `Apply_P10_59L4_Validation.ps1` i fast-forward `main`:**
   - Tymczasowo odłożono lokalną modyfikację `def_layout.json` (`git stash push`), uruchomiono `Apply_P10_59L4_Validation.ps1 -TargetRepo <REPO_ROOT>`, wykonano fast-forward lokalnego `main` (`git merge --ff-only p10-59l4-validation` → `347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`) oraz przywrócono lokalne modyfikacje `def_layout.json` (`git stash pop` — bezkonfliktowy 3-way merge zachowujący `"font": "Arial"` z P10.59L2 oraz lokalne ustawienia wskaźników).
   - Pierwszy przebieg `runtime_dist_check` wewnątrz `Apply_P10_59L4_Validation.ps1` wykrył `36` problemów środowiska deweloperskiego: `10` historycznych plików `telem_*` w `runtime/`, `2` stare kopie `.before_*` w `runtime/generic/bin/` oraz brak app-local kopii `msvcp140.dll`, `vcruntime140.dll`, `vcruntime140_1.dll` i `python\python3*.dll` (skrypt `Apply_P10_59L4_Validation.ps1` kopiuje je tylko przy `-CloneFresh`).
   - Zarchiwizowano `10` plików `telem_*` poleceniem `py -3.14 tools\provision_runtime.py --archive-legacy` (przeniesione poza repozytorium do `<LEGACY_ARCHIVE_DIR>\archive_manifest.json`), przeniesiono `2` kopie `.before_*` do katalogu kopii zapasowej oraz uzupełniono app-local VC++ CRT/Python DLL zgodnie z gałęzią `-CloneFresh`. Po tej operacji `provision_runtime.py --check` oraz `runtime_dist_check.py --dev-tree --load-intel` zwróciły `0` problemów (`rc=0`).
4. **Nienaruszalność danych użytkownika po zakończeniu testów:**
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `861935B23A40BAA128FD87013E35348DCD49F15982EBE04485A3BD497796BA49` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `19208EA191932EA623D40F6062BFC7CB0B8EFE911F5ACF3B807C64705BAC2C2B` (**UNCHANGED**)
   - `def_layout.json`: `21DC0C94423334243D873F32731A713A8B6C3992FC781B364233B3A0EAE97B2A` (połączone `"font": "Arial"` z `347ac1e` + lokalne zmiany użytkownika; pierwotny plik z `Digital-7 Mono PL` zachowany w kopii zapasowej).

---

## 2. Kontrola runtime, zgodność pinów i załadowane biblioteki

### A. Weryfikacja SHA-256 i rozmiarów wymaganych artefaktów

| Składnik | Ścieżka w repozytorium | Rozmiar [B] | Pełny SHA-256 | Status |
|---|---|---:|---|---|
| FFmpeg CLI | `runtime/common/ffmpeg/ffmpeg.exe` | 47 075 840 | `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` | **MATCH (`2ff19c0b`)** |
| FFprobe | `runtime/common/ffmpeg/ffprobe.exe` | 46 894 592 | `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` | **MATCH (`e9854a5b`)** |
| FFmpeg Shared Modern avcodec | `runtime/generic/bin/avcodec-63.dll` | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` | **MATCH (`3865939b`)** |
| FFmpeg Shared Pascal avcodec | `runtime/generic/bin_pascal/avcodec-63.dll` | 30 998 528 | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` | **MATCH (`8814dd52`)** |
| libmpv | `libmpv-2.dll` | 64 693 248 | `1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2` | **MATCH (`1323a467`)** |
| AMD Native | `runtime/amd/bin/sc_h_amd_native.dll` | 323 584 | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | **MATCH (`976dbb90`)** |
| GPMF | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | 685 568 | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | **MATCH (`b22f539d`)** |
| TrackUp | `runtime/generic/bin/sc_h_trackup_rotate.dll` | 15 872 | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | **MATCH (`9a521957`)** |
| NVIDIA Modern | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | 4 033 478 | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | **MATCH (`13b67e50`)** |
| NVIDIA Pascal | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | 1 780 736 | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | **MATCH (`f0ff449e`)** |
| Intel Native | `runtime/intel/bin/sc_h_intel_native.dll` | 283 136 | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | **MATCH (`7110b6c8`)** |
| Generic D3D11 | `runtime/generic/bin/sc_h_d3d11_generic.dll` | 116 736 | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | **MATCH (`8bb2a2a8`)** |
| Nowa ikona Lean | `wzor/rower_ico.png` | 12 764 | `106ef883ea32ca4f86fd92eccb07d0b12982e14feebf83aefa9672a666cec7b9` | **MATCH (`106ef883`)** |

### B. Kontrole szczegółowe `libmpv`, `ffmpeg`, `provision_runtime` i `runtime_dist_check`

- **`libmpv-2.dll`:** rozmiar `64 693 248 B`, `mpv_client_api_version() == 2.5`, liczba eksportów C API w PE: **`54`**.
- **`ffmpeg.exe -version`:** `ffmpeg version 9.0.1-SportCamHUD-P10.59L3`, zbudowany `clang 23.1.3`, `--enable-gpl --enable-version3` (bez `--enable-nonfree`), `libavutil 61.1.101`. Brak starych binariów Gyan, Shinchiro oraz starej ikony Lean.
- **`tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check`:** `provision: OK` (`rc=0`).
- **`tools/runtime_dist_check.py <REPO_ROOT> --dev-tree --load-intel`:** `runtime_dist_check: OK` (`"ok": true`, `manifest_files_checked: 27`, `native_imports_checked: 34`, `problems: []`, `intel_load: {"loaded": true, "missing_exports": []}`, `rc=0`).
- **`sc_h_generic_verify_libav_abi()`:** `rc=0` (`ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14`, `generic_abi=2`, `caps=0x0f`).
- **Rzeczywiście załadowane ścieżki DLL w jednym procesie Pythona (`psutil.Process().memory_maps()`):**
  - `<REPO_ROOT>\libmpv-2.dll`
  - `<REPO_ROOT>\runtime\generic\bin\avcodec-63.dll`
  - `<REPO_ROOT>\runtime\generic\bin\avformat-63.dll`
  - `<REPO_ROOT>\runtime\generic\bin\avutil-61.dll`
  - `<REPO_ROOT>\runtime\generic\bin\swresample-7.dll`
  - `<REPO_ROOT>\runtime\generic\bin\sc_h_d3d11_generic.dll`
  - `<REPO_ROOT>\runtime\generic\bin\sc_h_trackup_rotate.dll`
  - `<REPO_ROOT>\runtime\nvidia\bin\sc_h_nvenc_native.dll`
  - `<REPO_ROOT>\runtime\common\telemetry\gpmf\sc_h_gpmf_native.pyd`

---

## 3. Walidacja nowego `libmpv` w rzeczywistym GUI

Wszystkie testy wykonano w rzeczywistym oknie Qt (`MainWindow` + `AppController`, platforma Windows QPA, z izolacją katalogów użytkownika):

1. **Kanoniczny harness `src.gui.qt.application --test-first-preview`** (`<LOCAL_MEDIA>\GX010418.MP4` + `2026-11-02_14-55-08.fit`):
   - `pass: true`, `first_gui_frame_s = 7.098 s`, `first_visible_s = 7.151 s`, `map_prep_s = 5.477 s` (`98` kafelków Esri), `hwdec=d3d11va`, `interop=d3d11va`, `vo=gpu-next`, `gpu_ctx=d3d11`, `fmt=d3d11`.
   - Czyste zamknięcie: `[PROC] playback stopped; MPV and compositing worker joined`, `[PROC] GUI closeEvent complete`, `[PROC] QApplication returned rc=0`.
2. **Pełna sekwencja kontrolna w rzeczywistym GUI** (`<TMP_DIR>\verify_mpv_gui_playback.py` + test AV1 na wyjściu `exp4`, wszystkie klatki i zrzuty `screenshot_raw` + `hud_overlay` zweryfikowane wizualnie):

| Materiał | Pierwsza klatka [s] | `hwdec` / `interop` | `vo` / `gpu_ctx` / `fmt` | `current-ao` / audio | Odtwarzanie & dropy | Seek (start / środek / koniec) [s] | Klatka po klatce (`step`/`back`) | Kolory, orientacja, HUD i Lean |
|---|---|---|---|---|---|---|---|---|
| **GoPro 4K HLG Main10** (`GX010418.MP4` + `.fit`, `3840x2160`, `rot=180`) | `3.212` | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `48000 Hz stereo floatp` | `2.502 s`, `29.97 fps`, `drop=0`, `dec_drop=0` | `0.5→0.501`, `94.24→94.261`, `186.49→186.486` | `2.002 → 2.0354 → 2.0687 → 2.1021 → 2.0687 → 2.0354` (**OK**) | Tonemapping HLG `bt.2020/hlg`, prawidłowo obrócone `180°`, pełny HUD + nowa ikona Lean (`-9.7°`), synchronizacja `[PREVIEW_TIME]` |
| **Insta360 4K SDR Full** (`VID_20261204_154427_001.mp4` + `.fit`, `3840x2160`, `rot=180`) | `15.260` *(SMB)* | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `48000 Hz stereo floatp` | `2.536 s`, `29.97 fps`, `drop=0`, `dec_drop=0` | `0.5→0.501`, `737.42→737.437`, `1472.84→1472.838` | `2.002 → 2.0354 → 2.0687 → 2.1021 → 2.0687 → 2.0354` (**OK**) | Naturalne kolory `bt.709` Full, obrót `180°` poprawny |
| **DJI 4K SDR Limited 10-bit** (`DJI_20260928064217_0001_D.MP4` + `.fit`, `3840x2160`, `rot=180`) | pierwszy podgląd gotowy *(SMB)* | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `48000 Hz stereo floatp` | `2.469 s`, `29.17 fps`, `drop=0`, `dec_drop=0` | `0.5→0.501`, `1038.04→1038.037`, `2074.07→1474.84` *(koniec strumienia)* | `2.002 → 2.0354 → 2.0687 → 2.1021 → 2.0687 → 2.0354` (**OK**) | Poprawne `bt.709` Limited (`p010`), obrót `180°` poprawny |
| **H.264 High 720p** (`LRV_20261204_154427_001.lrv`, `1280x720`, `rot=180`) | `14.272` *(SMB)* | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `48000 Hz stereo floatp` | `2.536 s`, `29.97 fps`, `drop=0`, `dec_drop=0` | `0.5→0.501`, `737.42→737.437`, `1472.84→1472.838` | `2.002 → 2.0354 → 2.0687 → 2.1021 → 2.0687 → 2.0354` (**OK**) | Poprawne `bt.709` Full (`nv12`), brak fallbacku CPU |
| **AV1 Main 10-bit 4K** (`exp4_nv_native_av1_sdr/export.mp4`, `3840x2160`, `rot=180`) | `2.973` | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` | `1.5 s`, `drop=0` | — | — | Sprzętowy dekoder AV1 `p010`, `bt.709`, obrót `180°`, brak fallbacku CPU |

- **Brak nieoczekiwanego fallbacku CPU:** `hwdec_current=d3d11va` we wszystkich 5 materiałach.
- **Panel presetów i brak kontrolki `Wygładzanie:` (Sekcja 7):** w oknie GUI potwierdzono `DataStreamBar` z sekcjami `Dane kamery` / `Dane aktywności`, dodawanie presetu (`preset_tiles_before: 0 -> after_add: 1`), brak atrybutu `_smoothing_spin` oraz brak etykiety `Wygładzanie:` w `PropertyEditor` dla `speed_text` i `lean_indicator`.

---

## 4. Eksporty sprzętowe i weryfikacja wyników (RTX 5070 Ti)

Wszystkie eksporty wykonano kanonicznymi harnessami (`tools/generic_d3d11_real_export.py`, `tools/cut_export_probe.py`, `tools/queue_restart_harness.py`) z izolacją danych użytkownika, `120` klatek, VBR `40M`, aktywnym pełnym HUD i włączonym podglądem GPU, LIVE MUX bez pośrednich plików audio:

### A. Zbiorcza tabela wyników eksportów

| Przypadek | `actual_backend` / `actual_encoder` / `actual_adapter` | `fallback_reason` | FPS (pipeline / real / sesja / wall) | Bitrate (`ffprobe`) & konfiguracja VBR | QP / QIndex | Kolory, profil, rozdzielczość, orientacja | Dekodowanie `ffmpeg -f null -` / `PTS/DTS` / `LIVE MUX` / pliki audio | Energia (NVML GPU / Core Temp CPU) |
|---|---|---|---|---|---|---|---|---|
| **1. Generic D3D11 — GoPro HLG Main10 4K** (`GX010418.MP4` + `.fit`) | `generic_d3d11` / `hevc_nvenc` / `NVIDIA GeForce RTX 5070 Ti` | `none` | `83.15` / `33.43` / `22.74` FPS (`wall=6.01 s`) | `43.89 Mbps` (`VBR 40000 / max 50000 / buf 80000 kbps`) | `None` *(n/a w Generic)* | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | `rc=0`, `120` V / `187` A, `dts_strict=True`, `pts_unique=True`, `av_delta=0.0147 s`, `0` plików audio | GPU: śr. `199.89 W` (`0.5015 Wh`, `26` pr.); CPU: śr. `139.88 W` (`0.1991 Wh`, `11` pr.) |
| **2. Generic D3D11 — Insta360 SDR 1080p** (`VID_20261204_154427_001.mp4` + `.fit`) | `generic_d3d11` / `hevc_nvenc` / `NVIDIA GeForce RTX 5070 Ti` | `none` | `142.51` / `42.47` / `16.30` FPS (`wall=8.12 s`) | `41.74 Mbps` (`VBR 40000 / max 50000 / buf 80000 kbps`) | `None` *(n/a w Generic)* | `hevc Main`, `1920x1080`, `yuvj420p`, `bt709/bt709/pc`, `rot=-180` | `rc=0`, `120` V / `187` A, `dts_strict=True`, `pts_unique=True`, `av_delta=0.0147 s`, `0` plików audio | GPU: śr. `221.75 W` (`0.7624 Wh`, `36` pr.); CPU: śr. `143.95 W` (`0.2842 Wh`, `15` pr.) |
| **3. NVIDIA Native — HEVC Main10 HLG** (`GX010418.MP4` + `.fit`) | `nv` / `nv` (`hevc_main10`) / `NVIDIA GeForce RTX 5070 Ti` | `none` | `92.31` / `92.31` / `43.41` FPS (`wall=3.43 s`) | `44.60 Mbps` (`NVENC rc=1 VBR target=40M max=50M vbv=40M`) | `avg_qp=21.44` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | `rc=0`, `120` V / `188` A, `dts_strict=True`, `pts_unique=True`, `av_delta=0.0067 s`, `0` plików audio | GPU: śr. `221.14 W` (`0.2499 Wh`, `13` pr.); CPU: śr. `138.77 W` (`0.1001 Wh`, `6` pr.) |
| **4. NVIDIA Native — AV1 SDR** (`VID_20261204_154427_001.mp4` + `.fit`) | `nv` / `nv` (`av1`) / `NVIDIA GeForce RTX 5070 Ti` | `none` | `70.21` / `70.21` / `23.05` FPS (`wall=5.93 s`) | `49.39 Mbps` (`NVENC rc=1 VBR target=40M max=50M vbv=40M`, `lookahead=16, b_frames=5`) | `None` | `av1 Main`, `3840x2160`, `yuv420p10le`, `bt709/bt709/pc`, `rot=-180` | `rc=0`, `120` V / `188` A, `dts_strict=True`, `pts_unique=True`, `av_delta=0.0067 s`, `0` plików audio | GPU: śr. `227.97 W` (`0.4976 Wh`, `25` pr.); CPU: śr. `147.42 W` (`0.2128 Wh`, `11` pr.) |
| **5. CUDA (`legacy_cuda`) — 1080p** (`VID_20261204_154427_001.mp4` + `.fit`, `hevc_sdr`) | `nv` / `nv` (`FFmpeg streaming`, `overlay_cuda` + `scale_cuda` + `hevc_nvenc`) / `—` | `none` | `15.13` / `10.10` / `9.67` FPS (`wall=13.12 s`) | `10.95 Mbps` (`-b:v 40M -maxrate 40M -bufsize 80M`) | `None` | `hevc Main`, `1920x1080`, `yuvj420p`, `bt709/bt709/pc`, `rot=-180` | `rc=0`, `120` V / `187` A, `dts_strict=True`, `pts_unique=True`, `av_delta=0.0147 s`, `0` plików audio | GPU: śr. `131.57 W` (`0.9647 Wh`, `59` pr.); CPU: śr. `145.73 W` (`0.4924 Wh`, `25` pr.) |
| **6. Wycięcia A/B (`cut_export_probe.py`)** (`GX010418.MP4`, `cuts=[[1.0, 3.0]]`, 120 kl.) | `generic_d3d11` / `hevc_nvenc` / `NVIDIA GeForce RTX 5070 Ti` | `none` | `wall=10.13 s` | `43.11 Mbps` (`VBR 40000 / 50000 / 80000 kbps`) | `None` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | `rc=0`, `120` V / `189` A, `dts_strict=True`, `pts_unique=True`, `av_delta=0.0 s`, `0` plików audio | CPU: śr. `132.59 W` (`0.3282 Wh`, `13` pr.) |
| **7. Kolejka STOP + ponowienie (`queue_restart_harness.py`)** (`cut=1.0:3.0`, 120 kl.) | `generic_d3d11` / `hevc_nvenc` / `NVIDIA GeForce RTX 5070 Ti` | `none` | `27.56` FPS (`wall=10.9 s` po wznowieniu) | `43.11 Mbps` (`VBR 40000 / 50000 / 80000 kbps`) | `None` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | STOP po `3.5 s`: `cancelled`, `partials_locked=[]`, `window_closed=true`; ponowienie: `rc=0`, `120` V / `189` A, `av_delta=0.0 s`, `0` plików audio | — |

### B. Kontrola NVENC API 13.0 (CLI) vs 13.1 (Shared Modern), NVDEC i filtrów CUDA

- **FFmpeg CLI (`runtime/common/ffmpeg/ffmpeg.exe`, zbudowany z NVENC API 13.0) na sterowniku `610.88`:**
  - Próba `h264_nvenc` (`lavfi` -> VBR `20M`): **`rc=0`**.
  - Próba `av1_nvenc` (`lavfi` -> VBR `20M`): **`rc=0`**.
  - Pełny potok **NVDEC + `scale_cuda` + `overlay_cuda` + `hevc_nvenc` VBR `40M`** na `GX010418.MP4`: log potwierdził `[vist#0:0/hevc] Selecting decoder 'hevc' because of requested hwaccel method cuda`, `[hevc] NVDEC capabilities:`, `[Parsed_scale_cuda_0] w:3840 h:2160 fmt:p010le -> w:1920 h:1080 fmt:yuv420p`, `[Parsed_overlay_cuda_3]`, `[hevc_nvenc] Loaded Nvenc version 13.1`, `30 frames encoded; 30 packets muxed`, **`rc=0`**.
- **Shared Modern (`runtime/generic/bin/avcodec-63.dll`, NVENC API 13.1):** potwierdzony w obu eksportach `Generic D3D11` (`hevc_nvenc`, `decoder_mode=D3D11VA`, `zero_copy_decode=1`, `zero_copy_encode=1`, `base_upload_bytes=0`).
- **Geometria HUD i wizualna kontrola `frame60.png`:** we wszystkich eksportach (1–6) klatka 60 potwierdziła prawidłowy obrót `180°`, poprawne kolory HLG i SDR, ostry HUD, kompletną mapę Esri, prędkościomierz z kropką i obrysem, wykresy z kursorami, nową ikonę Lean (`wzor/rower_ico.png`) oraz brak ghostingu i artefaktów.
- **Brak pośrednich plików audio i `ensure_audio_cache`:** w żadnym logu ani katalogu wyjściowym nie wystąpił `ensure_audio_cache` ani pliki `.aac`/`.wav`/`.m4a`.

---

## 5. Testy automatyczne (`pytest`) i domknięcie wcześniejszych raportów E3a

### A. Wymagany zestaw 8 plików `pytest`

Polecenie:
`py -3.14 -m pytest tests/test_mpv_hdr_preview_options.py tests/test_mpv_hwdec.py tests/test_ffmpeg_gpl_pins.py tests/test_generic_pascal_portable.py tests/test_vendor_runtime_isolation.py tests/test_single_pass_gpmf_and_dll_isolation.py tests/test_p10_59l_license_compliance.py tests/test_export_preview_video_restore.py -v`

- **Wynik:** **`76 passed, 1 skipped in 44.58s`** (`EXIT_CODE=0`).
- **1 pominięty (`SKIPPED`):** `test_single_pass_gpmf_and_dll_isolation.py::test_canonical_export_60_frames_intel_qsv` — oczekiwane na stanowisku RTX bez fizycznego GPU Intel QSV.
- **`test_canonical_export_60_frames_generic_d3d11`:** **`PASSED`** (`color_signal=2`, `D3D11VA`, `hevc_nvenc rc=vbr`, `frames=60`, `rc=0`).
- **`test_vendor_runtime_isolation.py`:** wszystkie testy przeszły (`PASSED`), w tym `test_intel_runtime_isolated` po zarchiwizowaniu starych bibliotek `telem_*`.

### B. Dodatkowe testy ukierunkowane (domknięcie E3a `pefile` oraz panel UX P10.59UX)

Polecenie:
`py -3.14 -m pytest tests/test_p10_59e2_generic_d3d11_rename_and_env.py tests/test_p10_59ux_indicator_and_preset_panel.py tests/test_property_editor_scroll.py -q`

- **Wynik:** `29 passed, 1 failed in 14.73s`:
  - `test_p10_59e2_generic_d3d11_rename_and_env.py::test_sc_h_generic_dll_has_exact_17_sc_h_exports_and_abi_v2`: **`PASSED`** — potwierdza pełne rozwiązanie problemu braku `pefile` z raportów E2a/E3a.
  - `test_p10_59ux_indicator_and_preset_panel.py` + `test_property_editor_scroll.py`: wszystkie **`PASSED`** — potwierdzają grupowanie wskaźników, pasek presetów oraz brak kontrolki `Wygładzanie:`.
  - `1 failed`: `test_p10_59e2_generic_d3d11_rename_and_env.py::test_ffmpeg_shared_dll_hashes_unchanged` — nieaktualny historyczny test z etapu P10.59E2 oczekujący starego hasha `avcodec-63.dll` Gyan (`f958e8ae...`) zamiast nowego GPL (`3865939b...`). Zgodnie z ograniczeniami zadania testu nie modyfikowano.

---

## 6. Wykryte regresje oraz testy niewykonane (`NOT TESTED`)

- **Wykryte regresje w nowym runtime GPL na RTX 5070 Ti:** **brak**.
- **Historyczna niespójność testu (niezwiązana z regresją runtime):** `tests/test_p10_59e2_generic_d3d11_rename_and_env.py::test_ffmpeg_shared_dll_hashes_unchanged` nadal sprawdza wycofany hash Gyan `avcodec-63.dll` (`f958e8ae...`) zamiast hasha GPL P10.59L3 (`3865939b...`); aktualne piny FFmpeg GPL weryfikuje `tests/test_ffmpeg_gpl_pins.py` (`PASSED`).
- **Brak zmian w kodzie i brak procesów potomnych:** nie zmieniano kodu źródłowego, testów, pinów ani `APP_VERSION` (`1.18.0`); nie budowano EXE/MSIX; nie wypchnięto `main`; po testach `0` procesów `ffmpeg`/`ffprobe`.
- **Niewykonane testy wraz z przyczyną (`NOT TESTED`):**
  1. **Sekcja Intel Iris Xe (Surface) oraz DELLUCK (Quadro P400 + Intel UHD 730, `test_nvidia_qp_stats.py`, porównanie 300 kl. Pascala):** brak fizycznych GPU Intel Iris Xe, Quadro P400 i UHD 730 na stanowisku `RTX5070TI-WORKSTATION` *(Surface zwalidowany w osobnym raporcie `RAPORT_GENERIC_P10_59L5_VALIDATION_SURFACE.md`; DELLUCK wymaga osobnego uruchomienia na docelowym stanowisku)*.
  2. **Pełny `pytest` oraz rozbudowane benchmarki:** nieuruchamiane zgodnie z ograniczeniami zadania.
