# Generic Intel P10.1 — rzeczywisty eksport QSV Main10

**STATUS: PASS — jeden ograniczony eksport 120 klatek ukończony i niezależnie zweryfikowany.** FPS z osobno instrumentowanej fazy drain nie był dostępny; podane niżej liczby mają jawnie określone zakresy. Pełna poprawność wszystkich wskaźników i synchronizacja odsłuchowa wykraczają poza ten krótki test.

## Sposób testu

- Surface Laptop 5; Intel Core i7-1265U, Iris Xe, sterownik 32.0.101.7085; aplikacja `C:\_DEV\SportCamHUD`, Python 3.14.7. Dane wersji jak w raporcie P10.0; katalog bez `.git`. Produkcyjna `runtime/generic/bin/telem_d3d11_generic.dll` ABI 2, SHA-256 po teście `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`.
- Źródło: `C:\GoPro\2026-11-02\GX010418.MP4`, 3840x2160 HEVC Main10 HLG 30000/1001, AAC, GPMF. Bez FIT/GPX; snapshot kolejki `fit_path=`. Auto-wybór aktywności wyłączony tylko w procesie testowym. Z GPMF wykryto 1878 punktów; hybrydowa kalibracja kompasu raportuje niewystarczające dane, więc jego dokładność nie została potwierdzona.
- Poza katalogiem aplikacji powstał `C:\_DEV\P10_1_Intel_QSV_20261120\p10_queue_probe.py`, adaptacja lokalnego istniejącego `cut_export_probe.py` z testowego pakietu: wskazuje produkcyjny ROOT, izoluje konfigurację i katalog użytkownika, nie wybiera FIT, włącza podgląd, wybiera BALANCED, monitoruje podgląd i przechwytuje wyłącznie parametry wejściowe prawdziwej `_start_render`, ustawiając twardo start_frame=0/max_frames=120. Mechanizmy AppController, rzeczywiste okno, kolejka, worker, QSV i mux nie są mockowane. Pojedyncze zadanie dodano przyciskiem kolejki i uruchomiono przez jej Start. Skrypt odmawia nadpisania istniejącego pliku wyjściowego.
- Zmienne tylko procesu: `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `TELEM_GENERIC_ADAPTER=Intel`, `TELEM_CONFIG_DIR=<test>\config`, `TELEM_GENERIC_STATS_JSON=<test>\generic_stats.json`. Bez override DLL i bez GPU HUD. Przy testowaniu użytkownik nie miał roli administratora. Źródeł aplikacji, bibliotek, FFmpeg, profili ani sterowników nie zmieniano.
- Wywołanie (po przygotowaniu nowego pustego katalogu testowego i skopiowaniu `def_layout.json` do jego `config`): `python\python.exe -u -s -E -B <test>\p10_queue_probe.py queue generic <test>\export.mp4 <test>\result.json [] C:\GoPro\2026-11-02\GX010418.MP4 --userdata <test>\userdata --start-frame 0 --max-frames 120 --timeout 300` z ustawionymi powyżej zmiennymi. Harness sprawdza równość max_frames=120.

## Wybór i wynik

- `actual_backend=generic_d3d11`; `actual_encoder=hevc_qsv`; `actual_adapter=Intel(R) Iris(R) Xe Graphics`, adapter 0, LUID `00000000:0000c9fa`; `actual_renderer=CPU_PILLOW_RGBA` (kompozycja `GENERIC_D3D11_SHADER`); `actual_profile=balanced`, preset QSV medium / target usage 4. `fallback_reason=none`, CPU fallback zabroniony.
- Żądane VBR 40000 kb/s, zaakceptowane 40000 target / 50000 max / 80000 kbit buffer. Rzeczywisty bitrate strumienia wideo wg ffprobe **42,744 Mb/s** dla tego krótkiego fragmentu; kontener **43,007 Mb/s**. Różnica od wartości docelowej jest zgodna z pomiarem krótkiej próby VBR, a nie dowodem stałego bitrate.
- Queue snapshot potwierdza `encoder=generic`, `quality=BALANCED`, `bitrate=40M`, `preview=True`; po zakończeniu `job_status=done`, `errors=[]`, harness exit **0**, `finish_rc=0`, decode=120, encode=120, packets=120. Plik `C:\_DEV\P10_1_Intel_QSV_20261120\export.mp4`, 21 525 069 bajtów, 4,004 s, został wypromowany po walidacji.
- Ostrzeżenie `encoder option look_ahead=0 -> REJECTED` wystąpiło, ale otwarcie QSV, wszystkie klatki, finalizacja i dekodowanie się powiodły. W tej próbie nie wykazało rzeczywistej awarii. Sondowanie AV1 przy uruchomieniu zgłosiło brak obsługi; dotyczy osobnej automatycznej sondy, nie HEVC eksportu.

## Wydajność i podgląd

- Od przycisku Start kolejki 13:28:00.2282 do zakończenia pierwszego `tg_pipeline_step` oznaczonego przez aplikację jako pierwsza zakodowana klatka 13:28:08.6083: **8,380 s**, obliczone z zegara ściennego logu i `encode_window_epoch`. Jest to pomiar startu kolejki, wraz z przygotowaniem; nie mylić z wewnętrznym `t_first_encoded_ms=4365,7 ms` ani `first frame ... 3804,6 ms after pipeline creation`.
- `steady_fps=25,13` przy 120 klatkach, według logiki aplikacji (119 odstępów pomiędzy pierwszym a ostatnim stepem); pomiar w oknie około 4,736 s. Prędkość sesji kolejki 120/14,0 = **8,57 FPS** (czas harnessu od Start do zakończenia). Końcowy wpis progress eksportu podaje **16,0 FPS** przy 7,5 s; to licznik postępu, nie osobny FPS fazy drain. Osobny FPS drain nie został wyeksponowany ani niezależnie zmierzony, a `RENDER DONE fps=0.0` jest mylącym polem podsumowania.
- Podgląd post-composite 960x540 co 15 klatek: dostarczono 8/8 klatek o indeksach 0,15,30,45,60,75,90,105, zero błędów/callback errors/dropped_busy. UI zwróciło niepusty obraz w 20 z 52 próbek podczas renderowania. `export_preview.png` i `output_frame_2s.png` obejrzano: widoczne wskaźniki, mapa, kompas i obraz prawidłowo zorientowany. To weryfikacja wizualna reprezentatywnych klatek, nie pełny audyt dokładności wszystkich wartości HUD.
- Intel Level Zero Package (SoC/RAPL), bez administratora: 25 próbek, średnia 14,93 W, maksimum 19,26 W, 0,054 Wh. To moc pakietu SoC, nie osobna moc GPU. Wykorzystanie CPU/GPU nie było instrumentowane.

## FFprobe, FFmpeg i audio

- FFprobe exit 0; `Main 10`, `yuv420p10le`, `bt2020`, `bt2020nc`, `arib-std-b67` (HLG), range pc, 3840x2160; 120 odczytanych klatek. AAC LC 48 kHz stereo obecne. FFmpeg `-xerror` dekodował całe 4 s wideo i audio do null, exit 0, pusty log błędów.
- Wideo start PTS=0, czas 4,004 s; audio start PTS=0, czas 3,989333 s, różnica końca **−14,667 ms**. Wszystkie 120 pakietów wideo i 187 audio mają PTS/DTS; w obu strumieniach DTS ściśle rośnie, PTS rośnie i jest równe DTS. Wideo 0…3,970633 s, audio 0…3,968 s.
- LIVE MUX pobiera AAC bezpośrednio z oryginalnego MP4 (`-map 1:a:0? -c:a copy`), bez pośredniego wydzielenia audio. Odczyt PCM pierwszych 3,9 s obu plików dał identyczny SHA-256 `28c78cf193ccf5f51ce6ab005afee8a6681d0c44a46dca5028c8a9e5ee34f1df`; wskazuje zgodność treści i początku audio. Metadane czasu nie zastępują odsłuchu i kontroli synchronizacji ust/wydarzeń.
- Display matrix źródła i wyniku `rotation=-180`; kod zgłasza zachowanie rotacji w kontenerze i bez fizycznej podwójnej rotacji. Zweryfikowana wizualnie klatka wyjściowa jest ustawiona prawidłowo.

## Artefakty i procesy

`C:\_DEV\P10_1_Intel_QSV_20261120\` zawiera `run.log`, `export.log`, `result.json`, `generic_stats.json`, `ffprobe.json`, `input_ffprobe.json`, `packets.json`, `validation_summary.json`, `decode_errors.txt`, obrazy i wyjściowy MP4. Logi mogą zawierać prywatne ścieżki i lokalizacje. Proces harnessu 18608 i zarejestrowane procesy potomne 12752,11712,20956,19584 nie istnieją po teście; GUI shutdown complete, rejestr procesów pusty, brak `*.tmp.mp4` w katalogu testowym. Nie wykonano dalszego eksportu.
