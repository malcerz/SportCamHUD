# Snapshot Intel QSV — P10.20 STABLE

Ta gałąź (`snapshot/intel-qsv-p10-20-stable`) zawiera źródła zwalidowanej wersji Intel
SportCamHUD z komputera Surface Laptop 5 (i7-1265U, Intel Iris Xe, `hevc_qsv`).
To osobny snapshot. **Nie jest scalany z `main`** ani z gałęziami AMD/NVIDIA.

## Pochodzenie

| Pozycja | Wartość |
|---|---|
| Commit bazowy | `e8d1fe5` (z historii `main`; zapisany w `build_meta.json` paczki Intel: `{"commit": "e8d1fe5", "worktree": "dirty_p9_5"}`) |
| Źródło plików | `C:\_DEV\SportCamHUD_Intel_P10_20_STABLE` (kopia zwalidowana w P10.19 i P10.20) |
| Zmiany Intel względem bazy | niezacommitowane zmiany P9.5 obecne w paczce + `P10_6_INTEL_AUTO_RECTS.patch` + `P10_17_INTEL_SYNC.patch` |
| Integralność | pliki zgodne z `STABLE_MANIFEST_SHA256.json` (6516/6516) w dniu publikacji |

Gałąź startuje od `e8d1fe5`, więc `git diff e8d1fe5..snapshot/intel-qsv-p10-20-stable`
pokazuje dokładnie różnice wersji Intel. Commity z `main` nowsze niż `e8d1fe5` (AMD/NVIDIA)
nie są tu wliczone i pozostają nietknięte na `main`.

## Co zawiera snapshot

- Źródła Pythona aplikacji (`SportCamHUD.py`, `TeleMGP.py`, `telemetry_*.py`, `src/**/*.py`), presety, `def_layout.json`, `pyproject.toml`, skrypty startowe `.cmd`, `README.md`, `START_HERE.txt`, `THIRD_PARTY_NOTICES.txt`, `build_meta.json`.
- `tools/apply_intel_sync.py`, `tools/rollback_intel_sync.py`, `tools/verify_intel_sync.py`: nałożenie, wycofanie i weryfikacja synchronizacji P10.17.
- `docs/intel_p10_20_stable/`: patche P10.6 i P10.17, manifesty (`STABLE_MANIFEST_SHA256.json`, `portable_manifest.json`), `WERSJA_STABILNA_P10_20.txt`, raporty walidacji P10.18–P10.20.
- Pliki obecne w `e8d1fe5`, ale nieobecne w paczce przenośnej (testy, źródła natywne, dokumentacja), **zostają bez zmian**. Snapshot niczego nie usuwa.

## Czego celowo nie ma

- Runtime Pythona (`python/`), `runtime/` (FFmpeg, DLL natywne), `libmpv-2.dll`, wszystkie binaria.
- Grafiki `*.png` (repozytorium wyklucza je w `.gitignore`; ikony SVG są obecne).
- Cache, `__pycache__`, katalogi testowe, materiały MP4/FIT/GPX, logi, profile i konfiguracje użytkownika, klucze API.

Aby uruchomić tę wersję, potrzebna jest paczka przenośna z runtime. Pliki źródłowe z tej gałęzi
nakłada się na paczkę zgodną z `portable_manifest.json`.

## Walidacja (skrót)

- P10.19: Generic D3D11 / `hevc_qsv`, 1000/1000 klatek, Main10 HLG, VBR 40/50 Mb/s, AAC LIVE MUX, 33 FPS (Pipeline), bez CPU fallback.
- P10.20: zwykłe GUI (wczytanie, podgląd, kolejka, Start/Stop, zamknięcie) i 120 klatek przez kolejkę. PASS.
- P10.21: GUI i harness w identycznych warunkach 33,3 / 34,1 FPS, bajtowo identyczny MP4.
