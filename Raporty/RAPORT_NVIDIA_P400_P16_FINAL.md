# RAPORT_NVIDIA_P400_P16_FINAL — Finalizacja Route Culling (NVIDIA Quadro P400)

- **Data:** 2026-10-31
- **Komputer / GPU:** NVIDIA Quadro P400 2 GB (Pascal GP107GL, Compute Capability 6.1, sterownik 581.42)
- **Repozytorium:** `C:\_DEV\SportCamHUD`
- **Gałąź:** `nvidia/p400-route-culling`
- **Status etapu P1.6:** **ZAKOŃCZONY Pomyślnie (PASS — 0 różnic pikselowych w 115/115 klatkach, +26.7% steady FPS na najtrudniejszym fragmencie, pełna weryfikacja selektora i gotowość do przełączenia produkcyjnego)**

---

## 1. Stan Git i bezpieczeństwo bibliotek DLL

Przed przystąpieniem do prac oraz po zakończeniu kompilacji i testów zweryfikowano stan repozytorium oraz sumy kontrolne SHA-256 wszystkich bibliotek natywnych NVIDIA:

| Biblioteka | Ścieżka | SHA-256 | Status |
| :--- | :--- | :--- | :--- |
| **Oryginalna DLL Pascala (Baseline)** | [`runtime/nvidia/bin/telem_nvenc_p400.dll`](file:///C:/_DEV/SportCamHUD/runtime/nvidia/bin/telem_nvenc_p400.dll) | `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` | **NIETKNIĘTA (Domyślna)** |
| **Zoptymalizowana DLL Pascala (P1.4/P1.5)** | `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` (przed P1.6) | `425dc84507e87256a3bb0d5aab0c8c5216eccf07103bbfa7732706dd853195fe` | Zastąpiona wersją P1.6 (0-diff) |
| **Zoptymalizowana DLL Pascala (Final P1.6)** | [`runtime/nvidia/bin/telem_nvenc_p400_cull.dll`](file:///C:/_DEV/SportCamHUD/runtime/nvidia/bin/telem_nvenc_p400_cull.dll) | `ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234` | **Zbudowana i zweryfikowana w P1.6** |
| **Nowoczesna DLL RTX (Turing+)** | [`runtime/nvidia/bin/telem_nvenc_native.dll`](file:///C:/_DEV/SportCamHUD/runtime/nvidia/bin/telem_nvenc_native.dll) | `45304ba38c434326c5ab9f0c7100fa3fb67e0ab9e563a5440706e97fdde6c3a7` | **NIETKNIĘTA** |

- Oryginalny plik [`runtime/nvidia/bin/telem_nvenc_p400.dll`](file:///C:/_DEV/SportCamHUD/runtime/nvidia/bin/telem_nvenc_p400.dll) pozostał w 100% nienaruszony (`b6255731...`) i nadal stanowi domyślną bibliotekę produkcyjną do momentu końcowej akceptacji użytkownika.
- Nie wykonywano `git reset --hard`, `git clean`, `git add -A` ani `git push --force`.
- Backendy RTX (`telem_nvenc_native.dll`), AMD, Intel oraz CUDA nie były modyfikowane.

---

## 2. Wyjaśnienie rozbieżności benchmarków P1.4 / P1.5 i jednolita tabela referencyjna

### 2.1. Definicje metryk FPS w harnessie pomiarowym
W plikach wynikowych projektu ([`bench.py`](file:///C:/_DEV/SportCamHUD/Raporty/NVIDIA_P400/bench.py) oraz logach potoku C++) zapisywane są cztery różne miary prędkości:
1. **`steady_fps`** (w `*_result.json`): nachylenie prostej postępu klatek w środkowym oknie `10%–90%` (`klatki 30..270` dla próby 300-klatkowej) mierzone po stronie sygnałów postępu GUI:
   $$\text{steady\_fps} = \frac{c_{90\%} - c_{10\%}}{t_{90\%} - t_{10\%}}$$
2. **`encode_phase_fps`** (w `*_result.json`): całkowita liczba wyeksportowanych klatek podzielona przez czas od pierwszego do ostatniego sygnału postępu w GUI (`300 / (t_last_frame - t_first_progress)`).
3. **`pipe_fps`** (w `*.log` w wierszu `[NVIDIA PIPELINE STATS]`): wewnętrzny klatkaż natywnej pętli C++ (`frames / pipe_wall_s`), mierzony wewnątrz `d3d11_nvenc_pipeline.cpp` od pierwszej zdekodowanej klatki do zamknięcia strumienia NVENC.
4. **`wall_fps`** (w `*_result.json`): całkowita liczba klatek podzielona przez pełny czas ścienny od kliknięcia Render do zamknięcia pliku wynikowego wraz z inicjalizacją i finalizacją MP4 (`300 / t_total_s`).

### 2.2. Przyczyna rozbieżności między tabelą w raporcie P1.4 a sekcją 3 raportu P1.5
Przeprowadzono pełny audyt wszystkich surowych plików `*_result.json`, `*.log` oraz `*_mon.json` w katalogach [`Raporty/NVIDIA_P400/benchmark_p14/`](file:///C:/_DEV/SportCamHUD/Raporty/NVIDIA_P400/benchmark_p14/benchmark_p14_summary.json) oraz [`Raporty/NVIDIA_P400/benchmark_p15/`](file:///C:/_DEV/SportCamHUD/Raporty/NVIDIA_P400/benchmark_p15/nomap_p15_summary.json):

1. **Wszystkie wartości w raporcie [`RAPORT_NVIDIA_P400_P14_ROUTE_CULLING.md`](file:///C:/_DEV/SportCamHUD/Raporty/RAPORT_NVIDIA_P400_P14_ROUTE_CULLING.md) są w 100% zgodne z surowymi plikami JSON i logami z etapu P1.4:**
   - Dla `s20000` (Map ON, 3 powtórzenia):
     - **Baseline (`DLL A`):** `steady_fps` = `46.94`, `50.62`, `51.57` $\rightarrow$ **średnia = `49.71 FPS`** (natomiast średnia `pipe_fps` z logu C++ wynosiła **`46.40 FPS`**: `43.1`, `46.3`, `49.8`).
     - **Cull (`DLL B`):** `steady_fps` = `58.14`, `59.56`, `60.29` $\rightarrow$ **średnia = `59.33 FPS`** (natomiast średnia `pipe_fps` z logu C++ wynosiła **`56.43 FPS`**: `54.7`, `56.8`, `57.8`).
   - Dla `s40000` (Map ON, 1 para w P1.4):
     - **Baseline (`DLL A`):** `steady_fps = 44.33 FPS`, `pipe_fps = 42.60 FPS`, `wall_fps = 33.26 FPS`.
     - **Cull (`DLL B`):** `steady_fps = 45.61 FPS`, `pipe_fps = 43.90 FPS`, `wall_fps = 34.68 FPS`.
2. **Skąd wzięły się błędne liczby `46.56 / 56.37 FPS` oraz `52.10 / 52.26 FPS` w tabeli porównawczej w sekcji 3.3 raportu `RAPORT_NVIDIA_P400_P15_RELEASE_VALIDATION.md`?**
   - W etapie P1.5 **nie uruchamiano ponownie** przebiegów `Map ON` (`s3000`, `s20000`, `s40000`) — wykonywano wyłącznie 6 przebiegów `Map OFF` (`p15_nomap_s20000_*`).
   - Podczas redagowania sekcji 3.3 raportu P1.5 plik `benchmark_p14_summary.json` został odczytany tylko do linii 120 (obejmującej wyłącznie pierwsze 2 przebiegi `s3000`), a wartości dla `s20000` (`46.56` i `56.37`) oraz `s40000` (`52.10` i `52.26`) zostały błędnie przepisane z pamięci podręcznej (odpowiadając poziomowi `pipe_fps` `~46.4 / 56.4 FPS` dla `s20000` oraz `wall_fps = 52.10 FPS` z wcześniejszego raportu P1.3 dla `s40000`), zamiast odczytania linii `121–482` pliku `benchmark_p14_summary.json`.

### 2.3. Jednolita tabela referencyjna ze zweryfikowanych surowych plików JSON/log (P1.4, P1.5, P1.6)

Poniższa tabela prezentuje wyłącznie zweryfikowane wartości wyekstrahowane bezpośrednio z plików `*_result.json`, `*.log` i `*_mon.json` na dysku:

| Etap | Nazwa przebiegu | Plik źródłowy JSON | Mapa | Klatka start | Wariant DLL | `steady_fps` | `encode_phase_fps` | `pipe_fps` (C++) | `wall_fps` | `hud_d2d_ms` | `bitstream_ms` | Szczyt VRAM |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **P1.4** | `bench_s3000_A` | `benchmark_p14/bench_s3000_A_result.json` | **ON** | 3000 | `p400.dll` (A) | **55.84** | 50.67 | 54.20 | 39.94 | 5.65 ms | 12.06 ms | 1302 MB |
| **P1.4** | `bench_s3000_B` | `benchmark_p14/bench_s3000_B_result.json` | **ON** | 3000 | `p400_cull.dll` (B) | **55.03** | 51.99 | 55.00 | 41.35 | 5.31 ms | 12.12 ms | 1302 MB |
| **P1.4** | `bench_s20000_A_r1` | `benchmark_p14/bench_s20000_A_r1_result.json` | **ON** | 20000 | `p400.dll` (A) | **46.94** | 41.16 | 43.10 | 34.24 | 22.11 ms | 0.18 ms | 1756 MB |
| **P1.4** | `bench_s20000_B_r1` | `benchmark_p14/bench_s20000_B_r1_result.json` | **ON** | 20000 | `p400_cull.dll` (B) | **58.14** | 51.56 | 54.70 | 41.34 | 12.15 ms | 5.20 ms | 1707 MB |
| **P1.4** | `bench_s20000_B_r2` | `benchmark_p14/bench_s20000_B_r2_result.json` | **ON** | 20000 | `p400_cull.dll` (B) | **59.56** | 53.42 | 56.80 | 42.24 | 10.88 ms | 5.83 ms | 1695 MB |
| **P1.4** | `bench_s20000_A_r2` | `benchmark_p14/bench_s20000_A_r2_result.json` | **ON** | 20000 | `p400.dll` (A) | **50.62** | 43.56 | 46.30 | 36.47 | 20.62 ms | 0.15 ms | 1753 MB |
| **P1.4** | `bench_s20000_A_r3` | `benchmark_p14/bench_s20000_A_r3_result.json` | **ON** | 20000 | `p400.dll` (A) | **51.57** | 47.28 | 49.80 | 38.41 | 19.01 ms | 0.15 ms | 1749 MB |
| **P1.4** | `bench_s20000_B_r3` | `benchmark_p14/bench_s20000_B_r3_result.json` | **ON** | 20000 | `p400_cull.dll` (B) | **60.29** | 54.84 | 57.80 | 42.67 | 11.22 ms | 5.18 ms | 1720 MB |
| **P1.4** | **Średnia `s20000` (3x)** | `benchmark_p14/benchmark_p14_summary.json` | **ON** | **20000** | **`p400.dll` (A)** | **49.71** | **44.00** | **46.40** | **36.37** | **20.58 ms** | **0.16 ms** | **1753 MB** |
| **P1.4** | **Średnia `s20000` (3x)** | `benchmark_p14/benchmark_p14_summary.json` | **ON** | **20000** | **`p400_cull.dll` (B)** | **59.33** | **53.27** | **56.43** | **42.08** | **11.42 ms** | **5.40 ms** | **1707 MB** |
| **P1.4** | `bench_s40000_A` | `benchmark_p14/bench_s40000_A_result.json` | **ON** | 40000 | `p400.dll` (A) | **44.33** | 40.57 | 42.60 | 33.26 | 6.74 ms | 15.82 ms | 1731 MB |
| **P1.4** | `bench_s40000_B` | `benchmark_p14/bench_s40000_B_result.json` | **ON** | 40000 | `p400_cull.dll` (B) | **45.61** | 42.02 | 43.90 | 34.68 | 5.85 ms | 16.09 ms | 1711 MB |
| **P1.4** | `bench_s20000_nomap_A` | `benchmark_p14/bench_s20000_nomap_A_result.json` | **OFF** | 20000 | `p400.dll` (A) | **62.39** | 55.93 | 59.40 | 44.27 | 4.26 ms | 11.64 ms | 1680 MB |
| **P1.4** | `bench_s20000_nomap_B` | `benchmark_p14/bench_s20000_nomap_B_result.json` | **OFF** | 20000 | `p400_cull.dll` (B) | **54.28** | 49.43 | 52.00 | 40.32 | 4.53 ms | 13.77 ms | 1696 MB |
| **P1.5** | **Średnia `nomap` (3x)** | `benchmark_p15/nomap_p15_aggregates.json` | **OFF** | **20000** | **`p400.dll` (A)** | **58.07** | **51.56** | **54.90** | **41.36** | **4.72 ms** | **12.60 ms** | **1728 MB** |
| **P1.5** | **Średnia `nomap` (3x)** | `benchmark_p15/nomap_p15_aggregates.json` | **OFF** | **20000** | **`p400_cull.dll` (B)** | **57.90** | **52.62** | **55.03** | **42.11** | **4.54 ms** | **12.73 ms** | **1720 MB** |
| **P1.6** | **Średnia `s20000` (3x)** | `benchmark_p16/benchmark_p16_summary.json` | **ON** | **20000** | **`p400.dll` (A)** | **52.33** | **47.00** | **49.83** | **37.96** | **19.32 ms** | **0.15 ms** | **1731 MB** |
| **P1.6** | **Średnia `s20000` (3x)** | `benchmark_p16/benchmark_p16_summary.json` | **ON** | **20000** | **`p400_cull.dll` (B)** | **66.32** | **59.98** | **63.83** | **46.50** | **9.31 ms** | **5.53 ms** | **1694 MB** |

---

## 3. Golden HUD — przyczyna i całkowite wyeliminowanie różnic pikselowych (0 diff)

### 3.1. Diagnoza przyczyn różnic z P1.4 i P1.5
Szczegółowa izolacja renderera Direct2D wykazała dwa fakty:
1. **Dlaczego w P1.4 `hud_pixel_parity.py` wykazał `0 diff`, a w P1.5 `verify_p15_route_culling_motion.py` wykazał średnio `126 px` różnicy (1 LSB):**
   - W [`map_indicator.cpp`](file:///C:/_DEV/SportCamHUD/src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp) (linia 453 w P1.4/P1.5) zmienna `s_route_cull` była zadeklarowana jako `static const bool s_route_cull = [] { const char* e = getenv("TELEM_NV_MAP_ROUTE_CULL"); return !(e && e[0] == '0'); }();`.
   - Ponieważ skrypt `hud_pixel_parity.py` w pierwszym kroku uruchamiał test `[CONTROL]` z `TELEM_NV_MAP_ROUTE_CULL=0`, statyczna zmienna lokalna zatrzaskiwała wartość `false` na cały czas życia procesu Pythona. W P1.6 usunięto `static` z odczytu `TELEM_NV_MAP_ROUTE_CULL`.
2. **Rzeczywista przyczyna różnicy 1 LSB (`max_diff = 1`, `MAE = 0.00009`) na antyaliasingu obrysu trasy GPS przy `has_pitch = 1`:**
   - Zarówno `m_pRouteGeometry`, jak i `m_pRouteCullGeom` używały **dokładnie tych samych** współrzędnych `D2D1_POINT_2F` (`m_route_pts`), tej samej macierzy `mapTransform * base` oraz tego samego stylu obrysu `m_pTrackStrokeStyle` (`D2D1_LINE_JOIN_ROUND`, `D2D1_CAP_STYLE_ROUND`).
   - Test bezpośredniego rysowania bez pochylenia (`has_pitch = 0`) potwierdził **dokładnie `0` różniących się pikseli (`max_diff = 0`)** już dla dotychczasowej geometrii `m_pRouteCullGeom`.
   - Różnica `1 LSB` (`[26, 31, 67, 217]` vs `[26, 31, 68, 217]`) powstawała wyłącznie wtedy, gdy `has_pitch = 1`: `MapIndicator::Render` nagrywa `DrawMapContent` do obiektu `ID2D1CommandList` (`pPitchSource`), który następnie jest próbkowany dwuliniowo przez efekt perspektywiczny `CLSID_D2D13DTransform` (`m_pPitchFx`).
   - Direct2D alokuje powierzchnię pośrednią dla `ID2D1CommandList` i pozycjonuje jej siatkę tekseli na podstawie obróconego prostokąta otaczającego (`GetWidenedBounds`) wszystkich poleceń rysowania zapisanych w `pPitchSource`. Odrzucenie odległych fragmentów trasy GPS zmniejszało globalny prostokąt otaczający geometrii w `pPitchSource`, co przesuwało początek siatki próbkowania dwuliniowego w `CLSID_D2D13DTransform` o `~1e-5` teksela.

### 3.2. Wdrożone rozwiązanie w P1.6
W [`map_indicator.h`](file:///C:/_DEV/SportCamHUD/src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.h) oraz [`map_indicator.cpp`](file:///C:/_DEV/SportCamHUD/src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp) (w obu drzewach źródeł Pascala, pod `#ifdef TELEM_NVENC_ENABLE_ROUTE_CULL`):
- W funkcji [`MapIndicator::BuildRouteGeometry`](file:///C:/_DEV/SportCamHUD/src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp#L315-L348) (wykonywanej jednokrotnie przy załadowaniu trasy, koszt `0.00 ms` podczas renderowania klatek) wyznaczana jest maska wierzchołków otoczki wypukłej 2D (`m_route_hull_mask`) zbioru punktów trasy `m_route_pts` (algorytm łańcucha monotonicznego Andrew).
- Z własności funkcji podpierającej zbioru wypukłego wynika, że dla dowolnego kąta obrotu mapy $\theta \in [0^\circ, 360^\circ)$ skrajne punkty $(\min X', \max X', \min Y', \max Y')$ obróconej trasy zawsze należą do wierzchołków jej otoczki wypukłej 2D.
- W funkcji [`MapIndicator::UpdateRouteCullGeometry`](file:///C:/_DEV/SportCamHUD/src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp#L405-L418) zachowywane są segmenty leżące w oknie widoczności `[x0, x1] x [y0, y1]` oraz segmenty incydentne z wierzchołkami otoczki wypukłej (`m_route_hull_mask[i] || m_route_hull_mask[i + 1]`), w oryginalnej kolejności wierzchołków i z oryginalnymi połączeniami `D2D1_LINE_JOIN_ROUND` / `D2D1_CAP_STYLE_ROUND`.
- Dzięki temu obrócony i poszerzony prostokąt otaczający (`GetWidenedBounds`) obiektu `m_pRouteCullGeom` wewnątrz `ID2D1CommandList` jest **w 100% bitowo identyczny** z pełną geometrią `m_pRouteGeometry` przy każdym kącie obrotu i w każdym punkcie trasy, przy jednoczesnym odrzuceniu niewidocznych segmentów wewnętrznych.

### 3.3. Wyniki weryfikacji pikselowej (7 przypadków punktowych + 115 klatek w ruchu i obrocie)
Ponownie uruchomiono pełne testy porównujące surowe bufory BGRA przed enkoderem pomiędzy oryginalną `telem_nvenc_p400.dll` a finalną `telem_nvenc_p400_cull.dll` (`sha256=ca63aa12...`):
1. **Test 7 przypadków kanonicznych ([`Raporty/NVIDIA_P400/pixel_parity_p16/pixel_parity_results_p16.json`](file:///C:/_DEV/SportCamHUD/Raporty/NVIDIA_P400/pixel_parity_p16/pixel_parity_results_p16.json)):**
   - `[CONTROL]` (`TELEM_NV_MAP_ROUTE_CULL=0`): `max_diff = 0`, `diff_pixels = 0`
   - `start_route` (klatka 50): `max_diff = 0`, `diff_pixels_full = 0`, `diff_pixels_map = 0`, `MAE = 0.0`
   - `straight_3000` (klatka 3000): `max_diff = 0`, `diff_pixels_full = 0`, `diff_pixels_map = 0`, `MAE = 0.0`
   - `turn_sharp_20000` (klatka 20000): `max_diff = 0`, `diff_pixels_full = 0`, `diff_pixels_map = 0`, `MAE = 0.0`
   - `turn_exit_20150` (klatka 20150): `max_diff = 0`, `diff_pixels_full = 0`, `diff_pixels_map = 0`, `MAE = 0.0`
   - `mid_route_30000` (klatka 30000): `max_diff = 0`, `diff_pixels_full = 0`, `diff_pixels_map = 0`, `MAE = 0.0`
   - `late_route_40000` (klatka 40000): `max_diff = 0`, `diff_pixels_full = 0`, `diff_pixels_map = 0`, `MAE = 0.0`
   - `end_route_40300` (klatka 40300): `max_diff = 0`, `diff_pixels_full = 0`, `diff_pixels_map = 0`, `MAE = 0.0`
2. **Test 115 klatek w ruchu ciągłym i obrocie 0°–360° ([`Raporty/NVIDIA_P400/pixel_parity_p16/motion_parity_results_p16.json`](file:///C:/_DEV/SportCamHUD/Raporty/NVIDIA_P400/pixel_parity_p16/motion_parity_results_p16.json)):**
   - **Faza 1 (49 klatek pośrednich `0..5575`):** `diff_pixels_outside_map = 0`, `diff_pixels_map = 0`, `max_diff = 0`, `MAE = 0.00000` we wszystkich **49 / 49 klatkach**.
   - **Faza 2 (66 kroków po całej trasie 1947 punktów GPS `0..1946`, `10 REBUILD` + `56 REUSE_HIT`):** `diff_pixels_outside_map = 0`, `diff_pixels_map = 0`, `max_diff = 0`, `MAE = 0.00000` we wszystkich **66 / 66 klatkach**.
   - **Łącznie:** na **115 z 115 przetestowanych klatek** (`953 856 000` porównanych pikseli BGRA) liczba różniących się pikseli wynosi **dokładnie `0` (`0 diff`)**.

---

## 4. Weryfikacja selektora GPU i przygotowanie wdrożenia

Zweryfikowano oraz rozszerzono [`classify_nvidia_architecture()`](file:///C:/_DEV/SportCamHUD/src/runtime_paths.py#L273-L286) i [`resolve_nvidia_native_dll_selection()`](file:///C:/_DEV/SportCamHUD/src/runtime_paths.py#L289-L343) w [`src/runtime_paths.py`](file:///C:/_DEV/SportCamHUD/src/runtime_paths.py):
1. **Rozróżnianie architektur GPU:**
   - **Pascal (Compute Capability `6.x`, np. `6.0`, `6.1`, `6.2`):** klasyfikowany jako `"pascal"` $\rightarrow$ wybiera bibliotekę Pascala (`telem_nvenc_p400.dll` lub `telem_nvenc_p400_cull.dll`).
   - **Volta (Compute Capability `7.0`, oraz nazwy `TITAN V`, `Tesla V100`, `Quadro GV100` przy braku raportowanego CC):** klasyfikowana jako `"modern"`, **nigdy nie jest przypisywana do Pascala**.
   - **Turing i nowsze (Compute Capability `7.5+`, np. `7.5`, `8.6`, `8.9`, `12.0`):** klasyfikowane jako `"modern"` $\rightarrow$ wybierają `telem_nvenc_native.dll`.
   - **Nieznane GPU (`"unknown"`):** zgłasza jawny wyjątek `NvidiaDllSelectionError` i **nigdy nie jest przypisywane do nowoczesnej DLL `telem_nvenc_native.dll`**.
2. **Przygotowany mechanizm przełączenia produkcyjnego dla Quadro P400 (Sekcja 7):**
   - W [`src/runtime_paths.py`](file:///C:/_DEV/SportCamHUD/src/runtime_paths.py#L160-L168) dodano stałą `NVIDIA_PASCAL_CULL_DLL_NAME = "telem_nvenc_p400_cull.dll"` oraz flagę wdrożeniową:
     ```python
     NVIDIA_P400_ENABLE_CULL_DEFAULT: bool = False
     ```
   - Dopóki `NVIDIA_P400_ENABLE_CULL_DEFAULT` wynosi `False` (stan obecny przed końcową akceptacją użytkownika), domyślną biblioteką pozostaje `telem_nvenc_p400.dll`.
   - Po przestawieniu `NVIDIA_P400_ENABLE_CULL_DEFAULT = True` (lub ustawieniu zmiennej środowiskowej `TELEM_NVENC_P400_CULL=1` albo `TELEM_NVENC_VARIANT=p400_cull`):
     - Dla karty **Quadro P400 / GP107** selektor wybiera `telem_nvenc_p400_cull.dll`.
     - Jeżeli plik `telem_nvenc_p400_cull.dll` byłby niedostępny na dysku, selektor **automatycznie i bezpiecznie powraca (fallback)** do `telem_nvenc_p400.dll`.
     - Pozostałe karty Pascal (np. `GTX 1080 Ti`) pozostają na `telem_nvenc_p400.dll`.
3. **Testy jednostkowe selektora ([`tests/test_nvidia_dll_selector.py`](file:///C:/_DEV/SportCamHUD/tests/test_nvidia_dll_selector.py)):**
   - Wszystkie **29 testów jednostkowych** przechodzi w 100% (`29 passed in 0.16s`).

---

## 5. Wyniki testów końcowych P1.6 pod aktywnym nadzorem

Wszystkie testy końcowe po przebudowaniu `telem_nvenc_p400_cull.dll` (`sha256=ca63aa12...`) zostały wykonane sekwencyjnie pod aktywnym nadzorem [`monitor.py`](file:///C:/_DEV/SportCamHUD/Raporty/NVIDIA_P400/monitor.py) (logowanie PID, polecenia, czasu startu, postępu klatek co 5 s, FPS, VRAM, RAM, kodu wyjścia oraz pełna walidacja `ffprobe`). Surowe dane zapisano w [`Raporty/NVIDIA_P400/benchmark_p16/benchmark_p16_summary.json`](file:///C:/_DEV/SportCamHUD/Raporty/NVIDIA_P400/benchmark_p16/benchmark_p16_summary.json).

### 5.1. Tabela wszystkich przebiegów P1.6

| Przebieg | Opis | PID | Wariant DLL | Klatki | Orientacja | `steady_fps` | `encode_fps` | `pipe_fps` | `wall_fps` | `hud_d2d_ms` | `bitstream_ms` | Szczyt VRAM | `ffprobe` (Main10 HLG + Audio) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `p16_map_s20000_A_r1` | Map ON Para 1 (A->B) | 12776 | `p400.dll` (A) | 300 | 180° | 59.35 | 52.50 | 56.40 | 41.13 | 16.63 ms | 0.16 ms | 1735 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_map_s20000_B_r1` | Map ON Para 1 (A->B) | 8236 | `p400_cull.dll` (B) | 300 | 180° | **65.69** | 59.36 | 63.10 | 46.12 | **8.88 ms** | 6.12 ms | 1707 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_map_s20000_B_r2` | Map ON Para 2 (B->A) | 48856 | `p400_cull.dll` (B) | 300 | 180° | **69.37** | 61.85 | 66.20 | 47.40 | **8.72 ms** | 5.55 ms | 1691 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_map_s20000_A_r2` | Map ON Para 2 (B->A) | 39552 | `p400.dll` (A) | 300 | 180° | 42.71 | 40.66 | 42.90 | 34.21 | 22.38 ms | 0.13 ms | 1731 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_map_s20000_A_r3` | Map ON Para 3 (A->B) | 13424 | `p400.dll` (A) | 300 | 180° | 54.93 | 47.84 | 50.20 | 38.54 | 18.94 ms | 0.15 ms | 1726 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_map_s20000_B_r3` | Map ON Para 3 (A->B) | 24284 | `p400_cull.dll` (B) | 300 | 180° | **63.91** | 58.72 | 62.20 | 45.99 | **10.34 ms** | 4.92 ms | 1684 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_nomap_s20000_A_r1` | Map OFF Kontrola | 45392 | `p400.dll` (A) | 300 | 180° | 72.81 | 65.20 | 69.60 | 51.34 | 3.87 ms | 9.67 ms | 1679 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_nomap_s20000_B_r1` | Map OFF Kontrola | 41764 | `p400_cull.dll` (B) | 300 | 180° | 69.67 | 62.49 | 66.50 | 49.69 | 4.22 ms | 10.00 ms | 1673 MB | **PASS** (`Δdur=16.7ms`) |
| `p16_rot0_s3000_B` | Orientacja 0° Kontrola | 15536 | `p400_cull.dll` (B) | 150 | **0°** | **67.97** | 60.65 | 68.70 | 42.52 | **4.78 ms** | 8.97 ms | 1673 MB | **PASS** (`rot=0`, `Δdur=16.7ms`) |

### 5.2. Podsumowanie zysku wydajności na najtrudniejszym fragmencie (`start=20000`, Map ON, średnia z 3 przeplatanych par)
- **Steady FPS:** wzrost z **`52.33 FPS`** (`DLL A`) do **`66.32 FPS`** (`DLL B`) $\rightarrow$ **`+13.99 FPS` (`+26.7%`)**.
- **Encode Phase FPS:** wzrost z **`47.00 FPS`** do **`59.98 FPS`** $\rightarrow$ **`+12.98 FPS` (`+27.6%`)**.
- **Pipeline FPS (C++):** wzrost z **`49.83 FPS`** do **`63.83 FPS`** $\rightarrow$ **`+14.00 FPS` (`+28.1%`)**.
- **Wall FPS:** wzrost z **`37.96 FPS`** do **`46.50 FPS`** $\rightarrow$ **`+8.54 FPS` (`+22.5%`)**.
- **Czas Direct2D (`hud_d2d_ms`):** redukcja z **`19.32 ms`** do **`9.31 ms`** $\rightarrow$ **`-10.01 ms` (`-51.8%`)**.
- **Szczytowy VRAM:** spadek z średnio **`1731 MB`** do **`1694 MB`** (`-37 MB` dzięki mniejszej liczbie wierzchołków teselowanych przez Direct2D).

---

## 6. Podsumowanie końcowe i gotowość do przełączenia produkcyjnego

1. **Rozbieżność P1.4 / P1.5 wyjaśniona:** udokumentowano pełną tabelę referencyjną bezpośrednio z surowych plików JSON/log.
2. **Zgodność pikselowa Golden HUD:** osiągnięto **dokładnie `0` różniących się pikseli (`max_diff = 0`, `MAE = 0.00000`)** we wszystkich **115 z 115 klatek** testowych (zarówno poza mapą, jak i wewnątrz mapy z pochyleniem 3D i obrotem).
3. **Selektor GPU:** prawidłowo rozróżnia Pascal (`CC 6.x`), Volta (`CC 7.0` $\rightarrow$ `modern`, nigdy `pascal`), Turing+ (`CC 7.5+` $\rightarrow$ `modern`) oraz blokuje nieznane karty (`unknown`).
4. **Gotowość wdrożeniowa:** mechanizm przełączenia `NVIDIA_P400_ENABLE_CULL_DEFAULT` z bezpiecznym fallbackiem do `telem_nvenc_p400.dll` jest gotowy i przetestowany; domyślne przełączenie pozostaje wyłączone (`False`) do momentu akceptacji przez użytkownika.
5. **Blokery:** **BRAK.**
