# RAPORT — pytest failures triage and fix P1

Data: 2026-11-07. HEAD `a2f6ec2`. **Status: PARTIAL.**

Nie zakończono pełnego ustalenia przyczyn i powtarzalności wszystkich porażek ani wyboru trzech grup. Poniższa tabela zawiera wszystkie 75 FAIL bazy i pierwszą dostępną linię błędu; wpisy nieustalone są jawnie oznaczone. Pełne tracebacki i rzeczywiste komunikaty znajdują się w logu bazowym.

Log bazowy: `J:\pip\tmp\claude\4bb6625fe80d34b2\45e24d70-42b4-4b1f-be0c-6785367373ba\scratchpad\qtfix\logs\p1_baseline.log`. Log końcowy: `J:\pip\tmp\claude\4bb6625fe80d34b2\45e24d70-42b4-4b1f-be0c-6785367373ba\scratchpad\qtfix\logs\p1_final.log`. Watchdog: `J:\pip\tmp\claude\4bb6625fe80d34b2\45e24d70-42b4-4b1f-be0c-6785367373ba\scratchpad\qtfix\wd.py`. Izolowane APPDATA/LOCALAPPDATA, bez `--deselect`; zestaw plików z `pytestiso/gui_files.txt` oraz regresja teardown Qt. Kod pytest 1 w obu przebiegach.

| Przebieg | PASS | FAIL | SKIPPED | XFAIL | TIMEOUT | CRASH |
|---|---:|---:|---:|---:|---:|---:|
| Baza | 1125 | 75 | 38 | 1 | 0 | 0 |
| Po zmianie | 1130 | 70 | 38 | 1 | 0 | 0 |

Zniknęło dokładnie pięć FAIL HDR, bez nowych identyfikatorów FAIL. Wcześniejszy raport dokumentuje identyczne wyniki 36 plików w porównaniu per plik, lecz w tym zadaniu nie powtórzono osobno wszystkich 75 przypadków. Powtarzalność indywidualna pozostałych przypadków: NIE POTWIERDZONO, poza wystąpieniem w obu przebiegach; obserwacja obu sekwencji nie dowodzi niezależności od kolejności.

## Ranking wstępny (liczby FAIL w bazie, nie wszystkie stanowią jedną przyczynę)

| Grupa / hipoteza | FAIL | Istotność | Ryzyko naprawy |
|---|---:|---|---|
| DJI, rozbieżne API | 7 | wysoka: ładowanie telemetrii | średnie/wysokie: kontrakt i stan produkcji do ustalenia |
| Eksport GPMF / ścieżki / QP | 7 | wysoka: eksport i diagnostyka | wysokie: przyczyny mieszane, chronione ścieżki |
| Segment Bar i battery | 6 | wysoka: wygląd HUD | wysokie: zabroniona zmiana optymalizacji bez analizy |
| Fikstura widoczności AMD HDR | 5 | średnia: GUI | niskie: izolowana poprawka testu |
| solar_pct: brak wskazanego FIT | 5 | wysoka: telemetria | wysokie bez danych potwierdzonego pochodzenia |
| Plan pól FIT / powiązane slope | do 7 | wysoka | średnie/wysokie: nie wszystkie asercje mają wspólną przyczynę |
| Pozostałe | różne | różna | nieustalone |

Wybrano jedną grupę, a nie trzy: tylko dla HDR wykazano przyczynę i bezpieczną naprawę. Dalsze zmiany bez ustalenia kontraktu groziłyby dopasowaniem testu do błędu. To nie spełnia celu pełnego P1.

## Zmiana i walidacja

`tests/test_render_tab_hdr_info_label.py`: fikstura jest per test, jawnie pokazuje nadrzędny panel AMD przy testowaniu jego kontrolek HDR, oraz rejestruje kartę do deterministycznego sprzątania Qt. Żadne asercje ani produkcja nie zostały zmienione. Przed zmianą 5 FAIL w bazie. Po zmianie: pojedynczy test 1 PASS, rc=0 (`p1_hdr_min.log`); moduł 7 PASS, rc=0 (`p1_hdr_module.log`); regresja związana z renderowaniem, Qt, izolacją, kolejką i HUD: 75 PASS, 4 FAIL, 2 SKIPPED, rc=1 (`p1_hdr_regression.log`). Cztery FAIL to wcześniejsze: AMD niedostępne oraz trzy testy lifecycle z brakiem przygotowanego HUD. XFAIL/TIMEOUT/CRASH w tych trzech przebiegach: 0. Logi są obok logu bazowego.

## Lista wszystkich FAIL bazy

W kolumnie „diagnoza” odróżniono potwierdzone przyczyny od hipotez. „Pozostaje” oznacza powtórzenie w końcowym zestawie, a nie osobną minimalną reprodukcję.

| Test | Pierwszy komunikat błędu | Klasyfikacja | Po |
|---|---|---|---|
| `tests/test_activity_ux_timeline.py::TestProjectMixinFitResolution::test_project_mixin_bg_load_has_no_unbound_local` | Szczegóły w pełnym logu bazowym; automatyczne przypisanie nieustalone. | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_amd_decode_gui_switch.py::test_options_pipeline_passes_amd_decode_mode` | RuntimeError: UNSUPPORTED_BACKEND_RENDER_START=BLOCKED: Backend 'amd' is not available on this machine (AMD backend niedost�pny: Brak karty graficznej AMD / Radeon). SILENT_CROSS_VENDOR_FALLBACK=NO. | Środowisko: AMD niedostępne; wymagania fikstury do sprawdzenia. | FAIL |
| `tests/test_amd_native_etap5b.py::test_current_layout_uses_only_four_dynamic_fit_fields` | AssertionError: assert ['cadence', '...'temperature'] == ['cadence', '...'temperature'] | Plan pól telemetrii / schemat; kontrakt wymaga analizy. | FAIL |
| `tests/test_amd_native_etap5b.py::test_alternative_layout_automatically_activates_new_fit_field` | AssertionError: assert ['distance', ...onal_cadence'] == ['fractional_cadence'] | Plan pól telemetrii / schemat; kontrakt wymaga analizy. | FAIL |
| `tests/test_amd_native_etap5b.py::test_duplicate_consumers_resolve_exact_field_once_per_frame` | AssertionError: assert ['distance', 'power', 'power'] == ['power', 'power'] | Plan pól telemetrii / schemat; kontrakt wymaga analizy. | FAIL |
| `tests/test_amd_native_etap5b.py::test_disabled_fit_indicator_is_not_resolved` | AssertionError: assert ['distance'] == [] | Plan pól telemetrii / schemat; kontrakt wymaga analizy. | FAIL |
| `tests/test_amd_vbr_qp_status.py::test_non_amd_status_never_shows_qp` | AssertionError: assert 'QP' not in 'Frame: 10 /...derowanie...' | Rozbieżność kontraktu wyświetlania QP; nie rozstrzygnięto. | FAIL |
| `tests/test_chart_rendering.py::test_chart_schema_has_no_dead_fields` | AssertionError: assert 'thickness' in {'auto_scale', 'chart_color', 'chart_time_scope', 'decimal_places', 'fill_alpha', 'fill_color', ...} | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_chart_seek_history.py::test_timeline_activity_pauses_and_segments` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_chart_seek_history.py::test_timeline_activity_direct_seek_vs_sequential` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_chart_seek_history.py::test_timeline_activity_random_access_determinism` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_dji_action2_none_fix.py::test_dji_manager_exists_before_load` | AttributeError: 'AppController' object has no attribute 'ensure_telemetry_manager' | Rozbieżność API / danych; możliwy nieaktualny test, bez rozstrzygnięcia. | FAIL |
| `tests/test_dji_action2_none_fix.py::test_clear_then_reload_reinitializes_dji_correctly` | AttributeError: 'AppController' object has no attribute 'ensure_telemetry_manager' | Rozbieżność API / danych; możliwy nieaktualny test, bez rozstrzygnięcia. | FAIL |
| `tests/test_dji_action2_none_fix.py::test_dji_single_file_load_does_not_call_none` | AttributeError: 'TelemetryDataManager' object has no attribute 'is_dji' | Rozbieżność API / danych; możliwy nieaktualny test, bez rozstrzygnięcia. | FAIL |
| `tests/test_dji_action2_none_fix.py::test_dji_multifile_load_does_not_call_none` | AttributeError: 'TelemetryDataManager' object has no attribute 'is_dji' | Rozbieżność API / danych; możliwy nieaktualny test, bez rozstrzygnięcia. | FAIL |
| `tests/test_dji_action2_none_fix.py::test_dji_and_fit_can_coexist` | AttributeError: 'TelemetryDataManager' object has no attribute 'is_dji' | Rozbieżność API / danych; możliwy nieaktualny test, bez rozstrzygnięcia. | FAIL |
| `tests/test_dji_action2_none_fix.py::test_late_fit_attach_preserves_dji` | AttributeError: 'TelemetryDataManager' object has no attribute 'is_dji' | Rozbieżność API / danych; możliwy nieaktualny test, bez rozstrzygnięcia. | FAIL |
| `tests/test_dji_action2_none_fix.py::test_stale_dji_worker_result_is_ignored` | KeyError: 'start_dt_utc' | Rozbieżność API / danych; możliwy nieaktualny test, bez rozstrzygnięcia. | FAIL |
| `tests/test_etap10t2_segment_gui_hardening.py::test_canonical_count_precedence` | AssertionError: assert 20 == 5 | Kontrakt Segment Bar / raster; możliwa usterka lub przestarzały test, nie rozstrzygnięto. | FAIL |
| `tests/test_etap10t2_segment_gui_hardening.py::test_v10_battery_new_gui_fields_change_raster` | AssertionError: assert not True | Kontrakt Segment Bar / raster; możliwa usterka lub przestarzały test, nie rozstrzygnięto. | FAIL |
| `tests/test_etap10t2_segment_gui_hardening.py::test_v10_segment_count_actual_render` | AssertionError: segment_count=5 rendered 20 distinct segments | Kontrakt Segment Bar / raster; możliwa usterka lub przestarzały test, nie rozstrzygnięto. | FAIL |
| `tests/test_etap10t2_segment_gui_hardening.py::test_save_load_new_wins_after_reload` | AssertionError: assert 20 == 7 | Kontrakt Segment Bar / raster; możliwa usterka lub przestarzały test, nie rozstrzygnięto. | FAIL |
| `tests/test_etap10t2_segment_gui_hardening.py::test_gui_to_renderer_integration` | AssertionError: segment_corner_radius | Kontrakt Segment Bar / raster; możliwa usterka lub przestarzały test, nie rozstrzygnięto. | FAIL |
| `tests/test_etap10t2_segment_gui_hardening.py::test_battery_pct_real_normalisation` | AssertionError: 89/87..91 should activate ~5 of 10 segments, got 10 | Kontrakt Segment Bar / raster; możliwa usterka lub przestarzały test, nie rozstrzygnięto. | FAIL |
| `tests/test_etap8m7_chart_frame_clipping.py::test_chart_outer_geometry_stable_after_padding` | assert 434 == 452 | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_export_gpmf_and_qp_summary.py::test_finish_popup_never_shows_qp_even_with_live_value` | AssertionError: assert 'QP' not in 'Plik zapisa...iedost�pne\n' | Ścieżka eksportu / kontrakt QP; konkretne przyczyny do ustalenia. | FAIL |
| `tests/test_export_gpmf_and_qp_summary.py::test_direct_finalization_off_keeps_output_and_on_reaches_mux` | RuntimeError: Brak dost�pnego katalogu eksportu i zapisywalnego folderu pliku �r�d�owego. | Ścieżka eksportu / kontrakt QP; konkretne przyczyny do ustalenia. | FAIL |
| `tests/test_export_gpmf_and_qp_summary.py::test_render_output_path_preserves_absolute_export_path` | RuntimeError: Wybrany katalog eksportu jest niedost�pny lub niezapisywalny: E:\Exports | Ścieżka eksportu / kontrakt QP; konkretne przyczyny do ustalenia. | FAIL |
| `tests/test_export_gpmf_and_qp_summary.py::test_queue_relative_output_uses_same_resolved_path_for_render_and_gpmf` | Szczegóły w pełnym logu bazowym; automatyczne przypisanie nieustalone. | Ścieżka eksportu / kontrakt QP; konkretne przyczyny do ustalenia. | FAIL |
| `tests/test_export_gpmf_and_qp_summary.py::test_render_output_path_supports_spaces_and_unicode[path with spaces]` | Szczegóły w pełnym logu bazowym; automatyczne przypisanie nieustalone. | Ścieżka eksportu / kontrakt QP; konkretne przyczyny do ustalenia. | FAIL |
| `tests/test_export_gpmf_and_qp_summary.py::test_render_output_path_supports_spaces_and_unicode[Za\u017c\xf3\u0142\u0107 g\u0119\u015bl\u0105 ja\u017a\u0144]` | Szczegóły w pełnym logu bazowym; automatyczne przypisanie nieustalone. | Ścieżka eksportu / kontrakt QP; konkretne przyczyny do ustalenia. | FAIL |
| `tests/test_export_gpmf_and_qp_summary.py::test_gpmf_finalizer_refuses_missing_resolved_output_with_full_path` | RuntimeError: Brak dost�pnego katalogu eksportu i zapisywalnego folderu pliku �r�d�owego. | Ścieżka eksportu / kontrakt QP; konkretne przyczyny do ustalenia. | FAIL |
| `tests/test_export_lifecycle_p1_fixes.py::test_async_producer_exception_cleans_up_resources` | AssertionError: Regex pattern did not match. | Fikstura nie przygotowuje HUD; konieczna weryfikacja. | FAIL |
| `tests/test_export_lifecycle_p1_fixes.py::test_sync_exception_cleans_up_resources` | src.prepared_hud_frames.HUDNotReady: NOT READY: AMD wymaga przygotowanego modelu HUD | Fikstura nie przygotowuje HUD; konieczna weryfikacja. | FAIL |
| `tests/test_export_lifecycle_p1_fixes.py::test_cancel_event_closes_context_and_kills_proc_dec` | src.prepared_hud_frames.HUDNotReady: NOT READY: AMD wymaga przygotowanego modelu HUD | Fikstura nie przygotowuje HUD; konieczna weryfikacja. | FAIL |
| `tests/test_generic_p1_profiles_preview_power.py::test_generic_profile_slider_visibility_and_choices` | assert False | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_golden_parity_etap4.py::test_golden_elements_presence_and_bboxes` | AssertionError: Key 'track_map' missing from rendered overlay bboxes | Brak obrazu referencyjnego / obiektu mapy; wymaga sprawdzenia danych i renderu. | FAIL |
| `tests/test_golden_parity_etap4.py::test_golden_pixel_parity` | AssertionError: assert False | Brak obrazu referencyjnego / obiektu mapy; wymaga sprawdzenia danych i renderu. | FAIL |
| `tests/test_gui_logic_degree_export_settings_cleanup.py::test_settings_persistence_auto_source` | AttributeError: 'SettingsTab' object has no attribute '_ensure_disk_persistence' | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_gui_logic_degree_export_settings_cleanup.py::test_default_export_dir_resolution` | AssertionError: assert WindowsPath('J:/pip/tmp/pytest-of-adram/pytest-1678/test_default_export_dir_resolu0/source_video_dir') == WindowsPath('J:/pip/tmp/pytest-of-adram/pytest-1678/test_default_export_dir_resolu0/custom_exports') | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_gui_logic_degree_export_settings_cleanup.py::test_instant_hud_request_refresh` | AttributeError: 'DummyPreviewController' object has no attribute 'request_preview_refresh' | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_indicator_config_parity.py::test_a_new_indicator_has_complete_config[iso_text]` | AssertionError: iso_text: brakuj�ce pola w configu nowego wska�nika: ['decimals'] | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_indicator_config_parity.py::test_a_new_indicator_has_complete_config[hr_text]` | AssertionError: iso_text: brakuj�ce pola w configu nowego wska�nika: ['decimals'] | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_indicator_config_parity.py::test_b_properties_parity[battery_text]` | AssertionError: battery_text: pole segment_inactive_opacity: model=0.23529411764705882 != editor=0.24 | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_indicator_config_parity.py::test_b_properties_parity[compass]` | AssertionError: battery_text: pole segment_inactive_opacity: model=0.23529411764705882 != editor=0.24 | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_intel_av1_quantizer.py::test_queue_card_never_shows_qp_or_quantizer_even_for_legacy_fields` | AssertionError: assert 'QP' not in '\u25bc GOTOWY  v...nie QP: 28.4' | Rozbieżność kontraktu wyświetlania QP; nie rozstrzygnięto. | FAIL |
| `tests/test_intel_av1_quantizer.py::test_notify_render_done_accepts_but_does_not_store_quant_args` | AssertionError: assert 44.1 is None | Rozbieżność kontraktu wyświetlania QP; nie rozstrzygnięto. | FAIL |
| `tests/test_intel_vbr_control.py::test_progress_does_not_display_legacy_saved_quantizer_data` | AssertionError: assert ('55.0' in 'Frame: 10 / 100   \|   0.0%   \|   FPS: 55.0   \|   QP: 22   \|   Czas: 00:00   \|   ETA: --:--   \|   Renderowanie...' and 'QP' not in 'Frame: 10 /...derowanie...' | Rozbieżność kontraktu wyświetlania QP; nie rozstrzygnięto. | FAIL |
| `tests/test_persistent_map_cache.py::test_expired_tile_revalidation_http_304` | AssertionError: assert b'\x89PNG\r\n...END\xaeB'\x82' == b'\x89PNG\r\n...END\xaeB'\x82' | Niezgodność bajtów PNG; zależność od kolejności znana, przyczyna nieustalona. | FAIL |
| `tests/test_persistent_map_cache.py::test_expired_tile_offline_fallback` | AssertionError: assert b'\x89PNG\r\n...END\xaeB'\x82' == b'\x89PNG\r\n...END\xaeB'\x82' | Niezgodność bajtów PNG; zależność od kolejności znana, przyczyna nieustalona. | FAIL |
| `tests/test_preview_map_rebuild_fix.py::test_disabled_intel_channel_keeps_idle_preview_geometry` | assert 554 == 86 | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_preview_range_markers_removal.py::test_preview_render_has_no_cut_region_overlay` | assert 'WYCI�TY FRAGMENT' not in '"""Mixin fo..._summary()\n' | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_registry_alias_5x.py::test_existing_layout_keys_unchanged` | subprocess.CalledProcessError: Command '['git', 'show', '8af7934:src/indicators/registry.py']' returned non-zero exit status 128. | Środowisko: brak obiektu Git 8af7934; potwierdzone. | FAIL |
| `tests/test_render_tab.py::TestExportOptions::test_encoder_options` | AssertionError: assert ['auto', 'nv', 'intel', 'cpu'] == ['auto', 'nv'...u', 'generic'] | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_render_tab_hdr_info_label.py::test_hlg_shows_selector_without_paragraph` | assert False | Fikstura: ukryty panel AMD; potwierdzone naprawą. | PASS w zestawie |
| `tests/test_render_tab_hdr_info_label.py::test_problem_messages_kept[ambiguous]` | assert False | Fikstura: ukryty panel AMD; potwierdzone naprawą. | PASS w zestawie |
| `tests/test_render_tab_hdr_info_label.py::test_problem_messages_kept[unknown]` | assert False | Fikstura: ukryty panel AMD; potwierdzone naprawą. | PASS w zestawie |
| `tests/test_render_tab_hdr_info_label.py::test_problem_messages_kept[pq]` | assert False | Fikstura: ukryty panel AMD; potwierdzone naprawą. | PASS w zestawie |
| `tests/test_render_tab_hdr_info_label.py::test_problem_messages_kept[mixed]` | assert False | Fikstura: ukryty panel AMD; potwierdzone naprawą. | PASS w zestawie |
| `tests/test_rt_quality_display.py::test_rt_compression_display_live_and_completed` | AttributeError: 'str' object has no attribute 'exists' | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_rt_quality_display.py::test_rt_compression_display_av1_live_and_completed` | AttributeError: 'str' object has no attribute 'exists' | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_shutdown_lifecycle.py::test_main_window_close_event_cancels_background_map_tasks` | assert None is not None | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_slope_rendering.py::test_slope_source_binding_uses_requested_source_only[fit]` | AssertionError: assert [('distance',...lope', 'fit')] == [('slope', 'fit')] | Plan pól telemetrii / schemat; kontrakt wymaga analizy. | FAIL |
| `tests/test_slope_rendering.py::test_slope_source_binding_uses_requested_source_only[gpmf]` | AssertionError: assert [('distance',...lope', 'fit')] == [('slope', 'fit')] | Plan pól telemetrii / schemat; kontrakt wymaga analizy. | FAIL |
| `tests/test_slope_rendering.py::test_slope_schema_registry_and_preset_are_configurable` | AssertionError: assert 'show_range_labels' in {'auto_scale', 'bar_style', 'decimals', 'field', 'font', 'form', ...} | Plan pól telemetrii / schemat; kontrakt wymaga analizy. | FAIL |
| `tests/test_solar_bar_title_clean.py::test_solar_bar_title_clean_at_all_values` | AssertionError: Expected title for val=1.0 | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_solar_bar_title_clean.py::test_title_with_unit_true_does_not_corrupt_percentage_bar` | IndexError: list index out of range | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_solar_bar_title_clean.py::test_distance_retains_title_with_unit_km` | assert False | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_solar_pct.py::test_solar_pct_exists_with_confirmed_fit_metadata` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_solar_pct.py::test_solar_pct_units_and_cadence_are_percentage_step_samples` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_solar_pct.py::test_zero_is_value_and_missing_is_none` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_solar_pct.py::test_solar_pct_is_not_aliased_to_solar` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_solar_pct.py::test_frame_data_and_precompute_use_the_same_solar_pct_step_value` | assert None is not None | Brak wskazanego FIT / parse zwraca None; dane i przyczyna do weryfikacji. | FAIL |
| `tests/test_telemetry_states_rate_aware.py::test_fast_telemetry_states_allocation_and_speed` | AttributeError: 'NoneType' object has no attribute 'replace' | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |
| `tests/test_telemetry_states_rate_aware.py::test_fast_telemetry_states_parity_sample` | AttributeError: 'NoneType' object has no attribute 'replace' | Nieustalona: wymaga izolowanej reprodukcji i analizy kontraktu. | FAIL |

## Osobne zadania i ograniczenia

- Ustalić aktualny kontrakt DJI i przygotować niezależne reprodukcje siedmiu testów.
- Zbadać Segment Bar, zgodność golden HUD, brak referencji i wpływ rzeczywistego zachowania aplikacji bez zmiany golden tylko dla statystyk.
- Przywrócić dane FIT i historię Git wyłącznie z potwierdzonego źródła; nie podstawiać inne dane ani nie zmieniać SHA bibliotek.
- Rozdzielić problemy sprzętu AMD, fikstur przygotowania HUD, ścieżek eksportu, QP i Qt; zbadać powtarzalność w izolacji oraz kolejności.
- Pozostałych 70 FAIL nie można uznać za PASS. Nie wykonano trzech napraw ani pełnej klasyfikacji przyczyn i ryzyka dla każdego przypadku.

## Bezpieczeństwo

Kod produkcyjny, renderery, DLL, algorytmy telemetryczne, konfiguracja i oryginalne dane nie były zmieniane. Nie wykonywano benchmarku, wydzielania audio ani końcowego remuksu jako osobnej operacji. `def_layout.json`, `active_layout.json`, `app_preferences.json`, `export_queue.json` po przebiegach mają odpowiednio SHA256 zaczynające się `75f40d26`, `47ab34ed`, `0869a3c8`, `38f7ee51`, zgodnie z raportem wejściowym. Nie uruchamiano worktree, git reset, push ani czyszczenia wskazanych MP4.

**Wynik: PARTIAL.** Liczba FAIL 75 → 70; pełna analiza i dwie kolejne grupy pozostają do zrobienia.
