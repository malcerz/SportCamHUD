# P10.11 — Kontrolowane odzyskanie krytycznych zmian produkcyjnych

**Data:** 2026-11-21
**Stanowisko:** AMD Ryzen 7 7730U (8C/16T), Radeon Vega (`0x1002:0x15E7`), Windows 11, Python 3.14.7 (`pytest 9.1.1`)
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (`main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`)
**Raport referencyjny:** `Raporty\RAPORT_GENERIC_P10_10_SOURCE_INTEGRITY.md`
**Werdykt:** **PASS** *(dla zakresu P10.11: wszystkie 4 krytyczne moduły odzyskane bez przenoszenia eksperymentalnego pipeline'u RC2/amf_p1/amf_p2, testy kontraktowe i kanoniczny eksport kolejkowy AMD 120/120 PASS; pozostałe nieodzyskane w tym etapie moduły GUI/GPU-HUD odnotowano jawnie jako nadal otwarte)*

---

## 1. Kopia bezpieczeństwa (przed modyfikacjami)

- **Katalog kopii:** `C:\_DEV\SportCamHUD_P10_11_BACKUP` (utworzony jako nowy katalog przed jakąkolwiek edycją).
- **Zabezpieczone artefakty:**
  - `git_status.txt` (`main...origin/main`, stan wejściowy working tree),
  - `git_head.txt` (`04f1c776797e0d27114340f6d0448d6a2f3596a4`),
  - `git_diff_binary_HEAD.patch` (`1 027 970` B — pełny diff binarny względem `HEAD`),
  - `sha256_manifest.json` (manifest SHA-256 i rozmiarów przed zmianami),
  - pełne kopie katalogów `src/` i `tests/` oraz `AGENTS.md` i `def_layout.json`,
  - wyodrębniona kopia eksportera: `generic_d3d11_exporter.py.AUTO_RECTS_LOCKED` (SHA-256: `633DFD4CF76821B64077142377E0FB5650742FA47004C8831E62BA48DA346C7F`).
- **Kontrola kompletności:** **1 313** skopiowanych plików, **0 niezgodności SHA-256** (`mismatches=0`).
- **Bezpieczeństwo Git:** nie użyto `reset`, `restore`, `checkout`, `clean`, `stash`, `pull`, `merge`, `commit` ani `push`.

---

## 2. Pliki i fragmenty odzyskane z archiwów

Źródła porównane trójstronnie (`CUR` vs `Z16`: `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` z 16.11 vs `P2`: `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` z 19.11 oraz `scratch\generic_gpu_hud_d2d11_probe_20261116\backup`):

| Plik | Diff vs kopia P10.11 | SHA-256 przed → po | Źródło i odzyskane elementy |
|---|---|---|---|
| `src/monitoring/power_stats.py` | `+30 / -7` | `26657A50...` → `CC61166CB18E7888226619F7C0E2FD5A93AB863CBE3E5E57BED8566B24FBB6D0` | Odzyskano z `Z16`/`P2`: `is_cpu_power_snapshot`, `format_power_pair`, rozdzielone etykiety `GPU Board Power` (`energia GPU`) vs `CPU Package Power` (`energia CPU`), bez sumowania mocy. |
| `src/monitoring/cpu_power_monitor.py` | `+244 / -19` | `1B6D8060...` → `D85AF67384F7778139AC257112A4A41C523DD0614F388641C08C32CD70A5B69F` | Odzyskano z `Z16`/`P2`: `StaleCpuPowerError`, `parse_coretemp_telemetry`, `_CoreTempFreshnessTracker`, domyślne włączenie user-mode SHM bez `is_elevated()` / bez wymuszania UAC (`interval=0.5`), walidacja aktualności `fPower[0]`. |
| `src/ffmpeg/shared_memory.py` | `+11 / -0` | `B25C404E...` → `48B052A430B140A408384C27667FB45EB17D3B2B5416D1107924F8077501B897` *(logicznie 1:1 z `Z16`/`P2` `50550AC9...`, różnica wyłącznie CRLF)* | Odzyskano z `Z16`/`P2`: obsługa 6-elementowej krotki zadania (`stage_timing_enabled`) w `render_frame_shm_job` i zwrot 4-elementowej krotki `(output_index, slot, compose_ms, shm_copy_ms)` przy zachowaniu 2/3-elementowego kontraktu, gdy stage timing jest wyłączony. |
| `src/ffmpeg/streaming.py` | `+133 / -26` | `46F6C22B...` → `94761DFE73E08A1DD62615BFF3ECD2F2499325B697DB0BE5233B581D9` | Selektywny merge sprawdzonych poprawek z `P2`/`Z16` z zachowaniem `select_generic_hud_rects` (AMD+Intel AUTO RECTS) i `pipe_producer` z `CUR`:<br>• **3.A:** `encoder = "cpu"` wcięte wyłącznie do bloku `except GenericFallback:`; ujednolicone sprawdzenia `(encoder == "cpu" or generic_plan is not None)` dla `_shm_slot_timeout_s`, `cpu_start_frame`, `cpu_rot180_metadata`, `TELEM_CPU_WORKERS` oraz `pipeline_audit.finalize`.<br>• **3.B:** usunięte `base=workers` z `generic_hud_workers_for_this_machine(overlay_w, overlay_h)`; zachowanie `workers = 1` przy `gpu_hud` oraz ochrona `SharedFramePool` warunkiem `n_workers > 1 and not _generic_no_hud_mode`.<br>• **3.C:** przywrócone `SILENT_CPU_FALLBACK=NO`, logowanie dokładnego `fallback_reason`, zapis `actual_backend`/`actual_encoder`/`actual_adapter`/`fallback_reason` do `active_process_holder`, wpis `[STAGE] Generic D3D11 child spawned ... encoder={generic_plan.encoder}` oraz `stream_metrics`.<br>• **3.D:** podpięty `GenericStageTimer` z `src/ffmpeg/generic_stage_timing.py` (zgodne API; przy wyłączonym `TELEM_GENERIC_STAGE_TIMING` `_generic_stage_timer is None`, do workerów leci 5-krotka, bez narzutu).<br>• **Nie przeniesiono:** zmian RC2 Direct2D (`output_width`/`output_height` w `configure_generic_gpu_hud`), `layout_hud_rects` ani eksperymentalnych flag `amf_p1`/`amf_p2`. |

---

## 3. Weryfikacja wyboru workerów (`16T / 12T / 32T / 64T`)

Bezpośrednie sprawdzenie `choose_generic_hud_workers` po usunięciu `base=workers` (przy `_workers_explicit=False`, bez ręcznego nadpisania `TELEM_CPU_WORKERS`):

| Konfiguracja CPU / RAM | 4K (`3840x2160`) | 1080p (`1920x1080`) | Powód (dla 4K) |
|---|---|---|---|
| **AMD 16T (`8C/16T`, 20 GiB RAM)** | **4** | **2** | `cpu 8C/16T -> 4, RAM 20.0 GB free -> 4` |
| **AMD 16T (`8C/16T`, 6.9 GiB RAM — stan bieżący)** | **3** *(lub **2** przy 6.0 GiB)* | **2** | `cpu 8C/16T -> 4, RAM 6.9 GB free -> 3` |
| **Intel 12T (`10C/12T` i7-1265U lub `6C/12T`, 12 GiB RAM)** | **3** | **2** | `cpu 10C/12T -> 3` / `cpu 6C/12T -> 3, RAM 12.0 GB free -> 3` |
| **32T (`16C/32T`, 32 GiB RAM)** | **4** | **2** | `cpu 16C/32T -> 8, RAM 32.0 GB free -> 4` |
| **64T (`32C/64T`, 64 GiB RAM)** | **4** | **2** | `cpu 32C/64T -> 16, RAM 64.0 GB free -> 4` |

- Jawnie przekazany parametr `workers=...` (`_workers_explicit=True`) nadal omija automatyczny dobór, a `TELEM_CPU_WORKERS` nadpisuje wynik dla ścieżek `cpu` i `generic_plan`.
- Automatyczny wybór nie tworzy już 11–15 (ani 31/63) procesów roboczych.

---

## 4. Testy jednostkowe i porównanie z P10.10

### 4.1 Testy kontraktowe (workerzy, routing, fallback, SharedMemory, Stage Timing, moc)
Polecenie:
`python -m pytest -v tests/test_generic_stage_timing.py tests/test_generic_d3d11_selection.py tests/test_generic_eof_sentinel_cancel.py tests/test_cpu_power_monitor.py tests/test_power_final_snapshot.py tests/test_generic_nvenc_and_cpu_power_fix.py tests/test_export_hud_report_backends.py tests/test_streaming_queue_lifecycle.py`
- **Wynik:** **136 passed, 5 failed, 0 errors** (w P10.10 dwa z tych plików — `test_cpu_power_monitor.py` i `test_generic_nvenc_and_cpu_power_fix.py` — nie przechodziły nawet kolekcji!).
- **Wszystkie odzyskane kontrakty PASS:**
  - `test_render_frame_shm_job_tuple_shape_off_vs_on` (**PASS**: 5-elementowa krotka bez stage-timing zwraca dokładną 2-krotkę `(0, 0)`, 6-elementowa zwraca 4-krotkę),
  - `test_generic_worker_selection_does_not_leak_31_worker_floor` (**PASS**),
  - `test_generic_d3d11_keeps_generic_encoder_and_logs_actual_hw_encoder` (**PASS**),
  - `test_generic_no_silent_cpu_fallback_logs_exact_reason` i `test_generic_fallback_to_cpu_path` (**PASS**: `SILENT_CPU_FALLBACK=NO`),
  - `test_cpu_render_does_not_attach_nvml_and_gpu_separates_cpu_power` (**PASS**: `format_power_pair`, brak sumowania),
  - `test_coretemp_ignores_105w_tdp_and_integrates_wh_over_time` oraz całość `tests/test_cpu_power_monitor.py` (**PASS**: m.in. `StaleCpuPowerError`, praca bez admina).
- **5 faili nadal otwartych (poza zakresem P10.11):**
  1. `test_streaming_eof_sentinel_uses_blocking_put_helper` — nieaktualny test szukający `_put_frame(None)` zamiast `pipe_producer.finish()` (`test_generic_eof_sentinel_cancel.py` 4/4 PASS);
  2. `test_explicit_cpu_selection_preserved_and_visible_in_gui_and_log` — `RenderTab` bez `lbl_cpu_mode_warning` (GUI `render_tab.py` / `export_log.py` poza zakresem P10.11);
  3. `test_gui_popup_and_export_log_keep_fps_intervals_distinct_and_consistent` — `render_tab.py` / `export_log.py` poza zakresem P10.11;
  4. `test_generic_stream_metrics_consistent_across_queue_statusbar_popup_and_log` — `render_tab.py` / `export_queue.py` poza zakresem P10.11;
  5. `test_fit_text_indicator_ignores_configured_source_reproduction` — wcześniej znany fail niezwiązany z P10.11.

### 4.2 Pakiet Generic (`tests/test_*generic*.py`, bez `test_generic_merge_map_cache.py`) oraz polityka AUTO RECTS
- **`tests/test_*generic*.py` (z wyłączeniem `test_generic_merge_map_cache.py` wymagającego `generic_gpu_hud.py`):** **118 passed, 6 failed, 21 skipped** (w P10.10 było **2 błędy kolekcji** w `test_generic_nvenc_and_cpu_power_fix.py` i `test_cpu_power_monitor.py` oraz **87 passed / 6 failed** na 9 wybranych plikach). 6 faili to 3 ww. testy GUI/queue/export_log, `test_streaming_eof_sentinel_uses_blocking_put_helper`, `test_generic_profile_slider_visibility_and_choices` (zależny od sprzętu, brak `"intel"` na AMD) oraz `test_validate_vendor_script_preflight_status_codes` (sprzęt AMD + `python` w PATH PowerShella).
- **`C:\_DEV\P10_8_AMD_Integration_20261120\test_p10_8_auto_rects_policy.py`:** **18/18 OK** (`2.800s`).

---

## 5. Krótki eksport sprzętowy AMD (120 klatek, kanoniczny harness kolejkowy)

- **Harness:** `tools/cut_export_probe.py` w trybie `queue` (rzeczywista kolejka GUI `ExportQueue`, izolowane `--userdata scratch\p10_11_amd_queue\userdata`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `TELEM_GENERIC_STAGE_TIMING` wyłączony).
- **Kanoniczna para wg `BENCHMARKS.md`:** `F:\_DEV\BikeRideHUD-amd\Video\GX020079.MP4` + `F:\_DEV\BikeRideHUD-amd\Video\GX020079.fit`, `def_layout.json`, `--combo cmb_generic_profile=balanced`, domyślny bitrate `40M`, `--max-frames 120`.
- **Artefakty:** `scratch\p10_11_amd_queue\{export.mp4, result.json, generic_stats.json, export.log, probe.log, frame_60.png}`.

| Kryterium | Obserwacja | Wynik |
|---|---|---|
| Kod wyjścia harnessu / kolejka | `cut_export_probe.py` rc = `0`, `job_status = "done"`, `finished = true`, `errors = []` | **PASS** |
| Rzeczywisty backend i enkoder | `actual_backend = "generic_d3d11"`, `actual_encoder = "amf_native"`, `actual_adapter = "AMD Radeon (TM) Graphics"`, `fallback_reason = "none"`, `fallback_used = false` | **PASS** |
| Pillow AUTO RECTS | `selected=RECTS reason=auto_amd_amf_native_pillow_validated env=auto vendor=0x1002 encoder=amf_native rects=16 area=46.3% violating=0 cached=True`, `hud_render_mode = "CPU_PILLOW_RGBA"` | **PASS** |
| Dobór workerów i RAM | Log: `[GENERIC D3D11] HUD workers: 2 (cpu 8C/16T -> 4, RAM 6.0 GB free -> 2; TELEM_CPU_WORKERS overrides)`. Przydzielono dokładnie **2** procesy robocze (`pid=28368`, `pid=2536`). Dla 2 workerów pula SHM wynosi `4` sloty × `33 177 600` B = `132,7 MB` + pamięć prywatna 2 procesów (wg P2.C ~873–900 MB/proces przy 4K; w tej sesji nie mierzono RSS `psutil` per PID) | **PASS** |
| Kompletność klatek / MP4 (`ffprobe -count_frames`) | `hevc Main 10`, `yuv420p10le`, `3840x2160`, `bt2020nc` / `arib-std-b67` (HLG) / `bt2020`, `30000/1001`, `nb_read_frames = 120`, `bit_rate = 47 830 107 bps`, rozmiar `24 070 089 B`, `finish_rc = 0`, `rotation = -180` | **PASS** |
| LIVE MUX audio | `[GENERIC D3D11 LIVE MUX] audio=copy`, `aac LC`, stereo `48 kHz`, `nb_read_frames = 187`, `av_delta_s = -0.015s` | **PASS** |
| Podgląd HUD (GPU tap) | `960x540 every 15 frames`: `delivered = 8`, `callback_errors = 0`, `frame_indices = [0, 15, 30, 45, 60, 75, 90, 105]` | **PASS** |
| Kontrola wizualna (`frame_60.png`) | Poprawna orientacja (bez obrotu do góry nogami), pełny czytelny HUD (mapa Esri ze śladem, wykresy kadencji/tętna, prędkościomierz, kompas, pochylenie, bateria Garmin/solar, dane GoPro) | **PASS** |
| Moc w `export.log` | `Moc (GPU Board Power — ADLX GPUPower): ostatnia 33.0 W, średnia 29.1 W, maksymalna 33.0 W, energia GPU 0.045 Wh` | **PASS** |
| Finalizacja i procesy potomne | Brak plików `.tmp.mp4`, `[PROC] registry empty`, `[PROBE] shutdown complete`, brak procesów `ffmpeg`/`ffprobe` po zakończeniu | **PASS** |

---

## 6. Weryfikacja integralności zakresu (Section 8)

Porównanie manifestu SHA-256 (`C:\_DEV\SportCamHUD_P10_11_BACKUP\sha256_manifest.json`) ze stanem końcowym repozytorium:
- **Zmodyfikowane pliki (poza `__pycache__`):** dokładnie **4** dozwolone pliki (`src/ffmpeg/streaming.py`, `src/ffmpeg/shared_memory.py`, `src/monitoring/power_stats.py`, `src/monitoring/cpu_power_monitor.py`).
- **`src/ffmpeg/generic_d3d11_exporter.py`:** **bez zmian** (SHA-256 `633DFD4CF76821B64077142377E0FB5650742FA47004C8831E62BA48DA346C7F` identyczny z `generic_d3d11_exporter.py.AUTO_RECTS_LOCKED`; AMD i Intel AUTO RECTS w pełni zachowane).
- **`src/ffmpeg/generic_gpu_hud.py`, `src/ffmpeg/generic_d3d11.py`, `def_layout.json`, kod C/C++, pliki NVIDIA Pascal RC1, GUI, wskaźniki, DLL, FFmpeg, testy:** **0 zmian**.

---

## 7. Stan pozostałych utraconych modułów (nadal otwarte po P10.11)

Zgodnie z ograniczeniami P10.11 (sekcja 5) świadomie **nie** odzyskiwano w tym zadaniu pozostałych modułów z `RAPORT_GENERIC_P10_10_SOURCE_INTEGRITY.md`. Nadal pozostają w stanie cofniętym względem kopii z 16.11 (`Z16`) i 19.11 (`P2`):
1. **`src/ffmpeg/generic_gpu_hud.py`** (brak m.in. `build_output_map_indicator_desc`, `preload_persistent_map_tiles` i zmian RC2 — przez co `tests/test_generic_merge_map_cache.py` nadal nie przechodzi kolekcji).
2. **Warstwa GUI / kolejki / logu mocy i metryk FPS** (`src/gui/qt/tabs/render_tab.py`, `src/gui/qt/_mixins/render_mixin.py`, `src/gui/qt/_mixins/playback_mixin.py`, `src/gui/qt/main_window.py`, `src/gui/export_queue.py`, `src/export_log.py`, `src/render_progress.py` — powodują 3 faile w `test_generic_nvenc_and_cpu_power_fix.py`).
3. **Pozostałe moduły z listy P10.10:** `src/ffmpeg/generic_d3d11.py`, `src/ffmpeg/generic_stage_timing.py` (wersja 19.11), `src/ffmpeg/nvidia_child_process.py`, `src/ffmpeg/nvidia_native_exporter.py`, `src/ffmpeg/render_errors.py`, `src/prepared_hud_frames.py`, `src/prepared_native_hud.py`, `src/gui/qt/_mixins/project_mixin.py`, `src/indicators/{chart,chart_utils,compositor,time_display}.py`, `src/ffmpeg/generic_d3d11_exporter.py` (ew. integracja `amf_p1`/`amf_p2`) oraz natywne C/C++ (`telem_d3d11_generic.cpp/.h`, `tg_amf_collect.h`, `tg_gpu_hud.cpp/.h`).

---

**Rekomendowany kolejny krok:** osobne zadanie odzyskania i zmergowania warstwy GUI/kolejki/logu (`render_tab.py`, `render_mixin.py`, `export_queue.py`, `export_log.py`, `render_progress.py`) oraz `generic_gpu_hud.py` (RC2 map cache) po uprzednim przeglądzie różnic, a następnie aktualizacja przestarzałych/sprzętowych testów.
