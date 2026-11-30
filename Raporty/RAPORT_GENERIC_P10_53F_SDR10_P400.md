# SportCamHUD — P10.53F: walidacja Generic 10-bit SDR (P400)

- **Data:** 2026-11-30
- **Stanowisko:** **Quadro P400** (`DELLUCK`) — Intel Core i5-12400 (6C/12T), `31.7 GB` RAM, **NVIDIA Quadro P400** (Pascal GP107, `2048 MiB` VRAM, sterownik `582.78` / `32.0.15.8278`, NVENC API `13.0`) + **Intel(R) UHD Graphics 730** (sterownik `32.0.101.7092`)
- **Repozytorium:** `malcerz/SportCamHUD` (`C:\_DEV\SportCamHUD-generic`)
- **Gałąź kodu:** `main`
- **Commit docelowy (fast-forward):** `11c0022e2c552380010fb746be57d24e38d475c7` (z `68ef4dccdd7f9930c16eeb75b260bc493d2b07ae`)
- **Środowisko Python:** `Python 3.14.7` (64-bit AMD64)
- **Wynik końcowy:** **PASS** *(z odnotowanymi ograniczeniami dotyczącymi dostępności konkretnego pliku DJI na stanowisku oraz 2 nieaktualnych asercji w testach)*

---

## 1. Aktualizacja, zabezpieczenie ustawień i weryfikacja bibliotek

1. **Zabezpieczenie ustawień użytkownika i poprzednich bibliotek:**
   - Zabezpieczono `def_layout.json` (SHA-256: `75f40d266c3e09b79386cebd260100d3ad6a044cc7ebe2c4d8ee7bdb3af419ff3`) oraz pliki użytkownika `%APPDATA%\SportCamHUD\*.json` (`app_preferences.json`, `export_queue.json`) w katalogu zapasowym poza repozytorium. Po zakończeniu walidacji SHA-256 `def_layout.json` pozostał identyczny (`75f40d26...`).
   - Poprzednie wersje nieaktualnych bibliotek zabezpieczono lokalnie jako `.bak_p10_53f_20261130` (`telem_d3d11_generic.dll` `12bfc1be...`, `telem_gpmf_native.pyd` `befea03c...`).
2. **Aktualizacja repozytorium:**
   - Wykonano `git merge --ff-only origin/main` do `11c0022e2c552380010fb746be57d24e38d475c7`.
   - Nie tworzono dodatkowych checkoutów ani gałęzi, nie usuwano katalogów, nie modyfikowano kodu produktu ani nie budowano DLL/pakietu portable.
3. **Wymiana i weryfikacja bibliotek (`runtime_manifest.json`):**
   - `python tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` pobrał z GitHub Releases i zweryfikował SHA-256 brakujących/nieaktualnych modułów (`provision: OK`).
   - Rzeczywiście załadowane w procesie moduły, ABI i możliwości:
     - `tg_get_abi_version()` = **`2`**
     - `tg_verify_libav_abi()` = **`0`** (`TG_OK`)
     - `tg_get_color_caps()` = **`0xf`** (`SDR8_BT709 | HLG10_BT2020 | SDR10_BT709 | SIGNAL_FIELD`)
     - `libav_version` = **`n9.0.1`**
     - Wariant FFmpeg na P400: **`pascal`** (`runtime/generic/bin_pascal`, NVENC API **`13.0`**, powód: `NVIDIA Pascal GPU (Quadro P400)`).

| Komponent | Rzeczywiście załadowana ścieżka | Rozmiar [B] | SHA-256 | Stan |
|---|---|---:|---|---|
| Generic D3D11 DLL | `runtime/generic/bin/telem_d3d11_generic.dll` | `110 592` | `12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495` | **PASS** |
| Parser GPMF (py314) | `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `685 568` | `178ad2de77afa72a065bac0b41e9d1dee48080ce8b216b91e33f34a433101f98` | **PASS** |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/avcodec-63.dll` | `30 998 528` | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` | **PASS** (NVENC 13.0) |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/avformat-63.dll` | `2 643 456` | `32ac9f429c6a65937c8e5481e1e01ab3c0ba3a17b5a454e18b385a57bacffe18` | **PASS** (NVENC 13.0) |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/avutil-61.dll` | `1 985 024` | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` | **PASS** (NVENC 13.0) |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/swresample-7.dll` | `143 872` | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` | **PASS** (NVENC 13.0) |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/swscale-10.dll` | `1 756 160` | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` | **PASS** (NVENC 13.0) |

---

## 2. Eksporty 4K (120 klatek, kanoniczny harness `tools/generic_d3d11_real_export.py`)

Wszystkie eksporty uruchomiono na izolowanej kopii layoutu (`scratch/p10_53f/layout_p10_53f.json`), z włączonym podglądem GPU (`--preview on --capture-preview --grab-gui-at 30`), bez użycia AV1 na P400 i z zachowaniem LIVE MUX audio.

| Eksport | Materiał źródłowy | Profil HEVC / PixFmt | Tagi kolorów (`ffprobe`) | `color_signal` / `main10` | Klatki (`dec/enc/pkt/read`) | Audio LIVE MUX | Zero-copy / Fallback CPU | VBR i QP (`qp_analyzer` SLICE_ONLY) | Orientacja | Dekodowanie `ffmpeg -v error` |
|---|---|---|---|---|---|---:|---|---|---|---:|---|
| **1. 10-bit SDR BT.709** | `F:\GoPro\2026-10-05\DJI_20261005062901_0004_D.MP4` (DJI Osmo Action 6, 4K) | `hevc` **`Main 10`** (`sps_profile_idc=2`, `10-bit`) / `yuv420p10le` | `bt709` / `bt709` / `bt709` / `tv` | `sdr_bt709` (`1`) / `True` | `120 / 120 / 120 / 120` | `aac LC 48kHz 2ch` (`187` pkt, brak osobnego pliku audio) | `decode=1, encode=1, base_upload=0` / `D3D11VA`, `fallback=none` | `40.07 Mbps`; QP `21..27` (`avg=25.17`, `med=25.0`, 5 unikalnych QP) | `-180` (zgodna ze źródłem) | **`rc=0`** (0 błędów) |
| **2. 10-bit HLG BT.2020** | `D:\GoPro\2026-10-29\GX010409.MP4` + `2026-10-29_14-54-16.fit` (GoPro, 4K) | `hevc` **`Main 10`** (`sps_profile_idc=2`, `10-bit`) / `yuv420p10le` | `bt2020` / `arib-std-b67` / `bt2020nc` / `pc` | `hlg_bt2020` (`2`) / `True` | `120 / 120 / 120 / 120` | `aac LC 48kHz 2ch` (`187` pkt, brak osobnego pliku audio) | `decode=1, encode=1, base_upload=0` / `D3D11VA`, `fallback=none` | `43.41 Mbps`; QP `21..25` (`avg=24.52`, `med=25.0`, 5 unikalnych QP) | `-180` (zgodna ze źródłem) | **`rc=0`** (0 błędów) |
| **3. 8-bit SDR BT.709** | `D:\Potracenie.mp4` (4K HEVC Main) | `hevc` **`Main`** (`sps_profile_idc=1`, `8-bit`) / `yuv420p` | `bt709` / `bt709` / `bt709` / `tv` | `sdr_bt709` (`1`) / `False` | `120 / 120 / 120 / 120` | `aac LC 48kHz 2ch` (`187` pkt, brak osobnego pliku audio) | `decode=1, encode=1, base_upload=0` / `D3D11VA`, `fallback=none` | `44.09 Mbps`; QP `21..32` (`avg=31.0`, `med=31.0`, 8 unikalnych QP) | `0` (zgodna ze źródłem) | **`rc=0`** (0 błędów) |

### 2.1 Podgląd GPU (`generic_d3d11_post_composite_tap`) i GUI

Dla wszystkich 3 eksportów podgląd GPU pracował w trybie `960x540` bez błędów i z poprawnymi proporcjami:
- **10-bit SDR BT.709:** `delivered=8`, `errors=0`, `preview_first.bgra mean_rgb=(101.6, 110.0, 107.9)`, `gui_grab`: `displayed_pixmap=[1112, 626]`, `displayed_aspect=1.7764`, `fullscreen_opened=True`, `fullscreen_closed=True`.
- **10-bit HLG BT.2020:** `delivered=8`, `errors=0`, `preview_first.bgra mean_rgb=(109.2, 105.8, 99.2)`, `gui_grab`: `displayed_pixmap=[1112, 626]`, `displayed_aspect=1.7764`, `fullscreen_opened=True`, `fullscreen_closed=True`.
- **8-bit SDR BT.709:** `delivered=8`, `errors=0`, `preview_first.bgra mean_rgb=(114.3, 113.6, 113.2)`, `gui_grab`: `displayed_pixmap=[1112, 626]`, `displayed_aspect=1.7764`, `fullscreen_opened=True`, `fullscreen_closed=True`.

---

## 3. Weryfikacja 10-bit, macierzy HUD, tła poza HUD, Time Display i Lean DJI

Analiza surowych płaszczyzn YUV zdekodowanych z klatki nr 30 (źródło vs `export.mp4`):

| Eksport | Granularność 10-bit (`Y % 4 != 0`) | Obszar poza HUD `[1200..2600, 700..1400]` (`exp - src`) | Biały tekst Time Display `#FFFFFF` (obserwowane vs oczekiwane YUV) | Czerwona wskazówka kompasu `#FF0000` (obserwowane vs oczekiwane YUV) |
|---|---|---|---|---|
| **1. 10-bit SDR BT.709** | **`75.2%`** (prawdziwe 10-bit) | `Y`: `mean=-0.590, MAE=5.992 (0.586%)`<br>`Cb`: `mean=+0.311, MAE=2.529 (0.247%)`<br>`Cr`: `mean=-0.617, MAE=3.055 (0.299%)` | Obs: `(950.0, 508.0, 516.0)`<br>Ocz BT.709 lim: `(940.0, 512.0, 512.0)` | Core med: `(295.0, 419.0, 927.0)` / peak Cr: `(308, 400, 966)`<br>Ocz `#FF0000` BT.709 lim: `(250.2, 409.3, 960.0)` |
| **2. 10-bit HLG BT.2020** | **`75.1%`** (prawdziwe 10-bit) | `Y`: `mean=-0.055, MAE=5.217 (0.510%)`<br>`Cb`: `mean=-0.380, MAE=1.765 (0.173%)`<br>`Cr`: `mean=-0.158, MAE=1.296 (0.127%)` | Obs: `(1022.0, 509.0, 513.0)`<br>Ocz HLG full: `(1023.0, 511.5, 511.5)` | Core med: `(266.0, 380.0, 983.0)` / peak Cr: `(295, 377, 1017)`<br>Ocz `#FF0000` BT.2020 full: `(268.7, 368.7, 1023.0)` |
| **3. 8-bit SDR BT.709** | `N/A` (8-bit) | `Y`: `mean=-0.007, MAE=2.302 (0.903%)`<br>`Cb`: `mean=+0.067, MAE=0.249 (0.098%)`<br>`Cr`: `mean=+0.050, MAE=0.221 (0.087%)` | Obs: `(236.0, 129.0, 127.0)`<br>Ocz BT.709 lim: `(235.0, 128.0, 128.0)` | Core med: `(68.0, 103.0, 231.0)` / peak Cr: `(71, 116, 250)`<br>Ocz `#FF0000` BT.709 lim: `(62.6, 102.3, 240.0)` |

- **Brak zmian kolorystyki poza HUD:** średnia różnica `Y/Cb/Cr` bliska `0` (`< 0.6 / 1023` w 10-bit i `< 0.07 / 255` w 8-bit) i MAE `< 1%` potwierdzają brak konwersji zakresu lub macierzy dla obrazu wideo.
- **Poprawna macierz kompozycji HUD:** w SDR10 biały tekst trafia w ograniczony zakres BT.709 (`Y≈940-950`, nie `1023`), a w HLG w pełny zakres BT.2020 (`Y≈1022-1023`, wskazówka kompasu `Y≈266, Cb≈380, Cr≈983` zgodna z BT.2020 `kr=0.2627, kb=0.0593`, wyraźnie różna od BT.709 `Y=217.5`).
- **Ręczna korekta Time Display i Lean DJI:**
  - Zweryfikowano na dodatkowym eksporcie 30 kl. (`scratch/p10_53f/exp1b_td_lean_dji`) na tym samym pliku DJI (`DJI_20261005062901_0004_D.MP4`, `dji_imu.npz`: `quaternion=(45098, 5)`, `accel=(45098, 4)`):
    - Time Display: ręczne nadpisanie daty (`manual_date=2026/11/30`) i offsetu (`+00:05:30`) poprawnie zmieniło HUD z `DATA: 2026-10-05 / GODZINA: 06:29:02` na **`DATA: 2026-11-30 / GODZINA: 06:34:32`**.
    - Lean DJI: przy `axis="x"`, `field="lean_pitch_x"`, `zero_offset=3.5` wskaźnik przeliczył kwaterniony DJI (`23.34 ms` dla `45098` klatek) i poprawnie wyświetlił przechył **`-0.6°`** (zamiast `-0.0°` dla `axis="y"`).

---

## 4. Testy regresyjne

Uruchomiono wyłącznie wskazane grupy testów (bez pełnego `pytest` i bez benchmarków wydajności):

| Plik testowy | Wynik | Uwagi |
|---|---|---|
| `tests/test_p10_53e_generic_sdr10.py` | **29 passed, 1 skipped** | 1 skip: `test_previous_production_dll_has_no_color_caps` (lokalny backup starego DLL ma nazwę `.bak_p10_53f_20261130`) |
| `tests/test_generic_d3d11_abi_compat.py` | **12 passed** | ABI v1/v2, `TgPipelineConfig`/`TgSourceSegment` |
| `tests/test_generic_d3d11_selection.py` | **44 passed** | Wybór adaptera/enkodera i brak cichego fallbacku CPU |
| `tests/test_generic_pascal_portable.py` | **12 passed** | Wybór `bin_pascal` / NVENC 13.0 na Pascalu |
| `tests/test_pascal_cuda_not_offered.py` | **2 passed** | Wykluczenie CUDA `ffmpeg.exe` (NVENC 13.1) na P400 |
| `tests/test_single_pass_gpmf_and_dll_isolation.py` | **6 passed, 9 skipped** | Izolacja DLL producentów PASS; 9 skip dla testów wymagających zewnętrznych danych/sprzętu |
| `tests/test_time_display_manual_override.py` | **13 passed** | Ręczna korekta Time Display |
| `tests/test_dji_lean_and_axis_switch.py` | **6 passed** | Lean DJI i przełączanie osi |
| `tests/test_vendor_runtime_isolation.py` | **13 passed, 1 failed** | `test_portable_runtime_manifest` szuka `runtime/intel/bin/avcodec-63.dll` bezpośrednio zamiast respektować `provided_by: generic/bin/avcodec-63.dll` w `runtime_manifest.json` |
| `tests/test_runtime_release_provisioning.py` | **4 passed, 1 failed** | `test_generic_dll_pin_is_the_verified_build` ma jeszcze wpisany poprzedni pin `12bfc1be...` (`104960` B) sprzed commita `11c0022` (`12b048fe...`, `110592` B) |

---

## 5. Ograniczenia walidacji

1. **Brak pliku `DJI_20260928064217_0001_D.MP4` na stanowisku:** użyto innego rzeczywistego nagrania 4K 10-bit SDR BT.709 z DJI Osmo Action 6 obecnego lokalnie na `F:\GoPro\2026-10-05\DJI_20261005062901_0004_D.MP4` (brak dopasowanego pliku `.fit` z tej samej daty, dlatego w eksporcie 1 aktywne były wskaźniki natywne DJI/czasu/kompasu/przechyłu bez pól zależnych od FIT).
2. **2 nieaktualne asercje w testach jednostkowych:** `test_runtime_release_provisioning.py::test_generic_dll_pin_is_the_verified_build` (stary hash `12bfc1be...`) oraz `test_vendor_runtime_isolation.py::test_portable_runtime_manifest` (ignorowanie pola `provided_by` dla `intel/bin/*.dll`) nie były modyfikowane z uwagi na zakaz zmian kodu w trakcie walidacji.
3. **Stanowisko P400 (Pascal):** zgodnie z założeniami nie próbowano kodowania AV1 na P400.
