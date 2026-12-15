# SportCamHUD 1.19.0 — P10.59L10b: GPU 2× Box-prefilter + Lanczos-3 (`box_lanczos`) dla Generic D3D11

- **Data:** 2026-12-15
- **Baza publiczna:** `1.19.0`, commit `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`origin/main`)
- **Commit bazowy L10a:** `345b8918205509655cf754d97ba5622b26b40756`
- **Commit lokalny L10b (`main`):** `8ddd9251c45e62638e585a977096b885bbb52648` (`P10.59L10b: GPU 2x box-prefilter + Lanczos-3 scaler for Generic D3D11`)
- **Biblioteka `runtime/generic/bin/sc_h_d3d11_generic.dll` (gitignored, budowana kanonicznie przez `tools/build_generic_d3d11.py`):**
  - Nowy build P10.59L10b: `120320` B, SHA-256 `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
  - Kopia powrotu `1.19.0` (P10.59E2): `116736` B, SHA-256 `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` *(zabezpieczona poza repozytorium)*
- **Platforma testowa:** AMD Ryzen 7 7730U (`AMD Radeon (TM) Graphics`, `vendor=0x1002`, `device=0x15e7` / `5607`, Barcelo / `gfx90c`, sterownik `31.0.21925.1001`), Windows 11, Python `3.14.7`
- **Materiały testowe (niekanoniczne, identyczne z L10/L10a):**
  - SDR: `<INPUT_SDR_VIDEO>.mp4` (`3840x2160`, HEVC Main 8-bit `yuvj420p`, `bt709`, `pc`, `30000/1001` fps, obrót `-180°`) + `<INPUT_SDR_FIT>.fit` + `def_layout.json` (`SHA256=CD7F8490986FAB901F4AE2AEF10F5FD40EED571AA0353A151DE89D0ACBF2D435`, nienaruszony)
  - HLG 10-bit: `<INPUT_HLG_VIDEO>.mp4` (`3840x2160`, HEVC Main10 `yuv420p10le`, `bt2020nc / arib-std-b67 / bt2020`, `pc`, `30000/1001` fps, obrót `-180°`)
  - `1080p → 480p`: `<SAMPLE_1080P>.mp4` (`1920x1080`, `255` klatek, obrót `-180°`)

---

## 1. Podsumowanie i status końcowy

- **Status końcowy:** **`PARTIAL`**
  - **Bramka jakościowa (`SSIM >= 0.995` pre-encode, brak degradacji post-encode 5M i aliasingu, zachowany HLG 10-bit i HUD):** **`PASS`**
  - **Implementacja natywna HLSL/D3D11, ABI v2, polityka Pythona per zadanie, izolacja `ExportQueue`, kontrola 720p/1080p/4K/HLG, brak regresji i testy ukierunkowane (`117 passed, 1 skipped`):** **`PASS`**
  - **Cel wydajnościowy `4K → 480p`: stabilne `65–70 FPS` na AMD `gfx90c`:** **`PARTIAL` (niespełniony bezwzględnie w bieżących warunkach stanowiska)** — `box_lanczos` wyraźnie przyspieszył `4K → 480p` z **`39.28 FPS`** (pełny `lanczos`) do **`47.72–48.61 FPS`** (`+21.5%..+23.8%` FPS), skrócił `step_p50` o **`47%`** (`29.54 ms → 15.61–15.74 ms`), zredukował koszt shaderów skalowania **`2.7–2.9×`** (`gpu_lanczos_p50`: `3.53 ms → 1.22–1.32 ms`), zbił udział spadków `vcnclk <= 450 MHz` z **`37.5%` (`57/152`) do `16.5–17.2%` (`20/121`, `21/122`)** oraz **wyeliminował długotrwałe płaskowyże `32–39 FPS`** (najniższy interwał 250-klatkowy po rozbiegu wyniósł `44.47 FPS`, przedział stabilny `45.56–51.68 FPS`). Mimo to bezwzględny próg `65–70 FPS` nie został osiągnięty, ponieważ przy aktywnym obciążeniu pulpitu/SMU na tym stanowisku nawet czysta ścieżka kontrolna **`bilinear`** (`gpu_lanczos_p50 = 0.000 ms`, `gpu_total_p50 = 3.657 ms`) osiągnęła maksymalnie **`53.71 FPS`** (`adl_throttler_nonzero_samples = 52/56`, `vcnclk_avg = 787.8 MHz`).

---

## 2. Architektura implementacji

### 2.1. Implementacja natywna (`src/native/generic/d3d11_generic/sc_h_d3d11_generic.cpp`)

Dodano wariant skalowania **`box_lanczos`** (`SC_H_GENERIC_SCALER=box_lanczos`, permutacja HLSL `SC_H_GENERIC_BOX_PREFILTER=1`) z zachowaniem pełnego `LANCZOS3` (`r = ceil(3 * scale)`), `BILINEAR`, ścieżki nieskalowanej `4K → 4K` oraz niezmienionego ABI v2:

1. **Połączony sprzętowy box-prefilter `2×` + `Lanczos-3` w pierwszym przebiegu (`Option B`):**
   - Zamiast zapisu i odczytu pośrednich tekstur `PreY` (`1920×1080`) / `PreUV` (`960×540`) w pamięci VRAM (`Option A`, wariant próbny: `46.66 FPS`, `gpu_prefilter + gpu_lanczos = 1.47 ms`), `PS_HY` i `PS_HUV` próbkują sprzętowo przez `SamplerState` `BILINEAR` dokładnie w środkach bloków `2×2` tekstury źródłowej: `(2*jj + 1, 2*p.y + 1)` dla luma `Y` oraz z korektą `floor(base.xy * 0.5)` dla chrominancji `UV` (`NV12` / `P010`), co przy parzystych i nieparzystych wymiarach daje dokładne uśrednienie `2×2` i brak przesunięcia fazy/chroma siting.
   - Zastosowano tożsamość trygonometryczną `sin(3t) = sin(t)*(3 - 4*sin²(t))` w `lanczos3()` (jedna funkcja `sin()` na próbkę zamiast dwóch) oraz formaty tymczasowe `R16_FLOAT` / `R16G16_FLOAT` dla 8-bit SDR (pełna precyzja przy 11-bitowej mantysie FP16) i `R32_FLOAT` / `R32G32_FLOAT` dla 10-bit HLG (`main10=1`), dzięki czemu czas `gpu_lanczos_p50` spadł do `1.22–1.32 ms`.
2. **Wymiary, promień i zarządzanie pamięcią:**
   - Promień `Lanczos-3` wyliczany dynamicznie z rzeczywistej skali pozostałej po prefiltrze (`ceil(3.0 * post_prefilter_scale)`, bez sztucznego limitu `7`).
   - Powierzchnie pośrednie `TmpY` (`out_w × pre_h`) i `TmpUV` (`out_w/2 × pre_uv_h`) alokowane raz w `create_compositor()`, brak alokacji per klatka i brak dodatkowych transferów GPU→CPU→GPU.
   - Kompozycja HUD wykonywana wyłącznie w rozdzielczości docelowej z zero-copy encode (`D3D11VA -> D3D11 -> hevc_amf`).
   - Log natywny podaje dokładne parametry przebiegu, np.:
     `[GENERIC D3D11] base scaler: BOX2X_LANCZOS3 (3840x2160 -> prefilter 1920x1080 [uv 960x540] -> 854x480, scale=4.496x4.500, post_prefilter=2.248x2.250, radius=7x7, env=box_lanczos)`.

### 2.2. Polityka wyboru w Pythonie (`src/ffmpeg/generic_d3d11_exporter.py`)

- Zachowano infrastrukturę z L10a (`compute_effective_scale_factors`, `resolve_generic_scaler`, `_scoped_generic_scaler_env`, blokadę `_GENERIC_SCALER_OPEN_LOCK`).
- Dla domyślnego trybu `auto` na zweryfikowanym **AMD `gfx90c` (`0x1002:0x15e7`)** przy dużej redukcji opartej na rzeczywistych wymiarach z uwzględnieniem orientacji (`effective_scale > 3.5` oraz `min_axis_scale >= 2.0`, np. `4K → 480p` przy skali `4.5×`) wybierany jest **`box_lanczos`**.
- Dla `4K → 720p` (`3.0×`), `4K → 1080p` (`2.0×`), `1080p → 480p` (`2.25×`), `4K → 4K` (`unscaled`) oraz wszystkich pozostałych GPU (NVIDIA, Intel, inne AMD) domyślny skaler pozostaje bez zmian (**`lanczos`** / `unscaled`).
- Zachowano jawne wymuszenie `SC_H_GENERIC_SCALER=lanczos|bilinear|box_lanczos` (oraz alias `TELEM_GENERIC_SCALER` / opt-in `auto_bilinear`) i pełną izolację Win32/CRT między zadaniami w kolejce.
- Log Pythona rejestruje wybrany skaler, wymiary prefiltru, skale po prefiltrze i powód wyboru (`[GENERIC D3D11 SCALER] selected=box_lanczos ... prefilter=1920x1080 ... post_prefilter=2.2483x2.25 mode=adaptive_box_lanczos reason=amd_gfx90c_large_downscale_gt_3.5(4.500)`).

### 2.3. Piny, manifesty i testy dodane/zaktualizowane

- Zaktualizowano SHA-256 (`8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`) i rozmiar (`120320`) w: `runtime/runtime_manifest.json`, `SOURCE_PROVENANCE_MANIFEST.json`, `tools/build_portable_release.py`, `tests/test_runtime_release_provisioning.py`, `tests/test_p10_59l_license_compliance.py`.
- Zaktualizowano `tests/test_p10_59l10a_generic_adaptive_scaler.py` pod politykę L10b i dodano `tests/test_p10_59l10b_box_lanczos.py` (orientacja, proporcje, wykluczenie 720p/1080p i obcych GPU, wymuszenie `box_lanczos`, izolacja `_scoped_generic_scaler_env`, ABI v2 i sprawdzenie załadowanej ścieżki DLL).
- Utworzono poza repozytorium paczkę walidacyjną dla pozostałych stanowisk (`<VAL_PKG_DIR>\`, zawiera nową DLL + `.sha256`, kopię rollback `1.19.0`, `generic_d3d11_exporter.py`, `runtime_manifest.json` i skrypt `verify_package.py`).

---

## 3. Kompilacja i weryfikacja ABI

- Polecenie kanoniczne: `python tools/build_generic_d3d11.py` (wyłącznie `sc_h_d3d11_generic.dll`, bez przebudowy innych DLL/PYD, FFmpeg ani libmpv).
- Weryfikacja ABI i ścieżki (`verify_package.py` + `tests/test_generic_d3d11_abi_compat.py` + `tests/test_p10_59l10b_box_lanczos.py`):
  - Rozmiar: `120320` B, SHA-256: `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
  - `sc_h_generic_get_abi_version() == 2`, `sc_h_generic_get_color_caps() == 0xf`
  - Dokładnie 17 niezmienionych eksportów `sc_h_generic_*`, brak nowych zależności CRT (`MSVCP140` nieobecny)
  - `sc_h_generic_verify_libav_abi rc=0: ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14`
  - Ładowana biblioteka zlokalizowana w `runtime/generic/bin/sc_h_d3d11_generic.dll`.

---

## 4. Bramka jakościowa (`4K → 480p`, SDR 8-bit oraz HLG 10-bit)

### 4.1. Zestaw porównawczy pre-encode, post-encode (`5 Mbps` HEVC), aliasing i HUD

Pełne porównanie dla tych samych klatek plenerowych (SDR: `1800, 2100, 2400, 2700`, HLG: `1800, 2100, 2400`) i garażowych (`30, 120, 240, 360, 480`) względem referencji programowej `FFmpeg Lanczos` z identycznym zrzutem `hud_f*.rgba` oraz skompresowanego strumienia `5 Mbps` HEVC:

| Zestaw (`854×480`) | Wariant | Pre-encode vs FFmpeg Lanczos (`SSIM` / `PSNR` [dB]) | Pre-encode vs GPU Lanczos (`SSIM` / `PSNR` [dB]) | Post-encode `5M` vs Ref Lanczos (`SSIM` / `PSNR` [dB]) | Migotanie czasowe (`f1800..1814`) | HF przestrzenne (`f1800..1814`) | Zgodność `hud_f*.rgba` |
|---|---|---:|---:|---:|---:|---:|---|
| **SDR 8-bit** (`NV12`, `bt709 pc`) | **`box_lanczos`** | **`0.9981`** / **`48.59`** | **`0.9997`** / **`56.94`** | `0.9624` / `32.04` | **`10.1821`** | **`25.5492`** | `identical=True` |
| **SDR 8-bit** | `lanczos` | `0.9984` / `49.21` | *(ref GPU)* | `0.9638` / `32.12` | `10.3383` | `25.9713` | `identical=True` |
| **SDR 8-bit** | `bilinear` | — | — | `0.9362` / `30.10` | `11.4843` | `28.5903` | `identical=True` |
| **HLG 10-bit** (`P010`, `arib-std-b67`) | **`box_lanczos`** | **`0.9991`** / **`52.46`** | **`0.9999`** / **`60.58`** | **`0.9807`** / `39.22` | **`791.63`** *(8b-eq)* | **`1302.47`** *(8b-eq)* | `identical=True` |
| **HLG 10-bit** | `lanczos` | `0.9991` / `53.31` | *(ref GPU)* | `0.9806` / `39.23` | `797.59` *(8b-eq)* | `1317.34` *(8b-eq)* | `identical=True` |
| **HLG 10-bit** | `bilinear` | — | — | `0.9627` / `34.83` | `869.46` *(8b-eq)* | `1438.68` *(8b-eq)* | `identical=True` |

- Na późniejszej sekwencji plenerowej SDR (`f=2690..2704`, gałęzie/znak STOP/ogrodzenie): migotanie czasowe `box_lanczos` wyniosło **`19.0145`** vs `19.3640` (`lanczos`) i `21.1418` (`bilinear`); HF przestrzenne `28.7254` vs `29.5013` (`lanczos`) i `33.4064` (`bilinear`).
- **Kontrola końcowego wariantu produkcyjnego Option B (`8cd36776`, `R16_FLOAT` SDR / `R32_FLOAT` HLG + połączony `SampleLevel` + half-`sin`):** bezpośrednie sprawdzenie surowej powierzchni tła bez HUD (`sc_h_generic_debug_composite_still`, klatka `f=1800` vs `FFmpeg Lanczos -noautorotate`):
  - **SDR `NV12`:** `SSIM All = 0.999510` (`Y:0.999369 U:0.999773 V:0.999813`), `PSNR avg = 56.282 dB` (`y:54.674 u:66.020 v:66.253`)
  - **HLG `P010`:** `SSIM All = 0.999904` (`Y:0.999866 U:0.999979 V:0.999982`), `PSNR avg = 60.347 dB` (`y:58.621 u:76.196 v:76.880`)
- **Kontrola wizualna klatek i wycinków 2× (`*_quad.png`, `*_crops2x.png`):** kostka brukowa, ogrodzenia, drobne gałęzie, kolory HLG/SDR i ostrość elementów HUD bez zauważalnych prążków moiré ani rozmycia; bramka `SSIM >= 0.995` spełniona ze znacznym zapasem.

---

## 5. Walidacja wydajności (`ab_bench` + `supervise` + `ExportQueue`)

Warunki wspólne: Generic D3D11 (`hevc_amf`), profil `Balanced`, VBR `5 Mbps`, pełny HUD, podgląd GPU `on` (`960×540 @ 2 FPS`), `LIVE MUX`, bez wymuszania zegarów i zmian planu zasilania.

### 5.1. Zestawienie zbiorcze przebiegów

| Próba | Rozdz. (`skala`) | Klatki | Exit | Skaler w DLL / Python | `steady_dll` / `steady_gui` [FPS] | `step_p50` / `p95` [ms] | `gpu_lan` `p50/p95` [ms] | `gpu_tot` `p50/p95` [ms] | `encode_send` / `recv` avg [ms] | `vcnclk` avg (`<=450`) | `socclk` / `gfxclk` avg [MHz] | Moc ADLX avg [`W` / `Wh` / `Wh/1000f`] |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---|---|---:|
| `val_480p_box_r1` | `480p` (`4.50×`) | `3000` | `0` | `BOX2X_LANCZOS3` (`adaptive`) | **`48.613`** / **`48.575`** | `15.743` / `31.683` | `1.216` / `4.009` | `4.893` / `13.545` | `11.161` / `7.920` | `784.2` (`20/121`) | `739.3` / `536.7` | `25.12 W` / `0.4434 Wh` / **`0.1478`** |
| `val_480p_lanczos_ab` | `480p` (`4.50×`) | `3000` | `0` | `LANCZOS3` (`forced`) | `39.275` / `39.268` | `29.539` / `32.144` | `3.531` / `8.758` | `7.552` / `16.712` | `16.989` / `7.281` | `690.1` (`57/152`) | `683.1` / `695.6` | `25.12 W` / `0.5512 Wh` / `0.1837` |
| `val_480p_box_r2` | `480p` (`4.50×`) | `3000` | `0` | `BOX2X_LANCZOS3` (`adaptive`) | **`47.722`** / **`47.760`** | `15.606` / `31.564` | `1.324` / `4.252` | `5.290` / `13.063` | `11.408` / `7.957` | `785.1` (`21/122`) | `752.7` / `559.0` | `24.33 W` / `0.4338 Wh` / **`0.1446`** |
| `ctrl_480p_bilinear` *(tło porównawcze)* | `480p` (`4.50×`) | `1500` | `0` | `BILINEAR` (`forced`) | `53.709` / `53.737` | `19.527` / `31.003` | `0.000` / `0.001` | `3.657` / `11.547` | `11.033` / `6.661` | `787.8` *(throttler 52/56)* | `739.6` / `612.7` | — |
| `val_720p_ctrl` *(krótki 300f)* | `720p` (`3.00×`) | `300` | `0` | `LANCZOS3` (`<=3.5`) | `38.463` / `38.305` | `24.986` / `35.967` | `4.024` / `10.268` | `8.706` / `19.720` | `22.110` / `2.278` | `660.1` (`7/15`) | `659.2` / `506.9` | `26.82 W` / `0.0681 Wh` / `0.2270` |
| `val_720p_1500` *(kontrola ustalona)* | `720p` (`3.00×`) | `1500` | `0` | `LANCZOS3` (`<=3.5`) | **`64.714`** / **`64.813`** | `14.968` / `17.266` | `4.045` / `6.734` | `8.931` / `14.631` | `8.214` / `5.482` | **`866.0`** (`0/46`) | `780.0` / `805.8` | `31.00 W` / `0.2145 Wh` / **`0.1430`** |
| `val_1080p_ctrl` | `1080p` (`2.00×`) | `300` | `0` | `LANCZOS3` (`<=3.5`) | `55.256` / `54.797` | `17.601` / `20.080` | `5.761` / `7.495` | `13.730` / `17.743` | `12.650` / `2.775` | `866.0` (`0/11`) | `780.0` / `917.9` | `29.01 W` / `0.0532 Wh` / `0.1773` |
| `val_1080p_to_480p` | `480p` (`2.25×`) | `180` | `0` | `LANCZOS3` (`<=3.5`) | `184.692` / `177.040` | — | `1.722` / `2.048` | `3.962` / `5.224` | `2.698` / `1.436` | `866.0` (`0/2`) | `780.0` / `700.0` | `28.49 W` / `0.0201 Wh` / `0.1117` |
| `val_4k_smoke` | `4K` (`1.00×`) | `120` | `0` | `unscaled` | `29.994` / `30.584` | `29.967` / `48.542` | `0.007` / `0.011` | `23.408` / `35.714` | `22.661` / `1.314` | `732.9` (`3/8`) | `677.9` / `616.0` | `28.99 W` / `0.0489 Wh` / `0.4075` |
| `val_480p_hlg_box` *(HLG 10-bit)* | `480p` (`4.50×`) | `1000` | `0` | `BOX2X_LANCZOS3` (`Main 10`) | **`52.196`** / **`52.166`** | `17.928` / `29.102` | `1.669` / `4.322` | `5.999` / `16.412` | `0.770` / `17.516` | `617.8` (`19/38`) | `634.8` / `692.0` | `27.14 W` / `0.1573 Wh` / `0.1573` |

*Uwaga: `amf_wait_p50` w kolumnie natywnej `frames.csv` raportuje `0.0 ms`, ponieważ w `Generic D3D11` synchroniczny czas oczekiwania/wysyłki do `hevc_amf` zawiera się w `encode_send_ms` / `encode_receive_ms` (`11.16–11.41 ms` dla `box_lanczos` vs `16.99 ms` dla pełnego `lanczos`). W wariancie `Option B` prefiltr jest włączony bezpośrednio w pass `PS_HY`/`PS_HUV`, więc łączny czas GPU `(prefilter + Lanczos H + Lanczos V)` raportowany jest jako `gpu_lanczos_p50 = 1.22–1.32 ms`.*

### 5.2. FPS co 250 klatek

| Próba | 0–250 | 250–500 | 500–750 | 750–1000 | 1000–1250 | 1250–1500 | 1500–1750 | 1750–2000 | 2000–2250 | 2250–2500 | 2500–2750 | 2750–3000 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `val_480p_box_r1` | 40.49 | 49.72 | 48.09 | 51.29 | 51.08 | 45.87 | 50.76 | 47.10 | 45.96 | 49.71 | 46.80 | 51.68 |
| `val_480p_lanczos_ab` | 34.14 | 38.36 | 39.84 | 40.94 | 39.94 | 39.05 | 38.86 | 38.28 | 38.72 | 40.10 | 38.78 | 36.24 |
| `val_480p_box_r2` | 41.35 | 49.57 | 48.52 | 49.45 | 50.15 | 45.56 | 49.33 | 44.47 | 47.56 | 47.65 | 46.14 | 51.28 |
| `val_480p_hlg_box` | 45.16 | 49.63 | 57.05 | 50.92 | — | — | — | — | — | — | — | — |

### 5.3. Kolejka `ExportQueue` (`480p → 1080p → 480p`) i integralność strumieni

- Uruchomiono kolejkę `AppController + MainWindow + ExportQueue` z izolowanymi danymi użytkownika (`3 × 120` klatek, `5 Mbps`, `Balanced`, pełny HUD, podgląd GPU, LIVE MUX):
  1. `job_1_480p.mp4` → `selected=box_lanczos` → `BOX2X_LANCZOS3` (`854×480`)
  2. `job_2_1080p.mp4` → `selected=lanczos` → `LANCZOS3 (2-pass)` (`1920×1080`)
  3. `job_3_480p.mp4` → `selected=box_lanczos` → `BOX2X_LANCZOS3` (`854×480`)
- Weryfikacja `os.environ["SC_H_GENERIC_SCALER"]` oraz Win32 `GetEnvironmentVariableW` przed kolejką, pomiędzy zadaniami 1 i 2 oraz po zakończeniu kolejki: stan czysty (`None` / `(False, None)` — zero wycieku pomiędzy zadaniami).
- Polecenie dodania do kolejki nie uruchamiało automatycznie eksportu (`q.is_running == False`).
- Weryfikacja `ffprobe` wszystkich 9 plików z przebiegów walidacyjnych oraz 3 plików kolejki: dokładna liczba klatek wideo i pakietów, ściśle rosnące `PTS` i `DTS` (`pts_strict_inc=True`, `dts_strict_inc=True`), obecny strumień audio `AAC LC LIVE MUX` o dopasowanym czasie trwania, zachowane metadane koloru i obrotu (`rot=-180`, dla HLG `Main 10`, `yuv420p10le`, `arib-std-b67`), oraz **`0` pośrednich plików audio** (`.wav`/`.aac`/`.m4a`/`.pcm`/`.mp3`) w całym obszarze testowym.

### 5.4. Ukierunkowane testy jednostkowe (`pytest`)

- Polecenie: `python -m pytest tests/test_p10_59l10b_box_lanczos.py tests/test_p10_59l10a_generic_adaptive_scaler.py tests/test_generic_d3d11_selection.py tests/test_generic_d3d11_abi_compat.py tests/test_p10_53e_generic_sdr10.py tests/test_runtime_release_provisioning.py tests/test_p10_59l_license_compliance.py tests/test_generic_stage_timing.py -q`
- Wynik po końcowej edycji: **`117 passed, 1 skipped in 34.50s`** (`test_backup_dll_is_abi_v1_and_detected` pominięty z powodu braku opcjonalnej kopii DLL ABI v1 w repozytorium).

---

## 6. Zakres zmienionych plików

- `src/native/generic/d3d11_generic/sc_h_d3d11_generic.cpp` — obsługa `box_lanczos` (`SC_H_GENERIC_BOX_PREFILTER`, połączony sprzętowy box `2×` + `Lanczos-3`, half-`sin`, `R16_FLOAT`/`R32_FLOAT`, alokacja jednorazowa, dynamiczny promień i obsługa `NV12`/`P010` i wymiarów nieparzystych)
- `src/ffmpeg/generic_d3d11_exporter.py` — reguła `box_lanczos` (`> 3.5` na `AMD gfx90c`), metadane prefiltru, izolacja środowiskowa
- `runtime/runtime_manifest.json`, `SOURCE_PROVENANCE_MANIFEST.json`, `tools/build_portable_release.py` — lokalne piny SHA-256 (`8cd36776...`) i rozmiaru (`120320` B) nowej DLL
- `tests/test_runtime_release_provisioning.py`, `tests/test_p10_59l_license_compliance.py`, `tests/test_p10_59l10a_generic_adaptive_scaler.py`, `tests/test_p10_59l10b_box_lanczos.py` — walidacja polityki, izolacji, manifestów i ABI
- `runtime/generic/bin/sc_h_d3d11_generic.dll` *(gitignored; spakowany poza repozytorium wraz z kopią rollback `1.19.0`)*

---

## 7. Ograniczenia, nieprzetestowane obszary i ryzyko regresji

- **Stanowiska `NOT TESTED`:** NVIDIA (NVENC), Intel (QSV/iGPU) oraz pozostałe układy AMD inne niż `gfx90c` (`0x1002:0x15e7`), pełny pakiet `pytest`, wielominutowe eksporty produkcyjne — oznaczono jako **`NOT TESTED`**.
- **Dlaczego nie osiągnięto `65–70 FPS` w bieżących pomiarach:** na aktywnym środowisku z pulpitem (`~1.5 GB` zajętego VRAM przed startem, `adl_throttler` aktywny na większości próbek) nawet bezkosztowy skaler `bilinear` osiągnął tylko `53.71 FPS`, ponieważ APU przy małym obciążeniu kolejki 3D (`~33%`) obniża okresowo zegary `vcnclk`/`socclk`. Mimo to `box_lanczos` przyniósł realny zysk **`+21.5%..+23.8%` FPS** i wyeliminował spadki do `32–39 FPS`, nie tracąc jakości obrazu (`SSIM >= 0.9981`).
- **Ryzyko regresji:** niskie — dla innych GPU i rozdzielczości `720p`/`1080p`/`4K` aktywna pozostaje dotychczasowa ścieżka `LANCZOS3` / `unscaled`, publiczne ABI v2 i 17 eksportów nie zmieniły się, `APP_VERSION` pozostaje `1.19.0`, a powrót do oryginalnej DLL `1.19.0` (`8bb2a2a8`) jest zachowany.
