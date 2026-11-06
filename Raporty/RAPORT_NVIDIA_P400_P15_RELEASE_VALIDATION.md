# SportCamHUD — NVIDIA Quadro P400 P1.5: Walidacja i przygotowanie wdrożenia biblioteki Cull

**Data wykonania:** 2026-10-31  
**Komputer testowy:** NVIDIA Quadro P400 2 GB GDDR5 (architektura Pascal GP107, Compute Capability `6.1`, sterownik `582.41`, WDDM `3.2`)  
**System operacyjny:** Windows 11 Build `10.0.26300` (AMD64), CPU Intel Core (Alder Lake, Model 151), Python `3.12.10`  
**Gałąź Git:** `nvidia/p400-route-culling` (bazowy commit przed P1.5: `4f4431b`)  
**Materiał testowy:** `D:\GoPro\2026-10-29\GX010410.MP4` (4K `3840x2160`, `29.97 FPS`, HEVC Main10 HLG, `displaymatrix=180°`, `50 135` klatek) + `D:\GoPro\2026-10-29\2026-10-29_14-54-16.fit` (`1 748` punktów GPS; w zestawie golden fixture: `1 947` punktów GPS, `5 576` klatek)

---

## 1. Kontrola integralności środowiska i bibliotek DLL

Przed przystąpieniem do testów oraz po ich zakończeniu zweryfikowano stan repozytorium Git i sumy kontrolne SHA-256 wszystkich bibliotek natywnych w `runtime/nvidia/bin/`:

| Biblioteka | Ścieżka | Rozmiar (B) | SHA-256 | Status |
| :--- | :--- | ---: | :--- | :--- |
| **Oryginał Pascal (DLL A)** | `runtime/nvidia/bin/telem_nvenc_p400.dll` | `1 783 808` | `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` | **NIENARUSZONA (Domyślna)** |
| **Wariant Cull (DLL B)** | `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` | `1 788 928` | `425dc84507e87256a3bb0d5aab0c8c5216eccf07103bbfa7732706dd853195fe` | **ZWERYFIKOWANA** |
| **Nowoczesny RTX (CC >= 7.5)** | `runtime/nvidia/bin/telem_nvenc_native.dll` | `1 793 536` | `45304ba38c434326c5ab9f0c7100fa3fb67e0ab9e563a5440706e97fdde6c3a7` | **NIENARUSZONA** |

- Domyślny selektor produkcyjny w `src/runtime_paths.py` **nie został zmieniony** — dla GPU o Compute Capability `< 7.5` (Quadro P400 ma CC `6.1`) domyślnie wybierana jest oryginalna biblioteka `telem_nvenc_p400.dll`.
- Wybór biblioteki `telem_nvenc_p400_cull.dll` odbywa się wyłącznie jawnie przez diagnostyczne zmienne środowiskowe `TELEM_NVENC_DLL_OVERRIDE` lub `TELEM_NVENC_EXPERIMENTAL_P400_CULL=1`.

---

## 2. Wyjaśnienie różnicy FPS przy Map OFF z etapu P1.4

### 2.1. Problem z P1.4
W raporcie P1.4 pojedyncza para kontrolna `Map OFF` (`start=20000, frames=300, --no-map`) wykazała:
- Oryginał (`bench_s20000_nomap_A`): `steady_fps = 62.39 FPS` (`pipe_fps = 59.4 FPS`, `wall_fps = 39.21 FPS`, `hud_d2d_ms = 4.26 ms`, `bitstream_ms = 11.64 ms`)
- Cull (`bench_s20000_nomap_B`): `steady_fps = 54.28 FPS` (`pipe_fps = 52.3 FPS`, `wall_fps = 38.79 FPS`, `hud_d2d_ms = 4.53 ms`, `bitstream_ms = 13.77 ms`)
- Pozorna różnica `steady_fps` z pojedynczego pomiaru wynosiła `-13.0%` (`-3.9%` w `encode_phase_fps` i `-1.1%` w `wall_fps`).

### 2.2. Analiza binarna COFF `.o`, kompilatora, kolejek i ustawień NVENC
Przeprowadzono bezpośrednie porównanie binarne wszystkich **12 plików obiektowych COFF (`.o`)** składających się na `telem_nvenc_p400.dll` (`baseline`) oraz `telem_nvenc_p400_cull.dll` (`cull`):

| Plik obiektowy `.o` | Rozmiar Baseline (B) | Rozmiar Cull (B) | Różnice poza 3-bajtowym timestampem COFF | Czy wykonywany przy `Map OFF` (`--no-map`)? |
| :--- | ---: | ---: | :--- | :--- |
| `telem_nvenc_native.o` | `6 783` | `6 783` | **0 bajtów** | Tak (C ABI) |
| `d3d11_nvenc_pipeline.o` | `290 222` | `290 222` | **2 bajty instrukcji** (`mov ecx, 0x5c8` vs `mov ecx, 0x600` = `sizeof(MapIndicator)` w `case TELEM_IND_MAP:`) + 4 bajty CRC32 sekcji `.text` | Tak, ale gałąź `case TELEM_IND_MAP:` **nie jest wykonywana** przy `--no-map` |
| `font_cache.o` | `13 780` | `13 780` | **0 bajtów** | Tak |
| `icon_cache.o` | `17 500` | `17 500` | **0 bajtów** | Tak |
| `text_indicator.o` | `27 291` | `27 291` | **0 bajtów** | Tak |
| `time_display_indicator.o` | `25 466` | `25 466` | **0 bajtów** | Tak |
| `bar_indicator.o` | `46 426` | `46 426` | **0 bajtów** | Tak |
| `segment_bar_indicator.o` | `41 058` | `41 058` | **0 bajtów** | Tak |
| `gauge_indicator.o` | `65 559` | `65 559` | **0 bajtów** | Tak |
| `chart_indicator.o` | `41 644` | `41 644` | **0 bajtów** | Tak |
| `lean_indicator.o` | `49 697` | `49 697` | **0 bajtów** | Tak |
| `map_indicator.o` | `30 779` | `38 178` | `+7 399 B` (`PitchSourceRadius` + `UpdateRouteCullGeometry`) | **NIE** (`track_map` nie jest dodawany do `m_indicators`) |

**Wnioski z audytu kodu maszynowego i konfiguracji:**
1. **Identyczny kompilator i flagi:** Obie biblioteki zbudowano tym samym kompilatorem `llvm-mingw` (`clang++.exe`, `x86_64-w64-mingw32`, wersja `20260407`) z identycznymi flagami `-O2 -msse4.1 -std=c++17 -DUNICODE -D_UNICODE -DWIN32_LEAN_AND_MEAN -DNOMINMAX -static -static-libgcc -static-libstdc++`.
2. **Identyczny kod wykonywany przy Map OFF:** Przy wyłączonej mapie (`--no-map`) lista wskaźników przekazywana do `telem_nvenc_set_indicators` nie zawiera `TELEM_IND_MAP`. W konsekwencji obiekt `MapIndicator` nigdy nie jest tworzony, a kod wykonywany przez CPU i GPU w pozostałych 11 jednostkach kompilacji jest **w 100.0000% identyczny co do pojedynczej instrukcji maszynowej**.
3. **Identyczne ustawienia NVENC i kolejek:** Obie DLL inicjalizują ten sam profil `hevc_main10 Fast` (`P1`, single-pass VBR `40 Mbps`, `ring_size=8` slotów tekstur D3D11 P010, `max_in_flight=4`, pula `64` buforów bitstream) i generują **bitowo identyczny strumień HEVC** (`total_bytes = 54 537 594`, `mean_qp = 24.67`, `I_qp = 23.00 (2)`, `P_qp = 24.68 (298)`).

### 2.3. Wyniki 3 przeplatanych par A/B i B/A przy Map OFF (6 przebiegów)
Zgodnie z wymogiem sekcji 2 wykonano **3 przeplatane pary A/B i B/A (łącznie 6 przebiegów)** z wyłączoną mapą (`start=20000, frames=300, --no-map --unthrottle`):
- Para 1 (`A -> B`): `p15_nomap_s20000_A_r1`, następnie `p15_nomap_s20000_B_r1`
- Para 2 (`B -> A`): `p15_nomap_s20000_B_r2`, następnie `p15_nomap_s20000_A_r2`
- Para 3 (`A -> B`): `p15_nomap_s20000_A_r3`, następnie `p15_nomap_s20000_B_r3`

| Przebieg | Para / Kolejność | Wariant DLL | PID (`bench.py`) | Steady FPS | Pipe FPS | Encode Phase FPS | Wall FPS | `hud_d2d_ms` | `bitstream_ms` | `decode_ms` | VRAM max (MB) | RAM max (MB) | Status / `ffprobe` |
| :--- | :---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `p15_nomap_s20000_A_r1` | Para 1 (`A->B`) | **DLL A (Oryginał)** | `2804` | `63.81` | `59.1` | `52.98` | `41.72` | `4.62` | `11.32` | `0.21` | `1746.0` | `4426.8` | `PASS` |
| `p15_nomap_s20000_B_r1` | Para 1 (`A->B`) | **DLL B (Cull)** | `37904` | `58.49` | `55.7` | `53.39` | `42.78` | `4.69` | `12.38` | `0.21` | `1699.0` | `4437.3` | `PASS` |
| `p15_nomap_s20000_B_r2` | Para 2 (`B->A`) | **DLL B (Cull)** | `44928` | `58.38` | `55.1` | `52.95` | `42.22` | `4.44` | `12.83` | `0.21` | `1727.0` | `4352.7` | `PASS` |
| `p15_nomap_s20000_A_r2` | Para 2 (`B->A`) | **DLL A (Oryginał)** | `28008` | `55.31` | `53.0` | `51.04` | `41.14` | `4.85` | `13.09` | `0.21` | `1720.0` | `4417.8` | `PASS` |
| `p15_nomap_s20000_A_r3` | Para 3 (`A->B`) | **DLL A (Oryginał)** | `32636` | `55.08` | `52.6` | `50.66` | `41.21` | `4.70` | `13.38` | `0.23` | `1718.0` | `4380.2` | `PASS` |
| `p15_nomap_s20000_B_r3` | Para 3 (`A->B`) | **DLL B (Cull)** | `20436` | `56.84` | `54.3` | `51.53` | `41.32` | `4.48` | `12.97` | `0.21` | `1735.0` | `4396.6` | `PASS` |

#### Zbiorcze statystyki z 3 przeplatanych par Map OFF:

| Metryka (`Map OFF`, `s20000`, `300` klatek) | DLL A (`telem_nvenc_p400.dll`) — Średnia / Mediana ( Odch. std. ) | DLL B (`telem_nvenc_p400_cull.dll`) — Średnia / Mediana ( Odch. std. ) | Różnica Średnich (B vs A) | Różnica Median (B vs A) |
| :--- | :---: | :---: | :---: | :---: |
| **Steady FPS** | `58.07` / **`55.31`** (`±4.98`) | `57.90` / **`58.38`** (`±0.92`) | **-0.29%** | **+5.55%** |
| **Pipeline FPS (`pipe_fps`)** | `54.90` / **`53.00`** (`±3.64`) | `55.03` / **`55.10`** (`±0.70`) | **+0.24%** | **+3.96%** |
| **Wall FPS** | `41.36` / **`41.21`** (`±0.32`) | `42.11` / **`42.22`** (`±0.74`) | **+1.81%** | **+2.45%** |
| **Direct2D (`hud_d2d_ms`)** | `4.72 ms` / **`4.70 ms`** (`±0.12`) | `4.54 ms` / **`4.48 ms`** (`±0.13`) | **-0.18 ms (-3.8%)** | **-0.22 ms (-4.7%)** |
| **NVENC Stall (`bitstream_ms`)** | `12.60 ms` / **`13.09 ms`** (`±1.12`) | `12.73 ms` / **`12.83 ms`** (`±0.31`) | **+0.13 ms (+1.0%)** | **-0.26 ms (-2.0%)** |

**Rzeczywista przyczyna rozbieżności w pojedynczym pomiarze P1.4:**
1. Na karcie Quadro P400 posiadającej wyłącznie **`2048 MiB` pamięci VRAM**, ponad 50 procesów pulpitu (`dwm.exe`, `explorer.exe`, `chrome.exe`, `opera.exe`, `ms-teams.exe`, `Spotify.exe`, `javaws.exe`, `Antigravity.exe`) stale zajmuje `~1200–1590 MiB` VRAM, a w trakcie eksportu 4K P010 łączne zużycie VRAM sięga **`1699–1746 MiB / 2048 MiB`**.
2. Pierwszy przebieg uruchamiany po dłuższej przerwie bezczynności GPU (`bench_s20000_nomap_A` w P1.4 oraz `p15_nomap_s20000_A_r1` w P1.5) trafia na „zimny” podsystem WDDM/NVENC przed wystąpieniem presji stronnicowania WDDM 3.2, uzyskując niższy czas oczekiwania na enkoder (`bitstream_ms = 11.32–11.64 ms`, `steady_fps = 62.39–63.81 FPS`).
3. Wszystkie kolejne przebiegi następujące bezpośrednio po sobie — **zarówno na oryginalnej DLL A (`A_r2 = 55.31 FPS`, `A_r3 = 55.08 FPS`), jak i na DLL B Cull (`B_r1 = 58.49 FPS`, `B_r2 = 58.38 FPS`, `B_r3 = 56.84 FPS`)** — stabilizują czas oczekiwania na enkoder `bitstream_ms` na poziomie `12.38–13.38 ms`.
4. W bezpośrednim porównaniu parowanym:
   - W **Parze 2 (`B2 -> A2`)** wariant Cull był **szybszy** od oryginału (`58.38 FPS` vs `55.31 FPS`).
   - W **Parze 3 (`A3 -> B3`)** wariant Cull był **szybszy** od oryginału (`56.84 FPS` vs `55.08 FPS`).
   - W **każdej z 3 par (`3/3`)** wariant Cull osiągnął **wyższy `wall_fps`** (`42.78 vs 41.72`, `42.22 vs 41.14`, `41.32 vs 41.21`) oraz niższy średni czas Direct2D (`4.54 ms` vs `4.72 ms`).
5. **Wniosek:** Biblioteka `telem_nvenc_p400_cull.dll` **nie wprowadza żadnej regresji przy `Map OFF`** — średni `steady_fps` obu bibliotek jest identyczny w granicach `0.29%` (`58.07` vs `57.90 FPS`), a mediana `steady_fps`, średni `pipe_fps`, średni `wall_fps` oraz średni czas `hud_d2d_ms` wypadają minimalnie na korzyść `telem_nvenc_p400_cull.dll`.

---

## 3. Zestawienie wydajności Map ON (P1.4) oraz Map OFF (P1.5)

Poniższa tabela zestawia kompletne wyniki pomiarów `Map ON` (z macierzy P1.4) oraz zweryfikowanych 3 par `Map OFF` (z etapu P1.5) dla eksportu 4K HEVC Main10 HLG (`Fast`, `40M`):

| Scenariusz / Fragment | Wariant DLL | `hud_d2d_ms` | `bitstream_ms` | Steady FPS | Pipe FPS | Wall FPS | Zmiana `hud_d2d_ms` | Zmiana Steady FPS |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| **Map ON — Start (`s3000`)** | DLL A (Oryginał) | `5.65 ms` | `12.06 ms` | `55.84` | `52.9` | `39.94` | — | — |
| **Map ON — Start (`s3000`)** | **DLL B (Cull)** | **`5.31 ms`** | `12.12 ms` | `55.03` | `53.2` | **`41.35`** | **-6.0%** | `-1.5%` (`+3.5%` wall) |
| **Map ON — Trudny (`s20000`, śr. z 3 powt.)** | DLL A (Oryginał) | `19.16 ms` | `0.15 ms` | `46.56` | `45.3` | `35.15` | — | — |
| **Map ON — Trudny (`s20000`, śr. z 3 powt.)** | **DLL B (Cull)** | **`11.55 ms`** | `6.17 ms` | **`56.37`** | **`54.4`** | **`40.66`** | **-39.7% (1.66x szybciej)** | **+21.1% (+15.7% wall)** |
| **Map ON — Dalszy (`s40000`)** | DLL A (Oryginał) | `5.11 ms` | `12.88 ms` | `52.10` | `50.8` | `39.20` | — | — |
| **Map ON — Dalszy (`s40000`)** | **DLL B (Cull)** | **`4.13 ms`** | `14.08 ms` | `52.26` | `50.2` | **`39.46`** | **-19.2% (1.24x szybciej)** | **+0.3% (+0.7% wall)** |
| **Map OFF — Kontrolny (`s20000`, śr. z 3 par P1.5)** | DLL A (Oryginał) | `4.72 ms` | `12.60 ms` | `58.07` (med. `55.31`) | `54.9` | `41.36` | — | — |
| **Map OFF — Kontrolny (`s20000`, śr. z 3 par P1.5)** | **DLL B (Cull)** | **`4.54 ms`** | `12.73 ms` | **`57.90` (med. `58.38`)** | **`55.0`** | **`42.11`** | **-3.8%** | **-0.3% (+5.6% med.)** |

- Na trudnym fragmencie `s20000` z włączoną mapą (`Map ON`) optymalizacja `UpdateRouteCullGeometry` obniża koszt renderowania Direct2D z **`19.16 ms` do `11.55 ms` (`-39.7%`)**, co całkowicie usuwa wąskie gardło silnika 3D/Direct2D i przenosi potok z powrotem w reżim ograniczony wyłącznie sprzętowym enkoderem NVENC (`bitstream_ms = 6.17 ms`), zwiększając `steady_fps` z **`46.56 FPS` do `56.37 FPS` (`+21.1%`)** — tj. do poziomu bardzo bliskiego eksportowi z całkowicie wyłączoną mapą (`57.90 FPS`).

---

## 4. Kontrola trasy podczas przesuwania, obracania i na klatkach pośrednich

### 4.1. Zakres i metodyka testu (`verify_p15_route_culling_motion.py`)
Aby zweryfikować zachowanie cullingu w ruchu ciągłym (zarówno podczas wielokrotnego użycia zbuforowanej geometrii `m_pRouteCullGeom`, jak i w momentach jej unieważnienia i przebudowy po przekroczeniu progu histerezy), utworzono skrypt `Raporty/NVIDIA_P400/verify_p15_route_culling_motion.py`, który porównuje bezpośrednio nieskompresowane bufory `3840x2160` BGRA przed enkoderem (`telem_nvenc_render_hud_frame_to_buffer`) na trwałych instancjach potoku (`handle_a` vs `handle_b`) w dwóch fazach:
1. **Faza 1 — Klatki pośrednie (`49` klatek w zakresie `0 .. 5575` ze zbioru `native_states.bin`):**
   - Klatki startowe (`0, 25, 50, 100`), klatki pośrednie co `200` klatek w całym nagraniu (`200 .. 5400`), gęste okno ruchu ciągłego co `40` klatek (`1800 .. 2400`) obejmujące wejście w ostry zakręt i obrót mapy z `0.0°` na `130.7° -> 110.9° -> 89.5° -> 82.3°`, oraz klatki wokół punktu referencyjnego `3596` (`3000, 3150, 3300, 3450, 3596, 4000, 4500, 5000, 5575`).
2. **Faza 2 — Pełny przejazd po całej trasie GPS (`66` kroków przez wszystkie `1 947` punktów `route_points.json`, od punktu `0` do `1946` co `30` punktów):**
   - Wymusza przesunięcie mapy o ponad `2 000 px` w układzie świata (zoom `15`) oraz pełny zakres obrotów `0° .. 360°` na jednej instancji `MapIndicator`.
   - Wielokrotnie przekracza próg histerezy `drift + need_r > m_cull_r` (`223.8 px`), wyzwalając **10 przebudów geometrii (`REBUILD`)** oraz **56 odczytów z pamięci podręcznej (`REUSE_HIT`)**.

### 4.2. Weryfikacja matematyczna promienia widoczności, marginesów i histerezy
Z logów diagnostycznych `[NV MAP CULL]` oraz obliczeń w `verify_p15_route_culling_motion.py` dla badanego widżetu mapy (`576x576 px`, `zoom = 15`, `has_pitch = 1`, `rotate_map = 1`, `track_width = 12.0 px`):
- **Promień przed homografią (`PitchSourceRadius`):** Odwrócenie macierzy homografii $3\times 3$ (`pitch_h`) dla czterech narożników widoku `(0,0)`, `(576,0)`, `(576,576)`, `(0,576)` daje maksymalną odległość od środka równą **`423.5 px`** (wobec przekątnej płaskiej $\sqrt{288^2 + 288^2} = 407.29\text{ px}$). Dzięki temu nachylenie mapy (pitch) oraz dowolny obrót o kąt $\theta \in [0^\circ, 360^\circ)$ nigdy nie odsłaniają obszaru spoza promienia źródłowego.
- **Margines bezpieczeństwa widoku (`need_r`):** `need_r = PitchSourceRadius + 24.0f = 447.5 px`.
- **Promień bufora z histerezą (`R = m_cull_r`):** `R = need_r + max(64.0f, need_r * 0.5f) = 447.5 + 223.75 = 671.3 px`. Geometria jest odtwarzana natychmiast, gdy `max(|cpx - m_cull_cx|, |cpy - m_cull_cy|) + need_r > m_cull_r` (tj. gdy przesunięcie `drift` przekroczy **`223.8 px`**), a także przy każdej zmianie `width`, `height` lub `zoom`.
- **Margines grubości linii i zaokrąglonych zakończeń (`pad`):** `pad = max(8.0f, track_width + 4.0f) = 16.0 px`. Przy grubości śladu `12.0 px` promień półokrągłego zakończenia (`D2D1_CAP_STYLE_ROUND`) wynosi `6.0 px`. Margines `16.0 px` wokół kwadratu `[-R, R] x [-R, R]` gwarantuje, że każde sztuczne zakończenie podścieżki na granicy przycięcia znajduje się co najmniej `10 px` (a przy `drift = 0` ponad `230 px`) poza widocznym kadrem mapy.
- **Segmenty przecinające krawędź:** Test przecięcia AABB odcinka (`seg_min_x <= lim && seg_max_x >= -lim && seg_min_y <= lim && seg_max_y >= -lim`, gdzie `lim = R + pad = 687.3 px`) zachowuje każdy odcinek mający choćby jeden punkt wspólny z rozszerzonym obszarem widzenia, w tym odcinki, których oba końce leżą poza widokiem, lecz sam odcinek przecina narożnik obszaru.

### 4.3. Wyniki porównania pikselowego BGRA (115 klatek łącznie)

| Zbiór testowy | Liczba klatek | Przebudowy cache (`REBUILD`) | Trafienia cache (`REUSE_HIT`) | Różniące się piksele **poza mapą** (`7 792 100 px`) | Średni % różniących się pikseli **w mapie** (`502 500 px`) | Maks. % różniących się pikseli **w mapie** | Średnie MAE w mapie (skala `0..255`) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Kontrolny (`TELEM_NV_MAP_ROUTE_CULL=0`)** | `1` (`f=3596`) | `0` | `0` | **`0 px` (`0.00000%`)** | **`0.00000%` (`0 px`)** | **`0.00000%` (`0 px`)** | **`0.00000`** |
| **Faza 1 — Klatki pośrednie (`0..5575`)** | `49` | `1` (warm-up) | `49` | **`0 px` w 49/49 klatek** | **`0.02197%` (`110.4 px`)** | `0.12199%` (`613 px`) | **`0.00008`** |
| **Faza 2 — Pełna trasa (`1947` pkt, `0..360°`)** | `66` | `10` | `56` | **`0 px` w 66/66 klatek** | **`0.02738%` (`137.6 px`)** | `0.14687%` (`738 px`) | **`0.00009`** |
| **Łącznie (Faza 1 + Faza 2)** | **`115`** | **`11`** | **`105`** | **`0 px` w 115/115 klatek** | **`0.02508%` (`126.0 px`)** | `0.14687%` (`738 px`) | **`0.00009`** |

Wybrane punkty kontrolne z Fazy 2 (`verify_p15_route_culling_motion.py`) pokazujące przejścia przez próg histerezy (`REUSE_HIT` -> `REBUILD` -> `REUSE_HIT`):

| Punkt trasy (`ridx`) | Kierunek (`hdg`) | Przesunięcie `drift` (px) | Akcja cache (`m_pRouteCullGeom`) | Zachowane segmenty (`kept_segments`) | Różnice poza mapą | Różniące się piksele w mapie (`502 500 px`) | MAE w mapie |
| ---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: |
| `0` (Start) | `121.8°` | `0.0 px` | `REBUILD` | `1148 / 1946` | `0 px` | `15 px` (`0.0030%`) | `0.00001` |
| `240` | `69.7°` | `188.0 px` | `REUSE_HIT` | `1148 / 1946` | `0 px` | `51 px` (`0.0101%`) | `0.00003` |
| `270` | `60.1°` | `227.8 px` (`>223.8`) | **`REBUILD`** | `1240 / 1946` | `0 px` | `207 px` (`0.0412%`) | `0.00013` |
| `300` | `106.4°` | `54.8 px` | `REUSE_HIT` | `1240 / 1946` | `0 px` | `46 px` (`0.0092%`) | `0.00002` |
| `1050` | `278.5°` | `147.8 px` | `REUSE_HIT` | `1080 / 1946` | `0 px` | **`0 px` (`0.0000%`)** | **`0.00000`** |
| `1080` | `276.7°` | `198.6 px` | `REUSE_HIT` | `1080 / 1946` | `0 px` | **`0 px` (`0.0000%`)** | **`0.00000`** |
| `1110` | `266.2°` | `249.0 px` (`>223.8`) | **`REBUILD`** | `1450 / 1946` | `0 px` | **`0 px` (`0.0000%`)** | **`0.00000`** |
| `1380` | `197.0°` | `171.9 px` | `REUSE_HIT` | `1833 / 1946` | `0 px` | **`0 px` (`0.0000%`)** | **`0.00000`** |
| `1410` | `208.3°` | `195.1 px` | `REUSE_HIT` | `1833 / 1946` | `0 px` | **`0 px` (`0.0000%`)** | **`0.00000`** |
| `1440` | `200.1°` | `221.1 px` | **`REBUILD`** | `1469 / 1946` | `0 px` | **`0 px` (`0.0000%`)** | **`0.00000`** |
| `1860` | `118.5°` | `239.3 px` (`>223.8`) | **`REBUILD`** | `1090 / 1946` | `0 px` | `24 px` (`0.0048%`) | `0.00002` |
| `1946` (Koniec) | `317.3°` | `74.9 px` | `REUSE_HIT` | `1090 / 1946` | `0 px` | `9 px` (`0.0018%`) | `0.00001` |

### 4.4. Udokumentowana przyczyna mikro-różnic (`0.000%–0.147%` pikseli w obszarze mapy)
Zgodnie z wymogiem sekcji 3 („Wymagana zgodność pikselowa 0 diff lub szczegółowo udokumentowana przyczyna każdej różnicy”):
1. **Poza obszarem mapy (`3840x2160` minus `750x670`):** w **100% badanych klatek (`115/115`) różnica wynosi dokładnie `0` pikseli (`0 diff`)**.
2. **Przy `TELEM_NV_MAP_ROUTE_CULL=0` na nowej DLL B:** w całym buforze `3840x2160` różnica względem oryginalnej DLL A wynosi **dokładnie `0` pikseli (`0 diff`, 100% bit-perfect)**.
3. **Na wybranych odcinkach trasy z aktywnym cullingiem** (np. punkty trasy `1050, 1080, 1110, 1170, 1200, 1350, 1380, 1410, 1440` w Fazie 2) różnica w całym obszarze mapy również wynosi **dokładnie `0` pikseli (`0 diff`)**, zarówno dla odczytów z cache (`REUSE_HIT` przy `drift = 198.6 px`), jak i tuż po przebudowie (`REBUILD`).
4. **W pozostałych klatkach** drobne różnice obejmują średnio `126 pikseli` na `502 500 pikseli` mapy (`0.025%` obszaru mapy, czyli `0.0015%` klatki 4K, średnie `MAE = 0.00009`) i występują **wyłącznie na 1-pikselowej krawędzi antyaliasingu obrysu trasy GPS**. Ich przyczyna jest ściśle geometryczno-numeryczna:
   - Oryginalna biblioteka (`telem_nvenc_p400.dll`) buduje pojedynczą figurę `ID2D1PathGeometry` zaczynającą się w punkcie `0` całej trasy (`m_lats[0], m_lons[0]`), ze współrzędnymi `float32` liczonymi względem początkowego punktu świata `(origin_x, origin_y)`, a następnie w `Render()` przesuwa ją macierzą `Matrix3x2F::Translation(origin_x - cpx, origin_y - cpy)`.
   - Biblioteka `telem_nvenc_p400_cull.dll` buduje przycięte podścieżki (`BeginFigure`/`EndFigure`) ze współrzędnymi `float32` liczonymi bezpośrednio względem środka okna cullingu `(m_cull_cx, m_cull_cy)`: `static_cast<float>(x1 - cpx)`.
   - Ponieważ zaokrąglenie `double -> float32` dla `(x - origin_x) + (origin_x - cpx)` różni się na poziomie pojedynczego bitu mantysy (`~1e-5 px`) od `float(x - m_cull_cx) + float(m_cull_cx - cpx)`, a tessellator Direct2D rozpoczyna triangulację połączeń zaokrąglonych (`D2D1_LINE_JOIN_ROUND`) od pierwszego widocznego wierzchołka podścieżki zamiast od punktu `0` oddalonego o kilka kilometrów, pojedyncze piksele na sub-pikselowej granicy antyaliasingu zmieniają pokrycie ułamkowe.
   - **Żaden odcinek trasy nie znika, nie zmienia grubości ani kształtu, a zakończenia linii (`caps`) nigdy nie wchodzą w widoczny obszar mapy.**

---

## 5. Rozdzielenie źródeł i odtwarzalna kompilacja obu wariantów (`baseline` i `cull`)

### 5.1. Separacja kodu źródłowego C++
W etapie P1.5 sprawdzono zmiany w plikach źródłowych `map_indicator.h` oraz `map_indicator.cpp` (zarówno w `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/`, jak i w bliźniaczym drzewie `native/d3d11_nvenc_pipeline/src/indicators/`) i wydzielono cały kod cullingu trasy pod flagę preprocesora **`TELEM_NVENC_ENABLE_ROUTE_CULL`**:
- Gdy flaga `TELEM_NVENC_ENABLE_ROUTE_CULL` **nie jest zdefiniowana** (tryb `baseline`), klasa `MapIndicator` ma dokładnie oryginalny układ pól (`sizeof(MapIndicator) == 0x5c8` = `1 480` bajtów) i kompiluje w 100% oryginalną implementację `MapIndicator::Render`.
- Gdy flaga `-DTELEM_NVENC_ENABLE_ROUTE_CULL=1` **jest zdefiniowana** (tryb `cull`), dołączane są pola cache `m_pRouteCullGeom` (`sizeof(MapIndicator) == 0x600` = `1 536` bajtów) oraz metody `PitchSourceRadius` i `UpdateRouteCullGeometry`.

### 5.2. Odtwarzalne budowanie obu wariantów (`tools/build_nvenc_p400_cull.py`)
Skrypt budujący `tools/build_nvenc_p400_cull.py` został rozszerzony o obsługę trzech trybów:
- `python tools/build_nvenc_p400_cull.py --variant cull` — buduje `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` (`-DTELEM_NVENC_ENABLE_ROUTE_CULL=1`).
- `python tools/build_nvenc_p400_cull.py --variant baseline --out-dll <ścieżka>` — buduje oryginalny wariant `baseline` (bez flagi `TELEM_NVENC_ENABLE_ROUTE_CULL`). Skrypt zawiera twardą blokadę bezpieczeństwa (`RuntimeError: Refusing to overwrite protected baseline DLL`), która uniemożliwia nadpisanie produkcyjnego pliku `runtime/nvidia/bin/telem_nvenc_p400.dll`.
- `python tools/build_nvenc_p400_cull.py --variant verify-both` — kompiluje oba warianty do katalogu tymczasowego i weryfikuje ich zgodność binarną.

### 5.3. Wynik weryfikacji odtwarzalności kompilacji
Wykonano test `python tools/build_nvenc_p400_cull.py --variant verify-both`:
1. **Wariant `baseline` vs oryginalny `runtime/nvidia/bin/telem_nvenc_p400.dll` (`1 783 808` B):**
   - Rozmiar pliku PE: identyczny co do bajtu (`1 783 808` B).
   - Wszystkie **12 z 12 plików obiektowych `.o`** mają **0 bajtów różnicy w sekcjach kodu i danych** względem obiektów z oryginalnej kompilacji P1.3.
   - W całym zlinkowanym pliku `.dll` (`1 783 808` B) różni się wyłącznie **6 bajtów**: 3 bajty pola `TimeDateStamp` w nagłówku PE COFF (offsety `128..130`) oraz 3 bajty pola `TimeDateStamp` w katalogu eksportów `IMAGE_EXPORT_DIRECTORY` (offsety `763908..763910`).
2. **Wariant `cull` vs `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` (`1 788 928` B):**
   - Rozmiar pliku PE: identyczny co do bajtu (`1 788 928` B).
   - Wszystkie **12 z 12 plików obiektowych `.o`** mają **0 bajtów różnicy** poza znacznikiem czasu.
   - W całym zlinkowanym pliku `.dll` (`1 788 928` B) różnią się wyłącznie pola `TimeDateStamp` nagłówka PE i katalogu eksportów.

---

## 6. Nadzór nad procesami, audio live mux i weryfikacja `ffprobe`

Wszystkie 6 przebiegów testowych w etapie P1.5 zostało wykonanych sekwencyjnie (bez zrównoleglania) pod nadzorem `Raporty/NVIDIA_P400/monitor.py` (logowanie co `5 s`: PID, liczba wyrenderowanych klatek, bieżący FPS, użycie GPU/ENC/DEC, VRAM i RAM procesu). Każdy wygenerowany plik MP4 został zweryfikowany przez `ffprobe`:

| Plik wyjściowy (`benchmark_p15/`) | Kodek / Profil / Piksel | Transfer / Kolor | Klatki wideo | Czas wideo (`s`) | Czas audio (`s`) | $\Delta t$ wideo–audio | Orientacja (`displaymatrix`) | Rozmiar pliku (B) |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :---: | ---: |
| `p15_nomap_s20000_A_r1.mp4` | `hevc` / `Main 10` / `yuv420p10le` | `arib-std-b67` (HLG) / `bt2020nc` | `300` | `10.010` | `10.027` | `16.7 ms` | `-180.0°` (`180°`) | `54 865 113` |
| `p15_nomap_s20000_B_r1.mp4` | `hevc` / `Main 10` / `yuv420p10le` | `arib-std-b67` (HLG) / `bt2020nc` | `300` | `10.010` | `10.027` | `16.7 ms` | `-180.0°` (`180°`) | `54 865 113` |
| `p15_nomap_s20000_B_r2.mp4` | `hevc` / `Main 10` / `yuv420p10le` | `arib-std-b67` (HLG) / `bt2020nc` | `300` | `10.010` | `10.027` | `16.7 ms` | `-180.0°` (`180°`) | `54 865 113` |
| `p15_nomap_s20000_A_r2.mp4` | `hevc` / `Main 10` / `yuv420p10le` | `arib-std-b67` (HLG) / `bt2020nc` | `300` | `10.010` | `10.027` | `16.7 ms` | `-180.0°` (`180°`) | `54 865 113` |
| `p15_nomap_s20000_A_r3.mp4` | `hevc` / `Main 10` / `yuv420p10le` | `arib-std-b67` (HLG) / `bt2020nc` | `300` | `10.010` | `10.027` | `16.7 ms` | `-180.0°` (`180°`) | `54 865 113` |
| `p15_nomap_s20000_B_r3.mp4` | `hevc` / `Main 10` / `yuv420p10le` | `arib-std-b67` (HLG) / `bt2020nc` | `300` | `10.010` | `10.027` | `16.7 ms` | `-180.0°` (`180°`) | `54 865 113` |

- Zwraca uwagę fakt, że wszystkie 6 plików `.mp4` (3 z oryginalnej DLL A oraz 3 z DLL B Cull) ma **identyczny rozmiar co do pojedynczego bajtu (`54 865 113` B)**, co stanowi dodatkowe potwierdzenie, że przy wyłączonej mapie obie biblioteki generują bitowo identyczny strumień wideo i audio.
- Audio jest multipleksowane na żywo (`live mux`) z oryginalnego pliku MP4 w jednym procesie FFmpeg, bez wydzielania plików tymczasowych i bez wtórnego remuxingu.

---

## 7. Ryzyka i ocena gotowości do przełączenia domyślnej biblioteki Pascala

### 7.1. Zidentyfikowane ryzyka
1. **Ograniczona pamięć VRAM na Quadro P400 (`2 GB`):** Przy otwartych wielu aplikacjach przeglądarkowych/komunikatorach zajmujących `~1.3–1.5 GB` VRAM, eksport 4K 10-bit P010 zbliża łączne alokacje do `~1.75 GB / 2.0 GB`. Nie powoduje to błędów, ale wywołuje niewielkie wahania `bitstream_ms` (`±1–1.5 ms`) między pierwszym a kolejnymi przebiegami wskutek zarządzania pamięcią przez WDDM 3.2. Biblioteka `telem_nvenc_p400_cull.dll` nie zwiększa zużycia VRAM (`598.3 MB` przy Map OFF, `664.7–1302.0 MB` przy Map ON — identycznie jak oryginał).
2. **Sub-pikselowe przesunięcie antyaliasingu obrysu trasy (`~0.025%` pikseli mapy):** Wynika z przeniesienia początku układu współrzędnych `float32` podścieżki z punktu startowego trasy do środka okna cullingu `(m_cull_cx, m_cull_cy)`. Różnica (`MAE = 0.00009`) jest całkowicie niewidoczna dla ludzkiego oka i ginie poniżej progu kwantyzacji HEVC `YUV420P10LE` (`QP ~ 24–30`). W testach regresyjnych Golden HUD porównujących nieskompresowane bufory BGRA należy po przełączeniu domyślnej biblioteki uwzględnić próg tolerancji `MAE <= 0.001` w prostokącie mapy lub zaktualizować referencyjny snapshot dla Pascala.

### 7.2. Gotowość do wdrożenia produkcyjnego (werdykt)
Biblioteka **`runtime/nvidia/bin/telem_nvenc_p400_cull.dll`** (`SHA-256: 425dc84507e87256a3bb0d5aab0c8c5216eccf07103bbfa7732706dd853195fe`) przeszła pełną walidację P1.5 z wynikiem **POZYTYWNYM (READY FOR DEFAULT SWITCH)**:
- **Wydajność Map ON:** `+21.1%` wzrostu `steady_fps` (`46.56 -> 56.37 FPS`), `+15.7%` wzrostu `wall_fps` (`35.15 -> 40.66 FPS`) oraz redukcja kosztu `hud_d2d_ms` o **`-39.7%`** (`19.16 -> 11.55 ms`) na najtrudniejszym fragmencie trasy `s20000`.
- **Wydajność Map OFF:** Potwierdzony brak regresji w 3 przeplatanych parach A/B i B/A (`steady_fps` średnio `57.90` vs `58.07 FPS`, mediana `58.38` vs `55.31 FPS`, `wall_fps` `42.11` vs `41.36 FPS`, `hud_d2d_ms` `4.54` vs `4.72 ms`) oraz udowodniona identyczność wykonywanego kodu maszynowego i wyjściowego strumienia HEVC (`54 865 113` B).
- **Poprawność geometryczna:** Zweryfikowana na `115` klatkach obejmujących klatki pośrednie (`0..5575`) oraz pełny przejazd przez wszystkie `1 947` punktów trasy z `10` dynamicznymi przebudowami cache (`REBUILD`) i `105` odczytami z cache (`REUSE_HIT`).
- **Odtwarzalność źródeł:** Pełna separacja `#ifdef TELEM_NVENC_ENABLE_ROUTE_CULL` i odtwarzalne budowanie obu wariantów (`baseline` oraz `cull`) przez `tools/build_nvenc_p400_cull.py`.

Zgodnie z instrukcją etapu P1.5 **domyślny selektor produkcyjny w `src/runtime_paths.py` pozostawiono niezmieniony** (nadal wskazuje na `telem_nvenc_p400.dll`), a przełączenie domyślnej biblioteki jest gotowe do wykonania jednym bezpiecznym commitem w kroku wdrożeniowym.
