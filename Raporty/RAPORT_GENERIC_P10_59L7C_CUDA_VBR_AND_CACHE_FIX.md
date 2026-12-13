# SportCamHUD — P10.59L7c. VBR FFmpeg NVENC i trwałość cache CUDA

13 grudnia 2026 · NVIDIA RTX 5070 Ti · Windows · Python 3.14

**PASS P10.59L7c na RTX 5070 Ti. NO-GO dla publikacji 1.19.0 w tym przebiegu.** Ścisła bramka GPL jest zielona. Sprzętowy smoke AMD pozostaje do wykonania na stanowisku z AMD. Testów końcowego pakietu ani jego budowy nie wykonywano.

## Zmiana

Commit kodu `fec588943b9e08af52eeadce3ddfe0698fe049e8` na `6142f7005e054464775b93e25e0976ee608eb8bb`. Z profili FFmpeg NVENC, próby możliwości enkodera i ścieżki second pass NVIDIA usunięto dodatnie CQ. Utrzymano VBR, dynamiczny QP, parametry presetów oraz istniejące maxrate i VBV. Zarejestrowano `-rc vbr -b:v 40M -maxrate 40M -bufsize 80M` bez CQ ani wymuszonego QP. AMD, Intel, CPU, Generic i NVIDIA Native mają odrębne ścieżki. W helperze Intel second pass `-global_quality` współwystępuje z opcjonalnym bitrate, a w helperze CPU second pass analogicznie występuje CRF. Skutki tych kombinacji nie były badane.

## Walidacja

Kanoniczny harness projektu, 1080p Fast/P1, pełny HUD, podgląd GPU i LIVE MUX. HEVC SDR po 300 klatek osiągnął 41,651 Mb/s na układzie referencyjnym przy celu 40 Mb/s. QP slice wyniósł 10–17. Zdekodowany obraz i pierwszy bufor BGRA GPU są identyczne z referencją o identycznych ustawieniach bez CQ. Zachowano BT.709 full range i obrót. Krótkie próby 90 klatek H.264 High, HEVC Main10 HLG i AV1 Main przeszły z rzeczywistym NVENC, odpowiednimi profilami i zmienną kwantyzacją. Długookresowa średnia bitrate krótkich prób pozostaje niezmierzona.

DTS wideo i audio rosną, PTS wideo są unikalne, a SHA-256 pakietów AAC odpowiada prefiksowi źródła. Nie tworzono plików pośrednich audio. Harnessy i kodujące procesy FFmpeg zakończyły się kodem 0 bez pozostawionych procesów.

| Cache CUDA | Przestój inicjalizacji¹ | Pipeline FPS | Real FPS | FPS sesji |
|---|---:|---:|---:|---:|
| Izolowany zimny | 6,298 s | 39,06 | 28,16 | 27,41 |
| Izolowany ciepły | 0,244 s | 184,47 | 65,43 | 61,36 |
| Domyślny zimny | 6,501 s | 38,49 | 29,28 | 28,61 |
| Domyślny ciepły | 0,342 s | 188,87 | 74,11 | 70,11 |

¹ Blokada zapisu HUD podczas inicjalizacji grafu. Wywołań CUDA API/JIT nie mierzono osobno.

Zamknięcie i ponowne uruchomienie aplikacji z tym samym profilem użytkownika, przy osobnych katalogach tymczasowych, zachowało i wykorzystało ponownie 6 plików cache. FFmpeg działał z domyślnym cache sterownika oraz bez jawnego wyłączenia cache. Produkcyjny kod konfiguracji cache pozostał bez zmian.

## Testy i transfer

Pytest ukierunkowany: 85 passed, 2 skipped na brak Quadro P400. Weryfikacja dev-tree: 27 plików manifestu i 35 kontroli importów, 0 problemów. Provisioning i ścisły audyt GPL zaliczone, w tym odrzucanie pakietu z brakującymi wymaganymi licencjami. Sprawdzono niezmienione piny FFmpeg, libmpv oraz 7 bibliotek SC_H. Dwie opcjonalne DLL Intel pozostają nieobecne w badanym dev-tree. Nie przebudowano bibliotek ani nie zmieniono APP_VERSION.

Zweryfikowano bundle z jednym przyrostowym commitem oraz ZIP zawierający dokładnie cztery zmienione pliki kodu i testów. Kod `main` pozostaje lokalny.
