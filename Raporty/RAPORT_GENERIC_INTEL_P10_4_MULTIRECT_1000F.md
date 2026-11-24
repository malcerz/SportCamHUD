# P10.4 — Generic Intel MultiRect, audyt 1000 klatek

**STATUS: BLOCKED.** Dwie CPU rekonstrukcje pierwszych 1000 klatek aktywnego HUD (w tym przez produkcyjną funkcję renderującą workera) dały po 0 różnych pikseli RGBA, ale nie spełniają w pełni zadanej walidacji: w projekcie GPMF bez FIT dwa włączone w layoutcie wykresy nie mają danych i aplikacja wyłącza je w dostępności, więc nie sprawdzono żadnych rzeczywistych pikseli tych wykresów. Nie wykazano również rzeczywistej zgodności zapisu prostokątów produkcyjnej DLL na GPU Intel. Zgodnie z warunkiem wstępnym nie uruchomiono benchmarku RECTS ani FULL_CANVAS, nie ma nowych FPS, plików MP4 ani wyników framemd5/SHA strumienia.

## Identyfikacja

Przeczytano `RAPORT_GENERIC_INTEL_P10_3_NATIVE_VS_GENERIC_1000F.md`. Surface i7-1265U, Iris Xe, driver 32.0.101.7085. Aplikacja `C:\_DEV\SportCamHUD`, produkcyjna Generic DLL SHA-256 `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`; `def_layout.json` SHA-256 `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`. Dane GX010418.MP4, GPMF, brak FIT/GPX. Nie zmieniano kodu produkcyjnego, DLL, FFmpeg ani sterowników.

## Audyt kodu

- `select_generic_hud_rects`: `TELEM_GENERIC_HUD_RECTS=0` wymusza FULL_CANVAS; `1` ustawia explicit_on i omija bramki vendor=AMD / encoder=amf_native. Pozostają wymagania Generic plan, pełny ROI, aktywny HUD Pillow w trybie full, poprawna walidacja. Nieznana flaga lub niespełniony warunek prowadzą do FULL_CANVAS. AUTO ogranicza się do AMD/amf_native i nie aktywuje Intel.
- `build_and_validate_generic_hud_rects` wyznacza stały zbiór nieprzecinających się prostokątów. Sześć syntetycznych zestawów wartości obejmuje m.in. teksty, wartości ujemne, skrajne, brak danych i kąty; mapę sprawdza osobny geometryczno-stylowy obraz. Domyślne marginesy co najmniej 40 px, grid 16, limit 85% obszaru; wszystkie 4 kanały w syntetycznych obrazach poza maską i nakładanie prostokątów są sprawdzane. To nie jest dowód dla każdej klatki rzeczywistego filmu i nie jest odczytem tekstury GPU.
- `TgRect` w bindingu to cztery `int32` x/y/w/h przekazywane do `tg_pipeline_step`. Kod Python konwertuje wybrane rects, brak rects oznacza pełny upload. Odpowiednie źródło Generic C++ znalezione w sąsiedniej kopii opisuje D3D11 `UpdateSubresource` z `D3D11_BOX`, offsetem wskaźnika i stride oraz pełnym uploadem pierwszej klatki; DLL z tej kopii ma inny SHA-256 niż badana produkcyjna DLL. Nie potwierdzono, że to źródło odpowiada produkcyjnemu binarium, dlatego prawidłowość tego kodu dla aktualnej DLL jest **NOT PROVEN**. W produkcyjnej ścieżce opcjonalny audit poza maską sprawdza tylko kanał alpha, a nie pełną rekonstrukcję RGBA.
- Native `PaintBoundsTracker` używa aktualnych i poprzednich rzeczywistych obwiedni, pierwszą klatkę oraz brak/niepoprawne dane traktuje jako pełny upload; Generic używa statycznej unii obwiedni z próbek, a następnie na każdej klatce przesyła cały zbiór tych obszarów. To różne zasady, nie dowód równoważności na sterowniku Intel.

## Faktyczna kontrola CPU RGBA

Poza aplikacją przygotowano `C:\_DEV\P10_4_MultiRect_20261120\audit_no_export.py`, `worker_no_export.py` i dwa moduły audytu. Uruchomiono rzeczywisty projekt GUI z izolowanym config i `--no-export`, bez FIT, bez kodowania. W lokalnym wywołaniu rzeczywistego selectora ustawiono `TELEM_GENERIC_HUD_RECTS=1` oraz plan odzwierciedlający Intel `vendor_id=0x8086`, `encoder=hevc_qsv`; jest to **test decyzji funkcji, nie faktyczna inicjalizacja eksportu GPU**. Wybór `RECTS`, `explicit_validated`, 9 obszarów, 26,37% powierzchni, 7 próbek, 0 wykrytych pikseli poza maską; czas walidacji 536,87 ms i 533,17 ms w osobnych uruchomieniach.

Następnie pełna 3840x2160 RGBA z Pillow została porównana klatka po klatce z trwałym CPU buforem, do którego w każdej iteracji kopiowano wszystkie wybrane prostokąty. Poza i wewnątrz obszarów sprawdzano każdy kanał, w tym zera i znikające wartości; inicjalny bufor był zerowy. Wynik:

| Test | Sprawdzone klatki | Klatki z różnicą | Różne piksele łącznie | Maksymalna różnica kanału | Czas |
|---|---:|---:|---:|---:|---:|
| PreparedHUDFrameProvider + `compose_overlay` | 1000/1000 | 0 | 0 | 0 | 126,98 s |
| `render_frame_bytes_job` produkcyjnego workera + przygotowany cache | 1000/1000 | 0 | 0 | 0 | 126,11 s |

Warstwa CPU wykazuje równość dla wygenerowanego stanu i wybranych obszarów, ale test nie przechwytuje faktycznej tekstury D3D11, kolejności UpdateSubresource, synchronizacji GPU ani bajtów procesu kodowania. W `widgets` walidatora są mapa (`track_map`), kompas, czas, pochylenie i teksty/prędkość; wykresy `fit_cadence_text` i `fit_heart_rate_text` są w pliku def_layout włączone, lecz stan projektu loguje `visible=False` i `no FIT samples`. Walidator je pomija, ponieważ uwzględnia `_indicator_availability`; nie dostarczono autentycznych dynamicznych danych wykresów ani dowodu ich renderowania. GPMF zawiera GPS (mapa), lecz pod tymi warunkami nie dowiedziono działania zmian wykresów. Dodatkowo audyt nie zapisał osobnej liczby faktycznie znikających pikseli i nie wykonał GPU readback. Obie rekonstrukcje exit 0. Podczas ich zamykania GUI pojawił się obsłużony traceback `RuntimeError: libshiboken: Internal C++ object (PySide6.QtWidgets.QStackedWidget) already deleted`; po nim `shutdown complete`. Nie twierdzimy, że zamknięcie było bez błędów.

## Decyzja o benchmarku i brakujące pomiary

- **FULL_CANVAS A: NOT RUN.** Weryfikacja przed benchmarkiem nie objęła aktywnych wykresów i GPU; dla zachowania identycznych warunków nie wykonywano też samej połówki porównania.
- **RECTS B: BLOCKED / NOT RUN.** Selector Python wybrał RECTS w kontrolowanym wywołaniu, ale brak dowodu, że produkcyjna DLL z podanym SHA faktycznie poprawnie aktualizuje RGBA na Intel Iris Xe, oraz brak wymaganej weryfikacji aktywnych wykresów. Nie włączano AUTO na Intel.
- Start → pierwsza klatka, steady FPS, pętla/drain, całkowity czas, upload i UpdateSubresource, rasteryzacja, CPU/GPU/SoC/RAM/VRAM, VBR/audio/orientacja/PTS/DTS i pełne dekodowanie: **nie zmierzono w P10.4**, bo nie wykonano eksportów. Nie wykonano SHA strumienia HEVC ani framemd5 (brak obu plików). Porównania kodowanych lub dekodowanych obrazów brak. Nie jest to porażka QSV, wynik różnicowy FPS ani dowód, że kodowanie jest deterministyczne.
- P10.3, 1000 klatek: jednorazowy Generic FULL_CANVAS 41,056 s do queue drained, 24,36 FPS dla całej kolejki, 33 177 600 B/klatkę; Intel Native 37,352 s i 26,77 FPS. Dane te są historycznym punktem odniesienia, nie wynikami A/B P10.4; P10.3 zaznacza różne kadencje podglądu/instrumentację. Potencjał zmniejszenia przesyłanego obszaru istnieje (wstępne 26,37%), lecz nie wykazano zysku FPS, poprawności GPU ani możliwości bezpiecznego AUTO Intel.

## Co dokładnie jest potrzebne

Przy osobnym upoważnionym kontynuowaniu użyć jawnego diagnostycznego fixture dla dwóch dynamicznych wykresów, zachowując normalny layout i rozróżniając syntetyczne dane od GPMF; sprawdzić rzeczywiste klatki z przechodzeniem wartości i zanikaniem pikseli na pełnym RGBA. Niezależnie potrzebny jest test rzeczywistej produkcyjnej DLL i tekstury D3D11 na Iris Xe z odczytem/porównaniem zawartości lub inny dowód równoważności, łącznie z pierwszą pełną inicjalizacją i zerowaniem poprzednich pikseli. Jeżeli wymagany dostęp nie istnieje w ABI, zgłosić brak instrumentacji zamiast zgadywać. Dopiero po pozytywnym przejściu wykonać parę 1000-klatkowych eksportów w wymaganej konfiguracji i porównać strumienie oraz framemd5. Nie rekomenduje się włączać AUTO Intel przed tymi dowodami.

## Procesy i artefakty

`C:\_DEV\P10_4_MultiRect_20261120\audit` i `worker_audit` zawierają `rgba_audit.json`, `run.log`, `exit.txt`, izolowane dane oraz zewnętrzne skrypty testowe. Każdy audyt zakończył się `shutdown complete`; PID 16176 i 10080 nie istnieją po pracy, brak plików MP4 w katalogu testowym. Wykonano dwa testy offline, zero eksportów i zero dodatkowych benchmarków. Logi mogą zawierać prywatne ścieżki lub lokalizacje. Potwierdzenie ntfy obok raportu.
