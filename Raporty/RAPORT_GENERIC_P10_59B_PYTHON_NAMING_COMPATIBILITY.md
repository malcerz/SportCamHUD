# RAPORT P10.59B — eliminacja nazw `TeleM` w warstwie Pythona i warstwa kompatybilności

Data: 2026-12-07 · Repozytorium: `<REPO>`, gałąź `main` · Python: `3.14.7`
Commit bazowy: `644463fa6d40ca1d1307f7276bb3d30a275d6026`
Commit końcowy (`main`): `abfeb15802786641a5f5691ec5e1b7bd333829ea`

**STATUS: PASS.** Warstwa Pythona, narzędzia, dokumentacja niepowiązana z ABI oraz testy zostały zmigrowane do konwencji `sc_h_` / `SC_H_` / `SportCamHUD` przy zachowaniu pełnej kompatybilności wstecznej dla aktualnych bibliotek DLL/PYD, istniejącego cache map (`~/.telem_map_tiles`), cache telemetrii, kolejek, layoutów, danych uwierzytelniających oraz izolacji Microsoft Store MSIX.

---

## 1. Przygotowanie i granice zadania

- Przed zmianami zabezpieczono dane użytkownika (`%APPDATA%\SportCamHUD`), `def_layout.json`, `presets/` oraz migawkę `git status --short` do katalogu kopii zapasowej `<BACKUP_DIR>`.
- Wykonano `git fetch origin` oraz `git merge --ff-only origin/main` (punkt startowy `644463f`).
- Zweryfikowano spójność runtime poleceniem `python tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,app` -> `provision: OK`.
- Nie użyto `git reset --hard` ani `git clean`; nie naruszono wcześniejszych zmian roboczych (w tym prac P10.58B dotyczących LGPL).
- **Potwierdzenie braku zmian binarnych / ABI / manifestu**:
  `git diff --diff-filter=AMCR --name-only -- *.dll *.pyd runtime/ native/ src/native/ third_party/` zwróciło wynik pusty (`''`).
  Nie zmieniono: nazw DLL/PYD (`telem_amd_native.dll`, `telem_intel_native.dll`, `telem_nvenc_native.dll`, `telem_nvenc_p400.dll`, `telem_d3d11_generic.dll`, `telem_gpmf_native.pyd`), eksportowanych symboli C/C++, struktur `ctypes` powiązanych z natywnym ABI, źródeł C/C++, `runtime/runtime_manifest.json`, produkcyjnych pinów SHA-256, FFmpeg, MPV, wersji aplikacji (`1.18.0`), tożsamości SFX/MSIX/AutoUpdate/mutexów/`AppUserModelID` ani historycznych raportów.

---

## 2. Podsumowanie zmian w kodzie i statystyki

- **Liczba zmienionych/utworzonych plików w commicie P10.59B (`abfeb15`)**: **107** (`105` zmodyfikowanych + `2` nowe: `src/sc_h_env.py`, `tests/test_p10_59b_naming_compatibility.py`), `+1451 / -481` linii.

### 2.1 Warstwa zmiennych środowiskowych (`src/sc_h_env.py`)

- Wprowadzono centralny moduł `src/sc_h_env.py` z helperami `sc_h_env()`, `sc_h_env_has()`, `sc_h_env_names()`, `sc_h_env_set()`, `sc_h_env_pop()`, `sc_h_sync_legacy_env()`, `sc_h_sync_dll_env()`.
- Priorytet odczytu: `SC_H_*` > `TELEM_*` > wartość domyślna, z zachowaniem semantyki jawnie ustawionych wartości `""`, `"0"`, `"false"` oraz braku zmiennej (`None`).
- Zapewniono propagację konfiguracji do aktualnych natywnych DLL (które importują UCRT `api-ms-win-crt-environment-l1-1-0.dll` i odczytują `TELEM_*` przez `getenv()`): `SetEnvironmentVariableW` + aktualizacja tablic środowiskowych załadowanych CRT (`ucrtbase.dll`, `msvcrt.dll`, `msvcr*.dll`) przed `ctypes.CDLL(...)` i wywołaniami pipeline'u oraz synchronizacja słowników `env` procesów potomnych.
- Zaktualizowano wywołania w warstwie Pythona (`src/`), narzędziach (`tools/user_data_isolation.py`, `tools/generic_d3d11_real_export.py`), dokumentacji (`docs/GENERIC_D3D11_BUILD.md`, `docs/UNIFIED_GENERIC_P10_30_RELEASE.md`) i testach (`tests/`).
- Poprawiono wykryte w trakcie prac problemy: brakujący `import threading` w `src/map_renderer.py` oraz ujednolicenie etykiety `"SportCamHUD GUI Render button"` pomiędzy `render_mixin.py` i `nvidia_native_exporter.py` (z zachowaniem zgodności dla `"TeleM GUI Render button"`).

### 2.2 Nazwy wątków

- Zmieniono prefiks wątków `TeleM-*` na `SC_H-*` w całym kodzie Pythona (`src/`).
- Zdefiniowano wspólną stałą `SC_H_PREVIEW_TILES_THREAD = "SC_H-PreviewTiles"` w `src/gui/map_viewport_prefetch.py` i przełączono atomowo wszystkie utworzenia i porównania w `map_viewport_prefetch.py`, `src/map_renderer.py`, `src/moving_map.py`, `src/integrations/esri.py` oraz `tests/test_shutdown_lifecycle.py`.
- Zaktualizowano nazwy wątków w watchdogach, diagnostyce i kolejce (`SC_H-AMD-Watchdog`, `SC_H-AMD-Progress`, `SC_H-AMD-HEVC-Preview-*`, `SC_H-CpuProducer`, `SC_H-CacheOpen`, `SC_H-StorageMonitor-*`, `SC_H-ExportQueue`, `SC_H-QPAnalysis-*`, `SC_H-YTUpload-*`, `SC_H-MapPrefetch-Gen*`, `SC_H-RenderWorker`, `SC_H-AutoTelemetry`, `SC_H-ExportPreview-*`).

### 2.3 Cache map

- Wprowadzono wspólny resolver lokalizacji w `src/msix_runtime.py` (`get_default_map_tile_cache_dir()`) oraz `src/export_paths.py` (`load_map_tile_cache_dir()`).
- Nowe czyste instalacje preferują `~/.sc_h_map_tiles`; jeśli istnieje aktywny cache `~/.telem_map_tiles` (`tilecache.sqlite` lub pliki kafelków), aplikacja nadal z niego korzysta bez przenoszenia, kopiowania, usuwania bazy SQLite ani ponownego pobierania kafelków.
- Zachowano pierwszeństwo `SC_H_TILE_CACHE_DIR` / `TELEM_TILE_CACHE_DIR`, indywidualnych preferencji użytkownika (`map_tile_cache_dir`) oraz pełną izolację Store MSIX (`LocalCache` zamiast `~/.sc_h_map_tiles` i `~/.telem_map_tiles`).
- Usunięto rozproszone hardkodowane odwołania `.telem_map_tiles` w `src/map_renderer.py`, `src/moving_map.py` oraz `src/ffmpeg/nvidia_native_exporter.py` (`preload_sqlite_tiles_to_native`).

### 2.4 Cache telemetrii czasu (`sc_h_time`)

- Zapis centralny (`src/telemetry_cache_manager.py`, `src/multifile.py`) tworzy `sc_h_time.json` oraz `sc_h_time.meta.json` z zachowaniem istniejącego kontraktu `_telem_time_cache` (`version=3`) i fingerprintów źródła.
- Odczyt zachowuje pełną obsługę par `sc_h_time.json`/`sc_h_time.meta.json`, legacy `telem_time.json`/`telem_time.meta.json` oraz historycznych plików `*.telem_time.json` ściśle w obrębie jednej generacji cache (brak mieszania danych i metadanych między generacjami, brak usuwania ani unieważniania istniejącego cache).

### 2.5 Kolejka, pakiet Python i pozostałe nazwy

- Eksport kolejki (`src/gui/qt/tabs/render_tab.py`, `src/gui/export_queue.py`) używa domyślnie nazwy `export_queue.sc_h_queue.json` i filtra `"SportCamHUD Queue (*.sc_h_queue.json *.telemqueue.json)"`, zachowując import `*.sc_h_queue.json`, `*.telemqueue.json` i `*.json` bez zmian w schemacie JSON, `job_id` czy schedulerze.
- `pyproject.toml`: ustawiono `name = "sportcamhud"` oraz punkt wejścia `sportcamhud = "src.gui.qt.application:main"` z zachowaniem zgodności `bikeridehud` i `telem`.
- `TeleMGP.py` pozostawiono jako minimalny shim zgodności emitujący `DeprecationWarning` i delegujący do `SportCamHUD` / `src.gui.qt.application`.
- Zachowano historyczne migracje `BikeRideHUD` w Credential Manager (`src/integrations/credential_store.py`) i katalogów użytkownika (`src/export_paths.py`, `src/msix_runtime.py`).

---

## 3. Pozostałe odwołania `TeleM` i odwołania zachowane celowo

Skan po commitowaniu obejmuje wszystkie śledzone pliki tekstowe repozytorium (`git ls-files`, wykluczając `src/native/`, `native/`, `third_party/`, `runtime/` oraz słowa `telemetry`/`telemetria`).

- **Łączna liczba pozostałych trafień w śledzonych plikach repozytorium**: **9 944**, z czego:
  - `Raporty/` (historyczne raporty — nienaruszone zgodnie z zakresem): **7 389**
  - `tests/` (testy starszych zmiennych `TELEM_*`, ABI i regresji): **1 009**
  - `src/` (poza `src/native/`): **960** (plus **38** w pozostałych plikach/skrypcie pakietowym — razem `src/`: `998` przed ostatecznym filtrem rozszerzeń)
  - `tools/` (narzędzia benchmarkowe/budujące/diagnostyczne): **413**
  - `root` (`SportCamHUD.py`, `TeleMGP.py`, `pyproject.toml`, `README*.md`): **64**
  - `docs/` (historyczne opisy wydań i dokumentacja switchy): **30**
  - `scripts/`: **21**, `packaging/`: **17**, `.vscode/`: **3**

### Podział trafień w `src/` (960, poza `src/native/`, `telemetry`/`telemetria`)

| Kategoria zachowana celowo | Liczba w `src/` | Przykłady / powód zachowania |
|---|---:|---|
| C/C++ ABI, nazwy DLL/PYD, struktury `ctypes`, nazwane potoki | 602 | `telem_amd_native.dll`, `telem_intel_native.dll`, `telem_nvenc_native.dll`, `telem_nvenc_p400.dll`, `telem_d3d11_generic.dll`, `telem_gpmf_native.pyd`, `TelemFrameState`, `TelemIndicatorDesc`, `TelemAMDQPFeedbackDiag`, `\\.\pipe\telem_amf_*`, funkcje `telem_amd_*`/`telem_nvenc_*` |
| Warstwa kompatybilności zmiennych `TELEM_*` | 177 | Fallback `TELEM_` w `src/sc_h_env.py`, synchronizacja `SC_H_*` -> `TELEM_*` do obecnych DLL, save/restore `TELEM_HUD_TRACKUP_FAST` w `src/ffmpeg/streaming.py` |
| Zmienne lokalne `telem`, komentarze historyczne, logi diagnostyczne | 176 | Nazwy zmiennych Python (`telem = ...`), komentarze historyczne (`time_display.py`), nienaruszalne tagi logów |
| Kompatybilność cache i kolejek | 4 | Odczyt `telem_time.json`/`*.telem_time.json`, import `*.telemqueue.json`, migracje |
| Kompatybilność CLI / shim | 1 | Komentarz trybów testowych `TeleMGP.py` w `application.py` (+ `TeleMGP.py`, `telem` w `pyproject.toml`) |

---

## 4. Wyniki testów i weryfikacji runtime

### 4.1 Testy jednostkowe i kompatybilności (`pytest`)

Uruchomione po ostatniej edycji kodu (Python `3.14.7`):

1. **Pakiet 16 modułów regresyjnych i kompatybilności**:
   `python -m pytest -q tests/test_p10_59b_naming_compatibility.py tests/test_central_telemetry_cache.py tests/test_config_cache_only.py tests/test_pytest_config_isolation.py tests/test_p10_58a_msix_store_compatibility.py tests/test_shutdown_lifecycle.py tests/test_export_queue_lifecycle.py tests/test_user_data_isolation.py tests/test_preview_map_cache_miss.py tests/test_vendor_runtime_isolation.py tests/test_nvidia_telemetry_abi.py tests/test_generic_d3d11_abi_compat.py tests/test_generic_d3d11_selection.py tests/test_app_bootstrap_contract.py tests/test_insta360_telemetry.py tests/test_p10_53h_camera_identity.py`
   -> **194 passed, 1 skipped** (`test_p10_53h_camera_identity::test_mission1_real_file`, wymaga zewnętrznego `TELEM_TEST_MISSION1_MP4`).
2. **Testy watchdoga AMD (`tests/test_amd_pipeline_watchdog.py`)**:
   - Testy Pythonowe (`-k "not (overlapped_bounded or gpu_queries_have_a_deadline)"`): **3 passed, 2 deselected** (w tym `SC_H-AMD-Watchdog`).
   - Uwaga: pozostałe 2 asercje w `test_amd_pipeline_watchdog.py` (`FILE_FLAG_OVERLAPPED`, `std::chrono::seconds(15)`) badają niezmieniane w tym zadaniu źródła C++ w `native/d3d11_amf_pipeline/src/` i nie przechodziły już przed P10.59B.

Nowa suita `tests/test_p10_59b_naming_compatibility.py` (8/8 PASS) potwierdziła w szczególności:
- priorytet `SC_H_*` > `TELEM_*` > wartość domyślna z zachowaniem `""`, `"0"`, `"false"` i `None`;
- propagację do `ucrtbase.dll` `getenv()` oraz procesów potomnych;
- wybór `~/.sc_h_map_tiles` dla nowej instalacji, zachowanie aktywnego `~/.telem_map_tiles` bez kopiowania/usuwania/przenoszenia, współistnienie obu katalogów, priorytet ścieżki użytkownika, izolację MSIX Store i usunięcie hardkodowanych ścieżek w `nvidia_native_exporter.py`;
- zapis `sc_h_time.json`/`sc_h_time.meta.json`, odczyt `telem_time.json`/`telem_time.meta.json` i `*.telem_time.json` oraz brak mieszania generacji cache;
- eksport `*.sc_h_queue.json`, filtr `"SportCamHUD Queue"`, import `*.sc_h_queue.json`/`*.telemqueue.json`/`*.json`;
- spójność wątku `SC_H-PreviewTiles` i brak nazw wątków `TeleM-*` w `src/` (poza `src/native/`);
- konfigurację `pyproject.toml`, `DeprecationWarning` w `TeleMGP.py` oraz zachowanie migracji `BikeRideHUD`.

### 4.2 Uruchomienie GUI, cache map oraz odczyt GoPro i Insta360 Ace Pro

W izolowanych profilach użytkownika (bez nadpisywania `%APPDATA%` / `def_layout.json`, z dostępem do produkcyjnego cache map):

- **Potwierdzenie wykorzystania istniejącego cache map**:
  - `load_map_tile_cache_dir()` rozwiązało istniejący katalog `~/.telem_map_tiles` (`tilecache.sqlite` ~1.13 GB, `legacy_exists=True`, `new_exists=False`).
  - `[ESRI CACHE] persistent tiles revalidated=9 fresh=149 required=158` oraz `[PROJECT MAP PREPARE] READY ... required=142 downloaded=0` (Insta360) potwierdziły użycie istniejącej bazy SQLite bez wymuszania ponownego pobierania kafelków i bez tworzenia `~/.sc_h_map_tiles`.
- **GoPro (`<GOPRO_MP4>` + `<GOPRO_FIT>`)**:
  - GUI wystartowało poprawnie (`SportCamHUD v1.18.0 — e8d1fe5`), readiness `ready` w `13.9 s`, załadowano GPMF (`speed_n=13069`, `track_n=13069`, `gps_n=13069`, IMU `278579` próbek) + FIT (`1362` pkt), zapisano `sc_h_time.json` + `sc_h_time.meta.json` w izolowanym cache.
- **Insta360 Ace Pro (`<INSTA360_MP4>` + `<INSTA360_FIT>`)**:
  - Rozpoznano `camera_model="Ace Pro"` (`insta360_trailer_v3`), readiness `ready` w `9.56 s`, załadowano `iso_n=44201`, `exposure_n=44236`, `gyro=295244`, `accel=295244`, `quaternion=73811`, FIT `1573` pkt GPS + 19 pól FIT, zapisano `sc_h_time.json` + `sc_h_time.meta.json`. Zamykanie GUI (`finalize_harness_session` / `closeEvent`) bez błędów.

### 4.3 Kanoniczne krótkie eksporty po 60 klatek (`tools/generic_d3d11_real_export.py`)

Oba eksporty wykonano sekwencyjnie w izolowanej konfiguracji (z limitem `SC_H_MAX_FRAMES=60`, `--frames 60`, docelowym wyjściem na zewnętrznym dysku roboczym z uwagi na limit wolnego miejsca na dysku systemowym w preflightcie), z weryfikacją `ffprobe` i brakiem procesów potomnych po zakończeniu:

1. **AMD Native (`--encoder amd`, GoPro `<GOPRO_MP4>` + FIT, HLG 4K)**:
   - Kod wyjścia: `0` (`child_exitcode=0`, `elapsed_s=27.17`, `frames_rendered=60`, `amf_stats`: `submitted=60, received=60, dropped=0, avg_qp=15.72`).
   - `ffprobe`: `hevc`, `3840x2160`, `yuv420p10le`, `bt2020nc / arib-std-b67 / bt2020`, `duration_s=2.005333`, `v_packet_count=60`, `v_dts_monotonic=True`, VBR potwierdzone (`60` unikalnych rozmiarów pakietów `117630..577082` B), orientacja skorygowana fizycznie w potoku (`side_data=None`).
   - Audio **LIVE MUX**: `aac`, `a_packet_count=94`, `a_pts_monotonic=True`, `has_audio=True`, **0 pośrednich plików audio**.
   - Telemetria, HUD (`GPU_HUD`, `prepared_hud_provider` 42012 klatek) i mapa (`required=123 missing=0`, z `~/.telem_map_tiles`) poprawne; `~/.sc_h_map_tiles` nie został utworzony.

2. **Generic D3D11 (`--encoder generic`, Insta360 Ace Pro `<INSTA360_MP4>` + FIT, SDR 4K full range)**:
   - Kod wyjścia: `0` (`finish_rc=0`, `elapsed_s=20.28`, `actual_backend="generic_d3d11"`, `actual_encoder="hevc_amf"`, `D3D11VA` zero-copy decode & encode, `frames_decoded=60`, `frames_encoded=60`, `packets_written=60`).
   - VBR: `accepted_bit_rate_kbps=40000`, `accepted_max_rate_kbps=50000`, `accepted_buffer_kbits=80000`, `60` unikalnych rozmiarów pakietów (`86871..847010` B).
   - `ffprobe`: `hevc`, `3840x2160`, `yuvj420p` (`pc, bt709`), `duration_s=2.002`, `v_dts_monotonic=True`, orientacja `-display_rotation:v:0 180` (`Display Matrix rotation -180`).
   - Audio **LIVE MUX** (`-map 0:v:0 -map 1:a:0? -c:v copy -c:a copy`): `aac`, `a_packet_count=93`, `a_pts_monotonic=True`, `has_audio=True`, **0 pośrednich plików audio**.
   - Telemetria, HUD (`FULL_CANVAS`) i mapa (`required=107 missing=0`, z `~/.telem_map_tiles`) poprawne; `~/.sc_h_map_tiles` nie został utworzony.

Po zakończeniu testów katalog roboczy eksportów został usunięty, a w systemie nie pozostały żadne wiszące procesy `ffmpeg.exe` / `ffprobe.exe` / potomne Pythona.

---

## 5. Publikacja i podsumowanie końcowe

- **Commit na `main`**: `abfeb15802786641a5f5691ec5e1b7bd333829ea` (wypchnięty na `origin/main`).
- Nie budowano nowej wersji aplikacji (EXE / ZIP / MSIX) i nie przebudowywano DLL/PYD.
- Zanonimizowana kopia niniejszego raportu została zsynchronizowana z gałęzią `reports`.
