# SportCamHUD — P10.59L8: końcowa integracja i Release Candidate `1.19.0`

- **Data:** 2026-12-13
- **Stanowisko:** AMD (`AMD Radeon (TM) Graphics`, sterownik `31.0.21925.1001`, gfx90c; brak fizycznego GPU NVIDIA / Intel na hoście)
- **Środowisko Python:** Python `3.14.7` x64 (`pytest 9.1.1`)
- **Katalog aktywnego rozwoju:** `<REPO_ROOT>`
- **Commit bazowy L7c po integracji:** `fec588943b9e08af52eeadce3ddfe0698fe049e8`
- **Końcowy lokalny commit `1.19.0` RC:** **`bc048009020e62a51aaae4375647d46256c4aeb1`** *(niewypchnięty; `14` commitów przed `origin/main` `248dee8de090065091b5cf8d92ae19bc2bf95b7b`)*
- **`APP_VERSION`:** `1.19.0`
- **Katalog wydaniowy (Z:):** `<SHARED_DEV>\SportCamHUD-1.19.0-RC` (`<RELEASE_CANDIDATE_DIR>`)
- **Rekomendacja publikacji publicznej:** **`NO-GO` do czasu domknięcia 3 brakujących raportów L7b (RTX kolejka CPU/konfiguracja, Surface kolejka CPU/konfiguracja, DELLUCK poprawiony test QP Pascala) oraz publikacji archiwów Corresponding Source / pakietów runtime.** *(Kandydat lokalny `1.19.0` RC na stanowisku AMD i w testach pakowania/AutoUpdate: **PASS**).*

---

## 1. Integracja L7c i zabezpieczenie danych użytkownika

1. Wykonano `git fetch origin` (`origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`, `origin/reports` zaktualizowane do `ddcf579f5a6392bf97bc5d58fa89960cbb8be08f`).
2. Utworzono niezależną kopię zapasową poza repozytorium w `<BACKUP_DIR>` (kopia `def_layout.json`, `%LOCALAPPDATA%\SportCamHUD`, `working_tree.diff`, `git_status_porcelain.txt`) z potwierdzoną zgodnością SHA-256 `CD7F8490986FAB901F4AE2AEF10F5FD40EED571AA0353A151DE89D0ACBF2D435`.
3. Zweryfikowano paczkę transferową `<TRANSFER_DIR>`:
   - `SportCamHUD-6142f700-to-fec58894.bundle`: SHA-256 `0d104d9d5461e8abc2653b047cb8b91d14fbf89cd42f17ab90b4d7abba377247` (**MATCH**), `git bundle verify` **OK**.
   - `P10.59L7c_incremental_code_only.zip`: SHA-256 `a220838fcaa2b04c86c573b6a2922959be019c32ba822a5646bbc364c988d382` (**MATCH**).
4. Wykonano czysty fast-forward lokalnego `main` z `6142f7005e054464775b93e25e0976ee608eb8bb` do **`fec588943b9e08af52eeadce3ddfe0698fe049e8`** (`git pull --ff-only`, 4 pliki z L7c), bez cofania do `origin/main`, bez `git reset --hard` i bez `git clean`.
5. Po zakończeniu wszystkich testów potwierdzono nienaruszalność `def_layout.json` (`SHA-256` identyczny z kopią zapasową).

---

## 2. Obowiązkowy smoke AMD (`60` klatek)

Użyto kanonicznego harnessu `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` w izolowanych katalogach `%TEMP%\p10_59l8_amd_smoke\*`, na kanonicznej parze HLG (`<CANONICAL_HLG_VIDEO>` + `<CANONICAL_HLG_FIT>`, `3840x2160` HEVC Main10 HLG, obrót `-180°`), `60` klatek, HEVC, aktywny pełny HUD (`def_layout.json`), podgląd GPU (`--preview on --capture-preview`), VBR `40M`, `LIVE MUX`.

| Scenariusz | `actual_backend` / `actual_encoder` / adapter | `fallback_reason` | Rozdzielczość, profil, kolory, obrót | Bitrate (`ffprobe`) & dynamiczne QP | Podgląd GPU | `LIVE MUX`, PTS/DTS, dekodowanie, procesy |
|---|---|---|---|---|---|---|
| **AMD Native (`amd`)** | `amd` / `amd` (`AMD Radeon (TM) Graphics` AMF) | `none` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc / arib-std-b67 / bt2020 / pc`, fizyczny obrót `180°` (`side_data=None`) | Wideo `55,415 Mb/s` (kontener `55,590 Mb/s`); AMF QP: śr. `23,77` (`min=13`, `max=28`, `60` próbek) | `1` klatka (`2 073 600 B`), `first_after_request_s=5,502 s` | `94` pkt AAC `100%` SHA-256 zgodne z oryginałem, `0` plików pośrednich audio; `dts_strict=True`, `pts_unique=True`; `ffmpeg -xerror` `rc=0`; `render_worker_alive_at_end=False`; `0` wiszących procesów (`EXIT=0`, `wall_s=23,3 s`) |
| **Generic D3D11 (`generic`)** | `generic_d3d11` / `amf_native` / `AMD Radeon (TM) Graphics` | `none` | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `bt2020nc / arib-std-b67 / bt2020 / pc`, `Display Matrix rotation=-180` | Wideo `57,064 Mb/s` (kontener `57,330 Mb/s`; cel `40000` / max `50000` kbps); `generic_d3d11_native` QP: śr. `23,18` (`min=13`, `max=27`, `60` próbek) | `4` klatki (`2 073 600 B`), `first_after_request_s=4,812 s` | `93` pkt AAC `100%` SHA-256 zgodne z oryginałem, `0` plików pośrednich audio; `dts_strict=True`, `pts_unique=True`; `ffmpeg -xerror` `rc=0`; `render_worker_alive_at_end=False`; `0` wiszących procesów (`EXIT=0`, `wall_s=17,4 s`) |

- Kontrola zgodności orientacji (klatka 30 po auto-obrocie FFmpeg): `upright MAE = 1,24` vs `flipped MAE = 61,18` — brak regresji kolorów i orientacji po zmianach NVIDIA.

---

## 3. Kontrola pozostałych raportów (stanowiska L7b i gałąź `reports`)

Sprawdzono `<REPORTS_DIR>`, lokalny katalog `Raporty/` oraz zdalną gałąź `origin/reports`:

| Wymagany raport / warunek | Stan | Szczegóły i ocena |
|---|---|---|
| **L7a AMD (`RAPORT_GENERIC_P10_59L7A_FINAL_INTEGRATION_AMD.md`)** | **OBECNY (`PASS`)** | Zintegrowano L6, naprawiono ścieżkę logu w `tests/test_nvidia_qp_stats.py`, wykonano testy kolejki `Generic <-> CPU` i wycięć. |
| **L7b-CUDA RTX (`RAPORT_GENERIC_P10_59L7B_CUDA_ABA_RTX5070TI.md`) + L7c (`RAPORT_GENERIC_P10_59L7C_CUDA_VBR_AND_CACHE_FIX.md`)** | **OBECNE (`PASS` dla diagnostyki CUDA / VBR)** | Dotyczą wyłącznie diagnostyki CUDA A/B/A i naprawy `-cq 24` w FFmpeg NVENC na RTX 5070 Ti; nie zawierają testów kolejki CPU ani konfiguracji użytkownika. |
| **L7b RTX — kolejka CPU i konfiguracja użytkownika** | **BRAK (NIEWYKONANY WARUNEK PUBLIKACJI)** | Ostatnia pełna walidacja RTX to L5 (`RAPORT_GENERIC_P10_59L5_VALIDATION_RTX5070TI.md` na commicie `347ac1e`, sprzed L6/L7a). Brak raportu potwierdzającego poprawkę kolejki CPU oraz separację layoutu/fontów użytkownika na RTX 5070 Ti. |
| **L7b Surface — kolejka CPU i konfiguracja użytkownika** | **BRAK (NIEWYKONANY WARUNEK PUBLIKACJI)** | Ostatni raport Surface to L5 (`RAPORT_GENERIC_P10_59L5_VALIDATION_SURFACE.md` na commicie `347ac1e`, sprzed L6/L7a). Brak raportu z L6/L7a na Intel Iris Xe. |
| **L7b DELLUCK — poprawiony test QP Pascala** | **BRAK (NIEWYKONANY WARUNEK PUBLIKACJI)** | Raport `RAPORT_GENERIC_P10_59L7_FINAL_VALIDATION_DELLUCK.md` powstał na commicie `57e6f969` przed poprawką w L7a (`6142f700`), gdzie `test_qp_stats_real_4k_export` zakończył się `FAILED` przez oczekiwaną nazwę `.log` zamiast `_out.log`. Brak raportu ponownego przejścia na Quadro P400. |

---

## 4. Końcowy audyt konfiguracji VBR

1. **Brak dodatniego CQ w produkcyjnym FFmpeg NVENC:**
   - Przeszukano `src/**/*.py`: jedyne wystąpienia `-cq` zostały usunięte w `fec58894`.
   - `src/ffmpeg/nvidia_config.py` (`query_nvenc_encoder_capabilities` oraz `resolve_nvenc_ffmpeg_params` dla wszystkich 4 profili: `Fast/P1`, `Balanced/P3`, `Quality/P5`, `Max Quality/P7` i wszystkich kodeków `hevc_nvenc`/`h264_nvenc`/`av1_nvenc`) nie emituje `-cq`.
   - `src/ffmpeg/command_builder.py` (`_build_stream_ffmpeg_cmd` + `append_bitrate_args`) przekazuje `-rc vbr -b:v <bitrate> -maxrate <bitrate> -bufsize <2x>` bez `-cq`.
   - `src/ffmpeg/second_pass.py` (`apply_overlay_video`, gałąź `encoder == "nv"`) nie przekazuje `-cq`.
2. **Osiągalność alternatywnych ścieżek `src/ffmpeg/second_pass.py` dla CPU i Intel:**
   - Funkcje `generate_overlay_sequence`, `build_overlay_video` oraz `apply_overlay_video` z `src/ffmpeg/second_pass.py` są wyłącznie re-eksportowane przez `src/ffmpeg/__init__.py` oraz legacy wrapper `src/ffmpeg_pipeline.py` — **brak jakichkolwiek wywołań w `SportCamHUD.py` i pozostałych modułach `src/`**.
   - Ścieżki `second_pass.py::apply_overlay_video` (w tym gałąź Intel z `-global_quality 24` + `append_bitrate_args` oraz CPU z `-crf 24` + `append_bitrate_args`) są **nieosiągalne dla użytkownika w produkcji**.
   - Produkcyjne ścieżki streamingowe zachowują poprawny rozdział trybów:
     - Intel (`command_builder.py:1280-1287`): `resolve_intel_vbr(video_bitrate)` (bez `-global_quality`);
     - CPU (`command_builder.py:1307-1310` → `cpu_x265.py::build_cpu_x265_args`): ścisły rozdział `abr` (`-b:v`, bez `-crf`) i `crf` (`-crf 24`, bez `-b:v`).
3. Nie wykryto błędu produkcyjnego wymagającego zmiany działających trybów CRF, ICQ ani ABR.

---

## 5. Końcowe testy ukierunkowane oraz weryfikacja pinów

1. **Wykryta usterka testowa w `tests/test_auto_update.py` (niedotycząca kodu produkcyjnego):**
   - Wstępny przebieg ukierunkowany zwrócił `181 passed, 4 failed, 4 skipped`:
     - `3` niepowodzenia w `tests/test_auto_update.py` wynikały z nieaktualnego fixture `_build_real_sfx_package()`, który po wprowadzeniu bramki `verify_release_assets` w P10.59L3a (`f085365`) nie kopiował `wzor/rower_ico.png` do syntetycznej paczki testowej;
     - `1` niepowodzenie w `tests/test_p10_54g_cuda_notice_and_version.py::test_app_version_bumped_to_1_16` to przestarzała asercja historycznej wersji `1.16` (oba testy CUDA w tym module przeszły).
   - Uzupełniono fixture w `tests/test_auto_update.py` o kopiowanie `LEAN_ICON` (`wzor/rower_ico.png`, spójnie z `tests/test_sfx_build_reproducibility.py`), po czym `tests/test_auto_update.py` przeszedł `10 passed in 26.42s`.
2. **Finalny przebieg ukierunkowanego zestawu `pytest` (20 modułów: NVENC VBR, `dynamic_export_backends`, `command_builder`, `provisioning`, izolacja runtime/layoutów/fontów, MSIX, SFX, AutoUpdate, licencje, piny GPL, ABI Generic, lifecycle kolejki CPU):**
   - Wynik: **`187 passed, 4 skipped in 99.95s` (`EXIT=0`)**. *(4 pominięcia wymagają fizycznego GPU NVIDIA/Intel)*.
   - Po aktualizacji wersji do `1.19.0` ponownie potwierdzono `test_p10_59l_license_compliance.py`, `test_sfx_build_reproducibility.py`, `test_p10_58a_msix_store_compatibility.py`: **`18 passed in 19.01s` (`EXIT=0`)**.
3. **Provisioning, kontrola ABI i weryfikacja wszystkich pinów na dysku:**
   - `tools/provision_runtime.py --check`: **`provision: OK` (`EXIT=0`)**.
   - `tools/runtime_dist_check.py <REPO_ROOT> --dev-tree --load-intel`: **`runtime_dist_check: OK` (`EXIT=0`, `manifest_files_checked=27`, `native_imports_checked=32`, `problems=[]`, `intel_load.loaded=true`)**.
   - Wszystkie 21 przypiętych binariów (FFmpeg CLI `2ff19c0b...`, ffprobe `e9854a5b...`, Shared Modern `3865939b...`..`5e426dc9...`, Shared Pascal `8814dd52...`..`f33c696e...`, `libmpv-2.dll` `1323a467...`, `telemetry_parser` `32e8a0a2...` oraz 7 bibliotek `SC_H`: `976dbb90...`, `b22f539d...`, `9a521957...`, `13b67e50...`, `f0ff449e...`, `7110b6c8...`, `8bb2a2a8...`) mają niezmienione rozmiary i SHA-256.

---

## 6. Przygotowanie wersji `1.19.0` i budowa kandydata lokalnego

1. Zaktualizowano wersję do `1.19.0` w `src/version.py`, `pyproject.toml`, `SOURCE_PROVENANCE_MANIFEST.json`, `tools/build_sfx_exe.py`, `README.md`, `README_PL.md` oraz utworzono dwujęzyczny `CHANGELOG.md` (obejmujący: własny FFmpeg GPL, własny `libmpv-2.dll` GPL, migrację `SC_H`, nowe presety i grupowanie wskaźników, poprawki kolejki CPU, ochronę prywatnych fontów/layoutów/grafik, naprawę VBR NVIDIA oraz mniejszy rozmiar instalatora — bez deklarowania przyspieszenia CUDA wynikającego wyłącznie z rozgrzania cache).
2. Zapisano zmiany lokalnym commitem **`bc048009020e62a51aaae4375647d46256c4aeb1`** na `main` (bez wypychania na GitHub).
3. Zbudowano z czystego stagingu (`tools/build_portable_release.py --commit HEAD`, `7093` pliki, `1196.9 MB`, `internal_test_only: false`, `public_release_allowed: true`, bez omijania bramek licencyjnych):
   - `runtime_dist_check.py <stage> --load-intel`: **`runtime_dist_check: OK`** (`manifest_files_checked=26`, `native_imports_checked=30`, `problems=[]`).
   - Potwierdzono **brak** w pakiecie: prywatnych fontów (`Digital-7*`, `fonts/`), prywatnych presetów/layoutów (`def_layout.json` `971ce56d...`, `10` presetów `cycling_dashboard_v1..v10.json`), starych DLL `telem_*`, FFmpeg Gyan (`ffmpeg.exe` = `9.0.1-SportCamHUD-P10.59L3` `2ff19c0b...`), `libmpv` Shinchiro (`libmpv-2.dll` = `1323a467...`), starej ikony Lean (`wzor/rower_ico.png` = `106ef883...`), logów, cache i danych testowych.

| Artefakt `1.19.0` (`<SHARED_DEV>\SportCamHUD-1.19.0-RC\`) | Rozmiar [B] | SHA-256 | Porównanie z `1.18.0` |
|---|---:|---|---|
| **`SportCamHUD-1.19.0-win64-portable.zip`** | **444 210 475** | `dbbbca560f2f66e6bd69f05a8f70f492e2cc038fdf8f60bc36be4c18402996d1` | `-237 218 859 B` (`-34,8%` vs `681 429 334 B`) |
| **`SportCamHUD-1.19.0-win64.exe`** | **444 426 051** | `6ea39b5054d3e05a46861638ed5ea15fefe0dfd719ac80d42dc5f920818c4fdc` | `-237 218 859 B` (`-34,8%` vs `681 644 910 B`) |

- Wygenerowano `portable_manifest.json`, `sfx_build_info.json` oraz `SHA256SUMS.txt` (`70` plików w katalogu wydaniowym). Nie publikowano na GitHub Releases; MSIX pozostawiono jako osobny etap Microsoft Store.

---

## 7. Ścisły audyt GPL i kompletność Corresponding Source (`<SHARED_DEV>\SportCamHUD-1.19.0-RC`)

1. Uruchomiono ścisłą bramkę `tools/create_corresponding_source_archives.py` **bez `--audit-only`** na commicie `bc048009020e62a51aaae4375647d46256c4aeb1` (`EXIT=0`):
   - `ready_for_gpl_binary_release: true`, `blocked_binaries: []`, `blocked_assets: []`.
   - `SportCamHUD-1.19.0-bc04800-source.zip`: `5870` plików, `95 992 820 B`, SHA-256 `f4d1357bb115ff78818085d0d8bc9e79d562ec213eb8ed4c18e8dbd2e11e79ea`.
2. W `<SHARED_DEV>\SportCamHUD-1.19.0-RC` zgromadzono:
   - instalator EXE, archiwum ZIP, `.sha256`, `portable_manifest.json`, `sfx_build_info.json`, `CHANGELOG.md`;
   - `corresponding-source/SportCamHUD-1.19.0-bc04800-source.zip`;
   - `corresponding-source/native_snapshots/` — snapshoty wszystkich 7 bibliotek `SC_H` (`sc_h_amd_native-3cea2353.zip`, `sc_h_d3d11_generic-e2a313c9.zip`, `sc_h_gpmf_native-3cea2353.zip`, `sc_h_intel_native-e659e165.zip`, `sc_h_nvenc_native-248e928f.zip`, `sc_h_nvenc_p400-1fae1d9f.zip`, `sc_h_trackup_rotate-3cea2353.zip`);
   - `corresponding-source/ffmpeg_sources/` — `12` przypiętych archiwów źródłowych upstream dla FFmpeg CLI, Modern i Pascal (`ffmpeg-bf1b838f...`, `x264`, `x265`, `dav1d`, `libvpl`, `zlib`, `zimg`, `nv_codec_headers`, `modern_headers`, `opencl_headers`, `opencl_loader`, `amf`) + manifesty `ffmpeg-n9.0.1-gpl-source-manifest.json` i `bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json`;
   - `corresponding-source/libmpv_sources/libmpv-gpl-win64-corresponding-source.zip` (`673 496 014 B`, SHA-256 `8cd2866c...`, 31 archiwów zależności + przepis budowania);
   - `licenses/` (`LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, pełny katalog `licenses/`);
   - `runtime-release/` wygenerowane przez `tools/make_runtime_release.py` (`12` paczek runtime + `runtime_release.json` + `SHA256SUMS.txt`);
   - `README_REBUILD.md` oraz `docs/{CORRESPONDING_SOURCE.md, PORTABLE_ZIP_AND_EXE_RELEASE.md}` z instrukcjami ponownego budowania;
   - `SHA256SUMS.txt` dla całego katalogu RC.
3. **Uczciwe oznaczenie pozostałych komponentów zewnętrznych:**
   - `PySide6 / Shiboken6 / Qt 6.11.1` (LGPL-3.0-only, niezmodyfikowane wiązanie dynamiczne) oraz `opencv_videoio_ffmpeg500_64.dll` (LGPL-2.1-or-later w `cv2`, oznaczone w `SOURCE_PROVENANCE_MANIFEST.json` jako `UPSTREAM_ARCHIVE_RECOMMENDED`) są udokumentowane dokładnymi rewizjami i adresami upstream w `THIRD_PARTY_NOTICES.txt` i `SOURCE_PROVENANCE_MANIFEST.json`, lecz ich źródła tar.gz/zip nie są lokalnie zduplikowane w `<SHARED_DEV>\SportCamHUD-1.19.0-RC`.
   - `telemetry_parser.cp314-win_amd64.pyd` (MIT OR Apache-2.0) ma przypięty commit `d45ebf2afce85fa691838fd32b3da8ae2fcac773`.
   - Historyczne wydania (`1.18.0` i wcześniejsze / `runtime-p10-48`) pozostają oddzielone od `1.19.0`; nie zmieniano historii Git i nie usuwano starszych wydań.

---

## 8. Test końcowego instalatora (środowisko izolowane)

Wszystkie próby wykonano w odizolowanych katalogach na dysku `D:` bez nadpisywania rzeczywistej instalacji użytkownika:

1. **Czysta instalacja `1.19.0`:** `SportCamHUD-1.19.0-win64.exe --sfx-extract-only --sfx-verify --sfx-quiet` → `rc=0`, `APP_VERSION == '1.19.0'`, `runtime_dist_check --load-intel`: `ok: true`, `0` problemów.
2. **AutoUpdate `1.18.0` → `1.19.0` przez lokalny kontrolowany serwer HTTP:**
   - Zainstalowano `SportCamHUD-1.18.0-win64.exe` (z potwierdzoną obecnością starych `telem_*.dll` oraz `libmpv-2.dll` Shinchiro `7079ebfb...`).
   - Zasilono dane użytkownika: układy `def_layout.json` (w `config\` oraz w katalogu aplikacji), presety użytkownika (w `presets\` lokalnym i aplikacji), kolejkę `export_queue.json`, ustawienia `app_preferences.json`, prywatny font `fonts/Digital-7 Mono PL.ttf`, własną grafikę `wzor/my_custom_bike.png` oraz cache map `cache/osm_12_34_56.png`.
   - `AutoUpdateManager`: wykrył `1.19.0` (`444 426 051 B`), pobrał i zweryfikował SHA-256 (`6ea39b50...`), strukturę SFX i manifest, uruchomił `--sfx-update --sfx-relaunch --sfx-cleanup-installer` (`rc=0`).
   - `sfx_launcher.log` potwierdził ponowne uruchomienie `1.19.0` (`relaunch startup verified; installer exiting cleanly`), usunięcie tymczasowego instalatora z `updates/` oraz zachowanie **wszystkich 9** pozycji danych użytkownika co do bajtu (identyczne SHA-256).
   - Z aktywnego runtime zniknęło `7/7` starych plików `telem_*`; aktywne są `libmpv-2.dll` (`1323a467...`), `ffmpeg.exe` (`2ff19c0b...`) i `wzor/rower_ico.png` (`106ef883...`).
3. **GUI i podgląd HLG (`--test-first-preview`) na zaktualizowanej instalacji `1.19.0`:**
   - `<CANONICAL_HLG_VIDEO>` + `.fit` → `PREVIEW_EXIT=0`, `[MPV HW] d3d11va / interop=d3d11va, vo=gpu-next, gpu_ctx=d3d11, fmt=d3d11`, `gui_frame [2633, 1481] visible=True`, `first_visible mpv=True`, `112/112` kafelków mapy, czyste zamknięcie `rc=0`.
4. **Eksport Generic D3D11 (`60` klatek) z zainstalowanego `1.19.0`:**
   - `ISOLATED_EXPORT_EXIT=0`, `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `actual_adapter=AMD Radeon (TM) Graphics`, `fallback_reason=none`, `pipeline_fps=32,01`, dynamiczne QP `23,18 [14–26]`, `45,50 Mb/s`, `hevc Main 10 3840x2160 HLG`, `Display Matrix -180`, `decode_rc=0`, `dts_strict=True`, `pts_unique=True`, `93` pkt AAC `100%` SHA-256 `LIVE MUX`, `0` wiszących procesów.

---

## 9. Pozostałe blokery i decyzja końcowa

1. **Brak raportu L7b RTX** (walidacja poprawki kolejki CPU z L6/L7a oraz izolacji konfiguracji/fontów użytkownika na RTX 5070 Ti).
2. **Brak raportu L7b Surface** (walidacja poprawki kolejki CPU z L6/L7a oraz izolacji konfiguracji/fontów użytkownika na Intel Iris Xe).
3. **Brak raportu L7b DELLUCK** (ponowne uruchomienie naprawionego `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export` na NVIDIA Quadro P400).
4. **Etap przed publikacją publiczną (po zamknięciu pkt 1–3):**
   - decyzja w sprawie ew. lokalnego zmirorowania źródeł LGPL `opencv_videoio_ffmpeg500_64.dll` (`UPSTREAM_ARCHIVE_RECOMMENDED`) lub utrzymania referencji upstream;
   - publikacja paczek `runtime-release/*` oraz archiwów Corresponding Source (`SportCamHUD-1.19.0-bc04800-source.zip`, źródła FFmpeg i `libmpv`) wraz z wydaniem `1.19.0` na GitHub Releases;
   - odrębna budowa i walidacja pakietu MSIX dla Microsoft Store;
   - wypchnięcie `main` dopiero po wyraźnej decyzji `GO`.

**Decyzja końcowa:**
- **Publikacja publiczna `1.19.0` na GitHub Releases / push `main`:** **`NO-GO`** (do czasu dostarczenia brakujących 3 raportów L7b z RTX, Surface i DELLUCK).
- **Kandydat wydania `1.19.0` RC (`<SHARED_DEV>\SportCamHUD-1.19.0-RC`, commit `bc048009020e62a51aaae4375647d46256c4aeb1`):** **`GO` jako lokalny Release Candidate** do końcowego podpisania na pozostałych stanowiskach.
