# GPMF-only — walidacja końcowa

**PARTIAL.** Wskazany przez użytkownika materiał `K:\GoPro\2026-11-06\GX010422.MP4` istnieje. Nie ustalono niezależnie, czy jest plikiem ze zrzutu, i nie wykonano rzeczywistego podglądu ani eksportów wymaganych w zadaniu.

Parser zapasowy wykrył GPS9 i GPSA, 4511 rekordów GPS9 z fix=3. Przykłady UTC: 14:43:04 pozycja 54.3345790, 18.6005698, prędkość 2D 0,7416 km/h, wysokość 103,748 m; 14:50:35 pozycja 54.3311719, 18.6017069, prędkość 2D 7,0848 km/h, wysokość 66,060 m. To wartości ekstraktora, bez potwierdzenia wyświetlenia w GUI. Log pomiaru `J:\pip\tmp\gpmf-final-probe\probe.log`.

W `src/telemetry_extract.py` zmieniono domyślny wybór na prędkość 2D oraz zachowano prawidłowe 0 km/h, także gdy prędkość 3D jest niezerowa. Nie potwierdzono, że wszystkie ścieżki parsera natywnego korzystają z tej reguły. Poprzedni raport opisuje współdzielenie kursu mapy i kompasu w ABI NVIDIA, które nadal wymaga rozwiązania i testu wizualnego. Reguły jakości fixa i interpolacji luk GPS także wymagają walidacji na tym materiale.

Test `tests/test_gpmf_timing.py` zakończył się rc=1: 4 PASS, 1 SKIPPED, 1 FAIL, ISO/SHUT 799000 zamiast 800000 µs. Tę samą porażkę odnotowano przed bieżącą zmianą w `RAPORT_GPMF_ONLY_SPEED_COMPASS_ALTITUDE_FIX.md`. Nie przeprowadzono porównania na czystym HEAD, więc przyczyna nie jest ustalona. Log `J:\pip\tmp\gpmf-final-probe\timing.log`.

Nie potwierdzono wartości z cache, providera i HUD, zgodności z eksportem, podglądu GUI, FIT, CPU ani pozostałych scenariuszy. Nie zmieniono źródłowego MP4, presetu ani produkcyjnych DLL. Wynik całości pozostaje PARTIAL.
