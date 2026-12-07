# SportCamHUD — P10.58F: walidacja Insta360 Ace Pro na Intel

Data: 2026-12-07 · Repozytorium: `<repo>\`, gałąź `main` · Wejście: `8b5f2e2` → fast-forward: `f3d98c8` (P10.58E) · Python 3.14.8

**STATUS: PARTIAL / FAIL dla Intel Native (brak wsparcia SDR w Intel Native oraz dwie znalezione usterki ścieżek Intel); PASS dla telemetrii Insta360 Ace Pro, SmartSync IMU, cache, eksportu Generic D3D11 (HEVC SDR 8-bit) i stabilności kolejki.** Kod źródłowy, parser Insta360 i DLL/PYD pozostawione **bez zmian** (zgodnie z instrukcją: ustalono przyczyny usterek i opisano je poniżej).

> Raport zanonimizowany pod kątem prywatności: bez współrzędnych GPS, danych trasy FIT, numeru seryjnego kamery i zrzutów wideo.

## 1. Stan wejściowy i przygotowanie

- Weryfikacja warunku startowego: pierwszym sprawdzeniem wykryto brak P10.58E2 na `origin/main` (`a808baa`); po sygnale od użytkownika wykonano ponowne `git fetch origin`, potwierdzając publikację `f3d98c8` (*P10.58E: NVIDIA Native map position for v1 (centre-anchored) layouts*).
- Aktualizacja gałęzi `main` przez fast-forward: `git merge --ff-only origin/main` (`8b5f2e2..f3d98c8`), bez `reset --hard` i bez `git clean`. Wcześniejsze nieśledzone artefakty w `Raporty/` pozostały nietknięte.
- Niezależny backup przed zmianami: `<katalog backupu>` — `def_layout.json` (odczyt JSON zweryfikowany), `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`), `%LOCALAPPDATA%\SportCamHUD\{session,logs}`, `runtime\runtime_manifest.json`, stan Git (`HEAD`, `status`, `diff`) oraz kopie DLL/PYD sprzed synchronizacji.
- Sprzęt testowy: **Intel(R) Iris(R) Xe Graphics** (sterownik `32.0.101.7085`, `vendor_id=0x8086`, `device_id=0x46a8`, `LUID=00000000:0000c9fa`), jedna aktywna karta GPU.
  - Sonda możliwości enkoderów QSV (`ffmpeg.exe`): `H264_8BIT=True`, `HEVC_8BIT=True`, `HEVC_10BIT=True`, `AV1_AVAILABLE=False` (*Current codec type/profile is unsupported* — Iris Xe nie ma sprzętowego kodera AV1).

### 1.1 Synchronizacja runtime według manifestu

| Składnik | Przed | Po | Uwagi |
|---|---|---|---|
| `runtime/common/*` (`ffmpeg`, `ffprobe`, `telemetry_parser.cp314-win_amd64.pyd`, `telem_gpmf_native.pyd`) | zgodne | zgodne | `ok` |
| `runtime/intel/bin/telem_intel_native.dll` | `fcf2e445` | `fcf2e445` | zgodna |
| `runtime/generic/bin/telem_d3d11_generic.dll` + `telem_trackup_rotate.dll` + FFmpeg 9.0.1 | `12b048fe` / `8b2e9790` | `12b048fe` / `8b2e9790` | zgodne |
| `runtime/amd/bin/telem_amd_native.dll` | `87ecec85` (niezgodna) | **`b3004eec`** | przeniesiona z backupem, pobrana z wydania `amd-native-c4abd57f76a3` |
| `runtime/nvidia/bin/telem_nvenc_native.dll`, `telem_nvenc_p400.dll` | niezgodne | **`c7ca0ec8`** / **`82a5f0a4`** | zaktualizowane z wydań wg manifestu |
| `libmpv-2.dll`, `wzor/rower_ico.png` | zgodne | zgodne | `ok` |

`python tools\provision_runtime.py --vendors common,amd,intel,nvidia,generic,app` oraz `--check` → **`provision: OK`** (opcjonalne `libwinpthread-1.dll`, `avdevice-63.dll`, `avfilter-12.dll` oznaczone w manifeście jako `required: false`). Nie przebudowywano żadnej DLL ani PYD.

## 2. Materiał testowy

- Dostęp bezpośredni przez sieć lokalną (`<udział sieciowy LAN>`) — bez kopiowania i bez remuksowania źródła.
- Oryginalny MP4 Insta360 Ace Pro oraz odpowiadający mu plik aktywności FIT z testów P10.58C–E.
- `ffprobe` źródła: HEVC `Main` 8-bit `yuvj420p` (`pc`), `bt709/bt709/bt709`, `3840×2160`, `30000/1001` (`29,97` FPS), `44 201` klatek, `rotation=-180`, `1474,84 s`, `bit_rate=104,76 Mb/s`, audio AAC LC `48 kHz` stereo (`189 kb/s`).

## 3. Narzędzia i izolacja

- Izolacja danych użytkownika: `tools/user_data_isolation.py` (`APPDATA`/`LOCALAPPDATA` przekierowane poza profil użytkownika; `def_layout.json` użytkownika skopiowany do katalogu tymczasowego jako layout testowy v2 bez modyfikacji oryginału).
- Telemetria i cache: skrypt sondy w katalogu roboczym (`QT_QPA_PLATFORM=offscreen`, `AppController`, `MainWindow`, `mp4_inspector.inspect_mp4`).
- Kanoniczny harness eksportu: `tools/generic_d3d11_real_export.py` (wywołany z zewnątrz przez cienki wrapper ustawiający izolację danych i zapisujący przechwyconą klatkę podglądu `intel_tap`, bez zmian w kodzie repozytorium).
- Kolejka GUI: `ExportQueue` + `AppController` + `MainWindow` z jawnym startem `q.start()` i preloadem `load_generic_dll()` przed `PySide6` (identycznie jak `SportCamHUD.py:44`).
- Weryfikacja MP4: `ffprobe`, pełne dekodowanie `ffmpeg -v error -xerror -f null -`, analiza pakietów PTS/DTS, `trace_headers` (HEVC slice QP / `cu_qp_delta`), korelacja audio w pamięci (`pipe:1`, bez plików pośrednich), MAE luminancji obrazu wyświetlanego (autorotacja FFmpeg) 0° vs 180°, wyrównanie klatek `-2..+2`, poziomy kodów Y/U/V bez konwersji zakresu oraz porównanie zrzutów podglądu GPU.

## 4. Telemetria Insta360 Ace Pro

| Kontrola | Wynik obserwowany | Status |
|---|---|---|
| Rozpoznanie | `source=insta360`, `camera_make=Insta360`, `camera_model=Ace Pro`, `camera_model_source=Insta360 trailer` | **PASS** |
| Model, firmware, data/czas | `Insta360 Ace Pro`, `firmware=v1.0.80_build1`, `creation_time=2026-12-04 14:44:27` UTC (`2026-12-04 15:44:27` `UTC+1`) | **PASS** |
| EXP i ISO | `n_exposure=44 236` (np. kl. 0: `1/50`, kl. 60/119: `1/33`); `n_iso=44 201` (kl. 0/60/119: `981` / `1139` / `1207`) | **PASS** |
| Lean (IMU) | `gyro=295 244`, `accel=295 244`, `quaternion=73 811` (`insta360_display_body_to_world_z_up`), `[HUD PREP LEAN] frames=44201`; HUD w kl. 0/60/119: `-15,6°` / `-14,9°` / `-14,7°` | **PASS** |
| SmartSync IMU | **`+8,415 s`**, `status=OK`, `confidence=1.0` (`high`), 52 zdarzenia, korelacja `0,73`, jednoznaczność `×6,32`, `yaw_sign=-1`, czas `492,1 ms` | **PASS** |
| Priorytet FIT | `[MAP GPS SOURCE] selected=fit` (1573 ważne punkty vs `gpmf=0`); `[HUD COMPASS REFERENCE] source=fit_course` | **PASS** |
| Odczyt z cache | 1. wczytanie: `cache=MISS` (`7,26 s`, zapis `insta360_imu.npz`); kolejne: `cache=HIT` (`735–921 ms`) + `[TelemetrySync] restored offset=+8.415s method=smartsync_imu` | **PASS** |
| Zgodność podglądu i eksportu | Generic D3D11: `MAE=1,564` (0° vs 49,444 180°) → **PASS**; Intel FFmpeg QSV (`hevc_sdr`): brak podglądu → **FAIL**; Intel Native (`hevc`): `MAE=20,397` (złe mapowanie HLG na treści SDR) → **FAIL** | **PARTIAL** |

## 5. Eksporty (120 klatek, VBR 40 Mb/s, aktywny HUD, podgląd GPU włączony)

Layout testowy: kopia `def_layout.json` (geometria mapy v2 `map_anchor=topleft`, `x=1.15`, `y=14.58`, `size=15.0`, włączone m.in. `track_map`, `lean_indicator`, `exposure_text`, `iso_text`, `speed_text`, `time_display`, `compass`, wykresy HR/kadencji). Synchronizacja `+8,415 s` przywrócona przed każdym eksportem.

### 5.1 Zbiorcze wyniki

| # | Konfiguracja żądana | Kod | Klatki | Rzeczywisty backend / enkoder / adapter / fallback | Kodek / profil / `pix_fmt` | Zakres / prim / trc / space | Rotacja w kontenerze | MAE wyśw. vs źródło (0° / 180°) | MAE vs Generic | Mediana ΔY/ΔU/ΔV (kl. 60) | Audio LIVE MUX | Ocena |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Generic D3D11 — HEVC SDR 8-bit | 0 | 120/120 | `generic_d3d11` / `hevc_qsv` / Intel Iris Xe / `none` | HEVC `Main` 8-bit `yuvj420p` | **`pc`** / `bt709` ×3 | tag `-180` | **5,424** / 51,304 | — (ref.) | **0,0 / 0,0 / 0,0** | 187 pak., lag `0,0 ms`, `r=1,000` | **PASS** |
| 2 | Intel Native — HEVC SDR 8-bit (`hevc_sdr`) | 0 | 120/120 | `intel` / `hevc_qsv` (FFmpeg fallback) / Intel Iris Xe / **`HEVC 8-bit SDR uses FFmpeg QSV...`** | HEVC `Main` 8-bit `yuvj420p` | `pc` / `bt709` ×3 | **brak** (`null`) | **50,827** / **4,536** (**odwrócony**) | 48,070 (luma) | +2,0 / −1,0 / 0,0 | 186 pak., lag `0,0 ms`, `r=1,000` | **FAIL** |
| 3 | Intel Native — HEVC Main10 SDR (`hevc`) | 0 | 120/120 | `intel` / `intel` (`INTEL_NATIVE_ENTERED=YES`) / Intel Iris Xe / `none` | HEVC **`Main 10`** `yuv420p10le` | `pc` / **`bt2020` / `arib-std-b67` / `bt2020nc`** (HLG) | tag `-180` | **6,252** / 51,667 | 2,820 (luma), 2,733 (RGB) | −0,255 / −0,387 / −0,378 | 187 pak., lag `0,0 ms`, `r=1,000` | **NOT SUPPORTED / FAIL** |

Wspólne dla wszystkich 3 eksportów: pełne dekodowanie `ffmpeg -v error -xerror` bez błędów (`rc=0`), DTS ściśle monotoniczne, PTS unikalne, `PTS >= DTS`, stały krok PTS `1001` (baza `30000`), czas startu wideo i audio `0.000 s`, czas wideo `4.004 s`, czas audio `3.968–3.989 s`, brak plików pośrednich audio (LIVE MUX zachowany), wyrównanie klatek z offsetem `0` (minimum MAE dla `0` w `-2..+2`), `render_worker_alive_at_end=False`, `GUI closeEvent complete`.

### 5.2 Szczegółowa weryfikacja pozycji z sekcji 4

- **Rzeczywisty backend i enkoder**:
  1. Generic D3D11 (`exp1`): `telem_d3d11_generic.dll`, `decoder=D3D11VA`, `encoder=hevc_qsv`, `fallback_reason=none`.
  2. Intel `hevc_sdr` (`exp2`): **nie wszedł do Intel Native** (`[INTEL_NATIVE_FALLBACK_REASON] HEVC 8-bit SDR uses FFmpeg QSV; native VP currently outputs HEVC Main10`). Zgodnie z wymogiem nie uznano tego za test Intel Native.
  3. Intel `hevc` (`exp3`): wszedł do `telem_intel_native.dll` (`[INTEL_NATIVE_ENTERED] entered=YES`, `D3D11VA`, `zero_copy`), lecz ta ścieżka obsługuje wyłącznie **HLG BT.2020** (nie Main10 SDR).
- **Orientacja obrazu i HUD**:
  - `exp1` (Generic): wideo obrócone prawidłowo tagiem `-180` (`displaymatrix` zweryfikowana), HUD prosto (`EXP 1/33`, `ISO 1139`, `Lean -14.9°`), położenie mapy w lewym górnym rogu zgodne z podglądem.
  - `exp2` (Intel `hevc_sdr` FFmpeg QSV fallback): **USTERKA — wideo odwrócone do góry nogami o 180° (`mae_0deg=50,827`, `mae_180deg=4,536`), podczas gdy HUD jest prosto**.
  - `exp3` (Intel Native `hevc`): wideo i HUD prawidłowo zorientowane (`display_rotation:v:0 180`, `mae_0deg=6,252`).
- **Full Range BT.709 i rzeczywista głębia bitowa**:
  - `exp1`: `yuvj420p` (`Main`, 8-bit), `color_range=pc`, `bt709/bt709/bt709`, `Y=0..255`, `median_dY/U/V = 0,0/0,0/0,0`.
  - `exp3`: **brak trybu Main10 SDR** — `Main 10` (`yuv420p10le`, 10-bit) z surowymi wartościami kodów SDR (`median_dY=-0,255`), ale wymuszonymi tagami **HDR HLG (`bt2020 / arib-std-b67 / bt2020nc`)** i `hdr=YES`.
- **EXP, ISO, Lean i mapa (klatki 0 / 60 / 119 w `exp1` i `exp3`)**:
  - kl. 0 (`15:44:27`, czas akt. `02:44`): `EXP 1/50`, `ISO 981`, `Lean -15,6°`
  - kl. 60 (`15:44:29`, czas akt. `02:46`): `EXP 1/33`, `ISO 1139`, `Lean -14,9°`
  - kl. 119 (`15:44:30`, czas akt. `02:48`): `EXP 1/33`, `ISO 1207`, `Lean -14,7°`
  - Mapa satelitarna umieszczona w lewym górnym rogu zgodnie z layoutem v2 (`def_layout.json`); w `exp1` i `exp3` identyczna pozycja i zawartość.
- **VBR i QP**:
  - Wszystkie 3 eksporty użyły `VBR` (`target=40000 kbps`, `max=50000 kbps`, `buffer=10000 KB` w Intel / `80000 kbit` w Generic, `TargetUsage=4 BALANCED`, `is_cqp=False`).
  - Rzeczywiste bitrate wideo: `42,57 Mb/s` (`exp1`), `41,31 Mb/s` (`exp2`), `42,61 Mb/s` (`exp3`); zmienność rozmiarów pakietów `pkt_size_cv` = `0,4857` / `0,6964` / `0,4065`.
  - `trace_headers` HEVC: we wszystkich 3 plikach (120/120 plastrów) PPS ustawia `init_qp_minus26 = 0` (`base QP = 26`), **`cu_qp_delta_enabled_flag = 1`**, `diff_cu_qp_delta_depth = 3` oraz `slice_qp_delta = 0` — na Intel Iris Xe QSV/oneVPL VBR steruje kwantyzacją per CU (`cu_qp_delta`), a nie zmianą `slice_qp_delta`.
- **Podgląd GPU vs eksport**:
  - `exp1` (Generic D3D11): `preview_first.bgra` (960×540) vs kl. 0 eksportu → `MAE RGB 0° = 1,564` (vs `49,444` dla 180°). Pełna zgodność treści, kolorów i orientacji.
  - `exp2` (`hevc_sdr` fallback): `preview_parity = null` — ścieżka fallback FFmpeg QSV nie dostarczyła ramek do `_intel_preview_tap`.
  - `exp3` (Intel Native `hevc`): `preview_intel_first.bgra` (960×540) vs kl. 0 → `MAE RGB 0° = 20,397` (obraz podglądu wyraźnie ciemniejszy/przesycony przez konwersję HLG→sRGB na treści SDR).
- **Pomiary mocy** (`Intel Level Zero Package (SoC/RAPL)` bez uprawnień admina; `CPU Package Power` niedostępne — brak działającego Core Temp / HWiNFO / LHM / OHM):
  - `exp1` (Generic D3D11): śr. `15,06 W`, maks. `17,20 W`, energia `0,0700 Wh` (`33` próbki); `real_export_fps=9,11`, `pipeline_fps=19,68`, `user_effective_fps=6,80`.
  - `exp2` (Intel `hevc_sdr` fallback): śr. `15,02 W`, maks. `17,75 W`, energia `0,0655 Wh` (`31` próbek); `real_export_fps=8,27`, `pipeline_fps=15,88`, `user_effective_fps=7,47`.
  - `exp3` (Intel Native `hevc`): śr. `14,95 W`, maks. `17,33 W`, energia `0,0483 Wh` (`23` próbki); `real_export_fps=14,02`, `user_effective_fps=11,84`.

## 6. Analiza przyczyn znalezionych usterek (bez zmian w kodzie)

### 6.1 Usterka 1: Intel Native nie obsługuje HEVC SDR 8-bit, a fallback FFmpeg QSV (`hevc_sdr`) odwraca wideo o 180° i nie ma podglądu
1. **Brak natywnego HEVC SDR 8-bit**: `src/ffmpeg/streaming.py:1605` kieruje `codec == "hevc_sdr"` poza `telem_intel_native.dll` do ścieżki FFmpeg QSV (`INTEL_FFMPEG_FALLBACK_ENTERED`).
2. **Odwrócone wideo w fallbacku FFmpeg QSV**:
   - `src/ffmpeg/streaming.py:2074` i `src/ffmpeg/intel_backend.py:875-877` uruchamiają FFmpeg z `-hwaccel qsv -hwaccel_output_format qsv` (dla 8-bit `nv12`).
   - Jednocześnie `src/ffmpeg/streaming.py:2125` wyłącza `-noautorotate` dla `encoder == "intel"` (`and encoder != "intel"`), a `src/ffmpeg/command_builder.py:846-852` po `hwdownload,format=nv12` nie nakłada `vflip,hflip` (zakładając z ETAP 5D, że `autorotate` FFmpeg obrócił już strumień wejściowy), zaś `command_builder.py:1222` wpisuje `-metadata:s:v:0 rotate=0`.
   - FFmpeg przy dekodowaniu na powierzchnie sprzętowe QSV (`-hwaccel_output_format qsv`) **nie wykonuje software'owego `autorotate` z `displaymatrix`**, a `hwdownload` + `-map_metadata -1 -metadata:s:v:0 rotate=0` gubią informację o obrocie z kontenera. W efekcie piksele wideo pozostają odwrócone o 180°, podczas gdy HUD jest rysowany prosto.
3. **Brak podglądu GPU w fallbacku**: ścieżka FFmpeg QSV (`command_builder.py` / `streaming.py`) nie zasila `_intel_preview_tap` w trybie fallback `hevc_sdr`.

### 6.2 Usterka 2: Intel Native (`hevc`) nie obsługuje HEVC Main10 SDR — błędnie taguje źródło SDR jako HDR HLG BT.2020 i przekłamuje podgląd
1. `telem_intel_native.c:1113,1172-1178` oraz `src/ffmpeg/intel_native_exporter.py:7510-7539` dla `codec="hevc"` na sztywno konfigurują D3D11 Video Processor na `DXGI_COLOR_SPACE_YCBCR_STUDIO_GHLG_TOPLEFT_P2020 (18)` oraz tagują kontener jako `bt2020 / arib-std-b67 / bt2020nc`. Brak wariantu Main10 SDR BT.709.
2. W przeciwieństwie do Generic D3D11 (`resolve_generic_color` w `generic_d3d11_exporter.py`) lub NVIDIA Native (`plan_nvidia_native_color`), ścieżka Intel Native nie blokuje źródła 8-bit SDR BT.709 przed eksportem `hevc` (HLG), mimo że wcześniej zalogowano `[HDR] source color kind=sdr error=-`.
3. W rezultacie surowe wartości SDR BT.709 przechodzą przez potok P010 i trafiają do MP4 oznaczonego jako HDR HLG BT.2020, a `intel_preview_p010_to_bgra` (`telem_intel_native.c:1416-1450`) nakłada na nie krzywą HLG→sRGB + macierz BT.2020→BT.709, dając przekłamany podgląd (`MAE=20,397`).

## 7. Kolejka (2 krótkie eksporty po 60 klatek: Generic i Intel Native)

| Zadanie | Status | Próba | Backend / enkoder / adapter | Wynik `ffprobe` |
|---|---|---|---|---|
| 1. Generic D3D11 (`generic`) | `done` | `attempt=1` | `generic_d3d11` / `hevc_qsv` / Intel Iris Xe | `hevc Main yuvj420p`, `60/60`, `2,002 s`, `pc/bt709/bt709/bt709`, `rot=-180`, AAC `93` pak. |
| 2. Intel Native (`intel`, `hevc`) | `done` | `attempt=1` | `intel` / `intel` / Intel Iris Xe | `hevc Main 10 yuv420p10le`, `60/60`, `2,002 s`, `pc/bt2020/arib-std-b67/bt2020nc`, `rot=-180`, AAC `93` pak. |

- „Dodaj do kolejki” nie uruchomiło eksportu (`statuses_after_add=['queued', 'queued']`).
- Jawny start (`q.start()`) wykonał zadania ściśle sekwencyjnie (`render_requested` i `notify_started` dokładnie 1× na zadanie; `SLOT RELEASED` po zadaniu 1 przed startem zadania 2) → **`Kolejka: 2 zadań, 2 ukończone`**.
- Brak podwójnych uruchomień, brak okien błędów (`dialogs=[]`), brak błędów `busy`/`zajęty`.
- Po zakończeniu kolejki i 5 s oczekiwania: `_preparing_state.state='HUD_READY'`, `active=False`, `preparing_timer_active=False`, `overlay_visible=False`, `hud_load_pending=False`, `render_worker_alive_at_end=False` → **brak zawieszonej nakładki HUD**.
- *Uwaga techniczna*: w pierwszym uruchomieniu testu kolejki (przed dodaniem prelo­adu `load_generic_dll()` przed `PySide6`) zaobserwowano, że import `PySide6` przed `load_generic_dll()` ładuje `PySide6\avcodec-63.dll` i powoduje błąd `RUNTIME_SEPARATION` dla `generic`. Sam launcher `SportCamHUD.py:44` i `tools/generic_d3d11_real_export.py:27` mają ten preload, natomiast narzędzie `tools/queue_restart_harness.py` go nie zawierało — warto o tym pamiętać przy testach `generic` w kolejce.

## 8. Ograniczenia, stan końcowy plików i sprzątanie

- Nie zmieniano żadnych plików w `<repo>\`, nie przebudowywano DLL/PYD, nie wykonywano benchmarków ani pełnego `pytest`, nie zmieniano parsera Insta360, nie rozpoczynano migracji LGPL, nie budowano EXE/ZIP/MSIX.
- Zachowano LIVE MUX w każdym eksporcie; potwierdzono brak pośrednich plików audio.
- Hash SHA-256 plików użytkownika (`def_layout.json`, `app_preferences.json`, `export_queue.json`, `active_layout.json`) identyczny z kopią sprzed testów (`HASH_MATCH=True`).
- Brak osieroconych procesów `python*`, `ffmpeg*`, `ffprobe*`.
- Usunięto pliki wynikowe `.mp4`, zrzuty `.bgra`/`.png` i izolowane katalogi `userdata` z `<lokalny katalog testowy>`; pozostawiono lekkie logi i JSON-y dowodowe w `<lokalny katalog testowy>` oraz backup `<katalog backupu>`.

## 9. Status końcowy

| Kryterium | Status |
|---|---|
| Przygotowanie, `main` fast-forward (`f3d98c8`), manifest runtime | **PASS** |
| Telemetria Insta360 Ace Pro, FW, data/czas, EXP/ISO/Lean, SmartSync `+8,415 s`, priorytet FIT, cache `MISS→HIT` | **PASS** |
| Generic D3D11 — HEVC SDR 8-bit (120 kl., orientacja, BT.709 Full Range, mapa, EXP/ISO/Lean, VBR, PTS/DTS, LIVE MUX, podgląd GPU, moc Level Zero) | **PASS** |
| Intel Native — HEVC SDR 8-bit (`hevc_sdr`) | **FAIL** (brak ścieżki natywnej — jawny fallback do FFmpeg QSV, który dodatkowo ma usterkę odwróconego o 180° wideo i brak podglądu) |
| Intel Native — HEVC Main10 SDR (`hevc`) | **NOT SUPPORTED / FAIL** (ścieżka obsługuje wyłącznie HLG BT.2020; przy źródle SDR nie blokuje wejścia, taguje wynik jako HLG BT.2020 i przekłamuje podgląd GPU) |
| Kolejka (2 × 60 kl.: Generic + Intel Native, brak podwójnych uruchomień, busy i zawieszonej nakładki) | **PASS** |
| **Całość P10.58F** | **PARTIAL / FAIL dla Intel Native SDR** |

## 10. ntfy

Wysłano na temat `MalcerzPOP` (id `YNXE0zimrRv9`): status `PARTIAL / FAIL dla Intel Native SDR`, zwięzłe podsumowanie wyników i ścieżka raportu; bez danych prywatnych.
