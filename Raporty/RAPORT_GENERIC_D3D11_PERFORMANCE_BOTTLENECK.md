# Raport P1: Diagnoza niskiej wydajności Generic D3D11 na RTX 5070 Ti

**Data:** 2026-11-15  
**Środowisko:** Windows, AMD Ryzen 9 5950X (16C / 32T), NVIDIA GeForce RTX 5070 Ti (`driver 32.0.16.1088`, VRAM `16 GiB`)  
**Materiał referencyjny:** `K:\GoPro\2026-11-05\GX010427.MP4` (`3840x2160`, HEVC Main 10 `yuv420p10le`, HLG `bt2020`/`arib-std-b67`, `pc`, `30000/1001` fps, displaymatrix `-180°`, 4558 klatek) + `2026-11-05_14-52-37.fit` + niezmodyfikowany `def_layout.json` (`SHA-256: 462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`)  
**Limit prób:** wykorzystano **3 / 3** krótkie eksporty (≤ 180 klatek każdy, wyłącznie RTX 5070 Ti)  
**Status końcowy:** **PARTIAL**

---

## 1. Podsumowanie wykonawcze

Badanie na wyrównanym 180-klatkowym fragmencie (`3840x2160`, HEVC Main10 HLG, VBR `5000/6250 kbps`, LIVE MUX audio + GPMF, obrót 180°) wykazało **dwa nakładające się źródła niskiego FPS zgłaszanego dla krótkich eksportów Generic D3D11** oraz **jedną regresję niezawodności przy bardzo szybkim potoku**:

1. **Krytyczny błąd konfiguracji puli workerów CPU (31 procesów zamiast 4):**  
   W `src/ffmpeg/streaming.py` przekazywano `base=workers` (`max(1, cpu_n - 1) = 31` na Ryzen 9 5950X) do `generic_hud_workers_for_this_machine(overlay_w, overlay_h, base=workers)`. Funkcja `choose_generic_hud_workers` stosuje `max(base, min(MAX_WORKERS, by_cpu))`, przez co limit `MAX_WORKERS = 4` został całkowicie zignorowany i uruchomiono **31 równoległych procesów potomnych Python/Pillow** (62 bufory shared memory po `33.18 MB` = `2.06 GB` SHM). Spowodowało to:
   - **`2831.64 ms`** narzutu uruchomienia puli workerów przed pierwszą klatką,
   - przesycenie CPU do **100%** (moc CPU `143.6 W`, pojedyncza klatka w workerze do `2333.14 ms`),
   - **3.5x spowolnienie CPU `UpdateSubresource` w głównym wątku DLL**: w klatkach `30..59` kopiowanie `33.18 MB/klatkę` zajmowało **`13.78 ms/klatkę`**, podczas gdy po rozładowaniu kolejki workerów (klatki `120..179`) spadało do **`3.86 ms/klatkę`**.
2. **Architektoniczny koszt ścieżki CPU Pillow → D3D11 (`UpdateSubresource` 33.18 MB/klatkę):**  
   Nawet w ustabilizowanej końcówce (`klatki 120..179`) renderowanie HUD na CPU (Pillow) i synchroniczny upload całej tekstury 4K RGBA przez `UpdateSubresource` (`8.19 ms` średnio w całej próbie, `7.00 ms` steady `30..179`, `3.86 ms` w `120..179`, plus `1.76 ms` DMA na GPU) stanowi główne wąskie gardło ustalonego potoku. Sam shader kompozycji RGB→YUV + alpha blend na GPU (`PS_Y`/`PS_UV`) kosztuje zaledwie **`0.14 ms` steady** (`+0.08 ms` względem trybu bez HUD).
3. **Zniekształcenie średniego FPS w krótkich testach (startup vs steady-state):**  
   Przy 180 klatkach cały czas ścienny eksportu wynosił `6663.72 ms` (`27.01 FPS` total wall; GUI licznik `33.9 FPS`), ponieważ `~3.24 s` pochłonął rozruch (31 workerów + pierwszy dekod/enkod: `t_first_encoded_ms = 3758.65 ms`). Po wyłączeniu fazy rozgrzewania (`klatki 30..179`) potok **Generic HUD ON** już przed poprawką pracował z prędkością **`89.23 FPS` steady wall (`90.04 FPS` step, końcowe `60..179` = `92.6–102.5 FPS`)**, a **Generic HUD OFF** osiągał **`~140.5–143.8 FPS`** (sufit `avcodec_send_frame(hevc_nvenc p4)` w 4K Main10: `6.34 ms/klatkę`).
4. **Regresja `queue.Full` przy szybkim zakończeniu potoku:**  
   W próbie 3 (`Generic HUD OFF`, `143.8 FPS`) po klatce 118 pętla producenta wywołała `pipe_queue.put_nowait(None)` do pełnej 8-elementowej kolejki i rzuciła `queue.Full`, przerywając finalizację MP4 przed osiągnięciem 180 klatek (sam enkoder DLL wykonał dotąd `118/118` klatek bez błędów, `finish_rc=0`).

Zastosowano minimalne, bezpieczne poprawki w Pythonie (bez przebudowy DLL) usuwające błąd 31 workerów oraz wyjątek `queue.Full` na EOF, wraz z lekką instrumentacją etapów wyłączoną domyślnie. Ponieważ **limit 3 eksportów został wyczerpany**, przyrost FPS po zmianie `31 -> 4` workerów jest **oczekiwany na bazie zmierzonych zależności i wymaga powtórnego pomiaru eksportowego** (zgodnie z pkt 6 wymagań).

---

## 2. Faktyczne wąskie gardła

### A. Rozkład na 3 reżimy pracy (Generic HUD ON vs Generic HUD OFF vs NVIDIA Native)

| Reżim / próba (RTX 5070 Ti, 4K Main10 HLG, VBR 5M) | Cały czas ściany (`<=180f`) | FPS całkowity (z rozruchem) | FPS ustalony (`>=30f`) | Późny steady (`120..179` / `60..117`) | Klatka startowa (`t_first_encoded`) |
| --- | --- | --- | --- | --- | --- |
| **Generic HUD ON** (przed poprawką, 31 workerów) | `6663.7 ms` (DLL+py) / `9.032 s` (GUI) | **`27.01 FPS`** (GUI: `33.9 FPS`) | **`89.23 FPS`** wall (`90.04` step) | **`92.6 FPS`** (`120..179`, `p50 step 8.69 ms`, okno `60..119`: `102.5 FPS`) | `3758.65 ms` (worker pool `2831.64 ms`) |
| **Generic HUD OFF** (`hud_mode=none`, przerwane na `118/180f` przez `queue.Full`) | brak pełnego 180f | brak pełnego MP4 | **`~141.9 FPS`** (mediana `6.91 ms/f`, `144.7 FPS`) | **`143.8 FPS`** (`60..117`, `mean step 6.86 ms`) | **`140.31 ms`** (otwarcie DLL `92.84 ms`) |
| **NVIDIA Native HUD ON** (`P3`, D2D GPU HUD) | `1.06 s` (DLL) / `3.188 s` (GUI) | **`~56.5 FPS`** (GUI wall 180f) / `170.3 FPS` (DLL) | **`170.3 FPS`** (`[NVIDIA PIPELINE STATS]`) | `170.3 FPS` | brak osobnego CSV; pełny przebieg w `1.06 s` |

### B. Gdzie dokładnie ucieka czas w Generic D3D11

1. **Rozruch 31 procesów workerów CPU (`2831.64 ms`):**  
   W `Generic HUD ON` po otwarciu potoku D3D11 (`135.04 ms`) wątek streamingu czekał `2.83 s` na inicjalizację 31 procesów `ProcessPoolExecutor` + alokację `2.06 GB` shared memory (`62` sloty × `33,177,600 B`). Z tego względu średnia z pierwszych 30 klatek wyglądała jak `24.05 FPS`, a ze 180 klatek jak `27.01 FPS` (identyczny mechanizm tłumaczy wcześniejsze `24.5 FPS` dla 120 klatek i `3913 ms` do pierwszej klatki).
2. **Konflikt o CPU + kopiowanie 33.18 MB/klatkę HUD RGBA (`UpdateSubresource`):**  
   - Łącznie przez 180 klatek przez PCIe/pamięć systemową przesłano `5,971,968,000 B` (`5.97 GB`), co zajęło `sum_hud_upload_ms = 1473.92 ms` (`mean = 8.19 ms/klatkę`).
   - Rozbicie po oknach klatek z `p1_generic_hud_on_frames.csv` pokazuje silną korelację z nasyceniem 31 workerów CPU:
     - Klatki `0..9`: `step=29.81 ms`, `decode=4.99 ms`, **`hud_upload=15.60 ms`**, `gpu_hud=7.51 ms`, `gpu_comp=4.99 ms` (`span=9.4 FPS`)
     - Klatki `10..29`: `step=14.81 ms`, `decode=0.79 ms`, **`hud_upload=13.43 ms`**, `gpu_hud=1.58 ms`, `gpu_comp=0.17 ms` (`span=66.9 FPS`)
     - Klatki `30..59`: `step=15.08 ms`, `decode=0.74 ms`, **`hud_upload=13.78 ms`**, `gpu_hud=1.56 ms`, `gpu_comp=0.13 ms` (`span=65.5 FPS`)
     - Klatki `60..119`: `step=9.35 ms`, `decode=1.19 ms`, **`hud_upload=6.74 ms`**, `gpu_hud=2.06 ms`, `gpu_comp=0.14 ms` (`span=102.5 FPS`)
     - Klatki `120..179`: `step=8.97 ms`, `decode=0.74 ms`, **`hud_upload=3.86 ms`**, `gpu_hud=1.56 ms`, `gpu_comp=0.14 ms` (`span=92.6 FPS`, końcowe `step_ms_last=6.9–7.0 ms`)
   - Gdy obciążenie CPU z workerów opadło pod koniec bufora `futures` (klatki `120..179`), czas `hud_upload` spadł z `13.78 ms` do `3.86 ms`, a pojedynczy krok klatki osiągnął `~7–9 ms`.
   - Rzeczywiste renderowanie jednej klatki w workerze Pillow (`hud_compose_ms`) w warunkach przesycenia 31 procesami miało `mean = 389.28 ms` (`p50 = 75.80 ms`, `p95 = 2086.26 ms`, `max = 2333.14 ms` — ogromny ogon z powodu rywalizacji o 16 rdzeni CPU i kopiowania fontów/canvasu między 31 procesami).
3. **Brak zbędnych kopii GPU → CPU oraz brak nadmiarowych konwersji 10-bit:**  
   - Dekodowanie HEVC Main10 i kodowanie HEVC NVENC Main10 są w pełni **zero-copy na GPU** (`zero_copy_decode=1`, `zero_copy_encode=1`, `base_upload_bytes=0`, `gpu_base_copy=0.056 ms` w GPU, `gpu_lanczos=0.0007 ms`).
   - Jedyny readback z GPU to asynchroniczny podgląd `960x540` co 15 klatek (~2 fps, łącznie `0.09 ms` capture + `6.82 ms` collect w całym eksporcie — pomijalny koszt).
   - Konwersja przestrzeni barw RGB → BT.2020 YUV10 (HLG) jest wykonywana **razem z nakładaniem HUD** w shaderze D3D11 `PS_Y`/`PS_UV` (`gpu_shader_steady p50 = 0.131 ms`).
4. **Sufit kodera `hevc_nvenc p4` przez wrapper FFmpeg w Generic D3D11 (~144 FPS):**  
   W próbie `Generic HUD OFF` (`hud_upload=0.00 ms`, `gpu_hud=0.00 ms`), suma `sum_encode_send_ms` dla 118 klatek wyniosła `747.75 ms` (`6.34 ms/klatkę`), a całkowity `step p50 = 6.91 ms` (`~144.7 FPS`). Jest to górny pułap obecnego synchronicznego wywołania `avcodec_send_frame` + `avcodec_receive_packet` na jednej pętli w `telem_d3d11_generic.dll` (bez kolejki asynchronicznego ringa i z presetem `p4`).

---

## 3. Szczegółowe czasy wszystkich etapów (Generic HUD ON, 180 klatek)

Wszystkie wartości zmierzono lekką instrumentacją `TELEM_GENERIC_STAGE_TIMING=1` (`[GENERIC STAGE TIMING]`) oraz timerami D3D11 Timestamp Queries (`disjoint=0`, `dropped=0`).

### A. Podział faz życia eksportu (`phases`)
- **Przygotowanie projektu (wspólne dla sesji GUI, wczytanie MP4 + FIT + mapy):** `3.875 s` (`3875 ms`)
- **Przygotowanie potoku w `_render_pipeline` przed otwarciem kodera (`project_prep_ms`):** `0.65 ms`
- **Otwarcie D3D11 + dekodera + `hevc_nvenc` w DLL (`dll_open_ms`):** `135.04 ms` (`device=22.16 ms`, `decoder=2.14 ms`, `encoder=47.57 ms`; strona Python `python_open_ms=169.86 ms`)
- **Uruchomienie puli workerów CPU + SHM (`worker_pool_startup_ms`):** **`2831.64 ms`** *(dla porównania bez workerów przy `HUD OFF`: pominięte)*
- **Czas do pierwszej zdekodowanej klatki (`t_first_decoded_ms`):** `3108.58 ms`
- **Czas do pierwszej zakodowanej klatki (`t_first_encoded_ms`):** **`3758.65 ms`** *(w `HUD OFF`: **`140.31 ms`**)*
- **Opóźnienie pierwszej klatki w pętli Pythona (`first_frame_latency_ms`):** `3244.33 ms` (`first_worker_wait_ms=92.32 ms`)
- **Dren muxera `ffmpeg` po ostatniej klatce (`mux_drain_ms`):** `710.64 ms` (`3.95 ms/klatkę` zamortyzowane)
- **Finalizacja kontenera / rotacji (`postprocess_ms`):** `69.94 ms`
- **Całkowity czas pętli eksportu (`export_wall_ms`):** `6663.72 ms`

### B. Tabela 8 wymaganych etapów (`Generic HUD ON`, warmup `<30` vs steady `30..179`)

| Etap | Co obejmuje w Generic D3D11 | Całość `0..179` (`mean`) | Ustalony potok `30..179` (`mean` / `p50` / `p95` / `max`) | Komentarz |
| --- | --- | --- | --- | --- |
| **`decode_ms`** | `avcodec_receive_frame` (D3D11VA) + kopia bazowej klatki w GPU | CPU `1.1315 ms` | CPU `0.9203 / 0.750 / 1.873 / 5.395 ms`<br>GPU `0.0565 / 0.054 / 0.061 / 0.281 ms` | W pełni sprzętowy zero-copy D3D11VA |
| **`hud_compose_ms`** | Render ramki HUD (Pillow RGBA 4K) w workerze podprocesu (czas ścianowy per zadanie) | `389.28 ms` (`max 2333.14 ms`) | `350.90 / 81.62 / 2090.71 / 2333.14 ms` | Wykonywane równolegle; przy 31 workerach drastyczna kontencja CPU |
| **`transfer_ms`** | Kopia worker→SHM + `buf_prep` Pythona + CPU `UpdateSubresource` (`33.18 MB/f`) + GPU DMA | SHM `0.044 ms`, prep `0.019 ms`, CPU upload `8.188 ms`, GPU upload `1.760 ms` | CPU upload `6.996 / 6.366 / 14.691 / 27.633 ms`<br>GPU base copy `0.056 ms` | **Główne wąskie gardło w DLL:** `1473.9 ms` sumy na 180 klatek (71% czasu stepu DLL) |
| **`colorspace_ms`** | Fuzja konwersji RGB→BT.2020 HLG P010 i alpha-blendingu HUD w `PS_Y`/`PS_UV` | CPU submit `0.0617 ms` | CPU `0.0325 / 0.024 / 0.073 / 0.279 ms`<br>GPU shader `0.1385 / 0.131 / 0.222 / 0.382 ms`<br>GPU total `1.956 / 1.913 / 2.734 / 3.324 ms` | Praktycznie za darmo na RTX 5070 Ti (`0.14 ms` shader) |
| **`encode_submit_ms`** | `avcodec_send_frame(hevc_nvenc)` w DLL | `2.2377 ms` (`sum 402.79 ms`) | *(w `HUD OFF`: `6.34 ms/f` bo bez wcześniejszego czekania na `hud_upload`)* | W `HUD ON` część opóźnienia kodera chowa się w `hud_upload` |
| **`encode_wait_ms`** | `avcodec_receive_packet` + `finish` drain kodera | receive `0.0404 ms`, drain `0.0932 ms/f` (`16.77 ms` total) | — | Minimalne oczekiwanie; brak `EAGAIN` |
| **`mux_ms`** | Zapis Annex-B HEVC do potoku `ffmpeg.exe` + końcowy `mux_drain` | write `0.277 ms/f` (`49.87 ms`), drain `710.64 ms` | write `0.277 ms/f` | Live mux nie blokuje klatek w trakcie kodowania |
| **`queue_wait_ms`** | `slot_acquire`, `future.result()`, `producer_gap`, `pipe_queue.put` | `slot=8.49 ms`, `gap=3.85 ms` (`max 578.88 ms`), `put=0.009 ms` | `slot mean 8.49 ms`, `future_wait mean 10.28 ms (n=71)`, `gap 0.112 / 0.079 / 0.268 / 1.531 ms` | Oczekiwanie na wolne bufory SHM/workery przy rozruchu |

---

## 4. Wykorzystanie CPU / GPU

- **Generic HUD ON (31 workerów przed poprawką):**
  - Wykorzystanie CPU (próbkowane `ExportPerfSampler` / psutil, `n=34`): **średnio `42.61%`**, **szczyt `100.0%`** (pełne nasycenie wszystkich 32 wątków logicznych Ryzen 9 5950X podczas generowania kolejki początkowej HUD).
  - Moc według GUI (`lbl_stats_text`): `CPU Package Power: 143.6 W` (śr/max `143.6 W`, `0.330 Wh`), `GPU Board Power: 56.3 W` (śr `38.8 W`, max `57.8 W`, `0.096 Wh`).
  - Pamięć VRAM w DLL: `1163.2 MB` na starcie, szczyt `2290.8 MB` (`2.13 GiB` z `14.87 GiB` budżetu).
- **NVIDIA Native HUD ON (`170.3 FPS`):**
  - Wykorzystanie CPU (`perf_samples_summary`, `n=12`): **średnio `14.02%`**, **szczyt `23.9%`** (`[EXPORT PERF]` proces `cpu_proc_pct=129.0` ≈ `4%` z 32 wątków).
  - GPU NVML (`[EXPORT PERF] t_s=1.2`): `gpu_util=18%`, `mem_util=7%`, `enc_util=33%`, `dec_util=37%`, `power_w=66.0 W`, `temp=51°C`, `vram_used=5358 MB`, `pcie_tx=8933 KB/s`, `pcie_rx=27769 KB/s`.
  - Moc według GUI (`lbl_stats_text`): `GPU Board Power: 66.0 W` (śr `30.3 W`, max `66.0 W`, `0.031 Wh`), `CPU Package Power: 143.6 W` (`0.103 Wh`).

---

## 5. Wpływ HUD na FPS oraz wpływ uruchamiania kodera

1. **Koszt wyłączenia HUD (`HUD ON` → `HUD OFF`):**
   - `worker_pool_startup_ms`: **`2831.64 ms` → `0 ms`** (całkowite usunięcie puli workerów Python/Pillow i SHM).
   - `t_first_encoded_ms`: **`3758.65 ms` → `140.31 ms`** (**26.8x krócej** od utworzenia potoku do pierwszej zakodowanej klatki).
   - `hud_upload_dll`: **`6.996 ms` steady (`3.86 ms` pod koniec) → `0.00 ms`**.
   - `gpu_hud_upload_ms`: **`1.760 ms` → `0.00 ms`**.
   - `gpu_comp` (shader D3D11): **`0.1385 ms` → `0.05 ms`**.
   - **Przepustowość steady-state:** wzrost z **`~89.2–102.5 FPS`** do **`~140.5–143.8 FPS`** (**~36–40% realnego kosztu HUD** w ustalonym potoku i wielokrotna poprawa dla krótkich klipów).
2. **Wpływ samego uruchamiania kodera vs puli workerów:**
   - Otwarcie D3D11 + dekodera + `hevc_nvenc` w DLL zajmuje jedynie **`92.8–135.0 ms`** (`t_encoder_open_ms = 47.6–52.5 ms`).
   - Do tego w każdej sesji przed właściwym zapisem działa izolowany probe selekcji adaptera (`probe_wall_ms = 1202–1258 ms`).
   - Rzeczywistą przyczyną wielosekundowego zastoju po kliknięciu Eksport („pierwsza klatka po ~3.9 s”) **nie jest koder NVENC**, lecz **uruchomienie 31 procesów Pythona + rozruch renderowania pierwszej porcji klatek HUD na CPU (`~2.9–3.1 s`)**.

---

## 6. Porównanie Generic D3D11 vs NVIDIA Native (wyrównane warunki)

Obie próby uruchomiono z tego samego skryptu GUI w jednej sesji po wspólnym wczytaniu projektu (`3.875 s`), na `GX010427.MP4`, `3840x2160`, `hevc_main10`, HLG (`bt2020`/`arib-std-b67`), `bitrate=5M` (VBR `5000/6250 kbps`), ten sam `def_layout.json`, ta sama rotacja `-180°`, LIVE MUX audio AAC + GPMF, `max_frames=180`.

| Metryka | Generic D3D11 HUD ON | NVIDIA Native HUD ON | Różnica / przyczyna |
| --- | --- | --- | --- |
| Preset enkodera | `balanced` → NVENC **`p4`** | `Balanced` → **`P3`** (z `HEVC_BALANCED`) | `P3` jest o 1 stopień szybszy niż `p4` |
| Dekodowanie wideo | D3D11VA zero-copy (`0.75 ms` p50 CPU / `0.06 ms` GPU) | NVDEC zero-copy (`decode_ms=0.28 ms`) | Porównywalnie szybkie na GPU |
| Renderowanie HUD | **CPU Pillow (procesy potomne)** + `33.18 MB` `UpdateSubresource` co klatkę | **GPU Direct2D / DirectWrite** (`hud_d2d_ms=4.30 ms`, brak kopii 33 MB CPU→GPU) | Kluczowa przewaga architektury Native |
| Kompozycja + kolory | Shader `PS_Y`/`PS_UV` (`0.14 ms` GPU) | Shader GPU / VP (`vp_composite_ms=0.00`) | Oba szybkie na GPU |
| Wysyłka do NVENC | Synchroniczne `avcodec_send_frame` (`2.24–6.34 ms`) | Asynchroniczne ring submit (`nvenc_submit_ms=1.19 ms`) | Native równolegli kolejkę NVENCODE |
| Średnie zużycie CPU | **`42.61%` (max `100.0%`)** | **`14.02%` (max `23.9%`)** | Native oszczędza ~3x CPU i nie topi 144W na workerach |
| Czas GUI eksportu (180f) | `9.032 s` (w tym `2.83 s` start workerów) | **`3.188 s`** | ~2.8x krótszy czas ściany przy 180f |
| Wydajność potoku steady | **`89.2–102.5 FPS`** (sufit bez HUD: `143.8 FPS`) | **`170.3 FPS`** (`wall=1.06 s`) | Ograniczenie CPU→GPU uploadu (33 MB) + synchroniczny `avcodec` w `p4` |
| Jakość pliku MP4 (`ffprobe`) | `180f`, Main 10 `yuv420p10le`, `arib-std-b67`, `rot -180`, AAC+GPMF, `4.59 MB` | `180f`, Main 10 `yuv420p10le`, `arib-std-b67`, `rot -180`, AAC+GPMF, `4.70 MB` | Identyczna zgodność strumieni i metadanych |

---

## 7. Wprowadzona instrumentacja i minimalne poprawki (bez przebudowy DLL)

### A. Lekka instrumentacja etapów (domyślnie WYŁĄCZONA)
- [`src/ffmpeg/generic_stage_timing.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/generic_stage_timing.py) *(nowy moduł)*:
  - [`stage_timing_enabled()`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/generic_stage_timing.py#L20) zwraca `False`, dopóki `TELEM_GENERIC_STAGE_TIMING` nie ma wartości `1`/`true`/`yes`/`on`.
  - [`GenericStageTimer`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/generic_stage_timing.py#L109) + [`parse_frame_csv()`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/generic_stage_timing.py#L48) + [`emit_stage_timing()`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/generic_stage_timing.py#L289) obliczają statystyki faz rozruchu, rozgrzewania (`<30` klatek) i ustalonego potoku (`>=30`) oraz wszystkich 8 etapów bez dokładania synchronizacji GPU.
- [`src/ffmpeg/shared_memory.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/shared_memory.py#L385): gdy `stage_timing_enabled` (`job[5]`) jest `True` i `audit_enabled` jest `False`, mierzy `compose_ms` i `shm_copy_ms` i zwraca 4-krotkę; przy ustawieniu domyślnym (`OFF`) zwraca dotychczasową 2-krotkę z zerowym narzutem.
- [`src/ffmpeg/generic_d3d11_exporter.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/generic_d3d11_exporter.py#L386-L520): zapis `buf_prep_ms` i `frame_end_ts` warunkowany `self._stage_timing`.
- [`src/ffmpeg/streaming.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/streaming.py#L2392-L3061): zbieranie czasów kolejek, pierwszego workera, `worker_pool_startup_ms` i emisja `[GENERIC STAGE TIMING]` tylko przy włączonej fladze. Ponadto gdy `hud_mode == "none"` (`_generic_no_hud_mode`), nie jest w ogóle uruchamiana pula workerów i SHM.

### B. Minimalne poprawki produkcyjne w Pythonie (nie przebudowywano DLL)
1. **Usunięcie przecieku `base=workers` (31 workerów → 4 workery na 4K):**  
   W [`src/ffmpeg/streaming.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/streaming.py#L2505) zmieniono:
   ```python
   # przed: _gw = generic_hud_workers_for_this_machine(overlay_w, overlay_h, base=workers)
   _gw = generic_hud_workers_for_this_machine(overlay_w, overlay_h)
   ```
   Dzięki temu na Ryzen 9 5950X + 4K działa projektowe `MAX_WORKERS = 4` (zamiast 31 procesów), co drastycznie zmniejsza czas startu puli workerów (`~2.83 s` → oczekiwane kilkaset ms), pamięć SHM (`2.06 GB` → `~265 MB`) oraz kontencję CPU podczas `UpdateSubresource`.
2. **Naprawa wyjątku `queue.Full` przy wstawianiu sentinela `None` na normalnym EOF:**  
   W [`src/ffmpeg/streaming.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/streaming.py#L2894) zastąpiono nieblokujące `pipe_queue.put_nowait(None)` blokującym `_put_frame(None)` z ochronnym `put_nowait` wyłącznie jako fallback po błędzie/przerwaniu.
3. **Stan weryfikacji poprawki (wymagającej pomiaru eksportowego):**  
   Obie poprawki zostały zweryfikowane nowymi testami jednostkowymi ([`tests/test_generic_stage_timing.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_generic_stage_timing.py#L139-L157)). Z uwagi na wyczerpany limit **3/3 eksportów**, rzeczywisty zysk FPS na żywym eksporcie Generic HUD ON oraz pełne ukończenie 180f Generic HUD OFF po poprawkach **wymagają odrębnego pomiaru po akceptacji** — nie deklarowano niezweryfikowanego liczbowo zysku FPS po poprawce.

### C. Zalecana przyszła optymalizacja (poza obecną małą poprawką)
Główny pozostały sufit w ustalonym potoku (`~90–102 FPS` vs `144 FPS` HUD OFF) wynika z przesyłania pełnej klatki `3840x2160 RGBA` (`33.18 MB/klatkę`) z CPU do GPU przez `UpdateSubresource`. Dalsze zbliżenie do poziomu `140+ FPS` wymagałoby optymalizacji po stronie natywnej (`staging/ring` upload, częściowe prostokąty dirty-rect lub przeniesienie rysowania HUD dla Generic na D2D/GPU wzorem NVIDIA Native), co wykracza poza bezpieczną małą poprawkę bez przebudowy DLL.

---

## 8. Wyniki krótkich testów i weryfikacja integralności

### A. 3 krótkie eksporty badawcze (budżet 3/3, pojedyncza sesja GUI przed końcową poprawką w `streaming.py`)
1. **`generic_hud_on` (180 klatek):**
   - `EXIT OK`, plik MP4 `4,594,904 B` (`p1_generic_hud_on_180f.mp4`), klatka `frame90` PNG `18,880,487 B`.
   - `ffprobe`: 3 strumienie (`hevc` Main 10 `yuv420p10le`, `3840x2160`, `bt2020`/`arib-std-b67`, `pc`, `hvc1`, `180` klatek, `Display Matrix -180°`; `aac` stereo 48 kHz; `bin_data/gpmd` 6 pakietów).
   - `actual_backend=generic_d3d11`, `actual_encoder=hevc_nvenc`, `fallback_reason=none`, `steady_wall_fps=89.23`, `total_wall_fps=27.01`.
2. **`nvidia_native_hud_on` (180 klatek):**
   - `EXIT OK`, plik MP4 `4,700,538 B` (`p1_nvidia_native_hud_on_180f.mp4`), klatka `frame90` PNG `19,646,643 B`.
   - `ffprobe`: 3 strumienie (`hevc` Main 10 `yuv420p10le`, `3840x2160`, `bt2020`/`arib-std-b67`, `pc`, `hvc1`, `180` klatek, `Display Matrix -180°`; `aac` stereo; `gpmd`).
   - `actual_backend=nv`, `actual_encoder=nv`, `[NVIDIA PIPELINE STATS] frames=180 wall=1.06s fps=170.3`.
3. **`generic_hud_off` (`hud_mode=none`, cel 180 klatek):**
   - DLL zakodowała i zapisała `118/180` klatek (`packets=116`, `bytes=2,957,869`, `finish_rc=0`), osiągając `p50 step=6.91 ms` (`144.7 FPS`, okno `60..117` mean `143.8 FPS`, `t_first_encoded_ms=140.31 ms`).
   - Po klatce 118 wątek producenta rzucił `queue.Full` przy `pipe_queue.put_nowait(None)` (`streaming.py:2894`), przez co muxer nie sfinalizował pliku MP4 (błąd naprawiony w kolejnym kroku w `streaming.py`).
- **Procesy potomne i integralność po testach:**
  - `active_registry_pids_before_close = []`, `active_registry_pids_after_close = []`, `new_lingering_ffmpeg_pids = []` (`Get-Process ffmpeg` puste).
  - `def_layout.json` nienaruszony (`SHA-256` przed i po: `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`).

### B. Testy jednostkowe (po wszystkich zmianach w kodzie)
- `pytest -q tests/test_generic_stage_timing.py tests/test_etap5h_writer_queue.py` → **`7 passed in 0.66s`** (exit code `0`).
- `pytest -q tests/test_generic_d3d11_selection.py -k "generic_hud_worker_policy"` → **`2 passed, 21 deselected in 0.50s`** (exit code `0`).
- `pytest -q tests/test_generic_stage_timing.py tests/test_etap5h_writer_queue.py tests/test_render_cancel_process_lifecycle.py -k "not slow"` → **`10 passed, 1 error in 11.47s`** (jedyny błąd to niezwiązany teardown na Windows w `tests/test_render_cancel_process_lifecycle.py::test_cancel_process_uses_bounded_terminate_fallback`: `cannot instantiate 'PosixPath' on your system`).

---

## 9. Ograniczenia pomiarów

1. **Brak re-benchmarku po zastosowaniu poprawek:** Limit **3 eksportów** został całkowicie wykorzystany na fazę diagnozy i porównań (`generic_hud_on`, `nvidia_native_hud_on`, `generic_hud_off`). Wpływ ograniczenia liczby workerów z `31` na `4` i naprawy `_put_frame(None)` został potwierdzony analizą kodu oraz testami jednostkowymi i wymaga pomiaru eksportowego w kolejnym cyklu.
2. **Niedokończony plik MP4 w `generic_hud_off`:** Próba 3 zakończyła się przy klatce `118/180` przez `queue.Full`; statystyki DLL (`118` klatek, w tym steady `30..117` oraz `60..117`, `GPU timing disjoint=0`) są wiarygodne, ale brak finalnego MP4 z tej jednej próby.
3. **Różnica presetu enkodera między porównywanymi ścieżkami:** Wyrównanie użyło domyślnych ustawień `Balanced`: Generic mapuje `balanced` na NVENC `p4`, natomiast NVIDIA Native mapuje `Balanced` na `P3` (`HEVC_BALANCED`).
4. **Długość próby 180 klatek (~6 s):** Krótki fragment silnie eksponuje koszty rozruchu (dlatego w raporcie oddzielono fazy rozruchu, rozgrzewania `0..29` i potoku ustalonego `30..179` oraz `120..179`).

---

## 10. Status końcowy: **PARTIAL**

- **PASS w zakresie diagnozy, instrumentacji i minimalnej poprawki:** zidentyfikowano jednoznacznie główne wąskie gardła (`31` workerów zamiast `4` + upload `33.18 MB/klatkę` przez `UpdateSubresource` vs `0.14 ms` shadera GPU), oddzielono rozruch od `89.2–102.5 FPS` steady (`HUD ON`) i `~143.8 FPS` (`HUD OFF`) vs `170.3 FPS` (`NVIDIA Native`), wdrożono wyłączoną domyślnie instrumentację 8 etapów i minimalne poprawki w Pythonie bez ruszania DLL oraz zweryfikowano je testami jednostkowymi.
- **Powód statusu `PARTIAL`:** brak ponownego pomiaru eksportowego po poprawkach ze względu na twardy limit 3 eksportów oraz niedomknięcie próby `HUD OFF` (118/180f przed poprawką sentinela `queue.Full`).
