# P1 — rzeczywisty eksport Generic GPU HUD po integracji

Data: 2026-11-16. Repo: `C:\_DEV\SportCamHUD-generic`.

**STATUS: FAIL.** Wykonano dokładnie **jeden** eksport, limit 120 klatek. Potok sprzętowy działał, lecz finalizacja zgłosiła `queue.Full`. DLL odnotowała **112/120 klatek i 107 pakietów**. Plik tymczasowy nie ma atomu `moov`, ffprobe zwraca 1. Nie ma poprawnego końcowego MP4; walidacja wyglądu i synchronizacji na wyjściu nie jest możliwa. Nie wykonano drugiego eksportu, naprawy pliku ani CPU fallbacku.

## 1. Kontrola repozytorium, GPU i sterownika

Odczytano AGENTS.md, raport integracji i BENCHMARKS.md. Git branch `main`, HEAD `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802`; zastane zmiany zachowano. `status_before.txt` oraz `working_tree_before.diff` zapisano przed walidacją. Źródła aplikacji, testy, runtime, manifesty i def_layout nie były edytowane. Nie wykonano git reset/clean/restore/add/commit/push ani przebudowy GUI.

Sprzęt wykryty na żywo przez DXGI, niezależnie od historycznych raportów:

- **AMD Radeon (TM) Graphics**, PCI `1002:15e7`, LUID `00000000:0000b006`, index 0.
- Sterownik **31.0.21925.1001**, D3D feature level 11_1; pamięć dedykowana 4 277 731 328 B.
- D3D11, NV12/P010 planar views, Direct2D 1.1, efekty Shadow/AffineTransform/ColorMatrix/3DTransform, DirectWrite Factory3 i WIC: dostępne; `gpu_hud_caps=511`, tier `full_gpu_hud`.
- Drugi adapter to programowy Microsoft Basic Render Driver; nie został wybrany.
- Brak fizycznych NVIDIA/Intel w aktualnym enumerate. Wynik dotyczy wyłącznie AMD.

Dowody: `preflight.json`, `encoder_preflight.log`, `encoder_plan.json`.

## 2. DLL i zgodność ze źródłami

Pierwotna izolowana DLL `build/generic_gpu_hud_main/telem_d3d11_generic.dll`: SHA256 `bcda6173f6a5c817f223cdd0290f3b53f3a6e05931e862b18a39f7caa0f5d4dc`, ABI 2, tg_hud_is_supported=1, tg_verify_libav_abi=0 / ABI_OK. Wszystkie zapisane w build manifest sumy CPP odpowiadają aktualnym źródłom. Manifest nie obejmuje nagłówków, a trzy nagłówki miały nowszy czas modyfikacji; dla usunięcia tej niepewności wykonano świeży build z aktualnych plików w **nowym** katalogu:

```powershell
python tools/build_generic_d3d11.py --gpu-hud --output-dir build/generic_gpu_hud_real_validation
```

Testowana DLL: `C:\_DEV\SportCamHUD-generic\build\generic_gpu_hud_real_validation\telem_d3d11_generic.dll`.

**SHA256: `586f89a0b3a8fb5af4b6fc4a56e9f297b3680fe0ceb67f0a94a802c138815253`.**

MSVC x64 build: PASS. Generic ABI v2; tg_hud_is_supported=1; tg_verify_libav_abi rc=0, ABI_OK: avcodec 63.1.101, avformat 63.1.101, avutil 61.1.101. 31 eksportów; brak wymuszonych importów nvcuda/nvencodeapi/CUDA CRT. `exports.txt`, `dependents.txt`, `build.log`. Importy FFmpeg pochodzą z runtime/generic; nie instalowano DLL do runtime.

Obecne: `pitch_src_clip` pod makrami Generic, effective_map_layout → _effective_indicator_cfg dla v1/v2, poprawka square → radius 0 / rounded → zadany radius. Bieżące moduły Python Generic pomyślnie załadowały nową DLL, sprawdziły readiness, skonfigurowały HUD i przetworzyły 112 rzeczywistych klatek. Oba warianty opisu mapy z radius=33 zwróciły odpowiednio 0 i 33. To kontrola logiki, nie wizualna walidacja MP4.

## 3. Materiał, backend, encoder i konfiguracja

Kanoniczna para z BENCHMARKS.md, pliki rzeczywiście istnieją:

- `F:\_DEV\BikeRideHUD-amd\Video\GX020079.mp4`, 228 675 046 B.
- `F:\_DEV\BikeRideHUD-amd\Video\GX020079.fit`, 183 680 B.

Użyto automatycznie wczytanego layoutu filmu `GX020079.layout.json`, bez zmian pliku. Źródło: HEVC Main 10, 3840×2160, 30000/1001 fps, full range, bt2020/bt2020nc/HLG arib-std-b67, rotacja display matrix −180°, AAC 48 kHz stereo. `source_ffprobe.json`. Sumy trzech plików wejściowych zapisano w media_hashes_before.json i potwierdzono po teście.

Realny preflight enkodera przy parametrach materiału: `hevc_amf` odrzuca P010 3840×2160; **amf_native** przechodzi, SPS profile 2 / 10 bit, 8/8 syntetycznych klatek/pakietów, hardware D3D11 input. To probe bez eksportu MP4. Nie użyto Media Foundation ani override bramki Main10.

Jedyny eksport wykonano istniejącym `tools/validate_generic_gpu_hud_vendor.ps1` → `tools/cut_export_probe.py`, `-Vendor AMD -MaxFrames 120 -NoDebugDump`, source resolution, balanced, bitrate 40M, bez cięć, od klatki 0. Dokładna komenda: `command.json`; trwały znacznik jednego uruchomienia: `single_export_launch.txt`.

Zmienne ustawione wyłącznie w środowisku procesu: TELEM_GENERIC_GPU_HUD=1, TELEM_GENERIC_DLL_OVERRIDE do powyższej DLL, TELEM_GENERIC_ALLOW_CPU_FALLBACK=0, TELEM_GENERIC_ALLOW_MF=0, TELEM_GENERIC_FORCE_CPU=0, TELEM_GENERIC_HUD_MODE=full. Włączono TELEM_GENERIC_GPU_TIMING=1 i FRAME_CSV. Wyłączono zrzuty GPU; katalog dump pusty. Pozostawiono istniejący podgląd post-composite 960×540 co 15 klatek; to diagnostyczny tap, bez dodatkowego dekodowania.

Log i stats potwierdzają:

- `actual_backend=generic_d3d11`, `renderer=GENERIC_D3D11_SHADER`, `hud_render_mode=GPU_D2D1`.
- Adapter AMD i `actual_encoder=amf_native`, `fallback_reason=none`, `diagnostic_only=false`.
- Dekoder D3D11VA, encoder HEVC Main10 P010, BALANCED, AMF runtime 1.4.31.
- PEAK_CONSTRAINED_VBR target/max/VBV **40000/50000/80000**, potwierdzone accepted_*.
- **0 workerów Pillow**, 0 bajtów uploadu HUD; wcześniejszy log „HUD workers: 4” to obliczona polityka, następnie nadpisana przed utworzeniem puli przez aktywny tryb GPU. Pula Pillow nie powstała.
- LIVE MUX `audio=copy`, wejście audio bezpośrednio z oryginalnego MP4, `-map 1:a:0? -c:a copy`. Bez ekstrakcji ani plików pośrednich audio.
- Orientacja skonfigurowana: HUD rot180 i `-display_rotation:v:0 180`. Faktyczna orientacja gotowego MP4: NOT PROVEN (kontener uszkodzony).

Sterownik odmówił dekodujących tekstur z SHADER_RESOURCE (80070057), więc istniejący jawny mechanizm kopiowania powierzchni D3D11 wykonał 112 kopii. Jest to nadal sprzętowy dekoder D3D11VA; nie CPU ani fallback enkodera. Nazwa zero_copy_decode=1 w stats nie oznacza tu braku tej kopii — licznik copied=112 jest rozstrzygający.

## 4. Wynik eksportu, ffprobe i rzeczywista przyczyna

**120/120: FAIL.** `frames_decoded=112`, `frames_encoded=112`, `packets_written=107`, bytes_written=22 484 239. Licznik frames_encoded oznacza obsłużone/przekazane klatki, nie dowód 112 klatek w kontenerze; kompletność ustalałby ffprobe.

Nie utworzono finalnego export.mp4. Pozostał `export_120/export.direct-213917-56a8.tmp.mp4`, 22 282 284 B. ffprobe `-count_frames -count_packets -show_streams -show_format`: **rc=1**, `moov atom not found` / Invalid data. `partial_ffprobe_error.txt`, `partial_ffprobe_exit.json`. Nie remuksowano ani naprawiano pliku.

Stos jednoznacznie wskazuje `src/ffmpeg/streaming.py:2839`:

```python
pipe_queue.put_nowait(None)  # sentinel (FIFO after final frames)
```

Producent GPU szybko umieszcza 120 pustych tokenów; oddzielny writer wykonuje synchroniczny tg_pipeline_step. Kolejka ma `maxsize=max(8, n_workers*2)=8` przy GPU. Po umieszczeniu ostatniego tokenu producent próbuje nieblokująco dołożyć sentinel do zapełnionej kolejki. `queue.Full` uruchamia ogólną obsługę błędu, która ustawia discard_pending, opróżnia backlog i zatrzymuje pipeline/mux. Brakuje ośmiu klatek względem limitu; Różnica między 112 klatkami a 107 pakietami wynosi pięć i jest zgodna z przerwaniem opróżniania potoku; nie dowodzi osobnego błędu enkodera. `finish_rc=0` oznacza jedynie powodzenie wywołania cleanup, nie sukces sesji.

W odizolowanym od GPU przykładzie odtworzono dokładnie: Queue(maxsize=8), osiem b'' → put_nowait(None) zgłasza Full (`queue_repro.txt`). Nie był to drugi eksport. Nie ma błędu renderowania Direct2D ani D2DERR_INTERMEDIATE_TOO_LARGE w tym przebiegu. Komunikat LuaJIT `0xe24c4a02` wystąpił przed renderowaniem, po nim potok normalnie pracował; bezpośrednią przyczyną zakończenia jest udokumentowany wyjątek Python queue.Full.

**Brakujący fragment integracji:** wersja testowa streaming.py ma bezpieczne wysłanie EOF przez `_put_frame(None)` i kontrolę żywotności writera; w głównym repo podczas integracji pozostawiono stary `put_nowait(None)`. Nowa gałąź GPU bez kosztu Pillow łatwo ujawnia ten błąd. Do kolejnego zadania: przenieść tę logikę semantycznie, zapewnić drain wszystkich przyjętych tokenów, kontrolę awarii/cancel i test pełnej kolejki przed EOF. Nie wystarczy połknąć Full: groziłoby to kolejną utratą końca. W tej sesji kodu nie zmieniano i nie ponawiano eksportu.

## 5. Mapa, synchronizacja i pozostałe wskaźniki

Konfiguracja i upload: **15/15** aktywnych wskaźników, 56/56 kafli, route_points=1586, dwa prepared reference charts, pięć ikon. Lista: alt_text, exposure_text, fit_cadence_text, fit_curVpower_text, fit_distance_text, fit_garmin_battery_percent_text, fit_gopro_battery_text, fit_heart_rate_text, fit_solar_text, iso_text, lean_indicator, speed_text, temp_text, time_display, track_map.

Layout filmu: mapa v1 x=89.03, y=37.67, size=18, zoom skonfigurowany 16 / efektywny 18, track-up, pitch=45, shape=square, corner_radius=33. Adapter Generic migruje x/y zgodnie z Pillow i ustawia radius=0. Obecność pitch_src_clip potwierdzona w źródłach i świeżo zbudowanej DLL; 112 renderów bez błędu efektu 3D.

Dane FIT: w logu `TelemetrySync offset=+0.000s fit=yes`, provider 1131 rekordów. Odczytano bez modyfikacji rzeczywisty nvidia_states.bin używany przez eksport: frame 0 → timestamp 0, czas 06:28:05, HR 82, lean −2.09°; frame 60 → 2.002 s, HR 81, lean +2.20°; frame 111 → 3.7037 s, HR 81, lean +0.88°. Próbki również dla 30/90/119 w telemetry_samples.json; frame_index i czas odpowiadają siatce 30000/1001. To dowód przygotowania danych i osi czasu, **nie** wizualnego parytetu ani pełnej synchronizacji gotowego filmu.

**NOT PROVEN na wyjściowym MP4:** położenie mapy/markera/trasy, widoczność lean, poprawne rogi, prędkościomierz, baterie, wykresy, brak ghostingu i synchronizacja FIT do obrazu. Uszkodzony kontener uniemożliwił ekstrakcję kontrolnych klatek. Nie zastępowano tej weryfikacji historycznymi obrazami ani kolejnym renderem.

**Kompas:** nie występuje w aktywnym sidecar layout i nie należy do zgłoszonych 15 wskaźników. Nie był testowany wizualnie; nie dodawano go do layoutu. fit_temperature_text jest wyłączony w tym layoucie. Wszystkie pozostałe aktywne wpisy przyjęte przez HUD; samo accepted=15/15 nie dowodzi poprawnego obrazu.

## 6. FPS i czasy — wyłącznie nieukończony przebieg

| Metryka | Wynik / znaczenie |
|---|---|
| Interwał aktywnego fragmentu | **18.93 FPS** = 111 interwałów / 5.862577 s między końcem pierwszej i ostatniej obsłużonej klatki |
| Przepustowość sumy kroków CSV | 18.32 kl./s dla 112 klatek, z kosztem pierwszej klatki |
| Log steady_fps | 30 kl.: 22.49; 60 kl.: 18.99; 90 kl.: 18.75 |
| FPS całego poprawnego eksportu | **NOT AVAILABLE — FAIL**, brak kompletnego filmu/finalizacji |
| Czas próby renderu GUI | 9.94 s; 112/9.94 = 11.27 przetworzonych kl./s, tylko wskaźnik nieudanej próby |
| Efektywny FPS całej sesji | Brak wyniku udanego eksportu. Supervisor 23.721 s z preflight/load/shutdown → 112/23.721 = 4.72 przetworzonych kl./s, inny zakres niż render GUI |
| Pierwsza zakodowana/przekazana klatka | **1210.14 ms** natywnie; 1279.5 ms w pomiarze Python od pipeline creation |
| Otwarcie DLL pipeline | 174.39 ms, Python open 207.62 ms |
| HUD setup | 610.92 ms; przygotowanie HUD raportowane przez aplikację 1015 ms |
| Cleanup finish | 227.13 ms; ten czas nie oznacza udanego drenażu kontenera |

Czasy ze 112 rekordów frames.csv; timestamp queries measured=112, dropped=0, disjoint=0. Średnie i percentyle zapisano w metrics.json. Poniżej steady fragment klatek 30–111, milisekundy:

| Etap | mean | p50 | p95 |
|---|---:|---:|---:|
| cały krok CPU | 55.30 | 54.01 | 65.96 |
| decode CPU | 0.83 | 0.80 | 1.08 |
| D2D submit/flush CPU, historyczne pole hud_upload_ms | 3.28 | 2.93 | 5.12 |
| AMF collect/wait CPU | 50.68 | 49.79 | 60.70 |
| GPU base | 2.48 | 2.15 | 5.84 |
| **GPU HUD Direct2D** | **7.41** | **5.76** | **16.17** |
| GPU composite | 3.35 | 2.82 | 5.15 |
| GPU total | 13.24 | 10.95 | 23.62 |

HUD GPU dla całych 112 klatek: mean 9.93 ms / p50 7.55 ms, z rozgrzewką. hud_upload_bytes=0 — nazwa pola CPU nie oznacza uploadu Pillow. Czasy CPU i GPU/enkodera nakładają się; nie należy ich sumować jako rozłącznych etapów.

Historyczne **17.12 FPS** po poprawce mapy dotyczy ukończonego eksportu 60 klatek w pakiecie testowym. Dzisiejsze 18.93 to 111 interwałów nieukończonego fragmentu po integracji, z GPU timestamp timing, podglądem i nadzorem pamięci, więc nie są to te same metryki. Materiał i źródłowy layout są te same, ale aktualne moduły aplikacji i długość przebiegu inne. Nie deklaruję wzrostu FPS ani przejścia testu wydajności. Brak symptomów powrotu 3 FPS: aktywny fragment ok. 19 FPS, brak D2D intermediate error; nie jest to dowód poprawności końcowego eksportu.

## 7. Pamięć GPU

- Natywny DXGI process usage local + nonlocal, próbkowany przy open, okresowo i finish: szczyt **1 447 800 832 B = 1380.73 MiB**. To próbki, nie gwarantowane maksimum wszystkich alokacji.
- Nadzór PDH co ok. 0.5 s, 46 próbek sesji: suma procesów należących do testu dedicated peak **1049.95 MiB**, shared peak **336.15 MiB**, total committed peak **2579.64 MiB**. Poszczególne maksima mogą pochodzić z różnych chwil; nie sumować committed z dedicated/shared.
- PDH całego adaptera dedicated 3074.54 MiB / shared 714.85 MiB obejmuje inne aplikacje, więc nie przypisuję ich eksportowi.

Dane: samples.json i generic_stats.json. Wcześniejsze ok. 1238 MB przy 60 klatkach mają inny zakres i próbkowanie; obecne 1380.73 MiB nie uprawnia do wniosku o regresji ani wycieku. Nie powrócił zaobserwowany dawniej poziom ok. 9.7 GB; dłuższy przebieg NOT TESTED.

## 8. ExitCode i procesy

Python harness: **1**, `export_120/exit.txt`. PowerShell: **1**, powershell.log / supervisor_result.json. ffprobe częściowego pliku: **1**. Eksport nie został błędnie oznaczony jako gotowy; plik pozostał pod nazwą tmp, GUI zgłosiło błąd, render_stats są puste.

Timeout=false. Normalny GUI shutdown complete; nie ma 0xC0000005 w tym przebiegu. Nadzór zapamiętywał PID wraz z create_time całego drzewa, sprawdził ich istnienie po zakończeniu: **survivors=[]**. Dotyczy też python, ffmpeg, probe i conhost. Nie zatrzymywano procesów użytkownika. Wszystkie procesy budowania i testu odebrano do końca.

## 9. Cztery stare FAIL — analiza i konkretne propozycje

Nie uruchamiano pytest. Odczytano bieżący test i implementację, a wcześniejsze wyniki bazowe pozostawiono jako historię. Proponowany, **niezaaplikowany i nieuruchomiony** patch: `proposed_selection_tests.patch` (sprawdzona składnia Python). Nie zmieniano testów, polityki enkoderów ani cięć.

1. `test_vendor_encoder_only_unless_media_foundation_opt_in`: oczekuje `[hevc_amf]` dla AMD i `[hevc_amf, hevc_mf]` po opt-in. Bieżąca mapa VENDOR_ENCODERS daje `[hevc_amf, amf_native]`; optional_encoders dodaje hevc_mf dopiero przy ALLOW_MF=1. Zmienić oczekiwane listy odpowiednio na dwie/trzy pozycje. Zachować NVENC tylko na NVIDIA, QSV tylko na Intel i pustą listę dla adaptera Microsoft. Dzisiejszy rzeczywisty probe potwierdza sens AMF Native: libav hevc_amf odmawia Main10/P010, amf_native działa.
2. `test_native_amf_is_explicit_only`: założenie jest nieaktualne. Zmienić nazwę na `test_native_amf_is_automatic_after_libav_amf_and_can_be_forced`; bez override oczekiwać listy hevc_amf → amf_native, a przy TELEM_GENERIC_ENCODER=amf_native nadal pojedynczej wymuszonej pozycji. Nie usuwać natywnego AMF z implementacji, żeby zaspokoić stary test.
3. `test_selection_uses_first_passing_probe`: przy ALLOW_MF=1 i sukcesie dopiero MF oczekiwać prób hevc_amf → amf_native → hevc_mf. Parametryzować dodatkowo sukces amf_native i potwierdzić, że MF nie jest wtedy próbowany. Wyłączenie MF pozostaje domyślne; wymuszony TELEM_GENERIC_ENCODER jest osobnym bezpośrednim override, a nie opcjonalnym fallbackiem.
4. `test_plan_refuses_multi_clip_and_cuts`: dotyczy starej polityki jednego klipu bez cięć. ABI v2 aktualnie obsługuje segmenty CFR i A/B przez VideoTimeline/plan_kept_segments. Mock bez project_duration_s nie reprezentuje aktualnego kontraktu. Zastąpić go rzeczywistym VideoTimeline i testować: jedna ścieżka 10 s / cut 2–4 s → source frames 0–60 i 120–300; dwa klipy po 10 s → po 300 klatek; cut 9–11 s przez granicę klipów → a[0:270], b[30:300]. Mockować tylko audio presence probe i sprzęt, sprawdzić faktyczny plan segmentów. Zachować odmowę ABI v1 dla segmentów; dodać osobno nierówne CFR i brak VideoTimeline jako warunki odmowy, zamiast ogólnego zakazu wielu klipów. Proponowany patch zawiera trzy pozytywne przypadki i kontrolę ABI1; dodatkowe dwa negatywne przypadki pozostają zaleceniem.

Dostępność Generic: get_available_backends zawsze pokazuje Generic do jawnego wyboru, a kwalifikacja sprzętu/koloru/enkodera następuje przy planowaniu eksportu. resolve_auto_backend nie wybiera Generic automatycznie. Istniejący test test_generic_backend_is_never_automatic jest zgodny z tym kontraktem i nie wymaga cofania tej funkcji.

**Dodatkowa luka kontraktu fallback:** w bieżącym głównym streaming.py TELEM_GENERIC_ALLOW_CPU_FALLBACK nie jest odczytywane; GenericFallback może w innych sytuacjach przejść do CPU mimo flagi 0. W tym jednym przebiegu selection/final stats jednoznacznie wskazują amf_native i fallback_reason=none, więc fallback nie wystąpił. Flaga była ustawiona zgodnie z poleceniem, ale nie stanowi ogólnego dowodu wymuszenia zakazu przez aplikację. To osobna blokada wymagająca uzgodnienia i testu negatywnego; w tej sesji nie zmieniano polityki.

## 10. Blokady przed domyślnym włączeniem

- Krytyczna finalizacja EOF kolejki GPU: naprawić semantycznie brakujący fragment integracji i przetestować drain przy pełnej kolejce.
- Konieczny kolejny, osobno autoryzowany rzeczywisty eksport po naprawie; dzisiejszy limit jednej próby został wykorzystany.
- Wymagane 120/120, kompletny MP4, ffprobe i wizualna weryfikacja mapy/pitch/kształtu/lean, baterii, wykresów, ghostingu, FIT/audio/orientacji. Obecnie NOT PROVEN.
- Zakaz CPU fallbacku przy fladze 0 nie jest obecnie egzekwowany w ogólnej gałęzi GenericFallback.
- Cztery stare testy dostosować do obowiązującej polityki; zaproponowany patch wymaga osobnej weryfikacji. Brak walidacji na NVIDIA/Intel.

GPU HUD pozostaje domyślnie OFF. Nie zmieniano Native, LIVE MUX, VBR, Main10/HLG, orientacji, def_layout, produkcyjnych DLL ani manifestów. Brak drugiej próby.

## 11. Wynik końcowy i dowody

**FAIL — rzeczywisty eksport nie spełnił kryterium kompletności i poprawnego MP4.** Budowa/readiness/hardware startup mają wynik PASS; nie zastępuje to wyniku eksportu. Kontrola sum wszystkich zastanych plików src/tools/tests/runtime/def_layout i trzech plików wejściowych: brak zmian (`protection_result.json`). Nowe pliki wyłącznie dowody/raport oraz izolowany build i skrypt nadzorujący w build. Snapshot stanu po walidacji: status_after.txt.

Dowody w `Raporty/GPU_HUD_MAIN_REAL_EXPORT_VALIDATION/`: preflight, build, export_120/run.log/run.err.log/export.log/generic_stats.json/result.json/exit.txt, frames.csv, metrics.json, samples.json, supervisor_result.json, ffprobe częściowego pliku, telemetry_samples.json, propozycja testów i kontrola ochrony plików.
