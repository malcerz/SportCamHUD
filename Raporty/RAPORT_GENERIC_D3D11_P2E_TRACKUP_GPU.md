# RAPORT — Generic D3D11 P2.E: obrót mapy Track-Up (CPU 0-diff, GPU)

Status: **SUKCES dla wariantu CPU, GPU NIE ZAIMPLEMENTOWANE (decyzja oparta na pomiarach)**.
Obrót Track-Up w workerach HUD wykonuje teraz natywna, **bitowo identyczna z Pillow** implementacja (AVX2, fallback skalarny). Obraz i strumień HEVC są identyczne, koszt obrotu spadł z ~48–52 ms do ~20 ms na klatkę. Wariant GPU nie został zbudowany: po poprawce CPU producent HUD przestał być wąskim gardłem (4 workery), więc GPU nie poprawiłby FPS, a z definicji nie dałby 0 diff.
Znaczniki: **MEASURED**, **INFERRED**, **NOT TESTED / NOT IMPLEMENTED**.

## 1. Git

| element | wartość |
|---|---|
| katalog | `C:\_DEV\SportCamHUD-generic` (jedyny; brak nowych worktree/klonów; oryginalny `SportCamHUD` nietknięty) |
| gałąź | nowa `feature/generic-d3d11-p2e-trackup` z `e3da431` (P2.D); powrót: `git checkout feature/generic-d3d11-p2c-workers` lub tag `generic-p2c-2026-11-01` |
| push / merge | nie wykonano |
| DLL backendów AMD/Intel/NVIDIA | nie ruszane; dodano nową `telem_trackup_rotate.dll` (Generic, bez zależności) |

## 2. Geometria Track-Up (analiza kodu `src/moving_map.py`, MEASURED rozmiary)

- `render_track_up` → `render()` składa kafelki OSM + trasę (rysowaną na siatce kafelków, więc **obraca się razem z mapą**) + kropkę markera (przy `marker_style=dot` rysowana **przed** obrotem na obrazie north-up, obraca się z mapą) w kwadracie roboczym `working = ceil(output·√2)` (4K: output **692 → working 979**, `offset = 143`).
- `_rotate_track_up_viewport`: kąt = `heading % 360` (kurs dostępny od klatki 619; `None` → 0 → szybka ścieżka bez obrotu; 0/90/180/270 → `rotate()` bez interpolacji). Obrót wokół środka obrazu roboczego (489.5, 489.5), macierz odwrotna ze współczynnikami zaokrąglonymi do 15 cyfr jak w `Image.rotate`, **BICUBIC**, poza obrazem źródłowym kolor wypełnienia **(30,30,30,255)**, wynik przycinany do centralnego okna 692×692. Marker kierunkowy (`directional`) jest malowany dopiero po obrocie w przestrzeni wyjściowej. Przezroczystość: Pillow dla RGBA wykonuje transformację na obrazie **premultiplikowanym `RGBa`** (konwersja tam i z powrotem). Pozostałe widgety HUD nie obracają się z mapą; mapa jest nakładana jak inne widgety (`rotated_paste`, ROTATE_180 kanwy).
- Koszt (MEASURED, 979→692, jedna klatka): Pillow cała funkcja 48.2 ms, z czego sama `transform` 41.6 ms; konwersje `RGBA↔RGBa` ~2.1 + 3.5 ms. Źródła kosztu: **interpolacja BICUBIC na 4 pasmach** w dużym obszarze docelowym 835×835 (z czego tylko 692×692 jest używane = 69%); alokacje/kopie są drugorzędne (~5 ms).
- P2.D wykazał, że przesunięcie początku obszaru docelowego w Pillow (mniejszy prostokąt) zmienia piksele (232/452 kątów) — dlatego nie użyto `Image.transform` na mniejszym prostokącie.

## 3. Etap A — obrót CPU, 0 różnic (MEASURED)

Źródło Pillow (`Geometry.c`, v12.3.0) jest w pełni jawne: `affine_transform` (`xin = a0*(x+0.5)+a1*(y+0.5)+a2`), `bicubic_filter32RGB` (makro `BICUBIC`, obcięcie `(UINT8)v`, brak zaokrąglania, odrzucenie poza obrazem). Zaimplementowano **tę samą sekwencję operacji zmiennoprzecinkowych**, ale liczoną tylko dla okna 692×692 przy zachowaniu **oryginalnych współrzędnych pikseli** (dzięki temu nie ma przesunięcia zaokrągleń, które psuło wariant z mniejszym rysunkiem).
- `src/native/generic/trackup_rotate/trackup_rotate.cpp` (skalarny, bez FMA) i `trackup_rotate_avx2.cpp` (4 pasma = 4 tory `double`, jawne intrinsiki `mul/add`, ta sama kolejność działań; wybór po `cpuid`). Budowa: `tools/build_generic_trackup.py` → `runtime/generic/bin/telem_trackup_rotate.dll`.
- Python: `moving_map._fast_rotate_function()` (ładowana leniwie; tylko gdy `TELEM_HUD_TRACKUP_FAST=1`); `RGBA→RGBa` (Pillow) → jądro → `RGBa→RGBA` (Pillow). Brak DLL / błąd ładowania → ścieżka Pillow (ten sam obraz, test jednostkowy).
- **Gating tylko Generic:** `streaming.py` ustawia `TELEM_HUD_TRACKUP_FAST=1` w środowisku przed utworzeniem puli HUD **wyłącznie** gdy `generic_plan is not None` i `TELEM_GENERIC_TRACKUP_FAST != 0`, i przywraca w `finally`; AMD/Intel/NVIDIA Native i CPU x265 nie widzą zmiany (test jednostkowy pilnuje bramki).

Dokładność (porównanie bajt-po-bajcie z `_rotate_track_up_viewport`, losowa mozaika RGBA z losową alfa):

| zestaw | kąty | różnice |
|---|---|---|
| 692 (4K) | 171 + 151 | **0** |
| 346 | 1551 + 451 | **0** |
| 173 | 1551 + 351 (kernel skalarny) | **0** |
| 1000 | 201 + 111 | **0** |
| kąty krańcowe | 0.0001, 359.9999, 90, 180, 179.9999, 180.0001, 45, 270.5, −33.3, −359.99, 720.25 | **0** |
| pełny eksport 4K/1800: 28 klatek RGBA HUD (0–3, 29–31, 100, 250, 400, 500, 600, **617–622**, 640, 700, **800**, 850, 1000, **1200**, 1400, 1600, 1750, 1799) | — | **0 bajtów różnicy**, liczba różnych pikseli 0, max diff kanału 0, MAE 0, 0% powierzchni |
| strumień HEVC (MD5) | 4K/1800 `f411d1ef…`, 4K/6000 `13399a91…`, 1080p `55738738…`, 4K od klatki 700 `d4a39673…` | **identyczne** dla CPU Pillow i natywnego |

Klatka 3000 jest objęta eksportem 4K/6000 (identyczny MD5 całego strumienia, czyli także klatek 619…5999 i przejść kąta przez 0°/360°); osobny zrzut RGBA klatki 3000 nie był robiony. Obraz poglądowy: `Raporty/GENERIC_D3D11_P2E/hud_frame800_fast_preview.png`; różnica klatki 800 = 0 (`diff_frame800_fast_vs_pillow_ALL_ZERO.png`).

Mikro-koszty (MEASURED): jądro AVX2 692×692 **11.9 ms**; narzut Pythona (RGBa, `tobytes`, `frombuffer`+konwersja) ~7.6 ms; razem **20.4 ms** (Pillow 48–52 ms).

## 4. Etap B — obrót GPU: NIE ZAIMPLEMENTOWANY (decyzja)

Warunek zadania („jeśli CPU nie daje odpowiedniego przyspieszenia") nie zachodzi: po poprawce CPU
- opóźnienie producenta HUD p95 spada z 11.9–13.7 ms do **0.9–1.0 ms** (4 workery) — producent przestaje być ograniczeniem;
- FPS 4K z 4 workerami jest ograniczony przez GPU/VCN (3D 74%, VCN 88%, zegar VCN 858–866 MHz).
Obrót na GPU nie poprawiłby FPS 4-workerowego (dodałby pracy na 3D), nie byłby bitowo identyczny z Pillow BICUBIC (float32 na GPU, inne zaokrąglanie), wymagałby rozdzielenia mapy od kanwy HUD przy zachowaniu kolejności nakładania (mapa jest jednym z wielu widgetów w `compose_overlay`) i akceptacji wizualnej. **Rekomendacja: nie włączać i nie rozwijać GPU Track-Up** — przy 0-diff CPU jest wystarczający. NOT IMPLEMENTED; brak różnic obrazu do przedstawienia.

## 5. Benchmark (MEASURED; przeplatane; harness `generic_d3d11_ab_bench.py`)

Warunki: Generic D3D11, natywny AMF Main10 HLG, VBR 40/50, 4 workery (polityka P2.C), O1 on, O2 off, pełny HUD, `GX010405` + FIT; „CPU" = `TELEM_GENERIC_TRACKUP_FAST=0` (Pillow), „native" = domyślne. 12:55–13:50, poza oknem oszczędzania.

| test | CPU Pillow | native | zmiana |
|---|---|---|---|
| 4K/300 od klatki 700 (3 pary, HUD z kl. 700+ — diagnostyka, nie poprawny eksport) | 32.56 / 30.93 / 35.66 → **33.05** | 35.44 / 35.11 / 36.25 → **35.60** | **+7.7%** |
| 4K/1800, 4w (3 pary) | 36.59 / 36.62 / 36.62 → **36.61** | 36.61 / 36.70 / 36.61 → **36.64** | 0% (ogranicza GPU/VCN) |
| 4K/1800, **2 workery** (policy fallback przy mało RAM) | 29.22 | **33.26** | **+13.8%** |
| 4K/6000, 4w | 35.21 | **35.86** | +1.8% |
| 1080p/300 | 72.69 | 73.80 | +1.5% |
| 4K/1800 audit: czas renderu HUD p50 (workerów) | 100.3 ms | **88.0 ms** | −12.3 ms |
| opóźnienie producenta p95 (4K/1800, 4w) | 11.9–13.7 ms | **0.9–1.0 ms** | |
| zajętość workerów (audit) | 86% | 80% | |

FPS w kolejnych 300 klatkach, 4K/1800 (średnia 3 par): CPU 39.0 37.3 37.2 34.9 36.4 35.7; native 38.7 37.4 37.7 34.7 37.3 34.4 (różnice w szumie; limit GPU). 4K/6000 co 600 kl.: CPU 37.95 35.87 35.56 36.34 35.19 32.49 35.36 35.78 35.37 35.80; native 38.21 35.83 35.78 35.95 35.92 35.60 36.29 35.64 35.90 35.70 (**równiejszy, bez zapadu do 32.5**).

Zasoby (średnie): 4K/1800 4w — 3D 70.5% → 74.4%, VCN 87.7% → 87.9%, zegar VCN 851–856 → 861–866 MHz, CPU 87% → 91%, VRAM 917 MB (bez zmiany), prywatna pamięć drzewa 6760 → 6751 MB, min. wolna RAM 10.2 GB, pierwsza klatka 2019 → 1954 ms, flush p50 11.3 → 11.5 ms, kompozycja 0.02 ms. 2 workery: 3D 41% → 54%, VCN 78.6% → 81.8%, zegar VCN 744 → 830 MHz (szybszy producent podnosi też zegar GPU — zgodnie z obserwacją DPM z P2.B). Koszt GPU i upload tekstury HUD bez zmiany w ścieżce D3D11 (rośnie tylko czas oczekiwania DLL, bo producent nadąża).

Interpretacja (INFERRED): z szybszym obrotem 4 workery osiągają limit GPU/VCN, a zysk widać tam, gdzie HUD jest wąskim gardłem — 2 workery, krótkie fragmenty po klatce 619 i słabsze CPU. Otwiera to możliwość tańszej polityki workerów (3 zamiast 4 przy ograniczonym RAM) — **nie zmieniano polityki P2.C** i nie mierzono 3 workerów w P2.E.

## 6. Audio, Main10 HLG, eksport

Audio live-mux z oryginalnego MP4 (`-c:a copy`), MD5 audio = źródło (`28e04fd6…` / `9fd03aef…` / `979c656f…` dla 4K/6000) we wszystkich przebiegach; brak ekstrakcji, WAV/AAC, cache, wtórnego remuxu. Wideo: HEVC Main 10, `yuv420p10le`, `arib-std-b67`, dokładna liczba klatek (300/1800/6000), VBR i QP bez zmian (strumień identyczny).

## 7. Regresja (MEASURED)

| test | wynik |
|---|---|
| start GUI | PASS: pierwsza klatka 1.75 s, gotowe 9.93 s |
| eksport 4K / 1080p | PASS |
| cancel/restart | PASS: restart MD5 `a9f9c747…` (= P2.A–D) |
| CPU fallback, brak AMF | PASS (x265 Main10 HLG + audio), natywna rotacja nieaktywna (brak `generic_plan`) |
| AMD Native (kontrola) | PASS: 300 kl., 37.70 fps GUI; kod wspólny `moving_map.py` zmieniony tylko za bramką env, której AMD nie ustawia |
| awaryjne zabicie workera | PASS: render kończy się 0.5 s po zabiciu, brak sierot |
| błędne wejście | PASS (`-20` ×3, potem poprawne otwarcie) |
| `BufferError` | 0 |
| testy jednostkowe | 25 passed (+ dokładność względem Pillow, bramka Generic, fallback bez DLL) |
| NVIDIA / Intel Native | **BLOCKED** (brak sprzętu); ich ścieżki nie ustawiają bramki |
| layout/FIT/materiał, reset między eksportami | **NOT TESTED** osobno (brak nowego cache; przełącznik środowiska jest przywracany w `finally`) |

## 8. Zmienione pliki

`src/moving_map.py` (ścieżka natywna + fallback), `src/ffmpeg/streaming.py` (bramka Generic), `src/native/generic/trackup_rotate/*.cpp`, `runtime/generic/bin/telem_trackup_rotate.dll` (force-add, jak inne DLL), `tools/build_generic_trackup.py`, `tools/generic_trackup_exactness.py`, `tests/test_generic_d3d11_selection.py`, `docs/GENERIC_D3D11_BUILD.md`, dowody w `Raporty/GENERIC_D3D11_P2E/` (JSON/CSV, logi, mikro-pomiary, parytet SHA-256 RGBA, obrazy).

## 9. Ryzyka i nierozwiązane

1. Bit-dokładność względem Pillow 12.3.0 jest weryfikowana testami (kąty, rozmiary, eksport 4K/6000); po aktualizacji Pillow (zmiana `Geometry.c` / konwersji RGBa) trzeba powtórzyć `tools/generic_trackup_exactness.py`. Test jednostkowy to wychwyci.
2. Zakłada kompilator bez kontrakcji FMA: dla MSVC `/O2`, `/arch:AVX2` tylko z jawnymi intrinsikami — potwierdzone 0 różnic. Przebudowa innym kompilatorem wymaga powtórzenia testu.
3. Narzut Pythona (~7.6 ms: konwersje RGBa/kopie) można zmniejszyć przeniesieniem premultiplikacji do jądra (musi odtworzyć `MULDIV255` Pillow) — nie robiono.
4. NVIDIA/Intel: BLOCKED. Pełny klip (~39 700 klatek): NOT TESTED.

## 10. Rekomendacja

- **Włączyć natywny obrót CPU** (jest domyślnie włączony tylko dla Generic; zero różnic obrazu, zero wzrostu pamięci).
- **Nie włączać / nie rozwijać GPU Track-Up** w tym etapie: brak potrzeby, brak zysku przy 4 workerach, wynik nie byłby identyczny.
- Kolejny krok (bez rozpoczynania P2.F): rozważyć ponowny pomiar polityki workerów (3 vs 4) z nowym kosztem HUD oraz ewentualną redukcję narzutu Pythona.

PASS/FAIL: dokładność obrazu **PASS**; FPS długiego eksportu **PASS (nie gorszy; +1.8% 4K/6000, +13.8% przy 2 workerach)**; pamięć **PASS**; regresja **PASS**; GPU Track-Up **NOT IMPLEMENTED (nie uzasadnione)**; NVIDIA/Intel **BLOCKED**.
