# RAPORT — P0: wycinanie fragmentów jak w Avidemux (A / B / nożyczki)

Data: 2026-11-12 · gałąź `main` · HEAD `e8d1fe5` (+ niezacommitowane zmiany robocze, zachowane) · bez commit/push.

## 1. Zadanie

Niedestrukcyjny montaż: znaczniki A i B tylko zaznaczają fragment, `✂ Wytnij` usuwa go z **logicznej osi
czasu podglądu** (pasek od razu się skraca), kolejne A/B zaznacza się już na skróconej osi, a eksport
obejmuje dokładnie to, co widać. Źródłowe MP4 nie są modyfikowane.

## 2. Stan początkowy — przyczyny błędów (potwierdzone w kodzie)

| # | Miejsce | Przyczyna |
|---|---------|-----------|
| 1 | `RenderTab._on_set_in/_on_set_out` | IN/OUT od razu dopisywały „graniczne" wycięcia `(0,IN)` / `(OUT,koniec)` do kontrolera — zaznaczanie było zmieszane z ograniczaniem eksportu. |
| 2 | `RenderTab._on_cut_range` | Region trafiał do lokalnej listy `_interior_cuts` i do kontrolera, ale nikt nie przeliczał osi czasu. Zakładka trzymała własną kopię stanu (`_interior_cuts`, `_boundary_regions`) obok `controller._cut_regions` — dwa źródła prawdy. |
| 3 | `SeekBar.set_cut_regions()` | Istniało, nigdy nie wywoływane. Sygnały `sig_cut_region_added/removed/cleared` nie miały żadnego odbiorcy w aplikacji. |
| 4 | `VideoPreview._on_cut_region_changed()` | Puste (`return`). |
| 5 | `RenderTab._current_orig_pos()` | Zwracało pozycję paska bez mapowania skrócona→oryginalna. |
| 6 | `CutMixin._skip_cut_regions()` | Stały margines 100 ms po obu stronach cięcia zamiast granic klatek. |
| 7 | `PlaybackMixin._on_mpv_playback_tick()` | Po wykryciu wycięcia wykonywało `seek`, ale i tak emitowało i rysowało **starą** pozycję (`global_pos`); seek nie był dokładny (`absolute` = do klatki kluczowej); wycięcie wykrywane dopiero po wejściu w nie (cykl 33 ms), więc wycięte klatki były widoczne. |
| 8 | (nowo znalezione) `PlaybackMixin` | Tick MPV nigdy nie aktualizował `_playback_pos` → po odtwarzaniu krok klatkowy i każda logika „bieżącej pozycji" startowały z pozycji sprzed Play. |
| 9 | (nowo znalezione) `preview_mixin._render_preview_sync` | Porównanie modelu HUD uwzględniało `cut_regions`; po pierwszym cięciu przygotowany provider był odrzucany (`provider = None`) → HUD w podglądzie znikał do czasu ponownego przygotowania. |
| 10 | (nowo znalezione) `render_mixin` (PREPARE CONTRACT) | Widok eksportowy HUD (`prepare_export_view`) był przebudowywany tylko, gdy go nie było; przy **innym** zestawie wycięć (drugi eksport, cofnięcie, inne zadanie kolejki) użyto by widoku dla starych wycięć (złe parowanie klatek HUD ze źródłem). |
| 11 | (nowo znalezione) `RenderTab._restore_job_snapshot_onto_controller` | Zadanie kolejki nadpisywało `controller._cut_regions` swoją migawką i nigdy nie oddawało wycięć edytora; dodanie zadania w trakcie renderu innego zadania zamroziłoby cudze wycięcia. |
| 12 | (nowo znalezione) `_preview_ensure_active_clip` | Przy przełączeniu pliku MPV pokazywał klatkę 0 nowego pliku zanim zadziałał seek — przy cięciu przez granicę MP4 była to klatka z wyciętej części. |

## 3. Zmienione pliki

Kod:

* `src/export_ranges.py` — mapowanie skrócona ↔ oryginalna oś (czas i klatki), zapytania o regiony.
* `src/gui/qt/_mixins/cut_mixin.py` — jedno źródło prawdy + historia cofnij/ponów + migawka dla zadań kolejki.
* `src/gui/qt/_mixins/playback_mixin.py` — dokładne pomijanie wycięć, krok klatkowy na skróconej osi, `_playback_pos` w ticku.
* `src/gui/qt/_mixins/preview_mixin.py` — HUD podglądu niezależny od wycięć; nowy plik otwierany od razu na docelowej pozycji.
* `src/gui/qt/_mixins/render_mixin.py` — widok eksportowy HUD przebudowywany przy zmianie zestawu wycięć; tekst podpowiedzi.
* `src/gui/qt/_mixins/project_mixin.py` — nowy projekt: `reset_cut_state()` (2 miejsca zamiast `_cut_regions = []`).
* `src/gui/qt/widgets/seek_bar.py` — pasek na skróconej osi, znaczniki A/B, kreski połączeń, bez czerwonych bloków.
* `src/gui/qt/widgets/video_preview.py` — `_on_cut_region_changed` działa; długość po wycięciach.
* `src/gui/qt/tabs/render_tab.py` — dwurzędowy pasek narzędzi A / B / ✂ Wytnij / ↶ Cofnij / ↷ Ponów / ✕ A–B / Wyczyść wycięcia, etykieta „Długość: … · wycięto …”; usunięte `_interior_cuts`, `_boundary_regions`.
* `src/gui/qt/signals.py` — `sig_cut_regions_changed`.
* `src/prepared_hud_frames.py` — widok eksportowy pamięta, dla jakich wycięć powstał.
* `src/gui/qt/application.py` — harness benchmarku: okno eksportu przez `apply_export_window()`.

Testy / narzędzia:

* `tests/test_export_ranges.py` (+9 testów mapowania), `tests/test_cut_feature.py`, `tests/test_render_tab.py`,
  `tests/test_preview_range_markers_removal.py`, `tests/test_gui_v3_runtime_acceptance.py` — dostosowane do nowego kontraktu.
* `tools/cut_editor_gui_probe.py` (nowe) — test w prawdziwym oknie.
* `tools/cut_export_probe.py`, `tests/manual_indicator_delete_real_gui.py` — podmiana usuniętych wywołań.

Nie zmieniano: DLL, potoków kodowania (`command_builder`, `streaming`, eksportery), algorytmów GPMF, wyglądu
wskaźników, ładowania MP4/HUD, okna „Przygotowywanie wskaźników" (nie przywrócono).

## 4. Mapowanie osi czasu

**Jedno źródło prawdy:** `controller._cut_regions` — znormalizowana lista regionów USUNIĘTYCH w ORYGINALNYM
czasie projektu (dokładnie to, co dotąd konsumowały eksportery, kolejka i `VideoTimeline.subset_excluding`).
GUI nie przechowuje własnej kopii; wszystko czyta przez `ExportRanges`.

`ExportRanges` (czas):

* `to_original(eff)` — skrócona → oryginalna. Pozycja dokładnie na połączeniu należy do **późniejszego**
  zachowanego fragmentu (pierwsza klatka za wycięciem).
* `to_effective(orig)` — oryginalna → skrócona; czas wewnątrz wycięcia mapuje się na miejsce połączenia.
* `with_effective_cut(a, b)` — zaznaczenie ze skróconej osi jest przeliczane na `[to_original(a), to_original(b))`
  i dokładane do zbioru; normalizacja (sort, scalanie nakładających się i stykających) wchłania wcześniejsze
  wycięcia leżące między A i B, więc czas nie jest odejmowany dwa razy i nie ginie nic spoza A–B.
* `snap_to_kept(t)` — w wycięciu → dokładnie jego koniec; gdy wycięcie sięga końca materiału → ostatnia zachowana klatka.
  Brak marginesów czasowych.
* `joins()` — miejsca połączeń (delikatne kreski na pasku).

`ExportRanges` (klatki, dokładnie): `kept_frames`, `effective_frame_count`, `original_frame`, `effective_frame` —
używane przez krok klatkowy.

Przykład z zadania (test jednostkowy i GUI): film 600 s, A=120, B=210 → 510 s, oryginalne 210 s na pozycji 120 s.
Drugie zaznaczenie 300–330 na osi 510 s → oryginalne 390–420; wynik `[(120,210),(390,420)]`, 480 s.

**Przepływ:** przycisk → `CutMixin` (`add_cut_region` / `undo_cut_region` / `redo_cut_region` / `clear_cut_regions`)
→ `_commit_cut_regions` (historia) → `sig_cut_regions_changed` → `VideoPreview` skraca pasek i etykietę długości,
`RenderTab` usuwa zaznaczenie i odświeża etykiety → kontroler wykonuje zwykły `seek` na klatkę za wycięciem.
Znaczniki A/B są przechowywane jako klatki skróconej osi (`_in_frame/_out_frame`) i ich czas oryginalny
(`_in_orig/_out_orig`).

**Cofanie:** stos stanów (pełna lista regionów przed operacją). `↶ Cofnij` przywraca stan sprzed ostatniej
operacji (wcześniejsze wycięcia zostają), `↷ Ponów` ją powtarza, nowa operacja kasuje „ponów".
`Wyczyść wycięcia` przywraca całą oś (i samo jest cofalne). `✕ A–B` usuwa tylko zaznaczenie.

**Kolejka:** `snapshot_into_options` zamraża wycięcia edytora (`editor_cut_regions()`), także gdy właśnie
renderuje się inne zadanie. Na czas zadania kontroler dostaje migawkę zadania (`begin_job_cut_regions`),
a po zadaniu odzyskuje wycięcia edytora (`end_job_cut_regions`) — pasek cały czas pokazuje stan edytora.

## 5. Podgląd i odtwarzanie po wycięciu

* Przewijanie: pasek ma długość materiału po wycięciach; każda pozycja paska mapuje się na zachowany czas,
  więc nie da się wejść w usunięty fragment (także w zakładce Projekt — podgląd jest wspólny).
* Krok klatkowy: liczony na skróconej osi i mapowany na klatkę oryginalną.
* Odtwarzanie (MPV): gdy do początku wycięcia zostaje ≤ 70 ms, precyzyjny timer wykonuje skok w chwili,
  gdy na ekranie jest **ostatnia zachowana klatka**; seek jest dokładny (`absolute+exact`). Do czasu, aż dekoder
  potwierdzi nową pozycję, stara pozycja nie jest ani rysowana, ani raportowana. Wycięcie sięgające końca
  kończy odtwarzanie. Przejście na następny MP4, którego początek jest wycięty, przeskakuje za wycięcie.
* HUD/telemetria: model HUD jest adresowany czasem oryginalnym i nie zależy od wycięć — cięcie nie przebudowuje
  HUD ani nie parsuje GPMF (sprawdzone: ten sam obiekt providera przed i po wszystkich operacjach).

## 6. Testy

### 6.1 Jednostkowe / offscreen (pytest)

Pliki związane z cięciem: `test_export_ranges.py`, `test_cut_feature.py`, `test_render_tab.py`,
`test_preview_range_markers_removal.py`, `test_gui_v3_runtime_acceptance.py`, `test_amd_queue_trim_snapshot.py`
→ **87 passed**. Obejmują m.in.: przykład 600 s, trzy kolejne cięcia, zaznaczenie przez połączenie, znacznik
dokładnie na połączeniu, cięcie na początku/końcu, cofnij/ponów/wyczyść, mapowanie klatek dla 25 / 30 / 59,94 fps,
5 kolejnych cięć porównanych z „fizycznym" usuwaniem z listy, zmianę zakładek, migawkę kolejki.

Zmienione oczekiwania starych testów (stary kontrakt był sprzeczny z zadaniem): `IN/OUT` tworzące graniczne
wycięcia, „wycięcia nie zmieniają osi podglądu", etykiety `IN:`/`OUT:` → `A:`/`B:`, przycisk „Wyczyść zakres".

### 6.2 Rzeczywiste okno aplikacji (`tools/cut_editor_gui_probe.py`)

Prawdziwe `MainWindow` + `AppController` + MPV, kliknięcia przez `QTest.mouseClick` (pasek, A, B, ✂, ↶, ↷,
Wyczyść, ▶, `|<`, `>|`, zakładki, Eksportuj, kolejka). Model odniesienia: lista numerów klatek oryginału,
z której każde cięcie fizycznie usuwa wycinek; po każdej operacji porównywane są regiony usunięte i zachowane,
długość paska, etykieta długości, klatka pokazywana przez dekoder i czas HUD.

Dane (pliki tylko czytane; wyniki poza repozytorium, w katalogu tymczasowym sesji):

* `C:\GoPro\2026-11-02\GX010418.MP4` + `2026-11-02_14-55-08.fit` — 188,4883 s, 29,97 fps, 5649 klatek, 4K.
* dwa pliki: `GX010418.MP4` + `F:\GoPro\2026-11-09\GX010433.MP4`, bez FIT (telemetria GPMF) — 10857 klatek.

**Uwaga (AGENTS §13):** to nie są pary z `BENCHMARKS.md` — katalog `Video/` nie istnieje na tym komputerze.
Para GX010418+FIT pochodzi z wcześniejszego raportu/testu; dla GX010433 nie dobierano FIT. To testy
funkcjonalne, nie benchmark wydajności.

| # | Scenariusz | Wynik |
|---|-----------|-------|
| 1 | A/B bez cięcia — film bez zmian; `✕ A–B` usuwa zaznaczenie | PASS |
| 2 | Jedno cięcie — pasek skrócony, dekoder pokazuje klatkę za wycięciem, czas HUD = czas tej klatki | PASS |
| 3 | Trzy różne fragmenty — regiony `[7,674–15,382] [37,704–56,423] [103,704–120,587]` s, długość 145,178 s | PASS |
| 4 | Cięcie na wcześniej skróconej osi (czas oryginalny przesunięty o wcześniejsze cięcia); zaznaczenie przez połączenie wchłania stare wycięcie | PASS |
| 5 | Cofnij → ponów → cofnij (wcześniejsze wycięcia zostają) | PASS |
| 6 | Wyczyść wycięcia → cała oś; cofnięcie przywraca trzy cięcia | PASS |
| 7 | Przewijanie: kliknięcia co 9 px przez cały pasek + ±2 px wokół każdego połączenia — żadna pozycja w wycięciu; krok klatkowy przód/tył przez dwa połączenia: sekwencja klatek = model | PASS |
| 8 | Odtwarzanie przez dwa połączenia (obserwator `time-pos` dekodera rejestruje każdą wyświetloną klatkę) | PASS — patrz tabela niżej |
| 9 | Projekt ↔ Eksport ×4: długość, mapowanie i pozycja bez zmian; znaczniki A/B tylko w Eksporcie; przewijanie w Projekcie też nie wchodzi w wycięcia | PASS |
| 10 | Dwa MP4: cięcie wewnątrz pliku, cięcie **przez granicę plików** (176,38–197,46 s; granica 188,49 s), przycięcie końca, krok klatkowy i odtwarzanie przez połączenie na granicy | PASS |
| 11 | Eksport przygotowanego materiału: bezpośredni, kolejka, ponowienie zadania, restart aplikacji, dwa MP4, CPU | PASS — §7 |
| 12 | Rzeczywista długość / liczba klatek / audio w MP4 | PASS — §7 |

Łącznie kontroli: `edit` 124/124, `multi` 65/65, `queue_add` 113/113, `queue_resume` 5/5.

Odtwarzanie przez połączenia (surowe pomiary):

| Połączenie | Wyświetlone klatki | Klatki z wycięcia | Ostatnia przed | Pierwsza po | Pominięte zachowane klatki | Czas skoku |
|-----------|--------------------|-------------------|----------------|-------------|----------------------------|------------|
| 7,674 → 15,382 s (jeden plik) | 88 | **0** | 7,641 s (= ostatnia zachowana) | 15,382 s (= pierwsza za cięciem) | 0 | 8,2 ms |
| 37,704 → 56,423 s (jeden plik) | 89 | **0** | 37,671 s | 56,423 s | 0 | 11,6 ms |
| 142,209 → 282,149 s (przez granicę MP4) | 93 | **0** | 142,175 s | 282,149 s | 0 | 278 ms (otwarcie drugiego pliku) |

Pierwszy przebieg testu dwóch MP4 wykazał 1 klatkę z wycięcia przy przełączeniu pliku (przyczyna #12);
po poprawce 0. Raportowane pozycje: żadna w wycięciu, monotoniczne na skróconej osi.

HUD: `hud_model_not_rebuilt_by_cuts` PASS — ten sam provider, brak stanu „przygotowywanie", dane HUD obecne.

## 7. Rzeczywiste eksporty

| Przypadek | Oczekiwane klatki | Faktyczne | Wideo | Audio | A/V Δ | Treść (`verify_cut_output.py`) |
|-----------|-------------------|-----------|-------|-------|-------|-------------------------------|
| AMD bezpośredni, 3 cięcia z GUI | 4351 | **4351** | 145,178 s | 145,152 s (aac) | −26 ms | wideo r=0,986 (lag 0); audio lag 3 ms, r=0,750 |
| AMD kolejka (po dodaniu: „Wyczyść wycięcia" w GUI) | 4351 | **4351** | 145,178 s | 145,152 s | −26 ms | — |
| AMD ponowienie tego samego zadania | 4351 | **4351** | — | — | — | — |
| AMD kolejka po **restarcie aplikacji** (kolejka z `export_queue.json`, projekt wczytany przez zadanie) | 4351 | **4351** | 145,178 s | 145,152 s | −26 ms | wideo r=0,986; audio lag 3 ms, r=0,750 |
| AMD dwa MP4, 4 cięcia (jedno przez granicę plików) | 4014 | **4014** | 133,934 s | 133,931 s | −3 ms | wideo r=0,988 (lag 0); audio lag 0 ms, r=0,906 |
| CPU (x265) bezpośredni, 3 cięcia, 6 s materiału | 180 | **180** | 6,006 s | 5,995 s | −11 ms | — |

* Migawka kolejki: po dodaniu zadania GUI wyczyściło wycięcia; zadanie wykonało się z zamrożonymi regionami;
  po zadaniu kontroler odzyskał stan edytora (pusty). Po restarcie odtworzone regiony = zamrożone.
* Liczba klatek = liczba klatek skróconej osi z GUI (model odniesienia), dla wszystkich przypadków dokładnie.
* Live mux / audio: bez zmian w potoku; audio pochodzi z oryginalnego MP4 (brak plików pośrednich — §20 AGENTS).
* Korelacja obwiedni audio 0,75 dla pliku z jednym MP4 jest niższa niż dla dwóch MP4 (0,91); opóźnienie 3 ms
  i zgodna liczba próbek (1 161 216 vs 1 161 192) nie wskazują na desynchronizację, ale przyczyna niższej
  korelacji **nie była badana** (NOT PROVEN, że to wyłącznie re-enkodowanie AAC).

## 8. Regresja

* Pliki związane z cięciem + test geometrii zakładki: **88 passed**.
* Wybrane 133 pliki testów (render / podgląd / kolejka / cięcie / odtwarzanie / wiele plików / GUI / HUD /
  projekt / oś czasu / AMD; bez testów wymagających długich rzeczywistych eksportów):
  **1028 passed, 70 failed, 19 skipped, 1 xfailed, 1 error** (pierwszy przebieg).
  * 1 porażka była skutkiem tej pracy: `test_render_tab_geometry_stability` — szerszy pasek narzędzi rozpychał
    lewy panel (976 → 1222 px). Naprawione: narzędzia w dwóch rzędach, etykiety informacyjne nie wymuszają
    szerokości. Po poprawce test przechodzi.
  * Pozostałe 69 porażek + 1 błąd: te same pliki uruchomione na czystym checkoucie `HEAD` (`git worktree`,
    usunięty po teście) dają **identyczną listę 69 failed + 1 error** — porównanie list: 0 nowych pozycji.
    Dotyczą m.in. FIT/wykresów/map, braku `ffprobe` w PATH, modelu HUD AMD w testach mux. Nie naprawiano
    (poza zakresem, AGENTS §16).
* Pełny zestaw (434 pliki) **NOT TESTED** w całości: `tests/test_auto_telemetry_source_order.py` nie importuje się
  (`ImportError: TelemetryOrchestrator`, plik niezwiązany z tą pracą), a pełny przebieg przekracza limit czasu sesji.
* Po zmianie układu paska powtórzono test w prawdziwym oknie (dwa MP4): 65/65, eksport 4014/4014 klatek.
  Przebiegi `edit` / `queue_add` / `queue_resume` (§6.2, §7) wykonano przed zmianą układu paska (logika bez zmian).

## 9. Izolacja backendów

* Nie zmieniono kodu AMD/NVIDIA/Intel/Generic DLL, eksporterów, `command_builder.py`, `streaming.py`
  (ich diff w drzewie roboczym pochodzi z wcześniejszej, niezacommitowanej pracy).
* Zmiany wspólne: GUI podglądu/montażu, `export_ranges.py`, warunek przebudowy widoku eksportowego HUD
  w `render_mixin` (działa tylko przy niepustych wycięciach), otwieranie kolejnego pliku w podglądzie MPV.
* AMD: rzeczywiste eksporty w §7 (smoke funkcjonalny). Benchmark wydajności AMD z `BENCHMARKS.md`:
  **NOT TESTED** (brak plików `Video/`). Bez wycięć ścieżka eksportu nie jest dotykana przez te zmiany.

## 10. Ryzyka / znane ograniczenia

* **NOT TESTED:** NVIDIA, Intel (Native/QSV), Generic D3D11 — brak sprzętu; model `cut_regions` przekazywany
  istniejącym mechanizmem, bez zmian po stronie backendów.
* **NOT TESTED:** odtwarzanie przez wycięcia w zapasowej ścieżce QMediaPlayer (bez MPV) — zmieniona tylko
  dokładność `_skip_cut_regions` i warunek końca.
* Skok przy odtwarzaniu przez granicę plików trwa ~0,28 s (otwarcie drugiego MP4) — obraz stoi na ostatniej
  zachowanej klatce, wyciętych klatek nie widać.
* `_preview_ensure_active_clip` otwiera teraz nowy plik od razu na docelowej pozycji (`loadfile … start=`),
  z powrotem do `play()` przy błędzie — dotyczy każdego przełączenia klipu w podglądzie, nie tylko cięć.
* Procesy narzędzi testowych kończą się kodem 139/127 **po** zapisaniu wyników (`DONE`) — awaria przy zamykaniu
  procesu; występuje także w istniejącym `tools/cut_export_probe.py`. Nie badano (poza zakresem).
* Raz podczas pytest pojawił się zrzut `faulthandler` przy zaliczonych testach (87 passed); w kolejnych
  przebiegach nie wystąpił. Nie badano.
* Programowe „okno eksportu" (harness `--test-…` z `start_seconds`) to teraz zwykłe wycięcie początku i końca
  (`RenderTab.apply_export_window`); A/B w GUI nie ogranicza eksportu.
* Po zakończeniu odtwarzania na końcu materiału przycisk ▶ w podglądzie nie wraca sam do stanu „Play" —
  zachowanie istniejące (bez zmian), odnotowane do osobnego zadania.

## 11. Podsumowanie

| Kryterium | Status |
|-----------|--------|
| A/B tylko zaznaczają; nożyczki aktywne dopiero przy poprawnym A–B | PASS |
| Cięcie skraca pasek, pokazuje klatkę za wycięciem, aktualizuje czas i długość, czyści A–B | PASS |
| Wiele kolejnych cięć na skróconej osi, poprawne przeliczenie na czas oryginalny | PASS |
| Jedno źródło prawdy (`ExportRanges` / `controller._cut_regions`), normalizacja, brak podwójnego odejmowania | PASS |
| Przewijanie / krok klatkowy / odtwarzanie nie pokazują wyciętych klatek (MPV) | PASS |
| Cofnij, Ponów, Wyczyść wycięcia; rozdzielone z czyszczeniem zaznaczenia | PASS |
| Spójność Projekt ↔ Eksport | PASS |
| Eksport bezpośredni / kolejka / ponowienie / restart / dwa MP4 / audio / liczba klatek (AMD, CPU) | PASS |
| NVIDIA / Intel / Generic z wycięciami | NOT TESTED |
| Warunek akceptacji (10:00, A=02:00, B=03:30 → 08:30; kolejne A/B na osi 08:30) | PASS — test jednostkowy na dokładnych wartościach + rzeczywiste okno na materiale 188 s i 362 s (brak 10-minutowego pliku w teście GUI) |
