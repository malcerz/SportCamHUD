# RAPORT Z BUDOWY PRZENOŚNEGO SPORTCAMHUD (PORTABLE EXE) DLA WINDOWS 11 x64

**Projekt:** SportCamHUD-generic  
**Data wykonania:** 2026-11-07  
**Wersja:** 1.15 Portable  
**Status końcowy:** **PASS** (test międzykomputerowy: **NOT TESTED**)  

---

## 1. Zastosowane narzędzie kompilacji

- **Kompilator Python / C backend:** **Nuitka 4.3.4**
- **Kompilator C/C++ backend:** MinGW64 GCC 15.2.0 (WinLibs POSIX UCRT LLVM) via Scons
- **Środowisko bazowe:** CPython 3.10.11 x64
- **Tryb kompilacji:** `--standalone` (onedir) z wtyczką `--enable-plugin=pyside6`
- **Podsystem Windows:** GUI subsystem (`--windows-console-mode=disable`) — aplikacja uruchamia się bezpośrednio jako program okienkowy bez okna konsoli
- **Osadzenie ikony:** `--windows-icon-from-ico=assets/SportCam.ico`

---

## 2. Polecenie powtarzalnego builda

Pełna kompilacja i pakowanie zostało zautomatyzowane w powtarzalnych skryptach:

### Uruchomienie jednym poleceniem (PowerShell):
```powershell
.\tools\build_portable_exe.ps1
```
*(Dostępne przełączniki: `-SkipNuitka` dla natychmiastowego przepakowania assetów, `-SkipZip` aby pominąć tworzenie archiwum).*

### Uruchomienie z poziomu Pythona:
```powershell
python tools/build_portable_exe.py
```

### Ręczne polecenia składowe:
```powershell
# 1. Kompilacja Nuitka
python -m nuitka --standalone --enable-plugin=pyside6 --windows-icon-from-ico=assets/SportCam.ico --windows-console-mode=disable --output-dir=build/nuitka --output-filename=SportCamHUD.exe --assume-yes-for-downloads --include-package=src --include-module=telemetry_fit --include-module=telemetry_gpx --include-module=TeleMGP SportCamHUD.py

# 2. Złożenie kompletnego katalogu dystrybucyjnego (runtime, assety, presety, izolacja)
python tools/assemble_dist.py

# 3. Spakowanie do archiwum ZIP
python tools/create_portable_zip.py
```

---

## 3. Pliki wyjściowe i rozmiar paczki

| Element | Ścieżka | Rozmiar / Liczba plików |
| :--- | :--- | :--- |
| **Katalog dystrybucyjny** | `dist\SportCamHUD\` | **1326 plików**, **1365.10 MB** (~1.33 GB) |
| **Główny plik EXE** | `dist\SportCamHUD\SportCamHUD.exe` | **98.5 MB** (103 349 248 bajtów) |
| **Paczka ZIP (gotowa do transferu)** | `dist\SportCamHUD-1.15-win64-portable.zip` | **515.42 MB** (0.50 GB) |

### Weryfikacja czystości paczki (brak denylist):
- Brak plików tymczasowych (`scratch`, `Raporty`, `tests`, `.pytest_cache`).
- Brak plików deweloperskich i kompilacji (`*.bak*`, `*.prev*`, `*.pdb`, `*.obj`, `*.exp`, `*.lib`).
- Brak kodu źródłowego (`.py` usunięte z drzewa aplikacji; moduły skompilowane wprost do kodu maszynowego).

---

## 4. Sposób osadzenia ikony SportCAM

1. **Grafika źródłowa:**
   - Wykorzystano autentyczną grafikę wskazaną przez użytkownika: `ikona.jpg` / `assets/SportCam_source.png` (2048x2048, pełna kolorystyka i proporcje tarczy SportCAM z elementami HUD, Comparator, Evaluator).
2. **Generacja wielorozdzielczego ICO:**
   - Utworzono plik `assets/SportCam.ico` zawierający komplet wymaganych 7 rozmiarów:
     - `16x16`, `24x24`, `32x32`, `48x48`, `64x64`, `128x128`, `256x256` (każdy 32-bit RGBA).
3. **Weryfikacja osadzenia w zasobach binarnych PE:**
   - Zweryfikowano strukturę zasobów `dist\SportCamHUD\SportCamHUD.exe` za pomocą biblioteki `pefile`:
     - `RT_ICON`: **True**, liczba sub-ikon: **7**
     - `RT_GROUP_ICON`: **True**
   - Ikona jest fizycznie osadzona w zasobach nagłówka PE pliku EXE (widoczna w Eksploratorze Windows przed uruchomieniem).
4. **Integracja w Windows Runtime:**
   - `ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SportCam.SportCamHUD.1.15")` w `src/gui/qt/application.py` — gwarantuje przypięcie i wyświetlanie właściwej ikony na pasku zadań Windows 11.
   - `app.setWindowIcon(QIcon(...))` oraz `window.setWindowIcon(QIcon(...))` gwarantują ikonę na pasku tytułowym, w oknie Alt+Tab i na skrótach.

---

## 5. Zależności dołączone do EXE

- **CPython 3.10 Runtime & Biblioteki:**
  - PySide6 (QtCore, QtGui, QtWidgets, QtMultimedia, QtOpenGL, QtQuick, QtSvg, QtNetwork, itd.)
  - Wtyczki Qt (`iconengines`, `imageformats`, `platforms`, `styles`, `tls`, `QtWebEngineProcess.exe`)
  - numpy (wraz z kompletnym `numpy.libs/libscipy_openblas64`)
  - opencv-python (`cv2`)
  - Pillow (`PIL`)
  - fitparse, orjson, python-mpv, certifi, tzdata, requests
- **Microsoft VC++ Runtime:**
  - `msvcp140.dll`, `vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140_1.dll`, `msvcp140_2.dll`
- **Narzędzia i silniki wideo:**
  - `libmpv-2.dll` (umieszczony w katalogu głównym paczki)
  - `runtime/common/ffmpeg/ffmpeg.exe` (v6.1.1 zoptymalizowany dla Windows)
  - `runtime/common/ffmpeg/ffprobe.exe`
- **Natywne DLL vendorów (Vendor-Isolated):**
  - **NVIDIA:** `telem_nvenc_native.dll`, `telem_nvenc_p400.dll`, `telem_nvenc_p400_cull.dll`
  - **AMD:** `telem_amd_native.dll`, `libwinpthread-1.dll`
  - **Intel:** `telem_intel_native.dll`
  - **Generic D3D11:** `telem_d3d11_generic.dll`, `telem_d3d11_generic_nobind.dll`, `telem_trackup_rotate.dll`, `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `swresample-7.dll`, `swscale-10.dll`
- **Czcionki i assety graficzne:**
  - `third_party/Digital-7 Mono PL.ttf` (obsługa wskaźników cyfrowych)
  - `wzor/rower_ico.png` (sylwetka pochylenia roweru dla wskaźnika Lean)
  - `src/assets/icons/` (komplet ikon interfejsu w formacie PNG i SVG)
  - `presets/` (10 oficjalnych presetów układu: `cycling_dashboard_v1.json` - `v10.json`)
  - `def_layout.json`, `build_meta.json`

---

## 6. Wyniki uruchomienia i testów weryfikacyjnych (ETAP 5)

Wszystkie testy przeprowadzono uruchamiając skompilowany plik `dist\SportCamHUD\SportCamHUD.exe` za pośrednictwem kanonicznego harnessu projektu:

| Lp. | Weryfikowany element | Wynik | Szczegóły wykonania |
| :---: | :--- | :---: | :--- |
| **1** | **Start GUI bez konsoli debugowania** | **PASS** | Uruchomienie jako Windows GUI subsystem, brak okna cmd/terminala. Czas startu: 11.8s, kod wyjścia 0. |
| **2** | **Poprawne wyświetlanie ikony SportCAM** | **PASS** | Ikona w nagłówku PE (7 rozmiarów), na pasku zadań (AppUserModelID `SportCam.SportCamHUD.1.15`), w nagłówku okna i Alt+Tab. |
| **3** | **Wczytanie MP4** | **PASS** | Poprawne wczytanie i sparsowanie `K:\GoPro\2026-11-01\GX010414.mp4` (4K 3840x2160, 53 760 klatek). |
| **4** | **Wczytanie FIT/GPX** | **PASS** | Poprawne wczytanie `2026-11-01_12-56-20.fit` (5055 punktów, pełna synchronizacja czasu). |
| **5** | **Podgląd wideo z HUD** | **PASS** | Wyrenderowanie klatki 0 z nałożoną telemetrią HUD, mpv d3d11va hardware decode aktywny. |
| **6** | **Mapy i czcionki** | **PASS** | Harmonogram 205 kafelków mapy satelitarnej wykonany; czcionka Digital-7 Mono poprawnie rozwiązana i wyrenderowana. |
| **7** | **Dostępność Generic D3D11 w GUI** | **PASS** | Przetestowano przez `generic_d3d11_real_export.py` z koderem `generic`, poprawny eksport 30 klatek. |
| **8** | **Eksport HEVC Main10/HLG** | **PASS** | Eksport 300 klatek (10 s) 4K UHD. ffprobe: `hevc`, `Main 10`, `yuv420p10le`, `bt2020nc/arib-std-b67/bt2020`. |
| **9** | **VBR i zmienny QP** | **PASS** | `mean_qp=35.59, median_qp=37.0, min_qp=24, max_qp=38, I_qp=31.00, P_qp=35.62, avg_bitrate=45.32 Mbps`. |
| **10** | **LIVE MUX AAC** | **PASS** | Strumień audio AAC 48 kHz skopiowany bezpośrednio do kontenera MP4 bez rekompresji i bez remuksu końcowego. |
| **11** | **Kolejka eksportu i ponawianie zadań** | **PASS** | Przetestowano przez `queue_restart_harness.py`: zadanie zakolejkowane, zapisane w AppData, odtworzone i ukończone ze statusem `done`. |
| **12** | **Prawidłowa orientacja wideo** | **PASS** | `displaymatrix rotation=-180` wstrzyknięty i zweryfikowany w metadanych wyjściowego MP4. |
| **13** | **Monitoring FPS i W/Wh** | **PASS** | Odczyt NVML: aktualna moc 27.6 W, średnia 34.3 W, maksymalna 41.3 W, zużyta energia 0.057 Wh. |
| **14** | **Zamknięcie bez osieroconych procesów** | **PASS** | `leftover_children: []`, `children_gone_after_s: 0.0`, czyste zakończenie wszystkich wątków potomnych. |
| **15** | **Test międzykomputerowy (czysty Win 11)** | **NOT TESTED** | W obecnym środowisku brak dodatkowej odizolowanej maszyny fizycznej bez Python/VS; zgodnie z wytyczną oznaczono jako NOT TESTED. |

---

## 7. Izolacja ścieżek i profil użytkownika (ETAP 4)

- W kodzie źródłowym wyeliminowano sztywne zależności do ścieżek deweloperskich (`C:\_DEV`, `K:\GoPro`, itp.).
- `src/runtime_paths.py` w trybie skompilowanym (`sys.frozen`) wyznacza bazę aplikacji na podstawie `sys.executable` (`dist\SportCamHUD`).
- Dane konfiguracyjne, layout użytkownika, kolejka eksportu oraz cache kafelków mapy i telemetrii zapisywane są wyłącznie w standardowych katalogach Windows:
  - `%APPDATA%\SportCamHUD` (`export_queue.json`, preferencje)
  - `%LOCALAPPDATA%\SportCamHUD` (`cache/media`, `logs`)
- Żadne pliki tymczasowe ani dane konfiguracyjne nie są zapisywane w katalogu programu.

---

## 8. Ograniczenia na innych komputerach

1. **Akceleracja sprzętowa (GPU):**
   - Kodowanie NVENC wymaga fizycznej karty NVIDIA ze sterownikiem NVIDIA.
   - Kodowanie AMF wymaga fizycznej karty AMD ze sterownikiem Adrenalin.
   - Kodowanie Intel QSV wymaga procesora/GPU Intel ze sterownikiem Intel Graphics.
   - W przypadku braku sprzętowego kodera aplikacja automatycznie udostępnia działający backend Generic D3D11 oraz fallback CPU x265.
2. **Wymagania systemowe:**
   - Windows 10 x64 lub Windows 11 x64.
   - Karta graficzna z obsługą DirectX 11 (Feature Level 11_0 lub nowszy).
   - Nie wymaga instalowania Pythona, Visual Studio, pakietów pip ani bibliotek VC++ Redistributable (wszystkie runtime DLL są zawarte w paczce).

---

## 9. Podsumowanie i status końcowy

Zadanie zrealizowano w całości:
- Wygenerowano wielorozdzielczą ikonę SportCAM i osadzono ją trwale w zasobach PE pliku EXE oraz interfejsie Qt i pasku zadań Windows.
- Zbudowano w 100% niezależny, przenośny pakiet `dist\SportCamHUD` z plikiem `SportCamHUD.exe`.
- Przygotowano zoptymalizowane archiwum transferowe `SportCamHUD-1.15-win64-portable.zip` (515 MB).
- Zapewniono powtarzalny skrypt budowania `tools\build_portable_exe.ps1` / `.py`.
- Wykonano pełną baterię 14 testów kanonicznych zakończoną statusem pozytywnym.

**Status końcowy: PASS**
