# P0 — Generic GPU HUD (Direct2D): audyt i naprawa zgodności wizualnej z Pillow

Data: **2026-11-18**. Repo: `C:\_DEV\SportCamHUD-generic`, branch `main`, HEAD `04f1c776797e0d27114340f6d0448d6a2f3596a4`, working tree z zastanymi niezatwierdzonymi zmianami (zachowane).

**STATUS KOŃCOWY: PARTIAL.**
- Zgłoszone błędy RC1: przyczyny ustalone i naprawione, potwierdzone offscreen (layout fabryczny RC1 i historyczny 15/16 wskaźników; 4K, 1080p, 720p; 0° i 180°).
- **Eksport potwierdzający AMD: BLOCKED.** Ta maszyna ma wyłącznie NVIDIA GeForce RTX 5070 Ti; nie ma materiału `C:\GoPro\2026-11-02\GX010418.MP4` + FIT, `results/RC1_AMD_A_Pillow/export.mp4` ani raportu `RAPORT_GENERIC_GPU_HUD_RC1_AMD_Radeon_Graphics.md` (przeszukano dyski).
- Kilka wariantów parametrów pozostaje niezgodnych (sekcja 8).

## 1. Stan wejściowy i źródła

- `git status`/HEAD/remote sprawdzone; brak commit/push/reset/clean.
- Przeczytano AGENTS.md i `Raporty/RAPORT_GENERIC_GPU_HUD_RC1_PACKAGE.md`. **Raport AMD RC1 nie istnieje na tym komputerze**, więc lista błędów pochodzi z polecenia. Wartości FPS i AMF wait RC1 (34.23/19.61 FPS; 1.88/45.88 ms) cytuję z polecenia, bez weryfikacji źródła.
- Pakiet RC1 rozpakowany: `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1`. DLL RC1 `build/generic_gpu_hud_rc1/telem_d3d11_generic.dll`, SHA-256 `1275ee5b…3fd1` (zgodna z raportem pakietu), posłużyła jako baseline.
- Kopie zapasowe zmienianych plików sprzed zmian: `scratch/gpu_hud_parity_20261118/backup/`.

## 2. Dokładne przyczyny błędów RC1

Problem **zależy od typu layoutu**. Wcześniejsze testy używały layoutu użytkownika, w którym klucze mają „historyczne” formy, np. `speed_text` = gauge, `alt_text` = pionowy bar, `fit_distance_text` = bar. RC1 używa `default_layout(3840,2160)`, w którym te same klucze mają inne formy. Generic korzystał ze współdzielonego z NVIDIA `build_canonical_indicators`, który wybiera natywny szablon **po kluczu/metryce** (`contract.metric_template`) i **ignoruje `form`**. Pillow (`dispatcher.py`) wybiera renderer wyłącznie po `form`.

Baseline (DLL RC1, ten sam harness) odtwarza dokładnie 10 deskryptorów z RC1: `images/factory_4k_RC1_before.png` (góra Pillow, dół D2D).

| Objaw RC1 | Przyczyna |
|---|---|
| Nieprawidłowy prędkościomierz, nakładające się elementy | `speed_text` (form=text, max 100) zamieniony na **drugi gauge** 0–100 rysowany na prędkościomierzu `speed_visual` |
| Zdublowane skale prędkości, dystansu, wysokości | `dist_text` → druga linijka `fit_distance_text`; `alt_text` → druga skala pionowa; `speed_text` → druga tarcza |
| Widoczne `FIT_DISTANCE_TEXT` | `_apply_ref_horizontal_ruler_geometry`: tytuł `title_text or label or key`, gdzie `key` = klucz szablonu; `label=""` → `FIT_DISTANCE_TEXT \| KM` (Pillow: `KM`) |
| Brak Moc / ATemp / HR / Cad / Bat | Builder nie zna kluczy `power_text, atemp_text, hr_text, cad_text, battery_text` (nie powstał żaden deskryptor), a natywny `TextIndicator` ma wartości tylko dla exp/iso/temp/gopro_bat |
| Nieprawidłowy wskaźnik baterii | `battery_text` (tekst `Bat: 12%`) w ogóle nie był rysowany; na jego miejscu nachodziły inne elementy |

Hashe layoutu i `indicators_active=10` były zgodne, mimo że obraz był błędny. To potwierdza uwagę z polecenia.

Dodatkowe, wcześniej istniejące rozbieżności wykryte harnessem:

| # | Rozbieżność (także w RC1) | Gdzie |
|---|---|---|
| A | Pillow przy `auto_scale` używa awaryjnie `max_speed_kmh`/`max_distance_m`/`min_alt…max_alt`, a D2D tylko `auto_ranges`. W layoucie historycznym `alt_text` dawał w D2D skalę 0–1000 zamiast 100–400 (IoU 0.27) | builder |
| B | Kolejność warstw: Pillow rysuje w kolejności layoutu (później = wyżej), D2D według stałych `z_order` (tekst pod skalą, np. `alt_text`/`dist_text`) | builder |
| C | Pionowa skala mierzyła etykiety zakresu bez jednostki (`100.0` zamiast `100.0 m`) i obrysem `line_width=2` zamiast globalnego obrysu (fabrycznie 6 px w 4K), więc skala była przesunięta. W layoucie historycznym `text_outline=1` daje przypadkiem 2 px | `compute_vertical_ruler_layout` |
| D | **1080p/720p: widżety z efektem cienia przycięte** do x ≥ 1920/1280 px referencyjnych (granice FX we współrzędnych 4K przycinane do pikseli wyjścia). Linijka `DISTANCE` urwana na `5.0 \| DIST` | `tg_gpu_hud.cpp` (Generic) |
| E | Sufiks wartości barów nie według compositora (`215 W` zamiast `215W`) | `_ref_value_format` |
| F | Tekst bez etykiety (sama wartość): kotwica liczona z próbki `": 8"` | `_apply_ref_text_geometry` |

## 3. Naprawa (bez nowego zestawu wartości domyślnych)

Zasada: Generic GPU HUD interpretuje layout **funkcjami compositora Pillow**, a nie osobną tabelą D2D. NVIDIA Native nie zmienia ścieżki.

1. `src/indicators/compositor.py`: czysta ekstrakcja trzech istniejących bloków `compose_overlay` do funkcji współdzielonych: `builtin_indicator_values` (wartość/jednostka/etykieta domyślna), `indicator_presentation`, `apply_indicator_auto_range` oraz `format_indicator_value`. `compose_overlay` woła je bez zmiany logiki. **Pillow bitowo identyczny przed/po** (max diff 0; layout fabryczny i historyczny, 3 stany).
2. `src/ffmpeg/nvidia_native_exporter.py`:
   - `build_canonical_indicators(..., pillow_semantics=False, known_vals=None, range_ctx=None)`. Domyślnie stara ścieżka (NVIDIA); `True` wybiera nową `_build_pillow_semantic_indicators`.
   - `pillow_form_template(key, cfg)`: szablon natywny według `form`/`bar_style`/`orientation` po wspólnej migracji `_effective_indicator_cfg` (np. legacy rotacja 90° → pionowa skala), tak jak `dispatcher.py`/`bar.py`.
   - Etykieta i jednostka z `indicator_presentation`, zakres z `apply_indicator_auto_range`, format wartości z `format_indicator_value`.
   - Poprawki C/E/F i tytułu oraz poprawne przenoszenie ikon referencyjnych działają tylko przy prywatnym znaczniku cfg `_pillow_semantics_key`, którego NVIDIA nigdy nie ustawia.
   - `apply_ref_charts_to_native(..., chart_keys=None)`: domyślnie dwa wykresy FIT jak dotąd.
3. `src/ffmpeg/generic_gpu_hud.py`:
   - deskryptory `pillow_semantics=True` z danymi pierwszej klatki providera;
   - `apply_pillow_layer_order` (time_display pierwszy, potem kolejność layoutu, łącznie z mapą);
   - `upload_pillow_value_channels`: dla każdego tekstu dokładny tekst wartości compositora na klatkę (`tg_hud_set_text_values`), dla barów/gauge/segmentów bez kanału metryki `<key>#value`. Brak eksportu w DLL kończy się jawnym błędem `GenericGpuHudError`, bez cichego fallbacku.
4. C++ wyłącznie Generic (`src/native/generic/d3d11_generic/tg_gpu_hud.{cpp,h}`, `telem_d3d11_generic.cpp`):
   - nowy eksport `tg_hud_set_text_values`; tekst klatki trafia do kopii stanu danego widżetu;
   - pole 9 (segment) może brać `<key>#value`, ale tylko gdy Python go wgra;
   - granice FX przycinane do płótna referencyjnego 3840×2160 (D).

   **Wspólnych klas indicators/*.cpp NVIDIA nie zmieniano.**
5. Nie zmieniano: `def_layout.json`, ustawień domyślnych GPU HUD (nadal OFF), Native AMD/Intel/NVIDIA, kolejki/anulowania/cięć A/B, LIVE MUX, produkcyjnej DLL `runtime/generic/bin`.

### Nowa izolowana DLL

MSVC na tej maszynie jest niekompletne (`vcvars64`/`cl`/SDK), więc użyto istniejącego `tools/build_generic_d3d11_clang.py` (clang-mingw, ta sama ścieżka co wcześniejszy `generic_gpu_hud_cross_vendor_clang`):

- `build/generic_gpu_hud_parity_20261118_clang_v2/telem_d3d11_generic.dll`, SHA-256 **`da55dfafd96b439767cb5d0422abd0e80de5864b0d794fdf107080986a3bc028`**, ABI_OK (avcodec 63.1.101), eksport `tg_hud_set_text_values` obecny. Log: `build_clang_v2.log`.
- Pośrednia `…_clang/` (bez poprawki D) służyła tylko do iteracji.
- **To nie jest build MSVC z RC1.** Do testu AMD użyć tej DLL albo zbudować MSVC z bieżących źródeł na maszynie z toolchainem.

## 4. Kompletna macierz wskaźników (Pillow ↔ Direct2D)

Legenda: **PASS offscreen** = pozycja, etykieta, jednostka, skala, wartość, widoczność i warstwa zgodne; pozostała różnica to rasteryzacja (IoU ≥ 0.93 w 4K). Metryki: IoU masek alfa ≥ 40 w obszarze widżetu Pillow + margines, MAE na tle szarym, delta bbox (środek x/y, szer./wys., px w 4K). Pełne liczby: `final_table.txt`, `summary_*.json`.

| Typ / forma | Pillow | Direct2D (szablon) | Klucze przetestowane | Wynik 4K (IoU) | Status |
|---|---|---|---|---|---|
| Tekst (`form=text`) | text.py | TextIndicator + kanał tekstu | speed_text, dist_text, alt_text, iso, exposure, temp (GPMF), power, atemp, hr, cad, battery_text, fit_gopro_battery_text | 0.93–0.99 | PASS offscreen |
| Tekst: show_units=false, decimals, label, ikona, kolor, show_value=false | text.py | jw. | v_text_opts | 0.90–0.99 | PASS offscreen |
| Tekst z rotation≠0 | rotated_paste | rotacja nieobsługiwana przez TextIndicator | iso_text rot 90 | 0.22 | **FAIL** |
| Prędkościomierz (`gauge`) | gauge.py | GaugeIndicator ref_speed | speed_visual, speed_text (hist.), wariant speed_text→gauge | 0.92 / 0.75–0.80 / 0.96 | PASS offscreen (hist. różnice AA kresek) |
| Gauge auto_scale | compositor + gauge | jw. + wspólny zakres | v_auto_scale | 0.94 | PASS offscreen |
| Linijka pozioma (dystans, moc, solar) | bar.py `_render_ruler` | BarIndicator H | dist_visual, fit_distance/curVpower/solar_text, cad_text→bar | 0.90–0.99 | PASS offscreen |
| Linijka: show_range=false, title_text, uppercase=false, auto_scale | bar.py | jw. | v_bar_opts, v_auto_scale | 0.98–0.99 | PASS offscreen |
| Skala pionowa (wysokość, temp. FIT, legacy rot 90) | bar.py `_render_ruler_vertical` | BarIndicator V | alt_visual, alt_text (hist.), fit_temperature_text, power_text→vertical | 0.96–0.99 | PASS offscreen |
| Skala pionowa: label="", range_units=false | bar.py | jw. | v_bar_opts | 0.99 | PASS offscreen |
| Segmenty baterii (Garmin) | bar.py `_render_segments` | SegmentBar ref | fit_garmin_battery_percent_text, battery_text→segment_bar | 0.96 | PASS offscreen |
| Bateria GoPro | text | TextIndicator | fit_gopro_battery_text | 0.94 | PASS offscreen |
| Wykres FIT (kadencja, tętno) | chart.py | Chart ref static + kursor | fit_cadence_text, fit_heart_rate_text | 0.98–0.99 | PASS offscreen; **kursor NOT TESTED** (syntetyczna historia bez znaczników czasu) |
| Wykres dla klucza spoza FIT (`hr_text` form=chart) | chart.py | uproszczony natywny wykres (brak ChartSplit) | v_form_routes | 0.13–0.23 | **FAIL** |
| Kompas | gauge.py compass | Gauge ref_compass | compass | 0.93 | PASS offscreen |
| Pochylenie (lean) | lean.py | LeanIndicator ref | lean_indicator | 0.87–0.92 | PARTIAL (patrz 8) |
| Czas (`time_display`) | time_display.py | TimeDisplayIndicator | time_display | 0.68–0.75 | PARTIAL (przesunięcie 3–8 px) |
| ISO / Ekspozycja | text | TextIndicator | iso_text, exposure_text | 0.94–0.98 | PASS offscreen |
| Temperatura GPMF / FIT | text / bar V | Text / Bar V | temp_text, atemp_text, fit_temperature_text | 0.93–0.98 | PASS offscreen |
| Solar | bar H | Bar H | fit_solar_text | 0.97 | PASS offscreen |
| Mapa (map) | moving_map.py | MapIndicator | — | — | **NOT TESTED** w tej sesji (patrz 7) |
| static_map, slope_text, custom_texts | — | brak natywnych odpowiedników / brak routingu | — | — | **NOT TESTED** |

Sprawdzone klucze widżetów: **25** (15 fabrycznych + 10 dodatkowych z layoutu historycznego) oraz 5 zestawów wariantów parametrów (15 kombinacji).

## 5. Wyniki testów offscreen (DLL v2, pre-encode)

Harness: istniejące API offscreen DLL (`tg_hud_offscreen_*`) oraz nowe narzędzie `tools/generic_gpu_hud_parity_probe.py`, które przez produkcyjne `configure_generic_gpu_hud` i Pillow `compose_overlay` podaje te same syntetyczne dane klatki i ten sam layout. Bez enkodera, bez surowych zrzutów (tylko PNG ≤ 1920 px; dowody 3.2 MB). Adapter: RTX 5070 Ti, HARDWARE. Wszystkie przebiegi exit 0.

| Przebieg | D2D aktywne | global MAE | atrament D2D poza widżetami Pillow | brakujący atrament |
|---|---|---|---|---|
| Fabryczny RC1 4K — **RC1 przed** | 10/15 | 3.10–3.19 | 6050 px | — (brak 5 wskaźników) |
| Fabryczny 4K — po | **15/15** | 0.74–0.82 | 0 | 0 |
| Fabryczny 4K rot180 | 15/15 | 0.76 | 0 | 0 |
| Fabryczny 1080p / 720p | 15/15 | 1.68 / 1.77 | 0 | 0 |
| Fabryczny, 15 pojedynczych | 1/1 każdy | — | 0 | 0 |
| Historyczny 16 — **RC1 przed** | 16/16 | 2.20 | 0 | 0 |
| Historyczny 4K — po | 16/16 | 1.01–1.06 | 0 / 0 / 67 (lean) | 0 |
| Historyczny 4K rot180 | 16/16 | 1.02 | 0 | 0 |
| Historyczny 1080p / 720p | 16/16 | 3.18 / 5.15 | 0 | 0 |
| Historyczny, 16 pojedynczych | 1/1 każdy | — | 0 (lean 67) | 0 |

Najważniejsze zmiany IoU (stan 2, 4K): fabryczny `alt_visual` 0.46 → **0.99**; historyczny `alt_text` 0.27 → **0.96**, `fit_distance_text` 0.71 → **0.99**, `speed_text` 0.56 → **0.80**; historyczny 1080p `fit_distance_text` 0.46 → **0.82** (poprawka D).

Obrazy (`Raporty/GENERIC_GPU_HUD_ALL_INDICATORS_VISUAL_PARITY/images/`, góra Pillow / dół D2D; cropy: Pillow | D2D | różnica ×3):

- `factory_4k_RC1_before.png` / `factory_4k_after.png`
- `historical_4k_RC1_before.png` / `historical_4k_after.png`
- `factory_4k_rot180_after.png`, `factory_720_after.png`
- `historical_1080_before_fxclamp.png` / `historical_1080_after.png`
- `crop_factory_*`, `crop_historical_*`, `crop_variant_*`

## 6. Testy regresyjne

| Test | Wynik |
|---|---|
| Pillow przed/po refaktorze compositora (2 layouty × 3 stany, 4K) | **identyczny, max diff 0** |
| NVIDIA Native: deskryptory `build_canonical_indicators` + mapa, stary kontra nowy kod w osobnych procesach, 12 layoutów (fabryczny, def_layout, 10 presetów) × {bez, z auto_ranges} | **24/24 bajtowo identyczne** |
| Historyczny layout: Generic po zmianie kontra baseline RC1 (16 wskaźników) | bez regresji; 15 identycznych lub lepszych |
| Nowe `tests/test_generic_gpu_hud_pillow_semantics.py` | **5 passed** |
| Ukierunkowane: generic_gpu_hud_* (4 pliki), distance_bar_scale, preview_export_parity, golden_parity, auto_scale, availability, map_geometry, map_pitch_keeps_shape | 79 passed, **13 failed** |

Te 13 porażek **występuje identycznie z oryginalnym compositorem**, więc są wcześniejsze i środowiskowe:
- 10 testów mapy: CPython 3.14 bez modułu `requests`, przez co mapa się nie renderuje (`KeyError: 'track_map'`);
- 2 golden: brak pliku `golden_ref_track_map_frame150.png`;
- 1 probe: oczekuje jednej grupy adapterów, a ta maszyna ma też Microsoft Basic Render.

Pełnego pytest nie uruchamiano.

## 7. Mapa i poprzednie poprawki

Kod mapy (`map_indicator.cpp`, `pitch_src_clip`, geometria v1/v2, square/rounded, `build_map_indicator_desc`) nie był zmieniany; deskryptor mapy jest bajtowo identyczny dla NVIDIA. Dla Generic zmienia się tylko `z_order` mapy: pozycja w layoucie, jak w Pillow. W layoucie historycznym zachowuje to dotychczasową relację lean (pod) < mapa < kompas (nad). Wizualnego testu mapy offscreen nie wykonano (harness wyklucza mapę, żeby Pillow nie pobierał kafli; testy mapy blokuje środowisko). **Mapa: NOT TESTED wizualnie w tej sesji.**

## 8. Pozostałe różnice wizualne

1. **Tekst z rotacją ≠ 0: FAIL.** Natywny TextIndicator rysuje bez rotacji, a Pillow obraca. Wymaga zmiany klasy tekstu (wspólnej z NVIDIA) albo rotacji w Generic. Nie naprawione.
2. **Wykres dla klucza spoza FIT (`form=chart` na hr_text/cad_text…): FAIL.** `chart.py` nie zwraca `ChartSplit`, więc D2D rysuje uproszczony natywny wykres (oś czasu `0:00…1:00`, inne podziałki). Wykresy FIT są zgodne.
3. `time_display`: przesunięcie tekstu 3–8 px (metryka DirectWrite/Pillow); treść, kolejność i ikona zgodne. PARTIAL.
4. `lean_indicator` przy dużym pochyleniu: Pillow obcina lewą manetkę na granicy własnego rastra, D2D rysuje ją w całości (67 px). To artefakt referencji, obecny w RC1; nie zmieniano. Symbol ° rysowany inaczej (pierścień graficzny kontra glif).
5. 1080p/720p: D2D skaluje płótno referencyjne 4K, a Pillow renderuje natywnie z całkowitymi rozmiarami fontów. Cienkie kreski i fonty Digital-7 dają IoU 0.45–0.90 bez błędów pozycji i treści. Dodatkowo cache statycznych warstw D2D działa tylko przy skali 1:1, więc koszt D2D przy 1080p/720p jest wyższy (do pomiaru).
6. Istniejący, niezmieniony problem wspólnego kodu: wykres w `_build_legacy_indicators` bierze `list(_CHART_AXIS_CACHE.values())[-1]`, więc geometria `fit_cadence_text` zależy od stanu cache procesu (różna między 1. a 2. budową w jednym procesie, u NVIDIA i Generic). Do osobnego zadania.
7. Kursor wykresów: NOT TESTED offscreen (harness bez znaczników czasu historii).

## 9. Wydajność — wyłącznie analiza istniejących danych (bez zmian kodu)

Logów RC1 AMD (`run.log`, `generic_stats.json`, `frames.csv`) **nie ma na tym komputerze**, podobnie dowodów P1 (`Raporty/GPU_HUD_MAIN_REAL_EXPORT_VALIDATION/`). Dostępne są: kod instrumentacji oraz zagregowana tabela P1 (AMD Radeon Graphics 1002:15e7, D2D, 4K, klatki 30–111).

- Kod (`telem_d3d11_generic.cpp`): `amf_wait` to czas CPU zablokowany w `QueryOutput`, gdy pierścień wejść AMF jest pełny (`AMF_RING-1` przed pobraniem powierzchni, `AMF_RING-2` po `SubmitInput`), plus pętla `AMF_INPUT_FULL`. AMF pracuje na tym samym `ID3D11Device`, więc pakiet wyjściowy pojawia się dopiero po wykonaniu **całej wcześniejszej pracy 3D** (D2D EndDraw, composite) i kodowania. **amf_wait nie jest czystym kosztem enkodera**, tylko opóźnieniem całej kolejki GPU przy małej głębokości potoku.
- P1: krok CPU 55.3 ms, AMF collect/wait 50.68 ms, D2D submit/flush CPU 3.28 ms; timestampy GPU: HUD D2D 7.41 ms (p95 16.17), GPU total 13.24 ms. Zmierzona praca 3D wyjaśnia więc tylko ok. ¼ oczekiwania.
- Hipotezy do pomiaru (NOT PROVEN):
  - (a) praca D2D poza zakresem timestampów (realizacja geometrii, atlas glifów, bitmapy pośrednie FX/warstw);
  - (b) iGPU APU: wspólne pasmo pamięci i budżet mocy 3D/VCN, gdzie większe obciążenie 3D obniża przepustowość VCN;
  - (c) serializacja przy płytkim pierścieniu, czyli brak nakładania HUD N+1 z kodowaniem N;
  - (d) `ctx->Flush()` przed AMF (wcześniejszy eksperyment P2.A w kodzie: 16–23 ms/kl. przy nasyconej kolejce).
- Następny etap (osobne zadanie): krótki A/B na AMD z `frames.csv` (flush/create/submit/collect/inflight, `amf_input_full`), `TELEM_GENERIC_AMF_FLUSH=0`, głębokość pierścienia, timestamp obejmujący EndDraw. Bez zmian AMF/D3D11 w tej sesji.

## 10. Eksport potwierdzający

**BLOCKED / NOT TESTED.** Wymagany Generic D3D11 + GPU_D2D1 + amf_native na AMD, a ta maszyna ma tylko NVIDIA. Materiał RC1 i wynik `RC1_AMD_A_Pillow` są nieobecne. Zgodnie z AGENTS.md nie uruchamiano testu AMD na NVIDIA ani zastępczego eksportu. Brak nowego FPS.

Gotowe polecenie dla maszyny AMD, po skopiowaniu bieżących źródeł i DLL v2 (lub buildzie MSVC z bieżących źródeł):

```powershell
$dll=(Resolve-Path .\build\generic_gpu_hud_parity_20261118_clang_v2\telem_d3d11_generic.dll).Path
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor AMD -Dll $dll -Encoder hevc_amf -HudRenderer Direct2D -Video C:\GoPro\2026-11-02\GX010418.MP4 -Fit C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit -Layout <ten sam fabryczny layout RC1> -OutputDir .\results\RC1_AMD_B_Direct2D_parity -MaxFrames 120 -NoDebugDump
```

Nazwę enkodera AMF zweryfikować z `-CheckOnly` (harness odrzuca enkoder innego vendora).

## 11. Zmienione pliki

- `src/indicators/compositor.py` — ekstrakcja funkcji współdzielonych (Pillow bez zmian bitowych).
- `src/ffmpeg/nvidia_native_exporter.py` — `pillow_form_template`, `_build_pillow_semantic_indicators`, parametry opt-in, poprawki C/E/F/tytułu za znacznikiem.
- `src/ffmpeg/generic_gpu_hud.py` — konwersja Pillow-semantics, kolejność warstw, kanały wartości.
- `src/native/generic/d3d11_generic/tg_gpu_hud.cpp`, `tg_gpu_hud.h`, `telem_d3d11_generic.cpp` — kanał tekstu, pole 9, poprawka granic FX.
- Nowe: `tools/generic_gpu_hud_parity_probe.py`, `tests/test_generic_gpu_hud_pillow_semantics.py`.
- Nowy build: `build/generic_gpu_hud_parity_20261118_clang_v2/` (oraz pośredni `…_clang/`).
- Dowody: `Raporty/GENERIC_GPU_HUD_ALL_INDICATORS_VISUAL_PARITY/`; robocze: `scratch/gpu_hud_parity_20261118/`.

`git diff` tych plików obejmuje też zastane, niezatwierdzone zmiany użytkownika sprzed sesji. Moja zmiana = różnica względem kopii w `scratch/gpu_hud_parity_20261118/backup/`. Nic nie dodano do indeksu.

## 12. Ryzyko regresji

- NVIDIA Native: niskie (deskryptory bajtowo identyczne; zmiany C++ tylko w plikach Generic). Ścieżka Pillow: niskie (bitowa identyczność). AMD/Intel Native: niezmienione.
- Generic GPU HUD (opt-in, domyślnie OFF): zmiana zachowania zamierzona. Nowa DLL wymagana, bo stara bez `tg_hud_set_text_values` daje jawny błąd. Koszt setup rośnie o jeden przebieg `provider.frame()` po klatkach eksportu (formatowanie tekstu); przy długich eksportach do pomiaru.
- Build clang zamiast MSVC: test sprzętowy AMD/Intel tej DLL NOT TESTED.

## 13. Podsumowanie liczbowe

- Sprawdzone klucze wskaźników: **25** (+15 wariantów parametrów).
- Wykryte błędy: **13** (6 objawów RC1 sprowadzonych do 3 przyczyn głównych; łącznie z A–F i pozostałymi daje 13 pozycji).
- Naprawione: **9** — routing po `form`, tytuł z kluczem, brakujące teksty/wartości, zakres auto (A), warstwy (B), geometria pionowa (C), clamp FX 1080/720 (D), sufiks (E), kotwica tekstu bez etykiety (F).
- Nienaprawione: **4** — tekst z rotacją, wykres spoza FIT, cache osi wykresu, przesunięcie time_display.
- FPS: brak nowego pomiaru (eksport BLOCKED).

## 14. ntfy

**Potwierdzenie ntfy:** wysłano na temat **MalcerzPOP**, HTTP **200**, id **a6h8VogOTsA5**. Treść: status PARTIAL, 25 wskaźników, 13 wykrytych / 9 naprawionych błędów, eksport AMD BLOCKED, FPS RC1 bez nowego pomiaru, ścieżka raportu. Odpowiedź serwera: `GENERIC_GPU_HUD_ALL_INDICATORS_VISUAL_PARITY/ntfy_response.json`.
