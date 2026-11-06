# RAPORT — GUI: motywy Jasny / Ciemny (paleta SportCamEvaluator)

Data: 2026-11-06. Repozytorium: `C:\_DEV\SportCamHUD-generic` (bez worktree, bez operacji destrukcyjnych).
Zrzuty i surowe wyniki: `Raporty/RAPORT_GUI_LIGHT_DARK_EVALUATOR_THEME_assets/` (`shots/*.png`, `results/*.json`).

**Wynik: PARTIAL** — wszystkie scenariusze A–M przeszły (10/10 scenariuszy harnessu, 29/29 testów jednostkowych motywu),
ale dwa punkty nie zostały sprawdzone w pełni (patrz „NOT TESTED” w sekcji 9/10).

> Uwaga o Git: `.git` w tym katalogu wskazuje na usunięty worktree (`C:/_DEV/SportCamHUD/.git/worktrees/SportCamHUD-generic-p2c`),
> więc `git status / branch / rev-parse` kończą się błędem `fatal: not a git repository` (znany stan, zob. pamięć projektu).
> Przed edycją zrobiono kopie plików (scratchpad) i edytowano z zachowaniem końców linii (CRLF/LF).

---

## 1. Dotychczasowy mechanizm motywów

* `SettingsTab` budowała combo „Motyw” z `QStyleFactory.keys()` (`windows11`, `windowsvista`, `Windows`, `Fusion`) — nazwy techniczne Qt.
* Combo **nie było nigdzie podłączone** (żadne `setStyle`/`setPalette`). Wartość trafiała tylko do `ui_theme` w
  `%APPDATA%\SportCamHUD\app_preferences.json` po „Zapisz ustawienia” i nic z niej nie korzystało.
* Faktyczny wygląd = domyślny styl `windows11` Qt 6.11, który **podąża za schematem kolorów Windows** (jasny/ciemny, także
  automatyczna zmiana po zachodzie słońca). Wcześniejsza łatka (`theme_contrast.py` + `RenderTab._apply_theme_colors`) tylko
  korygowała część etykiet przy zmianie palety — nie było wyboru użytkownika.
* Efekt: w ciemnym schemacie Windows statystyki pod paskiem postępu bywały czarne na ciemnym tle.

## 2. Wdrożony ThemeManager

Nowy centralny moduł: `src/gui/qt/theme_manager.py` (jedyne miejsce ze stałymi kolorów motywu).

* `ThemePalette` (dataclass) — tokeny: `bg, panel, panel2, line, fg, muted, disabled_fg, accent, accent_fg, accent_hover,
  selection, selection_fg, success, success_chunk, danger, warning, info`. Instancje `LIGHT`, `DARK`.
* `ThemeManager.install(app, name=None)` / `.apply(name)` — natychmiastowe zastosowanie bez restartu:
  1. `QStyleHints.setColorScheme(Light|Dark)` — **przypięcie schematu** (zmiany motywu Windows/pory dnia nie docierają do Qt),
  2. `QApplication.setPalette(...)` — Jasny: platformowa paleta jasna (`QPalette()`); Ciemny: **kompletna** paleta (wszystkie role
     i grupy, żeby Qt nie domieszał kolorów platformy),
  3. `QApplication.setStyleSheet(...)` — Jasny: pusty (zero zmian); Ciemny: spójny QSS (okno, zakładki, QGroupBox, QLabel,
     QComboBox + lista, QSpinBox/QDoubleSpinBox, QLineEdit, QCheckBox, QRadioButton, QSlider, QPushButton/QToolButton, QProgressBar,
     QListWidget/QTreeWidget/QTableWidget, QHeaderView, QScrollArea/QScrollBar, QMenu/QMenuBar, QToolTip, QStatusBar,
     QMessageBox/QDialog; stany hover / selected / focus / disabled / checked). Znaczniki ✓ i strzałki rysowane `QPainter` i cache'owane jako PNG w katalogu TEMP,
  4. przemapowanie twardo zakodowanych kolorów w stylach pojedynczych widgetów (tylko Ciemny, z rolami surface/text/border):
     `remap_stylesheet()`; w Jasnym oryginalne napisy są przywracane **bez zmian**,
  5. strażnik: `colorSchemeChanged` oraz (tylko w Ciemnym) filtr zdarzeń `ApplicationPaletteChange/ThemeChange` ponownie wymuszają wybrany motyw.
* Brak jakiejkolwiek logiki zależnej od godziny/daty (test `test_theme_code_has_no_time_of_day_logic`).
* `themed_html()` — kolory rich-textu w karcie pliku (Wczytywanie); `current_palette()`.
* Migracja: `migrate_saved_theme()` (start aplikacji) zamienia zapisane `windows11/windowsvista/Windows/Fusion/…` na `Jasny`
  (brak klucza = domyślnie Jasny). Realny plik użytkownika (`ui_theme: "Fusion"`) **nie był dotykany** przez testy (harness używa izolowanego `APPDATA`);
  zmigruje się przy pierwszym normalnym uruchomieniu.
* Motyw dotyczy wyłącznie widgetów: nie tworzy/nie zeruje D3D11, cache HUD, telemetrii, podglądu ani eksportu.

## 3. Palety

Jasny = dotychczasowy wygląd (paleta platformowa windows11, bez QSS). Wartości zmierzone: Window `#f3f3f3`, Base `#ffffff`, Highlight `#0067c0`.

| token | Jasny | Ciemny (SportCamEvaluator) |
|---|---|---|
| bg | #f3f3f3 | **#16181d** |
| panel | #ffffff | **#1f222a** |
| panel2 | #ffffff | **#262a34** |
| line | #a0a0a0 | **#343946** |
| fg | #000000 | **#e8eaf0** |
| muted | #595959 | **#8e95a6** |
| accent | #0067c0 | **#4da3ff** (hover #7cbcff, tekst na akcencie #0b1220 — jak w ttk SportCamEvaluator) |
| selection | #0067c0 / #fff | #2d4a6e (zaznaczony wiersz z `main_window.py` SportCamEvaluator) |
| success (Start, postęp) | #2e7d32 (chunk #2e8b57) | #51cf66 (chunk #1f6b42) |
| danger (STOP, błędy) | #c62828 | #ff6b6b |
| warning | #8a5a00 | #ffa94d (`qp` SportCamEvaluator) |
| info | #0b5cad | #74c0fc |

Kontrast tokenów tekstowych (WCAG, na bg / panel / panel2): Ciemny fg 14.8/13.2/11.9, muted 5.9/5.3/4.8, success 8.9/7.9/7.2,
danger 6.4/5.7/5.2, warning 9.3/8.4/7.5, info 9.0/8.1/7.3; Jasny fg 18.9/21/21, muted 6.3/7/7, success 4.6/5.1/5.1, danger 5.1/5.6/5.6.
Test `test_text_tokens_are_readable_on_every_surface` pilnuje ≥ 4,5:1.
Kolory eksportu (`EKSPORTUJ` #d44000, zielony Start, czerwony STOP, zielony „Zapisz ustawienia”) pozostają bez zmian w obu motywach.

## 4. Zmienione pliki

Nowe:
* `src/gui/qt/theme_manager.py` — ThemeManager, palety, QSS, remapowanie, migracja.
* `tests/test_gui_theme_manager.py` — 21 testów (normalizacja/migracja, paleta Evaluatora, kontrast tokenów, natychmiastowość, odporność na zmianę schematu Windows, brak logiki czasu, zapis w Ustawieniach, geometria Jasnego po cyklu Jasny→Ciemny→Jasny).
* `Raporty/RAPORT_GUI_LIGHT_DARK_EVALUATOR_THEME.md` + `…_assets/`.

Zmodyfikowane (minimalne łatki):
* `src/gui/qt/application.py` — `migrate_saved_theme()` + `ThemeManager.install(app)` przed utworzeniem okien.
* `src/gui/qt/tabs/settings_tab.py` — combo „Motyw” = `Jasny`/`Ciemny`, zmiana natychmiast (`_on_theme_selected`), zapis `ui_theme` przez „Zapisz ustawienia”, odtwarzanie z migracją; usunięty import `QStyleFactory`.
* `src/gui/qt/tabs/render_tab.py` — `_apply_theme_colors` korzysta z tokenów (`muted`, tło/chunk/obramowanie paska postępu w Ciemnym), podłączony `theme_changed`. Jasny: wartości jak wcześniej.
* `src/gui/qt/tabs/load_tab.py` — rich-text karty pliku przez `_html()`/`themed_html()` (Jasny bez zmian) + odświeżenie po zmianie motywu.
* `src/gui/qt/license_dialog.py` — panel licencji: biały/czarny w Jasnym (jak było), kolory motywu w Ciemnym.
* `src/gui/qt/theme_contrast.py` — tylko docstring.
* `tests/test_gui_theme_contrast.py` — dostosowany do ThemeManager (wybór motywu zamiast flipowania schematu; test „czarny tekst na ciemnym” przepisany: teraz sprawdza, że defekt jest neutralizowany).
* `tools/rtx_hud_gui_theme_check.py` — istniejący harness GUI rozszerzony o scenariusze motywów (patrz sekcja 6), izolację profilu (`APPDATA`, `LOCALAPPDATA`, `TELEM_CONFIG_DIR`), zrzuty, audyt kontrastu na pikselach, porównanie pikselowe, A/B FPS.

Nietknięte (wymóg): DLL, rendery NVIDIA/Intel/AMD/CPU/Generic, FFmpeg, `def_layout.json`, preset użytkownika, mapy, telemetria, logika kolejki, `C:\_DEV\SportCamHUD`.

## 5. Zrzuty

Katalog `Raporty/RAPORT_GUI_LIGHT_DARK_EVALUATOR_THEME_assets/shots/` (1872×1057, okno zmaksymalizowane). Na dysku; `*.png` są w `.gitignore`, więc nie wejdą do commita.

| widok | Jasny | Ciemny |
|---|---|---|
| Wczytywanie | `light_load.png`, `light_load_card.png` | `dark_load.png`, `dark_load_card.png` |
| Projekt | `light_project.png` | `dark_project.png` |
| Rendering | `light_render.png` | `dark_render.png` |
| Ustawienia | `light_settings.png` | `dark_settings.png`, `restart_dark_settings.png` |
| Eksport w toku (statystyki) | `switch_03_export_light.png` | `dark_render_running.png`, `switch_04_export_dark.png` |
| Po eksporcie | — | `dark_render_finished.png` |
| Kolejka | — | `dark_queue_pending.png`, `dark_queue_expanded.png`, `dark_queue_expanded_list.png` |
| Lista rozwijana / menu / dialog | `light_combo_popup.png`, `light_context_menu.png`, `light_message_box.png` | `dark_combo_popup.png`, `dark_context_menu.png`, `dark_message_box.png` |
| Przełączanie na żywo | `switch_00…`, `switch_02…`, `switch_06…` | `switch_01…`, `switch_04…`, `switch_05…`, `switch_dark_*.png` |
| Referencja przed zmianą | `baseline_*.png` | — |

## 6. Wyniki testów przełączania (prawdziwe GUI, produkcyjne `main()`, realny eksport NVENC na RTX 5070 Ti)

Harness: `python tools/rtx_hud_gui_theme_check.py parent` → `THEME_PASS`, kod wyjścia 0; wszystkie 10 procesów potomnych: exit 0, `MAIN_RETURNED`, brak traceback.
Dane: **niekanoniczne** `K:\GoPro\2026-11-01\GX010414.mp4` + `2026-11-01_12-56-20.fit` (pliki z `BENCHMARKS.md` nie istnieją na tej maszynie; to nie jest benchmark wydajnościowy).

| Test | Scenariusz | Wynik |
|---|---|---|
| A. start Jasny | `startup_light` (16 kontroli) | PASS |
| B. start Ciemny | `startup_dark` (38 kontroli) | PASS |
| C. Jasny → Ciemny | `live_switch` | PASS (zastosowane natychmiast) |
| D. Ciemny → Jasny | `live_switch` | PASS |
| E. zapis + restart | `persist_save` + `persist_restart` | PASS: stare `Fusion` → `Jasny` w pliku; wybór Ciemny działa od razu; **nie** zapisuje się przed „Zapisz ustawienia”; po zapisie `ui_theme=Ciemny`; po restarcie zastosowany Ciemny |
| nowy profil | `default_new` | PASS: Jasny, bez tworzenia pliku preferencji |
| F. zmiana motywu Windows | `live_switch` (symulacja na poziomie Qt) | PASS dla symulacji — **NOT TESTED na realnym przełączeniu Windows** (patrz niżej) |
| G. przełączenie podczas eksportu | `live_switch` | PASS: 4 przełączenia + 2 symulowane flipy OS w trakcie eksportu 200 s; licznik klatek rósł (72 → 719 → 1325 → 2191), ten sam `RenderTab`, worker żywy, anulowanie zakończone poprawnie |
| H. rozwinięta kolejka | `startup_dark` | PASS (patrz zastrzeżenie) |
| I–L. Wczytywanie/Projekt/Rendering/Ustawienia | `startup_*`, `live_switch` | PASS (zrzuty, audyt kontrastu) |
| M. dialogi, menu, listy rozwijane | `startup_*` | PASS (kontrast tekstu 11,1–15,0:1 w Ciemnym) |

Dodatkowo:
* Brak ponownej inicjalizacji D3D11/NVENC/cache HUD podczas przełączeń: 0 wpisów logu odpowiadających wzorcom init/reset przed i po (`G4`).
* Czas `apply()`: 235 / 422 / 344 / 406 ms (jednorazowo, w wątku GUI; eksport nie jest wstrzymywany).
* Zmiana motywu Windows: stan systemu w trakcie testów = jasny (`AppsUseLightTheme=1`). Zmiana ustawienia Windows to modyfikacja ustawień systemowych, więc **nie została wykonana**. Zamiast tego symulowano ją tym, co robi Qt po zmianie
  w Windows: `QStyleHints.setColorScheme(przeciwny)` + zdarzenia `ThemeChange` dla okna i zakładki — wybrany motyw pozostał (`F1`, `F2`: schemat Qt wrócił do wybranego, paleta bez zmian).
* H: kolejka NVIDIA nie ma snapshotu trim (zadanie z kolejki wyrenderowałoby cały 30-min film), więc zadanie w kolejce **nie zostało uruchomione**. Wiersz „ukończony” zbudowano z zadania dodanego realnie (`_on_add_to_queue`), któremu ustawiono status `done` i statystyki z prawdziwego eksportu, który wcześniej się zakończył (FPS), a czasy/moc są wartościami testowymi (22/29 W, 0,012 Wh). Rozwinięcie i rysowanie przeszły przez produkcyjny kod `_queue_job_text`.

## 7. Kontrast statystyk (piksele, `widget.grab()`/zrzut okna; próg 4,5:1)

| Element | Jasny | Ciemny |
|---|---|---|
| `lbl_stats` (klatki, %, FPS, QP, QP avg, moc W, śr./max, energia Wh, czas, ETA, komunikaty) — bezczynny | 17,9 | 17,3 |
| `lbl_stats` podczas eksportu | 18,4 | 17,3 |
| `lbl_stats` po zakończeniu eksportu | — | 17,3 |
| tekst na pasku postępu | 17,9 | 11,9 |
| `lbl_queue_status` | 4,93 | 6,96 |
| lista kolejki (oczekujące / rozwinięte szczegóły „done”) | — | 12,2 / 4,62 (wiersz `done`: pierwszy plan 4,80) |
| karta pliku (Wczytywanie): rozdzielczość, kodek, GPMF, FIT/GPX, wynik QP, badge | — | ≥ 4,54 (najniżej: etykieta błędu QP 4,54) |
| lista rozwijana / menu kontekstowe / MessageBox | 14,2 / 14,8 (menu, box) | 11,1 / 11,3 / 15,0 |

Audyt wszystkich widocznych `QLabel/QCheckBox/QRadioButton/QGroupBox` każdej zakładki (Ciemny): **0** poniżej 4,5:1 (47–53 widgety na zakładkę).
Pierwszy audyt Ciemnego wykazał realne błędy (etykiety info o sprzęcie 1,06:1, podpisy suwaków ~3:1, kolory w karcie pliku) — naprawione centralnym remapowaniem.
Przyciski kolorowe (eksport/dane) są raportowane osobno i zgodnie z wymaganiem **zachowują swoje kolory**: `EKSPORTUJ` 4,45, `STOP` 3,88, przyciski danych GPMF/FIT ≈ 4,3; `Wczytaj` w Ciemnym ≥ 4,5 po lekkim przyciemnieniu błękitu akcentu (patrz ryzyka).
W Jasnym audyt jest tylko informacyjny (wygląd ma pozostać identyczny): istniejące etykiety poniżej 4,5:1 to m.in. `IN:`/`OUT:` (żółty/czerwony na jasnym tle, 1,4/2,2), podpisy suwaków (~4,1), „Wczytano pomyślnie” (3,4) — **stan sprzed zmian, nietknięty** (do osobnego zadania).

## 8. Zgodność z GUI SportCamEvaluator

* Kolory 1:1 z `gui/theme.py`: bg `#16181d`, panel `#1f222a`, panel2 `#262a34`, line `#343946`, fg `#e8eaf0`, muted `#8e95a6`, accent `#4da3ff` (test `test_dark_palette_is_sportcamevaluator`).
* Z `gui/main_window.py` przejęto też: zaznaczenie `#2d4a6e`, hover akcentu `#7cbcff`, tekst na akcencie `#0b1220`, kolor ostrzeżeń `qp` `#ffa94d`, nagłówki/zakładki (nieaktywna = muted na panel, aktywna = fg na panel2), style `clam`-owe: płaskie przyciski panel2 z ramką line.
* Framework SportCamHUD nie zmieniony (PySide6/Qt); Tkinter nie użyty. Funkcjonalne kolory SportCamHUD (zielony Start/postęp, czerwony STOP/błędy, ostrzeżenia, pomarańczowe akcenty suwaków i przycisków eksportu) zachowane i dostosowane tylko tam, gdzie wymagał tego kontrast.
* Różnice względem Evaluatora: tam używany jest ttk `clam`; tu odpowiednik w QSS. Kolory wskaźników `I/P/B/cambi/score` nie mają odpowiednika w SportCamHUD i nie zostały użyte.

## 9. Wyniki regresji

* **Jasny = dotychczasowy wygląd, pikselowo:** porównanie zrzutów „przed zmianą” (ThemeManager wyłączony, schemat Qt wymuszony Light) z Jasnym po zmianach — 4 zakładki (Wczytywanie z kartą pliku, Projekt, Rendering, Ustawienia): `max_diff=0`, `MAE=0.0`, `different_pixels=0` (z 1 978 704 px każda).
* **FPS / eksport** (ten sam realny eksport 600 klatek, NVENC 5M, trzy osobne procesy): bez ThemeManagera **283,5 FPS**, Jasny **284,0 FPS**, Ciemny **281,0 FPS** (różnica −0,9 % — w granicach szumu pojedynczego krótkiego przebiegu); wall 3,36 / 3,34 / 3,36 s. Wcześniejsze przebiegi tej samej serii: 282,9 / 283,0 / 283,5.
* **Przełączanie w trakcie eksportu:** brak zatrzymania, brak błędów, brak re-inicjalizacji D3D11/NVENC (sekcja 6).
* **Testy jednostkowe motywu:** `tests/test_gui_theme_manager.py` + `tests/test_gui_theme_contrast.py` → **29 passed**.
* **Szersze testy GUI** (19 plików: bootstrap, ustawienia, render_tab, load_tab, kolejka, v3–v5): 197 passed, **9 failed — wszystkie niezwiązane z motywem i istniejące wcześniej**: `test_gui_logic_degree_export_settings_cleanup` (3: `SettingsTab._ensure_disk_persistence` nie istnieje także w kopii przed zmianami), `test_render_tab::test_encoder_options` (oczekuje wpisu `generic` w liście encoderów), `test_render_tab_hdr_info_label` (5: widoczność `lbl_hdr_source_info`). Te same testy uruchomione na kopii źródeł przywróconych z backupów (sprzed zmian) również padają (kopia dała łącznie więcej awarii z powodu braków środowiska — dowód jakościowy, nie 1:1). Nie naprawiano (zakres).
  Dwa testy motywu padały tylko po załadowaniu testu, który wymusza platformę `offscreen` (brak schematu kolorów w tej platformie) — testy uodpornione na platformę.
* Pozostałe suity (renderer AMD/NVIDIA/Intel, parytet pikseli HUD) **NOT TESTED** — kod rendererów nie był zmieniany.

## 10. PASS / PARTIAL / FAIL

**PARTIAL.**

Zaliczone: Jasny/Ciemny jako jedyne opcje, natychmiastowe zastosowanie, zapis + restart, migracja starych wartości, domyślny Jasny, brak automatycznej zmiany (przypięcie schematu Qt), jasny wygląd pikselowo identyczny, kontrast statystyk i etykiet ≥ 4,5:1 w obu motywach, przełączanie w trakcie eksportu bez regresji FPS i bez re-inicjalizacji GPU.

**NOT TESTED / NOT PROVEN:**
* Realne przełączenie motywu w ustawieniach Windows (tylko symulacja po stronie Qt; system był jasny).
* Wypełnione strony edytora właściwości (zaznaczony wskaźnik), `icon_picker`, okno logowania Garmin/dialogi plików systemowych (natywne), `video_preview` w trybie pełnoekranowym — nie sprawdzane wzrokowo w Ciemnym; ich style są ciemne z założenia lub przechodzą przez to samo remapowanie, ale to NIE ZOSTAŁO zweryfikowane zrzutem.
* Wiersz „ukończony” kolejki zbudowany z realnego zadania ze statystykami testowymi; faktyczne uruchomienie kolejki NVIDIA nie było testowane (bez snapshotu trim).
* Kanoniczne zbiory z `BENCHMARKS.md` — niedostępne na tej maszynie; FPS pochodzi z zestawu niekanonicznego i dotyczy wyłącznie porównania motyw vs. brak motywu.
* Prawdziwy zapis z użyciem produkcyjnego pliku preferencji użytkownika (testy w izolowanym profilu; plik użytkownika nadal ma `Fusion` i zostanie zmigrowany przy pierwszym uruchomieniu).

**Ryzyka / uwagi:**
* Remapowanie kolorów w Ciemnym działa na stylach ustawianych przez `setStyleSheet` (filtr `Polish/StyleChange`, tylko w Ciemnym — w Jasnym brak filtra i brak narzutu). Kolory ustawiane inaczej (rysowanie własne w `paintEvent`, `QPalette` w kodzie, rich-text poza kartą pliku) nie są przechwytywane.
* W Ciemnym błękitny akcent pod białym tekstem jest lekko przyciemniany (`#0078d4`→`#0075cf`, kontrast ≥ 4,7) — dotyczy badge `#1`, przycisku `Wczytaj`; kolory eksportu (pomarańcz/zieleń/czerwień) nie są ruszane.
* W Jasnym z zasady nic nie zmieniono, więc istniejące słabokontrastowe etykiety (np. `IN:/OUT:`) pozostają; do osobnego zadania.
* Zrzuty PNG są w `.gitignore` (leżą w katalogu raportu, ale nie trafią do commita bez `-f`).

## Izolacja backendów

Zmiany wyłącznie w warstwie GUI Qt (`src/gui/qt/**`), testach i narzędziu harnessu. Brak zmian w `runtime/*`, `src/native/*`, `src/ffmpeg/*`, DLL, rendererach, telemetrii, mapach, kolejce, `def_layout.json` i presetach. Zmiana motywu nie dotyka ścieżek AMD/NVIDIA/Intel/CPU/Generic; AMD smoke nie był wymagany (brak zmian we współdzielonym kodzie renderera).
