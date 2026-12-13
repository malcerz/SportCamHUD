# SportCamHUD — P10.59L7b-CUDA na RTX 5070 Ti

13 grudnia 2026 · RTX 5070 Ti, compute capability 12.0 · sterownik 610.88 · Windows · Python 3.14

## Wnioski i decyzja o wydaniu

- **FFmpeg GPL L3 — brak powtarzalnej regresji przepustowości w badanym profilu.** B osiągnęło 37,67 FPS potoku wobec 38,17 i 38,31 dla Gyan. W pierwszym B start trwał dodatkowe 2,3–2,7 s względem A1/A2. W powtórzeniu B osiągnęło 38,53 / 28,27 / 27,59 FPS, przy starcie 2,41 s. Izolowany graf CUDA + NVENC osiągnął około 177–181 FPS na obu binariach.
- **Krótki eksport ograniczał przestój przy trzecim zapisie HUD do FFmpeg.** Lokalnie trwał 6,42–6,52 s w A/B/A, wobec 7,221 s w logu L5. Po rozruchu zapis HUD na NVMe utrzymywał 232–236 kl./s dla indeksów 30–299. Wyłączenie podglądu nie usunęło przestoju. SMB obniżyło tempo po rozruchu do 119 kl./s.
- **Usunięcie -cq 24 naprawiło rozbieżność bitrate w obu kompilacjach.** Wideo wzrosło z 11,761 do 41,651 Mb/s przy identycznych pozostałych ustawieniach. Historyczne 10,95 Mb/s L5 dotyczyło kontenera MP4. Wideo miało 10,747 Mb/s w 120-klatkowym przebiegu.
- **1.19.0 — rekomendacja wstrzymania wydania do usunięcia CQ z produkcyjnego VBR i smoke testu CUDA z podglądem oraz LIVE MUX.** Obecna konfiguracja narusza kontrakt bitrate użytkownika. Dane nie uzasadniają rekompilacji FFmpeg. Pomiar krótkich eksportów powinien osobno obejmować pusty i rozgrzany cache sterownika.

## Stan wejściowy i środowisko

Lokalny main już wskazywał 6142f7005e054464775b93e25e0976ee608eb8bb, 12 commitów przed origin/main (248dee8d). Wykonano git fetch origin, sprawdzono 3 wpisy SHA256SUMS.txt, zweryfikowano bundle i pobrano jego main. Git merge --ff-only potwierdził aktualny stan. Zabezpieczono diff, prywatny układ, konfigurację i kolejkę użytkownika w lokalnej kopii. Zachowano zastane modyfikacje i pliki. Kontrola dev-tree objęła 27 wpisów manifestu i 35 importów, 0 problemów. Provisioning zwrócił OK. Dwa brakujące opcjonalne pliki Intel (avdevice-63.dll i avfilter-12.dll) figurują w notatkach obu kontroli. Test pinów FFmpeg GPL dał 3 passed. SHA-256 libmpv-2.dll odpowiada 1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2.

| Binarium CLI | Wersja | SHA-256 |
|---|---|---|
| A, Gyan z kopii | 2026-08-17-git-426841da9d-full_build-www.gyan.dev | d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133 |
| B, własne GPL | 9.0.1-SportCamHUD-P10.59L3, clang 23.1.3 | 2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a |

Użyto tej samej pary Insta360 4K SDR Full i FIT co w L5, skopiowanej na lokalny NVMe. Przebiegi obejmowały pierwsze 300 klatek, 29,97 fps, HEVC Main SDR 8-bit, 1920×1080, pełny zakres BT.709, obrót w metadanych −180°, Fast/P1, czterech workerów HUD, GPU frame tap 960×540 / 2 fps materiału oraz LIVE MUX. Hash znormalizowanego układu zgadzał się z logiem L5 (4bde279d…b0). Każdy proces miał własny profil aplikacji, pusty cache danych aplikacji na początku i kopię tych samych kafli. Brakujące kafle przy renderze CUDA wyniosły 0/46. Cache systemu plików nie był opróżniany między przebiegami. Pierwszą próbę wstępną zakończono, gdy plik nadal kopiował się i był zablokowany. Pomiary rozpoczęto ponownie po ukończeniu kopiowania.

Pełne eksporty przez GUI wykonał kanoniczny harness tools/generic_d3d11_real_export.py na backendzie legacy_cuda. Użyto funkcji etapowych i ffprobe z tools/rtx_cuda_aba_diag.py (L6). Gotowy tryb pełnego eksportu L6 pomija GPU frame tap, a jego graf etapów kończy się p010. Sterownik diagnostyczny spoza repozytorium złożył graf yuv420p i uruchomił każdą próbę w osobnym procesie z SC_H_NVIDIA_FFMPEG_EXE i zgodnym aliasem TELEM. W próbach bez CQ sterownik usunął z uruchamianego procesu enkodera wyłącznie parę -cq 24. Profil referencyjny rejestrował rzeczywiste argumenty dziecka. Śledzenie HUD włączono przez istniejący PIPELINE_AUDIT.

## A/B/A przez aplikację

FPS pipeline, real i sesji pochodzą z metryk aplikacji. Ładowanie projektu przed żądaniem eksportu jest mierzone poza FPS sesji. Czasy w sekundach.

| Przebieg | Pipeline FPS | Real FPS | FPS sesji | Start | Potok klatek | Finalizacja | Czas sesji |
|---|---:|---:|---:|---:|---:|---:|---:|
| A1 Gyan | 38,17 | 26,57 | 25,91 | 2,926 | 7,859 | 0,402 | 11,579 |
| B GPL L3 | 37,67 | 22,04 | 21,63 | 5,204 | 7,964 | 0,353 | 13,868 |
| A2 Gyan | 38,31 | 27,69 | 27,05 | 2,533 | 7,831 | 0,378 | 11,089 |
| B powtórzenie | 38,53 | 28,27 | 27,59 | 2,411 | 7,786 | 0,303 | 10,875 |
| A bez CQ | 38,56 | 26,81 | 26,16 | 2,625 | 7,780 | 0,701 | 11,469 |
| B bez CQ | 38,03 | 27,04 | 26,42 | 2,465 | 7,888 | 0,652 | 11,354 |
| B SMB | 33,40 | 25,26 | 24,45 | 2,477 | 8,983 | 0,373 | 12,269 |
| B bez podglądu | 39,65 | 22,91 | 22,47 | 5,199 | 7,567 | 0,233 | 13,351 |

Podgląd A1/B/A2 zwrócił po 20 klatek GPU, z pierwszymi po 9,858 / 12,260 / 9,435 s. L5 używało 120 klatek ze źródła SMB. Dłuższy pomiar L7b rozkłada stały koszt startu na więcej klatek. Ładowanie projektu zajęło 12,12 / 8,64 / 9,37 s dla A1/B/A2 i 13,37 s w B SMB.

### Rzeczywiste argumenty FFmpeg

Ścieżki zastąpiono znacznikami. Port TCP był przydzielany każdemu dziecku.

~~~text
<FFMPEG> -y -hwaccel cuda -hwaccel_output_format cuda -noautorotate -i <VIDEO>
-f rawvideo -pix_fmt rgba -s 1920x1080 -r 30000/1001 -i pipe:0
-filter_complex "[0:v]scale_cuda=1920:1080:format=yuv420p:use_filters=0[base];[1:v]setpts=PTS-STARTPTS,format=rgba,format=yuva420p,hwupload_cuda[ov];[base][ov]overlay_cuda=x=0:y=0:shortest=1[nv_pool];[nv_pool]crop=1920:1080:0:0,scale_cuda=1920:1080:format=yuv420p:use_filters=0:passthrough=0[vtemp];[vtemp]split=2[venc][vprev_in];[vprev_in]fps=2,scale_cuda=960:540:format=nv12,hwdownload,format=nv12,format=bgra[vprev]"
-map "[venc]" -map "0:a?" -map_metadata -1 -metadata:s:v:0 rotate=180
-c:v hevc_nvenc -preset p1 -tune hq -rc vbr -cq 24 -pix_fmt cuda -gpu 0
-c:a copy -b:v 40M -maxrate 40M -bufsize 80M -frames:v 300 <OUTPUT>
-map "[vprev]" -f rawvideo -pix_fmt bgra tcp://127.0.0.1:<PORT> -progress pipe:1 -nostats -loglevel error
~~~

## Etapy izolowane na NVMe

FPS / czas ścienny w sekundach, w tym start procesu i drain. Każdy przebieg potwierdził 300 klatek i kod 0. Koszty etapów nakładają się.

| Etap | A1 Gyan | B GPL | A2 Gyan |
|---|---:|---:|---:|
| NVDEC do CUDA → null | 249,21 / 1,204 | 255,73 / 1,173 | 248,96 / 1,205 |
| NVDEC + scale_cuda SDR → null | 243,66 / 1,231 | 245,52 / 1,222 | 244,68 / 1,226 |
| NVDEC + scale + overlay, jedna tekstura utrzymywana na GPU | 212,62 / 1,411 | 215,66 / 1,391 | 215,36 / 1,393 |
| Samo RGBA → YUVA420P, CPU → null | 309,85 / 0,968 | 299,64 / 1,001 | 305,50 / 0,982 |
| Konwersja + hwupload_cuda każdej tekstury → null | 248,59 / 1,207 | 253,23 / 1,185 | 236,00 / 1,271 |
| NVDEC + scale + overlay z uploadem co klatkę → null | 186,15 / 1,612 | 192,01 / 1,562 | 180,19 / 1,665 |
| Graf + NVENC P1 + CQ → MP4 | 177,23 / 1,693 | 176,78 / 1,697 | 181,15 / 1,656 |
| Graf + NVENC P1 bez CQ → MP4 | 176,91 / 1,696 | 180,02 / 1,667 | 180,30 / 1,664 |

Syntetyczny HUD RGBA 1920×1080 czytano z lokalnego pliku rawvideo. Próbę tekstury rezydentnej zasilono jedną klatką z repeatlast=1. Pozostałe próby użyły -stream_loop 299, -pixel_format rgba, -video_size 1920x1080 i -framerate 30000/1001. Wyjścia etapów mapowały wyłącznie wideo (-an). Wykorzystano bazowy graf SDR i te same parametry sterowania NVENC (P1, HQ, VBR, 40M, maxrate 40M, bufor 80M), bez podglądu, produkcji HUD, stdin i LIVE MUX. Konwersja plus hwupload dodała 0,18–0,29 s dla 300 tekstur w oddzielnej próbie. W pełnym grafie upload per frame i konwersja kosztowały 0,17–0,27 s ponad wariant z jedną teksturą.

### HUD, transfer i LIVE MUX

| Pomiar | A1 | B | A2 | B SMB |
|---|---:|---:|---:|---:|
| Przygotowanie HUD według harnessu (s) | 1,882 | 1,516 | 1,530 | 1,559 |
| Kompozycja HUD worker, mediana / p95 (ms) | 15,63 / 22,54 | 14,92 / 24,41 | 15,32 / 23,54 | 14,92 / 25,09 |
| Zapis stdin, mediana / p95 (ms) | 3,17 / 5,04 | 3,15 / 6,29 | 3,20 / 5,39 | 3,65 / 39,20 |
| Najdłuższy zapis stdin (s) | 6,427 | 6,524 | 6,417 | 6,486 |
| Tempo zapisu po starcie (kl./s, indeks 30–299) | 232,14 | 236,30 | 236,14 | 119,22 |
| Finalizacja FFmpeg i metadanych (s) | 0,402 | 0,353 | 0,378 | 0,373 |

Każdy proces przesłał 2 488 320 000 B do stdin (8 294 400 B na klatkę). Wszystkie 300 klatek renderowano do bufora współdzielonego bez dodatkowej kopii w procesie aplikacji. Dalej ścieżka obejmuje zapis do potoku, konwersję formatu i upload CUDA. Czas multipleksowania na bieżąco jest zawarty w czasie wspólnego procesu. Oddzielny pomiar bez audio i podglądu określa przepustowość CUDA + NVENC. Kolumna finalizacji obejmuje drain procesu i końcową obróbkę metadanych. We wszystkich 13 zweryfikowanych eksportach hashe 469 pakietów AAC były zgodne z prefiksem oryginalnego MP4, DTS wideo ściśle rosły, a PTS wideo były unikalne. Audio przeszło bezpośrednio przez -map 0:a? -c:a copy, bez plików pośrednich.

### Obciążenie i moc

Średnia / maksimum z próbek co około 250 ms, w oknie od żądania eksportu do końca harnessu. CPU to obciążenie całego systemu, a GPU monitorowano przez nvidia-smi. Próbkowanie obejmuje też rozruch i finalizację. Moc CPU jest średnią z Core Temp.

| Przebieg | CPU % | GPU % | Video Decode % | Video Encode % | VRAM MiB | GPU W | CPU W śr. |
|---|---:|---:|---:|---:|---:|---:|---:|
| A1 | 17,4 / 55,1 | 2,1 / 16 | 6,6 / 78 | 0,9 / 12 | 3877 / 4308 | 46,3 / 63,0 | 108,8 |
| B | 15,1 / 59,7 | 1,6 / 17 | 7,6 / 90 | 0,6 / 11 | 3792 / 4300 | 46,2 / 65,7 | 106,3 |
| A2 | 16,8 / 65,9 | 3,0 / 17 | 8,7 / 100 | 1,1 / 11 | 3835 / 4180 | 46,4 / 61,9 | 103,8 |
| B powtórzenie | 19,0 / 65,6 | 2,7 / 18 | 9,6 / 100 | 1,0 / 11 | 3851 / 4195 | 42,9 / 58,2 | 108,5 |
| B SMB | 20,3 / 67,7 | 2,6 / 14 | 9,0 / 98 | 1,1 / 9 | 3899 / 4277 | 43,1 / 52,0 | 117,5 |

NVDEC osiągał do 100% po wznowieniu i może ograniczać wybrany etap w stanie ustalonym. Podczas wielosekundowego oczekiwania próbki A1 pokazały 0% dla Video Decode i Video Encode. Szczyt NVENC w A1/B/A2 wynosił 11–12%. W osobnej próbie B z logowaniem debug FFmpeg skończył analizę obu wejść i zatrzymał postęp w inicjalizacji grafu przy pierwszym scale_cuda. Wznowienie odbioru HUD nastąpiło po 6,193 s. Wyłączenie podglądu dało nadal 6,258 s oczekiwania.

### Kontrola cache CUDA

Dla każdego binarium uruchomiono dwa odrębne procesy z jawnym CUDA_CACHE_PATH. Pierwszy dostał pusty katalog sterownika, drugi ten sam katalog po eksporcie. Każdy zachował świeży profil aplikacji, identyczną kopię kafli, VBR + CQ24, aktywny GPU frame tap i LIVE MUX. Po przebiegach oba katalogi sterownika zawierały po sześć plików.

| Binarium i cache | Maks. zapis stdin | Pipeline FPS | Real FPS | FPS sesji | Pierwszy podgląd |
|---|---:|---:|---:|---:|---:|
| GPL pusty | 6,185 s | 39,73 | 23,01 | 22,57 | 11,749 s |
| GPL rozgrzany | 0,236 s | 181,53 | 67,30 | 63,65 | 3,088 s |
| Gyan pusty | 6,129 s | 39,92 | 29,23 | 28,52 | 9,032 s |
| Gyan rozgrzany | 0,217 s | 190,95 | 51,15 | 49,01 | 4,576 s |

Wielosekundowy przestój zależy od zimnego cache sterownika przy inicjalizacji CUDA na obu binariach. Moment zatrzymania w konfiguracji scale_cuda i obecność PTX wskazują na kompilację lub ładowanie modułów w sterowniku. Dokładnego podziału czasu między JIT, alokacje i ładowanie sterownika nie zmierzono. Zimny cache dobrze wyjaśnia wzorzec z L5, którego log nie rejestrował stanu cache sterownika. Dalsza diagnostyka powinna mierzyć osobno start filtra i przepustowość po rozruchu oraz sprawdzić, czy produkcyjne uruchomienia stale trafiają do trwałego cache użytkownika.

### LLVM i sm_61

Obie wersje używają --enable-cuda-llvm. Z osadzonych skompresowanych modułów PTX odczytano po 10 deklaracji celu, sm_30 w Gyan i sm_61 w GPL. Dla GPL zgadza się to z flagą --cuda-gpu-arch=sm_61 -O2 w przypiętym przepisie. W stanie ustalonym L3 wykonał NVDEC + scale + overlay z uploadem z wynikiem 192,01 FPS przy 186,15 i 180,19 Gyan. Pełny graf z NVENC i CQ pozostaje w zakresie powtórzeń Gyan. Izolowany wpływ celu kompilacji to **NOT PROVEN**. Porównanie różnych binariów ocenia wynik całego pakietu. Pomiar samej zmiany celu wymaga identycznego commita, opcji i sterownika oraz wariantu celowanego w compute capability 12.0. [NVIDIA Blackwell Compatibility Guide](https://docs.nvidia.com/cuda/blackwell-compatibility-guide/index.html)

## Diagnostyka VBR i jakość

| Binarium i wariant w aplikacji | Wideo Mb/s | MP4 Mb/s | Bajty MP4 | QP slice luma, średnia [min–max] |
|---|---:|---:|---:|---:|
| Gyan A1 VBR + CQ24 | 11,761 | 11,958 | 14 962 946 | 22,99 [21–27] |
| Gyan VBR bez CQ | 41,651 | 41,849 | 52 363 023 | 14,85 [10–17] |
| GPL B VBR + CQ24 | 11,761 | 11,958 | 14 962 946 | 22,99 [21–27] |
| GPL VBR bez CQ | 41,651 | 41,849 | 52 363 023 | 14,85 [10–17] |

QP pochodzi z 300 nagłówków slice na plik, z 26 + init_qp_minus26 (PPS) + slice_qp_delta. To bazowy QP slice, bez lokalnych zmian QP w blokach. W porównaniu CQ on/off pozostałe argumenty enkodera były identyczne. Obie rewizje nvenc.c dla dodatniego CQ ustawiają targetQuality, zerują averageBitRate oraz vbvBufferSize i zachowują maxBitRate. W L5 40M pozostało więc limitem maksymalnym trybu celującego w jakość. Po usunięciu CQ -b:v 40M steruje średnim bitrate, a QP pozostaje dynamiczny. Wartość uzyskana w 10,01 s zależy od materiału i stanu VBV. [FFmpeg GPL L3 — nvenc.c](https://github.com/FFmpeg/FFmpeg/blob/bf1b838f2ab88b4f8fd83443325c782ea0e0f7fa/libavcodec/nvenc.c) · [FFmpeg Gyan — nvenc.c](https://github.com/FFmpeg/FFmpeg/blob/426841da9d9167781007e4238583a7c0da5f04c4/libavcodec/nvenc.c) · [NVIDIA NVENC rate control](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.0/nvenc-video-encoder-api-prog-guide/index.html)

Zdekodowane obrazy A1/B/A2 z CQ były identyczne przez 300 klatek (SSIM 1 i PSNR ∞, max_diff 0, MAE 0, different_pixels 0). Zmiana CQ w rzeczywistych eksportach dała SSIM 0,984629 i PSNR 43,934 dB między dwoma wynikami, bez dostępu do powierzchni przed NVENC z aplikacji. W izolowanym grafie użyto surowego odniesienia przed NVENC, z zachowaniem pełnego zakresu YUV. Dla obu binariów PSNR poprawił się z 42,600 do 44,148 dB. Bitrate wideo izolowanego grafu wzrósł z 10,164 do 40,688 Mb/s. Te wyniki ilościowe dotyczą badanego materiału, a test subiektywny jakości całego klipu to NOT TESTED.

## Podsumowanie akceptacji

- **PASS:** właściwy commit, bundle i sumy, provisioning i piny, powtarzalny A/B/A HEVC SDR 1080p, kontrole NVMe/SMB i podglądu, etapy CUDA, przyczyna rozbieżności bitrate i jej korekta w procesach diagnostycznych.
- **PASS:** izolacja backendów. Zmiany produkcyjne: 0. APP_VERSION 1.18.0, runtime i piny pozostały na miejscu. Bez przebudowy, EXE, pełnego pytest, eksportów Generic D3D11/NVIDIA Native lub publikacji main.
- **NOT PROVEN:** osobny wpływ celu sm_61 na generowanie kodu i przepustowość. Rozbicie kosztu inicjalizacji filtra na konkretne wywołania sterownika wymaga śladu CUDA API.
- **Ryzyko wydania:** nadal wymuszone CQ w produkcyjnym VBR. Usunięcie CQ i walidacja wydania stanowią osobny etap. SMB może ograniczać przepustowość po rozruchu.

Wszystkie 13 pełnych prób zakończyło się kodem 0 i 300 klatkami HEVC. Po weryfikacji nie pozostały procesy FFmpeg/ffprobe ani monitory nvidia-smi. W katalogach prób znaleziono 0 pośrednich plików audio. Status Git i diff roboczy zgadzają się z kopią stanu wejściowego.
