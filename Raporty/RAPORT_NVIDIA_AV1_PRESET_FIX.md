# NVIDIA Native D3D11 — naprawa presetów AV1 P1–P7

**Wynik: PASS** dla macierzy NVIDIA opisanej poniżej.

**Data:** 2026-11-24 · **Stanowisko:** RTX 5070 Ti, sterownik 610.88, Windows 11.

**Baza:** `origin/main` w wersji `b6e4b81313467c5d531a69bd3a1d963d870077ef`.

**Gałąź:** `fix/nvidia-native-av1-presets`.

**DLL:** `runtime/nvidia/bin/telem_nvenc_native.dll`, SHA-256 `ea397f8cd1afbc28b017ef23b0733375ce1bf0fb5819ee3f9be555cd84623081`. Kompilacja za pomocą `tools/build_nvidia_native.py`, Clang/WinLibs, nagłówek NVENC SDK 13.1 z repozytorium. DLL jest lokalnym artefaktem kompilacji zgodnie z `.gitignore`.

## Przyczyna i zmiany

- `ResolveEncoderProfile` odrzucał `AV1_FAST` i wybierał P5 dla obu presetów P3 i P5 przekazanych przez GUI. Obecnie natywny resolver używa faktycznego `preset_p1_to_p7`. Dla starszych wywołań z wartością 0 tryby FAST, QUALITY i MAX oznaczają odpowiednio P1, P5 i P7.
- GUI przekazuje Szybki → P1, Zbalansowany → P3 i Jakość → P5. Jawne P7 wybiera `AV1_MAX`. Sprawdzono też działający mechanizm `TELEM_NVIDIA_QUALITY_PRESET` dla P2/P4/P6.
- Parametry zaczynają od konfiguracji wybranego presetu sterownika i stosują VBR z bitrate, limitem oraz VBV. Konfiguracja AV1 ogranicza B-frames i lookahead do możliwości GPU i pojemności pierścienia. P7 używa UHQ z filtrem temporalnym, gdy dostępne są filtr i wymagane B-frames. Tekstury AV1 pozostają zmapowane do zakończenia kodowania przez NVENC. Pierścień ma 8, 32 lub 40 slotów zależnie od presetu. Źródłem ustawień efektywnych jest wpis `[NVENC CONFIG]` po wywołaniu `nvEncInitializeEncoder`. [NVENC SDK 13.1 Programming Guide](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.1/nvenc-video-encoder-api-prog-guide/index.html)
- Przy błędzie startu wątek kończy konfigurację NVENC, zwalnia jej częściowo utworzone zasoby i zamyka dekoder. Udostępnia kod, komunikat i `is_finished=1` przed zamknięciem potoku. Eksporter ponownie odczytuje status po wykryciu zakończenia FFmpeg i po zakończeniu wątku DLL. Obsługuje własność uchwytu potoku, czeka na zakończenie procesu z timeoutem i usuwa pustą próbę MP4 po błędzie inicjalizacji.
- FFmpeg kopiuje strumień wideo z NVENC. Błędy inicjalizacji NVENC mają etap `encoder_init`. Błędy FFmpeg związane z zapisaniem MP4 mają etap `live_mux`. Diagnostyka zachowuje kod procesu i stderr, a błędy dysku zachowują istniejącą klasyfikację.

Zmiany obejmują natywny moduł NVIDIA i jego konfigurację oraz eksporter Python. Ustawienia HEVC zachowano, a testy sprzętowe P1/P3 potwierdziły ścieżkę regresji. Generic D3D11, HUD, konfiguracja kodowania H.264, produkcyjna gałąź `main` i istniejące DLL Pascal były poza zakresem prac.

## Konfiguracja potwierdzona przez NVENC

We wszystkich wierszach sterownik przyjął `rc=1` (VBR), `averageBitRate=40 000 000` b/s, `maxBitRate=50 000 000` b/s i `vbvBufferSize=40 000 000` bitów.

| Kodek i preset | GUID z NVENC | Tuning | Multipass | Lookahead | B-frames | AQ / temporal AQ | B-ref / filtr temporalny | Ring |
|---|---|---|---|---:|---:|---|---|---:|
| AV1 P1 | `FC0A8D3E-45F8-4CF8-80C7-298871590EBF` | HQ | 1 przebieg | 0 | 0 | 0 / 0 | 0 / 0 | 8 |
| AV1 P2 | `F581CFB8-88D6-4381-93F0-DF13F9C27DAB` | HQ | 1 przebieg | 0 | 0 | 0 / 0 | 0 / 0 | 8 |
| AV1 P3 | `36850110-3A07-441F-94D5-3670631F91F6` | HQ | 2, ćwierć rozdz. | 0 | 0 | 1 / 0 | 0 / 0 | 8 |
| AV1 P4 | `90A7B826-DF06-4862-B9D2-CD6D73A08681` | HQ | 2, ćwierć rozdz. | 0 | 0 | 1 / 0 | 0 / 0 | 8 |
| AV1 P5 | `21C6E6B4-297A-4CBA-998F-B6CBDE72ADE3` | HQ | 2, pełna rozdz. | 16 | 5 | 1 / 1 | Middle / 0 | 32 |
| AV1 P6 | `8E75C279-6299-4AB6-8302-0B215A335CF5` | HQ | 2, pełna rozdz. | 24 | 7 | 1 / 1 | Middle / 0 | 40 |
| AV1 P7 | `84848C12-6F71-4C13-931B-53E283F57974` | UHQ | 2, pełna rozdz. | 24 | 7 | 1 / 1 | Middle / 4 | 40 |
| HEVC P1 | `FC0A8D3E-45F8-4CF8-80C7-298871590EBF` | HQ | 1 przebieg | 0 | 0 | 0 / 0 | 0 / 0 | 8 |
| HEVC P3 | `36850110-3A07-441F-94D5-3670631F91F6` | HQ | 1 przebieg | 0 | 0 | 1 / 0 | 0 / 0 | 8 |

P3 i P5 mają różne GUID-y i ustawienia multipass, lookahead, B-frames, temporal AQ i pierścienia. Strumienie również się różniły. NVENC raportował odpowiednio 21 797 373 i 23 039 304 bajtów wideo.

## Macierz eksportów

Kanoniczny `tools/nvidia_short_real_export.py` uruchomił ścieżkę kontrolera GUI z `--encoder nv --backend native_d3d11 --start 0 --bitrate 40M`, layoutem `def_layout.json` i parą `GX020079.MP4` oraz `GX020079.fit` z `BENCHMARKS.md`. Pliki wejściowe skopiowano do izolowanego checkoutu. Testy uruchomiono sekwencyjnie. Wrapper wywołał zwykłe zamknięcie okna po zakończeniu harnessu i obsłużył dialog błędu bez interakcji. Timeout eksportu wynosił 90 s, timeout procesu zewnętrznego 155 s, a timeout każdego polecenia weryfikacji najwyżej 100 s.

| Próba | Klatki DLL / MP4 / dekoder | FPS DLL | VRAM procesu (MiB) / szczyt GPU (MiB) | Wideo (Mb/s) | QP/QIndex min–max | Wynik |
|---|---:|---:|---:|---:|---:|---|
| AV1 P1 | 120 / 120 / 120 | 293,3 | 1836,1 / 3858 | 24,13 | 66–183 | PASS |
| AV1 P3 | 120 / 120 / 120 | 150,3 | 1836,1 / 4037 | 43,55 | 120–135 | PASS |
| AV1 P5 | 120 / 120 / 120 | 82,1 | 3175,6 / 5647 | 46,03 | 59–136 | PASS |
| AV1 P7 | 120 / 120 / 120 | 32,3 | 3622,1 / 7029 | 48,47 | 36–149 | PASS |
| AV1 P1, stabilność | 1000 / 1000 / 1000 | 356,5 | 1836,1 / 3882 | 29,64 | 55–183 | PASS |
| HEVC P1, regresja | 120 / 120 / 120 | 284,5 | 1836,1 / 3810 | 46,98 | 21–31 | PASS |
| HEVC P3, regresja | 120 / 120 / 120 | 209,5 | 1836,1 / 3861 | 44,97 | 21–30 | PASS |
| AV1 P2, smoke | 30 / 30 / 30 | 161,3 | 1798,8 / 3664 | 28,64 | 66–175 | PASS |
| AV1 P4, smoke | 30 / 30 / 30 | 106,6 | 1804,2 / 4038 | 48,19 | 118–130 | PASS |
| AV1 P6, smoke | 30 / 30 / 30 | 50,3 | 3584,8 / 6023 | 55,84 | 65–132 | PASS |

FPS i VRAM procesu pochodzą z `NVIDIA PIPELINE STATS`. Szczyt GPU to maksimum próbek NVML co 0,5 s i obejmuje cały adapter. Bitrate w tabeli to średnia ścieżki wideo w MP4. Przy 30 klatkach P6 średnia obejmuje około sekundy i może przekroczyć limit wejściowy przy tej wielkości VBV. Zmienność QP pochodzi z `frameAvgQP` NVENC. Pole GUI `frames_rendered` zwracało długość projektu, więc liczbę klatek zweryfikowano na podstawie natywnego licznika, pakietów wideo z `ffprobe` i końcowego `frame=` z pełnego dekodowania.

Na identycznym odcinku 120 klatek P5 osiągnął 54,6% FPS P3 i użył o 1339,5 MiB więcej VRAM procesu. P7 osiągnął 39,3% FPS P5. Wartości pochodzą z pojedynczych prób na preset. Raport diagnostyczny używał innego materiału, więc jego czasów nie użyto jako bazy wydajności.

### Weryfikacja MP4, audio i zasobów

- Każdy MP4 przeszedł `ffprobe` i pełne dekodowanie obrazu oraz dźwięku przez FFmpeg z `-xerror`. Wszystkie eksporty mają 3840×2160, 30000/1001 FPS, `yuv420p10le`, BT.2020 i HLG (`arib-std-b67`). Profil AV1 raportuje `Main` z 10-bitowym formatem pikseli, a HEVC `Main 10`.
- Każdy MP4 zachował macierz obrotu 180°. Po automatycznym zastosowaniu macierzy średni błąd luminancji pierwszej klatki względem źródła po skalowaniu do 96×54 wynosił 4,67–4,78, a po dodatkowym obrocie o 180° 53,50–53,53.
- LIVE MUX kopiował AAC bezpośrednio z oryginalnego MP4. Sumy SHA-256 i PTS wszystkich pakietów AAC zgadzały się z początkiem źródła. Ścieżki wideo i audio startowały od 0. Audio kończyło się o 6,667 ms później przy 120 klatkach, o 20,000 ms przy 1000 i o 1,667 ms w próbach 30-klatkowych. Wszystkie różnice mieszczą się w czasie jednego pakietu AAC (21,333 ms).
- Eksporter raportował `actual_backend=nv` i `fallback_reason=none`. Ścieżka natywna odbiera tekstury D3D11 z Media Foundation i przekazuje je NVENC. Po normalnym zamknięciu kontrolera katalogi TEMP były puste. Nie pozostały procesy harnessu, FFmpeg ani ffprobe związane z próbami.

## Diagnostyka awarii

| Próba | Wynik harnessu | Diagnostyka | Czas eksportu |
|---|---:|---|---:|
| P8 w konfiguracji przekazanej DLL | 1, oczekiwany | `encoder_init`, `NVENC_INIT_FAILED`, kod NVENC 8, `ResolveEncoderProfile`, `AV1 preset must be P1-P7`. DLL raportowała `is_active=0`, `is_finished=1` i 0 klatek. FFmpeg po EOF zakończył się kodem 4294967274. | 1,06 s |
| P8 i celowo nieaktualna pierwsza migawka DLL już po wyjściu FFmpeg | 1, oczekiwany | Ponowne odpytanie odzyskało kod 8. GUI raportowało `encoder_init` i `NVENC_INIT_FAILED`. | 0,96 s |
| Nieobsługiwana opcja procesu FFmpeg LIVE MUX z aktywną sesją AV1 P1 | 1, oczekiwany | `MuxError`, `live_mux`, `FFMPEG_EXIT_2880417800`. Zachowano stderr `Unrecognized option`. | 1,35 s |

Wymuszenie P8 sprawdza odmowę konfiguracji przez natywną bibliotekę po otwarciu sesji NVENC. W próbie wyścigu adapter testowy podał Pythonowi jedną nieaktualną migawkę po potwierdzeniu wyjścia FFmpeg. Wszystkie trzy próby zamknęły GUI i procesy w limicie. Katalogi TEMP pozostały puste, a eksporty błędne nie zostawiły próby MP4. Po zmianie diagnostyki ponownie zweryfikowano również dodatnie przypadki AV1 P5 i HEVC P3.

Testy automatyczne projektu: 73 zaliczone i 1 pominięty. Próby AMD Native i Pascal były niedostępne na stanowisku RTX 5070 Ti. Nie kompilowano modułów innych backendów.

Surowe dane lokalne znajdują się pod `build/av1-validation/final/` i `build/av1-validation/recheck/`. Zawierają dzienniki konsoli, `ffprobe.json`, wynik pełnego dekodowania, pomiary i stan katalogów TEMP. Dziennik kompilacji jest pod `build/nvidia_hud_p0/av1-build-final.log`.
