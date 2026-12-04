# RAPORT — P10.57F: wydanie SportCamHUD 1.17.5

**Data:** 2026-12-04 · **Gałąź:** `main` · **Katalog:** `C:\_DEV\SportCamHUD-generic` · **Środowisko:** `Python 3.14.7` (`py -3.14`)

**Status końcowy: PASS** (zbudowano i opublikowano regularne wydanie `1.17.5` jako `latest` na GitHub Releases, zweryfikowano publiczne pobieranie bez uwierzytelnienia, zgodność SHA-256, integralność pakietów, uruchomienie GUI bez okna konsoli, zachowanie danych użytkownika podczas aktualizacji oraz wykrywanie `1.17.5` przez mechanizm AutoUpdate z `1.17.4`; zgodnie z zakresem zadania nie wykonywano testów eksportowych, benchmarków, pełnego `pytest` ani powtórnych pełnych testów AutoUpdate/rollbacku).

- **Końcowy commit na `main`:** `78ea263352e6366564c2a6601bb9f5d381be480a` (`78ea263`)
- **Wydanie GitHub Releases (`latest`):** https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a
- **Bezpośredni link do pobrania EXE:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a/SportCamHUD-1.17.5-win64.exe
- **Bezpośredni link do pobrania Portable ZIP:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a/SportCamHUD-1.17.5-win64-portable.zip
- **Bezpośredni link do `SHA256SUMS.txt`:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a/SHA256SUMS.txt
- **Bezpośredni link do `portable_manifest.json`:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a/portable_manifest.json

---

## 1. Przygotowanie i synchronizacja runtime

- Zabezpieczono dane użytkownika i lokalne zmiany drzewa roboczego w `C:\_DEV\SportCamHUD_userdata_backup_p10_57f` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `%LOCALAPPDATA%\Programs\SportCamHUD`, skrót `SportCamHUD.lnk`, `def_layout.json`, `presets/`, `git_status.txt`, `worktree.diff`). Nie użyto `git reset --hard`, `git clean` ani zbiorczego `git add .`.
- Wykonano `git fetch origin` oraz aktualizację `main` przez fast-forward z `f5cb48e` do wymaganego minimum `3de074cee97ebbcd5ab3f4cd6703db26b0d06ac0` (`3de074c`).
- Zsynchronizowano i zweryfikowano wszystkie biblioteki runtime zgodnie z `runtime/runtime_manifest.json` poleceniem `py -3.14 -B tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` oraz `--check` → `provision: OK` (`rc=0`; pobrano zaktualizowane biblioteki NVIDIA Modern i Pascal).
- Zweryfikowane hashe SHA-256 bibliotek NVIDIA (bez przebudowy DLL/PYD):
  - **Modern (`runtime/nvidia/bin/telem_nvenc_native.dll`):** `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a`
  - **Pascal (`runtime/nvidia/bin/telem_nvenc_p400.dll`):** `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8`

---

## 2. Wydanie `1.17.5`

Zwiększono numer wersji do `1.17.5` (`1.17.5.0`) bez wprowadzania dodatkowych zmian funkcjonalnych (commit `78ea263352e6366564c2a6601bb9f5d381be480a`):

| Plik | Zakres zmian |
| --- | --- |
| `src/version.py` | `APP_VERSION = '1.17.5'` |
| `pyproject.toml` | `version = "1.17.5"` |
| `tools/build_sfx_exe.py` | Domyślne `--name SportCamHUD-1.17.5-win64.exe` oraz `--file-version 1.17.5.0` |
| `README.md`, `README_PL.md` | Opis wydania `1.17.5` (naprawa nakładki HUD po kolejce, zgodność wskazówki prędkościomierza NVIDIA Modern/Pascal, synchronizacja kolejki i eliminacja race condition/busy, walidacja po STOP i Retry, zachowanie kolejki przy zamykaniu/anulowaniu zamknięcia) oraz aktualizacja przykładu budowy EXE |

- Zakres wydania `1.17.5` (zweryfikowany w P10.57D, D2, D3 i E):
  - naprawa zawieszonej nakładki przygotowania HUD po zakończeniu kolejki;
  - zgodność wyglądu wskazówki prędkościomierza z podglądem na NVIDIA Modern (`c7ca0ec8`) i Pascal (`82a5f0a4`);
  - naprawa synchronizacji kolejki eksportu;
  - eliminacja podwójnego uruchamiania zadań i błędów `busy` wynikających z race condition;
  - poprawna walidacja pliku wyjściowego po `STOP` i `Retry`;
  - poprawne zachowanie kolejki przy zamykaniu aplikacji oraz anulowaniu zamknięcia.
- Szybki test kontraktu przed budową (`py -3.14 -B -m pytest -q tests/test_sfx_build_reproducibility.py tests/test_runtime_release_provisioning.py tests/test_app_bootstrap_contract.py`): **10 passed in 5.00s** (`rc=0`).
- Zachowano VBR, NUT, PTS/DTS oraz LIVE MUX; brak wydzielania audio do plików pośrednich.

---

## 3. Kompilacja i weryfikacja pakietów

Zbudowano ze zweryfikowanego commita `78ea263352e6366564c2a6601bb9f5d381be480a` narzędziami `tools/build_portable_release.py` (z flagą `-B`) i `tools/build_sfx_exe.py` (`7061` plików, `1769.9 MB`, Python `3.14.7`):

| Artefakt | Rozmiar [B] | SHA-256 |
| --- | ---: | --- |
| `SportCamHUD-1.17.5-win64.exe` | 681 600 130 | `b45d07d986f0d4a50e0f586a0db45f27fd93d039b81c7d21e2417801ef200d33` |
| `SportCamHUD-1.17.5-win64-portable.zip` | 681 384 554 | `e3e8e38abba2d7c55eea35ec2eb6c3d6b0526323f15bfda805945d60d8f80284` |
| `portable_manifest.json` | 896 453 | `72146fff6927e8d36abfbe18ecae20a11e7edcd3033d4db02c692b02890e3380` |
| `SHA256SUMS.txt` | 288 | `b731f54bf977c5b7bb4eee4fc772b102d4449450cb1ab10938c18871b1a9c5ef` |

Weryfikacja pakietów i uruchomienia w izolowanym środowisku:
- Kontrola zawartości `SportCamHUD-1.17.5-win64-portable.zip`: `7061` plików, `0` plików `__pycache__` / `.pyc` spoza manifestu, `testzip()` bez błędów CRC.
- `runtime_dist_check.py --load-intel` (zarówno przez wbudowany `python.exe -s -E -B`, jak i systemowy `py -3.14 -B` z `pefile`): `ok: true`, `manifest_files_checked: 25`, `native_imports_checked: 30`, `problems: []`, `intel_load.loaded: true` (po uruchomieniu wbudowanego checku posprzątano wygenerowane przez `load_intel` podprocesowe `__pycache__` z katalogu roboczego stage).
- Piny `key_sha256` w `portable_manifest.json`: NVIDIA Modern `c7ca0ec8…`, NVIDIA Pascal `82a5f0a4…`, AMD `87ecec85…`, Intel `fcf2e445…`, Generic `12b048fe…` / `8b2e9790…` — zgodne.
- Podsystem PE instalatora `SportCamHUD-1.17.5-win64.exe`, stubu kompilacji oraz rozpakowanego `SportCamHUD.exe`: `2` (`IMAGE_SUBSYSTEM_WINDOWS_GUI`, brak okna konsoli).
- `SportCamHUD-1.17.5-win64.exe --sfx-extract-only --sfx-verify=... --sfx-quiet`: `rc=0`, `0 B` stdout/stderr, `verified_ok=7060`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]`, `.sfx_install.json` (`app_version="1.17.5"`, `source_commit="78ea263352e6366564c2a6601bb9f5d381be480a"`).
- Uruchomienie `SportCamHUD.exe` w izolowanym profilu z czystym `PATH`: okno GUI `'SportCamHUD v1.17.5 — 78ea263'`, zamknięcie `WM_CLOSE` → `rc=0`, `0 B` stdout, `0 B` stderr.
- Weryfikacja zachowania danych użytkownika podczas aktualizacji (`1.17.4` → `1.17.5` w izolowanym katalogu): `rc=0`, `verified_ok=7058`, `missing=[]`, `mismatch=[]`, `user_preserved=["def_layout.json", "presets/cycling_dashboard_v1.json"]`; wszystkie 6 testowych plików użytkownika (`def_layout.json`, zmodyfikowany preset wbudowany, własny preset, `app_preferences.json`, `export_queue.json`, kafelek cache map) zachowały identyczne sumy SHA-256. *(Uwaga techniczna: przy próbie uruchomienia aktualizacji z opóźnieniem ~88 ms po wyjściu procesu GUI z tego samego katalogu wystąpił przejściowy lock systemu plików `Odmowa dostępu` na `installDir`; powtórne uruchomienie aktualizacji zakończyło się pełnym powodzeniem `rc=0`.)*

---

## 4. Publikacja i weryfikacja publicznych endpointów

- `git push origin main` (`3de074c..78ea263`).
- Opublikowano regularne wydanie GitHub Release (`draft=False`, `prerelease=False`, `--latest`): `portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a`.
- `https://github.com/malcerz/SportCamHUD/releases/latest` (HTTP GET bez tokenu) → `200`, przekierowanie na tag `portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a`.
- `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest` (HTTP GET bez tokenu) → `200`, `tag_name="portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a"`, `draft=False`, `prerelease=False`, `assets=4`.
- Publiczne pobranie bez uwierzytelnienia wszystkich 4 artefaktów (`SportCamHUD-1.17.5-win64.exe`, `SportCamHUD-1.17.5-win64-portable.zip`, `SHA256SUMS.txt`, `portable_manifest.json`) → 100% zgodność rozmiaru i SHA-256; `auto_update.verify_sfx_executable` na pobranym EXE → `True`.
- Wykrywanie aktualizacji przez mechanizm AutoUpdate w `1.17.4` (`auto_update.parse_release_payload(latest_json, current_version="1.17.4")`): `('update_available', available_version='1.17.5', asset_name='SportCamHUD-1.17.5-win64.exe', asset_size=681600130)`.

---

## 5. Stan końcowy, dane użytkownika i synchronizacja raportów

- Zabezpieczone dane użytkownika (`def_layout.json`, `presets/`, `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, skrót `SportCamHUD.lnk`) zostały zweryfikowane względem kopii `C:\_DEV\SportCamHUD_userdata_backup_p10_57f` (skrót `SportCamHUD.lnk` przywrócono z kopii zapasowej; w `%LOCALAPPDATA%\SportCamHUD\logs\sfx_launcher.log` pojawił się wyłącznie nowy wpis z uruchomienia zainstalowanej kopii `1.17.2` przez użytkownika o `21:32:52`).
- Zsynchronizowano brakujące raporty `P10.57D`, `P10.57D2`, `P10.57D3` oraz `P10.57F` z gałęzią `reports` (`origin/reports`, w tym fast-forward do `892cb61` zawierającego `P10.57E`).
- Wysłano powiadomienie `ntfy` na kanał `MalcerzPOP`.
