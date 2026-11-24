# P10.2 — Intel Native a Generic D3D11

**STATUS: FAIL.** Jedyna próba Intel Native przekroczyła limit 120 klatek, mimo ustawienia `max_frames=120` przez wykorzystany harness. Została przeze mnie przerwana; zapisano 453 klatki w pliku częściowym. To mój błąd przygotowania testu. Nie ponawiałem eksportu, nie uznaję go za ukończony ani za uczciwy benchmark 120 klatek. Porównanie architektury pozostaje użyteczne, ale wnioski o przewadze FPS nie są dowiedzione.

## Identyfikacja i pochodzenie

- Badane środowisko: `C:\_DEV\SportCamHUD`, Surface Laptop 5 i7-1265U, Iris Xe, sterownik 32.0.101.7085. P10.1 Generic: 120/120, steady 25,13 FPS, Start kolejki → pierwsza oznaczona klatka 8,380 s, całe zadanie 14,0 s.
- Produkcyjna `runtime\intel\bin\telem_intel_native.dll`: 254 976 B, SHA-256 `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106`, zgodny z manifestem runtime. Plik ma 33 eksporty PE, w tym `intel_native_pipeline_init_multi_ex`, `intel_native_pipeline_step_regions`, `intel_native_pipeline_finish`, `intel_native_pipeline_get_stats`, `intel_native_pipeline_get_stage_timing`, `intel_native_configure_vbr`. Brak jawnego eksportu zapytania o ABI/build_id i brak FileVersion/ProductVersion; **numer ABI i build_id: NIEUSTALONE**, nie należy ich zgadywać. Ładowanie i wywołanie API w tej próbie potwierdza częściową zgodność bieżącego Python bindingu, nie zgodność całego ABI.
- Manifest opisuje pochodzenie z `src/native/intel/d3d11_intel_pipeline/telem_intel_native.c` i LLVM-MinGW/clang, ale wersji źródeł nie potwierdza. W portable brak tych źródeł. W sąsiednim `SportCamHUD_Generic_GPU_HUD_RC2` znaleziono plik C SHA-256 `36791f97eb4599cdf189a5eb6d5e4cec23fadfea2cbb85bc48ca897db28ae521` oraz kopię DLL o identycznym SHA-256 jak produkcyjna. Identyczny binarny hash NIE dowodzi, że znaleziony plik C zbudował tę DLL; zgodność źródeł z DLL **NOT PROVEN**. Nie kompilowano ani nie podmieniano żadnej DLL.
- Na tym stanowisku nie znaleziono w portable raportów historycznych Intel Native dla i7-1265U; dostępny osobny `SportCamHUD-generic-test\Raporty\RAPORT_GENERIC_GPU_HUD_INTEL_REAL_TEST.md` dotyczy eksperymentalnej DLL Generic, innego materiału i FIT. Jego FPS nie jest pomiarem Intel Native ani porównaniem P10.1.

## Próba i przyczyna naruszenia limitu

Skopiowano z P10.1 do nowego katalogu `C:\_DEV\P10_2_Intel_Native_20261120` skrypt kolejki, z izolowaną konfiguracją o tym samym SHA-256 layoutu `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`. Jedno rzeczywiste zadanie kolejki: ten sam `C:\GoPro\2026-11-02\GX010418.MP4`, GPMF bez FIT, Intel, HEVC Main10 HLG, BALANCED TU4, 4K, target 40 / max 50 Mb/s, HUD Full, preview 960x540. Log potwierdza rzeczywistą DLL Intel i D3D11VA, wejście Intel Native, HEVC, profil i 40M. Zakaz CPU fallbacku w ścieżce Intel wynika z `resolve_intel_force`; zadano także `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`. `DIRECT_VP_SURFACE` nie powiodło się (`0x80070057`) i log zapowiada CopyResource fallback, który dotyczy powierzchni GPU, nie CPU enkodera.

Przed uruchomieniem niesłusznie założyłem, że pośredniczący parametr `options['max_frames']=120` ogranicza Intel Native tak samo jak Generic. Log `[P10.2 HARD LIMIT] max_frames=120 queue_job=True` nie stanowi dowodu egzekwowania limitu: kolejka wysyłała postęp względem 5649 klatek, podgląd osiągnął indeks 450, więc proces 12336 został przerwany. `ffprobe -count_frames` odczytał **453 klatki**, 15,1151 s, z tymczasowego `export.1bd330f4-140327-f92a.part.mp4`. Proces zakończony przymusowo, kod harnessu `-1`; nie otrzymano normalnego statusu `done`, statystyk końcowych ani finalizacji aplikacji. FFprobe odczytuje częściowy MP4 (HEVC Main10 HLG, AAC, obrót -180), ale to nie dowód ukończonego renderu ani poprawności audio/PTS. Żaden drugi eksport nie został uruchomiony. Powstały plik częściowy zachowano jako artefakt diagnostyczny.

Źródło `src/ffmpeg/intel_native_exporter.py` pobiera limit bezpośrednio z `TELEM_MAX_FRAMES`, a nie z parametru przekazanego przez ten harness; w próbie nie ustawiono tej zmiennej. Dostępny sposób zabezpieczenia przyszłego pojedynczego testu: przed startem procesu ustawić `TELEM_MAX_FRAMES=120`, sprawdzić w kodzie/logu aktywne `total_frames=120` i odrzucić start bez tego potwierdzenia; po teście potwierdzić liczbę zakodowanych klatek. To propozycja, nie wykonana druga próba.

## Co rzeczywiście zmierzono

- Intel: `[INTEL FIRST ENCODED] qpc_s=41087.6779825`, po GUI dispatch end `qpc_s=41082.001019`: **5,677 s od dispatch**, nie precyzyjnie od kliknięcia Start. Start kolejki w logu jest ~0,159 s przed dispatch; szacunkowo ~5,84 s do pierwszej klatki z niepewnością wyrównania zegarów. Nie jest to ważne porównanie startup z P10.1 z powodu odmiennego cache/map, podglądu i niekompletnego przebiegu.
- Intel raportował `INTEL FPS 10S frame=227 fps=22.675752`, lecz liczony zakres i czas nie są równoważne Generic 119 odstępom / 120 klatek i nie obejmują finalizacji. Nie podaję przewagi procentowej ani steady/drain/session FPS jako porównywalnych. Całkowity czas i FPS z finalizacją nie istnieją, bo proces przerwano. CPU/GPU i wiarygodnej mocy zakończonej sesji nie zmierzono.
- Podgląd Intel dostarczał GPU tap 960x540; zapisany `export_preview.png` wizualnie pokazuje mapę i HUD. Jego próbki miały indeksy 1,20,41,63,84,105 itd.; Generic co 15 klatek. Częstotliwość jest więc innym obciążeniem mimo ustawionego w GUI celu 2 FPS. Poprawności wszystkich wskaźników i parytetu obrazu nie udowodniono.

## Porównanie architektury

| Obszar | Intel Native: kod bindingu / rzeczywisty log | Generic: P10.1 / binding | Dowód i ograniczenie |
|---|---|---|---|
| D3D11 i dekoder | urządzenie produkcyjne, ID3D11Multithread protected; dekoder D3D11VA HEVC | D3D11 FL11_1, D3D11VA | oba realnie sprzętowe |
| QSV | bezpośredni oneVPL, HEVC TU4, target 40 / max 50 M | FFmpeg `hevc_qsv` na D3D11, preset medium/TU4, ten sam target/max | różne implementacje, nie gwarantują jednakowego potoku/ustawień |
| HUD | Pillow/workerzy i dostępne API `step_regions`, DirectSHM ON; kod ma `PaintBoundsTracker`/MultiRect | Pillow `CPU_PILLOW_RGBA`, 3 workery w P10.1 | Intel MultiRect domyślnie w konfiguracji, lecz rzeczywisty udział bajtów dla przerwanej próby nie został zmierzony |
| Tekstury | kod umożliwia regiony; log `STAGED_RING2 DISABLED`, UpdateSubresource | P10.1 `FULL_CANVAS`, 3 981 312 000 bajtów HUD/120 klatek, około 33,2 MB/klatkę | Generic ma mechanizm prostokątów, lecz w P10.1 wybrał pełną powierzchnię dla Intela; opłacalność nie jest zmierzona |
| Kolejki/in-flight | Python defaults HUD workers 4/prefetch 8, VP ring 8, async encode 8; DirectSHM ON | P10.1 3 workerów oraz ograniczone bufory | wartości z konfiguracji nie dowodzą faktycznej liczby klatek w sprzęcie; brak końcowych statystyk Intel |
| Synchronizacja/flush | API i binding raportują sync/flush i timeout; wynik bieżącego flush niedostępny | `finish_rc=0`, 120 pakietów w P10.1 | przerwanie uniemożliwia ocenę Intel flush/finalizacji |
| Przekazanie powierzchni | dekodowanie sprzętowe; próba direct VP output zawiodła i użyto CopyResource fallback wg logu | P10.1 raportuje zero_copy_decode=1, zero_copy_encode=1 | nie twierdzimy, że Intel tu eliminuje wszystkie kopie |
| Podgląd | GPU final-frame tap 960x540, próbki wg czasu | post-composite GPU tap 960x540, co 15 klatek | obydwa działają, ale częstotliwości tej próby się różniły |
| Pierwsza klatka | gotowe dane HUD `DATA_REUSED`, etapy inicjalizacji i przygotowanie workerów | te same przygotowane dane i własna inicjalizacja/probe, P10.1 8,38 s od Start | brak powtarzalnego testu o równych warunkach; nie dowodzi rozwiązania opóźnień |
| Audio i finalizacja | kod ma LIVE MUX, lecz bieg przerwany przed normalnym końcem | P10.1 LIVE MUX AAC, 120 klatek i poprawna finalizacja | porównanie końcowe nie zostało wykonane |

## Wnioski i następne kroki

Nie ustalono, czy Intel Native jest szybszy, ani przyczyny ewentualnej różnicy. Generic już używa D3D11VA/QSV, ograniczonych workerów HUD, przygotowanych danych, GPU podglądu i LIVE MUX; nie należy projektować tych elementów od zera. Intel ma istniejący planista MultiRect, API aktualizacji regionów, DirectSHM, cache przygotowanej telemetrii oraz kontrolowane kolejki i diagnostykę flush. Generic wykonał w P10.1 pełne przesłanie 3,98 GB HUD, co wskazuje wiarygodny kandydat do analizy przepustowości, lecz sam rozmiar i 801,8 ms sumarycznego natywnego HUD uploadu nie dowodzą, że jest dominującym wąskim gardłem ani ile czasu Pillow kosztuje osobno. Intel nie wykazał wyeliminowania wszystkich kopii na tym GPU.

Maksymalnie dwa działania:

1. Przy następnym osobno zleconym pomiarze zabezpieczyć limit `TELEM_MAX_FRAMES=120` i sprawdzić log/wyjściowy licznik, wyrównać cache, layout, obciążenie i częstotliwość podglądu, zmierzyć od Start do pierwszego pakietu oraz steady i finalizację. Bez tego nie stawiać tez o przewadze FPS.
2. Po potwierdzeniu zgodności źródeł i API porównać istniejący Intel `PaintBoundsTracker`/MultiRect z Generic oraz jego istniejącą polityką regionów; ocenić przeniesienie sprawdzonych zasad aktualizacji starych/nowych obszarów i DirectSHM tylko przy zachowaniu Z-order, przezroczystości, map i fallbacku. Zmierzyć Pillow i rzeczywisty upload osobno przed zmianą.

## Procesy i artefakty

Proces testu 12336 oraz zarejestrowani potomkowie 21276, 18636, 12060, 12004 zakończeni. Nie uruchomiono żadnego innego eksportu. Pozostawiono nieukończony plik częściowy, `run.log`, `export.log`, `dll_exports.txt`, podgląd oraz kopię skryptu w katalogu testowym; logi mogą zawierać prywatne lokalizacje. Sprawdzenie FFprobe kod 0 odczytuje częściowy plik, nie zmienia statusu próby. Żadnych operacji Git ani zmian w źródłach aplikacji, DLL, FFmpeg lub sterownikach.

