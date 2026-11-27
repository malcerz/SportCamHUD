# SportCamHUD P10.48 — końcowa kwalifikacja i kompletna dystrybucja

26 listopada 2026. Stanowisko RTX 5070 Ti (sterownik 610.88), Ryzen 9 5950X, Windows 11 Pro.

## Decyzja

| Pozycja | Status |
| --- | --- |
| Końcowy SHA | `b6595402fd57f7997fdb70b4836ad3aba75a321b` na `integration/p10-42-unified` (wypchnięty; `main` bez zmian, `b6e4b81`) |
| Kompletność pakietu portable (wszystkie komponenty, bez innych instalacji, bez tokena, bez admina) | **PASS** |
| Trwałe źródła dystrybucji (GitHub Releases zamiast artefaktów Actions) | **PARTIAL** — mechanizm, manifesty i 8 paczek gotowe i sprawdzone offline; **wgranie na GitHub BLOCKED** (brak dostępu agenta do tokena) |
| Błędy testów z P10.43/P10.44 | **PASS** (naprawione albo jawnie BLOCKED z powodu brakujących materiałów) |
| Pełny pytest | **FAIL** — 3851 PASS / 153 FAIL / 7 ERROR / 129 SKIP; 0 nowych błędów względem bazy poza jednym testem czasowym |
| Intel Suite 11 | **PASS** 11/11 |
| Smoke 120 klatek z pakietu (5 konfiguracji) | **PASS** |
| NVIDIA Native: wiele cięć, anulowanie w 2. segmencie, ponowienie | **PASS** |
| GUI, podgląd, mapa, kompas, HUD, kolejka, rozdzielczość, orientacja, HLG, LIVE MUX, pełne dekodowanie, TEMP | **PASS** (uwagi poniżej) |
| **Gotowość do scalenia z `main`** | **BLOCKED** (szczegóły w „Rekomendacja”) |

W trakcie kwalifikacji znaleziono i naprawiono **dwa błędy blokujące wydanie**, których nie widać w checkoutach deweloperskich:

1. Pakiet portable nie zawierał `psutil` → **każdy eksport Generic kończył się błędem** `No module named 'psutil'`.
2. LIVE MUX NVIDIA Native uruchamiał gołe `"ffmpeg"` z PATH → na czystym Windows 11 bez FFmpeg w PATH **NVIDIA Native nie eksportował** (ENOENT). Gdy w PATH był inny FFmpeg, używany był po cichu.

## Stan wejściowy

- `C:\_DEV\SportCamHUD-p10-41-rtx`, gałąź `integration/p10-42-unified`, HEAD `ab7ecb7` → przewinięty (ff-only) na wymagany `38fa7b5`. Jedyny plik nieśledzony: lokalny raport P10.41 (nie dodawany). Nie tworzono gałęzi ani katalogów roboczych.
- Dane: `Video/GX020079.mp4` + `Video/GX020079.fit` (kanoniczne wg `BENCHMARKS.md`), layout `def_layout.json` z pakietu, 40 Mb/s, klatki od 0, ciepły cache map z P10.42 (kopia per próba).

## 1. Dystrybucja

### Inwentarz (wszystkie przypięte rozmiarem i SHA-256)

| Komponent | Plik(i) | Źródło przed P10.48 | Źródło po P10.48 |
| --- | --- | --- | --- |
| Generic D3D11 | `telem_d3d11_generic.dll` 104 960 B, `12bfc1be…9bfb3eca` | tylko lokalne kopie (brak w manifeście) | `runtime_manifest.json` sekcja `generic` + Release |
| Track-Up | `telem_trackup_rotate.dll` 15 872 B, `8b2e9790…` | tylko lokalne kopie | jw. |
| AMD Native | `telem_amd_native.dll` `bbca75fb…` (ABI 9) | `--from` innej instalacji | Release |
| Intel Native | `telem_intel_native.dll` `fcf2e445…` | `--from` | Release |
| NVIDIA Native Modern | `telem_nvenc_native.dll` `e13c9149…` | Release `nvidia-native-av1-ac15fed` | bez zmian |
| NVIDIA Native Pascal | `telem_nvenc_p400.dll` `9ae958ea…` | Release `nvidia-native-pascal-9ae958ea` | bez zmian |
| FFmpeg Generic NVENC 13.1 | 5 DLL `runtime/generic/bin` | `--from` | Release |
| FFmpeg Generic NVENC 13.0 (Pascal) | 5 DLL `runtime/generic/bin_pascal` | **artefakt GitHub Actions (retention-days: 90 — wygasa)** | Release; Actions tylko jawnie (`--pascal-gh-run`) |
| Wspólny FFmpeg/ffprobe | `ffmpeg.exe`, `ffprobe.exe` | `--from` | Release |
| Parsery telemetrii | `telem_gpmf_native.pyd`, `telemetry_parser.cp314-win_amd64.pyd` | `--from` | Release |
| MPV | `libmpv-2.dll` `7079ebfb…` | `--from` | Release |
| Zasoby graficzne | `wzor/rower_ico.png` `5df0fc1f…` (wcześniej nieprzypięty) | ręczne kopiowanie | przypięty + Release; 81 ikon PNG renderowanych przy budowie z SVG w Git |
| Python + zależności | CPython 3.14.6 + 25 pakietów (m.in. PySide6 6.11.2, numpy 2.5.3, opencv 5.0.0.93, **psutil 7.2.2**) | dołączany przez packager, **bez psutil** | dołączany, kontrola importów |
| VC++ runtime | `msvcp140/vcruntime140/_1` (14.44.35211, podpis Microsoft) | tylko obok AMD DLL | także obok `telem_gpmf_native.pyd` (importuje MSVCP140) |

Nie integrowano eksperymentalnych DLL Generic GPU HUD RC1/RC2. Nie przebudowywano żadnej biblioteki.

### Mechanizm (pliki)

- `tools/provision_runtime.py` — dla brakującego pliku: weryfikacja na miejscu → `--from` → paczka Release (lokalny mirror `--release-dir` albo GitHub API). Każdy bajt jest sprawdzany względem przypięcia z repozytorium. Paczki: zip + `manifest.json` (`sportcamhud_runtime_package_v1`); odrzuca nadmiarowe pliki i inne przypięcia. Nigdy nie nadpisuje innej działającej DLL (wyjątek: dotychczasowe zachowanie dla nieaktualnej DLL NVIDIA). Token nie trafia na serwer magazynu przy przekierowaniu.
- `tools/make_runtime_release.py` — buduje 8 paczek tagu `runtime-p10-48` (oraz mirror paczek NVIDIA) i `SHA256SUMS.txt`; `--publish` tworzy Release i wgrywa brakujące pliki (`GH_TOKEN`, `contents:write`). Już istniejących plików nie nadpisuje.
- `tools/build_portable_release.py` — lokalnie zweryfikowane DLL NVIDIA bez tokena; MSVC obok GPMF; renderowanie ikon; `runtime_manifest.json` bez historycznych ścieżek „origin”; brak ścieżek maszyny budującej w `portable_manifest.json`; **kontrola, że każdy moduł importowany przez `src/` istnieje w dołączonym Pythonie** (to wykryło brak `psutil`); `SPORTCAMHUD_VC_REDIST_DIR`.
- `tools/runtime_dist_check.py` — sekcja `generic`, portable położenie telemetry_parser, **zamknięcie importów natywnych** (każda DLL/PYD musi znaleźć zależności w pakiecie albo w Windows; MSVCP/VCRUNTIME/python3 muszą być w pakiecie).

### Trwałość źródeł

- Artefakty GitHub Actions wygasają (`build-pascal-ffmpeg-nvenc13.yml`: `retention-days: 90`). FFmpeg Pascal pobierany był domyślnie właśnie stamtąd — teraz jest to wyłącznie jawny fallback. Pliki GitHub Releases nie wygasają.
- **Wgranie paczek na GitHub: BLOCKED.** Odczyt tokena z menedżera poświadczeń został zablokowany przez politykę uprawnień agenta, a `gh` nie jest zainstalowany. Paczki i sumy są gotowe w `C:\_DEV\SportCamHUD-p10-41-rtx\dist\p10-48\runtime-release`. Do momentu wgrania świeży clone provisionuje się przez `--from`/`--release-dir`, a nie z GitHub. Polecenie dla właściciela repozytorium (wymaga `GH_TOKEN`):
  `python tools/make_runtime_release.py --out dist/p10-48/runtime-release --publish`
  Paczki zip zapisują czasy plików, więc ponowne zbudowanie daje inne SHA archiwów (zawartość identyczna). Należy wgrać właśnie ten katalog.
- Istnienia wcześniejszych Release NVIDIA (`nvidia-native-av1-ac15fed`, `nvidia-native-pascal-9ae958ea`) nie dało się sprawdzić przez API (repozytorium prywatne, brak tokena): **NOT TESTED**. Tag `nvidia-native-pascal-9ae958ea` widać w `git fetch`.

### Weryfikacja provisioningu (offline, bez tokena)

`git archive HEAD` → czysty katalog → `provision_runtime.py --release-dir … --no-download --vendors common,amd,intel,nvidia,generic,generic_pascal,app`: **provision: OK**, następnie `--check`: **OK**. Brakują tylko 3 wpisy opcjonalne i niewysyłane (`libwinpthread-1.dll` — nieimportowany przez MSVC-owy AMD DLL, wpis oznaczony `required:false`; `avdevice-63`, `avfilter-12`).

| Paczka Release (`runtime-p10-48`) | SHA-256 |
| --- | --- |
| sportcamhud-runtime-amd-native-win-x64.zip | `4e1ce7adbe262526213373c4b52e7c0859bd93cd596e827ebce9478812b1b7a0` |
| sportcamhud-runtime-app-win-x64.zip | `733a96e00feb5d482b744ed7691a00d80bff21d069bba0d7787133130407cda2` |
| sportcamhud-runtime-common-ffmpeg-win-x64.zip | `bba245142d654a402eda1fa8a33f993a4bef3bbd33eeb3a7a7395ca5949fe752` |
| sportcamhud-runtime-common-telemetry-win-x64.zip | `adb4bcacd767b5c83d25060acb877d7ba6cc6cbfcb0cbba0a8da41ff2f5a5e9c` |
| sportcamhud-runtime-generic-ffmpeg-nvenc130-pascal-win-x64.zip | `74f3f12968cc1375303f631d96c035bceb678570c22babde0b3214f198750f32` |
| sportcamhud-runtime-generic-ffmpeg-nvenc131-win-x64.zip | `39c63933ee31be7cdeaa03b5f3d553e74b5895c13fadde41ded30aa628b21efa` |
| sportcamhud-runtime-generic-native-win-x64.zip | `5512a6b793336abb196c9e2b725e9d60af610889bd128e0b89a108faa2de4824` |
| sportcamhud-runtime-intel-native-win-x64.zip | `4810b2a82cb5a586cd2a8a8e65b41f56f4c0ccc81b2021e075a880f45c5e7d76` |

## 2. Testy automatyczne

### Błędy opisane w P10.43/P10.44

| Test | Przyczyna | Działanie | Wynik |
| --- | --- | --- | --- |
| `test_video_helpers::test_displaymatrix_valid_mp4_pass` | fixture `tkhd` 72 B (ISO 14496-12 v0: 84 B); oczekiwana macierz miała przesunięte wiersze i brak `w` | fixture wg specyfikacji, macierz ISO {a=d=−1, x=W, y=H, w=1.0} (zgodna z ffprobe −180 w eksportach) | PASS |
| `…::test_rot180_injection_failure_is_controlled_error` | mock sprzed niezależnej weryfikacji ffprobe | mock obu etapów + przypadek „zapisane, weryfikacja się nie zgadza” | PASS |
| `…::test_intel_and_cpu_pipeline_unchanged` | oczekiwał `vflip,hflip`; CPU rot180 używa display-matrix | sprawdza brak flipów i `rotate=180`/`0` | PASS |
| `test_intel_queue_native_fallback_hwdownload::test_intel_fallback_records_root_cause_on_failure` | oczekiwał automatycznego fallbacku | aktualny kontrakt AGENTS §3: przyczyna w logu, błąd, brak ścieżki FFmpeg | PASS |
| `test_render_cancel_process_lifecycle` (ERROR teardown) | `monkeypatch(streaming.os, "name")` zmieniał globalne `os.name` | widok `os` tylko dla modułu `streaming` | PASS |
| `test_etap8m7_chart_frame_clipping` (10) | brak fixture `tests/fixtures/chart_frame_layout.json` (tylko lokalnie) | odzyskany (bez danych prywatnych) | PASS |
| `test_etap5e1_chart_prefix` (2), `test_etap5e3_dynamic_prefix` (1) | `ChartHistory.time_scope` domyślnie `activity`; progresywne odsłanianie działa w `window` | historie z jawnym `time_scope="window"` | PASS |
| `test_chart_seek_history` (3) | brak prywatnego FIT `Jazda_na_rowerze_w_porze_lunchu.fit` (szukano na C:, D:, Z:) | skip **BLOCKED** z powodem | BLOCKED |
| `test_text_unit_offsets` (9), `test_bar_cache_ownership`, `test_registry_alias_5x` | commity referencyjne `cbe0dd4`, `8465744`, `8af7934` nie istnieją w żadnej historii | `tests/_legacy_source.py` → skip **BLOCKED**; referencji nie zastąpiono bieżącym kodem | BLOCKED |
| Odzyskane `test_chart_value_unit_position.py`, `test_chart_rc1_merge_parity.py` | — | dodane | 14/14 PASS |

### Golden frames

- `tests/golden_hud/fixtures/golden_hud_rgba.png`, `tests/golden_parity/golden_ref_*.png`: **BLOCKED**. Jedyny znaleziony kandydat (`Z:\scratch\golden_hud_rgba.png`, 29.10) nie ma przypiętego skrótu ani udokumentowanego pochodzenia, więc go nie użyto. Nie wygenerowano też nowych referencji z bieżących wyników.
- `Raporty/CPU_P04_GUI_GOLDEN_OVERLAY`: PNG odtworzony lokalnie (nieśledzony) z `SportCamHUD-generic`; `test_golden_hashes_match_manifest` potwierdza zgodność z manifestem → PASS. Ponowny przebieg wymaga `D:\GoPro` → skip.

### Sprzątanie TEMP przez harnessy

- `src/config_paths.isolate_harness_config` usuwa przy wyjściu swój `SportCamHUD_harness_*` (tylko tryb `--test-*`).
- `tools/first_preview_harness.py` zamyka okno normalnie i wywołuje `cleanup_temporary_resources` przed `app.exit` (wcześniej zostawały `SportCamHUD_prepared_gen_*`).
- `tests/conftest.py`: cała sesja pytest (testy, aplikacja, podprocesy) pisze do prywatnego TEMP usuwanego na końcu (także pliki tylko-do-odczytu: kopie czcionek). Wycieki są **raportowane per test** (`[TEMP AUDIT]`, `temp_audit.json`), nie ukrywane. Końcowy przebieg: 166 wpisów od 62 testów (głównie `__PSScriptPolicyTest_*` PowerShella i `SportCamHUD_prepared_*` z testów bez sprzątania). Wszystkie usunięte; pozostał 1 pusty katalog sesji.
- Wszystkie smoke testy z pakietu: TEMP pusty.

### Nowe testy

`test_runtime_release_provisioning.py` (5), `test_pascal_cuda_not_offered.py` (2), `test_nvidia_mux_ffmpeg_path.py` (2) — PASS.

### Pełny pytest (`--continue-on-collection-errors`, nadzorca 55 min, izolowany TEMP)

| Przebieg | PASS | FAIL | ERROR | SKIP | Czas |
| --- | ---: | ---: | ---: | ---: | --- |
| Baza `38fa7b5` | 3821 | 179 | 17 | 117 | 600 s |
| Końcowy `b659540` | 3851 | 153 | 7 | 129 | 577 s, rc 1 |

- Naprawione względem bazy: 37. Nowe: 1 — `test_hud_loading_real_gate::test_probe_timeout_stops_child` (limit 1 s na start procesu potomnego pod obciążeniem całej sesji; osobno 3/3 PASS). Klasyfikacja: niestabilność czasowa, nie regresja produktu.
- Wymagane przed testami zależności dev: `cryptography`, `pybind11`, `pefile` (dopisane do `pyproject.toml`).
- Pozostałe 160 błędów w 74 modułach to dług istniejący w bazie, nienaprawiany w tym zadaniu (`dist/p10-48/pytest_final/failing_modules.txt`). Rozpoznane klasy:
  - brak materiałów (`Video/GX010115.json`, `C:\GoPro`, `test_qsv_live_mux.mp4`, golden PNG);
  - brak sprzętu AMD/Intel na tym stanowisku (`test_intel_multirect_addressing`, `test_intel_native_7f/7g/7k`, `test_amd_decode_gui_switch`, …);
  - testy funkcji zmienionych lub wycofanych: wyświetlanie QP, API DJI, `TelemetryOrchestrator` (`test_auto_telemetry_source_order`: błąd kolekcji — klasa nigdzie nie istnieje);
  - pozostałe nieprzeanalizowane indywidualnie.
- Żadnego testu nie wyłączono. Skipy BLOCKED dotyczą wyłącznie brakujących materiałów.

### Intel Suite 11

`tools/verify_intel_sync.py`: **11/11 PASS**, rc 0, TEMP pusty. Sprzętowy QSV na tym stanowisku: NOT TESTED (brak Intel GPU).

## 3. Pakiet portable

| | |
| --- | --- |
| Plik | `C:\_DEV\SportCamHUD-p10-41-rtx\dist\p10-48\SportCamHUD-1.15-p10-48-b659540-win64-portable.zip` |
| Rozmiar | **678 444 324 B** (1 767 094 300 B po rozpakowaniu, 6428 plików) |
| SHA-256 | **`52fa10b2f2a2cb5a24b80316628de139d19398546026069b2144bf4d7349f795`** (`.sha256` obok) |
| Manifest kandydata | `dist\p10-48\RELEASE_CANDIDATE_P10_48.json`; w paczce `portable_manifest.json` (SHA-256 każdego pliku poza `python/`) |
| Commit kodu | `b659540` (eksport `git archive`, bez niezatwierdzonych zmian) |

Kontrole pakietu:

- `runtime_dist_check --load-intel`: **OK** — 25 plików manifestu, 30 modułów natywnych z kompletnym zamknięciem importów, Intel DLL ładuje się z eksportami.
- Kontrola importów: 92 moduły, brak wymaganych. Nieobecne dopuszczone: `fcntl` (POSIX), klient YouTube (wyłączony), `tools` (tylko `--test-*`).
- Zawartość: brak testów, nagrań, FIT, logów, cache, tokenów, kopii `.bak`, `__pycache__` w `src`. Brak ścieżek maszyny budującej i nazwy użytkownika w manifestach.
- Licencje: `THIRD_PARTY_NOTICES.txt` (FFmpeg GPLv3, libmpv, Python, Qt LGPLv3, pakiety, telemetry_parser MIT/Apache, VC++). Pliki licencji telemetry_parser są w `runtime/common/telemetry/telemetry_parser`; okno licencji aplikacji szuka ich w `runtime/telemetry_parser` (uwaga, nieblokujące).

### Uruchomienie z izolowanego środowiska

ZIP rozpakowany na inny dysk (`J:\…\isolated`, poza checkoutem). Uruchomienie: `python\python.exe -s -E` z pakietu, PATH = tylko katalogi Windows, bez PYTHONPATH/HOME Pythona, izolowane APPDATA/LOCALAPPDATA/USERPROFILE/TEMP, bez tokena, bez uprawnień administratora. Sonda modułów procesu (EnumProcessModulesEx) po załadowaniu Generic, NVIDIA Modern/Pascal, AMD, Intel, Track-Up, GPMF, telemetry_parser, libmpv, Qt, OpenCV i MainWindow:

- 140 modułów, w tym 62 z pakietu;
- **0 obcych** — żadnych bibliotek innych instalacji SportCamHUD, systemowego Pythona ani VC++ z System32;
- TEMP pusty, rc 0.

Pobieranie zależności przy uruchomieniu: brak; sieć jest używana tylko przez funkcję map (kafelki Esri), zgodnie z przeznaczeniem.

Harnessy testowe (`tools/*.py`) dodano tylko do rozpakowanej kopii testowej; nie są częścią ZIP.

## 4. Smoke na RTX z pakietu (kanoniczne harnessy, 120 klatek)

Nadzorca `tools/generic_d3d11_supervise.py` (zewnętrzny, venv); eksport w procesie Pythona z pakietu. Wszystkie wyniki: 3840×2160, Main 10 `yuv420p10le`, BT.2020 `arib-std-b67` (HLG), `rotation=-180`, 120/120 klatek, AAC. Pakiety audio identyczne bajtowo (framemd5) z pierwszymi pakietami źródła (LIVE MUX `copy`, bez plików audio pośrednich). Pełne dekodowanie wideo+audio rc 0, TEMP pusty, 0 żywych procesów potomnych.

| Próba | Backend / enkoder / preset | Kod | FPS (log) | Czas | Status |
| --- | --- | ---: | --- | ---: | --- |
| Generic HEVC 4K HLG | `generic_d3d11` / `hevc_nvenc` / balanced, adapter RTX 5070 Ti, `fallback_reason=none` | 0 | potok 84,6, eksport 68,5 | 23,5 s | **PASS** |
| NVIDIA Native HEVC P3 | `nv/nv`, `[NVIDIA LIVE MUX] audio=copy video_ts=setts` | 0 | 194,2 | 11,7 s | **PASS** |
| NVIDIA Native AV1 P1 | `nv/nv`, AV1 Main 10-bit HLG | 0 | 278,7 | 11,5 s | **PASS** |
| NVIDIA CUDA HEVC | `nv/nv` (`legacy_cuda`), P4 | 0 | 14,3 | 22,4 s | **PASS** |
| CPU HEVC | `cpu` / `libx265 preset=faster` (balanced) | 0 | potok 15,6 | 28,8 s | **PASS*** |

\* Automatyczna kontrola „obcych plików wykonywalnych” zgłosiła `ffprobe.exe` z checkoutu. Uruchamia go zewnętrzny nadzorca (kontrola końcowa MP4, `generic_d3d11_supervise.py:26`), nie aplikacja z pakietu. Pozostałe kryteria spełnione.

FPS to pojedyncze krótkie próby zdominowane rozruchem. Nie porównywano z benchmarkami i nie powtarzano benchmarków (kod backendów bez zmian poza ścieżką FFmpeg mux NVIDIA).

### Cięcia, anulowanie, ponowienie (NVIDIA Native, `tools/cut_export_probe.py` z pakietu)

| Próba | Wynik |
| --- | --- |
| Dwa cięcia `[[1.001,3.003],[4.004,6.006]]`, eksport bezpośredni | plan 3 segmentów: OUT 0..29←SRC 0..29, 30..59←90..119, 60..119←180..239; `audio=concat_filter segments=3`; 120 klatek, wideo = audio = 4,004 s, Δ 0; dekodowanie rc 0 — **PASS** |
| Kolejka, dwa cięcia `[[2.002,3.003],[6.006,12.012]]`, anulowanie GUI w 2. segmencie (nowa opcja `--cancel-in-segment 2`) | anulowane 0,149 s po starcie segmentu 2 (64 klatki zakodowane), status `cancelled`, brak sygnału ukończenia i brak pliku wynikowego; `requeue_job` tego samego zadania w tej samej aplikacji → `done`, 120 klatek, segmenty 1..2, A=V=4,004 s, dekodowanie rc 0; procesy 0, TEMP pusty — **PASS** |

Po anulowaniu NVIDIA Native zostaje w folderze wyjściowym plik roboczy `cut.<job>-…tmp.mp4` (64 klatki, dekodowalny). To dotychczasowa polityka backendów innych niż Generic (P10.43), niezmieniona.

### GUI / podgląd (normalne okno Qt, z pakietu)

`--test-first-preview`, zimny start z zimnym cache podglądu: **PASS**, rc 0. Pierwsza widoczna klatka po 34,2 s (47 z 98 kafelków Esri pobranych), `hud_frame=done`, HUD ukryty na Ustawieniach, provider współdzielony między kartami, TEMP pusty, 0 procesów.

Zrzut obszaru podglądu: poprawna orientacja, HUD, kompas, wykresy, ramka mapy z trasą i atrybucją Esri. Obraz satelitarny w tej pierwszej klatce jest jeszcze ciemny (kafelki dociągane). Klatki eksportu Native i Generic mają pełną mapę satelitarną.

Kolejka: ścieżka enqueue → start → cancel → requeue → done potwierdzona powyżej.

## 5. Kontrola gotowości do wydania

- **CUDA na Pascalu:** dostępność `legacy_cuda` zależy od rzeczywistego testowego kodowania wspólnym FFmpeg (NVENC API 13.1). Na sterowniku 582.78 kończy się ono niepowodzeniem, więc GUI pokazuje tylko „NVIDIA Native D3D11”. Potwierdzone testami jednostkowymi (`test_pascal_cuda_not_offered.py`); sprzętowo na P400: NOT TESTED w tym zadaniu (P10.45: CUDA BLOCKED zgodnie z oczekiwaniem).
- **Generic i Native Pascal:** pliki i przypięcia bez zmian (`9ae958ea…`, FFmpeg 13.0). Poprawka mux NVIDIA dotyczy też Pascala (ten sam `ffmpeg.exe`, wcześniej z PATH) — **NOT TESTED na P400**.
- Pozostałe znane problemy (bez zmian, z raportów P10.45–P10.47): drobne różnice wizualne AMD; różnice mapy Intel; zimne wczytanie ~34 s przy pobieraniu kafelków; Intel Native (i NVIDIA Native) zostawiają częściowy MP4 po anulowaniu/błędzie — Generic usuwa go od P10.43.
- Nowych optymalizacji nie rozpoczynano.
- **Ochrona `C:\_DEV\SportCamHUD-generic`:** nie modyfikowano drzewa roboczego (HEAD `04f1c77`, 184 wpisy statusu przed i po). Utworzono ref `refs/backup/p10-48-local-20261126` = `0ffcdd8d7dbac0cc841decc6722ed1a9e1d7d265` (tymczasowy indeks; 61 zmienionych plików, usunięcie `agent.md` i nieśledzone źródła Generic GPU HUD/stage timing). Każdy plik zweryfikowano `git hash-object` (0 różnic). Ref `refs/backup/p10-43-local-20261126` zachowany. Nic nie wypchnięto z tego katalogu. Przywrócenie: `git checkout refs/backup/p10-48-local-20261126 -- <ścieżka>`.

## Zmienione pliki (commity `de5107d`, `fec9c0e`, `b659540`)

- Kod produktu: `src/ffmpeg/nvidia_native_exporter.py` (FFmpeg mux z runtime), `src/config_paths.py` (sprzątanie configu harnessu), `pyproject.toml` (`psutil`; dev: `cryptography`, `pybind11`, `pefile`).
- Manifesty: `runtime/runtime_manifest.json`, `runtime/generic/ffmpeg_runtime_manifest.json`, `runtime/generic/ffmpeg_runtime_pascal_manifest.json`.
- Narzędzia: `tools/provision_runtime.py`, `tools/make_runtime_release.py` (nowy), `tools/build_portable_release.py`, `tools/runtime_dist_check.py`, `tools/cut_export_probe.py`, `tools/first_preview_harness.py`.
- Testy: `tests/conftest.py`, poprawione fixture/mocki (8 plików), odzyskane 2 testy i fixture, `tests/_legacy_source.py`, 3 nowe pliki testów.
- Nie zmieniano: DLL, `def_layout.json`, backendów AMD/Intel/CPU, danych wejściowych.

## Ryzyka regresji

- Mux NVIDIA używa teraz `runtime/common/ffmpeg/ffmpeg.exe` zamiast pierwszego `ffmpeg` z PATH. Na stanowiskach walidacji był to ten sam plik. Na Pascalu NOT TESTED.
- `provision_runtime.py` nie pobiera już domyślnie artefaktu Actions; do czasu wgrania Release nowy checkout potrzebuje `--from` lub `--release-dir`.
- Zmiana `conftest.py` (sesyjny TEMP) dotyczy wszystkich testów; dwa pełne przebiegi nie wykazały regresji poza testem czasowym.

## Rekomendacja

**Gotowość do scalenia z `main`: BLOCKED** — nie scalać jeszcze. Pakiet kandydujący jest kompletny i przeszedł smoke z izolowanego środowiska. Do zdjęcia blokady:

1. Wgrać paczki `runtime-p10-48` na GitHub Releases (`make_runtime_release.py --publish` z tokenem) i potwierdzić provisioning świeżego clone z GitHub. Opcjonalnie dołączyć do Release ZIP portable i jego `.sha256`.
2. Krótki sprzętowy test na P400 (Native Pascal HEVC 120 klatek z pakietu `b659540`) po zmianie ścieżki FFmpeg mux.
3. Decyzja co do 160 przedistniejących błędów pełnego pytest (lista w `pytest_final/failing_modules.txt`) — przyjąć jako znany dług albo osobne zadanie porządkowe.

Po punktach 1–2 z wynikiem PASS rekomendacja zmienia się na scalenie warunkowe (punkt 3 jako znany dług).

## Dowody

`C:\_DEV\SportCamHUD-p10-41-rtx\dist\p10-48`:

- pytest: `pytest_before`, `pytest_after`, `pytest_final` (junit, logi, `temp_audit.json`), `suite11.log`;
- smoke: `smoke` (Generic120, NativeHEVCP3, NativeAV1P1, CUDAHEVC120, CPUHEVC120, NativeMultiCut, NativeCancelSeg2, gui-first-preview, klatki `*_f60.png`) oraz `smoke_fec9c0e_prefix` (próby przed poprawkami);
- pakiet i dystrybucja: `isolation_probe.json`, `runtime_dist_check.json`, `runtime-release`, `clean_provision.log`, `RELEASE_CANDIDATE_P10_48.json`, ZIP + `.sha256`;
- skrypty: `run_smoke.py`, `run_cut_smoke.py`, `run_preview_smoke.py`, `run_pytest.py`, `isolation_probe.py`, `import_scan.py`, `make_zip.py`.
