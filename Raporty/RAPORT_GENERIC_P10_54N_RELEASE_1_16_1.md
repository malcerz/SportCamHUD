# SportCamHUD 1.16.1 · P10.54N

Data wydania **1 grudnia 2026**, stanowisko **AMD Ryzen 7 7730U z Radeon Graphics**.

## Publikacja

- Wejściowy fast-forward `5be62bc` → `587548afa12b67e88f125ec51c75f70e6913ef18`. Commit wydania na `main` to `86f926c079d140c8e32f1e266e6a8f9d57c0c175`.
- Przed aktualizacją wykonano kopię ustawień Roaming i Local, layoutu, presetów, kolejki, diffu binarnego, indeksu i plików nieśledzonych. Porównano hashe oryginalnego layoutu i kolejki z kopiami.
- Skompletowano wymagany runtime bez przebudowy DLL lub PYD. NVIDIA Modern `406a4099` i Pascal `6adff5fe`. Użyto Pythona 3.14.7 x64.
- Zbudowano ZIP i SFX istniejącymi narzędziami, zweryfikowano integralność ZIP i osadzonego payloadu. Weryfikator dystrybucji sprawdził 25 wpisów runtime i 30 importów natywnych. Intel Native załadował się poprawnie. Manifest wymienia trzy nieobowiązkowe biblioteki AMD/Intel pominięte w dystrybucji.
- Opublikowano regularne wydanie z tagiem `portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175`. Ponownie pobrano wszystkie pięć artefaktów przez uwierzytelniony GitHub API i zweryfikowano rozmiary i SHA-256. Bezpośrednie linki wymagają dostępu do prywatnego repozytorium. Wcześniejsze wydania pozostały dostępne. [GitHub Release](https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175)

| Artefakt | Bajty | SHA-256 |
| --- | ---: | --- |
| [ZIP portable](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175/SportCamHUD-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175-win64-portable.zip) | 681 283 497 | `99e7d185de62d3820c09c2768f25751605d1b1bcc79714114d0634fc7663b420` |
| [EXE Windows x64](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175/SportCamHUD-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175-win64.exe) | 681 483 201 | `4eea15eadec020d2db2c340a0e08b6c2b2f3c9734ad4aa05a2db3fc9b260cdf6` |
| [Suma ZIP](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175/SportCamHUD-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175-win64-portable.zip.sha256) | 146 | `8b6b285b73131efba97dc80719f5add856384a33beb750a32eab6e01d70023c9` |
| [Suma EXE](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175/SportCamHUD-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175-win64.exe.sha256) | 136 | `ea9a9de9df09880b9d77ce7d182cba9f2374c17aa1071d6ff0dd266fe81c3176` |
| [Manifest portable](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.16.1-86f926c079d140c8e32f1e266e6a8f9d57c0c175/portable_manifest.json) | 895 462 | `3bcb78d1f3c81dee9c21005e87b583681294f8dc5a70f71014e250b96b4ddc30` |

## Cichy EXE i aktualizacja 1.16 → 1.16.1

- Czysty i ponowny start otworzyły GUI z kodem wyjścia 0. Zewnętrznie przechwycono po 0 bajtów stdout i stderr. Monitor nie zaobserwował okien konsoli. Przy drugim starcie hash pakietu i znacznik instalacji wskazały ten sam build, a launcher pominął ekstrakcję.
- SFX zweryfikował 7054 pliki po rozpakowaniu, w tym 445 względem manifestu i 6609 względem rekordu ekstrakcji. Brak plików brakujących, niezgodnych i tymczasowych.
- Kontrolowany start Pythona z SFX sprawdził zapisy Python stdout, stderr i natywnego CRT. Dodatkowy Python i worker multiprocessing zgłosiły GetConsoleWindow = 0. Worker zakończył się kodem 0. FFmpeg zakończył się kodem 0, a wynik FFprobe pozostał dostępny przez potok.
- Podczas rzeczywistego eksportu AMD Native z EXE weryfikator zarejestrował procesy conhost.exe, ffmpeg.exe, ffprobe.exe, powershell.exe, python.exe, zero nowych okien konsoli i 0 bajtów stdout/stderr. Eksport i worker zamknęły się z kodem 0.
- Aktualizacja rzeczywistego SFX 1.16 `1.16-5be62bc-70c9020ce870329f` do `1.16.1-86f926c-99e7d185de62d382` zachowała identyczne bajtowo zmodyfikowany layout, zmodyfikowany preset, preferencje i kolejkę Roaming. Weryfikacja zakończyła się kodem 0.
- Konsolowa diagnostyka pozostaje dostępna przez uruchomienie deweloperskie i kanoniczne harnessy. Krytyczny błąd startu EXE nadal ma ścieżkę komunikatu GUI.

## Eksport i logowanie

Próby uruchomiono kanonicznym harnessem GUI na izolowanych profilach i kopii materiału z BENCHMARKS.md. Oba wyniki miały 60 klatek HEVC Main10 3840 × 2160, BT.2020 HLG, pełny zakres. FFmpeg w pełni zdekodował wideo oraz audio z obu wyników, z włączonym kończeniem na błędzie. Porównano orientację po zastosowaniu metadanych rotacji. Korelacja pierwszej klatki z oryginałem wyniosła 1.0000 i 1.0000. Po obrocie kontrolnym o 180° wyniosła 0.0655 i 0.0654.

| Próba | Wynik | VBR | LIVE MUX | Pomiar pętli / efektywny FPS |
| --- | --- | --- | --- | --- |
| AMD Generic, bezpośrednio, logowanie wyłączone | Kod 0, bez pliku .log | AMF Peak Constrained VBR 40/50 Mb/s, 60 różnych rozmiarów pakietów | 93/93 pakietów AAC zgodnych z oryginałem | 14.83 / 9.15 |
| AMD Native, kolejka, logowanie zapisane jako włączone | Kod 0, jedno `export.log`, stan `done` | AMF VBR 40/60 Mb/s, 60 różnych rozmiarów pakietów | 94/94 pakietów AAC zgodnych z oryginałem | 21.85 / 9.12 |
| AMD Native, bezpośrednio z finalnego SFX, logowanie wyłączone | Kod 0, bez .log i bez pliku profilowania | Pomiar QP 29.83 zachowany | Pełne dekodowanie obrazu i audio, kod 0 | 23.44 / 9.50 |

- Podczas testów audio pozostało częścią źródłowych i wynikowych MP4. Sprawdzono hashe pakietów w kontenerach.
- Log kolejki odnotował Radeon Graphics, rzeczywiste kodowanie AMF, HLG, VBR, QP, czasy, FPS i końcowy status. Średnie QP wyniosło 29,83, zakres 18–34. Pomiar ADLX wskazał 0.0408 Wh w próbie kolejki i 0.0384 Wh w próbie SFX z wyłączonym logowaniem. Pomiary służą kontroli dostępności statystyk.
- Przełącznik **Zapisuj logi eksportu** w **Ustawienia → Diagnostyka** jest domyślnie wyłączony. Zapis preferencji zachowuje wartość po ponownym uruchomieniu, a odczyt respektuje istniejące wartości starego klucza. Zadania kolejki korzystają z ustawienia aktywnego przy uruchomieniu zadania. Ponowienia zapisu dla tego samego MP4 otrzymują kolejny plik logu.
- Harness wymusił log przy domyślnie wyłączonej preferencji. Anulowanie Generic zapisało `cancelled` bez finalnego MP4 i zakończyło harness kodem 0. Wymuszony błąd inicjalizacji wykonawcy Generic zapisał `failed` oraz komunikat GUI z odnośnikiem do logu. Harness zakończył się oczekiwanym kodem 1.
- Etykiety HEVC 8-bit SDR, HEVC Main10 i AV1 10-bit zachowały identyfikatory ustawień. Utrzymano blokadę niedozwolonej konwersji HLG→SDR bez tone mappingu.

## Regresja i ograniczenia

- Testy celowane GUI, ustawień, kolejek, analizy QP, runtime, SFX i obsługi koloru NVIDIA: **141 passed, 1 skipped in 28.47s**. Dodatkowe testy trybów HDR i etykiet GUI: **39 zaliczonych, 1 pominięty**.
- Podczas prób naprawiono dwa problemy końcowego callbacka kanonicznego harnessu AMD. Wynik terminalny powtórzonej próby to kod 0. Pierwotna próba z błędnym hookiem testowym i końcowym timeoutem nie została zaliczona.
- Fizyczne eksporty na Intel i NVIDIA pozostają poza walidacją tego stanowiska. Kompletność i wersje runtime zweryfikowano w pakiecie. Testy miały zakres funkcjonalny, bez pełnego benchmarku i pełnej macierzy pytest.

## Powiadomienie

ntfy przyjęło powiadomienie na temat MalcerzPOP. Identyfikator `nBxCz3ZCVzXI`.
