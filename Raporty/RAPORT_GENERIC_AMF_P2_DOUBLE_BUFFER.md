# SportCamHUD-generic — P2: podwójne buforowanie tekstur HUD (ping-pong), Generic Direct2D + amf_native

**Data:** 2026-11-19
**Stanowisko deweloperskie:** RTX 5070 Ti, Windows 11 x64, `clang-mingw` (WinLibs LLVM UCRT)
**Baza:** źródła RC2 + AMF P1.1, `git HEAD 04f1c776797e0d27114340f6d0448d6a2f3596a4` (working tree z niezatwierdzonymi zmianami z wcześniejszych zadań)
**Status:** **PARTIAL** — mechanizm i testy deterministyczne PASS; efekt wydajnościowy i integracja potoku z kompozycją + AMF **NOT TESTED** (wymaga fizycznego AMD)
**Status sprzętowy AMD:** **NOT TESTED**

---

## 1. Stan wejściowy (wyniki AMD P1.1)

pipeline FPS 21,05; steady FPS 19,544; D2D draw 0,540 ms; **D2D EndDraw 49,011 ms**; AMF collect 0,0029 ms; GPU total 12,083 ms; **GPU idle gap 38,890 ms**; 120/120 klatek; `finish_rc=0`; MP4 bitowo identyczny z P1 A.
Wniosek P1.1: GPU jest przez ~39 ms/klatkę bezczynny, a CPU czeka w `EndDraw`. Ścieżka AMF/Sleep/collect nie jest już wąskim gardłem.

## 2. Analiza cyklu życia `hud_tex`

Kod: `telem_d3d11_generic.cpp` (tworzenie ~l. 1622, krok `tg_pipeline_step`, `draw_passes`), `tg_gpu_hud.cpp` (`tg_gpu_hud_render_frame`).

| Etap | Co się dzieje z `hud_tex` | Zależność |
|---|---|---|
| Init | jedna tekstura `B8G8R8A8_UNORM`, `BIND_SHADER_RESOURCE|RENDER_TARGET`; jeden SRV; jedna bitmapa D2D (`CreateBitmapFromDxgiSurface`, premultiplied, `TARGET|CANNOT_DRAW`) | — |
| Każda klatka | `ID2D1DeviceContext::SetTarget(bitmap)` → `BeginDraw` → `Clear(0,0,0,0)` → widgety → `EndDraw` | **zapis** (D2D) |
| Kompozycja | `draw_passes`: SRV `t2 = hud_srv` w PS_Y i PS_UV (2 przejścia, `Draw(3)`), na końcu `PSSetShaderResources(0,5,null)` + `OMSetRenderTargets(0)` | **odczyt** (compositor) |
| AMF | czyta wyłącznie powierzchnie `amf_tex[]` (ring) po `CreateSurfaceFromDX11Native`; `hud_tex` nie jest wejściem AMF | brak bezpośredniej zależności |
| Podgląd (`pv_capture`) | kopiuje powierzchnię kodera, nie `hud_tex` | brak |
| Ponowne użycie | klatka N+1 pisze (D2D) w **tę samą** teksturę, którą kompozycja klatki N czyta | **WAR (write-after-read)** na jednym zasobie |

**Hipoteza P2:** na wspólnym urządzeniu D3D11 zapis D2D klatki N+1 musi zostać uporządkowany za odczytem kompozycji klatki N, a ta stoi w kolejce GPU za pracą kodera AMD. Po stronie CPU objawiałoby się to blokadą w `EndDraw` (~49 ms) przy bezczynnym GPU. Dwie tekstury eliminują WAR między kolejnymi klatkami (zapis idzie do tekstury, której nikt nie czyta). **To hipoteza — nie została zweryfikowana na AMD.**

**Zasady bezpiecznego ponownego używania (wspólne urządzenie D3D11) przyjęte w implementacji:**
1. Tekstura/bitmapa/SRV tworzone raz w `tg_pipeline_open` (zero alokacji w pętli klatek).
2. Zapis D2D i odczyt kompozycji tej samej klatki używają **tej samej** pary tekstura+SRV (wybór `hud_seq & 1` tuż przed `render_frame`, przypięcie aliasu `hud_tex/hud_srv` przed `draw_passes`) → brak opóźnienia HUD o klatkę.
3. Porządek GPU zapewnia runtime D3D11 (jedno urządzenie, jeden immediate context, `hw_lock`); **brak** dodatkowych `Flush`, fence, zapytań `GetData`, `Sleep` ani czekania CPU.
4. Kolidujące wiązania: `draw_passes` odpina SRV t0–t4 i RTV na końcu każdej kompozycji (istniejące zachowanie, zachowane); `Clear(0,0,0,0)` czyści całą powierzchnię każdej klatki (brak ghostingu); premultiplied alpha bez zmian.
5. Zwalnianie: `release_pipeline` → `tg_gpu_hud_destroy` (SetTarget(nullptr), zwolnienie bitmap dodatkowych) → zwolnienie obu SRV i tekstur; ta sama ścieżka dla anulowania, błędu `open` i `finish`.

## 3. Zmiany

| Plik | Zmiana |
|---|---|
| `src/native/generic/d3d11_generic/tg_gpu_hud.h/.cpp` | `tg_gpu_hud_add_target` / `select_target` / `target_count`; dodatkowe bitmapy D2D tworzone w init; `render_frame` rysuje w wybrany target; metryki `settarget_ms`, `target_index` (dopisane na końcu `TgGpuHudFrameMetrics`); offscreen: tryb double-buffer (`last_slot`) wyłącznie do testów |
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp/.h` | flaga `TELEM_GENERIC_GPU_HUD_DOUBLE_BUFFER=1` (domyślnie OFF; aktywna tylko dla `gpu_hud` + `encoder_name=="amf_native"`, inaczej log „ignored”); `hud_tex_v[2]`, `hud_srv_v[2]`; nowy rekord `TgAmfP2Stats` + eksport `tg_pipeline_get_p2_stats` (addytywnie, **ABI v2 i `TgAmfP1Stats` bez zmian**); kolumny `frames.csv`: `hud_tex_index`, `d2d_settarget_ms`; log `P2 stats: …`; eksport testowy `tg_hud_offscreen_last_slot` |
| `src/native/generic/d3d11_generic/tg_amf_collect.h` | liczniki: `repeat_count` (AMF_REPEAT), `sleep_count`, `drain_ms`, `eof_confirmed` (tylko po faktycznym `AMF_EOF` w drain); logika kolekcji/drain bez zmian |
| `src/ffmpeg/generic_d3d11.py`, `generic_d3d11_exporter.py` | lustro `TgAmfP2Stats`, `generic_stats.json → stats.amf_p2` |
| `tools/validate_generic_gpu_hud_vendor.ps1` | przełącznik `-HudDoubleBuffer` (ustawia `…DOUBLE_BUFFER=0/1` jawnie) |
| `tests/test_generic_amf_p2_double_buffer.py` (nowy), `tests/native/test_amf_nonblocking_collect.cpp`, `tests/test_generic_amf_p1_nonblocking.py` | testy P2 (patrz §5) |

Instrumentacja P1.1 zachowana. „Czas oczekiwania na ponowne użycie” = `sum_reuse_wait_ms`, **zawsze 0** (żadne jawne oczekiwanie nie istnieje; ewentualna blokada ujawni się jako czas `EndDraw` per tekstura: `sum_enddraw_ms[i] / hud_frames[i]`).

Nie zmieniono: `AMF_RING`, runtime FFmpeg, `Flush`, cache czcionek, geometrii wskaźników, VBR, LIVE MUX (audio nadal z oryginalnego MP4 przy mux; żadnych plików pośrednich). Produkcyjna DLL `runtime/generic/bin/telem_d3d11_generic.dll` (SHA-256 `12bfc1be…eca`) i `def_layout.json` nie były modyfikowane przeze mnie. Bez commit/push/reset/clean.

## 4. Build

- Izolowana DLL: `build/generic_amf_p2_20261119/telem_d3d11_generic.dll`
- **SHA-256 DLL:** `2ed5bcdf6166239798d620dbd11690837ed695d03e21ed7422a502a836d7d438`
- `tg_verify_libav_abi`: rc=0 (`ABI_OK`, FFmpeg 9.0.1 pinned)
- Zużycie dodatkowej pamięci GPU (+1 tekstura BGRA; bitmapa D2D to widok tej samej powierzchni): **4K 31,6 MiB**, 1080p 7,9 MiB, 720p 3,5 MiB. Pamięć CPU: pomijalna.

## 5. Testy (RTX 5070 Ti, **0 eksportów MP4**)

Uwaga środowiskowa: domyślny `python` na tej maszynie to 3.10.11; wyniki poniżej z niego. `py -3.14` nie ma `psutil` (test wycieku) ani `mpv` (pełny `verify_generic_gpu_hud_rc2.py`) — brak zależności środowiska, nie regresja.

| Zestaw | Wynik |
|---|---|
| `tests/test_generic_amf_p2_double_buffer.py` (WARP) | **13/13 PASS** |
| to samo na sprzęcie RTX (`P2_TEST_DRIVER=hardware`), 3 przebiegi | **13/13 PASS** |
| `tests/test_generic_amf_p1_nonblocking.py` (13 scenariuszy C++ P1.1+P2 + ABI + CSV) | **3/3 PASS** (razem z P2: 16/16) |
| regresja Generic (`abi_compat, selection, gpu_hud_integration, d2d11_probe, build_safety, prototype, pillow_semantics, gauge_battery, stage_timing, widget_cache, universal, eof_sentinel_cancel`) | **120 PASS / 1 FAIL** |
| Intel (`backend, native_resolution, live_mux, hud_pixel_cache, finalization`) + NVIDIA (`4k_map_readiness, compass_heading_channel, cut_frame_plan, dll_selector, map_region_bounds`), tylko Python | **141 PASS / 1 FAIL** |

Co pokrywają testy P2 (offscreen D2D, ta sama DLL co dla AMD): naprzemienność tekstur (sloty 0,1,0,1…), **zgodność bajt-w-bajt z pojedynczym buforem** dla 720p/1080p/4K × rotacja 0/180, ponowne wyrenderowanie stanu 0 w drugiej teksturze = obraz oryginalny (brak ghostingu / nieświeżej zawartości / opóźnienia), dynamiczne wartości gauge/segment/battery/chart (obrazy różnią się między stanami), mapa z `pitch` 0/45 i długa trasa, premultiplied alpha (kanały ≤ alfa, powierzchnia wyczyszczona), 28 cykli open/render/close, domyślnie pojedynczy bufor, rozmiar/ABI `tg_pipeline_get_p2_stats` (undersized → `-2`), statyczne strażniki (flaga OFF, tylko `amf_native`, brak `Flush/fence/Sleep/wątku/drugiego urządzenia`). Testy C++ kolektora: `repeat_count`, `sleep_count` zgodny co do jednego z mockiem, `drain_ms`, `eof_confirmed=1` po `AMF_EOF`, `=0` po anulowaniu drain.

**Znane nie-regresje (istniejące przed P2, niezależne od zmian):**
- `test_generic_stage_timing::test_streaming_eof_sentinel_uses_blocking_put_helper` — `src/ffmpeg/streaming.py` ma wcześniejsze niezatwierdzone zmiany; P2 go nie dotyka.
- `test_nvidia_dll_selector::test_pascal_dll_binary_is_unchanged` — niezgodny hash binarki Pascal w `runtime/`; P2 nie dotyka `runtime/`.
- Wzrost uchwytów na sprzętowym urządzeniu D3D11 (2 uchwyty/cykl open/close) występuje **identycznie** w trybie single i double (pomiar 100 cykli: 350 vs 350) — znany problem sprzętowego sterownika (por. `generic_d2d_handle_growth`), nie wprowadzony przez P2; na WARP wzrost = 0 w obu trybach.

## 6. Pakiet dla AMD

- `C:\_DEV\SportCamHUD-packages\SportCamHUD_RC2_AMF_P2_TEST.zip` — 250 067 261 B
- **SHA-256 ZIP:** `67e2027bfd43056485529dc507e0288b6ea9c06abdce5d7d43428550cef8de5f` (plik `.zip.sha256` obok)
- Zawartość: aktualne źródła, DLL (`build/generic_amf_p2_20261119/…` oraz domyślna ścieżka `runtime/generic/bin/` **wyłącznie wewnątrz pakietu**), manifesty (`SHA256SUMS.json` 643 pliki, `ffmpeg_runtime_manifest.json`), `README-AMF-P2-TEST.md` z instrukcją A/B, `RC2_AMF_P2_VERSION.json`.
- Weryfikacja po rozpakowaniu do osobnego katalogu: `testzip` OK, **643/643 SHA-256 zgodne**; w rozpakowanym pakiecie `pytest` P1+P2 **16/16 PASS**. `verify_generic_gpu_hud_rc2.py`: **PARTIAL** — część sum SHA/ABI/ładowanie DLL przeszła, skrypt przerwał się na `import mpv` (brak modułu w środowisku Python 3.14 tej maszyny RTX).

### Instrukcja testu AMD (skrót; pełna w `README-AMF-P2-TEST.md`)

Te same: MP4/FIT, layout, 120 klatek, preset, bitrate, flagi; w **obu** przebiegach `-NonblockingCollect`.
- **A:** `… -NonblockingCollect` (DOUBLE_BUFFER=0)
- **B:** `… -NonblockingCollect -HudDoubleBuffer` (DOUBLE_BUFFER=1)
Powtórzyć A,B,A,B. Porównać: pipeline/steady FPS, `sum_d2d_enddraw_ms`, `amf_p2.sum_enddraw_ms[i]/hud_frames[i]`, `sum_settarget_ms`, GPU idle gap, `amf_repeat_count`, `sleep_count`, `drain_ms`, `eof_confirmed`, `frames=120`, `finish_rc=0`, hash MP4 A vs B (oczekiwane identyczne). Jeśli EndDraw w B nadal ≈50 ms, przyczyna nie leży w zależności od kompozycji poprzedniej klatki.

## 7. Ograniczenia i ryzyka

1. **NOT TESTED:** integracja w `tg_pipeline_step` (naprzemienny wybór SRV w prawdziwej kompozycji P010 + AMF) — wymaga `amf_native`, a zakazano eksportów MP4 na RTX; testy offscreen dowodzą poprawności rysowania D2D i naprzemienności, nie samej kompozycji.
2. **NOT PROVEN:** że WAR na `hud_tex` jest przyczyną EndDraw ≈49 ms; możliwe, że blokuje sam sterownik AMD/kolejka D3D11 niezależnie od tekstury. FPS-owy zysk niepotwierdzony.
3. Zmiany we wspólnych plikach `tg_gpu_hud.cpp` i `telem_d3d11_generic.cpp` dotyczą też Generic/Intel/NVENC przez Generic: tryb OFF zachowuje `hud_tex_v[0]` i dotychczasową ścieżkę (alias `hud_tex/hud_srv` ustawiony raz); regresje Generic PASS, Generic+NVENC/QSV w pipeline **NOT TESTED** (brak eksportu). Natywne DLL NVIDIA/AMD Native/Intel Native nie były zmieniane ani przebudowywane.
4. Dodatkowe `SetTarget` na klatkę zmienia cel D2D co klatkę; zmierzony koszt zostanie podany przez `sum_settarget_ms` (na RTX offscreen nieistotny).
5. Dokumentowana ścieżka `TELEM_GENERIC_GPU_HUD_DOUBLE_BUFFER=1` w offscreen jest wyłącznie diagnostyką testową.

## 8. Zakończenie procesów

Wszystkie testy zakończyły się kodami wyjścia pytest (bez zawieszonych procesów); `tasklist` po testach nie wykazał pozostałych `ffmpeg`/potomnych procesów testowych. Żaden eksport MP4 nie został uruchomiony.

## 9. ntfy

Patrz `C:\_DEV\SportCamHUD-generic\Raporty\RAPORT_GENERIC_AMF_P2_DOUBLE_BUFFER.ntfy.txt` (potwierdzenie wysłania zapisane obok raportu).
