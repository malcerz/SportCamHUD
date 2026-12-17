# SportCamHUD — P10.60D: końcowa walidacja MSIX i WACK (1.19.1 / `6d023d2`)

Data: **2026-12-17** · Baza: commit `6d023d250d3f17cc6d5afc00f8c219300533d4c6` (`APP_VERSION = '1.19.1'`, tag `portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6`)

## Decyzje końcowe

| Obszar | Decyzja | Uzasadnienie skrócone |
| --- | --- | --- |
| **Funkcjonalność zainstalowanego MSIX** | **PASS (GO dla testów LocalDev)** | Aktualizacja w miejscu do `1.19.1.1` z `6d023d2`, tożsamość `WindowsApps` potwierdzona, `Store data diff = 0`, wszystkie testy GUI/telemetrii/map/kolejki/eksportu SDR+HLG `box_lanczos`/LIVE MUX/`ffprobe`/braku AutoUpdate i izolacji zapisu zaliczone. |
| **WACK (`appcert.exe`)** | **NOT TESTED / BLOCKED (wymagany UAC/Admin)** | `appcert.exe` (`10.0.26100.7705`) jest zainstalowany, ale wymaga sesji PowerShell jako Administrator (UAC). Nie obchodzono UAC; przygotowano gotowy skrypt i instrukcję dla właściciela. |
| **Gotowość do Microsoft Store** | **NO-GO** | Brak tożsamości aplikacji z Partner Center (`Name`, `Publisher`, `PublisherDisplayName`), brak ukończonego WACK, brak bramki zgody przed pierwszym żądaniem kafelków map (Policy 10.5) oraz otwarte decyzje właściciela dot. GPLv3/patentów kodeków i linku wsparcia (Policy 10.8). |

---

## 1. Stan wejściowy, weryfikacja kodu i backup

- `git fetch origin` potwierdził pełną zgodność lokalnego `HEAD` i `origin/main` z opublikowanym commitem `6d023d250d3f17cc6d5afc00f8c219300533d4c6` i tagiem `portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6`.
- Zweryfikowano `runtime/generic/bin/sc_h_d3d11_generic.dll`: rozmiar `120 320` B, SHA-256 `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053` (zgodny z `runtime/runtime_manifest.json`). Nie przebudowywano DLL/PYD, FFmpeg ani libmpv.
- `py -3.14 tools/runtime_dist_check.py . --dev-tree --load-intel` zakończony kodem `0` (`manifest_files_checked=27`, `native_imports_checked=32`, `problems=[]`).
- Wykonano niezależny backup danych użytkownika (`AppData\Roaming\SportCamHUD`, `AppData\Local\SportCamHUD`, czcionek użytkownika, `tilecache.sqlite`, `def_layout.json` oraz stanu `Store`) przed rozpoczęciem testów; po zakończeniu zweryfikowano identyczność SHA-256 wszystkich chronionych plików (`def_layout.json` `CD7F8490...`, `app_preferences.json` `2B169A7C...`, `Store/app_preferences.json` `5A3B35BF...`, `Store/config/def_layout.json` `CD7F8490...`).

---

## 2. Budowa finalnego MSIX i aktualizacja LocalDev

Przy użyciu kanonicznego `tools/build_msix_release.py` (CPython `3.14.7`, Windows SDK `10.0.26100.0`) zbudowano z commita `6d023d2`:

1. **LocalDev podpisany `1.19.1.0`** (`SportCamHUD-1.19.1.0-x64.msix`, `448 014 153` B, SHA-256 `7c479777043bd2f0faa698ccebd97a935012d84c8294e49e84fda9705b7948c9`, certyfikat testowy `4D05812FD15F84DCA6043D537855A0AAA5C13575`, `runtime_dist_check` stage `OK` 26/30):
   - Próba `Add-AppxPackage` na istniejącej instalacji RC (`e459fe5`, wersja `1.19.1.0`) została zablokowana przez Windows błędem `0x80073CFB` (ta sama tożsamość i numer wersji przy zmienionej zawartości).
2. **LocalDev podpisany `1.19.1.1`** (odrębna rewizja wyłącznie do testów LocalDev; `APP_VERSION = '1.19.1'` i publiczne wydanie niezmienione):
   - `SportCamHUD-1.19.1.1-x64.msix`, `448 014 214` B, SHA-256 `d5105196c8a6985f30f3332d32d93eb079c6490a2981016f95cd17fb145f3aa6`.
   - `Add-AppxPackage` zakończony kodem `0`. Zainstalowana wersja: `SportCamHUD.LocalDev_1.19.1.1_x64__qd1bkbsbzd9mc`, `Status = Ok`, `SignatureKind = Developer`, `InstallLocation = C:\Program Files\WindowsApps\SportCamHUD.LocalDev_1.19.1.1_x64__qd1bkbsbzd9mc`.
   - Kontrola SHA-256 plików `Store` przed i po aktualizacji: `diff count = 0`.
   - Weryfikacja wewnątrz `WindowsApps`: `build_meta.json` wskazuje `{"commit": "6d023d2"}`, `sc_h_d3d11_generic.dll` ma SHA-256 `8cd36776...`, a `GetCurrentPackageFullName()` w procesie `python.exe` zwraca `SportCamHUD.LocalDev_1.19.1.1_x64__qd1bkbsbzd9mc` (`channel = "microsoft_store"`, `is_store_managed_updates() = True`).
3. **Wariant techniczny Store (niepodpisany) `1.19.1.0`** w `SportCamHUD-1.19.1-MSIX/Store/SportCamHUD-1.19.1.0-x64.msix`:
   - `448 163 856` B, SHA-256 `aedbd30ca2492c17280ad9eef6cfe01d57cb8022b9df5648c5da8320bd6c7d8f` (zawiera tymczasową tożsamość testową — wymaga przebudowy z danymi Partner Center).

Nie modyfikowano magazynu certyfikatów, Developer Mode ani zasad bezpieczeństwa systemu.

---

## 3. Wyniki testów wewnątrz zainstalowanego MSIX (`WindowsApps`)

Test wykonano bezpośrednio na `SportCamHUD.exe` w `C:\Program Files\WindowsApps\SportCamHUD.LocalDev_1.19.1.1_x64__qd1bkbsbzd9mc\` uruchomionym z realną tożsamością pakietową przez `Invoke-CommandInDesktopPackage` (z izolowanym katalogiem profilu `Store` i wybranym katalogiem eksportu):

- **Migracja zasobów prywatnych:** `migrate_github_user_data_to_store` przeniósł prywatną czcionkę `fonts/Digital-7 Mono PL.ttf` oraz grafikę `wzor/custom_badge_test.png` do `Store/`, oczyścił `app_preferences.json` ze wszystkich kluczy `auto_update_*` i przepisał ścieżki w `def_layout.json`. Rozwiązywanie czcionek i render HUD potwierdziły użycie zmigrowanego `.ttf` spoza `WindowsApps`.
- **Wczytanie MP4 + GPX oraz MP4 + FIT i auto-sync:**
  - Próbka SDR 4K (`3840x2160`, `h264`, `yuv420p`, `bt709`) + GPX (`1586` punktów): auto-sync `+0.000s`, aktywne wskaźniki GPX.
  - Kanoniczny zestaw HLG 4K (`GX020079.mp4` + `GX020079.fit`, `hevc Main 10`, `yuv420p10le`, `arib-std-b67`/`bt2020`, `1586` punktów GPS): auto-sync `+0.000s`, wykryte wszystkie kanały FIT i GPMF.
- **Podgląd GPU, mapy i HUD:** Aktywne dekodowanie sprzętowe `mpv` (`d3d11va`, `vo=gpu-next`, `fmt=d3d11`), kafelki mapy OSM i Esri World Imagery renderowane poprawnie z atrybucją i zapisywane w `Store/cache/map_tiles/tilecache.sqlite` (`38 232 064` B).
- **Zapis i ponowne otwarcie projektu:** Zapisano układ sesji (`Store/session/active_layout.json`), zapisano i wczytano preset użytkownika (`Store/presets/msix_test_project.json`), a następnie ponownie otwarto projekt w GUI (`DATA_REUSED` / `reopened=true`).
- **Kolejka 2 krótkich eksportów do katalogu wybranego przez użytkownika (Generic D3D11, po 60 klatek, LIVE MUX):**
  - Dodanie obu zadań nie uruchomiło automatycznie kolejki (`is_running_after_add=false`).
  - **Zadanie 1 (SDR 4K → 1080p, 60 kl.):**
    - Routing: `requested=generic`, `actual_backend=generic_d3d11`, `actual_encoder=hevc_amf`, `actual_adapter=AMD Radeon (TM) Graphics`, `fallback_reason=none`, `scaler=lanczos`, `[LIVE MUX] exit=0`.
    - `ffprobe`: wideo `hevc` (`Main`), `1920x1080`, `yuv420p`, `bt709`/`bt709`/`bt709`, `tv`, `60` klatek (`2.002 s`); audio `aac` (`LC`), `95` ramek (`2.002 s`); DTS i PTS obu strumieni ściśle rosnące.
  - **Zadanie 2 (HLG 4K → 480p, 60 kl., automatyczny Box-Lanczos):**
    - Routing: `requested=generic`, `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `actual_adapter=AMD Radeon (TM) Graphics`, `fallback_reason=none`, `scaler=box_lanczos` (`prefilter=1920x1080`, `amd_gfx90c_large_downscale_gt_3.5(4.500)`), `[LIVE MUX] exit=0`.
    - `ffprobe`: wideo `hevc` (`Main 10`), `854x480`, `yuv420p10le`, `bt2020nc`/`arib-std-b67`/`bt2020`, `pc`, `Display Matrix rotation=-180`, `60` klatek (`2.002 s`); audio `aac` (`LC`), `95` ramek (`2.002 s`); DTS i PTS obu strumieni ściśle rosnące.
- **Brak plików pośrednich audio i zapisu do `WindowsApps`:** `temp_audio_files_found=[]`, `windowsapps_write_attempts=[]`. Wszystkie pliki konfiguracyjne i cache trafiły poza katalog instalacji.
- **Brak własnego AutoUpdate w MSIX:** W zakładce Ustawienia ukryto opcje aktualizacji GitHub i wyświetlono komunikat Store; uruchomienie startupowego i ręcznego sprawdzenia nie wywołało żadnego żądania do `github.com` (`github_requests=[]`).
- **Zakończenie procesów:** `Remaining WindowsApps processes: 0`. (Uwaga: w samym skrypcie testowym odczyt `j.actual_backend` rzucił `AttributeError` na obiekcie `ExportJob` w callbacku po zakończeniu obu zadań — dane routingu potwierdzono w logach eksportu i UI kolejki; w aplikacji nie wykryto błędu wymagającego zmiany kodu.)

---

## 4. Windows App Certification Kit (WACK)

- Zainstalowane narzędzie: `C:\Program Files (x86)\Windows Kits\10\App Certification Kit\appcert.exe` (wersja `10.0.26100.7705`).
- Status uruchomienia: **NOT TESTED / BLOCKED** — bieżące środowisko nie ma podniesionych uprawnień administratora, a `appcert.exe` wymaga UAC (`requireAdministrator`). Nie obchodzono UAC.
- Przygotowano skrypt dla właściciela: `SportCamHUD-1.19.1-MSIX\LocalDev\Run_WACK_Admin.ps1`, który wykonuje `appcert.exe reset`, `appcert.exe test -packagefullname ... -reportoutputpath ...` i generuje raport XML oraz czytelny raport Markdown `WACK_SUMMARY.md`.

### Instrukcja wykonania WACK przez właściciela (PowerShell jako Administrator)

1. Zamknij wszystkie uruchomione okna SportCamHUD.
2. Otwórz **Windows PowerShell jako Administrator** (zaakceptuj monit UAC).
3. Wykonaj:
   ```powershell
   powershell -ExecutionPolicy Bypass -File "C:\_DEV\SportCamHUD-1.19.1-MSIX\LocalDev\Run_WACK_Admin.ps1"
   ```
   (lub bezpośrednio:
   ```powershell
   $pkg = (Get-AppxPackage SportCamHUD.LocalDev).PackageFullName
   & "${env:ProgramFiles(x86)}\Windows Kits\10\App Certification Kit\appcert.exe" reset
   & "${env:ProgramFiles(x86)}\Windows Kits\10\App Certification Kit\appcert.exe" test -packagefullname $pkg -reportoutputpath "C:\_DEV\SportCamHUD-1.19.1-MSIX\LocalDev\WACK_Results\WACK_SportCamHUD.xml"
   ```
   )
4. Zweryfikuj wszystkie błędy i ostrzeżenia w wygenerowanym XML oraz `WACK_SUMMARY.md`.

---

## 5. Audyt i aktualizacja materiałów Microsoft Store

Zweryfikowano aktualne wymagania Microsoft Store (Policies 10.5 / 10.8, `rescap:runFullTrust`, Microsoft Store App Developer Agreement dla FOSS) oraz dostawców map (OSMF Tile Usage Policy, CARTO Basemap Terms, Esri World Imagery):

1. **Krytyczne ustalenie dot. pierwszego żądania kafelków map:**
   - W `src/moving_map.py:433` `_map_network_allowed = True`, a `MainWindow.showEvent` (`src/gui/qt/main_window.py:803`) włącza sieć map przy starcie okna.
   - Domyślny `def_layout.json` używa stylu `satellite` (Esri wymaga klucza API, więc bez klucza nie wysyła zapytań), lecz przy układzie ze stylem `osm`, `light_all`/CARTO lub po migracji z kluczem Esri pierwsze żądanie HTTP o kafelki następuje już przy otwarciu materiału w podglądzie — **przed** poinformowaniem użytkownika w UI o przekazywaniu adresu IP i współrzędnych trasy. Wymaga to decyzji właściciela przed wysłaniem do Store (dodanie bramki informacyjnej/zgody przed pierwszym zapytaniem lub wstrzymanie zgłoszenia).
2. **Zaktualizowane materiały w `SportCamHUD-1.19.1-MSIX/Store/`:**
   - `Store/PARTNER_CENTER.md` (zaktualizowany na `6d023d2`, zawiera jedną kompletną listę danych wymaganych od właściciela);
   - `Store/STORE_LISTING_PL_EN.md` (zaktualizowany o linki do publicznych wydań `1.19.1` i `sc-h-d3d11-generic-p10-59l10b-8cd36776`, opis Box-Lanczos i migracji zasobów);
   - `Store/PRIVACY_PL_EN.md` (zaktualizowana data `2026-12-17`, jawny opis transmisji IP/kafelków do OSM/CARTO/Esri już podczas podglądu, sposób wycofania, Credential Manager, izolacja Store);
   - `Store/RUNFULLTRUST_JUSTIFICATION.md` (aktualne uzasadnienie `runFullTrust` pod Partner Center);
   - `Store/Screenshots/` — 5 nowych, zanonimizowanych zrzutów aplikacji `1.19.1` wykonanych z zainstalowanego pakietu MSIX (Dark EN: Load, Project, Export/Queue, Settings Store; Light PL: Settings Store), bez prywatnych ścieżek, kont i tras.

### Pozostałe blokery i czynności wymagające udziału właściciela przed zgłoszeniem do Microsoft Store

1. Dostarczyć z Partner Center prawdziwe `Package/Identity/Name`, `Package/Identity/Publisher`, `Package/Properties/PublisherDisplayName`, zarezerwowaną nazwę aplikacji i Product ID, a następnie przebudować MSIX z `6d023d2`.
2. Wykonać WACK jako Administrator (`Run_WACK_Admin.ps1`) i zamknąć ewentualne ostrzeżenia/błędy.
3. Podjąć decyzję ws. bramki zgody/informacji przed pierwszym żądaniem kafelków map (`osm`/CARTO/Esri) pod Policy 10.5.
4. Opublikować politykę prywatności (`PRIVACY_PL_EN.md` z uzupełnioną nazwą wydawcy i adresem e-mail wsparcia) pod publicznym adresem HTTPS.
5. Uzupełnić w Partner Center rynki, ceny, klasyfikację IARC, dane wsparcia, próbkę testową do certyfikacji, warunki licencji **GPL-3.0-or-later** z odnośnikami do publicznego Corresponding Source, ocenę ryzyk patentowych kodeków (`libx264`/`libx265`/AAC) oraz decyzję ws. linku *„Postaw mi kawę”* (Policy 10.8).

---

## 6. Ograniczenia

- Nie publikowano MSIX w Microsoft Store.
- Nie zmieniano publicznego wydania `1.19.1`, jego tagu ani gałęzi `main`.
- Nie uruchamiano pełnego `pytest` ani benchmarków sprzętowych.
- Nie zmodyfikowano zaakceptowanych komponentów natywnych (`DLL`/`PYD`/FFmpeg/`libmpv`).
