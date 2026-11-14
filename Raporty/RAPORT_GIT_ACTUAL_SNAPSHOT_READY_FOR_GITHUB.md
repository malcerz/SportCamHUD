# Migawka Git i walidacja HUD

Źródła produkcyjne zachowano względem lokalnego snapshotu. Dane identyfikujące nagrania, ścieżki i surowe artefakty testowe pominięto; oryginały są w lokalnym backupie.

- Intel Native: obsługa VBR i rozdzielczości; GPMF, BatchContext, DATA_REBIND i kanał kompasu zachowane.
- Testy regresyjne: 218 passed, 1 skipped; testy GUI 65 passed, 1 skipped; macierz telemetrii A–J PASS.
- Batch OFF/ON: stany natywne i dane kanałów zgodne; manifesty kolumn różniły się tylko czasem budowy. Eksport Generic był zgodny bajtowo.
- Binaria runtime nie są śledzone przez Git. Opcjonalny Pascal DLL nie zgadzał się z manifestem; Generic DLL nie ma wpisu w głównym manifeście.
- Testy AMD i Intel Native na docelowym sprzęcie nie zostały wówczas wykonane.

NVIDIA Native Batch OFF/ON: wcześniejszy krótki test na RTX 5070 Ti zakończył się powodzeniem; MP4 i framemd5 były identyczne, HEVC Main 10 i HLG zachowane. Tryb QP oraz długie przebiegi nie były testowane.

Ponowna weryfikacja: pytest 116 passed, 1 skipped; macierz A–J PASS. Wszystkie wymagane wpisy runtime manifestu i pięć bibliotek FFmpeg Generic zgadzały się z hashami. Wynik całości pozostaje PARTIAL z uwagi na ograniczenia opisane wyżej.
