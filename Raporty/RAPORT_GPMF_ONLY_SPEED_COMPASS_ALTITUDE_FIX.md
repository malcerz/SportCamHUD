# GPMF-only — prędkość, wysokość i kompas HUD

**PARTIAL.** Kod i rzeczywiste eksporty kolejki potwierdzają obsługę GPS9 z wybranym źródłem GPMF i przekazanie wartości do natywnego stanu z wyłączoną mapą. Brakuje pełnej walidacji wizualnej, synchronizacji na przerwach, bezpośredniego eksportu oraz wszystkich źródeł i backendów.

## Przyczyny i zakres

- W lokalnym def_layout.json speed_text (gauge) i alt_text (bar) wybierały FIT. Przy GPMF-only log prawidłowo odrzucał oba wskaźniki zgodnie z tym ustawieniem. Kopia presetu z source=gpmf rozwiązywała dostępność obu przed zmianą kodu na tym materiale. Zgłoszonego ukrycia przy już wybranym GPMF nie odtworzono. Niezależnie znaleziono lukę w częściowym parserze natywnym. Deklaracja GPS9 nie uruchamiała uzupełniania brakujących kanałów prędkości i wysokości, choć GPS5 to robił. Dodano GPS9 do tej samej reguły. Dla GX010427 natywny parser w całości przeszedł na parser zapasowy, więc ta luka nie tłumaczy zachowania badanego klipu.
- Parser zapasowy skaluje GPS9 i konwertuje prędkość z m/s na km/h w JSON. Ekstraktor wykorzystuje już km/h, wysokość w metrach i UTC GPS9. Dotąd jawne fix=0 przepuszczało próbki prędkości i wysokości. Teraz jawny fix musi wynosić 2 albo 3. Zachowano starsze rekordy bez pola fix. W tym klipie gotowe pola 2D/3D są obecne, więc nie dodano obliczania prędkości z pozycji.
- Hybrid Compass miał domyślną referencję FIT także przy source=gpmf. Gdy projekt ma wyłącznie dane GoPro i nie ma jawnej referencji, próbuje kalibracji z GPS GoPro. Jeśli rekonstrukcja jest całkowicie niedostępna, prezentacja może użyć kursu wyliczonego z poprawnych pozycji GPS. Zachowano politykę kalibracji, źródła jawne i mechanizm stabilizacji kursu. Ścieżka referencji kompasu filtruje jawny brak fixa w dostępnych rekordach bez zmiany wyboru źródła mapy.
- Adapter NVIDIA dotąd wypełniał jedynie współdzielone pole map_heading. Dla aktywnego kompasu GPMF bez aktywnej mapy adapter przekazuje przygotowany heading_compass przez to pole, z osobną flagą dostępności. Przy jednoczesnym użyciu mapy i kompasu stary ABI nadal współdzieli kurs. Nie potwierdzono niezależności tych dwóch wartości. Brak kursu jest reprezentowany flagą 0, a wartość 0 w strukturze ABI przy tej fladze jest nieważna.

Zmienione pliki: src/telemetry_native_gpmf.py, src/telemetry_extract.py, src/telemetry_compass_hybrid.py, src/telemetry_compass_presentation.py, src/render_preparation.py (wersja kontraktu cache), src/prepared_native_hud.py, src/prepared_hud_frames.py (layout widoku po cięciu), tests/test_compass_presentation.py. Nie podmieniono DLL ani presetu. SHA NVIDIA 41e32460a06ee6608437c5f8dae4a14b68b96b0374a9ef147609794c4a19b0f7.

## Rzeczywiste dane

K:\GoPro\2026-11-05\GX010427.MP4. GPS9, 1514 rekordów przed filtrowaniem, 1487 z fix=0, 27 z fix=3. W badanym dekodzie nie znaleziono oddzielnego pola kursu. Kurs wyprowadzono z pozycji, z istniejącą polityką ruchu, odstępów czasu i skoków. Nawet fix=3 ma tu DOP około 16,9 i wysokość gwałtownie się zmienia.

| UTC | Lat, lon | GPS m | 2D m/s → km/h | 3D m/s → km/h |
|---|---|---:|---:|---:|
| 13:55:09.699 | 54.3632729, 18.6292173 | 127,466 | 5,076 → 18,274 | 15,000 → 54,000 |
| 13:55:11.000 | 54.3632481, 18.6295170 | 100,431 | 3,257 → 11,725 | 12,280 → 44,208 |
| 13:55:12.299 | 54.3635236, 18.6297150 | 11,342 | 1,195 → 4,302 | 4,190 → 15,084 |

Stan eksportowy NVIDIA po filtrowaniu (interpolacja, istniejące wygładzenie i wybór 3D; to nie zestawienie rekord do rekordu):

| Klatka | km/h | Wysokość | Kurs | Pozycja mapy w strukturze |
|---|---:|---:|---|---|
| 1200 | 0,0, pole ABI | -- | brak | 54.3577051, 18.6604975 |
| 4500 | 53,159 | 120,986 m | brak | 54.3632533, 18.6293629 |
| 4549 | 28,746 | 82,816 m | brak | 54.3633635, 18.6296126 |
| 4557 | 24,585 | 59,139 m | 27,032° | 54.3634385, 18.6296752 |

Pierwsza klatka z flagą kursu to 4501. Wynik Hybrid: brak stabilnego okna kalibracji; aplikacja użyła gpmf_course. Nie traktować wariacji wysokości tej próbki jako wiarygodnej wysokości fizycznej. Przerwy i rozbieżności z osią źródłową wymagają dokładniejszego porównania, w tym z materiałem o dobrym fixie.

## Weryfikacja

- Kanoniczny tools/queue_restart_harness.py, kopie layoutu, izolowane APPDATA i LOCALAPPDATA. NVIDIA Native i Generic D3D11, bez FIT/GPX, po 300 klatek. Przebiegi nv_gpmf i generic_gpmf z mapą przed zmianą, nv_fixed/generic_fixed z mapą wyłączoną po pierwszej poprawce i nv_late/generic_late po filtrowaniu od klatki 4250. Każdy enqueue/run/ffprobe rc=0, status done, 300 pakietów HEVC Main10/HLG i AAC LC. Potwierdzono LIVE MUX audio=copy, bez wydzielania audio. Logi, ffprobe i MP4 w J:\pip\tmp\gpmf-only-lxke20l7. Kontrola nie znalazła procesów potomnych związanych z katalogiem po zakończeniu.
- Log eksportu potwierdza dostępność speed_text/gauge i alt_text/bar z GPMF. Natywny snapshot potwierdza niezerowe zmienne wartości i flagę kursu po fixie. Podgląd eksportowy działał w harnessie. Nie sprawdzono wzrokowo poszczególnych wskaźników, przewijania ani zmiany source w interaktywnym podglądzie.
- Testy celowane: 80 PASS, 6 SKIPPED, rc=0 (pytest_targeted.log), m.in. kompas, stabilizacja, priorytet mapy, wspólny kontrakt AMD i uzupełnianie GPMF. Oddzielna próba potwierdziła GPS9 częściowy, fix 0/3 i zachowanie śladu mapy. Szersze uruchomienie z testami czasu GPMF: 75 PASS, 1 SKIPPED, 1 FAIL, rc=1. ISO/SHUT oczekiwał 800000 µs, otrzymał 799000 µs. Nie ustalono wyniku tego przypadku na bazie.
- Test priorytetu mapy pokrywa źródła FIT/GPX kontraktowo. Brak świeżych rzeczywistych eksportów FIT i GPX, CPU, AMD/Intel i eksportu bezpośredniego. Pełna zgodność preview/eksport, materiał bez GPS, zakręty w materiale o stabilnym fixie oraz pełna regresja rendererów pozostają niepotwierdzone.
