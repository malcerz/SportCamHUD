# P10.8 — integracja Intel AUTO RECTS w głównym repozytorium (AMD)

**Status (aktualizacja 2026-11-21 ~16:10): PARTIAL — bez zmian co do statusu; testy powtórzone na bieżących źródłach.**

### Aktualizacja 2026-11-21 (ponownie przesłana specyfikacja)

- `git status -sb`: `## main...origin/main`; HEAD nadal `04f1c776797e0d27114340f6d0448d6a2f3596a4`; gałąź `main`; brak commitów od 20.11. Lokalnych zmian więcej: 55 plików zmodyfikowanych (było 39) + nieśledzone, wynik prac P10.15–P10.18 (m.in. `generic_d3d11.py`, `generic_gpu_hud.py`, `prepared_hud_frames.py`, `prepared_native_hud.py`, `moving_map.py`, testy, nowe `tools/*_intel_sync.py`). Nic z tego nie było dotykane.
- `src/ffmpeg/generic_d3d11_exporter.py`: SHA-256 `633DFD4C…6C7F` — **bez zmian od P10.8**; raporty P10.15/P10.17 traktują go jako plik chroniony („identyczny bajtowo”). `def_layout.json` SHA-256 `462B3654…4D8651` bez zmian.
- Równoległe prace: ostatni raport `RAPORT_GENERIC_P10_18_INTEL_HW_VALIDATION.md` (15:30); narzędzie P10.17 `apply_intel_sync.py` nie obejmuje eksportera. W chwili sprawdzenia brak procesów python/ffmpeg/ffprobe. **Konfliktu na pliku P10.8 brak.**
- Testy selekcji AUTO RECTS: **18/18 OK** (`policy_rerun_1121.log`).
- Aktualny pakiet Generic (`tests/test_*generic*.py`): **134 passed, 21 skipped, 0 failed, 0 errors** (`generic_suite_1121.log`) — wcześniejsze 5 faili i 2 błędy kolekcji zostały usunięte przez P10.16.
- Eksport AMD 120 klatek: ponownego eksportu **nie wykonano** (limit „maksymalnie jeden eksport” — wykonany 20.11; próba drugiego została zablokowana przez zabezpieczenia sesji). Eksport z 20.11 pokrywa eksporter P10.8, ale **nie obejmuje plików zmienionych 21.11** (np. `generic_d3d11.py`, `prepared_hud_frames.py`) — regresja AMD na bieżących źródłach: **NOT RE-TESTED** w P10.8.
- Gotowość do pakietu portable: eksporter i pakiet testów Generic gotowe; przed budową pakietu potrzebny krótki eksport AMD/GUI na bieżącym stanie źródeł oraz decyzja o commicie (patch P10.6 nadal niezacommitowany).

**Status 2026-11-20 ~21:50: PARTIAL — blokada repozytorium ustąpiła.**
Repo git przywrócone (`main` @ `04f1c77`, `## main...origin/main`, `tests\` obecne). Patch P10.6 jest w eksporterze, testy selekcji 18/18 PASS (powtórzone na przywróconym repo), aktualny pakiet testów Generic bez regresji względem bazy sprzed patcha, eksport AMD 120/120 PASS. Nie PASS, bo regresja GUI (eksport z okna) nie została sprawdzona — odmowa dostępu do sterowania GUI — a eksport wykonano harnessem ad hoc, nie kanonicznym (AGENTS.md §10).

### Aktualizacja po przywróceniu repo (sprawdzenie „a sprawdź teraz”)

- `git status -sb`: `## main...origin/main`; HEAD `04f1c776797e0d27114340f6d0448d6a2f3596a4`; gałąź `main`; remote `origin` = GitHub malcerz/SportCamHUD. Katalog `tests\` (455 plików) i `.git` przywrócone ok. 20:35–21:46.
- Lokalne, niezatwierdzone zmiany użytkownika: 39 plików `M` (m.in. `AGENTS.md`, `def_layout.json`, `src/ffmpeg/streaming.py`, `generic_d3d11.py`, `nvidia_native_exporter.py`, natywne źródła Generic/NVIDIA, testy, narzędzia), `D agent.md`, wiele `??` (raporty). **Nie dotykano ich.** `def_layout.json` SHA-256 `462B3654…4D8651` bez zmian w całym zadaniu (status `M` względem HEAD pochodzi sprzed zadania).
- `src/ffmpeg/generic_d3d11_exporter.py`: SHA-256 nadal `633DFD4C…6C7F` (= baza P10.6 + patch). Diff względem HEAD jest duży (+1668/−621), bo obejmuje wcześniejsze niezatwierdzone prace; **wkład P10.6/P10.8 to tylko** `Raporty\P10_8_INTEL_AUTO_RECTS_MAIN.diff` (+29/−9).
- Kluczowe pliki `src` (streaming.py, generic_d3d11.py, project_mixin.py, generic_preview.py) są bajtowo identyczne z bazą pakietu Intel — eksport AMD 120 klatek z sekcji 4 przebiegł na tych samych źródłach, więc pozostaje ważny.
- Raport `RAPORT_GENERIC_AMD_NATIVE_ARCHITECTURE_COMPARISON.md` nadal nieobecny w `Raporty\` — do potwierdzenia przez użytkownika, czy powinien być.
- NVIDIA Pascal RC1: brak innych procesów python/ffmpeg/ffprobe; pliki NVIDIA mają lokalne zmiany użytkownika, P10.8 ich nie dotyka — brak konfliktu na `generic_d3d11_exporter.py`.

### Aktualny pakiet testów Generic (tests/test_*generic*.py, pytest 9.1.1, Python 3.14.7)

| Uruchomienie | Wynik |
|---|---|
| Repo (z patchem) | 111 passed, 5 failed, 21 skipped, 2 errors (kolekcja) |
| Kopia repo w scratch, eksporter **sprzed** patcha | 103 passed, 7 failed, 27 skipped, 2 errors |
| Ta sama kopia, eksporter **z** patchem | 103 passed, 7 failed, 27 skipped, 2 errors — identycznie jak baza |

Wszystkie 5 failujących testów w repo failuje identycznie bez patcha (`test_generic_stage_timing` ×3, `test_generic_p1_profiles_preview_power::test_generic_profile_slider_visibility_and_choices`, `test_generic_gpu_hud_d2d11_probe::test_validate_vendor_script_preflight_status_codes`); 2 błędy kolekcji to brakujące symbole w `generic_gpu_hud.py` (`build_output_map_indicator_desc`) i `power_stats.py` (`format_power_pair`) — niezgodność testów z obecnym `src`, niezwiązana z P10.8. Dodatkowe 2–3 faile w kopii wynikają z jej lokalizacji (testy ścieżek DLL/build). **Regresji od patcha brak.** Logi: `C:\_DEV\P10_8_AMD_Integration_20261120\generic_suite*.log`, `policy_rerun.log` (18/18 OK).

---
Poniżej pierwotna część raportu (stan sprzed przywrócenia repo).

**Pierwotny status: BLOCKED (stan repozytorium) — część techniczna PASS.**

Stanowisko: GMCTecR7, AMD Ryzen 7 7730U, Radeon Vega (0x1002:0x15E7), sterownik 31.0.21925.1001. Data: 2026-11-20.

## 1. Bezpieczeństwo repozytorium i konflikty

- `git status` / `git rev-parse HEAD`: `fatal: not a git repository` w `C:\_DEV\SportCamHUD-generic`. Na `C:\_DEV` jedyne repo git to `SolBattery`. Żadnych operacji git nie wykonano (bez reset/clean/stash/pull/commit/push, bez zmiany gałęzi).
- Zawartość folderu to pakiet portable Intel: `START_HERE.txt` dla i7-1265U (Surface Laptop 5), `build_meta.json` = `{"commit": "e8d1fe5", "worktree": "dirty_p9_5"}`, raporty `RAPORT_GENERIC_INTEL_P10_0` … `P10_7`. Katalogi najwyższego poziomu zapisane dziś 20:07–20:10 (tuż przed startem zadania). Folder utworzony 2026-11-01, więc to ta sama ścieżka, ale z wymienioną zawartością.
- Brakuje wcześniejszych źródeł/raportów AMD: m.in. `Raporty\RAPORT_GENERIC_AMD_NATIVE_ARCHITECTURE_COMPARISON.md` (edytowany tu 2026-11-19 wg logów sesji) i katalogu `tests\`. Nie znalazłem ich na dyskach C/D/E/F (przeszukanie do głębokości 4–6) ani w Koszu. **Możliwa utrata lokalnego repo AMD — do sprawdzenia przez użytkownika.**
- `C:\_DEV\SportCamHUD` (kopia Intel) ma identyczny plik eksportera (SHA-256 `633DFD4C…6C7F`).
- Równoległe prace NVIDIA Pascal RC1: w trakcie zadania nie działał żaden inny proces python/ffmpeg/ffprobe; w `src\` jedyny plik zmieniony dziś po 13:28 to `generic_d3d11_exporter.py` (17:07, patch P10.6). Konfliktu na tym pliku nie stwierdzono. Pliki rendererów NVIDIA nie były dotykane.
- `def_layout.json`: SHA-256 `462B3654…4D8651` przed i po zadaniu — bez zmian.

## 2. Poprawka Intel — pochodzenie i zmienione pliki

- **Zmienione w P10.8: żadne pliki źródłowe.** Poprawka była już obecna w `src/ffmpeg/generic_d3d11_exporter.py` (przyszła razem z kopią drzewa Intel). Niczego nie nadpisywano ani nie odtwarzano.
- Weryfikacja pochodzenia: plik bazowy `C:\_DEV\SportCamHUD_Intel_Staging\SportCamHUD\src\ffmpeg\generic_d3d11_exporter.py` ma SHA-256 `d1004278…2646136` — dokładnie „oryginał” z raportu P10.6. `git apply` oryginalnego `P10_6_INTEL_AUTO_RECTS.patch` (SHA-256 `1A99C01A…EC6B2`, identyczny w obu folderach Raporty) na kopię tego pliku daje treść identyczną z obecnym plikiem (różnica wyłącznie końców linii). Czyli: **zastosowany oryginalny patch P10.6, nie odtworzenie.**
- Poza tym plikiem `src\` jest identyczne z bazą staging (diff całego `src`: 1 plik, +29/−9).
- Minimalny diff: `Raporty\P10_8_INTEL_AUTO_RECTS_MAIN.diff`.

Zakres zmiany (zgodnie z wymaganiami):
- AUTO RECTS: AMD `0x1002`+`amf_native` (bez zmian) **lub** Intel `0x8086`+`hevc_qsv`; nadal wymagane Generic D3D11, CPU Pillow (`generic_hud_mode()=="full"`, bez GPU HUD), pełne płótno HUD, zwalidowane prostokąty.
- Asynchroniczna prewalidacja: `maybe_prevalidate_generic_hud_rects_for_ctx` używa `require_auto=True` (AMD lub Intel QSV, sprawdzane w wątku roboczym, nie w GUI).
- Zachowane: NVIDIA i inne vendory → `non_amd_vendor` FULL_CANVAS; CPU fallback (`plan is None`) → FULL_CANVAS; `TELEM_GENERIC_HUD_RECTS=0` → FULL; `=1` → jawne, blokujące, zwalidowane; zimny cache → natychmiastowy FULL_CANVAS; klucze i reguły unieważniania cache bez zmian. Brak nowego renderera i algorytmu obwiedni.
- Uwaga (bez wpływu na działanie): powód odrzucenia innych vendorów nadal nazywa się `non_amd_vendor:…`.

## 3. Testy regresji (poziom selekcji)

Repozytorium nie zawiera już katalogu `tests\`, więc testy P10.6 nie były dostępne na AMD. Napisano izolowany zestaw poza źródłami: `C:\_DEV\P10_8_AMD_Integration_20261120\test_p10_8_auto_rects_policy.py` (portable Python 3.14, unittest). Log: `policy.log`. **18/18 PASS, exit 0.**

| Wymaganie | Test | Wynik |
|---|---|---|
| AMD AUTO RECTS działa | warm cache → `RECTS`, `auto_amd_amf_native_pillow_validated` | PASS |
| Intel QSV kwalifikuje się | warm cache → `RECTS`, `auto_intel_hevc_qsv_pillow_validated` | PASS |
| Intel zimny cache nie blokuje | walidator 2 s; selekcja < 0,5 s, `FULL_CANVAS`, `prevalidation_cold_nonblocking`, walidator nie wołany synchronicznie | PASS |
| Intel z gotowym cache → RECTS | j.w. | PASS |
| NVIDIA bez zmian | `0x10de/hevc_nvenc` → `non_amd_vendor:0x10de`, bez prewalidacji | PASS |
| CPU bez AUTO | `plan=None` → `not_generic_d3d11` | PASS |
| niezgodne enkodery | Intel+hevc_amf / AMD+hevc_qsv / Intel+av1_qsv → FULL | PASS |
| GPU HUD / ROI / no-HUD | `non_pillow_hud`, `non_full_canvas_roi`, `no_hud` | PASS |
| env =0 / =1 | FULL wymuszone; jawne zwalidowane (także NVIDIA) | PASS |
| błędna walidacja | `fallback_validation:…` → FULL_CANVAS (tryb jawny i cache bez rects) | PASS |
| unieważnianie cache | zmiana layoutu, rozdzielczości, rotacji, fontu, zakresów telemetrii/auto zmienia klucz; realny lookup po zmianie = miss | PASS |
| prewalidacja async (prawdziwy wątek) | Intel i AMD uruchamiają walidację, inny vendor nie, env=0 pomija; wywołanie < 0,1 s | PASS |
| rzeczywisty sprzęt AMD | `_is_amd_amf_native_eligible()=True`, `_is_intel_qsv_eligible()=False` | PASS |

Testy polityki używają atrap cache/planu/walidatora; nie są testem sprzętowym Intel. **Wyniki sprzętowe Intel QSV pochodzą z P10.5–P10.7** (1000/1000, 0 różnic framemd5, identyczny HEVC FULL/RECTS, −73,56% transferu HUD); na AMD ich nie powtarzano ani nie symulowano.

### Pakiet testów Generic

Aktualnego pakietu testów Generic nie ma w tym drzewie. Uruchomiono najbliższe dostępne: `test_generic_d3d11_selection.py` i `test_generic_widget_cache.py` z `C:\_DEV\gen_clean\tests` (stan 2026-10-31) przez pytest 9.1.1 na systemowym Pythonie 3.14.7: **12 passed, 4 failed**. Te same 4 testy failują identycznie na bazie sprzed patcha (staging) — są nieaktualne względem późniejszych świadomych zmian (backend generic widoczny, amf_native, multi-clip), nie są regresją P10.6. Logi: `legacy.log`, `legacy_baseline.log`.

## 4. Krótki test AMD (jeden eksport 120 klatek)

Prośba o sterowanie GUI (computer-use) została odrzucona, więc eksport wykonano harnessem poza źródłami (`p10_8_amd_120f.py` + `run_p10_8.py`) przez produkcyjne `stream_overlay_to_ffmpeg`, z modelem HUD przygotowanym jak w GUI (`prepare_intel_hud_data` → provider, `prepare_native_states`) i GUI-ową prewalidacją w tle (`maybe_prevalidate_generic_hud_rects_for_ctx(ctx, 3840, 2160, provider)`). `TELEM_MAX_FRAMES=120`, `max_frames=120`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`; `TELEM_GENERIC_HUD_RECTS` i `TELEM_GENERIC_GPU_HUD` nieustawione. Źródło `C:\GoPro\2026-11-02\GX010418.MP4`, layout `def_layout.json` (tylko odczyt), font Digital-7 Mono PL.

Wyniki (log `export_stdout.log`, `result.json`):
- Prewalidacja w tle: validated, 16 rects, 46,3% powierzchni, 852 ms; oczekiwanie 0,99 s.
- Wybór: `[GENERIC D3D11 HUD RECTS] selected=RECTS reason=auto_amd_amf_native_pillow_validated env=auto vendor=0x1002 encoder=amf_native rects=16 area=46.3% violating=0 cached=True` — **rzeczywisty wybór AMD AUTO RECTS potwierdzony.**
- Pipeline: `GENERIC_D3D11_SHADER`, hud=`CPU_PILLOW_RGBA`, D3D11VA, `amf_native` HEVC Main10/HLG, PEAK_CONSTRAINED_VBR 40/50 Mbps, BALANCED, zero-copy encode; probe `hevc_amf` odrzucony (jak dotąd), wybrany `amf_native`; bez CPU fallbacku.
- DLL: decoded/encoded/packets **120/120/120**, `finish rc=0`, plik roboczy zweryfikowany i promowany, display matrix 180 wstrzyknięty i zweryfikowany. Czas eksportu 5,9 s.
- LIVE MUX: AAC kopiowane w tym samym przebiegu (bez plików pośrednich audio/wideo).
- Podgląd HUD (GPU tap 960x540): 8/8 klatek (indeksy 0…105 co 15), 0 błędów callbacku.
- MP4 `amd_120f_auto_rects.mp4` (19 324 605 B, SHA-256 `007C6939…6C0274`): ffprobe `-count_frames` 120 klatek HEVC Main 10 `yuv420p10le` 3840x2160, BT.2020/BT.2020nc/`arib-std-b67`, rotacja −180, 38,6 Mbps; AAC LC 48 kHz stereo 187 ramek. Pełny decode wideo (framemd5, 120 wpisów) + audio z `-xerror`: exit 0, pusty log błędów. PTS wideo ściśle rosnące (120 pakietów).
- Klatka kontrolna `frame_2s.png`: HUD poprawnie nałożony (data, godzina, czas, EXP/ISO/temp, kompas). Nagranie z parkingu podziemnego — brak fixa GPS, więc prędkość/ślad = 0 (cecha materiału, nie regresja).
- GUI: uruchomienie aplikacji z tego drzewa poprawne (AMF wykryte, MPV d3d11va, ExportQueue zainicjalizowana — `app.log`); aplikację zamknąłem po odmowie dostępu do sterowania. **Pełnej regresji GUI (eksport z kolejki w oknie) nie potwierdzono.**
- Finalizacja: brak plików `.tmp.mp4`, brak procesów python/ffmpeg/ffprobe po teście.

Nie wykonywano benchmarku 1000–1200 klatek.

## 5. Zakres

Nie modyfikowano: DLL, FFmpeg, algorytmów QSV/AMF, VBR, LIVE MUX, rendererów NVIDIA, `def_layout.json`. Brak commitów. Artefakty: `C:\_DEV\P10_8_AMD_Integration_20261120\` (MP4, logi, harness, testy; mogą zawierać dane lokalizacyjne).

## 6. Gotowość do pakietu portable

Kod eksportera w tym drzewie jest gotowy (PASS: patch P10.6 1:1, testy selekcji, eksport AMD). **Nie rekomenduję budowy kolejnego pakietu portable z tego folderu, dopóki użytkownik nie potwierdzi, że wymiana zawartości `C:\_DEV\SportCamHUD-generic` (brak git, brak `tests\`, brak raportów AMD) była zamierzona**, albo nie wskaże właściwego repo AMD, do którego trzeba przenieść ten sam 1-plikowy diff.

## Werdykt

| Obszar | Wynik |
|---|---|
| Poprawka Intel w eksporterze (oryginalny patch P10.6) | PASS |
| Testy selekcji Intel/AMD/NVIDIA/CPU, cache, async | PASS (18/18) |
| Stare testy Generic | bez regresji (4 failujące także na bazie) |
| Eksport AMD 120 klatek AUTO RECTS | PASS |
| Regresja GUI | częściowo (start aplikacji OK; eksport z okna nie sprawdzony) |
| Integralność głównego repozytorium | ~~BLOCKED~~ → przywrócone (git main @ 04f1c77) |
| Aktualny pakiet testów Generic | bez regresji (5F/2E identyczne bez patcha) |
| **Całość (po aktualizacji)** | **PARTIAL** — brak testu GUI i kanonicznego harnessu |

Gotowość do pakietu portable (po aktualizacji): kod eksportera gotowy; przed budową pakietu warto wyjaśnić 2 błędy kolekcji i 5 faili Generic (niezgodność testów z `src`, istniejąca przed P10.8) oraz wykonać krótki eksport z GUI. Commitów brak — patch czeka w working tree na decyzję użytkownika.
