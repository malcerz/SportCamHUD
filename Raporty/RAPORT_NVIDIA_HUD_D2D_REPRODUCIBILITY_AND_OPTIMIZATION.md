# RAPORT — P1 NVIDIA: niestabilność Direct2D oraz izolowana optymalizacja MAP / COMPASS / SEGMENT BAR

Data: 2026-11-06 · RTX 5070 Ti (limit mocy 300 W), Ryzen 9 5950X (2×CCD, 32 wątki) · NVIDIA Native D3D11, HEVC Main10/HLG, P1, 5 Mb/s, VBR, podgląd 960×540 @ 2 fps
Materiał: `K:\GoPro\2026-11-05\GX010427.MP4` + `K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit`, 4558 klatek, preset = `def_layout.json` (17 aktywnych wskaźników, SHA `75f40d26…`, **nietknięty**).
To para wskazana przez użytkownika — **nie** jest benchmarkiem kanonicznym z `BENCHMARKS.md` (tamtych plików brak na tej maszynie).

## 0. Stan początkowy
* `.git` uszkodzony (wskazuje na usunięty worktree) — brak `git status/diff`; przed zmianami kopia źródeł NVIDIA, DLL i `def_layout.json` w scratchpad sesji (`backup_src/`).
* Produkcyjna DLL `runtime/nvidia/bin/telem_nvenc_native.dll` = **`db946fc2…`** (punkt odniesienia). **Pozostaje bez zmian** (patrz §6).
* W tle przez cały czas działał obcy proces `python tools/nvidia_short_real_export.py …GX010414…` (PID 44364, z innej sesji, start 10:45, ~1,6 % CPU, 230 wątków, prawdopodobnie zawieszony) — był aktywny również w czasie obu serii użytkownika. Nie zabijałem go (nie mój).

## 1. ZADANIE 1 — co naprawdę mierzy `hud_d2d_ms` i skąd zmienność

### 1.1 Rozdzielenie czasu CPU wywołania od pracy GPU
Diagnostyczna DLL (zmiany wyłącznie pod zmienną środowiskową, patrz §7) zapisuje per klatkę: czas wywołań wskaźników, `ID2D1DeviceContext::Flush`, `EndDraw`, `ID3D11DeviceContext::Flush`, cykle wątku (`QueryThreadCycleTime`), numer rdzenia oraz **znaczniki czasu GPU D3D11** (timestamp + disjoint) wokół całej pracy D2D.

| (pełny HUD, 4558 kl.) | szybki bieg D00 | typowy bieg D02…D19 |
|---|---|---|
| `hud_d2d_ms` (CPU, ściana) | 2,79 | 3,38–3,47 |
| w tym wywołania wskaźników | 1,51 | 1,81–1,85 |
| w tym `D2D Flush` | 1,06 | 1,28–1,33 |
| `EndDraw` / `ctx Flush` | 0,02 / 0,09 | 0,02 / 0,11–0,12 |
| **czas GPU pracy D2D (timestamp)** | **0,45** | **0,45** |
| wątek aktywny na CPU (cykle/ściana, TSC 3,4 GHz) | 95 % | 94 % |
| pusty HUD (F): hud / GPU / aktywność | — | 0,20 / 0,00 / 45 % |

**Wniosek (zmierzony):** koszt HUD to praca CPU wątku renderu (teselacja/obrys geometrii i glifów, przetwarzanie list poleceń D2D, przygotowanie poleceń przez sterownik). GPU wykonuje pracę D2D w 0,45 ms; wątek nie czeka na GPU (94 % czasu aktywny). Pętla jest jednowątkowa, więc FPS ≈ 1000 / (HUD + ~0,4 ms reszty).

### 1.2 Telemetria GPU/CPU (NVML, PDH, psutil — bez uprawnień administratora; 12 614 próbek NVML)
* Przyczyny ograniczenia zegara NVML (`clocksThrottleReasons`): **0 w 100 % próbek** — brak throttlingu termicznego i mocy.
* Temperatura maks. **54 °C**; moc 57–82 W przy limicie 300 W; P-state stały w trakcie eksportu (idle P8 tylko przed/po).
* Zegar grafiki 2160–2860 MHz — **niższy przy cięższym HUD**, bo GPU jest niedociążone (GPU util 16–25 %); to skutek, nie przyczyna (w szybkim i wolnym biegu czas GPU D2D identyczny 0,45 ms).
* Video Encode 45–61 % / Decode 48–67 % (pełny HUD), 81 % / 95 % (pusty HUD).
* CPU procesu 125–136 % (≈1,3 rdzenia); `% Processor Performance` całości 128–134 %.
* Uchwyty 1806→1907 i pamięć prywatna 3769→3891 MB rosną powoli przez 33 eksporty w jednym procesie (+~3 uchwyty, +~4 MB / eksport) — **bez korelacji z FPS** (najszybszy bieg P32 przy maksimum). Per klatkę kod tworzy kilka obiektów D2D (mapa: command list + geometria maski; kompas: geometria igły + pędzel) — koszt w szumie.
* Inne obciążenia: Defender `MsMpEng` 60–85 % CPU w biegach P10, P15–P25 (skan moich plików wyjściowych i mojego skanu dysku), `WmiPrvSE` ~15 %, `System` 7–28 %, Taskmgr, Chrome; inne procesy na silniku 3D GPU ≤ 17 %. Wpływ Defendera na A: ok. +0,1–0,2 ms.
* Samplowanie PDH zmienia wynik o ~0,05 ms (porównanie z/bez, w szumie).

### 1.3 Niestabilne pierwsze eksporty serii 2 — WYJAŚNIENIE z logów użytkownika
GUI zapisuje per-klatkowe znaczniki QPC każdego eksportu (`scratch/gui_random_hud_forensics/runNNN_lifecycle.jsonl`). Seria 1 = run435–449 (11:48:56–11:51:48), seria 2 = run450–464 (12:27:52–12:31:23). Porównałem **tę samą klatkę tej samej konfiguracji** w obu seriach, w oknach po 380 klatek (nadwyżka serii 2, ms/klatkę):

| konfiguracja (seria 2) | start | nadwyżka w kolejnych oknach |
|---|---|---|
| 17 wsk. run450 | 12:27:52 | 0,18 · 0,02 · −0,07 · −0,04 · 0,01 · 0,23 · **0,57 · 0,59 · 0,80 · 0,55 · 0,65** |
| −temperatura run451 | 12:28:10 | 0,81 … 1,38 … 1,10 (cały bieg) |
| −solar … −alt (run452–455) | 12:28:29–12:29:25 | 0,40–1,43 (cały bieg) |
| −tętno run456 | 12:29:42 | **1,08** · 0,33 · 0,01 · 0,08 · −0,03 … (koniec zakłócenia) |
| run457–464 | 12:29:56–12:31:14 | −0,12…+0,12 (= seria 1) |

**Spowolnienie zaczęło się w połowie run450 (~12:28:01) i skończyło w pierwszych sekundach run456 (~12:29:43): okno ok. 100 s, przypisane do czasu zegarowego, nie do konfiguracji.** Poza nim seria 2 = seria 1 z dokładnością ±0,1 ms. Stąd:
* „paradoks temperatury” (280,4 → 251,2 FPS) = run451 w całości w oknie zakłócenia, run450 tylko w połowie;
* 0,66 ms „wykresu tętna” w serii 2 = run456 zaczyna się w ostatniej sekundzie okna; prawdziwa różnica z serii 1: run440→run441 **0,08 ms** (mediany 2,679 → 2,603 ms klatki) — zgodnie z 0,06 ms użytkownika.

**Natura spowolnienia (zmierzona w moich seriach, gdzie ten sam stan występował):** w wolnym stanie *wszystkie* fazy wątku renderu rosną jednakowo o ~22 % (wskaźniki, D2D Flush, NVENC submit, nawet dekoder MF), czas GPU bez zmian, brak throttlingu GPU. W biegu szybkim (D00, 2,79 ms) wątek pracował na CCD0 (rdzenie 1/3/5, ~139 % ≈ 4,7 GHz); w wolnych głównie na CCD1 (rdzenie 20–26, 126–134 %). Test przyczynowy (koligacja procesu, przeplatane 3×):

| koligacja | A hud ms | F hud ms |
|---|---|---|
| CCD0 (0–15) | 3,60 / 3,39 / 3,39 | 0,23 |
| CCD1 (16–31) | 3,36 / 3,38 / 3,37 | 0,24 |
| bez ograniczeń | 3,64 / 3,79 / 3,76 | 0,26 |

Rozproszenie wątków procesu/sterownika między dwa CCD kosztuje **~0,3–0,4 ms** (udowodnione). Pozostała różnica do stanu szybkiego (~0,5 ms; ten sam rdzeń 1: 2,83 ms w D00 vs 3,45 ms w X00) zależy od stanu systemu w danym przedziale czasu (zegar/boost rdzenia, obciążenie rodzeństwa SMT i L3 przez inne procesy) — **NIE UDOWODNIONE**: brak liczników per-rdzeń wykorzystania SMT i L3 bez uprawnień administratora. Dla okna 12:28:01–12:29:43 nie znaleziono wpisów w dziennikach System/Application/Defender/TaskScheduler/Kernel-Power/WindowsUpdate.

**Status ZADANIA 1: przyczyna niestabilnych eksportów serii 2 WYJAŚNIONA co do mechanizmu** (okno ~100 s zakłócenia po stronie CPU, nie GPU, niezależne od konfiguracji); **konkretny proces/zdarzenie wyzwalające — NIEROZSTRZYGNIĘTE.**

## 2. ZADANIE 2 — przeplatane testy powtarzalne
Harness: `tools/rtx_hud_d2d_repro.py` (produkcyjny kontroler → provider → `export_nvidia_native_d3d11`, jak `tools/rtx_hud_matrix.py`), produkcyjna DLL `db946fc2`, pełne 4558 klatek, podgląd 960×540 @ 2 fps, P1, 5 Mb/s, Main10/HLG. Kolejność rund: `ABACADAEAFA`, `AFAEADACABA`, `ADABAFACAEA`. Biegi P13–P22 odrzucone (nakładały się na mój skan dysku) i zastąpione czystą powtórką rundy 2 (seria R). Wszystkie biegi: `status=PASS`, exit 0, MP4 zweryfikowany ffprobe (4558 pakietów wideo, HEVC Main 10, `arib-std-b67`, AAC, displaymatrix −180°).

Wariant D: provider przygotowany z wyłączonym kompasem (brak modelu Hybrid), layout z kompasem. Wariant C: kompas usunięty, provider z Hybrid (bez zmian).

| wariant | n | FPS mediana [min–max] | HUD ms mediana [min–max] |
|---|---|---|---|
| A pełny HUD | 17 | 262,3 [250,2–306,4] | 3,451 [2,932–3,643] |
| B bez MAP | 3 | 354,2 [348,8–356,2] | 2,467 [2,450–2,499] |
| C bez COMPASS (Hybrid bez zmian) | 3 | 303,0 [297,7–303,8] | 2,954 [2,949–3,005] |
| D COMPASS, Hybrid OFF | 3 | 258,1 [252,0–260,7] | 3,514 [3,482–3,572] |
| E bez Segment Bar | 3 | 287,1 [283,8–346,4] | 3,136 [2,579–3,171] |
| F pusty HUD | 3 | 535,0 [533,3–535,1] | 0,241 [0,238–0,256] |

Rozrzut A: σ = 0,17 ms; maksima 2,93/3,05 ms (A) i 2,58 (E) pochodzą z przejściowego „szybkiego stanu” systemu ~13:10:30–13:12:30 (ten sam mechanizm co w §1.3). Dlatego koszty liczę z par „wariant vs średnia sąsiednich A”:

| koszt | pary (ms) | mediana | dane użytkownika |
|---|---|---|---|
| **MAP** | 0,993 / 0,995 / 1,030 | **0,99 ms** | 0,82 / 0,81 |
| **COMPASS** (rysowanie) | 0,590 / 0,474 / 0,257* | **0,47 ms** | 0,47 / 0,49 (z Hybrid) |
| **Hybrid Compass** (osobno) | 0,039 / −0,050 / −0,029 | **≈ 0 (szum)** | — |
| **Segment Bar Garmin** | 0,299 / 0,276 / 0,410* | **0,30 ms** | 0,22 / 0,33 |
| cały HUD (A−F) | 3,267 / 3,186 / 3,221 | 3,22 ms | — |

\* para obejmuje przejście do „szybkiego stanu” (sąsiednie A 3,48 i 3,05 ms).

**Hybrid Compass nie ma żadnego wpływu na rysowanie D2D — dowód deterministyczny:** pliki stanów natywnych `nvidia_states.bin` z Hybrid i bez Hybrid są **bajtowo identyczne** (4558 × 656 B). Natywny kompas NVIDIA rysuje `TelemFrameState.map_heading_deg` (heading mapy Track-Up, z wygładzaniem 0,8 s), a kolumna hybrydowa `heading_compass` nie jest przekazywana do DLL. Koszt Hybrid występuje tylko przy przygotowaniu danych, nie w pętli eksportu. ⚠ Wynika z tego **możliwy błąd poprawności (poza zakresem, do osobnego zadania):** na NVIDIA kompas nie pokazuje kursu hybrydowego, a bez mapy Track-Up nie ma kursu wcale (`has_map_heading=0`).

## 3. ZADANIE 3 — MAPA (~1,0 ms)
Mapa użytkownika: 576×576 px, zoom 15, Track-Up, **perspektywa (`has_pitch=1`)**, alfa 0,85, ślad 12 px. Ścieżka rysowania: tło + kafelki + ślad nagrywane co klatkę do `ID2D1CommandList` z 3× overscan → efekt `3DTransform` (homografia) → warstwa z maską geometryczną (prostokąt) → atrybucja.

Atrybucja per wskaźnik (flush D2D po każdym wskaźniku → koszt własny, 1200 kl.): mapa **0,63 ms CPU, 0,04 ms GPU**. Ablacje (`TELEM_NVIDIA_DIAG_SKIP`, osobny proces na wariant, CPU mapy ms):

| pominięty krok | CPU mapy | Δ |
|---|---|---|
| — (baza, 2 pomiary) | 0,629 / 0,622 | — |
| trasa (stroke 12 px, round join) | 0,316 | **−0,31** |
| kafelki + tło | 0,465 | −0,16 |
| marker | 0,616 | −0,01 |
| atrybucja (bitmapa overlay) | 0,626 | 0 |
| obramowanie (szer. 0) | 0,630 | 0 |
| warstwa z maską | 3,679 | +3,05 (warstwa ogranicza wyjście efektu do ramki — niezbędna) |
| perspektywa → rysowanie płaskie | 4,322 | +3,69 (ścieżka płaska jest wolniejsza) |

Reszta różnicy MAP z §2 (~0,35 ms ponad 0,63) to wpływ mapy na wspólny `D2D Flush` (warstwa i efekt wymuszają opróżnienie bufora wsadowego D2D). Cache kafelków: 49 kafelków, 0 pobrań w trakcie, `HTTP=0`.
**Optymalizacja:** ograniczenie kafelków rysowanych do listy poleceń do dysku przeciwobrazu ramki (`PitchSourceRadius` + 32 px; tło overscan bez zmian, więc granice listy też). Teoretycznie i pomiarowo **bit-exact**, ale zysk **niemierzalny** (A: 3,41–3,56 vs baza 3,37–3,48 ms; E: −0,04 ms). Dominujący koszt (obrys trasy) można by zredukować `ID2D1GeometryRealization`, ale to zmienia antyaliasing krawędzi trasy — **NIE WDROŻONE / NOT TESTED**.

## 4. ZADANIE 4 — KOMPAS (~0,47 ms; Hybrid 0)
CPU kompasu 0,46 ms, GPU 0,02–0,03 ms. Ablacje: obracana tarcza (2D affine CUBIC + cień blur, wejście = lista poleceń) **−0,38 ms**, w tym sam cień **−0,17 ms**; igła+piasta −0,02; tekst stopni −0,03. Przyczyna: statyczna tarcza (pierścień, 48 wielokątów kresek, 4 obrysowane litery) jest *wejściem efektu jako lista poleceń*, więc D2D odtwarza ją (z teselacją obrysów glifów) **dwa razy na klatkę** (dla cienia i dla tarczy).
Zmiana: rasteryzacja listy raz do bitmapy out×out i podanie bitmapy na wejście efektu obrotu. Zysk (z cache Segment Bar, §6): **−0,38 ms** na tarczy. Parytet: **max_diff 3, 162 tys. px w 109/128 klatek** (krawędzie tarczy) — **nie bit-exact → nie wdrożone domyślnie**, tylko opt-in `TELEM_NVIDIA_COMPASS_DIAL_BITMAP=1`. Kalibracja i tryb „strzałka zawsze naprzód” (rose) nietknięte.

## 5. ZADANIE 5 — SEGMENT BAR (~0,30 ms)
CPU 0,34 ms (GPU 0,03): teksty (min/max/etykieta/wartość z obrysem) **−0,21 ms**, segmenty (30 × cień + nieaktywny + aktywne) −0,11 ms. Wartość baterii zmienia się tylko **48 razy na 4558 klatek**, więc cały widżet nadaje się do cache z sygnaturą (`active`, tekst wartości) przez istniejący `DrawCachedStatic`. Sam pasek pozostaje pikselowo identyczny, ale zmiana historii rysowania D2D przesuwa pojedyncze piksele AA późniejszego wskaźnika **lean** (obracany): **max_diff 1, 18–23 px w 2–3/128 klatek** — **nie bit-exact całego HUD → opt-in** `TELEM_NVIDIA_SEGBAR_CACHE=1`. Zysk ≈ 0,3 ms.

## 6. Wyniki przed/po (przeplatane procesy, A i E, 4558 kl., 3 cykle)

| DLL / ustawienie | A HUD ms | A FPS | E HUD ms | parytet vs `db946fc2` (A,B,C,E × 128 kolejnych kl., rot180) |
|---|---|---|---|---|
| baza `db946fc2` | 3,371 / 3,477 / 3,454 | 260,6–268,4 | 3,145–3,157 | — (baza vs baza: 0 px) |
| **opt2 `825afd6f`** (culling kafelków) | 3,562 / 3,411 / 3,563 | 254,4–265,7 | 3,095–3,107 | **max_diff 0, MAE 0, 0 px** |
| opt2 + opt-in (dial bitmap + segbar cache) | **2,752 / 2,784 / 2,772** | **318,5–322,0** | 2,743–2,810 | max_diff 3 (A,B,E), 1 (C) |

**Decyzja:** opt2 jest dokładna, ale bez mierzalnego zysku → **produkcyjna DLL nie została podmieniona** (pozostaje `db946fc2`, manifest bez zmian). Zmiany nie-dokładne dają −0,68 ms (+20 % FPS), ale łamią parytet bitowy — wymagają decyzji użytkownika (analogicznie do wyjątku zaakceptowanego w P2). DLL testowe (nie w runtime): `opt2 825afd6f…`, `opt1 9e20058b…` (wszystko włączone), `diag1 d2c19fc0…` w scratchpad sesji.

## 7. Zmienione pliki
* `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.{h,cpp}` — diagnostyka `TELEM_NVIDIA_HUD_TIMING=<csv>` (+ `_PER_IND=1`): rozbicie RenderHud, cykle/rdzeń, timestampy GPU; bez zmiennej brak zapytań i dodatkowej pracy.
* `indicators/diag_skip.h` (nowy) + haki `TELEM_NVIDIA_DIAG_SKIP` w `map_indicator.cpp`, `gauge_indicator.cpp`, `segment_bar_indicator.cpp` — ablacje diagnostyczne; bez zmiennej nic nie jest pomijane.
* `map_indicator.cpp` — culling kafelków mapy perspektywicznej (domyślnie ON, `TELEM_NV_MAP_TILE_CULL=0` wyłącza), bit-exact.
* `gauge_indicator.{h,cpp}` — bitmapa tarczy kompasu, **opt-in** `TELEM_NVIDIA_COMPASS_DIAL_BITMAP=1`.
* `segment_bar_indicator.{h,cpp}` — cache widżetu, **opt-in** `TELEM_NVIDIA_SEGBAR_CACHE=1`.
* `tools/rtx_hud_d2d_repro.py` (nowy harness + sampler), `tools/rtx_hud_d2d_parity.py` (nowy test parytetu przed kodowaniem).
* ⚠ Źródła w repo odpowiadają `opt2`, nie wdrożonej `db946fc2`; kolejny build da `opt2` (sprawdzone: bit-exact z bazą).
* ABI: `telem_nvenc_api.h` niezmieniony; `TelemFrameState` = 656 B; `tests/test_nvidia_telemetry_abi.py` 5/5 PASS.

## 8. Ryzyka, efekty uboczne, niezweryfikowane
* **Efekt uboczny:** przygotowanie przez kontroler GUI nadpisało `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json` (12:54: kompas wyłączony, P3/40M). Naprawione: wskaźniki = `def_layout.json`, P1/5M; pozostałe pola `export_settings` (np. `encoder_profile`) mogą odbiegać od stanu sprzed sesji (oryginału nie dało się odtworzyć; kopia stanu po nadpisaniu w scratchpad). Harness odtwarza ten plik po przygotowaniu.
* Moje eksporty dopisały run465+ do `scratch/gui_random_hud_forensics` (logowanie eksportera).
* Mój skan dysku zaburzył P13–P22 — wykluczone, zastąpione serią R.
* NOT TESTED: GUI-eksport z opt2 (DLL nie wdrożona), Intel/AMD/Pascal/Generic (nietknięte), wieloklatkowy stride check dla opt2 (ABI bez zmian, parytet sekwencyjny 4×128 kl. exact).
* NOT PROVEN: konkretne źródło okna 12:28:01–12:29:43 oraz „szybkiego stanu” 13:10:30–13:12:30.
* Zachowane: Main10/HLG, VBR, AAC przez LIVE MUX (bez wydzielania audio, bez remuksu), rotacja 180°, podgląd, QP/kompresja, W/Wh. MP4/FIT/`def_layout.json` niezmienione (SHA sprawdzone). Bez worktree, bez operacji Git. `C:\_DEV\SportCamHUD` nietknięty.

## 9. Status
| zadanie | status |
|---|---|
| 1 Niestabilność D2D | **PASS (mechanizm)** — CPU-bound, okno zakłócenia ~100 s udowodnione z logów użytkownika; źródło okna **NIEROZSTRZYGNIĘTE** |
| 2 Przeplatane testy | **PASS** — A×17, B–F×3, mediany, rozrzut, pary |
| 3 MAPA | **PASS (analiza)**; optymalizacja exact bez mierzalnego zysku — nie wdrożona |
| 4 KOMPAS | **PASS (analiza)**; Hybrid = 0 udowodnione; optymalizacja −0,38 ms nie-exact → opt-in |
| 5 SEGMENT BAR | **PASS (analiza)**; cache −0,3 ms nie-exact (lean ±1) → opt-in |
| Wdrożenie DLL | **brak zmian** (`db946fc2` pozostaje) — zgodnie z kryterium dokładności |

**Całość: PARTIAL** — diagnoza i pomiary zakończone; zysk wydajności dostępny tylko kosztem zgodności bitowej (decyzja użytkownika).
