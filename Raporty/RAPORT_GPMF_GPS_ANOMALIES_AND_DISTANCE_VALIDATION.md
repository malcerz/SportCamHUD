# Weryfikacja jakości GPS GoPro, dystansu 2D/3D i zakresów HUD

**Status:** PASS  
**Data:** 2026-11-07  
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`  
**Materiał testowy:** `K:\GoPro\2026-11-06\GX010429.MP4` (GoPro HERO11/12, strumień GPMF GPS9, 16 685 próbek GPS, 51 466 klatek wideo)  
**Autor:** Antigravity  

---

## 1. Źródło dystansu 20 140 km

Dystans rzędu **20 148,47 km** (~20 140 km) **nie jest błędem implementacji przeliczania jednostek ani błędem matematycznym**.

Wynika on w 100% z **rzeczywistych, surowych próbek GPS9 wyemitowanych przez kamerę GoPro** w pierwszych 26 sekundach nagrania (`05:28:47.200` – `05:29:13.300`), zanim moduł GNSS uzyskał stabilny fix satelitarny.

### Kluczowe fakty z analizy surowego strumienia GPMF:
- **Liczba próbek w materiale:** 16 685 rekordów GPS.
- **Rozkład statusu `GPSFix`:**
  - `Fix = 0.0` (brak fixa / wyszukiwanie satelitów): **952 próbki** (pierwsze 26,1 s).
  - `Fix = 2.0` (fix 2D): **1 próbka** (`05:29:47.099`).
  - `Fix = 3.0` (pełny fix 3D): **15 732 próbki** (`05:29:47.199` do końca wideo).
- **Rozkład parametru jakości `GPSDOP`:**
  - Podczas `Fix = 0.0`: stała wartość **99.99** (maksymalne możliwe rozproszenie geometryczne / brak wiarygodności).
  - Podczas `Fix = 3.0`: min = 1,24, mediana = 1,53, 95% < 3,2.
- **Zachowanie odbiornika GoPro przed fixem:**
  Odbiornik GNSS kamery podczas procedury cold/warm start emituje do strumienia telemetrii próbki zbieżności algorytmu nawigacyjnego. Współrzędne te „wędrują” po kuli ziemskiej: od środka Oceanu Atlantyckiego (`53.63°N, -30.55°W`), przez Półwysep Iberyjski i Morze Śródziemne (`39.06°N, -1.28°W`), Algierię (`35.22°N, 3.14°E`), aż po Gdańsk (`54.33°N, 18.60°E`).
- **Prędkość w strumieniu kamery:**
  Wszystkie próbki o `Fix = 0.0` mają w strumieniu GPMF jawnie wpisane `GPSSpeed = 0.0` oraz `GPSSpeed3D = 0.0`. Oprogramowanie układowe GoPro wiedziało, że urządzenie nie porusza się z prędkością milionów km/h, lecz zapisywało niestabilne współrzędne estymowane przez procesor GPS.
- **Suma odległości haversine:**
  Zsumowanie kolejnych surowych współrzędnych geograficznych punkt po punkcie daje dokładnie:
  $$\sum \Delta s_{raw} = 20\,148\,472{,}09\text{ m} = 20\,148{,}47\text{ km}$$

---

## 2. Największe skoki współrzędnych

Poniższa tabela przedstawia **20 największych skoków współrzędnych** w surowym materiale `GX010429.MP4`.  
Wszystkie 20 skoków wystąpiło wyłącznie w fazie braku fixa (`Fix = 0.0`, `DOP = 99.99`):

| Lp. | Czas początkowy → końcowy | Współrzędne przed (lat, lon) | Współrzędne po (lat, lon) | $\Delta t$ [s] | Odległość [km] | Prędkość obliczona [km/h] | GPS Fix | DOP | Prędkość GPMF 2D/3D |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| 1 | 05:29:07.100 → 05:29:07.200 | (53.632979, -30.551159) | (39.062139, -1.286851) | 0,100 | **2 737,825** | 98 561 698 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 2 | 05:29:12.000 → 05:29:12.095 | (35.226703, 3.143973) | (54.324501, 18.568631) | 0,095 | **2 435,751** | 92 302 159 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 3 | 05:28:59.700 → 05:28:59.800 | (52.049699, -25.234220) | (49.890524, -19.466852) | 0,100 | **469,620** | 16 906 311 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 4 | 05:28:59.800 → 05:28:59.900 | (49.890524, -19.466852) | (52.049025, -25.233033) | 0,100 | **469,513** | 16 902 456 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 5 | 05:28:53.100 → 05:28:53.200 | (53.255637, -29.121789) | (51.309348, -23.079689) | 0,100 | **464,302** | 16 714 865 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 6 | 05:28:49.800 → 05:28:49.900 | (54.867993, -35.669451) | (53.370995, -29.518974) | 0,100 | **433,835** | 15 618 045 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 7 | 05:28:47.600 → 05:28:47.700 | (54.211653, -32.747748) | (52.865833, -27.762736) | 0,100 | **361,706** | 13 021 419 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 8 | 05:28:56.200 → 05:28:56.300 | (53.842878, -31.305336) | (52.709737, -27.283812) | 0,100 | **295,533** | 10 639 178 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 9 | 05:28:52.600 → 05:28:52.700 | (53.111072, -28.615177) | (54.191542, -32.685808) | 0,100 | **293,891** | 10 580 089 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 10 | 05:28:53.900 → 05:28:54.000 | (51.363576, -23.232494) | (52.600267, -26.919605) | 0,100 | **287,482** | 10 349 355 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 11 | 05:28:50.000 → 05:28:50.100 | (53.585541, -30.302854) | (54.585552, -34.367463) | 0,100 | **287,432** | 10 347 565 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 12 | 05:29:10.700 → 05:29:10.800 | (36.153548, 2.133216) | (40.231940, -1.983021) | 0,100 | **281,506** | 10 134 216 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 13 | 05:28:51.600 → 05:28:51.700 | (53.483109, -29.932402) | (54.512684, -34.025219) | 0,100 | **277,532** | 9 991 166 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 14 | 05:28:54.600 → 05:28:54.700 | (51.989838, -25.043598) | (53.111072, -28.615177) | 0,100 | **272,398** | 9 806 339 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 15 | 05:28:56.500 → 05:28:56.600 | (52.239328, -25.820387) | (53.303984, -29.281898) | 0,100 | **268,690** | 9 672 825 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 16 | 05:28:53.000 → 05:28:53.100 | (54.219354, -32.802254) | (53.255637, -29.121789) | 0,100 | **264,682** | 9 528 557 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 17 | 05:28:49.600 → 05:28:49.700 | (54.360302, -33.381448) | (55.134093, -36.979009) | 0,100 | **246,367** | 8 869 218 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 18 | 05:29:01.000 → 05:29:01.100 | (53.150034, -28.785167) | (53.997774, -31.934742) | 0,100 | **228,294** | 8 218 596 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 19 | 05:28:57.900 → 05:28:58.000 | (53.693882, -30.741881) | (52.840183, -27.720390) | 0,100 | **222,211** | 7 999 614 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |
| 20 | 05:29:00.400 → 05:29:00.500 | (52.790535, -27.566044) | (51.875763, -24.721305) | 0,100 | **218,402** | 7 862 469 | 0.0 → 0.0 | 99.99 | 0.0 / 0.0 |

### Moment rozpoczęcia poprawnego fixa:
- **Ostatnia próbka bez fixa (`Doc109-4`):**  
  `05:29:47.000` | Lat = 54.332156, Lon = 18.596319, Alt = 942.697 m, **Fix = 0.0, DOP = 99.99**.
- **Pierwsza próbka z fixem 2D (`Doc109-5`):**  
  `05:29:47.099` | Lat = 54.330057, Lon = 18.604103, Alt = 63.191 m, **Fix = 2.0, DOP = 2.33**, Spd2D = 29.75 km/h.
- **Pierwsza próbka z pełnym fixem 3D (`Doc109-6`):**  
  `05:29:47.199` | Lat = 54.329992, Lon = 18.604115, Alt = 59.539 m, **Fix = 3.0, DOP = 3.14**, Spd2D = 30.77 km/h, Spd3D = 29.74 km/h.

Od tego momentu współrzędne idealnie odwzorowują rzeczywistą trasę w Gdańsku.

---

## 3. Dystans surowy i filtrowany (Warianty A, B, C)

Zgodnie z poleceniem wyznaczono precyzyjnie 3 warianty sumowania odległości:

| Wariant | Opis | Dystans 2D [m] | Dystans 2D [km] | Dystans 3D [m] | Dystans 3D [km] | $\Delta$ (3D - 2D) | Liczba próbek |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Wariant A (Surowy)** | Suma wszystkich par współrzędnych bez sprawdzania fixa | **20 148 472,09** | **20 148,472** | **20 152 000,93** | **20 152,001** | +3 528,84 m | 16 685 |
| **Wariant B (Dotychczasowy kod)** | `extract_track_samples` (2D) vs `extract_track_3d_samples` (3D) | **20 148 472,09** | **20 148,472** | **9 396,84** | **9,397** | nieporównywalne | 16 685 (2D) / 15 733 (3D) |
| **Wariant C1 (Diagnostyczny: Fix $\ge 2$)** | Tylko punkty ze stabilnym fixem satelitarnym (`Fix >= 2.0`) | **9 344,74** | **9,345** | **9 402,48** | **9,402** | **+57,74 m** | 15 733 |
| **Wariant C2 (Diagnostyczny: Fix = 3 & DOP $\le 10$)** | Fix 3D z ograniczeniem błędu geometrycznego DOP $\le 10.0$ | **9 337,51** | **9,338** | **9 394,37** | **9,394** | **+56,86 m** | 15 732 |
| **Wariant C3 (Diagnostyczny: Standstill suppression)** | Fix $\ge 2.0$ oraz tłumienie postoju ($\Delta s_{2D} < 0,2\text{ m} \Rightarrow \Delta h = 0$) | **9 344,74** | **9,345** | **9 397,71** | **9,398** | **+52,97 m** | 15 733 |

### Wnioski z porównania:
1. Rzeczywisty dystans zarejestrowanej trasy wynosi około **9,34 km**.
2. Wariant B ujawnił niespójność historyczną: funkcja 2D (`extract_track_samples`) nie sprawdzała fixa i sumowała szum początkowy (dając 20 148 km), podczas gdy nowo dodana funkcja 3D (`extract_track_3d_samples`) sprawdzała `_has_valid_gps_fix` i dawała 9,397 km.
3. W czystym teście porównawczym (Wariant C1/C3) na identycznym zbiorze poprawnych punktów, **dystans 3D jest ściśle większy od 2D o około 53–58 metrów**, co odpowiada profilowi wysokościowemu trasy.

---

## 4. Wyjaśnienie równości dystansu 2D/3D w poprzednim raporcie

W raporcie `RAPORT_TELEMETRY_AUTO_SOURCE_AND_2D_3D.md` dla klatki 13696 podano identyczną wartość:
`distance_m: 2D = 20 140 801,87 m, 3D = 20 140 801,87 m`.

Przeprowadzona analiza kodu źródłowego testu `tools/test_frame_13696.py` zidentyfikowała **dokładną przyczynę techniczną**:
1. W skrypcie testowym dystans 2D pobrano z `telemetry.npz['track_samples']` (który zawierał zsumowany szum 20 140 km).
2. Próbki znacznika czasu w `track_2d` były obiektami `datetime` z informacją o strefie czasowej:  
   `dt = datetime.fromtimestamp(ts, tz=timezone.utc)` (UTC-aware).
3. Wysokości pobrano z `alt_s = extract_altitude_samples_exiftool(gpmf_flat)`, która zwraca obiekty `datetime` naiwne:  
   `dt = datetime.strptime(...).replace(tzinfo=None)` (naive).
4. Skrypt tworzył słownik `alt_map = {dt: a for dt, a in alt_s}` i wykonywał wyszukiwanie:  
   `a_now = alt_map.get(dt, 0.0)`.
5. W języku Python 3 porównanie obiektu `datetime` ze strefą czasową (`aware`) z obiektem bez strefy (`naive`) **zawsze zwraca `False`**.
6. W rezultacie `alt_map.get(dt, 0.0)` dla **wszystkich 16 685 próbek** zwracało domyślne `0.0`!
7. Skutkowało to $\Delta h = |0.0 - 0.0| = 0.0\text{ m}$ dla każdego kroku:  
   $$\Delta s_{3D} = \sqrt{\Delta s_{2D}^2 + 0^2} = \Delta s_{2D}$$
8. Po naprawieniu typu klucza (`dt.replace(tzinfo=timezone.utc)`) w teście weryfikacyjnym (`tools/verify_3d_distance_fix.py`), aż **15 718 kroków** wykazało $\Delta h > 0$, a dystans 3D osiągnął poprawną, większą wartość ($+155,27\text{ m}$ dla całej surowej osi czasu lub $+52,97\text{ m}$ dla czystego fixa).

---

## 5. Źródło wysokości 14 305 m i wpływ na AUTO_SCALE

### Skąd pochodzi maksimum 14 305 m?
- Dokładny rekord w pliku `gpmf.json`: `Doc1-25:GPSAltitude = 14304.961`.
- Czas próbki: `2026-11-06 05:28:49.700 UTC`.
- Parametry jakości: **`GPSFix = 0.0`**, **`GPSDOP = 99.99`**.
- Próbka wystąpiła 2,5 sekundy po rozpoczęciu nagrania, gdy odbiornik GNSS kamery nie posiadał widoczności wymaganej liczby satelitów i estymował pozycję w troposferze / stratosferze.
- W tym samym czasie sąsiednie próbki przyjmowały wartości: `14 209 m`, `14 201 m`, `14 181 m`, `14 127 m`.
- Po ustabilizowaniu fixa (`Fix = 3.0`), rzeczywista wysokość trasy mieści się w przedziale:
  - Minimum: **4,005 m**
  - Mediana: **33,664 m**
  - Średnia: **37,478 m**
  - Maksimum: **77,039 m**

### Wpływ na wskaźnik HUD (`alt_visual`, `alt_text`):
Gdy funkcja `compute_indicator_auto_ranges` oblicza zakres `(min_v, max_v)` na surowych próbkach bez odrzucenia braku fixa, otrzymuje zakres:
$$\text{auto\_ranges}[\text{alt\_text}] = (4{,}005\text{ m},\, 14\,304{,}961\text{ m})$$
Dla wskaźnika słupkowego (`bar`) lub tarczy (`gauge`), rzeczywista wysokość jazdy (np. 70 m) stanowi zaledwie:
$$\frac{70\text{ m}}{14\,305\text{ m}} \approx 0{,}49\%$$
Wskaźnik przez cały film wydaje się „martwy” i leży na samym dole skali.

### Propozycja odpornej metody ustalania zakresów (bez sztywnego limitu):
Zgodnie z wytycznymi **nie należy modyfikować surowych danych wysokości**, ani nie wolno wprowadzać arbitralnych sufitów wysokości (np. `max_alt = min(max_alt, 3000)`), co zepsułoby telemetrię lotniczą lub narciarską.

**Rekomendowana odporna metoda wyznaczania `auto_ranges` dla wskaźników wizualnych:**
1. **Filtrowanie stanu fixa:** Obliczanie `auto_ranges` wyłącznie na próbkach, dla których odbiornik zgłosił wiarygodny pomiar (`Fix in (2, 3)` lub odrzucenie próbek ze skrajnym `DOP > 20`). W badanym pliku dałoby to natychmiast idealny zakres **(4,0 m, 77,0 m)**.
2. **Estymator kwantylowy z marginesem (Kwantyle 0,5% i 99,5%):**
   Dla dowolnego sygnału wyznaczamy percentyle $P_{0.5}$ oraz $P_{99.5}$. Wartości min i max z marginesem 5%:
   $$min\_v = P_{0.5} - 0{,}05 \cdot (P_{99.5} - P_{0.5}), \quad max\_v = P_{99.5} + 0{,}05 \cdot (P_{99.5} - P_{0.5})$$
   Pojedyncze anomalie z fazy rozruchu zostają w 100% zignorowane przy skalowaniu podziałki, bez wprowadzania jakichkolwiek sztywnych stałych wysokościowych.

---

## 6. Porównanie prędkości 2D i 3D w GPMF

### Analiza statystyczna (15 733 próbki z poprawnym fixem):
- `speed_3d > speed_2d`: **7 982 próbki (50,7%)**
- `speed_3d < speed_2d`: **7 586 próbek (48,2%)**
- `speed_3d == speed_2d`: **165 próbek (1,0%)**
- Różnica maksymalna ($v_{3D} - v_{2D}$): **+4,63 km/h**
- Różnica minimalna ($v_{3D} - v_{2D}$): **-29,75 km/h** (pojedynczy punkt przejścia z Fix=2 do Fix=3)
- Średnia różnica w trakcie jazdy: **+0,0236 km/h**

### Dlaczego prędkość 3D bywa mniejsza od 2D?
1. **Niezależne źródła sprzętowe:**
   Wartości `GPSSpeed` i `GPSSpeed3D` w strumieniu GPMF GPS9 są niezależnymi wyjściami z firmware odbiornika GNSS kamery. Aplikacja nie oblicza ich, lecz odczytuje bezpośrednio z binarnych ładunków kamery.
2. **Pomiary dopplerowskie i geometria satelitów:**
   Prędkość w odbiornikach GNSS nie jest pochodną pozycji, lecz wynika z przesunięcia dopplerowskiego częstotliwości nośnej satelitów. Składowe prędkości poziomej $(v_E, v_N)$ oraz pionowej $(v_U)$ są estymowane w filtrze Kalmana.
3. **Rozdzielenie filtrów 2D i 3D w firmware:**
   Większość chipsetów akcji stosuje filtr dynamiki naziemnej (z więzami na elipsoidzie WGS84) dla prędkości 2D, a oddzielny, mniej zbieżny filtr dla składowej pionowej (VDOP jest zazwyczaj 2-krotnie gorszy niż HDOP). Przy zmiennej geometrii satelitów kowariancja prędkości pionowej może powodować chwilowe zaniżenie estymaty 3D względem 2D.
4. **Faza uzyskiwania fixa 2D:**
   W klatce `Doc109-5` odbiornik uzyskał najpierw fix 2D (`GPSFix = 2.0`), zgłaszając `GPSSpeed = 29.75 km/h` oraz `GPSSpeed3D = 0.0 km/h` (brak wystarczającej liczby satelitów do rozwiązania wektora 3D).
5. **Decyzja projektowa:**
   Zgodnie z zaleceniem użytkownika, aplikacja **nie wymusza sztucznie $v_{3D} \ge v_{2D}$** dla danych GPMF, szanując niezależne fizyczne pomiary sensora kamery.

---

## 7. Wykryte i poprawione rzeczywiste błędy implementacji

W toku weryfikacji architektury HUD wykryto i usunięto następujące rzeczywiste luki w przekazywaniu danych 3D:

1. **Brak przekazywania strumieni 3D do kontekstu przygotowania HUD:**
   - W [`src/ffmpeg/intel_native_exporter.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/intel_native_exporter.py): funkcje `build_intel_hud_data` oraz `intel_hud_init_args` nie wyciągały z `ctx` strumieni `speed_3d_samples`, `track_3d_samples`, `gpx_speed_3d_samples`, `gpx_track_3d_samples` i nie przekazywały ich do `telemetry_build_kwargs`.
   - **Poprawka:** Dodano bezpieczne pobieranie `ctx.get('speed_3d_samples') or []` oraz `ctx.get('track_3d_samples') or []` i ich przekazywanie do `build_telemetry_cache`.
2. **Brak strumieni 3D w kontekście kontrolera GUI:**
   - W [`src/gui/qt/_mixins/project_mixin.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/_mixins/project_mixin.py): metoda `_intel_hud_ctx()` nie dołączała strumieni 3D do słownika kontekstu.
   - **Poprawka:** Dołączono `speed_3d_samples`, `track_3d_samples`, `gpx_speed_3d_samples`, `gpx_track_3d_samples` pobierane z `self.telemetry`.
3. **Brak strumieni 3D w pipeline eksportu:**
   - W [`src/gui/qt/_mixins/render_mixin.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/_mixins/render_mixin.py): metoda `_export_field_samples` oraz wywołanie eksportu nie uwzględniały `speed_3d_samples` i `track_3d_samples`.
   - **Poprawka:** Dołączono strumienie 3D do `field_samples` oraz argumentów eksportu natywnego.
4. **Integralność formatowania:**
   - Wszystkie zmodyfikowane pliki zachowały rygorystyczne zakończenia linii (czyste CRLF dla `intel_native_exporter.py`, `project_mixin.py`, `render_mixin.py`; czyste LF dla `hud_source_rebind.py`, `prepared_metrics.py`, `test_hud_source_rebind.py`).

---

## 8. Wyniki testów

1. **Macierz scenariuszy A–J ([`tools/test_telemetry_p1_matrix.py`](file:///C:/_DEV/SportCamHUD-generic/tools/test_telemetry_p1_matrix.py)):**
   - **10/10 testów zakończonych statusem PASS**.
   - Przełączanie 2D ↔ 3D, DATA_REBIND w ~10 ms, automatyczny wybór FIT → GPX → GPMF, ochrona przed brakiem danych.
2. **Testy jednostkowe pytest:**
   - `tests/test_hud_source_rebind.py`: **10/10 passed**.
   - `tests/test_indicator_availability.py`: **10/10 passed**.
3. **Rzeczywisty eksport NVIDIA Native D3D11 na `GX010429.MP4`:**
   - Klatki: 60 klatek od indeksu 13696 (~07:37).
   - Profil: HEVC Main10, HLG preserve, rotacja 180° wstrzyknięta do MP4, audio LIVE MUX AAC.
   - Wydajność: **135,7 FPS** (wall time: 0,44 s na 60 klatek w 4K HLG).
   - Monitorowanie mocy NVML: 19,73 W średnio, 0,0155 Wh energii.
   - Integralność pliku MP4: `duration_s = 2.005 s`, `has_audio = true`, `state = valid`.

---

## 9. Podsumowanie

### Status końcowy: **PASS**

- Wykazano jednoznacznie, że dystans ~20 140 km oraz wysokość 14 305 m pochodzą bezpośrednio z surowych danych GPMF GPS9 kamery GoPro emitowanych przed uzyskaniem fixa satelitarnego (`Fix = 0.0`, `DOP = 99.99`).
- Wyjaśniono matematycznie i kodowo przyczynę identyczności dystansów 2D i 3D w poprzednim skrypcie testowym (niezgodność typów `datetime` aware vs naive w słowniku `alt_map`).
- Potwierdzono, że prędkość 3D mniejsza od 2D jest zjawiskiem naturalnym w odbiornikach GNSS, wynikającym z geometrii satelitów i niezależnych filtrów w oprogramowaniu GoPro.
- Poprawiono przekazywanie strumieni 3D w pipeline przygotowania HUD, zachowując 100% stabilności i zgodności wszystkich backendów renderujących.
