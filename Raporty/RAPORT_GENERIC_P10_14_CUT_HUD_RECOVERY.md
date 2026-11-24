# P10.14 — Odzyskanie obsługi zakresów klatek i szybkiego przygotowania HUD dla wycięć

**Data:** 2026-11-21
**Stanowisko:** AMD Ryzen 7 7730U (8C/16T), Radeon Vega (`0x1002:0x15E7`), Windows 11, Python 3.14.7 (`pytest 9.1.1`)
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (`main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`)
**Raporty referencyjne:**
- `Raporty\RAPORT_GENERIC_P10_12_RC2_SOURCE_COMPARISON.md`
- `Raporty\RAPORT_GENERIC_P10_13_GUI_RECOVERY.md`
**Werdykt:** **PASS**

---

## 1. Kopia bezpieczeństwa i weryfikacja przed edycją

- **Katalog kopii P10.14:** `C:\_DEV\SportCamHUD_P10_14_BACKUP` *(zachowano kopie `P10_11` i `P10_13` bez zmian)*.
- **Stan wejściowy:** wszystkie 4 pliki docelowe w `CUR` były czyste względem `HEAD` (`04f1c77`), identyczne ze stanem `C:\_DEV\SportCamHUD_P10_11_BACKUP\src` oraz identyczne bajtowo między `F:\GoPro\SportCamHUD_RC2_AMF_P2_TEST.zip` a `dist\SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`.
- **Bezpieczeństwo Git:** nie użyto `reset`, `clean`, `checkout`, `restore`, `stash`, `pull`, `merge`, `commit` ani `push`.

---

## 2. Odzyskane pliki i funkcje (4/4 z `P2 == Z16`)

| Plik | SHA-256 przed (`CUR`) | SHA-256 po (`== P2 == Z16`) | Odzyskane funkcje |
|---|---|---|---|
| `src/prepared_native_hud.py` | `64FAC8C45CE4...` | `542B3C7AFBA8B672B44ED798C259ABC13631629BA90C59A2FDD312EE557C3E38` | `derive_cut_native_states()` (szybkie wycinanie `nvidia_states.bin` po indeksach z przepisaniem `frame_index`/`timestamp_sec` na oś wynikową bez ponownego przygotowania klatek) oraz rzucanie `HUDFrameRangeMismatch`. |
| `src/prepared_hud_frames.py` | `1534A09666C1...` | `3C1B57E5FEF9B05177E174CE165BDF8A719411D807F69E31EE97C87C483BE529` | `HUDFrameRangeMismatch(HUDNotReady)` oraz wywołanie `derive_cut_native_states(provider, view, indices)` z fallbackiem do `prepare_native_states(view)`. |
| `src/ffmpeg/render_errors.py` | `E29793C63B77...` | `C7A670DBB7E8BCF0CDBD8173C2330221023D5FB421C01EB37AFAA93801AA9C3F` | Mapowanie `HUDFrameRangeMismatch` / `"FRAME RANGE MISMATCH:"` na `PreflightError(code="HUD_FRAME_RANGE_MISMATCH", scope=JOB_ONLY)`. |
| `src/ffmpeg/nvidia_child_process.py` | `77AB8740B908...` | `C9E7D799842A6027AF045B715AB723F00EEDD1EBBA1388032D7B6F46A42FA2D8` | Przekazywanie `source_video_timeline` w `job_args` do `stream_overlay_pipe(...)` (brak konfliktu z NVIDIA Pascal RC1; `render_mixin.py` już przekazuje `source_video_timeline`). |

---

## 3. Wyniki testów jednostkowych i kontraktowych (`pytest`)

Polecenie:
`python -m pytest -v tests/test_hud_skip_disabled_columns.py tests/test_nvidia_compass_heading_channel.py tests/test_nvidia_cut_frame_plan.py tests/test_preview_final_ready.py tests/test_rtx_hud_p0.py tests/test_hud_loading_real_gate.py tests/test_generic_d3d11_selection.py`

- **Wynik łączny:** **119 passed, 1 failed, 1 skipped, 1 xfailed** (`3m 24s`).
- **Wszystkie testy wycięć, indeksowania A–B, wielu wycięć, `derive_cut_native_states`, `HUD_FRAME_RANGE_MISMATCH` i selekcji Generic:** **100% PASS**:
  - `tests/test_nvidia_cut_frame_plan.py` (m.in. `test_frame_range_mismatch_is_not_reported_as_wait_or_reload`, `A_no_cuts`, `B_one_middle`, `C_three_cuts`, `DE_head_and_tail`, `D_from_start`, `E_to_end`, `test_scenario_f_short_range_after_cut_is_on_the_output_axis`, `test_inconsistent_ranges_are_refused_with_the_actual_numbers`): **PASS**.
  - `tests/test_rtx_hud_p0.py` (m.in. `test_prepared_source_channels_allow_new_consumer_without_rebuilding_frames`, `test_frame_index_view_slices_metric_channels`): **PASS**.
  - `tests/test_hud_skip_disabled_columns.py`, `tests/test_nvidia_compass_heading_channel.py`, `tests/test_preview_final_ready.py`, `tests/test_generic_d3d11_selection.py`: **PASS**.
- **1 fail niezwiązany z P10.14:** `tests/test_hud_loading_real_gate.py::test_project_tab_opens_only_after_hud_ready` (`t_hud_inactive is None` w `tools/hud_load_probe.py`; plik testu był już wcześniej lokalnie zmodyfikowany względem `HEAD`).

---

## 4. Krótki eksport AMD z wycięciem (120 klatek, `ExportQueue`)

- **Harness:** `tools/cut_export_probe.py` (tryb `queue`, `cuts=[[2.0, 5.0]]`, `F:\_DEV\BikeRideHUD-amd\Video\GX020079.MP4` + `.fit`, `cmb_generic_profile=balanced`, `--max-frames 120`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`).
- **Artefakty:** `scratch\p10_14_amd_cut_queue\{export.mp4, result.json, export.log, probe.log}`.
- **Wynik:**
  - `job_status = "done"`, `finished = true`, `errors = []`, `cuts_requested = [[2.0, 5.0]]`, `expected_kept = [[0.0, 2.0], [5.0, 37.7377]]`.
  - `actual_backend = "generic_d3d11"`, `actual_encoder = "amf_native"`, `fallback_reason = "none"`.
  - `ffprobe -count_frames`: `hevc Main 10`, `yuv420p10le`, `3840x2160`, `bt2020nc / arib-std-b67 / bt2020`, `30000/1001`, `bit_rate = 46 721 510 bps`, `nb_read_frames = 120`, `rotation = -180`; audio `aac LC`, `nb_read_frames = 188`.
  - `Pipeline FPS = 31.16`, `Render FPS = 18.27`, `User Effective FPS = 14.10`, `Startup Time = 2.31 s`.
  - Brak procesów `ffmpeg`/`ffprobe` po zakończeniu.

---

## 5. Kontrola integralności i pozostałe moduły

- **Chronione pliki (`15/15`):** `streaming.py`, `shared_memory.py`, `power_stats.py`, `cpu_power_monitor.py`, `generic_d3d11_exporter.py`, `project_mixin.py`, `generic_gpu_hud.py`, wszystkie 7 plików GUI z `P10.13` oraz `def_layout.json` — **UNCHANGED=True**.
- **Pozostałe nieodzyskane moduły (poza zakresem P10.14):** `is_software_adapter()` w `generic_d3d11.py`, `generic_gpu_hud.py` (map cache + RC2 GPU HUD) wraz z `indicators/*` i selektywnym merge `nvidia_native_exporter.py`, oraz eksperymentalne `AMF P1/P2` i kod C/C++.
