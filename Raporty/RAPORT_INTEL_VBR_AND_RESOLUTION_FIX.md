# RAPORT — Intel Native: naprawa rozdzielczości eksportu i weryfikacja VBR

**Data:** 2026-11-09
**Gałąź / HEAD:** `main` @ `a2f6ec2` (drzewo robocze z wcześniejszymi, niezacommitowanymi zmianami użytkownika — zachowane)
**Sprzęt:** Intel Iris Xe (0x46A8), sterownik 32.0.101.7085, zasilanie sieciowe (PowerOnline=True we wszystkich pomiarach)
**Status końcowy:** **PASS** (z ograniczeniami opisanymi w §9)

---

## 1. Zadanie

1. P0: wybór 1080p w GUI dawał plik 3840×2160 przy ścieżce Intel Native D3D11/oneVPL.
2. Weryfikacja, czy produkcyjny oneVPL faktycznie pracuje w VBR, czy bitrate z GUI dociera bez zmian, oraz rozdzielenie statystyki Slice QP od rzeczywistego QP CU.

## 2. Stan początkowy i przyczyna błędu

### 2.1 Droga rozdzielczości (GUI → DLL)

| Etap | Plik | Co się dzieje |
|---|---|---|
| GUI | `src/gui/qt/tabs/render_tab.py` (`cmb_resolution`) | `options["resolution"] = "1080p"` |
| Render | `src/gui/qt/_mixins/render_mixin.py` | przekazuje `resolution_name` do `stream_overlay_to_ffmpeg` |
| Dispatch | `src/ffmpeg/streaming.py:1458-1468` | `RESOLUTION_MAP["1080p"] = (1920,1080)` → `video_width=1920, video_height=1080` do `export_intel_native_d3d11` |
| Exporter | `src/ffmpeg/intel_native_exporter.py` | `video_width/height` użyte **tylko** w logach i `resolve_intel_encoder_config`; nie są przekazywane do DLL |
| DLL | `telem_intel_native.c` | `intel_native_pipeline_init_multi_ex(paths, n, out, target_kbps, max_kbps, frames, codec)` — **brak parametru rozdzielczości**; `#define BASE_W 3840 / BASE_H 2160` użyte dla treści VP (`OutputWidth/Height`), tekstur wyjściowych VP, `DestRect` wideo i HUD, `mfx.FrameInfo.Width/Height/CropW/CropH` |

### 2.2 Potwierdzenie (ffprobe, nie log)

Eksport użytkownika `C:\GoPro\20261102-1455.mp4` (GUI: 1080p, 11M, fast). Log aplikacji twierdził
`initialized for 1920x1080`, ale:

```
stream|codec_name=hevc|profile=Main 10|width=3840|height=2160|pix_fmt=yuv420p10le|color_transfer=arib-std-b67|bit_rate=11225354|nb_frames=5648
```

**Przyczyna:** natywna DLL ma wkompilowaną rozdzielczość wyjścia 3840×2160, a ABI inicjalizacji nie przenosi docelowego rozmiaru. Komunikat logu opisywał żądanie, nie stan kodera.

Dodatkowo potwierdzono, że zainstalowana DLL (`b158f173…`) odpowiada dokładnie bieżącemu źródłu: przebudowa niezmienionego `telem_intel_native.c` tym samym toolchainem dała plik różniący się o 6 bajtów (znacznik czasu/suma kontrolna PE).

## 3. Zastosowana poprawka

Wybrano pełną naprawę natywną (skalowanie sprzętowe D3D11 Video Processor, bez pobierania klatek do CPU), a nie routing — zmiana okazała się lokalna i bezpieczna dla ścieżki 4K. Routing do Generic D3D11 (Intel QSV) dodano tylko dla konfiguracji, których Native fizycznie nie obsługuje.

### 3.1 Native DLL (`src/native/intel/d3d11_intel_pipeline/telem_intel_native.c`)

- Nowe eksporty (ABI `init_multi_ex` i `IntelNativePipelineStats` **bez zmian**):
  - `int intel_native_set_output_size(int w, int h)` — uzbraja rozmiar dla **następnej** inicjalizacji (one-shot; po `vp_init_ex` żądanie jest kasowane, więc nie przecieka do kolejnego eksportu). Walidacja: parzyste, 64 ≤ w ≤ 3840, 64 ≤ h ≤ 2160 (tylko downscale).
  - `int intel_native_get_output_size(int* w, int* h)` — aktywny rozmiar kodera.
- `OUT_W/OUT_H` (domyślnie = BASE = 3840×2160) zastępują BASE w: `cpDesc.OutputWidth/Height`, teksturach pierścienia wyjścia VP, `DestRect` strumienia wideo (0) i HUD (1), `mfx.FrameInfo` (Width/Height wyrównane do 16, CropW/CropH dokładne), nagłówku IVF (AV1), podglądzie (`intel_d3d11_vp_get_preview_frame`: wejście = powierzchnia kodera), `intel_d3d11_vp_get_output_frame` (staging z rzeczywistego desc powierzchni, UV liczone od wyrównanej wysokości).
- Ścieżka awaryjna kopiowania VP→powierzchnia kodera: przy 4K nadal `CopyResource` (bez zmian); przy innym rozmiarze `CopySubresourceRegion` z widocznym boxem (powierzchnia kodera 1920×1088).
- Kontrakt wejścia: po otwarciu pierwszego klipu `codecpar` musi mieć 3840×2160, inaczej `-23` z komunikatem (wcześniej mniejsze wejście dawało niepoprawny obraz).
- Log: `[STREAM INTEL] OUTPUT_SIZE: input=… output=… (native 1:1 | D3D11 VP GPU scaling)` oraz `[INTEL ENCODER FRAME] accepted Width/Height/CropW/CropH` z `MFXVideoENCODE_GetVideoParam`; jeśli sterownik zmieni CropW/CropH → `-43` (eksport nie startuje).
- HUD 2560×1440 jest skalowany przez VP do `OUT_W×OUT_H` (tak jak dotąd do 3840×2160), więc proporcje i pozycje wszystkich wskaźników i mapy są zachowane z konstrukcji dla wyjść 16:9.

### 3.2 Python

- `src/ffmpeg/intel_native_exporter.py`
  - bindingi ctypes dla nowych eksportów;
  - `validate_intel_native_resolution()` — wywoływane **przed** przygotowaniem HUD, live muxem i inicjalizacją kodera: wymaga, aby każde źródło miało coded size 3840×2160 (ffprobe), a wyjście było parzyste i ≤ 4K; jeśli zainstalowana DLL nie ma `intel_native_set_output_size`, każde wyjście ≠ 4K kończy się **jawnym błędem** („brak cichego eksportu 4K”);
  - `intel_native_set_output_size()` tuż przed `init_multi_ex`, a po inicjalizacji `verify_intel_native_output_size()` (porównanie z `intel_native_get_output_size`, wpis do logu eksportu `[INTEL NATIVE] encoded resolution …`).
- `src/ffmpeg/resolution_route.py` — `intel_native_supported()` i `_decide_intel()`: Native dla źródła 4K i wyjścia ≤ 4K (source/4K/1080p/720p/480p); w pozostałych przypadkach (źródło ≠ 3840×2160, portret, 5.3K/8K) → `generic` z komunikatem dla użytkownika. Nigdy CPU.
- `src/gui/qt/tabs/render_tab.py` — `_apply_native_resolution_route` obejmuje także `intel` (kolejka i eksport bezpośredni, ta sama funkcja wywoływana z `_start_render`); log `[RESOLUTION ROUTE] … hardware decode/encode stays on Intel QSV`.
- `src/gui/qt/application.py` — harness `--test-intel-export`: nowy argument `--resolution` (domyślnie `source`, czyli zachowanie jak dotąd); błąd, jeśli wartości nie ma w GUI.
- `tools/build_intel_native.py` — opcja `--ffmpeg-dll-dir`, domyślnie `runtime/intel/bin`, potem `runtime/generic/bin` (DLL FFmpeg nie leżą już w `runtime/intel/bin`).

### 3.3 Build i instalacja

- Toolchain: LLVM-MinGW 20261006 (clang 23.1.3), nagłówki FFmpeg `third_party/ffmpeg-headers` (commit `e9b3c55f`), libvpl `674d015b` — te same wersje co poprzedni build Intel (`RAPORT_INTEL_VBR_QP_20261017.md`). Pobrane do `scratch/toolchains/` (gitignored) za zgodą użytkownika.
- Nowa DLL: `runtime/intel/bin/telem_intel_native.dll`, SHA256 `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106`, 254 976 B. Źródło SHA256 `36791f97eb4599cdf189a5eb6d5e4cec23fadfea2cbb85bc48ca897db28ae521`.
- Poprzednia DLL: `runtime/intel/bin/telem_intel_native.dll.bak_before_output_size_20261109` (SHA256 `b158f173…`). GUI użytkownika (PID 19308) miał ją załadowaną — plik przemianowano (Windows pozwala), proces nie był zamykany; nowa DLL zadziała po jego restarcie.

## 4. Rzeczywisty backend dla 1080p

**Intel Native D3D11** (D3D11VA HEVC decode → D3D11 Video Processor: skalowanie 3840×2160→1920×1080 + kompozycja HUD na GPU → oneVPL HEVC Main10 VBR). Brak routingu, brak CPU. Log:

```
[INTEL_NATIVE_RESOLUTION] source=3840x2160 requested_output=1920x1080 mode=D3D11 Video Processor GPU scaling
[INTEL ENCODER FRAME] accepted Width=1920 Height=1088 CropW=1920 CropH=1080 (requested output 1920x1080)
[INTEL_NATIVE_RESOLUTION] encoder_active=1920x1080 requested=1920x1080
```

## 5. Żądana vs uzyskana rozdzielczość (ffprobe)

Dane: `C:\GoPro\2026-11-02\GX010418.MP4` (4K HEVC Main10 HLG, rotacja −180°) + `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit`.
**Uwaga (AGENTS §13):** pary kanoniczne z `BENCHMARKS.md` (`Video/GX020079.*` itd.) nie istnieją na tej maszynie. Użyto pary z rzeczywistego eksportu użytkownika (log `C:\GoPro\20261102-1455.log`) i z `RAPORT_INTEL_4K_EXPORT_PERFORMANCE_BASELINE.md`; nie zgadywano FIT.

| Test | Tryb | Żądana | Uzyskana (ffprobe) | Backend | Klatki | Profil / transfer / prymarne | Rotacja | Audio Δdur | GPMF |
|---|---|---|---|---|---|---|---|---|---|
| A | direct | 1080p | **1920×1080** | Native | 900/900 | Main 10 / arib-std-b67 / bt2020 | −180 | +7 ms | `gpmd` (włączony) |
| A | queue | 1080p | **1920×1080** | Native | 900/900 | Main 10 / HLG / bt2020 | −180 | −14 ms | — (wyłączony) |
| B | direct | source (4K) | **3840×2160** | Native | 3000/3000 | Main 10 / HLG / bt2020 | −180 | −4 ms | — |
| C | direct | 720p | **1280×720** | Native | 900/900 | Main 10 / HLG / bt2020 | −180 | −14 ms | — |
| D | direct | source | **3840×2160** (= źródło) | Native | 3000/3000 | jw. | −180 | −4 ms | — |
| Routing | direct | 5.3k | **5312×2988** | Generic D3D11 + `hevc_qsv` (GPU, `fallback_cpu=false`) | 150/150 | Main 10 / HLG / bt2020 | −180 | — | — |
| Negatywny | direct | 1080p, **stara DLL** | brak pliku | błąd przed startem kodera | 0 | — | — | — | — |

Test D jest tożsamy z B, bo źródło jest 4K (`resolution=source` → 3840×2160). Testu „source” dla materiału innego niż 4K nie wykonano (brak sparowanego FIT dla takiego klipu) — routing tej konfiguracji pokryty testem jednostkowym i testem 5.3K. Wszystkie eksporty: kod wyjścia 0, `success=True` w result JSON, pełny log w `C:\GoPro\TO\intel_res_20261109\`.

Synchronizacja A/V: start wideo i audio = 0.0 s we wszystkich plikach, różnica długości ≤ 15 ms (jedna ramka AAC). Live mux audio bez zmian (brak plików pośrednich).

### 5.1 HUD, mapa, proporcje

Klatka t=20 s z wyjścia 1080p zestawiona z klatką 4K przeskalowaną do 1080p (`sbs.png` w katalogu testów): wszystkie wskaźniki, mapa, wykresy HR/Cadence, prędkościomierz i kompas w identycznych pozycjach i proporcjach.
Różnice pikseli (RGB 8-bit po dekodowaniu, nie pre-encode): 1080p vs 4K→1080p: max_diff 102, MAE 1.887, different_pixels 1 627 886 (>16: 27 905); 720p→1080p vs 4K→1080p: max_diff 137, MAE 2.828, different_pixels 1 739 748. Są to różne rozdzielczości, skalery i bitrate — **parytet pikselowy między rozdzielczościami nie jest kryterium i nie został zadeklarowany**. Porównanie pre-encode dla 1080p: **NOT TESTED**.

### 5.2 Parytet ścieżki 4K (regresja)

Strumień wideo HEVC 4K z **nowej i starej DLL jest bitowo identyczny** (`ffmpeg -map 0:v -c copy -f md5`): AB1_old, AB3_old, AB2_new, AB4_new → `a3bfcf856bea180671dbcc93e53237d1`. Zatem dla 4K: max_diff 0, MAE 0, different_pixels 0.

## 6. VBR

### 6.1 Inicjalizacja oneVPL

Kod produkcyjny: `RateControlMethod = MFX_RATECONTROL_VBR`, HRD ON, kontrola `MFXVideoENCODE_GetVideoParam()` — **bez zmian** (VBR pozostawiony, bez CQP/CBR/ICQ). Parametry przyjęte przez sterownik są już logowane (`[INTEL VBR ACCEPTED]`, `[INTEL_ENCODER_ACCEPTED]`, „Encoder Parameters” w logu eksportu); exporter odrzuca eksport, jeśli rc ≠ 2 lub wartości odbiegają od żądanych.

| Test | GUI bitrate | rc (2=VBR) | TargetUsage | TargetKbps | MaxKbps | BufferSizeInKB | InitialDelayInKB |
|---|---|---|---|---|---|---|---|
| B/D 4K | 40M | 2 | 7 (fast) | 40000 | 50000 | 10000 | 5000 |
| A 1080p | 11M | 2 | 7 | 11000 | 13750 | 2750 | 1375 |
| C 720p | 6M | 2 | 7 | 6000 | 7500 | 1500 | 750 |
| E1 1080p | 6M | 2 | 7 | 6000 | 7500 | 1500 | 750 |
| E2 1080p | 16M | 2 | 7 | 16000 | 20000 | 4000 | 2000 |

Wartości z GUI docierają do oneVPL bez zmian (multiplier=1).

### 6.2 Zadany vs rzeczywisty bitrate (ffprobe, pakiety wideo, okna 1 s bez pierwszej/ostatniej sekundy)

| Test | Zadany | Rzeczywisty średni | min / max (1 s) | σ (1 s) |
|---|---|---|---|---|
| B 4K (3000 kl.) | 40 Mb/s | 40.96 Mb/s | 35.14 / 47.05 | 2.52 |
| A 1080p | 11 Mb/s | 11.38 Mb/s | 10.30 / 12.63 | 0.57 |
| C 720p | 6 Mb/s | 6.21 Mb/s | 5.28 / 6.82 | 0.30 |
| **E1** 1080p | **6 Mb/s** | **6.21 Mb/s** | 5.54 / 7.17 | 0.39 |
| **E2** 1080p | **16 Mb/s** | **16.53 Mb/s** | 14.17 / 17.72 | 0.74 |

E1/E2 to identyczny fragment (900 klatek od 0, ten sam projekt): bitrate rośnie 2.66× przy 2.67× wyższym celu, z naturalną zmiennością w czasie — koder reaguje na zadany bitrate. **VBR działa poprawnie; implementacja pozostawiona bez zmian.**

### 6.3 Przypadek użytkownika (11,2 Mb/s, Slice QP = 26)

Log użytkownika: GUI 1080p, **Bitrate 11M** → sterownik przyjął `target_kbps=11000, rc=2`. Wynik 11,23 Mb/s to poprawne trafienie w cel VBR, a nie objaw CQP. Jedynym błędem była rozdzielczość (4K zamiast 1080p) — naprawiona. Niski bitrate względem oryginału GoPro (53,3 Mb/s) wynika z ustawionego celu 11M, nie z kontroli bitrate.

### 6.4 Slice QP ≠ QP bloków CU

`src/qp_analyzer.analyze_qp` (bez modyfikacji) na E1 i E2: oba pliki `avg=min=max=26`, `accuracy=SLICE_ONLY`, `exact_block_qp=False`, ostrzeżenie `cu_qp_delta_enabled_flag=1: per-CU QP jest kodowane w CABAC; statystyki dotyczą bazowego SliceQpY`. Stały Slice QP 26 przy 2,66× różnicy bitrate dowodzi, że oneVPL steruje kwantyzacją przez delty CU, a 26 jest bazą z nagłówka slice. SportCamHUD już nie prezentuje tej wartości jako rzeczywistego QP (`src/qp_post_export.py`: „Rzeczywiste QP niedostępne: strumień używa cu_qp_delta …”). Wykres „Slice QP” w SportCamEvaluator (osobne repozytorium, nie modyfikowane) nie jest pomiarem rzeczywistego QP i nie może być dowodem CQP.

## 7. Wydajność Intel 4K (przed / po)

Identyczne warunki: GX010418, Fast, 40M, HEVC, 3000 klatek, `--wait-prepared`, AC, 90 s przerwy, naprzemiennie (wybór DLL przez `TELEM_INTEL_NATIVE_DLL`).

| Przebieg | DLL | Render FPS | FPS od kliknięcia |
|---|---|---|---|
| P0 | stara | 31.73 | 30.7 |
| AB1 | stara | 27.94 | 27.0 |
| AB2 | nowa | 35.54 | 34.0 |
| AB3 | stara | 24.61 | 23.8 |
| AB4 | nowa | 27.26 | 26.4 |
| **Średnia** | stara (3) / nowa (2) | **28.09 / 31.40** | 27.2 / 30.2 |

Brak regresji; bitstream identyczny (§5.2), więc różnice to szum termiczny/systemowy (rozrzut 24.6–35.5 FPS dla tego samego kodu). **Poziomu ~50 FPS (log GUI użytkownika: 52,02 FPS, pełny klip 5649 klatek) nie odtworzono w harnessie w tej sesji** — dotyczy to w równym stopniu starej DLL, więc nie jest skutkiem poprawki; prawdopodobnie stan termiczny/obciążenie po serii testów i krótsze okno (rozruch). Pierwszy przebieg B0 (13,9 FPS) pominięto — był zimny i równoległy z pytest.

Informacyjnie (nowa DLL, 900 kl.): 1080p direct 43.49, 1080p queue 50.31, 720p 52.15, 1080p 6M 49.23, 1080p 16M 35.47 Render FPS.

## 8. Testy

- Nowe: `tests/test_intel_native_resolution.py` (20 przypadków: routing Native/Generic, walidacja przed startem, stara DLL odmawia 1080p, wykrycie niezgodnego rozmiaru kodera).
- `tests/test_resolution_route.py`: usunięto `("intel","")` z listy „nigdy nie przekierowywanych” — Intel jest teraz celowo przekierowywany dla konfiguracji nieobsługiwanych przez Native.
- Zestaw `tests/test_*intel*.py` + route + resolution: **297 passed, 9 failed, 7 skipped**. Te same 9 testów **pada również z przywróconym exporterem sprzed zmiany** (pre-existing, niezwiązane): `test_intel_av1_quantizer` ×2, `test_intel_map_broker` ×2, `test_intel_queue_native_fallback_hwdownload::test_intel_fallback_records_root_cause_on_failure`, `test_intel_start_seed::test_session_seed_requires_same_credential`, `test_intel_telemetry_freeze` ×2, `test_intel_vbr_control::test_progress_does_not_display_legacy_saved_quantizer_data`.
- Rzeczywiste eksporty: patrz §5 (wszystkie kod 0, zweryfikowane ffprobe).
- Pierwszy przebieg P1 (nowa DLL 4K) zatrzymał domyślny watchdog harnessu 120 s przy ~2500/3000 klatkach (wolniejszy przebieg) — powtórzony jako AB2/AB4 z `--watchdog-seconds 900`, oba PASS.
- Harness bez `--wait-prepared` raz kliknął Start przed gotowością Lean (`Projekt nie jest gotowy… Lean`) — istniejący wyścig, bez kodowania; dalsze testy z `--wait-prepared`.

## 9. Ograniczenia i ryzyka

- Native obsługuje wyłącznie źródło 3840×2160 i wyjście ≤ 3840×2160 (downscale). Inne źródła / upscale → Generic D3D11 + Intel QSV (HEVC) z jawnym komunikatem; jeśli użytkownik wybrał kodek AV1/H.264, routing do Generic oznacza HEVC (komunikat to mówi).
- Rotacja 90/270 nie była testowana (brak materiału); źródło 4K portretowe trafia do Generic.
- Bezpośredni zapis VP na powierzchnię kodera (`DIRECT_VP_SURFACE`) kończy się na tym sterowniku `E_INVALIDARG` zarówno przed, jak i po zmianie (używana ścieżka kopiowania) — stan sprzed zadania, niezmieniony; dla nie-4K kopia regionu działa (testy A/C/E).
- `runtime/runtime_manifest.json` i pin w `tools/build_portable_release.py` wskazują `dafa1b9b…` (247 808 B) — **były nieaktualne już przed zadaniem** (zainstalowana była `b158f173…`). Nie zmieniano pinów wydania; przed kolejnym buildem portable trzeba je świadomie zaktualizować do `fcf2e445…`.
- Okno GUI użytkownika (PID 19308) nadal używa starej DLL w pamięci do czasu restartu.

## 10. Izolacja backendów

Zmiany natywne tylko w `src/native/intel/`. AMD, NVIDIA i ich DLL nie były modyfikowane; `resolution_route.decide` dla `nv` działa jak dotąd (istniejące testy NVIDIA przechodzą). Presety, HDR (HLG/BT.2020 Main10), live mux audio, pasek postępu i analiza QP po eksporcie — bez zmian.

## 11. Zmodyfikowane pliki

| Plik | Zmiana |
|---|---|
| `src/native/intel/d3d11_intel_pipeline/telem_intel_native.c` | runtime output size, walidacja wejścia, logi rozmiaru |
| `runtime/intel/bin/telem_intel_native.dll` | nowa binarka (+ backup `.bak_before_output_size_20261109`) |
| `src/ffmpeg/intel_native_exporter.py` | bindingi, walidacja przed startem, weryfikacja po init |
| `src/ffmpeg/resolution_route.py` | routing Intel |
| `src/gui/qt/tabs/render_tab.py` | routing także dla `intel` |
| `src/gui/qt/application.py` | harness `--resolution` |
| `tools/build_intel_native.py` | `--ffmpeg-dll-dir` |
| `tests/test_intel_native_resolution.py` (nowy), `tests/test_resolution_route.py` | testy |

Pliki z wcześniejszymi niezacommitowanymi zmianami użytkownika (`intel_native_exporter.py`, `render_tab.py`, `application.py`) edytowano punktowo; zmiany użytkownika zachowane. Nic nie zostało zacommitowane.

Artefakty testów (MP4, logi, JSON, skrypty `ab_4k.sh`, `matrix.sh`, `verify_mp4.py`): `C:\GoPro\TO\intel_res_20261109\` (poza repozytorium). Toolchain: `scratch/toolchains/` (gitignored).

## 12. Podsumowanie

| Kryterium | Wynik |
|---|---|
| 1080p tworzy 1920×1080 (ffprobe) | **PASS** (direct + queue) |
| 720p / 4K / Source | **PASS** |
| Brak cichego 4K przy wyborze ≠ 4K | **PASS** (stara DLL → błąd przed startem; DLL weryfikuje CropW/H) |
| Skalowanie na GPU (bez CPU) | **PASS** (D3D11 VP) |
| HUD/mapa: pozycje i proporcje | **PASS** (wizualnie) / pre-encode parity 1080p **NOT TESTED** |
| Brak regresji 4K | **PASS** (bitstream identyczny, FPS w szumie) |
| VBR aktywny, parametry GUI → oneVPL | **PASS** |
| Reakcja na dwa bitrate | **PASS** (6.21 vs 16.53 Mb/s) |
| Slice QP oddzielone od QP CU | **PASS** (SLICE_ONLY, exact_block_qp=False) |
| ~50 FPS 4K odtworzone w harnessie | **NOT PROVEN** (nie odtworzono dla starej ani nowej DLL) |
| Rotacja 90/270, źródło nie-4K w eksporcie rzeczywistym | **NOT TESTED** |
