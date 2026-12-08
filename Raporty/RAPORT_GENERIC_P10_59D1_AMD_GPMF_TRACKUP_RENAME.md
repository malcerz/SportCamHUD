# SportCamHUD — P10.59D1 — migracja AMD Native, GPMF i TrackUp

**Data** 2026-12-08. **Status** PARTIAL, publikacja wstrzymana. **Stan main po zadaniu** `acd1ece8e94a72fd720fe7394c486da85c23f255`.

Trzy biblioteki SC_H i ich wiązania działają w izolowanym worktree. Ukończono testy sprzętowe AMD i Generic D3D11. Dwa testy bezpieczeństwa wykonania AMD nadal ujawniają usterki obecne w P10.59C. Kandydaci są zachowani lokalnie do dalszej walidacji.

## Przygotowanie

- Przeczytano P10.59A, B i C oraz wyniki P10.58D. Wykonano `git fetch origin` i `git merge --ff-only origin/main`. Stan źródeł bazowych był już aktualny.
- Zabezpieczono wybrane dane aplikacji, layouty, presety, kolejki, lokalne zmiany śledzone i pliki nieśledzone oraz biblioteki runtime. Sprawdzono sumy kopii. Porównanie końcowe potwierdziło identyczny status Git, identyczne patche lokalne i nienaruszone trzy binaria referencyjne w oryginalnym checkout.
- Synchronizacja z dotychczasowym manifestem zakończyła się `provision: OK`, kod 0. Manifest oznacza dwa nieobecne składniki Intel, `avdevice-63.dll` i `avfilter-12.dll`, jako opcjonalne.
- Użyto kanonicznych źródeł, oddzielnych worktree oraz kopii layoutu i izolowanych katalogów danych sesji. Zachowano produkcyjne dane aplikacji, ustawienia, kolejkę, cache, FFmpeg, MPV, wersję aplikacji, historyczne źródła i eksperyment P10.58B LGPL. Zakres kompilacji obejmował wyłącznie AMD Native, GPMF i TrackUp. Bez kompilacji EXE, Portable ZIP ani MSIX.

## Zmiana nazw i sumy kontrolne

| Biblioteka wzorcowa | Kandydat | SHA-256 kandydata |
| --- | --- | --- |
| `telem_amd_native.dll` (`b3004eec`) | `sc_h_amd_native.dll` | `46685bd2cc2406366ca38fdea4e625f410f1ce69e8002418fa1e92f60bb8fd96` |
| `telem_gpmf_native.pyd` (`178ad2de`) | `sc_h_gpmf_native.pyd` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` |
| `telem_trackup_rotate.dll` (`8b2e9790`) | `sc_h_trackup_rotate.dll` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` |

| Obszar | Zmiana w kandydacie |
| --- | --- |
| AMD C++, CMake, metadane | `telem_amd_*` → `sc_h_amd_*`, `TELEM_*` → `SC_H_*`, `TelemAMD*` → `ScHAMD*`. Przemianowane źródło, szablon i wygenerowany nagłówek build-info. |
| AMD Python, IPC, logi | Nazwy wiązań ctypes, wykrywania możliwości i podglądu, trzy prefiksy potoków `telem_amf_*` / `telem_cpu_p010_*` oraz etykieta DLL zgodne z nowym nazewnictwem. |
| GPMF | `PyInit_sc_h_gpmf_native`, import `sc_h_gpmf_native`, normalne wejście modułu Pythona i nazwa wyniku skryptów budowania. |
| TrackUp | `tg_trackup_rotate_*` → `sc_h_trackup_rotate_*`, nowe nazwy źródeł wariantu scalar i AVX2 oraz zaktualizowane wiązanie mapy. |

## Kompilacja i ABI

- **AMD Native** MSVC 2022 Build Tools 17.14.39, MSVC 19.44.35228 x64, CMake 3.31.6, NMake Release, Windows SDK 10.0.26100.0, nagłówki repo AMF 1.5.2. Zbudowano wyłącznie target `sc_h_amd_native`. Zachowano ustawienia CMake, listę bibliotek i algorytmy renderowania, dekodowania i AMF.
- **GPMF** CPython 3.14.7 x64, pybind11 3.1.0, WinLibs UCRT GCC 16.2.0 r1. Zachowano `-O2 -DNDEBUG`, C11/C++17 i linkowanie statyczne bibliotek GCC, z zależnością od `python314.dll`. Manifest referencyjnego PYD dokumentuje GCC 16.2.0, choć opis skryptu wskazywał GCC 14.2.0. Próba z 14.2.0 dała różnicę w obliczonym kursie rzędu 5,7 × 10⁻⁹. Zgodność potwierdzono z kompilatorem wskazanym przez manifest referencyjny. Kod parsera zachowano.
- **TrackUp** MSVC x64, `/O2 /W3 /EHsc /MD`, osobny obiekt `/arch:AVX2` plus obiekt scalar, link `/DLL`. Wybór AVX2 przez CPUID i XGETBV zachowany.
- **AMD ABI** obie biblioteki zwracają ABI **9** i flagi **0x7**. Wszystkie **89** funkcji zachowało numery porządkowe. Sygnatury eksportów i konwencja wywołań C na x64 są identyczne po mapowaniu nazw. MSVC potwierdził identyczne rozmiary i offsety pięciu typów. `FrameTimings` 112 B, `Context` 11 592 B, `HUDRect` 16 B, `QPFeedbackDiag` 144 B, `CapsReport` 36 B. Sprawdzono także rozmiary i offsety reprezentacji ctypes HUDRect i QPFeedbackDiag.
- **TrackUp ABI** wszystkie trzy eksporty zachowały numery porządkowe. **GPMF ABI** `dumpbin` potwierdził jeden eksport `PyInit_sc_h_gpmf_native`. Import kandydatów sprawdzono w CPython 3.14. Porównanie PYD uruchamia obie wersje w oddzielnych procesach, ponieważ pybind11 rejestruje w obu modułach te same typy globalnie.
- **Konfiguracja środowiska** natywny odczyt Win32 AMD stosuje pierwszeństwo SC_H nad TELEM. Zweryfikowano unset, pustą wartość, `0`, `false`, wartość legacy i dziedziczenie w dziecku. Znaczenie poszczególnych flag pozostało takie jak dawniej. `sc_h_env.py` nadal synchronizuje starsze CRT. Win32 zachowuje wartość pustą po synchronizacji CRT. GPMF i TrackUp nie mają własnych odczytów tych zmiennych.

## Pięć niezaliczonych testów z P10.59C

Bazowy test trzech modułów odtworzył dokładnie te same pięć błędów, 10 PASS, kod 1. Trzy zmiany asercji zachowują sprawdzany kontrakt i odwołują się do aktualnego kodu.

| Test | Klasyfikacja i dowód |
| --- | --- |
| `test_gpu_hud_uses_complete_direct_nv12_compositor` | Nieaktualna asercja o komentarzu. Test sprawdza teraz faktyczne wywołanie kompozytora po VP, oba UAV Y/UV, źródło HUD i wykonanie shadera w wariancie bez fuzji oraz z fuzją. W porównaniu wideo DJI i GoPro obrazy i audio po dekodowaniu są identyczne ze wzorcem. |
| `test_d3d11va_range_conversion_is_explicit_and_isolated` | Historyczny wymóg dwóch przebiegów zastąpiła wcześniej wdrożona polityka. Wariant diagnostyczny nadal używa tego samego shadera i zachowuje opcję dwóch przebiegów. Ścieżka fused ma zero osobnych dispatchy normalizacji, a SDR EXACT_COMPUTE jest z nich jawnie wyłączony. Test sprawdza wybór liczby przebiegów, formuły, UAV, dispatch i warunek aktywacji. Wzorcowy i nowy AMD zwracają tę samą ścieżkę SDR i zachowują zakres sygnału. |
| `test_python_d3d11va_branch_does_not_start_rawvideo_pipe` | Nieaktualne wymaganie `pipe:1`. Potok Windows dla CPU otwiera się wyłącznie w gałęzi programowej. Asercja AST sprawdza, że D3D11VA pomija uruchomienie FFmpeg do dekodowania i połączenie z potokiem. Każdy hardware smoke odnotował 0 klatek rawvideo. |
| `test_native_live_mux_write_is_overlapped_bounded_and_checked` | **Rzeczywista usterka.** Zapis do potoku wideo używa synchronicznego `std::ofstream::write`. Odczyt stanu strumienia dopiero po zapisie nie wyznacza terminu wyjścia, jeśli odbiorca zatrzyma odczyt. Nadzór nad potomkiem umożliwia przerwanie całego procesu, ale nie realizuje ograniczonego czasu samego zapisu. Test nadal zgłasza błąd. |
| `test_profiling_gpu_queries_have_a_deadline` | **Rzeczywista usterka.** Diagnostyczny tor ma trzy aktywne pętle `GetData == S_FALSE` bez terminu zakończenia. Nowsze nieblokujące odczyty znaczników GPU nie zastępują tych pętli. Test nadal zgłasza błąd. |

Potwierdzono obecność dwóch usterek w źródłach bazowych. Normalne eksporty się zakończyły. Kontrolowany test zawieszenia GPU lub odbiorcy nie był potrzebny do ustalenia, że kod nie narzuca wymaganego limitu. Naprawa obu mechanizmów wymaga osobnego zakresu. Rozszerzony zestaw po migracji dał **167 PASS, 28 SKIP, 8 FAIL**, kod 1. Sześć pozostałych błędów powtórzono na bazie: dwa przypadki mocków kodeków NVIDIA, lifecycle wskaźnika ABOVE i trzy przypadki lifecycle AMD korzystające ze starego kontraktu bez przygotowanego HUD.

## Walidacja

### GPMF

- Równość wszystkich zwracanych pól wartości i znaczników czasu dla pełnego i lekkiego odczytu GPS9, IMU, EXP i ISO na nagraniach GoPro. Próba z GPS9 zawierała 522 prawidłowe próbki GPS, ponad 31 tys. próbek ACCL i GYRO oraz 4 678 próbek EXP i ISO.
- GPS5 zweryfikowano także na publicznej próbce GoPro HERO6. Pełny wynik zawierał 180 próbek GPS, 4 667 ACCL, 4 668 GYRO oraz po 689 próbek EXP i ISO. [Oficjalne próbki GoPro](https://github.com/gopro/gpmf-parser/blob/main/samples/SAMPLES.md)
- Kanoniczny zestaw trzech plików przechodzi normalne `build_timeline_from_paths` z nowym PYD i oddzielnym cache. Dla każdej części porównano pochodzenie i jakość kotwicy, czas, FPS i liczbę klatek. Wszystkie trzy kotwice GPS9 mają jakość `exact` i są identyczne. Dla każdej części porównano odczyt `metadata_only`. Pełne strumienie porównano na dodatkowych reprezentatywnych plikach.

### TrackUp

Obrót 44 kombinacji rozmiaru i kąta, w tym ujemnych, kątów prostych i wartości w pobliżu 0°/180°. Wynik bajtowy RGBA wraz z kanałem alfa był identyczny dla starej i nowej DLL oraz między wywołaniem scalar i dyspozycją do rzeczywistego AVX2 na tej maszynie.

### AMD Native i Generic D3D11

Wykorzystano wejścia harnessu GUI `--test-amd-export` oraz `tools/generic_d3d11_real_export.py`. Eksporty końcowe miały 120 klatek, 3840 × 2160, HEVC, 40 Mb/s zadane, aktywny HUD i podgląd GPU. W AMD sprawdzono rzeczywistą ścieżkę i hash DLL ze statystyk dziecka, `actual_backend=amd`, `actual_encoder=amd`, `fallback_reason=none` oraz `child_exitcode=0`. Sprawdzenie accessorów w rzeczywistych kontekstach obu DLL zwróciło `(2, 0)` dla HLG Preserve i `(0, 1)` dla SDR Full i Limited, co potwierdza EXACT_COMPUTE.

| Próba | Walidacja obrazu i sygnału |
| --- | --- |
| GoPro HLG Main10 | 10-bit Full, BT.2020 / HLG, obrót 180° w pikselach, brak tagu obrotu. Dekodowane audio i wideo identyczne po porównaniu `framehash`. QP 16–35, średnia 31,48 w obu wersjach. |
| DJI SDR Limited | 8-bit Limited BT.709, obrót 180° w pikselach, brak tagu obrotu. Dekodowane audio i wideo identyczne. QP 13–24, średnia 22,72 w obu wersjach. |
| Insta360 Ace Pro SDR Full | 8-bit Full BT.709, obrót 180° w pikselach. Widoczne EXP, ISO i Lean, FIT dostarcza mapę. Statystyki odnotowały 120 klatek mapy GPU, 120 klatek HUD GPU oraz podgląd `gpu_frame_tap`. Po uruchomieniu obu DLL z kopią tej samej testowej bazy kafelków obraz i audio po dekodowaniu były identyczne. Obie próby miały 0 brakujących kafelków w fazie renderowania i identyczny QP 13–27, średnia 24.04. |
| Generic D3D11, DJI SDR Limited | `generic_d3d11` / `hevc_amf`, bez rezygnacji z wybranego backendu. Użyto starej DLL `12b048fe…` obok nowych wiązań, z aktywnym tapem `generic_d3d11_gpu_tap`. Generic zachował obrót w metadanych. |

Weryfikacja `ffprobe` potwierdziła 120 pakietów wideo, monotoniczne DTS, unikalne PTS oraz PTS ≥ DTS. Pliki w całości zdekodował `ffmpeg -xerror` z obrazem i audio. W AMD audio i wideo wystartowały w 0,000 s, trwały odpowiednio 4,011 s i 4,004 s, a audio miało 188 pakietów. Generic zachował start 0,000 s, z 187 pakietami audio i różnicą czasu około 15 ms. Wykazano ścieżkę LIVE MUX w logach Generic i statystykach potoku AMD. W próbie Insta360 wszystkie 188 pakietów audio zachowało identyczne SHA-256 i PTS. Nie tworzono plików pośrednich audio. Ścieżki korzystające z NUT pozostały poza zakresem zmienionego kodu. Eksporty z tej macierzy sprawdzają ścieżki bezpośrednie i nie potwierdzają osobnego scenariusza NUT. Nie wykonywano benchmarku.

Pierwotna próba Insta360 na mniejszym woluminie została odrzucona przez kontrolę miejsca, a kolejna przez brak pamięci podczas odczytu metadanych. Ukończona próba korzystała z większego woluminu i kopii cache testowej sesji. Pierwsze wejście CLI Generic zakończyło się bez eksportu. Dedykowany harness GUI zakończył eksport z kodem 0. Wstępne porównania Insta360 miały różne stany cache map. Porównanie końcowe powtórzono na kopiach tej samej testowej bazy. Po zakończeniu sprawdzono brak pozostawionych procesów z tego zadania.

## Publikacja i ograniczenia

Status publikacji runtime to **BLOCKED**. Wymagany warunek pozytywnej walidacji nie został spełniony. Brak nowych linków w GitHub Releases, testu pobierania anonimowego i czystego provisioningu kandydatów. Produkcyjny manifest, piny, pakietowanie i gate publikacji pozostały na wersji bazowej. Zmiany nazw i wiązań są w lokalnym worktree, bez commitu i push na main. Historyczne wydania pozostają dostępne. Współdziałanie potwierdzono z nieprzebudowanym Generic D3D11, zachowano wspólne nagłówki AMF, a testy sprzętowe Intel/NVIDIA są poza wykonaną macierzą. Sprawdzenie pozostałych plików runtime oparto na dotychczasowych pinach manifestu. Testy provisioningu i izolacji wersji bazowej dały 20 PASS, kod 0.
