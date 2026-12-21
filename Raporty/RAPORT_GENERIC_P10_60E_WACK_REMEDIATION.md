# SportCamHUD — P10.60E: WACK Remediation i optymalizacja pakietu MSIX

> Data: **2026-12-21**  
> Baza RC `1.19.2`: `57f3de2acbe080afc0f35b5548f06158528897b8`  
> Stan `origin/reports`: `db0f77e` (brak publikacji P10.60D3 na `origin/main` i `origin/reports`)  
> Lokalne commity na `main` (niewypchnięte): `9bbb730` + `616eda8` (`616eda8b1ef5bc2f9b04187076c6e590e13462a5`)  
> Wersja aplikacji: `APP_VERSION = 1.19.2` (bez zmian)  
> Rewizja testowa LocalDev: `1.19.2.1` (pakiet finalny Store zachowuje czwarty człon `0`)

---

## 1. Podsumowanie wyników WACK dla `1.19.2.0`

Źródło: `SportCamHUD-1.19.2-RC/LocalDev/WACK_Results/WACK_SportCamHUD_1.19.2.0.xml` (WACK `10.0.26100.7705`, `APP_TYPE=Centennial`, `OVERALL_RESULT=WARNING`):

- **PASS:** `22` (`12` obowiązkowych `OPTIONAL=false`, `10` opcjonalnych `OPTIONAL=true`)
- **FAIL (opcjonalny):** `1` — `INDEX 88` (`Zablokowane pliki wykonywalne`, `OPTIONAL=true`, `214` komunikatów)
- **WARNING (obowiązkowy):** `1` — `INDEX 92` (`DPIAwarenessValidation`, `OPTIONAL=false`, `2` komunikaty)
- Testy opcjonalne nie stanowią samodzielnego blokera przyjęcia aplikacji Desktop Bridge do Microsoft Store.

---

## 2. Naprawa DPI (`DPIAwarenessValidation`, INDEX 92)

### Diagnoza przyczyny

Wyodrębnienie manifestu PE narzędziem `mt.exe` z dotychczasowego `SportCamHUD.exe` (`1.19.2.0`) wykazało, że manifest **był już poprawnie osadzony** (`mt.exe -validate_manifest` → `Parsing of manifest successful`, `CreateActCtxW` poza `WindowsApps` → `err=0`) i zawierał:

- `dpiAware`: `true/pm`
- `dpiAwareness`: `PerMonitorV2, PerMonitor`
- `requestedExecutionLevel`: `asInvoker`
- `longPathAware`: `true`
- `supportedOS`: `{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}`

Komunikat WACK brzmiał jednak *„Nie udało się przetworzyć pliku binarnego ... SportCamHUD.exe”* (nie: brak tagu DPI). Inspekcja nagłówka PE ujawniła, że launcher był kompilowany przez `.NET Framework csc.exe` jako czysty plik IL (`BinaryType="pe64_clr_64"`):

- `EntryPoint = 0x0`
- `Imports = []` (brak natywnych importów PE)
- `CheckSum = 0`
- `FileVersion / ProductVersion = 0.0.0.0` (brak `VERSIONINFO`)
- `RT_MANIFEST` `lang = 0`
- brak `HIGH_ENTROPY_VA` (`DllCharacteristics = 0x8540`)

### Zastosowana poprawka

Dodano natywny bootstrap launcher Win32 x64 w C (`tools/msix_launcher/SportCamHUDMsixLauncher.c`) kompilowany przez MSVC 14.44 (`/O2 /MT /SUBSYSTEM:WINDOWS /MACHINE:X64 /RELEASE /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /MANIFEST:EMBED /MANIFESTUAC:NO /MANIFESTINPUT:...`) w `tools/build_msix_release.py`:

- Zachowano wszystkie ustawienia manifestu (`dpiAware=true/pm`, `dpiAwareness=PerMonitorV2, PerMonitor`, `requestedExecutionLevel=asInvoker`, `longPathAware=true`, `supportedOS`), aktualizując `assemblyIdentity version` do `version_4part` (`1.19.2.1`) w renderowanej kopii w katalogu roboczym (`tools/sfx_launcher/SportCamHUD.exe.manifest` pozostaje nienaruszony dla EXE/portable).
- Dodano zasób `VERSIONINFO` (`FileVersion/ProductVersion = 1.19.2.1`, `CompanyName/ProductName = SportCamHUD`, `OriginalFilename = SportCamHUD.exe`) oraz ikonę aplikacji z `lang=0x0409`.
- Statyczne linkowanie CRT (`/MT`) eliminuje zarówno zależność od `.NET Framework`, jak i od zewnętrznego VC++ Redistributable.
- Wbudowana brama weryfikacji `verify_launcher_pe_and_manifest()` sprawdza po kompilacji: `native_pe=true`, `Subsystem=2`, `CLR dir=0`, `CheckSum=0x54172`, `DllCharacteristics=0x8160`, poprawność wyodrębnionego manifestu przez `mt.exe -validate_manifest` (`1405 B`).
- `tools/msix_launcher/SportCamHUDMsixLauncher.cs` pozostawiono bez zmian jako historyczne odniesienie.

### Rzeczywisty DPI awareness context w czasie działania (MSIX `1.19.2.1`)

| Proces / okno | API | Wynik |
| --- | --- | --- |
| `SportCamHUD.exe` (natywny launcher, uruchomiony przez `shell:AppsFolder`) | `GetProcessDpiAwareness` | `2` (`PROCESS_PER_MONITOR_DPI_AWARE`, `hr=0x0`) |
| `python.exe` (przed `QApplication`) | `GetProcessDpiAwareness` / `GetThreadDpiAwarenessContext` | `0` (`UNAWARE`, `is_pmv2=false`) |
| `python.exe` (po `QApplication`, uruchomiony zarówno samodzielnie, jak i jako potomek launchera) | `GetProcessDpiAwareness` / `GetThreadDpiAwarenessContext` | `2` (`PROCESS_PER_MONITOR_DPI_AWARE`, `is_pmv2=true`, `hr=0x0`) |
| `MainWindow` (PySide6) | `GetWindowDpiAwarenessContext` | `is_pmv2=true` |

Nie wprowadzono żadnych ręcznych wywołań ustawiających DPI po utworzeniu `QApplication` ani zmian konfliktujących z mechanizmem High DPI w Qt 6.

### Weryfikacja GUI przy skalowaniu `100%`, `125%`, `150%`, `200%`

Przetestowano bez trwałej zmiany ustawień monitorów użytkownika (izolowany `QT_SCALE_FACTOR = 1.0, 1.25, 1.5, 2.0` pod tożsamością pakietową MSIX `1.19.2.1`):

- `100%`: `exit=0`, `qt_dpr=1.0`, `window_is_pmv2=true`, okno `1400x900`, zrzut `44 995 B`
- `125%`: `exit=0`, `qt_dpr=1.25`, `window_is_pmv2=true`, zrzut OK
- `150%`: `exit=0`, `qt_dpr=1.5`, `window_is_pmv2=true`, zrzut `75 838 B`
- `200%`: `exit=0`, `qt_dpr=2.0`, `window_is_pmv2=true`, zrzut `103 319 B`

Wizualna kontrola zrzutów `100%` i `200%` potwierdziła ostre renderowanie wektorowe bez ucięcia etykiet i bez nakładania się paneli. Fizyczna zmiana skalowania monitora w ustawieniach Windows: `NOT TESTED` (zgodnie z ograniczeniem nietrwałego modyfikowania ekranów użytkownika).

---

## 3. Oczyszczenie pakietu MSIX (powtarzalny filtr budowania)

Dodano `prune_msix_stage()` wyłącznie w `tools/build_msix_release.py` (nie zmieniono `tools/build_portable_release.py`, publicznego EXE ani portable ZIP). Zachowano wszystkie licencje (`60` plików, `verify_licenses()` PASS), `dist-info/` i komplet `CorrespondingSource`.

Przed usunięciem modułów Qt sprawdzono importy w `src/` oraz **pełne domknięcie przechodnie importów PE** (`pefile`):

- **`QtWebEngine`:** **ZACHOWANY** — aktywnie używany w `src/gui/qt/garmin_login.py` (`QWebEngineCore`, `QWebEngineWidgets`). Usunięto wyłącznie zasoby **debug** (`*.debug.pak`, `v8_context_snapshot.debug.bin`) oraz nieużywane lokalizacje poza `en-US.pak` i `pl.pak`.
- **`QtQuick` / `QtQml`:** DLL-e `Qt6Qml.dll`, `Qt6Quick.dll`, `Qt6QuickWidgets.dll`, `Qt6Positioning.dll`, `Qt6WebChannel.dll`, `Qt6PrintSupport.dll` są **importowane przez `Qt6WebEngineCore.dll` / `Qt6WebEngineWidgets.dll`** — **ZACHOWANE**. Usunięto katalog `PySide6/qml/` (QWidgets nie używa QML), co zweryfikowano testem ładowania HTML w `QWebEngineView` pod tożsamością pakietową.
- **`QtDesigner` / `QtPdf` / `Tcl/Tk` / `numpy.f2py`:** brak zależności w `src/` i brak importów w domknięciu zachowanych DLL (po wykluczeniu pluginu `imageformats/qpdf.dll`) — bezpiecznie usunięte.

### Wykluczone kategorie i oszczędność rozmiaru (pełna lista w `msix_excluded_files.json`)

| Kategoria | Pliki | Rozmiar nieskompresowany | Uzasadnienie |
| --- | ---: | ---: | --- |
| `qt_dlls_unused` | `130` | `98.92 MiB` | DLL-e Qt poza przechodnim domknięciem PE używanych modułów (m.in. `Qt6Designer*`, `Qt6Pdf`, `Qt6Quick3D*`, `Qt63D*`, `Qt6Charts*`, `Qt6Graphs*`, `Qt6SerialPort`, `Qt6VirtualKeyboard`) |
| `webengine_debug` | `5` | `77.16 MiB` | Zasoby debug `QtWebEngine` (`*.debug.pak`, `v8_context_snapshot.debug.bin`) |
| `qtwebengine_locales_unused` | `51` | `42.46 MiB` | Lokalizacje Chromium poza `en-US.pak` i `pl.pak` |
| `qt_qml` | `2 519` | `25.39 MiB` | Moduły QML nieużywane przez `QWidgets`/`QWebEngineWidgets` |
| `pyside_dev` | `487` | `21.68 MiB` | `metatypes/`, `include/`, `typesystems/`, `glue/`, `scripts/`, `doc/`, `lib/`, `*.pyi`, `*.lib` |
| `qt_pyds_unused` | `45` | `14.05 MiB` | Nieużywane wiązania `PySide6/*.pyd` (zachowano 14 używanych/wymaganych) |
| `pyside_dev_exes` | `17` | `12.58 MiB` | `assistant.exe`, `designer.exe`, `linguist.exe`, `lrelease.exe`, `lupdate.exe`, `qml*.exe`, `balsam*.exe`, `qsb.exe`, `rcc.exe`, `svgtoqml.exe`, `uic.exe` (zachowano `QtWebEngineProcess.exe`) |
| `qt_plugins_unused` | `56` | `11.84 MiB` | Nieużywane grupy pluginów Qt (`sqldrivers`, `sceneparsers`, `assetimporters`, `renderers`, `qmltooling`, `designer`, `canbus`, `geoservices`, `qmllint`, `position`, `texttospeech`, `geometryloaders`, `webview`, `sensors`, `scxmldatamodel`, `renderplugins`, `vectorimageformats`, `platforminputcontexts`, `imageformats/qpdf.dll`) |
| `qt_translations_unused` | `166` | `8.23 MiB` | Tłumaczenia narzędzi deweloperskich i nieużywanych modułów (`designer_*`, `linguist_*`, `assistant_*`, `qtdeclarative_*`, itp.) |
| `tcltk` | `3` | `5.35 MiB` | `_tkinter.pyd`, `tcl90.dll`, `tcl9tk90.dll` (`tkinter` jest już wykluczony i nieużywany) |
| `python_scripts` | `30` | `3.00 MiB` | Skrypty/wrappery CLI (`pyside6-*.exe`, `f2py.exe`, `numpy-config.exe`, `idna.exe`, `normalizer.exe`, `cffi-gen-src.exe`, `curl-cffi.exe`, `fitdump`) |
| `numpy_f2py` | `45` | `0.56 MiB` | Nieużywany generator kodu Fortran-Python |
| `python_venv` | `10` | `0.55 MiB` | Szablony `venv`, `venvlauncher.exe`, `venvwlauncher.exe`, `Activate.ps1` |
| `shiboken_dev` | `49` | `0.35 MiB` | Pliki `*.cmake`, `include/`, `*.lib`, `*.pyi`, `doc/` w `shiboken6` |
| **RAZEM** | **`3 613`** | **`322.12 MiB`** | `337 771 500 B` nieskompresowanych danych |

### Porównanie rozmiaru MSIX przed i po

| Metryka | `1.19.2.0` (przed) | `1.19.2.1` (po) | Różnica |
| --- | ---: | ---: | ---: |
| Rozmiar `.msix` [B] | `448 017 281` | `337 095 197` | **`-110 922 084` (`-24.76%`)** |
| Rozmiar `.msix` [MiB] | `427.26 MiB` | `321.48 MiB` | **`-105.78 MiB`** |
| Liczba plików | `6 668` | `3 051` | **`-3 617`** |
| Rozmiar nieskompresowany | `1 142.67 MiB` | `815.70 MiB` | **`-326.97 MiB`** |

Po oczyszczeniu ponowne uruchomienie `verify_bundled_imports()` sprawdziło `95` modułów — brak brakujących zależności wymaganych (wyłącznie opcjonalne `fcntl`, `google*`, `tools`).

---

## 4. Klasyfikacja `Blocked executables` (`INDEX 88`, `214` komunikatów)

| Kategoria | Liczba w `1.19.2.0` | Opis i działanie |
| --- | ---: | --- |
| Nieużywane narzędzia deweloperskie / moduły | `63` | `pyside6-*.exe`, `f2py.exe`, `numpy-config.exe`, `idna.exe`, `normalizer.exe`, `venvlauncher.exe`, `Activate.ps1`, `assistant.exe`, `ShibokenHelpers.cmake`, `Qt6Designer*`, `Qt6Pdf`, `Qt6Quick3D*`, `*.debug.pak`, `tcl90.dll`, `tcl9tk90.dll` — **usunięte** filtrem `prune_msix_stage()`. |
| Rzeczywiste API uruchamiania procesów w runtime | `13` | `SportCamHUD.exe`, `python314.dll`, `libmpv-2.dll`, `Qt6Core.dll`, `Qt6WebEngineCore.dll`, `opengl32sw.dll`, `qwindows.dll`, `qdirect2d.dll` — niezbędne dla działania aplikacji (launch Python/FFmpeg/FFprobe/QtWebEngineProcess). Pozostawione. |
| Trafienia `PowerShell` w plikach aplikacji | `6` | Szczegóły poniżej — `2` rzeczywiste wywołania zastąpione natywnymi API Windows, `3` to komentarze, `1` to opcjonalny fallback WMI. |
| Ciągi znaków `cmd`/`reg` w plikach aplikacji | `27` | Nazwy zmiennych (`cmd`, `reg`) — nie zaciemniano ani nie zmieniano nazw. |
| Fałszywe / trzecie trafienia analizy ciągów | `105` | Biblioteki standardowe Pythona i zależności (`cv2.pyd`, `ffmpeg.exe`, `ffprobe.exe`, `Qt6Gui.dll`, `icudtl.dat`, itp. — np. podciągi `CdB`, `CSI`, `DNX`, `reg`). Pozostawione. |

### Przegląd odwołań PowerShell w 6 wskazanych plikach

| Plik | Stan przed | Działanie |
| --- | --- | --- |
| `src/gui/qt/mpv_hwdec.py` | Rzeczywiste wywołanie `powershell Get-CimInstance Win32_VideoController` | **Zastąpione** bezpośrednim wywołaniem DXGI (`_enumerate_dxgi_physical_gpus()` z `src.gui.qt.hardware_info`). Zweryfikowane na żywo: `AMD Radeon (TM) Graphics`. |
| `src/gui/qt/tabs/render_tab.py` | Awaryjny fallback `powershell Get-Process` (tylko gdy `psutil` i `psapi.GetProcessMemoryInfo` zawiodą) | **Zastąpione** przez `kernel32.K32GetProcessMemoryInfo`. |
| `src/monitoring/cpu_power_monitor.py` | Opcjonalny fallback WMI (`root\LibreHardwareMonitor` / `root\OpenHardwareMonitor`), gdy nie działa Core Temp / HWiNFO | **Pozostawione** — brak wbudowanego API COM/WMI w czystym Pythonie, zachowano pełny pomiar energii. |
| `src/runtime_paths.py` | Tylko komentarz | Bez zmian. |
| `src/ffmpeg/backend_capabilities.py` | Tylko komentarz (deleguje do DXGI w `hardware_info._get_gpus()`) | Bez zmian. |
| `src/monitoring/intel_power_monitor.py` | Tylko komentarze | Bez zmian. |

---

## 5. Naprawa generatora `WACK_SUMMARY.md`

- Utworzono `tools/generate_wack_summary.ps1`, który poprawnie odczytuje tekst elementu `RESULT` przez `$t.SelectSingleNode("RESULT").InnerText.Trim()` (eliminując błąd `System.Xml.XmlElement`).
- Zaktualizowano `LocalDev/Run_WACK_Admin.ps1` oraz utworzono `LocalDev-1.19.2.1/Run_WACK_Admin.ps1`, by korzystały z nowego generatora.
- Raport zawiera teraz: `PASS`/`FAIL`/`WARNING`, `OPTIONAL=true/false`, tabelę liczności per kategoria, liczbę komunikatów per test, osobną sekcję problemów obowiązkowych, `OVERALL_RESULT`, tożsamość pakietu oraz jawne ostrzeżenie, że kod wyjścia `appcert.exe=0` nie oznacza automatycznego wyniku `PASS`.
- Przetestowano na istniejącym `WACK_SportCamHUD_1.19.2.0.xml`: `OVERALL_RESULT=WARNING`, `PASS=22` (`12` mand / `10` opt), `WARNING=1` (`1` mand), `FAIL=1` (`1` opt), `MANDATORY_ISSUES=1`, `TOTAL_MESSAGES=216`.

---

## 6. Nowy pakiet MSIX LocalDev (`1.19.2.1`)

- Lokalizacja: `SportCamHUD-1.19.2-RC\LocalDev-1.19.2.1\SportCamHUD-1.19.2.1-x64.msix`
- Rozmiar: `337 095 197 B` (`321.48 MiB`)
- SHA-256: `f0af2f8d430e6ee78e772b29f31d86de2f4c3e3358daa233d786b8a1170c61fd`
- Podpis: istniejący lokalny certyfikat deweloperski (`4D05812FD15F84DCA6043D537855A0AAA5C13575`)
- Commit źródłowy: `616eda8b1ef5bc2f9b04187076c6e590e13462a5`
- `APP_VERSION`: `1.19.2` (bez zmian), `msix_version`: `1.19.2.1`
- `sc_h_d3d11_generic.dll` SHA-256: `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053` (EXACT MATCH)
- Nie przebudowywano: FFmpeg, libmpv, bibliotek GPU, Pythona, OpenCV ani PYD telemetrii.
- Wygenerowano: `msix_build_info.json`, `msix_excluded_files.json`, `SportCamHUD-1.19.2.1-x64.msix.sha256`, `SHA256SUMS.txt`.
- Pakiet RC `LocalDev\SportCamHUD-1.19.2.0-x64.msix` nie został nadpisany.

---

## 7. Wyniki instalacji i walidacji pod tożsamością pakietową

1. **Testy jednostkowe:** `tests/test_p10_58a_msix_store_compatibility.py` → **`8 passed in 5.05s`**.
2. **Aktualizacja w miejscu (`Add-AppxPackage`):** `1.19.2.0 → 1.19.2.1` zakończona sukcesem (`Status=Ok`, `SignatureKind=Developer`). Wszystkie pliki danych użytkownika Store zachowane (`10 → 10`, `diffs=0` przed uruchomieniem; po uruchomieniu `app_preferences.json` wzrósł o `+23 B` o klucz `"hud_profiles": []` z przyrostowej migracji P10.60D2 — wszystkie ustawienia, kolejka, układ i cache map nienaruszone).
3. **Walidacja runtime (`Invoke-CommandInDesktopPackage`, izolowany sandbox `Store`, `exit=0`):**
   - `PackageFullName`: `SportCamHUD.LocalDev_1.19.2.1_x64__qd1bkbsbzd9mc`, `channel=microsoft_store`, `APP_VERSION=1.19.2`, `build_meta.commit=616eda8`.
   - **AutoUpdate:** `store_managed_updates=true`, `should_auto_check=false`, `check_now()="store_managed"`, UI aktualizacji GitHub ukryte.
   - **Telemetria:** FIT `1615` rekordów / `25` pól; syntetyczny GPX (bez prywatnych współrzędnych) `25` rekordów.
   - **WebEngine / GUI / zasoby / libmpv:** `QWebEngineView` poprawnie załadował HTML po oczyszczeniu; `mpv v0.41.0-920-gdd5d17d32` zainicjalizowany (`GPU: AMD, hwdec=d3d11va,dxva2,auto`); `81` ikon PNG, SVG OK, `rower_ico.png` `[196, 256]`, `PIL` OK, `ExportQueue` OK.
   - **Sprzęt i moc:** DXGI zwrócił `AMD Radeon (TM) Graphics (sterownik 31.0.21925.1001)` bez PowerShell; `cpu_power_monitor` / `intel_power_monitor` import OK; ADLX GPUPower odczytywał rzeczywiste W/Wh.
   - **QP Analyzer:** `analyze_qp()` przeanalizował wynikowy HLG MP4 (`60` kl., `avg=23.1`, `median=26.0`, `min=13`, `max=27`, `2.398 s`).
   - **Binaria runtime:** `ffmpeg.exe` / `ffprobe.exe` rozwiązywane z `WindowsApps`.
4. **Krótkie eksporty 60-klatkowe (`LIVE MUX`, zero pośrednich plików audio):**
   - **HLG (`Generic D3D11`, `GX020079.mp4` + `GX020079.fit`, 1080p, 60 kl.):** `exit=0`, `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `fallback_reason=none`, `hevc Main 10`, `yuv420p10le`, `bt2020nc/arib-std-b67/bt2020`, `rotation=-180`, `nb_frames=60`, `aac 48000 Hz stereo (93 frames)`, `14 922 412 B`, `14.3 FPS` potok, `ADLX avg=29.45 W / 0.0291 Wh`.
   - **SDR (`AMD Native`, `--amd-hdr-mode tonemap_sdr`, `GX020079.mp4` + `GX020079.fit`, 1080p, 60 kl.):** `exit=0`, `actual_backend=amd`, `actual_encoder=amd`, `fallback_reason=none`, `hevc Main`, `yuv420p`, `bt709/bt709/bt709`, `nb_frames=60`, `aac 48000 Hz stereo (94 frames)`, `14 362 503 B`, `DIRECT_NATIVE_FPS=28.69`, `effective_fps=15.14`, `ADLX avg=24.72 W / 0.049 Wh`.
   - **Uwaga:** wywołanie `generic_d3d11_real_export.py --encoder generic --amd-hdr-mode tonemap_sdr` zachowało HLG/BT.2020 zgodnie z kontraktem Generic D3D11 (nie wykonuje tone-mappingu); dlatego rzeczywisty eksport SDR zweryfikowano przez `--encoder amd --amd-hdr-mode tonemap_sdr`.
   - **Pośrednie pliki audio:** `0`.
   - **Pozostałe procesy `WindowsApps`:** `0`.

---

## 8. Polecenie ponownego uruchomienia WACK (Administrator)

Nie obchodzono UAC. Aby zweryfikować pakiet `1.19.2.1` w WACK, zamknij wszystkie okna SportCamHUD, otwórz **Windows PowerShell jako Administrator** i wykonaj:

```powershell
powershell -ExecutionPolicy Bypass -File "C:\_DEV\SportCamHUD-1.19.2-RC\LocalDev-1.19.2.1\Run_WACK_Admin.ps1"
```

Wyniki zostaną zapisane w:

- `LocalDev-1.19.2.1\WACK_Results\WACK_SportCamHUD_1.19.2.1.xml`
- `LocalDev-1.19.2.1\WACK_Results\WACK_SUMMARY.md`

---

## 9. Ograniczenia, NOT TESTED i ryzyko regresji

- **`NOT TESTED`:**
  - Ponowne uruchomienie WACK (`appcert.exe`) dla `1.19.2.1` — wymaga podniesienia uprawnień UAC/Administrator.
  - Fizyczne przełączenie DPI w ustawieniach Windows (zastąpiono testem `QT_SCALE_FACTOR` `100%/125%/150%/200%`).
  - Karty NVIDIA / Intel (brak na tej stacji testowej).
  - Rzeczywiste logowanie OAuth do Garmin Connect (zweryfikowano załadowanie silnika `QWebEngineView` i HTML bez sieci).
  - Pełny pakiet `pytest` oraz benchmarki wydajnościowe (poza zakresem zadania).
- **Ryzyko regresji:** niskie. Zmiany obejmują natywny launcher MSIX, odtwarzalny filtr oczyszczania wyłącznie etapu MSIX (zweryfikowany testem importów, `QWebEngineView`, `libmpv` i eksportami HLG/SDR), zastąpienie 2 zbędnych wywołań PowerShell przez natywne DXGI/`K32GetProcessMemoryInfo` oraz poprawę parsera XML w generatorze `WACK_SUMMARY.md`.
- **Publikacja:** `main` nie został wypchnięty; publiczne tagi `1.19.1` i `1.19.2` oraz `APP_VERSION=1.19.2` pozostały niezmienione; nie publikowano żadnego wydania ani pakietu Store.
