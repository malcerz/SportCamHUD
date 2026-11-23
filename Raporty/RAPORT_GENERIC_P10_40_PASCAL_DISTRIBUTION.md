# SportCamHUD Generic — P10.40: publikacja przenośnego runtime Pascal (NVENC 13.0)

- **Data:** 2026-11-23
- **Stanowisko walidacyjne:** P400 (`NVIDIA Quadro P400`, sterownik `582.78` / `32.0.15.8278`, CC `6.1` + `Intel(R) UHD Graphics 730`, host `DellUCK`)
- **Repozytorium:** `malcerz/SportCamHUD` (prywatne)
- **Gałąź robocza:** `fix/p10-38-p400-nvenc13`
- **Baza (`main`):** `b6e4b81313467c5d531a69bd3a1d963d870077ef` (nietykalna, bez merge)
- **SHA opublikowanej gałęzi (kod + manifest zwalidowane na czystym checkoucie):** `1e0ffdc6cd59e1e216d080790fb71e7bfe9f6891` *(niniejszy raport dodany jako kolejny commit dokumentacyjny na tej samej gałęzi)*
- **Ocena końcowa:** **PASS**

---

## 1. Link do pobrania paczki runtime i odtwarzalny build CI

Pełna kompilacja FFmpeg `n9.0.1` + `nv-codec-headers n13.0.19.1` (NVENC API `13.0`, min. sterownik `570.00`) + statyczne `zlib 1.3.1`, `libvpl 2.17`, `x265 4.1` (8-bit + 10-bit) + kompletne nagłówki `AMF` ze źródeł z pinowanymi hashami/commitami w `tools/generic_ffmpeg_nvenc13_pins.json` została zweryfikowana na czystym runnerze `windows-latest` w GitHub Actions:

- **Workflow:** `.github/workflows/build-pascal-ffmpeg-nvenc13.yml`
- **Udany przebieg CI (build ze źródeł + smoke-test + upload artefaktu):**
  - Run URL: `https://github.com/malcerz/SportCamHUD/actions/runs/45270526148` (commit `e0924182d598ef87f27fba67a0e34fc6f3783734`)
- **Artefakt GitHub Actions:** `ffmpeg-9.0.1-nvenc13-pascal-win64` (`12 858 886 B`, `id=14866906197`)
  - Link przeglądarkowy (wymaga zalogowania do konta z dostępem do `malcerz/SportCamHUD`):  
    `https://github.com/malcerz/SportCamHUD/actions/runs/45270526148/artifacts/14866906197`
  - Pobranie przez GitHub CLI (`gh`):
    ```powershell
    gh run download 45270526148 -R malcerz/SportCamHUD -n ffmpeg-9.0.1-nvenc13-pascal-win64 -D .\pascal_pkg
    ```
  - Zawartość paczki: `dist/bin/*.dll` (5 plików), `ffmpeg_runtime_pascal_manifest.json`, `SHA256SUMS.txt`, `PROVENANCE.md`, `LICENSES_NOTICE.md`.
  - Brak dużych binariów w historii Git (`*.dll` w `.gitignore`).

### Poprawki odtwarzalności buildu wprowadzone w P10.40
- `tools/generic_ffmpeg_nvenc13_pins.json`: skorygowano SHA-256 i rozmiar `zlib-1.3.1.tar.gz` pod oficjalny plik `zlib.net/fossils/zlib-1.3.1.tar.gz` (`9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23`, `1 512 791 B`).
- `tools/build_generic_ffmpeg_nvenc13.py`:
  - dodano obsługę `MSYS2 bash.exe` / `make.exe` (`msys2/setup-msys2@v2` w CI) oraz usunięcie `sh.exe` z `PATH` dla generatora CMake `MinGW Makefiles`;
  - dodano osłonę `_MSC_VER` w `libvpl` (`mfx_dispatcher_defs.h`), poprawki polityk CMake 4.x (`CMP0025`/`CMP0054` -> `NEW`) oraz `-DCMAKE_SYSTEM_PROCESSOR=x86_64` dla `x265 4.1`, łączenie statycznych archiwów 8-bit/10-bit `libx265.a` przez `llvm-ar -M`;
  - dodano instalację statycznego `libz.a` + `lib/pkgconfig/zlib.pc` bez współdzielonego `zlib1.dll`, podpięcie statycznego `libc++.a` + `libunwind.a` w `vpl.pc`/`x265.pc`, poprawki `${pcfiledir}`/MSYS ścieżek w `pkg_config_shim.py`, sparse-checkout pełnych nagłówków `AMF` (`amf/public/include`) oraz flagi `--package`, `--package-dir`, `--write-manifest`.

---

## 2. Sumy SHA-256 DLL (`runtime/generic/bin_pascal`)

Poniższe 5 bibliotek pochodzi bezpośrednio z czystego buildu CI (`run 45270526148`, `artifact 14866906197`), jest zapisanych w `runtime/generic/ffmpeg_runtime_pascal_manifest.json` i zweryfikowanych przez `tg_verify_libav_abi` (`ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (n9.0.1) headers 63.20/63.10/61.14`) oraz analizę importów PE (brak zewnętrznych zależności MinGW/Clang):

| Plik | Rozmiar [B] | SHA-256 |
|---|---:|---|
| `avcodec-63.dll` | `30998528` | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` |
| `avformat-63.dll` | `2643456` | `32ac9f429c6a65937c8e5481e1e01ab3c0ba3a17b5a454e18b385a57bacffe18` |
| `avutil-61.dll` | `1985024` | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` |
| `swresample-7.dll` | `143872` | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` |
| `swscale-10.dll` | `1756160` | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` |

Domyślny katalog `runtime/generic/bin` (`gyan.dev` FFmpeg 9.0.1, NVENC `13.1`) pozostaje nietknięty i zgodny z `runtime/generic/ffmpeg_runtime_manifest.json` oraz `runtime/runtime_manifest.json` (`provided_by` dla Intel Native).

---

## 3. Ochrona przed cichym użyciem NVENC 13.1 i automatyczny provisioning

- **`src/ffmpeg/generic_d3d11.py`:** dodano wyjątek `PascalRuntimeMissingError(FileNotFoundError)`. Gdy wykryto GPU NVIDIA Pascal lub sterownik NVIDIA `< 610` (albo `TELEM_GENERIC_FFMPEG_VARIANT=pascal`), a w `runtime/generic/bin_pascal` brakuje któregokolwiek z 5 wymaganych DLL (`FFMPEG_PRELOAD_ORDER`), `resolve_ffmpeg_runtime_dir()` / `load_generic_dll()` / `resolve_generic_selection()` zgłaszają czytelny błąd `PascalRuntimeMissingError` z instrukcją instalacji (`provision_runtime.py` / `build_generic_ffmpeg_nvenc13.py`) zamiast cicho używać niezgodnego `runtime/generic/bin` (NVENC 13.1) lub wpadać w CPU fallback.
- **`tools/provision_runtime.py`:** gdy wymagany jest `generic_pascal` i nie podano lokalnego `--pascal-from`, skrypt automatycznie pobiera artefakt `ffmpeg-9.0.1-nvenc13-pascal-win64` z ostatniego udanego przebiegu GitHub Actions (przez `gh` CLI lub REST API z `GH_TOKEN`/`GITHUB_TOKEN`, opcjonalnie `--pascal-url` / `--pascal-gh-run`) i weryfikuje rozmiar oraz SHA-256 każdej biblioteki względem `runtime/generic/ffmpeg_runtime_pascal_manifest.json`. Zero prywatnych ścieżek stanowiska P400.

---

## 4. Status Intel Suite 11

- **Ustalenie przyczyny:** Hash oczekiwany w `tools/verify_intel_sync.py` (`633dfd4cf76821b64077142377e0fb5650742fa47004c8831e62ba48da346c7f`) **nie jest przestarzały** — jest to dokładny SHA-256 pliku `src/ffmpeg/generic_d3d11_exporter.py` zarówno na gałęzi `snapshot/intel-qsv-p10-20-stable` (`a731036`), jak i na `main` (`b6e4b81`) przy końcach linii `LF` przechowywanych w indeksie Git (`i/lf`).
- **Powód wcześniejszego błędu na Windows:** W repozytorium Git przechowuje plik z `LF`, lecz domyślne na Windows `core.autocrlf=true` zamienia przy `git clone` końce linii na `CRLF` (`w/crlf`), dając surowe SHA-256 `0420551ebb96bd41ae27370bdf58af047ff7f41e5818e17d1e3bcfb5f9b7c084`.
- **Naprawa i wpływ na zakres kontroli:** W commitcie `95d38ca` zachowano oryginalny `expected_hash = "633dfd4cf76821b64077142377e0fb5650742fa47004c8831e62ba48da346c7f"` bez aktualizacji oraz dodano normalizację `.replace(b"\r\n", b"\n")` przy odczycie w `tools/verify_intel_sync.py`. Zakres chronionej kontroli integralności nie uległ osłabieniu (każda zmiana treści/białych znaków w kodzie nadal natychmiast przerywa test), a na czystym checkoucie z GitHub `verify_intel_sync.py` przechodzi **11/11**.

---

## 5. Wyniki testów na czystym checkoucie z GitHub (`C:\_DEV\SportCamHUD-p10-40-clean`)

Checkout wykonany bezpośrednio z `https://github.com/malcerz/SportCamHUD.git` (gałąź `fix/p10-38-p400-nvenc13`, SHA `1e0ffdc6cd59e1e216d080790fb71e7bfe9f6891`):

| Test / Weryfikacja | Wynik | Obserwowane szczegóły |
|---|---|---|
| Brak `bin_pascal` na P400 (`py -3.14 -m src.ffmpeg.generic_d3d11 matrix` po usunięciu `bin_pascal`) | **PASS** | `MISSING_BIN_PASCAL_RC=1`, `PascalRuntimeMissingError` z czytelnym komunikatem i odmową cichego fallbacku do NVENC 13.1 |
| Automatyczny provisioning z GitHub Actions (`py -3.14 tools/provision_runtime.py --vendors generic_pascal`, bez `--from`) | **PASS** | Pobranie `run 45270526148`, `copied` dla wszystkich 5 DLL, weryfikacja SHA-256 `provision: OK` (`AUTO_DOWNLOAD_RC=0`) |
| Pełna weryfikacja manifestu (`provision_runtime.py --check --vendors common,amd,intel,generic,generic_pascal,app`) | **PASS** | `provision: OK` (`CHECK_ALL_RC=0`); wszystkie 22 obecne pliki manifestów w `runtime_dist_check.py` bez niezgodności SHA-256 |
| `py -3.14 -m src.ffmpeg.generic_d3d11 matrix` | **PASS** | `abi=2`, `libav=n9.0.1`, `ABI_OK`, `ffmpeg_runtime.variant=pascal`, `dir=...\\runtime\\generic\\bin_pascal`, P400 `hevc_nvenc` Main10 & Main8 `ok=true` (`sps_profile_idc=2/1`), Intel UHD 730 `hevc_qsv` `ok=true` |
| `py -3.14 tools/verify_intel_sync.py --target C:\_DEV\SportCamHUD-p10-40-clean` | **PASS** | **11/11 suites passed** (`INTEL_SYNC_RC=0`), Suite 11: `generic_d3d11_exporter.py` `633dfd4cf76821b6...` OK |
| `pytest` (`test_generic_pascal_portable`, `abi_compat`, `selection`, `universal`, `nvenc_and_cpu_power_fix`, `nvml_monitor`, `qsv_initialization`, `intel_native_distribution`) | **PASS** | **106 passed, 1 skipped** w `13.07 s` (1 skip: opcjonalny historyczny `.before_segments_20261112`) |
| Kanoniczny harness **120 klatek 4K Main10 HLG** (`generic_d3d11_supervise.py` + `generic_d3d11_real_export.py`, `GX020079.MP4` + `Morning_Ride.fit` + `def_layout.json`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `TELEM_GENERIC_ADAPTER=nvidia`, `balanced`, `40M`) | **PASS** | `EXPORT_RC=0`, `wall_s=49.1 s` (`stream_wall_seconds=4.72 s`), `actual_backend=generic_d3d11`, `actual_adapter=NVIDIA Quadro P400`, `actual_encoder=hevc_nvenc`, `fallback_reason=none`, `D3D11VA` (`zero_copy_decode=1`, `zero_copy_encode=1`), `pipeline_fps=50.03`, `real_export_fps=25.41`, `user_effective_fps=16.96`, `vram_peak_usage=1056464896 B` (~`1007.5 MiB`), podgląd `960x540` `delivered=8/8, errors=0` |
| `ffprobe -count_frames` i pełne dekodowanie `export.mp4` (`21 245 354 B`) | **PASS** | Wideo: `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc`, `bt2020nc`, `arib-std-b67` (HLG), `30000/1001`, `nb_frames=120`, `nb_read_frames=120`, `rotation=-180`; Audio: `aac LC`, `48000 Hz`, `2 ch`, `nb_frames=187`, `nb_read_frames=187` (LIVE MUX copy); `ffmpeg -v error -xerror -i export.mp4 -f null -` -> **`DECODE_RC=0`** |
| Kontrola procesów i `%TEMP%` po teście | **PASS** | `PROCS_AFTER=0` (brak `SportCam*`, `ffmpeg.exe`, `ffprobe.exe`), `TEMP_NEW=0`, `TEMP_MISSING=0` |

---

## 6. Instrukcja użycia na RTX 5070 Ti

Na stanowisku z **RTX 5070 Ti** (Windows, zalogowany `gh` CLI z dostępem do `malcerz/SportCamHUD` oraz istniejąca lokalna instalacja bazowa SportCamHUD, np. `C:\_DEV\SportCamHUD` — bez dostępu do komputera P400):

1. **Pobierz gałąź z GitHub:**
   ```powershell
   git clone --branch fix/p10-38-p400-nvenc13 https://github.com/malcerz/SportCamHUD.git C:\_DEV\SportCamHUD-rtx-test
   cd C:\_DEV\SportCamHUD-rtx-test
   ```
2. **Wykonaj provisioning z lokalnej bazy + weryfikację paczki Pascal z GitHub Actions:**
   - Standardowo na RTX 5070 Ti (sterownik `>= 610`) aplikacja automatycznie wybiera `runtime/generic/bin` (`default`, NVENC `13.1`), ale warto doprovisionować również `generic_pascal`, aby móc przetestować oba warianty:
   ```powershell
   py -3.14 tools/provision_runtime.py --from <SCIEZKA_DO_BAZOWEGO_SPORTCAMHUD> --vendors common,amd,intel,nvidia,generic,generic_pascal,app
   # Oraz skopiuj natywne DLL Generic jeśli nie ma ich w runtime_manifest.json:
   Copy-Item <SCIEZKA_DO_BAZOWEGO_SPORTCAMHUD>\runtime\generic\bin\telem_d3d11_generic.dll runtime\generic\bin\
   Copy-Item <SCIEZKA_DO_BAZOWEGO_SPORTCAMHUD>\runtime\generic\bin\telem_trackup_rotate.dll runtime\generic\bin\
   py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app
   ```
   *(Jeśli na stanowisku nie ma `gh`, pobierz artefakt `ffmpeg-9.0.1-nvenc13-pascal-win64` z `https://github.com/malcerz/SportCamHUD/actions/runs/45270526148/artifacts/14866906197` jako `.zip` i podaj `--pascal-from <plik.zip>`.)*
3. **Sprawdź wybór runtime i macierz enkoderów na RTX 5070 Ti:**
   ```powershell
   py -3.14 -m src.ffmpeg.generic_d3d11 matrix
   ```
   Oczekiwane przy sterowniku `>= 610`: `ffmpeg_runtime.variant = "default"` (`runtime/generic/bin`), `hevc_nvenc` `ok = true`.
4. **Uruchom testy jednostkowe oraz kanoniczny eksport 4K Main10 HLG (domyślny wariant + opcjonalnie A/B `pascal`):**
   ```powershell
   py -3.14 -m pytest tests/test_generic_pascal_portable.py tests/test_generic_d3d11_abi_compat.py tests/test_generic_d3d11_selection.py tests/test_generic_universal.py -v
   py -3.14 tools/verify_intel_sync.py --target .

   $env:QT_QPA_PLATFORM = "offscreen"
   $env:TELEM_GENERIC_ALLOW_CPU_FALLBACK = "0"
   $env:TELEM_GENERIC_ADAPTER = "nvidia"
   py -3.14 tools/generic_d3d11_supervise.py scratch\rtx_120f_default -- `
     py -3.14 tools/generic_d3d11_real_export.py scratch\rtx_120f_default `
     --video <SCIEZKA_DO_KLIPU_4K_HLG.MP4> --fit <SCIEZKA_DO_FIT> --layout def_layout.json `
     --frames 120 --encoder generic --resolution source --bitrate 40M --profile balanced --preview on --capture-preview
   ```
   *(Opcjonalny test wstecznej zgodności NVENC 13.0 na RTX 5070 Ti: ustaw `$env:TELEM_GENERIC_FFMPEG_VARIANT = "pascal"` przed uruchomieniem powyższego eksportu do osobnego katalogu `scratch\rtx_120f_pascal`.)*
5. **Zweryfikuj brak regresji i integralność:** sprawdź w `export_stats.json` `actual_encoder = "hevc_nvenc"` i `fallback_reason = "none"`, wykonaj `ffprobe -count_frames` + `ffmpeg -v error -xerror -i export.mp4 -f null -`.
