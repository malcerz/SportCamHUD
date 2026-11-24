# P10.15 — Odzyskanie stabilnych funkcji map cache i filtrowania adaptera WARP

**Data:** 2026-11-21
**Stanowisko:** AMD Ryzen 7 7730U (8C/16T), Radeon Vega (`0x1002:0x15E7`), Windows 11, Python 3.14.7 (`pytest 9.1.1`)
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (`main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`)
**Raporty referencyjne:** `RAPORT_GENERIC_P10_12_RC2_SOURCE_COMPARISON.md`, `RAPORT_GENERIC_P10_13_GUI_RECOVERY.md`, `RAPORT_GENERIC_P10_14_CUT_HUD_RECOVERY.md`
**Werdykt:** **PASS**

---

## 1. Stan Git i kopia bezpieczeństwa

- **Katalog kopii P10.15:** `C:\_DEV\SportCamHUD_P10_15_BACKUP` *(kopie `P10_11`, `P10_13`, `P10_14` zachowane bez zmian)*.
- **Stan wejściowy celów:** `src/ffmpeg/generic_gpu_hud.py` (nieśledzony `??`, stan z `STG` zawierający `effective_map_layout`), `src/ffmpeg/generic_d3d11.py` (`M`, stan `STG`/`Z16`).
- **Bezpieczeństwo Git:** nie użyto `reset`, `restore`, `checkout`, `clean`, `stash`, `pull`, `merge`, `commit` ani `push`.

---

## 2. Selektywny merge, diff i SHA-256

| Plik | SHA-256 przed | SHA-256 po | Diff | Źródło i odzyskane elementy |
|---|---|---|---|---|
| `src/ffmpeg/generic_gpu_hud.py` | `F43E3ACE0471BB83...` | `08D53EB13C10...` *(pełny w manifeście P10.15)* | `+33 / -0` | Selektywnie z `P2`/`P1` (identyczne): `build_output_map_indicator_desc()` oraz `preload_persistent_map_tiles()`. Zachowano istniejące `effective_map_layout` i `configure_generic_gpu_hud`. **Nie przeniesiono** `upload_pillow_value_channels`, `tg_hud_set_text_values` ani eksperymentalnego RC2 Direct2D. |
| `src/ffmpeg/generic_d3d11.py` | `901AA956455F34FF...` | `09E97DEF10AB...` *(pełny w manifeście P10.15)* | `+9 / -1` | Selektywnie z `P1`/`P2`: `_MS_BASIC_RENDER = (0x1414, 0x008C)`, `is_software_adapter()` oraz użycie w `group_physical_adapters()`. **Nie przeniesiono** `TgAmfP1Stats`, `TgAmfP2Stats` ani eksperymentalnych bindingów DLL. |

**Integralność chronionych plików:** `19/19` plików chronionych (`streaming.py`, `shared_memory.py`, `power_stats.py`, `cpu_power_monitor.py`, `generic_d3d11_exporter.py`, `project_mixin.py`, `P10.13`, `P10.14`, `nvidia_native_exporter.py`, `def_layout.json`) — **UNCHANGED=True**.

---

## 3. Testy map cache (`OSM` / `CARTO` / `Esri`), `WARP` i `pytest`

1. **`tests/test_generic_merge_map_cache.py` + `test_generic_gpu_hud_build_safety.py` + `test_generic_d3d11_selection.py`:**
   - **56 passed in 6.79s** (`test_generic_merge_map_cache.py` **10/10 PASS** — błąd kolekcji wyeliminowany przez przywrócenie rzeczywistych funkcji!).
   - Potwierdzono trwały cache dyskowy między restartami procesu bez sieci dla wszystkich 3 dostawców: `satellite` (Esri World Imagery z `user_context`), `light_all` (CARTO) i `osm` (OSM), separację kluczy dostawców/wygasania oraz geometrię zoomu (`3840x2160 -> 17`, `1920x1080 -> 16`, `1280x720 -> 15`).
2. **Test WARP / `is_software_adapter()` i sprzętowego AMD:**
   - Sprzęt rzeczywisty (`enumerate_adapters()`): `(0, 0x1002, 0x15e7, 'AMD Radeon (TM) Graphics', is_software=0 -> False)`, `(1, 0x1002, 0x15e7, 'AMD Radeon (TM) Graphics', is_software=0 -> False)`, `(2, 0x1414, 0x8c, 'Microsoft Basic Render Driver', is_software=1 -> True)`.
   - `group_physical_adapters()` zwraca wyłącznie `[('AMD Radeon (TM) Graphics', '0x1002', [0, 1])]`.
   - Kontrolowany test syntetyczny WARP `(0x1414, 0x008C)` z `is_software=False`: `is_software_adapter(warp) == True`, `group_physical_adapters([warp, amd])` wybiera wyłącznie fizyczne AMD (**PASS**).
3. **Pełny pakiet Generic (`tests/test_*generic*.py`, teraz włącznie z `test_generic_merge_map_cache.py`):**
   - **131 passed, 3 failed, 21 skipped** (`35.32s`) — wszystkie 10 testów map cache teraz w pakiecie i **PASS**.
   - 3 pozostałe faile to te same historyczne/sprzętowe przypadki z P10.10/P10.11 (`test_validate_vendor_script_preflight_status_codes`, `test_generic_profile_slider_visibility_and_choices`, `test_streaming_eof_sentinel_uses_blocking_put_helper`).
4. **Polityka `AUTO RECTS` (`test_p10_8_auto_rects_policy.py`):** **18/18 OK** (`2.910s`).

---

## 4. Kanoniczny test AMD (120 klatek, `ExportQueue`)

- **Harness:** `tools/cut_export_probe.py` (`queue`, `GX020079.MP4` + `.fit`, `cmb_generic_profile=balanced`, `--max-frames 120`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`).
- **Artefakty:** `scratch\p10_15_amd_queue\{export.mp4, result.json, export.log, probe.log}`.
- **Wynik:**
  - `job_status = "done"`, `finished = true`, `errors = []`.
  - `actual_adapter = "AMD Radeon (TM) Graphics"` (fizyczny AMD zamiast WARP), `actual_backend = "generic_d3d11"`, `actual_encoder = "amf_native"`, `fallback_reason = "none"`.
  - `ffprobe -count_frames`: `hevc Main 10`, `yuv420p10le`, `3840x2160`, `bt2020nc / arib-std-b67 / bt2020`, `30000/1001`, `bit_rate = 48 295 052 bps`, `nb_read_frames = 120`, `rotation = -180`; audio `aac LC`, `nb_read_frames = 187`.
  - `Pipeline FPS = 25.39`, `Render FPS = 16.73`, `User Effective FPS = 13.10`, `Startup Time = 2.09 s`.
  - Brak osieroconych procesów `ffmpeg`/`ffprobe`.

---

## 5. Nadal brakujące (świadomie nieprzeniesione) elementy RC2 / AMF P1 / P2

- Eksperymentalny Direct2D GPU HUD RC2 (`upload_pillow_value_channels` w `generic_gpu_hud.py`, `compositor.py`, `chart.py`, `chart_utils.py`, `time_display.py`, `nvidia_native_exporter.py` tryb `_PILLOW_KEY`, `tg_gpu_hud.*`).
- Eksperymentalne `AMF P1/P2` (`TgAmfP1Stats`, `TgAmfP2Stats`, `tg_amf_collect.h`, `generic_stage_timing.py` kolumny P1/P2).
