# SportCamHUD Generic — P10.38: walidacja NVIDIA Pascal (Quadro P400) po scaleniu do `main`

- **Data:** 2026-11-23
- **Repozytorium:** `malcerz/SportCamHUD`
- **Punkt odniesienia (`main`):** `b6e4b81313467c5d531a69bd3a1d963d870077ef`
- **Izolowany checkout:** `C:\_DEV\SportCamHUD-p10-38-p400`
- **Gałąź poprawki zgodności P400 (bez scalania do `main`):** `fix/p10-38-p400-nvenc13`
- **Stanowisko sprzętowe:** `NVIDIA Quadro P400` (Pascal GP107, `vendor=0x10de`, `device=0x1cb3`, 2048 MiB VRAM, sterownik `582.78` / `32.0.15.8278`, NVENC API `13.0`) + `Intel(R) UHD Graphics 730` (adapter 1)
- **Rekomendacja:**
  - **Czysty `main` (`b6e4b813`):** **FAIL** — eksport Generic D3D11 na Quadro P400 jest blokowany przez dwa czynniki: (1) `runtime/generic/bin/avcodec-63.dll` z `main` (`gyan.dev 9.0.1`) wymaga NVENC API `13.1` (sterownik `>= 610.00`), podczas gdy ostatni sterownik dla Pascala (`582.78`) udostępnia API `13.0`; (2) `tools/generic_d3d11_real_export.py` oraz `tools/cut_export_probe.py` muszą wywołać `load_generic_dll()` po ustawieniu `sys.path` i przed importem `PySide6`, aby uniknąć `RUNTIME_SEPARATION` z `PySide6\avcodec-63.dll`.
  - **Z poprawką zgodności P400 na gałęzi `fix/p10-38-p400-nvenc13`:** **PASS** — pełny eksport 120 i 1000 klatek 4K HEVC Main10 HLG z HUD i LIVE MUX audio zakończony bez błędów i bez fallbacku CPU (`fallback_reason=none`).

---

## 1. Wykrycie P400, dostępność Generic w GUI i możliwości D3D11 / dekodera / enkodera

1. **Wykrycie adaptera i dostępność Generic w GUI (`tests/test_generic_universal.py`):**
   - `Generic` jest dostępny w GUI bez flag diagnostycznych (`cmb_encoder` zawiera `generic` niezależnie od vendora), a `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0` poprawnie blokuje ukryty fallback CPU.
2. **Możliwości D3D11 / dekodera / enkodera na `main` (`b6e4b813`, `gyan.dev avcodec-63.dll`):**
   - `tg_get_abi_version() = 2`, `tg_verify_libav_abi() = ABI_OK (63.1.101 / 63.1.101 / 61.1.101)`.
   - Adapter 0 `NVIDIA Quadro P400`: `d3d11_ok=1`, `feature_level=11_1 (0xb100)`, `compositor_ok=True`, `nv12_planar_views=1`, `p010_planar_views=1`, `dec_hevc_main=1`, `dec_hevc_main10=1`, `dec_hevc_main10_4k=1`, `dec_h264=1`, `vp_ok=1` (`P010`/`NV12`/`BGRA`).
   - Probe enkodera `hevc_nvenc` (1080p Main, 1080p Main10, 4K Main, 4K Main10): **FAIL (`status=-32`)**:
     `Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0` / `The minimum required Nvidia driver for nvenc is 610.00 or newer`.
   - Testy ABI (`tests/test_generic_d3d11_abi_compat.py` na `main`): 5 testów planowania wywołujących `probe_encoder_isolated` na P400 zakończyło się `GenericFallback` z powyższego powodu.
3. **Możliwości na gałęzi `fix/p10-38-p400-nvenc13` (FFmpeg `n9.0.1` z `nv-codec-headers n13.0.19.1` z `C:\_DEV\SportCamHUD-builds\ffmpeg_nvenc13\dist\bin`):**
   - `tg_verify_libav_abi()`: `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (n9.0.1) headers 63.20/63.10/61.14`.
   - `hevc_nvenc` na `NVIDIA Quadro P400`:
     - `3840x2160` Main10 (`p010le`): `ok=True`, `hw_frames_input=1`, `sps_profile_idc=2`, `sps_bit_depth_luma=10`, `open_ms=127.7 ms`, `first_packet_ms=220.8 ms`.
     - `3840x2160` Main (`nv12`): `ok=True`, `hw_frames_input=1`, `sps_profile_idc=1`, `sps_bit_depth_luma=8`, `open_ms=116.5 ms`, `first_packet_ms=150.4 ms`.
   - `hevc_qsv` na Adapter 1 `Intel(R) UHD Graphics 730`: `3840x2160` Main10 i Main również `ok=True`.
   - Testy regresyjne (`test_generic_universal`, `test_generic_d3d11_selection`, `test_generic_d3d11_abi_compat`, `test_generic_nvenc_and_cpu_power_fix`, `test_generic_nvml_monitor`): **71 passed, 1 skipped** (skip: brak historycznego `.before_segments_20261112` w czystym checkoucie).

---

## 2. Wyniki testów eksportu (120 oraz 1000 klatek)

Materiał testowy: `D:\GoPro\Testy\TeleM\Video\GX020079.MP4` + `D:\GoPro\Testy\TeleM\Video\Morning_Ride.fit`, layout `def_layout.json` (`sha256: c35242d7bb020ff29be12cf724baf304b532b3c5ecaf0da1bfeded29ef13e38a`), profil `balanced`, `40M`, `QT_QPA_PLATFORM=offscreen`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, Python 3.14 (`py -3.14`), harness `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py`.

| Parametr | Test 120 klatek (`scratch/p400_120f_v4`) | Test 1000 klatek (`scratch/p400_1000f`) |
|---|---|---|
| Status / Exit code | **PASS** (`exit_code=0`) | **PASS** (`exit_code=0`) |
| Backend / Enkoder / Adapter | `generic_d3d11` / `hevc_nvenc` / `NVIDIA Quadro P400` | `generic_d3d11` / `hevc_nvenc` / `NVIDIA Quadro P400` |
| Dekoder / Zero-copy | `D3D11VA` (`zero_copy_decode=1`, `zero_copy_encode=1`) | `D3D11VA` (`zero_copy_decode=1`, `zero_copy_encode=1`) |
| Fallback CPU | `false` (`fallback_reason=none`) | `false` (`fallback_reason=none`) |
| HUD mode | `CPU_PILLOW_RGBA` (`FULL_CANVAS`) | `CPU_PILLOW_RGBA` (`FULL_CANVAS`) |
| Klatki (`decoded / encoded / packets`) | `120 / 120 / 120` | `1000 / 1000 / 1000` |
| FPS początkowy (`frames=30`) | — | `22.13 FPS` |
| FPS szczytowy (`steady_fps`) | — | `24.26 FPS` (przy `450/1000`) |
| FPS końcowy (`steady_fps`) | — | `23.63 FPS` (przy `1000/1000`) |
| Średni `pipeline_fps` | `23.67 FPS` (`5.07 s`) | `23.65 FPS` (`42.28 s`) |
| Średni `real_export_fps` / `render_fps` | `16.46 FPS` (`7.29 s`) | `22.31 FPS` (`44.83 s`) |
| `user_effective_fps` | `12.67 FPS` (`9.47 s`) | `21.51 FPS` (`46.49 s`) |
| Czas całkowity supervisora (`wall_s`) | `19.7 s` | `58.1 s` |
| GPU VideoEncode (`avg / max` PDH) | `58.3% / 72.5%` | `71.8% / 85.7%` |
| GPU VideoDecode (`avg / max` PDH) | `30.2% / 51.4%` | `29.5% / 55.3%` |
| GPU 3D (`avg / max` PDH) | `21.2% / 84.0%` | `62.8% / 100.8%` |
| VRAM `vram_peak_usage` (DXGI procesu) | `1067.6 MB` (`1 067 601 920 B`) | `1072.0 MB` (`1 072 029 696 B`) |
| VRAM systemowy `dedicated_max / shared_max` (PDH) | `1845.6 MiB / 2062.8 MiB` | `1843.7 MiB / 2212.6 MiB` |
| Pomiary mocy (NVML / CPU) | NVML: brak sensora na P400 (`[N/A]`, `samples=0`); Core Temp nieuruchomiony (`samples=0`). Eksport nieblokowany. | NVML: brak sensora na P400 (`[N/A]`, `samples=0`); Core Temp nieuruchomiony (`samples=0`). Eksport nieblokowany. |

---

## 3. Weryfikacja HUD (`def_layout.json`), podglądu GPU i LIVE MUX audio

- **HUD i zgodność podglądu z eksportem:**
  - Zestawiono wizualnie klatki wyekstrahowane z wyjściowego MP4 (`scratch/p400_120f_v4/export_frame_02.png`) oraz zrzut podglądu GPU w oknie GUI (`scratch/p400_120f_v4/gui_preview_label.png`, `preview_tap`: 960×540, `delivered=8/8` w teście 120f i `67/67` w teście 1000f, `errors=0`, `dropped_busy=0`).
  - Potwierdzono obecność, czytelność i zgodną pozycję względem `def_layout.json`: mapy satelitarnej Esri z trasą (`track_map`), kompasu (`compass`), licznika prędkości (`speed_text`) i paska mocy (`POWER`), wykresów kadencji (`fit_cadence_text`) i tętna (`fit_heart_rate_text`), pasków dystansu, wysokości, temperatury i baterii Garmina oraz ikon i danych GoPro (`EXP`, `ISO`, `GP`, `BAT`, `time_display`).
  - Orientacja wideo prawidłowa (`rotation: -180` w metadanych kontenera, `physical_frame_rotation=0`).
- **LIVE MUX audio:**
  - `audio=copy` bezpośrednio z oryginalnego `GX020079.MP4` (`-map 1:a:0? -c:a copy`), bez osobnego pliku audio.

---

## 4. Walidacja wyjściowych MP4 (`ffprobe -count_frames` + pełne dekodowanie)

- **120 klatek (`scratch/p400_120f_v4/export.mp4`, `21 245 354 B`):**
  - Video: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc`, `bt2020nc`, `arib-std-b67` (HLG), `bt2020`, `30000/1001`, `duration=4.004000 s`, `nb_frames=120`, `nb_read_frames=120`, `rotation=-180`.
  - Audio: `aac LC`, `48000 Hz`, `2 ch`, `duration=3.989333 s`, `nb_frames=187`, `nb_read_frames=187`.
  - Pełne dekodowanie `ffmpeg -v error -xerror -i export.mp4 -f null -`: **`DECODE_RC=0`**.
- **1000 klatek (`scratch/p400_1000f/export.mp4`, `165 917 037 B`):**
  - Video: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc`, `bt2020nc`, `arib-std-b67` (HLG), `bt2020`, `30000/1001`, `duration=33.366667 s`, `nb_frames=1000`, `nb_read_frames=1000`, `rotation=-180`.
  - Audio: `aac LC`, `48000 Hz`, `2 ch`, `duration=33.365333 s`, `nb_frames=1564`, `nb_read_frames=1564`.
  - Pełne dekodowanie `ffmpeg -v error -xerror -i export.mp4 -f null -`: **`DECODE_1000_RC=0`**.

---

## 5. Procesy, katalogi TEMP i zakres gałęzi poprawki

- **Osierocone procesy:** `0` (brak aktywnych procesów `python*`, `ffmpeg*`, `ffprobe*`, `mpv*` po zakończeniu testów).
- **Katalogi `TEMP`:** `generic_d3d11_real_export.py` nie wywołuje `ctrl.cleanup_temporary_resources()` przy zamknięciu skryptu, przez co w `%TEMP%` pozostały katalogi `SportCamHUD_prepared_gen_42xte4rb` (test 120f) i `SportCamHUD_prepared_gen_x84tdz9l` (test 1000f) oraz dwa katalogi z wcześniejszych nieudanych prób uruchomienia (`SportCamHUD_prepared_gen_dj4f6hf4`, `SportCamHUD_prepared_gen_k6l3h8o4`).
- **Zmiany na gałęzi `fix/p10-38-p400-nvenc13` (bez scalania do `main`):**
  - `runtime/generic/ffmpeg_runtime_manifest.json` — aktualizacja sum SHA-256 i rozmiarów dla FFmpeg `n9.0.1` zbudowanego z `nv-codec-headers n13.0.19.1` (NVENC API `13.0`, zgodne z Pascalem `582.78+` i nowszymi GPU).
  - `tools/generic_d3d11_real_export.py` oraz `tools/cut_export_probe.py` — wywołanie `load_generic_dll()` po dodaniu `PROJECT_ROOT` do `sys.path` i przed importem `PySide6` (uniknięcie konfliktu `RUNTIME_SEPARATION` z `PySide6\avcodec-63.dll`).
  - `runtime/generic/bin/` (nieśledzone binaria runtime): wgrane 5 DLL z `C:\_DEV\SportCamHUD-builds\ffmpeg_nvenc13\dist\bin`, zweryfikowane przez `provision_runtime.py --check` (`provision: OK`).
- **Repozytorium produkcyjne `C:\_DEV\SportCamHUD-generic` oraz gałąź `main`:** nietknięte, bez merge i bez push.
