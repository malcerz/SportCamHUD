# P10.56A — internacjonalizacja PL/EN — stan częściowy

Status: PARTIAL. Zmiany lokalne wymagają dalszej weryfikacji przed publikacją na main.

Stan wejściowy main 86f926c, po fetch i fast-forward aad6ee892b090543bf9d70bcf173ce1dd9b3c068. Zachowano kopię ustawień, kolejki, layoutów, presetów, zmian śledzonych i plików nieśledzonych w katalogu SportCamHUD_backup_p10_56a_20261202_121500.

Wprowadzono katalogi JSON i centralny QTranslator, wybór języka według Windows oraz zachowanie wcześniejszego ustawienia. Katalogi zawierają 1088 wpisów tłumaczeniowych. Dodano angielskie README i zachowano polską wersję. Zmodyfikowano launcher oraz mechanizm pakietowania. Zmiany nie zostały zatwierdzone.

Eksporty kanoniczne 60 klatek PL i EN zakończyły się kodem 0. Oba wyniki HEVC Main10 3840×2160 HLG, identyczne 60 hashy zdekodowanych klatek i hash audio, zgodne metadane obrotu oraz bitrate. Eksport Generic D3D11 na AMD, VBR, audio obecne. Przyjęto identyczny layout testowy z wyłączoną mapą satelitarną. Nie wykonywano benchmarków.

Testy lokalizacji i usuwania FIT/GPX 23 passed. Szerszy zestaw 163 passed, 8 failed, 2 skipped, 1 deselected. Cztery błędy testu usuwania po poprawce powtórzono i przeszły. Trzy testy oczekują nazw plików w UTC, podczas gdy bieżący kod używa czasu lokalnego. Test przejścia statusu wymaga analizy. Test końcowej statystyki QP nie przechodzi również na bazowym render_tab z aad6ee8.

GUI otwarto w obu językach, wykonano zrzuty w katalogu C:/_DEV/scratch/p10_56a_mt/native-gui. Pełne pokrycie wszystkich dialogów i komunikatów, poprawność nowych domyślnych etykiet HUD oraz finalna dystrybucja ZIP/SFX nie zostały potwierdzone. Eksporty przeprowadzono przed ostatnimi zmianami GUI, więc wymagają ponownego potwierdzenia na końcowym kodzie.

Repozytorium raportów ma lokalny nieśledzony plik kolidujący z fast-forward reports. Przygotowano osobny worktree na origin/reports. Końcowy commit main i publikacja nie zostały wykonane. NTFY: zgłoszenie stanu częściowego.
