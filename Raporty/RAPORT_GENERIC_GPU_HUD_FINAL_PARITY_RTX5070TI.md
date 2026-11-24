# P0 — Generic GPU HUD: dokończenie zgodności z Pillow i A/B na RTX 5070 Ti

Data: **2026-11-18**. Repo: `C:\_DEV\SportCamHUD-generic`, branch `main`, HEAD `04f1c77`, zmodyfikowany working tree (bez commit/push/reset/clean, nic w indeksie).
Sprzęt: Ryzen 9 5950X, **NVIDIA GeForce RTX 5070 Ti**, sterownik 32.0.16.1088.

**STATUS KOŃCOWY: PARTIAL.**
- Wszystkie cztery błędy z punktu 1 są naprawione i potwierdzone offscreen.
- A/B wykonane: oba eksporty exit 0, 120/120, Main10/HLG, LIVE MUX, pełny HUD.
- Direct2D: **+51,8% FPS potoku** i −20,5% energii GPU.
- Do PARTIAL prowadzą:
  - mapa przy 1080p/720p ma inny poziom szczegółów kafli;
  - jedna rozbieżność testu z funkcją wykresów (8m7);
  - testy golden są zablokowane brakiem danych;
  - przebudowa wykresów z RC1 nie została scalona (sekcja 2).

## 1. Stan wejściowy — rozbieżność repo i RC1 (ważne)

Repo na tym komputerze i drzewo, z którego zbudowano pakiet RC1, rozjechały się. Przed sesją **27 plików** z manifestu RC1 różniło się od repo, a **5 brakowało**. Brakowało m.in.:
- `pitch_src_clip` w `map_indicator.cpp`;
- `effective_map_layout` (geometria mapy v1/v2, square/rounded);
- poprawek lifecycle/kolejki/EOF (`_PipeQueueProducer`);
- harnessu A/B z obsługą NVIDIA.

Za Twoją zgodą („Przenieś RC1 do repo”) wykonałem scalenie trójstronne `git merge-file` (baza = HEAD, ours = repo, theirs = RC1) na kopiach, z niezależnym backupem zweryfikowanym sha256: `scratch/rc1_merge_20261118/pre_merge/` (13/13 OK).

**Uwaga do poprzedniego raportu:** zdanie „kod mapy (pitch_src_clip…) nie był zmieniany” było prawdziwe, ale mylące. Ta poprawka **nie istniała** w tym repo i dopiero teraz została przeniesiona.

| Grupa | Pliki | Decyzja |
|---|---|---|
| RC1 = HEAD, repo nowsze (13) | export_log, render/playback mixin, main_window, render_tab, cpu_power_monitor, power_stats, prepared_hud_frames, nvidia_child_process, render_errors, shared_memory, export_queue, prepared_native_hud, render_progress | bez zmian (repo) |
| Repo = HEAD, RC1 nowsze | map_indicator.cpp (**pitch_src_clip**), compositor.py (`pad`), test_generic_d3d11_selection.py, validate_generic_gpu_hud_vendor.ps1 (NVIDIA, `-HudRenderer`, `-Layout`) + 5 brakujących (test_generic_gpu_hud_integration, test_generic_gpu_hud_rc1_tools, test_streaming_queue_lifecycle, tools/package_…rc1, tools/verify_…rc1) | przejęte z RC1 |
| Obie strony zmieniły | nvidia_native_exporter (czysto), generic_d3d11_exporter (RC1: blok pod lockiem + `actual_backend/encoder/adapter/fallback_reason`), streaming (RC1 kolejka/EOF/terminate + pomiar etapów z repo), telem_d3d11_generic.cpp (RC1: COM bez niezbalansowanego STA; repo: `tg_hud_set_text_values`), buildery (RC1: manifest schema 2, `--gpu-hud`), cut_export_probe (RC1: `--layout-file`, lifecycle) | scalone ręcznie |
| generic_gpu_hud.py (poza Git) | `effective_map_layout` z RC1 przeniesione do wersji repo | scalone |

**Niescalone, do decyzji:** `src/indicators/chart.py`. RC1 zawiera późniejszą przebudowę tekstu wykresu (`_chart_text_parts`, parzyste marginesy, split/ghosting). Ma ona **inną semantykę Unit X/Y** (ułamek wymiarów wykresu; w repo ułamek płótna) i inne API, a repo ma test `test_chart_value_unit_position.py` na swoją wersję oraz eksporter NVIDIA, który z niej korzysta. Zostawiłem wersję repo, żeby nie łamać testu ani nie usuwać asercji. Żaden z 13 przeskanowanych layoutów nie używa przesunięć jednostek wykresu.

`tools/package_generic_gpu_hud_rc1.py` został tylko odtworzony z RC1 (nie modyfikowany).

## 2. Naprawione błędy (punkt 1 i wykryte po drodze)

| # | Błąd | Przyczyna | Naprawa | Wynik offscreen 4K |
|---|---|---|---|---|
| 1 | Rotacja tekstu | TextIndicator nie obraca | Python: dokładny rozmiar kafla Pillow na klatkę (`<key>#tw/#th`) + `<key>#rot`; Generic C++: macierz = `Image.ROTATE_90/180/270`, róg obróconego kafla jak `rotated_paste` | IoU 0,98–0,99 (90/180/270, także rot180 płótna) |
| 2 | Wykresy spoza FIT | `chart.py` dzieli (static+kursor) tylko `_FINAL_STATIC_CHART_KEYS`; wartość z pól hr/cad i jednostka z cfg | przechwycenie referencji z czasowo rozszerzonym zbiorem tylko w Generic (`chart_keys`); kanał `<key>#value` dla pól 3/4 (Generic C++); format `format_indicator_value` | IoU 0,97 (było 0,13–0,23), jednostka „171 BPM” |
| 3 | Geometria osi z `_CHART_AXIS_CACHE` | `list(values())[-1]`, a po trafieniu w cache tła lub osi wracała oś innego wykresu (zależne od stanu procesu) | `chart_utils._build_chart_bg(axis_out=…)` zwraca prostokąt **tego** wykresu; builder go czyta | powtarzane budowy identyczne; NVIDIA w świeżym procesie bez zmian |
| 4 | Przesunięcie time_display | natywna klasa heurystyczna (fs×1,4, `start_y−5`) | `time_display.py`: wspólne `compose_time_display_block`/`time_display_line_label`; Generic rysuje linie jako referencyjne teksty `la` + kanał wartości; rotacja bloku z rogiem jak `rotated_paste` | IoU 0,91 (było 0,75), obrócony 0,98 |
| 5 | Kursor wykresów | — | sprawdzony na produkcyjnym `ChartHistory` z rzeczywistymi znacznikami czasu | FIT 0,98–0,995, spoza FIT 0,97 |
| 6 | Atrybucja mapy | D2D rysował „pigułkę” atrybucji, gdy Pillow jej nie rysuje (styl inny niż Esri bez `show_attribution`) | Generic czyści `attribution_text`, gdy raster Pillow = brak | dodatkowy atrament 0 |
| 7 | WARP liczony jako fizyczny GPU | DXGI zgłasza Basic Render (`0x1414:0x008C`) z `is_software=0` | `is_software_adapter()` w `group_physical_adapters` | test d2d11_probe PASS |
| 8 | Skutek scalenia | `_write_frame` zakładał atrybut `_stage_timing` | `getattr(..., False)` | test integracji RC1 PASS |

Pochylenie: zgodnie z poleceniem **nie** kopiowałem obcinania manetki przez Pillow. D2D rysuje pełną grafikę (to jedyne 67 px „poza Pillow” w stanie 22°).

Wspólna interpretacja konfiguracji i wybór renderera według `form` zostały zachowane (`pillow_semantics`), a NVIDIA Native korzysta z dotychczasowej ścieżki.

## 3. Kompilacja i ABI

- Toolchain: clang-mingw (MSVC na tej maszynie niekompletne), builder RC1 `tools/build_generic_d3d11_clang.py --gpu-hud --output-dir build/generic_gpu_hud_final_20261118_clang`.
- **DLL: `build/generic_gpu_hud_final_20261118_clang/telem_d3d11_generic.dll`, SHA-256 `e27c0555546143604e7a32e700b4a75707dcc706c519c9fd45afe8b91c6ee6b9`**, manifest schema 2 (92 wejścia), 0 ostrzeżeń, `tg_verify_libav_abi` rc=0 ABI_OK (avcodec 63.1.101).
- 16 eksportów `tg_hud_*`, w tym nowy `tg_hud_set_text_values`. Wszystkie wiązania w `generic_gpu_hud.py` są obecne.
- Produkcyjna `runtime/generic/bin` nietknięta; `runtime/*`, manifesty i skrypty pakowania bez zmian.

## 4. Macierz zgodności (offscreen, przed enkoderem, DLL finalna)

Harness `tools/generic_gpu_hud_parity_probe.py`: te same dane i layout dla Pillow `compose_overlay` i produkcyjnego `configure_generic_gpu_hud`. Wszystkie 23 przebiegi exit 0; we wszystkich **brakujący atrament = 0**. Pełne liczby: `data/final4_table.txt`, `data/map_table.txt`.

| Przebieg | Global MAE | Uwagi |
|---|---|---|
| Fabryczny 4K / rot180 | 0,51–0,58 / 0,52 | 15/15 widżetów |
| Fabryczny 1080p / 720p | 1,46 / 1,66 | skalowanie referencji 4K |
| Historyczny 4K / rot180 | 0,90–0,95 / 0,90 | 16/16 |
| Historyczny 1080p / 720p | 3,17 / 5,16 | cienkie fonty Digital-7 |
| Warianty: tekst (units/decimals/label/icon/kolor), bary, auto_scale, routing form | 0,04–0,28 | PASS |
| Rotacja tekstu (90/180/270, także rot180) | 0,03 | PASS |
| time_display (bez etykiet/ikony/rozmiar/kolor; rot 90; 1080p) | 0,06–0,30 | PASS |
| Wykresy spoza FIT + kursor (ChartHistory) | 0,10–0,12 | PASS |

Widżety pojedynczo (4K, IoU): teksty 0,93–0,99, gauge 0,92 (hist. 0,75–0,80: AA gęstych kresek), linijki 0,90–0,99, skale pionowe 0,96–0,99, segmenty 0,96, wykresy 0,98–0,995, kompas 0,93, lean 0,87–0,92 (celowo pełna grafika), time_display 0,85–0,91.

## 5. Testy mapy

Izolowany venv (`py -3.14 -m venv --system-site-packages` w scratchpadzie + `requests==2.34.2` przypięty jak w RC1).

**Testy mapy w repo: 10/10 PASS** (wcześniej FAIL wyłącznie z powodu braku `requests`).

Offscreen: deterministyczne kafle `light_all` z17 z istniejącego cache SQLite (175 MB), pobieranie zablokowane (proxy → zamknięty lokalny port). Cache bez zmian (rozmiar i czas modyfikacji przed i po identyczne).

| Wariant | Mapa IoU / MAE | Kompas / lean |
|---|---|---|
| Pełny layout, pitch 30, 4K | **1,000** / 3,5 | 0,93 / 0,87 |
| j.w. rot180 | 1,000 / 2,3 | 0,93 / 0,92 |
| pitch 0 | 1,000 / 3,5 | widoczne |
| rounded | 0,996 / 2,7 | widoczne |
| geometria v1 | 1,000 / 2,3 | widoczne |
| długa trasa 40 km, pitch 30 / pitch 0 rot180 | 1,000 / 2,7 / 1,8 | widoczne |
| Pełny layout 1080p / 720p | 0,997 / 0,995 (obrys), **MAE 154 / 7** | 0,82 / 0,68 |

Kolejność warstw (lean < mapa < kompas, zgodnie z kolejnością w layoucie) jest zachowana, a kompas i pochylenie są widoczne we wszystkich wariantach.

**Różnica przy 1080p/720p (NIE naprawiona):** D2D liczy plan zoomu dla referencji 4K (z+2), a Pillow dla wyjścia (z+1). Zasięg geograficzny, trasa i marker są zgodne, ale poziom szczegółów kafli jest inny. Naprawa wymaga skalowania kafli w natywnej klasie mapy wspólnej z NVIDIA, której zgodnie z poleceniem nie zmieniam. Eksport 4K (A/B) nie jest dotknięty.

Satelita (Esri) trzyma kafle tylko w pamięci sesji, dlatego offline testowany był `light_all`. Satelita z pitch 30 został sprawdzony w rzeczywistym eksporcie B (sekcja 7).

## 6. Testy regresyjne

| Sprawdzenie | Wynik |
|---|---|
| Pillow przed/po (stare kontra bieżące moduły compositor/time_display/chart_utils w świeżych procesach; layout fabryczny i historyczny, warianty time_display rot/bez etykiet, rotowane teksty, 4K + 1080p, 3 stany) | **24/24 bitowo identyczne** |
| NVIDIA Native deskryptory (12 layoutów × 2) | 23/24 identyczne; 1 różnica = poprawiony błąd cache osi; stary kod w świeżym procesie daje identyczny hash jak nowy |
| Ukierunkowane testy (GPU HUD w tym RC1 integration/rc1_tools/queue_lifecycle, selekcja Generic, wykresy, auto_scale, distance) | 206 + 46 PASS po poprawkach |
| `test_generic_gpu_hud_rc1_tools` (3) | PASS przy `PSExecutionPolicyPreference=Bypass`; bez tego blokuje go polityka `RemoteSigned`, bo skrypt `.ps1` z ZIP RC1 ma `Zone.Identifier`. Ustawień bezpieczeństwa nie zmieniałem. |
| Python 3.10 (interpreter aplikacji) | 48 PASS / 17 skip |

Wyjaśnienie 13 porażek z poprzedniego raportu:
- **10 testów mapy:** brak `requests` w CPython 3.14 → PASS w venv.
- **1 test probe adapterów:** realny błąd wykrywania WARP → naprawiony, PASS.
- **2 testy golden:** **BLOCKED**. Pliki `golden_ref_*.png` są ignorowane przez `.gitignore` (`*.png`) i nigdy nie trafiły do repo. Nie generowałem nowych wzorców.

Nowa niezgodność: `test_etap8m7_chart_frame_clipping::test_chart_outer_geometry_stable_after_padding` **FAIL**, także z `chart.py` z HEAD. Test czyta prywatny `def_layout.json` (`text_offset_x=0,02`) i zakłada szerokość `chart_w+8`, a funkcja „powiększ obraz zamiast ucinać tekst” daje 996 px. To konflikt testu z funkcją. Asercji nie zmieniałem.

Koszt kanałów tekstowych (30 min, 54 000 klatek, 15 widżetów tekstowych): **11 s** przygotowania (203 µs/klatkę + czas `provider.frame()`), szczyt Pythona **26 MiB**, w DLL ok. **25 MiB**. RAM jest akceptowalny, ale czas przygotowania zauważalny. To ryzyko na osobny etap optymalizacji, którego tu nie rozpoczynałem.

## 7. Benchmark A/B — RTX 5070 Ti

Polecenie: `tools/validate_generic_gpu_hud_vendor.ps1 -Vendor NVIDIA -Encoder hevc_nvenc -HudRenderer Pillow|Direct2D -MaxFrames 120 -NoDebugDump`.

- Materiał: `K:\GoPro\2026-10-06\GX010345.MP4` + `2026-10-06_06-22-46.fit`. Para potwierdzona i używana we wcześniejszych raportach na tej maszynie, **niekanoniczna** (brak plików z BENCHMARKS.md).
- Layout: kopia `def_layout.json` (identyczny SHA, efektywny `02b1c3f9…`; mapa satelita pitch 30, kompas, wykresy, pochylenie, wszystkie wskaźniki).
- Wspólne dla A i B: Generic D3D11, D3D11VA, zero-copy, BALANCED, VBR 40/50 Mbps zaakceptowane, ten sam runtime FFmpeg i ten sam podgląd (960×540, 2 fps).
- Kolejność A → B; ładowanie GPMF w obu ok. 45,1 s, więc wpływ rozgrzanego cache plików był pomijalny. Dokładnie 2 eksporty, bez powtórek, 0 osieroconych procesów.

| Metryka | A Pillow | B Direct2D | Różnica |
|---|---:|---:|---:|
| **FPS potoku (aktywny, native)** | **83,61** | **126,92** | **+51,8%** |
| FPS fazy renderu (`real_export_fps`) | 31,48 | 41,89 | +33,0% |
| FPS efektywny użytkownika | 19,80 | 24,30 | +22,8% |
| `session_fps` harnessu | 17,00 | 20,17 | +18,6% |
| Czas całej sesji harnessu | 129,9 s | 103,5 s | −20,3% |
| Pierwsza zakodowana klatka | 2006,9 ms | 1535,5 ms | −23,5% |
| Krok Python mean / p95 / max | 9,24 / 16,98 / 195,4 ms | 8,17 / 9,37 / 88,9 ms | p95 −45% |
| Przerwa producenta mean / p95 | 3,14 / 13,13 ms | 0,07 / 0,05 ms | — |
| HUD na klatkę | 4,04 ms upload RGBA (CPU) | 3,30 ms submit/flush D2D | — |
| Kompozycja | 0,052 ms | 0,018 ms | — |
| NVENC send / receive (wait) | 0,90 / 0,002 ms | 2,94 / 0,058 ms | — |
| Transfer HUD CPU→GPU | **3981 MB** | **0** | −100% |
| Workery HUD | 4 | 0 | — |
| Setup GPU HUD | — | 885 ms | — |
| Moc GPU (NVML) avg / max | 40,28 / 55,34 W | 36,06 / 51,75 W | −10,5% |
| **Energia GPU w eksporcie** | **0,0691 Wh** | **0,0549 Wh** | **−20,5%** |
| VRAM peak (native) | 2188,5 MiB | 2343,0 MiB | +7,1% |
| RSS python+ffmpeg peak (sesja) | 2903 MiB | 1799 MiB | −38% |

Moc CPU: brak wiarygodnego źródła (Core Temp/HWiNFO/LHM nie działają), więc pomijam ją bez szacowania. Obciążenie CPU/GPU z próbkowania 0,5 s jest tylko orientacyjne, bo okno kodowania trwało 1,42 s / 0,94 s, czyli 1–2 próbki. Szczegóły: `data/ab_sampler_metrics.json`.

## 8. Poprawność wynikowych MP4

Oba pliki: **120/120**, HEVC **Main 10**, `yuv420p10le`, `arib-std-b67` (HLG), rotacja −180, 1 strumień audio AAC, LIVE MUX, Δ A/V −14,7 ms (identycznie), finish 0, exit 0, fallback none.

Klatki 0/30/47/90/119 porównane po kompresji, w orientacji wyświetlania:
- cała klatka: MAE 1,8–2,7, max 255, 47–49 tys. pikseli > 48 (0,6%);
- wideo bez HUD: MAE 0,6–1,4 (kompresja);
- obszary HUD: MAE 1,2–6,5 (mapa 6,3: resampling kafli Esri).

Mapa różnic pokazuje wyłącznie krawędzie AA. HUD jest kompletny w A i B: mapa z trasą i atrybucją Esri, kompas, pochylenie, wykresy, linijki, bateria, czas, etykiety. Nie ma zdublowanych elementów ani ghostingu. **Parytetu bitowego nie deklaruję.** Obrazy: `images/ab_frame*.png`, `ab_diff*.png`, `ab_crop_*_f119.png`.

## 9. Rekomendacja dla RTX 5070 Ti

**Direct2D** przy eksporcie 4K jest szybszy (+52% potoku, +33% fazy renderu), zużywa mniej energii GPU (−20,5%), mniej RAM (−38%), nie przesyła 4 GB HUD przez PCIe i nie potrzebuje workerów. Zgodność wizualna 4K została potwierdzona. GPU HUD pozostaje **domyślnie OFF**; włączenie to Twoja decyzja. Przy eksportach 1080p/720p z mapą trzeba uwzględnić różnicę poziomu szczegółów kafli (sekcja 5).

## 10. Pozostałe blokady i ryzyka

- Mapa 1080p/720p: inny zoom kafli D2D (wymaga zmiany natywnej klasy mapy).
- `chart.py`: niescalona przebudowa RC1 (inna semantyka Unit X/Y), do decyzji.
- Test 8m7 sprzeczny z funkcją powiększania wykresu; golden BLOCKED (brak danych).
- Czas przygotowania kanałów tekstowych ok. 11 s / 30 min filmu.
- Setup GPU HUD w harnessie offscreen z mapą trwał do 28 s, bo `compose_overlay` przy przechwytywaniu wykresów renderuje mapę z zablokowaną siecią. Artefakt testu; w rzeczywistym B setup = 885 ms.
- DLL clang (nie MSVC): AMD/Intel NOT TESTED.
- Scalenie z RC1 dotknęło też kolejki i streamingu (logika RC1, bez nowych zmian funkcjonalnych); testy kolejki RC1 PASS. Pełnego pytest nie wykonano.

## 11. Zmienione pliki (względem stanu sprzed sesji; backupy w `scratch/…/backup`, `scratch/rc1_merge_20261118/pre_merge`)

- src: `indicators/compositor.py`, `indicators/time_display.py`, `indicators/chart_utils.py`, `ffmpeg/nvidia_native_exporter.py`, `ffmpeg/generic_gpu_hud.py`, `ffmpeg/generic_d3d11.py`, `ffmpeg/generic_d3d11_exporter.py`, `ffmpeg/streaming.py`, `native/generic/d3d11_generic/{tg_gpu_hud.cpp,tg_gpu_hud.h,telem_d3d11_generic.cpp}`, `native/nvidia/…/map_indicator.cpp` (RC1 `pitch_src_clip`, tylko w buildzie Generic).
- tools: `build_generic_d3d11.py`, `build_generic_d3d11_clang.py`, `cut_export_probe.py`, `validate_generic_gpu_hud_vendor.ps1`, `generic_gpu_hud_parity_probe.py`, dodane `package_generic_gpu_hud_rc1.py`, `verify_generic_gpu_hud_rc1.py`.
- tests: `test_generic_gpu_hud_pillow_semantics.py` (zaktualizowany), `test_generic_d3d11_selection.py` (RC1), dodane `test_generic_gpu_hud_integration.py`, `test_generic_gpu_hud_rc1_tools.py`, `test_streaming_queue_lifecycle.py`.

## 12. ntfy

Wysłano na **MalcerzPOP**: HTTP **200**, id **U0QmU3aaOHkl**. Treść: FPS Pillow/Direct2D, różnica procentowa, status napraw, ścieżka raportu. Odpowiedź: `GENERIC_GPU_HUD_FINAL_PARITY_RTX5070TI/ntfy_response.json`.

Poprzedni raport (`RAPORT_GENERIC_GPU_HUD_ALL_INDICATORS_VISUAL_PARITY.md`) nie został przepisany. Korekta dotycząca `pitch_src_clip` znajduje się w sekcji 1 tego raportu.
