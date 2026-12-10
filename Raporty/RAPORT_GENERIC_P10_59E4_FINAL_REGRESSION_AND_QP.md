# SportCamHUD — P10.59E4: średnie QP Generic i końcowy audyt regresji

- **Data:** 2026-12-10
- **Stanowisko walidacyjne:** `GMCTECR7` — `AMD Ryzen 7 7730U with Radeon Graphics`, `AMD Radeon (TM) Graphics` (`PCI\VEN_1002&DEV_15E7`, sterownik `31.0.21925.1001`), Windows 11 (`Build 26300`), Python `3.14.7` x64
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / commit początkowy → końcowy:** `main` (`3e09054c219132ca0a075d642a2c88d38f10a49d` → **`248dee8de090065091b5cf8d92ae19bc2bf95b7b`**, wypchnięty na `origin/main`)
- **Wersja aplikacji (`src/version.py`):** `APP_VERSION = '1.18.0'` *(bez zmian)*
- **Raporty referencyjne:** `RAPORT_GENERIC_P10_59E3_FINAL_SC_H_AUDIT.md`, `RAPORT_GENERIC_P10_59E3A_VALIDATION_DELLUCK.md`, `RAPORT_GENERIC_P10_59E3A_VALIDATION_SURFACEMAL.md`, `RAPORT_GENERIC_P10_59E3A_VALIDATION_GMCTECR7.md`
- **Status końcowy:** **PASS na stanowisku AMD 7730U** *(średnie QP Generic naprawione i potwierdzone na rzeczywistym eksporcie; 180/180 docelowych testów regresyjnych + 2/2 syntetyczne `test_skip_pauses_parity` PASS; izolacja runtime/testów naprawiona; 7/7 pinów DLL/PYD bez zmian; wydajność NVIDIA Quadro P400 rozdzielona i przygotowana do walidacji docelowej na `DELLUCK` — nie deklarowano PASS wydajności P400 bez uruchomienia na P400)*

---

## 1. Zabezpieczenie danych, aktualizacja i spójność środowiska

1. **Kopia zapasowa przed zmianami:** `<BACKUP_ROOT>` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `presets/`, `def_layout.json`, `git_status.txt`, `git_worktree.diff`, `HEAD.txt`).
2. **Synchronizacja repozytorium:** `git fetch origin` + `git merge --ff-only origin/main` na bazie `3e09054c219132ca0a075d642a2c88d38f10a49d` (bez `reset --hard` i `git clean`).
3. **Provisioning runtime:** `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`); ponowne `--check` po wszystkich pracach → `provision: OK` (`rc=0`).
4. **Weryfikacja nienaruszalności danych użytkownika po zakończeniu prac (SHA-256 vs backup):**
   - `app_preferences.json`: `B069E6861C3683CFC4CC1F4E45EED9B99E56CF0E752F7FC35AC0629F03CE89E5` (**match=True**)
   - `export_queue.json`: `737DD56FF10E9D7EB8F03FBA2E1143E610D70F37D0F03D2FAB5A53FD0B001AD7` (**match=True**)
   - `active_layout.json`: `47A7A28DE590AF6E5A3B5466B06D3276564F29837B85B857A179FFB8F67AD5ED` (**match=True**)
   - `def_layout.json`: `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3` (**match=True**)

---

## 2. Średnie QP w Generic D3D11 — przyczyna i wyniki poprawki

### Przyczyna braku średniego QP Generic
1. **`GenericD3D11Process._finish_pipeline` (`src/ffmpeg/generic_d3d11_exporter.py`):** odczytywał ze struktury natywnej `ScHGenericPipelineStats` pola `qp_samples`, `qp_min`, `qp_max`, `qp_sum`, lecz nie wyliczał `avg_qp = qp_sum / qp_samples` ani nie blokował raportowania przy `qp_samples <= 0` lub enkoderach AV1 (`QIndex`).
2. **`RenderMixin._render_pipeline` (`src/gui/qt/_mixins/render_mixin.py`):** po zakończeniu strumienia zbierał statystyki QP wyłącznie ze ścieżek Intel/AMD (`amf_stats` / `encoder_stats`), całkowicie pomijając `holder["generic_stats"]`. W rezultacie `avg_qp` nie trafiało do `ret_stats`, okna podsumowania (`_show_export_finished_popup`), logu eksportu (`src/export_log.py`), kolejki (`src/gui/export_queue.py`) ani końcowego stanu `RenderProgressState` w `RenderTab`.

### Zakres wdrożonej poprawki
- **`src/ffmpeg/export_stats.py`:**
  - Dodano `summarize_generic_qp_stats(stats)`: liczy `avg_qp = qp_sum / qp_samples` wyłącznie przez rzeczywistą liczbę próbek `qp_samples` (nigdy przez całkowitą liczbę klatek); zwraca `avg_qp=None`, `qp_min=None`, `qp_max=None` gdy `qp_samples <= 0`, `qp_sum <= 0.0` lub gdy enkoderem jest `av1_*` (`is_av1_quality_metric`).
  - Rozszerzono `resolve_render_avg_qp()` o odczyt `generic_stats.avg_qp`, zachowano ochronę `generation_id` z P10.59E1a oraz zabezpieczono porównanie `generation_id` przez `int(generation_id or 0)`.
- **`src/ffmpeg/generic_d3d11_exporter.py`:** `_finish_pipeline()` wywołuje `summarize_generic_qp_stats(self.stats)` i publikuje `avg_qp`, `qp_avg`, `qp_min`, `qp_max`, `qp_samples`, `quant_metric`, `quant_source` (lub `None` / flagę `is_av1`).
- **`src/gui/qt/_mixins/render_mixin.py`:** dodano `_merge_generic_qp_stats(ret_stats, holder)` wywoływane w `_render_pipeline()`, ujednolicono `_notify_queue` przez `resolve_render_avg_qp` oraz uzupełniono `emit_terminal_state` przy zakończeniu eksportu.
- **`src/gui/qt/tabs/render_tab.py` & `src/export_log.py`:** użycie `resolve_render_avg_qp()` w zakończeniu renderu oraz blokada zapisu zerowych/AV1 pól QP do logu.

### Walidacja rzeczywistym eksportem Generic D3D11 na AMD (`GMCTECR7`)
Krótki eksport przez kanoniczny harness (`tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py --video <MEDIA_DIR>/2026-11-02/GX010418.MP4 --fit <MEDIA_DIR>/2026-11-02/2026-11-02_14-55-08.fit --frames 60 --encoder generic --bitrate 40M --preview on`):
- **Statystyki natywne (`generic_stats.json`):** `encoder_name=amf_native`, `adapter='AMD Radeon (TM) Graphics'`, `frames_encoded=60`, `qp_samples=60`, `qp_sum=1402.0`, `qp_min=13`, `qp_max=28`, **`avg_qp=23.366666666666667`** (`1402.0 / 60`).
- **Statystyki sesji (`export_stats.json`):** `avg_qp=23.366666666666667`, `qp_min=13`, `qp_max=28`, `quant_source="generic_d3d11_native"`, `pipeline_fps=31.60`, `real_export_fps=13.62`, `total_wall_seconds=6.66`, `render_worker_alive_at_end=false`.
- **Log eksportu (`export.log`):** `avg_qp: 23.366666666666667`, `qp_min: 13`, `qp_max: 28`, `quant_source: generic_d3d11_native`.
- **Okno podsumowania (`gui_error_dialogs[0]` `"Eksport zakończony"`):** **`Średnie QP: 23.4`**.
- **Kolejka eksportu (`ExportQueue.notify_render_done` z `export_stats.json`):** **`average_qp=23.366667`** (identyczne z `resolve_render_avg_qp` i `1402.0 / 60`).
- **Nienaruszone parametry i kontener:** VBR `PEAK_CONSTRAINED_VBR` (`target=40000`, `max=50000`, `vbv=80000 kbit`), `hevc` Main 10 `yuv420p10le`, `bt2020/arib-std-b67/bt2020nc` (`color_range=pc`, obrót `-180`/`180`), HUD `full` (`16` prostokątów, `17/34` wskaźników aktywnych), monotoniczne `PTS`/`DTS` (`60` pakietów wideo, `first_pts=0`, `last_pts=59059`), `[GENERIC D3D11 LIVE MUX] audio=copy ... [LIVE MUX] exit=0` (AAC stereo 48 kHz), `ffmpeg -v error -xerror -f null -` → `rc=0`, `0` pośrednich plików audio.
- **Przypadek braku próbek (`qp_samples=0`) i AV1 (`av1_*`):** zweryfikowane przez `tests/test_p10_59e4_generic_avg_qp.py` (w tym `GenericD3D11Process._finish_pipeline` + `_merge_generic_qp_stats` + log + popup + status + kolejka) — brak `0.0`, brak wartości z konfiguracji, zachowana ochrona E1a.

---

## 3. Rozdzielenie testu Pascal QP i przygotowanie porównania A/B (`DELLUCK`)

W `tests/test_nvidia_qp_stats.py`:
- Usunięto zakodowaną ścieżkę FIT (`D:\GoPro\...`) na rzecz `tests/media_paths.py` (`media_paths.require(media_paths.hlg(need_fit=True))`) oraz naprawiono przesłanianie zmiennej `tmp_path`.
- Rozdzielono kontrakty:
  - **Kontrakt A (`test_qp_stats_real_4k_export`):** `120` klatek; weryfikuje wyłącznie poprawność eksportu, kontenera MP4, CSV próbek QP, logów, `ScHCompressionStats` i `avg_qp` bez mieszania z bramką czasu całego procesu.
  - **Kontrakt B (`test_pascal_real_4k_export_performance`):** `300–600` klatek (domyślnie `300`, sterowane `SC_H_PASCAL_PERF_FRAMES`), rozdziela czasy `prep_s`, `startup_s`, `frame_render_s`, `finalization_s`, `total_wall_s` i utrzymuje rygorystyczny próg **`> 25.0 FPS`** zarówno dla `pipeline_fps`, jak i dla całkowitego `wall_fps`.
- Dodano skrypt porównawczy **`tools/pascal_qp_perf_ab_probe.py`** porównujący w izolowanych procesach potomnych wersję bazową (`--baseline-ref 644463f` lub `--baseline-repo`) oraz bieżący kod na identycznym materiale, layoucie, cache kafelków i parametrach 4K HEVC P3 40M.

### Instrukcja końcowego testu na `DELLUCK` (Quadro P400 + UHD 730)
1. Zaktualizować repozytorium: `git fetch origin` i `git merge --ff-only origin/main` (wymagany commit `248dee8de090065091b5cf8d92ae19bc2bf95b7b`) oraz zsynchronizować runtime `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app`.
2. Ustawić dopasowaną parę mediów:
   - `SC_H_TEST_MEDIA_HLG=<ścieżka_wideo_HLG.MP4>`
   - `SC_H_TEST_MEDIA_HLG_FIT=<dopasowany_plik.fit>`
3. Uruchomić testy NVIDIA/Pascal:
   - `py -3.14 -m pytest -v tests/test_nvidia_qp_stats.py`
   - `py -3.14 -m pytest -v tests/test_p10_54e_pascal_native_and_generic_gpu.py tests/test_single_pass_gpmf_and_dll_isolation.py`
4. Uruchomić kontrolowany pomiar porównawczy A/B (300 klatek, identyczny cache i layout):
   - `py -3.14 tools/pascal_qp_perf_ab_probe.py --baseline-ref 644463f --frames 300 --video "$env:SC_H_TEST_MEDIA_HLG" --fit "$env:SC_H_TEST_MEDIA_HLG_FIT"`
5. Potwierdzić w raporcie dla `DELLUCK`, czy `wall_fps` oraz `pipeline_fps` przekraczają `25.0 FPS` w Kontrakcie B oraz porównać czasy `prep_s`/`startup_s`/`frame_render_s`/`finalization_s` względem bazy `644463f`.

---

## 4. Audyt długu testowego P10.59E3 vs wersja bazowa `644463f`

Wszystkie 20 modułów oznaczonych w P10.59E3 porównano w identycznym środowisku (`QT_QPA_PLATFORM=offscreen`, Python `3.14.7`) pomiędzy `HEAD` a odłączonym worktree commita `644463f` (sprzed migracji `SC_H`). **Wszystkie 20 modułów wykazało identyczny wynik pass/fail w obu wersjach (`0` regresji po migracji `SC_H`).**

### Rzeczywiste wcześniejsze błędy Pythona naprawione w P10.59E4
1. `src/render_telemetry_cache.py` + `src/render_preparation.py` — brakująca zmienna `telemetry = kwargs.get("telemetry")` w `get_or_build()` (`NameError` na trafieniu w cache dyskowym) oraz utrzymywanie otwartego uchwytu `np.memmap._mmap` blokującego nadpisanie pliku na Windows (`OSError [Errno 22]`). **Wynik po poprawce:** `tests/test_gui_freeze_dummy_cache_safety.py` → **10/10 passed** (poprzednio 9 passed, 1 failed).
2. `src/ffmpeg/intel_native_exporter.py` — `build_intel_hud_data` nie kopiowało głęboko `ctx["layout"]`, a `intel_hud_data_layout` przepuszczało klucze prywatne `_resolved_source` / `_source_fallback`. **Wynik po poprawce:** `tests/test_prepare_on_load_contract.py` → **27/27 passed** (poprzednio 26 passed, 1 failed).
3. `src/telemetry_states_fast.py` — brak zabezpieczenia przed `clip.absolute_start_dt is None` oraz `last_clip.absolute_start_dt is None` (dodano bezpieczny fallback na `float(clip.global_start_s)`). **Zweryfikowane nowym testem** `test_compute_fast_telemetry_states_handles_none_absolute_start_dt`; sam moduł `test_telemetry_states_rate_aware.py` wymaga lokalnie nieobecnych plików `Video/20260911.fit` i MP4.
4. `src/telemetry_active_time.py` + `src/indicators/frame_data.py` — `compute_activity_distance_and_avg_speed` przyjmuje opcjonalny `active_time_mapper` i klamruje `target_dt` na interwałach pauz zgodnie z `_vectorize_distance`. **Wynik:** `tests/test_skip_pauses_parity.py -k "not test_real_fit_activity_parity"` → **2/2 passed** (`test_real_fit_activity_parity` nie przechodzi na obu gałęziach z uwagi na dane w `24614281884.fit`, gdzie `sync_fit_to_video` zwraca `active_time_mapper=None`).

### Port `tests/test_auto_telemetry_source_order.py` (`TelemetryOrchestrator` → realne API)
- Przepisano test z nieistniejącej klasy `TelemetryOrchestrator` na rzeczywiste API produkcyjne: `resolve_local_fit`, `run_auto_telemetry_preflight`, `LoadTab`, `resolve_samples_from_sources`, `TelemetryDataManager.resolve_gps_track` i `project_mixin`, utrzymując priorytet **`FIT → GPX → GPMF`**. **Wynik:** **13/13 passed**.

### Klasyfikacja pozostałych niepowodzeń z listy 20 modułów E3 (`HEAD` vs `644463f`)

| Moduł | Kategoria klasyfikacji | Zdiagnozowana przyczyna (występuje także na `644463f`) |
|---|---|---|
| `test_render_tab_geometry_stability.py` | **Już naprawiony / PASS** | Zalicza wszystkie testy na `HEAD` i `644463f` |
| `test_amd_final_temperature_parity.py` (`test_render_prep_cache_key_invalidates_pre_fix_step_caches`) | Nieaktualny test | Zahardkodowany stary hash JSON `legacy` niezgodny z aktualnym `RENDER_PREP_CACHE_VERSION` |
| `test_auto_telemetry_preflight_suite.py` (3 przypadki) | Nieaktualny test | Oczekuje `08-00-00` zamiast lokalnej strefy czasowej `10-00-00` w `format_activity_filename` |
| `test_autofit_no_gps_recovery.py` (2 przypadki) | Nieaktualny test / polityka | Zmieniona polityka braku danych (`Source=none`) i niejednoznaczności wielokatalogowej |
| `test_gopro_battery_startup.py`, `test_interpolation.py` | Nieaktualny test / polityka | Celowy backfill początkowy `monotonic_depletion` i limit `120 s` dla FIT pre-first |
| `test_icon_font_gauge_fixes.py` (`test_bug3_...`) | Nieaktualny test | Oczekuje starej długości cache `_GAUGE_RASTER_CACHE` (`0` vs `1`) |
| `test_map_render_cache_coverage.py` (`test_tile_cache_stats_...`) | Nieaktualny test | `put()` zapisuje do SQLite, stąd `disk_hits == 1` zamiast `0` w `_mem` |
| `test_preview_map_rebuild_fix.py`, `test_render_tab_controls_cleanup.py` | Nieaktualny test UI | Zmieniona geometria kontrolek Qt (`400 == 348`, `896 == 701`) |
| `test_real_gui_startup_and_child_hash.py` (`test_ensure_map_tiles_cached_...`) | Nieaktualny test / polityka | Prefetch wariantu `light_all` blokowany celowo przez `MapPolicy` |
| `test_telemetry_status_transitions.py` | Nieaktualny test | Zmieniona treść komunikatu statusu przy znalezieniu FIT |
| `test_v114_load_performance.py` (`test_multifile_resolver_uses_light_metadata`) | Nieaktualny test | Fallback czasu modyfikacji dla syntetycznego pliku |
| `test_activity_ux_timeline.py`, `test_amd_decode_gui_switch.py` | Nieaktualne fixture | `DummySignals` bez `sig_project_load_state`; mock kontrolera bez ścieżki wyjściowej wywołuje `RuntimeError` |
| `test_telemetry_states_rate_aware.py`, `test_skip_pauses_parity.py::test_real_fit_activity_parity` | Brak mediów / danych | Brak `Video/20260911.fit` + MP4; `24614281884.fit` bez `active_time_mapper` |
| `test_gpmf_timing.py::test_iso_and_shut_use_stream_timing_without_deduplication` | Wcześniejszy dryf 1 ms w timingach GPMF | `799000` vs `800000` przy `STMP=2_001_000` i przesunięciu `min(start_dts)` obecne od commita `08af30a` (ewentualna naprawa wykracza poza bezpieczny drobny patch — rekomendowana odrębna weryfikacja bez naruszania pinu `b22f539d`) |

---

## 5. Izolacja środowiska, narzędzia K7 i pakietowanie

- **Izolacja testów (`tests/conftest.py`):** usunięto historyczne podpinanie `<LEGACY_INTEL_REPO>` (`add_dll_directory` i `PATH`); dodano test regresyjny w `tests/test_vendor_runtime_isolation.py` (**16/16 passed**). Obcy FFmpeg w `PATH` nie jest dopuszczany.
- **Narzędzia historyczne K7:** zaktualizowano `tools/verify_gpu_map_pitch.py` do `sc_h_amd_native.dll` / `sc_h_amd_*` (`[PASS] has_map_pitch = 1`); pozostałe 6 wpisów (`benchmark_gpu_pitch_ab.py`, `validate_visual_parity_matrix.py`, `benchmark_amd_qp_ab.py`, `build_nvenc_p400_cull.py`, `scripts/check_parity.py`, `scripts/benchmarks/run_etap*`) sklasyfikowano jako historyczne do ewentualnej archiwizacji (bez usuwania źródeł ani wyników).
- **Wykluczenia pakietowania:**
  - `tools/build_portable_release.py` (używany również przez `tools/build_msix_release.py`) eksportuje wyłącznie śledzone obiekty git z `COMMIT_PATHS` (`git archive`), pomija `src/native/` (wyklucza nieśledzony eksperymentalny `sc_h_generic_gpu_hud.*`, `.golden*`, `Raporty/`, `dist/`, `.pytest_cache/`, logi, backupy), kopiuje binaria wyłącznie z jawnych list z weryfikacją SHA-256 i blokadą `FORBIDDEN_SHA256`, oraz wykonuje skan `DENYLIST_EXTENSIONS` / `DENYLIST_PATTERNS`.
  - Uwaga porządkowa: starszy pomocniczy `tools/assemble_dist.py` kopiuje `runtime/` bezpośrednio z uboższą czarną listą — przyszłe paczki wydawnicze należy budować wyłącznie przez `build_portable_release.py` / `build_msix_release.py`.
- **`tools/runtime_dist_check.py` (rozróżnienie drzewa roboczego od paczki):**
  - Dodano opcję **`--dev-tree`** (`dev_tree=True`), która weryfikuje aktywny katalog `runtime/` oraz biblioteki główne (pomijając `.git`, `.pytest_cache`, `dist/`, `Raporty/`, `src/`, `tests/`, `scratch/`), podczas gdy domyślny tryb **`dev_tree=False`** zachowuje rygorystyczną bramkę PE, nazw `telem_*`, `FORBIDDEN_SHA256` oraz martwych backupów dla całej czystej dystrybucji.
  - Wynik na repozytorium (`py -3.14 tools/runtime_dist_check.py <REPO_ROOT> --dev-tree --load-intel`): **`runtime_dist_check: OK`** (`manifest_files_checked=26`, `native_imports_checked=34`, `intel_load.loaded=true`, `missing_exports=[]`, `problems=[]`, pominięto `21380` plików poza runtime).

---

## 6. Wyniki końcowych testów regresyjnych

Wszystkie poniższe uruchomienia wykonano po finalnej edycji kodu i testów:

| Zestaw testowy / kontrola | Wynik | Kod wyjścia |
|---|---|---|
| Zestaw 15 modułów regresyjnych (`test_p10_59e4_generic_avg_qp.py`, `test_p10_59e2_generic_d3d11_rename_and_env.py`, `test_p10_59e3_legacy_runtime_archive.py`, `test_vendor_runtime_isolation.py`, `test_socket_ssl_safety.py`, `test_auto_telemetry_source_order.py`, `test_gui_freeze_dummy_cache_safety.py`, `test_prepare_on_load_contract.py`, `test_p10_54f_qp_and_cuda.py`, `test_amd_qp_governance.py`, `test_amd_vbr_qp_status.py`, `test_intel_av1_quantizer.py`, `test_runtime_release_provisioning.py`, `test_intel_native_distribution.py`, `test_generic_pascal_portable.py`) | **180 passed** (`50.50 s`) | `0` |
| `tests/test_skip_pauses_parity.py -k "not test_real_fit_activity_parity"` | **2 passed, 1 deselected** (`0.64 s`) | `0` |
| `tests/test_nvidia_qp_stats.py --collect-only -q` | **3 tests collected** *(wymaga GPU NVIDIA na stanowisku `DELLUCK` / RTX)* | `0` |
| `py -3.14 tools/verify_gpu_map_pitch.py` | **PASS** (`has_map_pitch = 1`, `[SKIP]` bez `--video`) | `0` |
| `py -3.14 tools/pascal_qp_perf_ab_probe.py --help` | **OK** | `0` |
| `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` | **provision: OK** | `0` |
| `py -3.14 tools/runtime_dist_check.py <REPO_ROOT> --dev-tree --load-intel` | **runtime_dist_check: OK** (`problems=[]`) | `0` |

Procesy potomne po zakończeniu wszystkich testów (`Win32_Process` dla `SportCam|TeleM|python|ffmpeg|ffprobe|mpv`): **brak (0)**.

---

## 7. Siedem niezmienionych pinów DLL/PYD

| Biblioteka | Ścieżka w `runtime/` | SHA-256 na dysku | Oczekiwany prefiks | Status |
|---|---|---|---|---|
| AMD Native | `runtime/amd/bin/sc_h_amd_native.dll` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | `976dbb90` | **MATCH** |
| GPMF | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | `b22f539d` | **MATCH** |
| TrackUp | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | `9a521957` | **MATCH** |
| NVIDIA Modern | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | `13b67e50` | **MATCH** |
| NVIDIA Pascal | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | `f0ff449e` | **MATCH** |
| Intel Native | `runtime/intel/bin/sc_h_intel_native.dll` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | `7110b6c8` | **MATCH** |
| Generic D3D11 | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | `8bb2a2a8` | **MATCH** |

---

## 8. Rzeczywiste pozostałe blokery wydania `1.19.0`

1. **Walidacja wydajności NVIDIA Pascal (`Quadro P400` na `DELLUCK`):** wymaga uruchomienia rozdzielonego testu `tests/test_nvidia_qp_stats.py` (Kontrakt A + Kontrakt B `300–600` klatek) oraz porównania A/B `tools/pascal_qp_perf_ab_probe.py --baseline-ref 644463f` na fizycznym P400 w celu rozstrzygnięcia regresji całkowitego FPS (`23.3 FPS` vs cel `> 25 FPS`).
2. **Decyzja prawno-licencyjna dystrybucji:** powiązanie z `ffmpeg.exe` (`--enable-gpl --enable-version3`) oraz `libmpv-2.dll` wymaga jawnego zatwierdzenia licencji projektu przez właściciela przed budową końcowej paczki `1.19.0`.
3. **Ewentualne domknięcie stanowiska `RTX 5070 Ti` w P10.59E3a / E4** (jeśli osobny raport walidacji po `3e09054` / `248dee8` nie został jeszcze zsynchronizowany na gałęzi `reports`) oraz uporządkowanie starych narzędzi K7 / wycofanie przestarzałego `tools/assemble_dist.py` przed finalnym tagowaniem wydania.
