# SportCamHUD — P10.53, aktualizacja stanowiska RTX

**PASS** dla aktualizacji, provisioningu i wymaganych testów RTX. Data 2026-11-27.

## Stan wejściowy i aktualizacja

- Stanowisko RTX, `MALCERZPC`. Windows 11 Pro x64, build 26300, AMD Ryzen 9 5950X, 63,91 GiB RAM. NVIDIA GeForce RTX 5070 Ti, sterownik `610.88`, compute capability `12.0`.
- `malcerz/SportCamHUD`, `main`, `C:\_DEV\SportCamHUD-generic`. Fast-forward z `6bf9decabdc793470e930097492b49eb57ed2725` do `68ef4dccdd7f9930c16eeb75b260bc493d2b07ae`. Sprawdzono zgodność `HEAD` z `origin/main`. Zmiany w 15 plikach pochodzą z dwóch istniejących commitów `5d0ea4c` i `68ef4dc`.
- Przed fast-forwardem zapisano `C:\_DEV\backups\SportCamHUD-generic_P10_53_RTX_20261127.tar` (6 686 929 920 B). Archiwum obejmuje repozytorium z `.git`, stanem roboczym, plikami ignorowanymi, runtime i prywatnymi danymi, zewnętrzny `C:\_DEV\def_layout.json` oraz dane aplikacji z AppData. Zweryfikowano odczyt 31 537 wpisów i SHA-256 20 ważnych plików, w tym poprzedniej AMD DLL, ustawień, layoutów, presetów i pary MP4/FIT.
- Po testach wszystkie 16 sprawdzonych plików użytkownika zachowało SHA-256. `git status --porcelain=v1 -uall` przed i po zawiera te same 268 wpisów, w tym istniejącą modyfikację `def_layout.json`. Aktualizacja zachowała lokalne pliki w miejscu. Prace lokalne objęły `.venv`, AMD DLL oraz materiały walidacyjne w ignorowanym `scratch/p10_53_rtx`. Nie wykonywano edycji kodu produktu, aktualizacji globalnego PATH, nowych checkoutów, gałęzi ani operacji czyszczenia.

## Python i faktycznie ładowane biblioteki

`Start_SportCamHUD.cmd` używa `.venv\Scripts\python.exe`, Python `3.14.6 x64 (AMD64)`. Projektowe środowisko korzysta z pakietów zainstalowanej bazy CPython 3.14. `pip check` zwrócił kod 0, wszystkie 11 zależności z `pyproject.toml` spełnia wymagania, w tym `tzdata 2026.6` (IANA `2026f`).

`tools/provision_runtime.py --check --vendors common,generic,nvidia,amd,app` zakończył się `provision: OK`. Przed wymianą AMD DLL narzędzie na starej rewizji potwierdziło starszy pin `bbca75fb…`. Pobrano paczkę z wydania `amd-native-1cfa47f0e26f`, sprawdzono rozmiar i SHA-256 z docelowego manifestu, po czym atomowo wymieniono tylko `telem_amd_native.dll`. Inwentaryzacja Windows potwierdziła ścieżki i SHA-256 zmapowanych modułów procesu GUI, podglądu i eksportów. Wspólne FFmpeg DLL procesu Generic pochodziły z `runtime/generic/bin` (wariant `modern`).

| Faktycznie załadowany moduł | Ścieżka względem projektu | SHA-256 |
|---|---|---|
| GPMF Native, CPython 3.14 | `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1` |
| AMD Native, wykrywanie dostępności w GUI | `runtime/amd/bin/telem_amd_native.dll` | `87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd` |
| NVIDIA Native Modern | `runtime/nvidia/bin/telem_nvenc_native.dll` | `e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3` |
| Generic D3D11 | `runtime/generic/bin/telem_d3d11_generic.dll` | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` |
| libmpv | `libmpv-2.dll` | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` |

## Walidacja RTX

Kanoniczny `tools/generic_d3d11_supervise.py` z `tools/generic_d3d11_real_export.py`, `GX020079.mp4` z `BENCHMARKS.md`, klatki źródłowe 0–119. Celowo `--fit=` i `auto_activity_source=none`, aby zweryfikować sam GPMF. Rozdzielczość źródłowa, 40 Mb/s, profil Generic Balanced, NVIDIA Native AV1 P5, obrót auto, podgląd włączony. Użyto oddzielnych AppData i TEMP oraz kopii layoutu z `zero_offset=12.0°` i `calibration=0.0°`.

Sprawdzono brak `Video/GX020079.layout.json` przed i po próbach. Kod aplikacji daje temu plikowi pierwszeństwo. Izolowany preset wskazywał na własną kopię, by przeładowanie domyślnego layoutu przez harness nie kasowało kalibracji. Logi obu eksportów wskazują wybrany preset i taki sam SHA-256 efektywnego layoutu `3ffb76e4fc290085839bf5b172879573970ab881b87576fa9a219f437599ad4f`. Surowy plik testowy miał SHA-256 `d7359099b7be8b3d04bedd5991be70d60d11570917d15541d897879cdace4c26`.

| Eksport | Faktyczny backend i kodek | Klatki / pakiety wideo / zdekodowane | Audio AAC LIVE MUX | Wynik i czas |
|---|---|---:|---|---|
| Generic HEVC | `generic_d3d11 / hevc_nvenc` na RTX 5070 Ti, HEVC Main 10 | 120 / 120 / 120 | 187 pakietów, 3,989333 s | PASS, RC 0, eksport GUI 6,67 s, nadzór 13,8 s |
| NVIDIA Native AV1 | `nv / native_d3d11` na RTX 5070 Ti, AV1 Main, P5 | 120 / 120 / 120 | 188 pakietów, 4,010667 s | PASS, RC 0, eksport GUI 3,60 s, nadzór 12,8 s |

- **Orientacja i HLG.** W obu plikach 3840×2160, 30000/1001, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020`, rotacja `−180°` i 4,004000 s wideo. Obraz w zdekodowanych klatkach i podglądach ustawiony prawidłowo.
- **LIVE MUX i pełne dekodowanie.** Oba backendy zgłosiły `audio=copy`. Każdy wyjściowy pakiet AAC zachował SHA-256, PTS i długość odpowiadającego pakietu źródłowego. Audio startuje od zera. Różnica końca audio względem wideo wynosi −14,667 ms w Generic i +6,667 ms w Native. `ffmpeg -xerror` z mapowaniem obrazu i audio do `null` dał RC 0 i `progress=end`, zliczając 120 klatek w każdym pliku. Logi potwierdzają odczyt audio z oryginalnego MP4 w trakcie muxowania. Nie powstały pośrednie pliki audio.
- **Czas zimowy.** Windows `Central European Standard Time` rozwiązano jako `Europe/Warsaw`. Dla `2026-11-01 05:00 UTC` aplikacja zwraca `06:00 CET`. Rzeczywisty rozdział zimowy `GX020414.mp4` ma kotwicę `13:21:31.467 UTC` i czas lokalny `14:21:31.467 CET`. Sprawdzono też poprzedni rozdział `GX010414.mp4`.
- **Synchronizacja GPMF.** Eksporty raportują `parser=NATIVE` z `PYTHON_FALLBACK_CHANNELS=-` i `FALLBACK_REASON=none`. Dla `GX020079.mp4` kotwica `2026-08-05 04:55:50.740 UTC`, metoda `gps9_stmp_v2`, `session_offset_s=1665.718912`, `stmp_realtime=True`. Testy porównują kotwice parserów Python i Native oraz ciągłość rozdziałów. Cztery ukierunkowane zestawy pytest (DST, rozdziały GPMF, Lean i wybór źródła) dały **77 PASS**.
- **HUD przy samym GPMF.** Na zdekodowanej klatce 45 oba eksporty pokazały `16,0 km/h`, wysokość około `39 m` i aktywną podziałkę dystansu `0,0–0,2 km`. Marker dystansu przesunął się pomiędzy klatkami 45 i 110. Wizualna inspekcja tarczy kompasu pokazała czerwoną wskazówkę z `W` przy wskazówce, `N` po prawej, `S` po lewej oraz `262°` w klatce 45 i `261°` w klatce 110 w obu ścieżkach. Na klatkach widać też obraz mapy i znacznik.
- **Lean Generic / Native.** Oba backendy pokazały `−7,6°` w klatce 45 i `−11,2°` w klatce 110 z tym samym `zero_offset=12°`. Potwierdzono zgodny kierunek i kąt piktogramu roweru. Test jednostkowy weryfikuje `roll + calibration − zero_offset` dla Pillow i stanu wysyłanego shaderowi NVIDIA.
- **Podgląd.** Sprawdzono wizualnie oba zapisane podglądy GPU 960×540. Generic dostarczył 8 klatek podglądu, kontrola GUI odnotowała obraz 1112×626 i otwarcie/zamknięcie pełnego ekranu. Native zgłosił 3/3 wyświetlenia. Zrzut GUI eksportu Native został wyzwolony wcześniej, gdy widżet miał jeszcze 0×0 i postęp 0/120. Pełny ekran eksportu Native pozostaje `NOT PROVEN`. Kanoniczny `--test-first-preview` przez zwykły launcher pokazał widoczny obraz MPV z HUD po 3,46 s. Przejrzałem faktyczny zrzut widocznego podglądu.
- **Zamykanie.** Oba końcowe eksporty, zwykły start GUI z `WM_CLOSE` i `--test-first-preview` zwróciły kod 0. Logi wskazują `worker_alive=0` i zakończony `closeEvent`. Katalogi TEMP po próbach puste. Nadzór procesów i kontrola po wykonaniu wykazały 0 osieroconych procesów. Limit zewnętrzny 250 s na eksport, limit renderowania 120 s, 100 s na każde polecenie walidacji danych wyjściowych oraz 140 s na kontrolę podglądu projektu.

## Obserwacje i zakres

- Pierwsze uruchomienie Generic z pustym cache mapy zakończyło się przed eksportem (RC 1, brak MP4). Przygotowanie Esri zgłosiło 50 z 74 kafelków niedostępnych oraz komunikat o atrybucji. W logu zamykania nieudanej próby pojawił się wyjątek odwołania Qt do usuniętego widżetu. Kolejna próba użyła tego samego layoutu i cache uzupełnionego przez eksport Native. Generic przeszedł, podobnie jak późniejszy podgląd projektu. Nie ustalono, czy pierwsza awaria stanowi regresję względem poprzedniego SHA.
- GUI Native zapisuje `frames_rendered=1131` i 390,1 FPS w statystyce aplikacji mimo limitu 120. Plik, tablica stanów i statystyki DLL potwierdzają 120. Za wynik Native przyjęto licznik DLL i końcowy MP4. Ścieżka Generic raportowała 32,0 FPS renderu i 60,7 FPS aktywnego potoku, DLL Native 77,9 FPS. Te metryki dotyczą różnych etapów. Eksporty były próbami akceptacyjnymi, bez pełnych benchmarków i pełnego pytest.
- Backend AMD był sprawdzony na poziomie manifestu i załadowania biblioteki z jej własnego folderu podczas wykrywania możliwości GUI. **NOT TESTED** dla renderowania AMD Native, Surface / Intel QSV i Quadro P400 / Pascal. Oba eksporty RTX zakończyły się bez fallbacku CPU.

## Katalogi poza aktywnym checkoutem

Rozmiary to suma długości plików. Każdy katalog pozostawiono na dysku.

| Katalog | Rozmiar | Rola |
|---|---:|---|
| `C:\_DEV\SportCamHUD-packages` | 8 656 364 306 B (8,06 GiB) | Historyczne paczki i staging, poza aktywnym checkoutem. |
| `C:\_DEV\SportCamHUD-raporty` | 379 381 997 B (361,8 MiB) | Lokalny checkout `reports`. Raport RTX zapisano na udziale Z. |
| `C:\Users\adram\OneDrive\Dokumenty\ChatGPT\SportCamHUD` | 372 073 916 B (354,8 MiB) | Dawny checkout, gałąź `fix/nvidia-native-av1-presets`. |

`C:\_DEV\backups` zawiera kopie zapasowe, w tym archiwum tej aktualizacji. Powyższa lista dotyczy katalogów poza bieżącą pracą. Zawartość historyczna może wymagać zachowania.

Dowody lokalne w `C:\_DEV\SportCamHUD-generic\scratch\p10_53_rtx`, w tym `visual_frame_45.jpg`, `visual_frame_110.jpg`, `project_preview/0_visible_preview.png`, `media_audit.json` i audyty procesów.

**Podsumowanie PASS.** `main` jest na wymaganym SHA, wersje runtime zweryfikowano w procesach, a oba kompletne eksporty RTX spełniają kryteria obrazu, audio i HUD.

**ntfy** — wysłano na MalcerzPOP, zdarzenie aMLpl7MyZlZw.

