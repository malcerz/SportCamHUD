# Raport: P1 — zgodność prędkościomierza i paska baterii Garmin w prototypie Generic GPU HUD (Direct2D) z Pillow

- **Data:** 2026-11-16
- **Gałąź / commit bazowy:** `main` (`04f1c77`), working tree z zastanymi niezatwierdzonymi zmianami; nic nie commitowano
- **Sprzęt:** Ryzen 9 5950X + NVIDIA GeForce RTX 5070 Ti, Windows 11
- **Status końcowy:** **PARTIAL**
  - zgodność obu wskaźników z Pillow przed NVENC: **PASS**
  - eksport (MP4 120/120, brak fallbacku CPU): **PASS**
  - proces harnessu: **FAIL** — ponownie `0xC0000005` przy zamykaniu Qt (znana awaria, nie naprawiana w tym zadaniu)
  - NVIDIA Native w działaniu, AMD, Intel: **NOT TESTED**

GPU HUD pozostaje domyślnie wyłączony. Produkcyjna DLL, manifesty runtime i `def_layout.json` bez zmian.

---

## 1. Stan wejściowy

Raport `RAPORT_GENERIC_GPU_HUD_CORRECTNESS_VALIDATION.md` wskazał dwie niezgodności D2D względem Pillow: kształt wskazówki prędkościomierza oraz przezroczystość nieaktywnych segmentów baterii. Referencja CPU Pillow (zrzuty warstwy HUD sprzed NVENC, `scratch/gpu_hud_validation/a_cpu/dump`) została wykorzystana ponownie — eksportu CPU nie powtarzano.

## 2. Dokładne przyczyny

### 2.1 Prędkościomierz

Layout ustawia dla `speed_text`: `needle_width=2`, `needle_tip_width=1`, `show_marker=true`, `marker_size=7`, `marker_color=#FF0000`. `gauge.py` rysuje wtedy **trapez** (podstawa 12 px → końcówka 6 px na kanwie 2160) i **kropkę osi** o promieniu 7 px.

Ścieżka D2D `GaugeIndicator::RenderSpeedRef` nie znała ani szerokości końcówki, ani kropki: zawsze rysowała trójkąt zbieżny do punktu, bez kropki (struktura `TelemGaugeStyle` nie ma tych pól, komentarz w kodzie zakładał `show_marker=False`).

Korekta do poprzedniego raportu: długość wskazówki **nie była błędna** (ten sam zakres 32–259 px od osi). Wrażenie „210 vs 260 px" wynikało z tego, że ostry koniec trójkąta jest zbyt cienki, by przekroczyć próg detekcji, a ramka referencji obejmowała także kropkę osi.

Dodatkowy efekt rasteryzacji: `cv2.fillPoly(..., LINE_AA)` w Pillow dorysowuje antyaliasowany kontur, więc wskazówka jest szersza i dłuższa od wielokąta o miękki piksel z każdej strony. Bez kompensacji D2D było o 12% za chude, z poszerzeniem 1 px o 8% za grube; przyjęto **0,6 px na stronę** (równa powierzchnia nieprzezroczystej części). To stała rasteryzatora w pikselach wyjścia, nie rozmiar zależny od 4K.

### 2.2 Pasek baterii

Pillow `ImageDraw.rounded_rectangle(fill=…)` **zastępuje** piksele obrazu RGBA (nie miesza). Nieaktywny segment `(62,62,62,95)` nadpisuje więc własny cień `(0,0,0,75)` i w obrębie segmentu zostaje alfa **95**.

D2D rysował te same dwa prostokąty z mieszaniem source-over: 95 nad 75 daje alfę `95 + 75·(1−95/255) = 142`. Zrzut sprzed poprawki pokazywał dokładnie premultiplied `(23,23,23,142)` wobec `(62,62,62,95)` w Pillow.

Nie chodziło o pomylenie premultiplied/straight (konwersja `23 = 62·95/255` jest poprawna), o wartość `inactive_alpha` ani o wyliczanie poziomu baterii — tych elementów nie zmieniano.

## 3. Zmienione pliki

| Plik | Zmiana |
|---|---|
| `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.h/.cpp` | Nowy, **domyślnie nieaktywny** setter `SetPilNeedleStyle(tip_width_px, marker_radius_px, marker_argb)`. Tylko po jego wywołaniu `RenderSpeedRef` rysuje trapez, kompensuje kontur AA (0,6 px) i dodaje kropkę osi z szarą obwódką 1 px (jak `gauge.py`, także przy `--`). |
| `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/segment_bar_indicator.h/.cpp` | Nowy, **domyślnie nieaktywny** setter `SetPilReplaceFill(bool)`. Po włączeniu cień i wypełnienie nieaktywnych segmentów w `RenderRefBody` są rysowane z `D2D1_PRIMITIVE_BLEND_COPY`. |
| `src/native/generic/d3d11_generic/tg_gpu_hud.h/.cpp` | Wywołuje oba settery (jedyne miejsce w repozytorium); mapa stylów wskazówki per klucz; HUD offscreen (własne urządzenie D3D11 + cel BGRA) do testów bez eksportu. |
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` | Eksporty tylko w buildzie prototypowym (`TG_ENABLE_GPU_HUD`): `tg_hud_set_gauge_needle_style`, `tg_hud_offscreen_open/render/close`; settery `tg_hud_*` adresują HUD potoku lub HUD offscreen. |
| `src/ffmpeg/generic_gpu_hud.py` | `gauge_needle_style()` wylicza szerokość końcówki, promień i kolor kropki tymi samymi funkcjami co `gauge.py` (skalowanie względem kanwy); `upload_gauge_needle_styles()` wysyła je przed `tg_hud_set_indicators`. DLL bez nowego eksportu → jawny błąd, nie cichy stary wygląd. |
| `tools/generic_gpu_hud_offscreen_probe.py` (nowy) | Sonda stanów syntetycznych (prędkość/bateria) renderowana przez D2D bez dekodera i enkodera. |
| `tests/test_generic_gpu_hud_gauge_battery.py` (nowy) | 7 testów (styl, jawny błąd, brak wywołań w NVIDIA, render offscreen). |
| `build/generic_d3d11_clang/telem_d3d11_generic.dll` | Izolowana testowa DLL, SHA-256 `0F782E83…25D4`. |

Uwaga porządkowa: przed pierwszą przebudową nie skopiowałem poprzedniej testowej DLL z etapu walidacji (`E6DD3E79…`); kopia pierwotnego prototypu (`1CE02BEE…`) i wersji pośredniej istnieją w `scratch/…/dll_backup/`. Dotyczy to wyłącznie katalogu `build/`.

Bez zmian (hash przed i po): `runtime/generic/bin/telem_d3d11_generic.dll` `12BFC1BE…3ECA`, `def_layout.json` `462B3654…8651`. Nie ruszano manifestów, AMD/Intel Native, eksportera NVIDIA ani struktur ABI (`TelemGaugeStyle`, `TelemIndicatorDesc` — rozmiary bez zmian).

## 4. Zachowanie starego wyglądu NVIDIA Native

- Oba style są włączane wyłącznie setterami; pola klas mają wartości domyślne `false`. Test sprawdza, że jedynym plikiem wywołującym `SetPilNeedleStyle`/`SetPilReplaceFill` jest `tg_gpu_hud.cpp`.
- Styl jest przekazywany osobnym kanałem Generic, **bez zmiany ABI** współdzielonych struktur — potok NVIDIA nie dostaje żadnych nowych danych.
- Test renderu `test_offscreen_default_needle_stays_the_native_triangle`: ta sama klasa bez opt-in rysuje nadal ostry trójkąt (końcówka ≤3 px) bez kropki osi.
- DLL NVIDIA Native nie była przebudowywana ani uruchamiana — zgodność w działaniu: `NOT TESTED`. Tryb „replace" segmentów nie ma w Generic wyłącznika, więc domyślne mieszanie source-over potwierdza tylko przegląd kodu i test braku wywołań.

## 5. Wskazówka i kropka osi — przed i po

Porównanie warstwy HUD sprzed NVENC z referencją Pillow, maska „wskazówka + kropka" (piksele czerwone obu obrazów, poszerzone o 4 px):

| Klatka (prędkość) | | max_diff | MAE | piksele strukturalne | czerwone piksele Pillow / D2D |
|---|---|---:|---:|---:|---:|
| 59 (0,0 km/h) | przed | 255 | 73,79 | 1051 | 2360 / 1270 |
| | **po (eksport)** | 153 | **8,12** | **1** | 2360 / 2355 |
| 60 (22,8 km/h) | przed | 255 | 70,41 | 956 | 2055 / 1011 |
| | **po (eksport)** | 128 | **8,27** | **0** | 2055 / 2011 |
| 119 (23,5 km/h) | przed | 255 | 67,33 | 880 | 2084 / 1082 |
| | **po (eksport)** | 165 | **9,13** | **0** | 2084 / 2077 |

Geometria zmierzona na zrzutach (klatka 59): długość Pillow 32,0–259,0 px, D2D po poprawce 32–259 px; szerokość podstawa/środek/końcówka Pillow 13/11/7 px. Kropka osi: Pillow 118 px, D2D 119 px, identyczny zasięg (−6…+5 px) i środek ciężkości (−0,43 vs −0,39 px).

Pozostałe różnice (ok. 1000 pikseli >8 poziomów, bez skupisk strukturalnych):
1. antyaliasing krawędzi — miękki kontur `cv2` kontra twarda krawędź D2D poszerzona o 0,6 px;
2. cień wskazówki — w Pillow kolejne wielokąty cienia i rdzenia zastępują się, w D2D mieszają; pasek cienia ok. 1 px ma inną gęstość;
3. glify wartości prędkości przecinające wskazówkę (inna rasteryzacja czcionki, poza zakresem zadania);
4. przy prędkości niezerowej oś wskazówki Pillow odbiega o 0,4–0,7 px (zaokrąglanie wierzchołków do 1/16 px i dyskretyzacja stanu), D2D o 0,1 px.

## 6. Bateria — przezroczystość

| | max_diff | MAE | piksele >8 | piksele strukturalne | suma alfa D2D/Pillow |
|---|---:|---:|---:|---:|---:|
| przed (nieaktywne segmenty) | 255 | 37,23 | 9182 | 9059 | 1,120 |
| **po (eksport)** | 255 | **1,09** | **140** | **0** | 1,015 |

Wnętrze nieaktywnego segmentu: Pillow `(62,62,62,95)`, D2D przed `(23,23,23,142)` premultiplied (straight `(41,41,41,142)`), D2D po `(23,23,23,95)` premultiplied = dokładnie referencja. Pasek cienia 1 px: `(0,0,0,75)` w obu.

Pozostałe 140 pikseli to **po 7 pikseli narożnych na każdy z 20 segmentów**: Pillow ścina narożniki zaokrąglonego prostokąta inaczej niż aliasowany D2D (pojedyncze piksele, stąd `max_diff=255`). To istniejąca wcześniej różnica kształtu narożnika, nie przezroczystości; nie była celem zadania.

Suma alfa całego widżetu +1,5% wynika z rasteryzacji napisów.

## 7. Testy

### 7.1 Jednostkowe i syntetyczne (bez eksportu)

`pytest tests/test_generic_gpu_hud_gauge_battery.py tests/test_generic_gpu_hud_prototype.py` → **10 passed**, exit code 0.

Stany syntetyczne renderowane przez D2D offscreen (`tools/generic_gpu_hud_offscreen_probe.py`):

| Prędkość | błąd kąta | odchylenie osi od środka | zasięg od osi | szer. podstawa / końcówka |
|---:|---:|---:|---|---|
| 0 | −0,01° | 0,02 px | 32–259 px | 12–13 / 6–7 px |
| 10 | −0,04° | 0,10 px | 31–260 px | jw. |
| 20 | +0,01° | 0,03 px | 32–259 px | jw. |
| 22,8 | +0,06° | 0,16 px | 31–260 px | jw. |
| 30 | +0,01° | 0,03 px | 31–260 px | jw. |
| 40 (maks.) | +0,01° | 0,02 px | 32–259 px | jw. |
| brak (`--`) | brak wskazówki, kropka osi obecna | | | |

Bateria 0 / 3 / 10,8 / 50 / 100% / brak danych → aktywne segmenty 0 / 1 / 3 / 10 / 20 / 0 (zgodnie z istniejącym wzorem), każdy nieaktywny segment `(23,23,23,95)`, cień `(0,0,0,75)`.

Wartości stylu nie są wpisane na sztywno: test potwierdza skalowanie końcówki z kanwą (6 px przy 2160, 3 px przy 1080), profil `pixel`, wyłączenie kropki i zmianę jej koloru.

### 7.2 Rzeczywisty eksport — jeden, 120 klatek

`tools/cut_export_probe.py direct generic … '[[2.0,62.0]]' --max-frames 120`, `TELEM_GENERIC_GPU_HUD=1`, testowa DLL przez `TELEM_GENERIC_DLL_OVERRIDE`, ten sam materiał (niekanoniczny `GX010427`), layout i wycięcie co referencja. Wycięcie obejmuje zmianę prędkości 0,0 → 22,8 km/h na granicy klatek 59/60.

| Kryterium | Wynik |
|---|---|
| **Kod wyjścia procesu** | **`0xC0000005` — FAIL.** Awaria po wypisaniu `DONE`; dziennik zdarzeń: `pyside6.abi3.dll`, `Qt6Gui.dll`. Log zachowany: `scratch/gpu_hud_gauge_battery/b_gpu_fixed/run.log`, `run.err.log`, `exit.txt`. |
| Kompletność MP4 | PASS — HEVC Main 10, 3840×2160, `yuv420p10le`, HLG, 120 klatek, rotacja −180, AAC 4,004 s = wideo 4,004 s, 23 803 834 B |
| Brak cichego fallbacku CPU | PASS — `hud=GPU_D2D1`, 17/17 wskaźników, `HUD workers: 0`, `actual_backend=generic_d3d11`, `actual_encoder=hevc_nvenc`, `fallback_reason=none` |
| Działanie przy 0 i dodatniej prędkości | PASS — klatki 59 (0,0) i 60/119 (22,8/23,5), tabela w p. 5 |
| Punkt obrotu | PASS — oś wskazówki przechodzi przez środek tarczy, kropka w tym samym miejscu co w Pillow |
| Brak ghostingu | PASS (próbka 8 klatek) — piksele poza otoczeniem HUD referencji 108–201, bez zmian względem poprzedniego etapu; zmiany między klatkami w tych samych obszarach |
| Brak regresji pozostałych wskaźników | PASS — 13 z 15 regionów HUD **bit-identycznych** z D2D sprzed poprawki (`max_diff=0` w 8 klatkach); zmieniły się tylko prędkościomierz i bateria |
| Obraz poza HUD | PASS — luma kompozytu przed NVENC identyczna z eksportem referencyjnym (`max_diff=0`) |
| Procesy potomne | brak `ffmpeg`/`python` po zakończeniu |

Liczba wyeksportowanych klatek w tym zadaniu: **120** (jeden eksport). Bez pełnego pytest, bez benchmarków.

## 8. Ograniczenia i ryzyko regresji

- NVIDIA Native: zmieniono współdzielone pliki źródłowe, ale ścieżki są nieaktywne bez opt-in; DLL NVIDIA nie przebudowano i nie uruchomiono — przy najbliższej budowie warto wykonać istniejący test parytetu NVIDIA.
- Sprawdzono jeden layout. Wariant `needle_tip_width=0` (trójkąt) z kropką oraz profil `pixel` są pokryte tylko testem wyliczania stylu, nie renderem.
- Obrys wskazówki (`outline_enabled`) nadal nie jest rysowany w ścieżce referencyjnej D2D — w tym layoucie wyłączony.
- Kompensacja konturu 0,6 px jest dobrana empirycznie do `cv2.fillPoly`; awaryjna ścieżka Pillow bez OpenCV (supersampling 2×) dałaby nieco inny wynik.
- Narożniki segmentów (7 px/segment), filtracja mapy i rasteryzacja czcionek pozostają bez zmian — poza zakresem.
- Pozostałe blokady z poprzedniego raportu (cykl życia, AMD/Intel, harness Qt) są nadal otwarte.

## 9. Podsumowanie

| Obszar | Status |
|---|---|
| Wskazówka: kształt, długość, szerokość, kolor, kąt | PASS |
| Kropka osi: obecność, rozmiar, kolor, położenie | PASS |
| Nieaktywne segmenty baterii: alfa i mieszanie | PASS |
| Poziomy baterii (0–100%, brak danych) | PASS (syntetycznie) |
| Brak regresji pozostałych wskaźników | PASS |
| MP4 i brak fallbacku CPU | PASS |
| Proces harnessu | **FAIL** (`0xC0000005`, Qt przy zamykaniu) |
| NVIDIA Native w działaniu, AMD, Intel | NOT TESTED |
| **Całość** | **PARTIAL** |

**ntfy:** wysłano na temat `MalcerzPOP` (HTTP 200) — status PARTIAL, zgodność wskaźników, ścieżka raportu; bez danych prywatnych.
