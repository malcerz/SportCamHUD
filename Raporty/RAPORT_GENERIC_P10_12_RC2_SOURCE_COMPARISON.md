# P10.12 — Porównanie archiwum Generic GPU HUD RC2 z utraconymi źródłami (`SportCamHUD-generic`)

**Data:** 2026-11-21
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (`main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`)
**Tryb:** Audyt **WYŁĄCZNIE DO ODCZYTU** (bez modyfikacji źródeł/testów, bez przebudowy DLL, bez eksportów, bez operacji mutujących Git)
**Raporty referencyjne:**
- `Raporty\RAPORT_GENERIC_P10_10_SOURCE_INTEGRITY.md`
- `Raporty\RAPORT_GENERIC_P10_11_CORE_RECOVERY.md`

**Status:** **BLOCKED** *(brak żądanego pliku `C:\_DEV\SportCamHUD-packages\SportCamHUD_Generic_GPU_HUD_RC2.zip` na dysku — bezpośrednia weryfikacja tego konkretnego archiwum jest zablokowana; jednocześnie wykonano pełne porównanie kodowe i kontraktowe `CUR` względem dostępnych archiwów pochodnych `SportCamHUD_RC2_AMF_P1_TEST.zip`, `P1_1_TEST.zip`, `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` oraz `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`)*

---

## 1. Zawartość ZIP, manifesty, daty, hashe i kompletność źródeł

### 1.1 Stan archiwów na dysku

| Archiwum | Ścieżka | Status | Rozmiar | Zakres dat `src/` w ZIP | Pliki ogółem / `src/` |
|---|---|---|---|---|---|
| **RC2 (żądane)** | `C:\_DEV\SportCamHUD-packages\SportCamHUD_Generic_GPU_HUD_RC2.zip` | **BRAK NA DYSKU** | — | — | — |
| **RC2 AMF P1** | `C:\_DEV\SportCamHUD-packages\SportCamHUD_RC2_AMF_P1_TEST.zip` | Obecne | `258 058 571` B | `2026-11-19 09:55:56` .. `10:10:46` | `643` / `490` |
| **RC2 AMF P1.1** | `C:\_DEV\SportCamHUD-packages\SportCamHUD_RC2_AMF_P1_1_TEST.zip` | Obecne | `258 061 541` B | `2026-11-19 09:55:56` .. `11:05:46` | `643` / `490` |
| **RC2 AMF P2** | `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` *(identyczne w `C:\_DEV\SportCamHUD-packages\`)* | Obecne | `250 067 261` B | `2026-11-19 11:42:16` .. `11:52:10` | `644` / `490` |
| **Z16 (16.11)** | `C:\_DEV\SportCamHUD-generic\dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` | Obecne | `273 034 282` B | `2026-11-01 09:25:56` .. `11:31` (`16.11`) | `401` / `352` |

### 1.2 Manifesty i relacja `RC2` ↔ `P1` / `P1.1` / `P2`

Wewnątrz `P1`, `P1_1` i `P2` znajdują się manifesty:
- `SHA256SUMS.json` (`642` wpisy w `P1`/`P1_1`, `643` w `P2`),
- `RC2_VERSION.json` (`version: "Generic-GPU-HUD-RC2-2026-11-19"`, `git_head: "04f1c776797e0d27114340f6d0448d6a2f3596a4"`, `source_files: 489`, `source_tree_sha256: "834d98db94666ea482e9abb9da0d855e99a81a6cdeca56f2d03a59603c5926d6"`, `generic_abi: 2`, `gpu_hud_default_enabled: false`),
- `RC2_AMF_P1_VERSION.json` (`base_package: "SportCamHUD_Generic_GPU_HUD_RC2.zip"`, `base_package_sha256: "52350c24b86a76976a6b1cc335d566f8bd9c794ac1da73c1c7c265c0a4dff908"`),
- `RC2_AMF_P2_VERSION.json` (`base_package: "SportCamHUD_Generic_GPU_HUD_RC2.zip"`, `previous_package: "SportCamHUD_RC2_AMF_P1_1_TEST.zip"`).

**Kompletność źródeł:**
- `P1`, `P1_1` i `P2` zawierają **kompletne drzewo `src/` (490 plików)** oraz `tests/`, `tools/`, `runtime/`, `SportCamHUD.py`, `TeleMGP.py`, `def_layout.json`, `assets/`, `presets/`.
- Manifest `RC2_AMF_P1_VERSION.json` jawnie wymienia **dokładnie 13 plików** zmodyfikowanych względem `SportCamHUD_Generic_GPU_HUD_RC2.zip` (w tym **10** w `src/`):
  - `src/ffmpeg/generic_d3d11.py`, `src/ffmpeg/generic_d3d11_exporter.py`, `src/ffmpeg/generic_stage_timing.py`,
  - `src/native/generic/d3d11_generic/{telem_d3d11_generic.cpp,telem_d3d11_generic.h,tg_amf_collect.h,tg_gpu_hud.cpp,tg_gpu_hud.h}`,
  - `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/{font_cache.cpp,hud_profile_counters.h}`.
- Pozostałe **480 plików `src/`** w `P1`/`P1_1`/`P2` (w tym **wszystkie pliki GUI, kolejki, logu, `generic_gpu_hud.py`, `streaming.py`, `prepared_*`, `indicators/*`**) są **identyczne z bazowym RC2** (`P1 == P1_1 == P2`). Dla 10 plików nadpisanych przez `P1`/`P2` dokładnego stanu `RC2` przed patchem P1 nie da się zweryfikować bezpośrednio bez brakującego `SportCamHUD_Generic_GPU_HUD_RC2.zip`.

---

## 2. Wyniki porównania `CUR` vs `Z16` vs `P1`/`P1_1` vs `P2` (wszystkie 491 plików `src/`)

Spośród **491** plików `src/` (po normalizacji końców linii CRLF/LF):
- **459 plików** jest identycznych między `CUR`, `Z16` (jeśli obecne), `P1`, `P1_1` i `P2` — w tym **3 moduły już odzyskane w P10.11**: `src/ffmpeg/shared_memory.py`, `src/monitoring/power_stats.py`, `src/monitoring/cpu_power_monitor.py`.
- **1 plik** występuje tylko lokalnie (`src/bikeridehud.egg-info/PKG-INFO`).
- **31 plików** różni się między `CUR`, `Z16`, `P1`/`P1_1` i `P2`.

### 2.1 Pliki priorytetowe i powiązane z P10.10 (analiza kodowa i kontraktowa)

#### A. Moduły chronione z P10.11 (`streaming.py`, `shared_memory.py`, `power_stats.py`, `cpu_power_monitor.py`)

| Plik | Czy `CUR` starsze? | `RC2` (w `P1`/`P2`) ma brakujące funkcje? | `P2` nowsze od `RC2`? | `RC2` ma funkcje nieobecne w `P2`? | Zależności kompletne? | Najlepsze źródło i ocena |
|---|---|---|---|---|---|---|
| `src/monitoring/power_stats.py` | **Nie** (`CUR == Z16 == P2`) | Nie (odzyskane w P10.11) | Nie | Nie | Tak | **Już odzyskane w P10.11** (nie nadpisywać) |
| `src/monitoring/cpu_power_monitor.py` | **Nie** (`CUR == Z16 == P2`) | Nie (odzyskane w P10.11) | Nie | Nie | Tak | **Już odzyskane w P10.11** (nie nadpisywać) |
| `src/ffmpeg/shared_memory.py` | **Nie** (`CUR == Z16 == P2` logicznie, różnica wyłącznie CRLF) | Nie (odzyskane w P10.11) | Nie | Nie | Tak | **Już odzyskane w P10.11** (nie nadpisywać) |
| `src/ffmpeg/streaming.py` | **Nie dla stabilnych poprawek** (`+13/-28` vs `P2`) | Tak — tylko 2 linie eksperymentalne RC2 D2D (`output_width`/`output_height` w `configure_generic_gpu_hud` i `getattr(process, "gpu_hud", False)`) | Nie (`P1 == P2`) | Nie | Tak (jeśli `generic_gpu_hud.py` zostanie odzyskany) | **Chronić `CUR`** (ma `P10.11` + `select_generic_hud_rects` AUTO RECTS; `P2` ma stare `layout_hud_rects`). Tylko selektywny merge 2 linii jeśli włączamy D2D GPU HUD. |

#### B. Warstwa GUI, kolejki, logu, postępu i przygotowania HUD (`Z16 == P1 == P1_1 == P2`)

Dla **wszystkich 10 poniższych plików** kopia z **16.11 (`Z16`)** i kopia z **19.11 (`P1`/`P1_1`/`P2`)** są **identyczne co do bajta**. Nie zawierają żadnych eksperymentalnych zmian `AMF P1/P2`.

| Plik | Czy `CUR` starsze? | Brakujące funkcje w `CUR` (obecne w `Z16 == RC2 == P2`) | `P2` nowsze od `RC2`? | Zależności kompletne? | Najlepsze źródło | Bezpieczeństwo odzyskania |
|---|---|---|---|---|---|---|
| `src/gui/export_queue.py` | **Tak** (`+22/-0`) | Rozdzielone pola `cpu_power_*` w `ExportJob`, reset przy retry, argument `cpu_power` w `mark_finished()` | Nie | Tak (`power_stats.py` już w `CUR`) | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/export_log.py` | **Tak** (`+25/-0`) | Logowanie `Pipeline FPS (Active)`, `Startup Time`, `cpu_power_monitoring`, `Encoder Routing` (`requested`/`actual_backend`/`actual_encoder`/`fallback_reason`) | Nie | Tak (`power_stats.py` + `streaming.py` już w `CUR`) | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/render_progress.py` | **Tak** (`+1/-0`) | Pole `cpu_power_snapshot: object | None = None` w `RenderProgress` | Nie | Tak | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/gui/qt/tabs/render_tab.py` | **Tak** (`+232/-44`) | `lbl_cpu_mode_warning` (testowany w `test_generic_nvenc_and_cpu_power_fix.py`), rozdzielony `CpuPowerMonitor` (`_cpu_power_monitor`, `_last_cpu_power_snapshot`), `resolved_encoder="cpu"` dla `render_mode=="cpu"`, `_routing_info`, przekazywanie `pipeline_fps`/`startup_seconds` | Nie | Tak (wymaga `export_queue.py`, `export_log.py`, `render_progress.py`) | `P2` / `Z16` | **Bezpieczne 1:1** (zweryfikować brak kolizji z P10.8) |
| `src/gui/qt/_mixins/render_mixin.py` | **Tak** (`+126/-9`) | Spójność `final_fps` w `emit_terminal_state`, `cpu_power_monitoring` + `_routing_info` w podsumowaniu logu, przekazanie `cpu_power` do `export_queue.mark_finished()` | Nie | Tak (z `render_tab.py`, `export_queue.py`, `export_log.py`) | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/gui/qt/_mixins/playback_mixin.py` | **Tak** (`+34/-0`) | `shutdown_playback()` — bezpieczne zatrzymanie timerów, wątku kompozytora, `_nv_native_preview_renderer`, `mpv_player.terminate()`, `media_player` (fix crasha Qt przy zamykaniu) | Nie | Tak (wywoływane z `main_window.py`) | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/gui/qt/main_window.py` | **Tak** (`+26/-2`) | Bezpieczne zamykanie w `closeEvent`: `cancel_render_and_wait`, `preparation.wait(5.0)`, `preview_viewport_prefetch.stop(0.5)`, `_render_tab._stop_export_preview`, `controller.shutdown_playback()` | Nie | Tak (wymaga `playback_mixin.py`) | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/prepared_hud_frames.py` | **Tak** (`+13/-2`) | `HUDFrameRangeMismatch(HUDNotReady)` + użycie `derive_cut_native_states` dla widoków z wycięciami | Nie | Tak (wymaga `prepared_native_hud.py`) | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/prepared_native_hud.py` | **Tak** (`+39/-3`) | `derive_cut_native_states()` (szybkie wycinanie `nvidia_states.bin` po indeksach bez ponownego przygotowania klatek) + rzucanie `HUDFrameRangeMismatch` | Nie | Tak | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/ffmpeg/render_errors.py` | **Tak** (`+11/-0`) | Obsługa `HUDFrameRangeMismatch` → `HUD_FRAME_RANGE_MISMATCH` | Nie | Tak (z `prepared_hud_frames.py`) | `P2` / `Z16` | **Bezpieczne 1:1** |
| `src/ffmpeg/nvidia_child_process.py` | **Tak** (`+2/-0`) | Przekazywanie `source_video_timeline` do procesu potomnego NVIDIA | Nie | Tak | `P2` / `Z16` | **Bezpieczne 1:1** |

#### C. `src/gui/qt/_mixins/project_mixin.py` — KRYTYCZNY KONFLIKT Z `AUTO RECTS`!

- **`CUR` (`STG`):** zawiera `_maybe_prevalidate_generic_hud_rects(self, ctx: dict)` (z `P10.6`/`P10.8` Intel/AMD `AUTO RECTS`, uruchamiające `maybe_prevalidate_generic_hud_rects_for_ctx` w tle po otwarciu projektu).
- **`Z16` / `P1` / `P2` / `HEAD`:** są sobie równe (`HEAD == Z16 == P2`), **nie mają** `_maybe_prevalidate_generic_hud_rects`.
- **Werdykt:** **NIE NADPISYWAĆ!** `CUR` jest **nowsze funkcjonalnie** w zakresie `AUTO RECTS`. Zostawić `CUR` bez zmian.

#### D. `src/ffmpeg/generic_gpu_hud.py` oraz warstwa wskaźników (`indicators/*`, `nvidia_native_exporter.py`)

| Plik | Stan `CUR` vs `Z16` vs `P2` | Brakujące funkcje w `CUR` | Charakter zmian | Zależności kompletne? | Rekomendacja |
|---|---|---|---|---|---|
| `src/ffmpeg/generic_gpu_hud.py` | `CUR` (`STG` z `effective_map_layout`) vs `Z16` (bez `effective_map_layout`) vs `P2` (`+308/-5`, `P1==P2`) | `build_output_map_indicator_desc` (wymagane przez `test_generic_merge_map_cache.py`), `preload_persistent_map_tiles`, `upload_pillow_value_channels`, `_frame_known_values`, `time_display_line_texts`, skalowanie `output_width`/`output_height` | **Częściowo stabilny fix map cache (`effective_map_layout`, `build_output_map_indicator_desc`, `preload_persistent_map_tiles`) + eksperymentalny RC2 Direct2D GPU HUD** (`gpu_hud_default_enabled=false`) | Wymaga zmian w `compositor.py`, `chart.py`, `chart_utils.py`, `time_display.py`, `nvidia_native_exporter.py` oraz `tg_gpu_hud.cpp` (dla `tg_hud_set_text_values`) | **Selektywny merge** (lub całość `P2` pod flagą `TELEM_GENERIC_GPU_HUD=0`, dopiero po zmergowaniu zależności w `indicators/*` i `nvidia_native_exporter.py`) |
| `src/indicators/compositor.py` | `CUR` (`STG`) vs `P2` (`+222/-182`, `P1==P2`) | Wydzielona funkcja `builtin_indicator_values(...)` współdzielona między Pillow a `generic_gpu_hud.py` | Refaktor pod **RC2 GPU HUD** (wspólna tabela wartości) | Kompletne z `generic_gpu_hud.py` | **Selektywny merge** razem z `generic_gpu_hud.py` |
| `src/indicators/chart_utils.py` | `CUR == HEAD == Z16` vs `P2` (`+8/-1`, `P1==P2`) | Parametr `axis_out: Optional[dict] = None` w `build_chart_background` | Refaktor pod **RC2 GPU HUD** | Kompletne z `generic_gpu_hud.py` | **Bezpieczny selektywny merge** (addytywny parametr opcjonalny) |
| `src/indicators/time_display.py` | `CUR == HEAD == Z16` vs `P2` (`+75/-30`, `P1==P2`) | `TIME_DISPLAY_DEFAULT_LABELS`, `time_display_line_label`, `time_display_value_strings`, `compose_time_display_block` | Refaktor pod **RC2 GPU HUD** | Kompletne z `generic_gpu_hud.py` | **Selektywny merge** (sprawdzić testy `time_display`) |
| `src/indicators/chart.py` | `CUR` (`STG`) vs `P2` (`+76/-20`, `P1==P2`) | `chart_unit_offsets(cfg, canvas_w, canvas_h)` (kontrakt RTX: ułamek `canvas_w/h` zamiast `chart_w/h`), `split_value_unit`, `value_unit_layout`, symetryczny padding | Refaktor pod **RC2 GPU HUD** + zmiana skali `Unit X/Y` | Kompletne z `generic_gpu_hud.py` i `nvidia_native_exporter.py` | **Selektywny merge** (uwaga: sprawdzić `test_chart_value_unit_position.py` i `test_etap8m7_chart_frame_clipping.py`) |
| `src/ffmpeg/nvidia_native_exporter.py` | `CUR` (`STG`) vs `P2` (`+462/-61`, `P1==P2`) | `_PILLOW_KEY`, `_PILLOW_OUTLINE_KEY`, `TIME_DISPLAY_LINE_PREFIX`, tryb semantyki Pillow w `build_canonical_indicators` (dla Generic GPU HUD; wyłączony dla NVIDIA Native) | **Ryzyko dla NVIDIA Pascal RC1** — modyfikuje współdzielony eksporter NVIDIA! | Zależne od `compositor.py`, `chart.py`, `time_display.py` | **Tylko selektywny merge z audytem NVIDIA Pascal RC1** (nigdy nie nadpisywać w ciemno) |

#### E. Eksporter Generic D3D11, `generic_d3d11.py`, `generic_stage_timing.py` i kod natywny C/C++

| Plik | Stan `CUR` vs `Z16` vs `P1` vs `P2` | Różnice i klasyfikacja | Najlepsze źródło i rekomendacja |
|---|---|---|---|
| `src/ffmpeg/generic_d3d11.py` | `CUR == STG == Z16` vs `P1` (`+42/-1`) vs `P2` (`+65/-1`) | 1) **Stabilny fix:** `is_software_adapter()` (`_MS_BASIC_RENDER = (0x1414, 0x008C)` — filtruje WARP nawet bez flagi DXGI).<br>2) **Eksperymentalne AMF P1/P2:** `TgAmfP1Stats`, `TgAmfP2Stats`, bindingi `tg_pipeline_get_p1_stats` / `tg_pipeline_get_p2_stats`. | **Selektywny merge z `P1`/`P2`:** odzyskać **wyłącznie `is_software_adapter()`**; `TgAmfP1Stats`/`TgAmfP2Stats` wstrzymać (brak DLL/testów na AMD). |
| `src/ffmpeg/generic_d3d11_exporter.py` | `CUR` (`STG` + `P10.8 AUTO RECTS`) vs `P1` vs `P2` | `CUR` ma pełny, zweryfikowany na AMD i Intelu mechanizm **AUTO RECTS** (`select_generic_hud_rects`, `maybe_prevalidate_generic_hud_rects_for_ctx`, `_is_amd_amf_native_eligible`, `_is_intel_qsv_eligible`, `_extract_telemetry_ranges`), którego **nie ma** w `Z16`/`P1`/`P2`. `P1`/`P2` mają tylko `layout_hud_rects` + eksperymentalne metryki `amf_p1`/`amf_p2`. | **CHRONIĆ `CUR`!** Nie nadpisywać! Ewentualnie przenieść w przyszłości tylko po akceptacji AMF P1/P2. |
| `src/ffmpeg/generic_stage_timing.py` | `CUR == Z16` (15.11) vs `P1 == P2` (`+37/-5`) | `P1`/`P2` dodają kolumny `amf_wait_ms`, `flush_ms`, `create_ms`, `submit_ms`, `collect_ms`, `inflight` oraz `opt_cols` (`d2d_begin_ms`, `d2d_draw_ms`, `d2d_enddraw_ms`, `font_hits`, `font_misses`, `geom_creates`, `geom_create_ms`, `settarget_ms`). | **Chronić `CUR`** (kompatybilne z `P10.11`); kolumny `P1`/`P2` potrzebne dopiero z DLL P1/P2. |
| `src/native/generic/d3d11_generic/{telem_d3d11_generic.*, tg_amf_collect.h, tg_gpu_hud.*}` | `CUR` vs `Z16` vs `P1` vs `P1_1` vs `P2` | `P1`/`P1_1`/`P2` zawierają eksperymentalny `tg_amf_collect.h` (non-blocking AMF collect) i `P2` double-buffering HUD D2D + nowe metryki w `tg_gpu_hud.*` (oraz prawdopodobnie poprawki RC2 w `tg_gpu_hud.cpp` względem `CUR`, np. `tg_hud_set_text_values`). | **Nie ruszać teraz** (audyt bez przebudowy DLL; `P1`/`P2` oznaczone `AMD: NOT TESTED`, `Intel: NOT TESTED`). W osobnym zadaniu po dostarczeniu `RC2.zip` oddzielić stabilne poprawki `tg_gpu_hud` RC2 od AMF P1/P2. |
| `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/{font_cache.cpp,hud_profile_counters.h,map_indicator.*}` | `CUR == P2` dla `map_indicator.*` (`Z16` starsze); `CUR == Z16` dla `font_cache.cpp`, `hud_profile_counters.h` vs `P1 == P2` | `map_indicator.*` w `CUR` jest już aktualne (`== P2`). `font_cache.cpp` i `hud_profile_counters.h` w `P1`/`P2` dodają TLS liczniki `HudFontCacheFrameStats` dla P1. | **Chronić `CUR`** (NVIDIA Pascal RC1). |

---

## 3. Oddzielenie stabilnych poprawek od funkcji eksperymentalnych

1. **Stabilne poprawki produkcyjne (bezpieczne, bez wpływu na AMF P1/P2 i bez wymuszania Direct2D GPU HUD):**
   - Warstwa GUI / kolejki / logu / mocy CPU: `export_queue.py`, `export_log.py`, `render_progress.py`, `render_tab.py`, `render_mixin.py` (z `Z16 == RC2 == P2`).
   - Bezpieczne zamykanie Qt/MPV: `playback_mixin.py`, `main_window.py` (z `Z16 == RC2 == P2`).
   - Szybkie mapowanie wycięć i diagnostyka zakresu klatek: `prepared_hud_frames.py`, `prepared_native_hud.py`, `render_errors.py`, `nvidia_child_process.py` (z `Z16 == RC2 == P2`).
   - Wykrywanie software rasterizera WARP: `is_software_adapter()` w `generic_d3d11.py` (selektywnie z `P1`/`P2`).
   - Część map cache w `generic_gpu_hud.py`: `build_output_map_indicator_desc`, `preload_persistent_map_tiles` (z `P2`/`RC2`, przy zachowaniu `effective_map_layout` obecnego już w `CUR` i `P2`).
2. **Funkcje eksperymentalne RC2 Direct2D GPU HUD (domyślnie wyłączone: `TELEM_GENERIC_GPU_HUD=0`):**
   - `upload_pillow_value_channels` w `generic_gpu_hud.py` (wymaga `tg_hud_set_text_values` w `telem_d3d11_generic.dll`), `compositor.py`, `chart.py`, `chart_utils.py`, `time_display.py`, tryb `_PILLOW_KEY` w `nvidia_native_exporter.py`, 2 linie w `streaming.py`.
3. **Funkcje eksperymentalne AMF P1 / P2 (domyślnie wyłączone, nietestowane na AMD/Intel):**
   - `tg_amf_collect.h`, `TgAmfP1Stats`, `TgAmfP2Stats`, `TELEM_GENERIC_AMF_NONBLOCKING_COLLECT=1`, `TELEM_GENERIC_GPU_HUD_DOUBLE_BUFFER=1` w `generic_d3d11.py`, `generic_d3d11_exporter.py`, `generic_stage_timing.py`, `src/native/generic/d3d11_generic/*`, `font_cache.cpp`, `hud_profile_counters.h`.

---

## 4. Plan bezpiecznego odzyskania (bez wykonywania zmian w tym zadaniu)

1. **Etap 1 — Odzyskanie stabilnej warstwy GUI, zamykania i cut-HUD (11 plików 1:1 z `P2`/`Z16` + 1 selektywny):**
   - Utworzyć kopię zapasową `src/` przed edycją.
   - Odtworzyć **1:1** z `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` (identyczne z `Z16`): `export_queue.py`, `export_log.py`, `render_progress.py`, `render_tab.py`, `render_mixin.py`, `playback_mixin.py`, `main_window.py`, `prepared_hud_frames.py`, `prepared_native_hud.py`, `render_errors.py`, `nvidia_child_process.py`.
   - Selektywnie przenieść `is_software_adapter()` do `src/ffmpeg/generic_d3d11.py` (bez `TgAmfP1Stats`/`TgAmfP2Stats`).
   - **Nie dotykać:** `streaming.py`, `shared_memory.py`, `power_stats.py`, `cpu_power_monitor.py`, `generic_d3d11_exporter.py`, `project_mixin.py`, `generic_stage_timing.py`, kodu C/C++ ani DLL.
   - Zweryfikować `pytest` (powinny zniknąć wszystkie 3 faile GUI/queue/export_log z P10.11).
2. **Etap 2 — Odzyskanie `generic_gpu_hud.py` i zależności `indicators/*` (po dostarczeniu brakującego `SportCamHUD_Generic_GPU_HUD_RC2.zip`):**
   - Dostarczyć brakujące `SportCamHUD_Generic_GPU_HUD_RC2.zip` i porównać `tg_gpu_hud.cpp/.h` z `CUR` oraz `P2`.
   - Selektywnie zmergować `generic_gpu_hud.py` + `chart_utils.py` + `time_display.py` + `compositor.py` + `chart.py` + `nvidia_native_exporter.py` (z jawną weryfikacją braku regresji dla NVIDIA Pascal RC1 i testów `test_generic_merge_map_cache.py`, `test_chart_value_unit_position.py`, `test_etap8m7_chart_frame_clipping.py`).
3. **Etap 3 — Ewentualna ewaluacja AMF P1/P2 (osobne zadanie):**
   - Dopiero po stabilizacji Etapu 1–2 i na żądanie użytkownika wykonać testy A/B `TELEM_GENERIC_AMF_NONBLOCKING_COLLECT=1` i `TELEM_GENERIC_GPU_HUD_DOUBLE_BUFFER=1` na sprzęcie AMD bez naruszania `AUTO RECTS`, `LIVE MUX` ani `Main10 HLG`.
