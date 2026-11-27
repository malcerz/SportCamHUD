# P10.36 — wyczyszczenie cache map, ostatnie poprawki testów i przygotowanie do main

Data: 2026-11-23, stanowisko GMCTECR7 (AMD Ryzen 7 7730U, AMD Radeon (TM) Graphics), Windows 11 Pro 10.0.26300, Python 3.14.7, pytest 9.1.1.

**STATUS KOŃCOWY: PASS** — wszystkie trwałe cache kafelków map zostały wyczyszczone (bez przywracania 98 kafelków z kopii z 3 listopada), ponowne pobieranie i trwałość po restarcie zweryfikowane dla OSM/CARTO/Esri, 9 zastanych błędów w `tests/test_amd_direct_mp4_mux.py` usuniętych, wyścig gotowości HUD w `_hud_prep_on_frame` naprawiony i test `test_project_tab_opens_only_after_hud_ready` ustabilizowany (5/5 izolacja + pełny pakiet), 0 FAIL / 0 ERROR / 0 nowych katalogów TEMP, rzeczywisty eksport 120 klatek AMD Generic PASS, commit fast-forward wypchnięty do `feature/unified-generic-p10-30`.

## 1. Stan wejściowy i ochrona Git

- Lokalne `C:\_DEV\SportCamHUD-generic`: gałąź `main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4` z zastanymi zmianami użytkownika. Nie wykonano `reset`, `clean`, `restore`, `stash`, `checkout`, `merge` ani zmian na `main`.
- Baza integracyjna: `origin/feature/unified-generic-p10-30` @ `9a3d75e429317f0da4cfe16805403029888192a0`.
- Izolowane źródła: `scratch\p1036_src` (5774 pliki z `git archive 9a3d75e`), z junction `runtime` i hardlinkiem `libmpv-2.dll`.
- Przed pracami brak procesów `SportCamHUD`, `ffmpeg`, `ffprobe`, `mpv`; aktywne wyłącznie dwa zastane `python -m http.server 8085` użytkownika (nienaruszone).

## 2. Czyszczenie cache map (decyzja użytkownika: pełne czyszczenie, bez przywracania backupu z 3 listopada)

### Zidentyfikowane lokalizacje i schemat

1. `C:\Users\Malcerz\.telem_map_tiles\tilecache.sqlite` (`PRAGMA integrity_check` = `ok`, rozmiar przed: `1 089 462 272` B):
   - Tabela `tiles`: **1 759** kafelków (`light_all`: 732, w tym 98 syntetycznych; `satellite`: 1 027).
   - Tabela `tiles_legacy`: **46 042** kafelków (`OpenStreetMap`: 49, `light_all`: 7 595, `light_nolabels`: 206, `osm`: 257, `satellite`: 37 935).
2. `C:\Users\Malcerz\.telem_map_tiles\light_all\...` (historyczne pliki PNG z `src/map_renderer.py`):
   - **77** plików `.png`, łącznie `631 380` B.
3. `C:\Users\Malcerz\.telem_map_tiles_test\tilecache.sqlite` (`PRAGMA integrity_check` = `ok`, rozmiar przed: `12 288` B):
   - Tabela `tiles`: **1** kafelek (`light_all`, 1/2/3).
4. Plik kopii zapasowej `C:\Users\Malcerz\.telem_map_tiles\tilecache.sqlite.pre-context-c4f62723fbbe4915a35d1daa9bd7c153.bak` (`1 089 462 272` B) pozostawiono nietknięty — **nie przywrócono** z niego 98 kafelków ani starej bazy.

### Czyszczenie i odzyskane miejsce

- W `tilecache.sqlite` wykonano transakcyjne `BEGIN IMMEDIATE; DELETE FROM tiles_legacy; DELETE FROM tiles; COMMIT; VACUUM; PRAGMA wal_checkpoint(TRUNCATE);` oraz weryfikację `PRAGMA integrity_check` (`ok`).
- W `.telem_map_tiles_test\tilecache.sqlite` wykonano transakcyjne `DELETE FROM tiles; COMMIT; VACUUM;` oraz `PRAGMA integrity_check` (`ok`).
- W `C:\Users\Malcerz\.telem_map_tiles\light_all` usunięto imiennie 77 plików `.png` i puste podkatalogi bez wildcardów.

| Lokalizacja | Kafelki przed | Kafelki po | Rozmiar przed [B] | Rozmiar po [B] | Odzyskane [B] | Integrity |
|---|---:|---:|---:|---:|---:|---|
| `.telem_map_tiles\tilecache.sqlite` (`tiles` + `tiles_legacy`) | 47 801 (1 759 + 46 042) | 0 (0 + 0) | 1 089 462 272 | 36 864 | 1 089 425 408 | `ok` |
| `.telem_map_tiles\light_all\*.png` | 77 plików | 0 | 631 380 | 0 | 631 380 | n/d |
| `.telem_map_tiles_test\tilecache.sqlite` (`tiles`) | 1 | 0 | 12 288 | 12 288 | 0 | `ok` |
| **Łącznie** | **47 879** | **0** | **1 090 105 940** | **49 152** | **1 090 056 788 (~1,09 GB / ~1039,5 MiB)** | `ok` |

Zachowano bez zmian: `AppData\Roaming\SportCamHUD\app_preferences.json`, `export_queue.json`, `AppData\Local\SportCamHUD\cache\media\*` (cache telemetrii/GPMF), `remote_telemetry\*` (FIT/JSON), `session\*` oraz klucz API Esri w Credential Store.

### Weryfikacja ponownego pobierania, renderowania i trwałości po restarcie

Test w dwóch oddzielnych procesach Pythona (`z=15, x=18078, y=10468`, okolice 54,340 N 18,615 E):
1. **Proces 1 (`download_tile_shared` + `MovingMapRenderer.render(download_missing=False)`)**:
   - **OSM (`osm`)**: PASS — pobrano `256×256` RGBA (`35 020` B, `uniform=False`), mapa wyrenderowana poprawnie.
   - **CARTO (`light_all`)**: PASS — mimo braku zapisanego klucza w Credential Store publiczny endpoint `basemaps.cartocdn.com` zwrócił ważny kafelek `256×256` (`2 049` B, `uniform=False`), mapa wyrenderowana poprawnie.
   - **Esri (`satellite`)**: PASS — klucz API skonfigurowany (`len=281`), `esri_client._validate` OK, pobrano `256×256` (`21 176` B, `uniform=False`), mapa wyrenderowana poprawnie.
2. **Proces 2 (nowy proces, `set_map_network_allowed(False)`, wyczyszczony RAM LRU)**:
   - **OSM**: `has=True`, `256×256`, render offline 257 unikalnych kolorów — **PASS**.
   - **CARTO (`light_all`)**: `has=True`, `256×256`, render offline 20 unikalnych kolorów — **PASS**.
   - **Esri (`satellite`)**: `has=True`, `256×256`, render offline 23 689 unikalnych kolorów — **PASS**.
3. Dodatkowo podczas rzeczywistego eksportu `GX020079` (p. 6) SportCamHUD pobrał pozostałe 81 kafelków satelitarnych Esri trasy do `tilecache.sqlite` (końcowy stan po wszystkich pracach: `84` rekordy = `1 osm`, `1 light_all`, `82 satellite`; rozmiar `1 687 552` B; `PRAGMA integrity_check` = `ok`; `0` kafelków syntetycznych).

## 3. AMD Direct MP4 — 9 błędów w `tests/test_amd_direct_mp4_mux.py`

### Przyczyna każdego błędu

1. **Wszystkie 9 błędów** w stanie zastanym rzucało `HUDNotReady("NOT READY: AMD wymaga przygotowanego modelu HUD")` (`src/ffmpeg/amd_native_exporter.py:2225`), ponieważ testy nie przekazywały `prepared_hud_provider` (tak jak wcześniej w `test_amd_live_mux_audio_finalization.py`).
2. **Warstwa 2 (unikalne pliki `.part`)**: po dostarczeniu modelu produkcja używa `new_attempt_path(output_file_str, ".part")` (`src/ffmpeg/attempt_output.py`), tworząc `<nazwa>.direct-<czas>-<id>.part`. Wcześniej:
   - `fake_popen` zapisywał na sztywno `<out>.part` zamiast ścieżki `cmd[-1]` przekazanej do `ffmpeg`;
   - `test_direct_mp4_mux_lifecycle_single_file[False|True]`, `test_direct_mp4_mux_failure_propagation` oraz `test_direct_mp4_mux_user_cancellation` sprawdzały stare `<out>.part` zamiast ścieżki z `cmd[-1]`;
   - `test_preexisting_partial_is_preserved_before_native_create` oczekiwał usuniętego błędu `PARTIAL_OUTPUT_EXISTS` zamiast aktualnego kontraktu `attempt_output.py` (stary `.part` pozostaje nietknięty, a nowa próba pisze do własnego unikalnego `.direct-*.part`).
3. **Warstwa 3 (zakres klatek / FPS / teardown)**:
   - `test_direct_mp4_mux_with_range_start_offset` ma `duration_s=60.0` przy `29.97` fps (wymaga `>= 1798` klatek -> model `1800` klatek);
   - 3 testy wieloklipowe/fallback przekazują `target_fps=30` (wymagają modelu `30.0` fps);
   - wywołanie in-process zostawia referencje mmap w `WORKER_CACHE`, zwalniane w teardown przez `_release_in_process_export_state()`.

### Rozwiązanie (tylko test, bez osłabiania eksportera)

- Rzeczywiste modele z `prepared_hud_model` (`29.97` fps / `1800` kl. oraz `30.0` fps / `90` kl.) z teardown `WORKER_CACHE` i gwarantowanym cleanupem TEMP.
- `_mux_output(cmd)` i asercje na rzeczywistej ścieżce `.part` z komendy `ffmpeg`.
- Zachowane wszystkie asercje LIVE MUX (`\\.\pipe\telem_amf_`, brak `.h265`, brak `concat`, `inline_gpmf_plan`, `-ss` / `plan_aac_feed`, `-c copy`, `-thread_queue_size`).
- Zaktualizowano `test_preexisting_partial_is_preserved_before_native_create` do kontraktu `attempt_output.py` oraz dodano `test_direct_mp4_mux_refuses_export_without_prepared_hud_model` (brak modelu oraz niezgodny `fps` -> `HUDNotReady`, bez wywołania DLL i muxera).

Wynik: **15 passed, 0 failed** (`tests/test_amd_direct_mp4_mux.py`) + **17 passed** (`tests/test_amd_live_mux_audio_finalization.py`) = **32 passed in 7.05s**.

## 4. Diagnoza i naprawa niestabilności HUD readiness

### Przyczyna wyścigu (`DONE` + `t_hud_inactive=null`)

1. W `src/gui/qt/_mixins/project_mixin.py:3742` `bg_load()` wywołuje `prep.start("hud_frame")` przed uruchomieniem przygotowania mapy (`_trigger_map_background_prefetch` + `_hud_prep_watch_map` -> `prep.start("map")`).
2. Gdy pod obciążeniem lub przy zimnym cache etap `map` (albo `hud_data`/`hud_resources`) trwał dłużej niż pierwsze złożenie klatki podglądu, wywołanie `_hud_prep_on_frame()` (`project_mixin.py:2616`):
   - sprawdzało jedynie `hud_frame` i `compass`, **ignorując** aktywny/oczekujący etap `map` (oraz `hud_data`/`hud_resources`);
   - kończyło `prep.finish("hud_frame")` mimo niezakończonego etapu `map` (`active=True`), a następnie wywoływało `self._hud_prep_close()` (emitując snapshot z `cancelled=True`) oraz `self._hud_load_finalize(generation)` (otwierając zakładkę `Projekt` bez emisji `active=False, cancelled=False`).
3. W rezultacie `tools/hud_load_probe.py` widział `t_switch` (`Projekt`), ale `t_hud_inactive` nigdy nie było ustawiane (bo filtruje `not state.get("cancelled")`), czekając bezskutecznie do `PROBE_DEADLINE=25`.
4. Dodatkowo `tools/hud_load_probe.py` nie izolował `map_tile_cache_dir`, przez co po wyczyszczeniu cache użytkownika test `test_project_tab_opens_only_after_hud_ready` zależał od pobierania 74 kafelków Esri przez internet i zanieczyszczałby trwały cache użytkownika.

### Zmiany

- `src/gui/qt/_mixins/project_mixin.py`:
  - w `_hud_prep_on_frame()`: wstrzymuje finalizację również gdy dowolny z etapów `("telemetry", "fit_sync", "compass", "hud_data", "hud_resources", "map")` jest jeszcze w stanie `"pending"` lub `"active"`; po zakończeniu ostatniego etapu nie wywołuje już `prep.close()` (`cancelled=True`), lecz czyści `self._hud_prep = None` po naturalnym przejściu do `active=False, cancelled=False`;
  - w `_hud_prep_watch_map()`: jeśli `ProjectMapPreparation` już zakończył się błędem dla bieżącej sygnatury przed wywołaniem watchera, od razu zamyka etap `"map"` z tym błędem.
- `tools/hud_load_probe.py`: zawsze izoluje `map_tile_cache_dir` do `_probe_appdata / "map_tiles"` (zimny, prywatny cache) oraz obsługuje `PROBE_LOCAL_MAP_TILES=1` (deterministyczny stub HTTP dla kafelków/stylów map w pamięci, zero zewnętrznych połączeń sieciowych).
- `tests/test_hud_loading_real_gate.py`: uruchamia `hud_load_probe.py` z `PROBE_LOCAL_MAP_TILES=1` i zimnym izolowanym cache (timeouty bez zmian: `PROBE_DEADLINE=25`, limit `45` s; bez SKIP/XFAIL; bez dodatkowego ekranu).
- `tests/test_hud_load_gate.py`: nowy test regresyjny `test_hud_prep_on_frame_waits_for_map_and_emits_clean_inactive`.

### Wyniki wielokrotnych przebiegów HUD readiness (zimny cache)

| Przebieg | Wynik | `EXIT` | TEMP nowe | Cache użytkownika |
|---|---|---:|---:|---|
| Izolacja — próba 1 | 2 passed (13.77 s, probe 11.71 s) | 0 | 0 | bez zmian (3 wiersze) |
| Izolacja — próba 2 | 2 passed (14.05 s, probe 12.02 s) | 0 | 0 | bez zmian (3 wiersze) |
| Izolacja — próba 3 | 2 passed (13.80 s, probe 11.78 s) | 0 | 0 | bez zmian (3 wiersze) |
| Izolacja — próba 4 | 2 passed (13.91 s, probe 11.83 s) | 0 | 0 | bez zmian (3 wiersze) |
| Izolacja — próba 5 | 2 passed (14.57 s, probe 12.50 s) | 0 | 0 | bez zmian (3 wiersze) |
| W pełnym zestawie (`suite29`) | PASS | 0 | 0 | bez zmian (3 wiersze) |

## 5. Regresja pytest (kanoniczny harness `scratch\p1036_runpytest.ps1`)

| Zestaw | Pliki / zakres | Wynik | `EXIT` | TEMP nowe |
|---|---|---|---:|---:|
| `amd_mux` | `test_amd_direct_mp4_mux.py` (15) + `test_amd_live_mux_audio_finalization.py` (17) | **32 passed**, 0 failed | 0 | 0 |
| `regr_r1r2` | R1 (11), R2 (12), TEMP lifecycle (10), ABI v2 (12), kolejka streaming (33), LIVE MUX (10), NVIDIA cut plan (29), map cache merge (10), preview map miss (13 + 3 skip) | **140 passed, 3 skipped**, 0 failed | 0 | 0 |
| `suite29` (pełny zestaw P10.34 + Direct MP4 + HUD gate) | 29 plików (w tym R1/R2 pośrednio: kolejka, wycięcia, map cache, ABI v2, LIVE MUX, AMD Direct MP4, HUD gate) | **343 passed, 15 skipped**, 0 failed, 0 error | 0 | 0 |
| `auto_rects` | `test_p10_8_auto_rects_policy.py` (przepięty na `p1036_src`) | **18 passed**, 0 failed | 0 | 0 |

Skipy (15 w `suite29`, udokumentowane, bez maskowania błędów): 4× `test_generic_qsv_initialization` (brak GPU Intel), 8× `test_mp4_audio_feed` (testy na prywatnych plikach GoPro), 3× `test_preview_map_cache_miss` (porównanie pikseli wymaga checkoutu Git).
W logach `suite29`: **0** × `WinError 32`, **0** × `0xC0000005` / `3221225477`, **0** × `cleanup error`.
Cache użytkownika podczas wszystkich przebiegów pytest: niezmieniony (wiersze = 3, brak zapisu syntetycznych kafelków).

## 6. Rzeczywisty eksport AMD Generic (120 klatek, kanoniczny harness)

Ze względu na zmianę w kodzie produkcyjnym (`src/gui/qt/_mixins/project_mixin.py`) wykonano jeden rzeczywisty eksport na `GX020079.MP4` + `GX020079.fit` (`tools/cut_export_probe.py queue generic`, `TELEM_MAX_FRAMES=120`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `--userdata scratch\p1036_userdata`).

- **Wyjście**: `scratch\p1036_out\canon120.mp4` (`24 216 140` B), `EXIT=0 (0x00000000)`, czas całkowity kolejki `9.71 s`.
- **Routing**: `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `actual_adapter=AMD Radeon (TM) Graphics`, `fallback_reason=none` (brak CPU fallback).
- **Wideo (`ffprobe`)**: `hevc` (`Main 10`), `3840×2160`, `yuv420p10le`, `color_transfer=arib-std-b67` (HLG), `color_primaries=bt2020`, `color_space=bt2020nc`, `color_range=pc`, `displaymatrix rotation=-180`, `r_frame_rate=30000/1001`, `bit_rate=48 121 918` bps (VBR 40000/50000 kbps), `nb_read_frames=120`.
- **Audio (`ffprobe`)**: `aac` LC, `nb_read_frames=187`, `audio_dur=3.989 s` / `video_dur=4.004 s` (AAC LIVE MUX `-c:a copy`, bez plików pośrednich).
- **Pełny dekod (`ffmpeg -xerror -map 0 -f null -`)**: `DECODE_EXIT=0`.
- **AUTO RECTS**: `hud_upload_mode=RECTS`, `hud_rects=16`, `hud_rect_area_pct=53.176%`, `validated=True`.
- **GPU preview**: `generic_d3d11_post_composite_tap` 960×540, `offered=8, captured=8, ready=8, errors=0`.
- **Wydajność**: `pipeline_fps=28.39`, `render_fps=16.97`, `user_effective_fps=12.36`; ADLX GPU `avg 30.54 W / 0.056 Wh`, Core Temp CPU `avg 29.66 W / 0.080 Wh`.
- **Mapa podczas eksportu**: trasa FIT (1586 pkt) wyzwoliła pobranie 81 unikalnych kafelków Esri (`preview` + `export:amd`); po przejściowym `readiness_resync` wszystkie 81 kafelków zostały pobrane i zapisane w `tilecache.sqlite` (`READY downloaded=57`, `required=81`, w sumie 82 kafelki Esri na dysku).

## 7. Stan TEMP i procesów po zakończeniu

- `%TEMP%`: przed pracami `1 232` katalogi (`SportCamHUD_prepared_*`: 1038, `SportCamHUD_harness_`: 44, `cutprobe_appdata_`: 72, `probe_appdata_`: 14, `gpu_hud_probe`: 24, `hudmem_`: 1, `tmp*`: 39) -> po wszystkich testach i eksporcie `1 232` katalogi (**0 nowych, 0 usuniętych**).
- Procesy potomne: brak aktywnych procesów `python`/`ffmpeg`/`ffprobe`/`mpv` projektu (pozostały wyłącznie dwa zastane `http.server 8085` użytkownika).

## 8. Zmienione pliki i GitHub

| Plik | Zmiana |
|---|---|
| `src/gui/qt/_mixins/project_mixin.py` | wstrzymanie finalizacji w `_hud_prep_on_frame` do zakończenia `map`/`hud_data`/`hud_resources`/`compass`/`telemetry`/`fit_sync`; brak `cancelled=True` po normalnym ukończeniu; obsługa wczesnego błędu mapy w `_hud_prep_watch_map` |
| `tests/test_amd_direct_mp4_mux.py` | rzeczywiste modele HUD (29.97 i 30 fps), obsługa unikalnych `.part` z `cmd[-1]`, teardown `WORKER_CACHE`, ochrona `HUDNotReady`, aktualizacja testu zachowania wcześniejszego `.part` do kontraktu `attempt_output.py` |
| `tests/test_hud_load_gate.py` | test regresyjny `test_hud_prep_on_frame_waits_for_map_and_emits_clean_inactive` |
| `tests/test_hud_loading_real_gate.py` | przekazanie `PROBE_LOCAL_MAP_TILES=1` |
| `tools/hud_load_probe.py` | izolacja `map_tile_cache_dir` do prywatnego `_probe_appdata/map_tiles` i opcjonalny deterministyczny stub HTTP dla kafelków/stylów map (`PROBE_LOCAL_MAP_TILES=1`) |

- Nowy commit na `feature/unified-generic-p10-30` (rodzic `9a3d75e`): **`b6e4b81313467c5d531a69bd3a1d963d870077ef`**.
- Push fast-forward: `9a3d75e..b6e4b81 -> origin/feature/unified-generic-p10-30` (bez `--force`), potwierdzony przez `git ls-remote`.
- `origin/main` i lokalny `main` niezmienione (bez merge w tym zadaniu).

## 9. Ocena gotowości do `main`

- **Wspólny Generic na AMD**: **GOTOWY do kontrolowanego scalenia fast-forward** do `main` (po stronie gałęzi integracyjnej: 0 FAIL, 0 ERROR w 343 testach pakietu + 18 AUTO RECTS + 140 R1/R2 + 5/5 powtórzeń bramy gotowości HUD na zimnym cache, rzeczywisty eksport 120 kl. AMD Generic PASS, 0 wycieków TEMP, czysty i działający cache map OSM/CARTO/Esri).
- **Uwaga operacyjna przed scaleniem lokalnym**: w lokalnym katalogu `C:\_DEV\SportCamHUD-generic` na gałęzi `main` (`04f1c77`) znajdują się zastane niezacommitowane zmiany użytkownika — scalenie do `main` należy przeprowadzić z poszanowaniem lub zabezpieczeniem tych zmian lokalnych.
- **Nieprzetestowane na tym stanowisku (`NOT TESTED`)**: sprzętowy eksport NVIDIA (NVENC), Intel (QSV) i pełny eksport CPU (brak sprzętu NVIDIA/Intel na GMCTECR7).

## Podsumowanie

- **TASK**: P10.36 — czyszczenie cache map, naprawa 9 błędów AMD Direct MP4, stabilizacja HUD readiness, weryfikacja gotowości do `main`
- **STATUS**: **PASS**
- **CHANGED**: 5 plików (`src/gui/qt/_mixins/project_mixin.py`, `tests/test_amd_direct_mp4_mux.py`, `tests/test_hud_load_gate.py`, `tests/test_hud_loading_real_gate.py`, `tools/hud_load_probe.py`), commit `b6e4b81`
- **TESTED**: czyszczenie SQLite/PNG (~1,09 GB odzyskane, `integrity_check=ok`), re-download + persist po restarcie (OSM/CARTO/Esri), `amd_mux` 32/32, `regr_r1r2` 140/140 (+3 skip), `hud_loading_real_gate` 5×2/2, `suite29` 343/343 (+15 skip), `AUTO RECTS` 18/18, eksport 120 kl. AMD Generic (`Main10 HLG`, `amf_native`, `RECTS`, `AAC LIVE MUX`, `DECODE_EXIT=0`), `TEMP` +0
- **NOT TESTED**: NVIDIA NVENC, Intel QSV, pełny eksport CPU
- **PERFORMANCE**: `canon120` AMD Generic 120 kl. — `pipeline_fps=28.39`, `render_fps=16.97`, `user_effective_fps=12.36`
- **RISKS**: lokalny `main` ma niezacommitowane zmiany użytkownika; przed mergem do lokalnego `main` wymagają zabezpieczenia
- **REPORT**: `C:\_DEV\SportCamHUD-generic\Raporty\RAPORT_GENERIC_P10_36_MAP_CACHE_AND_FINAL_TESTS.md`
- **NTFY**: `C:\_DEV\SportCamHUD-generic\Raporty\P10_36_NTFY_CONFIRMATION.txt`
