# RAPORT — P10.57A: AutoUpdate i wydanie 1.17.2

**Status końcowy: PASS (zakres zadania: mechanizm AutoUpdate z rollbackiem i skrótem w menu Start, testy izolowane, budowa i publikacja wydania 1.17.2 oraz weryfikacja publicznego pobierania). Eksporty sprzętowe i benchmarki: NOT TESTED (poza zakresem). Walidacja Pascal P10.56H: NOT TESTED / niewykonana.**

- Wydanie GitHub Releases (`latest`): https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.17.2-97646ae6f6adab1b8cdb47021fe02605895e93d8
- Bezpośredni link do pobrania EXE: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.2-97646ae6f6adab1b8cdb47021fe02605895e93d8/SportCamHUD-1.17.2-win64.exe
- Końcowy commit na `main`: `97646ae6f6adab1b8cdb47021fe02605895e93d8`

---

## 1. Stan wejściowy i zabezpieczenie danych

- Katalog: `C:\_DEV\SportCamHUD-generic`, gałąź `main`.
- Wykonano `git fetch origin` i aktualizację `main` przez fast-forward z `276efeb` do `5eb7d50c6d082afab4dd92fc345704c50914bcee` (`P10.56F` + `P10.56G` + pin `037a9ded`). Nie użyto `git reset --hard` ani `git clean`.
- Środowisko Python: `Python 3.14.7`.
- Wykonano kopię zapasową danych użytkownika w `C:\_DEV\SportCamHUD_userdata_backup_p10_57a` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `def_layout.json`, `presets/`, `.sfx_install.json`, `.sfx_install_files.json`). Po zakończeniu prac zweryfikowano brak jakichkolwiek zmian w rzeczywistych plikach użytkownika względem kopii (`diffs = []`).
- Runtime zsynchronizowano przez `py -3.14 tools/provision_runtime.py --vendors nvidia` (pobrano `telem_nvenc_native.dll` `037a9ded`), a następnie zweryfikowano przez `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK`.

---

## 2. Zaimplementowane zmiany (commit `97646ae6f6adab1b8cdb47021fe02605895e93d8`)

| Plik | Zakres zmian |
| --- | --- |
| `src/auto_update.py` | Silnik AutoUpdate: źródło `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest`, numeryczne porównywanie wersji (`1.17.10 > 1.17.2`), filtrowanie draft/prerelease/DLL/runtime, limit automatycznego sprawdzania raz na 24 h (pomijany przy sprawdzeniu ręcznym), rygorystyczna walidacja HTTPS/repozytorium/przekierowań bez tokenów GitHub, pobieranie do `.part` z pomiarem postępu/prędkości i anulowaniem, weryfikacja miejsca na dysku, rozmiaru, sumy SHA-256 (jako sumy kontrolnej integralności, nie podpisu cyfrowego), struktury PE/SFX, CRC ZIP oraz wersji manifestu, blokada równoczesnej aktualizacji (`Local\SportCamHUD.AutoUpdate.Op`), sygnał gotowości uruchomienia i sprzątanie pobranego pakietu po udanym restarcie. |
| `src/gui/qt/widgets/update_banner.py` | Nieinwazyjny, nieblokujący pasek powiadomienia i postępu pobierania w górnej części okna (`UpdateBanner`): aktualna i dostępna wersja, rozmiar pliku, rozwijany opis zmian, przyciski `Aktualizuj`, `Później`, `Anuluj`, pasek postępu i prędkość MB/s, stan odłożenia podczas eksportu/kolejki. |
| `src/gui/qt/tabs/settings_tab.py` | Sekcja `Aktualizacje` przed przyciskiem licencji: aktualna wersja programu, przełącznik `Automatycznie sprawdzaj aktualizacje` (domyślnie ON), przycisk `Sprawdź aktualizacje`, informacja o ostatnim sprawdzeniu oraz przycisk `Aktualizuj do …` (widoczny przy dostępnej nowej wersji). |
| `src/gui/qt/main_window.py`, `src/gui/qt/application.py` | Asynchroniczne sprawdzenie w tle po starcie GUI bez opóźniania otwarcia okna, obsługa odłożenia instalacji na czas aktywnego eksportu lub kolejki, zabezpieczenie niezapisanych zmian układu (`_layout_dirty`) i zapis sesji przed restartem, wywołanie `handle_post_update_startup_tasks()`. Zachowany niezmiennik `centralWidget() is tabs` (pasek osadzony w górnym `QToolBar`). |
| `src/gui/qt/translations/en.json` | Pełne tłumaczenia PL/EN wszystkich nowych etykiet i komunikatów AutoUpdate (65 nowych wpisów). |
| `tools/sfx_launcher/SportCamHUDLauncher.cs` | Trwały punkt uruchamiania `%LOCALAPPDATA%\Programs\SportCamHUD\SportCamHUD.exe` (stub bez ładunku), tworzenie/aktualizacja skrótu `SportCamHUD.lnk` w menu Start, blokada downgrade przy uruchomieniu starszego launchera z AutoUpdate, dwufazowy staging `.SportCamHUD.stage` + pełna weryfikacja przed swapem z `.SportCamHUD.backup` (zachowuje `def_layout.json`, zmodyfikowane i własne presety oraz opcjonalny `cache/`), wykrywanie niepowodzenia uruchomienia nowej wersji (marker startowy) i automatyczny rollback do poprzedniej działającej instalacji, zachowanie `CREATE_NO_WINDOW` i `NUL` (0 B stdout/stderr). |
| `src/version.py`, `pyproject.toml`, `tools/build_sfx_exe.py` | Podbicie wersji do `1.17.2` (`1.17.2.0`). |
| `README.md`, `README_PL.md` | Opis automatycznych aktualizacji, skrótu w menu Start oraz ograniczenia starszych launcherów sprzed AutoUpdate (1.17.1 i wcześniejszych). |
| `tests/test_auto_update.py` | Zestaw izolowanych testów jednostkowych, bezpieczeństwa, GUI PL/EN oraz rzeczywistej aktualizacji i rollbacku między dwoma lokalnymi pakietami SFX. |

### Ograniczenie starszych launcherów (sprzed 1.17.2)

Launchery wydane przed wdrożeniem AutoUpdate (`1.17.1` i wcześniejsze) porównują wyłącznie `build_id` i nie sprawdzają numeru wersji, więc bezpośrednie uruchomienie starego pobranego pliku instalacyjnego EXE nadpisałoby nowszą instalację. Od wersji `1.17.2` stałym punktem uruchamiania jest skrót **SportCamHUD** w menu Start (wskazujący na `%LOCALAPPDATA%\Programs\SportCamHUD\SportCamHUD.exe`), a pobrane pakiety aktualizacyjne są usuwane po udanej instalacji. Starsze instalatory pobrane wcześniej można usunąć po aktualizacji.

---

## 3. Wyniki testów (profil izolowany)

### Zestaw AutoUpdate, SFX i lokalizacji (`pytest tests/test_auto_update.py tests/test_sfx_build_reproducibility.py tests/test_ui_localization.py`)

Wynik: **23 passed** (po finalnych poprawkach).

| Scenariusz | Wynik |
| --- | --- |
| Poprawne porównywanie numerów wersji (`1.17.10 > 1.17.2`, `1.18 > 1.17.9`, `1.17 == 1.17.0`) | **PASS** |
| Ignorowanie wydań DLL (`nvidia-native-ts-75a6616`), `prerelease`, `draft` i `runtime-*` | **PASS** |
| Brak dostępnej aktualizacji (`1.17.2 == 1.17.2` → `up_to_date`) i dostępność nowej wersji (`1.17.2 → 1.17.3`) | **PASS** |
| Brak Internetu, błędy HTTP i limit API (403/429), limit automatyczny 24 h oraz pominięcie limitu ręcznie | **PASS** |
| Przerwane pobieranie, błędny SHA-256, brak miejsca na dysku, odrzucenie HTTP/niezaufanych przekierowań, brak tokenów | **PASS** |
| Rzeczywista aktualizacja między dwoma lokalnymi pakietami SFX (`1.17.2 → 1.17.3`) przez `AutoUpdateManager` + automatyczny restart + sprzątanie instalatora + trwały stub `SportCamHUD.exe` + skrót `SportCamHUD.lnk` + 0 B stdout/stderr | **PASS** |
| Zachowanie danych użytkownika (weryfikacja SHA-256 przed i po aktualizacji: `def_layout.json` z własnymi wskaźnikami/etykietami, zmodyfikowane i własne presety, `export_queue.json`, `telemetry_sync.json`, cache map, dane integracji, `app_preferences.json`) | **PASS** |
| Rollback po nieudanym uruchomieniu nowej wersji (kod wyjścia `42` przed markerem startowym → przywrócenie `1.17.2`, brak resztek `.backup`/`.failed`, zachowane SHA-256 danych użytkownika, poprawny start przywróconej wersji) | **PASS** |
| Brak downgrade przy uruchomieniu starszego launchera (`1.17.2` uruchomiony przy zainstalowanej `1.17.3` nie nadpisuje i uruchamia `1.17.3`) | **PASS** |
| Odłożenie instalacji podczas aktywnego eksportu / kolejki | **PASS** |
| Interfejs PL/EN, układ sekcji `Aktualizacje` w Ustawieniach, lokalizacja paska powiadomień | **PASS** |

### Dodatkowe testy regresji

- `tests/test_p10_56f_fixes.py`, `tests/test_gui_v4_fullscreen_and_next_frame.py` (łącznie z powyższymi: **37 passed**).
- `tests/test_user_data_isolation.py`, `tests/test_runtime_release_provisioning.py`: **8 passed**.
- `tests/test_app_bootstrap_contract.py`, `tests/test_nvidia_stream_timestamps.py`, `tests/test_universal_export_logging.py`: **22 passed**.

---

## 4. Budowa i weryfikacja publicznego wydania `1.17.2`

Zbudowano ze zweryfikowanego commita `97646ae6f6adab1b8cdb47021fe02605895e93d8` (Python `3.14.7`, `7061` plików w pakiecie):

- Pinowane biblioteki NVIDIA w `portable_manifest.json`:
  - NVIDIA Modern (`telem_nvenc_native.dll`): `037a9dede0fc12cd16eb2a1655c0410f3660fb5e73cab1767afb964a12534e52`
  - NVIDIA Pascal (`telem_nvenc_p400.dll`): `6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda`

| Artefakt | Rozmiar [B] | SHA-256 |
| --- | ---: | --- |
| `SportCamHUD-1.17.2-win64.exe` | 681 588 797 | `057fc8aaa0ccf665e79e728b16069354c884d7b392f29517a2f98bf1fe857892` |
| `SportCamHUD-1.17.2-win64-portable.zip` | 681 373 221 | `c82ca2def6ca2a2ab2821349db1f5282d7e1a7685aa0e29a5f2202d6c8402187` |
| `portable_manifest.json` | 896 444 | `bebac525bf57dcf1407d3914f16841155332c3f7f8d2226b491a825ec32f42a6` |

Weryfikacja zbudowanego EXE i publicznego wydania (bez uwierzytelnienia):

- Izolowana instalacja `SportCamHUD-1.17.2-win64.exe --sfx-extract-only --sfx-verify=... --sfx-quiet`: `rc=0`, `7060/7060` plików manifestu zweryfikowanych, `runtime_dist_check.py --load-intel` OK, trwały `SportCamHUD.exe` + skrót `SportCamHUD.lnk` OK, `0 B` stdout/stderr.
- `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest` (bez tokenu) zwraca `portable-1.17.2-97646ae6f6adab1b8cdb47021fe02605895e93d8` (`draft=False`, `prerelease=False`).
- Publiczne pobranie bez uwierzytelnienia wszystkich artefaktów (`SportCamHUD-1.17.2-win64.exe`, `SportCamHUD-1.17.2-win64-portable.zip`, `SHA256SUMS.txt`, `portable_manifest.json`) oraz `AutoUpdateManager` z `1.17.1 → 1.17.2` i `1.17.2 → up_to_date`: **PASS**, zgodność SHA-256 100%.
