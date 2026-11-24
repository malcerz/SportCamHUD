# Raport: Naprawa routingu Generic/NVENC oraz separacja pomiaru mocy CPU/GPU

**Data:** 2026-11-15  
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`  
**Platforma testowa:** AMD Ryzen 9 5950X + NVIDIA GeForce RTX 5070 Ti (Windows 10 Build 10.0.26300, `is_elevated() == False`)  
**Status końcowy:** **PASS**

---

## 1. Przyczyna użycia CPU

1. **Błędne nadpisanie `encoder = "cpu"` w [`src/ffmpeg/streaming.py`](file:///c:/_DEV/SportCamHUD-generic/src/ffmpeg/streaming.py):**  
   Po udanym zaplanowaniu eksportu sprzętowego Generic D3D11 (`generic_plan = plan_generic_export(...)`), instrukcja `encoder = "cpu"` pozostawała bez wcięcia i wykonywała się bezwarunkowo również dla zdrowej ścieżki `generic_plan` (`hevc_nvenc`). W konsekwencji potok raportował `[STAGE] FFmpeg child spawned ... encoder=cpu` i aktywował metryki ścieżki CPU, a w razie `GenericFallback` bezwarunkowo wykonywał cichy fallback do programowego `libx265`.
2. **Brak widocznego ostrzeżenia oraz kolizja priorytetu monitorów mocy przy jawnym `Encoder=cpu` w [`src/gui/qt/tabs/render_tab.py`](file:///c:/_DEV/SportCamHUD-generic/src/gui/qt/tabs/render_tab.py):**  
   - Kombinacja `Tryb renderowania: GPU` + `Encoder: cpu` (widoczna na zrzucie ekranu z błędu) nie wyświetlała ostrzeżenia przy kontrolce `Encoder:` na komputerze bez GPU AMD.  
   - W `_start_render()` logika wyboru monitora mocy dla gałęzi `else` sprawdzała `IntelPowerMonitor` oraz `NvmlPowerMonitor` przed warunkiem `elif is_cpu: CpuPowerMonitor`, wskutek czego nawet przy jawnym kodowaniu CPU aplikacja wyświetlała `NVIDIA NVML` (~40–43 W GPU) zamiast rzeczywistej mocy CPU (~158 W).
3. **Niepotrzebne bramkowanie uprawnieniami administratora w [`src/monitoring/cpu_power_monitor.py`](file:///c:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py):**  
   Gdy `enabled is None`, `CpuPowerMonitor` wyłączał się przy `is_elevated() == False`, blokując odczyt z działającego Core Temp (`CoreTempMappingObjectEx`), który działa w pamięci współdzielonej bez uprawnień administratora.

---

## 2. Rzeczywisty enkoder przed i po

| Scenariusz | Przed poprawką | Po poprawce |
| :--- | :--- | :--- |
| `Target Backend: GENERIC` (`Encoder: generic`, RTX 5070 Ti) | Log `[STAGE] FFmpeg child spawned encoder=cpu` mimo aktywnego Generic D3D11; cichy fallback CPU na `GenericFallback` | Rzeczywisty enkoder: **`hevc_nvenc`** (`actual_backend=generic_d3d11`, `actual_adapter='NVIDIA GeForce RTX 5070 Ti'`, `[STAGE] Generic D3D11 child spawned ... encoder=hevc_nvenc`). Cichy fallback CPU wyłączony (`SILENT_CPU_FALLBACK=NO`), wyjątek zapisuje dokładny `fallback_reason`. |
| `Encoder: auto` (RTX 5070 Ti) | Wybór `nv` z zależnością od logiki GUI | `resolve_auto_backend` -> **`nv`** (`available=['nv', 'cpu'], selected=nv`), domyślny kodek NVIDIA: **`hevc_main10`**. |
| `Tryb renderowania: GPU` + `Encoder: cpu` (wybór jawny) | Brak wyraźnego ostrzeżenia pod `Encoder:`; monitor mocy pokazywał `NVIDIA NVML` (~40–43 W GPU) | Jawny wybór **zachowany** (`requested_encoder=cpu`, `actual_backend=cpu`, `actual_encoder=libx265`), widoczne ostrzeżenie `lbl_cpu_mode_warning`: *„Wybrano jawnie Encoder=cpu (kodowanie programowe CPU libx265 zamiast GPU).”*, monitor mocy przełączony wyłącznie na **`Core Temp CPU Package Power`**. |

---

## 3. Zmienione pliki

Nie przebudowano żadnych plików DLL, nie zmodyfikowano `def_layout.json` (SHA-256 przed i po testach identyczne: `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`) ani oryginalnych plików wideo/FIT.

1. [`src/ffmpeg/streaming.py`](file:///c:/_DEV/SportCamHUD-generic/src/ffmpeg/streaming.py) — zachowanie `encoder = "generic"` po udanym `plan_generic_export`, poprawny log `[STAGE] Generic D3D11 child spawned ... encoder={generic_plan.encoder}`, blokada cichego fallbacku CPU (`SILENT_CPU_FALLBACK=NO`) z zapisem dokładnego `fallback_reason`, zapis `actual_backend`/`actual_encoder`/`actual_adapter`/`fallback_reason` do `active_process_holder`.
2. [`src/monitoring/cpu_power_monitor.py`](file:///c:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py) — dopuszczenie `CoreTempMappingObjectEx` i innych bezpiecznych źródeł użytkownika bez `is_elevated()`, krótszy domyślny interwał próbkowania `0.5 s`, zachowanie ochrony przed myleniem `uiTdp[0]` (`105 W`) z `fPower[0]`.
3. [`src/monitoring/power_stats.py`](file:///c:/_DEV/SportCamHUD-generic/src/monitoring/power_stats.py) — jawne etykiety `GPU Board Power` (`energia GPU`) vs `CPU Package Power` (`energia CPU`), helpery [`is_cpu_power_snapshot`](file:///c:/_DEV/SportCamHUD-generic/src/monitoring/power_stats.py) i [`format_power_pair`](file:///c:/_DEV/SportCamHUD-generic/src/monitoring/power_stats.py#L112) prezentujące GPU i CPU osobno bez sumowania oraz ciche pomijanie niedostępnego sensora CPU (brak napisu „niedostępne”).
4. [`src/render_progress.py`](file:///c:/_DEV/SportCamHUD-generic/src/render_progress.py) — dodane pole `cpu_power_snapshot` do `RenderProgressState`.
5. [`src/gui/export_queue.py`](file:///c:/_DEV/SportCamHUD-generic/src/gui/export_queue.py) — opcjonalne pola `cpu_power_*` dla zadań kolejki i obsługa osobnego snapshotu CPU bez duplikacji przy eksporcie CPU.
6. [`src/export_log.py`](file:///c:/_DEV/SportCamHUD-generic/src/export_log.py) — dopisywanie sekcji `cpu_power_monitoring` oraz linii `Encoder Routing: requested=... render_mode=... actual_backend=... actual_encoder=... fallback_reason=...`.
7. [`src/gui/qt/_mixins/render_mixin.py`](file:///c:/_DEV/SportCamHUD-generic/src/gui/qt/_mixins/render_mixin.py) — propagacja `_routing_info`, zatrzymywanie/niepodłączanie NVML przy ścieżce CPU, równoległy opcjonalny `_cpu_power_monitor` przy ścieżce GPU, zapis `_final_cpu_power_snapshot` do postępu, statystyk i logu.
8. [`src/gui/qt/tabs/render_tab.py`](file:///c:/_DEV/SportCamHUD-generic/src/gui/qt/tabs/render_tab.py) — widoczna etykieta `lbl_cpu_mode_warning` pod `Encoder:`, honorowanie `render_mode == "cpu"` i rozdzielenie monitora CPU od GPU w `_start_render`, aktualizacja GUI (`lbl_stats`), kolejki oraz okna podsumowania o rozdzielony widok GPU i CPU.
9. [`tests/test_cpu_power_monitor.py`](file:///c:/_DEV/SportCamHUD-generic/tests/test_cpu_power_monitor.py) — aktualizacja oczekiwań dla bezpiecznego monitorowania bez uprawnień administratora.
10. [`tests/test_export_hud_report_backends.py`](file:///c:/_DEV/SportCamHUD-generic/tests/test_export_hud_report_backends.py) — dopasowanie testu raportu mocy do etykiety `GPU Board Power — NVIDIA NVML`.
11. [`tests/test_generic_nvenc_and_cpu_power_fix.py`](file:///c:/_DEV/SportCamHUD-generic/tests/test_generic_nvenc_and_cpu_power_fix.py) — nowe testy regresyjne routingu Generic/NVENC, zakazu cichego fallbacku, jawnego trybu CPU, separacji W/Wh, ignorowania `uiTdp=105 W` oraz wyboru `Encoder=auto` na RTX 5070 Ti.

---

## 4. Wyniki krótkich testów i FPS

Przeprowadzono jedno uruchomienie aplikacji GUI ([`verify_generic_vs_cpu_short.py`](file:///C:/Users/adram/.gemini/antigravity/brain/59802558-f268-4db7-97da-b5aac0723114/scratch/verify_generic_vs_cpu_short.py)) z jednokrotnym wczytaniem projektu `K:\GoPro\2026-11-05\GX010427.MP4` + `K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit` (gotowość projektu w `4.27 s`) oraz dwa krótkie eksporty po **120 klatek** (`3840x2160`, `HEVC_MAIN10`, `preserve_hlg`, `bitrate=5M`, `GPMF=True`):

| Parametr | Eksport 1: Jawny CPU | Eksport 2: Generic D3D11 NVENC |
| :--- | :--- | :--- |
| Wybrany `render_mode` / `encoder` | `gpu` / `cpu` | `gpu` / `generic` |
| Rzeczywisty backend / enkoder | `cpu` / **`libx265`** | `generic_d3d11` / **`hevc_nvenc`** (`RTX 5070 Ti`) |
| `fallback_reason` | `none` | `none` |
| Ostrzeżenie CPU w GUI (`lbl_cpu_mode_warning`) | Widoczne (`Encoder=cpu`) | Ukryte (`False`) |
| Klatki wyjściowe (`ffprobe nb_frames`) | `120` (`3840x2160`) | `120` (`3840x2160`) |
| Czas ściany / czas pętli `[PROGRESS]` | `12.281 s` / `8.1 s` | `8.453 s` / `4.9 s` |
| Raportowany FPS (120 kl.) | **`14.7 FPS`** | **`24.5 FPS`** (steady ramp: `22.53` -> `33.46` -> `41.63` -> **`50.41 FPS`** na końcu 120 kl.; start potoku `t_first_encoded_ms=3912.67 ms`) |
| Wykorzystanie CPU (`psutil` w oknie eksportu) | szczyt do `93.5%` | szczyt `100.0%` przy generacji HUD w workerach -> spadek do `24.5–53.6%` |
| Rozmiar MP4 / bitrate strumienia wideo | `2 766 723 B` / `4 906 065 bps` | `3 053 894 B` / `5 485 020 bps` (VBR: target `5000 kbps`, max `6250 kbps`, VBV `10000 kbit`) |
| Profil / kolor / HDR (`ffprobe`) | `hevc Main 10`, `yuv420p10le`, `bt2020nc` / `arib-std-b67` / `bt2020` / `pc` | `hevc Main 10`, `yuv420p10le`, `bt2020nc` / `arib-std-b67` / `bt2020` / `pc` |
| LIVE MUX audio i `gpmd` | `aac stereo 48000 Hz` (`187` ramek) + `gpmd` | `aac stereo 48000 Hz` (`188` ramek, `GoPro AAC`) + `gpmd` (`GoPro MET`) |
| Rotacja wyjścia (`ffprobe Display Matrix`) | `rotation=-180` | `rotation=-180` (`Valid 180 display matrix`, klatka 60 poprawnie obrócona) |
| Weryfikacja wizualna klatki 60 (HUD, kompas, mapa) | Poprawne (`short_cpu_120f_frame60.png`) | Poprawne (`short_generic_120f_frame60.png`) |
| Procesy potomne i kod wyjścia GUI | `app_exec_rc=0`, `RenderProcessRegistry=[]`, `0` wiszących `ffmpeg.exe` | `app_exec_rc=0`, `RenderProcessRegistry=[]`, `0` wiszących `ffmpeg.exe` |

**Ukierunkowane testy jednostkowe (`pytest` po wszystkich zmianach):**  
Wykonano `pytest -q` dla 8 plików (`test_generic_nvenc_and_cpu_power_fix.py`, `test_cpu_power_monitor.py`, `test_power_final_snapshot.py`, `test_dynamic_export_backends.py`, `test_resolution_route.py`, `test_generic_universal.py`, `test_generic_d3d11_abi_compat.py`, `test_export_hud_report_backends.py` z wykluczeniem niezwiązanego, wcześniej niesprawnego `-k "not test_fit_text_indicator_ignores_configured_source_reproduction"`):  
**`99 passed, 2 skipped, 1 deselected in 14.40s` (exit code 0)**.

---

## 5. Źródło pomiaru CPU Package Power

* **Źródło:** `Core Temp CPU Package Power` poprzez obiekt pamięci współdzielonej Windows `CoreTempMappingObjectEx` (struktura `CoreTempSharedDataEx`), odczyt pola rzeczywistej mocy pakietu **`fPower[0]`** (w watach).  
* **Weryfikacja braku pomyłki z TDP:** pole `uiTdp[0]` wynosi `105` W dla Ryzen 9 5950X i jest ignorowane przez [`parse_coretemp_package_power()`](file:///c:/_DEV/SportCamHUD-generic/src/monitoring/cpu_power_monitor.py#L50). Odczyty w aplikacji mieściły się w zakresie **116,1–156,2 W** (w teście spoczynkowym przed eksportem `84,4–125,4 W`), bez estymacji z obciążenia `%` ani zegarów.

---

## 6. Porównanie z Core Temp

Podczas obu eksportów równoległy próbnik zewnętrzny czytał `CoreTempMappingObjectEx` co `0.5 s` w tych samych chwilach co `CpuPowerMonitor` aplikacji:

* **Eksport CPU (`120` kl.):**  
  * Zewnętrzny próbnik Core Temp: min `123.0 W`, peak **`156.24 W`** (`t = 6.14–6.64 s`, obciążenie CPU `81.4–84.4%`), koniec **`145.3 W`**.  
  * `SportCamHUD` (`lbl_stats` + `power_monitoring`): `Core Temp CPU Package Power`: ostatnia **`145.3 W`** (`145.3047 W`), średnia **`146.8 W`** (`146.7581 W`), maksimum **`156.2 W`** (`156.2422 W`), `24` próbki.
* **Eksport Generic NVENC (`120` kl.):**  
  * Zewnętrzny próbnik Core Temp: min `116.09 W`, peak **`155.96 W`** (`t = 5.688–6.188 s`, intensywna generacja HUD przez workery CPU), koniec **`143.57 W`**.  
  * `SportCamHUD` (`lbl_stats` + `cpu_power_monitoring`): `Core Temp CPU Package Power`: ostatnia **`143.6 W`** (`143.5706 W`), średnia **`138.9 W`** (`138.9291 W`), maksimum **`156.0 W`** (`155.9635 W`), `16` próbek.

Wartość szczytowa i końcowa z aplikacji pokrywają się co do setnych części wata z zsynchronizowanym odczytem Core Temp.

---

## 7. Źródło pomiaru GPU

* **Źródło:** `NVIDIA NVML` (`nvml.dll`, `nvmlDeviceGetPowerUsage` w mW dzielone przez `1000.0`) poprzez `NvmlPowerMonitor` (`5 Hz`), prezentowane osobno jako `GPU Board Power — NVIDIA NVML` oraz `energia GPU`.  
* **Eksport CPU:** `NvmlPowerMonitor` nie był użyty; w GUI i logu widniał wyłącznie `CPU Package Power` (brak fałszywej mocy NVML na eksporcie CPU).  
* **Eksport Generic NVENC:** `NVIDIA NVML`: ostatnia **`43.4 W`** (`43.44 W`), średnia **`39.1 W`** (`39.09 W`), maksimum **`44.8 W`** (`44.81 W`), `0.093 Wh` (`0.0935 Wh`), `40` próbek — wyświetlane w GUI obok `CPU Package Power` jako osobne metryki, bez sumowania.

---

## 8. Weryfikacja W, średniej, maksimum i Wh

* **Skala i zakres:** odczyty `CPU Package Power` (`~123–156 W` pod obciążeniem) i `GPU Board Power` (`~39–45 W` w krótkim eksporcie NVENC) są w poprawnych jednostkach `W` bez błędnego skalowania i bez zastępowania przez TDP `105 W`.  
* **Energia `Wh` z rzeczywistego czasu (całkowanie trapezowe $\sum \frac{P_i + P_{i-1}}{2} \cdot \frac{\Delta t}{3600}$):**
  * **Test jednostkowy** (`test_coretemp_ignores_105w_tdp_and_integrates_wh_over_time`): próbki `(150 W @ 100s, 160 W @ 102s, 170 W @ 104s)` dają `avg = 160.0 W`, `max = 170.0 W`, `energy_wh = 640 / 3600 = 0.177778 Wh`.  
  * **Eksport CPU (Core Temp):** średnia `146.758 W` przez efektywne okno `~11.67 s` (`24` próbki co `0.5 s`) -> $146.758 \cdot 11.67 / 3600 = \mathbf{0.4758\text{ Wh}}$ (w GUI `0.476 Wh`).  
  * **Eksport Generic (Core Temp CPU):** średnia `138.929 W` przez efektywne okno `~7.69 s` (`16` próbek) -> $138.929 \cdot 7.69 / 3600 = \mathbf{0.2967\text{ Wh}}$ (w GUI `0.297 Wh`).  
  * **Eksport Generic (NVIDIA NVML GPU):** średnia `39.09 W` przez `~8.61 s` (`40` próbek) -> $39.09 \cdot 8.61 / 3600 = \mathbf{0.0935\text{ Wh}}$ (w GUI `0.093 Wh`).

---

## 9. Ewentualne ograniczenia uprawnień

* Cała weryfikacja została wykonana jako zwykły użytkownik (`Admin Privileges: NIE`, `is_elevated() == False`), bez instalacji sterowników i bez podnoszenia uprawnień.  
* Odczyt mocy Ryzen 9 5950X przez `CoreTempMappingObjectEx` działa bez uprawnień administratora wtedy, gdy działa w tle proces Core Temp. Jeśli na komputerze bez uprawnień administratora nie działa ani Core Temp, ani HWiNFO (i nie ma bezpiecznego sensora dostępnego dla użytkownika), aplikacja rejestruje `0` próbek i pomija moc CPU w interfejsie oraz podsumowaniu bez wyświetlania komunikatu „niedostępne”.  
* W samym skrypcie testowym `verify_generic_vs_cpu_short.py` wrapper funkcji `_render_pipeline` użyty do wstrzyknięcia `max_frames=120` pracował na kopii słownika `options`, więc końcowa stopka logu z `_finish_export_log` nie dopisała się do krótkich plików `.log` z tego harnessa; pełny zapis stopki sesji (w tym `Encoder Routing` i rozdzielonego `CPU Package Power`) został natomiast potwierdzony bezpośrednio w teście jednostkowym `test_explicit_cpu_selection_preserved_and_visible_in_gui_and_log`.

---

## 10. Wynik końcowy

**PASS**
