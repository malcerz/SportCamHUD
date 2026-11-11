# Walidacja wizualna GPMF-only — PARTIAL

Materiał K:\GoPro\2026-11-06\GX010422.MP4, 451,684567 s (07:31,685). Sam plik nie odpowiada osi 28:37 ani pozycji 07:37 ze zrzutu. Użyto wskazanego pliku, bez FIT i GPX, z kopią presetu GPMF. Uruchomiono okno Qt i kontroler bezpośrednio z kodu źródłowego, z izolowanymi APPDATA/LOCALAPPDATA. Obrazy podglądu to QImage z produkcyjnego NvidiaNativePreviewRenderer na stanach przygotowanych przez kontroler. Nie są zrzutami interaktywnego seek w GUI.

## Wynik wskaźników

- **Prędkość PASS na badanym klipie.** Gauge faktycznie narysowany. Ścieżka zapasowa odczytała 4511 rekordów GPS9 z fix=3 i użyła wcześniejszej poprawki 2D. W podglądzie 899 widać 11,6 km/h, w Generic ok. 3 s 0,2 km/h, w NVIDIA na końcowym odcinku 2,7 km/h. Natywny parser GPMF na tym pliku przeszedł do fallbacku. W źródle gpmf_bindings.cpp niezależna ścieżka nadal preferuje 3D, więc nie potwierdzono 2D poza parserem użytym w próbie.
- **Wysokość PASS na badanym klipie.** Bar faktycznie narysowany, w podglądzie 899 92 m, w Generic ok. 3 s 101 m, w NVIDIA w badanej klatce 68 m. Przy pierwszej klatce, przed początkiem GPS9, provider zwracał brak wysokości, a Generic pokazał placeholder.
- **Kompas FAIL dla NVIDIA z aktywną mapą.** W klatce 899 Hybrid 35,21°, Track-Up 49,05°, natywny HUD faktycznie pokazuje 049°. Po wyłączeniu mapy adapter przekazuje 35,21° i renderuje kompas. Mapa bez kompasu zachowuje 49,05°. Przy klatce 13187 Hybrid brak wartości, lecz ABI NVIDIA nadal otrzymuje 159,28° z mapy. Generic ok. 3 s pokazuje 344°, zgodnie z kursem Hybrid ok. 344,19°, podczas gdy NVIDIA przy tej samej klatce dostaje 34,01° z mapy. Potwierdzono przyczynę w ścieżce ABI/renderera. Nie opracowano ani nie wdrożono rozdzielenia kursów. W próbie kalibracja rozpoczęła się dokładnie 30 s po stabilnym fixie.

Oba wskaźniki liczbowe są poprawnie tworzone i rysowane na tym materiale przy jawnym source=gpmf. Oryginalnego braku widoczności na osi 28:37 nie odtworzono. Nie sprawdzono przełączania FIT → GPMF w aktywnym GUI. Mapę widocznie narysowano w obu eksportach.

| Klatka | UTC | Provider km/h | Provider m | Hybrid | Map heading |
|---:|---|---:|---:|---:|---:|
| 0 | 14:43:03.333 | 0,000 | brak | brak | brak |
| 90 | 14:43:06.336 | 0,166 | 100,753 | 344,193° | 34,011° |
| 899 | 14:43:33.330 | 11,577 | 91,820 | 35,210° | 49,051° |
| 5395 | 14:46:03.346 | 18,041 | 72,468 | 220,303° | 219,137° |
| 13187 | 14:50:23.340 | 4,741 | 71,559 | brak | 159,284° |
| 13277 | 14:50:26.343 | 4,607 | 68,556 | brak | 173,729° |

Przykłady źródłowe GPS9 z wcześniejszego odczytu: 14:43:04 UTC, 0,7416 km/h i 103,748 m; 14:50:35 UTC, 7,0848 km/h i 66,060 m. To próbki na innych timestampach niż tabela, więc nie stanowią pary próbka–klatka. Wartości providera odpowiadają odczytowi z natywnej struktury dla tych samych klatek, z dokładnością float. Szczegóły w gui_modes.log.

## Eksport i artefakty

Oba przebiegi kanonicznej kolejki zakończone done. Enqueue, run i ffprobe rc=0, po 120 pakietów wideo HEVC Main10/HLG i AAC LC. Logi potwierdzają audio=copy w LIVE MUX. NVIDIA od klatki 13200, Generic od 0, ponieważ jego ścieżka ignoruje start_frame harnessu. Przez różne odcinki porównanie dwóch eksportów na identycznym przedziale pozostaje otwarte. Klucz katalogu J:\pip\tmp\gpmf-visual-9r_p_h3s.

- preview_899.png, preview_5395.png, preview_13187.png, preview_13277.png — obrazy HUD z produkcyjnego renderera.
- compass_only_899.png i map_only_899.png — dwa dodatkowe tryby.
- nv_13200.png, generic_13200.png (pierwsza klatka Generic, mimo nazwy), generic_90.png — klatki z MP4.
- nv_visual i generic_visual — out_1.mp4, logi kolejki i ffprobe.json.

Pierwsza próba skryptu GUI miała błąd startu potomka Windows bez osłony main i została zakończona wraz z potomkiem. Dwie poprawione próby zakończyły się rc=0. Końcowa kontrola nie wykazała procesów testowych związanych z katalogiem.

Zmieniono wyłącznie niniejszy raport w repozytorium w tym przebiegu. Dowody dotyczą wcześniejszych zmian. Nie powtórzono prób FIT, fix=0, interaktywnego seek ani testu ISO/SHUT. Różnicę ISO/SHUT o 1 ms odnotowano już w poprzednich raportach, a jej przyczyna pozostaje odrębna od potwierdzonego konfliktu kursów.
