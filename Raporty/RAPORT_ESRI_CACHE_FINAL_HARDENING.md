# Esri cache — końcowe wzmocnienie (częściowe)

Data: 2026-11-03. Status: **PARTIAL — nie wdrażać jako kompletnego rozwiązania**.

## Stan początkowy i schemat

Odczyt rzeczywistej bazy `C:\Users\MalcerzSur\.telem_map_tiles\tilecache.sqlite` w trybie read-only: 4427 rekordów. Tabela: `tiles(z INT,x INT,y INT,style TEXT,data BLOB,cached_at REAL,expires_at REAL,etag TEXT,last_modified TEXT,provider TEXT,service TEXT,version TEXT,user_context TEXT,PRIMARY KEY(z,x,y,style))`. Indeksy: `sqlite_autoindex_tiles_1` (PK), `idx_tiles_lookup(z,x,y,style)`, `idx_tiles_expires(expires_at)`, `idx_tiles_cached(cached_at)`. Kontekst nie jest częścią klucza. Dwa konteksty dla tych samych współrzędnych nadpisują się. Migracji nie wykonano; baza i jej rekordy nie były modyfikowane przez tę inspekcję. Potrzebna migracja transakcyjna po kopii SQLite i odpowiednie filtrowanie wszystkich ścieżek odczytu/zapisu; sama zmiana indeksu nie wystarczy.

## Zmiany

Kopie plików sprzed zmian: `Raporty/ESRI_HARDENING_BACKUP_20261103/`. `TileCache.put(no_store=True)` kończy się przed zapisem RAM i SQLite. Bezpośrednie `EsriClient.tile` zwraca odpowiedź no-store bez umieszczenia jej w LRU klienta; zbiorcze pobranie nie publikuje jej w LRU. Ograniczono wysyłanie walidatorów i użycie metadanych innego kontekstu przy żądaniu, usunięto dwa fallbacki do przeterminowanych danych po błędzie sieci. `no-cache` wyznacza natychmiastowe wygaśnięcie; brak jawnej świeżości nie daje już domyślnych 24 godzin. Zmieniono dwa testy, których poprzedni kontrakt zakładał zapis no-store do RAM.

## Pozostałe braki i ryzyka

- **FAIL / NOT PROVEN:** izolacja dostawcy, usługi, wersji i kontekstu w rzeczywistym kluczu SQLite. Brak testu dwóch zapisów dla dwóch kluczy i dostawców. Klucz główny wymaga migracji; istnieją inne zapytania bez filtrów kontekstu. Nie należy uznawać obecnego kodu za bezpiecznie izolujący klientów.
- **FAIL / NOT PROVEN:** RAM może przechować kafelek po wygaśnięciu; `TileCache.put` może umieścić `no-cache` w RAM, a ścieżki 304 i no-store wymagają pełnego opracowania usuwania wcześniejszych wpisów. `must-revalidate`, wiek HTTP, 304 i offline nie są kompleksowo zweryfikowane. Model uprawnień offline nie został rozdzielony.
- Zbiorcze pobranie no-store nie zachowuje danych do późniejszego odczytu; jego integracja z bieżącym renderowaniem nie została rozwiązana.
- Walidacja dla 24-godzinnego wygaśnięcia, dwóch dostawców, realnego eksportu MP4/live mux, UI przycisku i rozmiaru Opcji, rzeczywistego 50-kafelkowego restartu oraz kanonicznego harnessu **NOT TESTED** w tym przebiegu. Uprzedni raport nie stanowi nowego pomiaru.

## Testy i regresja

Polecenie: `python -m pytest tests/test_esri_persistent_cache.py tests/test_esri_byok.py tests/test_esri_attribution.py tests/test_esri_settings_gui.py tests/test_esri_hud_resilience.py tests/test_map_licensing_and_capabilities.py tests/test_map_geometry_and_attribution.py tests/test_map_style_5w.py tests/test_preview_map_panel_parity.py tests/test_persistent_map_cache.py -q`. Pierwszy przebieg: exit 1, 150 passed, 1 failed — stary test wymagał cache RAM dla no-store. Po zmianie oczekiwania: exit 0, **151 passed in 21.97s**. Obejmuje symulowany restart 50 kafelków, 304, metody statystyk i czyszczenia oraz testy dostawców; nie dowodzi pełnych kryteriów powyżej.

Nie zmieniono rendererów GPU, DLL, HUD ani enkoderów, ani live mux. Brak benchmarku. Git status/branch/HEAD niedostępne: `.git` wskazuje nieistniejące repozytorium (trzy polecenia exit 1); istniejący stan nie mógł zostać zweryfikowany przez Git. Nie tworzono worktree ani nie używano destrukcyjnych poleceń Git.
