# SportCamHUD — P10.59E3a: domknięcie walidacji stanowiska AMD 7730U (`GMCTECR7`)

- **Data:** 2026-12-10
- **Stanowisko:** `GMCTECR7` — `AMD Ryzen 7 7730U with Radeon Graphics`, `AMD Radeon (TM) Graphics` (`PCI\VEN_1002&DEV_15E7`, sterownik `31.0.21925.1001`), Windows 11 Pro (`10.0.26300`, Build `26300`), Python `3.14.7` x64
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / aktualny commit:** `main` (`3e09054c219132ca0a075d642a2c88d38f10a49d`, zgodny z `origin/main` i wymaganym minimalnym commitem `P10.59E3`)
- **Raporty referencyjne:** `<REPORTS_REPO>\Raporty\RAPORT_GENERIC_P10_59E3_FINAL_SC_H_AUDIT.md`, `<REPORTS_REPO>\Raporty\RAPORT_GENERIC_P10_59E2_GENERIC_D3D11_RENAME.md`
- **Status końcowy:** **PASS** *(wszystkie testy wspólne i stanowiskowe AMD 7730U zaliczone: 116/116 testów pytest PASS, w tym 6 wcześniej niezaliczonych testów TLS po instalacji `cryptography`; 7/7 pinów DLL/PYD zgodnych; 0 plików legacy do archiwizacji, 0 plików KEPT)*

---

## 1. Zabezpieczenie danych, aktualizacja repozytorium i zależności testowe

1. **Kopia zapasowa przed pracami:** `<BACKUP_ROOT>` (kopia `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD` z wyłączeniem `cache` i `updates`, `presets/`, `def_layout.json`, `git_status.txt`, `git_worktree.diff`, `HEAD.txt`). Żaden wcześniejszy backup nie został nadpisany.
2. **Aktualizacja `main` przez fast-forward:** `git fetch origin` oraz `git merge --ff-only origin/main` → `Already up to date` na `3e09054c219132ca0a075d642a2c88d38f10a49d`. Nie użyto `git reset --hard` ani `git clean`; nie modyfikowano kodu, testów, manifestów ani bibliotek.
3. **Zależności testowe (Python 3.14.7):**
   `py -3.14 -m pip install "pefile>=2023.2.7" "cryptography>=42"`
   - `pefile`: `2024.8.26` (już obecne)
   - `cryptography`: `51.0.1` (zainstalowano pomyślnie)
4. **Weryfikacja nienaruszalności danych użytkownika (SHA-256 vs stan przed testami):**
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `B069E6861C3683CFC4CC1F4E45EED9B99E56CF0E752F7FC35AC0629F03CE89E5` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `737DD56FF10E9D7EB8F03FBA2E1143E610D70F37D0F03D2FAB5A53FD0B001AD7` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`: `47A7A28DE590AF6E5A3B5466B06D3276564F29837B85B857A179FFB8F67AD5ED` (**UNCHANGED**)
   - `def_layout.json`: `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3` (**UNCHANGED**)

---

## 2. Runtime, kontrolowana archiwizacja legacy i zgodność 7 pinów

1. **Procesy przed provisioningiem:** brak aktywnych procesów `SportCam*`, `TeleM*`, `python*`, `ffmpeg*`, `ffprobe*`, `mpv*`.
2. **Synchronizacja i kontrola runtime:**
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`).
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`; opcjonalne wpisy `runtime/intel/bin/avdevice-63.dll` oraz `runtime/intel/bin/avfilter-12.dll` oznaczone jako `MISSING`, brak pozycji `[legacy]`).
3. **Kontrolowana archiwizacja legacy:**
   - `py -3.14 tools/provision_runtime.py --no-download --vendors common,amd,intel,nvidia,generic,generic_pascal,app --archive-legacy` → `legacy archive: nothing to archive`, `provision: OK` (`rc=0`).
   - **Zarchiwizowane biblioteki:** brak (`0` — biblioteki `telem_*` zostały już usunięte z `runtime/` na tym stanowisku w P10.59E2/E3; nie wygenerowano nowego `archive_manifest.json` na dysku, natomiast logika tworzenia i weryfikacji `archive_manifest.json` przeszła 18/18 testów jednostkowych w `tests/test_p10_59e3_legacy_runtime_archive.py`).
   - **Pliki pozostawione jako `KEPT`:** brak (`0`).
   - **Ponowna kontrola (`--check`):** `provision: OK` (`rc=0`).

### Zgodność siedmiu pinów DLL/PYD (`runtime/` vs `runtime/runtime_manifest.json`)

| Biblioteka | Ścieżka w `runtime/` | Rozmiar | SHA-256 na dysku | Oczekiwany prefiks | Status |
|---|---|---|---|---|---|
| AMD Native | `runtime/amd/bin/sc_h_amd_native.dll` | `323 584 B` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | `976dbb90` | **MATCH** |
| GPMF | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `685 568 B` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | `b22f539d` | **MATCH** |
| TrackUp | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `15 872 B` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | `9a521957` | **MATCH** |
| NVIDIA Modern | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `4 033 478 B` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | `13b67e50` | **MATCH** |
| NVIDIA Pascal | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `1 780 736 B` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | `f0ff449e` | **MATCH** |
| Intel Native | `runtime/intel/bin/sc_h_intel_native.dll` | `283 136 B` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | `7110b6c8` | **MATCH** |
| Generic D3D11 | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `116 736 B` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | `8bb2a2a8` | **MATCH** |

---

## 3. Wyniki testów wspólnych i stanowiskowych (AMD 7730U)

### Testy wspólne (4 moduły)

| Moduł | Wynik | Czas | Kod wyjścia | Uwagi |
|---|---|---|---|---|
| `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` | **14 passed** | `9.98 s` | `0` | ABI v2, 17 eksportów `sc_h_generic_*`, dziedziczenie `SC_H_*`, geometria, QP |
| `tests/test_p10_59e3_legacy_runtime_archive.py` | **18 passed** | `3.25 s` | `0` | klasyfikacja legacy/KEPT, `archive_manifest.json`, `runtime_dist_check`, media |
| `tests/test_vendor_runtime_isolation.py` | **15 passed** | `2.15 s` | `0` | izolacja AMD/Intel/NVIDIA/common i kontrakty loaderów |
| `tests/test_socket_ssl_safety.py` | **12 passed** | `9.52 s` | `0` | zaliczone wszystkie 6 wcześniej brakujących testów TLS z `cryptography 51.0.1` oraz 6 testów pozostałych |

### Zgodność narzędzi provisioningu i dystrybucji (stanowisko AMD 7730U)

| Test / narzędzie | Wynik | Czas | Uwagi |
|---|---|---|---|
| `tests/test_runtime_release_provisioning.py` | **6 passed** | — | piny wydań i provisioning offline/online |
| `tests/test_generic_pascal_portable.py` | **12 passed** | — | manifesty FFmpeg (`default` i `pascal`) i pakowanie |
| `tests/test_intel_native_distribution.py` | **20 passed** | — | manifest, detekcja martwych backupów, `verify_dist` |
| `tests/test_map_licensing_and_capabilities.py` | **10 passed** | — | polityka map, szyfrowanie i cache |
| `tests/test_p10_58a_msix_store_compatibility.py` | **7 passed** | — | izolacja ścieżek i manifest MSIX |
| `tests/test_sfx_build_reproducibility.py` | **2 passed** | — | reprodukowalność i odrzucanie manipulacji SFX |
| **Razem (6 modułów pakowania/dystrybucji)** | **57 passed** | `3.87 s` | `rc=0` |
| Zgodność tablic `tools/build_portable_release.py` | **OK** | — | `RUNTIME_MANIFEST_SHA256` (18), `EXPECTED_SHA256` (2), `GENERIC_NATIVE_SHA256` (2): `0` rozbieżności, `0` kolizji z `FORBIDDEN_SHA256` (11) |
| `tools/runtime_dist_check.py <REPO_ROOT> --load-intel` | **runtime OK** (`rc=1` dla artefaktów roboczych repo) | `16 s` | `manifest_files_checked=26` bez błędów w `runtime/`, `intel_load`: `loaded=true, missing_exports=[]`; `633` zgłoszeń dotyczy wyłącznie niepakowanych artefaktów roboczych poza aktywnym `runtime/` (`dist/release-1.18.0/`, `.pytest_cache/`, `Raporty/*.bak`, `src/native/.../*.golden-5R`) |

---

## 4. Kontrola ograniczeń i procesów potomnych

- Nie uruchamiano pełnego `pytest`, benchmarków ani nie powtarzano zakończonych eksportów z P10.59E2/E3.
- Nie zmieniano kodu, testów, manifestów, DLL/PYD, FFmpeg, MPV, `telemetry_parser`, EXE, MSIX ani LGPL; nie dodano żadnego `skip` ani `xfail`.
- Kontrola procesów po zakończeniu testów (`Win32_Process` dla `SportCam*`, `TeleM*`, `python*`, `ffmpeg*`, `ffprobe*`, `mpv*`): `0` procesów potomnych.
- Brak pośrednich plików audio.
