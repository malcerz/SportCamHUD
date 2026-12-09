# SportCamHUD — P10.59E2a: końcowa walidacja Generic D3D11 (Surface / Iris Xe)

- **Data:** 2026-12-09
- **Stanowisko:** `<WORKSTATION_SURFACE>` — `12th Gen Intel(R) Core(TM) i7-1265U` (10C/12T), `Intel(R) Iris(R) Xe Graphics` (`vendor=0x8086`, `device=0x46a8`), Windows 11 (Build `10.0.26300`), Python `3.14.8` x64
- **Wersja sterownika GPU:** `32.0.101.7085` (2026-03-03, Intel Corporation)
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / aktualny commit:** `main` (`e659e16` → fast-forward do `e2a313c93c0b99817d9f6908593106ccdabe30d6`)
- **Status końcowy:** **PASS** *(pełna walidacja Generic D3D11 + Intel Native na stanowisku Surface Iris Xe; GPU NVIDIA RTX 5070 Ti oraz Quadro P400 / UHD 730 nie są obecne na tym stanowisku — wymagają walidacji na swoich stanowiskach docelowych)*
- **Gotowość do wydania `1.19.0`:** **TAK dla stanowiska Intel Iris Xe**; pełna gotowość wielostanowiskowa wymaga domknięcia walidacji na RTX 5070 Ti oraz Quadro P400 + UHD 730.

---

## 1. Zabezpieczenie danych, aktualizacja Git i synchronizacja runtime

1. **Kopia zapasowa przed aktualizacją:** `<BACKUP_ROOT>` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD\{session,logs,remote_telemetry}`, `def_layout.json`, `presets/`).
2. **Aktualizacja `main` przez fast-forward:** `git fetch origin --prune` + `git merge --ff-only origin/main` (`e659e16` → `e2a313c93c0b99817d9f6908593106ccdabe30d6`). Nie użyto `git reset --hard` ani `git clean`; nie przebudowywano żadnej biblioteki i nie zmieniono kodu.
3. **Provisioning runtime:**
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`, pobrano `runtime/generic/bin/sc_h_d3d11_generic.dll`).
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`; opcjonalne pliki `amd/bin/libwinpthread-1.dll`, `intel/bin/avdevice-63.dll`, `intel/bin/avfilter-12.dll` oznaczone jako `MISSING` przy `required: false`).
4. **Weryfikacja nienaruszalności danych użytkownika po wszystkich testach (SHA-256 vs kopia zapasowa):**
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `58501624D69751614360B2CEB3BED9D08051403BC81D397BD2A0E8A8CDB78E63` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `341D05DAA99E5BBF32D7112BD8A209DAE5A42BCC80FEF07A166AF9A558916C81` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`: `7209D11AD7228969D6B325F873816FF1AA687F1E6D39CEB29A366EE600F3DC75` (**UNCHANGED**)
   - `def_layout.json`: `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3` (**UNCHANGED**)

---

## 2. Kontrola 7 bibliotek runtime, ABI Generic i rzeczywiście załadowane DLL

### Zweryfikowane sumy SHA-256 na dysku

| Biblioteka | Ścieżka w `runtime/` | Rozmiar | SHA-256 | Status |
|---|---|---|---|---|
| `sc_h_amd_native.dll` | `runtime/amd/bin/sc_h_amd_native.dll` | `323 584 B` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | **MATCH (`976dbb90`)** |
| `sc_h_gpmf_native.pyd` | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `685 568 B` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | **MATCH (`b22f539d`)** |
| `sc_h_trackup_rotate.dll` | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `15 872 B` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | **MATCH (`9a521957`)** |
| `sc_h_nvenc_native.dll` | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `4 033 478 B` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | **MATCH (`13b67e50`)** |
| `sc_h_nvenc_p400.dll` | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `1 780 736 B` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | **MATCH (`f0ff449e`)** |
| `sc_h_intel_native.dll` | `runtime/intel/bin/sc_h_intel_native.dll` | `283 136 B` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | **MATCH (`7110b6c8`)** |
| `sc_h_d3d11_generic.dll` | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `116 736 B` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | **MATCH (pełny SHA-256)** |

### Kontrola `sc_h_d3d11_generic.dll` i rzeczywiście załadowanych modułów

- **ABI:** `sc_h_generic_get_abi_version() == 2`.
- **Rozmiar konfiguracji:** `sizeof(ScHGenericPipelineConfig) == 200 B`, `sizeof(ScHGenericSourceSegment) == 32 B`.
- **Eksporty PE:** dokładnie **17** eksportów `sc_h_generic_*` (`0` symboli `tg_*` / `telem_*`). Brak zależności `MSVCP140.dll` i `api-ms-win-crt-environment-l1-1-0.dll`.
- **Color capabilities (`sc_h_generic_get_color_caps()`):** **`0x0F`** (`0xF`), tj. 4 bity `SC_H_GENERIC_COLOR_CAP_SDR8_BT709 (1<<0) | HLG10_BT2020 (1<<1) | SDR10_BT709 (1<<2) | SIGNAL_FIELD (1<<3)` w `src/native/generic/d3d11_generic/sc_h_d3d11_generic.h:185-188` (zgodnie z testem `tests/test_p10_59e2_generic_d3d11_rename_and_env.py:78`). *(Wykryta niespójność dokumentacyjna: raport E2 i lista kontrolna podały `0x1F` zamiast rzeczywistego `0x0F` — szczegóły w §6.)*
- **Weryfikacja ABI FFmpeg (`sc_h_generic_verify_libav_abi`):** `rc=0`, `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`.
- **Rzeczywiście załadowane ścieżki DLL w procesie (`psutil.Process.memory_maps()`):**
  - `<REPO_ROOT>\runtime\generic\bin\sc_h_d3d11_generic.dll`
  - `<REPO_ROOT>\runtime\intel\bin\sc_h_intel_native.dll`
  - `<REPO_ROOT>\runtime\generic\bin\sc_h_trackup_rotate.dll`
  - `<REPO_ROOT>\runtime\common\telemetry\gpmf\sc_h_gpmf_native.pyd`
  - `<REPO_ROOT>\runtime\generic\bin\{avcodec-63.dll, avformat-63.dll, avutil-61.dll, swresample-7.dll}`
  - **0 załadowanych `telem_*.dll`**; eksperymentalny Generic GPU HUD nieaktywny (`gpu_hud_ok=0`); domyślny renderer HUD: **`CPU_PILLOW_RGBA`**.

---

## 3. Wyniki eksportów sprzętowych (`Intel(R) Iris(R) Xe Graphics`)

Wszystkie trzy eksporty wykonano kanonicznym harnessem GUI (`tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py`) w izolowanym profilu (`APPDATA`/`LOCALAPPDATA`/`TEMP` poza profilem użytkownika, kopia `def_layout.json` z 17 aktywnymi wskaźnikami HUD, `--frames 120 --bitrate 40M --rotation auto --profile balanced --preview on --capture-preview --grab-gui-at 60`).

| Parametr | 1. Generic D3D11 — GoPro HLG Main10, 4K | 2. Generic D3D11 — Insta360 SDR Full, 1080p | 3. Intel Native — Insta360 SDR Full, 1080p (kontrola współistnienia) |
|---|---|---|---|
| Materiał źródłowy | `<GOPRO_HLG_4K>` + `<GOPRO_FIT>` | `<INSTA360_SDR8_4K>` + `<INSTA360_FIT>` | `<INSTA360_SDR8_4K>` + `<INSTA360_FIT>` |
| Backend / Adapter / Enkoder | `generic_d3d11` / `Intel(R) Iris(R) Xe Graphics` / `hevc_qsv` | `generic_d3d11` / `Intel(R) Iris(R) Xe Graphics` / `hevc_qsv` | `intel_native` / `Intel(R) Iris(R) Xe Graphics` / `onevpl_hevc_sdr` |
| Fallback / Dekoder / Zero-copy | `none` / `D3D11VA` / `zc_dec=1, zc_enc=1, base_upload=0` | `none` / `D3D11VA` / `zc_dec=1, zc_enc=1, base_upload=0` (`LANCZOS3` 4K→1080p) | `none` / `D3D11VA` / `dec->vp=0, vp->enc_cpu=0` |
| Renderer HUD | `CPU_PILLOW_RGBA` (`RECTS`: 16 prostokątów, 46.4%) | `CPU_PILLOW_RGBA` (`FULL_CANVAS`) | `CPU_PILLOW_RGBA` (`MULTIRECT_UPLOAD`) |
| Strumień wideo i kolor | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020` (`color_signal=2`) | `hevc Main`, `1920x1080`, `yuvj420p`, `pc/bt709/bt709/bt709` (`color_signal=1`) | `hevc Main`, `1920x1080`, `yuvj420p`, `pc/bt709/bt709/bt709` (`color_signal=1`) |
| Orientacja (`rotation=-180`, korelacja `frame0`) | `rotation=-180`; corr `0°=0.9999` vs `180°=0.0932` | `rotation=-180`; corr `0°=0.9995` vs `180°=-0.0597` | `rotation=-180`; corr `0°=0.9995` vs `180°=-0.0599` |
| Konfiguracja VBR i bitrate | `40000/50000 kbps, buf=80000 kbit`; wideo `42.85 Mb/s` (kontener `43.12 Mb/s`) | `40000/50000 kbps, buf=80000 kbit`; wideo `42.70 Mb/s` (kontener `42.90 Mb/s`) | `rc=2 (VBR), target=40000, max=50000, buf=10000 KB`; wideo `42.76 Mb/s` (kontener `42.95 Mb/s`) |
| QP | `qp_samples=0` (QSV w `sc_h_d3d11_generic.dll` nie raportuje QP na klatkę) | `qp_samples=0` (j.w.) | `is_cqp=False`, `rate_control="VBR"` |
| Dekodowanie `ffmpeg -xerror` | `120/120` kl., `rc=0`, `0` błędów | `120/120` kl., `rc=0`, `0` błędów | `120/120` kl., `rc=0`, `0` błędów |
| PTS/DTS, LIVE MUX i audio | `dts_monotonic=True`, `pts_ge_dts=True`; `187/187` pakietów AAC (rozmiary identyczne ze źródłem), `v=4.00404s`, `a=3.989271s` (`Δ=0.014769s`), `0` plików pośrednich audio | `dts_monotonic=True`, `pts_ge_dts=True`; `187/187` pakietów AAC (rozmiary identyczne ze źródłem), `Δ=0.014769s`, `0` plików pośrednich audio | `dts_monotonic=True`, `pts_ge_dts=True`, `audio_live_mux=True`; `187/187` pakietów AAC (rozmiary identyczne ze źródłem), `Δ=0.014769s`, `0` plików pośrednich audio |
| Podgląd GPU | `8/8` klatek (`960x540`, `dropped_busy=0`, `errors=0`, `fullscreen_opened/closed=True`) | `8/8` klatek (`960x540`, `dropped_busy=0`, `errors=0`, `fullscreen_opened/closed=True`) | `11/11` klatek (`intel_tap`, `captured=11, failed=0`, `fullscreen_opened/closed=True`) |
| FPS (`pipeline / export / effective`) | `8.89 / 5.32 / 4.35 FPS` (`steady=8.82`) | `17.27 / 8.24 / 5.22 FPS` (`steady=17.13`) | `— / 8.62 / 6.45 FPS` |
| Moc i energia (`Intel Level Zero Package SoC/RAPL`) | śr. `10.40 W`, maks. `12.89 W`, `0.0760 Wh` (`49` próbek) | śr. `11.86 W`, maks. `13.59 W`, `0.0735 Wh` (`41` próbek) | śr. `11.93 W`, maks. `13.87 W`, `0.0823 Wh` (`47` próbek) |

- **Inspekcja wizualna `frame60.png` i `gui_preview_fullscreen.png`:** poprawna orientacja, brak przekłamań kolorów HLG/SDR, ostry obraz, czytelna mapa Esri z czerwoną trasą i znacznikiem pozycji, działający prędkościomierz z czerwoną wskazówką i kropką środkową, kompas, wskaźnik przechyłu (`-0.8°` / `-14.9°`), EXP/ISO/GP/BAT, dystans, bateria Garmin, Solar, wysokość, temperatura oraz wykresy kadencji, tętna i mocy.
- **Współistnienie bibliotek w procesie:** podczas testu 3 `tools/generic_d3d11_real_export.py` załadował `sc_h_d3d11_generic.dll` przy starcie, po czym wykonał pełny eksport Intel Native ładując `runtime\intel\bin\sc_h_intel_native.dll` bez kolizji runtime FFmpeg.

---

## 4. Pomiary geometrii prędkościomierza (`marker_size=7`)

Zweryfikowano `resolve_gauge_marker_outline_px(min_dim)` (`src/indicators/gauge.py:325-339`) oraz pomiar rzeczywistej tekstury RGBA wyrenderowanej przez `compose_overlay()` dla konfiguracji `speed_text` z `def_layout.json` (`marker_size=7`, `show_marker=True`, `shadow_enabled=False`):

| Rozdzielczość | Oczekiwane (wypełnienie / obrys) | `resolve_gauge_marker_radius_px(7, h)` | `resolve_gauge_marker_outline_px(h)` | Pomiar RGBA: czerwone wypełnienie | Pomiar RGBA: szary obrys (`L / R`) | Zgodność |
|---|---|---|---|---|---|---|
| `540p` (`960×540`) | `12 px` / `1 px` | `7 px` | `1 px` | `12×12 px` | `1 px` / `1 px` | **PASS** |
| `720p` (`1280×720`) | `16 px` / `1 px` | `9 px` | `1 px` | `16×16 px` | `1 px` / `1 px` | **PASS** |
| `1080p` (`1920×1080`) | `24 px` / `2 px` | `14 px` | `2 px` | `24×24 px` | `2 px` / `2 px` | **PASS** |
| `4K` (`3840×2160`) | `48 px` / `4 px` | `28 px` | `4 px` | `48×48 px` | `4 px` / `4 px` | **PASS** |

- **Wyjaśnienie niespójności w raporcie E2:** raport E2 błędnie podał stały obrys `1 px`, ponieważ użyty podczas tamtych testów skrypt pomocniczy (`check_speedometer.py:35`) wywołał `resolve_gauge_marker_outline_px(7, h)` z **dwoma** argumentami (przekazując `7` jako `min_dim`, a wysokość `h` jako `reference_min_dim`, przez co `render_scale = 7 / h < 1.0` zawsze zwracało `1`). Produkcyjny renderer w `src/indicators/gauge.py:2493` wywołuje `resolve_gauge_marker_outline_px(min_dim)` z **jednym** argumentem i generuje prawidłowe obrysy `1 / 1 / 2 / 4 px`.

---

## 5. Testy automatyczne i test kolejki Generic (STOP i ponowienie)

1. **Kolejka Generic (`tools/queue_restart_harness.py`, `120 kl.`, `40M`, podgląd ON):**
   - **STOP (`--cancel-after 16.0`):** `status="cancelled"`, `error="Anulowano"`, `partials_locked=[]`, `window_closed=True`, `wall_s=20.4`.
   - **Ponowienie (`--requeue`):** `status="done"`, `error=""`, `fps=7.42`, `out_1.mp4` utworzony, `partials_locked=[]`, `window_closed=True`, `wall_s=30.1`.
2. **Testy `pytest` (6 modułów wymaganych + moduł Intel QSV / izolacja DLL `test_single_pass_gpmf_and_dll_isolation.py`):**
   - `tests/test_p10_59e2_generic_d3d11_rename_and_env.py`
   - `tests/test_generic_d3d11_abi_compat.py`
   - `tests/test_generic_d3d11_selection.py`
   - `tests/test_generic_preview_tap.py`
   - `tests/test_runtime_release_provisioning.py`
   - `tests/test_vendor_runtime_isolation.py`
   - `tests/test_single_pass_gpmf_and_dll_isolation.py`
   - Wynik: **`112 passed, 1 skipped in 65.00s`** (`rc=0`; pominięty wyłącznie `test_generic_d3d11_abi_compat.py::test_backup_dll_is_abi_v1_and_detected` z powodu prawidłowego braku usuniętego pliku legacy ABI v1).
3. **Kontrola procesów potomnych po zakończeniu:** brak aktywnych procesów `ffmpeg`, `ffprobe`, `mpv` ani `SportCamHUD`.

---

## 6. Wykryte problemy i obserwacje (bez modyfikacji kodu)

1. **Błąd zapisu w raporcie E2 (`0x1F` zamiast `0x0F`):** `sc_h_generic_get_color_caps()` w `sc_h_d3d11_generic.dll` (`8bb2a2a8`) oraz w `sc_h_d3d11_generic.h:185-188` zwraca **`0x0F`** (4 zdefiniowane flagi bitowe `0..3`), co potwierdza także asercja w `tests/test_p10_59e2_generic_d3d11_rename_and_env.py:78`. Raport E2 błędnie wpisał `0x1F`. Propozycja poprawki: w dokumentacji i listach kontrolnych ujednolicić oczekiwaną wartość na `0x0F`.
2. **Błąd zapisu w raporcie E2 dot. obrysu kropki (`1 px` vs `1/1/2/4 px`):** opisano w §4 (błędne wywołanie z dwoma argumentami w skrypcie pomiarowym raportu E2; sam kod produkcyjny w `src/indicators/gauge.py` działa prawidłowo).
3. **Pozostałe nieśledzone stare pliki `telem_*.dll`/`.pyd` w `runtime/` na stanowisku:** na dysku w `runtime/` (poza kontrolą Git) nadal znajdują się historyczne pliki z poprzednich wersji (`runtime/amd/bin/telem_amd_native.dll`, `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd`, `runtime/generic/bin/telem_d3d11_generic.dll`, `runtime/generic/bin/telem_trackup_rotate.dll`, `runtime/nvidia/bin/telem_nvenc_native.dll`, `runtime/nvidia/bin/telem_nvenc_p400.dll`), które są flagowane przez `tools/runtime_dist_check.py`. Żaden z nich nie jest ładowany przez aplikację ani testy (ze względu na zakaz `git clean` / zmian na stanowisku nie były usuwane). Propozycja porządkowa: po zakończeniu walidacji na wszystkich stanowiskach usunąć te 6 osieroconych plików `telem_*` z katalogu `runtime/` na stanowisku lub dodać opcjonalny tryb czyszczenia legacy w `provision_runtime.py`.
4. **Stanowiska nieprzetestowane na tym komputerze (`NOT TESTED`):** RTX 5070 Ti oraz Quadro P400 + Intel UHD 730 (`generic_pascal`, NVENC API 13.0) nie są obecne na tym stanowisku i wymagają uruchomienia na odpowiednich stanowiskach.
