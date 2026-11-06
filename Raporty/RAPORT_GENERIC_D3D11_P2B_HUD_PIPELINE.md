# RAPORT — Generic D3D11 P2.B: diagnostyka HUD, transferów CPU/GPU i synchronizacji D3D11

Data: 2026-11-01, 07:00–08:15 (poza oknem oszczędzania energii 22:30–06:00)

Gałąź `feature/generic-d3d11-p2b-hud`, worktree `C:\_DEV\SportCamHUD-generic-p2b`.

Baza: `feature/generic-d3d11-p2-amf` @ 717abca (P2.A). P2.A pozostaje nietknięta jako punkt powrotu.

Oznaczenia:
- **MEASURED** — zmierzone;
- **INFERRED** — wniosek z pomiarów, bez bezpośredniego pomiaru;
- **NOT PROVEN** / **NOT TESTED** — niepotwierdzone lub nieprzetestowane.

## 1. Zadanie i wynik w skrócie

Zadanie: ustalić pomiarami rzeczywiste ograniczenie Generic D3D11 (natywny AMF Main10) i usunąć je bez utraty jakości.

| | P2.A (raport) | P2.B ta sama sesja: A = P2.A-ekwiwalent | **P2.B domyślnie (O1)** | O1 + 4 workery HUD (O3, rekomendacja) | AMD Native |
|---|---|---|---|---|---|
| 4K/300 | 34.39 | 35.53 (n=9) | **40.15 (n=6), +13.0 %** | 39.89 (n=1) | 37.87 / 37.89 |
| 4K/1800 | 24.74 | 28.63 (n=2) | **29.69 (n=2), +3.7 %** | **36.14 (n=1), +26 %** | 38.43 |
| 1080p/300 | 68.92 | 73.22 (n=4) | **73.56 (n=3), ≈0 %** | — | — |

Wszystkie wartości to fps (`steady_fps_dll`, okno 10–90 % klatek).

Wyniki MEASURED:
- obraz bitowo identyczny z P2.A (MD5 strumienia HEVC) w każdym scenariuszu;
- audio = MD5 źródła;
- Main10 HLG zachowany.

Rzeczywiste wąskie gardła:
- **4K krótki eksport i 1080p:** VCN (wspólny silnik dekodowania i kodowania) oraz kolejka 3D, nie HUD;
- **4K długi eksport:** CPU-owy producent HUD (2 workery Pillow).

Najważniejsze odkrycie (MEASURED): sterownik AMD skaluje zegary VCN i SoC według ogólnej aktywności GPU. Mniej pracy GPU (brak HUD, statyczny HUD, upload tylko zmienionych kafli) obniża zegar VCN z 866 do około 480 MHz i **spowalnia** eksport do 19–22 fps.

## 2. Git i izolacja (stan początkowy)

| | |
|---|---|
| HEAD bazy | 717abca (P2.A), drzewo czyste (poza nieśledzonym `build/`) |
| nowa gałąź / worktree | `feature/generic-d3d11-p2b-hud` w `C:\_DEV\SportCamHUD-generic-p2b` (katalog nie istniał) |
| runtime | `provision_runtime.py --from C:\_DEV\SportCamHUD-generic-p2 --vendors common,amd,app,generic` → OK (SHA-256) |
| nienaruszone | `feature/generic-d3d11-integration`, `feature/generic-d3d11-p2-amf`, gałęzie AMD/Intel/NVIDIA, główny worktree (gałąź `nvidia/p400-route-culling`, 6 niezacommitowanych plików NVIDIA nieprzenoszone), DLL `telem_nvenc_p400*.dll`, `telem_nvenc_native.dll`, `telem_intel_native.dll`, `telem_amd_native.dll` |

## 3. Zmiany (dokładnie)

### 3.1 DLL `telem_d3d11_generic.cpp` (tylko Generic)

1. **Tryby HUD (diagnostyka):** `TELEM_GENERIC_HUD_MODE=none` kompiluje permutację shaderów `TG_NO_HUD` (konwersja wideo bez próbkowania i mieszania HUD) i ignoruje upload.
2. **Czasy per klatka (`TELEM_GENERIC_FRAME_CSV`):**
   - decode, kopia bazy, upload HUD (CPU), submit kompozycji;
   - AMF: oczekiwanie na powierzchnię, `Flush`, `CreateSurface`, `SubmitInput`, odbiór (collect);
   - liczba klatek in-flight, bajty HUD.
   Podsumowanie p50/p95/max (bez 30 klatek rozgrzewki) trafia do logu.
3. **Znaczniki czasu GPU (`TELEM_GENERIC_GPU_TIMING=1`):**
   - `D3D11_QUERY_TIMESTAMP(_DISJOINT)`: start, po kopii bazy, po uploadzie HUD, po przejściach H Lanczos, po kompozycji;
   - pierścień 16 slotów, odczyt z `D3D11_ASYNC_GETDATA_DONOTFLUSH`, nigdy nie czeka w trakcie eksportu (nieodczytany slot jest porzucany i liczony jako `dropped`);
   - blokujący odczyt tylko po `Drain` w `tg_pipeline_finish`;
   - wynik: 300/300 klatek zmierzonych, 0 porzuconych, 0 disjoint.
4. **O1 — kompozycja bezpośrednio z powierzchni dekodera (`TELEM_GENERIC_DECODE_SRV`):**
   - `get_format` tworzy pulę D3D11VA z `D3D11_BIND_SHADER_RESOURCE` (`avcodec_get_hw_frames_parameters` + `BindFlags`);
   - widoki SRV R16/R16G16 (lub R8/R8G8) na jednym plastrze tablicy (cache per indeks);
   - shadery w permutacji `TG_BASE_ARRAY` czytają `Texture2DArray` (plaster 0 widoku = plaster dekodera), więc znika kopia `CopySubresourceRegion` 4K P010 (25 MB) na klatkę;
   - fallback (odmowa sterownika, dekodowanie programowe): kopia do jednoplastrowej tekstury bazowej, ten sam shader;
   - **domyślnie włączone dla `amf_native`**, dla innych enkoderów opt-in `=1`, `=0` zawsze wyłącza.
5. **O2 — upload HUD tylko zmienionych kafli 64×64 (`TELEM_GENERIC_HUD_TILE_DIFF=1`):**
   - kopia cienia trzyma dokładnie to, co tekstura;
   - porównanie `memcmp`, scalanie sąsiednich zmienionych kafli w jeden `UpdateSubresource`;
   - **domyślnie wyłączone** (wolniejsze, sekcja 7).

### 3.2 Python

- `src/ffmpeg/generic_d3d11_exporter.py`:
  - `generic_hud_mode()` z walidacją;
  - tryby `none`, `static`, `static_upload` w `_write_frame`;
  - czas oczekiwania na producenta (`producer_gap_ms`);
  - znaczniki epoki okna kodowania;
  - `diagnostic_only=True` dla trybów innych niż `full`.
- `src/ffmpeg/streaming.py` (**jedyna zmiana we wspólnym pliku**, 3 linie): istniejący `PipelineAuditRecorder` (`TELEM_PIPELINE_AUDIT=1`) włącza się także, gdy `generic_plan is not None`. Warunek dla NVIDIA/Intel jest bez zmian, inne backendy nietknięte. Bez zmiennej audyt jest nieaktywny.
- Narzędzia:
  - `tools/generic_d3d11_hud_bench.py` — potok Generic bez producenta CPU, tryby B/C/D, `timeBeginPeriod(1)` jak w GUI;
  - `tools/pdh_sampler.py` — liczniki PDH przez ctypes co 0.5 s, `PdhAddEnglishCounterW`, odporne na lokalizację;
  - `tools/adl_pmlog.py` — zegary i temperatury AMD ADL PMLog, tylko odczyt;
  - `tools/generic_d3d11_supervise.py` — sampler co 0.5 s (PDH + ADL);
  - `tools/generic_d3d11_ab_bench.py` — przebiegi `bench`, metryki z CSV, okno PDH/ADL, audyt;
  - `tools/generic_d3d11_p2b_summary.py` — agregacja.
- Testy: tryby HUD i agregacja PDH. Dokumentacja: `docs/GENERIC_D3D11_BUILD.md`.

## 4. Metodyka

Materiał (para z P1/P2.A; pliki istnieją):
- `F:\GoPro\2026-10-28\GX010405.MP4` (HEVC Main10 HLG, 4K, 29.97, rotacja 180°);
- `F:\GoPro\2026-10-28\2026-10-28_06-42-44.fit`.

Ustawienia: AMF balanced, VBR 40/50 Mbit/s, ten sam przedział od klatki 0.

Cztery tryby:

| tryb | ścieżka | HUD na CPU | upload | kompozycja HUD |
|---|---|---|---|---|
| **A FULL** | GUI (`real_export`) | tak (2 workery Pillow) | 33.18 MB/kl. | tak |
| **B NO HUD** | `hud_bench` | **nie** | 0 | nie (shader `TG_NO_HUD`) |
| **C STATIC GPU HUD** | `hud_bench` | **nie** (1 zrzut) | raz | tak |
| **D STATIC + FULL UPLOAD** | `hud_bench` | **nie** (1 zrzut) | 33.18 MB/kl. | tak |
| Bapp / Dapp (dodatkowe) | GUI, producent CPU pracuje, jego klatki ignorowane | tak | 0 / 33.18 MB | nie / tak |

Bitmapa HUD dla C/D: zrzut eksportu (`TELEM_CPU_DIAG_DUMP`), klatka 150, rozmiar wyjścia, orientacja wyjścia.

Uwaga o rozdzielczości timera:
- GUI (`MainWindow`) podnosi rozdzielczość timera procesu do 1 ms (MEASURED: `NtQueryTimerResolution` 15.625 → 1.0 ms);
- `hud_bench` robi to samo (`timeBeginPeriod(1)`);
- test kontrolny: wpływ na B jest pomijalny (21.3 vs 21.6 fps).

Pomiar:
- przebiegi sekwencyjne, każdy przez `generic_d3d11_supervise.py` (PID, komenda, postęp, CPU, RAM, GPU, ffprobe, kod wyjścia);
- PDH i ADL co 0.5 s, uśredniane w oknie kodowania (pierwsza → ostatnia klatka);
- po każdym etapie sprawdzono brak procesów `ffmpeg`/`python` testów.

Kolejności przeplatane:

| etap | kolejność |
|---|---|
| 1 (4K/300) | ABCD · DCBA · BDAC + Bapp/Dapp ×2 + A0 bez instrumentacji + AMD Native |
| 1b (narzut instrumentacji) | A0 A A A0 A0 A |
| 2 (4K/1800) | A B C D Dapp AMD |
| 3 (1080p/300) | A C B D C A + bilinear A/C/D |
| optymalizacje | A O1 O1 A A O1, O3, O13, 1800: O1 O3 O13 A, 1080p: A O1 O1 A |
| finał | domyślna konfiguracja |

Narzut instrumentacji (MEASURED, etap 1b + etap 1):
- A z GPU timing + audyt: 35.45 fps (n=6);
- A0 bez instrumentacji: 35.08 fps (n=4);
- różnica w szumie ±1.5 fps;
- strumień bitowo identyczny (`6aa18a13…`).

## 5. Wyniki czterech trybów (MEASURED)

### 5.1 4K/300 (3 powtórzenia każdego trybu)

| | A FULL | B NO HUD | C STATIC | D STATIC+UPLOAD | Bapp | Dapp |
|---|---|---|---|---|---|---|
| fps (średnia, min–max) | **36.09** (35.82–36.40) | **21.41** (20.74–21.92) | **20.26** (20.05–20.51) | **40.42** (40.22–40.80) | 19.89 | 35.24 |
| okres klatki p50 [ms] | 27.2 | 45.5 | 47.2 | 24.1 | 47.5 | 27.8 |
| krok DLL p50 [ms] | 26.9 | 45.6 | 47.4 | 24.3 | 47.5 | 27.4 |
| upload HUD CPU p50 [ms] | 8.43 | 0 | 0 | 5.33 | 0 | 8.35 |
| AMF `Flush` p50 / p95 [ms] | 15.0 / 23.6 | 0.12 | 0.12 | 15.5 | 0.26 | 15.5 |
| AMF collect (`QueryOutput`) p50 [ms] | 0.81 | **44.6** | **46.4** | 0.89 | 45.9 | 0.83 |
| AMF `SubmitInput` p50 [ms] | 0.40 | 0.18 | 0.18 | 0.44 | 0.56 | 0.42 |
| decode (CPU) p50 [ms] | 1.49 | 0.61 | 0.62 | 1.72 | 0.66 | 1.65 |
| GPU: kopia bazy p50 [ms] | 8.55 | 3.76 | 3.55 | 4.11 | 4.44 | 8.99 |
| GPU: upload HUD p50 [ms] | 5.74 | 0 | 0 | 5.41 | 0 | 5.78 |
| GPU: kompozycja p50 [ms] | 8.17 | 2.10 | 4.28 | 6.33 | 2.49 | 8.16 |
| GPU: suma 3D p50 [ms] | 22.9 | 5.9 | 7.9 | 16.0 | 7.0 | 23.0 |
| zajętość kolejki 3D (znaczniki) | 82.6 % | 16.6 % | 20.6 % | 72.0 % | 18.9 % | 82.3 % |
| PDH 3D / VCN (video codec) | 75.8 / 85.1 % | 18.7 / 81.3 % | 22.6 / 77.2 % | 65.0 / **96.9 %** | 22.0 / 77.8 % | 75.4 / 84.0 % |
| **ADL zegar VCN** [MHz] | 838 | **519** | **464** | **866** | 507 | 866 |
| ADL zegar GFX / SoC [MHz] | 445 / 766 | 460 / 526 | 400 / 474 | 722 / 780 | 401 / 509 | 442 / 780 |
| oczekiwanie na producenta p50 / p95 [ms] | 0.68 / 1.21 | — | — | — | 0.09 / 0.78 | 0.63 / 1.23 |
| render HUD worker p50 [ms] (audyt) | 41.7 | — | — | — | 22.3 | 40.7 |
| QP avg / max | 17.8 / 25 | 14.9 / 23 | 17.3 / 25 | 17.3 / 25 | 14.9 / 23 | 17.3 / 25 |
| VRAM szczyt (DLL) / RSS [MB] | 941 / 1742 | 553 / 405 | 569 / 453 | 564 / 542 | 930 / 1605 | 941 / 1710 |
| temp. CPU / SoC max [°C] | 77.7 / 66.3 | 72.3 / 60.7 | 74.0 / 62.7 | 72.3 / 63.3 | 74.0 / 62.5 | 76.5 / 66.5 |

Uwagi:
- Znaczniki GPU mierzą czas na kolejce 3D, łącznie z oczekiwaniem międzysilnikowym: kopia bazy czeka na zakończenie dekodowania VCN. Wartości per etap są więc **górnymi granicami** kosztu.
- Czas pracy VCN per klatka nie ma znaczników D3D11 (**NOT MEASURED** bezpośrednio). Z wykorzystania (INFERRED): D przy 40.4 fps i 96.9 % VCN daje około 24 ms pracy VCN (dekodowanie i kodowanie 4K) na klatkę przy 866 MHz.

### 5.2 4K/1800 (1 pełny pomiar na tryb; A powtórzone w serii optymalizacji)

| | A | B | C | D | Dapp | AMD Native |
|---|---|---|---|---|---|---|
| fps | **28.28** / 28.98 | 22.22 | 21.48 | **42.87** | 28.64 | 38.43 |
| zegar VCN / GFX [MHz] | 712 / 516 | 489 / 521 | 481 / 613 | 866 / 1105 | 745 / 428 | 726 / 443 |
| VCN / 3D [%] | 76 / 58 | 83 / 17 | 80 / 20 | 99 / 59 | 76 / 60 | 65 / 28 |
| render HUD worker p50 [ms] | 69.0 | — | — | — | 68.8 | — |
| oczekiwanie na producenta p95 [ms] | 16.6 | 0.03 | 0.03 | 0.07 | 16.7 | — |
| temp. CPU / SoC max [°C] | 84 / 72 | 76 / 66 | 72 / 60 | 74 / 64 | 82 / 70 | — |

Przebieg A 4K/1800 w czasie (MEASURED, `frames.csv` i `pipeline_audit.csv`):

| klatki | fps | render HUD p50 / p95 [ms] | `Flush` p50 | GPU 3D p50 |
|---|---|---|---|---|
| 0–299 | 33.0 | 40.4 / 53.1 | 15.9 | 23.4 |
| 300–599 | 34.7 | 49.9 / 60.3 | 15.3 | 20.6 |
| 600–899 | 26.9 | 71.6 / 84.0 | 20.3 | 20.4 |
| 900–1199 | 26.1 | 73.5 / 85.7 | 21.0 | 19.8 |
| 1200–1499 | 25.6 | 73.5 / 96.3 | 21.3 | 20.5 |
| 1500–1799 | 26.8 | 71.9 / 83.0 | 20.4 | 18.5 |

Dwa workery są zajęte w 94.7 %. Przepustowość producenta to 2 / 72 ms ≈ 28 fps, co odpowiada zmierzonym 26–27 fps.

### 5.3 1080p/300 (A ×2, C ×2, B, D; Lanczos vs bilinear)

| | A | C | B | D | A bilinear | C bilinear | D bilinear |
|---|---|---|---|---|---|---|---|
| fps | **73.03** | 29.82 | 29.31 | **73.58** | 74.62 | 40.44 | 74.40 |
| GPU Lanczos H p50 [ms] | 4.19 | 3.18 | 2.98 | 3.80 | 0 | 0 | 0 |
| GPU kompozycja p50 [ms] | 2.41 | 1.83 | 1.45 | 2.20 | 2.14 | 1.68 | 2.12 |
| upload HUD CPU / GPU [ms] | 1.82 / 0.84 | 0 | 0 | 0.90 / 0.67 | 1.31 / 0.77 | 0 | 0.88 / 0.73 |
| VCN [%] / zegar VCN [MHz] | 95.2 / 866 | 61.4 / 563 | 60.5 / 482 | 97.2 / 866 | 98.2 / 866 | 66.3 / 666 | 97.9 / 866 |
| render HUD worker p50 [ms] | 12.3 | — | — | — | 10.4 | — | — |

Koszt Lanczos (MEASURED):
- 4.2 ms GPU na klatkę (przejścia H, kolejka 3D);
- spadek fps tylko około 2 % (73.0 vs 74.6), bo ograniczeniem jest VCN (95–98 %).

## 6. Odpowiedzi na pytania diagnostyczne

1. **Maksymalna przepustowość bez HUD.** **MEASURED:** 21.4 fps (4K/300), 22.2 (4K/1800), 29.3 (1080p). Nie jest to sufit sprzętu: w trybie B sterownik trzyma VCN na 480–520 MHz (zamiast 866), bo kolejka 3D jest prawie bezczynna. Rzeczywisty sufit potoku GPU przy podniesionych zegarach i bez producenta CPU (D) to **40.4 / 42.9 fps (4K) i 73.6 fps (1080p)**, przy VCN 97–99 % zajętym, czyli granica VCN.
2. **Koszt generowania HUD na CPU.** **MEASURED:** 40–42 ms na klatkę na worker (4K, klatki 0–299), rośnie do około 72 ms od klatki 600 (cięższa treść HUD w dalszej części klipu); 1080p około 12 ms. Dwa workery dają około 44 fps na początku i około 28 fps później.
3. **Koszt pełnego uploadu RGBA.** **MEASURED (4K):**
   - 33.18 MB na klatkę;
   - CPU: `UpdateSubresource` 8.0–8.4 ms p50 na wątku konsumenta (kopia do staging sterownika);
   - GPU: 5.7 ms p50.
   1080p: 8.29 MB, CPU 1.8 ms, GPU 0.84 ms. Kosztu w fps nie da się oddzielić: usunięcie uploadu (C) obniża zegary i fps spada z 40.4 do 20.3, a nie rośnie. Upload jest na ścieżce, ale jego usunięcie nie przyspiesza.
4. **Koszt kompozycji GPU.** **MEASURED:** 4K 6.3 ms (D) – 8.2 ms (A, z oczekiwaniem); 1080p 2.4 ms + Lanczos H 4.2 ms.
5. **Faktyczny czas AMF/VCN.**
   - **MEASURED:** wywołania AMF na CPU poniżej 1 ms na klatkę (`SubmitInput` 0.4, `QueryOutput` 0.8, `CreateSurface` 0.02);
   - **MEASURED:** silnik VCN (dekodowanie i kodowanie razem) zajęty w 85 % (A), 93–95 % (O1) i 97–99 % (D) przy 866 MHz;
   - **INFERRED:** około 24 ms pracy VCN na klatkę 4K.
   - `Flush` (15 ms) to czekanie na kolejkę GPU (3D 83 % + VCN), a nie koszt AMF.
6. **Przyczyna spadku FPS w długim eksporcie.** **MEASURED:**
   - czas renderu HUD na CPU rośnie z 40 do 72 ms (tabela 5.2);
   - przy 2 workerach producent daje około 28 fps (workery zajęte w 95 %, oczekiwanie konsumenta p95 16.6 ms);
   - Dapp (statyczny upload, ale producent renderuje) daje 28.6 fps, tyle samo co A;
   - D (bez producenta) przez 60 s utrzymuje 42.9 fps przy stałych zegarach maksymalnych.

   Wtórnie (MEASURED, ADL) zagłodzony potok powoduje chwilowe spadki VCN/SoC do 400 MHz. Przyczyna termiczna **nie jest deklarowana**: D przez 60 s trzyma maksymalne zegary, a temperatury w A 4K/1800 (CPU 84–86 °C, SoC 72–73 °C) są odczytane, ale nie stwierdzono spadku zegarów skorelowanego z temperaturą. **NOT PROVEN** jako przyczyna.
7. **Czy HUD jest ścieżką krytyczną?**
   - 4K długi: **tak**, CPU-owa produkcja HUD (MEASURED);
   - 4K krótki: **nie**, ogranicza kolejka 3D (83 %) i VCN (85 %), a producent ma zapas (oczekiwanie p50 0.7 ms);
   - 1080p: **nie**, VCN 95 %.
8. **Czy ogranicza przepustowość pamięci iGPU?**
   - **MEASURED:** z pracującym producentem CPU ta sama praca GPU trwa dłużej (kopia bazy 4.1 → 9.0 ms, kompozycja 6.3 → 8.2 ms; D vs Dapp), a zegar GFX spada (722 → 442 MHz) przy niezmienionym zegarze pamięci (1333 MHz);
   - **NOT PROVEN:** czy to rywalizacja o przepustowość pamięci, czy podział budżetu mocy APU — obu nie da się rozdzielić bez liczników przepustowości DRAM.
9. **Czy dodatkowa kolejka lub kontekst D3D11 pomoże?** **INFERRED: nie.**
   - VCN jest już w 93–99 % (O1, D), a 6 klatek jest w locie;
   - drugi kontekst nie zwiększy przepustowości VCN;
   - zmniejszenie obciążenia 3D obniża zegary (B, C, O2).

   **NOT TESTED** eksperymentalnie.
10. **Realistyczny potencjał.**
    - 4K krótki: O1 daje 40.2 fps, D (bez producenta) 40.4 — **sufit VCN osiągnięty**.
    - 4K długi: z O1+O3 36.1 fps, sufit około 41–43 (VCN). Reszta to koszt CPU-owego renderu HUD, który według O2 renderuje co klatkę płótno w **98 % niezmienione** (zmienia się 2.0 % kafli 64×64).
    - 1080p: na suficie VCN (73–74 fps).

**Rzeczywiste wąskie gardło (podsumowanie):**
- VCN (wspólne dekodowanie i kodowanie 4K) przy zegarze ustalanym przez sterownik według aktywności GPU;
- przed O1 dodatkowo kolejka 3D (kopia 25 MB dekodowanej klatki);
- w długich eksportach CPU-owy producent HUD.

## 7. Optymalizacje (po diagnozie)

| | zmiana | wynik (MEASURED) | obraz | decyzja |
|---|---|---|---|---|
| **O1** | kompozycja z powierzchni dekodera (bez kopii 25 MB/kl.) | 4K/300: 35.53 (n=9) → **40.15 (n=6), +13.0 %**, każda para przeplatana O1 > A; 4K/1800 +3.7 %; 1080p ≈0 % | MD5 identyczne 4K/300, 4K/1800, 1080p; parytet przed kodowaniem = P1 | **włączone domyślnie dla `amf_native`** |
| **O2** | upload tylko zmienionych kafli 64×64 | HUD 33.18 → **0.76 MB/kl. (−97.7 %)**, GPU upload 5.7 → 0.06 ms, ale fps **18.8** (O1+O2: 21.5), bo VCN spada do 479–531 MHz | MD5 identyczne | **wyłączone** (pogarsza wynik) |
| **O3** | 4 workery HUD zamiast 2 (`TELEM_CPU_WORKERS=4`, istniejące nadpisanie) | 4K/1800: 28.63 → **33.04 (+15 %)**, O1+O3 **36.14 (+26 %)**; 4K/300 bez zysku (34.63) | MD5 identyczne | **nie włączone**: zmienia rozmiar puli w pętli wspólnej i kosztuje +1.6 GB RAM (RSS 2.3 → 3.9 GB) — rekomendacja do akceptacji |

Szczegóły O1 (MEASURED):
- GPU „kopia bazy” 8.5 ms → 0.006 ms;
- `Flush` 15.0 → 11.6 ms;
- krok DLL 26.9 → 22.9 ms;
- VCN 85 → 93–96 %, zegar VCN 866 MHz utrzymany.

Przedział „kompozycja” rośnie (8.2 → 12–13 ms), bo oczekiwanie na dekoder przeszło do pierwszego shadera. Suma kolejki 3D spada nieznacznie (22.9 → 21–22 ms).

O1 przetestowano dodatkowo (MD5 włączone = wyłączone):
- 8-bit HEVC NV12 (DJI Action 2 `DJI_0010.MP4`, 120 kl.);
- dekodowanie programowe (`TELEM_GENERIC_HW_DECODE=0`, fallback na jednoplastrową bazę, Lanczos 1080p, statyczny HUD, 60 kl.).

## 8. Golden HUD i poprawność obrazu (MEASURED)

| test | wynik |
|---|---|
| strumień HEVC (MD5) A, O1, O2, O3, O13, konfiguracja domyślna | 4K/300 `6aa18a13…`, 4K/1800 `f411d1ef…`, 1080p `55738738…` — **identyczne z P2.A** we wszystkich przebiegach |
| parytet przed kodowaniem (`generic_d3d11_parity.py`, 4K, kl. 0/150/299) | standardowy i `TG_BASE_ARRAY` (O1): **identyczny z P1 final** (HUD max_diff 2, poza HUD 0 / 0 px) |
| bufory RGBA przy O2 | tekstura = pełny upload z konstrukcji (kopia cienia); MD5 strumienia identyczne |
| renderery, mapa, czcionki, kolory, przezroczystość, Lanczos, orientacja | bez zmian w kodzie |

## 9. Audio, eksport, Main10 HLG (MEASURED)

- Audio live mux (`-c:a copy` z oryginału, równolegle z kodowaniem):
  - MD5 audio 4K/300 i 1080p = MD5 pierwszych 10.005 s źródła (`28e04fd6…`);
  - 4K/1800 = pierwsze 60.053 s (`9fd03aef…`);
  - bez ekstrakcji, plików pośrednich i remuxu.
- Liczba klatek dokładna (300/1800/150).
- Wideo: Main10, `yuv420p10le`, BT.2020 / `arib-std-b67` / `pc`, rotacja −180.
- VBR: 4K/1800 39.9 Mbit/s; QP zmienny (4K/300 12–25, 4K/1800 12–34, 1080p 3–17).
- Orientacja 0°: **NOT TESTED**. Lokalne materiały GoPro i DJI mają 180°, DJI Action 6 to 10-bit BT.709, którego Generic nie obsługuje z założenia.

## 10. Regresja (konfiguracja domyślna, O1 aktywne)

| test | wynik |
|---|---|
| unit (`test_generic_d3d11_selection.py` + `test_generic_widget_cache.py`) | 19 passed |
| start GUI (`TeleMGP.py --test-first-preview`, nadzorowany) | PASS: pierwsza klatka 1.78 s, gotowe 9.86 s, mapa 208 kafli, exit 0 (wizualnie NOT PROVEN, jak w P1.E) |
| eksport 4K/300 ×2, 4K/1800, 1080p | PASS (sekcje 8–9) |
| anulowanie przy kl. 150/600 + ponowny eksport w tej samej sesji | PASS: ffmpeg rc=0 po 0.60 s, częściowy MP4 150 kl. z audio; ponowny eksport 150 kl. ważny; MD5 obu = `a9f9c747…` (= P2.A) |
| brak runtime AMF (`TELEM_GENERIC_AMF_DLL=…missing`) | probe `-30`, wybór → `fallback_cpu=True` |
| adapter bez AMF (WARP, indeks 1) | probe `-32` (`InitDX11 AMF_INVALID_ARG`) |
| błędne wejście (brak pliku / FIT zamiast wideo / pusta ścieżka) | `rc=-20` z komunikatem; potem poprawne otwarcie, 30 kl. Main10 z O1 |
| CPU fallback (`TELEM_GENERIC_FORCE_CPU=1`, 1080p, 60 kl.) | PASS: `path=CPU_X265_FALLBACK`, x265 Main10 HLG + audio |
| AMD Native (kontrola) | 4K/300 37.87 / 37.89, 4K/1800 38.43 fps, exit 0 (P2.A 37.54 / 37.74) — brak regresji |
| procesy osierocone | brak, sprawdzane po każdej serii |

## 11. Ryzyka i ograniczenia

1. **DPM sterownika AMD.** Każda przyszła redukcja pracy GPU (dirty rects, mniejsze uploady) może spowolnić eksport na tym APU. Zawsze mierzyć fps i zegary ADL, nie tylko czasy etapów.
2. O1 przetestowano tylko na AMD Vega (gfx90c) i sterowniku 31.0.21925.1001. Na NVIDIA i Intel pozostaje opt-in: **NOT TESTED**.
3. Znaczniki GPU obejmują oczekiwania międzysilnikowe (górne granice). Czas VCN per klatka jest wyliczony (INFERRED).
4. ADL: indeksy czujników z ADL SDK. Zegary i temperatury są wiarygodne (wartości bezczynne 400 MHz i obciążone 866/1105 MHz są spójne). Moce (W) i `throttler_status` mają niejasną skalę/semantykę, więc ich nie interpretowano.
5. Pomiary P2.A (wieczór) i P2.B (rano) różnią się dla tego samego obciążenia (A 34.4 vs 35.5 fps). Porównania optymalizacji robiono wyłącznie w ramach tej samej sesji, przeplatane.
6. Istniejący, niezwiązany: `BufferError: cannot close exported pointers exist` z `SharedMemory.__del__` przy zamykaniu (był już w logach P2.A) — do osobnego zadania.
7. Audyt i zrzuty HUD (`TELEM_CPU_DIAG_DUMP`) nie działają jednocześnie: zrzut jest tylko w gałęzi writera bez audytu. Udokumentowane, niezmieniane.
8. O3 (+1.6 GB RSS przy 4 workerach 4K) wymaga decyzji: zależy od RAM docelowych maszyn.

## 12. Izolacja backendów

- DLL i Python Generic: zmiany tylko w `src/native/generic`, `generic_d3d11_exporter.py`, `runtime/generic/bin`, narzędziach i testach Generic.
- `streaming.py`: tylko warunek włączenia istniejącego audytu (`or generic_plan is not None`), nieaktywny bez `TELEM_PIPELINE_AUDIT=1`; ścieżki NVIDIA, Intel, AMD i CPU bez zmian.
- AMD Native sprawdzony (bez regresji). DLL AMD, Intel i NVIDIA nietknięte. Domyślny enkoder aplikacji niezmieniony; Generic nadal tylko diagnostyczny.

## 13. Rekomendacja architektury (do osobnych etapów)

1. **P2.C (wymaga akceptacji): liczba workerów HUD dla Generic.**
   - Polityka dla `generic_plan` (np. `cpu_n // 4`, z limitem pamięci), bo Generic nie koduje na CPU;
   - zmierzone +15 % (O3) i +26 % (O1+O3) w długim 4K;
   - zmiana w pętli wspólnej (bramkowana planem Generic) i kosztuje RAM.
2. **Etap HUD (zmiana wspólnego kontraktu, osobna akceptacja): inkrementalny render HUD.**
   - Co klatkę zmienia się 2 % płótna, a CPU renderuje 100 % (40–72 ms);
   - renderer mógłby zwracać `paint_bounds` lub kafle zmienione i odświeżać tylko widgety o zmienionej wartości;
   - zysk po stronie CPU (producent), nie GPU;
   - upload należy zostawić pełny, dopóki DPM karze mniejszą pracę GPU, albo łączyć mniejszy upload z innym źródłem obciążenia.
3. **Nie rekomendowane:** dodatkowy kontekst/kolejka D3D11 (VCN 93–99 %), dirty rects samego uploadu (O2: −50 % fps przez DPM).
4. Sufit tego APU dla 4K HEVC Main10 HLG (dekodowanie + kodowanie na jednym VCN) to około 41–43 fps. Generic po O1 osiąga 40 fps w krótkim eksporcie, czyli więcej niż AMD Native (37.9) w tym samym teście.

## 14. Dowody (`Raporty/GENERIC_D3D11_P2B/`)

| ścieżka | zawartość |
|---|---|
| `stage1/`, `stage1b/`, `stage2/`, `stage3/`, `opt/`, `opt_smoke/`, `final/` | `summary.json`/`.csv` + per przebieg: `supervise.json` (próbki PDH/ADL), `frames.csv` (per klatka), `generic_stats.json`, `export_stats.json`/`bench.json`, `pipeline_audit_summary.json`, `run_extract.log` |
| `stage2/4k1800_A`, `stage2/4k1800_Dapp`, `opt/4k1800_O3_opt`, `opt/4k1800_O13_opt` | `pipeline_audit.csv` (per klatka, analiza czasu renderu) |
| `groups_all.json`, `groups_opt_final.json`, `stage1_groups.json` | agregaty per tryb |
| `o1_cov/` | O1 na NV12 (DJI) i dekodowaniu programowym |
| `parity/` | parytet przed kodowaniem (standard / array) |
| `regress/` | anulowanie i restart, CPU fallback, probe, błędne wejście (+ skrypt), GUI |
| `smoke/` | test instrumentacji, zrzuty HUD, tryby bench |
| `plan_*.json` | plany przebiegów (kolejność) |

Pominięte w Git: MP4/HEVC, zrzuty RGBA, PNG, `events.jsonl` GUI oraz `lifecycle_ms_from_run_start` audytu (duże, per klatka; dane per klatka są w CSV).

## 15. PASS / FAIL

```text
1. Rzeczywiste wąskie gardło ustalone pomiarami       PASS  (VCN + kolejka 3D; producent HUD w długim 4K; DPM sterownika)
2. Cztery tryby diagnostyczne działają                PASS  (A/B/C/D + Bapp/Dapp, wszystkie exit 0, pełne klatki)
3. Rozdzielenie kosztów HUD i enkodera                PASS  z zastrzeżeniem: koszt uploadu w fps nierozdzielny
                                                            przez DPM; czasy etapów rozdzielone
4. Optymalizacja daje mierzalny zysk                  PASS  O1 +13.0 % 4K/300, +3.7 % 4K/1800, ≈0 % 1080p
5. Golden HUD bez różnic                              PASS  MD5 = P2.A we wszystkich przebiegach; parytet = P1
6. Zero-copy głównego wideo                           PASS  (O1: bez kopii GPU dekodowanej klatki; brak RAM)
7. Main10 HLG i live mux                              PASS
8. Brak regresji AMD Native                           PASS  (37.9 / 38.4 fps)
9. Cancel / restart                                   PASS
10. Inne backendy nienaruszone                        PASS
Orientacja 0°                                         NOT TESTED (brak materiału)
O1 na NVIDIA/Intel                                    NOT TESTED (opt-in)
Dodatkowa kolejka/kontekst D3D11                      NOT TESTED (odradzane, INFERRED)
```

**Status: SUKCES.**
- Wąskie gardło zdiagnozowane.
- O1 włączone (+13 % 4K krótki, bitowo identyczny obraz).
- O2 odrzucone pomiarem.
- O3 i inkrementalny render HUD rekomendowane jako osobne etapy wymagające akceptacji.
