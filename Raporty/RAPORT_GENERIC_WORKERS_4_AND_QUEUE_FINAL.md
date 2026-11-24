# Raport P0: końcowa weryfikacja Generic D3D11 po ograniczeniu workerów 31 → 4 i naprawie `queue.Full`

**Data:** 2026-11-15
**Środowisko:** Windows 11, AMD Ryzen 9 5950X (16C/32T), NVIDIA GeForce RTX 5070 Ti (sterownik `32.0.16.1088`), Python 3.10.11
**Gałąź / HEAD:** `main` / `04f1c77` (drzewo robocze z niezacommitowanymi zmianami — zachowane)
**Materiał:** `K:\GoPro\2026-11-05\GX010427.MP4` + `K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit` (to samo co w `RAPORT_GENERIC_D3D11_PERFORMANCE_BOTTLENECK.md`; para niekanoniczna względem `BENCHMARKS.md`, przejęta z poprzedniego raportu)
**Ustawienia:** `3840x2160`, HEVC Main10, HLG, VBR `5000/6250 kbps`, profil `balanced` → NVENC `p4`, Generic D3D11, `max_frames=180`
**Limit eksportów:** wykorzystano **2 / 2** (Test A, Test B). Trzeciego eksportu nie wykonano.
**Status końcowy:** **PASS** (z zastrzeżeniami z pkt 8 — pozycje NOT TESTED / NOT MEASURED)

---

## 1. Zadanie

Potwierdzić rzeczywistym krótkim eksportem, że po poprawkach z poprzedniego etapu:

1. Generic HUD uruchamia maksymalnie 4 workery zamiast 31,
2. pierwsza klatka pojawia się szybciej,
3. spadło zużycie CPU i pamięci,
4. `queue.Full` nie przerywa eksportu bez HUD,
5. wynikowe MP4 są kompletne.

Bez nowych optymalizacji architektonicznych.

## 2. Stan początkowy

- `git status`: wiele wcześniejszych niezacommitowanych zmian (m.in. `src/ffmpeg/streaming.py`, `def_layout.json`) — nie ruszane poza opisanym niżej fragmentem.
- `def_layout.json` SHA-256 przed i po: `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651` (bez zmian).
- Poprawki z poprzedniego etapu obecne w kodzie: `generic_hud_workers_for_this_machine(overlay_w, overlay_h)` (bez `base=workers`) oraz `_put_frame(None)` na EOF.
- Harness z poprzedniego etapu (`p1_generic_hud_on_*`) nie istnieje już na dysku. Użyto istniejącego `tools/generic_d3d11_real_export.py` (ta sama ścieżka co przycisk Eksport) przez wrapper izolujący `APPDATA`/`LOCALAPPDATA` i próbkujący CPU / procesy potomne co 100 ms.

## 3. Wyniki — Test A (Generic HUD ON, 180 klatek)

| Metryka | Przed (31 workerów) | Po (4 workery) | Zmiana |
| --- | --- | --- | --- |
| Liczba workerów HUD (log + próbkowanie procesów) | 31 | **4** (`python.exe` potomne: maks. 4 jednocześnie) | −27 |
| Sloty SHM × rozmiar | 62 × 33,18 MB = 2,06 GB | **8 × 33 177 600 B = 265,4 MB** (wyliczone z `max(4, 2·n)` i rozmiaru klatki; log nie drukuje rozmiaru puli) | −87% |
| Start puli workerów (`worker_pool_startup_ms`) | 2831,64 ms | **1158,14 ms** | −59% |
| Pierwsza zakodowana klatka (`t_first_encoded_ms`) | 3758,65 ms | **1457,63 ms** | −61% (2,58× szybciej) |
| Czas ściany pętli eksportu (`export_wall_ms`) | 6663,72 ms | **3499,60 ms** | −47% |
| FPS całkowity (z rozruchem) | 27,01 | **51,43** | +90% |
| FPS ustalony 30–179 (wall) | 89,23 | **107,01** | +19,9% |
| FPS ustalony 30–179 (sam krok DLL) | 90,04 | 177,43 | krok DLL przestał być limitem |
| `UpdateSubresource` (CPU), średnio 0–179 | 8,188 ms | **3,678 ms** | −55% |
| `UpdateSubresource` steady 30–179: mean / p50 / p95 / max | 6,996 / 6,366 / 14,691 / 27,633 ms | **3,331 / 3,273 / 4,273 / 5,216 ms** | −52% (mean) |
| Render klatki HUD w workerze, steady: mean / p95 / max | 350,90 / 2090,71 / 2333,14 ms | **34,52 / 42,47 / 49,57 ms** | ~10× krócej |
| CPU (cały system), śr. / maks. | 42,61% / 100% | **16,7% / 48,5%** | patrz zastrzeżenie w pkt 8 |
| VRAM szczyt (DLL) | 2290,8 MB | 2139 MiB (`2 243 215 360 B`) | ≈ bez zmian |
| Moc GPU (NVML, GUI) śr. / maks. | 38,8 / 57,8 W | 41,6 / 59,9 W | ≈ bez zmian |
| RSS drzewa procesów (szczyt) | brak pomiaru | 3145 MB | brak punktu odniesienia |
| Czas ściany harnessu GUI | 9,032 s | 5,96 s | −34% |
| Licznik GUI „Średnia wydajność” | 33,9 FPS | 33,8 FPS | bez zmian — NOT PROVEN co ten licznik obejmuje |

Okna klatek (`frames.csv`), Test A po poprawce:

| Klatki | step | decode | hud_upload | FPS w oknie |
| --- | --- | --- | --- | --- |
| 0–9 | 16,06 ms | 2,93 ms | 9,75 ms | 61,6 |
| 10–29 | 6,07 ms | 0,59 ms | 3,24 ms | 125,3 |
| 30–59 | 4,90 ms | 0,75 ms | 3,31 ms | 104,6 |
| 60–119 | 4,99 ms | 0,77 ms | 3,28 ms | 110,7 |
| 120–179 | 5,24 ms | 0,75 ms | 3,40 ms | 106,2 |

Wcześniej `hud_upload` wynosił 13,78 ms w oknie 30–59 i spadał do 3,86 ms dopiero w 120–179. Teraz jest płaski (~3,3 ms) od klatki 10 — kontencja CPU z 31 procesów zniknęła.

**Obserwacja (bez działania):** krok DLL pozwalałby na ~177 FPS, a rzeczywisty steady wynosi 107 FPS. Limitem stała się produkcja klatek HUD: 4 workery × ~34,5 ms/klatkę ≈ 116 FPS (`producer_gap` p95 = 15,6 ms). To inne wąskie gardło niż przed poprawką; nie było przedmiotem tego etapu.

Integralność Test A:

- `actual_backend=generic_d3d11`, `actual_encoder=hevc_nvenc`, adapter `NVIDIA GeForce RTX 5070 Ti`, `fallback_reason=none`, `fallback_used=false`.
- DLL: `frames_decoded=180`, `frames_encoded=180`, `packets_written=180`, `finish_rc=0`, `zero_copy_decode=1`, `zero_copy_encode=1`.
- `ffprobe` (rc 0, `-count_frames`): `hevc` Main 10, `yuv420p10le`, `3840x2160`, `bt2020` / `arib-std-b67` / `bt2020nc`, `pc`, `hvc1`, **180/180 klatek**, `30000/1001`, rotacja `-180`; `aac` LC stereo 48 kHz, 281 pakietów, 5,995 s. Plik 4 374 166 B.
- Audio: `[GENERIC D3D11 LIVE MUX] audio=copy`, `-i <oryginalny MP4> -map 1:a:0? -c:a copy` — bez pośredniego pliku audio, bez `ensure_audio_cache`.
- Rotacja: `[ROTATION CONTRACT] actual_output_rotation=-180 required_container_rotation=180`; klatka 90 po autorotacji jest w poprawnej orientacji z poprawnie ustawionym HUD.
- HUD: wizualnie kompletny na klatce 90 (mapa, wykresy kadencji/tętna, prędkościomierz, kompas, paski, teksty). Obszary bez HUD zgodne z Testem B (MAE 1,3–2,4 / 255 na PNG, chroma 10-bit A/B 0,95–1,02 — poziom szumu kodera przy 5 Mbps). Parytetu pikselowego HUD względem referencji nie badano.

## 4. Wyniki — Test B (Generic HUD OFF, `TELEM_GENERIC_HUD_MODE=none`, 180 klatek)

| Metryka | Przed | Po |
| --- | --- | --- |
| Klatki | 118/180, brak MP4 | **180/180**, MP4 sfinalizowany |
| `queue.Full` | wyjątek po klatce 118 | **brak** (0 wystąpień w logu) |
| Workery HUD | — | **0 procesów workerów** podczas kodowania; `worker_pool_startup_ms=0`; `hud_upload_bytes=0` |
| Pierwsza zakodowana klatka | 140,31 ms | 145,86 ms |
| FPS ustalony 30–179 (wall) | ~141,9 (do klatki 117) | **142,26** |
| FPS całkowity | brak | 98,62 (`export_wall_ms=1825,17`) |
| `avcodec_send_frame` | 6,34 ms/kl. | 6,00 ms/kl. |
| EOF / finalizacja | przerwana | `mux_drain_ms=228,12`, `postprocess_ms=64,02`, bez blokady |
| CPU (cały system) śr. / maks. | — | 11,0% / 29,4% |
| RSS drzewa procesów (szczyt) | — | 967 MB |

Integralność Test B:

- `actual_encoder=hevc_nvenc`, `fallback_reason=none`, `finish_rc=0`, `frames_encoded=180`, `packets_written=180`.
- `ffprobe` (rc 0): `hevc` Main 10, `yuv420p10le`, `3840x2160`, HLG (`arib-std-b67`), **180/180**, rotacja `-180`; `aac` 281 pakietów. Plik 4 558 765 B.
- Klatka 90: obraz bez HUD, poprawna orientacja.
- Kosmetyka: log nadal drukuje `[GENERIC D3D11] HUD workers: 4` także w trybie `none`, choć pula nie jest tworzona (potwierdzone próbkowaniem procesów). Nie poprawiano.

## 5. Test jednostkowy sentinela (anulowanie / zamknięty odbiorca)

Nowy plik `tests/test_generic_eof_sentinel_cancel.py`: wyciąga prawdziwe źródło domknięcia `_put_frame` z `streaming.py` i uruchamia je z prawdziwym `_pipe_writer_thread`.

| Scenariusz | Wynik |
| --- | --- |
| Pełna kolejka na EOF, wolny odbiorca (scenariusz 118/180) — sentinel czeka, wszystkie 40 klatek zapisane w kolejności | PASS |
| Pełna kolejka, odbiorca zablokowany w `write()`, anulowanie po 0,2 s — powrót `False` < 1,5 s | PASS |
| Odbiorca zamknął potok (`BrokenPipeError`) — powrót `False` < 1 s | PASS |
| Wątek odbiorcy padł wyjątkiem innym niż `OSError` (nie ustawia `writer_failed`) | **FAIL przed poprawką → PASS po poprawce** |

**Wykryta usterka:** jeśli wątek zapisujący zakończy się wyjątkiem innym niż `BrokenPipeError`/`OSError`, `writer_failed` nie jest ustawiane i `_put_frame` kręci się w pętli w nieskończoność na pełnej kolejce. Blokujący sentinel zamienił wtedy dawny wyjątek `queue.Full` na zawieszenie potoku.

**Poprawka (tylko ta usterka):** `src/ffmpeg/streaming.py`, `_put_frame`, gałąź `except queue.Full` — jeśli `writer_t` już nie żyje, funkcja loguje i zwraca `False` (5 linii). Ścieżka normalna i anulowanie bez zmian.

Wynik: `pytest -q tests/test_generic_eof_sentinel_cancel.py tests/test_generic_stage_timing.py tests/test_etap5h_writer_queue.py` → **11 passed in 1.94s**. Oba eksporty wykonano **po** tej poprawce.

## 6. Zmienione pliki

- `src/ffmpeg/streaming.py` — ochrona przed martwym wątkiem zapisującym w `_put_frame` (pkt 5).
- `tests/test_generic_eof_sentinel_cancel.py` — nowy, 4 testy.
- `Raporty/RAPORT_GENERIC_WORKERS_4_AND_QUEUE_FINAL.md` — ten raport.

Nie zmieniano: `def_layout.json`, oryginalnych MP4/FIT, DLL, kodu AMD/Intel/NVIDIA Native. Bez `git add`, bez commita, bez pusha.

Dowody (katalog ignorowany przez git): `scratch/generic_workers4_queue_final/test_a|test_b/` — `export.mp4`, `export_stats.json`, `generic_stats.json`, `stage_timing.json`, `frames.csv`, `samples.json`, `log.txt`, `export.log`, `frame90.png` oraz `run_export.py`, `analyze.py`.

## 7. Procesy potomne i pliki użytkownika

- Po obu testach `children_left=[]`; `Get-Process ffmpeg, ffprobe` — puste. Jedyny `python` (PID 11876, start 08:55:51) istniał przed zadaniem i nie był ruszany.
- Pliki użytkownika (`active_layout.json`, `app_preferences.json`, `export_queue.json`) — hashe i daty bez zmian (uruchomienia izolowane).
- Kody wyjścia: muxer `ffmpeg` rc 0 (w obu testach), `finish_rc=0`, harness rc 0, GUI „Eksport zakończony”.
- **Artefakt wrappera:** proces wrappera kończył się kodem `0xC0000005` dopiero po zapisaniu wyników, w `os._exit()` mojego skryptu przy żywym wątku zdarzeń `mpv` (ślad faulthandler w `test_b/log.txt`). Nie dotyczy potoku eksportu; produkcyjny harness kończy się przez `sys.exit`.

## 8. Ograniczenia, NOT TESTED / NOT MEASURED

1. **Wykorzystanie GPU w % (util / enc / dec): NOT MEASURED** — `pynvml` nie jest zainstalowany w Pythonie 3.10, a limit eksportów nie pozwalał na powtórkę. Dostępna jest tylko moc GPU z NVML w GUI.
2. **Czas GPU uploadu HUD (DMA, poprzednio 1,76 ms): NOT MEASURED** — znaczniki czasu GPU w DLL nie były włączone (`gpu_valid=0`). Poprzedni przebieg miał je włączone, więc warunki nie są w 100% identyczne; może to nieznacznie zawyżać zysk kroku DLL.
3. **CPU przed/po mierzone różnymi próbnikami** (`ExportPerfSampler` vs psutil co 100 ms, cały system, okno eksportu GUI) — porównanie orientacyjne.
4. **Moc CPU (Core Temp): bezużyteczna** — czujnik zwraca stałe `143,57 W` we wszystkich przebiegach (także w poprzednim raporcie). Do osobnego zadania.
5. **Strumień GPMF (`gpmd`): NOT TESTED** — wyniki mają 2 strumienie (wideo + audio); poprzedni przebieg miał 3. Ten harness nie ustawia opcji `preserve_original_gpmf`. Nie jest to regresja badanych poprawek.
6. Poprzednie trzy eksporty szły w jednej sesji GUI; tutaj każdy test w osobnym procesie. Metryki pętli eksportu (`export_wall_ms`, `t_first_encoded_ms`, steady) są liczone identycznie; czas ściany harnessu nie jest ściśle porównywalny.
7. Pojedynczy przebieg na test (limit) — brak oceny rozrzutu między przebiegami.
8. Parytet pikselowy HUD względem referencji — nie badany (poza zakresem).
9. Pozostałe ryzyko: po wykryciu martwego wątku zapisującego eksport kończy ścieżką błędu/anulowania producenta, ale wynik ocenia dalej tylko rc muxera i `ffprobe` — osobny przegląd tej ścieżki nie był w zakresie.

## 9. Izolacja backendów

Zmiana w `_put_frame` jest we wspólnej pętli streamingu, ale działa wyłącznie gdy kolejka jest pełna **i** wątek zapisujący już nie żyje — w poprawnie działającym potoku nie zmienia żadnej ścieżki. Kod AMD / Intel / NVIDIA Native / DLL nie był modyfikowany. Smoke AMD: NOT TESTED (brak sprzętu AMD na tej maszynie; testów NVIDIA Native zgodnie z poleceniem nie powtarzano).

## 10. Podsumowanie PASS / PARTIAL / FAIL

| Kryterium | Wynik |
| --- | --- |
| 1. Maks. 4 workery zamiast 31 | **PASS** (4) |
| 2. Pierwsza klatka szybciej | **PASS** (3758,65 → 1457,63 ms) |
| 3. Mniejsze zużycie CPU i pamięci | **PASS** (CPU śr. 42,6% → 16,7%, maks. 100% → 48,5%; SHM 2,06 GB → 265 MB) — CPU orientacyjnie, patrz pkt 8.3 |
| 4. `queue.Full` nie przerywa eksportu bez HUD | **PASS** (180/180, brak wyjątku) |
| 5. MP4 kompletne | **PASS** (oba 180/180, Main10/HLG, audio LIVE MUX, rotacja −180) |
| Sentinel nie zawiesza potoku | **PASS** po poprawce wykrytej usterki |
| `hevc_nvenc`, brak fallbacku CPU | **PASS** (oba testy) |
| Brak procesów potomnych po testach | **PASS** |
| Wykorzystanie GPU w % | **NOT MEASURED** |

**Status: PASS** dla celu etapu; pozycje z pkt 8 pozostają niezmierzone.
