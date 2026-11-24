# Generic GPU HUD — P0: queue.Full, EOF i finalizacja eksportu

Data: 2026-11-16, Europe/Warsaw. Repo: `C:\_DEV\SportCamHUD-generic`, branch `main`, HEAD `e8d1fe5`.

**P0 queue/EOF/finalizacja: PASS.** Jeden rzeczywisty eksport AMD dał 120/120 klatek, poprawny MP4 z moov, native finish=0, Python=0, PowerShell=0. Testy przed eksportem: **97 passed**, bez skipów z izolowaną DLL. Pełny parytet pikselowy GPU/Pillow: **NOT PROVEN**, nie jest wnioskiem tego raportu.

## Stan początkowy i zakres

Przeczytano AGENTS.md, BENCHMARKS.md i oba wymagane raporty integracji/realnego eksportu. Przed zmianami sprawdzono git status, branch i HEAD. Zastano 133 wpisy zmian/plików nieśledzonych; zachowano pracę użytkownika. Nie wykonywano operacji na indeksie, commitów, reset/clean/restore ani push. Porównano odpowiednie fragmenty fizycznego `C:\_DEV\SportCamHUD_Generic_test\src\ffmpeg\streaming.py`, bez kopiowania całego pliku.

Błąd bazowy: producent GPU łatwo zapełnia kolejkę, kończy się po zaakceptowaniu 120 tokenów i wykonuje `pipe_queue.put_nowait(None)`. Kolejka ma `maxsize=max(8,n_workers*2)`; przy GPU bez Pillow efektywnie 8. Full przerywa normalny drain, uruchamia discard/abort, pozostawia 112 klatek i MP4 bez moov. `_put_frame` sprawdzał tylko cancel i event błędu, bez żywotności writera. Writer przechwytywał wyłącznie OSError/BrokenPipe, tracąc oryginalny wyjątek; inne wyjątki mogły zakończyć wątek niezauważenie. Normalna finalizacja mogła zamknąć stdin mimo żywego writera po join timeout, a close/flush errors były tłumione.

Zmiany tej sesji:

- `src/ffmpeg/streaming.py`.
- `src/ffmpeg/generic_d3d11_exporter.py`.
- nowy `tests/test_streaming_queue_lifecycle.py`.
- niniejszy raport i dowody w `Raporty/GENERIC_QUEUE_P0/`.

Kopie obu źródeł sprzed zadania oraz `task_only.diff` pozwalają odróżnić tę poprawkę od zastanych zmian. Nie edytowano C++, Direct2D, mapy, AMF/QSV/NVENC/MF, DLL produkcyjnej, harnessu ani layoutów. Nie przebudowywano DLL.

## Implementacja i cykl życia

`_PipeQueueProducer` jest tworzony od nowa dla każdego wywołania eksportu, razem z kolejką i eventami. To stan jednego producenta; nie jest współdzielonym API do równoległego zamykania przez kilka wątków.

Normalny koniec:

1. Zwykłe klatki i EOF używają tego samego FIFO, z put(timeout=0.1).
2. Każda iteracja sprawdza zapisany oryginalny wyjątek, failed, cancel, discard, done oraz żywotność writera. Full oznacza ponowienie, nie błąd eksportu.
3. EOF trafia za wszystkimi przyjętymi tokenami. `eof_sent` zapobiega ponownemu wstawieniu; done ustawiane jest dopiero po przyjęciu EOF.
4. `finish()` czeka na rzeczywiste zakończenie writera, sprawdzając cancel/błąd co najwyżej co 0.1 s. Łączny limit enqueue EOF + drain to 60 s; przekroczenie jest błędem i abortem, nigdy sukcesem z utratą ogona.
5. Dopiero po join bez błędu zamykane jest stdin adaptera. Generic wykonuje native encoder finish/flush przed zamknięciem wejścia wideo muxera. Błędy close nie są już tłumione. Jeśli flush rzuca wyjątek, mux otrzymuje close, a wtórny błąd close nie zastępuje błędu flush.
6. Mux jest odbierany do końca; limit oczekiwania na zakończenie procesu po close to 120 s, po nim abort i TimeoutError. Nie zamyka się stdin żywego writera w normalnej ścieżce.
7. Istniejące sprawdzenie returncode, ffprobe i atomowa promocja pliku roboczego pozostały. Niezerowy native finish ustawia `_failed`, więc nawet mux exit=0 nie daje sukcesu adaptera. Istniejący kontrakt rotacji weryfikuje metadane przed powrotem eksportu.

Cancel: producent kończy enqueue bez oczekiwania na pojemność, finish ustawia discard+done. Nie wymaga to dodatkowego sentinela. Żywy writer jest odblokowywany zatrzymaniem procesu przed końcowym join; backlog jest usuwany. Istniejąca gałąź anulowania puli/A-B zachowana; gdy writer jest nadal aktywny, nie próbuje ona blokującego graceful close jego stdin. Cancel nie promuje pliku roboczego do ukończonego wyniku.

Awaria: obie gałęzie writera (z audytem i bez) zapisują oryginalny BaseException przed eventem failed. Producent ponownie zgłasza tę samą instancję wyjątku. Przed cleanupem pamięci writer musi zakończyć pracę; brak dołączenia jest jawnym błędem. Tokeny SHM nieprzyjęte wskutek wyjątku oraz pozostałe w kolejce są zwalniane. W audycie inicjalizowany jest `frame_index=None` także dla zwykłych bytes, żeby diagnostyka nie generowała wtórnego UnboundLocalError.

Restart/retry: żadnego globalnego EOF/eventu/kolejki; każda próba dostaje nowy obiekt. Nie zmieniano planowania zadań, cięć A/B ani segmentów.

## Zakaz CPU fallbacku

W istniejącym `except GenericFallback` dodano kontrolę `TELEM_GENERIC_ALLOW_CPU_FALLBACK` przed rozwiązywaniem presetu CPU:

- `0` (także z otaczającymi spacjami): ponowne zgłoszenie oryginalnego GenericFallback; CPU nie jest uruchamiane.
- `1`: dotychczasowy fallback CPU.
- brak flagi: dotychczasowa polityka domyślna, fallback dozwolony.

Nie zmieniano selekcji enkoderów ani domyślnego zachowania MF. Błędy konfiguracji/uruchomienia GPU HUD nadal propagują się przez istniejącą ścieżkę bez dodawania nowego fallbacku.

## Testy przed MP4

Polecenie (środowisko procesu z `TELEM_GENERIC_DLL_OVERRIDE` do izolowanej DLL poniżej):

```powershell
python -m pytest tests/test_streaming_queue_lifecycle.py tests/test_etap5h_writer_queue.py tests/test_live_av_mux.py tests/test_generic_gpu_hud_integration.py tests/test_export_queue_scheduler_lifecycle.py tests/test_export_queue_lifecycle.py tests/test_generic_d3d11_abi_compat.py -q
```

Wynik: **97 passed in 17.34s**. Log: `GENERIC_QUEUE_P0/tests.log`. Nowy plik: 26 testów/przypadków. Przed włączeniem DLL ten sam rozwijany zestaw miał 78 PASS / 17 SKIP; finalny powyższy wynik obejmuje również rzeczywiste offscreen WARP, bez skipów. Nie uruchamiano pełnego pytest repozytorium; cztery historyczne błędy selekcji AMF/cięć opisane we wcześniejszym raporcie nie były naprawiane ani reinterpretowane.

| Wymaganie | Wynik / mechanizm |
|---|---|
| Pusta kolejka + EOF | PASS |
| Częściowa kolejka + EOF | PASS |
| Pełne 8 tokenów + aktywny wolny writer | PASS; writer blokowany Event, enqueue EOF obserwowane przez Event |
| Producent szybszy od writera | PASS; blokada enqueue, następnie kontrolowane zwolnienie writera |
| Writer z błędem przy pełnej kolejce | PASS; OSError i RuntimeError, zachowana tożsamość wyjątku |
| Cancel przy pełnej kolejce | PASS; producent kończy się przed zwolnieniem zablokowanego write |
| Wielokrotne zakończenie | PASS; idempotentne finish, brak drugiego EOF |
| Writer zakończony przed EOF | PASS; jawny błąd, bez oczekiwania |
| FIFO wszystkich przyjętych klatek | PASS; dokładna lista bajtów, pusta kolejka po zakończeniu |
| Kolejna próba bez starego EOF | PASS; trzy odrębne cykle |
| Pillow / SHM | PASS; zapis bajtów i memoryview, release slotu/view, istniejące testy writera |
| Cancel już po enqueue EOF, w drain | PASS |
| Limit drain | PASS; błąd timeout i deterministyczne odblokowanie/join |
| Flush → mux EOF, także przy błędzie | PASS |
| Native flush failure + mux exit=0 | PASS; adapter zwraca 1 |
| Błąd flush i wtórny BrokenPipe przy close | PASS; zachowany oryginalny błąd |
| CPU fallback 0 / 1 / brak | PASS; negatywne testy wywołują rzeczywistą funkcję streamingu z wymuszonym GenericFallback |
| Istniejący scheduler, lifecycle, LIVE MUX, ABI i GPU HUD | PASS w powyższym zestawie |

Nowe testy nie używają sleep ani losowych opóźnień. Wymuszają backpressure przez Event; wszystkie własne wątki mają skończone timeouty i join.

## Dokładnie jeden rzeczywisty eksport

Użyto istniejącej izolowanej DLL `build/generic_gpu_hud_real_validation/telem_d3d11_generic.dll`, SHA256 `586f89a0b3a8fb5af4b6fc4a56e9f297b3680fe0ceb67f0a94a802c138815253`. Przed uruchomieniem sprawdzono sumę DLL i wszystkich źródeł z jej build manifestu. Produkcyjna DLL nietknięta.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor AMD -Dll C:/_DEV/SportCamHUD-generic/build/generic_gpu_hud_real_validation/telem_d3d11_generic.dll -Video F:/_DEV/BikeRideHUD-amd/Video/GX020079.mp4 -Fit F:/_DEV/BikeRideHUD-amd/Video/GX020079.fit -OutputDir C:/_DEV/SportCamHUD-generic/Raporty/GENERIC_QUEUE_P0/export_120 -MaxFrames 120 -NoDebugDump
```

Rodzic ustawił `TELEM_GENERIC_FORCE_CPU=0`, `TELEM_GENERIC_GPU_TIMING=1`. Harness ustawił GPU HUD, izolowaną DLL, fallback CPU=0 i MF=0. Użyto istniejącego layoutu filmu, bez zmian. Adapter z aktualnego preflightu: AMD Radeon (TM) Graphics, PCI 1002:15e7, LUID 00000000:0000b006, driver 31.0.21925.1001. Początkowy hevc_amf/P010 probe nie przeszedł; obecna polityka wybrała sprawdzony amf_native, bez zmiany wyboru lub override Main10.

Nie wykonywano drugiego eksportu, eksportu Pillow ani naprawiania MP4 po awarii. Referencję Pillow wyłącznie odczytano/dekodowano.

| Sprawdzenie | Rzeczywisty wynik |
|---|---|
| Klatki / pakiety | decoded=120, encoded=120, packets_written=120; ffprobe=120/120 |
| Native flush | finish_rc=0, t_finish=255.14 ms |
| Backend / encoder / HUD | generic_d3d11 / amf_native / GPU_D2D1 |
| Dekoder | D3D11VA; istniejąca kopia powierzchni dekodera na tym sterowniku, bez CPU decode fallbacku |
| Format | HEVC Main 10, yuv420p10le, 3840×2160, 30000/1001 fps |
| Kolory | bt2020 primaries, bt2020nc, arib-std-b67 (HLG), full range |
| Orientacja | display matrix −180° |
| VBR | accepted target/max/VBV=40000/50000/80000 kbps/kbit |
| MP4 | 24 274 976 B, kompletne top-level atomy; moov offset=24 270 113, size=4863 |
| ffprobe / Python / PowerShell | 0 / 0 / 0 |
| Audio | AAC LC 48 kHz stereo z oryginalnego MP4, LIVE MUX copy |
| Synchronizacja | oba strumienie start=0; video=4.004 s, audio=3.989333 s, różnica końców −14.667 ms |
| Pochodzenie AAC | 187/187 payload SHA256 identycznych z pierwszymi 187 pakietami oryginalnego MP4; PTS rosnące |
| Audio pośrednie | 0 plików AAC/M4A/WAV/MP3/FLAC/AC3 w wynikach |
| Pillow workers | 0; log wcześniejszej polityki „4” zastąpiony „0 (Pillow pool skipped)” przed pulą |
| GPU HUD | 15/15 wskaźników, 56 kafli, 1586 pkt trasy, 2 prepared charts, 5 ikon; hud_upload_bytes=0 |
| Błędy kolejki/D2D | brak queue.Full i D2DERR_INTERMEDIATE_TOO_LARGE |
| Zrzuty pełnych powierzchni GPU | wyłączone, dump pusty; istniejący preview tap 960×540 pozostał |
| Osierocone procesy | 0; końcowa lista python/pythonw/ffmpeg/ffprobe = [] |
| Ochrona plików | sumy produkcyjnej DLL, def_layout, źródłowych MP4/FIT/layout bez zmian |

Kontrola kontenera, pakietów audio i sum: `validation.json`, `audio_packets.json`, `protected_hashes_before.json`, `processes_after.json`. Wyniki harnessu: `export_120/summary.json`, `generic_stats.json`, `result.json`, `ffprobe.json`, `exit.txt`; kod rodzica: `powershell_exit.txt`.

W `run.err.log` jest komunikat faulthandlera `Windows fatal exception: code 0xe24c4a02`. Obserwowany proces mimo niego wykonał shutdown begin/complete i zwrócił 0; wrapper potwierdził exit=0 oraz brak dzieci. Nie traktuję tekstu logu jako dowodu awarii procesu, ale nie twierdzę, że stderr jest czysty. Wcześniejsze raporty opisują ten SEH w kontekście mpv/LuaJIT; jego pochodzenia w tej sesji nie diagnozowano ponownie.

## Oględziny i istniejąca referencja Pillow

Z gotowego MP4 zdekodowano klatki **0, 30, 47, 90, 119** w orientacji wyświetlania. Pełne PNG: `frames/selected_01.png` … `selected_05.png`; przeglądy `review_*.jpg`. To dekodowanie gotowego pliku, nie zrzut GPU podczas pomiaru.

Istniejąca referencja: `C:\Test\diag_A_pillow_60\export.mp4`, wskazana w raporcie pakietu testowego o kotwicy mapy. Zawiera 60 klatek; porównano dokładnie dostępne **0/30/47**, bez nowego renderowania. Zestawienia `compare_000.jpg`, `compare_030.jpg`, `compare_047.jpg` pokazują Pillow po lewej i bieżący GPU po prawej.

W pięciu próbkach mapa zachowuje prostokąt przy prawej krawędzi (ROI x=3073..3764, y=468..1159), proste rogi square, efekt pitch 45°, ciągłą czerwoną trasę oraz jasny marker. Nie zasłania wskaźnika pochylenia poniżej. Lean: −2.1°, +3.5°, +4.0°, −0.5°, +0.8°; w trzech wspólnych klatkach zgodny z referencją. Wykresy cadence/HR, prędkościomierz z czerwoną wskazówką i baterie są widoczne. Nie zaobserwowano dodatkowych kopii tekstu/wskazówki ani pozostawionych poprzednich pozycji w tych próbkach. Nie jest to dowód poprawności każdej klatki wszystkich możliwych layoutów.

Pomiar po HEVC i konwersji do RGB, bez nowych progów akceptacji: `visual_metrics.json` podaje max_diff, MAE i different_pixels dla mapy, lean, dolnych charts/gauge i baterii. Dla mapy MAE=18.57/18.14/17.69 (kl. 0/30/47), max_diff=210/213/214, different_pixels=475979/476676/476718 z 477481. Dla lean MAE=1.84/2.52/5.10. Treść mapy, rasteryzacja i szczegóły glifów nie mają parytetu pikselowego. Nie przypisuję wszystkich różnic kompresji. Kod renderera nie był zmieniany w tej sesji.

Dla klatek 90/119 brak tej samej klatki w istniejącej 60-klatkowej referencji: porównanie Pillow **NOT TESTED**; oględziny aktualnego MP4 wykonane.

## Wydajność, izolacja i ograniczenia

Harness: export_wall=11.32 s, pipeline_fps=17.2, session_fps=10.6. To pojedynczy krótki przebieg obejmujący finalizację, nie benchmark optymalizacji. Nie porównuję go jako równoważnego wyniku z wcześniejszym uszkodzonym eksportem 112/120.

Wspólna poprawka transportu obejmuje także klasyczny Pillow. Testy SHM/bytes, audytu, scheduler/lifecycle i LIVE MUX przechodzą. Nie zmieniono wyboru ani konfiguracji AMD Native, Intel QSV, NVIDIA NVENC i MF; nie uruchamiano ich sprzętowych eksportów. Realne cancel/retry w GUI i po cięciach A/B: **NOT TESTED sprzętowo** w tej sesji (limit jednego eksportu); kolejka/protokół i istniejący scheduler sprawdzone jednostkowo. Arbitralny hang sterownika wewnątrz synchronicznego native finish/terminate nie jest objęty dowodem testów Python; timeouty producenta nie przerywają samego wywołania DLL.

Składnia / scoped `git diff --check` z `core.whitespace=cr-at-eol`: PASS. Pełny pytest repo, pełny parytet pre-encode, odsłuch i subiektywna synchronizacja zdarzeń A/V, referencja Pillow dla 90/119 i fizyczne NVIDIA/Intel: **NOT TESTED / NOT PROVEN**, odpowiednio. Synchronizacja kontenera, PTS i pochodzenie pakietów AAC są potwierdzone pomiarem.

**Wynik końcowy: P0 naprawy kolejki, EOF, blokady fallbacku i finalizacji pojedynczego AMD eksportu — PASS. Pełny parytet wszystkich rendererów i konfiguracji — NOT PROVEN.**
