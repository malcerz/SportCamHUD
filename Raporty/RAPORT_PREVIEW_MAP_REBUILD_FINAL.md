# Preview map rebuild — diagnoza i poprawka

Data: 2026-11-03. **Status PARTIAL**: usunięto wykazany niepotrzebny resize przy wyłączonym podglądzie Intel i test eksportu przeszedł, ale niezależność gotowości preview/export oraz wszystkie scenariusze A–F nie zostały kompleksowo zweryfikowane.

## Przyczyna Qt

Rzeczywisty `SportCamHUD.py --test-intel-export`, krótka para i osobny profil/cache. Instrumentacja w prywatnym wrapperze przechwytywała `VideoPreview.resizeEvent`, `showEvent`, `hideEvent`, `_notify_controller_preview_size`, `set_preview_target_size`, przełączanie zakładki/przenoszenie widgetu i `RenderTab._update_preview_width` wraz z czasem, widocznością, rozmiarem i krótkim stosem wywołań. Layout requests i wszystkie zdarzenia docków nie były instrumentowane.

W offscreen: `_click_start` przełącza kartę, `_on_tab_changed` przenosi wspólny widget do `RenderTab.preview_slot`; gdy `_start_render` tworzy `IntelPreviewChannel(enabled=False)`, wywołuje `_update_preview_width`. Wcześniejszy warunek wybierał geometrię GPU tap dla **samego istnienia** kanału, także wyłączonego. Dla okna 792×739 odejmowanie `right_panel.sizeHint()` pozostawiło widget 86×80, fizyczny obraz 85×48; resizeEvent przekazał to do kontrolera i zmienił preview zoom 12→9. Po zakończeniu eksportu powrót do zwykłej formuły spowodował 553×311 i zoom 9→12. Widget miał `isVisible=True`; proste pomijanie ukrytych widgetów byłoby błędne.

Powtórzono harness z normalnym widocznym backendem Qt `windows` na tym komputerze: przed poprawką rzeczywisty rozmiar zmienił się 1574×885→1518×854→1574×885 fizycznych pikseli; nie przekroczył granicy bucketu w tym rozmiarze okna. Zatem zmiana formuły występuje również w rzeczywistej widocznej aplikacji uruchomionej przez harness, ale ekstremalne 85×48 i dwie generacje podczas eksportu potwierdzono wyłącznie w offscreen przy małym oknie. Jest to uruchomienie widocznego GUI sterowane harness-em, nie niezależny ręczny test wszystkich rozmiarów ekranów.

## Zmiana i wyniki porównania

Zmieniono wyłącznie `src/gui/qt/tabs/render_tab.py`: gałąź specjalnej geometrii Intel jest aktywna, gdy kanał `is_enabled()`, a nie tylko gdy obiekt istnieje. GPU tap aktywny oraz inne backendy zachowują poprzednią gałąź. Brak sleep/debounce, zmiany renderera, SQLite, LRU i SmartSync. Kopia poprzedniego pliku: `Raporty/PREVIEW_MAP_REBUILD_BACKUP_20261103/render_tab.py`. Nowy test `tests/test_preview_map_rebuild_fix.py` sprawdza geometrię kanału wyłączonego, włączonego i ponownie wyłączonego.

| Próba | Generacje mapy łącznie | Zmiany bucketu podczas eksportu | Kafelki przed startem preview / eksport | Pobrania przed startem wg aplikacji | Czas map READY | Wynik |
|---|---:|---:|---|---:|---:|---|
| Offscreen przed | 3 (1 + 2) | 2 | 25 z=12 / 49 z=14 | 1 | 1,719 s | sukces |
| Offscreen po | 1 | 0 | 25 z=12 / 49 z=14 | 0 | 1,300 s | sukces |
| Windows przed | 2 przy otwieraniu projektu | 0 | 25 z=13 / 49 z=14 | 25 | 3,069 s | sukces |
| Windows po | 2 przy otwieraniu projektu | 0 | 25 z=13 / 49 z=14 | 0 | 1,241 s | sukces |

Czasy pojedynczych prób nie są porównywalnym benchmarkiem wydajności: izolowany cache był rozgrzewany, TTL i początkowe pobrania różne. Licznik `downloaded` nie jest pełnym licznikiem wszystkich HTTP ani osobnymi trafieniami RAM/SQLite; ich dokładnego rozbicia nie wykonano. Podczas kodowania eksportu harness zanotował **0 network_attempts i 0 violations**, offline guard aktywny. Przed poprawką występowały `preparing` przy dodatkowych generacjach, po poprawce w badanym scenariuszu nie wystąpiły. Rzeczywista niezależność gotowości eksportu od dowolnej zmiany rozmiaru preview **NIE ZOSTAŁA WDROŻONA**: `export_readiness_state` nadal sprawdza wspólny stan/sygnaturę `ProjectMapPreparation`. Właściwa przebudowa po autentycznym innym rozmiarze/zoomie nadal się uruchamia, ale nie przetestowano całości wymagań na oddzielnych sygnaturach.

## Eksport i testy

- Kanoniczny Intel 60 klatek po zmianie, izolowany profil: `geom_after_off.json` success=true, proces exit 0, 60 klatek, ok. 10,21 fps, map gate 49/49, 0 network_attempts. `ffprobe` exit 0: HEVC 60 klatek, AAC 93 pakiety/klatki wg strumienia, rotacja −180°. Dekodowanie pierwszej i końcowej klatki exit 0; obejrzana klatka ma mapę Esri, trasę, atrybucję i HUD, obraz prawidłowo ustawiony. Poprawny kontener audio/wideo oraz istniejąca ścieżka live mux; nie wykonywano audytu identyczności każdego pakietu. Windows-harness także success=true, exit 0, 60 klatek. Nie rozdzielano audio.
- 73 testy GPS/SmartSync/preview/eksport: **73 passed in 18,69 s**. Esri/CARTO/OSM/cache: **158 passed in 12,66 s**. Były uruchomione kolejno w izolowanym profilu ze strażnikiem produkcyjnej SQLite oraz blokadą mutacji Credential Manager. Kolejne uruchomienie nowego testu w tym samym skrypcie zwróciło kod procesu `-1073740791` przed wynikiem; niezależne ponowienie nowego testu i czterech testów kanału Intel zakończyło się **5 passed in 2,75 s, exit 0**, po doprecyzowaniu asercji ponownie **5 passed in 2,45 s, exit 0**. Przyczyna jednorazowego kodu Windows nieustalona; nie ukryto go.
- A/B/C: otwarcie i start z opisaną przejściową geometrią sprawdzone w harnessie. D: test jednostkowy gałęzi geometrii przy włączeniu i wyłączeniu kanału; rzeczywista ręczna trwała zmiana rozmiaru podczas działania **NOT TESTED**. E: zmiana projektu **NOT TESTED**. F: ręczna zmiana zoomu mapy **NOT TESTED**. Brak pełnej instrumentacji layout-request/dock i niezależności gotowości przy zmianach D–F.

Baza produkcyjna read-only: `integrity_check=ok`, 93 rekordy aktywne / 4433 legacy; obie tabele porównane z prywatnym snapshotem w obie strony: 0 różnic. Nie zmieniano SmartSync, natywnych DLL/GPU, schematu cache ani oryginalnych materiałów. Brak worktree i destrukcyjnych operacji Git; Git status/branch/HEAD exit 1, ponieważ wskaźnik `.git` jest nieprawidłowy. Pełne logi i artefakty pozostały w prywatnym katalogu tymczasowym `C:\Users\MALCER~1\AppData\Local\Temp\esri_real_world_70d78992be434ca59a38e72ee236d789`; mogą zawierać prywatne dane trasy.
