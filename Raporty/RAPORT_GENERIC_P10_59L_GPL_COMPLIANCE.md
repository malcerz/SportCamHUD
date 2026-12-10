# SportCamHUD — P10.59L: Wdrożenie GPL-3.0-or-later i audyt zgodności dystrybucji

- **Data:** 2026-12-10
- **Repozytorium kodu:** `<repo>`, gałąź `main`
- **Commit wejściowy (`origin/main`):** `248dee8de090065091b5cf8d92ae19bc2bf95b7b`
- **Commit lokalny na `main` (nie wypchnięty z uwagi na ujawnione blokery):** `424c0c43220f496d683dc1a1c93749e4ed9d35ce`
- **Stan `origin/main`:** `248dee8de090065091b5cf8d92ae19bc2bf95b7b` *(publikacja na `origin/main` wstrzymana zgodnie z pkt 11 zadania do czasu decyzji/usunięcia blokerów prawno-źródłowych)*
- **Wersja aplikacji (`src/version.py`):** `APP_VERSION = '1.18.0'` *(bez zmian)*
- **Wydanie GitHub `latest`:** `portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026` *(niezmienione)*
- **Kopia zapasowa danych użytkownika:** `<backup_dir>`
- **Jednoznaczna gotowość do wydania `1.19.0`:** **NOT READY (BLOCKED)** — wdrożono pełną infrastrukturę `GPL-3.0-or-later`, bramki pakietowania i manifest proweniencji, lecz audyt ujawnił **3 rzeczywiste blokery** (brak pełnego Corresponding Source dla prekompilowanych binariów `gyan.dev` FFmpeg i `shinchiro` `libmpv-2.dll`, niekompatybilny z GPL font `third_party/Digital-7 Mono PL.ttf` śledzony w Git oraz wymagane potwierdzenie autorstwa zasobów graficznych `wzor/rower_ico.png` / `ikona.jpg`).

---

## 1. Przygotowanie, backup i spójność środowiska

1. **Kopia zapasowa przed pracami:** `<backup_dir>` (`%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD` bez cache, `def_layout.json`, `presets/`, `git_status.txt`, `git_worktree.diff`, `HEAD.txt`).
2. **Synchronizacja Git:** `git fetch origin` + `git merge --ff-only origin/main` (już aktualne na `248dee8de090065091b5cf8d92ae19bc2bf95b7b`); bez `reset --hard` i `git clean`.
3. **Provisioning runtime:** `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` → **`provision: OK`** (`rc=0`).
4. **Weryfikacja nienaruszalności danych użytkownika po zakończeniu prac (SHA-256 vs backup):**
   - `def_layout.json`: `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3` (**match=True**)
   - `app_preferences.json`: `B069E6861C3683CFC4CC1F4E45EED9B99E56CF0E752F7FC35AC0629F03CE89E5` (**match=True**)
   - `export_queue.json`: `737DD56FF10E9D7EB8F03FBA2E1143E610D70F37D0F03D2FAB5A53FD0B001AD7` (**match=True**)
   - `session/active_layout.json`: `47A7A28DE590AF6E5A3B5466B06D3276564F29837B85B857A179FFB8F67AD5ED` (**match=True**)

---

## 2. Przyjęta licencja projektu i wdrożone zmiany w repozytorium

- **Przyjęta licencja własnego kodu SportCamHUD:** **`GNU General Public License v3.0 or later` (`GPL-3.0-or-later`)**, **Copyright (C) 2024-2026 Malcerz**.
- **Weryfikacja praw autorów w historii Git (`git shortlog -sne HEAD`):** wszystkie 142 wcześniejsze commity w repozytorium pochodzą wyłącznie od kont/aliasów właściciela projektu (`adram`, `Malcerz`, `malcerz`). Kod pochodzący lub wzorowany na projektach zewnętrznych (m.in. `third_party/gpmf-parser` — GoPro Inc. `Apache-2.0 OR MIT`; `runtime/common/telemetry/telemetry_parser` i układy rekordów w `src/telemetry_insta360.py` / `src/telemetry_dji_ac20x.py` — `AdrianEddy/telemetry-parser` `MIT OR Apache-2.0`; `third_party/ffmpeg-headers` — `LGPL-2.1-or-later`; `AMF` — `MIT`; `nvEncodeAPI.h` — `MIT`; `stb_image_write.h` — `Public Domain OR MIT`) zachowuje własne prawa autorskie i licencje zgodne z `GPL-3.0-or-later`.

Wdrożone pliki (lokalny commit `424c0c43220f496d683dc1a1c93749e4ed9d35ce`, nie wypchnięty):
- `LICENSE`: pełny, niezmodyfikowany tekst GNU GPL v3 (`674` linie).
- `licenses/`: śledzony w Git katalog pełnych tekstów licencji i not prawnych (`GPL-3.0.txt`, `GPL-2.0.txt`, `LGPL-3.0.txt`, `LGPL-2.1.txt`, `FFmpeg/LICENSE.md`, `FFmpeg/CREDITS`, `x265/COPYING`, `AMF/LICENSE.txt`, `nv-codec-headers/LICENSE.txt`, `libvpl/LICENSE`, `zlib/LICENSE`, `stb/LICENSE`, `siphash24/LICENSE`, `Qt_PySide6.txt`, `MSVC_REDIST.txt`).
- `pyproject.toml`: deklaracja PEP 639 `license = "GPL-3.0-or-later"`, `license-files`, `authors`, `classifiers`, `urls`.
- `THIRD_PARTY_NOTICES.txt`: pełny wykaz praw autorskich, licencji komponentów zewnętrznych oraz oferta Corresponding Source (usunięto sprzeczną wzmiankę o dostarczaniu `Digital-7 Mono PL.ttf` w paczkach binarnych).
- `SOURCE_PROVENANCE_MANIFEST.json` i `docs/CORRESPONDING_SOURCE.md`: manifest powiązań binarium → SHA-256 → źródła → konfiguracja kompilacji oraz plan udostępniania źródeł bez opłat.
- `README.md` i `README_PL.md`: sekcje `License & Corresponding Source` / `Licencja i kod źródłowy (Corresponding Source)` bez naruszania linku pobierania ani opisów funkcji.
- `src/gui/qt/about_dialog.py`, `src/gui/qt/license_dialog.py`, `src/gui/qt/tabs/settings_tab.py`, `src/gui/qt/translations/en.json`: nowe okno **O programie** (`AboutDialog`) dostępne w zakładce Ustawienia (`btn_about`), z informacją o wersji, commicie, prawach autorskich, `GPL-3.0-or-later`, braku gwarancji, oddzieleniu licencji komponentów zewnętrznych, źródłach oraz bezpośrednim przyciskiem do `LicenseDialog` (który skanuje również katalog `licenses/`).

---

## 3. Kompletna tabela komponentów dystrybucji i ich licencji

Wszystkie rzeczywiste konfiguracje FFmpeg i `libmpv-2.dll` sprawdzono bezpośrednio na binariach na dysku; **żaden składnik nie używa `--enable-nonfree`**.

| Komponent | Wersja / plik | Rozmiar [B] | SHA-256 | Pochodzenie | Licencja rzeczywista | Zgodność GPL-3.0-or-later i status źródeł |
|---|---|---|---|---|---|---|
| **SportCamHUD (Python + natywne DLL)** | `1.18.0` | — | `424c0c4` (lokalny) | Własny kod projektu | `GPL-3.0-or-later` | Zgodny; źródła w repozytorium (`5825` plików śledzonych) |
| **FFmpeg CLI (`ffmpeg.exe`)** | `2026-08-17-git-426841da9d-full_build` | `223938560` | `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133` | `gyan.dev` / `GyanD/codexffmpeg` (`--enable-gpl --enable-version3 --enable-static`, bez `nonfree`) | `GPL-3.0-or-later` (m.in. `x264`, `x265`, `xvid`, `vidstab`, `aribb24`, `dvdnav`, `dvdread`, `bluray`, `frei0r`, `rubberband`, `avisynth+`) | **BLOKER**: znany commit FFmpeg (`426841da9d`), brak opublikowanych przez `gyan.dev` źródeł/skryptów wszystkich ~75 bibliotek statycznych |
| **FFmpeg CLI (`ffprobe.exe`)** | `2026-08-17-git-426841da9d-full_build` | `223724544` | `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3` | jw. | `GPL-3.0-or-later` | **BLOKER** (jw.) |
| **FFmpeg Shared 9.0.1 (`generic/bin` + `intel/bin` `provided_by`)** | `9.0.1-full_build-www.gyan.dev` (`avcodec-63`, `avformat-63`, `avutil-61`, `swresample-7`, `swscale-10`) | `97830912` (`avcodec-63.dll`) i in. | `f958e8ae...` (`avcodec`), `8c061578...` (`avformat`), `e2894564...` (`avutil`), `d240955b...` (`swresample`), `89df1925...` (`swscale`) | `gyan.dev` `9.0.1-full_build-shared` (`--enable-gpl --enable-version3 --enable-shared`, bez `nonfree`) | `GPL-3.0-or-later` | **BLOKER**: znany tag `n9.0.1` (`bf1b838f2a`), brak źródeł/skryptów wszystkich ~75 zależności w `full_build-shared` |
| **FFmpeg Pascal NVENC 13.0 (`generic/bin_pascal`)** | `n9.0.1` (`avcodec-63`, `avformat-63`, `avutil-61`, `swresample-7`, `swscale-10`) | `30998528` (`avcodec-63.dll`) i in. | `8814dd52...` (`avcodec`), `32ac9f42...` (`avformat`), `a9c76b4d...` (`avutil`), `f8b781b6...` (`swresample`), `f33c696e...` (`swscale`) | Własny build (`tools/build_generic_ffmpeg_nvenc13.py` + `generic_ffmpeg_nvenc13_pins.json`; `--enable-gpl --enable-version3 --enable-shared`, bez `nonfree`) | `GPL-3.0-or-later` | **ZGODNY**: 100% przypięte rewizje (`FFmpeg bf1b838f`, `x265 4.1`, `libvpl 2.17`, `zlib 1.3.1`, `nv-codec-headers n13.0.19.1`, `AMF 57ee0cfb`) + flagi + skrypt |
| **`libmpv` (`libmpv-2.dll`)** | `mpv v0.41.0-920-gdd5d17d32` (2026-08-08, FFmpeg `N-125994-gf944afd04`) | `119725568` | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` | `shinchiro/mpv-winbuild-cmake` | `GPL-2.0-or-later` / `GPL-3.0-or-later` (statyczny GPL FFmpeg, `x264`, `x265`, `libbluray`, `dvdnav`, `dvdread`, `rubberband`, `vapoursynth`) | **BLOKER**: wydanie `20260808` usunięte na GitHub (HTTP 404), skrypty CMake klonują `HEAD` bez pinów (~60 bibliotek), lokalne `mpv-dev.7z` z 2026-06-10 nie zawiera źródeł |
| **x264 i x265** | `x264` (w `gyan.dev` FFmpeg i `libmpv`); `x265 4.1` (`1d117bed...` w `bin_pascal` i jw.) | wbudowane statycznie | w/w | VideoLAN / MulticoreWare | `GPL-2.0-or-later` | Zgodne z `GPL-3.0-or-later`; źródła `x265 4.1` przypięte dla `bin_pascal`, dla `gyan.dev`/`libmpv` zablokowane jw. |
| **Python runtime** | CPython `3.14.7` (`pythoncore-3.14-64`) | `6785760` (`python314.dll`) | `0f9857ff...` (`python314.dll`), `4942b86a...` (`python.exe`), `935cf13e...` (`LICENSE.txt`) | python.org | `PSF-2.0` | Zgodny (`python/LICENSE.txt` w pakiecie) |
| **PySide6 & Qt 6 (`shiboken6`, `Addons`, `Essentials`)** | `6.11.1` | — | koła PyPI | The Qt Company / Qt Project | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | Zgodny (dynamiczne linkowanie, niezmodyfikowane biblioteki; dodano `licenses/Qt_PySide6.txt` + `LGPL-3.0.txt` + `GPL-3.0.txt`, ponieważ koło PyPI ma tylko `LicenseRef-Qt-Commercial.txt`) |
| **NumPy** | `2.5.1` | — | koło PyPI | NumPy Developers | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | Zgodny (`dist-info/licenses/`) |
| **Pillow** | `12.3.0` | — | koło PyPI | Jeffrey A. Clark / Pillow | `MIT-CMU` | Zgodny (`dist-info/licenses/LICENSE`) |
| **OpenCV (`opencv-python`)** | `5.0.0.93` + `opencv_videoio_ffmpeg500_64.dll` (FFmpeg 8.1) | `30876160` (DLL) | `7aabff029d1fa47cf56ede4dbbe05dc62da3208f07cd16471d4c966a33f9aa31` | PyPI / `opencv_3rdparty` | `Apache-2.0` (OpenCV) + `LGPL-2.1-or-later` (bundled FFmpeg DLL) | Zgodny (`cv2/LICENSE*.txt` + `licenses/LGPL-2.1.txt`; zalecane zarchiwizowanie źródła `opencv_3rdparty` dla `5.0.0.93`) |
| **`telemetry_parser`** | `0.3.0` (`telemetry_parser.cp314-win_amd64.pyd`) | `5854720` | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` | `AdrianEddy/telemetry-parser` (`d45ebf2afce85fa691838fd32b3da8ae2fcac773`) | `MIT OR Apache-2.0` | Zgodny (`LICENSE-APACHE`, `LICENSE-MIT` + `scripts/build_dji_parser.ps1`) |
| **GPMF (`sc_h_gpmf_native.pyd` + `gpmf-parser`)** | `9a715063...` (`third_party/gpmf-parser`) | `685568` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | GoPro `gpmf-parser` + `src/native/common/gpmf` + `pybind11 3.1.0` | `Apache-2.0 OR MIT` (upstream), `GPL-3.0-or-later` (SportCamHUD) | Zgodny (źródła i licencje w repozytorium) |
| **oneVPL (`libvpl`)** | `v2.17` (`674d015b...`) | — | `9d5d3c22...` (tar.gz) | Intel `libvpl` (nagłówki w `sc_h_intel_native.dll`, statycznie w `bin_pascal`) | `MIT` | Zgodny (`licenses/libvpl/LICENSE`) |
| **AMD AMF SDK** | `1.4.35+` (`57ee0cfb...`) | — | — | GPUOpen `AMF` (nagłówki w `sc_h_amd_native.dll` i `bin_pascal`) | `MIT` | Zgodny (`licenses/AMF/LICENSE.txt`) |
| **NVIDIA Video Codec SDK (`nvEncodeAPI.h` / `nv-codec-headers`)** | API `13.0` (`n13.0.19.1`) | — | — | NVIDIA / FFmpeg `nv-codec-headers` | `MIT` | Zgodny (`licenses/nv-codec-headers/LICENSE.txt`) |
| **Pozostałe pakiety Python (`dist_closure`)** | `certifi 2026.7.22`, `cffi 2.1.1`, `charset-normalizer 3.5.2`, `curl_cffi 0.16.3`, `fitparse 1.2.0`, `garminconnect 0.3.17`, `idna 3.20`, `orjson 3.11.9`, `platformdirs 4.11.1`, `psutil 7.2.2`, `pycparser 3.0`, `pyopencl 2026.1.2`, `python-mpv 1.0.8`, `pytools 2026.1.1`, `requests 2.34.2`, `siphash24 1.8`, `typing_extensions 4.16.0`, `tzdata 2026.6`, `ua-generator 2.1.6`, `urllib3 2.8.0` | — | koła PyPI | PyPI | `MPL-2.0`, `MIT`, `MIT-0`, `BSD-3-Clause`, `Apache-2.0`, `GPLv2+ or LGPLv2.1+`, `PSF-2.0`, `Apache-2.0 OR LGPL-2.1-or-later` | Zgodne (wszystkie w `dist-info/` + dodano `licenses/siphash24/LICENSE`) |
| **Nagłówki FFmpeg + `stb_image_write.h` + `zlib`** | `e9b3c55f...` / `1.3.1` | — | — | FFmpeg / Sean Barrett / Jean-loup Gailly & Mark Adler | `LGPL-2.1-or-later` / `Public Domain OR MIT` / `Zlib` | Zgodne (`third_party/ffmpeg-headers/COPYING.LGPLv2.1`, `licenses/stb/LICENSE`, `licenses/zlib/LICENSE`) |
| **MSVC CRT (`msvcp140.dll`, `vcruntime140.dll`, `vcruntime140_1.dll`)** | `Microsoft.VC143.CRT` `14.44.35112` | `557728` / `124544` / `49792` | `0f885b50...` / `d5e4d9a3...` / `1f2d41c4...` | Visual Studio 2022 BuildTools | Microsoft Visual Studio Redistributable (GPLv3 §1 System Libraries) | Zgodny (`licenses/MSVC_REDIST.txt`) |
| **Font: `third_party/Digital-7 Mono PL.ttf`** | `1.02` (`2011`) | `36540` | `012017d083db2368ad66918749ca0dbfc34d70a53fdaf0a5605976ca8d913dbc` | Style-7 (Sizenko Alexander, © 2008) | *Freeware for personal use. For commercial use please contuct us.* | **BLOKER REPOZYTORIUM**: wyłączony z paczek binarnych (`portable`/`MSIX`), ale śledzony w Git; niezgodny z `GPL-3.0-or-later` |
| **Ikony i grafiki (`src/assets/icons/svg/*.svg`, `SportCam.ico`, `wzor/rower_ico.png`, `ikona.jpg`)** | — | `169510` (`SportCam.ico`), `5009` (`rower_ico.png`), `386291` (`ikona.jpg`) | `ff504a90...`, `5df0fc1f...`, `efaaca8e...` | Projekt / Adobe Photoshop XMP `2024-04-25` (`rower_ico.png`) | Własne zasoby (wymagane potwierdzenie praw przez właściciela dla `rower_ico.png` / `ikona.jpg`) | Zgodne pod warunkiem potwierdzenia autorstwa właściciela |

---

## 4. Dostępność odpowiadających źródeł (Corresponding Source)

1. **Kompletne i przypięte w repozytorium:**
   - Cały kod Pythona i C/C++ SportCamHUD (wygenerowano testowo `SportCamHUD-1.18.0-424c0c4-source.zip`: `5825` plików śledzonych, `93 854 656` B, SHA-256 `2342196c2f1fb6dad343ad4dc908e9fe481ac7f2763cb3b18178cbfe8621a239`).
   - `runtime/generic/bin_pascal/` (`FFmpeg n9.0.1 + NVENC 13.0`): kompletny manifest źródeł `bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json`, `tools/generic_ffmpeg_nvenc13_pins.json`, `tools/build_generic_ffmpeg_nvenc13.py`.
   - `third_party/gpmf-parser` (`9a715063...`), `third_party/ffmpeg-headers` (`e9b3c55f...`), `runtime/telemetry_parser` (`d45ebf2a...` + `scripts/build_dji_parser.ps1`).
2. **Narzędzie i bramka źródeł:** `tools/create_corresponding_source_archives.py` generuje archiwum źródeł i raport powiązań, domyślnie **blokując** (`exit 1`) przy statusie `BLOCKED_*` w `SOURCE_PROVENANCE_MANIFEST.json`.
3. **Mechanizm publicznego udostępniania (`docs/CORRESPONDING_SOURCE.md`):** bezpłatne archiwa źródeł w każdym wydaniu GitHub Releases obok paczek binarnych (bez wymogu konta, klucza ani opłat), powiązane przez `SOURCE_PROVENANCE_MANIFEST.json`, `THIRD_PARTY_NOTICES.txt` i okno *O programie*.
4. **Braki blokujące wydanie `1.19.0`:** `gyan.dev` (`ffmpeg.exe`, `ffprobe.exe`, `generic/bin/av*.dll`) nie publikuje źródeł/skryptów wszystkich ~75 zależności; `shinchiro/mpv-winbuild-cmake` usunął wydanie `20260808` (HTTP 404) i budował ~60 bibliotek z pływającego `HEAD`. Konieczna wymiana na własne, przypięte kompilacje przed wydaniem `1.19.0`.

---

## 5. Pakietowanie i wyniki testów walidacyjnych

Zaktualizowano wszystkie narzędzia pakietowania i kontroli dystrybucji:
- `tools/build_portable_release.py`: eksportuje z commita `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `docs/CORRESPONDING_SOURCE.md`, `licenses/`, `third_party/gpmf-parser/LICENSE*`, `third_party/ffmpeg-headers/COPYING.LGPLv2.1`; wywołuje `verify_licenses()` jako bramkę krytyczną.
- `tools/build_sfx_exe.py`: `verify_zip_licenses()` sprawdza kompletność i treść wymaganych dokumentów licencyjnych w wejściowym ZIP przed zbudowaniem `.exe`.
- `tools/build_msix_release.py`: kopiuje `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json` i `licenses/`; wywołuje `verify_licenses()` przed `MakeAppx.exe`.
- `tools/runtime_dist_check.py`: `verify_licenses()` wpięte w `verify_dist()` dla czystej dystrybucji (`dev_tree=False`) obok bramki PE i SHA-256.

### Wyniki wykonanych testów po finalnych zmianach
1. **`pytest` (12 modułów — licencje, pakietowanie, SFX, MSIX, GUI, lokalizacja, izolacja runtime, AutoUpdate):**
   - `157 passed in 49.38s` (`rc=0`), w tym testy blokowania brakujących licencji w `runtime_dist_check`, `build_sfx_exe.py` i `create_corresponding_source_archives.py`.
2. **Izolowany staging portable z `HEAD` (`build_portable_release.py --commit HEAD` → `<isolated_portable_dir>`, usunięty po teście):**
   - `7089` plików (`1770.4` MB), `app_version: 1.18.0`, `python: 3.14.7`, `Digital-7 Mono PL.ttf`: brak (`[]`).
   - `tools/runtime_dist_check.py ... --load-intel`: **`runtime_dist_check: OK`** (`scope: clean_dist`, `manifest_files_checked: 25`, `native_imports_checked: 30`, `problems: []`, `intel_load.loaded: true`).
3. **Kontrola drzewa roboczego i provisioningu:**
   - `provision_runtime.py --check` → **`provision: OK`**.
   - `runtime_dist_check.py <repo> --dev-tree --load-intel` → **`runtime_dist_check: OK`** (`problems: []`).
4. Nie wykonywano benchmarków ani zbędnych eksportów wideo; nie budowano ani nie publikowano finalnych paczek `1.19.0`.

---

## 6. Stan zgodności wcześniejszych wydań (w tym `1.18.0`)

Audyt `portable_manifest.json` publicznego wydania `1.18.0` (`portable-1.18.0-644463fa6d40ca1d1307f7276bb3d30a275d6026`, `7064` pliki) wykazał:
- Wydanie zawierało jedynie `THIRD_PARTY_NOTICES.txt` (z ogólnymi linkami `gyan.dev`/`ffmpeg.org`/`mpv.io`), `python/LICENSE.txt` oraz `telemetry_parser/LICENSE-*`.
- **Braki wspólne dla `1.15`–`1.18.0`:** brak pliku `LICENSE` (GNU GPL v3), brak katalogu `licenses/` (`GPL-2.0`, `LGPL-3.0`, `LGPL-2.1`, `x265`, `AMF`, `nv-codec-headers`, `libvpl`, `zlib`, `Qt_PySide6`, `MSVC_REDIST`, `gpmf-parser`), brak archiwum Corresponding Source w zasobach wydań GitHub.
- **Plan uzupełnienia (bez nadpisywania istniejących binariów, tagów i bez usuwania wydań):**
  1. Do istniejącego wydania `1.18.0` (oraz archiwalnych wydań `1.15`–`1.17.5`) dołączyć uzupełniający pakiet `SportCamHUD-<ver>-LICENSE-AND-NOTICES.zip` + archiwum `SportCamHUD-<ver>-source.zip` z przypisanego commita i dopisać notę licencyjną w opisie wydania na GitHub.
  2. Z uwagi na brak pełnych źródeł ~75 zależności w historycznych binariach `gyan.dev`/`shinchiro` użytych w `1.18.0`, wydać jak najszybciej następcę **`1.19.0`** z własnymi przypiętymi kompilacjami FFmpeg i MPV (lub rozważyć oznaczenie historycznych paczek jako superseded po wydaniu `1.19.0`, wyłącznie za decyzją właściciela).

---

## 7. Stan zgodności z Microsoft Store (GPLv3 / LGPLv3 / patenty / BuyCoffee)

1. **Bezpłatna dystrybucja:** Dozwolona przez Microsoft Store Policies (wcześniejsze ograniczenia wyceny OSS z 2022 r. w dawnej sekcji 10.8.7 zostały usunięte z Store Policies).
2. **Udostępnianie źródeł:** Zgodne z GPLv3 §6 przy wskazaniu publicznego, bezpłatnego i niewymagającego logowania ani klucza adresu repozytorium i wydań GitHub w opisie Store, `THIRD_PARTY_NOTICES.txt` i oknie *O programie*.
3. **Brak dodatkowych ograniczeń GPL:** W Partner Center **nie wolno** pozostawiać domyślnych *Standard Application License Terms* (które wprowadzają ograniczenia sprzeczne z GPLv3 §7/§10) — należy podać własne warunki licencyjne wskazujące na `GNU GPL-3.0-or-later`. Użytkownicy Windows mogą pobrać kod źródłowy z GitHub, zmodyfikować program i uruchamiać własne kompilacje bezpośrednio lub przez sideloading własnego MSIX.
4. **Darowizny `BuyCoffee`:** Dobrowolne wsparcie bez odblokowywania funkcji cyfrowych nie narusza wprost zakazu obejścia IAP dla dóbr cyfrowych, jednak pozostaje obarczone **ryzykiem weryfikacji wg Store Policy 10.8** w trakcie certyfikacji (do decyzji właściciela przed wysłaniem submisji).
5. **Ważne rozróżnienia:**
   - Zgodność z GPLv3/LGPLv3 **nie oznacza automatycznego zatwierdzenia aplikacji przez Microsoft** (pozostaje przegląd `runFullTrust`, WACK z uprawnieniami administratora oraz ocena Policy 10.8).
   - **Obowiązki patentowe** dla programowych kodeków H.264/HEVC/AAC (`libx264`, `libx265`, FFmpeg) są odrębne od licencji prawnoautorskich GPL/LGPL (GPLv3 §11 udziela licencji patentowej wyłącznie od kontrybutorów, nie od pul patentowych Via LA / MPEG LA / Access Advance).

---

## 8. Siedem niezmienionych pinów bibliotek

| Biblioteka | Ścieżka w `runtime/` | SHA-256 na dysku | Prefiks | Status |
|---|---|---|---|---|
| AMD Native | `runtime/amd/bin/sc_h_amd_native.dll` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | `976dbb90` | **MATCH** |
| GPMF | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | `b22f539d` | **MATCH** |
| TrackUp | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | `9a521957` | **MATCH** |
| NVIDIA Modern | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | `13b67e50` | **MATCH** |
| NVIDIA Pascal | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | `f0ff449e` | **MATCH** |
| Intel Native | `runtime/intel/bin/sc_h_intel_native.dll` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | `7110b6c8` | **MATCH** |
| Generic D3D11 | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | `8bb2a2a8` | **MATCH** |

---

## 9. Pozostałe blokery prawne i techniczne przed `1.19.0`

1. **Bloker 1 (Corresponding Source FFmpeg CLI i `generic/bin`):** Zastąpić prekompilowane binaria `gyan.dev` (`ffmpeg.exe`, `ffprobe.exe`, `runtime/generic/bin/av*.dll`) własną kompilacją z przypiętymi rewizjami wszystkich składowych bibliotek (analogicznie do `tools/build_generic_ffmpeg_nvenc13.py`) i zarchiwizować wszystkie źródła + skrypty budowania.
2. **Bloker 2 (Corresponding Source `libmpv-2.dll`):** Zastąpić binarium `shinchiro/mpv-winbuild-cmake` (`2026-08-08`, wydanie usunięte — 404) własną kompilacją `libmpv-2.dll` ze ściśle przypiętymi commitami/archiwami `mpv`, `FFmpeg` i wszystkich włączonych bibliotek oraz zarchiwizować komplet odpowiadających źródeł.
3. **Bloker 3 (Font `third_party/Digital-7 Mono PL.ttf` w repozytorium Git):** Usunąć z `main` (lub zastąpić fontem na licencji SIL OFL / kompatybilnej z GPLv3) za decyzją właściciela projektu.
4. **Potwierdzenie praw do zasobów graficznych i patentów:** Potwierdzić własne prawa autorskie do `wzor/rower_ico.png`, `assets/SportCam.ico` i `ikona.jpg`, rozstrzygnąć patentowe aspekty kodeków programowych w Store oraz zweryfikować wydajność `Quadro P400` z P10.59E4 (`DELLUCK`) przed publikacją `1.19.0`.
