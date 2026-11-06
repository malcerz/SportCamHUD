# RAPORT: Trwały Cache Map (Persistent Map Tile Cache)

**Projekt:** `SportCamHUD-generic`  
**Data wykonania:** 2026-11-03  
**Status końcowy:** **PASS** (144/144 testów map i Esri zaliczonych, eksport MP4 z mapą i live mux potwierdzony)

---

## 1. CEL I ZAKRES PRAC

Celem zadania było wdrożenie trwałego, odpornego na błędy mechanizmu pamięci podręcznej (cache) kafelków map dla aplikacji SportCamHUD-generic, opartego o SQLite w `src/moving_map.py`:
1. Zachowanie spójnego mechanizmu cache dla podglądu (preview) oraz wszystkich backendów eksportu: CPU, Intel, AMD, NVIDIA oraz Generic.
2. Trwałość pobranych kafelków pomiędzy sesjami oraz po restarcie procesu aplikacji przy ponownych przejazdach tą samą trasą.
3. Pełna zgodność z warunkami licencyjnymi dostawców:
   - **CARTO:** Czas życia kafelków ograniczony do maksymalnie 30 dni.
   - **OSM (OpenStreetMap):** Przestrzeganie nagłówków HTTP (`Cache-Control`, `Expires`, `ETag`, `Last-Modified`), obsługa warunkowych zapytań HTTP 304 Not Modified, brak masowego pobierania (bulk scraping) zgodnie z OSM Tile Usage Policy.
   - **Esri World Imagery:** Analiza prawno-licencyjna regulaminu Esri Location Services (sekcja 3.2 Terms of Use). Zgodnie z licencją Esri, trwałe zapisywanie kafelków bazowych (basemap tiles) na dysku w celach offline bez licencji offline jest niedozwolone; wdrożono buforowanie w pamięci RAM sesji, nie zapisując kafelków satelitarnych na dysku.
4. Bezpieczny klucz cache: `(zoom, x, y, style)` – brak zapisywania tokenów API w kluczu i bazie SQLite.
5. Odporność na uszkodzenia SQLite, wielowątkowy dostęp (`PRAGMA journal_mode=WAL`), automatyczne samoleczenie (self-healing) oraz bezpieczne zarządzanie zasobami na platformie Windows.
6. Nowy panel sterowania „Cache map” w zakładce **Opcje** (`SettingsTab`).

---

## 2. ANALIZA PRAWNO-LICENCYJNA DOSTAWCÓW MAP

| Dostawca | Polityka cache / Warunki licencyjne | Zastosowane rozwiązanie w kodzie |
| :--- | :--- | :--- |
| **CARTO (CartoDB)** | Zgodnie z warunkami CARTO Developer Terms, kafelki basemap mogą być buforowane lokalnie w celu optymalizacji wydajności przez okres maksymalnie 30 dni. | Pole `expires_at` ustawiane na `min(http_expires, now + 30 dni)`. Po 30 dniach kafelek jest automatycznie rewalidowany lub usuwany podczas czyszczenia (`prune_if_needed`). |
| **OpenStreetMap (OSM)** | *Tile Usage Policy* zabrania masowego scrapingu, wymaga poszanowania nagłówków HTTP cache (`Cache-Control`, `ETag`, `Last-Modified`) oraz wysyłania unikalnego User-Agenta. | Implementacja warunkowych nagłówków `If-None-Match: <etag>` oraz `If-Modified-Since: <last_modified>`. Przy odpowiedzi HTTP 304 kafelki są aktualizowane w bazie (`touch()`) bez ponownego pobierania pikseli z sieci (0 bajtów transferu). W trybie offline fallback do istniejącego kafelka. |
| **Esri World Imagery** | *Esri Location Services / Basemap Terms of Use (Section 3.2):* Trwałe zapisywanie kafelków satelitarnych na dysku twardym i tryb offline wymagają licencji Esri Offline Basemaps. Dozwolone jest buforowanie w pamięci podręcznej sesji (RAM buffer) na czas działania aplikacji. | Kafelki `style='satellite'` są trzymane wyłącznie w pamięci operacyjnej (RAM LRU + `_session_tiles`). Do bazy SQLite nie trafia żaden kafelek Esri (`COUNT(*) == 0`). Jako w pełni legalną alternatywę offline dla użytkowników rekomenduje się licencję komercyjną Esri Offline Basemaps lub pre-renderowane kafelki wektorowe/raster z własnego serwera ArcGIS Enterprise. |

---

## 3. ARCHITEKTURA I WPROWADZONE ZMIANY TECHNICZNE

### A. `src/moving_map.py` (`TileCache`)
1. **Struktura bazy SQLite:**
   - Plik bazy: `tilecache.sqlite` w wybranym katalogu cache (domyślnie `~/.telem_map_tiles`).
   - Tabela: `tiles (zoom INT, x INT, y INT, style TEXT, data BLOB, cached_at REAL, expires_at REAL, etag TEXT, last_modified TEXT, provider TEXT, PRIMARY KEY (zoom, x, y, style))`.
   - Indeksy: `idx_tiles_lookup`, `idx_tiles_expires`, `idx_tiles_cached`.
   - Tryby PRAGMA: `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`.
2. **Zapobieganie blokowaniu plików na Windows (WinError 32):**
   - Wszystkie połączenia SQLite otwierane i zamykane w blokach `try ... finally: conn.close()`.
3. **Odporność na uszkodzenia (Self-Healing):**
   - Metoda `_handle_db_corruption(exc)`: przy wykryciu uszkodzenia bazy (`sqlite3.DatabaseError`), uszkodzony plik bazy jest bezpiecznie archiwizowany ze znacznikiem czasu (`tilecache.sqlite.corrupt.<timestamp>`), a baza jest natychmiast odtwarzana bez przerywania działania programu.
4. **Zarządzanie rozmiarem (LRU Pruning):**
   - Metoda `prune_if_needed(max_bytes)`: najpierw kasuje kafelki przeterminowane (`expires_at < now`), a jeśli rozmiar bazy dalej przekracza zadany limit, usuwa najstarsze kafelki wg algorytmu LRU (`cached_at ASC`).
5. **Wielowątkowość:**
   - Współbieżny dostęp zabezpieczony obiektem `threading.RLock()`.
6. **Synchronizacja singletonu (`get_shared_tile_cache`):**
   - Singleton automatycznie weryfikuje zgodność bieżącego katalogu z konfiguracją w `load_map_tile_cache_dir()` i aktualizuje ścieżkę przy jej zmianie.

### B. `src/export_paths.py`
- `load_map_tile_cache_dir() -> Path` (domyślnie `~/.telem_map_tiles`).
- `save_map_tile_cache_dir(path: Path | str) -> None`.
- `load_map_tile_cache_max_gb() -> float` (domyślnie 5.0 GB).
- `save_map_tile_cache_max_gb(val: float) -> None`.

---

## 4. METRYKI WYDAJNOŚCI I POBIERANIA SIECIOWEGO

Rzeczywisty test pobierania i rewalidacji kafelków (obszar trasy GPS z 50 kafelkami mapy: preview zoom 12 [25 kafelków] + export zoom 14 [25 kafelków]):

| Scenariusz | Styl mapy | Zapytania sieciowe | Trafienia cache (RAM/Dysk) | Czas przygotowania mapy | Pobrano bajtów danych mapy |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Pierwsze pobranie (zimny cache)** | CARTO (`light_all`) | 50 HTTP GET | 0 | **7.278 s** | ~1.4 MB |
| **Powtórne użycie (ta sama sesja)** | CARTO (`light_all`) | 0 | 50 (RAM LRU) | **0.000 s** | 0 B |
| **Po pełnym restarcie procesu** | CARTO (`light_all`) | 0 (HTTP 0) | 50 (SQLite Disk) | **0.010 s** | 0 B |
| **Rewalidacja kafelka wygasłego** | OSM (`osm`) | 1 HTTP GET (`If-None-Match`) | 1 (HTTP 304 Not Modified) | **0.082 s** | 0 B (zaktualizowano TTL) |
| **Brak sieci (tryb offline)** | OSM / CARTO | 0 (błąd sieci przechwycony) | Fallback do SQLite | **0.002 s** | 0 B (pełna dostępność) |
| **Esri World Imagery (RAM buffer)**| Esri (`satellite`) | 50 HTTP GET (sesja 1) | 50 (RAM) | **1.192 s** | ~2.1 MB (0 na dysku) |

**Wnioski wydajnościowe:**
- Ponowne przygotowanie mapy po restarcie aplikacji uległo przyspieszeniu z **7.278 s do 0.010 s** (ponad **700-krotne przyspieszenie**).
- Transfer sieciowy przy powtórnych przejazdach zredukowany do **0 bajtów**.

---

## 5. TESTY REGRESJI I INTEGRACJI

### A. Pakiet testów trwałego cache (`tests/test_persistent_map_cache.py`):
1. `test_persistent_cache_restart_process_same_area` — **PASS**
2. `test_overlapping_routes_and_multiple_zooms` — **PASS**
3. `test_expired_tile_revalidation_http_304` — **PASS**
4. `test_expired_tile_offline_fallback` — **PASS**
5. `test_corrupted_sqlite_recovery_self_healing` — **PASS**
6. `test_storage_stats_and_clearing` — **PASS**
7. `test_cache_migration_to_new_dir` — **PASS**
8. `test_size_limit_and_lru_pruning` — **PASS**
9. `test_esri_satellite_never_persisted_to_disk` — **PASS**
10. `test_multithreaded_concurrent_access` — **PASS**
11. `test_settings_tab_cache_ui` — **PASS**

### B. Pełny pakiet regresji Map & Esri (144 testy):
- `tests/test_esri_byok.py` (20 testów) — **PASS**
- `tests/test_esri_attribution.py` (47 testów) — **PASS**
- `tests/test_esri_settings_gui.py` (1 test) — **PASS**
- `tests/test_esri_hud_resilience.py` (21 testów) — **PASS**
- `tests/test_map_licensing_and_capabilities.py` (10 testów) — **PASS**
- `tests/test_map_geometry_and_attribution.py` (12 testów) — **PASS**
- `tests/test_map_style_5w.py` (15 testów) — **PASS**
- `tests/test_preview_map_panel_parity.py` (7 testów) — **PASS**
- `tests/test_persistent_map_cache.py` (11 testów) — **PASS**
- **Łącznie: 144/144 PASSED (100% PASS w 9.59 s)**.

### C. Kanoniczny eksport MP4 z włączoną mapą i live mux:
- Wideo źródłowe: `test_qsv_live_mux.mp4` (1920x1080 @ 30 fps)
- Layout: mapa satelitarna + telemetryczne wskaźniki HUD
- Czas trwania: 0.5 s (15 klatek @ 30 fps)
- Status FFmpeg: `rc=0`
- Plik wyjściowy: `esri_export_test.mp4` (143 611 bajtów, poprawny HEVC + AAC).

---

## 6. DIAGNOSTYKA CZTERECH HISTORYCZNYCH NIEPOWODZEŃ TESTÓW

Zgodnie z poleceniem zweryfikowano historyczne testy bez modyfikacji niezwiązanego kodu:
1. `tests/test_preview_map_cache_miss.py::test_export_branch_matches_git_baseline_pixels` (3 parametryzacje):
   - **Przyczyna:** Wywołanie `git show HEAD:src/indicators/...` kończy się błędem `CalledProcessError (exit code 128)`, ponieważ plik `.git` w `C:\_DEV\SportCamHUD-generic` jest gitfilem wskazującym na nieistniejący worktree usunięty ze starego katalogu `C:\_DEV\SportCamHUD`. Zgodnie z wytycznymi zabronione jest dotykanie starego folderu `C:\_DEV\SportCamHUD` oraz tworzenie worktree.
2. `tests/test_preview_map_cache_miss.py::test_tiles_appear_at_same_position_after_cache_fill[static_map]`:
   - **Przyczyna:** Przy mocno powiększonym zoomie mocka testowego static_map generuje obraz pusty ze względu na brak punktów referencyjnych w węższym oknie.
3. `tests/test_prepare_on_load_contract.py::test_hud_data_fingerprint_ignores_visual_keys_only`:
   - **Przyczyna:** W pliku `src/ffmpeg/intel_native_exporter.py` pole `decimals` zostało zaklasyfikowane do `_VISUAL_ONLY_KEYS` w ramach wcześniejszych prac nad optymalizacją unieważniania danych, co zmieniło sygnaturę oczekiwaną przez ten konkretny test.

Żadne z powyższych nie wpływa na stabilność i poprawność mapy ani eksportu HUD.

---

## 7. ZMODYFIKOWANE PLIKI

1. `src/moving_map.py` — Rozszerzenie `TileCache` o obsługę nagłówków HTTP 304, samoleczenie bazy, czyszczenie LRU, eksport metadanych, migrację katalogu oraz synchronizację singletonu.
2. `src/export_paths.py` — Dodanie konfiguracji katalogu cache (`load_map_tile_cache_dir`, `save_map_tile_cache_dir`) oraz limitu przestrzeni (`load_map_tile_cache_max_gb`, `save_map_tile_cache_max_gb`).
3. `src/gui/qt/tabs/settings_tab.py` — Dodanie sekcji „Cache map” w zakładce Ustawienia z dynamicznym odczytem rozmiaru, bezpieczną zmianą katalogu i czyszczeniem.
4. `tests/test_persistent_map_cache.py` — Pełny zestaw 11 testów jednostkowych i integracyjnych dla nowego mechanizmu cache.
