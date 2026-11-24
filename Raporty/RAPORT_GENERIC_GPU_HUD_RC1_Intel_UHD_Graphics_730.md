# Raport walidacji Generic GPU HUD RC1 — Intel(R) UHD Graphics 730

**Data testu:** 2026-11-18  
**Wersja pakietu:** `Generic-GPU-HUD-RC1-2026-11-17` (SportCamHUD 1.15, `git_head: e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802`)  
**Status końcowy:** **PASS**  
**Rekomendowany renderer na tym GPU:** **Pillow** (dla maksymalnej przepustowości ciągłego potoku w 4K HEVC Main10; GPU HUD pozostawić domyślnie **OFF**)

---

## 1. Weryfikacja pakietu i integralności

- **Katalog roboczy:** `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1`
- **Środowisko Python:** CPython `3.14.7` x64 (`.venv`), zainstalowane zależności dokładnie z `requirements-rc1.txt` (`PySide6==6.11.1`, `numpy==2.5.1`, `Pillow==12.3.0`, `opencv-python==5.0.0.93`, `fitparse==1.2.0`, `orjson==3.11.9`, `python-mpv==1.0.8`, `pyopencl==2026.1.2`, `requests==2.34.2`, `psutil==7.2.2`, `pytest==9.1.1`).
- **SHA-256 DLL RC1 (`build\generic_gpu_hud_rc1\telem_d3d11_generic.dll`):**  
  `1275ee5b2339b610531792f9590b3208d0284cc11a427847501dd9013b0b3fd1` — **ZGODNY** z oczekiwanym.
- **Wynik `python tools/verify_generic_gpu_hud_rc1.py`:** `PASS`
  - `files_verified`: `594`
  - `generic_abi`: `2`
  - `abi`: `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`
  - `gpu_hud_supported`: `true`, `gpu_hud_default_enabled`: `false`
  - `imports`: `PASS`, `parser`: `PASS`
- Kod aplikacji i biblioteki DLL nie zostały zmodyfikowane.

---

## 2. Konfiguracja sprzętowa i preflight (`CheckOnly`)

| Parametr | Wartość |
|---|---|
| CPU | 12th Gen Intel(R) Core(TM) i5-12400 (6 rdzeni / 12 wątków, 2.50 GHz bazowe) |
| RAM | 31.7 GB |
| System | Windows 11 Pro 64-bit (Build 26300) |
| GPU (AdapterIndex 1) | **Intel(R) UHD Graphics 730** (`PCI\VEN_8086&DEV_4692`, LUID `00000000:0000d230`) |
| Wersja sterownika | `32.0.101.7092` (2026-09-03) |
| Pamięć GPU (DXGI) | 128 MiB dedykowanej + 15.85 GiB współdzielonej (`vram_budget = 15,460 MiB`) |
| D3D11 / Feature Level | `True` / `11_1` (`0xB100`) |
| Direct2D 1.0 / 1.1 / GPU HUD | `d2d10=True`, `d2d11=True`, `compositor=True`, `gpu_hud=True`, `gpu_hud_caps=511`, `tier=full_gpu_hud` |
| Sprzętowy HEVC Main10 (4K) | Dekoder D3D11VA `dec_hevc_main10_4k=1`, VideoProcessor `vp_p010_in/out=1`, Enkoder `hevc_qsv` P010 Main10 (`sps_profile_idc=2`, 10-bit) — **DOSTĘPNY** |
| Wybrany enkoder | `hevc_qsv` (Generic D3D11, zero-copy decode & encode, zakaz CPU/MF fallbacku) |
| Preflight (`-CheckOnly`) | `READY` (`exit=0`) |

---

## 3. Materiał testowy i warunki A/B

Oba eksporty (A = Pillow, B = Direct2D) wykonano przez niezmodyfikowany harness `tools/validate_generic_gpu_hud_vendor.ps1` z identycznymi parametrami:

- **Wideo:** `D:\GoPro\Testy\TeleM\Video\GX020079.MP4`  
  SHA-256: `C6E6FB36984393043CAE766C36AA4E82A409D6A11C037902C8478BB3961B9E3B`  
  Format: 4K (`3840x2160`), HEVC Main 10 (`yuv420p10le`), HLG (`bt2020nc / bt2020 / arib-std-b67`), `full_range`, `29.97 fps` (`30000/1001`), rotacja `-180°`, audio AAC LC 48 kHz stereo.
- **FIT:** `D:\GoPro\Testy\TeleM\Video\Morning_Ride.fit`  
  SHA-256: `C90B0ACC8DB54E50C9BCCFE4EBD39C3885DB53800607ABBB2F5EBAF99FD0513C`  
  Potwierdzona para kanoniczna: 10.17 km trasy, 1704 rekordy, 1677 punktów GPS, HR, kadencja, moc, prędkość, wysokość, temperatura, bateria Garmin i GoPro.
- **Layout:** `C:\Users\adminik\AppData\Local\SportCamHUD\session\active_layout.json`  
  SHA-256 pliku: `9262524E1128DDECA35AAA788232C853151008DADF5CC1F0E4194FE5C284520C`  
  `effective_layout_sha256`: `fd1d3cbfc2b452d49b0ca4fcf7bcb044e58e031f28feefd4eace582e938cfe02` (identyczny w A i B).  
  **17 włączonych / 16 aktywnych wskaźników:** mapa satelitarna `track_map` (`pitch=30.0`, `track_up`, `square`, 49 kafelków zoom 15, 1677 pkt trasy), wykres `fit_heart_rate_text`, wykres `fit_cadence_text`, prędkościomierz `speed_text`, kompas `compass`, pochylenie `lean_indicator` (`PRZECHYŁ`), bateria Garmin `fit_garmin_battery_percent_text` (segment bar), bateria GoPro `fit_gopro_battery_text`, paski `fit_distance_text`, `fit_curVpower_text`, `alt_text`, `fit_temperature_text`, `time_display` oraz teksty `iso_text`, `exposure_text`, `temp_text` (`fit_solar_text` pominięty w obu z powodu braku kanału `solar` w `Morning_Ride.fit`).
- **Ustawienia eksportu:** `generic_d3d11`, `AdapterIndex=1`, `hevc_qsv`, `balanced`, VBR `40/50 Mbps` (`buffer=80 Mbits`), `3840x2160`, `MaxFrames=120`, `-NoDebugDump`, podgląd `960x540 @ 2 fps` (8 dostarczonych klatek w A i B), dysk docelowy `C:\`.
- **Cache między A i B (nie czyszczono):**
  - W **Test A (zimny cache map i sterownika QSV)**: przygotowanie map pobrało `50/74` kafelków Esri przed startem eksportu (`generation 8 READY`), probe QSV trwał `1988.8 ms`, otwarcie potoku `694.4 ms`.
  - W **Test B (rozgrzany cache map i sterownika QSV)**: wszystkie `74/74` kafelki w cache (`downloaded=0`), probe QSV trwał `1769.0 ms` (-11.1%), otwarcie potoku `674.4 ms`. Cache telemetrii (`telemetry.npz`) był izolowany per `userdata` (MISS → STORED w obu przebiegach).

---

## 4. Wyniki pomiarów A/B (Pillow vs Direct2D)

### 4.1 Przepustowość i czasy eksportu

| Metryka | Test A: CPU Pillow (`CPU_PILLOW_RGBA`) | Test B: GPU Direct2D (`GPU_D2D1`) | Różnica B vs A |
|---|---:|---:|---:|
| **FPS aktywnego potoku (`pipeline_fps` / `steady_fps`)** | **18.84 fps** | **16.66 fps** | **-11.57%** |
| FPS średni pętli kroku (`120 / sum(python_step_ms)`) | 18.69 fps | 16.26 fps | -13.00% |
| FPS całego natywnego eksportu (`120 / (t_first_enc + okno + finish)`) | 13.16 fps | 13.42 fps | +1.98% |
| **Efektywny FPS sesji (`session_fps = 120 / export_wall_s`)** | **9.49 fps** (`12.64 s`) | **9.95 fps** (`12.06 s`) | **+4.85%** |
| Czas otwarcia potoku (`t_open_total_ms`) | 694.44 ms | 674.42 ms | -2.88% |
| **Czas pierwszej zakodowanej klatki (`t_first_encoded_ms`)** | **2637.31 ms** | **1624.52 ms** | **-38.40%** |
| Czas finalizacji (`t_finish_ms`) | 167.08 ms | 172.39 ms | +3.18% |
| **Średni czas klatki (`python_step_ms.mean`)** | **53.52 ms** | **61.48 ms** | **+14.88%** |
| Mediana czasu klatki (`python_step_ms.p50`) | 52.53 ms | 59.96 ms | +14.16% |
| **p95 czasu klatki (`python_step_ms.p95`)** | **70.36 ms** | **84.15 ms** | **+19.59%** |
| Max czasu klatki (`python_step_ms.max`) | 177.94 ms | 253.27 ms | +42.33% |

> **Uwaga metodologiczna:** Nie należy mieszać `pipeline_fps` z `session_fps`. W krótkim 120-klatkowym przebiegu Direct2D nadrabia narzut startowy (`t_first_encoded_ms` krótszy o ~1.01 s dzięki brakowi puli workerów Pillow i rozgrzanemu cache), przez co `session_fps` jest o **+4.85%** wyższy. Natomiast w ustabilizowanym potoku (`pipeline_fps`), który decyduje o czasie długich eksportów, **CPU Pillow jest szybszy o +13.09%** (`18.84` vs `16.66 fps`, czyli Direct2D jest o **-11.57%** wolniejszy).

### 4.2 Czasy poszczególnych etapów (suma dla 120 klatek i średnia na klatkę)

| Etap (`generic_stats.json`) | Test A: Pillow (suma / na klatkę) | Test B: Direct2D (suma / na klatkę) | Różnica B vs A |
|---|---:|---:|---:|
| Dekodowanie (`sum_decode_ms`) | 349.98 ms (2.92 ms/f) | 211.71 ms (1.76 ms/f) | -39.51% |
| Bazowy transfer (`sum_upload_base_ms`) | 19.88 ms (0.17 ms/f) | 9.04 ms (0.08 ms/f) | -54.53% |
| **Renderowanie / upload HUD (`sum_hud_upload_ms`)** | **748.60 ms (6.24 ms/f)** | **642.65 ms (5.36 ms/f)** | **-14.15%** |
| Kompozycja (`sum_composite_ms`) | 49.85 ms (0.42 ms/f) | 26.69 ms (0.22 ms/f) | -46.45% |
| **Oczekiwanie / wysyłka do enkodera (`sum_encode_send_ms`)** | **5029.75 ms (41.91 ms/f)** | **6227.04 ms (51.89 ms/f)** | **+23.80%** |
| Odbiór pakietów z enkodera (`sum_encode_receive_ms`) | 127.22 ms (1.06 ms/f) | 137.41 ms (1.15 ms/f) | +8.01% |
| Zapis do LIVE MUX (`sum_write_ms`) | 214.33 ms (1.79 ms/f) | 256.52 ms (2.14 ms/f) | +19.68% |
| Setup GPU HUD (`gpu_hud.setup_ms`) | — | 529.13 ms | — |

**Analiza wąskiego gardła:** Na zintegrowanym GPU Intel UHD Graphics 730 (24 EU, współdzielone pasmo RAM i budżet mocy GT), przeniesienie rysowania 4K HUD do Direct2D odciąża CPU i skraca `sum_hud_upload_ms` (-14.2%) oraz eliminuje 3.80 GiB transferu CPU → GPU, ale podnosi obciążenie silnika 3D iGPU z **70.38%** do **84.94%**. Powoduje to rywalizację (contention) z sprzętowym enkoderem `hevc_qsv` (Main10 4K) i wydłuża `sum_encode_send_ms` z **41.91 ms/f** do **51.89 ms/f** (**+23.80%**), obniżając przepustowość aktywnego potoku o **-11.57%**.

### 4.3 Zasoby, pamięć, transfer danych i pobór mocy

| Metryka | Test A: CPU Pillow | Test B: GPU Direct2D | Różnica B vs A |
|---|---:|---:|---:|
| Liczba workerów Pillow | **2** (`cpu 6C/12T -> 3, RAM free -> 2`) | **0** (`Pillow pool skipped`) | -100% |
| **Dane HUD przesłane CPU → GPU (`hud_upload_bytes`)** | **3,981,312,000 B (3,796.88 MiB)** | **0 B** | **-100%** |
| Użycie CPU — okno kodowania (`psutil` / PDH Util) | 34.23% / 59.62% | 25.80% / 42.70% | **-24.63%** (-8.43 pp) |
| Użycie GPU 3D (UHD 730, okno kodowania) | 70.38% (max 97.84%) | 84.94% (max 98.44%) | +14.56 pp |
| Użycie GPU VideoDecode (UHD 730, okno kodowania) | 9.82% | 10.40% | +0.58 pp |
| Pamięć RAM (max RSS drzewa aplikacji) | 3,348.39 MB | 3,029.10 MB | **-9.54%** (-319.29 MB) |
| Pamięć GPU (`vram_peak_usage` DXGI) | 1,214.29 MiB | 1,287.53 MiB | +6.03% (+73.24 MiB) |
| Pamięć GPU współdzielona (PDH max, LUID `0000d230`) | 2,454.19 MB | 2,532.27 MB | +3.18% (+78.08 MB) |
| **Pobór mocy Intel SoC/RAPL (`export.log` aplikacji)** | **śr. 44.5 W** (max 51.5 W, **0.145 Wh**) | **śr. 39.5 W** (max 46.0 W, **0.123 Wh**) | **-11.24% mocy / -15.17% energii** |
| Pobór mocy Intel SoC/RAPL (sampler PDH, okno kodowania) | śr. 43.92 W (max 49.06 W) | śr. 38.53 W (max 39.38 W) | -12.27% |

---

## 5. Poprawność pliku MP4, cyklu życia i weryfikacja wizualna

### 5.1 Kontrakt potoku i `ffprobe`

| Kryterium | Test A (Pillow) | Test B (Direct2D) | Status |
|---|---|---|---|
| `actual_backend` / `actual_encoder` / `fallback_reason` | `generic_d3d11` / `hevc_qsv` / `none` | `generic_d3d11` / `hevc_qsv` / `none` | PASS |
| `hud_render_mode` / `indicators_active` | `CPU_PILLOW_RGBA` / 16 aktywnych | `GPU_D2D1` / `16/16` (`gpu_hud_active=true`) | PASS |
| Pillow workers / `hud_upload_bytes` | 2 / 3,981,312,000 B | `0` / `0 B` | PASS |
| Klatki zakodowane (`ffprobe nb_read_frames`) | `120 / 120` | `120 / 120` | PASS |
| Profil / format / HDR | `hevc Main 10`, `yuv420p10le`, `arib-std-b67` (HLG), `bt2020nc`, `pc` | `hevc Main 10`, `yuv420p10le`, `arib-std-b67` (HLG), `bt2020nc`, `pc` | PASS |
| Bitrate wideo / rozmiar MP4 | 42.74 Mbps / 21.52 MB (VBR 40/50) | 42.72 Mbps / 21.51 MB (VBR 40/50) | PASS |
| Orientacja (`displaymatrix`) | `-180°` (obraz i HUD poprawnie obrócone) | `-180°` (obraz i HUD poprawnie obrócone) | PASS |
| Audio i LIVE MUX | AAC LC 48 kHz 2ch, `-c:a copy` bezpośrednio z `GX020079.MP4`, bez plików pośrednich | AAC LC 48 kHz 2ch, `-c:a copy` bezpośrednio z `GX020079.MP4`, bez plików pośrednich | PASS |
| Synchronizacja A/V (`start_time` / `duration`) | Video `0.000s / 4.004s`, Audio `0.000s / 3.989s` (Δ 14.7 ms < 1 ramka AAC) | Video `0.000s / 4.004s`, Audio `0.000s / 3.989s` (Δ 14.7 ms < 1 ramka AAC) | PASS |
| `finish_rc` / `exit_code` / procesy osierocone | `0` / `0` / `0` | `0` / `0` / `0` | PASS |
| SEH `0xe24c4a02` w stderr (znane zachowanie libmpv) | 4 wystąpienia (bez wpływu, `exit=0`) | 0 wystąpień | PASS |

### 5.2 Porównanie klatek 0, 30, 47, 90 i 119 (pomiar ilościowy + ocena wizualna)

Wyekstrahowano klatki w orientacji wyświetlania (`3840x2160`) po zakończeniu eksportów i wykonano pomiar różnic pikselowych RGB (nie deklarujemy pełnego parytetu pikselowego):

| Klatka | MAE (RGB) | RMSE (RGB) | Piksele \|Δ\| > 2 | Piksele \|Δ\| > 10 | Piksele \|Δ\| > 30 | Synchronizacja wartości telemetrii (A vs B) |
|---:|---:|---:|---:|---:|---:|---|
| `0` (IDR) | 2.277 | 12.982 | 10.482% | 4.138% | 1.819% | `06:28:05`, `00:00`, Bat `76.00%`, Lean `-2.1°`, `1/581`, ISO `109` — **zgodne** |
| `30` (P) | 4.257 | 13.325 | 56.708% | 8.233% | 1.808% | `06:28:06`, `00:01`, Bat `76.00%`, Lean `+3.5°`, `1/526`, ISO `105` — **zgodne** |
| `47` (P) | 4.214 | 13.332 | 56.810% | 8.007% | 1.849% | `06:28:06`, `00:01`, Bat `76.00%`, Lean `+4.0°`, `1/495`, ISO `101` — **zgodne** |
| `90` (P) | 4.434 | 13.264 | 61.174% | 9.370% | 1.859% | `06:28:08`, `00:03`, Bat `75.99%`, Lean `-0.5°`, `1/439`, ISO `94` — **zgodne** |
| `119` (P) | 4.165 | 13.213 | 58.028% | 8.054% | 1.835% | `06:28:08`, `00:03`, Bat `75.99%`, Lean `+0.8°`, `1/405`, ISO `86` — **zgodne** |

**Szczegółowa inspekcja wizualna (wycinki 1:1 4K dla klatek 47 i 119 oraz pełne podglądy 0/30/47/90/119):**
- **Mapa satelitarna (`track_map`):** poprawny kwadratowy kształt, atrybucja Esri, perspektywa `pitch=30°`, ciągła czerwona linia trasy i biały znacznik pozycji w identycznym miejscu; drobna różnica ostrości/resamplingu kafelków (Pillow nieco wyższy mikrokontrast, Direct2D gładszy antyaliasing krawędzi trasy).
- **Wskaźnik pochylenia (`lean_indicator`):** poprawny obrót ikony roweru i dynamiczne aktualizacje (`-2.1° → +3.5° → +4.0° → -0.5° → +0.8°`), poprawny znak stopni `°`, brak ghostingu.
- **Prędkościomierz (`speed_text`) i moc (`fit_curVpower_text`):** poprawna tarcza, wskazówka i linijka; drobne ~1 px różnice antyaliasingu kresek i obrysu czcionki między FreeType/Pillow a DirectWrite/D2D1.
- **Kompas (`compass`):** poprawna tarcza N/E/S/W, czerwona strzałka i czytelny znak stopni (`--°` w obu wariantach, ponieważ w pierwszych 4 s `GX020079` brak jeszcze kursu FIT; pełna zgodność A/B).
- **Wykresy (`fit_cadence_text`, `fit_heart_rate_text`):** pełna zgodność krzywych, siatki, wypełnienia i znacznika aktualnej pozycji (wykorzystane pre-renderowane wykresy referencyjne).
- **Baterie (`fit_garmin_battery_percent_text`, `fit_gopro_battery_text`):** segment bar `76.00% → 75.99%` i tekst `BAT: 62.0%` identyczne.
- **Znak stopni `°`:** renderowany poprawnie na kompasie, wskaźniku pochylenia, temperaturze GoPro (`37.6°C`) i temperaturze FIT (`26.0°C`).
- **Ghosting / artefakty:** **brak ghostingu**, brak ucięć, brak rozjazdów orientacji.

---

## 6. Rekomendacja

- **Rekomendowany renderer na Intel(R) UHD Graphics 730:** **Pillow** (utrzymać GPU HUD domyślnie **OFF**).
- **Uzasadnienie:**
  1. W aktywnym potoku (`pipeline_fps`), który determinuje czas długich eksportów 4K HEVC Main10, **Pillow jest o +13.09% szybszy** (`18.84` vs `16.66 fps`; Direct2D traci **-11.57%**) z powodu rywalizacji silnika 3D (D2D1) i enkodera `hevc_qsv` na małym 24-EU iGPU (`sum_encode_send_ms` rośnie o **+23.80%**).
  2. Direct2D jest jednak w pełni poprawny funkcjonalnie i wizualnie (**PASS**), oferując wymierne korzyści poboczne: **-11.24% poboru mocy SoC** (`39.5` vs `44.5 W`, `-15.17%` energii), **-24.6% obciążenia CPU**, **-319 MB RAM**, **0 B uploadu HUD** i o ~1 s szybszy start (`session_fps +4.85%` na krótkim klipie 120 klatek).
  3. Ponieważ pojedynczy test 120 klatek jest krótki, a różnica przepustowości (~11.6% na korzyść Pillow) ściera się z oszczędnością energii/CPU (~11–25% na korzyść Direct2D), **nie należy włączać GPU HUD domyślnie** na Intel UHD 730; jako opcja zaawansowana (np. przy ograniczonym RAM/CPU) Direct2D działa poprawnie.

---

## 7. Zachowane artefakty

- Wyniki Test A (Pillow): `results\Intel_UHD730_A_Pillow\` (`summary.json`, `generic_stats.json`, `result.json`, `ffprobe.json`, `input_identity.json`, `run.log`, `run.err.log`, `export.log`, `exit.txt`, `export.mp4`) oraz `results\Intel_UHD730_A_Pillow_metrics.csv`.
- Wyniki Test B (Direct2D): `results\Intel_UHD730_B_Direct2D\` (`summary.json`, `generic_stats.json`, `result.json`, `ffprobe.json`, `input_identity.json`, `run.log`, `run.err.log`, `export.log`, `exit.txt`, `export.mp4`) oraz `results\Intel_UHD730_B_Direct2D_metrics.csv`.
- Porównania wizualne i metryki pikseli: `results\Intel_UHD730_compare\` (`compare_f000.png`, `compare_f030.png`, `compare_f047.png`, `compare_f090.png`, `compare_f119.png`, wycinki 1:1 4K `crop_f047_*.png` i `crop_f119_*.png`, `visual_diff_metrics.json`).
