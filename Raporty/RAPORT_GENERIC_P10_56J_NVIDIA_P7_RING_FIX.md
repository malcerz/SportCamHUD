# SportCamHUD — P10.56J: naprawa awarii HEVC P7 NVIDIA Modern (pierścień buforów UHQ)

- **Data:** 2026-12-04
- **Host:** `MALCERZPC`, Windows 11, Ryzen 9 5950X, **NVIDIA GeForce RTX 5070 Ti** (sterownik 610.88, `nvwgf2umx.dll` 32.0.16.1088, 16 GB), Python **3.14.6** (`.venv`)
- **Repozytorium:** `C:\_DEV\SportCamHUD-generic`, `main`
- **Commit wejściowy:** `97646ae6f6adab1b8cdb47021fe02605895e93d8` (= `origin/main`, fast-forward niepotrzebny)
- **Commity końcowe (opublikowane na `origin/main`):**
  - `7b71c5c82cafc5e778bb0d9141f6bced801876eb` — P10.56J: size the NVIDIA Modern HEVC P7 ring from the UHQ config
  - `7653442` — Pin rebuilt telem_nvenc_native.dll (050b3d3d) in runtime_manifest.json
- **Nowa DLL NVIDIA Modern:** `telem_nvenc_native.dll`, **SHA-256 `050b3d3d282b42e8c8192d85a0faae2aa93aafa75e2489092fcec3c6159d4bb1`**, 4 018 638 B
- **Release:** `nvidia-native-p7ring-7b71c5c` (`telem-nvenc-native-win-x64.zip`, SHA-256 `885449820f8d99fc6440272efff75a14fd43acac97f0ccb7e08b6e7ae28697fd`)
- **Status końcowy: PASS** (z ograniczeniami w rozdz. 7: HEVC SDR na materiale niekanonicznym, brak testu GPU bez wymaganych capabilities, ścieżka GUI komunikatu odmowy Configure sprawdzona tylko na poziomie DLL)

---

## 1. Stan wejściowy i zabezpieczenie danych

- `git fetch origin`: `HEAD == origin/main == 97646ae`, brak potrzeby aktualizacji. Bez `reset --hard`, bez `git clean`.
- Lokalna zmiana użytkownika: `def_layout.json` (niezatwierdzona). Backup: `K:\SportCamHUD_backup\P10_56J_20261204_095130\def_layout.json` + `worktree.diff`; SHA-256 kopii = oryginału = `ba4eeb38…` (odczyt potwierdzony). Plik na końcu zadania niezmieniony (`ba4eeb38…`).
- Poprzednia DLL Modern `037a9ded` zachowana: `K:\SportCamHUD_backup\P10_56J_20261204_095130\runtime_nvidia_bin\telem_nvenc_native.dll.037a9ded` (SHA zweryfikowany).
- Runtime: `provision_runtime.py --check --no-download` → `provision: OK` przed zmianami.
- Przeczytano `RAPORT_GENERIC_P10_56I_MODERN_P6_P7_TIMESTAMPS.md`.

## 2. Diagnoza

Źródło kanoniczne: `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp`.

1. `Configure()` podnosił minimalny pierścień (`min_ring`) do 32/40 **tylko dla AV1**; dla HEVC pozostawało **8** (Python przekazuje `ring_size=0`).
2. Dla HEVC P7 `ResolveEncoderProfile()` ustawia `tuning=UHQ (5)`, `tfLevel=4`, `frameIntervalP=6` (5 B-klatek), `lookahead=25`, ale następnie reguła `if (ring_size <= 16 …) enableLookahead = 0` wyłączała lookahead.
3. Kombinacja **UHQ + temporal filter 4 + lookahead 0** powoduje deterministyczną awarię sterownika `nvwgf2umx.dll` `0xC0000409` (potwierdzone w P10.56I: ring 8 i 16 → FAIL).
4. Dlaczego ring nie może być dowolnie mały przy lookahead: pętla `FrameLoopThread` przed ponownym użyciem slotu czeka blokująco na najstarszy bitstream (slot-reuse guard). Przy lookahead *L* i *B* klatkach przestawianych NVENC przetrzymuje do *L + B + 1* obrazów, zanim zwróci pierwszy bitstream. Pierścień mniejszy niż to okno oznacza oczekiwanie na bitstream, którego NVENC jeszcze nie wyprodukował. Dlatego **`ring=17` z P10.56I nie jest bezpieczny** — przeszedł tylko dlatego, że test 15 klatek w ogóle nie zawinął pierścienia.
5. Dodatkowe ograniczenie: `EncodeFrame()` ogranicza liczbę bitstreamów w locie do 32 przy lookahead/B-klatkach — okno *L + B + 1* musi się w nim mieścić (25 + 5 + 1 = 31 ≤ 32).

## 3. Naprawa (minimalna, tylko NVIDIA Modern + exporter)

### 3.1. `d3d11_nvenc_pipeline.cpp/.h`
- **Plan P7 UHQ (`PlanHevcUhq`)**: `B = 5` (domyślne; TF wymaga `frameIntervalP ≥ 5`), `lookahead = 25` (domyślne; ograniczone do `32 − B − 2` = limit bitstreamów w locie), `ring = align8(lookahead + B + 4)` = align8(34) = **40**. Rezerwa 4 = ta sama reguła co istniejący dobór lookahead AV1 (`ring − 4`); wyrównanie do 8 daje dokładnie potwierdzony punkt odniesienia `ring=40` z P10.56I.
- `Configure()`: `min_ring` dla HEVC P7 z planu; **P1–P6 bez zmian (ring 8)**, **AV1 bez zmian**.
- `ResolveEncoderProfile()` dla HEVC UHQ: B-klatki i lookahead z planu; **brak cichej degradacji** — zamiast wyłączania lookahead weryfikacja capabilities NVENC: `SUPPORT_LOOKAHEAD`, `SUPPORT_TEMPORAL_FILTER`, `NUM_MAX_BFRAMES ≥ B` i `B ≥ 4`, `SUPPORT_10BIT_ENCODE` (Main10), `lookahead > B`, `ring ≥ lookahead + B + 4`. Brak → `NV_ENC_ERR_UNSUPPORTED_PARAM` z komunikatem PL/EN: *„NVENC nie spełnia wymagań P7 UHQ (…), wybierz P6 / NVENC does not meet P7 UHQ requirements (…), use P6”*. Log: `[NVENC P7] uhq b_frames=… lookahead=… ring=… ring_need=… temporal_filter=… lookahead_cap=… -> ok`.
- **Kontrola VRAM przed alokacją pierścienia P7** (`CheckRingVram`, DXGI `QueryVideoMemoryInfo` budget − usage): potrzeba = ring × (P010/NV12 + BGRA8 HUD na slot) + 768 MB rezerwy (referencje UHQ, lookahead/TF, pula bitstreamów, dekoder, podgląd). Za mało → `Configure()` zwraca 0, `TelemProgressInfo.error_code=-1`, komunikat PL/EN: *„HEVC P7 UHQ: za mało wolnej VRAM (potrzeba X MB, wolne Y MB), zamknij inne aplikacje GPU lub wybierz P6 / not enough free VRAM …”*. Nieudana alokacja pierścienia P7 również raportowana PL/EN. Log: `[NVENC RING] hevc_p7 ring=40 slot_mb=… need_mb=… free_mb=…`.
- ABI bez zmian: brak zmian w eksportowanych funkcjach i strukturach (`telem_nvenc_api.h` nietknięty); tabela eksportów 35/35 identyczna z `037a9ded` (`objdump -p`).

### 3.2. `src/ffmpeg/nvidia_native_exporter.py`
- Po nieudanym `telem_nvenc_configure` odczyt `telem_nvenc_get_progress`; jeśli DLL podała przyczynę → `EncoderError(NVENC_INIT_FAILED, stage=encoder_init)` z komunikatem PL/EN (GUI: „Sprzętowy enkoder zakończył działanie z błędem. Przyczyna: …”). Bez przyczyny (np. Pascal DLL) — dotychczasowy `RuntimeError`.
- Informacyjny `ring_snapshot` (snapshot GUI) nie twierdzi już `8` dla P7.

### 3.3. Nie zmieniono
DLL Pascal, AMD, Intel, Generic, CUDA; presety P1–P6; AV1; transport NUT; PTS/DTS; LIVE MUX; korekcja kolorów; podgląd GPU; `def_layout.json`.

## 4. Build i publikacja DLL

- Testowa DLL zbudowana tymi samymi flagami co `tools/build_nvidia_native.py` (WinLibs clang 19.1.1, NVENC SDK 13.1) → `050b3d3d…`.
- Po commicie `7b71c5c` oficjalny build `tools/build_nvidia_native.py --package …` → **`050b3d3d…` — bajtowo identyczny z DLL testowaną**, więc wszystkie wyniki z rozdz. 5 dotyczą publikowanej biblioteki.
- `git push origin main` (`97646ae..7b71c5c`), `gh release create nvidia-native-p7ring-7b71c5c` (target `7b71c5c`), aktualizacja wpisu `nvidia/bin/telem_nvenc_native.dll` w `runtime/runtime_manifest.json` (sha256, size 4018638, source_commit, download_url, purpose), commit `7653442`, push.
- **Weryfikacja pobrania:** `provision_runtime.py --vendors nvidia` → `downloaded runtime/nvidia/bin/telem_nvenc_native.dll`, `provision: OK`; plik w `runtime/nvidia/bin` ma SHA-256 `050b3d3d…`. Pełne `--check --no-download` wszystkich vendorów → `provision: OK`. Domyślny wybór DLL (bez override) → `runtime\nvidia\bin\telem_nvenc_native.dll`, „GPU architecture modern”, SHA `050b3d3d…`.
- Nowego EXE / Portable ZIP nie budowano.

## 5. Walidacja

Harness kanoniczny: `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` (ścieżka przycisku Eksport w GUI), cięcia i anulowanie: `tools/cut_export_probe.py` (direct / queue `--cancel-in-segment`). Izolacja użytkownika `tools/user_data_isolation.py` (APPDATA/LOCALAPPDATA na K:), TEMP na K:, DLL przez `TELEM_NVENC_DLL_OVERRIDE`, kopia `def_layout.json` (17 aktywnych wskaźników, mapa, kompas), 40 Mb/s VBR (max 50), aktywny podgląd. **Bez wymuszania `ring_size`** — rozmiar pierścienia wynika wyłącznie z nowej logiki DLL przy standardowej konfiguracji aplikacji (`ring_size=0`). Jakość P7 przekazywana jak w P10.56I (`nvidia_quality=P7`); P6 przez `TELEM_NVIDIA_QUALITY_PRESET=6` (jak w P10.56I).

Materiał kanoniczny (`BENCHMARKS.md`): `Video/GX020079.mp4` + `Video/GX020079.fit` (4K HLG HEVC Main10, 29.97 fps, obrót −180°, AAC 48 kHz). SDR: **materiał niekanoniczny** `K:\GoPro\GX020387.MP4` (4K HEVC 8-bit BT.709), **bez FIT** (tylko GPMF; parowania nie zgadywano) — kanoniczny materiał HLG jest przez preflight aplikacji odrzucany dla H.265 8-bit SDR (brak tone-mappingu w NVIDIA Native; zachowanie zamierzone, nie regresja).

Weryfikacja każdego wyniku: ffprobe (strumienie, kolor, rotacja), pakiety (`DTS` ściśle monotoniczne, unikalne `PTS`, `ctts ≥ 0`), pełne dekodowanie `ffmpeg -v warning -xerror -f null` (rc i ostrzeżenia), typy klatek, audio (pakiety, monotoniczność, różnica długości A/V). Synchronizacja: dopasowanie klatek wideo wyniku do mapowanych klatek SOURCE (środkowy wycinek, ±3 klatki) oraz korelacja audio (8 kHz, ±100 ms) per segment. Każdy przebieg zakończony terminalnie (exit 0, brak procesów potomnych).

### 5.1. Faktyczna konfiguracja NVENC

| Przebieg | `[NVENC CONFIG]` |
|---|---|
| HEVC P7 (wszystkie przebiegi P7) | `preset={84848C12…}` P7, `tuning=5 (UHQ)`, `rc=1 (VBR)`, `40M/50M`, `vbv=40M`, `multipass=2 (full res)`, **`lookahead=25`**, `b_frames=5`, `aq=1`, `temporal_aq=0`, `b_ref=2 (middle)`, **`temporal_filter=4`**, **`ring=40`**, `decode_delay=2`; `[NVENC P7] b_frames=5 (max 5) lookahead=25 ring=40 ring_need=34 temporal_filter=1 lookahead_cap=1 -> ok` |
| HEVC P6 | `{8E75C279…}` P6, `tuning=1 (HQ)`, `multipass=2`, `lookahead=0`, `b_frames=5`, `b_ref=2`, `temporal_filter=4`, `ring=8`, `decode_delay=2` — **identycznie jak przed zmianą** |
| HEVC P3 | `{36850110…}` P3, `tuning=1`, `multipass=0`, `lookahead=0`, `b_frames=0`, `aq=1`, `ring=8`, `decode_delay=0` |
| AV1 (Quality → P5) | `{21C6E6B4…}`, `tuning=1`, `multipass=2`, `lookahead=16`, `b_frames=5`, `temporal_aq=1`, `b_ref=2`, `ring=32` — **bez zmian** |

Rozmiar slotu pierścienia: 55,4 MB (P010 4K + BGRA 4K), 43,5 MB dla SDR NV12; kontrola VRAM P7: potrzeba 2 982 MB (HLG) / 2 508 MB (SDR), wolne ~14,2 GB.

### 5.2. Wyniki eksportów

| # | Przebieg | Exit | Klatki (pakiety / zdekodowane) | I / P / B | Dekodowanie | DTS / PTS | Audio (LIVE MUX) | FPS potoku | QP śr. (min–max) | Bitrate | VRAM proc. | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | HEVC Main10 HLG P7 **301** | 0 | 301 / 301 | 2 / 51 / 248 | rc=0, 0 ostrz. | DTS −2002…298298 (+1001), PTS 0…300300, ctts<0: 0 | copy, 1 segm., 471 pkt, ΔA/V +4,6 ms | **28,7** | 30,67 (17–33) | 40,87 Mb/s | 3 609 MB | **PASS** |
| 2 | HEVC Main10 HLG P7 **1000** | 0 | 1000 / 1000 | 4 / 168 / 828 | rc=0, 0 ostrz. | DTS monot., PTS krok 1001 ×999, ctts<0: 0 | copy, 1565 pkt, ΔA/V +20 ms | **30,0** | 25,68 (16–33) | 37,62 Mb/s | 3 678 MB | **PASS** |
| 3 | HEVC **SDR** P7 120 (niekanon., GPMF) | 0 | 120 / 120 | 1 / 20 / 99 | rc=0, 0 ostrz. | monot., ctts<0: 0 | copy, 188 pkt, ΔA/V +6,7 ms | 27,9 | 27,76 (16–31) | 48,55 Mb/s | 2 678 MB | **PASS** (HEVC Main 8-bit, BT.709/BT.709/BT.709, full) |
| 4 | HEVC P7 **cięcie A/B** `[[1,2],[3,4]]` 120 (3 segmenty) | 0 | 120 / 120 | 3 / 20 / 97 | rc=0, 0 ostrz. | DTS −2002…117117 monot., PTS 0…119119 | concat_filter, 3 segm., 189 pkt, ΔA/V 0,000 s | 24,5 | 28,30 (17–32) | 60,67 Mb/s | 3 673 MB | **PASS** |
| 5 | HEVC P6 121 (regresja) | 0 | 121 / 121 | 1 / 20 / 100 | rc=0 | DTS −2002…118118 | copy, 190 pkt, ΔA/V +16 ms | 31,6 | 29,04 (20–31) | 45,92 Mb/s | 1 860 MB | **PASS** — rozmiar MP4 23 307 994 B i QP **identyczne z P10.56I** |
| 6 | HEVC P3 120 (regresja) | 0 | 120 / 120 | 1 / 119 / 0 | rc=0 | DTS 0… monot. | copy, 188 pkt | 198,0 | 29,45 (21–30) | 45,07 Mb/s | 1 860 MB | **PASS** — strumień wideo MD5 `c1dc8cb9…` **identyczny** z DLL 037a9ded |
| 7 | AV1 120 (regresja, P5) | 0 | 120 / 120 | (AV1) | rc=0 | monot. | copy, 188 pkt | 82,3 | 123,10 (58–136) | 46,18 Mb/s | 3 200 MB | **PASS** — MD5 `db01f546…` **identyczny** z DLL 037a9ded |

Wszystkie wyniki: HEVC/AV1 10-bit `yuv420p10le`, BT.2020/ARIB STD-B67, zakres `pc`, displaymatrix −180° (poza SDR, gdzie źródło bez obrotu).

### 5.3. Synchronizacja audio, wideo i HUD

- **P7 301:** opóźnienie wideo 0 klatek (początek, środek, koniec), audio 0 ms (r = 1,0).
- **P7 cięcie (3 segmenty, SOURCE 0–29, 60–89, 120–179 → OUTPUT 0–119):** w każdym segmencie wideo 0 klatek, audio 0 ms (r = 1,0 / 1,0 / 0,9997). Audio i wideo używają tego samego planu segmentów (`[NVIDIA CUT SEGMENT] 1/3 … 3/3`, `[NVIDIA LIVE MUX] audio=concat_filter segments=3`).
- **HUD na granicach cięć** (kontrola wizualna klatek wyniku 29|30 i 59|60): GODZINA 06:55:51 → 06:55:52, CZAS 00:00 → 00:02; 06:55:53 → 06:55:54, CZAS 00:02 → 00:04 — HUD podąża za indeksem SOURCE, skoki odpowiadają usuniętym sekundom, bez przesunięć.
- Każdy segment otwiera nową sesję NVENC z P7 UHQ/lookahead 25 (3 × `[NVENC CONFIG] … lookahead=25 … ring=40`); każdy zaczyna się od IDR (3 klatki I) i jest w pełni opróżniany (EOS drain) — końcówka P7 301: `(297297, 300300, +3003)`, `(298298, 299299, +1001)`.

### 5.4. VRAM i stabilność alokacji buforów

- Pierścień P7 alokowany raz w `Configure()` (40 slotów), bez realokacji w trakcie eksportu.
- P7 1000 klatek: VRAM systemowy (próbki co 5 s) 5 614 → 5 634 → 5 634 MB, NVML `vram_used` 5 889 → 5 920 → 5 920 MB — **płasko, brak wzrostu**; VRAM procesu (DXGI) na końcu 3 678 MB.
- **Brak oczekiwań slot-reuse guard** w żadnym przebiegu P7 (`[GUARD TRIGGER]` = 0) — pierścień 40 w pełni pokrywa okno lookahead + B. P6 (ring 8) ma 37 takich oczekiwań — identycznie jak w P10.56I (zachowanie dotychczasowe).
- Podgląd GPU aktywny: P7 301 `preview_polled=emitted=received=displayed=16`, P7 1000 = 55.

### 5.5. Anulowanie i ponowienie eksportu

- **Anulowanie w trakcie kodowania P7 + ponowienie z kolejki** (`cut_export_probe.py queue … --cancel-in-segment 2`, cięcie `[[1,2],[3,4]]`, 120 klatek): anulowanie przyciskiem GUI w segmencie 2 (30 klatek zakodowanych, lookahead P7 wypełniony) → status `cancelled`, `finished_signals=0`, wynik **nie** promowany (zachowany tylko częściowy `*.tmp.mp4` zgodnie z polityką PARTIAL KEPT), brak błędów; następnie ponowienie tego samego zadania w tym samym procesie → `done`, segmenty 1–3, 120/120 klatek, pełne dekodowanie rc=0, ΔA/V 0,0 s. Wynik ponowienia **identyczny** z przebiegiem bez anulowania (30 500 142 B, QP 28,30) — **PASS**.
- **Anulowanie w fazie startu + nowy eksport** (`generic_d3d11_real_export.py --cancel-at-frame 60 --restart-frames 120`): harness wysłał anulowanie na pierwszym zdarzeniu postępu (0 klatek zakodowanych) → `worker_exited`, brak pliku; nowy eksport P7 120 klatek → 120/120, rc=0, ΔA/V +6,7 ms — **PASS** (pokrywa tylko anulowanie w fazie inicjalizacji).
- Uwaga: tryb `--cancel-after-frames` sondy cięć obserwuje licznik potoku Generic (`frames_in`), którego NVIDIA Native nie udostępnia — przebieg czekał do przerwania; zatrzymano go ręcznie (procesy zakończone, eksport sam w sobie zakończył się poprawnie). To ograniczenie narzędzia, nie DLL.

### 5.6. Ścieżka odmowy (czytelny błąd zamiast awarii sterownika)

Bezpośredni test DLL (ctypes) z rozdzielczością wymagającą pierścienia ~38,6 GB: `16384×8640 P7` → `configure=0`, `error_code=-1`, komunikat (UTF-8, 198 B): *„HEVC P7 UHQ: za mało wolnej VRAM (potrzeba 38568 MB, wolne 15218 MB), zamknij inne aplikacje GPU lub wybierz P6 / not enough free VRAM (need 38568 MB, free 15218 MB), close other GPU apps or use P6”*. Ten sam rozmiar z P6 → `configure=1` (ścieżka P6 bez kontroli P7). 4K P7 → `configure=1`. Brak awarii procesu.

### 5.7. Testy jednostkowe (ukierunkowane, bez pełnego pytest)
`test_nvidia_stream_timestamps`, `test_nvidia_telemetry_abi`, `test_nvidia_cut_frame_plan`, `test_nvidia_qp_stats`, `test_p10_54l2_nvidia_color`, `test_nvidia_dll_selector`, `test_nvidia_mux_ffmpeg_path` → **103 passed, 1 skipped**.

## 6. Wydajność — porównanie z P10.56I

| | P10.56I diag. (`ring=40` wymuszony w pamięci, 301 kl.) | P10.56J (standardowa konfiguracja, 301 kl.) | P10.56J (1000 kl.) |
|---|---|---|---|
| FPS potoku | 28,75 | **28,7** | **30,0** (dłuższa próba amortyzuje start i opróżnianie lookahead) |
| QP śr. / bajty bitstreamu | 30,67 / 51 305 717 | **30,67 / 51 305 717** (MP4 51 635 424 B — identyczny) | 25,68 |
| VRAM procesu (DXGI) | 2 858,8 MB | 3 609,1 MB | 3 678,3 MB |

- Bitstream P7 301 jest identyczny z ablacją diagnostyczną P10.56I — nowa logika daje dokładnie tę samą konfigurację enkodera bez wymuszania.
- Różnica VRAM (+750 MB) to **przesunięcie środowiska**, nie zmiana DLL: P10.56I mierzono na zainstalowanym runtime 1.17.2 (Python 3.14.7), tu na repozytorium (`.venv`, Python 3.14.6). Ten sam efekt widać dla P6 (1 072,8 → 1 860,4 MB) przy niezmienionej ścieżce P6. Przyrost P7 względem P6: **+1 749 MB tu vs +1 786 MB w P10.56I** — zgodny z 32 dodatkowymi slotami × 55,4 MB.
- GPU NVML P7 301: śr. 63,4 W, maks. 72,7 W, 0,236 Wh; P7 1000: śr. 62,8 W, maks. 65,9 W, 0,631 Wh. Moc CPU: niedostępna (Core Temp/HWiNFO nie działały) — pominięta.
- Brak rozbudowanych benchmarków; długości prób różne (301 vs 1000), FPS nie należy porównywać zamiennie.

## 7. Ograniczenia, ryzyko i NOT TESTED

- **NOT TESTED:** GPU bez wymaganych capabilities P7 (Turing bez TF/lookahead) — ścieżka odmowy capabilities sprawdzona tylko w kodzie i logu `-> ok`; komunikat odmowy Configure w pełnym GUI (sprawdzona DLL i kod exportera, nie end-to-end przez przycisk); Pascal/AMD/Intel (bez zmian, brak sprzętu w zadaniu).
- **HEVC SDR** na materiale niekanonicznym (`GX020387`, bez FIT).
- **Obserwacja (nie zmieniano):** dla UHQ NVENC wymaga `frameIdx` monotonicznego od 0; segmenty 2+ cięcia startują z `frameIdx` = indeks SOURCE (60, 120). Wyniki cięcia są poprawne (klatki, dekodowanie, synchronizacja, deterministyczny bitstream), ale jest to odstępstwo od dokumentacji SDK — kandydat na osobne zadanie.
- **Ryzyko regresji:** niskie. P3/AV1 bitowo identyczne ze starą DLL, P6 identyczny rozmiarem i QP z P10.56I, ABI bez zmian. Koszt: P7 zajmuje ~1,75 GB więcej VRAM (zamierzone, z kontrolą przed alokacją). Rezerwa 768 MB w kontroli VRAM jest szacunkiem z pomiaru (peak − pierścień); na kartach z małą ilością VRAM P7 zostanie odrzucony z komunikatem zamiast awarii.
- Artefakty testowe (MP4, userdata izolowane, TEMP) były wyłącznie na `K:\_tmp\p10_56j` i zostały usunięte po zadaniu; `scratch/gui_nvidia_runtime_snapshot.json` zapisany przez test GUI usunięty. Profil użytkownika (`%APPDATA%`/`%LOCALAPPDATA%\SportCamHUD`) niezmieniony. Brak aktywnych procesów `SportCam*`/`ffmpeg*`/`ffprobe*`/`mpv*`.
- Raporty nie zostały dodane do Git.
