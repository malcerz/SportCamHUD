# SportCamHUD 1.19.0 — P10.59L10a: Adaptacyjne skalowanie Generic D3D11 (ocena jakości i bezpieczny wybór per zadanie)

- **Data:** 2026-12-15
- **Wersja bazowa:** `1.19.0`, commit `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`main`)
- **Platforma testowa:** AMD Ryzen 7 7730U (`AMD Radeon (TM) Graphics`, `vendor=0x1002`, `device=0x15e7` / `5607`, Barcelo / `gfx90c`, sterownik `31.0.21925.1001`), Windows 11, Python `3.14.7`
- **Materiały badawcze (niekanoniczne):**
  - SDR: `<INPUT_SDR_VIDEO>.mp4` (`3840x2160`, HEVC Main 8-bit `yuvj420p`, `bt709`, `pc`, `30000/1001` fps, `49714` klatek, obrót `-180°`) + `<INPUT_SDR_FIT>.fit` + `def_layout.json` (17 wskaźników)
  - HLG (dodatkowa kontrola koloru/jakości): `<INPUT_HLG_VIDEO>.mp4` (`3840x2160`, HEVC Main10 `yuv420p10le`, `bt2020nc / arib-std-b67 / bt2020`, `pc`, `30000/1001` fps, `5225` klatek, obrót `-180°`, GPMF)
  - `1080p → 480p`: `<SAMPLE_1080P>.mp4` (`1920x1080`, `255` klatek, obrót `-180°`, wygenerowane z `<INPUT_SDR_VIDEO>.mp4`)
- **Stan runtime i konfiguracji:**
  - `APP_VERSION` bez zmian (`1.19.0`), brak zmian FFmpeg/libmpv/AMF/zarządzania energią Windows, brak przebudowy DLL (`sc_h_d3d11_generic.dll` SHA-256 `8BB2A2A8D26EB4DE7898B4361688A83E1BA9DB8C5482C8BE25209B01EE90FC73`).
  - `def_layout.json` SHA-256 `CD7F8490986FAB901F4AE2AEF10F5FD40EED571AA0353A151DE89D0ACBF2D435` (zabezpieczony niezależnym backupem przed i zweryfikowany po testach).

---

## 1. Podsumowanie decyzji i wyniku końcowego

- **Ocena jakości obrazu (bramka jakościowa):** Nieprefiltrowane sprzętowe `Bilinear` (`MipLevels = 1`, próbkowanie `2×2` przy redukcji `4.5×` dla `4K → 480p` oraz `3.0×` dla `4K → 720p`) powoduje **istotną degradację jakości obrazu i efektywności kompresji**:
  - Pre-encode (powierzchnie `NV12`/`P010` przed enkoderem): spadek PSNR względem referencji FFmpeg Lanczos o **`-14.59 dB`** (`480p SDR`), **`-16.41 dB`** (`480p HLG`), **`-12.75 dB`** (`720p SDR`) i **`-12.46 dB`** (`720p HLG`), oraz o **`-5.6` do `-6.6 dB`** nawet względem idealnego filtra pudełkowego (`area`).
  - Post-encode (`5 Mbps` VBR HEVC): spadek SSIM o **`-0.0276`** (`0.9638 → 0.9362`, `-2.02 dB`) dla `480p SDR`, **`-0.0179`** (`-4.40 dB`, skok `qp_avg` z `25.81` do **`28.66`**, tj. `+2.85 QP` przy tym samym bitrate!) dla `480p HLG` oraz `-2.47 dB` dla `720p SDR`.
  - Aliasing: wzrost migotania czasowego (`temporal flicker`) o **`+9.2%` do `+11.1%`** oraz energii wysokich częstotliwości przestrzennych o **`+10.1%` do `+13.2%`** na scenach plenerowych (`480p`), widoczne prążki moiré na kostce brukowej/pasach oraz poszarpane drobne gałęzie drzew.
- **Zastosowanie zasady jakościowej:** Zgodnie z regułą zadania (*„Jeżeli Bilinear powoduje istotną degradację obrazu, nie wdrażaj go jako domyślnego. Zaproponuj wydajny box-prefilter lub skalowanie wieloetapowe jako kolejny wariant”* oraz *„Nie wymuszaj osiągnięcia tego celu kosztem poprawności obrazu”*), **nie wdrożono nieprefiltrowanego `Bilinear` jako domyślnego skalera** dla `scale > 2.5` (tryb domyślny zachowuje `LANCZOS3` poprzez bramkę jakościową).
- **Co wdrożono w Pythonie (bez przebudowy DLL):**
  1. Pełna infrastruktura wyboru skalera na podstawie **rzeczywistych wymiarów źródła i wyjścia** z uwzględnieniem orientacji (`90°/270°`), proporcji obrazu i obu osi (`compute_effective_scale_factors`, `resolve_generic_scaler` w `src/ffmpeg/generic_d3d11_exporter.py`).
  2. Ścisłe ograniczenie reguły adaptacyjnej do badanego układu **AMD `gfx90c` (`vendor=0x1002`, `device=0x15e7`)** — brak wpływu na NVIDIA, Intel oraz inne GPU AMD.
  3. **Izolacja per zadanie (zero globalnej mutacji środowiska):** `_scoped_generic_scaler_env` pod blokadą `_GENERIC_SCALER_OPEN_LOCK` ustawia `SC_H_GENERIC_SCALER` wyłącznie na czas wywołania `sc_h_generic_pipeline_open()` i przywraca w `finally:` dokładny stan `os.environ` oraz Win32/CRT (`GetEnvironmentVariableW` / `SetEnvironmentVariableW`), eliminując wyciek między zadaniami w kolejce `ExportQueue`.
  4. Zachowano jawne wymuszenie (`SC_H_GENERIC_SCALER=bilinear|lanczos`, `TELEM_GENERIC_SCALER`) oraz tryb diagnostycznego opt-in dla reguły `> 2.5` (`SC_H_GENERIC_SCALER=auto_bilinear` / `SC_H_GENERIC_ALLOW_BILINEAR_ADAPTIVE=1`), udowadniając pełne działanie przełączania per zadanie i osiągnięcie `~61–71 FPS` w trybie opt-in `bilinear`.
- **Status końcowy:** **`PARTIAL`** — architektura per-zadaniowego wyboru i izolacji w Pythonie, testy jednostkowe, izolacja kolejki oraz ocena jakościowa są **`PASS`**, natomiast produkcyjny cel `65–70 FPS` dla `480p` bez utraty jakości wymaga kolejnego etapu z przebudową shaderów DLL (**`2×` box-prefilter + `Lanczos-3`** w P10.59L10b; w tym zadaniu celowo wstrzymano domyślny `bilinear`, aby nie degradować obrazu). Jednocześnie `720p` na domyślnym `Lanczos-3` osiągnęło stabilne **`65.04 FPS`** (`0/45` spadków VCN).

---

## 2. Ocena jakości obrazu (`Lanczos-3` vs `Bilinear`, pre-encode i post-encode)

Powierzchnie sprzed kodowania (`composite_f*.nv12` / `.p010` oraz `hud_f*.rgba`) zebrano wprost z `sc_h_d3d11_generic.dll` przez `SC_H_GENERIC_DEBUG_DUMP_DIR` na tych samych klatkach wyjściowych, a następnie porównano wobec referencji programowej FFmpeg (`-noautorotate`, `scale=flags=lanczos+accurate_rnd+full_chroma_int:in_range=full:out_range=full` oraz `flags=area`, z nałożonym dokładnie tym samym zrzutem `hud_f*.rgba`), oraz wobec skompresowanych plików `export.mp4` (`5 Mbps` VBR HEVC).

### 2.1. Metryki ilościowe SSIM / PSNR (klatki plenerowe: SDR `1800, 2100, 2400, 2700`; HLG `1800, 2100, 2400`)

| Zestaw | Skala | Wariant | Pre-enc vs FFmpeg Lanczos (`SSIM` / `PSNR` [dB]) | Pre-enc vs FFmpeg Area (`SSIM` / `PSNR` [dB]) | Pre-enc Bil vs Lan (`SSIM` / `PSNR` [dB] / `Y MAE`) | Post-enc 5M vs FFmpeg Lanczos (`SSIM` / `PSNR` [dB]) | `qp_avg` (5M) |
|---|---|---|---:|---:|---:|---:|---:|
| SDR `480p` (`854x480`) | `4.50×` | `Lanczos-3` | **`0.9984`** / **`49.21`** | **`0.9950`** / **`42.39`** | — | **`0.9638`** / **`32.12`** | n/d (`hevc_amf`) |
| SDR `480p` (`854x480`) | `4.50×` | `Bilinear` | `0.9780` / `34.62` (**`-14.59`**) | `0.9822` / `35.80` (`-6.59`) | `0.9796` / `34.77` (`2.632`) | `0.9362` / `30.10` (**`-2.02`**) | n/d (`hevc_amf`) |
| SDR `720p` (`1280x720`) | `3.00×` | `Lanczos-3` | **`0.9984`** / **`49.40`** | **`0.9958`** / **`43.74`** | — | **`0.9422`** / **`35.28`** | n/d (`hevc_amf`) |
| SDR `720p` (`1280x720`) | `3.00×` | `Bilinear` | `0.9834` / `36.65` (**`-12.75`**) | `0.9868` / `37.87` (`-5.87`) | `0.9850` / `36.88` (`2.003`) | `0.9259` / `32.81` (**`-2.47`**) | n/d (`hevc_amf`) |
| HLG `480p` (`854x480`) | `4.50×` | `Lanczos-3` | **`0.9991`** / **`53.31`** | **`0.9965`** / **`44.12`** | — | **`0.9806`** / **`39.23`** | **`25.81`** |
| HLG `480p` (`854x480`) | `4.50×` | `Bilinear` | `0.9851` / `36.90` (**`-16.41`**) | `0.9896` / `38.52` (`-5.60`) | `0.9859` / `36.98` (`8.709`/10b) | `0.9627` / `34.83` (**`-4.40`**) | **`28.66`** (`+2.85`) |
| HLG `720p` (`1280x720`) | `3.00×` | `Lanczos-3` | **`0.9992`** / **`53.51`** | **`0.9977`** / **`46.67`** | — | **`0.9692`** / **`38.10`** | **`30.78`** |
| HLG `720p` (`1280x720`) | `3.00×` | `Bilinear` | `0.9933` / `41.05` (**`-12.46`**) | `0.9952` / `42.47` (`-4.20`) | `0.9941` / `41.31` (`5.118`/10b) | `0.9608` / `36.19` (**`-1.91`**) | **`32.15`** (`+1.37`) |

*Dodatkowe pomiary na statycznych klatkach w garażu (`30, 120, 240, 360, 480`, gładkie powierzchnie): `pre_bil_vs_lan_ssim = 0.9942` (`480p SDR`), `0.9947` (`720p SDR`), `0.9919` (`480p HLG`), `0.9964` (`720p HLG`). Różnice ujawniają się krytycznie właśnie na drobnych strukturach zewnętrznych (kostka, gałęzie, siatki, znaki).*

### 2.2. Aliasing czasowy, ostrość szczegółów, HUD i kolory

- **Migotanie czasowe (`|f(t+1) - 2f(t) + f(t-1)|`) i aliasing przestrzenny (`Laplacian HF`) na 15 kolejnych klatkach `5 Mbps` MP4:**
  - `SDR 480p (f=1800..1814, kostka brukowa + pasy + drzewa)`: migotanie czasowe **`+11.1%`** (`10.338 → 11.484`), HF przestrzenne **`+10.1%`** (`6.493 → 7.148`).
  - `SDR 480p (f=2690..2704, gałęzie + znak STOP + ogrodzenie + trawa)`: migotanie czasowe **`+9.2%`** (`19.364 → 21.142`), HF przestrzenne **`+13.2%`** (`7.375 → 8.352`).
  - `SDR 720p (f=1800..1814)`: migotanie czasowe **`+6.2%`** (`11.007 → 11.688`), HF przestrzenne **`+8.4%`** (`5.340 → 5.789`).
- **Ostrość i artefakty:** `Bilinear` próbkuje wyłącznie `2×2` piksele z bloku `4.5×4.5` (`480p`) lub `3×3` (`720p`), odrzucając ~80% pikseli źródła (`480p`). Na kostce brukowej tworzy widoczne pasy interferencji (moiré), na drobnych gałęziach przeciw niebu powoduje poszarpanie i zanikanie ciągłości gałązek, a sztuczny szum aliasingowy obciąża enkoder VBR 5 Mbps (`+2.85 QP` na HLG).
- **Czytelność HUD:** Zrzuty `hud_f*.rgba` są bitowo identyczne (`hud_rgba_identical=true`) między `Lanczos-3` i `Bilinear`, ponieważ HUD renderowany jest natywnie w rozdzielczości wyjściowej (`854×480` / `1280×720`) i nie przechodzi przez skaler tła wideo. Różnice w obszarze HUD (`pre_y_mae_hud = 0.39–1.03`) dotyczą wyłącznie półprzezroczystych pól (np. tło wykresów), gdzie prześwituje przeskalowane tło wideo.
- **Kolory SDR i HLG:** Globalny balans barw i zakres (`BT.709 pc` dla SDR, `BT.2020nc / arib-std-b67 pc` dla HLG 10-bit) są zachowane poprawnie; na ostrych krawędziach chromatycznych (np. obwódka znaku STOP, światła stop) `Bilinear` wykazuje drobny aliasing chrominancji (`PSNR U/V` niższy o ~`1.2–2.2 dB`).
- **Zestaw porównawczy klatek:** Wygenerowano zestawy porównawcze (czwórki `Ref | Generic Lanczos-3 | Generic Bilinear | 6x |Bilinear - Lanczos|` oraz powiększone wycinki 2× z `Pre-encode` i `5M post-encode`) dla klatek `30..480` oraz plenerowych `1800, 2400, 2700` (SDR/HLG, 480p/720p) w `<EVAL_DIR>\quality_outdoor\comparisons\`.

### 2.3. Propozycja kolejnego wariantu (dla P10.59L10b — poza zakresem zmian DLL tutaj)

Symulacja na tych samych 4 klatkach plenerowych `4K → 480p` (porównana względem 1-etapowego `FFmpeg Lanczos`):

| Wariant skalowania `4K → 480p` | `SSIM` vs `ref_lanczos` | `PSNR` vs `ref_lanczos` [dB] | Szacowany koszt GPU w `sc_h_d3d11_generic.cpp` |
|---|---:|---:|---|
| 1-etapowy `Lanczos-3` (`r=14`) | `1.0000` *(ref)* | — | `~79M` odczytów tekstur + `sin()`/klatkę (`4.1–5.9 ms`) |
| 1-etapowy sprzętowy D3D11 `Bilinear` (`MipLevels=1`) | `0.9796` | `34.77` | `~0.5M` sprzętowych `SampleLevel` (`0.5 ms`), ale silny aliasing |
| **`2×` box-prefilter (`1920×1080`) + `Lanczos-3` (`r=7`)** | **`0.9991`** | **`54.97`** | `1×` sprzętowe `SampleLevel` (4 teksle/próbkę) dla `2×` prefiltru + `4×` mniej pikseli i mniejszy promień `r=7` w `Lanczos-3` (`~16M` odczytów zamiast `79M`) |
| `4×` box (`960×540`) + `Bilinear` | `0.9868` | `37.24` | Bardzo tanie (`2` lekkie przebiegi box), umiarkowanie miękkie |

**Rekomendacja do P10.59L10b:** Wprowadzić w `sc_h_d3d11_generic.cpp` (dla `scale > 2.5`) **2-etapowe skalowanie `2×` box-prefilter (1 sprzętowy `SampleLevel(Lin)` w centrum bloku `2×2` na luma/chroma) + `Lanczos-3` (`r ≤ 7`)** albo generację 1–2 poziomów mipmapy z `SampleLevel`, co utrzymuje jakość praktycznie identyczną z pełnym `Lanczos-3` (`SSIM = 0.9991`, `PSNR = 54.97 dB`) przy wielokrotnie niższym obciążeniu kolejki 3D GPU i braku ucieczki VCN/SMU w `400 MHz`.

---

## 3. Wybrany mechanizm w Pythonie i zakres zmian

Zmieniono wyłącznie warstwę Pythona (bez przebudowy DLL i bez modyfikacji globalnego środowiska procesu):

- [`src/ffmpeg/generic_d3d11_exporter.py`](src/ffmpeg/generic_d3d11_exporter.py):
  - `compute_effective_scale_factors(src_w, src_h, out_w, out_h, rotation=0)`: wylicza rzeczywiste współczynniki redukcji dla obu osi (`scale_x`, `scale_y`, `max_scale`, `aligned_scale`), uwzględniając orientację (`90°/270°` zamienia `src_w/src_h`) i proporcje obrazu (`aspect_mismatch`), nigdy po nazwie rozdzielczości.
  - `resolve_generic_scaler(...)`:
    - obsługuje jawne wymuszenie przez `SC_H_GENERIC_SCALER` / `TELEM_GENERIC_SCALER` (`bilinear`, `lanczos`/`lanczos3`) oraz opt-in `auto_bilinear` / `SC_H_GENERIC_ALLOW_BILINEAR_ADAPTIVE=1`;
    - ogranicza logikę adaptacyjną wyłącznie do badanego AMD `gfx90c` (`vendor_id == 0x1002`, `device_id == 0x15e7`); dla NVIDIA, Intel i innych GPU AMD zawsze zachowuje `lanczos`;
    - dla `scale <= 2.5` (np. `4K → 1080p` = `2.0`, `1080p → 480p` = `2.25`) wybiera `lanczos`; dla `scale == 1.0` zwraca `unscaled`;
    - dla `scale > 2.5` na `AMD gfx90c` domyślnie stosuje bramkę jakościową (`mode="quality_gate"`, `selected="lanczos"`), a przy jawnym opt-in (`auto_bilinear` / `allow_bilinear_adaptive`) wybiera `bilinear`.
  - `_scoped_generic_scaler_env(scaler)` + `_read_win32_env_exact(name)`: context manager pod `threading.Lock()` (`_GENERIC_SCALER_OPEN_LOCK`), który ustawia `SC_H_GENERIC_SCALER` **wyłącznie na czas `sc_h_generic_pipeline_open()`** i w `finally:` przywraca dokładny stan `os.environ` oraz Win32 PEB/CRT (`SetEnvironmentVariableW`), zapobiegając wyciekom pomiędzy zadaniami w kolejce.
  - `GenericPlan` i `GenericD3D11Process.stats` zapisują pola `src_w`, `src_h`, `scaler`, `scaler_detail` i logują `[GENERIC D3D11 SCALER] ...`.
- [`tests/test_p10_59l10a_generic_adaptive_scaler.py`](tests/test_p10_59l10a_generic_adaptive_scaler.py): 8 ukierunkowanych testów jednostkowych (wymiary/orientacja/proporcje, bramka jakościowa i opt-in `2.5×`, wykluczenie NVIDIA/Intel/innych AMD, jawne wymuszenie, izolacja środowiska między zadaniami, integracja `plan_generic_export`).

---

## 4. Wyniki walidacji na kanonicznym harnessie (`ab_bench` + `supervise` + `ExportQueue`)

Warunki wspólne: `<INPUT_SDR_VIDEO>.mp4` + `<INPUT_SDR_FIT>.fit` + `def_layout.json`, Generic D3D11 (`hevc_amf`), SDR `BT.709 pc`, `Balanced`, VBR `5 Mbps` (`max=6250 kbps`), pełny HUD, podgląd GPU `on` (`960×540 @ 2 FPS`), `LIVE MUX` (`audio=copy`), `SC_H_GENERIC_GPU_TIMING=1`.

### 4.1. Zestawienie zbiorcze przebiegów

| Próba | Rozdz. (`skala`) | Klatki | Exit | Skaler w logu / DLL | `steady_dll` / `steady_gui` [FPS] | `step_p50` [ms] | `gpu_lan` / `gpu_tot` `p50` [ms] | `vcnclk` avg (`<=450`) | `socclk` avg [MHz] | `3D` / `VCN` / `CPU` [%] | Moc ASIC / ADLX [W / Wh] |
|---|---|---:|---:|---|---:|---:|---:|---|---:|---|---|
| `val_480p_default_r1` | `480p` (`4.50×`) | `3000` | `0` | `lanczos` (`quality_gate`) / `LANCZOS3` | `37.826` / `37.872` | `30.561` | `4.131` / `8.339` | `666.2` (`63/154`) | `678.5` | `40.0 / 61.3 / 29.0` | `25.24` / `25.18` (`0.5683 Wh`) |
| `val_480p_default_r2` | `480p` (`4.50×`) | `3000` | `0` | `lanczos` (`quality_gate`) / `LANCZOS3` | `35.026` / `35.027` | `30.810` | `5.879` / `10.956` | `591.7` (`93/165`) | `634.3` | `44.9 / 56.2 / 39.2` | `26.70` / `26.60` (`0.6408 Wh`) |
| `val_480p_optin_bil_r1` | `480p` (`4.50×`) | `3000` | `0` | `bilinear` (`optin`) / `BILINEAR` | `61.017` / `60.962` | `15.089` | **`0.000`** / `3.849` | `820.3` (`9/97`) | `755.5` | `38.7 / 79.5 / 59.4` | `27.97` / `28.03` (`0.3991 Wh`) |
| `val_480p_optin_bil_r2` | `480p` (`4.50×`) | `3000` | `0` | `bilinear` (`optin`) / `BILINEAR` | **`70.857`** / **`70.943`** | **`14.491`** | **`0.000`** / **`3.337`** | **`860.5`** (`1/84`) | **`776.0`** | `32.2 / 89.6 / 42.1` | `25.69` / `25.60` (`0.3213 Wh`) |
| `val_720p_default` | `720p` (`3.00×`) | `1500` | `0` | `lanczos` (`quality_gate`) / `LANCZOS3` | **`65.040`** / **`65.132`** | `15.039` | `3.461` / `7.863` | **`866.0`** (`0/45`) | **`780.0`** | `60.4 / 88.2 / 43.9` | `30.84` / `30.38` (`0.2056 Wh`) |
| `val_1080p_default` | `1080p` (`2.00×`) | `300` | `0` | `lanczos` (`<=2.5`) / `LANCZOS3` | `55.426` / `55.242` | `17.537` | `4.956` / `12.435` | `866.0` (`0/9`) | `780.0` | `74.0 / 88.9 / 60.4` | `31.78` / `28.36` (`0.0519 Wh`) |
| `val_4k_smoke` | `4K` (`1.00×`) | `120` | `0` | `unscaled` / brak skalowania | `29.186` / `29.720` | `33.119` | `0.006` / `20.374` | `799.4` (`1/7`) | `732.1` | `59.5 / 81.3 / 77.4` | `31.43` / `28.15` (`0.0475 Wh`) |
| `val_1080p_to_480p` | `480p` (`2.25×`) | `180` | `0` | `lanczos` (`<=2.5`) / `LANCZOS3` | `200.218` / `209.530` | `4.407` | `1.620` / `3.662` | `866.0` (`0/1`) | `780.0` | `80.3 / 74.4 / 73.8` | `29.00` / `26.76` (`0.0150 Wh`) |

*Weryfikacja `ffprobe` wszystkich powyższych plików `export.mp4`: dokładna liczba klatek (`3000` / `1500` / `300` / `120` / `180`), profil `Main`, `yuvj420p`, `bt709`, strumień audio `AAC LIVE MUX` (`100.096s` / `50.048s` / `10.005s` / `3.989s` / `5.995s`), kod wyjścia `0`.*

### 4.2. FPS w przedziałach co 250 klatek

| Próba | 0–250 | 250–500 | 500–750 | 750–1000 | 1000–1250 | 1250–1500 | 1500–1750 | 1750–2000 | 2000–2250 | 2250–2500 | 2500–2750 | 2750–3000 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `val_480p_default_r1` | 32.88 | 37.64 | 37.49 | 39.50 | 40.32 | 35.32 | 37.60 | 37.26 | 39.02 | 37.05 | 37.37 | 38.12 |
| `val_480p_default_r2` | 33.42 | 38.69 | 38.69 | 38.93 | 34.49 | 32.98 | 33.52 | 32.61 | 35.33 | 33.47 | 34.39 | 35.28 |
| `val_480p_optin_bil_r1` | 42.17 | 50.82 | 48.71 | 58.27 | 62.09 | 64.12 | 67.69 | 64.49 | 66.69 | 68.55 | 66.59 | 66.93 |
| `val_480p_optin_bil_r2` | 48.88 | 72.08 | 71.35 | 76.00 | 72.61 | 68.96 | 68.83 | 69.46 | 69.21 | 71.90 | 68.50 | 71.34 |
| `val_720p_default` | 58.37 | 65.03 | 65.01 | 66.47 | 65.10 | 61.79 | — | — | — | — | — | — |
| `val_1080p_default` | 51.39 | 57.87 *(50f)* | — | — | — | — | — | — | — | — | — | — |

### 4.3. Kolejka `ExportQueue` z mieszanymi rozdzielczościami

Uruchomiono dwie sesje `AppController + MainWindow + ExportQueue` z pełną izolacją danych użytkownika (`120` klatek/zadanie, `5 Mbps`, `Balanced`, pełny HUD, podgląd GPU, LIVE MUX):
1. **Sesja `optin` (`SC_H_GENERIC_SCALER=auto_bilinear`, zadania `480p → 1080p → 480p → 720p`):**
   - Sekwencja skalerów zastosowanych przez DLL: **`BILINEAR` (`854×480`) → `LANCZOS3 (2-pass)` (`1920×1080`) → `BILINEAR` (`854×480`) → `BILINEAR` (`1280×720`)**.
   - Stan `os.environ["SC_H_GENERIC_SCALER"]` i Win32 `GetEnvironmentVariableW` przed, pomiędzy i po wszystkich zadaniach pozostał równy `"auto_bilinear"` (brak wycieku `"bilinear"` lub `"lanczos"` między zadaniami).
   - Wszystkie 4 zadania zakończone `status=done`, `exit=0`, `ffprobe`: `120` klatek + audio `187` ramek AAC w docelowych wymiarach.
2. **Sesja `default` (brak ustawionej zmiennej `SC_H_GENERIC_SCALER`, zadania `480p → 1080p`):**
   - Sekwencja w DLL: `LANCZOS3 (2-pass)` → `LANCZOS3 (2-pass)`.
   - `os.environ` i Win32 env pozostały nieustawione (`None` / `ERROR_ENVVAR_NOT_FOUND`) przed, pomiędzy i po wszystkich zadaniach (`exit=0`).

### 4.4. Ukierunkowane testy jednostkowe (`pytest`)

- Polecenie: `pytest tests/test_p10_59l10a_generic_adaptive_scaler.py tests/test_generic_d3d11_selection.py tests/test_generic_d3d11_abi_compat.py tests/test_p10_53e_generic_sdr10.py -q`
- Wynik po końcowej edycji: **`93 passed, 1 skipped in 7.85s`** (`test_backup_dll_is_abi_v1_and_detected` pominięty z powodu braku opcjonalnej kopii DLL ABI v1 w workspace; wszystkie 8 nowych testów z `test_p10_59l10a_generic_adaptive_scaler.py` zakończone `PASSED`).

---

## 5. Ograniczenia i ryzyko regresji

- **Ograniczenia sprzętowe:** Badanie wykonano wyłącznie na AMD Ryzen 7 7730U (`gfx90c`, `0x1002:0x15e7`). Stanowiska NVIDIA, Intel oraz inne generacje AMD są **`NOT TESTED`** (reguła adaptacyjna jest dla nich wyłączona kodowo).
- **Brak pełnego pytest:** Zgodnie z ograniczeniami zadania uruchomiono wyłącznie ukierunkowane testy Generic D3D11 (nie uruchamiano pełnej macierzy pytest).
- **Ryzyko regresji:** Minimalne — domyślne zachowanie wszystkich backendów i rozdzielczości nie uległo zmianie (`LANCZOS3`), środowisko procesu nie jest trwale mutowane, a zmiana ogranicza się do `src/ffmpeg/generic_d3d11_exporter.py` i nowego pliku testów.
- **Kolejny krok:** Wdrożenie w P10.59L10b sprzętowego `2×` box-prefiltru + `Lanczos-3` (`r ≤ 7`) w `sc_h_d3d11_generic.cpp`, co połączy wydajność `~65–70 FPS` dla `480p` z jakością `SSIM = 0.9991` (`54.97 dB`).
