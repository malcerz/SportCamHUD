# SportCamHUD

## 1.19.3

Projekty otwierają się szybciej. Edycję można rozpocząć, gdy program nadal przygotowuje eksport. W ustawieniach można włączyć szczegółowy dziennik wczytywania. [Pełna lista zmian](CHANGELOG.md)

## 1.19.2

Zaktualizowano pasek profili HUD: oddzielono **Zapisz profil...** od dodawania kafelków (**+**), dodano trwałą listę i kolejność profili (hud_profiles) między uruchomieniami, usuwanie kafelków z listy (−) bez usuwania plików z dysku, pomijanie zbędnego prefetchu mapy oraz bezpieczną migrację profili do MSIX.


## 1.19.1

Skalowanie 4K → 480p działa szybciej na testowanych układach AMD gfx90c, Quadro P400 i Intel UHD 730. Wyniki zależą od GPU i materiału. Zoptymalizowaliśmy także standardowy filtr Lanczos i poprawiliśmy migrację danych w ramach przygotowań do obsługi MSIX. W trybie Generic materiał HLG pozostaje HLG.


## [⬇ Download — najnowsze wydanie (GitHub Releases)](https://github.com/malcerz/SportCamHUD/releases/latest)

[English](README.md) | **Polski**

**Windows 11 x64 · sprzętowe kodowanie wideo · GoPro / DJI / Garmin · FIT / GPX**

SportCamHUD to aplikacja do nakładania spersonalizowanych wskaźników telemetrycznych (HUD) na filmy z kamer sportowych. Jest przeznaczona przede wszystkim do nagrań z jazdy na rowerze, motocyklem i innych aktywności rejestrowanych kamerą oraz urządzeniem GPS.

### Pobieranie i uruchamianie

Na stronie Releases wybierz:
- **EXE Windows x64** — samodzielny pakiet, który instaluje aplikację w `%LOCALAPPDATA%\Programs\SportCamHUD`, tworzy skrót **SportCamHUD** w menu Start i uruchamia ją bez okna konsoli. Kolejne uruchomienia nie wymagają ponownego rozpakowania tej samej wersji.
- **ZIP portable** — rozpakuj do wybranego katalogu i uruchom aplikację.

Pakiety zawierają wymagany runtime. Nie trzeba instalować osobno Pythona ani FFmpeg. Aktualizacja i ewentualny rollback zachowują ustawienia, własne układy HUD (`def_layout.json`), presety, własne wskaźniki i etykiety, kolejkę eksportu, synchronizację telemetrii, cache map oraz dane integracji. Interfejs działa po polsku i angielsku (katalogi językowe są w pakiecie, bez dostępu do sieci): język wybierzesz w **Ustawienia → Ogólne**, zapiszesz ustawienia i uruchomisz aplikację ponownie.

### Automatyczne aktualizacje (AutoUpdate)

SportCamHUD automatycznie sprawdza wydania w GitHub Releases (`malcerz/SportCamHUD`) w tle po uruchomieniu — nie częściej niż raz na 24 godziny i bez opóźniania startu GUI (opcję można włączyć/wyłączyć w **Ustawienia → Aktualizacje**, domyślnie włączona; przycisk **Sprawdź aktualizacje** pomija limit 24 godzin). Uwzględniane są wyłącznie stabilne wydania aplikacji; prerelease, draft oraz wydania bibliotek DLL i runtime są ignorowane.

Gdy aktualizacja jest dostępna, pojawia się nieinwazyjne powiadomienie z aktualną i dostępną wersją, rozmiarem pliku oraz opisem zmian. Pobieranie zapisuje plik tymczasowy `.part`, weryfikuje rozmiar, sumę kontrolną SHA-256 z wydania, strukturę SFX oraz zgodność manifestu z wersją, sprawdza wolne miejsce na dysku, nie przerywa aktywnego eksportu ani kolejki, zabezpiecza niezapisane zmiany projektu przed restartem oraz przywraca poprzednią działającą instalację w razie błędu instalacji lub uruchomienia nowej wersji.

Po instalacji wersji **1.17.2** lub nowszej uruchamiaj program ze skrótu **SportCamHUD** w menu Start (wskazującego na `%LOCALAPPDATA%\Programs\SportCamHUD\SportCamHUD.exe`), który zawsze uruchamia aktualnie zainstalowaną wersję niezależnie od pobranego wcześniej pliku instalatora EXE. Starsze launchery wydane przed wdrożeniem AutoUpdate (1.17.1 i wcześniejsze) nie sprawdzają numeru wersji i przy bezpośrednim uruchomieniu nadpisałyby nowszą instalację swoją starszą wersją — po aktualizacji warto usunąć stare pobrane pliki instalacyjne EXE.

## Najważniejsze funkcje

- Odczyt telemetrii z plików FIT (np. Garmin), GPX oraz metadanych kamer GoPro (GPMF), obsługiwanych metadanych DJI i telemetrii kamery Insta360 Ace Pro (model, firmware, czas nagrania, żyroskop, akcelerometr, ekspozycja, ISO i Lean z fuzji IMU). Dostępność poszczególnych danych zależy od modelu kamery i nagrania. Pozostałe modele Insta360 nie są zweryfikowane; stitching i reframing materiałów 360° nie są obsługiwane.
- Automatyczna i ręczna synchronizacja telemetrii z filmem; obsługa nagrań złożonych z kolejnych plików MP4.
- Edytor HUD z podglądem filmu: swobodne rozmieszczanie wskaźników, regulacja rozmiaru, kolorów, czcionek, przezroczystości, zakresów i stylów; zapisywanie własnych układów i presetów.
- Mapy z trasą GPS i aktualną pozycją, orientacją na północ lub zgodnie z kierunkiem jazdy, z możliwością wyboru stylu mapy (CARTO/OSM oraz zdjęcia satelitarne Esri). Pobrane kafelki są przechowywane w cache.
- Wykresy obejmujące całą aktywność, film lub ruchome okno czasowe, z opcją pomijania pauz.
- Przycinanie filmu, kolejka eksportu i podgląd HUD podczas renderowania.
- Sprzętowe dekodowanie, kompozycja HUD i kodowanie GPU na obsługiwanych backendach. Eksport MP4 w H.265/HEVC 8-bit i Main10, a na wybranych backendach również H.264 i AV1. Zachowanie SDR lub HLG zależnie od materiału i możliwości backendu.
- LIVE MUX — obsługa dźwięku bez wydzielania go wcześniej do osobnego pliku.
- Statystyki eksportu: FPS, postęp, przewidywany czas zakończenia, rzeczywisty backend i GPU, QP/QIndex oraz pobór mocy i energia, gdy sprzęt i backend udostępniają odpowiednie dane.
- Opcjonalna analiza QP po eksporcie i zapis logów eksportu (Ustawienia → Diagnostyka).

## Dostępne wskaźniki HUD

| Kategoria | Wskaźniki |
| --- | --- |
| Jazda i GPS | Prędkość chwilowa i średnia, dystans, wysokość, nachylenie, kompas/kierunek jazdy, kąt przechyłu (Lean) |
| Dane sportowe | Tętno (bpm), kadencja (rpm), moc (W), temperatura otoczenia |
| Mapa | Trasa GPS, aktualna pozycja, mapa statyczna lub podążająca za pozycją |
| Czas | Data, godzina, czas od rozpoczęcia aktywności/nagrania |
| Kamera | ISO, czas ekspozycji, temperatura kamery, poziom baterii (gdy dostępny) |
| Urządzenia i czujniki | Bateria Garmina, napięcie baterii, temperatura urządzenia, Solar, dodatkowe pola FIT, np. dane kompatybilnego radaru rowerowego |
| Własne elementy | Dowolny tekst, etykiety, jednostki i dodatkowe obsługiwane pola telemetryczne |

Wartości liczbowe można przedstawiać jako tekst, zegary wskazówkowe, paski liniowe i segmentowe lub wykresy. Dostępność wskaźników zależy od danych zapisanych w materiale źródłowym — program nie wymaga pliku FIT, jeśli kamera zapisała użyteczną telemetrię GPS. Przy dostępności prawidłowych danych z kilku źródeł domyślny priorytet GPS to FIT → GPX → GPMF.

## Akceleracja sprzętowa — jaki enkoder wybrać?

SportCamHUD ma dedykowane potoki Native oraz uniwersalny potok **Generic D3D11**. Generic również korzysta ze sprzętowego dekodowania i kodowania GPU (AMD AMF, NVIDIA NVENC lub Intel QSV); nie jest trybem renderowania programowego CPU.

Program był rozwijany, optymalizowany i testowany bezpośrednio na następujących konfiguracjach:

| Sprzęt | Zalecany wybór dla typowego eksportu 4K | Kiedy wybrać Generic |
| --- | --- | --- |
| NVIDIA GeForce RTX 5070 Ti (Blackwell, 16 GB) | NVIDIA Native D3D11 — HEVC lub AV1 | Inna rozdzielczość niż 3840×2160 na wejściu lub wyjściu, albo problem z Native |
| NVIDIA Quadro P400 (Pascal, 2 GB) | NVIDIA Native D3D11 — HEVC, dedykowana biblioteka Pascal | Eksport inny niż 4K→4K; w razie potrzeby wybór konkretnej karty |
| AMD Ryzen 7 7730U z Radeon Graphics (Vega) | AMD Native (AMF) | Problemy ze ścieżką Native, inny układ AMD lub potrzeba wyboru adaptera |
| Intel Core i7-1265U z Iris Xe Graphics (Surface Laptop 5) | Intel Native (QSV/oneVPL) | Materiał źródłowy inny niż 3840×2160 — dla HEVC; także gdy Native jest niedostępny |
| Intel UHD Graphics 730 (Core i5-12400) | Generic D3D11 / Intel QSV — sprawdzony sprzętowy potok | Wybierz Generic i Intel UHD 730, gdy chcesz użyć iGPU zamiast osobnej karty |
| Inne karty NVIDIA, AMD i Intel | Generic D3D11 jako pierwszy wybór | Zwłaszcza modele i generacje nieobjęte bezpośrednią optymalizacją/testami Native |

Wydanie **1.16.1** zweryfikowano funkcjonalnie na czterech stanowiskach: Ryzen 7 7730U, RTX 5070 Ti, Quadro P400 z i5-12400 oraz Surface i7-1265U. Wydanie **1.17** (pełny interfejs polski i angielski) zweryfikowano na Ryzen 7 7730U. UHD 730 przeszło wcześniejsze testy Generic. Wydanie **1.17.1** uporządkowało zakładkę Ustawienia i przeniosło licencje do osobnego okna. Wydanie **1.17.2** dodaje mechanizm AutoUpdate (z rollbackiem i skrótem w menu Start), poprawki lokalizacji i GUI P10.56F oraz naprawę timestampów NVIDIA Modern P10.56G (`037a9ded`). Wydanie **1.17.3** aktualizuje bibliotekę NVIDIA Modern (`050b3d3d`), naprawiając awarię NVIDIA Native HEVC P7 poprzez prawidłowy dobór pierścienia buforów z zachowaniem UHQ, lookahead i B-klatek, kontrolę dostępnej pamięci VRAM przed alokacją oraz czytelny komunikat błędu przy braku wymaganych możliwości sprzętowych lub VRAM. Wydanie **1.17.4** przywraca natywne okna wyboru plików i katalogów Windows w całym GUI (w trybach PL i EN). Wydanie **1.17.5** naprawia zawieszoną nakładkę przygotowania HUD po zakończeniu kolejki, zapewnia zgodność wyglądu wskazówki prędkościomierza z podglądem na NVIDIA Modern (`c7ca0ec8`) i Pascal (`82a5f0a4`), naprawia synchronizację kolejki eksportu eliminując podwójne uruchamianie zadań i błędy busy wynikające z race condition, poprawia walidację pliku wyjściowego po STOP i Retry oraz zapewnia prawidłowe zachowanie kolejki przy zamykaniu aplikacji i anulowaniu zamknięcia. Wydanie **1.18** dodaje obsługę Insta360 Ace Pro (model, firmware i czas nagrania, telemetria żyroskopu i akcelerometru, ekspozycja i ISO, Lean z fuzji IMU, SmartSync IMU, szybki dekoder NumPy i trwały cache telemetrii), naprawia rotację i kolory SDR w AMD Native (`b3004eec`), wprowadza pełną obsługę HEVC SDR 8-bit i Main10 SDR wraz z poprawnym podglądem GPU SDR w Intel Native (`7cc71ac2`) oraz jawny fallback do Generic D3D11, a także naprawia położenie mapy NVIDIA Native dla starszych presetów. Wydanie **1.19.0** wprowadza własne kompilacje GPLv3+ FFmpeg (`9.0.1-SportCamHUD-P10.59L3`) i `libmpv-2.dll` (`v0.41.0-920-gdd5d17d32`) z pełną dokumentacją Corresponding Source oraz wyraźnie mniejszym rozmiarem instalatora, kończy migrację siedmiu natywnych bibliotek `SC_H` i zmiennych środowiskowych `SC_H_*`, porządkuje edytor HUD poprzez pogrupowane strumienie wskaźników (`Dane kamery` / `Dane aktywności`) i dolny pasek presetów (z usunięciem nieaktywnej kontrolki wygładzania), naprawia cykl życia kolejki eksportu CPU przy zadaniach wielokrotnych i mieszanych, zachowuje prywatne czcionki, układy (`%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`), presety i własne grafiki użytkownika podczas aktualizacji (szablon dystrybucyjny korzysta z systemowego fontu `Arial` i `wzor/rower_ico.png`) oraz naprawia tryb VBR w FFmpeg NVENC poprzez usunięcie wymuszonego `-cq 24`, dzięki czemu respektowany jest zadany bitrate docelowy. Nie oznacza to gwarancji zgodności ze wszystkimi kartami graficznymi.

### Kiedy należy użyć Generic D3D11?

W zakładce eksportu w polu **Encoder** wybierz **generic**, jeżeli:
- używasz innego, niezweryfikowanego modelu GPU albo dedykowany backend Native nie jest dostępny lub nie działa prawidłowo;
- na NVIDIA eksportujesz film w rozdzielczości innej niż 3840×2160 lub źródło ma inną rozdzielczość (np. 1080p, 720p, materiał pionowy). NVIDIA Native D3D11 jest przeznaczony do 4K UHD → 4K UHD;
- na Intel kodujesz HEVC ze źródła innego niż 4K UHD. Intel Native obsługuje źródło 3840×2160 i skalowanie do obsługiwanych niższych rozdzielczości; przy nieobsługiwanej kombinacji HEVC program może skierować eksport do Generic;
- komputer ma kilka GPU i chcesz jawnie wskazać kartę wykonującą dekodowanie, kompozycję i kodowanie. W trybie Generic dostępny jest wybór adaptera (gdy wykryto co najmniej dwa sprzętowe GPU) lub Auto.

Generic jest zalecanym uniwersalnym backendem dla HEVC. Obsługa rozdzielczości, głębi bitowej i formatów zależy od możliwości sprzętu, sterownika oraz potoku. Program sprawdza dostępność backendów i nie należy zakładać obsługi wszystkich formatów przez każdą kartę. AV1 wymaga odpowiedniego enkodera sprzętowego — Quadro P400 nie obsługuje kodowania AV1.

**Ważne:** 10-bit nie oznacza automatycznie HDR. Materiał SDR10 może pozostać SDR BT.709, a HLG10 — HLG BT.2020. NVIDIA Native blokuje HLG→SDR8 bez prawidłowego tone mappingu. Dla pełnej precyzji 10-bit na NVIDIA wybierz Native D3D11 lub Generic (HEVC), zamiast starszego potoku CUDA z 8-bitową kompozycją.

## Wsparcie projektu

[Postaw mi kawę ☕](https://buycoffee.to/malcerz)

## Licencja i kod źródłowy (Corresponding Source)

- **SportCamHUD** jest wolnym oprogramowaniem udostępnianym na licencji **GNU General Public License v3.0 lub nowszej (`GPL-3.0-or-later`)** — Copyright (C) 2024–2026 Malcerz. Pełny tekst znajduje się w pliku [`LICENSE`](LICENSE).
- Zewnętrzne biblioteki, komponenty uruchomieniowe, nagłówki SDK oraz pakiety Pythona zachowują własne prawa autorskie i własne licencje — ich wykaz i teksty licencji znajdują się w [`THIRD_PARTY_NOTICES.txt`](THIRD_PARTY_NOTICES.txt) oraz w katalogu [`licenses/`](licenses/).
- **Odpowiadający kod źródłowy (Corresponding Source)** dla SportCamHUD oraz przypiętych kompilacji natywnych i FFmpeg jest udostępniany bez opłat w repozytorium [`https://github.com/malcerz/SportCamHUD`](https://github.com/malcerz/SportCamHUD) oraz na stronie [`GitHub Releases`](https://github.com/malcerz/SportCamHUD/releases). Powiązanie binarium → SHA-256 → źródła → konfiguracja kompilacji opisują [`SOURCE_PROVENANCE_MANIFEST.json`](SOURCE_PROVENANCE_MANIFEST.json) i [`docs/CORRESPONDING_SOURCE.md`](docs/CORRESPONDING_SOURCE.md).
- Kwestie patentowe kodeków (m.in. H.264/AVC, H.265/HEVC, AAC) są odrębne od licencji prawnoautorskich oprogramowania.

---

## Dokumentacja techniczna dla deweloperów

## NVIDIA Native AV1 w dystrybucji Windows x64

`python tools/build_portable_release.py` pobiera i weryfikuje DLL NVIDIA wskazaną
przez manifest wybranego commita oraz umieszcza ją w pakiecie pod
`runtime/nvidia/bin/sc_h_nvenc_native.dll`. Gotowy pakiet uruchamia się bez dostępu
do GitHub. Dla instalacji z checkoutu użyj `python tools/provision_runtime.py --vendors nvidia`,
a następnie dodaj `--check`, aby sprawdzić zainstalowaną DLL.

Pobranie z prywatnego repozytorium korzysta z Git Credential Manager lub tokenu
`GH_TOKEN` z odczytem zawartości repozytorium. Pozostałe pliki runtime nadal dostarcza
dotychczasowa procedura składania pakietu.

## Budowanie wydania Portable ZIP i samodzielnego EXE

Pełna procedura oraz przełączniki diagnostyczne opisane są w [docs/PORTABLE_ZIP_AND_EXE_RELEASE.md](docs/PORTABLE_ZIP_AND_EXE_RELEASE.md). Szybkie budowanie z bieżącego commita:

```powershell
python tools/build_portable_release.py --commit HEAD --target dist\portable\SportCamHUD
# Spakuj dist\portable\SportCamHUD (korzeń SportCamHUD/) do <nazwa>.zip i wygeneruj <nazwa>.zip.sha256, następnie:
python tools/build_sfx_exe.py --zip <nazwa>.zip --sha256-file <nazwa>.zip.sha256 --out-dir dist\portable\exe --name SportCamHUD-1.19.0-win64.exe
```

## Struktura ogólna

Repozytorium dzieli się na katalogi: `src/gui` (interfejs PySide6), `src/indicators` (renderowanie wskaźników overlayu), pliki telemetryczne na poziomie głównym repo, oraz `tests/` i `archive/`.

## Moduły startowe

| Plik | Rola | Zależności |
|---|---|---|
| SportCamHUD.py | Główny kanoniczny launcher aplikacji — uruchamia GUI PySide6 z zakładkami | src.telemetry_extract, src.gui.qt.application |
| TeleMGP.py | Kompatybilny shim startowy zachowujący zgodność wsteczną | SportCamHUD.py, src.gui.qt.application |

## Moduły telemetryczne (root)

| Plik | Do czego służy | Zależności |
|---|---|---|
| telemetry_fit.py | Parsuje pliki FIT (Garmin) — odczytuje pola liczbowe z rekordów `record`, konwertuje semicircles→stopnie, m/s→km/h, synchronizuje z osią czasu wideo | fitparse (opcjonalna), pathlib, math |
| telemetry_gpx.py | Parsuje pliki GPX (trkpt), obsługuje rozszerzenia Garmina (power, atemp, hr, cad), liczy prędkość i dystans metodą haversine | xml.etree.ElementTree |
| video_preview_new.py | Widget podglądu wideo PySide6 z suwakiem osi czasu, przeciąganiem wskaźników myszką i przyciskami wycinania (cut/undo/restore) | PySide6, src.gui.qt.signals, src.gui.qt.widgets.marker_bar |

## Pakiet src/gui — interfejs użytkownika

| Plik | Rola |
|---|---|
| qt/ (podkatalog) | Implementacja UI PySide6 (aplikacja, sygnały, zakładki) |
| indicator_schemas.py | Definicje schematów/konfiguracji wskaźników nakładanych na wideo |
| layout_manager.py | Zarządzanie układem elementów na overlayu (pozycje, rozmiary) |
| telemetry_manager.py | Warstwa pośrednicząca ładująca dane telemetryczne dla GUI |
| def_layout.json | Domyślny układ wskaźników (dane konfiguracyjne, nie kod) |

## Pakiet src/indicators — silnik renderowania overlayu

- compositor.py — główna funkcja `compose_overlay`/`render_preview`, składa wszystkie wskaźniki w jedną klatkę
- dispatcher.py — `render_value_indicator`, routing do odpowiedniego renderera na podstawie typu wskaźnika
- chart_builder.py / chart_utils.py / chart.py — budowanie danych wykresu i renderowanie wskaźnika typu wykres
- bar.py, gauge.py, segment_bar.py — renderery pasków, zegarów wskazówkowych i pasków segmentowych
- text.py, custom_text.py — renderowanie wskaźników tekstowych i tekstu niestandardowego
- time_display.py — nowoczesny, wielolinijkowy blok czasu/daty (zastąpił legacy time_block)
- static_map.py, moving_map.py — wskaźniki mapy statycznej i mapy podążającej za pozycją (korzystają z map_renderer.py)
- rotated_paste.py — pomocnicza funkcja wklejania obrazu z rotacją
- helpers.py — cache fontów, parsowanie kolorów hex, wspólne narzędzia
- registry.py — rejestr dostępnych typów wskaźników
- frame_data.py — przygotowanie danych klatki (`prepare_overlay_frame_data`)

Zależności: wszystkie moduły w `indicators/` opierają się na PIL (Pillow) do rysowania i na danych z telemetry_extract.py/telemetry_fit.py/telemetry_gpx.py.

## Moduły pomocnicze na poziomie src/

| Plik | Rola | Zależności |
|---|---|---|
| overlay_renderer.py | Warstwa kompatybilności wstecznej — re-eksportuje wszystko z src.indicators.* | src.indicators.* |
| map_renderer.py | Pobieranie kafelków map (CartoCDN), cache dyskowy/pamięciowy, rysowanie trasy GPS i markera pozycji na mapie | PIL, urllib.request |
| telemetry_extract.py | Parsowanie JSON z ExifTool, ekstrakcja próbek (prędkość, wysokość, ISO, ekspozycja, temperatura, trasa), interpolacja i wygładzanie (moving average, EMA), obsługa rotacji wideo | exiftool (subprocess), orjson (opcjonalnie), ffprobe |
| telemetry_gpmf.py / telemetry_gpmf_new.py | Parsowanie natywnej telemetrii GoPro GPMF (starsza i nowsza wersja) | |
| ffmpeg_pipeline.py | Pipeline renderowania finalnego wideo przez FFmpeg | |
| video_helpers.py | Funkcje pomocnicze do obsługi plików wideo | |

## Zależności zewnętrzne (pyproject.toml)

Python ≥3.10, Pillow jako zależność podstawowa; opcjonalnie: fitparse (pliki FIT), opencv-python (przetwarzanie wideo), orjson (przyspieszenie JSON). Testy: pytest (katalog tests/). Lintowanie: Ruff.

## Uproszczony graf zależności

SportCamHUD.py → src.telemetry_extract, src.gui.qt.application
src.gui.qt.application → src.gui.* (layout_manager, telemetry_manager, indicator_schemas)
src.gui.* → src.indicators.* (compositor, dispatcher, registry)
src.indicators.* → telemetry_extract.py, telemetry_fit.py, telemetry_gpx.py, telemetry_gpmf*.py, map_renderer.py
ffmpeg_pipeline.py → video_helpers.py, src.indicators.compositor
