# RAPORT — P2: optymalizacja Ruler Altitude i Time Display (NVIDIA Native D3D11, RTX 5070 Ti)

Data: 2026-11-05 · Materiał: `GX010414.mp4` + FIT z P1 (nie benchmark kanoniczny) · 240 klatek, HEVC Main10/HLG, P1, 5 Mb/s.

## 0. Kontrola punktu wyjścia (wg uzupełnienia 16:28)
* ABI: C++ `sizeof(TelemFrameState)=656` (kompilacja próbna nagłówka `src/native/nvidia/d3d11_nvenc_pipeline/include`), `static_assert==656` obecny, Python `ctypes.sizeof=656`.
* Baza `90429ad8…` zweryfikowana przed zmianami (kopia: `scratch/rtx_hud_p0/dll_90429ad8_baseline.dll`): wielostanowy stride check PASS (start 0 i 26880). Dopiero potem zmieniano kod.
* Źródło budowy: wyłącznie `src/native/nvidia/d3d11_nvenc_pipeline` przez `tools/build_nvidia_native.py` (656 B). Żadne starsze pliki nie nadpisywały nowszych zmian. Pascal P400 niezmieniony (SHA `9ae958ea…` / `ca63aa12…`).
* W trakcie pracy `runtime/nvidia/bin/telem_nvenc_native.dll` była celowo zastępowana kolejnymi buildami testowymi (baza trzymana osobno); finalna wersja: §7.

## 1. Zmierzone źródła narzutu
Profiler CPU (`TELEM_NVIDIA_HUD_PROFILE=1`, 240 klatek): **czas CPU wywołań D2D jest mały** — time_display 9,1 ms (0,04 ms/kl.), alt_text 16,0 ms (0,07 ms/kl.); zasoby D2D 68 / 333 na 240 klatek (liczba ≈1100 z P1 dotyczyła zestawu 10 wskaźników).
Rzeczywisty koszt leży w pracy GPU/EndDraw: `hud_d2d_ms` samego zegara 0,84 ms vs pusty HUD 0,20 ms, ruler wysokości 0,58 ms. Przyczyna: co klatkę D2D od nowa teseluje i rasteryzuje obrysowane (stroke 2·outline) geometrie glifów oraz setki kresek z cieniem, choć treść jest niezmienna: ruler (tor, podziałki, tytuł, etykiety min/mid/max) jest w 100 % statyczny, a zegar zmienia się tylko, gdy zmieni się jeden z 4 ciągów (≈ raz/s). Istniejący cache geometrii tekstu nie usuwał kosztu rasteryzacji — stąd buforowanie wyniku rysowania.

## 2. Wdrożone zmiany (tylko `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators`)
* nowy `static_layer_cache.h`: `DrawCachedStatic()` — treść rysowana RAZ do bitmapy BGRA premult o rozmiarze całego celu, tą samą transformacją co ścieżka bezpośrednia (w tym obrót HUD 180°), potem kopiowana 1:1 (`DrawBitmap`, NEAREST, ten sam prostokąt). Kwalifikuje się tylko transformacja osiowa z całkowitym przesunięciem; w innym razie rysowanie bezpośrednie. Cel nie-bitmapowy (sondowanie FX przez command list) — rysowanie bezpośrednie bez zapamiętywania.
* `bar_indicator.cpp/.h`: statyczna część rulera poziomego i pionowego (tor, podziałki, tytuł, etykiety) w warstwie cache; marker i tekst wartości rysowane dynamicznie co klatkę (przewijanie, wartości ujemne, min/max, auto_scale, jednostki bez zmian — zależą tylko od stylu i wartości).
* `time_display_indicator.cpp/.h`: cały widżet (ikona + 4 linie) w warstwie cache z sygnaturą = hash 4 ciągów stanu; zmiana tekstu/stylu/ikony/zasobów (`DiscardDeviceResources`, `SetIcon`) unieważnia warstwę. Wiele widżetów ma osobne warstwy (test R2).
* Przełącznik diagnostyczny: `TELEM_NVIDIA_STATIC_CACHE=0` (wyłącza), `=B` (tylko rulery), `=T` (tylko zegar).
* Odrzucone: bitmapa przycięta do ramki z przesunięciem początku i sondą extent (nie poprawiała zgodności; usunięta).
Nieruszane: ABI, mapa, FX, fonty, FIT/GPMF, pozostałe renderery.

## 3. Czas tworzenia i liczba zasobów D2D (240 klatek)
| wskaźnik | baza | nowa |
|---|---|---|
| time_display solo | 68 zasobów | 85 (+17: bitmapa i przebudowy przy zmianie tekstu, ≈8 s materiału) |
| alt_text solo | 333 | 334 (+1 bitmapa) |
| alt + zegar | 332 + 68 | 333 + 85 |

Czas CPU D2D (draw_ms/240 kl.): zegar 9,1 → 8,9; alt 16,0 → 13,3; w parze alt 13,2 → 10,7, zegar 6,8 → 5,3. Zysk pochodzi z GPU/EndDraw, nie z liczby zasobów. Przebudowy warstwy: ruler 1 na przebieg (wcześniej pełne rysowanie 240×), zegar ≈ 8 (jedna na sekundę materiału).

## 4. FPS i ms przed/po (3 powtórzenia naprzemiennie baza/nowa; mediana [min–max])
| wariant | wsk. | loop FPS baza | loop FPS nowa | calk. FPS baza / nowa | hud_d2d ms baza | hud_d2d ms nowa | VRAM MB baza / nowa | RAM szczyt MB baza / nowa |
|---|---|---|---|---|---|---|---|---|
| A bez HUD | 0 | 510 [508-512] | 512 [511-514] | 200 [198-201] / 200 [200-201] | 0.20 [0.20-0.20] | 0.19 [0.19-0.21] | 3095 [3095-3095] / 3095 [3095-3095] | 1981 [1980-1989] / 1988 [1982-1988] |
| C tylko Time Display | 1 | 503 [496-503] | 507 [498-508] | 237 [236-239] / 236 [234-238] | 0.84 [0.83-0.88] | 0.35 [0.34-0.37] | 3095 [3095-3095] / 3162 [3162-3162] | 2098 [2097-2106] / 2104 [2097-2111] |
| B tylko Altitude Ruler | 1 | 509 [505-511] | 511 [510-513] | 236 [235-237] / 238 [237-239] | 0.58 [0.57-0.58] | 0.40 [0.40-0.40] | 3095 [3095-3096] / 3129 [3129-3130] | 2110 [2109-2111] / 2103 [2102-2110] |
| D oba | 2 | 504 [501-507] | 508 [507-509] | 235 [234-236] / 237 [236-237] | 1.07 [1.06-1.14] | 0.46 [0.44-0.48] | 3095 [3095-3096] / 3196 [3196-3197] | 2111 [2105-2111] / 2103 [2103-2113] |
| E test.json | 6 | 489 [479-492] | 499 [499-502] | 172 [167-173] / 172 [171-173] | 1.60 [1.57-1.67] | 0.97 [0.95-0.97] | 3136 [3136-3136] / 3205 [3205-3205] | 2237 [2227-2242] / 2247 [2236-2248] |
| F 10 wsk. z efektami | 10 | 319 [314-321] | 491 [485-492] | 128 [127-129] / 149 [147-150] | 2.71 [2.70-2.75] | 1.40 [1.38-1.40] | 3136 [3136-3137] / 3305 [3305-3306] | 2173 [2173-2173] / 2198 [2198-2199] |
| G mapa+Alt+Time | 3 | 495 [494-502] | 508 [504-508] | 227 [223-229] / 229 [228-231] | 1.37 [1.31-1.41] | 0.70 [0.69-0.70] | 3112 [3112-3113] / 3213 [3213-3213] | 2248 [2235-2250] / 2241 [2239-2242] |

Wszystkie przebiegi `status=PASS`; wczytane DLL: `90429ad8` (baza) i `db946fc2` (nowa). Zysk poza szumem (rozrzut ≤ 0,05 ms HUD, ≤ 3 % FPS): HUD zegara 0,84→0,35 ms (−58 %), rulera 0,58→0,40 (−31 %), obu 1,07→0,46, test.json 1,60→0,97, 10 wskaźników 2,71→1,40 (loop FPS 319→491, +54 %), mapa+Alt+Time 1,37→0,70. Loop FPS lekkich wariantów bez zmian (limit dekodowania/NVENC ≈ 500 FPS) — tam zysk widać tylko w `hud_d2d_ms`. Koszt: **VRAM +34…+170 MB** (bitmapa 33 MB na wskaźnik z cache). Osobny koszt względem pustego HUD: Altitude 0,38→0,20 ms, Time Display 0,64→0,15 ms. Użycie CPU % procesu: NOT MEASURED.

## 5. Zgodność pikselowa (baza 90429ad8 vs nowa; każda DLL w osobnym procesie, nieskompresowane powierzchnie, exit 0 dla A i B)
Test sekwencyjny: ten sam wielostanowy upload co w eksporcie, 3 okna po 32 kolejne klatki (początek / środek / koniec nagrania; przejścia sekund, brak próbek na początku), 20 układów: B (zegar), F, G, H, N, L, M, O, P1–P6 (alt: zakres ujemny, wyższy, Comic Sans, 0–300 z `major_step`, pozycja ułamkowa, auto_scale), Q1–Q4 (zegar: Consolas, rozmiar, bez daty/avg, Comic + bez elapsed), R1 (alt+zegar), R2 (dwa zegary).
* **15/20 układów: `max_diff=0, MAE=0, different_pixels=0` na 96 kolejnych klatkach** (B, F, G, H, N, P1, P2, P4, P5, P6, Q1–Q4, R2).
* **5/20 NIE spełnia warunku max_diff=0:** L (21 px, max 14), M (18, 14), O (62, 16), P3 — alt + Comic (40, 15), R1 — alt + zegar (38, 14). Wyłącznie pojedyncze piksele antyaliasingu na obrysie liter (alfa 115↔129), ≤ 62 px na 8,3 mln × 96 klatek (MAE ≤ 5·10⁻⁷).
* Stride check nowej DLL: 13/14 układów exact w 3 oknach; **O dla start=0, k=50: 2 px, max 16** (to samo zjawisko; błąd ABI dawałby tysiące pikseli).

**Ustalanie źródła (NIEZAMKNIĘTE).** Odrzucone hipotezy: (a) przesunięcie początku bitmapy / precyzja float (pełnoekranowa bitmapa bez przesunięcia — bez zmian), (b) sonda extent command list (usunięta — bez zmian), (c) jeden z dwóch cache: `=B` i `=T` osobno też dają różnice. Różnica zależy od historii rysowania (R1: świeży renderer vs po innym oknie — 1 px), nie od treści. Najbardziej prawdopodobne: rasteryzacja AA tej samej ścieżki do bitmapy pośredniej vs bezpośrednio do celu różni się na pojedynczych pikselach przy częściowym pokryciu — **NIEUDOWODNIONE**.

**Decyzja wdrożeniowa:** dokładna zgodność nie została osiągnięta w 5/20 układów. Optymalizacja jest wdrożona w `runtime` z udokumentowanym odchyleniem (≤ 16/255 na pikselach obrysu liter, niewidoczne), z przełącznikiem `TELEM_NVIDIA_STATIC_CACHE=0` i zachowaną bazą. Jeśli wymagane jest bezwzględne `max_diff=0`, przywrócić bazę: `copy scratch\rtx_hud_p0\dll_90429ad8_baseline.dll runtime\nvidia\bin\telem_nvenc_native.dll` (oraz w `runtime/runtime_manifest.json` sha `90429ad8…` / 3922129 B).

### 5a. DECYZJA UŻYTKOWNIKA (po raporcie)
Użytkownik **zaakceptował udokumentowane odstępstwo pikselowe** i zdecydował o pozostawieniu DLL `db946fc2…` (nie przywracać `90429ad8`). Akceptacja dotyczy wyłącznie: 15/20 układów bit-exact, w pozostałych ≤ 62 różniące się piksele i `max_diff ≤ 16/255` (antyaliasing obrysu liter), pod warunkiem poprawnej geometrii, wartości, fontów i animacji. **Zgodność bitowa NIE jest pełnym PASS** — kryterium `max_diff=0` pozostaje niespełnione w 5/20 układów i jest tu zapisane jako zaakceptowany wyjątek. Dalszych eksperymentów z rasteryzacją AA nie prowadzono.
Zachowane: DLL `db946fc2`, zgodny `runtime_manifest.json` (sha + rozmiar), ABI 656 B, przełącznik `TELEM_NVIDIA_STATIC_CACHE=0`, kopia poprzedniej DLL `scratch/rtx_hud_p0/dll_90429ad8_baseline.dll`.

### 5b. Końcowa kontrola unieważniania cache (`tools/rtx_hud_cache_invalidation_check.py`)
Jeden uchwyt potoku z historią cache, 19 kroków: zmiana tekstu zegara (następna sekunda), przewijanie do klatki 0 / środka / końca, 6 kolejnych klatek przez granice sekund, obrót HUD 180→0→180, zmiana fontu (Comic Sans), rozmiaru (zegar 2,0, alt 22), zakresu (−20…40), wyglądu (flagi, cień), zmiana presetu (zestaw test.json) i powrót do projektu. Wynik: **dla każdego kroku obraz z cache == obraz bez cache (`TELEM_NVIDIA_STATIC_CACHE=0`) z identyczną historią: `diff_px=0, max_diff=0` (19/19)**; kroki realnie zmieniały obraz (9,9 tys.–319 tys. px względem poprzedniego), czyli test jest czuły na stary cache. Uwaga metodologiczna: porównanie ze „świeżym" rendererem daje 2 kroki FAIL (przewinięcie do klatki 0, zmiana presetu) **także przy wyłączonym cache** — artefakt harnessu/stanu (set_indicators bez wykresów/mapy; zależność od historii klatek), niezwiązany z cache; kryterium rozstrzygające to porównanie ON vs OFF. Zmiana rozdzielczości: potok ma stały cel 3840×2160 na uchwyt, a warstwa jest budowana per uchwyt i unieważniana przy zmianie transformacji/rozmiaru celu — osobny test innej rozdzielczości eksportu **NOT TESTED**.

## 6. Test ABI 656 B
Python/C++ = 656 (w tym `static_assert`), `test_nvidia_telemetry_abi.py` 5/5 (obejmuje nagłówek źródła produkcyjnego), wielostanowy stride check: baza PASS przed zmianami, nowa PASS po zmianach (z wyjątkiem 2 px z §5). Eksportowane symbole: 27, zbiór identyczny z bazą.

## 7. SHA256 finalnej DLL
**`db946fc2877964f67367207f67293c6483d4767e90abdafd0100749c925453d1`** (3 930 200 B). Wpis `nvidia/bin/telem_nvenc_native.dll` w `runtime/runtime_manifest.json` zaktualizowany do tej DLL i zweryfikowanego rozmiaru. Pośrednie buildy testowe (nie używać): `dc7d977b`, `f288c61e`, `ae705537`, `bc87f750`.

## 8. Regresje
* Macierz 15 wariantów: 15/15 PASS; wszystkie MP4: HEVC Main 10, `arib-std-b67`, AAC (kopia przez LIVE MUX), displaymatrix −180°.
* GUI-eksport 240 kl. z FIT i bez FIT: `GUI_CHECK_PASS` (`audio=copy`, rotacja 180°); pusty HUD, Speed bez FIT i mapa GPMF objęte tymi przebiegami oraz `CONTINUITY_PASS` (brak znikania wskaźników, bez FIT).
* Fonty: `FONT_CHECK_PASS` (Comic/Consolas w Project, Rendering, MP4, preset).
* pytest (399 plików osobno): 3186 passed, 181 failed, 18 errors, 127 skipped, 1 xfailed; **199 identyfikatorów niepowodzeń = dokładnie lista z końca P1 (0 nowych)**.
* Monitoring W/Wh: moduł niezmieniony, przepływ w kolejce eksportu NOT TESTED. `def_layout.json` nietknięty (SHA `1b971ad2…`).

## 9. Ograniczenia
1. Nie spełniono kryterium `max_diff=0` w 5/20 układów (§5); źródło nieudowodnione.
2. VRAM +34…+170 MB; pierwsza klatka po zmianie tekstu zegara kosztuje przebudowę warstwy.
3. Zysk FPS tylko w układach z wieloma wskaźnikami; lekkie układy ograniczone dekodowaniem/NVENC.
4. Brak testów Intel/AMD/Pascal/Generic na sprzęcie (nie ruszane). Blokery pakietu z P1 (Intel/Pascal DLL vs manifest, wersja aplikacji, `TelemetryOrchestrator`) bez zmian — poza zakresem.

## 10. Status
**PARTIAL (zaakceptowane przez użytkownika)** — wydajność: PASS (zmierzona, poza szumem); unieważnianie cache: PASS (19/19, ON==OFF); poprawność pikselowa: PARTIAL — 15/20 bit-exact, 5/20 odchylenie ≤ 16/255 na ≤ 62 px, wyjątek od `max_diff=0` zaakceptowany decyzją użytkownika (nie jest pełnym PASS); ABI, eksport, regresje: PASS; rozdzielczość inna niż 4K: NOT TESTED.
