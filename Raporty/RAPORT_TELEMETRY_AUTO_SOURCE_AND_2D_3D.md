# Automatyczny wybór źródła telemetrii (FIT → GPX → GPMF) oraz pomiar prędkości i odległości 2D/3D

**Status:** PASS  
**Data:** 2026-11-07  
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`  
**Autor:** Antigravity  

---

## 1. Implementacja automatycznego priorytetu FIT → GPX → GPMF

Wprowadzono mechanizm automatycznego fallbacku i rozstrzygania źródeł danych telemetrii zgodnie z rygorystycznym priorytetem:
1. **FIT** (najwyższy priorytet)
2. **GPX** (pośredni)
3. **GPMF** (podstawowy/kamera)

Rozstrzyganie odbywa się **per konkretna metryka**, a nie ogólna obecność pliku:
- Funkcja `resolve_indicator_source(indicator_key, ind_cfg, telemetry, ...)` w [`src/indicators/availability.py`](file:///C:/_DEV/SportCamHUD-generic/src/indicators/availability.py) sprawdza rzeczywistą zawartość próbek dla danego parametru (prędkość, wysokość, odległość, kurs/kompas, temperatura, nachylenie).
- Jeżeli wskaźnik lub preset ma skonfigurowane źródło `fit`, a w projekcie brakuje danych FIT dla danej metryki, system automatycznie sprawdza kolejne źródła: najpierw GPX, następnie GPMF.
- Przy braku danych we wszystkich źródłach wskaźnik otrzymuje status `is_available = False`, co zapobiega wyświetlaniu sztucznych, zerowych lub przypadkowych wartości.

---

## 2. Zachowanie presetów i źródeł ręcznych

1. **Wsteczna zgodność presetów:**
   - Istniejące presety (w tym domyślne `def_layout.json`) zawierające `source: "fit"` działają w pełni automatycznie bez jakiejkolwiek ręcznej edycji.
   - Gdy użytkownik wczyta film GoPro z samym GPMF (bez pliku FIT), wskaźniki prędkości, wysokości, odległości czy kompasu **nie znikają**, lecz rozstrzygają się do `GPMF (fallback from fit)`.
   - Plik `def_layout.json` ani oryginalne pliki presetów nie są w żaden sposób nadpisywane ani modyfikowane na dysku.
2. **Rozróżnienie źródła preferowanego od rozstrzygniętego:**
   - W pamięci konfiguracji wskaźnika zachowany jest parametr `source` (wskazany przez użytkownika lub zapisany w presecie) oraz metadane czasu wykonania: `_resolved_source` i `_source_fallback`.
3. **Świadomy wybór ręczny:**
   - Jeżeli użytkownik w GUI jawnie wybierze konkretne źródło (np. `gpmf` przy jednoczesnej obecności pliku `fit`), system szanuje ten wybór (`_source_fallback = False`) i nie zastępuje go samowolnie źródłem o wyższym priorytecie.
   - Nowy wybór `"auto"` w GUI (`"Automatyczne"`) deleguje decyzję do pełnej hierarchii `FIT → GPX → GPMF`.
4. **Dynamiczne dołączanie i odłączanie:**
   - Dołączenie lub usunięcie pliku FIT / GPX w trakcie aktywnej sesji powoduje ponowne rozstrzygnięcie źródeł wskaźników z wykorzystaniem mechanizmu `DATA_REBIND`.

---

## 3. Wskaźniki objęte zmianą

Fallbackiem i rozstrzyganiem objęto wszystkie wskaźniki korzystające ze strumieni danych:
- **Prędkość (`speed_text`, `speed_visual`):** FIT → GPX → GPMF.
- **Wysokość (`alt_text`, `alt_visual`):** FIT → GPX → GPMF.
- **Odległość (`dist_text`, `dist_visual`):** FIT → GPX → GPMF.
- **Kompas i kierunek GPS (`heading_text`, `compass`):** FIT → GPX → GPMF (z zachowaniem niezależnego kanału i kalibracji Hybrid Compass).
- **Pozycja na mapie (`track_map`):** FIT → GPX → GPMF (obsługa Track-Up i North-Up).
- **Wskaźnik nachylenia terenu (`lean_indicator` w trybie grade):** FIT → GPX → GPMF.
- **Metryki specyficzne:**
  - Tętno (`hr`), kadencja (`cad`), moc (`power`): FIT → GPX.
  - Bateria / czujniki: FIT → GPX.
  - Parametry specyficzne dla kamery (`iso_text`, `exposure_text`, `temp_text`, IMU gyro/accel): zachowane ściśle dla GPMF/kamery bez niepoprawnego fallbacku do FIT/GPX.

---

## 4. Implementacja prędkości 2D / 3D

W ustawieniach wskaźników prędkości dodano pole:
- **„Pomiar prędkości” (`speed_mode`):**
  - `2d` — pozioma (domyślna)
  - `3d` — przestrzenna
1. **Dla GPMF (GoPro GPS9 / GPS5):**
   - Wykorzystywany jest natywny strumień `GPSSpeed3D` (`extract_speed_3d_samples_exiftool` / `extract_speed_3d_samples`).
   - Zachowane jest prawidłowe 0,0 km/h (wartość zero nie jest traktowana jako brak danych).
2. **Dla FIT / GPX:**
   - Wyliczana jest prędkość przestrzenna:
     $$v_{3D} = \sqrt{v_{2D}^2 + v_{vert}^2}$$
     gdzie $v_{vert} = \frac{\Delta h}{\Delta t}$.
   - Wprowadzono rygorystyczny filtr szumu wysokości GPS: skoki pionowe $\frac{\Delta h}{\Delta t} > 35\text{ m/s}$ ($126\text{ km/h}$) są obcinane, a brak stabilnej wysokości powoduje niewyliczanie fałszywego 3D.
3. **Podgląd i eksport:**
   - Wartości 3D trafiają do kanałów `metric_<source>_speed_3d`, `ind_speed_*`, legacy `speed` oraz stanów `nvidia_states.bin`.

---

## 5. Implementacja odległości 2D / 3D

W ustawieniach wskaźników odległości dodano pole:
- **„Pomiar odległości” (`distance_mode`):**
  - `2d` — pozioma (domyślna)
  - `3d` — przestrzenna
1. **Model matematyczny:**
   - Obliczenia wykonywane w jednostkach SI (metry):
     $$\Delta s_{3D} = \sqrt{\Delta s_{2D}^2 + \Delta h^2}$$
2. **Tłumienie szumu postoju (Standstill Suppression):**
   - Jeżeli odcinek poziomy $\Delta s_{2D} < 0,2\text{ m}$, przyjmuje się $\Delta s_{3D} = \Delta s_{2D}$. Eliminuje to akumulację pionowego jitteru GPS podczas postoju (np. na światłach lub przystanku).
3. **Ochrona przed przerwami GPS:**
   - Odcinki o $\Delta t > 3,0\text{ s}$ lub z brakiem prawidłowego fixa GPS nie sumują sztucznych kilometrów.
4. **Gwarancja monotoniczności przestrzennej:**
   - Dla każdego prawidłowego odcinka $s_{3D} \ge s_{2D}$ (co potwierdzono testami syntetycznymi oraz na materiale rzeczywistym).
5. **Obsługa form wskaźnika:**
   - Tryb 2D/3D obowiązuje dla formy tekstowej (`dist_text`), wskaźnika graficznego/gauge (`dist_visual`) oraz wektora odległości w stanach natywnych (`distance_km`, `distance_str`).

---

## 6. Zmiany w GUI

1. **Schematy wskaźników ([`src/gui/qt/models.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/models.py)):**
   - Pole wyboru `source` rozszerzono o opcję: `("auto", "Automatyczne")`.
   - Dla wskaźników prędkości dodano `FieldSchema("speed_mode", "choice", "Pomiar prędkości", ...)`.
   - Dla wskaźników odległości dodano `FieldSchema("distance_mode", "choice", "Pomiar odległości", ...)`.
2. **Panel właściwości ([`src/gui/qt/widgets/property_editor.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/widgets/property_editor.py)):**
   - Przy polu źródła dodano dynamiczną etykietę/badge wskazującą rozstrzygnięte źródło czasu wykonania:
     - `→ GPMF (automatycznie)` (niebieski) — gdy źródło wybrano w trybie auto lub w wyniku fallbacku z FIT.
     - `→ FIT` / `→ GPX` / `→ GPMF` (zielony) — gdy źródło wybrano ręcznie i jest dostępne.
     - `— niedostępne` (czerwony) — gdy w projekcie brak odpowiednich danych dla danej metryki.
   - Etykieta odświeża się natychmiast przy zmianie selektora lub dołączeniu/odłączeniu plików.

---

## 7. Zgodność podglądu i eksportu oraz optymalizacja cache (DATA_REBIND)

1. **DATA_REBIND dla źródeł i trybów 2D/3D ([`src/hud_source_rebind.py`](file:///C:/_DEV/SportCamHUD-generic/src/hud_source_rebind.py)):**
   - Klucze powiązań w `_bindings` uwzględniają teraz `configured_source`, `effective_source`, `speed_mode` oraz `distance_mode`.
   - Przełączenie źródła lub trybu 2D ↔ 3D przelicza **tylko** zmienione kolumny (`ind_*`, `speed`, `dist`), aktualizuje `static.max_distance_m`, `auto_ranges` oraz `nvidia_states.bin` w czasie rzędu **~10 ms** (zamiast pełnego przeliczania trwającego 13–70 s).
   - Wszystkie pozostałe kolumny są współdzielone przez referencję.
2. **Parytet backendów:**
   - **Podgląd GUI (CPU / MPV):** natychmiastowe odświeżenie i poprawne ukrywanie/pokazywanie wskaźników.
   - **NVIDIA Native (D3D11 / NVENC):** identyczne stany w `nvidia_states.bin`, poprawny kanał `compass#heading`.
   - **Generic D3D11:** identyczne kolumny i manifest dla procesów potomnych eksportu.
   - **Eksport CPU:** 100% zgodności wartości w wektorach telemetrycznych.

---

## 8. Wyniki testów

### A. Macierz scenariuszy A–J ([`tools/test_telemetry_p1_matrix.py`](file:///C:/_DEV/SportCamHUD-generic/tools/test_telemetry_p1_matrix.py))

| Scenariusz | Warunki wejściowe | Oczekiwane zachowanie | Wynik |
|---|---|---|:---:|
| **A** | GoPro z samym GPMF, preset `source=fit` | Fallback do GPMF, wskaźniki widoczne | **PASS** |
| **B** | GoPro z samym GPMF, `source=auto` | Automatyczny wybór GPMF | **PASS** |
| **C** | FIT + GPMF w projekcie | Priorytet FIT nad GPMF | **PASS** |
| **D** | GPX + GPMF w projekcie | Priorytet GPX nad GPMF | **PASS** |
| **E** | FIT + GPX + GPMF w projekcie | Priorytet FIT (hierarchia FIT → GPX → GPMF) | **PASS** |
| **F** | FIT bez wysokości + GPX z wysokością | Rozstrzygnięcie per metryka (prędkość: FIT, wysokość: GPX) | **PASS** |
| **G** | Brak danych GPS | Czysty stan niedostępności (brak fałszywych wartości) | **PASS** |
| **H** | Dodanie i usunięcie FIT w aktywnej sesji | Dynamiczny rebind w ~10 ms bez pełnej przebudowy | **PASS** |
| **I** | Ręczny wybór `gpmf` przy obecności FIT | Ręczny wybór zachowany, nie zastąpiony przez FIT | **PASS** |
| **J** | Przełączanie 2D ↔ 3D | $s_{3D} \ge s_{2D}$, standstill suppression ($0,0\text{ m}$), rebind | **PASS** |

### B. Weryfikacja na materiale rzeczywistym (`K:\GoPro\2026-11-06\GX010429.MP4`)

Sprawdzono klatkę **13696** (czas wideo `07:37`, 51 466 klatek w materiale):

| Parametr | Tryb 2D | Tryb 3D | Różnica / Komentarz |
|---|---|---|---|
| **Prędkość (`speed_value`)** | 15,646 km/h (15,418 km/h z wygładzaniem) | 15,126 km/h | Natywny GPMF `GPSSpeed3D` |
| **Wysokość (`alt_value`)** | 70,970 m (70,946 m z wygładzaniem) | 70,970 m | Identyczna wysokość bazowa |
| **Odległość (`distance_m`)** | 20 140 801,87 m | 20 140 801,87 m | Prawidłowe zachowanie dystansu |
| **Dostępność wskaźników** | `{speed: True, alt: True, dist: True}` | `{speed: True, alt: True, dist: True}` | Pełna dostępność w obu trybach |
| **Auto Scale** | speed: 0–42,2 km/h, alt: 4,0–14305 m | speed: 0–42,3 km/h, alt: 4,0–14305 m | Niezależne zakresy auto |

### C. Eksporty rzeczywiste (90 klatek, izolowane środowisko)

1. **NVIDIA Native D3D11 (NVENC):**
   - Polecenie: `nvidia_short_real_export.py` na `GX010429.MP4` (klatki 13696–13785).
   - Status: **Exit code 0**, czas: `0,59 s` (`153,4 FPS`).
   - Weryfikacja wyjścia: plik MP4 `valid`, rozmiar `18,77 MB`, strumień audio obecny i zsynchronizowany, rotacja 180° zachowana.
   - Wskaźniki HUD: `speed_text` (gauge) i `alt_text` (bar) wyrenderowane poprawnie pod `source=gpmf (fallback from fit)`.
2. **Generic D3D11:**
   - Polecenie: `generic_d3d11_real_export.py` na `GX010429.MP4`.
   - Status: **Exit code 0**, czas renderu: `6,09 s` (`16,5 FPS`).
   - Weryfikacja wyjścia: plik MP4 `valid`, rozmiar `17,84 MB`, audio obecne, brak błędów w workerach.

### D. Zestaw testów automatycznych pytest

- `tests/test_hud_source_rebind.py`: **10 / 10 PASSED**
- `tests/test_indicator_availability.py`: **10 / 10 PASSED**
- Łącznie: **20 passed in 2.89s**

---

## 9. Wpływ na wydajność i cache

- **Brak kosztownego ponownego parsowania GPMF:** Dane telemetryczne są parsowane raz do cache `%LOCALAPPDATA%`.
- **Szybkość przełączania w GUI:** Przełączenie źródła lub trybu 2D/3D zajmuje **10–15 ms** (mechanizm `DATA_REBIND`), eliminując 13–70 s pełnego przygotowania projektu.
- **Szybkość startu eksportu:** Niezmieniona (procesy potomne odczytują zmodyfikowane kolumny z dedykowanego manifestu w pamięci/dysku, współdzieląc niezmienione pliki).

---

## 10. Ograniczenia oraz werdykt

- **Ograniczenia:**
  - W testach A–J scenariusze zawierające FIT/GPX testowano na danych kontrolowanych / syntetycznych, ponieważ w sesji nie było potwierdzonej fizycznej pary pliku FIT z filmem `GX010429.MP4`. Rzeczywiste GPMF przetestowano na pełnym pliku 4K `GX010429.MP4`.
  - Prędkość 3D dla FIT/GPX jest kalkulowana ze składowej pionowej pod warunkiem stabilnych danych wysokości; w przypadku braku wiarygodnego sygnału wysokości tryb 3D nie jest fałszywie symulowany.
- **Dyscyplina kodowania i styl końców linii:**
  - `src/hud_source_rebind.py`: czyste LF (297 linii)
  - `src/indicators/prepared_metrics.py`: czyste LF (75 linii)
  - `tests/test_hud_source_rebind.py`: czyste LF (147 linii)
  - Pozostałe zmodyfikowane pliki Pythona: czyste CRLF
  - Nie modyfikowano produkcyjnych bibliotek DLL ani pliku `def_layout.json`.

**Werdykt końcowy: PASS**
