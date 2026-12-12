# RAPORT GENERIC P10.59L5 — walidacja P400 / UHD 730 (DELLUCK)

Stanowisko: DELLUCK (Intel UHD Graphics 730 32.0.101.7092, NVIDIA Quadro P400 32.0.15.8278)
Commit: 57e6f969a643113292497802f55710b5a908ead3 (lokalny main, 11 przed origin/main)
Dane użytkownika (def_layout.json z fontem Digital-7 Mono PL) nietknięte. Dysk Z: nie używany. Zero plików audio pośrednich.

## 1. Eksporty sprzętowe (120 klatek, VBR 40 Mb/s, HUD + podgląd GPU)

| # | Test | rc | wall | pipeline FPS | real FPS | wynik | bitrate |
|---|------|----|------|--------------|----------|-------|---------|
| 1 | Generic D3D11 P400 4K HLG | 0 | 15.26 s | 50.11 | 26.03 | HEVC Main10 3840x2160 bt2020/HLG | 42.48 Mb/s |
| 2 | Generic D3D11 P400 1080p | 0 | 12.43 s | 76.33 | 39.58 | HEVC Main10 1920x1080 bt2020/HLG | 44.01 Mb/s |
| 3 | NVIDIA Pascal Native 4K HEVC | 0 | 13.34 s | 28.45 | 28.45 | HEVC Main10 4K | 42.72 Mb/s (mean QP 29.99, QP 29–33) |
| 4 | Generic D3D11 UHD 730 SDR 1080p | 0 | 12.57 s | 54.63 | 34.89 | HEVC Main 1080p bt709, hevc_qsv | 40.32 Mb/s |
| 5 | Intel Native UHD 730 HEVC | 0 | 15.6 s | — | 17.76 | HEVC Main10 4K, onevpl_hevc | 43.00 Mb/s |

Adaptery: P400 i UHD 730 przełączane poprawnie; testy 1–2 używają bin_pascal. Dekodowanie rc=0, DTS ścisłe, PTS unikalne, audio aac (Pascal Native: audio=copy, LIVE MUX), 8 klatek podglądu w każdym teście.

## 2. CLI NVENC (API 13.0, runtime/common/ffmpeg/ffmpeg.exe)
- h264_nvenc: rc=0.
- hevc_nvenc + NVDEC + scale_cuda + overlay_cuda: "Loaded Nvenc version 13.0", 30 klatek, rc=0.

## 3. libmpv (nowy build, 54 eksporty, API 2.5)
- pytest test_mpv_hdr_preview_options + test_mpv_hwdec: 14 passed.
- --test-first-preview: first_visible 4.246 s.
- GUI: HLG 4K (d3d11va, gpu-next, bt.2020/HLG, wasapi, seek, step klatek, drops=0), SDR 1080p HEVC (bt.709, drops=0), SDR 4K H.264 (dec_drops=0, frame_drops=2).

## 4. Pascal QP i wydajność
- test_nvidia_qp_stats + test_p10_54e + test_single_pass_gpmf_and_dll_isolation: **26 passed, 1 failed**.
- FAIL: test_qp_stats_real_4k_export, linia 264 — test szuka `test_qp_stats_120f.log`, a eksport (render_mixin.reserve_export_log_path) zapisuje `test_qp_stats_120f_out.log`. Eksport i QP (120 wierszy CSV, zmienne QP) są poprawne; to niezgodność ścieżki logu w teście, nie błąd enkodera. Nie naprawiano (poza zakresem).
- Test wydajności 300f (Contract B) PASSED: pipeline 53.50 FPS.
- A/B 300 klatek P400: baseline 644463f — pipeline 69.77 FPS, wall 52.40, avg QP 28.447; obecny 57e6f969 — pipeline 70.19, wall 57.98, avg QP 28.450. Brak regresji.
- Inne zestawy (pascal portable, gauge, rename, cuda_not_offered, gpl_pins, vendor isolation, e2, license, ux): 73 passed.
