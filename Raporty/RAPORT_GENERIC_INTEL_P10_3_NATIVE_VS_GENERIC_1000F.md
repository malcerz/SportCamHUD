# P10.3 — Intel Native vs Generic, 1000 klatek

**STATUS: BLOCKED dla pełnego, równoważnego benchmarku; PASS dla obu eksportów i walidacji plików.** Powstały dokładnie dwa kompletne pliki po 1000 klatek, oba zadania `done`; jednak nie zarejestrowano porównywalnego wykorzystania CPU/GPU, czasu rasteryzacji Pillow i wspólnej definicji steady/drain. Rzeczywista kadencja podglądu oraz dodatkowy runtime guard Intel różniły obciążenie. Nie można z tych pojedynczych przebiegów wyprowadzić wiarygodnej przewagi ani przyczyny różnicy szybkości.

## Limit, środowisko i metodologia

Przeczytano P10.2. Przed startem Intel wykonano wyodrębnione z rzeczywistego AST produkcyjnego `export_intel_native_d3d11` instrukcje `env_max_frames` i `min(total_frames, int(env_max_frames))`: przy środowisku `TELEM_MAX_FRAMES=1000`, wartości wejściowej 5649 i FPS 30000/1001 dały dokładnie **1000** i 33,366667 s (`preflight.txt`). W działającym wątku rzeczywistej kolejki procesowy, zewnętrzny guard wykonał się po obliczeniu limitu, PRZED inicjalizacją DLL: `[P10.3 RUNTIME LIMIT] env= 1000 total_frames= 1000 before native init`. Warunek błędny lub pominięty przerwałby ścieżkę przed inicjalizacją. To nie zmiana plików aplikacji, ale Python tracing tylko w Native; koszt instrumentacji nie jest znany.

Generic dostał `max_frames=1000` przez harness w rzeczywistej `_start_render`, dodatkowo proces `TELEM_MAX_FRAMES=1000`; jego log potwierdza `frames=1000/1000`, a statystyka native Generic `frames_decoded=1000`, `frames_encoded=1000`, `packets_written=1000`, `finish_rc=0`. Intel flush: accepted=1000, encoded=1000, flush_ok=1, sync_errors=0, drain_timeout=0. Oba FFprobe `nb_read_frames=1000` i oba GUI queue `job_status=done`, exit 0.

Jeden przebieg na backend, kolejno Native, Generic; bez innych eksportów. Pochodny skrypt `C:\_DEV\P10_3_1000F_20261120\queue_1000.py` bazuje na P10.1/P10.2 i przekazuje rzeczywiste opcje do prawdziwego GUI i kolejki. Izolowane konfiguracje o identycznym SHA-256 `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`, obie próby bez FIT/GPX, GPMF, ten sam 4K plik `C:\GoPro\2026-11-02\GX010418.MP4`, Full HUD, HEVC Main10 HLG, BALANCED TU4, 40M target / 50M max, LIVE MUX AAC i target podglądu 960x540/2 FPS. `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`; Intel używa ścisłej ścieżki sprzętowej. Native log `intel_native`, Generic `generic_d3d11`/`hevc_qsv`, adapter Iris Xe. System Intel i7-1265U, driver 32.0.101.7085; bez roli administratora. Intel DLL SHA-256 `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106`; Generic DLL `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`.

Podglądu nie udało się wyrównać co do klatki bez zmian kodu produkcyjnego: Generic faktycznie indeksy 0,15,… (67 dostarczonych), Intel tap zależny od czasu i postępu (np. 1, 20, 41; dalszy odstęp zależny od szybkości). Izolowane katalogi, sekwencyjność i pojedyncze wykonanie nie dowodzą jednakowego stanu wszystkich cache, obciążenia systemu, temperatury ani pełnej równości obrazu HUD. Obrazy w `export_preview.png` obu wariantów pokazują te same grupy wskaźników, mapę i obraz; wizualnie podglądy różnią się jasnością — nie dowodzi to samodzielnie różnicy wyjściowego HDR, bo ścieżki podglądu są różne. Nie wykonano rygorystycznego parytetu klatek przed kodowaniem.

## Tabela pomiarów

| Metryka | Intel Native | Generic | Zakres / zastrzeżenie |
|---|---:|---:|---|
| Klatki finalne | 1000 | 1000 | FFprobe count_frames i statystyka potoku |
| Start kolejki → pierwsza klatka | 4,160 s | 6,875 s | Native QPC od znacznika kolejki do `[INTEL FIRST ENCODED]`; Generic epoch od znacznika kolejki do pierwszego zakończonego kroku `tg_pipeline_step`, nazywanego w logu pierwszą klatką; granice nie są identycznie instrumentowane |
| Start kolejki → `QUEUE DRAINED` | 37,352 s | 41,056 s | identyczne punkty logu, obejmują finalizację; pojedyncze przebiegi z opisanymi różnicami |
| 1000 / czas do `QUEUE DRAINED` | 26,77 FPS | 24,36 FPS | jednakowa definicja całego zadania; obserwacja, nie dowód trwałej przewagi |
| Czas pętli | 35,680 s | 33,546 s | Native `frame_render_seconds`; Generic pierwsze–ostatnie `tg_pipeline_step` (999 odstępów), inne granice, nie porównywać wprost |
| Steady | brak równoważnego pomiaru | 29,78 FPS | Generic 999 odstępów; Native `render_fps=28,03` ma inną definicję i nie jest steady |
| Finalizacja / flush | 0,377 s / 0,000774 s | niedostępna cała finalizacja / 0,062 s native finish | osobne definicje; dla Generic nie wyprowadzono FPS drain z niepełnej granicy |
| Przygotowanie HUD przed kolejką | 1,52 s | 1,48 s | log `PROJECT HUD DATA PREPARE`, nie obejmuje całego startu |
| Otwarcie | init Native 0,248 s | otwarcie potoku 0,594 s | zakresy nieidentyczne; nie wyprowadzać przewagi |
| SoC moc średnia/max | 15,01 / 19,03 W | 14,96 / 19,41 W | Intel Level Zero Package SoC/RAPL, 72/79 próbek; nie osobna moc GPU |
| Średnie CPU/GPU | NOT MEASURED | NOT MEASURED | liczniki nie zostały zapisane dla obu pełnych przebiegów; nie szacować |

Dodatkowe wewnętrzne dane, których nie wolno sumować ani porównywać bez walidacji zakresów: Intel HUD wait 2,725 ms/frame, upload 1,629 ms/frame, VP blit 1,675 ms/frame, QSV sync 31,841 ms/frame i slot wait 25,007 ms/frame; mogą się nakładać. Generic suma HUD upload 5989,0 ms/1000, kompozycja 340,7 ms/1000, encode-send 22778,4 ms/1000 i encode-receive 66,7 ms/1000; te czasy nie są równoważne licznikom Intel i mogą obejmować oczekiwanie. Oddzielnej rasteryzacji Pillow, długości kolejki i faktycznego wykorzystania powierzchni Generic nie zmierzono. Native max pending surfaces=8 i 4 workery; Generic 3 workery. Przygotowania HUD są wspólne, lecz nie identyczne.

## Architektura i możliwe wykorzystanie

- Native: `PaintBoundsTracker` / MultiRect, `intel_native_pipeline_step_regions`, DirectSHM, 4 workery, prefetch/VP ring i QSV async; w tym biegu rzeczywisty `MULTIRECT_UPLOAD`: 999 częściowych i 1 pełny upload, średnio **3,49 MB/klatkę**, 7,79 regionu/klatkę. Generic też zawiera ścieżkę prostokątów, lecz dla Intel wybrał `FULL_CANVAS`: **33 177 600 B/klatkę**, łącznie 33 177 600 000 B. Różnica wolumenu jest faktem tego przebiegu; jej wpływ na końcowy FPS i koszt Pillow nie został osobno zmierzony.
- Oba backendy dekodowały D3D11VA i korzystały z GPU do kompozycji i kodowania. Generic zgłosił `zero_copy_decode=1`, `zero_copy_encode=1`; Native `decode_to_vp_cpu/gpu_copies=0`, lecz `DIRECT_VP_SURFACE` zwróciło `0x80070057` i wymusiło **1000 kopii GPU VP→encoder**. Nie ustalono, czy to wąskie gardło.
- Native ma jawne statystyki sync/flush i max 8 pending surfaces. Generic zakończył finish_rc=0, ale nie udostępnia w tym wyniku tych samych liczników kolejek/surfaces. Oba posiadają przygotowanie telemetrii/HUD oraz podgląd GPU i LIVE MUX. Nie należy konstruować odpowiedników od zera.
- Najbardziej konkretnym kandydatem do wykorzystania jest istniejąca polityka Native PaintBoundsTracker/MultiRect i obsługa starych/nowych regionów w Generic po weryfikacji zgodności ABI i poprawności warstw; DirectSHM i kontrolowane oczekiwanie na powierzchnie są kolejnymi istniejącymi mechanizmami do analizy. Nie ma wystarczających dowodów, by wskazać rzeczywistą przyczynę obserwowanej różnicy czasu kolejki.

## Walidacja i procesy

Oba procesy kolejki i harnessów exit 0. FFprobe `-count_frames` i pełny FFmpeg `-xerror` decode wideo i audio do null: oba **exit 0**, puste logi błędów. Oba: 3840x2160 Main10 `yuv420p10le`, `bt2020/bt2020nc/arib-std-b67`, 1000 klatek, 33,366667 s, 1564 pakiety AAC, audio 33,365333 s, początki PTS=0, różnica końców −1,334 ms. Wszystkie pakiety mają PTS/DTS, PTS rosną bez duplikatów, DTS ściśle rośnie. Hash pierwszych 33 sekund zdekodowanego audio źródła i obu wyników identyczny `c471578602337158bc2354a610b62de074886f6de3c4e4c22c281957231df86e`. LIVE MUX AAC jest potwierdzony logiem Generic i `audio_live_mux=true` Native; bez plików pośrednich audio/wideo. Video bitrate wg FFprobe Native 41,071 Mb/s, Generic 41,293 Mb/s, VBR 40M/50M zaakceptowane. Obie macierze zgłaszają obrót −180°, ale ich wartości translacji różnią się; obrazy podglądu pokazują prawidłową orientację, nie wykonano pełnej weryfikacji we wszystkich odtwarzaczach.

Logi wykazują `registry empty` i `shutdown complete`; uruchomione procesy i dzieci nie pozostały. Pliki wynikowe i logi w `C:\_DEV\P10_3_1000F_20261120\native` i `...\generic`; mogą zawierać dane prywatne. Żadnych zmian w kodzie produkcyjnym, DLL, FFmpeg, sterownikach ani operacji Git.

## Następne działania — maksymalnie dwa

1. Przy osobno zleconym powtórzeniu wyrównać faktyczną kadencję podglądu i bezpieczny preflight bez różnic w runtime tracingu, zarejestrować CPU/GPU i wspólne znaczniki pierwszej/ostatniej zakodowanej klatki oraz drain; powtórzyć kontrolowane przebiegi po ustabilizowaniu cache i temperatury.
2. Przeanalizować możliwość użycia istniejącej Native polityki MultiRect/DirectSHM w Generic i dopiero po pomiarze czasu Pillow/upload sprawdzić poprawność starego i nowego obszaru, Z-order, map, rotacji i przezroczystości.
