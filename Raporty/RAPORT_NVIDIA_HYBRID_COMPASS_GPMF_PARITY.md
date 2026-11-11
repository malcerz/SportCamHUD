# NVIDIA Native — rozdzielenie kursu kompasu i mapy, prędkość GPMF 2D, parytet z Generic

**Wynik: PARTIAL** — kompas: PASS, prędkość 2D: PASS (źródło i reguła; binarka `.pyd` nieprzebudowana), NVIDIA ↔ Generic: PASS, pierwotna sesja GUI: materiał zidentyfikowany, scenariusz odtworzony bez FIT. Wykryto osobny problem nieaktualnych pól legacy po zmianie źródła (follow-up, niezweryfikowany na CPU/Generic preview).

Stan początkowy: `main` @ `a2f6ec2`, drzewo robocze z wieloma niezatwierdzonymi zmianami z poprzednich etapów (zachowane). W drzewie były już niezatwierdzone, nieopisane w raportach zmiany z ok. 18:01 (przed startem tej sesji). Obejmowały kanał `compass#heading` w `nvidia_metric_values.py` i źródle DLL, regułę 2D w `gpmf_bindings.cpp` oraz kandydacki build `build/nvidia_hud_p0` (SHA `790de0e9…`). Zweryfikowałem je i wykorzystałem, nie pisząc niczego od nowa.

## 1. Przyczyna i naprawa konfliktu kursów

**Przyczyna.** `TelemFrameState` (656 B, `#pragma pack(1)`) ma jedną parę `map_heading_deg` / `has_map_heading`. Kompas NVIDIA (`GaugeIndicator::RenderCompass`, `RenderCompassRef`) rysował z tej pary. Adapter `prepared_native_hud.py` wpisywał do niej `map_heading`, gdy mapa była włączona, więc kompas pokazywał kurs Track-Up (klatka 899: 049° zamiast 035°; 13187: 159° mimo braku Hybrid).

**Naprawa (ABI 656 B bez zmian).** Wykorzystano istniejący mechanizm kluczowanych serii `telem_nvenc_set_chart_samples`:

- Python (`src/ffmpeg/nvidia_metric_values.py`): dla `compass` przy `telem_nvenc_metric_values_version() >= 2` wysyłany jest kanał `compass#heading` = przygotowany `heading_compass` (eksport: cały wektor; podgląd: wartość klatki). Brak kursu = `NaN`, nigdy kurs mapy ani 0.
- DLL (`d3d11_nvenc_pipeline.cpp`, `gauge_indicator.{h,cpp}`, `telem_nvenc_native.cpp`): przed renderem kompasu `SetCompassHeading(v, isfinite(v))` z kanału, indeks = `state.frame_index`. Kompas nie czyta już `map_heading_deg`. Bez prawidłowego kursu tarcza ma orientację 0 i tekst `--°`. `metric_values_version` = 2.
- `map_heading_deg` / `has_map_heading` niosą wyłącznie kurs mapy Track-Up (`map_indicator.cpp` bez zmian). Gałąź „compass-only” w `prepared_native_hud.py` pozostaje tylko dla DLL Pascal `telem_nvenc_p400*.dll`, które nie mają kanału (komentarz doprecyzowany, zachowanie bez zmian).
- Nagłówek `telem_nvenc_api.h` bez zmian, `static_assert(sizeof == 656)` spełniony przy kompilacji, `ctypes.sizeof(TelemFrameState) == 656` (test).

Kalibracja Hybrid, „strzałka zawsze naprzód”, pominięcie 30 s po fixie, wygładzanie i postój działają po stronie Pythona i nie były zmieniane. DLL dostaje gotowy `heading_compass`. Log eksportu potwierdza `calibration_start_ts − stable_fix_ts = 30 s`.

**Dodatkowo naprawiono (wykazany błąd, harness).** `nvidia_native_exporter.py` wysyłał tablicę stanów `[start_frame, start_frame+N)`, a pętla DLL czyta `m_telemetry_table[start_frame + i]`. Przy `start_frame > 0` każda klatka przechodziła na `table.back()`, czyli ostatni stan zakresu. Dowód: eksport od 885 rysował 036° = kurs klatki 914 (35,97°), od 80 → 345° = klatka 109 (344,65°), od 5385 → 218° = klatka 5414 (217,55°). Poprawka wysyła tablicę od 0 do `start_frame+N`. Dla `start_frame = 0` upload jest identyczny. Produkcyjne GUI zawsze używa 0 (`render_mixin.py`: start_frame tylko z argumentów testowych), więc zachowanie produkcyjne bez zmian. **Dowody „NVIDIA od klatki 13200” z raportu `RAPORT_GPMF_ONLY_HUD_VISUAL_RUNTIME_FIX.md` są przez ten błąd nieważne.**

Generic: harness nie wymagał zmian. Istniejąca zmienna diagnostyczna `TELEM_GENERIC_HUD_START_FRAME` rysuje HUD klatek N.. na niezmienionym wideo od 0. Porównanie HUD jest poprawne, tło wideo nie (zaznaczone przy obrazach).

## 2. Klatki referencyjne (GX010422, bez FIT/GPX, rzeczywisty `NvidiaNativePreviewRenderer`)

A = kompas + mapa, B = kompas bez mapy, C = mapa bez kompasu. „Kompas rysuje” odczytano z obrazów. „Obrót mapy” = `map_heading_deg`, użyty przy `map_orientation=track_up` (flaga `has_map_heading`).

| Klatka (UTC) | heading_compass | map_heading | A: kompas rysuje / obrót mapy | B: kompas / flaga stanu | C: obrót mapy | Flagi kompasu (A,B) |
|---|---:|---:|---|---|---|---|
| 90 (14:43:06.336) | 344,193° | 34,011° | **344°** / 34,011° (has=1) | 344° | 34,011° (has=1) | valid=1 |
| 899 (14:43:33.329) | 35,210° | 49,051° | **035°** / 49,051° | 035° | 49,051° | valid=1 |
| 5395 (14:46:03.346) | 220,303° | 219,137° | **220°** / 219,137° | 220° | 219,137° | valid=1 |
| 13187 (14:50:23.339) | brak | 159,284° | **--°** / 159,284° | --° (has=0) | 159,284° | valid=0 (NaN) |
| 13277 (14:50:26.342) | brak | 173,729° | **--°** / 173,729° | --° (has=0) | 173,729° | valid=0 (NaN) |

Produkcyjny DLL przed zmianą (`41e32460…`) w wariancie A rysował 034° / 049° / 219° / 159° / 174°, czyli kurs mapy. **BŁĄD potwierdzony i usunięty.**

Parytet pikselowy (pełne HUD 3840×2160, przed kodowaniem):

| Porównanie | max_diff | MAE | different_pixels |
|---|---:|---:|---:|
| kompas A vs B (5 klatek) | 0 | 0 | 0 |
| poza kompasem A vs C (mapa i reszta, 5 klatek) | 0 | 0 | 0 |
| kandydat vs produkcja, poza kompasem (A, B, C × 5 klatek) | 0 | 0 | 0 |
| kandydat vs produkcja, kompas B i C | 0 | 0 | 0 |
| kandydat vs produkcja, kompas A | 255 | — | 27 063–35 210 (zamierzona zmiana) |

Mapa, jej obrót i wszystkie pozostałe wskaźniki są pikselowo identyczne z produkcją. Zmienił się wyłącznie kompas w trybie z mapą.

## 3. Dowody wizualne (`J:\pip\tmp\nv-compass-parity-final\`)

- `A_*.png`, `B_*.png`, `C_*.png` — HUD z kandydata. `baseline_prod\A_*.png` itd. — HUD z DLL produkcyjnego na tych samych stanach.
- `compass_sheet_ABC.png` (kolumny A, B, C) i `prod_A_compass_row.png` (034/049/219/159/174 przed naprawą).
- `export_frames\nv_*.png`, `export_frames\generic_*.png` — klatki z MP4 przed poprawką `start_frame`. `export_frames2\nv_*.png` — klatki po poprawce.
- `digits_zoom.png` (błąd 345/036/218), `digits_nv_fixed_vs_generic.png` (344/035/220/--/-- w obu backendach), `full_899_nv_top_generic_bottom.png`.
- `final_runtime\final_digits.png` — wdrożony runtime: 344° (eksport od 0, klatka 90) i 035° (eksport od 885, klatka 899).
- `pixel_parity.json`, `candidate_vs_prod.json`, `matrix.json`.

## 4. Prędkość GPMF 2D — parser natywny vs zapasowy

`gpmf_bindings.cpp`: `speed_samples` = `speed2d` (km/h, extractor mnoży m/s × 3,6), tylko dla `fix ∈ {2,3}`, `isfinite`, `>= 0`. Wartość 0 jest zachowana, brak przejścia na 3D. Parser zapasowy (`extract_speed_samples`) używa 2D i sięga po 3D tylko przy braku pola 2D. Wysokość nie została zmieniona.

Porównanie na identycznych próbkach. Surowe punkty `extract_gpmf_data` z produkcyjnego `.pyd`, reguła z `gpmf_bindings.cpp` zastosowana 1:1 do tych punktów, fallback na rekordach `gpmf.json`:

| Materiał | Próbki | stary native (3D) vs fallback | nowa reguła 2D vs fallback |
|---|---|---|---|
| GX010422 (4511 × fix=3) | 4511 sparowanych, Δt=0 | max 4,4424, MAE 0,532 km/h | **max 0,0000, MAE 0,0000** |
| GX010427 (1487 × fix=0, 27 × fix=3) | stary: 1514 próbek (w tym fix=0, 3D do 54 km/h) | — | **27 = 27 próbek, identyczne wartości** |

Przykłady GX010422: 14:43:04 UTC 2D 0,7416 / 3D 1,0440 → teraz 0,7416 km/h; 14:46:24 UTC 23,8752 / 22,3560 → teraz 23,8752. Wysokość native vs fallback: max |Δ| = 0.

**Ograniczenia (NOT TESTED).** Skompilowany `telem_gpmf_native.pyd` **nie został przebudowany**: brak MSVC na maszynie, a próbny build clang/MinGW (tylko scratch) kończył się segfaultem przy imporcie. Runtime pozostaje `a47757fc…`. `.pyd` jest cp314, a aplikacja (dev oraz `dist` z `python310.dll`) działa na Pythonie 3.10, gdzie `.pyd` się nie ładuje. Produkcja zawsze idzie więc ścieżką zapasową, która już używa 2D. Reguła źródłowa jest zgodna, ale binarka do przebudowy przy dostępnym MSVC i Python 3.14. Prawdziwego zera 2D nie było w danych (min 0,0108 km/h), zero potwierdzono tylko przeglądem kodu.

## 5. Eksporty NVIDIA i Generic (kanoniczny `tools/queue_restart_harness.py`, izolowane APPDATA/LOCALAPPDATA)

Wszystkie przebiegi: enqueue/run/ffprobe rc=0, status `done`, HEVC Main 10 `arib-std-b67` (HLG), AAC LC. Log LIVE MUX `audio=copy`, bez wydzielania audio. Po zakończeniu brak procesów ffmpeg/python związanych z testem.

| Przebieg | Klatki | Pakiety V | Kompas na klatkach ref. |
|---|---|---:|---|
| NVIDIA (kandydat) przed poprawką start | 80/885/5385 ×30, 13180 ×110 | 30/30/30/110 | 345/036/218/--/-- (ostatni stan zakresu — błąd) |
| NVIDIA (kandydat) po poprawce | jw. | 30/30/30/110 | **344/035/220/--/--** |
| Generic D3D11 (HUD od N, diagnostycznie) | jw. | 30/30/30/110 | **344/035/220/--/--** |
| NVIDIA, wdrożony runtime, bez override | 0 ×120, 885 ×30 | 120 / 30 | 344 (kl. 90), 035 (kl. 899) |

Na klatce 899 oba backendy pokazują 11,6 km/h, 92 m i mapę Track-Up w tej samej orientacji.

Logi i MP4: `exports\`, `exports2\`, `final_runtime\`.

## 6. Pierwotna sesja GUI (28:37)

- Logi aplikacji (`%LOCALAPPDATA%\SportCamHUD\logs`) są puste. `export_queue.json` zawiera tylko GX010427 + FIT. Plik sesji `active_layout.json` ma czas 2026-11-07 17:25, prawdopodobnie z wcześniejszego testu, więc nie odzwierciedla zrzutu.
- **Zidentyfikowano materiał po długości:** `K:\GoPro\2026-11-06\GX010429.MP4` = 1717,249 s = **28:37**, cache aplikacji z 2026-11-06 10:08. Pozostałe: GX010422 451,7 s, GX010427 152,1 s, GX010428 1973,4 s. Identyfikacja oparta na długości i cache, nie na logu wczytania.
- W folderze jest `2026-11-06_06-27-56.fit`, ale żaden log nie wskazuje parowania. Zgodnie z AGENTS.md (zakaz wnioskowania FIT z folderu lub czasu) **nie użyto go**. **Proponowane parowanie GX010429 + 2026-11-06_06-27-56.fit wymaga potwierdzenia użytkownika.**
- Odtworzenie bez FIT. Kopia `def_layout.json` (speed_text/alt_text `source=fit`), rzeczywisty kontroler i okno Qt, klatka 13696 (07:37, UTC 05:35:35.335):
  - przed: `speed_text`, `alt_text` → `visible=False` „no source available (configured=fit)”, HUD ich nie rysuje. Kompas `visible=True` (332°, Hybrid 331,92°).
  - zmiana źródła na `gpmf` tym samym sygnałem co panel właściwości (`sig_property_changed`), bez restartu: availability → `visible=True source=gpmf` dla obu. `HUD DATA` = `DATA_REUSED` (ten sam provider). **NVIDIA rysuje gauge 15,4 km/h i bar 71 m**, czyli tyle samo co świeże wczytanie z `source=gpmf` (15,418 km/h, 70,946 m).
  - **Znalezisko:** po zmianie źródła provider jest ponownie używany (`is_hud_provider_compatible` pomija porównanie `source`, gdy istnieje kanał `metric_gpmf_*`). Pola legacy `speed_value`/`alt_value` zostają `None`, a stan NVIDIA ma `speed_str="--"`. NVIDIA nadpisuje je kanałami `#value`, więc rysuje poprawnie. Konsumenci tych pól (CPU compositor, podgląd nie-NVIDIA, `frame_renderer.py`) mogą pokazać „--” do restartu. **NOT TESTED** na tych ścieżkach, nie naprawiane w tym etapie.
- Oryginalnego braku widoczności przy *już wybranym* GPMF i FIT nie odtworzono. Wynik scenariusza z FIT: **NOT REPRODUCED** (wymaga potwierdzenia FIT). Wyników GX010422 nie przypisano temu przypadkowi.

## 7. Zmienione pliki i DLL

Ten etap:
- `src/ffmpeg/nvidia_native_exporter.py` — tablica stanów od 0 przy `start_frame > 0`.
- `src/prepared_native_hud.py` — komentarz semantyki pól (bez zmian zachowania).
- `tests/test_nvidia_compass_heading_channel.py` — nowe testy (kanał kompasu, NaN zamiast kursu mapy, niezależny `map_heading_deg`, 656 B).
- `runtime/nvidia/bin/telem_nvenc_native.dll` + `runtime/runtime_manifest.json` (SHA i rozmiar, CRLF zachowane).

Zweryfikowane i przyjęte zmiany zastane w drzewie: `src/ffmpeg/nvidia_metric_values.py`, `src/native/nvidia/d3d11_nvenc_pipeline/src/{d3d11_nvenc_pipeline.cpp, d3d11_nvenc_pipeline.h, telem_nvenc_native.cpp, indicators/gauge_indicator.h, indicators/gauge_indicator.cpp}` (w `.cpp`/`.h` są też zmiany lifecycle-log z innego etapu) oraz `src/native/common/gpmf/gpmf_bindings.cpp`.

DLL NVIDIA:
- poprzedni `41e32460a06ee6608437c5f8dae4a14b68b96b0374a9ef147609794c4a19b0f7` (3 975 127 B), kopia w `scratch/nvidia_dll_rollback/telem_nvenc_native_41e32460.dll`;
- nowy **`790de0e9a88535d16b7d6f9b89cf42ccd91170262b188d7f2d063d4b012ced0c`** (3 975 639 B), clang++/WinLibs, źródła i hashe w `build/nvidia_hud_p0/manifest.json`. Manifest zaktualizowano po PASS testów.
- DLL Pascal, AMD, Intel, Generic oraz `.pyd` GPMF bez zmian.

## 8. Testy i regresja

- pytest (kompas, RTX HUD, priorytet mapy, Hybrid, AMD compass, GPMF timing): **81 PASS, 15 SKIPPED, 1 FAIL**. FAIL = `test_iso_and_shut_use_stream_timing_without_deduplication` (799000 vs 800000 µs), ta sama znana porażka co w poprzednich raportach, niezwiązana ze zmienionymi plikami. Log `pytest_final.log`.
- Zachowane i potwierdzone: mapa Q i obrót (pikselowo identyczne), Main10/HLG, LIVE MUX AAC copy bez remuksu, kolejka. Wyniki: cache tarczy kompasu (lista poleceń tarczy bez zmian), Segment Bar pikselowo identyczny (poza kompasem max_diff 0).
- **NOT TESTED:** VBR/QP/FPS/W/Wh, rotacja 180°, Pascal (brak GPU), AMD/Intel smoke (kod AMD/Intel nie był zmieniany), `tools/rtx_hud_telemetry_stride_check.py` (brak danych `scratch/rtx_hud_p0/matrix`; stride pośrednio potwierdzony eksportem 110 klatek z poprawnymi wartościami), przebudowa `.pyd`, scenariusz z FIT dla GX010429.
- Uwaga: `K:\GoPro\2026-11-06\GX010422.MP4` ma mtime 2026-11-07 17:24, sprzed tej sesji. Ta sesja nie zapisywała plików źródłowych MP4/FIT ani `def_layout.json`.

## Podsumowanie

| Obszar | Wynik |
|---|---|
| Rozdzielenie kursu kompasu i mapy (ABI 656 B) | **PASS** |
| Mapa bez zmian (piksele) | **PASS** |
| Prędkość 2D: reguła i zgodność parserów | **PASS**; przebudowa `.pyd` **NOT TESTED / BLOCKED** (brak MSVC) |
| NVIDIA vs Generic na tych samych timestampach | **PASS** (po poprawce `start_frame`) |
| Sesja 28:37 | materiał zidentyfikowany (GX010429), przełączenie FIT→GPMF na NVIDIA **PASS**, scenariusz z FIT **NOT REPRODUCED** |
| Całość | **PARTIAL** |
