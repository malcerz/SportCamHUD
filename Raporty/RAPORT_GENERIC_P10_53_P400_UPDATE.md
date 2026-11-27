# SportCamHUD — P10.53: aktualizacja stanowiska P400 do wspólnego `main`

- **Data:** 2026-11-27
- **Stanowisko:** P400 (`DELLUCK`) — Intel Core i5-12400 (6C/12T), `31.7 GB` RAM, **NVIDIA Quadro P400** (Pascal GP107, `cc 6.1`, `2048 MiB` VRAM, sterownik `582.78` / `32.0.15.8278`, NVENC API `13.0`) + **Intel(R) UHD Graphics 730** (sterownik `32.0.101.7092`)
- **Repozytorium:** `malcerz/SportCamHUD`
- **Gałąź kodu:** `main`
- **Commit przed aktualizacją:** `04f1c776797e0d27114340f6d0448d6a2f3596a4`
- **Commit po aktualizacji (fast-forward):** `68ef4dccdd7f9930c16eeb75b260bc493d2b07ae`
- **Katalog docelowy:** `C:\_DEV\SportCamHUD-generic`
- **Środowisko Python:** `Python 3.14.7` (64-bit AMD64) + `tzdata 2026.6` (`2026f`)
- **Status końcowy:** **PASS**

---

## 1. Aktualizacja repozytorium i zabezpieczenie danych

1. Zabezpieczono niezależną kopię lokalnych zmian i danych użytkownika poza drzewem repozytorium (bez tworzenia dodatkowych katalogów w `C:\_DEV`):
   - ustawienia i kolejka z `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`) oraz aktywny layout sesji `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`;
   - lokalne `def_layout.json` oraz katalog `presets/`;
   - pełny `git diff`, `git status` i kopie 46 zmodyfikowanych plików śledzonych;
   - 8 nieśledzonych plików kolidujących z `origin/main` przeniesionych do backupu;
   - poprzednie wersje 3 wymienianych bibliotek natywnych (`telem_gpmf_native.pyd`, `telem_nvenc_native.dll`, `telem_amd_native.dll`).
2. Zmodyfikowane pliki śledzone odłożono czysto przez `git stash push -m "backup-p10-53-before-ff-20261127"` (bez `reset --hard`, `git clean` ani `force push`).
3. Wykonano fast-forward: `git merge --ff-only origin/main` (`04f1c77..68ef4dc`).
4. Nie utworzono żadnych dodatkowych katalogów roboczych ani lokalnych gałęzi; nie zmieniono kodu produktu.

---

## 2. Środowisko Python 3.14 x64 i biblioteki natywne

### 2.1 Ujednolicenie Python 3.14 x64
- Zainstalowano brakujący pakiet `tzdata 2026.6` w `Python 3.14.7` (64-bit). Pozostałe zależności z `pyproject.toml` (`PySide6 6.11.1`, `numpy 2.5.2`, `pillow 12.3.0`, `opencv-python 5.0.0.93`, `fitparse 1.2.0`, `orjson 3.11.9`, `python-mpv 1.0.8`, `pyopencl 2026.1.2`, `requests 2.34.2`, `psutil 7.2.2`, `pytest 9.1.1`) były obecne i aktualne.
- W zmiennej użytkownika `PATH` ścieżki `pythoncore-3.14-64`, `pythoncore-3.14-64\Scripts` oraz `Python\bin` zostały ustawione **przed** `Python312` wraz z rozgłoszeniem `WM_SETTINGCHANGE`, dzięki czemu standardowe wywołanie `python SportCamHUD.py` oraz `Start_SportCamHUD.cmd` uruchamiają `Python 3.14.7 x64`.
- Zweryfikowano rzeczywiste ładowanie natywnego modułu GPMF w `Python 3.14.7`:
  - `src.telemetry_native_gpmf.is_native_gpmf_available() == True`
  - załadowany plik: `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd`
  - SHA-256 załadowanego pliku: `befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1` (brak duplikatów przysłaniających `.pyd`).

### 2.2 Provisioning i weryfikacja SHA-256 bibliotek
Po zabezpieczeniu poprzednich wersji wymieniono wyłącznie 3 komponenty niezgodne z `runtime/runtime_manifest.json` (`telem_gpmf_native.pyd`, `telem_nvenc_native.dll`, `telem_amd_native.dll`) oraz doprovisionowano `runtime/generic/bin_pascal/*.dll`. Końcowe `tools/provision_runtime.py --check --vendors common,nvidia,amd,intel,generic,generic_pascal,app` zakończyło się wynikiem **`provision: OK`**.

| Komponent | Ścieżka | Rozmiar [B] | SHA-256 | Stan |
|---|---|---:|---|---|
| GPMF Native (P10.51, py314) | `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `670 720` | `befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1` | Zaktualizowany (z `52bfceb3...`), **OK** |
| DJI Telemetry Parser (py314) | `runtime/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd` | `5 854 720` | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` | **OK** |
| AMD Native DLL (P10.52B) | `runtime/amd/bin/telem_amd_native.dll` | `299 008` | `87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd` | Zaktualizowany (z `bbca75fb...`), **OK** |
| NVIDIA Native Pascal DLL | `runtime/nvidia/bin/telem_nvenc_p400.dll` | `1 745 920` | `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` | **OK** (aktywny na P400) |
| NVIDIA Native Modern DLL | `runtime/nvidia/bin/telem_nvenc_native.dll` | `3 980 116` | `e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3` | Zaktualizowany (z `790de0e9...`), **OK** |
| Intel Native QSV DLL | `runtime/intel/bin/telem_intel_native.dll` | `254 976` | `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106` | **OK** |
| Generic D3D11 DLL | `runtime/generic/bin/telem_d3d11_generic.dll` | `104 960` | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` | **OK** |
| Generic Track-Up DLL | `runtime/generic/bin/telem_trackup_rotate.dll` | `15 872` | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` | **OK** |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/avcodec-63.dll` | `30 998 528` | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` | Pobrany (NVENC 13.0), **OK** |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/avformat-63.dll` | `2 643 456` | `32ac9f429c6a65937c8e5481e1e01ab3c0ba3a17b5a454e18b385a57bacffe18` | Pobrany (NVENC 13.0), **OK** |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/avutil-61.dll` | `1 985 024` | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` | Pobrany (NVENC 13.0), **OK** |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/swresample-7.dll` | `143 872` | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` | Pobrany (NVENC 13.0), **OK** |
| Generic FFmpeg Pascal | `runtime/generic/bin_pascal/swscale-10.dll` | `1 756 160` | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` | Pobrany (NVENC 13.0), **OK** |

Dodatkowo `py -3.14 -m src.ffmpeg.generic_d3d11 matrix` potwierdziło: `abi=2`, `libav=n9.0.1`, `ABI_OK`, automatyczny wybór `variant=pascal` (`runtime/generic/bin_pascal`) dla `NVIDIA Quadro P400`.

---

## 3. Krótka walidacja na stanowisku P400 (120 klatek, kanoniczny harness)

Wszystkie eksporty wykonano kanonicznym harnessem `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` na kanonicznym klipie `GX020079.MP4` (4K HEVC Main 10 HLG, `rotation=-180`, chapter 2 z `session_offset_s=1665.718912s`) w trybie **wyłącznie GPMF** (`--fit=`, `auto_activity_source=none`), na **izolowanej kopii layoutu** `scratch/p10_53/isolated_layout.json` z ustawionym niezerowym `lean_indicator.zero_offset = 12.0`, przy `QT_QPA_PLATFORM=offscreen`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, profilu `balanced`, `40M`, `rotation=auto`, `--preview on --capture-preview --timeout 180`.

### 3.1 Wyniki eksportów 120 klatek

| Backend | Klatki | Exit | Adapter / Enkoder / DLL | Fallback | Wydajność / Czas | VRAM peak | `ffprobe` (wideo / HLG / audio LIVE MUX) | Pełne dekodowanie (`ffmpeg -xerror`) |
|---|---:|---:|---|---|---|---|---|---|
| **Generic P400 HEVC Main10 HLG** (`zero_offset=0.0`, GUI grab) | 120 | `0` | `NVIDIA Quadro P400` / `hevc_nvenc` (`bin_pascal` NVENC 13.0, `zero_copy=1/1`) | `none` | `pipeline=16.13`, `render=11.96`, `eff=9.89 FPS` (`sv=61.8s`, `load=34.6s`) | `1086.1 MiB` (`1 138 851 840 B`) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; `aac LC 48kHz 2ch` `187/187` (`3.989s` vs `4.004s`) | `RC=0` |
| **NVIDIA Native Pascal HEVC Main10 HLG** (`zero_offset=0.0`) | 120 | `0` | `NVIDIA Quadro P400` / `telem_nvenc_p400.dll` (`9ae958ea`) | `none` | DLL `19.7 FPS` (`wall=6.08s`, `sv=15.8s`, `load=1.47s`) | `599.9 MB` (raport DLL) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; `aac LC 48kHz 2ch` `188/188` (`4.011s` vs `4.004s`) | `RC=0` |
| **Generic P400 HEVC Main10 HLG** (`zero_offset=12.0` aktywne) | 120 | `0` | `NVIDIA Quadro P400` / `hevc_nvenc` (`bin_pascal`, `zero_copy=1/1`) | `none` | `steady_fps=21.27 FPS` (`sv=27.8s`, `load=1.48s`) | `1018.0 MiB` (`1 067 450 368 B`) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; LIVE MUX `aac` | `RC=0` |
| **NVIDIA Native Pascal HEVC Main10 HLG** (`zero_offset=12.0` aktywne) | 120 | `0` | `NVIDIA Quadro P400` / `telem_nvenc_p400.dll` (`9ae958ea`) | `none` | DLL `17.6 FPS` (`wall=6.81s`, `sv=26.1s`, `load=1.38s`) | `599.9 MB` (raport DLL) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `120/120`, `rot=-180`; LIVE MUX `aac` | `RC=0` |

### 3.2 Weryfikacja kryteriów szczegółowych

| Kryterium | Wynik | Dowód |
|---|---|---|
| **Poprawny czas zimowy** | **PASS** | `tests/test_timezone_dst.py` -> **22/22 PASS** (w tym `test_reported_case_winter_recording_shows_0600_not_0700`); w logu aplikacji: `[TIMEZONE] system zone 'Central European Standard Time' -> Europe/Warsaw (tzdata 2026f)`; realny klip zimowy `GX010409.MP4`: `2026-10-29T13:54:20.975+00:00` -> `2026-10-29T14:54:20.975+01:00` (CET `+01:00`) |
| **Synchronizacja GPMF (natywny parser)** | **PASS** | `[GPMF] parser=NATIVE file=GX020079.MP4`, `PYTHON_FALLBACK_CHANNELS=-`, `FALLBACK_REASON=none`, `method=gps9_stmp_v2`, `session_offset=1665.718912s`, `stmp_realtime=True`; `tests/test_gpmf_chapter_time.py` -> **12/12 PASS** (13 skip dla brakujących ścieżek lokalnych `K:/...`) |
| **Prędkość, wysokość, dystans i kompas przy samym GPMF** | **PASS** | Inspekcja wizualna klatki 45 obu eksportów bez FIT (`--fit=`): `speed_text` = **`16.0 KM/H`** (fallback `fit->gpmf`), `alt_text` = **`39 m`** (fallback `fit->gpmf`), `fit_distance_text` = **`0.0 KM`** z przesuwającym się markerem na podziałce `0.0–0.2 KM` (fallback `fit->gpmf`), mapa Esri z trasą GPMF, dane kamery (`EXP 1/491`, `ISO 100`, `GP 37.6 C`) |
| **Kompas — weryfikacja wizualna** | **PASS** | Wizualna inspekcja wycinków 1:1 4K z klatki 45: zarówno Generic P400, jak i NVIDIA Native Pascal rysują czytelną, poprawnie obróconą tarczę kompasu z czerwoną wskazówką i odczytem **`262°`** (kierunek `W` u góry pod wskazówką, `N` po prawej, `S` po lewej) |
| **Kalibracja Lean z niezerowym `zero_offset` i zgodność Generic vs Native** | **PASS** | `tests/test_lean_offset_unified.py` -> **25/25 PASS**. W eksportach 120 kl. na klatce 45: przy `zero_offset=0.0` oba backendy wyrenderowały **`+4.4°`**, natomiast przy aktywnym `zero_offset=12.0` (`layout_sha256=1ad3054adc...`) **oba backendy (Generic P400 i NVIDIA Native Pascal) wyrenderowały identyczny przechył i odczyt `-7.6°`** (`+4.4° - 12.0° = -7.6°`) |
| **Prawidłowy HUD i podgląd** | **PASS** | `preview_first.bgra` (`960x540`): Generic `green_dom=0.0003`, `mean_rgb=[123.3, 127.0, 120.5]`; NVIDIA Native `green_dom=0.0002`, `mean_rgb=[122.1, 127.0, 119.6]` (brak zielonego obrazu); wizualna inspekcja `preview_first.png` i `gui_grab` (`displayed_pixmap=[1112, 626]`, `fullscreen_opened=True`, `fullscreen_closed=True`) |
| **Orientacja, HLG, LIVE MUX, pełne dekodowanie** | **PASS** | `rotation=-180` poprawnie zachowany (obraz nieodwrócony), `hevc Main 10` `yuv420p10le` `pc/bt2020nc/arib-std-b67/bt2020`, audio `aac LC 48kHz 2ch` kopiowane w LIVE MUX bez wydzielania pliku audio; pełne `ffmpeg -v error -xerror -i export.mp4 -f null -` zwróciło `RC=0` dla wszystkich 4 eksportów |
| **Prawidłowe zamknięcie aplikacji** | **PASS** | Wszystkie uruchomienia zakończone `exit_code=0`, `[PREVIEW RESOURCE RELEASE] reason=app_shutdown worker_alive=0`, `[HUD TEMP] cleaned up ...`, **0** osieroconych procesów `ffmpeg*`/`ffprobe*`/`mpv*`/`SportCam*` |
| **Izolowana kopia layoutu i nadpisywanie przez projekt/harness** | **OBSERWACJA (zgłoszona)** | Obok `GX020079.MP4` nie ma pliku `.layout.json`. Wykryto jednak, że `tools/generic_d3d11_real_export.py` ustawia `ctrl.layout = normalize_layout(args.layout, ...)` **bez** ustawienia `ctrl._working_layout_active = True`, przez co w `project_mixin.py` (`_on_files_selected`) następuje ponowny odczyt `def_layout.json` (zresetowało to `zero_offset: 12.0 -> 0.0` w pierwszej parze przebiegów). Wskazanie `_startup_preset` w izolowanym pliku testowym na sam plik izolowany (`isolated_layout.json`, bez modyfikacji kodu produktu) wyeliminowało nadpisanie i pozwoliło potwierdzić aktywne `zero_offset=12.0` (`-7.6°`) na obu backendach. |

### 3.3 Ścieżki nieprzeznaczone dla tego stanowiska (`NOT TESTED`)
- NVIDIA Native AV1 (RTX) — `NOT TESTED` (Quadro P400 Pascal nie obsługuje AV1).
- Intel Native QSV / Generic QSV (Surface) — `NOT TESTED` (poza zakresem P10.53 dla stanowiska P400).
- AMD Native — `NOT TESTED` (brak GPU AMD na stanowisku).

---

## 4. Lista zbędnych katalogów w `C:\_DEV` (nieusunięte)

Zgodnie z ograniczeniami żadnego katalogu nie usunięto. Poniżej zestawienie katalogów `SportCamHUD*` w `C:\_DEV` z aktualnymi rozmiarami:

| Katalog | Rozmiar [MB] | Rozmiar [GB] | Status |
|---|---:|---:|---|
| `C:\_DEV\SportCamHUD-generic` | `2 522.7` | `2.46` | **Jedyny docelowy katalog aktywny (ZACHOWAĆ)** |
| `C:\_DEV\SportCamHUD-p10-40-clean` | `3 368.1` | `3.29` | Zbędny (stary checkout walidacyjny P10.40/P10.45) |
| `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1` | `1 632.8` | `1.59` | Zbędny (stary testowy RC1 GPU HUD) |
| `C:\_DEV\SportCamHUD-p10-39-clean` | `1 524.7` | `1.49` | Zbędny (stary checkout walidacyjny P10.39) |
| `C:\_DEV\SportCamHUD-p10-38-p400` | `1 268.5` | `1.24` | Zbędny (stary checkout walidacyjny P10.38) |
| `C:\_DEV\SportCamHUD-builds` | `820.8` | `0.80` | Historyczne artefakty buildów (do decyzji użytkownika) |
| `C:\_DEV\SportCamHUD-packages` | `661.9` | `0.65` | Historyczne paczki transferowe (do decyzji użytkownika) |

Łączny rozmiar zbędnych/historycznych katalogów (poza `SportCamHUD-generic`): **~9 276.8 MB (~9.06 GB)**.
