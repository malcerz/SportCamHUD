# Integracja trwałego cache Esri — wynik

Data: 2026-11-03. **Status PARTIAL**: poprawki interfejsu i testy izolowane wykonano, lecz nie wykonano rzeczywistego eksportu, pełnego przygotowania mapy ani porównania FPS. Nie uznawać integracji za w pełni zweryfikowaną produkcyjnie.

## Zmiany i dane

- `src/gui/qt/tabs/settings_tab.py`: opis Cache map informuje o trwałym SQLite Esri zgodnie z HTTP, dyskowym cache CARTO/OSM, uwzględnieniu Esri w statystykach i czyszczeniu aktywnego cache.
- `src/moving_map.py`: `set_cache_dir` czyści także `_mem_uctx` i RAM klienta Esri; blokada klienta pobierana jest po zwolnieniu blokady cache. Schemat SQLite bez zmian, trwały cache zachowany.
- Kopie zmienianych plików: `Raporty/ESRI_INTEGRATION_BACKUP_20261103/`. Wariant LRU nie został włączony ani dodany do kodu produktu.
- Rzeczywista baza tylko read-only: integrity_check `ok`; `tiles=93`, `tiles_legacy=4433`. Porównanie z uprzednio zabezpieczonym snapshotem produkcyjnym, `EXCEPT` w obie strony dla obu tabel: **0 różnic**. Żadnych rekordów produkcyjnych ani kopii nie usuwano.

## GUI — PASS z ograniczeniem

Rzeczywisty widget `SettingsTab` uruchomiono Qt offscreen z osobnymi ustawieniami i syntetyczną bazą, sterując dialogami przez test. Etykieta zawiera wymaganą informację; pierwszy katalog: `20.0 KB (1 kafelków)` z aktywnym kafelkiem Esri. Wybór drugiego katalogu i potwierdzenie kopiowania: kafelek zachowany, RAM klienta Esri **1 → 0**. Po ponownym wypełnieniu RAM i potwierdzeniu czyszczenia: liczba **1 → 0**, RAM **1 → 0**, SQLite docelowy 0, baza źródłowa pozostała nietknięta. Kod wyjścia 0. Nie testowano kliknięć w pełnej widocznej aplikacji. Statystyka i czyszczenie dotyczą aktywnej tabeli `tiles`; historyczna tabela `tiles_legacy` pozostaje zachowana i nie jest liczona jako aktywny cache.

## Porównanie A/B — izolowany mikrobenchmark, nie benchmark eksportu

200 syntetycznych kafelków JPEG w SQLite; 2 kolejne przebiegi odczytu. A to bieżący `TileCache.get`; B to lokalny prototyp LRU w skrypcie pomiarowym, z pełną tożsamością, ścieżką bazy oraz kontrolą czasu ważności. Nie jest to wdrożony ani w pełni zweryfikowany współbieżnie LRU. Skrypt: `Raporty/ESRI_INTEGRATION_BACKUP_20261103/validation/bench.py`. Jednorazowy pomiar, bez symulacji sieci; oba przebiegi obejmują odczyt i dekodowanie obrazów.

| Liczba | Wariant | Pierwszy przebieg | Drugi przebieg | Odczyty SQLite | Dekodowania | Przyrost RSS |
|---:|---|---:|---:|---:|---:|---:|
| 50 | A, bez LRU | 25,91 ms | 24,74 ms | 100 | 100 | 348 160 B |
| 50 | B, prototyp | 31,02 ms | 2,24 ms | 50 | 50 | 12 996 608 B |
| 200 | A, bez LRU | 109,93 ms | 108,16 ms | 400 | 400 | 630 784 B |
| 200 | B, prototyp | 127,50 ms | 4,03 ms | 200 | 200 | 52 367 360 B |

RSS to przybliżona różnica pamięci procesu, zależna od alokatora. Wynik dotyczy wyłącznie syntetycznych powtórnych odczytów, nie pełnego przygotowania projektu, rzeczywistych kafelków ani FPS. Korzyść przy ponownym odczycie jest widoczna, ale bezpieczeństwo unieważnienia przy zmianach bazy i wpływ na eksport nie zostały udowodnione: wariantu B nie instalowano. Pełne przygotowanie 50 i 200 kafelków w projekcie oraz FPS A/B: **NOT TESTED**.

## HTTP i regresja

- `no-store`: test `test_no_store_immediate_render_no_cache` w pakiecie sprawdza odpowiedź symulowaną, bieżący obraz z `download_tile_shared`, brak w RAM klienta i brak wpisu SQLite — **PASS**. Nie jest to pełny podgląd ani eksport.
- 304 i zmiana ETag; wygaśnięcie/no-cache i brak sieci; zmiana kontekstu API — **PASS w testach jednostkowych**. Zmiana folderu i opróżnienie RAM — **PASS** w teście widgetu powyżej.
- **158 passed in 12.03s, exit 0**: moduły Esri, OSM, CARTO i cache z poprzedniego zestawu. Osobne `APPDATA`, `LOCALAPPDATA`, `USERPROFILE`, `HOME`, cache i mock credential store. Strażnik blokował otwarcie produkcyjnej bazy przez `sqlite3.connect`, a funkcje zapisu/usuwania Windows Credential Manager zgłaszały błąd; odczyt Credential Manager zastąpiono `None`.
- Liczba rzeczywistych żądań HTTP Esri podczas tego przebiegu: **0**. Testy transportu były symulowane. Poprzednia walidacja miała 3 rzeczywiste żądania kafelków przy pierwszym pobraniu, 0 po restarcie i po 2 żądania walidacyjne na proces; nie powtarzano ich ani nie wykonywano masowego pobierania.

## Rzeczywisty eksport — NOT TESTED

`K:\\GoPro\\2026-11-01\\GX010413.mp4` i wskazany FIT nie istnieją pod tymi ścieżkami; brak też kanonicznej pary `Video/GX020079.MP4` + `Video/GX020079.fit`. W repozytorium znaleziono `test_qsv_live_mux.mp4`, ale bez przypisanej telemetrii FIT/GPX. Nie dobierano telemetrii przez zgadywanie. Istnieje harness rzeczywistego eksportu (`SportCamHUD.py --test-intel-export` / `--test-cpu-export`), ale nie uruchamiano go bez poprawnie skojarzonych źródeł.

W konsekwencji **NOT TESTED**: HUD READY, rzeczywiste przygotowanie i kompletność mapy, podgląd z trasą/atrybucją, eksport 300–900 klatek, HTTP podczas klatek, audio live mux, orientacja i integralność wynikowego MP4 oraz zgodność ze źródłową telemetrią. Nie zastępowano tych kryteriów syntetycznym FFmpeg. Nie zmieniano GPU, DLL, HUD ani enkoderów; nie rozdzielano audio i wideo. Nie utworzono worktree i nie używano destrukcyjnych operacji Git. Status, branch i HEAD Git niedostępne: nieprawidłowy wskaźnik `.git` (exit 1).
