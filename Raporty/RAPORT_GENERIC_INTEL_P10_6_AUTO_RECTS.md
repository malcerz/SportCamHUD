# P10.6 — Intel AUTO RECTS

**Status: PASS na kopii Intel portable; integracja w głównym repozytorium AMD pozostaje do wykonania.** Jeden eksport zakończył się poprawnie i potwierdził automatyczny wybór RECTS oraz zgodność obrazu z P10.5. Wynik wydajności pojedynczego przebiegu był gorszy od obu referencji P10.5; nie dowodzi to regresji ani przyspieszenia w innych warunkach.

## Zakres i patch

Zmieniono wyłącznie `src/ffmpeg/generic_d3d11_exporter.py` w `C:\_DEV\SportCamHUD`. AUTO dopuszcza teraz parę Intel vendor `0x8086` / `hevc_qsv` oprócz istniejącej AMD `0x1002` / `amf_native`. Wymaga Generic, CPU Pillow, pełnego obszaru HUD oraz zwalidowanych obwiedni. Wybór rzeczywistego enkodera następuje w dotychczasowym probe; samo wykrycie kandydata w tle nie gwarantuje wyboru QSV. NVIDIA, inne enkodery i CPU pozostają przy FULL_CANVAS; wymuszenia 0 i 1 zachowano. Przy braku cache i w czasie walidacji eksport nie czeka, używa FULL_CANVAS. Wstępna walidacja Intel odbywa się w istniejącym wątku; zachowano dotychczasowy klucz i zasady sprawdzania zakresów cache, w tym dopuszczanie wcześniej zwalidowanych zakresów pokrywających nowe dane.

Patch z porównania z kopią oryginału sprzed zmian: `C:\_DEV\SportCamHUD\Raporty\P10_6_INTEL_AUTO_RECTS.patch`. Oryginał: `C:\_DEV\P10_6_Intel_Auto_20261120\generic_d3d11_exporter.original.py`, SHA-256 `d1004278d2f5d52a47330ea91a9b42eda24b5e8690e58d90ab344987b2646136`. Nie zmieniano DLL, FFmpeg, QSV, VBR ani LIVE MUX. Patch wymaga sprawdzenia i integracji w repozytorium AMD; nie został tam zastosowany, a zgodność z jego aktualnym stanem nie jest potwierdzona.

## Testy bez eksportu

Osiem testów polityki PASS: Intel QSV z cache, cache zimny, brak poprawnych obwiedni, AMD, NVIDIA, CPU i niezgodne enkodery, wymuszenia 0/1; klucze zmieniają się przy zmianie layoutu/wskaźnika, wymiarów, rotacji, rzeczywistego fontu oraz zakresów telemetrii i auto. Testy polityki używały izolowanych atrap cache i planu; same w sobie nie są pomiarem GPU. Osobno test rzeczywistego mechanizmu wątku z celowo wstrzymanym walidatorem: pierwsze wywołanie 1,796 ms, ponowne przy pracy w toku 0,220 ms, wątek zakończony. Logi `C:\_DEV\P10_6_Intel_Auto_20261120\policy.log` i `async.log`. Walidacja aktywnych wykresów i 1000-klatkowe audyty RGBA pozostają udokumentowane w P10.5/P10.4; nie powtarzano ich.

## Rzeczywisty eksport AUTO

Surface i7-1265U, Intel Iris Xe, sterownik 32.0.101.7085. Rzeczywista kolejka aplikacji, harness P10.5 poza aplikacją, `GX010418.MP4`, pierwsze 1000 klatek, GPMF bez FIT, domyślny layout SHA-256 `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`, ten sam co P10.5. `TELEM_MAX_FRAMES=1000`, `max_frames=1000`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`; `TELEM_GENERIC_HUD_RECTS` i `TELEM_GENERIC_GPU_HUD` nie ustawiono. Przed uruchomieniem wykonano rzeczywiste instrukcje limitu z AST produkcyjnego `stream_overlay_to_ffmpeg`, a wrapper przed inicjalizacją DLL potwierdził 1000. Jeden eksport, bez innych benchmarków.

Podczas przygotowania projektu walidacja zakończyła się sukcesem, 870,13 ms, 9 prostokątów. Po starcie logi: `selected=RECTS reason=auto_intel_hevc_qsv_pillow_validated env=auto vendor=0x8086 encoder=hevc_qsv cached=True`, `mode=RECTS`, 9 rects, 26,37% powierzchni; faktyczny adapter Intel Iris Xe, backend generic_d3d11, hevc_qsv, renderer CPU_PILLOW_RGBA, BALANCED TU4, bez fallbacku. Walidowany cache odnaleziono w 0,41 ms. DLL zdekodowała i zakodowała 1000/1000, zapisała 1000 pakietów, `finish_rc=0`, kolejka `done`, bez błędów. Upload typowo 8 749 056 B/klatkę, łącznie 8 773 484 544 B, czas wywołań uploadu 2705,90 ms; pierwsza klatka obejmuje pełną powierzchnię.

| Miara | P10.6 AUTO RECTS | P10.5 FULL | P10.5 wymuszone RECTS |
|---|---:|---:|---:|
| Start kolejki do pierwszego ukończonego kroku oznaczonego jako encoded | 5,261 s | 4,601 s | 4,822 s |
| Start do QUEUE DRAINED | 46,137 s | 36,148 s | 34,673 s |
| Steady (999 odstępów kroków) | 24,85 FPS | 32,11 | 33,91 |
| 1000 / czas do QUEUE DRAINED | 21,68 FPS | 27,66 | 28,84 |

Pierwsza pozycja używa tego samego zegara epoch oraz zdarzenia zakończenia pierwszego `tg_pipeline_step` co P10.5, nie jest niezależnym znacznikiem pierwszego pakietu bitstream. Brak kontroli identycznych warunków termicznych i obciążenia; porównanie pojedynczych przebiegów nie ustala przyczyn różnic. Raport monitorowania SoC 15,97 W średnio / 34,68 W maksimum; nie mierzono osobnego wykorzystania GPU w procentach. Podgląd GPU tap 960x540 co 15 klatek: 67/67 przechwyconych, bez błędów i dropów; GUI miało 161 niepustych spośród 182 próbek podczas pracy.

## Plik i poprawność

FFprobe `-count_frames`: 1000 klatek HEVC Main 10 `yuv420p10le`, 3840x2160, BT.2020 / BT.2020nc / HLG `arib-std-b67`; 41,293 Mbps przy przyjętym VBR target/max 40/50 Mbps. AAC LC stereo 48 kHz przez LIVE MUX; czas wideo 33,366667 s, audio 33,365333 s, różnica końców 1,334 ms; początek obu PTS 0. Rotacja display matrix −180°, jak w P10.5. Wszystkie 1000 pakietów wideo i 1564 audio mają PTS/DTS, oba ciągi ściśle rosną. Pełne dekodowanie wideo do framemd5 i audio do null przez FFmpeg `-xerror`: exit 0, brak błędów. Bitstream HEVC SHA-256 `d7b55987b5ff3a760db85d7afbe40ec41370894e6330333b86b284fa0631bdcc`, identyczny z P10.5 RECTS; 1000/1000 framemd5 identyczne (plik SHA-256 `f4cbdfa1593372a44c10d98580979670ca9e0f9b7ed207bab94af62082f0098e`). Wynik potwierdza końcowy obraz w tym scenariuszu, nie wszystkie możliwe układy.

Artefakty i logi: `C:\_DEV\P10_6_Intel_Auto_20261120\auto\`; mogą zawierać dane lokalizacyjne. Proces harnessu i walidatory zakończone kodem 0; log aplikacji potwierdza `registry empty` i `shutdown complete`, po walidacji nie działał żaden ffmpeg ani ffprobe. Potwierdzenie ntfy zapisane obok raportu.
