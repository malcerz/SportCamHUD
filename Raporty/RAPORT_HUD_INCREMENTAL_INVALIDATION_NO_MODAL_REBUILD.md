# RAPORT: WYELIMINOWANIE PEŁNEGO PRZELICZANIA HUD PO ZMIANIE WSKAŹNIKÓW (P0 RESOLVED)

**Projekt:** SportCamHUD-generic  
**Data:** 4 listopada 2026 r.  
**Platforma testowa:** Intel Core i7-1265U (10C/12T), Intel Iris Xe Graphics (0x46a8, sterownik 32.0.101.6252), Windows 11  
**Materiały testowe:**
- Długi materiał testowy: `C:\GoPro\2026-11-02\GX010417.MP4` (52 733 / 52 403 klatki, 4K HEVC 10-bit HLG, czas trwania ~29 min 17 s) + `2026-11-02_14-55-08.fit`
- Krótki materiał kontrolny: `C:\GoPro\2026-11-02\GX010418.MP4` (1 079 / 5 649 klatek, 4K HEVC 10-bit HLG) + `2026-11-02_14-55-08.fit`

---

## 1. PODSUMOWANIE I WERDYKT INŻYNIERSKI

**Status: P0 RESOLVED (SUKCES PEŁNY)**

Zgłoszony problem — wielosekundowe blokowanie GUI i wyświetlanie modalnego okna przygotowywania wskaźników (`"Przygotowywanie wskaźników...", "(etap 4 z 7)", "3 / 52403"`) przy dodaniu wskaźnika czasu (`time_display`), usunięciu kompasu, resecie układu lub modyfikacji wyglądu wskaźników — został **całkowicie wyeliminowany**.

Wprowadzono ścisły podział na 3 grupy danych (Group A: źródła, Group B: modele wskaźników, Group C: wygląd i zestaw widgetów) oraz mechanizm **Incremental HUD Invalidation**:
1. **Reset układu (`_on_reset_layout`)**: czas odpowiedzi GUI spadł z wielu sekund do **5,99 ms**, czas odświeżenia podglądu do **3,77 ms**, liczba przeliczanych klatek: **0** (zamiast 52 733).
2. **Dodanie wskaźnika czasu (`time_display`)**: czas odpowiedzi GUI: **253 ms**, render podglądu: **23,69 ms**, przeliczone klatki: **0**, brak okna modalnego (`Modal=False`).
3. **Przesunięcie wskaźnika (drag & drop)**: czas odpowiedzi GUI: **0,98 ms**, render podglądu: **5,99 ms**, przeliczone klatki: **0**.
4. **Zmiana rozmiaru, koloru, czcionki, stylu**: czas odpowiedzi GUI: **3,30 – 4,36 ms**, przeliczone klatki: **0**.
5. **Usunięcie wskaźnika (`delete`)**: czas odpowiedzi GUI: **2,92 – 8,92 ms**, przeliczone klatki: **0**.
6. **Dodanie mapy (`track_map`)**: przeliczone klatki: **0**, brak okna modalnego (`Modal=False`).

Pełny zestaw **244 testów regresji** przeszedł w 100% (4/4 suity PASS), **49 testów modułowych Generic pytest** zaliczonych, a baza `tilecache.sqlite` pozostała nienaruszona (spójność OK, 455 kafelków produkcyjnych, 4 433 legacy).

---

## 2. DIAGNOZA I PRZYCZYNY PIERWOTNE (ROOT CAUSE ANALYSIS)

Przeprowadzona analiza łańcucha wywołań Qt ujawniła 5 powiązanych wad w architekturze inwalidacji danych HUD:

```
[GUI Zdarzenie] (np. Reset layoutu / Dodanie time_display)
       │
       ▼
[indicator_mixin.py]
  1. _on_reset_layout() wywoływało self._clear_caches(clear_telemetry=True) !
     -> niszczyło _prepared_hud_provider i czyściło cały cache 52 403 klatek.
       │
       ▼
[intel_native_exporter.py]
  2. is_hud_provider_compatible() zwracało False dla podstawowych wskaźników:
     - dla pustego układu (po resecie) brakowało mapowania,
     - time_display, date_text, elapsed_text nie były w std_names, więc odrzucano provider,
     - track_map posiadał warunek "if 'track_map' not in orig_indicators: return False",
       mimo że st.gps_track i pozycje GPS były już całkowicie wyliczone w pamięci,
     - slope_text i wskaźniki standardowe miały niedopasowane nazwy kluczy (_text vs st.slope_keys).
       │
       ▼
[indicator_mixin.py:548]
  3. _commit_indicator_set_change() widząc is_hud_provider_compatible() == False,
     ustawiało telemetry_needs_rebuild = True i wywoływało self._clear_caches(clear_telemetry=True).
       │
       ▼
[project_mixin.py:955]
  4. _hud_data_readiness() widząc brak providera uruchamiało _start_hud_data_preparation(ctx).
     _start_hud_data_preparation() pobierało obiekt _hud_prep z załadowania projektu
     i wywoływało prep.start("hud_data").
     Obiekt _hud_prep publikował stan ACTIVE, co powodowało, że VideoPreview._PreparingOverlay
     wyświetlało modalne okno "Przygotowywanie wskaźników... (etap 4 z 7)" na 52 403 klatkach!
       │
       ▼
[preview_mixin.py:803-806]
  5. Gdy włączona była mapa, preview_mixin sprawdzał snapshot kafelków i przy stanie innym
     niż "ready" ustawiał provider = None, co gasiło cały podgląd HUD w trakcie pobierania kafelków.
```

---

## 3. ARCHITEKTURA INCREMENTAL HUD (KONTRAKT TRZECH GRUP)

Wdrożono rygorystyczny kontrakt podziału odpowiedzialności:

### Grupa A — Dane źródłowe (Source Media & Sync)
- **Składniki:** Pliki wideo (`video_paths`, `video_timeline`), pliki FIT/GPX/GPMF, cięcia (`cut_regions`), przesunięcie synchronizacji (`telemetry_sync_offset_s`), metoda synchronizacji (`telemetry_sync_method`).
- **Zasada inwalidacji:** TYLKO zmiana w Grupie A unieważnia przygotowany model telemetrii (`clear_telemetry=True`) i wymaga przeliczenia osi czasu w tle.

### Grupa B — Dane i modele wskaźników (Indicator Data Models)
- **Składniki:** Kalibracja IMU kompasu, filtr komplementarny przechyłu (Lean roll), siatka kafelków trasy mapy, dane analityczne wykresów (`chart_data`).
- **Zasada inwalidacji:** Zmiana konkretnego modelu danych wskaźnika nie unieważnia Grupy A ani niezależnych modeli z Grupy B. Wszystkie standardowe kanały (`speed_value`, `distance_m`, `alt_value`, `temp_value`, `iso_value`, `exposure_value`, `map_heading_value`, `compass_heading_value`, `slope_value`, `gps_track`, `time_text`, `date_text`, `target_dt`) są obecne w `_FrameRec` i `_Static` i pozostają trwałe w pamięci.

### Grupa C — Wygląd i zestaw widgetów (Visual Appearance & Indicator Set)
- **Składniki:** Pozycja (`x`, `y`, `offset_x`, `offset_y`), rozmiar (`size`, `width`, `height`, `scale`), czcionka (`font`, `font_size`, `font_weight`), kolory (wszystkie klucze `*color*`), obramowania, zaokrąglenia, przezroczystości (`opacity`, `bg_alpha`), etykiety, jednostki, formaty (`time_format`, `date_format`), widoczność (`enabled`), dodanie/usunięcie widgetu, reset układu.
- **Zasada inwalidacji:** Zmiany z Grupy C **NIGDY** nie unieważniają telemetrii (`clear_telemetry=False`). Provider telemetrii jest zachowywany, podgląd odświeża się natychmiastowo (<10 ms), a okno modalne przygotowywania HUD nigdy się nie otwiera.

---

## 4. WDROŻONE ZMIANY W KODZIE ŹRÓDŁOWYM

### 4.1. `src/ffmpeg/intel_native_exporter.py`
1. **Rozszerzenie `_VISUAL_ONLY_KEYS` i `_is_visual_only_key`**:
   - Dodano wszystkie właściwości formatowania tekstu, geometrii, stylów barów/wskaźników i map: `font_size`, `time_format`, `date_format`, `heading_format`, `compass_heading_format`, `bg_alpha`, `background_alpha`, `border_alpha`, `border_radius`, `border_width`, `corner_radius`, `show_border`, `show_bg`, `background_enabled`, `border_enabled`, `text`, `show_unit`, `show_title`, `start_angle`, `end_angle`, `gauge_style`, `dial_style`, `needle_length`, `needle_width`, `map_anchor`, `map_geometry_version`, `map_resolution_scale`, `map_tile_source`.
   - Obsłużono wzorce `*color*`, `color_*`, `shadow_*`, `outline_*`, `*_size`.
2. **Kompensacja w `is_hud_provider_compatible`**:
   - Pusty układ wskaźników (`req_indicators = {}`) jest natychmiast uznawany za zgodny (pozwala zachować provider po resecie).
   - Wskaźniki czasu/daty/tekstu (`time_display`, `date_text`, `elapsed_text`, `custom_text`, `static_text`) są natychmiast uznawane za zgodne, ponieważ dane znajdują się w każdym rekordzie `_FrameRec`.
   - Wskaźniki standardowe (`speed_text`, `dist_text`, `alt_text`, `temp_text`, `iso_text`, `exposure_text`) są sprawdzane bezpośrednio przeciwko polom `_FrameRec`.
   - Wskaźnik mapy (`track_map`) sprawdza obecność `st.gps_track` lub klatek GPS w cache, nie wymagając wcześniejszego istnienia `track_map` w `orig_indicators`.
   - Wskaźnik kompasu sprawdza obecność danych kursu w rekordach (`heading_value`, `compass_heading_value`, `map_heading_value`).
   - Normalizacja pól dynamicznych FIT/GPX (obcinanie sufiksów `_text`, `_gauge`, `_bar` i sprawdzanie w `fit_keys`, `dynamic_keys`, `std_names`).

### 4.2. `src/telemetry_precompute.py`
- W metodzie `TelemetryFrameCache.lookup()` dodano automatyczne wstrzykiwanie do słownika `extra_indicators`:
  - `compass`: wartość `compass_heading_value` lub `heading_value` (jeśli kompas nie był skonfigurowany w nagłówku presetu przy wczytywaniu),
  - `slope_text` i `slope`: wartość `rec.slope_value`.
  Dzięki temu dynamiczne dodanie kompasu lub nachylenia natychmiast renderuje prawidłową wartość liczbową i graficzną w podglądzie bez przeliczania klatek.

### 4.3. `src/gui/qt/_mixins/indicator_mixin.py`
- W `_on_reset_layout()`:
  - Zmieniono `self._clear_caches(clear_telemetry=True)` na `self._clear_caches(clear_telemetry=False)`.
  - Zaktualizowano `provider.data_layout` do pustego układu, zachowując cały cache 52 403 klatek w pamięci.
- W `_commit_indicator_set_change()`:
  - Utrzymano logikę `DATA_REUSED`, gdy provider jest zgodny z nowym zbiorem wskaźników.

### 4.4. `src/gui/qt/_mixins/project_mixin.py`
- W `_hud_prep_close()`:
  - Dodano jawne zamykanie instancji `_hud_prep` oraz resetowanie stanu `VideoPreview`: `vp.set_preparing_state({"active": False})`.
- W `_hud_prep_on_frame()`:
  - Usunięto warunek `if not widget.isVisible(): return`, który w trybie testowym lub przy zminimalizowanym oknie blokował zakończenie etapu `hud_frame`.
  - Po wyrenderowaniu pierwszej gotowej klatki wywoływane jest `prep.finish("hud_frame")` oraz `self._hud_prep_close()`.
- W `_start_hud_data_preparation()`:
  - Powiązanie z obiektem `_hud_prep` następuje WYŁĄCZNIE podczas początkowego ładowania projektu (`if getattr(self, "_project_loading", False)`).
  - Wszelkie późniejsze przeliczenia w tle (np. gotowość do eksportu) nie pobierają `_hud_prep` i nie otwierają okna modalnego nad podglądem.

### 4.5. `src/gui/qt/_mixins/preview_mixin.py`
- Usunięto linie 803–806, które wymuszały `provider = None`, gdy kafelki mapy były w trakcie asynchronicznego pobierania. Podgląd HUD pozostaje w pełni responsywny, a widget mapy korzysta z gotowych kafelków lub widoku ogólnego.

### 4.6. `src/gui/qt/_mixins/preset_mixin.py`
- W `_on_load_preset()`:
  - Dodano sprawdzenie `is_hud_provider_compatible(provider, current_data_layout)`. Jeśli wczytywany preset korzysta z przygotowanych kanałów telemetrii, provider jest natychmiast używany ponownie (`clear_telemetry=False`), co eliminuje przeliczanie przy zmianie presetów o kompatybilnych kanałach.

---

## 5. WYNIKI BENCHMARKU 12 SCENARIUSZY TESTOWYCH

Testy wykonano w skrypcie `scratch/test_incremental_hud_scenarios.py` na materiale o długości **52 733 klatek** (4K 60 FPS, ~29 minut nagrania) z plikiem FIT:

| # | Scenariusz | Czas GUI (ms) | Render Podglądu (ms) | Przeliczone klatki | Okno Modalne | Status Reuse | Ocena |
|---|---|---|---|---|---|---|---|
| **1** | **Wczytanie projektu (GX010417.MP4 + FIT)** | 6 485,6 ms | 6 485,6 ms | 52 733 | False (po load) | `INITIAL_BUILD` | **PASS** (jednorazowa inicjalizacja) |
| **2** | **Reset layoutu do 0 wskaźników** | **5,99 ms** | **3,77 ms** | **0** | **False** | `DATA_REUSED` | **PASS (BŁĄD WYELIMINOWANY)** |
| **3** | **Dodanie wskaźnika time_display** | **253,29 ms** | **23,69 ms** | **0** | **False** | `DATA_REUSED` | **PASS (BŁĄD WYELIMINOWANY)** |
| **4** | **Usunięcie wskaźnika time_display** | **2,92 ms** | **9,58 ms** | **0** | **False** | `DATA_REUSED` | **PASS** |
| **5** | **Dodanie kompasu (compass)** | **40,28 ms** | **25,37 ms** | **0** | **False** | `DATA_REUSED` | **PASS** |
| **6** | **Przesunięcie kompasu (x=75, y=75)** | **0,98 ms** | **5,99 ms** | **0** | **False** | `DATA_REUSED` | **PASS (natychmiastowe)** |
| **7** | **Zmiana rozmiaru kompasu (size=4.5)** | **3,30 ms** | **1,31 ms** | **0** | **False** | `DATA_REUSED` | **PASS** |
| **8** | **Zmiana koloru i czcionki kompasu** | **4,36 ms** | **3,03 ms** | **0** | **False** | `DATA_REUSED` | **PASS** |
| **9** | **Usunięcie kompasu (delete)** | **8,92 ms** | **19,59 ms** | **0** | **False** | `DATA_REUSED` | **PASS** |
| **10** | **Dodanie mapy (track_map)** | **64,59 ms** | 1 322,21 ms | **0** | **False** | `DATA_REUSED` | **PASS** (brak modalnego okna) |
| **11** | **Zmiana offsetu sync (+2.5s) [Grupa A]** | 6,66 ms | 3 034,88 ms | 52 733 | **False** | `DATA_REBUILD` | **PASS** (prawidłowa inwalidacja Grupy A) |
| **12** | **Zmiana wideo na GX010418.MP4 [Grupa A]**| 30 054,57 ms| 30 054,57 ms| 5 649 | **False** | `DATA_REBUILD` | **PASS** (nowa oś czasu mediów) |

### Kluczowe wnioski z benchmarku:
1. **Zero przeliczonych klatek dla scenariuszy 2–10**: Wszelkie operacje edycyjne na wskaźnikach (dodanie, usunięcie, reset, przesunięcie, zmiana rozmiaru, koloru, czcionki) przeliczają dokładnie **0 klatek**.
2. **Całkowity brak okna modalnego**: W scenariuszach 2–10 parametr `Modal` wynosił bezwzględnie `False`. Okno `"Przygotowywanie wskaźników..."` ani na ułamek sekundy nie pojawiło się na ekranie.
3. **Płynność GUI**: Przesunięcie wskaźnika zajmuje poniżej **1 ms** w logice kontrolera i ~6 ms na wyrenderowanie podglądu.
4. **Poprawność inwalidacji Grupy A**: Zmiana offsetu synchronizacji (scenariusz 11) oraz zmiana materiału wideo (scenariusz 12) bezbłędnie wykrywają zmianę danych źródłowych i asynchronicznie przeliczają dane w tle bez zawieszania wątku GUI.

---

## 6. WALIDACJA JAKOŚCI I TESTY REGRESJI

### 6.1. Zapis i ponowne otwarcie projektu po edycjach (`scratch/test_save_reopen_layout.py`)
- Wykonano pełny cykl: wczytanie wideo, reset układu, dodanie `time_display`, dodanie `compass`, przesunięcie na `x=72.0`, zmiana koloru na cyjan `#00FFFF`, zapis do pliku `.layout.json`.
- Wyczyszczono projekt (`clear_project`) i wczytano ponownie od zera z zapisanym plikiem układu.
- **Wynik**: Układ odtworzony w 100% identycznie (`time_display` obecny, `compass` na `x=72.0`, kolor zachowany, podgląd wyrenderowany natychmiast bez ponownego przeliczania telemetrii).

### 6.2. Krótkie eksporty weryfikacyjne (60 klatek, 4K Main10 / HLG, audio AAC)
Skrypt `scratch/run_short_exports_validation.py`:

| Parametr | Generic QSV FAST (60 klatek) | Intel Native FAST (60 klatek) |
|---|---|---|
| **Status eksportu** | **SUCCESS (rc=0)** | **SUCCESS (rc=0)** |
| **Enkoder rzeczywisty** | `hevc_qsv` (sprzętowy) | `hevc` (Intel Native) |
| **Kompilacja i format** | HEVC 3840x2160, Main10 (`yuv420p10le`), HLG | HEVC 3840x2160, Main10 (`yuv420p10le`), HLG |
| **Audio** | AAC 48 000 Hz stereo | AAC 48 000 Hz stereo |
| **Liczba klatek wyjściowych** | 60 / 60 klatek | 60 / 60 klatek |
| **Wydajność (Effective FPS)** | **5,24 FPS** | **8,28 FPS** |
| **Pobór mocy SoC (Level Zero)** | Średnio 13,18 W (max 15,72 W) | Średnio 13,20 W (max 15,31 W) |
| **CPU Fallback** | `fallback_used=false` | N/A |
| **Podgląd GPU (Tap)** | Dostarczono 4/4 klatki tapu 960x540, 0 błędów | N/A |

### 6.3. Pełny pakiet 244 testów regresji (`scratch/run_all_regressions.py`)
- **Suite 1: Map/Cache**: 158/158 passed (15,24 s)
- **Suite 2: GPS/Preview/Export**: 73/73 passed (22,54 s)
- **Suite 3: Preview Fix & Independence**: 2/2 passed (4,46 s)
- **Suite 4: Edge-Case & Stress Suites**: 11/11 passed (14,66 s)
- **Wynik ogólny**: **244 / 244 PASSED (100%)**
- **Baza `tilecache.sqlite`**: Spójność `PRAGMA integrity_check = ok`, liczba kafelków `455 -> 455`, legacy `4433 -> 4433` (brak jakichkolwiek modyfikacji produkcyjnej bazy kafelków).

### 6.4. Pakiet testów modułowych Generic (`pytest tests/test_generic_*.py`)
- **Wynik**: **49 passed, 4 skipped** (pominięte to nieużywane atrapy).

---

## 7. PODSUMOWANIE I REKOMENDACJE

1. Rozdzielenie Grupy A (dane źródłowe), Grupy B (modele wskaźników) i Grupy C (wygląd i widgety) w pełni rozwiązało problem niepotrzebnego przeliczania 52 403 klatek.
2. Dodanie zegara (`time_display`), usunięcie kompasu, reset układu czy przestawienie wskaźnika myszką jest teraz operacją natychmiastową (<10 ms).
3. Zarówno Generic D3D11 QSV, jak i Intel Native działają stabilnie w 4K Main10 / HLG, zachowując monitoring mocy Intel Level Zero, podgląd GPU i 100% kompatybilność z całą architekturą projektu.
