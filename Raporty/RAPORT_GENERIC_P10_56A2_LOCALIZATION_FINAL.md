# P10.56A2 — lokalizacja PL/EN

Status PARTIAL. Końcowa walidacja i publikacja main pozostają niewykonane.

## Stan

Main aad6ee892b090543bf9d70bcf173ce1dd9b3c068, zgodny z origin/main po fetch. Python 3.14.7. Wymagany runtime zweryfikowany według manifestu. Brakujące avdevice i avfilter Intel oznaczone są jako opcjonalne. Kopia zmian oraz danych użytkownika: C:/_DEV/SportCamHUD_backup_p10_56a2_20261202_125211.

Repozytorium reports zaktualizowano fast-forward do 4a2933b. Dwa kolidujące nieśledzone pliki miały identyczne Git blob z wersją zdalną. Ich oryginały skopiowano do backupu, zweryfikowano, a następnie przeprowadzono fast-forward.

## Zmiany i testy

Zachowano istniejący mechanizm QTranslator i katalogi. Uzupełniono komunikaty analizy QP i wybrane stany GUI, usunięto tłumaczenie dowolnej nazwy telemetrycznej pochodzącej z danych użytkownika. Liczba wpisów katalogów wymaga końcowego audytu.

93 testy przeszły, w tym testy lokalizacji, cztery testy usuwania FIT/GPX, kolejki, ustawień, SFX syntetycznego i DST. Kod 0. Poprzedni szerszy zestaw 163 passed, 8 failed, 2 skipped. Cztery testy usuwania przeszły po poprawce. Trzy testy nazw FIT/GPX oczekują UTC, jednak kontrakt używa czasu lokalnego z DST dla chwili nagrania. Testy DST przeszły. Test przejścia statusu dotyczy wyszukiwania aktywności, a nie eksportu. Nie przechodzi również na bazowym kodzie, ponieważ próbka ma niską wiarygodność czasu i nie dostarcza wymaganego wyboru. Test statystyk QP również nie przechodzi na bazowym render_tab. Kod bazowy celowo ukrywa QP bez aktywnego rate_control.

Eksporty PL/EN po 60 klatek z aktywną mapą CARTO, Generic D3D11/AMD, HEVC Main10 3840×2160 HLG. Oba kody 0. Wszystkie 60 hashy zdekodowanych klatek i hash audio zgodne. Kolory, bitrate i macierz orientacji zgodne. VBR i LIVE MUX exit=0 w logu. Pierwsza próba pobrała brakujące kafelki do wspólnego cache, więc warunek uprzednio przygotowanego identycznego cache nie został potwierdzony. Nie prowadzono benchmarków.

README mają linki językowe, Download i link wsparcia. Syntetyczny test SFX przeszedł, lecz pełny lokalny build i uruchomienie pakietu offline w obu językach nie zostały wykonane. GUI z poprzedniego etapu obejmuje cztery zakładki oraz wybrane dialogi. Audyt wszystkich dialogów i komunikatów, domyślnych etykiet HUD oraz braków tłumaczeń pozostaje niekompletny. Ostatnie poprawki GUI nastąpiły przed eksportami, ale finalny zakres zmian nie został zatwierdzony.

Końcowy commit main: brak. Zmiany pozostają lokalne. NTFY wysłano dla statusu częściowego.
