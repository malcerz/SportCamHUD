# SportCamHUD — P10.53: aktualizacja stanowiska Surface do wspólnego `main`

- **Data:** 2026-11-27
- **Stanowisko:** Surface (`SURFACEMAL`) — Microsoft Windows 11 Pro (Build 26300), `12th Gen Intel(R) Core(TM) i7-1265U` (`10C/12T`), `15.8 GB` RAM, **Intel(R) Iris(R) Xe Graphics** (sterownik `32.0.101.7085`), schemat zasilania: `Wysoka wydajność` (`8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c`)
- **Repozytorium:** `malcerz/SportCamHUD`
- **Gałąź kodu:** `main`
- **Commit przed aktualizacją:** `38fa7b538dfb298072a117e58619fcc1b089f74f` (`integration/p10-42-unified`)
- **Commit po aktualizacji (fast-forward):** `68ef4dccdd7f9930c16eeb75b260bc493d2b07ae`
- **Katalog docelowy:** `C:\_DEV\SportCamHUD-generic`
- **Środowisko Python:** `Python 3.14.8` (64-bit AMD64) + `tzdata 2026.6` (`2026f`)
- **Status końcowy:** **PASS**

---

## 1. Aktualizacja repozytorium i zabezpieczenie danych

1. Przed jakąkolwiek modyfikacją utworzono niezależny, zweryfikowany backup poza drzewem repozytorium w `C:\Users\MalcerzSur\.sportcamhud-private-backups\p10_53_surface_20261127`:
   - ustawienia i kolejka z `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`, `qp_analysis\`);
   - aktywny layout i synchronizacja sesji z `%LOCALAPPDATA%\SportCamHUD\session` (`active_layout.json`, `active_layout.test_contaminated_20261018.json`, `telemetry_sync.json`);
   - lokalne `def_layout.json`, katalog `presets\` (`cycling_dashboard_v1.json`–`v10.json`) oraz `wzor\rower_ico.png`;
   - poprzednia wersja wymienianej biblioteki natywnej GPMF (`runtime/common/telemetry/gpmf/telem_gpmf_native.pyd`, `403 456 B`, SHA-256 `52bfceb3ca23bcb50e7bd946f6f863aba0a3ccf425187d65af913fafd80a944a`);
   - zrzut stanu Git (`git rev-parse HEAD`, `git branch -a -vv`, `git status -uall`, `git diff`) i poprzedniego User `PATH`.
2. Potwierdzono brak modyfikacji plików śledzonych (`git diff` pusty) oraz `0` kolizji nieśledzonych plików w `Raporty/` z `origin/main`.
3. Przełączono lokalnie na gałąź `main` (`git checkout -b main`, tracking `origin/main`) i wykonano czysty fast-forward: `git merge --ff-only origin/main` (`38fa7b5..68ef4dc`, 70 zmienionych plików). Nie użyto `reset --hard`, `git clean` ani `force push`, nie utworzono dodatkowych katalogów roboczych ani gałęzi roboczych, nie zmieniono kodu produktu.
4. Po testach potwierdzono identyczne sumy SHA-256 plików użytkownika (`def_layout.json`, `app_preferences.json`, `export_queue.json`, `active_layout.json`) względem kopii zapasowej.

---

## 2. Środowisko Python 3.14 x64 i biblioteki natywne

### 2.1 Ujednolicenie Python 3.14 x64
- Domyślnie w systemie `python` oraz `py` wskazywały na `Python 3.15.0` (`pythoncore-3.15-64`), a w `Python 3.14.8` (`C:\Users\MalcerzSur\AppData\Local\Python\pythoncore-3.14-64\python.exe`) brakowało m.in. `tzdata` i `psutil`.
- Doinstalowano brakujące zależności w `Python 3.14.8 x64`: `tzdata 2026.6`, `psutil 7.2.2`, `pefile 2024.8.26`, `py7zr 1.1.4`, `cryptography 50.0.2`, `pybind11 3.1.0` (pozostałe pakiety z `pyproject.toml`: `PySide6 6.12.0`, `numpy 2.5.4`, `pillow 13.0.0`, `opencv-python 5.0.0.93`, `fitparse 1.2.0`, `orjson 3.13.0`, `python-mpv 1.0.8`, `pyopencl 2026.1.4`, `requests 2.34.2`, `pytest 9.2.0` były zainstalowane).
- Ustawiono `pythoncore-3.14-64` i `pythoncore-3.14-64\Scripts` na początku User `PATH` (z rozgłoszeniem `WM_SETTINGCHANGE`) oraz skonfigurowano `PyManager.json` (`default_tag: "3.14"`, `PYTHON_MANAGER_DEFAULT=3.14`, `py install --refresh`). Dzięki temu zarówno `python`, `py`, shimy `WindowsApps\python.exe` / `Python\bin\python.exe`, jak i `Start_SportCamHUD.cmd` uruchamiają `Python 3.14.8 x64`.
- Zweryfikowano rzeczywiście załadowany parser GPMF i strefę czasową w `Python 3.14.8`:
  - `src.telemetry_native_gpmf.is_native_gpmf_available() == True`
  - załadowany moduł: `C:\_DEV\SportCamHUD-generic\runtime\common\telemetry\gpmf\telem_gpmf_native.pyd`
  - SHA-256 załadowanego pliku: `befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1` (brak duplikatów przysłaniających `.pyd`)
  - `src.local_time.resolve_display_timezone({})` -> `Europe/Warsaw` (`[TIMEZONE] system zone 'Central European Standard Time' -> Europe/Warsaw (tzdata 2026f)`).

### 2.2 Provisioning dla stanowiska Surface i weryfikacja SHA-256 bibliotek
- Pierwsze sprawdzenie `provision_runtime.py --check --vendors common,intel,generic,app` wykryło nieaktualny `telem_gpmf_native.pyd` (`HASH MISMATCH`, stary hash `52bfceb3...`) oraz brak `runtime/generic/bin/telem_trackup_rotate.dll` (został pobrany przez mechanizm pakietów).
- Zgodnie z instrukcją nie nadpisano działających plików innych platform; po wcześniejszym zabezpieczeniu starego `telem_gpmf_native.pyd` usunięto nieaktualny plik i wykonano provisioning `python tools/provision_runtime.py --vendors common,intel,generic,app`. Końcowe `--check` zwróciło **`provision: OK`** (opcjonalne/nieobecne dla innych źródeł `avdevice-63.dll` i `avfilter-12.dll` w `intel/bin` nie są wymagane).
- `python -m src.ffmpeg.generic_d3d11 matrix` potwierdziło: `abi=2`, `libav=9.0.1-full_build-www.gyan.dev`, `ABI_OK`, `variant=default` (`runtime/generic/bin`), `Intel(R) Iris(R) Xe Graphics` (`hevc_qsv` 10-bit `p010le` oraz 8-bit `nv12` `ok=True`, `compositor_ok=True`).
- `tools/runtime_dist_check.py . --load-intel` potwierdziło: 17 sprawdzonych plików manifestu zgodnych, `intel_load`: `loaded=True`, `missing_exports=[]` (pozostałe komunikaty `runtime_dist_check` dotyczą specyfiki pakietu portable, tj. braku `amd`/`nvidia` na stanowisku Surface, systemowych DLL VC++/Python oraz historycznych `.bak_*`).

| Komponent | Ścieżka | Rozmiar [B] | SHA-256 | Stan |
|---|---|---:|---|---|
| GPMF Native (P10.51, cp314) | `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `670 720` | `befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1` | Zaktualizowany (z `52bfceb3...`), **OK (załadowany)** |
| DJI Telemetry Parser (cp314) | `runtime/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd` | `5 854 720` | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` | **OK (załadowany)** |
| FFmpeg CLI | `runtime/common/ffmpeg/ffmpeg.exe` | `223 938 560` | `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133` | **OK** |
| FFprobe CLI | `runtime/common/ffmpeg/ffprobe.exe` | `223 724 544` | `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3` | **OK** |
| Intel Native QSV DLL | `runtime/intel/bin/telem_intel_native.dll` | `254 976` | `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106` | **OK (załadowany)** |
| Generic D3D11 DLL | `runtime/generic/bin/telem_d3d11_generic.dll` | `104 960` | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` | **OK (załadowany)** |
| Generic Track-Up DLL | `runtime/generic/bin/telem_trackup_rotate.dll` | `15 872` | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` | Pobrany (brakował), **OK** |
| Generic/Intel FFmpeg `avcodec-63.dll` | `runtime/generic/bin/avcodec-63.dll` | `97 830 912` | `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` | **OK** |
| Generic/Intel FFmpeg `avformat-63.dll` | `runtime/generic/bin/avformat-63.dll` | `20 256 256` | `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` | **OK** |
| Generic/Intel FFmpeg `avutil-61.dll` | `runtime/generic/bin/avutil-61.dll` | `3 160 576` | `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` | **OK** |
| Generic/Intel FFmpeg `swresample-7.dll` | `runtime/generic/bin/swresample-7.dll` | `486 912` | `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` | **OK** |
| Generic/Intel FFmpeg `swscale-10.dll` | `runtime/generic/bin/swscale-10.dll` | `2 421 760` | `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964` | **OK** |
| libmpv (podgląd GUI) | `libmpv-2.dll` | `119 725 568` | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` | **OK** |
| Ikona Lean HUD | `wzor/rower_ico.png` | `5 009` | `5df0fc1fd26bea117d03ea8835a64a8147ec91df81f0567772c3b4e9eb75d488` | **OK** |
| AMD Native DLL (P10.52B) | `runtime/amd/bin/telem_amd_native.dll` | — | wymagany w manifeście: `87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd` | Brak GPU AMD na Surface (`NOT NEEDED / MISSING`) |
| NVIDIA Native DLLs | `runtime/nvidia/bin/*.dll` | — | — | Brak GPU NVIDIA na Surface (`NOT NEEDED / MISSING`) |

---

## 3. Krótka walidacja na stanowisku Surface (120 klatek, kanoniczny harness)

Wszystkie eksporty wykonano kanonicznym harnessem `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` na zimowym nagraniu GoPro `C:\GoPro\2026-11-10\GX010438.MP4` (4K HEVC Main 10 HLG, `3840x2160`, `29.97 fps`, `rotation=-180`, start `2026-11-10T14:39:35.132 UTC`, **niekanoniczny względem `BENCHMARKS.md`** — brak pliku `GX020079.MP4` na stanowisku; wybrano `GX010438.MP4`, ponieważ `GX010418.MP4` i `GX010437.MP4` mają w pierwszych 4.5 s prędkość `0.00 km/h`).

Eksporty wykonano w trybie **wyłącznie GPMF** (`--fit=`, `auto_activity_source=none`), na **izolowanej kopii layoutu** (`scratch/p10_53/isolated_layout_z12.json` z `lean_indicator.zero_offset = 12.0` oraz kontrolnie `isolated_layout_z0.json` z `zero_offset = 0.0`), w izolowanych `TELEM_CONFIG_DIR`, `APPDATA`, `LOCALAPPDATA` i `TEMP`, przy `QT_QPA_PLATFORM=offscreen`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, profilu `balanced`, `40M`, `rotation=auto`, `--preview on --capture-preview --grab-gui-at 45 --timeout 240`.

### 3.1 Wyniki eksportów 120 klatek

| Backend | Klatki | Exit | Adapter / Enkoder / DLL | Fallback | Wydajność / Czas | Moc SoC/RAPL | `ffprobe` (wideo / HLG / audio LIVE MUX) | Pełne dekodowanie (`ffmpeg -xerror`) |
|---|---:|---:|---|---|---|---|---|---|
| **Generic QSV HEVC Main10 HLG** (`zero_offset=12.0`, GUI grab) | 120 | `0` | `Intel(R) Iris(R) Xe Graphics` / `hevc_qsv` (`telem_d3d11_generic.dll`, `zero_copy=1/1`) | `none` | `pipeline=13.82`, `stream=7.78`, `eff=4.44 FPS` (`wall=28.1s`, `load=19.1s`, `sv=63.1s`) | śr. `15.06 W`, max `17.54 W`, `0.1108 Wh` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`, `42.98 Mb/s`; `aac LC` `187/187` (`3.989s` vs `4.004s`) | `RC=0` |
| **Intel Native HEVC Main10 HLG** (`zero_offset=12.0`, GUI grab) | 120 | `0` | `Intel(R) Iris(R) Xe Graphics` / `intel` (`telem_intel_native.dll` `fcf2e445`, `TU=4`) | `none` | `render=11.38`, `eff=9.70 FPS` (`wall=15.6s`, `load=12.3s`, `sv=39.7s`) | śr. `14.99 W`, max `18.15 W`, `0.0580 Wh` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`, `43.04 Mb/s`; `aac LC` `187/187` (`3.989s` vs `4.004s`) | `RC=0` |
| **Generic QSV HEVC Main10 HLG** (`zero_offset=0.0`, baza Lean) | 120 | `0` | `Intel(R) Iris(R) Xe Graphics` / `hevc_qsv` (`telem_d3d11_generic.dll`, `zero_copy=1/1`) | `none` | `pipeline=22.68`, `stream=10.63`, `eff=8.11 FPS` (`wall=14.8s`, `load=12.2s`, `sv=37.5s`) | śr. `15.04 W`, max `16.76 W`, `0.0596 Wh` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`, `42.99 Mb/s`; `aac LC` `187/187` | `RC=0` |

### 3.2 Weryfikacja kryteriów szczegółowych

| Kryterium | Wynik | Dowód |
|---|---|---|
| **Poprawny czas zimowy** | **PASS** | `tests/test_timezone_dst.py` + `test_gpmf_chapter_time.py` + `test_lean_offset_unified.py` -> **59 passed, 13 skipped** (lokalne ścieżki `K:/...`). W logu aplikacji: `[TIMEZONE] system zone 'Central European Standard Time' -> Europe/Warsaw (tzdata 2026f)`. Na wyrenderowanych klatkach z `GX010438.MP4` (`2026-11-10T14:39:35.132 UTC`): `DATA: 2026-11-10`, `GODZINA: 15:39:35` (kl. 0) -> `15:39:36` (kl. 45) -> `15:39:39` (kl. 119), czyli poprawny czas zimowy CET (`+01:00`). |
| **Synchronizacja GPMF (natywny parser)** | **PASS** | `[GPMF] parser=NATIVE file=GX010438.MP4`, `PYTHON_FALLBACK_CHANNELS=-`, `FALLBACK_REASON=none`, `method=gps9_stmp_v2`, `session_offset=0.0s`, `stmp_realtime=True`, `reliable=True quality=exact`. |
| **Prędkość, wysokość, dystans przy samym GPMF** | **PASS** | Przy `--fit=` i `auto_activity_source=none`: logi potwierdzają `source=gpmf (fallback from fit)` dla `speed_text`, `alt_text` i `fit_distance_text`. Wizualnie na kl. 45 (oba backendy): prędkościomierz **`4.4 KM/H`** (`4.5 KM/H` na kl. 119), wysokość **`21 M`** (wskaźnik na podziałce ok. `21–23 m`), dystans z suwakiem (`0.0 KM` / skala `3.4 KM` / `6.7 KM`), mapa Esri z czerwoną trasą GPMF, dane kamery (`EXP`, `ISO`, `GP 9.2–9.7 C`). |
| **Kompas — weryfikacja wizualna** | **PASS** | Wizualna inspekcja wycinków 1:1 4K z kl. 45 (`crop_compass_lean.png`) i kl. 0 / 119 dla Generic QSV i Intel Native: wyraźna okrągła tarcza kompasu z podziałką, kierunkami `S`, `W`, `E`, `N`, czerwoną wskazówką skierowaną ku górze i dynamicznie zmieniającym się odczytem **`158°`** (kl. 0) -> **`161°`** (kl. 45) -> **`151°`** (kl. 119). |
| **Kalibracja Lean z niezerowym `zero_offset`** | **PASS** | Wycinki 1:1 kl. 45: przy `zero_offset=0.0` (Generic QSV) Lean = **`-9.8°`**; przy `zero_offset=12.0` (`layout_sha256=667f0021733d1c450e277f736e5988112627239caa5dac53067172f75f013ea4`) zarówno **Generic QSV**, jak i **Intel Native** wyrenderowały identyczny przechył roweru w lewo i odczyt **`-21.8°`** (`-9.8° - 12.0° = -21.8°`). |
| **Prawidłowy HUD i podgląd** | **PASS** | Generic QSV `preview_first.bgra` (`960x540`): `mean_rgb=[110.6, 101.1, 92.5]`, `green_dom=0.0007` (brak zielonego podglądu). Intel Native: `[INTEL PREVIEW SUMMARY] captured=8 failed=0`. `gui_preview_label.png` (`1117x628`, przechwycony obraz `1112x626`, `fullscreen_opened=True`, `fullscreen_closed=True`): Generic `green_dom=0.0006`, Intel Native `green_dom=0.0009`. (Uwaga: w `run2_intel_native_z12` brak pliku `preview_first.bgra`, ponieważ `generic_d3d11_real_export.py` podpina przechwyt na poziomie slotu Qt przed uruchomieniem i w Intel Native podgląd jest w pełni widoczny w `gui_window.png` / `gui_preview_label.png`). |
| **Orientacja, HLG, LIVE MUX, pełne dekodowanie** | **PASS** | `rotation=-180` zachowany poprawnie (obraz nieodwrócony), `hevc Main 10`, `yuv420p10le`, `bt2020nc/arib-std-b67/bt2020`, audio `aac LC` (`187` pakietów) w **LIVE MUX** bez wydzielania pośrednich plików audio (`0` plików `.wav/.aac/.m4a/.mp3/.opus` w katalogach testowych); pełne `ffmpeg -v error -xerror -i export.mp4 -f null -` zwróciło `RC=0` dla wszystkich 3 eksportów. |
| **Prawidłowe zamknięcie aplikacji** | **PASS** | Wszystkie przebiegi zakończone `exit_code=0`, `[PREVIEW RESOURCE RELEASE] reason=app_shutdown worker_alive=0`, `[HUD TEMP] cleaned up ...`, `0` osieroconych procesów (`python*`/`ffmpeg*`/`ffprobe*`/`mpv*`/`SportCam*`) i `0` pozostawionych katalogów `SportCamHUD_prepared_*`. |
| **Izolacja layoutu i nadpisywanie przez projekt/harness** | **OBSERWACJA (znana)** | Obok `GX010438.MP4` nie ma pliku `.layout.json`. Z inspekcji `src/gui/qt/_mixins/project_mixin.py` (linie 3121–3180) oraz `tools/generic_d3d11_real_export.py` (linie 231–232) wynika, że gdyby obok MP4 istniał plik `.layout.json`, ma on najwyższy priorytet i nadpisałby `--layout`; ponadto bez `_working_layout_active = True` lub wskazania `_startup_preset` na izolowany plik testowy `_on_files_selected()` wczytuje `def_layout.json`. W testach zastosowano izolowany `TELEM_CONFIG_DIR` oraz jawne `_startup_preset`, co zachowało `zero_offset=12.0` (`-21.8°`). |

### 3.3 Ścieżki nieprzeznaczone dla tego stanowiska (`NOT TESTED`)
- RTX: Generic HEVC i NVIDIA Native AV1 — `NOT TESTED` (brak GPU NVIDIA RTX na stanowisku).
- P400: Generic i NVIDIA Native Pascal — `NOT TESTED` (brak GPU NVIDIA Pascal na stanowisku).
- AMD Native — `NOT TESTED` (brak GPU AMD na stanowisku).

---

## 4. Lista katalogów w `C:\_DEV` i ich rozmiary (nic nie usunięto)

Zgodnie z ograniczeniami nie usunięto żadnego starego katalogu. Stan `C:\_DEV`:

| Katalog | Rozmiar [MB] | Rozmiar [GB] | Uwagi |
|---|---:|---:|---|
| `C:\_DEV\SportCamHUD-generic` | `1 612.7` | `1.57` | **Jedyny docelowy katalog aktywny (ZACHOWAĆ)** *(zawiera ~476 MB dowodów w `scratch\p10_53` oraz ~1136 MB repozytorium+runtime)* |
| `C:\_DEV\SportCamHUD_Intel_P10_20_STABLE` | `1 672.7` | `1.63` | Zbędny / historyczny snapshot Intel P10.20 (do decyzji użytkownika) |
| `C:\_DEV\SportCamHUD-intel` | `1 657.3` | `1.62` | Zbędny / stary checkout Intel (do decyzji użytkownika) |
| `C:\_DEV\SportCamHUD-generic-test` | `687.8` | `0.67` | Zbędny / stary checkout testowy (do decyzji użytkownika) |
| `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC2` | `623.9` | `0.61` | Zbędny / eksperymentalny RC2 GPU HUD (do decyzji użytkownika) |
| `C:\_DEV\SportCamHUD_TestRuns` | `430.0` | `0.42` | Stare wyniki testów (do decyzji użytkownika) |
| `C:\_DEV\wyniki_intel_120` | `397.5` | `0.39` | Stare wyniki testów Intel 120 kl. (do decyzji użytkownika) |
| `C:\_DEV\P10_19_run2_tests` | `167.2` | `0.16` | Stare artefakty testowe P10.19 (do decyzji użytkownika) |
| `C:\_DEV\P10_3_1000F_20261120` | `167.1` | `0.16` | Stare artefakty testowe P10.3 (do decyzji użytkownika) |
| `C:\_DEV\P10_20_tests` | `29.3` | `0.03` | Stare artefakty testowe P10.20 (do decyzji użytkownika) |
| `C:\_DEV\P10_1_Intel_QSV_20261120` | `3.4` | `0.00` | Stare logi/artefakty P10.1 (do decyzji użytkownika) |
| `C:\_DEV\P10_5_MultiRect_20261120` | `2.8` | `0.00` | Stare artefakty P10.5 (do decyzji użytkownika) |
| `C:\_DEV\P10_7_Performance_20261120` | `1.8` | `0.00` | Stare artefakty P10.7 (do decyzji użytkownika) |
| `C:\_DEV\P10_6_Intel_Auto_20261120` | `1.4` | `0.00` | Stare artefakty P10.6 (do decyzji użytkownika) |
| `C:\_DEV\SportCamEvaluator` | `1.0` | `0.00` | Narzędzie ewaluatora (do decyzji użytkownika) |
| `C:\_DEV\P10_2_Intel_Native_20261120` | `0.9` | `0.00` | Stare artefakty P10.2 (do decyzji użytkownika) |
| `C:\_DEV\SportCamHUD-Android-main` | `0.4` | `0.00` | Osobny projekt Android (do decyzji użytkownika) |
| `C:\_DEV\P10_4_MultiRect_20261120` | `0.2` | `0.00` | Stare artefakty P10.4 (do decyzji użytkownika) |
| `C:\_DEV\.claude` | `0.0` | `0.00` | Pusty/konfiguracyjny katalog agenta (do decyzji użytkownika) |

Łączny rozmiar pozostałych katalogów w `C:\_DEV` poza `SportCamHUD-generic`: **~5 844.7 MB (~5.71 GB)**.
