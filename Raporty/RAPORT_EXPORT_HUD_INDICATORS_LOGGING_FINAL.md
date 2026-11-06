# RAPORT — Diagnostyka [HUD INDICATORS] / [HUD SUMMARY]: dokończenie i walidacja

Data: 2026-11-06 · Maszyna: Ryzen 5950X + RTX 5070 Ti (jedyny GPU; brak Intel i AMD)

Poprzedni etap: `Raporty/RAPORT_EXPORT_HUD_INDICATORS_LOGGING.md` (PARTIAL, z równoległej sesji). Ten raport jest jego kontynuacją i weryfikacją.

**Wynik: PARTIAL.** Przyczyna to brak sprzętu dla dwóch backendów:

- **Runtime PASS:** NVIDIA Native (kolejka: pusty HUD, pełny HUD, bez FIT), Generic D3D11, Generic → CPU x265, CPU x265.
- **Runtime NOT TESTED:** Intel Native i AMD Native. Ich ścieżki logowania sprawdzono wyłącznie testami z mockami (Intel) i testem statycznym (AMD).

## 1. Potwierdzony stan kodu i Git

- **Git działa.** Gałąź `main`, HEAD `7d12d4e` (wdrożenie Q mapy), wcześniej `9652d51`, `21e1297`, `3c227b8`, `92290dc`, `08af30a`.
  - Historia jest odtworzona lokalnie (opis w `RAPORT_NVIDIA_COMPASS_SEGBAR_PRODUCTION_DEPLOYMENT.md`), nie oryginalna.
  - Nie wykonywano `git init`, `reset` ani `push`, nie naprawiano worktree.
  - Teza poprzedniego raportu o uszkodzonym `.git` jest nieaktualna.
- **Implementacja istnieje.** `src/export_hud_report.py`, `tests/test_export_hud_report.py` i wywołania w `nvidia_native_exporter.py`, `streaming.py`, `render_mixin.py` mają daty 10:41–10:45 i są w commicie bazowym `08af30a`.
  - Później nie były zmieniane przez nikogo, więc nie nadpisuję nowszych zmian.
  - Jedyny plik równoległej sesji poza historią to jej raport (18:52, nieśledzony); dołączam go do commita bez zmian.
- **Optymalizacje bez zmian:** kompas, Segment Bar i Q mapy. Runtime NVIDIA DLL = `b7dedb9a…` przed i po etapie. Nie budowano żadnej DLL ani nie zmieniano kodu natywnego.

## 2. Znalezione problemy i poprawki (tylko diagnostyka i harness)

| # | problem (stan zastany) | dowód | poprawka |
|---|---|---|---|
| 1 | Włączony wskaźnik bez danych był liczony jako **Active** i **SUBMITTED** bez informacji o braku danych | eksport kolejki bez FIT (`base_nofit`): `Active: 17 / Submitted: 17`, w tym 8 × `fit_*` + `alt_text` + `speed_text` (source=fit) bez danych | `Active` = włączony **i** dostępny. Nowy licznik `Unavailable` i linia `Data:`. Teraz: `Active: 7 / Unavailable: 10 / Submitted: 17` |
| 2 | Dostępność brana z `layout["_indicator_availability"]`, którego kolejka nie przenosi (`project_mixin` usuwa go ze snapshotu); NVIDIA ignorowała flagę z `compute_indicator_availability` (używała tylko tekstu powodu); Generic/Intel/CPU/AMD nie sprawdzały dostępności wcale | kod i log `base_nofit` | Decyduje **model eksportu**: `prepared provider.cache.static.indicator_availability`, ten sam, którego używa render; dalej flagi GUI. `compute_indicator_availability` na danych eksportu tylko wyjaśnia. Przy rozbieżności log mówi to wprost: `export model: …; availability check on supplied data: …` |
| 3 | `Source:` pokazywało wartość skonfigurowaną jako źródło (np. `alt_text: fit` w eksporcie bez FIT) | log `base_nofit` | Osobno `Source configured`, `Source resolved` (`none` gdy niedostępne, `not resolved` gdy nieustalone) i `Data: available/unavailable/not checked (powód)`. `Source:` pokazuje źródło rozpoznane lub `none (unavailable, configured=…)` |
| 4 | **AMD w trybie child nie zapisywał `[HUD SUMMARY]`** (`return stats` przed `log_hud_summary`) | `render_mixin.py` | Podsumowanie zapisywane również przed `return stats` (dokładnie jedno na eksport) |
| 5 | `--log` w `tools/nvidia_short_real_export.py` był nieskuteczny (GUI zeruje `_export_log_path` i zawsze pisze `film.log` obok MP4) | `render_mixin.py:1059–1074` | `--log` kopiuje log GUI po eksporcie; `export_stats.json` zawiera `export_log` (prawdziwa ścieżka) i `export_log_copy`. Konwencja GUI bez zmian |
| 6 | `tools/nvidia_short_real_export.py` nie izolował danych użytkownika. **O 18:51:11 nadpisał prawdziwy `%LOCALAPPDATA%\SportCamHUD\session\active_layout.json`** (scenariusz L3b: 5 wskaźników, `temp_text source=gpx`, P3/40M) | mtime i zawartość pliku | Harness wywołuje `isolate_user_dirs(OUT/userdata)`. Plik użytkownika przywrócony z kopii (`47ab34ed`), nadpisana wersja zachowana w `scratch/map_opt/user_backup/` |

Definicje liczników są wspólne dla wszystkich backendów i opisane w docstringu `export_hud_report.py`:

- **Configured:** wszystkie wpisy layoutu.
- **Enabled:** włączone (w nawiasie liczba wyłączonych).
- **Active:** włączone i z dostępnym źródłem danych.
- **Unavailable:** włączone, bez danych.
- **Submitted:** przekazane do renderera; raportuje to tylko NVIDIA.
- **Skipped:** nieprzekazane. Dla backendów bez raportu przekazania: wyłączone lub niedostępne.
- **Rendered:** nie jest raportowany przez żaden backend (brak potwierdzenia rysowania per wskaźnik). Status `RENDERED` nigdy nie jest emitowany.

Niezmienniki, sprawdzane testami i w każdym logu runtime:

- Configured = Enabled + disabled.
- Enabled = Active + Unavailable.
- Submitted + Skipped = Configured (NVIDIA).

## 3. Wyniki eksportu z kolejki (NVIDIA Native D3D11)

Kanoniczny harness kolejki `tools/queue_restart_harness.py`: headless GUI, prawdziwe widżety, kolejka z dysku, izolowane APPDATA/LOCALAPPDATA. Ustawienia: GX010427, P1, 5M, podgląd włączony, 300 klatek. Każdy przebieg: `enqueue` exit 0, `run` exit 0, zadanie `done`.

| przebieg | sekcje / podsum. | Configured | Enabled | Active | Unavail. | Submitted | Skipped | HUD time (summary) | `hud_d2d_ms` (pipeline) | MP4 |
|---|---|---|---|---|---|---|---|---|---|---|
| pusty HUD (32 wyłączone) | 1 / 1 | 32 | 0 | 0 | 0 | 0 | 32 | 0,252 | 0,25 | Main10/HLG, 300 kl., −180, AAC |
| pełny HUD + FIT | 1 / 1 | 32 | 17 | 17 | 0 | 17 | 15 | 2,582 | 2,58 | jw. |
| pełny HUD bez FIT | 1 / 1 | 32 | 17 | **7** | **10** | 17 | 15 | 2,651 | 2,65 | jw. |
| pełny klip 4558 kl. + FIT (podczas wdrożenia Q) | 1 / 1 | 32 | — | 17 | — | 17 | 15 | 1,969 | 1,97 | 4558 kl., VBR, QP mean 44,08, podgląd 21/21 |

- **Liczniki:** we wszystkich przebiegach przeliczenie bloków per wskaźnik (Visible, Data, Status) zgadza się z nagłówkiem i podsumowaniem.
- **Nazwy wskaźników:** zgodne z kluczami layoutu.
- **`HUD rendering time`:** równy `hud_d2d_ms` z `[NVIDIA PIPELINE STATS]`; to istniejący pomiar, nie nowy.

## 4. Wyniki dla backendów

| backend | runtime | wynik runtime | testy automatyczne (ścieżka wywołania) |
|---|---|---|---|
| NVIDIA Native D3D11 | kolejka, 4 eksporty (pkt 3) | **PASS** | statyczny: jedno `log_hud_indicator_section` i jedno `log_hud_summary`, przekazywane `availability` + `model_availability` |
| Generic D3D11 | kolejka, `--encoder generic`, 60 kl. | **PASS**: `Backend: Generic D3D11 (NVIDIA GeForce RTX 5070 Ti)`, 1/1, Active 17, Skipped 15, `Submitted: not reported`, `HUD rendering time: not measured`; MP4 Main10/HLG 60 kl., −180, AAC | prawdziwy `stream_overlay_to_ffmpeg`, zmockowany tylko `plan_generic_export` |
| Generic → CPU x265 | kolejka, `--encoder generic` + `TELEM_GENERIC_FORCE_CPU=1`, 60 kl. | **PASS**: `Backend: Generic requested -> CPU x265 fallback` (log `[GENERIC] … gpu_or_cpu=CPU fallback_reason=…`), 1/1; MP4 Main10/HLG 60 kl., AAC | jw. (`GenericFallback`) |
| CPU x265 | kolejka, `--encoder cpu`, 60 kl. | **PASS**: `Backend: CPU x265`, 1/1; MP4 Main10/HLG 60 kl., AAC | prawdziwa ścieżka bez mocków sprzętu |
| Intel Native | brak sprzętu Intel (QSV niedostępne) | **NOT TESTED** | prawdziwa ścieżka, zmockowane `resolve_intel_force`, `intel_device_selection`, `validate_intel_codec`: `Intel (encoder=intel)`, jedna sekcja, dostępność policzona |
| AMD Native | brak sprzętu AMD | **NOT TESTED** | ścieżka streaming AMD nie dubluje sekcji (test). Ścieżka GUI AMD: test statyczny (sekcja raz; podsumowanie w gałęzi child i direct; dostępność z modelu eksportu) |

Testy: `tests/test_export_hud_report.py` (13, bez zmian) oraz nowy `tests/test_export_hud_report_backends.py` (14). **27 passed.**

## 5. Poprawność statusów i źródeł

### Eksport bez FIT

Wszystkie włączone wskaźniki bez danych mają `Data: unavailable` z powodem i `Source resolved: none`. Nie są liczone jako Active.

- 8 × `fit_*`: `no FIT dataset loaded`.
- `alt_text` i `speed_text`: `no source available (configured=fit)`, bo layout ma jawnie `source: fit`.

Wskaźniki dostępne mają rozpoznane źródło, np. `gpmf`, `imu`.

Dwa wskaźniki dostępne bez tokenu źródła w powodzie mają `Source resolved: not resolved`. To uczciwe: dostępność to potwierdza, ale nie wskazuje źródła.

- `time_display`: „project timeline available”.
- `compass`: „hybrid compass (prepared result or unavailable state)”.

### Zgłoszenie `fit_*` ignoruje `source`: POTWIERDZONE

**Reprodukcja** (test `test_fit_text_indicator_ignores_configured_source_reproduction`): `indicator_data_available("fit_solar_text", {"source": "gpx"}, fit_data={"solar": [...]})` zwraca `(True, "source=fit (field=solar)")`. Ta sama konfiguracja dla `temp_text` respektuje `gpx` i zwraca `False … configured=gpx`.

**Przyczyna:** w `src/indicators/availability.py` gałąź „5. Dynamic FIT Fields” (`key.startswith("fit_") and key.endswith("_text")`) wykonuje się przed gałęzią „6. Configured”, która jako jedyna czyta `cfg["source"]`.

**Zakres wpływu** (sprawdzony w kodzie, bez zmian):

- To samo założenie „prefiks `fit_` = dostawca FIT” mają `telemetry_resolver.resolve_indicator_source_metadata` (`provider = "FIT"`) i referencyjny CPU `frame_renderer.py` (`_resolve_cache_value(field, "fit", …)`). Dane `fit_*` zawsze pochodzą z FIT.
- GUI zawsze ustawia `source="fit"` dla `fit_*` (`indicator_mixin.py:241` i `:814`); wszystkie 23 wpisy `fit_*` w `def_layout.json` mają `source: fit`. Inną wartość można uzyskać tylko ręczną edycją JSON albo importem layoutu.
- **Skutek dla takiego layoutu:** skonfigurowane `gpx` jest cicho ignorowane. Przy braku FIT wskaźnik jest niedostępny, nawet jeśli GPX ma to pole; przy obecnym FIT pokazuje dane FIT.
- Algorytmu wyboru telemetrii nie zmieniano. Diagnostyka pokazuje teraz różnicę (`Source configured: gpx` / `Source resolved: fit`) i dodaje linię `Source note: configured source ignored: fit_*_text indicators always read the FIT field`.

## 6. Wyniki regresji

- **Renderery:** bez zmian. Zmienione pliki to diagnostyka (`export_hud_report.py` i trzy miejsca wywołań), harness oraz testy. Nie zmieniono kodu natywnego, shaderów, kompozycji ani wyboru telemetrii.
- **DLL:** nie przebudowywano. NVIDIA `b7dedb9a…`, manifest bez zmian.
- **Klatki HUD:** bez zmian. MD5 strumienia wideo eksportów kolejki przed i po zmianie (ta sama konfiguracja, NVENC):

  | przebieg | MD5 |
  |---|---|
  | pusty HUD | `3b11634f…` |
  | pełny HUD | `32550137…` |
  | bez FIT | `3dd87a28…` |

  We wszystkich trzech **bitstreamy identyczne**.
- **FPS** (300 kl., kolejka, n=1 na konfigurację):

  | konfiguracja | przed | po |
  |---|---|---|
  | pusty HUD | 455,6 | 471,9 |
  | pełny HUD | 303,2 | 325,0 |
  | bez FIT | 305,7 | 322,1 |

  Brak spadku; różnice mieszczą się w znanej zmienności systemu. Kod diagnostyki nie wykonuje się w pętli klatek.
- **Format wyjściowy:** HEVC Main10/HLG (`arib-std-b67`), VBR, AAC przez `[NVIDIA LIVE MUX] audio=copy` (bez wydzielania audio i remuksu), rotacja −180, podgląd (`preview_displayed=21/21`), QP i W/Wh w logu. Wszystkie MP4 sprawdzone ffprobe.
- **Pozostałe testy:** szerszy zestaw (`-k "hud_report or streaming or export_log or availability or nvidia_native or generic or isolation or queue"`) dał 261 passed, 8 failed, 1 błąd kolekcji. Wszystkie 8 porażek i błąd kolekcji występują identycznie na czystym HEAD (snapshot `git archive`), więc nie są regresją:
  - brak Intel QSV na tej maszynie;
  - brak katalogu eksportu w środowisku testu;
  - golden HUD NVIDIA zawodzi w tym środowisku, także na HEAD;
  - rozjazdy manifestu Intel/P400;
  - `test_auto_telemetry_source_order.py`: ImportError `TelemetryOrchestrator`.

## 7. Rzeczywisty narzut diagnostyki

Pomiar w procesie: `def_layout.json`, 32 wskaźniki, 200 iteracji.

- Budowa rekordów + sprawdzenie dostępności + formatowanie: **0,32 ms na eksport**.
- Z zapisem logu i stdout: **1,57 ms na eksport**.
- Wykonywane **raz na eksport**, przed i po pętli klatek. Przy eksporcie ~10 s to < 0,02 %; na klatkę: 0.

## 8. Ustawienia użytkownika

- Wszystkie testy i eksporty tego etapu działały na izolowanych APPDATA/LOCALAPPDATA (`tests/conftest.py`, harnessy, a teraz także `nvidia_short_real_export.py`).
- Stan końcowy: `active_layout.json 47ab34ed` (po przywróceniu, zob. pkt 2 #6), `app_preferences.json 0869a3c8`, `export_queue.json 38f7ee51`, `def_layout.json 75f40d26`.

## 9. Otwarte problemy

1. **Intel i AMD:** runtime NOT TESTED (brak sprzętu). Wymagany smoke na sprzęcie, zgodnie z AGENTS.md, dla zmiany w `render_mixin.py` (ścieżka AMD).
2. **`fit_*` ignoruje `source`** (pkt 5). Do decyzji, czy GUI i dostępność mają honorować inne źródło dla `fit_*`.
3. **Kolejka a GUI dla NVIDIA:** eksport z kolejki przekazuje do DLL deskryptory także wskaźników bez danych. Snapshot kolejki usuwa `_indicator_availability`, a `build_canonical_indicators` filtruje tylko po tej fladze. Eksport bezpośredni z GUI je pomija. Diagnostyka pokazuje to jako `SUBMITTED` + `Data: unavailable`. Zachowanie renderera nie było zmieniane.
4. **`Rendered`:** żaden backend nie potwierdza rysowania per wskaźnik.
5. **`HUD rendering time`:** mierzony tylko przez NVIDIA. Pozostałe backendy: `not measured`.
6. **Równoległa sesja** (PID 44364 i ta, która pisała poprzedni raport) uruchamiała nieizolowane harnessy. Naprawione w `nvidia_short_real_export.py`; inne skrypty w `tools/` nie były audytowane pod tym kątem.

## 10. Zmienione pliki

- `src/export_hud_report.py`:
  - liczniki `Enabled`/`Unavailable`;
  - `count_records`, `export_model_availability`, `check_availability`;
  - pola `Source configured`/`Source resolved`/`Source note`/`Data`;
  - dostępność z modelu eksportu.
- `src/ffmpeg/nvidia_native_exporter.py`: przekazanie `availability` i `model_availability`.
- `src/ffmpeg/streaming.py`: dostępność na danych eksportu (te same źródła co `render_preparation`) i z modelu eksportu.
- `src/gui/qt/_mixins/render_mixin.py`: dostępność dla AMD oraz `[HUD SUMMARY]` w ścieżce child.
- `tools/nvidia_short_real_export.py`: izolacja danych użytkownika i działające `--log` (kopia logu GUI).
- `tests/test_export_hud_report_backends.py` (nowy, 14 testów).
- `Raporty/RAPORT_EXPORT_HUD_INDICATORS_LOGGING.md`: raport poprzedniego etapu (równoległa sesja), dołączony bez zmian.

## 11. Podsumowanie

| etap | wynik |
|---|---|
| 1 Stan kodu i Git | PASS |
| 2 Kolejka NVIDIA (pusty, pełny, bez FIT) | PASS |
| 3 Backendy | Generic D3D11 PASS, Generic → CPU PASS, CPU x265 PASS, Intel NOT TESTED, AMD NOT TESTED (testy ścieżek: PASS) |
| 4 Semantyka statusów i źródeł | PASS (poprawione); `fit_*` source: błąd potwierdzony, udokumentowany, niezmieniony |
| 5 Harness `--log` i izolacja | PASS |
| 6 Regresja (renderer, DLL, klatki, FPS, format) | PASS |
| **Całość** | **PARTIAL** (brak sprzętu Intel i AMD) |
