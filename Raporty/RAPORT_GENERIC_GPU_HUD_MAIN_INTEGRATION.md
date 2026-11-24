# P1 — integracja Generic GPU HUD Direct2D z głównym repozytorium

Data: 2026-11-16. **STATUS: PARTIAL**.

Implementacja GPU HUD, cztery poprawki AMD i poprawka square/rounded zostały przeniesione. Budowa MSVC, ABI oraz krótkie testy WARP przechodzą. Całości nie oznaczam PASS: wybrany istniejący zestaw testów ma cztery odtworzone błędy bazowe; zachowanie Native na sprzęcie NVIDIA/Intel nie było testowane. GPU HUD pozostaje domyślnie wyłączony i wymaga `TELEM_GENERIC_GPU_HUD=1` oraz izolowanej DLL przez `TELEM_GENERIC_DLL_OVERRIDE`.

## 1. Stan przed i po

Repo docelowe: `C:\_DEV\SportCamHUD-generic`, branch `main`, HEAD `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802` przed i po. Bez operacji na indeksie, commit, push, reset, clean ani restore.

Przed pracą: 38 wpisów śledzonych zmian/usunięć oraz 134 wpisów nieśledzonych. Pełny stan: `GPU_HUD_MAIN_INTEGRATION/status_before.txt`; zastany diff: `working_tree_before.diff`. Po integracji: 13 zmienionych istniejących plików i 6 nowych plików implementacji/narzędzi/testów, plus niniejszy raport i dowody w podkatalogu raportu. Szczegółowy stan po: `status_after.txt`.

Źródło `C:\_DEV\SportCamHUD_Generic_test` nie zawiera `.git`; status/HEAD są niedostępne (sprawdzone, fatal: not a git repository). Porównano fizyczne pliki src/tools, również ignorowane i nieśledzone; pakiet nie zawiera katalogu tests. `inventory.txt` obejmuje 37 różnic/braków, a `source_comparison.diff` pełne różnice tekstowe. Odczytano AGENTS.md i trzy wymagane raporty z pakietu.

Audyt zapisał 1104 sumy plików src/tools/tests/runtime i def_layout. Kontrola końcowa potwierdziła brak zmian runtime oraz def_layout, zachowanie plików AMD/Intel Native, całego nvidia_native_exporter.py, chart.py i compositor.py. Kopie zastanych wersji 13 edytowanych plików: `before/`; diff wyłącznie tej integracji: `integration_only.diff`. Pakiet testowy, media i prywatne ustawienia nie były zapisywane.

## 2. Brakujące moduły i zależności

W głównym repo brakowało `generic_gpu_hud.py`, `tg_gpu_hud.cpp/.h` oraz dwóch narzędzi GPU HUD. W pakiecie są też `generic_stage_timing.py` i `nvidia_cut_plan.py`: nie przeniesiono ich, ponieważ nie są zależnościami przenoszonego HUD i dotyczą osobnych rozszerzeń diagnostyki/Native.

Łańcuch: streaming → GenericD3D11Process → generic_gpu_hud → wspólne TelemFrameState/TelemIndicatorDesc, prepared_native_hud, nvidia_metric_values i istniejące helpery nvidia_native_exporter → tg_hud_* → tg_gpu_hud → wspólne klasy wskaźników, FontCache/IconCache → D3D11/DXGI, Direct2D 1.1, DirectWrite Factory3, WIC, COM. Builder kompiluje 10 modułów wskaźników oraz adapter HUD. Pinned FFmpeg pochodzi wyłącznie z runtime/generic, nagłówki AMF są źródłową zależnością bez ładowania runtime/amd.

Nowsze poprawki wykresów/clippingu w głównym repo zachowano. Nie zastąpiono nvidia_native_exporter wersją z pakietu (ma tam niezależne zmiany cięć i wykresów). Użyto obecnych helperów, obecnych struktur opisów oraz obsługi map/telemetrii. Nie kopiowano całych katalogów.

## 3. Pliki

Istniejące pliki zmienione w tej integracji:

- `src/ffmpeg/generic_d3d11.py`
- `src/ffmpeg/generic_d3d11_exporter.py`
- `src/ffmpeg/streaming.py`
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.cpp`
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.h`
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp`
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/segment_bar_indicator.cpp`
- `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/segment_bar_indicator.h`
- `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp`
- `src/native/generic/d3d11_generic/telem_d3d11_generic.h`
- `tools/build_generic_d3d11.py`
- `tools/build_generic_d3d11_clang.py`
- `tools/cut_export_probe.py`

Nowe pliki:

- `src/ffmpeg/generic_gpu_hud.py`
- `src/native/generic/d3d11_generic/tg_gpu_hud.cpp`
- `src/native/generic/d3d11_generic/tg_gpu_hud.h`
- `tools/generic_gpu_hud_portability_probe.py`
- `tools/validate_generic_gpu_hud_vendor.ps1`
- `tests/test_generic_gpu_hud_integration.py`

Native Generic i bindingi rozszerzono addytywnie: rozmiar TgAdapterInfo jest zachowany dzięki wykorzystaniu reserved[16] → trzy pola i reserved[13]; ABI pipeline nadal v2. Kontrole rozmiaru opisów/telemetrii odrzucają błędnego klienta. API tg_hud_* jest dodatkowe.

GPU HUD używa BGRA premultiplied i właściwego wariantu shadera. Streaming wysyła puste tokeny klatek, nie uruchamia puli Pillow ani render_frame_bytes_job w tej gałęzi. Test write_frame sprawdza NULL upload GPU i zachowanie uploadu Pillow, także przy włączonym audycie prostokątów. Błąd konfiguracji HUD zamyka pipeline i proces muxera przed propagacją wyjątku. Diagnostyka zapisuje tożsamość adaptera/enkodera z natywnego pipeline; harness czyta ją z generic_stats.json, zamiast zakładać format sygnału GUI z pakietu.

Default MSVC i clang zachowuje kompilację bez HUD. Dla clang dodano jawne `--gpu-hud`, wymagające izolowanego `--output-dir`; nie przeniesiono domyślnego kompilowania HUD z pakietu testowego. GPU build pod runtime jest odrzucany. Nie używano --install/--ffmpeg-bin.

## 4. Cztery poprawki AMD

1. **0001:** przeniesiona logika `pitch_src_clip` w map_indicator.cpp; wyłącznie przy TG_ENABLE_GPU_HUD i TELEM_NVENC_ENABLE_ROUTE_CULL. Nagrywane kafle/trasa ograniczone stałym prostokątem zależnym od viewportu oraz PitchSourceRadius+64, niezależnym od zasięgu całej trasy. PopAxisAlignedClip pozostaje przed markerem.
2. **0002:** `faulthandler.enable(all_threads=False)` w rozszerzonym harnessie. Zachowano direct/queue/queue_restart; dodane parametry zakresu i izolacja danych wymagane przez wrapper PS oraz normalne zamknięcie w finally. Brak -X faulthandler w wrapperze.
3. **0003:** wrapper z przechwyceniem `$child.Handle`, WaitForExit, jawnym błędem przy pustym ExitCode, MaxFrames 1..120 i NoDebugDump. Parser PowerShell: PASS. Rzeczywiste procesy python sys.exit(0)/sys.exit(7): odczyt 0/7, PASS. Eksport przez wrapper: NOT TESTED, zgodnie z zakazem MP4.
4. **0004:** effective_map_layout stosuje tę samą migrację _effective_indicator_cfg co Pillow; efektywny układ trafia zarówno do opisu mapy, jak i preloadu overlay. Oryginał layoutu pozostaje niezmieniony.

Dodatkowa korekta COM podczas przeglądu: fallback po CoIncrementMTAUsage wykonuje CoInitializeEx tylko raz, traktuje RPC_E_CHANGED_MODE jako istniejący apartment i wywołuje CoUninitialize wyłącznie po udanej własnej inicjalizacji. Usunięto możliwość niezbilansowanego dodatkowego wywołania STA.

## 5. Square / rounded

Poprawka jest lokalna w effective_map_layout, bez zmiany współdzielonego buildera Native: square → radius 0; rounded → zadany map_corner_radius (domyślnie 16 jak Pillow). Inne nazwy kształtów zachowują dotychczasowy promień. Testy porównują semantykę Pillow, niemutowanie układu, opis D2D i rzeczywistą powierzchnię alpha obu wariantów. PASS. def_layout.json bez zmian.

Nie deklaruję bitowego parytetu treści mapy ani poprawy innych kształtów.

## 6. Budowa i eksporty

MSVC Build Tools 2022 17.14, cl x64 14.44.35207, Windows SDK 10.0.26100.0: kompletny. Polecenia:

```powershell
python tools/build_generic_d3d11.py --gpu-hud --output-dir build/generic_gpu_hud_main
python tools/build_generic_d3d11.py --output-dir build/generic_gpu_hud_main_nohud
```

Obie budowy: PASS; obie kontroli tg_verify_libav_abi: rc=0, ABI_OK, avcodec 63.1.101 / avformat 63.1.101 / avutil 61.1.101. Clang builder zintegrowany i sprawdzony składniowo; kompilacja clang NOT TESTED, ponieważ preferowany MSVC działa.

DLL GPU: `C:\_DEV\SportCamHUD-generic\build\generic_gpu_hud_main\telem_d3d11_generic.dll`.
SHA256: `bcda6173f6a5c817f223cdd0290f3b53f3a6e05931e862b18a39f7caa0f5d4dc`.

Dumpbin: 31 eksportów, obecne tg_hud_is_supported, tg_verify_libav_abi, API pipeline/preview i HUD. tg_get_abi_version=2; tg_hud_is_supported=1. Zależności importowane: systemowe D3D11/DXGI/D2D/COM/DWrite/GDI, MSVC CRT oraz pinned avcodec/avformat/avutil; brak wymuszonych importów CUDA/NVENC. `exports.txt`, `dependents.txt`, `build.log`, `build_nohud.log` zawierają dowody. Produkcyjna DLL i manifesty nietknięte.

## 7. Testy

| Sprawdzenie | Wynik |
|---|---|
| Finalny wybrany pytest (4 pliki) | **62 PASS / 4 FAIL**, 8,04 s |
| Nowe testy test_generic_gpu_hud_integration.py | **27 PASS / 0 FAIL** (w powyższej liczbie) |
| Te same 3 stare pliki na przedintegracyjnych modułach, załadowanych tylko w izolowanym procesie | **35 PASS / 4 FAIL** |
| WARP 1280×720 / 0°, 17 wskaźników, 2 klatki | PASS |
| WARP 1920×1080 / 180°, historyczne opcje gauge, 17 wskaźników, 2 klatki, worker Qt | PASS; QT_WARP_SHUTDOWN_OK worker_joined=1 |
| D2D inicjalizacja z wymuszonym błędem, ponowna inicjalizacja, pusty HUD, usunięcie wskaźników/ghosting, double-close | PASS w obu smoke |
| Mapa v1/v2 × 720p/1080p × 0°/180° × pitch 0/45 | 16 przypadków PASS; każdy renderuje square i rounded |
| Długa syntetyczna trasa 1586 pkt, zasięg ok. ±0,8° przy zoom 18 | PASS w powyższych 16 przypadkach, EndDraw bez D2DERR_INTERMEDIATE_TOO_LARGE |
| ABI opisów/telemetrii (odrzucenie złego rozmiaru), ABI pipeline v2, historyczny ABI v1 | PASS |
| Gotowość sprzętowa AMD D2D1.1/effects/DWrite/WIC oraz NV12/P010 planar views | PASS; full_gpu_hud |
| Wymuszony błąd readiness D2D i ponowne enumerate | PASS; jawna odmowa GPU HUD, brak cichego fallbacku |
| Intel preflight | NOT TESTED: 0 adapterów Intel, kod 2 |
| Parser PS oraz kody wyjścia 0/7 | PASS |
| Ochrona plików i składnia zmienionych Pythonów | PASS |

Cztery błędy bazowe w test_generic_d3d11_selection.py: test_vendor_encoder_only_unless_media_foundation_opt_in, test_native_amf_is_explicit_only, test_selection_uses_first_passing_probe oczekują starej polityki bez automatycznego amf_native; test_plan_refuses_multi_clip_and_cuts oczekuje braku obsługi wielu klipów i używa niepełnego mocka timeline bez project_duration_s. Odtworzone na snapshotach sprzed integracji; nie zmieniano testów ani bieżącej polityki AMF/cięć. Wynik zestawu pozostaje FAIL, nie pominięto tych testów w podsumowaniu.

W pierwszym nowym teście użyto omyłkowo map_pitch zamiast pitch; poprawiono fixture, następnie potwierdzono has_pitch=1 dla wszystkich ośmiu przypadków pitch 45. Przejściową zmianę kodowania znaków w trakcie edycji wycofano semantycznie do UTF-8 i zweryfikowano względem snapshotów. Finalne wyniki dotyczą poprawionych źródeł. Zachowano dominujące zakończenia linii zastanych plików. Scoped git diff --check z core.whitespace=cr-at-eol: PASS; nie poprawiano białych znaków zastanych w pozostałych plikach.

Długa trasa nie wymaga tekstury odpowiadającej pełnemu zasięgowi: źródłowy clip zachowany i skompilowany; skrajny zasięg syntetyczny przechodzi rzeczywisty efekt 3D w WARP. Rozmiarów wewnętrznych alokacji Direct2D bezpośrednio nie odczytywano; pomiar VRAM/FPS NOT TESTED. Bez pełnego pytest, benchmarków, 4K, plików MP4, dekodowania oryginalnych mediów ani nowych plików audio.

## 8. Native i zachowane funkcje

AMD Native / Intel Native: pliki identyczne z audytem, włącznie z zastanymi zmianami użytkownika. NVIDIA Native exporter/config/ABI: identyczne z audytem. Testy struktur NVIDIA przechodzą. Wspólny map pitch clip chroniony makrem Generic; opt-in gauge needle/marker i segment replace są wywoływane wyłącznie przez Generic, domyślne pola wspólnych klas wyłączają te warianty w Native.

Gałęzie Native, QSV/device selection, LIVE MUX/audio, Main10/HLG, VBR, A/B/segmenty i klasyczny Pillow nie były zastępowane wersją z pakietu. Zachowano ich obecną logikę; testy CPU/Pillow submit oraz ABI/cięć dają kontrolę strukturalną. Obsługę NV12/P010 potwierdzono przez capability probe; rzeczywista kompozycja/encode do obu formatów: NOT TESTED. End-to-end NVIDIA/AMD/Intel Native: NOT TESTED w tym zadaniu bez eksportów. Sam brak modyfikacji nie dowodzi braku regresji sprzętowej.

## 9. Różnice względem pakietu

Zachowane główne zmiany wykresów i compositor, nvidia_native_exporter, pozostałe moduły aplikacji/GUI/monitoringu/telemetrii oraz cięć; lista pełna w inventory/source_comparison. Nie importowano stage timing ani niezależnego planu cięć NVIDIA. Generic exporter nie zależy od generic_stage_timing. Streaming zawiera tylko logikę HUD, cleanup i omijanie Pillow, zachowuje bazową politykę fallback/enkoderów. Clang ma jawny opt-in. Harness PS korzysta z tożsamości raportowanej przez natywny pipeline w generic_stats.json. Dodatkowe zmiany lokalne: square/rounded, COM fallback i pomijanie audytu CPU bufora w GPU. Testy są nowe, w pakiecie ich nie było.

## 10. Blokady przed włączeniem domyślnym

- Cztery czerwone testy bazowe wymagają oddzielnego uzgodnienia testów z bieżącą polityką AMF i cięć.
- Potrzebna sprzętowa walidacja Generic GPU HUD i regresji Native na NVIDIA i Intel oraz aktualnej integracji na AMD; w tej sesji wykonano AMD preflight i WARP, bez eksportu.
- End-to-end Main10/HLG, LIVE MUX, VBR, orientacja/cięcia z nową DLL, dłuższy cykl życia oraz rzeczywisty zestaw layoutów wymagają osobnej sesji eksportowej. Historia pakietu jest dowodem wcześniejszych testów, nie testem dzisiejszej integracji.
- Parytet treści kafli/antyaliasingu, prepared chart/icon pixel parity i pełne zużycie pamięci nie są wykazane.

Nie wystąpił konflikt wymagający utraty niezależnej funkcjonalności. Nie instalowano DLL. GPU HUD pozostaje testowy OFF.

## 11. Wynik i procesy

**PARTIAL** dla całego zadania; implementacja/budowa/nowe testy HUD: PASS; stary wybrany zestaw: FAIL (4 zastane). Finalny pytest 62/4, osobne smoke WARP 2/2. Wszystkie uruchomienia testów i kompilacji zostały odebrane do końca; Qt worker dołączony, normalne offscreen cleanup w finally. Ostateczna kontrola procesów i wynik ntfy są zapisane w podkatalogu dowodów.

Końcowa kontrola: brak procesów python/pythonw/ffmpeg/ffprobe/cl/link. Brak zmian spoza 13 dozwolonych istniejących plików w zapisanym zbiorze sum. HEAD i indeks bez zmian. Ntfy wysłane na MalcerzPOP, potwierdzenie serwera: id GmBalWswOepL (ntfy_response.json).
