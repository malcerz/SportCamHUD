# RAPORT Z WYDANIA PRZENOŚNEGO SPORTCAMHUD (PORTABLE EXE) PO NAPRAWIE GPMF I KOMPASU

**Projekt:** SportCamHUD-generic  
**Data wydania:** 2026-11-07  
**Wersja:** 1.15 Portable  
**Status końcowy:** **PASS** (test międzykomputerowy na czystym Win 11: **NOT TESTED**)

---

## 1. Zawarte poprawki

W nowej wersji skompilowanej przenośnej paczki uwzględniono komplet aktualnych zmian z gałęzi produkcyjnej:

1. **Niezależny kurs kompasu NVIDIA (`compass#heading`):**
   - Rozdzielenie kanału kursu tarczy kompasu od kursu mapy Track-Up (`map_heading_deg`).
   - Zachowanie niezmiennego ABI struktury `TelemFrameState` (656 bajtów, `#pragma pack(1)`).
   - Wprowadzenie dedykowanego wektora `compass#heading` w `nvidia_metric_values.py` i obsługa w DLL NVIDIA (`SetCompassHeading`).
   - Wdrożenie produkcyjnej biblioteki DLL: `telem_nvenc_native.dll` o SHA256 `790de0e9a88535d16b7d6f9b89cf42ccd91170262b188d7f2d063d4b012ced0c`.
   - Poprawka indeksowania tablicy stanów przy `start_frame > 0` w `nvidia_native_exporter.py`.

2. **Naprawione przełączanie FIT / GPX / GPMF i `DATA_REBIND`:**
   - Implementacja modułu `src/hud_source_rebind.py` (`rebind_prepared_hud_data`, `source_binding_changes`).
   - Natychmiastowe przeliczanie zmienionych kolumn (`ind_*`, `speed`, `alt`) na tej samej siatce czasowej `target_ts` w ułamku sekundy (~0,002–0,35 s) zamiast długiego pełnego przygotowania HUD (~13–15 s).
   - Dynamiczna aktualizacja flag dostępności (`indicator_availability`) oraz zakresów `auto_ranges` dla wskaźników gauge i bar.
   - Eliminacja błędu utraty widoczności wskaźników w podglądzie CPU i eksportach Generic/CPU po zmianie źródła w GUI.
   - Prawidłowe odtwarzanie i czyszczenie wartości legacy (`speed_value`, `alt_value`) przy powrocie ze źródła nieobecnego (np. brak FIT).

3. **Prędkość GPMF 2D i działający fallback:**
   - Zgodność 2D km/h w regule ekstrakcji telemetrii GoPro GPMF.
   - Bezpieczny i zweryfikowany fallback parsera GPMF w Pythonie 3.10 bez wymuszania niezgodnej binarki cp314.

4. **Integralność środowiska dystrybucyjnego (Portable):**
   - Ścisła izolacja ścieżek użytkownika (`%APPDATA%`, `%LOCALAPPDATA%`) poprzez `runtime_paths.py` i `config_paths.py`.
   - Poprawnie osadzona wielorozdzielcza ikona SportCAM w nagłówku PE pliku EXE (7 formatów od 16x16 do 256x256) oraz na pasku zadań Windows (`SportCam.SportCamHUD.1.15`).
   - Kompletny zestaw bibliotek i silników: PySide6, FFmpeg 6.1.1, `libmpv-2.dll`, natywne DLL (NVIDIA, AMD, Intel, Generic D3D11), czcionka Digital-7 Mono PL.

---

## 2. Wyniki prawdziwego EXE (Test na odizolowanym środowisku)

Paczka ZIP została rozpakowana poza repozytorium do katalogu `J:\pip\tmp\portable_exe_release_test\SportCamHUD\`.  
Wszystkie testy wykonano uruchamiając fizyczny plik `SportCamHUD.exe`, weryfikując zachowanie w trybie skompilowanym (`sys.executable = SportCamHUD.exe`).

| Weryfikowany element | Wynik | Szczegóły wykonania |
| :--- | :---: | :--- |
| **Kompilacja Nuitka** | **PASS** | Nuitka 4.3.4, MinGW64 GCC 15.2.0, standalone onedir. Czas kompilacji: 327.3s, 833 jednostki C. |
| **Pakowanie ZIP** | **PASS** | `SportCamHUD-1.15-win64-portable.zip` (515.48 MB, 1326 plików). |
| **Kopia rollback** | **PASS** | Poprzednia paczka zachowana jako `SportCamHUD-1.15-win64-portable-rollback-20261107-1620.zip` (SHA256: `04D1EC6B...`). |
| **Start GUI EXE** | **PASS** | Czas inicjalizacji i wyświetlenia okna: **3.65s** (całkowity czas procesu: 4.63s). Subsystem Windows GUI (brak okna konsoli). |
| **Osadzona ikona SportCAM** | **PASS** | `RT_GROUP_ICON`: True, `RT_ICON`: True (7 pod-ikon), `app.windowIcon().isNull()` = False. |
| **Wczytanie GX010429.MP4** | **PASS** | Wczytanie 10.4 GB wideo 4K (28:37, 51 466 klatek) bez FIT i GPX; czas wczytania projektu: ~18s. |
| **Przełączanie fit → gpmf → fit → gpmf** | **PASS** | `DATA_REBIND` wykonany w 0.002s; brak długiego pełnego przeliczania HUD. Bitowa tożsamość zrzutów PNG stanu B i D (`307EFD94...`) oraz A i C (`0AB621C2...`). |
| **Odtwarzanie i przewijanie** | **PASS** | Pomyślny seek i rendering podglądu na pozycjach 02:00 (120s), 07:37 (457s), 20:00 (1200s); średni czas klatki: 0.36s. |
| **Restart EXE** | **PASS** | Ponowne uruchomienie instancji `SportCamHUD.exe` w 3.49s, odtworzenie stanu, zamknięcie z kodem 0. |
| **Czystość procesów** | **PASS** | `leftover_children: []`, brak jakichkolwiek osieroconych procesów w tle. |

---

## 3. Wyniki trzech wskaźników (GX010429.MP4, t = 07:37 / klatka 13696)

Weryfikacja na materiale wideo `K:\GoPro\2026-11-06\GX010429.MP4` bez zewnętrznych plików FIT/GPX:

| Wskaźnik | Konfiguracja | Oczekiwana wartość | Rzeczywista wartość z EXE | Status |
| :--- | :--- | :---: | :---: | :---: |
| **speed_text** | `form=gauge`, `source=gpmf` | ~15,4 km/h | **15,418 km/h** | **PASS** |
| **alt_text** | `form=bar`, `source=gpmf` | ~71 m | **70,946 m** | **PASS** |
| **compass** | `form=gauge`, `field=heading` (Hybrid) | ~332° | **331,921°** | **PASS** |

### Szczegółowa weryfikacja niezależności i zakresów:
1. **Niezależność kursu kompasu od mapy Track-Up:**
   - Na klatce 13696 (07:37): kompas = **331,921°**, obrót mapy (`map_heading`) = **331,457°**.
   - Na klatce 3596 (02:00): kompas = **54,361°**, obrót mapy = **59,240°**.
   - Na klatce 35964 (20:00): kompas = **1,650°**, obrót mapy = **3,455°**.
   - Kompas nie jest już nadpisywany przez `map_heading_deg`; tarcza i tekst kompasu reagują wyłącznie na estymatę kursu Hybrid.
2. **Zakresy auto_scale:**
   - Przed poprawką wskaźniki po przełączeniu utykały na domyślnych zakresach 0–30 i 0–1000.
   - Po poprawce `DATA_REBIND` wyznacza dynamiczne zakresy dla profilu GPMF:
     - `speed_text`: **[0.094, 41.873] km/h**
     - `alt_text`: **[4.139, 77.033] m**
3. **Wizualna obecność wskaźników w podglądzie:**
   - Zrzut `step_B_nv.png` potwierdza poprawny render tarczy prędkości 15,4 km/h, słupka wysokości 71 m, tarczy kompasu 332° oraz obróconej kafelkowej mapy satelitarnej Track-Up (138/138 kafelków).

---

## 4. Wyniki eksportu z rzeczywistej aplikacji Portable

Przeprowadzono rzeczywiste renderowanie wideo ze skompilowanego `SportCamHUD.exe`:

| Parametr weryfikacji | Eksport NVIDIA Native (120 klatek) | Eksport Generic D3D11 (60 klatek) |
| :--- | :--- | :--- |
| **Plik wynikowy** | `export_nvidia_native_120.mp4` | `export_generic_d3d11_60.mp4` |
| **Rozmiar i czas** | **23.41 MB** (23 409 052 B) w **0.35s** (**346.9 FPS**) | **9.83 MB** (9 832 152 B) w **9.6s** |
| **Format wideo** | HEVC Main 10 (`yuv420p10le`), BT.2020nc, HLG (`arib-std-b67`) | HEVC Main 10 (`yuv420p10le`), BT.2020nc, HLG (`arib-std-b67`) |
| **Rozdzielczość / FPS** | 3840×2160 UHD @ 29.97 FPS | 3840×2160 UHD @ 29.97 FPS |
| **Sterowanie bitrate / QP** | **VBR Default**: średni QP = **21.38**, min QP = **18**, max QP = **24**, I-frame QP = **21.00**, P-frame QP = **21.39**, średni bitrate = **46.51 Mbps** | **ABR 40M**: średni bitrate = **39.01 Mbps** |
| **Dźwięk (LIVE MUX)** | AAC LC 48 kHz stereo, 188 pakietów, bezpośrednie kopiowanie ze źródła (`GoPro AAC`), brak plików pośrednich i remuksu końcowego | AAC LC 48 kHz stereo, 93 pakiety, `audio=copy` |
| **Orientacja wideo** | `displaymatrix rotation=-180` (zachowana rotacja 180° GoPro) | `displaymatrix rotation=-180` |
| **Pomiary mocy (NVML)** | Średnia moc: **38.9 W**, maksymalna: **46.6 W**, zużycie energii: **0.026 Wh** | Średnia moc: **35.7 W**, maksymalna: **46.1 W**, zużycie energii: **0.0786 Wh** |
| **Integralność MP4** | Probe score: **100**, poprawny nagłówek moov, 120 pakietów wideo | Probe score: **100**, poprawny nagłówek moov, 60 pakietów wideo |
| **Weryfikacja pikseli HUD** | Wycinki prędkości, wysokości i kompasu zawierają wyrenderowane dane telemetryczne (`std > 35`, brak pustych ramek) | Wszystkie trzy wskaźniki obecne na wyjściu |
| **Zakończenie procesów** | `leftover_children: []`, kod wyjścia 0 | `leftover_children: []`, kod wyjścia 0 |

---

## 5. Identyfikatory i sumy kontrolne wydań

### Pliki binarne i paczki dystrybucyjne:

| Plik | Ścieżka | Rozmiar | Suma kontrolna SHA256 |
| :--- | :--- | :---: | :--- |
| **Aktualna paczka ZIP** | `dist\SportCamHUD-1.15-win64-portable.zip` | **540 517 517 B** (~515.48 MB) | `C129B51C42509382E2D1F885F90BE157093EBAB3244376848A6B926024A9DDF2` |
| **Główny plik EXE** | `dist\SportCamHUD\SportCamHUD.exe` | **103 566 848 B** (~98.77 MB) | `F50CD162A697BF5D3988F03AB4B7F2D96FAD56CEFA2F65A81EAC012E051CAD0D` |
| **Produkcyjna DLL NVIDIA** | `dist\SportCamHUD\runtime\nvidia\bin\telem_nvenc_native.dll` | **3 975 639 B** (~3.79 MB) | `790DE0E9A88535D16B7D6F9B89CF42CCD91170262B188D7F2D063D4B012CED0C` |
| **Paczka Rollback (poprzednia)** | `dist\SportCamHUD-1.15-win64-portable-rollback-20261107-1620.zip` | **540 452 439 B** (~515.42 MB) | `04D1EC6B76F6992E80E466481F97D132ACFA860CA45B576501B44AC90323D984` |

---

## 6. Ograniczenia przenośności

1. **Wymagania sprzętowe i sterowniki GPU:**
   - Koder **NVIDIA Native (NVENC)** wymaga fizycznej karty NVIDIA ze sterownikiem GeForce/Studio z obsługą NVENC (architektura Turing/Ampere/Ada/Blackwell dla `telem_nvenc_native.dll`, Pascal dla `telem_nvenc_p400.dll`).
   - W przypadku braku sprzętowej karty NVIDIA aplikacja automatycznie udostępnia działające kodery **Generic D3D11** oraz **CPU x265**.
   - Koder AMF wymaga karty AMD z aktualnym sterownikiem Adrenalin; koder Intel QSV wymaga procesora/GPU Intel ze sterownikiem Intel Graphics.
2. **Wymagania systemowe:**
   - System operacyjny Windows 10 x64 lub Windows 11 x64.
   - Karta graficzna z obsługą DirectX 11 (Feature Level 11_0 lub nowszy).
   - Paczka jest całkowicie autonomiczna — nie wymaga instalacji środowiska Python, kompilatora GCC/MSVC, bibliotek VC++ Redistributable ani dodatkowych pakietów.
3. **Status testu międzykomputerowego:**
   - Test na odizolowanym fizycznym komputerze bez narzędzi programistycznych: **NOT TESTED** (testy przeprowadzono w odizolowanym środowisku folderu tymczasowego poza drzewem repozytorium z przekierowaniem rejestru i katalogów `%APPDATA%`/`%LOCALAPPDATA%`).

---

## 7. Podsumowanie i status końcowy

Wszystkie cele zadania zostały zrealizowane:
1. Pomyślnie przebudowano wersję przenośną SportCamHUD Portable za pomocą Nuitka 4.3.4 bez stosowania flagi `-SkipNuitka`.
2. Zachowano wielorozdzielczą ikonę SportCAM w nagłówku PE oraz integrację z paskiem zadań Windows 11.
3. Zachowano wymaganą produkcyjną bibliotekę NVIDIA DLL (`790de0e9...`).
4. Zweryfikowano działanie wyłącznie na skompilowanym `SportCamHUD.exe` po rozpakowaniu archiwum ZIP na dysku zewnętrznym.
5. Potwierdzono poprawne wartości trzech wskaźników na materiale `GX010429.MP4` w punkcie 07:37 (prędkość 15,4 km/h, wysokość 71 m, kompas 332° niezależny od mapy).
6. Potwierdzono natychmiastowe przełączanie źródeł FIT ↔ GPMF bez restartu programu (`DATA_REBIND` 0,002s, brak pełnego przeliczania).
7. Przeprowadzono eksporty wideo dla koderów NVIDIA Native i Generic D3D11 z pełną walidacją HEVC Main10/HLG, AAC LIVE MUX, rotacji 180°, VBR/QP, FPS i NVML.
8. Poprzednia paczka została zabezpieczona jako rollback, a nowa paczka ZIP jest gotowa do transferu.

**Status końcowy: PASS**  
*(Z zastrzeżeniem testu na czystym fizycznym PC: NOT TESTED).*
