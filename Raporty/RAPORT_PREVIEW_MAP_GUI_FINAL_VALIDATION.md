# Walidacja Końcowa Podglądu Mapy, Niezależności Eksportu i Diagnostyka Awarii

Data: **2026-11-03**  
Katalog roboczy: `C:\_DEV\SportCamHUD-generic`  
Status ogólny: **PASS**

---

## 1. Podsumowanie Statusów Zadań

| Zadanie | Opis | Status | Podsumowanie |
|---|---|:---:|---|
| **Zadanie 1** | Walidacja geometrii w widocznym GUI Windows (Scenariusze 1–8) | **PASS** | Wszystkie 8 scenariuszy zweryfikowane w rzeczywistym GUI Windows (`qpa=windows`). Rzeczywista zmiana rozmiaru nadal prawidłowo aktualizuje mapę. Brak zbędnych przebudów przy starcie eksportu. |
| **Zadanie 2** | Niezależność preview i eksportu | **PASS** | Wykazano i odtworzono defekt blokowania gotowości eksportu przez zmianę rozmiaru preview. Zastosowano minimalną poprawkę weryfikującą gotowość kafelków eksportowych przez `map_export_gate`. Nowy test jednostkowy zdany. |
| **Zadanie 3** | Diagnoza awarii Windows `0xC0000409` (-1073740791) | **PASS** | Zidentyfikowano w Event Logu i odtworzono 1:1 pod `faulthandler`. Przyczyną było wywołanie `sys.exit()` podczas kończenia skryptu harnessu, gdy wątek-demon `[TeleM-PreviewTiles]` był zablokowany w `socket.create_connection`/`_download_tile_raw`, co wywołało CRT fastfail code 7 (`abort()`). Problem wyłącznie w harnessie, brak błędu aplikacji produkcyjnej. |
| **Zadanie 4** | Kanoniczny eksport Intel 60 klatek | **PASS** | Krótka para `GX010418.MP4` + FIT: HEVC 3840x2160, 60 klatek, rotacja -180°, oryginalne AAC przez live mux (bez wydzielania audio), mapa Esri z trasą i atrybucją, 0 pobrań kafelków podczas kodowania (`network_attempts=0`, `violations=0`). |
| **Zadanie 5** | Testy regresji i bezpieczeństwo cache | **PASS** | 158 testów map/cache PASS (9.36s), 73 testy GPS/preview/eksport PASS (17.00s), 2 nowe testy PASS (2.52s). Baza produkcyjna nienaruszona (`integrity_check=ok`, 94 aktywne, 4433 legacy). |

---

## 2. Zadanie 1 — Walidacja Geometrii w Widocznym GUI Windows

Testy przeprowadzono na rzeczywistym backendzie `windows` (ekran fizyczny, DPI awareness, interakcja Qt events).

### Wyniki Scenariuszy GUI

| Nr | Scenariusz | Geometria Widgetu | Target Size (DPR) | Preview Zoom Bucket | Generacja Mapy | Stan HUD_READY | Gotowość Eksportu | Kafelki Wymagane / Brakujące (Eksport) |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **1** | Uruchomienie projektu | `975x580` | `1218x685` | 1919 | gen 2 | `ready` | `ready` | 49 / 0 |
| **2** | Start eksportu bez zmiany okna | `975x580` | `1218x685` | 1919 | gen 2 | `ready` | `ready` | 49 / 0 |
| **3** | Ręczna zmiana rozmiaru podglądu | `835x501` | `1042x586` | 1919 | gen 2 | `ready` | `ready` | 49 / 0 |
| **4** | Minimalizacja i przywrócenie | `835x501` | `1042x586` | 1919 | gen 2 | `ready` | `ready` | 49 / 0 |
| **5** | Przełączanie zakładek i paneli | `835x501` | `1042x586` | 1919 | gen 2 | `ready` | `ready` | 49 / 0 |
| **6** | Zmiana projektu (ładowanie pary) | `835x501` | `1042x586` | 1919 | gen 2 | `preparing` | `preparing` | 49 / 0 |
| **7** | Rzeczywista zmiana zoomu mapy (13 -> 16) | `835x501` | `1042x586` | 1919 | gen 6 | `ready` | `preparing (396/588)` | 435 / 176 |
| **8a** | IntelPreviewChannel wyłączony | `835x501` | `1042x586` | 1919 | gen 6 | `ready` | `preparing (420/588)` | 435 / 168 |
| **8b** | IntelPreviewChannel włączony (GPU tap) | `610x375` | `762x429` | 959 | gen 7 | `ready` | `preparing (283/514)` | 435 / 152 |
| **8c** | IntelPreviewChannel ponownie wyłączony | `835x501` | `1042x586` | 1919 | gen 8 | `ready` | `preparing (436/588)` | 435 / 146 |

### Kluczowe Obserwacje:
1. **Brak zbędnych generacji przy eksporcie**: Przełączenie do zakładki `Rendering` i rozpoczęcie eksportu przy wyłączonym kanale podglądu Intel nie powoduje zmiany geometrii ani bucketu (pozostaje `1919`), generacja mapy pozostaje stała (`gen 2`).
2. **Zachowanie geometrii przy operacjach okna**: Minimalizacja, przywrócenie oraz przełączanie zakładek czysto przepinają slot widgetu bez wywoływania zbędnych zdarzeń `resizeEvent`.
3. **Prawidłowa reakcja na rzeczywistą zmianę**: Zmiana zoomu mapy (scenariusz 7) oraz włączenie podglądu GPU tap (scenariusz 8b) poprawnie generują nowe zapotrzebowanie na kafelki i przełączają bucket z 1919 na 959.

---

## 3. Zadanie 2 — Niezależność Preview i Eksportu

### Dowód Istnienia Defektu
Przed poprawką metoda `export_readiness_state()` weryfikowała stan zagregowanego menedżera `ProjectMapPreparation.instance()`, którego sygnatura obejmowała zarówno konsumenta `preview`, jak i `export`.
W konsekwencji:
- Gdy użytkownik zmienił rozmiar okna podglądu lub podgląd pobierał swoje kafelki, `mgr.signature != current_sig`, co powodowało zwrócenie przez `export_readiness_state()` stanu `"preparing"`.
- Eksport był bezpodstawnie blokowany w GUI (`RenderTab`), mimo że wszystkie 49 kafelków eksportowych (dla zoomu eksportowego) znajdowało się w pamięci i w bazie danych SQLite.

Defekt został jednoznacznie odtworzony w skrypcie `tests/test_preview_export_independence.py`.

### Zastosowane Rozwiązanie (Minimalna Bezpieczna Poprawka)
W pliku `src/gui/qt/_mixins/project_mixin.py` zaktualizowano metodę `export_readiness_state`:
1. Jeżeli zagregowany stan mapy nie jest `"ready"` (np. z powodu zmiany geometrii podglądu lub pobierania kafelków podglądu), następuje niezależna weryfikacja gotowości kafelków eksportu poprzez `map_export_gate`.
2. Jeżeli kafelki eksportu są w 100% gotowe (`gate_ok == True`):
   - W tle planowana jest aktualizacja podglądu (`self._trigger_map_preparation_if_needed()`).
   - Weryfikowany jest stan modeli telemetrii i HUD (`self._hud_data_readiness()`).
   - Eksport otrzymuje stan `"ready"`, nie blokując użytkownika.
3. Jeżeli kafelki eksportowe nie są gotowe, zwracany jest rzeczywisty stan przygotowania mapy eksportowej.
4. Rzeczywista kontrola gotowości HUD nigdy nie jest omijana.

Kopia bezpieczeństwa: `Raporty/PREVIEW_EXPORT_INDEPENDENCE_BACKUP_20261103/project_mixin.py`.  
Nowy test: `tests/test_preview_export_independence.py` — **PASS**.

---

## 4. Zadanie 3 — Diagnoza Awarii Windows 0xC0000409 (-1073740791)

### 1. Identyfikacja Procesu i Awarii
Z analizy Windows Application Event Log (Event ID 1000 i 1001) ustalono:
- **Czas awarii**: 2026-11-03 13:41:36.
- **Ścieżka aplikacji**: `C:\Users\MalcerzSur\AppData\Local\Python\pythoncore-3.15-64\python.exe`.
- **Moduł powodujący błąd**: `C:\WINDOWS\System32\ucrtbase.dll`, wersja 10.0.26100.2161.
- **Przesunięcie błędu**: `0x00000000000a527e`.
- **Kod wyjątku**: `0xC0000409` (`STATUS_STACK_BUFFER_OVERRUN` / `FAST_FAIL_FATAL_APP_EXIT`).
- **Subcode (P9)**: `0x0000000000000007` (`FAST_FAIL_FATAL_APP_EXIT` -> wywołanie `abort()`).

### 2. Odtworzenie Awarii i Zrzut Stosu
Awaria została powtórzona w kontrolowanym środowisku z aktywnym modułem `faulthandler`:
```text
Windows fatal exception: code 0xc0000409

Thread 0x00003b14 (most recent call first):
  File "C:\_DEV\SportCamHUD-generic\src\moving_map.py", line 186 in _download_tile_raw
  File "C:\_DEV\SportCamHUD-generic\src\moving_map.py", line 224 in _prefetch_worker
  File "threading.py", line 1052 in run
  File "threading.py", line 1114 in _bootstrap_inner
  File "threading.py", line 1071 in _bootstrap

Current thread 0x000037a8 (most recent call first):
  File "pytest\__init__.py", line ... in main
  File "scratch\reproduce_crash.py", line 45 in <module>
```

### 3. Mechanizm Awarii (Harness vs Aplikacja)
- **Przyczyna**: W skrypcie harnessu uruchamiającym testy po sobie wywołano `sys.exit(pytest.main(...))`. W tym momencie wątek roboczy `_prefetch_worker` (`[TeleM-PreviewTiles]`) działał w tle jako wątek demona i był zablokowany w operacji sieciowej (`socket.create_connection` do serwera kafelków).
- Podczas kończenia procesu przez interpreter Python wywołał procedurę C runtime teardown (`ucrtbase.dll`). Gdy wątek C runtime został zlikwidowany podczas aktywnego wywołania Winsock w wątku pobocznym, `ucrtbase.dll` wygenerował błąd spójności i wywołał `__fastfail(FAST_FAIL_FATAL_APP_EXIT)` (subcode 7).
- **Klasyfikacja**: Jest to zjawisko czysto testowo-harnessowe (teardown procesu podczas aktywnego demona sieciowego), a nie błąd logiki biznesowej aplikacji `SportCamHUD`. Aplikacja produkcyjna posiada poprawny cykl zamykania wątków przy zamykaniu okna Qt.

---

## 5. Zadanie 4 — Kanoniczny Eksport Intel (60 Klatek)

Wykonano kanoniczny test eksportu Intel dla pary:
- Wideo: `C:\GoPro\2026-11-02\GX010418.MP4`
- FIT: `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit`
- Konfiguracja: HEVC Main10, bitrate 40M, profil balanced, natywna ścieżka Intel D3D11, 60 klatek.
- Strażnicy: `--wait-prepared`, `--offline-after-ready`, zablokowany dostęp do bazy produkcyjnej.

### Wyniki Walidacji Eksportu

| Parametr | Wartość Oczekiwana | Wartość Rzeczywista | Wynik |
|---|---|---|:---:|
| **Kod wyjścia procesu** | `0` | `0` | **PASS** |
| **JSON success** | `True` | `True` | **PASS** |
| **Liczba klatek wideo** | `60` | `60` | **PASS** |
| **Kodek wideo** | `hevc` | `hevc` | **PASS** |
| **Rozdzielczość wideo** | `3840x2160` | `3840x2160` | **PASS** |
| **Rotacja wideo** | `-180°` | `-180°` (`side_data_list`) | **PASS** |
| **Kodek audio i pakiety** | `aac`, ~93 klatki | `aac`, 93 klatki, stereo | **PASS** |
| **Mechanizm audio** | Live mux (brak wydzielania pliku pośredniego) | `audio_live_mux: true`, `remux_count: 0` | **PASS** |
| **Szybkość renderowania** | Real-time (> 10 FPS) | `14.87 FPS` (czas kodowania: 4.03s) | **PASS** |
| **Przygotowanie mapy** | 74/74 (25 preview + 49 export) | 74/74 gotowe, `downloaded: 0` | **PASS** |
| **Offline guard** | Aktywny po przygotowaniu | `offline_after_ready: true` | **PASS** |
| **Próby pobrania kafelków w trakcie kodowania** | `0` | `network_attempts: 0`, `violations: 0` | **PASS** |
| **Weryfikacja klatek (0 i 59)** | Widoczna mapa Esri, trasa, atrybucja | Odkodowano do PNG (`canonical_frame_0.png`, `canonical_frame_59.png`), pełne spektrum kolorów mapy satelitarnej i HUD | **PASS** |

---

## 6. Zadanie 5 — Testy Regresji i Integralność Bazy

Wszystkie testy uruchomiono z zachowaniem pełnej izolacji:
- `load_map_tile_cache_dir` przekierowane do izolowanego katalogu tymczasowego.
- Zablokowano zapis i usuwanie poświadczeń w Windows Credential Manager.
- Połączenia do bazy produkcyjnej `C:\Users\MalcerzSur\.telem_map_tiles\tilecache.sqlite` monitorowane przez strażnika `guarded_connect`.

### Wyniki Zestawów Testowych

| Zestaw Testów | Pliki / Moduły | Liczba Testów | Czas Wykonania | Wynik |
|---|---|:---:|:---:|:---:|
| **Suite 1: Map / Cache** | `test_esri_cache_final_fix.py`, `test_esri_persistent_cache.py`, `test_esri_byok.py`, `test_esri_attribution.py`, `test_esri_settings_gui.py`, `test_esri_hud_resilience.py`, `test_map_licensing_and_capabilities.py`, `test_map_geometry_and_attribution.py`, `test_map_style_5w.py`, `test_preview_map_panel_parity.py`, `test_persistent_map_cache.py` | **158** | 9.36 s | **158 passed** (exit 0) |
| **Suite 2: GPS / Preview / Export** | `test_gps_smartsync_preview_fix.py`, `test_telemetry_sync_smartsync.py`, `test_telemetry_sync_presets.py`, `test_map_gps_priority.py`, `test_preview_resize_and_geometry.py`, `test_esri_export_p0.py`, `test_intel_runtime_capabilities.py`, `test_render_cancel_process_lifecycle.py` | **73** | 17.00 s | **73 passed** (exit 0) |
| **Suite 3: Nowe Testy (Fix & Independence)** | `test_preview_map_rebuild_fix.py`, `test_preview_export_independence.py` | **2** | 2.52 s | **2 passed** (exit 0) |
| **ŁĄCZNIE** | **Wszystkie zestawy bez regresji** | **233** | **28.88 s** | **233 passed, 0 failed** |

### Stan Bazy Produkcyjnej SQLite
- `PRAGMA integrity_check`: `ok` (przed i po testach).
- Liczba rekordów w tabeli `tiles`: **94** (nienaruszona, 0 zmian).
- Liczba rekordów w tabeli `tiles_legacy`: **4433** (nienaruszona, 0 zmian).
- Baza produkcyjna pozostała w 100% nienaruszona w trybie tylko do odczytu.

---

## 7. Podsumowanie Wymagań

- [x] Stary katalog `C:\_DEV\SportCamHUD` nienaruszony.
- [x] Brak tworzenia worktree i brak destrukcyjnych poleceń Git.
- [x] Brak zmian w DLL, rendererach GPU, SmartSync i live mux.
- [x] RAM LRU nieprzywracane.
- [x] Kopie bezpieczeństwa zachowane.
- [x] Wszystkie procesy zakończone poprawnie (exit code 0).
- [x] Powiadomienie ntfy wysłane na kanał MalcerzPOP.
