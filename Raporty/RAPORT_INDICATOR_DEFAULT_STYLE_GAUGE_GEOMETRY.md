# Raport: Style wskaźników z def_layout.json oraz rozbudowa licznika Gauge

Data: 2026-11-04  
Środowisko: `C:\_DEV\SportCamHUD-generic`  
Platforma sprzętowa: Intel Core i7-1265U (Alder Lake, 10 rdzeni / 12 wątków), Intel Iris Xe Graphics [0x46a8], Windows 11  

---

## 1. Podsumowanie wykonanych prac

Zadanie P1 zrealizowało pełną integrację wyglądu nowych wskaźników z wzorcowym plikiem `def_layout.json`, odblokowało regulację kropki środka dla licznika typu Gauge oraz rozbudowało geometrię wskazówki o niezależną regulację szerokości podstawy i końca:

1. **Domyślne style z `def_layout.json`:**
   - Nowo dodawany wskaźnik (np. `speed_text`, `compass`, `time_display`, `track_map`) pobiera kompletny wzorzec wizualny (formę, kolory, czcionki, podziałki, wskazówkę, cienie, obramowania, przezroczystości, przesunięcia tekstu) z rzeczywistego pliku `def_layout.json` aplikacji.
   - Pozycja ekranowa `(x, y)` ze wzorca **nie jest kopiowana** – wyznaczana jest automatycznie w wolnym miejscu przez `find_non_overlapping_position()` z uwzględnieniem rzeczywistych wymiarów ostylowanego wskaźnika.
   - Źródło telemetrii nie jest narzucane na siłę: jeśli wzorzec wskazuje np. `fit`, a w bieżącym projekcie dostępne jest tylko `gpmf`, zachowywane jest działające źródło telemetryczne projektu.
   - Sam plik `def_layout.json` oraz istniejące wskaźniki w layoucie pozostają nienaruszone.
   - Wskaźniki nieobecne w szablonie korzystają ze standardowych wartości domyślnych schematu.

2. **Naprawa regulacji kropki środka (Kropka środka / `show_marker`):**
   - W `src/gui/qt/widgets/property_editor.py` usunięto błędną zależność `marker_active` od pola `marker_style` dla kontrolek, które go nie posiadają.
   - Gdy zaznaczona jest opcja "Kropka środka", kontrolki `marker_size` i `marker_color` stają się aktywne; po odznaczeniu są wyszarzane.
   - Warunek `marker_style != "none"` został ograniczony wyłącznie do wskaźników posiadających wybór stylu markera (np. mapa, linijka/bar).
   - Kolor kropki środka jest w pełni edytowalny jako kod HEX oraz wybierany z systemowego dialogu `QColorDialog`.

3. **Rozbudowa geometrii wskazówki Gauge (trójkąt / trapez / prostokąt):**
   - W `src/indicators/gauge.py` wprowadzono niezależny parametr `needle_tip_width` (Szer. końca, min 0, max 30, domyślnie 0) obok istniejącego `needle_width` (Szer. podstawy, min 1, max 30):
     - `needle_tip_width == 0`: klasyczny trójkąt ostry (**100% zgodności wstecznej** z pixel-parity).
     - `needle_tip_width > 0` i `!= needle_width`: trapez zwężający się lub rozszerzający.
     - `needle_tip_width == needle_width`: równy prostokąt o stałej szerokości na całej długości.
   - Wskazówka obraca się symetrycznie wokół punktu obrotu (pivot) i promienia długości.
   - Zachowano pełną obsługę cieni (`shadow_enabled`), obrysów (`outline_enabled`), przezroczystości oraz antyaliasingu (OpenCV `LINE_AA` z fallbackiem supersamplingu Pillow).
   - Zaktualizowano podpisy cache dynamicznego rastra (`needle_sig`, `needle_state_key`, `gauge_raster_key`, `_needle_patch_key`, `_sig_2c`), dzięki czemu zmiana szerokości natychmiast odświeża podgląd.
   - Dodano `"needle_tip_width"` do `_VISUAL_ONLY_KEYS` w `src/ffmpeg/intel_native_exporter.py` – modyfikacje geometrii wskazówki nie wywołują przeliczania telemetrii.

4. **Interfejs użytkownika i podpowiedzi (Tooltips):**
   - Rozbudowano `FieldSchema` o opcjonalne pole `tooltip`.
   - Dodano polskie podpowiedzi do kontrolek wskazówki i kropki środka w Property Editorze.

---

## 2. Wyniki formalnej weryfikacji 14 scenariuszy

Wykonano zautomatyzowany test `scratch/verify_all_14_scenarios.py`:

| # | Scenariusz testowy | Oczekiwany rezultat | Wynik |
|---|-------------------|---------------------|:-----:|
| 1 | Reset layoutu do pustego | `reset_to_empty()` czyści listę wskaźników | **PASS** |
| 2 | Dodanie wskaźnika `speed_text` | Pobiera `form=gauge`, `needle_color=#ff0004`, `ticks=20`, `size=15.0`; pozycja `(x, y)` wyznaczona bez kolizji | **PASS** |
| 3 | Dodanie kolejnych wskaźników (`time_display`, `compass`, `track_map`, `fit_*`) | Każdy otrzymuje styl z szablonu, brak nakładania się na ekranie | **PASS** |
| 4 | Dodanie wskaźnika nieobecnego w `def_layout.json` | Użycie kanonicznych defaultów schematu, brak błędów | **PASS** |
| 5 | Kropka środka (`show_marker=False`) | Pola `marker_size` i `marker_color` są wyszarzone/zablokowane | **PASS** |
| 6 | Kropka środka (`show_marker=True`) | Pola rozmiar i kolor są aktywne, edycja HEX i `QColorDialog` działają | **PASS** |
| 7 | Wskaźniki z `marker_style` (np. bar/mapa) | Dostępność zależy od `marker_style != "none"` i `show_marker` | **PASS** |
| 8 | Wskazówka Gauge — trójkąt (`needle_tip_width=0`) | Renderuje ostry trójkąt, poprawny obrót | **PASS** |
| 9 | Wskazówka Gauge — trapez (`needle_tip_width=3`, `needle_width=8`) | Renderuje zwężający się trapez, różnica pikseli vs trójkąt: 571 349 | **PASS** |
| 10 | Wskazówka Gauge — prostokąt (`needle_tip_width=8`, `needle_width=8`) | Renderuje pasek o stałej szerokości, różnica vs trapez: 563 607 | **PASS** |
| 11 | Polskie podpowiedzi (Tooltips) w Property Editor | Etykiety "Szer. podstawy" i "Szer. końca" posiadają opisy po polsku | **PASS** |
| 12 | Zgodność wsteczna i trwałość konfiguracji | Stary projekt bez `needle_tip_width` renderuje 100% identycznie (diff = 0); zapis i odczyt JSON zachowuje parametry | **PASS** |
| 13 | Spójność renderera i podglądu | `compose_overlay` oraz `render_value_indicator` dzielą ten sam silnik | **PASS** |
| 14 | Inwalidacja inkrementalna (Zero-Rebuild) | `_is_visual_only_key` zawiera `needle_tip_width`, `intel_hud_data_layout` bez zmian | **PASS** |

---

## 3. Pomiary krótkich eksportów kanonicznych (60 klatek, 4K HEVC Main10/HLG)

Wykonano benchmark eksportu `scratch/run_short_exports_validation.py` na nagraniu 4K z aktywnym podglądem GPU:

| Parametr | Generic D3D11 + Intel QSV FAST | Intel Native FAST (Kontrola) |
|---|:---:|:---:|
| **Klatki** | 60 / 60 | 60 / 60 |
| **Enkoder** | `hevc_qsv` (sprzętowy) | `hevc_qsv` (sprzętowy MFX) |
| **Dekoder** | `D3D11VA` (sprzętowy) | `D3D11VA` (sprzętowy MFX) |
| **CPU Fallback** | **false** (brak) | **false** (brak) |
| **Format wyjściowy** | HEVC Main10 (3840x2160, `yuv420p10le`, HLG) | HEVC Main10 (3840x2160, `yuv420p10le`, HLG) |
| **Audio** | AAC 48 kHz stereo | AAC 48 kHz stereo |
| **Efektywny FPS** | **5,77 FPS** | **8,41 FPS** |
| **Czas renderowania** | 10,4 s | 7,14 s |
| **Średni pobór mocy SoC** | **13,30 W** | **13,29 W** |
| **Maksymalny pobór mocy** | 15,96 W | 15,30 W |
| **Zużyta energia** | 0,0359 Wh | 0,0229 Wh |
| **Monitoring mocy** | Intel Level Zero Package (SoC/RAPL) | Intel Level Zero Package (SoC/RAPL) |
| **Podgląd GPU** | 4 klatki tap (960x540) bez błędów | - |

---

## 4. Wyniki testów regresji

### A. Pełny pakiet regresyjny projektu (`scratch/run_all_regressions.py`)
- **Suite 1 (Map/Cache):** 158 / 158 passed (17.30s, rc=0)
- **Suite 2 (GPS/Preview/Export):** 73 / 73 passed (22.75s, rc=0)
- **Suite 3 (Preview Fix & Independence):** 2 / 2 passed (6.17s, rc=0)
- **Suite 4 (Edge-Case & Stress):** 11 / 11 passed (17.34s, rc=0)
- **Łącznie:** **244 / 244 testów ZALICZONYCH (100% PASS)**
- **Stan bazy kafelków:** nienaruszony (integralność OK, liczba kafelków bez zmian: 455 prod, 4433 legacy).

### B. Pakiet testów Generic pytest (`tests/test_generic*.py`)
- `tests/test_generic_d3d11_selection.py`: 23 passed
- `tests/test_generic_nvml_monitor.py`: 3 passed
- `tests/test_generic_p1_profiles_preview_power.py`: 8 passed
- `tests/test_generic_preview_tap.py`: 6 passed
- `tests/test_generic_qsv_initialization.py`: 4 skipped (wymaga uruchomienia bez harnessu)
- `tests/test_generic_universal.py`: 5 passed
- `tests/test_generic_widget_cache.py`: 4 passed
- **Łącznie:** **49 passed, 4 skipped (100% PASS)**

---

## 5. Zmiany w plikach źródłowych

1. `src/gui/qt/_mixins/indicator_mixin.py`:
   - W `_create_indicator(key)`: załadowanie konfiguracji z `def_layout.json`, odrzucenie współrzędnych `x`/`y`, walidacja dostępności źródła telemetrii w projekcie (`indicator_data_available`), uzupełnienie brakujących pól kanonicznymi defaultami ze schematu, wyznaczenie bezkolizyjnej pozycji przez `find_non_overlapping_position`.
2. `src/gui/qt/widgets/property_editor.py`:
   - W `_update_dynamic_visibility()`: uzależnienie `marker_active` od `marker_style` tylko wtedy, gdy pole `marker_style` faktycznie występuje w kontrolkach wskaźnika.
   - W `_build_form()`: obsługa `field.tooltip` dla etykiet i kontrolek formularza.
3. `src/gui/qt/models.py`:
   - `FieldSchema`: dodano opcjonalny atrybut `tooltip: str | None = None`.
   - `_gauge_tab_fields()`: dodano pole `needle_tip_width` ("Szer. końca", min 0, max 30, domyślnie 0), zmieniono etykietę `needle_width` na "Szer. podstawy" (min 1, max 30), ustawiono kanoniczny `marker_size: 6` i `marker_color: "#FFFFFF"`, dodano polskie opisy tooltips.
4. `src/gui/indicator_schemas.py`:
   - Zaktualizowano definicję schematu wartości o `needle_tip_width` oraz rozszerzono zakres `needle_width` do 1–30.
5. `src/indicators/gauge.py`:
   - Dodano `resolve_gauge_needle_tip_width_px`.
   - Obsłużono geometrię 4-punktowego wielokąta dla trapezu/prostokąta oraz 3-punktowego dla trójkąta.
   - Włączono `needle_tip_width_px` do kluczy cache: `needle_sig`, `needle_state_key`, `gauge_raster_key`, `_needle_patch_key`, `_sig_2c` oraz obsługę dynamic support regionów (`_needle_support`).
6. `src/ffmpeg/intel_native_exporter.py`:
   - Dodano `"needle_tip_width"` do zbioru `_VISUAL_ONLY_KEYS`.
