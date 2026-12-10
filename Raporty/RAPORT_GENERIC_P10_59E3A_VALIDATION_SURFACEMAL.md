# SportCamHUD — P10.59E3a: domknięcie walidacji stanowiska Surface Iris Xe (`SURFACEMAL`)

- **Data:** 2026-12-10
- **Stanowisko:** `SURFACEMAL` — `12th Gen Intel(R) Core(TM) i7-1265U` (10C/12T), `Intel(R) Iris(R) Xe Graphics` (`PCI\VEN_8086&DEV_46A8`, sterownik `32.0.101.7085`, `2026-03-03`), Windows 11 Pro (`10.0.26300`, Build `26300`), Python `3.14.8` x64
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / aktualny commit:** `main` (`e2a313c` → fast-forward do `3e09054c219132ca0a075d642a2c88d38f10a49d`, zgodny z `origin/main` i minimalnym wymaganym commitem `P10.59E3`)
- **Raporty referencyjne:** `<REPORTS_REPO>\Raporty\RAPORT_GENERIC_P10_59E3_FINAL_SC_H_AUDIT.md`, `<REPORTS_REPO>\Raporty\RAPORT_GENERIC_P10_59E2A_VALIDATION_SURFACE.md`
- **Status końcowy:** **PASS** *(wszystkie 11 modułów testowych — 4 wspólne i 7 stanowiskowych Surface — zaliczone: **112/112 passed, 0 failed, 0 skipped**; 6 historycznych bibliotek `telem_*` kontrolowanie przeniesionych przez `--archive-legacy` i zweryfikowanych w `archive_manifest.json`; `0` plików `KEPT`; 7/7 pinów DLL/PYD zgodnych)*

---

## 1. Zabezpieczenie danych, aktualizacja repozytorium i zależności testowe

1. **Kopia zapasowa przed pracami:** `<BACKUP_ROOT>` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD\{session,logs,remote_telemetry}`, `def_layout.json`, `presets/`, `git_status.txt`, `HEAD.txt`). Żaden istniejący backup nie został nadpisany.
2. **Aktualizacja `main` przez fast-forward:** `git fetch origin --prune` + `git merge --ff-only origin/main` (`e2a313c` → `3e09054c219132ca0a075d642a2c88d38f10a49d`). Nie użyto `git reset --hard` ani `git clean`; nie modyfikowano kodu, testów, manifestów ani bibliotek.
3. **Zależności testowe (Python 3.14.8):**
   `py -3.14 -m pip install "pefile>=2023.2.7" "cryptography>=42"`
   - `pefile`: `2024.8.26` (obecne)
   - `cryptography`: `50.0.2` (obecne; `cffi 2.1.1`, `pycparser 3.12`)
4. **Weryfikacja nienaruszalności danych użytkownika po wszystkich testach (SHA-256 vs stan przed aktualizacją):**
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `58501624D69751614360B2CEB3BED9D08051403BC81D397BD2A0E8A8CDB78E63` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `341D05DAA99E5BBF32D7112BD8A209DAE5A42BCC80FEF07A166AF9A558916C81` (**UNCHANGED**)
   - `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`: `7209D11AD7228969D6B325F873816FF1AA687F1E6D39CEB29A366EE600F3DC75` (**UNCHANGED**)
   - `def_layout.json`: `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3` (**UNCHANGED**)

---

## 2. Runtime, kontrolowana archiwizacja legacy i zgodność 7 pinów

1. **Procesy przed provisioningiem:** brak aktywnych procesów `SportCam*`, `ffmpeg*`, `ffprobe*`, `mpv*`.
2. **Synchronizacja i kontrola wstępna:**
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`).
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`; opcjonalne wpisy `runtime/amd/bin/libwinpthread-1.dll`, `runtime/intel/bin/avdevice-63.dll`, `runtime/intel/bin/avfilter-12.dll` oznaczone jako `MISSING`, wymagane wszystkie obecne; wykryto `6` plików `[legacy] ARCHIVABLE`).
3. **Kontrolowana archiwizacja legacy (`--archive-legacy`):**
   - `py -3.14 tools/provision_runtime.py --no-download --vendors common,amd,intel,nvidia,generic,generic_pascal,app --archive-legacy` → `legacy archive: 6 moved`, `provision: OK` (`rc=0`).
   - **Katalog archiwum:** `<ARCHIVE_ROOT>`
   - **Manifest:** `<ARCHIVE_ROOT>\archive_manifest.json` (`schema: sportcamhud_legacy_runtime_archive_v1`, `repository_commit: 3e09054c219132ca0a075d642a2c88d38f10a49d`, `6` wpisów w `files`, `"kept": []`). Wszystkie 6 przeniesionych plików zweryfikowano na dysku w archiwum — ich sumy SHA-256 zgadzają się z manifestem.

### Zarchiwizowane biblioteki legacy (6 plików)

| Oryginalna ścieżka w repozytorium | Rozmiar | SHA-256 pliku legacy | Zamiennik (`sc_h_*`) | Status |
|---|---|---|---|---|
| `runtime/amd/bin/telem_amd_native.dll` | `313 344 B` | `b3004eec457a08643b5b41d8e630bbce1429e2f52bdc215b74e3282fd38f6272` | `runtime/amd/bin/sc_h_amd_native.dll` (`976dbb90...`) | `archived` |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `685 568 B` | `178ad2de77afa72a065bac0b41e9d1dee48080ce8b216b91e33f34a433101f98` | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` (`b22f539d...`) | `archived` |
| `runtime/generic/bin/telem_d3d11_generic.dll` | `110 592 B` | `12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495` | `runtime/generic/bin/sc_h_d3d11_generic.dll` (`8bb2a2a8...`) | `archived` |
| `runtime/generic/bin/telem_trackup_rotate.dll` | `15 872 B` | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` | `runtime/generic/bin/sc_h_trackup_rotate.dll` (`9a521957...`) | `archived` |
| `runtime/nvidia/bin/telem_nvenc_native.dll` | `4 028 460 B` | `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a` | `runtime/nvidia/bin/sc_h_nvenc_native.dll` (`13b67e50...`) | `archived` |
| `runtime/nvidia/bin/telem_nvenc_p400.dll` | `1 778 688 B` | `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8` | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` (`f0ff449e...`) | `archived` |

- **Pliki pozostawione jako `KEPT`:** brak (`0`).
- **Ponowna kontrola (`--check` po archiwizacji):** `provision: OK` (`rc=0`), `0` wpisów `[legacy]`.

### Zgodność siedmiu pinów DLL/PYD (`runtime/` vs `runtime/runtime_manifest.json`)

| Biblioteka | Ścieżka w `runtime/` | Rozmiar | SHA-256 na dysku | Oczekiwany prefiks | Status |
|---|---|---|---|---|---|
| AMD | `runtime/amd/bin/sc_h_amd_native.dll` | `323 584 B` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | `976dbb90` | **MATCH** |
| GPMF | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `685 568 B` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | `b22f539d` | **MATCH** |
| TrackUp | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `15 872 B` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | `9a521957` | **MATCH** |
| NVIDIA Modern | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `4 033 478 B` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | `13b67e50` | **MATCH** |
| NVIDIA Pascal | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `1 780 736 B` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | `f0ff449e` | **MATCH** |
| Intel Native | `runtime/intel/bin/sc_h_intel_native.dll` | `283 136 B` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | `7110b6c8` | **MATCH** |
| Generic D3D11 | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `116 736 B` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | `8bb2a2a8` | **MATCH** |

---

## 3. Wyniki testów wspólnych i stanowiskowych (Surface Iris Xe)

Każdy moduł uruchomiono w osobnym procesie `py -3.14 -m pytest -v`. Dla testów stanowiskowych ustawiono jawnie dopasowaną parę mediów z tej samej jazdy:
- `SC_H_TEST_MEDIA_HLG = <HLG_VIDEO>`
- `SC_H_TEST_MEDIA_HLG_FIT = <HLG_FIT>`

### Testy wspólne (4 moduły)

| Moduł | Wynik | Czas | Kod wyjścia | Uwagi |
|---|---|---|---|---|
| `tests/test_p10_59e2_generic_d3d11_rename_and_env.py` | **14 passed** | `11.96 s` | `0` | ABI v2, 17 eksportów `sc_h_generic_*`, kolejność `SC_H_*`, geometria, QP |
| `tests/test_p10_59e3_legacy_runtime_archive.py` | **18 passed** | `4.39 s` | `0` | klasyfikacja legacy/KEPT, `archive_manifest.json`, `runtime_dist_check`, media |
| `tests/test_vendor_runtime_isolation.py` | **15 passed** | `2.90 s` | `0` | izolacja AMD/Intel/NVIDIA/common oraz kontrakty loaderów |
| `tests/test_socket_ssl_safety.py` | **12 passed** | `9.58 s` | `0` | 6 testów TLS z `cryptography 50.0.2` oraz 6 pozostałych testów sieciowych |

### Testy stanowiskowe Surface (7 modułów)

| Moduł | Wynik | Czas | Kod wyjścia | Uwagi |
|---|---|---|---|---|
| `tests/test_p10_59e1_intel_native_rename_and_env.py` | **6 passed** | `1.14 s` | `0` | `sc_h_intel_native.dll` eksporty 38+4, ABI, `SC_H_*`, geometria, blokada legacy |
| `tests/test_intel_av1_quantizer.py` | **6 passed** | `0.87 s` | `0` | kontrakt QP/AV1 P10.54F i kompatybilność kolejki |
| `tests/test_intel_map_broker.py` | **3 passed** | `2.45 s` | `0` | deduplikacja workerów, obsługa błędów i limitów |
| `tests/test_intel_power_monitor.py` | **12 passed** | `1.96 s` | `0` | etykieta CPU, Intel Level Zero bez admina, domeny mocy, logi |
| `tests/test_intel_start_seed.py` | **2 passed** | `1.17 s` | `0` | przekazywanie seeda i weryfikacja poświadczeń |
| `tests/test_intel_telemetry_freeze.py` | **8 passed** | `1.80 s` | `0` | inicjalizacja cache kompasu/pochylenia i budowa progresywna |
| `tests/test_single_pass_gpmf_and_dll_isolation.py` | **16 passed** | `23.22 s` | `0` | `single-pass` GPMF, scenariusze izolacji DLL wszystkich vendorów, eksporty 60 kl. Intel QSV i Generic D3D11 (`hevc_qsv` HLG/BT.2020 10-bit `p010le`) |

**Podsumowanie:** **112 passed, 0 failed, 0 skipped** (59 wspólnych + 53 stanowiskowych Surface).

---

## 4. Kontrola ograniczeń i procesów potomnych

- Nie uruchamiano pełnego `pytest`, benchmarków ani nie powtarzano zakończonych eksportów walidacji E2a.
- Nie zmieniano kodu, testów, manifestów, DLL/PYD, FFmpeg, MPV, `telemetry_parser`, EXE, MSIX ani LGPL; nie dodano żadnego `skip` ani `xfail`.
- Kontrola procesów po zakończeniu testów (`SportCam*`, `TeleM*`, `ffmpeg*`, `ffprobe*`, `mpv*`): `0` aktywnych procesów potomnych.
- Brak pośrednich plików audio.
