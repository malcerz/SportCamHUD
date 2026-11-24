# P10.7 — anomalia wydajności Intel Generic AUTO RECTS

**Status testów: PASS. Decyzja dotycząca patcha: READY FOR MAIN INTEGRATION**, z zakresem dowodów ograniczonym do tej pary kontrolnej i tego scenariusza. AUTO nie było wolniejsze w porównywalnych bieżących warunkach: 25,51 wobec 25,35 FPS steady dla ręcznego RECTS. Przyczyna niższej mocy i wcześniejszego spadku FPS nie została ustalona; nie jest to dowód braku regresji w każdych warunkach ani zgoda na automatyczne zastosowanie patcha w innym repozytorium.

## Istniejące przebiegi

| Miara | P10.5 ręczny RECTS | P10.6 AUTO RECTS |
|---|---:|---:|
| Kolejka Start → DRAINED | 34,673 s | 46,137 s |
| Start → pierwszy ukończony krok oznaczony jako encoded | 4,822 s | 5,261 s |
| Steady, 999 odstępów między pierwszym i ostatnim krokiem | 33,91 FPS | 24,85 FPS |
| Średnia/max moc SoC Level Zero | 28,81/41,37 W | 15,97/34,68 W |
| Krok Python p50/p95 | 29,74/35,66 ms | 39,05/52,72 ms |
| Łączny czas API decode / HUD upload / composite | 941,69 / 1595,64 / 221,59 ms | 2188,02 / 2705,90 / 462,98 ms |
| Łączny czas encode send / write | 25041,59 / 528,03 ms | 32305,80 / 1127,96 ms |
| Otwarcie DLL / finish | 470,89 / 67,38 ms | 803,07 / 31,12 ms |

Liczniki etapów mogą się nakładać i nie są niezależnymi udziałami całego czasu. Pierwsza klatka to znacznik ukończonego kroku, nie osobny znacznik pierwszego pakietu. W obu starych testach to samo źródło `C:\GoPro\2026-11-02\GX010418.MP4`, ten sam SHA layoutu `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`, GPMF bez FIT, QSV Main10 HLG, BALANCED TU4, 40/50 Mbps, Pillow, LIVE MUX, 9 tych samych rects, 8 773 484 544 B uploadu HUD, 67/67 podglądów co 15 klatek. SHA całego MP4 i obrazu zgodne, jak w P10.5/P10.6. Brak danych historycznych o zasilaniu, temperaturze i zegarach; nie można odtworzyć warunków z samych średnich mocy. Zapisane przedziały i percentyle kroków dowodzą spowolnienia pętli, ale nie ujawniają pełnej serii odstępów każdej klatki.

Harness P10.5 i P10.6 jest identyczny bajtowo w treści; obie wersje używały tego samego monitora Level Zero, nominalnie 2 Hz (67 vs 89 próbek, różna długość okna). P10.5 wykonał wymuszoną walidację na zimnym cache przy starcie, P10.6 — walidację w tle przed Start i odczyt cache 0,41 ms. Brak dowodów na zmianę liczby wątków Pillow, buforów lub kolejki między tymi przebiegami; ich pełne stany nie zostały zapisane, więc całkowitej identyczności tych parametrów dowieść nie można. PREVAL po zakończeniu nie wykonywał pracy w pętli. Różnica w cache nie tłumaczy wolniejszej pętli P10.6: AUTO nie wykonywał wówczas synchronicznej walidacji, a ręczny P10.5 walidował na zimno.

## Warunki i kontrolowane A/B

Dwa eksporty 1000 klatek przez rzeczywistą kolejkę, ten sam zewnętrzny harness i identyczna diagnostyka, kolejno A następnie B. Przed startem każdego potwierdzono `TELEM_MAX_FRAMES=1000`, efektywny limit 1000 także wrapperem przed DLL, zakończoną walidację cache, brak procesów python/ffmpeg/ffprobe wskazujących na inny eksport, ten sam hash layoutu i zasilanie. GetSystemPowerStatus: AC podłączone, 79%, BatteryFlag=1 (wysoki poziom; flaga ładowania 8 nieustawiona); Win32_Battery wcześniej podał 78%, BatteryStatus=2 (zasilanie sieciowe, nie potwierdza aktywnego ładowania). Plan `8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c`, „Wysoka wydajność”. W obu: Intel Iris Xe, hevc_qsv, RECTS 9/26,37%, Pillow, 4K Main10 HLG, 40/50 Mbps, podgląd 960x540 co 15 klatek, bez CPU fallback, źródło i layout powyżej. W A `TELEM_GENERIC_HUD_RECTS=1`, w B zmienna nieustawiona; GPU HUD nieustawiony. A: `explicit_validated cached=True`; B: `auto_intel_hevc_qsv_pillow_validated cached=True`.

| Miara | A wymuszony RECTS | B AUTO RECTS |
|---|---:|---:|
| Start → pierwszy ukończony krok | 7,151 s | 5,328 s |
| Start → QUEUE DRAINED | 47,307 s | 45,044 s |
| Steady, 999 odstępów | 25,35 FPS | 25,51 FPS |
| Całe zadanie, 1000 / czas kolejki | 21,14 FPS | 22,20 FPS |
| SoC średnia / max, 87 próbek | 11,97 / 13,33 W | 11,99 / 13,15 W |
| Krok p50 / p95 | 36,92 / 51,76 ms | 36,99 / 49,90 ms |
| Suma decode / HUD upload / composite | 1937,2 / 2446,5 / 764,2 ms | 2504,2 / 2434,0 / 397,9 ms |
| Suma encode send / write | 31955,5 / 1062,2 ms | 31847,4 / 1039,7 ms |
| DLL open / finish | 529,9 / 35,4 ms | 487,8 / 46,7 ms |

Przed eksportem A kolejka musiała czekać na przygotowanie mapy około 1,7 s; czasy całego zadania nie izolują więc kosztu trybu RECTS. Różnica 0,16 FPS steady przy pojedynczej parze i stałej kolejności nie jest precyzyjnym pomiarem przewagi. Oba niższe wyniki przy około 12 W i znacznie szybszy P10.5 przy 28,81 W są zgodne z korelacją mocy i wydajności, ale z czterech nierandomizowanych przebiegů nie wynika, czy niższa moc była przyczyną, skutkiem obciążenia lub innego stanu systemu. Nie udowodniono thermal ani power throttlingu.

Dodatkowy monitoring Windows WMI, o tej samej konfiguracji w A/B, wykonywał próbę mniej więcej co 2–3 s, z narzutem na oba testy. W oknie pętli było 15/14 próbek. `ProcessorFrequency` raportował stałe 2408 MHz w obu; nie uznano tego za bieżący zegar każdego rdzenia. `PercentProcessorPerformance` średnio 60,1% A i 55,3% B, a `PercentProcessorUtility` 18,3% i 16,6%; są to liczniki Windows, nie bezpośredni pomiar zegara CPU. Maksymalne dla pojedynczego zgłoszonego procesu/enginu wykorzystanie 3D miało średnią 77,1%/84,0% i szczyt 89%/93%; VideoDecode średnio 20,9%/22,1%, szczyt 27%/31%. Nie sumowano silników jako całkowitego GPU. Brak aktywnego licznika VideoEncode nie dowodzi nieużywania QSV. Bieżąca częstotliwość GPU: NOT AVAILABLE. Temperatura: NOT AVAILABLE (WMI thermal zone: Access denied bez podnoszenia uprawnień). Sygnały ograniczenia thermal/power: NOT AVAILABLE. Dokładne chwilowe zegary CPU: NOT AVAILABLE. Innych eksportów nie było; monitor nie mierzył pełnej historii aktywności wszystkich konkurencyjnych procesów i nie wyklucza krótkich zakłóceń.

Każdy test zgłosił `done`, `finish_rc=0`, 1000 zdekodowanych, zakodowanych i zapisanych pakietów oraz 67/67 podglądów bez błędów. Pobrany gotowy MP4 w A i B ma ten sam SHA-256 `29c7726d513a85df4e853eb9061ac132c2df073dfbb31aba74b20de03f5e3d6e`, co w pełni zdekodowany i zweryfikowany MP4 P10.5 RECTS. Niezależne `ffprobe -count_packets` w harnessie widziało 1000 pakietów wideo i AAC. P10.5 zweryfikowało 1000 klatek, Main10 HLG, AAC, PTS/DTS, orientację i pełny decode identycznego pliku. Oba procesy zakończyły się exit 0; `registry empty`, `shutdown complete`, brak pozostałych procesów ffmpeg/ffprobe/python po testach.

## Wniosek i patch

W analizowanym kodzie `select_generic_hud_rects` jest wywoływany raz przed utworzeniem potoku w `src/ffmpeg/streaming.py:2418`; nie ma dodanej przez AUTO powtarzanej walidacji dla każdej klatki. Przy trafieniu cache pobranie wymaga krótkiej blokady cache, nie oczekuje na wątek walidacji; przy braku cache bez czekania przełącza na FULL_CANVAS. Kod może mieć inne istniejące blokady i koszty, których te testy nie mierzą. W parze kontrolnej nie stwierdzono dodatkowego kosztu AUTO w steady. Nie można kategorycznie wykluczyć małej regresji lub regresji poza przetestowanym scenariuszem.

Patch `C:\_DEV\SportCamHUD\Raporty\P10_6_INTEL_AUTO_RECTS.patch` obejmuje jeden moduł: wybór AUTO Intel `0x8086/hevc_qsv`, sprawdzenie kwalifikacji w istniejącym asynchronicznym workerze i komunikat o przyczynie; nie zmienia rendererów, DLL, QSV ani FFmpeg. Przed integracją należy sprawdzić zgodność patcha z aktualnym stanem głównego repozytorium i uruchomić tam właściwe testy; repozytorium AMD nie było dotykane. Artefakty, logi, liczniki i dokładne warunki A/B: `C:\_DEV\P10_7_Performance_20261120\`. Pliki mogą zawierać dane lokalizacyjne. Potwierdzenie ntfy zapisano obok raportu.
