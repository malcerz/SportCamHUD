# SportCamHUD — P10.60F1: Trwałość ustawień prywatności map i Final RC 1.19.2

> **Data:** 2026-12-21  
> **Commit bazowy (`main`):** `503da5b8df01bb0acef68e45a85881b6a8b2f4fb` (P10.60F)  
> **Nowy lokalny commit (`main`, niewypchnięty):** `f91b5809aeec110ddcc108cd9590a00148af652e` (`f91b580`)  
> **`origin/main`:** `6d023d250d3f17cc6d5afc00f8c219300533d4c6` (`1.19.1`, bez zmian)  
> **`APP_VERSION`:** `1.19.2` | **Rewizja testowa MSIX LocalDev:** `1.19.2.2` | **Docelowa wersja Store:** `1.19.2.0`  
> **Generic DLL SHA-256:** `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053` (`EXACT MATCH`)  
> **Status:** `PASS` dla trwałości prywatności map i Final RC `1.19.2`; publikacja Store/GitHub nadal oczekuje na dane i zatwierdzenie właściciela (`BLOCKED_BY_OWNER_INPUT`).

---

## 1. Naprawa architektury uprawnień sieciowych map

### Zdiagnozowane problemy (przed P10.60F1)
1. `src/ffmpeg/amd_native_exporter.py:7630` po eksporcie wywoływało `set_map_network_allowed(True)`, nadpisując decyzję użytkownika o wyłączeniu pobierania map online.
2. `src/moving_map.py:433` współdzieliło jeden globalny przełącznik `_map_network_allowed` między preferencją użytkownika a tymczasową blokadą eksportu (`export_phase` / `enter_worker_export_phase`).
3. `src/export_paths.py` domyślnie zwracało `True`, gdy w `app_preferences.json` brakowało klucza `map_online_tiles_enabled` (traktując brak wpisu jak zgodę).
4. `src/map_renderer.py`, `src/integrations/esri.py`, `src/indicators/static_map.py`, `src/gui/map_preload.py` i `src/project_preparation.py` posiadały ścieżki mogące wywołać żądania HTTP lub błędy przygotowania w trybie offline bez respektowania `is_map_network_allowed()`.
5. W testach realnego eksportu offline (`generic` / `amd`) ujawniono dodatkowo wyścig: `ProjectMixin.export_readiness_state()` (`reason="readiness_resync"`) potrafiło przeplanować `ProjectMapPreparation` podczas już rozpoczętego eksportu, przywracając `state="preparing"` i powodując `HUDNotReady` / `PREPARE CONTRACT VIOLATION`.

### Zastosowane rozwiązanie (`f91b580`)
- **Rozdzielenie preferencji użytkownika i blokady eksportowej (`src/moving_map.py`):**
  - `_map_network_allowed` przechowuje wyłącznie zgodę użytkownika/sesji (`set_map_network_allowed`, `is_user_map_network_allowed`, `sync_map_network_from_preferences`).
  - `_export_map_network_lock_depth` (`begin_export_map_network_lock` / `end_export_map_network_lock`) oraz `_worker_map_network_locked` (`lock_worker_map_network`) blokują sieć map w trakcie eksportu i w procesach potomnych **bez modyfikowania preferencji użytkownika**.
  - Efektywne `is_map_network_allowed()` wymaga spełnienia obu warunków: zgody użytkownika **oraz** braku aktywnej blokady eksportowej/workerowej.
- **Wszystkie backendy i ścieżki eksportu:**
  - `src/ffmpeg/amd_native_exporter.py`: zastąpiono `set_map_network_allowed(False/True)` parami `begin_export_map_network_lock()` / `end_export_map_network_lock()` w `finally`.
  - `src/project_preparation.py`: `export_phase` używa `begin_export_map_network_lock()` / `end_export_map_network_lock()`, a `enter_worker_export_phase()` używa `lock_worker_map_network()`.
  - `src/gui/qt/_mixins/render_mixin.py`: owinięto `stream_overlay_to_ffmpeg` (w tym `generic` i `cpu`) w `with _export_phase(...)` oraz uszczelniono warunek wyjścia pętli `mgr.wait(...)`.
  - `src/gui/qt/_mixins/project_mixin.py`: zablokowano `readiness_resync` i `_schedule_project_map_preparation` podczas aktywnego eksportu (`contract.export_active` / `render_worker_thread`).
- **Domknięcie wszystkich ścieżek sieciowych map:**
  - `src/integrations/esri.py`: `_request()`, `tile()`, `_fetch_tiles()` i `test_connection()` respektują zarówno `contract.guard_network("esri")` (zachowując zliczanie naruszeń kontraktu), jak i `is_map_network_allowed()`.
  - `src/map_renderer.py`: `download_tile()` sprawdza `is_map_network_allowed()`, `contract.guard_network()` oraz czas ważności plików cache dla dostawcy.
  - `src/indicators/static_map.py`, `src/indicators/moving_map.py`, `src/gui/map_preload.py`, `src/moving_map.py` (`RouteTilePrefetcher`) oraz `src/project_preparation.py` (`_prepare_esri`, `_prepare_tilecache`): respektują tryb cache-only bez nawiązywania połączeń HTTP.

---

## 2. Zgoda przy pierwszym użyciu map online i weryfikacja zasad cache

### Zachowanie w GUI (`src/gui/qt/map_consent.py`, `main_window.py`, `controller.py`, `settings_tab.py`, `signals.py`)
- `load_map_online_tiles_choice()` zwraca `True` / `False` / `None`. Brak zapisanej preferencji (`None`) **nigdy** nie jest traktowany jako zgoda (`load_map_online_tiles_enabled()` zwraca `False`, a `MainWindow` i `AppController` przy starcie ustawiają sieć map na `False`).
- Gdy układ HUD nie ma włączonej mapy (lub brak trasy GPS, lub używa domyślnego `satellite` bez zapisanego klucza Esri), żaden dialog się nie pojawia i aplikacja nie wysyła żądań sieciowych.
- Przed pierwszym rzeczywistym połączeniem z dostawcą map wyświetlane jest jednorazowe okno z informacją o przekazywaniu adresu IP, `User-Agent`, współrzędnych kafelków (`z/x/y`) oraz opcjonalnego klucza API i z dwoma wyborami: **„Zezwól na pobieranie map”** oraz **„Korzystaj tylko z lokalnego cache”**.
- Wybór jest zapisywany w `app_preferences.json`, synchronizowany sygnałem `sig_map_online_tiles_changed` z checkboxem w *Ustawienia → Cache map* i nigdy nie pojawia się ponownie przy kolejnych startach, zmianach projektu czy eksportach. Istniejące klucze API oraz `tilecache.sqlite` pozostają nienaruszone.

### Weryfikacja zgodności zasad cache dostawców
| Dostawca | Zasady w kodzie i aktualne warunki | Zachowanie w trybie cache-only |
|---|---|---|
| **OpenStreetMap** (`osm`) | Polityka OSMF Tile Usage Policy: zakaz masowego prefetchu (`allows_route_prefetch=False`), respektowanie nagłówków HTTP, fallback min. 7 dni (`cache_max_age=7`), wymagana atrybucja `© OpenStreetMap contributors`. | Używa ważnych lokalnych kafelków (`<= 7 dni` / `expires_at`), brak żądań sieciowych. |
| **CARTO** (`light_all`, `dark_all`, `voyager_*`) | Warunki CARTO Basemaps: zakaz masowego pobierania (`allows_route_prefetch=False`), bezwzględny limit przechowywania **30 dni** (`cache_max_age=30`), wymagany klucz API użytkownika i atrybucja `© OpenStreetMap contributors, © CARTO`. | Używa ważnych lokalnych kafelków (`<= 30 dni`), kafelki starsze niż 30 dni odrzucane. |
| **Esri World Imagery** (`satellite`) | `allows_offline_cache=False`, `allows_http_cache=True`, `commercial_use_permission=PROHIBITED`. Standardowy serwis ArcGIS Static Basemap Tiles dopuszcza wyłącznie standardowy cache HTTP (z poszanowaniem `no-store`, `no-cache`, `Cache-Control`/`Expires`), **nie** 30-dniowe archiwum offline po wygaśnięciu świeżości HTTP. | Poprawiono `TileCache._is_usable`: przy wyłączonym pobieraniu online (`not is_map_network_allowed()`) dla Esri wykorzystywane są **wyłącznie** kafelki jeszcze mieszczące się w świeżości HTTP (`not _is_expired`); wygasłe kafelki nie są używane offline. |
| **Własny serwer (`custom`)** | Konfigurowany przez użytkownika (`allows_offline_cache=True`, `allows_route_prefetch=True`, `cache_max_age=None`). | Lokalne kafelki używane bez limitu czasu. |

---

## 3. Wyniki testów (po finalnych poprawkach)

### 3.1. Testy jednostkowe i integracyjne (`pytest`, `QT_QPA_PLATFORM=offscreen`)
Polecenie:
`py -3.14 -m pytest -q tests/test_p10_60f1_map_privacy.py tests/test_p10_58a_msix_store_compatibility.py tests/test_map_licensing_and_capabilities.py tests/test_socket_ssl_safety.py tests/test_map_cold_warm_preload.py tests/test_p10_53b_esri_partial_and_shutdown.py tests/test_esri_byok.py tests/test_esri_hud_resilience.py tests/test_persistent_map_cache.py tests/test_prepare_on_load_contract.py`

- **Wynik:** **`131 passed in 35.75s`**, kod wyjścia **`0`**.
- Zakres zweryfikowany w `tests/test_p10_60f1_map_privacy.py`:
  - brak preferencji (`None`) → sieć map `False`, brak automatycznej zgody;
  - 0 żądań sieciowych (`urlopen` i `OpenerDirector.open`) dla **OSM, CARTO (`light_all`), Esri (`satellite`) i `custom`** przy pierwszym uruchomieniu, ładowaniu MP4+FIT (`ProjectMapPreparation`, `MapPreloadWorker`), podglądzie HUD (`_render_moving_map_indicator`, `_render_static_map_indicator`, `preview_viewport_prefetch`) oraz `RouteTilePrefetcher`;
  - rozdział `export_phase`, `begin_export_map_network_lock`/`end_export_map_network_lock` i `enter_worker_export_phase` (eksport Generic/Native, błąd eksportu, STOP, proces roboczy nie nadpisują preferencji użytkownika);
  - kolejka `ExportQueue` (`done`, `error`, `cancelled`, `requeue_job`) oraz restart z odczytem `app_preferences.json`;
  - okno zgody przy pierwszym użyciu (nie pojawia się bez mapy ani dla Esri bez klucza; pojawia się raz dla aktywnej mapy online; zapamiętuje wybór);
  - ponowne włączenie i wyłączenie w `SettingsTab` z zachowaniem kluczy API i cache;
  - tryb cache-only zgodny z warunkami dostawców (w tym odrzucenie przeterminowanego kafelka CARTO `> 30 dni` oraz wygasłego HTTP kafelka Esri w trybie offline).

### 3.2. Krótkie testy eksportu przez kanoniczny harness (`tools/generic_d3d11_real_export.py`)
Zestaw kanoniczny z `BENCHMARKS.md`: `GX020079.mp4` + `GX020079.fit`, układ z aktywną mapą `osm`, izolowany profil z `map_online_tiles_enabled=false`, `SC_H_HARNESS_OFFLINE=1`, **LIVE MUX** (bez plików pośrednich audio):

| Scenariusz | Backend / Enkoder | Kod wyjścia | Wynik wideo / audio (`ffprobe`) | Pośrednie pliki audio | `map_online_tiles_enabled` po teście |
|---|---|---:|---|---:|---|
| Eksport `generic` (60 kl., 1080p) | `generic_d3d11` / `amf_native`, `fallback_reason=none` | `0` | `hevc 1920x1080`, `nb_frames=60`, `aac 48000 Hz stereo (93 frames)` | `0` | `false` (`downloaded=0`, `violations=0`) |
| Eksport `amd` Native (60 kl., 1080p) | `amd` / `amd`, `fallback_reason=none`, `DIRECT_NATIVE_FPS=38.53`, `avg_qp=22.73` | `0` | `hevc 1920x1080`, `nb_frames=60`, `aac 48000 Hz stereo (94 frames)`, `14 386 790 B` | `0` | `false` (`downloaded=0`, `child_exitcode=0`) |
| `STOP` przy klatce 20 + restart 60 kl. (`generic`) | `generic_d3d11` / `amf_native`, `fallback_reason=none` | `0` | `restart.mp4` poprawny, `frames_rendered=60`, `avg_qp=22.97`, rotacja `-180` | `0` | `false` (`violations=0`, `network_attempts=0`) |

---

## 4. Final RC `1.19.2` (`C:\_DEV\SportCamHUD-1.19.2-Final-RC`)

Zbudowane z finalnego lokalnego commita **`f91b5809aeec110ddcc108cd9590a00148af652e`** bez przebudowywania DLL/PYD, FFmpeg, `libmpv`, Pythona, OpenCV ani launchera MSIX. Poprzednie pakiety w `SportCamHUD-1.19.2-RC` pozostały nienaruszone; filtr odchudzający MSIX dotyczy wyłącznie pakietu MSIX (nie EXE/portable).

### Zestawienie artefaktów, rozmiarów i sum SHA-256

| Artefakt | Rozmiar [B] | Liczba plików | SHA-256 |
|---|---:|---:|---|
| `SportCamHUD-1.19.2-win64.exe` | `472 849 593` | `6 597` (payload) | `dd1c2e872e0bbf15e6b757beb7650bf78d3379ee9e9d4180c2cb359259125f9d` |
| `SportCamHUD-1.19.2-win64.zip` | `472 634 017` | `6 597` | `a46fba15a92b3ced683f154b376fdf62edb7ef68addc7df7b5267d006729fb25` |
| `LocalDev-1.19.2.2\SportCamHUD-1.19.2.2-x64.msix` | `337 102 812` | `3 052` (odchudzony P10.60E) | `85c692312c3a6f81e889a004cf75fb21ab0074bb26cc6c33f007f6b754df143f` |
| `CorrespondingSource\SportCamHUD-1.19.2-f91b580-source.zip` | `96 079 830` | `5 887` | `86af7b43ab7dc5f7f9e8411ea9ce5505d4c0a31c5e0e6be162bd8dd7f8b081a5` |
| `portable_stage\...\sc_h_d3d11_generic.dll` | `120 320` | — | `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053` |

### Walidacja pakietów Final RC
- **`tools\runtime_dist_check.py ... --load-intel`:** `ok=true` (`clean_dist`, `manifest_files_checked=26`, `native_imports_checked=30`, `intel_load.loaded=true`, brak problemów; opcjonalne `avdevice-63.dll` i `avfilter-12.dll` oraz `amd/bin/libwinpthread-1.dll` wymienione w `notes`).
- **`SHA256SUMS.txt`:** wszystkie 4 główne artefakty zweryfikowane (`EXACT MATCH`).
- **Uruchomienie GUI z rozpakowanego ZIP (profil izolowany):** `PORTABLE_GUI_OK version=1.19.2 commit=f91b580 map_net=False chk_online=False`, `exit=0`.
- **SFX / AutoUpdate (`1.19.1 → 1.19.2` w izolowanym katalogu):**
  - `src.auto_update.verify_sfx_executable(...)` → `(True, '')`, `SportCamHUD-1.19.2-win64.exe --sfx-verify` → `exit=0`.
  - Izolowana aktualizacja nad symulowaną instalacją `1.19.1` (`--sfx-quiet --sfx-update --sfx-extract-only --sfx-verify`): `exit=0`, `app_version=1.19.2`, `source_commit=f91b5809aeec110ddcc108cd9590a00148af652e`, zachowane w 100%: `def_layout.json`, własny preset użytkownika, `app_preferences.json` (`map_online_tiles_enabled: false`), `export_queue.json`, `tilecache.sqlite`.
- **MSIX `LocalDev-1.19.2.2`:**
  - Podpis: `Valid` (`Thumbprint: 4D05812FD15F84DCA6043D537855A0AAA5C13575`).
  - Aktualizacja w miejscu `1.19.2.1 → 1.19.2.2` (`Add-AppxPackage`): `Status=Ok`, `STORE_DIFFS_AFTER_UPGRADE=0` (`10/10` plików danych użytkownika Store zachowanych bez zmian).
  - Uruchomienie GUI w pakiecie (`Invoke-CommandInDesktopPackage`, offscreen): `OK=1`, `PKG=SportCamHUD.LocalDev_1.19.2.2_x64__qd1bkbsbzd9mc`, `APP_VERSION=1.19.2`, `COMMIT=f91b580`, `STORE_MANAGED=True`, `NET_AFTER_SHOW=False`, `DLL=8cd36776...`.
- **Pozostałe procesy (`SportCamHUD`, `ffmpeg`, `ffprobe`, `QtWebEngineProcess`):** `0`.
- **Backup danych użytkownika przed testami:** utworzony i zweryfikowany odczyt w `SportCamHUD-1.19.2-Final-RC\_backup_userdata_20261221`.

---

## 5. Dokumentacja Microsoft Store (`packaging/microsoft_store/`)

- Zaktualizowano `PRIVACY_POLICY_PL_EN.md` i `privacy_policy.html` do rzeczywistego zachowania po P10.60F1 (zgoda przy pierwszym użyciu map, brak traktowania braku preferencji jako zgody, zasady cache Esri w trybie offline ograniczone do świeżości HTTP).
- Zachowano `CERTIFICATION_NOTES_EN.md` bez zmian; nie powtarzano WACK ani nie modyfikowano launchera.
- Polityka prywatności pozostaje nieopublikowana do czasu wypełnienia pól `[TO BE FILLED BY OWNER]`.

---

## 6. **`NOT TESTED`** oraz pozostałe blokery publikacji (wymagają właściciela)

- **`NOT TESTED`:** pełny pakiet `pytest`, ponowny WACK (zabroniony w zadaniu), sprzęt NVIDIA/Intel (brak na tej stacji), rzeczywiste logowanie OAuth Garmin/Strava w sieci oraz faktyczna wysyłka do Microsoft Store / publikacja GitHub Release `1.19.2`.
- **Pozostałe blokery publikacji:**
  1. Dostarczenie przez właściciela produkcyjnej tożsamości z Partner Center (`Package/Identity/Name`, `Package/Identity/Publisher`, `Package/Properties/PublisherDisplayName`) i zbudowanie finalnego MSIX `1.19.2.0` z commita `f91b580`.
  2. Uzupełnienie pól wydawcy i adresu e-mail wsparcia/prywatności w `privacy_policy.html` / `PRIVACY_POLICY_PL_EN.md` oraz publikacja pod stałym adresem HTTPS.
  3. Zamknięcie deklaracji w Partner Center: warunki licencji `GPL-3.0-or-later`, weryfikacja rynków/patentów kodeków, kwestionariusz IARC, decyzja ws. linku `buycoffee.to/malcerz`.
  4. Zatwierdzenie i wykonanie publikacji `main` (push), publicznego wydania `1.19.2` z artefaktami Final RC (`f91b580`) + `CorrespondingSource` oraz tagu `portable-1.19.2-f91b5809aeec110ddcc108cd9590a00148af652e`, a następnie wysłanie pakietu Store do certyfikacji Partner Center.
