# RAPORT — NVIDIA Native D3D11: optymalizacja CPU renderowania mapy (P1)

Data: 2026-11-06 · Repozytorium: `C:\_DEV\SportCamHUD-generic` · GPU: RTX 5070 Ti · Backend: NVIDIA Native D3D11 + NVENC

**Wynik końcowy: PARTIAL**

- **Wykonane:** zabezpieczenie testów (ETAP 0), pełne profilowanie (ETAP 1), testy (ETAP 3).
- **Optymalizacje dokładne nie dają mierzalnego zysku.** Wypróbowano: osobny kontekst nagrywania i ponowne użycie CommandList.
- **Najlepsza optymalizacja zmienia piksele.** To ciasne przycinanie śladu do przeciwobrazu okna (Q): −0,50 ms HUD i +18,6 % FPS, ale do 9/255 w pojedynczych pikselach.
- Zgodnie z zasadami zadania Q pozostaje eksperymentalna i **nie została wdrożona**.
- **Produkcja pozostaje bez zmian:** DLL `d9d2e7c9…`, manifest nietknięty.

---

## 1. Zadanie i stan początkowy

- **Cel:** zmniejszyć koszt CPU mapy bez jakiejkolwiek zmiany obrazu, danych, geometrii i zachowania. Nowa mapa ma być bit-exact względem `d9d2e7c9`.
- **Stan Git:** gałąź `main`, HEAD `21e1297`, czyste drzewo.
  - Historia jest **odtworzona lokalnie** w poprzednim etapie (`08af30a → 92290dc → 3c227b8 → 21e1297`), a nie oryginalna.
  - Pozostawiona bez zmian: bez `git init`, resetów i pushy. Plik `.git.broken-worktree-pointer` zachowany.
- **Produkcyjna DLL:** `runtime/nvidia/bin/telem_nvenc_native.dll`, SHA256 `d9d2e7c913b9568315a2292ea9f8d834635b42107fa1b41b51673ae090da33c1`. Manifest zgodny.
- **PID 44364:** `C:\Python\python.exe tools/nvidia_short_real_export.py … GX010414 … --frames 150`, start 10:45.
  - Rodzic: PID 13348 `bash.exe`, czyli wywołanie narzędzia Bash **innej sesji Claude Code** (scratchpad `b9144586-…`).
  - Proces odpowiada, ok. 58 s CPU w kilka godzin, czyli zawieszony lub bezczynny.
  - **Nie został zakończony.** Nie usuwałem też załadowanych przez niego bibliotek; `scratch/nvidia_dll_rollback/*_moved_inuse.dll` pozostaje.
- **Mapa referencyjna** (deskryptor natywny z `def_layout.json`, sprawdzony):

  | parametr | wartość |
  |---|---|
  | rozmiar okna | 576×576 |
  | zoom | 15 |
  | tryb | Track-Up (`rotate_map=1`) |
  | pitch | 30° (`has_pitch=1`) |
  | alfa | 0,85 |
  | ślad | 12 px, okrągłe łączenia i zakończenia |
  | marker | Dot, r=28 |
  | ramka / zaokrąglenie | 0 / 0 |
  | atrybucja | bitmapa overlay |

## 2. ETAP 0 — bezpieczeństwo testów

### Przyczyna nadpisania `active_layout.json`

`AppController`/`MainWindow` zapisują stan pod `%APPDATA%` i `%LOCALAPPDATA%`; te katalogi wyznaczane są leniwie przy każdym zapisie:

| plik | kod |
|---|---|
| `active_layout.json` (sesja) | `preset_mixin.get_session_layout_path` |
| preferencje | `export_paths.preferences_path` |
| kolejka | `export_queue._appdata_dir` |
| cache, logi | — |

Test `tests/test_gui_v3_runtime_acceptance.py` uruchamiał je na prawdziwym profilu.

### Dodatkowo znalezione błędy w harnessach

- **`tools/rtx_hud_d2d_repro.py`:** ścieżka kopii i odtwarzania sesji zawierała sekwencję `\a` (BEL): `…\session\active_layout.json` w zwykłym stringu. Kopia nigdy nie trafiała w prawdziwy plik, więc „ochrona” z poprzedniego etapu nie działała.
- **`tools/queue_restart_harness.py`:** przekierowywał tylko `APPDATA`. Plik sesji (`LOCALAPPDATA`) pozostawał rzeczywisty.

### Poprawki

| plik | zmiana |
|---|---|
| `tools/user_data_isolation.py` (nowy) | `isolate_user_dirs(root)` przekierowuje `APPDATA`, `LOCALAPPDATA` i usuwa `TELEM_CONFIG_DIR`. Kopiuje fonty użytkownika (`LOCALAPPDATA\Microsoft\Windows\Fonts`, tylko odczyt oryginału), zapamiętuje prawdziwe ścieżki w `TELEM_REAL_*` i wywołuje `assert_isolated()` |
| `tests/conftest.py` | izolacja na poziomie modułu, przed importem kodu aplikacji. Każdy test i każdy podproces dostaje izolowane APPDATA, LOCALAPPDATA i kolejkę. Katalog jest usuwany w `pytest_unconfigure` |
| `tests/test_gui_v3_runtime_acceptance.py` | samodzielna izolacja, gdy moduł jest importowany bez conftest, oraz `assert_isolated()`, który przerywa moduł zamiast zapisu |
| `tests/test_user_data_isolation.py` (nowy) | test automatyczny, opis niżej |
| `tools/rtx_hud_d2d_repro.py` | izolacja do `WORK/userdata`; błędne kopiowanie przez `\a` usunięte |
| `tools/queue_restart_harness.py` | izolacja `APPDATA` + `LOCALAPPDATA` do `WORK_DIR/userdata` |
| `tools/rtx_hud_d2d_parity.py` | izolacja do `OUT/userdata` |

Test automatyczny `tests/test_user_data_isolation.py`:

- Uruchamia w podprocesie `pytest tests/test_gui_v3_runtime_acceptance.py` z **prawdziwym** środowiskiem profilu, tak jak zwykłe `pytest` dewelopera.
- Sprawdza, że SHA256, mtime i rozmiar prawdziwych `app_preferences.json`, `export_queue.json`, `session/active_layout.json` oraz `def_layout.json` są identyczne przed i po.
- Sprawdza, że podproces zapisałby sesję do izolowanego `LOCALAPPDATA`.

### Wyniki

- `pytest tests/test_user_data_isolation.py tests/test_gui_v3_runtime_acceptance.py`: **9 passed**.
  - Na stderr widać zrzut faulthandlera „Windows fatal exception: code 0xe24c4a02”. To obsłużony wyjątek LuaJIT w libmpv, który nie wpływa na wynik.
- Szerszy zestaw (kolejka basic/lifecycle/scheduler/counters + GUI + izolacja): **57 passed**.
- Harness kolejki (`queue_restart_harness.py enqueue/run`, 300 kl., P1/5M, podgląd): job `done`. Kolejka i sesja zapisane w `…/queue/userdata/…`.
- **Pliki użytkownika przed i po wszystkich testach etapu** (kopia tylko do odczytu w `scratch/map_opt/user_backup`): `active_layout.json 47ab34ed`, `app_preferences.json 0869a3c8`, `export_queue.json 38f7ee51`, `def_layout.json 75f40d26`. **Bez zmian.**

**ETAP 0: PASS**

## 3. ETAP 1 — profilowanie mapy

### Instrumentacja diagnostyczna

Dodane `indicators/map_timing.h` oraz timery w `map_indicator.cpp`. Domyślnie wyłączone: jedna zbuforowana gałąź na wywołanie, bez QPC.

- `TELEM_NVIDIA_MAP_TIMING=1`: czasy CPU sekcji nagrywania mapy.
- `TELEM_NVIDIA_MAP_TIMING=2`: dodatkowo izolujący `Flush()` przed mapą (drenuje poprzednie widżety) i po niej. Pomiar po mapie to **własne odtworzenie mapy**: teselacja, graf efektów, sterownik.
- Ablacja: istniejące `TELEM_NVIDIA_DIAG_SKIP` (R ślad, T kafelki+tło, M marker, L warstwa, P pitch, A atrybucja, B ramka).

Wszystko mierzone na produkcyjnym przebiegu harnessu: pełny klip 4558 kl., P1, 5 Mb/s, HUD rot 180°, podgląd włączony.

### Koszt CPU nagrywania (tryb 1, ms/klatkę)

| sekcja | ms |
|---|---|
| kafelki: wybór + 18,4 × `DrawBitmap` | 0,0154 |
| `DrawImage` (efekt 3DTransform) | 0,0033 |
| marker (Dot: Fill + DrawEllipse) | 0,0017 |
| `CommandList::Close` + `SetInput` | 0,0016 |
| `PushLayer` | 0,0009 |
| `DrawGeometry` śladu (tylko nagranie) | 0,0008 |
| tło | 0,0007 |
| `CreateCommandList` | 0,0005 |
| atrybucja / `PopLayer` | 0,0005 / 0,0005 |
| geometria zaokrąglonej maski | 0,0003 |
| aktualizacja okna przycięcia śladu (1 przebudowa na cały klip) | 0,0001 |
| ramka (width 0) | 0,0001 |
| **suma sekcji** | **≈0,036** |
| **`Render` mapy łącznie (tryb 1)** | **1,098** |

### Dokładna przyczyna kosztu Flush

Różnicę 1,06 ms między sumą sekcji a całym `Render` tworzy `SetTarget(commandList)`. Przełączenie celu kontekstu D2D wymusza **niejawny Flush całej dotychczasowej partii HUD**, czyli 30 widżetów rysowanych przed mapą.

W trybie 2 widać to bezpośrednio: `flush_pre` = 1,09 ms, a `Render` mapy spada do 0,036 ms.

Te ~1,1 ms to praca innych widżetów, nie mapy. Przy liczeniu per-widżet trafiała dotąd na konto mapy.

### Własne odtworzenie mapy (`flush_map`, tryb 2, ablacja)

| przebieg | flush_map ms | HUD ms | FPS |
|---|---|---|---|
| pełna mapa (3 przebiegi) | 0,748 / 0,890 / 0,909 | 2,43–2,88 | 311–362 |
| bez śladu (R) | **0,148** | 1,83 | 463 |
| bez kafelków i tła (T) | 0,462 | 2,13 | 408 |
| bez markera (M) | 0,732 | 2,39 | 369 |
| bez atrybucji (A) / ramki (B) | 0,904 / 0,909 | 2,87 | 311 |
| bez warstwy i maski (L) | **22,26** | 24,5 | 40 |
| płaska mapa, bez pitch (P): 49 kafelków | 1,718 | 3,77 | 241 |

### Ranking kosztów operacji mapy (CPU)

1. **Teselacja obrysu śladu: ≈0,60–0,76 ms/kl.** D2D na CPU przy odtwarzaniu.
   - Teseluje 1058 odcinków okna przycięcia (12 px, okrągłe łączenia) w obróconej przestrzeni pośredniej 3DTransform.
   - Transformacja (obrót Track-Up + przesunięcie) zmienia się co klatkę, więc wyniku teselacji nie da się użyć ponownie.
2. **Kafelki i tło: ≈0,29–0,45 ms.** Odtworzenie 18 bitmap do pośredniej tekstury efektu.
3. **Marker: ≤0,02 ms**, w granicach szumu.
4. **Nagranie CommandList, 3DTransform, warstwa, maska, atrybucja, ramka: ≈0,036 ms łącznie.**
5. **Niejawny Flush przy `SetTarget`: ≈1,09 ms**, ale to koszt poprzednich widżetów przeniesiony w czasie, a nie koszt mapy.

**Warstwa z maską jest konieczna:** bez niej rysowanie efektu kosztuje 22 ms. Płaska mapa jest droższa od pitch, bo rysuje 49 kafelków.

Wcześniejsze 0,35 ms „wpływu na D2D Flush” było zaniżone. Własne odtworzenie mapy to 0,75–0,91 ms; poprzednio część trafiła do Flush poprzedników.

**ETAP 1: PASS**

## 4. ETAP 2 — próby optymalizacji

Wszystkie warianty są przełączane zmiennymi środowiskowymi; domyślnie działa ścieżka produkcyjna. Parytet: 698 klatek wariantu „tylko mapa” (M), rot 180°, porównanie przed kodowaniem z `d9d2e7c9`.

| wariant | opis | HUD ms | FPS | parytet mapy vs d9d2e7c9 | wniosek |
|---|---|---|---|---|---|
| base | produkcja (okno kwadratowe, legacy) | 2,85–2,87 | 310–312 | — | — |
| **C** | CommandList nagrywana na **osobnym** `ID2D1DeviceContext` (brak `SetTarget` na kontekście HUD, brak niejawnego Flush) | 2,80–2,85 | 312–318 | **exact** | praca tylko się przesuwa: brak mierzalnego zysku |
| **U** | ponowne użycie CommandList przy bit-identycznym stanie mapy (lat, lon, heading) | 2,82–2,88 | 309–316 | **exact** | odtworzenie i teselacja i tak następują co klatkę: brak zysku |
| CU | C+U | 2,82–2,85 | 313–316 | exact | brak zysku |
| K | U + `D2D1_PROPERTY_CACHED` na efekcie pitch | 3,21–3,40 | 265–281 | **max 10, 6576 px w 690 kl.** | wolniej i niedokładnie: odrzucone |
| G | `ID2D1GeometryRealization` całej trasy (raz, skala świata) | **2,18** | **393–394** | **max 165, MAE 0,029, cały ślad** | inna rasteryzacja AA: odrzucone (eksperyment) |
| D | ślad przycięty do koła `need_r+32` wokół pozycji (6 przebudów) | 2,50–2,52 | 349–351 | max 9, 30 px w 10 kl. | niedokładne |
| **Q** | ślad przycięty co klatkę do **przeciwobrazu okna 576×576** w świecie (+ margines 40 px, odcinki otoczki zachowane) | **2,40–2,43** | **360–363** | **max 9, 39 px w 13 kl.** (rot 0°: identyczne) | **najlepszy zysk, niedokładne: eksperyment** |
| QCU | Q + C + U | 2,35–2,39 | 364–372 | jak Q | — |

### Dlaczego Q i D nie są bit-exact

- D2D teseluje obrys jako jedną ścieżkę algorytmem zamiatania. Topologia trójkątów przy krawędziach AA zależy od **całej** geometrii, także od odcinków leżących poza próbkowanym obszarem.
- Usunięcie odległych odcinków zmienia podział na trójkąty w widocznym obszarze. Skutek to pojedyncze piksele 2–5 na klatkę, Δ ≤ 9/255, wyłącznie na krawędziach śladu.
- Geometrycznie ślad jest identyczny: te same odcinki w obszarze widocznym, ta sama grubość, łączenia, AA, perspektywa, obrót i zoom. Granice geometrii są zachowane dzięki otoczce.

**Uwaga, istniejąca produkcja:**

- Z tego samego powodu obraz z `d9d2e7c9` przy długich trasach zależy od historii przebudów obecnego okna przycięcia (legacy). W tym klipie była tylko 1 przebudowa.
- Komentarz w kodzie zakładający identyczność przy dowolnym oknie nie jest w pełni prawdziwy na poziomie LSB.
- Nie poprawiałem tego (poza zakresem). Do udokumentowania w osobnym zadaniu.

### Pozostałe kierunki

| kierunek | wynik |
|---|---|
| Eliminacja zbędnych Flush | mapa nie ma własnego Flush; jedynym jest niejawny przy `SetTarget`, a jego usunięcie (C) nie zmienia całkowitego CPU |
| Redukcja liczby poleceń D2D | nagranie i tak kosztuje 0,036 ms, potencjał jest pomijalny |
| Prekomputacja części statycznych | geometria maski i markera to <0,001 ms, potencjał pomijalny |
| Cache wyjścia mapy (pełnoekranowa bitmapa jak Segment Bar) przy postoju | **nie wdrożony** (opis niżej) |

Dlaczego cache wyjścia mapy nie został wdrożony:

- Byłby dokładny tylko wtedy, gdy pod mapą nie ma pikseli wcześniejszych widżetów. Zależy to od układu, a nie od samej mapy.
- Pomaga wyłącznie przy postoju. W tym klipie 1532 z 4558 klatek stoją w miejscu (start, klatki 0–1533); w czasie jazdy nie pomaga wcale.

**ETAP 2: brak dokładnej optymalizacji z mierzalnym zyskiem.** Najlepsza niedokładna (Q) jest opisana niżej jako propozycja.

## 5. ETAP 3 — testy

### 5.1 Przeplatane A–D

Kanoniczny harness `tools/rtx_hud_d2d_repro.py`: GX010427 + `2026-11-05_14-52-37.fit`, `def_layout.json`, 4558 kl., HEVC Main10/HLG, VBR 5M, P1, podgląd. Kolejność A,B,C,D × 3, jeden proces na przebieg.

„Nowa DLL” = kandydat eksperymentalny Q (`3b7fadcb…`); dokładne warianty nie dawały zysku.

| | DLL | FPS (3×) | śr. FPS | HUD CPU ms (3×) | NVENC submit ms | VRAM MB | W (śr.) | Wh / eksport | MP4 |
|---|---|---|---|---|---|---|---|---|---|
| **A** pełny HUD | d9d2e7c9 | 307,6 / 307,0 / 291,5 | **302,0** | 2,896 / 2,900 / 3,081 → **2,959** | 0,201 | 875 | 66,9 | 0,322 | OK ×3 |
| **B** pełny HUD | 3b7fadcb (Q) | 345,0 / 364,8 / 365,0 | **358,3** | 2,531 / 2,393 / 2,389 → **2,438** | 0,204 | 875 | 72,8 | 0,306 | OK ×3 |
| **C** bez mapy | d9d2e7c9 | 435,0 / 439,8 / 434,5 | 436,4 | 1,949 / 1,923 / 1,949 → 1,940 | 0,201 | 860 | 78,8 | 0,270 | OK ×3 |
| **D** bez mapy | 3b7fadcb (Q) | 441,3 / 436,2 / 448,3 | 441,9 | 1,916 / 1,938 / 1,883 → 1,913 | 0,200 | 860 | 79,1 | 0,271 | OK ×3 |

Wnioski z pomiaru:

- **Koszt mapy w HUD (A−C)** w cyklach: 0,948 / 0,978 / 1,132 ms → **≈1,02 ms**. Dla Q (B−D): 0,615 / 0,455 / 0,506 → **≈0,53 ms**.
- **Para A−B:** −0,37 / −0,51 / −0,69 ms. W cyklu 0 w tle działał `TiWorker.exe` (Windows Update): przebieg B0 2,53 ms.
- **C vs D** są w granicach szumu, czyli Q zmienia wyłącznie koszt mapy.
- **Obciążenie GPU wg NVML:** 24 % (A) vs 26 % (B), NVENC 52 % vs 58 % proporcjonalnie do FPS, zegar GPU 2482–2550 vs 2625–2700 MHz.
- **Czas GPU D2D i podział CPU:** osobna seria `--timing` ze znacznikami GPU D3D11, przeplatana A, B, A, B, pełny klip.

  | | FPS | HUD CPU ms | wywołania widżetów ms | końcowy D2D Flush ms | **GPU D2D ms (mediana / średnia)** |
  |---|---|---|---|---|---|
  | A d9d2e7c9 | 304,4 / 305,6 | 2,926 / 2,914 | 1,638 / 1,605 | **1,135 / 1,155** | **0,448 / 0,469**, 0,447 / 0,468 |
  | B Q 3b7fadcb | 353,4 / 353,8 | 2,469 / 2,466 | 1,615 / 1,610 | **0,701 / 0,699** | **0,404 / 0,417**, 0,404 / 0,416 |

  Cały zysk Q leży w końcowym Flush (−0,44 ms), czyli w teselacji odtwarzanego śladu. Czas GPU spada o 0,044 ms.
- **Moc i energia:** moc rośnie z FPS, energia na eksport spada o ~5 % (0,322 → 0,306 Wh).
- **Warunki:** wszystkie przebiegi w podobnym obciążeniu (proces 124–140 % CPU, `cpu_perf` ≈133, temp. GPU 44–54 °C). Wszystkie przebiegi **PASS**: 4558 klatek, Main10, HLG (arib-std-b67), AAC.

### 5.2 Parytet pikselowy (powierzchnia HUD przed kodowaniem)

Klatki do porównania:

- 698 klatek na wariant: okna 0–23 (postój), 136–147, 1080–1091, 1585–1600 (pojawienie się kursu), 1690–1719 (najszybszy zakręt), 2260–2283, 4530–4557 (koniec klipu).
- Do tego co 8. klatka całego klipu: wszystkie zakręty Track-Up, zmiany markera i przesunięcia trasy, różne obszary kafelków, początek i koniec.

Warianty:

- A: pełny HUD.
- M: tylko mapa.
- Sekwencja H: zmiana stylu i rozmiaru → rot 0 → rot 180 → nowe urządzenie D3D11/D2D.
- Rotacja HUD 180° oraz M z rotacją 0°.

| porównanie z d9d2e7c9 | A | M (rot 180) | M (rot 0) | H1–H5 |
|---|---|---|---|---|
| `a2d744b3` (źródło + instrumentacja, wyłączona) | **0 / 0 px** | **0** | **0** | **0** |
| `c7861315` (finalne źródło repo, domyślne ustawienia) | **0** | **0** | **0** | **0** |
| C, U (exp2 `bc6ad65a`) | — | **0** | — | — |
| Q (`66fbb1f9`, env Q) | max 9, 39 px, 13 kl., MAE 6,9e-9 | jak A | max 9, 39 px, 13 kl. | — |
| Q domyślnie (`3b7fadcb`) vs Q env (`66fbb1f9`) | — | **0** (identyczne) | — | — |
| D | max 9, 30 px, 10 kl. | jak A | max 9, 30 px | — |
| K | — | max 10, 6576 px, 690 kl. | — | — |
| G | — | max 165, 4,25 M px, wszystkie | — | — |

Uwagi:

- Pełny HUD A daje te same różnice co sama mapa. Kompas i Segment Bar w obu DLL działają identycznie, więc wcześniej zaakceptowane różnice AA nie pojawiają się jako nowe.
- Klatki z różnicą dla Q: 1856, 1928, 2752, 2880, 2952, 3088, 3320, 3328, 3904, 3992, 4072, 4120, 4504. W każdej 2–5 pikseli na krawędzi śladu.

### 5.3 Eksport i kolejka (produkcyjna DLL)

- Harness kolejki (GUI headless), 300 kl., P1/5M, podgląd: job `done`, 117 FPS.
- Plik wynikowy: HEVC Main 10, `arib-std-b67`, 300 pakietów, rotacja −180°, AAC LC (`[NVIDIA LIVE MUX] audio=copy segments=1`). Bez wydzielania audio i bez remuksu.
- Log potwierdza `telem_nvenc_native.dll sha256=d9d2e7c9…`.
- Wszystkie testy dobiegły końca z kodem 0, bez pozostawionych procesów.

**ETAP 3: PASS** (pomiary i parytet wykonane; wynik parytetu dla Q = DIFF).

## 6. ETAP 4 — wdrożenie

- **Nie wdrożono.** Jedyna optymalizacja z powtarzalnym zyskiem (Q: −0,50 ms HUD, ≈−0,49 ms mapy, +18,6 % FPS) zmienia piksele mapy. Dokładne warianty (C, U) nie dają mierzalnego zysku.
- Produkcja: `runtime/nvidia/bin/telem_nvenc_native.dll` = **`d9d2e7c913b9568315a2292ea9f8d834635b42107fa1b41b51673ae090da33c1`**, `runtime/runtime_manifest.json` bez zmian.
- **Źródło w repozytorium:** domyślne zachowanie = produkcja (`kRouteCullDefault='1'`, eksperymenty wyłączone). Build `c7861315` jest bit-exact z d9d2e7c9 (A/M/H, rot 0/180). ABI 656 B bez zmian, bo nie zmieniano struktur ani eksportów.

### Propozycja do decyzji użytkownika

- **Co daje:** włączenie Q (`TELEM_NV_MAP_ROUTE_CULL=Q` albo domyślnie przez `kRouteCullDefault='Q'`) daje ≈358 zamiast ≈302 FPS w tym teście.
- **Koszt w obrazie:** pojedyncze piksele krawędzi śladu do 9/255.
- **Gotowa DLL:** `3b7fadcb47340a6c360fd9946d05815709c06da9b08c8a8bd4bf183f35c9306` (scratchpad sesji, `map/dll/cand_q.dll`). Poza `runtime`, niewdrożona.
- **Ryzyko przy długich trasach:** Q przegląda co klatkę wszystkie punkty trasy, a nie tylko okno. Przy wielogodzinnym FIT koszt przebudowy (tu 0,017 ms) rośnie liniowo. Przed wdrożeniem należałoby ograniczyć przegląd do okna legacy.

## 7. Zmienione pliki

- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_timing.h` (nowy): diagnostyka czasów mapy, domyślnie wyłączona.
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.{h,cpp}`:
  - timery sekcji;
  - `Render` → `RenderMap` (podział tylko dla pomiaru Flush);
  - eksperymentalne okna śladu D/Q (`TELEM_NV_MAP_ROUTE_CULL`);
  - eksperymenty C/U/K/G (`TELEM_NV_MAP_EXP`).

  Domyślnie wszystko wyłączone, co jest udowodnione parytetem bit-exact.
- `tools/user_data_isolation.py` (nowy), `tests/test_user_data_isolation.py` (nowy), `tests/conftest.py`, `tests/test_gui_v3_runtime_acceptance.py`.
- `tools/rtx_hud_d2d_repro.py`, `tools/queue_restart_harness.py`, `tools/rtx_hud_d2d_parity.py`: izolacja; w parity dodatkowo wariant M i `--stride`.

## 8. Izolacja backendów

- Zmiany natywne dotyczą wyłącznie `src/native/nvidia/.../map_indicator*` i `map_timing.h`.
- Nie zmieniono: AMD, Intel, Pascal P400, Generic, `runtime/*`, manifestu, presetów, kolejki ani konfiguracji użytkownika.
- Cache kompasu i Segment Bar pozostają bez zmian (A bit-exact).
- `def_layout.json`, MP4 i FIT nietknięte.
- `C:\_DEV\SportCamHUD` nie był dotykany; nie utworzono worktree.

## 9. Ryzyka i otwarte sprawy

- **Q i G:** do decyzji użytkownika (różnice pikseli).
- **Obraz legacy przy długich trasach** zależy od historii przebudowy okna przycięcia (LSB). To istniejące zachowanie, do osobnego zadania.
- **NOT TESTED:**
  - inne rozdzielczości niż 4K;
  - styl markera Directional;
  - mapa bez pitch i inne zoomy;
  - eksport z kandydatem Q przez GUI (jest tylko harness).
- **NOT MEASURED:** czas GPU D2D wariantów C i D (bez mapy). Dla A i B zmierzony w osobnej serii, bo znaczniki GPU wymagają trybu `--timing`.
- **PID 44364** z innej sesji nadal działa i trzyma starą DLL; plik `*_moved_inuse.dll` można usunąć po jego zakończeniu.

## 10. Podsumowanie

| etap | wynik |
|---|---|
| 0 Bezpieczeństwo testów | **PASS** |
| 1 Profilowanie | **PASS** |
| 2 Optymalizacja bit-exact z zyskiem | **FAIL** (brak; najlepsza Q −0,50 ms jest niedokładna → eksperyment) |
| 3 Testy A–D, parytet, eksport | **PASS** |
| 4 Wdrożenie | **NOT DEPLOYED** (zgodnie z regułą) |
| **Całość** | **PARTIAL** |
