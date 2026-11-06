# RAPORT — P1 NVIDIA: wdrożenie cache tarczy kompasu i cache Segment Bar (Native D3D11)

Data: 2026-11-06 · RTX 5070 Ti, Ryzen 9 5950X · NVIDIA Native D3D11, HEVC Main10/HLG, P1, 5 Mb/s VBR
Materiał: `K:\GoPro\2026-11-05\GX010427.MP4` + `K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit`, 4558 klatek, preset = `def_layout.json` (17 wskaźników). Para wskazana przez użytkownika, nie benchmark kanoniczny z `BENCHMARKS.md`.
Podstawa decyzji: `Raporty/RAPORT_NVIDIA_HUD_D2D_REPRODUCIBILITY_AND_OPTIMIZATION.md` + akceptacja użytkownika (kompas max_diff ≤ 3/255 na krawędziach tarczy; Segment Bar ≤ 1/255, pojedyncze piksele AA wskaźnika Lean).

## 1. Stan i naprawa Git
* Stan zastany: `.git` był plikiem `gitdir: C:/_DEV/SportCamHUD/.git/worktrees/SportCamHUD-generic-p2c`; **katalog `C:\_DEV\SportCamHUD` nie istnieje** — powiązania worktree nie da się odtworzyć, oryginalna historia jest niedostępna.
* Naprawa (niedestrukcyjna, bez worktree, bez resetów): plik wskaźnika przeniesiony do `.git.broken-worktree-pointer` (+ kopia w scratchpad), `git init -b main` (repo samodzielne, `core.autocrlf=false` dla zachowania mieszanych końców linii, lokalna tożsamość).
* Historia odtworzona z jednoznacznej bazy:
  * `08af30a` — baza: drzewo projektu z **źródłami NVIDIA sprzed sesji P1 D2D** (kopie wykonane przed jakąkolwiek edycją).
  * `92290dc` — stan opt2 z poprzedniego raportu.
  * `3c227b8` — to wdrożenie.
* Dowód bazy: buildy nie są bajtowo reprodukowalne (ten sam kod → inne SHA, np. `825afd6f` vs `098a2d2a`), więc bazę potwierdziłem funkcjonalnie: DLL zbudowana ze źródeł bazowych (`bb40c858…`) jest **pikselowo identyczna z `db946fc2`** (wariant A 146 klatek + sekwencja H: max_diff 0, 0 px).

## 2. Zabezpieczenie środowiska
* Kopie: `db946fc2` + manifest + `active_layout.json` + `app_preferences.json` + `export_queue.json` (scratchpad `stage2/user_backup`), źródła opt2 (`stage2/opt2_src`).
* Testy uruchamiane z izolowanymi `APPDATA`/`LOCALAPPDATA` (kopie cache, sesji, preferencji i fontów użytkownika; **pusta kolejka**; katalog eksportu `K:\_telem_d2d_repro`). Harness kolejki przekierowuje `APPDATA` na własny katalog.
* **Incydent (naprawiony):** przerwany przeze mnie przebieg `pytest tests/*runtime*.py`, uruchomiony bez przekierowania, wykonał `tests/test_gui_v3_runtime_acceptance.py`, który o 14:48:27 nadpisał `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json` fiksturą testową. Plik przywrócony z kopii z początku zadania (SHA `47ab34ed…`); nadpisana wersja zachowana do wglądu. Poza tym plikiem nic w ustawieniach użytkownika się nie zmieniło (§8).

## 3. Zmienione pliki (`3c227b8`)
* `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.{h,cpp}` — bitmapa statycznej tarczy **domyślnie włączona**; `TELEM_NVIDIA_COMPASS_DIAL_BITMAP=0` przywraca listę poleceń. Nowe: gdy tarcza **nie jest obracana** (brak kursu / kurs dokładnie 0), efekt dostaje oryginalną listę poleceń (ścieżka identyczna z `db946fc2`), bitmapę tylko przy faktycznym obrocie — powód w §4.
* `.../segment_bar_indicator.cpp` — cache całego widżetu **domyślnie włączony**; `TELEM_NVIDIA_SEGBAR_CACHE=0` rysuje bezpośrednio.
* `.../static_layer_cache.h` — warstwa unieważnia się również przy zmianie rozmiaru celu i DPI (wcześniej tylko sygnatura + transformacja). Zmiana tylko zaostrza unieważnianie (dotyczy też istniejących cache rulerów i zegara; parytet tych wskaźników bez zmian — §4).
* `runtime/runtime_manifest.json` — wpis `nvidia/bin/telem_nvenc_native.dll`: SHA i rozmiar.
* `tools/rtx_hud_d2d_parity.py` — warianty A–E, H, opcja `--rot`, raport per klatka i bbox; `tools/queue_restart_harness.py` — opcje `--bitrate`, `--preview` (domyślne bez zmian).
* Nie zmieniano: zachowania kompasu, kalibracji, trybu „strzałka zawsze naprzód”, wartości telemetrii, geometrii, fontów, obrysów, częstotliwości aktualizacji; ABI; AMD/Intel/Pascal P400/Generic; Hybrid Compass.
* Unieważnianie: oba cache żyją w obiekcie wskaźnika — zwalniane w `DiscardDeviceResources()`, a obiekty są niszczone przy każdym `SetIndicators` (zmiana układu, stylu, rozmiaru, kolorów) oraz przy zamykaniu potoku, zawsze przed zwolnieniem kontekstu D2D/urządzenia; potok nie ma ścieżki odtwarzania urządzenia, która mogłaby zachować starą bitmapę. Sygnatura Segment Bar = liczba aktywnych segmentów + tekst wartości; transformacja/rotacja HUD, rozmiar celu i DPI są porównywane przy każdym użyciu.
* Diagnostyka z poprzedniego etapu (`TELEM_NVIDIA_HUD_TIMING`, `TELEM_NVIDIA_DIAG_SKIP`) pozostaje domyślnie wyłączona; bez zmiennych wykonuje tylko sprawdzenie pustego stringu / statycznej flagi (koszt pomijalny, potwierdzony identycznym czasem GPU i parytetem `new_off`).

## 4. Parytet obrazu (przed kodowaniem; `tools/rtx_hud_d2d_parity.py`)
Okna kolejnych klatek: 0–23 (brak kursu, „--”), 136–147 (zmiana tekstu baterii w 142), 1080–1091 (zmiana w 1086), 1585–1600 (pojawienie się kursu w 1593), 1690–1719 (najszybszy obrót), 2260–2283, 4530–4557 → **146 klatek/wariant**, jeden renderer na wariant (historia cache jak w eksporcie), cała tablica telemetrii wgrana jak w eksporcie.
Warianty: A pełny HUD, B sam kompas, C sam Segment Bar, D kompas + Segment Bar, E pusty HUD, F zmiany wartości baterii (okna 136–147, 1080–1091 we wszystkich wariantach), G zmiany kursu i obrót tarczy (okna 1585–1719), H na jednym uchwycie: A → zmieniony styl/rozmiar kompasu i Segment Bar (rozmiar ×1,25/×1,2, kolory, etykieta) → rotacja HUD 0° → 180° → zamknięcie i nowy potok (nowe urządzenie D3D11/D2D) → A.

**Pierwsza wersja (`0d2004c0`) — FAIL:** H3 (rotacja HUD 0°, klatki 142–143 bez kursu): 2 piksele z max_diff **235** na zewnętrznej krawędzi nieantyaliasowanego pierścienia (w `db946fc2` 1-pikselowa przerwa w pierścieniu, w nowej pierścień ciągły). Poza zatwierdzonym zakresem → poprawka: nieobrócona tarcza używa oryginalnej listy poleceń. Wersja finalna: **`d9d2e7c9`**.

| `db946fc2` vs `d9d2e7c9` | rotacja HUD | max_diff | MAE | różne px (suma) | klatki z różnicą | bbox różnic |
|---|---|---|---|---|---|---|
| A pełny HUD | 180° | 3 | 7,9·10⁻⁵ | 173 380 | 91/146 | [82,939]–[412,1652] (kompas + lean) |
| B sam kompas | 180° | 3 | 7,9·10⁻⁵ | 173 337 | 90/146 | [82,1322]–[412,1652] |
| C sam Segment Bar | 180° | **0** | 0 | 0 | 0 | — |
| D kompas + SegBar | 180° | 3 | 7,9·10⁻⁵ | 173 337 | 90/146 | kompas |
| E pusty HUD | 180° | **0** | 0 | 0 | 0 | — |
| A / B / C / D | 0° | 3 / 3 / **0** / 3 | ≤8,1·10⁻⁵ | 176 711 / 176 668 / 0 / 176 668 | 90 / 90 / 0 / 90 | [3427,507]–[3757,1217] |
| H1 A | 180° | 3 | 8,6·10⁻⁵ | 6 241 | 4/5 | kompas + lean |
| H2 zmieniony styl/rozmiar | 180° | 3 | 8,7·10⁻⁵ | 6 539 | 4/5 | [47,987]–[450,1693] (większa tarcza) |
| H3 rotacja 0° | 0° | 3 | 1,1·10⁻⁴ | 7 776 | 4/5 | kompas |
| H4 powrót 180° | 180° | 3 | 8,7·10⁻⁵ | 6 539 | 4/5 | kompas |
| H5 nowe urządzenie | 180° | 3 | 8,6·10⁻⁵ | 6 241 | 4/5 | kompas + lean |

Rozkład (A, obie rotacje): obszar kompasu — max_diff 3, różnice **wyłącznie** w klatkach z obracaną tarczą (pierwsza 1593, ostatnia 4557; klatki 0–1592 bit-exact); poza kompasem — **max 1/255**, 39 px w 29 klatkach (rot 180°) / 28 px w 25 klatkach (rot 0°), w obszarze wskaźnika Lean. Brak różnic w tekście wartości, liczbie segmentów, pozycjach, geometrii i cieniach (max 3 wyklucza nieaktualną bitmapę: zła wartość/segment dałby różnice ~255). Klatki zmiany baterii (142, 1086) w C/D: 0 różnic → cache poprawnie się przebudowuje.
Kontrole: nowa DLL z `TELEM_NVIDIA_COMPASS_DIAL_BITMAP=0 TELEM_NVIDIA_SEGBAR_CACHE=0` = `db946fc2` **bit-exact** we wszystkich wariantach (A–E, H1–H5).
**Etap 4: PASS** (wyłącznie różnice w zatwierdzonym zakresie).

## 5. Wydajność przed/po (przeplatane procesy stara/nowa DLL, 3 cykle, 4558 klatek, P1, 5 Mb/s, podgląd 960×540@2 fps; 30/30 PASS, MP4 sprawdzone)

| wariant | DLL | FPS mediana [min–max] | HUD ms mediana [min–max] | NVENC submit ms | bitstream ms | CPU % | GPU % | W śr. | Wh/eksport | VRAM MB |
|---|---|---|---|---|---|---|---|---|---|---|
| pełny HUD | db946fc2 | 264,5 [263,1–265,7] | 3,426 [3,396–3,443] | 0,203 | 0,027 | 126 | 21 | 61,3 | 0,328 | 810 |
| pełny HUD | **d9d2e7c9** | **310,1 [309,2–310,1]** | **2,878 [2,874–2,884]** | 0,200 | 0,026 | 136 | 24 | 67,2 | **0,312** | 875 |
| pusty HUD | db946fc2 | 534,1 [533,2–536,2] | 0,235 | 0,203 | 1,285 | 69 | 15 | 82,1 | 0,209 | 596 |
| pusty HUD | d9d2e7c9 | 536,0 [534,3–536,5] | 0,237 | 0,207 | 1,286 | 64 | 15 | 81,2 | 0,208 | 596 |
| sam kompas | db946fc2 | 536,3 | 0,886 [0,730–0,895] | 0,199 | 0,653 | 100 | 18 | 82,4 | 0,209 | 599 |
| sam kompas | d9d2e7c9 | 535,9 | 0,640 [0,632–0,640] | 0,196 | 0,906 | 100 | 17 | 82,9 | 0,213 | 608 |
| sam Segment Bar | db946fc2 | 535,4 | 0,614 [0,613–0,620] | 0,194 | 0,929 | 86 | 17 | 82,4 | 0,208 | 596 |
| sam Segment Bar | d9d2e7c9 | 535,9 | 0,291 [0,284–0,295] | 0,204 | 1,243 | 70 | 17 | 82,2 | 0,209 | 660 |
| kompas + SegBar | db946fc2 | 532,8 | 1,217 [1,211–1,246] | 0,202 | 0,332 | 112 | 19 | 83,3 | 0,211 | 599 |
| kompas + SegBar | d9d2e7c9 | 534,7 | 0,659 [0,628–0,661] | 0,199 | 0,887 | 89 | 19 | 83,9 | 0,212 | 671 |

Pary w tym samym cyklu (stara − nowa HUD ms): pełny HUD 0,523 / 0,548 / 0,560 (**+44,5…+46,1 FPS**), kompas 0,09 / 0,25 / 0,26, Segment Bar 0,32 / 0,33 / 0,33, oba 0,56 / 0,55 / 0,62, pusty ≈ 0. Warianty lekkie są ograniczone dekodowaniem/NVENC (~535 FPS) — zysk widać tylko w HUD ms (tam „bitstream ms” rośnie, bo pętla czeka na koder zamiast na HUD). Warunki porównywalne: rozrzut pełnego HUD ≤ 2,6 FPS w obrębie DLL, brak throttlingu, temperatura 44–53 °C.
Czas GPU pracy D2D (biegi z pomiarem timestampów, ta sama DLL z cache OFF/ON): **0,449 / 0,449 ms** — zysk w całości po stronie CPU (wywołania wskaźników 1,80 → 1,50 ms, Flush D2D 1,24 → 1,07 ms).
**Cel ~320 FPS:** w harnessie 310 FPS, w GUI/kolejce **320,5 i 321,9 FPS** (§6). Zysk jest mniejszy niż w poprzednim raporcie (−0,68 ms), bo klatki bez kursu (0–1592, 35 % klipu) rysują tarczę starą ścieżką ze względu na parytet (§4). VRAM +65 MB (pełnoekranowa warstwa Segment Bar 33 MB + bitmapa tarczy).

## 6. GUI i kolejka (`tools/queue_restart_harness.py`: prawdziwe widżety MainWindow/RenderTab, kontroler, trwała kolejka, nowy proces startujący z pustą sesją)
| | przed wdrożeniem (override → `d9d2e7c9`) | po wdrożeniu (bez override) |
|---|---|---|
| ładowana DLL (log eksportu) | `dll=new2.dll sha256=d9d2e7c9…` | **`dll=telem_nvenc_native.dll sha256=d9d2e7c9…`** |
| status kolejki / log | done / COMPLETED | done / COMPLETED |
| FPS / HUD ms | **320,5** / 2,79 | **321,9** / 2,77 |
| podgląd | 29/29 wyświetlonych | 28/28 |
| W / Wh | śr. 69,8 W, 0,295 Wh | śr. 70,6 W, 0,300 Wh |
| QP | mean 44,08, median 45, I 41,05 / P 44,09 | (log COMPRESSION obecny) |

MP4 (przed wdrożeniem, ffprobe): **4558** pakietów wideo, **3840×2160**, HEVC **Main 10**, yuv420p10le, **arib-std-b67 (HLG)**, BT.2020, **VBR średnio 5,53 Mb/s** (cel 5M), displaymatrix **−180°** (`source_rot180=True`), **AAC LC kopiowane** (`[NVIDIA LIVE MUX] audio=copy`), brak plików pośrednich audio/`.tmp`, brak końcowego remuksu w logu, brak pozostawionych procesów potomnych, exit 0. Kontrola wizualna klatki 90 s: kompas (kurs 093°, E u góry — tryb rose zachowany) i Segment Bar (10,71 %, liczba segmentów) zgodne z eksportem użytkownika wykonanym `db946fc2` (różnice zdekodowanych klatek tylko od kompresji 5 Mb/s).

## 7. Wdrożenie
* Produkcyjna DLL była zablokowana przez obcy, zawieszony proces `python tools/nvidia_short_real_export.py …` (PID 44364, z innej sesji, od 10:45). Nie zabijałem go: plik załadowanej biblioteki przeniesiono w obrębie woluminu (`scratch/nvidia_dll_rollback/telem_nvenc_native_db946fc2_moved_inuse.dll`; proces nadal używa swojego mapowania) i na jego miejsce skopiowano nową DLL.
* **Stara:** `db946fc2877964f67367207f67293c6483d4767e90abdafd0100749c925453d1` (3 930 200 B)
* **Nowa:** **`d9d2e7c913b9568315a2292ea9f8d834635b42107fa1b41b51673ae090da33c1`** (3 955 304 B) — manifest zaktualizowany, wpis NVIDIA zgodny (SHA + rozmiar). Pośrednie (nie używać): `0d2004c0` (FAIL H3), `9e20058b`, `825afd6f`, `098a2d2a`.
* ABI: C++/ctypes `TelemFrameState` = 656 B, `tests/test_nvidia_telemetry_abi.py` 5/5, `tests/test_rtx_hud_p0.py` 16 passed + 1 skipped, 27 eksportów identycznych z `db946fc2`.
* Test dymny po wdrożeniu: §6 (GUI faktycznie ładuje nową DLL).
* **Przywrócenie:** `copy scratch\nvidia_dll_rollback\telem_nvenc_native_db946fc2.dll runtime\nvidia\bin\telem_nvenc_native.dll` + `scratch\nvidia_dll_rollback\runtime_manifest_db946fc2.json` → `runtime\runtime_manifest.json` (albo bez podmiany: `TELEM_NVIDIA_COMPASS_DIAL_BITMAP=0` i `TELEM_NVIDIA_SEGBAR_CACHE=0` dają obraz bit-exact z `db946fc2`).

## 8. Ustawienia użytkownika
| plik | stan |
|---|---|
| `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json` | przywrócony do stanu z początku zadania (`47ab34ed…`) po incydencie z §2 |
| `%APPDATA%\SportCamHUD\app_preferences.json` | niezmieniony (`0869a3c8…`, mtime 10:13) |
| `%APPDATA%\SportCamHUD\export_queue.json` | niezmieniony (`38f7ee51…`, mtime 12:31) |
| `def_layout.json`, MP4, FIT | niezmienione (`75f40d26…`, FIT `7e6736fa…`) |
Testy kolejki pisały wyłącznie do `K:\_telem_d2d_repro\queue_*`.

## 9. Ryzyka i otwarte sprawy
* Test `test_portable_runtime_manifest` nadal pada — **wcześniejsze** rozjazdy niezwiązane z tym zadaniem: `intel/bin/telem_intel_native.dll` (rozmiar) i `nvidia/bin/telem_nvenc_p400.dll` (plik z 2026-11-01, nieruszany). Wpis `telem_nvenc_native.dll` zgodny.
* Obcy proces PID 44364 nadal działa i trzyma starą DLL (przeniesioną do `scratch/nvidia_dll_rollback`); po jego zakończeniu plik `*_moved_inuse.dll` można usunąć.
* Zysk ~0,55 ms zamiast 0,68 ms (kompromis na rzecz parytetu klatek bez kursu).
* VRAM +65 MB.
* Rozdzielczość inna niż 4K i inne układy Segment Bar/kompasu niż w presecie + wariant H — NOT TESTED.
* Repo Git ma odtworzoną, nie oryginalną historię (baza = kopia źródeł sprzed sesji P1 D2D).
* Hybrid Compass na NVIDIA (kompas rysuje `map_heading`) — bez zmian, osobne zadanie.
* `tests/test_gui_v3_runtime_acceptance.py` zapisuje do prawdziwego `%LOCALAPPDATA%` przy uruchomieniu bez izolacji — warto to naprawić w osobnym zadaniu.

## 10. Status
| etap | status |
|---|---|
| 1 Zabezpieczenie, naprawa Git | **PASS** (samodzielne repo, baza potwierdzona pikselowo) |
| 2 Włączenie optymalizacji | **PASS** |
| 3 Build + ABI | **PASS** |
| 4 Parytet | **PASS** po poprawce (pierwsza wersja FAIL H3 rot0 — naprawione) |
| 5 Wydajność | **PASS** — 264,5 → 310,1 FPS (harness), 320,5–321,9 FPS (GUI) |
| 6 GUI + kolejka | **PASS** |
| 7 Wdrożenie | **PASS** — `d9d2e7c9` w runtime, rollback dostępny |

**Wdrożenie: PASS.**
