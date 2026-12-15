# SportCamHUD 1.19.0 — P10.59L10c: Końcowa akceptacja Box-Lanczos (`box_lanczos`) dla Generic D3D11

- **Data:** 2026-12-15
- **Decyzja końcowa:** **`GO` (`PASS` — akceptacja `box_lanczos` oraz utrzymanie FP16/`sin(3t)` dla L10b)**
- **Baza publiczna (`1.19.0`):** `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`origin/main`)
- **Końcowy commit lokalny (`main`):** `8ddd9251c45e62638e585a977096b885bbb52648` (`P10.59L10b: GPU 2x box-prefilter + Lanczos-3 scaler for Generic D3D11`)
- **Nowa DLL Generic (`runtime/generic/bin/sc_h_d3d11_generic.dll`):**
  - Rozmiar: `120320` B
  - SHA-256: `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
- **Stara DLL `1.19.0` (rollback):**
  - Rozmiar: `116736` B
  - SHA-256: `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`
- **Platforma testowa:** AMD Ryzen 7 7730U (`AMD Radeon (TM) Graphics`, `vendor=0x1002`, `device=0x15e7` / `5607`, Barcelo / `gfx90c`, sterownik `31.0.21925.1001`), Windows 11, Python `3.14`, plan zasilania `Wysoka wydajność` (`8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c`, niezmieniany)
- **Paczka transferowa:**
  - Sieć domowa (`Z:`): `Z:\SportCamHUD-P10_59L10C-validation` (`\\192.168.1.3\_dev\SportCamHUD-P10_59L10C-validation`, lokalnie `C:\_DEV\SportCamHUD-P10_59L10C-validation`)
  - Transfer standalone dla `DELLUCK` (bez udziałów sieci domowej): `C:\_DEV\SportCamHUD-P10_59L10C-delluck-standalone.zip` (`154076` B, SHA-256 `e3e4a68ad6607c17b9fbbecf77212fba2bd36c0875fb99431d9e78e0fc9a6b13`)
  - Bundle Git (`cb3b6fc..8ddd9251`): `SportCamHUD-cb3b6fc-to-8ddd9251.bundle` (SHA-256 `c4fef41077d8064baf8d2dcb7c9a50ca3f8a32beb33e68f0cf01c0c0cfb3fe3d`)

---

## 1. Przygotowanie i integralność środowiska

- Wykonano `git fetch origin`; lokalny `main` pozostaje na `8ddd9251c45e62638e585a977096b885bbb52648` (`[ahead 2]` względem `origin/main` `cb3b6fc6`).
- Zabezpieczono niezależną kopię danych użytkownika (`APPDATA`, `LOCALAPPDATA`, `def_layout.json` oraz diff working tree) w izolowanym katalogu backupu przed testami; SHA-256 `def_layout.json` przed i po testach pozostał identyczny (`cd7f8490986fab901f4ae2aef10f5fd40eed571aa0353a151de89d0acbf2d435`).
- Wszystkie testy eksportu wykonano z izolacją zmiennych `APPDATA` / `LOCALAPPDATA` (z kopią read-only istniejącego cache map i fontów użytkownika), bez modyfikacji kodu, DLL, FFmpeg, libmpv i `APP_VERSION` (`1.19.0`).

---

## 2. Kontrola warunków wydajności (`~70 FPS` w L10/L10a vs `53.71 FPS` w L10b)

Zbadano dane telemetryczne `supervise.json` / `generic_stats.json` / `frames.csv` z L10 (`iso_480p_bilinear = 69.36 FPS`, `ver_480p_realgui_bilinear = 69.71 FPS`), L10a (`val_480p_optin_bil_r1 = 61.02 FPS`, `r2 = 70.86 FPS`), L10b (`ctrl_480p_bilinear = 53.71 FPS`) oraz bieżący stan stanowiska (bez zamykania aplikacji użytkownika i bez wymuszania zegarów):

1. **Obciążenie w tle, pamięć i temperatury:**
   - Aktywne aplikacje pulpitu (`msedgewebview2`, `Taskmgr`, `deluge`, `chrome`, `RustDesk`) utrzymywały ~`15–20%` obciążenia CPU systemu w tle i `~1.95–2.07 GB` bazowego VRAM (`~6.97 GB` wolnej pamięci RAM przy `18.45 GB` budżetu VRAM).
   - **Zajęty VRAM (`~1.5–2.2 GB`) NIE powoduje throttlingu:** w nowym biegu kontrolnym L10c `final_480p_bilinear` osiągnął **`73.880 FPS`** przy `win_gpu_dedicated_max_mb = 2202.9 MB` (wyższym niż `1504.6 MB` w `L10b_ctrl_bil`).
2. **Rzeczywiste znaczenie aktywnych flag ADLX/ADL `throttler_status`:**
   - Sensor ADL `PMLog` nr `35` (`throttler_status`) przyjmuje wyłącznie wartości `0` lub `1` (`bit 0`). Już w całkowitym spoczynku pulpitu (`5%` GPU 3D, `18–22 W` ASIC, `59–65°C` edge, `63–70°C` CPU) flaga przełącza się `0 <-> 1` (na APU Renoir/Barcelo `gfx90c` bit `0` odzwierciedla normalną kontrolę budżetu STAPM/PPT SMU, a nie awaryjny throttling termiczny).
   - Udział próbek `throttler_status != 0` był niemal identyczny zarówno w szybkich biegach `~70 FPS`, jak i w `53.71 FPS`:
     - `L10_iso_bil` (`69.36 FPS`): `69/84` (`82.1%`)
     - `L10_ver_bil` (`69.71 FPS`): `82/90` (`91.1%`)
     - `L10a_bil_r2` (`70.86 FPS`): `72/84` (`85.7%`)
     - `L10b_ctrl_bil` (`53.71 FPS`): `52/56` (`92.9%`)
     - `L10c final_480p_bilinear` (`73.88 FPS`): `74/80` (`92.5%`, max CPU `85°C`, edge `77°C`)
   - Tym samym `adl_throttler_nonzero_samples` **nie wyjaśnia** różnicy `53.71 FPS` vs `70 FPS`.
3. **Rzeczywista przyczyna `53.71 FPS` w `L10b_ctrl_bil`:**
   - `L10b_ctrl_bil` był krótszym biegiem `1500` klatek (`29.04 s` okna kodowania) na przejściowej DLL `build_iso` (`Option A`), w którym w pierwszej połowie wystąpiło **`9/56` (`16.1%`) spadków `vcnclk <= 450 MHz` (`400 MHz`)** oraz `5/56` spadków `socclk <= 450 MHz` (`vcnclk_avg = 787.8 MHz`), a zajętość VCN wynosiła średnio tylko `70.4%` zamiast `88–94%`, przesuwając rozkład `step_ms` z `14 ms + 2 ms` na `18–22 ms` (`encode_send_ms = 11.03 ms` vs `5.97–7.20 ms`).
   - Jest to ta sama niestabilność rozruchowa bistabilnego układu SMU/VCN z synchronicznym `hevc_amf` (`amf_ring=0`), którą zaobserwowano również w `L10a_bil_r1` (gdzie przez pierwsze `750` klatek FPS wynosił `48–58`, zanim potok ustabilizował się na `67–68 FPS`), spotęgowana krótszym oknem (`1500` vs `3000` klatek) i chwilowym obciążeniem tła.

---

## 3. Końcowy test porównawczy (`3 × 3000` klatek, identyczne warunki)

Warunki wspólne: ten sam materiał źródłowy `4K → 480p` (`854×480`, `30000/1001` fps, `-180°`), `HEVC SDR` (`BT.709 pc`, `Main 8-bit`), `Balanced`, VBR `5 Mbps` (`max=6250 kbps`), pełny HUD (`def_layout.json`, 17 wskaźników), podgląd GPU `on` (`960×540 @ 2 FPS`), `LIVE MUX` (`audio=copy`, zero pośrednich plików audio), `SC_H_GENERIC_GPU_TIMING=1`, odizolowany cache map i fontów.

### 3.1. Zestawienie główne (`3000` klatek)

| Próba | Skaler w Python / DLL | Exit | Wall [s] | `steady_dll` / `steady_gui` [FPS] | `step` `p50/p95` [ms] | `gpu_lanczos` `p50/p95` [ms] | `gpu_comp` `p50/p95` [ms] | `gpu_total` `p50/p95` [ms] | `vcnclk` avg (`<=450`) | `socclk` / `gfxclk` avg [MHz] | `3D` / `VCN` [%] | ADLX avg [`W` / `Wh` / `Wh/1000f`] |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|---|
| `final_480p_lanczos` | `lanczos` (`forced`) / `LANCZOS3` | `0` | `109.9` | `37.777` / `37.790` | `24.730` / `36.498` | `4.582` / `12.864` | `1.115` / `3.930` | `7.886` / `21.428` | `621.4` (`78/158`) | `654.1` / `618.9` | `43.5` / `60.4` | `28.51 W` / `0.6580 Wh` / `0.2193` |
| `final_480p_box_lanczos` | `box_lanczos` (`auto`) / `BOX2X_LANCZOS3` | `0` | **`75.7`** | **`52.377`** / **`52.382`** | `17.221` / `31.363` | **`1.657`** / **`5.947`** | `0.605` / `2.595` | **`4.140`** / **`11.866`** | **`809.7`** (`13/113`) | `755.0` / `626.5` | `34.4` / `70.4` | `27.28 W` / `0.4492 Wh` / **`0.1497`** |
| `final_480p_bilinear` | `bilinear` (`forced`) / `BILINEAR` | `0` | `59.6` | `73.880` / `73.887` | `15.027` / `25.407` | `0.000` / `0.001` | `0.486` / `1.326` | `2.576` / `8.454` | `860.2` (`1/80`) | `778.7` / `467.3` | `33.6` / `93.5` | `27.61 W` / `0.3268 Wh` / `0.1089` |

**Zysk `box_lanczos` względem pełnego `lanczos`:**
- **`+38.6%` steady FPS** (`37.777 → 52.377 FPS`), **`-31.1%` czasu całkowitego** (`109.9 s → 75.7 s`).
- **`2.77×` szybsze skalowanie GPU `p50`** (`4.582 → 1.657 ms`) i **`1.90×` mniejszy `gpu_total_p50`** (`7.886 → 4.140 ms`).
- **Redukcja spadków `vcnclk <= 450 MHz` z `49.4%` (`78/158`) do `11.5%` (`13/113`)**, a `socclk <= 450 MHz` z `28.5%` (`45/158`) do `5.3%` (`6/113`).
- **`-31.7%` energii na 1000 klatek** (`0.2193 → 0.1497 Wh / 1000f`).
- Weryfikacja `ffprobe` wszystkich 3 plików: dokładnie `3000` klatek (`854×480`, `yuvj420p`, `bt709`, `rotation=-180`, `duration=100.100s`), strumień audio AAC `LIVE MUX` (`100.096s`), brak błędów kolejki i synchronizacji.

### 3.2. FPS w przedziałach co 250 klatek (`0..3000`)

| Próba | 0–250 | 250–500 | 500–750 | 750–1000 | 1000–1250 | 1250–1500 | 1500–1750 | 1750–2000 | 2000–2250 | 2250–2500 | 2500–2750 | 2750–3000 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `final_480p_lanczos` | 28.41 | 37.08 | 35.55 | 36.86 | 36.96 | 39.32 | 38.92 | 39.46 | 38.19 | 37.57 | 38.23 | 38.39 |
| `final_480p_box_lanczos` | 45.37 | 53.82 | 53.87 | 55.01 | 56.36 | 51.02 | 54.22 | 53.15 | 51.39 | 47.68 | 47.67 | 48.71 |
| `final_480p_bilinear` | 67.12 | 76.34 | 75.43 | 75.74 | 76.75 | 73.04 | 72.32 | 72.50 | 71.87 | 73.27 | 71.01 | 60.69 |

---

## 4. Kontrola regresji starego Lanczos oraz współrzędnych prefiltru

### 4.1. Wpływ optymalizacji `sin(3t)` i FP16 w L10b na dotychczasową ścieżkę Lanczos

Audyt `src/native/generic/d3d11_generic/sc_h_d3d11_generic.cpp` potwierdza:
- Tożsamość trygonometryczna `lanczos3()` (`sin(3t) = sin(t)*(3 - 4*sin²(t))`) jest współdzielona przez `LANCZOS3` oraz `BOX2X_LANCZOS3`.
- Bufor pośredni `TmpY`/`TmpUV` w formacie `DXGI_FORMAT_R16_FLOAT` / `DXGI_FORMAT_R16G16_FLOAT` dla 8-bit SDR (`main10 == 0`) znajduje się wewnątrz `if (p->lanczos)`, więc dotyczy zarówno `box_lanczos`, jak i dotychczasowego `lanczos` (ścieżka 10-bit `main10 == 1` zachowuje `R32_FLOAT` / `R32G32_FLOAT`).

### 4.2. Porównanie oryginalnej DLL `1.19.0` (`8bb2a2a8`) vs nowej DLL L10b (`8cd36776`) — po `300` klatek

Testy wykonano w izolowanym środowisku przez `SC_H_GENERIC_DLL_OVERRIDE` (bez podmiany instalacji użytkownika) ze zrzutem surowych powierzchni sprzed kompresji (`SC_H_GENERIC_DEBUG_DUMP_DIR`) na klatkach `0, 120, 240, 290`:

| Zestaw | DLL | Exit | `steady_dll` / `steady_gui` [FPS] | `step_p50` [ms] | `gpu_lanczos_p50` / `gpu_total_p50` [ms] | Pre-encode `L10b vs 1.19.0` (`f=0, 120, 240, 290`) |
|---|---|---:|---:|---:|---:|---|
| `1080p → 480p` (`854×480`) | `1.19.0` (`8bb2a2a8`) | `0` | `150.504` / `153.735` | `6.647` | `2.192` / `4.385` | *(referencja)* |
| `1080p → 480p` (`854×480`) | `L10b` (`8cd36776`) | `0` | `151.891` / `150.971` | `6.221` | `2.571` / `4.883` | `max_diff=1` LSB, `y_mae=0.0265–0.0285`, `uv_mae=0.0123–0.0200`, **`SSIM=0.999775–0.999809`**, **`PSNR=64.05–64.75 dB`**, `hud_identical=True` |
| `4K → 1080p` (`1920×1080`) | `1.19.0` (`8bb2a2a8`) | `0` | `53.683` / `53.470` | `16.994` | `7.352` / `14.760` | *(referencja)* |
| `4K → 1080p` (`1920×1080`) | `L10b` (`8cd36776`) | `0` | **`59.129`** / **`58.828`** (`+10.1%`) | `16.313` | **`6.549`** / **`13.445`** | `max_diff=1` LSB, `y_mae=0.0295–0.0410`, `uv_mae=0.0081–0.0138`, **`SSIM=0.999708–0.999750`**, **`PSNR=63.09–64.33 dB`**, `hud_identical=True` |

Wniosek: `sin(3t)` i FP16 dla 8-bit SDR nie powodują żadnej regresji wizualnej (`max_diff = 1` jednostka 8-bit, `PSNR > 63 dB`, `SSIM >= 0.9997`), a na `4K → 1080p` przyspieszają także standardowy `LANCZOS3` o `+10.1%` (`53.68 → 59.13 FPS`) dzięki mniejszemu ruchowi VRAM dla `TmpY`/`TmpUV`.

### 4.3. Współrzędne prefiltru dla obrotu `90°/270°` i nietypowych wymiarów YUV 4:2:0

- **Obrót `90°/270°` w Pythonie:** `resolve_generic_scaler` prawidłowo zamienia osie (`eff_src_w, eff_src_h`) przy `rotation in (90, 270)` (np. `3840×2160 @ 90° → 480×854` wyznacza `prefilter=1080×1920`). Jednocześnie `plan_generic_export` dopuszcza w Generic D3D11 obrót `0°` lub `180°` (dla `90°/270°` w kontenerze bezpiecznie kieruje na ścieżkę CPU x265).
- **Bezpośrednia weryfikacja GPU (`sc_h_d3d11_generic.dll`, `box_lanczos` vs `lanczos`, pre-encode `NV12`):**
  - Pionowy strumień `2160×3840 → 480×854` (`prefilter 1080×1920 [uv 540×960]`): `SSIM=0.999606`, `PSNR=55.70 dB`, `y_mae=0.0755`, `uv_mae=0.1317`.
  - Nieparzysta szerokość chrominancji `1002×564 → 250×140` (`prefilter 501×282 [uv 251×141]`): `SSIM=0.999687`, `PSNR=52.15 dB`, `y_mae=0.1279`, `uv_mae=0.3014`.
  - Nieparzysta szerokość i wysokość chrominancji `1922×1082 → 480×270`: `SSIM=0.998343`, `PSNR=52.44 dB`, `y_mae=0.0909`, `uv_mae=0.2157`.
  - Wymiar spoza wielokrotności 16 (`2704×1520 → 676×380`, GoPro 2.7K): `SSIM=0.999779`, `PSNR=52.83 dB`, `y_mae=0.0770`, `uv_mae=0.2120`.
- Brak artefaktów brzegowych, przesunięć chrominancji ani błędów dostępu poza zakres.

---

## 5. Testy jednostkowe, manifesty i pochodzenie źródeł

- **Ukierunkowany `pytest` (bez pełnego pytest):**
  - `117 passed, 1 skipped in 27.97s` (`test_p10_59l10b_box_lanczos.py`, `test_p10_59l10a_generic_adaptive_scaler.py`, `test_generic_d3d11_selection.py`, `test_generic_d3d11_abi_compat.py`, `test_p10_53e_generic_sdr10.py`, `test_runtime_release_provisioning.py`, `test_p10_59l_license_compliance.py`, `test_generic_stage_timing.py`).
- **Offline provisioning check (`python tools/provision_runtime.py --check --no-download`):** `provision: OK` dla wszystkich składników (`common`, `amd`, `generic`, `app`).
- **Spójność pinów i uwaga o pochodzeniu/URL przed przyszłym wydaniem:**
  - Piny SHA-256 (`8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`) i rozmiar (`120320` B) są spójne w `runtime/runtime_manifest.json`, `SOURCE_PROVENANCE_MANIFEST.json`, `tools/build_portable_release.py` oraz testach.
  - **Ważne dla transferu offline:** w `runtime/runtime_manifest.json` pole `download_url` dla `generic/bin/sc_h_d3d11_generic.dll` wskazuje jeszcze na historyczne wydanie `1.19.0` (`sc-h-d3d11-generic-p10-59e2-8bb2a2a8`), ponieważ w tym zadaniu nie publikujemy nowego release. Skrypt aktualizacyjny w paczce instaluje nową DLL bezpośrednio z paczki transferowej z weryfikacją SHA-256 i **nigdy** nie pobiera archiwum z historycznego `download_url`.
  - Uwaga porządkowa do kolejnego wydania: `SOURCE_PROVENANCE_MANIFEST.json` ma jeszcze historyczne `native_source_snapshot: e2a313c9...` (z P10.59E2), podczas gdy faktyczny kod źródłowy L10b znajduje się w repozytorium na commicie `8ddd9251c45e62638e585a977096b885bbb52648`.

---

## 6. Paczka transferowa i weryfikacja aktualizacji/rollbacku

- **Katalog paczki (sieć domowa przez `Z:`):** `Z:\SportCamHUD-P10_59L10C-validation` (`C:\_DEV\SportCamHUD-P10_59L10C-validation`)
- **Archiwum standalone dla `DELLUCK` (bez `Z:`):** `C:\_DEV\SportCamHUD-P10_59L10C-delluck-standalone.zip` (`SHA-256: e3e4a68ad6607c17b9fbbecf77212fba2bd36c0875fb99431d9e78e0fc9a6b13`)
- **Zawartość paczki:**
  - `SportCamHUD-cb3b6fc-to-8ddd9251.bundle` (`SHA-256: c4fef41077d8064baf8d2dcb7c9a50ca3f8a32beb33e68f0cf01c0c0cfb3fe3d`, `cb3b6fc6..8ddd9251`)
  - `runtime/generic/bin/sc_h_d3d11_generic.dll` (`SHA-256: 8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`, gotowa binarka — brak potrzeby przebudowy na stanowiskach)
  - `rollback/sc_h_d3d11_generic.dll.1.19.0` (`SHA-256: 8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`)
  - `manifests/` (`runtime_manifest.json`, `SOURCE_PROVENANCE_MANIFEST.json`, `ffmpeg_runtime_manifest.json`, `ffmpeg_runtime_pascal_manifest.json`)
  - `Apply_P10_59L10C_Validation.ps1` i `Rollback_P10_59L10C.ps1`
  - `SHA256SUMS.txt` (`SHA-256: ae3d4c63c5bfc5f592727bdb3970cac96243f772dd25671956ada2f05e257dbc`) i `README_VALIDATION.md`
- **Próba na izolowanym klonie `cb3b6fc6` (z symulowanym zmodyfikowanym `def_layout.json` i starą DLL `8bb2a2a8`):**
  - `Apply_P10_59L10C_Validation.ps1` wykonał fast-forward do `8ddd9251`, zachował `def_layout.json` (`LAYOUT_PRESERVED=True`), zainstalował `8cd36776`, zaliczył `provision_runtime.py --check --no-download --vendors generic` oraz test ABI v2 (`ABI_OK ... 9.0.1-SportCamHUD-P10.59L3`).
  - `Rollback_P10_59L10C.ps1` przywrócił `8bb2a2a8` i `cb3b6fc6` przy nienaruszonym `def_layout.json` (`LAYOUT_PRESERVED=True`).

---

## 7. Kryterium akceptacji, ograniczenia i ryzyko regresji

- **Ocena kryteriów akceptacji:**
  - Jakość potwierdzona w L10b (`SSIM >= 0.9981` SDR, `0.9991` HLG): **`PASS`**
  - Powtarzalny wzrost wydajności względem pełnego Lanczos (`37.78 → 52.38 FPS`, `+38.6%`, `-31.7%` energii/1000f): **`PASS`**
  - Brak regresji pozostałych rozdzielczości (`1080p → 480p`, `4K → 1080p`, nietypowe wymiary, obrót): **`PASS`**
  - Brak błędów kolorów, HUD, synchronizacji i kolejki: **`PASS`**
  - Brak kolejnej rozbudowy AMF: spełnione.
- **Stanowiska `NOT TESTED`:** NVIDIA (NVENC), Intel (QSV/iGPU) oraz pozostałe GPU AMD poza `gfx90c` (`0x1002:0x15e7`), pełny pakiet `pytest` oraz wielominutowe eksporty produkcyjne pozostają `NOT TESTED` (przekazane paczką transferową do walidacji krzyżowej).
- **Ryzyko regresji:** niskie — dla obcych GPU i pozostałych rozdzielczości (`720p`, `1080p`, `4K`, `1080p → 480p`) zachowana jest dotychczasowa ścieżka `LANCZOS3` / `unscaled`, publiczne ABI v2 i 17 eksportów nie uległy zmianie, a rollback do `1.19.0` (`8bb2a2a8`) jest zweryfikowany.
