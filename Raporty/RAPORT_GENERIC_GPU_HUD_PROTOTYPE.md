# Raport: Prototyp GPU HUD w Generic D3D11 zamiast CPU Pillow (`TELEM_GENERIC_GPU_HUD=1`)

- **Data:** 2026-11-15
- **Gałąź / Commit bazowy:** `main` (`04f1c77`)
- **Środowisko sprzętowe:** AMD Ryzen 9 5950X + NVIDIA GeForce RTX 5070 Ti (Windows 11, ABI v2)
- **Status końcowy:** **PASS** *(w zakresie izolowanego, domyślnie wyłączonego prototypu GPU Direct2D HUD na Generic D3D11 + RTX 5070 Ti; cięcia A/B oraz inne GPU poza RTX 5070 Ti: NOT TESTED)*

---

## 1. Stan wejściowy i cel

W bazowej ścieżce Generic D3D11 (4K HEVC Main10 HLG, 4 procesy workerów Pillow):
- Renderowanie pełnej tekstury HUD `3840x2160` RGBA na CPU trwa średnio około **37,2 ms/klatkę** na workerze (`steady`), przy narzucie uruchomienia puli procesów ~`1,16 s`.
- Przesyłanie klatek HUD CPU → GPU (`UpdateSubresource`) generuje transfer **33 177 600 B/klatkę** (~3,98 GB dla 120 klatek) i ~`3,30 ms/klatkę` narzutu CPU + `1,80 ms/klatkę` czasu GPU (`gpu_hud`).
- Cel zadania: ustalić, czy można współdzielić istniejący renderer GPU bez uzależnienia Generic od konkretnego producenta GPU, przygotować izolowany, domyślnie wyłączony prototyp oraz porównać go z aktualną ścieżką CPU Pillow w maksymalnie dwóch rzeczywistych eksportach po 120 klatek.

---

## 2. Etap 1 — Analiza architektury i wyboru renderera GPU

Przeanalizowano trzy istniejące komponenty:
1. **NVIDIA Native Direct2D / DirectWrite (`src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/*.cpp`)**:
   - Wszystkie 10 klas wskaźników (`font_cache.cpp`, `icon_cache.cpp`, `text_indicator.cpp`, `time_display_indicator.cpp`, `bar_indicator.cpp`, `segment_bar_indicator.cpp`, `gauge_indicator.cpp`, `chart_indicator.cpp`, `map_indicator.cpp`, `lean_indicator.cpp`) operują wyłącznie na **neutralnych sprzętowo API Windows (Direct2D 1.1 + DirectWrite + WIC)** oraz strukturach POD C z `telem_nvenc_api.h` (`TelemFrameState`, `TelemIndicatorDesc`).
   - Nie posiadają żadnych zależności od NVENC, CUDA ani NVML.
2. **AMD Native GPU HUD (`d3d11_vp_pipeline.cpp` + `D3D11HUDBridge`)**:
   - Jest ścieżką hybrydową (CPU Pillow dirty-rects + GPU compute shaders powiązane z potokiem AMF), więc nie stanowi pełnego współdzielonego silnika renderowania wszystkich wskaźników na GPU.
3. **Generic D3D11 compositor (`src/native/generic/d3d11_generic/telem_d3d11_generic.cpp`)**:
   - Tworzy już urządzenie D3D11 z flagą `D3D11_CREATE_DEVICE_BGRA_SUPPORT`, włącza `ID3D10Multithread::SetMultithreadProtected(TRUE)` oraz sonduje `d2d_ok = test_d2d(dev)` dla aktywnego adaptera (`NVIDIA GeForce RTX 5070 Ti`: `d2d_ok=1`).
   - Istotna różnica kompozycji: CPU Pillow używa prostego kanału alfa (*straight alpha*) w formacie `DXGI_FORMAT_R8G8B8A8_UNORM`, natomiast Direct2D zapisuje alfa przemnożone (*premultiplied alpha*) w `DXGI_FORMAT_B8G8R8A8_UNORM`. Wymagało to jawnej normalizacji `v.rgb = saturate(v.rgb / v.a)` w shaderze HLSL `hud_at()` pod warunkiem kompilacji/makra `TG_HUD_PREMUL=1`, aby zachować identyczne mieszanie w przestrzeni BT.2020 HLG Main10.

**Decyzja architektoniczna:** współdzielenie istniejącego kodu 10 klas wskaźników Direct2D/DirectWrite z `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/` przez cienki wrapper cyklu życia `tg_gpu_hud.h/.cpp` w Generic D3D11 (bez tworzenia drugiego niezależnego silnika HUD i bez zmian w AMD, Intel oraz NVIDIA Native).

---

## 3. Etap 2 — Zakres prototypu i uczciwe ograniczenia

### Zakres zaimplementowany
- Aktywacja wyłącznie jawnie przez zmienną środowiskową `TELEM_GENERIC_GPU_HUD=1` (domyślnie wyłączone).
- Budowa izolowanej biblioteki testowej w `build/generic_d3d11_clang/telem_d3d11_generic.dll` (ładowanej przez `TELEM_GENERIC_DLL_OVERRIDE`). Produkcyjna biblioteka `runtime/generic/bin/telem_d3d11_generic.dll` pozostała nietknięta.
- W trybie GPU HUD:
  - Kompozytor Generic tworzy teksturę `hud_tex` jako `DXGI_FORMAT_B8G8R8A8_UNORM` z flagą `D3D11_BIND_RENDER_TARGET`, podpięty jest cel Direct2D (`ID2D1Bitmap1`) na tym samym urządzeniu D3D11, a shader `hud_at()` włącza `TG_HUD_PREMUL=1`.
  - W Pythonie (`src/ffmpeg/streaming.py`) nie uruchamia się pula procesów Pillow ani `SharedFramePool` (`workers=0`, `worker_pool_startup_ms=0`), a pętla przesyła puste ramki-tokeny sterujące `frame_index` (`hud_upload_bytes=0`).
  - Na starcie potoku `configure_generic_gpu_hud()` w `src/ffmpeg/generic_gpu_hud.py` przekazuje do `tg_hud_*`: stany telemetryczne (`TelemFrameState`), deskryptory aktywnych wskaźników (`TelemIndicatorDesc`), czcionki układu, trasę GPS i kafelki mapy z cache, statyczne siatki wykresów/ikony/nakładkę mapy, kanały `#value` / `#cx` / `#cy` / `compass#heading` oraz orientację `rot180`.

### Ograniczenia prototypu (jawne)
- Jednorazowy setup przed startem potoku (`configure_generic_gpu_hud`) wykorzystuje te same pomocniki co NVIDIA Native (`apply_ref_charts_to_native`, `upload_ref_text_icons`, `preload_map_overlay_to_native`), co oznacza jednorazową rasteryzację statycznych teł wykresów, ikon tekstowych i napisu atrybucji mapy na CPU przed pierwszą klatką (~`419,1 ms` w eksporcie testowym), natomiast **zero** rasteryzacji Pillow i **zero** przesyłania klatek HUD CPU → GPU podczas samego eksportu.
- Klatki z pustym tokenem nie przechodzą przez Pillow RGBA na CPU ani przez `SharedFramePool` (nie wykonują `hud_upload_bytes`).
- Pierwsze uruchomienie eksportu B odpadło przed otwarciem kodera przez błąd adaptera `_TgHudDllAdapter` (`AttributeError: 'method' object has no attribute 'argtypes'` przy wywołaniu `register_layout_fonts`), ponieważ metody instancji w Pythonie nie przyjmują atrybutów `.argtypes`/`.restype`; naprawiono w `src/ffmpeg/generic_gpu_hud.py` przez ekspozycję wywołań jako atrybutów funkcyjnych instancji i potwierdzono w teście jednostkowym przed powtórzeniem eksportu B.

---

## 4. Zmienione i dodane pliki

| Plik | Rola |
|---|---|
| `src/native/generic/d3d11_generic/tg_gpu_hud.h` | Nagłówek cyklu życia i API prototypu Direct2D HUD dla Generic |
| `src/native/generic/d3d11_generic/tg_gpu_hud.cpp` | Integracja Direct2D 1.1 / DirectWrite / WIC i 10 współdzielonych klas wskaźników, sortowanie po `ZOrder`, `rot180`, mapy, wykresy, `compass#heading`, `#value` |
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` | Warunkowe (`#ifdef TG_ENABLE_GPU_HUD` + `TELEM_GENERIC_GPU_HUD=1`): `TG_HUD_PREMUL` w HLSL, `B8G8R8A8_UNORM` + `D3D11_BIND_RENDER_TARGET`, wywołania `tg_gpu_hud_*` w `create_compositor`/`tg_pipeline_step`/`release_pipeline` oraz addytywne eksporty `tg_hud_*` |
| `tools/build_generic_d3d11_clang.py` | Kompilacja `tg_gpu_hud.cpp` i 10 klas `indicators/*.cpp` z `-DTG_ENABLE_GPU_HUD=1 -DTELEM_NVENC_ENABLE_ROUTE_CULL=1` oraz linkowaniem `-ld2d1 -ldwrite -lwindowscodecs -ldxguid -lgdi32` do izolowanego katalogu `build/generic_d3d11_clang/` |
| `src/ffmpeg/generic_gpu_hud.py` | Przełącznik opt-in (`generic_gpu_hud_enabled`), bindowanie `tg_hud_*`, adapter `_TgHudDllAdapter`, `configure_generic_gpu_hud` |
| `src/ffmpeg/generic_d3d11_exporter.py` | Parametr `gpu_hud: bool = False` na `GenericD3D11Process`, twarda odmowa przy braku `tg_hud_is_supported` w DLL, obsługa pustych tokenów bez SHM copy, raportowanie `hud=GPU_D2D1` |
| `src/ffmpeg/streaming.py` | Warunkowe pominięcie puli workerów Pillow i `SharedFramePool`, gdy `_generic_gpu_hud_mode` aktywne |
| `tests/test_generic_gpu_hud_prototype.py` | Testy jednostkowe i ABI (domyślnie OFF, odmowa dla DLL bez eksportów `tg_hud_*`, nietknięta produkcyjna DLL vs eksporty i adapter na prototypowej DLL) |
| `build/generic_d3d11_clang/telem_d3d11_generic.dll` | Zbudowana prototypowa DLL (`3 905 060` B, SHA-256 `1ce02bee021f393bca11ac499ac25ab9743d02c1f0dc80c654dd598c495cbc80`) |

---

## 5. Etap 3 — Wyniki testów i porównanie A vs B

### Testy jednostkowe i ABI
- Komenda: `pytest tests/test_generic_gpu_hud_prototype.py -v`
- Wynik (po finalnych poprawkach): **3 passed in 1.48s**, exit code `0`:
  - `test_gpu_hud_disabled_by_default` — PASSED
  - `test_refuses_when_dll_lacks_gpu_hud` — PASSED
  - `test_production_dll_untouched_and_prototype_dll_exports` — PASSED

### Rzeczywiste eksporty porównawcze (120 klatek, kanoniczny harness)
Identyczne parametry obu eksportów przez `tools/generic_d3d11_real_export.py`:
- Materiał: `K:\GoPro\2026-11-05\GX010427.MP4` + `K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit`
- Układ: `def_layout.json` (SHA-256 zweryfikowany przed i po: `462B3654B510293C33749F5F9EF4B832DEFFF67C94473D5B736FAD896F4D8651`)
- Kodowanie: `--encoder generic` (`actual_backend=generic_d3d11`, `actual_encoder=hevc_nvenc`, `adapter=NVIDIA GeForce RTX 5070 Ti`), `--resolution source` (`3840x2160`), `--bitrate 5M`, `--profile balanced`, `--frames 120`, `--preview on`, HLG Main10, `rotation=180`
- Zmienne diagnostyczne obu runów: `TELEM_GENERIC_STAGE_TIMING=1`, `TELEM_GENERIC_GPU_TIMING=1`, `TELEM_GENERIC_FRAME_CSV`, `QT_QPA_PLATFORM=offscreen`, izolowane `APPDATA`/`LOCALAPPDATA`.

#### Kody wyjścia i walidacja kontenera (`ffprobe`)
- **Eksport A (aktualny Generic CPU Pillow HUD, 4 workery):**
  - Exit code: `0`, rozmiar MP4: `2 876 828` B
  - Próba pierwsza, zakończona poprawnie.
  - `ffprobe`: `hevc`, `Main 10`, `3840x2160`, `yuv420p10le`, `color_range=pc`, `bt2020nc` / `arib-std-b67` / `bt2020`, `nb_read_frames=120`, `r_frame_rate=30000/1001`, `Display Matrix rotation=-180`, strumień audio `aac` (`nb_read_frames=187`), `output_validation.state=valid`.
- **Eksport B (prototyp Generic GPU Direct2D HUD, `TELEM_GENERIC_GPU_HUD=1`):**
  - *(Uwaga chronologiczna: pierwsza próba eksportu B odpadła przed startem kodowania z `exit code=1` przez błąd adaptera w `generic_gpu_hud.py`, `Frames Rendered: N/A`; po poprawce wykonano właściwy eksport B z `exit code=0`)*
  - Exit code: `0`, rozmiar MP4: `2 905 103` B
  - `ffprobe`: `hevc`, `Main 10`, `3840x2160`, `yuv420p10le`, `color_range=pc`, `bt2020nc` / `arib-std-b67` / `bt2020`, `nb_read_frames=120`, `r_frame_rate=30000/1001`, `Display Matrix rotation=-180`, strumień audio `aac` (`nb_read_frames=187`), `output_validation.state=valid`.

#### Tabela porównawcza metryk wydajności i zasobów

| Metryka | A: CPU Pillow HUD (bazowy) | B: GPU Direct2D HUD (prototyp) | Zmiana (B vs A) |
|---|---:|---:|---:|
| **`pipeline_fps` (aktywny potok klatek)** | **99,57 FPS** | **140,63 FPS** | **+41,2%** *(osiąga poziom HUD OFF ~142 FPS)* |
| **`steady_wall_fps` (klatki 30–119)** | **99,54 FPS** | **142,86 FPS** | **+43,5%** |
| **`real_export_fps` (`stream_wall_seconds`)** | **38,85 FPS** (`3,089 s`) | **62,60 FPS** (`1,917 s`) | **+61,1%** (`-37,9%` czasu potoku) |
| **`user_effective_fps` (`total_wall_seconds`)** | **24,22 FPS** (`4,954 s`) | **35,56 FPS** (`3,375 s`) | **+46,8%** |
| `startup_seconds` | `1,635 s` | `0,790 s` | **-51,7%** |
| `worker_pool_startup_ms` | `1160,19 ms` | `0,0 ms` | **-100%** (0 workerów Pillow) |
| `t_first_decoded_ms` | `1439,57 ms` | `610,21 ms` | **-57,6%** (`-829 ms`) |
| `t_first_encoded_ms` | `1515,21 ms` | `649,08 ms` | **-57,2%** (`-866 ms`) |
| Liczba workerów Pillow | 4 | **0** | brak puli procesów CPU HUD |
| Czas renderowania HUD na workerze (`steady`) | `37,20 ms/kl.` (max `52,01`) | **0,0 ms** | przeniesione na GPU D2D |
| Czas `tg_gpu_hud_render_frame` CPU (`hud_upload_dll_steady`) | `3,296 ms/kl.` (`UpdateSubresource`) | `2,552 ms/kl.` (draw calls D2D) | `-22,6%` czasu wątku głównego DLL |
| **Czas GPU HUD (`gpu_hud_ms`, timestamp D3D11)** | `1,800 ms/kl.` (upload 33 MB) | **`0,421 ms/kl.`** (render D2D) | **4,3x szybciej na GPU** |
| **Transfer HUD CPU → GPU (`hud_upload_bytes`)** | **33 177 600 B/kl.** (`3,98 GB` / 120 kl.) | **0 B** | **-100%** |
| `producer_gap_steady` (czekanie na worker HUD) | `5,027 ms/kl.` (p95 `19,24`) | **`0,036 ms/kl.`** | **-99,3%** |
| `gpu_total_steady` (HUD + shader kompozytu D3D11) | `1,991 ms/kl.` | `0,566 ms/kl.` | `-71,6%` |
| CPU harness (`psutil`, cały proces) średnia / szczyt | `13,6%` / **`44,6%`** | `12,4%` / **`28,9%`** | `-35,2%` szczytu CPU |
| GPU Board Power (NVML w aplikacji) śr. / maks. / energia | `40,9 W` / `56,7 W` / `0,0753 Wh` | `43,3 W` / `65,1 W` / **`0,0570 Wh`** | `-24,3%` całkowitej energii GPU |
| VRAM peak (NVML/DXGI w DLL) | `1344 MB` (`1,28 GB`) | `1553 MB` (`1,48 GB`) | `+209 MB` na zasoby Direct2D |

*Uwaga do pomiaru `cpu_avg`: zewnętrzny sampler `psutil` mierzył pełny czas procesu harnessu (w tym ~5,5 s ładowania Qt i telemetrii przed eksportem), natomiast skok z 4 procesami Pillow widać wyraźnie w wartości szczytowej (`44,6%` → `28,9%`) oraz w redukcji czasu uruchomienia i `frame_render_seconds` (`1,205 s` → `0,853 s`).*
*Uwaga do `cpu_power_monitoring`: w obu eksportach zignorowano odczyt Core Temp zgodnie z regułą świeżości (`fPower[0] nie jest aktualizowane`), bez pokazywania zamrożonych danych.*

### Zgodność wizualna i różnice pikseli (zakodowane klatki `0`, `60`, `119`)
Sprawdzenie po rozkodowaniu MP4 (`export_a_cpu/export.mp4` vs `export_b_gpu/export.mp4`, nie były to surowe powierzchnie sprzed kodowania):
- **Pomiar różnic RGB:**
  - Klatka 0: `max_diff=255`, `MAE=2,492`, piksele `>8`: `6,20%` (`514 224 / 8 294 400`)
  - Klatka 60: `max_diff=255`, `MAE=2,513`, piksele `>8`: `5,59%` (`463 468 / 8 294 400`)
  - Klatka 119: `max_diff=255`, `MAE=3,593`, piksele `>8`: `10,70%` (`887 668 / 8 294 400`)
- **Inspekcja wizualna i analiza przestrzenna mapy różnic (`diff_f60_4x.png` + `f_01.png`/`f_02.png`/`f_03.png`):**
  - Tło wideo (obszar bez HUD w centrum klatki): średnia różnica `1,7–2,5` poziomów RGB i `0,0%` pikseli powyżej 20 — zgodne kolory BT.2020 Main10/HLG oraz brak błędów `TG_HUD_PREMUL`.
  - Wszystkie 17 aktywnych wskaźników z `def_layout.json` są obecne, ostre, poprawnie spozycjonowane przy `rot180=True`: `DATA/GODZINA/CZAS/ŚREDNIA PRĘDKOŚĆ` z ikoną zegara, `track_map` (kafelki Esri + czerwona trasa + biały marker + atrybucja), `EXP/ISO/GP/BAT`, `DISTANCE` bar, `GARMIN BATTERY` segment bar, `SOLAR` bar, `COMPASS`, `lean_indicator` (`-9.0°` → `+2.9°` → `+3.8°`), `ALT` bar, `CADENCE` (`-- RPM` z siatką i Unit X/Y), prędkościomierz `0.0 → 5.3 KM/H`, `POWER` (`0 → 50 W`), `HEART RATE` (`80 → 81 BPM`), `TEMP` (`27.0 C`).
  - Brak ghostingu (czyszczenie celu D2D `(0,0,0,0)` przed każdą klatką), brak znikających wskaźników, poprawny Z-order i przejrzystość.
  - Źródło różnic ~5,6–6,2% między A i B na klatce 60: (a) Direct2D w B renderuje natywnie na płótnie `3840x2160` ze skalowaniem macierzowym, podczas gdy Pillow w A renderował HUD w `2560x1440` skalowany przez sampler w shaderze — stąd krawędzie tekstu i podziałek w B są wyraźniejsze; (b) na mapie `track_map` Pillow skaluje kafelki filtrem Lanczos/Bicubic, a Direct2D filtrem liniowym (`LINEAR`), co daje drobne różnice na teksturze satelitarnej; (c) wariancja kompresji `hevc_nvenc` VBR 5M (szczególnie na klatce 119 w ruchu).
  - Różnica na czystych powierzchniach sprzed NVENC (`tg_debug_composite_still`) nie była mierzona jako osobny przebieg (`NOT TESTED`).

---

## 6. Etap 4 — Bezpieczeństwo, czystość i zakres nietestowany

- `TELEM_GENERIC_GPU_HUD` jest domyślnie wyłączone (`generic_gpu_hud_enabled() == False`).
- Produkcyjny `runtime/generic/bin/telem_d3d11_generic.dll` nietknięty (`104 960` B, SHA-256 `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`); bez `TELEM_GENERIC_DLL_OVERRIDE` aplikacja nie ma żadnych nowych eksportów.
- `def_layout.json` nietknięty (SHA-256 `462B3654B510293C33749F5F9EF4B832DEFFF67C94473D5B736FAD896F4D8651`).
- Brak pozostałych procesów potomnych (`ffmpeg.exe` = `[]`).
- AMD Native, Intel QSV i NVIDIA Native nietknięte (wspólne pliki `src/native/nvidia/d3d11_nvenc_pipeline/src/indicators/*.cpp` czytane bez modyfikacji).
- **NOT TESTED:** cięcia A/B (`segments > 0`) z GPU HUD, karty AMD / Intel, pełne wielominutowe eksporty, porównanie klatek bezpośrednio sprzed NVENC, pełny `pytest`.

### Ryzyka regresji
- Niskie dla domyślnej konfiguracji: cały nowy kod C++ jest pod `#ifdef TG_ENABLE_GPU_HUD` i runtime `TELEM_GENERIC_GPU_HUD=1` (nieobecny w produkcyjnym DLL), a w Pythonie pod `generic_gpu_hud_enabled()`.
- Przy ewentualnym przyszłym włączeniu GPU HUD na AMD/Intel trzeba zweryfikować `d2d_ok == 1` na sterownikach docelowych oraz dopracować spójność filtra kafelków mapy i skalowania czcionek z Pillow 2560×1440 vs natywne 4K.

---

## 7. Rekomendacja

Prototyp potwierdził, że **Direct2D 1.1 + współdzielone klasy `indicators/*.cpp` usuwają w całości wąskie gardło CPU Pillow w Generic D3D11**: `pipeline_fps` wzrósł z **99,6 do 140,6 FPS** (poziom HUD OFF), `real_export_fps` z **38,9 do 62,6 FPS**, czas do pierwszej zakodowanej klatki spadł z **1515 do 649 ms**, a transfer HUD CPU→GPU z **3,98 GB do 0 B** dla 120 klatek 4K. Kolejnym krokiem (poza zakresem bieżącego zadania) powinien być krótki test z wycięciami A/B oraz weryfikacja na AMD/Intel przed decyzją o włączeniu w budowaniu produkcyjnej DLL.
