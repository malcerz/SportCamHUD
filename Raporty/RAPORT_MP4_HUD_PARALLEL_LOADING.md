# Raport — P0: równoległe przygotowanie HUD podczas otwierania MP4

Branch `main`, HEAD `e8d1fe5`. Drzewo robocze zawierało niezacommitowane zmiany z poprzedniego
zadania (wycinanie + bramka HUD) — zachowane, nic nie resetowano. Bez commit/push.
Algorytmy GPMF, wygląd HUD, DLL-e i backendy GPU — bez zmian.

**Werdykt: PASS** (z pozycjami NOT TESTED w §10).

| Scenariusz (od wyboru pliku do pokazania gotowej Edycji) | przed | po | zmiana |
|---|---|---|---|
| GX010418 + FIT, ciepły cache (6 + 6 uruchomień) | 3,97 s | 2,74 s | −1,23 s (−31 %) |
| GPMF bez FIT (Gx010370) | 2,00 s | 1,13 s | −0,87 s (−44 %) |
| 2 pliki MP4 (Gx010370 + GX010418) | 4,86 s | 3,12 s | −1,74 s (−36 %) |
| GX010418 + FIT, zimny cache telemetrii | 4,63 s | 3,26 s | −1,37 s (−30 %) |

Edycja pokazuje się raz, z gotowym podglądem i wskaźnikami: `preparing=False` w chwili pokazania,
0 aktywnych migawek „Przygotowywanie” po pokazaniu, pierwsza klatka HUD identyczna piksel w piksel
ze starą kolejnością (`max_diff 0`).

---

## 1. Zadanie i korekta poprzedniej interpretacji

Poprzedni etap przesunął przygotowanie HUD pod ekran „Wczytywanie” (ten sam łańcuch pracy, tylko
schowany). Tu celem było **rzeczywiste skrócenie**: przygotowanie HUD ma biec równolegle z odczytem
MP4, bez dodatkowego etapu i bez ponownych obliczeń.

## 2. Stan początkowy — profil i zidentyfikowane straty

Pomiar: `tools/hud_load_probe.py` w prawdziwym oknie (mpv, 4K, podgląd 1672×940), profil
`SPORTCAMHUD_HUD_PROFILE=1` + próbkowanie stosów wątków co 10 ms. Kod przed zmianami:
3,89 / 4,02 / 4,02 s (GX010418 + FIT).

Łańcuch był w całości sekwencyjny, a przygotowanie HUD zaczynało się dopiero po końcu `bg_load`:

```
ffprobe ×3 → GPMF → FIT parse → oś czasu → sync → kompas → [bg_load koniec 1,09 s]
  → Lean (0,26 s) → sprawdzenie kafelków na wątku GUI (0,45 s) → ExportProbe → migawka wejścia (0,23 s)
  → start procesu modelu (0,26 s) + importy (0,11 s) → model (0,59 s) → otwarcie kolumn (0,49 s)
  → pierwsza klatka (0,25 s) → Edycja 3,97 s
```

| # | Strata | Koszt | Przyczyna (z próbkowania) |
|---|---|---|---|
| 1 | Sprawdzenie kafelków eksportu na wątku GUI | ~0,45 s | `export_readiness_state → map_export_gate → has_tiles` wykonywane **przed** startem danych HUD, gdy mapa jeszcze się przygotowuje |
| 2 | Zimny start procesu modelu HUD | ~0,37 s | `Process.start()` + import `intel_native_exporter` dopiero po zebraniu wszystkich danych |
| 3 | Otwieranie plików kolumn po kolei | ~0,49 s (CPU 0,06 s) | `np.load` kanał po kanale; każde `open()` świeżo zapisanego pliku blokuje (skaner dostępu) |
| 4 | Lean liczony po zakończeniu wczytywania | ~0,26 s | żądanie dopiero z automatu gotowości, choć zależy tylko od IMU |
| 5 | ExportProbe (ffprobe + metadane) po Lean | ~0,08 s | jw., zależy tylko od wideo i telemetrii kamery |
| 6 | Dwa żądania mapy | drobne | geometria podglądu ustalana dopiero w „hud_preparing”, już po pierwszym żądaniu |
| 7 | FIT parsowany po GPMF | 0,5–0,6 s CPU | zależy wyłącznie od pliku FIT |

## 3. Zależności (co musi następować po sobie i dlaczego)

| Krok | Wymaga | Start teraz |
|---|---|---|
| Proces modelu HUD (utworzenie + importy) | niczego z projektu | t = 0 |
| Parsowanie FIT | pliku FIT | t = 0 |
| ffprobe: czasy trwania, klasyfikacja HDR/SDR | plików MP4 | t = 0 (obok sondy kandydata) |
| Geometria podglądu (rozmiar kafelków i klatki) | wymiarów/rotacji wideo | po sondzie wideo (stan `video_ready`) |
| GPMF / telemetria kamery | plików MP4 | jak dotąd (kolejność klipów zachowana) |
| Lean, ExportProbe | telemetrii kamery (IMU, metadane) | zaraz po GPMF |
| Dopasowanie FIT, oś czasu, sync | rekordów FIT **i** `start_dt_utc` z GPMF | po GPMF (rekordy już sparsowane) |
| Kompas hybrydowy | FIT + IMU + sync | po sync |
| Mapa (kafelki) | tor GPS (FIT/GPMF po sync), okno czasu, rozmiar podglądu | koniec `bg_load` |
| Model danych HUD (wykresy, zakresy, telemetria klatek) | **wszystkiego** powyżej prócz kafelków | koniec `bg_load`, natychmiast |
| Pierwsza klatka HUD | modelu + gotowej mapy | zaraz po modelu |

Nieusuwalny łańcuch krytyczny po zmianach (GX010418 + FIT, 2,70 s):

| Etap | Koszt | Dlaczego sekwencyjny |
|---|---|---|
| Dane wejściowe w procesie GUI (FIT, GPMF, sync, kompas, Lean) | 1,24 s | ~1,2 s czystego Pythona pod jednym GIL — wątki nie skracają sumy CPU |
| Migawka wejścia (pickle + pamięć współdzielona) | 0,23 s | wymaga kompletnych danych |
| Model w procesie potomnym | 0,65 s | algorytm bez zmian (build 0,28 + kolumny 0,18 + stany natywne 0,18) |
| Otwarcie kolumn | 0,17 s | pliki powstają w procesie potomnym |
| Pierwsza klatka | 0,27 s | wymaga modelu; pierwsze rysowanie wszystkich wskaźników |
| Pokazanie Edycji | 0,06 s | zdarzenia Qt |

Mapa (0,85 s) biegnie równolegle z modelem i kończy się przed nim — nie jest na ścieżce krytycznej.

## 4. Zmiany w pipeline

```
PRZED:  [ffprobe→GPMF→FIT→sync→kompas] → [Lean] → [kafelki GUI] → [probe] → [migawka] → [spawn+import] → [model] → [kolumny 1×] → [klatka]

PO:     t=0 ┬ ffprobe kandydata ─ GPMF ─┬─ dopasowanie FIT ─ oś czasu ─ sync ─ kompas ─┐
            ├ parsowanie FIT ───────────┘                                             ├→ migawka → model → kolumny 8× → klatka
            ├ ffprobe czasy / kolor                                                   │      ║
            ├ proces modelu: spawn + importy ─ czeka na migawkę ──────────────────────┘      ║ równolegle: mapa
            └ (po GPMF) Lean, ExportProbe ───────────────────────────────────────────────────╝
```

1. **Proces modelu startuje przy wyborze pliku** (`prepared_hud_process.prewarm`): tworzy się i
   importuje model obok odczytu MP4, potem czeka na migawkę. `prepare_in_process` przekazuje mu
   wejście zamiast uruchamiać nowy proces. Nieużyty proces jest zwalniany (anulowanie, błąd, model
   już w pamięci) albo przejmowany przez następne wczytanie. Proces uruchomiony przy innym środowisku
   (`os.environ`) nie jest używany — startuje świeży, jak dawniej.
2. **FIT parsowany od t = 0** w osobnym wątku; `load_fit(preparsed=…)` (istniejący parametr) używa
   tych rekordów — parsowanie odbywa się raz (`fit.parse preparsed=True`).
3. **ffprobe czasów trwania i klasyfikacja koloru** biegną obok sondy kandydata; wynik jest
   odbierany w tym samym miejscu, w którym był liczony (te same wyjątki, ta sama kolejność sygnałów).
4. **Lean i ExportProbe** ruszają zaraz po telemetrii kamery (`_start_early_hud_inputs`); automat
   gotowości zastaje je gotowe. Oba żądania są idempotentne.
5. **Geometria podglądu wcześniej**: nowy stan `video_ready` → podgląd dostaje rozmiar zakładki
   Edycja zanim ruszy mapa (jedno żądanie mapy zamiast dwóch). Ekran „Wczytywanie” pozostaje widoczny.
6. **Sprawdzenie kafelków eksportu pominięte w trakcie otwierania** (gdy mapa jest w stanie
   `preparing`): eksport i tak nie może wtedy wystartować, a skan blokował wątek GUI i start modelu.
   Po otwarciu gotowość jest przeliczana ponownie (z bramką). Przy błędzie mapy bramka działa jak dotąd.
7. **Pliki kolumn otwierane w 8 wątkach** (`RenderTelemetryCache.load`): te same tablice `memmap`,
   ta sama kolejność kolumn.
8. Przełącznik diagnostyczny `SPORTCAMHUD_SEQUENTIAL_LOAD=1` przywraca dawną kolejność (do pomiarów A/B).

Nie dodano żadnego ekranu, okna ani etapu; nie ma timerów ani sztucznych opóźnień; nie są
przygotowywane żadne klatki z wyprzedzeniem poza pierwszą.

## 5. Zmienione pliki

| Plik | Zmiana |
|---|---|
| `src/prepared_hud_process.py` | `prewarm`, `discard_warm`, przejęcie procesu w `prepare_in_process` |
| `src/gui/qt/_mixins/project_mixin.py` | równoległe kroki w `bg_load`, `_start_early_hud_inputs`, `_start_export_probe`, `_prewarm_hud_model`, pominięcie bramki kafelków w trakcie otwierania, stan `video_ready` |
| `src/gui/qt/main_window.py` | obsługa `video_ready` (geometria podglądu poza ekranem) |
| `src/render_telemetry_cache.py` | równoległe otwieranie kanałów |
| `tests/test_parallel_project_load.py` | nowe (10 testów) |
| `tools/hud_load_probe.py` | scenariusz `cancel`, zapis pierwszej klatki (`PROBE_FRAME_OUT`) |

## 6. Wyniki przed/po

Metryka: czas od `sig_files_selected` do pokazania zakładki Edycja (`first_projekt_tab.t`).
„Przed” = `SPORTCAMHUD_SEQUENTIAL_LOAD=1` w tym samym drzewie, uruchomienia naprzemienne. Tryb ten
odtwarza kod sprzed zmian (3,67–4,31 s wobec 3,89–4,02 s zmierzonych przed edycją).

| Scenariusz | przed [s] | po [s] |
|---|---|---|
| GX010418 + FIT, seria 1 | 3,67 / 3,78 / 4,05 | 2,81 / 2,79 / 2,79 |
| GX010418 + FIT, seria 2 (kod końcowy) | 4,31 / 3,97 / 4,04 | 2,69 / 2,70 / 2,67 |
| GPMF bez FIT | 2,04 / 1,95 | 1,12 / 1,13 |
| 2 pliki MP4 | 4,74 / 4,97 | 3,14 / 3,09 |
| zimny cache telemetrii + FIT | 4,65 / 4,60 | 3,27 / 3,25 |

Poprzedni raport podawał 4,56 s dla GX010418 + FIT; tego dnia ten sam kod dawał 3,9–4,0 s
(inne obciążenie maszyny), dlatego porównanie oparto na pomiarach A/B z jednej sesji.

Profil etapów, GX010418 + FIT (czas zakończenia od startu wczytywania):

| Kamień milowy | przed | po |
|---|---|---|
| telemetria kamery gotowa | 0,31 s | 0,72 s* |
| FIT sparsowany | 0,87 s | 0,51 s |
| FIT + sync gotowe | 1,02 s | 0,93 s |
| Lean gotowy | 1,39 s | 1,23 s |
| koniec `bg_load` | 1,09 s | 1,24 s* |
| start migawki wejścia modelu | 1,91 s | 1,26 s |
| proces modelu gotowy do pracy | 2,56 s | 0,94 s (czeka) |
| model gotowy | 3,16 s | 2,18 s |
| mapa gotowa | 2,30 s | 2,10 s |
| kolumny otwarte | 3,65 s | 2,35 s |
| pierwsza klatka HUD / `hud_ready` | 3,91 s | 2,64 s |
| Edycja pokazana | 3,97 s | 2,70 s |

\* Wątki Pythona dzielą GIL: równoległy FIT spowalnia ffprobe/GPMF w procesie GUI, więc sam
`bg_load` nie kończy się wcześniej. Zysk pochodzi z tego, co dawniej stało za nim w kolejce.

## 7. Testy scenariuszy

| Scenariusz | Wynik |
|---|---|
| GPMF bez FIT | PASS — 1,12 s, Edycja gotowa, 0 migawek po pokazaniu |
| MP4 + FIT | PASS — 2,67–2,81 s |
| Kilka plików MP4 (2 klipy) | PASS — 3,09–3,14 s |
| Ciepły / zimny cache | PASS — zimny = świeży `TELEM_CACHE_ROOT` (GPMF, telemetria, kompas liczone od zera); cache kafelków mapy i cache plików systemu pozostały ciepłe |
| Wykresy + mapa + kompas | PASS — układ domyślny: 2 wykresy, mapa, kompas, Lean, 2 zegary |
| Szybkie otwarcie kolejnego projektu (po 0,4 s i 2,0 s) | PASS — 1 × `ready`, 1 × przejście do Edycji, projekt końcowy = drugi; przy 0,4 s drugi projekt przejął czekający proces modelu, przy 2,0 s pierwsze przygotowanie przerwane |
| Anulowanie (`clear_project` po 0,3 / 1,0 / 1,8 s) | PASS — 0 × `ready`, zakładka „Wczytywanie”, brak procesu potomnego, brak czekającego procesu modelu, `hud_data_building=False` |
| Brak duplikowania pracy | PASS — po jednym: `fit.parse` (preparsed), `lean.compute`, `compass.prepare_total`, `map.requirements`, `map.prepare`, `load.export_probe`, `proc.input_snapshot`, `model.prepare_total`; 1 żądanie mapy (dawniej 2); przełączanie Edycja↔Rendering ×3: ten sam provider, 0 migawek |
| Renderowanie HUD | PASS — pierwsza klatka (1672×940): `max_diff 0`, `MAE 0.0`, `different_pixels 0` między starą a nową kolejnością; 197 114 nieprzezroczystych pikseli w obu |

pytest (39 plików: wczytywanie, HUD, gotowość, Lean, mapa, kolejka, wycinanie): **331 passed,
7 failed, 5 skipped, 1 xfailed**. Wszystkie 7 niepowodzeń istniało przed zmianami:

* 5 znanych z poprzedniego raportu: 3× `test_export_lifecycle_p1_fixes`,
  `test_lean_ready_completion::test_frame_timeout…`, `test_intel_queue_native_fallback_hwdownload::…root_cause…`;
* 2 potwierdzone na czystym eksporcie HEAD (`git archive`):
  `test_prepare_on_load_contract::test_prepared_hud_data_is_returned_only_for_identical_inputs`,
  `test_activity_ux_timeline::…bg_load_has_no_unbound_local`.

Ten sam zestaw 7 niepowodzeń występuje z `SPORTCAMHUD_SEQUENTIAL_LOAD=1`. Nowe regresje: 0.
Pierwszy przebieg wykazał 9 dodatkowych niepowodzeń (atrapy kontrolera bez nowych metod) —
usunięte przez przeniesienie dwóch pomocników na poziom modułu; testów nie zmieniano.

## 8. Ryzyka i regresje

* **Proces modelu startowany z wyprzedzeniem** — nowy cykl życia. Zabezpieczenia: jeden proces naraz,
  kontrola `is_alive`, kontrola środowiska, zwalnianie przy anulowaniu/błędzie/wyczyszczeniu,
  powrót do dawnego `Process.start()` gdy przekazanie się nie uda. Przy anulowaniu w trakcie
  tworzenia procesu wątek startowy sam go zwalnia.
* **Kontencja GIL**: FIT, Lean i kompas liczone w wątkach spowalniają się wzajemnie (kompas
  0,04 → 0,22 s ściany), suma CPU bez zmian.
* **Anulowanie nie przerywa parsowania FIT** (do ~0,5 s pracy wątku w tle po anulowaniu); wynik jest odrzucany.
* **Bramka kafelków pominięta w trakcie otwierania**: zadanie kolejki czekające na to wczytanie
  dostanie „gotowe” po zakończeniu mapy / otwarciu projektu, nie wcześniej. Nie testowano z prawdziwą kolejką.
* `proc.unpickle_result` nadal 0,17 s przy 0,02 s CPU — blokujące `open()` świeżych plików.

Dalsza możliwa redukcja (niewykonana): parsowanie FIT w osobnym procesie — szacunkowo −0,10…0,15 s,
kosztem drugiego procesu przy każdym wczytaniu.

## 9. Izolacja backendów

Nie zmieniano kodu NVIDIA/AMD/Intel, DLL-i, kompozytorów ani enkoderów. Zmiany wspólne:

* `render_telemetry_cache.load` — używane także przez eksporty; wynik identyczny (test
  `test_parallel_channel_open_equals_sequential`: ta sama kolejność i zawartość kolumn, `memmap`).
* `prepare_in_process` — ten sam `_worker`, ta sama migawka wejścia; różni się tylko moment startu procesu.
* Bramka kafelków — pomijana wyłącznie przy `_hud_load_pending` i mapie w stanie `preparing`.

**NOT TESTED:** smoke eksportu AMD po zmianie wspólnej (§19 AGENTS.md) — nie uruchomiono żadnego
eksportu w tym zadaniu; zestaw benchmarkowy `Video/` nie istnieje na tym komputerze.

## 10. NOT TESTED / NOT PROVEN

* NOT TESTED: eksport (AMD/NVIDIA/Intel/CPU) po zmianach; pixel-parity eksportu.
* NOT TESTED: zimny cache kafelków mapy (pobieranie HTTP) i zimny cache plików systemu (pierwsze otwarcie po restarcie).
* NOT TESTED: GPX; DJI; projekt 3+ klipów; MP4 + FIT w projekcie wieloplikowym (brak pary w `BENCHMARKS.md` na tym komputerze — użyto GX010418 + `2026-11-02_14-55-08.fit` z poprzedniego raportu, jawnie).
* NOT TESTED: kolejka eksportu czekająca na wczytywany projekt; wersja spakowana (frozen) aplikacji.
* NOT TESTED: backend podglądu QMediaPlayer / bez mpv (pomiar tylko z mpv).
* NOT PROVEN: zysk na innej maszynie — koszty startu procesu i `open()` zależą od skanera dostępu.
* Sonda kończy się kodem `0xC0000005` po zapisaniu wyników (`os._exit` przy aktywnym mpv) — artefakt narzędzia, znany z poprzedniego raportu.

## 11. Podsumowanie

```
TASK:        P0 — przygotowanie HUD równolegle z otwieraniem MP4
STATUS:      PASS (eksport i zimny cache kafelków NOT TESTED)

CHANGED:     prepared_hud_process.py, project_mixin.py, main_window.py, render_telemetry_cache.py,
             tests/test_parallel_project_load.py, tools/hud_load_probe.py
TESTED:      GPMF, MP4+FIT, 2 klipy, ciepły/zimny cache telemetrii, ponowne otwarcie, anulowanie,
             brak duplikatów, parytet pierwszej klatki (max_diff 0), pytest 331/338 (7 wcześniejszych)
NOT TESTED:  eksport na backendach, zimne kafelki mapy, GPX/DJI, kolejka, wersja frozen
PERFORMANCE: MP4+FIT 3,97 → 2,74 s (−31 %); GPMF 2,00 → 1,13 s; 2 klipy 4,86 → 3,12 s; zimny 4,63 → 3,26 s
RISKS:       cykl życia wstępnie uruchomionego procesu modelu; kontencja GIL; bramka kafelków w trakcie otwierania

REPORT:      Raporty/RAPORT_MP4_HUD_PARALLEL_LOADING.md
```
