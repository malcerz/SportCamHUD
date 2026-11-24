# P10.5 — MultiRect Generic Intel Iris Xe, 1000 klatek

**STATUS: PASS dla sprawdzonego scenariusza.** Oba rzeczywiste eksporty kolejki zakończyły się poprawnie, a strumień HEVC oraz wszystkie 1000 zdekodowanych klatek są bitowo identyczne. To pozytywna walidacja końcowego obrazu GPU dla tego materiału i layoutu. Jedna para pomiarów nie dowodzi stałego przyspieszenia ani poprawności każdego możliwego layoutu.

## Fixture aktywnych wykresów

Przeczytano P10.4 i P10.3; nie powtarzano dwóch wcześniejszych pełnych audytów CPU. Poza aplikacją, w `C:\_DEV\P10_5_MultiRect_20261120\synthetic_charts.py`, użyto rzeczywistego `def_layout.json`, 4K, produkcyjnego Pillow `compose_overlay` i normalnej kolejności warstw. Syntetyczne dane kadencji i tętna obejmują 32 fazy: 0/250 RPM i 0/220 BPM, szybkie zmiany, puste/przywrócone historie, wartości None, zmianę długości tekstów i pozycji wykresu oraz zmiany innych widgetów. To fixture syntetyczny, nie dane GPMF ani FIT.

Selector z aktywnymi wykresami wybrał 16 prostokątów / 46,272% ekranu; sprawdzenie syntetycznych obwiedni 7 próbek trwało 933,51 ms. Oba wykresy miały zgłoszone obwiednie w 32/32 fazach. Pełne RGBA porównano w każdej fazie z odtwarzaną trwałą powierzchnią aktualizowaną rects: **0 różniących się pikseli w 32/32**, wszystkie cztery kanały. Między całymi obrazami zarejestrowano 4 001 055 zanikających niezerowych pikseli i 10 504 726 zmienionych pikseli; nie przypisano tych liczników poszczególnym wykresom. Fixture nie jest 1000-klatkowym rzeczywistym nagraniem i nie dowodzi parytetu wszystkich możliwych układów.

## Konfiguracja i limit

Surface i7-1265U, Intel Iris Xe, sterownik 32.0.101.7085; brak uprawnień administratora. Produkcyjna `telem_d3d11_generic.dll` SHA-256 `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`; nie podmieniana. Obie izolowane kopie `def_layout.json` SHA-256 `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`. Kolejno A i B: `GX010418.MP4`, GPMF bez FIT, 3840x2160 HEVC Main10 HLG, balanced, TU4, target/max 40/50 Mbps, Pillow, AAC LIVE MUX, podgląd GPU tap 960x540 co 15 klatek, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, adapter Intel, bez eksperymentów D2D.

Harness `queue_guarded.py` jest adaptacją P10.3 poza źródłami. Przed każdym startem wykonano pochodzące z AST produkcyjnego `stream_overlay_to_ffmpeg` instrukcje obliczania limitu: przy 5649 klatkach, `TELEM_MAX_FRAMES=1000` i `max_frames=1000` wynik to 1000. Dodatkowo w rzeczywistej kolejce procesowy wrapper przed inicjalizacją DLL sprawdził obie wartości i tryb (A rect_count=0, B rect_count=9); zły limit/tryb blokowałby start. Dane kontrolne są w `preflight.txt` i logach. Jeden eksport na wariant, normalny drain i finalizacja, bez innych eksportów.

## Rzeczywisty wybór i wydajność

| Metryka | A FULL_CANVAS | B RECTS | Definicja |
|---|---:|---:|---|
| GPU / kodek / HUD | Iris Xe / hevc_qsv / CPU_PILLOW_RGBA | to samo | rzeczywisty log i statystyka DLL |
| Tryb i prostokąty | FULL_CANVAS / 0 | RECTS / 9, 26,37% | log potoku i `generic_stats.json` |
| Klatki decode / encode / packets | 1000 / 1000 / 1000 | 1000 / 1000 / 1000 | `finish_rc=0`, kolejka `done` |
| Start kolejki → pierwsza oznaczona klatka | 4,601 s | 4,822 s | ten sam zegar epoch, zdarzenie pierwszego ukończonego `tg_pipeline_step`; nie osobna sonda bitstream |
| Start kolejki → QUEUE DRAINED | 36,148 s | 34,673 s | ta sama definicja, z finalizacją |
| Całe zadanie: 1000 / powyższy czas | 27,66 FPS | 28,84 FPS | jedna para pomiarów |
| Steady | 32,11 FPS | 33,91 FPS | 999 odstępów pierwszego i ostatniego ukończonego kroku |
| Suma przesłanego HUD | 33 177 600 000 B | 8 773 484 544 B | licznik DLL, w B także pełna pierwsza klatka |
| Typowa klatka HUD | 33 177 600 B | 8 749 056 B | 9 prostokątów; pierwsza klatka w B pełna |
| Suma czasu API HUD | 4390,85 ms | 1595,64 ms | licznik `sum_hud_upload_ms`, nie czysty czas GPU |
| Walidacja obwiedni przy eksporcie | 0 ms — wymuszone FULL | 516,82 ms, 7 próbek | B na zimnym cache, osobno od testu fixture |
| SoC średnia / max | 28,81 / 40,77 W | 28,81 / 41,37 W | Intel Level Zero Package SoC/RAPL, nie osobna moc GPU |
| GPU peak usage / budget | 2 158 100 480 / 7 804 536 013 B | 2 134 409 216 / 7 804 536 013 B | raport budżetu DXGI, nie procent obciążenia GPU |

B przesłał o **73,556%** mniej danych HUD łącznie; czas API uploadu był niższy o 2795,20 ms. W tej pojedynczej parze czas kolejki spadł o **1,475 s (4,08%)**, a tak zdefiniowany FPS całego zadania wzrósł o 4,25%; steady z 32,11 do 33,91 FPS. Nie należy odejmować 2795 ms od czasu całkowitego jako przewidywania zysku: asynchroniczność i inne etapy mogą się nakładać. CPU/GPU % i osobna rasteryzacja Pillow nie zostały zmierzone; nie szacowano. Przebiegi sekwencyjne, bez kontroli identycznego stanu termicznego/cache; podane różnice nie są precyzyjnym oszacowaniem trwałego przyspieszenia.

Intel Native P10.3: 37,352 s do QUEUE DRAINED jako orientacyjne odniesienie; tu B 34,673 s. Nie dowodzi to ogólnej przewagi, ponieważ czas, temperatura, cache, monitoring i mechanika podglądu różnią się między zadaniami. Nie powtarzano Native.

## Walidacja plików i końcowego obrazu GPU

- A i B: exit harnessu 0, `job_status=done`, `errors=[]`, `finish_rc=0`; niezależny FFprobe `-count_frames` exit 0, 1000 odczytanych klatek; pełne dekodowanie wideo do `framemd5` oraz AAC do null z FFmpeg `-xerror` exit 0, puste logi błędów.
- Oba: HEVC Main 10 `yuv420p10le`, 3840x2160, BT.2020 / BT.2020nc / `arib-std-b67` HLG, full range; video bitrate 41,293 Mbps, target 40/max 50 Mbps zaakceptowany. Wyjście 33,366667 s, AAC stereo 48 kHz 33,365333 s; oba strumienie zaczynają od PTS 0, różnica końców −1,334 ms. LIVE MUX `-map 1:a:0? -c:a copy` pobiera audio bezpośrednio z oryginalnego MP4. Hash PCM pierwszych 33 s źródła i obu wyjść: `c471578602337158bc2354a610b62de074886f6de3c4e4c22c281957231df86e`.
- 1000 pakietów video i 1564 audio w każdym pliku mają komplet PTS/DTS, PTS bez duplikatów i rosnące, DTS ściśle rosnące; obrót display matrix −180° jak w źródle. GPU preview: 67/67 próbek klatek 0,15,…,990, bez błędów i bez dropów w obu.
- SHA-256 strumienia HEVC (skopiowany bitstream z `hevc_mp4toannexb` do muxera hash, bez pośredniego pliku audio/wideo), A i B identyczny: `d7b55987b5ff3a760db85d7afbe40ec41370894e6330333b86b284fa0631bdcc`.
- 1000/1000 rekordów `framemd5` jest identycznych, **0 różnic klatek**; SHA-256 całych plików framemd5 obu: `f4cbdfa1593372a44c10d98580979670ca9e0f9b7ed207bab94af62082f0098e`. Także całe MP4 mają wspólny SHA-256 `29c7726d513a85df4e853eb9061ac132c2df073dfbb31aba74b20de03f5e3d6e`. To pozytywny dowód końcowego obrazu GPU dla tego scenariusza; nie wymaga osobnego readback tekstury. Nie obejmuje jednak zmian innych layoutów i danych ani poprawności każdej metryki HUD.

## Rekomendacja AUTO Intel

**Nie włączać AUTO RECTS globalnie w tym etapie.** Ten scenariusz przeszedł zarówno kontrolę aktywnych syntetycznych wykresów, jak i rzeczywiste A/B GPU, z obiecującym ograniczeniem transferu i czasu. Przed zmianą domyślnego routingu potrzeba osobnego, zleconego etapu z reprezentatywnymi layoutami/danymi, obejmującego aktywne wykresy w eksporcie oraz zmiany rozmiarów, zanikanie i kolejność warstw, a także sprawdzenia kosztu walidacji i fallbacku. Nie projektować nowego renderera.

## Procesy i artefakty

`C:\_DEV\P10_5_MultiRect_20261120\` zawiera fixture, harness, preflight, `full` i `rects`: gotowe MP4, `generic_stats.json`, `result.json`, `ffprobe.json`, `packets.json`, `frames.framemd5`, `hevc_sha256.txt`, logi i walidację. Mogą zawierać dane lokalizacyjne. Oba logi: `registry empty`, `shutdown complete`; zarejestrowane PID 13228,19376,19532,19704,8332,5788,6456,13616 zakończone, walidatory FFmpeg/FFprobe zakończone. Nie zmieniano kodu produkcyjnego, DLL, QSV/FFmpeg ani sterowników; bez operacji Git i plików pośrednich audio/wideo. Potwierdzenie ntfy obok raportu.
