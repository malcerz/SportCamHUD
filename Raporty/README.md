# SportCamHUD — centralne raporty

**Centralny magazyn fizyczny: domowy komputer AMD Ryzen 7, działający 24/7.**
GitHub (repozytorium malcerz/SportCamHUD, gałąź reports, katalog Raporty/) jest wspólnym punktem wymiany raportów i kopią historii.
https://github.com/malcerz/SportCamHUD/tree/reports/Raporty

## Stanowiska i ścieżki

| Stanowisko | Lokalizacja | Zapis raportów |
|---|---|---|
| AMD Ryzen 7 | Dom, 24/7 | C:\_DEV\SportCamHUD-raporty\Raporty\ |
| RTX 5070 Ti | Dom | Z:\SportCamHUD-raporty\Raporty\ |
| Surface Laptop 5, i7-1265U | Dom | Z:\SportCamHUD-raporty\Raporty\ |
| Quadro P400, i5-12400 | Praca, poza siecią domową | GitHub, gałąź reports, katalog Raporty/ |

Dysk Z: na domowych klientach wskazuje na C:\_DEV komputera AMD. Komputer służbowy nie ma dostępu do tego udziału; nie wymaga VPN, tunelu ani mapowania Z:.

## Zasady

1. AMD utrzymuje jeden lokalny checkout gałęzi reports w C:\_DEV\SportCamHUD-raporty. RTX 5070 Ti i Surface zapisują raporty przez Z: do tego samego folderu; nie wykonują operacji Git przez SMB ani nie tworzą kolejnych lokalnych checkoutów reports.
2. P400/i5-12400 publikuje raporty bezpośrednio do Raporty/ na origin/reports, przez GitHub API/gh lub istniejący lokalny checkout reports (jeżeli potrzebny). Nie tworzy dodatkowego checkoutu, jeżeli API lub istniejący checkout wystarcza. Przed zapisem sprawdza, czy plik o tej nazwie już istnieje; nie nadpisuje cudzych raportów. Przy braku dostępu do GitHub zachowuje gotowy raport w istniejącym katalogu roboczym i zgłasza brak publikacji.
3. Synchronizator na AMD działa dwukierunkowo co 5 minut, pobiera raporty z GitHub (także z P400) i publikuje nowe raporty domowe. Używa jednej instancji, bez force push. Nie kasuje lokalnych raportów i nie nadpisuje różniących się wersji; przy konflikcie zachowuje obie wersje albo przerywa synchronizację z czytelnym komunikatem. Zachowuje niewysłane pliki przy awarii sieci/GitHub. Uwzględnia zapisy klientów SMB podczas pracy.
4. Domowi klienci przed zapisem sprawdzają dostęp do Z:; gdy brak mapowania, mogą użyć zweryfikowanej ścieżki UNC tego samego udziału. Nie tworzą alternatywnych folderów. Gdy udział niedostępny, zgłaszają BLOCKED i zachowują treść raportu bez utraty danych.
5. Raporty Markdown zapisuj atomowo, pod unikatową nazwą (dodaj identyfikator stanowiska, jeśli potrzebny). Bez nowych podfolderów. Każdy raport podaje datę, sprzęt, gałąź i SHA testowanego kodu, harness, wyniki PASS/FAIL/BLOCKED, pomiary, ograniczenia i linki do dowodów. Pilnuj faktycznego zakończenia testów.
6. GitHub przechowuje wyłącznie raporty i małe manifesty tekstowe; duże MP4, binaria, logi, buildy i cache pozostają poza magazynem. Nie publikuj sekretów ani tokenów. Nie zmieniaj main ani gałęzi rozwojowych na potrzeby raportowania.
7. Po ukończeniu zadania wyślij ntfy na MalcerzPOP ze statusem i ścieżką raportu. Link GitHub podaj dopiero po potwierdzeniu jego publikacji. Na P400 zweryfikuj publikację przed zgłoszeniem zakończenia etapu raportowania; na AMD/RTX/Surface rozróżniaj zapis lokalny/sieciowy od późniejszej synchronizacji.
8. Nie usuwaj dotychczasowych lokalnych kopii do czasu potwierdzenia kompletności centralizacji i odrębnej zgody.

## Konfiguracja

AMD: wykorzystaj istniejący C:\_DEV\SportCamHUD-raporty, skonfiguruj dwukierunkową synchronizację i sprawdź dostęp sieciowy domowych klientów. Jeśli katalog nie istnieje, wykonaj jednokrotny clone gałęzi reports do tej ścieżki.

RTX 5070 Ti i Surface: zapisuj do Z:\SportCamHUD-raporty\Raporty\ bez klonowania reports.

P400: używaj GitHub jako transportu do AMD, bez prób uzyskania dostępu do domowej sieci. Wykorzystaj istniejące uprawnienia GitHub. Nie twórz nowych tokenów ani nie zmieniaj polityk sieciowych.
