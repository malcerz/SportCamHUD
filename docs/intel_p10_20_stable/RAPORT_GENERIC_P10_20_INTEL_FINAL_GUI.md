# RAPORT P10.20: końcowa kontrola GUI Intel i wersja stabilna

**Data:** 2026-11-21
**Wynik: PASS**
**Stanowisko:** Surface Laptop 5 (`SURFACEMAL`), i7-1265U, Intel Iris Xe, `PCI\VEN_8086&DEV_46A8`, sterownik 32.0.101.7085.
**Kopia sprawdzona:** `C:\_DEV\SportCamHUD_Intel_P10_19_run2`
**Wersja stabilna:** `C:\_DEV\SportCamHUD_Intel_P10_20_STABLE`
**Dowody:** `Raporty\P10_20_evidence\` (logi, `preview_samples.jsonl`, zrzuty GUI, skrypty testowe)

Zastępuje wcześniejszą wersję tego raportu (BLOCKED, sesja bez powłoki). Teraz powłoka i sterowanie GUI były dostępne.

## 1. Kontrola stanu: PASS
- GPU: wyłącznie Intel Iris Xe (0x8086). Brak innego adaptera.
- Runtime: `python\python.exe` (3.14), `libmpv-2.dll`, FFmpeg `runtime\common\ffmpeg\ffmpeg.exe`, 388 DLL. Kopia stabilna ma identyczne 388 DLL.
- SHA-256 run2 vs `RUN2_POST.json` (P10.19): 6427 plików porównanych, 0 brakujących, 0 zmienionych.
  - 3 pliki dodatkowe: `tools/apply_intel_sync.py`, `tools/rollback_intel_sync.py`, `tools/verify_intel_sync.py`. Mają znaczniki czasu z 14:38, czyli sprzed kopii, i nie są w manifestach P10.19. To narzędzia z workflow P10.19, poza ścieżką programu. Nie są moje.
- Moje zmiany w run2: tylko dodatki w `Raporty\` (ten raport, `P10_20_evidence`). Przypadkowo uruchomiony REPL (przez `open_application`) utworzył 23 pliki `.pyc` w `python\Lib`. Usunąłem je. Niczego innego w run2 nie zmieniałem.
- Kod źródłowy, DLL i FFmpeg bez zmian.

## 2. Podgląd GPU: 24 puste próbki (122 z 146) — NIE jest to defekt
**Czym są „próbki".** To nie są próbki GPU tap. To licznik timera 250 ms w harnessie `queue_guarded.py`. Co 250 ms, gdy `render_tab._rendering` jest True, sprawdza on `hud_preview_label.pixmap()`. „Pusta" znaczy: label nie miał jeszcze pixmapy. 146 próbek × 0,25 s ≈ 36,5 s, czyli cały eksport.

**Stan z P10.19:** sam tap dostarczył 67/67 klatek (1000/15), 0 błędów, 0 `dropped_busy`, 2,2 aktualizacji/s, mediana odstępu 0,44 s, maks. 0,66 s.

**Przed pierwszą klatką, podczas eksportu czy przy kończeniu.** Wszystkie przed pierwszą klatką. Kod ustawia na starcie `hud_preview_label.setText("Renderowanie...")` (`render_tab.py:3387`). Tekst to nie pixmapa, więc `pixmap()` jest null do przybycia pierwszej klatki tap. Pixmapa jest czyszczona dopiero w `_end_render`, który najpierw zeruje `_rendering` (`render_tab.py:7411` i `7517`), więc timer przy kończeniu niczego nie zlicza.

**Brak danych czy pusty obraz.** To brak danych w momencie próbkowania (label w stanie tekstowym). Żaden obraz nie był pusty.

**Dowód bezpośredni.** Harness z P10.19 nie zapisywał indeksów. Zrobiłem kopię harnessu (tylko narzędzie testowe, nie kod aplikacji) z zapisem każdej próbki (`queue_guarded_p10_20.py` → `preview_samples.jsonl`). Eksport 120 klatek:
- 46 próbek, 22 niepuste, **24 puste**: indeksy 1–24, czyli 0–5,9 s od pierwszej próbki.
- Wszystkie 24 mają tekst `Renderowanie...`.
- Pierwsza niepusta: indeks 25 (5,91 s). Ostatnia próbka (indeks 46, 11,44 s) jest niepusta.
- **0 pustych po pierwszej niepustej.** Podczas eksportu i przy kończeniu pustych próbek nie ma.
- Liczba pustych (24) jest taka sama jak w P10.19, mimo innej długości eksportu. Zgadza się to z oknem startowym: dispatch → pierwsza zakodowana klatka trwało w P10.19 ok. 5,5 s (16:41:38,2 → 16:41:43,7 ≈ 22 próbki).
- Ograniczenie: dla samego P10.19 nie mam logu per próbka. Rozbicie tam wynika z osi czasu logu i z powtórzenia na 120 klatkach.

**Płynność w zwykłym GUI.** Podgląd HUD działa podczas eksportu. Statystyki tap z eksportu GUI: 17/17 dostarczone, 0 błędów, 0 dropped, 1,45 akt./s, mediana odstępu 0,71 s, maks. 0,87 s. Tap przechwytuje co 15. klatkę, więc częstotliwość podglądu skaluje się z tempem kodowania. W GUI było to ok. 15–18 FPS (podglądu 1,45/s), w harnessie 33 FPS (2,2/s). Różnica w FPS: GUI miało włączone wskaźniki FIT (16 prostokątów, 46% powierzchni) i pracowało na baterii. Nie zbadałem tego głębiej, więc to hipoteza, nie wniosek.

Implementacji nie zmieniano. Defektu nie potwierdzono.

## 3. Zwykłe GUI: PASS
Sterowanie rzeczywistą myszą i klawiaturą (computer use) na izolowanej instancji run2 (własny `TELEM_CONFIG_DIR`, `APPDATA`, `LOCALAPPDATA`; profil użytkownika nietknięty). Zrzuty: `P10_20_evidence\gui\`.

| Punkt | Wynik |
|---|---|
| Otwarcie GX010418.MP4 | OK (okno wyboru pliku, wpis ścieżki). Aplikacja dopasowała FIT `2026-11-02_14-55-08.fit`, zaakceptowałem domyślną aktywność |
| Przygotowanie HUD i pierwsza klatka | OK. Po „Wczytaj" pasek postępu **na tej samej karcie** (status „Budowanie wykresów i podglądu HUD…"), po ok. 10 s karta Projekt z HUD na pierwszej klatce. Nie widziałem osobnego ekranu Wczytywanie ani okna Przygotowywanie wskaźników (zrzuty co kilka sekund, więc zdarzenie krótsze niż odstęp zrzutów mogłem pominąć) |
| Mapa, kompas, wskaźniki, wykresy | OK: mapa satelitarna z trasą, kompas, prędkościomierz, przechył, wykresy cadence i heart rate, wskaźniki tekstowe. Obraz prosto |
| Generic Intel | OK: lista Encoder = auto / intel / cpu / generic. Po wyborze `generic` eksport poszedł na `generic_d3d11`, `hevc_qsv`, Intel Iris Xe, `fallback_reason=none` |
| Profile FAST / BALANCED / QUALITY | OK: Szybki, Jakość i Zbalansowany przełączają się, UI odzwierciedla wybór. Eksport szedł na `balanced` |
| Podgląd przed eksportem | OK (patrz zrzut `gui_projekt_hud_preview.jpg`) |
| Dodanie do kolejki bez auto-startu | OK: zadanie `OCZEKUJE`, po 5 s brak ffmpeg i brak pliku wyjściowego |
| Start | OK: `EKSPORTOWANIE`, klatka 120/5649, podgląd odświeżany na żywo (różne klatki w odstępie sekundy) |
| Stop | OK: `ANULOWANO` w ok. 0,4 s, ffmpeg zakończył się rc=0, podgląd wrócił do wideo. Częściowy plik `.tmp.mp4` zachowany z założenia aplikacji (`[PARTIAL KEPT]`) |
| Bezpieczne zamknięcie (X) | OK: `GUI closeEvent complete`, `aboutToQuit`, 0 procesów python/ffmpeg/ffprobe/mpv |

Uwagi:
- Pierwsze zadanie w kolejce dostało status BŁĄD, bo wpisałem pełną ścieżkę w pole „Plik wyjściowy", które przyjmuje nazwę pliku. Aplikacja skleiła ją z katalogiem filmu (`C:\GoPro\...\20261102-1455.C:\_DEV\...`), a walidacja słusznie odrzuciła to z komunikatem „Katalog wyjściowy nie istnieje". Nic nie zostało zapisane. To mój błąd wprowadzania. Niezależnie warto wiedzieć, że wklejenie ścieżki bezwzględnej daje takie złożenie (nie oceniam tego jako defektu).
- Dwa pierwsze podejścia do „Wczytaj" trafiły w przycisk „Wyczyść" (zła współrzędna, mój błąd). Efekt: wyczyszczone pola, nic więcej.
- Nie testowałem edycji układu wskaźników ani przeciągania elementów. To poza zakresem zadania.

## 4. Krótki test kolejki (120 klatek): PASS
Kanoniczny harness `queue_guarded.py` (kopia z logowaniem podglądu; patrz sekcja 2), `run_p10_20_q.ps1 -N 120 -Name queue120`.
- Limity: `[P10.1 HARD LIMIT] max_frames=120`, `[P10.5 LIMIT AND MODE GUARD] env=120 frames=120 rect_count=9`.
- Wynik: `finish: frames=120 packets=120`, ffprobe 120 klatek, job `done`, wall 12,2 s, output_validation `valid`.
- Intel `hevc_qsv`, adapter Intel Iris Xe, `fallback_used=false`, `fallback_reason=none` (brak fallbacku CPU).
- AUTO RECTS: `selected=RECTS reason=auto_intel_hevc_qsv_pillow_validated`, 9 prostokątów, 26,4%, 0 naruszeń.
- Main10 HLG: `yuv420p10le`, `arib-std-b67`, `bt2020`, 3840×2160, profil Main 10.
- VBR: `bitrate=40000000 max=50000000 buffer=80000000`, przyjęte 40000/50000 kbps.
- AAC LIVE MUX: `[GENERIC D3D11 LIVE MUX] audio=copy`, AAC 48 kHz stereo, 187 pakietów, av_delta −14,7 ms.
- Podgląd: 8/8 tap dostarczone, 0 błędów.
- Plik: 21 525 069 B. SHA-256 `072B9270…D54500`.
- Procesy po teście: 0 (`processes_after.json`), `[PROBE] shutdown complete`, exit 0. Bateria 31% podczas testu (zasilanie z baterii).
- Test 1000 klatek z P10.19 nie był powtarzany.

## 5. Wersja stabilna: PASS
- Katalog: `C:\_DEV\SportCamHUD_Intel_P10_20_STABLE`. Utworzona robocopy z run2 (6790/6790 plików, 0 błędów), plus dwa pliki P10.18 w `Raporty` i `WERSJA_STABILNA_P10_20.txt`.
- Nie kopiowano niczego do `SportCamHUD-intel`. Skróty użytkownika nie zostały przełączone. Kod i DLL bez zmian.
- Runtime Intel, 388 DLL, FFmpeg, MPV, Generic: zachowane (kopia identyczna z run2).
- Manifest: `STABLE_MANIFEST_SHA256.json`, 6516 plików, SHA-256 manifestu `1188B19527FBDEAF7356116D0B42130A8E2F62C98E2248C88183D7A199A30A60`. Porównanie z run2: 0 zmienionych. Różnice to tylko oczekiwane dodatki (2 pliki P10.18, `WERSJA_STABILNA_P10_20.txt`, `STABLE_MANIFEST` poza spisem). Pominięte: `__pycache__`/`*.pyc`, sam manifest, raport P10.20 i potwierdzenie ntfy (powstały po manifeście).
- Raporty w `Raporty\`: **P10.17**: `P10_17_INTEL_SYNC.patch` (osobnego raportu .md P10.17 na tym komputerze nie ma), **P10.18**: raport i ntfy, **P10.19**: raport i artefakty, **P10.20**: ten raport i `P10_20_evidence`.
- Test uruchomienia z kopii stabilnej przez `Start_SportCamHUD.cmd` (izolowany profil): okno `SportCamHUD v1.15`, responsywne, łagodne zamknięcie rc=0, 0 procesów po. Nowo powstałe `.pyc` (244) usunąłem z kopii.
- **Ścieżka uruchomienia:** `C:\_DEV\SportCamHUD_Intel_P10_20_STABLE\Start_SportCamHUD.cmd`
  (diagnostyka: `Start_SportCamHUD_Diag.cmd`; wprost: `python\python.exe -s -E SportCamHUD.py` z katalogu stabilnego).

## 6. Integralność oryginału: PASS
- `C:\_DEV\SportCamHUD-intel`: 6728 plików, SHA-256 porównane z `SOURCE_INTEL_POST.json` (P10.19) przed i po pracy: **0 brakujących, 0 zmienionych, 0 dodatkowych** (6425 plików porównanych po wyłączeniu cache/Raporty/pycache). Najnowszy plik z 2026-11-20 18:22.
- `C:\_DEV\SportCamHUD-generic`: nie dotykany. Najnowszy plik z 2026-11-20 12:33.
- Manifesty: `P10_20_evidence\SOURCE_INTEL_P10_20_PRE.json`, `integrity_PRE.json`.

## 7. Procesy i finalizacja
Wszystkie testy zakończone. Eksport 120 klatek sfinalizowany (MP4 `valid`). Eksport GUI zatrzymany przez Stop (częściowy `.tmp.mp4` w `C:\_DEV\P10_20_tests\GUI_real2`, poza programem). Po każdym teście 0 procesów python/ffmpeg/ffprobe/mpv. Jeden przypadkowy `python.exe` (REPL z `open_application`) zakończyłem ręcznie.

## 8. ntfy
Wysyłka na `<ntfy-topic>` z wynikiem i ścieżką raportu. Potwierdzenie: `Raporty\P10_20_NTFY_CONFIRMATION.txt`.

## Ograniczenia
- Dla P10.19 nie ma logu per próbka. Przyczyna 24 pustych wynika z osi czasu i jest potwierdzona bezpośrednio na powtórzeniu (120 klatek).
- GUI sprawdzone na jednym materiale (GX010418.MP4) z dopasowanym FIT; test jednej konfiguracji, zasilanie z baterii.
- Zrzuty GUI robione co kilka sekund; zdarzenia krótsze niż ten odstęp mogłem pominąć.

## Wynik końcowy: **PASS**
