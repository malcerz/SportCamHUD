# Raport — wspólne wycinanie fragmentów + pełne przygotowanie HUD podczas wczytywania

Branch `main`, HEAD `e8d1fe5`, drzewo robocze z wcześniejszymi, niezacommitowanymi zmianami
(zachowane; nic nie resetowano). Bez commit/push. `def_layout.json`, algorytmy GPMF P1–P5,
DLL-e i live mux — bez zmian.

**Werdykt: PARTIAL** (szczegóły w §11). Poprawność wycinania potwierdzona rzeczywistymi
eksportami na AMD i CPU; ładowanie HUD działa jako jeden ekran. Nie zrealizowano sprzętowego
wycinania w Intel Native i Generic D3D11 (wymaga zmiany ABI w DLL) — te backendy są
przekierowane i komunikat pojawia się przed eksportem; NVIDIA/P400/Intel: brak sprzętu → NOT TESTED.

---

## 1. Przyczyny

### Wycinanie
| # | Przyczyna | Skutek |
|---|-----------|--------|
| 1 | Kolejka zapisywała regiony tylko dla AMD (`_amd_cut_regions`), przywracała tylko dla AMD | zadanie NVIDIA/Intel/CPU/Generic z kolejki eksportowało cały film |
| 2 | Intel Native odrzucał wycięcia dopiero w trakcie eksportu (`HUDNotReady`) | praca wykonana na próżno, brak komunikatu z wyprzedzeniem |
| 3 | Generic D3D11: `plan_generic_export` → `GenericFallback("P0 does not support IN/OUT cut regions")` → CPU | CPU było **zepsute z wycięciami** (poniżej) |
| 4 | **Nowo znaleziony błąd, ścieżka FFmpeg/CPU:** `select` odrzucający wycięte klatki stał *po* `overlay`, a strumień HUD zawiera już tylko zachowane klatki (widok eksportowy) | klatka HUD *k* była łączona z klatką źródła *k*, po czym odrzucano złe klatki: wideo 90 klatek zamiast 240, audio 8,02 s; walidator końcowy zablokował plik (`audio_video_timing_mismatch`) |
| 5 | Po poprawce #4 FFmpeg musi zdekodować pominięty fragment, zanim pierwsza klatka po wycięciu trafi do overlay; `_acquire_shm_slot` miał stałe 30 s | „Timed out waiting for free SHM slot" przy długim wycięciu |
| 6 | `CutMixin.add_cut_region` miało własną logikę scalania | rozbieżność z `VideoTimeline.subset_excluding` (która scala inaczej) |
| 7 | `preview_mixin` rysował czerwony napis „WYCIĘTY FRAGMENT" i zastępował HUD | sprzeczne z kontraktem „znaczniki tylko na pasku w Eksporcie" → test `test_preview_render_has_no_cut_region_overlay` |

### Dwa nieudane testy z `RAPORT_RENDER_TAB_CUT_TOOL_RESTORE.md` (rzeczywiste przyczyny)
* `test_preview_render_has_no_cut_region_overlay` — prawdziwy defekt kodu (#7); usunięto nakładkę,
  test bez zmian.
* `test_encoder_options` — przestarzały test: `get_available_backends()` zawsze dodaje `generic`,
  a test odfiltrowywał `generic` tylko z jednej strony porównania. Poprawiono test (odfiltrowanie po obu stronach).

### Ładowanie HUD
`bg_load` publikował stan `ready` (→ przełączenie na zakładkę Projekt, Wczytywanie = 100 %) **zanim**
HUD był gotowy. Pierwszą klatkę HUD składano dopiero w *widocznym* podglądzie
(`_hud_prep_request_frame` wymagało `isVisible()`), a etapy `hud_frame`/mapa/kompas kończyły się
na nakładce „Przygotowywanie wskaźników…" w podglądzie. Dodatkowo `_hud_prep_current()` zwracało
`None` zaraz po `project_ready`, więc późne etapy (np. kompas) nie miały jak się zakończyć przez ten tracker.

## 2. Pipeline ładowania — stary vs nowy

```
STARY:  wideo+metadane → telemetria/FIT → dane HUD → [project_ready, "ready", Wczytywanie=100 %]
        → przełączenie na Projekt → nakładka „Przygotowywanie wskaźników… (etap 5 z 6)”
        (mapa, kompas, wykresy, składanie klatki w widocznym podglądzie) → podgląd

NOWY:   wideo+metadane → telemetria/FIT → dane HUD → stan "hud_preparing" (Wczytywanie 95→99 %)
        → podgląd realizowany poza ekranem (geometria zakładki Projekt, bez jej pokazywania)
        → mapa/kompas/wykresy/pierwsza klatka z HUD → stan "ready", Wczytywanie=100 %
        → dopiero teraz przełączenie na Projekt (kompletny podgląd)
```
Stan gotowości to istniejący `HUD_READY`/`HudPreparation`; dodano kontroler: `_hud_load_pending`,
`_hud_prep_emit`, `_hud_load_finalize` (jednokrotna publikacja `ready`, pod blokadą).
Postęp 95–99 % wynika z liczby ukończonych etapów (bez timerów i sztucznych opóźnień).
Kontroler bez widżetu podglądu (headless) pozostaje natychmiast „ready".

## 3. Zmodyfikowane pliki
Nowe: `src/export_ranges.py`, `tests/test_export_ranges.py`, `tests/test_hud_load_gate.py`,
`tests/test_hud_loading_real_gate.py`, `tools/hud_load_probe.py`, `tools/cut_export_probe.py`,
`tools/verify_cut_output.py`.

Zmienione: `src/gui/qt/tabs/render_tab.py` (migawka/odtwarzanie kolejki, blokada przed dodaniem),
`src/gui/qt/_mixins/render_mixin.py` (preflight wycięć), `src/gui/qt/_mixins/cut_mixin.py`
(wspólna normalizacja), `src/gui/qt/_mixins/preview_mixin.py` (usunięcie nakładki),
`src/gui/qt/_mixins/project_mixin.py`, `src/gui/qt/main_window.py` (ładowanie HUD),
`src/ffmpeg/command_builder.py` (cięcie przed overlay), `src/ffmpeg/streaming.py`
(Intel → FFmpeg QSV przy wycięciach; timeout slotu SHM), `tests/test_amd_queue_trim_snapshot.py`,
`tests/test_render_tab.py`.

## 4. Wspólny model i obsługa wycięć w backendach
`ExportRanges` (`src/export_ranges.py`): niemutowalny zbiór **usuniętych** regionów na osi projektu;
normalizacja (przycięcie, sortowanie, scalanie nachodzących *i stykających się*), `kept()` =
końcowa lista regionów do zachowania, `from_in_out`, `validate()` (całość usunięta → błąd),
serializacja `to_dict`/`from_dict` z wersją schematu. Wielofilmowe przecięcia dalej obsługuje
`VideoTimeline.subset_excluding` (konsumuje `removed`) — jeden kontrakt zakresu.

| Backend | Zachowanie z wycięciami | Status testu |
|---------|-------------------------|--------------|
| AMD Native/AMF | efektywna oś czasu (live mux, kopia audio) | **PASS** rzeczywisty eksport (§6) |
| CPU (x265) | `select` przed overlay + `aselect` (audio → AAC 192k) | **PASS** po poprawce #4/#5 |
| Generic D3D11 | DLL nie ma ABI seek/skip → komunikat przed eksportem → CPU x265 | **PASS** (jako CPU; ścieżka sprzętowa z wycięciami **NIE ISTNIEJE**) |
| Intel Native | DLL bez seek → dyspozycja do FFmpeg QSV z wycięciami (zamiast błędu w połowie) | **NOT TESTED** (brak GPU Intel) |
| NVIDIA / P400 | istniejąca ścieżka widoku eksportowego | **NOT TESTED** (brak GPU) |
| inny/nieznany | `cut_support()` → eksport zablokowany z komunikatem | test jednostkowy |

Żaden backend nie eksportuje całości po cichu: `render_mixin` przed startem waliduje (`CUTS_REMOVE_ALL`,
`CUTS_UNSUPPORTED_BACKEND`) i wyświetla komunikat o przekierowaniu (Intel/Generic).
**Ograniczenia:** (a) Generic/Intel bez sprzętowego pomijania klatek — wymaga zmiany ABI i przebudowy DLL
(poza zakresem „bez zbędnych przebudów"); (b) ścieżki FFmpeg-filter dekodują pominięty fragment
(wolniej przy długich wycięciach), audio jest tam re-enkodowane do AAC przy wycięciach — **to nie jest
live mux z kopią** (AMD zachowuje kopię).

## 5. Kolejka i projekty wieloplikowe
* `_on_add_to_queue` dla **wszystkich** enkoderów zapisuje `options["_export_ranges"]` (kopia, JSON-owalna;
  lustro `_amd_cut_regions` dla zgodności); walidacja i `cut_support` przed dodaniem.
* `_restore_job_snapshot_onto_controller` odtwarza regiony dla każdego enkodera; zadanie bez migawki
  (stare) eksportuje całość jak dotąd.
* Rzeczywisty test kolejki AMD: wycięcia `[0,5] [40,50] [170,188.49]`, po dodaniu zadania GUI „Wyczyść zakres"
  (GUI = brak wycięć), zadanie wykonane z zapisanymi wycięciami → 154,988 s (oczekiwane 155,0 s).
  Odtworzenie z JSON po „restarcie" sprawdzone na poziomie serializacji (`restore_from_options`) —
  **nie** zrestartowano aplikacji (NOT TESTED).
* Projekt 3-klipowy (GX010350 + GX010370 + GX010418, 550,85 s), wycięcia przecinające **obie** granice
  klipów (`[170,190]` ∋ 179,65 s oraz `[360,370]` ∋ 362,36 s) oraz wycięcia wewnątrz klipów — eksport AMD.

## 6. Wyniki rzeczywistych eksportów i audio
Zbiór: `C:\GoPro\2026-11-02\GX010418.MP4` + `2026-11-02_14-55-08.fit` (dla pozostałych klipów brak FIT,
telemetria GPMF). **Uwaga:** nie są to pary z `BENCHMARKS.md` (katalog `Video/` nie istnieje na tym
komputerze); para wzięta z istniejącego testu `tests/test_export_queue_gui_real_run.py` i użyta jawnie,
bez zgadywania. Wyniki **nie** są benchmarkiem wydajności.

| Przypadek | Oczekiwane | Faktyczne | Klatki | A/V Δ | Weryfikacja treści* |
|-----------|-----------|-----------|--------|-------|----------------------|
| AMD bezpośrednio, 2 wycięcia środkowe | 163,488 s | 163,463 s | 4899 | −29 ms | r=0,98; audio ≤ 24 ms |
| AMD kolejka (+GUI edit po dodaniu), wycięcie na początku i końcu | 155,000 s | 154,988 s | 4645 | −1,5 ms | r=0,99; audio 3 ms, wideo lag 0 |
| AMD 3 klipy, wycięcia przez granice | 27,850 s | 27,861 s | 835 | −21 ms | r=0,98; audio 12 ms |
| CPU (x265), 2 regiony | 8,000 s | 8,008 s | 240 | +13 ms | r=0,996; lag 0 / 0 ms |
| Generic (→CPU), 2 regiony | 8,000 s | 8,008 s | 240 | +13 ms | r=0,996; lag 0 / 0 ms |

*`tools/verify_cut_output.py`: korelacja średniej jasności klatek (16×9) i obwiednia audio 8 kHz z
oczekiwaną konkatenacją zachowanych zakresów źródła. Rozdzielczość metody ≈ 1 klatka; HUD zaniża
korelację. W eksporcie AMD „direct" najlepsze przesunięcie audio to −24 ms (< 1 klatka 33 ms), przy
r(lag 0)=0,46 vs 0,90 — **brak dowodu na dokładną synchronizację sample-accurate**, tylko że offset nie
przekracza klatki; dryf na poszczególnych szwach nie był mierzony osobno.
Brak „pustych fragmentów" na granicach cięć (liczba klatek = oczekiwana ±1; ciągłość potwierdzona korelacją).
Metadane obrotu/orientacji: eksporty przeszły istniejący walidator końcowy; osobnej inspekcji displaymatrix nie wykonano.

Przed poprawką #4 ten sam eksport CPU dał 90 klatek / 8,02 s audio i został odrzucony przez walidator — to ilustruje błąd.

## 7. Zakładki / GUI wycinania
Przyciski ✂ Wytnij, ↶ Cofnij, Wyczyść zakres, IN/OUT zachowane; znaczniki na pasku tylko w Eksporcie
(bez zmian; nakładka w podglądzie usunięta). Zmiana IN/OUT po wycięciu nie wpływa na zapisane zadanie
(test kolejki). **NOT TESTED ponownie** wizualnie: wiele wycięć/cofanie/czyszczenie w prawdziwym oknie po tych zmianach
(logika `RenderTab` nie była zmieniana; `CutMixin.add_cut_region` używa teraz wspólnej normalizacji — pokryte
testem jednostkowym i `test_cut_feature.py`).

## 8. Pomiar czasu ładowania i potwierdzenie bramki HUD
Sonda w prawdziwym oknie (`tools/hud_load_probe.py`; izolowana konfiguracja; GX010418+FIT, 4K, mpv):

| Etap (nowy pipeline) | czas od otwarcia |
|----------------------|------------------|
| koniec odczytu telemetrii (FIT zsynchronizowany) | ≈0,5 s |
| dane HUD gotowe / start przygotowania HUD (dawny „ready") | ≈1,25 s |
| HUD gotowy (ostatni etap, `t_hud_inactive`) | 4,43–4,45 s |
| pokazanie zakładki Projekt (`t_switch`) | 4,56 s (2 uruchomienia: 4,556 / 4,554) |
| przygotowanie HUD (hud_data→gotowe) | ≈3,2 s |
| klatka z HUD | złożona w ramach etapu `hud_frame` (osobno nie mierzono) |
| GPMF bez FIT (GX010370) | 3,78 s |
| 3 klipy | 6,85 s |
| liczba aktywnych migawek „Przygotowywanie" po pokazaniu podglądu | **0** |
| ponowne inicjalizacje HUD po otwarciu (Projekt↔Rendering ×3, ten sam provider) | **0** (`provider_same=True`) |

**Przed zmianą:** w tym samym środowisku zakładka Projekt otwierała się po 1,6 s z aktywną nakładką
(`preparing=True` — drugi etap oczekiwania). W kopii bazowej (`git archive HEAD` w katalogu tymczasowym)
nakładka **nie zniknęła w 100 s** (bez mpv; środowisko niewiarygodne), więc **całkowity czas „przed"
nie został zmierzony** (NOT PROVEN). Praca etapów HUD jest ta sama (czasy etapów identyczne), zmieniło się
tylko *kiedy* pojawia się podgląd; wzrostu czasu całkowitego nie stwierdzono, ale nie jest to pomiar A/B.

Potwierdzenie bramki: test rzeczywistego okna `tests/test_hud_loading_real_gate.py` (PASS) wymusza:
Projekt pokazany ≥ moment zakończenia przygotowania, `preparing=False` w chwili pokazania, brak aktywnych
migawek po pokazaniu, postęp < 100 % przed `ready`, rozmiar klatki = rozmiar podglądu po przełączeniu.
Szybkie ponowne otwarcie (inny projekt po 0,4 s i 2 s): jedno `ready`, jedno przełączenie na Projekt, ścieżka
końcowa = drugi projekt. Zimny cache: nie sprawdzono z fizycznie pustym cache (izolowano tylko APPDATA) — NOT TESTED.
Mapa/kompas: w użytym układzie nie było wskaźnika kompasu → test usuwania/dodawania kompasu NOT TESTED.
Wskaźnik postępu pozostaje monotoniczny w UI (zakładka Wczytywanie trzyma maksimum); istniejące emisje
75 po 78 w `bg_load` nie zmieniono (kolejność sygnałów, nie wartość widoczna).

## 9. pytest
Wybrany zestaw (cięcia, kolejka, HUD, podgląd, generic, preflight; 25 plików): **255 passed, 13 failed, 2 skipped**.
13 niepowodzeń jest **identycznych na czystym HEAD** (uruchomione na kopii bazowej): 8× `test_export_gpmf_and_qp_summary`
(katalog eksportu / popup QP), 3× `test_export_lifecycle_p1_fixes` (HUDNotReady AMD w teście), 1×
`test_lean_ready_completion::test_frame_timeout…` (przestarzały stub bez `_project_map_enabled`),
1× `test_intel_queue_native_fallback_hwdownload::…root_cause…`. Nowe regresje: 0.
Nowe testy: `test_export_ranges.py` (17), `test_hud_load_gate.py` (7), `test_hud_loading_real_gate.py` (1, okno rzeczywiste), przebudowany
`test_amd_queue_trim_snapshot.py`. Poprawiony `test_fit_gpx_remove_button` nie wymagał zmiany (kontroler bez widżetu = natychmiast `ready`).
Pełny zestaw `tests/` **nie został** przebiegnięty (zbyt długi; przerwany po ~1 %). Kolekcja zawiera
2 błędy nie związane z zadaniem (`test_auto_telemetry_source_order` — brak `TelemetryOrchestrator`,
`test_socket_ssl_safety` — brak modułu `cryptography`).

## 10. Izolacja backendów
Kod NVIDIA/AMD/Intel DLL oraz GPMF nie był modyfikowany. Zmiany wspólne: `command_builder` (tylko gałąź `has_cuts`,
tylko ścieżki FFmpeg), `streaming` (gałąź Intel `elif cut_regions`, timeout slotu SHM zależny od najdłuższego wycięcia
— bez wycięć = 30 s jak dotąd), `render_mixin` (preflight tylko przy niepustych wycięciach). Ścieżka AMD z wycięciami
działała przed zmianą i została ponownie zweryfikowana rzeczywistym eksportem.

## 11. NOT TESTED / NOT PROVEN / BLOCKED
* NOT TESTED: NVIDIA NVENC/CUDA, NVIDIA P400, Intel Native, Intel QSV (FFmpeg) z wycięciami — brak sprzętu.
* NOT TESTED: faktyczny restart aplikacji z odtworzeniem kolejki (tylko round-trip JSON); ponowienie zadania.
* NOT TESTED: eksport z kolejki dla CPU/Generic/wieloplikowy; eksport CPU/FFmpeg dla projektu wieloklipowego.
* NOT TESTED: pixel-parity / klatkowa zgodność HUD (zmiany nie dotykają renderera; nie porównywano powierzchni).
* NOT TESTED: pomiar GPU/ciągłości obrazu poza korelacją jasności; sample-accurate sync audio.
* NOT PROVEN: czas całkowity ładowania „przed" (kopia bazowa niewiarygodna).
* NOT TESTED: zimne ładowanie z pustym cache, anulowanie ładowania w środku etapu mapy, usuwanie/dodawanie wskaźników w GUI.
* BRAK (zaprojektowane ograniczenie): sprzętowe pomijanie klatek w Generic D3D11 / Intel Native (wymaga ABI w DLL).
* Pozostaje otwarte: dekodowanie pominiętych fragmentów w ścieżkach FFmpeg-filter (wydajność), re-enkodowanie audio w tych ścieżkach.
* Segfault procesu sondy po `os._exit` na końcu (po zapisaniu wyników) — artefakt harnessu, nie eksportu.

## 12. Werdykt
**PARTIAL.** PASS: wspólny model, kolejka dla wszystkich backendów, eksport AMD (bezpośredni, z kolejki, 3 klipy z
przecięciem granic), naprawa CPU/Generic→CPU, bramka HUD w prawdziwym oknie, oba nieudane testy wyjaśnione i naprawione.
Niepełne: sprzętowe wycinanie Generic/Intel Native (nieistnieje), brak testów na NVIDIA/Intel, brak pomiaru „przed",
audio na ścieżkach FFmpeg re-enkodowane.
