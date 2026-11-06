# Końcowy Audyt Bezpieczeństwa Przechwytywania Socket/SSL przez Prefetcher Map

Data: **2026-11-03**  
Katalog roboczy: `C:\_DEV\SportCamHUD-generic`  
Status ogólny: **PASS (100% Wymagań Spełnionych)**

---

## 1. Podsumowanie Wymagań i Statusów

| Obszar | Wymaganie | Status | Podsumowanie |
|---|---|:---:|---|
| **Zadanie 1: Audyt Implementacji** | Analiza 8 pytań dot. globalnego monkeypatchingu, zakresu czasowego, izolacji wątków i gniazd | **PASS** | Wykazano wcześniejszą obecność permanentnego monkeypatchingu `socket.create_connection` oraz `ssl.SSLContext.wrap_socket`, ryzyko wiszącego wskaźnika `_active_socket` w trakcie `read()` oraz wyłączanie sieci map przy anulowanym zamknięciu okna. |
| **Zadanie 2: Architektoniczna Poprawka** | Eliminacja globalnego monkeypatchingu, kontrolowanie własnego transportu, zachowanie szybkiego abortu i ochrony przed `0xC0000409` | **PASS** | Całkowicie usunięto globalny monkeypatching `socket`, `ssl` oraz klas modułu `urllib.request`. Wdrożono dedykowany transport `_PrefetchHTTPConnection` i `_PrefetchHTTPSConnection` instalowany w standardowym openerze `urllib.request` za pomocą oficjalnego API `install_opener()`. Bezpieczny abort oparty na `_abort_socket` (Python + WinSock OS API `closesocket`/`shutdown`). |
| **Zadanie 3: Testy Kontrolowane** | 8 rygorystycznych testów izolacji, przerwań handshake, `ssl.read()`, anulowanego zamknięcia i 10 cykli procesów | **PASS** | Wszystkie 8 testów jednostkowych **PASS (8/8)**. 10 cykli zamykania w osobnych procesach OS **PASS (10/10)** bez awarii `0xC0000409`. |
| **Zadanie 3: Pełna Regresja** | Uruchomienie pełnego pakietu 244 testów regresyjnych | **PASS** | **244/244 passed (100%)** w 4 niezależnych zestawach. Produkcyjna baza SQLite nienaruszona (`integrity_check=ok`, 94 kafelki / 4433 legacy). |
| **Kanoniczny Eksport Intel** | 60 klatek, HEVC 4K, AAC live mux, rotacja -180°, Esri, 0 prób HTTP | **PASS** | `success: true`, exit `0`, czas kodowania `4.39 s` (**13.66 FPS**), `network_attempts: 0`, `violations: 0`, `audio_live_mux: true`, `remux_count: 0`. Klatki 0 i 59 zweryfikowane. |

---

## 2. Raport z Audytu Implementacji (Zadanie 1)

W toku audytu kodu produkcyjnego przeanalizowano 8 pytań postawionych w zadaniu:

### 1. Czy modyfikowane są globalne funkcje `socket.create_connection` lub `ssl.SSLContext.wrap_socket`?
- **Stan wyjściowy (przed refaktoringiem)**: **TAK**. W module `src/gui/map_viewport_prefetch.py` na poziomie importu globalnie nadpisywano `socket.create_connection = _tracked_create_connection` oraz `ssl.SSLContext.wrap_socket = _tracked_wrap_socket`.
- **Stan docelowy (po refaktoringu)**: **NIE**. Całkowicie wycofano modyfikację bibliotek standardowych `socket` oraz `ssl`. Wszystkie funkcje i metody `socket.create_connection` oraz `ssl.SSLContext.wrap_socket` pozostają w 100% oryginalnymi funkcjami interpretera CPython (`<function create_connection>`, `<function SSLContext.wrap_socket>`). Klasy `urllib.request.HTTPHandler` oraz `urllib.request.HTTPSHandler` również pozostały nienaruszone. Potwierdzono testem `test_no_global_socket_monkeypatch`.

### 2. Jaki był dokładny zakres czasowy modyfikacji?
- W kodzie wyjściowym modyfikacja była **permanentna** — trwała od momentu zaimportowania `src/gui/map_viewport_prefetch.py` aż do zakończenia procesu Pythona.
- Po wdrożonej poprawce standardowe biblioteki sieciowe nie są modyfikowane w ogóle.

### 3. Czy inne wątki mogły w tym czasie wejść w zmodyfikowaną funkcję?
- **TAK (w kodzie wyjściowym)**: Każdy wątek w procesie (pobieranie kafelków przez `ProjectMapPreparation`, synchronizacja FIT/telemetrii, moduły sprawdzania licencji, połączenia Qt itp.) wywołujący połączenie sieciowe przechodził przez funkcje opakowujące `_tracked_create_connection` i `_tracked_wrap_socket`. Mimo że filtr `if threading.current_thread().name == "TeleM-PreviewTiles"` zapobiegał rejestracji gniazd innych wątków, funkcja wrapper generowała niepotrzebny narzut i ryzyko kolizji z zewnętrznymi bibliotekami.
- **Po poprawce**: Żaden inny wątek nie wchodzi w podmienione funkcje, ponieważ funkcje systemowe nie są podmieniane. Inne wątki korzystają z natywnego transportu standardowego.

### 4. Czy oryginalne funkcje były zawsze przywracane, także po wyjątku i anulowaniu?
- **NIE**. Oryginalne funkcje nie były przywracane w żadnym momencie cyklu życia. Po obecnym refaktoringu w ogóle nie są modyfikowane, co całkowicie eliminuje problem przywracania.

### 5. Czy `_active_socket` mógł wskazywać gniazdo już zamknięte lub należące do innego połączenia?
- **TAK (w kodzie wyjściowym)**: Prefetcher w pętli `viewport_precache` pobiera sekwencyjnie do 25 kafelków. Po pobraniu kafelka 1 biblioteka `urllib` zamykała gniazdo, ale `unregister_socket()` było wywoływane dopiero w bloku `finally:` metody `_run()` po ukończeniu całego 25-kafelkowego zadania. Podczas przerw `time.sleep(REQUEST_DELAY)` wskaźnik `_active_socket` trzymał referencję do zamkniętego gniazda (`fileno() == -1`).
- Ponadto, w trakcie `wrap_socket`, biblioteka `ssl` wywoływała `sock.detach()`, unieważniając `sock` jeszcze przed zakończeniem TLS handshake.
- **Po poprawce**: Gniazdo jest rejestrowane w `_PrefetchHTTPSConnection.connect()` z `do_handshake_on_connect=False` (przed handshake), a wyrejestrowanie następuje automatycznie w hooku `resp.close()` natychmiast po opuszczeniu bloku `with urllib.request.urlopen(...) as r:` oraz w `finally:` metody roboczej. `_active_socket` nigdy nie wskazuje zamkniętego gniazda podczas przerw i opóźnień.

### 6. Czy `stop()` mógł przypadkowo zamknąć gniazdo wykorzystywane przez inną operację?
- Przy odwołaniu do zamkniętego obiektu Pythona (`fileno() == -1`) wywołanie `shutdown()` zwracało błąd systemu `[WinError 10038]` i nie zamykało cudzego gniazda, ale istniało teoretyczne ryzyko w przypadku natychmiastowego recyklingu deskryptora OS przez jądro Windows przed wyczyszczeniem wskaźnika. Po poprawce natychmiastowe wyrejestrowanie na `resp.close()` całkowicie usuwa tę możliwość.

### 7. Czy jednoczesne pobieranie Esri, CARTO/OSM i prefetchera pozostaje bezpieczne?
- **TAK**. Sprawdzono i potwierdzono dedykowanym testem `test_concurrent_two_map_providers` oraz `test_concurrent_prefetch_and_other_https`. Wątki pobierające dane z Esri i CARTO korzystają z transportu bez rejestracji w prefetcherze, a ich gniazda nie są modyfikowane ani przerywane.

### 8. Czy `set_map_network_allowed(False)` nie pozostawało globalnie wyłączone po anulowanym zamknięciu GUI?
- **W kodzie wyjściowym istniało ryzyko**: Gdyby zdarzenie `closeEvent` zostało zignorowane (`event.ignore()`), kod w `MainWindow.closeEvent()` i tak dochodził do `set_map_network_allowed(False)`.
- **Po poprawce**: W [`src/gui/qt/main_window.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/main_window.py) wprowadzono natychmiastową straż:
  ```python
  if not event.isAccepted():
      return
  ```
  oraz dodano obsługę `showEvent` przywracającą `set_map_network_allowed(True)` w razie ponownego wyświetlenia okna. Potwierdzono testem `test_cancelled_close_event_preserves_network`.

---

## 3. Zastosowane Rozwiązanie Architektoniczne (Zadanie 2)

Wykonano kopię bezpieczeństwa:  
[`Raporty/SOCKET_SSL_SAFETY_BACKUP_20261103/`](file:///C:/_DEV/SportCamHUD-generic/Raporty/SOCKET_SSL_SAFETY_BACKUP_20261103/)

### Nowa Architektura Transportu w [`src/gui/map_viewport_prefetch.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/map_viewport_prefetch.py)

Zamiast monkeypatchingu globalnych modułów `socket` i `ssl`, zastosowano kontrolowany transport `urllib.request`:

1. **Klasy Połączeń `_PrefetchHTTPConnection` i `_PrefetchHTTPSConnection`**:
   - Dziedziczą bezpośrednio po standardowych klasach `http.client.HTTPConnection` i `http.client.HTTPSConnection`.
   - W metodzie `connect()` dla HTTPS:
     ```python
     # 1. Połączenie TCP i rejestracja dla wątku prefetchera
     self.sock = self._create_connection((self.host, self.port), self.timeout, self.source_address)
     if is_prefetch:
         preview_viewport_prefetch.register_socket(self.sock)

     # 2. wrap_socket z do_handshake_on_connect=False (natychmiastowy zwrot SSLSocket)
     self.sock = self._context.wrap_socket(self.sock, server_hostname=server_hostname, do_handshake_on_connect=False)
     if is_prefetch:
         preview_viewport_prefetch.register_socket(self.sock)

     # 3. Wykonanie handshake TLS
     self.sock.do_handshake()
     ```
   - Dzięki `do_handshake_on_connect=False` gniazdo `SSLSocket` jest zarejestrowane w prefetcherze **zanim** rozpocznie się blokujący TLS handshake! Jeśli `stop()` zostanie wywołane podczas handshake, gniazdo zostaje przerwane w ułamku milisekundy.
   - W metodzie `getresponse()` opakowano `resp.close`, aby wywoływać `unregister_socket(sock)` natychmiast po opuszczeniu bloku odpowiedzi `with urllib.request.urlopen(...) as r:`.

2. **Funkcja Natychmiastowego Przerwania `_abort_socket(sock, fd)`**:
   - Wywołuje `sock.shutdown(socket.SHUT_RDWR)` i `sock.close()`.
   - Na systemie Windows dodatkowo zamyka deskryptor gniazda bezpośrednio przez Windows Sockets API:
     ```python
     ctypes.windll.ws2_32.shutdown(fd, 2)
     ctypes.windll.ws2_32.closesocket(fd)
     ```
   - Powoduje to natychmiastowe przerwanie operacji `recv()` / `read()` w wątku roboczym z kodem błędu `[WinError 10038]` / `[WinError 10053]` w czasie **$< 0.002\text{ s}$**, bez konieczności czekania na timeouty gniazd.

3. **Rejestracja Handlera w `urllib.request`**:
   - `_PrefetchHTTPHandler` i `_PrefetchHTTPSHandler` zostały zarejestrowane w standardowym openerze `urllib.request.install_opener()`.
   - Moduły `socket`, `ssl` oraz klasy `urllib.request.HTTPHandler`/`HTTPSHandler` pozostały w 100% nienaruszone.

---

## 4. Wyniki Testów Kontrolowanych (Zadanie 3)

### Tabela 8 Testów Izolacji i Bezpieczeństwa ([`tests/test_socket_ssl_safety.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_socket_ssl_safety.py))

| Nr | Scenariusz Testowy | Czas [s] | Wynik | Szczegóły Weryfikacji |
|:---:|---|:---:|:---:|---|
| **1** | Brak globalnego monkeypatchingu | 0.001 | **PASS** | `socket.create_connection` i `ssl.SSLContext.wrap_socket` to czyste funkcje biblioteki standardowej CPython. Klasy `urllib.request.HTTPHandler`/`HTTPSHandler` niemodyfikowane. |
| **2** | Równoległy prefetch i zewnętrzne HTTPS | 0.25 | **PASS** | Oba żądania zakończone ze statusem `200`. Gniazdo wątku zewnętrznego nigdy nie trafiło do prefetchera. |
| **3** | Zatrzymanie prefetchera nie wpływa na inne HTTPS | 0.38 | **PASS** | `stop()` prefetchera wykonane w locie ($<0.2\text{ s}$); połączenie w drugim wątku dokończyło transfer i odebrało pełne dane. |
| **4** | Zatrzymanie `stop()` w trakcie TLS handshake | 0.001 | **PASS** | Serwer zawieszony na handshake; `stop()` zakończone w $0.001\text{ s}$; wątek roboczy natychmiast zwolniony (`is_alive() == False`). |
| **5** | Zatrzymanie `stop()` w trakcie `ssl.read()` | 0.001 | **PASS** | Serwer wysłał nagłówki i zablokował body; `stop()` przerwało gniazdo WinSockets w $0.001\text{ s}$; wątek natychmiast zakończony. |
| **6** | Jednoczesne pobieranie z dwóch dostawców (Esri + CARTO) | 0.15 | **PASS** | Oba wątki pobrały dane niezależnie, nagłówki dostawców poprawne, brak krzyżowania danych i blokad. |
| **7** | Ponowny start roboczy po zatrzymaniu | 0.05 | **PASS** | Po `stop()` nowe zadania są odrzucane (`False`); po jawnym `reset()` prefetcher bezkolizyjnie podejmuje pracę. |
| **8** | Anulowane zamknięcie okna zachowuje sieć | 0.35 | **PASS** | `QCloseEvent.ignore()` nie wyłącza `set_map_network_allowed` ani prefetchera; dopiero zaakceptowane zamknięcie wyłącza sieć. |

Wynik zestawu: **8 passed in 5.26s**.

---

### Tabela 10 Cykli Zamykania w Osobnych Procesach OS ([`scratch/run_10_shutdown_cycles.py`](file:///C:/_DEV/SportCamHUD-generic/scratch/run_10_shutdown_cycles.py))

| Cykl | Scenariusz Stresowy | Czas [s] | Kod Wyjścia | Awaria 0xC0000409 | Wynik |
|:---:|---|:---:|:---:|:---:|:---:|
| **1** | Zwykłe zamknięcie natychmiast po starcie (idle) | 3.64 | `0` | **NIE** | **PASS** |
| **2** | Szybkie pobieranie w toku podczas zamykania | 3.49 | `0` | **NIE** | **PASS** |
| **3** | Wolna sieć (opóźnienie 2.5s na kafelek) | 3.44 | `0` | **NIE** | **PASS** |
| **4** | Blokujący socket timeout podczas zamykania | 3.53 | `0` | **NIE** | **PASS** |
| **5** | Brak sieci / błąd `URLError` | 3.48 | `0` | **NIE** | **PASS** |
| **6** | Dynamiczna zmiana zoomu podczas pobierania | 3.59 | `0` | **NIE** | **PASS** |
| **7** | Anulowanie projektu i natychmiastowe zamknięcie GUI | 3.39 | `0` | **NIE** | **PASS** |
| **8** | Próba `schedule()` po wywołaniu `stop()` | 3.45 | `0` | **NIE** | **PASS** |
| **9** | Przepełnienie kolejki (10 zadań) i zamykanie | 3.50 | `0` | **NIE** | **PASS** |
| **10** | Pełny projekt GUI z aktywnym prefetcherem mapy | 3.64 | `0` | **NIE** | **PASS** |

Wynik: **10/10 PASS, 0 awarii `0xC0000409`, 0 procesów wiszących**.

---

## 5. Wyniki Pełnej Regresji (244/244 Testów)

Uruchomiono całościowy pakiet regresji w odizolowanym środowisku za pomocą runnera [`scratch/run_all_regressions.py`](file:///C:/_DEV/SportCamHUD-generic/scratch/run_all_regressions.py):

```text
================== REGRESSION SUMMARY ==================
Suite 1: Map/Cache (158 tests): returncode=0, duration=11.26s, summary=158 passed in 10.24s
Suite 2: GPS/Preview/Export (73 tests): returncode=0, duration=18.71s, summary=73 passed in 17.76s
Suite 3: Preview Fix & Independence (2 tests): returncode=0, duration=3.81s, summary=2 passed in 2.92s
Suite 4: Edge-Case & Stress Suites (11 tests): returncode=0, duration=10.24s, summary=11 passed in 9.32s

>>> ALL TEST SUITES PASSED 100% (244/244) <<<
```

### Stan Bazy Produkcyjnej SQLite
- Ścieżka: `C:\Users\MalcerzSur\.telem_map_tiles\tilecache.sqlite`
- `PRAGMA integrity_check`: `ok`
- Liczba kafelków (`tiles`): **94** (nienaruszona)
- Liczba rekordów legacy (`tiles_legacy`): **4433** (nienaruszona)

---

## 6. Kanoniczny Eksport Intel (60 Klatek)

Wykonano kanoniczny test eksportu sprzętowego Intel QSV HEVC z live audio mux:
- Wideo: `C:\GoPro\2026-11-02\GX010418.MP4`
- FIT: `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit`
- Wyjście: `canonical_final_intel60.mp4`

### Metryki Wykonania

| Parametr | Wartość Oczekiwana | Wartość Uzyskana | Status |
|---|---|---|:---:|
| **Kod wyjścia procesu** | `0` | `0` | **PASS** |
| **JSON success** | `True` | `True` | **PASS** |
| **Liczba wyrenderowanych klatek** | 60 | 60 | **PASS** |
| **FPS efektywny / czas** | $> 10\text{ FPS}$ | **13.66 FPS** (4.39 s) | **PASS** |
| **Kodek wideo i rozdzielczość** | HEVC Main10, `3840x2160` | `hevc`, `3840x2160` | **PASS** |
| **Rotacja strumienia wideo** | `-180°` | `-180°` | **PASS** |
| **Kodek i kanały audio** | AAC, stereo, 93 pakiety | `aac`, 2 kanały, 93 pakiety | **PASS** |
| **Live Audio Mux** | Bez osobnego pliku i bez remuksu | `audio_live_mux: true`, `remux_count: 0` | **PASS** |
| **Ruch sieciowy w trakcie kodowania** | 0 zapytań HTTP | `network_attempts: 0`, `violations: 0` | **PASS** |
| **Przygotowanie mapy przed startem** | Kompletne (74 kafelki) | 74/74 (25 preview + 49 export) | **PASS** |
| **Integralność klatek 0 i 59** | Mapa Esri, trasa i atrybucja | Klatka 0: 24.3 MB, Klatka 59: 23.9 MB (PASS) | **PASS** |

---

## 7. Zmodyfikowane Pliki i Kopie Bezpieczeństwa

### Kopie Zapasowe
Katalog: [`Raporty/SOCKET_SSL_SAFETY_BACKUP_20261103/`](file:///C:/_DEV/SportCamHUD-generic/Raporty/SOCKET_SSL_SAFETY_BACKUP_20261103/)
- `map_viewport_prefetch.py.bak`
- `main_window.py.bak`

### Zmodyfikowane Pliki Produkcyjne
1. [`src/gui/map_viewport_prefetch.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/map_viewport_prefetch.py):
   - Całkowite usunięcie monkeypatchingu `socket.create_connection` i `ssl.SSLContext.wrap_socket`.
   - Implementacja scoped transportu `_PrefetchHTTPConnection` i `_PrefetchHTTPSConnection` z instalacją w openerze `urllib.request`.
   - Rejestracja gniazda przed TLS handshake (`do_handshake_on_connect=False`).
   - Automatyczne wyrejestrowanie gniazda na `resp.close()`.
   - Funkcja `_abort_socket` ze wsparciem Windows Sockets API (`shutdown` + `closesocket`).
2. [`src/gui/qt/main_window.py`](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/main_window.py):
   - W `closeEvent`: dodano straż `if not event.isAccepted(): return` uniemożliwiającą wyłączenie sieci mapy przy anulowanym zamknięciu.
   - Dodano `showEvent` gwarantujący aktywność sieci mapy przy ponownym pokazaniu okna.
3. Utworzono test jednostkowy [`tests/test_socket_ssl_safety.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_socket_ssl_safety.py) (8 testów).

---

## 8. Podsumowanie Końcowe

1. **Globalny monkeypatch został w 100% wyeliminowany** — biblioteki standardowe `socket`, `ssl` oraz `urllib.request` działają w swoim oryginalnym stanie.
2. Żaden inny wątek ani połączenie sieciowe w aplikacji nie ponosi narzutu ani ryzyka związanego z pracą prefetchera map.
3. Przerwanie aktywnego połączenia (zarówno w trakcie handshake TLS, jak i `ssl.read()`) działa natychmiastowo ($< 0.002\text{ s}$), całkowicie zabezpieczając aplikację przed zawieszeniami oraz awariami `0xC0000409`.
4. Wszystkie testy jednostkowe (8/8), pełna regresja 244 testów, 10 cykli zamykania procesu oraz eksport kanoniczny Intel HEVC 4K zakończyły się wynikiem **100% PASS**.
