# SportCamHUD — P10.56H: walidacja timestampów Pascal na wydaniu 1.17.2

- **Data:** 2026-12-04
- **Stanowisko / host:** `DELLUCK` (`12th Gen Intel(R) Core(TM) i5-12400`, 12 wątków, Windows 11 Build `26300`, `31.7 GB` RAM)
- **GPU:** **NVIDIA Quadro P400** (Pascal GP107, `2048 MiB` VRAM, sterownik `32.0.15.8278`, LUID `00000000:0000c76d`, device `0x10de:0x1cb3`) + Intel(R) UHD Graphics 730 (sterownik `32.0.101.7092`)
- **Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`
- **Gałąź kodu:** `main` (`276efeb` → fast-forward `97646ae6f6adab1b8cdb47021fe02605895e93d8`, release `1.17.2`)
- **Środowisko Python:** `Python 3.14.7` (systemowy `py -3.14` oraz osadzony runtime EXE `1.17.2`)
- **Status końcowy:** **PARTIAL** *(walidacja timestampów Pascal, `NV_ENC_CAPS_NUM_MAX_BFRAMES == 0`, `raw + setts`, brak B-klatek, eksport `P3` 120 klatek, eksport `P5` 121 klatek oraz 3-segmentowe cięcie A/B 120 klatek — **PASS**; żądany eksport `P7` 121 klatek zakończył się błędem `NVENC_INIT_FAILED` (`nvEncInitializeEncoder` rc `8`) z powodu ustawiania `tfLevel=4` i `ULTRA_HIGH_QUALITY` w `ResolveEncoderProfile`, nie z powodu timestampów; kanoniczny `cut_export_probe.py` z otwartym MPV na 2 GB P400 napotkał limit VRAM pulpitu `138 MiB` wolnego)*

---

## Werdykt w sprawie przebudowy DLL Pascal

**Czy istnieje potrzeba przebudowy DLL Pascal (`telem_nvenc_p400.dll`, SHA-256 `6adff5fe`)?**

- **Ze względu na timestampy / brak NUT / transport `raw + setts`: NIE.** Fizyczna Quadro P400 raportuje `NV_ENC_CAPS_NUM_MAX_BFRAMES == 0` dla HEVC, wszystkie działające presety `P1–P5` pracują z `frameIntervalP == 1` (`0` B-klatek, wyłącznie klatki `I` i `P`), `resolve_native_stream_transport` wybiera `raw + setts` (`stream=raw_setts`, `stream_caps=0x00`), a wynikowe pliki MP4 mają ściśle monotoniczne DTS/PTS (`DTS == PTS`), czyste dekodowanie `-v warning -xerror` (`rc=0`) oraz pełną synchronizację audio/wideo/HUD (także przy cięciu wielosegmentowym A/B). DLL Pascal pozostawiono bez zmian.
- **Osobna usterka niezwiązana z timestampami (`P6`/`P7` `NVENC_INIT_FAILED`):** W obecnej DLL `6adff5fe` (oraz w `d3d11_nvenc_pipeline.cpp`) presety `P6` i `P7` nie przechodzą `nvEncInitializeEncoder` (błąd `8` `NV_ENC_ERR_INVALID_PARAM`), ponieważ kod ustawia `h.tfLevel = NV_ENC_TEMPORAL_FILTER_LEVEL_4` mimo `NV_ENC_CAPS_SUPPORT_TEMPORAL_FILTER == 0` i `frameIntervalP == 1 < 5`, a dla `P7` dodatkowo `NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY` (wyłącznie Turing+). W GUI suwak jakości wystawia wyłącznie `P1`, `P3` i `P5` (`P5` przechodzi poprawnie). Ewentualne wsparcie programowego `P6`/`P7` na Pascalu wymaga osobnego uzgodnienia poza bieżącym zadaniem.

---

## 1. Zabezpieczenie danych, aktualizacja repozytorium i instalacja EXE 1.17.2

1. **Kopia zapasowa przed aktualizacją:** `C:\_DEV\SportCamHUD_backups\p10_56h_20261204_072238` (`92` pliki):
   - `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`);
   - `%LOCALAPPDATA%\SportCamHUD\session` (`active_layout.json`);
   - `%LOCALAPPDATA%\Programs\SportCamHUD` (`def_layout.json`, `presets\cycling_dashboard_v1..v10.json`, `.sfx_install.json`, `.sfx_install_files.json`, `build_meta.json`);
   - stan repozytorium (`HEAD.txt`, `git_status_all.txt`, `git_diff.patch`, `git_stash_list.txt`, nieśledzone pliki robocze spoza `Raporty/` oraz `runtime\nvidia\bin`);
   - `user_hashes_before.json` z sumami SHA-256 `15` plików użytkownika.
2. **Aktualizacja `main`:** `git fetch origin` + `git merge --ff-only origin/main` (`276efeb` → `97646ae6f6adab1b8cdb47021fe02605895e93d8`), bez `git reset --hard`, bez `git clean` i bez zmian kodu.
3. **Weryfikacja runtime (`Python 3.14.7`):**
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app`:
     - `common`, `amd`, `generic`, `generic_pascal`, `app` oraz `runtime/nvidia/bin/telem_nvenc_p400.dll` (`6adff5fe`) — `ok`;
     - `runtime/nvidia/bin/telem_nvenc_native.dll` w drzewie roboczym ma starszy hash `406a4099...` vs `037a9ded...` z `runtime_manifest.json` (`HASH MISMATCH`, `1 problem(s)`) — pozostawiono bez zmian zgodnie z zakazem modyfikacji DLL; właściwy runtime użyty do testów pochodził z zainstalowanego EXE `1.17.2`.
   - `src.telemetry_native_gpmf.is_native_gpmf_available() == True`.
   - `py -3.14 -m src.ffmpeg.generic_d3d11 matrix` → `abi=2`, `libav=n9.0.1`, `ABI_OK`, automatyczny wybór `variant=pascal` (`NVIDIA Quadro P400`).
4. **Pobranie i instalacja `SportCamHUD-1.17.2-win64.exe`:**
   - Plik: `C:\_DEV\SportCamHUD-packages\1.17.2\SportCamHUD-1.17.2-win64.exe` (`681 588 797 B`).
   - SHA-256: `057fc8aaa0ccf665e79e728b16069354c884d7b392f29517a2f98bf1fe857892` (**zgodny**).
   - `--sfx-extract-only --sfx-quiet` → `rc=0`, `files_written=7061`, `.sfx_install.json`: `build_id="1.17.2-97646ae-c82ca2def6ca2a2a"`, `app_version="1.17.2"`, `source_commit="97646ae6f6adab1b8cdb47021fe02605895e93d8"`.
   - `--sfx-verify` → `rc=0`, `manifest_files=7060`, `verified_ok=7060`, `verified_bytes=1769859215`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]`.
   - `tools/runtime_dist_check.py %LOCALAPPDATA%\Programs\SportCamHUD --load-intel` (wykonane osadzonym `python.exe -s -E`) → `ok=true`, `manifest_files_checked=25`, `problems=[]`, `intel_load.loaded=true`.
   - Hashe DLL NVIDIA w instalacji `1.17.2`: `telem_nvenc_native.dll` = `037a9ded...`, `telem_nvenc_p400.dll` = `6adff5fe...`.
5. **Ustawienia użytkownika, skrót w menu Start i ręczne sprawdzenie aktualizacji:**
   - Zachowanie plików użytkownika: po instalacji i po wszystkich testach niezgodności SHA-256 wyniosły **`0 / 15`**.
   - Skrót w menu Start: `%APPDATA%\Microsoft\Windows\Start Menu\Programs\SportCamHUD.lnk` istnieje i wskazuje na `%LOCALAPPDATA%\Programs\SportCamHUD\SportCamHUD.exe` (`WorkingDirectory=%LOCALAPPDATA%\Programs\SportCamHUD`, `IconLocation=...,0`).
   - Ręczne sprawdzenie aktualizacji (`AutoUpdateManager.check_now(manual=True)` na runtime `1.17.2`, izolowany profil): `APP_VERSION=1.17.2`, wynik `{"status": "up_to_date", "manual": true, "error": "", "update": null}`.

---

## 2. Weryfikacja Pascal na fizycznej Quadro P400 (`nvEncodeAPI64.dll` + `telem_nvenc_p400.dll`)

### 2.1. Możliwości sprzętowe NVENC (`nvEncodeAPI64.dll`, max API `13.0`, DXGI `NVIDIA Quadro P400`)

| Kodek | `NV_ENC_CAPS_NUM_MAX_BFRAMES` | `SUPPORT_LOOKAHEAD` | `SUPPORT_TEMPORAL_AQ` | `SUPPORT_10BIT_ENCODE` | `SUPPORT_BFRAME_REF_MODE` | `SUPPORT_TEMPORAL_FILTER` |
|---|---|---|---|---|---|---|
| **HEVC** | **`0`** (`status=0`) | `1` | `0` | `1` | `0` | **`0`** |
| **H.264** | `4` (`status=0`) | `1` | `1` | `0` | `3` | — |

Uwaga: `probe_nvidia_native_capabilities()` dla `telem_nvenc_p400.dll` udostępnia wyłącznie **HEVC (`H.265`)** (`h264=false`, `hevc=true`, `av1=false`, `codecs=["H.265"]`), więc jedyny aktywny kodek na ścieżce NVIDIA Native Pascal ma `NV_ENC_CAPS_NUM_MAX_BFRAMES == 0`.

### 2.2. Załadowana DLL Pascal i transport `raw + setts`

- Wybór i ładowanie (nie tylko po nazwie pliku, lecz także przez weryfikację architektury DXGI/compute capability `cc 6.1`, sumę SHA-256 i eksporty ABI):
  - `resolve_nvidia_native_dll_selection()`: `variant="pascal"`, `arch="pascal"`, `gpu="Quadro P400 (cc 6.1)"`.
  - Ścieżka: `%LOCALAPPDATA%\Programs\SportCamHUD\runtime\nvidia\bin\telem_nvenc_p400.dll` (`1 773 568 B`).
  - SHA-256: `6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda`.
  - Eksporty i capabilities: `telem_nvenc_get_stream_caps` = brak (`stream_caps=0x00`), `telem_nvenc_set_stream_config` = brak, `telem_nvenc_get_color_caps` = obecny (`color_caps=0xDF`).
  - `resolve_native_stream_transport(dll, dll_path, spec)` → `use_nut=False`, `stream_caps=0`.
  - `raw_video_timestamp_args(ffmpeg_exe, "hevc", 30000, 1001)` → `["-bsf:v", "setts=ts=N*1001/30000/TB:duration=1001/30000/TB"]`.

### 2.3. Rzeczywista konfiguracja `frameIntervalP` i B-klatki dla presetów `P1–P7`

1. **Szablon sterownika `nvEncGetEncodePresetConfigEx` (HEVC, Quadro P400):**
   - `P1–P7` z `NV_ENC_TUNING_INFO_HIGH_QUALITY`: `frameIntervalP = 1` (`0` B-klatek).
   - `P7` z `NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY`: `frameIntervalP = 6` (szablon Turing+ UHQ; w kodzie DLL redukowany przez `if (maxB <= 0) outConfig.frameIntervalP = 1`).
2. **Rzeczywiste uruchomienie `telem_nvenc_p400.dll` (`6adff5fe`) na `GX020079.MP4` (4K HLG Main10, `P1–P7` po 15 klatek):**

| Preset | `qmode` | Kod wyjścia / `wait_rc` | Statystyki DLL (`I / P / B`) | `ffprobe` (`I / P / B`) | Rozmiar `.hevc` | Wynik |
|---|---|---|---|---|---|---|
| **P1** | `0` | `0` / `0` | `1 / 14 / 0` | `1 / 14 / 0` | `3 926 188 B` | **PASS** (`frameIntervalP=1`, brak B-klatek) |
| **P2** | `1` | `0` / `0` | `1 / 14 / 0` | `1 / 14 / 0` | `3 952 914 B` | **PASS** (`frameIntervalP=1`, brak B-klatek) |
| **P3** | `1` | `0` / `0` | `1 / 14 / 0` | `1 / 14 / 0` | `3 912 208 B` | **PASS** (`frameIntervalP=1`, brak B-klatek) |
| **P4** | `1` | `0` / `0` | `1 / 14 / 0` | `1 / 14 / 0` | `3 762 244 B` | **PASS** (`frameIntervalP=1`, brak B-klatek) |
| **P5** | `1` | `0` / `0` | `1 / 14 / 0` | `1 / 14 / 0` | `3 746 828 B` | **PASS** (`frameIntervalP=1`, brak B-klatek) |
| **P6** | `2` | `0` / `1` (`err=-1`) | `0 / 0 / 0` | `0 / 0 / 0` | `0 B` | **FAIL** (`nvEncInitializeEncoder failed: 8`) |
| **P7** | `2` (i `1`) | `0` / `1` (`err=-1`) | `0 / 0 / 0` | `0 / 0 / 0` | `0 B` | **FAIL** (`nvEncInitializeEncoder failed: 8`) |

*(Uwaga: `telem_nvenc_p400.dll` z commita `7a59e3ef` nie wypisuje linii diagnostycznej `[NVENC CONFIG]`, która została dodana dopiero w nowszej gałęzi `src/native/nvidia/d3d11_nvenc_pipeline`; faktyczne `frameIntervalP=1` potwierdzono zarówno w kodzie źródłowym `7a59e3ef`, w `nvEncGetEncodePresetConfigEx`, jak i zerową liczbą B-klatek w `TelemCompressionStats` i `ffprobe` dla każdego z działających presetów `P1–P5`.)*

---

## 3. Eksporty na runtime zainstalowanego EXE 1.17.2 (4K HLG HEVC Main10)

Źródło: `GX020079.MP4` (`3840×2160`, `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `30000/1001` FPS, `rotation=-180`, `aac LC 48000 Hz stereo`), tryb GPMF-only, `bitrate=40M`, `rotation=auto`, `hud_preview=on`, izolowany profil użytkownika i kopia `def_layout.json`.

| Próba | Harness / Preset / Klatki | Exit | Klatki `I / P / B` | Monotoniczność DTS/PTS i dekodowanie | `ffprobe` VBR / Bitrate | LIVE MUX AAC / Pliki pośrednie | Orientacja (`corr 0° vs 180°`) i HLG | FPS (Pipeline / Eff.) |
|---|---|---|---|---|---|---|---|---|
| **1. P3 (120 kl.)** | `supervise.py` + `generic_d3d11_real_export.py` (`P3`, `120`) | `0` (**PASS**) | `1 / 119 / 0` (`120/120`) | `v_dts_monotonic=True`, `v_pts_monotonic=True`, `DTS==PTS` (`0..119119`), `decoded_pts_monotonic=True`, `-xerror rc=0` (`0` ostrzeżeń) | `120/120` unikalnych rozmiarów (`156 304..973 854 B`), `44.92 Mbps` | `188/188` MD5 OK, `a_dts/pts_monotonic=True` / `0` plików pośrednich | `rot=-180°` (`0.9875` vs `0.4065`), `bt2020/arib-std-b67/bt2020nc`, `pc`, `Main 10` | `29.20` / `20.75` FPS |
| **2. P7 (121 kl.)** | `supervise.py` + `generic_d3d11_real_export.py` (`P7`, `121`) | `1` (**FAIL**) | `0 / 0 / 0` | `NVENC_INIT_FAILED`: `[NVENC INIT ERROR] nvEncInitializeEncoder failed: 8 (0x00000008)` / `StartNvencSession failed` | `—` | Brak pliku wynikowego | `—` | `—` |
| **2b. P5 (121 kl., maks. preset GUI)** | `supervise.py` + `generic_d3d11_real_export.py` (`P5`, `121`) | `0` (**PASS**) | `1 / 120 / 0` (`121/121`) | `v_dts_monotonic=True`, `v_pts_monotonic=True`, `DTS==PTS` (`0..120120`), `decoded_pts_monotonic=True`, `-xerror rc=0` (`0` ostrzeżeń) | `121/121` unikalnych rozmiarów (`—`), `42.42 Mbps` | `190/190` MD5 OK, `a_dts/pts_monotonic=True` / `0` plików pośrednich | `rot=-180°`, `bt2020/arib-std-b67/bt2020nc`, `pc`, `Main 10` | `24.02` / `18.40` FPS |
| **3a. Cięcie A/B (`cut_export_probe.py` + okno MPV)** | `supervise.py` + `cut_export_probe.py` (`P3`, `[[1.5,6.0],[7.5,12.0]]`, `120`) | `1` (**FAIL**) | `—` | `Configure failed for profile HEVC_BALANCED` przed `[VP FORMAT]` (desktop używał `1830/2048 MiB` VRAM, wolne `138 MiB` + okno `MPV hwdec=d3d11va`) | `—` | `—` | `—` | `—` |
| **3b. Cięcie A/B (120 kl., 3 segmenty, bez otwartego okna MPV)** | `supervise.py` + kontroler `RenderTab._on_cut_range` / `_start_render` (`P3`, `[[1.5,6.0],[7.5,12.0]]`, `120`) | `0` (**PASS**) | `3 / 117 / 0` (`120/120`, 1 IDR/segment) | `v_dts_monotonic=True`, `v_pts_monotonic=True`, `DTS==PTS` (`0..119119`), `decoded_pts_monotonic=True`, `-xerror rc=0` (`0` ostrzeżeń) | `120/120` unikalnych rozmiarów (`157 123..973 854 B`), `50.03 Mbps` | `189` pakietów AAC (`a_dts/pts_monotonic=True`), `verify_cut_output.py`: audio `lag=0 ms` (`r=1.0`, `32032/32032`), wideo `lag=0` (`r=0.9981`) / `0` plików pośrednich | `rot=-180°` (`0.9875` vs `0.4065`), `bt2020/arib-std-b67/bt2020nc`, `pc`, `Main 10`; `hud_mismatches=0/120` | `26.26` / `15.59` FPS |

### Szczegóły synchronizacji i HUD w przebiegach zakończonych sukcesem

- **Cięcie wielosegmentowe A/B (`3b`):** Wyeksportowane segmenty `[out 0..44 <- src 0..44]`, `[out 45..89 <- src 180..224]`, `[out 90..119 <- src 360..389]` są ciągłe na osi czasu (`0..119119` w bazie `1/30000`, stały krok `1001`), z osobną klatką I na początku każdego segmentu (`I=3`). Weryfikacja `native_states` potwierdziła `0/120` rozbieżności HUD (`target_dt`, prędkość, GPS, czas), a inspekcja wizualna `decoded_frame45.png` w przebiegu `3b` pokazała dokładny przeskok HUD na początek 2. segmentu (`06:55:56`, `CZAS: 00:06`, `15.4 KM/H`, `EXP: 1/423`, `40 M`, `264°`, `+0.5°`) względem przebiegu `1` (`06:55:52`, `CZAS: 00:01`, `16.1 KM/H`, `EXP: 1/491`, `39 M`, `262°`, `+4.4°`).
- **Analiza przyczyny błędu `P6`/`P7`:** W `native/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp` (commit `7a59e3ef`, źródło `telem_nvenc_p400.dll` `6adff5fe`, a także w obecnym `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp` w gałęzi `main`), gałąź `preset_num == 6 || 7` ustawia `h.tfLevel = NV_ENC_TEMPORAL_FILTER_LEVEL_4` bez sprawdzenia `NV_ENC_CAPS_SUPPORT_TEMPORAL_FILTER` (które na Quadro P400 wynosi `0`, a sam filtr czasowy NVENC wymaga `frameIntervalP >= 5`), a dla `P7` ponadto wymusza `NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY` (wyłącznie Turing+). Nie ma to związku z obsługą timestampów `raw + setts`.

---

## 4. Ograniczenia i stan końcowy

- Nie zmieniano kodu źródłowego, nie przebudowywano DLL/PYD, nie budowano nowego EXE/ZIP, nie wykonywano benchmarków ani pełnego `pytest`, nie wydzielano audio do plików pośrednich i zachowano LIVE MUX.
- Ścieżki sprzętowe RTX Modern (NUT), AMD Native oraz Intel Native QSV nie były przedmiotem eksportów w tym zadaniu (`NOT TESTED` dla eksportu na tym stanowisku).
- Zakończenie procesów: `Get-Process` potwierdził `0` aktywnych procesów `SportCam*`, `ffmpeg*`, `ffprobe*`, `mpv*`.
- Integralność danych użytkownika: końcowe porównanie SHA-256 potwierdziło `0 / 15` niezgodności względem `user_hashes_before.json`.
