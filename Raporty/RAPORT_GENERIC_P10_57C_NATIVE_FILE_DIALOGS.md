# RAPORT — P10.57C: przywrócenie natywnych okien wyboru plików Windows oraz wydanie 1.17.4

**Status końcowy: PASS (przywrócono natywne okna wyboru plików i katalogów Windows w trybach PL i EN, zweryfikowano rzeczywiste okna `#32770` z panelem nawigacji i polskimi znakami, zwiększono wersję do `1.17.4`, zbudowano i zweryfikowano pakiety EXE oraz Portable ZIP, a także opublikowano regularne wydanie `latest` na GitHub Releases). Testy eksportu, benchmarki oraz powtórne pełne testy AutoUpdate: NOT TESTED (poza zakresem zadania; zakazane w P10.57C).**

- Wydanie GitHub Releases (`latest`): https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.17.4-f5cb48ea40461428f1b230ac634079743cb3fa1e
- Bezpośredni link do pobrania EXE: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.4-f5cb48ea40461428f1b230ac634079743cb3fa1e/SportCamHUD-1.17.4-win64.exe
- Bezpośredni link do pobrania Portable ZIP: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.4-f5cb48ea40461428f1b230ac634079743cb3fa1e/SportCamHUD-1.17.4-win64-portable.zip
- Końcowy commit na `main`: `f5cb48ea40461428f1b230ac634079743cb3fa1e` (scalenie `7973c9ab` z `origin/main` `1e406b23`)

---

## 1. Stan wejściowy, zabezpieczenie danych i synchronizacja runtime

- Katalog roboczy: `C:\_DEV\SportCamHUD-generic`, gałąź `main`, punkt startowy `00846f386241fe11c08176f0cf8b26337c4b6360` (`git fetch origin` + `git merge --ff-only origin/main`: `Already up to date`).
- Zabezpieczono dane użytkownika oraz lokalny stan drzewa roboczego w niezależnej kopii zapasowej (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `%LOCALAPPDATA%\Programs\SportCamHUD`, skrót `SportCamHUD.lnk`, `def_layout.json`, `presets/`, `git_status.txt`, `worktree.diff`). Nie użyto `git reset --hard`, `git clean` ani zbiorczego `git add .`.
- Zsynchronizowano i zweryfikowano runtime względem manifestu poleceniem `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`). Nie przebudowywano żadnych bibliotek DLL ani PYD; zachowano silniki renderowania, LIVE MUX oraz VBR.

---

## 2. Diagnoza i wprowadzone zmiany

### Diagnoza
- W całym repozytorium wykryto dokładnie jedno wystąpienie `AA_DontUseNativeDialogs`: w `src/gui/qt/i18n.py:85` (`app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)`), dodane w ramach wdrożenia lokalizacji PL/EN (`e0f3b21b`).
- Nie wykryto żadnych wystąpień `QFileDialog.Option.DontUseNativeDialog` w kodzie aplikacji (`src/`).
- Przegląd wszystkich wywołań `QFileDialog` w `src/` (`load_tab.py`, `preset_mixin.py`, `render_tab.py`, `settings_tab.py`, `property_editor.py`) potwierdził kompletność tłumaczeń tytułów i filtrów w `src/gui/qt/translations/en.json`.

### Zmienione pliki na `main`
| Plik | Zakres zmian |
| --- | --- |
| `src/gui/qt/i18n.py` | Usunięcie `app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)` oraz nieużywanego importu `Qt`; pozostawiono resztę mechanizmu lokalizacji PL/EN bez zmian |
| `tests/test_ui_localization.py` | Dodanie asercji regresyjnej `assert not app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)` dla trybów `pl` i `en` |
| `src/version.py` | Zwiększenie `APP_VERSION` z `'1.17.3'` do `'1.17.4'` |
| `pyproject.toml` | Zwiększenie `version` do `"1.17.4"` |
| `tools/build_sfx_exe.py` | Domyślne `--name SportCamHUD-1.17.4-win64.exe` oraz `--file-version 1.17.4.0` |
| `README.md`, `README_PL.md` | Dodanie opisu wydania `1.17.4` i aktualizacja przykładu budowy SFX EXE |

*(Uwaga git: równolegle podczas pracy zdalne `origin/main` otrzymało commit `1e406b23` wykonujący identyczne usunięcie `AA_DontUseNativeDialogs` z komentarzem. Zmiany połączono czystym `git merge origin/main` w commit `f5cb48ea40461428f1b230ac634079743cb3fa1e` bez przepisywania historii ani `--force`.)*

---

## 3. Weryfikacja rzeczywistych natywnych okien Windows (PL i EN) oraz testy jednostkowe

### Testy jednostkowe (`pytest`)
- `py -3.14 -m pytest -q tests/test_ui_localization.py tests/test_p10_56f_fixes.py tests/test_app_bootstrap_contract.py tests/test_sfx_build_reproducibility.py tests/test_runtime_release_provisioning.py` (po scaleniu `f5cb48ea`): **28 passed in 15.29s** (`rc=0`).

### Rzeczywiste okna dialogowe Windows w pełnym GUI (bez `offscreen`, w izolowanych profilach PL i EN)
Zweryfikowano przez uruchomienie `MainWindow` + `AppController` i sterowanie rzeczywistymi oknami Win32/Shell (`#32770`) oraz weryfikację na wątku Qt, że każde wywołanie otwiera natywne okno Common Item Dialog (`WA_DontShowOnScreen == True` na proxy Qt, brak widocznego widgetu dialogu Qt, obecność kontrolek powłoki Explorer: `DUIViewWndClassName`, `SHELLDLL_DefView`, `NamespaceTreeControl`, `SysTreeView32` z 30 węzłami nawigacji Windows, `Address Band Root`, `Breadcrumb Parent`, `ToolbarWindow32`):

| Operacja | Tryb PL | Tryb EN | Zweryfikowane zachowanie |
| --- | --- | --- | --- |
| MP4/MOV (`load_tab.btn_mp4`) | **PASS** | **PASS** | Wybór wielu plików (`klip_śęż_1.mp4`, `klip_źdźbło_2.MOV`), filtr `Wideo`/`Video`, nawigacja na dysk `D:\`, anulowanie |
| FIT/GPX (`load_tab.btn_telemetry`) | **PASS** | **PASS** | Zapamiętanie ostatniego katalogu z poprzedniego dialogu (`A:\_p10_57c_test_zażółć`), filtr telemetryczny, wybór pliku z polskimi znakami (`trasa_zażółć.fit`), anulowanie |
| Grafika wskaźnika Lean (`property_editor`) | **PASS** | **PASS** | Filtr obrazów, wybór pliku z polskimi znakami (`ikona_gęślą.png`), aktualizacja `graphic_path`, anulowanie |
| Zapis i wczytanie presetu (`data_bar.save_btn` / `load_btn`) | **PASS** | **PASS** | Natywne okna zapisu/odczytu JSON, zapis i ponowne wczytanie `układ_żółć.json`, anulowanie |
| Katalog eksportu (`settings_tab.btn_export_dir`) | **PASS** | **PASS** | Natywny wybór folderu (`FOS_PICKFOLDERS`), wybór `eksport_śęż` z polskimi znakami, anulowanie |
| Katalog cache map (`settings_tab.btn_browse_map_cache`) | **PASS** | **PASS** | Natywny wybór folderu (`FOS_PICKFOLDERS`), wybór `mapa_ćma` z polskimi znakami, anulowanie |
| Plik wyjściowy MP4 (`render_tab._select_output`) | **PASS** | **PASS** | Natywne okno zapisu MP4 z proponowaną nazwą, ścieżka `wynik_łódź.mp4` |

- Dodatkowe sprawdzenie drzewa nawigacji (`SysTreeView32`, `TVM_GETCOUNT`): `30` pozycji standardowej nawigacji Windows (Szybki dostęp/Ulubione, Ten komputer, dyski lokalne i mapowane).
- Język elementów systemowych Windows (np. `Adres:`, `Anuluj`, `Wybierz folder`) pochodzi z systemu Windows niezależnie od języka PL/EN aplikacji; tytuły i filtry aplikacji podlegają lokalizacji PL/EN zgodnie z ustawieniem interfejsu.

---

## 4. Budowa, weryfikacja i publikacja wydania `1.17.4`

Zbudowano czysto z zatwierdzonego commita `f5cb48ea40461428f1b230ac634079743cb3fa1e` (`7061` plików, `1769.9 MB`, Python `3.14.7`):

| Artefakt | Rozmiar [B] | SHA-256 |
| --- | ---: | --- |
| `SportCamHUD-1.17.4-win64.exe` | 681 591 527 | `6a8f6cadfb9627c6690820f77ac00c464f4df4db0a6e13d5265817628ee5a5be` |
| `SportCamHUD-1.17.4-win64-portable.zip` | 681 375 951 | `57b2aba9d5e38cad5403d80264e2d826d55d1c86a5533d16ecc3fe1b2890b2d6` |
| `portable_manifest.json` | 896 448 | `7ab8037453129ffe041b02c565aa70d6d9e89c74bad8383a627ded5946a54c3d` |
| `SHA256SUMS.txt` | 288 | `4032ffeb230fe0496a827bece9d66e26f9c906e374a9aabbff058493df82a7f2` |

Weryfikacja pakietów i publikacji:
- `runtime_dist_check.py --load-intel` (uruchomiony w trybie `-B` zarówno z wbudowanego `python.exe -s -E -B`, jak i systemowego `py -3.14 -B` z `pefile`): `ok: true`, `manifest_files_checked: 25`, `native_imports_checked: 30`, `problems: []`, `intel_load.loaded: true`.
- Podsystem PE instalatora `SportCamHUD-1.17.4-win64.exe` oraz stubu `SportCamHUD.exe`: `2` (`IMAGE_SUBSYSTEM_WINDOWS_GUI`).
- `SportCamHUD-1.17.4-win64.exe --sfx-extract-only --sfx-verify=... --sfx-quiet` w izolowanym katalogu: `rc=0`, `0 B` stdout/stderr, `verified_ok=7060`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]`.
- Uruchomienie `SportCamHUD.exe` w izolowanym profilu z czystym `PATH`: okno `'SportCamHUD v1.17.4 — f5cb48e'`, zamknięcie `WM_CLOSE` → `rc=0`, `0 B` stdout/stderr.
- `git push origin main` (`1e406b2..f5cb48e`) oraz publikacja regularnego wydania GitHub Release (`draft=False`, `prerelease=False`, `--latest`): `portable-1.17.4-f5cb48ea40461428f1b230ac634079743cb3fa1e`.
- Weryfikacja publicznych endpointów bez tokenu: `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest` → `200`, `tag_name="portable-1.17.4-f5cb48ea40461428f1b230ac634079743cb3fa1e"`, wszystkie 4 zasoby zgodne rozmiarami; `https://github.com/malcerz/SportCamHUD/releases/latest` → `200`.

---

## 5. Ryzyka i stan końcowy

- **Ryzyka / ograniczenia:** Ponieważ natywne okna systemowe Windows używają języka systemu operacyjnego oraz pamięci ostatniego katalogu powłoki Windows niezależnie od ustawionego języka aplikacji (PL/EN), etykiety systemowych przycisków okna dialogowego będą w języku Windows (zachowanie zamierzone). Testy eksportu, benchmarki i pełny przebieg AutoUpdate nie były wykonywane zgodnie z zakresem zadania.
- **Integralność danych użytkownika:** Porównanie SHA-256 rzeczywistych plików użytkownika (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `%LOCALAPPDATA%\Programs\SportCamHUD`, skrót `SportCamHUD.lnk`, `def_layout.json`, `presets/`) z kopią zapasową wykazało `Real user data diffs: []`.
