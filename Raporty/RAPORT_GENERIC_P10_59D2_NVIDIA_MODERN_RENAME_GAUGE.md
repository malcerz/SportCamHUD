# SportCamHUD — P10.59D2: migracja NVIDIA Modern do `SC_H` i ujednolicenie geometrii prędkościomierza

- **Data:** 2026-12-08
- **Katalog:** `<REPO_ROOT>`
- **Gałąź:** `main`
- **Stan początkowy (`HEAD`):** `5561412fd4915dea8147f65930011e26f15a7fa6`
- **Commity końcowe na `main`:**
  - `248e928f26579779fc036bf3518b7cd14018c29a` (`P10.59D2: migrate NVIDIA Modern to SC_H and unify speedometer geometry`)
  - `afee141ec8daac52c6e957000b13347d34cbada8` (`P10.59D2: publish sc_h_nvenc_native.dll runtime pin (13b67e50)`)
- **Środowisko sprzętowe i toolchain:** Windows 11, Python `3.14.6` (`py -3.14`), GPU NVIDIA GeForce RTX 5070 Ti (`16303 MiB`, compute capability `12.0`, driver `610.88`), WinLibs `14.2.0posix-19.1.1-12.0.0-ucrt-r2 x86_64` (`clang 19.1.1`), NVENC SDK `13.1` (`nvEncodeAPI.h` SHA-256 `0927c95e3ece8a0b70085c7aec7d7695f7f9e2c242dee0f03be30fcb6274a9ba`).
- **Status końcowy:** **PASS** (RTX 5070 Ti / NVIDIA Modern / Generic D3D11; Pascal RTX/hardware: **NOT TESTED** — sprawdzono zgodność ABI 648 B, bindingów i wzajemnego odrzucania wariantów).
- **Gotowość do P10.59D3:** **TAK** (`sc_h_nvenc_native.dll` z 36 eksportami `sc_h_nvenc_*` opublikowana i przypięta w manifeście, `telem_nvenc_p400.dll` i ABI 648 B zachowane nienaruszone, wspólna warstwa bindingów gotowa na migrację Pascal/Intel/Generic).

---

## 1. Przygotowanie i zabezpieczenie stanu początkowego

- Wykonano pełny backup lokalnych danych użytkownika, presetów, kolejki, `def_layout.json` oraz dotychczasowych bibliotek runtime do `<BACKUP_DIR>`.
- `def_layout.json` pozostał niezmieniony przez cały czas zadania (SHA-256 przed i po: `ba4eeb388ee2b1721712a78e3e759102dfdaf2457005c623982efa328d41019b`).
- Wykonano `git fetch origin` + `git merge --ff-only origin/main` → `5561412fd4915dea8147f65930011e26f15a7fa6`.
- Zsynchronizowano cały runtime (`py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,app`) i potwierdzono początkowe sumy kontrolne wymaganych bibliotek:
  - `sc_h_amd_native.dll`: `976dbb90…`
  - `sc_h_gpmf_native.pyd`: `b22f539d…`
  - `sc_h_trackup_rotate.dll`: `9a521957…`
  - `telem_nvenc_native.dll` (przed migracją): `c7ca0ec8…`
  - `telem_nvenc_p400.dll`: `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8`
  - `telem_intel_native.dll`: `7cc71ac2…`
  - `telem_d3d11_generic.dll`: `12b048fe…`

---

## 2. Tabela zmienionych nazw (NVIDIA Modern → `SC_H`)

Nie zmieniano słów `telemetry` / `telemetria`, komponentów zewnętrznych ani `archive/native_legacy/`. Nie przebudowano `telem_nvenc_p400.dll` (Pascal), AMD, Intel, Generic D3D11, GPMF ani TrackUp.

| Kategoria | Poprzednia nazwa | Nowa nazwa | Zakres |
| --- | --- | --- | --- |
| Kanoniczna biblioteka Modern | `telem_nvenc_native.dll` | `sc_h_nvenc_native.dll` | `runtime/nvidia/bin/`, `runtime_paths.py`, `runtime_manifest.json`, `tools/` |
| Archiwum dystrybucji runtime | `telem-nvenc-native-win-x64.zip` | `sc-h-nvenc-native-win-x64.zip` | GitHub Releases, `.github/workflows/nvidia-native-dll.yml`, `runtime_manifest.json` |
| Nagłówek i kod główny C++ | `include/telem_nvenc_api.h`, `src/telem_nvenc_native.cpp` | `include/sc_h_nvenc_api.h`, `src/sc_h_nvenc_native.cpp` | `git mv` w `src/native/nvidia/d3d11_nvenc_modern/` |
| Cel CMake / makro budowania | `telem_nvenc_native`, `TELEM_NVENC_BUILD_DLL`, `TELEM_NVENC_ENABLE_ROUTE_CULL`, `TELEM_NVENC_API` | `sc_h_nvenc_native`, `SC_H_NVENC_BUILD_DLL`, `SC_H_NVENC_ENABLE_ROUTE_CULL`, `SC_H_NVENC_API` | `CMakeLists.txt`, `tools/build_nvidia_native.py`, `sc_h_nvenc_api.h` |
| Struktury, typy i flagi C++ / ctypes | `HTelemNvenc`, `TelemFrameState`, `TelemIndicatorDesc`, `TelemGaugeStyle`, `TelemNvencConfig`, `TelemEncoderConfig`, `TelemColorConfig`, `TelemColorInfo`, `TelemNvStreamConfig`, `Telem*`, `TELEM_IND_*`, `TELEM_NV_*` | `HScHNvenc`, `ScHFrameState`, `ScHIndicatorDesc`, `ScHGaugeStyle`, `ScHNvencConfig`, `ScHEncoderConfig`, `ScHColorConfig`, `ScHColorInfo`, `ScHNvStreamConfig`, `ScH*`, `SC_H_IND_*`, `SC_H_NV_*` | Modern C++ + Python `nvidia_config.py` (z aliasami `Telem*` dla kompatybilności z Pascalem i testami) |
| 36 eksportów C API Modern | `telem_nvenc_*` | `sc_h_nvenc_*` | `sc_h_nvenc_api.h`, `sc_h_nvenc_native.cpp`, `nvidia_config.py`, `nvidia_native_exporter.py` |
| Helper zmiennych środowiskowych Modern DLL | Bezpośrednie `getenv("TELEM_*")` | `sc_h_nvenc_env("SC_H_*", "TELEM_*")` w `src/sc_h_nvenc_env.h` | Wszystkie 17 zmiennych w Modern (`GetEnvironmentVariableA`, priorytet `SC_H_*`, fallback `TELEM_*`) |
| Zmienne środowiskowe Python selektora | `TELEM_NVENC_DLL_OVERRIDE`, `TELEM_NVENC_VARIANT`, `TELEM_NVENC_P400_CULL` | `SC_H_NVENC_DLL_OVERRIDE`, `SC_H_NVENC_VARIANT`, `SC_H_NVENC_P400_CULL` (z fallbackiem `TELEM_*`) | `src/runtime_paths.py`, `src/ffmpeg/nvidia_config.py`, `tests/` |

---

## 3. Zgodność ABI i weryfikacja kompilacji Modern

Zbudowano wyłącznie `sc_h_nvenc_native.dll` oficjalnym skryptem `tools/build_nvidia_native.py` z czystego commitu `248e928f26579779fc036bf3518b7cd14018c29a`:

- **Rozmiar DLL:** `4 033 478` bajtów
- **Pełny SHA-256 DLL:** `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b`
- **Rozmiar ZIP (`sc-h-nvenc-native-win-x64.zip`):** `1 020 801` bajtów
- **Pełny SHA-256 ZIP:** `9c6da9315c09a842a9943e88c342413920bab96755135328792ac1b3eb2ce146`
- **CMake (konfiguracja `MinGW Makefiles` + `clang++ 19.1.1`):** `CMAKE_EC=0`.

### Weryfikacja ABI i możliwości przed testami sprzętowymi

- **Eksporty PE (`llvm-objdump -p` + parser PE w testach):** dokładnie **36 eksportów `sc_h_nvenc_*`**, mapowanie 1:1 ze wszystkimi dawnymi `telem_nvenc_*`, brak pozostałych symboli `telem_nvenc_*` w tabeli eksportów Modern DLL.
- **Rozmiary i offsety struktur (C++ `clang++` == Python `ctypes` 100%):**
  - `ScHFrameState`: **656 B** (koniec: `fit_temperature_c` + `has_fit_temperature` przy offsecie 652).
  - `ScHIndicatorDesc`: **1236 B**, `ScHGaugeStyle`: **476 B**, `ScHNvencConfig`: **1124 B**, `ScHColorConfig`: **32 B**, `ScHColorInfo`: **96 B**, `ScHNvStreamConfig`: **32 B**.
- **Flagi możliwości Modern DLL:** `sc_h_nvenc_get_color_caps() == 0xFF`, `sc_h_nvenc_get_stream_caps() == 0x01`, `sc_h_nvenc_metric_values_version() == 2`.
- **Konwencje wywołania (`calling conventions`):** zachowane C ABI (`WinDLL`/`CDLL` x64 Windows) i sygnatury wszystkich 36 funkcji w `load_native_pipeline`.

---

## 4. Współdziałanie i izolacja z Pascal (`telem_nvenc_p400.dll`)

- `telem_nvenc_p400.dll` (`82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8`) nie została przebudowana i zachowała ABI **648 B** (`TelemFrameState` / `SC_H_FRAME_STATE_LEGACY_SIZE = 648`), eksporty `telem_nvenc_*`, NVENC SDK `13.0` oraz `telem_nvenc_get_color_caps() == 0xDF` (brak `AV1_SIGNAL`, brak `get_stream_caps`).
- Wspólne bindingi (`src/ffmpeg/nvidia_config.py`):
  - Rozpoznają oczekiwany wariant na podstawie nazwy docelowej i selekcji GPU (`sc_h_nvenc_native.dll` → Modern, `telem_nvenc_p400*.dll` → Pascal), nie wybierają ABI wyłącznie po obecności pojedynczego symbolu.
  - Wiążą `sc_h_nvenc_*` dla Modern i `telem_nvenc_*` (+ aliasy `sc_h_nvenc_*` w Pythonie) dla Pascal, a `telemetry_array_for_dll` używa 648 B stride dla Pascal i 656 B dla Modern.
  - W testach weryfikacyjnych próba podstawienia `telem_nvenc_p400.dll` pod nazwą `sc_h_nvenc_native.dll` oraz `sc_h_nvenc_native.dll` pod nazwą `telem_nvenc_p400.dll` została jawnie odrzucona przez `load_native_pipeline` z `RuntimeError` przed próbą uruchomienia potoku.
  - Walidacja sprzętowa Pascal na karcie Pascal: **NOT TESTED** (brak karty Pascal na tym stanowisku; wykonano weryfikację statyczną, ABI i helperów).

---

## 5. Prędkościomierz — ujednolicenie geometrii i pomiary przed/po

### Diagnoza i poprawka (jedno źródło prawdy, bez podwójnego skalowania / kompensacji AA)

1. `src/ffmpeg/generic_gpu_hud.py::gauge_needle_style(cfg, min_dim=2160)` dotychczas mnożyła `needle_tip_width * 1.5 * 4` i przekazywała surowe `marker_size` bez nowego skalowania z P10.59D1b. Ujednolicono ją na wywołania `resolve_gauge_needle_render_widths_px(...)` oraz `resolve_gauge_marker_radius_px(...)` z `src/indicators/gauge.py` dla referencyjnego płótna `2160 px` (z poszanowaniem `show_marker=False` oraz `needle_tip_width=0`).
2. `src/ffmpeg/nvidia_native_exporter.py` (`_apply_ref_speed_gauge_style`, `_build_legacy_indicators`, `upload_gauge_needle_styles_to_native`) przekazuje teraz szerokość podstawy wskazówki z `resolve_gauge_needle_render_widths_px(..., min_dim)` do `style.gauge.needle_width`, a `tip_px` i `marker_r` przez `gauge_needle_style(cfg, min_dim)` bez zmiany ABI (istniejący eksport `sc_h_nvenc_set_gauge_needle_style`).
3. W `src/native/nvidia/d3d11_nvenc_modern/src/indicators/gauge_indicator.cpp` i `d3d11_nvenc_pipeline.cpp` obrys środkowej kropki (`rim`) przestał być sztywno `1 px` przy `4K`: wyliczany jest z wspólnej funkcji `resolve_gauge_marker_outline_px` (`1 px` przy 540p, `4 px` przy 4K), a czerwone wypełnienie rysowane jest promieniem `mr - eff_rim_w * 0.5f`, aby nie wychodziło poza zewnętrzną krawędź AA obrysu. Jednorazowa kompensacja `grow = 0.6f` po stronie Direct2D dopasowuje rasteryzację D2D do `cv2.fillPoly(LINE_AA)` z `gauge.py` bez podwójnej kompensacji.
4. Potwierdzono w kodzie, że Generic D3D11 (`CPU_PILLOW_RGBA` w `generic_d3d11_exporter.py`) oraz ścieżka NVIDIA CUDA (`streaming.py`) korzystają bezpośrednio ze wspólnego renderera Pillow (`_render_gauge_indicator` w `src/indicators/gauge.py`). Sama ścieżka CUDA nie była dodatkowo eksportowana sprzętowo (**NOT TESTED** jako osobny eksport GPU).

### Pomiary geometrii przed kodowaniem (układ `def_layout.json`, baza `needle_width=2`, `needle_tip_width=1`, `marker_size=7`)

- **Stan PRZED (4K, `telem_nvenc_native.dll` `c7ca0ec8`):** `dot = 14 px`, wskazówka `base/mid/tip = 12,62 / 10,15 / 7,62 px`.
- **Stan PO (4K, `sc_h_nvenc_native.dll` `13b67e50`):** `dot_int = 48 px` (pełne pokrycie AA `49,1 px`), wskazówka przy `20 km/h`: `16,44 / 14,62 / 13,11 px` (Pillow 4K: `dot_int = 48 px`, wskazówka `16,62 / 14,74 / 13,06 px`).

Macierz rozdzielczości i prędkości PO poprawce (Pillow vs NVIDIA Native Modern):

| Prędkość | Rozdzielczość | Pillow `dot_int` / `dot_cov` | Pillow `b / m / t [px]` | NVIDIA `dot_int` / `dot_cov` | NVIDIA `b / m / t [px]` |
| --- | --- | --- | --- | --- | --- |
| `0 km/h` | 540p | `12` / `13,04` | `4,14 / 3,78 / 3,67` | `12` / `12,81` | `4,10 / 3,62 / 3,58` |
| `0 km/h` | 720p | `16` / `17,04` | `5,23 / 5,23 / 5,27` | `16` / `16,81` | `5,46 / 4,85 / 4,35` |
| `0 km/h` | 1080p | `24` / `25,19` | `8,98 / 8,28 / 7,48` | `24` / `25,10` | `8,23 / 7,37 / 6,60` |
| `0 km/h` | 4K (2160p) | `48` / `49,20` | `16,87 / 14,99 / 13,61` | `48` / `49,10` | `16,48 / 14,62 / 13,11` |
| `20 km/h` | 540p | `12` / `13,10` | `4,28 / 3,80 / 3,83` | `12` / `12,81` | `4,07 / 3,63 / 3,95` |
| `20 km/h` | 720p | `16` / `17,09` | `5,61 / 4,90 / 5,05` | `16` / `16,81` | `5,44 / 4,85 / 5,06` |
| `20 km/h` | 1080p | `24` / `25,24` | `8,47 / 7,47 / 7,13` | `24` / `25,10` | `8,23 / 7,35 / 6,93` |
| `20 km/h` | 4K (2160p) | `48` / `49,20` | `16,62 / 14,74 / 13,06` | `48` / `49,10` | `16,44 / 14,62 / 13,11` |
| `35 km/h` | 4K (2160p) | `49` / `49,20` | `16,14 / 14,19 / 12,42` | `49` / `49,20` | `16,47 / 14,57 / 13,09` |

Warianty parametrów przy `20 km/h`:

| Wariant | Pillow 540p (`dot`, `b/m/t`) | Pillow 4K (`dot`, `b/m/t`) | NVIDIA 4K (`dot`, `b/m/t`) |
| --- | --- | --- | --- |
| `marker_size=3` | `4`, `4,28 / 3,80 / 3,83` | `16`, `16,62 / 14,74 / 13,06` | `16`, `16,44 / 14,62 / 13,11` |
| `marker_size=7` | `12`, `4,28 / 3,80 / 3,83` | `48`, `16,62 / 14,74 / 13,06` | `48`, `16,44 / 14,62 / 13,11` |
| `marker_size=12` | `22`, `4,19 / 3,74 / 3,83` | `88`, `16,42 / 14,66 / 13,06` | `88`, `16,23 / 14,51 / 13,11` |
| `needle_tip_width=0` | `12`, `4,08 / 2,69 / 2,22` | `48`, `15,53 / 8,50 / 2,48` | `48`, `15,31 / 7,68 / 1,25` |
| `needle_tip_width=4` | `12`, `4,62 / 5,97 / 7,65` | `48`, `18,03 / 23,48 / 28,15` | `48`, `17,89 / 23,35 / 27,93` |
| `show_marker=False` | `0`, `4,28 / 3,80 / 3,83` | `0`, `16,62 / 14,74 / 13,06` | `0`, `16,44 / 14,62 / 13,11` |
| `needle_width=4` | `12`, `6,87 / 4,95 / 3,94` | `48`, `27,53 / 20,29 / 14,15` | `48`, `27,38 / 20,09 / 13,97` |
| `needle_width=8` | `12`, `12,47 / 7,91 / 5,03` | `48`, `49,40 / 31,04 / 15,80` | `48`, `49,26 / 31,07 / 15,73` |

- **Podgląd 4K → 540p (`NVIDIA`):** `dot_int = 12 px` (`dot_cov = 12,72`), wskazówka `4,15 / 3,60 / 4,17 px`.
- **Wpływ na nieprzebudowanego Pascala (analityczny):** `gauge_needle_style(base_cfg, 2160)` zwraca `(11.6, 28.0, 0xFFFF0000)`, a `needle_width=15.6` — Pascal otrzyma przeskalowany promień czerwonej kropki i końcówki, zachowując dotychczasowy `1 px` obrys z nieprzebudowanej DLL.

---

## 6. Rzeczywiste eksporty 4K, P7 UHQ, NUT, LIVE MUX i wycięcia A/B

Wszystkie eksporty uruchomiono przez kanoniczne harnessy projektu (`tools/nvidia_short_real_export.py`, `tools/cut_export_probe.py`) z aktywnym HUD (`def_layout.json`), VBR `40 Mb/s` i podglądem GPU w izolowanym profilu użytkownika. Każdy raportował faktyczną DLL `<REPO_ROOT>/runtime/nvidia/bin/sc_h_nvenc_native.dll` (`sha256=13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b`), `fallback_reason="none"`, poprawne kafelki mapy (`107/107` dla Insta360, `49/49` dla GoPro), widoczne EXP/ISO/Lean (Insta360), prawidłową rotację `-180°` oraz pełne dekodowanie bez błędów (`ffmpeg -v error -xerror -i ... -f null -` → exit `0`).

Materiały:
- **Insta360 Ace Pro SDR Full:** `<INSTA360_ACE_PRO_SDR_FULL>.mp4` + `<INSTA360_PAIRED_FIT>.fit` (zestaw niekanoniczny w rozumieniu `BENCHMARKS.md`, używany wcześniej w P10.59B/D1a).
- **GoPro HLG Main10:** `Video\GX020079.mp4` + `Video\GX020079.fit` (zestaw kanoniczny wg `BENCHMARKS.md`).

| Scenariusz | Backend / kodek / `pix_fmt` | Klatki / audio (`LIVE MUX`) | Kolory (kontener + VUI) | `pipeline_fps` | VBR (unikalne rozmiary) i QP / NUT / B-klatki | Dekodowanie & orientacja |
| --- | --- | --- | --- | --- | --- | --- |
| 1. Insta360 Ace Pro SDR Full — HEVC 8-bit P3 | `nv` / `hevc (Main)` / `yuvj420p` | `120` wideo / `188` AAC (`4,004 s` / `4,011 s`) | `pc/bt709/bt709/bt709` (`vui=1/1/1`) | `66,55` | `120/120` unikalnych (`163 482..664 103 B`), `mean_qp=23,57` (`19..25`), `stream=nut` | `xerror` PASS, `-180°` zachowane, `preview=3` |
| 2. Insta360 — HEVC Main10 SDR | `nv` / `hevc (Main 10)` / `yuv420p10le` | `120` wideo / `188` AAC | `pc/bt709/bt709/bt709` (`vui=1/1/1`) | `81,94` | `120/120` (`156 137..663 732 B`), `mean_qp=23,52` (`19..25`), `stream=nut` | `xerror` PASS, `-180°` zachowane, `preview=2` |
| 3. Insta360 — AV1 | `nv` / `av1 (Main)` / `yuv420p10le` | `120` wideo / `188` AAC | `pc/bt709/bt709/bt709` (`vui=1/1/1`) | `75,05` | `120/120` (`152 036..363 469 B`), `mean_qp=81,58` (`68..93`), `stream=nut` | `xerror` PASS, `-180°` zachowane, `preview=2` |
| 4. GoPro HLG Main10 — HEVC P5 | `nv` / `hevc (Main 10)` / `yuv420p10le` | `120` wideo / `188` AAC | `pc/bt2020nc/arib-std-b67/bt2020` (`vui=9/18/9`) | `88,82` | `120/120` (`43 268..598 043 B`), `mean_qp=27,57` (`21..31`), `I=1, P=30, B=89`, `b_reordered=60`, `PTS>=DTS`, `stream=nut` | `xerror` PASS, `-180°` zachowane, `preview=3` |
| 5. GoPro HLG Main10 — HEVC P7 UHQ (300 kl.) | `nv` / `hevc (Main 10)` / `yuv420p10le` | `300` wideo / `470` AAC (`10,010 s` / `10,027 s`) | `pc/bt2020nc/arib-std-b67/bt2020` (`vui=9/18/9`) | `28,62` | `300/300` (`57 713..1 134 971 B`), `tuning=5 lookahead=25 temporal_filter=4 b_frames=5 b_ref=2 ring=40 vram=3678,3 MB`; `I=2 (18,50), P=51 (21,67), B=247 (27,05)`, `b_reordered=100`, `PTS>=DTS`, `stream=nut` | `xerror` PASS, `-180°` zachowane, `preview=17` |
| 6. Generic D3D11 (referencja licznika, Insta360) | `generic_d3d11` / `hevc_nvenc` / `yuvj420p` | `120` wideo / `187` AAC (`4,004 s` / `3,989 s`) | `pc/bt709/bt709/bt709` | `93,84` (`31,10` real) | `120/120` (`105 523..694 552 B`), `FULL_CANVAS` (`CPU_PILLOW_RGBA`) | `xerror` PASS, `dot_red_d=58 px` vs `57 px` w `exp1..3` |
| 7. Wycięcia A/B (`cut_export_probe`, `[[5.0,15.0]]`) | `nv` / `hevc (Main 10)` / `yuv420p10le` | `120` wideo / `189` AAC (`4,004 s` / `4,004 s`, `concat_filter segments=2`) | `pc/bt2020nc/arib-std-b67/bt2020` | `159,06` | `120/120` (`116 391..1 003 425 B`), `mean_qp=23,87`, `video_ts=nut` | `xerror` PASS, mapowanie `out 90..149 -> src 90..149`, `150..209 -> 450..509` |

- **Kontrola pośrednich plików audio i procesów potomnych:** wykryto **0 pośrednich plików audio** (`.aac`, `.m4a`, `.wav`, `.mp3`, `.ac3`, `.flac`, `.ts`) oraz **0 pozostałych procesów** FFmpeg/SportCamHUD po zakończeniu.
- **Zgodność licznika po kodowaniu (`frame60_exp1` vs `frame60_exp6`):** zdekodowane zrzuty w 4K potwierdzają identyczny rozmiar środkowej czerwonej kropki (~`48 px` wypełnienia + `4 px` szary obrys = `57–58 px` na zewnątrz) oraz identyczne proporcje zwężającej się wskazówki i położenia mapy / EXP / ISO / Lean.

---

## 7. Kolejka mieszana, STOP/ponowienie oraz `test_dynamic_export_backends.py`

- **STOP i ponowienie w kolejce z wycięciami (`cut_export_probe.py queue ... --cancel-in-segment 2`):** anulowano zadanie w trakcie segmentu 2 (`segments_started=[1, 2]`, `status="cancelled"`, brak wyjściowego MP4), po czym `requeue_job` i ponowne uruchomienie kolejki ukończyło pełny eksport `300` klatek (`status="done"`, `wall_s=3,21 s`, `average_fps=213,22`, `10,010 s` wideo/audio, `xerror` PASS).
- **Krótka kolejka mieszana (3 × 90 klatek, brak auto-startu przy `add_job`):**
  1. `job1_nv_hevc` (`nv` / `hevc_main10`): `done`, `fallback=none`, `frames=90`, `pipeline_fps=60,04`, `xerror` PASS.
  2. `job2_nv_av1` (`nv` / `av1`): `done`, `fallback=none`, `frames=90`, `pipeline_fps=98,88`, `xerror` PASS.
  3. `job3_generic` (`generic_d3d11` / `hevc_nvenc`): `done`, `fallback=none`, `frames=90`, `pipeline_fps=79,75`, `xerror` PASS.
- **Diagnoza 2 błędów `tests/test_dynamic_export_backends.py`:** oba błędy (`test_case_g_nvidia_codecs_h264_hevc_only` i `test_case_h_nvidia_all_codecs_available`) wynikały z **nieaktualnych asercji testowych** oczekujących dawnej etykiety `"H.265 — Main10 / HDR (Zalecany)"`, podczas gdy w `src/gui/qt/tabs/render_tab.py:10503` (commit `86f926c0`) etykieta została zmieniona na `"H.265 — Main10 (10-bit)"`. Zaktualizowano asercję w teście do aktualnego napisu GUI bez osłabiania warunków (`10-bit` HEVC i `AV1`).

---

## 8. Testy regresyjne

Po finalnej aktualizacji `runtime/runtime_manifest.json` uruchomiono ukierunkowany zestaw **20 plików testowych**:
- `py -3.14 -m pytest -q ...`: **`199 passed, 3 skipped, 1 deselected in 59.84s`** (0 failed, 0 errors; `1 deselected`: `test_qp_stats_real_4k_export` dla P400; `3 skipped`: brak sprzętu Intel/AMD/P400 na tym hoście).
- Nie naprawiano niezwiązanych błędów `ABOVE` oraz lifecycle AMD (zgodnie z ograniczeniami zadania).

---

## 9. Publikacja i czysty provisioning runtime

- **Wydanie GitHub Releases:** [`sc-h-nvenc-native-p10-59d2-13b67e50`](https://github.com/malcerz/SportCamHUD/releases/tag/sc-h-nvenc-native-p10-59d2-13b67e50) (`--latest=false`, głównym wydaniem `Latest` pozostało `SportCamHUD 1.18.0`).
- **Archiwum:** `sc-h-nvenc-native-win-x64.zip` (`1 020 801 B`, SHA-256 `9c6da9315c09a842a9943e88c342413920bab96755135328792ac1b3eb2ce146`).
- **Weryfikacja pobrania bez uwierzytelnienia:** publiczne żądanie HTTPS do `download_url` zwróciło HTTP `200`, rozpakowany `manifest.json` i `sc_h_nvenc_native.dll` zgodne 1:1 co do rozmiaru (`4 033 478 B`) i SHA-256 (`13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b`).
- **Zaktualizowane piny i narzędzia:** `runtime/runtime_manifest.json` (z zachowanym nienaruszonym pinem `telem_nvenc_p400.dll` `82a5f0a4`), `tools/provision_runtime.py`, `src/runtime_paths.py`, `.github/workflows/nvidia-native-dll.yml`, `tools/build_nvidia_native.py`, `tools/runtime_dist_check.py`, `packaging/microsoft_store/*.md`, `docs/NATIVE_BUILD.md`.
- **Czysty provisioning wszystkich komponentów:** uruchomiono `provision_runtime.py --vendors common,amd,intel,nvidia,generic,app` na czystym drzewie tymczasowym + `--check` lokalnie i w drzewie tymczasowym → **`provision: OK` (`exit 0`)**.
- Poprzedni lokalny plik `runtime/nvidia/bin/telem_nvenc_native.dll` przeniesiono poza `runtime/` do katalogu backupu.
