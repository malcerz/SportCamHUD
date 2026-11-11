# RAPORT: GPMF P5 — walidacja, regresja i zabezpieczenie zmian

Data: 2026-11-11
Repozytorium: `C:\_DEV\SportCamHUD-generic` (`main`, HEAD `26298e2`, bez commit/push; `C:\_DEV\SportCamHUD` nie był modyfikowany)
Sprzęt: GMKtec M5 Ultra-R, AMD Ryzen 7 7730U + Radeon Graphics, Windows 11 Pro, Python 3.14.7
Wynik: **PARTIAL** (poprawność danych i zgodność na AMD wykazane; NVIDIA/Intel, pełna zgodność MP4 oraz „zielony" pełny pytest — patrz sekcje 7–8)

Narzędzia pomiarowe i wyniki pośrednie (poza repozytorium): `%TEMP%\claude\…\scratchpad` (`stageA.py`, `stageB.py`, `coldbench.py`, `gui_run.py`, JSON-y wyników, eksporty MP4).

---

## 1. Zmienione pliki (ten etap)

| Plik | Zmiana |
| :--- | :--- |
| `tests/test_slope_adversarial_boundaries.py` | **nowy**, 53 testy adversarial progów nachylenia |
| `tests/test_native_gpmf_build_guard.py` | **nowy**, 3 testy zabezpieczenia budowania GPSFix |
| `tests/test_slope_rendering.py` | 2 nieaktualne asercje zaktualizowane do obowiązującego kontraktu (+8/−2 linii, CRLF zachowane) |
| `build_native_gpmf.py` | flaga `--experimental-gpsfix-filter` (osobny katalog, zakaz zapisu pod `runtime/`) |
| `src/native/common/gpmf/gpmf_bindings.cpp` | filtr GPSFix za makrem `TELEM_GPMF_EXPERIMENTAL_GPSFIX_FILTER`; domyślnie logika produkcyjna; atrybut modułu `EXPERIMENTAL_GPSFIX_FILTER` |
| `src/telemetry_slope.py`, `src/telemetry_heading.py` | **tylko** usunięty nieużywany import `deque` (pozostały po optymalizacji); algorytmy bez zmian |

Nie zmieniono: `runtime/` (produkcyjny `telem_gpmf_native.pyd` — SHA `52bfceb3…` bez zmian, nie przebudowywano), `def_layout.json` (SHA `75f40d26…` przed i po), presetów, nagrań i plików FIT/GPX.

## 2. Wykryte i naprawione problemy

### 2.1 Bisekcja nachylenia — brak błędu, bez poprawki
Analiza `derive_slope_samples`:

- Bisekcja jest używana tylko gdy w aktywnym fragmencie historii nie ma ani jednego spadku dystansu (`last_descent <= history_start`, spadek = ścisłe `distance < poprzedni`, więc także mikrospadek 1e-9). Przy dowolnym spadku w oknie (także ≤ 1e-6 m, który nie jest nieciągłością) używany jest dotychczasowy przegląd liniowy → ten sam punkt bazowy co oryginał.
- Orzecznik `distance − d[m] >= window` jest monotoniczny po m dla niemalejących `d` (zaokrąglenie odejmowania jest monotoniczne), więc „co najmniej 20 m" to prefiks; ostatni element prefiksu = najnowszy kandydat, jak w przeglądzie od najnowszej.
- Powtórzone znaczniki czasu: pętla `while history_us[low] >= timestamp_us` pomija wiek 0 i cofa się wewnątrz prefiksu — jak oryginał. Starsze próbki mają wiek ≥ wieku bazy, więc warunek `age <= max_lookback` rozstrzyga ten sam kandydat.
- Resety dystansu, przerwy i sortowanie (`sorted` po czasie) działają przed pętlą i jak dotąd; granica `20 m`, `1e-6`, `max_lookback`, `100 %` — te same wyrażenia (całkowite µs: `(a−b)/1000000` = `total_seconds()`).

Testy adversarial (`test_slope_adversarial_boundaries.py`, wyrocznia = oryginalny algorytm): wartości na obu stronach progu okna (`w`, `nextafter(w)±`, `±1e-9`, `±1e-6`) dla `w ∈ {20, 0.1, 5.5}`; wiek bazy `lookback ± 2 µs`; mikrospadki `{0, 1e-7, 5e-7, 1e-6, nextafter(1e-6)±, 2e-6, 1e-3}` w każdej pozycji historii; stopy, powtórzone znaczniki, nieposortowane dane z resetami, przerwa dokładnie na granicy; 12 × 4000 próbek fuzz na siatce progów. **53/53 passed, bitowo identyczne.**
Kontrola czułości testów: wymuszenie bisekcji bez warunku monotoniczności → **21 testów pada** (po sprawdzeniu przywrócono plik).

### 2.2 Trzy nieudane testy `test_slope_rendering.py` — nieaktualne testy, nie regresja
Wszystkie 3 padają identycznie na czystym eksporcie `HEAD` (`git archive`), więc nie wynikają z optymalizacji ani zmian roboczych.

| Test | Przyczyna | Naprawa |
| :--- | :--- | :--- |
| `test_slope_source_binding_uses_requested_source_only[fit/gpmf]` | `prepare_overlay_frame_data` od baseline'u wykonuje dodatkowo globalny fallback `resolve_cache_value("distance","fit",…)` (statystyka `fit_distance_text`), niezwiązany z nachyleniem. Test zakładał, że to jedyne wywołanie. | Asercja ogranicza wywołania do pola `slope`: dokładnie jedno, z żądanego źródła. Powiązanie źródła nachylenia nie jest zmienione. |
| `test_slope_schema_registry_and_preset_are_configurable` | ETAP 11B: legacy schemat `bar_style="slope"` celowo ma `show_tick_labels`, a renderer wymusza `show_range_labels=False` („slope drew tick labels, not min/max"). | Test oczekuje `show_tick_labels` i potwierdza, że `show_range_labels` nie jest wystawione. Zachowanie HUD bez zmian. |

Wynik: `test_slope_rendering.py` 16/16.

### 2.3 Zabezpieczenie natywnego GPSFix
Stan wyjściowy: niezatwierdzony `gpmf_bindings.cpp` zawierał filtr GPSFix (`fix 2/3`, `speed2d`), którego produkcyjny `.pyd` nie ma — zwykła kompilacja zmieniałaby wynik (GX010370: 374 zamiast 1827 próbek prędkości).
Rozwiązanie: filtr jest teraz w `#ifdef TELEM_GPMF_EXPERIMENTAL_GPSFIX_FILTER … #else (logika produkcyjna: speed3d>1e-4 ? speed3d : speed2d) #endif`. `build_native_gpmf.py` bez flagi kompiluje wariant produkcyjny; z `--experimental-gpsfix-filter` definiuje makro, buduje do `build/native_gpmf_gpsfix_experimental` i odmawia zapisu pod `runtime/`.

Weryfikacja (kompilacja poza repozytorium, produkcyjny `.pyd` nietknięty), skrót `speed_samples`:

| Moduł | GX010370 | GX010316 |
| :--- | :--- | :--- |
| produkcyjny `runtime/…/telem_gpmf_native.pyd` | 1827, `b470eb64…` | 8363, `f15fb87f…` |
| **standardowa** kompilacja nowego źródła | 1827, `b470eb64…` ✔ identyczny | 8363, `f15fb87f…` ✔ identyczny |
| eksperymentalna (`EXPERIMENTAL_GPSFIX_FILTER=True`) | 374, `3b4f6e17…` (inny) | 8363, `1c632ab5…` (inny) |

Wniosek: standardowy build odtwarza produkcję; filtr nie jest aktywowany. Produkcyjny DLL nie wymaga przebudowy (jego nowy wariant ze znacznikiem `EXPERIMENTAL_GPSFIX_FILTER=False` można wgrać przy najbliższej okazji — **nie wgrywano**).

## 3. Wyniki zgodności bitowej (oryginał z `HEAD` vs obecny kod)

Porównywano znacznik czasu i bity `float64` (nie tolerancję).

| Zakres | Wynik |
| :--- | :---: |
| `derive_heading_samples` / `derive_slope_samples` / `derive_slope_from_streams` — dane rzeczywiste FIT/GPX + warianty (sekcja 4) | 1200 porównań, **0 różnic** |
| Zimna ścieżka GPMF (GX010418, GX010316, GX010370): `telemetry.npz` — 14 tablic na klip | **0 różnic** vs `HEAD`-owy kurs/nachylenie |
| `heading_samples`, `slope_samples` po `populate` i po odczycie cache | identyczne |
| Natywny moduł: poprzedni `.pyd` (listy krotek) vs obecny (tablice) — 21 pól, 2 klipy | **0 różnic** |
| Zakresy automatyczne HUD (`compute_indicator_auto_ranges`, wszystkie wskaźniki z `auto_scale`), GX010418 | identyczne (alt, ISO, ekspozycja, prędkość, temp., dystans) |

## 4. Wyniki FIT / GPX

Użyto rzeczywistych plików (tylko odczyt; nie przeszukiwano `C:\_DEV\SportCamHUD`): 11 plików FIT (`D:\GoPro`, `D:\testy`, `F:\`, `F:\DJI`, `F:\GoPro\…`, pulpit) i 4 pliki GPX (`F:\gpx\kowal`; `20.gpx` bez danych — pominięty). Strumienie zbudowane jak w `TelemetryDataManager` (`parse_fit`/`sync_fit_to_video`, `parse_gpx`/`sync_gpx_to_video`, wygładzanie średnią kroczącą 5, dystans z `resolve_distance_samples`).
Dla każdego pliku 10 wariantów: surowy, przerwy w telemetrii (3/12/40 s), skoki pozycji (±0,01°/−0,2°), brakujące/NaN/inf/tekstowe wartości i `None` współrzędnych, postoje (płaskie pozycja/dystans/prędkość), resety i mikrospadki dystansu (5e-7, 1e-6, 2e-6, −30 m, −1000 m), dane przetasowane, zdublowane znaczniki, próbkowanie co 10, strumienie obcięte/puste. 8 wywołań na przypadek (kurs z/bez prędkości, okno 10 s i bez wygładzania, nachylenie domyślne, bez wygładzania, okno 5 m/3 s, okno 100 m/60 s).

**150 przypadków × 8 = 1200 porównań, 0 różnic, 0 wyjątków (wszystkie wyniki niepuste).** Powtórzone po usunięciu importu `deque`: bez zmian.

Nieprzetestowane (**NOT TESTED**): pełny eksport z wideo sparowanym z tymi FIT/GPX (brak dowiązanych par VIDEO/FIT z `BENCHMARKS.md` na tym komputerze w repozytorium; kanoniczne wideo leży w `F:\_DEV\BikeRideHUD-amd\Video` i nie było użyte — poza zakresem tego etapu).

## 5. Zimne ładowanie GPMF (izolowany cache, `TELEM_CACHE_ROOT` per powtórzenie)

Metodyka: 1 przebieg rozgrzewkowy odrzucony (importy, cache dyskowy), następnie **7 powtórzeń, mediana**, każde z nowym pustym katalogiem cache. Etapy: `extract_gpmf_native` (parser + konwersja), `populate_telemetry_from_native`, `write_processed_cache`, `read_processed_cache_arrays + apply`. „Oryginał" = ten sam kod z podstawionym kursem/nachyleniem z `HEAD` (pozostałe etapy bez zmian).

| Klip | parser | populate | zapis cache | odczyt cache | **razem (bieżący)** | razem (oryginalny kurs/nachylenie) | raport P4 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| GX010418 | 14,1 | 46,5 | 24,8 | 25,9 | **115,3 ms** | 766,8 ms | 136 ms |
| GX010316 | 69,1 | 163,0 | 83,0 | 84,8 | **407,7 ms** | 777,8 ms | 413 ms |
| GX010370 | 14,3 | 43,1 | 24,9 | 27,7 | **110,3 ms** | 491,8 ms | 128 ms |

Kurs/nachylenie osobno (ms): GX010418 30,1/6,7; GX010316 76,7/38,2; GX010370 25,2/7,3 (oryginał: 630/39; 291/154; 363/34).

Różnice względem raportu P4 (136/413/128 ms) są metodologiczne: odrzucona rozgrzewka i mediana z 7 zamiast pojedynczych przebiegów; mierzony `TelemetryDataManager()` i odczyt przez `apply_processed_cache_arrays` (nie pełny odczyt jak w P4); inny stan dysku/CPU. Nie traktuję tego jako regresji ani poprawy.

`[LoadProfile] gpmf_decode_ms` w GUI (GX010418, izolowany APPDATA/cache): **228,5 ms** (bieżący, run kontrolny 309,7 ms z pierwszego przebiegu) vs **914,1 ms** (kurs/nachylenie z `HEAD`); raport P4: 263–265 ms. Liczba pomiarów GUI: 2 (bieżący) i 1 (oryginał) — **mniej niż 5 powtórzeń** wymaganych dla wydajności (**NOT TESTED** wg tego kryterium; GUI wolno startuje, rozrzut 229–310 ms obserwowany).

## 6. Eksport i backend GPU

Dostępny sprzęt: wyłącznie AMD (Radeon w APU). Eksport GUI z izolowanym APPDATA/`TELEM_CONFIG_DIR` (kopia `def_layout.json`), GX010418, domyślne opcje GUI (`encoder=amd`, `AMD_NATIVE_D3D11`, AMF HEVC, rozdzielczość źródła), **rzeczywisty backend AMD, nie fallback CPU**. `max_frames=300` został zignorowany przez ścieżkę — wyrenderowano cały klip (5649 klatek, ~137 s, `DIRECT_NATIVE_FPS` 42,2–42,6; pełne wideo, więc FPS nie jest porównywalny z bazą 1131 klatek z `AGENTS.md`).

| Przebieg | SHA-256 MP4 (początek) | Bajty |
| :--- | :--- | ---: |
| bieżący kod #1 | `3fe0ed9e…` | 947 912 469 |
| bieżący kod #2 (kontrola determinizmu) | `3fe0ed9e…` | 947 912 469 |
| kurs/nachylenie z `HEAD` #2 (`oracle2`) | `3fe0ed9e…` | 947 912 469 |
| kurs/nachylenie z `HEAD` #1 (`oracle`) | `29092ad3…` | 947 947 410 |

Trzy z czterech eksportów są identyczne bajt w bajt (w tym bieżący i „oryginalny"). Jeden przebieg (`oracle` #1) różni się od klatki 1861 (klatki 0–1860 identyczne w `framemd5`; dalej różnice o średnim |Δ| ≈ 1,5–4,3 w całym kadrze, bez przesunięcia klatek — najbliższa jest klatka o tym samym indeksie). W tym przebiegu `heading_bits`, `slope_bits`, zakresy automatyczne i liczniki były identyczne z bieżącym, a identyczna konfiguracja `oracle` #2 odtworzyła `3fe0ed9e…`. Wnioskuję, że to niedeterminizm przebiegu kodowania/potoku AMF, nie zmiana danych, ale **przyczyny nie ustalono** (**NOT PROVEN**). Porównanie powierzchni kompozytora przed kodowaniem (AGENTS §12) nie wykonano (**NOT TESTED**). Nie ustalano, czy ten przebieg wystąpiłby także dla trzech identycznych bieżących.

Kanały `#heading` kompasu / `nvidia_states.bin` na ścieżce NVIDIA: **NOT TESTED** (brak GPU NVIDIA); kurs bazowy (`heading_samples`) bitowo identyczny, a zmiany kompasu hybrydowego nie dotykano. Intel (QSV/Native): **NOT TESTED** (brak sprzętu).

## 7. Pełny pytest

Komenda: `python -m pytest tests -q -p no:cacheprovider --continue-on-collection-errors` (10 min 28 s):
**190 failed, 3510 passed, 110 skipped, 1 xfailed, 18 errors** (2 błędy kolekcji + 16 błędów setupu).

Rozdzielenie:

- **Nowe regresje wynikające z optymalizacji GPMF: 0.** Te same pliki testowe (208 identyfikatorów) uruchomiono ponownie z chwilowo podstawionymi: `telemetry_slope.py`/`telemetry_heading.py` z `HEAD` i poprzednim `telem_gpmf_native.pyd`; 202 z 208 identyfikatorów pada tak samo (184 failed + 18 errors). Pliki przywrócono i zweryfikowano SHA (kopie: `a5fc5544…`, `3404375f…`, `52bfceb3…`).
- **6 testów padających tylko w pełnym przebiegu** (`test_esri_byok`, `test_esri_cache_final_fix`, `test_map_cold_warm_preload`, `test_map_first_render_parity` ×2, `test_map_licensing_and_capabilities`): po osobnym uruchomieniu plików 44/44 passed → zależność od kolejności/stanu współdzielonego (mapy/sieć), niezwiązana z telemetrią.
- **Wcześniejsze błędy niezwiązane** (≈200): m.in. mux/AMD live (`test_amd_live_mux_audio_finalization` 12, `test_amd_direct_mp4_mux` 9), `test_text_unit_offsets` (9 errors), GUI/interakcje, Intel, ścieżki eksportu/QP, `test_gpmf_cache` ×3, `test_gpmf_timing`, `test_lean_imu_contract`, `test_single_pass_gpmf_and_dll_isolation` (osiem z nich wymieniono już w raporcie etapu 1 jako wcześniejsze). Nie triażowano ich pojedynczo — poza zakresem.
- **Błędy kolekcji:** `test_auto_telemetry_source_order.py` (brak `TelemetryOrchestrator` w `auto_telemetry_preflight`), `test_socket_ssl_safety.py` (brak modułu `cryptography`) — wcześniejsze, niezwiązane.
- **Pominięte:** 110 (brak materiałów `D:\GoPro\2026-08-31`, sprzętu itp.).
- **Zakres zadania:** `slope_rendering`, `slope_adversarial`, `slope_and_heading_smoothing_parity`, `telemetry_slope`, `telemetry_heading`, `heading_lookback_parity`, `etap10n_slope_altitude`, testy kompasu (`*compass*`), `nvidia_compass_heading_channel`, `native_gpmf_imu_arrays`, `native_gpmf_build_guard`, `tmpc_native_and_cache`: **253 passed, 19 skipped, 0 failed**.

Kryterium „wszystkie testy w zakresie przechodzą" — spełnione; kryterium „pełny pytest zielony" — **nie** (≈200 wcześniejszych niepowodzeń poza zakresem).

## 8. Ryzyka i nieprzetestowane

- NVIDIA/NVENC i Intel (QSV/Native): **NOT TESTED** (brak sprzętu); zmiany nie dotykają ich kodu ani binariów (poza testem budowania i makrem w źródle wspólnego parsera GPMF, domyślnie bez zmiany zachowania).
- Niedeterministyczny przebieg AMF opisany w sekcji 6: **NOT PROVEN** co do przyczyny; brak porównania powierzchni przed kodowaniem.
- Pełny eksport z rzeczywistymi parami wideo + FIT/GPX oraz kanoniczne zestawy `BENCHMARKS.md` (GX020079, GX030120, 114–116): **NOT TESTED**.
- Pomiary `gpmf_decode_ms` w GUI: 2 i 1 przebieg zamiast ≥5.
- Znana różnica przy błędnych parametrach (ogromne okno wygładzania → `OverflowError` od razu) — bez znaczenia dla realnych danych (jak w P4).
- Produkcyjny `.pyd` nie zawiera nowego atrybutu `EXPERIMENTAL_GPSFIX_FILTER`; źródło i binarium różnią się tylko tym atrybutem (i dokumentacją), logika identyczna (sprawdzone skrótem `speed_samples`).
- Wcześniejsze niepowodzenia pytest (≈200) wymagają osobnego triażu; utrudniają wykrywanie przyszłych regresji.
- Duże pliki testowe (eksporty ~0,9 GB, ramki PNG) pozostały w scratchpadzie poza repozytorium; można je usunąć.

## 9. Podsumowanie

| Kryterium | Wynik |
| :--- | :---: |
| Bisekcja nachylenia poprawna (53 testy adversarial, bitowo) | **PASS** |
| FIT/GPX/syntetyczne: kurs i nachylenie bitowo (1200 porównań) | **PASS** |
| 3 nieudane testy nachylenia zdiagnozowane (nieaktualne testy) i naprawione | **PASS** |
| Zabezpieczenie budowania GPSFix (standard = produkcja, flaga eksperymentalna sandboxowana) | **PASS** |
| Zimne ładowanie: `telemetry.npz`, kurs, nachylenie, zakresy auto identyczne (3 klipy) | **PASS** |
| Wydajność zimnego ładowania zgodna z P4 (różnice metodologiczne) | **PASS** |
| Eksport AMD_NATIVE_D3D11 (real GPU): 3/4 przebiegów identyczne bajtowo | **PARTIAL** |
| NVIDIA / Intel / kanoniczne zestawy / pełny pytest zielony | **NOT TESTED / FAIL (wcześniejsze)** |

**WERDYKT: PARTIAL** — optymalizacje GPMF aktywne i bez zmiany wyników telemetrii; brak nowych regresji pytest; ograniczenia dotyczą sprzętu, jednego niewyjaśnionego przebiegu kodowania AMF i wcześniejszych, niepowiązanych niepowodzeń testów.
