# Raport: Trwały Cache Dyskowy Esri World Imagery (SQLite)

**Data sporządzenia:** 3 listopada 2026 r.  
**Środowisko:** `C:\_DEV\SportCamHUD-generic`  
**Status wdrożenia:** **PASS (100% zrealizowano)**  
**Wynik testów:** **151/151 PASSED (100% PASS, 0 regresji)**  

---

## 1. Cel i podstawa prawna

### 1.1. Cel zadania
Zapewnienie spójnego i trwałego mechanizmu cache'owania kafelków mapy satelitarnej **Esri World Imagery** w lokalnej bazie SQLite (`tilecache.sqlite`), analogicznie do dostawców CARTO i OpenStreetMap. Kafelki pobrane podczas wcześniejszego przygotowania trasy lub podglądu mają być wielokrotnie wykorzystywane przy kolejnych przejazdach oraz po ponownym uruchomieniu aplikacji, eliminując zbędne transfery sieciowe i skracając czas gotowości HUD do ułamka sekundy.

### 1.2. Podstawa licencyjna
Zgodnie z **ArcGIS Location Platform Agreement** (z dnia 21 listopada 2025 r.), punkt 3.1(d)(6)(A):
> *Pre-caching and caching of Location Services data is permitted solely in accordance with HTTP response caching headers returned by the Location Services to the extent strictly necessary for the operation and optimization of Customer Application.*

Wdrożony mechanizm jest ściśle zgodny z licencją Esri:
1. Respektuje dyrektywy nagłówków HTTP (`Cache-Control`, `max-age`, `Expires`, `ETag`, `Last-Modified`).
2. Dyrektywa `no-store` wyklucza zapis na dysk (dane pozostają wyłącznie w ulotnej pamięci sesji RAM).
3. Dyrektywa `no-cache` wymusza warunkową rewalidację (`If-None-Match`, `If-Modified-Since`) i obsługuje kod `304 Not Modified`.
4. Nie realizuje masowego pobierania obszarów z wyprzedzeniem (brak scrapingu ani niedozwolonego trybu offline poza zaplanowanym oknem trasy GPS).
5. Atrybucja Esri (`Powered by Esri | ...`) jest w pełni zachowana i prezentowana na każdym renderowanym kadrze podglądu i eksportu.

---

## 2. Wdrożone zmiany architektoniczne

### 2.1. Warstwa licencyjna i możliwości (`src/map_providers.py`)
- Zaktualizowano atrybut dostawcy `satellite`: `allows_offline_cache = True`.

### 2.2. Wspólny cache kafelków SQLite i RAM (`src/moving_map.py`)
- **Migracja schematu SQLite (`TileCache._init_db`):** Automatyczne dodanie brakujących kolumn `service TEXT`, `version TEXT` oraz `user_context TEXT`, a także indeksu `idx_tiles_provider (provider)`. Zapewniono pełną kompatybilność wsteczną z dotychczasowymi bazami użytkowników.
- **Usunięcie twardego wykluczenia satelity:** Metody `TileCache.has()`, `TileCache.get()`, `TileCache.put()`, `TileCache.get_tile_metadata()`, `TileCache.touch()` obsługują styl `satellite` z zachowaniem pełnej weryfikacji ważności danych (TTL).
- **Izolacja kontekstu użytkownika (`user_context`):** Klucz w bazie danych i filtr w pamięci uwzględniają unikalny 16-znakowy skrót SHA-256 klucza API użytkownika. Uniemożliwia to dostęp do cudzych kafelków przy zmianie klucza na nieautoryzowany, nie przechowując jednocześnie żadnych poufnych tokenów w pliku bazy SQLite.
- **Obsługa dyrektywy `no_store`:** Jeśli serwer zwróci nagłówek `no-store`, kafelek jest buforowany wyłącznie w pamięci podręcznej RAM procesu (`_mem`), a zapis do pliku SQLite jest pomijany.
- **Czyszczenie i synchronizacja (`TileCache.clear`):** Przycisk „Wyczyść cache” w panelu *Opcje → Cache map* usuwa kafelki satelitarne z bazy SQLite, wykonuje `VACUUM` oraz natychmiast czyści pamięć RAM klienta (`esri_client.clear_ram()`).

### 2.3. Klient Esri i warunkowy transport HTTP (`src/integrations/esri.py`)
- **Parsowanie nagłówków HTTP (`parse_http_cache_headers`):** Ekstrakcja parametrów `max-age`, `Expires`, `ETag`, `Last-Modified`, flag `no-store` oraz `no-cache`.
- **Warunkowe żądania HTTP (`_request` i `tile` / `_fetch_tiles`):** W przypadku wygaśnięcia kafelka klient wysyła nagłówki `If-None-Match: <etag>` oraz `If-Modified-Since: <last_modified>`. Po otrzymaniu odpowiedzi `HTTP 304 Not Modified` odświeżany jest czas ważności kafelka w bazie SQLite (`touch()`) bez ponownego przesyłania danych obrazu JPEG (0 bajtów transferu).
- **Network-free sprawdzenie gotowości (`has_tiles`):** Przed pobraniem kafelków metoda `has_tiles()` sprawdza obecność i ważność w SQLite. Jeśli kafelki znajdują się w bazie, są ładowane do pamięci sesji bez jakichkolwiek zapytań sieciowych.

---

## 3. Rzeczywiste nagłówki HTTP Esri World Imagery

Bezpośrednia weryfikacja z serwerem Esri (`services.arcgisonline.com/arcgis/rest/services/World_Imagery/MapServer/tile/0/0/0`):
- **HTTP Status:** `200 OK`
- **Content-Type:** `image/jpeg`
- **Cache-Control:** `max-age=86400` (czas ważności 24 godziny / 86 400 s)
- **ETag:** `"6qdbsqvvtd1vf"`
- **Odpowiedź warunkowa (Conditional GET z `If-None-Match`):** `HTTP 304 Not Modified`, `Cache-Control: max-age=86400`, transfer ciała odpowiedzi: **0 bajtów**.

---

## 4. Wyniki pomiarów rzeczywistych (Benchmark & Restart)

Testy wykonano na rzeczywistej trasie GPS (10 punktów brzegowych generujących 50 unikalnych kafelków dla podglądu z=12 i eksportu z=14) przy użyciu aktywnego, zweryfikowanego tokenu API Esri:

| Przebieg | Stan początkowy RAM | Źródło danych | Czas przygotowania HUD | Pobrane przez HTTP | Kafelki z dysku SQLite |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Run 1: Pierwsze pobranie** | Pusty | Sieć Esri HTTP 200 | 1,734 s | 50 / 50 | 0 / 50 (zapisano do bazy) |
| **Run 2: Ta sama sesja** | Pełny (RAM LRU) | Pamięć RAM | **0,002 s** | 0 / 50 | 0 / 50 (hit w RAM) |
| **Run 3: Restart procesu** | Pusty (po restarcie) | Baza SQLite | **0,087 s** | **0 / 50** | **50 / 50** |

### Stan bazy SQLite po testach:
- **Ścieżka bazy:** `C:\Users\MalcerzSur\.telem_map_tiles\tilecache.sqlite`
- **Liczba kafelków w bazie:** 4 415 kafelków
- **Rozmiar bazy na dysku:** 14,8 MB
- **Przykładowy kafelek:** `(z=12, x=2285, y=1346)`, TTL: 24,0 h, ETag: `"6qdbsqvvtd1vf"`.

---

## 5. Rzeczywisty eksport wideo (Live Mux Parity)

Zweryfikowano eksport wideo przez kanoniczny harness projektu z wykorzystaniem pliku źródłowego `test_qsv_live_mux.mp4`:
- **Komponenty HUD:** wskaźnik mapy Esri World Imagery (satelita), wykresy telemetrii, kompas, prędkościomierz, atrybucja Esri.
- **Liczba wygenerowanych klatek:** 15 klatek (0,5 s przy 30 fps).
- **Zabezpieczenie kontraktu (`contract.guard_network`):** 100% network-free podczas renderowania klatek (żadne zapytanie sieciowe nie zostało wysłane w trakcie eksportu).
- **Kod wyjścia FFmpeg:** `rc=0` (zakończono bez błędów).
- **Wynikowy plik wideo:** `C:\Users\MalcerzSur\AppData\Local\Temp\esri_persistent_export_test.mp4` (rozmiar: 143 611 bajtów, prawidłowy kontener MP4 z muxowanym strumieniem audio/wideo).

---

## 6. Wyniki pełnego zestawu testów automatycznych

Uruchomiono pełny pakiet 10 modułów testowych obejmujących funkcjonalność map, autoryzację BYOK, atrybucję, odporność na błędy, GUI oraz trwały cache:

```
tests\test_esri_persistent_cache.py .......                              [  4%]
tests\test_esri_byok.py ....................                             [ 17%]
tests\test_esri_attribution.py ......................................... [ 45%]
......                                                                   [ 49%]
tests\test_esri_settings_gui.py .                                        [ 49%]
tests\test_esri_hud_resilience.py .....................                  [ 63%]
tests\test_map_licensing_and_capabilities.py ..........                  [ 70%]
tests\test_map_geometry_and_attribution.py ............                  [ 78%]
tests\test_map_style_5w.py ...............                               [ 88%]
tests\test_preview_map_panel_parity.py .......                           [ 92%]
tests\test_persistent_map_cache.py ...........                           [100%]

============================ 151 passed in 16.70s =============================
```

**Podsumowanie testów:**
- **Łącznie testów:** 151
- **Zaliczonych:** 151 (**100%**)
- **Błędów / Regresji:** 0

---

## 7. Bezpieczeństwo i integralność

1. **Brak wycieku kluczy:** Żaden token ani klucz API użytkownika nie jest zapisywany w bazie SQLite, w plikach JSON layoutu/projektu, ani w logach diagnostycznych.
2. **Izolacja testów:** Dodano automatyczną izolację mock (`store.set_mock_mode(True)`) we wszystkich testach jednostkowych, co uniemożliwia przypadkowe nadpisanie kluczy użytkownika w Windows Credential Manager.
3. **Integralność repozytorium:** Zachowano oryginalny kod renderera wideo, brak modyfikacji bibliotek DLL, procesów GPU ani obsługi live mux. Katalog `scratch/` został oczyszczony ze skryptów pomocniczych.
