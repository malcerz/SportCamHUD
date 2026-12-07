# SportCamHUD — P10.58E: walidacja Insta360 Ace Pro na NVIDIA RTX 5070 Ti

Data: 2026-12-05 (publikacja P10.58E2: 2026-12-07) · Repozytorium: `<repo>\`, gałąź `main` · Wejście: `a808baa` · Wynik: `f3d98c85d4ed9847ce1111434a4cf7b983a4b7b8` (`f3d98c8`) · Python 3.14.6

**STATUS: PASS po poprawce — z jednym znalezionym i naprawionym defektem NVIDIA Native (pozycja mapy dla layoutów w geometrii v1).** Poprawka zatwierdzona i opublikowana na `main` (`f3d98c85d4ed9847ce1111434a4cf7b983a4b7b8`, `origin/main`). Pascal (P400) i przypadki wymienione w sekcji 10: NOT TESTED.

## 1. Stan wejściowy i przygotowanie

- `git fetch origin` → `main` = `origin/main` = `a808baa687c8992fb6a71c1582d6032d802f4dce`; fast-forward niepotrzebny (`Already up to date`).
- Working tree: wcześniejsze, niezwiązane zmiany (`M def_layout.json`, nieśledzone raporty/artefakty) — nietknięte. Bez `reset --hard`/`clean`.
- Backup przed zmianami: `<katalog backupu>` — `def_layout.json` (odczyt JSON zweryfikowany), konfiguracja `%APPDATA%`/`%LOCALAPPDATA%\SportCamHUD` (bez cache), `runtime_manifest.json`, diff/status/HEAD/stash, kopie DLL sprzed synchronizacji.
- Sprzęt: **NVIDIA GeForce RTX 5070 Ti** (sterownik 32.0.16.1088), jedna aktywna karta (+ wirtualny monitor USB).

### 1.1 Runtime według manifestu

| DLL | Przed | Po | Akcja |
|---|---|---|---|
| AMD Native `telem_amd_native.dll` | `87ecec85` (stara) | **`b3004eec`** | stara przeniesiona do backupu (provision nie nadpisuje istniejącej niezgodnej DLL AMD), pobrana z wydania `amd-native-c4abd57f76a3`, SHA zweryfikowany |
| NVIDIA Modern `telem_nvenc_native.dll` | **`c7ca0ec8`** | `c7ca0ec8` | zgodna |
| NVIDIA Pascal `telem_nvenc_p400.dll` | `6adff5fe` | **`82a5f0a4`** | pobrana przez `provision_runtime.py --vendors amd,nvidia` |

`tools/provision_runtime.py --check` → **OK** (common, amd, generic, app). Nie przebudowywano żadnej DLL/PYD.

## 2. Materiał testowy

- Dostęp bezpośredni przez sieć lokalną: `U:` = udział `f` komputera AMD → `<katalog z nagraniem>\`. Film czytany wprost z udziału (bez kopiowania, bez remuksowania).
- `VID_20261204_154427_001.mp4` (19 408 389 608 B), FIT `Popołudniowa_jazda_na_rowerze.fit` z tego samego katalogu (parowanie potwierdzone w P10.58C: pokrycie czasu + korelacja IMU↔kurs FIT).
- ffprobe źródła: HEVC Main 8-bit `yuvj420p` **pc**, BT.709/BT.709/BT.709, 3840×2160, 30000/1001, 44 201 klatek, rotacja **−180**, 1474,84 s, AAC 48 kHz stereo — zgodnie z opisem zadania.

## 3. Narzędzia

- Kanoniczny harness `tools/generic_d3d11_real_export.py` (ścieżka przycisku Eksport) — 5 eksportów podstawowych.
- Wrapper `<lokalny katalog testowy>` (poza repo) dodaje tylko to, czego harness nie ma: izolację `APPDATA/LOCALAPPDATA` (`tools/user_data_isolation.py`), SmartSync tym samym kodem co przycisk „Auto” (`_run_smartsync` + `_on_sync_auto_finished`) przed startem eksportu oraz zrzut telemetrii. Ścieżka eksportu bez zmian.
- `tools/cut_export_probe.py direct` — wycięcia A/B przez model GUI.
- `<lokalny katalog testowy>` (kopia) — kolejka GUI (`ExportQueue.add_job` = „Dodaj do kolejki”, start jawny).
- Weryfikacja (`verify.py`, `verify_cuts.py`): ffprobe, pakiety PTS/DTS, pełne dekodowanie `-xerror`, QP z `trace_headers` (HEVC slice QP / AV1 `base_q_idx`), MAE luminancji **wyświetlanego** obrazu (autorotacja ffmpeg) vs źródło 0°/180°, wyrównanie klatek (offset −2…+2), poziomy kodów Y/U/V bez konwersji zakresu, korelacja audio z oryginałem.
- Wszystkie procesy z timeoutem; po każdym przebiegu sprawdzono kod wyjścia i brak osieroconych procesów potomnych.

## 4. Telemetria Insta360

| Kontrola | Wynik | Status |
|---|---|---|
| Rozpoznanie | `camera_make=Insta360`, `camera_model=Ace Pro`, `verified_model=True`, parser `.pyd` potwierdza model, `proto=insta360_trailer` | PASS |
| Data/godzina | `start_dt_utc=2026-12-04 14:44:27`; HUD: DATA 2026-12-04, GODZINA 15:44:27+t (czas lokalny) | PASS |
| Firmware | `v1.0.80_build1` | PASS |
| EXP | 44 236 próbek; HUD 1/50 → 1/33 (kl. 0/60), 1/32 (kl. src 27039) | PASS |
| ISO | 44 201 próbek; HUD 981 / 1139 / 1207 (kl. 0/60/119) = wartości resolvera | PASS |
| Lean | kwaterniony 73 811 (fuzja IMU, ramka `insta360_display_body_to_world_z_up`); HUD −15,6° / −14,9° / −14,7° (Generic = NVIDIA Native) | PASS |
| SmartSync IMU | **+8,415 s, OK, pewność high (1,0)**, 52 zdarzenia, korelacja 0,73, jednoznaczność ×6,32, yaw_sign −1, 197–227 ms | PASS |
| Priorytet FIT | mapa: `selected=fit` (1573 punkty), prędkość/dystans/wysokość/HR/kadencja z FIT; GPS kamery 0 (nie nagrany) | PASS |
| Brak GPS/temperatury Insta | `not_recorded=[gps, temperature, magnetometer, camera_quaternion]`; HUD `GP: --°C` | PASS (oczekiwane) |
| Ponowne wczytanie z cache | 1. wczytanie `cache=MISS` 4924 ms; kolejne `cache=HIT` 362–417 ms (`insta360_imu.npz`); synchronizacja odtworzona: `[TelemetrySync] restored offset=+8.415s` | PASS |
| Numer seryjny | tylko flaga `serial_number_present`; wartość nie trafia do sondy, raportu ani logów testu | PASS |

Parser Insta360 — **bez zmian** (brak usterki).

## 5. Eksporty NVIDIA (120 klatek, HUD aktywny, podgląd GPU włączony, VBR 40 Mb/s)

Layout testowy: ten sam co w P10.58D (`hud.layout.json`, 17 widżetów, w tym mapa satelitarna, prędkościomierz z wskazówką, Lean, EXP/ISO, wykresy HR/kadencji). Synchronizacja +8,415 s aktywna we wszystkich eksportach.

### 5.1 Wyniki

| # | Eksport | Kod | Klatki | backend / encoder / adapter / fallback | Kodek / profil / pix_fmt | Zakres / prim / trc / space | Rotacja | MAE wyśw. 0° / 180° | MAE vs Generic | QP / QIndex (min–max, różne) | Audio |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Generic D3D11 HEVC SDR | 0 | 120/120 | generic_d3d11 / hevc_nvenc / RTX 5070 Ti / none | HEVC Main 8-bit `yuvj420p` | **pc** / bt709 / bt709 / bt709 | tag −180 | **8,68** / 49,22 | — (referencja) | slice QP 20–24 (5) | AAC 187 pak., lag 0 ms, r=1,000 |
| 2a | NVIDIA Native HEVC SDR P3 (przed poprawką) | 0 | 120/120 | nv / nv / RTX 5070 Ti / none | HEVC Main 8-bit `yuvj420p` | pc / bt709 ×3 | tag −180 | 7,74 / 50,32 | **4,50** (mapa przesunięta) | 20–26 (7) | 188 pak., lag 0 |
| 2 | NVIDIA Native HEVC SDR P3 | 0 | 120/120 | nv / nv / RTX 5070 Ti / none | HEVC Main 8-bit `yuvj420p` | **pc** / bt709 ×3 | tag −180 | **8,71** / 49,27 | **1,10** | 20–25 (6) | 188 pak., lag 0, r=1,000 |
| 3 | NVIDIA Native HEVC Main10 P3 | 0 | 120/120 | nv / nv / RTX 5070 Ti / none | HEVC **Main 10** `yuv420p10le` | pc / bt709 ×3 (SDR) | tag −180 | **8,75** / 49,35 | 1,13 | 20–25 (6) | 188 pak., lag 0 |
| 4 | NVIDIA Native AV1 P3 | 0 | 120/120 | nv / nv / RTX 5070 Ti / none | AV1 Main 10-bit `yuv420p10le` | pc / bt709 ×3 | tag −180 | **8,74** / 49,35 | 1,14 | base_q_idx 59–102 (15) | 188 pak., lag 0 |
| 5 | NVIDIA CUDA HEVC SDR | 0 | 120/120 | nv / nv / *(adapter nie raportowany)* / none | HEVC Main 8-bit `yuvj420p` | pc / bt709 ×3 | tag −180 | **8,33** / 48,50 | 5,76 (inny renderer HUD) | 16–27 (9) | 187 pak., lag 0 |

Wspólne dla wszystkich: `exit 0`, `render_worker_alive_at_end=False`, `GUI closeEvent complete`, brak procesów potomnych, `output_validation=valid`, pełny dekod `-xerror` bez błędów, DTS monotoniczne, PTS unikalne, PTS ≥ DTS, krok PTS stały 1001, start audio i wideo 0,000 s, wideo 4,004 s, audio 3,989–4,011 s, LIVE MUX (`[NVIDIA LIVE MUX]`, brak plików pośrednich audio). Wyrównanie klatek: minimum MAE dla offsetu 0 we wszystkich eksportach (brak przesunięcia o klatkę).

- **Orientacja / brak podwójnej rotacji:** NVIDIA Native zapisuje piksele w orientacji źródła i tag −180 (`[NVIDIA ROTATION FINALIZATION] raw_frame_orientation=180° displaymatrix=180°`), HUD rysowany z obrotem 180 (`Set HUD rotation 180: True`). Obraz wyświetlany zgodny ze źródłem we wszystkich 120 klatkach (MAE 0° ≈ 8, 180° ≈ 49); HUD prosto. Generic i CUDA — tak samo.
- **Kolory:** `[NVIDIA COLOR] plan=HEVC Main SDR/BT.709 full (NV12 -> NV12) … vui=1/1/1 full=1 compositor=shader`. Poziomy kodów vs źródło (klatka 60): mediana ΔY/ΔU/ΔV = 0,0/0,0/0,0 (Main10/AV1: +0,12/−0,09/+0,03 po normalizacji do 8 bit) — **Full Range zachowany, brak konwersji full→limited**. Kolory HUD (czerwona wskazówka, żółte/czerwone wykresy, mapa) wizualnie zgodne z Generic.
- **Rzeczywista głębia bitowa:** SDR = 8-bit Main; Main10 = 10-bit Main 10 (SDR BT.709, nie HLG); AV1 = 10-bit. Zgodne z wyborem.
- **Prędkościomierz:** wskazówka i centralna kropka widoczne we wszystkich ścieżkach; kąt wskazówki zgodny z wartością (0,0 / 18,4 / 27,8 / 6,0 km/h). CUDA rysuje kropkę większą (inny, Pillowowy styl) — istniejąca różnica rendererów.
- **VBR:** NVENC `rc=1` (VBR), target 40 Mb/s, max 50 Mb/s, preset GUID `36850110…` (= P3), `[NVIDIA PRESET] preset=P3`; zmienny QP/QIndex we wszystkich eksportach. Generic: `vbr=40000/50000kbps`, preset NVENC **p4** (profil „balanced” Generic) — różnica presetu względem Native P3 odnotowana. CUDA: tryb RC nie jest logowany; QP zmienny 16–27.
- **Podgląd GPU vs eksport:** zrzut pierwszej klatki podglądu (960×540) vs klatki eksportu: MAE RGB Generic 0,91, NVIDIA SDR 1,95, Main10 2,22, AV1 2,36, CUDA 2,29; wariant odwrócony ≈ 46 → podgląd ma tę samą orientację i treść co eksport.
- **CUDA (obserwacja, nie defekt potwierdzony):** Lean w klatce 60 pokazuje −14,5° (Generic/Native −14,9°); w klatkach 0 i 119 wartości równe (−15,6°, −14,7°). EXP/ISO/zegar identyczne. Ścieżka CUDA ma osobny renderer HUD (inny układ pikseli, MAE vs Generic 5,76) i nie raportuje `actual_adapter`. NOT PROVEN — do ewentualnej osobnej analizy.

### 5.2 Znaleziony defekt i poprawka: mapa NVIDIA Native przesunięta o pół rozmiaru

**Objaw (eksport 2a):** mapa narysowana o ½ swojego rozmiaru w prawo i w dół względem Generic/podglądu, ucięta przy prawej krawędzi (MAE wyświetlanego obrazu vs Generic 4,50).

**Przyczyna:** layout zawiera mapę w geometrii **v1** (`x/y` = środek; brak `map_geometry_version`/`map_anchor`). Renderer Pillow (`moving_map.py`, `compositor._effective_indicator_cfg`) i Generic GPU HUD (`generic_gpu_hud.effective_map_layout`) migrują ją w locie do v2 (lewy‑górny róg). `nvidia_native_exporter.build_map_indicator_desc` czytał `x/y` bez migracji. Defekt nie jest specyficzny dla Insta360 ani rotacji: dotyczy każdego layoutu v1 — w tym **dostarczanych presetów `presets/cycling_dashboard_v1…v10.json`** (wszystkie bez `map_geometry_version`). `def_layout.json` użytkownika jest w v2 (nie dotyczy). Ten sam błąd był już naprawiony dla Generic GPU HUD (komentarz w `generic_gpu_hud.py`), ale nie dla NVIDIA Native.

**Poprawka (minimalna, warstwa Python, bez zmian DLL i enkodera):** `src/ffmpeg/nvidia_native_exporter.py` — `build_map_indicator_desc` stosuje `_effective_indicator_cfg("track_map", …)`. Migracja jest idempotentna (layout v2 i już zmigrowana ścieżka Generic GPU HUD bez zmian), zapisany layout nie jest modyfikowany. Obejmuje wszystkich wywołujących: eksport Native, podgląd Native (`nvidia_native_preview.py`), `nvidia_payload_dump.py`.

**Weryfikacja:** pozycja mapy dla layoutu testowego 3073×468 px = Generic; layout v2 (`def_layout.json`) 44×315 px = oczekiwane z `x/y`; eksport 2 → MAE vs Generic 1,10 (z 4,50), mapa na właściwym miejscu w eksportach 2–4, wycięciach i kolejce.

## 6. Wycięcia A/B (NVIDIA Native HEVC SDR P3)

Trzy nieciągłe zakresy SOURCE: **9000–9039, 18000–18039, 27000–27039** (3 × 40 = 120 klatek), cięcia wprowadzone przez model GUI (`_on_cut_range`), synchronizacja +8,415 s odtworzona z sesji.

- Plan: `[NVIDIA CUT SEGMENT] 1/3 out=0..39 src=9000..9039`, `2/3 out=40..79 src=18000..18039`, `3/3 out=80..119 src=27000..27039`; `[NVIDIA LIVE MUX] audio=concat_filter segments=3` (ten sam plan segmentów dla audio i wideo).
- Wynik: exit 0, 120 klatek, wideo 4,004 s, audio 4,004 s (`av_delta_s=0`), 189 pakietów AAC, pełny dekod OK, PTS/DTS poprawne, 3 klatki kluczowe (granice), slice QP 20–26.
- Wyrównanie per segment (MAE luminancji wyświetlanego obrazu, offset −2…+2): najlepszy offset **0** w każdym segmencie (8,63 / 9,87 / 7,99 vs ≥ 12,7 dla ±1). Pierwsza i ostatnia klatka każdego segmentu najbliższa dokładnie klatce `a`/`b` źródła → **brak pominięć i duplikatów na granicach**. Orientacja: MAE 0° 8–10, 180° 38–54. Poziomy kodów: mediana ΔY/ΔU/ΔV ≈ 0.
- Audio: korelacja z oryginałem w każdym segmencie **lag 0 ms, r = 1,000**.
- Telemetria na granicach (HUD vs FIT interpolowany z offsetem +8,415 s; w nawiasie bez synchronizacji):

| Klatka out (src) | Zegar HUD | Prędkość HUD / FIT | HR HUD / FIT | Kadencja HUD / FIT | EXP / ISO |
|---|---|---|---|---|---|
| 0 (9000) | 15:49:27 | 27,8 / 28,6 (23,0) | 107 / 107 | 73 / 73,7 | 1/33 / 1298 |
| 39 (9039) | 15:49:28 | 28,3 / 29,1 (24,4) | 106 / 106 | 75 / 75,0 | 1/33 / 1225 |
| 40 (18000) | 15:54:27 | 18,4 / 18,4 (16,8) | 106 / 106 | 60 / 60 | 1/33 / 1496 |
| 79 (18039) | 15:54:28 | 18,4 / 18,5 (17,1) | 106 / 106 | 60 / 60 | 1/33 / 1454 |
| 80 (27000) | 15:59:27 | 6,0 / 5,0 (8,2) | 97 / 96,7 (103) | 36 / 36 | 1/33 / 1609 |
| 119 (27039) | 15:59:29 | 5,5 / 5,0 (7,8) | 96 / 96 (103) | 36 / 13,8* | 1/32 / 1609 |

\* wartość HUD wygładzona; pozostałe różnice prędkości w granicach wygładzania. Wartości jednoznacznie odpowiadają synchronizacji +8,415 s, a nie 0. Telemetria Insta360 (EXP/ISO/Lean) obecna i zmienna na granicach. Dystans (pasek) 2,0 → 2,1 → 3,7 km zgodny z FIT (2047 / 2058 / 3684 m).

## 7. Kolejka (2 zadania Insta360, 120 klatek)

| Zadanie | Status | Encoder / adapter | Wynik vs eksport bezpośredni |
|---|---|---|---|
| NVIDIA Native AV1 P3 | done, attempt 1 | nv / RTX 5070 Ti | AV1 10-bit pc BT.709, tag −180, 120 kl., QIndex 59–102, audio lag 0; **MAE 0,000, max_diff 0** vs eksport 4 |
| Generic D3D11 HEVC | done, attempt 1 | hevc_nvenc / RTX 5070 Ti | HEVC Main pc BT.709, tag −180, 120 kl., QP 20–24, audio lag 0; **MAE 0,000, max_diff 0** vs eksport 1 |

- „Dodaj do kolejki” nie uruchomiło eksportu (`['queued','queued']`, `autostart_on_add=false`).
- Brak błędów busy (grep `busy`/`zajęt` — 0 trafień), brak okien błędów, `Kolejka: 2 zadań, 2 ukończone`.
- Po zakończeniu kolejki i 5 s: `preview_preparing_active=False`, `preparing_timer_active=False`, nakładka ukryta, `hud_load_pending=False` → **brak zawieszonej nakładki HUD**.
- Synchronizacja z migawki layoutu zadania zastosowana (`[TelemetrySync] offset=+8.415s`), proces zakończony kodem 0.

## 8. Zmienione pliki (zatwierdzone w f3d98c8)

| Plik | Zmiana |
|---|---|
| `src/ffmpeg/nvidia_native_exporter.py` | `build_map_indicator_desc`: migracja geometrii mapy v1→v2 (`_effective_indicator_cfg`), +5 linii |
| `tests/test_map_geometry_and_attribution.py` | test `test_nvidia_native_map_desc_migrates_legacy_center_geometry` (v1 = pozycja Pillow/Generic, v2 bez zmian, brak mutacji layoutu) |

Bez zmian: parser Insta360, DLL/PYD, enkodery, VBR, NUT, PTS/DTS, LIVE MUX, `def_layout.json`, presety, konfiguracja użytkownika. Nie budowano EXE/ZIP/MSIX.

## 9. Testy jednostkowe (ukierunkowane, bez pełnego pytest)

`test_map_geometry_and_attribution.py`, `test_generic_gpu_hud_integration.py`, `test_generic_merge_map_cache.py`, `test_indicator_availability.py`, `test_queue_hud_availability_parity.py`, `test_insta360_telemetry.py` → **66 passed, 17 skipped** (przed dodaniem testu); plik mapy po dodaniu testu → **13 passed**.

- Ponowna weryfikacja przed publikacją P10.58E2 (2026-12-07, Python 3.14.6): `pytest tests/test_map_geometry_and_attribution.py -v` → **13 passed in 11.66s** (`exit 0`); `git push origin main` (`a808baa..f3d98c8`) → `exit 0`.

## 10. NOT TESTED / ograniczenia

- **NVIDIA Pascal (P400)** — DLL `82a5f0a4` zsynchronizowana, ale brak sprzętu: NOT TESTED. Poprawka mapy dotyczy też ścieżki Pascal (wspólny Python), niezweryfikowana sprzętowo.
- AMD Native / Intel — NOT TESTED w tej sesji (brak sprzętu); poprawka nie dotyka ich ścieżek.
- Mapy: izolowane dane użytkownika, ale cache kafelków map to domyślny `~\.telem_map_tiles` (współdzielony z aplikacją); w pierwszych przebiegach przygotowanie mapy kończyło się `READY_PARTIAL` (limit 20 s pobierania Esri), eksport NVIDIA zgłaszał `tiles=504/504`. Na porównania wizualne wpływu nie stwierdzono.
- Wycięcia: tylko NVIDIA Native HEVC; kolejka z wycięciami nie była testowana.
- Lean CUDA — obserwacja z 5.1 (NOT PROVEN).
- CUDA nie raportuje `actual_adapter` (None) — istniejąca luka diagnostyki, bez zmian.
- Na stderr eksportów: komunikaty `init_hw_device d3d11va=intel_probe … Unknown error` (sonda Intel na maszynie bez Intela) oraz `0xe24c4a02` (obsłużone wyjątki SEH libmpv/LuaJIT) — nie są awariami (kody wyjścia 0).

## 11. Wydajność (orientacyjnie, 120 klatek, nie benchmark)

| Eksport | real FPS | wall eksportu [s] | GPU Board Power śr. [W] / energia [Wh] (NVML) |
|---|---|---|---|
| Generic HEVC | 20,6 (potok 77,5) | 34,5* | 43,0 / 0,109 |
| Native HEVC SDR (po poprawce) | 18,1 | 12,3 | 44,6 / 0,130 |
| Native Main10 | 17,6 | 12,7 | 45,2 / 0,135 |
| Native AV1 | 17,7 | 12,3 | 46,2 / 0,137 |
| CUDA HEVC | 11,3 (potok 15,6) | 28,8 | 31,0 / 0,234 |

\* pierwszy przebieg z zimnym cache. Odczyt mocy CPU niedostępny (Core Temp/HWiNFO nie działały) — pominięty zgodnie z zasadami. Wpływ poprawki na FPS: brak (zmiana jednorazowa przy budowie deskryptora).

## 12. Ryzyko regresji

- Niskie. Zmiana dotyczy wyłącznie pozycji mapy NVIDIA Native dla layoutów v1 (do tej pory błędnej); layouty v2 dają identyczny deskryptor; Generic GPU HUD przekazuje już zmigrowaną konfigurację (idempotencja sprawdzona testem).
- Widoczna zmiana dla użytkowników NVIDIA Native z presetami v1: mapa przesunie się na pozycję z podglądu.

## 13. Sprzątanie

Usunięto eksporty MP4, zrzuty podglądu, izolowane dane i TEMP testu oraz `scratch/gui_nvidia_runtime_snapshot.json` utworzony przez eksport. Pozostawiono ~137 MB dowodów (logi, JSON, PNG) w `<lokalny katalog testowy>` (do ręcznego usunięcia) oraz backup `<katalog backupu>`. Pliki użytkownika (`app_preferences.json`, `export_queue.json`, `active_layout.json`, `def_layout.json`) — niezmienione (daty/hash). Materiał źródłowy tylko czytany.

## 14. Status końcowy

| Kryterium | Status |
|---|---|
| Synchronizacja repo i runtime (b3004eec / c7ca0ec8 / 82a5f0a4) | PASS |
| Rozpoznanie Ace Pro, data/czas, firmware, EXP, ISO, Lean | PASS |
| SmartSync +8,415 s, priorytet FIT, cache | PASS |
| Generic D3D11 HEVC SDR | PASS |
| NVIDIA Native HEVC SDR / Main10 / AV1 (P3) | PASS po poprawce mapy (przed: FAIL pozycji mapy) |
| NVIDIA CUDA HEVC SDR | PASS (obserwacja Lean — NOT PROVEN) |
| Orientacja, brak podwójnej rotacji, Full Range BT.709, głębia bitowa | PASS |
| VBR / zmienny QP, PTS/DTS, pełny dekod, LIVE MUX i sync audio | PASS |
| Podgląd GPU = eksport | PASS |
| Wycięcia A/B (3 zakresy, 120 kl.) | PASS |
| Kolejka (AV1 Native + Generic HEVC), busy, nakładka | PASS |
| Pascal, AMD, Intel | NOT TESTED |
| **Całość** | **PASS (opublikowano na `main`: `f3d98c85d4ed9847ce1111434a4cf7b983a4b7b8`)** |

## 15. ntfy

- P10.58E: wysłano na temat `MalcerzPOP` (id `0sOLWCBEroEg`): status PASS, krótki wynik, ścieżka raportu; bez danych prywatnych.
- P10.58E2: po publikacji na `main` (`f3d98c85d4ed9847ce1111434a4cf7b983a4b7b8`) wysłano na temat `MalcerzPOP` (id `uGY4UD9dSk0s`): status PASS, hash commita, wynik testu pod Python 3.14.6, ścieżka raportu; bez danych prywatnych.

