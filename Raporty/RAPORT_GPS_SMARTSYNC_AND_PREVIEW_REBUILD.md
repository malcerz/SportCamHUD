# GPS / SmartSync i przebudowa preview

Data: 2026-11-03. **Status PARTIAL**: znaleziono i naprawiono użycie punktów GoPro bez fixu w automatycznym wyrównaniu; nie wdrożono skutecznej optymalizacji preview, ponieważ sprawdzony debounce nie rozwiązał obserwowanego przypadku.

## Diagnoza GPS

Użyto dokładnie wskazanych par, bez zamiany i modyfikowania plików. Analiza agreguje odległości; pełnych współrzędnych ani tras nie umieszczono w raporcie. Czasy są UTC. Pozycje FIT przeliczane są `semicircles × 180 / 2^31`; porównanie pierwszej wartości z niezależnym fitparse dało różnicę 0 stopni dla obu osi w obu parach. GPMF GPS9 przechowuje skalowane szerokość/długość w stopniach oraz czas GPS; dekoder dzieli przez skalę SCAL. Dane są porównywane jako geograficzne stopnie, odległość haversine; nie znaleziono dowodu błędu skalowania. Dokumentacja GoPro opisuje GPS9 i fix 0 / 2D / 3D oraz status bez locka: [GoPro GPMF parser documentation](https://github.com/gopro/gpmf-parser/blob/main/docs/README.md).

Porównanie używało UTC, interpolacji liniowej między sąsiednimi rekordami FIT, z pominięciem odstępów FIT ponad 5 s. Offset to liczba sekund dodawana do czasu FIT; liczba porównanych próbek zmienia się na krawędziach przy dużym przesunięciu, więc same mediany między offsetami nie są idealnie porównywalne.

| Para / offset | Liczba porównań | Mediana | P90 |
|---|---:|---:|---:|
| Krótka / −10 s | 423 | 624,1 m | 730,4 m |
| Krótka / 0 s | 423 | 624,3 m | 692,2 m |
| Krótka / +4 s | 419 | 624,3 m | 684,6 m |
| Krótka / +30 s | 332 | 613,2 m | 659,4 m |
| Długa / −4 s | 502 | 34,5 m | 52,5 m |
| Długa / 0 s | 503 | 12,5 m | 19,1 m |
| Długa / +4 s | 505 | 11,5 m | 16,8 m |
| Długa / +10 s | 507 | 44,8 m | 67,4 m |

Krótki GoPro: 1878/1878 punktów GPS9 ma `fix=0`, żaden nie ma potwierdzonego locka. Pierwszy ważny punkt FIT pojawia się około 59 s po pierwszym czasie GoPro; odpowiedni czas nagrania startuje ok. 4 s po pierwszym rekordzie FIT, nie jest to dowód offsetu. Próbki bez fixu mają w oknach 80–140 s zerowe przemieszczenie GoPro podczas ruchu FIT, ze skokami rzędu 716 m i 840 m na granicach; pod koniec wspólnego fragmentu mediana różnicy spada do ok. 9–38 m. To silne dane wskazujące na niewiarygodne, zatrzymane/skaczące pozycje kamery bez fixu jako przyczynę wcześniejszej mediany 624 m, nie stałą różnicę układu ani potwierdzony błąd zegara. Faktyczna przyczyna braku locka i fizyczna poprawność pojedynczych pozycji nie są niezależnie znane. Nie można na ich podstawie potwierdzić przestrzennej zgodności krótkiej pary ani wyznaczyć offsetu 4 s.

Długi GoPro: 16 916 punktów, z czego 639 no-fix odrzucono i 16 277 z fix 2D/3D pozostawiono. SmartSync na przefiltrowanych danych wyznaczył +2,2 s, 121/121 dopasowań, mediana 2,57 m, P90 4,63 m. To wskazuje na zbieżne ślady dla długiego filmu; nie stanowi kalibracji zegara wszystkich urządzeń. Dla krótkiego filmu filtr odrzuca 1878, pozostawia 0 i nie wykonuje przestrzennej korekty; zachowany fallback według czasu nie oznacza potwierdzenia pozycji. Dane FIT zawierają 1599 punktów GPS przy 1664 odczytanych rekordach krótkiego FIT i 1713 GPS przy 1762 rekordach długiego FIT. Filtr mapowy `validated_track` wcześniej nie odrzucał tych ~624 m punktów, bo jego próg odłączenia to >5 km; mapa przy dostępnym FIT nadal używa FIT. Początkowa analiza diagnostyczna lokalnym skryptem błędnie użyła hostowej strefy dla naive UTC; błąd skryptu poprawiono przed wynikami tabeli. Oryginalnych materiałów nie zmieniano.

### Zmiana SmartSync

`src/telemetry_extract.py`: opcjonalny `require_valid_fix` odrzuca jawny fix inny niż 2 lub 3 tylko na życzenie; rekordy bez pola fix zachowują historyczną zgodność. `src/gui/telemetry_manager.py`: FIT/GPX SmartSync wykorzystuje ten filtr tylko dla standardowego ekstraktora i dostępnych surowych rekordów kamery; istniejący ślad mapy nie jest zmieniany. Dodano diagnostykę liczby punktów oraz poprawiono opis fallbacku, aby nie mylił braku przestrzennego dopasowania z brakiem pokrycia czasowego. Ręczny offset i zapisane offsety nie były modyfikowane. Ograniczenie: rekordy bez informacji o fix pozostają dopuszczalne, ich jakość nie jest potwierdzona. Kopie źródeł: `Raporty/GPS_SMARTSYNC_PREVIEW_BACKUP_20261103/`.

## Preview

`set_preview_target_size` widzi fizyczną zmianę geometrii kontrolki z ok. 553×311 na 85×48 i z powrotem podczas sekwencji eksportu w uruchomieniu Qt offscreen. Bucket konsumenta przechodzi z 959 na 119 i z powrotem, co planuje preview zoom 12→9→12, przy niezmienionym eksporcie zoom 14. Powoduje kolejne generacje przygotowania; w logu generacja 1 była READY 74/74, generacje 2 i 3 wywołano przez `preview_zoom_bucket`. Wcześniejsze HUD_NOT_READY wynikało z niezgodności domyślnych wartości synchronizacji; nie dowiedziono, że sama zmiana preview uszkadza model eksportowy.

Wypróbowano debounce 250 ms: test sztucznych szybkich zmian przechodził, ale kanoniczny realny harness nadal wykonał obie generacje, bo geometria pośrednia utrzymywała się dłużej. Zmianę wycofano; plik preview jest bajtowo identyczny z kopią. Nie zastosowano arbitralnego dłuższego opóźnienia ani nie zablokowano rzeczywistych zmian rozmiaru. Źródło samego przestawienia geometrii na poziomie Qt oraz niezależne sygnatury preview/export wymagają dalszej diagnostyki; optymalizacja **NOT COMPLETED**.

## Walidacja

- Kanoniczny `--test-intel-export`, krótka para, 60 klatek, izolowane ustawienia/cache i offline-after-ready: **exit 0, success=true, 60 klatek, 9,13 fps**, mapa READY 74/74, 0 ponownych pobrań, kontrakt 0 network_attempts/violations. `ffprobe`: HEVC + AAC, 60 klatek, display rotation −180°, exit 0. Obejrzana jedna klatka: mapa Esri, trasa, atrybucja i HUD widoczne, orientacja po odczycie poprawna. To nie jest analiza wszystkich klatek ani niezależny audyt wszystkich pakietów audio; brak przedekodowanego pliku audio. Przed ostatnią kosmetyczną poprawką tekstu logu fallbacku wykonano ten sam eksport na tej samej funkcjonalnej wersji.
- Testy dodatkowe (nowy filtr, SmartSync, ręczne/zapisane offsety, GPS priority, geometria preview oraz 15 wcześniejszych testów eksportowych): **73 passed, exit 0**. Pierwsza próba runnera miała 72 PASS/1 FAIL, ponieważ runner nie miał `if __name__ == '__main__'` dla Windows spawn; poprawiono tylko prywatny runner i ponowiono pomyślnie.
- Kanoniczny pakiet Esri/map/cache: **158 passed in 13,28 s, exit 0**, oddzielny profil/cache, strażnik produkcyjnej SQLite oraz blokada zmian Credential Manager. Po testach baza produkcyjna read-only: integrity ok; 93 aktywne i 4433 legacy, porównanie ze zweryfikowaną kopią w obie strony: 0 różnic.

Zmienione pliki: `src/telemetry_extract.py`, `src/gui/telemetry_manager.py`, nowy `tests/test_gps_smartsync_preview_fix.py`. Brak zmian DLL, rendererów GPU, cache SQLite, RAM LRU, źródła GPS mapy i live mux; brak worktree i destrukcyjnych poleceń Git. Status Git/branch/HEAD niedostępne: nieprawidłowy wskaźnik `.git` (exit 1). Surowe analizy i artefakty są w prywatnym katalogu tymczasowym zadania, poza repo; mogą zawierać dane lokalizacyjne.

