# P10.26 — AMD baseline i gotowość Git

Data: 2026-11-22, GMCTECR7, Windows 11. **Wynik całości: FAIL / niegotowe do publikacji**: jeden test jednostkowy nie przeszedł, test GUI przerwany, wizualna zgodność mapy i kompasu niepotwierdzona, segmenty DLL nie zostały sprawdzone wykonaniem. Sam eksport bez wycięć: PASS w zakresie wymienionym poniżej.

## Sprzęt i stan
CPU AMD Ryzen 7 7730U, GPU AMD Radeon (TM) Graphics (vendor 0x1002, device 0x15e7), lokalna ścieżka C:. Przed pracą nie znaleziono drugiego procesu agenta ani procesu python/ffmpeg pracującego nad projektem; brak index.lock. Stan P10.24: pliku raportu nie znaleziono w C:/_DEV; status nieustalony. P10.25 potwierdza ten brak.

Gałąź main, HEAD i aktualny po fetch origin/main: 04f1c776797e0d27114340f6d0448d6a2f3596a4. Zdalny snapshot Intel: a7310361aca2fb96cf484c0836fb39056cd58b0f, pobrany jako origin/snapshot/intel-qsv-p10-20-stable. Bez merge, commit i push. Sprawdzono 229 plików src/**/*.py względem snapshotu z normalizacją CRLF: 229 identycznych, brak brakujących. Różnice źródeł natywnych i testów są niezależne; sama zgodność nazw lub plików nie dowodzi działania Intel.

## Weryfikacja funkcji i ABI
Kod zawiera routing AMD AMF i Intel QSV AUTO RECTS, ograniczenie workerów, jawny fallback, LIVE MUX, Main10 HLG/VBR, map cache/SQLite, monitoring i GUI/kolejkę/wycięcia. AMD i wspólne ścieżki oceniono testami i eksportem; bieżącego GPU Intel ani NVIDIA nie testowano. Odczytana przez loader DLL runtime/generic/bin/telem_d3d11_generic.dll, 104960 B, SHA256 12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca, zgłasza ABI 2 zgodne z nagłówkiem i ctypes. Obecne eksporty pipeline open/step/finish/stats/cancel, debug composite i wszystkie cztery preview; podstawowa ścieżka faktycznie działa. Nagłówek ma TgSourceSegment i segment_count, źródło C++ obsługuje segmenty, lecz tej konkretnej DLL nie przebudowano i nie potwierdzono funkcjonalnie obsługi segmentów ani zgodności binarium ze źródłem; dla wycięć NOT PROVEN. Źródło zawiera prototypy Direct2D tg_hud_*; obecna DLL nie eksportuje tg_hud_is_supported. Standardowy Pillow eksport ich nie wymaga; kompletność dla wszystkich konfiguracji AMD/Intel, szczególnie wycięć, nieudowodniona. GPU HUD oraz RC2 nie włączano.

## Testy
- Python 3.14, pytest 9.1.1, QT_QPA_PLATFORM=offscreen: test_generic_d3d11_selection, generic_merge_map_cache, tilecache_corruption_deadlock, generic_eof_sentinel_cancel, streaming_queue_lifecycle, export_hud_report_backends, generic_p1_profiles_preview_power, cpu_power_monitor: **142 passed, 1 failed, exit 1**, 12.43 s. FAIL test_export_hud_report_backends.py::test_fit_text_indicator_ignores_configured_source_reproduction: dla temp_text skonfigurowanego gpx funkcja zwróciła dostępność True, test oczekiwał False. Przyczyny regresji nie ustalono.
- test_generic_d3d11_abi_compat, generic_nvenc_and_cpu_power_fix, generic_stage_timing, nvidia_cut_frame_plan, render_tab: **79 passed, exit 0**, 12.87 s. Nie jest to rzeczywisty test GPU NVIDIA.
- test_hud_loading_real_gate uruchomiony z poprzednim zestawem zawiesił proces potomny hud_load_probe, przerwany po ponad 2 min; wynik NOT TESTED, procesy zamknięte. Pierwszy niepełny przebieg nie jest liczony do podsumowania.
- Kanoniczny tools/cut_export_probe.py queue generic: dwa rozruchy zatrzymały się przed kodowaniem: względny katalog wyjściowy rozwiązany względem wideo, następnie asercja kolejki z zachowanym poprzednim zadaniem. Świeży profil i ścieżki bezwzględne umożliwiły jeden właściwy eksport, exit 0. Obsłużony wyjątek LuaJIT 0xe24c4a02 wypisany faulthandlerem przy zamykaniu; proces zakończył się kodem 0.

## Eksport AMD
Kanoniczna para BENCHMARKS.md GX020079.MP4 + GX020079.fit; queue, 4K, balanced, domyślne 40M i preview=True. Dokumentacja harnessu: --max-frames ogranicza oś po wycięciach; streaming.py bierze minimum opcji i TELEM_MAX_FRAMES. Ustawiono oba limity 120 oraz TELEM_GENERIC_ALLOW_CPU_FALLBACK=0; HUD Direct2D i wymuszenie RECTS nie ustawione. Bez wycięć.
- D3D11 Radeon, encoder amf_native, hardware input, brak fallbacku; HEVC Main10 3840x2160 P010, HLG arib-std-b67, bt2020/bt2020nc; AMF PEAK_CONSTRAINED_VBR target 40000 max 50000 kb/s.
- decoded/encoded/packets 120/120/120, finish rc 0; ffprobe -count_frames 120 HEVC Main 10 yuv420p10le i 187 AAC LC stereo 48 kHz; pełny decode video+audio ffmpeg -xerror exit 0. LIVE MUX audio=copy z oryginalnego MP4, bez pośredniego audio, wynik 4.004 s.
- Pillow AUTO RECTS: 16 obszarów, 54.019%, walidacja 7 próbek/0 naruszeń. Preview GPU tap 8 klatek, 0 błędów. Mapa przygotowana 81/81, wskaźniki generowane, ale wzrokowa kontrola mapy, kompasu i wskaźników NOT PROVEN: nie udało się wyświetlić klatki w narzędziu kontroli obrazu.
- QUEUE START 10:35:02.153 → DRAINED 10:35:12.279 = 10.126 s; pipeline 24.64 FPS, render 15.69 FPS, user effective 12.41 FPS; 2 workery (limit pamięci). CPU Core Temp i GPU ADLX raportowały niezależne próbki. Po zakończeniu brak procesów python/ffmpeg/ffprobe.

## Gotowość do main
A. Kandydaci do stabilnej publikacji, ale **żaden zestaw nie jest zatwierdzony jako gotowy do publikacji** przy aktualnym FAIL i brakach walidacji: zmienione produkcyjne pliki src Python (wykaz poniżej) i src/ffmpeg/nvidia_cut_plan.py oraz generic_stage_timing.py po przeglądzie zależności; wymagają selektywnego przeglądu diff, testu błędu źródła, GUI i segmentów. Wspólne src/ffmpeg/generic_gpu_hud.py zawiera komponent eksperymentalny i nie powinien zostać bez analizy włączony w całości. Natywny nagłówek i cpp ABI 2 są kandydatami, ale cpp miesza stabilną obsługę i eksperyment Direct2D: konieczny przegląd i wydzielenie, z weryfikacją odtwarzalności DLL. NVIDIA C++ zmiany niezweryfikowane sprzętowo — nie klasyfikować jako gotowych.
B. Kandydaci repo: zmienione tests i tools z listy poniżej; nieśledzone tests/test_generic_eof_sentinel_cancel.py, test_generic_merge_map_cache.py, test_generic_nvenc_and_cpu_power_fix.py, test_streaming_queue_lifecycle.py, test_tilecache_corruption_deadlock.py, test_nvidia_cut_frame_plan.py, test_generic_stage_timing.py, test_chart_value_unit_position.py i fixtures/chart_frame_layout.json po przeglądzie oraz powiązane narzędzia build_generic_d3d11*.py i cut_export_probe.py. Przegląd prywatnych danych i zależności wymagany przed wybiórczym dodaniem. Testy Direct2D wyłącznie razem z osobnym eksperymentem.
C. Eksperymenty: src/native/generic/d3d11_generic/tg_gpu_hud.cpp i .h, fragmenty tg_hud_* i TELEM_GENERIC_GPU_HUD w telem_d3d11_generic.cpp, src/ffmpeg/generic_gpu_hud.py oraz test_generic_gpu_hud_* i tools/generic_gpu_hud_* / verify_generic_gpu_hud_rc2.py / validate_generic_gpu_hud_vendor.ps1; izolować i nie aktywować w stabilnym buildzie. Pliki mieszane wymagają przeglądu fragmentów i zależności.
D. Nie publikować: scratch, lokalny python/ i środowisko, wyniki MP4, logi, cache, dane użytkownika, pliki .bak i obj, powiadomienia, prywatne raporty i wyniki telemetrii. Pliki portable manifest, runtime/redistribution, START_HERE, build_meta i skrypty startowe nie publikować bez osobnego audytu licencji, pochodzenia i przydatności; def_layout.json zachować lokalnie, nie publikować automatycznie. Usunięcie agent.md i zmiana AGENTS.md wymagają osobnego przeglądu.

## Śledzone zmiany względem origin/main (stan przed raportem)
```text
M	AGENTS.md
M	Raporty/RAPORT_AVIDEMUX_STYLE_CUT_EDITOR.md
M	Raporty/RAPORT_CORETEMP_AND_FINAL_GUI_VALIDATION.md
M	Raporty/RAPORT_CPU_LONG_CUT_FFMPEG_FIX.md
M	Raporty/RAPORT_CPU_ROTATION_GENERIC_PREVIEW_POWER_FIX.md
M	Raporty/RAPORT_CUT_REGIONS_AND_HUD_LOADING_FINAL.md
M	Raporty/RAPORT_GENERIC_ABI_CPU_X265_POWER_AUDIT.md
M	Raporty/RAPORT_GENERIC_ABI_V2_AND_CPU_FINAL_VALIDATION.md
M	Raporty/RAPORT_GIT_ACTUAL_SNAPSHOT_READY_FOR_GITHUB.md
M	Raporty/RAPORT_MP4_HUD_PARALLEL_LOADING.md
M	Raporty/RAPORT_ROTATION_CPU_PERFORMANCE_GENERIC_CUTS.md
M	Start_SportCamHUD.cmd
D	agent.md
M	def_layout.json
M	src/export_log.py
M	src/ffmpeg/generic_d3d11.py
M	src/ffmpeg/generic_d3d11_exporter.py
M	src/ffmpeg/nvidia_child_process.py
M	src/ffmpeg/nvidia_native_exporter.py
M	src/ffmpeg/render_errors.py
M	src/ffmpeg/shared_memory.py
M	src/ffmpeg/streaming.py
M	src/gui/export_queue.py
M	src/gui/qt/_mixins/playback_mixin.py
M	src/gui/qt/_mixins/project_mixin.py
M	src/gui/qt/_mixins/render_mixin.py
M	src/gui/qt/main_window.py
M	src/gui/qt/tabs/render_tab.py
M	src/indicators/chart.py
M	src/indicators/compositor.py
M	src/monitoring/cpu_power_monitor.py
M	src/monitoring/power_stats.py
M	src/moving_map.py
M	src/native/generic/d3d11_generic/telem_d3d11_generic.cpp
M	src/native/generic/d3d11_generic/telem_d3d11_generic.h
M	src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.cpp
M	src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.h
M	src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp
M	src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.h
M	src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/segment_bar_indicator.cpp
M	src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/segment_bar_indicator.h
M	src/prepared_hud_frames.py
M	src/prepared_native_hud.py
M	src/render_progress.py
M	tests/test_cpu_power_monitor.py
M	tests/test_etap8m7_chart_frame_clipping.py
M	tests/test_export_hud_report_backends.py
M	tests/test_generic_d3d11_selection.py
M	tests/test_generic_p1_profiles_preview_power.py
M	tests/test_hud_loading_real_gate.py
M	tests/test_nvidia_displaymatrix_fast.py
M	tools/build_generic_d3d11.py
M	tools/build_generic_d3d11_clang.py
M	tools/cut_export_probe.py
M	tools/run_cpu_benchmark_matrix.py
```

## Wszystkie nieśledzone w zakresie P10.25: src/tests/tools/native/include/scripts
Obecnie 65 pozycji. P10.25 podaje 64 bez imiennej listy, więc dokładne powiązanie i identyfikacja dodatkowej pozycji nieweryfikowalne z raportu. Lista jest pełnym bieżącym wykazem w tym zakresie; poza nim również istnieją nieśledzone artefakty oraz środowisko python/.
```text
src/ffmpeg/generic_gpu_hud.py
src/ffmpeg/generic_stage_timing.py
src/ffmpeg/nvidia_cut_plan.py
src/native/generic/d3d11_generic/tg_gpu_hud.cpp
src/native/generic/d3d11_generic/tg_gpu_hud.h
tests/fixtures/chart_frame_layout.json
tests/test_chart_value_unit_position.py
tests/test_cleanup_scratch_dry_run.py
tests/test_generic_eof_sentinel_cancel.py
tests/test_generic_gpu_hud_build_safety.py
tests/test_generic_gpu_hud_d2d11_probe.py
tests/test_generic_gpu_hud_gauge_battery.py
tests/test_generic_gpu_hud_integration.py
tests/test_generic_gpu_hud_prototype.py
tests/test_generic_merge_map_cache.py
tests/test_generic_nvenc_and_cpu_power_fix.py
tests/test_generic_stage_timing.py
tests/test_nvidia_cut_frame_plan.py
tests/test_streaming_queue_lifecycle.py
tests/test_tilecache_corruption_deadlock.py
tools/analyze_gx010429_deep.py
tools/analyze_gx010429_gps.py
tools/apply_intel_sync.py
tools/audit_git_status.py
tools/check_frame_parity_p1.py
tools/cleanup_scratch_artifacts.py
tools/compare_images_task4.py
tools/controlled_p7_cpu_benchmark.py
tools/crop_indicator_regions.py
tools/find_indicators.py
tools/generic_gpu_hud_lifecycle_probe.py
tools/generic_gpu_hud_offscreen_probe.py
tools/generic_gpu_hud_portability_probe.py
tools/inspect_alt.py
tools/inspect_alt_fixes.py
tools/inspect_boundary.py
tools/inspect_controller_provider.py
tools/inspect_speed_fixes.py
tools/inspect_telemetry_sync_details.py
tools/patch_autorange_and_cache.py
tools/patch_telemetry_extract.py
tools/read_cache_columns.py
tools/read_nvidia_state_13696.py
tools/read_temp_manifest.py
tools/rollback_intel_sync.py
tools/rpm_chart_probe.py
tools/run_task4_hud_parity.py
tools/search_value_divergence.py
tools/test_alt_filter.py
tools/test_alt_match.py
tools/test_autorange.py
tools/test_autorange_filter.py
tools/test_autorange_sim.py
tools/test_ep1.py
tools/test_extract_tracks.py
tools/test_fix_drops.py
tools/test_fix_policy.py
tools/test_gap_logic.py
tools/test_neighbor_check.py
tools/test_plausible_alt.py
tools/test_task3_distance.py
tools/validate_generic_gpu_hud_vendor.ps1
tools/verify_generic_gpu_hud_rc2.py
tools/verify_gx010429_hud.py
tools/verify_intel_sync.py
```

## Ograniczenia i dalsze kroki
Ustalić przyczynę nieudanego testu, ponowić test GUI z diagnozą procesu, sprawdzić wizualnie mapę i kompas oraz wykonać osobną walidację segmentów na DLL. Potwierdzić testy Intel/NVIDIA na właściwym sprzęcie i wyodrębnić zmiany eksperymentalne przed wybiórczą publikacją. Nie zmieniano def_layout.json, źródeł aplikacji ani DLL; nie kompilowano DLL.

Powiadomienie ntfy MalcerzPOP: SENT; potwierdzenie P10_26_NTFY_CONFIRMATION.txt.

Sprzątanie: automatyczna kontrola uprawnień odrzuciła polecenie usunięcia wskazanych plików tymczasowych tego przebiegu. Pozostają scratch/amd_baseline* oraz trzy katalogi TEMP cutprobe_appdata_zt9yoh09, cutprobe_appdata_pmzgc_0h, cutprobe_appdata_gh7rnq3v; bez usuwania historycznych TEMP. Szczegółowego powodu odrzucenia nie podano.
