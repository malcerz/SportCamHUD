# RAPORT — Generic D3D11 P2.D: profilowanie CPU HUD i pamięci

Status: **CZĘŚCIOWO** — diagnoza kompletna i zmierzona; zaprojektowana optymalizacja (cache transpozycji widgetów) jest bitowo identyczna, ale **nie daje mierzalnego zysku**, więc została usunięta ze wspólnego kodu. Domyślne zachowanie eksportu jest bez zmian (identyczne MD5 jak P2.C). Dodano opt-in instrumentację.
Znaczniki: **MEASURED**, **INFERRED**, **NOT PROVEN / NOT TESTED**.

## 1. Git

| element | wartość |
|---|---|
| katalog | `C:\_DEV\SportCamHUD-generic` (jedyny; brak nowych worktree/klonów) |
| gałąź | `feature/generic-d3d11-p2c-workers`, punkt wyjścia `0b05906` (tag `generic-p2c-2026-11-01` = 786b942 nienaruszony) |
| zmiany | tylko diagnostyka opt-in (patrz sekcja 8); DLL i backendy producentów bez zmian |
| push / merge | nie wykonano |

## 2. Odpowiedź: dlaczego HUD zwalnia po ~600 klatkach (MEASURED)

**Przyczyna: zawartość filmu — od klatki 619 mapa Track-Up zaczyna się obracać (kurs jest dostępny), a obrót Pillow BICUBIC kosztuje ~40–55 ms na klatkę.** Do klatki 618 kurs nie jest znany (`angle == 0` → szybka ścieżka bez obrotu).

| dowód | wynik |
|---|---|
| `track_map.base_render`, 4K/1800, 4 workery (mediana, kolejne 150 kl.) | 9 → 12 → 10 → 10 → **66** → 69 → 64 → 65 → 66 → 65 → 69 → 64 ms; pierwsza wolna klatka **619** |
| koszt całego renderu HUD (mediana / 300 kl.) | 62 / 71 / **118** / 115 / 114 / 118 ms (bin 600–900 skok o +47 ms) |
| cProfile klatek 800–880 (81 kl., w pracującym workerze) | `ImagingCore.transform` (afiniczny obrót BICUBIC mapy w `_rotate_track_up_viewport`): **50.6 ms własnego czasu na klatkę z ~127 ms (40%)**; w klatkach 300–380 tej funkcji praktycznie brak (1.6 ms) |
| niezależne krótkie testy ze świeżymi workerami (HUD klatek N…N+300, `TELEM_GENERIC_HUD_START_FRAME`) | N=0: **40.2 fps**; N=600: 33.3; N=1200: 32.4; N=3000: 32.3 — ten sam fragment jest wolny także od zera → **zawartość, nie stan procesu** |
| render HUD, świeże workery, mediana: klatki 100–400 / 800–1100 | 2w: **49.8 → 92.8 ms**; 3w: — → 102.4; 4w: **58.5 → 119.6 ms** |

Hipotezy z zadania:
- **A. czas działania programu** — nie (świeże workery na klatce 800 są od razu wolne).
- **B/C. konkretne miejsce filmu / zmiana mapy** — **TAK** (rotacja mapy od klatki 619). Pozostałe widgety nie rosną: najwyższy dodatkowy wzrost to `fit_curVpower_text` +0.7 ms, `fit_temperature_text` +0.7 ms.
- **D. wzrost pamięci/cache** — nie: pamięć osiąga plateau (sekcja 4).
- **E. konkurencja workerów** — częściowo: ten sam fragment (800+) kosztuje 92.8 ms (2w) vs 119.6 ms (4w) na klatkę, +29% (każdy worker ~115–135% CPU na wspólnych rdzeniach SMT); przepustowość nadal rośnie (4/119.6 ms > 2/92.8 ms). Dla fragmentu bez obrotu (100–400): +17%.
- **F. zegary** — dla CPU stabilne w trakcie przebiegów (ADL cpuclk 3.4–3.6 GHz, temperatura CPU 78–81 °C, `throttler_status`=1 stale, także gdy szybko); zmienny jest zegar VCN (patrz sekcja 6) — wpływa na FPS po stronie GPU, nie na czas renderu HUD. Nie wnioskuję o dławieniu termicznym: brak różnicy zegarów CPU między szybkimi i wolnymi fragmentami.

## 3. Profil per widget (MEASURED)

Instrumentacja: `TELEM_GENERIC_HUD_PROFILE=<prefiks>` (domyślnie wyłączona) — per klatka czas renderu i rozkład `breakdown` (istniejące liczniki widgetów), co 30 klatek pamięć workera, co 150 klatek rozmiary kontenerów/cache `src.*`, opcjonalnie `tracemalloc` i cProfile zakresu klatek. Narzut: **−0.8% FPS** (35.16 → 34.87 fps, 2 pary przeplatane 4K/1800).

Mediana ms/klatkę, 4K, 4 workery, klatki 0–300 → po obrocie mapy (kolejne przedziały 1500+):

| widget / moduł | przed obrotem | po obrocie |
|---|---|---|
| `track_map` (`moving_map.py` → `_rotate_track_up_viewport`) | 14.4 | **69.0** |
| `rotated_paste` (transpozycje ROTATE_180 17 widgetów) — wg cProfile 800–880 | ~14 (own, cProfile) | 11 |
| `speed_text` (gauge, `gauge.py`) | 7.4 | 7.5 |
| `fit_curVpower_text` | 1.8 | 5.9 |
| `fit_distance_text` | 3.8 | 4.5 |
| `compass`, `lean`, bary, wykresy | 3–6 każdy | bez zmian |
| `build_frame_data_ms` (telemetria) | <0.1 | <0.1 |

Inne szczegóły cProfile (klatki 300–380, bez obrotu, 85 ms): `transpose` 14.1 ms (17 wywołań), `paste` 6.3, `alpha_composite` 5.6, `copy` 4.4, `crop` 3.9, `Font.render` 3.8 ms. Żadna pojedyncza funkcja poza `transform` obrotu mapy nie przekracza ~16%.

## 4. Pamięć (MEASURED)

- Worker, prywatne MB (próbka co 30 zadań; 4K/6000, 4 workery): **634 → ~820 MB w pierwszych 120 zadaniach (~480 klatek), potem 850–905 MB bez trendu** do końca (klatka ~5900; ±25 MB wahań). Pamięć drzewa procesów (max): 5.8 GB (4K/300), 6.7 GB (4K/1800), 6.84 GB (4K/6000).
- Pierwotny „wzrost 0.3–0.4 MB/s" z P2.C to **faza rozgrzewania cache**: `_TEXT_INDICATOR_CACHE` (limit 512 wpisów, `src/indicators/text.py`) napełnia się do 512 w tym samym oknie 0 → ~450 klatek na workera (242 wpisów @ zadanie 150, 506 @ 450), a prywatna pamięć rośnie równolegle o ~215 MB; po osiągnięciu limitu rośnie już tylko jak szum. Limit istnieje — **brak nieograniczonego cache, nie wykryto wycieku** (INFERRED z korelacji; zawartość bitmap Pillow nie jest widoczna w `tracemalloc`).
- `tracemalloc` (4K/1800, tylko pamięć Pythona): ~10 MB śledzone; największy wzrost 8.8 MB w `gauge.py:1306` (80 obiektów, ograniczony). Natywna pamięć Pillow/NumPy/D3D11/sterownika **nie jest** objęta tym pomiarem.
- `_TEXT_METRIC_CACHE` (czcionki, 218–246 wpisów) stały po rozgrzaniu. `gc` liczba obiektów 52k → 57k (plateau).
- VRAM szczyt 930 MB (bez zmian). Dostępna RAM min. ~9–10 GB, pagefile 0.6%.
- SHM: poprawka `addressof` z P2.C działa — **0 linii `BufferError`** we wszystkich przebiegach P2.D (>40).
- Wniosek: pamięć = ograniczone cache + stały narzut; nie ma przesłanek do dodawania limitów ani czyszczenia (zgodnie z zasadą: nie czyścić co klatkę, nie wymuszać `gc`).

## 5. Powtarzalna praca HUD (MEASURED)

- Dla widgetów z cache tekstu ten sam obiekt bitmapy wraca w kolejnych klatkach: `speed_text` 99.3%, `fit_distance_text` 94.0%, `fit_temperature_text` 99.3%, `fit_solar_text` 99.3%, `fit_garmin_battery` 95.3%, `fit_gopro_battery` 98.0%; pozostałe mają nowy obiekt co klatkę (`fit_cadence_text` 1.3%, `fit_heart_rate_text` 0.5%, `track_map` 1.3%, `compass` 0%, `lean` 3%). Zawartość bitmap jest wypełniona w 60–100% (`speed_text` 39%), więc przycinanie do bbox nie daje wiele.
- **Pułapka (MEASURED):** `speed_text` (gauge) zwraca ten sam obiekt, ale **modyfikuje go w miejscu** (311 z 596 trafień miało inną zawartość). Pierwsza próba cache transpozycji kluczowana tożsamością obiektu dała więc różne klatki RGBA (19/28) i inne MD5 HEVC — dowód, że „ten sam obiekt" ≠ „ten sam obraz" dla gauge.
- 2% zmienionych kafli nie przekłada się na 98% oszczędności CPU: najdroższa praca (obrót mapy, transpozycje, kompozycja) zależy od wejść zmieniających się co klatkę (kurs, pozycja), a nie od liczby zmienionych kafli.

## 6. Optymalizacje

| # | pomysł | wynik |
|---|---|---|
| O-1 | cache transpozycji ROTATE_180 widgetów text/bar/segment_bar/time_display (tożsamość obiektu, Generic-only przez env w workerach) | **bitowo identyczny** (28 klatek RGBA w całym zakresie 0–1799 + MD5 HEVC `f411d1ef…` = P2.C), ale **brak zysku**: audit render p50 108.3 → 108.0 ms; 4K/300 39.41 → 39.54, 4K/1800 34.48 → 34.86 (+1.1%, w szumie), 4K/6000 32.88 → 31.70 (−3.6%, niższy zegar VCN 802 vs 831 MHz); decyzja: **usunięte** (zasada: optymalizacja bez poprawy pozostaje wyłączona; nie zostawiam martwego kodu we wspólnym kompozytorze) |
| O-2 | obrót mapy do mniejszego obszaru docelowego (przesunięty początek, −31% pikseli) | **odrzucone: nie jest bitowo identyczny** — 232 z 452 testowanych kątów różni się o 1 piksel (max 1) przez zaokrąglenia zmiennoprzecinkowe; zgodne z komentarzem w `_rotate_track_up_viewport` |

Dalsze tańsze zyski wymagają zmiany semantyki (np. obrót mapy na GPU, tak jak w ścieżce AMD Native — wynik nie jest bitowo równy Pillow BICUBIC) albo gruntownej przebudowy kompozytora (renderowanie przyrostowe) — **wymaga osobnej akceptacji** (sekcja 11).

## 7. Benchmark przed/po (MEASURED; baseline = `TELEM_GENERIC_HUD_ROT_MEMO=0`, opt = domyślne wtedy O-1; przeplatane)

Steady FPS DLL; 4K, Generic, natywny AMF Main10, 4 workery (polityka P2.C), O1 on, O2 off, VBR 40/50:

| test | baseline | O-1 | uwagi |
|---|---|---|---|
| 4K/300, 3 pary (BO OB BO) | 38.99 / 40.52 / 38.73 → **39.41** | 38.67 / 40.04 / 39.91 → **39.54** | brak różnicy |
| 4K/1800, 2 pary | 34.71 / 34.26 → **34.48** | 34.68 / 35.03 → **34.86** | +1.1%, w szumie |
| 4K/1800 + audit | 34.57 | 35.25 | render p50 108.3 vs 108.0 ms |
| 4K/6000, 1 para | 32.88 | 31.70 | VCN 831 vs 802 MHz; szum DPM |
| 1080p/300 | 73.73 | 74.10 | bez zmian |

FPS w kolejnych 600 klatkach (4K/6000): baseline 37.5 33.2 33.3 33.3 32.2 31.8 33.6 32.9 32.9 33.0; O-1 35.9 32.8 32.4 28.0 30.8 31.9 32.1 32.9 33.5 33.4.
Zegary VCN 800–866 MHz w tych przebiegach; jeden niezależny przebieg diagnostyczny 4K/6000 z profilerem miał przez ~100 s VCN 480–635 MHz i FPS 24 (zamiast 33) — **niski zegar VCN (DPM sterownika), nie HUD**; stąd wymóg przeplatania i ostrożność przy pojedynczych przebiegach.

## 8. Stan końcowy kodu (po usunięciu O-1)

Dodano wyłącznie opt-in diagnostykę (domyślnie bez efektu; narzut wyłączonej wersji nie wykryty — MD5 i FPS domyślnej konfiguracji identyczne z P2.C):
- `src/ffmpeg/hud_profile.py` (nowy) — profiler workera.
- `src/ffmpeg/shared_memory.py` — wywołania profilera w `render_frame_shm_job`, tylko gdy `TELEM_GENERIC_HUD_PROFILE` ustawione.
- `src/ffmpeg/streaming.py` — `TELEM_GENERIC_HUD_START_FRAME` (**tylko diagnostyka**, wymaga `generic_plan`; HUD klatek N… na niezmienionym wideo; wynik nie jest poprawnym eksportem).
- `tools/generic_d3d11_hud_profile_report.py` — agregacja; `tests/test_generic_d3d11_selection.py` (+1 test). `rotated_paste.py` i `compositor.py` — bez zmian względem HEAD.

## 9. Golden HUD, audio, eksport (MEASURED, konfiguracja domyślna po zmianach)

| kontrola | wynik |
|---|---|
| MD5 HEVC 4K/300 / 4K/1800 / 1080p/300 | `6aa18a13…` / `f411d1ef…` / `55738738…` — identyczne z P2.C |
| RGBA HUD, 28 klatek (0–3, 29–31, 100…1799, w tym 618–621) baseline vs O-1 | identyczne (O-1 już usunięte; wynik dokumentuje, że diagnostyka nie zmienia obrazu) |
| audio 4K/300 | MD5 `28e04fd6…` = źródło; live mux `-c:a copy`, brak ekstrakcji/cache/remuxu |
| profil/eksport | HEVC Main 10, `yuv420p10le`, `arib-std-b67`; liczba klatek 300/1800/6000 dokładna; VBR bez zmian |

## 10. Regresja (MEASURED)

| test | wynik |
|---|---|
| GUI `--test-first-preview` | PASS: pierwsza klatka 1.76 s, gotowe 10.36 s |
| Generic 4K / 1080p (2 workery wg polityki) | PASS (73.7 fps, 300 kl.) |
| cancel/restart | PASS: restart 150 kl. MD5 `a9f9c747…` = P2.A/B/C |
| CPU fallback, brak AMF | PASS (x265 Main10 HLG + audio) |
| awaryjne zabicie workera | PASS: render kończy się 0.5 s po zabiciu, brak procesów-sierot |
| błędne wejście | PASS: `rc=-20` ×3, potem poprawne 30 kl. |
| AMD Native (kontrola) | PASS: 300 kl., 37.78 fps (GUI), jak P2.C |
| `BufferError` | 0 |
| testy jednostkowe | 22 passed |
| zmiana layoutu / materiału / FIT oraz reset cache przy kolejnym eksporcie | **NOT TESTED** — P2.D nie dodaje żadnego cache ani stanu między eksportami (O-1 usunięte), więc zachowanie jest niezmienione względem P2.C; nie testowano osobno |
| NVIDIA / Intel Native | **BLOCKED** (brak sprzętu); pliki ścieżek producentów bez zmian |

Uwaga operacyjna: katalogi danych `D:\SCH_GENERIC_P2B`, `D:\SCH_GENERIC_P2C` i `D:\SCH_GENERIC_ARCHIVE` nie istnieją już na dysku D: (nie usuwałem ich w P2.D; raporty P2.B/P2.C zachowują kopie dowodów w `Raporty/GENERIC_D3D11_P2B|P2C/`; archiwum starych plików z konsolidacji — pliki testowych kopii P0 i przebudowana DLL — może być utracone).

## 11. Nierozwiązane i rekomendacja P2.E

1. **Obrót mapy Track-Up to jedyny dominujący koszt (~50 ms/klatkę po klatce 619, ~40% renderu HUD).** Opcje: (a) obrót na GPU w `telem_d3d11_generic.dll` (jak AMD Native: sampler z obrotem w kompozytorze; wynik nie będzie bitowo równy Pillow BICUBIC — **wymaga akceptacji tolerancji**), co przy 4 workerach przesunęłoby wąskie gardło z powrotem na GPU/VCN; (b) przy zachowaniu 0-diff: brak znanej tańszej metody (O-2 odrzucone).
2. Rozważyć, że po usunięciu obrotu z CPU zysk będzie ograniczony DPM (mniej pracy GPU ≠ szybciej na tym APU) — mierzyć razem z zegarami ADL.
3. `fit_cadence_text` i `fit_heart_rate_text` (duże bitmapy ~420k px, nowy obiekt co klatkę) oraz gauge `speed_text` mogłyby korzystać z cache wartości (dyskretna zmiana raz na sekundę), ale cache muszą uwzględniać mutację w miejscu (patrz sekcja 5) — projekt osobno.
4. Sterownik testowy `real_export.py` nie kończy się po błędzie renderu (naprawa poza zakresem).
5. Pełny klip (~39 700 klatek) nadal NOT TESTED; plateau pamięci potwierdzone do 6000 klatek.

PASS/FAIL: diagnoza przyczyny **PASS**; analiza pamięci **PASS**; profilowanie per widget **PASS**; optymalizacja z zyskiem **FAIL/niewdrożona** (brak mierzalnego zysku przy 0-diff); regresja **PASS**; NVIDIA/Intel **BLOCKED**.
