# RAPORT — Chart: obcinanie jednostki i niedziałające Unit X/Y

Data: 2026-11-14 · gałąź `main` @ `e8d1fe5` (drzewo robocze z wcześniejszymi zmianami — zachowane) · bez commit/push.

Lokalizacja: zgodnie z AGENTS.md §14 raport leży w `Raporty/` (nie w katalogu głównym, jak podawało zlecenie).
Artefakty: `Raporty/CHART_UNITS_FIX/` (zrzuty podglądu, klatki eksportów, logi, statystyki; pliki MP4 usunięte po analizie — 5,5 GB).

## 1. Zadanie

Wskaźnik `chart` (np. CADENCE): tekst „65 RPM" bywa obcięty w podglądzie i w MP4; pola `Unit X` / `Unit Y` nie przesuwają jednostki.

## 2. Stan początkowy i diagnoza

Przepływ: zakładka Text edytora (`_text_tab_fields`, pola `text_offset_x/y`, `unit_offset_x/y`, `show_value`, `show_units`) → `sig_property_changed` → `cfg[...]` w layoucie → `compose_overlay` → `_render_chart_indicator` (`src/indicators/chart.py`) → podgląd / eksport.

### 2.1 Potwierdzona przyczyna obcinania RPM

Obcinanie następuje **na granicy prostokąta obrazu wykresu** (wariant 1 ze zlecenia), nie w osobnej powierzchni tekstowej, nie w obszarze HUD i nie przy skalowaniu.

Wartość jest wyrównana do prawej krawędzi: `x = chart_w − szerokość + Pos X · chart_w`, a obraz wykresu ma stały rozmiar `(chart_w + 8) × final_h`. Każdy dodatni `Pos X` wypycha więc koniec napisu (czyli jednostkę) poza obraz. Domyślny `def_layout.json` ma dla kadencji `text_offset_x = 0.02`.

Pomiar na oryginalnym kodzie (czcionka Digital-7 Mono PL, układ domyślny), niezależnie od wartości 0/65/120/999:

| HUD | obraz wykresu | obcięte piksele z prawej |
|---|---|---|
| 854×480 | 222×96 | 0 |
| 1920×1080 | 488×217 | 7 |
| 3840×2160 | 968×434 | 17 |

W ścieżce split (AMD) obcięcie robił jawnie `_clip_tile(...)`, w ścieżce pełnej — granica obrazu Pillow.

### 2.2 Przyczyna braku reakcji Unit X/Y

`chart.py` **w ogóle nie czytał** `unit_offset_x` / `unit_offset_y`. Pola istniały w schemacie edytora, zapisywały się do JSON i wyzwalały odświeżenie podglądu (`VISUAL_ONLY`), ale renderer wykresu rysował „65 RPM" jako jeden napis. Kontrakt tych pól obsługiwał wyłącznie wskaźnik `text` (`src/indicators/text.py`). Wartości nie były nadpisywane ani zastępowane domyślnymi — po prostu ignorowane.

### 2.3 Dodatkowe ustalenie: rozjazd AMD-split vs podgląd (istniał wcześniej)

Ścieżka split używana przez AMD Native rysowała wartość **4 px w prawo** względem ścieżki pełnej (podgląd, CPU, Generic): `chart_w + 4 − vw` zamiast `chart_w − vw`. Zmierzone na oryginalnym kodzie: atrament tekstu 4K `x=813..963` (split) vs `809..959` (pełna). Podgląd i eksport AMD różniły się więc już przed tą zmianą.

## 3. Sposób poprawienia geometrii

Jedna wspólna geometria tekstu dla ścieżki pełnej i split (`chart.py`):

- `_chart_text_parts` — pozycje rysowania. Wartość zachowuje dotychczasową kotwicę (`Pos X/Y`). `Unit X/Y` to ułamki szerokości/wysokości wykresu (ta sama skala co `Pos X/Y`) i przesuwają **tylko jednostkę**. Przy `Unit X = Unit Y = 0` rysowany jest jeden napis — bajt w bajt jak dotychczas.
- `_chart_text_padding` — zamiast obcinać, obraz wykresu dostaje przezroczysty margines na tytuł, wartość i jednostkę (z obrysem). Margines liczony jest z próbki o stałej szerokości (min. 6 znaków „8"), więc zależy tylko od konfiguracji i nie zmienia się między klatkami. Wszystkie cztery marginesy są parzyste, a środek obrazu jest korygowany (`_pad_center_shift`, z uwzględnieniem rotacji) — korpus wykresu zostaje na tych samych pikselach.
- `_draw_value_text_parts` — jedno rysowanie tekstu dla obu ścieżek; usuwa rozjazd 4 px z pkt 2.3.
- `_render_value_text_tile` — kafel wartości dla GPU jest składany na wycinku statycznej warstwy (GPU go *podmienia*, więc musi nieść piksele pod tekstem).
- Wykres z odsuniętą jednostką nie idzie ścieżką split: kafel byłby prostokątem obejmującym wartość i odległą jednostkę, a podmiana wymazałaby inne wskaźniki leżące pomiędzy. Taki wykres trafia do GPU jako jeden obraz mieszany „over" (istniejąca ścieżka AMD, bez zmian w DLL).
- Bufor roboczy Intel Chart Fastpath (domyślnie wyłączony) jest pomijany, gdy tekst leży poza strefą, którą ten bufor odtwarza — brak duchów.
- `Value` wyłączone + `Units` włączone: rysowana jest sama jednostka na swojej pozycji. **To zmiana zachowania**: dotąd przy wyłączonym `Value` nie rysowano nic, nawet z zaznaczonym `Units`.

Bez zmian: wygląd wykresu, kolory, siatka, skala, dane FIT, algorytmy wykresów, wycinanie A/B, przygotowywanie HUD, kod DLL.

## 4. Zmienione pliki

| Plik | Zmiana |
|---|---|
| `src/indicators/chart.py` | geometria wartości/jednostki, margines zamiast obcinania, wspólne rysowanie, `ChartSplit.pad` |
| `src/indicators/compositor.py` | przekazanie `pad` w przechwyceniu split (3 linie) |
| `src/ffmpeg/nvidia_native_exporter.py` | 5 linii: przycięcie statycznej warstwy do dawnego prostokąta, by natywna geometria NVIDIA została bez zmian |
| `tests/test_chart_unit_position_and_clipping.py` | nowy, 75 testów |
| `tools/chart_units_gui_probe.py` | nowy, sonda rzeczywistego GUI |
| `tools/chart_units_export_probe.py` | nowy, eksport z zapisanym layoutem jako presetem startowym |

`def_layout.json` nie został przeze mnie zmieniony (diff identyczny jak na starcie: 47+/5−).

## 5. Testy

### 5.1 Test automatyczny (piksele, nie JSON)

`tests/test_chart_unit_position_and_clipping.py` renderuje HUD przez `compose_overlay` i mierzy atrament tekstu na kanwie.

- **75/75 PASS** na poprawionym kodzie.
- Na oryginalnym `chart.py` nie przechodzi 65 z ówczesnych 72 testów — testy faktycznie wykrywają błąd.

Zakres: Unit X przesuwa jednostkę poziomo dokładnie o `Unit X · chart_w`, Unit Y pionowo o `Unit Y · chart_h`, liczba się nie rusza; Pos X/Y przesuwa wartość i jednostkę razem; kombinacje Value/Units (oba, sama wartość, sama jednostka, nic); brak obcinania dla 0/65/120/999 RPM w 480p/1080p/4K przy czterech ustawieniach przesunięć; zgodność przechwycenia GPU z podglądem; korpus wykresu bez zmian po dodaniu marginesu.

### 5.2 Regresja istniejących testów

Zestaw `-k "chart or golden or text_unit or etap5 or etap8m or etap10m or parity or compositor or overlay"`: lista niepowodzeń **identyczna przed i po zmianie** (30 FAILED + 11 ERROR w obu przypadkach, m.in. `test_text_unit_offsets.py`, `test_amd_native_etap5b.py`, błędy importu w `test_auto_telemetry_source_order.py`). Te niepowodzenia istniały wcześniej i nie były przedmiotem zadania.

### 5.3 Regresja pozostałych wskaźników chart

Porównanie bajtowe stary/nowy renderer, 8 wskaźników (`speed_text`, `alt_text`, `fit_power_text`, `temp_text`, `battery_text`, `fit_heart_rate_text`, `fit_cadence_text`, `exposure_text`) × 3 rozdzielczości = 24 przypadki: **0 różnic** przy zerowych przesunięciach (rozmiar, środek, bajty) i **0 różnic** korpusu wykresu przy Unit 0,21/0,37.

### 5.4 Rzeczywisty podgląd (GUI, offscreen)

Dane: `C:\GoPro\2026-11-02\GX010418.MP4` + `2026-11-02_14-55-08.fit` (4K, 5649 klatek). Para użyta we wcześniejszych raportach tego repo; katalogu `Video/` z `BENCHMARKS.md` w tym repo nie ma, więc kanoniczne zestawy nie były dostępne.

Zmiany wysyłane przez `sig_property_changed`, tak jak z edytora właściwości (`gui_probe/probe_result.json`, `gui_probe_montage.png`):

| Krok | Wynik |
|---|---|
| Unit X +0,10 / −0,20 / 0 | RPM przesuwa się poziomo, liczba stoi |
| Unit Y −0,30 / +0,37 | RPM przesuwa się pionowo |
| Pos X 0,06, Pos Y 0,05 | tytuł, wartość i jednostka przesuwają się razem (dotychczasowy kontrakt) |
| Units off → on | RPM znika i wraca na tę samą pozycję (klatka identyczna) |
| Value off, oba off, Units on | sama jednostka / nic / jednostka na ustawionej pozycji |
| czas do odświeżonego podglądu | 102–150 ms, mediana 109 ms |
| zdarzenia ładowania / przygotowania HUD / postępu | **0** przy wszystkich 17 zmianach |
| zapis layoutu → odczyt z dysku | Unit X 0,21 / Unit Y 0,37 zachowane; klatka HUD identyczna |
| różne wartości kadencji (seek 20/45/90/120/150 s) | napis kompletny |

Sonda kończy się kodem 139 (błąd przy zamykaniu okna w trybie offscreen, po zapisaniu wyników) — nie dotyczy funkcji.

### 5.5 Rzeczywiste eksporty

Ścieżka przycisku Eksport (`generic_d3d11_real_export.py`), klatka 60, wszystkie pliki zwalidowane jako poprawne.

**Układ domyślny (Pos X 0,02 — przypadek zgłoszonego obcinania):** „35 RPM" w całości w Generic D3D11 (4K/1080p/480p), CPU x265 (4K/1080p/480p), AMD Native (4K/1080p). `exports/montage_default_layout.png`.

**Układ zgłoszony (Pos 0,02/0,02, Unit X 0,21, Unit Y 0,37)** wczytany jako preset startowy: wartość i jednostka kompletne, jednostka w tym samym miejscu we wszystkich backendach. `exports_reported_setup/montage_reported_setup.png`.

Porównanie regionu kadencji po kodowaniu HEVC (próg różnicy > 32):

| Para | max_diff | MAE | different_pixels |
|---|---|---|---|
| Generic vs CPU, 4K | 70 | 1,388 | 43 |
| Generic vs CPU, 1080p | 65 | 1,58 | 11 |
| Generic vs CPU, 480p | 40 | 1,935 | 3 |
| AMD blend vs AMD split-kafel, 4K | 65 | 0,022 | 1 |
| Generic vs AMD, 4K | 84 | 2,857 | 15182 |

Różnica Generic↔AMD jest taka sama w układzie domyślnym (15231) i pochodzi z prawej części kadru (gauge — inne odwzorowanie kolorów AMD/HLG); w obszarze tekstu wykresu AMD stary↔nowy różni się tylko tam, gdzie tekst przestał być obcinany i przesunął się o 4 px. Porównania sprzed kodowania (AGENTS §12) dla eksportów nie wykonano — pikselową zgodność przed kodowaniem dowodzi test 5.1.

**Podgląd vs eksport** — znormalizowana pozycja prawego dolnego rogu jednostki: podgląd (1116×628) 0,3808 / 0,8806; Generic i AMD 4K 0,3815 / 0,887; Generic 1080p 0,3807 / 0,8843. Zgodność pozioma do 0,1 %, pionowa do 0,6 % wysokości. Różnica pionowa wynika z istniejących stałych pikselowych w układzie wykresu (marginesy 8 px i 4 px nie skalują się z rozdzielczością) — NOT PROVEN jako identyczność pikselowa między różnymi rozdzielczościami; przy tej samej rozdzielczości identyczność potwierdza test 5.1.

## 6. Wydajność

AMD Native, 4K, 5649 klatek, układ domyślny, ten sam materiał (narzędzie nie ogranicza liczby klatek dla AMD):

| Kod | RENDER FPS |
|---|---|
| oryginalny `chart.py` | 37,62 |
| poprawiony | 37,69 |
| poprawiony, układ zgłoszony (ścieżka blend) | 37,61 |

Mikro-benchmark renderera wykresu, 4K, ms na wywołanie:

| Konfiguracja | ścieżka pełna stary → nowy | split stary → nowy |
|---|---|---|
| Pos X 0 | 0,479 → 0,485 | 0,066 → 0,145 |
| Pos X 0,02 (domyślna) | 0,447 → 0,524 | 0,067 → 0,141 |
| Unit 0,21/0,37 | — → 0,570 | — → 0,560 |

Ścieżka split kosztuje ok. 0,08 ms więcej na wykres na klatkę (kafel składany na wycinku warstwy statycznej); bez mierzalnego wpływu na FPS eksportu.

## 7. Izolacja backendów

- **AMD Native**: bez zmian w DLL i w `amd_native_exporter.py`. Zmiana widoczna: wartość wykresu 4 px w lewo (zgodnie z podglądem) i brak obcinania. Przetestowane eksportem.
- **Generic D3D11 / CPU x265 / podgląd**: wspólny `compose_overlay`; przetestowane.
- **NVIDIA Native**: NOT TESTED (brak karty; w systemie tylko AMD Radeon). Kod natywny rysuje wartość wykresu sam w DLL — **nie obsługuje Unit X/Y** i nie korzysta z marginesu. Dodane 5 linii przywraca dawny prostokąt warstwy statycznej, więc geometria NVIDIA powinna pozostać bez zmian — NOT PROVEN.
- **Intel Native**: NOT TESTED (brak karty). Korzysta ze wspólnego renderera wykresu.

## 8. Ryzyka i sprawy na później

1. Zmiana zachowania: `Value` off + `Units` on rysuje teraz samą jednostkę (wcześniej nic). Istniejące projekty z odznaczonym `Value` i domyślnie zaznaczonym `Units` zobaczą jednostkę.
2. Wyłączenie `Units` przesuwa liczbę do prawej kotwicy (napis jest wyrównany do prawej) — zachowanie dotychczasowe, nie zmieniane.
3. NVIDIA Native ignoruje Unit X/Y dla wykresów (wymaga zmiany DLL — poza zakresem).
4. Wartości dłuższe niż 6 znaków przy dużym ujemnym `Pos X` mogą wyjść poza stały margines z lewej strony (w ścieżce split zostaną przycięte do obrazu).
5. Między ścieżką split a pełną pozostają 2 różne piksele w obszarze kursora wykresu — istniały przed zmianą, poza zakresem.
6. Obrót wykresu (90/180/270) z marginesem: korekta środka zaimplementowana, NOT TESTED.

## 9. Podsumowanie

| Kryterium | Wynik |
|---|---|
| Przyczyna obcinania ustalona i usunięta | PASS |
| Unit X/Y przesuwa jednostkę natychmiast, bez przeładowania | PASS (mediana 109 ms, 0 zdarzeń ładowania) |
| Położenie zachowane po zapisie i odczycie | PASS |
| Kombinacje Value / Units | PASS |
| 0/65/120/999 RPM, 480p/1080p/4K | PASS (test automatyczny) |
| Podgląd, CPU x265, Generic D3D11, AMD Native | PASS |
| NVIDIA Native, Intel Native | NOT TESTED |
| Regresja innych wykresów | PASS (0 różnic bajtowych) |
| Wydajność eksportu | PASS (AMD 37,62 → 37,69 FPS) |
| Test automatyczny pozycji renderowanego tekstu | PASS (75 testów) |
