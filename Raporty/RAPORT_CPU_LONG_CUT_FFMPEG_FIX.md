# CPU — długie wycięcia A–B / FFmpeg

Data: 2026-11-12. Repozytorium: `C:\_DEV\SportCamHUD-generic`, `main`, HEAD `e8d1fe5`.
Bez commit/push. Zachowano zastane, niezacommitowane zmiany GUI, HUD i eksporterów.

## Status

**PASS — kryterium CPU / 4864 klatki z długim wycięciem, HUD, audio i finalizacja MP4.**
Regresja sprzętowa NVIDIA/Intel: **NOT TESTED**. Nie oznacza to potwierdzenia poprawności na tych GPU.

## Dane i stan początkowy

Użyto dokładnie pary wskazanej przez użytkownika (odstępstwo od domyślnego benchmarku jawnie zapowiedziane przed testem):

* `D:\GoPro\TEST\GX010305.MP4` — 8 067 890 035 B, HEVC Main10 HLG, 3840×2160, 30000/1001, 42012 klatek, 1401,8004 s.
* `D:\GoPro\TEST\Poranna_jazda_na_rowerze.fit`.
* Bieżący `def_layout.json`, bez zmiany wyglądu wskaźników; izolowana konfiguracja harnessu.

Zachowane przedziały klatkowe: **[0,1341)** oraz **[38489,42012)**.
Wycięcie czasu źródła: **[44,744700;1284,249633333)**, czyli 1239,504933333 s.
Wyjście: **4864 klatki**, **162,295466667 s**, CPU libx265 Main10 HLG, profil balanced/faster, ABR **5 Mb/s**, **854×480**.

Przeczytano `RAPORT_AVIDEMUX_STYLE_CUT_EDITOR.md`; nie przyjęto jego PASS jako dowodu dla tego przypadku.
Pliku `20260921-0630.log` nie odnaleziono w repozytorium ani obok wskazanego materiału. Przyczynę odtworzono nowym rzeczywistym pomiarem, a nie samym wnioskowaniem ze starego opisu.

## Potwierdzona przyczyna

`select` działa **po dekoderze**. Przeniesienie go przed overlay poprawia parowanie HUD, ale nie eliminuje dekodowania odrzucanych klatek.
W pomiarze starego mechanizmu FFmpeg zatrzymał wynik na **1341** podczas dekodowania usuniętych 20 minut; proces był aktywny.
Cały przebieg zdekodował **42012** klatek, odczytał około **8,068 GB** i oddał 4864 klatki.
Sam decode/select/scale do null zajął **932,733 s** (`bench: rtime`); to nie jest czas kompletnego eksportu x265/HUD.

Dokładna komenda pomiaru (PowerShell przekierował stdout/stderr do `baseline_decode.log`):

```text
runtime/common/ffmpeg/ffmpeg.exe -nostdin -hide_banner -loglevel verbose -benchmark -threads 4 -i D:\GoPro\TEST\GX010305.MP4 -an -vf "select='lt(n,1341)+gte(n,38489)',scale=854:480" -fps_mode passthrough -f null NUL
```

W benchmarku użyto celowo dokładnego warunku klatkowego zamiast dawnego `between(t,...)`, aby porównać tę samą liczbę 4864 klatek. Dawny `between` ma dodatkowo obie granice domknięte, co może usunąć pierwszą klatkę za cięciem. Nowa ścieżka nie zależy od porównań zmiennoprzecinkowego `t` na granicy.

Zastany kod wydłużał timeout SHM o `4 * longest_cut`. To maskowało brak konsumpcji HUD podczas dekodowania luki. CPU używa teraz stałego timeoutu **30 s**, bez uzależniania go od długości wycięcia.

## Implementacja

Zmiany tej pracy:

* `src/ffmpeg/kept_segments.py` — plan segmentów, wejściowe seek, dokładny graph obrazu/audio.
* `src/ffmpeg/command_builder.py` — CPU z wycięciami konsumuje plan seek; poprawne indeksy HUD i opcjonalnego wejścia GPMF. CPU nie może po cichu wrócić do `select` bez planu.
* `src/ffmpeg/streaming.py` — integracja planu, diagnostyka SHM/FFmpeg, bezpieczne uzupełnianie zadań HUD, plik tekstowy graphu przy długiej komendzie Windows.
* `tests/test_cpu_seek_segments.py` — rzeczywisty FFmpeg, bezstratne porównanie klatek, numery źródłowe zakodowane w HUD, audio, dwa różne MP4, 20 cięć, brak audio i brak wycięć.
* `tools/cpu_long_cut_gui_probe.py`, `tools/cpu_seek_decode_benchmark.py` — powtarzalne próby akceptacyjne i pomiary.

Plan zaczyna się od `ExportRanges`, `kept()` i tego samego `VideoTimeline.subset_excluding`, którego używa `prepare_export_view`.
Przedziały dzielone są przy granicach MP4. Liczba klatek i zaokrąglenie lokalnego początku są wspólne z przygotowanym HUD.
Każdy zachowany segment jest osobnym wejściem oryginalnego MP4 z dokładnym wejściowym `-ss`, ograniczonym `-t` i programowym dekoderem.
Seek ma osłonę 1/4 klatki przed docelowym czasem, aby zapis dziesiętny nie przeskoczył żądanej klatki.
FFmpeg wykonuje dokładny seek z niezbędnym preroll GOP; `trim=end_frame=N` ustala liczbę zachowanych klatek.

Obraz skaluje się istniejącym filtrem osobno dla segmentów, następnie łączy filtrem **concat po dekodowaniu**, przed overlay.
To nie jest concat demuxer z przybliżonymi granicami GOP. Nie powstają pośrednie MP4 ani pliki audio.
Jeden końcowy x265 i jeden mux MP4 obejmują wszystkie segmenty.

Po `concat` przywracana jest dokładna podstawa czasu **1001/30000** i `setpts=N`.
Mikrosekundowa podstawa czasu samego concat powodowała w pierwszym teście opóźnienie HUD; test znacznika wykrył błąd i po poprawce porównuje pełny numer źródłowy każdej klatki, nie tylko ich liczbę.
Zachowano `overlay=shortest=1`; ostatnia klatka również podlega porównaniu.

Audio pochodzi bezpośrednio z oryginalnych MP4, jest przycinane filtrem `atrim`, normalizowane do 48 kHz stereo, uzupełniane ciszą tylko przy braku/krótszym audio i łączone w tym samym procesie.
Liczba próbek segmentu to różnica **zaokrąglonych pozycji skumulowanych** na osi wyjścia, nie suma osobno zaokrąglonych długości.
Usuwa to kumulację próbek wykrytą w teście 20 krótkich cięć. Audio kodowane jest raz do AAC 192 kb/s.

HUD nie jest regenerowany na połączeniach. Dotychczasowy indeksowany widok przygotowanego modelu, workerzy i transport SHM pozostają aktywne w jednym eksporcie.
Uzupełnianie zadań CPU nie czeka na wolny slot, kiedy w tym samym wątku trzeba jeszcze odebrać zakończone zadania HUD.

## Diagnostyka

* `[CUT SEEK]`: removed/kept, plik, numer segmentu, pozycja seek, lokalne klatki źródła i zakres wyjścia.
* `[CUT DECODE]`: rzeczywista pierwsza/ostatnia klatka segmentu, numer źródłowy i wynikowy oraz czas od uruchomienia odbioru FFmpeg.
* `[CUT PROGRESS]`: segment faktycznie osiągnięty przez enkoder.
* `[CUT FFMPEG]`: liczby dekodowanych klatek i odczyty/seek FFmpeg.
* `[SHM WAIT]`: po 5 s i co 5 s stan odbiorcy, PID i ostatni progress/log; czas wznowienia po oczekiwaniu.
* Zakończony FFmpeg jest wykrywany przez `poll()` i zgłaszany z kodem wyjścia oraz ostatnimi komunikatami. Anulowanie ma osobny komunikat i istniejącą ścieżkę terminate/join.

Brak postępu przy żywym FFmpeg jest oznaczony jako oczekiwanie producenta i **podejrzenie** seek/stall/deadlock, nie arbitralnie pewny deadlock.
Log granic pokazuje całkowitą latencję wejścia do dekodowania, nie czysty czas samego systemowego wywołania seek.
Nie deklarujemy, że bez dodatkowej instrumentacji wnętrza FFmpeg można zawsze bezbłędnie odróżnić zajęty dekoder od dowolnego deadlocku.
Diagnostyka jest inline. Eksperymentalna boczna gałąź wybierająca tylko klatki graniczne blokowała bounded HUD pipe; została usunięta i nie występuje w rozwiązaniu.

## Wyniki rzeczywiste

Pierwszy pełny eksport z FIT i rzeczywistym HUD/workerami SHM:

| Sprawdzenie | Wynik |
|---|---|
| CPU, 480p, ABR 5M | 4864 klatki; 271,87 s ściennie |
| Wideo / audio | 162,295467 / 162,295479 s; różnica 12 µs |
| Przejście granicy dekodera | 75,520 → 76,991 s: 1,471 s |
| Pierwszy zakodowany progress po granicy | 1345 klatek przy 78,698 s |
| Zawartość obrazu | 4864/4864, najlepszy lag 0 klatek, korelacja średniej luminancji 0,9963 |
| Audio | lag obwiedni 0 ms; korelacja 0,9983 |
| Pakiety | rosnące DTS, unikalne PTS, wideo 4864, audio 7609 |

To był przebieg przed ostatnią poprawką zaokrąglania audio. Końcowy przebieg jest raportowany osobno poniżej.
Pomiar starego select pracował równolegle z częścią prób GUI, więc **nie należy** traktować ilorazu czasów jako kontrolowanego przyspieszenia całego eksportu.

Decode/seek/scale do null, cztery wątki dekodera na wejście: **106,605 s** ściennie (FFmpeg rtime 106,529 s), 4864 klatki wyjścia.
FFmpeg zgłosił **1343 + 3552 = 4895** zdekodowanych klatek zamiast 42012. Narzut względem zachowanych: **31 klatek**, a nie 37148 klatek usuniętego zakresu.
To bezpośredni dowód pominięcia długiego fragmentu. Skaler nowego benchmarku używa Lanczos, stary pomiar domyślnego skalera, a obciążenie równoległe różniło się; nie jest to ścisły benchmark porównawczy czasu.

Końcowy przebieg po poprawce audio, z rzeczywistym HUD i FIT:

| Sprawdzenie | Wynik |
|---|---|
| Eksport CPU | **217,22 s**, **4864 klatki** |
| Obraz | HEVC Main10, yuv420p10le, HLG / BT.2020, 854×480, 30000/1001 |
| Wideo / audio | **162,295467 / 162,295458 s**, Δ=**−9 µs** |
| Przejście granicy dekodera | **62,831 → 63,807 s**, czyli **0,976 s** |
| Ostatnia klatka | źródło **42011**, wyjście **4863**, przy 215,057 s |
| Mapa HUD | wszystkie **4864 indeksy identyczne** z `[0..1340] + [38489..42011]` |
| Obraz vs oryginalne zachowane zakresy | 4864/4864; lag **0 klatek**, r=**0,9963** |
| Audio vs oryginalne zachowane zakresy | lag obwiedni **0 ms**, r=**0,9983** |
| PTS/DTS | wideo i audio: unikalne PTS, ściśle rosnące DTS |
| Procesy po zakończeniu testów eksportu | brak pozostałych procesów FFmpeg; osobne późniejsze benchmarki są kontrolowanymi dziećmi narzędzia |

Weryfikacja korelacji na GX010305 obejmuje średnią luminancję obrazu i obwiednię audio. Nie jest to porównanie piksel po pikselu stratnie zakodowanego x265 z oryginałem; ścisłe porównanie każdej klatki wykonano osobno na bezstratnym teście HEVC.
Obwiednia audio liczona jest po dekodowaniu do 8 kHz. Oryginalne audio kończy się przy 1401,770667 s, około 29,7 ms przed końcem obrazu 1401,800400 s. Nowy graph uzupełnia ten koniec ciszą; odczyt PCM wyjścia ma 237 próbek więcej niż konkatenacja dostępnych próbek źródła (około 29,6 ms przy 8 kHz). Czas strumienia, padding i lag podano oddzielnie; nie utożsamiamy samej liczby próbek po dekodowaniu z czasem ścieżki kontenera.

Izolowany pomiar zależności od długości luki na GX010305 (kolejne próby, bez równoległego eksportu/weryfikacji; identyczny skaler, cztery wątki dekodera, 1341+60=**1401 zachowanych klatek**, null sink):

| Usunięty zakres | Czas próby | Wyjście |
|---|---:|---:|
| 5,005 s | **25,638 s** | 1401 klatek |
| 1239,504933 s | **26,004 s** | 1401 klatek |

Luka dłuższa około **248 razy** zwiększyła zmierzony czas jedynie o **0,366 s** (około 1,4%). Czas nie rośnie proporcjonalnie do długości odrzuconego materiału. To pojedyncza para pomiarów, nie analiza statystyczna wariancji; GOP/preroll i I/O nadal wpływają na koszt seek.

## Testy i regresje

| Scenariusz | Dowód |
|---|---|
| Krótkie cięcie 5,005 s | FFmpeg na syntetycznym HEVC z B-frames: każda klatka i numer HUD |
| Długie cięcie 20 min 39 s | rzeczywisty GX010305 + FIT, pełne 4864 klatki |
| Kilka cięć / 20 cięć | bezstratne porównanie wszystkich klatek i pełnych numerów HUD; audio bez kumulacji próbek |
| Cięcie na początku/końcu | rzeczywisty FFmpeg na danych syntetycznych, również tylko ostatnia klatka |
| Kolejne cięcie na skróconej osi | `with_effective_cut` porównane z planem źródłowych klatek |
| Cięcie przez dwa MP4 | dwa odrębne syntetyczne MP4 o różnym obrazie; sprawdzona kolejność i treść każdej klatki |
| Kolejka / ponowienie | GX010305 + FIT, zamrożone cięcia, GUI wyczyszczone po dodaniu; obie próby done, po 90 klatek, 3,003 s, A/V Δ=0 |
| Brak wycięć | pełny syntetyczny MP4: wszystkie klatki, HUD i audio; CPU komenda identyczna z zastaną |
| Brak audio | rzeczywisty FFmpeg nie odwołuje się do nieistniejącego `[aout]` |

Pierwszy harness kolejki błędnie weryfikował mapę HUD przy domyślnym FPS=30 zamiast 30000/1001; widoczne `hud_index_map_exact=false` w jego pierwotnym JSON nie jest wynikiem porównania na prawidłowej siatce. Zostało poprawione w harnessie. Następnie sprawdzono zapisane snapshoty obu rzeczywistych prób: **90/90 indeksów zgodnych w każdej próbie** (`queue_hud_mapping_verification.json`). Potwierdzenie pełnej mapy końcowego eksportu: `hud_mapping.json` i kopia rzeczywistego `hud_source_frame_indices.npy`.

Testy jednostkowe/integracyjne: **60 passed** (w tym **9** prób nowego pliku testowego, pozostałe: ExportRanges, CPU profiles/correctness i SHM).
Wybrane regresje: **106 passed, 2 failed**. Te same dwie porażki odtworzono przez wykonanie modułów streaming/render_tab z `HEAD`, bez modyfikacji drzewa roboczego:

* `test_intel_fallback_records_root_cause_on_failure` — stary kontrakt automatycznego fallbacku.
* `test_progress_does_not_display_legacy_saved_quantizer_data` — istniejąca prezentacja QP.

20 wariantów NVIDIA/Intel (z cięciami i bez, 0/90/180/270°) oraz CPU bez cięć daje **identyczne komendy i graphy** jak kopia `command_builder.py` sprzed tej pracy.
AMD Native, GPMF, wygląd HUD, dodatkowe przygotowywanie wskaźników i logika A/B GUI nie były zmieniane.

## Ograniczenia / pozostałe ryzyka

* NVIDIA i Intel: **NOT TESTED na fizycznych GPU**; dostępne są testy komend i regresje Python, nie dowód sprzętowy.
* Mechanizm seek jest celowo CPU-only. GPU FFmpeg nadal ma dawny select; nie przypisujemy mu naprawy wydajności długich wycięć.
* Zmiana liczby wejść zwiększa liczbę jednoczesnych dekoderów, deskryptorów i zużycie pamięci. Sprawdzono 20 cięć na małym HEVC; setki segmentów 4K i mieszane/VFR wejścia **NOT TESTED**. Weryfikowane materiały są CFR o wspólnej prędkości.
* Weryfikowano pełną częstotliwość HUD; obniżone częstotliwości odświeżania nie mają w tym zadaniu pełnej macierzy akceptacyjnej.
* Pełny GX010305 bez cięć (42012 klatek z HUD) **NOT TESTED**; bez cięć przetestowano cały krótki materiał i identyczność komendy istniejącego CPU.
* Nie wykonano restartu całej aplikacji przy odtwarzaniu kolejki; przetestowano kolejkę i rzeczywiste ponowienie zadania.
* Nie zwiększano timeoutu jako obejścia. Testy/benchmarki nie modyfikowały wejściowych MP4 ani FIT.

Surowe dowody: `Raporty/CPU_LONG_CUT_FFMPEG_FIX/`. Gotowe testowe MP4: `scratch/cpu_long_cut/`.

Końcowy wynik: **PASS CPU** — 4864 klatki, pominięte dekodowanie usuniętego zakresu, dokładne granice, zgodny HUD, audio i finalizacja. **NOT TESTED** pozostają wyszczególnione warianty sprzętowe i skrajne konfiguracje, bez rozszerzania deklaracji PASS na nie.
