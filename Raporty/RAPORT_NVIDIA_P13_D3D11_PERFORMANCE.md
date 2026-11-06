# RAPORT — NVIDIA P1.3: wydajność D3D11 na RTX 5070 Ti i rozdział bibliotek NVENC

Data: 2026-10-30 · GPU: RTX 5070 Ti 16 GB (cc 12.0), sterownik 610.88 · CPU Ryzen 9 5950X · Python 3.10.11
Materiał: `K:\GoPro\2026-10-06\GX010345.MP4` + `2026-10-06_06-22-46.fit` (4K HEVC Main10 HLG, 29,97 fps, display matrix −180°, 56092 klatek).
Wszystkie pomiary: prawdziwy eksport przez przycisk Render w GUI (harness `Raporty/NVIDIA_P13/bench.py`), HUD Full, profil Szybki, podgląd OFF, 900 klatek, przeplatane A/B, 3 powtórzenia.
Dowody i surowe wyniki: `Raporty/NVIDIA_P13/` (pliki MP4/BGRA usunięte po analizie — odtwarzalne skryptami).

## 1. Podsumowanie
- **Przyczyna niskiego FPS D3D11 nie leży w NVENC, dekoderze ani kopiowaniach**, tylko w rysowaniu mapy: `MapIndicator` obrysowywał w każdej klatce **całą trasę** (1841 punktów) w Direct2D; `ID2D1DeviceContext::Flush()` trwał ~36–45 ms z ~42 ms klatki. Koszt zależy od położenia na trasie (od klatki 3000: 19 FPS; od 20000: 205 FPS) — stąd Twoje 91,6 FPS jako średnia.
- **Poprawka tylko w nowej DLL** `telem_nvenc_native.dll`: rysowana jest wyłącznie część trasy widoczna w oknie mapy. Wynik: **D3D11 ~220 FPS** (było 19,6 w najgorszym fragmencie), czyli szybciej niż CUDA (~172 FPS), przy identycznych statystykach QP.
- **Nowa DLL jest wybierana automatycznie po architekturze GPU**; `telem_nvenc_p400.dll` (Pascal) nie została zmieniona (SHA-256 identyczny przed i po).

## 2. Uczciwy benchmark: CUDA vs D3D11 (900 klatek od klatki 3000, 3 powtórzenia, przeplatane)
| bitrate | konfiguracja | steady FPS (średnia, min–max) | start [s] | finalizacja [s] | całość [s] | realny Mb/s (z audio) |
|---|---|---|---|---|---|---|
| 40M | CUDA (hevc_nvenc, ffmpeg) | 172,4 (167,9–174,6) | 9,94 | 1,22 | 16,7 | 40,6 |
| 40M | D3D11, **stara** DLL (p400) | **19,6** (19,4–20,0) | 1,02 | 0,39 | 47,7 | 41,7 |
| 40M | D3D11, **nowa** DLL | **220,2** (217,3–223,6) | 1,04 | 1,22 | 6,6 | 41,7 |
| 5M | CUDA | 172,7 (170,8–175,1) | 10,0 | 0,46 | 16,0 | **9,25** |
| 5M | D3D11 stara | 20,8 (20,4–21,1) | 1,05 | – | 45,2 | 5,66 |
| 5M | D3D11 nowa | 229,7 (226,8–231,6) | 1,03 | – | 5,7 | 5,66 |

Zależność od położenia (40M, 1 przebieg): 

| początek [klatka] | CUDA | D3D11 stara | D3D11 nowa |
|---|---|---|---|
| 3000 | 170,7 | 19,3 | 222,3 |
| 20000 | 172,8 | 205,4 | 215,6 |
| 40000 | 160,8 | 189,3 | 203,4 |

Uwagi: FPS CUDA 172 jest wyższy niż Twoje 122,7 (inne okno czasowe/obciążenie); start CUDA ~10 s (uruchomienie ffmpeg). Przy 5M CUDA **nie dotrzymuje bitrate'u** (9,25 Mb/s) — patrz sekcja 3.

## 3. Rzeczywiste parametry NVENC
| parametr | NVIDIA CUDA (ffmpeg `hevc_nvenc`) | NVIDIA Native D3D11 (DLL) |
|---|---|---|
| preset / tuning | `-preset p1 -tune hq` | P1, `NV_ENC_TUNING_INFO_HIGH_QUALITY` |
| profil / format | `-profile:v main10`, `-highbitdepth 1` | HEVC Main10, 10 bit, VUI BT.2020 / ARIB STD-B67, full range |
| rate control | `-rc vbr -cq 24 -b:v X -maxrate X -bufsize 2X` | VBR: avg = X, max = 1,25·X, VBV = X |
| B-klatki | brak w strumieniu (sprawdzone: P=896, I=4 / 900) | `frameIntervalP=1`, brak (P=896, I=4) |
| GOP | domyślny (4 klatki I / 900 ≈ co 250) | `gopLength=250` (4 I / 900) |
| multipass / AQ / lookahead | domyślne p1+hq: wyłączone (wniosek ze strumienia) | wyłączone (kod DLL, P≤3: multiPass=0, lookahead=0, AQ=0 dla P1) |
| RC adaptacja | `-cq 24` ogranicza jakość: przy X=5M realnie ~9,0 Mb/s (CUDA łamie limit) | ściśle ~X (5,66 / 41,7 Mb/s łącznie z audio ~0,25) |
Dwa interfejsy **nie** ustawiają identycznych parametrów: różnią się trybem rate control (`-cq 24` w CUDA vs czysty VBR w D3D11) i dlatego przy 5M CUDA zużywa ~1,6× więcej bitów niż D3D11 (QP D3D11 = 37,7 średnio). Zmiany tego nie wprowadzano (poza zakresem; wymaga osobnej decyzji o jakości).

## 4. Pipeline D3D11 — przejścia, kopiowania, synchronizacja (analiza kodu + pomiar)
MP4 → Media Foundation (dekoder sprzętowy, tekstura D3D11) → D2D HUD do osobnej tekstury ring slotu → `VideoProcessorBlt` (wideo + HUD → NV12/P010, tekstura ring) → NVENC (`nvEncRegisterResource` raz na slot przy starcie; `Map/EncodePicture/Unmap` na klatkę) → `LockBitstream` → `WriteFile` do potoku ffmpeg (mux + audio live).
- **CPU→GPU:** tylko geometria/atlasy HUD przez D2D (wektory), kafle mapy zdekodowane jednorazowo do D2D bitmap. **GPU→CPU:** wyłącznie bitstream (`LockBitstream`) i, gdy podgląd włączony, odczyt 960×540 co 0,5 s (staging, `DO_NOT_WAIT`). **GPU→GPU:** dekoder→VP→NVENC bez readbacku (zero-copy).
- **Zasoby NVENC:** rejestrowane raz (`StartNvencSession`), ring tekstur i 64 bufory bitstreamu wielokrotnego użytku; `Map/Unmap` na klatkę to standardowy wzorzec NVENC (0,25 ms/klatkę łącznie z `EncodePicture`).
- **Synchronizacja:** `enableEncodeAsync=0` (tryb synchroniczny), nieblokujący drain bitstreamu (`doNotWait=1`) + limit głębokości 4 w trybie Fast; strażnik ponownego użycia slotu nie zadziałał w żadnym przebiegu (0× `[GUARD TRIGGER]`). `ctx.Flush()` po D2D (0,13 ms) jest wymagany poprawnością (fence).
- **Rozkład kosztu CPU na klatkę (nowa DLL, 900 klatek od 20000, z włączonym profilowaniem; czasy etapów zagnieżdżone, nie sumować):**

| etap | ms/klatkę |
|---|---|
| `RenderHud` (D2D, razem) | 5,08 (w tym `d2d.Flush` 1,66; wskaźnik `fit_solar_text` 1,51; `track_map` 0,99; `fit_temperature_text` 0,45; reszta < 0,2) |
| `EncodeFrame` (Map+Encode+Unmap+drain) | 0,30 (`submit` 0,25, `bitstream` 0,05) |
| `Composite` (VP blt) | 0,003 |
| dekoder (acquire) | 0,11 |
| ring guard / zapytania | 0,009 |
Przed poprawką (od klatki 3000): `d2d.Flush` **36,3 ms**, `RenderHud` 41,5 ms, `EncodeFrame` 0,4 ms. Po wyłączeniu rysowania trasy `Flush` spadał do 0,6 ms — to dowód przyczyny. Kafle mapy nie mają znaczenia (wyłączone: bez zmiany).
- **GPU (nvidia-smi / psutil, średnie okno aktywne, 40M, od 3000):** CUDA: GPU 5,1 %, NVENC 4,2 %, NVDEC 5,6 %, CPU 11,8 %, VRAM max 5,7 GB; D3D11 stara: GPU 11 %, NVENC 4 %, NVDEC 4 %, CPU 6,2 %, VRAM max 5,0 GB; D3D11 nowa: GPU 3,9 %, NVENC 7,4 % (max 49 %), NVDEC 8,6 % (max 57 %), CPU 7,6 %, VRAM max 5,0 GB. Liczniki silników Windows (3D/Copy) z typeperf okazały się niewiarygodne (wartości ujemne w jednym przebiegu) — nie podaję ich jako wyniku. Pipeline jest ograniczony jednym wątkiem CPU (D2D), nie GPU.
- **Asynchroniczność:** NVENC async dałby co najwyżej ~0,3 ms/klatkę (6 %) — nieuzasadnione ryzykiem; nie wdrożono. Najbliższy kolejny zysk to wskaźnik `fit_solar_text` (linijka z wieloma kreskami, 1,5 ms ≈ 25–30 % klatki) — **ranking potencjału (nie wdrożone)**: solar ruler ~1,5 ms, `d2d.Flush` resztkowy ~1,7 ms, mapa ~1,0 ms, temperatura ~0,45 ms; ewentualne cache'owanie statycznych elementów to osobny, mały etap z własnym testem pikseli.

## 5. Zmiana (tylko `native/d3d11_nvenc_modern`)
- `indicators/map_indicator.{h,cpp}`: `PitchSourceRadius()` (odwrotna homografia rogów okna mapy → promień widocznego obszaru źródłowego), `UpdateRouteCullGeometry()` (geometria trasy ograniczona do okna z marginesem, przebudowa tylko po wyjściu poza okno; zwykle 1 przebudowa na ~900 klatek). Styl pędzla: okrągłe złącza i zakończenia, brak kresek → ten sam obrys w widocznym obszarze. `TELEM_NV_MAP_ROUTE_CULL=0` wyłącza (A/B).
- `d3d11_nvenc_pipeline.cpp`: opt-in diagnostyka (zero skutku bez zmiennych): `TELEM_NV_PROFILE`, `TELEM_NV_HUD_HASH`, `TELEM_NV_HUD_DUMP_*`.
- Brak zmian: rozdzielczość HUD, częstotliwość aktualizacji, antyaliasing, preset/parametry NVENC, mux/audio.

## 6. Golden HUD, jakość, zgodność pikseli
- **Golden HUD (`tests/golden_hud/test_golden_hud_parity.py`) przechodzi** z nową DLL (wybraną automatycznie).
- **Porównanie piksel-po-pikselu tekstury HUD (nowa DLL: obcinanie ON vs OFF), 4 segmenty × 6 klatek:** segmenty od klatek 3000 i 20000: **0 różnych pikseli**. Segmenty od 40000 i 52000: **6 i 9 pikseli** (z 8,3 mln) różni się o ≤ 9/255 w stałych miejscach przy prawej krawędzi (poza mapą; przy dwóch uruchomieniach bez obcinania tekstury są identyczne, więc różnica pochodzi z obcinania — wewnętrzny stan D2D, niewidoczny). Mapa: identyczna we wszystkich 24 porównaniach.
- **Plik wynikowy vs stara DLL:** identyczne statystyki kodowania (mean QP 19,53 / 37,67, histogram, liczba I/P identyczna); sama kompilacja nowej DLL z bieżących źródeł różni się od starej binarki p400 w ~53 dB PSNR (prawdopodobnie: źródła nowsze od binarki p400 o ~15 min i inny kompilator) — poniżej progu widoczności.
- Kolor: Main10, BT.2020, ARIB STD-B67, full range zachowane. Przezroczystość: tryb „straight-widgets+widget-atlas” bez zmian.

## 7. Nowa biblioteka i wybór backendu
- Źródła: `native/d3d11_nvenc_modern/` (kopia `d3d11_nvenc_pipeline` + zmiany powyżej, `README.md` z budową). Artefakt: `runtime/nvidia/bin/telem_nvenc_native.dll`, **SHA-256 `45304ba38c434326c5ab9f0c7100fa3fb67e0ab9e563a5440706e97fdde6c3a7`**, 1 642 220 B, g++ (WinLibs MinGW-w64) `-static`. Eksport C ABI identyczny (te same funkcje `telem_nvenc_*`; test: załadowanie przez `load_native_pipeline`, eksport rzeczywisty).
- **Pascal bez zmian:** `telem_nvenc_p400.dll` SHA-256 `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` — przed (`Raporty/NVIDIA_P13/p400_dll_sha256_before.txt`) i po pracach identyczny; nie przebudowywano ani nie nadpisywano.
- **Selektor** (`src/runtime_paths.py`): `detect_nvidia_gpus()` (nvidia-smi `compute_cap`, uzupełnienie przez `nvcuda.dll`), `classify_nvidia_architecture()` (cc ≤ 6.x → Pascal i starsze; ≥ 7.0 → nowoczesna; brak cc: tylko rozpoznane rodziny po nazwie, **nieznana karta = „unknown”, nie „nowoczesna”**), `resolve_nvidia_native_dll_selection()`; `get_nvidia_native_dll()` rzuca `NvidiaDllSelectionError` z czytelnym komunikatem dla: brak DLL właściwej generacji, nieznanej architektury, wielu różnych generacji, braku karty — **bez cichego użycia DLL innej generacji**. Jawne `TELEM_NVENC_DLL_OVERRIDE` / `TELEM_NVENC_VARIANT` nadal działają (decyzja użytkownika). Wynik na tej maszynie: RTX 5070 Ti (cc 12.0) → `telem_nvenc_native.dll`, potwierdzone w logu eksportu (`native_dll=…telem_nvenc_native.dll`, sha256 `45304b…`).
- `is_nvidia_native_available()` i test-mode w `application.py` obsługują błąd selektora; manifest `runtime/runtime_manifest.json` uzupełniony o SHA/rozmiar obu DLL.

## 8. Regresje
- RTX 5070 Ti D3D11 start / eksport / finalizacja: OK (18+9 przebiegów w macierzach, 0 błędów, `output_validation: valid`).
- NVIDIA CUDA: działa (te same macierze), parametry ffmpeg bez zmian.
- Main10 HLG: wszystkie wyjścia HEVC Main10, `arib-std-b67`, `bt2020`.
- Rotacja: 180° (display matrix −180°) → HUD i obraz proste; 0° (fragment bez display matrix) → HUD prosty; brak podwójnego obrotu.
- Zgubione klatki: 900/900 (macierz), 150/150 (0°); PTS ciągłe; audio AAC: czas audio vs wideo 30,037 s vs 30,030 s (jedna ramka AAC); ścieżka audio live mux w jednym ffmpeg nie była zmieniana.
- Testy: 65 zaliczone, 1 pominięty, **2 niezaliczone, niezwiązane**: `test_nvidia_map_region_bounds` (geometria regionów, `command_builder.py`, nietknięte; wcześniej niezaliczone) oraz `test_portable_runtime_manifest` (po uzupełnieniu wpisów NVIDIA pozostaje rozmiar `telem_intel_native.dll` — wcześniejsza, niezacommitowana zmiana Intel). Nowe: 23 testy selektora.
- AMF / Intel QSV: nie zmieniane.

## 9. RAM / VRAM
VRAM (nvidia-smi, max): D3D11 stara/nowa ~5,0 GB (pipeline wewnętrznie 1,68–1,72 GB), CUDA ~5,7 GB. RAM: bez zmian (te same bufory; geometria trasy ≤ jeden `ID2D1PathGeometry` + wektor 1841 punktów).

## 10. Pascal — status
- Stara DLL: SHA-256 identyczny (test `test_pascal_dll_binary_is_unchanged`).
- Selektor wskazuje starą DLL dla cc ≤ 6.x i dla nazw rozpoznanych jako Pascal (testy jednostkowe z atrapami GPU, 23 zaliczone).
- **HARDWARE NOT TESTED: brak sprzętu Pascal — nie deklaruję walidacji Pascala na podstawie testów RTX.** `tests/test_nvidia_p400_native_integration.py` wymaga sprzętu P400 i katalogu `C:\_DEV\SportCamHUD` — nie uruchamiane.

## 11. Git
Gałąź `nvidia/p13-d3d11-modern-dll` (z `fix/nvidia-d3d11-cpu-preview`). Wszystkie wcześniejsze niezacommitowane zmiany zachowane. Commity (SHA w sekcji końcowej): (1) źródła nowej DLL + artefakt + manifest, (2) selektor + testy (`nvidia_config.py` tylko moje 3 hunki), (3) raport i skrypty. Bez push.

## 12. NOT TESTED / ograniczenia
- Pascal (sprzęt); Turing/Ampere/Ada (brak sprzętu; selektor testowany logicznie).
- Pełny eksport 31 min (celowo); pomiary 900 klatek na 3 pozycjach trasy — średnia dla całego klipu może się różnić.
- Kompilator: g++; kompilacja clang++ (libstdc++) segfault w pętli klatek — nie badano.
- Różnica ≤ 9/255 w 6–9 pikselach (sekcja 6); pełne 56092 klatki nie porównywane pikselowo.
- Liczniki silników GPU Windows (3D/Copy) niewiarygodne w tym pomiarze; użyto nvidia-smi.
- Parametry CUDA (multipass/AQ/lookahead) wywnioskowane ze strumienia i domyślnych p1/hq, bez zrzutu konfiguracji NVENC.
- `tests/test_nvidia_map_region_bounds` i manifest-Intel: wcześniejsze, niezwiązane.
