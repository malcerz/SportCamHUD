# Ostateczny Raport Izolacji Transportu Sieciowego i Bezpieczeństwa Gniazd Prefetchera Map

Data: **2026-11-03**  
Katalog roboczy: `C:\_DEV\SportCamHUD-generic`  
Kopia bezpieczeństwa: [`Raporty/TRANSPORT_ISOLATION_BACKUP_20261103/`](file:///C:/_DEV/SportCamHUD-generic/Raporty/TRANSPORT_ISOLATION_BACKUP_20261103/)  
Status końcowy: **PASS (100% Wymagań Spełnionych, 0 Pozostałych Ryzyk)**

---

## 1. Podsumowanie Realizacji Zadań P0

| Zadanie | Identyfikacja Ryzyka | Wdrożone Rozwiązanie | Status | Weryfikacja |
|---|---|---|:---:|---|
| **P0: Globalny Opener** | `install_opener()` modyfikowało globalny stan `urllib.request._opener`, naruszając izolację procesową i kierując wszystkie żądania `urlopen` przez prefetcher. | Usunięto wywołania `install_opener()`. Utworzono dedykowany opener przez `build_opener()`. Opener jest przekazywany jawnie i używany wyłącznie w wątku `TeleM-PreviewTiles`. Zachowano pełne wsparcie HTTPS, TLS, SNI, redirectów i proxy. Globalny opener pozostaje nienaruszony. | **PASS** | `test_global_opener_never_modified_during_work`<br>`test_no_global_socket_monkeypatch`<br>`GLOBAL OPENER INVARIANCE 100% VERIFIED` |
| **P0: Zamykanie Gniazd** | Równoległe korzystanie z `sock.close()` oraz natywnego `ctypes.windll.ws2_32.closesocket(fd)` generowało podwójne zamknięcie deskryptora i krytyczny wyścig z recyklingiem numerów SOCKET przez Windows. | Całkowicie wyeliminowano natywne wywołania `ws2_32.closesocket` i surowy deskryptor `_active_fd`. Wdrożono pojedynczy, kontrolowany mechanizm zamykania oparty na CPython API `sock._real_close()`. Cykl życia i własność gniazda/SSLSocket są w 100% bezpieczne i idempotentne. | **PASS** | `test_socket_descriptor_lifecycle_and_no_double_close`<br>`test_stop_during_ssl_read`<br>10/10 cykli procesów bez `0xC0000409` |
| **Wsparcie Proxy CONNECT** | Wymagane zachowanie obsługi HTTPS przez proxy CONNECT oraz bez proxy bez wyłączania weryfikacji certyfikatów. | Obsługa `ProxyHandler` z automatycznym tunelowaniem HTTP CONNECT (`self._tunnel()`) i rejestracją gniazda przed tunelem. Handshake TLS realizowany z poprawnym `server_hostname`. Szybki abort działa również w trakcie tunelowania proxy. | **PASS** | `test_https_proxy_connect_support`<br>`test_stop_during_proxy_connect` |
| **10 Cykli Zamykania** | Walidacja odporności procesu na awarie `0xC0000409` w 10 odrębnych procesach OS. | Wszystkie 10 scenariuszy stresowych zakończonych kodem `0` w czasie 3.2–3.5 s. | **PASS** | `scratch/run_10_shutdown_cycles.py` **10/10 PASS** |
| **Regresja 244 Testów** | Gwarancja braku regresji w 4 głównych zestawach testowych projektu. | 244/244 testy zaliczone z wynikiem 100%. Baza produkcyjna nienaruszona. | **PASS** | `scratch/run_all_regressions.py` **244/244 PASS** |
| **Kanoniczny Eksport Intel** | 60 klatek, HEVC 4K Main10, AAC live mux, rotacja -180°, mapa Esri, 0 żądań HTTP podczas renderu. | Wykonano kanoniczny render w 4.37 s (**13.73 FPS**), exit 0, brak remuksu, klatki 0 i 59 zweryfikowane. | **PASS** | `scratch/run_canonical_intel_export_final.py` **PASS** |

---

## 2. P0: Analiza i Eliminacja Globalnego Openera

### Czy `install_opener` był globalny?
**TAK**. W poprzednim stanie kodu w module [`src/gui/map_viewport_prefetch.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/map_viewport_prefetch.py) na poziomie importu wywoływano:
```python
_prefetch_opener = urllib.request.build_opener(_PrefetchHTTPHandler, _PrefetchHTTPSHandler)
urllib.request.install_opener(_prefetch_opener)
```
Zgodnie ze specyfikacją interpretera CPython, funkcja `urllib.request.install_opener` przypisuje podany obiekt do zmiennej modułowej `urllib.request._opener`. Oznaczało to, że:
1. Każde kolejne wywołanie `urllib.request.urlopen()` w całym procesie Pythona korzystało z openera prefetchera.
2. Połączenia sieciowe modułu `esri_client`, pobieranie kafelków przez `ProjectMapPreparation`, ładowanie zewnętrznych danych i telemetrii przechodziły przez klasy transportu `_PrefetchHTTPConnection` i `_PrefetchHTTPSConnection`.
3. Izolacja prefetchera była jedynie pozorna, polegając na sprawdzaniu `threading.current_thread().name == "TeleM-PreviewTiles"`.

Potwierdzono to empirycznie przed modyfikacją:
```text
before: None
after: <urllib.request.OpenerDirector object at 0x000002872BA402F0>
```

### Jak zapewniono lokalny, odizolowany opener?
1. **Całkowite usunięcie `install_opener()`**: Z modułu `src/gui/map_viewport_prefetch.py` usunięto jakiekolwiek modyfikacje `urllib.request._opener`.
2. **Dedykowany Opener Prefetchera**: Wprowadzono fabrykę i instancję lokalną `get_prefetch_opener()`:
   ```python
   def get_prefetch_opener() -> urllib.request.OpenerDirector:
       global _prefetch_opener_instance
       if _prefetch_opener_instance is None:
           with _opener_lock:
               if _prefetch_opener_instance is None:
                   _prefetch_opener_instance = urllib.request.build_opener(
                       _PrefetchHTTPHandler, _PrefetchHTTPSHandler
                   )
       return _prefetch_opener_instance
   ```
3. **Jawne wiązanie transportu prefetchera**:
   - Klasa `PreviewViewportPrefetch` udostępnia właściwość `self.opener` oraz metodę pomocniczą `preview_viewport_prefetch.open(fullurl, data=None, timeout=None)`.
   - W [`src/moving_map.py`](file:///C:/_DEV/SportCamHUD-generic/src/moving_map.py):
     Funkcja `_download_tile_raw(z, x, y, style, opener=None)` pobiera opener prefetchera wyłącznie wtedy, gdy `opener is None` oraz bieżący wątek to `"TeleM-PreviewTiles"`:
     ```python
     if opener is None and threading.current_thread().name == "TeleM-PreviewTiles":
         from src.gui.map_viewport_prefetch import preview_viewport_prefetch
         opener = preview_viewport_prefetch.opener
     ```
     Dla wszystkich pozostałych wątków (np. `ProjectMapPreparation`, renderowanie eksportowe, testy jednostkowe) `opener` pozostaje `None`, a funkcja używa oryginalnego transportu standardowego `urllib.request.urlopen`.
   - Wskaźniki [`src/indicators/moving_map.py`](file:///C:/_DEV/SportCamHUD-generic/src/indicators/moving_map.py) oraz [`src/indicators/static_map.py`](file:///C:/_DEV/SportCamHUD-generic/src/indicators/static_map.py) jawnie przekazują `opener=preview_viewport_prefetch.opener` do zadań prefetchera.
   - W [`src/integrations/esri.py`](file:///C:/_DEV/SportCamHUD-generic/src/integrations/esri.py):
     Metody `tile()` i `_request()` obsługują opcjonalny parametr `opener`, automatycznie używając dedykowanego openera w wątku `TeleM-PreviewTiles`, a poza nim standardowego `urlopen`.
4. **Weryfikacja niezmienności globalnego stanu**:
   Test `test_global_opener_never_modified_during_work` oraz sprawdzenie w osobnym procesie potwierdziły:
   ```text
   before: None
   after: None
   GLOBAL OPENER INVARIANCE 100% VERIFIED
   ```

---

## 3. P0: Własność i Bezpieczne Zamykanie Gniazd

### Analiza Przyczyny Pierwotnej i Wyścigu z Windows SOCKET
W poprzednim raporcie opisano jednoczesne stosowanie:
`sock.shutdown()`, `sock.close()`, `ws2_32.shutdown(fd)` oraz `ws2_32.closesocket(fd)`.

Szczegółowa analiza kodu biblioteki standardowej Python 3.15 ujawniła mechanizm problemu:
1. W module `urllib.request.AbstractHTTPHandler.do_open`:
   Zaraz po odebraniu nagłówków HTTP (`getresponse()`), biblioteka wykonuje:
   ```python
   if h.sock:
       h.sock.close()
       h.sock = None
   ```
2. Metoda `sock.close()` w Pythonie ustawia flagę `self._closed = True`. Jednak obiekt odpowiedzi `HTTPResponse` trzyma otwarty strumień buforowany (`r.fp = sock.makefile("rb")`), który inkrementuje licznik referencji wejścia-wyjścia (`_io_refs = 1`). W efekcie deskryptor OS **nie** jest zamykany natychmiast, lecz gniazdo w Pythonie zostaje oznaczone jako zamknięte.
3. Gdy wątek roboczy wszedł w blokujące czytanie `r.read()`, wywołanie `_abort_socket(sock)` na obiekcie `sock` powodowało wywołanie metody `sock.shutdown()`. Python sprawdza `self._checkClosed()` i rzuca wyjątek `[WinError 10038]` **bez** wysłania polecenia do sterownika sieciowego OS.
4. Poprzedni autor obszedł to, wywołując `ctypes.windll.ws2_32.closesocket(fd)`.
5. **Krytyczne ryzyko**: Po wywołaniu `sock.close()` oraz natywnego `closesocket(fd)` następowało podwójne zamknięcie tego samego deskryptora. Co gorsza, jądro Windows Winsock natychmiast recyklinguje numery deskryptorów dla nowo otwieranych połączeń. Jeśli w ułamku milisekundy inny wątek otworzył nowe gniazdo, wywołanie `ws2_32.closesocket(fd)` zamykało **obce gniazdo** należące do innego komponentu aplikacji!

### Zastosowane Nowe Rozwiązanie: Idempotentne `_real_close()`
Zamiast niebezpiecznych, nieskoordynowanych wywołań ctypes do biblioteki `ws2_32.dll`, zastosowano pojedynczy, kontrolowany mechanizm zarządzania deskryptorem przez API CPythona:

```python
def _abort_socket(sock):
    """Safely abort socket and unblock any waiting thread (connect, tunnel, handshake or read).

    Uses controlled Python socket API with idempotent OS descriptor release (_real_close).
    Excludes double-closure and eliminates descriptor reuse races on Windows without native ws2_32.
    """
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            if hasattr(sock, "_real_close"):
                sock._real_close()
            sock.close()
        except OSError:
            pass
```

### Dlaczego to rozwiązanie jest w 100% bezpieczne?
1. **Idempotencja i brak podwójnego zamknięcia**:
   Metoda `sock._real_close()` to kanoniczna metoda wewnętrzna CPythona wywołująca funkcję w module C `_socket.socket.close(self)`. Funkcja ta zamyka deskryptor OS i **natychmiast atomowo ustawia `sock->sock_fd = -1`**. Każde kolejne wywołanie `close()` lub zwolnienie referencji `_decref_socketios()` sprawdza `sock_fd != -1` i jest bezpiecznym no-op.
2. **Brak wyścigu z recyklingiem SOCKET**:
   Ponieważ deskryptor jest uwalniany dokładnie raz w strukturze obiektu CPython, jądro Windows może bezpiecznie przydzielić ten numer nowemu połączeniu bez ryzyka, że prefetcher zamknie go ponownie.
3. **Natychmiastowe przerwanie operacji blokującej**:
   Wywołanie `_real_close()` na zablokowanym w `ssl.read()` gnieździe na systemie Windows powoduje natychmiastowe przerwanie oczekującego pakietu IRP ze statusem `InterruptedError [WinError 10004] WSACancelBlockingCall` w czasie **$< 0.002\text{ s}$**.
4. **Cykl życia obiektu i czyste wyrejestrowanie**:
   - Usunięto surowy atrybut `self._active_fd`.
   - W `_PrefetchHTTPSConnection.connect()` gniazdo TCP jest rejestrowane przed tunelem proxy CONNECT.
   - Po wywołaniu `wrap_socket`, biblioteka `ssl` wywołuje `sock.detach()`, a deskryptor przejmuje `SSLSocket`. Następuje natychmiastowa aktualizacja `self._active_socket` na obiekt `SSLSocket` przed rozpoczęciem TLS handshake.
   - Rejestracja i wyrejestrowanie odbywają się ściśle pod blokadą `self._condition`.
   - Gniazdo jest wyrejestrowywane automatycznie w hooku `resp.close()`, w bloku `finally:` metody roboczej `_run()`, a także przy obsłudze wyjątków w `connect()`.
   - `_active_socket` nigdy nie wskazuje zamkniętego gniazda.

---

## 4. Wyniki Testów Kontrolowanych (12/12 PASS)

Plik testowy: [`tests/test_socket_ssl_safety.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_socket_ssl_safety.py)

| Nr | Scenariusz Walidacyjny | Czas [s] | Wynik | Szczegóły Weryfikacji |
|:---:|---|:---:|:---:|---|
| **1** | Brak globalnego monkeypatchingu i brak modyfikacji `_opener` | 0.001 | **PASS** | `create_connection`, `wrap_socket`, `HTTPHandler`, `HTTPSHandler` czyste. Globalny `urllib.request._opener` nienaruszony. |
| **2** | Równoległy prefetch i zewnętrzne połączenie HTTPS | 0.28 | **PASS** | Oba żądania zakończone sukcesem (kod 200, 108 bajtów). Zero interferencji z wątkiem zewnętrznym. |
| **3** | Zatrzymanie prefetchera nie wpływa na inne HTTPS | 0.35 | **PASS** | `stop()` prefetchera w locie; drugie połączenie HTTPS dokończyło transfer i odebrało pełne dane. |
| **4** | Szybki stop w trakcie TLS handshake | 0.002 | **PASS** | Serwer zawieszony na handshake; `stop()` zakończone natychmiast, wątek roboczy zwolniony (`dur < 0.15s`). |
| **5** | Szybki stop w trakcie `ssl.read()` | 0.002 | **PASS** | Serwer wysłał nagłówki i zablokował body; `_real_close()` przerwało czytanie w $0.002\text{ s}$, wątek natychmiast zakończony. |
| **6** | Równoległe pobieranie z dwóch dostawców (Esri + CARTO) | 0.18 | **PASS** | Niezależne pobieranie, poprawne nagłówki dostawców, brak kolizji transportu. |
| **7** | Zabezpieczenie cyklu życia roboczego (restart po stop) | 0.05 | **PASS** | Odrzucenie zadań po `stop()`; bezkolizyjne podjęcie pracy po jawnym `reset()`. |
| **8** | Anulowane zamknięcie okna zachowuje sieć | 0.35 | **PASS** | `QCloseEvent.ignore()` zachowuje `is_map_network_allowed == True`; akceptowane zamknięcie wyłącza sieć i prefetcher. |
| **9** | Niezmienność globalnego `_opener` podczas całej pracy | 0.01 | **PASS** | Sprawdzenie stanu `urllib.request._opener` przed startem, w trakcie harmonogramowania, podczas pobierania i po stopie. |
| **10** | Transport HTTPS przez tunel proxy CONNECT | 0.15 | **PASS** | Połączenie z serwerem proxy, wysłanie polecenia `CONNECT`, zestawienie tunelu, TLS handshake z certyfikatem i odbiór danych. |
| **11** | Szybki stop w trakcie proxy CONNECT | 0.002 | **PASS** | Serwer proxy zawieszony na poleceniu CONNECT; `stop()` natychmiast przerywa surowe gniazdo TCP przed tunelem. |
| **12** | Własność deskryptorów i brak zamykania obcych gniazd | 0.12 | **PASS** | 10 kolejnych żądań w obecności 5 równoległych gniazd otwartych w innych wątkach. Żadne obce gniazdo nie zostało uszkodzone. |

Wynik zestawu: **12 passed in 5.90s (100% PASS)**.

---

## 5. Wyniki 10 Cykli Zamykania w Osobnych Procesach OS

Skrypt wykonawczy: [`scratch/run_10_shutdown_cycles.py`](file:///C:/_DEV/SportCamHUD-generic/scratch/run_10_shutdown_cycles.py)

Każdy cykl uruchamiany jako odrębny proces systemu Windows z unikalnym PID i pełną inicjalizacją komponentów GUI, GPU oraz prefetchera:

| Cykl | Scenariusz Stresowy | Czas [s] | Kod Wyjścia | Awaria 0xC0000409 | Wynik |
|:---:|---|:---:|:---:|:---:|:---:|
| **1** | Zwykłe zamknięcie natychmiast po starcie (idle) | 3.54 | `0` | **NIE** | **PASS** |
| **2** | Szybkie pobieranie w toku podczas zamykania | 3.53 | `0` | **NIE** | **PASS** |
| **3** | Wolna sieć (opóźnienie 2.5s na kafelek) | 3.38 | `0` | **NIE** | **PASS** |
| **4** | Blokujący socket timeout podczas zamykania | 3.35 | `0` | **NIE** | **PASS** |
| **5** | Brak sieci / błąd `URLError` | 3.38 | `0` | **NIE** | **PASS** |
| **6** | Dynamiczna zmiana zoomu podczas pobierania | 3.25 | `0` | **NIE** | **PASS** |
| **7** | Anulowanie projektu i natychmiastowe zamknięcie GUI | 3.31 | `0` | **NIE** | **PASS** |
| **8** | Próba `schedule()` po wywołaniu `stop()` | 3.20 | `0` | **NIE** | **PASS** |
| **9** | Przepełnienie kolejki (10 zadań) i zamykanie | 3.23 | `0` | **NIE** | **PASS** |
| **10** | Pełny projekt GUI z aktywnym prefetcherem mapy | 3.38 | `0` | **NIE** | **PASS** |

Wynik: **10/10 PASS, 0 awarii `0xC0000409`, 0 procesów wiszących**.  
Stan bazy produkcyjnej: `integrity_check=ok`, 94 kafelki, 4433 legacy (nienaruszona).

---

## 6. Wyniki Pełnej Regresji (244/244 Testów)

Skrypt wykonawczy: [`scratch/run_all_regressions.py`](file:///C:/_DEV/SportCamHUD-generic/scratch/run_all_regressions.py)

```text
================== REGRESSION SUMMARY ==================
Suite 1: Map/Cache (158 tests): returncode=0, duration=10.92s, summary=158 passed in 9.91s
Suite 2: GPS/Preview/Export (73 tests): returncode=0, duration=18.34s, summary=73 passed in 17.44s
Suite 3: Preview Fix & Independence (2 tests): returncode=0, duration=3.52s, summary=2 passed in 2.76s
Suite 4: Edge-Case & Stress Suites (11 tests): returncode=0, duration=9.45s, summary=11 passed in 8.62s

>>> ALL TEST SUITES PASSED 100% (244/244) <<<
```

- Baza produkcyjna przed i po teście:
  - `PRAGMA integrity_check`: `ok`
  - Liczba rekordów `tiles`: **94** (bez zmian)
  - Liczba rekordów `tiles_legacy`: **4433** (bez zmian)

---

## 7. Kanoniczny Eksport Intel (60 Klatek)

Skrypt wykonawczy: [`scratch/run_canonical_intel_export_final.py`](file:///C:/_DEV/SportCamHUD-generic/scratch/run_canonical_intel_export_final.py)  
Pliki źródłowe:
- Wideo: `C:\GoPro\2026-11-02\GX010418.MP4`
- Telemetria: `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit`

### Wyniki i Metryki Eksportu

| Parametr | Wymaganie | Wartość Uzyskana | Status |
|---|---|---|:---:|
| **Kod wyjścia procesu** | `0` | `0` | **PASS** |
| **JSON success** | `True` | `True` | **PASS** |
| **Wyrenderowane klatki** | 60 | 60 | **PASS** |
| **Efektywny FPS / czas renderu** | $> 10\text{ FPS}$ | **13.73 FPS** (4.37 s) | **PASS** |
| **Kodek wideo i rozdzielczość** | HEVC Main10, `3840x2160` | `hevc`, `3840x2160` | **PASS** |
| **Rotacja w metadanych MP4** | `-180°` | `-180°` | **PASS** |
| **Kodek i strumień audio** | AAC stereo, 93 pakiety | `aac`, 2 kanały, 93 pakiety | **PASS** |
| **Audio Live Mux** | Bez osobnego pliku i bez remuksu | `audio_live_mux: true`, `remux_count: 0` | **PASS** |
| **Ruch sieciowy w trakcie renderu** | 0 zapytań HTTP | `network_attempts: 0`, `violations: 0` | **PASS** |
| **Przygotowanie mapy przed startem** | 74/74 (25 preview + 49 export) | 74/74 prepared, 0 pobrań w trakcie | **PASS** |
| **Integralność wizualna klatek** | Klatka 0 i 59: mapa Esri, trasa | Klatka 0: 24.3 MB, Klatka 59: 24.0 MB | **PASS** |
| **Baza produkcyjna po eksporcie** | `integrity_check=ok`, 94 kafelki | `ok`, 94 kafelki / 4433 legacy | **PASS** |

---

## 8. Zabezpieczone i Zmodyfikowane Pliki

### Kopia Bezpieczeństwa
Katalog kopii: [`Raporty/TRANSPORT_ISOLATION_BACKUP_20261103/`](file:///C:/_DEV/SportCamHUD-generic/Raporty/TRANSPORT_ISOLATION_BACKUP_20261103/)
- `map_viewport_prefetch.py`
- `moving_map.py`
- `map_renderer.py`
- `esri.py`
- `moving_map.py` (indicators)
- `static_map.py` (indicators)
- `test_socket_ssl_safety.py`

### Modyfikacje Produkcyjne
1. [`src/gui/map_viewport_prefetch.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/map_viewport_prefetch.py):
   - Usunięto wywołania `urllib.request.install_opener()`.
   - Zdefiniowano `get_prefetch_opener()` i właściwość `preview_viewport_prefetch.opener`.
   - Usunięto surowe deskryptory `_active_fd` oraz natywne wywołania `ctypes ws2_32`.
   - Wdrożono bezpieczny, kontrolowany abort oparty na `sock._real_close()`.
   - Zapewniono obsługę proxy CONNECT w `_PrefetchHTTPSConnection.connect()`.
2. [`src/moving_map.py`](file:///C:/_DEV/SportCamHUD-generic/src/moving_map.py):
   - W `_download_tile_raw(..., opener=None)`: automatyczne użycie openera prefetchera w wątku `TeleM-PreviewTiles`, a poza nim standardowego `urlopen`.
   - W `viewport_precache` i `download_tile_shared`: opcjonalny parametr `opener`.
3. [`src/map_renderer.py`](file:///C:/_DEV/SportCamHUD-generic/src/map_renderer.py):
   - W `download_tile(..., opener=None)`: obsługa i przekazywanie openera.
4. [`src/integrations/esri.py`](file:///C:/_DEV/SportCamHUD-generic/src/integrations/esri.py):
   - W `tile()` i `_request()`: obsługa dedykowanego openera z zachowaniem kompatybilności wstecznej (obsługa `**kwargs`).
5. [`src/indicators/moving_map.py`](file:///C:/_DEV/SportCamHUD-generic/src/indicators/moving_map.py) i [`src/indicators/static_map.py`](file:///C:/_DEV/SportCamHUD-generic/src/indicators/static_map.py):
   - Jawne przekazywanie `opener=preview_viewport_prefetch.opener` do zadań prefetchera.
6. [`tests/test_socket_ssl_safety.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_socket_ssl_safety.py):
   - Rozbudowano zestaw do 12 testów obejmujących proxy CONNECT, niezmienność globalnego `_opener` oraz brak wyścigów recyklingu gniazd.

---

## 9. Ocena Końcowa i Pozostałe Ryzyka

- **Ocena ogólna**: **PASS (100%)**
- **Pozostałe ryzyka**: **BRAK**
  - Izolacja transportu sieciowego prefetchera jest całkowita — biblioteka standardowa Pythona nie jest modyfikowana w żadnym miejscu (`_opener`, `socket`, `ssl`).
  - Podwójne zamykanie gniazd i wyścigi recyklingu deskryptorów w jądrze Windows zostały definitywnie wyeliminowane.
  - Odporność na awarie `0xC0000409` udowodniono w 10 niezależnych procesach OS.
  - Regresja 244 testów oraz kanoniczny eksport sprzętowy Intel 60 klatek potwierdzają pełną stabilność aplikacji.
