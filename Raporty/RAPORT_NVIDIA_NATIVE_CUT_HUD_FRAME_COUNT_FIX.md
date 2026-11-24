# RAPORT — NVIDIA Native D3D11: HUD_NOT_READY przy eksporcie z wycięciami (P0)

Data: 2026-11-14/15 · gałąź `main` · HEAD przed zmianą `04f1c77` · zmiany NIE są zacommitowane, bez push.

## 1. Zadanie

Eksport NVIDIA Native D3D11 z jednym wycięciem kończył się
`HUDNotReady: wymagane=59142 > provider.frames=16211` (`nvidia_native_exporter.py:2583` → `prepared_native_hud.py:241`).
Naprawić mapowanie klatek i synchronizację przygotowanego HUD, bez maskowania błędu.

## 2. Stan początkowy

* Plik `20261105-1530.log` nie został znaleziony na tej maszynie (repo, `C:\_DEV`, profil, Temp). Diagnoza opiera się na
  tracebacku z zadania i na odtworzeniu przypadku na pliku o dokładnie 59142 klatkach.
* Kanoniczne dane z `BENCHMARKS.md` (`Video/…`) nie istnieją na tej maszynie. Użyty zestaw **niekanoniczny**:
  `K:\GoPro\2026-11-05\GX010428.MP4` (4K HEVC Main10 HLG, 30000/1001, 59142 klatki, rotacja −180) **bez FIT** (tylko GPMF) —
  celowo, żeby nie zgadywać parowania VIDEO/FIT.
* Sprzęt: Ryzen 9 5950X + RTX 5070 Ti (sterownik 610.88). DLL `runtime/nvidia/bin/telem_nvenc_native.dll` — bez zmian.
* Wcześniejsze raporty (`RAPORT_CUT_REGIONS_AND_HUD_LOADING_FINAL.md`, `RAPORT_AVIDEMUX_STYLE_CUT_EDITOR.md`) oznaczały
  wycięcia na NVIDIA jako NOT TESTED — ta ścieżka nigdy nie była uruchomiona na sprzęcie.

## 3. Dokładna przyczyna

Problem nie był tylko błędem licznika HUD. Eksporter NVIDIA **w ogóle nie realizował wycięć po stronie wideo**:

1. GUI (`render_mixin.py`) dla wycięć podawało eksporterowi oś czasu **po wycięciach** (`prepared_export.timeline`) i widok
   HUD po wycięciach (16211 rekordów), ale listę plików **źródłowych**.
2. Eksporter budował sekwencję dekodowania z pełnych plików źródłowych. Liczbę klatek klipu synchronizował z osią czasu
   tylko wtedy, gdy `clip_count` osi == liczba plików. Przy wycięciu w środku oś po wycięciach ma 2 fragmenty, plik jest 1 →
   brak synchronizacji → `export_frames = 59142` (całe źródło).
3. `native_states(provider, 0, start_frame + export_frames)` żądało 59142 stanów z widoku o 16211 rekordach → `HUDNotReady`.
4. Przypadki „wycięcie od początku” / „do końca” (1 fragment, `clip_count` zgodny) nie zgłaszały błędu, ale były **ciche i
   błędne**: DLL dekodowała pierwsze N klatek pliku z HUD i dźwiękiem z innego fragmentu.
5. Biblioteka NVIDIA nie ma ABI wycięć: `telem_nvenc_start_export(start_frame, frame_count)` renderuje jeden ciągły zakres
   klatek źródłowych, a wiersz telemetrii czyta jako `table[start_frame + i]`.

Pomylone pojęcia: indeks klatki **źródłowej** (dekodowanie DLL, wiersz tabeli) i **wynikowej** (rekord widoku HUD, klatka MP4);
długość źródła (59142) i liczba klatek po wycięciach (16211).

## 4. Kontrakt mapowania indeksów klatek (nowy, `src/ffmpeg/nvidia_cut_plan.py`)

| Oś | Znaczenie | Kto jej używa |
|---|---|---|
| SOURCE `s` | klatka na nieprzyciętej osi projektu | dekodowanie DLL (`start_export`), wiersz `table[s]`, `clips_desc` |
| OUTPUT `o` | klatka w wynikowym MP4 | rekord widoku HUD, `start_frame`/`max_frames`, kanały per‑klatka, postęp |

* `s = map[o]` — `frame_index_map` widoku z `prepare_export_view` (niemalejąca, w zakresie źródła; walidowana).
* Plan eksportu = lista ciągłych segmentów `(out_start, src_start, count)`; każdy segment to osobne `start_export` do tego
  samego potoku live‑mux (każda sesja NVENC zaczyna od zestawów parametrów + IDR, strumienie się sklejają).
* Tabela telemetrii dla DLL jest adresowana klatką źródłową i niesie rekord wynikowy: `table[map[o]] = view_state[o]`.
  `view_state[o].frame_index == o` wybiera kanały per‑klatka (`<key>#value`, `compass#heading`, kursory wykresów), które są
  wgrywane z widoku w kolejności wynikowej. Wiersze wyciętych regionów pozostają zerowe i nigdy nie są czytane.
* `start_frame` / `max_frames` są na osi OUTPUT (bez wycięć obie osie są tożsame — zachowanie bez zmian).
* Audio: zakresy źródłowe wyliczane z tego samego planu klatek (per plik źródłowy), nadal bezpośrednio z oryginalnego MP4 w
  live mux (bez wydzielania, bez plików pośrednich, bez remuksu).
* Każdy segment jest weryfikowany (`completed == count`, `error_code == 0`); niepełny eksport z wycięciami nie jest promowany.

## 5. Zmienione pliki

| Plik | Zmiana |
|---|---|
| `src/ffmpeg/nvidia_cut_plan.py` (nowy) | plan segmentów, tabela stanów adresowana klatką źródłową, zakresy audio |
| `src/ffmpeg/nvidia_native_exporter.py` | sekwencja źródłowa niezależna od osi po wycięciach; plan; pętla segmentów; zbiorcze statystyki |
| `src/prepared_native_hud.py` | `derive_cut_native_states` (stany widoku pobierane z gotowego snapshotu, bez ponownego przygotowania); komunikat zakresów |
| `src/prepared_hud_frames.py` | `HUDFrameRangeMismatch(HUDNotReady)`; `prepare_export_view` używa `derive_cut_native_states` |
| `src/ffmpeg/render_errors.py` | kod `HUD_FRAME_RANGE_MISMATCH` z rzeczywistymi zakresami, bez sugestii „poczekaj / wczytaj ponownie” |
| `src/gui/qt/_mixins/render_mixin.py` | przekazanie nieprzyciętej osi (`source_video_timeline`) |
| `src/ffmpeg/nvidia_child_process.py` | przekazanie `source_video_timeline` |
| `tools/cut_export_probe.py` | opcje harnessu: `--userdata`, `--combo`, `--start-frame/--max-frames`, `--then-cuts/--then-out`, `--timeout` |
| `tests/test_nvidia_cut_frame_plan.py` (nowy) | 29 testów regresyjnych |

DLL NVIDIA: **bez zmian**. `def_layout.json`, MP4/FIT, katalogi backupu: bez zmian (SHA `def_layout.json` i sesyjnego
`active_layout.json` identyczne przed i po). Nie wykonano `git add`, commit ani push.

Ponowne przygotowanie HUD: widok po wycięciach jest budowany raz na zestaw wycięć (reguła `export_cut_regions` w GUI) i jego
stany natywne są teraz kopiowane z gotowego snapshotu pełnego modelu (wektorowo), zamiast przeliczać każdą klatkę; test
potwierdza identyczność bajt w bajt z pełnym przygotowaniem.

## 6. Testy

### 6.1 Jednostkowe — `tests/test_nvidia_cut_frame_plan.py`: 29/29 PASS

Wyrocznią jest niezależna domena klatek `ExportRanges.kept_frames`, nie testowany kod; sprawdzane są indeksy, nie tylko liczby.

* przypadek z logu `source=59142, prepared=16211, cuts=1`: 2 segmenty, każda klatka wynikowa → właściwa źródłowa, granica
  8999 → 51931 bez pominięcia i duplikatu; bez mapy klatek ten sam przypadek daje `HUDFrameRangeMismatch` z liczbami 59142/16211;
* A bez wycięć, B jedno w środku, C trzy, D od początku, E do końca, D+E; F krótki zakres (także przez granicę);
* realny model HUD (900 klatek): rekord i chwila telemetrii każdej klatki przy granicach, stany pochodne == pełne przygotowanie;
* G kolejka (snapshot → JSON → restore) == eksport bezpośredni; H zmiana wycięć → nowy widok, nigdy stary snapshot;
* zakresy audio z planu; komunikaty błędów.

Powiązane zestawy (model HUD, wycięcia, kontrakty AMD/Generic/CPU, DATA_REBIND, kolejka, ABI NVIDIA): 230 passed, 1 xfailed,
1 failed. Porażka `test_prepare_on_load_contract.py::test_prepared_hud_data_is_returned_only_for_identical_inputs`
**występuje identycznie na czystym HEAD `04f1c77`** — nie pochodzi z tej zmiany, nie była naprawiana (poza zakresem).

### 6.2 Rzeczywiste eksporty NVIDIA Native (RTX 5070 Ti, harness `tools/cut_export_probe.py`, prawdziwe okno GUI)

Wszystkie: `HUD_NOT_READY` = 0, brak tracebacków, MP4 promowany po weryfikacji, rotacja −180 zachowana (displaymatrix),
audio AAC z live mux. Weryfikacja treści: `tools/verify_cut_output.py` (luma i audio względem źródła).

| Scenariusz | Wycięcia (klatki źródła) | Segmenty | Klatki MP4 / oczekiwane | Czas | Lag wideo / audio | Wynik |
|---|---|---|---|---|---|---|
| A bez wycięć (1200 kl.) | — | 1 | 1200 / 1200 | 40.04 s | — | PASS |
| B przypadek z logu, bezpośredni | [9000, 51931) | 2 | **16211 / 16211** | 540.907 s (9:01) | NOT TESTED (pominięto) | PASS |
| C trzy wycięcia, bezpośredni | [300,20000) [20300,40000) [40300,58842) | 4 | 1200 / 1200 | 40.04 s | 0 kl. / 0 ms | PASS |
| D od początku | [0, 58542) | 1 | 600 / 600 | 20.02 s | 0 kl. / 0 ms | PASS |
| E do końca | [600, 59142) | 1 | 600 / 600 | 20.02 s | 0 kl. / 0 ms | PASS |
| F krótki zakres przez granicę | [9000,51931), start 8900, 300 kl. | 2 | 300 / 300 | 10.01 s | granica sprawdzona obrazem (niżej) | PASS |
| G kolejka + restart (JSON) | jak C | 4 | 1200 / 1200 | 40.04 s | 0 kl. / 0 ms | PASS |
| H ponowny eksport po zmianie wycięć | [300,58842) → [150,40000) [40300,59142) | 2 → 2 | 600 / 600 → 450 / 450 | 20.02 → 15.015 s | 0 kl. / 0 ms (pierwszy) | PASS |
| AV1 10‑bit, trzy wycięcia | jak C | 4 | 1200 / 1200 | 40.04 s | 0 kl. / 0 ms | PASS |

Właściwości strumieni (ffprobe): HEVC **Main 10**, `yuv420p10le`, `bt2020nc` / `arib-std-b67` (HLG) / `bt2020`;
AV1 Main `yuv420p10le` z tymi samymi znacznikami HLG; rate control VBR (cel 40M; zmierzone 37.7–46.1 Mb/s na krótkich
plikach, 40.65 Mb/s na pliku 9‑minutowym); różnica audio–wideo ≤ 17 ms.
Kolejka vs bezpośredni: klatki 300 i 899 **bit‑identyczne** (max_diff 0). W H drugi eksport dostał nowy widok HUD
(`export_cut_regions` i `native_states_path` inne niż w pierwszym).

### 6.3 Synchronizacja HUD na granicy wycięcia (klatka eksportu z wycięciami vs eksport bez wycięć tej samej klatki źródłowej)

8‑bit RGB, cała klatka 3840×2160 (8 294 400 px). „Kontrola” = sąsiednia klatka źródłowa (przesunięcie o 1).

| Porównanie | max_diff | MAE | px > 48 | Kontrola: MAE / px > 48 |
|---|---|---|---|---|
| C: wynikowa 299 = źródłowa 299 (ostatnia przed wycięciem) | 0 | 0.0 | 0 | — |
| C: wynikowa 300 = źródłowa 20000 (pierwsza po wycięciu) | 35 | 1.10 | 0 | 9.88 / 464 730 |
| C: wynikowa 301 = źródłowa 20001 | 40 | 1.07 | 0 | — |
| B: wynikowa 8999 = źródłowa 8999 | 81 | 2.73 | 291 | 19.68 / 1 052 909 |
| B: wynikowa 9000 = źródłowa 51931 | 49 | 1.47 | 2 | 5.69 / 150 708 |
| F: wynikowa 8999 / 9000 (zakres od 8900) | 94 / 49 | 2.71 / 1.47 | 212 / 2 | — |
| „Bez mapowania”: wynikowa 300 vs źródłowa 300 | 255 | 59.03 | 4 153 511 | (dowód negatywny) |

Niezerowe różnice przy zgodnych klatkach to szum kodowania (inna pozycja w GOP / inna sesja NVENC); pary niedopasowane są
o 2–4 rzędy wielkości gorsze. Oględziny obrazu (`NEGATIVE_out300_vs_uncut_src300_side.jpg`): pierwsza klatka po wycięciu
pokazuje czas 11:07, dystans 3.3 km, prędkość 18.0 km/h i przesuniętą mapę — czyli telemetrię chwili źródłowej 667 s, a nie
10 s. Kompas, prędkość, dystans, mapa i zegar są zsynchronizowane po obu stronach granicy.
Wykresy (kursor): **NOT TESTED** na obrazie — brak aktywnego wykresu w użytym layoucie bez FIT; ścieżka indeksowania
(`frame_index` → `#cx/#cy`) jest ta sama co dla kanałów `#value`, objęta testem jednostkowym.

## 7. Porównanie FPS (NVIDIA Native, HEVC Main10, 4K, ten sam plik)

| Przebieg | Klatki | FPS | hud_d2d ms |
|---|---|---|---|
| bez wycięć, HEAD (przed) r1 | 16211 | 250.8 | 2.41 |
| bez wycięć, po zmianie r1 (tuż po wybudzeniu maszyny) | 16211 | 237.0 | 3.00 |
| bez wycięć, po zmianie r2 | 16211 | **250.7** | 2.39 |
| bez wycięć, HEAD r2 (naprzemiennie z r2) | 16211 | **251.1** | 2.40 |
| **z wycięciem (przypadek z logu), po zmianie** | 16211 | 244.5 | 2.73 |
| bez wycięć, HEAD | 1200 | 244.1 | 2.48 |
| bez wycięć, po zmianie (2 przebiegi) | 1200 | 242.7 / 227.1 | 2.53 / 3.13 |
| 3 wycięcia (4 segmenty) bezpośredni / kolejka | 1200 | 220.3 / 224.9 | 2.98 / 2.89 |
| AV1 bez wycięć / AV1 3 wycięcia | 1200 | 90.5 / 90.7 | 2.55 / 2.97 |

Wniosek: para naprzemienna 250.7 vs 251.1 FPS — brak regresji ścieżki bez wycięć (kod tej ścieżki wykonuje te same wywołania
DLL). Rozrzut 227–251 pochodzi z `hud_d2d_ms` (czas CPU, znany dryf między przebiegami), nie ze zmiany. Koszt wycięć: start
sesji NVENC + seek na segment (krótkie 300‑klatkowe segmenty: ok. −8 %; plik 9‑minutowy z 1 wycięciem: 244.5 FPS).
Jedna para naprzemienna to mała próba — trzeci przebieg został przerwany na polecenie ograniczenia testów.

## 8. Regresja innych backendów

| Obszar | Status |
|---|---|
| Kod wspólny (`prepare_export_view`, `render_errors`) | testy jednostkowe PASS (wycięcia CPU/Generic/AMD‑range, DATA_REBIND, kolejka) |
| HUD preview, DATA_REBIND, kolejka eksportu | testy jednostkowe PASS; kolejka dodatkowo rzeczywistym eksportem (G) |
| Generic D3D11 — rzeczywisty eksport z wycięciami | **NOT TESTED** (przygotowany przebieg nie został uruchomiony) |
| CPU — rzeczywisty eksport z wycięciami | **NOT TESTED** (jak wyżej) |
| Intel Native / QSV | **NOT TESTED** (brak sprzętu) |
| AMD Native | **NOT TESTED** (brak sprzętu); kod AMD nie był zmieniany |
| NVIDIA P400 (`telem_nvenc_p400*.dll`) | **NOT TESTED** |
| NVIDIA tryb procesu potomnego (`NVIDIA_RENDER_CHILD_PROCESS=1`) | **NOT TESTED** |

Izolacja backendów: zmiany w kodzie wspólnym ograniczają się do (a) klasy wyjątku będącej podklasą `HUDNotReady`,
(b) sposobu wytworzenia pliku `nvidia_states.bin` widoku (plik czytany tylko przez NVIDIA), (c) klasyfikacji nowego błędu.

## 9. Ryzyka i uwagi

* Każdy segment to nowa sesja NVENC: IDR na początku segmentu, kontrola bitrate liczona per segment.
* Wycięcia niewyrównane do klatek: `prepare_export_view` zaokrągla początek i długość fragmentu niezależnie (kod istniejący,
  wspólny, nie zmieniany) — możliwe ±1 klatka na końcu fragmentu. Plan to toleruje (mapa niemalejąca); wycięcia z edytora są
  wyrównane do klatek i dają mapę zgodną z wyrocznią co do klatki.
* Tabela stanów ma rozmiar do ostatniej dekodowanej klatki źródłowej (59142 × 656 B ≈ 39 MB dla tego filmu).
* Ścieżka bez wycięć nie sprawdza `completed == export_frames` (zachowanie istniejące, pozostawione).
* Zauważone, nie naprawiane (poza zakresem): tryb procesu potomnego nie przekazuje `prepared_hud_provider` do eksportera;
  harness `cut_export_probe.py` kończy proces kodem `0xC0000005` po zapisaniu wyniku — także na HEAD;
  jeden test `test_prepare_on_load_contract` nie przechodzi na HEAD.
* W trakcie pomiarów maszyna przeszła w uśpienie; jeden przebieg referencyjny został przerwany i powtórzony.
* Brak osieroconych procesów python/ffmpeg po testach; tymczasowy worktree HEAD usunięty.

Dowody: `Raporty/NVIDIA_CUT_HUD_FRAME_COUNT_FIX/` (summary.json, wyniki verify, porównania granic JSON + obrazy).

## 10. Podsumowanie

| Kryterium | Wynik |
|---|---|
| Brak HUD_NOT_READY przy wycięciach (przypadek 59142 → 16211) | PASS |
| Długość i liczba klatek MP4 | PASS |
| Synchronizacja HUD przed i po granicy | PASS (wykresy: NOT TESTED na obrazie) |
| Brak pominiętych / zdublowanych klatek na granicach | PASS |
| Main10/HLG, AV1 10‑bit HDR, VBR, rotacja | PASS |
| LIVE MUX audio bez wydzielania i remuksu | PASS |
| Kolejka i eksport bezpośredni, ponowny eksport po zmianie wycięć | PASS |
| Brak regresji FPS (bez wycięć) | PASS (jedna para naprzemienna) |
| Komunikat błędu wskazuje rzeczywiste zakresy | PASS |
| Generic / CPU rzeczywisty eksport, Intel, AMD, P400, proces potomny | NOT TESTED |

**STATUS: PARTIAL** — naprawa NVIDIA Native potwierdzona na sprzęcie we wszystkich scenariuszach A–H; regresja pozostałych
backendów tylko testami jednostkowymi (rzeczywiste eksporty NOT TESTED).
