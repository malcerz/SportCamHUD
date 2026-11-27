# RAPORT P10.55A — Ostateczne porządki na AMD

- **Data:** 2026-11-27
- **Stanowisko:** AMD Ryzen 7 7730U (GMCTecR7), AMD Radeon (TM) Graphics (`0x15e7`, `gfx90c`), Windows 11
- **Status końcowy:** **PASS**

## 1. Miejsce na dysku (`C:\`)

| Metryka | Wartość |
|---|---:|
| Wolne miejsce przed | **24,16 GB** (`25 937 903 616` B) |
| Wolne miejsce po | **37,23 GB** (`39 977 050 112` B) |
| **Faktycznie odzyskane miejsce (netto)** | **13,07 GB** (`14 039 146 496` B) |
| Końcowy rozmiar `C:\_DEV\SportCamHUD-generic` | **2,23 GB** (`2 392 033 423` B) |

*(Wartości netto uwzględniają utworzenie zweryfikowanego bundla Git ~85 MB w `%USERPROFILE%\Backups\SportCamHUD_P10_55A_20261127\`.)*

## 2. Katalogi i archiwa usunięte (zweryfikowane)

Wszystkie usunięte katalogi sprawdzono pod kątem braku punktów reparse (`Reparse=False`), braku unikatowych nieopublikowanych commitów, obecności raportów w centralnym repozytorium oraz braku unikatowych materiałów MP4/FIT/presetów.

1. `C:\_DEV\SportCamHUD` (~1,66 GB)
2. `C:\_DEV\SportCamHUD_Intel_P10_18` (~1,67 GB; puste `.git` bez commitów, `P10_17_INTEL_SYNC.patch` i raporty obecne w `SportCamHUD-raporty`)
3. `C:\_DEV\SportCamHUD_Intel_Staging` (~1,67 GB)
4. `C:\_DEV\SportCamHUD_P10_11_BACKUP` (~26,0 MB; `git_head.txt` = `04f1c776` w `main`)
5. `C:\_DEV\SportCamHUD_P10_13_BACKUP` (~0,8 MB; `04f1c776` w `main`)
6. `C:\_DEV\SportCamHUD_P10_14_BACKUP` (~0,4 MB; `04f1c776` w `main`)
7. `C:\_DEV\SportCamHUD_P10_15_BACKUP` (~0,3 MB; `04f1c776` w `main`)
8. `C:\_DEV\SportCamHUD_P10_16_BACKUP` (< 0,1 MB; `04f1c776` w `main`)
9. `C:\_DEV\SportCamHUD_P10_16A_BACKUP` (~0,1 MB)
10. `C:\_DEV\SportCamHUD-nvidia-av1-fix` (~354,7 MB; czysty Git, `HEAD` `b6e4b81` w `main` i na `origin`)
11. `C:\_DEV\SportCamHUD-p10-40-ci` (~1,93 GB; czysty Git, `HEAD` `0ae0c3e` w `main` i na `origin`)
12. `C:\_DEV\SportCamHUD-packages` (~730,7 MB; 3 historyczne paczki testowe RC2 AMF zastąpione przez GitHub Releases `runtime-p10-48` i `amd-native-1cfa47f0e26f`)
13. `C:\_DEV\gen_clean` (~477,1 MB)
14. `C:\_DEV\P10_8_AMD_Integration_20261120` (~22,3 MB; logi i testowy MP4 z P10.8)

Usunięte historyczne archiwa ZIP z `C:\_DEV\`:
- `SportCamHUD-Intel-transfer.zip` (102,63 MB)
- `SportCamHUD-intel.zip` (642,13 MB)
- `SportCamHUD_Intel_P10_18.zip` (645,48 MB)
- `SportCamHUD_Intel_Transfer.zip` (638,55 MB)

## 3. Katalogi pozostawione i uzasadnienie

- `C:\_DEV\SportCamHUD-generic` — jedyny aktywny katalog programu (`main` @ `0a7e9b5`, nie modyfikowano kodu).
- `C:\_DEV\SportCamHUD-raporty` — centralne repozytorium raportów (gałąź `reports`).
- `C:\_DEV\SportCamHUD-Android` — osobny projekt (nienaruszony).
- Pozostałe projekty w `C:\_DEV\` (w tym `SportCamEvaluator`, `Garmin`, `OceniaczNSS`, `SolBattery` itd.) — poza zakresem, nienaruszone.
- Backupy użytkownika w `%USERPROFILE%\Backups\` — nienaruszone.

## 4. Porządki wewnątrz `SportCamHUD-generic`

Usunięto odtwarzalne artefakty bez użycia `git clean -xfd`:
- `scratch/` (~2,80 GB, w tym `toolchains`, tymczasowe katalogi testowe i wyjściowe MP4),
- `dist/` (260,39 MB — `SportCamHUD_Generic_GPU_HUD_AMD_Intel_TEST.zip`),
- `build/` (16,80 MB),
- `debug/` (2,50 MB),
- `.pytest_cache/` oraz 13 katalogów `__pycache__` w kodzie repozytorium (z wyłączeniem `.git` i `python/`),
- tymczasowe pliki `.coverage` i `diag_out.txt`,
- kopie `*.dll.bak*` / `*.dll.before*` / `*.pyd.bak*` (14 plików) oraz `runtime/generic/bin/obj/`,
- 23 rozproszone pliki `RAPORT_*` i `NTFY_*` z katalogu głównego `SportCamHUD-generic` (po weryfikacji/przeniesieniu do `SportCamHUD-raporty`).

Zachowano: `.git` (historia + `stash@{0}`), `src/`, `runtime/` (aktywny runtime), `python/`, `def_layout.json`, `presets/`, `assets/`, `cache/`, `native/`, `include/`, `mpv-dev/`.

## 5. Lokalizacje zabezpieczonych unikatowych danych i raporty

- **Zweryfikowany Git bundle (`--all`):** `C:\Users\Malcerz\Backups\SportCamHUD_P10_55A_20261127\SportCamHUD-generic-all.bundle` (`git bundle verify` = OK, 20 refów).
- **Centralne raporty:** `C:\_DEV\SportCamHUD-raporty\Raporty\` — przeniesiono brakujące raporty (`P10_35_NTFY_CONFIRMATION.txt`, `P10_36_NTFY_CONFIRMATION.txt`, `RAPORT_GENERIC_P10_35_TEST_SUITE_AND_MAP_CACHE_FIX.md`, `RAPORT_GENERIC_P10_36_MAP_CACHE_AND_FINAL_TESTS.md`, `NVIDIA_CUT_HUD_FRAME_COUNT_FIX\batch_summary.txt`), a różniący się `RAPORT_INTEL_HEVC_SLICE_QP_20261017.md` zapisano bez nadpisywania jako `RAPORT_INTEL_HEVC_SLICE_QP_20261017_generic_local.md`.
- **Synchronizacja z GitHub (`reports`):** wykonano fast-forward z `origin/reports` (`7f82ad7..cc4e1df`), a następnie commit `7da77f4` i push na `origin reports` bez force push.
- **Stan automatycznego synchronizatora:** **nie działa / nieskonfigurowany** — brak zadania w Harmonogramie Zadań Windows (`Get-ScheduledTask`), brak skryptu w folderze Autostart oraz brak działającego procesu synchronizacji. Zgodnie z poleceniem nie utworzono trwałego zadania Harmonogramu.

## 6. Kontrola po sprzątaniu

| Kontrola | Wynik | Szczegóły |
|---|---|---|
| Integralność repozytorium Generic (`git fsck`) | **PASS** | 0 błędów |
| Provisioning (`common,amd,generic,app --check`) | **PASS** | `provision: OK` (15/15 plików OK) |
| SHA-256 parsera GPMF (`telem_gpmf_native.pyd`) | **PASS** | `178AD2DE77AFA72A065BAC0B41E9D1DEE48080CE8B216B91E33F34A433101F98` |
| SHA-256 DLL AMD (`telem_amd_native.dll`) | **PASS** | `87ECEC8505A11ACC02C4A4B680919C1BDF5FCB337A109B4C37B1262669625EBD` (zgodne z release `amd-native-1cfa47f0e26f`) |
| Dostępność GitHub Releases | **PASS** | Potwierdzone przez GitHub API (`runtime-p10-48`, `amd-native-1cfa47f0e26f`, `gpmf-native-238384f`, `nvidia-native-av1-ac15fed`, `nvidia-native-pascal-9ae958ea`) |
| Zwykły launcher (`Start_SportCamHUD.cmd`) | **PARTIAL** | Uruchamia `python.exe` z `SportCamHUD.py`, jednak w sesji bezinteraktywnej agenta wykrycie uchwytu głównego okna GUI przekroczyło timeout 15 s (`GUI_TIMEOUT`) |
| Kanoniczny eksport Generic AMD 120 klatek (`tools/generic_d3d11_real_export.py`) | **PASS** | Klip `F:\GoPro\2026-11-17\GX010449.MP4`, `--encoder generic`, `--frames 120`, `--preview on --capture-preview --grab-gui-at 60`: `HARNESS_RC=0`, `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `fallback_reason=none`, `load_s=3.36` |
| Struktura wyjścia i LIVE MUX (`ffprobe`) | **PASS** | `export.mp4`: `hevc` 3840x2160 (`nb_frames=120`) + `aac` (`nb_frames=187`), brak wydzielonego pliku audio |
| Zamknięcie aplikacji i porządek po teście | **PASS** | `GUI closeEvent complete`, `HUD TEMP cleaned up`, tymczasowy katalog testowy usunięty, 0 pozostałych procesów |
