# SportCamHUD — P10.60F: Zamknięcie diagnostyki WACK i przygotowanie Store

> **Data:** 2026-12-21  
> **Baza wejściowa (`main`):** `616eda8b1ef5bc2f9b04187076c6e590e13462a5` (P10.60E)  
> **Nowy lokalny commit (`main`, niewypchnięty):** `503da5b8df01bb0acef68e45a85881b6a8b2f4fb` (`503da5b`)  
> **`origin/main`:** `6d023d250d3f17cc6d5afc00f8c219300533d4c6` (`1.19.1`)  
> **`origin/reports` (przed synchronizacją):** `aa9f684e8cd31b85d86bff874e1e2cc1eb3bda22`  
> **`APP_VERSION`:** `1.19.2` | **Docelowa wersja MSIX Store:** `1.19.2.0`  
> **Status diagnostyki WACK DPI (`TEST92`):** `INCONCLUSIVE_ANALYZER_WARNING` (nie `PASS WACK`)  
> **Status gotowości do wysłania w Partner Center:** `BLOCKED_BY_OWNER_INPUT` (brak produkcyjnego Package Identity, polityki prywatności pod HTTPS oraz decyzji właściciela dot. publikacji i licencji)

---

## 1. Wyniki ponownego WACK (`LocalDev-1.19.2.1`)

Źródło: `SportCamHUD-1.19.2-RC\LocalDev-1.19.2.1\WACK_Results\WACK_SUMMARY.md` i `WACK_SportCamHUD_1.19.2.1.xml`:

- **Pakiet:** `SportCamHUD.LocalDev_1.19.2.1_x64__qd1bkbsbzd9mc` (`APP_TYPE=Centennial`, `SignatureKind=Developer`)
- **WACK:** `10.0.26100.7705` (Windows 11 Pro `10.0.26300.0`, `appcert.exe` exit code `0`)
- **`OVERALL_RESULT`:** `WARNING`
- **Podsumowanie:**
  - `PASS`: **22** (`12` obowiązkowych `OPTIONAL=false`, `10` opcjonalnych `OPTIONAL=true`)
  - `FAIL`: **1** — `TEST88` (`Zablokowane pliki wykonywalne`, `OPTIONAL=true`, **149** komunikatów; redukcja z 214 po odchudzeniu P10.60E)
  - `WARNING`: **1** — `TEST92` (`DPIAwarenessValidation`, `OPTIONAL=false`, **2** komunikaty)
- **Kontekst Microsoft:**
  - Zgłoszenie niemal identycznego problemu: https://learn.microsoft.com/en-us/answers/questions/6062965/how-should-i-interpret-local-wack-dpi-and-blocked
  - Aktualna dokumentacja wskazuje, że lokalny WACK nie jest już utrzymywany, a właściwa certyfikacja odbywa się w Partner Center: https://learn.microsoft.com/en-us/windows/msix/package/packaging-uwp-apps

---

## 2. Zamknięcie diagnostyki DPI (`TEST92`) — dowody techniczne

Nie przebudowywano ponownie launchera, nie zmieniano uprawnień `WindowsApps`, ACL, zasad bezpieczeństwa ani UAC, nie powtarzano pełnego WACK.

### 2.1. Integralność binarna launchera `SportCamHUD.exe` (SHA-256)

| Lokalizacja | SHA-256 | Zgodność z WACK |
|---|---|---|
| Oczekiwany (WACK) | `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1` | wzorzec |
| Zainstalowany w `WindowsApps\...\SportCamHUD.exe` | `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1` | `EXACT MATCH` |
| Wpis `SportCamHUD.exe` w archiwum `.msix` | `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1` | `EXACT MATCH` |
| Plik `stage\SportCamHUD.exe` | `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1` | `EXACT MATCH` |
| Kopia poza `WindowsApps` | `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1` | `EXACT MATCH` |

### 2.2. Weryfikacja manifestu przez `mt.exe` (`10.0.26100.0`)

- Ekstrakcja `-inputresource:"<exe>;#1"` z `WindowsApps`: `EXIT=0`
- Ekstrakcja `-inputresource:"<exe>;#1"` z kopii poza `WindowsApps`: `EXIT=0`
- Zgodność obu wyodrębnionych manifestów: identyczne bajtowo (`1405 B`, SHA-256 `b01cce760b06bf82a7ec7b98573d8543d685a192ac7b7a35fdcd03d6c65d19e2`)
- `mt.exe -validate_manifest`: `Parsing of manifest successful.` (`EXIT=0` dla obu plików)
- Zweryfikowane deklaracje:
  - `dpiAware` (`2005/WindowsSettings`): `true/pm`
  - `dpiAwareness` (`2016/WindowsSettings`): `PerMonitorV2, PerMonitor`
  - `longPathAware` (`2016/WindowsSettings`): `true`
  - `requestedExecutionLevel`: `asInvoker`, `uiAccess="false"`
  - `supportedOS`: `{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}`

### 2.3. Wynik `CreateActCtxW` i `LoadLibraryExW` (rzeczywiste kody Win32 / HRESULT)

| Plik docelowy | Proces zwykły (unpackaged, `pkg_rc=15700`) | Proces pakietowy (`pkg_rc=0`, `SportCamHUD.LocalDev_1.19.2.1_x64__qd1bkbsbzd9mc`) |
|---|---|---|
| `WindowsApps\...\SportCamHUD.exe`, `CreateActCtxW(res=1, lang=None/1033/0)` | **FAIL**: `win32=5` (`ERROR_ACCESS_DENIED`, `0x00000005`), `hr=0x80070005` | **OK**: `win32=0`, `hr=0x00000000` |
| Kopia poza `WindowsApps`, `CreateActCtxW(res=1, lang=None/1033/0)` | **OK**: `win32=0`, `hr=0x00000000` | **OK**: `win32=0`, `hr=0x00000000` |
| Negatywny test `CreateActCtxW(res=2)` (kopia / `WindowsApps` w pakiecie) | `win32=1814` (`0x00000716`, `hr=0x80070716`) | `win32=1814` (`0x00000716`, `hr=0x80070716`) |
| `LoadLibraryExW(AS_DATAFILE)` + `FindResourceExW(RT_MANIFEST, 1, 0x0409/0x0000)` | **OK** dla obu ścieżek (`size=1405`, `win32=0`) | **OK** dla obu ścieżek (`size=1405`, `win32=0`) |

### 2.4. Log diagnostyczny WACK dla `TEST92`

Z pliku `%LOCALAPPDATA%\Microsoft\AppCertKit\post_process_trace_DPIAwarenessValidation_12212026_81512.txt` oraz `Log_DPIAwarenessValidation_POST-PROCESS.xml`:

- Wyjątek infrastrukturalny w analizatorze WACK (`te.processhost.exe`):
  - `d:\os\src\sdktools\appcert\src\tests\DPIAwarenessValidation.cs`, `IsDPIAwarePackage`, linia `174`
  - `Microsoft.Windows.SoftwareLogo.BinaryInfo.Interop.BinaryInfoClass.IsPerMonitorV2DPIAwarenessSet()` zwrócił **`HRESULT E_FAIL` (`0x80004005`)**.
- Jednocześnie sam WACK w `Log_DPIAwarenessValidation_POST-PROCESS.xml` zapisał `<EndTest Result="Pass">` obok wpisów `<Warn>` oraz wykrył **6** wywołań API DPI-awareness w zależnościach (`SetThreadDpiAwarenessContext` / `SetProcessDpiAwarenessContext` w `PIL\_imaging.cp314-win_amd64.pyd`, `ffmpeg.exe`, `ffprobe.exe`, `Qt6WebEngineCore.dll`, `qwindows.dll`, `qdirect2d.dll`).
- **Klasyfikacja końcowa diagnostyki:** **`INCONCLUSIVE_ANALYZER_WARNING`** (manifest i rzeczywisty kontekst `PerMonitorV2` są poprawne; ostrzeżenie wynika z ograniczenia analizatora WACK przy odczycie z `WindowsApps`, nie jest traktowane jako `PASS WACK`).

---

## 3. Materiały certyfikacyjne (`CERTIFICATION_NOTES_EN.md`)

Utworzono [`packaging/microsoft_store/CERTIFICATION_NOTES_EN.md`](packaging/microsoft_store/CERTIFICATION_NOTES_EN.md), zawierający:
- szczegółowe wyjaśnienie `TEST92` (`INCONCLUSIVE_ANALYZER_WARNING`) z kodami Win32/HRESULT i odnośnikami Microsoft;
- dowody poprawnej obsługi `PerMonitorV2` (`mt.exe`, `CreateActCtxW`, wyniki runtime z P10.60E dla `100%`, `125%`, `150%`, `200%`);
- klasyfikację `TEST88` (opcjonalny, `149` komunikatów — uzasadnione API uruchamiania procesów, usunięcie 2 zbędnych wywołań PowerShell w P10.60E, fałszywe dopasowania ciągów znaków w bibliotekach trzecich);
- uzasadnienie uruchamiania własnych procesów potomnych (`python.exe`, `ffmpeg.exe`, `ffprobe.exe`, `QtWebEngineProcess.exe`);
- uzasadnienie `runFullTrust`;
- pełny, rzeczywisty zakres użycia sieci;
- instrukcję testowania aplikacji przez certyfikatora bez kont Garmin/Strava/Esri.

Dokument jawnie zaznacza, że **Microsoft nie zaakceptował jeszcze aplikacji**.

---

## 4. Audyt prywatności i usług zewnętrznych

Przeskanowano cały katalog `src/` pod kątem aktywnych adresów URL i przepływów sieciowych:

| Usługa | Pierwsze połączenie | Przesyłane dane | Praca offline / kontrola użytkownika | Cache / zgodność z warunkami |
|---|---|---|---|---|
| **OpenStreetMap** (`tile.openstreetmap.org`) | Tylko styl `osm` + GPS + włączone pobieranie online | IP, `User-Agent`, `z/x/y` | Nowy przełącznik w *Ustawienia → Cache map* lub układ bez mapy | HTTP headers / fallback 7 dni; `RouteTilePrefetcher` zablokowany |
| **CARTO** (`basemaps.cartocdn.com`) | Tylko własny klucz API + styl CARTO + GPS + online | IP, `User-Agent`, `z/x/y`, klucz API | Ten sam przełącznik lub usunięcie klucza | HTTP headers + twardy limit **30 dni**; prefetch zablokowany |
| **Esri World Imagery** (`ibasemaps-api.arcgis.com`) | **0 żądań** bez zapisanego klucza API (`premium:user:basemaps`); z kluczem jak wyżej | IP, `User-Agent`, `z/x/y`, klucz API | Brak klucza = brak połączeń; przełącznik online/offline lub usunięcie klucza | Respektuje `no-cache` i brak świeżości; przy dodatnim `expires_at` lokalny cache powiązany z hashem klucza do 30 dni (zachowanie P10.53B — odnotowane jawnie w polityce prywatności) |
| **Custom tile server** | Tylko po konfiguracji własnego URL | IP, `User-Agent`, `z/x/y` | Ten sam przełącznik lub wyczyszczenie URL | Kontrolowany przez użytkownika; prefetch dozwolony |
| **Garmin Connect** (`sso.garmin.com`, `diauth.garmin.com`, `connectapi.garmin.com`) | Wyłącznie po jawnym logowaniu w *Ustawienia → Integracje* | Jednorazowy ticket SSO / tokeny OAuth2 (hasło niezapisywane) | Nie łączyć / *Rozłącz* | Tokeny w Windows Credential Manager |
| **Strava** (`www.strava.com/oauth/*`, `/api/v3`) | Wyłącznie po wpisaniu własnego Client ID/Secret i OAuth w przeglądarce | Kod / tokeny OAuth2 | Nie konfigurować / usunąć dane | Windows Credential Manager |
| **GitHub Releases API** (`api.github.com`) | **Store MSIX: wyłączone całkowicie.** EXE/ZIP: maks. raz/24 h lub ręcznie | HTTPS GET wersji | W Store zarządzane przez Microsoft Store | Brak |
| **Buy Me a Coffee** (`buycoffee.to/malcerz`) | Wyłącznie po jawnym kliknięciu linku | Standardowe żądanie przeglądarki | Nie klikać | Brak |
| **YouTube Upload** | Wyłączone (`ENABLE_YOUTUBE_UPLOAD_UI = False`) | Brak | N/D | Brak |

### Minimalne poprawki w kodzie (`503da5b`)
1. `src/moving_map.py`, `src/map_renderer.py`: poprawiono URL w `USER_AGENT` z `github.com/SportCamHUD` na `github.com/malcerz/SportCamHUD`.
2. `src/export_paths.py`: dodano `load_map_online_tiles_enabled()` (domyślnie `True`, zachowuje dotychczasowe funkcje mapowe) i `save_map_online_tiles_enabled()`.
3. `src/gui/qt/main_window.py`: `showEvent()` respektuje preferencję użytkownika zamiast bezwarunkowego `set_map_network_allowed(True)`.
4. `src/gui/qt/tabs/settings_tab.py`:
   - dodano przełącznik **„Zezwalaj na pobieranie kafelków map z internetu”** w *Ustawienia → Cache map* z natychmiastowym zapisem i wywołaniem `set_map_network_allowed()`;
   - zaktualizowano opis informacyjny w *Cache map* (jawne dane: IP, `User-Agent`, `z/x/y`, klucz API; domyślny Esri bez klucza = brak żądań; tryb cache-only);
   - dodano krótką informację prywatności w *Integracje / Dane aktywności* (Garmin Connect / Strava — jawny opt-in, Windows Credential Manager).
5. `src/gui/qt/translations/en.json`: dodano 4 tłumaczenia angielskie (minimalny diff `+5/-1`).

Nie usuwano żadnych istniejących funkcji mapowych ani nie modyfikowano silnika eksportu (uwaga techniczna: `src/ffmpeg/amd_native_exporter.py:7630` po zakończeniu eksportu wywołuje `set_map_network_allowed(True)` — nie zmieniano silnika eksportu w ramach tego zadania).

### Finalne dokumenty prywatności (nieopublikowane)
- `packaging/microsoft_store/PRIVACY_POLICY_PL_EN.md` (zaktualizowany PL/EN)
- `packaging/microsoft_store/privacy_policy.html` (samodzielny plik HTML5 bez zewnętrznych skryptów/fontów/trackerów, `19 232 B`, gotowy do publikacji po uzupełnieniu danych wydawcy i zatwierdzeniu właściciela).

---

## 5. Finalny pakiet Store MSIX i Corresponding Source

- Zachowano odchudzoną konfigurację P10.60E (`prune_msix_stage()` w `tools/build_msix_release.py`, `3 051` plików, `321.48 MiB` `.msix`, `60` plików licencji).
- Nie przebudowywano DLL/PYD, FFmpeg, `libmpv`, Pythona ani OpenCV.
- Zweryfikowano `runtime/generic/bin/sc_h_d3d11_generic.dll` SHA-256: **`8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`** (`EXACT MATCH`).
- Zaktualizowano [`packaging/microsoft_store/PARTNER_CENTER_GUIDE.md`](packaging/microsoft_store/PARTNER_CENTER_GUIDE.md) z:
  - kompletną instrukcją dla właściciela, gdzie dokładnie znaleźć **Product identity** w Partner Center (`Apps and games → SportCamHUD → Product management → Product identity`: `Package/Identity/Name`, `Package/Identity/Publisher`, `Package/Properties/PublisherDisplayName`, `PFN`, `Store ID`);
  - gotowym poleceniem budowy finalnego MSIX `1.19.2.0` z właściwą tożsamością (bez `LocalDev` i bez `--self-signed-dev`);
  - statusem **Corresponding Source** (Generic DLL `8cd36776` opublikowany, FFmpeg/libmpv lockfiles gotowe, archiwum źródeł aplikacji do ponownego wygenerowania z finalnego commita `503da5b` przed publikacją).

---

## 6. Status publicznego wydania EXE `1.19.2` (`P10.60D3`)

- Zweryfikowano przez `git ls-remote origin`:
  - `origin/main` pozostaje na `6d023d250d3f17cc6d5afc00f8c219300533d4c6` (`1.19.1`).
  - Publiczne tagi na `origin`: `portable-1.19.0-cb3b6fc...` oraz `portable-1.19.1-6d023d2...`.
  - **Wydanie `1.19.2` (`P10.60D3`) NIE zostało opublikowane.**
- Istniejące artefakty `SportCamHUD-1.19.2-win64.exe` / `.zip` w `SportCamHUD-1.19.2-RC\` pochodzą ze starszego commita **`57f3de2`** (P10.60D2) — **nie wolno przypisywać ich do `616eda8` (P10.60E) ani `503da5b` (P10.60F)**.
- Zaktualizowany 7-punktowy plan wydania zapisano w `packaging/microsoft_store/PARTNER_CENTER_GUIDE.md` (nie publikowano żadnego wydania ani nie zmieniano publicznych tagów).

---

## 7. Zmienione pliki (commit lokalny `503da5b`)

- `src/moving_map.py` (`USER_AGENT` URL)
- `src/map_renderer.py` (`USER_AGENT` URL)
- `src/export_paths.py` (`load_map_online_tiles_enabled`, `save_map_online_tiles_enabled`)
- `src/gui/qt/main_window.py` (`showEvent` respektuje preferencję online/offline)
- `src/gui/qt/tabs/settings_tab.py` (przełącznik online/offline + komunikaty prywatności)
- `src/gui/qt/translations/en.json` (4 tłumaczenia EN, `+5/-1`)
- `packaging/microsoft_store/CERTIFICATION_NOTES_EN.md` (nowy)
- `packaging/microsoft_store/PRIVACY_POLICY_PL_EN.md` (zaktualizowany)
- `packaging/microsoft_store/privacy_policy.html` (nowy)
- `packaging/microsoft_store/PARTNER_CENTER_GUIDE.md` (zaktualizowany)

---

## 8. Wyniki testów i kody wyjścia

| Test | Wynik | Kod wyjścia |
|---|---|---|
| `mt.exe` ekstrakt + `-validate_manifest` (`WindowsApps` i kopia) | `Parsing of manifest successful.`, identyczne `1405 B` | `0` |
| `CreateActCtxW` (ordinary vs packaged, `WindowsApps` vs kopia) | unpackaged/`WindowsApps` = `win32=5 / 0x80070005`; pozostałe 3 kombinacje = `win32=0 / 0x0` | `0` |
| `pytest tests/test_p10_58a_msix_store_compatibility.py tests/test_map_licensing_and_capabilities.py tests/test_socket_ssl_safety.py tests/test_map_cold_warm_preload.py` | **`34 passed in 11.34s`** | `0` |
| Smoke test offscreen (`USER_AGENT`, prefs round-trip, `en.json`, `privacy_policy.html`, `sc_h_d3d11_generic.dll` SHA-256, `SettingsTab.chk_map_online_tiles` toggle) | **`PASS`** (`SETTINGS_TAB_TOGGLE_OK`) | `0` |
| `tools\provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` | `provision: OK` (uwaga: opcjonalne `runtime/intel/bin/avdevice-63.dll` i `avfilter-12.dll` oznaczone `MISSING`, nieblokujące) | `0` |
| Pozostałe procesy (`SportCamHUD`, `ffmpeg`, `ffprobe`, `QtWebEngineProcess`) | `0` | — |

**`NOT TESTED`:** pełny pytest, benchmarki sprzętowe, ponowne pełne uruchomienie WACK, fizyczne przesłanie pakietu do Microsoft Store, publikacja `privacy_policy.html` i EXE `1.19.2` (wszystkie poza zakresem / zabronione w bieżącym zadaniu), karty NVIDIA/Intel (brak na tej stacji).

---

## 9. Rzeczywiste pozostałe blokery publikacji i działania właściciela

1. **Partner Center Product Identity:** podać dokładne `Package/Identity/Name`, `Package/Identity/Publisher`, `Package/Properties/PublisherDisplayName` (z *Apps and games → SportCamHUD → Product management → Product identity*) do zbudowania produkcyjnego MSIX `1.19.2.0`.
2. **Polityka prywatności (HTTPS):** uzupełnić pola `[TO BE FILLED BY OWNER]` (nazwa wydawcy i e-mail wsparcia) w `privacy_policy.html` / `PRIVACY_POLICY_PL_EN.md`, zatwierdzić i opublikować pod stałym adresem HTTPS.
3. **Decyzje prawne/Store w Partner Center:** deklaracja własnej licencji **GPL-3.0-or-later** (zamiast sprzecznego SLT), weryfikacja rynków/patentów kodeków H.264/HEVC/AAC, kwestionariusz IARC, decyzja ws. linku *„Postaw mi kawę”* (`buycoffee.to/malcerz`).
4. **Wydanie `1.19.2` (GitHub + Corresponding Source):** zatwierdzić push `main` (P10.60D1–P10.60F), przebudowę EXE/ZIP `1.19.2` i archiwum `CorrespondingSource` dokładnie z finalnego commita (`503da5b` lub nowszego), oraz publikację tagu `portable-1.19.2-<commit>`.
5. **Wysłanie do certyfikacji Partner Center:** po zbudowaniu produkcyjnego MSIX `1.19.2.0` wkleić sekcje z `CERTIFICATION_NOTES_EN.md` do *Notes for certification* i wysłać zgłoszenie (tam nastąpi właściwa certyfikacja DPI zamiast lokalnego WACK).
