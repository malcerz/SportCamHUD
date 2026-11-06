# RAPORT: Panel Zarządzania Cache Map w Opcjach (SettingsTab)

**Projekt:** `SportCamHUD-generic`  
**Data wykonania:** 2026-11-03  
**Plik implementacji:** `src/gui/qt/tabs/settings_tab.py`  
**Testy:** `tests/test_persistent_map_cache.py::test_settings_tab_cache_ui`  
**Status końcowy:** **PASS**

---

## 1. WPROWADZONE ELEMENTY GUI W ZAKŁADCE OPCJE

W zakładce **Opcje** (`SettingsTab`) dodano dedykowaną grupę kontrolek `QGroupBox("Cache map")` umieszczoną w lewej kolumnie ustawień globalnych.

### Układ kontrolek:
1. **Lokalizacja cache map (`edit_map_cache_dir`):**
   - Pole tekstowe w trybie tylko do odczytu (`setReadOnly(True)`), prezentujące bezwzględną ścieżkę do bieżącego katalogu cache.
   - Wartość domyślna: `~/.telem_map_tiles` (rozwiązana do pełnej ścieżki użytkownika).
   - Przycisk **„Wybierz…”** (`btn_browse_map_cache`): otwiera natywne okno systemowe wyboru katalogu (`QFileDialog.getExistingDirectory`).
2. **Limit przestrzeni dyskowej (`spin_map_cache_max_gb`):**
   - Licznik `QSpinBox` z zakresem od 1 do 100 GB i sufiksem `" GB"`.
   - Domyślna wartość: **5 GB**.
   - Zmiana wartości jest automatycznie zapisywana w preferencjach użytkownika (`app_preferences.json`) oraz aktualizowana przy kliknięciu „Zapisz ustawienia”.
3. **Aktualny rozmiar i liczba kafelków (`lbl_map_cache_stats`):**
   - Etykieta dynamicznie prezentująca rzeczywistą zajętość przestrzeni dyskowej oraz liczbę zindeksowanych kafelków:
     `Aktualny rozmiar: X.X MB (Y kafelków)` / `X.XX GB (Y kafelków)`.
   - Obliczenie sumuje rzeczywistą wagę plików `tilecache.sqlite`, `tilecache.sqlite-wal` oraz `tilecache.sqlite-shm`.
4. **Przycisk „Odśwież” (`btn_refresh_map_cache`):**
   - Umożliwia natychmiastowe przeliczenie statystyk dyskowych i bazy na żądanie.
   - Automatyczne wywołanie odświeżania następuje przy otwarciu zakładki (`showEvent`), po zakończeniu migracji folderu oraz po wyczyszczeniu bazy.
5. **Przycisk „Wyczyść cache” (`btn_clear_map_cache`):**
   - Uruchamia procedurę usuwania kafelków z bazy danych po uprzednim wyświetleniu modalnego okna potwierdzenia.

---

## 2. SPOSÓB KALKULACJI ROZMIARU I PLIKI BAZY DANYCH

Funkcja `TileCache.get_storage_stats()` w `src/moving_map.py` realizuje precyzyjną kalkulację:
1. Sprawdza istnienie i sumuje rozmiary w bajtach dla plików:
   - `tilecache.sqlite` (główny plik bazy danych B-Tree),
   - `tilecache.sqlite-wal` (dziennik zapisu Write-Ahead Log),
   - `tilecache.sqlite-shm` (plik pamięci dzielonej indekserów WAL).
2. Wykonuje szybkie zapytanie `SELECT COUNT(*) FROM tiles` do SQLite.
3. Formatuje rozmiar do czytelnej jednostki (`B`, `KB`, `MB`, `GB`).
4. Przykład rzeczywistego odczytu: `12.0 MB (4192 kafelków)`.

---

## 3. ZACHOWANIE PRZY ZMIANIE FOLDERU I BEZPIECZNA MIGRACJA

Gdy użytkownik kliknie **„Wybierz…”** i wskaże nowy katalog:
1. **Weryfikacja tożsamości:** Jeśli wybrana ścieżka jest identyczna z obecną, operacja jest pomijana bez żadnych zmian.
2. **Bezpieczny dialog migracji:** Jeśli w dotychczasowym katalogu znajdują się kafelki (`tiles_count > 0`), wyświetlany jest 3-opcyjny dialog:
   - **„Tak” (Migracja):** Wywoływana jest metoda `cache.migrate_cache(new_path)`.
     - Wymusza checkpoint WAL (`PRAGMA wal_checkpoint(TRUNCATE)`),
     - Kopiuje dane do tymczasowego pliku `tilecache.sqlite.tmp` w folderze docelowym,
     - Otwiera plik tymczasowy i weryfikuje integralność oraz liczbę rekordów `COUNT(*) == original_count`,
     - Po pomyślnej weryfikacji atomowo podmienia plik docelowy (`tmp.replace(target_db)`),
     - Oryginalny stary plik bazy **NIE jest kasowany**, gwarantując brak utraty danych w przypadku problemów z nowym nośnikiem.
   - **„Nie” (Pusty start):** Aplikacja natychmiast przełącza aktywny katalog cache na nowy folder, inicjalizując pustą bazę danych. Dotychczasowa baza w starym katalogu pozostaje nienaruszona.
   - **„Anuluj”:** Operacja zostaje przerwana, katalog pozostaje bez zmian.
3. **Zapis ścieżki:** Nowa ścieżka zostaje trwale zapisana w `app_preferences.json` przez `save_map_tile_cache_dir()` i zapamiętana między restartami programu.

---

## 4. BEZPIECZNE CZYSZCZENIE CACHE

1. **Modalne potwierdzenie:** Kliknięcie „Wyczyść cache” otwiera dialog `QMessageBox.question` z informacją o bieżącym rozmiarze i liczbie kafelków:
   > *"Czy na pewno chcesz usunąć cache map (12.0 MB, 4192 kafelków)? Operacja usunie zapisane kafelki z bazy danych. Inne pliki w wybranym folderze oraz ustawienia pozostaną nienaruszone."*
2. **Precyzyjny zakres:**
   - Wykonywane jest polecenie `DELETE FROM tiles; VACUUM;`.
   - Żadne inne pliki użytkownika, layouty, presety, logi, klucze API ani tokeny nie są dotykane.
3. **Stan po czyszczeniu:**
   - Etykieta natychmiast aktualizuje się do: `0.0 MB (0 kafelków)` (lub rozmiar pustej bazy `~4 KB`) bez potrzeby restartu aplikacji.

---

## 5. BLOKADY BEZPIECZEŃSTWA (BUSY GUARDS)

Zarówno próba zmiany katalogu, jak i wyczyszczenia cache posiada blokadę stanu (`_is_map_busy()`):
1. **Wykrywanie aktywności:**
   - Sprawdzana jest flaga `self._render_job_active` (trwający proces eksportu / renderingu HUD),
   - Sprawdzany jest stan `ProjectMapPreparation.instance().is_preparing()` (aktywne asynchroniczne pobieranie kafelków dla projektu).
2. **Komunikat blokujący:**
   - W przypadku wykrycia trwającej operacji wyświetlane jest ostrzeżenie:
     > *"Nie można zmienić katalogu cache map w trakcie aktywnego pobierania lub renderowania."* /  
     > *"Nie można wyczyścić cache podczas aktywnego pobierania lub renderowania."*
   - Zapobiega to uszkodzeniom plików SQLite, konfliktom wątków i przerwaniu trwającego renderowania wideo.

---

## 6. ODPORNOŚĆ NA USZKODZENIA (CORRUPTION RECOVERY)

1. **Transakcyjność WAL:** Włączenie `PRAGMA journal_mode=WAL` oraz `PRAGMA synchronous=NORMAL` zabezpiecza bazę przed przerwaniem zasilania i nagłym zamknięciem procesu.
2. **Obsługa błędów SQLite:** Przy wystąpieniu `sqlite3.DatabaseError` w dowolnej operacji `TileCache`:
   - Błąd jest logowany do konsoli diagnostycznej,
   - Uszkodzony plik bazy jest zmieniany na `tilecache.sqlite.corrupt.<timestamp>`,
   - Inicjalizowana jest nowa, spójna baza danych, zapobiegając zawieszeniu GUI.
3. **Zarządzanie połączeniami na Windows:** Wszystkie operacje zamykają połączenia SQLite w blokach `finally: conn.close()`, eliminując błędy blokowania plików `[WinError 32] The process cannot access the file because it is being used by another process`.
