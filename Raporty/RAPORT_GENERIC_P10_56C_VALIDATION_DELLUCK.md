# SportCamHUD — P10.56C: walidacja wydania 1.17 PL/EN (`DELLUCK`)

- **Data:** 2026-12-03
- **Stanowisko / host:** `DELLUCK` (`12th Gen Intel(R) Core(TM) i5-12400`, 12 wątków, Windows 11 Build `26300`, `31.7 GB` RAM)
- **GPU:** **NVIDIA Quadro P400** (Pascal GP107, sterownik `32.0.15.8278`) + Intel(R) UHD Graphics 730 (sterownik `32.0.101.7092`)
- **Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`
- **Gałąź kodu:** `main` (`86f926c` → fast-forward `276efeb7ab977331f7fb82e70e98634adf1860e2`, zawiera minimalny commit `018ad998c17db849d8d11f334977e76f39c53ac2`)
- **Środowisko Python:** `Python 3.14.7` (systemowy `py -3.14` oraz runtime SFX EXE `1.17`)
- **Status końcowy:** **PARTIAL** *(ręczny test kliknięcia myszą zablokowany przez zablokowaną sesję Windows — nie zgłoszony jako PASS; wszystkie pozostałe punkty aktualizacji, lokalizacji PL/EN w EXE 1.17 oraz oba 60-klatkowe eksporty 4K HLG — **PASS**)*

---

## 1. Zabezpieczenie danych użytkownika, aktualizacja repozytorium i EXE 1.17

1. **Kopia zapasowa przed aktualizacją:** `C:\_DEV\SportCamHUD_backups\p10_56c_20261203_120541` (`94` pliki):
   - `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`);
   - `%LOCALAPPDATA%\SportCamHUD\session` (`active_layout.json`);
   - `%LOCALAPPDATA%\Programs\SportCamHUD` (`def_layout.json`, `presets\cycling_dashboard_v1..v10.json`, `.sfx_install.json`, `build_meta.json`);
   - stan repozytorium (`HEAD.txt`, `git_status_all.txt`, `git_diff.patch`, `git_stash_list.txt`, nieśledzone pliki robocze spoza `Raporty/`, `def_layout.json`, `presets\`, `runtime\nvidia\bin`);
   - `user_hashes_before.json` z sumami SHA-256 `15` plików użytkownika.
2. **Aktualizacja `main`:** wykonano `git fetch origin` i `git merge --ff-only origin/main` (`86f926c` → `276efeb7ab977331f7fb82e70e98634adf1860e2`), bez `git reset --hard`, bez `git clean` i bez zmian kodu.
3. **Weryfikacja runtime (`Python 3.14.7`):**
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (opcjonalne `runtime/intel/bin/avdevice-63.dll` i `avfilter-12.dll` oznaczone jako `MISSING`).
   - `src.telemetry_native_gpmf.is_native_gpmf_available() == True`.
   - `py -3.14 -m src.ffmpeg.generic_d3d11 matrix` → `abi=2`, `libav=n9.0.1`, `ABI_OK`, automatyczny wybór `variant=pascal` dla `NVIDIA Quadro P400`.
   - Hash DLL NVIDIA: `telem_nvenc_native.dll` (`406a4099...`), `telem_nvenc_p400.dll` (`6adff5fe...`).
4. **Pobranie i instalacja EXE 1.17:**
   - Plik: `C:\_DEV\SportCamHUD-packages\1.17\SportCamHUD-1.17-win64.exe` (`681 545 716 B`).
   - SHA-256: `ea8d771a1f7bd713a3d479abec4ab06aa3568183e3cdf5e2f4e58d6c4ec96281` (**zgodny**).
   - `--sfx-extract-only --sfx-quiet` → `rc=0`, `files_written=7048`, `stale_files_removed=0`, `.sfx_install.json`: `build_id="1.17-018ad99-164d38e6b65faec2"`, `app_version="1.17"`, `source_commit="018ad998c17db849d8d11f334977e76f39c53ac2"`.
   - `--sfx-verify` → `rc=0`, `manifest_files=7058`, `verified_ok=7058`, `verified_bytes=1769749372`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]`.
   - `tools/runtime_dist_check.py %LOCALAPPDATA%\Programs\SportCamHUD --load-intel` (uruchomione zarówno `python.exe -s -E` z instalacji SFX, jak i `py -3.14`) → `ok=true`, `manifest_files_checked=25`, `problems=[]`, `intel_load.loaded=true`.
5. **Zachowanie danych użytkownika:** po instalacji SFX niezgodności SHA-256 wyniosły `0 / 15`. Podczas nieizolowanej sondy startu EXE 1.17 aplikacja dopisała pola `_resolved_source` / `_source_fallback` do `def_layout.json` w katalogu instalacji — po testach przywrócono kopię z backupu i końcowe porównanie SHA-256 potwierdziło `0 / 15` niezgodności.

---

## 2. Walidacja lokalizacji PL/EN na rzeczywistym EXE 1.17

| Kryterium | Status | Obserwacja |
|---|---|---|
| **Stan sesji Windows / ręczne kliknięcie myszą w Ustawieniach** | **BLOCKED / NOT TESTED** | Mimo `query session` = `console / Active` i `WTSQuerySessionInformation` `SessionFlags=1`, obecny był `LockApp` (PID `32432`, sesja `1`), a wejście desktopowe było zablokowane: `GetForegroundWindow() == 0`, `SetCursorPos() == False`, `CopyFromScreen()` zwracało `ERROR_INVALID_HANDLE`, a `PostMessage` / UIA `Invoke` na liście rozwijanej `QComboBox` nie zmieniało wyboru `Polski` → `English`. Test ręcznego kliknięcia nie jest zgłaszany jako PASS. |
| **Polski interfejs (niezmodyfikowane EXE 1.17)** | **PASS** | Okno `SportCamHUD v1.17 — 018ad99`, zakładki `Wczytywanie`, `Projekt`, `Eksport`, `Ustawienia`; zrzuty `PrintWindow` dla `Wczytywanie` i `Ustawienia` bez błędów. |
| **Angielski interfejs (niezmodyfikowane EXE 1.17)** | **PASS** | Okno `SportCamHUD v1.17 — 018ad99`, zakładki `Load`, `Project`, `Export`, `Settings`; przełączanie UIA `SelectionItemPattern` + zrzuty `PrintWindow` dla `Load`, `Export`, `Settings`. |
| **Zapis ustawień, restart, wszystkie 4 zakładki EN i powrót do PL (runtime EXE 1.17, izolowany profil)** | **PASS** | `SettingsTab.cmb_lang` → `btn_save_settings.click()` zapisał `"ui_language": "English"`, wyświetlił dialog restartu (`"Uruchom ponownie SportCamHUD, aby zmienić język interfejsu."`); po restarcie załadowano `GX020079.MP4` i przechwycono wszystkie 4 zakładki (`Load`, `Project`, `Export`, `Settings`); przełączenie na `Polski` i zapis wyświetliło `"Restart SportCamHUD to apply the language change."`, a trzecie uruchomienie wystartowało po polsku (`Wczytywanie`, `Projekt`, `Eksport`, `Ustawienia`). |
| **Zachowanie własnych nazw wskaźników** | **PASS** | Własne etykiety z układu użytkownika (`alt_text="Wys"`, `exposure_text="Exp"`, `fit_K1_text="K1"`, `fit_K2_text="K2"`, `fit_gopro_battery_text="Bat"`, `fit_temperature_text="T"`, `lean_indicator="PRZECHYŁ"`, `temp_text="GP"`, `time_display="Czas"`, `compass="COMPASS"`) pozostały identyczne w sesji PL i EN. |
| **Brak obciętych napisów** | **PASS** | Audyt geometryczny kontrolek (`QTabBar`, `QPushButton`, `QCheckBox`, `QRadioButton`, `QToolButton`, `QLabel`) na wszystkich 4 zakładkach przy `1600×1000` w PL i EN wykazał `0` kolizji (`truncation_issues=[]`); potwierdzone wizualnie na zrzutach PNG. |
| **Brak okien konsoli i `stdout`/`stderr`** | **PASS** | Wszystkie uruchomienia EXE 1.17 zakończyły się z `0 B` na `stdout` i `0 B` na `stderr`, `GetConsoleWindow() == 0` oraz `0` widocznych okien konsoli (podproces `python.exe` uruchomiony z `CREATE_NO_WINDOW` ma wyłącznie bezokienkowy `conhost.exe 0x4` z `0` okien). |

---

## 3. Eksporty 60 klatek 4K HLG (kanoniczny harness + runtime EXE 1.17)

Materiał źródłowy: `D:\GoPro\Testy\TeleM\Video\GX020079.MP4` (`3840×2160`, `hevc Main 10`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, `30000/1001` FPS, `rotation=-180`, `aac LC 48000 Hz 2ch`, tryb GPMF-only `--fit=`).

| Próba | Język / Logowanie | Exit | Adapter / Backend / Enkoder / Fallback | Klatki / Pipeline FPS / Real FPS / Eff. FPS | Rozmiar / Bitrate / VBR / `avg_qp` | LIVE MUX AAC / Pliki pośrednie | Dekodowanie `-xerror` / Orientacja (`0°` vs `180°`) | Podgląd GPU |
|---|---|---|---|---|---|---|---|---|
| **1. Generic D3D11 (`balanced`, `40M`)** | `Polski` / **ON** (`export.log`, `17 822 B`) | `0` | `NVIDIA Quadro P400` / `generic_d3d11` / `hevc_nvenc` / `none` | `60/60` / `25.22` / `10.00` / `7.29` | `12 107 552 B` / `48.38 Mbps` / `60/60` unikalnych (`147 557..1 030 607 B`) / `—` | `93/93` MD5 OK / `0` plików | `rc=0` / `-180°` (`0.9588` vs `0.1196`) | `960×540`, `green_dom=0.0202`, `4/4`, fullscreen `1920×1080` |
| **2. NVIDIA Native Pascal (`P3`, `40M`)** | `English` / **OFF** (`0` plików `.log`) | `0` | `NVIDIA Quadro P400` / `nv` (`telem_nvenc_p400.dll`) / `nv` / `none` | `60/60` / `22.97` / `22.97` / `13.24` | `12 447 334 B` / `49.66 Mbps` / `60/60` unikalnych (`162 721..977 057 B`) / `28.43` | `94/94` MD5 OK / `0` plików | `rc=0` / `-180°` (`0.9590` vs `0.1181`) | `960×540`, `green_dom=0.0247`, `4/4`, fullscreen `1920×1080` |

### Uwagi i obserwacje

- **Obraz i HUD:** zdekodowane klatki `decoded_frame45.png` w obu eksportach potwierdziły prawidłowy obraz 4K HLG bez odwrócenia i bez zielonego zafarbu oraz kompletny HUD (mapa Esri z trasą, data/czas z własnymi etykietami `CZAS`, `EXP 1/491`, `ISO 100`, `GP 37.6 C`, `39 M`, prędkościomierz `16.1 KM/H`, `DISTANCE`, kompas `262°`, przechył `+4.4°`).
- **Statystyki i moc:** w obu przebiegach raportowana jest rzeczywista nazwa adaptera `NVIDIA Quadro P400`. Ze względu na brak wsparcia poboru mocy NVML na Quadro P400 oraz brak uruchomionego demona mocy CPU (`Core Temp`/`HWiNFO`), GUI poprawnie prezentuje `Moc: niedostępne` / `Power: unavailable`.
- **Ograniczenia:** nie modyfikowano kodu, nie przebudowywano DLL/PYD, nie budowano nowego EXE/ZIP, nie wykonywano benchmarków ani pełnego `pytest`. Po zakończeniu `Get-Process` potwierdził `0` aktywnych procesów `SportCam*`, `ffmpeg*`, `ffprobe*`, `mpv*`.
