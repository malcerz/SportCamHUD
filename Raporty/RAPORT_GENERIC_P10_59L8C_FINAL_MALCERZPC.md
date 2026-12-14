# SportCamHUD 1.19.0 — P10.59L8c: ostateczna akceptacja (`MALCERZPC` / RTX 5070 Ti)

- **Data:** 2026-12-14
- **Stanowisko:** `MALCERZPC` — Windows 11 x64, `AMD Ryzen 9 5950X 16-Core Processor`, GPU `NVIDIA GeForce RTX 5070 Ti` (sterownik `32.0.16.1088` / `610.88`)
- **Środowisko Python:** Python `3.14.7` (`.\python\python.exe`, środowisko aplikacji) oraz Python `3.14.6` (`py -3.14`, `pytest 9.1.1`, `pefile`)
- **Katalog aktywnego rozwoju:** `C:\_DEV\SportCamHUD-generic`
- **Wymagany commit końcowy:** `f8bd4b40c5677b194d705d83116d35d6c0a7340b`
- **Aktualny `HEAD` (`main`):** `f8bd4b40c5677b194d705d83116d35d6c0a7340b` *(niewypchnięty; `15` commitów przed `origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`)*
- **`APP_VERSION`:** `1.19.0`
- **Status stanowiska `MALCERZPC` (aktualizacja, bundle, ABI, piny, harness 60 kl., testy L6/E2, izolowane dane, instalator 1.19.0 RC):** **`GO`**
- **Jednoznaczny status publikacji `1.19.0` (globalna bramka wydania):** **`NO-GO`** *(stanowiska `GMCTECR7`, `SURFACEMAL` i `MALCERZPC` zaliczone — **`GO`**; w `origin/reports` raporty `DELLUCK` P10.59L8c `c31c9e5` oraz P10.59L8d `41b1c9c` wskazują **`NO-GO`** — `test_qp_stats_real_4k_export` `FAILED` na asercji `comp_stats is not None` w `tests/test_nvidia_qp_stats.py:289`)*

---

## 1. Aktualizacja, zabezpieczenie danych i weryfikacja bundle

1. **Git fetch:** wykonano `git fetch origin`; zaktualizowano `origin/reports` do `c31c9e5` (`origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`). Nie cofano lokalnego `main` do `origin/main`, nie stosowano `git reset --hard` ani `git clean`.
2. **Kopia zapasowa przed testami:** utworzono niezależną kopię poza repozytorium (`C:\_DEV\SportCamHUD-backups\p10_59l8c_20261214\`), obejmującą `def_layout.json`, `presets\`, `wzor\`, `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD` (z wyłączeniem katalogu `cache`), `git_head.txt`, `git_status_porcelain.txt` oraz `working_tree.diff`.
3. **Weryfikacja bundle:** `Z:\SportCamHUD-1.19.0-RC\validation\SportCamHUD-248dee8d-to-f8bd4b40.bundle`:
   - **SHA-256:** `37fbaddebd9bf5c03e491380d73ca901161488ccffa30666a9aface6db4ef9dd` (**MATCH**);
   - **`git bundle verify`:** `okay`, ref `f8bd4b40c5677b194d705d83116d35d6c0a7340b HEAD`, wymaga `248dee8de090065091b5cf8d92ae19bc2bf95b7b`.
4. **Stan `main` i zakres L8b (`bc048009..f8bd4b40`):**
   - Lokalny `HEAD` znajdował się już na wymaganym commicie `f8bd4b40c5677b194d705d83116d35d6c0a7340b` (`git merge-base --is-ancestor 248dee8d f8bd4b40` → `rc=0`).
   - `git diff --stat bc048009..f8bd4b40` potwierdza zmiany wyłącznie w 3 plikach dokumentacji licencyjnej i pochodzenia:
     - `SOURCE_PROVENANCE_MANIFEST.json` (`+140/-2`)
     - `THIRD_PARTY_NOTICES.txt` (`+201/-30`)
     - `licenses/Qt_PySide6.txt` (`+47/-16`)
   - Na stanowisku `MALCERZPC` nie było wcześniejszego raportu z `bc048009`, więc wykonano pełny zakres testów Sekcji 2.
5. **Nienaruszalność rzeczywistych danych użytkownika po zakończeniu testów (SHA-256 przed vs po):**
   - `def_layout.json` (w repozytorium, z lokalnymi zmianami użytkownika `"Digital-7 Mono PL"`): `CD7F8490986FAB901F4AE2AEF10F5FD40EED571AA0353A151DE89D0ACBF2D435` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`: `CD7F8490986FAB901F4AE2AEF10F5FD40EED571AA0353A151DE89D0ACBF2D435` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `F73DE6CE421E1DDDEEAEB9F292C1A14B63E82CF0E51D25ED32509C2CB57E02B6` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `19208EA191932EA623D40F6062BFC7CB0B8EFE911F5ACF3B807C64705BAC2C2B` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`: `DB4E0316A1AC0F358FF7918A2CD805E2E1874FDAF2510D23362C220C0B7C6692` (**UNCHANGED**)

---

## 2. Provisioning, ABI i zgodność pinów runtime

| Sprawdzenie | Polecenie | Kod wyjścia | Wynik |
|---|---|---:|---|
| Provisioning runtime | `.\python\python.exe tools\provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` | `0` | `provision: OK` |
| ABI i manifest dev-tree | `py -3.14 tools\runtime_dist_check.py C:\_DEV\SportCamHUD-generic --dev-tree --load-intel` | `0` | `ok: true`, `manifest_files_checked: 27`, `native_imports_checked: 32`, `intel.present: true` (`7110b6c8...`), `intel_load.loaded: true`, `problems: []` |
| Kontrola ABI FFmpeg/Generic | `sc_h_generic_verify_libav_abi()` | `0` | `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14` |
| Testy provisioningu | `py -3.14 -m pytest tests/test_runtime_release_provisioning.py -q` | `0` | `8 passed in 2.18s` |

- `APP_VERSION` w `src/version.py`: `'1.19.0'`.
- Piny binarne (22/22 pliki runtime + `wzor/rower_ico.png`, zweryfikowane rozmiary i pełne SHA-256 na dysku):
  - `runtime/common/ffmpeg/ffmpeg.exe`: `47 075 840 B`, `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` (**MATCH**)
  - `runtime/common/ffmpeg/ffprobe.exe`: `46 894 592 B`, `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` (**MATCH**)
  - `runtime/generic/bin/avcodec-63.dll`: `35 147 776 B`, `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` (**MATCH**)
  - `runtime/generic/bin/avformat-63.dll`: `2 649 088 B`, `7f33dd9bb97061f062fd2459566bca8a1298718e8d00eb262a312581793b88f4` (**MATCH**)
  - `runtime/generic/bin/avutil-61.dll`: `2 033 664 B`, `2a2bb7a1bb0ece9c950176f9339175341466e97fb4b6fddbf7df1a77b0a29dd1` (**MATCH**)
  - `runtime/generic/bin/swresample-7.dll`: `144 384 B`, `b44091aa94607a415f479b05ef96826446500d572e4b5830d45bd24e5f22e44d` (**MATCH**)
  - `runtime/generic/bin/swscale-10.dll`: `1 757 696 B`, `5e426dc9c43489c26cbba7891b0e39c6131bbf6caf30c165d52a5485a6b3a556` (**MATCH**)
  - `runtime/generic/bin_pascal/avcodec-63.dll` .. `swscale-10.dll`: `8814dd52...`, `32ac9f42...`, `a9c76b4d...`, `f8b781b6...`, `f33c696e...` (**MATCH**)
  - `libmpv-2.dll`: `64 693 248 B`, `1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2` (**MATCH**)
  - `runtime/amd/bin/sc_h_amd_native.dll`: `323 584 B`, `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` (**MATCH**)
  - `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd`: `685 568 B`, `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` (**MATCH**)
  - `runtime/generic/bin/sc_h_trackup_rotate.dll`: `15 872 B`, `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` (**MATCH**)
  - `runtime/nvidia/bin/sc_h_nvenc_native.dll`: `4 033 478 B`, `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` (**MATCH**)
  - `runtime/nvidia/bin/sc_h_nvenc_p400.dll`: `1 780 736 B`, `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` (**MATCH**)
  - `runtime/intel/bin/sc_h_intel_native.dll`: `283 136 B`, `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` (**MATCH**)
  - `runtime/generic/bin/sc_h_d3d11_generic.dll`: `116 736 B`, `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` (**MATCH**)
  - `runtime/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd`: `5 854 720 B`, `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` (**MATCH**)
  - `wzor/rower_ico.png`: `12 764 B`, `106ef883ea32ca4f86fd92eccb07d0b12982e14feebf83aefa9672a666cec7b9` (**MATCH**)

---

## 3. Kanoniczny harness projektu — testy 60 klatek (RTX 5070 Ti)

Wszystkie 3 scenariusze wykonano kanonicznym harnessem `tools/queue_restart_harness.py` (`--preview`, pełny HUD `def_layout.json` z prywatnym fontem `Digital-7 Mono PL` z katalogu fontów użytkownika) w izolowanych katalogach roboczych `<TEMP>\p10_59l8c_rtx\*` (izolowane `APPDATA`/`LOCALAPPDATA`), na lokalnej kopii kanonicznej pary 4K HLG Main10 + telemetria FIT (`GX020079.MP4` + `GX020079.fit`, `3840x2160`, `rot=-180`, `60` klatek na zadanie).

| Scenariusz | Wynik kolejki i metryki | Wideo (`ffprobe` + `ffmpeg -xerror`) | Audio (`LIVE MUX`) i pliki pośrednie | HUD, telemetria i brak timeoutów |
|---|---|---|---|---|
| **1. `Generic -> CPU -> Generic`** (`q1_gen_cpu_gen`, 3 zadania × 60 kl.) | **3/3 `done`** (`rc=0`, `wall_s=24.8 s`); `Generic` #1: `23.95 FPS` (`generic_d3d11`, `hevc_nvenc`, `NVIDIA GeForce RTX 5070 Ti`, `zero_copy_decode=1`, `zero_copy_encode=1`, `fallback_reason=none`), `CPU` #2: `5.66 FPS` (`CPU x265`), `Generic` #3: `25.18 FPS`; `partials_locked: []`, `window_closed: true` | `out_1..out_3`: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `60` kl., `2.002 s`, `bt2020nc/arib-std-b67/bt2020/pc`, `rot=-180`, `47.40 / 54.71 / 47.40 Mb/s` (`11 928 653 / 13 760 949 / 11 928 653 B`), `dts_strict=True`, `pts_unique=True`, `decode_rc=0` (`0 B` stderr) | `aac` `93` pkt (`1.984 s`), `LIVE MUX` (`-c:a copy`), **`0` plików pośrednich audio** | Pełny HUD i telemetria FIT/GPMF potwierdzone wizualnie na kl. 30 (`out_1` Generic i `out_2` CPU: `06:55:51`, `74 m`, `82 BPM`, `67.00%`, mapa satelitarna, ikona Lean `+3.5°`, `EXP: 1/526`, `ISO: 105`); `0` `AttributeError`, `0` `HUDProviderClosed`, `0` timeoutów |
| **2. `CPU` z wycięciami A/B** (`q2_cpu_cuts`, `--cut 0.5:1.5 --cut 2.2:2.8`, 60 kl.) | **1/1 `done`** (`rc=0`, `wall_s=15.7 s`, `5.11 FPS`, `CPU x265`); `[CUT SEEK]` segmenty `[0,15)` + `[45,66)` + `[84,1131)`; `partials_locked: []`, `window_closed: true` | `out_1.mp4`: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `60` kl., `2.002 s`, `56.66 Mb/s` (`14 236 521 B`), `bt2020nc/arib-std-b67/bt2020/pc`, `rot=-180`, `dts_strict=True`, `pts_unique=True`, `decode_rc=0` (`0 B` stderr) | `aac` `95` pkt (`2.002 s`), pojedynczy potok `CUT FFMPEG`, **`0` plików pośrednich audio** | Wizualna inspekcja kl. 30 potwierdza prawidłowe przesunięcie obrazu i telemetrii po wycięciu `0.5:1.5 s` (`06:55:52`, `CZAS: 00:02`, `EXP: 1/510`, `ISO: 101`, `81 BPM`, Lean `+2.2°`); `0` timeoutów |
| **3. `STOP` + ponowienie `CPU`** (`q3_cpu_stop_retry`, `--cancel-after 5.0` → `--requeue`, 60 kl.) | **STOP:** `status=cancelled` (`USER_CANCEL` na kl. `25`, `2.800 s`, `[RenderCancel] ffmpeg exited rc=0`, `partial_mp4 graceful valid=True`, `partials_locked: []`, `window_closed: true`, `0` sierocych procesów). **Ponowienie (`--requeue`):** **1/1 `done`** (`rc=0`, `wall_s=14.2 s`, `5.70 FPS`, `partials_locked: []`, `window_closed: true`) | `out_1_001.mp4`: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `60` kl., `2.002 s`, `54.71 Mb/s` (`13 760 949 B` — identyczny rozmiar z `q1/out_2`), `dts_strict=True`, `pts_unique=True`, `decode_rc=0` (`0 B` stderr) | `aac` `93` pkt (`1.984 s`), **`0` plików pośrednich audio** | Czyste przerwanie i ponowienie bez błędów cyklu życia providera HUD i bez timeoutów |

---

## 4. Wyniki ukierunkowanych testów `pytest`

Uruchomiono wyłącznie wskazane 3 moduły testowe (`py -3.14 -m pytest -v ...`):

| Moduł | Wynik | Szczegóły |
|---|---|---|
| `tests/test_p10_59l6_cpu_queue_lifecycle.py` | **5/5 `PASSED`** | Wszystkie testy cyklu życia providera HUD, odłączania `export_provider`, braku ponownego odczytu telemetrii oraz kolejności `_show_job_settings_in_gui` zaliczone. |
| `tests/test_p10_59l6_fonts_layout_and_apply.py` | **4/4 `PASSED`** | Izolacja layoutu i prywatnego fontu `Digital-7 Mono PL`, brak fontów `digital-7` w repozytorium, migracja MSIX, aktualizacja SFX zachowująca prywatne dane oraz testy `Apply_P10_59L4_Validation.ps1` offline zaliczone. |
| `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` | **14/14 `PASSED`** | 17 eksportów `SC_H` i ABI v2, niezmienione SHA-256 5 DLL FFmpeg, odrzucanie legacy `telem_*`, zmienne środowiskowe Win32, geometria prędkościomierza i kontrakt QP zaliczone. |

Razem dla 3 wskazanych modułów: **`23 passed in 29.53s` (`EXIT=0`)**.

---

## 5. Izolowane zachowanie prywatnych danych i test instalatora `1.19.0` RC

Zweryfikowano aktualny instalator z `Z:\SportCamHUD-1.19.0-RC\SportCamHUD-1.19.0-win64.exe` w odizolowanym środowisku (`APPDATA`, `LOCALAPPDATA`, `SPORTCAMHUD_INSTALL_DIR`, `SPORTCAMHUD_START_MENU_DIR` przekierowane do `<TEMP>\p10_59l8c_rtx\rc_iso`):

1. **Weryfikacja pliku instalatora:**
   - Rozmiar: `444 434 513 B`, `build_id`: `1.19.0-f8bd4b4-2f0cc6222cf3f553`, `source_commit`: `f8bd4b40c5677b194d705d83116d35d6c0a7340b`, `internal_test_only: false`, `public_release_allowed: true`.
   - SHA-256: `6be62b6e4a1e40bde87db3cb1802a313ee4f14db88dbb8d56811430fe8899352` (**MATCH** z `.sha256` oraz `sfx_build_info.json`).
2. **Czysta izolowana instalacja (`--sfx-extract-only --sfx-verify --sfx-quiet`):**
   - `rc = 0`, zweryfikowano **`7092/7092`** plików (`1 196 952 919 B`), `missing: []`, `mismatch: []`, `tmp_leftovers: []`.
   - `APP_VERSION == '1.19.0'`, `APP_BUILD_COMMIT == 'f8bd4b4'`.
   - Obecne dokumenty L8b (`LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `licenses/Qt_PySide6.txt`), brak `digital-7*` (`[]`), brak legacy `telem_*.dll` (`[]`).
   - `tools/runtime_dist_check.py <isolated_install> --load-intel`: **`ok: true`**, `scope: clean_dist`, `manifest_files_checked: 26`, `native_imports_checked: 30`, `intel_load.loaded: true`, `problems: []`.
3. **Rzeczywiste uruchomienie zainstalowanego `1.19.0` RC (GUI `--test-first-preview`, bez `offscreen`):**
   - Uruchomiono `<isolated_install>\python\python.exe <isolated_install>\SportCamHUD.py --test-first-preview` na `GX020079.MP4` + `GX020079.fit`:
   - **`rc = 0`**, **`pass: true`**, `first_gui_frame_s = 3.731 s`, `first_visible_s = 3.753 s`, `map_prep_s = 2.16 s` (`74/74` kafelków, `57` cache hits, `17` pobranych), `MPV HW: d3d11va`, `Akceleracja GPU aktywna: NVIDIA GeForce RTX 5070 Ti`, `preview_visible: true`, `prepared: true`, `hud_frame: done`, `rescued: false`, `[PROC] GUI closeEvent complete`, `[PROC] QApplication returned rc=0`.
   - *(Uwaga testowa: wcześniejsza próba uruchomienia `--test-first-preview` po nadpisaniu `<isolated_install>\def_layout.json` 1-liniowym JSON-em testowym z próby reinitalizacji wywołała `KeyError: 'x'` w `isolate_harness_config`; po wykonaniu testu GUI na oryginalnym układzie wydania przejście było czyste).*
4. **Zachowanie prywatnych danych użytkownika przy ponownej instalacji/aktualizacji SFX (`--sfx-reinstall --sfx-extract-only --sfx-verify --sfx-quiet`):**
   - Zasilono 8 prywatnych plików w izolowanym profilu i katalogu instalacji: `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json` (`Digital-7 Mono PL`), `<install>\def_layout.json`, `%LOCALAPPDATA%\SportCamHUD\presets\private_user_preset.json`, `<install>\presets\private_install_preset.json`, `<install>\fonts\Digital-7-Private-Test.ttf`, `<install>\wzor\my_private_bike_icon.png`, `%APPDATA%\SportCamHUD\export_queue.json`, `%APPDATA%\SportCamHUD\app_preferences.json`.
   - Po `--sfx-reinstall`: `rc = 0`, `user_preserved: ["def_layout.json"]`, **`8/8` plików zachowanych co do bajtu (identyczne SHA-256)**, kanoniczne `wzor/rower_ico.png` zachowało hash `106ef883...`, a `config_paths.default_layout_path()` w zainstalowanej aplikacji poprawnie rozwiązał prywatny układ `Digital-7 Mono PL`.

---

## 6. Zakres nieobjęty stanowiskiem oraz ograniczenia

- **Sekcja 3 (DELLUCK — `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export`):** `NOT TESTED` na `MALCERZPC` (brak sprzętu Quadro P400 / DELLUCK; nie dotyczy tego stanowiska).
- **Zachowanie ograniczeń:** nie powtarzano diagnostyki CUDA, nie powtarzano pełnej walidacji L5, nie przebudowywano DLL/PYD, nie zmieniano kodu, pinów ani wersji, nie uruchamiano pełnego `pytest`, nie wypychano `main`, nie publikowano wydania, nie wydzielano audio do plików pośrednich (`0` plików pośrednich audio), po zakończeniu `0` wiszących procesów potomnych (`ffmpeg`, `ffprobe`, `SportCamHUD`).

---

## 7. Decyzja końcowa

- **Status akceptacji stanowiska `MALCERZPC` (RTX 5070 Ti, `f8bd4b40c5677b194d705d83116d35d6c0a7340b`, `1.19.0`):** **`GO`**
- **Jednoznaczny status publikacji `1.19.0`:** **`NO-GO`** — stanowiska `GMCTECR7`, `SURFACEMAL` i `MALCERZPC` mają status **`GO`**, natomiast stanowisko `DELLUCK` (`origin/reports` `c31c9e5` / P10.59L8d `41b1c9c`) ma status **`NO-GO`** (`test_qp_stats_real_4k_export` `FAILED` w `tests/test_nvidia_qp_stats.py:289` — `comp_stats is not None` przy uruchomieniu w procesie potomnym).
