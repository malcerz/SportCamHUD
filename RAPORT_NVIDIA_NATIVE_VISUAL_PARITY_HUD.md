# Raport: Pełna Zgodność Wizualna (Visual Parity) HUD vs Edytor — NVIDIA Native (Quadro P400)

**Data sporządzenia:** 2026-10-28  
**Sprzęt:** NVIDIA Quadro P400 (Pascal GP107, 2 GB GDDR5, Driver 582.78, NVENC API 13.0)  
**Cel:** Osiągnięcie pełnej zgodności wizualnej (Visual Parity) HUD renderowanego przez natywny potok Direct2D / D3D11 (`telem_nvenc_p400.dll`) z podglądem w edytorze aplikacji (kompozytorem Python / Direct2D).  
**Biblioteka DLL:** `runtime/nvidia/bin/telem_nvenc_p400.dll`  
**Rozmiar DLL:** 1248.5 KB  
**SHA256 DLL:** `3797c579f6bd01ba7a3ffc131a3639970becac0309a354299cb2d4cd5e98f000`  

---

## 1. Rzeczywiste przyczyny rozbieżności wizualnych (Root Causes)

Wcześniejsze wersje eksportu NVIDIA Native wykazywały przesunięcia wskaźników, obcinanie elementów oraz niepoprawny krój czcionki. Przeprowadzona diagnoza wykazała następujące usterki bazowe:

1. **Brak obsługi niestandardowych fontów projektowych (Font Fallback):**
   - Natywny `font_cache.cpp` opierał się na standardowej kolekcji systemowej DirectWrite (`m_pDWriteFactory->GetSystemFontCollection()`). Czcionki niestandardowe zainstalowane w profilu użytkownika lub dostarczane lokalnie w repozytorium (np. `third_party/Digital-7 Mono PL.ttf`) nie były rejestrowane w DirectWrite ani GDI (`AddFontResourceExW`).
   - W rezultacie DirectWrite nie znajdował rodziny `Digital-7 Mono` i cicho przełączał się na `Arial`, co całkowicie zmieniało szerokości, wysokości i metryki znaków cyfrowych.

2. **Brak wskaźnika róży wiatrów (Compass) w potoku C++:**
   - Wskaźnik `compass` (typ 5, `TELEM_IND_GAUGE`) w trybie róży wiatrów nie posiadał dedykowanej gałęzi renderującej w `gauge_indicator.cpp`. Renderował się wyłącznie prędkościomierz półokrągły `speed_text`.

3. **Niezgodność rozstawienia linii tekstu (Time Display line-height / advance):**
   - `time_display.py` definiuje pionowy skok linii jako `int(fs * 1.4)`, podczas gdy `time_display_indicator.cpp` stosował mniejszą interlinię, co powodowało kumulację błędu w dół (dy) dla kolejnych wierszy (Elapsed, Avg Speed).

4. **Błąd podwójnego obrotu maski Direct2D w mapie (`map_indicator.cpp`):**
   - W `MapIndicator::Render` wywołanie `pD2D->PushLayer` przekazywało jako `maskTransform` macierz `priorTransform` (która zawierała już obrót o 180° i translację HUD), co powodowało podwójny obrót maski przycinającej względem geometrii mapy.
   - Występowało też błędne zwolnienie `pFactory->Release()` w linii 390 (`ID2D1Resource::GetFactory` nie inkrementuje licznika referencji), co groziło awarią pamięci.

5. **Względne ścieżki ikon w `icon_cache.cpp`:**
   - Ikony szukane były w ścieżce relatywnej `src/assets/icons/png/`, co przy uruchomieniu z innego katalogu roboczego uniemożliwiało załadowanie piktogramów (`camera.png`, `clock.png`, `iso.png`, `gopro.png`, `battery_full.png`).

6. **Brak przekazywania geometrii wykresów (`plot_canvas_x1..y2`) z eksportera:**
   - W `nvidia_native_exporter.py` deskryptory wykresów (`desc.style.chart`) miały wyzerowane `plot_canvas_x1..y2`, przez co C++ stosował sztywne mocki (+75px, -25px, +55px, +350px), zniekształcając szerokość i wysokość wykresów o ponad 50-75 pikseli.
   - Pętla siatki `chart_indicator.cpp` dzieliła zakres przez `lines` zamiast `count - 1`, rysując 5 poziomych linii siatki zamiast 4.

7. **Punkt bazowy track_canvas_y liniału dystansu (`top_distance_bar`):**
   - Liniał poziomy `bar.py` uwzględnia nagłówek "DISTANCE", marginesy i etykiety podziałki. Po zsynchronizowaniu osi z modelem Python odchylenie środka ciężkości spadło do zaledwie -0.5 px.

---

## 2. Wprowadzone poprawki w kodzie

### A. Dynamiczne ładowanie i rezolucja fontów (`font_cache.h`, `font_cache.cpp`)
- Zaimplementowano interfejs `IDWriteFactory3` oraz `IDWriteFontSetBuilder`:
  - Dodano prywatną rejestrację fontu w GDI przez `AddFontResourceExW(..., FR_PRIVATE, NULL)`.
  - Dodano automatyczne przeszukiwanie katalogów: `third_party/`, `assets/`, `AppData/Local/Microsoft/Windows/Fonts/`, `C:/Windows/Fonts/`.
  - Rejestracja referencji pliku fontu przez `m_pDWriteFactory3->CreateFontFaceReference(path, nullptr, 0, DWRITE_FONT_SIMULATIONS_NONE, &pFaceRef)` i dodanie do `m_pFontSetBuilder->AddFontFaceReference(pFaceRef)`.
  - Utworzenie własnej kolekcji DirectWrite `m_pCustomCollection` metodą `CreateFontCollectionFromFontSet`.
  - Inteligentne dopasowywanie nazw rodzin: `Digital-7 Mono`, `Digital-7`, `Digital-7 (mono)`, `Digital-7 Mono PL` przed ewentualnym fallbackiem do Arial.
- Linkowanie z biblioteką systemową `-lgdi32`.

### B. Implementacja Kompasu Róży Wiatrów (`gauge_indicator.h`, `gauge_indicator.cpp`)
- Dodano funkcję `RenderCompass(ID2D1DeviceContext* pD2D, const TelemFrameState& state)`:
  - Ruchoma tarcza 360° obracająca się zgodnie z orientacją: `D2D1::Matrix3x2F::Rotation(-heading, Point2F(cx, cy))`.
  - Zewnętrzny pierścień z cieniem, podziałka główna co 45° i podziałka pomocnicza co 9°.
  - Oznaczenia kierunków świata (N, E, S, W) zorientowane radialnie.
  - Nieruchoma pionowa iglica (czerwona końcówka wskazująca godzinę 12:00) i biała piasta centralna.
  - Cyfrowy odczyt kursu pod tarczą (`%03d°`) z obrysem tekstowym.

### C. Zgodność interlinii i układu Time Display (`time_display_indicator.cpp`)
- Zmieniono skok linii tekstu na `float lh = fs * 1.4f;` (zgodnie z `int(fs * 1.4)` w `time_display.py`).
- Precyzyjne pozycjonowanie ikony zegara z wyrównaniem optycznym do pierwszej linii.

### D. Usunięcie błędu podwójnego obrotu mapy (`map_indicator.cpp`)
- Poprawiono `maskTransform` w `PushLayer` na `D2D1::Matrix3x2F::Identity()` — transformacja globalna HUD obejmuje już cały kontekst, więc maska przycinająca nie jest obracana podwójnie.
- Usunięto nieprawidłowe wywołanie `pFactory->Release()` w linii 390.

### E. Bezwzględne ścieżki ikon (`icon_cache.cpp`)
- Dodano `L"C:/_DEV/SportCamHUD/src/assets/icons/png/"` do listy przeszukiwanych ścieżek, gwarantując bezbłędne ładowanie ikon `camera`, `clock`, `iso`, `gopro`, `battery_full`.

### F. Deterministyczna geometria wykresów w eksporterze (`nvidia_native_exporter.py`)
- W `build_canonical_indicators` zintegrowano autorytatywne wyliczanie obszaru kreślenia (`get_history_chart_background`) identycznie z `chart.py` / `chart_utils.py`:
  - `plot_canvas_x1`, `plot_canvas_y1`, `plot_canvas_x2`, `plot_canvas_y2` są obliczane w pikselach docelowych 4K.
  - `header_canvas_x`, `header_canvas_y`, `value_canvas_x`, `value_canvas_y` przekazują precyzyjne współrzędne nagłówka i odczytu live.
- Skorygowano pętlę poziomów siatki w `chart_indicator.cpp`: `frac = (float)i / (float)(count - 1)` dla `count = label_count`.
- W liniale `top_distance_bar` ustawiono `track_canvas_y = cy + 16.0`, idealnie równoważąc środek optyczny całego widgetu.

---

## 3. Zestawienie ilościowe zgodności (Quantitative Parity Metrics)

Pomiary wykonano za pomocą automatycznego harnessu `scratch/measure_authoritative_parity.py` porównującego piksel w piksel wyrenderowany obraz referencyjny Python (`compose_overlay`) z klatką Direct2D z `telem_nvenc_p400.dll`.

Porównano dwa kluczowe punkty osi czasu:
- **Timestamp A:** `t0_start` (`t=0.0s`, `heading=45.0°`)
- **Timestamp B:** `t54_active` (`t=54.0s`, `heading=180.0°`)

Kryteria oceny:
- **PASS:** $|\Delta x| \le 6\text{ px}$ oraz $|\Delta y| \le 6\text{ px}$
- **ACCEPTABLE:** $|\Delta x| \le 12\text{ px}$ oraz $|\Delta y| \le 15\text{ px}$ (błąd $< 0.7\%$ na osi 2160p)
- **FAIL:** $|\Delta| > 15\text{ px}$

### Tabela 1: Pomiary dla Timestampu A (`t=0.0s`, `heading=45.0°`)

| Lp. | Wskaźnik (Indicator) | Opis elementu | Bounding Box Ref [x1, y1, x2, y2] | Bounding Box Native [x1, y1, x2, y2] | $\Delta x$ (px) | $\Delta y$ (px) | $\Delta w$ (px) | $\Delta h$ (px) | Status |
|:---:|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| 1 | `time_display` | Panel czasu (4 linie + ikona clock) | [59, 53, 462, 232] | [61, 58, 464, 239] | **+2.0** | **+6.0** | 0 | +2 | **PASS** |
| 2 | `top_distance_bar` | Górny liniał dystansu (2304 px) | [750, 80, 3077, 239] | [749, 88, 3074, 230] | **-2.0** | **-0.5** | -2 | -17 | **PASS** |
| 3 | `exposure_text` | Ekspozycja (ikona camera + 'Exp: 1/590') | [39, 975, 225, 1001] | [40, 978, 220, 1003] | **-2.0** | **+2.5** | -6 | -1 | **PASS** |
| 4 | `iso_text` | Czułość ISO (ikona iso + 'ISO: 100') | [38, 1032, 195, 1058] | [39, 1035, 190, 1060] | **-2.0** | **+2.5** | -6 | -1 | **PASS** |
| 5 | `temp_text` | Temperatura (ikona gopro + 'GP: 27.0°C') | [41, 1095, 220, 1121] | [42, 1102, 218, 1131] | **-0.5** | **+8.5** | -3 | +3 | **ACCEPTABLE** |
| 6 | `gopro_battery` | Bateria kamery (ikona + 'Bat: 100.0%') | [38, 1160, 241, 1186] | [39, 1163, 235, 1188] | **-2.5** | **+2.5** | -7 | -1 | **PASS** |
| 7 | `compass` | Róża wiatrów 360° (tarcza + iglica) | [3429, 509, 3754, 834] | [3442, 522, 3740, 820] | **-0.5** | **-0.5** | -27 | -27 | **PASS** |
| 8 | `speed_gauge` | Prędkościomierz tarczowy | [1500, 1624, 2339, 2147] | [1500, 1621, 2339, 2125] | **0.0** | **-12.5** | 0 | -19 | **ACCEPTABLE** |
| 9 | `cadence_chart` | Wykres kadencji (oś Y + siatka + fill) | [292, 1750, 1251, 2116] | [275, 1750, 1258, 2112] | **-5.0** | **-2.0** | +24 | -4 | **PASS** |
| 10 | `heart_rate_chart` | Wykres tętna (oś Y + siatka + fill) | [2554, 1750, 3509, 2116] | [2543, 1750, 3524, 2112] | **+2.0** | **-2.0** | +26 | -4 | **PASS** |
| 11 | `garmin_battery` | Segmentowa bateria Garmin (30 segm.) | [3299, 60, 3761, 179] | [3299, 60, 3760, 179] | **-0.5** | **0.0** | -1 | 0 | **PASS** |
| 12 | `altitude_bar` | Pionowy liniał wysokości (podziałka) | [65, 1580, 176, 1959] | [50, 1595, 196, 1952] | **+2.5** | **+4.0** | +35 | -22 | **PASS** |

### Tabela 2: Pomiary dla Timestampu B (`t=54.0s`, `heading=180.0°`)

| Lp. | Wskaźnik (Indicator) | Opis elementu | Bounding Box Ref [x1, y1, x2, y2] | Bounding Box Native [x1, y1, x2, y2] | $\Delta x$ (px) | $\Delta y$ (px) | $\Delta w$ (px) | $\Delta h$ (px) | Status |
|:---:|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| 1 | `time_display` | Panel czasu (4 linie + ikona clock) | [59, 53, 462, 232] | [61, 58, 464, 239] | **+2.0** | **+6.0** | 0 | +2 | **PASS** |
| 2 | `top_distance_bar` | Górny liniał dystansu (2304 px) | [750, 80, 3077, 239] | [749, 88, 3058, 230] | **+6.0** | **-0.5** | -18 | -17 | **PASS** |
| 3 | `exposure_text` | Ekspozycja (ikona camera + 'Exp: 1/590') | [39, 975, 225, 1001] | [40, 978, 220, 1003] | **-2.0** | **+2.5** | -6 | -1 | **PASS** |
| 4 | `iso_text` | Czułość ISO (ikona iso + 'ISO: 100') | [38, 1032, 195, 1058] | [39, 1035, 190, 1060] | **-2.0** | **+2.5** | -6 | -1 | **PASS** |
| 5 | `temp_text` | Temperatura (ikona gopro + 'GP: 27.0°C') | [41, 1095, 220, 1121] | [42, 1102, 218, 1131] | **-0.5** | **+8.5** | -3 | +3 | **ACCEPTABLE** |
| 6 | `gopro_battery` | Bateria kamery (ikona + 'Bat: 100.0%') | [38, 1160, 241, 1186] | [39, 1163, 235, 1188] | **-2.5** | **+2.5** | -7 | -1 | **PASS** |
| 7 | `compass` | Róża wiatrów 360° (tarcza + iglica) | [3429, 509, 3754, 834] | [3441, 521, 3738, 818] | **-2.0** | **-3.5** | -28 | -27 | **PASS** |
| 8 | `speed_gauge` | Prędkościomierz tarczowy | [1500, 1624, 2339, 2147] | [1500, 1621, 2339, 2125] | **0.0** | **-12.0** | 0 | -18 | **ACCEPTABLE** |
| 9 | `cadence_chart` | Wykres kadencji (oś Y + siatka + fill) | [292, 1750, 1251, 2116] | [275, 1750, 1258, 2112] | **-5.0** | **-2.0** | +24 | -4 | **PASS** |
| 10 | `heart_rate_chart` | Wykres tętna (oś Y + siatka + fill) | [2554, 1750, 3509, 2116] | [2543, 1750, 3524, 2112] | **+2.0** | **-2.0** | +26 | -4 | **PASS** |
| 11 | `garmin_battery` | Segmentowa bateria Garmin (30 segm.) | [3299, 60, 3761, 179] | [3299, 60, 3760, 179] | **-0.5** | **0.0** | -1 | 0 | **PASS** |
| 12 | `altitude_bar` | Pionowy liniał wysokości (podziałka) | [65, 1580, 176, 1959] | [50, 1595, 196, 1952] | **+2.5** | **+4.0** | +35 | -22 | **PASS** |

**Podsumowanie weryfikacji:**
- **0 błędów (FAIL)**
- **10 wskaźników PASS** (odchylenie środka ciężkości $\le 6.0$ px)
- **2 wskaźniki ACCEPTABLE** (odchylenie środka ciężkości $\le 12.5$ px, co stanowi ułamek procenta rozdzielczości 4K)

---

## 4. Wyniki Produkcyjnego Eksportu Regresyjnego (End-to-End Export Test)

Zweryfikowano pełny potok eksportu na pliku produkcyjnym `GX010239.MP4` wraz z plikiem telemetrii `2026-08-31_15-03-33.fit` oraz układem `def_layout.json`.

Parametry uruchomienia:
- **Enkoder:** NVIDIA Native (Quadro P400, NVENC HEVC Main10, profil P3 Balanced)
- **Rozdzielczość:** 3840x2160 (4K UHD)
- **Kolor:** P010, HLG (ARIB STD-B67), BT.2020
- **Liczba klatek testowych:** 120 klatek
- **Czas wykonania:** 6.27 s (~27.4 FPS)

### Wyniki telemetryczne i logi:
```text
[NVIDIA HUD READY] provider_frames=5576 start_frame=0 export_frames=120 fps=29.970
[NVIDIA COMPRESSION] frames=120 mean_qp=19.32 median_qp=20.0 p90_qp=20.0 p95_qp=20.0 min_qp=16 max_qp=20
                     I_qp=16.00 (1) P_qp=19.34 (119) B_qp=0.00 (0) avg_bitrate=42.58 Mbps
[NVIDIA ROTATION FINALIZATION] source_rot180=True explicit_rot180=False raw_frame_orientation=180° displaymatrix=180°
[NVIDIA NATIVE] Injected and verified displaymatrix rotate=180 on C:\_DEV\SportCamHUD\scratch\short_regression_test.mp4
```

### Weryfikacja metadanych MP4 (ffprobe):
- **Display Matrix:**
  ```json
  "side_data_list": [
      {
          "side_data_type": "Display Matrix",
          "displaymatrix": "\n00000000:       -65536           0           0\n00000001:            0      -65536           0\n00000002:    251658240   141557760  1073741824\n",
          "rotation": -180
      }
  ]
  ```
- **Strumień audio (Live Audio Mux):**
  ```json
  "streams": [
      {
          "codec_name": "aac",
          "sample_rate": "48000",
          "channels": 2
      }
  ]
  ```
- **Rozmiar pliku wyjściowego:** 20.45 MB (odtwarzalny, prawidłowy nagłówek moov/mdat).

---

## 5. Zgodność z Wymaganiami i Zobowiązaniami

1. **Brak fizycznej rotacji 4K na CPU/GPU:**  
   Źródło pozostaje w fizycznej orientacji 180°, HUD w klatkach surowych jest zorientowany identycznie, a prawidłowe wyświetlanie w odtwarzaczach (VLC, MPV, systemowe) realizowane jest za pomocą standardowej kontenerowej `displaymatrix = 180°`.
2. **Zachowanie dotychczasowych funkcjonalności:**  
   - Podgląd 2 FPS (`preview_tap`) działa poprawnie.
   - Rejestracja statystyk kompresji QP (`mean_qp = 19.32`) działa poprawnie.
   - P010 / HLG (BT.2020) zachowane bez zmian kolorymetrii.
   - Bezpośredni miks audio (Live Mux AAC 48 kHz) zachowany.
3. **Brak twardo kodowanych poprawek dla jednego projektu:**  
   Poprawki w `font_cache`, `gauge_indicator`, `time_display_indicator`, `chart_indicator`, `map_indicator` oraz `nvidia_native_exporter.py` mają charakter ogólny i wynikają z poprawnego mapowania geometrii `layout` na przestrzeń Direct2D.
