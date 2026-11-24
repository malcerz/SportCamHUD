# SportCamHUD-generic — FFmpeg NVENC 13.0 i pakiet RC2

**2026-11-19 · RTX 5070 Ti · PASS · RC2 gotowy do testów.**

- Pakiet `C:\_DEV\SportCamHUD-packages\SportCamHUD_Generic_GPU_HUD_RC2.zip`, 257 016 647 B.
- SHA-256 `52350c24b86a76976a6b1cc335d566f8bd9c794ac1da73c1c7c265c0a4dff908`. Obok ZIP zapisano plik `.sha256`.
- Niezależne rozpakowanie potwierdziło CRC, kompletność manifestu i SHA-256 wszystkich 635 objętych nim plików. ZIP zawiera 636 pozycji wraz z manifestem. Końcowa kopia ma identyczny rozmiar i SHA-256.

## Transfer i runtime

Transfer `SportCamHUD_FFmpeg_9.0.1_NVENC13_TEST.zip` ma SHA-256 `9107fc8f2267c4a923db098d5e0cd102b20bc84b8ef31550802524edf9b7ad57`. CRC, listy plików, 40 sum i rozmiary są zgodne. Pięć podstawowych bibliotek odpowiada także hashom z poprzedniego raportu. Transfer dokumentuje FFmpeg `n9.0.1` (`bf1b838f2ab88b4f8fd83443325c782ea0e0f7fa`) i `nv-codec-headers n13.0.19.1` (`88fee5c37318c991a8762d423530f91681e32e3a`, API 13.0).

W izolowanym `runtime/generic/bin` umieszczono siedem DLL i dwa narzędzia CLI z jednej kompilacji. Produkcyjny loader w izolowanej kopii potwierdził `Generic ABI 2`, `tg_verify_libav_abi=0` i `ABI_OK` dla avcodec 63.1.101, avformat 63.1.101 i avutil 61.1.101. Wszystkie siedem bibliotek załadowano z izolowanego katalogu. Przed eksportem i po rozpakowaniu sprawdzono architekturę x64 i zależności PE przez `llvm-readobj`, 16 eksportów HUD oraz dostępność wymaganych kodeków, filtrów, muxerów, demuxerów, protokołów i BSF. Obie wersje CLI uruchomiły się poprawnie. Nowe biblioteki Generic realizują dekodowanie i kodowanie w procesie aplikacji. LIVE MUX korzysta z istniejącego Common FFmpeg jako procesu strumieniowego.

Użyto gotowej DLL `build/generic_gpu_hud_merge_20261118_v2/telem_d3d11_generic.dll`, SHA-256 `11c0d2f8a4c3e2c934fa5a81ccefbc6991c74a77bcff1cbada48eba42f5c3b92`. Potwierdzono 12/12 wpisów `sources` i 92/92 wpisów `inputs`. Historyczny manifest FFmpeg dołączono do metadanych kompilacji. Manifest dystrybucyjny wskazuje faktycznie dostarczone DLL i CLI. Integracja wykorzystuje istniejące binaria.

## Cztery probe NVENC

RTX 5070 Ti, DXGI 0, sterownik 610.88 (32.0.16.1088). Trzy wpisy DXGI reprezentują jeden adapter fizyczny. Każda próba `hevc_nvenc` przy 40 Mb/s zakończyła się kodem 0, przyjęła osiem powierzchni D3D11 i zwróciła osiem pakietów. SPS potwierdził profil i głębię obu składowych.

| Rozdzielczość | Profil | SPS profile_idc | Głębia | Wynik |
|---|---|---:|---:|---|
| 1920×1080 | Main | 1 | 8 | PASS |
| 1920×1080 | Main10 | 2 | 10 | PASS |
| 3840×2160 | Main | 1 | 8 | PASS |
| 3840×2160 | Main10 | 2 | 10 | PASS |

## Jeden eksport potwierdzający

Kanoniczny harness użył `-Vendor NVIDIA -AdapterIndex 0 -Encoder hevc_nvenc -HudRenderer Direct2D -MaxFrames 120 -NoDebugDump`. Materiał stanowiła sprawdzona wcześniej para RTX opisana w raporcie końcowego parytetu oraz izolowana kopia sprawdzonego layoutu. Para jest zastępcza względem `BENCHMARKS.md`.

| Kryterium | Wynik |
|---|---|
| Routing | Generic D3D11 na RTX 5070 Ti, `hevc_nvenc`, GPU, `fallback_reason=none`, wyłączony fallback CPU/MF |
| HUD | Direct2D `GPU_D2D1`, 20/20 aktywnych wskaźników, 0 workerów Pillow |
| Wideo | 120/120, HEVC Main 10, 3840×2160, 30000/1001, `yuv420p10le`, BT.2020 HLG `arib-std-b67` |
| Enkoder | BALANCED, NVENC p4, przyjęte VBR 40/50 Mb/s, bufor 80 Mb |
| LIVE MUX | HEVC przez pipe, AAC bezpośrednio z oryginalnego MP4. Wszystkie 187 pakietów AAC ma zgodne SHA-256 z kolejnymi pakietami źródła |
| Synchronizacja i orientacja | Start A/V 0 s. Wideo 4,004 s, audio 3,989333 s, różnica końców −14,667 ms. Display matrix −180° w źródle i wyniku |
| Oględziny | Klatki 0, 59 i 119 pokazują prawidłową orientację, mapę satelitarną z trasą, kompas oraz wykresy kadencji i tętna |
| Zakończenie | Native finish 0, proces eksportu 0, harness 0, 0 osieroconych procesów. Wynik 21 108 588 B |

**128,15 FPS** aktywnego potoku i **48,09 FPS** fazy renderu. Tempo ustalone z harnessu 127,26 FPS. Efektywne tempo wg aplikacji 27,86 FPS. Okno harnessu po przygotowaniu projektu 5,55 s / 21,62 FPS.

Pierwszy start harnessu zakończył się kodem 1 przy tworzeniu okna z powodu brakującego `requests`, przed wczytaniem materiału i kodowaniem. Uzupełniono zależności w izolowanym venv CPython 3.14 x64 i sprawdzono import GUI. Następnie wykonano jedyny eksport. Kontrola adaptera przed czterema próbami została skorygowana o grupowanie wpisów DXGI według adaptera fizycznego.

## Zawartość RC2 i kontrola po rozpakowaniu

- Baza Git `04f1c776797e0d27114340f6d0448d6a2f3596a4` i bieżące źródła RTX wraz ze zmianami lokalnymi oraz plikami spoza indeksu. W ZIP znajduje się 489 plików spod `src/`, wraz z poprawkami HUD, mapy, wykresów, kolejki i cięć A/B. Tożsamość drzewa `834d98db94666ea482e9abb9da0d855e99a81a6cdeca56f2d03a59603c5926d6`.
- Z patcha Pascal przejęto w izolowanej kopii aktualizację manifestu i sprawdzenie obecności wariantów Native Pascal i Pascal Cull. ZIP zawiera również Native RTX, zachowany runtime Common, fabryczny layout, instrukcję, wymagania, narzędzia, manifesty, pochodzenie, konfigurację i licencje FFmpeg.
- Po rozpakowaniu potwierdzono domyślną ścieżkę DLL, ABI oraz import Pillow, Qt, mpv i rozszerzeń telemetrycznych. Sprawdzono 24 pozycje manifestów runtime oraz ładowanie Intel Native i jego eksporty. GPU HUD domyślnie **OFF**. Oba preflighty RTX, Pillow i Direct2D, zakończone kodem 0.
- Syntetyczny test Direct2D na RTX potwierdził 13 wskaźników, 25 kafli, powrót po wymuszonym błędzie inicjalizacji, wyczyszczenie powierzchni i zakończenie wątku Qt. Narzędzie w ZIP aktywuje mapę i wykresy w pamięci na bazie fabrycznego layoutu. Dołączono moduł pomocniczy wymagany przez testy cięć A/B wykryty przy weryfikacji pierwszego kandydata.
- **184/184** regresji routingu Generic, HUD, map, wykresów, EOF, kolejki i cięć A/B. Exit 0. Kontrola rozpakowania i regresje odbyły się bez dodatkowego eksportu MP4.
- Sumy 45 plików produkcyjnego runtime i layoutu zweryfikowano po testach. SHA-256 produkcyjnego `def_layout.json` jest identyczny z wartością przed integracją. Wszystkie uruchomienia testowe zakończono. Końcowa kontrola Windows wykazała 0 pozostałych procesów należących do walidacji.

## Zakres kwalifikacji sprzętowej

| Stanowisko | Stan |
|---|---|
| RTX 5070 Ti | PASS. Cztery próby, jeden eksport Direct2D i kontrola rozpakowanego pakietu |
| Quadro P400 | PASS wg raportu dostawcy. Cztery próby i eksport Pillow 120 klatek na stanowisku źródłowym |
| Intel UHD 730 | PASS dla czterech prób QSV wg raportu dostawcy. Pełny eksport RC2 poza zakresem |
| AMD Ryzen 7 7730U i Intel Iris Xe | Testy sprzętowe z nowym RC2 pozostają otwarte. Deklaracje AMF/QSV i inspekcja zależności przeszły na RTX |

Raport dostawcy opisuje wrażliwość P400 z 2 GiB VRAM na niedobór wolnej pamięci przy jednoczesnym podglądzie i eksporcie. Kwalifikacja korzysta z przeprowadzonych tam testów P400.

Logi, próbki i kopia poprzedniego raportu są w `C:\_DEV\SportCamHUD-packages\rc2-rtx-20261119-074830`. Główne wyniki zawierają `verify-runtime-qualified.log`, `export/summary.json`, `export/verify-shared-ffprobe.json`, `export/visual/` oraz `final-*.log`.


## ntfy

**MalcerzPOP** · HTTP **200** · ID **NuGwewAQx2zY**.
