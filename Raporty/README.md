# SportCamHUD — centralne raporty

**Jedyne fizyczne miejsce przechowywania raportów: komputer AMD Ryzen 7 (24/7).**

- AMD (lokalnie): C:\_DEV\SportCamHUD-raporty\Raporty\
- Pozostałe dwa komputery (dysk Z: wskazujący na C:\_DEV na AMD): Z:\SportCamHUD-raporty\Raporty\
- GitHub: malcerz/SportCamHUD — gałąź reports, katalog Raporty/
- https://github.com/malcerz/SportCamHUD/tree/reports/Raporty

## Obowiązkowe zasady

1. Wszystkie nowe raporty zapisuj bezpośrednio w powyższym folderze na AMD: lokalnie z AMD albo przez Z: z innych stanowisk. Bez tworzenia dodatkowych katalogów testowych ani lokalnych magazynów raportów.
2. Checkout Git gałęzi reports jest utrzymywany i aktualizowany wyłącznie lokalnie na AMD w C:\_DEV\SportCamHUD-raporty. Pozostałe stanowiska NIE wykonują operacji Git na udostępnionym checkoutcie przez Z:; zapisują jedynie pliki raportów. Unikaj równoczesnych procesów Git.
3. Przed zapisem przez Z: sprawdź dostępność i możliwość zapisu. Jeśli Z: nie istnieje w bieżącej sesji, użyj najpierw zweryfikowanej ścieżki UNC tego samego udziału; gdy nadal niedostępne — zgłoś BLOCKED. Nie twórz alternatywnego folderu lokalnego.
4. Raporty zapisuj atomowo do pojedynczego pliku Markdown: zakończ zapis do tymczasowego pliku w tym samym folderze i dopiero wtedy nadaj docelową nazwę. Nie nadpisuj cudzych raportów, używaj unikalnych nazw w razie kolizji. Żadnych podfolderów w Raporty.
5. Raport podaje datę, stanowisko i GPU, SHA i gałąź testowanego kodu, harness, wyniki PASS/FAIL/BLOCKED, pomiary, ograniczenia i linki do dowodów. Nadzoruj testy aż do faktycznego zakończenia.
6. GitHub reports pełni rolę zdalnej kopii i historii. Tylko AMD wykonuje fetch/add/commit/pull --rebase/push bez force push, z ochroną przed równoczesnym uruchomieniem synchronizacji i nadpisaniem plików. Nie deklaruj publikacji GitHub dopóki nie potwierdzisz zdalnego pliku.
7. Raporty i małe manifesty tekstowe są dopuszczalne w Git. Duże MP4, binaria, logi, buildy i cache pozostają poza folderem Raporty. Nie zmieniaj main ani aktywnych gałęzi rozwojowych dla publikacji raportów.
8. Po ukończeniu zadania i zapisaniu raportu wyślij ntfy na MalcerzPOP ze statusem i ścieżką raportu; link GitHub podaj dopiero po potwierdzonej publikacji.

## Pierwsza konfiguracja

Na AMD wykorzystaj istniejący checkout C:\_DEV\SportCamHUD-raporty; jeśli go brak, wykonaj pojedynczy clone gałęzi reports do tej lokalizacji. Zachowaj i porównaj ewentualne nieopublikowane lokalne pliki przed migracją.

Na pozostałych komputerach używaj wyłącznie Z:\SportCamHUD-raporty\Raporty\; nie twórz nowych checkoutów gałęzi reports. Dotychczasowe lokalne kopie raportów zachowaj do czasu potwierdzenia kompletności, bez automatycznego kasowania.
