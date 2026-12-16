# SportCamHUD 1.19.0 — P10.59L10e: Walidacja nowej DLL Generic (`8ddd9251`) na MALCERZPC (RTX 5070 Ti)

- **Data:** 2026-12-16
- **Stanowisko:** `MALCERZPC` — Windows 11 x64, `AMD Ryzen 9 5950X`, GPU `NVIDIA GeForce RTX 5070 Ti` (`0x10DE:0x2C05`, sterownik `32.0.16.1088` / `610.88`)
- **Środowisko Python:** `.\python\python.exe` (`3.14.7`, aplikacja i harness) oraz `py -3.14` (`3.14.6`, `pytest 9.1.1`)
- **Baza publiczna (`1.19.0`):** `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`origin/main`)
- **Commit walidowany (`main`):** `8ddd9251c45e62638e585a977096b885bbb52648` (`P10.59L10b: GPU 2x box-prefilter + Lanczos-3 scaler for Generic D3D11`)
- **Decyzja końcowa stanowiska `MALCERZPC`:** **`GO` (`PASS`)**

---

## 1. Aktualizacja, zabezpieczenie danych i weryfikacja runtime

1. **Git i transfer offline:**
   - Wykonano `git fetch origin`. Lokalny `main` (`f8bd4b40c5677b194d705d83116d35d6c0a7340b`) był przodkiem `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`0` lokalnych commitów rozbieżnych).
   - Zweryfikowano `10/10` sum SHA-256 w paczce transferowej (`SHA256SUMS.txt`), w tym:
     - `SportCamHUD-cb3b6fc-to-8ddd9251.bundle`: `c4fef41077d8064baf8d2dcb7c9a50ca3f8a32beb33e68f0cf01c0c0cfb3fe3d` (**MATCH**)
     - Nowa DLL `runtime/generic/bin/sc_h_d3d11_generic.dll`: `120320 B`, SHA-256 `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053` (**MATCH**)
     - Kopia rollback `1.19.0`: `116736 B`, SHA-256 `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` (**MATCH**)
   - Utworzono niezależną kopię zapasową przed aktualizacją (`def_layout.json`, `presets/`, `wzor/`, `ico/`, `assets/`, fonty użytkownika, `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, dotychczasowa DLL `8bb2a2a8...`, stan Git) i uruchomiono `Apply_P10_59L10C_Validation.ps1` (`main` fast-forward `f8bd4b40 -> 8ddd9251`).
   - Uwaga dot. skryptu `Apply_P10_59L10C_Validation.ps1`: końcowy krok `pytest` w skrypcie wybrał starszy interpreter Python 3.10 z `PATH` (`30 passed, 1 skipped`, błąd w `pytest_unconfigure` przez `shutil.rmtree(..., onexc=)` wymagające Python 3.12+); wszystkie wymagane testy uruchomiono następnie jawnie na `py -3.14`.
2. **Weryfikacja załadowanej DLL, ABI v2 i pinów offline (`--check --no-download`):**
   - `.\python\python.exe tools\provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check --no-download`: **`provision: OK`** (opcjonalne `intel/bin/avdevice-63.dll` i `avfilter-12.dll` nieobecne zgodnie z dotychczasowym profilem deweloperskim).
   - `py -3.14 tools\runtime_dist_check.py <REPO_ROOT> --dev-tree`: **`ok: true`**, `manifest_files_checked: 27`, `native_imports_checked: 32`, `problems: []`.
   - Rzeczywiście załadowana DLL `runtime/generic/bin/sc_h_d3d11_generic.dll`: `120320 B`, SHA-256 `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`, **17 eksportów `sc_h_generic_*`**, **ABI v2** (`sc_h_generic_get_abi_version() == 2`), `sc_h_generic_verify_libav_abi() == 0` (`ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14`).
   - Nie pobierano historycznego pakietu `sc-h-d3d11-generic-p10-59e2-8bb2a2a8` i nie przebudowywano DLL.
3. **Nienaruszalność danych użytkownika po zakończeniu testów (SHA-256 przed vs po):**
   - `def_layout.json` (repo): `cd7f8490986fab901f4ae2aef10f5fd40eed571aa0353a151de89d0acbf2d435` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `19208ea191932ea623d40f6062bfc7cb0b8efe911f5acf3b807c64705bac2c2b` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `f73de6ce421e1dddeeaeb9f292c1a14b63e82cf0e51d25ed32509c2cb57e02b6` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`: `cd7f8490986fab901f4ae2aef10f5fd40eed571aa0353a151de89d0acbf2d435` (**UNCHANGED**)

---

## 2. Ukierunkowane testy jednostkowe (`py -3.14 -m pytest -v`)

| Moduł | Wynik | Uwagi |
|---|---|---|
| `tests/test_p10_59l10b_box_lanczos.py` | **3 passed** | Bramkowanie `box_lanczos` wyłącznie dla AMD `gfx90c`, wymuszenie `SC_H_GENERIC_SCALER=box_lanczos`, izolacja zmiennej środowiskowej, ABI v2 i eksporty |
| `tests/test_p10_59l10a_generic_adaptive_scaler.py` | **8 passed** | Wybór skalera dla `0x10DE`, `0x8086`, `0x1002`, wymiary/orientacja, brak przecieku env |
| `tests/test_generic_d3d11_abi_compat.py` | **11 passed, 1 skipped** | `test_backup_dll_is_abi_v1_and_detected` pominięty celowo (brak historycznej DLL ABI v1 w `runtime/generic/bin`) |
| `tests/test_generic_d3d11_selection.py` | **44 passed** | Kontrakt selekcji adaptera, enkodera, HLG Main10, segmentów ABI v2, VBR i polityki workerów |
| **Razem (4 wskazane moduły)** | **`66 passed, 1 skipped` (`16.03 s`, `rc=0`)** | Nie uruchamiano pełnego `pytest` |

---

## 3. Wydajność i zachowanie eksportu (Generic D3D11, `hevc_nvenc`, `Balanced`, `VBR 5M`)

Wszystkie próby wykonano w izolowanym środowisku (`APPDATA`, `LOCALAPPDATA`, `TEMP`, `TMP` przekierowane do katalogu roboczego poza repozytorium; skopiowane wyłącznie fonty użytkownika do izolowanego profilu) kanonicznym harnessem `tools/generic_d3d11_ab_bench.py` → `tools/generic_d3d11_supervise.py` → `tools/generic_d3d11_real_export.py` (`--encoder generic --profile balanced --bitrate 5M --rotation auto --preview on --capture-preview`, pełny układ HUD `def_layout.json`, `LIVE MUX` `-c:v copy -c:a copy`).

Materiały wejściowe:
- **4K SDR (zastępczy materiał niekanoniczny, GPMF-only bez FIT):** `<SDR_4K_CLIP>` (`3840×2160`, HEVC Main 8-bit `yuvj420p`, `bt709/bt709/bt709/pc`, `29.97 fps`, `rot=-180`, audio `AAC`, strumień `gpmd` z 518 próbkami GPS).
- **4K HLG (kanoniczna para `BENCHMARKS.md`):** `GX020079.MP4` + `GX020079.fit` (`3840×2160`, HEVC Main 10 `yuv420p10le`, `bt2020/arib-std-b67/bt2020nc/pc`, `29.97 fps`, `rot=-180`, audio `AAC`).

### A. Porównanie FPS i wybrany skaler (przebiegi nieinstrumentowane)

| Próba | Materiał / Skala | DLL (`SC_H_GENERIC_DLL_OVERRIDE`) | Wybrany skaler (`mode` / `reason`) | Klatki | `steady_fps_dll` | `pipeline_fps` | `real_export_fps` | Delta `steady_fps_dll` / `pipeline_fps` | Czas renderu [s] | `wall_s` [s] |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `A_old` | 4K SDR → `1080p` | Stara `1.19.0` (`8bb2a2a8`) | `lanczos` (`default` / `non_target_gpu_keep_lanczos`) | 300 | **157.25** | **157.65** | 89.55 | — | 1.903 | 28.7* |
| `A_new` | 4K SDR → `1080p` | Nowa (`8cd36776`) | `lanczos` (`default` / `non_target_gpu_keep_lanczos`) | 300 | **157.47** | **160.93** | 90.38 | **+0.14%** / **+2.08%** | 1.864 | 13.2 |
| `B_old` | 4K SDR → `480p` | Stara `1.19.0` (`8bb2a2a8`) | `lanczos` (`default` / `non_target_gpu_keep_lanczos`) | 300 | **301.87** | **305.64** | 123.38 | — | 0.982 | 13.1 |
| `B_new` | 4K SDR → `480p` | Nowa (`8cd36776`) | `lanczos` (`default` / `non_target_gpu_keep_lanczos`) | 300 | **299.90** | **302.51** | 123.36 | **-0.65%** / **-1.02%** | 0.992 | 13.1 |
| `C_new` | 4K HLG → `1080p` | Nowa (`8cd36776`, domyślna bez override) | `lanczos` (`default` / `non_target_gpu_keep_lanczos`) | 120 | **235.25** | **217.08** | 58.04 | — | 0.553 | 13.3 |
| `D_box_smoke` | 4K SDR → `480p` | Nowa (`8cd36776`) | `box_lanczos` (`forced` / `forced_by_env:box_lanczos`) | 60 | **295.36** | **293.09** | 35.30 | smoke 60 kl. | 0.205 | 12.9 |

*\*W pierwszej próbie `A_old` izolowany cache kafelków mapy pobierał kafelki przed startem eksportu (stąd dłuższy `wall_s`; czas aktywnego potoku `frame_render_seconds` jest w pełni porównywalny). W żadnej parze A/B nie wystąpił spadek wydajności przekraczający `5%`.*

### B. Sprzętowy czas skalowania GPU (`SC_H_GENERIC_GPU_TIMING=1`, osobny pomiar 120 kl.)

| Próba | Materiał / Skala | DLL / Skaler | Próbki GPU (`gpu_valid`) | `gpu_base` `p50` [ms] | `gpu_hud` `p50` [ms] | `gpu_lanczos` `p50` / `p95` [ms] | `gpu_comp` `p50` [ms] | `gpu_total` `p50` [ms] |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `A_old_gpu` | 4K SDR → `1080p` | Stara `8bb2a2a8` / `lanczos` | 97 / 120 | 0.051 | 0.316 | **0.143 / 0.143** | 0.055 | 0.573 |
| `A_new_gpu` | 4K SDR → `1080p` | Nowa `8cd36776` / `lanczos` | 97 / 120 | 0.049 | 0.314 | **0.121 / 0.122** | 0.048 | 0.543 |
| `B_old_gpu` | 4K SDR → `480p` | Stara `8bb2a2a8` / `lanczos` | 97 / 120 | 0.047 | 0.067 | **0.141 / 0.142** | 0.023 | 0.278 |
| `B_new_gpu` | 4K SDR → `480p` | Nowa `8cd36776` / `lanczos` | 97 / 120 | 0.046 | 0.066 | **0.119 / 0.121** | 0.020 | 0.253 |
| `D_box_gpu` | 4K SDR → `480p` | Nowa `8cd36776` / `box_lanczos` | 97 / 120 | 0.047 | 0.068 | **0.029 / 0.030** | 0.012 | 0.157 |
| `C_new_gpu` | 4K HLG → `1080p` | Nowa `8cd36776` / `lanczos` | 97 / 120 | 0.052 | 0.341 | **0.122 / 0.127** | 0.050 | 0.573 |

---

## 4. Jakość obrazu przed kompresją (`sc_h_generic_debug_composite_still`)

Porównanie powierzchni przed enkoderem (NV12 8-bit dla SDR, P010 10-bit dla HLG) na identycznych zrzutach bufora HUD (`export_hud_f{N}.rgba`) w oddzielnych procesach:

| Porównanie | Rozdzielczość | Klatki | `SSIM` Y (min) | `SSIM` U / V (min) | `MAE` Y (max) | `max_diff` Y / U / V [LSB] |
|---|---|---|---:|---:|---:|---|
| **Stary Lanczos vs Nowy Lanczos** (4K SDR) | `1920×1080` | `0, 30, 150` | **0.999734** | `0.999535` / `0.999545` | `0.02707` | **`1` / `1` / `1`** (skala 8-bit) |
| **Stary Lanczos vs Nowy Lanczos** (4K SDR) | `854×480` | `0, 30, 150` | **0.999771** | `0.999560` / `0.999545` | `0.02712` | **`1` / `1` / `1`** (skala 8-bit) |
| **Stary Lanczos vs Nowy Lanczos** (4K HLG) | `1920×1080` | `0, 30, 60` | **1.000000** | `1.000000` / `1.000000` | `0.00027` | **`1` / `1` / `1`** (skala 10-bit) |
| **Nowy Lanczos vs Nowy `box_lanczos`** (4K SDR) | `854×480` | `0, 30, 150` | **0.999401** | `0.999666` / `0.999647` | `0.16657` | **`6` / `1` / `1`** (skala 8-bit) |

- Warunek **`SSIM >= 0.999`** przy SDR między dotychczasowym a nowym Lanczos spełniony z zapasem na wszystkich badanych klatkach (`min Y SSIM = 0.999734` dla 1080p i `0.999771` dla 480p; maksymalna różnica `1 LSB`).
- W 4K HLG 10-bit różnice między starym a nowym Lanczos to pojedyncze zaokrąglenia `1 LSB` w `~0.025%` pikseli (`SSIM = 1.000000`).

---

## 5. Kontrola wyjścia, HLG/Main10, HUD, telemetrii, PTS/DTS i `LIVE MUX`

- **Rozdzielczość i kontener (`ffprobe`):**
  - `A_old` / `A_new`: `1920×1080`, `hevc (Main)`, `yuvj420p`, `bt709/bt709/bt709/pc`, `display_rotation=-180`, `300` klatek, VBR `5276` / `5277 kb/s`.
  - `B_old` / `B_new`: `854×480`, `hevc (Main)`, `yuvj420p`, `bt709/bt709/bt709/pc`, `display_rotation=-180`, `300` klatek, VBR `5230` / `5232 kb/s`.
  - `D_box_smoke`: `854×480`, `hevc (Main)`, `yuvj420p`, `bt709/bt709/bt709/pc`, `display_rotation=-180`, `60` klatek, `box_lanczos` (`prefilter=1920×1080`).
  - `C_new` (HLG): `1920×1080`, **`hevc (Main 10)`**, **`yuv420p10le`**, **`bt2020/arib-std-b67/bt2020nc/pc`**, `display_rotation=-180`, `120` klatek, VBR `5335 kb/s`.
- **Integralność strumienia, PTS/DTS i `LIVE MUX`:**
  - Wszystkie 6 eksportów przeszło pełne dekodowanie `ffmpeg -v error -xerror -i export.mp4 -f null -` z kodem `0` (`0 B` stderr).
  - Wszystkie 6 eksportów ma ściśle monotoniczne `DTS`, unikalne i monotoniczne `PTS` (stały przyrost `1001` przy `30000/1001`) oraz zsynchronizowany strumień `AAC` z bezpośredniego `LIVE MUX` (`-c:v copy -c:a copy`, `469` pakietów dla `300` kl., `187` dla `120` kl., `93` dla `60` kl.; **`0` pośrednich plików audio**).
- **Routing, podgląd GPU, HUD i brak wiszących procesów:**
  - Wszystkie 6 prób: `actual_backend=generic_d3d11`, `actual_encoder=hevc_nvenc`, `actual_adapter="NVIDIA GeForce RTX 5070 Ti"`, `fallback_reason="none"`, `diagnostic_only=false`.
  - Podgląd GPU dostarczył `20/20` (`300` kl.), `8/8` (`120` kl.) i `4/4` (`60` kl.) klatek przy `dropped_busy=0`, `errors=0`.
  - Kontrola wizualna klatek z `A_new`, `B_new`, `D_box_smoke` i `C_new` potwierdza prawidłową orientację `180°`, pełny HUD (mapa satelitarna, prędkościomierz, kompas, pochylenie, wysokość, a w HLG również wykresy HR/Cadence/Power i wskaźniki baterii), brak artefaktów skalowania i spójność barw SDR/HLG.
  - Po zakończeniu testów `0` wiszących procesów `ffmpeg` / `ffprobe`.

---

## 6. Ograniczenia i zakres nieobjęty na stanowisku

- Brak sprzętu Intel (Iris Xe / UHD 730) oraz Quadro P400 na `MALCERZPC` — dla tych GPU w niniejszym raporcie status **`NOT TESTED`** (walidowane na `SURFACEMAL` i `DELLUCK`).
- Dla 4K SDR użyto lokalnego materiału zastępczego GPMF-only (brak pliku FIT dla tego klipu; kanoniczne pliki z `BENCHMARKS.md` były testowane dla 4K HLG `GX020079.MP4` + `GX020079.fit`).

---

## 7. Decyzja końcowa

- **Status walidacji nowej DLL Generic `sc_h_d3d11_generic.dll` (`8cd36776...`) na `MALCERZPC` (`RTX 5070 Ti`, commit `8ddd9251`):** **`GO` (`PASS`)**.
- Domyślnie wybierany pozostaje `lanczos` (`non_target_gpu_keep_lanczos`), wydajność wobec `1.19.0` jest równoważna (zmiany `-0.65% .. +2.08%`, znacznie poniżej progu `5%`), jakość przed kompresją osiąga `SSIM >= 0.9997` (`max_diff = 1`), Main10/HLG BT.2020 jest zachowany, a wymuszony shader `box_lanczos` przechodzi smoke 60 kl. bez błędów.
