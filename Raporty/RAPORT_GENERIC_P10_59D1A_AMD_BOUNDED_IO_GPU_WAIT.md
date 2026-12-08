# SportCamHUD — P10.59D1a — zabezpieczenie LIVE MUX, zapytań GPU AMD i domknięcie publikacji P10.59D1

**Data:** 2026-12-08  
**Status:** PASS (gotowość do P10.59D2)  
**Końcowy commit na `main`:** `3cea2353ce0bce37c82096beadc5df36ff7e8f7c` (`acd1ece8e94a72fd720fe7394c486da85c23f255` → `3cea2353ce0bce37c82096beadc5df36ff7e8f7c`)

## 1. Przyczyna obu usterek

1. **Nieograniczone blokowanie zapisu LIVE MUX (`std::ofstream::write`):**  
   W natywnej bibliotece AMD (`src/native/amd/d3d11_amf_pipeline/src/sc_h_amd_native.cpp`) zapis strumienia wideo do potoku wyjściowego korzystał z synchronicznego obiektu `std::ofstream h265Out`. Metoda `write()` blokowała wątek enkodera bez żadnego limitu czasu w przypadku zatrzymania lub przeciążenia odbiorcy potoku (procesu FFmpeg wykonującego LIVE MUX), a flaga błędu sprawdzana była dopiero po powrocie z `write()`. Uniemożliwiało to kontrolowane przerwanie zapisu z limitem czasu, natychmiastową reakcję na sygnał STOP oraz bezpieczną obsługę anulowanej operacji I/O.
2. **Nieograniczone pętle oczekiwania na zapytania GPU (`GetData == S_FALSE`):**  
   W potoku Direct3D 11 (`src/native/amd/d3d11_amf_pipeline/src/d3d11_vp_pipeline.cpp`) znajdowały się trzy aktywne pętle `while (m_context->GetData(...) == S_FALSE) {}` w funkcjach oczekiwania na zakończenie obliczeń oraz odczytu znaczników profilowania (`ReadProfilingTimestamps`). Brakowało w nich monotonicznego deadline'u, sprawdzania zdarzenia STOP, obsługi błędów `HRESULT` oraz sprawdzania stanu `GetDeviceRemovedReason()`.

## 2. Architektura zabezpieczeń

- **LIVE MUX oparty na Windows Overlapped I/O (`sc_h_amd_native.cpp`, `src/ffmpeg/amd_native_exporter.py`):**
  - Zastąpiono `std::ofstream` natywnym uchwytem Win32 (`HANDLE h265Pipe`), otwieranym z `FILE_FLAG_OVERLAPPED` (oraz obsługą `ERROR_PIPE_BUSY` przez ograniczone `WaitNamedPipeW`), w parze z ręcznie resetowanym zdarzeniem `h265PipeEvent`.
  - Każda operacja `WriteFile` z `ERROR_IO_PENDING` oczekuje z domyślnym monotonicznym limitem **15 sekund** przez `WaitForSingleObject` / `WaitForMultipleObjects` na zdarzenie zakończenia I/O lub zdarzenie `hStopEvent` (przekazywane przez zmienną `SC_H_AMD_STOP_EVENT` z wątku przekaźnika `SC_H_AMD_StopRelay` w Pythonie).
  - W razie przekroczenia limitu czasu lub sygnału STOP wywoływane jest `CancelIoEx(ctx->h265Pipe, &ov)`, a następnie wykonywane jest ograniczone oczekiwanie i potwierdzenie zakończenia operacji (`GetOverlappedResult` + `HasOverlappedIoCompleted`) **zanim** bufor lub struktura `OVERLAPPED` zostaną zwolnione.
  - Zaimplementowano pętlę zapisu częściowego (z zachowaniem offsetu pliku `h265FileOffset` dla zwykłych plików), obsługę zamkniętego potoku (`ERROR_BROKEN_PIPE` / `ERROR_NO_DATA` / `ERROR_PIPE_NOT_CONNECTED`), pomijanie ponownego `flush` w `sc_h_amd_close` przy `pipeFailed || stopRequested` oraz uporządkowaną propagację błędów (`_abort_early_mux_setup`, najpierw `_cleanup_native_resources()`, następnie `_abort_direct_mux()`, rozróżnienie `MuxError` niepauzującego kolejki od `GpuError` i `AMDNativeFinalizationError`).
  - Nie zmieniono LIVE MUX na zapis plików pośrednich audio/wideo i nie dodano dodatkowego kopiowania całych klatek.
- **Ograniczone oczekiwanie na zapytania GPU (`d3d11_vp_pipeline.h/.cpp`, `sc_h_amd_native.cpp`):**
  - Trzy pętle `GetData == S_FALSE` zastąpiono wspólnym mechanizmem `WaitForGpuQuery(...)` oraz `ReadProfilingTimestamps(..., std::chrono::seconds(15))` opartym na zegarze `std::chrono::steady_clock` z domyślnym limitem **15 sekund**, sprawdzaniem `m_stopEvent` oraz `GetDeviceRemovedReason()` i czytelnymi logami przyczyny (`[VP] ...`).
  - Zapytania profilujące po przekroczeniu limitu czasu lub błędzie innym niż `DXGI_ERROR_DEVICE_REMOVED` ustawiają `VPPipelineStats.profiling_unavailable = true` i nie przerywają prawidłowego eksportu.
  - Zapytania niezbędne dla poprawności wykonania potoku (`WaitForComputeCompletion`, `WaitForD3D11QueryBounded` dla odczytu P010/x265) oraz `DXGI_ERROR_DEVICE_REMOVED` kończą eksport kontrolowanym błędem.
  - Działające nieblokujące odczyty znaczników GPU z `D3D11_ASYNC_GETDATA_DONOTFLUSH` (`ReadEventForFrame`, `ReadFrameTimestamps`, `PollPreviewTap`) pozostały niezmienione.

## 3. Zmierzone czasy zakończenia testów awaryjnych

Wszystkie 8 deterministycznych scenariuszy w natywnym programie testowym `fault_tests.exe` zakończyło się sukcesem (**8/8 PASS**), z **zerowym przyrostem uchwytów** (przed testami: `141`, po testach: `141`, delta: `0`) i brakiem osieroconych procesów:

| Scenariusz awaryjny | Zmierzony czas | Wynik i kluczowa obserwacja |
| --- | --- | --- |
| 1. Odbiorca potoku przestaje czytać (prawdziwy named pipe, domyślny limit 15 s) | **15009,3 ms** | `err=1460` (timeout), `cancel_ok=1`, `gor_err=995`, `completed=1` |
| 2. Zamknięcie potoku podczas zapisu (prawdziwy named pipe) | **94,07 ms** | Kontrolowany błąd zapisu `err=233` (`ERROR_PIPE_NOT_CONNECTED`) |
| 3. Częściowy zapis (3 etapy: sync + `ERROR_IO_PENDING` + reszta) | **0,021 ms** | Zapisano pełne `4096 B` bez utraty bajtów |
| 4. STOP podczas oczekiwania na zapis (prawdziwy named pipe + `hStopEvent`) | **125,11 ms** | Natychmiastowe anulowanie zapisu `err=995` |
| 5. Opóźnione zakończenie anulowanej operacji (180 ms opóźnienia jądra po `CancelIoEx`) | **295,89 ms** | `confirmed=1`; bufor zwolniony dopiero po `HasOverlappedIoCompleted` |
| 6. `GetData` stale zwracające `S_FALSE` (`MockDevice`/`MockDeviceContext`/`MockQuery`) | **155,83 ms** / **155,88 ms** | Profilowanie: `export_continues=1, unavailable=1`; krytyczne: `controlled_fail=1` (`DXGI_ERROR_WAIT_TIMEOUT`) |
| 7. Błąd `HRESULT` (`E_FAIL`) i `DXGI_ERROR_DEVICE_REMOVED` | **0,30 ms** / **0,17 ms** | Profilowanie przy `E_FAIL` oznacza brak pomiaru; `E_FAIL` krytyczne i `DEVICE_REMOVED` przerywają potok |
| 8. STOP podczas oczekiwania GPU 15 s | **124,47 ms** | Natychmiastowe przerwanie pętli oczekiwania |

Test integracyjny Python E2E (`python_fault_e2e.py`) potwierdził dodatkowo: błąd potoku (`MuxError` / błąd klatki) → `pause_queue=False`, błąd GPU (`GpuError`) → `pause_queue=True`, a `ExportQueue` automatycznie przechodzi z zadania 1 (`error`) do zadania 2 (`done`).

## 4. Zachowanie podczas STOP i w kolejce sprzętowej

- **STOP podczas eksportu AMD i ponowienie (`--test-amd-export --mode queue --cancel-after-frames 30 --retry-after-cancel`):**  
  Anulowanie zgłoszone przy klatce 30 (`t=4,029 s`); eksport zatrzymał się kontrolowanie w **0,938 s** (`t=4,967 s`) z pustą listą procesów potomnych (`child_processes=[]`) i posprzątanym plikiem tymczasowym `.part`. Ponowione zadanie wystartowało przy `t=8,006 s`, ukończyło 120 klatek przy `t=15,048 s`, dając zdekodowany obraz identyczny bit-w-bit z wzorcem (`framehash_sha256=c5d52dcd2976d5dd8974c1d23369ad2b1a458bf6a0d2e81a34ef5f435b062069`).
- **Przejście kolejki do następnego zadania po kontrolowanym błędzie AMD:**  
  W 2-zadaniowej kolejce sprzętowej (`queue_error_hw.py`) Zadanie 1 (`amd_codec="av1"`, brak kodera AV1 na testowanym układzie AMD → kontrolowane `sc_h_amd_create=NULL`) zakończyło się ze statusem `render_status="error"` i pustym rejestrem procesów (`[PROC] registry empty`), po czym kolejka automatycznie uruchomiła i ukończyła Zadanie 2 (`amd_codec="hevc"`, 120 klatek, `render_status="done"`, wyjściowy MP4 `19 743 781 B`).

## 5. Kompilacja i wyniki testów sprzętowych

Przebudowano wyłącznie `sc_h_amd_native.dll` dotychczasowym toolchainem MSVC (`19.44`, CMake Release NMake): zachowano **ABI 9**, wszystkie **89 eksportów** (identyczne nazwy i numery porządkowe po zmianie prefiksu), flagi możliwości **0x7**, identyczne rozmiary i offsety struktur (`ScHAMDFrameTimings` 112 B, `ScHAMDHUDRect` 16 B, `ScHAMDQPFeedbackDiag` 144 B, `ScHAMDCapsReport` 36 B), ścieżkę `EXACT_COMPUTE` oraz ustawienia kompresji. Biblioteki `sc_h_gpmf_native.pyd` i `sc_h_trackup_rotate.dll` zachowano bez ponownej kompilacji z identycznymi sumami SHA-256.

Testy sprzętowe (120 klatek, 3840 × 2160, HEVC VBR 40 Mb/s, aktywny HUD i podgląd GPU; zweryfikowany rzeczywisty hash załadowanej `sc_h_amd_native.dll`):

| Scenariusz | Backend / brak fallbacku | Strumienie, VBR/QP i PTS/DTS | Zdekodowany obraz (`framehash_sha256`) i zgodność |
| --- | --- | --- | --- |
| 1. GoPro HLG Main10 | `amd` / `amd`, `fallback=none`, `exit=0` | 120 wideo / 188 audio (LIVE MUX), start `0,000 s`, czas `4,004/4,011 s`, Main 10 `yuv420p10le` `pc` `bt2020nc`/`arib-std-b67`, `qp_avg=31,483` (16–35) | `4257270d9ae7ad6b8023f154e42f8bcacd7aa59de9553dcd342ae796ee0fa642` (**bit-exact** z P10.58D i P10.59D1) |
| 2. Insta360 Ace Pro SDR Full (z `tilecache.sqlite`) | `amd` / `amd`, `fallback=none`, `exit=0` | 120 wideo / 188 audio (LIVE MUX), `yuvj420p` `pc` `bt709`, `qp_avg=24,042` (13–27) | `0f001d29d09d78a93c0130c1ef9c2e7ed2566544df365ff481356133079a4e6f` (**bit-exact** z `insta-baseline-seeded` i `insta-candidate-seeded`) |
| 3. DJI SDR Limited | `amd` / `amd`, `fallback=none`, `exit=0` | 120 wideo / 188 audio (LIVE MUX), `yuv420p` `tv` `bt709`, `qp_avg=22,717` (13–24) | `c5d52dcd2976d5dd8974c1d23369ad2b1a458bf6a0d2e81a34ef5f435b062069` (**bit-exact** z P10.58D i P10.59D1) |
| 4. Generic D3D11 (stara `telem_d3d11_generic.dll` `12b048fe…` obok nowych SC_H) | `generic_d3d11` / `hevc_amf`, `fallback=none` | 120 wideo / 187 audio (LIVE MUX), aktywny `generic_d3d11_gpu_tap` | `3998407cb549957fbef7b494200be7b05bf07270f17101a47e64b3ea78b0e0d6` (**bit-exact** z bazą Generic) |

Potwierdzono także tryby `EXACT_COMPUTE` (`check-sdr-context.py`: `(2, 0)` HLG_PRESERVE FULL, `(0, 1)` SDR FULL, `(0, 1)` SDR LIMITED), pełne dekodowanie bez błędów i poprawne znaczniki PTS/DTS we wszystkich plikach wyjściowych.

## 6. Testy regresyjne i klasyfikacja pozostałych błędów

- `tests/test_amd_pipeline_watchdog.py`: **5/5 PASS**, w tym oba naprawione testy:
  - `test_native_live_mux_write_is_overlapped_bounded_and_checked`: **PASS**
  - `test_profiling_gpu_queries_have_a_deadline`: **PASS**
- Pakiet testów provisioningu, izolacji, TrackUp, kompatybilności nazw i watchdog (`test_runtime_release_provisioning.py`, `test_vendor_runtime_isolation.py`, `test_p10_59b_naming_compatibility.py`, `test_generic_d3d11_selection.py`, `test_amd_pipeline_watchdog.py`, `test_intel_native_distribution.py`): **97/97 PASS** (0 SKIP, 0 FAIL).
- Końcowy zestaw regresyjny (28 plików, uruchomiony po atomowej aktualizacji manifestu i skryptów): **250 PASS, 28 SKIP, 6 FAIL** — **zero nowych regresji** (wszystkie trzy zaktualizowane asercje z P10.59D1 zachowane).
- Sześć odrębnych niezaliczonych testów odtworzonych na bazie P10.59C (niepowiązanych z naprawą P10.59D1a):
  1. `tests/test_dynamic_export_backends.py::test_case_g_nvidia_codecs_h264_hevc_only` — mock/etykiety kodeków NVIDIA;
  2. `tests/test_dynamic_export_backends.py::test_case_h_nvidia_all_codecs_available` — mock/etykiety kodeków NVIDIA;
  3. `tests/test_etap8s_flush_batching.py::test_flush_batching_above_lifecycle` — ścieżka wskaźnika `ABOVE` dla `None` bbox;
  4. `tests/test_export_lifecycle_p1_fixes.py::test_async_producer_exception_cleans_up_resources` — stary mock lifecycle AMD bez wymaganego `prepared_hud_provider` (`HUDNotReady`);
  5. `tests/test_export_lifecycle_p1_fixes.py::test_sync_exception_cleans_up_resources` — jw. (`HUDNotReady`);
  6. `tests/test_export_lifecycle_p1_fixes.py::test_cancel_event_closes_context_and_kills_proc_dec` — jw. (`HUDNotReady`).

## 7. Sumy SHA-256 bibliotek i wydania runtime

Wszystkie trzy wydania opublikowano w GitHub Releases z `--latest=false` (historyczne biblioteki i wydania pozostają zachowane), zweryfikowano anonimowe pobranie przez HTTPS (bez tokenu) i sumy SHA-256 archiwów oraz rozpakowanych binariów, a następnie przeprowadzono pełny czysty provisioning wszystkich komponentów (`common,amd,intel,nvidia,generic,app`) wraz z ładowaniem obok dotychczasowych DLL Intel, Generic oraz pinów NVIDIA (bez obecności i bez ładowania starych nazw AMD/GPMF/TrackUp). Uwzględniono przypięty toolchain **WinLibs GCC 16.2.0 UCRT r1 x86_64** w `tools/build_gpmf_native.py` i `runtime/runtime_manifest.json`.

| Komponent | Rozmiar | Pełne SHA-256 biblioteki | Wydanie GitHub Release i suma ZIP |
| --- | --- | --- | --- |
| `sc_h_amd_native.dll` | 323 584 B | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | [amd-native-p10-59d1a-aff86146b762](https://github.com/malcerz/SportCamHUD/releases/tag/amd-native-p10-59d1a-aff86146b762) (`sc-h-amd-native-win-x64.zip`: `45d303002a74edb2452e4ca4f82c96495ce094f085f47a2b7f548f7bde99fe17`) |
| `sc_h_gpmf_native.pyd` | 685 568 B | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | [gpmf-native-p10-59d1-b22f539d](https://github.com/malcerz/SportCamHUD/releases/tag/gpmf-native-p10-59d1-b22f539d) (`sc-h-gpmf-native-win-x64.zip`: `e9c7f1a38f7734f45f1b973ef1a83434f509596a01ca49782ad5c9ed91649d99`) |
| `sc_h_trackup_rotate.dll` | 15 872 B | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | [trackup-rotate-p10-59d1-9a521957](https://github.com/malcerz/SportCamHUD/releases/tag/trackup-rotate-p10-59d1-9a521957) (`sc-h-trackup-rotate-win-x64.zip`: `4a9a65aeaef89cfddf4907d1e90d482120c90946cd4a287038236a9042765801`) |

## 8. Podsumowanie gotowości do P10.59D2

- **Końcowy commit na `main`:** `3cea2353ce0bce37c82096beadc5df36ff7e8f7c`
- **Status gotowości do P10.59D2:** **GOTOWE (READY FOR P10.59D2)**. Wszystkie wymagania P10.59D1 oraz P10.59D1a zostały ukończone, zweryfikowane testami awaryjnymi, sprzętowymi i regresyjnymi oraz opublikowane na `main` i w GitHub Releases bez naruszenia komponentów LGPL/NVIDIA/Intel/Generic/FFmpeg/MPV.
