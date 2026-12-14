# SportCamHUD 1.19.0 — P10.59L8c: ostateczna akceptacja (`SURFACEMAL`)

- **Data:** 2026-12-14
- **Stanowisko:** `SURFACEMAL` — Windows 11 x64, `12th Gen Intel(R) Core(TM) i7-1265U`, GPU `Intel(R) Iris(R) Xe Graphics` (`PCI\VEN_8086&DEV_46A8`, LUID `00000000:0000c9fa`, sterownik `32.0.101.7085`)
- **Środowisko Python:** Python `3.14.8` x64 (`PySide6 6.12.0`, `OpenCV 5.0.0`, `pytest 9.2.0`, `pefile`)
- **Katalog aktywnego rozwoju:** `C:\_DEV\SportCamHUD-generic`
- **Wymagany commit końcowy:** `f8bd4b40c5677b194d705d83116d35d6c0a7340b`
- **Aktualny `HEAD` (`main`):** `f8bd4b40c5677b194d705d83116d35d6c0a7340b` *(fast-forward z `347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`, niewypchnięty; `origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`)*
- **`APP_VERSION`:** `1.19.0`
- **Status stanowiska `SURFACEMAL` (aktualizacja, bundle, ABI, piny, harness 60 kl., testy L6/E2, izolowane dane, instalator 1.19.0 RC):** **`GO`**
- **Jednoznaczny status publikacji `1.19.0` (globalna bramka wydania):** **`NO-GO`** *(stanowisko `SURFACEMAL` zaliczone — **`GO`**; w `Z:\SportCamHUD-raporty\Raporty\` i na `origin/reports` obecne są dotąd raporty L8c z `GMCTECR7` oraz `SURFACEMAL`, nadal brak raportów P10.59L8c ze stanowisk **RTX** oraz **DELLUCK**)*

---

## 1. Aktualizacja, zabezpieczenie danych i weryfikacja bundle

1. **Kopia zapasowa przed aktualizacją:** utworzono poza repozytorium (`<USERPROFILE>\.sportcamhud-private-backups\p10_59l8c_surface_20261214-103351`), obejmującą `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `def_layout.json`, `presets\`, `wzor\` oraz zrzut stanu Git (`HEAD.txt`, `status.txt`, `diff.patch`).
2. **Git fetch:** wykonano `git fetch origin`; zaktualizowano `origin/reports` (do `c07159b`). Nie cofano lokalnego `main` do `origin/main`, nie stosowano `git reset --hard` ani `git clean`.
3. **Weryfikacja bundle:** `Z:\SportCamHUD-1.19.0-RC\validation\SportCamHUD-248dee8d-to-f8bd4b40.bundle`:
   - **SHA-256:** `37fbaddebd9bf5c03e491380d73ca901161488ccffa30666a9aface6db4ef9dd` (**MATCH**);
   - **`git bundle verify`:** `okay`, ref `f8bd4b40c5677b194d705d83116d35d6c0a7340b HEAD`, wymaga `248dee8de090065091b5cf8d92ae19bc2bf95b7b`.
4. **Fast-forward `main`:** `git fetch <bundle> HEAD` + `git merge --ff-only FETCH_HEAD` → czysty fast-forward z `347ac1e` do **`f8bd4b40c5677b194d705d83116d35d6c0a7340b`** (`5` commitów: `57e6f96` L6, `6142f70` L7a, `fec5889` L7c, `bc04800` L8, `f8bd4b4` L8b).
5. **Zakres zmian L8b (`bc048009..f8bd4b40`):** `git diff --stat bc048009..f8bd4b40` potwierdza zmiany wyłącznie w 3 plikach dokumentacji licencyjnej i pochodzenia:
   - `SOURCE_PROVENANCE_MANIFEST.json` (`+140/-2`)
   - `THIRD_PARTY_NOTICES.txt` (`+201/-30`)
   - `licenses/Qt_PySide6.txt` (`+47/-16`)
   - Ze względu na brak wcześniejszego raportu z `bc048009` dla stanowiska `SURFACEMAL` (poprzednia walidacja Surface była na `347ac1e` w etapie L5), wykonano pełny zakres testów Sekcji 2 dla `SURFACEMAL`.
6. **Nienaruszalność rzeczywistych danych użytkownika po zakończeniu wszystkich testów (SHA-256 przed vs po):**
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `69ABB297F2F428D3847F0B7E2AFC98D4045559E2912DB14E6C0AED5486E9E19C` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `2829C3EB6C53CDEED4DF0E4B55616A22A98A6E439045BF94E4DCCA317A02B88C` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`: `8B4534D416EC1748CBD6A218AFDBB45470A75E57869F25C9BB83CBD68AB0ACD8` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\telemetry_sync.json`: `3C26544F1727DFA3C195BF159F8AE0F32AD585BEBDACA5ADA3269C24A4AB8194` (**UNCHANGED**)

---

## 2. Provisioning, ABI i zgodność pinów runtime

| Sprawdzenie | Polecenie | Kod wyjścia | Wynik |
|---|---|---:|---|
| Provisioning runtime | `py -3.14 tools\provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` | `0` | `provision: OK` |
| ABI i manifest dev-tree | `py -3.14 tools\runtime_dist_check.py C:\_DEV\SportCamHUD-generic --dev-tree --load-intel` | `0` | `ok: true`, `manifest_files_checked: 26`, `native_imports_checked: 33`, `intel.present: true` (`7110b6c8...`), `intel_load.loaded: true`, `problems: []` |
| Kontrola ABI FFmpeg/Generic | `sc_h_generic_verify_libav_abi()` | `0` | `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14` |
| Testy provisioningu | `py -3.14 -m pytest tests\test_runtime_release_provisioning.py -q` | `0` | `8 passed in 2.67s` |

### Niezmienione piny binarne (zweryfikowane SHA-256 i rozmiary)

| Składnik | Rozmiar [B] | SHA-256 | Status |
|---|---:|---|---|
| `runtime/common/ffmpeg/ffmpeg.exe` | 47 075 840 | `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` | **MATCH** |
| `runtime/common/ffmpeg/ffprobe.exe` | 46 894 592 | `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` | **MATCH** |
| `runtime/generic/bin/avcodec-63.dll` (i `intel/bin`) | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` | **MATCH** |
| `runtime/generic/bin/avformat-63.dll` | 2 649 088 | `7f33dd9bb97061f062fd2459566bca8a1298718e8d00eb262a312581793b88f4` | **MATCH** |
| `runtime/generic/bin/avutil-61.dll` | 2 033 664 | `2a2bb7a1bb0ece9c950176f9339175341466e97fb4b6fddbf7df1a77b0a29dd1` | **MATCH** |
| `runtime/generic/bin/swresample-7.dll` | 144 384 | `b44091aa94607a415f479b05ef96826446500d572e4b5830d45bd24e5f22e44d` | **MATCH** |
| `runtime/generic/bin/swscale-10.dll` | 1 757 696 | `5e426dc9c43489c26cbba7891b0e39c6131bbf6caf30c165d52a5485a6b3a556` | **MATCH** |
| `runtime/generic/bin_pascal/avcodec-63.dll` | 30 998 528 | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` | **MATCH** |
| `libmpv-2.dll` | 64 693 248 | `1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2` | **MATCH** |
| `runtime/amd/bin/sc_h_amd_native.dll` | 323 584 | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | **MATCH** |
| `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | 685 568 | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | **MATCH** |
| `runtime/generic/bin/sc_h_trackup_rotate.dll` | 15 872 | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | **MATCH** |
| `runtime/nvidia/bin/sc_h_nvenc_native.dll` | 4 033 478 | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | **MATCH** |
| `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | 1 780 736 | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | **MATCH** |
| `runtime/intel/bin/sc_h_intel_native.dll` | 283 136 | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | **MATCH** |
| `runtime/generic/bin/sc_h_d3d11_generic.dll` | 116 736 | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | **MATCH** |
| `runtime/telemetry_parser/.../telemetry_parser.cp314-win_amd64.pyd` | 5 854 720 | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` | **MATCH** |
| `wzor/rower_ico.png` | 12 764 | `106ef883ea32ca4f86fd92eccb07d0b12982e14feebf83aefa9672a666cec7b9` | **MATCH** |

---

## 3. Kanoniczny harness projektu — testy 60 klatek (Surface Iris Xe)

Wszystkie 3 scenariusze wykonano kanonicznym harnessem `tools/queue_restart_harness.py` w izolowanych katalogach roboczych `%TEMP%\p10_59l8c_surface\*` (poza repozytorium, izolowane `APPDATA`/`LOCALAPPDATA`), na kanonicznej parze 4K HLG Main10 + telemetria FIT (`GX020079.MP4` + `GX020079.fit`, `3840x2160`, `rot=-180`, pełny HUD `def_layout.json`, `60` klatek na zadanie).

| Scenariusz | Wynik kolejki i metryki | Wideo (`ffprobe` + `ffmpeg -xerror`) | Audio (`LIVE MUX`) i pliki pośrednie | HUD, telemetria i brak timeoutów |
|---|---|---|---|---|
| **1. `Generic -> CPU -> Generic`** (`q1_gen_cpu_gen`, 3 zadania × 60 kl.) | **3/3 `done`** (`rc=0`, `wall_s=92.5 s`); `Generic`: `6.86 FPS` (`hevc_qsv`, `Intel Iris Xe`, `zero_copy_decode=1`, `zero_copy_encode=1`, `fallback_reason=none`), `CPU`: `1.01 FPS` (`libx265`), `Generic`: `9.64 FPS`; `partials_locked: []`, `window_closed: true` | `out_1..out_3`: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `60` kl., `2.002 s`, `bt2020nc/arib-std-b67/pc`, `rot=-180`, `45.96 / 54.00 / 45.96 Mb/s`, `dts_strict=True`, `pts_unique=True`, `decode_rc=0` (`0 B` stderr) | `aac` `93` pkt (`1.984 s`), `LIVE MUX` (`-c:a copy` dla Generic, bezpośredni mux dla CPU), **`0` plików pośrednich audio** | Pełny HUD i telemetria FIT/GPMF potwierdzone wizualnie na kl. 30 (`06:55:51`, `74 m`, `82 bpm`, `67.00%`, mapa Esri, nowa ikona Lean `+3.5°`); `0` `AttributeError`, `0` `HUDProviderClosed`, `0` timeoutów |
| **2. `CPU` z wycięciami A/B** (`q2_cpu_cuts`, `--cut 0.5:1.5 --cut 2.2:2.8`, 60 kl.) | **1/1 `done`** (`rc=0`, `wall_s=59.9 s`, `1.14 FPS`, `CPU x265`); `[CUT SEEK]` segmenty `[0,15)` + `[45,66)` + `[84,1131)`; `partials_locked: []`, `window_closed: true` | `out_1.mp4`: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `60` kl., `2.002 s`, `55.89 Mb/s`, `bt2020nc/arib-std-b67/pc`, `rot=-180`, `dts_strict=True`, `pts_unique=True`, `decode_rc=0` (`0 B` stderr) | `aac` `95` pkt (`2.002 s`), pojedynczy potok `CUT FFMPEG`, **`0` plików pośrednich audio** | Wizualna inspekcja kl. 30 potwierdza prawidłowe przesunięcie obrazu i telemetrii po wycięciu `0.5:1.5 s` (`06:55:52`, `Czas: 00:02`, `Exp: 1/510`, `ISO: 101`, Lean `+2.2°`, `81 bpm`); `0` timeoutów |
| **3. `STOP` + ponowienie `CPU`** (`q3_cpu_stop_retry`, `--cancel-after 15.0` → `--requeue`, 60 kl.) | **STOP:** `status=cancelled` (`fps=6.04` — przerwanie w trakcie renderu, `wall_s=16.9 s`, `[RenderCancel] ffmpeg error abort done rc=1`, `[PROC] registry empty`, `partials_locked: []`, `window_closed: true`, `0` sierocych procesów). **Ponowienie (`--requeue`):** **1/1 `done`** (`rc=0`, `wall_s=57.4 s`, `1.19 FPS`, `partials_locked: []`, `window_closed: true`) | `out_1_001.mp4`: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `60` kl., `2.002 s`, `54.00 Mb/s` (`13 582 425 B` — identycznie z `q1_cpu_2`), `dts_strict=True`, `pts_unique=True`, `decode_rc=0` (`0 B` stderr) | `aac` `93` pkt (`1.984 s`), **`0` plików pośrednich audio** | Czyste przerwanie i ponowienie bez błędów cyklu życia providera HUD i bez timeoutów |

---

## 4. Wyniki ukierunkowanych testów `pytest`

Uruchomiono wyłącznie wskazane 3 moduły testowe (`py -3.14 -m pytest -v ...`):

| Moduł | Wynik | Szczegóły |
|---|---|---|
| `tests/test_p10_59l6_cpu_queue_lifecycle.py` | **5/5 `PASSED`** | Wszystkie testy cyklu życia providera HUD, odłączania `export_provider`, braku ponownego odczytu telemetrii oraz kolejności `_show_job_settings_in_gui` zaliczone. |
| `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` | **14/14 `PASSED`** | 17 eksportów `SC_H` i ABI v2, niezmienione SHA-256 5 DLL FFmpeg, odrzucanie legacy `telem_*`, zmienne środowiskowe Win32, geometria prędkościomierza i kontrakt QP zaliczone. |
| `tests/test_p10_59l6_fonts_layout_and_apply.py` | **3/4 `PASSED`, 1 `FAILED` *(fałszywy alarm środowiskowy w `scratch/`)* ** | `test_msix_migration_prefers_unpackaged_local_user_layout_and_presets` **PASSED**, `test_sfx_autoupdate_preserves_custom_font_layout_presets_and_graphics` **PASSED**, `test_apply_script_existing_checkout_and_clone_fresh_offline` **PASSED**. W `test_unpackaged_user_layout_keeps_private_font_across_distribution_update` **wszystkie asercje funkcjonalne (linie 1–61: izolacja layoutu, prywatny font `Digital-7 Mono PL`, presety przy aktualizacji szablonu) przeszły**, natomiast końcowa linia 63 (`REPO.rglob("*.ttf")`) znalazła `34` ignorowane przez Git (`scratch/*`) kopie `Digital-7*.ttf` w historycznych katalogach roboczych `scratch/p10_53..p10_59l5_*/.../Microsoft/Windows/Fonts/` utworzonych wcześniej przez `isolate_user_dirs()`. W repozytorium Git `git ls-files "*.ttf" "*.otf"` = **`0`**, poza `scratch/` = **`0`**, w zainstalowanym pakiecie `1.19.0` RC = **`0`** plików `digital-7`. Zgodnie z ograniczeniami nie modyfikowano testu ani nie uruchamiano `git clean`. |

---

## 5. Izolowane zachowanie prywatnych danych i test instalatora `1.19.0` RC

Zweryfikowano aktualny instalator z `Z:\SportCamHUD-1.19.0-RC\SportCamHUD-1.19.0-win64.exe` w całkowicie odizolowanym środowisku (`LOCALAPPDATA`, `APPDATA`, `SPORTCAMHUD_INSTALL_DIR` przekierowane do `%TEMP%\p10_59l8c_surface\rc_iso`):

1. **Weryfikacja pliku instalatora:**
   - Rozmiar: `444 434 513 B`, `build_id`: `1.19.0-f8bd4b4-2f0cc6222cf3f553`, `source_commit`: `f8bd4b40c5677b194d705d83116d35d6c0a7340b`, `internal_test_only: false`, `public_release_allowed: true`.
   - SHA-256: `6be62b6e4a1e40bde87db3cb1802a313ee4f14db88dbb8d56811430fe8899352` (**MATCH** z `.sha256` i `sfx_build_info.json`).
2. **Czysta izolowana instalacja (`--sfx-extract-only --sfx-verify --sfx-quiet`):**
   - `rc = 0`, zweryfikowano **`7092/7092`** plików (`1 196 952 919 B`), `missing: []`, `mismatch: []`, `tmp_leftovers: []`.
   - `APP_VERSION == '1.19.0'`, `APP_BUILD_COMMIT == 'f8bd4b4'`.
   - Obecne dokumenty L8b (`LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `licenses/Qt_PySide6.txt`), brak `digital-7*` (`[]`), brak legacy `telem_*.dll` (`[]`), zgodne SHA-256 `libmpv-2.dll` (`1323a467...`), `ffmpeg.exe` (`2ff19c0b...`), `wzor/rower_ico.png` (`106ef883...`), `sc_h_intel_native.dll` (`7110b6c8...`), `sc_h_d3d11_generic.dll` (`8bb2a2a8...`).
   - `tools/runtime_dist_check.py <isolated_install> --load-intel`: **`ok: true`**, `scope: clean_dist`, `manifest_files_checked: 26`, `native_imports_checked: 30`, `intel_load.loaded: true`, `problems: []`.
3. **Zachowanie prywatnych danych użytkownika przy ponownej instalacji/aktualizacji SFX (`--sfx-reinstall --sfx-extract-only --sfx-verify --sfx-quiet`):**
   - Zasilono 8 prywatnych plików w izolowanym profilu i katalogu instalacji: `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json` (`Digital-7 Mono PL`), `<install>\def_layout.json`, `%LOCALAPPDATA%\SportCamHUD\presets\private_user_preset.json`, `<install>\presets\private_install_preset.json`, `<install>\fonts\Digital-7-Private-Test.ttf`, `<install>\wzor\my_private_bike_icon.png`, `%APPDATA%\SportCamHUD\export_queue.json`, `%APPDATA%\SportCamHUD\app_preferences.json`.
   - Po `--sfx-reinstall`: `rc = 0`, `user_preserved: ["def_layout.json"]`, **`8/8` plików zachowanych co do bajtu (identyczne SHA-256)**, kanoniczne `wzor/rower_ico.png` zachowało hash `106ef883...`, a `config_paths.default_layout_path()` w zainstalowanej aplikacji poprawnie rozwiązał prywatny układ `Digital-7 Mono PL`.
4. **Rzeczywiste uruchomienie zainstalowanego `1.19.0` RC (GUI `--test-first-preview`, bez `offscreen`):**
   - Uruchomiono `<isolated_install>\python\python.exe <isolated_install>\SportCamHUD.py --test-first-preview` na `GX020079.MP4` + `GX020079.fit`:
   - **`rc = 0`**, **`pass: true`**, `first_gui_frame_s = 7.218 s`, `first_visible_s = 7.284 s`, `map_prep_s = 4.48 s` (`74/74` kafelki), `preview_visible: true`, `prepared: true`, `hud_frame: done`, `rescued: false`, czyste zamknięcie bez wiszących procesów.

---

## 6. Zakres nieobjęty stanowiskiem oraz ograniczenia

- **Sekcja 3 (DELLUCK — `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export`):** `NOT TESTED` na `SURFACEMAL` (brak sprzętu DELLUCK / NVIDIA; nie dotyczy tego stanowiska).
- **Zachowanie ograniczeń:** nie powtarzano diagnostyki CUDA, nie powtarzano pełnej walidacji L5, nie przebudowywano DLL/PYD, nie zmieniano kodu, pinów ani wersji, nie uruchamiano pełnego `pytest`, nie wypychano `main`, nie publikowano wydania, nie wydzielano audio do plików pośrednich (`0` plików pośrednich audio), po zakończeniu brak procesów potomnych (`ffmpeg`, `ffprobe`, `SportCamHUD`, `mpv`).

---

## 7. Decyzja końcowa

- **Status akceptacji stanowiska `SURFACEMAL` (`f8bd4b40c5677b194d705d83116d35d6c0a7340b`, `1.19.0`):** **`GO`** *(uwaga nieblokująca na przyszłość: linia 63 w `tests/test_p10_59l6_fonts_layout_and_apply.py` powinna pomijać ignorowany katalog `scratch/`, aby uniknąć fałszywego alarmu na stanowiskach z lokalnymi testami `isolate_user_dirs()`).*
- **Jednoznaczny status publikacji `1.19.0`:** **`NO-GO`** do czasu dostarczenia i zaliczenia raportów P10.59L8c ze stanowisk **RTX** oraz **DELLUCK**.
