# SportCamHUD — P10.59L4a: domknięcie integracji runtime GPL (`libmpv` + `FFmpeg` + `SC_H`)

- **Data:** 2026-12-12
- **Commit bazowy:** `b123b4e8d718b924d19f09e254c9f9641502f364`
- **Końcowe lokalne commity na `main` (niewypchnięte na GitHub, 10 commitów przed `origin/main` `248dee8de090065091b5cf8d92ae19bc2bf95b7b`):**
  - `f085365` — `P10.59L3a: add INTERNAL TEST ONLY packaging gate and fix SFX Lean icon fixture` *(obejmuje także piny L4 w `tools/build_portable_release.py`)*
  - `76d89da` — `P10.59L4/L4a: integrate in-house GPL libmpv-2.dll, pins, provisioning, and compliance audit`
  - `347ac1e` (`347ac1e7744ba9c17d8f3bc4e855ac1a79d87ef5`) — `P10.59L4a: resolve telemetry_parser license fixtures cleanly on fresh checkouts`
- **Stanowisko testowe:** Windows 11 x64, AMD Radeon (TM) Graphics (`0x1002:0x15e7`)
- **Status końcowy:** `PASS` (na stanowisku AMD; walidacja sprzętowa NVIDIA RTX 5070 Ti, Intel Iris Xe oraz Quadro P400 + Intel UHD 730: `NOT TESTED` — brak fizycznych GPU na tym stanowisku)

---

## 1. Zabezpieczenie zmian i stan Git

- Wykonano `git fetch origin`; lokalny `main` pozostawiono wyłącznie lokalnie (bez `git push`), bez użycia `git reset --hard`, `git clean` ani cofania zmian GPL.
- Zabezpieczono niezależną kopię zapasową przed modyfikacjami: `<EXTERNAL_BACKUP_DIR>` (pełny `SportCamHUD-all-refs.bundle`, przyrostowy `SportCamHUD-origin-to-b123b4e.bundle`, `worktree.patch`, zmodyfikowane pliki L3a/L4, `def_layout.json`, `presets/`, `APPDATA`/`LOCALAPPDATA` bez cache) oraz lokalna gałąź zapasowa `backup/p10-59l4a-head` (`347ac1e`).
- Zachowano `APP_VERSION` (`1.18.0`), `def_layout.json`, presety oraz dane użytkownika. Nie przebudowywano FFmpeg, `libmpv-2.dll` ani żadnej z siedmiu bibliotek `SC_H`.

---

## 2. Zgodność pinów `libmpv`, FFmpeg L3 i siedmiu bibliotek `SC_H`

### A. Artefakty `libmpv` L4 (zweryfikowane pełnym SHA-256 i API `2.5`)

| Artefakt | Ścieżka | Rozmiar [B] | SHA-256 |
|---|---|---:|---|
| Wdrożony `libmpv-2.dll` | `<REPO_ROOT>\libmpv-2.dll` | 64 693 248 | `1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2` |
| Runtime ZIP (build L4) | `<EXTERNAL_DIST_DIR>\libmpv-gpl-win64-runtime.zip` | 20 931 871 | `af2560d4ec90a26755d026c2189f169f6b627ac739bcd8a935d8f729996f59fc` |
| Provisioning ZIP (`runtime-p10-59l4`) | `sportcamhud-runtime-app-win-x64.zip` | 20 362 582 | `bcc2b7b7a5c9be93c0ce0cc695d35345297e04ad4669a5bc9cc091dbbbf0931f` |
| Corresponding Source ZIP | `<EXTERNAL_DIST_DIR>\libmpv-gpl-win64-corresponding-source.zip` | 673 496 014 | `8cd2866c073ca955570520e26b5541866f8aa3b58a250321becd7a96fc9facaa` |

### B. Zaktualizowane mechanizmy provisioningu, pakowania i izolacji

- `tools/provision_runtime.py`: zaktualizowano `PINNED_EXTRA` dla `libmpv-2.dll` (`64 693 248 B`, `1323a467...`, tag `runtime-p10-59l4`), usunięto odwołanie do `runtime-p10-48/sportcamhud-runtime-app-win-x64.zip` (który zawierał stare `libmpv-2.dll` Shinchiro i wycofaną ikonę roweru).
- `download_mpv.py`: usunięto pobieranie z `shinchiro/mpv-winbuild-cmake/releases/latest` i tworzenie `mpv-2.dll`; skrypt deleguje wyłącznie do `tools/provision_runtime.py --vendors app`.
- `tools/make_runtime_release.py`: poprawiono warunek formatu jednowplikowego tak, aby dotyczył wyłącznie `vendor == "nvidia"`, dzięki czemu `sportcamhud-runtime-app-win-x64.zip` używa standardowego schematu `sportcamhud_runtime_package_v1`.
- `tools/build_portable_release.py` (używany także przez `tools/build_msix_release.py`): przypięto `EXPECTED_SHA256["libmpv-2.dll"] = "1323a467..."`, dodano stary hash Shinchiro (`7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1`) do `FORBIDDEN_SHA256`, zaktualizowano opis `NOTICES` oraz zaktualizowano treść `internal_test_notice`.
- `tools/runtime_dist_check.py`: rozszerzono `verify_dist()` o weryfikację `PINNED_EXTRA` (`libmpv-2.dll`) oraz sprawdzanie `FORBIDDEN_SHA256` dla binariów w katalogu głównym (nie tylko w `runtime/`).
- `tools/build_sfx_exe.py`: zachowano tryb `INTERNAL TEST ONLY` (`--allow-internal-test` wymagany dla pakietów z `internal_test_only=true`; bez flagi `rc=1`) oraz kontrolę `verify_zip_licenses` + `verify_release_assets`.
- `docs/CORRESPONDING_SOURCE.md`, `docs/GENERIC_D3D11_BUILD.md`, `packaging/microsoft_store/LICENSING_AND_COMPLIANCE_AUDIT.md`: zaktualizowano status `libmpv-2.dll` oraz FFmpeg L3.

### C. Zachowane binaria FFmpeg L3 i siedem bibliotek `SC_H` (bez przebudowy)

| Kategoria | Plik | Rozmiar [B] | SHA-256 |
|---|---|---:|---|
| FFmpeg CLI L3 | `runtime/common/ffmpeg/ffmpeg.exe` | 47 075 840 | `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` |
| FFprobe CLI L3 | `runtime/common/ffmpeg/ffprobe.exe` | 46 894 592 | `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` |
| FFmpeg Shared Modern L3 | `runtime/generic/bin/avcodec-63.dll` | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` |
| FFmpeg Shared Pascal | `runtime/generic/bin_pascal/avcodec-63.dll` | 30 998 528 | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` |
| AMD Native (`SC_H`) | `runtime/amd/bin/sc_h_amd_native.dll` | 323 584 | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` |
| GPMF Native (`SC_H`) | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | 685 568 | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` |
| Track-Up Rotate (`SC_H`) | `runtime/generic/bin/sc_h_trackup_rotate.dll` | 15 872 | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` |
| NVIDIA Modern (`SC_H`) | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | 4 033 478 | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` |
| NVIDIA Pascal (`SC_H`) | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | 1 780 736 | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` |
| Intel Native (`SC_H`) | `runtime/intel/bin/sc_h_intel_native.dll` | 283 136 | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` |
| Generic D3D11 (`SC_H`) | `runtime/generic/bin/sc_h_d3d11_generic.dll` | 116 736 | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` |

---

## 3. Wyniki ścisłego audytu GPL i wykaz plików do wydania publicznego

### A. Wynik ścisłej bramki (`create_corresponding_source_archives.py` bez `--audit-only`, commit `347ac1e`)

- `ready_for_gpl_binary_release`: **`true`** (`blocked_binaries: []`, `blocked_assets: []`, `rc=0`).
- `LICENSE`: GPL-3.0-or-later (`674` linie, niemodyfikowany tekst FSF) + `pyproject.toml` (`GPL-3.0-or-later`).
- `THIRD_PARTY_NOTICES.txt` oraz `licenses/`: kompletne teksty GPL-3.0, GPL-2.0, LGPL-3.0, LGPL-2.1, FFmpeg, x264, x265, dav1d, zimg, OpenCL, AMF, nv-codec-headers, libvpl, zlib, stb, siphash24, MSVC_REDIST, Qt_PySide6, telemetry_parser, gpmf-parser, ffmpeg-headers.
- **Weryfikacja zawartości archiwów źródłowych:**
  - `libmpv-gpl-win64-corresponding-source.zip` (`8cd2866c...`): **31/31** przypiętych archiwów z `tools/libmpv_gpl_sources.lock.json` zweryfikowanych pod kątem rozmiaru i SHA-256 wewnątrz ZIP + `tools/build_libmpv_gpl.py`, `licenses/mpv-GPL.txt`, `licenses/GPL-3.0.txt`, `BUILDINFO.json`, `REBUILD.txt`.
  - `SportCamHUD-P10.59L3-ffmpeg-sources.zip` (`b5f8a764...`): **31/31** przypiętych archiwów z `tools/ffmpeg_gpl_candidate_sources.lock.json` + `tools/generic_ffmpeg_nvenc13_pins.json` zweryfikowanych SHA-256 wewnątrz ZIP (pokrywa FFmpeg CLI, Shared Modern oraz Pascal).
  - 7 bibliotek `SC_H`: `COMPLETE_IN_REPO` + wygenerowane `native_snapshots/*.zip` dla 6 snapshotów historycznych (7. zgodny z bieżącym repozytorium).
  - Źródła aplikacji (`347ac1e`): `SportCamHUD-1.18.0-347ac1e-source.zip` (`5864` plików, `95 969 114 B`, SHA-256 `a0a29c1db704c1c208f99682cb7d5ea4e8e65cca32629ce8fdd7c5213da8f7f0`).
  - Komponenty LGPL (PySide6/Qt 6, `opencv_videoio_ffmpeg500_64.dll` FFmpeg n7.1, `telemetry_parser`, `gpmf-parser`): dynamiczne linkowanie/rozszerzenia z pełnymi notami, licencjami i przypiętymi rewizjami/URL w `THIRD_PARTY_NOTICES.txt` i `SOURCE_PROVENANCE_MANIFEST.json`.
  - Brak `third_party/Digital-7 Mono PL.ttf` oraz brak starej ikony roweru (`5df0fc1f...`); obecna kanoniczna ikona Lean `wzor/rower_ico.png` (`106ef883...`).

### B. Kompletny wykaz plików towarzyszących publicznemu wydaniu (`1.19.0`)

1. Pakiety binarne: `SportCamHUD-<ver>-win64-portable.zip` + `.sha256`, `SportCamHUD-<ver>-win64.exe` + `.sha256` (w środku zawarte `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `docs/CORRESPONDING_SOURCE.md`, `licenses/*`, `python/LICENSE.txt`, `third_party/*`).
2. Archiwum źródeł aplikacji i snapshoty `SC_H`: `SportCamHUD-<ver>-<commit>-source.zip` + `native_snapshots/*.zip` + `corresponding_source_report.json`.
3. Corresponding Source FFmpeg (CLI, Modern, Pascal): `SportCamHUD-P10.59L3-ffmpeg-sources.zip` (`b5f8a764...`) + `ffmpeg-n9.0.1-gpl-source-manifest.json` + `bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json`.
4. Corresponding Source `libmpv`: `libmpv-gpl-win64-corresponding-source.zip` (`8cd2866c...`, towarzyszy również `libmpv-gpl-win64-runtime.zip`).
5. Pakiety `runtime-release` (dla provisioningu checkoutów): zaktualizowane archiwa `runtime-p10-59l3` (`common-ffmpeg`, `generic-ffmpeg-nvenc131`), `runtime-p10-59l4` (`sportcamhud-runtime-app-win-x64.zip`), `runtime-p10-48` (`common-telemetry`, `pascal`), oraz 7 archiwów `sc-h-*` + `runtime_release.json`.

### C. Rozdział stanu nowego kandydata od wydań historycznych

- **Nowy kandydat (`347ac1e` / przyszłe `1.19.0`):** `ready_for_gpl_binary_release = true` po stronie kodu, manifestów i archiwów źródeł.
- **Historyczne wydania (`1.18.0` i wcześniejsze, tag `runtime-p10-48`, historyczne commity/tagi Git):** nadal zawierają w opublikowanej historii prywatny font `Digital-7 Mono PL.ttf`, wycofaną ikonę roweru oraz stare binaria `gyan.dev` / `shinchiro`. Nie usuwano wcześniejszych wydań i nie przepisywano historii Git.

---

## 4. Wyniki testów (po ostatnim commicie `347ac1e`)

- **Provisioning (`tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check`):** `provision: OK`, `rc=0`.
- **Kontrola PE, ABI i izolacji (`tools/runtime_dist_check.py <REPO_ROOT> --dev-tree --load-intel`):** `runtime_dist_check: OK`, `manifest_files_checked: 27`, `native_imports_checked: 32`, `intel_load: {loaded: true, missing_exports: []}`, `problems: []`, `rc=0`.
- **API `libmpv-2.dll`:** `mpv_client_api_version() == 2.5`, `rc=0`.
- **Ukierunkowany `pytest` (13 plików: provisioning, izolacja, PE/ABI, licencje, opcje/hwdec libmpv, SFX, MSIX):** **`150 passed, 1 skipped in 50.40s`**, `rc=0` (`SKIPPED [1]`: `test_single_pass_gpmf_and_dll_isolation.py::test_canonical_export_60_frames_intel_qsv` — brak fizycznego GPU Intel QSV na stanowisku AMD).
  - Poprawiono nieaktualny fixture `tests/test_sfx_build_reproducibility.py::test_build_sfx_exe_synthetic_roundtrip_and_tamper_rejection` (dodano wymaganą ikonę Lean `wzor/rower_ico.png` bez osłabiania kontroli integralności/tamper) oraz dodano test `test_build_sfx_exe_rejects_internal_test_without_flag` potwierdzający odrzucenie pakietu `INTERNAL TEST ONLY` (`rc=1`) bez `--allow-internal-test`.
- **Uruchomienie GUI i rzeczywisty podgląd HLG (`--test-first-preview` na `<HLG_TEST_CLIP>` + FIT, izolowany profil):** `PASS`, `QApplication returned rc=0`, `MPV zinicjalizowany pomyślnie (GPU: AMD, hwdec=d3d11va,dxva2,auto)`, `interop=d3d11va, vo=gpu-next, gpu_ctx=d3d11, fmt=d3d11`, `first_visible_s: 15.35s`, wygenerowano `0_mpv_video.png` + `0_hud_overlay.png` + `0_visible_preview.png`.
- **Świeży checkout i aktualizacja istniejącego checkoutu z paczki walidacyjnej L4 (`Apply_P10_59L4_Validation.ps1`):**
  - `-CloneFresh` (z wbudowanym `runtime-release`): `provision: OK`, `runtime_dist_check: OK`, `rc=0`, a następnie `pytest` wewnątrz świeżego checkoutu (7 plików: provisioning, piny FFmpeg, licencje, SFX, Pascal portable, opcje/hwdec MPV): **`48 passed in 27.68s`**, `rc=0`.
  - Aktualizacja istniejącego checkoutu (`origin/main` `248dee8d` ze starymi placeholderami `libmpv-2.dll` i `ffmpeg.exe`): `HEAD=347ac1e`, `provision: OK`, `runtime_dist_check: OK` (`problems: []`, `intel_load.loaded: true`), `rc=0`.
- **Procesy potomne:** brak wiszących procesów (`ffmpeg`, `ffprobe`, `SportCamHUD`).
- **`NOT TESTED` (brak fizycznego sprzętu na stanowisku AMD):** rzeczywisty podgląd HLG/NVDEC oraz eksport na NVIDIA RTX 5070 Ti, Quadro P400 (`bin_pascal` + CLI NVENC 13.0) oraz Intel Iris Xe / UHD 730 (oneVPL/QSV).

---

## 5. Nowa paczka walidacyjna cross-GPU L4 i pakiet dla DELLUCK

Zastąpiono wcześniejszą paczkę L3 (`SportCamHUD-P10.59L3-cross-gpu-validation.zip` zarchiwizowano w backupie) nową paczką L4 zawierającą kod z `347ac1e` (bundle + 10 patchy), FFmpeg L3, nowy `libmpv-2.dll` L4, aktualne manifesty/lockfile, `runtime-release/` offline mirror, `Apply_P10_59L4_Validation.ps1`, `README_VALIDATION.md` i `SHA256SUMS.txt`.

- **Lokalizacja na udostępnionym katalogu AMD (`<SHARED_AMD_DIR>`, widocznym jako `<SHARED_NET_DRIVE>` na komputerach domowych):**
  - Rozpakowana paczka: `<SHARED_AMD_DIR>\SportCamHUD-P10.59L4-cross-gpu-validation\` (na innych stanowiskach: `<SHARED_NET_DRIVE>\SportCamHUD-P10.59L4-cross-gpu-validation\`)
  - Archiwum ZIP: `<SHARED_AMD_DIR>\SportCamHUD-P10.59L4-cross-gpu-validation.zip` (na innych stanowiskach: `<SHARED_NET_DRIVE>\SportCamHUD-P10.59L4-cross-gpu-validation.zip`)
- **Samodzielny pakiet do prywatnego transferu na DELLUCK (brak dostępu do `<SHARED_NET_DRIVE>`):**
  - `<SHARED_AMD_DIR>\SportCamHUD-P10.59L4-delluck-standalone.zip` (kopia także: `<EXTERNAL_WORK_DIR>\SportCamHUD-P10.59L4-delluck-standalone.zip`) — zawiera kompletny `runtime-release/` (w tym `bin_pascal`, `sc_h_nvenc_p400.dll`, `sc_h_intel_native.dll`, `sc_h_d3d11_generic.dll`, FFmpeg L3, `libmpv` L4) oraz git bundle i działa 100% offline.
- **Rozmiar i SHA-256 obu archiwów ZIP:**
  - Rozmiar: **`242 283 678 B`** (~231 MiB)
  - SHA-256: **`6043765e55c033db5aaab2626792cd6fc61a2f357ccaf0a54bd5a3e47061bec1`**

---

## 6. Pozostałe blokery przed publicznym wydaniem `1.19.0`

1. **Walidacja sprzętowa cross-GPU na fizycznych stanowiskach** (bez rekompilacji FFmpeg/`libmpv`/`SC_H`):
   - **RTX 5070 Ti (R610+):** GUI + HLG NVDEC, Generic D3D11, NVIDIA Native Modern (`hevc_nvenc`/`av1_nvenc`), CLI CUDA (`overlay_cuda`/`scale_cuda`).
   - **Surface Iris Xe:** GUI + HLG D3D11VA, QSV `pytest`, Generic D3D11, Intel Native/QSV.
   - **DELLUCK (Quadro P400 R570–R580 + Intel UHD 730):** `bin_pascal` + `sc_h_nvenc_p400.dll` + CLI `ffmpeg.exe` (NVENC 13.0 bez błędu wersji sterownika), następnie UHD 730 Intel Native/QSV.
2. **Publikacja wydania i archiwów towarzyszących na GitHub Releases** (po zakończeniu walidacji cross-GPU): wypchnięcie `main`, budowa finalnego Portable ZIP + SFX EXE `1.19.0`, upload `runtime-p10-59l3` / `runtime-p10-59l4` oraz załączenie archiwów Corresponding Source (`SportCamHUD-1.19.0-source.zip`, `SportCamHUD-P10.59L3-ffmpeg-sources.zip`, `libmpv-gpl-win64-corresponding-source.zip`, `native_snapshots/*.zip`).
3. **Osobne zadania poza zakresem L4a (nienaprawiane tutaj):** błąd kolejki CPU po `QUEUE RESTORE` w `src/prepared_native_hud.py:37` oraz natywna obsługa Lean na NVIDIA.
