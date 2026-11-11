# Zmiana źródła FIT / GPX / GPMF — nieaktualne dane HUD i parytet z nowym przygotowaniem

**Wynik: PASS** (NVIDIA / Generic / CPU). Zastrzeżenia: FIT i GPX sprawdzone na danych kontrolowanych, bo nie było potwierdzonej pary wideo/FIT w tej sesji. Przełączenie wskaźnika odległości świadomie zostaje przy pełnej przebudowie.

Stan początkowy: `main` @ `a2f6ec2`, drzewo z wcześniejszymi niezatwierdzonymi zmianami (zachowane), produkcyjna DLL NVIDIA `790de0e9…` (niezmieniona). Materiał: `K:\GoPro\2026-11-06\GX010429.MP4` (28:37, 51 466 klatek), klatka 13696 = 07:37, bez FIT i GPX, kopia `def_layout.json` (speed_text gauge i alt_text bar, `source=fit`, `auto_scale`), izolowane APPDATA/LOCALAPPDATA/TELEM_CACHE_ROOT.

## 1. Czy błąd został odtworzony — TAK, na wszystkich trzech backendach

Scenariusz A→B→C→D w jednej sesji GUI (sygnał `sig_property_changed`, ten sam co panel właściwości) oraz E = świeże wczytanie z `source=gpmf`.

| Ścieżka (przed poprawką) | B: fit → gpmf bez przeładowania | E: świeże gpmf |
|---|---|---|
| Podgląd CPU (rzeczywisty `_render_preview_sync`) | speed_text i alt_text **nie rysowane** | rysowane: 15,4 km/h, 71 m |
| Podgląd NVIDIA | wartości poprawne, **zakresy błędne**: gauge 0–30, bar 0–1000 | gauge 0–50, bar ~0–75 (auto_scale) |
| Eksport bezpośredni Generic i CPU (90 kl.) | wskaźniki **pominięte w MP4** | rysowane |
| Eksport bezpośredni i kolejka NVIDIA w tej samej sesji | zakresy 0–30 / 0–1000 | auto zakresy |
| framemd5 MP4 vs E | **różne** dla nv / generic / cpu / kolejki | — |

Eksporty „przed” wykonano tym samym skryptem z logiką sprzed poprawki, odtworzoną w procesie testu (`LEGACY_NO_REBIND=1`, wyłącza wyłącznie nowe sprawdzenie powiązań). Repozytorium nie było przy tym cofane.

**Korekta poprzedniego raportu:** w `RAPORT_NVIDIA_HYBRID_COMPASS_GPMF_PARITY.md` NVIDIA po przełączeniu uznano za „to samo co świeże wczytanie”. Dotyczyło to tylko wartości. Zakresy gauge i bar były nieaktualne.

## 2. Przyczyna

1. `is_hud_provider_compatible` uznaje provider za zgodny, gdy istnieje kanał `metric_<source>_<field>`. Celowo — kanały wszystkich źródeł przygotowuje się z góry.
2. GUI (`preset_mixin`, `preview_mixin`, `indicator_mixin`) przy takiej zgodności **mutuje** `provider.data_layout` i używa starego providera. Magazyn `_HUD_DATA_STORE` zwraca ten sam obiekt także pod nowym fingerprintem.
3. Kanały czyta tylko `provider.frame()` → `bind_metric_values` (`indicator_values`) i NVIDIA `#value`. Pozostałe dane zależne od źródła pochodzą z przygotowania pod stare źródło:
   - kolumny `speed`/`alt` (legacy `speed_value`/`alt_value`) i `ind_<key>`;
   - `static.indicator_availability` (podgląd CPU i workery eksportu ukrywają wskaźnik);
   - `static.auto_ranges` (zakresy gauge i bar we wszystkich backendach);
   - `nvidia_states.bin` (speed_str / altitude_str).
   Dzieci eksportu CPU i Generic (`worker_cache`) czytają kolumny i static bezpośrednio, nie przez `provider.frame()`.
4. Powrót C (gpmf → fit) zwracał oryginalny obiekt, którego `data_layout` był już zmutowany na gpmf. `indicator_values` pokazywały wtedy wartości GPMF pod `source=fit`. Ukryte tylko dlatego, że w projekcie nie było FIT.

Uwaga: przygotowany model buduje wektorowy `telemetry_precompute.build_telemetry_cache` (`resolve_column`), nie `frame_data`. Poprawka odtwarza dokładnie tę ścieżkę.

## 3. Naprawa (wspólna logika providera i cache, bez obejść per backend)

- **Nowy `src/hud_source_rebind.py`**
  - `source_binding_changes(provider, layout)` porównuje powiązania speed/alt (`*_visual`/`*_text`) oraz źródeł wskaźników metrycznych z `provider.prepared_data_layout` (niemutowalna kopia z chwili przygotowania).
  - `rebind_prepared_hud_data(data, ctx)` tworzy nowego providera:
    - przelicza **tylko** zmienione kolumny `ind_*` oraz `speed`/`alt` tym samym `resolve_column` na tej samej siatce czasu (z `target_ts`, int64 µs) i z tymi samymi regułami pierwszeństwa i fallbacku co `build_telemetry_cache`;
    - pozostałe kolumny współdzieli przez referencję;
    - dla zmienionych kluczy aktualizuje availability (z `layout._indicator_availability`, jak przy przygotowaniu) i `auto_ranges` (`compute_indicator_auto_ranges`);
    - zapisuje manifest kolumn dla procesów eksportu: nowe pliki tylko dla zmienionych kolumn, reszta przez ścieżki bezwzględne.
  - Przypadki nieobsłużone zwracają `None` i zostają przy dotychczasowej pełnej przebudowie: odległość (fallback i `max_distance_m`), widok eksportu z wycięciami, provider bez kolumn na dysku.
- **`prepared_intel_hud_data`:** kandydat zgodny, ale z innymi powiązaniami źródeł, jest przewiązywany (`DATA_REBIND`), a nie zwracany jako stary obiekt. Kandydaci z tymi samymi źródłami mają pierwszeństwo.
- **`is_hud_provider_reusable`** = zgodny **i** te same powiązania. Używane w czterech miejscach GUI, które mutowały `data_layout`. Przy zmianie źródła `_on_property_changed` loguje `DATA_REBIND` i oddaje providera do readiness (bez pełnego przeliczania). `is_hud_provider_compatible` bez zmian, więc istniejące testy kontraktu przechodzą.
- **`prepared_data_layout`** jest zapisywany przy tworzeniu providera (in-process i w procesie potomnym), przenoszony przez pickle oraz do widoku eksportu.
- **`prepared_native_hud.derive_native_states`:** kopia `nvidia_states.bin` z nadpisaniem tylko pól speed/alt (float32 i `"%.1f"`/`"--"` jak w `prepare_native_states`). DLL NVIDIA bez zmian.
- Rozróżnienia zachowane: źródło niedostępne → wskaźnik ukryty i brak wartości (bez wartości ze starego źródła); źródło dostępne bez próbki → placeholder; 0 km/h → wartość 0,0 (test).

## 4. Wartości legacy i metric — przed i po (GX010429, klatka 13696)

| Krok | availability (layout / klatka) | speed_value | alt_value | iv speed / alt | metric_gpmf speed / alt | provider |
|---|---|---|---|---|---|---|
| A fit | False / False | None | None | — / — | 15,418 / 70,946 | P0 |
| B gpmf **przed** | True / **False** | **None** | **None** | 15,418 / 70,946 | 15,418 / 70,946 | P0 (zmutowany) |
| C fit **przed** | False / False | None | None | **15,418 / 70,946** (stare gpmf) | jw. | P0 |
| B gpmf **po** | True / True | 15,418 | 70,946 | 15,418 / 70,946 | jw. | P1 (rebind) |
| C fit **po** | False / False | None | None | — / — | jw. | P0 (oryginał) |
| D gpmf **po** | True / True | 15,418 | 70,946 | 15,418 / 70,946 | jw. | P1 (z magazynu) |
| E świeże gpmf | True / True | 15,418 | 70,946 | 15,418 / 70,946 | jw. | nowy |

Wartości referencyjne z poprzedniego raportu (15,418 km/h, 70,946 m) potwierdzone.

**Pełny parytet providera B/D vs E (wszystkie 51 466 klatek):**
- kolumny `speed`, `alt`, `dist`, `ind_speed_text`, `ind_alt_text`, `target_ts`: identyczne bitowo;
- availability, `auto_ranges` (speed 0,094–41,873, alt 4,139–77,033) i `ind_keys`: równe;
- `nvidia_states.bin` (33 761 696 B): 0 różnych rekordów.

## 5–6. NVIDIA / Generic / CPU — podgląd i eksport po poprawce

| Test | Wynik |
|---|---|
| Podgląd CPU i NVIDIA, B oraz D vs E, kl. 13696 | max_diff 0, MAE 0, different_pixels 0 (przed: 13 531 / 10 316 px) |
| Seek po zmianie źródła: 02:00, 07:37, 20:00 × CPU/NVIDIA × B/D vs E | wszystkie max_diff 0 |
| Eksport bezpośredni NVIDIA, Generic, CPU + kolejka NVIDIA w tej samej sesji, 90 kl., po przełączeniu vs świeże gpmf | framemd5 **identyczne** dla wszystkich czterech, dwukrotnie (druga seria na odciążonej maszynie) |
| Statusy eksportów | direct: output_validation `valid`, audio obecne; kolejka `done`; HEVC Main10 HLG, 90 pakietów, AAC LC |
| Testy kontrolowane `tests/test_hud_source_rebind.py` (10) | rebind == świeże przygotowanie dla gpmf↔fit, fit/gpx↔gpx/fit, gpx→gpmf, mieszane; 0 km/h; źródło niedostępne; współdzielenie kolumn; magazyn i powrót do oryginału; odległość → pełna przebudowa |

FIT i GPX: dane kontrolowane (trzy źródła o różnych wartościach, odcinek 0 km/h). Rzeczywistej pary wideo/FIT w tej sesji nie weryfikowano. Proponowana, niekanoniczna para z wcześniejszego GUI użytkownika to `K:\GoPro\2026-10-30\GX010412.MP4` + `2026-10-30_14-05-59.fit`. Wymaga potwierdzenia, więc rzeczywisty scenariusz FIT pozostaje **NOT TESTED**.

## 7. Czas reakcji GUI

Od emisji zmiany do pierwszej nowej klatki podglądu (asynchroniczna ścieżka GUI), dwa przebiegi na odciążonej maszynie:

| | B fit→gpmf | C →fit | D →gpmf | Wynik wizualny |
|---|---|---|---|---|
| Przed (logika legacy) | 0,446 / 0,458 s | 0,428 / 0,222 s | 0,227 / 0,244 s | **błędny** |
| Po | 0,583 / 0,400 s | 0,221 / 0,429 s | 0,443 / 0,240 s | zgodny z E |

- `DATA_REBIND` na 51 466 klatkach: 320 / 349 ms (raz na nową kombinację źródeł); kolejne przełączenia trafiają do magazynu.
- Pierwotna wersja trwała 596 ms. Obniżono do ~190 ms (syntetycznie) przez siatkę µs zamiast konwersji datetime i zwarty JSON manifestu.
- Etap „Przeliczanie HUD” (`PROJECT HUD DATA PREPARE start`) **nie uruchamia się** po zmianie źródła (pełne przygotowanie: 13,1 s).
- Start eksportu po przełączeniu vs świeży (seria cicha): NVIDIA 2,9 vs 2,8 s, Generic 5,9 vs 5,8 s, CPU 13,6 vs 13,6 s; FPS pipeline NVIDIA 405/398 vs 401/402. Pierwsza seria różniła się 0,6 s, bo pokrywała się z profilowaniem; w powtórzeniu różnica zniknęła.

## 8. Regresja

- **pytest celowany:** 115 PASS, 1 SKIP, 1 XFAIL (nowe testy, kontrakt providera, kompas, NVIDIA kanał, mapa).
- **pytest szeroki (110 plików):** 805 PASS, 20 FAIL, 37 SKIP. Te same 20 porażek występuje **identycznie** w kopii repozytorium bez zmian tego etapu, więc nie są skutkiem poprawki. Dotyczą m.in. katalogu eksportu, cache GPMF, map broker, ISO/SHUT 799000 µs i brakujących mediów. Plik `test_auto_telemetry_source_order.py` ma niezależny ImportError kolekcji.
- **Produkcyjna DLL NVIDIA `790de0e9…`, kolejka 600 kl.:**

  | Materiał | VBR / QP | FPS | Moc / energia | Rotacja | Format i dźwięk |
  |---|---|---|---|---|---|
  | GX010422 | Default VBR 40M, 43,9 Mb/s; QP mean 26,82 (I 24,67 / P 26,83, zakres 21–30) | pipeline 383,6 | 42,1 W śr. / 85,3 W maks., 0,043 Wh | source_rot180 → displaymatrix 180° | Main10/HLG BT.2020, 600 pkt, AAC LC 939 pkt, LIVE MUX `audio=copy`, brak plików audio pośrednich |
  | GX010429 | QP mean 23,06; 43,0 Mb/s | 457,9 | 34,7 W śr., 0,039 Wh | rot180 → 180° | jw. |

  W/Wh i QP są też w podsumowaniach eksportów bezpośrednich (np. NVIDIA 19,6 W śr., QP 21,1).
- **Zachowane:** kanał `compass#heading` i niezależny kurs mapy (pikselowo identyczne podglądy NVIDIA przed/po poza wskaźnikami speed/alt), mapa Q, cache tarczy kompasu i Segment Bar (kod nietknięty), prędkość 2D, kalibracja Hybrid, kolejka i podgląd. DLL i biblioteki natywne nie były przebudowywane.

## Zmienione pliki

- nowe: `src/hud_source_rebind.py`, `tests/test_hud_source_rebind.py`
- `src/ffmpeg/intel_native_exporter.py` — `prepared_data_layout`, `is_hud_provider_reusable`, rebind w `prepared_intel_hud_data`
- `src/prepared_hud_process.py` — `prepared_data_layout` dla providera z procesu potomnego
- `src/prepared_hud_frames.py` — pickle i widok eksportu przenoszą `prepared_data_layout`
- `src/prepared_native_hud.py` — `derive_native_states`
- `src/gui/qt/_mixins/preset_mixin.py`, `preview_mixin.py`, `indicator_mixin.py` — `is_hud_provider_reusable`; `DATA_REBIND`

Zakończenia linii zachowane (CRLF / CR CR LF). Usunięto dwa pliki-śmieci (`after_fresh.log/.rc`), które ta sesja omyłkowo utworzyła w katalogu głównym. `def_layout.json`, MP4/FIT i ustawienia użytkownika bez zmian.

## Ryzyka i ograniczenia

- Rebind (~0,3 s) wykonuje się synchronicznie w ścieżce readiness GUI.
- Przełączenie źródła wskaźnika odległości oraz projekty z wycięciami (IN/OUT) nadal wykonują pełną przebudowę (poprawną, ale wolną).
- Komunikat `DATA_REBUILD` przy drugim wskaźniku tej samej zmiany (provider już oddany do readiness) jest mylący — przebudowa nie następuje.
- Przy niestandardowym `interpolation_policy` wartości `bind_metric_values` (podgląd) i kolumny (eksport) mogą się różnić w ten sam sposób jak przed poprawką (istniejąca różnica, poza zakresem).
- Lean indicator w podglądzie NVIDIA rysuje sam tekst bez ikony — istniejąca różnica, poza zakresem.

Dowody: `J:\pip\tmp\hud-source-switch\` (`before_*`, `after_*`, `seek_*`, `time_*`, `exp_*`, `regression\`, porównania PNG, logi pytest).

| Obszar | Wynik |
|---|---|
| Odtworzenie (NVIDIA / Generic / CPU) | **PASS** — błąd potwierdzony we wszystkich |
| Wynik po zmianie źródła == świeże przygotowanie | **PASS** (bitowo / framemd5 / pikselowo) |
| Bez pełnego przeliczania, czas reakcji | **PASS** (rebind 0,32–0,35 s, brak „Przeliczanie HUD”) |
| FIT / GPX | **PASS** na danych kontrolowanych; rzeczywista para FIT **NOT TESTED** |
| Regresja NVIDIA (VBR, QP, rotacja, W/Wh, HLG, LIVE MUX) | **PASS** |
| Całość | **PASS** |
