# Raport walidacji Generic GPU HUD RC1 — NVIDIA Quadro P400

**Data testu:** 2026-11-18  
**Wersja pakietu:** `Generic-GPU-HUD-RC1-2026-11-17` (SportCamHUD 1.15, `git_head: e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802`)  
**Status końcowy:** **FAIL** *(UNSUPPORTED w bieżącym runtime FFmpeg 9.0.1 na sterowniku 582.78 / Pascal — nie przenosić wyniku na RTX 5070 Ti ani nowsze architektury NVIDIA)*  
**Rekomendowany renderer na tym GPU:** **brak rozstrzygającej różnicy** *(eksport Generic D3D11 + `hevc_nvenc` zablokowany na etapie otwierania enkodera; GPU HUD pozostawić domyślnie **OFF**)*

---

## 1. Weryfikacja pakietu i integralności

- **Katalog roboczy:** `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1`
- **Środowisko Python:** CPython `3.14.7` x64 (`.venv`), zależności z `requirements-rc1.txt`.
- **SHA-256 DLL RC1 (`build\generic_gpu_hud_rc1\telem_d3d11_generic.dll`):**  
  `1275ee5b2339b610531792f9590b3208d0284cc11a427847501dd9013b0b3fd1` — **ZGODNY** z oczekiwanym.
- **Wynik `python tools/verify_generic_gpu_hud_rc1.py`:** `PASS` (594 pliki, ABI v2, `ABI_OK`, `avcodec 63.1.101 / 9.0.1-full_build-www.gyan.dev`, `gpu_hud_supported=true`, `gpu_hud_default_enabled=false`).
- Kod aplikacji, FFmpeg oraz biblioteki DLL nie zostały zmodyfikowane ani podmienione.

---

## 2. Konfiguracja sprzętowa i preflight (`CheckOnly`)

| Parametr | Wartość |
|---|---|
| CPU | 12th Gen Intel(R) Core(TM) i5-12400 (6C/12T, 2.50 GHz bazowe) |
| RAM | 31.7 GB |
| System | Windows 11 Pro 64-bit (Build 26300) |
| GPU (AdapterIndex 0) | **NVIDIA Quadro P400** (Pascal GP107, `PCI\VEN_10DE&DEV_1CB3`, LUID `00000000:0000c11e`) |
| Wersja sterownika | `582.78` (`32.0.15.8278`, 2026-06-25, gałąź R580 — NVENC API `13.0`) |
| Pamięć GPU | 2048 MiB nominalnie (`1966.6 MiB` DXGI dedicated) + 15.85 GiB współdzielonej |
| D3D11 / Feature Level | `True` / `11_1` (`0xB100`) |
| Direct2D 1.0 / 1.1 / GPU HUD | `d2d10=True`, `d2d11=True`, `compositor=True`, `gpu_hud=True`, `gpu_hud_caps=511`, `tier=full_gpu_hud` |
| Dekoder sprzętowy HEVC Main10 | `dec_hevc_main10=1`, `dec_hevc_main10_4k=1`, `vp_p010_in/out=1` |
| Czujnik mocy NVML | N/D (`NVML_ERROR_NOT_SUPPORTED` / `nvidia-smi: [N/A]` — Quadro P400 nie ma czujnika poboru mocy) |
| Preflight (`-CheckOnly`) | `READY` (`exit=0`) — sam preflight nie otwiera enkodera `hevc_nvenc` |

---

## 3. Materiał testowy i przebieg próby

- **Wideo:** `D:\GoPro\Testy\TeleM\Video\GX020079.MP4` (4K HEVC Main10 HLG, rotacja `-180°`, AAC 48 kHz stereo)
- **FIT:** `D:\GoPro\Testy\TeleM\Video\Morning_Ride.fit`
- **Layout:** `C:\Users\adminik\AppData\Local\SportCamHUD\session\active_layout.json` (`effective_layout_sha256=fd1d3cbfc2b452d49b0ca4fcf7bcb044e58e031f28feefd4eace582e938cfe02`)
- **Polecenie Test A (Pillow):**  
  `tools/validate_generic_gpu_hud_vendor.ps1 -Vendor NVIDIA -AdapterIndex 0 -Dll ... -Encoder hevc_nvenc -HudRenderer Pillow -Video ... -Fit ... -Layout ... -OutputDir .\results\NVIDIA_P400_A_Pillow -MaxFrames 120 -NoDebugDump`

### Wynik Test A (`NVIDIA_P400_A_Pillow`)

- **Exit code:** `1` (`NVIDIA FAIL: Harness failed with exit 1; do not retry automatically`)
- **Etap błędu:** `plan_generic_export` → `probe_encoder(hevc_nvenc)` przed uruchomieniem renderera HUD i przed zakodowaniem jakiejkolwiek klatki (`export_wall_s = 1.76 s`).
- **Dokładny komunikat z `run.log`:**
  ```text
  [GENERIC D3D11 PROBE] adapter=0 'NVIDIA Quadro P400' luid=00000000:0000c11e encoder=hevc_nvenc ok=False sps_profile=0 depth=0 hw_input=0 isolated=True wall_ms=846 msg=avcodec_open2(hevc_nvenc, p010le 3840x2160) failed: Function not implemented
  [GENERIC] CPU fallback forbidden: no hardware encoder passed the probe; required HEVC Main10 (HLG preserve)
  ```
- Zgodnie z instrukcją RC1 (`README_RC1.md`, `TEST_NVIDIA.md`):
  - **Nie wykonano automatycznych powtórek.**
  - **Nie przełączono na CPU fallback, Media Foundation (`hevc_mf`) ani natywny `telem_nvenc_p400.dll`.**
  - **Nie uruchomiono Test B (`Direct2D`)**, ponieważ błąd występuje deterministycznie w `avcodec_open2(hevc_nvenc)` zanim jeszcze zainicjalizowany zostanie jakikolwiek renderer HUD.
  - Zweryfikowano brak procesów osieroconych (`orphans=0`).

---

## 4. Diagnoza przyczyny źródłowej (Main10 oraz SDR 8-bit)

Przeprowadzono diagnostyczny probe enkodera (`src.ffmpeg.generic_d3d11.probe_encoder` + bezpośredni test `ffmpeg.exe -loglevel verbose`) dla **obu formatów** (Main10 `p010le` oraz SDR 8-bit `nv12`) i **obu rozdzielczości** (4K i 1080p) na adapterze 0 (`NVIDIA Quadro P400`):

| Konfiguracja `hevc_nvenc` (D3D11) | Status | Wynik `avcodec_open2` | Komunikat libavcodec |
|---|---:|---|---|
| 3840x2160 Main10 (`p010le`) | `-32` | `FAIL (Function not implemented)` | `Required NVENC API: 13.1 Found: 13.0 (min driver 610.00+)` |
| 1920x1080 Main10 (`p010le`) | `-32` | `FAIL (Function not implemented)` | `Required NVENC API: 13.1 Found: 13.0 (min driver 610.00+)` |
| 3840x2160 Main 8-bit (`nv12`) | `-32` | `FAIL (Function not implemented)` | `Required NVENC API: 13.1 Found: 13.0 (min driver 610.00+)` |
| 1920x1080 Main 8-bit (`nv12`) | `-32` | `FAIL (Function not implemented)` | `Required NVENC API: 13.1 Found: 13.0 (min driver 610.00+)` |

Dokładny log z biblioteki `libavcodec` (`9.0.1-full_build-www.gyan.dev` dołączonej w pakiecie RC1):

```text
[hevc_nvenc] Loaded Nvenc version 13.0
[hevc_nvenc] Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0
[hevc_nvenc] The minimum required Nvidia driver for nvenc is 610.00 or newer
```

### Kluczowe wnioski techniczne

1. **Przyczyną nie jest brak sprzętowego wsparcia Main10 na Quadro P400** (lokalny log `D:\GoPro\2026-10-29\20261029-1455.log` potwierdza, że ta sama karta koduje 4K HEVC Main10 HLG przez natywny `telem_nvenc_p400.dll` z wydajnością 37.8 fps).
2. **Przyczyną jest niezgodność wersji NVENC API w dołączonym buildzie FFmpeg 9.0.1 (`avcodec 63.1.101`)**: build `gyan.dev` 9.0.1 został skompilowany z nagłówkami `nv-codec-headers` wymagającymi **NVENC API 13.1 (sterownik NVIDIA ≥ 610.00)**.
3. **Architektura Pascal (Quadro P400 / GP107)** ma sterownik `582.78` (gałąź R580, **NVENC API 13.0**), a sterowniki serii `610.00+` nie obsługują kart Pascal — w efekcie `hevc_nvenc` w RC1 jest zablokowany zarówno dla 10-bit Main10/HLG, jak i dla 8-bit SDR (`nv12`).
4. Z tego powodu wykonanie testu na materiale SDR 8-bit na Quadro P400 również jest niemożliwe bez zmiany wersji `libavcodec`/FFmpeg w runtime (czego regulamin testu RC1 zabrania).

---

## 5. Tabela wyników A/B, pamięci, poboru mocy i obrazu

| Metryka | Test A (Pillow) | Test B (Direct2D) | Uwagi |
|---|---|---|---|
| FPS aktywnego potoku | N/D (FAIL w probe) | N/D (nie uruchomiono) | Błąd `avcodec_open2` (`ENOSYS -32`) przed startem kodowania |
| FPS całego eksportu / sesji | N/D | N/D | `export_wall_s = 1.76 s` do przerwania |
| Procentowa różnica FPS | N/D | N/D | — |
| Czasy etapów / HUD upload | N/D | N/D | — |
| Pamięć RAM / GPU / pobór mocy | RSS max w fazie load ~0.9 GB; NVML power N/D | N/D | Brak czujnika mocy na P400 |
| Poprawność MP4 / różnice wizualne | Brak pliku wyjściowego `export.mp4` | Brak pliku wyjściowego | `finish_rc` N/D, `orphans=0` |

---

## 6. Rekomendacja

- **Status dla NVIDIA Quadro P400 (sterownik 582.78, RC1 z FFmpeg 9.0.1):** **FAIL / UNSUPPORTED**.
- **Rekomendowany renderer:** **brak rozstrzygającej różnicy** (test A/B zablokowany przez wymaganie NVENC API 13.1 / sterownik ≥ 610.00 w dołączonym FFmpeg 9.0.1; na Quadro P400 nie włączać Generic D3D11 GPU HUD).
- **Ważne zastrzeżenie (`TEST_NVIDIA.md`):** Wynik dotyczy **wyłącznie** NVIDIA Quadro P400 (Pascal, driver 582.78, NVENC API 13.0). **Nie przenosić** go na RTX 5070 Ti ani inne nowsze karty NVIDIA ze sterownikiem ≥ 610.00.
- **Sugestia na kolejne kroki (poza zakresem tego testu):** Jeśli Generic D3D11 ma obsługiwać starsze karty NVIDIA (gałąź R580 / NVENC 13.0), pakiet runtime wymaga builda FFmpeg skompilowanego z `nv-codec-headers` ≤ 13.0 (lub osobnej walidacji na GPU ze sterownikiem ≥ 610.00, np. RTX 5070 Ti).

---

## 7. Zachowane artefakty

- Logi i dowody próby Test A: `results\NVIDIA_P400_A_Pillow\` (`result.json`, `input_identity.json`, `run.log`, `run.err.log`, `export.log`, `exit.txt`, `attempt.txt`) oraz `results\NVIDIA_P400_A_Pillow_metrics.csv`.
- Diagnostyka `probe_encoder` (4K/1080p, Main10 i SDR 8-bit): `results\NVIDIA_P400_nvenc_probe.json`.
