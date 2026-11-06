# RAPORT — Generic D3D11 P2.F: liczba workerów HUD po wdrożeniu AVX2

**Status: SUKCES (pomiar) — polityka workerów NIE zmieniona (zostaje do 4 workerów).**

## Stan Git
- Katalog: `C:\_DEV\SportCamHUD-generic`, gałąź `feature/generic-d3d11-p2f-workers` z P2.E (`3fb1634`, natywny obrót Track-Up AVX2). Punkt powrotu: gałąź/commit P2.E.
- Zmiany kodu: **brak** (nie zmieniono `generic_hud_workers.py` ani `streaming.py`). Dodano tylko ten raport i dane w `Raporty/GENERIC_D3D11_P2F/`.
- Nic nie wypchnięte ani scalone. `C:\_DEV\SportCamHUD` nietknięty.

## Warunki
Ryzen 7 7730U / Vega gfx90c, GX010405.MP4 + 2026-10-28_06-42-44.fit, Generic D3D11, natywny AMF Main10 HLG, 4K, pełny HUD, O1 ON, O2 OFF, Track-Up AVX2 ON (domyślnie), jedyna zmienna: `TELEM_CPU_WORKERS`. Wszystkie przebiegi sekwencyjne, w jednej sesji (start 15:07, poza oknem 22:30–06:00), pod nadzorem `generic_d3d11_supervise.py` (PID, polecenie, postęp, CPU/GPU/RAM/VRAM, exit code, ffprobe). Wszystkie exit code 0, zero procesów osieroconych (pozostały tylko niezwiązany `http.server` z innego projektu).

## ETAP 1 — 4K / 1800 klatek (kolejność 2,3,4,4,3,2)
| przebieg | w | steady_fps_dll | wall (harness) | render/boot→end [s] | prywatna pamięć workerów (max) | drzewo (max) | min wolny RAM | paging avg [str/s] | CPU systemu | VCN | GPU 3D | producer gap p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| r1 | 2 | 32.59 | 73.6 | – | 1783 MB | 3895 | 10954 | 340 | 71.9 % | 80.9 | 57.6 | 26.7 ms |
| r6 | 2 | 33.01 | 75.4 | – | 1784 | 3894 | 10925 | 318 | 69.1 | 82.0 | 60.2 | 24.6 |
| r2 | 3 | 36.12 | 71.4 | 52.76 / 64.64 | 2652 | 4762 | 10621 | 377 | 84.8 | 87.7 | 73.1 | 12.4 |
| r5 | 3 | 36.62 | 72.0 | 52.54 / 64.38 | 2660 | 4773 | 10639 | 350 | 83.6 | 88.2 | 75.0 | 9.2 |
| r3 | 4 | 36.37 | 67.2 | 52.93 / 64.77 | 3538 | 5646 | 10208 | 384 | 93.1 | 87.7 | 75.5 | 0.95 |
| r4 | 4 | 36.42 | 66.8 | 52.74 / 64.62 | 3519 | 5630 | 10254 | 373 | 91.1 | 87.8 | 75.7 | 0.95 |

Średnie: 2w 32.80, **3w 36.37**, **4w 36.39** fps → 3w = 99.9 % wydajności 4w. FPS co 300 klatek (czasy dojścia do klatek 300…1500): 3w i 4w praktycznie identyczne (np. 9.4/17.4/25.6/34.4/42.6 s vs 9.8/17.4/25.6/34.3/42.6 s); brak spadku po klatce 619 przy 3 i 4 workerach (przy 2 workerach HUD zostaje wąskim gardłem: producer gap p95 ~25 ms).
Uwaga: czas „wall” z harnessu jest o ~4–5 s dłuższy dla 3w, ale czas renderu i boot→end są identyczne (52.5–52.9 s / 64.4–64.8 s); różnica powstaje po komunikacie „done” (zamknięcie procesu harnessu), nie w eksporcie. **Przyczyny nie wyjaśniono** (w ETAPIE 2 nie powtórzyła się).

## ETAP 2 — 4K / 6000 klatek (kolejność 3,4,4,3)
| przebieg | w | steady_fps_dll | render [s] | boot→end [s] | wall | workery priv. | drzewo | min wolny RAM | paging | gap p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| r1 | 3 | 35.61 | 170.7 | 182.6 | 190.8 | 2708 MB | 4819 | 10713 | 988* | 11.7 |
| r2 | 4 | 36.11 | 168.4 | 180.3 | 182.9 | 3596 | 6834 | 10129 | 374 | 0.99 |
| r3 | 4 | 36.06 | 169.1 | 181.1 | 184.1 | 3581 | 6820 | 10090 | 388 | 0.98 |
| r4 | 3 | 35.89 | 169.4 | 181.3 | 183.8 | 2712 | 5948 | 10500 | 425 | 9.9 |

\*pierwszy przebieg po ETAPIE 1 (zimna pamięć podręczna plików), nie powtarza się. Średnie: 3w 35.75, 4w 36.08 fps → **3w = 99.1 %**; czas renderu 170.0 s vs 168.7 s (+0.8 %). Zakres 3w (0.29 fps) jest większy niż 4w (0.06 fps) — różnica jest bliska szumu, ale ma stały znak w obu parach.

## ETAP 3 — 1080p / 300
Polityka domyślna wybiera **2 workery** (log: „HUD 1920x1080 below the 4K scaling threshold”). auto 73.14, 2w 73.74, 4w 74.09 fps — bez istotnej różnicy; MD5 identyczne. Polityka dla 1080p bez zmian.

## DPM / CPU / GPU
Z 3 workerami VCN 87–88 %, GPU 3D 73–75 % — jak z 4 workerami (87–88 / 75–76); zegar CPU 3.70–3.75 GHz (4w) vs 3.72–3.75 (3w). Eksport jest ograniczony przez GPU/VCN (producent HUD nie jest wąskim gardłem przy ≥3 workerach). Różnica 3 vs 4 to głównie zapas czasu producenta: gap p95 ~10–12 ms (3w) vs ~1 ms (4w). *Wniosek o mniejszym zapasie przy 3w jest interpretacją tych liczb, nie osobno zmierzonym faktem na innym HUD.*

## Pamięć
3 workery oszczędzają ok. 0.9 GB prywatnej pamięci workerów (2.65–2.71 vs 3.52–3.60 GB) i ok. 0.9–1.0 GB drzewa procesów (w ETAPIE 2 r4 do 0.9 GB). Wolny RAM nie spadł poniżej 10 GB w żadnym wariancie (28 GB RAM), brak wyjścia stron (pages output = 0), BufferError = 0.

## Ochrona obrazu i audio (MEASURED)
MD5 strumienia wideo (`ffmpeg -map 0:v:0 -c copy -f md5`) identyczne z baseline P2.E/P2.C dla wszystkich 13 przebiegów (2/3/4 workery): 4K/1800 `f411d1ef01ac`, 4K/6000 `13399a919b5f`, 1080p `55738738fa74`; MD5 audio zgodne z oryginałem (`9fd03aefae3d`, `979c656f76a5`, `28e04fd601a1`) → audio live-mux, bez ekstrakcji. ffprobe: HEVC Main 10, yuv420p10le, arib-std-b67 (HLG), 1800 klatek, AAC. Dane: `Raporty/GENERIC_D3D11_P2F/md5_all.json`. Kolejność klatek i telemetria wynikają z identycznego strumienia HEVC; osobnego porównania RGBA HUD/Golden nie powtarzano, bo kod renderujący nie został zmieniony (NOT TESTED osobno).

## Decyzja o polityce
Kryterium 98 % spełnione formalnie (99.9 % przy 1800, 99.1 % przy 6000), ale: (1) przy 6000 klatek 3w jest konsekwentnie o ok. 0.9 % wolniejsze i ma ~10 razy mniejszy zapas producenta; (2) oszczędność ~0.9 GB przy ≥10 GB wolnego RAM nie jest istotna na tym komputerze, a istniejący limit pamięci z P2.C i tak redukuje liczbę workerów, gdy RAM jest ograniczony; (3) wynik 3w dotyczy jednego sprzętu i jednego układu HUD. **Pozostawiono politykę P2.C bez zmian** (do 4 workerów, 2 dla <0.75×4K, `TELEM_CPU_WORKERS` nadpisuje). Użytkownik z mniejszym RAM może ustawić `TELEM_CPU_WORKERS=3` bez utraty FPS na tym sprzęcie.

## Regresja
Kod nie zmieniony, więc regresja ograniczona: testy jednostkowe 21 passed; 13 eksportów Generic 4K/1080p zakończonych exit 0 z poprawnym MP4; BufferError 0; brak osieroconych procesów. GUI, cancel/restart, CPU fallback, brak AMF, kontrolny AMD Native: **NOT TESTED w P2.F** (brak zmian kodu; wyniki z P2.E pozostają aktualne). NVIDIA/Intel: BLOCKED/niezmienione.

## Podsumowanie
| kryterium | wynik |
|---|---|
| FPS 2/3/4 (1800) | 32.8 / 36.37 / 36.39 — PASS |
| FPS 6000 (3 vs 4) | 35.75 vs 36.08 — PASS |
| MD5 vs P2.E | identyczne — PASS |
| audio live mux, Main10 HLG | PASS |
| zmiana polityki | brak (celowo) |

## Rekomendacja
Nie zmieniać domyślnej liczby workerów. Ewentualny kolejny etap (tylko na zlecenie): sprawdzić 3w na cięższym układzie HUD / słabszym CPU i wyjaśnić 4–5 s różnicy po „done” w harnessie przy 3w.
