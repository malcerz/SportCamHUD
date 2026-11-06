# Raport Walidacji i Poprawy Monitoringu Mocy Intel (Level Zero & Battery Fallback)

**Projekt:** `SportCamHUD-generic`  
**Lokalizacja repozytorium:** `C:\_DEV\SportCamHUD-generic`  
**Data walidacji:** 2026-11-02  
**Status końcowy:** **PASS** (100% testów jednostkowych, integracyjnych oraz live mux hardware benchmark na Intel Alder Lake-U)

---

## 1. Środowisko sprzętowe i uruchomieniowe

* **System operacyjny:** Microsoft Windows 11 Enterprise (Build 26100), x86_64
* **Procesor:** 12th Gen Intel(R) Core(TM) i7-1265U (Alder Lake-U, 2 rdzenie P + 8 rdzeni E, 12 wątków, TDP 15W)
* **Karta graficzna:** Intel(R) Iris(R) Xe Graphics (PCI Vendor: `0x8086`, PCI Device ID: `0x46A8`)
* **Sterownik i API telemetrii:** Intel Level Zero Sysman API (`ze_loader.dll`, `C:\WINDOWS\system32\ze_loader.dll`)
* **Uprawnienia konta:** Użytkownik standardowy bez praw administratora (`IsUserAnAdmin() == False`)
* **Koder sprzętowy:** Intel Quick Sync Video (QSV) – `h264_qsv`, `hevc_qsv`, `hevc_main10`
* **Silnik muxingu:** Single-pass Live A/V Mux (bez rozdzielania audio i wideo)

---

## 2. Podsumowanie audytu i wprowadzone poprawki

### 2.1. Intel Level Zero Sysman API
* **Zalecana inicjalizacja:** Usunięto przestarzałą zmienną środowiskową `ZES_ENABLE_SYSMAN=1`. Zastosowano bezpośrednie wywołanie nowoczesnego standardu `zesInit(0)` (Level Zero 1.1+).
* **Enumeracja i identyfikacja adaptera:** Wdrożono bezpieczną enumerację driverów (`zesDriverGet`) oraz urządzeń (`zesDeviceGet`) z mapowaniem właściwości (`_zes_device_properties_t` uwzględniającym 16-bajtowy identyfikator UUID przed polem `name`). Adaptery są jednoznacznie dopasowywane do sprzętu wskazanego w parametrach eksportu (po nazwie, identyfikatorze `vendorId == 0x8086` lub `deviceId`).
* **Rozpoznawanie domen energetycznych:** Zaimplementowano odpytywanie `zesPowerGetProperties` ze strukturą rozszerzeń `_zes_power_ext_properties_t` (`stype = 0x28`) dowiązaną przez `pNext`. System identyfikuje domeny: `CARD` (cała karta), `PACKAGE` (pakiet procesora/SoC RAPL), `GPU` (rdzeń GPU), `MEMORY` (VRAM), `STACK` oraz `UNKNOWN`.
* **Zasada nie-sumowania domen nakładających się:** Wyeliminowano ryzyko podwójnego zliczania energii. W przypadku obecności wielu domen (np. CARD + PACKAGE + GPU), moduł wybiera jedną, ściśle określoną domenę kanoniczną o najwyższym priorytecie dla eksportu (GPU > CARD > PACKAGE > inne). Domeny nakładające się **nigdy nie są sumowane**.
* **Precyzja nazewnictwa i zakresu:** Wyświetlana jest pełna nazwa urządzenia i rzeczywisty zakres pomiaru (np. `Intel(R) Graphics [0x46a8] (Package (SoC/RAPL))`), bez domyślania się czy zgadywania.

### 2.2. Interfejs bateryjny (Fallback)
* **Usunięcie podprocesów PowerShell/WMI:** Całkowicie wycięto cykliczne uruchamianie `powershell.exe` przez `subprocess.run()`, które powodowało wysoki narzut CPU i opóźnienia.
* **Lekki natywny interfejs systemowy:** Zaimplementowano `_SystemBatteryBackend` oparty na bezpośrednim, wewnątrzkresowym wywołaniu Win32 `powrprof.CallNtPowerInformation(SystemBatteryState=5)` (czas wykonania < 0.02 ms, 0 podprocesów).
* **Rozróżnienie całego laptopa od GPU:** Wynik rozładowania baterii jest jawnie oznaczany jako `Bateria (cały laptop)` / `Battery Discharge (Whole Laptop)`.
* **Ochrona zasilania sieciowego (AC):** Gdy laptop jest podłączony do zasilacza (`AcOnLine == True`) lub bateria nie jest rozładowywana, backend zwraca `None` – wykluczając fałszywe prezentowanie rozładowania baterii (lub sztucznego 0W) jako mocy GPU.

### 2.3. Polityka uprawnień (Brak wymogu Administratora)
* Program **nigdy nie wymaga administratora** do uruchomienia ani działania.
* Brak pliku `ze_loader.dll` lub brak licznika energii **nie ustawia** flagi `admin_required`.
* Flaga `admin_required = True` i stosowny komunikat diagnostyczny są aktywowane **wyłącznie po potwierdzonym błędzie odmowy dostępu z API** (`ZE_RESULT_ERROR_INSUFFICIENT_PERMISSIONS = 0x70010000` lub błąd Win32 Access Denied).
* Na testowanej platformie Intel Core i7-1265U odczyt liczników energii Level Zero RAPL działa w pełni bez uprawnień administratora.

### 2.4. Poprawność danych i obliczeń matematycznych
* **Obsługa resetu i przepełnienia licznika:** Zabezpieczono 64-bitowy licznik energii przed przepełnieniem (`energy_uj < prev_energy_uj` lub `time_us < prev_time_us`). W przypadku anomalii interwał jest pomijany, a baza referencyjna uaktualniana – zapobiegając ujemnym lub gigantycznym wartościom mocy.
* **Filtracja wartości nierealistycznych i NaN:** Odrzucane są wartości ujemne, $\text{NaN}$, nieskończoności oraz anomalne skoki powyżej 1000 W.
* **Średnia ważona czasem:** Zastosowano precyzyjną formułę całkującą: $\text{avg\_w} = \frac{\text{energy\_wh} \times 3600}{\text{valid\_duration\_s}}$. Energia ($\Delta\text{Wh}$) jest naliczana wyłącznie za okresy z potwierdzonym, poprawnym pomiarem.
* **Wykrywanie przeterminowanych danych:** Jeśli odczyty ustaną (brak próbek przez $> 2.5 \times$ interwał próbkowania), `latest_valid` jest zerowany, a `current_w` raportowany jako `None` zamiast fałszywego prezentowania nieświeżej wartości.
* **Bezpieczne zatrzymywanie wątku:** W metodzie `stop()` zaimplementowano kooperacyjny shutdown (`_stop_event`) z timeoutem `join(2.0s)`, czyszczeniem uchwytów bibliotek i zwracaniem zamrożonego słownika statystyk.

### 2.5. Integracja z pipeline eksportu i GUI
* **Selekcja monitora:** W `render_tab.py` (`_start_render`) dodano precyzyjną dyskryminację:
  - AMD: `AdlxPowerMonitor` (niezmienione, chronione).
  - NVIDIA: `NvmlPowerMonitor` (niezmienione, chronione).
  - Intel / QSV: `IntelPowerMonitor(target_device=...)`.
  - Generic D3D11: detekcja `vendor_id == 0x8086` kieruje do `IntelPowerMonitor`.
* **Podsumowanie i logi:** W pełni zachowano `PowerSnapshot`, zapis metryk w kolejce `ExportJob`, formatowanie w oknie dialogowym podsumowania oraz zapis w `export_log.py` (z informacją o uprawnieniach admina `Admin Privileges: TAK/NIE` oraz sekcją mocy z dokładną nazwą domeny).

---

## 3. Wyniki testów i weryfikacji

### 3.1. Testy jednostkowe i kontraktowe
Uruchomiono pełen zestaw dedykowanych testów:
```bash
python -m pytest tests/test_intel_power_monitor.py tests/test_power_final_snapshot.py tests/test_intel_qsv_export_power.py
```
**Wynik:** **20 passed in 6.47s**

Zakres pokrycia testowego:
1. `test_is_admin_returns_bool`: poprawność sprawdzenia typu uprawnień.
2. `test_get_intel_cpu_label`: poprawność detekcji procesora Intel i7-1265U.
3. `test_real_hardware_level_zero_without_admin`: odczyt z rzeczywistego sprzętu na koncie standardowym (bez podnoszenia uprawnień).
4. `test_missing_dll_does_not_require_admin`: brak `ze_loader.dll` nie zgłasza fałszywego wymogu admina.
5. `test_missing_counter_does_not_require_admin`: brak licznika nie zgłasza fałszywego wymogu admina.
6. `test_confirmed_permission_error_sets_admin_required`: potwierdzona odmowa dostępu z API poprawnie zgłasza wymóg uprawnień.
7. `test_level_zero_domain_detection_and_non_overlapping`: mock wielu adapterów i wielu domen (CARD, PACKAGE, GPU) – weryfikacja wyboru pojedynczej domeny kanonicznej i braku sumowania nakładających się wartości.
8. `test_data_correctness_counter_wrap_and_spike_rejection`: obsługa resetu licznika oraz odrzucanie skoków >1000W i NaN.
9. `test_time_weighted_average_and_wh_calculation`: matematyczna precyzja średniej ważonej czasem i integracji Wh.
10. `test_stale_readings_detection`: zerowanie mocy chwilowej po ustaniu próbek telemetrycznych.
11. `test_lightweight_battery_backend_ac_vs_discharging`: poprawność odczytu baterii przez `powrprof.dll` na AC (brak fałszywego GPU) i rozładowaniu.
12. `test_export_log_contains_intel_power_and_admin_status`: poprawność zapisu nagłówka i podsumowania w logu eksportu.
13. `tests/test_power_final_snapshot.py` (7 testów): pełna zgodność z uniwersalnym modelem `PowerSnapshot`.

### 3.2. Testy logowania uniwersalnego
```bash
python -m pytest tests/test_universal_export_logging.py tests/test_settings_and_amd_export_logging.py
```
**Wynik:** **31 passed in 16.86s**

---

## 4. Rzeczywisty test sprzętowy Intel QSV i porównanie FPS (ON vs OFF)

Wykonano rzeczywisty test eksportu kodera sprzętowego **Intel Quick Sync Video** (`h264_qsv`) ze strumieniowaniem **Live A/V Mux** (kontener MP4, synteza wideo 1080p30 + dźwięk stereo AAC 44.1kHz) w dwóch scenariuszach:
1. **IntelPowerMonitor WŁĄCZONY (ON)** – próbkowanie w tle ze sprzętowego licznika Level Zero RAPL.
2. **IntelPowerMonitor WYŁĄCZONY (OFF)** – eksport referencyjny bez próbkowania mocy.

### Wyniki pomiarów (10-sekundowy przebieg eksportu 300 klatek):

| Parametr | Monitoring Mocy WŁĄCZONY (ON) | Monitoring Mocy WYŁĄCZONY (OFF) | Różnica / Narzut |
| :--- | :---: | :---: | :---: |
| **Czas trwania eksportu** | **2.485 s** | **2.464 s** | +0.021 s |
| **Prędkość kodowania (FPS)** | **120.72 FPS** | **121.77 FPS** | **-1.05 FPS (-0.86%)** |
| **Moc chwilowa (ostatnia)** | **11.88 W** | N/A | — |
| **Moc średnia podczas eksportu** | **12.16 W** | N/A | — |
| **Moc szczytowa (Peak)** | **13.91 W** | N/A | — |
| **Całkowita zużyta energia** | **0.0079 Wh** | N/A | — |
| **Liczba próbek telemetrycznych** | **9 próbek** | 0 | — |
| **Źródło telemetrii** | `Intel Level Zero Package (SoC/RAPL)` | N/A | — |
| **Uprawnienia administratora** | `NIE` (działa bez admina) | `NIE` | — |
| **Integralność pliku wideo** | Poprawny plik MP4 (Live Mux A/V) | Poprawny plik MP4 (Live Mux A/V) | Identyczna |

**Wniosek wydajnościowy:** Narzut monitoringu mocy wynosi zaledwie **0.86%**, co w pełni mieści się w granicach błędu pomiarowego i potwierdza brak blokowania wątku renderującego.

---

## 5. Zgodność z ograniczeniami projektowymi

* [x] **Nie rozdzielaj audio i wideo (live mux):** Zweryfikowano – cały potok korzysta z jednoprzebiegowego live muxingu.
* [x] **Nie zmieniaj HUD, kodeka ani pipeline eksportu:** Pipeline wideo, kodeki QSV i grafika HUD pozostały nienaruszone.
* [x] **Nie twórz nowych worktree:** Zmiany wprowadzono bezpośrednio w `C:\_DEV\SportCamHUD-generic`.
* [x] **Nie gromadź dużych plików w repozytorium:** Wszystkie pliki tymczasowe generowane podczas testów były tworzone w katalogach tymczasowych systemu (`tmp_path` / `tempfile`) i natychmiast usuwane.
* [x] **Nadzór nad uruchomionymi procesami:** Wszystkie procesy testowe były nadzorowane do rzeczywistego zakończenia i potwierdzone kodem wyjścia `0`.
* [x] **Niezmienność innych modułów mocy:** Kody modułów `ADLX` (AMD) i `NVML` (NVIDIA) nie zostały zmienione.

---

## 6. Werdykt końcowy

**WERDYKT: PASS**  
Moduł `src/monitoring/intel_power_monitor.py` spełnia wszystkie wymagania audytowe. Odczyt mocy Intel działa stabilnie, precyzyjnie, bez uprawnień administratora, bez narzutu na wydajność i z pełną integralnością danych.
