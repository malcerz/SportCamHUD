# SportCamHUD 1.19.0 — P10.59L10e: Walidacja krzyżowa skalera Box-Lanczos (`8ddd9251`) na DELLUCK (Quadro P400 + Intel UHD 730)

- **Data:** 2026-12-16
- **Stanowisko:** `DELLUCK` (Windows 11, Python `3.14`)
- **Decyzja końcowa:** **`GO` (`PASS`)**
- **Baza publiczna (`1.19.0`):** `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`origin/main`)
- **Gałąź walidacyjna / commit:** `validation/p10-59l10c` @ `8ddd9251c45e62638e585a977096b885bbb52648` (`P10.59L10b: GPU 2x box-prefilter + Lanczos-3 scaler for Generic D3D11`)
- **Zabezpieczony stan przed aktualizacją:**
  - Gałąź `main` pozostała nietknięta na `21d38a8` (`P10.59L8e`) oraz utworzono gałąź zapasową `backup/p10-59l8e-21d38a8`.
  - Backup konfiguracji, `def_layout.json`, diffu i listy zmian w `C:\_DEV\_backup_P10_59L10C_20261216_072555`.
- **Nowa DLL Generic (`runtime/generic/bin/sc_h_d3d11_generic.dll`):**
  - Rozmiar: `120320` B
  - SHA-256: `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
  - Bez pobierania historycznego wydania z URL i bez przebudowy bibliotek.

---

## 1. Platforma sprzętowa i weryfikacja środowiska

| Adapter (Generic D3D11) | Vendor / Device ID | Sterownik | Enkoder w eksporcie |
|---|---|---|---|
| **NVIDIA Quadro P400** (`adapter=0`) | `0x10DE:0x1CB3` | `32.0.15.8278` | `hevc_nvenc` (`bin_pascal`) |
| **Intel(R) UHD Graphics 730** (`adapter=1`) | `0x8086:0x4692` | `32.0.101.7092` | `hevc_qsv` |

- `python tools/provision_runtime.py --check --no-download --vendors generic`: **`provision: OK`** (komplet `generic` i `generic_pascal`).
- Weryfikacja ABI v2: `sc_h_generic_get_abi_version() == 2`, `sc_h_generic_verify_libav_abi() == 0` (`ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14`).
- Ukierunkowane testy pakietu L10c (`test_p10_59l10b_box_lanczos.py`, `test_p10_59l10a_generic_adaptive_scaler.py`, `test_generic_d3d11_abi_compat.py`, `test_runtime_release_provisioning.py`): **`30 passed, 1 skipped`**.

---

## 2. Walidacja rzeczywistych eksportów (`generic_d3d11_real_export.py`)

Materiały testowe:
- **HLG 10-bit (`3840×2160`, `yuv420p10le`, `bt2020nc / arib-std-b67`, `pc`, obrót `180°`):** `D:\GoPro\2026-10-30\GX010411.MP4` + `2026-10-30_06-26-42.fit`
- **SDR 8-bit (`3840×2160`, `yuv420p`, `tv`):** `D:\GoPro\SportCamComparator\tests\artifacts\export_4k_test.mp4` + `2026-10-30_06-26-42.fit`

| Adapter | Scenariusz | Tryb / Skaler (`reason`) | Klatki | Czas renderu [s] | Wydajność [FPS] | `step_p50` [ms] | Wyjście (`ffprobe`) |
|---|---|---|---:|---:|---:|---:|---|
| **Quadro P400** | `4K → 480p` HLG (`5M`) | `auto` → `lanczos` (`non_target_gpu_keep_lanczos`) | 300 | 3.218 | **93.22** | 10.166 | `854×480`, `yuv420p10le`, `arib-std-b67` |
| **Quadro P400** | `4K → 480p` HLG (`5M`) | `forced` → `box_lanczos` (`forced_by_env:box_lanczos`) | 300 | 2.497 | **120.15** (`+28.9%`) | 7.655 | `854×480`, `yuv420p10le`, `arib-std-b67` |
| **Quadro P400** | `4K → 480p` SDR (`5M`) | `auto` → `lanczos` (`non_target_gpu_keep_lanczos`) | 300 | 2.684 | **111.79** | 8.453 | `854×480`, `yuv420p`, `bt709` |
| **Quadro P400** | `4K → 480p` SDR (`5M`) | `forced` → `box_lanczos` (`forced_by_env:box_lanczos`) | 300 | 2.076 | **144.49** (`+29.3%`) | 6.706 | `854×480`, `yuv420p`, `bt709` |
| **Quadro P400** | `4K → 1080p` HLG (`15M`) | `auto` → `lanczos` (`non_target_gpu_keep_lanczos`) | 150 | 1.916 | **78.27** | 12.077 | `1920×1080`, `yuv420p10le`, `arib-std-b67` |
| **Quadro P400** | `4K → 4K` HLG (`40M`) | `auto` → `unscaled` (`dimensions_match_no_scaling`) | 150 | 3.516 | **42.66** | 8.654 | `3840×2160`, `yuv420p10le`, `arib-std-b67` |
| **Intel UHD 730** | `4K → 480p` HLG (`5M`) | `auto` → `lanczos` (`non_target_gpu_keep_lanczos`) | 300 | 4.968 | **60.38** | 15.834 | `854×480`, `yuv420p10le`, `arib-std-b67` |
| **Intel UHD 730** | `4K → 480p` HLG (`5M`) | `forced` → `box_lanczos` (`forced_by_env:box_lanczos`) | 300 | 3.285 | **91.33** (`+51.3%`) | 10.619 | `854×480`, `yuv420p10le`, `arib-std-b67` |
| **Intel UHD 730** | `4K → 480p` SDR (`5M`) | `auto` → `lanczos` (`non_target_gpu_keep_lanczos`) | 300 | 4.706 | **63.74** | 15.469 | `854×480`, `yuv420p`, `bt709` |
| **Intel UHD 730** | `4K → 480p` SDR (`5M`) | `forced` → `box_lanczos` (`forced_by_env:box_lanczos`) | 300 | 3.248 | **92.36** (`+44.9%`) | 10.468 | `854×480`, `yuv420p`, `bt709` |
| **Intel UHD 730** | `4K → 1080p` HLG (`15M`) | `auto` → `lanczos` (`non_target_gpu_keep_lanczos`) | 150 | 4.465 | **33.59** | 29.210 | `1920×1080`, `yuv420p10le`, `arib-std-b67` |

- Wszystkie 11 eksportów zakończyło się kodem `0`, `fallback_reason=none`, z poprawnym kontraktem rotacji (`-180°` dla HLG) oraz brakiem wiszących procesów `python`/`ffmpeg`.
- Na **Intel UHD 730** (pomiar SoC/RAPL Level Zero) wymuszenie `box_lanczos` obniżyło również zużycie energii dla 300 klatek: `0.1068 → 0.0836 Wh` (`-21.7%`) dla HLG oraz `0.0906 → 0.0833 Wh` (`-8.1%`) dla SDR.

---

## 3. Bramka jakościowa pre-encode (`4K → 480p`, `854×480`)

Porównanie `sc_h_generic_debug_composite_still` względem referencji programowej `FFmpeg scale=854:480:flags=lanczos` (średnia z klatek `30, 120, 240`, płaszczyzna `Y`):

| Materiał | Adapter | Skaler | `SSIM` (`Y`) | `PSNR` [dB] | `MAE` (`Y`) |
|---|---|---|---:|---:|---:|
| **HLG 10-bit** | Quadro P400 | `lanczos` | `1.00000` | `77.54` | `0.0184` |
| **HLG 10-bit** | Quadro P400 | `box_lanczos` | `0.99999` | `61.50` | `0.2842` |
| **HLG 10-bit** | Intel UHD 730 | `lanczos` | `1.00000` | `77.60` | `0.0182` |
| **HLG 10-bit** | Intel UHD 730 | `box_lanczos` | `0.99999` | `61.50` | `0.2841` |
| **SDR 8-bit** | Quadro P400 | `lanczos` | `0.99999` | `60.64` | `0.0561` |
| **SDR 8-bit** | Quadro P400 | `box_lanczos` | `0.99999` | `57.96` | `0.0810` |
| **SDR 8-bit** | Intel UHD 730 | `lanczos` | `0.99999` | `60.64` | `0.0561` |
| **SDR 8-bit** | Intel UHD 730 | `box_lanczos` | `0.99999` | `57.96` | `0.0810` |

---

## 4. Wnioski

1. **Brak regresji na obcych GPU:** Zarówno na **NVIDIA Quadro P400**, jak i na **Intel UHD Graphics 730** domyślny tryb `auto` zachowuje `lanczos` (`480p`/`1080p`) oraz `unscaled` (`4K`).
2. **Pełna kompatybilność `box_lanczos` na P400 i UHD 730:** Ścieżka `SC_H_GENERIC_SCALER=box_lanczos` działa poprawnie dla SDR 8-bit (`NV12`) i HLG 10-bit (`P010`), spełnia bramkę jakościową (`SSIM >= 0.99999`) oraz daje wyraźny zysk wydajnościowy (`+28.9%..+29.3%` na P400, `+44.9%..+51.3%` na UHD 730).
