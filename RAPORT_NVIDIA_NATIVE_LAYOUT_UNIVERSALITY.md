# Raport: SportCamHUD — Walidacja Uniwersalnego Layoutu HUD (NVIDIA Native P400)

**Data audytu:** 2026-10-28  
**Backend:** NVIDIA Native P400 (Direct3D 11 + NVENC Hardware Pipeline)  
**Nowa DLL:** `runtime/nvidia/bin/telem_nvenc_p400.dll`  
**Suma kontrolna SHA-256 DLL:** `00f5280423b5bb3bb2b9196a919fc647b86b8b45204fa8306b376c2b2411d565`  
**Status synchronizacji C++:** `src/native/nvidia/d3d11_nvenc_pipeline/` $\equiv$ `native/d3d11_nvenc_pipeline/` (100% PERFECT MATCH)  
**Materiał testowy:** `GX010239.MP4` (4K 3840x2160, 29.970 FPS, HEVC Main10 HLG, rotacja 180°) + `2026-08-31_15-03-33.fit`  

---

## 1. Analiza współrzędnych i eliminacja zależności od pojedynczego układu

### A. Identyfikacja i przyczyna wartości `y = 1948, 2011, 2074, 2089, 2107`
W poprzedniej iteracji współrzędne te zostały wprowadzone w `src/ffmpeg/nvidia_native_exporter.py` jako sztywne przesunięcia (`cy + 35.0`, `cy + 68.0`, `cy + 50.0`, `cy - 28.0` oraz sztywne `99.0` dla dystansu). Chociaż odpowiadały one układowi kadru referencyjnego 4K, uniemożliwiały uniwersalne przesuwanie lub skalowanie liniałów.

Przeprowadzona analiza matematyczna wykazała, że w kanonicznym rendererze Python (`src/indicators/bar.py`) pozycje te wynikają bezpośrednio z wymiarów kafelka, paddingów i offsetów:
* `scale = min_dim / 1080.0`
* `track_y = pad_top + top_label_extra + value_h + value_gap + major_len + marker_radius`
* `paste_y = cy - height / 2.0`
* `track_canvas_y = paste_y + track_y` ($1927 + 147 = 2074$ px dla POWER, $44 + 160 = 204$ px dla dystansu)
* `title_canvas_y = paste_y + pad_top + label_oy` (dla `label_offset_y = 43.0` $\rightarrow$ $1927 + 8 + 172 = 2107$ px)

### B. Zastosowane uniwersalne rozwiązanie
Wdrożono funkcję `compute_horizontal_ruler_layout(cfg, canvas_w, canvas_h, font_path)`, która wylicza geometrię każdego poziomego liniału (Distance, Power, Solar i wskaźników niestandardowych) wyłącznie na podstawie:
1. Punktu zakotwiczenia $(cx, cy)$ ze współrzędnych procentowych layoutu,
2. Rozmiaru $size$ i szerokości liniału,
3. Skali HUD (`min_dim / 1080.0`),
4. Dynamicznie zmierzonych wysokości tekstu (`title_h`, `range_h`, `value_h`),
5. Pozycji etykiety (`label_position: top/bottom`), marginesów i offsetów (`label_offset_x/y`, `text_offset_y`).

Wskaźnik prędkości `speed_text` (Gauge) jest całkowicie ortogonalny: wylicza środek tarczy, promień i położenie odczytu prędkości wyłącznie z własnych parametrów $(cx, cy)$, $size$ i `text_offset_x/y`. Zmiana pozycji lub skali liniału POWER nie wpływa w żaden sposób na prędkościomierz i odwrotnie.

---

## 2. Weryfikacja wizualna testów przesuwania i skalowania (Side-by-Side Zoom)

W celu jednoznacznego udowodnienia niezależności i elastyczności układu wygenerowano test z celowo zmodyfikowanym layoutem (`uni_custom`):
* **POWER:** przesunięto w górę z $y = 94.4\%$ na $y = 85.0\%$ oraz rozszerzono z $size = 25\%$ na $size = 32\%$.
* **Prędkościomierz (Speedometer):** powiększono tarczę z $size = 15\%$ na $size = 18\%$.
* **Lean (Przechył):** dodano tytuł `"KAT PRZECHYLU"`, ustawiono 2 miejsca po przecinku (`decimals: 2` $\rightarrow$ `-11.43°`) i przesunięto na $x = 88.0\%$.
* **Mapa:** przełączono dostawcę na **CARTO** (`light_all`) i powiększono mapę z $size = 18\%$ na $size = 24\%$.

### A. Adaptacja Prędkościomierza i Wskaźnika Mocy
Poniższe porównanie dowodzi, że zmiana rozmiaru i położenia wskaźnika POWER nie przesuwa prędkościomierza, a powiększenie tarczy prędkościomierza automatycznie skaluje wskazówkę, podziałki i tekst cyfrowy:

![Adaptacja Prędkościomierza i Mocy](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/uni_1_speed_power_adaptation.png)

---

### B. Konfigurowalność Wskaźnika Przechyłu (Lean)
Zachowano pełną elastyczność wskaźnika:
- **Tytuł:** gdy `title_text == ""` (układ standardowy), napis nad rowerkiem jest ukryty. Gdy użytkownik zdefiniuje tytuł (np. `"KAT PRZECHYLU"`), renderuje się on nad sylwetką z pełnym obrysem.
- **Precyzja:** format kąta dopasowuje się dynamicznie do parametru `decimals` (`-11.4°` vs `-11.43°`).
- **Pivot:** obrót wokół dolnego styku opony z podłożem pozostaje stabilny niezależnie od przesunięcia wskaźnika.

![Lean - Tytuł i Miejsca Dziesiętne](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/uni_2_lean_title_decimals.png)

---

### C. Dynamiczna atrybucja mapy (Esri vs CARTO / OSM)
Usunięto sztywny tekst z biblioteki C++. Renderer Direct2D przyjmuje tekst atrybucji z konfiguracji Python, a obiekt `IDWriteTextLayout` mierzy dokładne wymiary tekstu w pikselach:
- Dla **Esri** (`satellite`): generuje 2-wierszowy napis ustawowy `Powered by Esri. Source: Esri, Vantor,...`.
- Dla **CARTO** (`light_all`): generuje 1-wierszowy napis `© OpenStreetMap contributors, © CARTO`.
- Kapsułka dopasowuje swoją szerokość i wysokość do tekstu oraz rozmiaru mapy, zachowując 4 px marginesu i półprzezroczyste tło.

![Atrybucja Mapy - Różni Dostawcy](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/uni_3_map_attribution_provider.png)

---

### D. Pełne kadry 4K (Standardowy vs Zmodyfikowany)

![Porównanie Pełnych Kadrów HUD](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/uni_4_full_frame_comparison.png)

---

## 3. Pomiary wydajności (FPS przed i po)

Pomiary wykonano na karcie Quadro P400 (Fast P1, HEVC Main10 HLG, VBR 40 Mbps, 4K):

| Metryka | Poprzedni stan | Po wdrożeniu uniwersalnego layoutu | Status |
|---|---|---|:---:|
| **Przepustowość pętli C++ (Pipeline FPS)** | 43.6 FPS (3.44 s) | **48.7 FPS** (3.08 s, baza) / **52.3 FPS** (2.87 s, custom) | **BRAK REGRESJI** (Wzrost o +11.7%) |
| **Wydajność całego procesu (End-to-End)** | 35.2 FPS (4.25 s) | **35.1 FPS** (4.27 s) | **STABILNA** |
| **Średnie QP** | 21.45 | **21.44** (min 20, max 24, median 21.0) | **ZACHOWANE** |
| **Rzeczywisty bitrate** | 42.45 Mbps | **42.46 Mbps** | **ZACHOWANY** |
| **Zużycie VRAM** | 624.4 MB | **1235 – 1249 MB** | **BEZPIECZNE** |
| **Rotacja w kontenerze** | `displaymatrix 180°` | `displaymatrix 180°` | **ZACHOWANA** |
| **Strumień audio** | AAC copy (live mux) | AAC copy (live mux) | **ZACHOWANY** |
| **Preview Tap w GUI** | 7 klatek (2.0 FPS) | 6 klatek (2.0 FPS) | **ZACHOWANY** |

---

## 4. Weryfikacja synchronizacji źródeł C++

* `src/native/nvidia/d3d11_nvenc_pipeline/`
* `native/d3d11_nvenc_pipeline/`

Oba katalogi są w 100% zsynchronizowane pod względem nagłówków (`telem_nvenc_api.h`), implementacji wskaźników (`bar_indicator.cpp`, `gauge_indicator.cpp`, `lean_indicator.cpp`, `map_indicator.cpp`) oraz skryptów budowania.

---

## 5. Wnioski końcowe
1. Żadna wewnętrzna pozycja elementów HUD nie jest już wpisana na stałe.
2. Układ poprawnie reaguje na zmianę proporcji, skali, pozycji, fontów i dostawców danych.
3. Zachowano pełną zgodność wizualną z kadrem wzorcowym przy jednoczesnym odzyskaniu pełnej elastyczności edytora SportCamHUD.
