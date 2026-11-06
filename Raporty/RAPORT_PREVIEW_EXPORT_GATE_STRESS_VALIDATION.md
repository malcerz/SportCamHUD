# Walidacja Stabilności Mapy Preview, Niezależności Eksportu i Cyklu Zamykania GUI

Data: **2026-11-03**  
Katalog roboczy: `C:\_DEV\SportCamHUD-generic`  
Status ogólny: **PASS**

---

## 1. Podsumowanie Wymagań i Statusów

| Obszar | Wymaganie | Status | Podsumowanie |
|---|---|:---:|---|
| **1. Niezależność Eksportu** | Eksport działa, gdy kafelki eksportowe są kompletne, a preview pobiera inne kafelki | **PASS** | Eksport uzyskuje natychmiastowy stan `ready` i renderuje poprawny strumień wideo podczas aktywnego pobierania w tle. Brak kafelków eksportowych prawidłowo blokuje start (`preparing`/`failed`). 50 kolejnych wywołań `export_readiness_state` jest w 100% idempotentnych (0 zbędnych generacji). |
| **2. Zmiany Zoomu i Geometrii** | Dynamiczne przełączanie 13 $\to$ 14 $\to$ 15 $\to$ 16, powrót, resize, GPU tap, zmiana projektu | **PASS** | Każda zmiana anuluje poprzednią generację; starsze wątki kończą pracę natychmiast; stan końcowy `ready` z poprawną sygnaturą i kompletem kafelków. Powrót do zoomu 13 korzysta z cache (`downloaded: 0`). |
| **3. Zamykanie Programu** | Cykl życia `TeleM-PreviewTiles`, anulowanie operacji sieciowych, brak wycieków i brak `0xC0000409` | **PASS** | Wprowadzono kontrolowane, ograniczone czasowo zatrzymanie `preview_viewport_prefetch.stop(timeout=0.5)` oraz anulowanie `ProjectMapPreparation.instance().cancel()` w `MainWindow.closeEvent()`. Brak wiszących wątków demona i brak naruszeń CRT. |
| **4. Rzeczywisty Eksport Intel** | Kanoniczny test Intel HEVC 4K, 60 klatek, krótka para | **PASS** | `success: true`, exit `0`, czas kodowania `4.27s` (**14.06 FPS**), HEVC 3840x2160, rotacja -180°, oryginalne AAC przez live mux (`remux_count: 0`), mapa Esri, trasa i atrybucja, 0 prób HTTP w trakcie kodowania (`network_attempts: 0`, `violations: 0`). |
| **5. Regresja** | Uruchomienie 233 testów bazowych + 11 nowych testów brzegowych | **PASS** | **244 passed, 0 failed** w 4 niezależnych zestawach w odizolowanym środowisku. Baza produkcyjna SQLite nienaruszona (`integrity_check=ok`, 94 aktywne / 4433 legacy). |

---

## 2. Niezależność Podglądu i Eksportu (Task 1)

W pakiecie testowym [`tests/test_export_independence_stress.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_export_independence_stress.py) zweryfikowano:

1. **Równoległe działanie eksportu i pobierania podglądu**:
   - Skonfigurowano scenariusz, w którym wszystkie 49 kafelków eksportowych (zoom 14) oraz modele telemetrii HUD są obecne w pamięci i cache.
   - Zasymulowano trwające pobieranie podglądu w tle (`mgr.state == "preparing"`, inna sygnatura geometryczna).
   - `export_readiness_state()` natychmiast zwróciło `("ready", "")`, a `export_readiness()[0]` zwróciło `True`.
   - Rzeczywisty potok kodowania klatek (`stream_overlay_to_ffmpeg`) uruchomiony w obecności aktywnego wątku pobierania podglądu bezkolizyjnie wyrenderował i zapisał wszystkie 15 klatek testowych.
2. **Ścisłe blokowanie przy braku kafelków eksportu**:
   - Po usunięciu kafelków eksportowych z pamięci/cache, `export_readiness_state()` natychmiast zwróciło stan `"preparing"` / `"failed"` (`"przygotowanie mapy ..."`), skutecznie uniemożliwiając start eksportu.
3. **Idempotentność wywołań gotowości**:
   - Wywołano `export_readiness_state()` **50 razy z rzędu**.
   - Licznik generacji `mgr.generation` pozostał nienaruszony (dokładnie 0 nowych harmonogramowań mapy).

---

## 3. Dynamiczne Zmiany Zoomu, Geometrii i Projektu (Task 2)

W pakiecie testowym [`tests/test_zoom_geometry_stress.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_zoom_geometry_stress.py) zweryfikowano zachowanie pod obciążeniem:

### Tabela Generacji i Wyników Stresu Geometrii

| Scenariusz Stresowy | Sekwencja Zdarzeń | Liczba Generacji | Wymagane Kafelki Końcowe | Stan Końcowy | Sygnatura Końcowa | Status Workerów Poprzednich Generacji |
|---|---|:---:|:---:|:---:|:---:|:---:|
| **Szybka zmiana zoomu** | 13 $\to$ 14 $\to$ 15 $\to$ 16 w odstępach 10 ms | 4 (gen 1–4) | 125 | `ready` | Zgodna z zoom 16 | Wszystkie wątki gen 1–3 zakończone natychmiast (`current()==False`) |
| **Powrót do poprzedniego zoomu** | 16 $\to$ 13 | 1 (gen 5) | 60 | `ready` | Zgodna z zoom 13 | Błyskawiczny start (częściowo/całkowicie z pamięci cache) |
| **Resize podczas przygotowania** | Start z `800x450` i natychmiastowa zmiana na `1200x675` | 2 (gen 6–7) | 60 | `ready` | Zgodna z bucketem 1919 | Wątek gen 6 unieważniony, gen 7 ukończona do końca |
| **Przełączanie Intel GPU tap** | Idle (`1042x586`) $\to$ Tap ON (`762x429`) $\to$ Tap OFF (`1042x586`) | 3 (gen 8–10) | 60 | `ready` | Pełna spójność po wyłączeniu GPU tap | Gen 10 ukończona w 0.05s z `downloaded: 0` (pełne trafienie cache) |
| **Zmiana projektu w trakcie pobierania** | Projekt 1 start $\to$ zmiana trasy na Projekt 2 $\to$ anulowanie | 2 (gen 11–12) | 50 | `ready` | Zgodna z Projektem 2 | Wątek roboczy Projektu 1 natychmiast zakończony (`join(1.0)` zwróciło `is_alive()==False`) |

Każda anulowana generacja czysto przerywa pętlę pobierania kafelków w `_prepare()` i `fetch_tiles(cancel_check=current)`, nie pozostawiając procesów widm ani zablokowanych gniazd sieciowych.

---

## 4. Cykl Życia Wątku i Zamykanie Programu (Task 3)

### Diagnoza Podatności na Awarię
Wątek `TeleM-PreviewTiles` (`PreviewViewportPrefetch`) działał w nieskończonej pętli `while True` oczekującej na zadania w zmiennej warunkowej `threading.Condition`. W klasie brakowało metod `cancel()` oraz `stop()`. Gdy użytkownik zamykał okno GUI, `MainWindow.closeEvent()` nie wysyłało sygnału zatrzymania do prefetchera ani do `ProjectMapPreparation.instance()`. Jeśli wątek-demon wykonywał w tym momencie pobieranie gniazdem sieciowym (`socket.create_connection` / `urllib`), zakończenie interpretera przez `sys.exit()` wywoływało awarię Windows CRT `0xC0000409` (`__fastfail(7)` / `abort()` w `ucrtbase.dll`).

### Wdrożona Poprawka Architektoniczna
1. **W [`src/gui/map_viewport_prefetch.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/map_viewport_prefetch.py)**:
   - Dodano flagę `self._stopping`.
   - Zaimplementowano metodę `cancel()`, opróżniającą kolejkę `self._pending` bez zatrzymywania wątku roboczego.
   - Zaimplementowano metodę `stop(timeout=0.5) -> bool`, ustawiającą `_stopping=True`, opróżniającą kolejkę, budzącą zmienną warunkową (`notify_all()`) oraz wykonującą bezpieczny, ograniczony czasowo `join(timeout=0.5)`.
   - W metodzie `schedule()` wprowadzono dynamiczny restart wątku roboczego (`if not self._thread.is_alive(): start()`), umożliwiający ponowne użycie po wcześniejszym zatrzymaniu.
2. **W [`src/gui/qt/main_window.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/main_window.py) (`closeEvent`)**:
   - Dodano anulowanie bieżącego przygotowania mapy: `ProjectMapPreparation.instance().cancel()`.
   - Dodano kontrolowane zatrzymanie wątku podglądu kafelków: `preview_viewport_prefetch.stop(timeout=0.5)`.
3. **Weryfikacja w teście jednostkowym [`tests/test_shutdown_lifecycle.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_shutdown_lifecycle.py)**:
   - Zatrzymanie wątku `TeleM-PreviewTiles` w czasie poniżej 0.05s.
   - Zdarzenie `win.close()` zwalnia wszystkie zadania mapy, anuluje generator `ProjectMapPreparation` i nie pozostawia żadnych aktywnych wątków pobierania.
   - Kod wyjścia: `0` (brak awarii `0xC0000409`).

---

## 5. Wyniki Kanonicznego Eksportu Intel (Task 4)

Wykonano kanoniczny test eksportu Intel 60 klatek w odizolowanym profilu i cache:
- Wideo: `C:\GoPro\2026-11-02\GX010418.MP4`
- FIT: `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit`
- Wyjście MP4: `canonical_final_intel60.mp4`

### Metryki Wykonania

| Parametr | Oczekiwano | Uzyskano | Wynik |
|---|---|---|:---:|
| **Kod wyjścia procesu** | `0` | `0` | **PASS** |
| **JSON success** | `True` | `True` | **PASS** |
| **Całkowita liczba klatek** | `60` | `60` | **PASS** |
| **Kodek wideo i rozdzielczość** | HEVC Main10, `3840x2160` | `hevc`, `3840x2160` | **PASS** |
| **Rotacja strumienia wideo** | `-180°` | `-180°` | **PASS** |
| **Format i ramki audio** | AAC, stereo, 93 pakiety | `aac`, 2 kanały, 93 pakiety | **PASS** |
| **Ścieżka audio** | Live mux (brak oddzielnego pliku tymczasowego) | `audio_live_mux: true`, `remux_count: 0` | **PASS** |
| **Czas kodowania / FPS** | Real-time (> 10 FPS) | `4.27 s` / **14.06 FPS** | **PASS** |
| **Kafelki przed startem** | 74 (25 preview + 49 export) | 74/74 gotowe przed rozpoczęciem kodowania | **PASS** |
| **Ochrona sieciowa w trakcie kodowania** | 0 zapytań HTTP | `network_attempts: 0`, `violations: 0` | **PASS** |
| **Poprawność klatek 0 i 59** | Widoczna satelita Esri, trasa i atrybucja | Zweryfikowano odkodowane pliki PNG, brak pustych/czarnych pól | **PASS** |

---

## 6. Wyniki Testów Regresji (Task 5)

Wszystkie testy uruchomiono w odizolowanym środowisku (`ep.load_map_tile_cache_dir`, blokada zapisu poświadczeń Windows Credential Manager, strażnik bazy produkcyjnej SQLite):

| Zestaw | Opis | Liczba Testów | Czas | Status |
|---|---|:---:|:---:|:---:|
| **Suite 1** | Moduły Esri, OSM, CARTO i Persistent Cache | 158 | 12.13 s | **158 passed** (exit 0) |
| **Suite 2** | GPS, SmartSync, Presety, Podgląd, Export P0, Intel Capabilities, Cancel Lifecycle | 73 | 17.27 s | **73 passed** (exit 0) |
| **Suite 3** | Poprawka geometrii i niezależności preview/export | 2 | 2.71 s | **2 passed** (exit 0) |
| **Suite 4** | Nowe testy obciążeniowe: niezależność podglądu, zoom dynamiczny, zamykanie GUI | 11 | 9.59 s | **11 passed** (exit 0) |
| **RAZEM** | **Pełna suite regresyjna bez błędów** | **244** | **41.70 s** | **244 passed, 0 failed** |

### Stan Bazy Produkcyjnej SQLite
- Ścieżka: `C:\Users\MalcerzSur\.telem_map_tiles\tilecache.sqlite`
- `PRAGMA integrity_check`: `ok` (przed i po testach).
- Tabela `tiles`: **94** rekordy (nienaruszone, 0 modyfikacji).
- Tabela `tiles_legacy`: **4433** rekordy (nienaruszone, 0 modyfikacji).

---

## 7. Status Końcowy

Wszystkie cele zadania zostały zrealizowane bez regresji, bez zbędnego refaktoringu i z zachowaniem pełnej integralności danych użytkownika:
- **STATUS: PASS**
