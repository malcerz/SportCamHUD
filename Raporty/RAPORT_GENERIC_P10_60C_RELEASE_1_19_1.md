# P10.60C — wydanie SportCamHUD 1.19.1

17 grudnia 2026. Windows x64, EXE i portable. [Latest](https://github.com/malcerz/SportCamHUD/releases/latest). Tag [portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6](https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6). Commit 6d023d250d3f17cc6d5afc00f8c219300533d4c6. Fast-forward z cb3b6fc6 przez zaakceptowany RC e459fe5. Wydanie 1.19.0 pozostało bez zmian.

## Dystrybucja

| Plik | Bajty | SHA-256 |
| --- | ---: | --- |
| [SportCamHUD-1.19.1-6d023d2-source.zip](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6/SportCamHUD-1.19.1-6d023d2-source.zip) | 96036730 | 90a12f7cbe525cb6ca47bb61396bbe3364c9b380c63305465dcd06d8fb0f0fd3 |
| [SportCamHUD-1.19.1-win64.exe](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6/SportCamHUD-1.19.1-win64.exe) | 472839258 | a735209478dc78e64dc547ebdd928f202461e15643ff43d04aba1999ff315922 |
| [SportCamHUD-1.19.1-win64.zip](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6/SportCamHUD-1.19.1-win64.zip) | 472623682 | 22add72348c25825e0abdf475890944e45069746de71ae4e2033d1fd3f9976bd |

[Pełna lista sum](https://github.com/malcerz/SportCamHUD/releases/download/portable-1.19.1-6d023d250d3f17cc6d5afc00f8c219300533d4c6/SHA256SUMS.txt). Sprawdzono rozmiary i SHA-256 wszystkich 39 załączników na GitHubie oraz w publicznym pobraniu przed ustawieniem Latest.

## Generic D3D11

Opublikowano [sc-h-d3d11-generic-p10-59l10b-8cd36776](https://github.com/malcerz/SportCamHUD/releases/tag/sc-h-d3d11-generic-p10-59l10b-8cd36776) z --latest=false na 8ddd9251c45e62638e585a977096b885bbb52648. Latest pozostało 1.19.0. Po pobraniu HTTPS zgodne sumy ZIP runtime 8d2a223922f86752f8b0762d7abda42762185fa2056fb6c9029c6e579fcec67e oraz źródeł z licencjami i instrukcjami cd3d8e1cfc3078dcc859192017651dddc02c83e2b21a06e7abb31ea4f748775d. DLL 120320 B, SHA-256 8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053. Provisioning 7/7 w nowym katalogu po dodaniu lokalnych zależności FFmpeg i TrackUp. Pierwsze próby wymagały uzupełnienia manifestów i archiwum TrackUp. Statusy w końcowych manifestach zaktualizowano po weryfikacji.

W obu wersjach tools/generic_d3d11_real_export.py przekazuje --amd-hdr-mode jako amd_hdr_mode dla AMD Native. Generic wybiera sygnał według wejścia w src/ffmpeg/generic_d3d11_exporter.py. Zachowanie HLG w próbie P10.60B wynika z zastosowania opcji innego backendu. Generic nie wykonuje tu tonemap_sdr. Porównanie z 1.19.0 nie wykazało regresji. Bez dodatkowych eksportów i benchmarków.

## Budowa i kontrola

Zweryfikowano listy SHA-256 RC i L10f. Zabezpieczono stan lokalny, różnice i dane poza wydaniem. Prywatny def_layout.json zgodny z kopią. Python 3.14.7, build_portable_release.py, ZIP według przepisu RC, build_sfx_exe.py i create_corresponding_source_archives.py. Bez przebudowy komponentów natywnych. Kod GPMF w źródłach aplikacji, sześć migawek natywnych, zależności, licencje i README_REBUILD.md w załącznikach. Generator potwierdził gotowość źródeł. Bez niezależnej kompilacji od zera. Kontrola runtime drzewa i dystrybucji OK. 19 testów provisioningu, licencji i pinów zaliczonych po usunięciu błędu konfiguracji Git w środowisku testów. ZIP przeszedł CRC i porównanie bajtowe z zawartością EXE. SFX 6595/6595, brak różnic i brakujących plików.

## AutoUpdate

Pełny EXE 1.19.0 zgodny z GitHub SHA-256 19997f6e8f6503eca02df9b21b6c959f7e35a9e8f56dc112e884a79b7d4fe173. Izolowane katalogi użytkownika, instalacji i skrótów. Harness wywołał moduł AutoUpdate z zainstalowanej 1.19.0 przy działającym GUI. Lokalny feed HTTP na loopback, wykrycie, pobranie pełnego EXE i kontrola SHA-256 poprawne. Harness zamknął stare okno, instalator poczekał na zakończenie procesu, zweryfikował payload i uruchomił GUI v1.19.1 — 6d023d2. Potwierdzono znacznik startu i zamknięcie procesów. Bez klikania banera GUI.

Testowe pliki kolejki, układu, presetu, TTF i PNG identyczne po aktualizacji. Pierwotna asercja identyczności wszystkich plików nie przeszła dla preferencji. Osobna kontrola JSON potwierdziła zachowanie języka i flagi aktualizacji oraz wyłącznie oczekiwane dopisanie auto_update_last_* z wersją 1.19.1. Rzeczywistej instalacji nie aktualizowano. Publiczny feed sprawdzony z current_version 1.19.0, wykrycie i ponowne pobranie EXE z weryfikacją SHA-256 poprawne.

## Microsoft Store

Osobny etap. Według P10.60B pozostają dane Partner Center, certyfikacja i pełny test aplikacji w pakiecie. Bez publikacji MSIX, kluczy i certyfikatów.

Pierwsze sprawdzenie API po zmianie Latest zwróciło up_to_date. Po 15 sekundach ponowienie zwróciło update_available. Potwierdzono brak procesów testowych.
