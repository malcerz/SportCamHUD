# Generic GPU HUD RC1 — Intel Iris Xe

Data: 2026-11-18, Europe/Warsaw. **Status: PARTIAL.** Dwa eksporty sprzętowe ukończone, lecz brak pełnej walidacji synchronizacji, pitch i niektórych pomiarów. Wniosek: **brak rozstrzygającej różnicy wydajności aktywnego potoku**; nie włączać GPU HUD domyślnie.

## Pakiet i konfiguracja

- CPU Intel Core i7-1265U; GPU Intel Iris Xe, sterownik 32.0.101.7085, adapter DXGI 0, LUID 00000000:0000c8cc. DXGI zgłasza 128 MiB dedykowanej i 8104 MiB współdzielonej pamięci; to iGPU. D3D11 feature level 11_1, Direct2D 1.1 i compositor: dostępne. Dekoder D3D11VA HEVC Main10 4K i enkoder QSV Main10 potwierdzone przez probe i oba eksporty.
- CPython 3.14.8 x64 w izolowanym `C:\_DEV\rc1_test_venv`; zainstalowano przypięte requirements-rc1.txt. Globalny Python 3.14 nie miał psutil; domyślne `python` to 3.15, dlatego PATH skierowano na venv.
- Verifier PASS: 594 pliki, ABI v2, ABI_OK, importy i parser PASS, GPU HUD domyślnie OFF. SHA-256 testowej DLL: `1275ee5b2339b610531792f9590b3208d0284cc11a427847501dd9013b0b3fd1`. CheckOnly READY; sam nie stanowi testu eksportu.
- MP4 `C:\GoPro\2026-11-06\GX010429.MP4`, FIT `C:\GoPro\2026-11-06\2026-11-06_06-27-56.fit`, layout `C:\_DEV\wyniki_intel_120\cfg\def_layout.json`. Para użyta w zachowanym `C:\_DEV\wyniki_intel_120\export.log`; czasy początku MP4 i FIT różnią się o około 2 s. Źródło 3840×2160, 30000/1001 fps, Main10 HLG, rotacja -180°, AAC. Identyczne SHA wejść w input_identity.json obu prób; efektywny layout `02b1c3f9459eaad01bf2e013b62ec64790fcbd9bb1e0b7d7aee251ebddfd0543`.
- Obie próby Generic D3D11, adapter 0, D3D11VA zero-copy decode, hevc_qsv zero-copy encode, balanced, zaakceptowane VBR 40/50 Mb/s, 4K, 120 klatek, podgląd 960×540 2 fps, NoDebugDump, dysk C:. Bez CPU/MF fallback; dwie próby bez powtórek.

## Pomiary

Procenty: (Direct2D / Pillow − 1) × 100. Czas pierwszej zakodowanej klatki to licznik native `t_first_encoded_ms`; `python_step_ms` jest czasem kroku, nie pełnym czasem życia klatki. Sumy etapów nie są koniecznie niezależnymi składnikami ściennymi.

| Metryka | Pillow | Direct2D | Zmiana |
|---|---:|---:|---:|
| Aktywny potok FPS | 26,73 | 27,23 | +1,87% |
| Efektywny FPS sesji (120 / export_wall_s) | 6,73 | 11,61 | +72,5% |
| Czas sesji export_wall_s | 17,83 s | 10,34 s | −42,0% |
| Pierwsza zakodowana klatka | 2907,47 ms | 1563,48 ms | −46,2% |
| Krok Python średnia / p95 | 26,91 / 65,23 ms | 37,69 / 78,92 ms | +40,1% / +21,0% |
| Dekodowanie, suma / klatkę | 445,46 / 3,71 ms | 653,63 / 5,45 ms | +46,7% |
| HUD: native sum_hud_upload_ms / klatkę | 816,60 / 6,81 ms | 949,79 / 7,91 ms | +16,3% |
| Kompozycja, suma / klatkę | 74,22 / 0,62 ms | 40,13 / 0,33 ms | −45,9% |
| Encoder send + receive, suma | 1064,10 ms | 2209,43 ms | +107,6% |
| Pillow workers | 2 | 0 | — |
| HUD CPU→GPU | 3 981 312 000 B | 0 B | −100% |
| DXGI peak usage | 2 135 621 632 B | 2 289 139 712 B | +7,19% |
| Średnia moc pakietu Intel SoC/RAPL | 15,03 W | 14,80 W | −1,53% |

`sum_hud_upload_ms` w trybie GPU obejmuje ścieżkę HUD i nie oznacza przesyłania CPU→GPU; nie jest czystym, porównywalnym czasem renderowania. Oddzielny czas renderowania HUD, oczekiwania na encoder, średni i p95 pełnej klatki, FPS całego eksportu według niezależnej definicji, średnie użycie CPU/GPU oraz szczyt RAM procesu nie zostały zebrane. Nie należy utożsamiać send/receive z czystym oczekiwaniem. Moc obejmuje pakiet SoC, nie sam GPU; 32 vs 17 próbek. DXGI usage nie jest wyłączną pamięcią procesu. W logu ogólnym występuje mylący wpis `encoder=cpu` dla procesu FFmpeg LIVE MUX; `generic_stats.json` i probe potwierdzają hevc_qsv oraz zero-copy encode.

Cache nie czyszczono. A przed eksportem miało 111/123 brakujących kafelków, po przygotowaniu 0; B miało 0 brakujących. B korzystało też z rozgrzanych danych, m.in. cache orientacji. Harness izoluje userdata per przebieg. Różnica czasu sesji obejmuje różne koszty przygotowania i kolejność, dlatego nie dowodzi przyspieszenia renderera. FPS potoku różni się tylko o 1,87%; pojedyncza krótka para nie rozstrzyga. Osobny wynik FPS całego eksportu nie jest wiarygodnie dostępny: nie zastępujemy go FPS sesji ani potoku.

## Poprawność

Oba: 120/120 decoded/encoded/packets, native finish=0, exit=0, brak osieroconych procesów według harnessu i kontroli procesów. ffprobe: HEVC Main 10 yuv420p10le, HLG bt2020, 3840×2160, rotacja -180°, strumień AAC. LIVE MUX pobiera audio bezpośrednio z oryginalnego MP4; nie wykonywano ekstrakcji. Różnica długości audio−wideo −14,667 ms w obu wynikach; nie zastępuje odsłuchowej walidacji synchronizacji. D2D: GPU_D2D1, 17/17 wskaźników przekazanych, 0 workerów Pillow, hud_upload_bytes=0. Liczniki 0/0 w summary Pillow oznaczają brak instrumentacji per-indicator, nie brak HUD.

Obejrzano porównanie klatek 0, 30, 47, 90 i 119 w orientacji wyświetlania, oraz parę klatki 47 w 1920×1080. Mapa satelitarna, widoczna trasa i pozycja, kompas, lean ze znakiem stopni, prędkościomierz, dwa wykresy, baterie i pozostałe etykiety są widoczne w obu; zasadniczych różnic ani oczywistego ghostingu na wybranych klatkach nie zauważono. Porównanie ma ograniczoną rozdzielczość i próbkuje pięć klatek; nie dowodzi braku ghostingu w całym filmie, poprawności geograficznej całej trasy ani parytetu pikselowego. Pitch nie został niezależnie zweryfikowany; ruch pozycji i telemetrii oraz synchronizacja audio/wideo wymagają kontroli czasowej/odsłuchu. Wycinek obejmuje początek w garażu i nie pozwala ocenić całej długiej trasy. Kompas korzysta z modelu z niepewnością początku; poprawności absolutnego kierunku nie potwierdzono niezależnym pomiarem.

Rekomendacja dla tej karty i sterownika: **brak rozstrzygającej różnicy**. Direct2D usuwa 3,98 GB uploadu HUD i pulę workerów, ale jego wzrost FPS aktywnego potoku jest mały, zużycie DXGI wyższe, a różnica mocy niewielka. Wyniki wizualne są obiecujące, lecz wymienione ograniczenia wykluczają pełny PASS. GPU HUD pozostaje domyślnie wyłączony.

Dowody: katalog `RC1_Intel_Iris_Xe` zawiera logi, JSON, ffprobe, oba MP4 i klatki `frame_01`–`frame_05` odpowiadające 0, 30, 47, 90, 119 oraz `porownanie.jpg`. Nie zapisano surowych BGRA/YUV/P010. Nie zmieniano kodu ani DLL; nie wykonano commit/push.
