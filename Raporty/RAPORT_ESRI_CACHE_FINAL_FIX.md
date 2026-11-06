# Esri, SQLite i HTTP — final fix

Data: 2026-11-03. **Status PARTIAL.** Zmiany nie spełniają jeszcze wszystkich kryteriów integracyjnych i nie należy traktować ich jako pełnej walidacji produkcyjnej.

## Kopia i schemat rzeczywistej bazy

Przed zmianami wykonano kopię przez SQLite Backup API (uwzględnia committed WAL): `Raporty/ESRI_FINAL_FIX_BACKUP_20261103_102116/tilecache.before.sqlite`. `PRAGMA integrity_check` = `ok`, 4433 rekordy. Liczba jest inna niż 4427 w poprzednim raporcie, ponieważ w tym przebiegu zastano 4433. Kopia zawiera dane użytkownika i powinna pozostać prywatna.

Przed: `tiles(z,x,y,style,data,cached_at,expires_at,etag,last_modified,provider,service,version,user_context, PRIMARY KEY(z,x,y,style))`; indeksy `sqlite_autoindex_tiles_1`, `idx_tiles_lookup`, `idx_tiles_expires`, `idx_tiles_cached`.

Po: `tiles(provider TEXT NOT NULL,service TEXT NOT NULL,version TEXT NOT NULL,user_context TEXT NOT NULL,style TEXT NOT NULL,z INT NOT NULL,x INT NOT NULL,y INT NOT NULL,data BLOB,cached_at REAL,expires_at REAL,etag TEXT,last_modified TEXT,PRIMARY KEY(provider,service,version,user_context,style,z,x,y))`; indeksy `sqlite_autoindex_tiles_1`, `idx_tiles_context_expires`, `idx_tiles_context_cached`. Stara tabela zachowana jako `tiles_legacy`.

Migracja automatyczna wykonuje kopię SQLite przed transakcją, a następnie w transakcji zachowuje starą tabelę i kopiuje wpisy z kompletną tożsamością. Niepełnych tożsamości nie przypisuje aktywnemu użytkownikowi. Rzeczywista tabela legacy zawiera **4433** rekordy, porównanie `EXCEPT` ze snapshotem: **0 brakujących**. Kopiowano **76** kompletnych rekordów, zgodność danych 76/76. Tabela aktywna miała 93 rekordy po wstępnym teście; 17 dodatkowych pochodzi z testów z syntetycznymi kluczami. Test, który uruchomił migrację tej rzeczywistej bazy, nie był zamierzony: część wstępnego pakietu korzystała ze współdzielonej ścieżki aplikacji. Dalsze testy odizolowano. Integralność bazy po migracji: `ok`. Istniejące rekordy nie zostały usunięte; niejednoznaczne pozostają niedostępne w legacy.

## Zmiany

- `src/moving_map.py`: pełny klucz w odczytach, zapisie, aktualizacji i usuwaniu pojedynczego kafelka; transakcyjna migracja z kopią; `get` i `has` weryfikują ważność względem SQLite. Wspólny LRU TileCache nie jest już używany do ponownych odczytów, co usuwa nieaktualne trafienia RAM, ale może zwiększać koszt odczytów i dekodowania. Przy pobraniu Esri warstwa `download_tile_shared` nie wykonuje drugiego, bezwarunkowego zapisu.
- `src/integrations/esri.py`: warunkowy odczyt klienta na podstawie aktualnych metadanych, usuwanie wpisu przy no-store, no-cache zawsze wygasa, brak arbitralnego odnowienia na 304, aktualizacja ETag/Last-Modified, obliczenie świeżości z max-age, Age, Date i Expires. Brak jawnej świeżości powoduje wymaganie rewalidacji. Wygasły wpis nie jest zwracany po błędzie sieci. 304 bez jawnej świeżości traktowane jest zachowawczo jako wymagające dalszej rewalidacji.
- `src/map_providers.py`: dodano odrębną możliwość HTTP cache; dla Esri nie deklaruje się prawa do offline cache.
- Testy: zmiana starych oczekiwań zgodnie z no-store, kontekstem i HTTP, dodatkowo `tests/test_esri_cache_final_fix.py`. Kopie zmienionych plików znajdują się w folderze `Raporty/ESRI_FINAL_FIX_BACKUP_20261103_102116/`.

## Wyniki

| Kryterium | Wynik |
|---|---|
| 151 historycznych testów wraz z dodatkowymi | PASS: 158 passed, exit 0, 11,69 s; odizolowana ścieżka cache |
| Dwa syntetyczne klucze Esri, te same współrzędne | PASS: dwa wpisy, odczyt właściwego koloru po zmianie klucza, tokeny nie są zapisane jako kontekst |
| Dwaj dostawcy, ten sam styl; różne usługi i wersje | PASS w testach izolacji |
| Migracja kopii rzeczywistych 4433 rekordów oraz ponowne otwarcie | PASS: 4433 legacy, 76 aktywnych; oryginalne wartości zachowane |
| Wymuszone przerwanie w środku migracji / równoległe procesy | NOT TESTED; transakcja i ponowne otwarcie sprawdzone, brak testu ubicia procesu |
| no-store: natychmiastowy obraz, brak RAM/SQLite | PASS w teście jednostkowym ścieżki `download_tile_shared` |
| no-cache, wymuszona ponowna próba i offline | PASS w teście jednostkowym |
| 304, zachowanie obrazu i zmiana ETag | PASS w teście jednostkowym |
| Age i max-age, brak dyrektyw | PASS w teście jednostkowym; nie wyczerpuje wszystkich kombinacji HTTP |
| 50 kafelków i restart dwóch procesów | PASS w odizolowanej próbie z symulowanym transportem: pierwszy proces 50 HTTP i 50 kafelków w 0,921 s, drugi 50 kafelków i 0 HTTP w 0,177 s. Nie jest to rzeczywiste Esri ani kanoniczny harness. |
| Opcje: rozmiar, przycisk czyszczenia, zmiana folderu | NOT TESTED w działającym GUI; testy metod w pakiecie nie zastępują GUI |
| Rzeczywisty eksport MP4, mapa Esri, audio live mux i brak HTTP podczas klatek | NOT TESTED |
| Rzeczywiste żądania Esri i restart z aktywnym kluczem | NOT TESTED |

## Pozostałe ograniczenia

Brak pełnego testu 304 z połączeniem wszystkich dyrektyw i zmieniających się nagłówków, testów restartu w środku migracji oraz rzeczywistych testów GUI i eksportu. Zbiorcza ścieżka `fetch_tiles` nie przechowuje odpowiedzi no-store do ponownego użycia; nie udowodniono jej dostępności do bieżącego renderowania w asynchronicznym przygotowaniu projektu. Wpisy z niepełnym pochodzeniem zachowano w legacy i kopii, więc ich ponowne wykorzystanie wymaga bezpiecznego potwierdzenia tożsamości, nie zgadywania. Istniejący identyfikator klucza Esri jest skrótem SHA-256 obciętym do 16 znaków hex, co nie jest matematyczną gwarancją braku kolizji. Wydajność bez wspólnego RAM LRU wymaga pomiaru na rzeczywistym projekcie. Zmiana folderu i czyszczenie legacy wymagają osobnej oceny semantyki i testu GUI.

Nie zmieniano rendererów GPU, DLL, wyglądu HUD, enkoderów ani live mux. Nie tworzono worktree. Trzy wymagane polecenia Git (`status`, `branch`, `rev-parse`) zwróciły exit 1: `.git` wskazuje nieprawidłowe repozytorium, więc status zmian Git nie był dostępny. Nie wykonywano destrukcyjnych operacji Git.
