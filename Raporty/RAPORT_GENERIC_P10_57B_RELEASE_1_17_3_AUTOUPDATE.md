# RAPORT — P10.57B: wydanie 1.17.3 i publiczny test AutoUpdate

**Status końcowy: PASS (zakres zadania: wydanie 1.17.3 z poprawką NVIDIA Native HEVC P7 z P10.56J, budowa i publikacja pakietów jako `latest` na GitHub Releases, weryfikacja publicznego pobierania bez uwierzytelnienia oraz pierwszy rzeczywisty test publicznego AutoUpdate `1.17.2 → 1.17.3` w izolowanym profilu). Testy eksportu i benchmarki: NOT TESTED (zakończono w P10.56J). Pełne testy jednostkowe AutoUpdate i rollbacku: niepowtarzane (wykonano w P10.57A).**

- Wydanie GitHub Releases (`latest`): https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.17.3-00846f386241fe11c08176f0cf8b26337c4b6360
- Bezpośredni link do pobrania EXE: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.3-00846f386241fe11c08176f0cf8b26337c4b6360/SportCamHUD-1.17.3-win64.exe
- Bezpośredni link do pobrania Portable ZIP: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.3-00846f386241fe11c08176f0cf8b26337c4b6360/SportCamHUD-1.17.3-win64-portable.zip
- Końcowy commit na `main`: `00846f386241fe11c08176f0cf8b26337c4b6360`

---

## 1. Przygotowanie i synchronizacja runtime

- Katalog roboczy: `C:\_DEV\SportCamHUD-generic`, gałąź `main`.
- Zabezpieczono dane użytkownika i lokalne zmiany w `C:\_DEV\SportCamHUD_userdata_backup_p10_57b` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `%LOCALAPPDATA%\Programs\SportCamHUD`, skrót `SportCamHUD.lnk`, `def_layout.json`, `presets/`, `worktree.diff`, `git_status.txt`).
- Wykonano `git fetch origin` oraz aktualizację `main` przez fast-forward z `97646ae` do `765344292915d493e36698df2f8eb95e5d238bca`. Nie użyto `git reset --hard` ani `git clean`.
- Środowisko Python: `Python 3.14.7`.
- Zsynchronizowano runtime przez `py -3.14 tools/provision_runtime.py --vendors nvidia` (pobrano nową DLL NVIDIA Modern `telem_nvenc_native.dll`), a następnie zweryfikowano przez `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK`.
- Zweryfikowane hashe SHA-256 bibliotek NVIDIA (bez przebudowy DLL/PYD):
  - Modern (`runtime/nvidia/bin/telem_nvenc_native.dll`): `050b3d3d282b42e8c8192d85a0faae2aa93aafa75e2489092fcec3c6159d4bb1`
  - Pascal (`runtime/nvidia/bin/telem_nvenc_p400.dll`): `6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda`

---

## 2. Wydanie 1.17.3

Zwiększono numer wersji do `1.17.3` (`1.17.3.0`) bez dodatkowych zmian funkcjonalnych (commit `00846f386241fe11c08176f0cf8b26337c4b6360`):

| Plik | Zakres zmian |
| --- | --- |
| `src/version.py` | `APP_VERSION = '1.17.3'` |
| `pyproject.toml` | `version = "1.17.3"` |
| `tools/build_sfx_exe.py` | Domyślne `--name SportCamHUD-1.17.3-win64.exe` i `--file-version 1.17.3.0` |
| `README.md`, `README_PL.md` | Opis wydania `1.17.3` (naprawa awarii NVIDIA Native HEVC P7: dobór pierścienia buforów, zachowanie UHQ/lookahead/B-klatek, kontrola VRAM, czytelny komunikat przy braku capabilities/VRAM) oraz przykład budowy `1.17.3` |

- Testy kontrolne przed budową (`py -3.14 -m pytest -q tests/test_sfx_build_reproducibility.py tests/test_runtime_release_provisioning.py tests/test_app_bootstrap_contract.py`): **10 passed**.

---

## 3. Budowa i weryfikacja pakietów

Zbudowano ze zweryfikowanego commita `00846f386241fe11c08176f0cf8b26337c4b6360` przy użyciu `py -3.14 tools/build_portable_release.py` i `py -3.14 tools/build_sfx_exe.py` (`7061` plików, `1769.9 MB`, Python `3.14.7`):

| Artefakt | Rozmiar [B] | SHA-256 |
| --- | ---: | --- |
| `SportCamHUD-1.17.3-win64.exe` | 681 591 420 | `d146401c04de43a5d9fa263a6dc8751c62f07abbedd3934dbfb10a5b8b26871e` |
| `SportCamHUD-1.17.3-win64-portable.zip` | 681 375 844 | `e42a0bf49e34be6a69afb702986cf259ae1dd3c7f75a3139988e64c648e9d616` |
| `portable_manifest.json` | 896 448 | `b1bd097aa7f48768b027dd87556d8cd754a68dc3271904568aa1f79878a8610e` |
| `SHA256SUMS.txt` | 288 | `01328d6e628c3d0c8c3bae8fb92fc1fee140e18ac385ca31b483812e2935aeda` |

Weryfikacja pakietu i uruchomienia w izolowanym profilu:
- `runtime_dist_check.py --load-intel` (zarówno wbudowany `python.exe -s -E -B`, jak i `py -3.14` z `pefile`): `ok: true`, `manifest_files_checked: 25`, `native_imports_checked: 30`, `problems: []`, `intel_load.loaded: true`.
- Piny `key_sha256` w `portable_manifest.json`: NVIDIA Modern `050b3d3d…`, NVIDIA Pascal `6adff5fe…`, AMD `87ecec85…`, Intel `fcf2e445…`, Generic `12b048fe…` / `8b2e9790…` — zgodne.
- Podsystem PE instalatora `SportCamHUD-1.17.3-win64.exe` oraz trwałego stubu `SportCamHUD.exe`: `2` (`IMAGE_SUBSYSTEM_WINDOWS_GUI`, brak okna konsoli).
- `SportCamHUD-1.17.3-win64.exe --sfx-extract-only --sfx-verify=... --sfx-quiet`: `rc=0`, `0 B` stdout/stderr, `verify.json` `rc=0`, `missing=[]`.
- Uruchomienie `SportCamHUD.exe` w izolowanym profilu z czystym `PATH`: okno `'SportCamHUD v1.17.3 — 00846f3'`, zamknięcie `WM_CLOSE` → `rc=0`, `0 B` stdout/stderr, brak procesów potomnych.

*(Uwaga robocza podczas budowy: w pierwszej próbie pakowania uruchomienie `runtime_dist_check.py` na katalogu stage bez flagi `-B` przed spakowaniem ZIP wygenerowało pliki `python/Lib/__pycache__/*.pyc` spoza manifestu, co zostało natychmiast wykryte przez `--sfx-extract-only --sfx-verify`. Katalog `dist\release-1.17.3` został usunięty i przebudowany czysto od zera; kolejne uruchomienia `runtime_dist_check.py` wykonano po spakowaniu ZIP i z flagą `-B`.)*

---

## 4. Publikacja i weryfikacja publiczna (bez uwierzytelnienia)

- `git push origin main` (`7653442..00846f3`).
- Opublikowano regularne wydanie GitHub Release (`draft=False`, `prerelease=False`, `--latest`): `portable-1.17.3-00846f386241fe11c08176f0cf8b26337c4b6360`.
- `https://github.com/malcerz/SportCamHUD/releases/latest` (HTTP GET bez tokenu) → `200`, przekierowanie na tag `portable-1.17.3-00846f386241fe11c08176f0cf8b26337c4b6360`.
- `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest` (HTTP GET bez tokenu) → `200`, `tag_name="portable-1.17.3-00846f386241fe11c08176f0cf8b26337c4b6360"`, `draft=False`, `prerelease=False` (wskazuje wydanie aplikacji `1.17.3`, nie wydanie DLL).
- Publiczne pobranie bez uwierzytelnienia wszystkich 4 artefaktów (`SportCamHUD-1.17.3-win64.exe`, `SportCamHUD-1.17.3-win64-portable.zip`, `SHA256SUMS.txt`, `portable_manifest.json`) zakończone zgodnością rozmiaru i sum SHA-256 w 100%.

---

## 5. Pierwszy rzeczywisty test publicznego AutoUpdate (`1.17.2 → 1.17.3`)

W izolowanym profilu (`D:\_iso_p1057b`, niezależnym od danych użytkownika) pobrano i zainstalowano oficjalne wydanie `SportCamHUD-1.17.2-win64.exe` (SHA-256 `057fc8aa…`, DLL Modern `037a9ded…`), zasilone testowymi danymi użytkownika (kolejka eksportu, zmodyfikowany `def_layout.json`, zmodyfikowany wbudowany preset `cycling_dashboard_v1.json`, własny preset `my_custom_p1057b.json`, `telemetry_sync.json`, kafelki cache map i `app_preferences.json`), a następnie przeprowadzono pełną aktualizację w uruchomionym GUI `1.17.2` bezpośrednio z publicznego GitHub Releases (sterowanie przez Windows UI Automation):

| Sprawdzenie | Wynik | Szczegóły z obserwacji |
| --- | --- | --- |
| Wykrycie nowej wersji | **PASS** | Okno `SportCamHUD v1.17.2 — 97646ae` (`pid=17424`) automatycznie wykryło `1.17.3` po starcie z `api.github.com` |
| Wyświetlenie powiadomienia i opisu zmian | **PASS** | Baner: *„Dostępna aktualizacja SportCamHUD: 1.17.2 → 1.17.3 (rozmiar: 650.0 MB).”*; po kliknięciu *„Opis zmian”* rozwinięte Release Notes (`2195` znaków, zawiera `1.17.3` i `HEVC P7`) |
| Pobieranie w tle i pasek postępu | **PASS** | Po kliknięciu *„Aktualizuj”* obserwowano pasek postępu (`0..98%`, prędkość do `69.4 MB/s`, `612.5 MB / 650.0 MB`) |
| Weryfikacja SHA-256 | **PASS** | Etap *„Weryfikowanie…”* w GUI + w logu instalatora SFX: `payload sha256 OK e42a0bf49e34be6a69afb702986cf259ae1dd3c7f75a3139988e64c648e9d616` oraz `verify: rc=0, verified_ok=7058, missing=[], mismatch=[]` |
| Automatyczne zamknięcie i restart | **PASS** | Proces `1.17.2` (`pid=17424`) zamknął się (`exit code=0`), instalator SFX wykonał swap po wyjściu PID i uruchomił nową instancję (`pid=18412`, `relaunch startup verified`) |
| Faktyczna wersja `1.17.3` po restarcie | **PASS** | Okno `'SportCamHUD v1.17.3 — 00846f3'`, `.sfx_install.json`: `app_version="1.17.3"`, `source_commit="00846f386241fe11c08176f0cf8b26337c4b6360"` |
| Hash nowej DLL Modern (i Pascal) | **PASS** | Modern: `050b3d3d282b42e8c8192d85a0faae2aa93aafa75e2489092fcec3c6159d4bb1`; Pascal: `6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda` |
| Zachowanie ustawień, layoutów, presetów i kolejki | **PASS** | Wszystkie 6 obserwowanych plików (`export_queue.json`, `def_layout.json`, `cycling_dashboard_v1.json`, `my_custom_p1057b.json`, `telemetry_sync.json`, `sample_12_34.png`) mają identyczne SHA-256; `app_preferences.json` zachowało `ui_language="Polski"` i `custom_marker_p1057b="keep_me"` |
| Działanie istniejącego skrótu w menu Start | **PASS** | Skrót `SportCamHUD.lnk` (`-> SportCamHUD.exe`) uruchomił `'SportCamHUD v1.17.3 — 00846f3'` (`pid=36712`), zamknięcie `exit code=0` |
| Sprzątanie instalatora i plików tymczasowych | **PASS** | Katalog `updates/` pusty (`[]`), brak `.SportCamHUD.backup`, `.SportCamHUD.stage`, `.SportCamHUD.failed`, `tmp_leftovers: []` |
| Ponowne sprawdzenie aktualizacji (`up_to_date`) | **PASS** | *Ustawienia → Sprawdź aktualizacje*: dialog *„Zainstalowana jest najnowsza dostępna wersja SportCamHUD (1.17.3).”*, w `app_preferences.json`: `auto_update_last_status="up_to_date"` |

---

## 6. Stan końcowy i synchronizacja raportów

- Profil izolowany `D:\_iso_p1057b` został usunięty po zakończeniu testów; brak aktywnych procesów `SportCam*`.
- Zweryfikowano SHA-256 rzeczywistych plików użytkownika (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `%LOCALAPPDATA%\Programs\SportCamHUD`, skrót w menu Start, `def_layout.json`, `presets/`) względem kopii zapasowej `C:\_DEV\SportCamHUD_userdata_backup_p10_57b`: `Real user data diffs: []`.
- Zsynchronizowano raporty `RAPORT_GENERIC_P10_56J_NVIDIA_P7_RING_FIX.md` oraz `RAPORT_GENERIC_P10_57B_RELEASE_1_17_3_AUTOUPDATE.md` z gałęzią `reports` (`origin/reports`).
