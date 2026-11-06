# P0 — Esri: HUD_READY i finalizacja FFmpeg

Data: 2026-11-03. **Status PARTIAL**: cztery wymagane eksporty krótkiej pary przeszły po poprawkach, ale dokładna przyczyna rozbieżności GPS oraz zbędne ponowne przygotowanie preview nie zostały usunięte, a pełna chronologia wszystkich 7 etapów HUD nie została zebrana. Nie uznawać SmartSync za zweryfikowany.

## Przyczyny

**Intel HUD_NOT_READY.** Odtworzono na 60 klatkach: proces exit 0, ale JSON `success=false`; mapa generacji 1 była READY 74/74, następnie zmiana rozmiaru preview z 959 do 119 px zmieniła bucket i rozpoczęła generację 2 (preview zoom 12→9, eksport zoom 14, 49 kafelków eksportowych bez braków). Gate eksportu potwierdził model HUD 5649 klatek, lecz `prepared_intel_hud_data()` odrzucił go jako inną synchronizację. Instrumentacja porównania wykazała wartości przygotowania `(offset=0.0, method='none')`, a żądania eksportu `(offset=brak, method=brak)`. Istniejąca logika zależności modelu interpretuje brak jako 0.0/none; porównanie kandydata porównywało surowe wartości. Znormalizowano wyłącznie wartości domyślne, bez obchodzenia zgodności dla rzeczywiście różnych offsetów i metod. Test jednostkowy potwierdza przyjęcie brak/0 oraz odrzucenie offsetu 4 i metody manual. Po zmianie log pokazuje DATA_REUSED i gotowy model; cztery rzeczywiste eksporty przeszły.

Ponowne żądanie preview wynika z `set_preview_target_size` po zmianie fizycznej szerokości okna i przekroczeniu bucketu zoomu. Nadal występuje — nie wyłączano go i nie usuwano bramek gotowości, ponieważ ma też dostarczyć kafelki nowemu rozmiarowi podglądu; brak dowodu bezpiecznego pominięcia. Nie zebrano pełnej chronologii wszystkich 7 etapów ani nie zweryfikowano wszystkich możliwych zmian geometrii w trakcie eksportu. Obserwowane zgłoszenie HUD_NOT_READY miało bezpośrednią przyczynę w porównaniu wartości synchronizacji, a nie dowiedziono, że sama mapa unieważniała dane HUD.

**CPU FFmpeg exit 1.** Odtworzono 60 klatek: po normalnym EOF i zamknięciu stdin wywoływano `_stop_ffmpeg_process` — funkcję anulowania z 10-sekundowym limitem — która wysłała terminate nadal finalizującemu FFmpeg; log `[RenderCancel] terminate` po 10,043 s i rc=1. Komunikaty EOF rawvideo były następstwem zamknięcia potoku, nie dowodem pierwszego błędu dekodera. W trybie normalnego zakończenia kod teraz oczekuje na wyjście FFmpeg, przy prawdziwym żądaniu anulowania zachowuje ograniczony stop/kill. Proces nie jest uznawany za sukces przed kodem 0 i walidacją. Ryzyko: przy zawieszonym FFmpeg normalne oczekiwanie wymaga anulowania przez użytkownika; nie dodano arbitralnego limitu finalizacji.

Przykładowe rzeczywiście przechwycone argumenty FFmpeg CPU dla 300 klatek, ścieżki zamaskowane: `<FFMPEG> -y -noautorotate -i <SOURCE_MP4> -f rawvideo -pix_fmt rgba -s 3840x2160 -r 30000/1001 -i pipe:0 -filter_complex '[0:v]null[base];[1:v]setpts=PTS-STARTPTS[ov];[base][ov]overlay=0:0:shortest=1:format=yuv420p10[vtemp]' -map '[vtemp]' -map '0:a?' -map_metadata -1 -metadata:s:v:0 rotate=180 -c:v libx265 -preset faster -b:v 40000k -profile:v main10 -pix_fmt yuv420p10le -color_primaries bt2020 -color_trc arib-std-b67 -colorspace bt2020nc -color_range pc -c:a copy -frames:v 300 -t 10.010000000 <OUTPUT_MP4> -progress pipe:1 -nostats -loglevel verbose`. To przechwycenie działającego procesu 300 klatek po zmianie; pełny stderr reprodukcji 60 jest w prywatnym logu. Audio pochodzi bezpośrednio z wejściowego MP4, `-c:a copy`, bez pliku pośredniego.

**Kod harnessu.** Handler błędu dotychczas zamykał okno bez ustawienia błędnego kodu procesu i serializował JSON bez `default=str`, co przy diagnostyce datetime powodowało wyjątek. Zmieniono jedynie handler Intel/CPU na JSON `default=str` oraz exit 1 po zamknięciu. Wstrzyknięta awaria `--fail-native-init`: proces exit 1, JSON `success=false`.

## Walidacja rzeczywistego eksportu

Pary bez zmian; krótkie testy 60 ukończono przed 300 dla danego backendu. `--wait-prepared`, izolowany profil/cache, `--offline-after-ready`:

| Próba | Proces / JSON | Klatki | FPS efektywny | HEVC / AAC | ffprobe, pierwsza i ostatnia klatka |
|---|---|---:|---:|---|---|
| Intel 60 | 0 / success=true | 60 | 9,67 | tak / tak | 0 / 0 / 0 |
| CPU 60 | 0 / success=true | 60 | 1,98 | tak / tak | 0 / 0 / 0 |
| Intel 300 | 0 / success=true | 300 | 20,90 | tak / tak | 0 / 0 / 0 |
| CPU 300 | 0 / success=true | 300 | 2,22 | tak / tak | 0 / 0 / 0 |

Wszystkie cztery pliki mają rotację -180° w macierzy, HEVC 3840×2160 i AAC; pierwsza i końcowa klatka zdekodowane niezależnym FFmpeg. Obejrzane klatki Intel i CPU po autoobrocie przedstawiają prawidłowo ustawiony obraz, mapę Esri z trasą i atrybucją oraz HUD. Jest to kontrola pojedynczych klatek, nie pełna wizualna analiza całego wideo. Harness zgłosił 0 network_attempts / violations, a offline guard był aktywny. CPU używa powyższej komendy z oryginalnym audio jako wejściem w tym samym procesie FFmpeg; Intel zachowuje swoją istniejącą ścieżkę live mux. Kontenery i strumienie potwierdzone `ffprobe`. Pełny niezależny audyt binarnej identyczności wszystkich pakietów audio nie był wykonany.

## FIT / SmartSync

Czas: krótki MP4 startuje 13:55:12 UTC, FIT 13:55:08 UTC, zakres czasowy filmu mieści się w FIT. Pozycja: SmartSync odrzucił próbę wyrównania: 87/87, mediana 624,2 m, p90 688,9 m, baseline i kandydat 0 s. W logu mapa wybiera FIT (1599 pozycji); osobny GoPro GPMF ma 1878 pozycji i inne zakresy współrzędnych. To dowód niezgodności/niepewności źródeł przy testowanym dopasowaniu, nie dowód, które urządzenie się myli ani dowód właściwego przesunięcia. Nie zamieniano ani nie zmieniano źródeł; osobne rozpoznanie GPS/SmartSync pozostaje potrzebne.

## Zmiany, regresja i bezpieczeństwo

Zmienione: `src/ffmpeg/intel_native_exporter.py`, `src/ffmpeg/streaming.py`, `src/gui/qt/application.py`, nowy `tests/test_esri_export_p0.py`. Kopie pierwotnych trzech plików w `Raporty/ESRI_EXPORT_P0_BACKUP_20261103/`. GPU DLL i natywne renderery bez zmian; schemat/cache Esri i RAM LRU bez zmian. Testy celowane `test_esri_export_p0.py`, `test_intel_runtime_capabilities.py`, `test_render_cancel_process_lifecycle.py`: **15 passed, exit 0**. Pakiet map/cache: **158 passed in 12,38 s, exit 0**, izolowany profil/cache i strażnicy SQLite/Credential Manager. Rzeczywista baza read-only: integrity ok, aktywne 93 / legacy 4433, porównanie obu tabel z prywatną kopią: 0 różnic w obie strony.

Nie usuwano wcześniejszych częściowych MP4. Surowe wyniki i logi (mogą zawierać prywatne dane projektu) w `C:\Users\MALCER~1\AppData\Local\Temp\esri_real_world_70d78992be434ca59a38e72ee236d789`. Repozytorium Git jest niedostępne: status/branch/HEAD exit 1 z powodu nieprawidłowego `.git`; nie używano destrukcyjnych operacji Git ani worktree.

