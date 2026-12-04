# RAPORT — P10.57C: przywrócenie natywnych okien wyboru plików Windows

**Status końcowy: PASS (zakres poprawki i walidacji natywnych okien). Wydanie 1.17.4: NOT DONE — na polecenie użytkownika w trakcie zadania („Nie kompiluj po tej poprawce, bo będzie potem kolejna”) pominięto podbicie wersji, budowę EXE/Portable ZIP i GitHub Release. Testy eksportu i benchmarki: NOT TESTED (poza zakresem, zgodnie z poleceniem).**

- Commit na `main`: `1e406b2` — *P10.57C: restore native Windows file dialogs* (push `00846f3..1e406b2`).
- Wersja aplikacji bez zmian: `1.17.3`.
- Link do wydania 1.17.4: brak (wydanie wstrzymane do kolejnej poprawki).

---

## 1. Stan wejściowy i przygotowanie

- Katalog: `C:\_DEV\SportCamHUD-generic`, gałąź `main`, HEAD przed zadaniem `7653442` (1 commit za `origin/main`).
- `git fetch origin` → `main` zaktualizowane przez fast-forward do `00846f386241fe11c08176f0cf8b26337c4b6360` (minimalny commit z zadania). Bez `reset --hard`, `clean`, `restore`.
- Lokalne zmiany: zmodyfikowany `def_layout.json` (prywatny layout) + nieśledzone raporty/artefakty. Zabezpieczono `def_layout.json` i jego diff w `K:\SportCamHUD_backup\P10_57C_20261204_114216\` (SHA-256 kopii = oryginał `BA4EEB38…019B`). Fast-forward nie dotykał tego pliku; hash po wszystkich testach (również po uruchomieniu i zamknięciu GUI) niezmieniony.
- Runtime: `tools/provision_runtime.py --check --no-download --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (28 wpisów `ok`; `intel/bin/avdevice-63.dll` i `avfilter-12.dll` mają w manifeście `required: false`, „not shipped”). NVIDIA Modern DLL `050b3d3d…4bb1` zgodna z pinem. Nic nie pobierano, DLL/PYD nie przebudowywano.
- Python: 3.14.6 (`.venv`).

## 2. Diagnoza

- `src/gui/qt/i18n.py`, `install_language()` (wprowadzone w `e0f3b21` P10.56A3 – lokalizacja PL/EN) ustawiało globalnie `app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)`. W efekcie wszystkie `QFileDialog.get*` otwierały okno Qt zamiast okna Windows.
- Przeszukanie repozytorium (`src`, `tests`, `tools`, pliki w katalogu głównym): **jedyne** wystąpienie `AA_DontUseNativeDialogs`; brak `QFileDialog.Option.DontUseNativeDialog`, brak `options=` przy wywołaniach `QFileDialog`, brak instancji `QFileDialog(...)` z własnymi opcjami. Wszystkie okna to statyczne `getOpenFileName(s)` / `getSaveFileName` / `getExistingDirectory`.
- Wpisy `QFileDialog\u0004…` w `translations/pl.json` dotyczą tylko okna Qt; pozostawiono je (nieszkodliwe, nie zmieniano mechanizmu lokalizacji).
- Aplikacja nie ma własnego mechanizmu zapamiętywania katalogów (brak `setDirectory`/`last_dir` w `src`); przy pustym katalogu startowym Qt używa ostatnio odwiedzonego katalogu w sesji — dotyczy obu rodzajów okien, więc zachowanie pozostaje.

## 3. Zmiana

| Plik | Zmiana |
| --- | --- |
| `src/gui/qt/i18n.py` | usunięto `app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)` (zastąpione komentarzem, że okna plików są natywne i używają języka Windows) oraz nieużywany import `Qt` |

Bez zmian: mechanizm PL/EN (`QTranslator` qtbase + katalog aplikacji, `tr()`), wygląd GUI, filtry, wywołania okien, silniki renderowania, LIVE MUX, VBR, DLL/PYD.

## 4. Testy

### 4.1 Sonda wszystkich typów okien (prawdziwe okna Windows, nie offscreen)

Harness (scratchpad, poza repozytorium) wywołuje rzeczywiste `install_language()` z wybranym językiem (bez zmiany preferencji użytkownika) i te same tytuły/filtry/argumenty co wywołania w aplikacji; klasa okna wykrywana przez `EnumWindows` dla PID procesu, potem `IDCANCEL`.

| Okno (miejsce w kodzie) | PL: klasa | EN: klasa / tytuł |
| --- | --- | --- |
| MP4/MOV, wiele plików (`load_tab._select_mp4`) | `#32770` | `#32770` „Select MP4 files” |
| FIT/GPX (`load_tab._select_telemetry`) | `#32770` | `#32770` |
| Grafika wskaźnika Lean (`property_editor`) | `#32770` | `#32770` |
| Font (`property_editor`) | `#32770` | `#32770` |
| Zapis presetu (`preset_mixin`, rodzic `None`) | `#32770` | `#32770` |
| Odczyt presetu (`preset_mixin`) | `#32770` | `#32770` |
| Eksport kolejki (`render_tab`) | `#32770` | `#32770` |
| Import kolejki (`render_tab`) | `#32770` | `#32770` |
| Plik wyjściowy MP4 (`render_tab`) | `#32770` | `#32770` |
| Domyślny folder eksportu (`settings_tab`) | `#32770` | `#32770` |
| Katalog ogólny / plik ogólny (`settings_tab`) | `#32770` / `#32770` | `#32770` / `#32770` |
| Katalog cache map (`settings_tab`) | `#32770` | `#32770` |

13/13 natywnych w PL i 13/13 w EN. Kontrola przed poprawką (atrybut wymuszony jak w starym kodzie): klasa `Qt6112QWindowIcon` (okno Qt) — potwierdza przyczynę i skutek poprawki.

### 4.2 Ręczna obsługa prawdziwych okien (computer-use, myszka/klawiatura)

Dane testowe: pliki-atrapy w `K:\P10_57C_dialog_test\Ścieżka żółć ąęń\` (nazwy z polskimi znakami, w tym `nie_pasuje.txt` do sprawdzenia filtrów).

**PL**

| Scenariusz | Wynik |
| --- | --- |
| MP4: wybór 3 plików Ctrl+klik (`jazda_łódź.mp4`, `klip_ćma.mov`, `trasa_źdźbło.MP4`) | PASS – zwrócone 3 pełne ścieżki z polskimi znakami; filtr pokazał tylko pliki wideo |
| FIT/GPX: pojedynczy plik dwuklikiem | PASS – `…/trening_ść.fit`; okno otwarte w ostatnim katalogu; widoczne tylko .fit/.gpx |
| Domyślny folder eksportu: wybór `Podkatalog źdźbło` | PASS |
| Eksport kolejki (zapis) z pełną ścieżką `…\kolejka_nowa_ń.telemqueue.json` | PASS |
| Katalog cache map na dysku sieciowym mapowanym Z: (udział SMB w LAN) | PASS – w drzewie widoczne wszystkie dyski mapowane i „Sieć”; zwrócono `Z:/native` |
| Plik ogólny – Anuluj | PASS – `("", "")` |
| MP4 ponownie – Esc | PASS – `([], "")`; okno otwarte w ostatnim katalogu (Z:) |

**EN** (tytuły i filtry po angielsku, przyciski/nawigacja w języku Windows – zgodnie z założeniem)

| Scenariusz | Wynik |
| --- | --- |
| MP4: nawigacja do innego dysku lokalnego (E:) w drzewie, następnie pojedynczy plik | PASS – `…/jazda_łódź.mp4` |
| Grafika wskaźnika: `ikona_ó.png` | PASS – filtr „Image files (…)” |
| Zapis presetu bez rozszerzenia (`układ_ż`) | PASS – zwrócone `…/układ_ż.json` (rozszerzenie dopisane z filtra) |
| Wybór katalogu ogólnego | PASS – `…/Podkatalog źdźbło` |
| Font – Anuluj | PASS – `("", "")` |

Procesy harnessu zakończyły się (`DONE`), bez błędów w stderr poza nieszkodliwym `KeyError` w pierwszej wersji timera sondy (poprawione w harnessie; nie wpływa na wynik).

### 4.3 Prawdziwa aplikacja (GUI, tryb PL – język z preferencji użytkownika)

- `SportCamHUD.py` (v1.17.3 + poprawka): kliknięcie pola MP4 na zakładce *Wczytywanie* → natywne okno Windows „Wybierz plik(i) MP4” z filtrem `Wideo (*.mp4 *.MP4 *.mov *.MOV)`; Anuluj – PASS.
- *Ustawienia* → „Wybierz” przy *Domyślny folder eksportu* → natywny wybór folderu, otwarty w bieżącym katalogu eksportu z ustawień; Anuluj – PASS.
- Zamknięcie okna: proces zakończony, brak procesów potomnych, brak tracebacków w stderr, `def_layout.json` niezmieniony.
- Trybu EN w pełnej aplikacji nie przełączano (wymagałoby zmiany prywatnych preferencji użytkownika); tryb EN pokryto harnessem z rzeczywistym `install_language('en')`.

### 4.4 Testy jednostkowe (offscreen, uzupełniające)

`pytest` dla 11 plików testów dotykających i18n/`QFileDialog` (`test_ui_localization`, `test_default_export_dir_settings`, `test_fit_gpx_remove_button`, `test_telemetry_sync_presets`, `test_visual_edit_and_lean_icon`, `test_settings_skip_pauses_persistence`, `test_layout_ownership_and_lean_calibration`, `test_render_tab_controls_cleanup`, `test_gui_recovery_states`, `test_p10_56f_fixes`, `test_auto_update`): **135 passed, 1 failed** (56 s).

- Niepowodzenie `test_render_tab_controls_cleanup.py::test_preview_alignment_project_vs_render` (`assert 896 == 701`, szerokość slotu podglądu) **występuje identycznie na wersji bazowej** `i18n.py` z HEAD (sprawdzone przez podmianę pliku i ponowny test) — błąd zastany, niezwiązany z P10.57C.

## 5. Nie wykonano / ograniczenia

- **Wydanie 1.17.4 (wersja, EXE, Portable ZIP, GitHub Release): NOT DONE** – wstrzymane poleceniem użytkownika; poprawka trafi do kolejnego wydania.
- Nośnik USB wymienny (DriveType 2): **NOT TESTED** – brak podłączonego nośnika; natywne okno pokazuje wszystkie woluminy z „Ten komputer” (lokalne A:–M:, X:; sieciowe T:, U:, V:, W:, Y:, Z:), dostęp do lokalnego E:/K: i sieciowego Z: potwierdzony.
- Ulubione/szybki dostęp: widoczne w drzewie natywnego okna (sekcja nad „Ten komputer”), nie klikano osobno.
- Obserwacja: po wpisaniu pełnej ścieżki do pliku w innym katalogu niż aktualnie wyświetlany, Qt zapamiętał jako ostatni katalog ten wyświetlany w oknie (E:), a nie katalog wpisanego pliku. Przy zwykłej nawigacji i klikaniu ostatni katalog zapamiętywany prawidłowo. Zachowanie Qt, niekrytyczne.
- Natywne okna używają języka Windows (przyciski „Otwórz/Anuluj” także w trybie EN) – zamierzone.
- Testy eksportu, benchmarki, LIVE MUX/VBR: nie dotyczy (bez zmian w tych ścieżkach).

## 6. Ryzyko regresji

Niskie. Zmiana usuwa jeden globalny atrybut aplikacji. Atrybut dotyczy też innych standardowych okien; w `src` używane są jeszcze `QColorDialog.getColor` i `QFontDialog.getFont` (`property_editor.py`). Sprawdzono je tym samym sposobem (rzeczywiste okna, wykrycie klasy): **z atrybutem i bez – identycznie okno Qt `Qt6112QWindowIcon`** (Qt 6 na Windows nie ma natywnego helpera dla tych okien), więc ich wygląd i zachowanie nie zmieniają się. `QMessageBox` nie korzysta z natywnych helperów na Windows. Testy zastępujące `QFileDialog` przez monkeypatch działają bez zmian.

## 7. Artefakty

- Dane testowe (atrapy, kilka bajtów każdy) i logi harnessu na `K:\P10_57C_dialog_test` – **pozostawione**: usunięcie zostało zablokowane przez ochronę ścieżek środowiska agenta; do ręcznego usunięcia.
- Backup `def_layout.json`: `K:\SportCamHUD_backup\P10_57C_20261204_114216\` – zachowany.
- Raport: `C:\_DEV\SportCamHUD-raporty\Raporty\RAPORT_GENERIC_P10_57C_NATIVE_FILE_DIALOGS.md` oraz gałąź `reports`.
