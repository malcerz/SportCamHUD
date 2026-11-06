# Generic D3D11 GPU Preview Tap — walidacja DLL (clang) i gotowość do przeniesienia

Data: 2026-11-01. Gałąź `feature/generic-d3d11-p2f-workers`, HEAD `a108a75` + niezapisane zmiany (zachowane), bez nowych worktree. Sprzęt: jedyny GPU to NVIDIA GeForce RTX 5070 Ti (sterownik 32.0.16.1088); poza nim tylko wirtualne adaptery (Microsoft Basic Render, USB Mobile Monitor). Nie zmieniano: HUD, licznika, NVML, kodowania NVENC, live mux. Brak zmian optymalizacyjnych w tym etapie (zmiany tylko w narzędziach testowych).

Dane: `K:/SportCamHUD_bench_20261101_preview/validation/`. Skróty DLL: zainstalowany (clang) `6eae9ab1…725c5`, poprzedni MSVC `b5d74cdf…c1b123` (= wersja z git HEAD), rebuild skryptem `79e58c45…ec092e8`.

## Wynik

| # | Sprawdzenie | Wynik |
|---|---|---|
| 1a | ABI: `tg_get_abi_version`=1, `tg_verify_libav_abi` (FFmpeg 9.0.1: avcodec 63.1.101, avformat 63.1.101, avutil 61.1.101) | **PASS** |
| 1b | Układ struktur C (clang, nagłówek) = ctypes: rozmiary i offsety wszystkich pól 8 struktur | **PASS** 169/169 (`Raporty/generic_abi_layout_check_20261101.py`; sprawdzono układ clang, układ MSVC x64 nie był liczony osobno) |
| 1c | Eksporty: wszystkie dotychczasowe (12) zachowane + 4 nowe `tg_preview_*`; zależności: tylko system/UCRT, d3d11/dxgi/d2d1/ole32 i przypięte DLL FFmpeg; brak libgcc/libstdc++/winpthread (statycznie) | **PASS** |
| 1d | Eksport HEVC Main10 HLG (4K, GX010411), 300 i 1800 klatek | **PASS** — profil Main 10, AAC LC kopiowane live; MD5 wideo/audio identyczne z DLL MSVC |
| 1e | Eksport 8-bit Main (źródło 4K yuv420p, BT.709 tv, wytworzone z GX010411: 12 s, hevc_nvenc) | **PASS** — profil Main, `yuv420p`, 300 klatek; MD5 wideo identyczny: clang+podgląd = clang OFF = MSVC OFF (`61749893…`) |
| 1f | Cancel: w klatce 20 (przed pierwszym podglądem), w klatce 200 (podgląd ON), w klatce 600 (podgląd OFF) + restart w tej samej sesji GUI | **PASS** ×3 — worker kończy się, restart 100 klatek HEVC+AAC, brak procesów ffmpeg/python po teście, brak Traceback |
| 1g | Bezpośrednie testy DLL przez C ABI (`Raporty/generic_dll_validation_20261101.py`): brak pliku, plik nie-wideo, pusta ścieżka, katalog, nieparzysty rozmiar, nieznany enkoder, za mała `struct_size`, poprawny open po błędach, podwójny open, configure poza stanem/za mała struktura/zły rozmiar, undersized bufor w `poll`, cancel z drugiego wątku, 4 cykle open→finish, `poll` po `finish`, 120 klatek przy równoległym `poll` z drugiego wątku | **PASS** 35/35 (clang zainstalowany i rebuild); poprzedni MSVC: 13/14, jedyny FAIL „preview exports present” (oczekiwany) |
| 1h | Podgląd wyłączony/przełączany w trakcie: off@150, on@450 (900 klatek) | **PASS** — brak blokady, przerwa w klatkach podglądu tylko w oknie OFF (3,2 s), 41/41 przechwyceń bez błędów, wideo MD5 = eksport OFF (`12517ea1…`); FPS 94,4 vs 95,8 (−1,4%) |
| 1i | Fallback starszego DLL bez GPU tap (override `.prev`) z podglądem ON | **PASS** — log „unavailable … older build”, eksport kończy się rc=0, MD5 `82536bb9…` jak zwykle, brak podglądu (brak re-dekodowania); GUI nie dostaje błędu |
| 2a | GUI: obraz z HUD, orientacja i proporcje | **PASS** — klatki 10-bit (rot 180°) i 8-bit (bez obrotu) proste; aspekt wyświetlony 1,7771 vs 1,7778 (KeepAspectRatio), pixmapa mieści się w etykiecie; MAE względem dekodowanego MP4: 1,03 (10-bit), 1,12 (8-bit) |
| 2b | GUI: brak obcinania wskaźników | **PASS** — podgląd to pełna klatka 3840×2160 → 960×540, cały HUD widoczny na `gui_window.png` (zrzut okna offscreen: brak fontów systemowych, więc etykiety UI są kwadratami; to artefakt platformy offscreen, nie podglądu) |
| 2c | GUI: zamykanie/ponowne uruchomienie | **PASS** — dwuklik/pełny ekran otwiera i zamyka się, cancel+restart w sesji, proces harnessu kończy się sam; **NOT TESTED**: ręczne zamknięcie okna aplikacji przez użytkownika podczas eksportu |
| 2d | Brak regresji FPS | **PASS z zastrzeżeniem**, patrz niżej |
| 3a | Generic + NVENC (RTX 5070 Ti), Main10 i Main | **PASS** (macierz zdolności obu DLL identyczna: hevc_nvenc Main10 OK, Main OK) |
| 3b | Generic + AMF (`hevc_amf`, `amf_native`) | **NOT TESTED** — brak GPU AMD (próba `hevc_amf` na NVIDIA: `avcodec_open2 failed`, oczekiwane) |
| 3c | Generic + QSV (`hevc_qsv`) | **NOT TESTED** — brak GPU Intel (`QSV derivation from the D3D11 device failed`, oczekiwane) |
| 4a | Rollback | **PASS** — `.prev` ma ten sam skrót co git HEAD; załadowany przez `TELEM_GENERIC_DLL_OVERRIDE` i użyty w eksportach/testach DLL (Main10 i Main, MD5 identyczne); odtworzenie: `copy telem_d3d11_generic.dll.prev telem_d3d11_generic.dll` |
| 4b | Skrypt clang odtwarza bibliotekę | **PASS** — rebuild różni się od zainstalowanej tylko 6 bajtami (znaczniki czasu PE/eksportu); `.text/.rdata/.data/.pdata/.xdata/.idata` identyczne bajt w bajt; rebuild przeszedł 35/35 testów DLL i eksport 300 klatek z MD5 `82536bb9…` |

## Regresja FPS (1800 klatek, 3 powtórzenia, zainstalowany DLL, kanoniczny harness)

Mediana (min–max). Wszystkie 15 przebiegów: rc=0, MD5 wideo i audio identyczne z poprzednimi pomiarami.

| Konfiguracja | FPS | Eksport s |
|---|---|---|
| OFF 4 w., poprzedni DLL (MSVC) | 83,23 (80,72–83,48) | 25,47 |
| OFF 4 w., zainstalowany (clang) | 83,16 (81,11–83,32) | 25,40 |
| Podgląd GPU tap 4 w., zainstalowany | 81,06 (80,96–81,24) | 26,04 |
| OFF 6 w., zainstalowany | 96,51 (96,00–96,97) | 22,56 |
| Podgląd GPU tap 6 w., zainstalowany | 95,13 (93,96–96,13) | 22,88 |

- Clang vs MSVC przy OFF: −0,1% (w szumie).
- Narzut podglądu: 4 w. −2,5% (rozrzut obu serii ≤ 3%, wszystkie 3 powtórzenia TAP poniżej odpowiadających powtórzeń OFF), 6 w. −1,4%. W poprzedniej sesji: −0,5% i −1,9%. Zakres narzutu: 0,5–2,5%; to nie jest zerowy narzut. Prawdopodobne źródło: wątek odpytujący co 20 ms (GIL) — niezmierzone, nie optymalizowano (zgodnie z zadaniem).
- **Uwaga:** poziom absolutny w tej sesji jest ~12% niższy niż w poprzedniej (83 vs 95 FPS przy OFF 4 w., 96,5 vs 106 przy 6 w.) — niezależnie od DLL i podglądu (poprzedni MSVC też 83). Przyczyny nie ustalono (stan maszyny/zegary; NOT INVESTIGATED). Porównania względne są wewnątrz jednej serii i przeplatane.
- Stary podgląd (FFmpeg re-decode) nie był powtarzany w tej sesji; poprzedni wynik 64,6 FPS dotyczy poprzedniej sesji.

## Zmiany w narzędziach (bez wpływu na produkcję)

`tools/generic_d3d11_real_export.py`: `--toggle-preview`, `--grab-gui-at` (zrzut okna + metryki etykiety + pełny ekran, w tym poprawka rekurencji `processEvents`); `Raporty/generic_preview_tap_bench_20261101.py` (konfiguracje `prev_off4`, `inst_*`); nowe: `Raporty/generic_dll_validation_20261101.py`, `Raporty/generic_abi_layout_check_20261101.py`. Błąd znaleziony i naprawiony w trakcie: pierwszy `--grab-gui-at` kończył się stack overflow z powodu rekurencji w harnessie (nie w DLL ani tapie).

## Ryzyka / NOT TESTED

- AMD (`hevc_amf`, `amf_native`) i Intel (`hevc_qsv`): **NOT TESTED** (brak sprzętu). Kod tapa jest podłączony także w gałęzi AMF-native; tap działa na powierzchni z `RENDER_TARGET|SHADER_RESOURCE`, a przy niepowodzeniu SRV sam się wyłącza.
- NVIDIA z innym sterownikiem/kartą (np. Pascal P400, Ada/Ampere): **NOT TESTED**.
- Toolchain: DLL jest zbudowany clangiem (brak MSVC na tej maszynie); nie wykonano pełnej matrycy P0–P2 (parity pre-encode, kill-worker, supervise) — wykonano zestaw z tego raportu. MD5 strumieni identyczne z MSVC dla wszystkich wykonanych eksportów.
- Wielo-GPU (wybór adaptera przy dwóch kartach): NOT TESTED.
- HLG w podglądzie nie jest mapowany tonalnie (jak w poprzedniej ścieżce); testowano tylko BT.2020 HLG i BT.709 tv.
- Interaktywne GUI (fonty, DPI, zamknięcie okna w trakcie eksportu): NOT TESTED; zrzut wykonano na platformie offscreen.
- Kadencja podglądu 5–7 Hz (zależna od szybkości eksportu) — bez limitu po stronie GUI.

## Gotowość do przeniesienia na pozostałe GPU

**Gotowe do prób na sprzęcie** (`runtime/generic/bin/telem_d3d11_generic.dll` + 5 DLL FFmpeg 9.0.1). Kolejność na nowym GPU:
1. `python -m src.ffmpeg.generic_d3d11 matrix --out caps.json` — adapter i enkoder muszą przejść probe (Main10 i Main).
2. `python Raporty/generic_abi_layout_check_20261101.py` i `python Raporty/generic_dll_validation_20261101.py OUT VIDEO --encoder <hevc_amf|hevc_qsv|hevc_nvenc> --adapter N` — oczekiwane 35/35.
3. Eksport 300 klatek z `--preview on --capture-preview` i `--preview off`: MD5 wideo musi być identyczne; sprawdzić `preview_first.png` (orientacja, HUD).
4. Dopiero potem matryca FPS (`python Raporty/generic_preview_tap_bench_20261101.py OUT --video V --fit F`, z `TAP_DLL`/`PREV_DLL` w środowisku; ścieżki nie są już zaszyte w skrypcie).
Rollback na każdej maszynie: `TELEM_GENERIC_DLL_OVERRIDE` na poprzednią DLL lub przywrócenie `.prev`; wyłączenie samego tapa bez zmiany DLL — brak (celowo: stara ścieżka dostępna tylko jako `TELEM_GENERIC_PREVIEW_MODE=ffmpeg`).

## Podsumowanie

**PASS:** ABI/zależności, układ struktur, Main10 i Main na NVENC, cancel/restart, błędne wejścia, przełączanie podglądu, fallback starego DLL, GUI (obraz/orientacja/proporcje/pełny ekran), rollback, odtwarzalność buildu. **NOT TESTED:** AMD, Intel, inne NVIDIA, wiele GPU, interaktywne GUI. **Zastrzeżenie:** narzut podglądu 0,5–2,5% FPS (nie zero); poziom absolutny FPS tej sesji niższy o ~12% z nieustalonej przyczyny.
