# SportCamHUD — P10.59E2a: końcowa walidacja Generic D3D11 (`MALCERZPC` / RTX 5070 Ti)

- **Data:** 2026-12-10
- **Stanowisko:** `MALCERZPC` — `AMD Ryzen 9 5950X 16-Core Processor` (16C/32T), `NVIDIA GeForce RTX 5070 Ti` (`vendor=0x10de`, `device=0x2c05`, LUID `00000000:000149c6`, VRAM `16303 MiB`, PCI `00000000:2D:00.0`), Windows 11 Pro (Build `10.0.26300`), Python `3.14.6` x64
- **Wersja sterownika GPU:** NVIDIA `610.88` (WDDM `32.0.16.1088`, 2026-07-22, VBIOS `98.03.58.00.92`)
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / aktualny commit:** `main` (`afee141` → fast-forward do `3e09054c219132ca0a075d642a2c88d38f10a49d`, zawiera wymagany minimalny commit `e2a313c93c0b99817d9f6908593106ccdabe30d6` oraz `P10.59E3`)
- **Status końcowy:** **PASS** *(pełna walidacja Generic D3D11 + współistnienie NVIDIA Native na RTX 5070 Ti; 2 błędy w `pytest` wynikają wyłącznie ze stanu środowiska stanowiska — brak pakietu dev `pefile` oraz nieusunięty legacy plik `telem_intel_native.dll` w `runtime/intel/bin/`, niezaładowany przez aplikację — zero błędów w kodzie i bibliotekach DLL)*
- **Gotowość do wydania `1.19.0`:** **TAK** *(domknięto ostatnie stanowisko GPU — wszystkie 4 platformy: AMD, Intel Iris Xe, Quadro P400 + Intel UHD 730 oraz NVIDIA RTX 5070 Ti zostały zwalidowane na tej samej opublikowanej `sc_h_d3d11_generic.dll` `8bb2a2a8...` bez przebudowywania DLL)*

---

## 1. Zabezpieczenie danych, aktualizacja Git i synchronizacja runtime

1. **Kopia zapasowa przed aktualizacją:** `<BACKUP_ROOT>` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `def_layout.json`, `def_layout.diff`, `presets/`).
2. **Aktualizacja `main` przez fast-forward:** `git fetch origin` + `git merge --ff-only origin/main` (`afee141` → `3e09054c219132ca0a075d642a2c88d38f10a49d`). Nie użyto `git reset --hard` ani `git clean`; nie przebudowano żadnej biblioteki i nie zmieniono kodu.
3. **Provisioning runtime:**
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`; pobrano `runtime/intel/bin/sc_h_intel_native.dll`, `runtime/nvidia/bin/sc_h_nvenc_p400.dll`, `runtime/generic/bin/sc_h_d3d11_generic.dll`).
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`; opcjonalne pliki `intel/bin/avdevice-63.dll` i `intel/bin/avfilter-12.dll` oznaczone jako `MISSING` przy `required: false`; zgłoszono 10 historycznych plików `telem_*` w `runtime/` jako `ARCHIVABLE` z `--archive-legacy`, nieładowanych przez aplikację).
4. **Weryfikacja nienaruszalności danych użytkownika po wszystkich testach (SHA-256 vs stan bazowy przed testami):**
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `861935B23A40BAA128FD87013E35348DCD49F15982EBE04485A3BD497796BA49` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `19208EA191932EA623D40F6062BFC7CB0B8EFE911F5ACF3B807C64705BAC2C2B` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`: `6122DC4F16ECC2157A79CAA7864C2E3086EC76F45F4951F4F3B5D6D0DC13F82D` (**UNCHANGED**)
   - `def_layout.json`: `BA4EEB388EE2B1721712A78E3E759102DFDAF2457005C623982EFA328D41019B` (**UNCHANGED**)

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
- **Eksporty i importy PE (zweryfikowane niezależnym parserem PE):** dokładnie **17** eksportów `sc_h_generic_*`, `0` symboli `tg_*` / `telem_*`, brak zależności `MSVCP140.dll` oraz `api-ms-win-crt-environment-l1-1-0.dll`.
- **Color capabilities (`sc_h_generic_get_color_caps()`):** **`0x0F`** (`15`), czyli 4 zdefiniowane bity (`SDR8_BT709 | HLG10_BT2020 | SDR10_BT709 | SIGNAL_FIELD`). *(Potwierdzono niezależnie błąd dokumentacyjny w raporcie E2 i liście kontrolnej, które podały `0x1F` zamiast rzeczywistego `0x0F` — szczegóły w §6.)*
- **Weryfikacja ABI FFmpeg (`sc_h_generic_verify_libav_abi`):** `rc=0`, `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`.
- **Probe enkodera (`probe_encoder(0, 'hevc_nvenc', 3840, 2160, True, 40000)`):** `ok=True`, `hw_frames_input=1`, `sps_profile_idc=2`, `10-bit`, `40000/50000/80000`, `open_ms=112.5 ms`.
- **Rzeczywiście załadowane ścieżki DLL w procesie (`psutil.Process.memory_maps()`):**
  - `<REPO_ROOT>\runtime\generic\bin\sc_h_d3d11_generic.dll`
  - `<REPO_ROOT>\runtime\generic\bin\{avcodec-63.dll, avformat-63.dll, avutil-61.dll, swresample-7.dll}`
  - W teście współistnienia dodatkowo: `<REPO_ROOT>\runtime\nvidia\bin\sc_h_nvenc_native.dll` (`sha256=13b67e50...`)
  - **0 załadowanych `telem_*.dll`**; eksperymentalny Generic GPU HUD nieaktywny (`has_hud_exports=False`, `gpu_hud_ok=0`); domyślny renderer HUD: **`CPU_PILLOW_RGBA`**.

---

## 3. Wyniki eksportów sprzętowych (`MALCERZPC` — `NVIDIA GeForce RTX 5070 Ti`)

Wszystkie trzy eksporty wykonano kanonicznym harnessem GUI (`tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py`) w izolowanym profilu (`APPDATA`/`LOCALAPPDATA`/`TEMP` poza profilem użytkownika, kopia `def_layout.json` z 17 aktywnymi wskaźnikami HUD, `--frames 120 --bitrate 40M --rotation auto --profile balanced --preview on --capture-preview --grab-gui-at 60`).

*(Uwaga operacyjna dla eksportu 2: przy pierwszym uruchomieniu na dysku `C:` preflight miejsca na dysku prawidłowo zablokował zapis z kodem `ENOSPC` (`12.09 GB` wolne vs `13.95 GB` szacowane dla 24-minutowego klipu źródłowego). Katalog wyjściowy eksportu 2 przeniesiono na dysk lokalny `F:` (`145.9 GB` wolne). Ponadto `--resolution` w `generic_d3d11_real_export.py` wymaga wartości `1080p` — po użyciu `--resolution 1080p` uzyskano docelowe wyjście `1920x1080`.)*

| Parametr | 1. Generic D3D11 — GoPro HLG Main10, 4K | 2. Generic D3D11 — Insta360 SDR Full, 1080p | 3. NVIDIA Native — GoPro HLG Main10, 4K (kontrola współistnienia) |
|---|---|---|---|
| Materiał źródłowy | `<GOPRO_HLG_4K>` + `<GOPRO_FIT>` | `<INSTA360_SDR_4K>` + `<INSTA360_FIT>` | `<GOPRO_HLG_4K>` + `<GOPRO_FIT>` |
| Backend / Adapter / Enkoder | `generic_d3d11` / `NVIDIA GeForce RTX 5070 Ti` / `hevc_nvenc` | `generic_d3d11` / `NVIDIA GeForce RTX 5070 Ti` / `hevc_nvenc` | `nv` (`native_d3d11`) / `NVIDIA GeForce RTX 5070 Ti` / `nv` (NVENC HEVC Main10) |
| Fallback / Dekoder / Zero-copy | `none` / `D3D11VA` / `zc_dec=1, zc_enc=1, base_upload=0` | `none` / `D3D11VA` / `zc_dec=1, zc_enc=1, base_upload=0` (4K→1080p) | `none` / `D3D11VA` / natywny shader D3D11 + NVENC |
| Renderer HUD | `CPU_PILLOW_RGBA` (`FULL_CANVAS`) | `CPU_PILLOW_RGBA` (`FULL_CANVAS`) | NVIDIA Native D2D11 (`17/17` submitted, `4.256 ms/kl.`) |
| Strumień wideo i kolor | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020` (`color_signal=2`) | `hevc Main`, `1920x1080`, `yuvj420p`, `pc/bt709/bt709/bt709` (`color_signal=1`) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020` |
| Orientacja (`rotation=-180`, korelacja `frame0`) | `rotation=-180`; corr `0°=0.9444` vs `180°=0.0472` | `rotation=-180`; corr `0°=0.9294` vs `180°=-0.1441` | `rotation=-180`; corr `0°=0.9435` vs `180°=0.0471` |
| Konfiguracja VBR i bitrate | `preset=p4, rc=vbr, 40000/50000 kbps, buf=80000 kbit`; wideo `43.68 Mb/s` (kontener `43.94 Mb/s`) | `preset=p4, rc=vbr, 40000/50000 kbps, buf=80000 kbit`; wideo `41.59 Mb/s` (kontener `41.78 Mb/s`) | `rc=1 (VBR), target=40000, max=50000, vbv=40000 kbit, multipass=1, b=3`; wideo `44.95 Mb/s` (kontener `45.14 Mb/s`) |
| QP | `qp_samples=0` (`hevc_nvenc` w Generic nie raportuje per-frame QP) | `qp_samples=0` (j.w.) | `mean_qp=21.08`, `median=22.0`, `min=15`, `max=24` (`I=20.00, P=17.70, B=22.24`) |
| Dekodowanie `ffmpeg -xerror` | `120/120` kl., `rc=0`, `0` błędów | `120/120` kl., `rc=0`, `0` błędów | `120/120` kl., `rc=0`, `0` błędów |
| PTS/DTS, LIVE MUX i audio | `dts_monotonic=True`, `pts_ge_dts=True`; `187/187` pakietów AAC (rozmiary identyczne ze źródłem), `v=4.004s`, `a=3.989333s` (`Δ=0.014667s`), `0` plików pośrednich audio | `dts_monotonic=True`, `pts_ge_dts=True`; `187/187` pakietów AAC (rozmiary identyczne ze źródłem), `v=4.004s`, `a=3.989333s` (`Δ=0.014667s`), `0` plików pośrednich audio | `dts_monotonic=True`, `pts_ge_dts=True`; `188/188` pakietów AAC (rozmiary identyczne ze źródłem), `v=4.004s`, `a=4.010667s` (`Δ=0.006667s`), `0` plików pośrednich audio |
| Podgląd GPU | `8/8` klatek (`960x540`, `dropped_busy=0`, `errors=0`) | `8/8` klatek (`960x540`, `dropped_busy=0`, `errors=0`, `fullscreen_opened/closed=True`) | `3/3` klatek (`polled/emitted/received/displayed=3`, `fullscreen_opened/closed=True`) |
| FPS (`pipeline / export / effective`) | `98.70 / 33.14 / 22.13 FPS` (`steady=97.87`) | `60.72 / 29.88 / 20.10 FPS` (`steady=60.22`) | `90.38 / 90.38 / 34.63 FPS` |
| Moc i energia GPU (`NVIDIA NVML`) | śr. `43.90 W`, maks. `54.51 W`, `0.0653 Wh` (`26` próbek) | śr. `38.68 W`, maks. `44.57 W`, `0.0642 Wh` (`29` próbek) | śr. `45.41 W`, maks. `62.63 W`, `0.0454 Wh` (`17` próbek) |
| Moc i energia CPU (`Core Temp`) | śr. `115.89 W`, maks. `139.27 W`, `0.1664 Wh` (`11` próbek) | śr. `112.89 W`, maks. `132.57 W`, `0.1770 Wh` (`12` próbek) | śr. `116.01 W`, maks. `122.25 W`, `0.0986 Wh` (`7` próbek) |

- **Inspekcja wizualna `frame60.png` wszystkich 3 eksportów:** poprawna orientacja, brak przekłamań kolorów HLG Main10 i SDR Full, identyczny wizualnie HUD między Generic 4K HLG a NVIDIA Native 4K HLG, czytelna mapa Esri z czerwoną trasą i znacznikiem pozycji, wyraźny prędkościomierz z czerwoną wskazówką i kropką środkową z obrysem, kompas, wskaźnik przechyłu (`-0.8°` / `-14.9°`), EXP/ISO/GP/BAT, pasek dystansu, bateria Garmin, Solar, wysokość, temperatura oraz wykresy kadencji, tętna i mocy.
- **Współistnienie bibliotek w procesie:** w teście 3 proces GUI załadował `runtime\generic\bin\sc_h_d3d11_generic.dll` przy starcie, a następnie wykonał pełny eksport NVIDIA Native przez `runtime\nvidia\bin\sc_h_nvenc_native.dll` (`13b67e50`) bez kolizji runtime.

---

## 4. Pomiary geometrii prędkościomierza (`marker_size=7`)

Zweryfikowano `resolve_gauge_marker_outline_px(min_dim)` (`src/indicators/gauge.py`) oraz pomiar rzeczywistej tekstury RGBA wyrenderowanej przez `compose_overlay()` dla `speed_text` z `def_layout.json` (`marker_size=7`, `show_marker=True`, `shadow_enabled=False`):

| Rozdzielczość | Oczekiwane (wypełnienie / obrys) | `resolve_gauge_marker_radius_px(7, h)` | `resolve_gauge_marker_outline_px(h)` | Pomiar RGBA: czerwone wypełnienie | Pomiar RGBA: obrys (L / T / R nieprzezroczyste) | Zgodność |
|---|---|---|---|---|---|---|
| `540p` (`960×540`) | `12 px` / `1 px` | `7 px` | `1 px` | `12×12 px` | `1 px` / `1 px` / `1 px` | **PASS** |
| `720p` (`1280×720`) | `16 px` / `1 px` | `9 px` | `1 px` | `16×16 px` | `1 px` / `1 px` / `1 px` | **PASS** |
| `1080p` (`1920×1080`) | `24 px` / `2 px` | `14 px` | `2 px` | `24×24 px` | `2 px` / `2 px` / `2 px` | **PASS** |
| `4K` (`3840×2160`) | `48 px` / `4 px` | `28 px` | `4 px` | `48×48 px` | `4 px` / `4 px` / `4 px` | **PASS** |

- **Ustalenie przyczyny niespójności w raporcie E2:** raport E2 błędnie podał stały obrys `1 px` dla wszystkich rozdzielczości. Sygnatura funkcji to `resolve_gauge_marker_outline_px(min_dim: int, reference_min_dim: float = 540.0) -> int` — błędne wywołanie z dwoma argumentami `resolve_gauge_marker_outline_px(7, h)` (jak w skrypcie pomocniczym E2) przekazuje `7` jako `min_dim` i `h` jako `reference_min_dim`, przez co funkcja zawsze zwraca `1`. Produkcyjny renderer wywołuje ją poprawnie z jednym argumentem `resolve_gauge_marker_outline_px(min_dim)` i generuje dokładne obrysy `1 / 1 / 2 / 4 px` (potwierdzone zarówno wartością funkcji, jak i pomiarem pikseli tekstury RGBA).

---

## 5. Testy automatyczne i test kolejki Generic (STOP i ponowienie)

1. **Kolejka Generic (`tools/queue_restart_harness.py`, `<GOPRO_HLG_4K>`, `240 kl.`, `40M`, podgląd GPU ON):**
   - **STOP (`--cancel-after 4.0`):** `status="cancelled"`, `error="Anulowano"`, `partials_locked=[]`, `window_closed=True`, `wall_s=7.2`.
   - **Ponowienie (`--requeue`):** `status="done"`, `error=""`, `fps=53.17`, `out_1.mp4` utworzony (`exists=True`), podgląd GPU `16/16` (`dropped_busy=0`, `errors=0`), `partials_locked=[]`, `window_closed=True`, `wall_s=13.6`, `rc=0`.
2. **Testy `pytest` (6 modułów wymaganych + 2 moduły NVIDIA Modern: `test_p10_59d2_nvidia_modern_rename_and_gauge.py`, `test_nvidia_dll_selector.py`):**
   - `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` (`13 passed, 1 failed` — brak `pefile`)
   - `tests/test_generic_d3d11_abi_compat.py` (`10 passed, 1 skipped` — prawidłowy brak usuniętego legacy backupu ABI v1)
   - `tests/test_generic_d3d11_selection.py` (**ALL PASSED**)
   - `tests/test_generic_preview_tap.py` (**ALL PASSED**)
   - `tests/test_runtime_release_provisioning.py` (**ALL PASSED**)
   - `tests/test_vendor_runtime_isolation.py` (`1 failed` — legacy `telem_intel_native.dll` na dysku w `runtime/intel/bin/`, pozostałe **PASSED**)
   - `tests/test_p10_59d2_nvidia_modern_rename_and_gauge.py` (**ALL PASSED**)
   - `tests/test_nvidia_dll_selector.py` (**ALL PASSED**)
   - **Wynik zbiorczy:** **`128 passed, 1 skipped, 2 failed in 31.01s`** (oba błędy dotyczą wyłącznie stanu lokalnego środowiska `MALCERZPC`, nie kodu ani DLL — szczegóły w §6).
3. **Kontrola procesów potomnych po zakończeniu:** `0` aktywnych procesów `ffmpeg`, `ffprobe`, `mpv` ani `SportCamHUD`.

---

## 6. Wykryte problemy i propozycje działań (bez modyfikacji kodu)

1. **Błąd dokumentacyjny w raporcie E2 (`0x1F` zamiast `0x0F`):** `sc_h_generic_get_color_caps()` w `sc_h_d3d11_generic.dll` (`8bb2a2a8`) zwraca **`0x0F`** (4 flagi bitowe `0..3`), co potwierdzają nagłówek `sc_h_d3d11_generic.h` oraz test `test_p10_59e2_generic_d3d11_rename_and_env.py`. Propozycja: poprawić oczekiwaną wartość w dokumentacji / listach kontrolnych na `0x0F`.
2. **Błąd dokumentacyjny w raporcie E2 dot. obrysu kropki (`1 px` vs `1/1/2/4 px`):** opisano w §4 (kod produkcyjny działa poprawnie; błąd leżał wyłącznie w skrypcie pomiarowym raportu E2).
3. **Brak pakietu dev `pefile` w Python 3.14 na `MALCERZPC`:** commit `3e09054` (P10.59E3) wymaga `pefile` w teście `test_sc_h_generic_dll_has_exact_17_sc_h_exports_and_abi_v2` (fail zamiast skip). Eksporty (17 `sc_h_generic_*`, 0 `tg_`/`telem_`) i importy PE (brak `MSVCP140.dll` i `api-ms-win-crt-environment-l1-1-0.dll`) zweryfikowano niezależnie parserem PE w czystym Pythonie. Propozycja porządkowa dla stanowiska: `py -3.14 -m pip install pefile` (lub `py -3.14 -m pip install -e .[dev]`).
4. **10 nieusuniętych plików legacy `telem_*` w `runtime/` na `MALCERZPC`:** powoduje pojedynczy błąd w `test_vendor_runtime_isolation.py::test_intel_runtime_isolated` (obecność `runtime/intel/bin/telem_intel_native.dll`). Żaden z tych 10 plików nie jest ładowany przez aplikację. Propozycja porządkowa dla stanowiska: uruchomić `py -3.14 tools/provision_runtime.py --archive-legacy` (mechanizm dodany w `P10.59E3`, bezpiecznie przenosi pliki bez ich usuwania).
5. **Uwaga operacyjna `ENOSPC` na dysku `C:`:** preflight miejsca na dysku (`preflight_export_storage`) szacuje rozmiar całego źródłowego klipu niezależnie od limitu `max_frames` (dla 24-minutowego klipu Insta360 wymaga `13.95 GB` na dysku wyjściowym). Działa to bezpiecznie jako ochrona przed zapełnieniem dysku; przy krótkich testach na `C:` z `<14 GB` wolnego miejsca należy kierować wyjście na dysk z większą ilością wolnego miejsca.
