# SportCamHUD — P10.59L5: walidacja końcowego runtime GPL na Intel Iris Xe (Surface)

- **Data:** 2026-12-12
- **Stanowisko:** `SURFACEMAL` — Windows 11 Pro (`10.0.26300`, Build `26300`), 16 GiB RAM
- **CPU:** `12th Gen Intel(R) Core(TM) i7-1265U` (`10` rdzeni / `12` wątków)
- **GPU i sterownik:** `Intel(R) Iris(R) Xe Graphics` (`PCI\VEN_8086&DEV_46A8`, LUID `00000000:0000c9fa`), sterownik `32.0.101.7085` (2026-03-03)
- **Środowisko Python:** Python `3.14.8` x64 (`pefile`, `cryptography`, `pytest 9.2.0`, `PySide6 6.11.1`, `OpenCV 5.0.0`)
- **Katalog projektu:** `C:\_DEV\SportCamHUD-generic`
- **Gałąź / wymagany commit:** `main` → fast-forward z `3e09054` do **`347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`** (`10` commitów przed `origin/main` `248dee8de090065091b5cf8d92ae19bc2bf95b7b`)
- **Wersja aplikacji (`pyproject.toml`):** `1.18.0` (niezmieniona)
- **Status stanowiska:** **`PASS`** *(pełna walidacja runtime GPL, podglądu `libmpv`, eksportów `Generic D3D11` i `Intel Native`, filtrów `QSV`, wycięć A/B, STOP+ponowienia oraz ukierunkowanych testów `pytest`)*
- **Gotowość stanowiska do wydania `1.19.0`:** **TAK (`READY`) dla Intel Iris Xe (`SURFACEMAL`)** *(globalna gotowość wydania `1.19.0` wymaga jeszcze domknięcia walidacji na stanowiskach RTX 5070 Ti oraz DELLUCK Quadro P400 + UHD 730)*

---

## 1. Aktualizacja stanowiska i zabezpieczenie danych

1. **Kopia zapasowa przed aktualizacją:** utworzono poza repozytorium (`<USERPROFILE>\.sportcamhud-private-backups\p10_59l5_surface_20261212`), obejmującą:
   - `%APPDATA%\SportCamHUD\{app_preferences.json,export_queue.json}`,
   - `%LOCALAPPDATA%\SportCamHUD\session\{active_layout.json,telemetry_sync.json}`,
   - `def_layout.json`, `presets\`, `wzor\`,
   - dotychczasowy `libmpv-2.dll`, `runtime\common\ffmpeg`, `runtime\generic\bin`, `runtime\intel\bin`,
   - pełny zrzut stanu Git (`pre_p10_59l5_all.bundle`, `HEAD.txt`, `branches.txt`, `status.txt`, `diff.patch`).
2. **Synchronizacja Git i weryfikacja paczki walidacyjnej:**
   - Wykonano `git fetch origin` (pobrano aktualizacje zdalne bez cofania lokalnej gałęzi do `origin/main`, bez `git reset --hard` i bez `git clean`).
   - Zweryfikowano `Z:\SportCamHUD-P10.59L4-cross-gpu-validation.zip`: rozmiar **`242 283 678 B`**, SHA-256 **`6043765e55c033db5aaab2626792cd6fc61a2f357ccaf0a54bd5a3e47061bec1`** (**MATCH**).
   - Zweryfikowano `Z:\SportCamHUD-P10.59L4-cross-gpu-validation\SHA256SUMS.txt`: **36/36** plików zgodnych (`bad: []`).
3. **Zastosowanie `Apply_P10_59L4_Validation.ps1` i fast-forward `main`:**
   - Pierwsze uruchomienie na istniejącym drzewie roboczym bez `-SeedFrom` zatrzymało się na `runtime_dist_check` (brak lokalnych kopii `msvcp140.dll`, `vcruntime140.dll`, `vcruntime140_1.dll` oraz `python\python3*.dll` wymaganych przez kontrolę zamknięcia importów app-local).
   - Po przekazaniu `-SeedFrom "%LOCALAPPDATA%\Programs\SportCamHUD"` i uzupełnieniu `vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140.dll` z `System32` do `runtime\generic\bin\` (zgodnie z gałęzią `-CloneFresh` skryptu `Apply_P10_59L4_Validation.ps1`), uruchomienie `Apply_P10_59L4_Validation.ps1` zakończyło się pełnym sukcesem (`HEAD=347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`, `provision: OK`, `runtime_dist_check: OK`).
   - Wykonano `git checkout main` + `git merge --ff-only p10-59l4-validation` — lokalna gałąź `main` zaktualizowana przez czysty fast-forward z dostarczonego bundle do `347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`.
4. **Nienaruszalność danych użytkownika po zakończeniu wszystkich testów (SHA-256 vs kopia zapasowa):**
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `69ABB297F2F428D3847F0B7E2AFC98D4045559E2912DB14E6C0AED5486E9E19C` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `2829C3EB6C53CDEED4DF0E4B55616A22A98A6E439045BF94E4DCCA317A02B88C` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`: `8B4534D416EC1748CBD6A218AFDBB45470A75E57869F25C9BB83CBD68AB0ACD8` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\telemetry_sync.json`: `3C26544F1727DFA3C195BF159F8AE0F32AD585BEBDACA5ADA3269C24A4AB8194` (**UNCHANGED**)
   - `def_layout.json` w repozytorium zaktualizowany przez fast-forward do `971CE56D9A1301E9319E912D1E973C81F062A369A0E7CB913C288309653DC0B8` (usunięcie prywatnego fontu w P10.59L2; poprzednia wersja zachowana w kopii zapasowej).

---

## 2. Kontrola runtime, zgodność pinów i załadowane biblioteki

### A. Weryfikacja SHA-256 i rozmiarów wymaganych artefaktów

| Składnik | Ścieżka w repozytorium | Rozmiar [B] | Prefiks / pełny SHA-256 | Status |
|---|---|---:|---|---|
| FFmpeg CLI | `runtime/common/ffmpeg/ffmpeg.exe` | 47 075 840 | `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` | **MATCH (`2ff19c0b`)** |
| FFprobe | `runtime/common/ffmpeg/ffprobe.exe` | 46 894 592 | `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` | **MATCH (`e9854a5b`)** |
| FFmpeg Shared Modern (`generic`) | `runtime/generic/bin/avcodec-63.dll` | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` | **MATCH (`3865939b`)** |
| FFmpeg Shared Modern (`intel`) | `runtime/intel/bin/avcodec-63.dll` | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` | **MATCH (`3865939b`)** |
| FFmpeg Shared Pascal | `runtime/generic/bin_pascal/avcodec-63.dll` | 30 998 528 | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` | **MATCH (`8814dd52`)** |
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

- **`libmpv-2.dll`:** rozmiar `64 693 248 B`, `mpv_client_api_version() == 2.5` (`131077`), liczba eksportów C API w PE: **`54`**.
- **`ffmpeg.exe -version`:** `ffmpeg version 9.0.1-SportCamHUD-P10.59L3`, zbudowany `clang 23.1.3`, `--enable-gpl --enable-version3` (bez `--enable-nonfree`), `libavutil 61.1.101`. Brak starych binariów Gyan, Shinchiro oraz wycofanej ikony Lean.
- **`download_mpv.py`:** zweryfikowano delegację wyłącznie do `tools/provision_runtime.py --vendors app` (brak odwołań do `shinchiro`).
- **`tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check`:** `provision: OK` (`rc=0`; opcjonalne `amd/bin/libwinpthread-1.dll`, `intel/bin/avdevice-63.dll`, `intel/bin/avfilter-12.dll` oznaczone jako opcjonalne).
- **`tools/runtime_dist_check.py C:\_DEV\SportCamHUD-generic --dev-tree --load-intel`:** `runtime_dist_check: OK` (`"ok": true`, `manifest_files_checked: 26`, `native_imports_checked: 33`, `problems: []`, `intel_load: {"loaded": true, "missing_exports": []}`).
- **`sc_h_generic_verify_libav_abi()`:** `rc=0` (`ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14`).
- **Rzeczywiście załadowane ścieżki DLL w jednym procesie Pythona (`psutil.Process().memory_maps()`):**
  - `C:\_DEV\SportCamHUD-generic\libmpv-2.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\generic\bin\avcodec-63.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\generic\bin\avformat-63.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\generic\bin\avutil-61.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\generic\bin\swresample-7.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\generic\bin\sc_h_d3d11_generic.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\generic\bin\sc_h_trackup_rotate.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\intel\bin\sc_h_intel_native.dll`
  - `C:\_DEV\SportCamHUD-generic\runtime\common\telemetry\gpmf\sc_h_gpmf_native.pyd`
  - `C:\_DEV\SportCamHUD-generic\runtime\telemetry_parser\telemetry_parser\telemetry_parser.cp314-win_amd64.pyd`
  - `C:\Windows\System32\d3d11.dll`

---

## 3. Walidacja nowego `libmpv` w rzeczywistym GUI

Wszystkie testy wykonano w rzeczywistym GUI (`MainWindow` + `AppController`, bez `QT_QPA_PLATFORM=offscreen`, w izolowanych katalogach użytkownika) przy użyciu:
1. Kanonicznego harnessu `SportCamHUD.py --test-first-preview` na `GX020079.MP4` + `GX020079.fit`:
   - `pass: true`, `first_gui_frame_s = 9.262 s`, `first_visible_s = 9.333 s`, `map_prep_s = 6.154 s` (`74` kafelki Esri), `hwdec=d3d11va`, `interop=d3d11va`, `vo=gpu-next`, `gpu_ctx=d3d11`, `fmt=d3d11`.
   - Czyste zamknięcie: `[PROC] playback stopped; MPV and compositing worker joined`, `[PROC] GUI closeEvent complete`, `QApplication returned rc=0`.
2. Pełnej sekwencji kontrolnej w rzeczywistym GUI dla dostępnych materiałów (`scratch/p10_59l5_mpv_all/validate_mpv_all.py`, wszystkie klatki i zrzuty zweryfikowane wizualnie):

| Materiał | Pierwsza klatka [s] | `hwdec` / `interop` | `vo` / `gpu_ctx` / `fmt` | `current-ao` / audio | Odtwarzanie (2.5 s) & dropy | Seek (start / środek / koniec) [s] | Klatka po klatce (`step`/`back`) | Kolory, orientacja, HUD i Lean |
|---|---:|---|---|---|---|---|---|---|
| **GoPro 4K HLG Main10** (`GX020079.MP4` + `.fit`, `3840x2160`, `rot=-180`) | `7.896` | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `aac` | `+2.502 s`, `dec_drop=0`, `frame_drop=3` (start) | `0.2→0.2`, `18.87→18.886`, `36.24→36.236` (`hud_synced=true`) | `2.002 → 2.0354 → 2.0687 → 2.0354` (**OK**) | Tonemapping HLG (`bt.2390`), prawidłowo odwrócone (`180°`), pełny HUD + nowa ikona Lean (`-2.1°`) |
| **Insta360 4K SDR Full** (`VID_20261204_154427_001.mp4` + `.fit`, `3840x2160`, `rot=-180`) | `1.484` | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `aac` | `+2.536 s`, `dec_drop=0`, `frame_drop=0` | `0.2→0.2`, `737.42→737.437`, `1473.34→1473.34` (`hud_synced=true`) | `2.002 → 2.0354 → 2.0687 → 2.0354` (**OK**) | Naturalne kolory `bt.709` Full, obrót `180°` poprawny |
| **DJI 4K SDR Limited** (`DJI_20260928071657_0002_D.MP4`, `3840x2160`, `rot=-180`) | `5.160` | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `aac` | `+2.496 s`, `dec_drop=0`, `frame_drop=0` | `0.2→0.2`, `1.25→1.268`, `1.0→1.001` (`hud_synced=true`) | `0.634 → 0.6673 → 0.7007 → 0.6673` (**OK**) | Poprawne `bt.709` Limited, obrót `180°` poprawny |
| **H.264 High 720p** (`DJI_20260928071657_0002_D.LRF`, `1280x720`, `rot=-180`) | `3.739` | `d3d11va` / `d3d11va` | `gpu-next` / `d3d11` / `d3d11` | `wasapi` / `aac` | `+2.496 s`, `dec_drop=0`, `frame_drop=0` | `0.2→0.2`, `1.25→1.268`, `1.0→1.001` (`hud_synced=true`) | `0.634 → 0.6673 → 0.7007 → 0.6673` (**OK**) | Poprawne `bt.709` Limited, brak fallbacku CPU |
| **AV1** | `NOT TESTED` | — | — | — | — | — | — | Brak pliku testowego AV1 na stanowisku / zasobach sieciowych |

- Brak nieoczekiwanego fallbacku na dekodowanie programowe CPU w żadnym z 4 przetestowanych materiałów (`hwdec_current=d3d11va` podczas inicjalizacji i odtwarzania).
- **Panel presetów i usunięcie kontrolki „Wygładzanie” (Sekcja 7):** wizualna inspekcja okna GUI oraz test `PropertyEditor` wykazały obecność pogrupowanych strumieni (`Dane kamery` / `Dane aktywności`), dolnego paska presetów oraz `dead_smoothing_labels: []`.

---

## 4. Eksporty sprzętowe i weryfikacja wyników (Surface Iris Xe)

Wszystkie eksporty uruchomiono kanonicznym harnessem (`tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` oraz `tools/queue_restart_harness.py` dla wycięć A/B), z aktywnym pełnym HUD (`def_layout.json`), włączonym podglądem GPU (`--preview on --capture-preview`), VBR `40M` (`target=40000 kb/s`, `max=50000 kb/s`), bez plików pośrednich audio (`LIVE MUX`).

### A. Zbiorcza tabela wyników eksportów

| Przypadek | `actual_backend` / `actual_encoder` / `actual_adapter` | `fallback_reason` | FPS (pipeline / pętla / sesja / wall) | Bitrate wideo (`ffprobe`) & VBR | QP / QIndex | Kolory, profil, rozdzielczość, orientacja | Dekodowanie `ffmpeg -xerror` / `PTS/DTS` / `LIVE MUX` / pliki audio | Energia (`Intel Level Zero SoC/RAPL`) |
|---|---|---|---|---|---|---|---|---|
| **1. Generic D3D11 — HLG Main10 4K** (120 kl., `GX020079`) | `generic_d3d11` / `hevc_qsv` / `Intel(R) Iris(R) Xe Graphics` | `none` | `18.69` / `10.16` / `7.78` FPS (`wall_s=16.63 s`) | `42 752 kb/s` (`Default VBR`, `40M/50M`) | `None` *(niedostępne w Intel QSV)* | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | `rc=0` (`0 B` stderr), `dts_strict=True`, `pts_unique=True`, `187/187` pakietów AAC MD5=orig, `0` plików audio | śr. `15.01 W` (max `17.21 W`), `0.0637 Wh` (`30` próbek) |
| **2. Generic D3D11 — SDR 1080p** (120 kl., `DJI_0010.MP4` + `.fit`) | `generic_d3d11` / `hevc_qsv` / `Intel(R) Iris(R) Xe Graphics` | `none` | `38.52` / `16.20` / `10.76` FPS (`wall_s=12.15 s`) | `41 113 kb/s` (`Default VBR`, `40M/50M`) | `None` *(niedostępne w Intel QSV)* | `hevc Main`, `1920x1080`, `yuv420p`, `bt709/bt709/tv`, `rot=-180` | `rc=0` (`0 B` stderr), `dts_strict=True`, `pts_unique=True`, `187/187` pakietów AAC MD5=orig, `0` plików audio | śr. `14.96 W` (max `17.93 W`), `0.0463 Wh` (`22` próbki) |
| **3. Intel Native — SDR 8-bit** (120 kl., `DJI_0010.MP4` + `.fit`) | `intel_native` / `onevpl_hevc_sdr` / `Intel(R) Iris(R) Xe Graphics` | `none` | `—` / `15.86` / `13.48` FPS (`wall_s=10.72 s`) | `40 649 kb/s` (`VBR`, `is_cqp=False`, `rate_control=2`, `40M/50M`) | `None` *(niedostępne w oneVPL)* | `hevc Main`, `3840x2160`, `yuv420p`, `bt709/bt709/tv`, `rot=-180` | `rc=0` (`0 B` stderr), `dts_strict=True`, `pts_unique=True`, `187/187` pakietów AAC MD5=orig, `0` plików audio | śr. `15.01 W` (max `17.04 W`), `0.0404 Wh` (`19` próbek) |
| **4. Intel Native — HLG Main10** (120 kl., `GX020079`) | `intel_native` / `onevpl_hevc` / `Intel(R) Iris(R) Xe Graphics` | `none` | `—` / `15.06` / `12.76` FPS (`wall_s=10.8 s`) | `42 790 kb/s` (`VBR`, `is_cqp=False`, `rate_control=2`, `40M/50M`) | `None` *(niedostępne w oneVPL)* | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | `rc=0` (`0 B` stderr), `dts_strict=True`, `pts_unique=True`, `187/187` pakietów AAC MD5=orig, `0` plików audio | śr. `15.12 W` (max `17.62 W`), `0.0407 Wh` (`19` próbek) |
| **5. Krótki eksport z wycięciami A/B** (60 kl., `cut=1.0:3.0`, `Generic D3D11`) | `generic_d3d11` / `hevc_qsv` / `Intel(R) Iris(R) Xe Graphics` | `none` | `23.10` / `7.95` / `4.57` FPS (`wall_s=18.2 s`) | `45 659 kb/s` (`Default VBR`, `40M/50M`) | `None` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | `rc=0` (`0 B` stderr), `dts_strict=True`, `pts_unique=True`, LIVE MUX `aac` `95` pkt (`2.002 s`), `0` plików audio | — |
| **6. STOP w klatce 20 + ponowienie 60 kl.** (`Generic D3D11 1080p`) | `generic_d3d11` / `hevc_qsv` / `Intel(R) Iris(R) Xe Graphics` | `none` | restart: `41.41` FPS pipeline (`wall_s=8.21 s`) | `46 655 kb/s` (`Default VBR`, `40M/50M`) | `None` | `hevc Main 10`, `1920x1080`, `yuv420p10le`, `bt2020nc/arib-std-b67/pc`, `rot=-180` | anulowanie czyste (`worker_alive=False`, brak `export.mp4`); `restart.mp4` `rc=0`, `dts_strict=True`, `pts_unique=True`, `93/93` AAC MD5=orig, `0` plików audio | śr. `15.08 W`, `0.0299 Wh` |

### B. Szczegóły weryfikacji QSV, geometrii HUD i VBR

- **Rzeczywiste działanie filtrów QSV w `runtime/common/ffmpeg/ffmpeg.exe`:** uruchomiono pełny graf sprzętowy `-hwaccel qsv -hwaccel_output_format qsv` → `vpp_qsv=w=1920:h=1080:format=nv12` → `scale_qsv=w=1280:h=720` → `hwupload` + `overlay_qsv=x=40:y=40:shortest=1` → `hevc_qsv` (30 klatek z `GX020079.MP4`): **`rc=0` (`1.23x`)**, wynik `hevc 1280x720`, pełne dekodowanie `ffmpeg -xerror` **`rc=0`**.
- **Weryfikacja VBR:** zarówno w `Generic D3D11` (`Default VBR`, `bitrate=40000000 max=50000000 buffer=80000000`), jak i w `Intel Native` (`is_cqp=False`, `rate_control=2` VBR, `target_kbps=40000`, `max_kbps=50000`) potwierdzono rzeczywiste kodowanie VBR bez zastępowania stałym QP.
- **Geometria HUD i orientacja:** wizualna inspekcja wyekstrahowanych klatek `export_frame30.png` dla wszystkich 4 głównych eksportów potwierdziła prawidłowy obrót obrazu (`rotation=-180` odwrócone do góry nogami nie występuje), ostre skalowanie 4K → 1080p, poprawne kolory HLG i SDR oraz pełną spójność wskaźników HUD (w tym nowej ikony Lean `+3.5°` w `generic-hlg-4k` i `intel-hlg-4k`).
- **Wykorzystanie GPU w trakcie eksportów (`supervise.json`):** `gpu_3d_max` do `73.8%` (`Generic`) i `98.3%` (`Intel Native`), `gpu_dec_max` do `38.2%`; w `Generic D3D11` dodatkowo `zero_copy_decode=1`, `zero_copy_encode=1`, `hevc_hw_decode_active=True` w `Intel Native`.
- **Wycięcia A/B:** log potwierdza `CUT seek segment=1/2 source_first=0 frames=30` oraz `CUT seek segment=2/2 source_first=90 frames=1041` (pominięcie przedziału `1.0:3.0 s`), synchronizację audio `2.002 s` (`95` ramek AAC) w ramach pojedynczego potoku LIVE MUX bez plików pośrednich.

---

## 5. Wyniki testów automatycznych (`pytest`)

Uruchomiono wyłącznie wskazany podzbiór testów (bez pełnego `pytest`), z przypisaniem `SC_H_TEST_MEDIA_HLG` / `SC_H_TEST_MEDIA_HLG_FIT` / `SC_H_TEST_MEDIA_SDR` / `SC_H_TEST_MEDIA_SDR_FIT`:

```text
89 passed in 71.64s (0:01:11)
```

- `tests/test_mpv_hdr_preview_options.py`: `5 passed`
- `tests/test_mpv_hwdec.py`: `9 passed`
- `tests/test_ffmpeg_gpl_pins.py`: `3 passed`
- `tests/test_generic_pascal_portable.py`: `12 passed`
- `tests/test_vendor_runtime_isolation.py`: `16 passed`
- `tests/test_single_pass_gpmf_and_dll_isolation.py`: `17 passed` — w tym **`test_canonical_export_60_frames_intel_qsv PASSED`** (wcześniej pomijany na stanowisku AMD) oraz `test_canonical_export_60_frames_generic_d3d11 PASSED`
- `tests/test_p10_59l_license_compliance.py`: `8 passed`
- `tests/test_export_preview_video_restore.py`: `7 passed`
- `tests/test_p10_59ux_indicator_and_preset_panel.py`: `12 passed` (potwierdza działanie nowego panelu presetów, grupowania `Dane kamery`/`Dane aktywności`, ukrycie nieaktywnego wygładzania oraz brak wpływu wygładzania na render)

---

## 6. Wykryte regresje oraz testy niewykonane

- **Wykryte regresje na stanowisku Surface Iris Xe:** **brak**.
- **Zachowanie izolacji i brak zmian w kodzie:** nie zmieniono kodu źródłowego, testów, pinów, `APP_VERSION` (`1.18.0`), nie przebudowywano bibliotek i nie budowano EXE/MSIX. Brak osieroconych procesów potomnych (`SportCamHUD`, `ffmpeg`, `ffprobe`, `mpv`) po zakończeniu testów.
- **Niewykonane testy wraz z przyczyną (`NOT TESTED`):**
  1. **Podgląd AV1 w `libmpv`:** brak pliku testowego AV1 na stanowisku i zasobach sieciowych.
  2. **Scenariusze RTX 5070 Ti (`Generic D3D11`, `NVIDIA Native`, `CUDA` `overlay_cuda`/`scale_cuda`, NVENC 13.0/13.1, NVDEC, domknięcie E3a `pefile`):** brak fizycznego GPU NVIDIA RTX 5070 Ti na stanowisku `SURFACEMAL` (wymaga osobnej walidacji na stanowisku RTX).
  3. **Scenariusze DELLUCK (`Quadro P400` + `UHD 730`, `bin_pascal`, CLI NVENC 13.0, `test_nvidia_qp_stats.py`, porównanie 300 kl. Pascala):** brak fizycznych GPU Quadro P400 / UHD 730 na stanowisku `SURFACEMAL` (wymaga osobnej walidacji na stanowisku DELLUCK).
  4. **Pełny `pytest` oraz rozbudowane benchmarki:** nieuruchamiane zgodnie z ograniczeniami zadania.
