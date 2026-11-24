# P10.10 — Audyt integralności źródeł po przywracaniu repozytorium

**Data:** 2026-11-21
**Stanowisko:** AMD Ryzen 7 7730U (8C/16T), Radeon Vega (`0x1002`), Windows 11, Python 3.14.7 (`pytest 9.1.1`)
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`
**Typ zadania:** Diagnostyczne (bez modyfikacji kodu produkcyjnego, bez operacji mutujących Git, bez naprawiania testów)
**Werdykt:** **FAIL** *(integralność źródeł naruszona — potwierdzono cofnięcie części niezacommitowanych zmian produkcyjnych z 15–19.11 do starszego stanu ze stagingu Intel P9.5 / `HEAD`; sam audyt wykonany kompletnie bez blokad)*

---

## 1. Aktualny stan Git i środowiska

- **Gałąź i `HEAD`:** `main` (`## main...origin/main`), `HEAD` = `04f1c776797e0d27114340f6d0448d6a2f3596a4` (`2026-11-14 20:24:56 +0100`, `Raporty: verify existing snapshot and independent backup`).
- **Remote:** `origin` (`https://github.com/malcerz/SportCamHUD`).
- **`git status --porcelain`:** łącznie **167** wpisów: **38** zmodyfikowanych (`M`), **1** usunięty (`D agent.md`), **128** nieśledzonych (`??`).
- **`git diff --stat` (względem `HEAD`):** `39 files changed, 6378 insertions(+), 2358 deletions(-)` (w tym dla badanych modułów: `src/ffmpeg/generic_d3d11_exporter.py` oraz `src/ffmpeg/streaming.py`; natomiast `src/ffmpeg/shared_memory.py` i `src/monitoring/power_stats.py` nie wykazują żadnych różnic względem `HEAD`).
- **Obecność kluczowych katalogów/plików:** `tests/` (452 pliki), `tools/` (129 plików), `Raporty/` (999 plików bezpośrednio + podkatalogi), `AGENTS.md` (obecny, zmodyfikowany `M`).
- **Ślad paczki portable w katalogu głównym:** obecny `build_meta.json` (`{"commit": "e8d1fe5", "worktree": "dirty_p9_5"}`) oraz `START_HERE.txt` (pakiet przenośny dla Intel i7-1265U).
- **Bezpieczeństwo i procesy:** nie wykonano żadnych poleceń `reset`, `clean`, `checkout`, `restore`, `stash`, `pull`, `merge`, `commit` ani `push`; nie zmieniano gałęzi ani plików źródłowych/testowych. Po zakończeniu weryfikacji brak aktywnych procesów `ffmpeg`/`ffprobe` i brak osieroconych procesów potomnych z testów.

---

## 2. Wyniki porównań i hashe SHA-256

Porównano aktualne drzewo robocze (`CUR`) z:
- Git `HEAD` (`04f1c77`),
- stagingiem Intel P9.5 (`STG`: `C:\_DEV\SportCamHUD_Intel_Staging\SportCamHUD`) oraz `C:\_DEV\SportCamHUD`,
- lokalną kopią z **2026-11-16** (`Z16`: `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` oraz `scratch\generic_gpu_hud_d2d11_probe_20261116\backup\`),
- lokalnymi kopiami z **2026-11-19** (`P2`: `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip`, a także `F:\GoPro\SportCamHUD_RC2_AMF_P1_1_TEST.zip` i `P1_TEST.zip`).

### 2.1 Zestawienie podejrzanych i powiązanych modułów

| Plik | `CUR` (rozmiar, czas) | `CUR` SHA-256 | `HEAD` (`04f1c77`) SHA-256 | `STG` (`dirty_p9_5`) SHA-256 | `Z16` (`2026-11-16`) SHA-256 | `P2` (`2026-11-19`) SHA-256 | Wniosek |
|---|---|---|---|---|---|---|---|
| `src/ffmpeg/streaming.py` | 167 516 B, 20.11 10:04 | `46F6C22BA1DEF4E12E2E356216A7515F6D5484DB3EA499A777EBE8B09257A9AC` | `D6082840B8FE9DC158E6F0CF913161032FB907BDE0D2663DFF8864279EC2EC40` | **identyczny z `CUR`** (`46F6C22B...`) | `45971F9B4067498DADC5157286C701F68E19065E2E30B0DC80309782BA2CAE35` *(także `scratch/.../backup/src__ffmpeg__streaming.py`)* | `12C44DBEC55E63311487CE85A813FAA3CD1B7B1B33E3D8D0146AA8AE8B974E22` | **Cofnięty do `STG`** (brak poprawek z 15–19.11) |
| `src/ffmpeg/shared_memory.py` | 23 223 B, 01.11 10:46 | `B25C404E895E75E74CC9B247ED08B3266C7E4DD6B4A12CBE6141AE5EFDFB1AFC` | **identyczny z `CUR`** (`B25C404E...`) | **identyczny z `CUR`** (`B25C404E...`) | `50550AC97873FC79F5576FA94D0036F1DEBE92BE121EE96613C3F45B4AF87ED8` | **identyczny z `Z16`** (`50550AC9...`) | **Cofnięty do `HEAD`/`STG`** (brak 6-tuple/4-tuple `stage_timing`) |
| `src/ffmpeg/generic_gpu_hud.py` | 16 804 B, 16.11 20:38 | `F43E3ACE0471BB83806A464EF67D0124ED983BBF0713394C8081E929C456A60F` | *(brak w `HEAD`)* | **identyczny z `CUR`** (`F43E3ACE...`) | `1B01F78A666E6D328C2023701B0F76FCAEA2D3D2152BDE22B95BEF3D29EAFA33` | `AE755EA5CF70978976611C42FBCA47AC631D395E6011F2308C81AF68010EBB35` *(także `P1_1_TEST`)* | **Cofnięty do `STG`** (brak zmian RC2 z 18–19.11) |
| `src/monitoring/power_stats.py` | 3 954 B, 13.11 11:54 | `26657A50ADA2E97CC93EE8DA6F17A94C79B863DF96E84937DE06AA92A43D0A1F` | **identyczny z `CUR`** (`26657A50...`) | **identyczny z `CUR`** (`26657A50...`) | `CC61166CB18E7888226619F7C0E2FD5A93AB863CBE3E5E57BED8566B24FBB6D0` | **identyczny z `Z16`** (`CC61166C...`) | **Cofnięty do `HEAD`/`STG`** (brak `format_power_pair`) |
| `src/monitoring/cpu_power_monitor.py` | — | `1B6D8060D6C34439D006A006D61719100F1B226357F9782CD77111F3E9ADB6F2` | **identyczny z `CUR`** (`1B6D8060...`) | **identyczny z `CUR`** (`1B6D8060...`) | `D85AF67384F7778139AC257112A4A41C523DD0614F388641C08C32CD70A5B69F` | **identyczny z `Z16`** (`D85AF673...`) | **Cofnięty do `HEAD`/`STG`** (brak `StaleCpuPowerError`) |
| `src/ffmpeg/generic_d3d11_exporter.py` | 73 843 B, 20.11 17:07 | `633DFD4CF76821B64077142377E0FB5650742FA47004C8831E62BA48DA346C7F` | `67FA7480DC022E301F8CD40D555350769C7927277C6201A7AA040E1E7026B04A` | `D1004278D2F5D52A47330EA91A9B42EDA24B5E8690E58D90AB344987B2646136` | `7D6FAB433FA9E22C476FFDFA70C7BAFBD95BCC84FC0FE7B0C0C11A529AEA6AD4` | `775CE0AEFA92DB0DD8695F835CF9D0F4A48B5ED7887BF03EAEFAEA7A43A8853C` | `STG` + `P10_6_INTEL_AUTO_RECTS.patch` (brak `amf_p1`/`amf_p2` z `P2`) |
| `src/ffmpeg/generic_stage_timing.py` | 13 302 B, 15.11 11:32 | `F669F42E492E7A2B59C28B1868BE8B68962C61957DE7EA278574B386221E4474` | *(brak w `HEAD`)* | *(brak w `STG`)* | **identyczny z `CUR`** (`F669F42E...`) | `140DB53032F6D86BE0BC52C22B232B51AAA9C205838C4C8F7C86BCAFF02D9E73` | Zachowany ze stanu 15.11 (w `P2` nowsza wersja z kolumnami AMF/D2D) |
| `src/ffmpeg/generic_hud_workers.py` | 2 594 B | `641E8138133C800E88E1ED3E736BAA2789B60F43F46C3C178B7BADA9F71AC130` | **identyczny** | **identyczny** | **identyczny** | **identyczny** | Spójny we wszystkich wersjach |

### 2.2 Mechanizm powstania rozbieżności w `src/`

Pełne porównanie 490 plików z `src/` między `CUR`, `STG`, `HEAD`, `Z16` i `P2` wykazało **32 pliki**, w których `CUR != P2`:
- **14 plików Pythona** ma `CUR == STG == HEAD` (stan z `2026-11-14`), mimo że zarówno `Z16` (16.11), jak i `P2` (19.11) zawierają nowsze niezacommitowane poprawki: `src/export_log.py`, `src/ffmpeg/nvidia_child_process.py`, `src/ffmpeg/render_errors.py`, `src/ffmpeg/shared_memory.py`, `src/gui/export_queue.py`, `src/gui/qt/_mixins/playback_mixin.py`, `src/gui/qt/_mixins/render_mixin.py`, `src/gui/qt/main_window.py`, `src/gui/qt/tabs/render_tab.py`, `src/monitoring/cpu_power_monitor.py`, `src/monitoring/power_stats.py`, `src/prepared_hud_frames.py`, `src/prepared_native_hud.py`, `src/render_progress.py`.
- **7 kolejnych plików Pythona** ma `CUR == STG` (z bazy Intel P9.5), podczas gdy `P2` (19.11) ma inne/nowsze wersje: `src/ffmpeg/streaming.py`, `src/ffmpeg/generic_gpu_hud.py`, `src/ffmpeg/generic_d3d11.py` (`CUR==STG==Z16`), `src/ffmpeg/nvidia_native_exporter.py`, `src/indicators/chart.py`, `src/indicators/compositor.py`, `src/gui/qt/_mixins/project_mixin.py` (`HEAD==Z16==P2 != CUR==STG`).
- **2 pliki Pythona** mają `CUR == HEAD == STG == Z16`, a `P2` (19.11) ma nowsze zmiany: `src/indicators/chart_utils.py`, `src/indicators/time_display.py`.
- **Pozostałe różnice `CUR != P2`:** `src/ffmpeg/generic_d3d11_exporter.py` (w `CUR` jest `STG` + `AUTO RECTS`), `src/ffmpeg/generic_stage_timing.py` (`CUR==Z16`), oraz pliki natywne C/C++ (`telem_d3d11_generic.cpp/.h`, brak `tg_amf_collect.h`, `tg_gpu_hud.cpp/.h`, `font_cache.cpp`, `hud_profile_counters.h`).

**Wniosek z porównania:** hipoteza z `RAPORT_GENERIC_P10_9_MAIN_REGRESSION.md` została **potwierdzona i udowodniona**. Podczas zastąpienia katalogu paczką portable Intel (`dirty_p9_5`) i późniejszego przywracania repozytorium odtworzono `.git`, `tests/`, `tools/`, `Raporty/` oraz pliki nieobecne w paczce Intel (`generic_stage_timing.py`, `nvidia_cut_plan.py`, `src/native/...`), natomiast pliki Pythona w `src/`, które istniały już w paczce Intel, pozostały w starszym stanie `STG` / `HEAD`.

---

## 3. Tabela klasyfikacji A / B / C / D / E

Legenda:
- **A** — funkcja istnieje i działa;
- **B** — test jest nieaktualny;
- **C** — funkcja faktycznie zniknęła z aktualnego `src`, ale istnieje jej wcześniejsza wersja;
- **D** — test opisuje jeszcze niewdrożoną funkcję;
- **E** — nie można ustalić pochodzenia.

| Element / Test | Moduł | Klasa | Uzasadnienie i dokładna lokalizacja wcześniejszej wersji + SHA-256 |
|---|---|---|---|
| `format_power_pair` (oraz `is_cpu_power_snapshot`) | `src/monitoring/power_stats.py` | **C** | Usunięte wskutek powrotu pliku do `HEAD` (`26657A50...`). Istnieje w `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip::src/monitoring/power_stats.py` oraz `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip::SportCamHUD_RC2_AMF_P2_TEST/src/monitoring/power_stats.py`, SHA-256: `CC61166CB18E7888226619F7C0E2FD5A93AB863CBE3E5E57BED8566B24FBB6D0`. |
| `StaleCpuPowerError` (błąd kolekcji w `test_cpu_power_monitor.py`) | `src/monitoring/cpu_power_monitor.py` | **C** | Dodatkowe znalezisko: plik wrócił do `HEAD` (`1B6D8060...`). Wersja z `StaleCpuPowerError` istnieje w `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` oraz `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip`, SHA-256: `D85AF67384F7778139AC257112A4A41C523DD0614F388641C08C32CD70A5B69F`. |
| `build_output_map_indicator_desc` | `src/ffmpeg/generic_gpu_hud.py` | **C** | Brak w `CUR` (`STG`: `F43E3ACE...`). Istnieje w `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip::SportCamHUD_RC2_AMF_P2_TEST/src/ffmpeg/generic_gpu_hud.py` (oraz `P1_TEST.zip`, `P1_1_TEST.zip`), SHA-256: `AE755EA5CF70978976611C42FBCA47AC631D395E6011F2308C81AF68010EBB35` *(wraz z ok. 350 liniami RC2 GPU HUD)*. |
| `preload_persistent_map_tiles` | `src/ffmpeg/generic_gpu_hud.py` | **C** | Brak w `CUR` (`STG`: `F43E3ACE...`). Istnieje w tym samym pliku z 19.11 w `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` (oraz `P1_TEST.zip`, `P1_1_TEST.zip`), SHA-256: `AE755EA5CF70978976611C42FBCA47AC631D395E6011F2308C81AF68010EBB35`. |
| `GenericStageTimer` (sama klasa) | `src/ffmpeg/generic_stage_timing.py` | **A** | Klasa istnieje i działa (`test_stage_timer_finalize_and_csv` PASS), stan z 15.11 (`F669F42E...`); nowsza wersja z 19.11 znajduje się w `P2_TEST.zip` (`140DB530...`). |
| `GenericStageTimer` (podpięcie w streamingu) | `src/ffmpeg/streaming.py` | **C** | Brak w `CUR` (`STG`: `46F6C22B...`). Istnieje w `scratch\generic_gpu_hud_d2d11_probe_20261116\backup\src__ffmpeg__streaming.py` i `Z16` (SHA-256: `45971F9B4067498DADC5157286C701F68E19065E2E30B0DC80309782BA2CAE35`) oraz w `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` (SHA-256: `12C44DBEC55E63311487CE85A813FAA3CD1B7B1B33E3D8D0146AA8AE8B974E22`). |
| `render_frame_shm_job` (6-elementowe zadanie → 4-elementowa krotka) | `src/ffmpeg/shared_memory.py` | **C** | Sama funkcja istnieje (`CUR==HEAD==STG`: `B25C404E...`), ale utraciła obsługę 6-elementowej krotki `stage_timing_enabled` (zwraca zawsze 2 elementy zamiast 4). Istnieje w `Z16` i `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip`, SHA-256: `50550AC97873FC79F5576FA94D0036F1DEBE92BE121EE96613C3F45B4AF87ED8`. |
| `generic_hud_workers_for_this_machine` (moduł) | `src/ffmpeg/generic_hud_workers.py` | **A** | Istnieje i przechodzi testy jednostkowe (`641E8138...` identyczny we wszystkich kopiach). |
| Wywołanie bez `base=workers` (+ wcięcie `encoder="cpu"` i `SILENT_CPU_FALLBACK=NO`) | `src/ffmpeg/streaming.py` | **C** | `CUR` (`STG`: `46F6C22B...`) przywróciło `base=workers` w linii 2588, bezwarunkowe `encoder = "cpu"` w linii 1273 oraz brak `SILENT_CPU_FALLBACK=NO` (dlatego failuje też `test_generic_fallback_to_cpu_path`). Poprawka bez `base=workers` istnieje w `scratch\generic_gpu_hud_d2d11_probe_20261116\backup\src__ffmpeg__streaming.py` / `Z16` (`45971F9B...`) oraz `P2_TEST.zip` (`12C44DBEC55E63311487CE85A813FAA3CD1B7B1B33E3D8D0146AA8AE8B974E22`). |
| AMD i Intel `AUTO RECTS` | `src/ffmpeg/generic_d3d11_exporter.py` | **A** | Obecne i działające w `CUR` (`633DFD4C...`); `P10.8` polityka 18/18 PASS, na AMD 7730U `_is_amd_amf_native_eligible()==True`, `_is_intel_qsv_eligible()==False`. *(Uwaga: sam plik `generic_d3d11_exporter.py` nie zawiera natomiast metryk `amf_p1`/`amf_p2` z `P2_TEST.zip` `775CE0AE...`.)* |
| `test_streaming_eof_sentinel_uses_blocking_put_helper` (`if not _put_frame(None):`) | `tests/test_generic_stage_timing.py` | **B** | Test z 15.11 szuka usuniętego literału; `streaming.py` (zarówno w `CUR`/`STG`, jak i w `RC2_P2` z 19.11) używa `pipe_producer.finish()`, pokrytego przez `tests/test_generic_eof_sentinel_cancel.py` (4/4 PASS). |
| `test_validate_vendor_script_preflight_status_codes` | `tests/test_generic_gpu_hud_d2d11_probe.py` | **B** | Test napisany na maszynie bez AMD/Intel (wymaga `rc == 2` dla obu vendorów); na maszynie z iGPU AMD zwraca 0/3 (a w bieżącym PATH PowerShell uruchomił `python` bez `PIL`). |
| `test_generic_profile_slider_visibility_and_choices` *(wg P10.9)* | `tests/test_generic_p1_profiles_preview_power.py` | **B** | Nie uruchamiano w tej sesji, ale zgodnie z analizą P10.9 test zakłada obecność backendu `"intel"` na liście `get_available_backends`, co jest zależne od sprzętu. |

---

## 4. Ocena problemu workerów (`streaming.py` + `generic_hud_workers.py`)

### 4.1 Jak powstaje `workers` i jaką rolę pełni `base=workers`

W `src/ffmpeg/streaming.py` (linie 2570–2598):
1. Gdy argument `workers` nie jest jawnie podany (`_workers_explicit == False`):
   - `if encoder == "nv": workers = max(1, min(4, cpu_n))`
   - `elif encoder == "cpu": workers = max(2, min(8, cpu_n // 8))`
   - `else: workers = max(1, cpu_n - 1)`
2. Następnie dla `generic_plan is not None and not _workers_explicit` (linia 2588):
   `_gw = generic_hud_workers_for_this_machine(overlay_w, overlay_h, base=workers)`
3. W `src/ffmpeg/generic_hud_workers.py:30-45`:
   - poniżej `MIN_PIXELS = 3840 * 2160 * 3 // 4` zwraca `WorkerChoice(base, ...)`,
   - dla >= 4K liczy `by_cpu = min(physical // 2, cpu_logical // 4)`, ustawia `n = max(base, min(MAX_WORKERS, by_cpu))` (`MAX_WORKERS = 4`), a pętla pamięciowa `while n > base and available_ram_bytes - (n - base) * WORKER_COST_BYTES < RESERVE_BYTES: n -= 1` **nigdy nie schodzi poniżej `base`**.

**Czy `base=workers` uniemożliwia ograniczenie liczby workerów?**
**TAK — bezwarunkowo, gdy tylko `workers > MAX_WORKERS` (lub `workers > BASE_WORKERS` przy 1080p / niskim RAM).**

Co więcej, w bieżącym `CUR` występuje **podwójna regresja wzajemnie się maskująca**:
- **Błąd 1 (`streaming.py:1273`):** po udanym `plan_generic_export(...)` instrukcja `encoder = "cpu"` jest odcięta od bloku `except GenericFallback:` i wykonuje się bezwarunkowo. Przez to `encoder` staje się `"cpu"` i aktywuje gałąź `elif encoder == "cpu": workers = max(2, min(8, cpu_n // 8))` (`2` na 16T/12T, `4` na 32T, ale już `8` na 64T!). Z `base=2` polityka chwilowo nie przekracza 4 (na tej maszynie przy 6,89 GiB wolnego RAM wybiera `3` dla 4K i `2` dla 1080p).
- **Błąd 2 (`streaming.py:2588`):** w momencie przywrócenia poprawki routingu z 15.11 (gdy `encoder` pozostaje `"generic"`), wykonuje się gałąź `else: workers = max(1, cpu_n - 1)`, a `base=workers` **natychmiast wymusza `cpu_n - 1` workerów**, całkowicie omijając `MAX_WORKERS=4`, próg 1080p i ochronę 6 GiB RAM.

### 4.2 Ile workerów zostałoby wybranych na AMD 16T oraz Intel 12T

Zweryfikowano bezpośrednim uruchomieniem `choose_generic_hud_workers` i `generic_hud_workers_for_this_machine`:

| Konfiguracja | Gdy `base=2` / bez `base` (docelowo) | Gdy `encoder="generic"` i aktywne `base=cpu_n-1` (`15` / `11`) |
|---|---|---|
| **AMD Ryzen 7 7730U (8C/16T), stan aktualny (6,89 GiB wolnego RAM), 4K** | **3** (`cpu 8C/16T -> 4, RAM 6.9 GB free -> 3`) | **15** (twarda podłoga `base=15`, ignoruje limit 4 i brak RAM) |
| **AMD 8C/16T (20 GiB wolnego RAM), 4K** | **4** (`cpu 8C/16T -> 4`) | **15** |
| **AMD 8C/16T, 1080p** | **2** (`below the 4K scaling threshold`) | **15** |
| **Intel 12T (10C/12T jak i7-1265U lub 6C/12T), 12 GiB wolnego RAM, 4K** | **3** (`min(5,3)=3` lub `min(3,3)=3`) | **11** |
| **Intel 12T, 1080p** | **2** | **11** |

### 4.3 Procesy vs wątki i rzeczywista rezerwacja pamięci

- **Typ workerów:** `_RenderExecutor` (`src/ffmpeg/streaming.py:269-281`) tworzy **`ProcessPoolExecutor`** (procesy potomne OS typu `spawn`), nie wątki. Gdy `n_workers <= 1` lub `_generic_no_hud_mode == True`, pula procesów i `SharedFramePool` nie są tworzone (`shm_pool = None`).
- **Pamięć współdzielona SHM (`streaming.py:2601, 2607, 2616` & `shared_memory.py:65-79`):** tworzona dla `n_workers > 1` jako `MAX_IN_FLIGHT = max(4, n_workers * 2)` bloków o rozmiarze `stream_w * stream_h * 4` B (RGBA):
  - 4K (`3840x2160`): 1 slot = `33 177 600` B (`31,64 MiB`). Dla 4 workerów: 8 slotów = `265,4 MB`; dla 11 workerów: 22 sloty = `729,9 MB`; dla 15 workerów: 30 slotów = `995,3 MB`.
  - 1080p (`1920x1080`): 1 slot = `8 294 400` B (`7,91 MiB`).
  - Dochodzi jeden współdzielony blok `WorkerInitBlob` z zserializowanymi `init_args` i `map_seed`.
- **Pamięć prywatna procesów roboczych:** zgodnie z pomiarami `psutil` z `Raporty/RAPORT_GENERIC_D3D11_P2C_WORKERS.md` (wykonanymi na Ryzen 7 7730U w 4K/1800) każdy proces roboczy Python/Pillow w 4K zużywa ok. **873–900 MB** bajtów prywatnych (`WORKER_COST_BYTES = 900 MiB` w `generic_hud_workers.py:20`; zmierzone dla 2/3/4 workerów odpowiednio 1778 / 2632 / 3517 MB sumy workerów + ~2082 MB proces główny). Faktyczne zużycie dla 11 lub 15 procesów oraz dla 1080p nie było mierzone w tej sesji.

---

## 5. Minimalna weryfikacja (bez eksportu, bez zmian kodu/testów)

### 5.1 Kontrola importów symboli w `CUR`
- `src.monitoring.power_stats.format_power`: **OK**
- `src.monitoring.power_stats.format_power_pair`: **MISSING**
- `src.monitoring.power_stats.is_cpu_power_snapshot`: **MISSING**
- `src.monitoring.cpu_power_monitor.CpuPowerMonitor`: **OK**
- `src.monitoring.cpu_power_monitor.StaleCpuPowerError`: **MISSING**
- `src.ffmpeg.generic_gpu_hud.build_output_map_indicator_desc`: **MISSING**
- `src.ffmpeg.generic_gpu_hud.preload_persistent_map_tiles`: **MISSING**
- `src.ffmpeg.generic_gpu_hud.effective_map_layout`: **OK**
- `src.ffmpeg.generic_gpu_hud.configure_generic_gpu_hud`: **OK**
- `src.ffmpeg.generic_stage_timing.GenericStageTimer`: **OK**
- `src.ffmpeg.shared_memory.render_frame_shm_job`: **OK** *(ale brak ścieżki 6-tuple/4-tuple)*
- `src.ffmpeg.generic_hud_workers.generic_hud_workers_for_this_machine`: **OK**
- `src.ffmpeg.generic_d3d11_exporter.{select_generic_hud_rects, _is_amd_amf_native_eligible, _is_intel_qsv_eligible, maybe_prevalidate_generic_hud_rects_for_ctx}`: **OK**

### 5.2 Wybrane testy jednostkowe (`pytest`)
1. Próba uruchomienia 12 plików testowych Generic/Power/GPU-HUD naraz: **3 błędy kolekcji** (`tests/test_generic_merge_map_cache.py`, `tests/test_generic_nvenc_and_cpu_power_fix.py`, `tests/test_cpu_power_monitor.py`) z powodu brakujących symboli w `src/` (`build_output_map_indicator_desc`, `format_power_pair`, `StaleCpuPowerError`).
2. Uruchomienie pozostałych 9 plików (`tests/test_generic_stage_timing.py`, `tests/test_generic_d3d11_selection.py`, `tests/test_generic_eof_sentinel_cancel.py`, `tests/test_generic_gpu_hud_d2d11_probe.py`, `tests/test_generic_gpu_hud_prototype.py`, `tests/test_generic_gpu_hud_gauge_battery.py`, `tests/test_generic_gpu_hud_integration.py`, `tests/test_generic_gpu_hud_build_safety.py`, `tests/test_export_hud_report_backends.py`):
   **87 passed, 6 failed, 17 skipped in 25.32s** (exit 1).
   Lista 6 faili:
   - `test_render_frame_shm_job_tuple_shape_off_vs_on` (krotka 2 zamiast 4 — utracona funkcja **C**),
   - `test_generic_worker_selection_does_not_leak_31_worker_floor` (obecność `base=workers` — regresja **C**),
   - `test_streaming_eof_sentinel_uses_blocking_put_helper` (szuka `_put_frame(None)` — test nieaktualny **B**; nowszy `test_generic_eof_sentinel_cancel.py` 4/4 PASS),
   - `test_generic_fallback_to_cpu_path` (brak `SILENT_CPU_FALLBACK=NO` w `streaming.py` — regresja **C**),
   - `test_validate_vendor_script_preflight_status_codes` (test zależny od sprzętu/PATH **B**),
   - `test_fit_text_indicator_ignores_configured_source_reproduction` (wcześniej znany fail niezwiązany z P10.10).

### 5.3 Polityka AMD / Intel AUTO RECTS
- Sprzęt lokalny (`enumerate_adapters()`): `(0, '0x1002', 'AMD Radeon (TM) Graphics', compositor_ok=True, ['hevc_amf', 'amf_native'])`, `(1, '0x1414', 'Microsoft Basic Render Driver', True, [])`.
- `_is_amd_amf_native_eligible()` = **`True`**, `_is_intel_qsv_eligible()` = **`False`**.
- Zestaw polityki `C:\_DEV\P10_8_AMD_Integration_20261120\test_p10_8_auto_rects_policy.py`: **18/18 OK** (`Ran 18 tests in 2.790s`, exit 0).

---

## 6. Lista rzeczywiście brakujących / cofniętych implementacji i odpowiedzi na pytania

1. **Czy cofnięto lub utracono zmiany produkcyjne?** **Tak** — potwierdzono cofnięcie w 24 plikach `src/` względem stanu z 16.11 (`Z16`) i 19.11 (`P2`), z jednoczesnym zachowaniem kompletnych kopii tych plików w lokalnych archiwach ZIP/backup.
2. **Udowodnione braki w `src/` (kat. C):**
   - `src/monitoring/power_stats.py` (`format_power_pair`, `is_cpu_power_snapshot`, rozdzielone etykiety GPU/CPU) oraz `src/monitoring/cpu_power_monitor.py` (`StaleCpuPowerError`, odczyt Core Temp bez uprawnień admina),
   - `src/ffmpeg/generic_gpu_hud.py` (pełna obsługa RC2: `build_output_map_indicator_desc`, `preload_persistent_map_tiles`, `upload_pillow_value_channels`, rotacja tekstów/time_display, skalowanie do `output_width`/`output_height`),
   - `src/ffmpeg/shared_memory.py` (obsługa 6-elementowego zadania i zwracanie 4-elementowej krotki dla `stage_timing`),
   - `src/ffmpeg/streaming.py` (usunięcie `base=workers`, naprawa wcięcia `encoder = "cpu"`, `SILENT_CPU_FALLBACK=NO`, podpięcie `GenericStageTimer`, przekazanie `output_width`/`output_height` do GPU HUD),
   - powiązane cofnięte pliki GUI/eksportu/wskaźników/natywne (`export_log.py`, `export_queue.py`, `render_mixin.py`, `render_tab.py`, `render_progress.py`, `playback_mixin.py`, `main_window.py`, `nvidia_child_process.py`, `render_errors.py`, `prepared_hud_frames.py`, `prepared_native_hud.py`, `generic_d3d11.py`, `generic_stage_timing.py`, `nvidia_native_exporter.py`, `project_mixin.py`, `indicators/*`, `generic_d3d11_exporter.py` w zakresie `amf_p1`/`amf_p2`, oraz `telem_d3d11_generic.cpp/.h`, `tg_amf_collect.h`, `tg_gpu_hud.cpp/.h`).
3. **Czy `streaming.py` może wybierać nadmierną liczbę workerów?** Obecnie błąd `encoder = "cpu"` w linii 1273 tymczasowo maskuje `base=workers` na 12T/16T (choć już na 64T wymusiłby 8 zamiast 4), ale sama obecność `base=workers` w linii 2588 natychmiast po naprawie routingu `encoder="generic"` wymusi **15 workerów na AMD 16T** i **11 na Intel 12T**, omijając limit `4` i ochronę RAM.
4. **Czy aktualne źródła są bezpieczne do dalszego rozwoju?** **Nie.** Przed rozwojem lub budową pakietów portable należy odzyskać cofnięte zmiany z 15–19.11.

### Maksymalnie trzy konkretne poprawki + bezpieczny plan odzyskania

1. **Odzyskać cofnięte pliki Pythona `src/` z `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` (19.11) / `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` (16.11):** przede wszystkim `streaming.py` (usunięcie `base=workers`, naprawa `encoder="cpu"`, `SILENT_CPU_FALLBACK=NO`, `GenericStageTimer`), `shared_memory.py`, `generic_gpu_hud.py`, `power_stats.py`, `cpu_power_monitor.py` oraz pozostałe cofnięte moduły GUI/wskaźników po przeglądzie diffów względem `STG` (zwłaszcza `project_mixin.py` i `nvidia_native_exporter.py`).
2. **Zintegrować `src/ffmpeg/generic_d3d11_exporter.py` (oraz źródła natywne `src/native/generic/d3d11_generic/`):** połączyć działający patch `P10.6/P10.8` (`AUTO RECTS` AMD+Intel, `Raporty\P10_8_INTEL_AUTO_RECTS_MAIN.diff`) z brakującymi elementami `amf_p1`/`amf_p2` z `P2_TEST.zip` (19.11), bez utraty żadnej z gałęzi.
3. **Zaktualizować przestarzałe / sprzętowo zależne testy** (`test_streaming_eof_sentinel_uses_blocking_put_helper` na `pipe_producer.finish()`, `test_generic_profile_slider_visibility_and_choices` oraz `test_validate_vendor_script_preflight_status_codes`) dopiero po odzyskaniu `src/`.

**Bezpieczny plan odzyskania (do wykonania w osobnym zadaniu):**
1. Utworzyć kopię zapasową bieżącego `C:\_DEV\SportCamHUD-generic\src` oraz zachować `Raporty\P10_8_INTEL_AUTO_RECTS_MAIN.diff`.
2. Wygenerować szczegółowe diffy wszystkich 32 rozbieżnych plików między `P2_TEST.zip`, `STG` i `HEAD`, aby nie nadpisać żadnych celowych poprawek Intel P9.5 (np. w `project_mixin.py` / `nvidia_native_exporter.py`).
3. Zastosować odzyskane pliki do `src/`, nałożyć/zmergować `P10.8 AUTO RECTS` na `generic_d3d11_exporter.py`, a następnie uruchomić pakiet `pytest` oraz krótki test eksportu AMD (bez commita bez zgody użytkownika).

---

**Rekomendowany kolejny krok:** osobne zadanie naprawczo-integracyjne realizujące powyższy 3-etapowy plan odzyskania źródeł z `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` z zachowaniem `P10.6/P10.8 AUTO RECTS`.
