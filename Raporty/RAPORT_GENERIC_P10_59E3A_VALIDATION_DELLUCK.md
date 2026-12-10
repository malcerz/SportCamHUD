# SportCamHUD — P10.59E3a: domknięcie walidacji środowiska testowego (Quadro P400 + Intel UHD 730)

- **Data:** 2026-12-10
- **Stanowisko:** stanowisko robocze (`Intel(R) UHD Graphics 730` + `NVIDIA Quadro P400`)
- **System / Python:** Windows 11, Python `3.14.7` (`py -3.14`), `pefile==2024.8.26`, `cryptography==51.0.1`
- **GPU i sterowniki:**
  - `NVIDIA Quadro P400` (`2048 MB`, driver `32.0.15.8278` / `582.78`, `cc 6.1`, NVENC API `13.0`)
  - `Intel(R) UHD Graphics 730` (driver `32.0.101.7092`)
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / aktualny commit:** `main` @ `3e09054c219132ca0a075d642a2c88d38f10a49d` (`P10.59E3: legacy runtime archive, portable test deps/media, SC_H audit fixes`, fast-forward z `e2a313c93c0b99817d9f6908593106ccdabe30d6`)
- **Status końcowy:** **PARTIAL** *(6 z 7 modułów testowych `pytest` w pełni **PASS**, łącznie `83 passed, 1 failed, 0 skipped`; provisioning, archiwizacja 10 plików legacy i wszystkie 7 pinów `sc_h_*` **PASS**; jedyne niepowodzenie to przedistniejący próg wydajnościowy `fps > 25.0` w `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export`, gdzie czas całkowity `ctrl._render_pipeline` dla 120 klatek wyniósł `5.15–5.16 s` = `23.28–23.32 FPS` przy wydajności samego potoku natywnego Pascal `32.4–39.9 FPS` i poprawnych statystykach QP).*

---

## 1. Zabezpieczenie danych, aktualizacja i zależności

1. **Kopia zapasowa przed aktualizacją:**
   - Utworzono w `<BACKUP_DIR>` kopię `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`), `%LOCALAPPDATA%\SportCamHUD\{session,logs,remote_telemetry}`, `def_layout.json`, `presets\`, a także zrzut `git status -sb`, `git diff --name-status` i `HEAD`.
   - Po zakończeniu wszystkich prac zweryfikowano sumy SHA-256 danych użytkownika względem stanu początkowego (`0` modyfikacji):
     - `app_preferences.json`: `55197567CF52AB1D85EFC0FFB7771A2AF642D9B7BF5008079100EF9B221F2F72`
     - `export_queue.json`: `62B403102F483B45C5C09928C1BF8DB4F20F7F0D6356A06255809C5D9CB44DA8`
     - `def_layout.json`: `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3`
2. **Aktualizacja `main`:**
   - `git fetch origin` + `git merge --ff-only origin/main`: `e2a313c` → `3e09054c219132ca0a075d642a2c88d38f10a49d`.
   - Nie użyto `git reset --hard` ani `git clean`. Nie zmieniano kodu źródłowego, testów, manifestów, FFmpeg, MPV, `telemetry_parser`, LGPL ani bibliotek DLL/PYD.
3. **Instalacja zależności testowych (`py -3.14`):**
   - `py -3.14 -m pip install "pefile>=2023.2.7" "cryptography>=42"` → zainstalowano `pefile-2024.8.26`, `cryptography-51.0.1` (`cffi-2.1.1`, `pycparser-3.12`).

---

## 2. Runtime, kontrolowana archiwizacja legacy i zgodność 7 pinów

1. **Procesy przed i po testach:**
   - `Get-Process` dla `SportCam*`, `python*`, `ffmpeg*`, `ffprobe*`, `mpv*`: **`0`** aktywnych procesów przed rozpoczęciem i **`0`** po zakończeniu testów.
2. **Synchronizacja i kontrola przed archiwizacją:**
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`), wykryto `10` archiwalnych plików `ARCHIVABLE` (oraz opcjonalne `MISSING` `runtime/intel/bin/avdevice-63.dll` i `avfilter-12.dll`).
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` → `provision: OK` (`rc=0`).
3. **Kontrolowana archiwizacja legacy:**
   - `py -3.14 tools/provision_runtime.py --no-download --vendors common,amd,intel,nvidia,generic,generic_pascal,app --archive-legacy` → `provision: OK` (`rc=0`), przeniesiono `10` plików do `<ARCHIVE_ROOT>`.
   - Zweryfikowano `<ARCHIVE_ROOT>\archive_manifest.json` (`schema: sportcamhud_legacy_runtime_archive_v1`, `repository_commit: 3e09054c219132ca0a075d642a2c88d38f10a49d`) oraz rzeczywiste sumy SHA-256 przeniesionych plików na dysku.

### Lista zarchiwizowanych bibliotek (`10` pozycji w `archive_manifest.json`)

| Plik źródłowy | Rozmiar (B) | SHA-256 (skrót / pełny) | Zamiennik (`sc_h_*`) | Status |
|---|---:|---|---|---|
| `runtime/amd/bin/telem_amd_native.dll` | `299 008` | `87ecec85` (`87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd`) | `sc_h_amd_native.dll` (`976dbb90`) | `archived` |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `685 568` | `178ad2de` (`178ad2de77afa72a065bac0b41e9d1dee48080ce8b216b91e33f34a433101f98`) | `sc_h_gpmf_native.pyd` (`b22f539d`) | `archived` |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd.bak_before_numpy_imu_20261110` | `392 704` | `a47757fc` (`a47757fcdf26d680a5455f024ea64976d0c923f81184bb83d06391d0afcbdaa0`) | `sc_h_gpmf_native.pyd` (`b22f539d`) | `archived` |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd.bak_p10_53f_20261130` | `670 720` | `befea03c` (`befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1`) | `sc_h_gpmf_native.pyd` (`b22f539d`) | `archived` |
| `runtime/generic/bin/telem_d3d11_generic.dll` | `110 592` | `12b048fe` (`12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495`) | `sc_h_d3d11_generic.dll` (`8bb2a2a8`) | `archived` |
| `runtime/generic/bin/telem_d3d11_generic.dll.bak_p10_53f_20261130` | `104 960` | `12bfc1be` (`12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`) | `sc_h_d3d11_generic.dll` (`8bb2a2a8`) | `archived` |
| `runtime/generic/bin/telem_d3d11_generic_nobind.dll` | `683 299` | `633e55eb` (`633e55eba4a0d2162118c64f5d27409af36fda5ec72a633c503cee8b23f2f47f`) | `sc_h_d3d11_generic.dll` (`8bb2a2a8`) | `archived` |
| `runtime/generic/bin/telem_trackup_rotate.dll` | `15 872` | `8b2e9790` (`8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e`) | `sc_h_trackup_rotate.dll` (`9a521957`) | `archived` |
| `runtime/intel/bin/telem_intel_native.dll` | `281 600` | `7cc71ac2` (`7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9`) | `sc_h_intel_native.dll` (`7110b6c8`) | `archived` |
| `runtime/intel/bin/telem_intel_native.dll.bak_before_output_size_20261109` | `252 416` | `b158f173` (`b158f173a09a50ad5e3dcf3240ce2e4fe8bb5daaa529300232b8bf074aa6ce49`) | `sc_h_intel_native.dll` (`7110b6c8`) | `archived` |

### Pliki pozostawione jako `KEPT`

- W `archive_manifest.json`: `"kept": []` (`0` plików oznaczonych jako `KEPT`).
- Ponowny `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` po archiwizacji zwrócił `provision: OK` (`rc=0`) oraz `0` wpisów `[legacy]`.
- Uwaga informacyjna: w `runtime/generic/bin/` na dysku pozostają 4 nieśledzone starsze pliki o wzorcach nieobjętych listą `LEGACY_RUNTIME` (`telem_d3d11_generic.dll.before_p8_20261113`, `telem_d3d11_generic.dll.before_segments_20261112`, `telem_trackup_rotate.exp`, `telem_trackup_rotate.lib`) — nie były ręcznie usuwane; testy izolacji runtime (`test_vendor_runtime_isolation.py`) przechodzą bez uwag.

### Zgodność wszystkich siedmiu pinów DLL/PYD

| Komponent | Ścieżka | Rozmiar (B) | Wymagany skrót | Zmierzony pełny SHA-256 | Zgodność |
|---|---|---:|---|---|---|
| AMD | `runtime/amd/bin/sc_h_amd_native.dll` | `323 584` | `976dbb90` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | **MATCH** |
| GPMF | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `685 568` | `b22f539d` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | **MATCH** |
| TrackUp | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `15 872` | `9a521957` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | **MATCH** |
| NVIDIA Modern | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `4 033 478` | `13b67e50` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | **MATCH** |
| NVIDIA Pascal | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `1 780 736` | `f0ff449e` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | **MATCH** |
| Intel Native | `runtime/intel/bin/sc_h_intel_native.dll` | `283 136` | `7110b6c8` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | **MATCH** |
| Generic D3D11 | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `116 736` | `8bb2a2a8` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | **MATCH** |

---

## 3. Wyniki testów wspólnych i zależnych od stanowiska (Quadro P400 + Intel UHD 730)

Do testów wymagających mediów HLG ustawiono zweryfikowaną parę z jednej jazdy (zgodność znaczników czasu: `creation_time=2026-08-05T04:28:04Z`, `Morning_Ride.fit` `1704` rekordów `2026-08-05 04:28:05..04:56:28`):
- `SC_H_TEST_MEDIA_HLG = <MEDIA_ROOT>\GX020079.MP4`
- `SC_H_TEST_MEDIA_HLG_FIT = <MEDIA_ROOT>\Morning_Ride.fit`

Wszystkie moduły uruchamiano pojedynczo (`QT_QPA_PLATFORM=offscreen`), bez pełnego `pytest` i bez benchmarków.

| Zakres | Moduł testowy | Wynik | Czas | Uwagi |
|---|---|---|---:|---|
| Wspólny | `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` | **14 passed** | `16.50 s` | Wszystkie asercje PE (17 eksportów), ABI v2 (`0x0F`, `200 B`), Win32 `SC_H_* > TELEM_*`, geometria prędkościomierza oraz QP status |
| Wspólny | `tests/test_p10_59e3_legacy_runtime_archive.py` | **18 passed** | `3.92 s` | Archiwizacja legacy, `dist_check`, `media_paths` |
| Wspólny | `tests/test_vendor_runtime_isolation.py` | **15 passed** | `3.48 s` | `test_intel_runtime_isolated` teraz **PASS** po archiwizacji legacy |
| Wspólny | `tests/test_socket_ssl_safety.py` | **12 passed** | `11.29 s` | Wszystkie 6 testów TLS + 6 testów bezpieczeństwa socketów **PASS** po instalacji `cryptography` |
| Stanowisko (P400 + UHD 730) | `tests/test_p10_54e_pascal_native_and_generic_gpu.py` | **8 passed** | `4.57 s` | Detekcja kodeków Pascal, selektor adapterów Generic, log eksportu |
| Stanowisko (P400 + UHD 730) | `tests/test_single_pass_gpmf_and_dll_isolation.py` | **16 passed** | `21.48 s` | W tym `test_canonical_export_60_frames_intel_qsv` (UHD 730 `hevc_qsv` Main10 HLG), `test_canonical_export_60_frames_generic_d3d11` (Quadro P400 `hevc_nvenc` Main10 HLG zero-copy `60/60`, `12 270 191 B`), `6/6` scenariuszy izolacji DLL, `7/7` spójności kompasu i test single-pass GPMF |
| Stanowisko (P400 + UHD 730) | `tests/test_nvidia_qp_stats.py` | **1 passed, 1 failed** | `19.22 s` *(powtórka `13.10 s`)* | `test_qp_struct_abi_and_zero_state` **PASS**; `test_qp_stats_real_4k_export` **FAIL** (analiza poniżej) |

### Analiza niepowodzenia `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export`

- **Komunikat błędu:** `AssertionError: Performance regression! FPS: 23.32 <= 25.0` w `tests/test_nvidia_qp_stats.py:179` (`23.28 FPS` przy powtórnym uruchomieniu).
- **Ustalona przyczyna:**
  1. Test mierzy czas **całego** wywołania `ctrl._render_pipeline(options)` dla zaledwie `120` klatek 4K (`GX010239.MP4`, `hud_preview=True`, `enable_compression_analysis=True`), dzieląc `120 / elapsed_s` i wymagając `> 25.0 FPS`.
  2. Sam natywny potok Pascal NVENC (`sc_h_nvenc_p400.dll`) osiągnął **`39.9 FPS`** (`wall=3.01 s`, `decode=0.86 ms`, `hud_d2d=4.33 ms`, `bitstream=19.18 ms`, VRAM `488.4 MB`) w pierwszym przebiegu oraz **`32.4 FPS`** (`wall=3.70 s`) w drugim — powyżej progu `25.0 FPS`.
  3. Stały narzut uruchomienia i finalizacji pojedynczego eksportu w `ctrl._render_pipeline` (`~1.46–2.14 s`: `HUD PREP` `0.34–0.58 s`, inicjalizacja DLL i muxera, zapis `displaymatrix rotate=180` i promocja pliku wynikowego, zamknięcie podglądu) przy krótkiej próbce `120` klatek obniża wynik wall-clock na Quadro P400 do `5.15–5.16 s` (`23.28–23.32 FPS`).
  4. Funkcjonalne wyniki eksportu i statystyk QP są poprawne: plik `scratch/test_qp_stats_out.mp4` (`21 970 377 B` wideo, `displaymatrix rotate=180`) został utworzony, `scratch/test_qp_stats.csv` zawiera `121` wierszy (`nagłówek + 120 klatek`), a `scratch/test_qp_stats_out.log` zawiera wpis `[NVIDIA COMPRESSION] frames=120 mean_qp=18.56 median_qp=19.0 p90_qp=19.0 p95_qp=19.0 min_qp=15 max_qp=19 I_qp=18.00 (1) P_qp=18.56 (119) B_qp=0.00 (0) avg_bitrate=43.90 Mbps total_bytes=21970377`.
  5. Test ma ponadto zakodowaną ścieżkę `<MEDIA_ROOT>\2026-08-31\2026-08-31_15-03-33.fit`, która nie istnieje na dysku (`fit=no`, aktywnych `6/32` wskaźników). Zgodnie z ograniczeniami zadania nie modyfikowano progu ani pliku testowego.
