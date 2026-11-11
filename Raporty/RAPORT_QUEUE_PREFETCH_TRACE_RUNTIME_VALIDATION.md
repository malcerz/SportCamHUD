# P1 — walidacja runtime trace kolejki i prefetchu

**PARTIAL.** Eksport, przełączniki, pobieranie kontrolowanego kafelka i równoległy zapis przy limicie przeszły. Generic na RTX raportował qp_samples=0, więc wartości QP w tej ścieżce nie potwierdzono. Krótkie próby nie rozstrzygają małych różnic FPS. Porównanie obrazu mapy obejmuje piksele pobranego kafelka po odczycie z cache, nie pełną kompozycję mapy.

## Eksport

Kanoniczny tools/queue_restart_harness.py, para GX010427.MP4 i 2026-11-05_14-52-37.fit z poprzedniego raportu NVIDIA. 300 klatek, 5M, podgląd, izolowane APPDATA/LOCALAPPDATA i osobne kolejki. Artefakty i logi w J:\pip\tmp\telem-trace-runtime-fpn96ebe. Wszystkie wiersze oznaczają enqueue/run/ffprobe rc=0, kolejkę done i 300 pakietów wideo.

| Przebieg | Stan trace | FPS kolejki |
|---|---|---:|
| nv_off | OFF, scratch bez plików | 105,49 |
| generic_off | OFF, scratch bez plików | 44,35 |
| nv_on | ON, wspólny plik | 98,98 |
| generic_on | ON, wspólny plik | 41,02 |
| nv_back | powrót OFF, scratch bez plików | 110,99 |
| nv_cap_on | ON, równoległy test limitu | 107,26 |
| generic_cap_on | ON, równoległy test limitu | 41,83 |

Wszystkie MP4 to HEVC Main10/HLG, AAC LC, rotacja -180°. Logi pokazują LIVE MUX audio=copy, VBR i W/Wh. NVIDIA raportuje QP i podgląd, Generic ma podgląd post-composite (20 dostarczonych klatek w generic_off), a w logu końcowym qp=None. Hash wideo liczony bez zapisu pliku pośredniego. NVIDIA: db3efc31d6351b0bee777de3ef4007b95ee07749dc4a5fb936d00615280acc9f, również zgodny z wcześniejszym dymnym 109,09 FPS. Generic: 0cd48da60d3ef750199181fa040bc173d59a780e1c88114c121e63ffe2bc9516 we wszystkich trzech próbach. Brak porównywalnego wcześniejszego pomiaru Generic sprzed zmiany.

## Prefetch i zapis równoległy

Prawdziwy worker i cache SQLite pobrały po jednym PNG z lokalnego HTTP w trybach OFF, ON i przy 2 MiB. Test kontrolował listę jednego kafelka, URL i uprawnienie dostawcy do prefetchu. OFF nie utworzył scratch. ON miał rekordy schedule, prefetch_job_start i prefetch_job_complete. Przy pełnym limicie plik zachował 2 MiB, a prefetch nadal pobrał kafelek. Piksele odczytane z cache we wszystkich trybach były identyczne z PNG serwera. Pierwsze próby testu zakończyły się odpowiednio na polityce OSM i błędnym traktowaniu obiektu Image jako bajtów. Końcowa próba rc=0 w map_final.log.

Poprzednie blokady chroniły tylko wątki jednego procesu. Współbieżne sprawdzenie rozmiaru i zapis mogły przekroczyć limit. Zmodyfikowano src/gui/export_queue.py i src/gui/map_prefetch.py oraz dodano src/gui/diagnostic_trace.py. Nieblokująca blokada pliku obejmuje rozmiar, nagłówek CSV i zapis. W razie zajętości szczegółowy rekord może zostać pominięty, aby kolejka i prefetch nie czekały. Przy 4096 B wolnego miejsca dwa równoległe eksporty ukończyły się z kodem 0. 16 nowych rekordów w cap_tail.txt było kompletnych. Plik końcowy miał 8 388 512 B, limit 8 388 608 B. Test równoległy dotyczył kolejki. CSV używa tej samej blokady, a jego limit sprawdzono osobno w rzeczywistym prefetchu.

## Scratch i regresja

Repozytoryjny scratch przy pierwszym odczycie, już podczas pierwszego OFF, miał 137 plików i 138 380 286 B. Po eksportach miał 137 plików i 138 380 298 B. Istniejący gui_nvidia_runtime_snapshot.json aktualizuje osobna ścieżka eksportera NVIDIA używająca absolutnej ścieżki repo. Szczegółowe trace kolejki i CSV prefetchu wytworzone podczas prób ON znalazły się w izolowanym katalogu. Plików scratch nie usuwano. Kontrola procesów według identyfikatora katalogu testów nie wykazała pozostałych python/ffmpeg/ffprobe. Regresja kolejki po zmianie: 36 PASS, rc=0 (pytest.log). SHA256 produkcyjnej NVIDIA DLL: 41e32460a06ee6608437c5f8dae4a14b68b96b0374a9ef147609794c4a19b0f7.
