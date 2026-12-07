# RAPORT P10.58G2: Kontrola zamykania kolejki z wycięciami A/B (Intel Native → Generic D3D11)

Data: 2026-12-07
Gałąź: `main`
Minimalny commit bazowy: `a6a08c8b0ff63870ebd8275cadb3462ecf0105a3`
Końcowy commit: `47728346aa53dff77d6169e684dd3664685c0f4e`
Środowisko: Windows, Intel Iris Xe (`0x8086:0x46a8`), Python `3.14.8`

---

## 1. Podsumowanie wykonawcze

Odtworzono dokładnie pojedynczy przypadek kolejki z wycięciem A/B (`--cut 1.0:2.0`, 60 klatek, podgląd GPU ON, fallback `Intel Native (hevc_sdr)` → `Generic D3D11 (hevc_qsv)`) i zidentyfikowano rzeczywistą przyczynę zawieszenia harnessu po `[QUEUE DRAINED]`:
- **Przyczyna główna**: w `src/gui/qt/_mixins/render_mixin.py` podczas preflightu wycięć A/B (`_cut_msg` zwracane przez `cut_support("generic")`) kod emitował `sig_export_path_warning.emit(_cut_msg)` nawet w trybie kolejki. Slot `RenderTab._on_export_path_warning` w `src/gui/qt/tabs/render_tab.py` otwierał **modalne** okno `QMessageBox.warning(self, tr("Domyślny folder eksportu"), ...)`.
- Wewnątrz zagnieżdżonej modalnej pętli `exec()` okna `QMessageBox.warning` Qt przetworzyło cały dalszy przebieg eksportu (`[QUEUE PROGRESS]`, `[RENDER DONE]`, `[QUEUE SLOT RELEASED]`, `[QUEUE DRAINED]`), ale wywołanie `app.processEvents()` w `tools/queue_restart_harness.py` (`cmd_run`) nigdy nie wróciło, ponieważ w trybie `QT_QPA_PLATFORM=offscreen` nikt nie zamknął modalnego okna dialogowego.
- Wprowadzono właściwą poprawkę w źródłach aplikacji oraz harnessie (`47728346aa53dff77d6169e684dd3664685c0f4e`), potwierdzono pełne zamknięcie zarówno `queue_restart_harness.py`, jak i normalnej aplikacji (`MainWindow.close()`), oraz zweryfikowano zgodność liczby klatek (`60/60`) i długości eksportu (`2.002000 s`) z zakresem A/B przy zachowanym LIVE MUX.

---

## 2. Diagnostyka i zrzut stosów przy zawieszeniu

### 2.1 Odtworzenie przed poprawką (`tools/queue_restart_harness.py`)
Po zakolejkowaniu i uruchomieniu zadania `intel` (`hevc_sdr`) + `--cut 1.0:2.0` (`--frames 60`, `--preview`) na próbce 4K SDR Full (`-180°`) z telemetrią FIT proces zakończył renderowanie (`[GENERIC D3D11] finish: frames=60 packets=60 finish=246.7 ms rc=0`, `[RENDER DONE]`, `[PROC] render thread exit`, `[QUEUE SLOT RELEASED]`, `[QUEUE DRAINED]`), po czym zawiesił się na ponad `10 s` bez wyjścia z `cmd_run`.

Zebrane stosy wątków Pythona (`sys._current_frames` + `faulthandler.dump_traceback`) przed zakończeniem procesu wykazały jednoznacznie:
- **`MainThread` (`daemon=False`)** zablokowany na:
  - `tools/queue_restart_harness.py:101` → `app.processEvents()`
  - `src/gui/qt/tabs/render_tab.py:5196` → `_on_export_path_warning`: `QMessageBox.warning(self, tr("Domyślny folder eksportu"), tr_text(str(message)))`
- **`TeleM-ExportQueue` (`daemon=True`)**: w stanie spoczynku na `self._scheduler_event.wait(timeout=1.0)` w `src/gui/export_queue.py:1269` (`_paused=True` po `QUEUE DRAINED`).
- **`MPVEventHandlerThread` (`daemon=True`)**: normalne oczekiwanie w `mpv.py:689` (`_mpv_wait_event`).
- **`Thread-1 (worker)` (`daemon=True`)**: normalne oczekiwanie w `src/gui/qt/_mixins/preview_mixin.py:199` (`self._comp_queue.get(timeout=0.2)`).
- **`TeleM-RenderWorker`**: już zakończony przed `QUEUE DRAINED` (`[PROC] render thread exit`).
- **Procesy potomne (`children=[]`)**: brak jakichkolwiek pozostałych procesów `ffmpeg.exe` ani workerów HUD (`[PROC] registry empty`).

### 2.2 Klasyfikacja przyczyn według listy kontrolnej

| Obszar | Status przed poprawką | Wniosek |
|---|---|---|
| Sam harness (`queue_restart_harness.py`) | Zawieszał się w `cmd_run` (`app.processEvents()`) przez modalny `QMessageBox.warning`; nie wywoływał też jawnego `_shutdown` przy wyjściu | Wyzwalaczem był modalny dialog z aplikacji, a w harnessie dodano jawne zamknięcie kolejki/MPV/okna `_shutdown()` |
| Zamykanie `MainWindow` (`closeEvent`) | W normalnej aplikacji `window.close()` zamykało okno wraz z podrzędnym oknem modalnym (`MAIN_EXIT code=0`, `MAIN_RETURNED`), jednak w trakcie sesji desktopowej modalny `QMessageBox.warning` o mylącym tytule `"Domyślny folder eksportu"` blokował interakcję z oknem | Naprawiono po stronie aplikacji (brak modalnego dialogu z preflightu cięć i brak popupów w kolejce) |
| Pozostawiony worker | Brak (`TeleM-RenderWorker` kończył się przed `QUEUE DRAINED`; `preview_mixin` worker zamyka się czysto w `shutdown_playback`) | Nie dotyczy |
| Scheduler kolejki (`TeleM-ExportQueue`) | Brak zakleszczenia (`QUEUE DRAINED` zamyka serię poprawnie, `stop()` wybudza pętlę natychmiast) | Nie dotyczy |
| Podgląd MPV (`MPVEventHandlerThread`) | Brak zawieszenia (`player.terminate()` poprawnie zatrzymuje rdzeń i wątek zdarzeń) | Nie dotyczy |
| Procesy potomne (`ffmpeg.exe`, HUD workery) | Brak (`[PROC] registry empty`, `children=[]`) | Nie dotyczy |

### 2.3 Zamykanie normalnej aplikacji przed poprawką
Uruchomiono pełny `src.gui.qt.application.main()` z izolacją danych użytkownika dla tego samego zadania kolejki A/B i wywołano `window.close()` po wykryciu ukończenia kolejki:
- W chwili ukończenia zadania `QApplication.activeModalWidget()` wskazywał na otwarty `<PySide6.QtWidgets.QMessageBox(...)>`.
- Programowe `window.close()` zamknęło okno wraz z potomnym oknem `QMessageBox` i doprowadziło do czystego zamknięcia (`[PROC] playback stopped; MPV and compositing worker joined`, `[PROC] GUI closeEvent complete`, `[PROC] aboutToQuit`, `MAIN_EXIT code=0`, `MAIN_RETURNED`, `rc=0`).
- Ponieważ jednak modalny `QMessageBox.warning` pojawia się również w kolejce normalnej aplikacji (blokując okno główne do kliknięcia OK przez użytkownika i duplikując niemodalny komunikat z `_apply_native_resolution_route`), przyczynę usunięto u źródła.

---

## 3. Wprowadzone zmiany

1. **`src/gui/qt/_mixins/render_mixin.py`**:
   - Usunięto błędną emisję `self.signals.sig_export_path_warning.emit(_cut_msg)` podczas preflightu wycięć A/B (zachowano log `[CUT PREFLIGHT]`). Routing `Intel Native → Generic D3D11` jest już raportowany niemodalnie przez `RenderTab._apply_native_resolution_route` w trybie bezpośrednim oraz bezokienkowo w `lbl_stats` i logu w trybie kolejki.
   - Zabezpieczono awaryjne ostrzeżenie o niedostępnej lokalizacji docelowej przed emisją w zadaniach kolejki (`if not options.get("_queue_job_id"):`).
2. **`src/gui/qt/tabs/render_tab.py`**:
   - Wydzielono wspólny helper `_show_nonmodal_notice(...)` (niemodalny `QMessageBox` z `Qt.NonModal`, `setModal(False)`, `WA_DeleteOnClose`, auto-zamknięcie po `20 s`), współdzielony przez `_apply_native_resolution_route` i `_on_export_path_warning`.
   - W `_on_export_path_warning` dodano tłumienie w trybie aktywnego zadania kolejki oraz zastąpiono blokujące `QMessageBox.warning(...)` wywołaniem `_show_nonmodal_notice(...)`.
3. **`tools/queue_restart_harness.py`**:
   - Dodano funkcję `_shutdown(app, ctrl, win, rt)` wywoływaną w `cmd_enqueue` i `cmd_run` (zatrzymanie `ExportQueue`, `wait_qp_idle(3.0)`, `shutdown_playback()`, `cleanup_temporary_resources()`, `win.close()`) oraz raportowanie `window_closed` w `run_report.json`.
4. **`tests/test_p10_58g2_queue_cut_shutdown.py`**:
   - Dodano testy regresyjne sprawdzające brak emisji `sig_export_path_warning` dla wycięć A/B i kolejkowego fallbacku ścieżki oraz niemodalność / tłumienie kolejki w `RenderTab._on_export_path_warning` z `modal_spy`.

---

## 4. Weryfikacja po poprawce

### 4.1 Krótki test regresyjny `pytest`
Polecenie:
`py -3.14 -m pytest tests/test_p10_58g2_queue_cut_shutdown.py tests/test_export_ranges.py tests/test_resolution_route.py tests/test_p10_57e_pascal_gauge_and_close_queue.py tests/test_export_queue_lifecycle.py tests/test_export_queue_scheduler_lifecycle.py tests/test_universal_export_logging.py tests/test_settings_and_amd_export_logging.py tests/test_intel_queue_native_fallback_hwdownload.py -q`
- Wynik: **`112 passed` w `40.97s`**.

### 4.2 Kanoniczny harness kolejki (`tools/queue_restart_harness.py`)
Przebieg dla `intel` (`hevc_sdr`), `--cut 1.0:2.0`, `--frames 60`, `--preview`:
- Proces zakończył się samoczynnie z kodem **`0`** w `45.1s` (`"status": "done"`, `"counts": {"total": 1, "done": 1, "error": 0}`, `"partials_locked": []`, `"window_closed": true`).
- Logi zamknięcia: `[QUEUE DRAINED]` → `[PROC] playback stopped; MPV and compositing worker joined` → `[PREVIEW RESOURCE RELEASE] reason=app_shutdown worker_alive=0` → `[PROC] GUI closeEvent complete`.

### 4.3 Normalna aplikacja po poprawce (`src.gui.qt.application.main()`)
Ten sam scenariusz kolejki A/B wykonany przez produkcyjne `MainWindow` i zamknięcie `window.close()`:
- `activeModalWidget=None` (brak jakiegokolwiek okna modalnego po eksporcie i w trakcie kolejki).
- Czyste zamknięcie: `[PROC] playback stopped; MPV and compositing worker joined`, `[PROC] GUI closeEvent complete`, `[PROC] aboutToQuit`, `[PROC] QApplication returned rc=0`, `MAIN_EXIT code=0`, `MAIN_RETURNED`, `rc=0`.

### 4.4 Zgodność liczby klatek, długości i zakresu A/B (LIVE MUX)
Analiza pliku wyjściowego (`ffprobe`, pełne dekodowanie `ffmpeg -f null -` oraz porównanie luminancji klatek i obwiedni audio ze źródłem):
- Strumień wideo: `hevc` (`Main`), `3840x2160`, `yuvj420p`, `bt709/bt709/bt709/pc`, `30000/1001 fps`, **`nb_frames=60`**, **`duration=2.002000 s`**.
- Strumień audio (LIVE MUX): `aac` (`LC`), `nb_frames=95`, **`duration=2.002000 s`** (`av_diff=0.0 s`, brak wydzielania audio).
- Dekodowanie: `DECODE_RC=0`.
- Zgodność z zakresem A/B (wycięcie `[1.0, 2.0)` ⇒ zachowane segmenty `[0.000, 1.001)` oraz `[2.002, 3.003)`):
  - `video_frames_got=60`, `video_frames_expected=60`
  - Korelacja luminancji z wyciętym A/B: **`r = 0.9999`** (segment 1 `[0..30)`: `r = 0.9997`, segment 2 `[30..60)`: `r = 0.9985`; dla porównania wariant bez cięcia miał `r = 0.9789`).

### 4.5 Spójność runtime
- `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,app --check` → **`provision: OK`**.

---

## 5. Wniosek dla wydania 1.18

Naprawiono faktyczną przyczynę zawieszenia harnessu (modalne `QMessageBox.warning` z preflightu A/B blokujące pętlę zdarzeń w trybie kolejki/offscreen oraz normalnej kolejce GUI) i potwierdzono czyste zamykanie zarówno harnessu, jak i normalnej aplikacji po eksporcie A/B. **Brak blokady dla wydania 1.18.**
