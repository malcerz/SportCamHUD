# SportCamHUD — P10.54O: aktualizacja stanowiska `DELLUCK` (P400) do 1.16.1

- **Data:** 2026-12-02
- **Stanowisko / host:** `DELLUCK` (Intel Core i5-12400, Windows 11 Build `10.0.26300` AMD64)
- **GPU:** **NVIDIA Quadro P400** (Pascal GP107, `2048 MiB` VRAM, sterownik `582.78` / `32.0.15.8278`, LUID `00000000:0000cfbc`) + Intel(R) UHD Graphics 730 (`32.0.101.7092`)
- **Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`
- **Gałąź kodu:** `main`
- **Commit przed aktualizacją:** `587548afa12b67e88f125ec51c75f70e6913ef18` (`587548a`)
- **Commit po fast-forward:** `86f926c079d140c8e32f1e266e6a8f9d57c0c175` (`86f926c`)
- **Środowisko Python:** `Python 3.14.7` (x64, zarówno systemowe `py -3.14`, jak i runtime EXE)
- **Status końcowy:** **PASS**

---

## 1. Zabezpieczenie danych użytkownika i aktualizacja repozytorium

1. Utworzono niezależną kopię zapasową poza drzewem repozytorium w `C:\_DEV\SportCamHUD_backups\p10_54o_20261202_0732` (93 pliki):
   - `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`);
   - `%LOCALAPPDATA%\SportCamHUD\session` (`active_layout.json`);
   - `%LOCALAPPDATA%\Programs\SportCamHUD` (`def_layout.json`, `presets\cycling_dashboard_v1..v10.json`, `.sfx_install.json`, `build_meta.json`);
   - `def_layout.json` i `presets\` z repozytorium, `HEAD.txt`, `git_status_all.txt`, `git_diff.patch`, `git_stash_list.txt`, kopie nieśledzonych plików roboczych spoza `Raporty/` oraz zawartość `runtime\nvidia\bin`.
   - Zapisano sumy SHA-256 15 plików użytkownika w `user_hashes_before.json`.
2. Wykonano `git fetch origin` oraz `git merge --ff-only origin/main`:
   - `587548a` → `86f926c079d140c8e32f1e266e6a8f9d57c0c175` (*Release SportCamHUD 1.16.1 with silent SFX and opt-in export logs*).
   - Bez użycia `git reset --hard` ani `git clean`, bez zmian kodu produktu.

---

## 2. Weryfikacja runtime (Python 3.14.7) i pobranie EXE 1.16.1

1. **`tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app`** w `Python 3.14.7` zakończyło się wynikiem **`provision: OK`** (28 wpisów `ok`; 2 opcjonalne, niedystrybuowane wpisy Intel `avdevice-63.dll` i `avfilter-12.dll` oznaczone jako `MISSING`).
2. Zweryfikowano hashe DLL NVIDIA:
   - Modern (`runtime/nvidia/bin/telem_nvenc_native.dll`): `406a4099020ae0b372133d8733446a16c6ce83c1e5fcfc53a29ad56d1a4ffe06` (`406a4099`) — **OK**.
   - Pascal (`runtime/nvidia/bin/telem_nvenc_p400.dll`): `6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda` (`6adff5fe`) — **OK**.
3. Potwierdzono natywny parser GPMF (`src.telemetry_native_gpmf.is_native_gpmf_available() == True`) oraz `py -3.14 -m src.ffmpeg.generic_d3d11 matrix` (`abi=2`, `libav=n9.0.1`, `ABI_OK`, automatyczny wybór `variant=pascal` dla `NVIDIA Quadro P400`, `hevc_nvenc` Main10 & SDR8 `ok=true`).
4. Pobrano opublikowany plik EXE 1.16.1 z taga `portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175` do `C:\_DEV\SportCamHUD-packages\1.16.1\SportCamHUD-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175-win64.exe`:
   - Rozmiar: `681 483 201` B
   - SHA-256: `4eea15eadec020d2db2c340a0e08b6c2b2f3c9734ad4aa05a2db3fc9b260cdf6` (**zgodny**).

---

## 3. Aktualizacja EXE (`1.15` → `1.16.1`), ustawienia użytkownika i brak okien konsoli

1. **Aktualizacja instalacji SFX** (`%LOCALAPPDATA%\Programs\SportCamHUD`, poprzednio `1.15-cab4a77-db2f3192aa65b574`):
   - `--sfx-extract-only --sfx-quiet`: `rc=0`, `files_written=7044`, `stale_files_removed=0`.
   - `.sfx_install.json`: `build_id="1.16.1-86f926c-99e7d185de62d382"`, `app_version="1.16.1"`, `source_commit="86f926c079d140c8e32f1e266e6a8f9d57c0c175"`.
   - `--sfx-verify`: `rc=0`, `manifest_files=7054`, `verified_ok=7054`, `verified_bytes=1769575238`, `sha256_vs_manifest=445`, `sha256_vs_extraction_record=6609`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]`.
   - `tools/runtime_dist_check.py ... --load-intel` (wykonany zarówno bundled Pythonem `python.exe -s -E`, jak i `py -3.14`): `ok=true`, `manifest_files_checked=25`, `problems=[]`, `intel_load.loaded=true`, `missing_exports=[]`.
2. **Zachowanie ustawień użytkownika:** porównanie SHA-256 po aktualizacji EXE oraz po zakończeniu wszystkich testów wykazało **`0` niezgodności** dla wszystkich 15 plików (`app_preferences.json`, `export_queue.json`, `active_layout.json`, `def_layout.json` w instalacji i repozytorium oraz `presets/cycling_dashboard_v1..v10.json`).
3. **Brak okien konsoli i cichy start EXE:**
   - Sonda uruchomiona bezpośrednio przez EXE 1.16.1 potwierdziła w `sfx_launcher.log` pominięcie ekstrakcji przy drugim starcie (`installed build matches (1.16.1-86f926c-99e7d185de62d382); extraction skipped`), **`0` bajtów** na zewnętrznym `stdout` i `stderr`, `SPORTCAMHUD_SFX_SILENT=1`, `GetConsoleWindow() == 0` w procesie głównym oraz w procesie potomnym `multiprocessing` (`spawn`, `mp_exitcode=0`), **`0`** widocznych okien `conhost.exe`, działający potok `ffprobe -version` (`rc=0`) i kod wyjścia **`0`**.
   - Pełny 60-klatkowy eksport 4K HLG uruchomiony bezpośrednio przez EXE 1.16.1 (przebieg 4 poniżej) również wykonał się z **`0` bajtów `stdout`/`stderr`**, `GetConsoleWindow() == 0`, **`0`** widocznych okien konsoli przez cały czas eksportu (łącznie z workerami i `ffmpeg.exe` LIVE MUX) oraz kodem wyjścia **`0`**.

---

## 4. Rzeczywiste eksporty 4K HLG (60 klatek, kanoniczny harness + runtime finalnego EXE)

Wszystkie próby wykonano na kanonicznym materiale **`D:\GoPro\Testy\TeleM\Video\GX020079.MP4`** (`3840×2160`, `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `30000/1001` FPS, `rotation=-180`, `aac LC 48kHz 2ch`) w trybie **GPMF-only** (`--fit=`, na P400 brak `GX020079.fit`), przy izolowanych katalogach użytkownika (`APPDATA`/`LOCALAPPDATA`) i izolowanej kopii `def_layout.json`, z wymuszeniem `src` i `runtime` wyłącznie z rozpakowanego EXE (`C:\Users\adminik\AppData\Local\Programs\SportCamHUD`), profilem `balanced` (Generic) / `P3` (NVIDIA Native), `40M` VBR, `rotation=auto`, podglądem GPU ON, z użyciem kanonicznego harnessu `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` (przebiegi 1–3) oraz bezpośrednio przez finalny plik EXE (przebieg 4).

| Próba | Sposób uruchomienia | Logowanie | Exit | Adapter / Backend / Enkoder | Fallback | Klatki / Pipeline FPS / Real FPS / Eff. FPS | Rozmiar / Bitrate / VBR / `avg_qp` | LIVE MUX AAC | Dekodowanie `ffmpeg -xerror` | Orientacja (`corr` 0° vs 180°) |
|---|---|---|---|---|---|---|---|---|---|---|
| **1. Generic 4K HLG** | `supervise.py` + EXE `python.exe -s -E` | **OFF** (`0` plików `.log`) | `0` | `NVIDIA Quadro P400` / `generic_d3d11` / `hevc_nvenc` | `none` | `60/60` / `28.51` / `12.54` / `8.65` | `12 107 552 B` / `48.38 Mbps` / `60/60` unikalnych rozmiarów / `—` | `93/93` pakietów zgodnych MD5 (`1.984s`) | `rc=0` | `-180°` (`0.9558` vs `0.1785`) |
| **2. Generic 4K HLG** | `supervise.py` + EXE `python.exe -s -E` | **ON** (`export.log`, `17 985 B`) | `0` | `NVIDIA Quadro P400` / `generic_d3d11` / `hevc_nvenc` | `none` | `60/60` / `28.35` / `13.73` / `9.08` | `12 107 552 B` / `48.38 Mbps` / `60/60` unikalnych rozmiarów / `—` | `93/93` pakietów zgodnych MD5 (`1.984s`) | `rc=0` | `-180°` (`0.9558` vs `0.1785`) |
| **3. NVIDIA Native Pascal 4K HLG** | `supervise.py` + EXE `python.exe -s -E` | **ON** (`export.log`) | `0` | `NVIDIA Quadro P400` / `nv` / `nv` (`telem_nvenc_p400.dll` `6adff5fe`) | `none` | `60/60` / `25.24` / `25.24` / `14.14` | `12 447 334 B` / `49.66 Mbps` / `60/60` unikalnych rozmiarów / `avg_qp=28.43` | `94/94` pakietów zgodnych MD5 (`2.005s`) | `rc=0` | `-180°` (`0.9574` vs `0.1780`) |
| **4. NVIDIA Native Pascal 4K HLG** | **Bezpośrednio finalny EXE 1.16.1** | **OFF** (`0` plików `.log`) | `0` | `NVIDIA Quadro P400` / `nv` / `nv` (`telem_nvenc_p400.dll` `6adff5fe`) | `none` | `60/60` / `25.35` / `25.35` / `15.35` | `12 447 334 B` / `49.66 Mbps` / `60/60` unikalnych rozmiarów / `avg_qp=28.43` | `94/94` pakietów zgodnych MD5 (`2.005s`) | `rc=0` | `-180°` (`0.9574` vs `0.1780`) |

### Szczegóły weryfikacji kryteriów

- **Prawidłowy obraz i HUD:** inspekcja wizualna zdekodowanych klatek 4K (`decoded_frame45.png`) dla Generic i NVIDIA Native Pascal potwierdziła poprawny, nieodwrócony obraz HLG bez zielonego zafarbu (`preview_first.bgra`: `green_dom=0.0151` dla Generic, `0.0197` dla NVIDIA Native) oraz kompletny HUD (mapa satelitarna Esri z trasą GPMF, czas/data, `EXP 1/491`, `ISO 100`, `GP 37.6 C`, `39 m`, prędkościomierz `16.1 KM/H`, pasek `DISTANCE`, kompas `262°`, wskaźnik przechyłu `+4.4°`).
- **Parametry HLG i VBR:** wszystkie 4 pliki mają `hevc Main 10`, `3840x2160`, `yuv420p10le`, `color_range=pc`, `color_space=bt2020nc`, `color_transfer=arib-std-b67`, `color_primaries=bt2020`, `30000/1001` FPS, `rotation=-180` oraz 60 różnych rozmiarów pakietów wideo.
- **LIVE MUX i brak plików pośrednich audio:** pakiety `aac LC 48000 Hz stereo` w kontenerach wynikowych są identyczne co do MD5 z oryginałem (`93/93` dla Generic, `94/94` dla NVIDIA Native); w katalogach testowych było **`0`** pośrednich plików audio (`.aac`, `.adts`, `.m4a`, `.wav`).
- **Statystyki eksportu i moc:** `export_stats.json` oraz logi wykazały poprawne rozróżnienie `pipeline_fps`, `real_export_fps`, `user_effective_fps`, `actual_adapter=NVIDIA Quadro P400`, `avg_qp=28.43` (Native) oraz `vram_mb=344.9` (Native). Quadro P400 ze sterownikiem `582.78` nie raportuje poboru mocy przez NVML (`nvidia-smi` zwraca `[N/A]`), a na stanowisku nie był uruchomiony demon mocy CPU (`Core Temp` / `HWiNFO`), dlatego aplikacja poprawnie zaraportowała `Moc: niedostępne` bez błędów i fałszywych estymacji.
- **Logowanie ON vs OFF:** przy `export_logging_enabled=false` nie powstał żaden plik `.log` obok MP4 ani w katalogu logów użytkownika; przy `export_logging_enabled=true` powstał kompletny plik `export.log` obok `export.mp4` z sekcjami środowiska, konfiguracji, trasy GPU/enkodera, wskaźników HUD, LIVE MUX i metryk wydajności.
- **Zamknięcie procesów:** po wszystkich przebiegach `Get-Process` potwierdził **`0`** aktywnych procesów `SportCam*`, `ffmpeg*`, `ffprobe*`, `mpv*`.

---

## 5. Ograniczenia i stan końcowy

- Nie zmieniano kodu źródłowego, nie przebudowywano DLL, nie budowano nowych pakietów ZIP/EXE, nie wykonywano benchmarków ani pełnego `pytest`.
- Sprzętowe ścieżki RTX Modern, AMD Native oraz Intel Native QSV nie były przedmiotem testu eksportu w tym zadaniu (`NOT TESTED` dla pełnego eksportu na tym stanowisku; kompletność runtime zweryfikowana manifestem i `runtime_dist_check.py`).
- Na czas testów wykorzystano `GX020079.MP4` w trybie GPMF-only (`--fit=`) z powodu braku `GX020079.fit` na dysku stanowiska `DELLUCK`.
- W trakcie sprawdzania podglądu GUI (`--grab-gui-at 30`) dla NVIDIA Native pierwszy capture etykiety wykonał się przed pierwszym 2 Hz zrzutem podglądu (`fullscreen_pending=12`), po czym otwarcie podglądu pełnoekranowego poprawnie zapisało obraz `800×450` z `preview_stats` `5/5`.
