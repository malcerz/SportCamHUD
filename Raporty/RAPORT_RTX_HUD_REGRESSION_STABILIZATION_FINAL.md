# RAPORT — P1: domknięcie regresji po optymalizacji NVIDIA HUD (RTX 5070 Ti)

Data: 2026-11-05 · Sprzęt faktycznie dostępny: **tylko RTX 5070 Ti** · Backend: NVIDIA Native D3D11
Materiał: `K:\GoPro\2026-11-01\GX010414.mp4` + `2026-11-01_12-56-20.fit` (nie jest to benchmark kanoniczny z `BENCHMARKS.md`).
`.git` repozytorium jest nieużywalny (wskazuje usunięty worktree) — stan „przed” odtworzony z `scratch/rtx_hud_p0/before/`
(oryginalne pliki sprzed zmian + oryginalna DLL `e4d50b51…`) jako kopia robocza poza repo; `C:\_DEV\SportCamHUD` nie ruszany, bez worktree.

## 0. NAJWAŻNIEJSZE: znaleziona i naprawiona poważna regresja z poprzedniego etapu (P0)

**Objaw:** w eksporcie zrobionym DLL z raportu P0 (`f86c38eb…`) **zegar i inne wskaźniki zależne od klatki znikały / były błędne po klatce 0**
(`Raporty/RTX_HUD_P1_evidence/clock_old_vs_new.png`: górny rząd = stara DLL, klatki 0/119/239 → HUD tylko w klatce 0; dolny = naprawiona,
14:51:37 → :41 → :45).
**Przyczyna:** `tools/build_nvidia_native.py` buduje `src/native/nvidia/d3d11_nvenc_pipeline`, którego `TelemFrameState` miał **648 B**
(układ Pascal), a `runtime/nvidia/bin/telem_nvenc_native.dll` dostaje z Pythona rekordy **656 B** (`fit_temperature_c`, `has_fit_temperature`).
Oryginalna DLL (`e4d50b51`) była budowana z `native/d3d11_nvenc_modern` (656 B). Od drugiego stanu rekordy były przesunięte o 8 B/klatkę.
Dlaczego P0 tego nie wykrył: testy parytetu/GUI sprawdzały pojedynczy stan (klatki 0/środek/koniec jako *count=1*), a wartości prędkości/
dystansu szły osobnym kanałem `#value`. Wskazałem to w raporcie P0 jako PASS — **to był błąd**; P0 należy uznać za nieważny dla eksportu.
**Naprawa:** `include/telem_nvenc_api.h` → 656 B (+ `static_assert`), `bar_indicator.cpp` → obsługa `fit_temperature_text` jak w oryginale
(FIT-only, bez fallbacku GPMF; bez tego linijka temperatury różniła się o 12 tys. pikseli od oryginału). Nowa DLL:
**`90429ad80d2ea825ddeeb2dff6f25931f897b0703c8013adfbbc761c927608c4`** (3 922 129 B).
**Dowody:** `tools/rtx_hud_telemetry_stride_check.py` (wielostanowy upload = jednostanowy render): stara DLL FAIL (B, D, E, O), **nowa PASS dla
14/14 wariantów** (start 0 i 26880); dla oryginalnej DLL też PASS. Test statyczny `test_production_build_source_header_matches_python_abi`
(wykrywa 648 → FAIL, sprawdzone). Równoległe porównanie z oryginalną DLL (3 procesy): identyczne B,C,D,E,F,H,I,J,N; różnice tylko: G klatka 0
(brak próbki GPS/wys. → pusty zamiast zera, zamierzone), mapa K/L/M/O (max_diff 30–43, ≈1,5 tys. px, wyłącznie krawędzie antyaliasingu trasy —
`map_diff_vs_original.png`; skutek przycinania geometrii trasy).
Manifest `runtime/runtime_manifest.json` (wpis `nvidia/bin/telem_nvenc_native.dll`: sha/size/origin) zaktualizowany do nowej DLL (kopia: `scratch/rtx_hud_p0/runtime_manifest.json.bak`).

## 1. Klasyfikacja błędów

Metoda: ten sam zestaw testów (każdy z 399 plików `tests/test_*.py` osobno, limit 300 s) uruchomiony na (a) obecnym kodzie, (b) odtworzonej bazie „sprzed zmian”
(oryginalne pliki + DLL `e4d50b51`, ta sama izolacja cache kafelków). Per-test wyniki porównane po identyfikatorach.

| Zestaw | wynik |
|---|---|
| Baza sprzed zmian | 257 unikalnych niepowodzeń |
| Obecny kod, przebieg etapowy | 3184 passed, 183 failed, 18 errors, 127 skipped, 1 xfailed → **201** ID niepowodzeń |
| **Nowe** względem bazy | **2** — oba wyjaśnione i naprawione (patrz niżej) |
| Naprawione względem bazy | 58 |
| Po naprawie 2 nowych | **199** niepowodzeń, wszystkie obecne także w bazie (przed optymalizacją) |

**Dwie nowe regresje (moje/Codexa) — naprawione:** `test_detach_during_fit_read_…` (+ `test_compass_lazy_…::negative_cache`, niestabilny) padały, bo
`project_mixin.py` (zmiana P0) wołał `self._apply_layout_font()` z `PresetMixin`, której nie mają właściciele testowi `ProjectMixin`-only;
wywołanie jest teraz warunkowe. Oba pliki zielone (12/12, 4/4).

**Pierwotne 39 + 3 błędy zbierania** (lista z raportu P0): 31 naprawionych lub poprawnie pominiętych, 8 pozostaje (każde ma rozpoznaną przyczynę):

| Test | przyczyna | klasa |
|---|---|---|
| `test_vendor_runtime_isolation::test_portable_runtime_manifest` | `telem_intel_native.dll` ma 252 416 B, manifest oczekuje 247 808 B | **realny błąd pakietu** (Intel, poza zakresem) |
| `test_nvidia_dll_selector::test_pascal_dll_binary_is_unchanged` | `telem_nvenc_p400.dll` = 1 745 920 B / `9ae958ea…`; zwalidowana (raporty P13–P16, manifest) = 1 783 808 B / `b6255731…` | **realny błąd pakietu** (Pascal DLL podmieniona, brak kopii do przywrócenia) |
| `test_indicator_availability::test_app_version_is_v1` | `APP_VERSION="1.15"`, `pyproject.toml` `version="1.0"` | **realna niespójność wersji** (decyzja użytkownika) |
| `test_indicator_config_parity::a[iso_text]`, `a[hr_text]` | edytor pokazuje `decimals`/`decimal_places` dla pól całkowitych, których domyślny config nie ma | realny drobny błąd schematu edytora |
| `test_indicator_config_parity::b[battery_text]`, `b[compass]` | edytor zaokrągla wartość (0,235→0,24; 70,65→70,7) — zmiana pozycji/przezroczystości przy otwarciu | realny drobny błąd edytora |
| `test_preview_map_cache_miss::tiles_appear…[map]` | CPU-owa ruchoma mapa `light_all` nie rysuje kafelków z cache (static_map rysuje) | **NIEWYJAŚNIONE** (obszar mapy zamrożony zgodnie z zakazem) |
| 3× `…git_baseline_pixels` | `.git` nieużywalny | środowisko → test teraz `skip` z powodem |
| `test_auto_telemetry_source_order` (błąd zbierania) | `TelemetryOrchestrator` opisany w `RAPORT_AUTO_FIT_SELECTION_ASYNC.md` **nie istnieje w kodzie** | **realny brak funkcji** w tym drzewie |
| `test_nvidia_p400_native_integration`, `test_nvidia_qp_stats` (błąd zbierania) | twarde `C:\_DEV\SportCamHUD`; dane `D:\GoPro` brak; wymagają Quadro P400 | środowisko → ścieżki względne + `skip` gdy brak danych/sprzętu |

Naprawy testów (bez wyłączania; każda to zmiana nieaktualnego założenia, opisana w kodzie): atrapy `_clear_caches(clear_telemetry)`, atrapa
Esri `_request(…, extra_headers, return_headers)` z nagłówkami cache i komunikatem błędu poświadczeń, kontrakt `heading_compass` (luka NaN ≠ kurs GPS; rozbieżność
`TelemetryFrameCache` oznaczona `xfail(strict)` jako **znany błąd produktu**), `decimals` jako klucz visual-only, daty `datetime` w atrapach GPS, wysokopoziomowy
guard kolejki (`notify_render_done`), bramka wartości galwanicznie przez kompozytor. Pełna tabela per-plik (199 ID, przyczyna, czy w bazie):
`Raporty/RAPORT_RTX_HUD_REGRESSION_STABILIZATION_FINAL_tabela_bledow.md`. **Ograniczenie uczciwości:** dla ≈ 190 pozostałych niepowodzeń
(pliki intel_*/amd_*/etapowe/GUI) udowodniono tylko „identyczne w bazie sprzed zmian” i podano pierwszą przyczynę z logu; pełny root-cause każdego
testu osobno **NIE został wykonany** (nie dotyczą NVIDIA HUD; wiele wymaga sprzętu Intel/AMD, plików danych, `.git`, albo nieaktualnych atrap).
Brak sprzętu: Intel QSV/AMD niedostępne → te testy nie dowodzą nic o produkcie.
Pięć plików przekracza lub zbliża się do limitu (`test_amd_decode_gui_switch` 145 s w bazie → 281 s teraz, te same 2 niepowodzenia; `test_export_lifecycle_p1_fixes`,
`test_nvidia_displaymatrix_fast` (twarde ścieżki), `test_render_progress_single_source` — timeout 300 s także w bazie lub bez odrębnej przyczyny: **NOT PROVEN**).

## 2. Testy niezależne od `def_layout.json`
`tests/fixtures/frozen_layout.json` (niezmienny; indykatory wzięte z `presets/cycling_dashboard_v10.json` + `speed_gauge`) dla
`test_nvidia_map_region_bounds`, `test_map_deflayout_lifecycle`, `test_preview_final_ready` (+ `test_static_indicator_cache`). `def_layout.json` użytkownika **nie modyfikowany**
(SHA256 `1b971ad2…` przed i po wszystkich uruchomieniach; narzędzia GUI używają prywatnego `TELEM_CONFIG_DIR`).
Zależności od kolejności: (1) `isolate_harness_config()` zapisuje `os.environ["TELEM_CONFIG_DIR"]` i wyciekał do następnych testów (powodował padanie `test_save_global_settings_writes_font`) — test rejestruje teraz zmienną w `monkeypatch`; (2) **testy Esri zapisywały syntetyczne kafelki do produkcyjnego
cache SQLite** `~\.telem_map_tiles` — dodano autouse `tests/conftest.py::_isolate_production_tile_cache` (cache w `tmp_path`; opt-out `TELEM_TESTS_USE_REAL_TILE_CACHE=1`).
**Uwaga:** w produkcyjnym cache pozostało ≈466 wierszy syntetycznych (`user_context=38e8776686520717`, skrót klucza „synthetic-session-key”, odseparowane od kontekstu użytkownika) — nie usuwałem (zakaz ruszania cache map); polecenie czyszczące mogę przygotować na życzenie.

## 3. Crash 139 przy porównywaniu DLL — rozwiązany
**Przyczyna (gdb, ślad natywny):** `destroyQCoreApplication → ~QGuiApplication → qwindows` (**Qt/PySide6**), nie biblioteki NVIDIA. Występuje także z **jedną** DLL (oryginalną
`e4d50b51` też), gdy w procesie jest `QApplication` i wcześniej działał natywny potok D3D11; bez `QApplication` 12/12 przebiegów kończy się kodem 0 (dwie różne DLL,
dwie takie same, wielokrotne cykle). Nie stosowano obejścia zamykania (`os._exit` itp.).
**Rozwiązanie:** `tools/rtx_hud_checkpoint_parity.py run` = proces A (tylko DLL stara) → proces B (tylko nowa) → proces C (porównanie); powierzchnie BGRA zapisywane jako nieskompresowane `.npy`,
manifest zawiera sha256 i faktycznie załadowany moduł; wynik nieważny, jeśli którykolwiek proces ≠ 0. Przebieg: `before_optimization.dll` vs `90429ad8`: exit A=0, B=0, C=0; 42 powierzchnie, `max_diff=0, MAE=0, different_pixels=0`.
Kontrola negatywna (DLL `711dabf0` z błędem `%.2f`): C exit 1, dokładnie 5182 / 6007 / 5847 px w Gauge — narzędzie wykrywa różnice.

## 4. Ciągłość podglądu w rzeczywistym kontrolerze (headless, bez myszy)
`tools/rtx_hud_gui_continuity.py` — produkcyjny `AppController`+`MainWindow`, natywny podgląd; każda klatka z `sig_preview_frame_ready` jest oceniana pikselowo:
piksele HUD identyczne przed akcją i po niej muszą być obecne w KAŻDEJ wyemitowanej klatce (próg 80 %). Metryka jest niepusta (kept/new px > 0 we wszystkich wierszach poniżej).

| akcja | GPMF: klatek / kept px / new px / znikanie / czas do 1. poprawnej klatki | FIT: j.w. |
|---|---|---|
| +Speed | 1 / 0 / 1323 / 0 / 140 ms | 1 / 0 / 1724 / 0 / 126 ms |
| +Altitude | 1 / 1275 / 910 / 0 / 141 ms | 1 / 1655 / 881 / 0 / 142 ms |
| +Distance | 1 / 2232 / 1013 / 0 / 158 ms | 1 / 2605 / 1013 / 0 / 142 ms |
| +Speed FIT | — | 1 / 3618 / 1728 / 0 / 132 ms |
| +Mapa | 2 / 3245 / 13451 / 0 / 224 ms | 2 / 4815 / 12876 / 0 / 273 ms |
| −Altitude | 1 / 15739 / – / 0 / 161 ms | 1 / 17304 / – / 0 / 146 ms |
| zmiana wyglądu (size) | 1 / 15317 / 216 / 0 / 149 ms | 1 / 16877 / 216 / 0 / 141 ms |
| 2 wskaźniki w ≈100 ms (burst) | 1 / 15802 / 578 / 0 / 407 ms | 1 / 17362 / 578 / 0 / 479 ms |

Zero klatek bez istniejących wskaźników (`empty_hud_frames=0`), ten sam provider przy każdej akcji. **Kontrola negatywna** na kodzie sprzed zmian (FIT): nowe wskaźniki w ogóle się nie rysują
(kept/new px = 0 w 3 pierwszych akcjach), `+Speed FIT` do poprawnej klatki **4,77 s**, a w trzech pierwszych wierszach metryka jest nieważna — czyli harness odróżnia stan zepsuty od naprawionego,
ale nie odtwarza dokładnie „znikania wszystkich wskaźników” zgłoszonego przez użytkownika (ten objaw w bazie to brak/opóźnienie 4,8–6 s). **Ograniczenia:** brak klikania myszą i widżetu `video_preview` (mierzone klatki emitowane do niego);
wideo w klatce podglądu jest czarne (harness bez dekodera); w FIT HR/Cadence nie mają danych w klatce 0 (FIT zaczyna się ≈4 min 43 s po starcie wideo), więc burst użyto GPMF-owych ISO/Exposure.

## 5. Czcionki (jawnie wybrane ≠ Digital-7) — PASS
`tools/rtx_hud_font_check.py`: `iso_text`=„Comic Sans MS”, `exposure_text`=„Consolas” ustawione przez ścieżkę edytora (`_on_property_changed`); klasyfikacja najbliższego kandydata
(Comic/Consolas/Arial/Times/Digital-7) względem natywnych renderów **tego samego** wskaźnika:

| zrzut | iso_text → | exposure_text → |
|---|---|---|
| Project Preview | Comic Sans MS (margines 0,108) | Consolas (0,142) |
| Rendering Preview (tap eksportu) | Comic Sans MS (0,083) | Consolas (0,099) |
| gotowy MP4 (60 klatek, HEVC Main10, 5 Mb/s) | Comic Sans MS (0,108) | Consolas (0,153) |

Wizualnie potwierdzone (`Raporty/RTX_HUD_P1_evidence/zoom_mp4.png`). Preset: zapis → reset → wczytanie przywraca oba fonty, render po wczytaniu pikselowo identyczny (100 %).
Uwaga: po `Resetuj układ` `layout.global.font` jest puste (font wspólny z `def_layout` nie jest kopiowany) — dziedziczenie = wspólny fallback; nie zmieniano. Portable EXE (dostarczanie fontów) — **NOT TESTED**.

## 6. Wydajność (240 klatek, ten sam materiał/przedział/ustawienia; HEVC Main10/HLG, 5 Mb/s, P1)

| wariant | wsk. | loop FPS przed (opt.) | po (DLL `f86c38eb`, 3 przebiegi) | **po naprawie ABI `90429ad8`, 2 przebiegi** | hud_d2d ms przed → po naprawie | FPS całk. | GPU % śr/max | VRAM max |
|---|---|---|---|---|---|---|---|---|
| A pusty | 0 | 509 | 464 / 509 / 513 | **481 / 505** | 0,24 → 0,24–0,27 | 166–196 | 5–6 / 10–15 | 3120 MB* |
| O test.json | 6 | 231 | 453 / 456 / 464 | **454 / 486** | 3,50 → 1,62–1,71 | 142–150 | 4–5 / 24–26 | 3162 MB* |
| M 10 wsk. z efektami | 10 | 195 | 352 / 348 / 345 | **325 / 317** | 4,67 → 2,65–2,74 | 143–144 | 6–7 / 21–22 | 3163 MB* |

Decode 0,17–0,21 ms, NVENC submit 0,18–0,25 ms (bez zmian). Szum pomiaru ≈ ±0,1 ms HUD / ±8 % FPS. *VRAM +0,8 GB względem wcześniejszych przebiegów występuje także dla pustego HUD → inny konsument GPU/stan systemu, nie wskaźniki.
Wariant M jest ≈ 10 % wolniejszy po naprawie ABI niż `f86c38eb` (hud 2,4 → 2,7 ms): prawdopodobnie poprawnie renderowana linijka temperatury FIT (wcześniej błędna) — **nie zbadane**. Zachowane korzyści: test.json 231→≈470 FPS pętli (≈2,0×), 10 wskaźników 195→≈320 (≈1,65×),
mapa ≈ 2,88→0,37–0,45 ms. Statystyki CPU: tylko czas CPU wywołań D2D (profiler) i RAM szczyt ≈ 2,0–2,2 GB (przed: 2,8–3,1 GB); użycie CPU % **NOT MEASURED**; czas GPU D2D **NOT MEASURED**.
Przyszła optymalizacja `alt_text`/`time_display`: osobny dokument `Raporty/NOTATKA_RTX_HUD_PRZYSZLA_OPTYMALIZACJA_ALT_TEXT_TIME_DISPLAY.md` — **nierozpoczęta**.

## 7. Regresje końcowe
* Macierz 15 wariantów, DLL `90429ad8`: 15/15 PASS, exit 0; wszystkie MP4: HEVC Main 10, yuv420p10le, `arib-std-b67`, 3840×2160, 240 klatek, **AAC (kopia, LIVE MUX)**, displaymatrix −180°.
* GUI/controller eksport 240 klatek (FIT i GPMF): `GUI_CHECK_PASS`, exit 0, `[NVIDIA LIVE MUX] audio=copy`, `[NVIDIA ROTATION FINALIZATION] … displaymatrix=180°`, sha DLL zgodny; brak oddzielnej ekstrakcji audio i końcowego remuksu (zmiany nie dotykają toru audio).
* Monitoring mocy W/Wh: moduł `nvml_monitor.py` niezmieniony; `test_generic_nvml_monitor` 3/3, `test_power_final_snapshot` 7/7, `test_intel_power_monitor` 12/12; GpuSampler (NVML) działa w harnessie. Przepływ W/Wh w kolejce eksportu GUI **NOT TESTED**.
* Pozostałe: `test_rtx_hud_p0` 16 pass + 1 skip, `test_nvidia_telemetry_abi` 5/5, stride-check 14/14, parytet 3-procesowy 42/42 powierzchni `max_diff=0`.
* Pełny katalog testów — wykonany etapami (per plik), kompletne wyniki wyżej; nie wyłączano testów (skip tylko tam, gdzie brak `.git`/danych/sprzętu, z komunikatem).

## 8. Pozostałe realne błędy produktu (otwarte)
1. **Intel DLL ≠ manifest** (252 416 vs 247 808 B) — blokuje weryfikację manifestu portable.
2. **Pascal DLL (`p400`) ≠ zwalidowana** (`9ae958ea…` vs `b6255731…`; 1 745 920 vs 1 783 808 B) — brak kopii do przywrócenia; manifest wskazuje wersję zwalidowaną.
3. **Wersja**: `pyproject.toml` 1.0 vs `APP_VERSION` 1.15.
4. **`TelemetryOrchestrator`** (Auto-FIT, opisany w raporcie) nie istnieje w `src/integrations/auto_telemetry_preflight.py`.
5. `TelemetryFrameCache.lookup` (`telemetry_precompute.py:211`) podstawia kurs GPS za brakujący `heading_compass`, `RenderTelemetryCache` nie (xfail strict).
6. Edytor: pola `decimals`/`decimal_places` dla wskaźników całkowitych i zaokrąglanie wartości przy otwarciu (4 testy).
7. CPU ruchoma mapa `light_all` nie rysuje kafelków z cache (nie wyjaśnione).
8. Zamknięcie procesu z `QApplication` po pracy natywnego potoku crashuje w Qt/PySide6 (odtwarzalne w narzędziach; w aplikacji GUI przy wyjściu **nie sprawdzano**).
9. Źródło `src/native/nvidia/d3d11_nvenc_pipeline` jest teraz jedynym miejscem budowy `telem_nvenc_native.dll`, ale nie zawiera funkcji diagnostycznych `telem_nvenc_debug_*` z `native/d3d11_nvenc_modern` (nieużywane przez produkcję).
10. ≈190 niepowodzeń testów Intel/AMD/GUI/etapowych bez pełnego root-cause (identyczne w bazie).

## 9. Zmienione pliki (ta sesja) i SHA256
C++: `src/native/nvidia/d3d11_nvenc_pipeline/include/telem_nvenc_api.h` (656 B + `static_assert`), `src/indicators/bar_indicator.cpp` (FIT temperatura), `src/d3d11_nvenc_pipeline.cpp` (precyzja tekstu per pole: speed/alt `%.1f`, dystans `%.2f` — z P0-bis).
Python: `src/gui/qt/_mixins/project_mixin.py` (warunkowe `_apply_layout_font`). Manifest: `runtime/runtime_manifest.json` (wpis NVIDIA native).
Narzędzia: `tools/rtx_hud_checkpoint_parity.py` (przepisane), `rtx_hud_gui_continuity.py`, `rtx_hud_font_check.py`, `rtx_hud_telemetry_stride_check.py` (nowe).
Testy: `tests/conftest.py`, `tests/fixtures/frozen_layout.json` oraz poprawki w: `test_nvidia_map_region_bounds`, `test_map_deflayout_lifecycle`, `test_preview_final_ready`, `test_indicator_availability`, `test_font_persistence_v2`,
`test_indicator_config_parity`, `test_prepare_on_load_contract`, `test_nvidia_4k_map_readiness`, `test_preview_map_cache_miss`, `test_dynamic_export_backends`, `test_static_indicator_cache`, `test_nvidia_telemetry_abi`, `test_nvidia_p400_native_integration`, `test_nvidia_qp_stats`.
DLL: `3077c1f7…` (przed opt.) · `e4d50b51…` (oryginał produkcyjny) · `711dabf0…` (TLS) · `f86c38eb…` (**zła, 648 B ABI — nie używać**) · **`90429ad8…` (finalna)**. Pascal/Intel/AMD DLL nie zmieniane.
Dowody: `Raporty/RTX_HUD_P1_evidence/`. Surowe logi: `scratch/rtx_hud_p0/` (`final_staged/`, `parity_3proc/`, `continuity_*`, `font_check/`, `matrix/results_final2.json`).

## 10. Status
| Zadanie | Status |
|---|---|
| 1 Klasyfikacja błędów | **PARTIAL** — wszystkie 199+2 ID porównane z bazą (2 nowe naprawione); pełny root-cause ≈190 niepowiązanych testów NOT PROVEN |
| 2 Testy niezależne od `def_layout.json` | **PASS** (fixture; izolacja cache/env; `def_layout.json` nietknięty) |
| 3 Crash 139 | **PASS** (przyczyna: Qt teardown; 3 procesy, exit 0) |
| 4 Ciągłość GUI | **PASS** w headless kontrolerze (z/bez FIT); klikanie myszą i widżet NOT TESTED; objaw użytkownika w bazie odtworzony tylko jako opóźnienie/brak |
| 5 Czcionki | **PASS** (Project/Rendering/MP4/preset); portable EXE NOT TESTED |
| 6 Wydajność | **PASS** (korzyści zachowane; M ≈10 % wolniejszy po naprawie ABI — wyjaśnienie nieudowodnione); CPU % / czas GPU NOT MEASURED |
| 7 Testy końcowe NVIDIA RTX | **PASS** (macierz 15/15, stride 14/14, GUI-eksporty, AAC/rotacja/HLG) |
| Nowy P0: ABI 648/656 | **PASS po naprawie** (błąd poprzedniego etapu) |
| Intel / AMD / Pascal / Generic na sprzęcie | **NOT TESTED** |
| **Całość** | **PARTIAL** — NVIDIA HUD na RTX gotowy do portable; **blokery pakietu przed portable EXE: pkt 1–4 w §8** |
