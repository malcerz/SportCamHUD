# SportCamHUD — P10.45: końcowa walidacja NVIDIA Pascal i Intel UHD 730

- **Data:** 2026-11-26
- **Stanowisko:** komputer służbowy — Intel Core i5-12400 + **Intel(R) UHD Graphics 730** (sterownik `32.0.101.7092`) + **NVIDIA Quadro P400** (Pascal GP107, `cc 6.1`, 2048 MiB VRAM, sterownik `582.78` / `32.0.15.8278`, max NVENC API `13.0`)
- **Repozytorium:** `malcerz/SportCamHUD`
- **Gałąź kodu:** `integration/p10-42-unified` (nie scalono do `main`)
- **Commit bazowy:** `ab7ecb716c22314e761bcc6e6adc890ef7e4c31e`
- **Commit końcowy (z poprawkami P10.45):** `51cd353db339dffc505a8151fbd0e6bf32434c5e`
- **Katalog roboczy:** `C:\_DEV\SportCamHUD-p10-40-clean` (istniejący czysty checkout; `SportCamHUD-generic` i pozostałe katalogi nietknięte)
- **Materiał testowy (kanoniczny z `BENCHMARKS.md`):** `D:\GoPro\Testy\TeleM\Video\GX020079.MP4` (4K HEVC Main 10 HLG, `rotation=-180`, 1131 klatek) + `D:\GoPro\Testy\TeleM\Video\Morning_Ride.fit` (lokalna kopia pliku FIT dla `GX020079`, zgodna z P10.38–P10.40), layout `def_layout.json` (`sha256: c35242d7bb020ff29be12cf724baf304b532b3c5ecaf0da1bfeded29ef13e38a`)
- **Werdykt zbiorczy:**
  - **Odzyskanie i dystrybucja natywnej DLL Pascal (`telem_nvenc_p400.dll`):** **PASS**
  - **Generic P400 HEVC Main10 HLG (4K, 120f i 1000f):** **PASS**
  - **NVIDIA Native Pascal HEVC (4K, 120f):** **PASS**
  - **NVIDIA Native Pascal HEVC (1080p, 120f):** **PASS (jawne przekierowanie do Generic D3D11 na P400, bez CPU)**
  - **NVIDIA CUDA HEVC (4K, 120f):** **BLOCKED** (wspólny `runtime/common/ffmpeg/ffmpeg.exe` wymaga NVENC API `13.1` / sterownika `>= 610.00`, podczas gdy Pascal P400 ma sterownik `582.78` / NVENC API `13.0`)
  - **Generic Intel UHD 730 QSV (4K, 120f):** **PASS**
  - **Intel Native QSV (4K, pełny klip 1130f):** **PASS**
  - **Kontrole poprawności (auto-selekcja NVENC 13.0, GUI Generic, podgląd bez zielonego obrazu, LIVE MUX, ffprobe + pełne dekodowanie, anulowanie i ponowienie, brak wycieków TEMP i procesów):** **PASS**

---

## 1. Odzyskanie i trwała dystrybucja natywnej DLL Pascal (`telem_nvenc_p400.dll`)

### 1.1 Analiza pochodzenia, SDK, ABI i funkcjonalności

Przeszukano wszystkie lokalne katalogi na stanowisku P400 (`C:\_DEV`, `F:\_DEV`). Historyczna kopia `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` (`1 783 808 B`, z 2026-10-29 17:05) nie występuje na żadnym ze stanowisk. Natomiast na obu stanowiskach (RTX i P400: `C:\_DEV\SportCamHUD-generic\runtime\nvidia\bin\telem_nvenc_p400.dll`, `SportCamHUD_Generic_GPU_HUD_RC1`, `SportCamHUD-builds`) znajduje się identyczna co do bajtu biblioteka produkcyjna:

| Parametr | Wartość zweryfikowana |
|---|---|
| Plik | `runtime/nvidia/bin/telem_nvenc_p400.dll` |
| Rozmiar | `1 745 920 B` |
| SHA-256 | `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` |
| PE Timestamp (UTC) | `2026-10-29T12:41:15+00:00` |
| Kompilator | `clang version 23.1.3` (`llvm-mingw-20261006-ucrt-x86_64`) |
| NVENC SDK / API | **13.0** (`0x7001000d` -> `NVENCAPI_MAJOR_VERSION=13, NVENCAPI_MINOR_VERSION=0`, zgodna ze sterownikiem `582.78`) |
| ABI `TelemFrameState` | `648 B` (`0x288`, potwierdzone w dezasemblacji `D3D11NvencPipeline::SetTelemetry` — 100% zgodne z `TELEM_FRAME_STATE_LEGACY_SIZE = 648` w `src/ffmpeg/nvidia_config.py`) |
| ABI `TelemIndicatorDesc` | `1236 B` (`0x4d4` — 100% zgodne z `nvidia_config.py`) |
| ABI `TelemNvencConfig` | `1124 B` (`0x464` — 100% zgodne z `nvidia_config.py`) |
| Eksporty C API | Pełne 25 funkcji `telem_nvenc_*` (w tym `telem_nvenc_set_preview_tap`, `telem_nvenc_poll_preview_frame`, `telem_nvenc_set_hud_rotation`) |
| Weryfikacja sprzętowa P400 | **PASS** — 4K HEVC Main10 HLG, HUD `def_layout.json`, `rotation=-180`, LIVE MUX audio, podgląd `960x540` 2 FPS bez zielonego obrazu, pełne dekodowanie `RC=0`, anulowanie i ponowienie `RC=0` |

*(Uwaga: lokalnie istnieje także wariant P1.6 z cullingiem trasy `telem_nvenc_p400_cull.dll`, `1 797 120 B`, SHA-256 `ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234`, `PE 2026-10-31T13:06:48Z`; domyślną biblioteką pozostaje `telem_nvenc_p400.dll` zgodnie z `NVIDIA_P400_ENABLE_CULL_DEFAULT = False`.)*

### 1.2 Trwała dystrybucja GitHub Release i automatyczny provisioning

- **GitHub Release:** [`nvidia-native-pascal-9ae958ea`](https://github.com/malcerz/SportCamHUD/releases/tag/nvidia-native-pascal-9ae958ea) (prerelease, `--latest=false`)
- **Archiwum:** `telem-nvenc-p400-win-x64.zip` (`598 312 B`, SHA-256 `4f524731180edf904a91e89e5b2e75372711a229cab97b0cf82f59e39902aa64`), zawierające `telem_nvenc_p400.dll` + `manifest.json`
- **URL dystrybucji:** `https://github.com/malcerz/SportCamHUD/releases/download/nvidia-native-pascal-9ae958ea/telem-nvenc-p400-win-x64.zip`
- **Weryfikacja auto-provisioningu:** usunięto lokalną `runtime/nvidia/bin/telem_nvenc_p400.dll`, uruchomiono `py -3.14 tools/provision_runtime.py --vendors nvidia` -> `[nvidia] downloaded runtime/nvidia/bin/telem_nvenc_p400.dll`, następnie `provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` -> **`provision: OK`**.
- **Komponenty odrębne zachowane bez zmian:**
  - Nowoczesna DLL NVIDIA (AV1 / Turing+): `runtime/nvidia/bin/telem_nvenc_native.dll` (`3 980 116 B`, SHA-256 `e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3`, release `nvidia-native-av1-ac15fed`) — **nietknięta**.
  - Biblioteki FFmpeg Generic NVENC 13.0 (`runtime/generic/bin_pascal/*.dll`) — **nietknięte**.

---

## 2. Wyniki walidacji sprzętowej (macierz P10.45)

Wszystkie próby uruchomiono sekwencyjnie pod nadzorem `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` (`QT_QPA_PLATFORM=offscreen`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, profil `balanced`, `40M` dla 4K / `20M` dla 1080p, `rotation=auto`). Nie uruchamiano prób AV1 na P400.

| Backend | Rozdzielczość | Klatki | Status | Adapter GPU / Enkoder | Fallback | FPS (`pipeline` / `render` / `eff`) | VRAM peak | Moc | `ffprobe` (wideo / HLG / audio) | Dekodowanie `ffmpeg -xerror` |
|---|---|---:|---|---|---|---|---|---|---|---|
| **Generic P400 HEVC Main10 HLG** | 4K (`3840x2160`) | 120 | **PASS** | `NVIDIA Quadro P400` / `hevc_nvenc` (`bin_pascal` NVENC 13.0) | `none` | `18.77 / 12.36 / 10.08` (`wall=12.7s`, `sv=28.0s`) | `1017.9 MiB` (`1 067 327 488 B`) | NVML: brak sensora na P400 (`0` próbek) | `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; `aac 48kHz 2ch` `187/187` (`3.989s` vs `4.004s`) | `RC=0` |
| **Generic P400 HEVC Main10 HLG** | 4K (`3840x2160`) | 1000 | **PASS** | `NVIDIA Quadro P400` / `hevc_nvenc` (`bin_pascal` NVENC 13.0) | `none` | `22.38 / 21.08 / 20.19` (`wall=50.3s`, `sv=67.3s`) | `1022.4 MiB` (`1 072 029 696 B`) | NVML: brak sensora na P400 (`0` próbek) | `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `1000/1000`, `rot=-180`; `aac 48kHz 2ch` `1564/1564` (`33.365s` vs `33.367s`) | `RC=0` |
| **NVIDIA Native Pascal HEVC** | 4K (`3840x2160`) | 120 | **PASS** | `NVIDIA Quadro P400` / `telem_nvenc_p400.dll` (`9ae958ea`, NVENC 13.0) | `none` | `19.1` (DLL wall `6.29s`) / `112.80` (loop) (`wall=11.1s`, `sv=55.1s`) | `599.9 MB` (raport DLL) | NVML: brak sensora na P400 (`0` próbek) | `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; `aac 48kHz 2ch` `188/188` (`4.011s` vs `4.004s`) | `RC=0` |
| **NVIDIA Native Pascal HEVC** | 1080p (`1920x1080`) | 120 | **PASS (routed)** | Jawne przekierowanie `_resolution_route_notice` -> **Generic D3D11** (`NVIDIA Quadro P400` / `hevc_nvenc`, bez CPU) | `none` | `72.96 / 31.73 / 17.18` (`wall=7.8s`, `sv=25.5s`) | `821.9 MiB` (`861 798 400 B`) | NVML: brak sensora na P400 (`0` próbek) | `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; `aac 48kHz 2ch` `187/187` (`3.989s` vs `4.004s`) | `RC=0` |
| **NVIDIA CUDA HEVC** | 4K (`3840x2160`) | 120 | **BLOCKED** | `runtime/common/ffmpeg/ffmpeg.exe` (`gyan.dev 2026-08-17`) odrzucony przez sterownik P400 (`582.78`): `Required: 13.1 Found: 13.0 / min driver 610.00` | brak cichego fallbacku (`exit_code=1`) | — | — | — | — | — |
| **Generic Intel UHD 730 QSV** | 4K (`3840x2160`) | 120 | **PASS** | `Intel(R) UHD Graphics 730` (adapter 1) / `hevc_qsv` (`zero_copy=1/1`) | `none` | `16.56 / 10.96 / 8.53` (`wall=15.0s`, `sv=27.5s`) | `1205.6 MiB` (`1 264 164 864 B`) | **Intel Level Zero (SoC/RAPL)**: śr. `55.08 W`, max `63.34 W`, `0.2076 Wh` (`26` próbek) | `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; `aac 48kHz 2ch` `187/187` (`3.989s` vs `4.004s`) | `RC=0` |
| **Intel Native QSV** | 4K (`3840x2160`) | 120 (wyeksportowano pełny klip `1130` kl.) | **PASS** | `Intel(R) UHD Graphics 730` / `telem_intel_native.dll` (`fcf2e445`, oneVPL `hevc_main10`) | `none` | `18.45 / 18.21` (`wall=64.4s`, `sv=72.1s`) | — | **Intel Level Zero (SoC/RAPL)**: śr. `47.95 W`, max `61.82 W`, `0.8435 Wh` (`125` próbek) | `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `1130/1130`, `rot=-180`; `aac 48kHz 2ch` `1768/1768` (`37.717s` vs `37.704s`) | `RC=0` |

> **Uwaga do NVIDIA CUDA HEVC:** na Pascalu (`Quadro P400`, sterownik `582.78`, max NVENC API `13.0`) ścieżka `legacy_cuda` jest **BLOCKED** przez wersję `runtime/common/ffmpeg/ffmpeg.exe` (`gyan.dev 2026-08-17`, NVENC API `13.1`, min sterownik `610.00`). Poprawność rozdzielczości CUDA `3840x2160` (zamiast `3840x2176`, commit `02f24bd`) potwierdzono testami jednostkowymi `tests/test_video_helpers.py` (testy filtra `crop` + `scale_cuda` przeszły). Ponadto `backend_capabilities.py` poprawnie wykrywa `nvidia_legacy_cuda=False`, `nvidia_native_d3d11=True`, `nvidia_available=True`.

---

## 3. Kontrola poprawności (Section 3)

| Kryterium | Wynik | Szczegóły weryfikacji |
|---|---|---|
| Automatyczna selekcja FFmpeg NVENC 13.0 na Pascalu | **PASS** | Logi Generic P400: `FFmpeg runtime: variant=pascal dir=...\runtime\generic\bin_pascal (NVIDIA Pascal GPU (Quadro P400))`; `pytest tests/test_generic_d3d11_abi_compat.py tests/test_generic_d3d11_selection.py` PASS |
| Wybór natywnej DLL Pascal | **PASS** | `resolve_nvidia_native_dll_selection()` wybiera `telem_nvenc_p400.dll` (`variant='pascal'`, `arch='pascal'`, `gpu='Quadro P400 (cc 6.1)'`); `pytest tests/test_nvidia_dll_selector.py tests/test_nvidia_telemetry_abi.py` -> **39/39 PASS** |
| Generic dostępny w GUI | **PASS** | `tests/test_generic_universal.py` PASS; `cmb_encoder` udostępnia `generic` bez flag diagnostycznych |
| Prawidłowa rozdzielczość CUDA | **PASS (unit) / BLOCKED (hw P400)** | Testy filtra CUDA (`crop` + `scale_cuda` dla 4K/1080p z `02f24bd`) w `test_video_helpers.py` PASS; sprzętowo na P400 `legacy_cuda` zablokowany przez NVENC 13.1 w `common/ffmpeg.exe` |
| HUD, orientacja, HLG i bit depth | **PASS** | Wszystkie 6 udanych eksportów: `hevc Main 10`, `yuv420p10le`, `pc`, `bt2020nc`, `arib-std-b67` (HLG), `bt2020`, `rotation=-180`; wizualna inspekcja `export_frame_45.png` potwierdza czytelny i prawidłowo zorientowany HUD (`def_layout.json`: mapa Esri, kompas, prędkościomierz, moc, wykresy kadencji i tętna, dystans, wysokość, temperatura, bateria Garmina, dane GoPro) |
| Podgląd podczas eksportu (brak zielonego obrazu) | **PASS** | `preview_first.bgra` (`960x540`) zweryfikowane we wszystkich ścieżkach (`green_dom=0.0000`, `mean_rgb≈[121, 125, 118]`); wizualna inspekcja `preview_first.png` oraz `gui_grab` (`displayed_pixmap=[1112, 626]`, `fullscreen_opened=True`, `fullscreen_closed=True`) |
| LIVE MUX i synchronizacja audio | **PASS** | Audio `aac LC 48000 Hz 2ch` kopiowane bezpośrednio bez wydzielania do osobnego pliku; różnica czasu trwania wideo vs audio `<= 0.015 s` we wszystkich 6 próbach |
| `ffprobe` i pełne dekodowanie | **PASS** | Wszystkie 6 plików MP4 + oba pliki `restart.mp4` przeszły `ffprobe -count_frames` oraz `ffmpeg -v error -xerror -i ... -f null -` z `RC=0` |
| Anulowanie i ponowienie eksportu | **PASS** | **Generic P400** (`--cancel-at-frame 40 --restart-frames 60`): `exit_code=0`, zero plików częściowych `.tmp.mp4`/`export.mp4`, `restart.mp4` (`60/60` kl., `RC=0`). **NVIDIA Native Pascal** (`--cancel-at-frame 40 --restart-frames 60`): `exit_code=0`, brak pliku częściowego, `restart.mp4` `RC=0`. `tests/test_attempt_output_cancel_cleanup.py` PASS |
| Brak wycieków TEMP oraz procesów potomnych | **PASS** | Po zakończeniu wszystkich 8 uruchomień nadzorowanych: **0** aktywnych procesów `python*`, `ffmpeg*`, `ffprobe*`, `mpv*`; **0** osieroconych katalogów `SportCamHUD_prepared_*` z uruchomień harnessa |

---

## 4. Zestawienie SHA-256 zweryfikowanych bibliotek i źródeł dystrybucji

| Komponent | Ścieżka | Rozmiar (B) | SHA-256 | Źródło dystrybucji |
|---|---|---:|---|---|
| NVIDIA Native Pascal DLL | `runtime/nvidia/bin/telem_nvenc_p400.dll` | `1 745 920` | `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` | GitHub Release [`nvidia-native-pascal-9ae958ea`](https://github.com/malcerz/SportCamHUD/releases/tag/nvidia-native-pascal-9ae958ea) (`telem-nvenc-p400-win-x64.zip`) |
| NVIDIA Native Modern DLL (AV1, nietknięta) | `runtime/nvidia/bin/telem_nvenc_native.dll` | `3 980 116` | `e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3` | GitHub Release [`nvidia-native-av1-ac15fed`](https://github.com/malcerz/SportCamHUD/releases/tag/nvidia-native-av1-ac15fed) (`telem-nvenc-native-win-x64.zip`) |
| Generic D3D11 DLL | `runtime/generic/bin/telem_d3d11_generic.dll` | `104 960` | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` | `tools/build_generic_d3d11_clang.py` |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime/generic/bin_pascal/avcodec-63.dll` | `30 998 528` | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` | GitHub Actions `build-pascal-ffmpeg-nvenc13.yml` (`ffmpeg_runtime_pascal_manifest.json`) |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime/generic/bin_pascal/avformat-63.dll` | `2 643 456` | `32ac9f429c6a65937c8e5481e1e01ab3c0ba3a17b5a454e18b385a57bacffe18` | GitHub Actions `build-pascal-ffmpeg-nvenc13.yml` |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime/generic/bin_pascal/avutil-61.dll` | `1 985 024` | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` | GitHub Actions `build-pascal-ffmpeg-nvenc13.yml` |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime/generic/bin_pascal/swresample-7.dll` | `143 872` | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` | GitHub Actions `build-pascal-ffmpeg-nvenc13.yml` |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime/generic/bin_pascal/swscale-10.dll` | `1 756 160` | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` | GitHub Actions `build-pascal-ffmpeg-nvenc13.yml` |
| Intel Native QSV DLL | `runtime/intel/bin/telem_intel_native.dll` | `254 976` | `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106` | `tools/build_intel_native.py` |
| Common `ffmpeg.exe` (NVENC 13.1) | `runtime/common/ffmpeg/ffmpeg.exe` | `223 938 560` | `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133` | `gyan.dev` static build (`runtime_manifest.json`) |

---

## 5. Zmiany opublikowane na gałęzi `integration/p10-42-unified`

Commit: **`51cd353db339dffc505a8151fbd0e6bf32434c5e`** (na bazie `ab7ecb716c22314e761bcc6e6adc890ef7e4c31e`; **nie scalono do `main`**):
- `runtime/runtime_manifest.json` — wpis `nvidia/bin/telem_nvenc_p400.dll` zaktualizowany do zweryfikowanej sprzętowo biblioteki `9ae958ea...` (`1 745 920 B`) wraz z `download_url` do GitHub Release `nvidia-native-pascal-9ae958ea`.
- `tools/provision_runtime.py` — uogólnienie `verify_nvidia_package()` o odczyt nazwy pliku z `entry["path"]` i opcjonalny `source_commit`, umożliwiające automatyczne pobieranie i weryfikację SHA-256 obu DLL NVIDIA (`telem_nvenc_native.dll` bez zmian + `telem_nvenc_p400.dll`).
- `tools/build_portable_release.py` — automatyczne dołączanie dodatkowych przypiętych DLL NVIDIA z `download_url` przy budowie paczki portable.
- `tools/generic_d3d11_real_export.py` — dodanie opcji `--intel-codec` (domyślnie `hevc` dla `--encoder intel`), wymaganej do wywołania ścieżki Intel Native QSV przez harness GUI.
- `tests/test_nvidia_dll_selector.py` — aktualizacja `PASCAL_P400_SHA256` do zweryfikowanej i opublikowanej biblioteki `9ae958ea...`.
