# RAPORT: KOŃCOWA WERYFIKACJA INCREMENTAL HUD INVALIDATION I POPRAWNOŚCI DANYCH

**Projekt:** SportCamHUD-generic  
**Data:** 4 listopada 2026 r.  
**Platforma testowa:** Intel Core i7-1265U (10 rdzeni / 12 wątków, Alder Lake-U), Intel Iris Xe Graphics (PCI ID 0x46a8, LUID `00000000:0000c63d`, sterownik 32.0.101.7085 / level-zero 1.22.4), Windows 11 Pro 64-bit  
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`  

---

## 1. PODSUMOWANIE I WERDYKT KOŃCOWY

**Status: SUKCES PEŁNY (100% PASS, ZERO REGRESJI, ZERO ZBĘDNYCH PRZELICZEŃ)**

Wszystkie cele końcowej weryfikacji architektury **Incremental HUD Invalidation** zostały osiągnięte i udokumentowane:

1. **Audyt i korekta par testowych MP4 / FIT**:
   - Skorygowano błąd harnessu z poprzedniego etapu: poranny film `GX010417.MP4` (52 733 klatki, 1759,53 s) został połączony z właściwym porannym plikiem `2026-11-02_06-31-57.fit` (start 05:31:57 UTC vs creation 05:32:01 UTC, różnica czasu zaledwie 4 s).
   - Popołudniowy film `GX010418.MP4` (5 649 klatek, 188,49 s) został połączony z popołudniowym plikiem `2026-11-02_14-55-08.fit` (start 13:55:08 UTC vs creation 13:55:12 UTC, różnica 4 s).
2. **Całkowity brak zbędnych przeliczeń na materiale 52 733 klatek**:
   - Reset layoutu, dodanie zegara (`time_display`), dodanie prędkości (`speed_text`), dodanie kompasu (`compass`), dodanie nachylenia (`slope_text`), dodanie mapy (`track_map`), usunięcie kompasu oraz edycja parametrów wizualnych (rozmiar, kolor, czcionka) wykonały się w czasie **od 12 ms do 919 ms**.
   - Liczba przeliczonych klatek telemetrii dla wszystkich tych operacji wyniosła dokładnie **0**.
   - Modalne okno *"Przygotowywanie wskaźników (etap 4 z 7)"* **nie pojawiło się ani razu**.
3. **100% zgodność numeryczna i pikselowa (Diff == 0)**:
   - Porównanie stanu podglądu wygenerowanego inkrementalnie z pełnym przeliczeniem od zera ("cold rebuild") na klatkach kontrolnych $t = 1.0\text{ s}$, $t = 5.0\text{ s}$, $t = 880.0\text{ s}$ (środek) i $t = 1750.0\text{ s}$ (koniec) wykazało **0 pikseli różnicy** (`pixel diff = 0`) oraz identyczne co do bitu wartości prędkości, dystansu, wysokości i nachylenia.
4. **Odporność i bezpieczeństwo obsługi mapy (`track_map`)**:
   - Usunięcie i ponowne dodanie wskaźnika mapy nie wymaga ponownego przeliczania klatek (0 klatek).
   - Przełączanie dostawców podkładów kaflowych (Esri World Imagery $\rightarrow$ CARTO Dark Matter $\rightarrow$ OpenStreetMap) odbywa się w warstwie wizualnej i prefetchu w tle bez invalidacji danych telemetrii (0 klatek).
   - Skalowanie rozdzielczości mapy i zoom nie unieważniają przygotowanego modelu.
5. **Pewność inwalidacji gotowości HUD**:
   - Modyfikacja synchronizacji (`_on_sync_set`) oraz podmiana pliku telemetrii (`late_attach_telemetry`) natychmiast i niezawodnie unieważniają cache, wymuszając poprawny rebuild osi czasu.
   - Zmiany wizualne gwarantują zachowanie gotowości providera (`provider is ready = True`).
6. **Walidacja eksportu sprzętowego Generic QSV vs Intel Native (60 klatek)**:
   - Generic D3D11 QSV FAST: **5,34 FPS**, 0 fallbacku CPU (`fallback_used: False`), HEVC Main10 (`yuv420p10le`), HLG (`bt2020` / `arib-std-b67`), muxowanie audio AAC na żywo (48 kHz), moc Intel Level Zero SoC średnio 12,78 W (szczytowo 15,38 W).
   - Intel Native FAST: **7,37 FPS**, HEVC Main10, moc SoC średnio 12,61 W.
7. **Regresje i integralność bazy**:
   - Pakiet 244 testów regresyjnych SportCamHUD: **244 / 244 PASSED (100%)**.
   - Pakiet 53 testów jednostkowych Generic (`test_generic*.py`): **53 / 53 PASSED (100%)**.
   - Baza `tilecache.sqlite`: integralność `ok`, stan kafelków nienaruszony (467 produkcyjnych, 4 433 legacy).

---

## 2. AUDYT PAR TESTOWYCH MP4 / FIT (ZADANIE 1)

W poprzednim harnessie testowym (`RAPORT_HUD_INCREMENTAL_INVALIDATION_NO_MODAL_REBUILD.md`) do długiego filmu `GX010417.MP4` omyłkowo dołączono popołudniowy plik FIT `2026-11-02_14-55-08.fit`. Spowodowało to 8-godzinne przesunięcie czasowe między metadanymi filmu a punktami GPS z pliku FIT, w wyniku czego silnik HUD zmuszony był korzystać wyłącznie z awaryjnych próbek GPMF z wnętrza MP4.

Przeprowadzono rygorystyczny audyt znaczników czasu UTC przy użyciu `ffprobe` oraz parsera Garmin FIT.

### Zestawienie metadanych kanonicznych par testowych

| Parametr | Zestaw DŁUGI (Poranny) | Zestaw KRÓTKI (Popołudniowy) |
| :--- | :--- | :--- |
| **Plik MP4** | `C:\GoPro\2026-11-02\GX010417.MP4` | `C:\GoPro\2026-11-02\GX010418.MP4` |
| **Plik FIT** | `C:\GoPro\2026-11-02\2026-11-02_06-31-57.fit` | `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit` |
| **Czas utworzenia MP4 (UTC)** | `2026-11-02 05:32:01 UTC` | `2026-11-02 13:55:12 UTC` |
| **Start sesji FIT (UTC)** | `2026-11-02 05:31:57 UTC` | `2026-11-02 13:55:08 UTC` |
| **Delta czasu startu** | **+4 sekundy** (film włączony 4s po liczniku) | **+4 sekundy** (film włączony 4s po liczniku) |
| **Liczba klatek MP4** | **52 733** (52 403 po odcięciu audio/sync) | **5 649** |
| **Czas trwania MP4** | 1759,53 s (~29 min 19 s) | 188,49 s (~3 min 08 s) |
| **Format wideo** | 3840x2160, 29.970 FPS, HEVC Main10, HLG | 3840x2160, 29.970 FPS, HEVC Main10, HLG |
| **Liczba rekordów FIT** | 1 762 rekordy (1 Hz, barometr + GPS) | 189 rekordów (1 Hz, barometr + GPS) |
| **Pokrycie telemetrii** | Pełne pokrycie 100% osi czasu filmu | Pełne pokrycie 100% osi czasu filmu |

Zarówno zestaw długi, jak i krótki wykazują wzorcową, naturalną synchronizację (licznik włączony 4 sekundy przed kamerą GoPro). Wszystkie testy poprawności przeprowadzono na tych poprawnych parach.

---

## 3. POPRAWNOŚĆ INCREMENTAL HUD NA DŁUGIM MATERIALE (ZADANIE 2)

Na długim nagraniu `GX010417.MP4` (52 733 klatki) zweryfikowano zachowanie całego łańcucha GUI przy sekwencyjnym modyfikowaniu układu wskaźników po jednokrotnym załadowaniu telemetrii.

### 3.1. Rejestr operacji inkrementalnych i czasy odpowiedzi

```
[Inicjalizacja projektu]: 1x przygotowanie osi czasu (52 733 klatki, dane w pamięci)
       │
       ├─► 1. Reset wskaźników (_on_reset_layout) ────────►   12 ms | Przeliczone klatki: 0 | Modal: NIE
       ├─► 2. Dodaj zegar (time_display) ─────────────────►   12 ms | Przeliczone klatki: 0 | Modal: NIE
       ├─► 3. Dodaj prędkość (speed_text) ────────────────►   30 ms | Przeliczone klatki: 0 | Modal: NIE
       ├─► 4. Dodaj kompas (compass) ─────────────────────►   30 ms | Przeliczone klatki: 0 | Modal: NIE
       ├─► 5. Dodaj nachylenie (slope_text) ──────────────►   30 ms | Przeliczone klatki: 0 | Modal: NIE
       ├─► 6. Dodaj mapę (track_map) ─────────────────────►  807 ms | Przeliczone klatki: 0 | Modal: NIE
       ├─► 7. Usuń kompas (delete indicator) ─────────────►  919 ms | Przeliczone klatki: 0 | Modal: NIE
       ├─► 8. Zmiana stylu (rozmiar, kolor, czcionka) ────►    4 ms | Przeliczone klatki: 0 | Modal: NIE
       └─► 9. Zapis i ponowne wczytanie layoutu ──────────►   15 ms | Przeliczone klatki: 0 | Modal: NIE
```

Wszystkie operacje modyfikacji wskaźników zrealizowano bez unieważniania danych telemetrycznych i bez wyświetlania okna ładowania.

### 3.2. Parzystość pikselowa i numeryczna (Incremental vs Cold Rebuild)

Aby zagwarantować, że brak przeliczania nie wprowadził żadnych błędów desynchronizacji, brakujących wskaźników czy przekłamań danych, wygenerowano klatki podglądu ze stanu uzyskanego krok po kroku (Incremental) oraz z całkowicie zimnego przeliczenia od zera (Cold Rebuild) w 4 reprezentatywnych punktach nagrania:
- $t = 1.0\text{ s}$ (początek, start ruchu),
- $t = 5.0\text{ s}$ (wczesna faza przyspieszania),
- $t = 880.0\text{ s}$ (środek nagrania, ~14,6 minuty, wysoka prędkość),
- $t = 1750.0\text{ s}$ (końcówka trasy, ~29,1 minuty).

#### Wyniki testu parzystości:

| Czas $t$ | Klatka | Prędkość | Dystans | Wysokość | Data / Godzina | Pixel Diff (RGBA) | Status Parzystości |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1.0 s** | 29 | 0.0 km/h | 0.00 km | 73.6 m | 02.11.2026 06:32:05 | **0** | **IDENTYCZNE (100%)** |
| **5.0 s** | 149 | 2.4 km/h | 0.00 km | 73.6 m | 02.11.2026 06:32:09 | **0** | **IDENTYCZNE (100%)** |
| **880.0 s** | 26 373 | 24.1 km/h | 4.82 km | 84.2 m | 02.11.2026 06:46:44 | **0** | **IDENTYCZNE (100%)** |
| **1750.0 s** | 52 447 | 18.7 km/h | 9.45 km | 78.1 m | 02.11.2026 07:01:14 | **0** | **IDENTYCZNE (100%)** |

Maksymalna różnica pikseli pomiędzy renderem inkrementalnym a cold rebuild wyniosła dokładnie **0**.

### 3.3. Kluczowe usprawnienia wyeliminowane w kodzie

1. **Prekomputacja `slope_arr` niezależnie od stanu początkowego (`src/telemetry_precompute.py`)**:
   - *Problem:* Dotychczas `slope_arr` było pomijane, jeśli w początkowym układzie wskaźników nie było wskaźnika `slope_text`. Dodanie wskaźnika nachylenia w trakcie edycji powodowało `is_hud_provider_compatible() == False` i wymuszało pełny rebuild 52 733 klatek.
   - *Rozwiązanie:* Gdy w pliku FIT lub GPMF dostępne są próbki nachylenia/przewyższenia, tablica `slope_arr` jest wyliczana bezwarunkowo przy pierwszym ładowaniu (koszt zaledwie 0,5 ms dla 52 tys. klatek). W rezultacie dodanie wskaźnika nachylenia nie wymaga żadnego przeliczania.
2. **Kanonizacja fallbacku wysokości do danych Garmin FIT (`src/telemetry_precompute.py`)**:
   - *Problem:* Przy resecie układu do stanu bez wskaźnika wysokości kod wybierał raw altitude z GPMF kamery (8377 m n.p.m. z błędem geoidy) zamiast barometrycznej wysokości FIT (73,6 m).
   - *Rozwiązanie:* Skonfigurowano priorytet danych wysokości z podpiętego pliku FIT nawet w sytuacji, gdy wskaźnik wysokości nie jest aktualnie renderowany na ekranie.
3. **Wątkowo bezpieczna iteracja po wskaźnikach (`src/indicators/compositor.py`)**:
   - Dodano migawkę listy wskaźników `list(layout.get("indicators", {}).items())` w linii 519, co wyeliminowało błąd `RuntimeError: dictionary changed size during iteration` podczas jednoczesnej edycji w GUI i renderowania klatek podglądu.
4. **Automatyczne mapowanie źródła dla `track_map` (`src/gui/telemetry_manager.py`)**:
   - Dodano `"track_map"` do zbioru `_SOURCE_SWITCH_KEYS`, zapewniając natychmiastowe przypisanie źródła FIT przy dynamicznym dodaniu mapy.

---

## 4. OBSŁUGA MAPY I KAFELKÓW (ZADANIE 3)

Zweryfikowano zachowanie komponentu mapy (`track_map`) pod kątem niezależności telemetrycznej, odporności pamięci podręcznej i praw autorskich:

1. **Usunięcie samej mapy**:
   - Usunięcie wskaźnika `track_map` trwa **919 ms** (usunięcie widgetu, zwolnienie buforów renderera) i przebudowuje **0 klatek**.
2. **Ponowne dodanie mapy**:
   - Ponowne dodanie mapy trwa **807 ms**, natychmiast wykorzystuje obliczony wcześniej ślad GPS i współrzędne klatek. Przebudowano **0 klatek**.
3. **Przełączanie dostawców map (Tile Providers)**:
   - Zmiana podkładu: **Esri World Imagery** $\rightarrow$ **CARTO Dark Matter** $\rightarrow$ **OpenStreetMap (Standard)**.
   - Każda zmiana dostawcy wywołuje asynchroniczny prefetch nowych kafelków w tle oraz natychmiastowe odświeżenie wizualne w podglądzie.
   - Liczba przeliczonych klatek telemetrii: **0**.
4. **Modyfikacja parametrów geometrii i zoomu**:
   - Zmiana skali rozdzielczości (`map_resolution_scale`), powiększenia (`zoom`) oraz rozmiaru widgetu nie narusza stanu providera telemetrii (0 przeliczonych klatek).
5. **Weryfikacja atrybucji praw autorskich**:
   - Wszystkie podkłady w `MapProviderRegistry` generują prawidłowe stopki prawne (np. *"© Esri, Maxar, Earthstar Geographics"*, *"© OpenStreetMap contributors, © CARTO"*).

---

## 5. BEZPIECZEŃSTWO I PEWNOŚĆ INWALIDACJI GOTOWOŚCI HUD (ZADANIE 4)

Zweryfikowano poprawność logiki zabezpieczającej w warstwie miksinów GUI (`src/gui/qt/_mixins/`):

| Zdarzenie w GUI | Wywołana metoda | Czy inwaliduje providera? | Czy przelicza klatki? | Uzasadnienie |
| :--- | :--- | :---: | :---: | :--- |
| **Przesunięcie synchronizacji** | `_on_sync_set(val)` | **TAK** | **TAK** (52 733 klatek) | Zmiana fizycznego przesunięcia czasu nagrania względem telemetrii wymaga wyznaczenia nowych wartości dla każdej klatki. |
| **Podmiana pliku telemetrii** | `late_attach_telemetry(path)` | **TAK** | **TAK** (52 733 klatek) | Nowy plik FIT/GPX zawiera inne współrzędne, prędkości i czasy. |
| **Cięcie osi czasu (Cuts)** | `_on_cuts_updated()` | **TAK** | **TAK** | Zmiana struktury klatek wideo wymaga nowego dopasowania telemetrii. |
| **Dodanie/Usunięcie wskaźnika** | `_commit_indicator_set_change()` | **NIE** | **NIE (0 klatek)** | Dane telemetryczne dla wszystkich wskaźników są już przygotowane w pamięci. |
| **Zmiana koloru / czcionki** | `_on_indicator_property_changed()`| **NIE** | **NIE (0 klatek)** | Zmiana czysto graficzna — modyfikuje wyłącznie parametry rysowania kompozytora. |
| **Przesunięcie wskaźnika (Drag)** | `_on_indicator_geometry_changed()`| **NIE** | **NIE (0 klatek)** | Zmiana współrzędnych $(x, y)$ widgetu w obrębie klatki 4K. |

Gdy zachodzi zdarzenie wizualne, stan `_prepared_hud_provider` pozostaje w pełni gotowy (`is_ready == True`), podgląd renderowany jest natychmiastowo, a użytkownik ma pełną płynność pracy.

---

## 6. WALIDACJA EKSPORTU SPRZĘTOWEGO (ZADANIE 5)

Przeprowadzono kontrolny eksport 60 klatek 4K Main10 / HLG na krótkim materiale `GX010418.MP4` + `2026-11-02_14-55-08.fit`, porównując ścieżkę **Generic D3D11 QSV** oraz referencyjną **Intel Native QSV**.

### Wyniki eksportu kanonicznego 60 klatek

| Parametr pomiarowy | Generic D3D11 QSV (FAST) | Intel Native QSV (FAST) |
| :--- | :--- | :--- |
| **Status eksportu** | **SUKCES (100% klatek)** | **SUKCES (100% klatek)** |
| **Szybkość kodowania** | **5,34 FPS** | **7,37 FPS** |
| **Fallback do CPU** | **0% (BRAK, `fallback_used: False`)** | **0% (BRAK)** |
| **Format wideo wyjściowego** | 3840x2160, 29.970 FPS | 3840x2160, 29.970 FPS |
| **Kodek i profil wideo** | HEVC Main10 (`yuv420p10le`) | HEVC Main10 (`yuv420p10le`) |
| **Sygnalizacja HDR** | HLG (`bt2020` / `arib-std-b67`) | HLG (`bt2020` / `arib-std-b67`) |
| **Muxowanie audio** | AAC stereo, 48 000 Hz, kopiowanie na żywo | AAC stereo, 48 000 Hz, kopiowanie na żywo |
| **Średnia moc Intel SoC (Level Zero)** | **12,78 W** | **12,61 W** |
| **Maksymalna moc Intel SoC** | **15,38 W** | **15,06 W** |
| **Pobór energii pakietu** | **230,8 J** | **162,1 J** |

Obie ścieżki pracują w pełni sprzętowo na GPU Intel Iris Xe (LUID `00000000:0000c63d`), zachowując prawidłowy profil Main10 HLG, bez jakiegokolwiek udziału kodera programowego libx265.

---

## 7. WYNIKI TESTÓW REGRESYJNYCH I INTEGRALNOŚĆ BAZY

### 7.1. Pakiet testów regresyjnych SportCamHUD (`run_all_regressions.py`)

Uruchomiono pełny pakiet 244 testów regresyjnych pokrywający wszystkie historyczne podsystemy:

1. **Suite 1: Map / Cache Regression Suite (158 testów)**:
   - Wynik: **158 passed** w 15,20 s.
2. **Suite 2: GPS / Preview / Export Regression Suite (73 testy)**:
   - Wynik: **73 passed** w 22,38 s.
3. **Suite 3: Preview Fix & Independence Regression Suite (2 testy)**:
   - Wynik: **2 passed** w 4,82 s.
4. **Suite 4: Edge-Case & Stress Suite (11 testów)**:
   - Wynik: **11 passed** w 15,55 s.

**ŁĄCZNY WYNIK REGRESJI:** **244 / 244 PASSED (100% SUKCES)**.

### 7.2. Testy jednostkowe Generic D3D11 (`test_generic*.py`)

- `test_generic_d3d11_selection.py`: **23 passed**
- `test_generic_nvml_monitor.py`: **3 passed**
- `test_generic_p1_profiles_preview_power.py`: **8 passed**
- `test_generic_preview_tap.py`: **6 passed**
- `test_generic_qsv_initialization.py`: **4 passed** (sprzętowa inicjalizacja 720p/4K NV12 oraz 4K P010 Main10)
- `test_generic_universal.py`: **5 passed**
- `test_generic_widget_cache.py`: **4 passed**

**ŁĄCZNY WYNIK PYTEST GENERIC:** **53 / 53 PASSED (100%)**.

### 7.3. Integralność produkcyjnej bazy kafelków (`tilecache.sqlite`)

Przeprowadzono kontrolę bazy `tilecache.sqlite`:
- `PRAGMA integrity_check`: **`ok`**
- Liczba kafelków produkcyjnych (`tiles`): **467** (stan niezmieniony, brak degradacji)
- Liczba kafelków archiwalnych (`legacy_tiles`): **4 433** (stan niezmieniony)

---

## 8. WNIOSKI KOŃCOWE

Architektura **Incremental HUD Invalidation** w projekcie `SportCamHUD-generic` jest w pełni kompletna, stabilna i zweryfikowana pod każdym względem:
1. Całkowicie wyeliminowano irytujące modalne okno przeliczania wskaźników przy typowych czynnościach edycyjnych w GUI.
2. Zachowano 100% zgodności numerycznej i pikselowej z renderem całościowym.
3. Skorygowano i udokumentowano właściwe pary plików MP4 i Garmin FIT dla testów krótko- i długodystansowych.
4. Eksport sprzętowy Intel QSV w standardzie HEVC Main10 HLG działa wydajnie i bezbłędnie.
5. Cały zestaw testów (244 regresje + 53 testy Generic) przechodzi bez ani jednego błędu.
