# SportCamHUD — P10.58A: Przygotowanie dystrybucji Microsoft Store MSIX

**Data:** 2026-12-05  
**Repozytorium kodu:** `C:\_DEV\SportCamHUD-generic` (`main`, commit końcowy `e75ed0edfec2f12c6b5b091fcd91cd970359720a`)  
**Wersja bazowa aplikacji:** `1.17.5` (wersja MSIX testowa: `1.17.5.0` / aktualizacja testowa `1.17.5.1`)  
**Wydanie GitHub `latest`:** niezmienione (`portable-1.17.5-78ea263352e6366564c2a6601bb9f5d381be480a`)  
**Środowisko walidacji:** Windows 11 Pro `10.0.26300`, AMD Ryzen 7 7730U / AMD Radeon (TM) Graphics (`31.0.21925.1001`), Python `3.14.x`, Windows SDK `10.0.26100.0` (sesja bez uprawnień administratora)

---

## 1. Podsumowanie wykonania

Przygotowano aplikację **SportCamHUD** do dystrybucji w Microsoft Store jako pełnoprawną aplikację desktopową Win32 x64 w pakiecie **MSIX (`Windows.FullTrustApplication` + `runFullTrust`)** na jednym wspólnym kodzie źródłowym z kanałem GitHub (`EXE` SFX, `Portable ZIP`, `AutoUpdate`):

- Nie migrowano projektu do Nuitki, UWP ani WinUI; zachowano Python `3.14`, PySide6, MPV oraz istniejące natywne DLL/PYD bez ich przebudowywania (`provision_runtime.py --check` -> `provision: OK`).
- Zachowano potok eksportu `VBR`, `NUT`, `PTS/DTS` oraz `LIVE MUX` bez wydzielania audio do plików pośrednich.
- Dodano automatyczny generator pakietu MSIX (`tools/build_msix_release.py`), natywny launcher Win32 bez okna konsoli i bez SFX (`tools/msix_launcher/SportCamHUDMsixLauncher.cs`) oraz generator zasobów graficznych Store (`tools/generate_msix_assets.py`).
- Wdrożono wykrywanie rzeczywistej tożsamości pakietowej Windows (`GetCurrentPackageFullName` / `GetCurrentPackageFamilyName`), pełną izolację zapisywalnych katalogów Store, niedestrukcyjną migrację ustawień z instalacji GitHub oraz wyłączenie mechanizmu GitHub `AutoUpdate` dla wersji Microsoft Store (`src/msix_runtime.py`, `src/auto_update.py` i moduły powiązane).
- Zweryfikowano działanie rzeczywistego zainstalowanego pakietu MSIX (`WindowsApps\SportCamHUD.LocalDev_1.17.5.0_x64__tjz0rs3d7v6vp`), w tym uruchomienie z menu Start, pełny zestaw 12 testów E2E wewnątrz kontenera MSIX, krótkie eksporty 60 klatek na AMD (`Generic D3D11` i `AMD Native`), aktualizację pakietu `1.17.5.0 -> 1.17.5.1` z zachowaniem danych oraz czystą deinstalację.

---

## 2. Commity na gałęzi `main`

| Commit | Opis |
|---|---|
| `85b6a44` | `P10.58A: prepare Microsoft Store MSIX packaging, Store-isolated paths, and docs` |
| `4d3bf83` | `P10.58A: track Microsoft Store visual asset PNGs` |
| `e75ed0edfec2f12c6b5b091fcd91cd970359720a` | `docs(msix): add privacy-clean Microsoft Store screenshots (P10.58A)` |

Kanał GitHub pozostał nietknięty (`releases/latest` nadal wskazuje wydanie `1.17.5` z commita `78ea263`).

---

## 3. Architektura pakietu MSIX i narzędzia budowy

### 3.1. Komponenty dodane w repozytorium
- `tools/build_msix_release.py` — buduje bazę runtime na podstawie `tools/build_portable_release.py`, kopiuje drzewa licencyjne (28 katalogów/dokumentów), kompiluje launcher `SportCamHUD.exe`, generuje `AppxManifest.xml` na bazie szablonu z parametrami `--identity-name`, `--publisher`, `--publisher-display-name` i czteroczłonową wersją `--version` (domyślnie `1.17.5.0`), tworzy `resources.pri` przez `makepri.exe`, pakuje `.msix` przez `MakeAppx.exe` i opcjonalnie podpisuje przez `SignTool.exe`.
- `tools/msix_launcher/SportCamHUDMsixLauncher.cs` — natywna aplikacja Win32 GUI (`PE Subsystem = 2`, bez konsoli i bez SFX), uruchamiająca bezpośrednio wbudowanego Pythona (`python\python.exe -s -E -B SportCamHUD.py`) z `PYTHONDONTWRITEBYTECODE=1`, `SPORTCAMHUD_SFX_SILENT=1` i `CreateNoWindow=true` z katalogu instalacyjnego pakietu.
- `tools/generate_msix_assets.py` — generuje 37 plików PNG w `packaging/microsoft_store/Assets/` (ikony `Square44x44Logo` scale + targetsize + unplated, `Square150x150Logo`, `Wide310x150Logo`, `LargeTile`, `StoreLogo`, `StoreListing_300x300`).
- `.github/workflows/build-msix.yml` — ręcznie wyzwalany workflow (`workflow_dispatch`) budujący pakiet MSIX x64 z parametrami z Partner Center bez wpisywania tożsamości wydawcy na stałe w kodzie.

### 3.2. Zbudowane pakiety testowe (lokalne, poza gitem)
Do walidacji użyto wyłącznie tymczasowej tożsamości deweloperskiej (`Identity Name = SportCamHUD.LocalDev`, `Publisher = CN=SportCamHUD-LocalDev-Test`, `PublisherId = tjz0rs3d7v6vp`):

- **Pakiet bazowy `1.17.5.0`**: `C:\_DEV\SportCamHUD-generic\dist\msix-test-1.17.5.0\SportCamHUD-1.17.5.0-x64.msix`
  - Rozmiar: `687 801 126` B
  - SHA-256: `50018d5d9f9c17aaacc77706108ced9548a6c1270dc678ea5b74b53c72b1a9ca`
  - `pri_generated: true`, `assets_count: 37`, `licenses_copied_count: 28`, podpis testowy thumbprint `F2F7DD3F692F2AA806B9913EBFAE8A3C6C8A4270`
- **Pakiet testowy aktualizacji `1.17.5.1`** (usunięty po teście aktualizacji):
  - Rozmiar: `687 801 114` B
  - SHA-256: `e43fc775a9033add2dac4e25b55a460e4b5f2b218d75e0c67276384637fd8360`

---

## 4. Zgodność z MSIX: izolacja zapisu, migracja i AutoUpdate

### 4.1. Ścieżki zapisywalne i migracja (`src/msix_runtime.py`)
Wykrywanie kontenera MSIX odbywa się wyłącznie przez natywne API Windows `GetCurrentPackageFullName` / `GetCurrentPackageFamilyName`. W trybie MSIX:
- Katalog instalacyjny `WindowsApps` pozostaje wyłącznie do odczytu; próba zapisu zwraca `PermissionError`.
- Dane użytkownika wersji Store kierowane są do wyizolowanej gałęzi:
  - `%LOCALAPPDATA%\SportCamHUD\Store\config\def_layout.json` (kopiowany z read-only `app_root` przy pierwszym uruchomieniu, jeśli brak),
  - `%LOCALAPPDATA%\SportCamHUD\Store\presets\`,
  - `%LOCALAPPDATA%\SportCamHUD\Store\session\` (`active_layout.json`, `telemetry_sync.json`),
  - `%LOCALAPPDATA%\SportCamHUD\Store\cache\` (w tym `cache\map_tiles\tilecache.sqlite`, `cache\media\`, `gpu_capabilities.json`),
  - `%LOCALAPPDATA%\SportCamHUD\Store\logs\` i `%LOCALAPPDATA%\SportCamHUD\Store\temp\`,
  - `%APPDATA%\SportCamHUD\Store\` (`app_preferences.json`, `export_queue.json`, `cache\esri_status_cache.json`).
- Jednorazowa funkcja `migrate_github_user_data_to_store()` kopiuje atomowo istniejące ustawienia/layout/kolejkę/cache z instalacji GitHub (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `%LOCALAPPDATA%\Programs\SportCamHUD\def_layout.json`) do katalogu `Store\`, nie nadpisując ani nie usuwając danych źródłowych wersji GitHub (zapisuje znacznik `.migrated_from_github.json`).
- Ścieżki i zachowanie instalacji GitHub (unpackaged) nie zostały zmienione.

### 4.2. Bramkowanie AutoUpdate (`src/auto_update.py`, `src/gui/qt/tabs/settings_tab.py`, `src/gui/qt/main_window.py`)
W trybie MSIX (`is_store_managed_updates() == True`):
- Wyłączone są zapytania do GitHub Releases, uruchamianie instalatora SFX, tworzenie własnych skrótów instalacyjnych i podmiana DLL.
- W zakładce **Ustawienia / Settings** kontrolki GitHub AutoUpdate (`chk_auto_update`, `btn_check_updates`) są ukryte, a zamiast nich wyświetlana jest zlokalizowana informacja:
  - PL: `"Aktualizacje tej wersji są zarządzane przez Microsoft Store."`
  - EN: `"Updates for this version are managed by the Microsoft Store."`

---

## 5. Audyt licencyjny, prywatności i zgodności ze Store

Szczegółowa dokumentacja znajduje się w:
- `packaging/microsoft_store/LICENSING_AND_COMPLIANCE_AUDIT.md`
- `packaging/microsoft_store/PRIVACY_POLICY_PL_EN.md`

Najważniejsze ustalenia audytu:
1. **Bloker licencyjny przed publikacją w Microsoft Store (FFmpeg + `libmpv-2.dll`):**
   - Dystrybuowane w repozytorium `runtime/common/ffmpeg/ffmpeg.exe`, `ffprobe.exe` oraz współdzielone DLL `av*.dll` w `runtime/generic/bin/` i `runtime/intel/bin/` pochodzą z kompilacji `gyan.dev full_build` z flagami `--enable-gpl --enable-version3` (licencja **GPLv3**, obejmująca m.in. `libx264`, `libx265`, `libxvid`). `telem_d3d11_generic.dll` oraz `telem_intel_native.dll` linkują te biblioteki dynamicznie.
   - `libmpv-2.dll` (`mpv v0.41.0-920-gdd5d17d32` z `mpv-winbuild-cmake`) jest zbudowany z GPL FFmpeg i zależnościami GPL (`libbluray`, `dvdnav`, `rubberband`), co daje licencję GPLv2+/GPLv3.
   - **Wymagane działanie przed submission do Partner Center:** zastąpić dystrybuowane binaria FFmpeg i `libmpv-2.dll` kompilacjami **LGPL** (`--disable-gpl --disable-nonfree`) albo publikować całą aplikację na warunkach zgodnych z GPLv3 (z udostępnieniem pełnego kodu źródłowego i oceną zgodności z warunkami Store).
2. **Patenty kodeków programowych:** przy ewentualnym zostawieniu programowego kodowania H.264/HEVC (`libx264`/`libx265`) lub dekodowania/kodowania audio AAC należy zweryfikować obowiązki patentowe wydawcy względem dystrybucji w Microsoft Store; enkodery sprzętowe GPU (AMF / NVENC / QSV) wykorzystują sterowniki GPU dostarczone przez producentów sprzętu.
3. **PySide6, OpenCV, Pillow, Python i koła Python:**
   - Python `3.14.7` (PSF), `PySide6 6.11.1` / `shiboken6` (LGPLv3 przy linkowaniu dynamicznym), `opencv-python 5.0.0.93` (Apache 2.0 + LGPL 2.1 `opencv_videoio_ffmpeg500_64.dll`), pozostałe koła (`numpy`, `Pillow`, `fitparse`, `orjson`, `pyopencl`, `requests`, `garminconnect`, `psutil`, `tzdata`, `telemetry_parser`, `gpmf-parser`) na licencjach BSD/MIT/Apache/MPL-2.0. Mechanizm `LicenseDialog` w Ustawieniach został zachowany wraz z kopią 28 dokumentów licencyjnych w pakiecie MSIX.
4. **Trwały cache map (`tilecache.sqlite`):** przechowuje kafelki OSM, CARTO i Esri World Imagery z poszanowaniem nagłówków HTTP cache (`Cache-Control` / `Expires` / `ETag`) oraz polityki `no-store`.
5. **Link „Postaw mi kawę” (`https://buycoffee.to/malcerz`):** zachowany zgodnie z poleceniem. W audycie jawnie oznaczono **ryzyko odrzucenia według Microsoft Store Policy 10.8** (zewnętrzne linki płatności/dotacji w aplikacji mogą wymagać decyzji certyfikacyjnej lub usunięcia/przeniesienia poza aplikację przed finalnym submission).

---

## 6. Materiały do Microsoft Store (`packaging/microsoft_store/`)

Przygotowano kompletny pakiet materiałów w `packaging/microsoft_store/`:
- `AppxManifest.template.xml`
- `Assets/` (37 ikon i kafelków w wymaganych skalach)
- `Screenshots/` (4 czyste zrzuty ekranu `1600x900` z syntetycznego wideo `Alpine_Descent_Demo.mp4` i trasy GPX na Przełęczy Stelvio, bez prywatnych kluczy API, tokenów Garmin, tablic rejestracyjnych i prywatnych ścieżek użytkownika):
  - `01_load_capabilities_dark_en.png`
  - `02_export_hud_preview_dark_en.png`
  - `03_settings_store_dark_en.png`
  - `04_settings_store_light_pl.png`
- `STORE_LISTING_PL_EN.md` (krótki i pełny opis PL/EN, lista funkcji, wymagania sprzętowe, obsługiwane kamery i formaty, akceleracja GPU, opis zmian `1.17.5`, słowa kluczowe)
- `PRIVACY_POLICY_PL_EN.md` (projekt polityki prywatności PL/EN pokrywający lokalne przetwarzanie MP4/FIT/GPX/GPMF, mapy OSM/CARTO/Esri, Garmin Connect i YouTube, Windows Credential Manager, cache/logi i usuwanie danych)
- `LICENSING_AND_COMPLIANCE_AUDIT.md`
- `PARTNER_CENTER_GUIDE.md` (instrukcja publikacji w Partner Center, uzasadnienie `runFullTrust` do certyfikacji, instrukcja aktualizacji kolejnych wersji)

---

## 7. Testy na rzeczywistym zainstalowanym pakiecie MSIX

Wszystkie testy wykonawcze uruchomiono bezpośrednio wewnątrz zainstalowanego pakietu w `C:\Program Files\WindowsApps\SportCamHUD.LocalDev_1.17.5.0_x64__tjz0rs3d7v6vp` (`Invoke-CommandInDesktopPackage`, import wyłącznie z `InstallLocation`).

### 7.1. Uruchomienie z menu Start i kontenera MSIX
- `Get-StartApps` potwierdził wpis `SportCamHUD` (`SportCamHUD.LocalDev_tjz0rs3d7v6vp!SportCamHUD`).
- Uruchomienie `explorer.exe shell:AppsFolder\SportCamHUD.LocalDev_tjz0rs3d7v6vp!SportCamHUD` uruchomiło launcher `SportCamHUD.exe` (`PE Subsystem = 2` GUI) i proces potomny `python\python.exe -s -E -B SportCamHUD.py` w sesji 1.
- Weryfikacja wewnątrz `Invoke-CommandInDesktopPackage`: `GetConsoleWindow() == 0`, `is_msix_packaged() == True`, `GetCurrentPackageFullName() == SportCamHUD.LocalDev_1.17.5.0_x64__tjz0rs3d7v6vp`, okno `MainWindow` widoczne (`SportCamHUD v1.17.5 — 4d3bf83`), czyste zamknięcie `rc = 0`.

### 7.2. Kompleksowa weryfikacja E2E w MSIX (`ALL_OK=True`, `12/12`)
1. **Tożsamość i brak konsoli:** `is_pkg=True`, `channel='microsoft_store'`, `console_hwnd=0`.
2. **Ochrona katalogu instalacyjnego:** próba zapisu w `C:\Program Files\WindowsApps\...` zakończona `PermissionError` (katalog tylko do odczytu).
3. **Ścieżki zapisu Store:** `def_layout.json`, `app_preferences.json`, `telemetry_sync.json`, `cache\map_tiles`, `presets`, `export_queue.json` kierowane do katalogów `Store`.
4. **Zapis i odczyt layoutu, ustawień, presetu, kolejki i ścieżki eksportu:** zapisane poprawnie w profilu użytkownika bez zapisu w `InstallLocation`.
5. **Ładowanie bibliotek natywnych z `WindowsApps`:** `telem_d3d11_generic.dll`, `telem_amd_native.dll`, `telem_gpmf_native.pyd`, `telemetry_parser`, `libmpv-2.dll`, OpenCV `5.0.0`, Pillow.
6. **Procesy potomne FFmpeg/FFprobe:** `ffmpeg` i `ffprobe` (`gyan.dev`) uruchamiane bez okna konsoli (`rc=0`).
7. **Multiprocessing (`spawn`):** `Pool(2)` wykonał zadania poprawnie (`[16, 32, 88]`).
8. **GPU/CPU i pomiar mocy:** `AMD Radeon (TM) Graphics`, `AMF`, `gpu_capabilities.json` w `Store`, `ADLX GPUPower` aktywne (`26W`), `CpuPowerMonitor` przeskanował sensory bez błędu.
9. **MP4 + FIT + GPX i dyski:** wczytano `F:\_DEV\BikeRideHUD-amd\Video\GX020079.MP4` + `GX020079.fit` (`1586` punktów GPS), syntetyczny `.gpx` (`3` punkty), sprawdzono `GetDriveTypeW` (`C:\`, `D:\`, `F:\`) i `requires_deferred_validation` (m.in. `\\SERVER\Share` -> `True`).
10. **Trwały cache map:** zapis/odczyt kafelka PNG w `Store\cache\map_tiles\tilecache.sqlite` zakończony powodzeniem (`pixel0=(40, 120, 220, 255)`).
11. **Windows Credential Manager:** zapis/odczyt/usunięcie klucza testowego `SportCamHUD_MSIX_E2E_Dummy_Test` zakończone powodzeniem i usunięciem śladu.
12. **UI PL/EN, natywne okna i blokada AutoUpdate:** `AA_DontUseNativeDialogs == False`, `is_store_managed_updates() == True`, widoczny komunikat Microsoft Store i ukryte kontrolki GitHub w PL i EN.

### 7.3. Kanoniczne eksporty 60 klatek na AMD z zainstalowanego pakietu MSIX
Materiał źródłowy: `F:\_DEV\BikeRideHUD-amd\Video\GX020079.MP4` + `GX020079.fit` (4K HLG BT.2020, 60 klatek, VBR 40M/50M).

| Silnik | Plik wynikowy (usunięty po teście) | Wideo (`ffprobe`) | Kolor / Rotacja / VBR / QP | Audio (`LIVE MUX`) | Dekodowanie `ffmpeg -xerror` | Różnica klatki 30 vs surowa (HUD) |
|---|---|---|---|---|---|---|
| **Generic D3D11 (`amf_native`)** | `generic_60f\export.mp4` (`16 302 264` B) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `nb_frames=60` | `bt2020nc` / `arib-std-b67` / `bt2020`, `rotation=-180`, VBR `40/50 Mbps` (`64.88 Mbps` przy 60 kl.), `avg_qp=30.0`, `zero_copy=1` | `aac 48kHz stereo`, `93` klatek, `0` plików pośrednich | `rc=0` (0 błędów) | `mean_abs_diff=12.07`, `max=255` |
| **AMD Native (`amd`)** | `amd_60f\export.mp4` (`15 940 082` B) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `nb_frames=60` | `bt2020nc` / `arib-std-b67` / `bt2020`, rotacja wypalona, `avg_qp=30.62`, `effective_fps=13.62`, `ADLX avg=29.78W` | `aac 48kHz stereo`, `94` klatek, `0` plików pośrednich | `rc=0` (0 błędów) | `mean_abs_diff=12.30`, `max=255` |

### 7.4. Aktualizacja MSIX (`1.17.5.0 -> 1.17.5.1`) i deinstalacja
- Po aktualizacji pakietu przez `Add-AppxPackage` wersja zmieniła się na `1.17.5.1` (`SportCamHUD.LocalDev_1.17.5.1_x64__tjz0rs3d7v6vp`), a wszystkie 8 sprawdzonych plików użytkownika w `Store\` (`def_layout.json`, `active_layout.json`, `telemetry_sync.json`, `tilecache.sqlite`, `.migrated_from_github.json`, własny preset testowy, `app_preferences.json`, `export_queue.json`) zachowało **w 100% identyczne sumy SHA-256** (`ALL_STORE_FILES_PRESERVED=True`).
- Po deinstalacji `Remove-AppxPackage`: `Get-AppxPackage` = `0`, wpis w Menu Start usunięty (`0`).
- Porównanie danych GitHub po zakończeniu testów z kopią zapasową `C:\_DEV\SportCamHUD_userdata_backup_p10_58a`:
  - `%APPDATA%\SportCamHUD`: `2/2` plików identycznych (`diffs=0`)
  - `%LOCALAPPDATA%\SportCamHUD`: `489/489` plików identycznych (`diffs=0`)
  - `%LOCALAPPDATA%\Programs\SportCamHUD\def_layout.json`: identyczny SHA-256 (`5C157D85...`)
  - `C:\_DEV\SportCamHUD-generic\def_layout.json`: identyczny SHA-256 (`75F40D26...`)

### 7.5. Testy regresyjne `pytest`
Polecenie:
`py -3.14 -B -m pytest -q tests/test_p10_58a_msix_store_compatibility.py tests/test_auto_update.py tests/test_ui_localization.py tests/test_pytest_config_isolation.py tests/test_app_bootstrap_contract.py tests/test_runtime_release_provisioning.py`
Wynik po ostatnim commicie: **`41 passed in 27.13s`** (0 pominiętych, 0 błędów).

### 7.6. Windows App Certification Kit (`appcert.exe`)
- Znaleziono narzędzie: `C:\Program Files (x86)\Windows Kits\10\App Certification Kit\appcert.exe` (wersja `10.0.26100.7705`).
- WACK ma wymóg manifestu `requireAdministrator`; uruchomienie z bieżącej sesji bez uprawnień administratora (`IsAdmin=False`) zostało odrzucone przez Windows (`Żądana operacja wymaga podniesienia uprawnień`).
- W celu pełnego uruchomienia certyfikacji WACK po stronie użytkownika (z konta Administratora):
```powershell
& "C:\Program Files (x86)\Windows Kits\10\App Certification Kit\appcert.exe" test -packagepath "C:\_DEV\SportCamHUD-generic\dist\msix-test-1.17.5.0\SportCamHUD-1.17.5.0-x64.msix" -reportoutputpath "C:\_DEV\SportCamHUD_msix_test\wack_report.xml"
```

---

## 8. Porządki po testach (do wykonania po stronie Administratora)

- Tymczasowy klucz prywatny `C:\_DEV\SportCamHUD_msix_test\dev_test.pfx`, certyfikaty testowe w `CurrentUser\My` i `CurrentUser\TrustedPeople`, katalogi tymczasowe eksportów/profili testowych oraz testowy katalog `%LOCALAPPDATA%\SportCamHUD\Store` / `%APPDATA%\SportCamHUD\Store` zostały usunięte.
- Certyfikat testowy `CN=SportCamHUD-LocalDev-Test` (`F2F7DD3F692F2AA806B9913EBFAE8A3C6C8A4270`) został wcześniej dodany przez użytkownika do magazynu `LocalMachine\TrustedPeople` — aby go usunąć, należy wykonać w podwyższonym wierszu poleceń (Administrator):
```powershell
certutil -delstore TrustedPeople F2F7DD3F692F2AA806B9913EBFAE8A3C6C8A4270
```
