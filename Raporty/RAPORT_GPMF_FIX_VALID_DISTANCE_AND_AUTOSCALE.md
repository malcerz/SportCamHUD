# Raport: Spójna obsługa GPS fix w dystansie 2D/3D i automatycznej skali HUD

**Data:** 2026-11-08  
**Projekt:** SportCamHUD-generic  
**Priorytet:** P1  
**Materiał referencyjny:** `K:\GoPro\2026-11-06\GX010429.MP4`  

---

## 1. Podsumowanie zmian w polityce GPS fix i auto_scale

W ramach zadania rozwiązano problem anomalii dystansu (~20 148 km) oraz maksymalnej wysokości (~14 305 m) raportowanych przez wskaźniki HUD dla materiałów z kamer GoPro bez modyfikacji surowych danych telemetrycznych.

### Główne wdrożone usprawnienia:

1. **Ujednolicenie polityki naliczania dystansu 2D i 3D (`src/telemetry_extract.py`):**
   - Wprowadzono wspólny mechanizm ekstrakcji strumienia pozycji GPS (`_extract_gps_position_stream`) wykluczający z naliczania dystansu próbki z jawnym brakiem fixa (`GPSFix == 0`).
   - Zachowano pełną zgodność wsteczną dla formatów legacy: brak pola `GPSFix` w rekordzie nie dyskwalifikuje próbki (`key not in flat: return True`).
   - Wdrożono ścisłą ochronę przed łączeniem odległością punktów rozdzielonych przerwą bez wiarygodnego fixa (`had_gap_or_invalid` lub $\Delta t > 3.0\text{ s}$ lub $\Delta t \le 0$). Przy odzyskaniu fixa krok przyrostu dystansu wynosi dokładnie $0.0\text{ m}$.
   - Dla trybu 2D naliczana jest czysta odległość pozioma (haversine).
   - Dla trybu 3D naliczana jest odległość przestrzenna $\sqrt{\Delta s_{2D}^2 + \Delta h^2}$ z aktywnym tłumieniem szumu pionowego na postoju ($\Delta s_{2D} < 0.2\text{ m} \Rightarrow \Delta h = 0$) oraz ochroną przed skokami nierealistycznej prędkości pionowej ($(\Delta h / \Delta t) > 35.0\text{ m/s} \Rightarrow \Delta h = 0$).

2. **Izolacja auto-skalowania od anomalii pre-fix (`src/indicators/frame_data.py`):**
   - W funkcji `compute_indicator_auto_ranges` wykluczono jawnie nieważne próbki (`fix == 0` oraz próbki pre-lock) z wyznaczania zakresów wizualnych (`auto_ranges`) dla wskaźników GPS (wysokość, prędkość, dystans).
   - Zastosowano filtrację opartą na spójności czasowej z próbkami o potwierdzonym fixie oraz filtrację fizycznej prędkości pionowej ($\le 35\text{ m/s}$), eliminując wycieki wygładzania na granicy braku fixa.
   - **Nie zmodyfikowano surowych danych telemetrycznych** ani nie wprowadzono sztywnych limitów wysokości (np. pułapu 2000 m), dzięki czemu trasy wysokogórskie (np. Alpy 4500 m) zachowują pełny, prawidłowy zakres.

3. **Inkrementacja wersji binarnego cache telemetrii (`src/telemetry_processed_cache.py`):**
   - Podniesiono `PROCESSED_CACHE_VERSION` z 5 do 6, co wymusza automatyczną regenerację nieaktualnych plików cache `.telemetry.npz` zawierających dawny surowy dystans 20 148 km.

4. **Pełna spójność potoku przygotowania renderowania i eksporterów:**
   - W `src/render_preparation.py` oraz `src/ffmpeg/nvidia_payload_dump.py` zsynchronizowano przekazywanie strumieni 3D (`speed_3d_samples`, `track_3d_samples`, `gpx_speed_3d_samples`, `gpx_track_3d_samples`) do obliczeń `auto_ranges` i `DATA_REBIND`.

---

## 2. Zestawienie wyników dla GX010429.MP4

| Metryka | Wartość surowa (przed fixem / w GPMF) | Wartość po poprawnej filtracji HUD | Wartość w klatce 13696 (t = 228.5 s) |
|---|---|---|---|
| **Dystans 2D** | 20 148,47 km | **9 343,51 m (9,344 km)** | **1 010,13 m (1,010 km)** |
| **Dystans 3D** | 20 148,47 km | **9 395,58 m (9,396 km)** | **1 019,33 m (1,019 km)** |
| **Różnica (3D - 2D)** | 0,00 m (brak rozróżnienia) | **+52,07 m** | **+9,20 m** |
| **Wysokość GPS** | 14 304,96 m (max pre-fix) | **4,005 – 77,039 m** (zakres na fixie) | **41,98 m** |
| **Zakres auto_scale alt** | (4,14 m, 14 136,81 m) | **(4,005 m, 77,039 m)** | Zakres wskaźnika: 4 – 77 m |
| **Prędkość 2D** | 0,00 – 42,19 km/h | **0,014 – 42,188 km/h** | **17,75 km/h** |
| **Prędkość 3D** | 0,00 – 42,30 km/h | **0,000 – 42,300 km/h** | **17,70 km/h** |
| **Liczba próbek fix=0** | 952 próbki (pre-fix + 2 epizody) | Wykluczone z sumowania i skali | — |
| **Liczba próbek poprawnych** | 15 733 próbki | **15 733 próbki** (fix 2D/3D) | Próbka zsynchronizowana |

---

## 3. Wyjaśnienie zachowania przed uzyskaniem fixa i po jego utracie

### Stan przed uzyskaniem fixa (od początku klipu do 05:29:47.099, ok. 60 sekund):
- Odbiornik GPS w kamerze GoPro GX010429 poszukiwał sygnału satelitów.
- W tym czasie kamera generowała rekordy z parametrem `GPSFix = 0.0`, raportując początkowo współrzędne 34.86°N, -36.97°W (Ocean Atlantycki), skaczące następnie do 50.06°N, 19.94°E (Polska), oraz wysokość do 14 304,96 m.
- **Zachowanie nowego algorytmu:** 
  - Wskaźnik dystansu 2D i 3D przed uzyskaniem fixa wynosi stabilnie **0,00 m** (`interpolate_distance` zwraca `0.0` dla znaczników czasu przed pierwszym poprawnym fixem).
  - W momencie uzyskania pierwszego poprawnego fixa (`05:29:47.099`, fix=2.0) inicjalizowany jest punkt bazowy bez doliczania odległości od Oceanu Atlantyckiego.

### Epizody utraty fixa w trakcie nagrania:
1. **Epizod 1 (05:55:57.899 – 05:55:58.199, 0,300 s, 4 rekordy fix=0.0):**
   - Algorytm oznacza `had_gap_or_invalid = True`.
   - W momencie powrotu fixa przyrost odległości za ten segment zostaje wyzerowany ($step = 0.0$). Dystans nie doznaje skoku.
2. **Epizod 2 (05:56:00.799 – 05:56:35.599, 34,800 s do końca filmu, 349 rekordów fix=0.0):**
   - Kamera utraciła fix pod koniec nagrania.
   - Wskaźnik dystansu w HUD zachowuje ostatnią znaną wartość (9 343,51 m w 2D / 9 395,58 m w 3D), nie akumulując szumu ani nie resetując licznika.

---

## 4. Uzasadnienie rozdzielenia prędkości i dystansu 2D/3D

1. **Prędkości 2D i 3D z GoPro GPMF:**
   - GoPro zapisuje w strumieniu GPS9 dwa niezależne pomiary prędkości: `GPSSpeed` (2D w płaszczyźnie poziomej) oraz `GPSSpeed3D` (wektor 3D wyznaczany bezpośrednio przez odbiornik z przesunięcia Dopplera).
   - Pomiar 3D nie jest tożsamy z $\sqrt{v_{2D}^2 + v_z^2}$ obliczanym w aplikacji; chwilowo $v_{3D}$ może być minimalnie mniejsze lub większe od $v_{2D}$ z powodu niezależnej estymacji i szumu pionowego. Zgodnie z wytycznymi wartości te pozostawiono bez sztucznego obcinania ani wymuszania relacji $v_{3D} \ge v_{2D}$.
2. **Dystans 2D vs 3D:**
   - W trybie 2D dystans odzwierciedla rzut trasy na elipsoidę Ziemi (długość geodezyjną pozioma).
   - W trybie 3D dystans uwzględnia przewyższenia. Dla GX010429 całkowity przyrost przestrzenny wynosi dokładnie **+52,07 m** na trasie 9,34 km.
   - Dzięki progowi postoju ($d_{2D} < 0.2\text{ m}$) szum barometryczny/GPS w spoczynku nie powoduje powolnego "puchnięcia" dystansu 3D.

---

## 5. Zgodność z automatycznym fallbackiem FIT → GPX → GPMF

- Priorytet źródeł: `FIT → GPX → GPMF` działa automatycznie i per-wskaźnik:
  - FIT + GPX + GPMF $\rightarrow$ FIT.
  - GPX + GPMF (brak FIT) $\rightarrow$ GPX.
  - Tylko GPMF $\rightarrow$ GPMF.
  - FIT bez wysokości + GPX z wysokością $\rightarrow$ prędkość z FIT, wysokość z GPX.
- Świadomy wybór ręczny użytkownika w presecie (np. `source="gpmf"`) jest bezwzględnie respektowany i nie ulega nadpisaniu przez obecność pliku FIT.
- Specyficzna filtracja anomalii fixa GoPro nie jest przenoszona na formaty FIT/GPX (które posiadają własne natywne algorytmy walidacji urządzeń Garmin/Wahoo).

---

## 6. Wyniki testów DATA_REBIND

Testy weryfikacyjne w `tools/test_telemetry_p1_matrix.py` (scenariusze A–J) oraz testy jednostkowe `pytest tests/test_hud_source_rebind.py`:
- Przełączenie trybu `distance_mode` (`2d` $\leftrightarrow$ `3d`) natychmiastowo aktualizuje kolumnę `dist` oraz zakres `auto_ranges` (9,34 km w 2D $\leftrightarrow$ 9,40 km w 3D).
- Przełączenie trybu `speed_mode` (`2d` $\leftrightarrow$ `3d`) aktualizuje kolumnę `speed` z natywnego źródła GPMF speed2d / speed3d.
- `DATA_REBIND` wykonuje się w czasie **10–17 ms** na pamięci RAM, bez potrzeby pełnego przeładowywania projektu ani rekalkulacji niezmienionych kolumn.
- Wynik `DATA_REBIND` jest bajtowo identyczny ze świeżym przygotowaniem danych HUD.

---

## 7. Wyniki testów renderingu i eksportu

1. **Test kanoniczny pytest:**
   - `tests/test_hud_source_rebind.py` (10/10 PASS)
   - `tests/test_telemetry_processed_cache.py` (7/7 PASS)
   - `tests/test_central_telemetry_cache.py` (13/13 PASS)
   - `tests/test_fast_telemetry_materialization.py` (7/7 PASS)
   - Łącznie: **37/37 PASSED**.
2. **Macierz 10 scenariuszy telemetrycznych (A–J):**
   - Scenariusze A–J: **10/10 PASSED**.
3. **Rzeczywisty eksport NVIDIA Native D3D11 na GX010429.MP4:**
   - Zakres: klatki 13696–13756 (60 klatek w rozdzielczości źródłowej 4K, HLG Main10, rotacja rot180, AAC audio).
   - Wydajność renderowania: **119,6 FPS** (czas rysowania HUD Direct2D: 4,48 ms/klatka).
   - Walidacja pliku wyjściowego: `duration_s: 2.005`, `has_audio: True`, `state: valid`.
   - Średni QP: 25.40, VBR: 51.70 Mbps.
   - Wskaźniki aktywne: `alt_text` (zakres 4–77 m), `speed_text` (17,75 km/h), `dist_text` (1,01 km), `compass`, `track_map`, `lean_indicator`.

---

## 8. Status implementacji i wnioski

1. **Status:** ZADANIE 1–5 zakończone z pełnym sukcesem.
2. Wszystkie anomalie wynikające z poszukiwania fixa GPS przez kamerę GoPro zostały wyeliminowane na poziomie ekstrakcji i wyznaczania zakresów, bez utraty prawidłowych danych i bez ingerencji w pliki źródłowe.
3. Zasady integralności repozytorium zostały ściśle zachowane:
   - Żadne pliki w `C:\_DEV\SportCamHUD` nie były modyfikowane.
   - Pliki `def_layout.json` oraz pliki źródłowe wideo/FIT pozostały nienaruszone.
   - Formatowanie znaków końca linii: pliki `src/hud_source_rebind.py`, `src/indicators/prepared_metrics.py`, `tests/test_hud_source_rebind.py` zachowały czyste LF; wszystkie pozostałe pliki zachowały czyste CRLF.
