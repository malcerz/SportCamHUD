# Raport: Porządkowanie repozytorium `SportCamHUD-generic` i odzyskanie miejsca na dysku

- **Data:** 2026-11-16
- **Repozytorium:** `C:\_DEV\SportCamHUD-generic`
- **Gałąź / HEAD:** `main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`
- **Status końcowy:** `PASS` (czyszczenie bezpiecznych artefaktów i kontrola integralności); walidacja sprzętowa AMD/Intel pozostaje `NOT TESTED` (host wyposażony wyłącznie w RTX 5070 Ti)

---

## 1. Podsumowanie przed vs po

| Metryka | Przed czyszczeniem | Po czyszczeniu | Zmiana / Odzysk |
|---|---:|---:|---:|
| Rozmiar całkowity (bajty) | `7,763,608,498` B | `2,638,687,796` B | **`-5,124,920,702` B** |
| Rozmiar całkowity (GiB / MiB) | `7.230` GiB (`7,403.95` MiB) | `2.457` GiB (`2,516.45` MiB) | **`-4.773` GiB (`4,887.51` MiB / ~`5.12` GB dec.)** |
| Liczba plików | `21,410` | `18,160` | **`-3,250` plików** (po dodaniu 2 plików narzędzia/testu retencji) |
| Pliki śledzone (`git ls-files`) | `5,672` (`0.265` GiB) | `5,672` (`0.265` GiB) | `0` usuniętych |
| Pliki nieśledzone (`untracked`) | `136` (`0.006` GiB) | `138` (`0.006` GiB) | `+2` (`tools/cleanup_scratch_artifacts.py`, `tests/test_cleanup_scratch_dry_run.py`) |
| Pliki ignorowane (`ignored`) | `15,602` (`6.959` GiB) | `12,350` (`2.186` GiB) | `-3,252` plików (`-4.773` GiB) |

### Rozbicie po katalogach głównych (Przed vs Po)

| Katalog | Przed [MiB] (pliki) | Po [MiB] (pliki) | Różnica [MiB] |
|---|---:|---:|---:|
| `scratch` | `5,850.52` (`11,739`) | `1,008.41` (`10,415`) | `-4,842.11` |
| `runtime` | `564.86` (`44`) | `564.86` (`44`) | `0.00` (PROTECT) |
| `Raporty` | `263.76` (`5,753`) | `263.74` (`5,750`) | `-0.02` (`Raporty/__pycache__`) |
| `dist` | `260.39` (`1`) | `260.39` (`1`) | `0.00` (PROTECT) |
| `<root_files>` | `188.07` (`51`) | `188.07` (`51`) | `0.00` |
| `cache` | `108.13` (`326`) | `108.13` (`326`) | `0.00` (PROTECT) |
| `.git` | `83.07` (`218`) | `83.07` (`218`) | `0.00` (PROTECT) |
| `tests` | `34.32` (`1,726`) | `6.88` (`460`) | `-27.44` (`tests/__pycache__`) |
| `src` | `25.84` (`1,109`) | `8.66` (`490`) | `-17.18` (`src/**/__pycache__`) |
| `build` | `10.14` (`28`) | `10.14` (`28`) | `0.00` (PROTECT/REVIEW) |
| `native` | `6.25` (`125`) | `6.25` (`125`) | `0.00` (REVIEW) |
| `assets` | `3.01` (`2`) | `3.01` (`2`) | `0.00` (PROTECT) |
| `debug` | `2.50` (`20`) | `2.50` (`20`) | `0.00` (REVIEW) |
| `tools` | `1.08` (`152`) | `0.83` (`128`) | `-0.25` (`tools/__pycache__`) |
| `third_party` | `0.97` (`52`) | `0.97` (`52`) | `0.00` (PROTECT) |
| `.pytest_cache` | `0.35` (`5`) | `0.00` (`0`) | `-0.35` |
| `__pycache__` (root) | `0.16` (`8`) | `0.00` (`0`) | `-0.16` |
| `scripts` | `0.17` (`28`) | `0.16` (`27`) | `-0.01` (`scripts/__pycache__`) |
| `include`, `mpv-dev`, `presets`, `docs`, `wzor`, `.vscode`, `benchmarks` | `0.37` (`22`) | `0.37` (`22`) | `0.00` (PROTECT) |

---

## 2. Audyt wyjściowy (Przed czyszczeniem)

Przed jakąkolwiek modyfikacją zweryfikowano brak aktywnych procesów eksportu/kompilacji (`ffmpeg`, `ffprobe`, `clang++`, `cl`, `SportCamHUD`, innych procesów `python`) oraz przeskanowano odniesienia w `src/`, `tools/`, `tests/`, `scripts/` do `scratch/`, `build/`, `native/`, `toolchains/`, `TeleM_project`, `mpv-dev`, `debug/`.

Kluczowe odkrycia audytu zależności:
- `native/d3d11_amf_pipeline/bin/telem_amd_native.dll` oraz `bin_test/telem_amd_native.dll` są bezpośrednio wskazywane przez `scripts/check_parity.py`, `tools/run_visual_parity_harness.py`, `tools/validate_5w_map_gpu.py` itp. Katalog `native/` nie kwalifikuje się do automatycznego usunięcia.
- `tests/test_intel_native_8c.py` importuje `scratch/canonical_harness_8c.py`, a `tests/test_indicator_exhaustive_proof.py` wczytuje `scratch/gui_field_catalog.json` — luźne skrypty i JSON-y w `scratch/` musiały zostać zachowane.
- `tools/build_generic_d3d11_clang.py` korzysta aktualnie z systemowego WinLibs (`BrechtSanders.WinLibs.POSIX.UCRT.LLVM`), a nie z `scratch/toolchains/llvm`, niemniej `scratch/toolchains/` (`935.88` MiB) stanowi lokalny cache narzędzi (`llvm-mingw.zip` + rozpakowany `llvm` + `libvpl.tar.gz` + `vpl`) i został zaklasyfikowany ostrożnie jako `REVIEW`.

### Top 30 największych katalogów przed czyszczeniem (głębokość do 3)

1. `scratch` — `5,850.52` MiB
2. `scratch/gpu_hud_validation` — `1,816.78` MiB
3. `scratch/generic_gpu_hud_package_20261116` — `1,355.52` MiB
4. `scratch/toolchains` — `935.88` MiB
5. `scratch/gpu_hud_gauge_battery` — `775.11` MiB
6. `scratch/toolchains/llvm` — `715.30` MiB
7. `scratch/gpu_hud_validation/a_cpu` — `705.10` MiB
8. `scratch/generic_gpu_hud_package_20261116/extracted_verify` — `678.78` MiB
9. `scratch/generic_gpu_hud_package_20261116/stage` — `676.48` MiB
10. `runtime` — `564.86` MiB
11. `scratch/gpu_hud_gauge_battery/b_gpu_fixed` — `451.98` MiB
12. `scratch/gpu_hud_validation/b_gpu` — `451.98` MiB
13. `runtime/common` — `427.68` MiB
14. `runtime/common/ffmpeg` — `426.92` MiB
15. `scratch/gpu_hud_lifecycle_20261116` — `270.18` MiB
16. `Raporty` — `263.76` MiB
17. `dist` — `260.39` MiB
18. `scratch/gpu_hud_lifecycle_20261116/export90` — `230.50` MiB
19. `scratch/gpu_hud_gauge_battery/synth_rot0` — `221.49` MiB
20. `scratch/p6_verify` — `213.98` MiB
21. `runtime/generic` — `120.02` MiB
22. `runtime/generic/bin` — `120.02` MiB
23. `cache` — `108.13` MiB
24. `scratch/gpu_hud_proto` — `102.33` MiB
25. `scratch/test_queue` — `101.32` MiB
26. `scratch/test_queue/userdata` — `101.30` MiB
27. `scratch/gpu_hud_gauge_battery/parity_rot180` — `94.92` MiB
28. `scratch/gui_random_hud_forensics` — `94.68` MiB
29. `.git` — `83.07` MiB
30. `.git/objects` — `82.24` MiB

### Top 30 największych plików przed czyszczeniem

1. `scratch/gpu_hud_validation/dec_source.yuv` — `261.04` MiB (`ignored`)
2. `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` — `260.39` MiB (`ignored`)
3. `scratch/generic_gpu_hud_package_20261116/stage/runtime/common/ffmpeg/ffmpeg.exe` — `213.56` MiB (`ignored`)
4. `scratch/generic_gpu_hud_package_20261116/extracted_verify/runtime/common/ffmpeg/ffmpeg.exe` — `213.56` MiB (`ignored`)
5. `runtime/common/ffmpeg/ffmpeg.exe` — `213.56` MiB (`ignored`)
6. `scratch/generic_gpu_hud_package_20261116/stage/runtime/common/ffmpeg/ffprobe.exe` — `213.36` MiB (`ignored`)
7. `scratch/generic_gpu_hud_package_20261116/extracted_verify/runtime/common/ffmpeg/ffprobe.exe` — `213.36` MiB (`ignored`)
8. `runtime/common/ffmpeg/ffprobe.exe` — `213.36` MiB (`ignored`)
9. `scratch/gpu_hud_validation/dec_b_post.yuv` — `189.84` MiB (`ignored`)
10. `scratch/gpu_hud_validation/dec_a_post.yuv` — `189.84` MiB (`ignored`)
11. `scratch/toolchains/llvm-mingw.zip` — `182.00` MiB (`ignored`)
12. `scratch/generic_gpu_hud_package_20261116/stage/libmpv-2.dll` — `114.18` MiB (`ignored`)
13. `scratch/generic_gpu_hud_package_20261116/extracted_verify/libmpv-2.dll` — `114.18` MiB (`ignored`)
14. `libmpv-2.dll` — `114.18` MiB (`ignored`)
15. `scratch/generic_gpu_hud_package_20261116/stage/runtime/generic/bin/avcodec-63.dll` — `93.30` MiB (`ignored`)
16. `scratch/generic_gpu_hud_package_20261116/extracted_verify/runtime/generic/bin/avcodec-63.dll` — `93.30` MiB (`ignored`)
17. `runtime/generic/bin/avcodec-63.dll` — `93.30` MiB (`ignored`)
18. `.git/objects/pack/pack-d3adb9cc36f6a04c00580f94c24a3a7cd7cd9e57.pack` — `80.54` MiB (`ignored`)
19. `scratch/test_queue/userdata/localappdata/SportCamHUD/cache/media/GX010414_a67bc6019d0aa4f5/gpmf.json` — `75.77` MiB (`ignored`)
20. `scratch/toolchains/llvm/llvm-mingw-20261006-ucrt-x86_64/bin/libLLVM-23.dll` — `74.08` MiB (`ignored`)
21. `scratch/toolchains/llvm/llvm-mingw-20261006-ucrt-x86_64/bin/libclang-cpp.dll` — `47.34` MiB (`ignored`)
22. `TeleM_project.zip` — `43.18` MiB (`ignored`)
23–30. `scratch/gpu_hud_validation/b_gpu/dump/hud_f00{000,030,058,059,060,061,090,119}_3840x2160.bgra_premul` — po `31.64` MiB każdy (`ignored`)

*(W repozytorium nie znajdowały się żadne pliki `.mp4`.)*

---

## 3. Klasyfikacja i wykonane czyszczenie

### A. `SAFE DELETE` — usunięte elementy (`4.773` GiB / `4,887.51` MiB)

Wszystkie poniższe pozycje były `git ignored` (zero plików śledzonych), odtwarzalne z kodu/źródeł i nieużywane przez żaden aktywny proces:

1. **Kopie robocze paczki AMD/Intel** (`1,355.26` MiB):
   - `scratch/generic_gpu_hud_package_20261116/stage/` (`676.48` MiB, `401` plików)
   - `scratch/generic_gpu_hud_package_20261116/extracted_verify/` (`678.78` MiB, `527` plików wraz z jego `__pycache__`)
   - *Uzasadnienie:* identyczna zawartość jest spakowana i zweryfikowana SHA-256 w chronionym `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`. Zachowano `make_package.py`, `verify_package.py`, `verify_summary.json`, `ntfy_response.json`, `extracted_warp_720/`.
2. **Surowe zrzuty klatek YUV/RGBA/P010/BGRA_PREMUL, tymczasowe profile `userdata` i crop PNG z zakończonych walidacji GPU HUD**:
   - `scratch/gpu_hud_validation/`: `dec_source.yuv`, `dec_a_post.yuv`, `dec_b_post.yuv` (`640.72` MiB), `a_cpu/dump/` (`696.09` MiB), `b_gpu/dump/` (`442.97` MiB), `crops/` (`15.17` MiB), oraz zawartość cache/ComputeCache w `a_cpu/userdata/` i `b_gpu/userdata/` (~`17.3` MiB; zachowano `analysis.json`, `analyze.py`, `run_export.ps1`, `result.json`, `generic_stats.json`, logi, `dll_backup/`).
   - `scratch/gpu_hud_gauge_battery/`: `b_gpu_fixed/dump/` (`442.97` MiB), `synth_rot0/*.bgra_premul` (`221.48` MiB; zachowano `probe.json`), `parity_rot180/*.p010` (`94.92` MiB), zawartość cache w `b_gpu_fixed/userdata/` (zachowano `compare.json`, `regression.json`, `compare.py`, `dll_backup/`).
   - `scratch/gpu_hud_lifecycle_20261116/`: `export90/dump/` (`221.48` MiB) oraz tymczasowe profile w `export90/userdata/` i `noexport_{before,prod_after,proto_after,proto_before}/` (~`43` MiB cache; zachowano `backup/`, `trace.dll`, `trace.cpp`, wszystkie `.py`, `.json`, `.log`).
   - `scratch/generic_gpu_hud_cross_vendor_20261116/warp_gauge_battery/*.bgra_premul` (`63.28` MiB; zachowano `probe.json`, `warp_1080/`, `warp_720_legacy_qt/`, `backup/`, logi i JSON).
   - `scratch/gpu_hud_proto/export_{a_cpu,b_gpu}/frames_png/` (`82.69` MiB — `6` zrzutów PNG klatek; zachowano `ab_run_summary.json`, `diff_f60_4x.png`, `frames.csv`, `samples.json`, statystyki i logi).
   - `scratch/p6_verify/` (`213.98` MiB — `10` samodzielnych zrzutów PNG 4K).
   - `scratch/test_queue/userdata/` (`101.0` MiB tymczasowy cache `gpmf.json`/`telemetry.npz`; zachowano `run_report.json` i `out_1.log`).
   - `scratch/gui_random_hud_forensics/` (`94.68` MiB — `30` powtarzalnych trace `.jsonl`).
   - Luźne debugowe PNG 4K w `scratch/`: `frame_sample.png` (`23.51` MiB), `test_cpu_player_view.png` (`22.14` MiB), `test_cpu_raw_view.png` (`22.13` MiB).
3. **Cache Pythona i pytest** (~`46.6` MiB łącznie wraz z końcowym dograniem po testach):
   - Wszystkie katalogi `__pycache__` (poza `.git`) oraz `.pytest_cache`.

> **Uwaga dotycząca blokady Windows (`WinError 5`):** W 9 katalogach tymczasowych `userdata` / `noexport_*` pozostało `18` plików czcionek (`digital-7 (mono).ttf`, `digital-7.ttf`, itp. o łącznym rozmiarze `0.59` MiB) w podkatalogach `Microsoft\Windows\Fonts\`, ponieważ są zablokowane przez systemowy cache czcionek Windows w bieżącej sesji. Pozostałe `170.19` MiB (`gpmf.json`, `telemetry.npz`, `ComputeCache`) zostało bezpiecznie usunięte bez wymuszania zmian uprawnień.

---

### B. `REVIEW` — elementy nieusunięte, wymagające świadomej decyzji użytkownika

| Ścieżka | Rozmiar | Uwagi i powód pozostawienia |
|---|---:|---|
| `scratch/toolchains/` | `935.88` MiB | Rozpakowany `llvm/` (`715.30` MiB), `llvm-mingw.zip` (`182.00` MiB), `vpl/` (`26.21` MiB), `libvpl.tar.gz` (`12.38` MiB). Obecnie `build_generic_d3d11_clang.py` używa systemowego WinLibs, ale pozostawiono jako potencjalną lokalną kopię toolchainów do ręcznego przeniesienia poza repozytorium. |
| `TeleM_project.zip` | `43.18` MiB | Starsze archiwum ZIP w katalogu głównym. |
| `mpv-dev.7z` | `28.89` MiB | Starsze archiwum `mpv-dev` w katalogu głównym (`runtime`/`libmpv-2.dll` są już wypakowane). |
| `scratch/nvidia_dll_rollback/` | `11.32` MiB | Historyczne kopie `telem_nvenc_native_*.dll` i manifestów do ewentualnego rollbacku. |
| `native/` | `6.25` MiB | Starsze drzewo natywne poza `src/native/` — nadal wskazywane przez kilka skryptów (`check_parity.py`, `run_visual_parity_harness.py`, `validate_5w_map_gpu.py`). |
| `runtime/*/*.bak_*` / `*.before_*` / `*.prev` | ~`5.1` MiB | Kopie zapasowe poprzednich `telem_amd_native.dll`, `telem_intel_native.dll`, `telem_d3d11_generic.dll`, `telem_gpmf_native.pyd`. |
| `scratch/baseline_dll/` | `3.74` MiB | Archiwalna kopia porównawcza DLL NVENC. |
| `scratch/gpu_hud_validation/dll_backup/`, `scratch/gpu_hud_gauge_battery/dll_backup/`, `scratch/gpu_hud_lifecycle_20261116/backup/` | `11.44` MiB | Kopie porównawcze DLL i źródeł prototypu GPU HUD. |
| `debug/` | `2.50` MiB | Pliki diagnostyczne (`diag_*.json/*.csv/*.log`, `nv_cadence_map_strip.jpg`). |
| `ltcdump.exe` | `1.08` MiB | Narzędzie binarne w katalogu głównym. |
| `build/generic_d3d11/` | `0.74` MiB | Pośrednie `.obj`, `.lib`, `.exp`, `.def` starszej kompilacji MSVC bez wynikowej `.dll`. |
| Pozostałe małe skrypty/logi w `scratch/` | ~`40` MiB | `qp-post-bench-local`, `generic_workers4_queue_final`, `rotation_generic`, `cpu_long_cut`, `canonical_harness_8c.py`, `gui_field_catalog.json` (część używana przez testy regresyjne). |

---

### C. `PROTECT` — elementy chronione (nienaruszone)

- `src/`, `tools/`, `tests/`, `scripts/`, `AGENTS.md`, `BENCHMARKS.md`, `def_layout.json`, `presets/`, `assets/`, `wzor/`, `third_party/`, `docs/`
- `Raporty/` (w tym cała historia raportów GPU HUD; jedyna redukcja `-0.02` MiB to `Raporty/__pycache__`)
- `cache/` (`108.13` MiB — trwały cache map i orientacji hybrydowej)
- `runtime/` (`564.86` MiB — aktywne DLL i FFmpeg `ffmpeg.exe` / `ffprobe.exe`) i `libmpv-2.dll` (`114.18` MiB)
- Aktywny prototyp GPU HUD i jego izolowane buildy clang-mingw: `build/generic_d3d11_clang/` oraz `build/generic_gpu_hud_cross_vendor_clang/`
- Przenośny pakiet testowy AMD/Intel: `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` (`260.39` MiB)
- `.git/` (`83.07` MiB) i wszystkie bieżące zmiany niezacommitowane.

---

## 4. Top 15 pozostałych plików po czyszczeniu

1. `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip` — `260.39` MiB
2. `runtime/common/ffmpeg/ffmpeg.exe` — `213.56` MiB
3. `runtime/common/ffmpeg/ffprobe.exe` — `213.36` MiB
4. `scratch/toolchains/llvm-mingw.zip` — `182.00` MiB *(REVIEW)*
5. `libmpv-2.dll` — `114.18` MiB
6. `runtime/generic/bin/avcodec-63.dll` — `93.30` MiB
7. `.git/objects/pack/pack-d3adb9cc36f6a04c00580f94c24a3a7cd7cd9e57.pack` — `80.54` MiB
8. `scratch/toolchains/llvm/llvm-mingw-20261006-ucrt-x86_64/bin/libLLVM-23.dll` — `74.08` MiB *(REVIEW)*
9. `scratch/toolchains/llvm/llvm-mingw-20261006-ucrt-x86_64/bin/libclang-cpp.dll` — `47.34` MiB *(REVIEW)*
10. `TeleM_project.zip` — `43.18` MiB *(REVIEW)*
11. `mpv-dev.7z` — `28.89` MiB *(REVIEW)*
12. `runtime/generic/bin/avformat-63.dll` — `19.32` MiB
13. `scratch/toolchains/llvm/llvm-mingw-20261006-ucrt-x86_64/python/lib/python3.14/site-packages/lldb/native/_lldb.cpython-314-x86_64-linux-gnu.so` — `16.30` MiB *(REVIEW)*
14. `scratch/toolchains/llvm/llvm-mingw-20261006-ucrt-x86_64/bin/liblldb.dll` — `16.30` MiB *(REVIEW)*
15. `scratch/toolchains/libvpl.tar.gz` — `12.38` MiB *(REVIEW)*

---

## 5. Dodany mechanizm retencji (opt-in DRY-RUN)

Dodano lekki skrypt utrzymaniowy [`tools/cleanup_scratch_artifacts.py`](file:///C:/_DEV/SportCamHUD-generic/tools/cleanup_scratch_artifacts.py) oraz test jednostkowy [`tests/test_cleanup_scratch_dry_run.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_cleanup_scratch_dry_run.py):
- **Domyślnie ściśle `DRY-RUN`**: uruchomienie `python tools/cleanup_scratch_artifacts.py` niczego nie usuwa; rzeczywiste usunięcie wymaga jawnego `--apply`.
- **Nigdy nie uruchamia się automatycznie przy starcie aplikacji** (brak importów ani wywołań w `SportCamHUD.py` / `src/`).
- Zachowuje najnowsze `--keep-runs` (domyślnie `2`) uruchomień `dump/` i `userdata/cache/` w `scratch/` oraz pliki młodsze niż `--min-age-hours` (domyślnie `24h`).
- Bezwarunkowo chroni `scratch/toolchains`, `backup`, `dll_backup`, `nvidia_dll_rollback`, `baseline_dll` oraz wszystkie katalogi poza `scratch/` i automatycznymi cache Pythona (`__pycache__`, `.pytest_cache`).

---

## 6. Weryfikacja po czyszczeniu

1. **Kontrola sum SHA-256 plików chronionych (zgodność 7/7 z baseline sprzed czyszczenia):**
   - `AGENTS.md`: `15FEE3D709DAC7BB09CA6CFDE652764B16F93AB95AB6E6FE1B73414080B721F9` (`OK`)
   - `def_layout.json`: `462B3654B510293C33749F5F9EF4B832DEFFF67C94473D5B736FAD896F4D8651` (`OK`)
   - `runtime/generic/bin/telem_d3d11_generic.dll`: `12BFC1BE5ADF322A95D3FAB70DC419D2A15224B0623E4C0F482C563D9BFB3ECA` (`OK`)
   - `runtime/generic/ffmpeg_runtime_manifest.json`: `FA54164E174375BB7915B8626CBC87E9D228D07E1AF6FC46FE9DF1920A38ADDB` (`OK`)
   - `build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll`: `67D78154778D76642496E3BC3A85A29954842F318EACC15E28D06B87062B2C6A` (`OK`)
   - `build/generic_d3d11_clang/telem_d3d11_generic.dll`: `322457F63ECB0173124C760835BF8DE8CDB456CC5B7B21E1B58EED6BEFD7C25E` (`OK`)
   - `dist/SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`: `03B63CABCA6D7E40B0D7A114039CE91CFE294E377839BC4C6EEFEE3351EB27D7` (`OK`, `zipfile.testzip() -> None`, `401` wpisów)
2. **Kontrola ABI i sondy Direct2D 1.1 izolowanej testowej DLL (`build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll`):**
   - `tg_verify_libav_abi()` -> `0`, `tg_hud_is_supported()` -> `1`.
   - Importy `SportCamHUD`, `src.ffmpeg.generic_gpu_hud`, `src.ffmpeg.generic_d3d11`, `src.ffmpeg.generic_d3d11_exporter`, `src.gui.qt.main_window` -> kod wyjścia `0`.
3. **Kontrola narzędzi AMD/Intel (`-CheckOnly`):**
   - `validate_generic_gpu_hud_vendor.ps1 -Vendor AMD -Dll build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll -CheckOnly` -> kod wyjścia `2` (`NOT TESTED`, 0 adapterów AMD na hoście RTX 5070 Ti).
   - `validate_generic_gpu_hud_vendor.ps1 -Vendor Intel -Dll build/generic_gpu_hud_cross_vendor_clang/telem_d3d11_generic.dll -CheckOnly` -> kod wyjścia `2` (`NOT TESTED`, 0 adapterów Intel na hoście RTX 5070 Ti).
4. **Testy jednostkowe (po finalnym czyszczeniu):**
   - `python tools/cleanup_scratch_artifacts.py` (`DRY-RUN`) -> `[DRY-RUN] candidates=0 files=0 bytes=0 deleted_files=0 deleted_bytes=0` (kod `0`).
   - `pytest -q -p no:cacheprovider tests/test_cleanup_scratch_dry_run.py tests/test_generic_gpu_hud_d2d11_probe.py tests/test_generic_gpu_hud_prototype.py tests/test_generic_gpu_hud_build_safety.py` -> **`10 passed in 9.16s`** (kod `0`).
5. **Nieprzetestowane (poza zakresem zadania):**
   - Eksporty MP4 (na RTX, AMD, Intel) oraz pełny `pytest` całego repozytorium.
   - Sprzętowe kodowanie AMF (AMD) i QSV (Intel) (`NOT TESTED` na tym hoście).

---

## 7. Ryzyko regresji i rekomendacje

- **Ryzyko regresji:** Bardzo niskie — żaden plik śledzony przez Git, żaden plik z `src/`, `runtime/`, `cache/`, `Raporty/`, `dist/`, ani żaden aktywny artefakt GPU HUD nie został zmodyfikowany ani usunięty.
- **Opcjonalne dalsze odchudzanie (wyłącznie po decyzji użytkownika):** Przeniesienie lub usunięcie `scratch/toolchains/` (`935.88` MiB), `TeleM_project.zip` (`43.18` MiB) i `mpv-dev.7z` (`28.89` MiB) z pozycji `REVIEW` pozwoliłoby odzyskać jeszcze ok. `1.01` GiB, schodząc z rozmiarem roboczym repozytorium poniżej `1.5` GiB.
