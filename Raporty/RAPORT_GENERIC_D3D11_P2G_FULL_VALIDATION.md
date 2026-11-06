# RAPORT — Generic D3D11 P2.G: pełny eksport 4K, stabilność i obsługa błędów

**Status: CZĘŚCIOWO** — pełny eksport 4K: **PASS** (po naprawie utraty ostatniej klatki). Obsługa awarii workera: **PASS** (naprawa harnessu). GUI/podgląd: **NOT VERIFIED**. Rotacja 0°: **NOT TESTED** (brak materiału). Intel/NVIDIA: **BLOCKED** (audyt statyczny, sprzęt niedostępny).

Odpowiedź na pytanie główne: **TAK** — Generic D3D11 wyeksportował cały film GX010405.MP4 (39 769 klatek, 1326.96 s) dwukrotnie, z poprawnym HUD, audio, metadanymi i finalizacją. Pierwszy eksport miał jednak **39 768 klatek (brak ostatniej)** — przyczyna znaleziona i naprawiona (poniżej); drugi eksport ma komplet klatek.

## Git
Gałąź `feature/generic-d3d11-p2f-workers` (baza P2.F `83fea87`), zmiany P2.G w osobnym commicie. Nic niewypchnięte ani niescalone. `C:\_DEV\SportCamHUD` nietknięty.
Zmienione pliki: `src/ffmpeg/generic_d3d11_exporter.py`, `tools/generic_d3d11_real_export.py`, `tools/generic_d3d11_kill_worker.py`, `tests/test_generic_d3d11_selection.py`, ten raport, `Raporty/GENERIC_D3D11_P2G/`.

## Materiał (MEASURED, ffprobe)
GX010405.MP4: 3840x2160, HEVC Main10 yuv420p10le, BT.2020/HLG, 30000/1001, `nb_frames=39769` (= 39769 pakietów), wideo 1326.958967 s, audio AAC 1326.933333 s, rotacja -180.
Przed startem: D: 30.3 GB wolne (MP4 ok. 6.7 GB), RAM wolny 12.5 GB.
Konfiguracja: Generic D3D11, `amf_native`, DIAGNOSTIC=1, domyślna polityka workerów (4), Track-Up AVX2 domyślnie, O1 on, O2 off, VBR 40/50.

## Pełny eksport — wyniki (MEASURED)
| | eksport 1 (przed poprawką) | eksport 2 (po poprawce) |
|---|---|---|
| exit code | 0 | 0 |
| czas całkowity (harness) | 1138.3 s | 1168.8 s |
| steady_fps_dll | 35.49 | 34.54 |
| klatek w MP4 | **39768** | **39769** |
| maks. pamięć drzewa (private) | 5874 MB | 6983 MB |
| maks. pamięć workerów | 3747 MB | 3735 MB |
| VRAM szczyt | 929 MB | 911 MB |
| min. wolny RAM | 10222 MB | 10030 MB |
| paging avg [str/s] | 1942 | 2252 |
| VCN avg / GPU 3D avg | 84.6 / 76.5 % | 83.4 / 75.6 % |
| producer gap p95 | 0.95 ms | 1.01 ms |

Paging: to liczniki „pages/s” (czytanie plików mapowanych, m.in. wideo i kafelków mapy); strony nie były zapisywane do pliku wymiany w żadnym przebiegu P2.F, w P2.G nie zbierano osobno wyjścia stron.

FPS w przedziałach 3000 klatek (`fps_bins_3000.json`):
- eksport 1: 35.6, 35.3, 34.4, 35.7, 35.6, 35.2, 35.2, 35.7, 35.7, 35.6, 36.1, 36.0, 35.7, 37.0
- eksport 2: 35.7, 34.8, 34.0, 35.3, 35.3, 34.5, 35.2, 34.8, 33.9, 34.4, 32.6, 35.4, 35.2, 35.7

Brak trendu spadkowego w eksporcie 1 (po klatce 619, gdy startuje obrót Track-Up, bez załamania). W eksporcie 2 średnio ok. 3% niżej, z przedziałem 32.6 fps w klatkach 30000–33000. **Przyczyny różnicy nie ustalono** (VCN i GPU 3D wyglądają podobnie; możliwa zmienność DPM/termiczna lub tło systemu — hipoteza, niezmierzona).

Pamięć w czasie (próbki co ok. 5 s, `supervise.json`): workery ok. 880 MB po rozruchu, plateau ok. 910–930 MB po ok. 300 s (zapełnienie cache tekstów, zgodnie z P2.D); drzewo RSS 3.77–4.04 GB bez trendu wzrostowego przez 1100 s; zajęta pamięć systemu 17.2–18.2 GB, stabilna. Brak wycieku wnioskuję z plateau prywatnej pamięci workerów i stabilnej pamięci systemu, nie z samego RSS.
Zegary VCN/GFX per próbka: nie zbierano w tym przebiegu; rozróżnienie zawartości filmu od throttlingu — **NOT PROVEN**.

## Walidacja MP4 (MEASURED)
- Wideo: HEVC Main 10, yuv420p10le, bt2020nc / bt2020 / arib-std-b67, range pc, rotacja -180, średni bitrate 40.0 Mb/s (VBR), QP 12–39 (śr. 29.6), 663 klatki kluczowe.
- PTS/DTS (eksport 1): 39768 pakietów, PTS=DTS, ściśle rosnące, stała delta 1001. Audio: 62200 pakietów, delta 1024, start 0.
- Pełne dekodowanie sprzętowe całego MP4 (`-hwaccel d3d11va … -f null`): rc=0, zero błędów (eksport 1).
- Odczyt klatek (początek, ok. 20 s, ok. 600 s, 1326 s, koniec): obejrzano klatki ok. 20.5 s i końca — HUD, mapa Track-Up, wskaźniki i orientacja prawidłowe, ostatnia klatka z HUD (8.2 km, czas 22:08). Pozostałe zapisane w `Raporty/GENERIC_D3D11_P2G/frames/`, nie oceniano ich osobno.
- Audio live mux: MD5 pakietów audio (`-map 0:a:0 -c copy -f md5`) identyczne z oryginałem (`78f8196c…`) w obu eksportach; czas 1326.933 s = źródło; bez ekstrakcji i cache audio.
- Finalizacja: moov obecny, po zakończeniu brak ffmpeg i procesów-sierot, `render_worker_alive_at_end=false`.
- Pierwsze 39768 pakietów wideo eksportu 2 mają MD5 `9ebd0063…`, identyczny z całym wideo eksportu 1 (strumień deterministyczny). Bitowa zgodność z P2.F nie jest deklarowana (P2.F nie eksportował całego filmu).
- Golden HUD na końcu filmu (RGBA Pillow vs natywny obrót): **NOT TESTED** — próba przez `TELEM_GENERIC_HUD_START_FRAME=39700` jest nieprawidłowa (diagnostyka dała 0 klatek, patrz błąd 2). Zgodność natywnego obrotu: P2.E (28 klatek RGBA, ponad 3500 kątów, identyczne).

## Błąd 1 — utrata ostatniej klatki (NAPRAWIONY)
Przyczyna (MEASURED, odtworzona na strumieniu skopiowanym do scratch): polecenie live mux ma `-shortest`; audio GoPro (1326.933 s) kończy się wewnątrz ostatniej klatki wideo (pts 1326.9256, koniec 1326.959), więc FFmpeg odrzuca tę klatkę. Występuje tylko przy eksporcie całego filmu (w krótszych audio jest dłuższe od wideo).
Naprawa (`generic_d3d11_exporter.py`): `-shortest` pozostaje (przycina audio przy anulowaniu), a gdy audio jest krótsze od wideo, skracany jest wyłącznie czas trwania ostatniej klatki w `setts` tak, by kończyła się z audio. Wynik: 39769/39769 klatek, audio bez zmian, wideo identyczne. Dodano test jednostkowy.

## Błąd 2 — „zawieszenie” harnessu po błędzie renderu (NAPRAWIONY w harnessie)
Przepływ błędu: worker → pula → render → adapter Generic → kontroler (`sig_error`) działał poprawnie, błąd jest zgłaszany. Zawieszał się `MainWindow._on_error`, który wywołuje **modalne** `QMessageBox.critical`; w nienadzorowanym harnessie okno czeka wiecznie, więc pętla harnessu nigdy nie zobaczyła błędu (potwierdzone: przebieg zawieszony ponad 15 min przy zakończonym wątku renderu). Dla użytkownika GUI zachowanie jest poprawne (widzi komunikat z lokalizacją pliku i stanem `partial_invalid`).
Naprawa: harness zapisuje i pomija okna `critical/warning` (pole `gui_error_dialogs`); kod aplikacji bez zmian. Narzędzie `generic_d3d11_kill_worker.py` nie przerywa już sterownika samo.

## Awaria workera (MEASURED)
Zabicie jednego workera HUD w klatce 150 (900 kl.): renderer zakończył się po 9.8 s, harness exit code 1, komunikat „Proces renderujący zakończył się nieoczekiwanie… Stan częściowego MP4: partial_invalid”, brak pozostawionych procesów i ffmpeg.
Plik wynikowy: niepoprawny, niezakończony MP4 (28 MB, brak moov) **pozostawiony** i opisany w komunikacie; aplikacja nie usuwa plików automatycznie. Osobna polityka sprzątania/oznaczania pliku bieżącego zadania: **NOT IMPLEMENTED** (rekomendacja niżej).

## Pozostałe testy (harness, MEASURED)
| test | wynik |
|---|---|
| cancel w klatce 150 (600 kl.) | PASS: worker zakończony po 0.3 s, poprawny częściowy MP4 (153 kl., Main 10) |
| restart po anulowaniu (150 kl.) | PASS: exit 0, MP4 zapisany |
| 1080p domyślny | PASS 67.1 fps, 300 kl. |
| CPU fallback (`FORCE_CPU=1`) | PASS: CPU x265, 60 kl. Main10 |
| brak AMF (`TELEM_GENERIC_AMF_DLL` nieistniejący) | PASS: fallback CPU x265, 60 kl. Main10 |
| AMD Native (kontrola) | PASS 37.67 fps (GUI), 300 kl. |
| BufferError | 0 |
| testy jednostkowe | 23 passed |

NOT TESTED osobno: błąd procesu FFmpeg jako kontrolowany scenariusz (wystąpił przypadkiem w nieprawidłowym przebiegu diagnostycznym: mux bez danych → błąd), ponowny eksport po błędzie w tym samym procesie, brak miejsca na dysku (brak kontrolowanego środowiska). Błędne wejście (`generic_d3d11_invalid_input.py`) nie powtarzane — wyniki P2.C aktualne, DLL niezmieniona.
Nieprawidłowy przebieg `par_end_off` (HUD_START_FRAME=39700) zakończył się błędem muxera i zawiesił stary harness — wyłącznie diagnostyka.

## GUI i podgląd
**NOT VERIFIED.** Harness tworzy prawdziwe `MainWindow`/`AppController` i uruchamia eksport ścieżką GUI (postęp, `sig_render_finished`, komunikaty błędów — sprawdzone programowo), ale nie wykonano zrzutu okna z widocznym podglądem.
Ręczny test: uruchomić aplikację, wczytać GX010405.MP4 i 2026-10-28_06-42-44.fit, sprawdzić pierwszą klatkę podglądu (mapa, wskaźniki, orientacja zgodna z eksportem), wybrać „generic” (wymaga `TELEM_GENERIC_D3D11_DIAGNOSTIC=1`), uruchomić eksport i potwierdzić pasek postępu oraz końcowy status.

## Rotacja 0° / 180°
Dostępne materiały (GoPro GX010405, DJI Action 6/2) mają tag -180; brak realnego materiału 0° → pełna walidacja **NOT TESTED**. Test jednostkowy (MEASURED): bramka rotacji akceptuje 0 i 180, odrzuca 90/270 i konfliktową rotację użytkownika (fallback CPU, bez cichej zmiany obrazu). Tagu rotacji w plikach nie podmieniano.

## Audyt zgodności Intel/NVIDIA (statyczny; sprzęt niedostępny: BLOCKED)
Komputer testowy ma tylko AMD Radeon (Vega gfx90c). DLL Generic obsługuje (kod): `amf_native` (zmierzony), oraz przez libavcodec na tym samym urządzeniu D3D11 `hevc_amf`, `hevc_nvenc`, `hevc_qsv` (pula powierzchni D3D11), `hevc_mf` (opt-in). Wybór enkodera wg producenta adaptera; adapter dekodera = adapter enkodera (jedno urządzenie D3D11). Natywnych implementacji NVENC/QSV w Generic brak. Szczegółowa macierz: zadanie P3.A. Testy sprzętowe Intel UHD 730 i Quadro P400: **BLOCKED**.

## Podsumowanie
| kryterium | wynik |
|---|---|
| pełny eksport 39769 kl., exit 0 | PASS (po naprawie) |
| klatki, PTS/DTS, długość | PASS |
| Main10 HLG BT.2020, VBR, QP | PASS |
| pełne dekodowanie sprzętowe MP4 | PASS |
| audio live mux (MD5 = oryginał) | PASS |
| finalizacja, brak sierot | PASS |
| awaria workera | PASS |
| cancel/restart | PASS |
| GUI/podgląd | NOT VERIFIED |
| rotacja 0° (realny materiał) | NOT TESTED |
| Golden HUD koniec filmu | NOT TESTED |
| Intel/NVIDIA sprzęt | BLOCKED |

## Rekomendacje
1. Polityka plików po nieudanym eksporcie: znacznik zadania obok MP4 i oferowanie usunięcia wyłącznie pliku utworzonego przez bieżące zadanie (osobna decyzja).
2. Wyjaśnić 3% różnicę między dwoma pełnymi eksportami (zbierać zegary VCN/GFX na próbkę).
3. Test GUI z podglądem na interaktywnej sesji; materiał z rotacją 0°.
