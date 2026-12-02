# RAPORT P10.56A3 — zakończenie internacjonalizacji PL/EN (SportCamHUD)

Data: 2026-12-02 · Gałąź: `main` · Commit końcowy: `e0f3b21b250d2d03be709ead50a4b1b47f501967` (`P10.56A3: complete PL/EN GUI localization`)
Commit wejściowy: `aad6ee892b090543bf9d70bcf173ce1dd9b3c068` (origin/main == lokalny HEAD w chwili startu; `git fetch` — brak nowych commitów).
Runtime: Python 3.14.7, Windows 11 (26300), AMD (Generic D3D11 / AMF), locale systemu pl-PL.

**STATUS: PASS** — z jedną pozycją oznaczoną **NOT PROVEN** na prawdziwym EXE (patrz „Ograniczenia”: automatyczny wybór *angielskiego* z języka Windows).

## 1. Stan wejściowy

- Working tree zawierał niezatwierdzone zmiany z etapów P10.56A/A2 oraz wiele niepowiązanych plików (raporty, narzędzia, katalogi budowania). Przed pracą wykonano niezależną kopię (`C:\_DEV\SportCamHUD_backup_p10_56a3_20261202_131301`; istniejące kopie nie były nadpisywane).
- Zadanie: dokończyć istniejącą implementację (QTranslator + katalogi JSON), nie projektować od nowa. Bez `git add .`/`-A`, bez `reset --hard`, `clean`, rebase, force-push.

## 2. Diagnoza

1. **Przyczyna główna luk w angielskim GUI:** `tr()` korzystało z `QCoreApplication.translate`; wywołania `tr()` na poziomie modułu/klasy (importowe) wykonywały się przed `install_language`, więc pozostawały po polsku (np. etykiety ikon, listy wyborów, domyślne nazwy).
   Naprawa: leniwe, bezpośrednie wyszukiwanie w wybranym katalogu (`i18n._runtime_messages`), niezależne od chwili importu.
2. **Komunikaty domenowe** (budowane w modułach niezależnych od Qt, np. `project_preparation`, `qp_post_export`, `export_ranges`, integracje, monitoring) zostają po polsku w logach i testach; tłumaczone są **w punktach wyjścia do GUI** funkcją `tr_text()` (dopasowanie dokładne → szablony `{N}` → linia po linii → grupy rozdzielone `", "`).
3. Nie tłumaczono tekstów użytkownika, nazw telemetrii z danych (FIT/GPMF) ani zapisanych etykiet HUD; identyfikatory wewnętrzne i klucze ustawień bez zmian.

## 3. Zmienione pliki (commit `e0f3b21`, 41 plików, +3387/−1186)

- Rdzeń: `src/gui/qt/i18n.py` (nowy), `src/gui/qt/translations/en.json`, `pl.json` (nowe), `tests/test_ui_localization.py` (nowy).
- GUI: `main_window.py`, `models.py`, `hardware_info.py`, `garmin_login.py`, `license_dialog.py`, `mp4_inspector.py`, `application.py`, `tabs/{load,render,settings}_tab.py`, `_mixins/{indicator,preset,preview,project,render,sync}_mixin.py`, `widgets/{data_stream_bar,discrete_slider,export_frame_preview,icon_picker,property_editor,seek_bar,telemetry_sync_panel,trim_bar,video_preview}.py`.
- Domena (tylko teksty/ścieżki tłumaczenia, bez zmiany logiki): `src/gui/export_queue.py`, `src/gui/hud_preparation.py`, `src/integrations/{auto_telemetry_preflight,strava}.py`, `src/monitoring/power_stats.py`, `src/qp_post_export.py`, `src/render_progress.py`.
- Pakowanie/dokumentacja: `tools/build_portable_release.py` (kontrola katalogów tłumaczeń i `qtbase_pl.qm`; dołączanie `README_PL.md`), `tools/sfx_launcher/SportCamHUDLauncher.cs`, `tools/generic_d3d11_real_export.py` (harness wywołuje `install_language`), `README.md`, `README_PL.md`.
- **Nie zmieniano:** DLL/PYD, silników renderowania/kodowania, `def_layout.json`, prywatnej konfiguracji, MP4/FIT/GPX. Nie wydzielano audio (LIVE MUX bez zmian).

## 4. Liczba tłumaczeń (stan końcowy)

| Katalog | Wpisów |
|---|---|
| `en.json` (źródło PL → EN) | **1605** |
| `pl.json` (źródło EN → PL) | **84** |
| Razem | **1689** |

Test `test_catalogs_keep_template_arguments` potwierdza zgodność argumentów `{N}` w obu katalogach.
Statyczny audyt literałów `tr()`: brak brakujących kluczy poza `Status: {0}` i `GPU: {0} ({1})` (identyczne w PL i EN — wpis zbędny).

## 5. GUI faktycznie sprawdzone

**A. GUI z załadowanym projektem kanonicznym (offscreen, izolowane katalogi użytkownika)** — wszystkie zakładki, kliknięty każdy strumień danych (41 wskaźników utworzonych), zebrane wszystkie teksty (etykiety, przyciski, podpowiedzi, combo, placeholdery, okna dialogowe):
- EN: **890** unikalnych tekstów, flagowane jako polskie: **2** (oba fałszywe/harnessowe: komunikat o `freeze_support` ze skryptu testowego oraz słowo „Minutes”) — po poprawkach `project_mixin`/`render_tab` nie wynikają z produktu.
- PL: 905 tekstów. Porównanie PL↔EN: pozostałe teksty identyczne w obu językach to nazwy techniczne, ID, nazwy danych z FIT/GPMF, licencje, nazwy dostawców (kontrolowane ręcznie).
- Przed poprawkami (stan z początku zadania) w EN flagowanych było 553 z 906 tekstów.

**B. Domyślne etykiety nowych wskaźników** (`_create_indicator` na pustym layoucie, 24 klucze, PL i EN): `Time/Czas`, `Distance/Dystans`, `Altitude/Wysokość`, `Heart rate/Tętno`, `Cadence/Kadencja`, `Power/Moc`, `Ambient temperature/Temp. otoczenia`, `Battery/Bateria`, `Exposure time/Czas naświetlania`, `Temperature/Temperatura`, `Map/Mapa`, `Speed/Prędkość`, `COMPASS/KOMPAS`, `GRADE/NACHYLENIE`, `LEAN/PRZECHYŁ`, FIT: `Speed/Prędkość`, `Altitude/Wysokość`. Etykiety pochodzące z nazw pól FIT (`Heart Rate`, `Cadence`) oraz klucze bez nazwy (`accel_x_text`) są danymi/identyfikatorami — celowo nie tłumaczone, takie same w obu językach.

**C. Prawdziwy EXE (UI Automation, okno zakładek)** — EN: 4 zakładki (Load/Project/Export/Settings), **223 elementy, 0 polskich**; PL: 104 elementy w zakładkach Wczytywanie + Ustawienia (polski oczekiwany). Okna dialogowe w EN i PL: ostrzeżenie o konflikcie „Startowy preset”, informacja o restarcie po zmianie języka.

## 6. Pakiet lokalny (nie opublikowany w Releases)

Budowa: `tools/build_portable_release.py --commit e0f3b21` → ZIP → `tools/build_sfx_exe.py`. Pliki w `F:\_DEV\p10_56a3_pkg\` (poza repozytorium):
- `SportCamHUD-1.16.1-p10-56a3-e0f3b21-win64-portable.zip` — 681 342 894 B, SHA-256 `afe34288f5888e9752f26746fcc14f71c17bb24ed5582ad40cc2bcaf46a741ff`, 7059 plików, `testzip()` = OK.
- `exe\SportCamHUD-1.16.1-p10-56a3-e0f3b21-win64.exe` — 681 546 182 B (stub .NET + payload + trailer), build_id `1.16.1-e0f3b21-afe34288f5888e97`.
- Kontrola katalogów: `src/gui/qt/translations/{en,pl}.json` (1605 / 84 wpisów, niepuste), `PySide6/translations/qtbase_pl.qm` i `qtbase_en.qm`, `README.md`, `README_PL.md` — obecne.
- `--sfx-verify`: rc=0, 7056 plików zweryfikowanych, `missing=0`, `mismatch=0`, `tmp_leftovers=0`.

## 7. Prawdziwy EXE offline — wyniki (izolowany profil: APPDATA/LOCALAPPDATA/TEMP/instalacja w `F:\_DEV\p10_56a3_pkg\run`)

Profil zasilono **kopiami** realnych ustawień (preferencje, kolejka, `def_layout.json`, 10 presetów); dane użytkownika w prawdziwym profilu nie były zmieniane (hashe przed/po identyczne).

| Kryterium | Wynik |
|---|---|
| Pierwsze uruchomienie (ekstrakcja ~7048 plików) | PASS, 223 s; okno główne po ~5 s od startu |
| Automatyczny wybór języka z Windows (bez `ui_language`) | **PASS dla PL** (system pl-PL → GUI polskie, nic nie zapisano w preferencjach). **NOT PROVEN dla EN na prawdziwym EXE** — nie wolno zmieniać języka Windows; gałąź EN pokryta testem jednostkowym z symulowanym językiem systemu |
| Ręczna zmiana języka w prawdziwym GUI (Ustawienia → Język → English → Zapisz) | PASS: myszą wybrano „English”, zapis → `ui_language=English`, komunikat o restarcie |
| Trwałość po restarcie | PASS: po restarcie GUI w pełni angielskie (223 elementy, 0 polskich); następnie przełączenie na „Polski”, zapis, restart → GUI polskie |
| Brak okien konsoli | PASS: zero okien klasy `ConsoleWindowClass` w drzewie procesów (próbkowanie co 0,5 s); `conhost.exe` ukryte, bez okien |
| stdout/stderr | PASS: **0 bajtów / 0 bajtów** (EXE, wszystkie uruchomienia, w tym 291 s reinstalacji) |
| Opcjonalne logowanie eksportu | PASS (ustawienie): przełącznik „Zapisuj logi eksportu / Write export logs” w GUI zapisał `export_logging_enabled=false` i `amd_export_logging_enabled=false`; brak plików logów eksportu poza `sfx_launcher.log`. Właściwy log eksportu: patrz §9 (harness, flaga włączona) |
| Zachowanie ustawień/układów/presetów | PASS: `--sfx-reinstall` na zmodyfikowanej kopii (`def_layout.json`, preset) — hashe `def_layout`, preset, preferencje, kolejka i plik użytkownika **identyczne** przed/po; log: `kept user file` |
| „Offline” | PASS z zastrzeżeniem: proxy ustawione na martwy port, **0 połączeń zdalnych** w drzewie procesów (psutil). Nie wymuszono blokady na poziomie zapory (brak uprawnień administratora) |
| Portable ZIP (rozpakowany, `python.exe -s -E SportCamHUD.py`) | PASS: okno w ~27 s, brak konsoli, katalogi tłumaczeń obecne. Uwaga: bezpośredni start `python.exe` (poza launcherem EXE, który ustawia tryb cichy) drukuje 3614 B logów startowych na stdout — zachowanie istniejące, nie dotyczy EXE |

Uwaga: magazyn poświadczeń Windows (klucz Esri) jest wspólny dla procesu i został tylko odczytany (GUI pokazało „Klucz zapisany”); nic nie zmieniano.

## 8. Testy (celowane, bez benchmarków, bez pełnego pytest)

- `tests/test_ui_localization.py` — **11 passed**.
- Zestaw celowany (24 pliki: lokalizacja, ustawienia, kolejka, postęp, QP, HUD prep, preflight, power, runtime release, izolacja danych, HDR…): **290 passed, 3 skipped, 13 failed** (49 s).
  Wszystkie 13 niepowodzeń to **istniejące wcześniej błędy historyczne**: te same 13 testów (`test_auto_telemetry_preflight_suite` ×3, `test_power_final_snapshot`, `test_telemetry_status_transitions`, `test_export_gpmf_and_qp_summary` ×8) padają identycznie na czystym HEAD `aad6ee8` (osobny worktree, usunięty). Nie naprawiano.
- Wykluczono z uruchomienia `tests/test_auto_telemetry_source_order.py`: błąd importu klasy `TelemetryOrchestrator`, której nie ma także w HEAD (test przestarzały, historyczny).
- Kompilacja (`py_compile`) wszystkich zmienionych plików: OK.

## 9. Eksport kanoniczny PL/EN (kod mógł dotknąć eksportu/HUD → powtórzono)

Harness `tools/generic_d3d11_real_export.py`, MP4/FIT/layout kanoniczne `GX020079`, 60 klatek, ten sam przygotowany cache map (`cache_a2`), `--encoder generic --bitrate 40M --resolution source --rotation auto --profile balanced`:

| | PL | EN |
|---|---|---|
| Kod wyjścia | 0 | 0 |
| Klatki (`ffprobe -count_frames`) | 60 | 60 |
| Kodek/profil | HEVC Main 10, 3840×2160, yuv420p10le, bt2020nc/arib-std-b67 (HLG) | identycznie |
| Obrót | Display Matrix (180°) zachowany | identycznie |
| Audio | AAC LC (LIVE MUX, `[LIVE MUX] exit=0`), 93 pakiety | identycznie |
| Routing | `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `fallback_reason=none`, adapter AMD Radeon (TM) Graphics | identycznie |
| VBR | `Default VBR` (bitrate 64,45 Mb/s w obu) | identycznie |

- Skróty klatek zdekodowanych: **PL = EN 60/60**; **runs a3 = wcześniejsze runs a2 60/60 (PL i EN)**; skrót strumienia audio PL = EN.
- Wydajność **nie była celem** (brak benchmarku): wall 8,1 s / 7,2 s dla 60 klatek, oznaczone wyłącznie informacyjnie.

## 10. Publikacja kodu

- Commit `e0f3b21` utworzony z nazwanych, przejrzanych plików (36 zmodyfikowanych + `i18n.py`, `translations/{en,pl}.json`, `tests/test_ui_localization.py`, `README_PL.md`). W dodanym diffie brak prywatnych ścieżek/współrzędnych.
- `git push origin main`: `aad6ee8..e0f3b21`; po push `HEAD == origin/main == e0f3b21b250d2d03be709ead50a4b1b47f501967`.
- README: `README.md` (EN) — link Download do `releases/latest`, przełącznik `**English** | [Polski](README_PL.md)`, opis języka w Ustawienia → General; `README_PL.md` — link Download, przełącznik `[English](README.md) | **Polski**`, dodano zdanie o wyborze języka (Ustawienia → Ogólne, zapis, restart).
- Wydania (Releases) **nie** publikowano — zgodnie z poleceniem.

## 11. Ograniczenia, luki, ryzyko

- **NOT PROVEN:** automatyczny wybór angielskiego z języka Windows na prawdziwym EXE (system pl-PL; zmiana języka Windows poza zakresem). Zweryfikowano: gałąź PL na EXE oraz logikę wyboru testem jednostkowym.
- Pozostałe luki: ścieżki rzadkich błędów (Garmin/Strava/Esri HTTP, Core Temp/HWiNFO/Intel, SmartSync, QP parser) mają wpisy katalogowe i punkty `tr_text`, ale nie były wywołane w żywym GUI; wskaźniki z nazwą-identyfikatorem (`accel_x_text`) wyświetlają identyfikator w obu językach (zachowanie dotychczasowe); 65 wywołań `tr()` z argumentem dynamicznym zweryfikowano tylko przez zrzuty GUI; język jest stały na proces (zmiana wymaga restartu — zgodnie z projektem).
- Katalogi: mogły zostać nadpisane 4 istniejące wpisy w `en.json` przy dodawaniu partii b7 (tłumaczenia przejrzane, sensowne).
- Brak sprzętu NVIDIA i Intel: **NOT TESTED** (zmiany nie dotykają natywnych backendów; eksport sprawdzono tylko na Generic/AMD).
- Ryzyko regresji: niskie dla eksportu (identyczne skróty klatek względem a2); średnie-niskie dla GUI (nowa ścieżka `tr()`/`tr_text`; testy celowane + zrzuty GUI).
- Poza commitem pozostają niepowiązane zmiany robocze (celowo nie dodane): usunięte pliki śledzone (stare raporty `RAPORT_*.md`, `debug/*`, kopie `*.bak`/`.dll.bak*`, `.coverage`, `scratch/.gitkeep`) oraz nieśledzone: `Raporty/*`, `tools/*` (narzędzia diagnostyczne/analizy), `tests/test_generic_gpu_hud_*`, `src/native/generic/.../tg_gpu_hud.*`, katalogi budowania (`python/`, `portable_manifest.json`, `build_meta.json`, `START_HERE.txt`…), `runtime/common/telemetry/`, `runtime/generic/redistribution/`. Dotyczą innych zadań (GPU HUD, sprzątanie scratch) lub są artefaktami budowy; wymagają osobnej decyzji właściciela.

## 12. Artefakty

- Pakiety: `F:\_DEV\p10_56a3_pkg\` (ZIP + `.sha256`, EXE + `.sha256`, `sfx_build_info.json`, profil testowy `run\`, `run_zip\`; tymczasowe `stage\` i `zip_extract\` usunięto po testach).
- Eksporty kanoniczne: `C:\_DEV\scratch\p10_56a_mt\runs_a3\{pl,en}\result\` (MP4, `ffprobe.json`, `video.framehash`, `export.log`).
