# SportCamHUD — P10.59L7a: integracja końcowych zmian, walidacja kolejki AMD, poprawka testu QP i paczka transferowa

- **Data:** 2026-12-13
- **Stanowisko:** AMD (`AMD Radeon (TM) Graphics`, sterownik `31.0.21925.1001`, gfx90c; brak fizycznego GPU NVIDIA / Intel na hoście)
- **Środowisko Python:** Python `3.14.7` x64 (`pytest 9.1.1`)
- **Katalog aktywnego rozwoju:** `<REPO_ROOT>` (`SportCamHUD-generic`)
- **`APP_VERSION`:** `1.18.0` *(niezmieniona)*
- **Commit bazowy L6/DELLUCK na wejściu:** `57e6f969a643113292497802f55710b5a908ead3` (`11` commitów przed `origin/main` `248dee8de090065091b5cf8d92ae19bc2bf95b7b`)
- **Nowy lokalny commit na `main`:** **`6142f7005e054464775b93e25e0976ee608eb8bb`** *(niewypchnięty przed zamknięciem testów RTX A/B/A i reszty stanowisk; `12` commitów przed `origin/main`)*

---

## 1. Stan wejściowy Git, import bundle i zabezpieczenie danych użytkownika

1. Wykonano `git fetch origin` (`origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`, `origin/reports` = `acf4868b8a54e20d1b27f0cb7bdee25d23b561b9`).
2. Lokalny `main` w `<REPO_ROOT>` znajdował się już na wymaganym commicie **`57e6f969a643113292497802f55710b5a908ead3`** (utworzonym podczas etapu P10.59L6 `2026-12-12 17:23:25 +0100`; spójność zweryfikowana przez `git rev-parse --verify` oraz `git fsck --strict --no-dangling`). Zewnętrzny plik `SportCamHUD-origin-to-57e6f969.bundle` z katalogu transferowego DELLUCK nie był obecny na dyskach lokalnych AMD, ponieważ commit `57e6f969` był już obecny w lokalnym repozytorium. Nie wykonywano cofnięcia do `origin/main`, `git reset --hard` ani `git clean`.
3. Przed jakimikolwiek zmianami utworzono niezależną kopię zapasową prywatnego `def_layout.json` oraz katalogów konfiguracji użytkownika z `%LOCALAPPDATA%\SportCamHUD\` poza repozytorium (`<DEV_ROOT>\_backup_P10_59L7a_20261213_090500`) i zweryfikowano zgodność SHA-256 kopii.
4. Po zakończeniu wszystkich testów potwierdzono nienaruszalność:
   - prywatnego układu `def_layout.json` (`SHA-256` identyczny z kopią zapasową sprzed testów),
   - `10` plików w `presets/`,
   - dystrybucyjnej grafiki `wzor/rower_ico.png`,
   - prywatnego fontu użytkownika `Digital-7 Mono PL.ttf` w `<USER_FONTS_DIR>` (prawidłowo wykrywanego w logach startowych: `[FONT RESOLVER] requested='Digital-7 Mono PL'`), przy braku dystrybucyjnych plików `Digital-7` w repozytorium i paczce transferowej.

---

## 2. Poprawka testu `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export`

- **Przyczyna niezgodności:** `_run_pascal_4k_export()` definiował `out_path = work_dir / f"test_qp_stats_{max_frames}f_out.mp4"`, ale oczekiwał pliku logu `test_qp_stats_{max_frames}f.log`. Tymczasem produkcyjny `src/gui/qt/_mixins/render_mixin.py` (`reserve_export_log_path(output_path)` w `src/export_log.py`) czyści `options["_export_log_path"]` i rezerwuje ścieżkę sidecara na podstawie nazwy wyjściowego MP4 (`test_qp_stats_{max_frames}f_out.log`).
- **Zmiana w `tests/test_nvidia_qp_stats.py`:**
  - Zaimportowano `export_log_path` z `src.export_log` do czyszczenia potencjalnych pozostałości przed testem (`expected_log_path = export_log_path(out_path)`).
  - Usunięto ręczne podawanie błędnej nazwy `test_qp_stats_{max_frames}f.log`.
  - Po wywołaniu `stats = ctrl._render_pipeline(options)` test pobiera faktyczną ścieżkę logu wyznaczoną przez aplikację z `options.get("_export_log_path")` (lub `stats.get("_export_log_path")`) i wymaga, aby była niepusta.
  - Nie zmieniono produkcyjnego mechanizmu zapisywania logów, nie osłabiono żadnej asercji QP, liczby klatek (`120` dla Contract A, `300-600` dla Contract B) ani progów wydajnościowych.
- **Weryfikacja na AMD:**
  - `py -3.14 -m pytest tests/test_nvidia_qp_stats.py --collect-only`: `3 tests collected` (`EXIT=0`).
  - Weryfikacja `export_log_path(Path("test_qp_stats_120f_out.mp4")).name == "test_qp_stats_120f_out.log"`: `OK`.
  - Faktyczne uruchomienie eksportu NVIDIA w `test_qp_stats_real_4k_export` / `test_pascal_real_4k_export_performance`: **`NOT TESTED`** na stanowisku AMD (brak GPU NVIDIA; wymagane uruchomienie na stanowisku NVIDIA).

---

## 3. Brakująca walidacja L7 na AMD (`tools/queue_restart_harness.py`, `60` klatek)

Wszystkie scenariusze uruchomiono w odizolowanych katalogach `%TEMP%\p10_59l7a_amd\*` z kanoniczną referencyjną parą HLG z `tests/media_paths.py` (`LEGACY_HLG` + `LEGACY_HLG_FIT`, `3840x2160` HEVC Main10 HLG + `aac`, obrót `180°`), trybem podglądu `--preview` i `LIVE MUX`:

| Scenariusz | Kolejność zadań | Wynik i FPS | Weryfikacja `ffprobe` i audio |
|---|---|---|---|
| **1. `q1_gcg`** | `Generic -> CPU -> Generic` (po `60` kl.) | **3/3 `done`** (`wall_s=42.0s`, `partials_locked=[]`, `window_closed=True`); `out_1` Generic: `14.45` FPS, `out_2` CPU: `2.82` FPS, `out_3` Generic: `14.41` FPS (`RUN_EXIT=0`) | `out_1..out_3`: `hevc Main 10 3840x2160`, `nb_read_frames=60`, `vdur=2.002000s`, `aac LC` (`93` kl., `adur=1.984000s`); `0` pośrednich plików audio |
| **2. `q2_cpu_cuts`** | `CPU` z wycięciami A/B (`0.3:0.7`, `1.1:1.4`, `60` kl.) | **1/1 `done`** (`wall_s=26.5s`, `fps=2.95`, `partials_locked=[]`, `window_closed=True`, `RUN2_EXIT=0`) | `out_1`: `hevc Main 10 3840x2160`, `nb_read_frames=60`, `vdur=2.002000s`, `aac LC` (`94` kl., `adur=2.002000s`); `0` pośrednich plików audio |
| **3. `q3_cpu_stop`** | `CPU` (`STOP` `--cancel-after 6.0` → `--requeue`, `60` kl.) | Przerwanie: `status=cancelled` (`Anulowano`, `partials_locked=[]`, `window_closed=True`, `RUN3_CANCEL_EXIT=1`); ponowienie: **1/1 `done`** (`wall_s=24.0s`, `fps=3.16`, `partials_locked=[]`, `window_closed=True`, `RUN3_RETRY_EXIT=0`) | `out_1_001.mp4`: `hevc Main 10 3840x2160`, `nb_read_frames=60`, `vdur=2.002000s`, `aac LC` (`93` kl., `adur=1.984000s`); `out_1.mp4` z przerwanej próby bez `moov atom` (poprawnie niepromowany); `0` pośrednich plików audio |

- Nie zaobserwowano osieroconych procesów potomnych `ffmpeg.exe` ani blokad plików częściowych.

---

## 4. Testy ukierunkowane L6, provisioning, kontrola ABI i ścisły audyt GPL

1. **Ukierunkowany zestaw `pytest` z P10.59L6 (18 modułów):**
   - `test_p10_59l6_cpu_queue_lifecycle.py`, `test_p10_59l6_fonts_layout_and_apply.py`, `test_p10_59e2_generic_d3d11_rename_and_env.py`, `test_hud_source_rebind.py`, `test_nvidia_cut_frame_plan.py`, `test_amd_pipeline_watchdog.py`, `test_runtime_release_provisioning.py`, `test_ffmpeg_gpl_pins.py`, `test_user_data_isolation.py`, `test_pytest_config_isolation.py`, `test_p10_58a_msix_store_compatibility.py`, `test_sfx_build_reproducibility.py`, `test_p10_59l_license_compliance.py`, `test_hud_provider_lifetime_r1.py`, `test_temp_dir_lifecycle.py`, `test_export_queue_lifecycle.py`, `test_export_queue_scheduler_lifecycle.py`, `test_queue_counters_and_snapshot.py`.
   - Pierwsze uruchomienie: **`148 passed, 1 failed`** (`tests/test_hud_provider_lifetime_r1.py::test_sync_change_and_parallel_clear_during_active_export`) — błąd `UnicodeDecodeError` w wątku czytającym `subprocess.run(..., text=True)` w powłoce z trybem UTF-8 przy odbiorze polskich znaków cp1250 (`0xbf`) z procesu potomnego `python -s -E -B`.
   - Ponowne uruchomienie `tests/test_hud_provider_lifetime_r1.py` z `PYTHONUTF8=0`: **`11 passed in 32.29s`** (`EXIT=0`).
2. **Dodatkowe testy ABI Generic, `live_mux` oraz opcji `libmpv`:**
   - `tests/test_generic_d3d11_abi_compat.py`, `tests/test_amd_live_mux_audio_finalization.py`, `tests/test_mpv_hdr_preview_options.py`, `tests/test_mpv_hwdec.py`: **`42 passed, 1 skipped in 13.47s`** (`EXIT=0`; 1 test sprzętowy pominięty z uwagi na brak GPU innego producenta na stanowisku).
3. **Provisioning i kontrola ABI (`runtime_dist_check.py`):**
   - `py -3.14 tools\provision_runtime.py --check`: **`provision: OK`** (`EXIT=0`).
   - `py -3.14 tools\runtime_dist_check.py <REPO_ROOT> --dev-tree --load-intel`: **`runtime_dist_check: OK`** (`ok: true`, `manifest_files_checked: 27`, `native_imports_checked: 32`, `problems: []`, `intel_load: {loaded: true, missing_exports: []}`, `EXIT=0`).
4. **Ścisły audyt GPL (`tools/create_corresponding_source_archives.py` bez `--audit-only`):**
   - Na commicie `57e6f969` (`EXIT=0`): `ready_for_gpl_binary_release: true`, `blocked_binaries: []`, `blocked_assets: []`.
   - Po commicie **`6142f7005e054464775b93e25e0976ee608eb8bb`** (`EXIT=0`): **`ready_for_gpl_binary_release: true`**, `blocked_binaries: []`, `blocked_assets: []`, `source_archive`: `SportCamHUD-1.18.0-6142f70-source.zip` (`5868` plików, `95 988 601` B, SHA-256: `14322532f1cf0b710e061223ab7f4ab4eacad355c1abdc4cb599e81cf43c592f`).

---

## 5. Weryfikacja niezmienionych pinów FFmpeg, `libmpv` i 7 bibliotek `SC_H`

Wszystkie piny na dysku są niezmienione i zgodne z `SOURCE_PROVENANCE_MANIFEST.json` oraz `runtime/generic/ffmpeg_runtime_manifest.json`:

| Składnik | Rozmiar [B] | SHA-256 |
|---|---:|---|
| `runtime/common/ffmpeg/ffmpeg.exe` | 47 075 840 | `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` |
| `runtime/common/ffmpeg/ffprobe.exe` | 46 894 592 | `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` |
| `runtime/generic/bin/avcodec-63.dll` | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` |
| `runtime/generic/bin/avformat-63.dll` | 2 649 088 | `7f33dd9bb97061f062fd2459566bca8a1298718e8d00eb262a312581793b88f4` |
| `runtime/generic/bin/avutil-61.dll` | 2 033 664 | `2a2bb7a1bb0ece9c950176f9339175341466e97fb4b6fddbf7df1a77b0a29dd1` |
| `runtime/generic/bin/swresample-7.dll` | 144 384 | `b44091aa94607a415f479b05ef96826446500d572e4b5830d45bd24e5f22e44d` |
| `runtime/generic/bin/swscale-10.dll` | 1 757 696 | `5e426dc9c43489c26cbba7891b0e39c6131bbf6caf30c165d52a5485a6b3a556` |
| `runtime/generic/bin_pascal/avcodec-63.dll` | 30 998 528 | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` |
| `runtime/generic/bin_pascal/avformat-63.dll` | 2 643 456 | `32ac9f429c6a65937c8e5481e1e01ab3c0ba3a17b5a454e18b385a57bacffe18` |
| `runtime/generic/bin_pascal/avutil-61.dll` | 1 985 024 | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` |
| `runtime/generic/bin_pascal/swresample-7.dll` | 143 872 | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` |
| `runtime/generic/bin_pascal/swscale-10.dll` | 1 756 160 | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` |
| `libmpv-2.dll` | 64 693 248 | `1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2` |
| `runtime/amd/bin/sc_h_amd_native.dll` | 323 584 | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` |
| `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | 685 568 | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` |
| `runtime/generic/bin/sc_h_trackup_rotate.dll` | 15 872 | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` |
| `runtime/nvidia/bin/sc_h_nvenc_native.dll` | 4 033 478 | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` |
| `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | 1 780 736 | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` |
| `runtime/intel/bin/sc_h_intel_native.dll` | 283 136 | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` |
| `runtime/generic/bin/sc_h_d3d11_generic.dll` | 116 736 | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` |
| `telemetry_parser.cp314-win_amd64.pyd` | 5 854 720 | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` |

---

## 6. Paczka transferowa dla RTX, Surface i DELLUCK

Przygotowano w katalogu `<DEV_ROOT>\SportCamHUD-P10.59L7a-transfer` (widocznym na komputerach domowych jako `Z:\SportCamHUD-P10.59L7a-transfer`):

- **`SportCamHUD-origin-to-6142f70.bundle`** (`197 486` B, SHA-256: `bd777dbd80b0588a14a94000ba52099981d9466bf2bac7a91e758abefb57b8a5`)
  - Zawiera `refs/heads/main` i `HEAD` → `6142f7005e054464775b93e25e0976ee608eb8bb` (wymaga bazy `origin/main` `248dee8de090065091b5cf8d92ae19bc2bf95b7b`); `git bundle verify` OK.
- **`P10_59L7a_incremental_code_only.zip`** (`274 815` B, SHA-256: `98ad1b4e6178dca34b373aaf9f5a75dc1a2ae537261cd8c3dae87c1fad9d7c95`)
  - Zawiera wyłącznie `20` zmienionych plików kodu od `347ac1e` do `6142f70` (`19` plików z L6 + `tests/test_nvidia_qp_stats.py`), bez niezmienionych bibliotek `DLL`/`PYD`/FFmpeg/`libmpv`, bez prywatnego `def_layout.json` i bez prywatnych fontów.
- **`Apply_P10_59L4_Validation.ps1`** (`17 782` B, SHA-256: `bf919ed4278bb266a61b8060ae11d0fa58bbdb3100a206031054fab4c0124258`)
- **`SHA256SUMS.txt`** (`304` B)

---

## 7. Ograniczenia, ryzyka i status końcowy

- **Status na stanowisku AMD:** **`PASS`** (kolejka `Generic <-> CPU`, `CPU` z wycięciami A/B, `CPU STOP` + ponowienie, `LIVE MUX`, zachowanie danych użytkownika, provisioning, kontrola ABI oraz ścisły audyt GPL).
- **Pozostałe kroki przed wydaniem `1.19.0` (poza zakresem tego etapu):**
  1. Test A/B/A CUDA 1080p na RTX 5070 Ti (`tools/rtx_cuda_aba_diag.py`) oraz walidacja P10.59L6/L7a na RTX 5070 Ti i Surface.
  2. Ponowne uruchomienie `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export` na stanowisku NVIDIA (P400 / RTX).
  3. Ewentualne doprecyzowanie `encoding="utf-8", errors="replace"` w `tests/test_hud_provider_lifetime_r1.py` dla powłok uruchamianych z `PYTHONUTF8=1`.
  4. Docelowe podbicie `APP_VERSION`, budowa pakietów EXE/MSIX `1.19.0` oraz końcowe wypchnięcie `main`.
