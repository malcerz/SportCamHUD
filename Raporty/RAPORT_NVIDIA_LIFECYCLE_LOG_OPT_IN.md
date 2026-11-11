# RAPORT — NVIDIA lifecycle: diagnostyka opt-in

Data: 2026-11-07. Repozytorium: `C:\_DEV\SportCamHUD-generic`, HEAD `a2f6ec2`.

**Status: PARTIAL.** Zmiana NVIDIA została zbudowana, sprawdzona i wdrożona; rzeczywisty test dymny kolejki zakończył się poprawnie. Warunek dosłownie rozumianego braku *wszystkich* szczegółowych zapisów do izolowanego `scratch` nie jest spełniony: nadal zapisują tam osobne, istniejące wcześniej trace kolejki i dwa CSV prefetchu. Nie zmieniano ich, ponieważ zadanie wymaga zachowania logowania kolejki i ogranicza zmiany do NVIDIA. Test współbieżnych eksportów z aktywnym uchwytem nie został wykonany; ochronę opisano na podstawie implementacji.

## 1. Przyczyna i analiza

`RenderThread` przed zmianą rezerwował `m_lifecycle_logs` na `frame_count + 100` rekordów. W każdej klatce pobierane były m.in. stany zapytań D3D, znacznik QPC, uchwyty i stan własności ringu, po czym rekord trafiał do wektora. Na końcu `DumpLifecycleLogs()` bezwarunkowo zapisywało `scratch/gui_random_hud_forensics/runN_lifecycle.jsonl` oraz nadpisywało `current_lifecycle.jsonl`. Rekordy tego wektora służyły wyłącznie temu dumpowi; nie były źródłem standardowych statystyk FPS, HUD D2D, NVENC, QP ani energii.

Osobne `m_ring_release_diags` zasilało lifecycle i dawny audyt ringu; pobieranie informacji potrzebnych do zarządzania kolejką NVENC i zwalnianie slotów pozostało bez zmian. Zdiagnozowano ponadto automatyczne otwieranie plików `stage8l4c_logs/ring_transition.jsonl`, `slot0_lifecycle.jsonl` i `stage8l4c1_logs/ring_230_300.jsonl` w trybie nadpisywania oraz próbę otwarcia `stage8l4a_logs/hud_draw_timeline.jsonl`. Te stare audyty o stałych nazwach są teraz wyłączone; żaden istniejący plik nie jest przez nie nadpisywany. Diagnostyka `stage8l4c2_logs/mf_media_types.txt` była już chroniona odrębnym `TELEM_STAGE8L4C2_MF_LOG` i pozostaje niezależna.

Poza NVIDIA, w izolowanym katalogu roboczym testów nadal wystąpiły `scratch/amd_queue_zero/queue_trace.txt` i `scratch/amd_map_background_prefetch/prefetch_*.csv`. To zapisy kolejki/prefetchu, a nie lifecycle NVIDIA. Rzeczywistego scratch nie czyszczono ani nie przenoszono.

## 2. Zmiana i sposób użycia

- `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp` — strumieniowy `LifecycleSink`, przełącznik, ograniczenia i wyłączenie starych zapisów o stałych nazwach. Gdy sink nieaktywny, nie są zbierane rekordy lifecycle, znaczniki QPC ani diagnostyczne wyniki zapytań GPU używane wyłącznie przez ten log. Standardowy pipeline i jego statystyki pozostają aktywne.
- `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.h` — stan aktywności zbierania; usunięty nieograniczony wektor. Publiczny `TelemFrameState` bez zmian, kompilacyjny `static_assert` i test Python potwierdzają 656 B.
- `runtime/nvidia/bin/telem_nvenc_native.dll` — wdrożona przetestowana DLL (plik pomijany przez Git).
- `runtime/runtime_manifest.json` — tylko SHA256 i rozmiar tej DLL.
- `Raporty/RAPORT_NVIDIA_LIFECYCLE_LOG_OPT_IN.md` — niniejszy raport. Zmiany w testach HDR i poprzednie raporty były już obecne przed zadaniem.

Brak zmiennej lub `TELEM_NVIDIA_LIFECYCLE_LOG=0`: OFF. Dokładnie `TELEM_NVIDIA_LIFECYCLE_LOG=1`: ON. Domyślny katalog ON to `%LOCALAPPDATA%\SportCamHUD\nvidia_lifecycle`; `TELEM_NVIDIA_LIFECYCLE_DIR` wskazuje istniejący katalog nadrzędny dla izolowanego katalogu diagnostycznego. Powstaje nowy `runN_lifecycle.jsonl`, z tymi samymi polami JSON na klatkę co poprzednio. `current_lifecycle.jsonl` nie jest już tworzony ani nadpisywany również w ON. Zapis idzie strumieniowo, bez buforowania wszystkich klatek w pamięci.

## 3. Limit i retencja

- Maksymalnie 32 pliki `*_lifecycle.jsonl` i łącznie 256 MiB w katalogu diagnostycznym; maksymalnie 32 MiB na nowy eksport. Do limitu wliczane są istniejące pliki pasujące do wzorca, także `current_lifecycle.jsonl`.
- `TELEM_NVIDIA_LIFECYCLE_MAX_BYTES` może obniżyć limit łączny (wartość dodatnia w bajtach), ale nie może podnieść limitu 256 MiB. Gdy cały kolejny rekord nie mieści się w budżecie, zapis i zbieranie danych są zatrzymywane; eksport trwa dalej. Gdy limit liczby/rozmiaru osiągnięto wcześniej, nowy zapis nie jest rozpoczynany.
- Retencja jest zachowawcza: nigdy nie usuwa ani nie nadpisuje starych logów. Po zapełnieniu użytkownik sam decyduje co dalej zrobić z zachowanymi danymi lub wskazuje inny katalog. `CreateFile(CREATE_NEW)` nie nadpisuje istniejącego pliku, a nazwany mutex dopuszcza jedno aktywne zbieranie w sesji Windows; równoległy eksport bez mutexu działa bez szczegółowej diagnostyki. Błąd otwarcia/zapisu wyłącza sink, nie kończy eksportu.

## 4. Weryfikacja

Testowa DLL zbudowana `python tools/build_nvidia_native.py --output J:\pip\tmp\nvidia_lifecycle_p1_20261107\telem_nvenc_native_test.dll`, kod wyjścia 0, log `build.log`. Przebiegi wykonano kanonicznym `tools/queue_restart_harness.py`, z osobnym katalogiem roboczym, APPDATA i LOCALAPPDATA dla każdego przypadku, z limitem czasu i zakończeniem drzew procesów przy przekroczeniu. Oryginalnej kanonicznej pary z `BENCHMARKS.md` na tej maszynie brak; użyto pary wcześniej wskazanej w raporcie NVIDIA: `K:\GoPro\2026-11-05\GX010427.MP4` + `K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit`, ten sam layout, NVENC P1 / 5M, źródłowa rozdzielczość, podgląd 2 fps. Nie używano wydzielania audio ani końcowego remuksu; log potwierdza `[NVIDIA LIVE MUX] audio=copy`.

| Przypadek | Wynik rzeczywistego eksportu i kontroli |
|---|---|
| Baza, DLL produkcyjna | kolejka `done`, kod 0, 300 klatek; pierwotna DLL w izolowanym scratch zapisała 300 rekordów i kopię current |
| OFF (`0`) | kolejka `done`, kod 0, 300 klatek; brak lifecycle i dawnych plików audytu NVIDIA w izolowanym scratch |
| ON | kolejka `done`, kod 0; 300 poprawnych JSON, indeksy 0–299, QPC ściśle rosnące, zestaw pól taki jak w bazie |
| Limit 2048 B | kolejka `done`, kod 0, pełny MP4 300 klatek; zapis 1428 B / 2 kompletne rekordy, eksport nieprzerwany |
| Retencja 32 plików | kolejka `done`, kod 0; 32 przygotowane znaczniki zachowane bajtowo, nie utworzono kolejnego pliku |
| OFF ponownie / brak zmiennej | oba eksporty `done`, kod 0, 300 klatek; brak lifecycle |
| Test dymny po wdrożeniu | kolejka `done`, kod 0; bez override, ścieżka `runtime/nvidia/bin/telem_nvenc_native.dll`, SHA `41e32460…`; brak lifecycle w OFF |

W każdym z tych przypadków `ffprobe` zakończył się kodem 0 i potwierdził 300 pakietów HEVC Main 10 / `yuv420p10le` / HLG (`arib-std-b67`), AAC LC i rotację −180°. Cztery zdekodowane klatki 0, 1, 100, 299 są identyczne dla bazy, OFF, ON i ponownego OFF. Dłuższe porównanie bazowej i nowej DLL: cały 1000-klatkowy skopiowany strumień wideo ma identyczny SHA256 `f9cbf8243f33d665508b568de5b0a75d1abe8bf0499e1fa1865599f35a8fb42d`. Nie jest to osobny pomiar powierzchni HUD przed kodowaniem.

Regresja pytest przy załadowaniu DLL testowej: **45 passed, 1 skipped, rc=0**; pominięty test sprzętowy `test_actual_native_empty_after_nonempty_is_transparent` uruchomiony osobno z `TELEM_RTX_HARDWARE_TEST=1`: **1 passed, rc=0**. Zakres obejmuje ABI, HUD, kolejkę, izolację i teardown Qt. Bez TIMEOUT/CRASH. Komendy i logi: `J:\pip\tmp\nvidia_lifecycle_p1_20261107\pytest\pytest.log` i `pytest_hardware\pytest.log`. Dwie pierwsze próby porównania framemd5 z `-vsync` zakończyły się błędem nieobsługiwanej opcji (rc 2880417800); ponowiona kontrola z `-fps_mode passthrough` zakończyła się kodem 0 dla wszystkich czterech eksportów, logi zachowano.

## 5. Wydajność i pamięć

Trzy przeplatane eksporty po 1000 klatek, te same dane i parametry. Pomiary FPS to statystyki natywnej pętli, nie całkowita szybkość kolejki:

| DLL | FPS | HUD D2D ms/klatkę | VRAM MB |
|---|---|---|---|
| stara | 299,9 / 269,3 / 261,0 | 2,94 / 3,30 / 3,40 | 1080,2 |
| nowa OFF | 275,5 / 268,5 / 265,3 | 3,23 / 3,31 / 3,35 | 1080,2 |
| mediana stara → nowa | 269,3 → 268,5 | 3,30 → 3,31 | 1080,2 → 1080,2 |

Pamięć procesu i jego dzieci próbkowano co 0,1 s: maks. prywatna mediana starej DLL **4 620 607 488 B**, nowej **4 622 020 608 B**; maks. RSS odpowiednio **2 442 797 056 B** i **2 438 664 192 B**. Ograniczenie: krótka seria wykazuje zmienność środowiskową; nie wyklucza małych różnic wydajności w innych warunkach. W testowym eksporcie 1000 klatek log wskazuje Default VBR, QP mean 38,82, podgląd 8/8, monitoring mocy 76,5 W oraz energii 0,091 Wh. Test dymny również wykazał VBR, QP, podgląd 3/3 i W/Wh.

## 6. Wdrożenie, kopie i bezpieczeństwo

- Stara DLL: SHA256 `b7dedb9a8d19cd777483e70414fdd931d4419790032023fe364011f03ed1e919`, 3 973 199 B.
- Nowa DLL: SHA256 `41e32460a06ee6608437c5f8dae4a14b68b96b0374a9ef147609794c4a19b0f7`, 3 975 127 B.
- Kopie niezmodyfikowanej poprzedniej DLL i manifestu, sprawdzone hashami przed podmianą: `J:\pip\tmp\nvidia_lifecycle_p1_20261107\production_backup\`. SHA starego manifestu `5322d9bc9915973e1f132f6be13c3f498c52080616d209e384e33dec36f8093`, nowego `e40e16c14daf99e16c9aa38dd690930b4a8187efac8c85e17c1adad36a9e9119`.
- Test dymny odczytał właściwy runtime i hash, a nie override testowej DLL. Wobec poprawnego wyniku nie było potrzeby przywracania kopii.
- Hash `def_layout.json` po zadaniu `75f40d26…`; `active_layout.json` `47ab34ed…`, `app_preferences.json` `0869a3c8…`, `export_queue.json` `38f7ee51…`, zgodne z wartościami sprzed zadania. Nie modyfikowano oryginalnych MP4/FIT, AMD, Intel, Pascal ani Generic; nie wykonywano czyszczenia scratch. Po zakończeniu brak własnych osieroconych procesów eksportu/testów.

Wszystkie logi testów, wyniki kolejki, `ffprobe`, pliki MP4 i pomiary znajdują się pod `J:\pip\tmp\nvidia_lifecycle_p1_20261107\`. Nie uznaję całkowitego braku zapisów w scratch za potwierdzony z powodów opisanych wyżej.
