# SportCamHUD — P10.60D2: Release Candidate `1.19.2`

> Data: **2026-12-17**  
> Baza publiczna `1.19.1`: `6d023d250d3f17cc6d5afc00f8c219300533d4c6`  
> Baza poprawki profili `P10.60D1`: `4f7d3963cecc1a908002f7e35812aa11c08d9ce9`  
> Lokalny commit RC `1.19.2` na `main` (niewypchnięty): `57f3de2acbe080afc0f35b5548f06158528897b8` (`57f3de2`)  
> Katalog RC: `SportCamHUD-1.19.2-RC`

---

## Decyzje końcowe (GO / NO-GO)

| Kanał | Decyzja | Uzasadnienie |
| --- | --- | --- |
| **EXE (`SportCamHUD-1.19.2-win64.exe`)** | **GO** | Spójność bajtowa ładunku z `win64.zip`, `runtime_dist_check` OK, udany test izolowanej aktualizacji `1.19.1 → 1.19.2` z zachowaniem profili, układu, preferencji i kolejki oraz startem nowego paska profili. Publikacja wstrzymana zgodnie z poleceniem. |
| **Portable (`SportCamHUD-1.19.2-win64.zip`)** | **GO** | CRC 6596/6596 OK, `runtime_dist_check` OK, udany start GUI `1.19.2` w izolowanym profilu z potwierdzonym `sc_h_d3d11_generic.dll` (`8cd36776...`). Publikacja wstrzymana zgodnie z poleceniem. |
| **MSIX LocalDev (`LocalDev/SportCamHUD-1.19.2.0-x64.msix`)** | **GO (testy lokalne)** | Aktualizacja w miejscu `1.19.1.1 → 1.19.2.0` zakończona kodem `0` przy `Store data diff = 0`, poprawna migracja przyrostowa `hud_profiles` po znaczniku `v2`, walidacja GUI i rzeczywisty 60-klatkowy eksport `Generic D3D11` (`LIVE MUX`, `ffprobe` OK) pod realną tożsamością pakietową. |
| **MSIX Microsoft Store (`Store/SportCamHUD-1.19.2.0-x64.msix`)** | **NO-GO (do publikacji w Store)** | Pakiet techniczny bez tożsamości z Partner Center (`Name`, `Publisher`, `PublisherDisplayName`), WACK zablokowany brakiem uprawnień Administratora (`NOT TESTED / BLOCKED`), otwarta decyzja dot. bramki zgody na kafelki map (Policy 10.5), publicznego URL polityki prywatności oraz deklaracji GPLv3/kodeków/linku wsparcia (Policy 10.8). |

---

## 1. Stan wejściowy, zabezpieczenie danych i zmiany w kodzie

1. Wykonano `git fetch origin` i potwierdzono bazę `4f7d3963cecc1a908002f7e35812aa11c08d9ce9` nad publicznym wydaniem `1.19.1` (`6d023d250d3f17cc6d5afc00f8c219300533d4c6`). Nie używano `git reset --hard` ani `git clean`.
2. Wykonano niezależny backup danych użytkownika (`AppData\Roaming\SportCamHUD`, `AppData\Local\SportCamHUD` z konfiguracją, sesją, logami i `Store`, a także `def_layout.json`) wraz z listą kontrolną SHA-256. Po wszystkich testach zweryfikowano identyczność chronionych plików `Store` (`app_preferences.json` i `config/def_layout.json`).
3. Zidentyfikowano i naprawiono dwa błędy przed finalnym commitem RC (`57f3de2`):
   - **`src/msix_runtime.py`:** dodano przyrostową migrację `hud_profiles` również wtedy, gdy znacznik `.migrated_from_github_v2.json` już istnieje, a plik `Store/app_preferences.json` nie posiada jeszcze klucza `"hud_profiles"`. Istniejące preferencje Store (język, motyw, katalog eksportu, `startup_preset` itd.) oraz istniejący klucz `hud_profiles` (w tym pusta lista `[]`) nie są nigdy nadpisywane; dodano helper `_atomic_replace_json` i test regresji w `tests/test_p10_58a_msix_store_compatibility.py`.
   - **`src/gui/qt/widgets/data_stream_bar.py`:** podczas usuwania kafelków w `DataStreamBar.on_presets_changed` dodano `tile.hide()` i `tile.setParent(None)` przed `tile.deleteLater()`, eliminując widoczne artefakty poprzednich kafelków (ghost tiles) zasłaniające przycisk `+` i zachowujące stary motyw po usunięciu profilu lub zmianie motywu.
4. Podniesiono wersję i zaktualizowano dokumentację wydania (`1.19.2`):
   - `src/version.py` (`APP_VERSION = '1.19.2'`),
   - `SOURCE_PROVENANCE_MANIFEST.json`, `CHANGELOG.md`, `README.md`, `README_PL.md`.

---

## 2. Końcowa kontrola profili HUD (pełne procesy GUI i motywy)

1. **Testy automatyczne po ostatniej zmianie (`DataStreamBar` + `msix_runtime`):**
   - `$env:QT_QPA_PLATFORM='offscreen'; $env:PYTHONUTF8='1'; py -3.14 -m pytest -v tests/test_p10_59ux_indicator_and_preset_panel.py tests/test_p10_58a_msix_store_compatibility.py` → **21/21 PASSED** (`5.76 s`, kod `0`), w tym nowy test przyrostowej migracji `hud_profiles` po znaczniku `v2` z zachowaniem preferencji Store.
   - Wcześniejszy zestaw zgodności licencyjnej i provisioningu (`test_p10_58a_msix_store_compatibility.py`, `test_p10_59l_license_compliance.py`, `test_runtime_release_provisioning.py`) → **24/24 PASSED** (`17.91 s`, kod `0`).
2. **Test wieloprocesowy pełnego okna aplikacji (`MainWindow` + `AppController` + `DataStreamBar` w 3 oddzielnych procesach OS, widoczna platforma Windows Qt):**
   - **Proces 1 (`rc=0`):** jednorazowe przeniesienie `LegacyPreset` z katalogu `presets/`, zapis układu przyciskiem **Zapisz profil...** bez automatycznego dopisania kafelka, dodanie przez `+` trzech profili (`Profil 1`, zewnętrzny `Profil 2`, `Profil 3`), usunięcie `LegacyPreset` przyciskiem `−` z zachowaniem jego pliku `.json` w `presets/` i potwierdzenie dokładnych ścieżek oraz kolejności `["Profil 1", "Profil 2", "Profil 3"]` w `app_preferences.json["hud_profiles"]`.
   - **Proces 2 (`rc=0`, pełny restart procesu):** pomimo fizycznej obecności `LegacyPreset.json` i `SavedOnly.json` w `presets/`, żaden usunięty lub nieprzypięty profil nie pojawił się ponownie; zachowano kolejność i ścieżki `["Profil 1", "Profil 2", "Profil 3"]`; następnie usunięto zewnętrzny `Profil 2` z listy (plik pozostał na dysku).
   - **Proces 3 (`rc=0`, kolejny pełny restart procesu):** zachowana lista `["Profil 1", "Profil 3"]` i brak ponownego pojawienia się `LegacyPreset` ani `Profil 2`.
3. **Rzeczywiste zrzuty GUI z trzema profilami (motyw Ciemny i Jasny, po naprawie ghostingu kafelków):**
   - Ciemny motyw — pełne okno: ![Okno główne SportCamHUD (ciemny motyw, 3 profile)](P10_60D2_assets/gui_main_dark_3_profiles.png)
   - Jasny motyw — pełne okno: ![Okno główne SportCamHUD (jasny motyw, 3 profile)](P10_60D2_assets/gui_main_light_3_profiles.png)
   - Ciemny motyw — pasek profili: ![Pasek profili HUD (ciemny motyw, 3 profile)](P10_60D2_assets/gui_bar_dark_3_profiles.png)
   - Jasny motyw — pasek profili: ![Pasek profili HUD (jasny motyw, 3 profile)](P10_60D2_assets/gui_bar_light_3_profiles.png)

---

## 3. Zbudowane pakiety `1.19.2` RC (`Python 3.14.7`, commit `57f3de2`)

Nie przebudowywano żadnych komponentów natywnych (`DLL`, `PYD`, `FFmpeg`, `libmpv`). Wykorzystano opublikowany runtime `1.19.1` (`sc-h-d3d11-generic-p10-59l10b-8cd36776`, `sc_h_d3d11_generic.dll` = `120 320` B, SHA-256 `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`).

| Artefakt w `SportCamHUD-1.19.2-RC` | Rozmiar [B] | SHA-256 |
| --- | ---: | --- |
| `SportCamHUD-1.19.2-win64.exe` | `472 842 849` | `003bea2d42e74e4068e2a6901dae0f76ec197de5a51e5e2e5156965875485dd0` |
| `SportCamHUD-1.19.2-win64.zip` | `472 627 273` | `65732ec46186e13ef62c9020ce317a3e72e1c91515bfa36632b089d3e080cc82` |
| `LocalDev/SportCamHUD-1.19.2.0-x64.msix` (podpisany `4D05812F...`) | `448 017 281` | `6ada545239f3b804ebe8c465bd33f3427104b1bd759b2579bfa19ed5aab6b733` |
| `Store/SportCamHUD-1.19.2.0-x64.msix` (wariant techniczny niepodpisany) | `448 168 008` | `b192c53daa9c0af0472bb75635a6c33223b43823b1f8f8c347bc310aa5c73356` |
| `CorrespondingSource/SportCamHUD-1.19.2-57f3de2-source.zip` (`5881` plików) | `96 042 259` | `9872f544cb96dfe389ec11984087a4876a47cb6482a69bc95838c5d94999f2c4` |
| `SHA256SUMS.txt` (`133` wpisy) | — | `c82a049bd3164b59d61d2ac1be7f7920a57e38f841ff8750433f5a1ea49be412` |

- `runtime_dist_check.py`:
  - drzewo robocze (`--dev-tree --load-intel`): `OK` (`manifest_files_checked=27`, `native_imports_checked=32`, `problems=[]`),
  - czysty staging portable i stage `LocalDev`: `OK` (`manifest_files_checked=26`, `native_imports_checked=30`, `problems=[]`),
  - `create_corresponding_source_archives.py`: `ready_for_gpl_binary_release: true`, `blocked_binaries: []`, `blocked_assets: []`.

---

## 4. Minimalna walidacja pakietów, aktualizacji i MSIX

1. **Integralność EXE, ZIP i MSIX (`integrity.json`):**
   - `SportCamHUD-1.19.2-win64.zip`: `testzip()` OK (`6596` plików).
   - `SportCamHUD-1.19.2-win64.exe`: ładunek ZIP zgodny **bajt w bajt** z `SportCamHUD-1.19.2-win64.zip` (`exe_payload_exact_match: true`).
   - `Store/SportCamHUD-1.19.2.0-x64.msix` (`6666` wpisów) oraz `LocalDev/SportCamHUD-1.19.2.0-x64.msix` (`6668` wpisów): `testzip()` OK, wszystkie sumy `portable_manifest.json` zgodne, `sc_h_d3d11_generic.dll` = `8cd36776...`.
2. **Uruchomienie GUI z gotowego pakietu portable ZIP:** `rc=0` (`APP_VERSION == 1.19.2`, czyste zamknięcie okna i procesów).
3. **Izolowany test aktualizacji SFX EXE `1.19.1 → 1.19.2`:**
   - Instalacja `1.19.1` (`rc=0`) → utworzenie prywatnego `def_layout.json`, `export_queue.json`, starszych presetów `Legacy_Road.json` / `Legacy_MTB.json` oraz `app_preferences.json` (Polski, Ciemny, katalog eksportu) → aktualizacja przez `SportCamHUD-1.19.2-win64.exe --sfx-quiet --sfx-update` (`rc=0`).
   - Identyczne sumy SHA-256 `def_layout.json`, `export_queue.json` i plików `presets/*.json` po aktualizacji; zachowane preferencje.
   - Start GUI po aktualizacji (`rc=0`): potwierdzono przycisk `Zapisz profil...`, jednorazowe zasianie starszych profili, dodanie zewnętrznego profilu przez `+`, usunięcie `Legacy_Road` z listy przy zachowaniu pliku na dysku oraz trwałość listy po ponownym uruchomieniu pełnego procesu (`rc=0`).
4. **Aktualizacja zainstalowanego `SportCamHUD.LocalDev` MSIX (`1.19.1.1 → 1.19.2.0`) i walidacja pod tożsamością pakietową:**
   - `Add-AppxPackage` zakończony kodem `0`: zainstalowano `SportCamHUD.LocalDev_1.19.2.0_x64__qd1bkbsbzd9mc` (`Status = Ok`, `SignatureKind = Developer`); kontrola SHA-256 danych `Store` przed i po aktualizacji wykazała `diff count = 0`.
   - Uruchomienie wewnątrz `WindowsApps` przez `Invoke-CommandInDesktopPackage` (w izolowanym sandboxie `Store`):
     - `GetCurrentPackageFullName() == SportCamHUD.LocalDev_1.19.2.0_x64__qd1bkbsbzd9mc`, `channel = "microsoft_store"`, `is_store_managed_updates() == True`, `APP_VERSION == "1.19.2"`, `build_meta.commit == "57f3de2"`.
     - **Migracja przyrostowa po znaczniku `v2`:** przy istniejącym `.migrated_from_github_v2.json` i preferencjach Store bez klucza `hud_profiles`, migracja dopisała wyłącznie `hud_profiles` (kopiując brakujący preset z GitHub `presets/` do `Store/presets/` i zachowując zewnętrzną ścieżkę), **nie nadpisując** istniejących preferencji Store (`ui_language`, `ui_theme`, `default_export_dir`).
     - **Rzeczywisty eksport pod tożsamością pakietową:** kanoniczny zestaw `GX020079.MP4` + `GX020079.fit` (4K HLG → 1080p, 60 klatek, `Generic D3D11`, `LIVE MUX`), `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `fallback_reason=none`, `finish_rc=0`, `frames_decoded=60`, `frames_encoded=60`, `[GENERIC D3D11 LIVE MUX] audio=retained_segments_live`. `ffprobe` potwierdził `hevc` (`Main 10`, `1920x1080`, `yuv420p10le`, `arib-std-b67`/`bt2020`, `Display Matrix rotation=-180`, `60` klatek, `2.002s`) oraz `aac` (`LC`, `48000 Hz`, `stereo`, `95` ramek, `2.002s`).
     - `temp_audio_files_found=[]`, `windowsapps_write_attempts=[]`, `github_requests=[]`, brak pozostawionych procesów `WindowsApps` (`Count=0`).

---

## 5. Microsoft Store i WACK

1. Zaktualizowano materiały Store w `SportCamHUD-1.19.2-RC/Store/`:
   - `PARTNER_CENTER.md`, `STORE_LISTING_PL_EN.md`, `PRIVACY_PL_EN.md`, `RUNFULLTRUST_JUSTIFICATION.md`, `AppxManifest.xml`, `Assets/` oraz odświeżone zanonimizowane zrzuty ekranu `04_settings_store_dark_en.png` i `05_settings_store_light_pl.png` z widoczną wersją `1.19.2` i komunikatem Store.
2. **WACK (`appcert.exe`):** status **NOT TESTED / BLOCKED** — bieżąca sesja nie posiada uprawnień Administratora (`IsAdmin=False`), a `appcert.exe` wymaga podniesienia uprawnień UAC. Przygotowano zaktualizowany skrypt `SportCamHUD-1.19.2-RC\LocalDev\Run_WACK_Admin.ps1`.
   - **Instrukcja dla właściciela:**
     1. Zamknij wszystkie okna SportCamHUD.
     2. Otwórz **Windows PowerShell jako Administrator** (zaakceptuj monit UAC).
     3. Wykonaj:
        ```powershell
        powershell -ExecutionPolicy Bypass -File ".\LocalDev\Run_WACK_Admin.ps1"
        ```
     4. Sprawdź wynik XML i `WACK_SUMMARY.md` w podkatalogu `LocalDev\WACK_Results\` wewnątrz katalogu RC `SportCamHUD-1.19.2-RC`.

---

## 6. Zakres nietestowany, ograniczenia i ryzyko regresji

- **Nietestowane (`NOT TESTED`):** WACK (`appcert.exe` — wymaga UAC/Admin), pełny pakiet `pytest`, testy na kartach NVIDIA/Intel (brak w tej stacji), ponowne benchmarki wydajnościowe (wyłączone z zakresu zadania).
- **Publikacja:** nie wypchnięto `main` do `origin` i nie opublikowano żadnego wydania GitHub ani Microsoft Store.
- **Ryzyko regresji:** niskie — zmiany ograniczono do bezpiecznej migracji przyrostowej `hud_profiles` w `src/msix_runtime.py`, usunięcia ghost-widżetów w `DataStreamBar.on_presets_changed` oraz metadanych wersji `1.19.2`.
