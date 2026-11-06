# RAPORT — NVIDIA Native D3D11: produkcyjne wdrożenie przycinania śladu mapy Q

Data: 2026-11-06 · RTX 5070 Ti · Decyzja użytkownika: wdrożyć istniejący wariant Q.

- **Zaakceptowane różnice:** AA krawędzi śladu ≤ 9/255 (39 px w 13 z 698 klatek).
- **Bez dodatkowych optymalizacji długich tras.**

**Status: PASS — wdrożone.** Nowa produkcyjna DLL: **`b7dedb9a8d19cd777483e70414fdd931d4419790032023fe364011f03ed1e919`** (3 973 199 B). Poprzednia DLL: `d9d2e7c9…`.

## 1. Weryfikacja wariantu

Kod Q jest dokładnie taki jak w `Raporty/RAPORT_NVIDIA_MAP_D2D_CPU_OPTIMIZATION.md` (commit `9652d51`).

- **Pochodzenie kandydata `3b7fadcb`:**
  - zbudowany 17:54:07 z tych samych źródeł co `c7861315` (17:54:42), z jedyną różnicą `kRouteCullDefault='Q'`;
  - sumy wszystkich `.cpp` z manifestu buildu (`build/nvidia_hud_p0/manifest.json`) zgadzają się z zacommitowanymi plikami po normalizacji CRLF→LF;
  - nagłówki `map_indicator.h` i `map_timing.h` są identyczne z HEAD.
- **Zmiana źródła:** wyłącznie stała `kRouteCullDefault = 'Q'` plus komentarz w `map_indicator.cpp`. Algorytm Q bez zmian.
- **Kompas i Segment Bar:** bez zmian, cache domyślnie aktywne.
- **Build i równoważność z kandydatem:**
  - Build z repo to `b7dedb9a`. Buildy nie są bajtowo powtarzalne, dlatego równoważność z kandydatem `3b7fadcb` udowodniono pikselowo.
  - `b7dedb9a` vs `3b7fadcb`: **bit-exact**.
  - `b7dedb9a` vs Q z raportu (`66fbb1f9`, env Q): **bit-exact** (A, M, rot 0 i 180).
- **Wyłączenie Q:** `TELEM_NV_MAP_ROUTE_CULL=1` przywraca dotychczasową ścieżkę. Pomiar: A+M **bit-exact z d9d2e7c9**. Wartość `0` rysuje całą trasę.

## 2. Walidacja

### ABI

- `tests/test_nvidia_telemetry_abi.py`: **5 passed**. `TelemFrameState` ma 656 B w Pythonie i w nagłówku buildu produkcyjnego.
- Struktury i eksporty DLL nie były zmieniane.

### Parytet przed kodowaniem

Porównanie z `d9d2e7c9` na 698 klatkach na wariant: okna postoju, pojawienia się kursu, najszybszego zakrętu i końca klipu oraz co 8. klatka.

| wariant | max_diff | MAE | różne px | klatki z różnicą |
|---|---|---|---|---|
| A pełny HUD, rot 180 | 9 | 6,9e-9 | 39 | 13 |
| M sama mapa, rot 180 | 9 | 6,9e-9 | 39 | 13 |
| M sama mapa, rot 0 | 9 | 6,9e-9 | 39 | 13 |
| H1–H5 (zmiana stylu i rozmiaru, rot 0/180, nowe urządzenie) | 0 | 0 | 0 | 0 |

- **Wszystkie różniące się piksele leżą na krawędzi śladu:** 78 z 78 (rot 180, A+M) i 39 z 39 (rot 0). Sprawdzone automatycznie (`edge_check.py`): w sąsiedztwie 7×7 każdego piksela produkcji jest i ślad, i tło.
- **Nie stwierdzono innych artefaktów.** Brak przesunięcia trasy, znikających fragmentów śladu, różnic kafelków, markera, kompasu ani pozostałych widżetów.
- Pełny HUD ma te same piksele co sama mapa.

### Wydajność (kanoniczny harness, pełny klip 4558 kl., P1, 5 Mb/s, podgląd)

| seria | DLL | FPS | HUD CPU ms |
|---|---|---|---|
| referencja A–D (poprzedni raport, 3×) | d9d2e7c9 | 302,0 | 2,959 |
| referencja A–D (poprzedni raport, 3×) | Q 3b7fadcb | 358,3 | 2,438 |
| potwierdzenie (A,B,A,B) | d9d2e7c9 | 374,3 / 369,0 | 2,351 / 2,392 |
| potwierdzenie (A,B,A,B) | Q b7dedb9a | 430,3 / 399,7 | 2,004 / 2,184 |

- System był w szybszym stanie CPU niż przy serii referencyjnej; tę zmienność opisuje wcześniejszy raport o reprodukowalności.
- W parach Q daje −0,35 i −0,21 ms HUD, czyli +15 % i +8 % FPS. Kierunek jest zgodny z referencją.
- Czas GPU D2D z poprzedniego raportu: 0,448 → 0,404 ms.

### Rzeczywisty eksport GUI i kolejki

Harness `tools/queue_restart_harness.py`: headless GUI, prawdziwe widżety, kolejka z dysku, izolowane APPDATA i LOCALAPPDATA. Pełny klip GX010427 + `2026-11-05_14-52-37.fit`, P1, 5M, podgląd.

| | przed podmianą (override na b7dedb9a) | po podmianie (bez override) |
|---|---|---|
| status zadania | done, exit 0 | done, exit 0 |
| DLL w logu | `b7dedb9a` | `runtime\nvidia\bin\telem_nvenc_native.dll` `sha256=b7dedb9a` |
| FPS pipeline / zadanie | 439,8 / 391,0 | 437,0 / 388,4 |
| hud_d2d_ms | 1,96 | 1,97 |
| MP4 (ffprobe) | HEVC Main 10, yuv420p10le, 3840×2160, arib-std-b67 (HLG), bt2020, 4558 pakietów | to samo |
| rotacja | −180 | −180 |
| audio | AAC LC, `[NVIDIA LIVE MUX] audio=copy segments=1` | to samo |
| VBR / bitrate | `Default VBR`, 5,53 Mb/s strumień wideo | to samo |
| QP | mean 44,08, median 45, p95 49, I 41,05, P 44,09 | to samo |
| podgląd | polled / emitted / received / displayed = 21 / 21 / 21 / 21 | to samo |
| W / Wh | śr. 84,5 W, maks. 101,3 W, 0,269 Wh | śr. 82,4 W, maks. 98,1 W, 0,267 Wh |
| remux, ekstrakcja audio, `.tmp` | brak | brak |
| pozostałe procesy ffmpeg | brak | brak |

Kontrola wizualna: wyjęta z MP4 klatka ≈1710 (w ruchu). Widoczne kafelki, ciągły ślad dochodzący do markera, marker Dot, kompas z igłą i pozostałe widżety poprawne.

## 3. Wdrożenie

- **Kopia produkcyjnej `d9d2e7c9`:** `scratch/nvidia_dll_rollback/telem_nvenc_native_d9d2e7c9.dll` + `runtime_manifest_d9d2e7c9.json`. Wcześniejsza kopia `db946fc2` pozostaje.
- **Podmiana:** `runtime/nvidia/bin/telem_nvenc_native.dll` → `b7dedb9a`.
- **Manifest:** `runtime/runtime_manifest.json`, wpis `nvidia/bin/telem_nvenc_native.dll`: sha256 `b7dedb9a…`, size 3973199. Wpis NVIDIA jest zgodny z plikiem.
- **Test manifestu nadal nie przechodzi**, z przyczyn sprzed tej zmiany i poza jej zakresem: `intel/bin/telem_intel_native.dll` (rozmiar), brak 7 bibliotek FFmpeg Intel w `runtime/intel/bin`, `nvidia/bin/telem_nvenc_p400.dll` (Pascal). Nie ruszano ich.
- **Aplikacja ładuje nową DLL:** potwierdzone w logu eksportu po podmianie.
- **Powrót:**
  - bez podmiany pliku: `TELEM_NV_MAP_ROUTE_CULL=1`;
  - pełny: skopiować `telem_nvenc_native_d9d2e7c9.dll` i manifest z kopii.

## 4. Ustawienia użytkownika

- Wszystkie testy tego etapu działały na izolowanych APPDATA/LOCALAPPDATA.
- **Incydent:** `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json` został nadpisany o **18:51:11** (sha `a1aa54a8`).
  - Nadpisanie nie pochodzi z harnessów tego zadania.
  - Treść odpowiada scenariuszowi „L3b” z równoległej pracy nad logowaniem HUD (`tools/nvidia_short_real_export.py`, nieizolowany): 5 wskaźników, `temp_text source=gpx`, P3/40M.
- **Przywrócone** z kopii tylko do odczytu (`scratch/map_opt/user_backup/active_layout.json`, `47ab34ed`). Nadpisana wersja zachowana jako `active_layout_clobbered_1851_a1aa54a8.json`.
- **Stan końcowy:** `active_layout.json 47ab34ed`, `app_preferences.json 0869a3c8`, `export_queue.json 38f7ee51`, `def_layout.json 75f40d26`, czyli bez zmian względem początku.

## 5. Znane ograniczenie

- **Długie trasy:** Q przy każdej nowej klatce przegląda wszystkie punkty trasy (`BuildRouteSubset`). Tu kosztuje to 0,017 ms/kl.; przy wielogodzinnym FIT koszt rośnie liniowo.
- Zgodnie z decyzją użytkownika nie optymalizowano tego i nie jest to warunkiem wdrożenia.

## 6. Izolacja i zakres

- **Zmienione pliki:**
  - `map_indicator.cpp` (stała domyślna);
  - `runtime/nvidia/bin/telem_nvenc_native.dll`;
  - `runtime/runtime_manifest.json` (wpis NVIDIA);
  - ten raport.
- Nie zmieniano: AMD, Intel, Pascal P400, Generic, kompasu, Segment Bar, GUI, kolejki, `def_layout.json` ani MP4/FIT.
- Nie wykonywano operacji git init, reset ani push. Nie tworzono worktree.
- **NOT TESTED:** rozdzielczości inne niż 4K, marker Directional, mapa bez pitch.

## 7. Wynik

| kryterium | wynik |
|---|---|
| wariant zgodny z raportem | PASS |
| ABI 656 B | PASS |
| parytet w zatwierdzonym zakresie, tylko krawędzie śladu | PASS |
| pełny HUD (pozostałe widżety bit-exact) | PASS |
| eksport GUI i kolejki, podgląd, ffprobe, LIVE MUX, VBR, QP, W/Wh, rotacja | PASS |
| podmiana, manifest, ładowanie nowej DLL, test po wdrożeniu | PASS |
| ustawienia użytkownika | PASS (po przywróceniu pliku nadpisanego przez inną sesję) |
| **Całość** | **PASS** |
