# RAPORT — rozdzielczości w NVIDIA Native D3D11 i bezpieczne przejście do Generic D3D11

Data: 2026-11-06 · RTX 5070 Ti · DLL RTX `db946fc2877964f67367207f67293c6483d4767e90abdafd0100749c925453d1` **nie zmieniana ani przebudowywana** (SHA sprawdzony po testach). Zmiany tylko w Pythonie; temp i wyniki testów na dysku A:.
Uwaga: w zleceniu wklejono drugi raz zadanie „kontrast statystyk w ciemnym motywie” — jest już wykonane i opisane w `RAPORT_GUI_DARK_THEME_EXPORT_STATS_CONTRAST.md`, tu nie powtarzane.

## 1. Przyczyna sztywnego 4K
Native jest potokiem **na stałe 3840×2160** — nie tylko dwie stałe, ale cała jego konstrukcja:
* `nvidia_native_exporter.py`: `canvas_w/canvas_h = 3840/2160` w `build_canonical_indicators` (geometria wszystkich wskaźników liczona w układzie 4K, `min_dim=2160`), domyślne `canvas_w/h` w `build_map_indicator_desc` i dwóch funkcjach mapy, `TelemNvencConfig(width=3840, height=2160)` (l. 2809);
* `nvidia_native_preview.py`: bufor `3840*2160*4` i konfiguracja potoku 3840×2160;
* po stronie C++ ta sama konfiguracja ustala powierzchnie D3D11/VideoProcessor, sesję NVENC, powierzchnię HUD i cache Direct2D (m.in. bitmapy warstw statycznych są rozmiaru celu), a `SetVideoSequence` odrzuca klip o innym rozmiarze (`[CLIP ERROR] Clip 0 resolution mismatch: 1920x1088 vs config 3840x2160`).
Wybór rozdzielczości w GUI (`options["resolution"]`) był liczony w `render_mixin` (`RESOLUTION_MAP`), ale Native go nie używał → 4K→1080p dawało 4K. **1920×1088** to rozmiar powierzchni dekodera (wyrównany); widoczny obraz ma 1920×1080 (`ffprobe` zwraca 1080, `coded_height=1088`) — nowy kod używa wyłącznie wymiarów widocznych, po uwzględnieniu rotacji kontenera 90/270°.
Wszystkie miejsca z twardym 4K w Pythonie są wymienione wyżej; w C++ rozmiar jest parametrem konfiguracji (nie literałem w rendererach HUD).

## 2. Wdrożone rozwiązanie
Natywne skalowanie wymagałoby zmiany DLL (rozmiar celu HUD, skalowanie geometrii wskaźników, bitmapy cache D2D, VideoProcessor) i ponownej walidacji pikseli — ryzykowne dla stabilnego 4K. Wdrożono **bezpieczny fallback do Generic D3D11**:
* nowy `src/ffmpeg/resolution_route.py` (czysta logika + `ffprobe` z cache): Native obsługuje wyłącznie **źródło 3840×2160 → eksport 3840×2160**; każda inna kombinacja (1080p, upscaling, 8K, pionowe, projekt mieszany) → `generic`. Backend inny niż NVIDIA Native (AMD, Intel, CPU, CUDA) nigdy nie jest przełączany; nigdy nie wybiera CPU.
* `render_tab.py`: `_apply_native_resolution_route()` wołana na początku `_start_render()` — **jedynego wejścia dla EKSPORTUJ i kolejki** (opcje kolejki są zamrożone w zadaniu, więc kolejka jest objęta). Zmienia `options["encoder"]` na `generic`, zapisuje `_resolution_route_notice`, loguje `[RESOLUTION ROUTE] requested=nv -> actual=generic (…); hardware decode/encode stays on NVIDIA`, wpisuje komunikat do `lbl_stats` i (dla EKSPORTUJ) pokazuje nieblokujące okno informacyjne z rzeczywistym backendem. Nieznany rozmiar (ffprobe zawiódł) → backend użytkownika bez zmian (eksporter nadal waliduje).
* Generic na RTX pozostaje widoczny w GUI (`get_available_backends` zawsze zwraca `generic`) i wykonuje: dekodowanie **D3D11VA**, kompozycję HUD na GPU i kodowanie **`hevc_nvenc`** (`[GENERIC] encoder_actual=hevc_nvenc gpu_or_cpu=GPU fallback_reason=none`, adapter `NVIDIA GeForce RTX 5070 Ti`, Main10).
* Native 4K→4K: ścieżka nietknięta (jedyny koszt to jednorazowy `ffprobe` ≈ kilkadziesiąt ms).

## 3. Rzeczywiste backendy i kodery w testach
Prawdziwe GUI (`main()`), eksporty na RTX 5070 Ti, 10-sekundowe klipy (300 klatek) wycięte z oryginału (oryginał nietknięty; klip 1080p zakodowany x265 10-bit HLG, AAC skopiowane; klipy i wyniki na A:).
| wybór w GUI | źródło → eksport | rzeczywisty backend | koder |
|---|---|---|---|
| nv | 4K → 4K | NVIDIA Native D3D11 | NVENC (natywny potok) |
| nv | 4K → 1080p | **Generic D3D11 (route)** | hevc_nvenc |
| nv | 1080p → 1080p | **Generic D3D11 (route)** | hevc_nvenc |
| nv | 1080p → 4K | **Generic D3D11 (route)** | hevc_nvenc |
| generic | 4K→4K, 4K→1080p, 1080p→1080p, 1080p→4K | Generic D3D11 | hevc_nvenc |
Intel/AMD/P400: **NOT TESTED** (brak sprzętu).

## 4. Wyniki wszystkich rozdzielczości (po wdrożeniu; `ffprobe -count_frames`)
| przypadek | wynik |
|---|---|
| A. 1080p → 1080p (nv→Generic) | 1920×1080, 300 kl., Main 10, HLG, AAC |
| B. 4K → 1080p (nv→Generic) | 1920×1080, 300 kl., Main 10, HLG, AAC, displaymatrix −180° |
| C. 4K → 4K (Native) | 3840×2160, 300 kl., Main 10, HLG, AAC, displaymatrix −180° |
| D. 1080p → 4K (Generic, upscaling) | 3840×2160, 300 kl., Main 10, HLG, AAC |
| to samo przez **kolejkę** (1080p→1080p, 4K→1080p) | jw., route zastosowany także dla zadań kolejki |
| wybór „generic” bezpośrednio (4 kombinacje) | wymiary zgodne z wyborem (przed zmianą wynik identyczny — Generic działał poprawnie) |
Przed zmianą (ten sam harness): nv 4K→1080p dawało **3840×2160**, nv 1080p→1080p i 1080p→4K kończyły się `SetVideoSequence failed`.

## 5. Wyniki ffprobe
Wszystkie MP4: HEVC **Main 10**, `yuv420p10le`, `arib-std-b67` (HLG), 300 klatek (zgodne z klipem), jeden strumień **AAC** (skopiowany; log Native: `audio=copy`, Generic: live mux), displaymatrix **−180°** dla źródeł 4K (zachowana orientacja), klip 1080p był już prostowany przy kodowaniu (bez rotacji). Brak wydzielonego pliku audio i końcowego remuksu (ścieżki eksportu nie zmieniano). Monitoring W/Wh działa w każdym eksporcie (np. `NVML … energia 0.065 Wh` w Generic 4K, `0.027 Wh` w Native).

## 6. Zgodność HUD
* Generic: układ wskaźników jest spójny i proporcjonalny w 4K→4K, 4K→1080p oraz 1080p→1080p (zegar w lewym górnym rogu, wykres tętna lewy dół, kadencja prawy dół; podgląd `generic_d3d11_gpu_tap`, `has_hud=1`) — oglądane na klatkach po 150.
* Różnice **Native vs Generic istniały wcześniej** i nie wynikają z rozdzielczości: Generic nie rysuje zegara prędkości, gdy FIT nie ma próbki w klatce (FIT zaczyna się 4 min 43 s po starcie klipu), Native rysuje go z zerem; wykresy mają inną przezroczystość. Obserwacja do osobnego zadania: zegar HUD klipu 1080p (bez metadanych czasu) pokazuje czas o 7 s późniejszy niż ten sam film jako 4K — nieanalizowane (poza zakresem).
* Cache Direct2D: Native 4K po eksportach Generic, anulowaniu i błędach — kolejny eksport 4K poprawny (300 kl., ta sama wydajność), brak resztek poprzedniej rozdzielczości; warstwy statyczne (`db946fc2`) nietknięte, bo Native pracuje wyłącznie w 4K.
* Rotacja, czcionki, mapa, cień/efekty Native — nie zmieniane (ten sam kod i DLL).

## 7. Wydajność 4K (Native)
Trzy kolejne eksporty 4K→4K po zmianie: **233,1 / 233,2 / 232,7 FPS** (`hud_d2d_ms` 0,58–0,68, VRAM 1,7 GB). Przed zmianą w tym samym harnessie: 230,2 FPS, a we wcześniejszych etapach 231–236 FPS (`RAPORT_PORTABLE_RUNTIME…`, `…DARK_THEME…`). Różnica w granicach szumu; jedyny dodatek to jednorazowy `ffprobe`. Brak regresji.

## 8. Zmienione pliki, DLL, SHA256
* nowy `src/ffmpeg/resolution_route.py`; `src/gui/qt/tabs/render_tab.py` (`_apply_native_resolution_route` + wywołanie w `_start_render`).
* testy: nowy `tests/test_resolution_route.py` (20 testów: wszystkie kombinacje A–D, projekt mieszany, pionowe, 8K, brak przełączania AMD/Intel/CPU/CUDA, widoczne 1080 vs zakodowane 1088, rotacja 90/180/270, trasa na prawdziwym `RenderTab` i zadaniu kolejki); narzędzie `tools/rtx_hud_resolution_matrix_check.py` (prawdziwe GUI, scenariusze normalny/anulowanie/błąd/kolejka, wyniki na A:).
* **DLL: żadnych zmian.** `runtime/nvidia/bin/telem_nvenc_native.dll` = `db946fc2877964f67367207f67293c6483d4767e90abdafd0100749c925453d1`; ABI 656 B (`test_nvidia_telemetry_abi` 5/5); manifesty bez zmian; DLL P400/AMD/Intel nietknięte.

## 9. Anulowanie, błąd, kolejne zadanie, podgląd
* Anulowanie eksportu routowanego do Generic (po 3,5 s): zatrzymany, brak końcowego MP4; następny eksport Native 4K — poprawny.
* Błąd (katalog wyjściowy pod plikiem): komunikat błędu, następny eksport 1080p (Generic) — poprawny.
* Podgląd: log `[ExportPreview] … has_video_frame=1 has_hud=1 frame_size=960x540` (Native `gpu_frame_tap`, Generic `generic_d3d11_gpu_tap`).
* Uwaga operacyjna: test z dyskiem sieciowym `Z:` jako katalogiem wyjściowym **zawieszał wątek eksportu** na `Path.stat()` (martwy mapowany dysk) — istniejące zachowanie `export_paths.is_export_dir_usable`, poza zakresem.
* Uwaga: każda sesja GUI zostawia w TEMP katalogi `SportCamHUD_prepared_*` (kilkadziesiąt po tej serii) — nie sprzątane przez aplikację; poza zakresem.

## 10. Regresje
render_tab 19 pass/1 fail (znany), render_tab_hdr_info_label 2/5 (znane), dynamic_export_backends 17 pass, export_queue_lifecycle 9/9, export_queue_scheduler_lifecycle 12/12, generic_universal 5/5, generic_d3d11_selection 23/23, generic_preview_tap 6/6, gui_theme_contrast 8/8, nvidia_telemetry_abi 5/5, rtx_hud_p0 16+1 skip, power_final_snapshot 7/7, settings_and_amd_export_logging 21/21, gui_v3_runtime_acceptance 6/6, resolution_route 20/20; znane niezaliczone: vendor_runtime_isolation (manifest Intel), nvidia_dll_selector (hash Pascal). Pełny katalog nie był ponownie uruchamiany.

## 11. Status
| obszar | status |
|---|---|
| A–D przez GUI (nv i generic), kolejka | **PASS** |
| Native 4K→4K bez regresji (FPS, HUD, DLL, ABI) | **PASS** |
| Informowanie o rzeczywistym backendzie (log, `lbl_stats`, okno) | **PASS** |
| Natywna obsługa dynamicznych rozdzielczości w DLL | **NIE wdrożona** (decyzja: Generic fallback) |
| Zgodność HUD Native↔Generic | **PARTIAL** (różnice wcześniejsze, nie od rozdzielczości; Generic spójny między rozdzielczościami) |
| Intel / AMD / Pascal | **NOT TESTED** |
| **Całość** | **PASS z zastrzeżeniami (PARTIAL wobec natywnego skalowania)** |
