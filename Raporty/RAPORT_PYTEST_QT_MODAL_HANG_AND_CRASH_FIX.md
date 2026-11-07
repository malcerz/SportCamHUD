# RAPORT — pytest: blokujące testy GUI (modalne okna) i crash 0xC0000005

Data: 2026-11-07 · start: HEAD `1b7a3c8` (po naprawie izolacji konfiguracji) · zmiany wyłącznie w testach

**Wynik: PASS.**

- Wszystkie sześć zawieszeń ma ustaloną przyczynę i jest naprawionych.
- Crash 0xC0000005 odtworzono minimalną sekwencją dwóch testów, potwierdzono mechanizm i go naprawiono.
- Dodatkowo znaleziono i naprawiono trzeci problem (zawieszenie `closeAllWindows`).
- Pełny zestaw GUI przechodzi w czterech kolejnościach oraz w szerokim wyborze `-k` **bez żadnego wykluczenia**: 0 TIMEOUT, 0 CRASH, 0 naruszeń izolacji.
- Pozostaje jeden jednorazowy crash podprocesu w `test_gui_v3_runtime_acceptance`, nieodtworzony w ~20 powtórzeniach: **NOT REPRODUCED** (pkt 2.3).

Wszystkie przebiegi prowadził watchdog (`scratchpad/qtfix/wd.py`):

- limit całkowity i limit bezczynności logu;
- zrzut stosów przez `faulthandler_timeout`;
- kończy wyłącznie własny proces pytest i jego dzieci (`taskkill /PID <własny> /T`);
- status PASS / FAIL / TIMEOUT / CRASH z kodem wyjścia i logiem.

Brak wielogodzinnych oczekiwań.

## 1. Przyczyny sześciu zawieszeń

Każdy test uruchomiony samodzielnie przed zmianą dawał **TIMEOUT**: zabity przez watchdog po ~80 s, `rc=1`. Zrzut stosu wątku głównego wskazał miejsce blokady.

| test | przyczyna (zrzut stosu) |
|---|---|
| `test_amd_decode_gui_switch.py::test_render_tab_amd_decode_switch` | `RenderTab._on_render` → `render_tab.py:5659` `QMessageBox.warning(…, "Brak wczytanego pliku wideo…")`. Modalne okno w trybie offscreen nie ma kogo zamknąć, więc pętla zdarzeń okna trwa w nieskończoność |
| `test_export_lifecycle_p1_fixes.py::test_cancel_then_immediate_render_blocked_until_stopped` | to samo miejsce; `MockController` testu nie ma `video_paths` |
| `test_render_progress_single_source.py::test_stale_cancelled_generation_cannot_replace_active_export_status` | to samo; `RenderTab` bez kontrolera |
| `test_render_progress_single_source.py::test_preview_stop_does_not_cancel_render` | to samo |
| `test_render_progress_single_source.py::test_render_tab_indeterminate_progress_mode_lifecycle` | to samo |
| `test_nvidia_displaymatrix_fast.py::test_64bit_large_box_handling` | **inna przyczyna, nie Qt**. Linia 233: `f.seek(5 GiB)` + `write` na zwykłym pliku NTFS. Komentarz testu zakłada plik rzadki, ale bez `FSCTL_SET_SPARSE` Windows fizycznie zapisuje ~5 GiB zer (minuty I/O). Każdy przerwany lub ukończony przebieg zostawiał 5 GiB w katalogu tymczasowym pytest |

### Pięć testów z modalnym ostrzeżeniem

- Testy powstały przed dodaniem do produkcji strażnika „eksport wymaga wczytanego, istniejącego pliku wideo”.
- Po samym zamockowaniu okna te testy nie mają szansy przejść: funkcja kończy się przed emisją `sig_render_requested`, a asercje testów tego właśnie oczekują.
- Pozostałe mechanizmy wskazane w zadaniu nie są przyczyną żadnego z sześciu przypadków, co pokazują zrzuty stosów: `QDialog.exec`, czekanie na sygnał, niezamknięte okna.

## 2. Crash 0xC0000005 i inne problemy zależne od kolejności

### 2.1 Crash (`test_gui_recovery_states`): przyczyna potwierdzona

**Minimalizacja.** Prefiks 70 plików odwróconej kolejności zredukowano algorytmem ddmin (10 przebiegów) do jednego pliku, a potem do dwóch testów:

```text
tests/test_indicator_config_parity.py::test_c_open_close_properties_does_not_mutate[speed_text]
tests/test_gui_recovery_states.py::test_connection_exception_restores_buttons[garmin]      -> CRASH rc=0xC0000005
```

Ostatecznie wystarczają dwa testy bez logiki Garmin (`tests/test_qt_teardown_regression.py`):

1. Test A zamyka panel właściwości (`on_properties_ready("", [], {})`) i porzuca `PropertyEditor`.
2. Test B wykonuje `QTest.qWait(100)`.

Wynik: CRASH 3/3.

**Mechanizm, wykazany eksperymentami** (każdy powtarzany 2–3 razy):

| wariant testu A | wynik |
|---|---|
| bez sprzątania (oryginał) | CRASH |
| `gc.collect()` na końcu (hipoteza GC) | CRASH, czyli hipoteza odrzucona |
| tylko `processEvents()` / tylko `sendPostedEvents()` po porzuceniu edytora | CRASH |
| bez `QCompleter` (hipoteza popupu completera) | CRASH, czyli hipoteza odrzucona |
| sam `DummyGUI` / sam pusty `PropertyEditor` / edytor z polami bez zamknięcia panelu | PASS |
| zaległe `deleteLater()` wykonane, gdy edytor jeszcze istnieje, potem porzucenie | **PASS** |
| zniszczenie edytora drogą Qt (`close` + `deleteLater` + `DeferredDelete`) | **PASS** |

**Przyczyna:**

1. Zamknięcie panelu wywołuje `PropertyEditor._clear_layout()`, które kolejkuje `deleteLater()` dla widżetów pól i zagnieżdżonych layoutów, wyjętych wcześniej przez `takeAt()`.
2. Test kończy się, a PySide niszczy bezrodzicielski edytor **synchronicznie**, przy utracie ostatniej referencji Pythona, gdy te odroczone usunięcia wciąż czekają w kolejce.
3. Następne przejście pętli zdarzeń, w dowolnym kolejnym teście, sięga do zwolnionych obiektów i proces pytest ginie.

W aplikacji edytor żyje tyle co okno, więc problem dotyczy tylko testów.

**Naprawa:**

- `tests/conftest.py`: każdy `PropertyEditor` utworzony przez test (18 miejsc w 12 plikach) jest trzymany do teardownu tego testu, a potem niszczony drogą Qt. Śledzenie instaluje się po kolekcji i przy każdym teście.
- Testy nie wymagały zmian. Zmiana próbna w `test_indicator_config_parity.py` została cofnięta.

**Weryfikacja:**

- regresja 3/3 PASS;
- para oryginalna `test_c…` + cały `test_gui_recovery_states.py` 2/2 PASS;
- oba pliki razem: 84 passed, 4 failed. Te 4 porażki to wcześniejsze, znane porażki `test_indicator_config_parity` (`test_a[iso_text|hr_text]`, `test_b[battery_text|compass]`).

### 2.2 Zawieszenie `QApplication.closeAllWindows()`: nowe znalezisko, przyczyna potwierdzona

W trakcie bisekcji pierwsza połowa prefiksu dawała **TIMEOUT** w teardownie `test_gui_recovery_states` (`isolated` → `qapp.closeAllWindows()`, brak ramek Pythona nad tym wywołaniem). ddmin (5 przebiegów) zredukował to do pary:

```text
tests/test_qp_analyzer.py::TestLoadTabQP::test_stale_result_discarded
tests/test_gui_recovery_states.py::test_tabs_wait_for_committed_project_and_ignore_generic_progress  -> TIMEOUT
```

**Przyczyna:**

- Test uruchamia dwie analizy QP. Pierwsza (celowo wolna, `sleep 0.15`) działa w wątku `threading.Thread`, którego domknięcie trzyma `self`, czyli pokazany `LoadTab`.
- Test kończył się po wyniku drugiej analizy, a pierwszy wątek wciąż działał. Ostatnia referencja do pokazanego `QWidget` znikała w wątku roboczym, więc destruktor widżetu Qt działał poza wątkiem GUI.
- Kolejny test blokował się na `closeAllWindows()`.

**Naprawa** (tylko w teście):

- test czeka na zakończenie wolnej analizy;
- dostarcza jej zaległy sygnał (teraz faktycznie sprawdza, że nieaktualny wynik nie nadpisał bieżącego);
- niszczy kartę w wątku głównym (`qt_cleanup`).

Dowód w obie strony:

- oryginalny test w tej parze: TIMEOUT;
- poprawiony: 3/3 PASS;
- oba pliki razem: 51 passed.

### 2.3 Jednorazowy crash podprocesu: NOT REPRODUCED

- **Wystąpienie:** w jednym z trzech szerokich przebiegów `-k` test `test_user_data_isolation::test_gui_runtime_acceptance_does_not_touch_real_user_files` zgłosił, że jego podproces pytest (`test_gui_v3_runtime_acceptance.py`) zakończył się `access violation`.
- **Stos:** `VideoPreview.get_physical_video_rect` → `get_video_rect` → import `src/gui/preview_transform.py`.
- **Powtórzenia:**
  - ten sam podproces bezpośrednio: 18/18 PASS;
  - szeroki wybór `-k`: 2/2 kolejne PASS;
  - łącznie 1 wystąpienie na ~20 przebiegów.
- **Ocena:** nie przypisuję przyczyny bez reprodukcji. Prawdziwe pliki użytkownika pozostały nienaruszone: test sprawdza je przed swoją asercją kodu wyjścia, a SHA256 po wszystkich przebiegach jest bez zmian.

## 3. Zmienione pliki (tylko testy; kod produkcyjny bez zmian)

**`tests/conftest.py`** — fixture opt-in (nie autouse, więc nic nie jest mockowane globalnie):

- `modal_spy`: zastępuje statyczne `QMessageBox.warning/information/critical/question` **jednego** testu i zapisuje (rodzaj, tytuł, treść). Okno niezadeklarowane przez `expect()` od razu zgłasza `AssertionError` zamiast blokować.
- `render_ready_controller`: minimalny stub kontrolera (istniejący plik wideo w `tmp_path`, stan „ready”, katalog eksportu w `tmp_path`), czyli to, czego wymagają produkcyjne strażniki `_on_render`.
- `qt_cleanup` / `dispose_qt`: deterministyczny teardown obiektów Qt testu (close, deleteLater, DeferredDelete).

`tests/conftest.py` — automatycznie:

- `_dispose_property_editors` (pkt 2.1).
- Izolacja z poprzedniego etapu bez zmian: APPDATA, LOCALAPPDATA, `TELEM_CONFIG_DIR`, prywatny `def_layout.json`, reset singletonu sygnałów, strażnik.

Pozostałe pliki:

| plik | zmiana |
|---|---|
| `tests/test_amd_decode_gui_switch.py`, `tests/test_export_lifecycle_p1_fixes.py`, `tests/test_render_progress_single_source.py` (3 testy) | stub kontrolera + `modal_spy` + `qt_cleanup`; dodatkowa asercja `modal_spy.calls == []`; wszystkie dotychczasowe asercje zachowane |
| `tests/test_render_progress_single_source.py` (nowy test `test_render_without_loaded_video_warns_and_does_not_start`) | ścieżka błędu GUI sprawdzona jawnie: dokładnie jedno ostrzeżenie „Eksport / Brak wczytanego pliku wideo”, brak żądania renderu |
| `tests/test_nvidia_displaymatrix_fast.py` | plik testowy oznaczany jako rzadki (`DeviceIoControl FSCTL_SET_SPARSE`) + asercja, że alokacja < 64 MB. Teraz: 5 GiB logicznie, **128 KB** na dysku, 0,4 s |
| `tests/test_qp_analyzer.py` | pkt 2.2 |
| `tests/test_qt_teardown_regression.py` (nowy) | minimalna reprodukcja crasha z pkt 2.1 |

## 4. Testy przed i po (każdy samodzielnie, watchdog)

| test | przed | po |
|---|---|---|
| `test_render_tab_amd_decode_switch` | TIMEOUT | PASS |
| `test_cancel_then_immediate_render_blocked_until_stopped` | TIMEOUT | PASS |
| `test_stale_cancelled_generation_cannot_replace_active_export_status` | TIMEOUT | PASS |
| `test_preview_stop_does_not_cancel_render` | TIMEOUT | PASS |
| `test_render_tab_indeterminate_progress_mode_lifecycle` | TIMEOUT | PASS |
| `test_64bit_large_box_handling` | TIMEOUT (zapis 5 GiB) | PASS, 0,4 s |
| wszystkie 6 + nowy test strażnika razem | — | 7 passed w 3,9 s |
| para crasha (pkt 2.1) | CRASH 3/3 | PASS 3/3 |
| para zawieszenia (pkt 2.2) | TIMEOUT | PASS 3/3 |
| 4 przypadki `test_gui_recovery_states` wykluczane wcześniej | PASS samodzielnie, CRASH w kolejności odwróconej | PASS we wszystkich kolejnościach |

## 5. Wyniki różnych kolejności (124 pliki GUI + plik regresji, bez `--deselect`)

| kolejność | passed | failed | skipped | xfailed | TIMEOUT | CRASH | wykluczone | naruszenia izolacji | pliki użytkownika |
|---|---|---|---|---|---|---|---|---|---|
| alfabetyczna | 1125 | 75 | 38 | 1 | 0 | 0 | 0 | 0 | bez zmian |
| odwrócona | 1128 | 72 | 38 | 1 | 0 | 0 | 0 | 0 | bez zmian |
| losowa (seed 11) | 1126 | 74 | 38 | 1 | 0 | 0 | 0 | 0 | bez zmian |
| losowa (seed 22) | 1126 | 74 | 38 | 1 | 0 | 0 | 0 | 0 | bez zmian |
| szeroki `-k` (3 przebiegi) | 340–341 | 9–10 | 18 | — | 0 | 0 | 0 | 0 | bez zmian |

### Poprzedni etap, dla porównania

- **Wykluczone:** 5–9 testów `--deselect`.
- **Zawieszenia i crashe:** cała kolejność przerywana przez 1–4 zawieszenia lub crashe na przebieg, a stary `conftest.py` nie ukończył pełnego zestawu w 15 próbach.

### Zmiana liczby wcześniejszych porażek względem bazy

- W czterech kolejnościach GUI zbiory porażek są **identyczne** jak w poprzednim etapie (75 / 72 / 74 / 74); przybyło jedynie 8–12 testów, które teraz faktycznie przechodzą.
- **Jedyna nowa pozycja:** `test_shutdown_lifecycle::test_main_window_close_event_cancels_background_map_tasks`, tylko w seed 11. W poprzednim raporcie była już opisana jako zależna od kolejności (wtedy zawodziła w kolejności alfabetycznej).
- **Szeroki `-k`:** 9 porażek = zbiór bazowy. Raz 10, przez nieodtworzony crash podprocesu z pkt 2.3.
- Pozostałych ~72–75 wcześniejszych porażek nie naprawiano.

## 6. Liczby PASS / FAIL / TIMEOUT / CRASH / SKIPPED

Zestaw GUI, kolejność alfabetyczna, przed i po:

| | PASS | FAIL | TIMEOUT | CRASH | SKIPPED | wykluczone |
|---|---|---|---|---|---|---|
| przed (poprzedni etap, z wykluczeniami) | 1117 | 75 | 3 (przebieg przerywany) | 2 (przebieg przerywany) | 38 | 5 |
| po | 1125 | 75 | **0** | **0** | 38 | **0** |

Skipped (38) to testy wymagające niedostępnego sprzętu lub danych (Intel, AMD, nagrania). Nie są liczone jako PASS.

## 7. Konfiguracja użytkownika

SHA256 przed i po wszystkich przebiegach (izolacja per test z poprzedniego etapu zachowana):

| plik | SHA256 |
|---|---|
| `def_layout.json` (repozytorium) | `75f40d26` |
| `active_layout.json` | `47ab34ed` |
| `app_preferences.json` | `0869a3c8` |
| `export_queue.json` | `38f7ee51` |

Po zakończeniu nie działa żaden proces pytest ani ffmpeg.

Nie zmieniano:

- rendererów, DLL (NVIDIA `b7dedb9a`), mapy Q, kompasu, Segment Bar;
- FIT/GPX/GPMF;
- ustawień użytkownika, MP4/FIT;
- kodu produkcyjnego.

**Do decyzji użytkownika:** w `J:\pip\tmp\pytest-of-adram\` leży 7 plików `large_64bit.mp4` z wcześniejszych przebiegów starej wersji testu (5 GiB każdy, faktycznie zaalokowane, łącznie ~35 GB). Dysk J: jest zapełniony w 98 %. Nie usuwałem ich bez zgody.

## 8. Podsumowanie

| kryterium | wynik |
|---|---|
| przyczyna każdego z 6 zawieszeń | PASS (5 × modalne ostrzeżenie strażnika eksportu, 1 × zapis 5 GiB na nierzadkim pliku) |
| naprawa bez globalnego mockowania, asercje zachowane | PASS |
| crash 0xC0000005: minimalna sekwencja, mechanizm, naprawa | PASS |
| dodatkowe zawieszenie `closeAllWindows`: przyczyna i naprawa | PASS |
| wszystkie kolejności bez wykluczeń, 0 TIMEOUT / 0 CRASH | PASS |
| izolacja konfiguracji (regresja) | PASS |
| jednorazowy crash podprocesu `test_gui_v3` | NOT REPRODUCED (1 na ~20) |
| **Całość** | **PASS** |
