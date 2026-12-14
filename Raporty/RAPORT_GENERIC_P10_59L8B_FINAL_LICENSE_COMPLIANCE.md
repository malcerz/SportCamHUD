# SportCamHUD — P10.59L8b: końcowe domknięcie licencji `1.19.0` RC

- **Data:** 2026-12-14
- **Stanowisko:** AMD (`GMCTecR7`, środowisko Windows 11 x64, Python `3.14.7`, `pytest 9.1.1`)
- **Katalog aktywnego rozwoju:** `C:\_DEV\SportCamHUD-generic`
- **Katalog wydaniowy:** `C:\_DEV\SportCamHUD-1.19.0-RC`
- **Commit bazowy:** `bc048009020e62a51aaae4375647d46256c4aeb1`
- **Końcowy lokalny commit `1.19.0` RC:** **`f8bd4b40c5677b194d705d83116d35d6c0a7340b`** *(niewypchnięty na `origin/main`; `15` commitów przed `origin/main` `248dee8de090065091b5cf8d92ae19bc2bf95b7b`)*
- **`APP_VERSION`:** `1.19.0`
- **Status licencji i Corresponding Source:** **`GO`**
- **Status publikacji publicznej `1.19.0` / push `main`:** **`NO-GO`** *(oczekuje wyłącznie na brakujące raporty L8a/L7b z RTX, Surface i DELLUCK)*

---

## 1. Przygotowanie i zabezpieczenie danych użytkownika

1. Wykonano `git fetch origin` (`origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`, bez cofania lokalnego `main`).
2. Utworzono niezależną kopię zapasową przed zmianami w `D:\SportCamHUD-L8b-backup-20261214-090708`:
   - kopie `def_layout.json` (SHA-256 `CD7F8490986FAB901F4AE2AEF10F5FD40EED571AA0353A151DE89D0ACBF2D435`, zweryfikowany po zakończeniu prac: identyczny), `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `licenses/Qt_PySide6.txt`, `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, `git_status_porcelain.txt`, `working_tree.diff`.
3. Nie przebudowywano żadnych bibliotek natywnych DLL/PYD ani FFmpeg/libmpv; nie usuwano żadnych modułów Qt; nie zmieniano licencji aplikacji (`GPL-3.0-or-later`).

---

## 2. Weryfikacja źródeł FFmpeg P10.59L3

- Sprawdzono pierwotną ścieżkę `F:\_SportCamHUD_P10_59L3_candidates\SportCamHUD-P10.59L3-ffmpeg-sources.zip` (oryginalny SHA-256 `b5f8a7644389578e838e524d6948a568ba39087891811417fa2a22b444fa04fe`): **nie istnieje** na dysku `F:`.
- Zweryfikowano ponownie spakowane archiwum `C:\_DEV\SportCamHUD-1.19.0-RC\corresponding-source\SportCamHUD-P10.59L3-ffmpeg-sources-repacked.zip` (`1 258 956 651 B`, SHA-256 `0e94f813cb4798c31ec26492d68d934034e8a0b03f2391f7ac6cd4d2398988f1`, identyczne z kopią z L8a w `D:\SportCamHUD-L8a-sources-20261214-075910\SportCamHUD-P10.59L3-ffmpeg-sources.zip`):
  - test CRC (`zipfile.testzip()`): **`None` (0 błędów)**;
  - wszystkie **`31/31` przypiętych archiwów** wewnątrz `archives/` mają SHA-256 zgodny co do bajtu z `tools/ffmpeg_gpl_candidate_sources.lock.json` i `tools/generic_ffmpeg_nvenc13_pins.json` (`0` niezgodności);
  - obecne są oba manifesty wynikowe `BUILDINFO-cli.json` i `BUILDINFO-modern.json`, locki (`ffmpeg_gpl_candidate_sources.lock.json`, `generic_ffmpeg_nvenc13_pins.json`), skrypty budowy (`build_generic_ffmpeg_nvenc13.py`, `ffmpeg_gpl_candidate.py`) oraz `docs/FFMPEG_GPL_CANDIDATE.md` (FFmpeg budowany jest bez dodatkowych łatek kodu FFmpeg, a poprawki `pkg-config`/dispatcher są zawarte w `build_generic_ffmpeg_nvenc13.py`).
- Zgodnie z kryterium P10.59L8b odtworzone archiwum zostało **zaakceptowane jako kompletne**.

---

## 3. Uzupełnione noty licencyjne i manifest pochodzenia

Zmienione pliki śledzone w repozytorium (`commit f8bd4b40c5677b194d705d83116d35d6c0a7340b`):
- `THIRD_PARTY_NOTICES.txt` (`22 614 B`, SHA-256 `f337f92855746a6225fd88ad65653365c2189a076f11958a4912beef648368f6`)
- `SOURCE_PROVENANCE_MANIFEST.json` (`33 910 B`, SHA-256 `ada2749220f338c34905e33004f2d88222f28828fdb87a0ad4b4b71c2588e749`)
- `licenses/Qt_PySide6.txt` (`3 897 B`)

Uzupełniono następujące wymagania:
1. **Rzeczywiście dystrybuowane moduły Qt 6.11.1 / PySide6 / Shiboken6 (z inspekcji zawartości ZIP: 143 DLL `Qt6*.dll`, 60 `.pyd`, 18 `.exe`, wtyczki QML/Qt):**
   - **PySide6 i Shiboken6 6.11.1:** `shiboken6.abi3.dll`, `Shiboken.pyd`, `pyside6.abi3.dll`, `pyside6qml.abi3.dll`, 59 `PySide6/Qt*.pyd` — `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` (wiązania modułów GPLv3 działają na `GPL-3.0-only`). Odnotowano brak plików tekstowych LGPL/GPL w `*.dist-info/licenses/` upstream (tylko `LicenseRef-Qt-Commercial.txt`) oraz dołączenie pełnych tekstów `licenses/LGPL-3.0.txt`, `licenses/GPL-2.0.txt`, `LICENSE` / `licenses/GPL-3.0.txt`.
   - **Moduły Qt LGPL (`LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`, dynamiczne, niezmodyfikowane):** Qt Essentials (`Qt6Core`, `Qt6DBus`, `Qt6Gui`, `Qt6Network`, `Qt6Qml*` poza `QmlCompiler`, `Qt6Quick`, `Qt6QuickControls2*`, `Qt6QuickDialogs2*`, `Qt6QuickLayouts`, `Qt6QuickTemplates2`, `Qt6QuickTest`, `Qt6Test`, `Qt6Widgets`) oraz Add-Ons/Extensions (`Qt63D*`, `Qt6Bluetooth`, `Qt6Concurrent`, `Qt6Designer*`, `Qt6Help`, `Qt6Labs*`, `Qt6Location`, `Qt6Multimedia*`, `Qt6Nfc`, `Qt6OpenGL*`, `Qt6Pdf*` z PDFium, `Qt6Positioning*`, `Qt6PrintSupport`, `Qt6QuickEffects/Particles/Shapes/VectorImage*/Widgets`, `Qt6RemoteObjects*`, `Qt6Scxml*`, `Qt6Sensors*`, `Qt6SerialBus`, `Qt6SerialPort`, `Qt6ShaderTools`, `Qt6SpatialAudio`, `Qt6Sql`, `Qt6StateMachine*`, `Qt6Svg*`, `Qt6TextToSpeech`, `Qt6UiTools`, `Qt6WebChannel*`, `Qt6WebEngine*` + `QtWebEngineProcess.exe` [Qt LGPLv3/GPLv2/GPLv3, Chromium z LGPL-2.1 i licencjami permisywnymi], `Qt6WebSockets`, `Qt6WebView*`, `Qt6Xml`, `QtAxContainer.pyd`).
   - **Moduły Qt GPL (`GPL-3.0-only`):** `Qt6CanvasPainter`, `Qt6Charts*`, `Qt6DataVisualization*`, `Qt6Graphs*`, `Qt6HttpServer`, `Qt6Lottie*`, `Qt6NetworkAuth`, `Qt6QmlCompiler`, `Qt6Quick3D*` (11 DLL), `Qt6QuickTimeline*`, `Qt6VirtualKeyboard*` wraz z ich `.pyd` i wtyczkami QML/Qt.
   - **Narzędzia Qt (`GPL-3.0-only WITH Qt-GPL-exception-1.0`):** `assistant.exe`, `balsam*.exe`, `designer.exe`, `linguist.exe`, `lrelease.exe`, `lupdate.exe`, `qml*.exe`, `qsb.exe`, `rcc.exe`, `svgtoqml.exe`, `uic.exe`.
   - **Składniki pomocnicze w `PySide6/` i `shiboken6/`:** FFmpeg `n7.1.3` z Qt Multimedia (`PySide6/avcodec-61.dll`, `avformat-61.dll`, `avutil-59.dll`, `swresample-5.dll`, `swscale-8.dll`) pod **`LGPL-2.1-or-later`** (osobny od FFmpeg `n9.0.1` GPL aplikacji), `PySide6/opengl32sw.dll` (Mesa/LLVMpipe `MIT`/`BSD`) oraz biblioteki MSVC CRT (System Libraries wg GPLv3 §1).
2. **Dostęp do źródeł i instrukcje budowania:** wskazano dokładne archiwa `qt-everywhere-src-6.11.1.tar.xz` (`252acef8...`) i `pyside-setup-everywhere-src-6.11.1.tar.xz` (`6ffd9835...`) w `corresponding-source/upstream/`, oficjalne adresy Qt oraz przewodniki budowania na Windows.
3. **Prawa użytkownika do wymiany bibliotek LGPL (LGPLv3 §4 / LGPLv2.1 §6):** jawnie opisano, że wszystkie biblioteki LGPL (Qt LGPL, PySide6/Shiboken6, Qt FFmpeg `n7.1.3`, OpenCV `opencv_videoio_ffmpeg500_64.dll`) są ładowane dynamicznie jako osobne pliki `.dll`/`.pyd` bez barier technicznych wymiany i mogą być modyfikowane oraz podmieniane przez odbiorcę na wersje zgodne ABI.
4. **Komponenty MPL-2.0 i sposób uzyskania kodu źródłowego (MPL 2.0 §3.2 / §3.3):**
   - `orjson 3.11.9` (`MPL-2.0 AND (Apache-2.0 OR MIT)`): brak klauzuli Exhibit B; pełny kod źródłowy wraz ze wszystkimi zależnościami Rust w `https://files.pythonhosted.org/packages/source/o/orjson/orjson-3.11.9.tar.gz` oraz `https://github.com/ijl/orjson`.
   - `certifi 2026.7.22` (`MPL-2.0`): brak klauzuli Exhibit B; kod źródłowy w `https://github.com/certifi/python-certifi`, `https://pypi.org/project/certifi/2026.7.22/#files` oraz Mozilla NSS `certdata.txt`.
5. **Pozostałe ustalenia L8a:**
   - W `SOURCE_PROVENANCE_MANIFEST.json` zaktualizowano status `opencv_videoio_ffmpeg500_64.dll` (`UPSTREAM_ARCHIVE_RECOMMENDED` → `COMPLETE_IN_COMPANION_ARCHIVE`) i `telemetry_parser` (`UPSTREAM_COMMIT_PINNED` → `COMPLETE_IN_COMPANION_ARCHIVE`) z referencją do archiwów w `corresponding-source/upstream/`.
   - Uwzględniono pozostałe wykryte pakiety i binaria Pythona (`curl_cffi` `MIT` + `libcurl-impersonate`, `numpy` + OpenBLAS `BSD-3-Clause` + `msvcp140`, `pillow` `MIT-CMU` z `_avif`/`_webp`, `python-mpv` `GPL-2.0-or-later OR LGPL-2.1-or-later`, `siphash24` `Apache-2.0 OR LGPL-2.1-or-later`, `ua-generator` `Apache-2.0`, `cffi` `MIT-0`, `pyopencl`, `psutil` itd.).
6. **Zgodność z `GPL-3.0-or-later` aplikacji:** potwierdzona dla całego zestawu komponentów (kod aplikacji importuje w runtime wyłącznie moduły Qt LGPL, a całość pakietu pod `GPL-3.0-or-later` jest zgodna zarówno z modułami Qt `GPL-3.0-only`, jak i `LGPL-3.0-only`, `LGPL-2.1-or-later`, `MPL-2.0` bez Exhibit B i licencjami permisywnymi).

---

## 4. Końcowy zestaw wydaniowy `1.19.0` (`C:\_DEV\SportCamHUD-1.19.0-RC`)

Po zapisaniu zmian lokalnym commitem **`f8bd4b40c5677b194d705d83116d35d6c0a7340b`** ponownie spakowano (bez rekompilacji DLL/PYD, przy zachowaniu `APP_VERSION=1.19.0`):

| Artefakt | Rozmiar [B] | SHA-256 |
|---|---:|---|
| **`SportCamHUD-1.19.0-win64.exe`** | **444 434 513** | `6be62b6e4a1e40bde87db3cb1802a313ee4f14db88dbb8d56811430fe8899352` |
| `SportCamHUD-1.19.0-win64.exe.sha256` | 95 | `b6fa4744ac6e021452f7d475ab44124b2538a21c5562dee553623f8a7bd60699` |
| **`SportCamHUD-1.19.0-win64-portable.zip`** | **444 218 937** | `2f0cc6222cf3f5539289cb74d0aa6d9f8e84636d5badde1e938315951a66b013` |
| `SportCamHUD-1.19.0-win64-portable.zip.sha256` | 104 | `53ea75caf894200bcef122d6e552b1738cbad29338c8dcf06bee2fb54fd4b00d` |
| `corresponding-source/SportCamHUD-1.19.0-f8bd4b4-source.zip` (`5870` plików) | 96 001 209 | `f51d87f82a3027c5f8973a09b53af52a135093026fd0a3722b894f380ec09174` |
| `corresponding-source/SportCamHUD-P10.59L3-ffmpeg-sources-repacked.zip` | 1 258 956 651 | `0e94f813cb4798c31ec26492d68d934034e8a0b03f2391f7ac6cd4d2398988f1` |
| `corresponding-source/libmpv_sources/libmpv-gpl-win64-corresponding-source.zip` | 673 496 014 | `8cd2866c073ca955570520e26b5541866f8aa3b58a250321becd7a96fc9facaa` |
| `validation/SportCamHUD-248dee8d-to-f8bd4b40.bundle` | 221 216 | `37fbaddebd9bf5c03e491380d73ca901161488ccffa30666a9aface6db4ef9dd` |

### Jednoznaczny wykaz plików do publikacji na GitHub Releases (`1.19.0`)

1. **Wydanie aplikacyjne `v1.19.0`:**
   - `SportCamHUD-1.19.0-win64.exe` + `SportCamHUD-1.19.0-win64.exe.sha256`
   - `SportCamHUD-1.19.0-win64-portable.zip` + `SportCamHUD-1.19.0-win64-portable.zip.sha256`
   - `CHANGELOG.md`, `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `portable_manifest.json`, `sfx_build_info.json`, `SHA256SUMS.txt`
   - `corresponding-source/SportCamHUD-1.19.0-f8bd4b4-source.zip`
   - `corresponding-source/SportCamHUD-P10.59L3-ffmpeg-sources-repacked.zip` (+ `ffmpeg-n9.0.1-gpl-source-manifest.json`, `bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json`, `corresponding_source_report.json`)
   - `corresponding-source/libmpv_sources/libmpv-gpl-win64-corresponding-source.zip`
   - `corresponding-source/native_snapshots/sc_h_*.zip` (7 snapshotów `SC_H`)
   - `corresponding-source/upstream/*` (`qt-everywhere-src-6.11.1.tar.xz`, `pyside-setup-everywhere-src-6.11.1.tar.xz`, `opencv-python-93.tar.gz`, `opencv-40738fb16ceddb5fb3fea747585f7ce6abb0605b.tar.gz`, `opencv_3rdparty-664c0098dcb47b361f20c1d6a518653c23f5f2b5.tar.gz`, `telemetry-parser-d45ebf2afce85fa691838fd32b3da8ae2fcac773.tar.gz`, `qt-upstream.sha256`, `pyside-upstream.sha256`, `README.md`, `SHA256SUMS.txt`)
2. **Paczki runtime (`runtime-p10-59l4` / `runtime-release/`):**
   - `runtime-release/*` (`sportcamhud-runtime-app-win-x64.zip`, `sportcamhud-runtime-common-ffmpeg-win-x64.zip`, `sportcamhud-runtime-common-telemetry-win-x64.zip`, `sportcamhud-runtime-generic-ffmpeg-nvenc130-pascal-win-x64.zip`, `sportcamhud-runtime-generic-ffmpeg-nvenc131-win-x64.zip`, 7 archiwów `sc-h-*-win-x64.zip`, `runtime_release.json`, `SHA256SUMS.txt`).

---

## 5. Wynik kontroli końcowej i testów

1. **Ścisła bramka GPL (`tools/create_corresponding_source_archives.py` bez `--audit-only`):** **`EXIT=0`**, `ready_for_gpl_binary_release: true`, `blocked_binaries: []`, `blocked_assets: []`.
2. **Testy `pytest` (przed commitem: `7` modułów / po commicie `f8bd4b4`: `4` moduły licencyjne, pinów, SFX i AutoUpdate):** **`80 passed` (`EXIT=0`)** przed commitem i **`24 passed` (`EXIT=0`)** po commicie.
3. **Provisioning i ABI:** `provision_runtime.py --check` (`EXIT=0`); `runtime_dist_check.py --dev-tree --load-intel` (`EXIT=0`, `manifest_files_checked=27`, `native_imports_checked=32`, `intel_load.loaded=true`); `runtime_dist_check.py <stage> --load-intel` (`EXIT=0`, `manifest_files_checked=26`, `native_imports_checked=30`, `problems=[]`).
4. **Niezmienione piny (`21/21` wewnątrz `SportCamHUD-1.19.0-win64-portable.zip`):** potwierdzone dokładne SHA-256 dla FFmpeg CLI (`2ff19c0b...`, `e9854a5b...`), Shared Modern (`3865939b...`..`5e426dc9...`), Shared Pascal (`8814dd52...`..`f33c696e...`), `libmpv-2.dll` (`1323a467...`), `telemetry_parser` (`32e8a0a2...`) oraz wszystkich 7 bibliotek `SC_H` (`976dbb90...`, `b22f539d...`, `9a521957...`, `13b67e50...`, `f0ff449e...`, `7110b6c8...`, `8bb2a2a8...`).
5. **Testy SFX i AutoUpdate na nowym `SportCamHUD-1.19.0-win64.exe`:**
   - `SportCamHUD-1.19.0-win64.exe --sfx-extract-only --sfx-verify --sfx-quiet`: **`SFX_EXIT=0`**, `verified_ok=7092`, `missing=[]`, `mismatch=[]`, `runtime_dist_check --load-intel` `OK`.
   - `src.auto_update.verify_sfx_executable(...)`: **`True`** (`1.19.0`, SHA-256 i CRC OK).
   - `SportCamHUD-1.19.0-win64.exe --sfx-update --sfx-reinstall --sfx-extract-only --sfx-verify --sfx-quiet`: **`SFX_UPDATE_EXIT=0`**, zachowane `def_layout.json` oraz własny preset użytkownika (`layout=True`, `preset=True`). *(Uwaga diagnostyczna: wcześniejsza próba z samym `--sfx-update --sfx-quiet` bez `--sfx-extract-only` uruchomiła GUI w katalogu tymczasowym i zwróciła `-1` po wymuszonym zatrzymaniu procesu testowego — zachowanie zgodne z projektem rollbacks; w teście bez uruchamiania GUI użyto `--sfx-extract-only`).*
6. **Integralność wszystkich sum kontrolnych w `C:\_DEV\SportCamHUD-1.19.0-RC`:**
   - `SHA256SUMS.txt` (`70/70`), `corresponding-source/SHA256SUMS-L8A.txt` (`1/1`), `corresponding-source/upstream/SHA256SUMS.txt` (`9/9`), `validation/SHA256SUMS.txt` (`1/1`), `runtime-release/SHA256SUMS.txt` (`2/2`): **`0` niezgodności**.
   - `git bundle verify validation/SportCamHUD-248dee8d-to-f8bd4b40.bundle`: **`okay`** (`HEAD = f8bd4b40c5677b194d705d83116d35d6c0a7340b`).
7. **Dostępność raportów L8a z RTX, Surface i DELLUCK:** sprawdzono lokalny katalog `Raporty/`, `C:\_DEV\SportCamHUD-raporty\Raporty` oraz zdalną gałąź `origin/reports` — obecne są wyłącznie raporty `RAPORT_GENERIC_P10_59L8_RELEASE_CANDIDATE_1_19_0.md` i `RAPORT_GENERIC_P10_59L8A_FINAL_GMCTECR7.md` (AMD). **Raportów L8a z RTX, Surface i DELLUCK brak.**

---

## 6. Pozostałe blokery i decyzja końcowa

1. **Brak raportu L7b/L8a RTX (`RTX 5070 Ti`):** wymagana walidacja poprawki kolejki CPU (L6/L7a) oraz izolacji konfiguracji/fontów użytkownika.
2. **Brak raportu L7b/L8a Surface (`Intel Iris Xe`):** wymagana walidacja poprawki kolejki CPU (L6/L7a) oraz izolacji konfiguracji/fontów użytkownika.
3. **Brak raportu L7b/L8a DELLUCK (`Quadro P400 + Intel UHD 730`):** wymagane ponowne przejście naprawionego `test_qp_stats_real_4k_export` i podpisanie RC.
4. **Etap po domknięciu pkt 1–3:** wypchnięcie `main`, publikacja wydania `1.19.0` i `runtime-release` na GitHub Releases oraz odrębna budowa/walidacja pakietu MSIX.

- **Zgodność licencyjna, noty i kompletność Corresponding Source (`1.19.0` RC):** **`GO`**
- **Publikacja publiczna `1.19.0` na GitHub Releases / push `main`:** **`NO-GO`** *(do czasu dostarczenia raportów z RTX, Surface i DELLUCK)*
