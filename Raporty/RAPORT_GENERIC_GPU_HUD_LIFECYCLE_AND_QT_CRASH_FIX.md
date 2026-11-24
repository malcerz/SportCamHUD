# Generic GPU HUD — cykl życia Direct2D/COM i zamykanie harnessu

Data: 2026-11-16. Status końcowy: **PARTIAL**.

## Wynik

- **JEDEN rzeczywisty eksport, 90/90 klatek, proces zakończony kodem 0**, bez `os._exit`, bez 0xC0000005, bez fallbacku CPU i bez pozostawionych procesów testowych/FFmpeg.
- Prędkościomierz, bateria i cała warstwa HUD: bit-identyczne z poprzednią zweryfikowaną wersją GPU na wspólnych klatkach 0, 59, 60.
- Poprawiono jawne zamykanie podglądu/Qt oraz zarządzanie MTA i referencjami bibliotek D2D/DirectWrite.
- **Historycznego 0xC0000005 nie odtworzono przed poprawką. Jego rzeczywisty stack i przyczyna pozostają NOT PROVEN.** Sukces obecnego eksportu nie dowodzi trwałego usunięcia historycznej awarii.
- **Brak wzrostu pamięci/uchwytów: FAIL.** Wzrost odtworzono również w minimalnym programie D2D bez kodu HUD. Pozostające nazwane uchwyty odpowiadają ciągom w załadowanym `nvspcap64.dll` NVIDIA Capture/Overlay. Nie zmieniano ustawień systemowych ani overlayu użytkownika.

## Stan wejściowy i bezpieczeństwo

Katalog: `C:\_DEV\SportCamHUD-generic`, gałąź `main`, HEAD `04f1c776797e0d27114340f6d0448d6a2f3596a4`. Przeczytano aktualny AGENTS.md, BENCHMARKS.md i oba wskazane raporty. Sprawdzono `git status -sb`, HEAD, gałąź i remotes. Working tree zawierał wiele wcześniejszych zmian i plików nieśledzonych; zachowano je.

Przed zmianami wykonano osobne, zweryfikowane SHA-256 kopie edytowanych istniejących plików i prototypowej DLL w `scratch/gpu_hud_lifecycle_20261116/backup/`. Starszych raportów nie edytowano. Bez stagingu, commitów, push, reset/clean. Bez zmian oryginalnych MP4/FIT, prywatnej konfiguracji, manifestów runtime, NVIDIA Native i ustawienia domyślnego GPU HUD.

Niekanoniczna para wejściowa została jawnie przejęta z poprzedniego raportu, bez zgadywania parowania: `GX010427.MP4` + `2026-11-05_14-52-37.fit`. Kanoniczny zestaw z poprzedniej walidacji był niedostępny. Nie wykonywano benchmarku wydajności.

## Diagnoza zamykania

### Co potwierdzono

Zastany `tools/cut_export_probe.py` kończył się instrukcją **`os._exit(0)`**. W tej postaci omijał destrukcję Qt, mpv i normalną finalizację Pythona. To faktyczny stan kodu na początku tego zadania; jest niespójny z wcześniejszym opisem awarii przy naturalnym zamykaniu. Nie uznano tej instrukcji za naprawę i usunięto ją.

Harness ręcznie pompował `app.processEvents()`, nie zamykał jawnie okna i nie wchodził w końcowy event loop. `MainWindow.closeEvent()` nie kończył mpv i workera kompozycji. `PlaybackMixin` tworzy także timery bez rodzica (`_mpv_timer`, `_cut_jump_timer`), więc samo zatrzymanie potomnych timerów kontrolera nie wystarczało.

Zainstalowane `python-mpv` ma w `terminate()` wywołanie `mpv_terminate_destroy` oraz `join()` wątku zdarzeń. Wykorzystano tę normalną drogę przed usunięciem HWND, zamiast liczyć na `__del__`.

### Próby bez eksportu

| Próba | DLL | Kod procesu | Wynik |
|---|---|---:|---|
| Puste GUI, rzeczywisty `app.exec()`, otwarcie/zamknięcie przed poprawkami | produkcyjna | 0 | brak AV |
| Puste GUI, powrót bez close/exec, przed poprawkami | produkcyjna | 0 | brak AV; nieprawidłowy sposób zakończenia nie odtworzył crashu |
| Wczytany projekt, bez kodowania, naturalny powrót przed poprawką cleanup | produkcyjna | 0 | brak AV |
| Wczytany projekt i zakładka renderowania, bez kodowania, przed poprawką cleanup | poprzedni prototyp | 0 | brak AV |
| Puste GUI, jawne usunięcie window/controller/app po poprawce | produkcyjna | 0 | PASS |
| Harness `--no-export`, projekt + zakładka renderowania, po poprawce | produkcyjna | 0 | PASS |
| Harness `--no-export`, projekt + zakładka renderowania, po poprawce | nowy prototyp | 0 | PASS |

W testach użyto `-X faulthandler` i diagnostycznej biblioteki z vectored exception handlerem dla AV, zapisującym adresy, moduły i symbole bieżącego natywnego stacku bez przechwytywania wyjątku (`EXCEPTION_CONTINUE_SEARCH`). Nie wystąpił AV, więc nie powstał `native_stack.log`. Brak stacku historycznego błędu nie został zastąpiony domysłem o Qt lub DLL.

W jednej próbie z mpv faulthandler wypisał first-chance SEH `0xe24c4a02`, z Python stackiem w `mpv._event_generator` oraz `mpv.terminate`. Proces kontynuował pracę i zakończył się 0. **To inny kod niż 0xC0000005**; sam ten komunikat nie dowodzi awarii Qt. Log zachowano, wyjątku nie filtrowano.

### Obecna kolejność kończenia harnessu

`DONE / zapis result.json` → `finally` → `window.close()` → anulowanie/join aktywnego eksportu, jeśli potrzebne → anulowanie i oczekiwanie na przygotowanie map → zatrzymanie prefetch i eksportowego preview → zatrzymanie timerów kontrolera i podglądu → join workera kompozycji → zamknięcie natywnego preview → `mpv.terminate()` z join → zatrzymanie QMediaPlayer → zakończenie closeEvent → jawne usunięcie okna przez shiboken → obsługa DeferredDelete → krótki prawdziwy `app.exec()` zakończony `app.quit()` → normalny powrót z Pythona.

Jeśli worker nadal korzysta z zasobów, okno odmawia zamknięcia; harness zgłasza błąd zamiast wymusić sukces. Nie dodano `QThread.terminate`, wymuszania kodu 0 ani przechwytywania AV. W sprawdzanej ścieżce workery aplikacyjne są `threading.Thread`; wątki wewnętrzne Qt/mpv kończą się wraz ze swoimi właścicielami i procesem. Log końcowy potwierdza `worker_alive=0` i join mpv/kompozycji.

## Poprawki Direct2D/COM

Poprzednio `tg_gpu_hud_create()` wykonywał `CoInitializeEx(MTA)`, zapisywał tylko bool, a `tg_gpu_hud_destroy()` wywoływał `CoUninitialize()` w wątku zamknięcia. Potok otwiera, renderuje i zamyka się przez wywołania serializowane przez `ApiLock`, lecz wywołania mogą pochodzić z różnych wątków. Bool nie reprezentował prawidłowo własności inicjalizacji COM.

Zastąpiono tę parę **`CoIncrementMTAUsage` / `CoDecrementMTAUsage` z cookie per HUD**. To mechanizm Windows przeznaczony do utrzymania MTA przy zmieniających się workerach; cookie można zwolnić w innym wątku. Nie przenosi się licznika `CoInitializeEx` między wątkami i nie pozostawia inicjalizacji na wątku tworzenia. Cookie jest zwalniane po obiektach, również przy częściowej awarii inicjalizacji. [Dokumentacja Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/combaseapi/nf-combaseapi-coincrementmtausage).

Test międzywątkowy celowo kończy wątek tworzenia przed uruchomieniem osobnych wątków renderowania i niszczenia. Sprawdzono wywołania z workerów MTA/implicit MTA. Dowolne mieszanie istniejących STA/apartmentów nie jest objęte tym testem. WIC dostarczany przez Windows obsługuje MTA; nie testowano zewnętrznych kodeków WIC. [Dokumentacja WIC](https://learn.microsoft.com/en-us/windows/win32/wic/-wic-howwicworks).

Jawne referencje `LoadLibraryW(d2d1.dll/dwrite.dll)` są teraz przechowywane w HUD. `FreeLibrary` następuje po destruktorach cache i zwolnieniu wszystkich obiektów należących do HUD. Nie zwalnia się ich przed obiektami z vtable w tych modułach. DirectWrite używa fabryki `ISOLATED` dla fontów konkretnego renderera. Nieudana inicjalizacja WIC przerywa tworzenie, zamiast pozostawić niepełny renderer.

Niszczenie: `DiscardDeviceResources` wskaźników → usunięcie wskaźników i efektów → font/icon/geometry cache → odpięcie celu kontekstu → bitmapa, fabryka, kontekst i urządzenie D2D → destruktory wektorów/map telemetrii, sampli, tras i kafelków → FreeLibrary → zwolnienie cookie MTA. Offscreen następnie zwalnia staging i teksturę, wykonuje ClearState/Flush D3D11 i zwalnia kontekst/urządzenie. Kolejności potoku renderowania nie zmieniano.

Dodano domyślnie nieaktywną diagnostykę `TELEM_GENERIC_TEST_D2D_FAIL=1`: wymusza niepowodzenie po utworzeniu urządzenia/kontekstu D2D, przed DirectWrite. Powrót to błąd inicjalizacji; brak fallbacku CPU. Produkcyjna DLL pozostaje bez tej zmiany.

Główna Generic DLL pozostaje współdzielonym cache modułu Pythona przez czas życia aplikacji, ponieważ eksporter i podgląd współdzielą jej funkcje. Nie dodawano niebezpiecznego unloadu w czasie pracy tych użytkowników. Osobno sprawdzono **10 cykli jawnego LoadLibrary/create/render/close/FreeLibrary** w izolowanym procesie, bez wywoływania starych wskaźników po unloadzie: kod 0. Test ten także wykazuje wzrost zasobów; sam brak crashu nie jest dowodem braku wycieku. Istniejące procesowe referencje kompilatora shaderów w ogólnym potoku nie były przebudowywane w ramach tego patcha.

## Testy cykli i zasobów

Artefakty: `scratch/gpu_hud_lifecycle_20261116/`.

- `generic_gpu_hud_lifecycle_probe.py`: 40 cykli, następnie diagnostyczna próba 20 cykli. Każdy cykl: create → pusta klatka bez starego HUD → upload telemetrii/tras/kafelka/sampli/stylu → zestaw wskaźników 3/1/0 → render → sprawdzenie pustej tekstury po usunięciu wskaźników → błędny rozmiar readback → ponowny poprawny render → close → drugi close → wymuszony błąd inicjalizacji → ponowne poprawne open/close.
- Próba 20 cykli obejmuje 40 udanych tworzeń i 20 wymuszonych nieudanych tworzeń. Wszystkie asercje funkcjonalne przeszły; **końcowy kod 1**, bo asercja braku wzrostu uchwytów nie przeszła.
- Próba 40 cykli: **kod 1**, wzrost po rozgrzewce: private +24 940 544 B, RSS +23 089 152 B, uchwyty +184, liczba wątków bez wzrostu. Pierwsza wersja sondy nie zapisała JSON przed asercją; wartości zachowano w `stress.log`. Poprawiono sondę, by kolejne niepowodzenie zachowywało pomiary.
- Concurrent render/close: `ApiLock` pozwala zamknięciu zaczekać na wywołanie render; worker zakończony i dołączony, kolejna inicjalizacja poprawna, **kod 0** (`concurrent_close.log`). Nie wymuszano błędu sterownika w środku `EndDraw` ani hard-kill wątku.
- Testy jednostkowe/offscreen parytetu i EOF/anulowania: `python -m pytest tests/test_generic_gpu_hud_gauge_battery.py tests/test_generic_gpu_hud_prototype.py tests/test_generic_eof_sentinel_cancel.py -q` → **14 passed, kod 0**. Bez pełnego pytest.
- Po eksporcie dodano jeszcze odmowę usunięcia okna, gdy eksportowy worker preview lub prefetch nadal pracuje. Końcowe puste GUI z jawnym usunięciem window/controller/app: **kod 0** (`gui_final.log`). Nie powtarzano eksportu po tym dodatkowym guardzie. `py_compile` i `git diff --check` z uwzględnieniem repozytoryjnych CRLF: PASS.

Pomiary próby 20 cykli (`stress2.json`, bytes):

| Punkt | Private | RSS | Uchwyty | Wątki | DXGI local GPU |
|---|---:|---:|---:|---:|---:|
| przed pierwszym HUD | 835 948 544 | 66 519 040 | 375 | 27 | 0 |
| cykl 9, po głównym close, przed fault/recovery | 896 040 960 | 105 758 720 | 502 | 29 | 0 |
| końcowy, po 20 pełnych cyklach | 907 440 128 | 117 977 088 | 566 | 29 | 0 |
| delta względem punktu rozgrzanego | +11 399 168 | +12 218 368 | +64 | 0 | 0 |

DXGI mierzy użycie lokalnego segmentu GPU bieżącego procesu, po zwolnieniu renderera, na adapterze 0. Zero nie dowodzi braku wszystkich zasobów systemowych/COM. Dokładnego census wszystkich żywych obiektów COM debug layerem nie wykonano.

### Izolacja wzrostu uchwytów

1. Samo MTA cookie, 31 cykli: po rozgrzaniu uchwyty 203 → 203.
2. Sam D3D11 create/release, 41 cykli: po rozgrzaniu 275 → 275; private ok. 31–32 MB bez liniowego wzrostu.
3. D3D11 + D2D device/context, bez jakiegokolwiek kodu HUD/fontów/map: **+2 uchwyty/cykl**, również z jawną fabryką D2D i po `Flush`/`ClearResources`. Powroty `Release`: kontekst D2D=0, urządzenie D2D=0, urządzenie D3D11=0 (`component_release.log`).
4. Nowe uchwyty: typ `Section`, nazwa kończąca się `{2627E361-24E2-4F14-99ED-A20D0685D8DD}_v21`; typ `Mutant`, analogiczna nazwa `_v21_0`. Moduł `C:\Windows\System32\nvspcap64.dll` jest załadowany w procesie. Ten dokładny GUID i `_v21` występują jako ciąg ASCII w jego binarium (offsety 1 038 121 i 1 038 158).

To mocny dowód powiązania uchwytów z NVIDIA Capture/Overlay i minimalną ścieżką D2D, a nie ze starymi stanami telemetrycznymi HUD. Nie zebrano stacku samej alokacji uchwytów, więc przypisanie całego wzrostu private bytes wyłącznie NVIDIA byłoby nadmiernym wnioskiem. **Nie zadeklarowano braku wycieków.** Nie podniesiono progów testu, nie odjęto wzrostu kontrolnego od wyniku i nie zamykano cudzych uchwytów.

## Jedyny eksport — wynik końcowy

Normalny GUI harness, uruchomiony przez wrapper włączający wyłącznie diagnostykę AV: `direct generic`, wycięcie `[[2.0,62.0]]`, `--max-frames 90`, `--timeout 180`, `TELEM_GENERIC_GPU_HUD=1`, testowa DLL przez override. Izolowana konfiguracja jest kopią layoutu; plik źródłowy pozostaje bez zmian.

| Kryterium | Wynik |
|---|---|
| Liczba rzeczywistych eksportów | **1**, 90 klatek; drugiego nie uruchomiono |
| Kod procesu harnessu | **0 / 0x00000000**, całość 18,2 s |
| MP4 | HEVC Main 10, 3840×2160, yuv420p10le, HLG, **90 zdekodowanych klatek** przez ffprobe |
| Audio | AAC LC, LIVE MUX; wideo i audio po 3,003 s, delta 0 |
| Backend/enkoder/adapter | generic_d3d11 / hevc_nvenc / RTX 5070 Ti |
| HUD | GPU_D2D1, 17 wskaźników, 0 workerów CPU HUD, fallback_reason=none |
| Native finish | frames=90, packets=90, rc=0 |
| Direct2D | inicjalizacja i render bez błędu; brak AV stacku |
| Zamykanie | shutdown complete, MPV/kompozycja joined, preview worker_alive=0 |
| Procesy po testach | brak python.exe, ffmpeg.exe, ffprobe.exe z testów; wszystkie sesje narzędzi doczekały końca |
| Parytet | całe surowe HUD BGRA klatek 0,59,60 względem poprzedniego poprawionego GPU eksportu: max_diff=0, MAE=0, 0 różnych pikseli |

Artefakty: `export90/run.log`, `run.err.log`, `result.json`, `generic_stats.json`, `exit.txt`, `ffprobe.json`, zrzuty `export90/dump/`, `export_parity.json`. Nie powtarzano eksportu CPU ani eksportu poprzedniego prototypu. Syntetyczne testy wskazówki/baterii ponownie przeszły względem ich kontraktu Pillow.

Nie optymalizowano FPS. Jedyny krótki eksport z diagnostycznymi readbackami miał pipeline_fps ok. 85,33; nie jest porównywalnym benchmarkiem wobec wcześniejszych ~140 FPS.

## Zmienione pliki w tym zadaniu

| Plik | Zmiana |
|---|---|
| `tools/cut_export_probe.py` | `--no-export`, normalne cleanup w finally, końcowy event loop, usunięcie os._exit, błąd przy nieudanym eksporcie |
| `src/gui/qt/main_window.py` | odmowa destrukcji podczas aktywnego workera, wait map preparation, stop eksportowego preview i playback |
| `src/gui/qt/_mixins/playback_mixin.py` | jawne shutdown timerów, kompozycji, natywnego preview, mpv i QMediaPlayer |
| `src/native/generic/d3d11_generic/tg_gpu_hud.cpp` | cookie MTA, referencje modułów i FreeLibrary, isolated DirectWrite, kontrola WIC, fault injection |
| `tools/generic_gpu_hud_lifecycle_probe.py` | ograniczona sonda cykli, stanów, błędów i pamięci; nie ukrywa niepowodzenia zasobów |
| `build/generic_d3d11_clang/telem_d3d11_generic.dll` | wyłącznie izolowana DLL testowa, ABI verify rc=0 |
| bieżący raport i `scratch/gpu_hud_lifecycle_20261116/` | dowody, diagnostyczne programy, backupy i wyniki |

Hash nowej DLL testowej: `E2F870F4A4C3B3E03F929BECB66B7BE2A3D3E05D6AA874331EE43E21725EB2A8`.

Hash produkcyjnej DLL przed/po, bez zmian: `12BFC1BE5ADF322A95D3FAB70DC419D2A15224B0623E4C0F482C563D9BFB3ECA`.

Hash `def_layout.json` przed/po, bez zmian: `462B3654B510293C33749F5F9EF4B832DEFFF67C94473D5B736FAD896F4D8651`.

## Pozostałe ryzyka i decyzja

- **NOT PROVEN:** rzeczywista przyczyna i stack historycznego 0xC0000005. Nie odtworzono go w próbach bazowych, dlatego nie oznaczono go jako definitywnie naprawionego.
- **FAIL:** brak wzrostu wszystkich zasobów procesu. Minimalny reproducer D2D oraz nazwy uchwytów wskazują na NVIDIA Capture/Overlay. Potrzebny osobny kontrolny test z wyłączonym przez użytkownika overlayem lub na innym środowisku; bieżące zadanie nie zmienia globalnych ustawień NVIDIA.
- **NOT TESTED:** AMD/Intel, produkcyjny eksport (sprawdzono produkcyjną DLL w GUI bez eksportu), NVIDIA Native w działaniu, dowolne wywołania między istniejącymi STA, zewnętrzne kodeki WIC, awaria urządzenia w środku EndDraw, pełny COM live-object census, długie sesje i aktywny eksport przy zamykaniu całego GUI.
- Sonda potwierdza czystą klatkę po odtworzeniu/removal wskaźników i niszczenie danych per HUD; nie jest pełnym testem poprawności pobierania i dekodowania wszystkich kafelków map w każdej rekonfiguracji.
- Ryzyko regresji: wspólne zamykanie GUI dotyczy także innych backendów. Dodane oczekiwanie jest ograniczone i odmowa zamknięcia chroni zasoby; pozostałe backendy nie dostały testu sprzętowego w tym zadaniu.

**Decyzja: PARTIAL.** Kontrolowany eksport i zamykanie obecnej wersji przeszły. Poprawiono konkretne błędy własności zasobów, ale nie spełniono rygorystycznego warunku braku wzrostu uchwytów ani dowodu rzeczywistej przyczyny historycznego AV. GPU HUD pozostaje domyślnie wyłączony; prototyp nie został zainstalowany produkcyjnie.

## Ntfy

Wysłano na `MalcerzPOP`: **HTTP 200**. Treść zawiera status PARTIAL, brak AV w obecnych próbach z zastrzeżeniem braku dowodu trwałej naprawy, stan Direct2D/COM, niepowodzenie kontroli zasobów, wyniki testów i względną ścieżkę raportu. Bez prywatnych ścieżek wejściowych. Odpowiedź zapisana w `scratch/gpu_hud_lifecycle_20261116/ntfy_response.json`. Bezpośrednio przed wysłaniem ponownie sprawdzono procesy: brak python.exe/ffmpeg.exe/ffprobe.exe. Hash produkcyjnej DLL i layoutu nadal niezmieniony.
