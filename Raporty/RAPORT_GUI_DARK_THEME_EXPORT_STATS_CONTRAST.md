# RAPORT — kontrast statystyk eksportu w ciemnym motywie

Data: 2026-11-05 · PySide6 6.11.1, styl `windows11`.

## 1. Przyczyna zmiany motywu
Aplikacja **nie ma własnego przełączania motywu**: brak logiki według godziny i własnego motywu QPalette/QSS. Pole „Motyw” w Ustawieniach to tylko nazwa `QStyleFactory` zapisywana jako `ui_theme`, nigdzie niezastosowana przez `setStyle`. Zmianę wywołuje **Windows** (automatyczny ciemny tryb według harmonogramu systemu, ≈ 21:00): Qt 6 (`windows11`/Fusion) śledzi schemat kolorów systemu i na żywo podmienia paletę aplikacji (Window `#f3f3f3`→`#1e1e1e`, WindowText `#000`→`#fff`). Zweryfikowano wymuszeniem `QStyleHints.setColorScheme(Dark/Light)` — paleta zmienia się natychmiast, bez restartu.

## 2. Przyczyna nieczytelnych statystyk
`RenderTab` (`src/gui/qt/tabs/render_tab.py`) ustawiał na sztywno `self.lbl_stats.setStyleSheet("QLabel { color: black; ... }")`. Czarny tekst niezależnie od palety daje na ciemnym tle ≈ **1,26:1** (zmierzone na pikselach). Wszystkie aktualizacje `lbl_stats` (Renderowanie, Finalizacja, zakończenie; `setText` w 3 miejscach + tooltip mocy) zmieniają tylko treść, więc dziedziczyły ten kolor.
Dodatkowo: pasek postępu miał tło `#eee` (biały tekst palety na jasnym tle), `lbl_queue_status` `#666` (≈ 2,6:1 na ciemnym), teksty pomocnicze `#888`/`#aaa` i kolory elementów kolejki `#2e7d32/#888/#c62828` (słabe na jednym z motywów).

## 3. Zmienione pliki
* nowy `src/gui/qt/theme_contrast.py` — kontrast WCAG, `ensure_contrast()` (kolor semantyczny zmieniany tylko gdy < 4,7:1 — margines na antyaliasing względem wymaganych 4,5:1), `text_color(palette)`.
* `src/gui/qt/tabs/render_tab.py` — usunięty `color: black`; `_apply_theme_colors()` wylicza kolory z AKTUALNEJ palety (lbl_stats, lbl_queue_status, teksty pomocnicze, QProgressBar: tło/ramka/chunk, kolory elementów kolejki); wywoływana przy starcie, w `changeEvent` (Palette/ApplicationPalette/Theme change) i z `QStyleHints.colorSchemeChanged`. Jasny motyw: wygląd bez zmian (kolory spełniające 4,5:1 nietknięte, pasek `#eee`/`#2e8b57`); ciemny: tło paska = Base, chunk `#1f6b42`, biały tekst ≥ 4,5:1.
* testy: nowy `tests/test_gui_theme_contrast.py` (8 testów na prawdziwych widżetach), narzędzie `tools/rtx_hud_gui_theme_check.py` (prawdziwe `main()` + prawdziwy eksport).
Nie ruszano: rendererów, DLL, FFmpeg, monitoringu W/Wh, logiki eksportu i kolejki, HUD/presetów, `def_layout.json`.

## 4. Przełączanie jasny/ciemny podczas eksportu (prawdziwe `main()`, eksport NVIDIA RTX, ≈ 6000 klatek)
Jasny start → eksport → **Ciemny → Jasny → Ciemny bez zatrzymania**. Za każdym razem statystyki, tekst na pasku i status kolejki są natychmiast czytelne: kontrast pikseli `lbl_stats` 15,7–18,2:1, pasek 13,3–17,6:1, `lbl_queue_status` ≥ 4,68:1. Kontrola „worker żyje, licznik klatek rośnie, ten sam obiekt zakładki” przeszła po obu przełączeniach (brak restartu, ponownego otwarcia zakładki, zatrzymania renderu, przeliczenia HUD i reinicjalizacji NVENC).
Po anulowaniu (ciemny) i po dodaniu do kolejki (ciemny, potem jasny): czytelne, elementy kolejki ≥ 4,5:1. Kontrola ujemna: stary `color: black` po przełączeniu na ciemny = **1,26:1** (wykryty jako nieczytelny).
Ciemny motyw ustawiony przed uruchomieniem: start, eksport zakończony (podsumowanie), kolejka — wszystko czytelne. „Ponowne otwarcie aplikacji” w ciemnym motywie = ten sam scenariusz (proces startuje z ciemnym schematem).

## 5. Kontrola kontrastu
Prawdziwe GUI: 29 pomiarów (przełączanie) + 10 (start ciemny) → **0 niezaliczonych, minimum 4,68:1**. Testy Qt: 8/8 (oba schematy, przełączanie na żywo, ciemny przed utworzeniem, kolory kolejki, odtworzenie starego błędu). Oba motywy wymuszane, test nie zależy od godziny.

## 6. Regresje
43 pliki testów dotykające `RenderTab`: te same niepowodzenia co w poprzednio zarejestrowanej bazie (m.in. `test_render_tab` 1, `test_render_tab_hdr_info_label` 5, `test_amd_decode_gui_switch` 2). Odchylenia:
* `test_master_p1_acceptance` 2 zamiast 1 — test zależy od `def_layout.json`, którego SHA zmienił się o 21:26 (nie przez moje narzędzia, które używają prywatnego `TELEM_CONFIG_DIR`);
* `test_gui_recovery_states::license_documents` padł tylko przy `TEMP` na dysku A: (asynchroniczne ładowanie okna), z domyślnym TEMP przechodzi (2 przebiegi).
Timeouty `test_export_lifecycle_p1_fixes` i `test_render_progress_single_source` — jak w bazie.

## 7. Incydent porządkowy (ważne)
W trakcie prac dysk C: zapełnił się (eksporty testowe ≈ 12 GB w `scratch/rtx_hud_p0`). Po poleceniu użytkownika wyczyściłem artefakty i **katalog `scratch/rtx_hud_p0` zniknął w całości** (dokładnej przyczyny nie ustaliłem). Utracone: logi i dowody poprzednich etapów, `dll_90429ad8_baseline.dll` (kopia poprzedniej DLL, którą kazano zachować), `before/`, kopie zapasowe.
**Nie ma bit-w-bit kopii `90429ad8…`.** Odtworzyłem funkcjonalny odpowiednik (źródła bez warstwy cache): `scratch/baseline_dll/telem_nvenc_native.rebuild_of_90429ad8_NOT_bit_identical_8821d405.dll` (SHA `8821d405…`, to NIE ta sama binarka). Zachowanie bazy daje też przełącznik `TELEM_NVIDIA_STATIC_CACHE=0` w DLL `db946fc2`.
Nienaruszone: raporty w `Raporty/`, zdjęcia dowodowe `Raporty/RTX_HUD_P1_evidence/`, DLL RTX `db946fc2…`, `def_layout.json`.
Pliki tymczasowe testów kieruję na A:. Katalog `A:\sportcamhud_tmp` (odbudowa DLL i pliki pośrednie, ok. 346 MB) oraz `/tmp/rt_new.py` zostały — zabezpieczenie zablokowało ich usunięcie, trzeba je skasować ręcznie.

## 8. Status
**PASS** — kontrast, przełączanie na żywo, testy Qt, prawdziwe GUI. **Uwaga:** utrata kopii bazowej DLL `90429ad8` (§7) — do decyzji użytkownika.
