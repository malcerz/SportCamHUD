# SportCamHUD — P10.60G: Finalna publikacja 1.19.2

> **Data:** 2026-12-21  
> **Końcowy publiczny commit (`origin/main`):** `f91b5809aeec110ddcc108cd9590a00148af652e` (fast-forward z `6d023d250d3f17cc6d5afc00f8c219300533d4c6`)  
> **Tag wydania:** `portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e`  
> **`APP_VERSION`:** `1.19.2`  
> **Status `Latest`:** `SportCamHUD 1.19.2` (`https://github.com/malcerz/SportCamHUD/releases/latest` -> HTTP 200 -> `portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e`)  
> **Status końcowy:** `PASS` (publikacja GitHub EXE + portable `1.19.2`, bramki AutoUpdate i prywatności map zaliczone; Microsoft Store pozostaje osobnym etapem)

---

## 1. Stan wejściowy i weryfikacja artefaktów

- Zweryfikowano `git fetch origin`, `HEAD == f91b5809aeec110ddcc108cd9590a00148af652e` (6 commitów nad `6d023d250d3f17cc6d5afc00f8c219300533d4c6`), `src/version.py` (`APP_VERSION = '1.19.2'`) oraz brak ingerencji w prywatny `def_layout.json` i dane użytkownika.
- Wykorzystano zaakceptowane pakiety z `SportCamHUD-1.19.2-Final-RC` bez ponownego budowania DLL/PYD, FFmpeg, `libmpv`, Pythona, OpenCV ani launchera MSIX:
  - **`SportCamHUD-1.19.2-win64.exe`**: `472 849 593` B, SHA-256 `dd1c2e872e0bbf15e6b757beb7650bf78d3379ee9e9d4180c2cb359259125f9d`
  - **`SportCamHUD-1.19.2-win64.zip`**: `472 634 017` B, SHA-256 `a46fba15a92b3ced683f154b376fdf62edb7ef68addc7df7b5267d006729fb25`
  - **`SportCamHUD-1.19.2-f91b580-source.zip`**: `96 079 830` B, SHA-256 `86af7b43ab7dc5f7f9e8411ea9ce5505d4c0a31c5e0e6be162bd8dd7f8b081a5` (`5887` plików, zgodne z `git ls-files` w `f91b580`)
  - **`runtime/generic/bin/sc_h_d3d11_generic.dll`**: `120 320` B, SHA-256 `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
- Kontrole integralności gotowych artefaktów:
  - `tools/runtime_dist_check.py ... --load-intel`: `ok=true` (`clean_dist`, `manifest_files_checked=26`, `native_imports_checked=30`, `intel_load.loaded=true`, `problems=[]`).
  - `src.auto_update.verify_sfx_executable(..., verify_crc=True)`: `(True, '')`; `SportCamHUD-1.19.2-win64.exe --sfx-verify`: `rc=0`.
  - Porównanie bajtowe payloadu SFX EXE (`offset=215552`, `length=472634017`) z `SportCamHUD-1.19.2-win64.zip`: **EXACT MATCH** (`6597` plików ZIP, `6596` wpisów w `portable_manifest.json`, `testzip() == None`, weryfikacja licencji i zasobów `verify_zip_licenses` + `verify_release_assets` OK).
  - Niepublikowany pakiet `LocalDev` MSIX, kopie zapasowe, klucze i certyfikaty zostały wykluczone z wydania oraz z publicznego `SHA256SUMS.txt`.

---

## 2. Bramki wydawnicze

### 2.1. Pełny AutoUpdate (`1.19.1 -> 1.19.2`) w izolowanym środowisku (`PASS`)
- Pobranym publicznym pakietem `SportCamHUD-1.19.1-win64.exe` (`472 839 258` B, SHA-256 `a735209478dc78e64dc547ebdd928f202461e15643ff43d04aba1999ff315922`, commit `6d023d250d3f17cc6d5afc00f8c219300533d4c6`) zainstalowano `1.19.1` w izolowanym katalogu instalacji i profilu (`QT_QPA_PLATFORM=offscreen`).
- Przez lokalny serwer feedu HTTP na loopback oraz żywe GUI `1.19.1` (`MainWindow` + `start_startup_update_check()` + kliknięcie `update_banner.btn_update`) potwierdzono:
  - wykrycie `1.19.2` (`update_available`);
  - pobranie pełnego `SportCamHUD-1.19.2-win64.exe` (`HTTP 200`, `472 849 593` B) i weryfikację `SHA256SUMS.txt` + `portable_manifest.json`;
  - czyste zamknięcie procesu `1.19.1` (`rc=0`), oczekiwanie instalatora SFX na zakończenie PID, podmianę instalacji na `1.19.2` (`f91b5809aeec110ddcc108cd9590a00148af652e`) oraz ponowne uruchomienie `1.19.2` z potwierdzeniem znacznika startowego (`relaunch startup verified; installer exiting cleanly`) i usunięciem instalatora z `updates/` (`installer_cleaned=True`);
  - zachowanie 100% syntetycznych danych użytkownika (SHA-256 identyczne przed i po aktualizacji): prywatnego układu `def_layout.json` (w katalogu konfiguracji oraz katalogu instalacji), profili w `presets/` i listy `hud_profiles`, prywatnego fontu `fonts/PrivateTestFont.ttf`, grafiki `wzor/custom_rider_badge.png`, kolejki `export_queue.json`, preferencji `app_preferences.json` (w tym `map_online_tiles_enabled: false`) oraz bazy `map_cache/tilecache.sqlite` (schemat i zawartość kafelka zweryfikowane przez `TileCache.get`).

### 2.2. Zgoda na mapy i prywatność sieciowa (`PASS`)
- Test wykonano na rozpakowanym finalnym pakiecie `1.19.2` w izolowanym profilu, **bez** `SC_H_HARNESS_OFFLINE=1` i **bez** globalnego blokowania sieci, z lokalnym kontrolowanym serwerem HTTP kafelków (syntetyczna trasa GPX i syntetyczny MP4; zero prywatnych tras i kluczy API):
  - **Przed decyzją użytkownika** (`map_online_tiles_enabled` nieustawione -> `None`): `0` żądań HTTP we wszystkich ścieżkach (`ProjectMapPreparation`, `MapPreloadWorker`, `RouteTilePrefetcher`, `_render_moving_map_indicator` sync i async).
  - **Po odmowie w realnym oknie `QMessageBox`** („Korzystaj tylko z lokalnego cache”): `app_preferences.json` zapisuje `false`, przełącznik w Ustawieniach odznaczony, `0` żądań HTTP.
  - **Po restarcie procesu i eksporcie w `export_phase("generic")` z `ffmpeg.exe`**: `0` żądań HTTP (`network_attempts=0`), odmowa (`false`) zachowana trwale po zakończeniu eksportu i restarcie.
  - **Po udzieleniu zgody** (zarówno przez przełącznik w Ustawieniach, jak i przez akceptację dialogu pierwszorazowego „Zezwól na pobieranie map” w świeżym profilu): pobrano kafelki z lokalnego serwera (`26` żądań w scenariuszu Ustawień, `25` w scenariuszu świeżego dialogu) i wyrenderowano poprawny podgląd mapy z kolorem pobranego kafelka `(30, 180, 90)`.

---

## 3. Publikacja, Corresponding Source i weryfikacja publiczna

### 3.1. Repozytorium i bezpośrednie adresy pobrania
- **`origin/main`:** `f91b5809aeec110ddcc108cd9590a00148af652e` (fast-forward).
- **Tag:** `portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e`.
- **Strona wydania `Latest`:** `https://github.com/malcerz/SportCamHUD/releases/latest` -> `https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e`.
- **Bezpośredni URL EXE:**  
  `https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e/SportCamHUD-1.19.2-win64.exe`
- **Bezpośredni URL ZIP:**  
  `https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e/SportCamHUD-1.19.2-win64.zip`
- **Bezpośredni URL Corresponding Source aplikacji:**  
  `https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e/SportCamHUD-1.19.2-f91b580-source.zip`
- **Bezpośredni URL `SHA256SUMS.txt`:**  
  `https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e/SHA256SUMS.txt`

### 3.2. Kompletność Corresponding Source (`39/39` publicznych assetów)
- Zweryfikowano wszystkie `39` digestów SHA-256 w GitHub Releases API względem lokalnego `SHA256SUMS.txt`: `39/39 EXACT MATCH`.
- Pakiet wydania zawiera: EXE, ZIP, `.sha256`, `SportCamHUD-1.19.2-f91b580-source.zip`, `SportCamHUD-1.19.2-licenses.zip`, `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `Qt_PySide6.txt`, `portable_manifest.json`, `runtime_manifest.json`, `SOURCE_PROVENANCE_MANIFEST.json`, `sfx_build_info.json`, `CHANGELOG.md`, `README_REBUILD.md`, `corresponding_source_report.json`, manifesty FFmpeg (`bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json`, `ffmpeg-n9.0.1-gpl-source-manifest.json`), `6` migawek natywnych (`sc_h_amd_native-3cea2353.zip`, `sc_h_d3d11_generic-8ddd9251.zip`, `sc_h_intel_native-e659e165.zip`, `sc_h_nvenc_native-248e928f.zip`, `sc_h_nvenc_p400-1fae1d9f.zip`, `sc_h_trackup_rotate-3cea2353.zip`), `SportCamHUD-P10.59L3-ffmpeg-sources-repacked.zip`, `libmpv-gpl-win64-corresponding-source.zip`, archiwa `upstream` (Qt 6.11.1, PySide6 6.11.1, FFmpeg n7.1.3, OpenCV/opencv-python/opencv_3rdparty, telemetry-parser, zlib 1.3.1, `upstream-README.md`, `upstream-SHA256SUMS.txt`) oraz `SHA256SUMS.txt`.
- Wydania historyczne (`1.19.1`, `1.19.0`) i samodzielne wydania runtime (w tym `sc-h-d3d11-generic-p10-59l10b-8cd36776`) pozostały niezmienione.

### 3.3. Weryfikacja publicznego feedu AutoUpdate i pobrań HTTPS (po ustawieniu `Latest`)
- `https://github.com/malcerz/SportCamHUD/releases/latest` -> `HTTP 200` na tag `portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e`.
- `AutoUpdateManager(current_version='1.19.1').check_now(manual=True)` przeciw `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest`: `status=update_available`, `available_version=1.19.2`.
- Publiczne pobranie `download_and_verify()` EXE (`472 849 593` B) oraz bezpośrednie pobrania HTTPS ZIP (`472 634 017` B) i `SportCamHUD-1.19.2-f91b580-source.zip` (`96 079 830` B): wszystkie sumy SHA-256 zgodne co do bajtu.
- Pozostałe procesy testowe: `0`.

---

## 4. Zakres `NOT TESTED` i ograniczenia

- `NOT TESTED` w tym zadaniu (zgodnie z ograniczeniami): ponowny WACK, przebudowa launchera MSIX, wysyłka do Microsoft Store, pełny pakiet `pytest`, testy na sprzęcie NVIDIA/Intel i benchmarki wydajności.
- Publikacja w Microsoft Store oraz publikacja polityki prywatności z wypełnionymi danymi wydawcy pozostają osobnym etapem.
