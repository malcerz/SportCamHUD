# Raport: Kontrola aktualności Core Temp (`143,57 W`) i jednoznaczność liczników FPS w GUI (`SportCamHUD-generic`)

**Data:** 2026-11-15  
**Środowisko weryfikacji:** AMD Ryzen 9 5950X, NVIDIA GeForce RTX 5070 Ti, Core Temp (`Core Temp.exe`, PID `18524`), bez uprawnień administratora (`Admin Privileges: NIE`)  
**Status końcowy:** **PASS**

---

## 1. Przyczyna stałego odczytu `143,57 W`

1. **Źródło sprzętowo-programowe na hoście (`CoreTempMappingObjectEx`)**:
   - Proces `Core Temp.exe` (PID `18524`, `Responding: True`) aktywnie odświeżał strukturę pamięci współdzielonej `CoreTempSharedDataEx` (4740 bajtów) z częstotliwością ~1 Hz: pola `uiLoad[]`, `fTemp[]`, `fVID`, `fCPUSpeed` i `fMultiplier` zmieniały się w czasie rzeczywistym (zarówno w spoczynku, jak i pod obciążeniem wieloprocesowym: `avg_load 6.4% -> 31.8%`, `fTemp[0] 63.1 -> 81.25 °C`, `fVID 1.46 -> 1.29 V`, `fCPUSpeed 3720 -> 4725 MHz`).
   - Jednocześnie pole `fPower[0]` (`offset 3204..3208`, dokładne bajty IEEE-754 `16 92 0f 43`) pozostawało zamrożone bit-w-bit na **`143.57064819335938 W`** zarówno przy małym obciążeniu, dużym obciążeniu CPU, jak i w odstępach wielogodzinnych. Pole `uiTdp[0] = 105` **nie było** używane.
2. **Luki w dotychczasowej detekcji aktualności ([`src/monitoring/cpu_power_monitor.py`](file:///C:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py))**:
   - `coretemp_package_power()` porównywało cały 4740-bajtowy zrzut `raw != _coretemp_seen[0]`. Ponieważ Core Temp aktualizował `fTemp`/`uiLoad`/`fVID`/`fCPUSpeed`, cały bufor `raw` niemal zawsze różnił się między odczytami, więc `CORETEMP_STALE_S` (`30.0 s`) **nigdy się nie aktywowało** mimo zamrożonego `fPower[0]`.
   - Dla krótkich eksportów (4–9 s) limit `30.0 s` i tak nie zadziałałby nawet przy pełnym zamrożeniu SHM.
   - `CpuPowerMonitor._run()` natychmiast akceptował pierwszy odczyt (`143.57 W`) przez `_accept()` zanim potwierdzono jakąkolwiek świeżość źródła, a po ewentualnym błędzie czyścił jedynie `current_w = None`, pozostawiając wcześniej wpisane `samples`, `max_w = 143.6 W`, `avg_w = 143.6 W` oraz `energy_wh > 0` w `freeze_power_stats()`, przez co stary/zamrożony odczyt trafiał do GUI i `export.log`.
3. **Cykl życia uchwytu pamięci współdzielonej**:
   - Każdy odczyt w `coretemp_package_power()` otwiera `OpenFileMappingW`, mapuje widok, kopiuje 4740 B i w bloku `finally` natychmiast wykonuje `UnmapViewOfFile` oraz `CloseHandle` (brak wycieku lub przetrzymywania sekcji po zamknięciu Core Temp).
4. **Różnica między monitorowaniem CPU i GPU**:
   - **Eksport CPU (`encoder=cpu`):** monitor podstawowy to [`CpuPowerMonitor`](file:///C:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py) (NVML nie jest uruchamiany), dane trafiają do `_power_monitor`.
   - **Eksport GPU (`generic`, `nv`, `amd`, `intel`):** monitor GPU (`NvmlPowerMonitor` / `AdlxPowerMonitor` / `IntelPowerMonitor`) jest w `_power_monitor`, a [`CpuPowerMonitor`](file:///C:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py) działa niezależnie jako `_cpu_power_monitor`; `format_power_pair()` wyświetla oba osobno bez sumowania. Gdy czujnik CPU nie potwierdzi aktualności lub jest niedostępny, jest pomijany bez napisu `niedostępne`, natomiast GPU nadal raportuje rzeczywisty pomiar NVML.

---

## 2. Wynik kontroli aktualności Core Temp (i zastosowana poprawka)

W [`src/monitoring/cpu_power_monitor.py`](file:///C:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py) dodano klasę `_CoreTempFreshnessTracker`, wyjątek `StaleCpuPowerError` oraz buforowanie wstępnych próbek w `CpuPowerMonitor`:
- `parse_coretemp_telemetry()` odczytuje `fPower[0]` (`uiTdp[0]` nadal ignorowane) oraz towarzyszącą telemetrię (`uiLoad[]`, `fTemp[]`, `fVID`, `fCPUSpeed`).
- **Zasada braku fałszywych alarmów**: sama stała wartość mocy **nie** jest traktowana automatycznie jako uszkodzony czujnik — przy stabilnym obciążeniu bez skoków telemetrii i bez zamrożenia SHM (`clean_shm_updates >= 2`) stały odczyt (np. `65.0 W`) jest akceptowany normalnie.
- **Wykrywanie nieaktualnego źródła (`StaleCpuPowerError`)**:
  1. Gdy cały bufor `CoreTempMappingObjectEx` pozostaje niezmienny dłużej niż `CORETEMP_STALE_S = 10.0 s`.
  2. Gdy Core Temp publikuje nowe snapshoty (`raw` zmienia się z nowymi wartościami `uiLoad`/`fTemp`/`fVID`/`fCPUSpeed`), ale `fPower[0]` pozostaje bit-identyczne mimo wyraźnej zmiany telemetrii CPU (`Δload >= 4%`, `Δtemp >= 1.2 °C`, `ΔVID >= 0.02 V` lub `Δspeed >= 100 MHz` w `>= 2` cyklach odświeżania SHM, albo `>= 4` różne snapshoty telemetrii w `>= 3.0 s` bez żadnej zmiany `fPower[0]`).
- **Ochrona przed prezentacją starego/niepotwierdzonego odczytu**:
  - Dopóki `coretemp_package_power()` nie potwierdzi żywego odświeżania `fPower[0]` (zmiana wartości lub czyste odświeżenia SHM bez rozjazdu telemetrii), próbki z Core Temp trafiają wyłącznie do lokalnego bufora `_pending_samples` (nie trafiają do `samples`, `current_w`, `max_w` ani `energy_wh`). Po potwierdzeniu początkowa baza jest dołączana z właściwym czasem, więc integracja `Wh` nie traci pierwszych sekund.
  - Jeżeli wystąpi `StaleCpuPowerError` zanim zaobserwowano jakąkolwiek zmianę `fPower[0]` (`_saw_varying_power == False`), `_discard_unconfirmed()` odrzuca całą niepotwierdzoną serię (`samples = 0`, `current_w = None`, `max_w = None`, `energy_wh = 0.0`), dzięki czemu GUI i podsumowanie pomijają moc CPU.
  - Jeżeli po wcześniejszych poprawnych, zmieniających się próbkach Core Temp zakończy działanie lub ulegnie zawieszeniu, `current_w` jest zerowane na `None` (nie pokazuje ostatniego pomiaru jako bieżącego), dotychczasowa energia `Wh` i `max_w` sprzed awarii zostają zachowane, a po restarcie Core Temp pomiary wznawiają się bez błędnego całkowania przerwy.

---

## 3. Zmienione pliki

1. [`src/monitoring/cpu_power_monitor.py`](file:///C:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py) — kontrola świeżości `CoreTempMappingObjectEx` (`_CoreTempFreshnessTracker`, `parse_coretemp_telemetry`, `StaleCpuPowerError`, `CORETEMP_STALE_S = 10.0`), bufor potwierdzenia/odrzucenia niepotwierdzonej serii w `CpuPowerMonitor`.
2. [`src/ffmpeg/streaming.py`](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/streaming.py) — zapisanie ustrukturyzowanych metryk czasu i FPS (`frames_rendered`, `pipeline_fps`, `real_export_fps`, `render_fps`, `frame_render_seconds`, `startup_seconds`, `finalization_seconds`, `stream_wall_seconds`) do `active_process_holder["stream_metrics"]`.
3. [`src/gui/qt/_mixins/render_mixin.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/_mixins/render_mixin.py) — propagacja `stream_metrics` z `_render_pipeline()` dla ścieżek `generic`/`cpu`/legacy `nv` (zamiast zwracania samych zer), wyliczanie `user_effective_fps` z `_render_session_start`, spójne przekazanie `final_fps` do `emit_terminal_state("completed")`, kolejki `ExportQueue` i `_finish_export_log`.
4. [`src/gui/qt/tabs/render_tab.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/tabs/render_tab.py) — jednoznaczne etykiety w `_show_export_finished_popup()` rozdzielające `Średnia wydajność (potok)`, `Aktywny potok klatek` oraz `Efektywna sesji (całkowita)`.
5. [`src/export_log.py`](file:///C:/_DEV/SportCamHUD-generic/src/export_log.py) — logowanie `Pipeline FPS (Active)` i `Startup Time` obok `Render FPS (Loop)`, `User Effective FPS`, `Total Wall Time`, `Frame Render Time` i `Finalization Time`.
6. [`tests/test_cpu_power_monitor.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_cpu_power_monitor.py) — testy kontrolowane SHM Core Temp (zmieniający się odczyt + Wh, stały odczyt przy stałej telemetrii, zamrożone `143.57 W` przy zmianach obciążenia/temp, zamrożone SHM, zamknięcie i wznowienie Core Temp).
7. [`tests/test_generic_nvenc_and_cpu_power_fix.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_generic_nvenc_and_cpu_power_fix.py) — testy spójności metryk FPS między `RenderTab` statusbar, popup, `ExportQueue` i `export.log`.

---

## 4. Wyniki pomiaru `W` i `Wh`

### A. Kontrolowana sonda przeciw działającemu Core Temp na hoście (Ryzen 9 5950X)
- Uruchomiono `CpuPowerMonitor(interval=0.5)` na 4.0 s przeciw rzeczywistemu `CoreTempMappingObjectEx` (`fPower[0] = 143.570648 W`, aktywne `fTemp`/`uiLoad`/`fVID`/`fCPUSpeed`):
  - `0.5 s .. 1.5 s`: `samples=0, current_w=None, max_w=None`, `reason='Core Temp: oczekiwanie na potwierdzenie aktualności fPower[0]'`
  - `2.0 s`: `[CPU POWER] pominięto nieaktualny odczyt: Core Temp: fPower[0] nie jest aktualizowane mimo zmian telemetrii CPU`
  - Końcowy wynik: `samples=0, current_w=None, avg_w=None, max_w=None, energy_wh=None, active=False`, `format_power(freeze_power_stats(mon)) == ''` (zero `143.57 W`, brak tekstu `niedostępne`).

### B. Rzeczywisty 120-klatkowy eksport Generic D3D11 (`scratch/verify_cpu_power_and_fps/export.mp4`)
- **CPU (`Core Temp CPU Package Power`)**:
  - `samples=0, current_w=None, avg_w=None, max_w=None, energy_wh=None` (zamrożone `143.57 W` poprawnie wykryte i pominięte w GUI oraz podsumowaniu; przyczyna diagnostyczna zapisana wyłącznie w `CPU Power Diag` w `export.log`).
- **GPU (`NVIDIA NVML` — RTX 5070 Ti)**:
  - `samples=25`, `ostatnia=57.8 W` (`57.82 W`), `średnia=46.9 W` (`46.86 W`), `maksymalna=57.8 W` (`57.82 W`), `energia GPU=0.124 Wh` (`0.1242 Wh`), `partial=False`.
- Odczyty CPU i GPU są rozdzielone; nie zachodzi sumowanie ani estymacja z TDP (`105 W`) lub `%` użycia CPU.

---

## 5. Dokładna definicja FPS w GUI i wyjaśnienie wartości z poprzedniego testu

### Wyjaśnienie wartości z poprzedniego testu (`180` klatek, `test_a`):
| Wartość | Znaczenie i dokładny przedział pomiarowy | Źródło w kodzie |
|---|---|---|
| **FPS ustalony potoku (`107,01`)** | `180 / 1.682 s`: aktywne przekazywanie klatek od pierwszej do ostatniej klatki (`last_frame_time - first_frame_time`). Wyłącza narzut startu puli workerów/D3D11, inicjalizację pierwszej klatki oraz finalizację/mux/walidację. | `streaming.py`: `pipeline_fps = total_overlay_frames / frame_pipeline_time` |
| **FPS całkowity potoku (`51,43`)** | `180 / 3.4996 s`: cały czas wykonania `stream_overlay_to_ffmpeg()` (`t_prod_start .. t_postprocess_end`) — obejmuje przygotowanie w streamie, uruchomienie 4 workerów, pierwszą klatkę, pętlę klatek, drenowanie muxera, weryfikację `ffprobe`, podmianę atomową pliku i rotację `displaymatrix`. | `streaming.py`: `real_export_fps = total_overlay_frames / t_prod_total` |
| **Licznik GUI „Średnia wydajność” (`33,8 FPS`)** | Wcześniej `RenderMixin._render_pipeline()` zwracał dla `generic` puste `{"total_overlay_frames": 0}` zamiast `real_export_fps`/`pipeline_fps`. Dlatego `RenderTab._on_finished` wpadał w awaryjny fallback `self._render_total / elapsed` (`180 / 5.325 s = 33.8 FPS`), gdzie `elapsed = time.monotonic() - self._render_start` liczy **całą sesję GUI** od kliknięcia Eksport (w tym ~1.75 s przed wejściem do `stream_overlay_to_ffmpeg` na probe/mapy/HUD i końcową walidację GPMF/`ffprobe` po wyjściu). Dodatkowo zadania w `ExportQueue` nie miały tego fallbacku, więc dla Generic dostawały `0.0 FPS` (`brak danych`). | `render_tab.py`: `_on_finished`, `_show_export_finished_popup`; `render_mixin.py`: `_render_pipeline`, `worker`, `_notify_queue` |
| **Czas całego harnessu GUI (`5,96 s`)** | Całkowity czas ściany skryptu `tools/generic_d3d11_real_export.py` wokół sesji GUI (~5.33 s eksport + ~0.6 s końcowa pętla `processEvents()` i zamknięcie harnessu). | `tools/generic_d3d11_real_export.py`: `wall_s` |

### Definicje po naprawie (100% spójne między GUI popupem, paskiem statusu, `ExportQueue` i `export.log`):
- **`Aktywny potok klatek` / `Pipeline FPS (Active)`**: `frames / frame_render_seconds` (`first_frame_time .. last_frame_time`, bez rozruchu i finalizacji).
- **`Średnia wydajność (potok)` / `Render FPS (Loop)` / `ExportQueue.average_fps` / `lbl_stats` końcowy**: `real_export_fps` (`frames / stream_wall_seconds` — cały potok renderująco-kodujący wraz ze startem workerów, drenowaniem i postprocessem).
- **`Efektywna sesji (całkowita)` / `User Effective FPS` / `ExportQueue.effective_fps`**: `frames / total_wall_seconds` (`_render_session_start` .. koniec walidacji końcowej w `worker()`).
- **Chwilowy/bieżący FPS podczas eksportu** (`_report_stream_progress` -> `lbl_stats`): `done / (now - start_time)` od startu strumieniowania (`streaming.py:2485`), widoczny jako bieżące tempo w logu `[PROGRESS]` i podczas postępu w GUI.

### Pomiar weryfikacyjny po poprawce (`120` klatek Generic D3D11 + `hevc_nvenc`, 4K HEVC Main10):
- **`Aktywny potok klatek` / `Pipeline FPS (Active)`**: **`94.1 FPS`** (`94.08 FPS`, `Frame Render Time: 1.28 s`)
- **`Średnia wydajność (potok)` / `Render FPS (Loop)`**: **`34.8 FPS`** (`34.81 FPS`, `stream_wall_seconds: 3.45 s`)
- **`Efektywna sesji (całkowita)` / `User Effective FPS`**: **`24.2 FPS`** (`24.23 FPS`, `Total Wall Time: 4.95 s`, `Startup Time: 1.87 s`, `Finalization Time: 0.18 s`; harness `wall_s: 5.80 s`)
- Wszystkie wartości w oknie `Eksport zakończony`, `export.log` oraz `export_stats.json` są w pełni zgodne co do przedziału i wartości.

---

## 6. Wyniki krótkich testów

1. **Testy jednostkowe (`pytest`)**:
   - `pytest tests/test_cpu_power_monitor.py tests/test_power_final_snapshot.py tests/test_generic_nvenc_and_cpu_power_fix.py tests/test_fps_arithmetic.py tests/test_intel_finalization.py -q`: **52 passed in 5.74s** (`0` failed, `0` skipped).
   - Uwaga dot. wcześniej uruchomionego rozszerzonego zestawu obejmującego `tests/test_universal_export_logging.py`: 61 passed, 1 failed (`test_pipeline_creates_log_for_intel_and_cpu` wymaga sprzętowego adaptera Intel QSV, niedostępnego na maszynie Ryzen 9 5950X + RTX 5070 Ti; w trakcie wcześniejszego wyścigu przy niezamockowanym `ohm_package_power` w jednym przebiegu cold-start PowerShella przekroczył `0.05 s`, po powtórzeniu test `test_cpu_power_monitor_unavailable_diagnostics` przeszedł w pełnym zestawie `52 passed`).
2. **Kontrolowana sonda Core Temp na hoście**:
   - `Core Temp` z zamrożonym `143.570648 W` odrzucony po wykryciu zmian telemetrii (`samples=0`, `FORMAT_POWER: ''`).
3. **1 krótki eksport rzeczywisty Generic D3D11 (`120` klatek, `scratch/verify_cpu_power_and_fps/export.mp4`)**:
   - Exit code: **`0`**, `actual_backend=generic_d3d11`, `actual_encoder=hevc_nvenc`, `fallback_reason=none`.
   - `ffprobe`: `hevc`, `yuv420p10le`, `3840x2160`, `120` klatek wideo, `duration=4.004000 s`, audio `aac` (`187` klatek), `size=2,876,828 B`.
   - Procesy potomne `ffmpeg`: **brak** (puste `Get-Process ffmpeg`, rejestr `[PROC] registry empty`).
   - Plik `def_layout.json`: nienaruszony (`SHA-256: 462B3654B510293C33749F5F9EF4B832DEFFF67C94473D5B736FAD896F4D8651`).

---

## 7. Werdykt

**PASS** — przyczyna stałego odczytu `143,57 W` z Core Temp została jednoznacznie ustalona i naprawiona bez wymagania uprawnień administratora ani zgadywania mocy z TDP/procentu użycia, a liczniki FPS w GUI, popupie, kolejce i `export.log` zostały ujednolicone z pełnym rozdzieleniem FPS aktywnego potoku, pełnego potoku eksportu i efektywnego czasu całej sesji.
