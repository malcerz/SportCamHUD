# SportCamHUD — Raport końcowy P10.59E1a: migracja Intel Native do SC_H (Opcja B)

Data: 2026-12-09
Stanowisko: Intel Core i7-1265U / `Intel(R) Iris(R) Xe Graphics` (sterownik `32.0.101.7085`), Windows, Python `3.14.8`
Katalog roboczy: `<REPO_ROOT>`
Gałąź: `main` (baza `3aa0851ceddd7a18b3d91d831b4d77cbbc9a3f37` -> końcowy commit `e659e16506648b2965f3933ad0500eb55249c609`)

---

## 1. Decyzja licencyjna i docelowy runtime FFmpeg

- **Zatwierdzona decyzja użytkownika:** **Opcja B** — przebudowa Intel Native na obecnym współdzielonym runtime `FFmpeg 9.0.1 full_build-shared` (`runtime-p10-48`, GPLv3). Migracja LGPL (`P10.58B`) realizowana osobno, bez ingerencji w licencję projektu.
- Niezmienione biblioteki FFmpeg (`provided_by: generic/bin/*`): `avcodec-63.dll` (`f958e8ae...`), `avformat-63.dll` (`8c061578...`), `avutil-61.dll` (`e2894564...`), `swresample-7.dll` (`d240955b...`), `swscale-10.dll` (`89df1925...`).
- Niezmienione pozostałe piny binarne:
  - AMD Native (`sc_h_amd_native.dll`): `976dbb90`
  - GPMF (`sc_h_gpmf_native.pyd`): `b22f539d`
  - TrackUp (`sc_h_trackup_rotate.dll`): `9a521957`
  - NVIDIA Modern (`sc_h_nvenc_native.dll`): `13b67e50`
  - NVIDIA Pascal (`sc_h_nvenc_p400.dll`): `f0ff449e`
  - Generic D3D11 (`telem_d3d11_generic.dll`): `12b048fe`

---

## 2. Migracja nazw i obsługa zmiennych środowiskowych

| Poprzednia nazwa / identyfikator | Docelowa nazwa / identyfikator | Zakres zmian |
|---|---|---|
| `telem_intel_native.dll` | `sc_h_intel_native.dll` | Manifest, runtime loader, narzędzia budowania/dystrybucji, testy, dokumentacja |
| `telem_intel_native.c` | `sc_h_intel_native.c` | `git mv` + nagłówek `sc_h_intel_env.h` |
| `getenv("TELEM_INTEL_*")` (18 wywołań w C) | `sc_h_intel_env("SC_H_INTEL_*", "TELEM_INTEL_*", ...)` / `sc_h_intel_env_bool(...)` | Bezpośredni odczyt Win32 `GetEnvironmentVariableA` z priorytetem `SC_H_* > TELEM_* > default` |
| Potok IPC `\\.\pipe\telem_intel_live_*` | `\\.\pipe\sc_h_intel_live_*` | `src/ffmpeg/intel_native_exporter.py` |
| `TELEM_INTEL_*` w modułach Pythona Intel | `sc_h_env(...)` (`SC_H_INTEL_* > TELEM_INTEL_* > default`) | `runtime_paths.py`, `intel_color.py`, `intel_config.py`, `intel_native_exporter.py`, `streaming.py`, `chart.py`, `rotated_paste.py` |
| Warstwa kompatybilności `sc_h_sync_dll_env()` | Zachowana | Nienaruszona dla `telem_d3d11_generic.dll` do czasu `P10.59E2` |

Zweryfikowano obsługę wartości `unset`, pustego ciągu `""`, `"0"`, `"false"` oraz dziedziczenie przez procesy potomne w testach jednostkowych C/Win32 i Python.

---

## 3. Kompilacja, PE i zgodność ABI

- **Toolchain:** `LLVM-MinGW 20261006` (`clang version 23.1.3`, `x86_64-w64-windows-gnu`, UCRT), nagłówki `libvpl` commit `674d015bcb294bc39fa276e99a652ea045423e82`, nagłówki FFmpeg `e9b3c55fe0321915a70f44f30b276ef2afdc3a0c`, `SOURCE_DATE_EPOCH=1796819457`.
- **Narzędzia:** `tools/build_intel_native.py` i `tools/intel_native_build_pins.json`.
- **Wyjściowa DLL:** `sc_h_intel_native.dll`
  - **Rozmiar:** `283136 B`
  - **Pełny SHA-256:** `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa`
  - **SHA-256 źródła (`sc_h_intel_native.c`):** `976aa326d3bb3b85abff5561102839ec540cab3f0d7c5fbb60ee5b7912adfb60`
  - **Reprodukowalność:** `py -3.14 tools/build_intel_native.py --verify --output scratch/verify_pin` -> `MATCH` (`problems: []`).
- **Zgodność ABI i eksporty:**
  - Dokładnie **38** zachowanych eksportów (`intel_d3d11_*`, `intel_native_*`, `intel_preview_*`); `0` symboli `telem_*`.
  - `intel_native_get_color_caps() == 0xFF`.
  - Rozmiary struktur: `IntelStageTiming = 80 B`, `IntelColorConfig = 32 B`, `IntelColorInfo = 64 B`.
  - Zależności PE: `avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `d3d11.dll`, `dxgi.dll`, `ole32.dll`, `KERNEL32.dll`, UCRT (brak `libwinpthread-1.dll`).

---

## 4. Klasyfikacja dwóch wcześniejszych błędów testów

1. `tests/test_intel_native_7h.py::test_intel_native_7h_env_controls` — **nieaktualna asercja testowa**: test używał `inspect.getsource()` do wyszukiwania literału `"TELEM_INTEL_HUD_WORKERS"`, usuniętego po przejściu na `sc_h_env("INTEL_HUD_WORKERS")`. Test zaktualizowano tak, aby sprawdzał faktyczne działanie `resolve_intel_production_config()` dla `TELEM_INTEL_*`, `SC_H_INTEL_*`, nadrzędności `SC_H_*` nad `TELEM_*` oraz odczytu `sc_h_env("MAX_FRAMES")` w `export_intel_native_d3d11`.
2. `tests/test_amd_vbr_qp_status.py::test_progress_does_not_display_legacy_saved_quantizer_data` (`src/render_progress.py`) — **rzeczywisty błąd kodu produkcyjnego**: `RenderTab._on_render_state` blokował wyświetlanie starego `compression_text` przy pustym `rate_control` (`has_rc = bool(rate_control.strip())`), natomiast helper `format_render_progress_status` nie posiadał analogicznego warunku `has_rc`, przez co renderował zapisany ciąg `"QP: 22"`. Dodano warunek `has_rc` w `src/render_progress.py` i uzupełniono `rate_control` w syntetycznych fixture'ach `tests/test_amd_qp_governance.py` oraz `tests/test_amd_vbr_governance.py`. VBR i telemetryczny kod enkodera nie zostały zmienione.

---

## 5. Walidacja sprzętowa (10 eksportów po 120 klatek, VBR 40 Mb/s, HUD + podgląd GPU ON)

Wszystkie 10 eksportów wykonano kanonicznym harness'em `tools/generic_d3d11_real_export.py` (z poprawionym przechwytywaniem podglądu `intel_tap` w trybie `960x540`) przy aktywnej izolacji katalogów użytkownika i cache kafelków Esri. Dla `04_dji_sdr10` użyto bezstratnego lokalnego wycinka 10 s (`dji10_10s.mp4`) ze źródła 15 GB z powodu limitu czasu skanu pełnego pliku po SMB (jak w `P10.58G`), zachowując oryginalny plik `.fit`.

| Scenariusz | Backend / Enkoder / Format | Rozdzielczość i kolor | Bitrate / Pkts | FPS (`real` / `eff`) | Moc SoC (RAPL) | Preview MAE (`0°` / `180°`) | Decode / Audio diff |
|---|---|---|---|---|---|---|---|
| 1. Insta360 SDR Full | `intel_native` / `onevpl_hevc_sdr` / `NV12` | `3840x2160 yuvj420p pc/bt709/bt709` | `42.79 Mb/s` (`120/120` uniq) | `12.36` / `10.44` | `15.06 W` (`max 19.00 W`) | `2.400` / `49.858` | `rc=0` / `0.0147 s` |
| 2. Insta360 Main10 SDR | `intel_native` / `onevpl_hevc` / `P010` | `3840x2160 yuv420p10le pc/bt709/bt709` | `42.54 Mb/s` (`120/120` uniq) | `16.07` / `12.99` | `15.15 W` (`max 18.50 W`) | `2.405` / `49.966` | `rc=0` / `0.0147 s` |
| 3. DJI SDR Limited 8-bit | `intel_native` / `onevpl_hevc_sdr` / `NV12` | `3840x2160 yuv420p tv/bt709/bt709` | `40.47 Mb/s` (`119/120` uniq) | `15.65` / `13.10` | `15.08 W` (`max 16.76 W`) | `3.604` / `54.537` | `rc=0` / `0.0147 s` |
| 4. DJI SDR 10-bit | `intel_native` / `onevpl_hevc` / `P010` | `3840x2160 yuv420p10le tv/bt709/bt709` | `35.88 Mb/s` (`120/120` uniq) | `16.53` / `13.83` | `15.09 W` (`max 17.88 W`) | `3.503` / `38.702` | `rc=0` / `0.0147 s` |
| 5. GoPro HLG Main10 | `intel_native` / `onevpl_hevc` / `P010` | `3840x2160 yuv420p10le pc/bt2020/arib-std-b67` | `42.84 Mb/s` (`120/120` uniq) | `13.72` / `10.96` | `15.10 W` (`max 18.12 W`) | `20.765` / `74.592` | `rc=0` / `0.0147 s` |
| 6. Insta360 Referencja | `generic_d3d11` / `hevc_qsv` | `3840x2160 yuvj420p pc/bt709/bt709` | `42.60 Mb/s` (`120/120` uniq) | `11.47` / `8.35` | `14.92 W` (`max 16.81 W`) | `1.368` / `49.863` | `rc=0` / `0.0147 s` |
| 7. Insta360 SDR `1080p` | `intel_native` / `onevpl_hevc_sdr` / `NV12` | `1920x1080 yuvj420p pc/bt709/bt709` | `42.76 Mb/s` (`120/120` uniq) | `20.28` / `15.65` | `15.03 W` (`max 17.80 W`) | `1.376` / `49.663` | `rc=0` / `0.0147 s` |
| 8. Insta360 SDR `720p` | `intel_native` / `onevpl_hevc_sdr` / `NV12` | `1280x720 yuvj420p pc/bt709/bt709` | `42.62 Mb/s` (`119/120` uniq) | `25.45` / `18.73` | `15.14 W` (`max 17.86 W`) | `1.409` / `49.500` | `rc=0` / `0.0147 s` |
| 9. GoPro HLG `1080p` | `intel_native` / `onevpl_hevc` / `P010` | `1920x1080 yuv420p10le pc/bt2020/arib-std-b67` | `42.72 Mb/s` (`120/120` uniq) | `17.91` / `14.15` | `15.14 W` (`max 18.45 W`) | `21.884` / `75.402` | `rc=0` / `0.0147 s` |
| 10. GoPro HLG `720p` | `intel_native` / `onevpl_hevc` / `P010` | `1280x720 yuv420p10le pc/bt2020/arib-std-b67` | `41.93 Mb/s` (`120/120` uniq) | `19.42` / `14.98` | `15.18 W` (`max 17.23 W`) | `21.120` / `74.848` | `rc=0` / `0.0147 s` |

Potwierdzone niezmienniki we wszystkich 9 eksportach Intel Native:
- Załadowana DLL: `runtime\intel\bin\sc_h_intel_native.dll` (`7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa`).
- `fallback_reason=none`, `hevc_hw_decode_active=True`, `decode_to_vp_cpu_copies=0`, `vp_to_encoder_cpu_copies=0`.
- `rate_control=VBR` (`encoder_accepted`: `rate_control=2`, `target_kbps=40000`, `max_kbps=50000`, `buffer_kb=10000`, `initial_delay_kb=5000`).
- `dts_monotonic=True`, `pts_ge_dts=True`, `audio_live_mux=True`, zero pośrednich plików audio.
- Dla GoPro HLG podgląd `p010_preview_bgra` tonuje BT.2100 HLG do sRGB na potrzeby podglądu GUI (stąd MAE `~20.8` względem surowego YUV420p10 HLG vs `~74.6` dla obrotu o 180°, co jednoznacznie potwierdza poprawną orientację 0°).

### Zgodność geometrii prędkościomierza i HUD
- Intel Native renderuje HUD przez wspólny renderer Pillow (`src/indicators/gauge.py`), bez zmian algorytmu rysowania.
- Funkcje `resolve_gauge_marker_radius_px()` oraz `resolve_gauge_needle_render_widths_px()` zachowują proporcje we wszystkich rozdzielczościach (`marker_size=7` -> promień `7/9/14/28 px`, obrys `1/1/2/4 px`, wewnętrzna średnica czerwonego wypełnienia `12/16/24/48 px` dla `540p/720p/1080p/4K`).
- Na klatkach `frame60.png` zmierzono `47-48 px` w `4K` (Intel Native i Generic D3D11), `24 px` w `1080p` oraz `14 px` w `720p`; wizualnie potwierdzono mapę Esri z trasą GPS, `EXP`, `ISO`, `Lean` oraz pełen zestaw wskaźników HUD. Porównanie `4K` klatki 60 Intel Native vs Generic D3D11 dało MAE całego kadru `4.722` (różnica stratnej kompresji HEVC).

---

## 6. Kolejka, STOP/ponowienie i wycięcia A/B

- **Kolejka 3 × 60 klatek** (`Intel SDR8 -> Intel SDR10 -> Generic D3D11`): ukończono `3/3` (`['done', 'done', 'done']`), klatki `60/60/60`, `12.12 / 11.86 / 6.40 FPS`, `window_closed=True`, `partials_locked=[]`, zero okien modalnych, `0` procesów potomnych po wyjściu.
- **STOP w trakcie kodowania i ponowienie (`--cancel-after 32.0` -> `--requeue`):** zatrzymanie zamknęło zapis bez blokady plików (`['cancelled']`, `partials_locked=[]`, `window_closed=True`), a ponowienie ukończyło render (`['done']`, `out_1.mp4` utworzony, `window_closed=True`).
- **Wycięcia A/B (`--cut 1.0:2.0 --frames 60`):** jawny fallback `[RESOLUTION ROUTE] requested=intel -> actual=generic` -> `hevc_qsv` (`LIVE MUX`, `60` klatek, `v_dur=2.002s`, `a_dur=2.000s`, `window_closed=True`, `partials_locked=[]`, `0` wiszących procesów).
- W toku testów zaobserwowano, że przy uruchomieniu przez kolejkę sam klucz `max_frames` z `options` w trybie kolejkowym wymaga przekazania zmiennej `SC_H_MAX_FRAMES` w środowisku testowym (zgodnie z uwagą w `tools/generic_d3d11_real_export.py`), ponieważ wywołanie `export_intel_native_d3d11(...)` w `src/ffmpeg/streaming.py` opiera limit klatek z harnessu kolejki o `SC_H_MAX_FRAMES` (pozostawiono bez modyfikacji poza zakresem).

---

## 7. Testy automatyczne (`pytest`)

- Końcowy przebieg (43 moduły testowe: Intel ABI/env/VBR/kolor/podgląd/dystrybucja/provisioning/izolacja, `P10.58G`/`G2`, `P10.59D1b`/`D2`, `P10.59E1`, status postępu QP/VBR, kolejka): **`380 passed, 3 skipped in 56.67s`** (`0` błędów).
- W pełnym niesfiltrowanym skanie wszystkich historycznych testów `tests/test_intel_*.py` 5 starych niepowiązanych modułów (`test_intel_av1_quantizer.py` ×2, `test_intel_map_broker.py` ×2, `test_intel_power_monitor.py` ×2, `test_intel_start_seed.py` ×1, `test_intel_telemetry_freeze.py` ×2) wykazuje wcześniejsze rozbieżności mocków/testów spoza zakresu `P10.59E1a` (pozostawiono nietknięte).

---

## 8. Publikacja runtime, provisioning i Git

- **GitHub Release (nie oznaczono jako `latest`):**
  - Tag: `sc-h-intel-native-p10-59e1a-7110b6c8` (`prerelease=true`, `make_latest=false`)
  - Strona wydania: `https://github.com/malcerz/SportCamHUD/releases/tag/sc-h-intel-native-p10-59e1a-7110b6c8`
  - Archiwum: `https://github.com/malcerz/SportCamHUD/releases/download/sc-h-intel-native-p10-59e1a-7110b6c8/sc-h-intel-native-win-x64.zip` (`117124 B`, SHA-256 ZIP: `2019804f0fa685ea3df9669ffa9cc8f1fef69af11b2b461b7e85c59c3b0ce367`)
  - Zweryfikowano anonimowe pobranie publiczne (bez tokena) i zgodność SHA-256 rozpakowanej DLL (`7110b6c8...`). Aktualne wydanie `latest` repozytorium pozostało niezmienione (`portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026`).
- **Czysty provisioning do świeżego katalogu (`common,amd,intel,nvidia,generic,generic_pascal,app`):**
  - `provision_runtime.py`: `provision: OK` (25/25 plików manifestu pobrane i zweryfikowane).
  - `provision_runtime.py --check`: `provision: OK`.
  - `runtime_dist_check.py --load-intel`: `intel.present=True`, `intel.sha256=7110b6c8...`, `intel_load.loaded=True`, `missing_exports=[]`, zero błędów zależności po stronie Intel.
- **Końcowy commit na `main`:** `e659e16506648b2965f3933ad0500eb55249c609` (wypchnięty na `origin/main`).
- Dane użytkownika (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD\session`), `def_layout.json` (`75f40d26`), `APP_VERSION`, `telemetry_parser` oraz pozostałe natywne DLL pozostały nienaruszone (kopie bezpieczeństwa w `<BACKUP_DIR>`).

---

## 9. Ograniczenia i gotowość do P10.59E2

- **Ograniczenia:** migracja LGPL (`P10.58B`) oraz usunięcie warstwy kompatybilności `TELEM_*` potrzebnej `telem_d3d11_generic.dll` pozostają odroczone poza to zadanie; na Iris Xe nie dodawano AV1 QSV; nie budowano EXE / Portable ZIP / MSIX.
- **Gotowość do `P10.59E2`:** **TAK** — Intel Native został w pełni zmigrowany do `sc_h_intel_native.dll` i `SC_H_INTEL_*` z zachowaniem pełnej kompatybilności wstecznej `TELEM_*`, przetestowany sprzętowo na Iris Xe oraz opublikowany w manifeście runtime.
