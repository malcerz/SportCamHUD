# SportCamHUD-generic — końcowe scalenie RC1 i parytet mapy

Data: **2026-11-18**, stanowisko **RTX 5070 Ti**. Repozytorium `C:\_DEV\SportCamHUD-generic`, `main`, HEAD `04f1c776797e0d27114340f6d0448d6a2f3596a4`.

**STATUS: PARTIAL.** Scalenie funkcjonalne chart.py i blokada zoomu mapy 1080p/720p są rozwiązane. **366 testów PASS**, **39 przebiegów offscreen / 93 stany, wszystkie exit 0** na finalnej DLL. Pozostałe ograniczenia RC2 opisano poniżej; nie deklaruję parytetu bitowego ani nowej walidacji sprzętowego eksportu NVIDIA Native.

**ZERO eksportów MP4, ZERO benchmarków RTX/A/B, bez pełnego pytest, RC2, commit/push/reset/clean.** Runtime FFmpeg, produkcyjne DLL i prywatny `def_layout.json` nie zostały zmienione. Nie wprowadzono etapu przygotowania HUD ani pośrednich plików audio/wideo. Nie optymalizowano AMD.

## 1. Stan wejściowy i ochrona zmian

Przeczytano AGENTS.md i RAPORT_GENERIC_GPU_HUD_FINAL_PARITY_RTX5070TI.md. Drzewo zawierało liczne wcześniejsze zmiany użytkownika, także poza Git. Przed edycją zapisano niezależne kopie zmienianych plików i zweryfikowano ich SHA-256: `scratch/final_merge_20261118/backup/`, indeks `before.json`. Dodatkowo zachowano wejściowy test EOF przed jego dostosowaniem do API RC1. Nie przywracano żadnych plików przez Git.

Końcowy SHA-256 `def_layout.json`: `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651` — identyczny z wejściowym. Produkcyjna Generic DLL: `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` — również identyczna.

## 2. chart.py — wynik scalenia i semantyka

Przeanalizowano rzeczywiste różnice względem RC1 z rozpakowanego pakietu oraz kopii z poprzedniego scalenia. Przeniesiono wspólny układ części tekstu, obsługę jednostki także przy różnicy wielkości liter, pełne obrysy napisów, marginesy, metadane `ChartSplit.pad`, wspólne rysowanie tekstu full/split i zabezpieczenie scratch przed ghostingiem poza dawną strefą nagłówka. Zachowano nowsze API RTX, obsługę historii/timestampów/prefix, formatowanie i naprawiony cache osi z chart_utils.

**Zachowany kontrakt istniejących layoutów RTX:**

- `Unit X/Y` = ułamek szerokości/wysokości **płótna**, przesuwa wyłącznie jednostkę.
- `text_offset_x/y` (Pos X/Y) = ułamek szerokości/wysokości **wykresu**; zachowany dawny punkt odniesienia wartości i etykiety.
- Jednostka przy braku wartości i jednostki wielkimi literami reagują na przesunięcia.
- Wartość zachowuje pozycję po zmianie Unit X/Y. Tekst poza dawnym prostokątem powiększa obraz; nie jest obcinany do `chart_w+8`.
- Marginesy są symetryczne i parzyste: powiększenie nie przesuwa obszaru wykresu na płótnie, także po obrocie 180°.

**Dokładny konflikt historyczny:** ten sam nieoznaczony zapis `unit_offset_x=0.03` oznacza na płótnie 3840 px / wykresie 960 px odpowiednio **115 px w RTX** i **29 px w RC1**. Dla `unit_offset_y=0.02`, płótna 2160 px i wykresu 384 px byłoby **43 px vs 8 px**. Plik bez informacji o pochodzeniu nie pozwala tego rozróżnić. Nie wykonano cichej migracji. W 12 istniejących plikach (bieżący layout, presety i layout pakietu RC1) nie ma wykresów z niezerowym Unit X/Y. Nie wykryto konkretnego istniejącego layoutu wymagającego decyzji. Import nieoznaczonego zewnętrznego layoutu RC1 z niezerowymi przesunięciami wymagałby jawnego określenia jego formatu.

**ChartSplit i kursor:** zachowano ochronę RC1 przed zastępowaniem prostokąta między odłączonymi napisami, który mógłby wymazać inne wskaźniki. Tylko lokalne przechwytywanie zasobów referencyjnych jawnie dopuszcza taki split; nie kompozytuje go jako prostokąta w finalnym HUD. Kafel wartości zawiera także przecinający go kursor. Naprawiono dodatkowy błąd: bbox kursora pomijał ostatni, inkluzywny wiersz linii. Testy full/split porównują całe RGBA, bez tolerancji, dla zmiennych pozycji, tekstów i jednostek; fastpath nie pozostawia poprzednich napisów.

**Direct2D/Pillow:** Generic przechwytuje statyczny wykres przy rzeczywistym rozmiarze wyjścia i przenosi jego raster, osie, kursor i pozycje tekstów do referencyjnych współrzędnych HUD. Dzięki temu działają również minima wysokości wykresu/fontu przy 1080p/720p. Jednostki w obu rendererach używają tego samego przeliczenia. Przechwytywanie zachowuje pełną etykietę w marginesach; starszy uploader ucinał te marginesy. NVIDIA zachowuje domyślne API i plan referencyjny.

## 3. Test 8m7 i wykresy

`test_chart_outer_geometry_stable_after_padding` czytał prywatny `def_layout.json` i utożsamiał stabilną geometrię wykresu ze stałym rozmiarem zewnętrznego obrazu `chart_w+8`. Przy przesunięciu tekstu te dwa warunki są sprzeczne: zachowanie pełnych napisów wymaga większego obrazu.

Cały moduł 8m7 korzysta teraz z jawnego `tests/fixtures/chart_frame_layout.json`. Test wymusza wyjście tekstu poza dawną ramkę, sprawdza powiększenie obrazu, zachowanie środka i **bitową równość obszaru wykresu w globalnych współrzędnych**. Osobne testy sprawdzają pełne glify, wartości/braki danych, canvas-relative Unit X/Y, full/split, ghosting oraz cache osi. Oczekiwań nie dopasowano do przypadkowej liczby 996 px z prywatnego layoutu.

Offscreen: layout fabryczny i historyczny, 4K/1080p/720p, obroty 0/180°, trzy stany i historia z timestampami. Dodatkowe warianty Unit X/Y obejmują oba layouty i obie rotacje; w fabrycznym celowo ustawiono `cad_text/hr_text` jako wykresy. **IoU wykresów z jednostkami: 0.9641–0.9995**, brak atramentu poza zadeklarowanymi bboxami = 0 we wszystkich 93 stanach. AA/metryki fontów Pillow i DirectWrite nadal dają różnice pikseli; nie deklaruję bitowej zgodności obu silników.

## 4. Mapa 4K/1080p/720p

Zoom kafli Generic jest liczony z `generic_plan.out_w/out_h`, a nie z referencyjnego 4K ani roboczego rozmiaru HUD. Geometria mapy zostaje w przestrzeni referencyjnej; `MapIndicator` skaluje współrzędne świata według rzeczywistego wyjścia. Zmiany klasy i jej dodatkowy stan są ograniczone do **TG_ENABLE_GPU_HUD**; NVIDIA Native nie wywołuje nowego ustawienia.

Zachowano geometrię v1/v2, square/rounded, pitch/homografię, GPS, trasę, skalę i mechanizm nakładania atrybucji. `pitch_src_clip` pozostaje aktywne; prostokąt źródłowy nadal wynika z widocznego okna i odwrotnej homografii, a nie wymiarów całej trasy. Długa trasa 4000 punktów / około 40 km renderuje się bez błędu D2D i bez przywracania tekstury obejmującej całą trasę. To test poprawności, bez nowego pomiaru FPS/VRAM.

**Istotna kontrola jakości danych:** część istniejących kafli CARTO zawiera raster `API_KEY_REQUIRED`. Nie kasowano ani nie naprawiano cache użytkownika. Niski MAE na takim tle nie dowodzi szczegółowości prawdziwej mapy. Dlatego końcowy test LOD używa jawnych, izolowanych **kafli wejściowych** z różnymi kolorami i oznaczeniami z15/z16/z17. To dane testowe, nie nowe golden wygenerowane z renderera. Oba renderery czytają tę samą tymczasową bazę; sieć jest wyłączona. Testy obejmują pitch 0/30 i rotację 0/180, dodatkowo rounded, v1 i długą trasę.

| Wyjście | Zoom przy konfiguracji 15 | IoU mapy | MAE mapy | max_diff |
|---|---:|---:|---:|---:|
| 3840x2160 | 17 | 1.0000–1.0000 | 16.031–23.925 | 205 |
| 1920x1080 | 16 | 0.9965–0.9965 | 4.422–11.395 | 205 |
| 1280x720 | 15 | 0.9948–0.9948 | 12.366–21.946 | 209 |

**LOD i geometria: PASS. Parytet pikselowy: PARTIAL.** Linie siatki fixture mają grubość 1 px i ujawniają różnice resamplingu Pillow/Direct2D również przy 4K. Nie ukrywam ich za pomiarem jednolitego tła i nie przypisuję kompresji — obrazy pochodzą sprzed enkodera. Przebiegi na zastanym cache dawały MAE około 2 przy 1080p i 3,5–4,3 przy 720p, lecz ze względu na rastry błędu dostawcy nie są dowodem zgodności rzeczywistych szczegółów CARTO.

## 5. Trwały cache Esri / CARTO / OSM

Wniosek poprzedniego raportu, że Esri działa tylko w RAM, jest **nieprawidłowy dla obecnego kodu**. EsriClient ma zapis do TileCache/SQLite, identyfikację użytkownika przez fingerprint oraz obsługę świeżości, 304, no-cache i no-store. Nie było potrzeby przywracania usuniętego mechanizmu trwałości.

Wykryto natomiast niespójność **uploadera Generic**: odziedziczona ścieżka Esri wysyłała tylko kafle przypięte w pamięci sesji, a CARTO/OSM odczytywały sztywno katalog domowy. Generic odczytuje teraz aktywną bazę współdzielonego cache bez sieci, z pełną tożsamością provider/service/version/user_context/style/zoom i kontrolą ważności. Obsługuje niestandardowy katalog oraz zimny start Esri. Nie zmieniono ścieżki uploadu NVIDIA Native.

| Dostawca | Trwałość po dwóch osobnych procesach | Dodatkowe kontrole |
|---|---|---|
| Esri World Imagery | PASS | SQLite i odczyt przez nowy EsriClient, jawna tożsamość testowa, bez HTTP; testy transportu/TTL/304/no-store PASS |
| CARTO light_all | PASS | SQLite, nowy interpreter, brak HTTP; uploader respektuje aktywny katalog i tożsamość |
| OSM | PASS | SQLite, nowy interpreter, brak HTTP |

Zapisy/kasowanie w testach cache dotyczą wyłącznie katalogów tymczasowych. Nie wywoływano czyszczenia rzeczywistego cache. Autoryzacja online Esri i aktualna odpowiedź dostawcy CARTO nie były ponownie sprawdzane.

## 6. Kontrola kompletności RC1

Audyt wszystkich **497 plików źródłowych** z `RC1_VERSION.json`: **469 identycznych, 17 z zachowanymi zmianami RTX przy RC1=HEAD, 11 różniących się po obu stronach, 0 brakujących**. Każdą z 11 grup porównano; nie znaleziono dodatkowego istotnego pominięcia RC1. Różnice obejmują nowsze formatowanie/routing wskaźników, WARP, kanały tekstowe i rotację, cache osi, instrumentację etapów, zachowane nowsze wycięcia/GUI/CPU oraz opisane tu poprawki. Nie zastępowano tych zmian całymi starszymi plikami.

| Obszar | Wynik |
|---|---|
| pitch_src_clip, geometria v1/v2, square/rounded | zachowane, offscreen + testy PASS |
| COM/MTA lifecycle | zachowany kod RC1; wielokrotne offscreen open/close także WARP PASS |
| EOF, pełna kolejka, martwy odbiorca, cancel | testy rzeczywistego producenta/konsumenta i closure PASS |
| watchdog braku postępu i finalizacji mux | testy deterministyczne PASS |
| blokada równoległego native finish | test serializacji PASS; lock obejmuje flush/release/stats |
| CPU fallback=0 | zachowana domyślna blokada; routing i odmowa cichego fallbacku PASS |
| anulowanie / nowa próba | zachowany per-attempt lifecycle; testy kolejki PASS |
| wycięcia A/B / indeksy SOURCE–OUTPUT | ukierunkowane testy planu NVIDIA PASS; kod eksportu nie był tu przebudowywany |
| LIVE MUX | zachowany; 9 testów pomocniczych PASS; rzeczywisty test mux MP4 celowo wyłączony |
| zgodność wskaźników | testy semantyki, gauge/battery, tekstów, map i wykresów PASS |
| NVIDIA Native | deskryptory przed/po **24/24 identyczne** w świeżych procesach; testy routing/cut PASS. Nowy sprzętowy render/export Native: NOT TESTED |

Stary test EOF wyciągał closure przez AST, ale nie tworzył nowego obiektu `pipe_producer` z RC1, przez co testował `NameError`. Naprawiono fixture tak, aby używał rzeczywistego `_PipeQueueProducer`. Test przechwytuje i sprawdza propagowane błędy odbiorcy, zamiast mylić awarię wątku testowego z poprawnym zakończeniem. Nie osłabiono kontraktu zachowania klatek, ograniczenia czasu ani zamykania wątków.

## 7. Kompilacja i wyniki końcowe

Izolowany build clang-mingw, `--gpu-hud --output-dir build/generic_gpu_hud_merge_20261118_v2`: **exit 0**, `tg_verify_libav_abi` **rc=0 / ABI_OK**. Użyto istniejącego runtime FFmpeg; nie integrowano NVENC 13.0.

**Finalna DLL:** `build/generic_gpu_hud_merge_20261118_v2/telem_d3d11_generic.dll`  
**SHA-256:** `11c0d2f8a4c3e2c934fa5a81ccefbc6991c74a77bcff1cbada48eba42f5c3b92`.

Manifest kompilacji i log są w artefaktach raportu. Wstępny build bez ostatniego doprecyzowania rozmiaru wyjścia pozostawiono w osobnym katalogu; do końcowych testów użyto wyłącznie **v2**.

- **366 PASS, 2 deselected**, exit **0**, Python 3.14; pełna lista polecenia w `data/run_verified_tests.py`, wynik `data/verified_tests.log`. Dwa wyłączenia: znany wcześniejszy błąd schematu i rzeczywisty test MP4 zabroniony w tym zadaniu.
- **39 offscreen / 93 stany**, wszystkie exit **0**, RTX HARDWARE; testy integracyjne dodatkowo WARP. Rozdzielczości 4K/1080p/720p, rotacje 0/180°, fabryczny/historyczny, Unit X/Y, pitch, kształt, v1/v2 i długa trasa. Metryki każdego wskaźnika zawierają MAE, max_diff i liczbę pikseli różniących się >32: `data/verified_metrics.json`.
- **7 wcześniejszych porażek** odtworzono na zweryfikowanych kopiach kodu sprzed zadania, bez podmieniania plików repo: exit **1**. Nie oznaczam ich jako naprawione ani jako regresji tej sesji.
- Nie uruchamiano pełnego pytest. Wszystkie uruchomione procesy testowe/build i ich procesy potomne zakończono terminalnie; końcowy przegląd procesów zapisano w artefaktach.

## 8. Golden i pozostałe blokady RC2

**Golden: BLOCKED.** Szukano `golden_ref_*` w bieżącym repo (łącznie z ignorowanymi artefaktami), backupach, rozpakowanym RC1, udostępnionym katalogu OneDrive oraz dostępnych `TeleM_project.zip` i pakiecie AMD/Intel TEST. Sprawdzono też historię Git dla tych nazw. Nie odnaleziono PNG wymaganych przez `tests/golden_parity/golden_manifest_frame150.json`. Archiwa zawierają inne metadane golden, bez tych referencji; nie można ich traktować jako zamienników. Dawny katalog `C:\_DEV\SportCamHUD-packages` z raportu pakowania nie jest obecnie dostępny. Nie uruchamiano generatora wzorców i nie utworzono golden z bieżącego renderera.

Pozostają:

1. Brak referencyjnych golden PNG i źródłowego zestawu niezbędnego do ich dotychczasowej walidacji.
2. Siedem wcześniejszych problemów testów: 3 testy historii wymagają nieobecnego FIT `Video/Jazda_na_rowerze_w_porze_lunchu.fit`; 1 test GUI wymaga pola `thickness`, którego nie ma w aktualnym schemacie; 3 testy lifecycle AMD zatrzymują się na istniejącej bramce przygotowanego HUD zamiast na swoim scenariuszu awarii. Odtworzone przed/po; nie zmieniano ich oczekiwań dla PASS.
3. Różnice AA/resamplingu na kontrastowych kaflach i cienkich fontach; pełny parytet pikselowy nie jest dowiedziony. Dobór LOD mapy jest zgodny.
4. Zastane rastry błędu dostawcy CARTO ograniczają walidację rzeczywistych szczegółów offline. Cache zachowano.
5. NVIDIA Native hardware/end-to-end, AMD/Intel hardware oraz rzeczywiste cancel/retry/mux w MP4 tej DLL — NOT TESTED zgodnie z granicami zadania. Nowego benchmarku i RC2 nie wykonano.

Nie ma już blokady scalenia chart.py ani cichej zmiany znaczenia Unit X/Y. Niezidentyfikowany zewnętrzny format RC1 z niezerowymi Unit X/Y pozostaje przypadkiem wymagającym jawnej migracji, jeśli taki plik zostanie użyty.

## 9. Zmienione pliki tej sesji

- `src/indicators/chart.py`
- `src/ffmpeg/generic_gpu_hud.py`
- `src/ffmpeg/streaming.py`
- `src/ffmpeg/nvidia_native_exporter.py`
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp`
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.h`
- `src/native/generic/d3d11_generic/tg_gpu_hud.cpp`
- `tests/test_etap8m7_chart_frame_clipping.py`
- `tests/test_chart_value_unit_position.py`
- `tools/generic_gpu_hud_parity_probe.py`
- `tests/test_generic_eof_sentinel_cancel.py`
- `tests/test_chart_rc1_merge_parity.py`
- `tests/test_generic_merge_map_cache.py`
- `tests/fixtures/chart_frame_layout.json`

Ponadto: ten raport, jego dowody w `Raporty/GENERIC_GPU_HUD_FINAL_MERGE_AND_MAP_PARITY/`, izolowane buildy oraz robocze skrypty/dowody w `scratch/final_merge_20261118/`. To lista przyrostu tej sesji; wcześniejsze zmiany użytkownika w working tree nie są przypisywane do tego zadania.

## 10. ntfy

Wysłano na **MalcerzPOP**: HTTP **200**, id **mEALf7WYDLy5**. Potwierdzenie wraz z treścią: `GENERIC_GPU_HUD_FINAL_MERGE_AND_MAP_PARITY/ntfy_response.json`. Powiadomienie zawiera status, skrót wyniku i względną ścieżkę raportu; bez prywatnej ścieżki stanowiska.
