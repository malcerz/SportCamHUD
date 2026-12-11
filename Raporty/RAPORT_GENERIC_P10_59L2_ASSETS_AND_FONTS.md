# SportCamHUD — P10.59L2 · grafiki i czcionki

Data: 2026-12-11. **Status: zmiana wdrożona lokalnie. Zakres weryfikacji sprzętowej częściowy.**

## Stan Git i zasoby

- Stan po `git fetch origin`: lokalny `main` na `9dfaade1fd7f867c12a5598ae44b5fe83d2b26bf`, zdalny `main` na `248dee8de090065091b5cf8d92ae19bc2bf95b7b`. Zachowano lokalne commity GPL i P10.59UX.
- Commit kodu `2fe132cb3afaec261083538e19247e84ddcebe29`. Commit korygujący oczekiwanie testu audytu `033727e894d5813cc589b32152d93b5663a4f33d`. Lokalny `main` pozostał niewypchnięty.
- Wybrano prosty widok z przodu z `Ico/rewer1.png`. Porównano cztery pliki PNG RGBA. Oryginał ma 1254 × 1254 px, pozostałe trzy 2048 × 2048 px. Wszystkie miały rzeczywiste wartości alfa 0–255. Obszary widoczne od alfa 8 były znacznie mniejsze od obszarów zawierających śladowe wartości alfa. Pliki źródłowe w `Ico` zachowano.
- Kanoniczna `wzor/rower_ico.png` ma 196 × 256 px, 12 764 bajty i SHA-256 `106ef883ea32ca4f86fd92eccb07d0b12982e14feebf83aefa9672a666cec7b9`. Pochodna używa oryginalnego kanału alfa. Kadrowanie pominęło śladową alfę poza sylwetką. Maskę wycentrowano i ujednolicono względem osi pionowej, dodano cienki biały obrys bez cienia, a zmniejszanie filtrem Lanczos zachowało antyaliasing. Rogi są transparentne. Sprawdzono kontrast na jasnym i ciemnym tle przy 24, 32 i 48 px.
- Punkt obrotu starszych presetów pozostaje w dolnym środku `(0.5, 1.0)`, przy styku koła z krawędzią rastra. Skala zachowuje proporcje. `graphic="bike"` nadal działa pod tą samą nazwą zasobu. Oryginalne `assets/SportCam.ico` i `ikona.jpg` zachowano. Pochodzenie tych dwóch grafik oraz nowej ikony zapisano jako deklarację właściciela, bez rozstrzygania praw autorskich.

## Weryfikacja

| Obszar | Wynik |
| --- | --- |
| Pillow i GUI P10.59UX | Pierwsza widoczna klatka w kanonicznym harnessie GUI, warstwa Lean widoczna, zamknięcie Qt z kodem 0. Syntetyczne próby `−24° / 0° / +24°` potwierdziły alfę, kierunek obrotu, symetrię ikony i stały punkt obrotu. Testy panelu wskaźników i presetów przeszły. |
| Generic D3D11 | Harness kontroli eksportu, rzeczywisty backend `generic_d3d11`, enkoder `amf_native`. Lean jest kompozytowany ze wspólnego rastra Pillow. 60 klatek 1920 × 1080 HEVC i ścieżka AAC potwierdzone przez ffprobe. Kod harnessu i ffprobe 0. |
| AMD Native | Harness kontroli eksportu, rzeczywisty backend `amd`, bez fallbacku. Kod eksportera przekazuje teksturę RGBA z tego samego loadera i geometrię obrotu do ścieżki GPU. Test kontraktu transformacji i eksportów DLL przeszedł. 60 klatek 1920 × 1080 HEVC i ścieżka AAC potwierdzone przez ffprobe. Kod harnessu, procesu AMD i ffprobe 0. |
| Intel Native | Przegląd kontraktu przygotowania HUD i wspólnego rastra Pillow oraz testy regresji. Bez eksportu sprzętowego Intel na tym stanowisku. |
| NVIDIA Modern i Pascal | Audyt źródeł i plików PE. Oba warianty szukają zewnętrznego `wzor/rower_ico.png`, dekodują przez WIC do premultiplikowanego PBGRA i obracają przez Direct2D. Przypięte biblioteki nie zawierały sygnatury PNG ani zasobu PE z dawną ikoną. Bez prób na sprzęcie NVIDIA. |
| Czcionki i presety | Przeszły testy plików użytkownika, wykrywania rodzin systemowych, utrwalania wyboru, starszych presetów i brakującego fontu z fallbackiem Arial. Ręczna weryfikacja rozpoznała zainstalowany Digital-7 Mono PL i otworzyła własny plik OTF. Wydawniczy `def_layout.json` wskazuje Arial. Dziesięć dostarczanych presetów nie wymaga zewnętrznych fontów. Roboczy prywatny layout i ustawienia pozostają oddzielone od plików pakietu. |
| Dystrybucja | Czysty katalog Portable ze środowiskiem Python 3.14.7 zbudowano z commita kodu. Kontrola licencji, zasobów i runtime zwróciła 0, sprawdzając 25 plików manifestów i importy 30 binariów. Pakiet i aktualny ZIP źródłowy zawierają nową ikonę. Kontrola nie wykazała pliku Digital-7, Arial, DSEG ani starej ikony. |
| Provisioning | Test potwierdził, że provisioning pomija dawną grafikę, nawet gdy znajduje się w ZIP-ie z libmpv. Próba z rzeczywistym GitHub Release pobrała zakresy potrzebne do odczytu libmpv. Suma pinowanego libmpv była zgodna. |
| Testy ukierunkowane | `122 passed, 1 skipped`, kod 0. Pominięty test wymaga fizycznego NVIDIA. Pytest usunął swój tymczasowy katalog ikon motywu po zakończeniu. |

Obie próby eksportu użyły kanonicznego harnessu projektu i zakończyły się bez czynnych workerów. Dźwięk przeszedł przez LIVE MUX. W wynikach prób nie powstały pośrednie pliki audio. Nie uruchamiano benchmarków. Siedem przypiętych bibliotek SC_H zweryfikowano sumami SHA-256. Aktualizacja nie zmienia ich pinów, FFmpeg, libmpv, parsera telemetrii ani APP_VERSION. Nie budowano finalnego EXE ani MSIX.

### Znane ograniczenia Lean i fontów

- Przy szerokim wychyleniu (w teście `±24°` i `±30°`) stała szerokość rastra Pillow potrafi przyciąć koniec kierownicy. Próba A/B z tymi samymi ustawieniami odtworzyła ograniczenie ze starą i nową ikoną przy zadanych rozmiarach 72, 108 i 192 px.
- Własna grafika jest nadal dostępna w GUI i przez wspólny loader Pillow, którego używa również ścieżka tekstury AMD. Audyt potwierdził istniejące ograniczenie natywnego Lean NVIDIA. W obu wariantach bitmapę pobiera on pod nazwą `rower_ico` także wtedy, gdy Python wylicza geometrię z własnej grafiki. Ponadto przypięty Pascal nie eksportuje `sc_h_nvenc_add_font`. Wybór zainstalowanych rodzin ma ścieżkę DirectWrite, a bezpośrednia rejestracja dowolnego pliku TTF/OTF w natywnym Pascalu pozostaje nieweryfikowalna tym interfejsem. Źródła przyszłych buildów Pascal pozbawiono ścieżek do prywatnego Digital-7. Zastane binarium zachowuje dawny kod sondowania ścieżek, bez dołączonego fontu.
- Przegląd Intela i obu wariantów NVIDIA nie zastępuje walidacji sprzętowej.

[Podgląd syntetyczny Lean, trzy kąty i małe rozmiary](P10_59L2_assets/lean_pillow_rotation.png)

## Audyt licencyjny

- Zaktualizowano `THIRD_PARTY_NOTICES.txt`, `SOURCE_PROVENANCE_MANIFEST.json`, `docs/CORRESPONDING_SOURCE.md`, `packaging/microsoft_store/LICENSING_AND_COMPLIANCE_AUDIT.md` oraz testy pakietowania. Ustalenia dotyczące starej ikony i prywatnego fontu w bieżącej dystrybucji zamknięto. Archiwizator źródeł odczytuje dokładny commit wydania, chroniąc przed dołączeniem roboczego layoutu.
- Historyczny font jest w commicie `08af30a`, w zdalnym `main` na jego aktualnej rewizji, w 34 przejrzanych tagach oraz w archiwum wygenerowanym z tagu 1.18.0. SHA-256 fontu: `012017d083db2368ad66918749ca0dbfc34d70a53fdaf0a5605976ca8d913dbc`.
- Dawna ikona ma SHA-256 `5df0fc1fd26bea117d03ea8835a64a8147ec91df81f0567772c3b4e9eb75d488`. Potwierdzono jej obecność w 12 opublikowanych ZIP-ach Portable 1.15–1.18.0, w 11 historycznych EXE SFX, w ZIP-ie aplikacyjnym `runtime-p10-48` oraz w lokalnym archiwum historycznym. W sprawdzonych Portable ZIP i EXE nie znaleziono pliku Digital-7 pod jego nazwą. Starsze kopie zasobów pozostają dostępne. Nie zmieniano historii Git ani historycznych wydań.
- Otwarte pozostają trzy pozycje Corresponding Source: FFmpeg CLI, współdzielone biblioteki FFmpeg oraz libmpv. Ścisła bramka źródeł zwraca oczekiwaną blokadę. Wynik prac nie stanowi deklaracji pełnej zgodności GPL ani gotowości do wydania.
