# SportCamHUD — P10.53C: Filtrowanie GPMF GPS bez fixu

**Data:** 2026-11-27  
**Stanowisko:** AMD Ryzen 7 7730U (Radeon iGPU), Windows 11, Python 3.14.7 x64, `pybind11 3.1.0`  
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`, gałąź `main`  
**Status:** **PASS**  
**Końcowy SHA (`main` = `origin/main`):** `eb658b3d368241469a4847fd8c2f35ea504201a0`  
**Commit implementacji:** `238384f97acab41621be5fa6b199c0b6079b4215`  
**Commit manifestu runtime:** `eb658b3d368241469a4847fd8c2f35ea504201a0`  
**Backup przed zmianami:** `%USERPROFILE%\Backups\SportCamHUD_P10_53C_20261127_132916` (zawiera `def_layout.json`, `presets\*`, `runtime_manifest.json`, `telem_gpmf_native.pyd.before` `befea03c…`, `SHA256SUMS.txt`).

---

## 1. Podsumowanie problemu i przyczyny

Zgodnie z `RAPORT_GENERIC_P10_53_AMD_UPDATE.md` (§6) nagrania GoPro z uruchomieniem w garażu (`GX010447.MP4`, `GX010449.MP4`) zapisują w strumieniu GPMF `GPS9` próbki z `fix=0` i błędnymi współrzędnymi (~22,68°N, 3,42°E, wysokość 3–9 km, DOP do 99,99) przed uzyskaniem locka satelitarnego.

Dotychczasowy natywny i Pythonowy parser GPMF nie odrzucał tych próbek przed obliczeniem torów dystansu, prędkości, wysokości, kursu i automatycznych skal HUD, co na klipie `GX010449.MP4` powodowało:
- dystans skumulowany **53 491,4 km** (zamiast **1,702 km**);
- maksymalny skok między sąsiednimi próbkami **3 241,65 km** (zamiast **3,22 m**);
- wysokość do **9 119,3 m** i auto-skalę HUD **28,9–8 429,9 m** (zamiast **28,9–60,3 m**);
- na klipie `GX010447.MP4` (100% próbek `fix=0` w garażu) fikcyjny dystans **2,883 km** i skok **1 482 m**.

---

## 2. Zakres wprowadzonej naprawy

### 2.1 Natywny parser GPMF (`src/native/common/gpmf/`)
- `gpmf_extractor.h`, `gpmf_extractor.cpp`, `gpmf_bindings.cpp`:
  - Wprowadzono jednolitą produkcyjną walidację GPS (`gps_filter_version = "p10_53c_v1"`), zastępując dawny eksperymentalny `#ifdef TELEM_GPMF_EXPERIMENTAL_GPSFIX_FILTER`.
  - Obsługa **GPS9** (`fix`, `dop`) oraz **GPS5 + GPSF + GPSP** (`DOP = GPSP / 100.0` zgodnie ze specyfikacją GPMF), z wykluczeniem współrzędnych `(0, 0)` i niefinitycznych wartości.
  - Jednolite progi jakości: `MAX_VALID_GPS_DOP = 20.0`, 2D wymaga `fix ∈ {2, 3}`, 3D wymaga `fix == 3` (dla starszych plików bez pola `GPSF`/`GPSP` zachowano kompatybilność wsteczną przy poprawnych współrzędnych).
  - Próbki postojowe z ważnym fixem (`speed = 0.0`, `fix ∈ {2, 3}`) są **zawsze zachowywane**.
  - Dystans 2D i 3D liczony jest bez mostkowania luk: utrata fixu i jego odzyskanie nie dodają fikcyjnego dystansu między pozycją sprzed i po luce (`track_segment_starts`, `track_3d_segment_starts`).
  - Udostępniono diagnostykę: `gps_quality`, `gps_fix_samples`, `gps_dop_samples`, znaczniki luk (`*_segment_starts`) oraz końca ważnego fixu (`trailing_no_fix_after_*`).
  - **Kotwica czasowa filmu (`start_dt_utc` / P10.51 `gps9_stmp_v2` / `session_offset_s`) pozostała nietknięta** — nie jest przesuwana do pierwszego poprawnego fixu.

### 2.2 Pythonowy parser GPMF i warstwa telemetrii
- `src/telemetry_gpmf_new.py`: dodano parsowanie `GPSF` i `GPSP` (`DOP = raw / 100.0`) dla bloków `GPS5` oraz obsługę standardowego formatu ASCII `GPSU` (`YYMMDDHHMMSS.sss`).
- `src/telemetry_extract.py`: ujednolicono walidację 2D/3D/DOP we wszystkich ekstraktorach (`extract_speed_samples`, `extract_speed_3d_samples`, `extract_altitude_samples`, `extract_track_samples`, `extract_track_3d_samples`, `extract_gps_track` domyślnie `require_valid_fix=True`, warianty ExifTool flat), dodano `extract_gps_fix_samples`, `extract_gps_dop_samples`, `extract_gps_quality_stats` oraz obsługę granic/luk w `interpolate_speed`, `interpolate_distance`, `interpolate_altitude`.
- `src/telemetry_resolver.py`, `src/telemetry_presentation_batch.py`, `src/telemetry_precompute.py`:
  - Wprowadzono `GpmfGpsSeries(list)` przechowującą metadane granic (`zero_before_first`, `segment_start_indices`, `missing_in_gaps`, `trailing_no_fix_after`).
  - Przed pierwszym poprawnym fixem: dystans = `0.0`, prędkość i wysokość = `None` (brak danych / `--`).
  - Podczas utraty fixu i po jego końcowej utracie: dystans utrzymuje ostatnią wiarygodną wartość bez skoku, prędkość i wysokość = `None`.
  - Zachowano 100% parytet ścieżki skalarnej (`resolve_current_presentation`) i wsadowej (`resolve_column`, `telemetry_precompute`) oraz priorytet `FIT -> GPX -> GPMF`.
- `src/telemetry_native_gpmf.py` (`GPMF_LIGHT_CACHE_VERSION = 3`) i `src/telemetry_processed_cache.py` (`PROCESSED_CACHE_VERSION = 8`):
  - Brak ważnych próbek GPS (np. `GX010447`) po przefiltrowaniu natywnym nie wyzwala zbędnego fallbacku do Pythona (`missing_native_channels == ()`), zachowując IMU/ISO/EXP/TMPC i kotwicę UTC.
  - Serializacja i odtwarzanie metadanych `GpmfGpsSeries` oraz `gps_quality` w cache `.telemetry.npz`.
- `src/gui/telemetry_manager.py`, `src/telemetry_heading.py`, `src/map_gps.py`, `src/moving_map.py`, `src/map_renderer.py`:
  - Wygładzanie per segment ciągły (`_smooth_gpmf_series`), brak wyznaczania kursu przez luki fixu, rozbijanie polilinii trasy na ciągłe segmenty i brak interpolacji fikcyjnej pozycji na mapie przez okres bez GPS.
- `tools/build_gpmf_native.py`: obsługa WinLibs UCRT `g++` (w tym `g++ 16.2.0` na stanowisku AMD), flaga `--allow-dirty` tylko do lokalnych kompilacji testowych (zabroniona z `--package`), zapis faktycznego toolchainu w `manifest.json`.

---

## 3. Wyniki PRZED vs PO oraz zgodność parserów (Native ↔ Python)

### 3.1 `GX010447.MP4` — start w garażu (140,54 s, 100% `fix=0`)

| Metryka | PRZED (Native) | PO (Native) | PO (Python) | Zgodność Native ↔ Python |
|---|---:|---:|---:|---|
| Surowe próbki GPS9 | 1 405 | 1 405 | 1 405 | **100%** |
| Poprawne 2D / 3D | 1 405 / 1 405 | **0 / 0** | **0 / 0** | **100%** |
| Odrzucone (`fix=0`) | 0 | **1 405** | **1 405** | **100%** |
| Dystans końcowy 2D | 2 882,511 m | **0,000 m** | **0,000 m** | **100%** |
| Maks. skok dystansu | 1 482,101 m | **0,000 m** | **0,000 m** | **100%** |
| Zakres wysokości | 24,964–93,226 m | **brak (`None`)** | **brak (`None`)** | **100%** |
| Zakres prędkości 2D | 0,0–37,656 km/h | **brak (`None`)** | **brak (`None`)** | **100%** |
| Auto-skale HUD (dist / alt / spd) | 0–2,88 km / 26,2–93,2 m / 0–36,5 | **puste (brak GPS)** | — | OK |
| Kotwica czasu UTC (`gps9_stmp_v2`) | `2026-11-16 13:59:16.140` | `2026-11-16 13:59:16.140` | — | **Zachowana** |
| `missing_native_channels` | — | `[]` (brak fallbacku) | — | **OK** |

### 3.2 `GX010449.MP4` — wyjazd z garażu (458,86 s, uzyskanie fix=3 w `t = 108,49 s`)

| Metryka | PRZED (Native) | PO (Native) | PO (Python) | Zgodność Native ↔ Python |
|---|---:|---:|---:|---|
| Surowe próbki GPS9 | 3 997 | 3 997 | 3 997 | **100%** |
| Poprawne 2D / 3D | 3 997 / 3 997 | **3 505 / 3 505** | **3 505 / 3 505** | **100%** |
| Odrzucone (`fix=0`) | 0 | **492** | **492** | **100%** |
| Dystans końcowy 2D | **53 491 399,785 m** | **1 702,400 m** | **1 702,400 m** | **100% (0,000 m)** |
| Dystans końcowy 3D | — | **1 733,545 m** | **1 733,545 m** | **100% (0,000 m)** |
| Maks. skok dystansu 2D | **3 241 654,148 m** | **3,220 m** | **3,220 m** | **100% (0,000 m)** |
| Zakres wysokości | **28,832–9 119,262 m** | **28,832–60,368 m** | **28,832–60,368 m** | **100%** |
| Zakres prędkości 2D | 0,0–38,196 km/h | **0,065–38,167 km/h** | **0,065–38,167 km/h** | **100%** |
| Zakres prędkości 3D | — | **0,108–38,196 km/h** | **0,108–38,196 km/h** | **100%** |
| Auto-skala dystansu 2D / 3D | **0,0–53 491,4 km** | **0,0–1,702 km / 0,0–1,734 km** | — | **Naprawione** |
| Auto-skala wysokości | **28,892–8 429,866 m** | **28,892–60,307 m** | — | **Naprawione** |
| Auto-skala prędkości 2D / 3D | 0,0–37,109 km/h | **0,221–37,114 / 0,259–37,109 km/h** | — | **OK** |
| Kotwica czasu UTC (`gps9_stmp_v2`) | `2026-11-17 08:24:58.608` | `2026-11-17 08:24:58.608` | — | **Zachowana** |

### 3.3 `GX020079.mp4` — kontrola regresji (rozdział 2, `session_offset = 1665,719 s`, 37,74 s)

| Metryka | PRZED (Native) | PO (Native) | PO (Python) | Zgodność Native ↔ Python |
|---|---:|---:|---:|---|
| Surowe próbki GPS9 | 378 | 378 | 378 | **100%** |
| Poprawne 2D / 3D (`fix=2`: 13, `fix=3`: 257) | 378 / 378 | **270 / 257** | **270 / 257** | **100%** |
| Odrzucone (`fix=0`, końcowa utrata fixu) | 0 | **108** | **108** | **100%** |
| Dystans końcowy 2D / 3D | 196,301 m | **121,707 m / 114,328 m** | **121,707 m / 114,328 m** | **100% (0,000 m)** |
| Maks. skok dystansu 2D | 4,827 m | **4,827 m** | **4,827 m** | **100%** |
| Zakres wysokości | 36,217–43,010 m | **36,217–43,010 m** | **36,217–43,010 m** | **100%** |
| Zakres prędkości 2D / 3D | 1,872–24,912 km/h | **1,166–24,898 / 1,872–23,868 km/h** | **1,166–24,898 / 1,872–23,868 km/h** | **100%** |
| Kotwica czasu UTC (`gps9_stmp_v2`) | `2026-08-05 04:55:50.740` | `2026-08-05 04:55:50.740` | — | **Zachowana** |

---

## 4. Testy jednostkowe i regresyjne (ukierunkowane pytest)

Uruchomiono 24 ukierunkowane pliki testowe (GPMF, Native GPMF, DST/strefy czasu, multifile, `map_gps_priority`, `source_resolver`, `resolver_auto_priority`, `gps_smartsync_preview_fix`, `presentation_batch_parity`, `presentation_architecture`, `telemetry_heading`, `telemetry_slope`, `runtime_release_provisioning`) oraz nową suitę `tests/test_gpmf_gps_fix_filter.py`:
- **Wynik po finalnym buildzie release:** **324 passed, 0 failed, 15 skipped** w ukierunkowanych suitach; finalny przebieg po publikacji release (`test_runtime_release_provisioning.py`, `test_native_gpmf_build_guard.py`, `test_gpmf_gps_fix_filter.py` z wszystkimi 3 prawdziwymi klipami): **15 passed, 0 failed (9,03 s)**.
- **Testy syntetyczne w `tests/test_gpmf_gps_fix_filter.py`:**
  - start bez fixu (`fix=0`, DOP=99,99) → kotwica UTC nietknięta, dystans = `0,0`, prędkość/wysokość = `None`;
  - postój roweru z ważnym `fix=3` (`speed=0,0`) → próbki zachowane (nieusuwane);
  - `fix=2` → obecny w 2D, odrzucony w 3D (brak skażenia wysokości);
  - `fix=3` ze złym `DOP=99,99` → odrzucony;
  - utrata fixu w trakcie jazdy i odzyskanie 400 m dalej → 0 fikcyjnego skoku dystansu, `None` dla prędkości/wysokości w luce, brak mostkowania polilinii/interpolacji na mapie i w kursie GPS;
  - końcowa utrata fixu → `None` dla prędkości/wysokości, utrzymanie końcowego dystansu;
  - syntetyczny binarny strumień `GPS5 + GPSU + GPSF + GPSP` przez `parse_gpmf` + `to_exiftool_json`;
  - priorytet `FIT -> GPX -> GPMF` i round-trip cache `.telemetry.npz` v8;
  - pełny parytet skalar ↔ batch ↔ precompute.
- **Uwaga o przedistniejących, niepowiązanych testach na bazowym `68ef4dc`:** w osobnym pierwszym przebiegu odnotowano przedistniejące na `main` niepowodzenia w niezmienianych plikach (`tests/test_interpolation.py::TestInterpolateValueStep::test_before_first_returns_none`, 3 testy sidecar-vs-central w `tests/test_gpmf_cache.py`, 1 test w `tests/test_gpmf_timing.py`) — weryfikacja `git diff` potwierdziła brak zmian w `_interpolate_step`, `_load_valid_gpmf_cache` i `extract_iso_samples`. Nie modyfikowano kodu poza zakresem P10.53C.

---

## 5. Krótkie eksporty po 120 klatek (uzyskanie fixu na `GX010449.MP4`)

- **Kanoniczny harness:** `tools/cut_export_probe.py` (tryb `direct`, cięcie `[[0, 106.5]]`, `--max-frames 120`, izolowany `--userdata`, izolowany `--layout-file` skopiowany z `GX020079.layout.json` ze źródłami GPMF + `auto_scale=true`).
- **Zakres osi czasu:** `t = 106,5 s .. 110,5 s` — obejmuje ok. 60 klatek **przed fixem** (`fix=0`) i ok. 60 klatek **po uzyskaniu fixu** (`fix=3` od `t = 108,49 s`).
- **Potwierdzony zastosowany layout:** w obu eksportach identyczny `effective_layout_sha256 = 0af9151f096c510739c21d9b71ab4fedfcfc186435f9b5f2da6314f61b3e932a` (9 aktywnych wskaźników, m.in. `speed_text`, `alt_text`, `fit_distance_text`, `track_map`, `time_display`, `lean_indicator`, `iso_text`, `exposure_text`, `temp_text`).

| Backend | RC | Klatki | Kodek / HDR | Orientacja | Audio LIVE MUX | Pełne dekodowanie | Wydajność | Zamknięcie |
|---|---:|---:|---|---|---|---|---|---|
| **Generic AMD** (`generic_d3d11` / `amf_native`, fallback: `none`) | 0 | 120/120 | HEVC Main 10 (`yuv420p10le`, `arib-std-b67` HLG), 3840×2160 | displaymatrix −180 | AAC 189 pkt (`retained_segments_live`, `av_delta = 0,000 s`, 0 osobnych plików audio) | 0 błędów | pipeline 35,03 FPS, real 20,53 FPS (8,59 s) | `GUI closeEvent complete` |
| **AMD Native** (`amd` / AMF P010, fallback: `none`) | 0 | 120/120 | HEVC Main 10 (`yuv420p10le`, `arib-std-b67` HLG), 3840×2160 | wypalona | AAC 188 pkt (live mux, `av_delta = 0,007 s`, 0 osobnych plików audio) | 0 błędów | true 31,40 FPS (8,31 s) | `GUI closeEvent complete` |

### Weryfikacja wizualna klatek (Generic AMD ↔ AMD Native — 100% identyczny HUD)
- **Klatka 10 (`t ≈ 106,83 s`, przed fixem, `GODZINA: 09:26:45`, `CZAS: 01:46`):**
  - Skale auto-scale: dystans **`0,0–1,7 KM`** (nie `0–5349 km`), wysokość **`29–60 m`** (nie `29–8430 m`), prędkość **`0–40 km/h`**.
  - Wartości bieżące: dystans **`0,0 KM`**, wysokość **`-- M`**, prędkość **`-- KM/H`** (brak wskazówki), średnia prędkość **`0,0 KM/H`**.
  - Czujniki kamery i czas zimowy CET w pełni zsynchronizowane (`EXP: 1/847`, `ISO: 94`, `GP: 25,3°C`, Lean `-6,4°`).
- **Klatka 95 (`t ≈ 109,67 s`, po uzyskaniu fixu, `GODZINA: 09:26:48`, `CZAS: 01:49`):**
  - Wartości na żywo: prędkość **`34,0 KM/H`** (wskazówka na skali `0–40`), wysokość **`40,92 M`** (znacznik na skali `29–60`), średnia prędkość **`0,5 KM/H`**, płynny ruch na mapie satelitarnej, Lean `-2,8°`.
- Po zakończeniu eksportów: **0** wiszących procesów `ffmpeg`/`ffprobe`/`python`.

---

## 6. Dystrybucja `telem_gpmf_native.pyd`

- **Mechanizm budowania:** `python tools/build_gpmf_native.py --output build/gpmf-release/telem_gpmf_native.pyd --package build/gpmf-release/telem-gpmf-native-win-x64.zip` (czysty tree na commicie `238384f97acab41621be5fa6b199c0b6079b4215`, bez `--allow-dirty`).
- **Toolchain:** WinLibs UCRT `g++.exe (MinGW-W64 x86_64-ucrt-posix-seh, built by Brecht Sanders, r1) 16.2.0`, `pybind11 3.1.0`, Python `cp314-win_amd64`.
- **Powtarzalność binarna:** 2 niezależne kompilacje (`build/gpmf-release` vs `build/gpmf-release-verify`) dały **identyczny SHA-256 bit-w-bit**.
- **Zależności PE (`objdump -p`):** wyłącznie `KERNEL32.dll`, Windows UCRT (`api-ms-win-crt-*`) i `python314.dll` (0 zewnętrznych DLL MinGW/MSVC).
- **Nowy artefakt:**
  - Plik: `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd`
  - Rozmiar: `685 568` B
  - SHA-256: `178ad2de77afa72a065bac0b41e9d1dee48080ce8b216b91e33f34a433101f98`
  - Paczka ZIP: `telem-gpmf-native-win-x64.zip` (`281 979` B, SHA-256 `e2af68ea93f6c3f7e3a3a87e03b39015a9dad16e867091a3c43908816a260b5e`)
- **GitHub Release (nowe, niemutowalne wydanie):**
  - Tag: `gpmf-native-238384f` (Release ID `460611787`)
  - URL: `https://github.com/malcerz/SportCamHUD/releases/tag/gpmf-native-238384f`
  - Asset URL: `https://github.com/malcerz/SportCamHUD/releases/download/gpmf-native-238384f/telem-gpmf-native-win-x64.zip`
  - Historyczne wydania (`gpmf-native-2b4d693`, `amd-native-1cfa47f0e26f`, `runtime-p10-48`, `nvidia-native-*`) pozostały **nietknięte**.
- **Provisioning i manifest:**
  - Zaktualizowano `runtime/runtime_manifest.json` (commit `eb658b3d368241469a4847fd8c2f35ea504201a0`).
  - `python tools/provision_runtime.py --vendors common,amd,generic,app --check` → **`provision: OK`**.
  - Weryfikacja zdalnego pobrania z GitHub Release (`download_release_asset` + rozpakowanie) potwierdziła zgodność rozmiaru (`685 568` B) i SHA-256 (`178ad2de…`).

---

## 7. Potwierdzenie ograniczeń i integralności stanowiska

- `def_layout.json` użytkownika nietknięty: SHA-256 `75F40D266C3E09B79386CEB260100D3AD6A044CC7EBE2C4D8EE7BDB3AF419FF3` (identyczny przed i po).
- DLL GPU nieprzebudowywane i nietknięte:
  - `runtime/amd/bin/telem_amd_native.dll`: `87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd`
  - `runtime/generic/bin/telem_d3d11_generic.dll`: `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`
- Nie utworzono nowych gałęzi ani katalogów roboczych w repozytorium; nie usunięto żadnych istniejących katalogów ani backupów; nie budowano paczki portable; nie wykonywano pełnych benchmarków ani pełnego `pytest`.
- Publikacja na `main` bez `--force`.
- **NOT TESTED na tym stanowisku:** NVIDIA Native / Intel Native (brak sprzętu; logika GPMF jest wspólna dla wszystkich backendów).
