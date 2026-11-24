# P10.13 — Odzyskanie stabilnej warstwy GUI, kolejki, logów i bezpiecznego zamykania Qt/MPV

**Data:** 2026-11-21
**Stanowisko:** AMD Ryzen 7 7730U (8C/16T), Radeon Vega (`0x1002:0x15E7`), Windows 11, Python 3.14.7 (`pytest 9.1.1`)
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (`main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`)
**Raporty referencyjne:**
- `Raporty\RAPORT_GENERIC_P10_11_CORE_RECOVERY.md`
- `Raporty\RAPORT_GENERIC_P10_12_RC2_SOURCE_COMPARISON.md`
**Werdykt:** **PASS**

---

## 1. Kopia bezpieczeństwa i weryfikacja przed edycją

- **Katalog kopii P10.13:** `C:\_DEV\SportCamHUD_P10_13_BACKUP` *(utworzony jako nowy katalog; kopia `C:\_DEV\SportCamHUD_P10_11_BACKUP` pozostała nietknięta)*.
- **Zabezpieczone artefakty:** `git_head.txt`, `git_status_before.txt`, `git_diff_src_before.patch`, `targets_before/` (kopie wszystkich 7 plików docelowych przed edycją), `sha256_manifest_before.json`, `sha256_manifest_after.json`.
- **Kontrola stanu wejściowego:** wszystkie 7 plików docelowych w `CUR` były identyczne ze stanem `C:\_DEV\SportCamHUD_P10_11_BACKUP\src` (brak jakichkolwiek nowych niezależnych zmian od P10.11/P10.12) oraz identyczne bajtowo między `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` a `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`.
- **Bezpieczeństwo Git:** nie użyto `reset`, `restore`, `checkout`, `clean`, `stash`, `pull`, `merge`, `commit` ani `push`.

---

## 2. Odzyskane pliki (7/7 z `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` == `Z16`)

| Plik | SHA-256 przed (`CUR`) | SHA-256 po (`== P2 == Z16`) | Odzyskane funkcje |
|---|---|---|---|
| `src/gui/export_queue.py` | `0301C767A59C...` | `1DC2F0959A73CDE100BB8029CD0ED38FCB2E262F3A49B506AA017D4EFFA0C5A6` | Pola `cpu_power_*` w `ExportJob`, reset przy retry, argument `cpu_power` w `mark_finished()`. |
| `src/export_log.py` | `C37B946B4595...` | `3DA80183D4217EA7B2D8FD03AD4DE42E1CEC3EAA6B03305F7400006C9907C876` | `Pipeline FPS (Active)`, `Startup Time`, `cpu_power_monitoring`, `Encoder Routing` (`requested`/`actual_backend`/`actual_encoder`/`fallback_reason`). |
| `src/render_progress.py` | `7626648632B6...` | `29561E7ED708F77E719BF03153D5A378E27E7B578DE33DD03A684EB4A122BD8F` | Pole `cpu_power_snapshot: object | None = None` w `RenderProgress`. |
| `src/gui/qt/tabs/render_tab.py` | `1FAB99AD8A0D...` | `8F3D9506F76B0D88EF95A9307295E61808A2742B95CD2BFFA24C9078FA371EE2` | `lbl_cpu_mode_warning`, obsługa świadomego wyboru CPU (`resolved_encoder="cpu"`), rozdzielony `CpuPowerMonitor`, `pipeline_fps`, `startup_seconds`, `_routing_info`. |
| `src/gui/qt/_mixins/render_mixin.py` | `2BDF145E8FF7...` | `F40D0651261C56914DAF8A8CEB4AFB39D7C322D50D5AC8AB4FC60F3C5D42ACC9` | Spójność `final_fps` w `emit_terminal_state`, `cpu_power` w `export_queue.mark_finished()`, `cpu_power_monitoring` i `_routing_info` w logu. |
| `src/gui/qt/_mixins/playback_mixin.py` | `B0A18E279CBF...` | `54C8EEA967173EFDC4F03ABB01FD0A46166271ABF572545C12B2B4049CB567AB` | `shutdown_playback()` — bezpieczne zatrzymywanie timerów, wątku kompozytora, `_nv_native_preview_renderer`, `mpv_player.terminate()` i `media_player`. |
| `src/gui/qt/main_window.py` | `230065FF03A1...` | `EFCBF17FAB81449AC18297933A6CE6437A05EAF3A4ECC0C53D4C1A27205B7491` | Bezpieczne `closeEvent()` z `cancel_render_and_wait`, `preparation.wait(5.0)`, `preview_viewport_prefetch.stop(0.5)`, `_stop_export_preview` i `controller.shutdown_playback()`. |

**Konflikty:** brak (żaden z 7 plików nie miał nowszych lokalnych zmian w `CUR` ani rozbieżności między `Z16` i `P2`).

---

## 3. Wyniki testów jednostkowych (`pytest`) i polityki `AUTO RECTS`

1. **Testy ukierunkowane (GUI, kolejka, moc CPU/GPU, routing, FPS, lifecycle):**
   `python -m pytest -v tests/test_generic_nvenc_and_cpu_power_fix.py tests/test_cpu_power_monitor.py tests/test_power_final_snapshot.py tests/test_streaming_queue_lifecycle.py tests/test_export_hud_report_backends.py`
   - **Wynik:** **87 passed, 1 failed** (`6.25s`).
   - **Wszystkie 3 wcześniej failujące testy z P10.11 — teraz PASS:**
     - `test_explicit_cpu_selection_preserved_and_visible_in_gui_and_log` (**PASS**)
     - `test_gui_popup_and_export_log_keep_fps_intervals_distinct_and_consistent` (**PASS**)
     - `test_generic_stream_metrics_consistent_across_queue_statusbar_popup_and_log` (**PASS**)
   - Jedyny fail (`test_fit_text_indicator_ignores_configured_source_reproduction`) jest wcześniej znanym failem niezwiązanym z P10.13.

2. **Pakiet Generic + `test_shutdown_lifecycle.py` (z wyłączeniem `test_generic_merge_map_cache.py`):**
   - **Wynik:** **124 passed, 3 failed, 21 skipped** (`29.96s`) — poprawa z `118 passed, 6 failed, 21 skipped` w P10.11.
   - `test_shutdown_lifecycle.py`: **PASS (100%)**.
   - **3 pozostałe faile niezwiązane z P10.13** (identyczne jak w P10.10/P10.11):
     1. `test_validate_vendor_script_preflight_status_codes` (brak `PIL` w domyślnym `python` z PATH PowerShell / sprzęt AMD),
     2. `test_generic_profile_slider_visibility_and_choices` (zależny od obecności `"intel"` na maszynie),
     3. `test_streaming_eof_sentinel_uses_blocking_put_helper` (nieaktualny test szukający `_put_frame(None)` zamiast `pipe_producer.finish()`).

3. **Polityka `AUTO RECTS` (`C:\_DEV\P10_8_AMD_Integration_20261120\test_p10_8_auto_rects_policy.py`):**
   - **18/18 OK** (`2.793s`).

---

## 4. Kanoniczny test AMD (120 klatek, kolejka `ExportQueue`)

- **Harness:** `tools/cut_export_probe.py` (tryb `queue`, `--userdata scratch\p10_13_amd_queue\userdata`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `F:\_DEV\BikeRideHUD-amd\Video\GX020079.MP4` + `.fit`, `cmb_generic_profile=balanced`, `--max-frames 120`).
- **Artefakty:** `scratch\p10_13_amd_queue\{export.mp4, result.json, export.log, probe.log}`.

| Kryterium | Wynik obserwacji | Status |
|---|---|---|
| Kolejka i routing | `job_status = "done"`, `finished = true`, `errors = []`, `actual_backend = "generic_d3d11"`, `actual_encoder = "amf_native"`, `actual_adapter = "AMD Radeon (TM) Graphics"`, `fallback_reason = "none"` | **PASS** |
| Kompletność MP4 (`ffprobe -count_frames`) | `hevc Main 10`, `yuv420p10le`, `3840x2160`, `bt2020nc` / `arib-std-b67` (HLG) / `bt2020`, `30000/1001`, `bit_rate = 48 295 052 bps`, `nb_read_frames = 120`, `rotation = -180` | **PASS** |
| LIVE MUX AAC | `aac LC`, `nb_read_frames = 187`, `av_delta_s = -0.0147s` | **PASS** |
| Dane FPS w `export.log` i `result.json` | `Pipeline FPS (Active): 28.94 FPS`, `Render FPS (Loop): 18.28 FPS`, `User Effective FPS: 14.18 FPS`, `Startup Time: 2.09 s` | **PASS** |
| Rozdzielona moc GPU/CPU | `ADLX GPUPower` (`avg 30.9 W, max 33.0 W, 0.052 Wh`) oraz `Core Temp CPU Package Power` (`avg 31.4 W, max 34.2 W, 0.071 Wh`) — osobne linie bez sumowania | **PASS** |
| Zamykanie i procesy | `[PROC] playback stopped; MPV and compositing worker joined`, `[PROC] GUI closeEvent complete`, `[PROBE] shutdown complete`, brak procesów `ffmpeg`/`ffprobe` | **PASS** |

---

## 5. Test zamykania (`closeEvent` / `shutdown_playback`)

- **Bezczynna aplikacja z załadowanym podglądem (`cut_export_probe.py --no-export`):** `EXIT=0`, `[PREVIEW RESOURCE RELEASE] reason=app_shutdown worker_alive=0`, `[PROC] playback stopped; MPV and compositing worker joined`, `[PROC] GUI closeEvent complete`, `[PROBE] shutdown complete`.
- **Po zakończonym eksporcie:** potwierdzone w przebiegu kolejkowym `scratch\p10_13_amd_queue\probe.log`.
- **Testy jednostkowe:** `tests/test_shutdown_lifecycle.py` **PASS**.
- **Ograniczenie:** nie wykonywano ręcznego klikania w oknie GUI użytkownika (wszystkie próby na izolowanej instancji).

---

## 6. Kontrola integralności po zadaniu

Porównanie `C:\_DEV\SportCamHUD_P10_13_BACKUP\sha256_manifest_before.json` ze stanem końcowym:
- Zmieniono **wyłącznie 7 dozwolonych plików** (`export_queue.py`, `export_log.py`, `render_progress.py`, `render_tab.py`, `render_mixin.py`, `playback_mixin.py`, `main_window.py`).
- **Wszystkie chronione pliki bez zmian (`UNCHANGED=True`):**
  - 4 moduły z P10.11 (`streaming.py`, `shared_memory.py`, `power_stats.py`, `cpu_power_monitor.py`),
  - `generic_d3d11_exporter.py` (AMD + Intel `AUTO RECTS`),
  - `project_mixin.py` (`_maybe_prevalidate_generic_hud_rects`),
  - `generic_gpu_hud.py`, `generic_d3d11.py`, `nvidia_native_exporter.py` (NVIDIA Pascal RC1), `def_layout.json`.

---

## 7. Pozostałe nadal nieodzyskane moduły (poza zakresem P10.13)

1. `src/prepared_hud_frames.py`, `src/prepared_native_hud.py`, `src/ffmpeg/render_errors.py`, `src/ffmpeg/nvidia_child_process.py` (obsługa `HUDFrameRangeMismatch` i `derive_cut_native_states`).
2. `src/ffmpeg/generic_d3d11.py` (`is_software_adapter()`).
3. `src/ffmpeg/generic_gpu_hud.py` (map cache `build_output_map_indicator_desc`, `preload_persistent_map_tiles` oraz RC2 GPU HUD) wraz z zależnościami w `src/indicators/{compositor,chart,chart_utils,time_display}.py` i selektywnym merge `src/ffmpeg/nvidia_native_exporter.py`.
4. Eksperymentalne zmiany `AMF P1/P2` i źródła natywne C/C++.
