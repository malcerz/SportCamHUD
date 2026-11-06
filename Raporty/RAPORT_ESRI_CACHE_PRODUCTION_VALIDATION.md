# Walidacja produkcyjna cache Esri po migracji

Data: 2026-11-03. **Status PARTIAL**: rzeczywiste Esri i izolowane testy przeszły; nie wykonano pełnego eksportu MP4 ani pełnej walidacji GUI i wydajności.

## Dane i izolacja

Rzeczywistą bazę `C:\Users\MalcerzSur\.telem_map_tiles\tilecache.sqlite` otwierano wyłącznie `mode=ro`. Integrity check = **ok**. Aktywne `tiles`: **93** rekordy; `tiles_legacy`: **4433**. Kopia sprzed migracji zweryfikowana przez SQLite: integrity check ok, 4433 rekordy; porównanie wszystkich rekordów kopii ze starą tabelą: **0 brakujących**.

Wykonano dodatkową kopię bieżącego stanu przez SQLite Backup API do `C:\Users\MalcerzSur\.sportcamhud-private-backups\esri-validation-20261103\production-current.sqlite`; integralność ok i liczby identyczne. Kopię sprzed migracji oraz dokładną kopię pliku sprawdzono w tym samym prywatnym katalogu. ACL katalogu: bieżący użytkownik i SYSTEM, pełna kontrola, bez dziedziczenia. Po sprawdzeniu identyczności SHA-256 przeniesiono wcześniejszy plik `Raporty/ESRI_FINAL_FIX_BACKUP_20261103_102116/tilecache.before.sqlite` poza repozytorium; nie usuwano go przed utworzeniem i weryfikacją prywatnych kopii. Baza użytkownika pozostała niezmieniona: po testach `EXCEPT` w obu kierunkach dla `tiles` i `tiles_legacy` względem kopii bieżącego stanu = 0 różnic. Łączny rozmiar plików SQLite/WAL/SHM w chwili pomiaru: 16 756 736 bajtów. Nie usuwano ani nie przywracano rekordów produkcyjnych.

Z 17 aktywnych rekordów, które nie są identycznymi kopiami wpisów legacy, **2** odpowiadają odciskom znanych syntetycznych kluczy z testów (`synthetic-first`, `synthetic-secret-token`). Pozostałe **15** ma publiczny kontekst `light_all/standard/v1/public`; takie same wartości mogłyby pochodzić także z rzeczywistego użycia, więc sam kontekst i brak w legacy nie dowodzą syntetycznego pochodzenia. Bezpieczna procedura to wykonać świeżą zweryfikowaną kopię, porównać pełne klucze i zawartość z wiarygodnym logiem przebiegu testów, obejrzeć listę kandydatów i dopiero po jednoznacznym potwierdzeniu usunąć dokładne klucze w transakcji. Nie wolno usuwać wszystkich 15 według stylu lub `public`. Dla dwóch odcisków stosować również pełny klucz oraz kontrolę bieżącego kontekstu z uwagi na 64-bitowy skrót; w tym zadaniu nic nie usuwano. Pochodzenia wpisów legacy nie zgadywano.

Testy uruchamiano na prywatnym katalogu tymczasowym z osobnymi `APPDATA`, `LOCALAPPDATA`, `USERPROFILE`, `HOME` i katalogiem cache. Dodatkowy strażnik SQLite odrzucał ścieżkę rzeczywistej bazy, a odczyt Credential Manager zwracał brak wartości; zapis i usuwanie Credential Manager były blokowane. Rzeczywista próba Esri osobno tylko odczytywała rzeczywisty klucz z Credential Manager i zapisywała do prywatnego, izolowanego cache. Klucza nie wypisano ani nie zapisano do pliku. Przy pierwszym uruchomieniu izolowanego runnera launcher Pythona pobrał interpreter do izolowanego profilu i test nie wystartował (exit 1, brak pytest); użycie bezpośredniej ścieżki istniejącego interpretera rozwiązało problem. Próba ze strażnikiem odrzucającym również odczyt credential zakończyła się 157/158, bo cleanup testu próbował odczytu; po zastąpieniu odczytu bezpiecznym `None` pełny pakiet przeszedł.

## Rzeczywiste Esri i restart

Klient pobrał 3 kafelki do nowej izolowanej bazy przy użyciu istniejącego klucza, osobny proces uruchomiono z tą samą bazą:

| Proces | HTTP walidacji usługi | HTTP kafelków | Odczytane kafelki | ETag | Czas całkowity |
|---|---:|---:|---:|---:|---:|
| Pierwszy | 2 | 3 | 3 | 3/3 | 0,715 s |
| Nowy proces | 2 | 0 | 3 | 3/3 | 0,252 s |

Po pierwszym przebiegu pozostały TTL wynosił ok. 74 550 s, z uwzględnieniem wieku odpowiedzi. Atrybucja zawierała Esri i nie zawierała klucza. **Zero HTTP dotyczy kafelków, nie walidacji usługi**. To mała rzeczywista próba, nie pełne przygotowanie mapy. no-store i bieżący obraz przeszły test w pakiecie na symulowanej odpowiedzi; rzeczywista odpowiedź no-store Esri **NOT TESTED**.

## Wydajność

Izolowany mikrobenchmark na 3 rzeczywistych kafelkach, 1000 iteracji, ciepłe połączenie SQLite; czasy median / p95:

- odczyt BLOB SQLite: **0,0421 / 0,0629 ms**;
- dostęp do bajtów w RAM: **0,0001 / 0,0001 ms**;
- dekodowanie JPEG do RGBA: **0,3547 / 0,4760 ms**.

To nie jest pomiar zimnego dysku, pełnego przygotowania mapy ani FPS. Pełne przygotowanie i porównanie FPS z poprzednim LRU: **NOT TESTED**. RAM LRU nie przywracano i nie zmieniano kodu produktu. Testy dowodzą kosztu poszczególnych operacji, nie skali regresji użytkowej.

## GUI, migracja i regresja

- **PASS, ograniczony test widgetu Qt offscreen**: rzeczywisty `SettingsTab` w osobnym profilu wyświetlił `20.0 KB (1 kafelków)` dla syntetycznej bazy; przełączenie do drugiego katalogu z potwierdzonym kopiowaniem zachowało wpis; czyszczenie po odpowiedzi Yes pokazało 0 i opróżniło RAM klienta (1 → 0). Dialogi były sterowane testowo. Nie jest to interaktywna walidacja całej aplikacji ani produkcyjnego katalogu.
- **FAIL — niespójny tekst GUI**: informacja w `settings_tab.py` nadal twierdzi, że kafelki Esri są wyłącznie w RAM, choć aktualny mechanizm zapisuje je w SQLite zgodnie z HTTP. Kodu produktu nie zmieniano w etapie walidacji.
- **PASS, ograniczony test przerwania**: syntetyczna stara baza, proces zakończony kodem 73 podczas tworzenia nowej tabeli po rozpoczęciu migracji; stary rekord i `integrity_check=ok` zachowane, ponowienie migracji zachowało rekord w `tiles_legacy`. Nie dowodzi wszystkich momentów awarii ani równoległej migracji.
- **PASS**: 158 testów, 12,94 s, exit 0 w izolowanym środowisku ze strażnikami bazy i poświadczeń.
- **NOT TESTED**: pełna aplikacja GUI, porównanie podglądu i eksportu, rzeczywisty eksport MP4 z mapą Esri i live mux, brak HTTP podczas kodowania, orientacja i integralność MP4, pełny benchmark i FPS. Kanoniczne `Video/GX020079.MP4` i `Video/GX020079.fit` oraz wskazywany historycznie `scratch/canonical_harness_8c.py` w katalogu projektu nie są dostępne. Nie dobrano innych danych przez zgadywanie.

Nie zmieniano rendererów, DLL, HUD, enkoderów ani sposobu live mux. Nie tworzono worktree ani nie wykonywano destrukcyjnych operacji Git. Wymagane odczyty Git status/branch/HEAD dały exit 1, ponieważ `.git` wskazuje nieprawidłowe repozytorium.
