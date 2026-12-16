# SportCamHUD 1.19.0 — P10.59L10e1: Regresja A/B starej i nowej DLL Generic (`lanczos`) na DELLUCK (Quadro P400 + Intel UHD 730)

- **Data:** 2026-12-16
- **Stanowisko:** `DELLUCK` (Windows 11, Python `3.14`)
- **Decyzja końcowa:** **`GO` (`PASS` — brak regresji między starą a nową DLL przy wymuszonym `lanczos`)**
- **Gałąź / commit:** `validation/p10-59l10c` @ `8ddd9251c45e62638e585a977096b885bbb52648` (`main` i piny niezmienione)
- **Porównywane biblioteki (`SC_H_GENERIC_DLL_OVERRIDE`):**
  - **Stara DLL (`1.19.0`):** SHA-256 `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`
  - **Nowa DLL (`L10c`):** SHA-256 `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
- **Wspólna konfiguracja testu (`tools/generic_d3d11_real_export.py`):**
  - Materiał: `<SDR_4K_CLIP>` (`3840×2160`, HEVC 8-bit `yuv420p`, `30 fps`, audio `AAC 48 kHz 2ch`) + `<FIT_FILE>`, `300` klatek
  - Ustawienia: `SC_H_GENERIC_SCALER=lanczos`, `SC_H_GENERIC_GPU_TIMING=1`, pełny HUD (`Configured=34, Active=14, Unavailable=3, Skipped=20`), podgląd GPU włączony (`--preview on`), `--profile balanced`, VBR `--bitrate 5M`, `LIVE MUX` (`-c:v copy -c:a copy`).

---

## 1. Porównanie A/B wydajności i czasów shaderów (`lanczos`)

| Adapter (enkoder) | Rozdzielczość | DLL | Czas renderu [s] | `wall_s` [s] | Wydajność [FPS] | Delta FPS | `step_p50` [ms] | `gpu_base` / `gpu_hud` / `gpu_lanczos` / `gpu_comp` / `gpu_total` (`p50` ms) |
|---|---|---|---:|---:|---:|---:|---:|---|
| **Quadro P400** (`hevc_nvenc`) | `1080p` | Stara (`8bb2a2a8`) | 3.694 | 7.59 | **81.21** | — | 11.594 | `1.58` / `0.73` / `6.05` / `3.08` / **`11.68`** |
| **Quadro P400** (`hevc_nvenc`) | `1080p` | Nowa (`8cd36776`) | 3.403 | 7.53 | **88.15** | **+8.5%** | 11.019 | `1.48` / `0.73` / `5.80` / `2.96` / **`11.14`** |
| **Quadro P400** (`hevc_nvenc`) | `480p` | Stara (`8bb2a2a8`) | 2.770 | 6.91 | **108.31** | — | 8.792 | `1.44` / `0.15` / `5.94` / `1.23` / **`8.82`** |
| **Quadro P400** (`hevc_nvenc`) | `480p` | Nowa (`8cd36776`) | 2.701 | 6.55 | **111.06** | **+2.5%** | 8.488 | `1.46` / `0.16` / `5.70` / `1.17` / **`8.65`** |
| **Intel UHD 730** (`hevc_qsv`) | `1080p` | Stara (`8bb2a2a8`) | 7.797 | 12.97 | **38.48** | — | 24.985 | `5.43` / `0.93` / `7.03` / `4.20` / **`17.99`** |
| **Intel UHD 730** (`hevc_qsv`) | `1080p` | Nowa (`8cd36776`) | 7.991 | 13.22 | **37.54** | **-2.4%** | 25.988 | `5.75` / `0.95` / `7.26` / `4.46` / **`18.92`** |
| **Intel UHD 730** (`hevc_qsv`) | `480p` | Stara (`8bb2a2a8`) | 5.394 | 10.75 | **55.62** | — | 16.871 | `4.94` / `0.18` / `6.84` / `1.51` / **`13.72`** |
| **Intel UHD 730** (`hevc_qsv`) | `480p` | Nowa (`8cd36776`) | 5.398 | 10.84 | **55.58** | **-0.1%** | 17.158 | `5.29` / `0.19` / `6.91` / `1.55` / **`14.11`** |

- W żadnej parze A/B nie wystąpił spadek wydajności przekraczający `5%` (wszystkie próby: `measured=300, dropped=0, disjoint=0`).

---

## 2. Zgodność obrazu pre-encode (`Y`, `U`, `V`) i maksymalna różnica pikseli

Porównanie `sc_h_generic_debug_composite_still` (stara DLL `8bb2a2a8` vs nowa DLL `8cd36776`, wymuszony `lanczos`, klatki `30, 120, 240`):

| Adapter | Rozdzielczość | Płaszczyzna | `SSIM` (min) | `PSNR` (min dB) | `MAE` (max) | `max_diff` [LSB] |
|---|---|---|---:|---:|---:|---:|
| **Quadro P400** | `1080p` | `Y` / `U` / `V` | `0.999999` / `0.999909` / `0.999947` | `67.36` / `67.99` / `66.46` | `0.01194` / `0.01034` / `0.01470` | **`1`** / **`1`** / **`1`** |
| **Quadro P400** | `480p` | `Y` / `U` / `V` | `0.999999` / `0.999905` / `0.999944` | `67.38` / `67.84` / `66.32` | `0.01189` / `0.01069` / `0.01517` | **`1`** / **`1`** / **`1`** |
| **Intel UHD 730** | `1080p` | `Y` / `U` / `V` | `0.999999` / `0.999920` / `0.999951` | `67.22` / `68.56` / `66.87` | `0.01233` / `0.00905` / `0.01338` | **`1`** / **`1`** / **`1`** |
| **Intel UHD 730** | `480p` | `Y` / `U` / `V` | `0.999999` / `0.999907` / `0.999944` | `67.43` / `67.90` / `66.32` | `0.01175` / `0.01055` / `0.01518` | **`1`** / **`1`** / **`1`** |

- Maksymalna różnica wartości pikseli między starą a nową DLL na wszystkich płaszczyznach `Y`, `U` i `V` wynosi **`1`** (pojedynczy bit zaokrąglenia).

---

## 3. HUD, podgląd GPU, PTS/DTS oraz LIVE MUX / Audio

- **HUD i podgląd GPU (wszystkie 8 prób L10e1):** `hud_mode=full`, `hud_upload_mode=FULL_CANVAS`, `Configured=34, Active=14, Unavailable=3, Skipped=20`; podgląd GPU przechwycił `20/20` klatek (`dropped_busy=0`, `errors=0`).
- **PTS/DTS (`ffprobe -show_packets` na `export.mp4`):** we wszystkich 8 plikach dokładnie `300` pakietów wideo, `pts_monotonic=True`, `dts_monotonic=True`, `dts_le_pts=True`, stały przyrost `pts_delta=512` (`30 fps`, timebase `15360`).
- **Audio i `LIVE MUX` (L10e1):** we wszystkich 8 próbach `[GENERIC D3D11 LIVE MUX] audio=copy` (`-map 0:v:0 -map 1:a:0? -c:v copy -c:a copy -shortest -t 10.000000`), `[LIVE MUX] exit=0`. Strumień wyjściowy: `aac`, `48000 Hz`, `2 ch`, `469` pakietów, `duration=9.984000 s`. Brak pośrednich plików audio.
- **Uzupełnienie `LIVE MUX` z istniejących logów L10e (11 eksportów):** wszystkie 11 eksportów L10e (`P400` i `UHD 730`, HLG `300f` `-t 10.010000`, HLG `150f` `-t 5.005000`, SDR `300f` `-t 10.000000`) użyły bezpośredniego `[GENERIC D3D11 LIVE MUX] audio=copy` (`-c:v copy -c:a copy -shortest`) i zakończyły się `[LIVE MUX] exit=0` bez pośrednich plików audio.
- Po zakończeniu testów brak wiszących procesów `python` i `ffmpeg`.
