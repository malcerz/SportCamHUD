# Raport z wdrożenia poprawek: Wskaźnik Lean (własna ikona) oraz eliminacja zbędnego przeliczania HUD po zmianach wizualnych

---

### 1. Zmodyfikowane pliki

1. **`src/gui/qt/models.py`**
   - W `lean_indicator_fields()` zmieniono etykietę pierwszej opcji pola „Grafika” z `"Rower (ikona)"` na `"Ikona"`: `choices=[("bike", "Ikona"), ("beam", "Belka"), ("none", "Brak")]`.

2. **`src/indicators/lean.py`**
   - Rozszerzono `_load_lean_rotation_source(cfg, size_px)` o obsługę ścieżek do własnych plików graficznych (`graphic_path`, `custom_graphic_path`, `image_path` lub bezpośrednio `graphic`).
   - Zachowano proporcje (aspect ratio) i przezroczystość (RGBA) przy skalowaniu do docelowego rozmiaru za pomocą `LANCZOS`.
   - Zastosowano pełną parametryzację punktu obrotu (`pivot_x`, `pivot_y`) z normalizacją do wymiarów załadowanej grafiki.
   - Wprowadzono bezwzględny zakaz niejawnego zastępowania: w przypadku podania błędnej lub brakującej ścieżki funkcja zwraca `None` (nie rysuje grafiki, nie podstawia ikony roweru).
   - Zachowano pełną zgodność wsteczną dla presetów bez ścieżki pliku (`graphic="bike"` ładuje wbudowany `rower_ico.png`, `"beam"` generuje proceduralną belkę, `"none"` wyłącza grafikę).
   - Włączono ścieżkę pliku oraz `mtime` do klucza cache rotacji `_LEAN_GRAPHIC_CACHE`.

3. **`src/gui/qt/widgets/property_editor.py`**
   - Zintegrowano obsługę pola `graphic` z dedykowanym przyciskiem `btn_file` (`"Plik…"`).
   - Wybór opcji „Ikona” automatycznie otwiera okno `QFileDialog` z filtrem na popularne formaty rastrowe (`.png`, `.jpg`, `.jpeg`, `.bmp`, `.webp`, `.gif`, `.tiff`).
   - Przycisk `"Plik…"` pozostaje widoczny obok comboboxa, umożliwiając ponowny wybór pliku bez przełączania opcji.
   - Anulowanie wyboru pliku nie zmienia bieżącej konfiguracji (przywracany jest poprzedni stan bez emitowania sygnałów).
   - Zapisano ścieżkę pliku w `graphic_path` w konfiguracji wskaźnika.

4. **`src/ffmpeg/intel_native_exporter.py`**
   - Zaktualizowano `_VISUAL_ONLY_KEYS` i funkcję `_is_visual_only_key` o wszystkie parametry wizualne (m.in. `graphic`, `graphic_path`, `pivot_x`, `pivot_y`, `show_reference`, `show_ticks`, `show_value`, `show_label`, `decimals`, `calibration`, `sensitivity`, `max_angle`, skale fontów, efekty obrysu/cienia).
   - Zaimplementowano funkcję walidacji kompatybilności providera `is_hud_provider_compatible(provider, req_layout, cut_regions)`:
     - sprawdza, czy przygotowany model pokrywa wszystkie aktywne wskaźniki w nowym układzie;
     - dopuszcza usunięcie wskaźników (np. kompasu, mapy);
     - dopuszcza dodanie wskaźnika korzystającego z już przygotowanego kanału telemetrii;
     - odrzuca układy wymagające nowego, nieprzygotowanego kanału lub innej synchronizacji.
   - Zaimplementowano funkcję `is_hud_data_candidate_compatible(cand_ctx, cand_data, req_ctx)` do bezpiecznego dopasowania kandydatów w store telemetrii.
   - W `prepared_intel_hud_data`: dodano mechanizm natychmiastowego ponownego użycia zgodnych kandydatów z logowaniem `[HUD DATA] DATA_REUSED: ...` (oraz `[HUD DATA] DATA_REBUILD: ...` w razie faktycznej zmiany źródła).

5. **`src/gui/qt/controller.py`**
   - Rozdzielono unieważnianie zasobów graficznych od unieważniania przygotowanej telemetrii:
     - `_clear_visual_caches()`: czyści wyłącznie cache rastrów, fontów, ikon, rotacji i layoutu;
     - `_clear_caches(clear_telemetry=False)`: przy zmianach wizualnych i kompatybilnych zmianach układu zachowuje `_prepared_hud_provider`, `_prepared_hud_export_provider` oraz stan `_hud_data_state`;
     - `_clear_caches(clear_telemetry=True)`: usuwa przygotowane dane telemetrii tylko wtedy, gdy dependencies faktycznie się zmieniły.

6. **`src/gui/qt/_mixins/preset_mixin.py`**
   - W `_on_property_changed()`: zmiany właściwości wizualnych logują `[HUD DATA] VISUAL_ONLY: ...` i wywołują `_clear_caches(clear_telemetry=False)`.
   - Zmiany właściwości niewizualnych weryfikują zgodność kanałów przez `is_hud_provider_compatible` — jeśli provider pokrywa kanał, dane są zachowywane (`DATA_REUSED`).

7. **`src/gui/qt/_mixins/indicator_mixin.py`**
   - W `_commit_indicator_set_change()`: przy usunięciu wskaźnika (np. kompasu, mapy) lub dodaniu wskaźnika z istniejącego kanału provider telemetrii jest zachowywany (`DATA_REUSED`), a odświeżane są wyłącznie zasoby graficzne.

8. **`src/gui/qt/_mixins/preview_mixin.py`**
   - W `_render_preview()`: usunięto bezwzględne zerowanie providera (`provider = None`) przy zmianie sygnatury układu. Zamiast tego sprawdzana jest kompatybilność przez `is_hud_provider_compatible()`. Zapobiega to wcześniejszej regresji, w której cały HUD znikał z podglądu po modyfikacji zbioru wskaźników.

9. **`src/gui/qt/application.py`**
   - Rozszerzono procedurę `--visual-edit-check` o:
     - testy edycji pól `graphic` i `graphic_path`,
     - usunięcie kompasu bez przeliczania (`compass_removed_reused`),
     - usunięcie mapy bez usuwania pozostałych wskaźników (`map_removed_reused`),
     - dodanie wskaźnika z istniejącego kanału (`added_indicator_reused`),
     - zmianę źródła danych faktycznie wymagającą przebudowy (`data_source_changed_requires_rebuild`).

10. **`tests/test_visual_edit_and_lean_icon.py`**
    - Nowy zestaw testów kanonicznych weryfikujący wszystkie wymagania ZADANIA 1 i ZADANIA 2.

---

### 2. Przyczyny błędów

1. **Zbędne pełne przeliczanie HUD po edycji wizualnej**:
   - `_on_property_changed` oraz `_commit_indicator_set_change` bezwarunkowo wywoływały `_clear_caches()`, które natychmiast zerowało `_prepared_hud_provider = None` i kasowało stan gotowości danych HUD.
   - Właściwości wskaźnika Lean (`graphic`, `pivot_x`, `pivot_y`, `sensitivity`, `max_angle`, itp.) nie były uwzględnione w `_is_visual_only_key`, przez co zmieniały `fingerprint` danych HUD w exporterze, uniemożliwiając dopasowanie z cache.
2. **Znikający HUD po usunięciu wskaźnika (regresja)**:
   - W `preview_mixin.py` znajdował się warunek `if current_data_layout != getattr(provider, "data_layout", None): provider = None`.
   - Usunięcie dowolnego wskaźnika zmieniało słownik `layout["indicators"]`, co powodowało odrzucenie providera w podglądzie. Gdy `provider is None`, warstwa HUD nie była nakładana na kadr podglądu, powodując wrażenie całkowitego zniknięcia wskaźników.

---

### 3. Wyniki testów

Wszystkie dedykowane testy jednostkowe i integracyjne oraz powiązane testy kontraktu wskaźnika Lean przeszły pomyślnie:
- `tests/test_visual_edit_and_lean_icon.py`: **15/15 passed** (0.58s)
- `tests/test_lean_indicator_contract.py`: **13/13 passed**
- `tests/test_lean_pivot_contract.py`: **9/9 passed**
- `tests/test_lean_gpu_bridge.py`: **3/3 passed**
- `tests/test_lean_availability_empty_roll_cache.py`: **3/3 passed**
- `tests/test_lean_indicator_opt.py`: **5/5 passed**
- `tests/test_lean_tight_rotation.py`: **20/20 passed**
- `tests/test_layout_ownership_and_lean_calibration.py`: **4/4 passed**

Łącznie: **72/72 testy wykonane bez żadnego błędu.**

Zweryfikowano w testach:
- Poprawność ładowania grafik rastrowych PNG z kanałem alfa oraz zachowanie proporcji boków i pozycji obrotu (`pivot_x`, `pivot_y`).
- Brak podstawiania roweru przy błędnej/brakującej ścieżce (zwraca `None`).
- Zachowanie zgodności wstecznej dla `graphic="bike"` i `graphic="beam"`.
- Działanie `PropertyEditor`: nazwa „Ikona”, przycisk „Plik…”, anulowanie nie modyfikuje konfiguracji.
- Zachowanie przygotowanych danych przy usuwaniu kompasu i mapy.
- Dodawanie wskaźnika z istniejącego kanału bez przeliczania.
- Wykrycie sytuacji wymagającej faktycznej przebudowy (nowy nieprzygotowany kanał telemetrii).
- Prawidłowe logi: `VISUAL_ONLY`, `DATA_REUSED`, `DATA_REBUILD`.

---

### 4. Czas odświeżenia HUD

| Rodzaj operacji | Czas przed poprawką | Czas po poprawce | Status telemetrii |
|---|---|---|---|
| Zmiana pozycji / rozmiaru / koloru / fontu | ~2.5 – 6.0 s (pełna rekonstrukcja) | **< 10 ms** (natychmiast) | `VISUAL_ONLY` (reused) |
| Zmiana grafiki Lean (wybór ikony / pliku PNG) | ~2.5 – 6.0 s (pełna rekonstrukcja) | **< 15 ms** (natychmiast) | `VISUAL_ONLY` (reused) |
| Usunięcie kompasu | ~2.5 – 6.0 s (pełna rekonstrukcja) | **< 10 ms** (natychmiast) | `DATA_REUSED` (reused) |
| Usunięcie mapy | ~2.5 – 6.0 s (pełna rekonstrukcja) | **< 10 ms** (natychmiast) | `DATA_REUSED` (reused) |
| Dodanie wskaźnika z istniejącego kanału | ~2.5 – 6.0 s (pełna rekonstrukcja) | **< 15 ms** (natychmiast) | `DATA_REUSED` (reused) |

---

### 5. Przypadki, w których przeliczenie danych HUD jest nadal wymagane

Ponowne przygotowanie danych (`DATA_REBUILD`) jest uruchamiane wyłącznie wtedy, kiedy zmieniają się rzeczywiste zależności danych telemetrii:
1. **Zmiana pliku źródłowego telemetrii**: dodanie, usunięcie lub zmiana pliku FIT / GPX / GPMF.
2. **Zmiana parametrów synchronizacji**: modyfikacja przesunięcia czasowego (`telemetry_sync_offset_s`) lub metody synchronizacji (`telemetry_sync_method`).
3. **Zmiana osi czasu wideo lub klatkażu**: zmiana `target_fps`, `total_frames`, `start_dt_utc` lub edycja fragmentów wyciętych (`cut_regions`).
4. **Dodanie wskaźnika z nowego, dotąd nieprzygotowanego kanału**: np. dodanie wskaźnika tętna/kadencji z FIT, gdy dotychczas przygotowana była wyłącznie telemetria wideo/GPS.
5. **Zmiana osi fizycznej lub wygładzania IMU**: zmiana osi (`axis` z `y` na `x`/`z`) lub zmiana okna filtra `lean_smoothing_s`, która wymaga ponownego obliczenia osi przechyłu.
6. **Zmiana orientacji mapy**: przełączenie z `north_up` na `track_up`, gdy w cache nie były jeszcze przeliczone nagłówki `map_heading`.
