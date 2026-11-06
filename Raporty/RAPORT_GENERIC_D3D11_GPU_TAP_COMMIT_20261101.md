# Generic D3D11 GPU Preview Tap — zabezpieczenie zweryfikowanej wersji (commit)

Data: 2026-11-01. Gałąź `feature/generic-d3d11-p2f-workers`, baza `a108a75`. Bez nowych worktree; żadne wcześniejsze zmiany nie zostały usunięte ani cofnięte.

## Podział zmian

**Commit 1 — źródła, narzędzia, testy, raporty (tap + NVML):**
`src/native/generic/d3d11_generic/telem_d3d11_generic.{cpp,h}`, `src/ffmpeg/generic_d3d11.py`, `generic_d3d11_exporter.py`, `generic_preview.py` (nowy), `streaming.py`, `src/gui/qt/_mixins/render_mixin.py`, `src/gui/qt/tabs/render_tab.py`, `src/render_progress.py`, `src/monitoring/{__init__,nvml_monitor}.py`, `tests/test_generic_preview_tap.py`, `tests/test_generic_nvml_monitor.py`, `tools/generic_d3d11_real_export.py`, `tools/build_generic_d3d11_clang.py`, skrypty i raporty `Raporty/*20261101*` dotyczące tapa/NVML/benchmarku.
Hunki w plikach współdzielonych (`render_tab.py`, `render_mixin.py`, `streaming.py`, `render_progress.py`, harness) przejrzano jeden po drugim: wyłącznie podgląd Generic i monitor NVML; nic z Native/AMD/Intel.

**Commit 2 — binaria:** `runtime/generic/bin/telem_d3d11_generic.dll` (build clang) oraz `telem_d3d11_generic.dll.prev` (poprzedni MSVC, blob `56fea634…` = wersja z `a108a75`).

**Poza commitem (niezwiązane lub niejednoznaczne):** `src/ffmpeg/nvidia_native_exporter.py` (łatka zakresu licznika dla NVIDIA Native — inny backend), `Raporty/RAPORT_NVIDIA_D3D11_SPEEDOMETER_PARITY.md` (skrócony raport NVIDIA), `Raporty/RAPORT_GENERIC_D3D11_RTX5070TI_FINAL.md` (opisuje wcześniejszą ścieżkę „tap z muxera FFmpeg” jako zero-kopiowania i brak kompilatora — sprzeczne z późniejszymi ustaleniami), `Raporty/RAPORT_GENERIC_RTX5070TI_PERFORMANCE_PREVIEW_POWER.md`, `Raporty/RTX5070TI_DIAG_300/` (dane wcześniejszego etapu), `build/` (artefakty kompilacji, nie śledzone).

## Weryfikacja

- **DLL = źródła:** ponowny build `tools/build_generic_d3d11_clang.py` z bieżących `.cpp/.h` daje bibliotekę różniącą się od zainstalowanej 6 bajtami (znaczniki czasu PE i katalogu eksportów); sekcje `.text/.rdata/.data/.pdata/.xdata/.idata` identyczne. Źródła są starsze od zainstalowanej DLL. Skrót zainstalowanej: `6eae9ab13e5ab6742fe360ace97734dbc51be92b39ac6b3ad8dacd60a51725c5`.
- **Rollback:** `.prev` ma ten sam blob co `a108a75:runtime/generic/bin/telem_d3d11_generic.dll`; przywrócenie: `copy telem_d3d11_generic.dll.prev telem_d3d11_generic.dll` albo `git checkout a108a75 -- runtime/generic/bin/telem_d3d11_generic.dll`; test bez nadpisywania: `TELEM_GENERIC_DLL_OVERRIDE`.
- **Sztywne ścieżki:** usunięto `K:/…` z `generic_preview_tap_bench_20261101.py` (`--video/--fit`), `generic_results_20261101.py` (`TELEM_BENCH_ROOT`), `generic_benchmark*.ps1` (`TELEM_BENCH_ROOT/VIDEO/FIT`). Pozostałe nowe pliki bez ścieżek maszynowych; `tools/build_generic_d3d11_clang.py` szuka `clang++/gendef/dlltool` w PATH. Dodano pusty `src/monitoring/__init__.py` (pakiet zgodny z resztą `src`). Nie zmieniano: `tools/generic_d3d11_invalid_input.py` (zawiera ścieżki `D:\`/`F:\` z wcześniejszych etapów), `tools/build_generic_d3d11.py` (MSVC).
- Testy przed commitem: patrz wynik w komunikacie końcowym.

## Ryzyka

- `render_tab.py` uruchamia `NvmlPowerMonitor` dla każdego backendu (aktywny tylko, gdy znaleziono jednoznaczne GPU NVIDIA); wpływ na Native/AMD/Intel nie był testowany (NOT TESTED).
- Binarna DLL pochodzi z clanga; MSVC niedostępny na tej maszynie.
