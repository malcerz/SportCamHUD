# Raport: SportCamHUD — NVIDIA Native P400 HUD Visual Parity & Style Verification

**Data audytu:** 2026-10-28  
**Backend:** NVIDIA Native P400 (Direct3D 11 + NVENC Hardware Pipeline)  
**Kompilacja DLL:** `runtime/nvidia/bin/telem_nvenc_p400.dll`  
**Suma kontrolna SHA-256 DLL:** `408c9fa0350a172d972515615fef21f11de6d6204a98a6aac2b67ce54725d76e`  
**Synchronizacja kodu C++:** `src/native/nvidia/d3d11_nvenc_pipeline/` $\equiv$ `native/d3d11_nvenc_pipeline/` (100% zgodności binarnej i źródłowej)  
**Materiał referencyjny:** `D:\GoPro\2026-08-31\HUD_Wzor.jpg` (kadr wzorcowy z nagrania `GX010239.MP4` @ $t=2.0$s / `CZAS: 00:02`)  
**Wygenerowany materiał weryfikacyjny:** `out.mp4` @ $t=2.0$s (`frame_2s.png`, 3840x2160, 29.970 FPS)  

---

## 1. Zestawienie porównawcze kadrów pełnoekranowych (4K)

Poniższe porównanie przedstawia całościowy kadr wzorcowy (**WZÓR - tak ma być**) oraz kadr z wyeksportowanego pliku MP4 z potoku **NVIDIA Native P400** po wdrożeniu poprawek geometrycznych, typograficznych i atrybucyjnych:

![Porównanie pełnego kadru HUD 4K](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/5_full_hud_comparison.png)

---

## 2. Szczegółowe powiększenia kluczowych obszarów (Side-by-Side Zoom)

### A. Prędkościomierz (Speedometer) i wskaźnik mocy (POWER)
* **Zidentyfikowany błąd w `HUD_nV_p400`:** Etykieta `POWER` nakładała się bezpośrednio na odczyt prędkości `0.0 km/h`, a wartości liniału mocy były przesunięte w górę na łuk tarczy.
* **Wprowadzona korekta:** 
  - W `src/ffmpeg/nvidia_native_exporter.py` wdrożono kanoniczny pionowy podział slotów dla liniałów:
    - Odczyt prędkości `0.0 km/h`: wyśrodkowany na $y = 1948$ px.
    - Wartość bieżąca mocy (`0 W`): umieszczona nad liniałem na $y = 2011$ px.
    - Prowadnica liniału mocy (track): $y = 2074$ px.
    - Etykiety zakresu (`0 W`, `353 W`): pod prowadnicą na $y = 2089$ px.
    - Tytuł `POWER`: umieszczony pod liniałem na $y = 2107$ px.
  - Cyfry tarczy `0, 10, 20, 30` renderowane są dedykowanym fontem cyfrowym `Digital-7 Mono` (charakterystyczne prostokątne zera).
* **Wynik:** Całkowite wyeliminowanie kolizji; układ identyczny z kadrem wzorcowym.

![Powiększenie: Prędkościomierz i Wskaźnik Mocy](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/1_speed_power.png)

---

### B. Wskaźnik przechyłu (Lean Indicator)
* **Zidentyfikowany błąd w `HUD_nV_p400`:** 
  1. Nad sylwetką roweru renderowany był niepożądany napis `PRZECHYŁ`.
  2. Odczyt kąta był zaokrąglany do liczb całkowitych (`-11°` zamiast `-11.4°`).
* **Wprowadzona korekta:**
  - W strukturze `TelemLeanStyle` dodano pole `int32_t decimals`.
  - W `nvidia_config.py` i `nvidia_native_exporter.py` zmapowano konfigurację `decimals = int(cfg_lean.get("decimals", 1))`.
  - W przypadku pustego nagłówka (`title_text: ""`) w profilu wyłączono wyświetlanie etykiety (`desc.style.lean.title = ""` oraz `desc.style.lean.show_label = 0`).
  - W `lean_indicator.cpp` zaimplementowano dynamiczny format `swprintf_s(wAngle, L"%+.*f\u00b0", (int)m_style.decimals, angle)`.
  - Zastosowano font cyfrowy `Digital-7 Mono` dla wartości kąta.
* **Wynik:** Brak napisu nad rowerem, idealna wysokość sylwetki, odczyt `-11.4°` w stylu cyfrowym.

![Powiększenie: Wskaźnik Przechyłu Lean](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/2_lean.png)

---

### C. Mapa trasy GPS i atrybucja Esri (Map Attribution)
* **Zidentyfikowany błąd w `HUD_nV_p400`:** Brak ustawowej informacji o prawach autorskich dostawcy kafelków satelitarnych w lewym dolnym rogu mapy.
* **Wprowadzona korekta:**
  - W `map_indicator.h` i `map_indicator.cpp` dodano dedykowany pędzel półprzezroczystej kapsułki (`D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.50f)`), biały pędzel tekstu oraz format DirectWrite 15.0 px.
  - W metodzie `Render` zaimplementowano rysowanie 2-wierszowego napisu ustawowego wewnątrz ograniczenia mapy:
    - Wiersz 1: `Powered by Esri. Source: Esri, Vantor,`
    - Wiersz 2: `Earthstar Geographics, and the GIS User Community`
* **Wynik:** 100% zgodności wizualnej i prawnej z kadrem wzorcowym.

![Powiększenie: Mapa Trasy i Atrybucja Esri](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/3_map_attribution.png)

---

### D. Górny liniał dystansu (Top Distance Bar)
* **Wprowadzona korekta:**
  - Prowadnica dystansu na $y = 99$ px.
  - Tytuł `DISTANCE` na $y = 38$ px.
  - Odczyt bieżący `0.0 KM` na $y = 52$ px.
  - Podziałki pośrednie i wartości skrajne `3.9 KM`, `7.8 KM` na $y = 118$ px.
* **Wynik:** Pełna czytelność na tle sufitu garażu podziemnego dzięki podkładowi cienia Direct2D.

![Powiększenie: Górny Liniał Dystansu](/C:/Users/adminik/.gemini/antigravity/brain/8f5e0908-9d1c-4dbd-9eb5-2224973a7436/4_distance_bar.png)

---

## 3. Parametry kodowania, stabilność i wydajność (Quadro P400)

Pomiary zarejestrowane podczas testu weryfikacyjnego:

| Parametr | Wartość zmierzona | Status |
|---|---|:---:|
| **Czas przetwarzania 150 klatek 4K** | 3.44 s (pętla C++) / 4.25 s (całość) | **PASS** |
| **Wydajność enkodera (Throughput)** | **43.6 FPS** (GPU Quadro P400) | **PASS** |
| **Kodek & Profil** | HEVC Main10 HLG (P010 10-bit) | **PASS** |
| **Preset NVENC** | Fast (P1 / D3D11 NVENC) | **PASS** |
| **Bitrate rzeczywisty** | 42.45 Mbps (Target: 40 Mbps) | **PASS** |
| **Średnie QP** | 21.45 (min 20, max 24, median 21.0) | **PASS** |
| **Zużycie pamięci VRAM** | 624.4 MB | **PASS** |
| **Rotacja w kontenerze MP4** | `displaymatrix 180°` | **PASS** |
| **Strumień audio** | Oryginalne audio skopiowane (AAC 48kHz stereo) | **PASS** |
| **Preview Tap w GUI** | 7 klatek wyemitowanych (2.0 FPS, 960x540) | **PASS** |

---

## 4. Weryfikacja synchronizacji źródeł C++

Sprawdzono drzewa katalogów za pomocą procedury porównania skrótów i zawartości plików:
* `C:\_DEV\SportCamHUD\src\native\nvidia\d3d11_nvenc_pipeline\`
* `C:\_DEV\SportCamHUD\native\d3d11_nvenc_pipeline\`

**Status:** `PERFECT MATCH` — obie lokalizacje są w 100% zsynchronizowane pod względem nagłówków, plików źródłowych i flag kompilatora Clang/LLVM.

---

## 5. Podsumowanie akceptacyjne

1. **Prędkościomierz + POWER:** Rozdzielone, brak jakichkolwiek kolizji tekstu i liniałów.
2. **Lean:** Usunięto zbędną etykietę `PRZECHYŁ`, kąt wyświetlany z precyzją dziesiętną `-11.4°`.
3. **Mapa:** Wdrożono 2-wierszową atrybucję Esri w lewym dolnym rogu.
4. **Typografia:** Przywrócono natywny font `Digital-7 Mono` we wszystkich cyfrowych wskaźnikach HUD.
5. **Wydajność:** Utrzymano ponad 43 FPS w rozdzielczości 4K na karcie Quadro P400.
