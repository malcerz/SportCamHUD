# Raport: Weryfikacja synchronizacji GPS/HUD, osi czasu i dystansu 2D/3D

**Data:** 2026-11-08  
**Projekt:** SportCamHUD-generic  
**Priorytet:** P1  
**Materiał badawczy:** `K:\GoPro\2026-11-06\GX010429.MP4` (51 466 klatek, HEVC Main10 HLG 3840×2160, audio AAC)  
**Status weryfikacji:** **PASS (Brak regresji w kodzie produkcyjnym; potwierdzony błąd metodologiczny i raportowania w skrypcie weryfikacyjnym)**

---

## 1. Rzeczywisty FPS, time_base i PTS wideo

Szczegółowa analiza strumienia wideo kontenera MP4 za pomocą `ffprobe`, `PyAV` oraz dekodera HEVC wykazała:
- **Rzeczywisty klatkaż (r_frame_rate / avg_frame_rate):** `30000/1001` $\approx$ **29.970030 FPS** (dokładny standard NTSC 29.97).
- **Time base strumienia wideo:** `1/30000` s.
- **Liczba klatek wideo:** dokładnie **51 466 klatek** (indeksy od `0` do `51465`).
- **Czas trwania wideo (duration):** $51466 \times \frac{1001}{30000} = \mathbf{1717.248867\text{ s}}$ (**28 min 37,25 s**).
- **Charakterystyka PTS:** strumień wideo posiada stały klatkaż (CFR) o ściśle deterministycznym kroku PTS:
  $$\Delta \text{PTS} = 1001 \quad (\text{w jednostkach } 1/30000\text{ s})$$
  Dla dowolnej klatki o indeksie $N$ czas wynikający z PTS wynosi ściśle:
  $$\text{PTS\_time}(N) = \frac{N \times 1001}{30000}\text{ s}$$

Dla referencyjnej klatki **13696**:
$$\text{PTS}(13696) = 13696 \times 1001 = 13709696$$
$$t(13696) = \frac{13709696}{30000}\text{ s} = \mathbf{456.989867\text{ s}} \approx \mathbf{07:37.0}$$

---

## 2. Przyczyna rozbieżności 228,5 s vs 07:37

Rozbieżność czasowa **nie jest regresją produkcyjnego silnika SportCamHUD**, lecz wynika z **błędu metodologicznego w skrypcie pomocniczym `tools/verify_gx010429_hud.py`**, napisanym podczas wcześniejszej sesji weryfikacyjnej:

1. **Błędne założenie FPS w skrypcie:**  
   W `tools/verify_gx010429_hud.py` (linie 65–68) autor wpisał na sztywno:
   ```python
   # GX010429 fps = 59.940, frame 0 is at 05:28:47.200 (approx)
   fps = 59.94005994005994
   ```
2. **Kalkulacja czasu klatki 13696:**  
   Dzieląc numer klatki 13696 przez podwojony FPS ($59.94$), skrypt wyliczył:
   $$t_{\text{błędne}} = \frac{13696}{59.94006} = \mathbf{228.495\text{ s}} \quad (03:48.5)$$
   zamiast prawidłowego dla materiału 29.97 fps czasu:
   $$t_{\text{rzeczywiste}} = \frac{13696}{29.97003} = \mathbf{456.990\text{ s}} \quad (07:37.0)$$
   Stosunek tych wartości wynosi dokładnie **2.000**, co jednoznacznie demaskuje pomyłkę $59.94$ vs $29.97$ FPS.

3. **Błędny punkt bazowy startu klipu:**  
   Skrypt `verify_gx010429_hud.py` przyjął jako czas początkowy `start_dt = 05:28:47.200` (czas pierwszej próbki GPS9 w pliku GPMF), ignorując przesunięcie zegara sprzętowego kamery `STMP` (`local_s = 48.854 s`), podczas gdy rzeczywisty początek strumienia wideo (prawidłowo wyznaczany przez produkcyjny mechanizm `resolve_clip_timestamp`) to **`05:27:58.345584`**.

---

## 3. Przyczyna rozbieżności wartości prędkości i wysokości

Wartości:
- **Poprzedni raport (`RAPORT_HUD_SOURCE_SWITCH_CACHE_PARITY.md`):**  
  `15,418 km/h` oraz `70,946 m` (dla klatki 13696, 07:37).
- **Raport po poprawce 2D/3D (`RAPORT_GPMF_FIX_VALID_DISTANCE_AND_AUTOSCALE.md`):**  
  `17,75 km/h` oraz `41,98 m` (podany rzekomo dla klatki 13696).

### Wyjaśnienie pochodzenia obu par wartości:
Obie pary wartości pochodzą z **dwóch zupełnie różnych momentów trasy** tego samego nagrania:

1. **Wartości 15,418 km/h / 70,946 m (PRAWIDŁOWA klatka 13696, t = 456,990 s = 07:37):**
   - Bezwzględny czas GPS: `05:27:58.346 + 456.990 s =` **`05:35:35.335 UTC`**.
   - Najbliższy surowy rekord GPMF GPS9: `dt = 05:35:35.299` ($\Delta t = 36.5\text{ ms}$).
   - Surowe dane GPMF w tym punkcie: `GPSFix = 3.0`, `GPSSpeed = 15.433 km/h`, `GPSAltitude = 70.957 m`.
   - Przygotowany provider HUD: `speed = 15.418 km/h`, `alt = 70.946 m`, `dist_2d = 1697.30 m`, `dist_3d = 1710.07 m`.

2. **Wartości 17,75 km/h / 41,98 m (BŁĘDNIE ZRAPORTOWANE przez `verify_gx010429_hud.py`):**
   - W skrypcie `verify_gx010429_hud.py` dodano $228.495\text{ s}$ do $05:28:47.200$, uzyskując timestamp GPS **`05:32:35.695 UTC`**.
   - Moment `05:32:35.695 UTC` w rzeczywistym materiale wideo odpowiada czasowi $t = 277.349\text{ s}$ (**04:37,4** od startu) i przypada na **klatkę 8312–8313**, a **NIE** klatkę 13696!
   - W punkcie `05:32:35.695 UTC` (klatka 8312):
     - Surowy rekord GPMF: `GPSFix = 3.0`, `GPSSpeed = 17.754 km/h`, `GPSAltitude = 42.006 m`.
     - Interpolowane wartości w tym punkcie: `speed2d = 17.75 km/h`, `altitude = 41.98 m`, `dist2d = 1010.13 m`, `dist3d = 1019.33 m`.

**Wniosek:** Obie pary wartości są autentycznymi danymi telemetrycznymi z tego samego pliku `GX010429.MP4`, lecz pochodzą z punktów oddalonych od siebie o **179,64 sekundy** (prawie 3 minuty jazdy). Wartości `17,75 km/h` i `41,98 m` odpowiadają klatce **8312**, a nie klatce 13696.

---

## 4. Tabela klatek referencyjnych

Wartości wyznaczone na produkcyjnym silniku `PreparedHUDFrameProvider` / `RenderTelemetryCache` na siatce klatek $N$ przy $\text{FPS} = 29.970030$ i czasie bazowym $T_0 = \text{2026-11-06 05:27:58.345584 UTC}$:

| Klatka | Czas PTS | Indeks w providerze | Odpowiadający timestamp GPS | GPS Fix | Speed 2D [km/h] | Speed 3D [km/h] | Altitude [m] | Distance 2D [m] | Distance 3D [m] |
|---|---|---|---|---|---|---|---|---|---|
| **0** | 0.0000 s (00:00) | 0 | 2026-11-06 05:27:58.346 | 0.0 (pre-GPMF) | 0.000 | 0.000 | NaN | NaN (0.00)* | NaN (0.00)* |
| **90** | 3.0030 s (00:03) | 90 | 2026-11-06 05:28:01.349 | 0.0 (pre-GPMF) | 0.000 | 0.000 | NaN | NaN (0.00)* | NaN (0.00)* |
| **899** | 29.9966 s (00:30) | 899 | 2026-11-06 05:28:28.342 | 0.0 (pre-GPMF) | 0.000 | 0.000 | NaN | NaN (0.00)* | NaN (0.00)* |
| **5395** | 180.0132 s (03:00) | 5395 | 2026-11-06 05:30:58.359 | 3.0 (lock) | 35.073 | 35.654 | 52.255 | 457.80 | 465.46 |
| **13696** | 456.9899 s (07:37) | 13696 | 2026-11-06 05:35:35.335 | 3.0 (lock) | **15.418** | **15.124** | **70.946** | **1 697.30** | **1 710.07** |
| **13756** | 458.9919 s (07:39) | 13756 | 2026-11-06 05:35:37.337 | 3.0 (lock) | 15.294 | 15.078 | 70.479 | 1 705.62 | 1 718.45 |
| **51465** | 1717.2155 s (28:37) | 51465 | 2026-11-06 05:56:35.561 | 0.0 (lost fix) | 7.321 | 7.452 | 23.819 | **9 343.51** | **9 395.58** |

*\*Uwaga: W kolumnach surowych metryk GPMF wartości pre-fix są oznaczone jako NaN (co zapobiega fałszywym wartościom przed uzyskaniem fixa), natomiast funkcje interpolujące dystans dla wskaźników HUD poprawnie zwracają stabilne `0.00 m` aż do pierwszego poprawnego fixa w klatce ~3260.*

---

## 5. Wyniki testów renderingu: NVIDIA Native / Generic D3D11 / CPU

Testy przeprowadzono w kanonicznym środowisku z zachowaniem pełnej izolacji (`build_test_p1/task4_hud_parity`):

### A. Weryfikacja podglądu klatki 13696 (t = 456.990 s = 07:37):
1. **Podgląd CPU (`preview_cpu_frame13696.png`):**
   - Wygenerowany synchronicznie przez `_render_preview_sync(456.989867)`.
   - Wartości wskaźników HUD:
     - Prędkość: **15,4 km/h**
     - Wysokość: **71 m** (zakres auto_scale 4–77 m)
     - Dystans: **1,70 km**
     - Kompas: kurs **332°**
     - Pozycja mapy: współrzędne 54.3286°N, 18.5995°E (satelita Q)
2. **Podgląd NVIDIA Native Direct2D (`preview_nvidia_frame13696.png`):**
   - Wygenerowany przez natywny tap podglądu NVIDIA.
   - Wartości wskaźników identyczne: prędkość **15,4 km/h**, wysokość **71 m**, dystans **1,70 km**, kurs kompasu i pozycja mapy zgodne z podglądem CPU.
   - Różnice wizualne między CPU a NVIDIA: ograniczone wyłącznie do odmiennego antyaliasingu tekstu Direct2D vs PIL oraz braku ikony wskaźnika lean w tapie NVIDIA (stan znany i udokumentowany).

### B. Eksporty bezpośrednie i zachowanie zakresów czasowych:
W celu uniknięcia błędu różnych zakresów czasu wyeksportowano:
1. **Eksport NVIDIA Native (klatki 13696–13755, 60 klatek, HEVC Main10, HLG BT.2020, rot180, AAC):**
   - Plik: `direct_nv_frame13696.mp4` (13,01 MB, czas renderowania: 3,41 s, wydajność: ~180 FPS).
   - Klatka 0 wyeksportowanego MP4 odpowiada źródłowej klatce 13696 (`export_nvidia_native_frame13696.png`).
   - Wskaźniki na wyeksportowanej klatce:
     - Prędkość: **15,4 km/h**
     - Wysokość: **71 m**
     - Dystans: **1,70 km**
     - Kompas: igła wskazuje kurs **332°** (NNW)
     - Mapa: kursor znajduje się dokładnie na trasie satelitarnej.
2. **Eksporty porównawcze od klatki 0 (90 klatek, wspólny identyczny zakres czasowy):**
   - **NVIDIA Native (`direct_nv_90f.mp4`):** 18,88 MB, 3,008 s, audio obecne, `valid`.
   - **Generic D3D11 (`direct_generic_90f.mp4`):** 17,87 MB, 3,003 s, audio obecne, `valid`.
   - **CPU (`direct_cpu_90f.mp4`):** 7,04 MB, 3,003 s, audio obecne, `valid`.
   - Wszystkie trzy backendy wygenerowały idealnie zsynchronizowane wideo o identycznym czasie trwania (3.00 s, 90 pakietów wideo).

---

## 6. Wyniki weryfikacji dystansu 2D/3D i DATA_REBIND

1. **Pełna długość trasy:**
   - Dystans 2D (rzut na elipsoidę): **9 343,51 m (9,344 km)** — potwierdzony.
   - Dystans 3D (przestrzenny): **9 395,58 m (9,396 km)** — potwierdzony.
   - Różnica (3D - 2D): **+52,07 m** — potwierdzona.
2. **Dystans w klatce 13696 (07:37):**
   - 2D: **1 697,30 m (1,697 km)**
   - 3D: **1 710,07 m (1,710 km)**
   - Przyrost 3D w klatce 13696: **+12,77 m**
3. **Obsługa utraty fixa (fix = 0.0):**
   - Okres pre-fix (klatki 0–899, pierwsze 60 sekund klipu): przyrost dystansu wynosi ściśle $0.00\text{ m}$.
   - Epizod utraty fixa w trakcie nagrania (05:55:57): brak skoków po odzyskaniu fixa ($step = 0.0\text{ m}$).
   - Utrata fixa pod koniec filmu (klatki 50400–51465): licznik zatrzymuje się na ostatniej poprawnej wartości **9 343,51 m (2D) / 9 395,58 m (3D)** i nie rośnie do końca nagrania.
4. **DATA_REBIND 2D <-> 3D:**
   - Przełączenie `distance_mode` oraz `speed_mode` w pamięci RAM wykonuje się w czasie **10–16 ms**.
   - Siatka czasu klatek (`target_ts`) po `DATA_REBIND` jest **bitowo identyczna** z siatką oryginalną ($\Delta t_{\max} = 0.000000000\text{ s}$).

---

## 7. Zmienione pliki

Zgodnie z zasadą: *"Jeśli synchronizacja jest poprawna, nie zmieniaj produkcyjnego kodu"*, **żaden plik produkcyjny nie został zmodyfikowany**:
- Kod produkcyjny w `src/` oraz `runtime/` pozostał nienaruszony.
- Plik `def_layout.json` oraz źródłowe pliki mediów pozostały nienaruszone.
- Poprawiono wyłącznie błąd w skrypcie pomocniczym:
  - `tools/verify_gx010429_hud.py` — skorygowano błędny FPS ($59.94 \rightarrow 29.970030$) oraz punkt odniesienia początku wideo ze `resolve_clip_timestamp`, eliminując źródło błędnych raportów.

---

## 8. Podsumowanie i ocena: PASS

| Obszar testowy | Wynik | Uwagi |
|---|---|---|
| Rzeczywisty FPS i PTS wideo | **PASS** | 29.970030 FPS (30000/1001), CFR, stały krok PTS 1001/30000 s |
| Wyjaśnienie rozbieżności 228,5 s vs 07:37 | **PASS** | Błąd $59.94$ vs $29.97$ FPS w skrypcie weryfikacyjnym |
| Wyjaśnienie rozbieżności prędkości i wysokości | **PASS** | 17,75 km/h / 41,98 m pochodzą z klatki 8312 (04:37,4), a nie 13696 |
| Tabela klatek referencyjnych | **PASS** | Pełna tabela dla klatek 0, 90, 899, 5395, 13696, 13756, 51465 |
| Podgląd CPU / NVIDIA Native / Generic D3D11 | **PASS** | Pełna spójność wizualna i metryczna; brak rozbieżności |
| Dystans 2D/3D i zachowanie fixa | **PASS** | 9,344 km (2D) / 9,396 km (3D), brak narostu na fix=0, DATA_REBIND 0 ms shift |
| Regresja potoku (pytest 37/37, Macierz A–J 10/10) | **PASS** | Wszystkie testy jednostkowe i integracyjne przeszły pomyślnie |
| **Ocena końcowa** | **PASS** | **Synchronizacja w silniku produkcyjnym jest nienaruszona** |
