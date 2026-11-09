# RAPORT — Intel Native: dystrybucja portable i naprawa harnessu

Data: 2026-11-09
Repozytorium: `C:\_DEV\SportCamHUD-generic`, gałąź `main`, HEAD przed zadaniem `7f83e11`
(`C:\_DEV\SportCamHUD` nie był dotykany).

## 1. Zadanie

1. Upewnić się, że poprawna `telem_intel_native.dll`
   (SHA-256 `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106`)
   trafia do dystrybucji portable Win11:
   - w sposób odtwarzalny z czystego klonu,
   - z przypiętym toolchainem.
   Usunąć martwe backupy DLL z pakietu.
2. Harness: natychmiastowe wykrycie odmowy startu eksportu jako wyniku testu negatywnego.
3. Wydajność: tylko analiza istniejących logów, bez nowych benchmarków.
4. Krótkie testy końcowe.

Mechanizmy rozdzielczości, VBR, live mux i routingu z `915fe81` nie były zmieniane.

## 2. Stan początkowy

- Żaden plik `*.dll` nie jest śledzony jako DLL (`.gitignore`: `*.dll`).
  `runtime/runtime_manifest.json` przypina SHA-256 i rozmiar.
  `tools/provision_runtime.py` kopiuje pliki z innej instalacji z weryfikacją.
  Docstring `provision_runtime.py` błędnie twierdził, że część DLL jest w Git (poprawione).
- `tools/build_intel_native.py` wymagał ręcznie podanych ścieżek toolchainu i nagłówków oneVPL
  (praktycznie `scratch/toolchains`).
  - Nie przypinał wersji.
  - Nie sprawdzał hasha wyniku.
  - Hash zależał od znacznika czasu PE.
- Manifest wymagał `intel/bin/{avcodec,avdevice,avfilter,avformat,avutil,swresample,swscale}`.
  W drzewie roboczym tych plików w `intel/bin` nie ma.
  - Identyczne (te same SHA-256) pliki leżą w `runtime/generic/bin`.
    Loader `activate_vendor_dll_directory("intel")` dodaje `common/ffmpeg`, `generic/bin` i `intel/bin`.
  - Analiza importów PE: Intel DLL importuje `avformat-63`, `avcodec-63` i `avutil-61`;
    `avcodec` importuje `swresample-7`.
  - `avdevice` i `avfilter` nie są importowane; `swscale` nie jest importowany przez Intel Native.
- Śledzony flow `tools/build_portable_release.py`:
  - wymagał nieistniejących `intel/bin` FFmpeg DLL,
  - jest **BLOCKED** brakiem katalogu VC++ Redist z Visual Studio (stan sprzed zadania, poza zakresem).
- Flow Win11 EXE, czyli nieśledzone pliki użytkownika:
  `tools/build_portable_exe.py`, `build_portable_exe.ps1`, `assemble_dist.py`, `create_portable_zip.py`.
  Kroki: Nuitka standalone, potem `assemble_dist` (kopiuje `runtime/` 1:1), potem ZIP.
  Odfiltrowywał tylko część backupów; `*.dll.before-preview-*` przechodziło do pakietu.
- Harness: odmowa startu (np. h264 5.3K) emituje `sig_error`, a ten pokazuje modalny `QMessageBox.critical`
  wewnątrz `_start_render`.
  - Timer dialogów zamykał tylko teksty „Intel: wybrany kodek…”.
  - Tekst odmowy routingu („Intel: kombinacja…”) blokował pętlę do watchdoga (240 s).
  - Wynik był FAIL zamiast PASS testu negatywnego.

## 3. Jak poprawna DLL trafia do dystrybucji

Polityka repo pozostaje bez zmian: DLL nie są dodawane do Git.
- Kod własny jest w Git.
- Nagłówki oneVPL (MIT) są pobierane w przypiętej wersji.
- FFmpeg (LGPL) jest dynamicznie linkowany jako osobne DLL; nagłówki są w `third_party/ffmpeg-headers`.
- Toolchain nie jest w Git.

Ścieżka źródło → pakiet:

```text
python tools/provision_runtime.py --from <release> --vendors generic   # FFmpeg DLL (importy linkera)
python tools/build_intel_native.py --fetch --verify --install           # pobiera przypięte archiwa, buduje, weryfikuje, instaluje
py -3.14 tools/build_portable_exe.py                                    # Nuitka -> assemble_dist (+ runtime check) -> ZIP
```

- `tools/intel_native_build_pins.json` (nowy) przypina:
  - **LLVM-MinGW 20261006 ucrt-x86_64** (clang 23.1.3): URL, zip SHA-256 `317492c4…`, rozmiar 190 836 485 B;
  - **oneVPL/libvpl** commit `674d015b`: tar SHA-256 `9d5d3c22…` oraz hash drzewa `api/` `3b343cb3…` (40 plików);
  - **nagłówki FFmpeg** `third_party/ffmpeg-headers/include`: hash drzewa `ae57b0d5…` (35 plików);
  - SHA-256 źródła `telem_intel_native.c`, flagi clang, biblioteki linkera i oczekiwany wynik (`fcf2e445…`, 254 976 B);
  - `SOURCE_DATE_EPOCH=1794224867`, czyli TimeDateStamp wydanej DLL.
- `build_intel_native.py`:
  - przed buildem sprawdza wersję clang, hashe drzew nagłówków, hashe FFmpeg DLL względem manifestu i spójność pins z manifestem;
  - archiwa trzyma w cache `%LOCALAPPDATA%\SportCamHUD\toolchains`, poza repo;
  - `--fetch` pobiera archiwum i weryfikuje SHA-256; `--archives DIR` używa lokalnych archiwów;
  - `--verify` porównuje wynik z manifestem; `--install` kopiuje do `runtime/intel/bin` tylko zweryfikowaną DLL;
  - zapisuje `build_manifest.json` obok wyniku.
- Manifest: wpisy Intel FFmpeg mają `provided_by: generic/bin/<nazwa>` (identyczny plik w lokalizacji ładowanej przez loader).
  `avdevice`/`avfilter`/`swscale` mają `required: false` (nie są importowane).
  `provision_runtime.py`, `build_portable_release.py` i `runtime_dist_check.py` honorują `provided_by`.
- `tools/runtime_dist_check.py` (nowy) weryfikuje gotowy `dist`:
  - hashe manifestu (runtime + generic FFmpeg);
  - pinned Intel DLL;
  - rekurencyjne rozwiązanie importów FFmpeg Intel DLL w katalogach loadera;
  - brak binariów z `FORBIDDEN_SHA256`;
  - brak martwych backupów (`*.dll.bak*`, `*.dll.prev`, `*.dll.before-*`, `*.exe.old`… — z wyjątkiem `.dll.a/.tlb/.manifest/.config/.mui`);
  - `--load-intel`: ładowanie DLL w izolowanym procesie (PATH = System32) i sprawdzenie eksportów.
- `assemble_dist.py`:
  - pomija martwe backupy (`is_dead_backup`);
  - po złożeniu wywołuje `verify_dist`; problem przerywa build z `exit 1`.

## 4. Odtwarzalność buildu — wynik

| Test | Wynik |
|---|---|
| Build z przypiętych archiwów do świeżego cache (`--verify`) | `fcf2e445…` **MATCH**, rc=0 |
| `--no-pinned-timestamp --verify` (kontrola negatywna) | `26cccb95…` **MISMATCH**, rc=1; różnice tylko w bajtach znacznika czasu (129–130, 101893–4) |
| Pusty cache bez `--fetch`/`--archives` | czytelny błąd, rc=1 |
| **Czysty klon**: `git checkout-index` migawki commitu → `provision_runtime --from <repo> --vendors generic` → `build_intel_native --archives scratch/toolchains --toolchain-cache <nowy> --verify --install` | **MATCH `fcf2e445…`**, zainstalowana; `provision --check --vendors intel` → OK |
| `--fetch` (realne pobranie z sieci) | **NOT TESTED** — sprawdzono tylko URL (HEAD, rozmiar zgodny z pinem); archiwa użyte w testach mają przypięte SHA-256 |

Uwaga: bitowa identyczność DLL dowodzi identycznego kodu maszynowego,
ale nie dowodzi identycznej szybkości działania (pkt 7).

## 5. Pakowanie portable Win11 — wynik

Pełny build wykonano: `py -3.14 tools/build_portable_exe.py`, Nuitka 4.3.4 zainstalowana za zgodą użytkownika, MinGW64 pobrany przez Nuitkę.

- Nuitka standalone: 4808.8 s; assemble: 7.3 s; ZIP: 37.9 s; **rc=0** (łącznie 80.9 min).
- Runtime check w assemble: 19 plików manifestu zweryfikowanych, Intel DLL `fcf2e445…`, 0 problemów.
- `runtime_dist_check.py dist/SportCamHUD --load-intel` (py 3.15 z pefile): **OK**.
  - Importy rozwiązane do `runtime/generic/bin/{avformat-63,avcodec-63,avutil-61,swresample-7}.dll`.
  - DLL ładuje się w izolowanym procesie; eksporty `intel_native_pipeline_init_multi_ex` i `intel_native_set_output_size` są obecne.
  - Uwagi (nie błędy): brak opcjonalnych `avdevice`/`avfilter`; NVIDIA `telem_nvenc_p400.dll` ma hash różny od manifestu (wpis opcjonalny, stan sprzed zadania, nietknięty).
- ZIP `SportCamHUD-1.15-win64-portable.zip` (522.8 MB, 708 wpisów):
  - jedyny wpis `intel/bin` to `SportCamHUD/runtime/intel/bin/telem_intel_native.dll` z SHA-256 `fcf2e445…`;
  - **0** martwych backupów (w dev `runtime/intel/bin` jest ich 7 — pozostały nietknięte).
- Smoke EXE: `dist/SportCamHUD/SportCamHUD.exe` uruchomiony.
  - Okno „SportCamHUD v1.15 - generic-1.15”, Responding=True.
  - AUTO ENCODER `selected=intel`; MPV zainicjalizowany (hwdec d3d11va).
  - Zamknięty, bez procesów pozostałych.
  - Eksport z samego EXE: **NOT TESTED** (szczegóły w pkt 9).
- Wyniki przeniesiono poza repo: `C:\GoPro\TO\intel_portable_20261109\portable_output\` (`SportCamHUD\`, ZIP, `nuitka\`).
  Repo nie zawiera `build/` ani `dist/`.
- Log: `C:\GoPro\TO\intel_portable_20261109\portable_build.log`; wynik checka: `dist_check.json`.

## 6. Naprawa harnessu

`src/gui/qt/application.py` (tylko tryb `--test-*-export`):

- Nowy argument `--expect-reject`.
- Obserwator `_start_render` (`_install_start_observer`): gdy zwraca `False`, od razu wywołuje `_finish_start_rejection(reason)`.
  - Powód odmowy: `rt._render_start_rejection` albo „start refused without a reason (render busy)”.
  - Zapisuje do JSON: `start_rejected`, `expected_reject`, `rejection_reason`, `rejection_dialog`,
    `rejection_detected_after_s`, `output_exists`.
  - Kończy z kodem 0 tylko przy `--expect-reject`; bez tej flagi kończy kodem 1 z błędem „export start rejected: …”.
  - Nie czeka na klatki.
- Modalny dialog z tekstem równym powodowi odmowy jest zamykany od razu, a jego tekst jest zapisywany.
- `_on_render_error_bench` pomija błąd, który jest tą samą odmową (bez podwójnego raportu).
  Prawdziwy błąd eksportu przy `--expect-reject` daje FAIL: „expected a start rejection, but the export started and failed: …”.
- Eksport, który doszedł do końca przy `--expect-reject`, daje FAIL.
- Timeouty i watchdog dla eksportów, które naprawdę wystartowały, są bez zmian.

## 7. Wydajność (tylko istniejące logi, `C:\GoPro\TO\intel_res_20261109`)

- Plan zasilania „Wysoka wydajność”, PROCTHROTTLEMAX AC/DC 100% — OS nie ogranicza CPU.
- `% Processor Performance`: mediana 50–52% we wszystkich runach C1–C6, dla obu DLL (stara i nowa).
- Moc pakietu (Level Zero): średnio 10.2–15.0 W.
  - W 13 runach 4K FPS = 10.1–35.5, korelacja r(FPS, W) = 0.846.
  - Runy 1080p/720p: 43–52 FPS przy 12–14 W.
- Wniosek: zmienność wygląda na limit mocy/termiki platformy (PL firmware/EC).
  - Temperatur nie da się odczytać bez uprawnień administratora → **NOT PROVEN**.
  - Brak dowodów na regresję DLL (stara i nowa DLL mają ten sam rozkład).
- Nowych benchmarków nie uruchamiano.

## 8. Krótkie testy końcowe

Para: `C:\GoPro\2026-11-02\GX010418.MP4` + `2026-11-02_14-55-08.fit` (para kanoniczna z BENCHMARKS.md nie istnieje na tej maszynie).
Profil `fast`. Wyniki w `C:\GoPro\TO\intel_portable_20261109\`.

| # | Test | rc | wall | Wynik |
|---|---|---|---|---|
| N1 | h264 5.3K direct `--expect-reject` | 0 | 17 s | **PASS** — odmowa wykryta 1.267 s po kliknięciu, brak pliku wyjściowego |
| N2 | h264 5.3K queue `--expect-reject` | 0 | 18 s | **PASS** — 1.384 s |
| N3 | h264 5.3K bez `--expect-reject` | 1 | 17 s | **PASS** (oczekiwany FAIL: „export start rejected: …”) |
| N4 | `--expect-reject --fail-native-init`, hevc 1080p | 1 | 19 s | **PASS** — prawdziwy błąd nie jest liczony jako odmowa (`start_rejected=False`) |
| F1 | HEVC 4K→1080p direct, 300 kl., 11M | 0 | 32 s | **PASS** — szczegóły pod tabelą |
| F2 | HEVC 4K→1080p queue, 300 kl., 11M | 0 | 29 s | **PASS** — szczegóły pod tabelą |
| D1 | manifest i DLL w dystrybucji | 0 | — | **PASS** (pkt 5) |
| E2 | smoke GUI portable EXE | — | ~50 s | **PASS** (start, encoder intel, zamknięcie) |

- **F1** (direct):
  - ffprobe: hevc **Main 10** 1920×1080 yuv420p10le, 300 klatek, 10.010 s; aac LC 48 kHz 2 ch, 10.005 s (Δ 0.005 s).
  - Ścieżka: `INTEL NATIVE 8A ASYNC PIPELINE` z D3D11 VP + oneVPL; VP→Encoder CPU copies = 0; `audio_live_mux=true`.
  - Encoder zaakceptował `target_kbps=11000`.
  - `progress_checks.completed_100=true`, `finalize_all_100=true`, `monotonic=true`.
- **F2** (queue): `success=True`, Main 10 1920×1080 + aac 10.005 s, CPU copies 0, `audio_live_mux=true`,
  `completed_100` i `finalize_all_100` true, walidacja MP4 OK.
- Po każdym teście `tasklist` nie pokazał pozostałych procesów `python`/`ffmpeg`/`SportCamHUD`.
- Brak przypadkowego CPU fallbacku: ścieżka Intel Native D3D11/oneVPL i 0 kopii CPU, bez enkodera programowego.
  - Linia `[INTEL] Fallback reason: unsupported native vertical-slice configuration` w logu to istniejąca wcześniej, myląca diagnostyka.
    Pochodzi z bloku planowania ścieżki FFmpeg w `src/ffmpeg/streaming.py:1417` i występuje też w referencyjnych logach `intel_res_20261109` (AB1–AB4, A_1080p).
    Eksport faktycznie idzie ścieżką natywną.
    Do poprawy w osobnym zadaniu (poza zakresem).
- Testy jednostkowe:
  - 92 passed w drzewie roboczym (`test_intel_native_distribution` [19 nowych], `test_intel_native_resolution`, `test_resolution_route`, `test_export_finalization_lifecycle`, `test_finalization_tracker`);
  - 78 passed na migawce commitu (czysty klon).

## 9. Ograniczenia i ustalenia do osobnych zadań

- Eksport harnessem z portable EXE: **NOT TESTED**. Harness w EXE kończy się `ModuleNotFoundError: psutil`,
  bo Nuitka nie dołączyła `psutil`, którego używa tylko tryb harnessu. Builda nie zmieniałem.
  Testy eksportu uruchomiono z kodu źródłowego z tym samym `runtime/` (te same hashe DLL).
- Harness F1/F2/N1–N4 działał w drzewie roboczym, które zawiera niezacommitowane zmiany użytkownika
  (QP, ikona, NVIDIA itd.). Na izolowanej migawce commitu wykonano build DLL i testy jednostkowe, ale nie harness GUI.
- `--fetch` (rzeczywiste pobieranie toolchainu z sieci): **NOT TESTED**.
- Śledzony flow `tools/build_portable_release.py`: **BLOCKED** — brak VC++ Redist z Visual Studio (stan sprzed zadania).
  Poprawiono tylko listę FFmpeg Intel i `provided_by`.
- Martwe backupy DLL są **śledzone w Git** od commita bazowego `08af30a`, m.in.:
  - 6× `runtime/intel/bin/telem_intel_native.dll.*`,
  - 2× AMD,
  - `generic/bin/telem_d3d11_generic.dll.prev`.

  Zgodnie z zadaniem nie usunięto ich ze środowiska dev; pakiet je odfiltrowuje.
- `assemble_dist.py`:
  - ma zakodowane na sztywno `REPO_ROOT` oraz `build_meta` (`commit: generic-1.15`, `build_date: 2026-11-07`);
  - klon w innej lokalizacji wymaga edycji — poza zakresem.
- W smoke GUI EXE na maszynie Intel proces ładuje `runtime/amd/bin/telem_amd_native.dll`.
  Prawdopodobnie robi to sonda możliwości `src/ffmpeg/backend_capabilities.py`.
  To potencjalny konflikt z kontraktem separacji runtime; czy to stan sprzed zadania — **NOT PROVEN**. Do sprawdzenia osobno.
- NVIDIA `telem_nvenc_p400.dll`: hash różny od manifestu (wpis opcjonalny, nietknięty).
- Przyczyna zmienności FPS (limit mocy/termiki): **NOT PROVEN**.

## 10. Izolacja backendów

- Kod NVIDIA, AMD i Generic: bez zmian.
- `runtime_manifest.json`: zmienione tylko wpisy Intel FFmpeg.
  Niezacommitowany hunk użytkownika dla `telem_nvenc_native.dll` (790de0e9…) **nie** wszedł do commita.
- `application.py`: do commita weszły tylko hunki harnessu tego zadania (7 wstawek).
  Hunki użytkownika (QP harness, ikona, przeniesienie `--resolution`) pozostały niezacommitowane.
- Produkcyjny pipeline kodowania, VBR/bitrate, HDR, kodeki i presety, GUI oraz analiza QP: bez zmian.
- Audio pozostaje live-muxowane z oryginalnego MP4, bez pre-ekstrakcji.

## 11. Zmienione pliki (commit)

| Plik | Zmiana |
|---|---|
| `src/gui/qt/application.py` | harness: `--expect-reject`, natychmiastowe wykrycie odmowy startu |
| `runtime/runtime_manifest.json` | Intel FFmpeg: `provided_by`, `required` zgodne z importami PE |
| `tools/build_intel_native.py` | przypięty, weryfikowany, odtwarzalny build (`--fetch/--archives/--verify/--install`) |
| `tools/intel_native_build_pins.json` | nowy: piny toolchainu, oneVPL, nagłówków FFmpeg, źródła i wyniku |
| `tools/runtime_dist_check.py` | nowy: weryfikacja runtime dystrybucji, importy, ładowanie, backupy |
| `tools/provision_runtime.py` | `provided_by`, poprawiony docstring |
| `tools/build_portable_release.py` | lista Intel FFmpeg, `provided_by`, denylist backupów |
| `tools/assemble_dist.py` | filtr martwych backupów i runtime check (plik użytkownika, commitowany w całości za zgodą) |
| `tools/build_portable_exe.py`, `tools/build_portable_exe.ps1`, `tools/create_portable_zip.py` | flow Win11 EXE użytkownika, commitowany w całości za zgodą (bez zmian merytorycznych z mojej strony) |
| `tests/test_intel_native_distribution.py` | nowy: 19 testów |
| `Raporty/RAPORT_INTEL_NATIVE_PORTABLE_FINAL.md` | ten raport |

## 12. Podsumowanie

| Kryterium | Status |
|---|---|
| Poprawna DLL w pakiecie portable (dist + ZIP) | **PASS** |
| Pełny build portable (Nuitka → assemble → ZIP) | **PASS** |
| Odtwarzalność z czystego klonu (bitowo `fcf2e445`) | **PASS** (archiwa lokalne); `--fetch` NOT TESTED |
| Przypięcie LLVM-MinGW / oneVPL / FFmpeg | **PASS** |
| Martwe backupy usunięte z pakietu (dev nietknięty) | **PASS** |
| Harness: natychmiastowa odmowa = PASS testu negatywnego, prawdziwy błąd ≠ odmowa | **PASS** |
| HEVC 4K→1080p, brak CPU fallbacku, live mux audio, finalizacja 100% | **PASS** |
| Eksport z portable EXE | **NOT TESTED** (harness wymaga psutil) |
| Przyczyna niestabilności FPS | **NOT PROVEN** (prawdopodobny limit mocy platformy) |

**Status końcowy: PASS** (z ograniczeniami z pkt 9).
