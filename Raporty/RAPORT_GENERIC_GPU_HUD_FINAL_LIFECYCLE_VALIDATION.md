# Generic GPU HUD — końcowa walidacja cyklu życia (P1)

Data: **2026-11-17**, Europe/Warsaw. Repo `C:\_DEV\SportCamHUD-generic`, branch `main`, HEAD `e8d1fe5`.

**STATUS: PASS dla zakresu P1 na obecnym AMD.** Cztery stare testy zaktualizowane zgodnie z aktualnym kodem i kontraktem. Finalny wymagany zestaw: **135 PASS / 0 FAIL / 0 SKIP**. Dokładnie **dwie próby eksportu w jednej sesji GUI**: A anulowana, B ukończona z jednym cięciem A/B, 120/120 klatek. Kod wyjścia harnessu i nadzorującego PowerShell: 0. Nie oznacza to jeszcze gotowości produkcyjnej na wszystkich GPU/layoutach.

## 1. Stan początkowy i ochrona pracy

Przeczytano AGENTS.md i trzy wymagane raporty: QUEUE_EOF_P0, MAIN_REAL_EXPORT_VALIDATION, MAIN_INTEGRATION. Przed zmianami wykonano status/branch/HEAD. Zachowano wszystkie zastane zmiany; bez git reset/clean/commit/push i bez zmian indeksu.

Dowody w `Raporty/GENERIC_FINAL_LIFECYCLE/`: kopie pięciu plików sprzed zadania w `before/`, `status_before.txt`, `hashes_before.json` (1072 pliki), `changed_since_start.json` i `task_only.diff`. Z zapisanej listy sum zmieniło się dokładnie pięć plików źródeł/testów/narzędzi wskazanych niżej. Sumy oryginalnego MP4, FIT, layoutu filmu, def_layout.json, produkcyjnej DLL oraz izolowanej DLL są niezmienione. Pozostałe zapisane pliki src/tests/tools również pozostały niezmienione.

Map cache nie był usuwany ani przebudowywany narzędziami tego zadania. Eksporty korzystały z przygotowanych 56 kafli; kontrakt przygotowania raportował `required=56 missing=0`. Dane GUI i kolejki izolowano w katalogu sesji.

## 2. Zmienione pliki

- `tests/test_generic_d3d11_selection.py`: aktualizacja starych oczekiwań i nowe przypadki negatywne.
- `tests/test_streaming_queue_lifecycle.py`: regresje postępu/timeoutu, równoległego close i anulowania z SHM.
- `src/ffmpeg/streaming.py`: timeout drain/mux oparty na braku postępu, nie całkowitym czasie.
- `src/ffmpeg/generic_d3d11_exporter.py`: lock trzymany do końca native finish/flush oraz zebrania jego stanu.
- `tools/cut_export_probe.py`: opcjonalny scenariusz cancel/re-export w tej samej kolejce, z dowodami stanu wątków i mapowania HUD.

Dodatkowe nowe artefakty: niniejszy raport, `GENERIC_FINAL_LIFECYCLE/validate_session.py`, logi, JSON, diff i cztery kontrolne JPEG. Nie zmieniano C++, rendererów, wyglądu HUD, Native AMD/Intel/NVIDIA, polityki enkoderów ani DLL. GPU HUD nadal wymaga opt-in i pozostaje domyślnie OFF.

## 3. Cztery przestarzałe testy

Najpierw odtworzono wszystkie cztery bazowe awarie; `baseline_failures.log` pokazuje 4 stare FAIL oraz osobny nowy test wykazujący zbyt sztywny timeout. Przeanalizowano i zastosowano istniejący `GPU_HUD_MAIN_REAL_EXPORT_VALIDATION/proposed_selection_tests.patch`, następnie uzupełniono go negatywnymi przypadkami.

| Stary test | Aktualny sprawdzany kontrakt | Finalnie |
|---|---|---|
| vendor_encoder_only_unless_media_foundation_opt_in | AMD: hevc_amf → amf_native; NVENC/QSV zachowane; MF dopiero po opt-in | PASS |
| native_amf_is_explicit_only | amf_native automatycznie drugi na AMD; nadal możliwe jawne wymuszenie | PASS |
| selection_uses_first_passing_probe | pierwsza skuteczna próba kończy wybór; testy powodzenia hevc_amf, amf_native i MF | PASS |
| plan_refuses_multi_clip_and_cuts | ABI v2 obsługuje wiele klipów i A/B; rzeczywiste VideoClip/VideoTimeline, dokładne segmenty first/frames/output_first | PASS |

Wartościowe asercje zachowano: kolejność kandydatów i wywołań probe, wybrany encoder, brak fallback_cpu przy sukcesie, odmowy ABI v1. Dodatkowo:

- MF bez opt-in (brak flagi, 0, false, pusty ciąg) nigdy nie jest próbowane.
- Jawnie wymuszony enkoder jest jedyną próbą; po jego odmowie nie podstawia się innego GPU/MF. Nieznana nazwa też nie daje sukcesu.
- Jawne wymuszenie MF jest odrębnym jawnym wyborem; nie jest cichym opcjonalnym kandydatem.
- Segmenty bez VideoTimeline są odrzucane.
- Źródła 25/60 fps przy docelowych 30 fps są odrzucane jako niezgodne CFR.
- ABI v1 odrzuca cięcia/multiclip, ale nadal dopuszcza historyczny pojedynczy klip bez cięć.
- Blokada CPU fallbacku=0 z P0 nadal przechodzi testy negatywne.

Nie zmieniano `candidate_encoders`, `resolve_generic_selection` ani planera segmentów.

## 4. Audyt EOF, timeoutów i zamykania

### Zachowana semantyka

FIFO i jeden logiczny EOF są lokalne dla próby eksportu. Pełna kolejka powoduje ponowienie put z okresowym sprawdzeniem error/cancel/discard/done i żywotności writera. Przy normalnym końcu wszystkie zaakceptowane tokeny poprzedzają EOF; writer kończy drain przed close stdin, native finish/flush poprzedza video EOF dla muxera, a sukces wymaga poprawnego procesu i walidacji kontenera. Cancel nie promuje częściowego pliku. Oryginalne wyjątki writera nadal są propagowane.

SHM: cleanup odbywa się po zakończeniu writera; wczesna odmowa enqueue zwalnia nieprzyjęty widok/slot. Nowy deterministyczny test cancel pełnej kolejki SHM potwierdza release wszystkich 9 widoków/slotów dokładnie raz. Istniejące testy bytes/Pillow, FIFO, błędu i ponownej kolejki pozostają zielone.

### Konkretny problem 1 — całkowity czas zamiast bezczynności

P0 miał sztywne deadline: 60 s dla enqueue EOF+drain i 120 s dla muxera. Nowy test z zegarem wirtualnym kończy cztery klatki co 40 s; stary kod przerywał po 80 s mimo postępu. Ten FAIL został zapisany przed zmianą.

`_ProgressWatchdog` liczy teraz czas od ostatniej obserwowalnej zmiany. Drain resetuje licznik przy postępie `frames_written`; mux przy wzroście liczników FFmpeg `frame`, `out_time_us`, `total_size` lub rozmiaru pliku. Powtarzane heartbeat/polling bez zmiany nie resetują limitu. Postępujący drain trwający 160 s przechodzi test z progiem 60 s. Testy każdego źródła postępu muxera przechodzą przez 400 s czasu wirtualnego i dopiero 120 s bez zmiany powoduje TimeoutError.

Limity **60/120 s oznaczają teraz brak obserwowalnego postępu**, nie maksymalny czas całego kończenia. Cancel nadal jest sprawdzany w krótkich odstępach. Ograniczenie dowodu: pojedyncze synchroniczne wywołanie sterownika bez widocznego postępu nadal może zostać uznane za zastój; Python nie potrafi dowieść różnicy między takim bardzo wolnym wywołaniem a hangiem. Samego zablokowanego wnętrza DLL watchdog Python nie przerywa.

### Konkretny problem 2 — drugie close podczas flush

P0 blokował tylko ustawienie `_closed`; lock puszczano przed native finish. Test z Event i instrumentowanym lockiem wykazał dokładną kolejność: `native finish start → mux EOF → native finish end`. Drugie close widziało `_closed=True` i mogło zamknąć pipe, do którego pierwszy caller nadal flushował encoder. Dowód: `close_race_before.log`.

Teraz lock obejmuje cały finish i zapis stanu/statystyk. Drugi caller czeka na zakończenie flush; regresja potwierdza `native finish end` przed pierwszym mux EOF. Zachowana obsługa błędów flush, wtórnego BrokenPipe oraz niezerowego native finish.

### Natywny use/free przy cancel

W aktualnym C++ `tg_pipeline_step`, `tg_pipeline_finish` i `tg_pipeline_get_stats` używają tego samego `ApiLock` (exclusive SRW). `release_pipeline` jest wewnątrz finish pod tym lockiem, więc nie działa równolegle z krokiem używającym pipeline. `tg_pipeline_cancel` wykonuje atomowe InterlockedExchange flagi, bez zwalniania zasobów; może przerwać pętlę aktywnego kroku. Nie dodawano locka blokującego samo żądanie cancel za całym krokiem. GUI wysyła generation-tagged cancel event, a render worker zarządza kolejnością discard/stop/join/cleanup. Realna próba A i następująca po niej B potwierdziły zakończenie i ponowne otwarcie pipeline w tej samej DLL/sesji.

Nie zmieniano kodu natywnego ani jego ABI. Ta obserwacja nie gwarantuje odporności na dowolny hang sterownika lub nieprawidłowego zewnętrznego klienta DLL.

## 5. Testy regresyjne

Finalne polecenie, z `TELEM_GENERIC_DLL_OVERRIDE` do izolowanej DLL:

```powershell
python -m pytest tests/test_generic_d3d11_selection.py tests/test_streaming_queue_lifecycle.py tests/test_generic_gpu_hud_integration.py tests/test_live_av_mux.py tests/test_export_queue_scheduler_lifecycle.py tests/test_export_queue_lifecycle.py -q
```

**135 passed in 15.19s**, 0 FAIL, 0 SKIP; `tests.log`. Zawiera rzeczywiste offscreen WARP i hardware readiness, bez eksportów MP4 z testów. Nowe testy kolejek używają kontrolowanych Event/locków i zegara wirtualnego, nie losowego sleep. Wszystkie własne wątki są odebrane do końca ze skończonymi timeoutami. Nie uruchamiano pełnego pytest. Składnia pięciu zmienionych Pythonów i scoped `git diff --check`: PASS.

## 6. Jedna rzeczywista sesja GUI, dwie próby

Kanoniczny harness: `tools/cut_export_probe.py`, tryb **queue_restart**. Rozszerzenie używa prawdziwych przycisków kolejki, przycisku Anuluj, kontrolera i modelu A/B. `queue_restart` w istniejącym harnessie sprawdza round-trip snapshotu przez JSON; nie restartuje procesu aplikacji. Test nie udaje restartu systemu/aplikacji.

Dokładne argumenty: `command.json`. Istotne parametry:

```text
queue_restart generic <gui_session/cancelled_A.mp4> <gui_session/result.json> []
F:\_DEV\BikeRideHUD-amd\Video\GX020079.mp4
--fit F:\_DEV\BikeRideHUD-amd\Video\GX020079.fit
--userdata <gui_session/userdata>
--max-frames 120 --cancel-after-frames 20
--then-cuts [[1.5015,2.5025]] --then-out <gui_session/completed_B.mp4>
--timeout 180
```

Jedna sesja procesu **PID 15448**, ta sama instancja kolejki **2606170816928**. Dwa różne immutable snapshoty zadań w tej samej kolejce; anulowane A zachowuje swój status, B dostaje nowe ustawienie A/B. Nie modyfikowano snapshotu A w miejscu. Wznowiono ten sam scheduler, bez restartu aplikacji i bez drugiego procesu harnessu. Nie przeprowadzano trzeciej próby.

Aktualny AMD Radeon (TM) Graphics 1002:15e7, LUID 00000000:0000b006, driver 31.0.21925.1001. Preflight sprzętu: `preflight.log`, CheckOnly bez eksportu. Izolowana DLL: `build/generic_gpu_hud_real_validation/telem_d3d11_generic.dll`, SHA256 **586f89a0b3a8fb5af4b6fc4a56e9f297b3680fe0ceb67f0a94a802c138815253**; manifest CPP i suma DLL zweryfikowane przed uruchomieniem.

Środowisko procesu: GPU_HUD=1, ENCODER=amf_native, ADAPTER=0, ALLOW_CPU_FALLBACK=0, ALLOW_MF=0, FORCE_CPU=0, HUD_MODE=full, GPU_TIMING=1, debug dump wyłączony. Bez override Main10. Obie próby: **generic_d3d11 / GPU_D2D1 / amf_native**, D3D11VA, 4K Main10 HLG, accepted VBR target/max/VBV **40000/50000/80000**, 0 workerów Pillow, 15/15 GPU HUD. Zachowany mały podgląd GPU; bez wielkich BGRA/YUV/P010 dumpów. Nie zmieniano bitrate, presetów ani renderera.

### A — rzeczywiste anulowanie

Job `35026d4f-2099-4935-9a0b-e23fc6ebd891`. Harness zaobserwował **20** rzeczywiście zakodowanych klatek (`process.frames_in`, nie producent/GUI), zapisał dowody HUD i kliknął przycisk Anuluj. W trakcie pomiaru/obsługi żądania krok w locie dopełnił się do **23**; zatem anulowanie nastąpiło w wymaganym zakresie 15–30. Log GUI pokazuje frame=30, ponieważ ten licznik dotyczy tokenów producenta, nie natywnie zakończonych klatek.

- Finalny status **cancelled**, `render_error="Anulowano"`, zero sygnałów `sig_render_finished`.
- Docelowy `cancelled_A.mp4` **nie istnieje**. Zachowany tylko plik `.tmp.mp4` przypisany jobowi; nie promowano go do wyniku.
- Native finish_rc=0, frames_encoded=23, packets_written=18; pominięcie drain/lookahead po cancel jest zamierzone.
- FFmpeg PID 25772 zakończony, mux rc=1 oczekiwany dla przerwanego strumienia; nie przedstawiono go jako ukończonego MP4.
- `Thread-61 (_pipe_writer_thread)` zakończony; render worker zakończony; `_closed=True`.
- Odczyt częściowego pliku: ffprobe exit=1 (brak gotowego kontenera); `partial_A_probe.json`. To spodziewany stan częściowego pliku, nie test poprawnego MP4.
- Czas A do potwierdzonego końca: **4.59 s**. Nie zabijano procesu aplikacji w celu zasymulowania cancel.

### B — ponowny eksport w tej samej kolejce

Job `286d553d-2d5f-48da-9b83-4eeeb572f336`. Nowy snapshot przez GUI, jedno wycięcie **[1.5015, 2.5025) s**, tj. usunięcie źródłowych klatek **45–74** przy 30000/1001 fps. Snapshot po round-trip JSON zachowuje to cięcie.

- Status **done**, brak błędu; dokładnie jeden sygnał ukończenia dla B.
- Nowy adapter/potoki, brak starego EOF/cancel; native decoded/encoded/packets **120/120/120**, finish_rc=0.
- FFmpeg PID 37568, rc=0; `Thread-81 (_pipe_writer_thread)` i render worker zakończone, `_closed=True`.
- Ukończony `gui_session/completed_B.mp4`, **22 996 958 B**, ffprobe exit=0; kompletne atomy wraz z **moov** (`validation.json`).
- HEVC Main 10 / yuv420p10le, 3840×2160, 30000/1001, bt2020/bt2020nc/arib-std-b67, display rotation **−180°**.
- AAC 48 kHz stereo, LIVE MUX. Przy cięciach istniejąca ścieżka koduje AAC po filtrach segmentów; nie jest to packet copy jak w P0 bez cięcia.
- V/A start=0, V/A duration=**4.004000 s**, różnica końców **0 s**.
- Oba stany w tej samej utrwalonej kolejce: **[cancelled, done]**.

## 7. Rzeczywiste mapowanie obrazu, HUD/FIT i audio

Nie oparto PASS cięcia na samym ffprobe.

**Obraz:** po zakończeniu eksportu odczytano 120 zdekodowanych klatek wyniku oraz 171 kandydatów źródła. Dla każdej klatki porównano niezależny ROI tła bez HUD (crop 1800×900 przy x=1000,y=400, skala 192×96, luminancja). Najbliższy obraz źródłowy dla **120/120** wyników jest dokładnie oczekiwany: **0–44, następnie 75–149**. MAE oczekiwanego dopasowania 0.297–1.173; minimalna przewaga nad drugim kandydatem 4.618. To identyfikacja źródła po kodowaniu, nie deklaracja pixel parity.

| Wyjściowa klatka | Faktyczne najlepsze źródło | MAE właściwego | Drugi kandydat / MAE | Błędny wariant bez cięcia / MAE |
|---|---:|---:|---|---:|
| 44 | 44 | 0.939 | 43 / 7.191 | 0.939 |
| 45 | 75 | 1.030 | 74 / 7.970 | 31.322 |
| 46 | 76 | 0.995 | 77 / 7.962 | 31.282 |

Pełna lista: `video_frame_mapping.json`; C++ log dodatkowo potwierdza `source_frame=75 output_frame=45`.

**HUD i FIT:** harness czyta faktyczny `frame_index_map` przygotowanego export view oraz natywne stany przekazywane do GPU. Dla wszystkich **120** klatek B porównał speed, HR, cadence, power, baterię Garmin, GPS, time_display i elapsed z bazowym providerem pod oczekiwanym indeksem źródłowym. Porównał też `target_dt` view z `target_dt` źródła. Wszystkie zgodne; nie użyto tylko odtworzonego planu cięcia. Skok 44→75 występuje w obrazie i w tych samych danych telemetrii. Dowody: `gui_session/result.json`, `attempt_B.hud`. Nie ponownie oceniano jakości historycznej kalibracji SmartSync; sprawdzono zachowanie przygotowanego powiązania FIT/MP4 przez cięcie.

**Audio:** wyłącznie po eksporcie odczytano zdekodowane próbki źródła i wyniku do pamięci procesu walidacji. Nie tworzono plików audio, cache audio ani osobnych plików video-only; produkcyjny mux czytał bezpośrednio oryginalny MP4. Brak plików AAC/WAV/M4A/MP3/FLAC/AC3 w artefaktach sesji.

Przy 48 kHz wycięty przedział to próbki **72072–120119**, łącznie **48048**. Korelacja niezależnego sygnału po reenkodowaniu AAC potwierdza właściwe źródło:

| Okno wyjścia (próbka / długość) | Oczekiwany start źródła | Wykryty start | Lag | Korelacja | Korelacja błędnej wersji bez cięcia |
|---|---:|---:|---:|---:|---:|
| 4800 / 48000 | 4800 | 4800 | 0 | 0.99998494 | 0.99998494 (przed cięciem) |
| 76000 / 24000 | 124048 | 124048 | 0 | 0.99998572 | −0.02874811 |
| 120000 / 60000 | 168048 | 168048 | 0 | 0.99999059 | 0.03100128 |

Wyszukiwanie w zakresie ±2400 próbek wskazuje maksimum dokładnie przy oczekiwanym starcie, bez przesunięcia. Nie wymyślano progu parytetu: zapisano pełne wyniki, oczekiwane indeksy i konkurencyjny wariant. `audio_mapping.json`, `validation.log`, odtwarzalny `validate_session.py`. AAC po cięciu nie może być dowiedzione identycznością SHA256 pakietów; dlatego użyto korelacji zdekodowanego sygnału.

**Oględziny:** cztery JPEG z wyjściowych klatek **44,45,46,119**. Mapa, proste rogi square, pitch, marker/trasa i lean są widoczne przed i po cięciu. Wartość lean przeskakuje zgodnie z materiałem, bez starej dodatkowej pozycji; wykresy, baterie, zegar i prędkościomierz pozostają widoczne. Nie zaobserwowano ghostingu w tych próbkach. Nie deklaruję pełnego pixel parity ani oględzin każdej możliwej konfiguracji HUD. Bez eksportu Pillow i bez nowych pełnych zrzutów GPU.

## 8. FPS, exit code, procesy i ograniczenia

B: końcowy steady pipeline **18.50 FPS**, wall **9.77 s**, efektywnie **12.28 FPS** dla krótkiego przebiegu z finalizacją. Nie optymalizowano FPS ani nie wykonywano dodatkowych benchmarków. To inny przebieg z cięciem, nie równoważne porównanie z P0 17.2 FPS.

Harness i PowerShell **exit_code=0** (`exit.txt`), normalne shutdown begin/complete. Brak queue.Full, D2DERR_INTERMEDIATE_TOO_LARGE i wykrytych deadlocków. Końcowy spis procesów python/pythonw/ffmpeg/ffprobe pusty: `processes_after.json=[]`.

W stderr nadal występuje znany wpis faulthandlera `Windows fatal exception: code 0xe24c4a02`, mimo prawidłowego shutdownu i rc=0. Nie diagnozowano go ponownie i nie utożsamiam samego tekstu z awarią procesu. Jest pozostałą kwestią diagnostyki przed produkcją.

Pozostałe blokady/ograniczenia produkcyjne:

- fizyczne NVIDIA/Intel: **NOT TESTED**, brak włączenia domyślnego GPU HUD;
- pełny parytet rendererów, wszystkie layouty, długi eksport i wszystkie kombinacje multiclip/cięć: **NOT PROVEN**; w tym zadaniu realnie jeden klip/jedno cięcie;
- arbitralny hang wewnątrz synchronicznej DLL/sterownika nie jest rozwiązany watchdogiem Python;
- przy cancel zachowany jest częściowy `.tmp.mp4`, który może być nieodtwarzalny; nie jest oznaczany jako ukończony i nie nadpisuje docelowego MP4;
- pełny pytest, benchmarki i porównawczy eksport Pillow celowo nie były wykonywane.

**PASS: aktualizacja czterech testów, audyt z dwoma odtworzonymi/poprawionymi problemami, rzeczywiste cancel i ponowny eksport w jednej sesji, niezależnie potwierdzone cięcie obrazu/HUD/audio oraz poprawne zakończenie procesów.**

## 9. Powiadomienie ntfy

Wysłano wynik testów, anulowania, ponownego eksportu i ścieżkę raportu na **MalcerzPOP**. Potwierdzenie HTTP **200**, id **I7lgzdUru5nW**, topic=MalcerzPOP, event=message. Odpowiedź serwera: `GENERIC_FINAL_LIFECYCLE/ntfy_response.json`.
