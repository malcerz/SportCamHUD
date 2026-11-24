# RAPORT — wskaźnik RPM (wykres kadencji): wartość, obcinanie jednostki, Unit X/Y

Data: 2026-11-15 · gałąź `main` · HEAD `04f1c77` · zmiany niezacommitowane, bez push · DLL bez zmian.

## 1. Zadanie

„-- RPM” na zrzucie, obcięty napis jednostki przy wykresie, regulatory Unit X/Y nie przesuwają jednostki.
Naprawić w rzeczywistym podglądzie i eksporcie; krótkie testy.

## 2. Dane testowe

Niekanoniczne (plików z `BENCHMARKS.md` nie ma na tej maszynie), parowanie zgłoszone przed użyciem i potwierdzone danymi:
`K:\GoPro\2026-11-05\GX010428.MP4` + `K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit` —
kadencja FIT 13:52:43–15:01:54 UTC (2079 próbek, 1645 niezerowych) pokrywa cały film (14:29:02–15:01:55).
Drugi klip z tej samej aktywności, `GX010427.MP4`, użyty tylko do scenariusza „brak danych”.
Zrzut użytkownika: `Pictures\Screenshots\Zrzut ekranu 2026-11-15 070129.png`.

## 3. Diagnoza (osobno dla każdego objawu)

### 3.1 Przepływ kadencji

FIT `cadence` → `frame_data.prepare_overlay_frame_data` (`extra_indicators["fit_cadence_text"] = (wartość, "rpm", "Cadence")`)
→ model HUD (`PreparedHUDFrameProvider`) → (a) kompozytor CPU `chart.py` (podgląd Qt, Generic D3D11, CPU) z tekstem
`"<wartość> rpm"`, (b) NVIDIA Native: `prepare_native_states` (`cadence_rpm`, `cad_str`) → DLL `ChartIndicator::RenderRef`.

### 3.2 Czy dane istnieją i skąd „--”

* GX010428 + FIT: przeskanowano 5915 klatek (co 10.) — **0 klatek bez kadencji**. Podgląd CPU, podgląd NVIDIA Native i
  rzeczywisty eksport NVIDIA pokazują wartości (30, 57, 68, 0 RPM). Ścieżka wartości działa; **nie znaleziono błędu, który
  dawałby „--” przy istniejących danych**.
* Jedyny odtworzony przypadek „-- RPM”: GX010427 + ten sam FIT, klatki 0–150 (pierwsze 5 s). Film zaczyna się o
  13:52:39.85, pierwsza próbka kadencji FIT jest o 13:52:45 — zegarek zaczął zapis ok. 5 s po kamerze. To rzeczywisty brak
  danych, więc „--” jest tam poprawne (kadencja nie jest generowana).
* Zrzut użytkownika ma obcięty napis, czyli pochodzi z renderera CPU (podgląd), a kolejka na wcześniejszym zrzucie zawiera
  zadania GX010427 — to zgadza się z powyższym przypadkiem. **Nie mogę jednak potwierdzić, z której klatki i którego klipu
  jest zrzut**; jeśli „--” pojawia się poza pierwszymi sekundami klipu, potrzebny jest numer klatki / czas.

### 3.3 Obcinanie napisu (przyczyna znaleziona)

`chart.py` rysował tekst wartości w obrazie wykresu o stałej szerokości `chart_w + 8`. Domyślny layout ma
`text_offset_x = 0.02` (Pos X), co przesuwa tekst o 19 px w prawo — 11 px + obrys poza obraz, więc ostatnia litera
(„M” w „RPM”) była ucinana. Dotyczy renderera CPU: **podgląd Qt, Generic D3D11, eksport CPU**. NVIDIA Native rysuje tekst
bez tego przycięcia, dlatego tam napis był cały (różnica między podglądem a eksportem NVIDIA).

### 3.4 Unit X/Y (przyczyna znaleziona)

Pola `unit_offset_x/y` są w zakładce Text dla wszystkich form, ale czytał je tylko `text.py`. Wykres rysował
`"57 rpm"` jako jeden napis (CPU), a DLL NVIDIA jako `wartość + sufiks` — żadna ścieżka wykresu nie znała osobnej pozycji jednostki.

### 3.5 Geometria tekstu: Qt Preview / Generic / NVIDIA Native

Qt Preview i Generic używają tego samego kodu (`chart.py`). NVIDIA Native bierze pozycję z tych samych wzorów
(`value_right_x = px + chart_w + tox`), ale rasteryzuje DirectWrite zamiast Pillow — różnica ok. 1 px i w antyaliasingu.

## 4. Naprawa

| Plik | Zmiana |
|---|---|
| `src/indicators/chart.py` | `chart_unit_offsets`, `split_value_unit`, `value_unit_layout`, `text_overflow_padding`; w ścieżce pełnego obrazu tekst wychodzący poza obraz **powiększa obraz symetrycznie** zamiast być ucinany (środek obrazu bez zmian → wykres się nie przesuwa); Unit X/Y rysują jednostkę jako osobny napis przesunięty o offset, liczba zostaje na miejscu |
| `src/ffmpeg/nvidia_native_exporter.py` (`apply_ref_charts_to_native`) | przy niezerowym Unit X/Y jednostka jest rysowana w warstwie statycznej wykresu tą samą geometrią co w CPU (warstwa w razie potrzeby powiększana), a DLL rysuje samą liczbę; bez offsetu nic się nie zmienia |
| `tools/rpm_chart_probe.py` (nowy) | sonda: przepływ kadencji + wycinki podglądu CPU i NVIDIA Native |
| `tools/cut_export_probe.py` | opcja `--layout-set wskaźnik.pole=wartość` |
| `tests/test_chart_value_unit_position.py` (nowy) | 6 testów |

Zachowane: layout bez offsetów i bez tekstu poza obrazem daje obraz o tym samym rozmiarze i położeniu (test); decyzja o
powiększeniu liczy się po glifach bez obrysu, więc dotychczasowe przycięcie obrysu na górnej krawędzi (wartość przy Pos Y = 0)
zostaje jak było. `def_layout.json` nie był modyfikowany (SHA bez zmian), pole `unit_offset_*` jest opcjonalne.
Skala Unit X/Y jest taka jak w `text.py`: ułamek szerokości / wysokości kadru.

## 5. Testy (krótkie)

| Test | Wynik |
|---|---|
| `tests/test_chart_value_unit_position.py` | 6/6 PASS |
| istniejące testy wykresów (`tests/test_*chart*.py`) | 154 passed, 1 skipped, 7 failed — **te same 7 nie przechodzi na `chart.py` z HEAD** (sprawdzone podmianą pliku), nie pochodzą z tej zmiany |
| podgląd: CPU + NVIDIA Native, klatka 29571 (FIT = 57 rpm), layout domyślny | PASS — „57 RPM” w całości w obu |
| podgląd: Unit X = 0.012, Unit Y = −0.02 | PASS — jednostka przesunięta w prawo i w górę w obu rendererach, liczba na miejscu |
| eksport NVIDIA Native nr 1: 90 klatek przez granicę wycięcia, z FIT (przed poprawką wykresu) | PASS — 68 RPM (źródłowa 8999), 0 RPM (źródłowa 51931), napis cały |
| eksport NVIDIA Native nr 2: 60 klatek, Unit X/Y jak wyżej | PASS — 60/60 klatek, jednostka w tej samej pozycji co w podglądzie |
| brak danych: GX010427, klatki 0–150 | „-- RPM” poprawne (przed pierwszą próbką FIT) |

Liczba klatek: eksport **150** (90 + 60); podgląd 5 klatek (3 z nich w obu rendererach); skan danych 5915 + 456 klatek
(bez renderowania). Łączny czas testów ok. 11 minut (6 wczytań projektu po ok. 75 s + 2 eksporty). Kody wyjścia sond i
harnessu: `0xC0000005` po zapisaniu wyniku (znana usterka zamykania harnessu, obecna też na HEAD); pliki wynikowe kompletne,
brak osieroconych procesów.

## 6. Porównanie obrazu przed i po

`Raporty/RPM_VALUE_UNIT_POSITION_FINAL_FIX/rpm_compare.png`:

| | CPU (podgląd Qt / Generic) | NVIDIA Native |
|---|---|---|
| przed | „30 RP▯” — ostatnia litera ucięta | „30 RPM” cały |
| po | „57 RPM” cały | „57 RPM” cały |
| po, Unit X/Y | „57” + „RPM” przesunięte | „57” + „RPM” przesunięte, ta sama pozycja |

CPU vs NVIDIA Native w obszarze nagłówka wykresu (1100×140 px = 154 000 px), po poprawce:
max_diff 255, MAE 1.08, different_pixels 2704 (layout domyślny); max_diff 255, MAE 1.11, different_pixels 2504 (Unit X/Y).
Różnice leżą na krawędziach glifów (Pillow vs DirectWrite, ok. 1 px) — nie jest to parytet pikselowy i nie był nim przed zmianą
(pomiaru „przed” w tych samych klatkach nie wykonano).
Eksport: `export_nvidia_unit_xy_frame29571.png`, `export_nvidia_before_cut_68rpm.png`, `export_nvidia_after_cut_0rpm.png`.

## 7. NOT TESTED / ryzyka

* **AMD i Intel (ścieżka GPU wykresu, tryb split)**: nie zmieniane — tam wartość jest osobnym kafelkiem przycinanym do
  obrazu wykresu; obcinanie i brak Unit X/Y pozostają. NOT TESTED (brak sprzętu), do osobnego zadania.
* Generic D3D11 i eksport CPU: używają poprawionego `chart.py`, ale rzeczywisty eksport nie był uruchamiany (limit testów).
* Unit X/Y w oknie GUI (suwaki w edytorze właściwości): sprawdzone przez ustawienie pola w layoucie i przebudowę modelu,
  nie przez klikanie suwaków.
* Wykres tętna używa tego samego kodu — zmiana obejmuje go tak samo; obrazem nie sprawdzany.
* Renderer CPU przy tekście poza obrazem tworzy powiększony obraz co klatkę (dodatkowa kopia ok. 1.7 MB) — wpływ na FPS
  eksportu CPU/Generic nie mierzony (benchmarki wyłączone z zakresu).
* Zauważone, nie badane: kursor wykresu kadencji stoi przy prawej krawędzi dla klatek ze środka filmu (podgląd CPU,
  podgląd i eksport NVIDIA) — wygląda na osobny problem osi czasu wykresu.
* Pierwotne „-- RPM” ze zrzutu: przyczyna wskazana jako brak próbek FIT na początku klipu, ale tożsamość klatki ze zrzutu
  jest **NOT PROVEN**.

## 8. Podsumowanie

| Kryterium | Wynik |
|---|---|
| RPM pokazuje wartość z FIT tam, gdzie FIT ją ma | PASS (ścieżka działała; brak błędu do naprawy) |
| „-- RPM” tylko przy rzeczywistym braku danych | PASS w odtworzonym przypadku; zrzut użytkownika NOT PROVEN |
| Jednostka w całości widoczna (CPU: podgląd Qt / Generic) | PASS |
| Unit X/Y przesuwa jednostkę w podglądzie i eksporcie NVIDIA | PASS |
| Zgodność podglądu i eksportu | PASS wizualnie; różnice rasteryzacji ok. 1 px |
| AMD / Intel GPU chart, rzeczywisty eksport Generic / CPU | NOT TESTED |

**STATUS: PARTIAL**
