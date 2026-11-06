# RAPORT — Generic D3D11 P2.C: adaptacyjne workery HUD, wydajność 4K i kontrola pamięci

Status: **PASS** (kryteria 1–10 poniżej; ograniczenia w sekcji 13).
Znaczniki: **MEASURED** = zmierzone w tej sesji, **INFERRED** = wniosek z pomiarów, **NOT TESTED / NOT PROVEN / BLOCKED** = jak w AGENTS.md.

## 1. Stan Git

| element | wartość |
|---|---|
| baza | `feature/generic-d3d11-p2b-hud` @ `9223a61` (P2.B, punkt powrotu bez zmian) |
| gałąź P2.C | `feature/generic-d3d11-p2c-workers` |
| worktree | `C:\_DEV\SportCamHUD-generic-p2c` (nowy; inne worktree i gałęzie nietknięte) |
| główny worktree | bez zmian (nvidia/p400-route-culling, niezacommitowane zmiany użytkownika nie przeniesione) |
| runtime poza Git | zaprowizjonowany `tools/provision_runtime.py --from …-p2b` (weryfikacja SHA-256 OK) |
| DLL | `telem_d3d11_generic.dll` bez zmian; `telem_amd_native.dll`, `telem_intel_native.dll`, `telem_nvenc_native.dll`, `telem_nvenc_p400.dll`, `telem_nvenc_p400_cull.dll` nie ruszane |
| push / merge | nie wykonano |

Commit: patrz sekcja 14.

## 2. Architektura puli workerów (przed P2.C)

Wspólna pętla strumieniowa: `src/ffmpeg/streaming.py`, funkcja eksportu (liczenie workerów ok. linii 2254).

- Generic wybiera `encoder="cpu"` dla pętli HUD, dlatego obowiązywała gałąź CPU: `workers = max(2, min(8, cpu_n // 8))` = **2** na Ryzen 7 7730U (16 wątków). Istniejące `TELEM_CPU_WORKERS` (tylko gdy `encoder == "cpu"`) nadpisuje liczbę.
- Pula: `_RenderExecutor` (`ProcessPoolExecutor`, kontekst `spawn`), inicjalizacja `_init_worker_with_prepared_blob` — dane startowe przekazywane jednym blokiem SHM (`WorkerInitBlob`), nie przez rury spawn.
- Bufory: `SharedFramePool`, `MAX_IN_FLIGHT = max(4, 2·n)` slotów po jednej klatce RGBA (4K: 33.2 MB/slot → 2 workery 4 sloty = 133 MB, 4 workery 8 slotów = 265 MB).
- Dystrybucja: do `MAX_IN_FLIGHT` zadań jednocześnie, nowe zadanie po zwolnieniu slotu; wyniki trafiają do `reorder_buf` i są wypychane **w kolejności indeksów** do kolejki `pipe_queue` (maxsize `max(8, 2n)`); wątek zapisujący (`_pipe_writer_thread`) przekazuje `memoryview` slotu adapterowi Generic (`_write_frame`), po czym zwalnia slot.
- Anulowanie: `cancel_event` → `f.cancel()` na oczekujących, `_RenderExecutor.__exit__` kończy workery (terminate → join 1 s → kill), odrzuca zaległe klatki, zatrzymuje FFmpeg/adapter.
- Zwalnianie: blok `finally` zwalnia memoryview z kolejki i woła `shm_pool.close()`.

## 3. Benchmark 2 / 3 / 4 workery (MEASURED)

Materiał `F:\GoPro\2026-10-28\GX010405.MP4` + `F:\GoPro\2026-10-28\2026-10-28_06-42-44.fit`, layout domyślny GUI, Generic D3D11, natywny AMF Main10 HLG, VBR 40/50 Mb/s, O1 włączone (`TELEM_GENERIC_DECODE_SRV=1`), O2 wyłączone (`TELEM_GENERIC_HUD_TILE_DIFF=0`), HUD FULL, `TELEM_CPU_WORKERS` = 2/3/4. Harness: `tools/generic_d3d11_ab_bench.py` (jeden nadzorowany przebieg naraz, sampler 5 s + PDH/ADL 0.5 s). Pomiary 09:28–10:02, poza oknem 22:30–06:00. Kolejność przeplatana ABC / CBA / BCA.

Steady FPS DLL (okno 10–90% klatek, znaczniki startu kroku DLL):

| test | 2 workery | 3 workery | 4 workery |
|---|---|---|---|
| **4K/300** (3 przebiegi) | 38.91 [38.48–39.22] | 40.36 [39.61–40.77] | 39.77 [39.25–40.68] |
| **4K/1800** (2 przebiegi) | **29.23** [29.18–29.28] | **34.45** [34.33–34.56] | **36.47** [36.22–36.72] |
| **1080p/300** (2 przebiegi) | 74.00 | 73.93 | 73.98 |
| 4K/1800 czas całkowity (s) | 79.3 | 76.2 | 69.9 |

FPS w kolejnych 300 klatkach, 4K/1800 (średnia z 2 przebiegów):

| klatki | 2w | 3w | 4w |
|---|---|---|---|
| 0–300 | 38.7 | 38.5 | 38.2 |
| 300–600 | 37.4 | 37.8 | 38.3 |
| 600–900 | 27.8 | 33.9 | 36.7 |
| 900–1200 | 26.2 | 32.7 | 35.4 |
| 1200–1500 | 26.6 | 32.5 | 35.5 |
| 1500–1800 | 26.7 | 33.1 | 36.3 |

Wnioski (MEASURED):
- 4K/300: 2/3/4 workery nie różnią się istotnie (różnica ≤1.5 fps, rozrzut powtórzeń porównywalny); krótki eksport jest ograniczony przez GPU/VCN (zegar VCN 855–866 MHz). Producent HUD nadąża, ale przy 2 workerach opóźnienie producenta p95 to 7.6 ms (3w: 0.86, 4w: 0.82).
- 4K/1800: przy 2 workerach FPS spada z ~38 do ~26.5 po ok. 600 klatkach, bo producent HUD staje się wąskim gardłem (opóźnienie producenta p95: 2w 37.7 ms, 3w 22.4 ms, 4w 14.9 ms; zegar VCN 737 / 825 / 858 MHz). 3 workery +17.9%, 4 workery +24.8% względem 2.
- 1080p: bez zmian — HUD nie jest wąskim gardłem; liczba workerów nie obniża wydajności.
- Pierwsza klatka zakodowana: 4K 1.84 s (2w) / 1.97 s (3w) / 2.07 s (4w) — koszt startu dodatkowych procesów ≈ +0.1 s na workera.

Czas renderowania jednej klatki HUD przez workera (mediana, ms, przebiegi z auditem `TELEM_PIPELINE_AUDIT=1`, 4K/1800; audit dokłada narzut: 4w 34.7 fps zamiast 36.5, dlatego to przebiegi diagnostyczne, nie część porównania FPS):

| zakres klatek | 2w | 3w | 4w |
|---|---|---|---|
| 0–300 | 46.8 | 52.2 | 52.9 |
| 300–600 | 50.6 | 63.1 | 68.2 |
| 600–1200 | 70.9 | 86.3 | 110.2 |
| 1200–1800 | 71.0 | 89.1 | 113.1 |

Czas renderu rośnie w każdej konfiguracji w pierwszych ~600 klatkach (wcześniej 40 → 72 ms, P2.B) i **rośnie z liczbą workerów** (wspólne rdzenie fizyczne/SMT: każdy worker zużywa 111–135% CPU). Zajętość workerów (audit): 98.8% (2w) / 93.2% (3w) / 87.6% (4w) — przy 4 workerach producent przestaje być ograniczeniem, a przepustowość (4/113 ms ≈ 35 fps) zbliża się do limitu GPU/VCN z początku eksportu (~38 fps). INFERRED: więcej niż 4 workerów nie poprawi wyniku (nie testowano 5+; poza zakresem zadania).

## 4. CPU, pamięć, paging, GPU (MEASURED)

Pamięć (prywatne bajty, `psutil`, per proces; suma workerów osobno od procesu głównego — RSS jednego procesu nie jest kosztem drzewa):

| 4K/1800 | 2w | 3w | 4w |
|---|---|---|---|
| prywatne bajty / worker | 873–900 MB | 875–883 MB | 873–884 MB |
| suma workerów (max) | 1778 MB | 2632 MB | 3517 MB |
| proces główny (max) | 2082 MB | 2082 MB | 2087 MB |
| suma drzewa prywatna (max, średnia z 2 przebiegów) | 3888 MB | 4742 MB | 5632 MB |
| RSS drzewa (max, 5 s próbki) | 2.2 GB | 2.7 GB | 3.7 GB |
| najmniejsza dostępna RAM (z 12–13 GB) | 10.80 GB | 10.35 GB | 10.15 GB |
| committed max (limit 59.9 GiB) | 37.4 GiB | 38.5 GiB | 39.2 GiB |
| SHM (sloty × 33.2 MB) | 4 × = 133 MB | 6 × = 199 MB | 8 × = 265 MB |
| aktywne segmenty SHM | 4 + 1 blob | 6 + 1 | 8 + 1 |

Koszt jednego dodatkowego workera: **≈ 0.88 GB prywatnych + 33 MB × 2 slotów SHM** (MEASURED). Liczba segmentów SHM wynika z kodu (`MAX_IN_FLIGHT`), nie z enumeracji obiektów jądra (Windows nie udostępnia prostej listy) — INFERRED.

Paging (PDH, 0.5 s): wykorzystanie pliku stronicowania 0.57–0.60% we wszystkich przebiegach (stałe, bez wzrostu). `Pages Output/sec` > 0 tylko w pojedynczych próbkach 0.5 s (3w r1: 5514/s, długi 4w: 3053/s), nie utrzymuje się; fps w tych przebiegach nie spada w odpowiadających przedziałach. `Pages Input/sec` średnio 310/s (2w) → 1414/s (4w, długi eksport) — to odczyty stronicowanej pamięci plikowej (MP4 o 40+ Mb/s i mapowane DLL) — INFERRED, nie rozdzielono źródeł; ponieważ dostępna RAM nigdy nie spadła poniżej 10 GB, nie ma presji na pamięć. Wniosek: **brak stronicowania prowadzącego do spadku wydajności**.

GPU (średnie w oknie kodowania): VCN (video codec) 78.6% / 83.8% / 88.0%, 3D 41.9% / 61.5% / 69.8% (2w/3w/4w, 4K/1800); zegar VCN 737 / 825 / 858 MHz (ADL PMLog); VRAM szczyt 929 MB (bez zmiany); Flush p50 8.2 / 9.9 / 11.1 ms; kompozycja (CPU-side) 0.02 ms. CPU całego systemu w oknie: 60% / 78% / 89%. Jak w P2.B: sterownik AMD skaluje zegary VCN/SoC z obciążeniem GPU — wyższy FPS producenta podnosi zegar.

## 5. Wybrana polityka (tylko Generic)

Kod: `src/ffmpeg/generic_hud_workers.py` (funkcja czysta, testowana) + 8 linii w `streaming.py` za bramką `generic_plan is not None and not _workers_explicit`.

Reguły (liczba wybierana **raz** przed utworzeniem puli, bez zmian w trakcie kodowania):
1. Baza = dotychczasowa wartość (2). Nigdy poniżej bazy.
2. Kanwa HUD poniżej ~0.75 × 4K (np. 1080p) → baza (pomiar: 1080p bez zysku).
3. Liczba z CPU: `min(4, rdzenie_fizyczne // 2, wątki_logiczne // 4)` (8C/16T → 4; 4C/8T → 2; 6C/12T → 3).
4. RAM: dostępna RAM przed eksportem minus `(n − 2) × 0.9 GB` musi pozostać ≥ 6 GB (GUI, dekoder, enkoder, mux, proces główny ~2.1 GB, system); inaczej `n` maleje o 1 aż do bazy. Nieznana dostępna RAM → baza.
5. Jawne nadpisanie: `TELEM_CPU_WORKERS=N` działa jak dotychczas (wygrywa); parametr `workers` przekazany jawnie przez wywołującego też wygrywa.
6. Wartość i powód są logowane: `[GENERIC D3D11] HUD workers: 4 (cpu 8C/16T -> 4, RAM 11.7 GB free -> 4; TELEM_CPU_WORKERS overrides)`.

Uzasadnienie: na zmierzonej maszynie 4 workery dają +24.8% (4K/1800) i +31% (4K/6000) przy +1.7 GB RAM i najmniejszej wolnej RAM 10 GB, więc domyślnie 4; 3 workery pozostają wynikiem polityki dla 6C/12T lub mniejszej ilości RAM. Progi dla innych komputerów (pkt 3 i próg 6 GB w pkt 4) są **INFERRED** z jednej maszyny (8C/16T, 27.9 GB) — NOT TESTED na innym sprzęcie; zachowawcza zasada „nigdy poniżej 2, malej przy braku RAM” ogranicza ryzyko.

Eksport wybrany domyślnie sprawdzono: wybór 4 (4K) i 2 (1080p) w logach (`verify/`, `regress/reg_1080p_default`).

## 6. Separacja od innych backendów (MEASURED + dowód statyczny)

- Zmiana wspólnego kodu ogranicza się do `if generic_plan is not None and not _workers_explicit:` w `streaming.py`; `generic_plan` jest ustalany przed utworzeniem puli i jest `None` dla AMD/Intel/NVIDIA Native, CPU x265 i awaryjnego CPU fallbacku Generic. Test jednostkowy `test_generic_hud_worker_policy_is_only_wired_for_generic_plans` pilnuje bramki (dokładnie 1 import + 1 wywołanie).
- Kontrola: AMD Native 4K/300 (`regress/reg_amd_native`): exit 0, 300 kl. Main10 HLG, GUI steady 37.78 fps (P2.B: 37.87/37.89), brak linii „HUD workers”. CPU fallback (`TELEM_GENERIC_FORCE_CPU=1`) i brak AMF (`TELEM_GENERIC_AMF_DLL` → fallback x265): brak linii „HUD workers”; w ścieżce x265 po braku AMF działają **2** workery (drzewo procesów) — jak przed P2.C.
- `TELEM_CPU_WORKERS` ma tę samą semantykę (dalej tylko dla `encoder == "cpu"`); NVIDIA/Intel Native: **BLOCKED** (brak sprzętu NVIDIA/Intel w tej sesji; zmiana nie dotyka ich kodu — dowód statyczny).
- Nie zmieniono wyglądu, położenia ani rozmiaru wskaźników.

## 7. SharedMemory i `BufferError: cannot close exported pointers exist`

Przyczyna (MEASURED, odtworzenie w izolacji `/tmp/bufrepro2.py`): w `GenericD3D11Process._write_frame` wskaźnik do klatki w SHM był przekazywany przez `ctypes.cast(buf, c_void_p)`. Wynik `cast` tworzy cykl referencji, który trzyma `buf` (a przez niego export `memoryview`) do momentu przebiegu **cyklicznego GC**. Gdy eksport się kończył, `SharedFramePool.close()` zamykało bloki SHM z jeszcze żywymi exportami z ostatnich klatek → `BufferError` (łapany szerokim `except Exception`, więc `unlink` było pomijane), a potem drugi raz w `SharedMemory.__del__`. Izolowany eksperyment: samo `from_buffer` → zamknięcie OK; `from_buffer` + `cast` → `BufferError`; `cast` + `gc.collect()` → OK; `addressof` → OK.

Poprawka (1 linia, tylko ścieżka Generic): `ctypes.addressof(buf)` zamiast `ctypes.cast(...)` (`argtypes` pierwszego argumentu to `c_void_p`, więc liczba całkowita jest poprawna; `buf` jest usuwane po wywołaniu jak dotąd). Wyjątek nie jest maskowany; wspólny `SharedFramePool` bez zmian.

Wynik: przed poprawką `BufferError` w **24/24** przebiegów (test1–3 i audit, 144 linie); po poprawce **0** w 14 przebiegach eksportu (verify, dump ×3, long ×2, regress ×5, kill_worker) oraz w anulowaniu/restarcie. Brak narastających wycieków SHM: sloty zwalniane po każdej klatce; po zakończeniu brak procesów i brak błędów zamknięcia.

## 8. Golden HUD i identyczność obrazu (MEASURED)

| kontrola | wynik |
|---|---|
| MD5 strumienia HEVC, 4K/300, wszystkie 9 przebiegów 2/3/4w + domyślna polityka (4w) | `6aa18a13…` identyczny z P2.A/P2.B |
| MD5 strumienia HEVC, 4K/1800, 6 + 3 (audit) przebiegów | `f411d1ef…` identyczny z P2.A/P2.B |
| MD5 strumienia HEVC, 1080p/300, 6 przebiegów | `55738738…` identyczny z P2.A/P2.B |
| MD5 audio | `28e04fd6…` (10.005 s źródła) / `9fd03aef…` (60.053 s) — zgodne z oryginałem we wszystkich 25 eksportach |
| bufory RGBA HUD (SHA-256) klatki 0, 1, 2, 100, 150, 298, 299 dla 2/3/4 workerów | identyczne we wszystkich 7 klatkach; klatki 0/150/299 identyczne z zrzutami P2.B |
| liczba klatek | 300/1800/6000 (ffprobe `nb_frames`) |
| restart po anulowaniu (150 kl.) | MD5 `a9f9c747…` = P2.A/P2.B |

Enkoder jest deterministyczny, więc identyczny strumień oznacza identyczne wejście kompozytora: kolejność klatek, synchronizacja telemetrii, mapa, wykresy, liczby i wskazówki bez zmian. Golden HUD i progi nie były zmieniane ani aktualizowane. Parytet powierzchni przed kodowaniem (`generic_d3d11_parity.py`) nie był powtarzany: P2.C nie zmienia ścieżki GPU (DLL bez zmian) — NOT TESTED w tym etapie.

## 9. Długi test stabilności (MEASURED)

4K, 6000 klatek (≈ 200 s materiału; klip ma ~39 700 klatek), kolejno: domyślna polityka (4w) i wymuszone 2w:

| | 4w (polityka) | 2w |
|---|---|---|
| exit / klatki / profil | 0 / 6000 / Main10 `arib-std-b67` | 0 / 6000 / Main10 `arib-std-b67` |
| steady FPS DLL | **35.03** | 26.76 |
| czas całkowity | 189.4 s | 238.4 s |
| FPS co 600 kl. | 37.7 35.9 35.7 35.6 33.6 34.0 35.3 35.7 34.7 35.5 | 37.3 26.7 26.1 26.7 27.0 26.5 27.3 27.0 27.0 26.7 |
| najmniejsza dostępna RAM | 10.03 GB (start 12.74) | 10.95 GB (start 13.09) |
| prywatne workerów (max każdy) | 902 / 905 / 907 / 904 MB | 916 / 924 MB |
| suma drzewa prywatna: początek → koniec | 5.5 → 5.7 GB | 3.8 → 3.9 GB |
| trend pamięci (nachylenie, druga połowa) | +0.43 MB/s | +0.34 MB/s |
| committed max | 39.5 GiB | 37.8 GiB |
| pagefile | 0.6% (stałe) | 0.6% (stałe) |
| VRAM szczyt | 930 MB | 929 MB |
| CPU workerów (średnio, % jednego rdzenia) | 121–124 | 134–135 |
| opóźnienie producenta p50 / p95 | 0.9 / 13.9 ms | 21.6 / 39.6 ms |

Pamięć: suma prywatna drzewa rośnie powoli i podobnie w obu konfiguracjach (+80…+120 MB w 6000 klatkach), bez skoków; nie przesądzam o wycieku ani o plateau — przy tym tempie pełny klip (~39 700 klatek) dodałby rzędu +0.5 GB (ekstrapolacja, **NOT PROVEN**). Przyczyna wzrostu (cache map/czcionek/GC) nie została zidentyfikowana — do osobnego zadania. Pełny klip (39 700 klatek, ~18 min) nie został uruchomiony — **NOT TESTED** (zgodnie z zasadą ostrożności; margines 10 GB RAM sugeruje, że jest bezpieczny, ale tego nie dowiedziono).

## 10. Audio, Main10 HLG (MEASURED)

Audio multipleksowane na żywo z oryginalnego MP4 (`-c:a copy`) podczas kodowania; brak wydzielania, WAV/AAC/M4A, cache audio i wtórnego remuxu (P2.C nie dotyka toru audio). MD5 audio = MD5 źródła (sekcja 8). ffprobe wszystkich eksportów: HEVC Main 10, `yuv420p10le`, `arib-std-b67`, BT.2020, ścieżka audio AAC LC, rotacja −180 jak w P2.B; VBR bez zmian (QP zmienny). Orientacja 0°: **NOT TESTED** (brak lokalnego materiału).

## 11. Regresja (MEASURED)

| test | wynik |
|---|---|
| start GUI (`TeleMGP.py --test-first-preview`) | PASS: pierwsza klatka 1.68 s, gotowe 10.43 s, mapa 208 kafli, exit 0 (wizualnie NOT PROVEN, jak w P1.E/P2.B) |
| eksport Generic 4K | PASS (sekcje 3, 9) |
| eksport Generic 1080p | PASS: 300 kl., 73.7 fps, polityka → 2 workery |
| cancel/restart (4 workery, anulowanie przy kl. 150) | PASS: odrzucenie zaległości, ffmpeg zatrzymany, częściowy MP4 147 kl. + audio; ponowny eksport 150 kl. w tej samej sesji MD5 `a9f9c747…` |
| CPU fallback (`TELEM_GENERIC_FORCE_CPU=1`, 1080p/60) | PASS: x265 Main10 HLG + audio, brak polityki Generic |
| natywny AMF Main10 | PASS (wszystkie eksporty 4K/1080p) |
| brak runtime AMF (`TELEM_GENERIC_AMF_DLL=…nonexistent`) | PASS: 60 kl. przez fallback CPU x265 (2 workery), exit 0 |
| awaryjne zakończenie workera (twarde `kill` jednego workera przy kl. 150, `tools/generic_d3d11_kill_worker.py`) | PASS po stronie produktu: `BrokenProcessPool` wykryty, pozostałe workery i FFmpeg zakończone, wątek renderu zakończony **0.5 s** po zabiciu, brak procesów-sierot. Zaobserwowano, że sterownik testowy `real_export.py` nie kończy się sam po nieudanym renderze (czeka na zdarzenie wyniku) oraz że w katalogu zostaje niekompletny MP4 (27 MB) — zachowanie wspólne i istniejące wcześniej, poza zakresem; do zanotowania |
| błędne wejście (brak pliku / FIT / pusta ścieżka) | PASS: `rc=-20` z komunikatem, potem poprawne otwarcie i 30 kl. |
| ponowny eksport w tej samej sesji | PASS (restart po anulowaniu) |
| AMD Native (kontrola) | PASS: 300 kl., GUI steady 37.78 fps |
| NVIDIA / Intel Native | **BLOCKED** (brak sprzętu); dowód statyczny w sekcji 6 |
| testy jednostkowe (`test_generic_d3d11_selection.py` + `test_generic_widget_cache.py`) | 21 passed (+2 nowe, polityka workerów) |
| procesy osierocone | brak (sprawdzone po każdej serii i po teście kill) |

## 12. Zmienione pliki

- `src/ffmpeg/generic_hud_workers.py` (nowy) — polityka.
- `src/ffmpeg/streaming.py` — bramka Generic + log (9 linii; ścieżki innych backendów bez zmian).
- `src/ffmpeg/generic_d3d11_exporter.py` — `addressof` zamiast `cast` (naprawa `BufferError`).
- `tests/test_generic_d3d11_selection.py` — 2 testy.
- `tools/generic_d3d11_ab_bench.py` (metryki pamięci/paging/per-proces, interwały FPS, `driver_args`), `tools/generic_d3d11_supervise.py` (tabela procesów per PID), `tools/pdh_sampler.py` (liczniki pamięci/paging), `tools/generic_d3d11_p2c_summary.py`, `tools/generic_d3d11_kill_worker.py`, `tools/generic_d3d11_invalid_input.py`.
- `docs/GENERIC_D3D11_BUILD.md` — opis `TELEM_CPU_WORKERS` i polityki.
- Dowody: `Raporty/GENERIC_D3D11_P2C/` (JSON/CSV/logi), surowe dane: `D:\SCH_GENERIC_P2C\`.

## 13. Ryzyka i ograniczenia

1. Polityka zweryfikowana tylko na jednej maszynie (8C/16T, 27.9 GB RAM, AMD Vega gfx90c); progi dla innych CPU/RAM są wnioskiem (INFERRED).
2. Per-worker CPU 111–135% oznacza wielowątkowość Pillow/NumPy w workerach; przy wolniejszych CPU lub zajętym systemie więcej workerów może mniej pomagać. Zachowawcze zabezpieczenia: stały sufit 4, próg RAM, jawne `TELEM_CPU_WORKERS`.
3. Powolny wzrost pamięci (~0.3–0.4 MB/s, obie konfiguracje) — przyczyna **NOT PROVEN**, pełny klip **NOT TESTED**.
4. Pierwsze 600 klatek: czas renderu HUD rośnie 47 → 71 ms (2w) i 53 → 113 ms (4w). Przyczyna (boost CPU / zawartość klatek / rywalizacja o rdzenie) nie została rozdzielona — bez deklaracji termicznych (brak odczytów).
5. Sterownik testowy `real_export.py` nie kończy się po awarii renderu; po awarii workera zostaje niekompletny MP4 (stan istniejący, poza zakresem).
6. Nie testowano 5+ workerów ani innych układów rdzeni.

## 14. Kryteria akceptacji

| # | kryterium | wynik |
|---|---|---|
| 1 | testy 2/3/4 w porównywalnych warunkach | PASS (przeplatane, identyczne flagi, jeden przebieg naraz) |
| 2 | polityka uzasadniona wynikami | PASS (sekcja 5) |
| 3 | FPS długiego eksportu | PASS: 26.76 → 35.03 (+31%) przy 6000 kl.; 29.23 → 36.47 (+24.8%) przy 1800 kl. |
| 4 | RAM w bezpiecznych granicach | PASS: min. 10 GB wolnej RAM, +1.7 GB dla 4w |
| 5 | brak stronicowania obniżającego wydajność | PASS |
| 6 | Golden HUD identyczny | PASS (MD5 strumienia i SHA-256 RGBA) |
| 7 | brak utraty/zmiany kolejności klatek | PASS (liczby klatek, identyczny strumień) |
| 8 | audio live mux i Main10 HLG | PASS |
| 9 | cancel i restart | PASS |
| 10 | inne backendy bez zmian | PASS dla AMD Native/CPU (pomiar), NVIDIA/Intel BLOCKED (dowód statyczny) |

## 15. Rekomendacja P2.D

1. Zidentyfikować przyczynę wzrostu czasu renderu HUD w pierwszych ~600 klatkach i powolnego wzrostu pamięci (profil per widget: cache map/czcionek, `tracemalloc` w workerze) — pomiar przed zmianą.
2. Dopiero potem rozważyć przyrostowy renderer HUD (zmienia się ~2% kafelków na klatkę, P2.B) jako zmianę wspólnego kontraktu HUD z osobnym projektem i akceptacją; uwaga na DPM (mniej pracy GPU obniża zegary VCN).
3. Osobne zadanie: sterownik testowy i sprzątanie niekompletnego MP4 po awarii renderu.
4. Pełny klip (~39 700 klatek) jako test stabilności pamięci.
