# SportCamHUD Generic — P10.41 na RTX 5070 Ti

Data 2026-11-24, Europe/Warsaw.

## Wynik

| Zakres | Status | Ustalenie |
| --- | --- | --- |
| Generic A, FFmpeg 9.0.1 / NVENC 13.1 | **PASS** | 120 i 1000 klatek oraz powtórka 1000. |
| Generic B, FFmpeg 9.0.1 / NVENC 13.0 | **PASS** | 120 i 1000 klatek oraz powtórka 1000. |
| NVIDIA Native D3D11, `telem_nvenc_native.dll` | **PASS eksport i porównanie z main** | 1000 klatek. Identyczny MP4 i zbliżona wydajność natywnego potoku. |
| TEMP po Native D3D11 | **PASS po zamknięciu GUI** | Sam krótki harness zostawia katalog przygotowania na obu commitach. Przebieg kontrolny z normalnym zamknięciem GUI usunął TEMP i procesy potomne. |
| Provisioning przez Python/REST na opublikowanym HEAD | **FAIL**, osobna poprawka **PASS** | Instalacja zweryfikowanego ZIP na opublikowanym HEAD przeszła. |

**Decyzja o runtime.** NVENC 13.0 z artefaktu Pascal jest kandydatem na wspólny runtime NVIDIA **dla Generic HEVC Main10 HLG**. Na Blackwell przeszedł ten sam eksport co 13.1 i dał identyczny plik MP4. P10.40 dokumentuje działanie 13.0 na P400. Wynik P400 pochodzi z wcześniejszego raportu i tamta próba używała `Morning_Ride.fit`. W zakresie tego kodeka na badanych GPU wymaganie utrzymania dwóch wariantów nie wynika z eksportów. Przed usunięciem wariantu 13.1 z dystrybucji potrzebna jest walidacja innych profili i kodeków NVIDIA oraz routingów korzystających ze wspólnych bibliotek FFmpeg. P10.41 nie zmienia selekcji ani pakietów. [P10.40](RAPORT_GENERIC_P10_40_PASCAL_DISTRIBUTION.md) · [NVIDIA NVENC 13.0, zgodność binarna API](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.0/nvenc-video-encoder-api-prog-guide/index.html)

## Stanowisko i wersje

- Fizyczna NVIDIA GeForce RTX 5070 Ti, Blackwell CC 12.0, PCI `00000000:2D:00.0`, `VEN_10DE&DEV_2C05`, 16 303 MiB, sterownik `610.88` / `32.0.16.1088`. DXGI indeks 0, LUID `00000000:0001529f`, D3D11 feature level 11_1. System zgłasza również wirtualny ekran USB. Testy GPU wykonano na RTX. Sekcja sprzętowa GUI pokazuje także historyczny wpis RTX 4070 oraz adaptery TeamViewer. W PnP mają `Present=False`. Adapter w statystykach D3D11, w NVML i w eksportach Generic to RTX 5070 Ti.
- Izolowany checkout `C:\_DEV\SportCamHUD-p10-41-rtx`. GitHub i HEAD gałęzi `fix/p10-38-p400-nvenc13` wskazywały `0ae0c3e7a8c4070ca28ebae9f92d845ade5d4c6f`. Punkt odniesienia `origin/main` `b6e4b81313467c5d531a69bd3a1d963d870077ef` uruchomiono jako osobny detached worktree w katalogu dowodów.
- `f658a9962e345738932924bdb0ac0a24caf54477` ma identyczne piny rozmiarów i SHA-256 pięciu DLL Pascal. W testowanym HEAD różnice od tego commita ograniczają się do raportu P10.40 i formatowania manifestu Pascal. Wzorcowy manifest pobrany z artefaktu zawiera tę samą mapę `files`.
- Python 3.14 x64 i PySide6 6.11.2. Zależności dołożono w lokalnym `.venv`. Materiał benchmarkowy skopiowano w trybie odczytu z zamontowanego udziału `U:\_DEV\BikeRideHUD-amd\Video`. Wszystkie uruchomienia i odczyt MP4 odbyły się na RTX. Repozytoryjna para ma 1131 klatek 3840×2160 przy 30000/1001, HEVC Main10 `yuv420p10le`, BT.2020 HLG, obrót 180° i AAC-LC. [BENCHMARKS.md](../BENCHMARKS.md)

| Wspólny plik wejściowy | SHA-256 |
| --- | --- |
| `Video/GX020079.mp4` | `c6e6fb36984393043cae766c36aa4e82a409d6a11c037902c8478bb3961b9e3b` |
| `Video/GX020079.fit` | `cdb1b7729f31cc8f37c41685bba91e4d88669089a297bb70fe10ce2a076674ab` |
| `def_layout.json` | `75f40d266c3e09b79386ceb260100d3ad6a044cc7ebe2c4d8ee7bdb3af419ff3` |

W Generic i kontroli `nv` przez ogólny harness SHA-256 znormalizowanego layoutu wyniósł `d6fa6eda3871e75d165a16da3ba583eb4eb191a2552486d60bbed1bdff214173`. Dedykowany harness Native otrzymał ten sam plik `def_layout.json`.

## Provisioning i zgodność

- `provision_runtime.py` skopiował biblioteki `common,nvidia,generic,app` z lokalnego `C:\_DEV\SportCamHUD-generic` po porównaniu rozmiarów i SHA-256. Standardowy Generic to pięć DLL gyan.dev FFmpeg 9.0.1 full shared, NVENC 13.1. Common FFmpeg CLI do LIVE MUX Generic i kontroli plików jest oddzielnym przypiętym buildem `2026-08-17-git-426841da9d`. Opcjonalna DLL P400 w źródle lokalnym miała inną sumę, więc skrypt ją odrzucił. Test RTX jej nie wymagał. Sprzętowe AMD i Intel są poza zakresem P10.41.
- Pascal to pięć DLL z prywatnego artefaktu GitHub Actions `ffmpeg-9.0.1-nvenc13-pascal-win64`, run `45270526148`, artifact `14866906197`, build commit `e0924182d598ef87f27fba67a0e34fc6f3783734`. ZIP ma 12 858 886 B i SHA-256 `a30180aefa38577603f4662a72e35528137186301cb2cf4052ca4efe26536697` zgodne z GitHub API. Sprawdzono CRC, pięć rozmiarów i SHA-256, plik `SHA256SUMS.txt`, osadzony manifest oraz importy PE. Instalacja przez `provision_runtime.py --pascal-from` i ponowne `--check` zakończyły się kodem 0. `build_generic_ffmpeg_nvenc13.py --from-dist runtime/generic/bin_pascal --verify --strict-hash` zwrócił `ok: true` i ABI_OK. Lokalny ZIP z P10.40 nie był źródłem tej instalacji. [Artefakt GitHub Actions](https://github.com/malcerz/SportCamHUD/actions/runs/45270526148/artifacts/14866906197)
- Pozostałe DLL Generic zweryfikowano osobno z pinami P10.39, ponieważ provisioner przypina DLL FFmpeg i bibliotekę Native NVIDIA, a dwie natywne DLL Generic nie mają własnych wpisów. `telem_d3d11_generic.dll` ma SHA-256 `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`, Track-Up `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` i `telem_nvenc_native.dll` `790de0e9a88535d16b7d6f9b89cf42ccd91170262b188d7f2d063d4b012ced0c`. [P10.39](RAPORT_GENERIC_P10_39_PASCAL_PORTABLE.md)
- Auto, wymuszony `default` i wymuszony `pascal` przeszły macierz w osobnych procesach. Auto wybrało `default`. Generic ABI 2, wersje `avcodec 63.1.101`, `avformat 63.1.101` i `avutil 61.1.101` oraz ABI_OK w obu wariantach. Próba sprzętowa na RTX zwróciła `hevc_nvenc` Main10 (SPS profil 2, bit depth 10) oraz Main8 (SPS profil 1). Zestaw testów `test_generic_pascal_portable.py` i `test_generic_d3d11_abi_compat.py` dał 23 PASS i 1 SKIP.
- GUI na platformie Qt Windows, z usuniętymi flagami `TELEM_GENERIC_*`, pokazało aktywną opcję Generic obok auto, nv i cpu. W osobnych procesach dla auto, A i B zarejestrowano ścieżki po produkcyjnym preloaderze przed importem PySide6. Wariant A ładuje Generic i cztery wymagane w tym trybie DLL `avcodec,avformat,avutil,swresample` z `runtime/generic/bin`. `swscale` jest w zweryfikowanym pakiecie, a loader nie ładuje go jawnie dla A. Wariant B ładuje wszystkie pięć bibliotek z `bin_pascal`, a bibliotekę Generic z `bin`. Doładowanie `telem_nvenc_native.dll` z `runtime/nvidia/bin` zachowało wszystkie ścieżki Generic. Brak konfliktu modułów w tych próbach.

Sumy SHA-256 trzech manifestów w checkoucie Windows.

| Manifest | SHA-256 |
| --- | --- |
| `runtime/runtime_manifest.json` | `f757135c051b24a5ce36f88d2dbd78667f8d4fdf8d0696fc03f0fb88c7e9ad10` |
| `runtime/generic/ffmpeg_runtime_manifest.json` | `fa54164e174375bb7915b8626cbc87e9d228d07e1af6fc46fe9df1920a38addb` |
| `runtime/generic/ffmpeg_runtime_pascal_manifest.json` | `5ee0f4665c789296eb5af161fdd35c508e02edc3753c68c151047d89183191f3` |

### Błąd automatycznego pobierania i poprawka

Ścieżka Python/REST w `provision_runtime.py` bez `gh` dostała HTTP 401 po przekierowaniu pobrania ZIP. Zapytanie o metadane tym samym tokenem działało. `urllib` ponawiał nagłówek Authorization do podpisanego adresu serwera plików. Na testowanym HEAD pobrano ZIP klientem odrzucającym nagłówek po przekierowaniu i zweryfikowano go przed instalacją. Osobna lokalna gałąź `fix/p10-41-rtx-artifact-redirect`, commit `6e882491dc9f7f4273e5a38fe59efb3bdef0667d`, ustawia Authorization jako nagłówek bez przekierowania wyłącznie dla żądania pobrania artefaktu. Automatyczne pobranie i `--check` w pustym worktree tej poprawki przeszły 5/5. Zmiana obejmuje tylko `tools/provision_runtime.py`. Eksporty wykonano na opublikowanym HEAD i na podanym `main`. Bez merge i bez pushu.

## Metoda

- Generic przez `tools/generic_d3d11_supervise.py` i `tools/generic_d3d11_real_export.py`. Każdy pomiar uruchamia świeży proces. Zmienne `TELEM_GENERIC_FFMPEG_VARIANT=default|pascal`, `TELEM_GENERIC_ADAPTER=nvidia`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`. Opcje `--resolution source --bitrate 40M --profile balanced --preview on --capture-preview --grab-gui-at 30`. Faktyczna konfiguracja Generic to NVENC p4, VBR 40 000/50 000 kb/s, bufor 80 000 kbit, Main10, D3D11VA oraz zero-copy decode i encode. Tryb renderowania HUD `CPU_PILLOW_RGBA` to zwykły producent nakładki, a obraz i kodeki działały na GPU.
- Kontrola Native D3D11 przez `tools/nvidia_short_real_export.py` z `--encoder nv --backend native_d3d11 --codec hevc_main10 --start 0 --frames 1000 --preview --quality balanced --bitrate 40M`. Różne implementacje mapują `balanced` na własne presety. Native użył P3 i sprzętowego NVENC przez `telem_nvenc_native.dll`. Common FFmpeg dla weryfikacji był przypięty. Sam LIVE MUX w dedykowanym harnessie Native korzystał z obecnego w PATH zweryfikowanego FFmpeg CLI 8.1.1 gyan.dev (SHA-256 `228d7a8556258de907fdb55f36850078ebc7680b84ec30d84ea02e99bec1d1eb`). Native nie używa bibliotek FFmpeg 9.0.1 do kodowania. W tym samym procesie launcher wcześniej załadował Generic `default`.
- Wszystkie przebiegi eksportu działały z Qt offscreen i aktywnym tapem GPU. Oddzielny audyt GUI działał na zwykłym Qt Windows. Ostrzeżenia offscreen od bezczynnego odtwarzacza MPV nie dotyczyły aktywnego tapu eksportowego ani dekodera D3D11VA w statystykach Generic. Próby Generic 1000 rozpoczęto dopiero po zakończeniu harnessu, pomiarze `ffprobe -count_frames` i pełnym dekodowaniu audio/wideo wyniku 120. Stosowano limit renderowania 260 s i nadzoru 380 s. Po wyjściu harnessu sprawdzano drzewo procesów, oddzielny TEMP, pliki docelowe i MP4.
- Pierwszy A120 potrzebował pobrania 46 kafelków Esri, po wcześniejszych nieudanych przygotowaniach mapy. Pierwsze dwa A korzystały z domyślnej ścieżki `%USERPROFILE%\.telem_map_tiles`, która zaktualizowała lokalny cache użytkownika. Kolejne przebiegi odizolowano przez osobny `USERPROFILE`, używając kopii SQLite pobranej w trybie odczytu. Próby powtórzone A1000R i B1000R używają identycznego punktu startowego cache. Katalogi instalacji produkcyjnych i wcześniejsze worktree pozostały źródłami tylko do odczytu. Pierwsza próba dodatkowego wrappera zamykania Native zatrzymała się na starcie multiprocessing przed eksportem. Powtórka użyła osłony `__main__` i zachowała ten sam kanoniczny harness eksportu.

## Eksporty i pomiary

| Przebieg | MP4 | Klatki ffprobe | Pipeline FPS | Real export FPS | User-effective FPS | FPS pierwszy | FPS szczyt | FPS ostatni | Do pierwszej klatki |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A120 | PASS | 120 | 71.24 | 30.03 | 20.09 | 68.75 (f30) | 87.44 (f90) | 70.64 (f120) | 1.715/1.780 s |
| A1000 | PASS | 1000 | 82.14 | 70.02 | 62.36 | 55.22 (f30) | 88.69 (f720) | 82.06 (f1000) | 1.491/1.682 s |
| A1000R | PASS | 1000 | 77.04 | 64.52 | 57.72 | 60.23 (f30) | 81.97 (f750) | 76.97 (f1000) | 1.852/1.954 s |
| B120 | PASS | 120 | 75.03 | 32.52 | 22.83 | 71.71 (f30) | 93.26 (f90) | 74.40 (f120) | 1.602/1.660 s |
| B1000 | PASS | 1000 | 81.08 | 68.32 | 59.96 | 71.84 (f30) | 91.17 (f690) | 80.99 (f1000) | 1.665/1.715 s |
| B1000R | PASS | 1000 | 85.12 | 71.64 | 64.23 | 65.84 (f30) | 90.72 (f690) | 85.04 (f1000) | 1.639/1.708 s |
| MainGeneric1000 | PASS | 1000 | 79.14 | 67.36 | 59.81 | 64.75 (f30) | 93.00 (f90) | 79.06 (f1000) | 1.594/1.706 s |
| NativeD3D1000 | PASS | 1000 | 240.40 | — (193.54 z GUI) | 171.12 | 9.70 (f1) | 240.00 (f881) | 240.00 (f881) | — |
| MainNative1000 | PASS | 1000 | 240.20 | — (168.15 z GUI) | 148.67 | 117.60 (f24) | 240.10 (f907) | 240.10 (f907) | — |
| NativeClose120R | PASS | 120 | 188.10 | — (505.50 z GUI) | 53.63 | 100.20 (f21) | 100.20 (f21) | 100.20 (f21) | 8.638 s od startu harnessu do pierwszej dodatniej próbki |
| Native1000 | FAIL wymiar | 1000 | 65.79 | 49.28 | 46.56 | 0.30 (f1) | 53.10 (f1000) | 53.10 (f1000) | 5.8 s od żądania do f1 (CUDA) |

FPS początkowy, szczyt i ostatni to wartości z zarejestrowanych próbek. Generic emituje log co 30 klatek, Native korzysta z próbek pętli C++, a kontrola CUDA z logu postępu. W Generic czasy pierwszej klatki podano jako dekodowanie/kodowanie według licznika C++; czas odebrania pierwszego podglądu jest poniżej. Dedykowany harness Native dla głównych biegów nie zapisuje czasu pierwszego pakietu. Próbka w dodatkowym biegu to górna granica czasu do pierwszego zaobserwowanego postępu, obejmująca uruchomienie harnessu.

Native D3D11 raportuje własne pipeline FPS w logu DLL. Jego wartość GUI `render_fps` używa liczby klatek całego materiału (1131) przy próbie ograniczonej przez `--frames`. Zjawisko występuje na badanym HEAD i na `main`. W kolumnie Real export FPS zachowano odczyt GUI w nawiasie. Czas samego całego eksportu według statystyk Native wykorzystano do obliczenia user-effective FPS z liczby faktycznych klatek MP4.

| Przebieg | Encode % | Decode % | 3D % | Próbki PDH | VRAM RTX MiB | VRAM potoku MiB | NVML W | NVML Wh | Próbki NVML |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A120 | 43.67/75.40 | 12.03/20.50 | 25.67/33.80 | 3 | 2726.25/2762.00 | 1281.7 | 47.83/57.63 | 0.091 | 28 |
| A1000 | 65.75/77.20 | 18.90/24.60 | 29.17/35.10 | 23 | 2761.74/2763.00 | 1281.7 | 51.50/59.47 | 0.275 | 76 |
| A1000R | 64.09/76.50 | 18.18/24.80 | 27.74/32.80 | 25 | 2634.00/2635.00 | 1290.7 | 49.03/54.39 | 0.258 | 84 |
| B120 | 46.80/78.20 | 12.87/21.40 | 23.10/31.60 | 3 | 2762.00/2762.00 | 1281.7 | 48.94/60.40 | 0.087 | 25 |
| B1000 | 64.27/78.30 | 18.26/24.50 | 29.85/35.80 | 23 | 2756.24/2762.00 | 1281.7 | 53.21/62.58 | 0.279 | 79 |
| B1000R | 64.13/77.80 | 18.34/25.90 | 28.23/33.80 | 23 | 2633.96/2635.00 | 1281.8 | 53.63/61.52 | 0.248 | 75 |
| MainGeneric1000 | 61.78/80.30 | 17.65/24.10 | 28.03/33.90 | 25 | 2633.79/2634.00 | 1282.1 | 49.37/58.38 | 0.254 | 79 |
| NativeD3D1000 | 27.97/100.00 | 13.45/52.00 | 16.51/38.20 | 28 | 2099.37/2828.00 | 1046.6 | 65.83/80.64 | 0.117 | 29 |
| MainNative1000 | 28.84/100.00 | 13.85/53.30 | 17.49/38.10 | 27 (1 odp. 3D) | 2101.37/2828.00 | 1046.6 | 63.95/78.81 | 0.125 | 32 |
| NativeClose120R | 3.82/74.00 | 1.73/32.30 | 1.36/15.80 | 26 | 1829.89/2866.00 | 1046.6 | 46.10/60.27 | 0.034 | 11 |
| Native1000 | 15.85/72.80 | 6.18/37.60 | 14.85/34.50 | 67 | 2514.58/3653.00 | — | 53.76/69.31 | 0.366 | 104 |

Encode, Decode i 3D to średnia/maksimum z PDH. VRAM RTX to średnia/maksimum całej karty z `nvidia-smi`, a VRAM potoku to odczyt eksportera. Moc to średnia/maksimum i energia z monitora aplikacji NVIDIA NVML. GPU w Generic próbkuje przedział aktywnego kodowania z `encode_window_epoch`. W Native liczono próbki z całego procesu harnessu, obejmujące przygotowanie i zamykanie. Odrzucono błędne próbki 3D poza 0–100%, z zachowaniem surowych danych. Krótkie próby mają około trzech próbek PDH podczas kodowania. Moc CPU Package była niedostępna.

W powtórce 1000 klatek B względem A zmienił pipeline/real export/user-effective FPS o +10.5% / +11.0% / +11.3%. W pierwszej parze 1000 różnica była inna. A1000R względem `main` dał -2.6% / -4.2% / -3.5%. Dane są pojedynczymi powtórkami na wspólnej konfiguracji, więc nie przypisuję tej zmienności samemu API NVENC.

Native D3D11 zakodował 1000 klatek przy 240,4 pipeline FPS wobec 240,2 na `main`. Dedykowany harness potwierdził ten sam renderer, prawidłową rotację, światło HLG i ten sam dekodowalny plik.

## Zgodność MP4, HUD i sprzątanie

Każdy zaakceptowany wynik to dokładnie żądane 120 lub 1000 zdekodowanych klatek, 3840×2160, HEVC Main10, `yuv420p10le`, BT.2020, `arib-std-b67`, `bt2020nc`, pełny zakres i display matrix −180°. Kontrola CUDA zakończyła się poprawnie technicznie, lecz miała 3840×2176 i nie spełniła warunku wymiarów. Pełne dekodowanie `ffmpeg -xerror` audio i wideo zakończyło się kodem 0 w każdym ujętym przebiegu.

- Generic 120 A i B, identyczny całkowity SHA-256 MP4 `d06c18a14950dc4137f31858207c6b906e0064310706a995b8f8d614a3dbcb67`.
- Generic 1000 A, B, obie powtórki i `main`, identyczny SHA-256 MP4 `ef6f7324a5272bff27bc0c19e9a6ec863c6a169a9596bf0657475854dba04e86`.
- NVIDIA Native 1000 HEAD i `main`, identyczny SHA-256 MP4 `181d27663832875a65e910e23ee182085b1f4016a9959f2696bd68718e514114`.

| Przebieg | Pakiety AAC | AAC SHA-256 = źródło | Maks. Δ PTS ms | Audio minus wideo ms | Klatki podglądu | Pierwszy callback s | MAE RGB | Korelacja luma | Pozycje w TEMP | Żywe procesy potomne |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A120 | 187 | tak | 0.000 | -14.667 | 8 | 3.903 | 1.215 | 0.999900 | 0 | 0 |
| A1000 | 1564 | tak | 0.000 | -1.334 | 67 | 3.635 | 1.215 | 0.999900 | 0 | 0 |
| A1000R | 1564 | tak | 0.000 | -1.334 | 67 | 4.070 | 1.215 | 0.999900 | 0 | 0 |
| B120 | 187 | tak | 0.000 | -14.667 | 8 | 3.520 | 1.215 | 0.999900 | 0 | 0 |
| B1000 | 1564 | tak | 0.000 | -1.334 | 67 | 3.709 | 1.215 | 0.999900 | 0 | sprawdzenie przerwane |
| B1000R | 1564 | tak | 0.000 | -1.334 | 67 | 3.571 | 1.215 | 0.999900 | 0 | 0 |
| MainGeneric1000 | 1564 | tak | 0.000 | -1.334 | 67 | 3.603 | 1.215 | 0.999900 | 50 | 0 |
| NativeD3D1000 | 1565 | tak | 0.000 | 20.000 | 9 | — | 3.143 | 0.997002 | 50 | 0 |
| MainNative1000 | 1565 | tak | 0.000 | 20.000 | 9 | — | 3.143 | 0.997002 | 50 | 0 |
| NativeClose120R | 188 | tak | 0.000 | 6.667 | 2 | — | 3.143 | 0.997002 | 0 | 0 |
| Native1000 | 1564 | tak | 0.000 | -1.334 | 67 | 12.880 | 26.480 | 0.730247 | 0 | 0 |

AAC-LC pochodził z LIVE MUX w trybie kopiowania. Zbadano hash i PTS każdego pakietu wobec oryginalnego MP4 oraz początek i koniec ścieżek. Wideo i audio zaczynają się w 0 s. W logach wejściem audio jest oryginalny MP4. Nie znaleziono osobnego AAC, WAV ani M4A ani pozostawionego pliku roboczego MP4.

Generic wysyła podgląd po kompozycji na D3D11, bez dodatkowego dekodera. W porównaniu klatki 0 kontrola wzrokowa potwierdziła zgodny układ mapy, wskaźnika prędkości, kompasu i wykresów oraz prawidłową orientację. RGB porównano po dekodowaniu i zmniejszeniu do 960×540, więc MAE uwzględnia kompresję i konwersję kolorów. Native dostarczył klatki przez tap do callbacku harnessu, a porównanie obrazu potwierdziło tę samą orientację HUD na klatce sprawdzanej. Dedykowany harness nie publikuje klatek do widżetu GUI.

Pierwszy automat nadzoru B1000 dostał `psutil.AccessDenied` w oczekiwaniu na wcześniej obserwowany PID już po wyjściu harnessu. Plik zweryfikowano osobno. Zmieniony obserwator sprawdził tożsamość procesów przez `is_running()`, a B1000R ponowił eksport od zera i objął pełną kontrolę procesu i TEMP.

Na `main` ogólny harness Generic pozostawił katalog przygotowania HUD. Badany harness Generic zamyka okno i sprząta własne katalogi. Dedykowany krótki harness Native sam nie wywołuje `closeEvent` i oba jego przebiegi 1000 zostawiły po jednym katalogu generacji w sandboxie. Dodatkowy przebieg NativeClose120R użył tego samego harnessu i wykonał standardowe zamknięcie GUI po zwróceniu wyniku. PASS. Przebieg kontrolny z normalnym zamknięciem GUI usunął TEMP i procesy potomne. W głównej próbie Native na `main` wątek czytający potok wypisał `Bad file descriptor` już przy kończeniu, z poprawnie zapisanym i w pełni dekodowalnym MP4. Brak żywych potomnych zweryfikowanych po zakończeniu w przebiegach z pełną obserwacją.

## Dowody

- Surowe logi i wyniki pozostają w `dist/p10-41` w izolowanym checkoucie. Każdy przebieg ma odpowiednie `run.log`, `supervise.json`, `export_stats.json`, `ffprobe.json`, `decode.log`, `verification.json` i `nvidia-smi.csv`. Dla Generic zapisano również `generic_stats.json`.
- Zestawienia obrazu `hud-parity.jpg` pokazują pierwszy odebrany kadr tapu i pierwszy kadr MP4 w tej samej orientacji, po dekodowaniu i downscale do 960×540. Dane zbiorcze są w `analysis.json`. Audyt startu GUI z listą modułów i zrzutami znajduje się w `gui-auto`, `gui-default` i `gui-pascal`. Zrzut zakładki Rendering z wybraną pozycją Generic to `gui-auto/rendering-generic.png`. Sumy i ABI są w `zip-audit.log`, `pascal-strict.log` i `provision-check.log`.



