# SportCamHUD 1.19.0 (przygotowanie runtime 1.19.1) — P10.59L10f: finalna integracja skalera i paczki runtime Generic

- **Data:** 2026-12-16
- **Status końcowy:** **`PASS`** (lokalna integracja zakończona; brakujące bramki sprzętowe nie występują — raport `L10e1` z `DELLUCK` jest obecny ze statusem `GO` / `PASS`, a walidacja Iris Xe pominięta decyzją właściciela)
- **Baza publiczna (`origin/main` / `1.19.0`):** `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd`
- **Commit bazowy L10b:** `8ddd9251c45e62638e585a977096b885bbb52648`
- **Nowy lokalny commit integracyjny (`main`):** `2df70fb68b956a1b37ac58663867b6ef693e720f` (`P10.59L10f: finalize box_lanczos GPU policy, 1.19.1 runtime provenance, and updater fixes`; **`main` NIE wypchnięty**, `APP_VERSION = '1.19.0'` zachowane)
- **Przetestowana DLL Generic (`runtime/generic/bin/sc_h_d3d11_generic.dll`):**
  - Rozmiar: `120320` B (bez przebudowy, C++ i shadery nietknięte)
  - SHA-256: `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
  - ABI: `2`, 17 eksportów `sc_h_generic_*`, `color_caps=0x0F`, `sc_h_generic_verify_libav_abi() == 0`

---

## 1. Przegląd raportów wejściowych i stan bramek walidacyjnych

Przeanalizowano komplet raportów z `origin/reports` i katalogu lokalnego:
- **L10c (`AMD gfx90c`, `0x1002:0x15e7`):** `GO` (`PASS`) — `+38.6%` steady FPS (`37.78 → 52.38 FPS`), `SSIM >= 0.9981` SDR / `0.9991` HLG, brak regresji `1080p → 480p` / `4K → 1080p` (`+10.1%`).
- **L10d (`transfer do DELLUCK`):** `PASS` — paczka standalone zweryfikowana na `origin/reports` (`9bb32bc`).
- **L10e (`DELLUCK`: Quadro P400 `0x10DE:0x1CB3` + Intel UHD 730 `0x8086:0x4692`):** `GO` (`PASS`) — wymuszone `box_lanczos` dało `+28.9%..+29.3%` na P400 i `+44.9%..+51.3%` na UHD 730 przy `SSIM >= 0.99999`, poprawnym HLG 10-bit i `LIVE MUX exit=0`.
- **L10e1 (`DELLUCK` regresja A/B `lanczos` stara `8bb2a2a8` vs nowa `8cd36776`):** `GO` (`PASS`, commit `6a13f36` na `origin/reports`) — różnice pre-encode `max_diff = 1 LSB`, `SSIM >= 0.999905`, brak spadku wydajności (`+2.5%..+8.5%` P400, `-0.1%..-2.4%` UHD 730), monotoniczne `PTS/DTS`, `LIVE MUX exit=0`, `0` wiszących procesów.
- **L10e (`MALCERZPC`: RTX 5070 Ti `0x10DE:0x2C05`):** `GO` (`PASS`, commit `a3499f2` na `origin/reports`) — domyślnie utrzymany `lanczos`, wydajność równoważna `1.19.0`, `SSIM >= 0.999734` (`max_diff = 1 LSB`), `Main 10` HLG BT.2020 zachowany. Ujawniono problem wyboru Python `3.10` z `PATH` przez `Apply_P10_59L10C_Validation.ps1`.
- **Intel Iris Xe (`SURFACEMAL`):** pominięty decyzją właściciela (nie jest blokerem).

---

## 2. Stan początkowy i zabezpieczenie danych

- Wykonano `git fetch origin` (zaktualizowano `origin/reports` do `a3499f2`).
- Zachowano lokalne commity `L10a` (`345b891`) i `L10b` (`8ddd925`), nie używano `git reset --hard`, `git clean` ani `git add .`.
- Zapisano niezależny backup przed zmianami (`def_layout.json`, `sc_h_d3d11_generic.dll`, `APPDATA\SportCamHUD`, `LOCALAPPDATA\SportCamHUD\config`, `git status`, `git diff def_layout.json`).
- Hash `def_layout.json` przed i po pracach pozostał identyczny (`cd7f8490986fab901f4ae2aef10f5fd40eed571aa0353a151de89d0acbf2d435`).

---

## 3. Zmiany wdrożone w lokalnym commicie integracyjnym (`2df70fb6`)

### 3.1. Finalna polityka skalera (`src/ffmpeg/generic_d3d11_exporter.py`)
- Rozszerzono mapę zweryfikowanych GPU `_BOX_LANCZOS_VERIFIED_GPUS` dla automatycznego wyboru `box_lanczos`:
  - `0x1002:0x15E7` (`amd_gfx90c`);
  - `0x10DE:0x1CB3` (`nvidia_quadro_p400`);
  - `0x8086:0x4692` (`intel_uhd_730`).
- Zachowano warunki geometryczne: `effective_scale > 3.5` oraz `min_axis_scale >= 2.0` (np. `4K → 480p`).
- Dla RTX 5070 Ti (`0x10DE:0x2C05`), Iris Xe (`0x8086:0x9A49` / `0x46A6`) i pozostałych GPU domyślnie pozostaje `lanczos` (`non_target_gpu_keep_lanczos`).
- Zachowano ścieżkę `unscaled` (brak skalowania), `lanczos` dla mniejszych redukcji (`4K → 720p`, `4K → 1080p`, `1080p → 480p`), jawne wymuszenie `box_lanczos` / `lanczos` / `bilinear` oraz ograniczenie diagnostycznego opt-in `auto_bilinear` wyłącznie do `AMD gfx90c`.
- C++ i shadery nie były modyfikowane.

### 3.2. Manifesty, pochodzenie źródeł i dokumentacja `Corresponding Source`
- **`runtime/runtime_manifest.json`:**
  - Zachowano `sha256=8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053` i `size=120320`.
  - Ustawiono `source_commit: "8ddd9251c45e62638e585a977096b885bbb52648"`, zaktualizowano `origin` oraz przygotowano docelowy adres dystrybucji:
    `https://github.com/malcerz/SportCamHUD/releases/download/sc-h-d3d11-generic-p10-59l10b-8cd36776/sc-h-d3d11-generic-win-x64.zip`
  - Oznaczono jawnie `"release_status": "staged_unpublished"` (nie oznaczono jako dostępnego do czasu faktycznej publikacji i weryfikacji); zachowano referencję `supersedes_download_url` do historycznego wydania `1.19.0` (`p10-59e2-8bb2a2a8`), nie zmieniając samego wydania `1.19.0`.
- **`SOURCE_PROVENANCE_MANIFEST.json`:**
  - Usunięto przypisanie do historycznego snapshotu E2 (`e2a313c9...`) i ustawiono `"native_source_snapshot": "8ddd9251c45e62638e585a977096b885bbb52648"` (faktyczny build L10b).
  - Uzupełniono `third_party_inputs` o `src/native/amd/d3d11_amf_pipeline/include/AMF` (`MIT`) obok `third_party/ffmpeg-headers` (`LGPL-2.1-or-later`), doprecyzowano `build_config` i dodano `planned_runtime_package` ze statusem `STAGED_UNPUBLISHED`.
- **`docs/CORRESPONDING_SOURCE.md` oraz `docs/GENERIC_D3D11_BUILD.md`:**
  - Udokumentowano przygotowaną aktualizację `1.19.1` Generic (`8cd36776`, commit `8ddd9251`, status `STAGED_UNPUBLISHED`), zachowanie nietkniętego `1.19.0` oraz zaktualizowaną politykę `SC_H_GENERIC_SCALER`.

### 3.3. Poprawka kanonicznego skryptu aktualizacyjnego (`tools/Apply_P10_59L4_Validation.ps1`)
- Dodano jawną weryfikację wersji Pythona (`Test-PythonVersionCompatible`, wymagane `>= 3.14`) i funkcję `Resolve-ProjectPython` w kolejności: `-PythonExe` → `.venv\Scripts\python.exe` → `python\python.exe` → `py -3.14` → zgodne `python.exe` w `PATH` (z pominięciem starszych wersji typu Python `3.10` oraz aliasów `WindowsApps`) → `LOCALAPPDATA\Python\pythoncore-3.14*`.
- Zastąpiono sztywne wywołania `py -3.14` rozwiązanym `$projectPy` oraz dodano obsługę `-TestModules` z twardym sprawdzaniem `$LASTEXITCODE -ne 0` (odmowa uruchomienia `pytest` na Pythonie `< 3.14`).
- Dodano bezpieczną obsługę `-GitBundle`, `-ExpectedBaseCommit`, `-ExpectedTargetCommit` i `-ValidationBranch`:
  - przed `git bundle verify` sprawdzana jest obecność commita bazowego (`git cat-file -e`), z opcjonalnym nieinwazyjnym `git fetch origin` jeśli istnieje remote `origin`, a przy dalszym braku czytelny błąd diagnostyczny;
  - przy rozbieżnej historii `git merge-base --is-ancestor` blokuje jakiekolwiek wymuszone scalanie lub `reset` na bieżącej gałęzi (opcjonalne `-ValidationBranch` tworzy osobną gałąź walidacyjną po uprzednim `backup/pre-validation-*`, pozostawiając `main` nietknięty).

### 3.4. Zaktualizowane testy jednostkowe
- `tests/test_p10_59l10a_generic_adaptive_scaler.py` — test dla RTX 5070 Ti, Iris Xe (`0x9A49`, `0x46A6`), UHD 770, innych AMD oraz gwarancja braku opt-in `bilinear` dla P400 i UHD 730.
- `tests/test_p10_59l10b_box_lanczos.py` — parametryzowany test wszystkich 3 zweryfikowanych GPU (`0x1002:0x15E7`, `0x10DE:0x1CB3`, `0x8086:0x4692`), zachowania `lanczos`/`unscaled` oraz wymuszeń `box_lanczos`/`lanczos`/`bilinear` na RTX 5070 Ti i Iris Xe.
- `tests/test_runtime_release_provisioning.py` oraz `tests/test_p10_59l_license_compliance.py` — asercje dla `source_commit` / `native_source_snapshot = 8ddd9251...`, `release_status = staged_unpublished`, nowego `download_url`, `AMF` + `ffmpeg-headers`.
- `tests/test_p10_59l6_fonts_layout_and_apply.py` — nowy test weryfikujący ignorowanie `python 3.10` w `PATH`, kontrolę kodu wyjścia `pytest`, wykrywanie brakującego commita bazowego bundle oraz odmowę scalenia rozbieżnej historii (i bezpieczną pracę z `-ValidationBranch`).

---

## 4. Wyniki walidacji po zmianach

| Kontrola | Zakres / Polecenie | Wynik | Kod wyjścia |
|---|---|---|---:|
| Ukierunkowany `pytest` (8 modułów) | `py -3.14 -m pytest tests/test_p10_59l10a_generic_adaptive_scaler.py tests/test_p10_59l10b_box_lanczos.py tests/test_generic_d3d11_selection.py tests/test_generic_d3d11_abi_compat.py tests/test_runtime_release_provisioning.py tests/test_p10_59l_license_compliance.py tests/test_ffmpeg_gpl_pins.py tests/test_p10_59l6_fonts_layout_and_apply.py -q` | **`101 passed, 1 skipped`** (`59.37 s`; pominięty opcjonalny test historycznej DLL ABI v1) | `0` |
| Provisioning offline | `.\python\python.exe tools\provision_runtime.py --vendors common,amd,generic,app --check --no-download` | **`provision: OK`** (`14/14` sprawdzonych plików zgodnych) | `0` |
| Integralność drzewa runtime | `py -3.14 tools\runtime_dist_check.py . --dev-tree` | **`ok: true`**, `manifest_files_checked: 27`, `native_imports_checked: 32`, `problems: []` | `0` |
| Krótki smoke AMD Generic | `.\python\python.exe tools\generic_d3d11_real_export.py ... --frames 60 --encoder generic --resolution 480p --bitrate 5M --profile balanced --preview on` (4K HLG → 480p, izolowane `APPDATA`/`LOCALAPPDATA`) | `selected=box_lanczos` (`amd_gfx90c_large_downscale_gt_3.5(4.500)`, `prefilter=1920x1080`), `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `fallback_reason=none`; `ffprobe`: `hevc Main 10`, `854x480`, `yuv420p10le`, `bt2020nc/arib-std-b67`, `60` kl., audio `aac LC` `93` kl. (`LIVE MUX`), `0` wiszących procesów | `0` |
| Integralność paczki runtime poza repo | `create_corresponding_source_archives.py` + `make_runtime_release.py` + test `zipfile.testzip()` (`25` plików) + test `provision_runtime.py --release-dir ... --no-download --vendors generic` w pustym katalogu tymczasowym | **`ready_for_gpl_binary_release: true`**, `blocked_binaries: []`, `provision: OK`, wyodrębniona DLL = `120320` B / `8cd36776...` | `0` |

- **NIE TESTOWANO w L10f (`NOT TESTED`):** powtórnych benchmarków AMD/NVIDIA/Intel (wykorzystano wyniki L10c/L10e/L10e1), pełnego `pytest` (zgodnie z ograniczeniem zadania) oraz Iris Xe (`SURFACEMAL`, pominięty decyzją właściciela).

---

## 5. Przygotowana paczka runtime poza repozytorium i plan publikacji

- **Lokalizacja poza repozytorium:** `C:\_DEV\SportCamHUD-runtime-1.19.1-generic-p10-59l10f\`
- **Kluczowe artefakty i sumy SHA-256:**
  - `release-assets/sc-h-d3d11-generic-win-x64.zip` (`58329` B) — SHA-256: `8d2a223922f86752f8b0762d7abda42762185fa2056fb6c9029c6e579fcec67e` *(tag docelowy: `sc-h-d3d11-generic-p10-59l10b-8cd36776`, zawiera `runtime/generic/bin/sc_h_d3d11_generic.dll` + `manifest.json` `sportcamhud_runtime_package_v1`)*
  - `sc-h-d3d11-generic-p10-59l10b-8cd36776-corresponding-source.zip` (`463396` B) — SHA-256: `cd3d8e1cfc3078dcc859192017651dddc02c83e2b21a06e7abb31ea4f748775d` *(źródła C++ z commita `8ddd9251`, nagłówki AMF i FFmpeg, skrypty `build_generic_d3d11*.py` i `Apply_P10_59L4_Validation.ps1`, manifesty, `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `licenses/`, `docs/`)*
  - `corresponding-source/native_snapshots/sc_h_d3d11_generic-8ddd9251.zip` (`50735` B) — SHA-256: `00fd18c734b0dc44aac931c32bdc3a903db8928200a8fb2b83cad19ca5204c20`
  - `corresponding-source/SportCamHUD-1.19.0-2df70fb-source.zip` (`96035073` B, `5881` plików) — SHA-256: `7e32dd9d57b3363251f566f842bcf4417f7e6945f7b1c3d3b5b56ec079855f45`
  - `SHA256SUMS.txt` (pełna lista 25 plików) — SHA-256: `8ec23f580ffc66cf4ba2f1def2a431d72f2503df4443e979913a041adc2e1d93`
  - `PUBLISH_PLAN.md` — plan publikacji krok po kroku.
- **Plan publikacji `1.19.1` (nie wykonano jeszcze w L10f):**
  1. W osobnym zadaniu wydawniczym podbić `APP_VERSION` do `1.19.1` i zsynchronizować `main` z `origin/main`.
  2. Utworzyć GitHub Release dla tagu `sc-h-d3d11-generic-p10-59l10b-8cd36776` oraz wgrać `sc-h-d3d11-generic-win-x64.zip` i `sc-h-d3d11-generic-p10-59l10b-8cd36776-corresponding-source.zip`.
  3. Zweryfikować SHA-256 po ponownym pobraniu assetów z GitHub Releases.
  4. Dopiero po weryfikacji zmienić `release_status` na `published` / `PUBLISHED` w obu manifestach.
  5. Opublikować wydanie `1.19.1` z archiwami `Corresponding Source`, pozostawiając historyczne wydanie `1.19.0` (`cb3b6fc6`, `8bb2a2a8`) bez zmian.

---

## 6. Ograniczenia i ryzyko regresji

- **Ryzyko regresji:** niskie — dla RTX 5070 Ti, Iris Xe oraz pozostałych niewymienionych GPU domyślnie pozostaje `lanczos`; dla mniejszych współczynników redukcji (`<= 3.5` lub `min_axis_scale < 2.0`) oraz trybu `1:1` (`unscaled`) ścieżki pozostają niezmienione; binarna DLL `8cd36776` została wcześniej potwierdzona krzyżowo na AMD `gfx90c`, NVIDIA P400, NVIDIA RTX 5070 Ti i Intel UHD 730.
- **Ograniczenia:** `main` pozostaje lokalnie na `2df70fb6` (niewypchnięty), `APP_VERSION` pozostaje `1.19.0`, a docelowy URL runtime jest oznaczony jako `staged_unpublished` do czasu faktycznej publikacji.
