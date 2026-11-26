# SportCamHUD P10.43 — usunięcie blokad integracji na RTX

26 listopada 2026, Europe/Warsaw. Stanowisko RTX 5070 Ti, sterownik 610.88, Ryzen 9 5950X, Windows 11.

## Decyzja

| Pozycja | Status |
| --- | --- |
| 1. CUDA 3840×2176 → 3840×2160 | **PASS** |
| 2. Anulowanie bezpośredniego eksportu Generic (+ kolejka) | **PASS** |
| 3. Podgląd MPV | **PASS** (automatycznie w normalnym oknie Qt Windows; test ręczny zalecany jako potwierdzenie użytkownika) |
| 4. Ochrona zmian lokalnych w `SportCamHUD-generic` | **PASS** (zabezpieczone odwracalnie, nic nie nadpisano) |
| 5. Regresja 120 klatek: Generic HEVC, Native HEVC P3, Native AV1 P1 | **PASS** |
| 6. Publikacja na `integration/p10-42-unified` | **PASS**, commit `02f24bd046fce317ae2e9973b6a6913ff1441fd2` |

`main` pozostaje na `b6e4b81313467c5d531a69bd3a1d963d870077ef` (bez scalania). Poza zakresem: DLL P400 (weryfikacja na komputerze służbowym), AMD i Intel — **NOT TESTED**, kod tych backendów nie był zmieniany.

## Stan wejściowy

- Katalog `C:\_DEV\SportCamHUD-p10-41-rtx`, gałąź `integration/p10-42-unified`, HEAD `1453f1a7ba80702f0775dbac182f24d74f183405`, zgodny z `origin`. Jedyny plik nieśledzony: wcześniejszy lokalny raport P10.41 (nie dodawany do Git).
- Nie utworzono nowego katalogu roboczego ani gałęzi. Dowody testów w ignorowanym przez Git `dist/p10-43`.
- Dane kanoniczne wg `BENCHMARKS.md`: `Video/GX020079.mp4` + `Video/GX020079.fit`, layout `def_layout.json`, 40 Mb/s, klatki od 0, 30000/1001. Źródło 3840×2160 HEVC Main10, BT.2020 HLG, obrót 180°, AAC-LC. Ciepły cache map z P10.42 (`map-warm.sqlite`) — każda próba w osobnym procesie, z własnym TEMP i profilem.

## 1. CUDA eksportuje 3840×2176

### Przyczyna — dokładne miejsce utraty wysokości

Izolowany graf FFmpeg (ten sam `ffmpeg.exe` z `runtime/common/ffmpeg`, dekodowanie `-hwaccel cuda -hwaccel_output_format cuda`, `trace_headers` + `showinfo`):

| Etap | Rozmiar klatki (`showinfo`) | SPS wyniku NVENC |
| --- | --- | --- |
| dekoder CUDA | 3840×2160 | — |
| `scale_cuda=3840:2160:format=yuv420p:use_filters=0` → `hevc_nvenc` | 3840×2160 | 2176, `conformance_window_flag=1`, `conf_win_bottom_offset=8` (**poprawnie**) |
| + `overlay_cuda` → `hevc_nvenc` | **3840×2176** | 2176, `conformance_window_flag=0` (**błąd**) |
| + `overlay_cuda` + `split`/tap podglądu | 3840×2176 | jak wyżej |

`scale_cuda` alokuje pulę ramek CUDA z wyrównaniem do 32 linii (2160 → 2176, 1080 → 1088), ale oznacza ramkę widocznym rozmiarem. `overlay_cuda` (przez framesync) kopiuje ramkę główną do nowego bufora z tej puli, aby była zapisywalna, i zwraca ją z rozmiarem puli. FFmpeg CLI otwiera NVENC z rozmiarem pierwszej ramki, więc koduje 2176 linii bez okna konformancji. Utrata informacji następuje więc na wyjściu `overlay_cuda`, a nie w `scale_cuda` ani w metadanych MP4.

Wpływ na obraz i HUD: w pliku P10.42 górne 16 linii po obrocie 180° to wypełnienie puli (średnia luminancja 53,9 wobec 159,6 w kolejnym pasie), cały kadr z HUD jest przesunięty o 16 px i ma nieprawidłowe proporcje. Względne położenie HUD na wideo było zachowane (HUD jest nakładany przed utratą okna).

### Naprawa (u źródła, na GPU)

`src/ffmpeg/command_builder.py`: po ostatnim `overlay_cuda` (zarówno pojedynczy HUD, jak i wiele regionów HUD), przed `split` podglądu i przed `-map`, dodano `crop={w}:{h}:0:0,scale_cuda={w}:{h}:format=yuv420p:use_filters=0:passthrough=0` (funkcja `cuda_visible_window`). `crop` zaznacza okno widoczne na ramce CUDA, a `scale_cuda` w tym samym rozmiarze kopiuje dokładnie to okno na GPU. Bez `hwdownload`, bez transferu klatek przez CPU, bez zmiany metadanych MP4, dekodowanie i kodowanie dalej na GPU.

Dowód równoważności: `framemd5` (diagnostycznie, `hwdownload` tylko w teście) 3 klatek grafu z poprawką = bit-identyczne z ramką sprzed `overlay_cuda`. Wariant samego `scale_cuda` bez `crop` dawał inne skróty (skalowanie 2176→2160, odrzucony). Sam `crop` bez kopii nie zmienia rozmiaru dla NVENC (odrzucony).

Wydajność izolowanego grafu (600 klatek 4K, P4, `-f null`): przed 116,89 / 118,70 FPS, po 119,01 / 117,20 FPS — różnica w granicach szumu.

### Wyniki (kanoniczny harness `generic_d3d11_real_export.py` przez nadzorcę)

| Próba | Klatki | SPS kodowany / okno | Widoczne | Profil / transfer | Obrót | Audio | Dekodowanie | FPS potoku / eksportu | NVML W | TEMP / procesy | Status |
| --- | ---: | --- | --- | --- | --- | --- | --- | ---: | ---: | --- | --- |
| CUDA 4K HEVC Main10 HLG | 120/120 | 3840×2176, `conf_win_bottom_offset=8` | 3840×2160 | Main 10, `arib-std-b67`, BT.2020 | −180 | 187 AAC, pakiety identyczne z oryginałem, Δ PTS 0 | rc 0 | 15,27 / 11,51 | 41,48 | 0 / 0 | **PASS** |
| CUDA 1080p HEVC | 120/120 | 1920×1088, `conf_win_bottom_offset=4` | 1920×1080 | Main 10, HLG | −180 | 187 AAC, identyczne, Δ PTS 0 | rc 0 | 17,86 / 13,21 | 41,69 | 0 / 0 | **PASS** |
| CUDA 4K HEVC Main10 HLG | 1000/1000 | 3840×2176, `conf_win_bottom_offset=8` | 3840×2160 | Main 10, HLG | −180 | 1564 AAC, identyczne, Δ PTS 0, A−V −1,334 ms | rc 0 | 74,23 / 64,23 | 53,86 | 0 / 0 | **PASS** |

- Backend we wszystkich trzech: `actual_backend=nv`, `actual_encoder=nv`, `fallback_reason=none`. Audio przez LIVE MUX z oryginalnego MP4 (`-map 0:a -c:a copy` w tym samym procesie FFmpeg); brak plików `.aac/.wav/.m4a` w katalogach prób.
- HUD: zestawienie tapu podglądu z dekodowanym MP4 potwierdza tę samą pozycję wskaźników, mapy i kompasu. Tap CUDA (`fps=2`) zawiera klatkę 7, nie 0: MAE RGB względem klatki 7 MP4 = 2,90 (4K) i 3,08 (1080p). Wartość 22,1 dla klatki 0 w zautomatyzowanym porównaniu jest efektem przesunięcia indeksu w harnessie, nie przestrzennym.
- 1080p: aplikacja kieruje `nv` + 1080p na Generic, gdy backend NVIDIA nie jest podany (routing Native 4K). Pierwsza próba bez tego parametru wykonała Generic (zachowana jako `CUDA1080p120_routed_generic`, niekanoniczna dla CUDA). Do harnessu dodano `--nvidia-backend` i próbę powtórzono z `legacy_cuda` (wartość z GUI). Druga próba to faktyczna ścieżka CUDA.
- Porównanie z P10.42 (ten sam zestaw, 120 klatek): 17,48 / 11,69 FPS → 15,27 / 11,51 FPS. Krótkie próby są zdominowane przez rozruch. Izolowany A/B grafu nie wykazuje kosztu poprawki. Dla 1000 klatek brak punktu odniesienia z P10.42.

## 2. Anulowanie eksportu Generic

### Przyczyna

`src/ffmpeg/streaming.py`, gałąź `is_cancelled`, celowo zostawiała plik roboczy próby (`[PARTIAL KEPT] cancelled attempt kept`). Ta sama ścieżka obsługuje eksport bezpośredni i kolejkę, więc w P10.42 częściowy MP4 zostawał również po anulowaniu w kolejce (111 MB `out_1.<job>-….tmp.mp4`, którego raport P10.42 nie zauważył).

### Naprawa

- `src/ffmpeg/attempt_output.py`: `discard_cancelled_attempt(work, final)` usuwa wyłącznie dokładną ścieżkę roboczą tej próby (`<stem>.<job>-<czas>-<los>.tmp.mp4` w tym samym folderze). Odmawia dla żądanego wyjścia, innych nazw, innych folderów i `.part`. Ponawia `unlink` przy blokadzie Windows (do 3 s) i raportuje `removed/absent/refused/locked`.
- `streaming.py`: wywołanie w gałęzi anulowania oraz w ścieżce wyjątku, gdy anulowanie jest ustawione. Wcześniejsze partiale (`log_prior_partials`) i istniejące pliki użytkownika nie są dotykane. Promocja zweryfikowanego pliku bez zmian.

### Wyniki (`dist/p10-43/run_cancel.py`, kanoniczny harness z `--cancel-at-frame 30 --restart-frames 120` oraz `queue_restart_harness`)

Przed każdą próbą w folderze wyjściowym podłożono: istniejący film użytkownika, wcześniejszy partial o nazwie zgodnej z wzorcem pracy i niezwiązany plik użytkownika.

| Kryterium | Bezpośredni Generic | Kolejka Generic |
| --- | --- | --- |
| Niekompletny MP4 anulowanej próby | brak (`[CANCEL CLEANUP] removed …`) | brak (`[CANCEL CLEANUP] removed …`) |
| Podłożone pliki użytkownika | 3/3 nienaruszone (porównanie bajtów) | 3/3 nienaruszone |
| TEMP po zakończeniu | pusty | pusty (enqueue, cancel, restart) |
| Procesy potomne żywe | 0 z 60 | 0 (11 / 38 / 42 obserwowanych) |
| Ponowienie bez restartu aplikacji | `restart.mp4` 120/120, 3840×2160, HLG 10-bit, AAC, pełne dekodowanie rc 0 | ponowienie tego samego zadania `done`, 1000/1000, HLG 10-bit, pełne dekodowanie rc 0 |
| Kody wyjścia | 0 | enqueue 0, cancel 1 (oczekiwany kod harnessu dla zadania anulowanego, jak w P10.42), restart 0 |

Regresja kolejki: brak. Uwaga: wyjście kolejki otrzymało nazwę `out_2.mp4`, bo podłożony partial `out_1.….tmp.mp4` zajmuje nazwę `out_1` — to istniejące zachowanie generatora nazw.

Testy jednostkowe: `tests/test_attempt_output_cancel_cleanup.py` (3) — usuwanie tylko własnego pliku, odmowa dla obcych ścieżek, ponawianie przy blokadzie.

## 3. Podgląd MPV

### Przyczyna wcześniejszego FAIL

Dwie niezależne przyczyny, żadna nie jest wadą wyświetlania aplikacji:

1. **Błąd harnessu.** `tools/first_preview_harness.py` uznawał ładowanie za ukończone tylko przy `prep is not None and prep.state_of('hud_frame') == 'done'`. Aplikacja (`_hud_prep_on_frame`) kończy `hud_frame` jako ostatni etap (dopiero po mapie i danych HUD) i w tym samym wywołaniu zeruje tracker (`_hud_prep = None`), a `_hud_prep_current()` zwraca `None` po `project_ready`. Warunek był więc nieosiągalny. W P10.42 zdarzenia pokazują `HUD_READY` z `hud_frame=done` i widoczną ramką już po 33,5 s, a harness czekał do limitu 110 s. 33 s wynikało z zimnego pobierania 47 kafelków Esri.
2. **Czarny zrzut ekranu.** W P10.42 przechwycenie pulpitu (i Computer Use z `GetCursorPos 0x80070005`) dawało czerń także poza podglądem. To ograniczenie sesji Windows w chwili zrzutu, a nie wynik renderowania MPV. Mechanizmu podglądu nie przebudowywano.

### Naprawa harnessu i wynik

Harness rozpoznaje ukończenie z ostatniego opublikowanego snapshotu `HUD_READY` tej samej generacji. Dodatkowo zapisuje warstwy niezależne od przechwytywania pulpitu: `mpv.screenshot_raw('video')`, pixmapę nakładki HUD i `window.grab()`.

Próba w normalnym oknie (`QT_QPA_PLATFORM=windows`, ciepły cache, 22 brakujące kafelki pobrane): **PASS**, pierwsza ramka GUI 2,566 s, pierwsza widoczna 2,576 s, `hud_frame=done`, `preview_visible=true`, HUD ukryty na karcie Ustawienia, provider współdzielony między kartami, rc 0, 0 żywych procesów. Zrzut obszaru podglądu z pulpitu: pierwsza klatka filmu, prawidłowa orientacja (zgodna z dekodowanym MP4), HUD, mapa satelitarna z trasą i atrybucją Esri, kompas, wykresy.

Obserwacja poboczna: po zakończeniu tego harnessu przez `app.exit()` (bez `closeEvent`) w testowym TEMP zostają katalogi `SportCamHUD_harness_*` i `SportCamHUD_prepared_gen_*`. To ścieżka wyjścia harnessu, nie dotyczy eksportu ani anulowania. Nie naprawiano (poza zakresem).

### Krótki test ręczny dla użytkownika

1. Uruchom aplikację normalnie i otwórz `GX020079.mp4` z `GX020079.fit`.
2. Bez odtwarzania ani przewijania na karcie Projekt powinny być widoczne pierwsza klatka (niebo u góry, nieodwrócona), mapa z trasą w lewym górnym rogu, kompas po prawej, wykresy na dole.
3. Przejdź na Ustawienia i wróć do Projekt — obraz i HUD wracają bez ponownego ładowania.

## 4. Ochrona zmian lokalnych w `C:\_DEV\SportCamHUD-generic`

Stan: `main` `04f1c77` (przodek integracji, 35 commitów za nią), 55 zmian śledzonych i 128 nieśledzonych. 21 śledzonych plików ma treść inną niż integracja. Analiza na poziomie fragmentów zmian (B=`04f1c77`, W=drzewo robocze, I=integracja):

| Kategoria | Pliki |
| --- | --- |
| Ustawienia i instrukcje użytkownika | `AGENTS.md` (29 lokalnych fragmentów, zasady 2026-11-15; brak w integracji) |
| Zmiany layoutu | `def_layout.json` (6 lokalnych: pozycje Y, `value_position`, `needle_tip_width`, blok wskaźnika) |
| Poprawki kodu nieuwzględnione w integracji | `src/ffmpeg/nvidia_native_exporter.py` (39 lokalnych + 11 częściowych: deskryptory parytetu Pillow `_PILLOW_KEY`, geometria osi wykresów), `src/indicators/chart.py` (podział jednostki, części tekstu wartości; 9 z 38), `src/indicators/chart_utils.py` (`axis_out`), `src/indicators/compositor.py` (wydzielenie `builtin_indicator_values`/`indicator_presentation`), `src/indicators/time_display.py` (wydzielenie składania bloku czasu), `src/prepared_hud_frames.py` (1 fragment: stany natywne zachowanych klatek widoku cięć) |
| Diagnostyka/eksperyment (lokalnie, nie w integracji) | `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp/.h` (instrumentacja P1 Direct2D + AMF, `TG_ENABLE_GPU_HUD`), `src/ffmpeg/generic_d3d11.py` (`tg_pipeline_get_p1_stats`), `src/ffmpeg/generic_d3d11_exporter.py` i `streaming.py` (tryb GPU HUD i `generic_stage_timing`, zależne od nieśledzonych `generic_gpu_hud.py`/`generic_stage_timing.py`), `font_cache.cpp` + `hud_profile_counters.h` (liczniki cache czcionek NVIDIA) |
| Stare lub zastąpione (wszystkie lokalne fragmenty są w integracji, która poszła dalej) | `src/ffmpeg/shared_memory.py`, `src/gui/qt/_mixins/render_mixin.py`, `src/gui/qt/main_window.py`, `tests/test_export_hud_report_backends.py`, `tests/test_hud_loading_real_gate.py`; w większości także `streaming.py` (44/52), `generic_d3d11_exporter.py` (12/18), `tools/cut_export_probe.py` (9/11; lokalnie usunięta starsza pętla oczekiwania) |

Zabezpieczenie (odwracalne, bez zmian w drzewie roboczym, indeksie i gałęziach):

- Obiekt commit `066203b697d4e4f8dc869784a6bd2b0a1c46f31b` (rodzic `04f1c77`) zbudowany przez tymczasowy indeks w katalogu scratch. Zawiera wszystkie 55 śledzonych zmian (w tym 21 różniących się plików i usunięcie `agent.md`) oraz 4 nieśledzone pliki źródłowe/testowe różne od integracji: `src/ffmpeg/generic_gpu_hud.py`, `src/ffmpeg/generic_stage_timing.py`, `tests/test_generic_stage_timing.py`, `tests/test_nvidia_cut_frame_plan.py`.
- Ref `refs/backup/p10-43-local-20261126` (konwencja jak istniejący `refs/backup/pre-cleanup-20261114-202317`). To nie gałąź, nie wypchnięto.
- Weryfikacja: każdy plik w kopii porównany bajtowo z plikiem roboczym (po normalizacji CRLF) — 0 różnic. `git status --porcelain` przed i po identyczny.
- Przywrócenie pliku: `git checkout refs/backup/p10-43-local-20261126 -- <ścieżka>`. Usunięcie kopii: `git update-ref -d refs/backup/p10-43-local-20261126`.
- Nie nadpisywano głównego katalogu, nie usuwano żadnego katalogu, nie przenoszono ustawień do integracji. Przeniesienie unikatowych poprawek HUD/NVIDIA wymaga osobnego zadania z testami parytetu.

## 5. Regresja (kanoniczny harness, 120 klatek, ten sam zestaw co P10.42)

| Backend | Preset | Klatki | Obraz / SPS | Audio z MP4 (LIVE MUX) | Tap vs MP4 (960×540) | FPS | NVML W | TEMP / procesy | Status |
| --- | --- | ---: | --- | --- | --- | ---: | ---: | --- | --- |
| Generic D3D11 `hevc_nvenc` | balanced (p4) | 120/120 | 3840×2160, HLG 10-bit, okno 8 | 187 AAC, identyczne, Δ PTS 0 | MAE 1,215, korelacja 0,999900 | potok 72,31 / eksport 31,86 | 42,72 | 0 / 0 | **PASS** |
| NVIDIA Native HEVC | P3 `{36850110-…}` | 120/120 | 3840×2160, HLG 10-bit, okno 8 | 188 AAC, identyczne, Δ PTS 0 | MAE 3,150, korelacja 0,996979 | potok 196,1 | 40,25 | 0 / 0 | **PASS** |
| NVIDIA Native AV1 | P1 `{FC0A8D3E-…}` | 120/120 | 3840×2160, AV1 Main 10-bit HLG | 188 AAC, identyczne, Δ PTS 0 | MAE 3,197, korelacja 0,996906 | potok 271,8 | 41,54 | 0 / 0 | **PASS** |

Generic: `actual_backend=generic_d3d11`, `actual_adapter=NVIDIA GeForce RTX 5070 Ti`, `fallback_reason=none`. Native: `nv/nv`, `fallback_reason=none`, `[NVIDIA LIVE MUX] audio=copy`. Wartości MAE/korelacji tapu są identyczne z P10.42. Macierzy AV1 P1–P7 nie powtarzano. LIVE MUX zachowany, brak plików audio pośrednich.

Testy jednostkowe (ukierunkowany zestaw plików `tests/` dla generic/streaming/kolejki/anulowania/TEMP/CUDA preview/video helpers/AMD LIVE MUX): 311 PASS, 6 SKIP, 4 FAIL, 1 ERROR. Wszystkie 5 występuje identycznie na kodzie bazowym `1453f1a` (sprawdzone przez podmianę trzech zmienionych modułów na wersje z HEAD), więc to przedistniejące problemy, nie regresja: 3× `test_video_helpers` (ścieżka CPU rot180 / displaymatrix na nieistniejącym `out.mp4`), `test_intel_queue_native_fallback_hwdownload::test_intel_fallback_records_root_cause_on_failure`, błąd teardown w `test_render_cancel_process_lifecycle`. Nowe testy: `test_nv_cuda_restores_visible_size_after_overlay` oraz 3 testy cleanup — PASS. Pełnego pytest nie uruchamiano.

## Zmienione pliki (commit `02f24bd`)

- `src/ffmpeg/command_builder.py` — `cuda_visible_window`, wstawienie po ostatnim `overlay_cuda`.
- `src/ffmpeg/streaming.py` — usunięcie pliku roboczego anulowanej próby Generic.
- `src/ffmpeg/attempt_output.py` — `discard_cancelled_attempt`.
- `tests/test_video_helpers.py`, `tests/test_attempt_output_cancel_cleanup.py` — testy.
- `tools/first_preview_harness.py` — warunek gotowości z snapshotu `HUD_READY`, zapis warstw.
- `tools/generic_d3d11_real_export.py` — opcja `--nvidia-backend`.

Nie zmieniano: backendów AMD i Intel, DLL (żadnej), manifestów runtime, `def_layout.json`, danych wejściowych.

## Ograniczenia i ryzyko regresji

- Poprawka CUDA dodaje jeden same-size `scale_cuda` na klatkę dla każdej rozdzielczości (także wyrównanych do 32), więc wynik jest bit-identyczny. Zmierzony koszt w granicach szumu. Ścieżka `second_pass.py` (osobny, starszy graf z `overlay_cuda`) nie została zmieniona i nie była testowana.
- Zachowanie anulowania zmienia dotychczasową politykę „partial zostaje” dla Generic (również w kolejce). Partiale innych backendów (NVIDIA Native, Intel) pozostają zachowywane jak dotąd — nie było to przedmiotem zadania.
- Krótkie próby FPS są zdominowane przez rozruch. Porównania FPS raportowano tylko w obrębie identycznych parametrów.
- `CPU Package Power` niedostępne w tej sesji (brak Core Temp/HWiNFO), zgodnie z zasadą bez estymacji.
- P400, AMD i Intel sprzętowo: **NOT TESTED** na tym stanowisku.

## Dowody

`C:\_DEV\SportCamHUD-p10-41-rtx\dist\p10-43`: `CUDA4K120`, `CUDA1080p120`, `CUDA1080p120_routed_generic`, `CUDA4K1000`, `Generic120`, `NativeHEVCP3`, `NativeAV1P1`, `gui-direct-cancel`, `gui-queue*`, `gui-first-preview`, `analysis.json` (SPS, ffprobe, audio, tap, FPS, NVML), `cancel-summary.json`, skrypty `run_validation.py`, `analyze.py`, `run_cancel.py`, `run_first_preview.py`.

Gałąź: https://github.com/malcerz/SportCamHUD/tree/integration/p10-42-unified — commit `02f24bd046fce317ae2e9973b6a6913ff1441fd2`.

Powiadomienie ntfy na temat `MalcerzPOP` wysłane (HTTP 200) z wynikiem, SHA i ścieżką raportu.
