# Raport: oczyszczenie danych prywatnych i publikacja GitHub

Data: 2026-11-14. **PARTIAL — publikacja wstrzymana.**

## Stan i backup

- Oryginalny lokalny HEAD: `1fca518c68ad94b482e6f11866d7af5b401ce9b1`.
- GitHub main przed i po: `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802` według `git ls-remote`. Cztery nieopublikowane commity: `e9f78f2`, `1084aa5`, `abd40e8`, `1fca518`; zmienione: **0**.
- Nowy backup: `C:\_DEV\SportCamHUD_private_cleanup_backup_20261114_200755_253470`. Zapisano status, log, reflog, HEAD, remote, binarne diffy i kopię indeksu; skopiowano 133 pliki zmienione, nieśledzone lub należące do różnicy oraz zweryfikowano ich SHA-256. Obejmuje oryginalne artefakty testowe. Poprzedni bundle zweryfikowano.
- Nowy `original_main.bundle`: `git bundle verify` PASS, pełna historia; `list-heads` wskazuje oryginalny HEAD.

## Powód zatrzymania

W już opublikowanym `origin/main`, nie tylko w czterech nieopublikowanych commitach, występują dane pozwalające zidentyfikować prywatne nagrania i lokalne ścieżki. Przykłady: `src/gui/qt/application.py` zawiera ścieżki i nazwy rzeczywistych plików GoPro/FIT; `tests/manual_indicator_delete_real_gui.py` opisuje parowanie rzeczywistego MP4 i FIT. Są one obecne w obiektach commita `e8d1fe5` osiągalnych z GitHub main. Artefakty w nowych commitach zawierają dalsze ścieżki, wycinki i indeksy klatek, jak opisano w poprzednim raporcie. Skan wykazał również wpisy w raportach i narzędziach; nie jest to pełny dowód braku innych danych.

Zadanie zabrania przepisywania opublikowanej historii, a zarazem wymaga gwarancji braku wycieku i zachowania prywatnych danych wyłącznie lokalnie. Usunięcie danych z nieopublikowanych commitów ani późniejszy commit usuwający pliki nie usuną istniejących danych z opublikowanych obiektów i historii. Zgodnie z warunkiem bezpieczeństwa publikację zatrzymano. Nie zmieniono ani nie usunięto artefaktów i nie rozpoczęto przepisywania. Wymagana jest decyzja co do już opublikowanej historii i zakresu ochrony.

## Pozostałe wyniki

- Pełne czyszczenie i skan wszystkich oczyszczonych commitów: **NOT DONE**; wstępnie przejrzano zmienione pliki i wiadomości czterech commitów oraz potwierdzono przykłady w opublikowanym rodzicu.
- Porównanie oczyszczonego kodu i testy harnessu: **NOT DONE**, ponieważ nie utworzono oczyszczonej historii. Oryginalny kod i dane nie zostały zmienione.
- Push: **NIE WYKONANO**. Weryfikacja API po push i widoczności repozytorium: **NOT TESTED**. Lokalne `main` i `origin/main` pozostały na wcześniejszych SHA; cztery commity ahead.
- `def_layout.json` SHA-256 `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`; plik nie został zmieniony. Drzewo zawiera wcześniejsze zmiany i pliki nieśledzone oraz ten lokalny raport.
- Nie dotykano `C:\_DEV\SportCamHUD`, innych repozytoriów, DLL, manifestów, oryginalnych MP4/FIT ani konfiguracji. Nie wykonano nowego commita, rebase, reset ani force push.
- Nie można potwierdzić, że prywatne dane są wyłącznie lokalne: wskazane przykłady znajdują się już w opublikowanym GitHub main.
