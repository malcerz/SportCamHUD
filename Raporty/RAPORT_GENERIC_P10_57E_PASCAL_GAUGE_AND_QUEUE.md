# Raport P10.57E: zgodność wskazówki prędkościomierza NVIDIA Pascal i walidacja kolejki po P10.57D3

- **Data:** 2026-12-04
- **Stanowisko / host:** Intel Core i5-12400, Windows 11, **NVIDIA Quadro P400** (`2048 MiB` VRAM, Pascal `cc 6.1`, sterownik `582.78`, NVENC API `13.0`) + Intel UHD Graphics 730
- **Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`
- **Gałąź:** `main`
- **Środowisko Python:** `Python 3.14.7` (`py -3.14`)
- **Minimalny commit wejściowy:** `f8da54796f70d395fbf2e614c1ea3b7172eaeb44` (`f8da547`)
- **Commit źródłowy zmian (`source_commit`):** `65ffbbc60916044299c7fac9963a07ed950e014e` (`65ffbbc`)
- **Końcowy commit na `main`:** `3de074cee97ebbcd5ab3f4cd6703db26b0d06ac0` (`3de074c`)
- **Nowy hash DLL Pascal (`telem_nvenc_p400.dll`):** `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8` (`1 778 688` B)
- **Prerelease runtime Pascal:** `nvidia-native-pascal-82a5f0a4` (`telem-nvenc-p400-win-x64.zip`, `isPrerelease=true`, nieoznaczony jako `latest`)
- **Status końcowy:** **PASS**

---

## 1. Przygotowanie, backup danych użytkownika i synchronizacja runtime

1. Wykonano kopię zapasową danych użytkownika przed rozpoczęciem prac: `def_layout.json`, `presets/cycling_dashboard_v1..v10.json`, `%APPDATA%\SportCamHUD` (`app_preferences.json`, `export_queue.json`), `%LOCALAPPDATA%\SportCamHUD\session` oraz poprzedniej DLL `runtime/nvidia/bin/telem_nvenc_p400.dll` (`6adff5fe`). Po zakończeniu wszystkich prac porównanie SHA-256 wykazało **`0` różnic** w plikach użytkownika (`def_layout.json`, presety, preferencje, kolejka i sesja pozostały nienaruszone).
2. Wykonano `git fetch origin` i aktualizację `main` przez fast-forward (`97646ae` → `f8da54796f70d395fbf2e614c1ea3b7172eaeb44`) bez użycia `git reset --hard` ani `git clean`.
3. Zsynchronizowano wymagane biblioteki runtime zgodnie z `runtime/runtime_manifest.json` poleceniem `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app`:
   - pobrano zaktualizowaną lokalną DLL NVIDIA Modern `runtime/nvidia/bin/telem_nvenc_native.dll` (`c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a`);
   - potwierdzono obecność poprzedniej DLL Pascal `telem_nvenc_p400.dll` (`6adff5fede5d97edad954f2cc1dc0fb4fb2e2b9d74d768ad6592bba3c42febda`) i wynik `provision: OK`.
4. Przeanalizowano poprawkę NVIDIA Modern z commita `77e8ce00794aac7782ed73c251525bc55ee92126` (P10.57D), bindingi Python z commita `0f28685` (P10.57D: `upload_gauge_needle_styles_to_native` w `src/ffmpeg/nvidia_native_exporter.py` i `nvidia_native_preview.py`, deklaracja ctypes `telem_nvenc_set_gauge_needle_style` w `src/ffmpeg/nvidia_config.py`) oraz zmiany kolejki z commita `f8da547` (P10.57D3).

---

## 2. Identyfikacja problemu i przeniesienie poprawki wskazówki do Pascal

### 2.1. Stan przed naprawą (`telem_nvenc_p400.dll` `6adff5fe`)
- `telem_nvenc_p400.dll` (`6adff5fe`) nie eksportowała funkcji `telem_nvenc_set_gauge_needle_style` (`hasattr == False`), przez co istniejące bindingi Python z P10.57D logowały ostrzeżenie:
  `[NVIDIA GAUGE] DLL lacks telem_nvenc_set_gauge_needle_style: speed gauge needle tip/centre marker differ from the preview`.
- Klasa `GaugeIndicator` w `native/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.cpp` zawsze rysowała ostry trójkąt bez poszerzenia końcówki (`needle_tip_width`) i bez kompensacji konturu AA (`0.6 px`), a także bez centralnej kropki osi (`show_marker`).

### 2.2. Zmiany w kanonicznych źródłach Pascal (`native/d3d11_nvenc_pipeline`)
Przeniesiono wyłącznie poprawkę stylu wskazówki z commita `77e8ce0` oraz metodę `SetPilNeedleStyle` i jej rasteryzację w `GaugeIndicator::RenderSpeedRef`:
- `native/d3d11_nvenc_pipeline/include/telem_nvenc_api.h`: dodano addytywny eksport `telem_nvenc_set_gauge_needle_style(HTelemNvenc handle, const char* indicator_key, float tip_width_px, float marker_radius_px, uint32_t marker_argb)`.
- `native/d3d11_nvenc_pipeline/src/telem_nvenc_native.cpp`: wyeksportowano `telem_nvenc_set_gauge_needle_style`.
- `native/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.h` i `.cpp`: dodano mapę `m_gauge_needle_styles`, metodę `SetGaugeNeedleStyle(...)` oraz przekazanie stylu do `GaugeIndicator::SetPilNeedleStyle(...)` w `SetIndicators()` dla `TELEM_IND_GAUGE`.
- `native/d3d11_nvenc_pipeline/src/indicators/gauge_indicator.h` i `.cpp`: dodano `SetPilNeedleStyle(...)`, kompensację konturu AA `grow = 0.6f` (gdy opt-in), trapezową końcówkę dla `m_pil_tip_w > 0`, rysowanie centralnej kropki z szarą obwódką `1 px` (także dla braku wartości `--`) oraz zwalnianie `m_pMarkerBrush` i `m_pMarkerEdgeBrush` w `DiscardDeviceResources()`.

Nie przeniesiono transportu NUT, zmian pierścienia P7 z Modern, obsługi P6/P7 ani AV1. Zachowano 648-bajtowy układ ABI `TelemFrameState`, HEVC Main10 i SDR, transport `raw + setts`, PTS/DTS, VBR, LIVE MUX, kompozytor kolorystyczny `color_caps=0xDF` oraz wsparcie dla GPU 2 GB VRAM.

### 2.3. Kompilacja i weryfikacja ABI / PE
- **Toolchain:** `llvm-mingw-20261006-ucrt-x86_64` (`clang++ 23.1.3`), flagi `-O2 -msse4.1 -std=c++17 -DTELEM_NVENC_BUILD_DLL -DNVENCAPI_MINOR_VERSION=0` (NVENC API **13.0**), linkowanie `-Wl,--no-insert-timestamp,--image-base,0x180000000`.
- **Wynikowa DLL:** `runtime/nvidia/bin/telem_nvenc_p400.dll`, rozmiar `1 778 688` B, SHA-256 `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8`.
- **Inspekcja PE (`llvm-objdump -p`):** te same 19 importów systemowych/UCRT bez nowych zależności zewnętrznych; 32 eksporty (31 dotychczasowych + `telem_nvenc_set_gauge_needle_style`).
- **Weryfikacja ABI w runtime:** `telem_nvenc_get_color_caps() == 0xDF`, brak `telem_nvenc_get_stream_caps`, `TelemFrameState` Pascal = `648 B`.

---

## 3. Wyniki porównania licznika (Pillow vs NVIDIA Native Pascal vs Generic D3D11)

Porównanie wykonano na kanwie `3840×2160` z konfiguracją `speed_text` z `def_layout.json` (`needle_width=2`, `needle_tip_width=1`, `marker_size=7`, `marker_color=#FF0000`, `needle_color=#ff0004`, skala `0..40 km/h`, `start_angle=180`, `sweep_angle=180`), zarówno dla `show_marker=true`, jak i `show_marker=false`, dla prędkości `0.0`, `10.0`, `20.0`, `22.8`, `30.0`, `40.0` km/h oraz `None` (`--`). Ścieżka produkcyjna Generic D3D11 (`telem_d3d11_generic.dll`) wykorzystuje warstwę HUD z Pillow (`compose_overlay`) w kompozytorze shaderowym D3D11 (`tg_debug_composite_still rc=0`), a jej wynik dla eksportu 4K zweryfikowano dodatkowo na klatce 30 wspólnej kolejki.

| Konfiguracja / Prędkość | Metryka | Pillow (referencja / Generic D3D11 HUD) | Pascal PRZED (`6adff5fe`) | Pascal PO (`82a5f0a4`) |
|---|---|---:|---:|---:|
| **`show_marker=true`, `0.0 km/h`** | Kropka osi (`px`) / kolor środka | `118` / `[255,0,0,255]` | `0` / `[0,0,0,0]` | **`119`** / `[255,0,0,255]` |
| | Wskazówka (`px`) / zasięg `r_in..r_out` | `2295` / `32.0..259.0` | `1274` / `33.0..246.0` | **`2240`** / **`32.0..259.0`** |
| | Szer. podstawa / środek / końcówka (`px`) | `13.0` / `11.0` / `7.0` | `11.0` / `5.0` / `0.0` | **`13.0`** / **`11.0`** / **`7.0`** |
| | Błąd kąta / offset osi | `-0.0022°` / `0.0052 px` | `-0.0208°` / `0.0385 px` | **`-0.0195°`** / **`0.0455 px`** |
| **`show_marker=true`, `22.8 km/h`** | Kropka osi (`px`) / wskazówka (`px`) | `118` / `1949` | `0` / `1019` | **`119`** / **`1905`** |
| | Szer. podstawa / końcówka (`px`) | `13.37` / `7.29` | `11.63` / `0.0` | **`12.61`** / **`7.29`** |
| | Błąd kąta / offset osi | `+0.0422°` / `0.1030 px` | `+0.0967°` / `0.1799 px` | **`+0.0659°`** / **`0.1611 px`** |
| **`show_marker=true`, `40.0 km/h`** | Kropka osi (`px`) / wskazówka (`px`) | `118` / `2292` | `0` / `1277` | **`119`** / **`2249`** |
| | Szer. podstawa / końcówka (`px`) | `13.0` / `7.0` | `11.0` / `0.0` | **`13.0`** / **`7.0`** |
| **`show_marker=true`, `--` (`None`)** | Kropka osi (`px`) / wskazówka (`px`) | `118` / `0` | `0` / `0` | **`119`** / **`0`** |
| **`show_marker=false`, `20.0 km/h`** | Kropka osi (`px`) / wskazówka (`px`) | `0` / `2285` | `0` / `1280` | **`0`** / **`2242`** |
| | Szer. podstawa / końcówka (`px`) | `13.0` / `7.0` | `11.0` / `0.0` | **`13.0`** / **`7.0`** |

- Kolor wskazówki (`needle_color=#ff0004`): średnia RGBA `[250..253, 0, 4, 253..254]` w Pillow vs `[249..253, 0, 4, 253..254]` w Pascal PO.
- Zasięg promieniowy po naprawie dla wszystkich prędkości `0..40 km/h` pokrywa się z Pillow (`31.56..32.0` do `258.8..259.34 px`), a odchylenie osi mieści się w `0.018..0.161 px`.

### 3.1. Krótki eksport 4K HLG HEVC Main10 z nową DLL i aktywnym HUD
- Materiał: `D:\GoPro\Testy\TeleM\Video\GX020079.MP4` (`3840×2160`, 60 klatek, `hevc_main10`, `P3`, `40M` VBR, `def_layout.json`, podgląd GPU ON, bez pliku FIT / GPMF-only), harness `tools/nvidia_short_real_export.py`.
- Wynik eksportu: `exit=0`, `frames=60`, `wall=1.39 s` (`43.0 FPS` pipeline, `22.6 FPS` efektywnie), szczyt VRAM procesu potoku `686.4 MB`, `mean_qp=28.42` (`I=1, P=59, B=0`), `avg_bitrate=49.56 Mbps`, `actual_adapter="NVIDIA Quadro P400"`.
- Weryfikacja `ffprobe` i pełnego dekodowania `ffmpeg -v error -xerror -i ... -f null -`: `decode_rc=0`, strumień wideo `hevc Main 10` `yuv420p10le` `3840×2160`, `pc / bt2020nc / arib-std-b67 / bt2020`, `rotation=-180`, `60/60` pakietów z ściśle monotonicznymi `DTS == PTS` (`0..59059`, krok `1001`, baza `1/30000`); strumień audio `aac LC` `48000 Hz stereo` (`94` pakiety, `a_dts_mono=True`), `0` pośrednich plików audio (LIVE MUX).
- Inspekcja wizualna wycinków z eksportu 4K (`speedo_crop.png` dla `GX020079.MP4` oraz porównanie klatki 30 między `out_1.mp4` Pascal i `out_1_001.mp4` Generic D3D11 z `GX010409.MP4`) potwierdziła identyczny kształt trapezowej wskazówki z cieniem oraz centralną czerwoną kropkę z szarą obwódką.

---

## 4. Walidacja kolejki po P10.57D3 (kanoniczny harness `tools/queue_restart_harness.py`)

Testy przeprowadzono bez otwartego MPV ani innych aplikacji obciążających 2 GB VRAM na Quadro P400.

### 4.1. Kolejka mieszana 3 zadań (Pascal 60 kl. → Generic D3D11 60 kl. → Pascal 60 kl.)
Materiał: `D:\GoPro\2026-10-29\GX010409.MP4` + `2026-10-29_14-54-16.fit`, `def_layout.json`, `hevc_main10`, `P1`, `40M`, podgląd GPU ON (`--preview`), start od klatki `0`, `60` klatek na zadanie.

| Zadanie | Backend / Adapter / Enkoder | Próba | Status | FPS | Wynik pliku |
|---|---|---|---|---:|---|
| 1 (`6a0db229`) | NVIDIA Native Pascal (`NVIDIA Quadro P400`, `nv`) | `1` | `done` | `54.38` | `out_1.mp4` (`exists=true`) |
| 2 (`c720bdab`) | Generic D3D11 (`NVIDIA Quadro P400`, `hevc_nvenc`) | `1` | `done` | `18.65` | `out_1_001.mp4` (`exists=true`) |
| 3 (`897fce3f`) | NVIDIA Native Pascal (`NVIDIA Quadro P400`, `nv`) | `1` | `done` | `60.23` | `out_1_002.mp4` (`exists=true`) |

- Ślad cyklu życia w logu: `[QUEUE PICK JOB]` = **3**, `[QUEUE DISPATCH]` = **3**, `[RENDER WORKER START]` = **3**, `[RENDER DONE]` = **3**, `[QUEUE SLOT RELEASED]` (`cause=host_released`) = **3**, `[QUEUE DRAINED]` = **1** (`series_completed=True`).
- Brak błędów `Render start rejected (busy)` (`0`), brak zawieszonej nakładki `HUD_PREPARING` / `Przygotowanie mapy` (`0`), statystyki kolejki: `{"total": 3, "queued": 0, "running": 0, "done": 3, "error": 0, "cancelled": 0, "interrupted": 0}` (`"Kolejka: 3 zadań, 3 ukończone"`), `partials_locked=[]`, `0` pozostałych procesów `SportCam*` / `ffmpeg*` / `ffprobe*` / `mpv*`.

### 4.2. Test STOP i Retry krótkiego zadania (`300` klatek, Pascal)
1. **STOP (`--cancel-after 3.5`):** zadanie `63b7e2f5` (`attempt=1`) przeszło w stan `cancelled` (`error="Anulowano"`), slot został zwolniony (`cause=host_released`), plik częściowy `.tmp.mp4` nie był zablokowany (`partials_locked=[]`), statystyka `"Kolejka: 1 zadań, 1 anulowane"`.
2. **Retry (`--requeue`):** to samo zadanie uruchomione ponownie jako `attempt=2` ukończyło się statusem `done` (`fps=65.10`, `mean_qp=23.79`, `out_1.mp4` `exists=true`, `"Kolejka: 1 zadań, 1 ukończone"`).

### 4.3. Zachowanie kolejki podczas zamykania aplikacji i wykryty błąd przy anulowaniu zamknięcia
- **Wykryty błąd w `MainWindow.closeEvent` (`src/gui/qt/main_window.py`):** po zmianie P10.57D3 metoda `closeEvent()` wywoływała `export_queue.pause()` na początku zamykania, ale gdy zamknięcie zostało odroczone/anulowane przez którykolwiek z warunków `event.ignore(); return` (np. `preparation.is_busy()`, `preview_viewport_prefetch.stop()`, żywy `preview_worker`, nieudany `shutdown_playback()` lub timeout `cancel_render_and_wait()`), aktywna kolejka pozostawała wstrzymana (`is_paused=True`, `is_running=False`).
- **Zastosowana poprawka (`65ffbbc`):** zapamiętanie `queue_was_running = export_queue.is_running` przed `export_queue.pause()` oraz przywrócenie kolejki przez `export_queue.start()` w bloku `finally:` wyłącznie wtedy, gdy `not event.isAccepted()` i `queue_was_running` było `True`. Kolejka ręcznie wstrzymana przed próbą zamknięcia pozostaje wstrzymana.
- **Weryfikacja zamykania:**
  - przy aktywnym eksporcie kolejki (`win.close()` zaakceptowane): zadanie 1 anulowane (`cancelled`), zadanie 2 nie zostało uruchomione (`queued`), `export_queue._stopped=True`, `is_paused=True`, `0` procesów potomnych;
  - przy odroczonym/anulowanym zamknięciu (`event.ignore()`): dla uruchomionej kolejki `is_paused=False, is_running=True`, dla uprzednio wstrzymanej `is_paused=True, is_running=False`.

---

## 5. Testy jednostkowe i publikacja

1. **Testy jednostkowe (wybrane zestawy, bez pełnego `pytest` i bez benchmarków):**
   - `tests/test_nvidia_dll_selector.py` (zaktualizowano `PASCAL_P400_SHA256` na `82a5f0a4...`), `tests/test_nvidia_telemetry_abi.py`, `tests/test_p10_54l2_nvidia_color.py`, `tests/test_p10_57d_queue_hud_prep_and_gauge.py`, `tests/test_p10_57d3_queue_race.py`, `tests/test_p10_57e_pascal_gauge_and_close_queue.py`, `tests/test_runtime_release_provisioning.py`: **95 passed in 2.45s**.
2. **Publikacja i weryfikacja manifestu:**
   - Utworzono prerelease GitHub `nvidia-native-pascal-82a5f0a4` z assetem `telem-nvenc-p400-win-x64.zip` (`source_commit=65ffbbc60916044299c7fac9963a07ed950e014e`, bez flagi `latest`).
   - Pobrano publicznie opublikowany pakiet z `https://github.com/malcerz/SportCamHUD/releases/download/nvidia-native-pascal-82a5f0a4/telem-nvenc-p400-win-x64.zip` i potwierdzono SHA-256 `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8` oraz rozmiar `1 778 688` B.
   - Zaktualizowano `runtime/runtime_manifest.json`, zweryfikowano pobranie przez `provision_runtime.py --vendors nvidia` oraz `provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` (`provision: OK`), a następnie wykonano push na `origin/main` (`3de074cee97ebbcd5ab3f4cd6703db26b0d06ac0`).
   - Nie przebudowywano DLL Modern (`c7ca0ec8`), AMD, Intel ani Generic; nie budowano EXE ani Portable ZIP.
