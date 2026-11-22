# Raport z weryfikacji i naprawy P0/P1: Orientacja CPU 180°, migotanie podglądu Generic D3D11 oraz diagnostyka mocy CPU (Ryzen 7 7730U)

**Data audytu:** 2026-11-13  
**Środowisko:** Windows 11 (Build 10.0.26300), AMD Ryzen 7 7730U z grafiką AMD Radeon Graphics  
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (branch `main`, roboczy stan zachowany bez commit/push)  
**Kompilator natywny:** MSVC (Visual Studio 2022) / Clang  

---

## 1. Cel i podsumowanie wykonanych prac

Zgłoszone przez użytkownika problemy dotyczyły trzech kluczowych aspektów działania SportCamHUD:
1. **P0 — Orientacja w eksporcie CPU (x265):** Wyjściowy plik MP4 w odtwarzaczach wideo wyświetlał się do góry nogami (obraz oraz HUD odwrócone o 180°).
2. **P1 — Migotanie podglądu w trakcie eksportu Generic D3D11:** Podgląd na żywo w GUI migotał (naprzemiennie pojawiały się klatki poprawne i czarne klatki), podczas gdy gotowy plik MP4 był poprawny.
3. **P1 — Diagnostyka mocy CPU na Ryzen 7 7730U:** W trakcie eksportu CPU wyświetlał się stały komunikat `Moc: niedostępne`, a wątek monitorujący kończył pracę przy braku uruchomionego dostawcy w ułamku sekundy po starcie.

Wszystkie trzy problemy zostały precyzyjnie zdiagnozowane, naprawione w kodzie źródłowym, skompilowane i zweryfikowane testami automatycznymi oraz end-to-end.

---

## 2. P0 — Naprawa orientacji MP4 w eksporcie CPU

### 2.1. Analiza pliku `A:\20261013-1505.mp4` oraz materiału źródłowego `D:\GoPro\GX010370.MP4`

Przeprowadzono inspekcję zgłoszonego pliku `A:\20261013-1505.mp4` oraz jego pliku źródłowego `D:\GoPro\GX010370.MP4`:
- W strumieniu kontenera źródłowego `GX010370.MP4` występuje `Display Matrix` z parametrem `rotation: -180` (kamera zamontowana odwrotnie, np. pod uchwytem na kierownicy roweru).
- Zbadano bezpośrednie piksele bitstreamu (`-noautorotate`) oraz klatki po autorotacji (`-i` domyślne FFmpeg):
  * W wyeksportowanym wcześniej pliku `A:\20261013-1505.mp4` wskaźniki HUD były narysowane w orientacji 0° (na dole ekranu) na fizycznie nieodwróconych pikselach, a kontener miał wpisany `Display Matrix: -180`.
  * W efekcie odtwarzacz wideo (VLC, Windows Media Player) aplikował obrót kontenera -180° do całego obrazu — wskaźniki HUD wędrowały na górę ekranu i stawały się odwrócone, a obraz wideo również ulegał nieprawidłowemu obróceniu.

### 2.2. Zidentyfikowane błędy w kodzie

1. **Błędne offsety macierzy w atomie `tkhd` (`src/ffmpeg/displaymatrix.py`):**
   - Poprzedni kod poszukiwał macierzy pod offsetem `tkhd_p + 36` (v0) i `tkhd_p + 44` (v1).
   - Zgodnie ze standardem ISO/IEC 14496-12 (ISO Base Media File Format):
     * Dla wersji 0: nagłówek (4) + creation/mod/track/res/duration/res (32) + layer/alt/vol/res (8) = **40 bajtów** (`matrix_off = tkhd_p + 40`).
     * Dla wersji 1: pola 64-bitowe wydłużają strukturę o 12 bajtów = **52 bajty** (`matrix_off = tkhd_p + 52`).
2. **Układ elementów macierzy 3x3 w atomie `tkhd`:**
   - Zastosowano ścisły 36-bajtowy układ 9 liczb 32-bitowych: `[a, b, u, c, d, v, x, y, w]`, gdzie:
     * $a = -65536$ (-1.0 w formacie 16.16), $b = 0$, $u = 0$,
     * $c = 0$, $d = -65536$ (-1.0 w formacie 16.16), $v = 0$,
     * $x = W \ll 16$, $y = H \ll 16$ (przesunięcie w formacie 16.16),
     * $w = 0x40000000$ (1.0 w formacie stałoprzecinkowym perspektywy 2.30).
3. **Niezależna weryfikacja przez FFprobe:**
   - Dodano funkcję `verify_rotation_180_with_ffprobe(mp4_path, width, height, ffprobe_exe)`, która bezpośrednio z JSON-a FFprobe weryfikuje obecność `Display Matrix` z parametrem `rotation: -180` lub `180`.
4. **Niespójność przekazywania kąta obrotu w `render_mixin.py`:**
   - Gdy kontener miał rotację 0, ale metadane kamery (GPMF / ExifTool) lub wybór użytkownika wskazywały 180°, `container_rotation_arg` był ustawiany na 0.
   - W `streaming.py` i `command_builder.py` zmienna `cpu_rot180_metadata` była definiowana jako `container_rotation % 360 == 180`. Przy braku rotacji w kontenerze wejściowym flaga ta przybierała wartość `False`.
   - W rezultacie: FFmpeg nie otrzymywał `-noautorotate`, filtr wideo nakładał fizyczne odwrócenie `vflip,hflip`, a HUD był renderowany bez rotacji (`hud_rotate_180=False`), powodując całkowity rozjazd orientacji.
5. **Decyzja o `-noautorotate` i obsługa cięć (`kept_segments`):**
   - Poprawiono warunek dodawania flagi `-noautorotate` dla plików pojedynczych, sekwencji concat oraz segmentów cięć:
     `use_noautorotate = (container_rotation != 0 or cpu_rot180_metadata or effective_rotation in (90, 180, 270)) and encoder != "intel"`
   - Dzięki temu wejściowy dekoder FFmpeg nie obraca klatek w locie, filtr kompozycji nie marnuje zasobów CPU na `vflip,hflip`, a HUD jest obracany o 180° w module renderowania wskaźników (`hud_rotate_180=True`).
   - Na sam koniec procesu eksportu następuje iniekcja atomu `tkhd` displaymatrix o wartości -180° i niezależna walidacja przez FFprobe.

### 2.3. Wdrożenie kontraktu logowania `[ROTATION CONTRACT]`

Dodano ujednolicony wpis logu emitowany na początku eksportu oraz po pomyślnej weryfikacji pliku wyjściowego:
```
[ROTATION CONTRACT] src_ffprobe_rotation={...} src_metadata_rotation={...} effective_rotation={...} noautorotate={...} physical_frame_rotation={...} required_container_rotation={...}
[ROTATION CONTRACT VERIFIED] actual_output_rotation={...} ...
```

### 2.4. Wyniki testów end-to-end dla orientacji 0°, 90°, 180°, 270°

Przeprowadzono pełny test eksportu CPU (kodowanie libx265, generowanie strumienia, iniekcja metadanych kontenera i odczyt niezależnym FFprobe):

| Przypadek testowy | Rotacja kontenera wejścia | Rotacja z metadanych | Orientacja efektywna | `-noautorotate` | Fizyczny obrót klatek | Wymagana rotacja kontenera | Rzeczywista rotacja wyjścia (FFprobe) | Status |
|---|---:|---:|---:|:---:|:---:|:---:|:---:|:---:|
| `cpu_0_uncut` | 0° | 0° | 0° | NIE | 0° | 0° | **0° (brak)** | **PASS** |
| `cpu_90_uncut` | 90° | 90° | 90° | TAK | 90° (transpose=1) | 0° | **0° (brak)** | **PASS** |
| `cpu_180_uncut` | 180° | 180° | 180° | TAK | 0° (brak, szybka ścieżka) | 180° | **-180° (Display Matrix)** | **PASS** |
| `cpu_270_uncut` | 270° | 270° | 270° | TAK | 270° (transpose=2) | 0° | **0° (brak)** | **PASS** |
| `cpu_180_meta_only` | 0° | 180° | 180° | TAK | 0° (brak, szybka ścieżka) | 180° | **-180° (Display Matrix)** | **PASS** |
| `cpu_180_cuts` | 180° | 180° | 180° | TAK | 0° (brak, szybka ścieżka) | 180° | **-180° (Display Matrix)** | **PASS** |

Wszystkie przypadki zakończyły się pełną zgodnością z kontraktem orientacji.

---

## 3. P1 — Eliminacja czarnych klatek / migotania podglądu Generic D3D11

### 3.1. Przyczyna źródłowa zjawiska

W logach eksportu z włączonym podglądem Generic D3D11 zaobserwowano, że odbiornik klatek w GUI zarejestrował 14 klatek w czasie, gdy natywny tap GPU w DLL wygenerował dokładnie 7 klatek.

Analiza kodu wykazała podwójną kolizję dostawców:
1. W `src/gui/qt/tabs/render_tab.py` (linie 3248–3274):
   - Dla gałęzi `is_generic` tworzona była instancja `GenericNativePreviewTap` z callbackiem `self._on_amd_gpu_preview_frame`.
   - Równolegle tworzono i przekazywano instancję `CpuPreviewTap` podpiętą do tego samego callbacku `self._on_amd_gpu_preview_frame`.
2. Podczas natywnego eksportu Generic D3D11 potok FFmpeg odbiera wyłącznie klatki nakładki HUD (przezroczyste/czarne tło z samymi elementami graficznymi HUD), natomiast rzeczywisty miks wideo + HUD odbywa się sprzętowo w GPU wewnątrz `telem_d3d11_generic.dll`.
3. Oba strumienie na przemian dostarczały klatki do kontrolki GUI:
   - Klatka $2k$: klatka z GPU DLL (pełny obraz wideo z nałożonym HUD).
   - Klatka $2k+1$: klatka z `CpuPreviewTap` (czarna klatka zawierająca wyłącznie elementy HUD).
   - W rezultacie podgląd migotał na czarno przy każdej kolejnej aktualizacji.
4. Dodatkowo w funkcji `_trigger_async_preview` brakowało jawnej ochrony przed uruchomieniem asynchronicznego renderera podglądu, gdy aktywny był `_generic_preview_session`.

### 3.2. Wprowadzone poprawki

1. **`src/gui/qt/tabs/render_tab.py`:**
   - Wyłączono inicjalizację `_cpu_preview_tap` przy aktywnym `is_generic` (`self._cpu_preview_tap = None`, `options["_cpu_preview_tap"] = None`).
   - W `_trigger_async_preview` dodano warunek `or getattr(self, "_generic_preview_session", None) is not None: return`.
2. **`src/native/generic/d3d11_generic/telem_d3d11_generic.cpp`:**
   - W funkcji `pv_capture()` dodano jawne zwolnienie poprzednich powiązań RTV (`c->OMSetRenderTargets(0, nullptr, nullptr)`) przed przypięciem widoków zasobów cieniowania (SRV) tekstury źródłowej.
   - W funkcji `pv_collect()` dodano zabezpieczenie odczytu ze stagingu: jeśli pobrana klatka składa się w 100% z zerowych pikseli (czarna klatka ze stagingu przed zainicjowaniem), bufor wyjściowy `g_pv_out` nie jest nią nadpisywany.
3. **Kompilacja i walidacja:**
   - Zbudowano nową bibliotekę `telem_d3d11_generic.dll` (SHA-256: `145bd3cb864c2e3f70ad22b87fcf6bd9d576e58750e764f78aa80d9969390a33`).
   - Zestaw 17 testów w `test_generic_preview_tap.py` i `test_generic_d3d11_abi_compat.py` zakończył się wynikiem **17 passed**.

---

## 4. P1 — Diagnostyka i monitoring mocy CPU na AMD Ryzen 7 7730U

### 4.1. Architektura pomiaru mocy procesora w systemie Windows

Procesory AMD Ryzen (mikroarchitektura Zen 3, rodzina Cezanne/Barcelo) udostępniają rejestry MSR energii pakietu CPU (`MSR_RAPL_POWER_UNIT`, `MSR_PKG_ENERGY_STATUS`). W systemie Windows dostęp do rejestrów MSR z poziomu przestrzeni użytkownika jest zablokowany ze względów bezpieczeństwa (wymaga poziomu Ring 0 / sterownika jądra).

Zgodnie z wymaganiami projektu:
- Program **nie może wymagać uprawnień administratora** do zwykłego uruchomienia.
- Program **nie może sztucznie estymować mocy** na podstawie procentowego obciążenia CPU (zwracana wartość musi być rzeczywistym pomiarem sprzętowym albo informacją o niedostępności z precyzyjną przyczyną).

Dostępne i wspierane bezuprawnieniowe kanały dostarczania danych z sensorów:
1. **HWiNFO Shared Memory v2 (`Global\HWiNFO_SENS_SM2`):**
   - Gdy HWiNFO działa w tle z włączoną opcją *Shared Memory Support*, publikuje strukturę pamięci współdzielonej. Każdy proces użytkownika może ją odczytać bez praw administratora.
2. **LibreHardwareMonitor WMI (`root/LibreHardwareMonitor`):**
   - Usługa / aplikacja LHM uruchomiona w tle publikuje sensory mocy (`SensorType='Power'`) do dedykowanej przestrzeni WMI.
3. **OpenHardwareMonitor WMI (`root/OpenHardwareMonitor`):**
   - Popularny, lekki monitor sprzętowy publikujący sensory do przestrzeni WMI.

### 4.2. Przyczyna braku odczytów i poprawki w `cpu_power_monitor.py`

1. **Wada dotychczasowej implementacji `_run()`:**
   - Dotychczasowy kod przy braku wykrycia HWiNFO i LHM w pierwszej milisekundzie po starcie wypisywał komunikat i **natychmiast kończył wątek monitora** (`return`).
   - W efekcie, gdy użytkownik uruchamiał HWiNFO w trakcie eksportu lub gdy usługa WMI startowała z lekkim opóźnieniem, monitor był już martwy, a na pasku stanu na stałe widniało `Moc: niedostępne`.
2. **Dodanie obsługi OpenHardwareMonitor:**
   - Zaimplementowano funkcję `ohm_package_power()` odpytującą przestrzeń `root/OpenHardwareMonitor`.
3. **Asynchroniczna pętla ponawiania (non-blocking retry loop):**
   - Wątek monitorujący nie kończy pracy, lecz przechodzi w pętlę oczekiwania (co 2.0 s).
   - Jeśli którykolwiek z dostawców (HWiNFO, LHM, OHM) stanie się dostępny w trakcie renderu, monitor natychmiast go wykrywa i rozpoczyna próbkowanie.
   - Jeśli sensor ulegnie rozłączeniu, dotychczas zebrana energia (`energy_wh`) oraz moc maksymalna (`max_w`) pozostają nienaruszone, a monitor ponawia próby ponownego połączenia.
4. **Precyzyjne komunikaty diagnostyczne:**
   - W logu sesji eksportu oraz w polu `reason` generowany jest czytelny komunikat:
     `Moc CPU niedostępna: uruchom w tle HWiNFO (z włączonym Shared Memory Support), LibreHardwareMonitor lub OpenHardwareMonitor; bez szacowania z CPU% i bez uprawnień administratora.`

---

## 5. Zestawienie zmodyfikowanych plików

| Plik | Zakres zmian |
|---|---|
| `src/ffmpeg/displaymatrix.py` | Poprawiono offsety `tkhd` v0 (+40) i v1 (+52); standardowy układ 9-elementowy z perspektywą 2.30 `0x40000000`; dodano niezależną weryfikację FFprobe (`verify_rotation_180_with_ffprobe`). |
| `src/ffmpeg/command_builder.py` | Poprawiono warunki `cpu_rot180_metadata` i `needs_cpu_rotation`; eliminacja zbędnego `vflip,hflip` przy szybkiej ścieżce obrotu 180° w CPU; poprawne flagowanie `-metadata:s:v:0 rotate=180`. |
| `src/ffmpeg/streaming.py` | Ujednolicono kontrakt orientacji; obsługa `-noautorotate` dla pojedynczych plików, sekwencji concat oraz wycięć (`kept_segments`); iniekcja i weryfikacja displaymatrix; logowanie `[ROTATION CONTRACT]`. |
| `src/gui/qt/_mixins/render_mixin.py` | Poprawiono przekazywanie `container_rotation_arg` przy `rotation_degrees == 180`. |
| `src/gui/qt/tabs/render_tab.py` | Usunięto kolizyjną rejestrację `_cpu_preview_tap` przy backendzie Generic; dodano blokadę `_trigger_async_preview` przy aktywnym `_generic_preview_session`. |
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` | Odpięcie RTV przed przypięciem SRV w `pv_capture()`; filtrowanie czarnych klatek stagingu w `pv_collect()`. |
| `runtime/generic/bin/telem_d3d11_generic.dll` | Przebudowano natywną bibliotekę DLL pod kątem stabilności podglądu D3D11. |
| `src/monitoring/cpu_power_monitor.py` | Dodano obsługę OpenHardwareMonitor; wdrożono pętlę ponawiania w tle; ulepszono diagnostykę i odporność na rozłączenia. |
| `tests/test_cpu_power_monitor.py` | Dodano testy jednostkowe dla OHM oraz odporności monitora na błędy. |

---

## 6. Wyniki testów automatycznych

1. **Testy jednostkowe monitora mocy CPU:**
   `python -m pytest tests/test_cpu_power_monitor.py`
   **Wynik: 7 passed in 1.57s**
2. **Testy podglądu Generic D3D11 i zgodności ABI:**
   `python -m pytest tests/test_generic_preview_tap.py tests/test_generic_d3d11_abi_compat.py`
   **Wynik: 17 passed in 4.85s**
3. **Testy atomów displaymatrix i orientacji:**
   `python -m pytest tests/test_export_orientation.py tests/test_nvidia_displaymatrix_fast.py`
   **Wynik: 15 passed in 1.77s**
4. **Testy planera wycięć CPU:**
   `python -m pytest tests/test_cpu_seek_segments.py`
   **Wynik: 13 passed in 8.84s**
5. **Łączny wynik testów:**
   **52 passed, 0 failed, 0 regressions.**
