# RAPORT — Izolacja konfiguracji w pytest: trwała naprawa zapisu do def_layout.json i wycieku stanu między testami

Data: 2026-11-07 · start: HEAD `67e6032` · zmiany wyłącznie w infrastrukturze testów

**Wynik: PASS.**

- **Przyczyna:** ustalona i odtworzona minimalnym przypadkiem.
- **Naprawa:** usuwa źródło (wyciek obiektów przez globalny singleton sygnałów oraz brak katalogu konfiguracji per test). Nie polega na samym cofaniu skutków.
- **Kolejności:** we wszystkich pięciu kolejnościach testów rzeczywiste pliki konfiguracji pozostały bajtowo identyczne, a strażnik nie wykrył ani jednego naruszenia.
- **Porażki w zestawie:** pozostałe porażki występują identycznie bez tej zmiany.
- **Testy wykluczone:** 10 wcześniejszych testów blokujących się lub wywracających proces (modalne okna dialogowe) — opis w pkt 7.

## 1. Dokładna przyczyna wycieku stanu

Łańcuch potwierdzony reprodukcją, a nie wnioskowaniem: wtyczka diagnostyczna `leakprobe.py` znakuje każdy `AppController` testem, który go utworzył, i loguje zapisy do repozytoryjnego pliku.

1. **Test A tworzy kontroler przypięty do repozytorium.**
   - Dotyczy `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export` oraz `tests/test_nvidia_p400_native_integration.py::test_p400_native_export_and_preview_2fps` i `::test_p400_native_export_cancellation`.
   - Każdy tworzy `AppController()` (plus `MainWindow`) bez własnego `base_dir`. Domyślny `base_dir` to katalog repozytorium (`controller.py:121`); lokalizuje też `ffmpeg.exe`, `ffprobe.exe` i `Video`.
   - Test qp_stats robi to **przed** `skip`, gdy brak danych, więc problem powstaje nawet przy pominiętym teście.
2. **Pozostawiony stan.**
   - `AppController.__init__` podłącza ~35 slotów, także lambdy z domknięciem na `self`, do **procesowego singletonu** `src.gui.qt.signals.get_signals()` (`controller.py:405–436`).
   - Singleton trzyma te połączenia, więc kontroler przeżywa swój test. Żaden test ani `conftest` nie resetowały singletonu ani nie odłączały kontrolerów.
3. **Test B:** `tests/test_settings_and_amd_export_logging.py::test_startup_preset_saved_only_by_green_button` (oraz `::test_clear_export_dir_only_clears_form`).
   - Używa własnego kontrolera z `base_dir` w `tmp_path` i klika „Zapisz ustawienia”.
   - `SettingsTab._on_save_settings_clicked` emituje **globalny** `sig_save_global_settings` (`settings_tab.py:642`).
4. **Zapis do repozytorium.**
   - Sygnał odbierają wszystkie żywe kontrolery, także te z testu A. Każdy wykonuje `_save_current_layout_to_default()` do `default_layout_path(self.base_dir)`, czyli do `<repozytorium>/def_layout.json`.
   - Zapisywany jest jego własny layout, w którym brak klucza `"integrations"`: `75f40d26… → 959ae697…`.

**Dlaczego tylko w szerokim przebiegu:** A i B muszą działać w tym samym procesie pytest. Uruchamianie plik po pliku (75 plików, jeden proces na plik) nigdy tego nie odtwarzało.

**Drugi znaleziony wyciek:** testy piszą bezpośrednio do `os.environ` bez przywracania. Przykład: `test_export_queue_gui_real_run.py` wywołuje `isolate_harness_config()`, które ustawia `TELEM_CONFIG_DIR`, oraz ustawia `APPDATA`, `TELEM_MAX_FRAMES`. Te zmienne przechodziły do wszystkich kolejnych testów sesji.

## 2. Minimalna reprodukcja

```text
python -m pytest -q tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export \
  tests/test_settings_and_amd_export_logging.py::test_startup_preset_saved_only_by_green_button
```

- **Przed naprawą:** repozytoryjny `def_layout.json` zapisany. Własny strażnik testu B zgłasza `repository def_layout.json must not be modified` (959ae697 ≠ 75f40d26).
- **Po naprawie:** `1 passed, 1 skipped`, plik bez zmian.

Trwała reprodukcja w repozytorium to `tests/test_pytest_config_isolation.py`. Test A zostawia żywy kontroler przypięty do repozytorium; test B emituje sygnał zapisu i sprawdza, że:

- singleton jest nowy;
- stary kontroler nie odpowiada;
- APPDATA i prywatny `def_layout.json` są inne;
- repozytoryjny plik jest bez zmian.

Wynik:

- **Na starym `conftest.py` (HEAD):** `test_b…` FAIL („global AppSignals singleton leaked from the previous test”) i `…_part2` FAIL (wyciek zmiennej środowiskowej).
- **Na nowym:** 5/5 PASS.

## 3. Zmienione pliki

`tests/conftest.py` (bez zmian w kodzie produkcyjnym):

1. **Katalog konfiguracji per test.**
   - Trwały wrapper `src.config_paths.default_layout_path`, instalowany przy imporcie conftest, przed importem jakiegokolwiek modułu aplikacji.
   - Przekierowuje **wyłącznie** ścieżkę repozytoryjną (`<repo>/def_layout.json`) do prywatnej kopii bieżącego testu.
   - Jawny `base_dir` testu i `TELEM_CONFIG_DIR` działają jak dotąd.
   - Wszystkie odczyty i zapisy layoutu w aplikacji idą przez tę funkcję (preset_mixin, controller, settings_tab, indicator_mixin, project_mixin, export_paths), więc zapis ustawień trafia wyłącznie do katalogu testowego.
2. **Fixture autouse `_per_test_isolation`.**
   - Każdy test dostaje niezależne `APPDATA`, `LOCALAPPDATA` (z junction do kopii fontów) i katalog z kopią `def_layout.json`.
   - Usuwa `TELEM_CONFIG_DIR`.
   - **Po teście przywraca całe `os.environ`.**
   - Podprocesy dziedziczą zmienne per test.
   - `assert_isolated()` po teście: wskazanie prawdziwych katalogów profilu daje **FAIL**.
3. **Reset singletonu sygnałów** przed każdym testem: `signals._signals = None`.
   - Obiekty wcześniejszych testów zostają przy starej instancji i nie odbierają sygnałów bieżącego testu.
   - Wyjątek: kontroler z fixture o zasięgu modułu/sesji (jedyny przypadek: `test_map_preload_etap1b_runtime.py::ctrl`) zachowuje swoją instancję dla testów tego modułu.
4. **Strażnik bajtowy** repozytoryjnego `def_layout.json` z poprzedniego etapu **pozostaje** jako ostatnia linia obrony. Każda zmiana inną drogą jest cofana, a test oznaczany jako **FAIL**. Nie jest traktowany jako rozwiązanie.

Nowy plik `tests/test_pytest_config_isolation.py`: regresja łańcucha A→B, przywracanie środowiska, zachowanie jawnego `base_dir` i `TELEM_CONFIG_DIR`.

**Nie zmieniono:**

- kodu produkcyjnego, w tym zasad zielonego przycisku zapisu;
- rendererów i DLL (NVIDIA `b7dedb9a`);
- NVIDIA Native, Generic D3D11, mapy Q, cache kompasu i Segment Bar;
- logiki FIT/GPX/GPMF;
- konfiguracji użytkownika.

Narzędzia diagnostyczne (`leakprobe.py`, `hangguard.py`, `run_orders.py`, `baseline.py`, `perfile.py`) leżą w scratchpad sesji, poza repozytorium.

## 4. Wyniki różnych kolejności testów

### Zestaw

- 124 pliki testów GUI, ustawień, presetów i kolejki (wszystkie `tests/test_*.py` odwołujące się do `AppController`, `MainWindow`, zakładek, kolejki, presetów, `def_layout` lub `get_signals`) — łącznie ok. 1 230 testów.
- Do tego oryginalny szeroki wybór `-k "hud_report or streaming or export_log or availability or nvidia or generic or isolation or queue"`.

### Wyniki z nową izolacją

Przy każdym przebiegu SHA256 czterech plików przed i po; „naruszenia” = zgłoszenia strażnika lub `assert_isolated`.

| kolejność | wynik | pliki użytkownika + repo | naruszenia izolacji |
|---|---|---|---|
| alfabetyczna | 75 failed, 1117 passed, 38 skipped, 5 deselected | **bez zmian** | **0** |
| odwrócona | 72 failed, 1116 passed, 38 skipped, 9 deselected | **bez zmian** | **0** |
| losowa (seed 11) | 74 failed, 1114 passed, 38 skipped, 9 deselected | **bez zmian** | **0** |
| losowa (seed 22) | 74 failed, 1114 passed, 38 skipped, 9 deselected, 1 error | **bez zmian** | **0** |
| szeroki `-k` (oryginalny przebieg z incydentem) | 9 failed, 340 passed, 18 skipped, 1 error (kolekcja) | **bez zmian** | **0** |

### Szeroki `-k`

- `test_settings_and_amd_export_logging` (wcześniej ERROR ×4–5 przez zapis do repozytorium) **przechodzi**. Strażnik nie zadziałał ani razu.
- 9 porażek to dokładnie zestaw bazowy z poprzednich raportów (golden HUD, manifest Intel/P400, binarka Pascal, brak QSV, katalog eksportu, `test_amd_live_mux…`, `test_generic_p1…`, `test_intel_queue_native_fallback…`, `test_universal_export_logging…`).
- Błąd kolekcji to `test_auto_telemetry_source_order.py` (ImportError `TelemetryOrchestrator`).

### Porównanie z bazą (stary `conftest.py` z HEAD)

**Pełny zestaw 124 plików na starym `conftest.py` nie daje się w ogóle ukończyć.** W 15 kolejnych próbach proces pytest padał z naruszeniem pamięci (0xC0000005) za każdym razem w innym teście GUI:

- `test_intel_runtime_capabilities…`;
- `test_master_p1_acceptance` ×2;
- `test_mp4_inspector` ×3;
- `test_nvidia_cuda_preview…`;
- `test_nvidia_p400_native_integration` ×3;
- `test_preview_*` ×3;
- `test_qp_analyzer` ×2.

Wszystkie te testy przechodzą z nową izolacją. To spójne z przyczyną: martwe obiekty Qt z wcześniejszych testów nadal odbierały sygnały.

Aby sprawdzić, czy ~72–75 porażek pochodzi z nowej izolacji, **każdy z 36 plików z porażkami uruchomiono osobno**: na starym `conftest.py` oraz na nowym (osobny proces, bez wpływu innych plików). **Wynik: 36/36 identyczne** (te same porażki, ten sam status). Porażki istniały wcześniej i nie są skutkiem tej zmiany.

## 5. Stan konfiguracji przed i po

| plik | przed zadaniem | po każdym przebiegu i na końcu |
|---|---|---|
| repozytoryjny `def_layout.json` | `75f40d26` (= HEAD) | `75f40d26` |
| `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json` | `47ab34ed` | `47ab34ed` |
| `%APPDATA%\SportCamHUD\app_preferences.json` | `0869a3c8` | `0869a3c8` |
| `%APPDATA%\SportCamHUD\export_queue.json` | `38f7ee51` | `38f7ee51` |

Uwagi:

- Tymczasowe podmiany `tests/conftest.py` na wersję z HEAD (pomiar bazy) wykonywał skrypt z automatycznym przywróceniem (`finally`). Hash nowej wersji `bbc8d3fc` sprawdzony po każdej podmianie.
- Po zakończeniu nie działa żaden proces pytest, python ani ffmpeg.

## 6. Wyniki regresji

- **Zestaw celowany: 163 passed.** Obejmuje:
  - zielony przycisk i preset startowy: `test_settings_and_amd_export_logging`, `test_settings_skip_pauses_persistence`, `test_default_export_dir_settings`;
  - przywracanie sesji: `test_session_working_layout`, `test_gui_v3_runtime_acceptance`, `test_map_deflayout_lifecycle`;
  - kolejkę: `test_export_queue_basic/lifecycle/scheduler_lifecycle`, `test_queue_counters_and_snapshot`;
  - GUI Lean: `test_layout_ownership_and_lean_calibration`, `test_visual_edit_and_lean_icon`;
  - diagnostykę HUD INDICATORS: `test_export_hud_report`, `test_export_hud_report_backends`;
  - dostępność GUI i kolejki: `test_queue_hud_availability_parity`;
  - izolację: `test_user_data_isolation`, `test_pytest_config_isolation`.
- **Rzeczywisty eksport z kolejki** (NVIDIA Native, GX010427 + FIT, 300 klatek, P1, 5M, podgląd; `tools/queue_restart_harness.py`):
  - status `done`, exit 0;
  - HEVC Main 10 / HLG (`arib-std-b67`, bt2020), 300 pakietów, rotacja −180;
  - AAC LC przez `[NVIDIA LIVE MUX] audio=copy` (bez wydzielania audio i remuksu);
  - `Default VBR`, QP mean 38,02; podgląd 3/3; W/Wh w logu;
  - DLL `b7dedb9a`;
  - **strumień wideo bitowo identyczny** z eksportem tej samej konfiguracji z poprzedniego etapu (`MD5 32550137…`).

## 7. Pozostałe wcześniejsze problemy (nie naprawiane w tym zadaniu)

Testy blokujące proces. Wykluczone z przebiegów kolejności (`--deselect`), bo zatrzymywały lub wywracały cały proces pytest:

| test | sam, stary `conftest.py` (HEAD) | sam, nowy `conftest.py` | w przebiegach kolejności |
|---|---|---|---|
| `test_amd_decode_gui_switch.py::test_render_tab_amd_decode_switch` | HANG | HANG | blokada |
| `test_export_lifecycle_p1_fixes.py::test_cancel_then_immediate_render_blocked_until_stopped` | HANG | HANG | blokada |
| `test_render_progress_single_source.py::test_stale_cancelled_generation_cannot_replace_active_export_status` | HANG | HANG | crash 0xC0000005 |
| `test_render_progress_single_source.py::test_preview_stop_does_not_cancel_render` | HANG | HANG | crash 0xC0000005 |
| `test_render_progress_single_source.py::test_render_tab_indeterminate_progress_mode_lifecycle` | HANG | HANG | crash 0xC0000005 |
| `test_nvidia_displaymatrix_fast.py::test_64bit_large_box_handling` | HANG | HANG | blokada (szeroki `-k`) |
| `test_gui_recovery_states.py::test_connection_exception_restores_buttons[garmin/strava/strava_oauth]` | PASS | PASS | crash 0xC0000005 tylko w kolejności odwróconej |
| `test_gui_recovery_states.py::test_license_documents_resolve_from_application_root_not_cwd` | PASS | PASS | crash 0xC0000005 tylko w kolejności odwróconej |

Sześć testów blokuje się zawsze, także samodzielnie i bez tej zmiany.

Cztery testy `test_gui_recovery_states` przechodzą samodzielnie w obu wersjach, a wywracają proces tylko w jednej długiej sekwencji. Bazy dla tej sekwencji nie da się zmierzyć: stary `conftest.py` wywraca pełny zestaw jeszcze wcześniej (pkt 4).

- **Mechanizm:** test wywołuje `RenderTab._on_render()` (lub podobne akcje GUI) bez kontrolera i bez wczytanego wideo. Kod otwiera modalne `QMessageBox.warning("Brak wczytanego pliku wideo…")`, które w trybie offscreen blokuje się lub wywraca proces.
- **Zalecenie:** w osobnym zadaniu dodać do tych testów `monkeypatch` `QMessageBox` (jak robi `test_settings_and_amd_export_logging`).
- **Pierwsza próba przebiegów kolejności czekała ok. 8 h** na pierwszym z tych testów, bo mój watchdog oparty na `faulthandler` nie zadziałał. Został zastąpiony kontrolą bezczynności logu (4 min), która kończy wyłącznie własny proces pytest.

Pozostałe porażki wcześniejsze:

- ok. 72–75 porażek w 36 plikach zestawu GUI, identycznych bez tej zmiany (pkt 4), m.in. `test_solar_pct`, `test_dji_action2_none_fix`, `test_etap10t2_segment_gui_hardening`, `test_render_tab_hdr_info_label`, `test_golden_parity_etap4`;
- 9 porażek szerokiego `-k` (pkt 4);
- ImportError w `test_auto_telemetry_source_order.py`.

Niestabilne zależnie od kolejności, w nowej izolacji raz zawodzą, raz nie (nie badane): `test_gui_theme_manager` (2 testy), `test_persistent_map_cache` (2), `test_shutdown_lifecycle`, `test_generic_p1_profiles_preview_power`, `test_universal_export_logging`.

Podprocesy inne niż pytest uruchamiane przez testy (narzędzia, aplikacja w trybie harness) dziedziczą izolowane APPDATA/LOCALAPPDATA. Przekierowanie `default_layout_path` działa tylko w procesie pytest; dla nich ochronę zapewniają ich własne `isolate_harness_config` oraz strażnik bajtowy.

## 8. Podsumowanie

| kryterium | wynik |
|---|---|
| łańcuch A → stan → B → zapis ustalony reprodukcją | PASS |
| minimalna reprodukcja (2 testy) i trwały test regresji | PASS |
| niezależny katalog konfiguracji per test, zapis tylko do katalogu testowego | PASS |
| reset singletonu i zmiennych środowiskowych między testami | PASS |
| podprocesy dziedziczą izolowane środowisko | PASS |
| naruszenie izolacji = FAIL (strażnik + `assert_isolated`) | PASS |
| 5 kolejności: pliki konfiguracji niezmienione, 0 naruszeń | PASS |
| porażki = stan bazowy (36/36 plików identycznie) | PASS |
| regresja (presety, sesja, kolejka, ustawienia, Lean, HUD INDICATORS, dostępność, eksport) | PASS |
| **Całość** | **PASS** (z udokumentowanymi wcześniejszymi problemami w pkt 7) |
