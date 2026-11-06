# RAPORT — Parytet dostępności wskaźników HUD: eksport bezpośredni vs kolejka (NVIDIA Native D3D11)

Data: 2026-11-06 · RTX 5070 Ti (jedyny GPU) · DLL NVIDIA `b7dedb9a…` (bez zmian) · start: HEAD `92d0617`

**Wynik: PASS dla NVIDIA Native D3D11, Generic D3D11 i CPU x265.**

- Eksport z kolejki przekazuje do renderera dokładnie ten sam zestaw wskaźników co eksport bezpośredni z GUI.
- Pliki wideo są bitowo identyczne we wszystkich scenariuszach A–F.
- Intel i AMD: runtime NOT TESTED (brak sprzętu); poprawka ich nie dotyczy.

## 1. Przepływ dostępności i dokładna przyczyna

| etap | eksport bezpośredni (GUI) | eksport z kolejki |
|---|---|---|
| GUI | `AppController` liczy `compute_indicator_availability(self.layout, telemetry=self.telemetry)` i zapisuje `layout["_indicator_availability"]` (`controller.py:386–392`, `preset_mixin.py:109`) | to samo w chwili dodania zadania |
| snapshot zadania | — | `project_mixin._working_layout_copy()` **celowo usuwa** klucze runtime: `_indicator_availability`, `cut_regions` (`project_mixin.py:191`), bo dostępność zależy od projektu w chwili eksportu |
| provider (`render_preparation`) | bierze flagi z layoutu | flagi brak, więc liczy `get_effective_indicator_availability` z próbek; wynik trafia do `provider.cache.static.indicator_availability` |
| `build_canonical_indicators` / `build_map_indicator_desc` | `_is_indicator_active` czyta `layout["_indicator_availability"]`, więc wskaźniki bez źródła są **pominięte** | flagi brak, `_is_indicator_active` zwraca True dla każdego włączonego, więc **wszystkie włączone** trafiają do DLL |
| DLL | 7 deskryptorów (bez FIT) | 17 deskryptorów; 10 rysowanych jako puste widżety „--” |

**Przyczyna:** eksporter NVIDIA filtrował deskryptory wyłącznie po tymczasowej fladze GUI. Ta flaga nie przechodzi przez snapshot kolejki, a model przygotowany dla eksportu (`provider`) nie był do filtrowania używany.

### Czy przekazywanie wskaźników bez danych było zamierzone?

**Nie.** Polityka jest zapisana w nagłówku `src/indicators/availability.py`:

- **Case A** (źródło nie istnieje w projekcie) oznacza „HIDE completely (no box, no label, no unit, no icon, no '--', no empty chart)”.
- **Case B** (źródło istnieje, w danej klatce brak wartości) oznacza „SHOW with '--' placeholder”.
- Moduł gwarantuje parytet podglądu GUI, renderu CPU i eksporterów GPU.

Eksport bezpośredni (produkcyjne zachowanie GUI) pomijał Case A, a kolejka nie, czyli to kolejka była niezgodna z polityką. Placeholder „--” dla Case B działa nadal w DLL (flagi `has_*` per klatka) i nie był zmieniany.

Dowód wizualny przed poprawką: klatka 150, bez FIT, eksport bezpośredni vs kolejka.

- **Kolejka rysowała dodatkowo puste widżety:** Distance, Garmin Battery, Solar, gauge prędkości, wykresy Cadence i Heart Rate, paski wysokości i temperatury, „BAT: --%”.
- **Eksport bezpośredni ich nie rysował.**

## 2. Poprawka

Algorytm wyboru źródła FIT/GPX/GPMF nie był zmieniany. Osobny problem `fit_*` z niestandardowym `source` też nie był ruszany.

### Jedno źródło prawdy na etapie eksportu

Nowa funkcja `src/indicators/availability.py::resolve_export_indicator_availability(layout, telemetry, provider)` → `(flagi, źródło)`:

1. **`gui`:** layout niesie flagi GUI (eksport bezpośredni). Używane bez zmian, więc ścieżka bezpośrednia jest bit-identyczna jak przed poprawką.
2. **`export_check`:** `compute_indicator_availability(layout, telemetry)`, czyli **ta sama funkcja i te same dane**, z których GUI liczy swoje flagi, policzone na danych projektu w chwili eksportu (zadanie z kolejki).
3. **`prepared_model`:** brak obiektu telemetrii (np. proces potomny). Używane jest `provider.cache.static.indicator_availability`.
4. **`none`:** brak jakiejkolwiek informacji, filtrowanie się nie zmienia (dotychczasowe zachowanie).

### Wpięcie w eksporter

`src/ffmpeg/nvidia_native_exporter.py`, przed `build_canonical_indicators` i `build_map_indicator_desc`:

- gdy layout nie ma flag, dostaje wyliczone flagi (kopia słownika; layout wywołującego pozostaje bez zmian);
- do logu konsoli i eksportu trafia linia `[HUD AVAILABILITY] source=… unavailable=[…] prepared_model_disagrees=[…]`.

Ta sama poprawiona lista deskryptorów zasila `telem_nvenc_set_indicators` oraz diagnostykę `[HUD INDICATORS]`:

- `Submitted` = klucze z tablicy przekazanej do DLL, co sprawdza test wiązania;
- dla bezpośrednich eksportów `actual_indicators.json` harnessu = lista SUBMITTED z logu (17/17, 7/7, 16/16).

Wykryto **zero** rozbieżności między `export_check` a modelem providera, także dla wskaźnika lean z żyroskopu (`prepared_model_disagrees=[]` we wszystkich eksportach z kolejki).

## 3. Deskryptory przekazywane do renderera: przed i po

Ten sam MP4 (`K:\GoPro\2026-11-05\GX010427.MP4`), FIT (`2026-11-05_14-52-37.fit` lub brak), layout (`def_layout.json` / pusty / częściowy). Ustawienia: 300 klatek od 0, P1, 5 Mb/s, podgląd włączony.

Harnessy (oba to prawdziwy kontroler i widżety GUI, izolowane APPDATA/LOCALAPPDATA):

- eksport bezpośredni: `tools/nvidia_short_real_export.py`, ścieżka przycisku Export;
- kolejka: `tools/queue_restart_harness.py`, zadanie zapisane na dysku i uruchomione w nowym procesie.

Layouty:

- **F, częściowo dostępne dane:** `def_layout.json` + włączone `fit_radar_current_text`, `fit_passing_speed_text` (brak tych pól w FIT) oraz `temp_text` z `source=gpx` (brak GPX).
- **E, pusty:** wszystkie 32 wskaźniki wyłączone.

Liczniki (Configured / Enabled / Active / Unavailable / Submitted / Skipped):

| scenariusz | bezpośredni (przed = po) | kolejka PRZED | kolejka PO |
|---|---|---|---|
| A/B: pełny HUD + FIT | 32 / 17 / 17 / 0 / **17** / 15 | 32 / 17 / 17 / 0 / **17** / 15 | 32 / 17 / 17 / 0 / **17** / 15 |
| C/D: pełny HUD bez FIT | 32 / 17 / 7 / 10 / **7** / 25 | 32 / 17 / 7 / 10 / **17** / 15 | 32 / 17 / 7 / 10 / **7** / 25 |
| E: pusty HUD | 32 / 0 / 0 / 0 / **0** / 32 | to samo | to samo |
| F: dane częściowe + FIT | 32 / 19 / 16 / 3 / **16** / 16 | 32 / 19 / 16 / 3 / **17** / 15 | 32 / 19 / 16 / 3 / **16** / 16 |

Klucze przekazane przed poprawką tylko w kolejce:

- **D:** `alt_text`, `fit_cadence_text`, `fit_curVpower_text`, `fit_distance_text`, `fit_garmin_battery_percent_text`, `fit_gopro_battery_text`, `fit_heart_rate_text`, `fit_solar_text`, `fit_temperature_text`, `speed_text`.
  - Wszystkie Case A: bez FIT; `alt_text` i `speed_text` mają w layoucie jawnie `source: fit`.
- **F:** `temp_text` (`source=gpx`, brak GPX).

Po poprawce zbiory kluczy są **identyczne** we wszystkich parach i `Submitted = Active`.

## 4. Porównanie GUI/kolejka, parytet obrazu, FPS

MD5 strumienia wideo (`ffmpeg -map 0:v -c copy -f md5`). Przy identycznym wejściu NVENC daje identyczny bitstream, a różnica w HUD daje inny bitstream.

| para | PRZED: bezpośredni / kolejka | PO: bezpośredni / kolejka | parytet PO |
|---|---|---|---|
| A/B + FIT | `32550137` / `32550137` | `32550137` / `32550137` | **identyczne** |
| C/D bez FIT | `ecabd823` / `3dd87a28` | `ecabd823` / `ecabd823` | **identyczne** (było DIFF) |
| E pusty | `3b11634f` / `3b11634f` | `3b11634f` / `3b11634f` | **identyczne** |
| F częściowe | `53085ac4` / `474520d7` | `53085ac4` / `53085ac4` | **identyczne** (było DIFF) |

- Eksport bezpośredni ma ten sam MD5 przed i po poprawką, więc jego zachowanie się nie zmieniło.
- Kolejka daje teraz dokładnie obraz eksportu bezpośredniego.
- **Wartości i widoczność wskaźników** są identyczne w każdej klatce, bo bitstreamy są identyczne.

FPS i `hud_d2d_ms` (pipeline NVIDIA, 300 klatek, n=1 na przebieg):

| | bezp. PRZED | kolejka PRZED | bezp. PO | kolejka PO |
|---|---|---|---|---|
| A/B + FIT | 326,8 / 2,55 | 325,0 / 2,58 | 312,1 / 2,71 | 335,3 / 2,52 |
| C/D bez FIT | 335,8 / 2,40 | 322,1 / 2,65 | 441,9 / 1,78 | **436,8 / 1,82** |
| E pusty | 456,0 / 0,30 | 471,9 / 0,25 | 469,8 / 0,23 | 476,8 / 0,22 |
| F częściowe | 246,6 / 3,48 | 260,0 / 3,28 | 353,7 / 2,36 | 329,0 / 2,53 |

- Różnice ±5–10 % w parach z identycznym obrazem to zmienność krótkich przebiegów; ten sam bitstream oznacza tę samą pracę.
- W kolejce bez FIT (D) HUD nie rysuje już 10 pustych widżetów: `hud_d2d_ms` 2,65 → 1,82.
- Poprawka nie dodaje pracy per klatka: jedno wyliczenie dostępności na eksport.

### Format wyjściowy (wszystkie 16 eksportów A–F)

- HEVC Main 10, `arib-std-b67` (HLG), 300 pakietów, rotacja −180.
- AAC LC przez `[NVIDIA LIVE MUX] audio=copy segments=1`; bez wydzielania audio i remuksu.
- VBR, QP w logu (`mean_qp` jak w parach), energia W/Wh w logu.
- Podgląd w kolejce: `preview_displayed` = 2–3 dla 300 klatek przy 2 FPS. Harness bezpośredni podpina własny tap, licznik GUI pokazuje tam 0.
- Każdy eksport: exit 0 i status `done`; jedna sekcja `[HUD INDICATORS]` i jedno `[HUD SUMMARY]`.
- Po zakończeniu nie zostały procesy `ffmpeg.exe` ani `python.exe`.

## 5. Testy regresyjne

### Generic D3D11 i CPU x265

Ta sama konfiguracja co przed zmianą (kolejka, 60 klatek, FIT):

- MD5 Generic `b0c3cb8a…` = przed; CPU `e649c471…` = przed, czyli **bez zmian**;
- ścieżki te nie wywołują nowej funkcji (brak linii `[HUD AVAILABILITY]`).

### Intel, AMD

- Brak sprzętu: runtime **NOT TESTED**.
- Poprawka dotyczy tylko eksportera NVIDIA. Kod Intel/AMD nie był zmieniany; testy ścieżek wywołania z poprzedniego etapu (`tests/test_export_hud_report_backends.py`) przechodzą.
- **Otwarte (z czytania kodu, niezweryfikowane):**
  - Intel/AMD komponują główny HUD na CPU z `provider/telemetry_cache.static.indicator_availability`, liczonego także bez flagi GUI (AMD ma dodatkową korektę lean).
  - Pojedyncze części GPU czytają `layout["_indicator_availability"]`: Intel boxy `intel_native_exporter.py:1033`, AMD mapa `amd_native_exporter.py:736`. Ich parytet kolejka/GUI wymaga testu na sprzęcie.

### Testy automatyczne

Nowy plik `tests/test_queue_hud_availability_parity.py`, 6 testów:

- identyczne zestawy kluczy w ścieżce bezpośredniej i kolejki, bez FIT i z FIT, także dla pustego HUD;
- strażnik regresji dawnego zachowania;
- kolejność źródeł `gui` → `export_check` → `prepared_model` → `none`;
- wiązanie w eksporterze: rozwiązanie dostępności przed budową deskryptorów; `Submitted` pochodzi z tablicy przekazanej do `telem_nvenc_set_indicators`.

Wynik: **36 passed** razem z testami diagnostyki HUD i izolacji.

### Szerszy zestaw

`-k "hud_report or streaming or export_log or availability or nvidia or generic or isolation or queue"` dał 336 passed, 9 failed i 2 błędy.

- **8 z 9 porażek identycznych na czystym HEAD** (sprawdzone wcześniej na snapshocie `git archive`):
  - brak QSV;
  - brak katalogu eksportu w środowisku testu;
  - golden HUD;
  - manifest Intel/P400;
  - ImportError `TelemetryOrchestrator`.
- **`test_pascal_dll_binary_is_unchanged`:** zawodzi również na HEAD (binarka P400 inna niż oczekiwana; istniejący problem).

## 6. Bezpieczeństwo danych użytkownika — incydent i zabezpieczenie

**Przed i po:** pliki użytkownika `active_layout.json 47ab34ed`, `app_preferences.json 0869a3c8`, `export_queue.json 38f7ee51` oraz runtime DLL `b7dedb9a` są **bez zmian**.

**Incydent: repozytoryjny `def_layout.json` zmieniony przez test.**

- **Co się stało:** w szerokim przebiegu pytest (20:28:38) plik zmienił się z `75f40d26` na `959ae697`, czyli zniknął klucz `"integrations": {"auto_activity_source": "garmin"}`.
- **Przywrócenie:** natychmiast, z kopii tylko do odczytu (`scratch/map_opt/user_backup/def_layout.json`, `75f40d26` = HEAD).
- **Sprawca:** `tests/test_settings_and_amd_export_logging.py::test_startup_preset_saved_only_by_green_button`.
  - Zapisuje do repozytoryjnego `def_layout.json` **tylko w kolejności szerokiego przebiegu**; uruchomiony sam (21/21) i plik po pliku (75 plików) nie zmienia go.
  - Czyli wcześniejszy test zostawia stan, przez który zapis „zielonym przyciskiem” trafia do repozytorium zamiast do `tmp`.
  - Własny strażnik tego testu wykrywał to dotąd dopiero po fakcie, zgłaszając ERROR, ale nie cofał zmiany.
- **Zabezpieczenie trwałe w `tests/conftest.py`:** autouse fixture po **każdym** teście porównuje repozytoryjny `def_layout.json` ze stanem z początku sesji. Zmianę natychmiast cofa i oznacza test jako błędny, podając jego nazwę.
  - Potwierdzone w ponownym szerokim przebiegu: strażnik wskazał ten test i plik pozostał `75f40d26`.
  - Kolejne ERROR w tym module i w `test_universal_export_logging.py::test_export_logging_migration_and_persistence` to skutki tego samego zapisu, zgłaszane przez ich własne strażniki.
- **Źródłowy wyciek stanu między testami nie został usunięty** (poza zakresem). Do osobnego zadania.

**Istniał przed tą zmianą.** Ten sam szeroki przebieg na czystym snapshocie HEAD `92d0617` (`git archive` w scratchpad, z własną kopią `def_layout.json`) zmienił kopię snapshotu z `75f40d26` na **`959ae697`**, czyli ten sam hash. Ten sam test zgłosił ERROR. Problem nie wynika z niniejszej poprawki.

## 7. Zmienione pliki

- `src/indicators/availability.py`: nowa funkcja `resolve_export_indicator_availability`. Logika wyboru źródła bez zmian.
- `src/ffmpeg/nvidia_native_exporter.py`: rozwiązanie dostępności przed budową deskryptorów oraz linia `[HUD AVAILABILITY]`.
- `tests/test_queue_hud_availability_parity.py` (nowy).
- `tests/conftest.py`: strażnik repozytoryjnego `def_layout.json`.
- Nie zmieniano: DLL (żadna nie była budowana), kompasu, Segment Bar, mapy Q, GUI, kolejki, presetów, `def_layout.json` (przywrócony do HEAD), MP4/FIT, kodu AMD, Intel, Pascal i Generic.

## 8. Podsumowanie

| kryterium | wynik |
|---|---|
| przyczyna ustalona i udokumentowana | PASS |
| jedno źródło prawdy, niezależne od flagi GUI | PASS |
| zamierzone pomijanie Case A potwierdzone polityką i zachowaniem GUI | PASS |
| identyczne deskryptory GUI/kolejka (A–F) | PASS |
| liczniki i `Submitted` = deskryptory DLL | PASS |
| parytet obrazu (bitstreamy identyczne) | PASS |
| FPS / `hud_d2d_ms` bez regresji | PASS |
| format (Main10/HLG, VBR, LIVE MUX AAC, rotacja, podgląd, QP, W/Wh) | PASS |
| Generic D3D11 i CPU bez zmian | PASS |
| Intel, AMD runtime | NOT TESTED (brak sprzętu) |
| ustawienia użytkownika | PASS; `def_layout.json` zmieniony przez istniejący test, przywrócony, dodany strażnik |
| **Całość** | **PASS** (NVIDIA / Generic / CPU), Intel/AMD NOT TESTED |
