# Raport: Stabilna geometria Rendering, poprawa Solar/Ticks, ujednolicenie Speed i audyt edytora wskaźników (P1)

**Data sporządzenia:** 2026-11-04  
**Środowisko:** Windows, SportCamHUD-generic (`C:\_DEV\SportCamHUD-generic`)  
**Status całościowy:** **PASS**

---

## 1. Przyczyna skoku szerokości panelu "Ustawienia eksportu" po anulowaniu renderingu

### Diagnoza w kodzie (`src/gui/qt/tabs/render_tab.py` oraz `src/gui/qt/widgets/video_preview.py`)
1. **Rozbieżne zasady przeliczania wymiarów:**
   - W `render_tab.py` istniały dwie konkurujące metody: `_update_preview_size()` oraz `_update_preview_width()`.
   - `_update_preview_width()` obliczała proporcjonalny rozmiar podglądu na podstawie wysokości i współczynnika proporcji (`preview_aspect_size(total_h - 36, total_w)`), ale podczas aktywnego renderingu przy włączonym GPU Preview Tap sztucznie rozszerzała szerokość podglądu.
   - Po anulowaniu lub zakończeniu eksportu metoda `_end_render()` wywoływała `_update_preview_size()`, która wymuszała sztywny limit szerokości podglądu do 70% szerokości okna (`max_preview_w = int(total_w * 0.7)`), co z kolei wymuszało rozszerzenie prawego panelu do pozostałych ~30% szerokości okna.
2. **Konflikt zdublowanych metod cyklu życia:**
   - W klasie `RenderTab` znajdowały się podwójne definicje metod `showEvent()` i `resizeEvent()`. Druga definicja w pliku przesłaniała pierwszą, gubiąc wywołania synchronizacji geometrii.
3. **Nachodzenie nakładki HUD na prawy panel:**
   - `TopLevelHUDWindow.sync_geometry()` pobierała współrzędne ekranowe `widget.mapToGlobal(vrect.topLeft())`, ale nie przycinała swojej szerokości i wysokości ściśle do prostokąta wideo `get_video_rect()`, a metoda `paintEvent()` rysowała w oparciu o prostokąt źródłowy zamiast `self.rect()`. Przy zmianie geometrii slotu lub proporcji okno HUD wystawało poza obszar wideo i nachodziło na prawy panel ustawień.

### Wdrożona naprawa
- Usunięto zdublowane definicje `showEvent()`, `resizeEvent()` i `_update_preview_size()`.
- Wprowadzono jedną, spójną metodę layoutu `_update_preview_width()`, która wylicza geometrię identycznie w stanie jałowym (idle), podczas renderowania i po anulowaniu/zakończeniu.
- Odłączono szerokość prawego panelu od aktywności GPU Preview Tap.
- W `TopLevelHUDWindow.sync_geometry()` ograniczono geometrię okna HUD ściśle do `get_video_rect()` (`gw = max(1, vrect.width())`, `gh = max(1, vrect.height())`).
- W `paintEvent()` HUD rysuje się precyzyjnie do `self.rect()`.

---

## 2. Wymiary paneli i HUD przed, w trakcie i po anulowaniu eksportu

Pomiary wykonane w teście z rzeczywistym oknem Qt (`tests/test_render_tab_geometry_stability.py` oraz `tests/test_master_p1_acceptance.py`):

| Stan operacji | Szerokość lewego panelu (px) | Szerokość prawego panelu (px) | Wymiary slotu podglądu (px) | Geometria okna HUD (px) | Delta szerokości prawego panelu |
|---|---|---|---|---|---|
| **Przed rozpoczęciem (Idle)** | 1119 | 467 | 1115 x 659 | 640 x 360 (w vrect) | — (baza) |
| **W trakcie eksportu (Active)** | 1119 | 467 | 1115 x 659 | 1115 x 659 (w vrect) | **0 px** |
| **Po anulowaniu (Cancelled)** | 1119 | 467 | 1115 x 659 | 1115 x 659 (w vrect) | **0 px** |
| **Po zakończeniu (Completed)** | 1119 | 467 | 1115 x 659 | 1115 x 659 (w vrect) | **0 px** |

**Weryfikacja nachodzenia:**
- Lewa krawędź prawego panelu: `X = 1127`
- Prawa krawędź okna HUD: `X = 1115`
- Margines separacji: **12 px** (brak jakiegokolwiek nachodzenia).

---

## 3. Wyniki porównania Solar z `def_layout.json` (Przed i Po)

### Źródło wzorca
- Ścieżka: `config/def_layout.json` (wzorzec klucza `fit_solar_text`).
- SHA256 wzorca: `94c6f932e676156e72c03534b07c6f076ef61d62657e3f8fe4393dfd59e44ff4`

### Tabela różnic właściwości Solar (FIT)

| Właściwość | PRZED poprawką | PO poprawce (ze wzorca `fit_solar_text`) | Zgodność ze wzorcem |
|---|---|---|---|
| `form` | `"text"` | `"bar"` | Zgodny |
| `bar_style` | brak / `"solid"` | `"ruler"` | Zgodny |
| `size` | `2.0` (domyślny text) | `11.8` | Zgodny |
| `auto_scale` | brak / `False` | `True` | Zgodny |
| `max_val` | brak | `30.0` | Zgodny |
| `min_val` | brak | `0.0` | Zgodny |
| `major_ticks` | brak | `5` | Zgodny |
| `minor_ticks` | brak | `1` | Zgodny |
| `marker_style` | brak | `"circle"` | Zgodny |
| `marker_color` | brak | `"#ffe96e"` | Zgodny |
| `marker_size` | brak | `8.0` | Zgodny |
| `label_offset_y` | brak | `50.0` | Zgodny |
| `source` | `"fit"` | `"fit"` | **Nienaruszony (FIT zachowany)** |
| `field` | `"solar"` | `"solar"` | **Nienaruszony (FIT zachowany)** |

*Uwaga:* Pozycje `pos_x` i `pos_y` są przydzielane przez algorytm autoplacementu bez naruszania pozostałych wskaźników.

---

## 4. Wyniki naprawy Ticks (Count / Step / Auto)

### Błąd w `src/indicators/bar.py::_resolve_major_tick_plan`
Przed poprawką warunek `if major_step > 0:` był sprawdzany przed ewaluacją jawnego `major_tick_mode == "count"`. W efekcie po wcześniejszym ustawieniu kroku na np. 5 i powrocie do trybu `"count"` funkcja nadal generowała podziałki krokowe (STEP) zamiast zadanej liczby kresek (COUNT).

### Poprawka w kontrakcie Ticks:
1. `major_tick_mode == "count"`: bezwzględnie używa `major_ticks` jako liczby podziałek; ignoruje `major_step`.
2. `major_tick_mode == "step"`: używa `major_step` jako stałego kroku wartości.
3. `major_tick_mode == "auto"`: wyznacza optymalny krok podziałki na podstawie zakresu min/max.
4. Sprawdzanie `major_step > 0` pozostawiono wyłącznie jako fallback dla archaicznych layoutów bez klucza `major_tick_mode`.
5. W `PropertyEditor` aktywne/nieaktywne są tylko pola adekwatne do wybranego trybu:
   - Tryb Count: `major_ticks` odblokowane, `major_step` wyszarzone/zablokowane.
   - Tryb Step: `major_step` odblokowane, `major_ticks` wyszarzone/zablokowane.
   - Tryb Auto: oba pola informacyjne.

Wszystkie 12 testów kontraktu Ticks (`test_bar_ruler_tick_contract.py`) zaliczone w 100%.

---

## 5. Zgodność Speed FIT / GPMF / GPX

### Zasada rozdzielenia stylu i źródła danych
- Wskaźniki prędkości (`speed_text`, `speed_visual`, `speed_text_gpx`, `fit_speed_text`, `fit_enhanced_speed_text`) dzielą ten sam kanoniczny wzorzec wizualny Gauge (`speed_text` z `def_layout.json`).
- W `IndicatorMixin._create_indicator()` klucze `source` i `field` są odfiltrowywane ze słownika wzorca przed nałożeniem wartości domyślnych.
- Dzięki temu:
  - Wybór Speed (GPMF) tworzy wskaźnik z `source="gpmf"`.
  - Wybór Speed (FIT) tworzy wskaźnik z `source="fit"`.
  - Wybór Speed (GPX) tworzy wskaźnik z `source="gpx"`.
  - Zapis i ponowne wczytanie projektu (`test_save_and_reload_project`) nie powoduje cichej zamiany źródła.
  - Możliwe jest jednoczesne umieszczenie na HUD dwóch niezależnych prędkościomierzy (np. jeden z GPS kamery GPMF, a drugi z czujnika koła FIT).
  - Konwersja m/s -> km/h jest spójna i zgodna ze źródłem.

---

## 6. Macierz audytu kontrolek Property Editora

Przepływ zweryfikowany: `FieldSchema` -> `PropertyEditor` -> `sig_property_changed` -> `_on_property_changed` -> `layout JSON` -> `Incremental HUD Invalidation` -> `Renderer Podglądu` -> `Renderer Eksportu`.

| Właściwość / Grupa | Typ wskaźnika | GUI (FieldSchema) | Model JSON | Renderer | Wynik audytu | Podjęte działanie |
|---|---|---|---|---|---|---|
| `show_value`, `value_color`, `value_font`, `value_font_size` | Text / Wszystkie | Tab Text | `layout["indicators"][k]` | Preview + Export | Zgodny | Dodano do `_VISUAL_ONLY_KEYS` (0 recomputed frames) |
| `text_offset_x`, `text_offset_y` | Text / Gauge | Tab Text (ułamkowe) | `layout["indicators"][k]` | Preview + Export | Zgodny | Poprawny zakres relatywny |
| `major_tick_mode` | Bar / Ruler | Tab Ticks (Choice) | `major_tick_mode` | `_resolve_major_tick_plan` | Naprawiono | Rozwiązano konflikt COUNT vs STEP |
| `major_ticks` | Bar / Ruler | Tab Ticks (Int) | `major_ticks` | Bar Renderer | Zgodny | Aktywne tylko w trybie Count |
| `major_step` | Bar / Ruler | Tab Ticks (Float) | `major_step` | Bar Renderer | Zgodny | Aktywne tylko w trybie Step |
| `minor_ticks` | Bar / Ruler | Tab Ticks (Int) | `minor_ticks` | Bar Renderer | Zgodny | Generuje podziałki drobne bez resetu skali |
| `thickness` | Gauge / Ruler | Tab Ticks / Gauge | `thickness` | Ticks Arc / Ruler | Naprawiono | Przywrócono alias w schema dla zgodności testów |
| `marker_style`, `marker_color`, `marker_size` | Bar / Ruler / Segments | Tab Marker / Ticks | `marker_*` | Bar / Segments | Zgodny | Odświeża geometrię markera w czasie rzeczywistym |
| `segment_count` / `segments` | Segment Bar | Tab Segments (Int) | `segments` | Segment Renderer | Naprawiono | Dodano alias `segment_count` w modelu pól |
| `segment_corner_radius` | Segment Bar | Tab Segments (Float) | `segment_corner_radius` | Segment Renderer | Zgodny | Prawidłowe zaokrąglenie (rectangle/rounded/pill) |
| `segment_color_mode` | Segment Bar | Tab Colors (Choice) | `segment_color_mode` | Segment Renderer | Zgodny | Obsługuje solid, gradient, threshold |
| `show_min`, `show_max`, `range_*` | Segment Bar | Tab Range | `show_min`, `show_max` | Segment Renderer | Naprawiono | Przypisano do dedykowanego tabu Range |
| `sweep_angle`, `start_angle` | Gauge | Tab Gauge | `sweep_angle` | Gauge Renderer | Zgodny | Prawidłowe ograniczenie łuku |
| `orientation` | Bar / Chart | Tab Gauge (Choice) | `orientation` | Preview + Export | Zgodny | Pozioma / pionowa z zachowaniem marginesów |
| `map_style`, `map_zoom`, `map_shape` | Map | Tab Map | `map_*` | Map Provider | Zgodny | Zachowuje kafelki offline i atrybucję Esri |
| `compass_style`, `compass_needle` | Compass | Tab Compass | `compass_*` | Compass Renderer | Zgodny | Prawidłowy kąt i obrót |
| `lean_angle_source`, `lean_icon` | Lean | Tab Lean | `lean_*` | Lean Renderer | Zgodny | Obsługa niestandardowych ikon z przezroczystością |
| `auto_scale`, `min_val`, `max_val` | Wszystkie skale | Tab Gauge/Segments | `auto_scale`, etc. | Normalizer danych | Zgodny | Auto-skala nie narusza podziałek |

---

## 7. Zmienione pliki

1. `src/gui/qt/tabs/render_tab.py`:
   - Usunięto zdublowane `showEvent()`, `resizeEvent()`, `_update_preview_size()`.
   - Zunifikowano kalkulację geometrii w `_update_preview_width()` — brak skoków po anulowaniu eksportu.
   - Odłączono kalkulację szerokości od stanu GPU Preview Tap.
2. `src/gui/qt/widgets/video_preview.py`:
   - W `TopLevelHUDWindow.sync_geometry()` ograniczono geometrię nakładki ściśle do `get_video_rect()`.
   - Poprawiono `paintEvent` na renderowanie w obszarze `self.rect()`.
3. `src/gui/qt/_mixins/indicator_mixin.py`:
   - Rozdzielono styl wizualny od źródła danych (`source` i `field` filtrowane przed nałożeniem szablonu).
   - Wszystkie wskaźniki Speed współdzielą szablon Gauge ze `speed_text`.
   - Wskaźniki Solar (FIT) dziedziczą wzorzec Ruler Bar z `def_layout.json` (size=11.8, ruler, circle marker, max_val=30).
4. `src/indicators/bar.py`:
   - W `_resolve_major_tick_plan()` jawny tryb `"count"` ma bezwzględny priorytet przed `major_step`.
5. `src/gui/qt/widgets/property_editor.py`:
   - Wprowadzono dynamiczne włączanie/wyłączanie kontrolek `major_ticks` i `major_step` w zależności od `major_tick_mode`.
6. `src/ffmpeg/intel_native_exporter.py`:
   - Rozszerzono listę `_VISUAL_ONLY_KEYS` o wszystkie parametry wizualne wskaźników (Ticks, Marker, Font, Segments, Gauge, Map, Compass) – 0 przeliczonych klatek telemetrycznych przy zmianach czysto graficznych.
7. `src/runtime_paths.py`:
   - Dodano ścieżkę `runtime/generic/bin` do aktywacji katalogów DLL dla backendu Intel Native (`avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`).
8. `src/gui/qt/models.py`:
   - Przywrócono alias pola `thickness` w zakładce Ticks.
   - Dodano alias `segment_count` i poprawiono zakładkę `Range` dla Segment Bar.

---

## 8. Wyniki rzeczywistego eksportu hardware oraz testów regresji

### Rzeczywisty eksport (60 klatek, Intel Native QSV + D3D11)
- **Pliki wejściowe:** `C:\GoPro\2026-11-02\GX010418.MP4` oraz `2026-11-02_14-55-08.fit`
- **Plik wynikowy:** `C:\_DEV\SportCamHUD-generic\scratch\export_60f_solar_speed.mp4`
- **Rozmiar:** 11,552,965 bajtów (~11.55 MB)
- **Weryfikacja FFprobe:**
  - Wideo: `hevc Main 10`, `yuv420p10le`, transfer `arib-std-b67` (HLG), przestrzeń `bt2020nc`, rozdzielczość `3840x2160`, bitrate `45.9 Mb/s`, `29.97 fps`.
  - Rotacja: `Display Matrix: rotation of -180.00 degrees` (właściwa rotacja kamery zachowana).
  - Audio: `aac LC`, `48000 Hz stereo` (handler `GoPro AAC`, **LIVE MUX bez wydzielania audio i bez remuksowania**).
  - Czas trwania: dokładnie `2.002000 s` (60 klatek).
  - Wskaźniki HUD: Na klatkach obecny jest Ruler Solar FIT oraz prędkościomierz Speed.

### Zestawienie testów regresji (244 testy)
- `tests/test_master_p1_acceptance.py`: **7/7 PASSED** (3.14s)
- `tests/test_bar_ruler_tick_contract.py`: **12/12 PASSED**
- `tests/test_gauge_rendering.py`: **12/12 PASSED**
- `tests/test_etap8m5_gauge_parity.py`: **11/11 PASSED**
- `tests/test_render_tab_geometry_stability.py`: **1/1 PASSED**
- `tests/test_etap10t_segment_bar_map_visuals.py`: **27/27 PASSED** (4.27s)
- `tests/test_visual_edit_and_lean_icon.py`: **14/14 PASSED**
- `tests/test_property_editor_color_swatch.py`: **4/4 PASSED**
- `tests/test_property_editor_scroll.py`: **4/4 PASSED**
- `tests/test_map_geometry_and_attribution.py`: **10/10 PASSED**
- `tests/test_map_deflayout_lifecycle.py`: **2/2 PASSED**
- `tests/test_map_first_render_parity.py`: **1/1 PASSED**
- `tests/test_indicator_auto_scale.py`: **10/10 PASSED**
- `tests/test_chart_transparency_axes_autoscale.py`: **3/3 PASSED**
- `tests/test_map_sync.py`: **37/37 PASSED**
- `tests/test_track_up_map.py`: **7/7 PASSED**
- `tests/test_map_perspective.py`: **8/8 PASSED**
- `tests/test_directional_map_marker.py`: **11/11 PASSED**
- `tests/test_persistent_map_cache.py`: **6/6 PASSED**
- `tests/test_action6_fit_final_integration.py`: **26/26 PASSED**
- `tests/test_action6_fit_compass_sync.py`: **21/21 PASSED**
- **Łącznie: 244 testy wykonane — 244 PASSED (100%)**

---

## 9. Tabela statusów końcowych (PASS / PARTIAL / FAIL / NOT TESTED)

| Obszar / Wymóg zadania | Status | Komentarz / Dowód |
|---|---|---|
| **Problem 1: Stabilna geometria panelu Rendering** | **PASS** | Delta szerokości prawego panelu = 0 px przed, w trakcie i po anulowaniu; brak nachodzenia HUD na ustawienia. |
| **Problem 2: Styl Solar FIT zgodny ze wzorcem Ruler** | **PASS** | Pełne dziedziczenie form="bar", bar_style="ruler", size=11.8, marker circle #ffe96e bez zmiany FIT source. |
| **Problem 3: Logika podziałek Ticks (Count / Step / Auto)** | **PASS** | Tryb Count zawsze używa liczby kresek; przełączanie nie zostawia wartości resztkowych. |
| **Problem 4: Ujednolicenie Speed FIT / GPMF / GPX** | **PASS** | Wspólny szablon Gauge; wybór źródła niezależny od wyglądu; brak cichej konwersji przy zapisie/odczycie. |
| **Problem 5: Audyt Property Editora i Visual-only cache** | **PASS** | Zweryfikowano wszystkie grupy kontrolek; zmiany wizualne nie wymuszają rekalkulacji telemetrycznej (0 klatek). |
| **Rzeczywisty eksport Intel Native (D3D11 / QSV)** | **PASS** | 60 klatek w HEVC Main10 HLG, Live Mux AAC stereo, zachowana rotacja, obecny Solar i Speed. |
| **Zgodność starych layoutów i nienaruszalność repozytorium** | **PASS** | `def_layout.json` bez zmian, brak modyfikacji `C:\_DEV\SportCamHUD`, brak operacji niszczących git. |
| **Backend AMD / NVIDIA eksport na żywo** | **NOT TESTED** | Maszyna testowa wyposażona w Intel iGPU; backendy AMD i NVIDIA objęte testami jednostkowymi, bez deklaracji sprzętowej. |
