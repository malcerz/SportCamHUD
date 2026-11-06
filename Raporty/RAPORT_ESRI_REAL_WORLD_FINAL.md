# Rzeczywista walidacja cache Esri — GoPro/FIT

Data 2026-11-03. **Status PARTIAL**. Obie wskazane pary istnieją i mapy przygotowano; oba eksporty zakończyły się przed pierwszą klatką błędem HUD_NOT_READY. Wyniki nie stanowią pełnej walidacji produktu.

## Materiały i synchronizacja

Oba MP4 to HEVC 3840×2160, 30000/1001 fps, z audio AAC stereo 48 kHz. Oba mają macierz rotacji -180°. Odczytano ffprobe oraz rekordy FIT przez fitparse, nie zamieniano plików FIT:

| Zestaw | MP4 creation UTC / czas | FIT pierwszy / ostatni rekord UTC | Rekordy FIT / z GPS | Ocena czasowa |
|---|---|---|---|---|
| Długi GX010417 + 06-31-57.fit | 05:32:01 / 1759,531 s | 05:31:57 / 06:01:18 | 1762 / 1713 | MP4 startuje 4 s po FIT; koniec MP4 ok. 06:01:20,531, ok. 2,53 s po ostatnim rekordzie FIT. Pokrycie niemal całe, końcówka niepotwierdzona. |
| Krótki GX010418 + 14-55-08.fit | 13:55:12 / 188,488 s | 13:55:08 / 15:02:01 | 1662 / 1599 | MP4 startuje 4 s po FIT i mieści się w przedziale rekordów FIT. |

To weryfikacja czasów i obecności pozycji, nie niezależne potwierdzenie dokładności każdego punktu. Harness wybrano jako istniejący `SportCamHUD.py --test-intel-export`, z jawnymi ścieżkami podanymi przez użytkownika i kopią `def_layout.json` (track_map enabled, satellite); odstępstwo od par w BENCHMARKS.md.

## Krótki film, cache po restarcie i podgląd

Pierwszy proces: projekt mapy READY, **74 wymagane / 74 przygotowane / 74 downloaded**, 4,834 s. Skład: preview zoom 12 — 25; eksport zoom 14 — 49. Test podglądu start/środek/koniec raportował 0 braków oraz parytet liczbowy; zrzuty offscreen są czarne/nieczytelne, zatem trasa, wizualna orientacja, atrybucja i pozostałe wskaźniki **NOT PROVEN**. W wyniku podglądu wystąpiła ponowna generacja mapy, a eksport 300 klatek odrzucono jako HUD_NOT_READY. Handler harnessu następnie wyrzucił `TypeError: datetime is not JSON serializable` i proces pozostawał aktywny; świadomie zakończono konkretny PID 3260 po rozpoznanym błędzie, kod sesji -1. Żaden eksport nie został ukończony.

Nowy proces z tą samą izolowaną bazą: **74/74, downloaded 0, 1,763 s**, co potwierdza brak ponownych pobrań kafelków wg licznika aplikacji. Licznik HTTP walidacji usługi nie był instrumentowany; nie twierdzimy, że całkowity HTTP wyniósł 0. Harness zwrócił kod procesu **0**, ale `short_retry.json` ma `success=false`, `total_frames=0`, `HUD_NOT_READY`; jest to **FAIL**, nie PASS. Log map gate: 49 wymaganych eksportowych, 0 brakujących; `HUD model READY` istnieje, ale ponowne przygotowanie po zmianie zoomu preview zbiegło się ze startem i gotowość eksportu nie została utrzymana. Warunek 7/7 oraz końcowy HUD_READY **NOT PROVEN**. `offline-after-ready` oraz kontrakt zanotowały 0 network_attempts i violations w krótkiej, bezklatkowej fazie; nie dowodzi to braku HTTP podczas kodowania, ponieważ nie zakodowano klatek. Audio live mux / gotowy MP4 / orientacja wyjścia **NOT TESTED**.

## Długi film

Proces aplikacji: mapa READY **115/115**, 41 pobranych, 10,089 s; preview zoom 12 = 30, eksport zoom 14 = 85. Pozostałe 74 wynika z liczb dla wspólnego cache, bez oddzielnej instrumentacji liczby trafień RAM/SQLite. Gate eksportowy: wymagane 85, brakujących 0. Harness dla 900 klatek zwrócił proces exit 0, ale `long.json` mówi `success=false`, `total_frames=0`, `HUD_NOT_READY`; **FAIL**. Dlatego FPS, zużycie CPU podczas eksportu, audio live mux, orientacja i integralność wynikowego MP4 **NOT TESTED**. JSON podaje 11,78 GB użycia RAM systemu w chwili błędu, nie pomiar pamięci procesu ani kosztu eksportu. Map preparation 10,089 s nie jest pełnym czasem przygotowania HUD.

Izolowana baza po próbach: **115 aktywnych kafelków Esri, 115 niewygasłych, 115 ETag**, TTL w chwili kontroli od około 2412 do 86349 s; SQLite integrity_check ok. Dla obu projektów zasięg pobierania wyznaczył aktualny mechanizm tras i konsumentów (25/49 oraz 30/85), bez dodatkowego masowego pobierania.

## Panel Opcje

Odrębny test rzeczywistego widgetu Qt offscreen na syntetycznej bazie i osobnych ustawieniach: lokalizacja i statystyka `20.0 KB (1 kafelków)`; przełączenie katalogu z potwierdzonym skopiowaniem zachowało jeden wpis i opróżniło RAM Esri 1→0; potwierdzone czyszczenie nowej bazy dało 0 wpisów i RAM 0; oryginalny katalog nie został wyczyszczony. Exit 0. Dialogi sterowane testowo, pełna widoczna aplikacja nie była oceniona.

## RAM LRU — pomiar rzeczywistych kafelków, bez instalacji

A = SQLite + dekodowanie JPEG, B = prototyp wyłącznie w skrypcie procesu, pełny klucz z katalogiem, provider/service/version/user_context/style/z/x/y i TTL. Dwa kolejne przebiegi; jednorazowe pomiary, odczyty z izbowanej bazy Esri, bez pełnego tworzenia mapy. RSS jest orientacyjnym przyrostem procesu:

| liczba | wariant | 1. przebieg | 2. przebieg | SQLite / JPEG dla dwóch przebiegów | RSS przyrost |
|---:|---|---:|---:|---:|---:|
| 50 | A | 232,58 ms | 66,14 ms | 100 / 100 | 10 752 000 B |
| 50 | B | 72,08 ms | 6,77 ms | 50 / 50 | 12 853 248 B |
| 115 | A | 152,12 ms | 157,77 ms | 230 / 230 | 659 456 B |
| 115 | B | 162,86 ms | 15,79 ms | 115 / 115 | 30 269 440 B |

Kolejność i systemowy cache wpływają na pierwsze odczyty; to nie jest porównanie FPS ani niezależny test wydajności pełnego projektu. Prototyp nie implementuje pełnego limitu 128 MB ani unieważniania między procesami, no-store/no-cache i konkurencji. Nie włączono go w produkcie. **FPS A/B oraz testy bezpieczeństwa docelowego LRU NOT TESTED**.

## Regresja i bezpieczeństwo danych

Pakiet 158 map/cache/Esri/CARTO/OSM: **158 passed in 14,26 s, exit 0**, osobne APPDATA/LOCALAPPDATA/USERPROFILE/HOME/cache, strażnik `sqlite3.connect` na produkcyjną bazę oraz zablokowane zapisy i usunięcia Windows Credential Manager, odczyt zastąpiony `None`. Rzeczywiste próby aplikacji czytały aktywny klucz tylko z Credential Manager, katalog preferencji/cache był izolowany; zapis/usuwanie credential zablokowane w procesie harnessu. Sekretów do raportu nie wpisano.

Produkcja read-only: integralność ok, `tiles=93`, `tiles_legacy=4433`; porównanie obu tabel ze zweryfikowanym snapshotem w obie strony: 0 różnic. Nie zmieniano kodu produktu, schematu, rendererów GPU, DLL ani HUD; nie rozdzielano audio/wideo; worktree i destrukcyjnych poleceń Git nie używano. Status Git/branch/HEAD: exit 1, `.git` wskazuje nieprawidłowe repozytorium.

Surowe logi i wyniki harnessu, profil i izolowana baza: `C:\Users\MALCER~1\AppData\Local\Temp\esri_real_world_70d78992be434ca59a38e72ee236d789`; zawierają metadane projektu/trasy i należy traktować je jako prywatne. Nie skopiowano rzeczywistych danych ani kafelków do repozytorium.

## Uzupełnienie: ponowienie rzeczywistego eksportu przez harness CPU

Wszystkie cztery wskazane pliki ponownie potwierdzono (bez zmiany par). Metadane i zakresy FIT pozostają jak wyżej. Dodatkowa istotna obserwacja: dla krótkiej pary log SmartSync zawiera `absolute_overlap=yes`, ale odrzuca dopasowanie trajektorii, **87/87 próbek, median_error=624,2 m, p90=688,9 m**. Odpowiednio należy traktować geograficzną zgodność tej pary jako **NOT PROVEN**, mimo 4-sekundowej różnicy czasów startu; źródła nie zamieniano.

Po nieudanych próbach Intel uruchomiono istniejący kanoniczny tryb `--test-cpu-export`, `--golden-dir`, `--wait-prepared`, `--offline-after-ready`, te same materiały i izolowane ustawienia/cache. Nie zmieniano kodu renderera, encodera ani HUD. Dwie uruchomione próby nadzorowano do zakończenia. Obie wróciły z kodem procesu 0, ale JSON ma `success=false`; FFmpeg miał exit 1, stan częściowego MP4 `partial_invalid`.

| Zestaw | Mapa READY / downloaded / czas | Postęp obliczania klatek | Wynik końcowy |
|---|---|---|---|
| Krótki | 74/74 / 49 / 3,222 s, CPU zoom 15 | 300/300, 118,2 s, 2,5 kl./s (postęp renderowania) | FAIL: FFmpeg exit 1, brak prawidłowego MP4, JSON `success=false` |
| Długi | 153/153 / 74 / 10,183 s, CPU zoom 15 | 900/900, 353,4 s, 2,5 kl./s (postęp renderowania) | FAIL: FFmpeg exit 1, brak prawidłowego MP4, JSON `success=false` |

W obu przebiegach bramka mapy dla eksportu miała 0 braków; log pokazuje zainstalowanie blokady offline w GUI oraz workerach. Powyższe szybkości to postęp obliczania, nie wydajność poprawnego końcowego MP4. Źródłowy strumień AAC był widoczny w logu FFmpeg, ale zakończony sukcesem live mux pozostaje **NOT PROVEN**. Niezależny `ffprobe` obu wyników zwrócił exit 1 i `moov atom not found`. Ze względu na brak prawidłowych plików wynikowych orientacja, atrybucja w gotowym MP4, integralność A/V i ukończony live mux pozostają **FAIL/NOT PROVEN**. Kodowanie bez żądań HTTP nie jest w pełni udowodnione samą obecnością blokady offline. Pełnego widocznego podglądu i wymaganego 7/7 etapów nie potwierdzono.

Ponowiony zestaw regresyjny z osobnym profilem, cache i strażnikami produkcyjnej SQLite/Credential Manager: **158 passed in 13,69 s, exit 0**. Odczyt produkcyjnej bazy tylko read-only: integrity `ok`, 93 aktywne i 4433 legacy; różnice z wcześniejszą prywatną kopią dla obu tabel, w obie strony: 0. LRU produktu nadal wyłączony; wynik prototypu w tabeli powyżej pozostaje mikrobenchmarkiem, nie bezpiecznym wdrożeniem ani porównaniem FPS eksportu. Status całości **PARTIAL**.
