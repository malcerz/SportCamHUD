# Generic D3D11 RTX 5070 Ti — pomiary podglądu, przygotowania i NVML

Data: 2026-11-01. Status: **CZĘŚCIOWO UKOŃCZONE**. Nie wykazano bezpiecznej optymalizacji podglądu ani pełnej parzystości licznika. Nie zmieniono wyglądu HUD, audio jest muxowane na żywo z oryginału.

## Stan i metoda

Praca na istniejącej gałęzi `feature/generic-d3d11-p2f-workers`, HEAD `a108a75`, z zachowaniem wcześniejszych zmian. Harness: `tools/generic_d3d11_real_export.py`. Para odnotowana w poprzedniej diagnostyce: `K:/GoPro/2026-10-30/GX010411.MP4` i `K:/GoPro/2026-10-30/2026-10-30_06-26-42.fit`. 3840×2160, HEVC Main10, 30000/1001, 40 Mb/s, max 50 Mb/s, bufor 80 Mb, balanced/P4, live mux, pełny HUD, 1800 klatek. Wszystkie cztery kombinacje powtórzone trzykrotnie, naprzemiennie ON/OFF w poszczególnych parach; 6 workerów trzykrotnie. Skrypt `generic_benchmark_20261101.ps1`, dane i logi `K:/SportCamHUD_bench_20261101/`; pierwsze OFF/OFF ma log `K:/SportCamHUD_bench_20261101_run1.log`.

Późniejsze pomiary zapisują skrót layoutu `144c684c267f3e11f73d27634091089b246a8fc3321a65ecaedef554b7d4c318`; wszystkie zapisane skróty są równe. W pierwszych pomiarach ten skrót nie był jeszcze instrumentowany — nie ma niezależnego dowodu jego identyczności. GUI i ustawienia layoutu pozostawiono bez zmiany. Klatki podglądu są rzeczywistym obrazem z HUD; plik `preview_sw_300/preview_first.png` pokazuje wideo, mapę i wskaźniki.

FPS to (N-1) / czas między pierwszą a ostatnią klatką w oknie kodowania; min–max to zakres trzech pomiarów, nie przedział ufności. Czas eksportu `wall_s` od żądania do końcowego obsłużenia sygnałów, bez przygotowania przed żądaniem. Pierwsza klatka poniżej to czas od otwarcia pipeline; dla później instrumentowanych przebiegów podano też czas od żądania. W trzech wczesnych biegach nie zapisano początku żądania: ich pierwsza klatka od żądania jest NOT TESTED.

| Workery | Podgląd | NVML | FPS mediana (min–max) | Eksport s mediana (min–max) | Gotowość s mediana (min–max) | Pierwsza pipeline ms mediana (min–max) | Pierwsza od żądania s mediana (min–max) |
|---|---|---|---|---|---|---|---|
| 4 | OFF | OFF | 93,93 (90,65–94,11) | 22,89 (22,88–23,72) | 18,43 (18,30–18,48) | 1096 (1077–1175) | 2,74 (2,73–2,75; n=2) |
| 4 | ON | OFF | 64,27 (62,26–64,42) | 31,92 (31,90–32,89) | 18,39 (18,19–18,84) | 1113 (1092–1137) | 2,78 (2,74–2,83; n=2) |
| 4 | OFF | ON | 93,51 (93,40–93,56) | 23,01 (22,97–23,04) | 18,43 (18,37–19,06) | 1086 (1084–1098) | 2,78 (2,75–2,78) |
| 4 | ON | ON | 63,73 (63,25–63,87) | 32,19 (32,09–32,40) | 18,85 (18,20–21,64) | 1090 (1088–1096) | 2,78 (2,77–2,79; n=2) |
| 6 | OFF | OFF | 105,29 (104,77–105,72) | 20,94 (20,89–21,07) | 18,60 (18,25–18,84) | 1174 (1159–1178) | 2,83 (2,82–2,84) |

Podgląd 2 FPS: spadek mediany o 31,6% przy NVML OFF i 31,8% przy ON; eksport wydłuża się odpowiednio o 9,03 i 9,18 s. NVML: OFF→ON zmiana mediany -0,45% bez podglądu i -0,84% z podglądem; trzy próby nie dowodzą zerowego narzutu. Wpływ 6 vs 4 workerów w OFF/OFF: +12,1% FPS, -1,95 s eksportu. Nie zmieniono automatycznej liczby workerów: test obejmuje jeden komputer i fragment.

Wcześniejszy wynik 101,05 FPS dotyczył 300 klatek, 60 Mb/s (max 75), P4, czterech workerów. Odtworzony wariant OFF/OFF osiągnął 104,02 FPS, czas eksportu 6,67 s i pierwsza klatka 2,76 s od żądania, gotowość 22,63 s. To pojedyncza krótka próba, nie porównanie 1800 klatek przy 40 Mb/s. FPS w pierwszym fragmencie zmienia się z czasem. Różnica między historycznymi 101 a 64–70 FPS nie ma jednej udowodnionej przyczyny; pomiar wykazał duży wpływ obecnego podglądu.

## Podgląd

Muxer kopiuje HEVC do MP4 i równocześnie mapuje ten sam zakodowany strumień do `fps=2,scale=960:540`, BGRA i TCP. Nie ma `-hwaccel` ani sprzętowego filtra skalowania: druga gałąź dekoduje HEVC programowo, a wybrane klatki skaluje i konwertuje na CPU. Filtr FPS nie usuwa konieczności dekodowania klatek zależnych HEVC. Poprzednie określenie „zero dodatkowego dekodowania / GPU tap” było nieprawidłowe. Poprawiono opis diagnostyczny GUI, bez zmiany samej ścieżki lub HUD.

Eksperymentalnie włączono D3D11VA i `fps=2,scale_d3d11=960:540:format=nv12,hwdownload,format=nv12,format=bgra`. Próba 300 klatek zakończyła się błędem `Failed to configure output pad on Parsed_scale_d3d11_1`, FFmpeg zakończył eksport i nie dostarczył klatki. To nie dowodzi, że żaden tor sprzętowy nie jest możliwy. Eksperymentalną zmianę usunięto. Oddzielna próba 4 FPS na dotychczasowym torze: 63,51 FPS, 32,27 s (1800 klatek), przy medianie 64,27 FPS dla 2 FPS. To tylko jedna próba i nie dowodzi braku regresji; domyślnie pozostaje 2 FPS.

## Przygotowanie

W pierwszej próbie `load_s=18,43`: od wyboru materiału do gotowości. Profil: odczyt i parsowanie 98,6 MB cache JSON 0,116 + 1,083 s; GPMF 1,438 s; Lean 4,232 s; mapa 185 kafli 12,923 s; dane HUD dla 66818 klatek 7,23 s. Czynności działają częściowo równolegle; tych liczb nie należy sumować. Brak osobnego czasu FIT i łącznego krytycznego śladu mapy/HUD — NOT MEASURED. Log mapy podaje downloaded=185; jego semantyki nie zweryfikowano niezależnie, dlatego nie zakłada się faktycznych 185 pobrań sieciowych.

Po żądaniu: tracker przygotowania HUD 342,9 ms, zgłoszone map preload 0,9 ms, inicjalizacja procesu D3D11 150,4 ms, z czego urządzenie 22,8, dekoder 11,7, NVENC 44,7 ms. Komponenty mogą się nakładać. Pierwsza klatka od pipeline 1,175 s; późniejsze przebiegi pokazują od żądania ok. 2,74–2,83 s. Uruchamianie workerów i muxera nie ma rozłącznych pomiarów: NOT MEASURED. Wąskie gardło gotowości obejmuje mapę i przygotowanie danych, nie potwierdzono bezpiecznej poprawki bez regresji; brak zmian w tym obszarze.

## NVML

`nvidia_power_monitor.py` nie znaleziono w bieżącym drzewie ani w sprawdzonych dostępnych gałęziach NVIDIA; wspólna implementacja nie została potwierdzona. Istniejący `src/monitoring/nvml_monitor.py` zmieniono minimalnie: średnia ważona czasem metodą trapezów, energia z `nvmlDeviceGetTotalEnergyConsumption` (delta mJ/3 600 000), awaryjnie całkowanie mocy; pole `energy_source` identyfikuje źródło. Przy jawnej magistrali wymaga jej dokładnej zgodności; przy niejednoznacznym dopasowaniu nazwy lub braku dopasowania nie wybiera indeksu 0. Jeżeli nie podano identyfikatora, pojedyncze urządzenie NVIDIA może zostać wybrane, ale obecny GUI nie przekazuje PCI/LUID rzeczywiście wybranego adaptera: powiązanie w konfiguracjach wielo-GPU i przy wyborze innego producenta jest **NOT PROVEN**, monitor może się wyłączyć dla niejednoznacznych urządzeń. Nie należy przedstawiać tego jako kompletnej obsługi multi-GPU.

Testy: 3 testy jednostkowe — nierówne odstępy, licznik energii i fallback, niejednoznaczna nazwa i ścisłe PCI. Rzeczywisty odczyt na PCI `00000000:2D:00.0` użył `nvml_total_energy`; smoke eksportu 300 klatek ON zgłosił ten sam identyfikator i źródło, poprawne MP4 HEVC + AAC. FPS smoke był zakłócony równoległą ekstrakcją obrazów i nie służy za benchmark. Końcowy smoke 300 klatek z podglądem i NVML zakończył się poprawnie; log potwierdza `source=encoded_hevc_mux_output`, obecność wideo i HUD oraz `nvml_total_energy`. Pełna matryca FPS powstała **przed** zmianą implementacji NVML; narzut nowego licznika w 1800 klatkach NOT TESTED. AMD/Intel smoke NOT TESTED; zmiana modułu monitorowania i jego integracja w GUI może dotyczyć także innych konfiguracji i wymaga regresji.

## Licznik

Native i Generic wyeksportowano tym samym harnessem z tą samą parą, tym samym zapisanym skrótem layoutu, HUD 100%, 40 Mb/s i P4. Porównano dekodowane obrazy klatek 0, 900, 1700 w obszarze 720×520. ffprobe: Generic 3840×2160, Native 3840×2176, oba z metadanymi obrotu 180°. Cały obraz Native w pierwszym kadrze najlepiej wyrównuje przesunięcie 20 pikseli w pionie; przed wyrównaniem MAE RGB dla kadrów 17,230 / 27,829 / 23,204, max 255, różniących się pikseli 361959 / 373213 / 373159. Po wyrównaniu o 20 pikseli (obszar 720×500): MAE 2,138 / 8,462 / 5,569; max 152 / 186 / 203; różniących się pikseli 328557 / 357022 / 357061 z 360000. To obraz po kompresji wraz z tłem, więc nie jest to pre-encode test HUD ani dowód przyczyny różnic. Wizualnie w kadrze 900 oba pokazują 13,1 km/h, skalę 0–50 i zbliżony kierunek wskazówki; nie dowodzi to pełnej zgodności. 42,5 km/h występuje później w FIT, poza wyeksportowanym fragmentem: obraz przy 42,5 NOT TESTED. Wcześniejszy test zakresów `verify_speedometer_range.py`: 4 wyniki OK, wyłącznie test deskryptora. Brak zmian geometrii, rozmiaru i stylistyki.

## Pliki i ryzyka

Zmieniono: `src/monitoring/nvml_monitor.py` (istniejący nieśledzony moduł), `src/gui/qt/tabs/render_tab.py` (opis źródła podglądu), `tools/generic_d3d11_real_export.py` (przełączniki podglądu, snapshot, fingerprint i opcje porównania, bez zmiany domyślnych parametrów). Dodano `tests/test_generic_nvml_monitor.py` i skrypty oraz niniejszy raport w `Raporty/`. Eksperymentalne przełączniki D3D11 i 4 FPS usunięto po pomiarach. Pozostałe wcześniejsze modyfikacje zachowano. Testy: pytest 3 passed, py_compile, ffprobe HEVC+AAC, kanoniczne eksporty, test deskryptora licznika. Brak niezależnej walidacji audio poza obecnością strumienia i wbudowaną walidacją eksportu.

**PASS:** matryca bazowa, rozpoznanie narzutu podglądu, 6 workerów, sprzętowa energia i fallback na jednym GPU. **PARTIAL:** rozbicie czasu, wpływ monitoringu po poprawce i diagnostyka obrazu. **NOT PROVEN:** bezpieczna optymalizacja podglądu, pełna zgodność licznika, 42,5 km/h w obrazie, właściwy wybór GPU we wszystkich konfiguracjach, regresje innych backendów.
