# SportCamHUD — Raport P10.59L3a: testowy instalator EXE 1.18.1 (`INTERNAL TEST ONLY`)

Data: 2026-12-11
Status końcowy: **PASS** (wewnętrzny instalator testowy `1.18.1` gotowy do prywatnych testów właściciela; publiczne wydanie pozostaje zablokowane na bramce Corresponding Source `libmpv-2.dll` do P10.59L4).

---

## 1. Stan wejściowy i bezpieczeństwo Git

- Repozytorium robocze: gałąź `main`, lokalny commit `b123b4e8d718b924d19f09e254c9f9641502f364` (7 lokalnych commitów GPL, UX, L2 i L3 powyżej `origin/main`).
- Wykonano `git fetch origin` (zaktualizowano `origin/reports` do `1137664`).
- Zachowano wszystkie lokalne commity, dane użytkownika, `def_layout.json`, presety i kolejkę. Nie użyto `git reset --hard`, `git clean` ani `git push` na `main`.
- Numer wersji głównego kodu (`src/version.py`) pozostał niezmieniony (`1.18.0`).
- Nie przebudowywano FFmpeg, `libmpv-2.dll` ani żadnej z siedmiu bibliotek natywnych `SC_H`.

---

## 2. Zmiany w narzędziach pakowania (`INTERNAL TEST ONLY`)

Aby przygotować testowy pakiet `1.18.1` bez trwałej zmiany wersji w kodzie źródłowym i bez osłabiania bramek publicznego wydania, dodano jawny, odwracalny tryb testowy:

1. `tools/build_portable_release.py`:
   - opcjonalny parametr `--internal-test-version <ver>` nadpisuje `APP_VERSION` wyłącznie w katalogu staging (`target/src/version.py`), pozostawiając `src/version.py` w repozytorium bez zmian (`1.18.0`);
   - w `portable_manifest.json` zapisuje flagi `"internal_test_only": true`, `"public_release_allowed": false`, `"repo_app_version": "1.18.0"` oraz `"internal_test_notice"`;
   - wszystkie bramki licencyjne (`verify_licenses`, `verify_dist_assets`), piny SHA-256 (`runtime_manifest.json`, manifesty Generic/Pascal), zakazane hashe (`FORBIDDEN_SHA256`), skan importów oraz weryfikacja ABI AMD DLL pozostają w pełni aktywne.
2. `tools/build_sfx_exe.py`:
   - wykrywa `"internal_test_only": true` w `portable_manifest.json` i **odmawia budowy (`rc=1`)** bez jawnej flagi `--allow-internal-test`, uniemożliwiając przypadkową publikację pakietu testowego;
   - oznacza `ProductVersion` jako `1.18.1 (INTERNAL TEST ONLY, commit b123b4e)` oraz zapisuje `"internal_test_only": true`, `"public_release_allowed": false` w `sfx_build_info.json`.
3. Bramka publicznej publikacji GPL (`SOURCE_PROVENANCE_MANIFEST.json` / `tools/create_corresponding_source_archives.py`) pozostała nienaruszona — `libmpv-2.dll` nadal ma status `BLOCKED_MISSING_FULL_DEPENDENCY_SOURCES`.

---

## 3. Zweryfikowany runtime i zawartość pakietu `1.18.1`

Zweryfikowano zgodność z `runtime/runtime_manifest.json` (`provision_runtime.py --check` → `provision: OK`, `runtime_dist_check.py --load-intel` → `OK`, 25 plików manifestu, 30 importów natywnych, `intel_load.loaded=True`, 0 brakujących eksportów):

| Komponent | Plik w pakiecie | Rozmiar [B] | SHA-256 |
|---|---|---:|---|
| FFmpeg CLI (L3 GPL n9.0.1) | `runtime/common/ffmpeg/ffmpeg.exe` | 47 075 840 | `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` |
| FFprobe CLI (L3 GPL n9.0.1) | `runtime/common/ffmpeg/ffprobe.exe` | 46 894 592 | `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` |
| FFmpeg Shared Modern (L3) | `runtime/generic/bin/avcodec-63.dll` | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` |
| FFmpeg Shared Pascal (bez zmian) | `runtime/generic/bin_pascal/avcodec-63.dll` | 30 998 528 | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` |
| libmpv (wyłącznie testy prywatne) | `libmpv-2.dll` | 119 725 568 | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` |
| AMD Native (`SC_H`) | `runtime/amd/bin/sc_h_amd_native.dll` | 323 584 | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` |
| Intel Native (`SC_H`) | `runtime/intel/bin/sc_h_intel_native.dll` | 283 136 | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` |
| NVIDIA Modern (`SC_H`) | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | 4 033 478 | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` |
| NVIDIA Pascal (`SC_H`) | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | 1 780 736 | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` |
| Generic D3D11 (`SC_H`) | `runtime/generic/bin/sc_h_d3d11_generic.dll` | 116 736 | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` |
| Track-Up Rotate (`SC_H`) | `runtime/generic/bin/sc_h_trackup_rotate.dll` | 15 872 | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` |
| GPMF Native (`SC_H`) | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | 685 568 | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` |
| Ikona Lean | `wzor/rower_ico.png` | 12 764 | `106ef883ea32ca4f86fd92eccb07d0b12982e14feebf83aefa9672a666cec7b9` |

Potwierdzono brak prywatnej czcionki Digital-7 oraz prywatnych presetów w pakiecie (bramka `verify_dist_assets` i `verify_release_assets`: PASS). Zachowano obsługę własnych fontów i grafik użytkownika (podczas testu aplikacja poprawnie rozwiązała lokalną czcionkę użytkownika z katalogu Windows Fonts).

---

## 4. Artefakty wydania testowego (`INTERNAL TEST ONLY`)

Lokalizacja na udostępnionym dysku AMD: `<SHARED_AMD_DRIVE>\SportCamHUD_1.18.1_TEST_P10_59L3a\`

| Artefakt | Rozmiar [B] | SHA-256 |
|---|---:|---|
| `SportCamHUD-1.18.1-win64.exe` | 471 243 132 | `5c8060d803267549a34bed8be441599a28a2d693668ef207f8961752f1a3bf03` |
| `SportCamHUD-1.18.1-win64-portable.zip` | 471 027 556 | `8d88170a76895773d0cbb3b0b20b7b3bda32db68b00de24bbce3a0ec1945de40` |

Dodatkowo w katalogu umieszczono `.sha256`, `sfx_build_info.json`, `portable_manifest.json` oraz `README_INTERNAL_TEST_ONLY.txt`.
- `build_id`: `1.18.1-b123b4e-8d88170a76895773`
- `file_version`: `1.18.1.0`
- `product_version`: `1.18.1 (INTERNAL TEST ONLY, commit b123b4e)`
- Bramka `build_sfx_exe.py` bez `--allow-internal-test`: poprawnie odrzuciła pakiet (`exit=1`).

---

## 5. Izolowany test AutoUpdate (`1.18.0 → 1.18.1`)

Przeprowadzono pełny test E2E w całkowicie izolowanym sandboxie (`SPORTCAMHUD_INSTALL_DIR`, `SPORTCAMHUD_START_MENU_DIR`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `TEMP`, `TMP`), bez naruszania rzeczywistej instalacji użytkownika, z lokalnym serwerem loopback (`SPORTCAMHUD_TEST_UPDATE_API_URL=http://127.0.0.1:<port>/api/releases/latest`).

Wynik: **PASS** (`exit=0`):
- Wykrycie nowej wersji `1.18.1` z zainstalowanego `1.18.0` (`AutoUpdateManager.check_now`): **PASS**
- Pobranie instalatora (`471 243 132 B`) z lokalnego serwera loopback: **PASS**
- Weryfikacja rozmiaru, SHA-256 (`5c8060d8...`), stopki SFX, CRC ZIP oraz wersji w `portable_manifest.json`: **PASS**
- Uruchomienie zweryfikowanego instalatora (`--sfx-update --sfx-wait-pid --sfx-relaunch --sfx-cleanup-installer --sfx-quiet`) i atomowa podmiana katalogu z usunięciem `.SportCamHUD.backup`: **PASS**
- Automatyczne ponowne uruchomienie programu `1.18.1` oraz weryfikacja markera startowego (`relaunch startup verified; installer exiting cleanly`): **PASS**
- Zachowanie ustawień (`app_preferences.json`): **PASS**
- Zachowanie `def_layout.json` (bajt w bajt): **PASS**
- Zachowanie presetów (zarówno w `install/presets/`, jak i `localappdata/SportCamHUD/presets/`): **PASS**
- Zachowanie kolejki (`export_queue.json`): **PASS**
- Zachowanie cache map (`.sc_h_map_tiles` oraz `install/cache/`): **PASS**
- Zachowanie własnych fontów i grafik użytkownika: **PASS**
- Brak pozostawionych starych bibliotek w aktywnym runtime (`runtime_dist_check.py --load-intel` → `OK`, 0 plików `telem_*`, aktywne binaria FFmpeg L3 `2ff19c0b` / `e9854a5b` / `3865939b`): **PASS**

---

## 6. Walidacja zainstalowanej aplikacji `1.18.1` i eksporty 60-klatkowe

### 6.1. GUI i runtime
Uruchomiono `MainWindow` z zainstalowanego środowiska `1.18.1` (`python\python.exe -s -E`):
- Wersja i tytuł okna: `SportCamHUD v1.18.1 · b123b4e`, czyste zamknięcie (`qt_exec_rc=0`).
- Aktywny FFmpeg / FFprobe rozwiązywany z katalogu instalacji (`2ff19c0b` / `e9854a5b`) oraz Generic FFmpeg z `runtime\generic\bin` (`3865939b`).
- Obecny nowy pasek presetów (`PresetTileWidget`), zaktualizowany edytor właściwości (`PropertyEditor`) bez martwej kontrolki `Wygładzanie` (`smoothing_control_removed=true`), nowa ikona Lean (`wzor/rower_ico.png`, SHA-256 `106ef883...`) oraz zainicjalizowany podgląd GPU (`VideoPreview` + `ExportFramePreview`, MPV `hwdec=d3d11va,dxva2,auto`).

### 6.2. Krótkie eksporty po 60 klatek (kanoniczny harness `tools/generic_d3d11_real_export.py`)
Z powodu braku zestawu kanonicznego `GX020079` na stanowisku użyto zweryfikowanego w P10.59L3 niekanonicznego zestawu 4K DJI SDR (MP4 + FIT) z zainstalowanego środowiska `1.18.1`:

| Backend | `actual_backend` / `actual_encoder` / `actual_adapter` | `fallback_reason` | Wideo (`ffprobe`) | Audio LIVE MUX (`ffprobe`) | `avg_qp` | FPS | `exit` / `decode_rc` |
|---|---|---|---|---|---:|---:|---|
| **AMD Native** | `amd` / `amd` / `null` | `none` | HEVC `3840x2160` `yuv420p`, `60` kl., `2.002s` | AAC, `94` kl., `2.005s` | `14.42` | `13.05` (eff) | `0` / `0` |
| **Generic D3D11** | `generic_d3d11` / `amf_native` / `AMD Radeon (TM) Graphics` | `none` | HEVC `3840x2160` `yuv420p10le`, `60` kl., `2.002s` | AAC, `93` kl., `1.984s` | `12.08` | `26.75` (pipeline) | `0` / `0` |

- Potwierdzono obecność zrzutów podglądu GPU (`preview_exists=true`) oraz brak jakichkolwiek pośrednich plików audio (`INTERMEDIATE_AUDIO_FILES: []` — LIVE MUX).
- Potwierdzono brak wiszących procesów potomnych (`[PROC] registry empty`).

### 6.3. Testy zgodności i uwagi
- `pytest tests/test_p10_59l_license_compliance.py`: **9/9 PASS**.
- `pytest tests/test_sfx_build_reproducibility.py`: 1 pre-existing `FAIL` (`test_build_sfx_exe_synthetic_roundtrip_and_tamper_rejection` — syntetyczny ZIP w tym teście nie zawiera `wzor/rower_ico.png` wymaganego od P10.59L2; nie związane z niniejszym zadaniem).
- **NOT TESTED** (brak sprzętu na stanowisku AMD): NVIDIA Modern/Pascal oraz Intel Native/QSV (piny SHA-256 i ładowanie `sc_h_intel_native.dll` zostały zweryfikowane statycznie/ABI, eksport sprzętowy do wykonania na docelowych maszynach właściciela z udostępnionego instalatora).

---

## 7. Ograniczenia i ryzyka

- Instalator jest oznaczony jako **`INTERNAL TEST ONLY`** i **nie może** zostać opublikowany na publicznym GitHub Releases ani ustawiony jako `latest` przed rozwiązaniem problemu Corresponding Source dla `libmpv-2.dll` (P10.59L4).
- Lokalne zmiany w `tools/build_portable_release.py` i `tools/build_sfx_exe.py` pozostają niezatwierdzone w drzewie roboczym (zgodnie z zakazem commitowania/pushowania `main`).
