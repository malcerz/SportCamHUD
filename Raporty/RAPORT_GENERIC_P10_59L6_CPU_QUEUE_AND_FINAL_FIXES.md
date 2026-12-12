# SportCamHUD — P10.59L6: naprawa kolejki CPU i końcowe poprawki przed `1.19.0`

- **Data:** 2026-12-12
- **Katalog bazowy:** `<REPO_ROOT>` (`SportCamHUD-generic`)
- **Minimalny wymagany commit wejściowy:** `347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`
- **Nowy lokalny commit na `main`:** **`57e6f969a643113292497802f55710b5a908ead3`** *(lokalny, niewypchnięty przed pełną walidacją stanowisk; `origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`)*
- **`APP_VERSION`:** `1.18.0` *(niezmieniona)*
- **Środowisko walidacyjne tego etapu:** Windows x64, Python `3.14.7`, obecne GPU na hoście: `Intel(R) UHD Graphics 730` + `NVIDIA Quadro P400` *(brak fizycznego GPU AMD oraz RTX 5070 Ti na tym stanowisku)*
- **Paczka przyrostowa (tylko kod, bez niezmienionych bibliotek):** `dist/P10_59L6_incremental_code_only.zip` (`19` plików, `270 819` B, SHA-256: `e026282c8756d5a935ff52e9a48075e39f608d9304cca62f839557c50be6e034`)

---

## 1. Przyczyna błędu kolejki CPU (`src/prepared_native_hud.py:37`)

Analiza raportu L3 oraz kodu cyklu życia przygotowanej telemetrii wykazała dwie powiązane przyczyny usterki:

1. **Zatrzymanie w `_HUD_DATA_STORE` zamkniętego widoku eksportu (`export_provider`) z wyczyszczonym `cache=None`:**
   - W `src/prepared_hud_frames.py` jedynym miejscem ustawiającym `self.cache = None` jest `PreparedHUDFrameProvider._cleanup_locked()` (wywoływane po `.cleanup()`).
   - Słownik `_HUD_DATA_STORE` w `src/ffmpeg/intel_native_exporter.py` przechowywał wspólny obiekt `data = {"provider": base_provider, "export_provider": export_view, ...}`.
   - Po zakończeniu wcześniejszego zadania lub przejściu między zadaniami wywołania `.cleanup()` na widoku z wycięciami (`src/gui/qt/_mixins/render_mixin.py`, `src/gui/qt/_mixins/project_mixin.py` — dodatkowo z warunkiem `elif old_export is None:`, który przy powrocie do bazowego `provider` nie aktualizował `_prepared_hud_export_provider` — oraz `src/gui/qt/controller.py`) zamykały obiekt `export_provider` (`_closed = True`, `cache = None`, usunięcie jego katalogu TEMP z `nvidia_states.bin`), pozostawiając jednak referencję do tego zamkniętego `export_provider` wewnątrz `_HUD_DATA_STORE`.
   - Dodatkowo `is_hud_data_candidate_compatible()` odczytywał `cand_ctx.get("cut_regions")` zamiast `layout["cut_regions"]`, a zarówno trafienia dokładne (`_HUD_DATA_STORE.get(fingerprint)` w `prepare_intel_hud_data`, `prepared_intel_hud_data` oraz `src/prepared_hud_process.py::_prepare_in_process`), jak i ścieżki reużycia kandydatów nie weryfikowały żywotności `provider` / `export_provider`.
   - Przy kolejnym zadaniu po `QUEUE RESTORE` z `sources_reloaded=False`, `project_mixin._hud_data_readiness()` otrzymywał `export_provider is not provider` w stanie zamkniętym (`native_states_ready(export_provider) == False`) i wywoływał `prepare_native_states(export_provider)`, co w `src/prepared_native_hud.py:37` (`provider.cache.static.gps_track`) kończyło się nieobsłużonym `AttributeError: 'NoneType' object has no attribute 'static'` jeszcze przed startem wątku roboczego — wywołując timeout watchdoga `Render worker did not start`.

2. **Kolejność aktualizacji GUI przed sprawdzeniem gotowości w kolejce (`src/gui/qt/tabs/render_tab.py`):**
   - `_show_job_settings_in_gui(job)` wywoływane było dopiero w `_launch_queue_job()`, już po `ctrl.export_readiness_state()`. Przy przejściu `Generic -> CPU` `cmb_encoder` w momencie wywołania `export_readiness_state()` nadal wskazywał poprzedni enkoder zamiast `cpu`.

---

## 2. Zakres poprawek

Zamiast przechwytywania wyjątków czy podstawiania pustego GPS naprawiono cały cykl życia przygotowanych danych HUD bez ponownego odczytu FIT/GPX/GPMF:

- `src/prepared_native_hud.py`:
  - Dodano `_provider_closed(provider)`; w `prepare_native_states()` weryfikacja zamkniętego providera lub `cache is None` jawnie podnosi `HUDProviderClosed` (podklasa `HUDNotReady`, nigdy `AttributeError` ani ukrywanie pustych danych).
  - `derive_native_states()`, `derive_cut_native_states()` i `native_states_ready()` jawnie respektują stan zamknięcia providera.
- `src/ffmpeg/intel_native_exporter.py` i `src/prepared_hud_process.py`:
  - Dodano `_provider_is_alive()`, `detach_hud_export_provider()` (odłącza czyszczony widok wycięć od `_HUD_DATA_STORE` z zachowaniem żywego bazowego `provider`) oraz `_ensure_data_export_provider()` (zawsze gwarantuje żywy `provider` i spójny z bieżącymi `cut_regions` żywy `export_provider`, wyliczany przez `prepare_export_view()` bez ponownego odczytu telemetrii FIT/GPX/GPMF).
  - Trafienia `_HUD_DATA_STORE` w `prepare_intel_hud_data()`, `prepared_intel_hud_data()` i `_prepare_in_process()` nigdy nie zwracają zamkniętego providera (martwe wpisy są usuwane ze sklepu).
- `src/gui/qt/_mixins/project_mixin.py`, `src/gui/qt/_mixins/render_mixin.py`, `src/gui/qt/controller.py`:
  - Wywołania `.cleanup()` na widoku eksportu poprzedzono `detach_hud_export_provider()`.
  - W `project_mixin._hud_data_readiness()` zastąpiono `elif old_export is None:` pełną gałęzią `else:`, aby powrót do pełnego `provider` aktualizował `_prepared_hud_export_provider` i sprzątał zbędny stary widok.
- `src/gui/qt/tabs/render_tab.py`:
  - Przeniesiono `_show_job_settings_in_gui(job)` przed `ctrl.export_readiness_state()` w `_dispatch_queue_job_render()` oraz `_on_export_readiness_changed()`, z przywracaniem GUI (`_restore_gui_after_queue_job()`) w gałęziach zablokowanych/błędnych/anulowanych.
- `tests/test_p10_59e2_generic_d3d11_rename_and_env.py`:
  - Zaktualizowano `test_ffmpeg_shared_dll_hashes_unchanged()` do aktualnego manifestu `runtime/generic/ffmpeg_runtime_manifest.json` oraz pełnych przypiętych SHA-256 i rozmiarów wszystkich 5 współdzielonych DLL FFmpeg GPL P10.59L3 (bez osłabiania asercji).
- `src/config_paths.py`, `src/msix_runtime.py`, `src/gui/qt/tabs/load_tab.py`, `tools/user_data_isolation.py`, `tools/sfx_launcher/SportCamHUDLauncher.cs`, `tests/test_p10_58a_msix_store_compatibility.py`:
  - Oddzielono szablon dystrybucyjny `distribution_layout_path()` (`<APP_ROOT>/def_layout.json`) od zapisywalnego układu użytkownika `default_layout_path()` (`%LOCALAPPDATA%\SportCamHUD\config\def_layout.json` dla instalacji niezapakowanych i `Store\config\def_layout.json` dla MSIX; z zachowaniem `SC_H_CONFIG_DIR`/`TELEM_CONFIG_DIR` oraz jawnych ścieżek testowych).
  - Rozszerzono migrację GitHub -> Store o lokalny `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json` i `presets\`, a w instalatorze SFX / AutoUpdate (`PreserveExtraSubtree`) dodano ochronę prywatnych grafik użytkownika w `wzor/` oraz `fonts/` (poza plikami dystrybucyjnymi z manifestu jak `wzor/rower_ico.png`).
- `tools/Apply_P10_59L4_Validation.ps1`:
  - Ujednolicono provisioning app-local DLL (`msvcp140.dll`, `vcruntime140.dll`, `vcruntime140_1.dll`, `python/python3*.dll`) zarówno dla `-CloneFresh`, jak i istniejących checkoutów w trybie offline (lokalne zaufane źródła, weryfikacja PE x64 `0x8664`, ważny podpis Authenticode Microsoft / Python Software Foundation, weryfikacja SHA-256 przed i po kopii, migracja/kopia zapasowa danych użytkownika bez `reset --hard`/`clean`, obsługa `--archive-legacy`).
- `tools/rtx_cuda_aba_diag.py` oraz flaga `--resolution` w `tools/nvidia_short_real_export.py`:
  - Przygotowano kontrolowany skrypt A/B/A (`300` klatek `1080p`, `legacy_cuda`, lokalny dysk bez SMB) z rozbiciem etapów i analizą rate control.

---

## 3. Wyniki testów i weryfikacji

### A. Kanoniczny harness kolejki (`tools/queue_restart_harness.py`, `60` klatek na zadanie)

Wszystkie scenariusze uruchomiono w odizolowanych katalogach roboczych z pełnym GUI Qt i `LIVE MUX` (`0` pośrednich plików audio, `0` błędów `Render worker did not start`, `0` `AttributeError`, `window_closed: true`, `partials_locked: []`):

| Scenariusz | Kolejność zadań | Wynik i metryki | Weryfikacja `ffprobe` i audio |
|---|---|---|---|
| **1. `q_mixed_tel` (z telemetrią `GX020079.MP4` + `.fit`)** | `Generic -> CPU -> Generic -> CPU -> CPU` | **5/5 `done`** (`wall_s=80.4s`), `Generic`: `11.01`/`11.10` FPS, `CPU`: `3.06`/`3.15`/`2.99` FPS | `out_1..out_5`: `hevc 3840x2160`, `60` kl., `vdur=2.002s`, `aac dur=1.984s`, `0` plików audio |
| **2. `q_notel` (bez telemetrii `PotracenieLOW1.mp4`)** | `Generic -> CPU -> CPU` | **3/3 `done`** (`wall_s=10.4s`), `Generic`: `38.11` FPS, `CPU`: `29.40`/`31.35` FPS | `out_1..out_3`: `hevc 720x576`, `60` kl., `vdur=2.002s`, brak ścieżki audio w źródle |
| **3. `q_stop_retry` / `q_stop_mid` (`STOP` + ponowienie CPU)** | `CPU` (`--cancel-after 1.2` / `--cancel-after 6.0` -> `--requeue`) | Przerwanie czyste: `cancelled` (`fps=6.57` w próbie w trakcie renderu, `partials_locked=[]`); ponowienie: **`done`** (`fps=3.11`/`3.17`) | `out_1` / `out_1_001`: `hevc 3840x2160`, `60` kl., `vdur=2.002s`, `aac dur=1.984s` |
| **4. `q_cuts` (wycięcia A/B + przejście `cut -> uncut -> cut`)** | `Generic (0.4:0.8) -> CPU (0.3:0.7, 1.1:1.4) -> CPU (uncut) -> CPU (0.2:0.5)` | **4/4 `done`** (`wall_s=71.8s`), `Generic`: `11.29` FPS, `CPU`: `3.06`/`3.16`/`3.03` FPS | `out_1..out_4`: `hevc 3840x2160`, `60` kl., `vdur=2.002s`, `aac dur=2.002s`/`1.984s`, `0` plików audio |

### B. Potwierdzenie CPU `libx264` i `libx265`

- `query_backend_capabilities(force_refresh=True)` przez `runtime/common/ffmpeg/ffmpeg.exe`: `cpu_available=True`, `cpu_codecs=['libx265', 'libx264']`.
- Eksporty CPU w powyższych kolejkach potwierdziły pełny pipeline aplikacji z `libx265` (`hevc`, `Main 10`, `3840x2160`).
- Próba `libx264` (`60` klatek na `GX020079.MP4` przez `runtime/common/ffmpeg/ffmpeg.exe`): `EXIT=0`, `h264`, `60` klatek, `2.002s`, audio `aac` skopiowane strumieniowo.

### C. Ukierunkowany zestaw `pytest` (po finalnych poprawkach kodu)

Uruchomiono wyłącznie ukierunkowane moduły testowe (zmodyfikowane moduły, kolejka, lifecycle HUD, watchdogi, provisioning, izolacja, separacja layoutów/fontów, SFX, zgodność licencji GPL):

- **Wynik:** **`274 passed in 81.94s (0:01:21)`** (`EXIT_CODE=0`), w tym:
  - `tests/test_p10_59l6_cpu_queue_lifecycle.py` (`5 passed`) — reprodukcja zamkniętego `export_provider`, brak ponownego odczytu telemetrii, przypadek z telemetrią i bez telemetrii, kolejność `_show_job_settings_in_gui`,
  - `tests/test_p10_59l6_fonts_layout_and_apply.py` (`4 passed`) — izolowane zachowanie prywatnego fontu użytkownika (`Digital-7 Mono PL`) podczas nadpisania dystrybucyjnego `def_layout.json` do `Arial`, brak dystrybucyjnych plików `Digital-7`, migracja MSIX z `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`, aktualizacja SFX z zachowaniem prywatnego layoutu/presetów/grafik/fontów, działanie `Apply_P10_59L4_Validation.ps1` w trybach istniejącego checkoutu oraz `-CloneFresh`,
  - `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` (`14 passed`),
  - pozostałe testy kolejki, cyklu TEMP, `hud_source_rebind`, `nvidia_cut_frame_plan`, `amd_pipeline_watchdog`, `runtime_release_provisioning`, `ffmpeg_gpl_pins`, `test_user_data_isolation`, `test_pytest_config_isolation`, `test_p10_58a_msix_store_compatibility`, `test_sfx_build_reproducibility`, `test_p10_59l_license_compliance`.

---

## 4. Potwierdzenie zachowania prywatnych fontów i grafik

- Dystrybucyjny `def_layout.json` pozostaje szablonem do odczytu; aplikacja odczytuje i zapisuje aktywny układ użytkownika wyłącznie w `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json` (lub w `Store\config\def_layout.json` dla MSIX), a presety użytkownika w `%LOCALAPPDATA%\SportCamHUD\presets\`.
- Zweryfikowano testami na izolowanych danych:
  1. Aktualizacja szablonu dystrybucyjnego z przywróceniem `"font": "Arial"` nie zmienia prywatnego układu użytkownika ani presetów.
  2. Instalator SFX / AutoUpdate zachowuje `def_layout.json`, prywatne presety w `presets/`, dodatkowe grafiki użytkownika w `wzor/` oraz prywatne fonty w `fonts/`, jednocześnie aktualizując zasoby dystrybucyjne (w tym kanoniczną ikonę `wzor/rower_ico.png`).
  3. Skrypt `Apply_P10_59L4_Validation.ps1` przed aktualizacją tworzy kopię zapasową i migruje lokalnie zmodyfikowany `def_layout.json` do `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`, przywracając ewentualne dodatkowe pliki w `presets/`, `wzor/` i `fonts/`.
  4. Rzeczywiste presety, kolejka oraz lokalny zmodyfikowany `def_layout.json` w `<REPO_ROOT>` nie zostały naruszone ani usunięte.
  5. Żaden plik fontu `Digital-7` nie jest dystrybuowany w repozytorium ani paczce przyrostowej.

---

## 5. Diagnostyka CUDA 1080p na RTX 5070 Ti (przygotowanie testu A/B/A)

Wstępna inspekcja parametrów rate control emitowanych przez aplikację (`src/ffmpeg/nvidia_config.py::resolve_nvenc_ffmpeg_params` + `src/ffmpeg/command_builder.py::append_bitrate_args`) dla profilu `hevc_main10`, `P1`, target `40M` wykazała faktyczną listę argumentów przekazywaną do `ffmpeg.exe`:

```text
['-c:v', 'hevc_nvenc', '-preset', 'p1', '-tune', 'hq', '-rc', 'vbr', '-cq', '24', '-profile:v', 'main10', '-b:v', '40M', '-maxrate', '40M', '-bufsize', '80M']
```

Jednoczesne podanie `-rc vbr` i `-cq 24` ogranicza jakość do stałego celu CQ=24 (co dla spokojnego 1080p może skutkować przepływnością ~`10.95 Mbps` mimo `-b:v 40M`), natomiast użycie `runtime/common/ffmpeg/ffmpeg.exe` (`9.0.1-SportCamHUD-P10.59L3`, `--enable-cuda-llvm --nvccflags='--cuda-gpu-arch=sm_61 -O2'`) vs wcześniejszy FFmpeg Gyan wymaga kontrolowanego pomiaru A/B/A przed wyciąganiem wniosków.

### Instrukcja wykonania testu A/B/A na RTX 5070 Ti

1. Zastosuj lokalnie paczkę przyrostową `dist/P10_59L6_incremental_code_only.zip` na stanowisku RTX przy użyciu `tools/Apply_P10_59L4_Validation.ps1` (bez trwałej podmiany katalogu `runtime/`).
2. Przygotuj materiał testowy na **lokalnym szybkim dysku SSD/NVMe** (skrypt celowo odrzuca ścieżki UNC/SMB).
3. Wskaż ścieżkę do referencyjnego `ffmpeg.exe` z poprzedniego wydania Gyan (`--gyan-ffmpeg`) — skrypt wykorzystuje istniejący mechanizm `SC_H_NVIDIA_FFMPEG_EXE` w `src/runtime_paths.py` bez modyfikacji `runtime/`:

```powershell
py -3.14 tools\rtx_cuda_aba_diag.py C:\_DIAG\rtx_cuda_aba ^
    --video C:\LocalMedia\VID_1080p_lub_4K.mp4 ^
    --fit C:\LocalMedia\activity.fit ^
    --gyan-ffmpeg C:\Tools\ffmpeg-gyan\bin\ffmpeg.exe ^
    --frames 300 --resolution 1080p --codec hevc_main10 --quality P1 --bitrate 40M
```

4. Skrypt wykona kolejno **A1 (Gyan) -> B (SportCamHUD GPL L3) -> A2 (Gyan)** na identycznym przypiętym layoucie, współdzielonym cache i kodzie aplikacji (`tools/nvidia_short_real_export.py --backend legacy_cuda`), a w etapie `stage_breakdown_aba` rozdzieli czasy i FPS dla:
   - `1_nvdec_decode_only` (sam dekoder NVDEC),
   - `2_nvdec_plus_scale_cuda` (NVDEC + `scale_cuda`),
   - `3_nvdec_scale_hwupload_overlay_cuda_no_nvenc` (NVDEC + `scale_cuda` + transfer tekstur `hwupload_cuda` + `overlay_cuda` bez NVENC),
   - `4a_full_cuda_nvenc_app_rc_vbr_cq24` (pełny potok CUDA + NVENC z `-rc vbr -cq 24 -b:v 40M`),
   - `4b_full_cuda_nvenc_pure_vbr_no_cq` (pełny potok CUDA + NVENC z czystym `-rc vbr -b:v 40M` bez `-cq 24`),
   - plus pełne czasy aplikacji (`frame_render_seconds`, `hud_compose_seconds`, `finalization_seconds`, `mux_seconds`) i odczyt `ffprobe` w `rtx_cuda_aba_report.json`.

---

## 6. Piny binarne, weryfikacja dystrybucji oraz ścisły audyt GPL

### A. Niezmienione piny (`SOURCE_PROVENANCE_MANIFEST.json`, `APP_VERSION='1.18.0'`)

- `runtime/amd/bin/sc_h_amd_native.dll`: `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56`
- `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd`: `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1`
- `runtime/generic/bin/sc_h_trackup_rotate.dll`: `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077`
- `runtime/nvidia/bin/sc_h_nvenc_native.dll`: `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b`
- `runtime/nvidia/bin/sc_h_nvenc_p400.dll`: `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0`
- `runtime/intel/bin/sc_h_intel_native.dll`: `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa`
- `runtime/generic/bin/sc_h_d3d11_generic.dll`: `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`
- `runtime/common/telemetry/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd`: `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2`
- `libmpv-2.dll`: `1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2`
- `runtime/generic/ffmpeg_runtime_manifest.json` (`avcodec-63.dll` `3865939b...`, `avformat-63.dll` `7f33dd9b...`, `avutil-61.dll` `2a2bb7a1...`, `swresample-7.dll` `b44091aa...`, `swscale-10.dll` `5e426dc9...`) — bez zmian.

### B. Kontrole provisioningu, runtime i ścisła bramka GPL (po commicie `57e6f969`)

- `py -3.14 tools\provision_runtime.py --check`: **`provision: OK`**
- `py -3.14 tools\runtime_dist_check.py <REPO_ROOT> --dev-tree --load-intel`: **`runtime_dist_check: OK`** (`ok: true`, `manifest_files_checked: 27`, `native_imports_checked: 32`, `problems: []`, `intel_load: {loaded: true, missing_exports: []}`)
- `py -3.14 tools\create_corresponding_source_archives.py` (tryb ścisły bez `--audit-only` na commicie `57e6f969a643113292497802f55710b5a908ead3`):
  - **`ready_for_gpl_binary_release`: `true`**
  - **`blocked_binaries`: `[]`**
  - **`blocked_assets`: `[]`**
  - `source_archive`: `SportCamHUD-1.18.0-57e6f96-source.zip` (`5868` plików, `95 988 473` B, SHA-256: `d347afd2c33fd1fb88853d18da9317890fcf04f189a530919423bd918329a04e`)

---

## 7. Pozostałe blokery wydania `1.19.0`

1. **Wykonanie testu A/B/A CUDA 1080p na RTX 5070 Ti (`tools/rtx_cuda_aba_diag.py`)** i rozstrzygnięcie przyczyny niskiego FPS (`15.13`/`10.10`/`9.67`) oraz faktycznego bitrate (`10.95 Mbps` przy celu `40M`, w tym potwierdzenie udziału `-cq 24` w `resolve_nvenc_ffmpeg_params` vs `clang/cuda-llvm sm_61` P10.59L3).
2. **Walidacja poprawki kolejki CPU, nowego `Apply_P10_59L4_Validation.ps1` i separacji układu na pozostałych stanowiskach** (`RTX 5070 Ti`, `Surface Iris Xe`, stanowisko `AMD` oraz `Quadro P400` dla `bin_pascal`).
3. **Obsługa własnych ikon Lean w `NVIDIA Native`** (celowo odłożona poza zakres P10.59L6).
4. **Finalne podbicie wersji, zbudowanie i weryfikacja docelowych pakietów wydaniowych EXE / MSIX `1.19.0`** po zamknięciu punktów 1–3 i końcowym wypchnięciu `main`.
