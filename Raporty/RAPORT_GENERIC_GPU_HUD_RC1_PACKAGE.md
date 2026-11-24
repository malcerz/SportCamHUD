# Generic GPU HUD — Release Candidate 1: pakiet do testów Intel/NVIDIA

Data: **2026-11-17**, Europe/Warsaw. Repo `C:\_DEV\SportCamHUD-generic`.

**STATUS: PASS — przygotowanie i lokalna weryfikacja pakietu RC1. Intel/NVIDIA hardware: NOT TESTED.** W tej sesji wykonano **ZERO eksportów MP4**, bez benchmarku AMD i bez pełnego pytest.

## Pakiet i identyfikatory

- ZIP: **`C:\_DEV\SportCamHUD-packages\SportCamHUD_Generic_GPU_HUD_RC1.zip`**.
- Rozmiar: **281 144 615 B** = **268.12 MiB** (281.14 MB).
- SHA-256 ZIP: **`71f41ad0403d8c85fe13e9e3c069651039f7ee070c2b18a7808f83507aab0a29`**.
- Osobny plik sumy: `C:\_DEV\SportCamHUD-packages\SportCamHUD_Generic_GPU_HUD_RC1.zip.sha256`.
- 595 plików w jednym katalogu `SportCamHUD_Generic_GPU_HUD_RC1/`; 594 payloady objęte `SHA256SUMS.json`, sam manifest objęty sumą całego ZIP.
- Identyfikator: **Generic-GPU-HUD-RC1-2026-11-17**; aplikacja bazowa 1.15.
- HEAD: **`e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802`**, branch `main`, zmodyfikowany working tree.
- SHA-256 zestawu aktualnych plików src/tools/tests: **`07c586a8bacda571256139d84d8d8f063ac7bc742a94d5289351460cb43bbe12`**; lista składowa w `RC1_VERSION.json`. Pozostałe pliki, w tym launchery, zasoby i instrukcje, są w pełnym manifeście SHA256SUMS.

Nie używano git archive, poprzedniego ZIP ani historycznego pakietu jako źródła aplikacji. Po rozpakowaniu porównano wszystkie objęte identyfikatorem źródła z bieżącym working tree: identyczne. Nie nadpisano ani nie usunięto wcześniejszych pakietów. Archiwum utworzono bez wielkiej kopii staging w repozytorium; tymczasową ekstrakcję w katalogu packages usunięto po zakończeniu procesów weryfikacji.

## Źródła i zachowane poprawki

Przeczytano AGENTS.md oraz wymagane raporty FINAL_LIFECYCLE_VALIDATION, QUEUE_EOF_P0 i MAIN_INTEGRATION. Sprawdzono status i HEAD przed zmianami; zapisano `GENERIC_GPU_HUD_RC1/status_before.txt`.

Aktualne źródła zawierają:

- Direct2D GPU HUD i probe pełnego Direct2D 1.1/DWrite/WIC;
- ograniczenie źródłowego clip dla pitch, pod makrami Generic;
- migrację efektywnej geometrii v1/v2 i square/rounded;
- istniejące warianty igły/gauge oraz segmentów baterii;
- `_PipeQueueProducer`, FIFO EOF, drain i weryfikowaną promocję gotowego pliku;
- watchdog braku postępu i lock obejmujący cały native finish;
- blokadę CPU fallbacku, gdy flaga ma wartość 0;
- generation-tagged anulowanie, ponowny eksport oraz aktualny scenariusz queue/queue_restart;
- natywne segmenty/cięcia A/B ABI v2 i aktualny export view HUD/FIT.

Indeks plików, linii i sum: `GENERIC_GPU_HUD_RC1/source_audit.json`. Nie deklaruję nowej sprzętowej walidacji tych algorytmów: ich implementacje nie zostały zmienione w RC1, a P0/P1 pozostają historycznymi dowodami dla poprzedniej biblioteki.

## DLL i pochodzenie

Oczekiwana sprawdzona DLL `build/generic_gpu_hud_real_validation/telem_d3d11_generic.dll` nadal ma SHA-256 **`586f89a0b3a8fb5af4b6fc4a56e9f297b3680fe0ceb67f0a94a802c138815253`** i pozostała nietknięta.

Jej manifest zawierał wyłącznie 12 CPP, bez pełnego zapisu nagłówków. Historyczny snapshot pozwala sprawdzić część nagłówków repozytorium, ale nie pełną kompilacyjną zależność FFmpeg/SDK. Nie dopisano do starego manifestu retrospektywnego poświadczenia. Zgodnie z poleceniem wykonano **świeży izolowany build MSVC x64**:

```powershell
python tools/build_generic_d3d11.py --gpu-hud --output-dir build/generic_gpu_hud_rc1
```

RC1 DLL: **`build/generic_gpu_hud_rc1/telem_d3d11_generic.dll`**.

SHA-256: **`1275ee5b2339b610531792f9590b3208d0284cc11a427847501dd9013b0b3fd1`**.

**To nie jest binarnie ta sama biblioteka, którą testowano na AMD. Świeżej DLL RC1 nie eksportowano na AMD.** Sumy wszystkich 12 CPP są takie same jak w manifeście sprawdzonej biblioteki; brak historycznej pełnej listy nagłówków uniemożliwiał udowodnienie całej starej kompilacji. Nowa biblioteka ma własne pochodzenie i oczekuje końcowych testów sprzętowych.

MSVC x64 14.44.35207. Manifest schema 2 obejmuje **90 lokalnych wejść** (w tym **76 nagłówków**), builder i przypięty manifest FFmpeg oraz **269 rekordów sum nagłówków zewnętrznych** SDK/toolchain. Zależności nagłówkowe pochodzą z faktycznego, także zlokalizowanego, `/showIncludes` kompilatora. Nie dołączono toolchaina ani systemowych nagłówków do ZIP; zachowano nazwy i sumy w metadanych. Plik: `telem_d3d11_generic.build.json`. Wszystkie lokalne wejścia manifestu nadal odpowiadają aktualnym sumom.

Kontrole:

| Kontrola | Wynik |
|---|---|
| Build MSVC x64 | PASS |
| Generic ABI | v2 |
| tg_hud_is_supported | true |
| tg_verify_libav_abi | rc=0, ABI_OK |
| FFmpeg shared runtime | avcodec 63.1.101, avformat 63.1.101, avutil 61.1.101, przypięte 9.0.1 |
| Eksporty | 31; obecne get_abi_version, hud_is_supported, verify_libav_abi, pipeline open/step/cancel/finish, telemetry/HUD/preview |
| Zależności Generic | avcodec/avformat/avutil, D3D11/DXGI/D2D/COM/DWrite/GDI, VC++/Windows CRT |
| Obowiązkowe importy CUDA/NVENC | brak nvcuda.dll, nvEncodeAPI64.dll, cudart |

Dowody: `build.log`, `exports.txt`, `rc1_dependents.txt`, `final_checks.json`. Generic nadal ładuje swoje zależności FFmpeg z runtime/generic/bin. Systemowe biblioteki sterownika enkodera są rozwiązywane dopiero dla wybranego GPU; testowaniem importu nie dowodzi się poprawności QSV/NVENC.

## Zawartość i wykluczenia

Dołączono aktualne src (wraz ze źródłami natywnymi), potrzebne zasoby ikon/wzor, launchery, pyproject, wybrane aktualne testy i narzędzia, izolowaną DLL RC1 i manifest, bieżący runtime z zachowaniem podziału vendorów, FFmpeg, FFprobe, libmpv-2.dll, oba parsery telemetryczne i istniejące informacje licencyjne. Stare backupy DLL, import libs i pliki obiektowe są wykluczone.

Instrukcje w katalogu głównym ZIP: `README_RC1.md`, `TEST_INTEL.md`, `TEST_NVIDIA.md`, `CONTENTS_RC1.md`. `Start_Generic_GPU_HUD_RC1.cmd` pozwala opcjonalnie uruchomić GUI z izolacją APPDATA/LOCALAPPDATA/config i wskazaniem izolowanej DLL; domyślnie nie włącza GPU HUD. Procedura A/B używa istniejącego kanonicznego harnessu, nie nowego konkurencyjnego renderera/harnessu.

**Prywatnego def_layout.json nie spakowano i nie zmieniono.** Pakietowa kopia jest wygenerowana przez aktualny `src.gui.layout_manager.default_layout(3840,2160)`. Do pomiarów operator przekazuje jeden jawny `-Layout` dla A i B; nie zmienia to źródłowego pliku użytkownika ani algorytmów HUD.

Nie dołączono .git, scratch, cache, logów, starych ZIP, MP4/FIT/GPX, ustawień/kont/tokenów użytkownika, środowiska venv/Pythona, toolchainów, pełnych zrzutów GPU. Kontrola nazw i rozszerzeń całego ZIP oraz integralność po ekstrakcji: PASS. Statyczny przegląd potencjalnych literalnych sekretów źródeł wykazał tylko nazwy plików/identyfikatory magazynu poświadczeń, nie poświadczenia; plików użytkownika nie pobierano do pakietu.

## Środowisko

- Windows 10/11 x64, aktualny sterownik Intel/NVIDIA z D3D11 i Direct2D 1.1.
- **CPython 3.14 x64**, lokalnie sprawdzony 3.14.7. Wbudowane pyd wymagają python314/cp314; ogólne requires-python pyproject nie znosi tego wymagania binarnego RC1.
- VC++ Redistributable 2015–2022 x64 i systemowy Vulkan loader `vulkan-1.dll` wymagany przez libmpv.
- `requirements-rc1.txt`: PySide6 6.11.1, NumPy 2.5.1, Pillow 12.3.0, opencv-python 5.0.0.93, fitparse 1.2.0, orjson 3.11.9, python-mpv 1.0.8, pyopencl 2026.1.2, requests 2.34.2, psutil 7.2.2, pytest 9.1.1; zależności przechodnie dostarcza pip.
- Wybrany font layoutu musi być dostępny i identycznie rozwiązywany w A/B. Nie kopiowano prywatnych fontów z profilu użytkownika.

Interpreter i pakiety pip nie są spakowane. Kontrola importów używała istniejącego lokalnego środowiska; czysta instalacja venv na Intel/NVIDIA: **NOT TESTED**. Instrukcja podaje tworzenie venv i instalację przypiętych zależności. Nie jest wymagany CUDA Toolkit ani kompilator do uruchomienia gotowej biblioteki.

## Aktualizacja kanonicznego harnessu

`tools/validate_generic_gpu_hud_vendor.ps1` obsługuje teraz AMD, Intel i NVIDIA oraz `-HudRenderer Pillow|Direct2D`, jawny `-Encoder` zgodny z vendorem i `-Layout`. Domyślny wariant harnessu Direct2D jest jego jawnym testowym wyborem; aplikacja nadal ma GPU HUD OFF.

NVIDIA mapowane jest na PCI 0x10de i hevc_nvenc; Intel na 0x8086 i hevc_qsv. Niedozwolony encoder innego vendora jest odrzucany przed preflightem. Oba warianty A/B zachowują Generic D3D11 i ten sam sprzętowy encoder, bez CPU/MF fallbacku. Balanced wybrano jawnie przez istniejącą kontrolkę; sprawdzane są accepted target/max 40/50 Mbps, tryb HUD i dokładna liczba klatek.

`cut_export_probe.py` dostał opcjonalne `--layout-file`; po wczytaniu projektu używa istniejącej procedury przygotowania HUD dla tego layoutu. Zapisuje SHA efektywnego układu. Harness zapisuje też SHA źródłowego MP4/FIT/layoutu. Nowa ścieżka jest sprawdzona składniowo i jednostkowo; end-to-end tych nowych argumentów bez eksportu pozostaje do weryfikacji na docelowych GPU.

## Gotowe polecenia Intel i NVIDIA

Po rozpakowaniu do nowego katalogu, utworzeniu/aktywowaniu venv i instalacji requirements, w katalogu głównym pakietu:

```powershell
python tools/verify_generic_gpu_hud_rc1.py
$dll=(Resolve-Path .\build\generic_gpu_hud_rc1\telem_d3d11_generic.dll).Path
$video='E:\Media\GX020079.mp4'
$fit='E:\Media\GX020079.fit'
$layout='E:\Media\GX020079.layout.json'
```

Ścieżki E:\Media są przykładowym miejscem dostarczenia zewnętrznej, kanonicznej pary i tego samego layoutu. Pakiet nie zawiera mediów. Najpierw preflight (bez eksportu); przy wielu adapterach dodać ten sam jawny -AdapterIndex do A/B.

**Intel Iris Xe / UHD:**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor Intel -Dll $dll -CheckOnly
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor Intel -Dll $dll -Encoder hevc_qsv -HudRenderer Pillow -Video $video -Fit $fit -Layout $layout -OutputDir .\results\Intel_A_Pillow -MaxFrames 120 -NoDebugDump
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor Intel -Dll $dll -Encoder hevc_qsv -HudRenderer Direct2D -Video $video -Fit $fit -Layout $layout -OutputDir .\results\Intel_B_Direct2D -MaxFrames 120 -NoDebugDump
```

**NVIDIA RTX 5070 Ti:**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor NVIDIA -Dll $dll -CheckOnly
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor NVIDIA -Dll $dll -Encoder hevc_nvenc -HudRenderer Pillow -Video $video -Fit $fit -Layout $layout -OutputDir .\results\NVIDIA_A_Pillow -MaxFrames 120 -NoDebugDump
powershell -NoProfile -ExecutionPolicy Bypass -File tools/validate_generic_gpu_hud_vendor.ps1 -Vendor NVIDIA -Dll $dll -Encoder hevc_nvenc -HudRenderer Direct2D -Video $video -Fit $fit -Layout $layout -OutputDir .\results\NVIDIA_B_Direct2D -MaxFrames 120 -NoDebugDump
```

Opcjonalny Quadro P400: ta sama procedura z jego jawnym AdapterIndex i osobnymi folderami, również tylko Generic D3D11/hevc_nvenc. Sprawdzić wsparcie Main10/HLG i gotowość D2D przed pomiarem; odmowa oznacza UNSUPPORTED, nie zgodę na zmianę enkodera/formatu tylko w jednym wariancie. Nie ekstrapolować wyniku P400 na RTX.

Na każdym GPU najwyżej A i B po 120 klatek, bez automatycznych powtórek. Zachować identyczne MP4/FIT/layout/encoder/balanced/40–50 Mbps/source 4K, orientację i zakres. Wariant Pillow to renderer HUD na CPU, **nie eksport CPU x265**. Nie czyścić cache między A/B; nie zmieniać ustawień podglądu. NoDebugDump wyłącza pełne readbacki GPU, pozostawiając zwykły mały podgląd aplikacji. Audio w LIVE MUX pochodzi bezpośrednio z oryginalnego MP4 — bez ekstrakcji i plików pośrednich.

Decyzja o domyślnym GPU HUD ma być później per GPU/sterownik: najpierw poprawność/ghosting/format/orientacja/synchronizacja i cykl życia, potem czasy HUD, pipeline_fps i session_fps. Porównać input_identity oraz effective_layout_sha256, actual_backend/encoder, accepted parametry, 120/120, native finish, ffprobe i exit; klatki 0/30/47/90/119 obejrzeć po pomiarze. CheckOnly lub sam ffprobe nie stanowią sprzętowego PASS ani dowodu parytetu.

## Lokalna weryfikacja i bezpieczeństwo

| Sprawdzenie | Wynik |
|---|---|
| Testy nowych narzędzi | **19 PASS / 0 FAIL**, 1.88 s |
| Parser istniejącego harnessu + rozszerzenie NVIDIA | PASS |
| Odrzucenie cross-vendor encoder przed inicjalizacją | PASS (3 przypadki negatywne) |
| Integralność ZIP, CRC i wszystkie payloady po ekstrakcji | PASS |
| Importy PySide6/NumPy/Pillow/OpenCV/fitparse/orjson/mpv/OpenCL/requests/psutil | PASS |
| Ładowanie libmpv, gpmf pyd i telemetry_parser | PASS |
| ABI/supported z rozpakowanej DLL | PASS, v2/true/ABI_OK |
| FFmpeg i FFprobe -version | exit 0, bez mediów |
| Względne ścieżki, get_app_root i Generic DLL z rozpakowanego pakietu | PASS |
| Źródła w ZIP vs working tree | PASS |
| Chronione pliki aplikacji/runtime/def_layout/starej DLL | **534/534 niezmienione** |
| MP4 eksporty / AMD benchmark / pełny pytest | **0 / niewykonany / niewykonany** |

Dowody: `tool_tests.log`, `archive_verification.log`, `package_verification.json`, `package_verify.stdout/.stderr`, `package.json`, `final_checks.json`. Pierwsza próba nadzorującego odczytu wyniku weryfikatora wymagała poprawienia parsera JSON z powodu diagnostycznych prefiksów importera; sama weryfikacja pakietu już wtedy kończyła się rc=0. Ostateczny nadzór i porównanie źródeł zakończyły się rc=0. Nie wykonywano żadnego renderu przy tej korekcie.

Wszystkie procesy testów/builda/odczytu zostały odebrane. Końcowy spis python/pythonw/ffmpeg/ffprobe/cl/link: pusty (`processes_after.json`). Nie wykonano commit/push/reset/clean. Zastana praca użytkownika zachowana.

Zmiany bieżącej sesji: `tools/build_generic_d3d11.py`, `tools/validate_generic_gpu_hud_vendor.ps1`, `tools/cut_export_probe.py`; nowe `tools/package_generic_gpu_hud_rc1.py`, `tools/verify_generic_gpu_hud_rc1.py`, `tests/test_generic_gpu_hud_rc1_tools.py`, `docs/generic_gpu_hud_rc1/`, nowy izolowany build i ten raport/dowody. Produkcyjnych źródeł renderowania, Native, VBR, kolorów, rotacji, LIVE MUX i synchronizacji nie zmieniano.

Pozostałe ograniczenia: Intel/NVIDIA hardware i end-to-end A/B świeżego RC1 **NOT TESTED**, czysta instalacja środowiska **NOT TESTED**, pełny parytet i arbitralny hang sterownika **NOT PROVEN**. To gotowy kandydat do końcowej walidacji, nie zatwierdzenie włączenia GPU HUD domyślnie.

## Powiadomienie

Wysłano ntfy na **MalcerzPOP**: wynik przygotowania RC1, 19/19 testów, rozmiar i ścieżka ZIP oraz ścieżka raportu, z jawnym NOT TESTED Intel/NVIDIA. HTTP **200**, id **HWTcHc1mgJvF**. Potwierdzenie: `GENERIC_GPU_HUD_RC1/ntfy_response.json`.
