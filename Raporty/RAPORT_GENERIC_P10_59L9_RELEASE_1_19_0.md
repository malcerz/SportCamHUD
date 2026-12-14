# SportCamHUD — P10.59L9: finalna publikacja `1.19.0` na GitHub Releases

- **Data:** 2026-12-14
- **Stanowisko koordynujące publikację:** AMD (`GMCTecR7`, Windows 11 x64, Python `3.14.7`)
- **Katalog projektu:** `C:\_DEV\SportCamHUD-generic`
- **Katalog wydaniowy:** `C:\_DEV\SportCamHUD-1.19.0-RC`
- **Końcowy commit (`main`):** **`cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd`** *(wypchnięty na `origin/main` bez force push)*
- **Tag wydania `1.19.0`:** **`portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd`**
- **Adres publicznego wydania:** `https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd`
- **Bezpośredni adres pobrania EXE:** `https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd/SportCamHUD-1.19.0-win64.exe`
- **Rozmiar i SHA-256 EXE:** **`444 454 581 B`**, SHA-256 **`19997f6e8f6503eca02df9b21b6c959f7e35a9e8f56dc112e884a79b7d4fe173`**
- **Rozmiar i SHA-256 ZIP portable:** **`444 239 005 B`**, SHA-256 **`e150be8af9282b41d660d11cc2a4f983714d9ce66727e04ccf3f16a1efd7e2c4`**
- **Status publikacji:** **`GO — OPUBLIKOWANE PUBLICZNIE JAKO STABILNE I LATEST`**

---

## 1. Integracja ostatniej poprawki L8e (`DELLUCK`)

1. Przeczytano raporty końcowe: `RAPORT_GENERIC_P10_59L8B_FINAL_LICENSE_COMPLIANCE.md`, `RAPORT_GENERIC_P10_59L8C_FINAL_MALCERZPC.md`, `RAPORT_GENERIC_P10_59L8C_FINAL_SURFACEMAL.md` oraz `RAPORT_GENERIC_P10_59L8E_FINAL_DELLUCK.md` (wszystkie stanowiska `GO`).
2. Utworzono niezależną kopię zapasową stanu i danych użytkownika przed pracami w `D:\SportCamHUD-L9-backup-20261214-144948` (`def_layout.json` SHA-256 `CD7F8490986FAB901F4AE2AEF10F5FD40EED571AA0353A151DE89D0ACBF2D435`, `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD`, stan Git).
3. Pobrano `Raporty/P10_59L8E_AMD/L8e.patch` z `origin/reports` z zachowaniem oryginalnych bajtów (`2 171 B`), potwierdzono SHA-256 `b153354ec41f562f56a53284602daaeec9e48b1eaf1a538d93fe201ab835e5cf`, sprawdzono `git apply --check` (`rc=0`), zastosowano wyłącznie do `tests/test_nvidia_qp_stats.py` (`+8/-2`) i zapisano lokalny commit `93b6b38fc716d45c0c0ba20ca7c5b6a766ddaacd`.
4. Zweryfikowano zgodność hasha drzewa Git z `TRANSFER.md`: `git rev-parse HEAD^{tree}` = **`8cd94ab23b8e0d6cbe59f9e39a1da174d86dfde8`** (**MATCH**). Kod produkcyjny aplikacji pozostał niezmieniony.

---

## 2. Końcowa kontrola licencyjna i Corresponding Source

Zachowano wszystkie ustalenia L8b i uzupełniono wyłącznie faktycznie brakujące elementy dla komponentów Qt 6.11.1 / PySide6 6.11.1:

1. **FFmpeg `n7.1.3` (`LGPL-2.1-or-later`) dystrybuowany przez Qt Multimedia (`PySide6/avcodec-61.dll`, `avformat-61.dll`, `avutil-59.dll`, `swresample-5.dll`, `swscale-8.dll`):**
   - Zweryfikowano konfigurację budowania bezpośrednio z `avutil_configuration()` w `PySide6/avutil-59.dll` oraz ze skryptu Qt Coin w `qt-everywhere-src-6.11.1/coin/provisioning/common/windows/install-ffmpeg.ps1` i `ffmpeg_config_options.txt`:
     `--prefix=/c/FFmpeg-n7.1.3/build/msvc/installed --disable-programs --disable-doc --disable-debug --enable-network --disable-lzma --enable-pic --disable-vulkan --disable-v4l2-m2m --disable-decoder=truemotion1 --enable-zlib --extra-cflags='-IC:/zlib-1.3.1/build/amd64' --extra-ldflags='-LIBPATH:C:/zlib-1.3.1/build/amd64' --toolchain=msvc --enable-shared --disable-static`.
   - Pobrano i dołączono do `corresponding-source/upstream/` oraz do wydania GitHub dokładne archiwum źródłowe z `install-ffmpeg.ps1`: `FFmpeg-n7.1.3.tar.gz` (`15 908 274 B`, **SHA-1 `27051817deec88bed3b9652d49f9127d22268d83`** — zgodny co do bajtu z sumą weryfikowaną przez Qt Coin, SHA-256 `e0b04c4b43d7e6d67cb6710334fb513adf13ac860532f30e1d0ac4c231f232fb`), wraz z powiązanym `zlib-1.3.1.tar.gz` (`1 512 791 B`, SHA-256 `9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23`).
   - Skopiowano pełny zestaw tekstów licencyjnych i atrybucji z `qtmultimedia/src/3rdparty/ffmpeg/` do `licenses/Qt_FFmpeg_n7_1_3/` (`qt_attribution.json`, `LICENSE.LGPL-2.1-or-later.txt`, `LICENSE.Zlib.txt`, `LICENSE.IJG.txt`, `LICENSE.BSL-1.0.txt`, `LICENSE.BSD-2-Clause.txt`, `LICENSE.BSD-Source-Code.txt`, `LICENSE.ISC.txt`, `LICENSE.MIT.txt`).
2. **Pozostałe moduły Qt/PySide6 6.11.1:** zweryfikowano pełne pokrycie wszystkich `143` bibliotek `Qt6*.dll`, `59` modułów `Qt*.pyd`, `18` narzędzi/procesów `.exe`, wtyczek `plugins/` (w tym `assimp.dll`, `qopensslbackend.dll`, `ffmpegmediaplugin.dll`) i `qml/` (dopisano jawnie `Qt5Compat` w `qml/Qt5Compat/`), a także `PySide6/opengl32sw.dll` (Mesa 11.2.2 / LLVM, `MIT`/`BSD`). Wszystkie źródła Qt 6.11.1 oraz PySide6/Shiboken6 6.11.1 są zawarte w `qt-everywhere-src-6.11.1.tar.xz` i `pyside-setup-everywhere-src-6.11.1.tar.xz`.
3. **Commit dokumentacji licencyjnej:** `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`SOURCE_PROVENANCE_MANIFEST.json`, `THIRD_PARTY_NOTICES.txt`, `licenses/Qt_PySide6.txt`, `licenses/Qt_FFmpeg_n7_1_3/*`).
4. **Ścisła bramka GPL i testy kontrolne:**
   - `tools/create_corresponding_source_archives.py` (bez `--audit-only`): **`EXIT=0`**, `ready_for_gpl_binary_release: true`, `blocked_binaries: []`, `blocked_assets: []`.
   - Ukierunkowane testy `pytest` (`test_p10_59l_license_compliance.py`, `test_auto_update.py`, `test_ffmpeg_gpl_pins.py`, `test_runtime_release_provisioning.py`): **`29 passed in 43.01s` (`EXIT=0`)**.

---

## 3. Finalny pakiet `1.19.0` i niezmienione piny

1. Zachowano `APP_VERSION='1.19.0'` (`APP_BUILD_COMMIT='cb3b6fc'`) i nie przebudowywano żadnych bibliotek natywnych ani FFmpeg/libmpv.
2. Kontrola pinów i ABI:
   - `tools/provision_runtime.py --check` (`common,amd,intel,nvidia,generic,generic_pascal,app`): **`provision: OK`** (`EXIT=0`).
   - `tools/runtime_dist_check.py` na drzewie roboczym (`--dev-tree --load-intel`) oraz na zbudowanym stage (`--load-intel`): **`ok: true`**, `manifest_files_checked=26`, `native_imports_checked=30`, `intel_load.loaded=true`, `problems=[]`.
   - Wewnątrz `SportCamHUD-1.19.0-win64-portable.zip` potwierdzono **`25/25`** pinów SHA-256 (wszystkie biblioteki `SC_H`, FFmpeg CLI/Modern/Pascal, `libmpv-2.dll`, `telemetry_parser` oraz `wzor/rower_ico.png`).
3. Artefakty wygenerowane w `C:\_DEV\SportCamHUD-1.19.0-RC`:
   - `SportCamHUD-1.19.0-win64.exe` (`444 454 581 B`, SHA-256 `19997f6e8f6503eca02df9b21b6c959f7e35a9e8f56dc112e884a79b7d4fe173`, `build_id=1.19.0-cb3b6fc-e150be8af9282b41`) + `.sha256` + `sfx_build_info.json`
   - `SportCamHUD-1.19.0-win64-portable.zip` (`444 239 005 B`, SHA-256 `e150be8af9282b41d660d11cc2a4f983714d9ce66727e04ccf3f16a1efd7e2c4`, `7102` pliki) + `.sha256` + `portable_manifest.json`
   - `corresponding-source/SportCamHUD-1.19.0-cb3b6fc-source.zip` (`96 020 881 B`, `5879` plików, SHA-256 `7f093ad5fa0774a2944cd62c71753f030e238411798787b3e02a150abea1449e`)
   - `SHA256SUMS.txt` (`81/81` zweryfikowanych), `upstream/SHA256SUMS.txt` (`10/10`), `runtime-release/SHA256SUMS.txt` (`2/2`)
   - `RELEASE_NOTES_1_19_0.md` (PL i EN) oraz `CHANGELOG.md`
4. Kontrola SFX na nowym EXE (`D:\SportCamHUD-L9-stage\sfx_iso`):
   - `--sfx-extract-only --sfx-verify --sfx-quiet`: **`EXIT=0`**, `verified_ok=7101`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]`.
   - `--sfx-update --sfx-reinstall --sfx-extract-only --sfx-verify --sfx-quiet`: **`EXIT=0`**, prywatny `def_layout.json` i presety zachowane co do bajtu.
   - `src.auto_update.verify_sfx_executable(...)`: **`True`**.

---

## 4. Publikacja na GitHub (`main`, paczki runtime i `1.19.0`)

1. **Gałąź `main`:** wypchnięto bez force push (`248dee8..cb3b6fc main -> main`).
2. **Paczki runtime na GitHub Releases:**
   - Opublikowano `runtime-p10-59l3` (`https://github.com/malcerz/SportCamHUD/releases/tag/runtime-p10-59l3`) wraz z `SportCamHUD-P10.59L3-ffmpeg-sources-repacked.zip`, `ffmpeg-n9.0.1-gpl-source-manifest.json`, `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `SHA256SUMS.txt`.
   - Opublikowano `runtime-p10-59l4` (`https://github.com/malcerz/SportCamHUD/releases/tag/runtime-p10-59l4`) wraz z `libmpv-gpl-win64-corresponding-source.zip`, `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `SHA256SUMS.txt`.
   - Zweryfikowano pobranie i integralność członków wszystkich **`12/12` unikalnych `download_url`** z manifestów provisioningu (`runtime-p10-48`, `runtime-p10-59l3`, `runtime-p10-59l4`, 7 tagów `sc_h_*`).
3. **Wydanie aplikacyjne `1.19.0` (`portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd`):**
   - Utworzono najpierw jako `draft`, załączono **`39` plików** (EXE, ZIP portable, pliki `.sha256` i `SHA256SUMS.txt`, źródła aplikacji `cb3b6fc`, źródła FFmpeg `n9.0.1` + `n7.1.3` + `zlib 1.3.1`, źródła `libmpv`, `Qt 6.11.1`, `PySide6/Shiboken6 6.11.1`, `OpenCV 5.0.0.93`/`opencv_3rdparty`, `telemetry-parser`, `7` snapshotów `SC_H`, manifesty, `LICENSE`, `THIRD_PARTY_NOTICES.txt`, `SportCamHUD-1.19.0-licenses.zip`, `CHANGELOG.md`, `README_REBUILD.md`). Wszystkie załączniki mieszczą się poniżej limitu 2 GiB GitHub Releases i przeszły kontrolę `state == "uploaded"`, rozmiaru oraz digestu SHA-256.
   - Opublikowano jako stabilne i `Latest` (`draft=false`, `prerelease=false`, `--latest`). Historyczne wydania i historia Git pozostały nienaruszone.

---

## 5. Weryfikacja publicznego AutoUpdate (`1.18.0` -> `1.19.0`)

Wykonano pełny test na rzeczywistym publicznym feedzie `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest` (bez `GH_TOKEN`, bez serwera lokalnego) w izolowanym katalogu `D:\SportCamHUD-L9-stage\au_iso` (zainstalowane publiczne `1.18.0`):

1. **Uwaga naprawcza w trakcie testu:** pierwszy odczyt wykrył, że utworzenie `runtime-p10-59l4` wcześniej ustawiło flagę `Latest` na tag runtime; przełączono `--latest` bezpośrednio na `portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` i zweryfikowano odpowiedź `/releases/latest` przed kontynuacją.
2. **Wykrycie i wybór instalatora przez `1.18.0`:** `AutoUpdateManager.check_now(manual=True)` zwrócił `status='update_available'`, `available_version='1.19.0'`, `tag_name='portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd'`, `asset_name='SportCamHUD-1.19.0-win64.exe'` (`444 454 581 B`).
3. **Pobranie i SHA-256:** pobrano publiczny `SportCamHUD-1.19.0-win64.exe` z `github.com`, potwierdzono SHA-256 `19997f6e8f6503eca02df9b21b6c959f7e35a9e8f56dc112e884a79b7d4fe173` i integralność SFX.
4. **Aktualizacja i ponowne uruchomienie:** `launch_verified_installer` uruchomił instalację aktualizacyjną (`--sfx-update --sfx-relaunch --sfx-cleanup-installer --sfx-quiet`), podmienił instalację na `1.19.0 cb3b6fc`, ponownie uruchomił aplikację (`pid=11000`), potwierdził znacznik startu (`relaunch startup verified; installer exiting cleanly`) i zamknął testowany proces bez pozostawienia procesów potomnych.
5. **Zachowanie danych prywatnych:** **`7/7` prywatnych plików testowych** (`%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`, `<install>\def_layout.json`, prywatne presety w profilu i w instalacji, prywatny font `fonts/Digital-7-Private.ttf`, własna grafika `wzor/my_custom_icon.png`, `export_queue.json`) zachowało identyczne SHA-256. Rzeczywista instalacja użytkownika oraz repozytoryjny `def_layout.json` pozostały nienaruszone.

---

## 6. Pozostałe uwagi (nieblokujące)

1. **MSIX / Microsoft Store:** zgodnie z zakresem zadania pozostawione jako osobny etap po publikacji na GitHub.
2. **Uwagi z raportów wcześniejszych:** nieblokujący skan `REPO.rglob("*.ttf")` w `tests/test_p10_59l6_fonts_layout_and_apply.py` (katalog `scratch/` na `SURFACEMAL`) oraz tryb diagnostyczny child `NVIDIA_RENDER_CHILD_PROCESS=1` (`DELLUCK` L8e) nie wpływają na produkcyjną wersję `1.19.0`.
