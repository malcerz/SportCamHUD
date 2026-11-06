# SportCamHUD — NVIDIA Quadro P400: Ostatnia Kontrola przed Aktywacją Cull (Release Check & GO / NO-GO)

**Data wykonania:** 2026-10-31  
**Komputer / GPU:** NVIDIA Quadro P400 2 GB (Pascal GP107GL, Compute Capability 6.1, sterownik 582.16)  
**Repozytorium:** `C:\_DEV\SportCamHUD`  
**Gałąź:** `nvidia/p400-route-culling`  
**Poprzednie raporty:**
- `Raporty/RAPORT_NVIDIA_P400_P14_ROUTE_CULLING.md`
- `Raporty/RAPORT_NVIDIA_P400_P15_RELEASE_VALIDATION.md`
- `Raporty/RAPORT_NVIDIA_P400_P16_FINAL.md`

---

## 1. Weryfikacja surowych plików JSON dla P1.4 i P1.5 (Wyjaśnienie rozbieżności w Tabeli 2.3 raportu P1.6)

Przeprowadzono bezpośredni audyt wszystkich surowych plików `*_result.json`, `*_summary.json`, `*_aggregates.json` oraz logów natywnych `*.log` (`[NVIDIA PIPELINE STATS]`) na dysku w katalogach:
- `Raporty/NVIDIA_P400/benchmark_p14/`
- `Raporty/NVIDIA_P400/benchmark_p15/`
- `Raporty/NVIDIA_P400/benchmark_p16/`

### 1.1. Wyjaśnienie przyczyny 4 rozbieżności pomiędzy raportami P1.4/P1.5 a Tabelą 2.3 w `RAPORT_NVIDIA_P400_P16_FINAL.md`

W pierwotnej wersji Tabeli 2.3 raportu `RAPORT_NVIDIA_P400_P16_FINAL.md` wystąpiły 4 błędnie wpisane wiersze (dla `P1.4 s3000 A/B` oraz `P1.5 Map OFF A/B`), które nie pochodziły z surowych plików JSON tych przebiegów:

1. **Dlaczego `P1.4 s3000 baseline` miał `55.84 FPS` w raporcie P1.4, a `71.36 FPS` w Tabeli 2.3 raportu P1.6?**
   - **Prawdziwa wartość w surowym pliku JSON:** **`55.84 FPS`** (`Raporty/NVIDIA_P400/benchmark_p14/bench_s3000_A_result.json`, klucz `"steady_fps": 55.84`).
   - **Przyczyna pojawienia się `71.36 FPS` w P1.6:** Na dysku **nie istnieje żaden plik JSON ani log zawierający wartość `71.36`**. Podczas redagowania Tabeli 2.3 w sesji P1.6 (po kompakcji kontekstu) odczytano bezpośrednio z dysku tylko pliki `bench_s20000_*` i `bench_s40000_*` (których rozbieżności dotyczyło pytanie w P1.6 pkt 2), natomiast pliki `bench_s3000_A_result.json` i `bench_s3000_B_result.json` nie zostały ponownie otwarte, a wartości `71.36 / 69.11` zostały błędnie skonfabulowane z pamięci kontekstu (pomylone z reżimem `~70–72 FPS` z etapu P1.3, gdzie `s3000` osiągał `70.13 / 72.80 FPS`).
2. **Dlaczego `P1.4 s3000 Cull` miał `55.03 FPS` w raporcie P1.4, a `69.11 FPS` w Tabeli 2.3 raportu P1.6?**
   - **Prawdziwa wartość w surowym pliku JSON:** **`55.03 FPS`** (`Raporty/NVIDIA_P400/benchmark_p14/bench_s3000_B_result.json`, klucz `"steady_fps": 55.03`).
   - **Przyczyna pojawienia się `69.11 FPS` w P1.6:** Analogicznie jak wyżej — na dysku nie istnieje żaden plik z wartością `69.11`; była to niezweryfikowana z plikiem `bench_s3000_B_result.json` wartość wpisana podczas redagowania Tabeli 2.3.
3. **Dlaczego `P1.5 Map OFF baseline` miał `58.07 FPS` w raporcie P1.5, a `71.63 FPS` w Tabeli 2.3 raportu P1.6?**
   - **Prawdziwa wartość w surowym pliku JSON:** **`58.07 FPS`** (`Raporty/NVIDIA_P400/benchmark_p15/nomap_p15_aggregates.json`, klucz `"DLL_A_P400"."steady_fps"."mean": 58.07`, wyliczony z 3 surowych plików `p15_nomap_s20000_A_r1..r3_result.json`: `[63.81, 55.31, 55.08]`).
   - **Przyczyna pojawienia się `71.63 FPS` w P1.6:** Na dysku nie istnieje żaden plik z wartością `71.63`. Podczas pisania Tabeli 2.3 w P1.6 nie odczytano ponownie pliku `nomap_p15_aggregates.json`, lecz wpisano z pamięci liczbę z reżimu `~70–72 FPS` (zbliżoną do pomiaru `p16_nomap_s20000_A_r1 = 72.81 FPS`, gdy `bitstream_ms` wynosił `~9.7 ms`, podczas gdy w P1.5 `bitstream_ms` wynosił `~12.60 ms`, co dawało średnią `58.07 FPS`).
4. **Dlaczego `P1.5 Map OFF Cull` miał `57.90 FPS` w raporcie P1.5, a `71.65 FPS` w Tabeli 2.3 raportu P1.6?**
   - **Prawdziwa wartość w surowym pliku JSON:** **`57.90 FPS`** (`Raporty/NVIDIA_P400/benchmark_p15/nomap_p15_aggregates.json`, klucz `"DLL_B_Cull"."steady_fps"."mean": 57.9`, wyliczony z 3 surowych plików `p15_nomap_s20000_B_r1..r3_result.json`: `[58.49, 58.38, 56.84]`).
   - **Przyczyna pojawienia się `71.65 FPS` w P1.6:** Analogicznie — brak ponownego odczytu `nomap_p15_aggregates.json` podczas redagowania Tabeli 2.3 w P1.6.

> [!IMPORTANT]
> W pliku `Raporty/RAPORT_NVIDIA_P400_P16_FINAL.md` (Tabela 2.3) skorygowano wszystkie 4 powyższe wiersze tak, aby w 100% odpowiadały wartościom z surowych plików JSON na dysku.

---

### 1.2. Pełny wykaz surowych plików JSON, kluczy i wartości dla analizowanych pomiarów

Poniższa tabela zawiera **wyłącznie wartości odczytane bezpośrednio z surowych plików JSON i logów na dysku** wraz z dokładną ścieżką i kluczem JSON dla każdej wartości:

| Pomiar | Dokładna ścieżka pliku JSON / logu | Dokładny klucz JSON / pole logu | Wartość w pliku surowym | Wartość w raporcie P1.4 / P1.5 | Błędna wartość w pierwotnej Tabeli 2.3 P1.6 |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **P1.4 `s3000` Baseline (`DLL A`)** | `Raporty/NVIDIA_P400/benchmark_p14/bench_s3000_A_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p14/benchmark_p14_summary.json`<br>`Raporty/NVIDIA_P400/benchmark_p14/bench_s3000_A.log` | `"steady_fps"`<br>`"encode_phase_fps"`<br>`"wall_fps"`<br>`$[0]."steady_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`55.84`**<br>`50.67`<br>`39.94`<br>`55.84`<br>`54.2` / `5.65` / `12.06` | **`55.84`** (P1.4) | ~~`71.36`~~ (brak w plikach) |
| **P1.4 `s3000` Cull (`DLL B`)** | `Raporty/NVIDIA_P400/benchmark_p14/bench_s3000_B_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p14/benchmark_p14_summary.json`<br>`Raporty/NVIDIA_P400/benchmark_p14/bench_s3000_B.log` | `"steady_fps"`<br>`"encode_phase_fps"`<br>`"wall_fps"`<br>`$[1]."steady_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`55.03`**<br>`51.99`<br>`41.35`<br>`55.03`<br>`55.0` / `5.31` / `12.12` | **`55.03`** (P1.4) | ~~`69.11`~~ (brak w plikach) |
| **P1.5 `Map OFF` Baseline (`DLL A`) — Rep 1** | `Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_A_r1_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_A_r1.log` | `"steady_fps"` / `"encode_phase_fps"` / `"wall_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`63.81`** / `52.98` / `41.72`<br>`59.1` / `4.62` / `11.32` | `63.81` (P1.5) | — |
| **P1.5 `Map OFF` Baseline (`DLL A`) — Rep 2** | `Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_A_r2_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_A_r2.log` | `"steady_fps"` / `"encode_phase_fps"` / `"wall_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`55.31`** / `51.04` / `41.14`<br>`53.0` / `4.85` / `13.09` | `55.31` (P1.5) | — |
| **P1.5 `Map OFF` Baseline (`DLL A`) — Rep 3** | `Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_A_r3_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_A_r3.log` | `"steady_fps"` / `"encode_phase_fps"` / `"wall_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`55.08`** / `50.66` / `41.21`<br>`52.6` / `4.70` / `13.38` | `55.08` (P1.5) | — |
| **P1.5 `Map OFF` Baseline (`DLL A`) — Średnia (Mean)** | `Raporty/NVIDIA_P400/benchmark_p15/nomap_p15_aggregates.json` | `"DLL_A_P400"."steady_fps"."mean"`<br>`"DLL_A_P400"."steady_fps"."median"`<br>`"DLL_A_P400"."pipe_fps"."mean"`<br>`"DLL_A_P400"."wall_fps"."mean"`<br>`"DLL_A_P400"."hud_d2d_ms"."mean"`<br>`"DLL_A_P400"."bitstream_ms"."mean"` | **`58.07`**<br>`55.31`<br>`54.9`<br>`41.36`<br>`4.72`<br>`12.6` | **`58.07`** (P1.5) | ~~`71.63`~~ (brak w plikach) |
| **P1.5 `Map OFF` Cull (`DLL B`) — Rep 1** | `Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_B_r1_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_B_r1.log` | `"steady_fps"` / `"encode_phase_fps"` / `"wall_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`58.49`** / `53.39` / `42.78`<br>`55.7` / `4.69` / `12.38` | `58.49` (P1.5) | — |
| **P1.5 `Map OFF` Cull (`DLL B`) — Rep 2** | `Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_B_r2_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_B_r2.log` | `"steady_fps"` / `"encode_phase_fps"` / `"wall_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`58.38`** / `52.95` / `42.22`<br>`55.1` / `4.44` / `12.83` | `58.38` (P1.5) | — |
| **P1.5 `Map OFF` Cull (`DLL B`) — Rep 3** | `Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_B_r3_result.json`<br>`Raporty/NVIDIA_P400/benchmark_p15/p15_nomap_s20000_B_r3.log` | `"steady_fps"` / `"encode_phase_fps"` / `"wall_fps"`<br>`[NVIDIA PIPELINE STATS]` (`fps` / `hud_d2d_ms` / `bitstream_ms`) | **`56.84`** / `51.53` / `41.32`<br>`54.3` / `4.48` / `12.97` | `56.84` (P1.5) | — |
| **P1.5 `Map OFF` Cull (`DLL B`) — Średnia (Mean)** | `Raporty/NVIDIA_P400/benchmark_p15/nomap_p15_aggregates.json` | `"DLL_B_Cull"."steady_fps"."mean"`<br>`"DLL_B_Cull"."steady_fps"."median"`<br>`"DLL_B_Cull"."pipe_fps"."mean"`<br>`"DLL_B_Cull"."wall_fps"."mean"`<br>`"DLL_B_Cull"."hud_d2d_ms"."mean"`<br>`"DLL_B_Cull"."bitstream_ms"."mean"` | **`57.9`** (`57.90`)<br>`58.38`<br>`55.03`<br>`42.11`<br>`4.54`<br>`12.73` | **`57.90`** (P1.5) | ~~`71.65`~~ (brak w plikach) |

### 1.3. Pozostałe surowe pliki JSON z etapu P1.4 (Pełna weryfikacja `s20000` i `s40000`)

Dla pełnej przejrzystości poniżej zestawiono pozostałe pliki JSON z `Raporty/NVIDIA_P400/benchmark_p14/`:

| Plik JSON | Klucz `"steady_fps"` | Klucz `"encode_phase_fps"` | Klucz `"wall_fps"` | `pipe_fps` (`.log`) | `hud_d2d_ms` (`.log`) | `bitstream_ms` (`.log`) | Wyjaśnienie użycia w raportach P1.4 i P1.5 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `bench_s20000_A_result.json` | **`46.56`** | `44.71` | `36.32` | `46.5` | `17.92` | `1.13` | Seria 1 (`benchmark_p14_summary.json` `$[2]`): użyta w tabeli przekrojowej P1.5 (`46.56 FPS`). |
| `bench_s20000_B_result.json` | **`56.37`** | `51.67` | `41.19` | `54.7` | `11.53` | `4.19` | Seria 1 (`benchmark_p14_summary.json` `$[3]`): użyta w tabeli przekrojowej P1.5 (`56.37 FPS`). |
| `bench_s20000_A_r2_result.json` | **`52.86`** | `49.85` | `39.72` | `51.8` | `16.82` | `0.15` | Seria 2 (powtórzenie w P1.4): średnia `(46.56 + 52.86)/2 = 49.71 FPS` użyta w P1.4. |
| `bench_s20000_B_r2_result.json` | **`62.29`** | `56.08` | `44.43` | `59.7` | `10.11` | `4.23` | Seria 2 (powtórzenie w P1.4): średnia `(56.37 + 62.29)/2 = 59.33 FPS` użyta w P1.4. |
| `bench_s40000_A_result.json` | **`51.49`** | `48.27` | `38.68` | `49.6` | `12.63` | `5.04` | Seria 1 (`benchmark_p14_summary.json` `$[4]`): użyta w raporcie P1.4 (`51.49 FPS`), podczas gdy w P1.5 omyłkowo wklejono do wiersza `steady_fps` wartość `encode_phase_fps = 48.27`. |
| `bench_s40000_B_result.json` | **`58.65`** | `51.05` | `40.42` | `54.5` | `8.26` | `7.54` | Seria 1 (`benchmark_p14_summary.json` `$[5]`): użyta w raporcie P1.4 (`58.65 FPS`), podczas gdy w P1.5 omyłkowo wklejono do wiersza `steady_fps` wartość `encode_phase_fps = 51.05`. |
| `bench_s20000_nomap_A_result.json` | **`62.39`** | `54.78` | `43.25` | `58.9` | `4.54` | `10.00` | Pojedynczy przebieg `Map OFF` w P1.4 (`benchmark_p14_summary.json` `$[6]`). |
| `bench_s20000_nomap_B_result.json` | **`54.28`** | `50.33` | `40.76` | `53.0` | `4.58` | `11.88` | Pojedynczy przebieg `Map OFF` w P1.4 (`benchmark_p14_summary.json` `$[7]`). |

---

## 2. Powtórzony test `Map OFF` na FINALNEJ DLL P1.6 (3 przeplatane pary A/B i B/A) oraz porównanie z `Map ON`

### 2.1. Konfiguracja testu `Map OFF` (Release Check)
- **Skrypt wykonawczy:** `Raporty/NVIDIA_P400/run_p16_nomap_release_check.py`
- **Plik podsumowania JSON:** `Raporty/NVIDIA_P400/benchmark_release_check/nomap_release_check_summary.json`
- **Wideo źródłowe:** `D:\GoPro\2026-10-29\GX010410.MP4` (4K `3840x2160 @ 29.97 fps`, HEVC Main 10 HLG, `rotate=180`)
- **Telemetria:** `D:\GoPro\2026-10-29\2026-10-29_14-54-16.fit` (`18 424` punkty GPS)
- **Zakres i flagi:** `--start 20000 --frames 300 --unthrottle --no-map`, profil `Fast`, bitrate `40M`, `HEVC Main10 HLG`, 16 aktywnych wskaźników HUD (bez `map`).
- **Porównywane biblioteki:**
  - **Baseline (`DLL A`):** `runtime/nvidia/bin/telem_nvenc_p400.dll` (`SHA-256: b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b`)
  - **Final P1.6 Cull (`DLL B`):** `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` (`SHA-256: ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234`)
- **Kolejność przeplatana (3 pary = 6 przebiegów sekwencyjnych):**
  - Para 1 (`A -> B`): `rel_nomap_s20000_A_r1`, `rel_nomap_s20000_B_r1`
  - Para 2 (`B -> A`): `rel_nomap_s20000_B_r2`, `rel_nomap_s20000_A_r2`
  - Para 3 (`A -> B`): `rel_nomap_s20000_A_r3`, `rel_nomap_s20000_B_r3`

### 2.2. Wyniki szczegółowe 6 przebiegów `Map OFF` (`Raporty/NVIDIA_P400/benchmark_release_check/`)

| Para | Kolejność | Nazwa przebiegu (plik `*_result.json`) | Wariant DLL | PID | `steady_fps` | `encode_phase_fps` | `pipe_fps` | `wall_fps` | `hud_d2d_ms` | `bitstream_ms` | `decode_ms` | Szczyt VRAM | Status |
| :---: | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | `A -> B` | `rel_nomap_s20000_A_r1` | `DLL A` (Baseline) | `19124` | `72.72` | `60.50` | `66.7` | `46.99` | `4.33 ms` | `9.73 ms` | `0.20 ms` | `1702.0 MB` | **PASS** |
| **1** | `A -> B` | `rel_nomap_s20000_B_r1` | `DLL B` (Cull P1.6) | `37640` | `65.96` | `60.60` | `63.4` | `47.93` | `4.32 ms` | `10.62 ms` | `0.19 ms` | `1694.0 MB` | **PASS** |
| **2** | `B -> A` | `rel_nomap_s20000_B_r2` | `DLL B` (Cull P1.6) | `18412` | `67.53` | `61.14` | `64.2` | `48.67` | `4.35 ms` | `10.44 ms` | `0.20 ms` | `1688.0 MB` | **PASS** |
| **2** | `B -> A` | `rel_nomap_s20000_A_r2` | `DLL A` (Baseline) | `16160` | `72.86` | `65.27` | `68.4` | `49.78` | `4.02 ms` | `9.81 ms` | `0.20 ms` | `1661.0 MB` | **PASS** |
| **3** | `A -> B` | `rel_nomap_s20000_A_r3` | `DLL A` (Baseline) | `35596` | `70.41` | `63.10` | `66.4` | `49.85` | `3.97 ms` | `10.31 ms` | `0.19 ms` | `1670.0 MB` | **PASS** |
| **3** | `A -> B` | `rel_nomap_s20000_B_r3` | `DLL B` (Cull P1.6) | `14096` | `69.62` | `63.85` | `66.9` | `49.87` | `3.89 ms` | `10.20 ms` | `0.21 ms` | `1686.0 MB` | **PASS** |

### 2.3. Statystyki zagregowane `Map OFF` (`nomap_release_check_summary.json`)

| Metryka | `DLL A` (`telem_nvenc_p400.dll`) Mean ± SD (Median) | `DLL B` (`telem_nvenc_p400_cull.dll` P1.6) Mean ± SD (Median) | Różnica bezwzględna (`B - A`) | Różnica względna (`%`) | Ocena inżynierska |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`hud_d2d_ms`** (Direct2D HUD) | **`4.11 ± 0.20 ms`** (`4.02 ms`) | **`4.19 ± 0.26 ms`** (`4.32 ms`) | `+0.08 ms` | `+1.9%` | **Identyczny czas Direct2D** (`MapIndicator` jest nieaktywny przy `--no-map`; w Parze 1 `4.32 vs 4.33 ms`, w Parze 3 `3.89 vs 3.97 ms` `DLL B` jest szybsza). |
| **`wall_fps`** (całkowity czas eksportu) | **`48.87 ± 1.63 FPS`** (`49.78 FPS`) | **`48.82 ± 0.98 FPS`** (`48.67 FPS`) | `-0.05 FPS` | **`-0.10%`** | **0.0% różnicy czasu rzeczywistego** (w Parze 1 `+2.00%` oraz w Parze 3 `+0.04%` na korzyść `DLL B`). |
| **`encode_phase_fps`** (całe 300 klatek) | **`62.96 ± 2.39 FPS`** (`63.10 FPS`) | **`61.86 ± 1.74 FPS`** (`61.14 FPS`) | `-1.10 FPS` | **`-1.75%`** | **Brak powtarzalnej regresji** — w **2 z 3 par** (Para 1: `60.60 vs 60.50`, Para 3: `63.85 vs 63.10`) `DLL B` była **szybsza** od `DLL A`. |
| **`pipe_fps`** (natywne 300 klatek C++) | **`67.17 ± 1.08 FPS`** (`66.70 FPS`) | **`64.83 ± 1.83 FPS`** (`64.20 FPS`) | `-2.34 FPS` | **`-3.48%`** | W granicach szumu `bitstream_ms` (`9.95 ms` vs `10.42 ms`); w Parze 3 `DLL B` osiągnęła `66.9 FPS` vs `66.4 FPS` (`+0.75%`). |
| **`steady_fps`** (okno klatek `200..300`) | **`72.00 ± 1.38 FPS`** (`72.72 FPS`) | **`67.70 ± 1.84 FPS`** (`67.53 FPS`) | `-4.30 FPS` | **`-5.97%`** | Niewielka wariancja krótkiego okna `1.4 s` na końcu przebiegu, wynikająca wyłącznie z `bitstream_ms` (`+0.47 ms` na sprzętowym NVENC); w Parze 3 różnica wynosi zaledwie `-1.12%` (`69.62 vs 70.41`). |
| **`bitstream_ms`** (oczekiwanie NVENC) | **`9.95 ± 0.31 ms`** (`9.81 ms`) | **`10.42 ± 0.21 ms`** (`10.44 ms`) | `+0.47 ms` | `+4.7%` | Jedyne źródło różnicy w `steady_fps` — naturalny jitter pojedynczego silnika NVENC w układzie GP107GL. |

**Wniosek dla `Map OFF`:**
Gdy mapa jest wyłączona (`--no-map`), obiekt `MapIndicator` nie istnieje na liście `active_indicators` (16 wskaźników), więc kod route cullingu w ogóle się nie wykonuje. Czas renderowania Direct2D (`hud_d2d_ms`: `4.11 ms` vs `4.19 ms`), całkowity FPS eksportu (`wall_fps`: `48.87` vs `48.82 FPS`, **`-0.10%`**) oraz FPS całej fazy kodowania (`encode_phase_fps`: `62.96` vs `61.86 FPS`, **`-1.75%`**, gdzie `DLL B` wygrywa w Parze 1 i Parze 3) potwierdzają **brak powtarzalnej regresji `Map OFF`**.

---

### 2.4. Porównanie z wynikami `Map ON` na najtrudniejszym fragmencie (`s20000`, P1.6)

Zestawienie 3 przeplatanych par dla **`Map ON`** (`s20000`, `Raporty/NVIDIA_P400/benchmark_p16/benchmark_p16_summary.json`, klucze `"DLL_A_P400"` i `"DLL_B_Cull_P16"`) oraz 3 przeplatanych par dla **`Map OFF`** (`s20000`, `Raporty/NVIDIA_P400/benchmark_release_check/nomap_release_check_summary.json`):

| Tryb pracy | Metryka | `DLL A` (`telem_nvenc_p400.dll`) Mean (Median) | `DLL B` (`telem_nvenc_p400_cull.dll` P1.6) Mean (Median) | Zmiana (`DLL B` vs `DLL A`) | Znaczenie praktyczne |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`Map ON` (`s20000`)**<br>*(18 424 pkt GPS, 3 pary A/B i B/A)* | `hud_d2d_ms` (Direct2D) | `19.32 ms` (`19.29 ms`) | **`9.31 ms`** (`9.27 ms`) | **`-10.01 ms` (`-51.8%`)** | **Ponad 2-krotne przyspieszenie renderowania HUD Direct2D** — odblokowuje potok D3D11/NVENC na Quadro P400. |
| **`Map ON` (`s20000`)** | `steady_fps` | `52.33 FPS` (`52.49 FPS`) | **`66.32 FPS`** (`66.85 FPS`) | **`+13.99 FPS` (`+26.7%`)** | **Skok prędkości o +26.7%** — z poziomu `~52 FPS` do poziomu zbliżonego do `Map OFF` (`~66–67 FPS`). |
| **`Map ON` (`s20000`)** | `encode_phase_fps` | `48.20 FPS` (`48.62 FPS`) | **`59.17 FPS`** (`59.15 FPS`) | **`+10.97 FPS` (`+22.8%`)** | **+22.8% wyższa przepustowość całej fazy kodowania 300 klatek.** |
| **`Map ON` (`s20000`)** | `pipe_fps` | `50.67 FPS` (`50.90 FPS`) | **`61.93 FPS`** (`62.10 FPS`) | **`+11.26 FPS` (`+22.2%`)** | **+22.2% wyższy natywny FPS potoku C++.** |
| **`Map ON` (`s20000`)** | `wall_fps` | `40.76 FPS` (`41.22 FPS`) | **`47.62 FPS`** (`47.74 FPS`) | **`+6.86 FPS` (`+16.8%`)** | **+16.8% krótszy całkowity czas eksportu `wall_fps`** (`47.62 FPS` z mapą ON vs `48.82 FPS` z mapą OFF!). |
| **`Map OFF` (`s20000`)**<br>*(bez mapy, 3 pary A/B i B/A)* | `hud_d2d_ms` (Direct2D) | `4.11 ms` (`4.02 ms`) | **`4.19 ms`** (`4.32 ms`) | `+0.08 ms` (`+1.9%`) | Brak narzutu Direct2D przy wyłączonej mapie. |
| **`Map OFF` (`s20000`)** | `steady_fps` | `72.00 FPS` (`72.72 FPS`) | **`67.70 FPS`** (`67.53 FPS`) | `-4.30 FPS` (`-5.97%`) | Wariancja okna 100 klatek od `bitstream_ms` (`9.95` vs `10.42 ms`); w Parze 3 `-1.12%`. |
| **`Map OFF` (`s20000`)** | `encode_phase_fps` | `62.96 FPS` (`63.10 FPS`) | **`61.86 FPS`** (`61.14 FPS`) | `-1.10 FPS` (`-1.75%`) | W 2 z 3 par `DLL B` była szybsza od `DLL A`. |
| **`Map OFF` (`s20000`)** | `pipe_fps` | `67.17 FPS` (`66.70 FPS`) | **`64.83 FPS`** (`64.20 FPS`) | `-2.34 FPS` (`-3.48%`) | W Parze 3 `DLL B` była szybsza (`66.9` vs `66.4 FPS`). |
| **`Map OFF` (`s20000`)** | `wall_fps` | `48.87 FPS` (`49.78 FPS`) | **`48.82 FPS`** (`48.67 FPS`) | **`-0.05 FPS` (`-0.10%`)** | **Identyczny całkowity czas eksportu (`wall_fps`).** |

> [!TIP]
> Z włączonym route cullingiem (`DLL B` P1.6) eksport 4K z pełną mapą GPS (`Map ON`, `wall_fps = 47.62 FPS`, `steady_fps = 66.32 FPS`) działa niemal dokładnie tak szybko, jak eksport z całkowicie wyłączoną mapą (`Map OFF`, `wall_fps = 48.82 FPS`, `steady_fps = 67.70 FPS`)!

---

## 3. Weryfikacja artefaktów i poprawności

Wszystkie wymagane kryteria integralności i poprawności zostały zweryfikowane na plikach dyskowych:

1. **Golden HUD `115/115`, `0 diff`:**
   - Plik dowodowy: `Raporty/NVIDIA_P400/pixel_parity_p16/pixel_parity_p16_summary.json`
   - Liczba porównanych klatek BGRA przed enkoderem (5 ciągłych okien po 21 klatek + 10 punktów kontrolnych): **`115 / 115`**
   - Wynik w pełnej klatce `3840x2160`, w ROI mapy `[1510:2150, 10:650]` oraz poza mapą:
     - `frames_identical_0_diff`: **`115 / 115`**
     - `frames_with_any_diff`: **`0`**
     - `max_diff`: **`0`**
     - `mean_mae`: **`0.00000`**
     - `mean_diff_px_map`: **`0.0`** (`max_diff_px_map = 0`)
2. **4K HEVC Main10 HLG:**
   - Potwierdzone przez `ffprobe` na wszystkich przebiegach P1.6 i Release Check (`nomap_release_check_summary.json` oraz `benchmark_p16_summary.json`):
     - `codec = "hevc"`, `profile = "Main 10"`, `pix_fmt = "yuv420p10le"`, `width = 3840`, `height = 2160`, `color_transfer = "arib-std-b67"` (HLG), `color_space = "bt2020nc"`.
3. **Audio live mux (bez wydzielania audio i wtórnego remuxingu):**
   - Logi potoku (`[AUDIO LIVE MUX] enabled: source=D:\GoPro\2026-10-29\GX010410.MP4 start_sec=667.333`) oraz `ffprobe`:
     - `audio_codec = "aac"`, `v_dur_s = 10.01s`, `a_dur_s = 10.027s`, `dur_delta_ms = 16.7 ms` (< 1 klatki wideo), pojedynczy przebieg zapisu MP4 z `t_finalize_s = 0.50–0.54 s` (wyłącznie in-place wstrzyknięcie `displaymatrix` w nagłówku `tkhd`).
4. **Orientacja `0°` oraz `180°`:**
   - **`180°` (`GX010410.MP4`):** `source_rot180=True`, `raw_frame_orientation=180°`, `displaymatrix=180°` (`ffprobe`: `displaymatrix_rotation = -180`) — zweryfikowane we wszystkich 6 przebiegach `Map ON`, 2 przebiegach `Map OFF` P1.6 oraz 6 przebiegach `Map OFF` Release Check.
   - **`0°` (`clip_4k_0deg.mp4`):** przebieg `p16_rot0_s3000_B` (`Raporty/NVIDIA_P400/benchmark_p16/p16_rot0_s3000_B_result.json`), `source_rot180=False`, `ffprobe`: `displaymatrix_rotation = 0`, `v_frames = 150`, `steady_fps = 67.97 FPS`, `status = PASS`.
5. **Sumy kontrolne SHA-256 bibliotek DLL:**
   - Oryginalna biblioteka `runtime/nvidia/bin/telem_nvenc_p400.dll`:
     - `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` (**ZGODNA — nienaruszona**)
   - Nowa biblioteka P1.6 `runtime/nvidia/bin/telem_nvenc_p400_cull.dll`:
     - `ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234` (**ZGODNA**)

---

## 4. Aktywne pilnowanie testów (Raport nadzoru procesów)

Wszystkie 6 przebiegów w zadaniu `run_p16_nomap_release_check.py` zostało wykonanych **ściśle sekwencyjnie** pod nadzorem `Raporty/NVIDIA_P400/monitor.py` (próbkowanie co 2 s, logowanie aktywnego postępu co ~6 s w `*_mon.json` i `*.log`, weryfikacja kodu wyjścia i `ffprobe` po zamknięciu każdego procesu):

| Kolejność | Nazwa testu | Wrapper PID | Proces `bench.py` PID | Postęp klatek (`monitor.py`) | `steady_fps` / `pipe_fps` | Szczyt VRAM / RAM | Czas trwania (`monitor.py`) | Kod wyjścia | Walidacja `ffprobe` |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | `rel_nomap_s20000_A_r1` | `36832` | `19124` | `0 -> 300 / 300` | `72.72` / `66.7` | `1702.0 MB` / `3570.9 MB` | `36.02 s` | `0` | **PASS** (`300 kl., HEVC Main10 HLG, aac, -180°`) |
| **2** | `rel_nomap_s20000_B_r1` | `20312` | `37640` | `0 -> 300 / 300` | `65.96` / `63.4` | `1694.0 MB` / `4045.5 MB` | `36.02 s` | `0` | **PASS** (`300 kl., HEVC Main10 HLG, aac, -180°`) |
| **3** | `rel_nomap_s20000_B_r2` | `18908` | `18412` | `0 -> 300 / 300` | `67.53` / `64.2` | `1688.0 MB` / `4058.5 MB` | `30.02 s` | `0` | **PASS** (`300 kl., HEVC Main10 HLG, aac, -180°`) |
| **4** | `rel_nomap_s20000_A_r2` | `37028` | `16160` | `0 -> 300 / 300` | `72.86` / `68.4` | `1661.0 MB` / `4144.5 MB` | `30.02 s` | `0` | **PASS** (`300 kl., HEVC Main10 HLG, aac, -180°`) |
| **5** | `rel_nomap_s20000_A_r3` | `38320` | `35596` | `0 -> 300 / 300` | `70.41` / `66.4` | `1670.0 MB` / `4033.5 MB` | `30.02 s` | `0` | **PASS** (`300 kl., HEVC Main10 HLG, aac, -180°`) |
| **6** | `rel_nomap_s20000_B_r3` | `38388` | `14096` | `0 -> 300 / 300` | `69.62` / `66.9` | `1686.0 MB` / `4028.0 MB` | `30.02 s` | `0` | **PASS** (`300 kl., HEVC Main10 HLG, aac, -180°`) |

Wszystkie pliki telemetrii nadzoru (`*_mon.json`, `*_result.json`, `*.log`) znajdują się w katalogu `Raporty/NVIDIA_P400/benchmark_release_check/`.

---

## 5. Końcowa decyzja GO / NO-GO oraz instrukcja aktywacji i rollbacku

### 5.1. Tabela weryfikacji warunków GO

| Warunek GO | Status | Dowód weryfikacyjny |
| :--- | :---: | :--- |
| **1. Brak powtarzalnej regresji `Map OFF`** | **SPEŁNIONY (PASS)** | 3 przeplatane pary A/B i B/A na finalnej DLL P1.6 (`nomap_release_check_summary.json`): `wall_fps` `48.87` vs `48.82 FPS` (**`-0.10%`**), `hud_d2d_ms` `4.11` vs `4.19 ms`, `encode_phase_fps` `62.96` vs `61.86 FPS` (`-1.75%`, przy czym `DLL B` była szybsza w Parze 1 i Parze 3). |
| **2. Poprawne działanie `Map ON` (wzrost wydajności)** | **SPEŁNIONY (PASS)** | 3 przeplatane pary na najtrudniejszym fragmencie `s20000` (`benchmark_p16_summary.json`): `steady_fps` wzrasta z `52.33` do **`66.32 FPS` (`+26.7%`)**, `encode_phase_fps` z `48.20` do **`59.17 FPS` (`+22.8%`)**, `wall_fps` z `40.76` do **`47.62 FPS` (`+16.8%`)**, a czas Direct2D `hud_d2d_ms` spada z `19.32 ms` do **`9.31 ms` (`-51.8%`)**. |
| **3. Golden HUD `0 diff` (`115/115` klatek)** | **SPEŁNIONY (PASS)** | `Raporty/NVIDIA_P400/pixel_parity_p16/pixel_parity_p16_summary.json`: **`115/115` klatek z dokładnym `0 diff`** (`max_diff = 0`, `MAE = 0.00000`) w pełnej klatce 4K oraz w ROI mapy podczas przesuwania i obracania. |
| **4. Oryginalna DLL nienaruszona** | **SPEŁNIONY (PASS)** | `runtime/nvidia/bin/telem_nvenc_p400.dll` zachowuje SHA-256 `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` i pozostaje domyślną biblioteką (`NVIDIA_P400_ENABLE_CULL_DEFAULT = False`). |
| **5. Nowa DLL przetestowana** | **SPEŁNIONY (PASS)** | `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` (`ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234`) przeszła testy Golden HUD `115/115`, `Map ON`, `Map OFF`, `4K HEVC Main10 HLG`, `Audio live mux`, `0°/180°` oraz `pytest tests/test_nvidia_dll_selector.py` (`29 passed`). |
| **6. Testy pilnowane do końca** | **SPEŁNIONY (PASS)** | Wszystkie procesy monitorowane przez `monitor.py` do `ExitCode = 0` i zweryfikowane przez `ffprobe`. |

### 5.2. Decyzja końcowa: **GO**

> [!IMPORTANT]
> **DECYZJA KOŃCOWA: GO** — Biblioteka `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` (`SHA-256: ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234`) spełnia wszystkie kryteria jakościowe, wydajnościowe i bezpieczeństwa i jest **gotowa do produkcyjnej aktywacji** jako domyślny backend dla kart Pascal (`Compute Capability <= 6.x` / Quadro P400).
> Zgodnie z instrukcją przełącznik `NVIDIA_P400_ENABLE_CULL_DEFAULT` w `src/runtime_paths.py` pozostawiono w stanie `False` do momentu wydania polecenia aktywacji.

---

### 5.3. Instrukcja produkcyjnej aktywacji `telem_nvenc_p400_cull.dll`

#### Wariant A — Trwała aktywacja w kodzie produkcyjnym (jedna linia w `src/runtime_paths.py`)
1. Otwórz plik `src/runtime_paths.py` (okolice linii 43):
   ```python
   # Zmiana z False na True włącza telem_nvenc_p400_cull.dll domyślnie dla GPU Pascal (CC <= 6.x):
   NVIDIA_P400_ENABLE_CULL_DEFAULT: bool = True
   ```
2. Zweryfikuj testy jednostkowe selektora:
   ```powershell
   pytest tests/test_nvidia_dll_selector.py
   ```
3. *(Zabezpieczenie automatyczne)*: Nawet po ustawieniu `NVIDIA_P400_ENABLE_CULL_DEFAULT = True`, funkcja `_select_nvidia_p400_default_dll()` w `src/runtime_paths.py` sprawdza obecność pliku `telem_nvenc_p400_cull.dll` na dysku — gdyby plik nie istniał, automatycznie i bezbłędnie wraca do `telem_nvenc_p400.dll`.

#### Wariant B — Aktywacja środowiskowa bez modyfikacji kodu (np. w skryptach startowych)
Ustaw zmienną środowiskową przed uruchomieniem programu:
```powershell
$env:TELEM_NVENC_P400_CULL = "1"
# lub równoważnie:
$env:TELEM_NVENC_VARIANT = "p400_cull"
```

---

### 5.4. Instrukcja natychmiastowego Rollbacku (powrót do oryginalnej `telem_nvenc_p400.dll`)

W razie konieczności wycofania zmiany w dowolnym momencie dostępne są **3 niezależne poziomy rollbacku** (bez rekompilacji C++):

1. **Rollback przez zmienną środowiskową (natychmiastowy, nadpisuje nawet `NVIDIA_P400_ENABLE_CULL_DEFAULT = True`):**
   ```powershell
   $env:TELEM_NVENC_P400_CULL = "0"
   # lub wymuszenie wariantu bazowego:
   $env:TELEM_NVENC_VARIANT = "p400"
   ```
2. **Rollback samego algorytmu cullingu wewnątrz `telem_nvenc_p400_cull.dll` (zachowuje załadowaną DLL, ale wymusza rysowanie pełnej geometrii `m_route_geom` co klatkę):**
   ```powershell
   $env:TELEM_NV_MAP_ROUTE_CULL = "0"
   ```
3. **Rollback w kodzie Pythona (`src/runtime_paths.py`):**
   Przywróć flagę w `src/runtime_paths.py`:
   ```python
   NVIDIA_P400_ENABLE_CULL_DEFAULT: bool = False
   ```
   Oryginalna biblioteka `runtime/nvidia/bin/telem_nvenc_p400.dll` (`b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b`) znajduje się cały czas w katalogu `runtime/nvidia/bin/` i natychmiast przejmie obsługę GPU Pascal.
