# SportCamHUD — P10.59UX: Reorganizacja panelu wskaźników i nowy pasek presetów

- **Data:** 2026-12-10
- **Repozytorium kodu:** `<repo>`, gałąź `main`
- **Commit bazowy (zachowany lokalny commit GPL):** `424c0c43220f496d683dc1a1c93749e4ed9d35ce` *(nie wypchnięty na `origin/main`)*
- **Lokalny commit GUI (P10.59UX):** `546e601705bd9b595951b49345ff046937933426` *(nie wypchnięty na `origin/main` zgodnie z ograniczeniem blokady licencyjnej)*
- **Stan `origin/main`:** `248dee8de090065091b5cf8d92ae19bc2bf95b7b` *(niezmodyfikowany)*
- **Status końcowy:** **PASS**

---

## 1. Stan wejściowy i ochrona danych użytkownika

1. **Git (`main` vs `origin/main`):** po wykonaniu `git fetch origin` lokalny `main` pozostawał `[ahead 1]` na commicie GPL `424c0c43220f496d683dc1a1c93749e4ed9d35ce` względem `origin/main` (`248dee8`). Zachowano lokalny commit GPL oraz wszystkie wcześniejsze lokalne modyfikacje katalogu roboczego (m.in. niezmodyfikowany przez zadanie plik `def_layout.json`).
2. **Izolacja danych użytkownika:** wszystkie testy automatyczne (`pytest`) oraz weryfikacja rzeczywistego okna Qt (`verify_p10_59ux_real_gui.py`) pracowały na odizolowanych katalogach tymczasowych (`tools/user_data_isolation.py` / `monkeypatch`), bez zapisu i bez usuwania plików w rzeczywistych `%APPDATA%\SportCamHUD` oraz `%LOCALAPPDATA%\SportCamHUD`. Rzeczywiste presety użytkownika i `def_layout.json` pozostały nienaruszone.

---

## 2. Zakres wdrożonych zmian

### 2.1. Podział panelu dostępnych wskaźników (`Dane kamery` / `Dane aktywności`)
- **`src/gui/qt/models.py`**: dodano opcjonalne pole `group: str = ""` w dataclass `DataStream` (wstecznie kompatybilne).
- **`src/gui/qt/_mixins/indicator_mixin.py`**:
  - Przebudowano `_discover_data_streams()` na dwie logiczne grupy:
    - **`camera` (`Dane kamery`)**: czas kamery (`time_display`), ISO (`iso_text`), czas naświetlania (`exposure_text`), temperatura kamery (`temp_text`), bateria kamery (`fit_gopro_battery_text`), przechył Lean (`lean_indicator`), akcelerometr X/Y/Z/Magnitude (`accel_*`), żyroskop X/Y/Z/Magnitude (`gyro_*`) dla GoPro (GPMF), DJI i Insta360 — bez metryk GPS i mapy.
    - **`activity` (`Dane aktywności`)**: mapa (`track_map`), prędkość, dystans, wysokość, kompas / kierunek GPS (`compass`), nachylenie trasy (`slope_text`), Speed 3D, Track 3D, tętno, kadencja, moc, temperatura otoczenia, bateria Garmina (`%` i napięcie), Solar oraz pozostałe dane FIT/GPX.
  - Zachowano priorytet źródeł **`FIT → GPX → GPMF`** (`_best_source_for_key`) bez duplikowania przycisków dla tej samej metryki oraz bez zmian mechanizmów synchronizacji i rozwiązywania telemetrii (`_has_stream_samples` zachowuje bezpieczeństwo leniwych tablic `TelemetryManager`).
  - Usunięto zbędne dopiski `(FIT)` i `GPMF` z głównych nazw przycisków; rzeczywiste źródło prezentowane jest w drugiej linii przycisku oraz w tooltipie.
  - Dopasowano `_create_indicator()` i `_get_indicator_range()` (m.in. wybór źródła priorytetowego dla metryk współdzielonych oraz jednostka `km/h` dla `speed_3d`).

### 2.2. Nowy dolny pasek presetów (CRUD, motywy, i18n)
- **`src/gui/qt/signals.py`**: dodano sygnały `sig_preset_load_requested`, `sig_preset_delete_requested` oraz `sig_presets_changed`.
- **`src/gui/qt/_mixins/preset_mixin.py`**:
  - Dodano `resolve_user_presets_dir()`, `list_user_presets()`, `get_presets_dir()`, `list_presets()`, `_emit_presets_changed()` (dynamiczne skanowanie katalogu presetów bez zakodowanych na sztywno nazw).
  - Zmodyfikowano `_on_save_preset()`: domyślny zapis do katalogu presetów użytkownika, pytanie potwierdzające przed nadpisaniem istniejącego pliku, natychmiastowe odświeżenie paska po zapisie, zachowanie bieżącego układu wskaźników przy zapisie i przy anulowaniu.
  - Wydzielono `_load_preset_from_path()`: zachowuje kompatybilność starszych presetów (np. `presets/cycling_dashboard_v10.json`), wczytuje układ bez ponownego otwierania wideo, bez ponownego odczytu całej telemetrii i bez wywoływania okna przygotowywania wskaźników, z ponownym użyciem przygotowanego providera HUD tam, gdzie układ jest kompatybilny.
  - Dodano `_on_preset_load_requested()` (okno potwierdzenia `Czy wczytać preset „{0}”?`, Tak/Nie) oraz `_on_preset_delete_requested()` (okno potwierdzenia `Czy usunąć preset „{0}”?`, Tak/Nie; blokada usuwania plików spoza katalogu presetów użytkownika, `def_layout.json` i `active_layout.json`).
- **`src/gui/qt/controller.py` i `src/gui/qt/main_window.py`**: podpięto sygnały paska presetów oraz początkowe odświeżenie listy presetów po podłączeniu kontrolera.
- **`src/gui/qt/widgets/data_stream_bar.py`**:
  - Dodano klasę `PresetTileWidget` (kompaktowy kafelek `48×48 px` z etykietą skracaną wizualnie i pełną nazwą w tooltipie oraz osobną kontrolką `−` w prawym górnym rogu niepowodującą wczytania presetu).
  - Przebudowano `DataStreamBar`: dwie sekcje wskaźników (`Dane kamery` / `Dane aktywności`) wewnątrz głównego `QScrollArea`, na dole kompaktowy pasek presetów (`Resetuj układ` + `Importuj…` | cienka pionowa linia `QFrame.VLine` | poziomo przewijana lista kafelków presetów + przycisk `+`).
  - Rozwiązano problem zalegających widżetów po szybkiej zmianie stanu przez `hide() + setParent(None) + deleteLater()`.
  - Zapewniono pełną obsługę motywów **Jasny** i **Ciemny** (`ThemeManager`) bez zwiększania minimalnej szerokości głównego okna (`1160×720`) ani zasłaniania podglądu wideo.
- **`src/gui/qt/translations/pl.json`, `src/gui/qt/translations/en.json`**: dodano tłumaczenia PL/EN dla nagłówków grup, nazw czujników bez dopisków źródła oraz komunikatów paska presetów.

### 2.3. Zapisane pliki zmian (`546e601705bd9b595951b49345ff046937933426`)
- `src/gui/qt/models.py`
- `src/gui/qt/signals.py`
- `src/gui/qt/_mixins/indicator_mixin.py`
- `src/gui/qt/_mixins/preset_mixin.py`
- `src/gui/qt/controller.py`
- `src/gui/qt/main_window.py`
- `src/gui/qt/widgets/data_stream_bar.py`
- `src/gui/qt/translations/en.json`
- `src/gui/qt/translations/pl.json`
- `tests/test_p10_59ux_indicator_and_preset_panel.py`

---

## 3. Wyniki testów

### 3.1. Zestaw testów automatycznych `pytest` (po ostatniej edycji)
Polecenie:
`python -m pytest tests/test_p10_59ux_indicator_and_preset_panel.py tests/test_data_stream_bar_map_tile.py tests/test_preview_map_panel_parity.py tests/test_telemetry_sync_presets.py tests/test_intel_3g9_lazy_payload.py tests/test_ui_localization.py tests/test_settings_skip_pauses_persistence.py tests/test_visual_edit_and_lean_icon.py -v`

- **Wynik:** **`61 passed, 4 warnings in 8.85s`** (`EXIT_CODE=0`).
- Zakres nowych testów (`tests/test_p10_59ux_indicator_and_preset_panel.py`, 10/10 PASS):
  - grupowanie GoPro GPS bez FIT (`camera` vs `activity`);
  - GoPro + FIT (deduplikacja i usunięcie dopisków `(FIT)`/`GPMF`, priorytet FIT);
  - DJI + FIT (przechył z kwaternionów i źródło `dji` w `Dane kamery`);
  - Insta360 + FIT (bezpieczna obsługa leniwych tablic);
  - GPX nad GPMF (priorytet GPX oraz brak duplikatów);
  - materiał bez GPS (ukrycie pustej grupy `Dane aktywności`);
  - pusty katalog presetów, dodawanie (`+`), anulowanie i potwierdzenie nadpisania, wczytywanie i anulowanie, usuwanie (`−`) i anulowanie, zachowanie `def_layout.json` oraz ponowne uruchomienie okna (`MainWindow` + `AppController`);
  - wiele presetów (poziomy pasek przewijania, skrócona etykieta z pełnym tooltipem, przełączanie motywów `light`/`dark`);
  - lokalizacja **PL** (`Dane kamery` / `Dane aktywności`) i **EN** (`Camera data` / `Activity data`).

### 3.2. Weryfikacja rzeczywistego okna Qt na realnych plikach testowych (izolowane dane użytkownika)
Skrypt weryfikacyjny (platforma Windows QPA, wyłączony tryb `offscreen`): **`EXIT_CODE=0`**, czyste zamknięcie okna i procesów potomnych (`[PROC] GUI closeEvent complete`).

| Scenariusz | Materiał testowy | Wynik | Zaobserwowane metryki GUI |
|---|---|---|---|
| Brak GPS + pusty katalog presetów (Jasny PL) | wyczyszczona telemetria | **PASS** | `camera=["time_display"]`, `activity=[]` (grupa ukryta), `preset_count=0` |
| GoPro z GPS z kamery (bez FIT) | `<test_data>/GX010496.MP4` | **PASS** | `camera`: 13 pozycji `gpmf`; `activity`: `track_map`, `speed_text`, `dist_text`, `alt_text`, `compass`, `slope_text` ze źródłem `gpmf` |
| GoPro + FIT + dodanie/nadpisanie/wczytanie/anulowanie/zgodność starego presetu (Jasny + Ciemny PL) | `<test_data>/GX010370.MP4` + FIT + `presets/cycling_dashboard_v10.json` | **PASS** | Brak duplikatów i brak `(FIT)`/`GPMF`; kafelki `Motocykl`, `Rower`, `Rower2` pełne i czytelne; wczytanie presetu bez przeładowania MP4 i bez okna przygotowania |
| Usunięcie presetu (`−`) i anulowanie | jw. | **PASS** | Anulowanie zachowuje plik `Motocykl.json`; potwierdzenie usuwa wyłącznie ten plik |
| DJI + FIT + 21 presetów (Ciemny) | `<test_data>/DJI_20260928064217_0001_D.MP4` + FIT | **PASS** | `camera`: 9 pozycji (`dji` + bateria `fit`); `activity`: 18 pozycji; `preset_count=21`, `horizontalScrollBar().maximum()=291`, długa nazwa skrócona wizualnie |
| Insta360 + FIT (Jasny) | `<test_data>/VID_20261204_154427_001.mp4` + FIT | **PASS** | `camera`: 13 pozycji (`insta360` + bateria `fit`); `activity`: 16 pozycji |
| Materiał z GPX | `<test_data>/Popołudniowa_przejażdżka.gpx` | **PASS** | `activity`: 10 pozycji (mapa, prędkość, dystans, wysokość, kompas, nachylenie, tętno, kadencja, moc, temp. otoczenia) ze źródłem `gpx` |
| Ponowne uruchomienie + wymiary okna | nowa instancja `MainWindow` + `AppController` | **PASS** | Presety odtworzone z dysku; `window_min_size=(1160, 720)` bez poszerzania okna |

### 3.3. Zrzuty ekranu nowego GUI (zapisane lokalnie)
- `P10_59UX_assets/gui_01_no_gps_empty_presets_light.png` — brak GPS, pusty pasek presetów (Jasny, PL)
- `P10_59UX_assets/gui_02_gopro_fit_light_pl.png` — GoPro + FIT, kafelki `Motocykl`, `Rower`, `Rower2`, `+` (Jasny, PL)
- `P10_59UX_assets/gui_03_gopro_fit_dark_pl.png` — GoPro + FIT (Ciemny, PL)
- `P10_59UX_assets/gui_04_dji_fit_many_presets_dark.png` — DJI + FIT, 21 presetów z przewijaniem poziomym i skrótem długiej nazwy (Ciemny)
- `P10_59UX_assets/gui_05_insta360_fit_light.png` — Insta360 + FIT (Jasny)

---

## 4. Zakres nietestowany i ograniczenia

- **Nie wykonano benchmarków eksportu wideo** (zgodnie z ograniczeniami zadania GUI-only).
- **Wykryte testy zależne od nieobecnego klipu historycznego:** istniejące wcześniej pliki `tests/test_etap10k_fit_gui.py` i `tests/test_etap10k3_fit_speed.py` oczekują nieobecnego tutaj pliku `Video/GX010115.MP4` — nie były modyfikowane ani uruchamiane w ramach P10.59UX.
- **Brak zmian w obszarach wyłączonych:** format JSON presetów, DLL/PYD, FFmpeg, MPV, katalog ikon `Ico`, obsługa czcionki `Digital-7`, numer wersji (`1.18.0`), budowanie EXE/MSIX oraz audyt GPL pozostały nietknięte.

---

## 5. Ryzyko regresji

- **Niskie** dla ścieżek wskaźników, eksportu i telemetrii: podział `camera` / `activity` zmienia wyłącznie grupowanie prezentacji, oczyszczenie etykiet oraz źródło priorytetowe metryk w UI przy zachowaniu identyfikatorów `DataStream.key`, kompatybilności starych presetów i mechanizmów synchronizacji.
- Zrzuty ekranu i odświeżanie w czasie rzeczywistym potwierdziły brak zalegania poprzednich przycisków przy szybkiej zmianie źródła telemetrii lub listy presetów.
