# SportCamHUD — P10.60D1: Korekta interfejsu profili HUD

> Data: 2026-12-17  
> Zakres: interfejs paska profili HUD (`DataStreamBar`), trwałość listy profili w `app_preferences.json`, migracja MSIX (`hud_profiles`), tłumaczenia PL/EN oraz testy jednostkowe i GUI.  
> Baza publiczna: `1.19.1` (`6d023d250d3f17cc6d5afc00f8c219300533d4c6`)  
> Lokalny commit na `main`: `4f7d3963cecc1a908002f7e35812aa11c08d9ce9` (`4f7d396`, nie wypchnięto do `origin/main`; `APP_VERSION` pozostało `1.19.1`)

---

## 1. Stan wejściowy i diagnoza

1. Przed zmianami pasek `DataStreamBar` udostępniał przyciski **Resetuj układ**, **Importuj…** oraz kafelek **`+`** podpięty pod zapis nowego presetu (`sig_save_preset`), a lista kafelków pochodziła bezpośrednio ze skanowania katalogu `presets/*.json` (`list_user_presets`).
2. Powodowało to następujące niezgodności z docelowym UX:
   - zapis aktualnego układu automatycznie dopisywał kafelek do paska;
   - kafelek `+` otwierał okno zapisu zamiast wyboru istniejącego pliku profilu;
   - przycisk `−` na kafelku usuwał fizyczny plik `.json` z katalogu `presets` zamiast usunięcia samego wpisu z listy profili;
   - nie obsługiwano profili dodanych z dowolnych ścieżek na dysku ani spersonalizowanej kolejności;
   - każdorazowe wczytanie profilu w `_load_preset_from_path` wywoływało `_map_preload_provider_switch` i `_trigger_map_background_prefetch`, nawet gdy konfiguracja mapy nie uległa zmianie.
3. Dane użytkownika (`<APPDATA>\SportCamHUD`, `<LOCALAPPDATA>\SportCamHUD`, `def_layout.json`) zabezpieczono przed pracami w niezależnym backupie; integralność `def_layout.json` (`SHA-256: CD7F8490...`) i `app_preferences.json` (`SHA-256: 2B169A7C...`) pozostała nienaruszona.

---

## 2. Zastosowane zmiany

### Zmieione pliki

| Plik | Opis zmiany |
| :--- | :--- |
| `src/gui/qt/signals.py` | Dodano sygnał `sig_add_profile` do obsługi kafelka `+`. |
| `src/gui/qt/controller.py` | Połączono `sig_add_profile` ze slotem `_on_add_profile`. |
| `src/gui/qt/_mixins/preset_mixin.py` | Dodano walidację JSON (`validate_profile_file`), trwałe przechowywanie listy ścieżek pod kluczem `"hud_profiles"` w `app_preferences.json`, jednorazowe przeniesienie starszych plików z `presets/*.json` bez zmiany `def_layout.json`, brak limitu liczby profili i deduplikację ścieżek, obsługę brakujących/uszkodzonych plików bez awarii, oddzielenie zapisu (`_on_save_preset`) od dodania (`_on_add_profile`), usuwanie wpisu z listy bez usuwania pliku (`_on_preset_delete_requested`) oraz pominięcie zbędnego prefetchu mapy, gdy jej ustawienia nie zmieniły się. |
| `src/gui/qt/widgets/data_stream_bar.py` | Zastąpiono `Importuj…` przyciskiem **Zapisz profil...** (`save_profile_btn`), podłączono `+` (`add_preset_btn`) do `sig_add_profile`, uzupełniono tooltipy kafelków o pełną nazwę, ścieżkę i status pliku oraz informację przy `−`, iż usunięcie dotyczy wyłącznie listy; odświeżanie korzysta z `load_saved_profile_entries()`. |
| `src/msix_runtime.py` | Rozszerzono `migrate_github_user_data_to_store()` o przepisanie ścieżek `hud_profiles` ze starych katalogów `presets` do katalogu Store (z zachowaniem ścieżek zewnętrznych). |
| `src/gui/qt/translations/en.json` | Dodano 16 brakujących tłumaczeń PL→EN (m.in. `Zapisz profil...` → `Save profile...`, komunikaty dodawania i obsługi brakujących/uszkodzonych profili). |
| `tests/test_p10_59ux_indicator_and_preset_panel.py` | Przepisano i rozszerzono testy paska profili pod pełny kontrakt P10.60D1 (zapis bez auto-dodawania, 3 profile przez `+`, anulowanie i potwierdzenie wczytania, usunięcie środkowego kafelka bez usunięcia pliku, ponowne dodanie, duplikaty, restart, migracja legacy bez limitu, brakujące/uszkodzone pliki, motywy Jasny/Ciemny, scroll poziomy, PL/EN). |
| `tests/test_p10_58a_msix_store_compatibility.py` | Dodano weryfikację migracji `hud_profiles` przy przejściu GitHub → MSIX Store. |

---

## 3. Wyniki weryfikacji i testów

### A. Ukierunkowane testy automatyczne (`pytest`)

Polecenie:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; $env:PYTHONUTF8='1'
py -3.14 -m pytest -v tests/test_p10_59ux_indicator_and_preset_panel.py tests/test_p10_58a_msix_store_compatibility.py
```

- **Kod wyjścia:** `0`
- **Wynik:** **20/20 PASSED** (`9.73 s`)
- Zweryfikowane scenariusze:
  - zapis aktualnego układu przez `Zapisz profil...` (z potwierdzeniem nadpisania), bez automatycznego dodawania kafelka i bez przeliczania map/telemetrii;
  - anulowanie okna `+` i próba dodania uszkodzonego pliku JSON (zgłoszenie `sig_error`, brak zmian na liście);
  - dodanie `Profil 1`, `Profil 2`, `Profil 3` przez `+` bez zmiany aktualnego układu HUD i w kolejności `Profil 1 | Profil 2 | Profil 3 | +`;
  - blokada duplikatów przy ponownym wyborze tego samego pliku;
  - kliknięcie kafelka → anulowanie wczytania zachowuje bieżący układ; potwierdzenie wczytuje układ bez `sig_hud_preparation` i bez redundantnego `map_preload_provider_switch` / prefetchu, gdy konfiguracja mapy pozostaje identyczna;
  - kliknięcie `−` na środkowym kafelku (`Profil 2`) usuwa wyłącznie wpis z listy (`Profil 1 | Profil 3 | +`), nie uruchamia wczytywania i pozostawia fizyczny plik na dysku;
  - ponowne dodanie `Profil 2` przez `+` przywraca kafelek na koniec (`Profil 1 | Profil 3 | Profil 2 | +`);
  - obsługa brakującego i uszkodzonego pliku na liście po usunięciu/uszkodzeniu pliku na dysku bez awarii aplikacji;
  - trwałość kolejności i listy po restarcie (`DataStreamBar` → nowa instancja);
  - jednorazowe przeniesienie starszych profili (`Legacy_00..14`, brak stałego limitu) oraz migracja `hud_profiles` w `src/msix_runtime.py`;
  - poziome przewijanie bez rozciągania głównego okna przy 34 profilach, skracanie etykiet z pełną nazwą i ścieżką w tooltipie;
  - poprawne przełączanie motywów **Ciemny / Jasny** oraz etykiet **PL / EN** (`Zapisz profil...` / `Save profile...`).

### B. Rzeczywiste zrzuty interfejsu (3 profile + kafelek `+`)

Wygenerowano w izolowanym środowisku tymczasowym (`MainWindow` + `ProjectTab` + `DataStreamBar`, bez danych prywatnych):

1. Ciemny motyw — pasek profili:  
   ![Pasek profili HUD (ciemny motyw)](P10_60D1_assets/gui_bar_dark_3_profiles.png)
2. Jasny motyw — pasek profili:  
   ![Pasek profili HUD (jasny motyw)](P10_60D1_assets/gui_bar_light_3_profiles.png)
3. Pełne okno główne (ciemny motyw):  
   ![Okno główne SportCamHUD (ciemny motyw)](P10_60D1_assets/gui_main_dark_3_profiles.png)
4. Pełne okno główne (jasny motyw):  
   ![Okno główne SportCamHUD (jasny motyw)](P10_60D1_assets/gui_main_light_3_profiles.png)

---

## 4. Zakres nietestowany i ograniczenia

- `NOT TESTED` w tej poprawce: pełny pakiet `pytest`, benchmarki eksportu GPU/CPU oraz ponowne budowanie MSIX/EXE — zgodnie z ograniczeniami zadania (`P10.60D1` nie przebudowuje natywnych DLL/PYD/FFmpeg/libmpv, nie modyfikuje tagu `1.19.1` i nie podnosi `APP_VERSION`; poprawka wejdzie do planowanej wersji `1.19.2`).
- Nie wypychano gałęzi `main` do `origin`.

---

## 5. Ryzyko regresji i status końcowy

- **Ryzyko regresji:** niskie. Zmiany są odizolowane w warstwie paska profili, `PresetMixin`, migracji klucza `hud_profiles` w `msix_runtime.py` oraz słowniku EN. Starsze instalacje bez klucza `hud_profiles` automatycznie zachowują dotychczasowe pliki z katalogu `presets/`.
- **Status końcowy:** **PASS** (lokalny commit `4f7d396` gotowy do włączenia w wydanie `1.19.2`).
