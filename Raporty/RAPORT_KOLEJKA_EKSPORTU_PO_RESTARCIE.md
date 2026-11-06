# RAPORT — kolejka eksportu po ponownym uruchomieniu aplikacji

Data: 2026-11-02. Katalog: `C:\_DEV\SportCamHUD-generic` (git nadal uszkodzony — pracowano bez git; kopie
oryginałów zmienianych plików: `J:\pip\backup\q\`, pełne archiwum: `J:\pip\backup\SportCamHUD-generic_2026-11-02.zip`).

## Mechanizm
`src/gui/export_queue.py` (`ExportJob` + `ExportQueue`): kolejka zapisywana atomowo do
`%APPDATA%\SportCamHUD\export_queue.json`, odtwarzana w `_load_persisted` (running/preparing → `interrupted`).
Start zadania: `RenderTab._dispatch_queue_job_render` → `_restore_job_snapshot_onto_controller` →
`export_readiness_state()` → `_launch_queue_job` → `_start_render`.

## Czy zadanie zapisuje komplet danych? TAK
Zapisany `ExportJob` zawiera: ścieżki MP4 (kolejność), FIT/GPX, zewnętrzny GPMF, pełny layout (snapshot),
opcje (encoder, backend, kodek, jakość, bitrate, rozdzielczość, rotacja, HUD, IN/OUT `_amd_cut_regions`, podgląd…),
ścieżkę wyjściową oraz synchronizację (w layoucie). Duże tablice telemetrii/HUD/cache NIE są zapisywane —
odtwarza je normalna ścieżka wczytywania ze źródeł. Zapisane zadanie użytkownika
(GX010413/414/415 + FIT, layout, opcje) było kompletne.

## Rzeczywista przyczyna BŁĘDU
Worker eksportu korzysta ze stanu **kontrolera GUI** (telemetria, timeline, model HUD, mapa), nie z samego
zadania. Po restarcie kontroler jest pusty (`project_ready=False`). `_restore_job_snapshot_onto_controller`
wstrzykiwał do niego ścieżki/layout/FIT „na piechotę”, ale nigdy nie wykonywał właściwego wczytania projektu
(`_on_files_selected`), więc `export_readiness_state()` zwracał `failed: projekt nie jest wczytany` i zadanie
kończyło się BŁĘDEM (ok. zapisane w kolejce: `render_error='projekt nie jest wczytany'`).
Wpływ na liczniki: `ukończone` = `sum(job.is_done())`, a `is_done()` jest True także dla `error/cancelled/interrupted`,
stąd „1 ukończone” przy błędzie.
Dodatkowo (błędy towarzyszące):
- gałęzie błędu w `_dispatch_queue_job_render` ustawiały `job.render_status="error"` PRZED `notify_render_done`,
  przez co ten wychodził wcześnie (`already_done`) — powód nie był zapisywany/odświeżany;
- `ExportQueue.cancel_active_render` zapisywał anulowanie jako błąd;
- `_notify_queue` używał niezainicjowanej zmiennej `codec` na ścieżce Generic (`NameError` połykany → brak powiadomienia).

## Zmiany
| Plik | Zmiana |
|---|---|
| `src/gui/qt/tabs/render_tab.py` | gdy załadowany projekt ≠ źródła zadania (lub brak projektu) — wczytanie przez `ctrl._on_files_selected(MP4, GPX, FIT)` z layoutem zadania, zadanie czeka (`waiting_ready`) na zdarzenie gotowości, potem `_restore_job_snapshot…` (layout, IN/OUT, sync) i dopiero start; czytelny błąd, gdy wczytanie się nie udało; zadanie bez FIT/GPX akceptuje auto-dołączony FIT; usunięto przedwczesne ustawianie `error`; liczniki przez wspólną funkcję |
| `src/gui/export_queue.py` | `validate_job_snapshot` sprawdza też istnienie FIT/GPX; `queue_summary_counts/text` (ukończone / z błędem / anulowane / przerwane osobno); `cancel_active_render` → `cancelled=True` |
| `src/gui/qt/_mixins/project_mixin.py` | nieudane wczytanie wysyła zdarzenie gotowości (oczekujące zadanie kończy się widocznym błędem zamiast wisieć) |
| `src/gui/qt/_mixins/render_mixin.py` | `codec` w `_notify_queue` z opcji zadania (bez NameError) |
| `tools/queue_restart_harness.py` (nowy) | harness: `enqueue` (pełny snapshot) i `run` (świeży proces, nic nie wczytane, APPDATA przekierowane do katalogu testowego) |
| `tests/test_queue_counters_and_snapshot.py` (nowy), `tests/test_export_queue_lifecycle.py` | liczniki, walidacja źródeł; fixture tworzy plik FIT wymagany przez nową walidację |
Bez zmian: pipeline GPU, DLL, HUD, live mux, kolejność i ustawienia zadań.

## Testy (świeży proces, `Wczytywanie` puste; dane `K:\GoPro\2026-10-30\GX010412.MP4` + `…14-05-59.fit`, `GX010411.MP4`)
| Scenariusz | Wynik |
|---|---|
| A/B. enqueue → zamknięcie → nowy proces → Start, MP4+FIT+layout `def_layout.json`, nv Native | **done**, 300/300 klatek, 84,9 FPS, HEVC Main10 3840×2160 |
| C. 4 zadania: nv+FIT 150 kl., Generic bez FIT 120 kl. (inny film), brak FIT, brak MP4 | 2 done (58,2 i 28,2 FPS), 2 error; kolejność i ustawienia zachowane |
| D. brak źródła | `Plik FIT zadania nie istnieje: …` / `Plik wideo źródłowy nie istnieje: …` w GUI i logu |
| E. STOP (handler przycisku) po 25 s, restart, ponowny start | `1 anulowane`; po `requeue` i restarcie: done (3000 kl., 173 FPS) |
| F. liczniki | `2 ukończone, 2 z błędem`; `1 anulowane`; błąd nigdy nie jest „ukończony” |
| G. pojedynczy eksport bez kolejki (`nvidia_short_real_export.py`) | OK, 300 kl., 170,2 FPS, avg_qp 21,72, output `valid` |
Testy jednostkowe: nowe 3 PASS; `test_export_queue_*`, `test_amd_queue_trim_snapshot` PASS poza
`test_notify_render_done_success_queues_upload` (istniejące niepowodzenie: `ENABLE_YOUTUBE_UPLOAD=False`, niezwiązane).

## Zachowanie istniejących zadań
`export_queue.json` użytkownika nie został zmieniony ani usunięty (testy na przekierowanym APPDATA). Jego zadanie
ma status `error` („projekt nie jest wczytany”) — należy je zresetować do „Oczekuje” (istniejąca akcja
requeue) i nacisnąć Start; zapisane dane są wystarczające, pliki źródłowe istnieją.

## Ryzyka / NOT TESTED
- Nie uruchamiano pełnego zadania użytkownika (3 klipy, ~25 GB) ani GUI z ekranem (tylko offscreen Qt).
- Scenariusz ze zmianą wczytanego projektu w trakcie działania kolejki (ręcznie wczytany inny film + Start) objęty
  tą samą ścieżką (`_loaded_sources_match_job`), ale testowany tylko przez kolejkę wielu filmów w jednym procesie.
- Zadania wielu klipów + FIT: tylko przez wspólną ścieżkę wczytywania, bez testu end-to-end.
- AMD/Intel: kod nie zmieniany; smoke NOT TESTED.
