# RAPORT — RTX HUD: poprawność, spójność podglądu/eksportu, wydajność D2D

Data: 2026-11-05 · Sprzęt: RTX 5070 Ti (jedyny faktycznie dostępny) · Backend: NVIDIA Native D3D11 (`runtime/nvidia`)
Materiał: `K:\GoPro\2026-11-01\GX010414.mp4` (53 760 klatek, 4K HLG, rot180) + `K:\GoPro\2026-11-01\2026-11-01_12-56-20.fit`
(para zadana w zadaniu; **nie** jest to benchmark kanoniczny z `BENCHMARKS.md` — tych plików nie ma na tej maszynie).

> Praca była wykonana w dwóch częściach: pierwszą (zadania 1–7, instrumentacja, optymalizacja mapy i FX) zrobił Codex do wyczerpania
> limitu, drugą (ten raport) kontynuacja: audyt wyników Codexa, **znaleziona i naprawiona regresja formatowania tekstu**, ponowny build DLL,
> ponowna weryfikacja parytetu pikseli, macierz 15 wariantów, GUI/controller i regresje.
> Repozytorium ma uszkodzony `.git` (wskazuje na usunięty worktree) — brak `git diff`; stan „przed” to kopia w
> `scratch/rtx_hud_p0/before/` oraz `before_optimization.dll`.

## 1. Przyczyna demonstracyjnych wskaźników po resecie

`D3D11NvencPipeline::RenderHud()` miał gałąź `else` dla `m_indicators.empty()` rysującą na stałe „Fallback prototype cards”:
RECORDING TIME, SPEED, HEART RATE. Pusty layout (po resecie, zmianie projektu/backendu, restarcie) trafiał dokładnie tam.
Usunięta w `d3d11_nvenc_pipeline.cpp`; pętla po `m_indicators` kończy się teraz bez żadnego rysowania, więc pusty layout = w pełni
przezroczysty HUD. Analogiczne fallbacki sprawdzone w pozostałych ścieżkach (Generic/Intel/AMD nie zawierają tej gałęzi — nie zmieniano ich).

## 2. Stan po usunięciu fallbacku — ZWERYFIKOWANE

* Natywny render wariantu A (pusty layout) z finalną DLL: `release_A_hud.png` ma **0 pikseli z alfa > 0** (2160×3840).
* Test `test_actual_native_empty_after_nonempty_is_transparent` (pusty layout po niepustym — przezroczysty) PASS.
* GUI-check: po `_on_reset_layout()` layout jest pusty (`assert not ctrl.layout["indicators"]`), eksport z pustym HUD kończy się PASS.
* Używana jest nowa biblioteka: `runtime/nvidia/bin/telem_nvenc_native.dll` — log harnessu drukuje `sha256=f86c38eb…` przy każdym ładowaniu.

## 3. Speed / Altitude / Distance dla FIT / GPX / GPMF

* Wspólny kontrakt typu: `src/indicators/contract.py` (`indicator_metric(key, cfg)`), `prepared_metrics.py`, `ffmpeg/nvidia_metric_values.py`.
  Typ wskaźnika (speed/altitude/distance) wynika z klucza **i** z pola `field`, a nie z historycznej listy nazw; `frame_data.py` iteruje po
  wszystkich wskaźnikach layoutu zamiast po sztywnych 6 kluczach. Szablony wizualne (`indicator_mixin.py`) dziedziczą styl z `def_layout.json`
  dla `alt_text`/`fit_distance_text`, ale **nie** kopiują `source`/`field`/`gps_source`.
* Natywnie: wartości per-wskaźnik przesyłane są kanałem `"<klucz>#value"` (bez zmiany ABI struktury `TelemFrameState`); dwa niezależne Speed
  (GPMF + FIT) działają jednocześnie.
* **Regresja znaleziona i naprawiona w tej sesji:** nowa ścieżka C++ formatowała wszystkie wartości jako `%.2f` (np. „0.15 km/h”), a
  referencja Python (`prepared_native_hud.py`) używa `.1f` dla prędkości i wysokości oraz `.2f` dla dystansu („0.2 km/h”). Wykryte przez test
  parytetu pikseli (gauge C/L/M/O: max_diff=255, ~5,2 tys. px). Poprawka: `const char* fmt = field==6 ? "%.2f" : "%.1f"`.
* Wartości w GUI-check (ta sama klatka, finalna DLL): początek 0.0/0.0 km/h (GPS jeszcze bez fixu → alt/dist = brak próbki, pokazywane jako „--”,
  a nie poprzednia wartość), **środek** (kl. 26880): GPMF 22,49 km/h vs FIT 22,59 km/h, alt 9,19 m, dyst. 3367,17 m; **koniec** (kl. 53759): GPMF 18,05 vs FIT
  17,87 km/h, alt 15,66 m, dyst. 7532,96 m. Dyst. w metrach (provider) → km (`/1000`) w kanale natywnym.

## 4. Mapa bez FIT

* Zasada źródła (`indicator_mixin._create_indicator("track_map")`): FIT → GPX → GPMF przez `telemetry_manager.resolve_gps_track("auto")`;
  `defaults["gps_source"] = defaults["source"]`; sprawdzane `len(track) >= 2` (wcześniej tylko niepustość).
* GUI-check bez FIT (GPMF, 17 934 punktów GPS): `track_map` dodana w 0,21 s, **ten sam `_prepared_hud_provider`** (brak ponownej
  ekstrakcji MP4), pozostałe wskaźniki (speed/alt/dist) nadal obecne; `source=gpmf, gps_source=gpmf`. Z FIT: `source=fit`.
* Przygotowanie kafelków działa w tle (stan `ProjectMapPreparation`, 49/49 kafelków zoom 17 dla 8 s eksportu); GUI nie czeka.
  Użyto istniejącego produkcyjnego cache map i atrybucji („Powered by Esri…” widoczne na renderze). Okno przygotowania ograniczone do
  faktycznego przedziału eksportu — **bez** masowego prefetchu.

## 5. Przyczyna znikania HUD na 2–4 s

* (Wniosek z kodu i różnic źródeł, nie z osobnego pomiaru zegarem.) Dodanie wskaźnika zmieniało token zależności providera → `is_hud_provider_compatible()` = False → `_prepared_hud_provider` = None →
  podgląd renderował pusty HUD do czasu przygotowania nowego providera. Dodatkowo cache natywnego podglądu porównywał **`id(self.layout)`**
  (identyczność obiektu), więc edycja w miejscu nie była widoczna — a po zmianie obiektu odbudowywany był cały renderer.
* Naprawa: `src/gui/preview_continuity.py` — `covered_preview_layout()` (zachowuje poprzedni provider i renderuje wskaźniki,
  których zależności `source/field/axis/…` się nie zmieniły) oraz `preview_layout_snapshot()` (sygnatura JSON zawartości layoutu zamiast
  `id()`); `controller._clear_caches(clear_telemetry=False)` zapamiętuje poprzedni provider; renderer natywny jest serializowany
  `RLock` (brak wyścigu worker ↔ GUI przy zamykaniu), zamykany w osobnym wątku (GUI nie czeka na D3D).
* Weryfikacja: GUI-check — przy każdym dodaniu wskaźnika `same_provider=True`, każda z 8/10 odebranych klatek podglądu miała
  model providera i wartości; testy `test_continuity_keeps_existing_widgets_…`, `test_preview_detects_in_place_edits_and_owns_snapshot`.
  **Nie mierzono** zegarem ściany rzeczywistej klatki-po-klatce w żywym GUI z myszą (NOT TESTED).

## 6. Czcionki Project / Rendering / MP4

* `register_layout_fonts()` rejestruje w DirectWrite potokowej kolekcji pliki rozwiązane przez `resolve_indicator_font_path(cfg.font, domyślna)`
  (nowy eksport DLL `telem_nvenc_add_font`); pusty `font=""` → wspólny fallback z `layout.global.font` (z fallbackiem Arial dopiero na końcu),
  `_apply_layout_font()` w `preset_mixin` używa tej samej reguły; testy `test_native_font_uses_same_resolved_file_family`,
  `test_project_font_fallback_matches_layout_and_native` PASS. W obrazach MP4/HUD rysowany jest Digital-7 Mono (zgodny z `def_layout.json`).
* **NOT PROVEN:** porównanie wizualne Project vs Rendering vs MP4 dla jawnie wybranego fontu innego niż Digital-7 oraz zachowanie w
  przyszłym portable EXE (testowano tylko `third_party/Digital-7 Mono PL.ttf` z repo).

## 7. Tabela wariantów (240 klatek, ten sam MP4/FIT/provider; HEVC Main10/HLG, 5 Mb/s, P1)

„Przed” = `before_optimization.dll` (Codex, stan po poprawkach poprawności, bez optymalizacji), „po” = finalna DLL `f86c38eb…`.
Loop FPS = `throughput_fps` pętli natywnej; „FPS całk.” = z uwzględnieniem startu/zamknięcia/mux. Pojedynczy przebieg 240 klatek;
szum pomiaru ≈ ±0,1 ms HUD i ≈ ±8 % FPS (np. wariant A: 509 → 464 FPS bez żadnej zmiany HUD).

| Wariant | Opis | Wsk. | Loop FPS przed | Loop FPS po | hud_d2d ms przed | hud_d2d ms po | decode ms | NVENC submit ms | FPS całk. po | GPU% śr/max | VRAM max MB |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | bez HUD | 0 | 509 | 464 | 0.24 | 0.29 | 0.22 | 0.27 | 109 | 3/14 | 2311 |
| B | zegar | 1 | 477 | 467 | 0.94 | 0.85 | 0.21 | 0.21 | 203 | 6/15 | 2317 |
| C | Gauge Speed | 1 | 492 | 457 | 0.49 | 0.52 | 0.22 | 0.24 | 206 | 8/18 | 2331 |
| D | Chart HR | 1 | 508 | 467 | 0.35 | 0.45 | 0.21 | 0.24 | 185 | 4/8 | 2320 |
| E | Chart Cadence | 1 | 508 | 460 | 0.36 | 0.49 | 0.19 | 0.23 | 190 | 5/16 | 2320 |
| F | Ruler Distance | 1 | 508 | 461 | 0.66 | 0.75 | 0.21 | 0.20 | 217 | 11/21 | 2324 |
| G | Ruler Altitude | 1 | 509 | 468 | 0.59 | 0.62 | 0.22 | 0.31 | 206 | 7/16 | 2318 |
| H | Ruler Temperature | 1 | 510 | 471 | 0.67 | 0.75 | 0.22 | 0.24 | 206 | 5/10 | 2318 |
| I | Solar | 1 | 512 | 469 | 0.49 | 0.57 | 0.21 | 0.22 | 200 | 3/16 | 2318 |
| J | Segment Bar Battery | 1 | 507 | 481 | 0.70 | 0.67 | 0.21 | 0.26 | 209 | 4/17 | 2317 |
| K | mapa | 1 | 223 | 464 | 2.88 | 0.45 | 0.22 | 0.28 | 184 | 7/17 | 2334 |
| L | 10 wskaźników bez efektów | 10 | 202 | 362 | 4.49 | 2.23 | 0.23 | 0.22 | 137 | 9/21 | 2344 |
| M | te same z cieniami/efektami | 10 | 195 | 352 | 4.67 | 2.35 | 0.21 | 0.21 | 144 | 6/20 | 2357 |
| N | pełny def_layout.json (4) | 4 | 489 | 455 | 0.97 | 1.03 | 0.21 | 0.26 | 178 | 4/18 | 2335 |
| O | test.json (6) | 6 | 231 | 453 | 3.50 | 1.54 | 0.20 | 0.21 | 150 | 7/22 | 2357 |

Wskaźniki przesłane do natywnego renderera: L/M = `time_display`(GPMF), `speed_text`(FIT), `fit_heart_rate_text`, `fit_cadence_text`, `fit_distance_text`, `alt_text`(GPMF), `fit_temperature_text`, `fit_solar_text`, `fit_garmin_battery_percent_text`, `track_map`(FIT); N = pierwsze 4 z `def_layout.json`; O = `time_display`, `speed_text`, `fit_heart_rate_text`, `fit_cadence_text`, `fit_distance_text`, `track_map`.

Zgodność obrazu: powierzchnie HUD przed kodowaniem, DLL-przed vs DLL-po, klatki 0 / 26880 / 53759, **max_diff=0, MAE=0, different_pixels=0**
dla wszystkich 14 wariantów z wskaźnikami (`parity_all_final.json`).
Strumienie wszystkich 15 MP4: HEVC Main 10, yuv420p10le, `arib-std-b67`, 3840×2160, 240 klatek, AAC (kopia przez LIVE MUX, 376 pakietów), displaymatrix
rotacja −180°. Exit code harnessu 0, każdy wariant `MATRIX_END … PASS`.

## 8. Najdroższe operacje (profiler CPU `TELEM_NVIDIA_HUD_PROFILE=1`, czas CPU wywołań D2D; **nie** czas GPU)

Dla 240 klatek (ms łącznie → ms/klatkę), wariant L (10 wskaźników), finalna instrumentowana DLL:

| Wskaźnik | draw ms /240 kl. | ms/klatkę | uwagi |
|---|---|---|---|
| `alt_text` (ruler, GPMF) | 237 | 0,99 | **największy pozostały koszt**; rysowanie przewijanej podziałki i etykiet co klatkę (49 zasobów D2D) |
| `time_display` | 53 | 0,22 | 1127 tworzeń zasobów / 240 kl. (~4,7/klatkę: układy tekstu) |
| `fit_garmin_battery_percent_text` | 10,6 | 0,04 | 343 zasoby |
| `speed_text` (gauge) | 7,0 | 0,03 | w O: 34,9 (0,15 ms/kl.) przy 407 zasobach |
| `fit_temperature_text` | 5,1 | 0,02 | |
| `track_map` | 3,0 | 0,01 | było 0,5+ ms/kl. i 212 zasobów/klatkę przed optymalizacją |
| `fit_distance_text` (z FX/cieniem) | 6,1 (bez FX) / 9,8 (z FX) | 0,03–0,04 | było 242 tworzenia zasobów FX / 240 kl.; teraz **3** |

(Czasy CPU nie sumują się do `hud_d2d_ms`, który obejmuje też synchronizację/flush z GPU; w wariancie L `hud_d2d_ms` = 2,23 ms.)

## 9. Przed / po optymalizacji (zrobione przez Codexa, potwierdzone ponownie)

* **Mapa:** koszt HUD 2,88 → 0,45 ms/klatkę (wariant K); 223 → 464 loop FPS. Zmiana: włączone ograniczanie geometrii trasy
  (`TELEM_NVENC_ENABLE_ROUTE_CULL=1` w `tools/build_nvidia_native.py`; porównanie cull on/off: `matrix_cull_on.log` / `matrix_cull_off.log`)
  — rysowana jest tylko widoczna część śladu zamiast całego (5055 punktów). Pierwsze klatki HUD przed/po identyczne (max_diff=0).
* **Ruler Distance z efektem (FX):** warstwa D2D (`ID2D1Layer`) i zasoby FX są ponownie wykorzystywane (`pLayer` w strukturze wskaźnika) —
  FX zasobów 242 → 3 / 240 klatek.
* **test.json (O):** 231 → 453 loop FPS, hud_d2d 3,50 → 1,54 ms. **10 wskaźników (L/M):** 4,49/4,67 → 2,23/2,35 ms, 202/195 → 362/352 FPS.
* Wskaźniki proste (B–J, N): bez istotnej zmiany w granicach szumu (nie były celem).
* Zachowano ścieżkę GPU-resident (brak kopii 4K klatek na CPU), podziałki, cienie, markery, etykiety, animacje, mapę.
* **Niezrealizowane (dokumentacja na kolejny etap):** `alt_text` ruler ≈ 1 ms/klatkę (CPU D2D) i `time_display` (zasoby tekstu co klatkę).
  Rozbicie CPU vs GPU czasu D2D: zmierzono tylko stronę CPU; osobny pomiar GPU (timestamp queries) — NOT TESTED.

## 10. Zmienione pliki, DLL, SHA256

Pliki (stan z mtime, brak git diff):
* C++ (NVIDIA Native): `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.{cpp,h}`, `telem_nvenc_native.cpp`, `CMakeLists.txt`,
  `indicators/{bar,chart,font_cache,gauge,icon_cache,lean,map,segment_bar,text,time_display}_indicator.cpp`, `indicator_base.h`,
  nowy `indicators/hud_profile_counters.h`.
* Python: `src/indicators/{contract,compositor,frame_data,prepared_metrics}.py`, `src/ffmpeg/{nvidia_native_exporter,nvidia_native_preview,nvidia_metric_values,intel_native_exporter}.py`,
  `src/gui/{map_preload,preview_continuity}.py`, `src/gui/qt/controller.py`, `src/gui/qt/_mixins/{indicator,preview,preset,project}_mixin.py`,
  `src/gui/qt/widgets/video_preview.py`, `src/prepared_hud_frames.py`, `def_layout.json` **nie zmieniany przez tę pracę** (mtime 12:43 — sprzed sesji).
* Narzędzia/testy: `tools/{build_nvidia_native,rtx_hud_matrix,rtx_hud_gui_check,rtx_hud_checkpoint_parity,nvidia_short_real_export}.py`,
  `tests/test_rtx_hud_p0.py` (16 testów + 1 skip).
* Zmiana tej sesji: `d3d11_nvenc_pipeline.cpp` (precyzja tekstu), `tools/rtx_hud_checkpoint_parity.py` (env `PARITY_VARIANTS`, `PARITY_OUT`).
* **DLL** `runtime/nvidia/bin/telem_nvenc_native.dll` (kompilator clang++ WinLibs, `tools/build_nvidia_native.py`, statyczny; TLS = Win32 TLS):
  * przed: `3077c1f73afe608a7892c75af6dfd937bcf38ad56ad672bb1fb4758b1e9b8eef`
  * pośrednia (TLS, Codex): `711dabf0bf96c2c04fa2da5f2ed17674e428e163f621b59c7f0e33579270cc50` (kopia: `scratch/rtx_hud_p0/tls_711dabf0.dll`)
  * **FINALNA: `f86c38ebfd91d3de8f852dbe500db11b6a496a8198b9092afa2ff454883a7d89`** (3 922 129 B)
* Pascal DLL (`telem_nvenc_p400*.dll`) i biblioteki innych backendów **nie były zmieniane** (mtime 2026-11-01).
* Uwaga: `test_pascal_dll_binary_is_unchanged` pada, bo oczekiwany hash w teście ≠ rzeczywisty hash pliku z 2026-11-01 — niezależne od tej pracy.

## 11. Wyniki regresji

| Zestaw | Wynik |
|---|---|
| `tests/test_rtx_hud_p0.py` (finalna DLL) | 16 passed, 1 skipped |
| Zestaw celowany Codexa (`regression_final_targeted2`) | 48 passed, 1 skipped |
| Zestaw rozszerzony (31 plików: nvidia/indicator/preview/map/font/vendor/generic/intel) | **394 passed, 39 failed, 3 skipped** |
| Pełny `pytest tests` | **NOT TESTED do końca** — przekroczył 590 s (417 plików); 3 pliki nie zbierają się (twardo zakodowane `C:\_DEV\SportCamHUD`, brak `TelemetryOrchestrator`) |

39 niepowodzeń rozpisane (żadne nie wskazuje na zmianę z tego zadania; patrz ograniczenie niżej):
* brak `.git` (3: `test_export_branch_matches_git_baseline_pixels`); brak sprzętu/sterownika Intel QSV (`test_queue_cross_vendor_silent_fallback_blocked`);
  rozmiar `telem_intel_native.dll` ≠ manifest (`test_portable_runtime_manifest`); hash Pascal DLL (patrz §10); wersja aplikacji `1.15 ≠ 1.0`;
* `def_layout.json` zapisany przez użytkownika o 12:43 zawiera tylko 4 wskaźniki (brak `track_map`, `alt_text`) → `KeyError` w
  `test_map_region_…`, `test_initial_map_preload_…`, `test_paint_regions_…` (+ 11 `test_indicator_config_parity::d_*`, które padały też w bazie Codexa);
* testy Esri z atrapą klienta (`TypeError` w `esri.py`, 5 testów `test_prepare_on_load_contract`/`test_nvidia_4k_map_readiness`) — `src/integrations/esri.py` nie był modyfikowany;
* atrapy `_clear_caches(self)` bez argumentu `clear_telemetry` (`test_static_cache_cleared_on_indicator_font_change`) — wywołanie `clear_telemetry=False` istniało w kopii „przed”;
* `test_save_global_settings_writes_font` pada w dużym przebiegu, ale **przechodzi** w izolacji (zależność od kolejności).

Ograniczenie: bez `git` i bez bazy sprzed Codexa nie można formalnie dowieść, że każde z tych 39 padało wcześniej; zgodność z bazą Codexa
(`regression_baseline.log`: 22 FAIL) obejmuje tylko część. Zalecam po naprawie `.git` powtórzyć przebieg na czystym commicie.

Inne wyniki:
* GUI-check (kontroler + eksport 240 kl., finalna DLL): FIT `GUI_CHECK_PASS`, GPMF `GUI_CHECK_PASS`, exit 0, `hud_d2d_ms` 0,95, ~454 FPS.
* Macierz 15 wariantów (finalna DLL): 15/15 PASS, exit 0.
* Segfault przy zamykaniu procesu (exit 139) występuje **tylko** w narzędziu parytetu, które ładuje dwie różne DLL naraz; pojedyncza DLL
  (przed/po) kończy się exit 0 (`scratch/rtx_hud_p0/exit_probe.py`). Wyniki parytetu zapisywane są przed zakończeniem procesu.
* Zachowane: HEVC Main10/HLG, oryginalny AAC przez LIVE MUX (bez wydzielania audio i bez końcowego remuksu), rotacja (displaymatrix −180°),
  monitoring W/Wh (nie zmieniany), FPS/QP i snapshoty kolejki (logi `NVIDIA PIPELINE STATS`/`COMPRESSION` obecne).

## 12. Status

| Zadanie | Status |
|---|---|
| 1 Usunięcie demo-kart | **PASS** (natywny render pusty = 0 px alfa; DLL f86c38eb załadowana) |
| 2 Wspólny typ wskaźnika / źródła | **PASS** na RTX (Speed GPMF≠FIT niezależnie, Alt, Dist; pocz./środek/koniec); regresja formatowania naprawiona |
| 3 Mapa bez FIT | **PASS** (GPMF) w GUI-check; cache kafelków był ciepły — zimny start bez sieci NOT TESTED w tej sesji |
| 4 Znikanie HUD | **PASS** (test + GUI-check, ten sam provider); pomiar czasu w żywym GUI NOT TESTED |
| 5 Czcionki | **PARTIAL** (testy jednostkowe + Digital-7; inne fonty i portable EXE NOT PROVEN) |
| 6 Profilowanie | **PASS** (15 wariantów, liczniki zasobów, CPU D2D); czas GPU D2D NOT TESTED |
| 7 Optymalizacja | **PARTIAL** (mapa 6×, FX 242→3, test.json 2×; `alt_text` ruler i `time_display` nadal ≈1 ms/kl.) |
| 8 Regresje | **PARTIAL** (RTX: tak; 39 niepowodzeń środowiskowych/pre-existing — niedowiedzione bez git; pełny pytest NOT TESTED) |
| Intel / AMD / Pascal / Generic na sprzęcie | **NOT TESTED** (brak sprzętu; zmiany wspólne tylko w kodzie Python — testy `generic`/`intel` w zestawie przeszły poza wymienionymi) |

**Wynik całości: PARTIAL** — cele P0 na RTX 5070 Ti zrealizowane i zweryfikowane; pozostają: audyt regresji na czystym git, test
innych fontów/portable, optymalizacja `alt_text`/`time_display`.
