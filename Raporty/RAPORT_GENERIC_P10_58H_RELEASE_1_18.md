# SportCamHUD — P10.58H: wydanie 1.18.0

Data: 2026-12-07 · Repozytorium: `<repo>\`, gałąź `main` · Wejście: `a808baa` → fast-forward `4772834` (P10.58G2) · Wynik: **`644463fa6d40ca1d1307f7276bb3d30a275d6026`** · Python 3.14.7

**STATUS: PASS.** Wydanie `1.18.0` zbudowane istniejącymi narzędziami, zweryfikowane (integralność, runtime, DLL wszystkich producentów, GUI bez konsoli, zachowanie danych przy aktualizacji, Insta360 Ace Pro w zainstalowanym pakiecie), opublikowane jako regularne GitHub Release `latest`, pobrane publicznie bez uwierzytelnienia ze zgodnym SHA-256 i wykryte przez AutoUpdate z kodu 1.17.5.

- **Release:** https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026
- **EXE:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026/SportCamHUD-1.18.0-win64.exe
- **Portable ZIP:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026/SportCamHUD-1.18.0-win64-portable.zip
- **SHA256SUMS.txt:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026/SHA256SUMS.txt
- **portable_manifest.json:** https://github.com/malcerz/SportCamHUD/releases/download/portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026/portable_manifest.json

## 1. Stan wejściowy i przygotowanie

- Warunek startowy: P10.58G2 (`4772834`) zakończone pozytywnie — raport G2: harness kolejki i normalna aplikacja zamykają się z `rc=0`, „brak blokady dla wydania 1.18”. `a6a08c8` jest przodkiem `origin/main`.
- `git fetch origin`; `main` było 3 commity za `origin/main` (`f3d98c8` P10.58E, `a6a08c8` P10.58G, `4772834` P10.58G2) → `git merge --ff-only origin/main` (`a808baa..4772834`). Bez `reset --hard`, bez `git clean`.
- Working tree: wcześniejsze lokalne zmiany (usunięte pliki `D`, nieśledzone raporty/artefakty) — nietknięte, brak kolizji z przychodzącymi zmianami (0 wspólnych ścieżek).
- Backup przed zmianami: `<katalog backupu>` — `git status`/diffstat/HEAD, `def_layout.json`, `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json` — JSON czytelne), `%LOCALAPPDATA%\SportCamHUD` (bez `cache`/`updates`), `def_layout.json`, `presets/` i `.sfx_install.json` zainstalowanej 1.17.5, skrót `SportCamHUD.lnk`, stara DLL Intel `fcf2e445`.
- Sprzęt: AMD Radeon (TM) Graphics (`VEN_1002&DEV_15E7`), jedna aktywna karta.

### 1.1 Runtime wg manifestu (bez przebudowy DLL/PYD)

| DLL | Wymagane | Przed | Po |
|---|---|---|---|
| AMD Native `telem_amd_native.dll` | `b3004eec` | `b3004eec` | `b3004eec457a08643b5b41d8e630bbce1429e2f52bdc215b74e3282fd38f6272` |
| Intel Native `telem_intel_native.dll` | `7cc71ac2` | **`fcf2e445` (stara)** | `7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9` — stara przeniesiona do backupu, nowa pobrana z wydania `intel-native-p10-58g-sdr` przez `provision_runtime.py --vendors intel` |
| NVIDIA Modern `telem_nvenc_native.dll` | `c7ca0ec8` | `c7ca0ec8` | `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a` |
| NVIDIA Pascal `telem_nvenc_p400.dll` | `82a5f0a4` | `82a5f0a4` | `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8` |

`py -3.14 -B tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` → **`provision: OK`** (`avdevice-63`/`avfilter-12` oznaczone `required: false`).

## 2. Zmiany (commit `644463f`)

| Plik | Zmiana |
|---|---|
| `src/version.py` | `APP_VERSION = '1.18.0'` |
| `pyproject.toml` | `version = "1.18.0"` |
| `tools/build_sfx_exe.py` | domyślne `--name SportCamHUD-1.18.0-win64.exe`, `--file-version 1.18.0.0` (wersja pakietu Windows) |
| `tools/build_portable_release.py` | piny `EXPECTED_SHA256` AMD `87ecec85→b3004eec`, Intel `fcf2e445→7cc71ac2` — builder odrzucał aktualne DLL zgodne z `runtime_manifest.json` (pozostałość po P10.58D/G); zmiana wyłącznie narzędzia wydania |
| `README.md`, `README_PL.md` | Insta360 Ace Pro w funkcjach (z zastrzeżeniem: inne modele niezweryfikowane, brak stitchingu/reframingu 360°), akapit wydania 1.18, polecenie budowy EXE 1.18.0 |

Zachowano końce linii plików (CRLF/LF/mixed) — diff ograniczony do zmienionych wierszy. Release Notes PL/EN opublikowano jako opis wydania GitHub (repozytorium nie ma osobnego pliku release notes). Nie deklarowano: obsługi wszystkich modeli Insta360, stitchingu, reframingu, materiałów pionowych 90/270 ani GPS Insta360.

Testy kontraktowe (bez pełnego pytest): `test_auto_update.py`, `test_runtime_release_provisioning.py`, `test_sfx_build_reproducibility.py`, `test_vendor_runtime_isolation.py`, `test_p10_58a_msix_store_compatibility.py`, `test_p10_54g_cuda_notice_and_version.py` → **41 passed, 1 failed**. Porażka `test_app_version_bumped_to_1_16` oczekuje `APP_VERSION == "1.16"` — przestarzały test, który nie przechodził już na 1.17.x; niezwiązany z wydaniem, pozostawiony bez zmian.

## 3. Budowa

```
py -3.14 -B tools/build_portable_release.py --commit 644463fa6d40ca1d1307f7276bb3d30a275d6026 --target dist\release-1.18.0\SportCamHUD
(ZIP: korzeń SportCamHUD/, deflate 6, posortowane ścieżki; .sha256)
py -3.14 -B tools/build_sfx_exe.py --zip ...portable.zip --sha256-file ...zip.sha256 --out-dir dist\release-1.18.0\exe --name SportCamHUD-1.18.0-win64.exe
```

Stage: `7064` pliki, `1770.0 MB`, `app_version=1.18.0`, Python 3.14.7, **0** katalogów `__pycache__`/`.pyc`. EXE: `file_version 1.18.0.0`, `build_id 1.18.0-644463f-21fd6808a2c77f26`.

| Artefakt | Rozmiar [B] | SHA-256 |
|---|---:|---|
| `SportCamHUD-1.18.0-win64.exe` | 681 644 910 | `1158e8c5d3f9782b274326c29c804275737afa58cec14740fc6e577a5bebe7d0` |
| `SportCamHUD-1.18.0-win64-portable.zip` | 681 429 334 | `21fd6808a2c77f2694a5eeadfd6970ef58d6fc7162d42c558e8cb034d652b972` |
| `portable_manifest.json` | 896 943 | `bc6cf37c0f9ed1711fb1f93d4dec85ebd3c893d6843da620d14b149c88684414` |
| `SHA256SUMS.txt` | 288 | `0cbe1b0d63e42e38f62f764fbbb39bfc43b6fc3979beea848c17f22058226085` |

## 4. Weryfikacja pakietów (izolowane profile na `<lokalny katalog testowy>`)

- ZIP: `7064` wpisy, `testzip()` bez błędów CRC, 0 plików `__pycache__`/`.pyc`.
- `tools/runtime_dist_check.py <stage> --load-intel` → `ok: true`, `manifest_files_checked: 25`, `native_imports_checked: 30`, `problems: []`, `intel_load.loaded: true`, `missing_exports: []`.
- `key_sha256` w `portable_manifest.json`: AMD `b3004eec`, Intel `7cc71ac2`, NVIDIA Modern `c7ca0ec8`, NVIDIA Pascal `82a5f0a4`, Generic `12b048fe` / `8b2e9790`, GPMF `178ad2de`, telemetry_parser `32e8a0a2` — zgodne z manifestem.
- Kontrola prywatności pakietu: 0 trafień nazw użytkownika, ścieżek lokalnych, nazw nagrań/FIT w `portable_manifest.json` i plikach tekstowych pakietu.
- Podsystem PE: instalator EXE `2`, `SportCamHUD.exe` (zainstalowany) `2` (GUI); `python.exe` `3` uruchamiany z `CREATE_NO_WINDOW`.
- **Czysta instalacja** (`--sfx-extract-only --sfx-verify --sfx-quiet`, izolowane `APPDATA`/`LOCALAPPDATA`/`USERPROFILE`/`SPORTCAMHUD_INSTALL_DIR`/`SPORTCAMHUD_START_MENU_DIR`, czysty `PATH`): `rc=0`, `0 B` stdout/stderr, `verified_ok=7063`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]`, `.sfx_install.json` `app_version=1.18.0`, `source_commit=644463f…`, skrót menu Start utworzony w katalogu izolowanym.
- **Aktualizacja 1.17.5 → 1.18.0**: instalacja 1.17.5 (`verified_ok=7060`), modyfikacja danych użytkownika, instalacja 1.18.0: `rc=0`, `verified_ok=7061`, `missing=[]`, `mismatch=[]`, `user_preserved=["def_layout.json","presets/cycling_dashboard_v1.json"]`, `files_kept_user` + własny preset; **7/7** plików użytkownika z identycznym SHA-256 (`def_layout.json`, zmodyfikowany preset wbudowany, własny preset, `app_preferences.json`, `export_queue.json`, kafelek cache map, plik w `%LOCALAPPDATA%\SportCamHUD\cache`); brak `.SportCamHUD.backup`/`.stage`.
- **Start GUI bez konsoli** (zainstalowany `SportCamHUD.exe`, izolowany profil, czysty `PATH`): okno `SportCamHUD v1.18.0 — 644463f` po `12.6 s`, brak widocznego okna `ConsoleWindowClass`, `WM_CLOSE` → `rc=0`, `0 B` stdout/stderr, brak pozostałych procesów potomnych.

### 4.1 Insta360 Ace Pro w zainstalowanym pakiecie 1.18.0

Kanoniczna sonda `tools/hud_load_probe.py` (kopia bez zmian, `PROBE_ROOT` = katalog instalacji, wbudowany `python.exe -s -E -B`, kod `src` z instalacji, izolowany profil, zimny cache) + wrapper odczytujący stan kontrolera przed zamknięciem. Materiał: oryginalny MP4 z `<katalog z nagraniem>\` (Insta360 Ace Pro, HEVC Main 8-bit 3840×2160, BT.709 Full, rotacja 180°), czytany bezpośrednio, bez FIT.

| Kontrola | Wynik |
|---|---|
| Inspektor MP4 | `camera: Insta360 Ace Pro`, `camera_source: Insta360 trailer, firmware v1.0.80_build1`, data nagrania z `creation_time` (UTC+1) |
| Telemetria | `camera_make=Insta360`, `camera_model=Ace Pro`, `firmware=v1.0.80_build1`, schema `insta360_trailer_v3`, decoder `insta360`; gyro/accel `295 244`, kwaterniony `73 811`, ISO `44 201`, EXP `44 236`, GPS kamery `0` |
| Wskaźniki GUI | `exposure_text=True (source=gpmf)`, `iso_text=True`, `lean_indicator=True (source=imu)`; `temp_text=False` (brak danych — oczekiwane) |
| Lean | `state=ready`, `samples=73811`, przygotowanie w tle 337 ms |
| Ładowanie | zakładka Projekt + HUD gotowy po `10.4 s` (cache MISS, telemetria 4.2 s); ponownie po `5.4 s` (cache **HIT** 0.62 s) |
| Zamknięcie sondy | `[HUD PROBE] shutdown complete`, `rc=0` (oba przebiegi) |

Uwagi: komunikaty `init_hw_device d3d11va=intel_probe… vendor_id=0x8086` to nieudana (oczekiwanie) sonda Intel na maszynie AMD, bez wpływu na wynik. Sonda raportuje `progress_monotonic=false` — obserwacja bez wpływu na wydanie, niebadana (poza zakresem). Nie wykonywano eksportów (zgodnie z zadaniem: bez powtarzania P10.58C–G).

## 5. Publikacja

- `git push origin main` → `4772834..644463f`.
- `gh release create portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026 --target 644463f… --latest` — tytuł `SportCamHUD 1.18.0 (644463f)`, `draft=false`, `prerelease=false`, 4 pliki `uploaded`, digesty GitHub zgodne z lokalnymi SHA-256.
- Bez tokenu: `GET api.github.com/repos/malcerz/SportCamHUD/releases/latest` → `200`, `tag_name=portable-1.18.0-644463f…`, `assets=4`; `github.com/.../releases/latest` → `200` na tag 1.18.0.
- Publiczne pobranie wszystkich 4 plików (bez uwierzytelnienia, host `release-assets.githubusercontent.com`): rozmiary = API, **4/4 SHA-256 zgodne**, `SHA256SUMS.txt` zgodny z pobranymi plikami.
- **AutoUpdate z 1.17.5:** rzeczywisty kod `src/auto_update.py` pakietu 1.17.5 (jego `python.exe`, izolowany profil, publiczne API): `AutoUpdateManager(current_version="1.17.5").check_now()` → `update_available`, `available_version=1.18.0`, `asset_name=SportCamHUD-1.18.0-win64.exe`, `asset_size=681644910`, `sha256_url=…/SHA256SUMS.txt`; `download_and_verify()` → plik `681 644 910 B`, SHA-256 `1158e8c5…`, `verify_sfx_executable → (True, "")`. Instalatora nie uruchamiano. Mechanizm AutoUpdate bez zmian.

## 6. Stan końcowy i dane użytkownika

- Prawdziwe dane użytkownika porównane z backupem: `app_preferences.json`, `export_queue.json`, `def_layout.json` i `.sfx_install.json` zainstalowanej 1.17.5, skrót `SportCamHUD.lnk`, repozytoryjny `def_layout.json` — **identyczne**. Wszystkie testy instalacji działały w izolowanych profilach.
- Zainstalowana u użytkownika wersja pozostaje `1.17.5` (AutoUpdate zaproponuje 1.18.0).
- Działający od 2026-12-04 proces Pythona innego narzędzia (`verify_real_native_dialogs.py`) — niezwiązany z zadaniem, pozostawiony.
- Artefakty lokalne: `dist\release-1.18.0` (pakiety), dowody JSON/logi w `<lokalny katalog testowy>` (duże instalacje testowe i pobrania usunięte po weryfikacji).

## 7. Raporty (gałąź `reports`)

Zsynchronizowano z `origin/reports` (osobny worktree, lokalny klon raportów nietknięty) zanonimizowane raporty **P10.58E, P10.58F, P10.58G, P10.58G2 i P10.58H** (usunięte ścieżki lokalne, udział LAN i adres IP, katalogi backupu/testów, linki `<lokalny plik>). P10.58C i P10.58D były już na `origin/reports`.

## 8. Ograniczenia i ryzyko

- NOT TESTED na tej maszynie: sprzętowe ścieżki NVIDIA/Intel (brak sprzętu; DLL zweryfikowane hashami, Intel ładowany przez `runtime_dist_check`). Eksporty nie były powtarzane (P10.58C–G).
- Insta360: zweryfikowano wyłącznie Ace Pro; GPS, 90/270°, inne modele — NOT TESTED (bez deklaracji w README/Release Notes).
- Ryzyko regresji niskie: zmiany kodu ograniczone do numeru wersji; narzędzie wydania zaktualizowane tylko o piny zgodne z manifestem.
- Nie rozpoczęto migracji LGPL, nie budowano MSIX, licencja bez zmian. VBR, NUT, PTS/DTS i LIVE MUX bez zmian; brak wydzielania audio.

## 9. ntfy

Wysłano na temat `MalcerzPOP` (id `OCYM5bAzeatZ`): status PASS, commit `644463f`, wynik weryfikacji, link do wydania 1.18.0 i ścieżka raportu; bez danych prywatnych.
