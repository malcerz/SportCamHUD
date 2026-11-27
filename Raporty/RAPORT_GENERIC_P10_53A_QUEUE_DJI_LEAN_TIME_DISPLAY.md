# SportCamHUD — Raport P10.53A: Kolejka, DJI Lean, Time Display (ręczna korekta) i izolacja layoutu harnessu

- **Data:** 2026-11-27
- **Repozytorium:** `malcerz/SportCamHUD` (`main`)
- **Commit bazowy przed zmianami:** `eb658b3` (lokalny P10.53 AMD zakończony; prompt wskazywał starszy `68ef4dc`)
- **Końcowy commit (SHA):** `0a7e9b52bb9fff158016ec86e1de1d99ccab0956` (`0a7e9b5`)
- **Środowisko testowe:** Windows 11, AMD Ryzen 7 7730U, AMD Radeon (TM) Graphics (`DeviceId 0x15e7`, AMF HEVC), Python 3.14.7 x64
- **Status ogólny:** **PASS** (z jawnie oznaczonym `NOT TESTED` dla sprzętu NVIDIA Native / Intel Native — brak GPU NVIDIA/Intel na tym hoście)

---

## 1. Przyczyny błędów (Root Cause Analysis)

### 1.1. Kolejka eksportu — przełączanie na zakładkę Projekt po kliknięciu Start
- **Objaw:** Po kliknięciu *Start* w kolejce aplikacja przełączała się na zakładkę *Projekt* (podczas gdy eksport bezpośredni pozostawał na *Rendering*).
- **Przyczyna:** Zadanie kolejki, które wymagało wczytania projektu (inne źródła wideo/FIT), wywoływało `ctrl._on_files_selected(...)`. Ścieżka ładowania emitowała `sig_data_streams_ready` oraz `sig_project_load_state(state="ready")`. Oba sloty w `MainWindow` bezwarunkowo wykonywały `self.tabs.setCurrentWidget(self._project_tab)` (a `_realize_preview_offscreen()` dodatkowo przepinało widget podglądu do zakładki Projekt).
- **Naprawa:**
  - `AppController._on_files_selected(..., auto_switch_tab: bool = True)` propaguje flagę `auto_switch_tab` w stanie ładowania projektu (`_publish_project_load_state`) i przy `auto_switch_tab=False` nie blokuje gotowości na offscreenowej klatce zakładki Projekt.
  - `RenderTab._begin_queue_project_load()` wywołuje `_on_files_selected(..., auto_switch_tab=False)`.
  - `RenderTab._on_queue_start()` przełącza na zakładkę *Rendering* (`switch_to_render_tab()`), jeśli start kolejki nastąpił z innej zakładki.
  - `MainWindow._on_project_load_state()` i `_on_data_streams_ready()` pomijają automatyczne przełączanie na *Projekt* podczas aktywnego ładowania/działania kolejki lub eksportu. Ręczna zmiana zakładek przez użytkownika pozostaje w pełni odblokowana, a *Dodaj do kolejki* nie uruchamia eksportu.

### 1.2. DJI — gwałtowne drgania grafiki roweru (Roll Y) oraz znikanie grafiki po zmianie osi
- **Diagnoza rzeczywistych plików DJI Osmo Action 6 (`dvtm_ac206`):**
  - Strumień `djmd` w Action 4/5/6 **nie zawiera żyroskopu** (`gyro=0`), zawiera surowy akcelerometr z grawitacją **`+9.8 m/s²` na osi `+Z`** (znak odwrotny względem GoPro `-9.8 m/s²`) oraz czyste jednostkowe **kwaterniony orientacji 29.97 Hz** (`dji_ac20x_body_to_world_z_down`, ciało `+X` prawo, `+Y` obiektyw/przód, `+Z` góra, świat `+Z` dół → `world_up = [0, 0, -1]`).
  - **Przyczyna #1 (gwałtowne drgania Roll Y):** `_compute_lean_roll_samples` ignorowało `quaternion_samples` i wpadało w fallback accel-only `atan2(ax, -az)`. Ponieważ dla DJI `az ≈ +9.8`, wartość `-az ≈ -9.8` ustawiała `atan2` dokładnie na **cięciu gałęzi `±180°`** (`std=154.8°`, `max_step=357.1°` → losowe skoki do granic `±30°`). Nawet po korekcie znaku sam surowy akcelerometr na kierownicy miał `std=31.1°` / `max_step=238.3°` od wstrząsów, podczas gdy rzut grawitacji z kwaternionów daje stabilny fizyczny kąt przechyłu (`std ≈ 0.8°`, krok międzysamplowy `< 1.5°`).
  - **Przyczyna #2 (znikanie roweru po zmianie osi):** Zmiana `lean_indicator.axis` uruchamiała `DATA_REBUILD` (`_prepared_hud_provider = None`), przez co podgląd tymczasowo ukrywał `lean_indicator` przez `covered_preview_layout()`. Po zakończeniu przebudowy sygnał `sig_hud_model_ready` był podpięty wyłącznie do `_hud_prep_request_frame()` (które po starcie aplikacji nic nie robiło, bo `self._hud_prep` było już `None`) — podgląd nigdy nie był przerysowywany. Dodatkowo `axis` brakowało w `RenderPreparationService.extract_semantic_data_signature()`, `worker_cache._worker_lean_roll()` dopasowywało klucz `"lean_indicator"` niezależnie od osi, a `prepared_native_hud.py` pomijało kanał `"lean_roll_z"`.
- **Naprawa:**
  - `src/telemetry_imu.py`: dodano `compute_roll_timeline_from_quaternions(...)` (ciągłość półsfer `q == -q`, kanoniczny `world_up = [0, 0, -1]` dla `dji_ac20x_body_to_world_z_down`, rzut `g_body` dla Roll Y i Pitch X, ciągły rozwinięty względny Yaw Z bez skoków `±180°`, filtrowanie NaN/Inf i normy), detekcję osi i znaku grawitacji `_detect_up_axis_and_sign` w fallbacku akcelerometrowym, bezpieczne zawijanie `_wrap180` w filtrze komplementarnym (bez regresji GoPro `-Z`).
  - `src/gui/telemetry_manager.py`, `src/ffmpeg/worker_cache.py`, `src/telemetry_precompute.py`, `src/render_preparation.py`, `src/gui/qt/_mixins/render_mixin.py`, `src/prepared_native_hud.py`: pełne przekazanie `quaternion_array`/`quaternion_frame`, kluczowanie po osi `axis`, obsługa `lean_roll_z` i `raw_gyro_*`, diagnostyka dostępności `lean_axis_status()`.
  - `src/gui/qt/controller.py`, `preset_mixin.py`, `indicator_mixin.py`, `property_editor.py`: podpięto `_on_hud_model_ready()` wywołujące `_render_preview()` po każdej przebudowie danych HUD oraz dodano wyraźny komunikat ostrzegawczy w panelu właściwości przy wyborze niedostępnego źródła/osi (np. surowy żyroskop na DJI).
  - Zachowano wspólną semantykę `roll + calibration - zero_offset` we wszystkich ścieżkach.

### 1.3. Time Display — ręczna korekta czasu i daty
- Dodano zakładkę **Korekta** w panelu właściwości wskaźnika `time_display` (`models.py`, `property_editor.py`):
  - sekcja **Korekta czasu**: kierunek `Dodaj (+)` / `Odejmij (-)`, `Godziny`, `Minuty`, `Sekundy`;
  - sekcja **Ręczna zmiana daty**: przełącznik `Włącz ręczną datę`, pole `Data (RRRR/MM/DD)` z walidacją na żywo (rok przestępny, poprawność kalendarzowa, brak emisji niepoprawnej wartości) i możliwością powrotu do daty automatycznej;
  - przycisk **Przywróć czas i datę nagrania**.
- Korekta jest stosowana wyłącznie w warstwie prezentacji (`src/indicators/time_display.py`, `compositor.py`, `prepared_native_hud.py`, `nvidia_native_exporter.py`, `preview_mixin.py`), **po** konwersji strefy czasowej i DST. Nie modyfikuje UTC, synchronizacji telemetrii, kotwic GPMF/DJI, dopasowania FIT/GPX, osi czasu filmu, audio, czasu aktywności, metadanych MP4 ani nazw plików.
- Ręcznie ustawiona data odnosi się do początku projektu; kolejne klatki zachowują dokładny upływ czasu i poprawne przejścia przez północ, koniec miesiąca, koniec roku oraz 29 lutego.
- Wszystkie 6 nowych kluczy dodano do `_VISUAL_ONLY_KEYS` (natychmiastowa aktualizacja podglądu bez przebudowy telemetrii) oraz do sygnatury cache `_STATIC_CACHE` w `time_display.py`. Pełna kompatybilność wsteczna ze starszymi layoutami (domyślnie korekta `0`, ręczna data wyłączona).

### 1.4. Naprawa nadpisywania `--layout` w kanonicznym harnessie (P10.52B / P10.53 P400)
- **Przyczyna:** `tools/generic_d3d11_real_export.py` przypisywał `ctrl.layout = normalize_layout(args.layout, ...)`, ale nie ustawiał flagi blokującej późniejszy odczyt `.layout.json` obok pliku wideo lub `def_layout.json` w `ProjectMixin`.
- **Naprawa:** Harness ustawia `ctrl._working_layout_active = True` oraz `ctrl._explicit_layout_override = True`, a `ProjectMixin` respektuje `_explicit_layout_override` przed próbą wczytania `.layout.json` lub `def_layout.json`.

---

## 2. Zmienione i dodane pliki (24 pliki)

**Kod aplikacji i harness (21 plików):**
- `src/gui/qt/main_window.py`
- `src/gui/qt/tabs/render_tab.py`
- `src/gui/qt/_mixins/project_mixin.py`
- `src/gui/qt/controller.py`
- `src/gui/qt/_mixins/preset_mixin.py`
- `src/gui/qt/_mixins/indicator_mixin.py`
- `src/gui/qt/_mixins/preview_mixin.py`
- `src/gui/qt/_mixins/render_mixin.py`
- `src/gui/qt/models.py`
- `src/gui/qt/widgets/property_editor.py`
- `src/gui/telemetry_manager.py`
- `src/telemetry_imu.py`
- `src/telemetry_precompute.py`
- `src/render_preparation.py`
- `src/prepared_native_hud.py`
- `src/indicators/time_display.py`
- `src/indicators/compositor.py`
- `src/ffmpeg/worker_cache.py`
- `src/ffmpeg/intel_native_exporter.py`
- `src/ffmpeg/nvidia_native_exporter.py`
- `tools/generic_d3d11_real_export.py`

**Nowe testy (3 pliki):**
- `tests/test_queue_tab_switching.py`
- `tests/test_dji_lean_and_axis_switch.py`
- `tests/test_time_display_manual_override.py`

---

## 3. Wyniki testów i walidacji

### 3.1. Testy automatyczne (celowany pytest — bez pełnego pytest)
Polecenie:
```powershell
python -m pytest -q tests/test_queue_tab_switching.py tests/test_dji_lean_and_axis_switch.py tests/test_time_display_manual_override.py tests/test_dji_action6_ac20x.py tests/test_dji_telemetry.py tests/test_etap4d_imu.py tests/test_lean_imu_contract.py tests/test_lean_offset_unified.py tests/test_lean_indicator_contract.py tests/test_export_queue_basic.py tests/test_export_queue_lifecycle.py tests/test_time_display_icon_size.py
```
- **Wynik:** **160 passed, 1 skipped, 0 failed** (12.69 s).
- Pokryte scenariusze Time Display: korekta `+00:05:30`, korekta ujemna, korekta godzinowa, przejście przez północ (w przód i w tył), ręczna zmiana daty, koniec miesiąca i roku, rok przestępny (`2024/02/29` vs odrzucenie `2025/02/29`), zapis/odczyt layoutu i kompatybilność wsteczna, brak wpływu na synchronizację telemetrii / UTC, zachowanie poprawki DST (CET +1 / CEST +2), inwalidacja cache, zachowanie ustawień w kolejce, marshalling NVIDIA Native (`apply_time_display_override_to_native_states`), ochrona `--layout` w harnessie.
- *Uwaga poboczna (niezwiązana z P10.53A):* istniejący wcześniej test `tests/test_lean_ready_completion.py::test_frame_timeout_starts_only_after_prepared_model_exists` miał już wcześniej brak atrybutu `_project_map_enabled` w swoim mocku `SimpleNamespace`.

### 3.2. Weryfikacja GUI na żywo — przełączanie osi Lean na rzeczywistym materiale DJI Action 6
- Klip: rzeczywisty plik DJI Osmo Action 6 (`74` klatki, `gyro=0`, `accel=74`, `quaternion=74`).
- Przełączanie osi `y → x → z → y` w kontrolerze GUI:
  - `axis=x`: `74` próbki, zakres `[-0.16°, 6.41°]`, klatka `0.5s = 3.20°`, `bboxes=['lean_indicator', 'time_display']` (**widoczny natychmiast po przebudowie**).
  - `axis=z`: `74` próbki, zakres `[1.16°, 10.14°]`, klatka `0.5s = 7.85°`, `bboxes=['lean_indicator', 'time_display']`.
  - `axis=y`: `74` próbki, zakres `[2.44°, 6.93°]`, klatka `0.5s = 2.52°`, `bboxes=['lean_indicator', 'time_display']`.
- Wybór źródła `raw_gyro_z` na DJI: `lean_axis_status` zwraca `False` z komunikatem `"Brak strumienia żyroskopu w tym materiale (np. DJI Action) — użyj trybu IMU (estymator kąta)"`, etykieta ostrzegawcza w `PropertyEditor` staje się widoczna (`warning_visible=True`).

### 3.3. Rzeczywista 2-zadaniowa kolejka eksportu + ponowienie (60 klatek/zadanie)
- Izolowana kolejka w katalogu tymczasowym (bez dotykania kolejki użytkownika):
  - Start z zakładki *Projekt* po dodaniu 2 zadań (Zadanie 1: DJI Action 6 przez AMD Native; Zadanie 2: GoPro + FIT przez Generic D3D11).
  - *Dodaj do kolejki* nie uruchomiło eksportu i nie przełączyło zakładki.
  - Po *Start* aplikacja przełączyła się **jednorazowo** na zakładkę *Rendering* (`t=0.31s`) i pozostała na niej przez Zadanie 1 (`done`), Zadanie 2 (`done`) oraz ponowione (`requeue_job`) Zadanie 1 (`done`, `QUEUE_NATIVE_FPS=52.50`, `Active: 2`, `Unavailable: 0`).
  - Podgląd eksportu aktywny (`[ExportPreview] source=final_d3d11_frame has_video_frame=1 has_hud=1 preview_update_path=gpu_frame_tap`).
  - Log zmian zakładek przez całą sesję: wyłącznie `['render']` (0 przełączeń na `project`).

### 3.4. Krótkie rzeczywiste eksporty 120 klatek przez kanoniczny harness (`tools/generic_d3d11_real_export.py`)

| Scenariusz (120 klatek, 1080p, 20M) | Backend | Layout `--layout` zachowany | Klatki / Audio LIVE MUX | Integralność (`ffmpeg -xerror`) | Podgląd vs Eksport (klatka 60) |
|---|---|---|---|---|---|
| **1. DJI Osmo Action 6 + FIT** (SDR 10-bit `yuv420p10le`, Lean Y + Time Display `+00:05:30` + ręczna data `2024/02/29`) | **AMD Native** (`DIRECT_NATIVE_FPS=58.12`) | **TAK** (`Zachowano jawny layout testowy/override`) | `120/120` HEVC + `1` strumień AAC (`188` ramek) | `DECODE_RC=0` | Podgląd i eksport identyczne: `Data: 2024-02-29`, `Godzina: 06:47:50` (oryg. `06:42:20` CEST), `PRZECH -2°` (`-2.47°`), `MAD=6.722` |
| **2. GoPro HLG + FIT (czas zimowy CET)** (Lean Y `zero_offset=5.0` + Time Display `+00:05:30`, data auto) | **Generic D3D11** (`amf_native`, VBR/variable QP `14..22`, `59.6 FPS` aktywny potok) | **TAK** (`Zachowano jawny layout testowy/override`) | `120/120` HEVC + `1` strumień AAC, rotacja `-180°` zweryfikowana | `DECODE_RC=0` | Podgląd i eksport identyczne: `Data: 2026-11-17`, `Godzina: 09:30:30` (oryg. `09:25:00` CET), `PRZECH -7°` (`-1.80° - 5.0°`), `MAD=7.339` |

*Uwaga dot. 10-bit SDR DJI w Generic D3D11:* materiał DJI Action 6 (`sdr10 hevc/Main 10 yuv420p10le`) jest zgodnie z kontraktem P0 odrzucany przez `plan_generic_export` (`10-bit non-HLG source not supported in P0`) i obsługiwany sprzętowo przez AMD Native (zweryfikowane powyżej). Generic D3D11 zweryfikowano w pełni na 120-klatkowym eksporcie GoPro (`amf_native`, VBR, zmienny QP `14..22`, LIVE MUX).

---

## 4. Zrzuty ekranu nowych ustawień Time Display oraz porównanie podgląd vs eksport

### 4.1. Panel właściwości `Time Display → Korekta` (poprawna data przestępna + korekta `+00:05:30`)
![Time Display Korekta — poprawna data](p10_53a_assets/time_display_korekta_valid.png)

### 4.2. Panel właściwości `Time Display → Korekta` (walidacja nieprawidłowej daty `2025/02/29`)
![Time Display Korekta — walidacja błędnej daty](p10_53a_assets/time_display_korekta_invalid_date.png)

### 4.3. Porównanie Podgląd (lewa) vs Eksport 120f (prawa) — DJI Action 6 AMD Native (Lean Y + `+00:05:30` + `2024/02/29`)
![Podgląd vs Eksport DJI AMD Native](p10_53a_assets/compare_dji_amd_120f.png)

### 4.4. Porównanie Podgląd (lewa) vs Eksport 120f (prawa) — GoPro Generic D3D11 (Lean Y `zero_offset=5.0` + CET `+00:05:30`)
![Podgląd vs Eksport GoPro Generic D3D11](p10_53a_assets/compare_gopro_generic_120f.png)

---

## 5. Elementy `NOT TESTED` (ograniczenia sprzętowe hosta)
- **NVIDIA Native (GPU hardware export & GPU preview):** **NOT TESTED** — brak GPU NVIDIA na tym hoście AMD. Zgodność po stronie Pythona/struktur (`apply_time_display_override_to_native_states` oraz `lean_roll_z` i wspólna semantyka `roll + calibration - zero_offset` w `prepared_native_hud.py`, `nvidia_native_exporter.py`, `preview_mixin.py`) została zweryfikowana testami jednostkowymi.
- **Intel Native (QSV GPU):** **NOT TESTED** — brak GPU Intel na tym hoście AMD.

## 6. Zgodność z ograniczeniami
- Brak integracji GPU HUD RC1/RC2.
- Nie nadpisano ustawień użytkownika ani `def_layout.json`.
- Nie utworzono dodatkowych gałęzi ani katalogów roboczych; pliki tymczasowe eksportów posprzątane, brak osieroconych procesów `ffmpeg`/`ffprobe`/`python`.
- Zachowano VBR, zmienny QP (`qp_min=14`, `qp_max=22`) oraz LIVE MUX (brak wydzielania audio do osobnego pliku).
- Pakiet portable nie był budowany.
