# SportCamHUD — P10.54C: końcowe wydanie portable ZIP i EXE

- **Data:** 2026-11-30
- **Stanowisko:** AMD Ryzen 7 7730U with Radeon Graphics (`gfx90c`, sterownik `31.0.21925.1001`), Windows 11, CPython `3.14.7`
- **Repozytorium / gałąź / commit:** `C:\_DEV\SportCamHUD-generic`, `main`, `cab4a7791a0246faae416308a88bb0b2cdaffaa7`
- **Wydanie GitHub Release:** https://github.com/malcerz/SportCamHUD/releases/tag/portable-p10-54c-cab4a77 (ID `463327677`, non-draft, non-prerelease)
- **Podpis cyfrowy EXE:** **BRAK — plik nie jest podpisany cyfrowo** (`Get-AuthenticodeSignature`: `Status = NotSigned`, `SignatureType = None`)
- **Status końcowy:** **PASS** (aktualizacja, budowa ZIP i EXE, kompletność manifestów i bibliotek, czysty start ZIP i EXE, restart EXE bez ponownego rozpakowania, eksport Generic AMD 60 kl. z LIVE MUX, `pytest` P10.54B `13/13`, `runtime_dist_check` OK, publikacja GitHub Release i weryfikacja pobrania); Intel/NVIDIA sprzętowo: **NOT TESTED** na tym stanowisku (brak GPU Intel/NVIDIA); pełne benchmarki niepowtarzane

---

## 1. Pakiety i bezpośrednie adresy pobrania

| Zasób | Rozmiar | SHA-256 | Bezpośredni adres pobrania |
|---|---|---|---|
| **ZIP portable** (`SportCamHUD-1.15-p10-54c-cab4a77-win64-portable.zip`) | `681 237 568 B` | `db2f3192aa65b5742fdf6ad6ed8d6972b19160230672e17e2c542668f053f3c6` | https://github.com/malcerz/SportCamHUD/releases/download/portable-p10-54c-cab4a77/SportCamHUD-1.15-p10-54c-cab4a77-win64-portable.zip |
| **EXE samodzielny** (`SportCamHUD-1.15-p10-54c-cab4a77-win64.exe`) | `681 437 272 B` | `91270e2d65712262ad49f50a4e60bc92bf6876a3e15a81d6e00656a5d22ef282` | https://github.com/malcerz/SportCamHUD/releases/download/portable-p10-54c-cab4a77/SportCamHUD-1.15-p10-54c-cab4a77-win64.exe |
| **SHA-256 ZIP** (`SportCamHUD-1.15-p10-54c-cab4a77-win64-portable.zip.sha256`) | `118 B` | `23e98687606cdb4e7fdc92a7cf72d25667d8c868fd439d363ea3e3ce8c74ed51` | https://github.com/malcerz/SportCamHUD/releases/download/portable-p10-54c-cab4a77/SportCamHUD-1.15-p10-54c-cab4a77-win64-portable.zip.sha256 |
| **SHA-256 EXE** (`SportCamHUD-1.15-p10-54c-cab4a77-win64.exe.sha256`) | `109 B` | `1bce373d95f3bc1344674635ba34d2200f889e18ca661f1a2b748d3ebdc1085d` | https://github.com/malcerz/SportCamHUD/releases/download/portable-p10-54c-cab4a77/SportCamHUD-1.15-p10-54c-cab4a77-win64.exe.sha256 |
| **Manifest** (`portable_manifest.json`) | `895 132 B` | `e0fc4dac3bc45810915aaaaae00fe59a7b719b7792965c8f3a42798bd40ef3bf` | https://github.com/malcerz/SportCamHUD/releases/download/portable-p10-54c-cab4a77/portable_manifest.json |

---

## 2. Aktualizacja repozytorium i ochrona ustawień użytkownika

1. Zabezpieczono kopię zapasową plików użytkownika (`def_layout.json`, `app_preferences.json`, `export_queue.json`) i zapisano ich sumy kontrolne SHA-256 przed aktualizacją.
2. Zaktualizowano gałąź `main` poleceniem `git merge --ff-only origin/main` z `5d58799` do `cab4a7791a0246faae416308a88bb0b2cdaffaa7` (poprawka P10.54B):
   - `src/ffmpeg/intel_native_exporter.py` (funkcja `clamp_intel_native_vbr`, bezpośrednia diagnostyka błędów kroku kodowania i czyszczenie pustego `.part.mp4`),
   - `tests/test_intel_native_p10_54b_vbv_and_step_diag.py`.
3. Nie przebudowywano żadnych bibliotek DLL ani parserów telemetrii; `tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` zwrócił `provision: OK`.
4. Kontrola końcowa potwierdziła identyczne sumy SHA-256 plików użytkownika po zakończeniu wszystkich działań:
   - `def_layout.json`: `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3`
   - `%APPDATA%\SportCamHUD\app_preferences.json` (`444 B`): `5A3B35BFB292B58300F17EE624DC4A08194095EF13529854D288F7BD66D03C65`
   - `%APPDATA%\SportCamHUD\export_queue.json` (`138 157 B`): `C4EF60A5E64B210DE0D7A761CB9F8727A850B170CC3712B7B7F57C40A52E67B5`

---

## 3. Budowa i weryfikacja kompletności obu pakietów

- **ZIP portable** zbudowany przez `tools/build_portable_release.py --commit cab4a7791a0246faae416308a88bb0b2cdaffaa7` oraz spakowany z katalogiem głównym `SportCamHUD/`:
  - `7053` plików (`1 769 441 141 B` przed kompresją), Python `3.14.7`, `zipfile.testzip() == None` (0 błędów CRC).
- **Samodzielny EXE** zbudowany przez `tools/build_sfx_exe.py` zgodnie z wymaganiami P10.54A:
  - launcher `.NET Framework 4.x x64` (`199 680 B`, `PE Machine=0x8664`, `Subsystem=2` GUI bez okna konsoli, manifest `asInvoker`, ikona `assets/SportCam.ico`),
  - ładunek = bajt w bajt archiwum ZIP (`681 237 568 B`, SHA-256 zgodny `db2f3192…3c6`), `build_id = 1.15-cab4a77-db2f3192aa65b574`,
  - trwały katalog aplikacji `%LOCALAPPDATA%\Programs\SportCamHUD`, jednorazowe rozpakowanie, brak ponownego rozpakowywania przy kolejnych uruchomieniach, ochrona `def_layout.json`, zmienionych presetów oraz danych w `%APPDATA%` podczas aktualizacji.
- **Poprawka P10.54B:** zweryfikowano obecność funkcji `def clamp_intel_native_vbr` oraz identyczność bajtową `src/ffmpeg/intel_native_exporter.py` (SHA-256 `144F9DD2D1B99662FB26030A6C8CE56CC3D4BF2581DD5A43D1FE925AAAD38632`) względem `cab4a77` w obu pakietach (ZIP oraz rozpakowanym przez EXE).
- **Czystość i prywatność:** brak `tests/`, brak `__pycache__` w `src/`, brak plików `.log`, `.bak`, `.tmp`, `.pdb`, `.mp4`, `.fit`, `.gpx`, brak prywatnych ścieżek ani kluczy API w manifeście i pakietach.

### Zweryfikowane sumy SHA-256 kluczowych bibliotek (`portable_manifest.json` i `runtime_manifest.json`)

| Komponent | Ścieżka w pakiecie | SHA-256 |
|---|---|---|
| `intel_native_exporter.py` (P10.54B) | `src/ffmpeg/intel_native_exporter.py` | `144f9dd2d1b99662fb26030a6c8ce56cc3d4bf2581dd5a43d1fe925aaad38632` |
| Generic D3D11 DLL (P10.53E) | `runtime/generic/bin/telem_d3d11_generic.dll` | `12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495` |
| Track-Up DLL | `runtime/generic/bin/telem_trackup_rotate.dll` | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` |
| AMD Native DLL (ABI 9) | `runtime/amd/bin/telem_amd_native.dll` | `87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd` |
| Intel Native DLL | `runtime/intel/bin/telem_intel_native.dll` | `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106` |
| NVIDIA Native Modern DLL | `runtime/nvidia/bin/telem_nvenc_native.dll` | `e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3` |
| NVIDIA Native Pascal DLL | `runtime/nvidia/bin/telem_nvenc_p400.dll` | `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` |
| GPMF Native PYD | `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `178ad2de77afa72a065bac0b41e9d1dee48080ce8b216b91e33f34a433101f98` |
| DJI Telemetry Parser PYD | `runtime/common/telemetry/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd` | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` |
| FFmpeg / FFprobe | `runtime/common/ffmpeg/ffmpeg.exe` / `ffprobe.exe` | `d95d1567…133` / `68fdc500…8c3` |
| `libmpv-2.dll` | `libmpv-2.dll` | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` |

Wszystkie `7052` pliki w `portable_manifest.json` (poza samym manifestem) oraz `14` pozycji z `runtime_manifest.json` obecnych w pakiecie przeszły weryfikację rozmiaru i SHA-256.

---

## 4. Walidacja w czystym, izolowanym środowisku

Wszystkie testy uruchomiono przy wyczyszczonej ścieżce `PATH=C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem`, bez zmiennych `PYTHON*` (kontrola `where python`, `where ffmpeg`, `where py` = nie znaleziono) oraz z izolowanymi `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `TEMP`, `TMP`.

| Test | Wynik | Dowód |
|---|---|---|
| Czysty start ZIP + zamknięcie (`WM_CLOSE`) | **PASS** | `python\python.exe -s -E SportCamHUD.py` uruchomił okno `SportCamHUD v1.15 — cab4a77` w `13,86 s`; `[PROC] GUI closeEvent complete` → `QApplication returned rc=0` |
| Pierwsze uruchomienie EXE (rozpakowanie + start GUI + zamknięcie) | **PASS** | Rozpakowanie `7053` plików w `37,5 s`, okno `SportCamHUD v1.15 — cab4a77` gotowe w `45,22 s`; zamknięcie `app exit code=0` |
| Weryfikacja integralności EXE (`--sfx-verify`) | **PASS** | `rc=0`, `verified_ok=7052/7052`, `1 769 441 141 B`, `sha256_vs_manifest=443`, `sha256_vs_extraction_record=6609`, `missing=[]`, `mismatch=[]`, `tmp_leftovers=[]` |
| Ponowne uruchomienie EXE (restart bez rozpakowania) | **PASS** | Log `sfx_launcher.log`: `installed build matches (1.15-cab4a77-db2f3192aa65b574); extraction skipped`; okno gotowe w `3,61 s`; znacznik `.sfx_install.json` niezmieniony; zamknięcie `rc=0` |
| Eksport Generic AMD 60 kl. z runtime EXE (`tools/generic_d3d11_real_export.py`, kanoniczne `GX020079.mp4` + `GX020079.fit`) | **PASS** | Szczegóły poniżej (§4.1) |
| `pytest tests/test_intel_native_p10_54b_vbv_and_step_diag.py -v` (izolowany profil) | **PASS** | `13 passed in 1.40s` |
| `tools/runtime_dist_check.py --load-intel` (ZIP + EXE + repo `pefile`) | **PASS** | `ok=true`, `manifest_files_checked=25`, `native_imports_checked=30`, `problems=[]`, `intel_load={"loaded": true, "missing_exports": []}` (notatki wyłącznie dla opcjonalnych niewysyłanych `libwinpthread-1.dll`, `avdevice-63.dll`, `avfilter-12.dll`) |

### 4.1 Eksport Generic AMD 60 klatek z runtime EXE

- **Materiał (kanoniczny wg `BENCHMARKS.md`):** `GX020079.mp4` + `GX020079.fit` + `GX020079.layout.json`, uruchomiony przez `python\python.exe -s -E tools\generic_d3d11_real_export.py ... --frames 60 --encoder generic --profile balanced --capture-preview`.
- **Wynik harnessu:** `rc=0`, `wall_s=7,13 s`, `boot_to_end_s=12,07 s`, `render_worker_alive_at_end=False`.
- **Backend / Enkoder / VBR:** `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `actual_adapter=AMD Radeon (TM) Graphics`, `fallback_reason=none`; `rc=PEAK_CONSTRAINED_VBR`, `target_kbps=40000`, `max_kbps=50000`, `buffer_kbits=80000`.
- **Wideo (`ffprobe` wbudowany):** `hevc Main 10`, `3840×2160`, `yuv420p10le`, `bt2020nc / arib-std-b67 / bt2020 / pc`, rotacja `-180`, `nb_read_frames=60`, `duration=2.002s`, `16 296 742 B`.
- **LIVE MUX audio (`ffprobe` + kontrola katalogu):** `aac LC`, `48000 Hz`, `stereo`, `nb_read_frames=93`, `has_audio=true`; 0 oddzielnych plików audio w katalogu wyjściowym.
- **Pełny dekod (`ffmpeg.exe -v error -xerror -i export.mp4 -f null -`):** `DECODE_EXIT=0`, `0 B` stderr.
- **Brak pozostałych procesów:** 0 aktywnych procesów `SportCamHUD`, `python.exe`, `ffmpeg.exe`, `ffprobe.exe` ze ścieżek testowych.

---

## 5. Publikacja GitHub Releases i weryfikacja pobrania

- **Tag / URL:** `portable-p10-54c-cab4a77` → https://github.com/malcerz/SportCamHUD/releases/tag/portable-p10-54c-cab4a77 (`id=463327677`, target `cab4a7791a0246faae416308a88bb0b2cdaffaa7`).
- **Opublikowane zasoby (5/5 `state=uploaded`):**
  1. `SportCamHUD-1.15-p10-54c-cab4a77-win64-portable.zip` (asset ID `812552176`, `681 237 568 B`)
  2. `SportCamHUD-1.15-p10-54c-cab4a77-win64.exe` (asset ID `812606559`, `681 437 272 B`)
  3. `SportCamHUD-1.15-p10-54c-cab4a77-win64-portable.zip.sha256` (asset ID `812617886`, `118 B`)
  4. `SportCamHUD-1.15-p10-54c-cab4a77-win64.exe.sha256` (asset ID `812617928`, `109 B`)
  5. `portable_manifest.json` (asset ID `812617974`, `895 132 B`)
- **Poprzednie wydania:** wszystkie 8 wcześniejszych wydań (`portable-p10-54-5d58799`, `generic-d3d11-22ee221`, `gpmf-native-238384f`, `amd-native-1cfa47f0e26f`, `gpmf-native-2b4d693`, `runtime-p10-48`, `nvidia-native-pascal-9ae958ea`, `nvidia-native-av1-ac15fed`) zachowane bez zmian.
- **Weryfikacja zwrotna:** wszystkie 5 zasobów pobrano z GitHub API (przekierowanie na storage bez przekazywania tokenu autoryzacji); rozmiary oraz sumy SHA-256 pobranych plików są w 100% zgodne z plikami lokalnymi.

---

## 6. Ograniczenia

- **Sprzętowe testy Intel Native oraz NVIDIA:** **NOT TESTED** w ramach P10.54C na stanowisku AMD Ryzen 7 7730U (brak GPU Intel/NVIDIA). Kod poprawki P10.54B (`clamp_intel_native_vbr`) został zweryfikowany przez `test_intel_native_p10_54b_vbv_and_step_diag.py` (`13/13`), a ładowanie `telem_intel_native.dll` z kompletem eksportów i zależnościami FFmpeg potwierdzone przez `runtime_dist_check.py --load-intel`.
- **Podpis cyfrowy EXE:** plik `SportCamHUD-1.15-p10-54c-cab4a77-win64.exe` jest **niepodpisany** (`NotSigned`); Windows SmartScreen może wyświetlić ostrzeżenie przy pierwszym uruchomieniu pobranego pliku.
- **Powiadomienie NTFY:** wysłano na temat `MalcerzPOP` (`HTTP 200`, id `mGvYOfp3N0uF`) z wynikiem PASS i bezpośrednimi adresami pobrania ZIP oraz EXE.
