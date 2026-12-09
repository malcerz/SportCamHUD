# SportCamHUD — P10.59E3: końcowy audyt SC_H, uporządkowanie runtime i testów

- **Data:** 2026-12-09
- **Stanowisko:** AMD Ryzen 7 7730U, AMD Radeon (TM) Graphics (iGPU), Windows 11 Pro, Python 3.14.x
- **Repozytorium:** `<REPO_ROOT>`, gałąź `main`
- **Commit wejściowy:** `e2a313c93c0b99817d9f6908593106ccdabe30d6` (P10.59E2); `git fetch` + fast-forward bez zmian (main = origin/main)
- **Commit końcowy:** `3e09054c219132ca0a075d642a2c88d38f10a49d` (P10.59E3), wypchnięty na `origin/main` (`e2a313c..3e09054`). Bez zmian pinów, bez wydania aplikacji.
- **Status końcowy:** **PASS** dla zakresu E3 na stanowisku AMD; gotowość wielostanowiskowa **PARTIAL** (RTX 5070 Ti E2a PENDING; NVIDIA/Intel NOT TESTED tutaj; ponowne uruchomienia na Surface/P400 + UHD 730 wymagane).

---

## 1. Stan wejściowy i backup

- Backup przed pracami: `<BACKUP_ROOT>` (APPDATA i LOCALAPPDATA `SportCamHUD` bez 860 MB cache map, `def_layout.json`, presety, `git_status.txt`, `git_worktree.diff`, `HEAD.txt`, `runtime_sha256.txt`). `def_layout.json` zweryfikowany po skopiowaniu (SHA-256 identyczny). Żaden istniejący backup nie został nadpisany.
- Working tree na wejściu: wyłącznie wcześniejsze, niezatwierdzone **usunięcia** (stare raporty w katalogu głównym, `debug/diag_*`, `diag_out.txt`, `.coverage`, `scratch/.gitkeep`) oraz nieśledzone pliki lokalne. Nie zostały ani zatwierdzone, ani przywrócone.
- Provisioning `--check` (`common,amd,intel,nvidia,generic,app`): `provision: OK`, rc=0. Brak `reset --hard`, `git clean`, `restore` i rebase.

### Potwierdzenie siedmiu pinów (pełne SHA-256, plik na dysku = `runtime/runtime_manifest.json`)

| Biblioteka | SHA-256 | Zgodność |
|---|---|---|
| `runtime/amd/bin/sc_h_amd_native.dll` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | MATCH |
| `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | MATCH |
| `runtime/generic/bin/sc_h_trackup_rotate.dll` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | MATCH |
| `runtime/nvidia/bin/sc_h_nvenc_native.dll` (Modern) | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | MATCH |
| `runtime/nvidia/bin/sc_h_nvenc_p400.dll` (Pascal) | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | MATCH |
| `runtime/intel/bin/sc_h_intel_native.dll` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | MATCH |
| `runtime/generic/bin/sc_h_d3d11_generic.dll` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | MATCH |

Piny w `tools/build_portable_release.py` (`EXPECTED_SHA256`, `GENERIC_NATIVE_SHA256`, `RUNTIME_MANIFEST_SHA256`) są zgodne z manifestem (0 rozbieżności), a `FORBIDDEN_SHA256` (11 skrótów) nie zawiera żadnego aktualnego pinu. Żadna DLL/PYD nie była przebudowywana ani podmieniana.

---

## 2. Nazewnictwo: porównanie P10.59A → P10.59E3

Skan wykonano tym samym skryptem i kryteriami co w P10.59A (pliki śledzone przez Git; regex `(?i)(telem(?!etr)\w*|bikeridehud\w*)`, osobno `tg_`/`Tg*`/`TG_*`; te same kategorie). Kalibracja: odtworzenie skanu na `644463f` dało 5822 plików / 483 aktywnych / 5944 wystąpień wobec opublikowanych w A 5822 / 474 / 5902 — kryteria są porównywalne (różnica ±2% wynika z dopasowania granic słów).

| Miara | P10.59A (`644463f`) | P10.59E3 (working tree przed commitem) |
|---|---|---|
| Pliki śledzone | 5822 | 5827 |
| Aktywne pliki z trafieniem / wszystkie aktywne | 483 / 1359 | 278 / 1297 |
| Wystąpienia w aktywnych plikach | 5944 | 1280 (−78%) |
| Wystąpienia `tg_`/`Tg*`/`TG_*` w aktywnych | 930 | 51 (−95%) |
| Referencje do starych nazw bibliotek (kategorie aktywne) | 12 kategorii | 7 kategorii (opisy i listy legacy) |

| Kategoria | Pliki A→E3 | Wystąpienia A→E3 | `tg` A→E3 |
|---|---|---|---|
| native_c_cpp_cmake | 100→28 | 2805→96 | 632→4 |
| python_src | 114→54 | 1399→295 | 181→20 |
| tests | 148→107 | 974→495 | 61→5 |
| tools_and_build | 57→41 | 420→239 | 40→16 |
| root_and_other | 29→21 | 129→78 | 5→1 |
| docs_readme | 7→6 | 45→12 | 7→3 |
| runtime_manifests_and_config | 1→1 | 39→16 | 4→2 |
| native_tools_and_prototypes_py | 9→5 | 78→15 | 0→0 |
| scripts_and_benchmarks | 15→15 | 34→34 | 0→0 |
| github_actions | 1→0 | 4→0 | 0→0 |
| packaging_msix_store | 2→0 | 17→0 | 0→0 |
| historical_reports (nie zmieniane) | 1544→1536 | 7798→7779 | 195→195 |
| archive (nie zmieniane; utworzone w P10.59B) | 0→35 | 0→983 | 0→0 |

Śledzone ścieżki ze starą nazwą poza raportami/archiwum: `TeleMGP.py` (launcher zgodności — zachowany celowo) oraz `src/native/amd/d3d11_amf_pipeline/bin/telem_amd_native.dll.golden-5R` (historyczny artefakt referencyjny w drzewie źródeł natywnych, nigdy nie ładowany; usunięcie z Git wymaga osobnej decyzji, bo plik jest częścią historii).

### Klasyfikacja pozostałych aktywnych wystąpień

| Klasa | Przykłady | Uzasadnienie | Decyzja |
|---|---|---|---|
| K1. Mechanizm zgodności (wymagany) | `src/sc_h_env.py` (`TELEM_` fallback), `sc_h_*_env.h` w DLL (pary `SC_H_*`/`TELEM_*`), `credential_store.py` (migracja `BikeRideHUD`), `telem_time_cache`, `telemqueue`, `~/.telem_map_tiles`, `TELEM_CACHE_ROOT`, `TeleMGP.py` + wzmianka w README, aliasy `telem`/`bikeridehud` w `pyproject.toml`, `TG_HUD_CAP_*` (aliasy typów Python) | Odczyt starych ustawień, kolejki, layoutów, cache map/telemetrii i zmiennych środowiskowych | Zachowane (wymóg zadania) |
| K2. Klucze diagnostyczne zapisane jako `TELEM_*` w kodzie | `TELEM_GENERIC_HUD_PROFILE`, `TELEM_AMD_BOTTLENECK_PROOF`, `TELEM_NVIDIA_QUALITY_PRESET`, `TELEM_INTEL_*` w Pythonie | Rozwiązywane przez `sc_h_env()` z priorytetem `SC_H_*` (`_env_flag` itp.); w DLL odczyt przez `sc_h_*_env("SC_H_…", "TELEM_…")` | Kosmetyka; zmiana pisowni w C/C++ wymaga przebudowy DLL — **nie wykonano** (zakaz przebudów kosmetycznych). Do rozważenia w osobnym zadaniu po stronie Pythona |
| K3. Skrót „telem” = telemetria | `telem_path`, `telem_start`, `telem_obj`, `telem_total` | Zakaz zmiany `telemetry/telemetria` i skrótów domenowych | Zachowane |
| K4. Listy legacy (wykrywanie starych plików) | `provision_runtime.py` `LEGACY_RUNTIME`, `runtime_dist_check.py`, `build_portable_release.py` (`FORBIDDEN_SHA256`, komentarze), testy odrzucania legacy | Służą właśnie do wykrywania i blokowania starych nazw | Zachowane (celowo) |
| K5. Metadane pochodzenia | `runtime/runtime_manifest.json` (`origin`: wydania `BikeRideHUD`), `ffmpeg_runtime_*manifest.json`/`PROVENANCE.md` (`tg_verify_libav_abi` w opisie historycznym) | Identyfikują pochodzenie istniejących assetów GitHub | Zachowane (zmiana unieważniłaby śledzenie pochodzenia) |
| K6. Komentarze/nagłówki historyczne w kodzie natywnym i prototypach | `// TeleM …` w `native/*`, `src/native/amd/d3d11_compositor`, prototypy `prototype_nvidia_stage8*.py`, `run_etap*`, `icon_cache.cpp` (`BikeRideHUD` w komentarzu ścieżki), makro `TG_ENABLE_GPU_HUD` w `map_indicator.cpp` (ścieżka eksperymentalna) | Kod nieprodukcyjny lub komentarze; zmiana w źródłach DLL bez przebudowy rozsynchronizowałaby źródła z pinami | Zachowane, opisane |
| K7. Przestarzałe narzędzia diagnostyczne (niedziałające wobec SC_H DLL) | `tools/verify_gpu_map_pitch.py`, `tools/benchmark_gpu_pitch_ab.py`, `tools/validate_visual_parity_matrix.py`, `tools/benchmark_amd_qp_ab.py`, `tools/build_nvenc_p400_cull.py`, `scripts/check_parity.py`, `scripts/benchmarks/run_etap*` | Odwołują się do eksportów `telem_amd_*`/DLL `telem_*`, których już nie ma | **Ryzyko**: nie są używane przez aplikację ani testy; rekomendacja: archiwizacja lub aktualizacja w P10.59F (osobne zadanie) |
| K8. Dokumenty i notatki agentów | `AGENTS.md` (zakaz „TeleM/BikeRideHUD” — wzmianka celowa), `walkthrough.md`, `GEMINI_WPROWADZENIE.md`, `agent.md`, `AGENTS_BENCHMARK_SECTION.md`, `.vscode/settings.json` | Notatki robocze / historyczne | Zachowane; poprawiono tylko aktywne `BENCHMARKS.md` (tytuł „TeleM” → „SportCamHUD”) oraz README/README_PL (`telem_nvenc_native.dll` → `sc_h_nvenc_native.dll`) |

---

## 3. Runtime: wykrywanie i kontrolowana archiwizacja legacy (`tools/provision_runtime.py`)

### Zmiany
- `LEGACY_RUNTIME`: dokładne ścieżki 10 starych bibliotek (`telem_amd_native.dll`, `telem_gpmf_native.pyd`, `telem_d3d11_generic.dll`, `telem_d3d11_generic_nobind.dll`, `telem_trackup_rotate.dll`, `telem_intel_native.dll`, `telem_nvenc_native.dll`, `telem_nvenc_p400.dll`, `telem_nvenc_p400_cull.dll`) → ich zamiennik `sc_h_*` + zbiór znanych historycznych SHA-256 (z rozmiarem tam, gdzie znany). Rozpoznawane są też kopie `.prev`, `.bak*`, `.before-*` w tym samym katalogu.
- Każde uruchomienie (`--check` i zwykły provisioning) **raportuje** legacy: `ARCHIVABLE` albo `KEPT (powód)`; nic nie jest usuwane.
- `--archive-legacy [--archive-dir DIR]` (niezgodne z `--check`): przenosi **wyłącznie** pliki: o dokładnie znanej ścieżce i treści (SHA-256 w tabeli), nieśledzone przez Git (`git ls-files`; brak Git = nie archiwizuje), niebędące linkiem/junction/reparse point, nieużywane (Win32 `CreateFileW` RW z `share=0`; błąd 32/33/1224 = w użyciu, inny błąd = „nie można potwierdzić”), których zamiennik `sc_h_*` istnieje i odpowiada manifestowi. Katalog docelowy musi leżeć poza repo i `runtime/` (domyślnie `..\_sc_h_legacy_runtime_archive\legacy_runtime_<data>`), nigdy nie jest ponownie używany (`mkdir exist_ok=False`). `archive_manifest.json` (oryginalne ścieżki, rozmiar, pełne SHA-256, pin zamiennika, status) zapisywany przed pierwszym przeniesieniem i po każdym. Przed przeniesieniem ponowna weryfikacja treści/użycia; przeniesienie przez `os.rename` (ten sam wolumin) albo kopia + weryfikacja SHA + usunięcie źródła (inny wolumin).
- Nieznane binaria, pliki śledzone, linki, pliki w użyciu i pliki bez poprawnego zamiennika pozostają na miejscu i są raportowane jako `KEPT`.

### `tools/runtime_dist_check.py`
- Stare nazwy (w tym `p400_cull`, `_nobind`) wykrywane w **całym** pakiecie, nie tylko w `runtime/`.
- Stara **treść** pod nową nazwą (SHA-256 z `LEGACY_RUNTIME`) wykrywana dla `dll/exe/pyd` poza `python/`.
- Brak `pefile` = **problem** (bramka PE niepomijalna); świadome złagodzenie tylko jawnym `--allow-missing-pefile` (`require_pe=False`, wynik jako notatka).

### Wyniki
| Scenariusz | Wynik |
|---|---|
| Testy jednostkowe `tests/test_p10_59e3_legacy_runtime_archive.py` (syntetyczne repo z `git init`) | **18 passed** (archiwizowalne/nieznane/zły zamiennik/śledzone/link/w użyciu, manifest, odmowa katalogu w repo, nieużywanie istniejącego archiwum, ponowna weryfikacja, CLI `--check`+`--archive-legacy` odrzucone, domyślny provisioning tylko raportuje, rzeczywista tabela vs piny, dist-check nazwy/treść/pefile, resolver mediów) |
| Czysty provisioning do tymczasowego mini-repo (`--from` repo, `amd,nvidia,intel,generic`) | `provision: OK`, rc=0; `--check` rc=0 (brak `avdevice/avfilter` w źródle Intel — wpisy opcjonalne, jak dotychczas) |
| Aktualizacja runtime z rzeczywistymi plikami legacy (13 plików z backupów E2/D1a) | `--check`: 13 wykrytych; bez zamiennika GPMF → `telem_gpmf_native.pyd` poprawnie `KEPT`; po dodaniu przypiętego GPMF 13/13 `ARCHIVABLE` |
| `--archive-legacy --archive-dir` wewnątrz repo | odrzucone, rc=1, nic nie przeniesiono |
| `--archive-legacy` do katalogu poza repo | 13 przeniesionych, `archive_manifest.json` 13 wpisów, 0 niezgodności SHA-256, `runtime/` bez `telem_*` |
| DLL faktycznie załadowana przez inny proces (`WinDLL`) | `KEPT … (in use (Win32 error 32))` |
| Lokalny runtime tego stanowiska | 0 plików legacy (usunięte w E2 do backupu) |

---

## 4. Zależności testów i przenośność

- **pefile:** usunięto modułowy `import pefile` z `test_p10_59e1_*` i `test_p10_59e2_*`; testy PE wywołują `_pefile()`, które przy braku pakietu kończy test **FAIL** (nie skip) z instrukcją instalacji; pozostałe testy modułu są zbierane. `pefile>=2023.2.7` dodano do `[dev]` w `pyproject.toml`. Zbieranie całego zestawu z ukrytym `pefile` (`sys.modules['pefile']=None`): 4598 testów zebranych, 0 błędów związanych z `pefile`.
- **cryptography** (wykryte przy tym samym teście kolekcji, brak na tym stanowisku): import przeniesiony do fixture certyfikatu w `tests/test_socket_ssl_safety.py` — brak pakietu = FAIL testów TLS (6), 6 pozostałych testów modułu przechodzi; wcześniej moduł przerywał kolekcję całego zestawu.
- **Ścieżki mediów:** nowy `tests/media_paths.py`: `SC_H_TEST_MEDIA_HLG`, `SC_H_TEST_MEDIA_HLG_FIT`, `SC_H_TEST_MEDIA_HLG_2`, `SC_H_TEST_MEDIA_SDR`, `SC_H_TEST_MEDIA_SDR_FIT`. FIT nigdy nie jest dobierany po nazwie/folderze/dacie; stara para `<LOCAL_MEDIA_DIR>\…` używana tylko, gdy żadna zmienna HLG nie jest ustawiona. Nieskonfigurowane media → skip z nazwą zmiennej; zmienna ustawiona na nieistniejący plik → FAIL. Zastosowano w: `test_single_pass_gpmf_and_dll_isolation.py` (4 miejsca), `test_compass_real_scenarios_a_to_h.py`, `test_export_queue_gui_real_run.py`, `test_hud_loading_real_gate.py`, `test_master_p1_acceptance.py`. Nie kopiowano plików i nie zmieniano mediów kanonicznych.
- **Izolacja runtime w jednym procesie:** `test_sc_h_generic_dll_has_exact_17_sc_h_exports_and_abi_v2` padał przy wspólnym uruchomieniu z testami Intel (`RUNTIME_SEPARATION: avcodec-63.dll already loaded from runtime\intel\bin`) — to poprawna ochrona produkcyjna, problem kolejności testów. Ładowanie DLL i asercje ABI (ABI 2, caps `0xF`, `ABI_OK`, rozmiary 200/32) przeniesiono do świeżego procesu; asercje bez zmian.
- Poza zakresem (odnotowane): pozostałe zakodowane ścieżki w `tests/manual_*.py` (skrypty ręczne, nie zbierane przez pytest), `tests/test_gpmf_chapter_time.py` (ścieżki tylko jako klucze danych), `tools/analyze_*`, `tools/check_frame_parity_p1.py`; `tests/conftest.py` dodaje do `PATH` katalog `<OLD_INTEL_WORKTREE>\third_party\ffmpeg-…` jeśli istnieje (stary worktree; na stacjach Intel może wprowadzić obcy FFmpeg do procesu testów) — rekomendacja do P10.59F.

---

## 5. Generic D3D11: korekta raportu E2

- **Color caps:** rzeczywista wartość `sc_h_generic_get_color_caps()` = **`0x0F`** (`SDR8_BT709 | HLG10_BT2020 | SDR10_BT709 | SIGNAL_FIELD`, `sc_h_d3d11_generic.h:185-188`), potwierdzona ponownie w świeżym procesie (`caps=0xF`). Raport E2 błędnie podał `0x1F` (pięć składników).
- **Obrys kropki prędkościomierza:** `resolve_gauge_marker_outline_px(min_dim)` = **1 / 1 / 2 / 4 px** dla 540p / 720p / 1080p / 4K (zmierzone ponownie). Błąd E2 („stale 1 px”) wynikał z wywołania pomocniczego skryptu `resolve_gauge_marker_outline_px(7, h)` — `7` trafiało jako `min_dim`, więc skala < 1 i zawsze 1 px. Renderer produkcyjny wywołuje funkcję z jednym argumentem.
- Aktywne dokumenty, skrypty i listy kontrolne w repo **nie zawierały** błędnych wartości (wyszukiwanie `0x1F` / `outline_px(7` w `docs/`, `tools/`, `*.md`, `scratch/`). Dodano sekcję „Validation reference values (P10.59E3)” w `docs/GENERIC_D3D11_BUILD.md` z poprawnymi wartościami i opisem pułapki. Renderer i DLL bez zmian.
- **GPU HUD (eksperymentalny):** produkcyjna `sc_h_d3d11_generic.dll` (`8bb2a2a8`) ma `gpu_hud_caps=0xFF` bez bitu `COMPILED_IN` → `gpu_hud_ok=0`, tier `d2d11_incomplete_hud`, brak `SC_H_GENERIC_ENABLE_GPU_HUD` (oba adaptery). Źródła `sc_h_generic_gpu_hud.cpp/.h` i testy `test_generic_gpu_hud_*` są **nieśledzone przez Git**, więc nie trafiają do pakietu budowanego z commita; buildery `--gpu-hud` odmawiają zapisu do `runtime/` (`test_generic_gpu_hud_build_safety.py`: 2 passed). Cztery błędy `EndDraw hr=0x88990027` pozostają poza zakresem.

---

## 6. Klasyfikacja wcześniejszych niepowodzeń testów (D1a, D2, D3, E1a, E2, E2a)

| Test / problem | Źródło | Klasa | Działanie | Wynik teraz |
|---|---|---|---|---|
| `test_etap8s_flush_batching::test_flush_batching_above_lifecycle` | E1a/E2 | przestarzała asercja (kontrakt placeholdera „--” dla brakującego stanu; `reuse_canvas` zwraca ten sam obiekt) | snapshot bajtów klatki 1; klatka „None” = świeży render stanu brakującego, niepusta, różna od klatki 1 | PASS |
| `test_export_lifecycle_p1_fixes` ×3 (AMD) | D2/D3/E1a | przestarzały mock (kontrakt `HUDNotReady` → wymagany `prepared_hud_provider`; HDR fail-closed wymaga `probe_video_color`); dodatkowo wyciek: traceback wyjątku `side_effect` przypinał zmapowane kolumny prepared HUD | fixture `prepared_hud` + `amd_fake_media`; `injected.__traceback__ = None` po asercjach | 3 PASS, bez wycieku TEMP |
| `test_intel_av1_quantizer` ×2 | E1a | przestarzałe (kontrakt QP P10.54F: karta „Średnie QP” tylko dla nie-AV1, `average_qp` zapisywane, `quant_*` nie) | asercje zaktualizowane do kontraktu (bez osłabiania; AV1 bez „QP”, brak „Quantizer/quant”) | PASS |
| `test_intel_map_broker` ×2 | E1a | przestarzały mock sygnatury `EsriClient._request(…, extra_headers, return_headers)`; moduł `ExportMapBroker` nieużywany w produkcji | mocki zgodne z sygnaturą | PASS |
| `test_intel_power_monitor` (etykieta CPU) | E1a | środowisko (test zależny od hosta Intel) | monkeypatch `winreg` dla Intel/Ultra/AMD + asercja niepustej etykiety hosta | PASS |
| `test_intel_power_monitor` (log mocy) | E1a | przestarzała asercja (etykieta P10.30 „GPU Board Power — …”) | asercja zgodna z kontraktem | PASS |
| `test_intel_start_seed` | E1a | przestarzałe (cache kafelków autorytatywny dyskowo, `user_context`) | kafelek w izolowanym cache współdzielonym + klucz API | PASS |
| `test_intel_telemetry_freeze` ×2 | E1a | przestarzała fixture (kompas hybrydowy wymaga `compass_hybrid_samples`) i literał źródła | fixture + literał `init_worker(..., skip_chart_build=True)` | PASS |
| `test_nvidia_qp_stats` (Pascal) | D3 | przestarzałe (log eksportu opt-in `export_logging_enabled`) | `options["export_logging_enabled"]=True` | **NOT TESTED** (wymaga P400) |
| `test_dynamic_export_backends` g/h | D2 | — | bez zmian | PASS (już przechodziły) |
| `pefile` brak (P400 + UHD 730) | E2a | środowisko + kruchy import | sekcja 4 | naprawione |
| `test_vendor_runtime_isolation::test_intel_runtime_isolated` (P400) | E2a | środowisko (pozostałość `runtime/intel/bin/telem_intel_native.dll`) | `--archive-legacy` | do potwierdzenia na P400 |
| `<GOPRO_HLG_4K>` zakodowana ścieżka (P400/Surface) | E2a | przenośność testów | `tests/media_paths.py` | naprawione |
| D1: synchroniczny `ofstream`, pętle `GetData` bez deadline | D1 | rzeczywiste błędy produkcyjne | naprawione w D1a (`976dbb90`) | — |
| 4× `EndDraw hr=0x88990027` | E2 | funkcja eksperymentalna (GPU HUD) | poza zakresem; ścieżka wyłączona i niepakowana (sekcja 5) | nie dotyczy produkcji |
| `test_auto_telemetry_source_order.py` — błąd kolekcji (`TelemetryOrchestrator`) | wykryte w E3 | **przestarzały test-sierota**: importuje klasę, która nigdy nie istniała w żadnej śledzonej rewizji `src/` (`git log -S` pusty), plik pochodzi z migawki bazowej `08af30a` | nie zmieniono (wymaga przepisania 561 linii pod obecne API — osobne zadanie; nie dodano skip/ignore) | błąd kolekcji, opisany |

Żadna z naprawionych pozycji nie była regresją produkcyjną; nie dodano `skip`/`xfail`.

---

## 7. Pakowanie i licencje

- `build_portable_release.py`, `build_sfx_exe.py`, `build_msix_release.py`, `assemble_dist.py`, `runtime_manifest.json`, workflowy (`nvidia-native-dll.yml`, `build-msix.yml`, `build-pascal-ffmpeg-nvenc13.yml`) używają nazw `sc_h_*` i aktualnych pinów; stare nazwy występują tylko w listach zakazanych/komentarzach historycznych.
- README.md / README_PL.md: link Download na górze zachowany; poprawiono instrukcję NVIDIA (`telem_nvenc_native.dll` → `sc_h_nvenc_native.dll`). Opisy funkcji, kamer (GoPro/DJI/Insta360 Ace Pro/Garmin FIT/GPX), wskaźników, backendów i ograniczeń sprzętowych są aktualne dla wydania 1.18. `APP_VERSION` bez zmian. Nie budowano EXE/ZIP/MSIX.
- Testy pakowania: `test_generic_pascal_portable`, `test_intel_native_distribution`, `test_map_licensing_and_capabilities`, `test_p10_58a_msix_store_compatibility`, `test_runtime_release_provisioning`, `test_sfx_build_reproducibility` — **57 passed**.
- Workflow `nvidia-native-dll.yml` ma w tytule/notatkach wydania historyczny opis „(ac15fed)” / gałąź `fix/nvidia-native-av1-presets` — kosmetyka, bez wpływu na piny; do poprawy przy następnej publikacji DLL.
- `build_msix_release.py` importuje `pefile` wewnątrz funkcji — brak pakietu kończy build błędem (zachowanie pożądane).

### Obowiązki GPL — blokery (bez zmian w tym zadaniu, LGPL P10.58B nietknięte)
1. **Brak pliku licencji projektu** (`LICENSE`/`COPYING`) w repozytorium publicznym ani w pakiecie — przy dystrybucji z GPL-owymi komponentami w procesie (libmpv) i GPLv3 FFmpeg dynamicznie linkowanym przez `sc_h_d3d11_generic.dll`/`sc_h_intel_native.dll` licencja całości musi być określona.
2. **Tekst GPLv3/GPLv2 nie trafia do pakietu**: `build_portable_release.py` zapisuje tylko `THIRD_PARTY_NOTICES.txt` (z ofertą źródeł) i `runtime/*/licenses/README.txt`; pełne teksty (`COPYING.GPLv3`, x265 `COPYING`) leżą lokalnie w `runtime/generic/redistribution/licenses`, który jest **nieśledzony przez Git** i nie jest kopiowany do pakietu.
3. **Oferta kodu źródłowego** wskazuje zewnętrzne strony (gyan.dev, ffmpeg.org) — dla GPLv3 wymagane jest udostępnienie odpowiadającego źródła konkretnych binariów (np. archiwum źródeł przy wydaniu).
4. Wcześniej zidentyfikowane w `packaging/microsoft_store/LICENSING_AND_COMPLIANCE_AUDIT.md`: GPL `libmpv-2.dll` w procesie GUI, GPLv3 FFmpeg shared DLL, kodeki patentowe x264/x265 — nadal otwarte (decyzja LGPL vs GPL poza zakresem).

---

## 8. Walidacja

### Testy regresyjne (ukierunkowane)
27 modułów powiązanych z E3 i z wcześniejszymi niepowodzeniami (każdy w osobnym procesie): **228 passed, 8 skipped, 1 failed, 6 errors**.
- `1 failed`: `test_nvidia_qp_stats.py::test_qp_struct_abi_and_zero_state` — `NvidiaDllSelectionError: Nie wykryto karty NVIDIA` (sprzęt; test nie był modyfikowany; zmodyfikowany test Pascal QP = skip bez P400) → **NOT TESTED**.
- `6 errors`: `test_socket_ssl_safety.py` — brak `cryptography` na stanowisku (zamierzony czytelny FAIL zamiast przerwania kolekcji).
- `test_p10_53e_generic_sdr10.py` w audycie: 1 failed wyłącznie przez flagę runnera `-p no:cacheprovider` (test używa `config.cache`); ponowione bez flagi: **30 passed**.
- Wcześniej padające moduły (sekcja 6) przechodzą: flush ABOVE 6, AMD lifecycle 4+2 skip, Intel AV1 6, map broker 3, power monitor 12, start seed 2, telemetry freeze 8, E1 6, E2 14, E3 18, single-pass/DLL isolation 15+1 skip, vendor isolation 15, dynamic backends 17+2 skip.

### Pełny audyt zestawu testów (każdy moduł w osobnym procesie, limit 300 s, zabicie drzewa procesów)
- 487 modułów, 25.3 min, kod 0 runnera, **0 timeoutów**, po zakończeniu 0 procesów `python*/ffmpeg*/ffprobe*/mpv*`.
- Suma: **4300 passed, 128 failed, 15 errors, 169 skipped**; 65 modułów nie-OK (w tym `test_p10_53e` — artefakt flagi runnera, patrz wyżej).
- **Żaden niepowodzący moduł nie zależy od zmian E3** (`src/` bez zmian; żaden nie importuje `media_paths`, `provision_runtime`, `runtime_dist_check`); jedyne zmodyfikowane w E3 moduły wśród nich (`test_nvidia_qp_stats`, `test_socket_ssl_safety`) padają wyłącznie z powodu sprzętu/środowiska. Wszystkie pozostałe są **istniejące wcześniej**:
  - *Przestarzałe testy / nieistniejące API (stale)* — m.in. `test_auto_telemetry_source_order` (`TelemetryOrchestrator`), `test_dji_action2_none_fix` (`is_dji`, `ensure_telemetry_manager`), `test_etap10k*`, `test_etap6b/6e`, `test_etap8p_b/8q`, `test_gui_etap4a1_indicator_interaction`, `test_indicator_drag`, `test_indicator_config_parity`, `test_chart_rendering`, `test_gpmf_cache`, `test_solar_pct`, `test_solar_bar_title_clean`, `test_storage_export_correctness`, `test_lean_ready_completion`, `test_export_hud_report_backends`, `test_gui_logic_degree_export_settings_cleanup`, `test_rt_quality_display`, `test_amd_native_etap5b`, `test_golden_parity_etap4`, `test_mp4_inspector`, `test_p10_54g_cuda_notice_and_version`, `test_power_final_snapshot`, `test_qp_post_export_and_progress`, `test_export_gpmf_and_qp_summary` (brak katalogu eksportu w fixture), `test_indicator_control_surface_ab` (fixture `name`); `test_fit_registration.py` i `test_widgets.py` są na liście `collect_ignore` w `tests/conftest.py` (błąd tylko przy jawnym wywołaniu pliku).
  - *Brak lokalnych mediów/golden* — `test_etap10k3_fit_speed` (`Video/GX*.json`), `test_cpu_golden_p04` (golden w `Raporty/CPU_P…`), `test_export_independence_stress`, `test_render_no_legacy_json` (ffprobe na nieistniejącym pliku).
  - *Brak sprzętu* — `test_intel_multirect_addressing`, `test_intel_native_7f/7g/7k`, `test_intel_qsv_export_power` (Intel), `test_nvidia_p400_native_integration`, `test_nvidia_qp_stats` (NVIDIA).
  - *Eksperymentalne GPU HUD (nieśledzone pliki lokalne)* — `test_generic_gpu_hud_gauge_battery`, `test_generic_gpu_hud_prototype` (`NameError: pytest`).
  - *Do analizy (możliwe zależności czasowe/środowiskowe, nie związane z E3)* — `test_activity_ux_timeline`, `test_amd_decode_gui_switch`, `test_amd_final_temperature_parity`, `test_auto_telemetry_preflight_suite`, `test_autofit_no_gps_recovery`, `test_gopro_battery_startup`, `test_gpmf_timing`, `test_gui_freeze_dummy_cache_safety`, `test_icon_font_gauge_fixes`, `test_interpolation`, `test_map_render_cache_coverage`, `test_prepare_on_load_contract`, `test_preview_map_rebuild_fix`, `test_real_gui_startup_and_child_hash`, `test_render_tab_controls_cleanup`, `test_render_tab_geometry_stability`, `test_skip_pauses_parity`, `test_telemetry_states_rate_aware`, `test_telemetry_status_transitions`, `test_v114_load_performance`.
- Wcześniejsze raporty nie zawierały pełnego przebiegu zestawu, więc nie ma bazowej liczby do porównania; rekomendowane osobne zadanie porządkowe długu testowego (P10.59F lub dalej).

### Eksporty 60 klatek (kanoniczny harness `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py`)
Para kanoniczna `Video/GX020079.MP4` + `GX020079.fit` z `BENCHMARKS.md` **nie jest dostępna** na tym stanowisku → użyto pary zastępczej **(niekanonicznej)** `<GOPRO_HLG_4K>` + FIT tej samej jazdy (para zdefiniowana w historii testów, nie dobierana po nazwie). HUD aktywny (layout użytkownika), podgląd GPU ON, bitrate 40M, rozdzielczość źródłowa, rotacja auto.

| | AMD Native | Generic D3D11 |
|---|---|---|
| Kod wyjścia harnessu / supervisora | 0 / 0 | 0 / 0 |
| `actual_backend` / `actual_encoder` / `actual_adapter` / `fallback_reason` | `amd` / `amd` / AMD Radeon (TM) Graphics / `none` | `generic_d3d11` / `amf_native` / AMD Radeon (TM) Graphics / `none` |
| RC | `rc=VBR target=40000000 peak=60000000`, `live_mux=yes` | `PEAK_CONSTRAINED_VBR target=40000 max=50000 vbv=80000 kbit` |
| Wideo | HEVC Main 10, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, 3840×2160, 60 kl. | identycznie, 60 kl. |
| Źródło | HEVC Main 10 HLG BT.2020, rotacja −180° | — |
| Audio | AAC LC 48 kHz 2ch, 94 pakiety, 2.005333 s (LIVE MUX, `aac_pipe_copy`) | AAC LC 48 kHz 2ch, 93 pakiety (LIVE MUX `audio=copy`) |
| PTS/DTS | wideo 60 pakietów i audio: DTS ściśle rosnące, PTS unikalne, brak braków | jw. |
| Pełny dekod `ffmpeg -xerror -f null` | rc=0, brak błędów | rc=0, brak błędów |
| Pośrednie pliki audio w katalogu wyjścia | brak | brak |
| QP | 13–27, śr. 23.47 (60 próbek) | 13–28, śr. 23.37 (60 próbek) |
| FPS potoku / efektywny sesji | 23.2 / 9.1 | 15.9 (aktywny potok 34.9) / 10.1 |
| Moc GPU (ADLX GPUPower) | śr. 30.2 W, 0.047 Wh | śr. 32.8 W, 0.028 Wh |
| Wizualnie (klatka 59, skala 1080p) | HUD kompletny, orientacja poprawna, kolory HLG poprawne, czerwona kropka prędkościomierza z obrysem | jw.; AMD vs Generic MAE 1.76 (różnice treści wideo/kompresji), układ HUD identyczny |
| Procesy potomne po teście | `render_worker_alive_at_end=False` | jw. |

Obserwacja (istniejąca wcześniej, kod `src/` niezmieniony): końcowe okno Generic nie pokazuje „Średnie QP”, chociaż statystyki natywne mają `qp_min/qp_max/qp_sum` — `avg_qp` nie jest wyliczane dla ścieżki Generic. Kandydat do P10.59F.

### Raporty E2a z innych stanowisk
- **Surface (i7-1265U, Iris Xe):** E2a **PASS** (Generic + Intel Native; obrys 1/1/2/4 px potwierdzony pomiarem RGBA).
- **Quadro P400 + UHD 730:** E2a **PARTIAL** (sprzęt PASS; środowisko: brak `pefile`, pozostałość `telem_intel_native.dll`, zakodowana ścieżka mediów — wszystkie trzy zaadresowane w E3, wymagają ponownego uruchomienia).
- **RTX 5070 Ti:** brak raportu E2a — **PENDING**. Nie deklaruje się pełnej gotowości wielostanowiskowej.

---

## 9. Instrukcje dla Surface i stanowiska P400 + UHD 730

```powershell
cd <REPO_ROOT>
git status -sb
git fetch origin
git merge --ff-only origin/main
py -3.14 -m pip install "pefile>=2023.2.7" "cryptography>=42"
py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,app
```

Jeśli `--check` wypisze `[legacy] ARCHIVABLE …`, archiwizacja kontrolowana (przenosi tylko rozpoznane pliki, nic nie usuwa; katalog poza repo):

```powershell
py -3.14 tools/provision_runtime.py --no-download --vendors common,amd,intel,nvidia,generic,app --archive-legacy --archive-dir <ARCHIVE_ROOT>
```

Pozycje `KEPT` (nieznane binaria, w użyciu, śledzone) zostają — zamknąć aplikację/procesy Python i uruchomić ponownie; nieznanych plików nie usuwać ręcznie bez analizy. Media testowe (bez kopiowania plików):

```powershell
$env:SC_H_TEST_MEDIA_HLG = "<ścieżka do klipu GoPro HLG>"
$env:SC_H_TEST_MEDIA_HLG_FIT = "<FIT tej samej jazdy>"
```

Ponowne uruchomienie tylko testów, które wcześniej zawiodły:
- P400 + UHD 730: `py -3.14 -m pytest -q tests/test_p10_59e2_generic_d3d11_rename_and_env.py tests/test_vendor_runtime_isolation.py tests/test_single_pass_gpmf_and_dll_isolation.py tests/test_nvidia_qp_stats.py tests/test_p10_59e3_legacy_runtime_archive.py`
- Surface: `py -3.14 -m pytest -q tests/test_p10_59e1_intel_native_rename_and_env.py tests/test_p10_59e2_generic_d3d11_rename_and_env.py tests/test_intel_av1_quantizer.py tests/test_intel_map_broker.py tests/test_intel_power_monitor.py tests/test_intel_start_seed.py tests/test_intel_telemetry_freeze.py tests/test_single_pass_gpmf_and_dll_isolation.py tests/test_p10_59e3_legacy_runtime_archive.py`
- RTX 5070 Ti: walidacja E2a (Generic + NVIDIA Modern) jest nadal wymagana.

---

## 10. Zmienione pliki

Commit `3e09054` (25 plików, +976/−79): `tools/provision_runtime.py`, `tools/runtime_dist_check.py`, `tests/media_paths.py` (nowy), `tests/test_p10_59e3_legacy_runtime_archive.py` (nowy), `tests/test_compass_real_scenarios_a_to_h.py`, `tests/test_etap8s_flush_batching.py`, `tests/test_export_lifecycle_p1_fixes.py`, `tests/test_export_queue_gui_real_run.py`, `tests/test_hud_loading_real_gate.py`, `tests/test_intel_av1_quantizer.py`, `tests/test_intel_map_broker.py`, `tests/test_intel_power_monitor.py`, `tests/test_intel_start_seed.py`, `tests/test_intel_telemetry_freeze.py`, `tests/test_master_p1_acceptance.py`, `tests/test_nvidia_qp_stats.py`, `tests/test_p10_59e1_intel_native_rename_and_env.py`, `tests/test_p10_59e2_generic_d3d11_rename_and_env.py`, `tests/test_single_pass_gpmf_and_dll_isolation.py`, `tests/test_socket_ssl_safety.py`, `docs/GENERIC_D3D11_BUILD.md`, `README.md`, `README_PL.md`, `BENCHMARKS.md`, `pyproject.toml`.

Nie zmieniono: `src/`, DLL/PYD, manifestów runtime, `APP_VERSION`, `def_layout.json`, konfiguracji prywatnej, mediów. Wcześniejsze niezatwierdzone usunięcia w working tree pozostawiono bez zmian. Artefakty lokalne (nieśledzone): `Raporty/P10_59E3_EXPORTS/` (eksporty i logi).

---

## 11. Ograniczenia i ryzyko regresji

- Brak sprzętu NVIDIA i Intel na tym stanowisku: testy NVIDIA (Modern, Pascal), Intel QSV i Generic na NVENC/QSV — **NOT TESTED** tutaj.
- `cryptography` nie jest zainstalowane na tym stanowisku (nie instalowano pakietów z sieci w ramach zadania): 6 testów TLS w `test_socket_ssl_safety.py` kończy się czytelnym FAIL.
- Archiwizacja legacy działa tylko na Windows dla wykrywania „w użyciu” (inne systemy: `cannot verify` → nie archiwizuje). Tabela znanych skrótów obejmuje buildy przypięte historycznie i znalezione w backupach; inne lokalne buildy pozostaną `KEPT (unknown binary)` — zachowanie zamierzone.
- Zmiana `runtime_dist_check.verify_dist` (brak `pefile` = problem) może zablokować `assemble_dist.py` na maszynie bez `pefile` — zamierzone (bramka release).
- Ryzyko regresji produkcyjnej: niskie — `src/` niezmieniony; zmiany w narzędziach provisioningu (domyślnie tylko raport), testach i dokumentacji.

---

## 12. Gotowość do P10.59F

**P10.59F: WARUNKOWO GOTOWE (NOT READY do pełnej deklaracji wielostanowiskowej).**

Gotowe: migracja SC_H wszystkich 7 bibliotek z niezmienionymi pinami; kontrolowana archiwizacja legacy; bramki dystrybucji (nazwy/treść legacy, niepomijalny `pefile`); przenośne media testowe; klasyfikacja nazewnictwa; eksporty AMD Native i Generic 60 kl. bez fallbacku, z LIVE MUX i poprawnym HLG.

Warunki przed P10.59F:
1. RTX 5070 Ti: walidacja E2a (Generic + NVIDIA Modern) — **PENDING**.
2. stanowisko P400 + UHD 730 i Surface: aktualizacja do `3e09054`, `pip install pefile cryptography`, `--check` / `--archive-legacy`, ponowne uruchomienie testów z sekcji 9.
3. Decyzja licencyjna (sekcja 7: brak LICENSE projektu, brak tekstów GPL w pakiecie, oferta źródeł) przed kolejnym publicznym wydaniem binarnym.
4. Zalecane w P10.59F: przestarzałe narzędzia K7, dług testowy z pełnego audytu, `avg_qp` dla Generic w oknie podsumowania, ścieżka `SportCamHUD-intel` w `tests/conftest.py`.
