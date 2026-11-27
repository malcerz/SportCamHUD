# RAPORT P10.47: Końcowa walidacja Intel Iris Xe

- **Data:** 2026-11-26
- **Stanowisko:** Surface Laptop 5, Intel Core i7-1265U, Intel Iris Xe Graphics (VEN_8086&DEV_46A8, sterownik 32.0.101.7085), zasilanie AC. Schemat zasilania: **Wysoka wydajność** (P10.37 było na Zrównoważonym – wyniki FPS nie są wprost porównywalne).
- **Repozytorium / gałąź:** malcerz/SportCamHUD, `integration/p10-42-unified`
- **Commit wejściowy:** `872b05967c54223ec1e8fdabc566d4a4a70c70ce`
- **Commit po poprawce harnessu (opublikowany):** `38fa7b538dfb298072a117e58619fcc1b089f74f` (zmiany tylko w `tools/`)
- **Wynik końcowy:** **PASS WARUNKOWY (PASS z ograniczeniami opisanymi w pkt 7)** – patrz rekomendacja w pkt 8.

## 1. Stan wejściowy i ochrona środowiska
- `C:\_DEV\SportCamHUD-generic` nie był repozytorium Git (tylko podkatalog `Raporty`). Za zgodą użytkownika: `git init`, `fetch` gałęzi, checkout na `872b059…` (zgodny z wymaganym SHA). Nie utworzono nowych katalogów ani gałęzi (poza lokalną gałęzią śledzącą `integration/p10-42-unified`).
- Plik lokalny `Raporty\RAPORT_GENERIC_P10_25_UNIFIED_SOURCE_INTEGRATION.md` różnił się od śledzonego – **zmieniono nazwę** na `…local-backup.md` (nic nie usunięto). Pozostałe pliki w `Raporty` nietknięte i nie dodane do Git.
- Pozostałe katalogi (`SportCamHUD-intel`, `-generic-test`, `…_STABLE`, `P10_5_MultiRect…`) używane wyłącznie do odczytu (źródło provisioningu, konfiguracja layoutu skopiowana, interpreter Python 3.14.7 z STABLE).
- Layout/ustawienia: każdy przebieg używał izolowanego `TELEM_CONFIG_DIR` (kopia layoutu z P10_5) oraz izolowanych `APPDATA`/`LOCALAPPDATA` – rzeczywiste ustawienia użytkownika nie były modyfikowane.

## 2. Provisioning i SHA-256
`tools/provision_runtime.py --from … --vendors common,intel,generic,app --no-download` – pliki kopiowane wyłącznie po zgodności rozmiaru i SHA-256 z manifestem; końcowe `--check`: **OK**.
Uwaga: `avdevice-63.dll` i `avfilter-12.dll` (Intel) nie istnieją w żadnym źródle; `--check` nie traktuje ich jako błąd, żaden test ich nie wymagał.

| Plik | SHA-256 |
|---|---|
| `runtime/intel/bin/telem_intel_native.dll` | `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106` |
| `runtime/generic/bin/telem_d3d11_generic.dll` (104 960 B, brak w gałęzi – skopiowany z `SportCamHUD-generic-test`, hash identyczny w 3 instalacjach, zgodny z rebuildem opisanym w RAPORT_CORETEMP…) | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` |
| `avcodec-63.dll` | `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` |
| `avformat-63.dll` | `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` |
| `avutil-61.dll` | `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` |
| `swresample-7.dll` | `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` |
| `swscale-10.dll` | `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964` |

Wybór DLL Generic: **nie użyto** eksperymentalnych buildów 3,9 MB (GPU HUD RC2 / `test_dll`) – zgodnie z zakazem integracji Generic GPU HUD. Dodatkowo skopiowano brakujący (nieśledzony) zasób `wzor\rower_ico.png` (ikona przechyłu HUD).

## 3. Znalezione defekty harnessu (naprawione, opublikowane `38fa7b5`)
Zgodnie z poleceniem sprawdzono, czy harness przekazuje profil i limit klatek do eksportera Intel Native:
1. **Limit klatek:** eksporter Intel Native (i AMD Native) czyta limit wyłącznie ze zmiennej `TELEM_MAX_FRAMES`; `options["max_frames"]` z harnessu jest przez nie ignorowany. Harness nie ustawiał zmiennej → `--frames N` nie działało dla Intel Native. Poprawka: harness (`tools/generic_d3d11_real_export.py`) i probe cięć (`tools/cut_export_probe.py`) ustawiają `TELEM_MAX_FRAMES` (także dla eksportu ponownego `--restart-frames`).
2. **Profil CPU:** ścieżka CPU czyta `cpu_profile` (domyślnie „quality”), harness ustawiał tylko `encoder_profile` → `--encoder cpu --profile fast` uruchamiał Quality. Poprawka: ustawiany `cpu_profile` i kombinacja GUI. Po poprawce log: `x265 preset=ultrafast` (fast), `preset=faster` (balanced).
3. **Profil Intel Native – potwierdzone, że dociera:** log `INTEL_ENCODER_PROFILE: profile=fast/balanced/quality target_usage=7/4/1`, `INTEL VBR ACCEPTED rc=2 tu=… target=40000 max=50000`. Limit klatek – 120 i 1000 klatek faktycznie wyeksportowane.
Zmiany nie dotykają backendów AMD/NVIDIA ani kodu aplikacji (tylko `tools/`).

## 4. Wyniki macierzy sprzętowej
Materiał: `GX010418.MP4` (3840×2160, HEVC Main10, HLG `arib-std-b67`, 29,97 fps, rotacja −180°) + `2026-11-02_14-55-08.fit` (para z poprzednich raportów Intel; **para niekanoniczna względem BENCHMARKS.md** – plik `GX020079` z BENCHMARKS.md nie jest dostępny na tym stanowisku). Wszystkie przebiegi: kod wyjścia 0, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `fallback_reason=none`, podgląd włączony, layout z P10_5.

| # | Backend | Profil | Rozdz. | Klatki | rc | Wynik wideo (ffprobe) | Pełny decode | Czas całk. | FPS potoku / efektywny | Moc śr. (RAPL) |
|---|---|---|---|---:|---|---|---|---:|---|---|
| 1 | Generic QSV (`hevc_qsv`, Iris Xe) | Balanced | 4K | 120 | 0 | 3840×2160, Main10, HLG, 120 pkt, 43 Mb/s | 0 | 17,4 s | 25,0 / 11,3 (sesja 6,9) | 15,0 W |
| 2 | Generic QSV | Balanced | 4K | 1000 | 0 | j.w., 1000 pkt, 41,5 Mb/s | 0 | 50,6 s | 23,8 / 21,1 (sesja 19,8) | 15,0 W, 0,210 Wh |
| 3 | Intel Native QSV | Balanced (TU 4) | 4K | 120 | 0 | j.w., 120 pkt, 42,8 Mb/s | 0 | 15,6 s | 9,9 (sesja 8,7)¹ | 15,0 W |
| 4 | Intel Native QSV | Balanced (TU 4) | 4K | 1000 | 0 | j.w., 1000 pkt, 41,3 Mb/s | 0 | 41,0 s | 26,5 (sesja 25,6) | 15,0 W, 0,166 Wh |
| 5 | Generic QSV | Balanced | 1080p | 120 | 0 | 1920×1080, Main10, HLG, 120 pkt, 42,8 Mb/s | 0 | 10,0 s | 44,6 / 17,4 (sesja 12,0) | 15,1 W |
| 6 | Intel Native QSV | Fast (TU 7) | 4K | 120 | 0 | 120 pkt, 42,4 Mb/s | 0 | 10,1 s | 16,9 (sesja 14,3) | 15,0 W |
| 7 | Intel Native QSV | Quality (TU 1) | 4K | 120 | 0 | 120 pkt, 42,7 Mb/s | 0 | 18,0 s | 8,5 (sesja 7,5) | 15,1 W |
| 8 | CPU HEVC (libx265 ultrafast, CRF 24) | Fast | 4K | 120 | 0 | 120 pkt, 16,0 Mb/s | 0 | 44,2 s | 3,7 / 2,8 (sesja 2,7) | brak odczytu CPU² |

¹ Krótkie próby 120 klatek są zdominowane przez start/rozgrzewkę; do porównania FPS używać prób 1000 klatek (Generic 21,1 vs Intel Native 26,5 FPS „średnia wydajność potoku”). Nie optymalizowano.
² Core Temp / HWiNFO / LibreHardwareMonitor niedostępne – CPU Package Power pominięty (brak estymacji, zgodnie z AGENTS.md §9). Moc GPU/SoC z Intel Level Zero RAPL (wartości stałe ~15 W – możliwy limit zasilania SoC).

Dodatkowe fakty: pierwszy przebieg Generic (nowy profil użytkownika, zimny cache map) – wczytanie 71 s; kolejne 2,7–5,7 s. SHA-256 MP4 przebiegu 1 (`a55c97a5e3b99b59d66642859df5d18ff0387697ceccdb01dcda3d3a212f5387`) **jest identyczny co do bitu** z wzorcem P10.21/P10.31/P10.37; powtórzenia (Generic i Intel) dają identyczne hashe (determinizm). VRAM: Iris Xe używa pamięci współdzielonej (8,5 GB shared, 128 MB dedykowane) – osobnego odczytu VRAM nie ma (NOT AVAILABLE).

## 5. Kontrola poprawności

| Kryterium | Wynik | Dowód |
|---|---|---|
| Generic dostępny w GUI bez flag | PASS | `cmb_encoder`: auto / intel / cpu / generic, bez `TELEM_GENERIC_D3D11_DIAGNOSTIC` |
| Adapter Intel Iris Xe + enkoder QSV | PASS | `actual_adapter=Intel(R) Iris(R) Xe Graphics`, `actual_encoder=hevc_qsv`, `actual_backend=generic_d3d11`; Intel Native: `actual_encoder=intel`, HW decode aktywny, 0 kopii CPU decode→VP |
| Brak niejawnego fallbacku | PASS | `fallback_reason=none` we wszystkich przebiegach, 0 okien błędów GUI, fallback CPU zablokowany |
| Wszystkie profile (Fast/Balanced/Quality) | PASS dla Intel Native (TU 7/4/1); Balanced dla Generic; Fast dla CPU | logi, pkt 3 |
| Rozdzielczość / orientacja / HLG | PASS | 3840×2160 i 1920×1080, yuv420p10le, `arib-std-b67`, `bt2020`, rotacja −180° zachowana, klatki prawidłowo „do góry” |
| VBR | PASS (Intel Native) | `rc=2 target=40000 max=50000`, śr. bitrate 41–43 Mb/s. **Zmienny QP – NOT TESTED** (brak taniej analizy) |
| Podgląd podczas eksportu | PASS | Generic: 8–67 klatek podglądu, 0 błędów callbacków; Intel Native: `INTEL PREVIEW PROFILE` – submit 5–52 klatek. Wizualna kontrola okna GUI na żywo nie wykonana (brak zrzutu okna) |
| HUD, wykresy, jednostki, mapa, kompas | PASS (kontrola wzrokowa klatki 20 s, 4K/1000 kl., Intel i Generic) | widoczne: mapa satelitarna + trasa, wykresy Cadence/HR, prędkościomierz km/h, dystans, bateria, kompas, lean, wysokość, temperatura, jednostki. Drobna różnica: inny kadr/zoom mapy w Intel (zoom 14) vs Generic – bez wpływu |
| Cięcie filmu | PASS | cięcie 1,0–2,0 s: 120/120 klatek, widok HUD 5619 klatek = 5649−30, zegar HUD przeskakuje 15:55:12→15:55:13 na granicy cięcia na obu backendach |
| Synchronizacja obraz/HUD/audio | PASS | audio AAC 48 kHz w tym samym MP4, A/V delta: 0,0 s (cięcie), −14,7 ms (bez cięcia, 4,004 vs 3,989 s) |
| Kolejka | PASS | „Dodaj do kolejki” nie startuje eksportu; zamrożona migawka cięć niezależna od późniejszej edycji GUI; statusy `['cancelled','done']` |
| Anulowanie i ponowienie | PASS Generic (probe: kolejka, anulowanie po ~20 kl., ponowny eksport w tej samej aplikacji i kolejce, 120 kl., A/V OK); PASS Intel Native (harness: anulowanie na klatce 43, worker zakończony, ponowny eksport 60 kl. poprawnie ograniczony do 60) | Anulowanie zostawia plik `*.part.mp4` (zamierzone: `[PARTIAL KEPT]`) |
| LIVE MUX | PASS | Intel: `audio_live_mux=True`, `mux_process_count=1`, `post_render_full_mux_seconds=0`; Generic: audio w wyniku, bez osobnego pliku audio |
| Czas do pierwszej klatki | Intel Native 3,2–4,6 s (`first_frame_latency_s`); Generic start 3,7–5,2 s; pierwszy podgląd Generic 6,9–12,5 s | |
| FPS / moc / VRAM | FPS i moc – tabela pkt 4; VRAM NOT AVAILABLE | |
| ffprobe i pełny decode | PASS | wszystkie 8 + dodatkowe pliki: `ffmpeg -v error -xerror -f null` rc=0, stderr puste; liczba pakietów = żądana |
| Osierocone procesy / TEMP | PASS | po każdym przebiegu 0 procesów python/ffmpeg/ffprobe/mpv; `%TEMP%\SportCamHUD_*` 39 → 39 (bez nowych) |
| Audio nie wydzielone do osobnego pliku | PASS | brak plików audio |
| **Intel Suite 11** (`tools/verify_intel_sync.py`) | **PASS – 11/11 suites** | w tym Suite 11: SHA-256 `generic_d3d11_exporter.py` zgodny (QSV nienaruszony) i kontrakt AUTO RECTS w `ProjectMixin` |

Macierz nie była powtarzana: wszystkie próby przeszły za pierwszym razem (dodatkowe przebiegi dotyczyły wyłącznie cięć/kolejki/anulowania).

## 6. Wydajność – podsumowanie (nie optymalizowano)
- 4K HLG 1000 klatek: **Intel Native 26,5 FPS** (40,5 s, 0,166 Wh) vs **Generic QSV 21,1 FPS** (51,6 s, 0,210 Wh) przy ~15 W RAPL. Oba poniżej czasu rzeczywistego 4K (29,97 fps).
- Profile Intel Native (120 kl., 4K): Fast 16,9 → Balanced 9,9 → Quality 8,5 FPS (krótkie próby, rozgrzewka).
- CPU HEVC Fast 4K: 2,8 FPS (≈10× wolniej niż QSV).
- Generic QSV 1080p: 17,4 FPS sesji, 44,6 FPS potoku.

## 7. Ograniczenia i ryzyka
- Para wideo/FIT niekanoniczna względem `BENCHMARKS.md` (brak GX020079 na stanowisku).
- Brak `telem_d3d11_generic.dll` w gałęzi (tylko `.prev`) – DLL pochodzi z zewnętrznych instalacji, SHA zgodny w trzech; należy ją dystrybuować osobno lub dodać do manifestu.
- `cut_export_probe.py --cancel-after-frames` zakłada proces Generic (`render_process_holder`), więc dla Intel Native kończy się asercją – to ograniczenie narzędzia, nie produktu; Intel cancel/retry zweryfikowano przez harness (`--cancel-at-frame/--restart-frames`).
- Nie wykonano: analizy zmiennego QP, zrzutu okna GUI na żywo z podglądem eksportu, testów AV1/H.264 Intel, pełnego pytest, ręcznego odtwarzania w odtwarzaczu.
- Schemat zasilania „Wysoka wydajność” (nie Zrównoważony) – FPS nie porównywać 1:1 z P10.37. Brak odczytu mocy CPU.
- Intel Native: anulowanie pozostawia `*.part.mp4` (świadoma polityka).
- Ryzyko regresji: poprawki dotyczą wyłącznie narzędzi testowych w `tools/`; kod aplikacji i backendy AMD/NVIDIA niezmienione.

## 8. Rekomendacja
**PASS** dla wydania Intel Iris Xe na `integration/p10-42-unified` (kod aplikacji niezmieniony względem `872b059`; poprawki harnessu w `38fa7b5`). Nie znaleziono rzeczywistych błędów blokujących. Warunki: wymienione w pkt 7 (niekanoniczna para, zewnętrzna DLL Generic, niezmierzony zmienny QP). Nie scalono do `main`.

## 9. Pliki zmienione
- `tools/generic_d3d11_real_export.py`, `tools/cut_export_probe.py` (commit `38fa7b538dfb298072a117e58619fcc1b089f74f`, wypchnięty na `integration/p10-42-unified`).
- Nieśledzone, lokalne: `runtime/…` (provisioning), `wzor/rower_ico.png`.
- Dowody (logi, MP4, JSON) w katalogu tymczasowym sesji: `scratchpad\P10_47\*` (nie w repozytorium).
