# SportCamHUD P10.42 — integracja Generic i NVIDIA Native na RTX 5070 Ti

26 listopada 2026, Europe/Warsaw.

## Decyzja

**FAIL — wstrzymane wdrożenie.** CUDA ponownie eksportuje widoczne 3840×2176 przy wejściu i ustawieniu źródłowym 3840×2160. Osobna biblioteka NVIDIA Native dla Pascala pozostaje **BLOCKED**. W sprawdzonych katalogach, archiwach i wydaniach brak zweryfikowanego pliku odpowiadającego produkcyjnemu pinowi. Status obu pozycji blokuje wydanie użytkowe.

Dodatkowo stwierdzono pozostawienie częściowego MP4 po bezpośrednim anulowaniu i brak rozstrzygającego przechwycenia natywnego podglądu MPV.

Gałąź testowa jest dostępna w GitHubie do dalszej walidacji. `main` nadal wskazuje `b6e4b81313467c5d531a69bd3a1d963d870077ef`. Katalog `C:\_DEV\SportCamHUD-generic` pozostał przy istniejącym kodzie, plikach runtime i ustawieniach. Użyto istniejącego środowiska `C:\_DEV\SportCamHUD-p10-41-rtx`. Pakiet portable jest lokalnym artefaktem testowym.

## Pochodzenie i zmiany

| Źródło | SHA |
| --- | --- |
| `origin/main` | `b6e4b81313467c5d531a69bd3a1d963d870077ef` |
| `origin/fix/p10-38-p400-nvenc13` | `0ae0c3e7a8c4070ca28ebae9f92d845ade5d4c6f` |
| `origin/fix/nvidia-native-av1-presets` | `c509a9b82fed8d691010f42ce9565a8e705da070` |
| Poprawka HTTP 401 | `6e882491dc9f7f4273e5a38fe59efb3bdef0667d`, cherry-pick `8aff49f` |
| Merge rozprowadzania DLL z provisioningiem Pascal | `65172ae12879aaabf68fef5df2ecc9e97eff02e4` |
| `origin/integration/p10-42-unified` | `1453f1a7ba80702f0775dbac182f24d74f183405` |

Jedyny konflikt Git dotyczył `tools/provision_runtime.py`. Zachowano osobną obsługę Pascal ZIP i GitHub Actions oraz automatyczne pobieranie zweryfikowanej DLL NVIDIA z release. Obie ścieżki utrzymują token API po stronie GitHub API, bez przekazywania go na przekierowany adres pobierania. Oba pobrania mogą użyć Git Credential Manager. `--check` sprawdza pliki lokalne, a `--no-download` wyłącza oba pobrania automatyczne. Zmiany przejęto z wymienionych gałęzi w launcherze, loaderze Generic, konfiguracji i eksporcie NVIDIA Native, źródłach DLL NVIDIA, manifestach, narzędziach budowania i testach. Dodatkowa zmiana integracyjna w `tools/build_portable_release.py` włącza obydwa warianty FFmpeg Generic i natywne DLL Generic do pakietu. Używa pinów SHA z manifestów wybranego commita i sprawdza osobny pin biblioteki Pascal, gdy plik źródłowy jest dostępny.

Kod `src/native/amd`, `src/native/intel`, eksportery AMD Native i Intel Native oraz `src/runtime_paths.py` są identyczne z `origin/main`. Źródło natywnej DLL NVIDIA jest identyczne z `ac15fed`. Loader Generic i pakowanie są częścią współdzieloną. Sprzętowe AMD, Intel i P400 pozostają **NOT TESTED** zgodnie z zakresem tego stanowiska.

## Runtime i pakiet

- **PASS** automatyczne pobranie do pustego katalogu runtime za pośrednictwem REST i Git Credential Manager, bez `gh`. Próbę wykonano z domyślnym wyborem najnowszego udanego przebiegu oraz z jawnym numerem. Sprawdzono nowszą DLL NVIDIA z wydania `nvidia-native-av1-ac15fed` oraz pięć DLL FFmpeg Pascal z runu `45270526148`. Ponowne `--check` potwierdziło wymagane pozycje. Komunikat `provision: OK` uwzględnia opcjonalność osobnej DLL P400. Protokół FFmpeg Pascal potwierdził SHA, importy i ABI `avcodec 63.1.101 / avformat 63.1.101 / avutil 61.1.101`.
- **PASS** zabudowa testowego pakietu z CPython 3.14.6 i sprawdzenie rozmiarów, sum SHA-256 oraz liczby 6329 plików. Prefiksy biblioteki FFmpeg są rozdzielone w `runtime/generic/bin` i `runtime/generic/bin_pascal`. W tej paczce brakuje osobnej DLL P400. Lokalny pakiet znajduje się w `dist/p10-42/portable-full` w katalogu testowym. Do zbudowania bundla uzupełniono w testowym `.venv` brakujący `garminconnect==0.3.17`, zgodnie z wcześniejszym pakietem.
- **PASS** testy regresyjne **166 PASS, 6 SKIP**, w tym Generic Pascal, ABI, selektory i podgląd NVIDIA, dystrybucja Intel, cykl TEMP i kontrakt AMD LIVE MUX. **PASS 11/11** w `tools/verify_intel_sync.py`. Suite 11 sprawdziła hash eksportera Generic i zachowanie metody prewalidacji AUTO RECTS.
- **BLOCKED** `telem_nvenc_p400.dll` ma oczekiwane 1 783 808 B i SHA `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b`. Dostępne kopie luźne i w ZIP mają 1 745 920 B i SHA `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3`. Pozostawiono te kopie w ich pierwotnych miejscach, a w checkoucie testowym działa jedynie przypięta DLL dla nowszych GPU. Generic NVENC 13.0 jest osobną pozycją i przeszedł test na RTX.

| Plik lub pozycja manifestu | Stan | SHA-256 |
| --- | --- | --- |
| `runtime/common/ffmpeg/ffmpeg.exe` | zgodny | `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133` |
| `runtime/common/ffmpeg/ffprobe.exe` | zgodny | `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3` |
| `runtime/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd` | zgodny | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | zgodny | `52bfceb3ca23bcb50e7bd946f6f863aba0a3ccf425187d65af913fafd80a944a` |
| `runtime/amd/bin/telem_amd_native.dll` | zgodny | `bbca75fbd0dfc5d7cbb61922e92f8d5f049b4305dd18335315667e6e5e54ca5f` |
| `runtime/amd/bin/libwinpthread-1.dll` | zgodny | `1bbd639c9be4bc7517beb0fac9ac13502d270e9bf07fcd223de8cc40d9c15408` |
| `runtime/intel/bin/telem_intel_native.dll` | zgodny | `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106` |
| `runtime/intel/bin/avcodec-63.dll (w checkoucie runtime/generic/bin/avcodec-63.dll)` | zgodny | `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` |
| `runtime/intel/bin/avdevice-63.dll` | brak, opcja | `cc2de2187efd18aed52d3021d90934337bfe0e8ec60d988797b87ae7664f5ee0` |
| `runtime/intel/bin/avfilter-12.dll` | brak, opcja | `8f8e2d63f6658450169d7fe2f5696fa9b01df3c1d3820cf706e142ba80758924` |
| `runtime/intel/bin/avformat-63.dll (w checkoucie runtime/generic/bin/avformat-63.dll)` | zgodny | `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` |
| `runtime/intel/bin/avutil-61.dll (w checkoucie runtime/generic/bin/avutil-61.dll)` | zgodny | `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` |
| `runtime/intel/bin/swresample-7.dll (w checkoucie runtime/generic/bin/swresample-7.dll)` | zgodny | `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` |
| `runtime/intel/bin/swscale-10.dll (w checkoucie runtime/generic/bin/swscale-10.dll)` | zgodny | `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964` |
| `runtime/nvidia/bin/telem_nvenc_native.dll` | zgodny | `e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3` |
| `runtime/nvidia/bin/telem_nvenc_p400.dll` | BLOCKED | `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b` |
| `runtime/generic/bin/avcodec-63.dll` | zgodny | `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` |
| `runtime/generic/bin/avformat-63.dll` | zgodny | `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` |
| `runtime/generic/bin/avutil-61.dll` | zgodny | `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` |
| `runtime/generic/bin/swresample-7.dll` | zgodny | `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` |
| `runtime/generic/bin/swscale-10.dll` | zgodny | `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964` |
| `runtime/generic/bin_pascal/avcodec-63.dll` | zgodny | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` |
| `runtime/generic/bin_pascal/avformat-63.dll` | zgodny | `32ac9f429c6a65937c8e5481e1e01ab3c0ba3a17b5a454e18b385a57bacffe18` |
| `runtime/generic/bin_pascal/avutil-61.dll` | zgodny | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` |
| `runtime/generic/bin_pascal/swresample-7.dll` | zgodny | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` |
| `runtime/generic/bin_pascal/swscale-10.dll` | zgodny | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` |
| `libmpv-2.dll` | zgodny | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` |
| `runtime/generic/bin/telem_d3d11_generic.dll` | zgodny | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` |
| `runtime/generic/bin/telem_trackup_rotate.dll` | zgodny | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` |
| `runtime/runtime_manifest.json` | zgodny | `d840ca1009d9cdc4571bcc12910737290e4d75ade9d0a13b2f341a9cc274df23` |
| `runtime/generic/ffmpeg_runtime_manifest.json` | zgodny | `fa54164e174375bb7915b8626cbc87e9d228d07e1af6fc46fe9df1920a38addb` |
| `runtime/generic/ffmpeg_runtime_pascal_manifest.json` | zgodny | `5ee0f4665c789296eb5af161fdd35c508e02edc3753c68c151047d89183191f3` |

## Macierz eksportów

RTX 5070 Ti, sterownik 610.88. Kanoniczna para `Video/GX020079.mp4` i `Video/GX020079.fit` z `BENCHMARKS.md`, layout `def_layout.json`, 40 Mb/s, klatki od 0, 30000/1001. Wideo wejściowe 3840×2160 HEVC Main10, BT.2020 HLG, obrót 180°, AAC-LC. Sumy wejść i layoutu odpowiadały P10.41. Generic, CUDA i CPU uruchomiono kanonicznym harnessem `generic_d3d11_real_export.py`. NVIDIA Native uruchomiono przez `nvidia_short_real_export.py` z normalnym `MainWindow.close()`. Eksporty były wykonywane kolejno, w oddzielnych procesach i z własnym TEMP. Pomiar obejmuje weryfikację `ffprobe -count_frames`, pełny decode audio i wideo `ffmpeg -xerror`, porównanie AAC z oryginałem na podstawie hashy pakietów i PTS, podgląd tap oraz kontrolę procesów potomnych.

FPS potoku pochodzi z raportu natywnego DLL albo pola `pipeline_fps` eksportera, jeżeli dostępne. FPS sesji to liczba faktycznie zdekodowanych klatek podzielona przez czas sesji `total_wall_seconds`. Statystyki GUI NVIDIA Native używają w tym harnessie długości źródła (1131) i zawyżają surowy licznik FPS dla skróconych eksportów. Moc to średnia z monitora NVML aplikacji. CPU Package Power pozostała niedostępna.

| Backend | Preset | Klatki | Obraz | Audio z MP4 | Tap | FPS potoku / sesji | NVML W | Status |
| --- | --- | ---: | --- | --- | ---: | ---: | ---: | --- |
| Generic NVENC 13.1 HEVC | Balanced | 1000/1000 | 3840×2160, HLG 10-bit | 1564 AAC, kopia | 67 | 89.81 / 65.79 | 49.38 | **PASS** |
| Generic NVENC 13.0 HEVC | Balanced | 120/120 | 3840×2160, HLG 10-bit | 187 AAC, kopia | 8 | 80.65 / 24.17 | 43.41 | **PASS** |
| NVIDIA Native HEVC | Balanced (P3) | 1000/1000 | 3840×2160, HLG 10-bit | 1565 AAC, kopia | 9 | 240.50 / 176.83 | 64.47 | **PASS** |
| NVIDIA Native AV1 | P1 | 1000/1000 | 3840×2160, HLG 10-bit | 1565 AAC, kopia | 7 | 313.60 / 206.63 | 60.31 | **PASS** |
| NVIDIA Native AV1 | P3 | 120/120 | 3840×2160, HLG 10-bit | 188 AAC, kopia | 2 | 145.80 / 48.14 | 44.96 | **PASS** |
| NVIDIA Native AV1 | P5 | 120/120 | 3840×2160, HLG 10-bit | 188 AAC, kopia | 3 | 81.60 / 43.32 | 52.03 | **PASS** |
| NVIDIA CUDA HEVC | Balanced | 120/120 | 3840×2176, HLG 10-bit | 187 AAC, kopia | 8 | 17.48 / 11.69 | 42.10 | **FAIL** |
| CPU HEVC | Szybki | 120/120 | 3840×2160, HLG 10-bit | 187 AAC, kopia | 18 | 10.04 / 5.59 | — | **PASS** |
| NVIDIA Native AV1 (dodatkowy) | P2 | 48/48 | 3840×2160, HLG 10-bit | 76 AAC, kopia | 1 | 193.30 / 29.06 | 34.67 | **PASS** |
| NVIDIA Native AV1 (dodatkowy) | P4 | 48/48 | 3840×2160, HLG 10-bit | 76 AAC, kopia | 1 | 111.90 / 27.94 | 42.79 | **PASS** |
| NVIDIA Native AV1 (dodatkowy) | P6 | 48/48 | 3840×2160, HLG 10-bit | 76 AAC, kopia | 1 | 53.20 / 20.66 | 45.53 | **PASS** |
| NVIDIA Native AV1 (dodatkowy) | P7 | 48/48 | 3840×2160, HLG 10-bit | 76 AAC, kopia | 2 | 31.30 / 14.61 | 48.65 | **PASS** |

- **Generic131** — backend/enkoder `generic_d3d11/hevc_nvenc`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu -1.334 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 1.215 i korelację luminancji 0.999900.
- **Generic130** — backend/enkoder `generic_d3d11/hevc_nvenc`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu -14.667 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 1.215 i korelację luminancji 0.999900.
- **NativeHEVC** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +20.000 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.150 i korelację luminancji 0.996979. `[NVENC CONFIG] codec=hevc preset_guid={36850110-3A07-441F-94D5-3670631F91F6} tuning=1 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=0 lookahead=0 b_frames=0 aq=1 temporal_aq=0 b_ref=0 temporal_filter=0 ring=8`.
- **NativeAV1P1** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +20.000 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.197 i korelację luminancji 0.996906. `[NVENC CONFIG] codec=av1 preset_guid={FC0A8D3E-45F8-4CF8-80C7-298871590EBF} tuning=1 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=0 lookahead=0 b_frames=0 aq=0 temporal_aq=0 b_ref=0 temporal_filter=0 ring=8`.
- **NativeAV1P3** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +6.667 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.356 i korelację luminancji 0.996820. `[NVENC CONFIG] codec=av1 preset_guid={36850110-3A07-441F-94D5-3670631F91F6} tuning=1 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=1 lookahead=0 b_frames=0 aq=1 temporal_aq=0 b_ref=0 temporal_filter=0 ring=8`.
- **NativeAV1P5** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +6.667 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.196 i korelację luminancji 0.996895. `[NVENC CONFIG] codec=av1 preset_guid={21C6E6B4-297A-4CBA-998F-B6CBDE72ADE3} tuning=1 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=2 lookahead=16 b_frames=5 aq=1 temporal_aq=1 b_ref=2 temporal_filter=0 ring=32`.
- **CUDA** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu -14.667 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 26.540 i korelację luminancji 0.729086.
- **CPU** — backend/enkoder `cpu/libx265`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu -14.667 ms, TEMP 0, żywe procesy potomne 0. Tap CPU zwraca warstwę HUD (przezroczyste tło), a zapisany plik zawiera tę warstwę na wideo. Porównanie RGB tych obrazów nie mierzy równoważności podglądu.
- **NativeAV1P2Confirmed** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +19.733 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.197 i korelację luminancji 0.996906. `[NVENC CONFIG] codec=av1 preset_guid={F581CFB8-88D6-4381-93F0-DF13F9C27DAB} tuning=1 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=0 lookahead=0 b_frames=0 aq=0 temporal_aq=0 b_ref=0 temporal_filter=0 ring=8`.
- **NativeAV1P4Confirmed** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +19.733 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.372 i korelację luminancji 0.996819. `[NVENC CONFIG] codec=av1 preset_guid={90A7B826-DF06-4862-B9D2-CD6D73A08681} tuning=1 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=1 lookahead=0 b_frames=0 aq=1 temporal_aq=0 b_ref=0 temporal_filter=0 ring=8`.
- **NativeAV1P6Confirmed** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +19.733 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.205 i korelację luminancji 0.996892. `[NVENC CONFIG] codec=av1 preset_guid={8E75C279-6299-4AB6-8302-0B215A335CF5} tuning=1 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=2 lookahead=24 b_frames=7 aq=1 temporal_aq=1 b_ref=2 temporal_filter=0 ring=40`.
- **NativeAV1P7** — backend/enkoder `nv/nv`, fallback `none`, decode `0`, audio Δ PTS 0.000 ms, audio–wideo na końcu +19.733 ms, TEMP 0, żywe procesy potomne 0. Tap vs dekodowany MP4 po skali 960×540 daje MAE RGB 3.183 i korelację luminancji 0.996879. `[NVENC CONFIG] codec=av1 preset_guid={84848C12-6F71-4C13-931B-53E283F57974} tuning=5 rc=1 target_bps=40000000 max_bps=50000000 vbv_bits=40000000 multipass=2 lookahead=24 b_frames=7 aq=1 temporal_aq=1 b_ref=2 temporal_filter=4 ring=40`.

### CUDA 3840×2176

Błąd był obecny w P10.41 i powtórzył się w P10.42. Oryginalny SPS HEVC zapisuje 2160 linii. SPS NVIDIA Native zapisuje powierzchnię kodowaną 2176 i `conformance_window_flag=1`, `conf_win_bottom_offset=8` w jednostkach chromy 4:2:0. Odtwarzacz dostaje 2160 widocznych linii. CUDA zapisuje 2176 i `conformance_window_flag=0`, więc deklaruje pełną wyrównaną wysokość. Potwierdzono w obu plikach CUDA osobno przy użyciu `trace_headers`, a nie na podstawie samego pola `coded_height`. Ścieżka FFmpeg CUDA ma w kodzie `scale_cuda` i `overlay_cuda`. Jednoklatkowa próba `scale_cuda → hevc_nvenc` bez kompozycji HUD dostarczyła poprawne przycięcie, więc sam etap skali z enkoderem wystarcza do uzyskania prawidłowego SPS. Próba odizolowania `overlay_cuda` syntetycznym wejściem zatrzymała się na negocjacji formatów FFmpeg. Dokładny etap utraty cropu w pełnym grafie pozostaje **NOT PROVEN**. P10.42 nie zmienia tej ścieżki.

### Porównanie z P10.41

Porównano tylko tę samą parę wejściową, layout, rozdzielczość zadaną, liczbę klatek, profil i opcje eksportu. W P10.42 użyto przypiętego wspólnego FFmpeg również do LIVE MUX Native. W P10.41 dedykowany harness Native użył zewnętrznego FFmpeg 8.1.1 do tego etapu. Porównanie FPS Native ograniczono do potoku kodowania przed finalizacją. 

- **Generic131** — 89.81 FPS potoku, P10.41 82.14 / 77.04 FPS.
- **Generic130** — 80.65 FPS potoku, P10.41 75.03 FPS.
- **NativeHEVC** — 240.50 FPS potoku, P10.41 240.40 FPS.

MP4 obu prób Generic są bitowo identyczne z odpowiednimi P10.41. NVIDIA Native HEVC ma identyczne PTS dla 1000/1000 pakietów wideo oraz odmienny hash payloadu każdego z nich. Porównanie pierwszych buforów podglądu BGRA (960×540, tap przed zapisem MP4) dało:

| Przebieg | max_diff | MAE | different_pixels |
| --- | ---: | ---: | ---: |
| Generic NVENC 13.1 | 0 | 0,0000 | 0 |
| Generic NVENC 13.0 | 0 | 0,0000 | 0 |
| NVIDIA Native HEVC | 233 | 0,0811 | 1096 |

Parzystość pikselowa Native dla całego eksportu pozostaje **NOT PROVEN**. Różnica została zaobserwowana już w buforze tapu, a odmienny pakiet wideo nie daje podstaw do przypisania jej samemu kontenerowi. 

Presety AV1 zbadano na nowej DLL. P2/P4/P6/P7 to krótkie próby funkcjonalne z weryfikacją faktycznej wartości NVENC. Pierwsze trzy próby z bezpośrednim argumentem `--quality P2/P4/P6` zmapowały się na P5 i zostały odrzucone jako dowód tych presetów. Powtórki używają udokumentowanego `TELEM_NVIDIA_QUALITY_PRESET=2/4/6` na pozycji Quality. Dla CPU i CUDA liczby z innych profili lub liczby klatek nie są miarodajnym punktem odniesienia.

## GUI i podgląd

- **PASS** start aplikacji na platformie Qt Windows z testowego checkoutu i z przenośnego CPython. Generic był aktywny bez flag diagnostycznych. Sprawdzono kontrolki oraz rzeczywistą ścieżkę ładowania modułów przy automatycznym wyborze i przy wymuszonym Pascal. Biblioteki FFmpeg pochodziły z odpowiedniego katalogu Generic i zostały załadowane przed PySide6. Doładowanie `telem_nvenc_native.dll` z `runtime/nvidia/bin` nie zmieniło ścieżek FFmpeg. W GUI na RTX obydwa backendy NVIDIA oferują AV1, HEVC Main10, HEVC SDR i H.264 z dostępnymi kontrolkami P1/P3/P5. Profile P2/P4/P6 uzyskano przez udokumentowane nadpisanie pozycji Quality, a P7 przez jawny preset w harnessie natywnym. W selektorach Generic i CPU są `fast/balanced/quality`.
- **PASS** odczyt kanonicznego MP4 i FIT oraz złożenie HUD. Osobna próba w prawdziwym oknie Qt Windows potwierdziła `project_ready`, gotowego providera i 74/74 kafelki mapy, własny bufor 1305×734 oraz normalny `closeEvent`. Na obrazie sygnału HUD zweryfikowano trasę, mapę i kompas. Gotowość na ciepłym cache 4,587 s.
- **FAIL / NOT PROVEN** kanoniczny `--test-first-preview` zakończył się kodem 2 po 110 s. Sam sygnał klatki dotarł po 33,520 s, projekt był gotowy i mapa osiągnęła 74/74, ale pole `hud_frame` harnessu miało wartość `null`. Pełnoekranowy zrzut był czarny. W podejściu Windows Computer Use aktywacja zwróciła błąd `GetCursorPos failed: Odmowa dostępu. (0x80070005)`, a ponowione przechwycenie zwróciło czarny obraz także poza obszarem podglądu. Brak dowodu poprawnego wyświetlenia warstwy wideo MPV w oknie tej sesji. Kadry wyjściowe MP4 i tap Generic/NVIDIA Native mają prawidłową orientację. Osobna próba czytania projektu zostawiła pusty katalog generacji w testowym TEMP po `closeEvent`.
- **PASS** kolejka zapisała zadanie, przywróciła je w nowym procesie, zakończyła aktywne kodowanie przez handler STOP statusem `cancelled`, po czym oznaczyła ponowienie tego samego zadania jako `done`. `partials_locked=[]`, brak finalnego MP4 po anulowaniu, finalny MP4 obecny po ponowieniu. Oba udane ponowienia, 1000 klatek kolejki i 120 klatek bezpośrednich, przeszły pełne dekodowanie i potwierdzenie AAC z tego samego źródła.
- **FAIL sprzątanie anulowania bez kolejki** odrębny harness wywołał anulowanie Generic w czasie eksportu i od razu poprawnie wyeksportował 120 klatek w tej samej sesji. Pozostał częściowy MP4 o wielkości 6 699 379 B w katalogu kontrolnym. Testowy TEMP tej próby został opróżniony. Osiem zakończonych przebiegów macierzy nie pozostawiło procesów potomnych ani plików w swoich TEMP.

## Inwentaryzacja i bezpieczeństwo danych

Rozmiary z odczytu na początku prac, w GiB. Dane lokalne z obu brudnych katalogów porównano z końcowym drzewem Git, w tym po normalizacji zakończeń linii. Główny katalog ma nadal warstwę ustawień i layout użytkownika oraz wersje kodu i biblioteki inne od walidowanej gałęzi. Przeniesienie tych zmian wymaga analizy konkretnych przypadków. Nie wykonano wdrożenia, więc nie przełączano głównego katalogu ani nie migrowano ustawień.

| Katalog pod C:\_DEV | GiB | Git i zawartość unikatowa | Usunięcie |
| --- | ---: | --- | --- |
| `SportCamHUD-generic` | 2,900 | `main` `04f1c776797e0d27114340f6d0448d6a2f3596a4`, 55 zmian śledzonych i 279 plików nieśledzonych. 21 śledzonych plików ma inną treść niż integracja. Są m.in. zmiany Generic GPU HUD, AMF, NVIDIA i layout. | Zachować jako katalog główny. |
| `SportCamHUD-generic_20261113` | 2,480 | `main` `04f1c77`, 64 śledzone zmiany i 4525 plików nieśledzonych, w tym portable Python. 16 śledzonych plików różni się od integracji. Zawiera kopie robocze Intel, raporty P10 i przejściowe wersje HUD. | Zachować dopóki unikatowe zmiany i raporty nie będą zabezpieczone. |
| `SportCamHUD-p10-41-rtx` | 5,000 | Start `fix/p10-38-p400-nvenc13` `0ae0c3e`, lokalna gałąź/obiekt P10.41 z poprawką 401. Obecnie opublikowana gałąź integracyjna, lokalny raport P10.41, materiał wejściowy, dowody i pakiet P10.42. | Zachować do zakończenia walidacji i archiwizacji dowodów. |
| `SportCamHUD-nvidia-av1-fix` | 1,660 | Czyste źródła `fix/nvidia-native-av1-presets` `ac15fed95c3b8c9688bb384e915f2600c6cd027b`; lokalnie narzędzia budowania i wyniki runtime poza Git. Commit jest w integracji. | Kandydat po zabezpieczeniu lokalnego buildu i dowodów. |
| `SportCamHUD-av1-distribution` | 4,380 | Katalog artefaktów, bez własnego HEAD. Zawiera przenośny pakiet AV1, logi walidacji release, toolchain WinLibs, kopie budów i zależności do pakowania. Zagnieżdżone checkouty robocze są częścią materiału tej walidacji. | Zachować do archiwizacji reprodukcji i narzędzi. |
| `SportCamHUD-packages` | 7,070 | Katalog dystrybucji bez Git, RC2 i warianty AMF, ZIP-y, wyniki i katalogi po rozpakowaniu. | Porządkować dopiero po audycie ZIP-ów i lokalnych wyników. |
| `SportCamHUD-raporty` | 0,350 | Lokalna gałąź `reports` `1b32fbe`, czysta. Centralny raport P10.42 zapisuje się na udziale Z. | Zachować. |
| `SportCamHUD_Generic_GPU_HUD_RC1` | 0,670 | Rozpakowany RC1 bez Git, zawiera swój runtime. | Kandydat po weryfikacji odpowiadającego archiwum. |
| `SportCamHUD_RC2_AMF_P1_1_TEST` | 0,000 | Pusty przy inwentaryzacji, bez Git. | Kandydat po ponownej kontroli zawartości. |
| `SportCamHUD_RC2_AMF_P2_TEST` | 0,630 | Rozpakowany pakiet AMF P2 bez Git. | Kandydat po potwierdzeniu tożsamości z archiwum. |

Kopia w OneDrive `C:\Users\adram\OneDrive\Dokumenty\ChatGPT\SportCamHUD` (0,347 GiB) była czysta, `fix/nvidia-native-av1-presets` na `c509a9b`. Użyto jej do odczytu stanu. Żadnego katalogu nie usunięto.

## Dowody i dalsza walidacja

Dowody lokalne `C:\_DEV\SportCamHUD-p10-41-rtx\dist\p10-42`. Każda komórka macierzy ma odrębne logi, JSON ffprobe, pełny decode, obserwację procesów oraz zrzut tapu, jeżeli był dostępny. Pliki `analysis.json`, `runtime-audit.json`, `worktree-audit.json`, `portable-verify.log` `av1-preset-audit.json`, `preview-reference-parity.json` i `sps-*.log` zawierają dane źródłowe do weryfikacji tego raportu.

Do zatwierdzenia wydania potrzebna jest zweryfikowana DLL Pascal, poprawny eksport CUDA 3840×2160 i fizyczna walidacja AMD, Intel oraz P400 na właściwych stanowiskach. Gałąź jest opublikowana do tych prób. [Gałąź integracyjna](https://github.com/malcerz/SportCamHUD/tree/integration/p10-42-unified)

## Pliki zmienione względem origin/main

- `A` `.github/workflows/build-pascal-ffmpeg-nvenc13.yml`
- `A` `.github/workflows/nvidia-native-dll.yml`
- `M` `README.md`
- `A` `Raporty/RAPORT_GENERIC_P10_38_NVIDIA_P400.md`
- `A` `Raporty/RAPORT_GENERIC_P10_39_PASCAL_PORTABLE.md`
- `A` `Raporty/RAPORT_GENERIC_P10_40_PASCAL_DISTRIBUTION.md`
- `A` `Raporty/RAPORT_NVIDIA_AV1_DLL_DISTRIBUTION.md`
- `A` `Raporty/RAPORT_NVIDIA_AV1_PRESET_FIX.md`
- `M` `SportCamHUD.py`
- `M` `runtime/generic/ffmpeg_runtime_manifest.json`
- `A` `runtime/generic/ffmpeg_runtime_pascal_manifest.json`
- `M` `runtime/runtime_manifest.json`
- `M` `src/ffmpeg/generic_d3d11.py`
- `M` `src/ffmpeg/nvidia_config.py`
- `M` `src/ffmpeg/nvidia_native_exporter.py`
- `M` `src/gui/qt/application.py`
- `M` `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp`
- `M` `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.h`
- `M` `tests/test_generic_d3d11_abi_compat.py`
- `A` `tests/test_generic_pascal_portable.py`
- `A` `tools/build_generic_ffmpeg_nvenc13.py`
- `M` `tools/build_nvidia_native.py`
- `M` `tools/build_portable_release.py`
- `M` `tools/cut_export_probe.py`
- `M` `tools/generic_d3d11_real_export.py`
- `A` `tools/generic_ffmpeg_nvenc13_pins.json`
- `M` `tools/provision_runtime.py`
- `M` `tools/runtime_dist_check.py`
- `M` `tools/verify_intel_sync.py`
