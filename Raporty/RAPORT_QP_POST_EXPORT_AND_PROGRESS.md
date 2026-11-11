# RAPORT — Analiza QP po eksporcie + przebudowa paska postępu

Data: 2026-11-08 · Repozytorium: `C:\_DEV\SportCamHUD-generic` (gałąź `main`, HEAD `a2f6ec2`, bez commita) · Maszyna: i7-1265U (Intel Iris Xe)
Stary katalog `C:\_DEV\SportCamHUD` — nie modyfikowany (nie istnieje na tej maszynie).

## 0. Podsumowanie

| Obszar | Wynik |
|---|---|
| Checkbox „Analiza QP po eksporcie” (domyślnie OFF, zapamiętany, snapshot per zadanie) | **PASS** |
| Analiza uruchamiana dopiero po finalizacji MP4, zamknięciu uchwytów i weryfikacji | **PASS** |
| Statusy kolejki Eksportowanie → Finalizacja → Analiza QP → Zakończono | **PASS** |
| Brak równoległego eksportu z analizą, anulowanie i ponowienie analizy | **PASS** |
| Pasek = zakodowane klatki; prep 0%; Finalizacja = 100%; Zakończono = 100% | **PASS** (Intel, Generic, CPU — real harness) |
| Live mux audio, orientacja, HDR (Main10 HLG BT.2020), audio | **PASS** (bez zmian w muxie) |
| **Rzeczywiste, zmienne QP dla eksportu Intel HEVC** | **BLOCKED** — patrz §4 |
| Porównanie FPS z ~50 FPS | **NOT PROVEN** — laptop na baterii (17%→15%, rozładowywanie), patrz §7 |
| AMD / NVIDIA hardware | **NOT TESTED** (brak sprzętu) |

## 1. Stan początkowy

- Drzewo robocze zawierało ~121 zmodyfikowanych/nieśledzonych plików użytkownika — zachowane, nic nie cofano, nie commitowano.
- Pasek postępu: `RenderProgressTracker` mapował klatki na 0..92%, finalizację na 92..99.9%, prep do 2%; backendy wysyłały własne `global_pct` (NVIDIA `10 + 88·f`, Intel finalize 97.5/98.5/99.5, AMD 94/98.5/99.5, GPMF 98..99.8); GUI obcinało pasek do 99.9% do momentu `completed`.
- Analizator QP w repo: `src/qp_analyzer.py` (parser składni nagłówków slice HEVC/H.264, bez dekodowania CABAC). Narzędzie `hevcqp` / `ffprobe_mod` z raportu `RAPORT_INTEL_HEVCQP_EKSPERYMENT_20261017.md` **nie istnieje na maszynie** (szukano w obu repozytoriach i na dysku). Raport `RAPORT_INTEL_HEVC_QP_FEASIBILITY_PLAN_20261107.md` wskazany w zadaniu **nie istnieje** w repozytorium.

## 2. Zmienione pliki

| Plik | Zmiana |
|---|---|
| `src/qp_post_export.py` (nowy) | Etap QP po eksporcie: sprawdzenie zamknięcia uchwytów (Windows `CreateFileW` share-mode 0), weryfikacja MP4 (ffprobe, read-only), uruchomienie istniejącego `qp_analyzer.analyze_qp`, bramka wiarygodności, raport JSON, formatowanie wierszy GUI. |
| `src/qp_analyzer.py` | Tylko dodanie serii `frame_qp_avg` (średnie QP kolejnych obrazów, ważone CTU) do istniejącego wyniku HEVC. Algorytm bez zmian. |
| `src/gui/export_queue.py` | Pola `qp_analysis_*` w `ExportJob` (snapshot z opcji), stan `qp_analysis`, wątek analizy, `cancel_qp_analysis`, `retry_qp_analysis`, obsługa restartu, reset przy „Ustaw jako oczekujące”. |
| `src/gui/qt/tabs/render_tab.py` | Checkbox w wierszu z „Podgląd HUD…”, zapis w `app_preferences.json`, opcja `qp_analysis_after_export`, mały pasek + etykieta analizy QP, etykiety kolejki, menu „Anuluj/Ponów analizę QP”, anulowanie analizy przyciskiem Anuluj, analiza dla eksportu bezpośredniego, cap paska 100%. |
| `src/gui/qt/_mixins/render_mixin.py` | Jedno źródło procentu: zakodowane/wszystkie klatki; prep nie przesuwa paska; finalizacja = 100% (determinate); backendowe `global_pct` ignorowane. |
| `src/render_progress.py` | `RenderProgressTracker`: render 0..100%, prep bez ruchu, finalize/complete = 100%. |
| `src/ffmpeg/intel_native_exporter.py` | Postęp z licznika **zakodowanych** klatek DLL (`intel_native_pipeline_get_stats().encoded_frames`, ≤10 Hz, bez synchronizacji GPU); etykieta „Finalizacja” dopiero po `intel_native_pipeline_finish()` (flush ostatnich klatek). A/B: `TELEM_PROGRESS_ENCODED=0`, ślad: `TELEM_PROGRESS_TRACE=1`. |
| `src/gui/qt/application.py` | Harness Intel/CPU/Generic: `--qp-analysis`, `--qp-cancel-retry`, próbki postępu i stanów kolejki, czekanie na koniec etapu QP. Checkbox ustawiany bez zapisu preferencji użytkownika. |
| `tests/test_qp_post_export_and_progress.py` (nowy) | 15 testów regresji (opis §6). |
| `tests/test_export_finalization_lifecycle.py`, `tests/test_finalization_tracker.py` | Aktualizacja oczekiwań starego kontraktu (92%/98.5%) do nowego (100% po zakodowaniu wszystkich klatek, „complete” dopiero na końcu). |

Nie zmieniano: algorytmów kodowania, presetów, VBR/bitrate, HDR/Main10, live mux audio, DLL natywnych (żadnego rebuildu), AMD/NVIDIA kodu backendu.

## 3. Checkbox „Analiza QP po eksporcie”

- Umieszczony w `QHBoxLayout` razem z „Podgląd HUD podczas renderowania” (bezpośrednio na prawo, `addStretch` po prawej) — ta sama forma, odstępy i skalowanie DPI dziedziczone z `QFormLayout`. Test sprawdza kolejność w wierszu.
- Domyślnie OFF; zapis przy przełączeniu: `app_preferences.json` klucz `qp_analysis_after_export` (ten sam mechanizm co pozostałe ustawienia globalne).
- Wartość trafia do `options["qp_analysis_after_export"]` w chwili eksportu/dodania do kolejki → `ExportJob.qp_analysis_enabled` (snapshot). Późniejsza zmiana checkboxa nie zmienia istniejących zadań (test).
- Dostępność niezależna od producenta GPU; analiza obsługuje pliki HEVC (inny kodek → status „niedostępna” z opisem).

## 4. Uruchamianie i prezentacja analizy QP

Kolejność (kolejka): render worker → walidacja MP4 (`validate_partial_output`) i GPMF → `emit_terminal_state("completed")` → `notify_render_done(success)` → status `qp_analysis` (slot renderu nadal zajęty → następny eksport nie startuje) → wątek: czekanie na zamknięcie wszystkich uchwytów (share-mode 0, ≤10 s) → `verify_final_mp4` (ffprobe, kontener, HEVC, czas) → `analyze_qp` (demux `-c copy` przez pipe, bez kopii pliku, bez modyfikacji MP4) → wynik → status `done` („Zakończono”), zwolnienie slotu.

Bramka wiarygodności (wymaganie „nie pokazuj Slice QP = 26”):
- `EXACT` (cu_qp_delta wyłączone → QP bloków = Slice QP) → status `done`: średnie, min, max, liczba klatek, czas, seria `frame_qp_avg` + histogram w raporcie JSON.
- `SLICE_ONLY` (cu_qp_delta włączone — Intel oneVPL, QSV, x265 z AQ) → status `unavailable`, komunikat „Rzeczywiste QP niedostępne…”, **bez żadnej wartości QP**.
- Nie używa się QP oneVPL, wartości domyślnych ani szacunków.

**BLOCKED — rzeczywiste QP dla Intel HEVC.** Eksporty Intel (i QSV/Generic, CPU x265) mają `cu_qp_delta_enabled_flag=1`; istniejący analizator odczytuje tylko nagłówki slice, więc dla nich zwraca `SLICE_ONLY` i etap kończy się statusem „niedostępna”. Analizator CU-QP (`hevcqp` + `ffprobe_mod`, zmodyfikowany dekoder FFmpeg, LGPL 2.1), który w eksperymencie 2026-10-17 dał realne QP 16–35, nie jest dostępny na maszynie. Jego odbudowa wymaga pobrania źródeł FFmpeg/toolchainu MSYS2 — nie wykonano bez zgody. Mechanizm jest gotowy na podmianę źródła danych w `run_post_export_qp_analysis`.

Prezentacja:
- Główny pasek eksportu zostaje na 100%, status w linii statystyk zmienia się na „Analiza QP”, potem „Zakończono”.
- Mały pasek pod statystykami + tekst „Analiza QP: N / M klatek | Czas | ETA” (M z `nb_frames` gotowego MP4; bez M — pasek aktywności bez procentu).
- Wiersz kolejki: `ANALIZA QP N / M klatek`, po rozwinięciu zakończonego zadania: wynik/„niedostępna — powód” oraz ścieżka raportu.
- Raport: `%APPDATA%\SportCamHUD\qp_analysis\<job_id>.qp.json` (eksport bezpośredni: `<nazwa>_<data>.qp.json`); w kolejce JSON tylko podsumowanie (bez serii), log: `[QP ANALYSIS START/DONE]`, `[QP POST]`.
- Błąd analizy → status zadania nadal sukces eksportu, błąd QP raportowany osobno (test).
- Anulowanie: przycisk Anuluj / STOP kolejki / menu „Anuluj analizę QP” → tylko analiza; MP4 nietknięty. Ponowienie: menu „Ponów analizę QP” (bez ponownego kodowania) lub „Ustaw jako oczekujące” (pełne zadanie). Restart w trakcie analizy → zadanie `done`, QP „przerwana”.

## 5. Nowa definicja postępu i finalizacja = 100%

`global_percent = 100 · zakodowane_klatki / klatki_do_eksportu`, monotonicznie w obrębie sesji (bez resetu między segmentami), liczone w jednym miejscu (`render_mixin.emit_render_progress`) — spójnie dla wszystkich backendów; backendowe wycinki `global_pct` są ignorowane.
- Przygotowanie (HUD, mapa, enkoder): tylko opis statusu, pasek bez ruchu (0%).
- `frame == total` lub faza `finalize` → 100%, tryb determinate (także dla etapów bez licznika, np. mux). Stan `finalizing` ≠ `completed` — „Zakończono” dopiero po sukcesie finalizacji i walidacji.
- ETA eksportu = (pozostałe klatki) / (rzeczywiste FPS backendu); w finalizacji brak ETA. ETA analizy QP liczone osobno.
- Źródło liczby klatek: Intel native — licznik zakodowanych bitstreamów DLL (nowe); NVIDIA native — `completed_frames` pętli natywnej (po pobraniu bitstreamu); AMD — `frame_idx+1` po submit (brak licznika zakodowanych w Pythonie — ograniczenie); CPU/Generic — klatki przekazane do potoku FFmpeg (ograniczony bufor).
- Intel: flush ostatnich ~9 klatek (głębokość asynchroniczna) jest kompresją, więc status „Eksportowanie” trwa do powrotu `intel_native_pipeline_finish()`, następnie „Finalizacja — 100%”.

## 6. Testy

Jednostkowe/GUI (pytest, Python 3.15):
- `tests/test_qp_post_export_and_progress.py`: 15/15 PASS — snapshot per job; brak „Zakończono” przed analizą i blokada następnego eksportu; brak analizy przy OFF i przy błędzie eksportu; błąd analizy ≠ błąd eksportu; anulowanie (MP4 bajtowo bez zmian) i ponowienie; reset przy requeue; restart → „przerwana”; SLICE_ONLY nigdy nie pokazuje 26; otwarty uchwyt blokuje analizę; **realne zmienne QP z istniejącego analizatora** na klipie x265 QP30 (EXACT, I/P/B: 27/30/31/32, 30 klatek, MP4 niezmieniony, brak kopii); postęp 1800/3600/900 klatek (25/50/75/100%, prep 0%, finalize 100%); checkbox (OFF, wiersz, zapis, odczyt).
- Zestaw docelowy (postęp, finalizacja, kolejka, analizator, inspektor MP4): **141 passed**.
- Pełny zestaw `tests/`: 3325 passed, 183 failed, 17 errors, 145 skipped (522 s, exit 1). Niepowodzenia w plikach dotykających zmienionych modułów przejrzano: przyczyny niezależne od tych zmian (niedostępny `E:\Exports`, brak karty AMD, brak pliku `test_qsv_live_mux.mp4`, lista enkoderów z `generic`, istniejące wyświetlanie legacy `average_qp`/compression_text w popupie/statusie, geometria podglądu — sizeHint panelu zmierzony 694 px z i bez nowego checkboxa). Pełnej linii bazowej sprzed zmian nie uruchomiono (drzewo zawiera niezacommitowane zmiany użytkownika) — **NOT PROVEN**, że liczba porażek jest identyczna jak przed zmianą.

Harness GUI (`SportCamHUD.py --test-*-export`, offscreen, izolowane APPDATA). Dane: `C:\GoPro\GX010378.MP4` + `C:\GoPro\2026-10-15_15-03-50.fit` — ta sama para co w istniejącym harnessie Intel i raporcie `RAPORT_USUNIECIE_QP_INTEL_WYDAJNOSC_20261019.md`; kanoniczne pary z `BENCHMARKS.md` (`Video/…`) nie są dostępne na maszynie. Layout `Raporty/intel_vbr_qp_20261017/layout.json` (SHA256 `820e3bc6…`), native HEVC Fast, 40M, 3840×2160, 30000/1001. Surowe wyniki: `Raporty/qp_post_export_progress_20261108/*/harness.json`, `export.log`.

| # | Test | Wynik |
|---|---|---|
| 1 | Intel HEVC QP OFF, direct, 1800 kl. (r1, r3) | PASS — 1800 klatek, MP4 poprawny, A/V |
| 2 | Intel HEVC QP ON, kolejka, 1800 kl. (r4) | PASS — sekwencja `running → finalizing → qp_analysis → done`; analiza 32.6 s po finalizacji |
| 3 | FPS porównywalny z ~50 | NOT PROVEN (bateria) — w tych samych warunkach QP ON 28.5 vs QP OFF 26.0 / 25.6 render FPS |
| 4 | Rzeczywiste zmienne QP | Intel: **BLOCKED** (SLICE_ONLY → „niedostępna”, 26 nie pokazane); mechanizm i analizator: PASS na x265 (EXACT, zmienne) |
| 5 | Pasek = zakodowane klatki | PASS — `render_pct_matches_frames=True`, monotoniczny; ślad `[PROGRESS ENCODED] submitted=26 encoded=17` |
| 6 | „Finalizacja” ⇒ 100% | PASS — `first_finalize_pct=100.0`, wszystkie próbki finalizacji 100%, determinate |
| 7 | Pasek główny po analizie | PASS — w trakcie i po analizie `bar_value=100`, widoczny, status „Analiza QP” → „Zakończono” |
| 8 | Zadanie kończy się po wszystkich etapach | PASS — `done` dopiero po analizie; slot zajęty w trakcie (test jednostkowy) |
| 9 | Anulowanie i ponowienie (r5, 300 kl.) | PASS — Anuluj w trakcie (6/300) → `done/cancelled`, MP4 poprawny (300 kl., audio); ponowienie → `done/unavailable` |
| 10 | QP OFF zachowuje funkcjonalność | PASS — brak etapu QP, brak wywołań analizatora |
| 11 | Live mux audio | PASS — AAC LC 48 kHz 2 ch; video 60.060 s / audio 60.053 s |
| 12 | Orientacja, HDR, audio, metadane | PASS — HEVC Main10 `yuv420p10le`, `arib-std-b67`/BT.2020/pc, rotation −180, `hvc1` — identyczne ze źródłem dla OFF i ON. Uwaga: `creation_time` źródła nie jest przenoszony w obu przebiegach (mux nie był zmieniany; do osobnej weryfikacji). |
| — | Generic (QSV) direct QP ON 60 kl. | PASS — 57→59 kl. (95–98.3%) → Finalizacja 100% → Zakończono; analiza dla eksportu bezpośredniego działa |
| — | CPU direct QP ON 30 kl. | PASS — 28→29 kl. → Finalizacja 100% → Zakończono |

## 7. Porównanie FPS

| Przebieg (1800 kl., ta sama konfiguracja) | Render FPS | Efektywne FPS | Finalizacja |
|---|---|---|---|
| Referencja 2026-10-19 (raport usunięcia QP Intel) | 53.031 | 51.380 | — |
| r1 QP OFF (nowy kod) | 47.82 | 46.61 | 0.50 s |
| r2 QP OFF, `TELEM_PROGRESS_ENCODED=0` (stare liczenie) | 25.61 | 25.11 | 0.54 s |
| r3 QP OFF (powtórzenie r1) | 26.05 | 25.47 | 0.42 s |
| r4 QP ON, kolejka (analiza po eksporcie) | 28.51 | 27.95 | 0.39 s |

Od r2 laptop pracował **na baterii** (`BatteryStatus=1`, 17%→15%; moc pakietu ~10 W wobec ~28–34 W w smoke), więc spadek ~48→26 FPS dotyczy także przebiegu z identyczną konfiguracją (r3) i nie wynika ze zmian. W tych samych warunkach: nowe liczenie postępu (r3) ≈ stare (r2), a włączona analiza QP (r4) nie obniża FPS eksportu (analiza startuje po finalizacji). Porównania z ~50 FPS na zasilaniu sieciowym **nie wykonano** — do powtórzenia po podłączeniu zasilania.

## 8. Ograniczenia / ryzyka

- Intel/QSV/CPU-x265 HEVC: brak rzeczywistego QP (wymaga analizatora CU-QP; obecny daje tylko SLICE_ONLY → „niedostępna”).
- AMD: postęp z `frame_idx+1` po submit (nie licznik zakodowanych); NVIDIA: licznik pętli natywnej. Oba bez testu sprzętowego (NOT TESTED). Zmiana wspólna (render_mixin/render_progress) — wymagany smoke AMD wg AGENTS.md §19: NOT TESTED (brak GPU AMD).
- Intel: skok paska z ~99.5% na 100% w chwili zakończenia flushu (realne kodowanie ostatnich klatek).
- Analiza 4K w Pythonie: ~55 kl./s na tej maszynie (1800 kl. w 32.6 s) — wydłuża czas zadania kolejki o ten czas.
- Pełny zestaw testów ma wiele istniejących niepowodzeń; brak twardej linii bazowej.

## 9. Izolacja backendów

Bez zmian w kodzie natywnym i DLL. Zmiana specyficzna dla Intel tylko w `intel_native_exporter.py` (odczyt istniejących statystyk, kolejność etykiety finalizacji). AMD/NVIDIA: tylko wspólna warstwa procentów w GUI (ignorowanie ich `global_pct`); ich eksportery niezmienione.

## 10. Commit

Nie wykonano commita (drzewo robocze zawiera ~120 niezacommitowanych zmian użytkownika, których nie należy mieszać z tym zadaniem).

**Wynik końcowy: PARTIAL** — funkcjonalność kolejki/GUI/postępu PASS; rzeczywiste QP dla Intel HEVC BLOCKED; porównanie FPS z ~50 NOT PROVEN (bateria).
