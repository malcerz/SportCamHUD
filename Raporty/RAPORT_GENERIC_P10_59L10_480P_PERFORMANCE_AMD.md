# SportCamHUD 1.19.0 — P10.59L10: Diagnostyka niskiej wydajności 480p na AMD Generic D3D11

- **Data:** 2026-12-15
- **Wersja bazowa:** `1.19.0`, commit `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`main`, `git fetch origin` + `merge --ff-only origin/main`: aktualny)
- **Platforma testowa:** AMD Ryzen 7 7730U (`AMD Radeon (TM) Graphics`, `vendor=0x1002`, `device=5607`, Barcelo / `gfx90c`, wspólny silnik wideo VCN), Windows 11, Python `3.14.7`, plan zasilania `Wysoka wydajność` (`8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c`)
- **Materiał (niekanoniczny, wskazany przez użytkownika):** `<INPUT_VIDEO>.mp4` (`3840x2160`, HEVC Main 8-bit `yuvj420p`, `bt709`, `pc`, `30000/1001` fps, `49714` klatek, `~105 Mbps`, obrót `-180°`) + `<INPUT_FIT>.fit` + `def_layout.json` (17 aktywnych wskaźników, font `Digital-7 Mono PL`)
- **Ustawienia wspólne:** Generic D3D11 (`hevc_amf`), SDR, `Balanced`, VBR `5 Mbps` (`max=6250 kbps`), podgląd `on` (`960x540 @ ~2 FPS` post-composite tap), `LIVE MUX` (`audio=copy`, zero pośrednich plików audio)
- **Stan kodu i runtime:** **BEZ ZMIAN** w kodzie produkcyjnym, DLL/PYD (`sc_h_d3d11_generic.dll` SHA-256 `8BB2A2A8D26EB4DE7898B4361688A83E1BA9DB8C5482C8BE25209B01EE90FC73`), FFmpeg, libmpv, pinach, `APP_VERSION` i `def_layout.json` (SHA-256 zgodny z backupem przed/po testach).

---

## 1. Streszczenie przyczyny problemu (Root Cause)

Spadek wydajności **480p (`32–39 FPS`, `step_p50 ≈ 30.4–30.6 ms`)** względem stabilnego **1080p (`57.4–58.3 FPS`, `step_p50 ≈ 17.0–17.2 ms`)** oraz gwałtowne przełączanie między reżimem wolnym (`~32–39 FPS`) a szybkim (`~66–70 FPS`, jak w logu użytkownika `<USER_LOG_3>` po klatce 2000) wynika z **dwustopniowego sprzężenia kosztownego 2-przebiegowego skalowania `LANCZOS3` 4K → 480p na kolejce GPU 3D ze wspólnym zegarem VCN/SoC układu AMD SMU (`gfx90c`) oraz synchroniczną pętlą `hevc_amf`**:

1. **Rozrost promienia filtra `LANCZOS3` przy dużej skali w dół (`3840x2160 → 854x480`):**
   W `src/native/generic/d3d11_generic/sc_h_d3d11_generic.cpp` (`base_y`, `base_uv`, `PS_HY`, `PS_HUV`) promień okna Lanczos-3 rośnie liniowo ze skalą redukcji:
   - `r = ceil(3.0 * scale)` -> dla **1080p** (`scale = 2.0`): `r = 6` (`12` próbek/oś, `93.31M` odczytów tekstur/klatkę),
   - dla **480p** (`scale_y = 4.5`, `scale_x = 4.4965`): **`r = 14` (`28` próbek/oś!)**, co daje **`78.91M` odczytów tekstur/klatkę** (`51.65M` w samym `PS_HY` na `854x2160` — więcej niż `49.77M` w `PS_HY` dla 1080p!) przy `5.06x` mniejszej liczbie pikseli wyjściowych.
   - Dodatkowo na tym układzie AMD D3D11VA odrzuca `SHADER_RESOURCE` na puli dekodera (`O1 decode SRV: SHADER_RESOURCE decoder frames refused - copy path`), więc `CopySubresourceRegion` 4K→4K (`gpu_base_p50 ≈ 2.8–3.3 ms`) pozostaje stałym narzutem 3D na każdą klatkę. Łączny czas pracy 3D GPU przed wysłaniem klatki do enkodera dla 480p wynosi **`gpu_total_p50 = 10.03–10.67 ms` (`p95 = 39.29 ms`)** przy obciążeniu silnika 3D **`52–53%`** i mocy APU **`~29.8–30.2 W`**.
2. **Bistabilna pułapka zegarów AMD SMU (`vcnclk` `866 → 400 MHz`, `socclk` `780 → 400–445 MHz`) przy synchronicznym `hevc_amf` (`amf_ring=0`):**
   - Na Ryzen 7 7730U **dekoder 4K D3D11VA i enkoder HEVC AMF współdzielą jeden silnik VCN**.
   - W **1080p** kodowanie klatki `1920x1080` ma `5.06x` więcej pikseli niż `480p`, dzięki czemu VCN jest stale zajęty w **`90.7–91.8%`**, a SMU utrzymuje **`vcnclk = 866 MHz` i `socclk = 780 MHz`** w ~100% próbek ustalonych (`0` spadków w `aba_1`, `1` na krawędzi startu w `aba_3`/`diag_1080p`/`iso_1080p_nomap`).
   - W **480p** samo kodowanie `854x480` jest bardzo krótkie, więc `~10–11 ms` preambuły 3D GPU (`CopySubresourceRegion + Lanczos3`) oraz chwilowe skoki CPU/3D tworzą przerwy bezczynności VCN. Gdy chwilowe obciążenie VCN spada poniżej progu SMU (bezpośrednio uchwycone w `diag_480p_gpu` przy `dt=27.2–27.8s`: `cpu%=99.0%`, `vcn%=35.2%`), SMU obniża **`vcnclk` z `866` do `400 MHz`**, **`socclk` z `780` do `400–445 MHz`** oraz **`gfxclk` do `200–400 MHz`**.
   - Od tego momentu z powodu synchronicznego `hevc_amf` (`amf_ring=0`, `avcodec_send_frame` / `avcodec_receive_packet` skwantyzowane w `diag_480p_gpu` i `iso_*` na krokach `~15.6 ms / ~31.2 ms`) ani VCN (`52.8–62.2%`), ani kolejka 3D (`39.5–53.2%`) nie osiągają wysokiego ciągłego obłożenia, czekając na siebie nawzajem. SMU pozostaje uwięzione w stanie niskich zegarów (`vcnclk <= 450 MHz` w **42–55%** próbek podczas kodowania) aż do zewnętrznego zbiegu zdarzeń/chwilowego ustabilizowania potoku, który w `<USER_LOG_3>` nastąpił przy klatce `2000` (`elapsed=55.6s`, skok z `~36 FPS` do `~62–66 FPS`).
3. **Dowód rozstrzygający (`SC_H_GENERIC_SCALER=bilinear`):**
   Wyłączenie wielopróbek Lanczos-3 na rzecz sprzętowego filtrowania dwuliniowego na 480p:
   - redukuje `gpu_lanczos_p50` z `4.85–5.36 ms` do **`0.000 ms`**, `gpu_comp_p50` z `1.22–1.28 ms` do **`0.50–0.52 ms`**, a całkowity czas kolejki 3D GPU (`gpu_total_p50`) z `10.03–10.67 ms` (`p95 = 39.29 ms`) do **`3.53–3.70 ms` (`p95 = 13.27–14.46 ms`)**;
   - obniża obciążenie silnika 3D z `52–62%` do **`33.5–39.5%`** oraz moc APU z `~30 W` do **`25.3–27.7 W`**;
   - utrzymuje ciągłe nakarmienie VCN (**`85.6–90.4%`**) przy zegarach **`vcnclk ≈ 856–866 MHz`** i **`socclk ≈ 772–780 MHz`**;
   - podnosi wydajność 480p zarówno w trybie harnessu (`32.02 -> 69.36 FPS`), jak i w dokładnym scenariuszu real-GUI (`34.48 -> 69.71 FPS`, czyli **+102%**), w pełni usuwając blokady `~30.5 ms`!

---

## 2. Zabezpieczenie danych i weryfikacja wejścia

- Zabezpieczono niezależną kopię `def_layout.json` oraz konfiguracji użytkownika (`<USER_APPDATA>`) w `<BACKUP_DIR>` przed uruchomieniem testów i potwierdzono czytelność oraz zgodność SHA-256 `def_layout.json` po zakończeniu badań.
- Sprawdzono źródłowy materiał `<INPUT_VIDEO>.mp4` (`ffprobe` klatek `0..2999`): średni bitrate w przedziałach po 250 klatek mieści się płasko w zakresie **`~103.8–105.9 Mbps`** (15–16 klatek kluczowych na każde 250 klatek), brak anomalii GOP w okolicy klatki 2000.

---

## 3. Odtworzenie problemu: sekwencja A/B/A (3000 klatek) i pełna oś czasu GUI

### 3.1. Porównanie A/B/A (3000 klatek od startu) + logi użytkownika

| Próba / Źródło | Profil / Opcje | Exit | `steady_fps_dll` | `steady_fps_gui` | `step_p50` [ms] | `vcnclk` avg [MHz] | Próbki `vcn<=450` (kodow.) | `socclk` avg [MHz] | `3D` / `VCN` / `CPU` [%] | Moc ASIC [W] |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|
| `<USER_LOG_2>` (`1080p`) | real GUI (do ~1978f) | — | — | `~54.3` | — | — | — | — | — | `33.1` avg (`max 34.0`) |
| `<USER_LOG_3>` (`480p`) | real GUI (0–2000f -> 2000–3149f) | — | — | `~36.0 -> ~62–66` | — | — | — | — | — | `30.6` avg (`max 34.0`) |
| `aba_1_1080p` | default (`3000f`) | `0` | `57.421` | `57.412` | `17.040` | `866.0` | `0 / 103` | `780.0` | `68.4 / 90.7 / 45.9` | `31.9` |
| `aba_2_480p` | default (`3000f`, bez zrzutu VCN) | `0` | `67.537` | `67.512` | `14.430` | `860.7` | `1 / 88` | `775.7` | `62.3 / 88.4 / 38.7` | `30.2` |
| `aba_3_1080p` | default (`3000f`) | `0` | `57.930` | `57.970` | `17.067` | `861.4` | `1 / 102` | `776.3` | `70.8 / 91.3 / 45.5` | `32.2` |
| `diag_1080p_gpu` | `GPU_TIMING=1` (`3000f`) | `0` | `58.252` | `58.268` | `17.079` | `861.4` | `1 / 102` | `776.3` | `74.3 / 91.0 / 66.8` | `32.5` |
| `diag_480p_gpu` | `GPU_TIMING=1` (`3000f`, zrzut od ~930f) | `0` | `32.023` | `32.040` | `29.937` | `589.2` | **`95 / 173`** | `602.2` | `53.2 / 58.5 / 50.3` | `29.9` |
| `diag_480p_realgui_fulltimeline` | real GUI `frames=0`, cancel `@3150f` | `0` | **`34.478`** | **`33.775`** | **`30.573`** | `611.1` | **`98 / 183`** | `622.4` | `52.0 / 52.8 / 52.2` | `28.2` |

*Uwaga do `aba_2_480p`: przy czystym starcie bez wcześniejszego zakłócenia CPU/SMU 480p potrafi utrzymać górny stan bistabilny (`67.5 FPS`), natomiast w warunkach rzeczywistego GUI (`diag_480p_realgui_fulltimeline`) lub po pojedynczym impulsie obciążenia (`diag_480p_gpu` przy `t=27.2s`, klatka ~930) SMU natychmiast wpada w dolny stan `32–35 FPS` (`vcnclk = 400 MHz`). W obu stanach kodowanie 1080p jest całkowicie stabilne (`57.4–58.3 FPS`, `0` spadków w stanie ustalonym na 5 przebiegach).*

### 3.2. FPS w przedziałach co 250 klatek (klatki `1..3000` / `3150`)

| Próba | 0–250 | 250–500 | 500–750 | 750–1000 | 1000–1250 | 1250–1500 | 1500–1750 | 1750–2000 | 2000–2250 | 2250–2500 | 2500–2750 | 2750–3000 | 3000–3150 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `aba_1_1080p` | 50.07 | 58.11 | 57.26 | 59.18 | 58.60 | 55.08 | 55.63 | 57.51 | 56.10 | 61.64 | 55.85 | 59.64 | — |
| `aba_2_480p` | 60.66 | 70.05 | 69.75 | 69.88 | 69.85 | 66.19 | 65.64 | 66.00 | 65.25 | 67.60 | 65.76 | 65.82 | — |
| `aba_3_1080p` | 51.80 | 58.79 | 58.78 | 59.79 | 59.46 | 55.34 | 58.29 | 55.02 | 59.07 | 58.99 | 56.20 | 56.31 | — |
| `diag_1080p_gpu` | 51.54 | 60.54 | 60.09 | 58.45 | 62.14 | 56.69 | 57.78 | 57.32 | 56.49 | 57.33 | 56.10 | 55.97 | — |
| `diag_480p_gpu` | 61.13 | 69.39 | 69.77 | **53.73** | **38.64** | **32.17** | **27.59** | **21.41** | **20.05** | **25.25** | **31.44** | **32.84** | — |
| `diag_480p_realgui_fulltimeline` | 27.54 | 34.26 | 34.03 | 34.72 | 35.10 | 33.69 | 36.01 | 32.64 | 34.36 | 34.99 | 34.19 | 34.88 | 34.98 |
| `ver_480p_realgui_bilinear` | 44.10 | 71.44 | 72.14 | 72.56 | 72.52 | 67.34 | 68.42 | 67.25 | 69.20 | 68.29 | 67.94 | 68.01 | 69.88 |
| `ver_480p_realgui_dsrv1_bilinear` | 39.55 | 71.47 | 67.05 | 72.38 | 70.51 | 66.92 | 68.44 | 66.72 | 68.05 | 68.47 | 65.99 | 67.46 | 70.01 |

Weryfikacja `ffprobe` wszystkich kompletnych eksportów `3000` klatek (`aba_*`, `diag_480p_gpu`, `diag_1080p_gpu`, `iso_*`, `iso_480p_timer1ms`) potwierdziła dokładną liczbę klatek wideo `nb_frames=3000` (`1920x1080` lub `854x480`, `yuvj420p`, `bt709`, `rotation=-180`, czas `100.100s`), ścieżkę audio AAC `LIVE MUX` (`duration=100.096s`) oraz kod wyjścia `0` (`seg_before_2000` / `seg_after_2000`: `nb_frames=1500`, `duration=50.050s`, audio `50.048–50.050s`, `exit_code=0`).

---

## 4. Rozbicie etapów i rozdzielczości powierzchni (`SC_H_GENERIC_GPU_TIMING=1` + `STAGE_TIMING=1`)

### 4.1. Rzeczywiste rozdzielczości powierzchni i brak ukrytego narzutu skalowania/transferu

Sprawdzono rzeczywiste powierzchnie na każdym etapie potoku (brak renderowania HUD w 4K/1080p i brak zbędnego transferu GPU→CPU→GPU przy 480p):
- **Dekoder D3D11VA (`zero_copy_decode=1`, `base_upload_bytes=0`):** `3840x2160` NV12 (`Texture2DArray` DXVA). Na AMD `O1 decode SRV` jest odrzucane przez sterownik (`SHADER_RESOURCE decoder frames refused - copy path`), więc wykonywane jest `CopySubresourceRegion` wewnątrz GPU do `g_base_tex` (`3840x2160`).
- **HUD CPU (Pillow, 2 procesy robocze):** `854x480` RGBA dla `480p` (`1 639 680 B/klatkę = 1.64 MB`), `1920x1080` RGBA dla `1080p` (`8 294 400 B/klatkę = 8.29 MB`).
- **Pośrednie buforowanie Lanczos-3 (tylko gdy `p->lanczos`):** `TmpY` `854x2160` (`R32_FLOAT`) oraz `TmpUV` `427x1080` (`R32G32_FLOAT`) dla 480p; `1920x2160` oraz `960x1080` dla 1080p.
- **Powierzchnia wyjściowa / Enkoder AMF (`zero_copy_encode=1`):** `854x480` NV12 (480p) / `1920x1080` NV12 (1080p), `hevc_amf`, `actual_backend=generic_d3d11`, `fallback_reason=none`.

### 4.2. Czasy poszczególnych etapów (klatki ustalone `30..2999`, w ms/klatkę)

| Etap potoku | Metryka / źródło | `diag_1080p_gpu` (58.25 FPS) | `diag_480p_gpu` (32.02 FPS, Lanczos) | `ver_480p_realgui_bilinear` (69.71 FPS, Bilinear) |
|---|---|---:|---:|---:|
| **Dekodowanie (CPU submit)** | `decode_ms` średnia / `p50` (`DLL`) | `1.444` / `1.305` | `1.176` / `1.078` | `1.173` / `1.082` |
| **Kopia D3D11VA (`gpu_base`)** | `gpu_base` `p50` / `p95` (GPU timestamp) | `2.980` (`steady p50=3.193`, `p95=5.362`) | `3.254` (`steady p50=3.450`, `p95=17.032`) | `2.828` / `12.196` |
| **Skalowanie D3D11 poziome (`PS_HY`/`PS_HUV`)** | `gpu_lanczos` `p50` / `p95` (GPU) | `4.339` (`steady p50=4.617`, `p95=7.132`) | **`4.846`** (`steady mean=7.000`, `p50=5.140`, **`p95=19.956`**) | **`0.000`** / `0.001` |
| **Generowanie HUD na CPU (Pillow)** | `worker_render_steady` średnia / `p50` (2 workery) | `18.033` / `17.694` | `8.830` / `8.548` | *(nielimitujące; `diag_480p`: `~8.8 ms`)* |
| **Przeliczanie / obrót mapy (izolacja)** | porównanie `iso_480p_nomap` vs pełny HUD | `57.66` FPS (bez mapy) vs `58.25` | `38.88` FPS (bez mapy, nadal 75/152 drops) | Mapa nie jest wąskim gardłem |
| **Transfer tekstury HUD (CPU -> D3D11)** | `hud_upload_ms` średnia / `gpu_hud` `p50` | `1.361` / `0.735` (`8.29 MB`) | `0.212` / `0.143` (`1.64 MB`) | `0.212` / `0.158` (`1.64 MB`) |
| **Kompozycja GPU + konwersja YUV + Lanczos pion. (`PS_Y`/`PS_UV`)** | `composite_submit` CPU / `gpu_comp` `p50` (`p95`) | `0.041` / `3.215` (`p95=4.838`) | `0.037` / `1.215` (`p95=4.387`) | `0.028` / **`0.520`** (`p95=1.278`) |
| **Łączny czas kolejki 3D GPU / klatkę** | `gpu_total` `p50` / `p95` / `max` | `11.339` (`steady p50=11.864`, `p95=17.552`) | `10.027` (`steady mean=14.676`, `p50=10.574`, **`p95=39.289`**) | **`3.566`** / **`13.269`** / `23.660` |
| **Wysłanie do AMF (`avcodec_send_frame`)** | `encode_send_ms` średnia | `11.734` | **`24.473`** | **`6.895`** |
| **Odbiór / oczekiwanie AMF (`avcodec_receive_packet`)** | `encode_receive_ms` średnia / `amf_wait_p50` | `2.321` / `0.000` | `3.386` / `0.000` | `5.916` / `0.000` |
| **LIVE MUX (`ffmpeg.exe pipe`)** | `pipe_write_ms` / `mux_drain_total_ms` | `0.046` / `96.66 ms` (`0.032 ms/f`) | `0.035` / `435.95 ms` (`0.145 ms/f`) | `exit=0` (anulowano @3150f); `aba_2`: `exit=0` |
| **Kolejki i synchronizacja HUD/pipe** | `future_wait_steady` `p50` / `producer_gap` `p50` | `0.027` / `0.102` | `0.026` / `0.086` | `0.067` (`producer_gap_p50`) |
| **Rozruch i pierwsza klatka** | `dll_open_ms` / `first_encoded_ms` | `222.9` / `1401.8` | `225.7` / `1131.5` | `125.9` / `1037.8` |

---

## 5. Analiza okolic klatek `1750–2250` (~58–75 s) oraz testy izolacyjne

### 5.1. Porównanie przejścia przed/po klatce 2000 oraz fragmentów materiału

W `<USER_LOG_3>` skok wydajności nastąpił po klatce 2000 (`elapsed=55.6s` @2000f -> `71.1s` @3000f). W naszych próbach:

| Okno klatek | `aba_2_480p` | `diag_480p_gpu` | `diag_480p_realgui_fulltimeline` | `iso_480p_nomap` | `iso_480p_1500k` | `ver_480p_realgui_bilinear` |
|---|---:|---:|---:|---:|---:|---:|
| `1500–1750` | `66.81` | `27.85` | `36.42` | `39.69` | `38.10` | `69.82` |
| `1750–2000` | `67.06` | `21.57` | `33.02` | `38.12` | `35.67` | `68.52` |
| `2000–2250` | `66.40` | `20.18` | `34.79` | `39.10` | `39.33` | `70.56` |

- Próby segmentowe **przed vs po klatce 2000** (`seg_before_2000`: klatki `0..1499` vs `seg_after_2000`: wycięcie `[0, 75.0s]`, start ~klatka 2248, `1500` klatek):
  - `seg_before_2000`: `steady_from_csv = 37.70 FPS`, przedziały `[33.50, 38.64, 39.28, 40.50, 38.20, 37.16]`, `vcnclk_avg = 663.5 MHz` (`33/79 <= 450`).
  - `seg_after_2000`: `steady_from_csv = 36.89 FPS`, przedziały `[32.61, 37.30, 37.58, 40.01, 36.05, 37.84]`, `vcnclk_avg = 649.7 MHz` (`36/79 <= 450`).
  - **Wniosek:** Zawartość filmu i telemetrii po klatce 2000 **nie** jest lżejsza ani szybsza. Skok z klatki 2000 w `<USER_LOG_3>` był wyjściem ze stanu bistabilnego niskich zegarów SMU (`vcnclk=400 / socclk=445`), a w `diag_480p_gpu` zarejestrowano odwrotne wejście w ten sam stan około klatki `930` (`dt=27.2–27.8s`, spadek VCN z `85.8%` na `35.2%` przy szczycie CPU `99.0%` i skoku `gpu_total` do `28.8–44.4 ms`, po czym `step_ms` zablokował się na `30.1–31.7 ms`).

### 5.2. Macierz testów izolacyjnych (`480p` vs `1080p`)

| Próba izolacyjna | Warunek | Exit | `steady_fps_dll` | `step_p50` [ms] | `gpu_lan` / `gpu_tot` `p50` [ms] | `vcnclk` avg (`<=450`) | Rozkład kroków `step_ms` `[12-18 / 28-34 / 44-50 ms]` |
|---|---|---:|---:|---:|---:|---:|---|
| `iso_480p_nohud` | 480p bez HUD | `0` | **`69.626`** | `14.206` | `3.227 / 6.743` | `866.0` (`0/85`) | `2641 / 20 / 0` |
| `iso_1080p_nohud` | 1080p bez HUD | `0` | **`60.084`** | `16.366` | `2.705 / 7.269` | `861.3` (`1/99`) | — |
| `iso_480p_nomap` | 480p HUD bez mapy | `0` | **`38.879`** | `30.398` | `4.227 / 8.308` | `634.8` (`75/152`) | `1059 / 1743 / 49` |
| `iso_1080p_nomap` | 1080p HUD bez mapy | `0` | **`57.659`** | `17.190` | `3.715 / 10.208` | `861.4` (`1/102`) | — |
| `iso_480p_1500k` | 480p pełny HUD, **1.5 Mbps** | `0` | **`37.791`** | `30.434` | `4.480 / 8.851` | `666.1` (`65/154`) | `962 / 1688 / 74` |
| `iso_480p_amf_native` | 480p pełny HUD, `SC_H_GENERIC_ENCODER=amf_native` | `0` | `43.751` | `22.836` | `3.743 / 7.554` | `719.4` (`42/136`) | `36 / 177 / 5` *(szczyt `20–26 ms`)* |
| `iso_480p_timer1ms` | 480p pełny HUD, `winmm.timeBeginPeriod(1)` | `0` | `35.96` *(CSV)* | — | — | `625.3` (`83/165`) | `940 / 1703 / 262` *(<=17 / 29-33 / 33+)* |
| `iso_480p_bilinear` | 480p pełny HUD, **`SC_H_GENERIC_SCALER=bilinear`** | `0` | **`69.355`** | **`14.542`** | **`0.000 / 3.525`** | **`866.0` (`0/85`)** | **`2359 / 21 / 1`** |
| `ver_480p_realgui_bilinear` | real GUI `frames=0`, cancel `@3150f`, **`bilinear`** | `0` | **`69.712`** | **`14.551`** | **`0.000 / 3.566`** | **`855.8` (`2/91`)** | **`2206 / 44 / 0`** |
| `ver_480p_realgui_dsrv1_bilinear` | real GUI `@3150f`, **`bilinear` + `DECODE_SRV=1`** | `0` | **`68.398`** | **`14.509`** | **`0.000 / 3.702`** | **`857.9` (`1/96`)** | **`2384 / 81 / 2`** |

Wnioski z izolacji:
- **Wyłączenie mapy (`iso_480p_nomap`)** NIE rozwiązuje problemu (`38.88 FPS`, `75/152` próbek z `vcnclk <= 450 MHz`).
- **Obniżenie bitrate (`1.5 Mbps`, `iso_480p_1500k`)** NIE rozwiązuje problemu (`37.79 FPS`, `65/154` próbek z `vcnclk <= 450 MHz`).
- **Zmiana rozdzielczości czasomierza Windows (`timeBeginPeriod(1)`)** NIE usuwa kwantyzacji `~15.6 / 31.2 ms` w `hevc_amf` (`35.96 FPS`, `83/165` niskiego `vcnclk`).
- **Przełączenie enkodera na `amf_native` (`iso_480p_amf_native`)** usuwa kwantyzację `15.6 ms` w `avcodec_send_frame` (`send_ms = 0.625 ms`), ale z aktywnym Lanczos-3 `gpu_total_p50 = 7.554 ms` nadal powoduje `42/136` spadków `vcnclk <= 450` i ogranicza FPS do `43.75`.
- **Wyłączenie ciężkiego 2-przebiegowego `LANCZOS3` (`bilinear`)** przy zachowaniu pełnego 17-wskaźnikowego HUD, mapy, podglądu i `hevc_amf` całkowicie eliminuje spadki VCN/SMU i podnosi realne GUI 480p z `34.48 FPS` do **`69.71 FPS`** (oraz harness 480p z `32.02 FPS` do **`69.36 FPS`**).

---

## 6. Proponowana minimalna poprawka (do kolejnego zadania — nie wdrażano tutaj)

W `src/native/generic/d3d11_generic/sc_h_d3d11_generic.cpp` (wymaga osobnego zadania z przebudową i walidacją `sc_h_d3d11_generic.dll` + oceną jakościową SSIM/PSNR):
1. **Ograniczenie kosztu `LANCZOS3` dla dużych współczynników skalowania w dół (`scale > 2.5`, np. 4K -> 480p/360p):**
   - Najprostszy i najbezpieczniejszy wariant minimalny: przy `max(src_w / out_width, src_h / out_height) > 2.5` (albo automatycznie dla `vendor_id == 0x1002` APU / ogólnie przy `scale > 2.5`) wybrać sprzętowe filtrowanie dwuliniowe (`p->lanczos = false`, z opcją wymuszenia przez zmienną środowiskową np. `SC_H_GENERIC_SCALER=lanczos`), albo użyć wcześniej wygenerowanej mipmapy / 2-etapowego box/bilinear prefiltru 2x zamiast pętli `r = ceil(3.0 * scale)` (`28` próbek/oś przy `480p`).
   - Dla `1080p` (`scale = 2.0 <= 2.5`) dotychczasowy `LANCZOS3` pozostaje w pełni zachowany bez zmian wizualnych i wydajnościowych (`57–58 FPS`).
2. **Dodatkowe obserwacje diagnostyczne:**
   - W `ver_480p_realgui_dsrv1_bilinear` potwierdzono z logu, że sterownik AMD odrzuca `SHADER_RESOURCE` na powierzchniach D3D11VA (`frames composited from the decoder surface=0, copied=3152`), więc domyślne włączanie `SC_H_GENERIC_DECODE_SRV=1` na AMD `hevc_amf` nie daje zysku (choć nie szkodzi).

---

## 7. Ograniczenia, ryzyko i status końcowy

- **Ograniczenia:** Wszystkie próby dotyczyły jednego stanowiska AMD Ryzen 7 7730U (`gfx90c`) i konkretnego materiału testowego `4K -> 1080p / 480p`. Stanowiska NVIDIA / Intel są poza zakresem tego badania (`NOT TESTED`).
- **Ryzyko:** Brak regresji w bieżącym zadaniu — **nie zmieniono żadnego pliku produkcyjnego**, nie przebudowano DLL/PYD, nie zmodyfikowano pinów ani konfiguracji użytkownika. Po ewentualnym wdrożeniu proponowanej poprawki dla `scale > 2.5` należy zweryfikować wizualnie/metrycznie jakość redukcji 4K -> 480p (`bilinear` lub box-prefilter vs `lanczos3`).
- **Status końcowy:** **`PASS`** (przyczyna niskiego FPS 480p i skoku po klatce 2000 jednoznacznie udowodniona pomiarami i testem weryfikacyjnym real-GUI).
