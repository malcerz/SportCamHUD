# RAPORT — Generic D3D11 P2.A: natywny AMD AMF HEVC Main10

Data: 2026-10-31 · gałąź `feature/generic-d3d11-p2-amf` (z `feature/generic-d3d11-integration` @ 6f0a5fd) · worktree `C:\_DEV\SportCamHUD-generic-p2`

## 1. Zadanie

Dodać do backendu Generic D3D11 natywną ścieżkę AMD AMF HEVC (bez libavcodec `hevc_amf`), aby:

- produkcyjny Main10 HLG działał na runtime AMF 1.4.31 **bez** obchodzenia bramki wersji FFmpeg (`amfenc.c`: P010 dopiero od 1.4.32);
- nie fałszować wersji, nie modyfikować struktur SDK, nie patchować FFmpeg;
- zero-copy (bez GPU → CPU → GPU, bez dodatkowej kompresji pośredniej);
- zmierzyć wydajność względem Generic P1 (libav `hevc_amf` + override, **DIAGNOSTIC ONLY**) i AMD Native;
- ścieżka eksperymentalna, jawna (`TELEM_GENERIC_ENCODER=amf_native`), **nie domyślna**.

Priorytet z briefu: bezpieczne Main10 → poprawność → wydajność → raport.

## 2. Stan początkowy

| element | stan |
|---|---|
| baza | `feature/generic-d3d11-integration` @ 6f0a5fd (P1.E) |
| sprzęt | Ryzen 7 7730U + AMD Radeon (Vega gfx90c, VEN 1002 DEV 15E7), sterownik 31.0.21925.1001, `amfrt64.dll` **1.4.31**, WARP |
| Generic P1 na AMD | Main10 tylko z `TELEM_GENERIC_AMF_MAIN10_GATE=override` → eksport oznaczony DIAGNOSTIC ONLY; bez override → fallback CPU x265 |
| folder główny `C:\_DEV\SportCamHUD` | gałąź `nvidia/p400-route-culling`, 1334 wpisy `git status` — **nienaruszony** (sprawdzenie „uzupełniłem źródła”: brak nowych źródeł poza 6 niezacommitowanymi plikami NVIDIA i 5 hookami Generic, które już były) |

## 3. Zmienione pliki

| plik | zmiana |
|---|---|
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` | natywny enkoder `amf_native` (+~380 linii) |
| `src/native/generic/d3d11_generic/telem_d3d11_generic.h` | `TgPipelineStats`: pola AMF/QP (z puli `reserved`, `struct_size` bez zmian semantyki) |
| `src/ffmpeg/generic_d3d11.py` | lustrzane pola ctypes (sizeof 504 = C) |
| `tools/build_generic_d3d11.py` | `/I` nagłówków AMF SDK już śledzonych w repo (`src/native/amd/d3d11_amf_pipeline/include`, header-only) |
| `runtime/generic/bin/telem_d3d11_generic.dll` | przebudowany (sha256 `cca19a0d…50da2de`, ABI_OK) — patrz uwaga niżej |
| `tests/test_generic_d3d11_selection.py` | `test_native_amf_is_explicit_only` |
| `tools/generic_d3d11_real_export.py` | `--restart-frames` (restart po anulowaniu w tej samej sesji GUI) |
| `docs/GENERIC_D3D11_BUILD.md` | `amf_native`, `TELEM_GENERIC_AMF_FLUSH`, `TELEM_GENERIC_AMF_DLL` |
| `Raporty/GENERIC_D3D11_P2A/` | surowe JSON/CSV i wyciągi logów |

**Uwaga o wersji DLL:** główna macierz A/B/C (21:54–22:03) używała builda sprzed dodania dwóch przełączników środowiskowych:

- `TELEM_GENERIC_AMF_FLUSH` — eksperyment Flush już na nowszym buildzie;
- `TELEM_GENERIC_AMF_DLL`.

Oba przełączniki tylko odczytują zmienną środowiskową; bez nich zachowanie jest identyczne. Wszystkie testy regresji, probe i parytet (sekcje 5, 6, 8) uruchomiono na **commitowanym** DLL. Zgodność potwierdza bitowo identyczny strumień anulowania/restartu (4K Main10, ten sam enkoder).

**Nie zmieniono:** żadnej produkcyjnej DLL AMD/Intel/NVIDIA (`telem_amd_native.dll`, `telem_intel_native.dll`, `telem_nvenc_native.dll`, `telem_nvenc_p400.dll`, `telem_nvenc_p400_cull.dll`), `runtime/amd`, kompozytora/shaderów Generic, ścieżki libav `hevc_amf`, wyboru domyślnego.

## 4. Implementacja

**Ładowanie i inicjalizacja (`amf_open`)**
- `LoadLibraryW(amfrt64.dll)` ze sterownika (nic z `runtime/amd`), `AMFQueryVersion` → `AMFInit(AMF_FULL_VERSION)` — wersja jest tylko **odczytywana i raportowana** (1.4.31), nigdy nadpisywana.
- `AMFContext::InitDX11(p->dev)` — **to samo urządzenie D3D11** co dekoder D3D11VA i kompozytor.
- `AMFVideoEncoder_HEVC`: USAGE TRANSCODING, QUALITY_PRESET (balanced domyślnie; `TELEM_GENERIC_QUALITY=speed|quality`), PROFILE MAIN_10 + COLOR_BIT_DEPTH 10 (lub MAIN/8), RC PEAK_CONSTRAINED_VBR, target/peak/VBV z reguły VBR natywnych backendów (40/50/80 Mbit), GOP = 2 s, HEADER_INSERTION IDR_ALIGNED, FRAMESIZE/FRAMERATE.
- Kolor wejścia/wyjścia: BT.2020 primaries, ARIB STD-B67 (HLG), FULL_2020 profile, full range.
- `Init(P010)`, potem **weryfikacja `GetProperty`** profilu i głębi (inaczej błąd, nie cichy downgrade).
- `QUERY_TIMEOUT=50 ms` (sterownik obsługuje; w przeciwnym razie odpytywanie z `Sleep(1)`).

**Ścieżka klatki (zero-copy)**
- Pierścień 8 tekstur P010 RT+SRV; kompozytor (`draw_passes`, te same shadery co P1) renderuje bezpośrednio do tekstury z pierścienia.
- `CreateSurfaceFromDX11Native(tex)` owija teksturę bez kopii → `SetPts` (100 ns) → `SubmitInput`.
- Odbiór: `QueryOutput` → `AMFBuffer` → Annex-B do stdin ffmpeg live mux (bez zmian w muxie).
- Pierwsza paczka: parser SPS — przy wymaganym Main10 brak `profile_idc=2`/10 bit = **twardy błąd**.
- Statystyki QP (`STATISTICS_FEEDBACK` / `AVERAGE_QP`), czasy Flush / CreateSurface / SubmitInput / QueryOutput / oczekiwania.

**Potokowanie (naprawa w trakcie etapu)**
- Pierwsza wersja: 7.7 fps, `inflight_max=1` — `QueryOutput` z `QUERY_TIMEOUT` czeka nawet przy odpytywaniu „nieblokującym”.
- Poprawka:
  - odbiór tylko przy głębokości `RING-2`;
  - blokujący odbiór kończy się po jednej paczce;
  - nieblokujący odbiór przy `QUERY_TIMEOUT` nic nie robi.
- Wynik: `inflight_max=6`, `input_full=0`, ~34–36 fps.

**Zakończenie / anulowanie:** `Drain` + odbiór do `AMF_EOF`; anulowanie przerywa pętle odbioru; `amf_close` zwalnia komponent, kontekst, tekstury i bibliotekę.

**Probe (`tg_probe_encoder`, izolowany proces potomny):** 8 klatek, flush, kontrola SPS — ta sama ścieżka co eksport.

**Wybór:** `amf_native` **nie** jest w liście kandydatów AMD (domyślnie nadal `hevc_amf` → bez override fallback CPU). Wymaga jawnego `TELEM_GENERIC_ENCODER=amf_native`, a sam backend Generic jest nadal tylko diagnostyczny (`TELEM_GENERIC_D3D11_DIAGNOSTIC=1`, nigdy automatyczny).

## 5. Main10 — dowód

| test | wynik |
|---|---|
| probe adapter 0, `amf_native`, Main10 | `status=0`, SPS `profile_idc=2`, luma/chroma **10/10**, `amf_main10_gate_overridden=0`, AMF 1.4.31 / SDK 1.5.2 |
| probe Main (8 bit) | PASS (`probe_amf_native_m0.json`) |
| eksporty `amf_native` (13 przebiegów) | ffprobe: `hevc Main 10`, `yuv420p10le`, `bt2020nc / arib-std-b67 / bt2020`, `pc`, rotacja −180 zachowana |
| oznaczenie | `diagnostic_only=false` (bez override) — w przeciwieństwie do A (libav + override) |

**Status Main10 natywnie: PASS** — bez fałszowania wersji, bez override bramki FFmpeg.

### Zgodność bitowa z P1

Strumień wideo `amf_native` jest **bitowo identyczny** ze strumieniem libav `hevc_amf` + override (P1) przy tych samych parametrach:

| para | MD5 strumienia HEVC |
|---|---|
| 4K/300 A_s1 / B_s2 / B_s6 | `6aa18a13…50855563` (wszystkie trzy identyczne) |
| 1080p/300 A / B | `55738738…0a47bc189c` identyczne |
| 4K/1800 A / B | `f411d1ef…0dbd3` identyczne |
| 4K/300 B preset **quality** | `a04e1b45…` — **inny** (preset jest faktycznie stosowany) |

Wniosek: natywna ścieżka podaje do VCN dokładnie te same powierzchnie i parametry co libav. Main10 nie jest „udawany”. Golden HUD i kompozycja przechodzą 1:1 do wyjścia.

## 6. Poprawność obrazu i audio

| kryterium | wynik |
|---|---|
| Parytet przed kodowaniem (`tools/generic_d3d11_parity.py`, 4K, klatki 0/150/299, HUD z P0) | **identyczny z P1 final** we wszystkich płaszczyznach/regionach: Y max_diff 2 / MAE 0.0096 / 79 698 px (kl. 0); poza HUD max_diff **0**, 0 px. `parity/p2a_4k.json` |
| Uwaga | parytet mierzy `tg_debug_composite_still` (wspólne `draw_passes`); powierzchnia AMF nie była zrzucana osobno — tożsamość potwierdza identyczny bitstream z P1 (sekcja 5) |
| Golden HUD | HUD z CPU (Pillow, ścieżka referencyjna) — bez zmian; upload pełnego płótna 33.18 MB/klatkę (4K) jak w P1 |
| Zero-copy | `zero_copy_decode=1`, `zero_copy_encode=1`, dekoder D3D11VA; brak kopii GPU→CPU→GPU |
| Audio live mux | `-c:a copy` z oryginalnego MP4 równocześnie z kodowaniem; MD5 audio wyjścia (A i B) = MD5 pierwszych 10.005 s audio źródła `28e04fd6…`; 10.005 s / 60.053 s; brak ekstrakcji, plików pośrednich, remuxu |
| Liczba klatek | dokładnie 300 / 1800 / 150 we wszystkich przebiegach |

## 7. Wydajność

Warunki:
- Dane: `F:\GoPro\2026-10-28\GX010405.MP4` + `2026-10-28_06-42-44.fit` (para z P1/P1.E; ten sam layout startowy).
- Przebiegi sekwencyjne, nadzorowane (`generic_d3d11_supervise.py`, próbka co 5 s).
- 4K/300: kolejność przeplatana **A B B A A B**.
- Okno pomiarów: 21:54–22:06, przed 22:30; CPU 3.4–3.9 GHz, brak dławienia.
- Metryka: `steady_fps_gui` z postępu GUI (bez rozgrzewki).

Warianty:
- **A** = Generic P1, libav `hevc_amf` + `TELEM_GENERIC_AMF_MAIN10_GATE=override` → **DIAGNOSTIC ONLY**.
- **B** = Generic P2.A `amf_native` (balanced, VBR 40/50).
- **C** = AMD Native (produkcja). **Nie jest równoważne**: preset QUALITY, peak 60 Mbit, GPU map/wykresy/gauge zamiast HUD z CPU — **tylko orientacyjnie**.

| scenariusz | A (P1, DIAG) | B (P2.A) | B vs A | C AMD Native |
|---|---|---|---|---|
| 4K/300 przebieg 1 | 32.415 | 34.007 | | |
| 4K/300 przebieg 2 | 32.891 | 33.827 | | |
| 4K/300 przebieg 3 | 32.580 | 35.349 | | |
| **4K/300 średnia** | **32.63** | **34.39** | **+5.4 %** (każda para B > A: +4.9 / +2.8 / +8.5 %) | **37.54** |
| 4K/1800 (1×) | 23.91 | 24.74 | +3.5 % | 37.74 |
| 1080p/300 (1×) | 64.42 | 68.92 | +7.0 % | — |
| 4K/300 B preset quality | — | 35.30 | (bitstream inny, fps w rozrzucie balanced) | — |

| metryka (4K/300, ms/klatkę) | A | B |
|---|---|---|
| encode send | 18.3–18.9 | 16.8–17.4 |
| encode receive | 0.49–0.56 | 0.32–0.33 |
| HUD upload | 9.3–9.5 | 9.1–9.4 |
| decode | ~2.1 | ~2.2 |
| VRAM szczyt (DLL) | 745 MB | 935 MB (+190 MB: pierścień 8 × P010 4K + bufory AMF) |
| RSS procesu | 1.66–1.72 GB | 1.73–1.80 GB |

Szczegóły `amf_native` (`AMF timing per frame`):

| przebieg | Flush | CreateSurface | SubmitInput | QueryOutput | oczekiwanie | inflight | QP avg/min/max |
|---|---|---|---|---|---|---|---|
| 4K/300 | 16.9 | 0.03 | 0.54 | 0.31 | 1.4 | 6 | 17.7 / 12 / 25 |
| 4K/1800 | 22.6 | 0.03 | 0.54 | 0.33 | 1.1 | 6 | 25.7 / 12 / 34 |
| 1080p/300 | 8.8 | 0.03 | 0.55 | 0.30 | 1.1 | 6 | 8.5 / 3 / 17 |

**Eksperyment Flush** (`flush/`, 4K/300, kolejność F N N F):
- z `Flush`: 35.98 / 34.60 fps;
- `TELEM_GENERIC_AMF_FLUSH=0`: 35.83 / 34.72 fps, ale `submit_input` rośnie do ~16 ms.

Blokada przenosi się z `Flush` do `SubmitInput` (nasycenie kolejki GPU/VCN) — **brak zysku**. Domyślnie Flush pozostaje włączony.

GPU (liczniki PDH, tylko przebiegi 1800 — w 300f trzy próbki trafiały głównie w ładowanie, więc średnie GPU dla 300f są **niewiarygodne / NOT MEASURED**):
- VCN szczyt: A 82 %, B 83 %, C 100 %;
- 3D szczyt: A 74 %, B 64 %, C 41 %.

**Interpretacja**
- API AMF nie jest wąskim gardłem: CreateSurface + Submit + Query to < 1 ms/klatkę.
- Zysk B nad A pochodzi z pominięcia warstwy libav (send −1.3 ms, receive −0.2 ms).
- Pozostały koszt ~17–23 ms siedzi w `Flush` = oczekiwanie na GPU (kompozycja 4K + upload 33 MB HUD + VCN na tym samym iGPU).
- Luka do AMD Native (−8 % przy 4K/300, −34 % przy 4K/1800) wynika z architektury HUD:
  - Generic: pełne płótno HUD z CPU, a producent HUD na CPU współogranicza w długim przebiegu (krok DLL ~31.5 ms vs okres klatki ~40.5 ms przy 4K/1800);
  - AMD Native: GPU map/wykresy/gauge.
- Luka nie wynika z enkodera — to zakres P2.B (nie rozpoczęty).

## 8. Testy funkcjonalne i regresja

| test | wynik |
|---|---|
| unit `tests/test_generic_d3d11_selection.py` + `test_generic_widget_cache.py` | **17 passed** (w tym `test_native_amf_is_explicit_only`) |
| `tests -k generic` (cały katalog) | przerwane przez błąd kolekcji **niezwiązanego** `test_auto_telemetry_source_order.py` (`ImportError: TelemetryOrchestrator`) — plik i moduł nie zmieniane w P2.A; do osobnego zadania |
| build + `tg_verify_libav_abi` | ABI_OK (avcodec 63.1.101 vs nagłówki 63.20) |
| GUI start (`TeleMGP.py --test-first-preview`, nadzorowany) | **PASS**: first GUI frame 1.94 s, ready 10.1 s, mapa 158 kafelków, exit 0. Wizualna poprawność okna: NOT PROVEN (jak w P1.E — tylko sygnały harnessu) |
| anulowanie `amf_native` (GUI, klatka 150 z 600) | **PASS**: ffmpeg zakończony rc=0 po 0.61 s, wątek renderu zakończony 0.71 s po żądaniu, poprawny częściowy MP4 (150 kl. Main10 HLG, audio 4.992 s), `render_worker_alive_at_end=false` |
| restart po anulowaniu (ta sama sesja GUI, 150 kl.) | **PASS**: `output_validation=valid`, 150 kl., audio; strumień **bitowo identyczny** z anulowanym eksportem (`a9f9c747…`) → brak przecieku stanu enkodera |
| brak runtime AMF (`TELEM_GENERIC_AMF_DLL=amfrt64_missing.dll`) | probe `status=-30 ENCODER_MISSING`; wybór → `fallback_cpu=True` (dla HLG plan i tak odmawia bez Main10) — **PASS** |
| niedostępny adapter AMF (WARP) | `InitDX11 … AMF_INVALID_ARG`, `status=-32`, fallback CPU — **PASS** |
| nieistniejący adapter (indeks 9) | `adapter 9 not found`, exit 1, bez awarii — **PASS** |
| nieprawidłowe wejście (brak pliku / plik FIT zamiast wideo / pusta ścieżka) | `tg_pipeline_open` rc=-20 z czytelnym komunikatem, `finish` po błędzie rc=0; następnie poprawne otwarcie w tym samym procesie: 30 kl. Main10 — **PASS** |
| AMD Native (regresja) | 4K/300 37.54 fps, 4K/1800 37.74 fps, exit 0, Main10 HLG, pełne klatki/audio; DLL AMD niezmieniona — **PASS** |
| procesy po testach | brak pozostałych `ffmpeg`/`python` (sprawdzane po każdym teście) |

## 9. Ryzyka i ograniczenia

1. `amf_native` używa ~190 MB VRAM więcej niż libav (pierścień 8 powierzchni). Przy 4K na iGPU z 4 GB jest to akceptowalne, ale nie było sprawdzane na mniejszych kartach.
2. Testowano tylko jedną kartę: AMD Vega iGPU z AMF 1.4.31. dGPU RDNA i nowszy runtime: **NOT TESTED**.
3. Natywna ścieżka nie odczytuje `AMF_VIDEO_ENCODER_HEVC_CAPS` przed `Init`. Brak Main10 jest wykrywany przez `GetProperty` po `Init` oraz przez SPS pierwszej paczki, więc nic nie degraduje się po cichu.
4. Testowa ścieżka `output_path` DLL (nieużywana przez aplikację, która pisze do potoku ffmpeg) zostawia puste pliki przy nieudanym `tg_pipeline_open`. Kosmetyczne; do osobnego zadania.
5. Liczniki GPU dla 300-klatkowych przebiegów są niewiarygodne (za mało próbek). Wnioski o GPU opierają się na przebiegach 1800 i na czasach z DLL.
6. AMD Native nie jest równoważnym punktem odniesienia (preset QUALITY, peak 60 Mbit, HUD GPU).

## 10. Izolacja backendów i Git

- Zmiany wyłącznie w `src/native/generic`, `src/ffmpeg/generic_d3d11.py`, `runtime/generic/bin`, narzędziach/testach/dokumentacji Generic.
- Nagłówki AMF SDK są tylko dołączane (`/I`) z istniejącego katalogu źródeł AMD; nic nie jest ładowane z `runtime/amd`. Runtime `amfrt64.dll` pochodzi ze sterownika (jak w AMD Native).
- AMD/Intel/NVIDIA: brak zmian w kodzie i DLL; `telem_nvenc_p400.dll` nietknięty; 6 niezacommitowanych plików NVIDIA w folderze głównym nietknięte.
- Commit tylko na `feature/generic-d3d11-p2-amf`, pliki dodawane jawnie (bez `git add -A`); `build/` nie dodany; brak push, brak merge.
- Bez plików wideo/FIT/GPX w Git. Dowody: tylko JSON/CSV i wyciągi logów, bez `events.jsonl` z GUI.

## 11. Dowody (`Raporty/GENERIC_D3D11_P2A/`)

| ścieżka | zawartość |
|---|---|
| `ab/summary.json`, `ab/summary.csv`, `ab/<run>/{supervise,export_stats,generic_stats}.json`, `run_extract.log` | macierz A/B/C |
| `flush/…` | eksperyment Flush |
| `probe_amf_native_m{0,1}.json` | probe Main / Main10 |
| `regress/probe_regressions_extract.log` | brak runtime, WARP, zły adapter |
| `regress/invalid_input/` | `invalid_input.json` + skrypt testu |
| `regress/cancel_restart/` | anulowanie + restart |
| `regress/gui_first_preview/` | start GUI |
| `parity/p2a_4k.json` | parytet przed kodowaniem |
| `plan_ab.json`, `plan_flush.json`, `ab_runner_extract.log` | plany i log runnera |

## 12. Podsumowanie

```text
Natywny AMF HEVC Main10 (bez override, AMF 1.4.31)   PASS
Brak fałszowania wersji / patchy FFmpeg / zmian SDK  PASS
Zero-copy dekod → kompozycja → AMF                   PASS
Zgodność bitowa z P1 (libav) przy tych samych param. PASS
Parytet przed kodowaniem (Golden HUD) = P1           PASS
Audio live mux z oryginalnego MP4                    PASS
Wydajność 4K/300 (3 pary przeplatane)                PASS  +5.4 % vs P1 (34.39 vs 32.63 fps)
Wydajność 4K/1800 (1× na wersję)                     PASS  +3.5 % (24.74 vs 23.91 fps)
Wydajność 1080p/300                                  PASS  +7.0 % (68.92 vs 64.42 fps)
Dorównanie AMD Native                                NIE   (−8 % 4K/300, −34 % 4K/1800; HUD CPU, nie enkoder)
Regresje: GUI, anuluj, restart, brak AMF, WARP,
          złe wejście, AMD Native                    PASS
Wiele kart / nowszy runtime AMF                      NOT TESTED
Włączenie domyślne                                   NIE (eksperymentalne, wymaga akceptacji)
```

**Status etapu: SUKCES (funkcjonalnie i jakościowo) / wydajność: umiarkowana poprawa.** Natywny AMF rozwiązuje problem Main10 bez trybu diagnostycznego i jest szybszy od libav. Dalsza wydajność zależy od kosztu HUD i kompozycji na GPU, a nie od enkodera. Rekomendacje P2.B (do osobnego zlecenia, nie rozpoczęte):

- zmniejszenie uploadu HUD (bezpieczne dirty-rects / kafle);
- ograniczenie pracy producenta HUD na CPU;
- ewentualnie oddzielny kontekst/kolejka dla kompozycji, aby `Flush` nie blokował wątku.
