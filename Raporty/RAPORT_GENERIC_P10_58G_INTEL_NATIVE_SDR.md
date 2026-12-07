# RAPORT P10.58G: Pełna obsługa SDR w Intel Native (NV12 / P010 BT.709), podgląd GPU i jawny routing fallbackowy

Data: 2026-12-07
Gałąź: `main`
Minimalny commit bazowy: `f3d98c85d4ed9847ce1111434a4cf7b983a4b7b8`
Końcowy commit: `a6a08c8b0ff63870ebd8275cadb3462ecf0105a3`
Środowisko: Windows, Intel Iris Xe (`0x8086:0x46a8`), Python `3.14.x`, kopia zapasowa danych użytkownika i oryginalnego DLL w `<katalog backupu>`

---

## 1. Podsumowanie wykonawcze

W ramach zadania P10.58G usunięto braki obsługi SDR w silniku Intel Native:
- Rozszerzono `telem_intel_native.c` o dedykowany pipeline pixel shaderowy D3D11 dla SDR BT.709 (Full Range oraz Limited Range), obsługujący powierzchnie `NV12` (8-bit HEVC Main) i `P010` (10-bit HEVC Main10), konwersje `8↔10` bit, rotacje `0°` / `180°` obrazu i HUD, bezpośredni podgląd GPU BT.709→sRGB bez tone mappingu HLG oraz addytywne ABI kolorystyczne (`ColorCaps = 0x000000FF`).
- Dodano wspólną warstwę walidacji i planowania kolorów ([intel_color.py](src/ffmpeg/intel_color.py)) oraz rozbudowano routing ([resolution_route.py](src/ffmpeg/resolution_route.py), [command_builder.py](src/ffmpeg/command_builder.py), [streaming.py](src/ffmpeg/streaming.py)), kierując nieobsługiwane konfiguracje (np. wycięcia A/B, niestandardowe rozdzielczości, starsze DLL bez nowych flag ABI) jawnie do Generic D3D11 z `hevc_qsv`, albo zwracając czytelny błąd PL/EN przy braku poprawnej ścieżki.
- Zabezpieczono starszy fallback FFmpeg QSV przed odwróceniem obrazu przy rotacji `180°` oraz przed błędnym tagowaniem 10-bit SDR jako HLG BT.2020.
- Naprawiono preload `load_generic_dll()` przed importem PySide6 w [tools/queue_restart_harness.py](tools/queue_restart_harness.py).
- Opublikowano nową DLL Intel Native na GitHub Releases bez oznaczania jako `latest` (tag `intel-native-p10-58g-sdr`), potwierdzono SHA-256 po publicznym pobraniu bez uwierzytelnienia oraz zaktualizowano `runtime/runtime_manifest.json` i `tools/intel_native_build_pins.json`.

---

## 2. Architektura nowej ścieżki

### 2.1 Natywny pipeline D3D11 / oneVPL (`telem_intel_native.c`)
- **Rozdzielenie głębi bitowej od przestrzeni kolorów i transferu**:
  - HEVC 8-bit SDR: dekodowanie D3D11VA `NV12`, kompozycja w shaderze i wyjście `NV12`, profil oneVPL `Main`, VSI BT.709 `(1, 1, 1)` + flaga zakresu Full (`pc`) lub Limited (`tv`).
  - HEVC Main10 SDR: dekodowanie D3D11VA `NV12` lub `P010`, konwersja 8↔10 bit w shaderze D3D11, wyjście `P010`, profil oneVPL `Main 10`, VSI BT.709 `(1, 1, 1)` z odpowiednim zakresem.
  - HEVC Main10 HLG (regresja): zachowana dotychczasowa ścieżka `DXGI_COLOR_SPACE_YCBCR_STUDIO_GHLG_TOPLEFT_P2020` i VUI `(9, 18, 9)` bez zbędnych modyfikacji.
- **Kompozycja HUD i orientacja (`kSdrVsHlsl`, `kSdrCompHlsl`: `PS_Y`, `PS_UV`)**:
  - Kompilacja shaderów przez dynamicznie ładowane `d3dcompiler_47.dll`.
  - Kompozycja premultiplied/straight alpha HUD (BGRA) bezpośrednio w domenie YUV BT.709 z dokładnością zgodną z obliczeniami referencyjnymi NumPy (również dla rotacji `180°`, gdzie obraz i współrzędne próbkowania zachowują spójną orientację).
  - Kontrakt dekodera bez kopiowania GPU→CPU (`[2A DECODER CONTRACT] Bind=0x208`, tj. `D3D11_BIND_DECODER | D3D11_BIND_SHADER_RESOURCE`, `decode_to_vp_gpu_copies=0`, `decode_to_vp_cpu_copies=0`). Ponieważ powierzchnie wejściowe enkodera (`Format=103/104 Bind=0x208`) nie mają flagi `D3D11_BIND_RENDER_TARGET`, shader renderuje do pośredniej tekstury GPU `pSdrOutTex`, po czym następuje szybkie GPU `CopyResource` (`~0.294 ms/kl.`, `vp_to_encoder_cpu_copies=0`).
- **Podgląd GPU bez tone mappingu HLG (`kSdrPreviewPsHlsl`: `PS_PV_SDR`)**:
  - Konwersja BT.709 Full/Limited (z `NV12`/`P010` + nałożonego HUD) bezpośrednio na sRGB BGRA na GPU z odczytem `intel_native_get_preview_bgra` bez zbędnych konwersji po stronie CPU.
- **Addytywne ABI (`ColorCaps = 0x000000FF`)**:
  - `intel_native_get_color_caps` — wykrywanie możliwości załadowanej DLL (starsze DLL bez tej funkcji zwracają brak wsparcia i nie są traktowane jako obsługujące tryby SDR).
  - `intel_native_set_color_config` / `intel_native_get_color_info` — jawna konfiguracja i odczyt zastosowanych parametrów przestrzeni barw, transferu, zakresu i formatu powierzchni.
  - `intel_native_get_preview_bgra` — odczyt klatki podglądu wyrenderowanej na GPU w BT.709→sRGB.
  - `intel_native_sdr_test_composite` — punkt wejścia dla syntetycznych testów YUV pre-encode przed enkoderem.

### 2.2 Warstwa Pythona: walidacja, routing, fallback i GUI
- **`src/ffmpeg/intel_color.py`**: klasyfikacja źródła (`KIND_SDR8`, `KIND_SDR10`, `KIND_HLG`), detekcja ABI DLL, `plan_intel_native_color`, `can_generic_d3d11_handle_intel`, `verify_intel_color_applied`. Niedopuszczalne jest oznaczanie materiału SDR jako HLG.
- **`src/ffmpeg/intel_preview.py`**: obsługa parametru `full_range=False` w `p010_preview_bgra` dla poprawności podglądu BT.709 Full/Limited.
- **`src/ffmpeg/intel_native_exporter.py`**: powiązanie nowego ABI C, włączenie `hevc_sdr`, wymuszenie walidacji `plan_intel_native_color` + `verify_intel_color_applied`, kierowanie podglądu SDR przez `intel_native_get_preview_bgra` oraz raportowanie pól `actual_backend`, `actual_encoder`, `actual_surface_format`, `color_info`.
- **`src/ffmpeg/resolution_route.py`**: dodano `hevc_sdr` do `GENERIC_INTEL_CODECS`; rozszerzono `decide` o ocenę `clips`, `cut_regions` i `color_caps` — nieobsługiwane konfiguracje (np. wycięcia A/B, rozdzielczość inna niż 4K, upscaling, stara DLL `caps=0`) są kierowane jawnie do `generic`, a przy braku ścieżki zwracany jest czytelny błąd PL/EN.
- **`src/ffmpeg/command_builder.py` oraz `src/ffmpeg/streaming.py`**: usunięto sztywne przekierowanie `hevc_sdr` do starego FFmpeg QSV; dodano wspólną walidację przed eksportem z jawnym fallbackiem `Intel Native -> Generic D3D11`; w starszym fallbacku FFmpeg QSV zabezpieczono orientację (`-noautorotate` + `vflip,hflip`/`transpose` po `hwdownload`, gdy nie jest aktywny `intel_cpu_software_decode`) oraz zablokowano nadawanie tagów HLG (`bt2020/arib-std-b67`) i `tonemap=mobius` dla `p010le` SDR.
- **`src/gui/qt/tabs/render_tab.py` oraz `src/gui/qt/_mixins/render_mixin.py`**: aktualizacja opisów trybów SDR/HLG w UI, uwzględnianie `cut_regions` i właściwości barwnych w `_apply_native_resolution_route`, propagacja `generic_adapter="intel"` i przenoszenie rzeczywistego backendu/powodu fallbacku do statystyk i GUI (`requested_backend`, `actual_backend`, `actual_encoder`, `actual_adapter`, `fallback_reason`, `actual_surface_format`, `color_info`).
- **`tools/queue_restart_harness.py`**: naprawiono brakujący preload `load_generic_dll()` przed importem PySide6 zgodnie z kontraktem produkcyjnego launchera, zapewniono unikalne nazwy `out_{N}.mp4` oraz dodano flagi `--intel-codec`, `--generic-adapter` i `--cut`.

---

## 3. Wyniki testów pre-encode (YUV vs NumPy) oraz testów jednostkowych

### 3.1 Syntetyczne testy pre-encode GPU (`test_intel_sdr_preencode.py`)
Sprawdzono wszystkie 16 kombinacji konfiguracji SDR dla rotacji `0°` oraz `180°` (poziomy czerni, bieli, chrominancję, kolory HUD i częściową przezroczystość) oraz regresję HLG Main10, porównując wyjście z obliczeniami referencyjnymi NumPy:
- Zgłoszone możliwości DLL: `ColorCaps = 0x000000FF`
- Przebadane profile:
  - `SDR_8_FULL` (`0°`, `180°`)
  - `SDR_8_LIMITED` (`0°`, `180°`)
  - `SDR_8_TO_10_FULL` (`0°`, `180°`)
  - `SDR_8_TO_10_LIMITED` (`0°`, `180°`)
  - `SDR_10_TO_8_FULL` (`0°`, `180°`)
  - `SDR_10_TO_8_LIMITED` (`0°`, `180°`)
  - `SDR_10_TO_10_FULL` (`0°`, `180°`)
  - `SDR_10_TO_10_LIMITED` (`0°`, `180°`)
- Wynik wszystkich 16 wariantów SDR: `max_diff(Y=0, U=0, V=0)`, błąd podglądu GPU `pv_MAE = 0.000` (`max = 0..1`).
- Regresja `HLG_MAIN10_REGRESSION`: **PASS** (`Command exited with code 0`).

### 3.2 Ukierunkowane testy `pytest`
Po zakończeniu wszystkich edycji kodu uruchomiono ukierunkowany zestaw testów (`tests/test_p10_58g_intel_sdr.py`, `tests/test_resolution_route.py`, `tests/test_intel_native_resolution.py`, `tests/test_intel_preview_color.py`, `tests/test_intel_codec_capability_filter.py`, `tests/test_intel_queue_native_fallback_hwdownload.py`, `tests/test_export_orientation.py`, `tests/test_etap5d_real_gui_regressions.py`, `tests/test_intel_native_8a.py`):
- Wynik: **`104 passed, 1 skipped` w `7.33s`**.

---

## 4. Wyniki rzeczywistych eksportów 4K (VBR 40 Mb/s, aktywny HUD, podgląd GPU ON)

Wszystkie eksporty testowe wykonano kanonicznym harness-em projektu w 4K przy docelowym VBR `40 Mb/s`, aktywnym HUD, włączonym podglądzie GPU i pomiarze poboru mocy przez Level Zero. Zanonimizowano wszystkie nazwy i ścieżki materiałów źródłowych.

| # | Scenariusz (zanonimizowany materiał) | Liczba kl. | Rzeczywisty backend / enkoder | Powierzchnia | Fallback | Profil / PixFmt | Metadane kolorów (C/T/M/R) | Rotacja | Bitrate | FPS | GPU / CPU kopie (dec→vp / enc) | Podgląd GPU `pv_mae` (vs odwróc.) | Zakres YUV (`min / p01 / med / p99 / max`) | Moc (avg / max) i energia | Dekodowanie i A/V sync (`dec_rc`, `av_diff`, `dts_mono`) |
|---|---|---:|---|---|---|---|---|---:|---:|---:|---|---:|---|---|---|
| 1 | Próbka 8-bit SDR Full, rot. `-180°` (HEVC 8-bit) | 120 | `intel_native` (`onevpl_hevc_sdr`) | `NV12` | `none` | `Main` / `yuvj420p` | `bt709/bt709/bt709/pc` | `-180°` | `42.79 Mb/s` | `13.31` | `dec_gpu=0`, `dec_cpu=0`, `enc_gpu=120` | `3.195` (`49.808`) | `0 / 4 / 34 / 190 / 255` | `13.82 W / 15.85 W`, `0.0467 Wh` | `dec_rc=0`, `av_diff=0.0s`, `dts_mono=True` |
| 2 | Próbka 8-bit SDR Full, rot. `-180°` (HEVC Main10 SDR) | 120 | `intel_native` (`onevpl_hevc`) | `P010` | `none` | `Main 10` / `yuv420p10le` | `bt709/bt709/bt709/pc` | `-180°` | `42.54 Mb/s` | `12.68` | `dec_gpu=0`, `dec_cpu=0`, `enc_gpu=120` | `3.125` (`49.935`) | `0 / 16 / 135 / 760 / 1023` | `13.83 W / 15.89 W`, `0.0486 Wh` | `dec_rc=0`, `av_diff=0.0s`, `dts_mono=True` |
| 3 | Próbka 8-bit SDR Limited, rot. `-180°` (HEVC 8-bit) | 120 | `intel_native` (`onevpl_hevc_sdr`) | `NV12` | `none` | `Main` / `yuv420p` | `bt709/bt709/bt709/tv` | `-180°` | `40.47 Mb/s` | `12.20` | `dec_gpu=0`, `dec_cpu=0`, `enc_gpu=120` | `3.406` (`54.517`) | `14 / 20 / 83 / 215 / 255` | `13.32 W / 14.95 W`, `0.0469 Wh` | `dec_rc=0`, `av_diff=0.0s`, `dts_mono=True` |
| 4 | Próbka 10-bit SDR Limited, rot. `-180°` (HEVC Main10 SDR)* | 120 | `intel_native` (`onevpl_hevc`) | `P010` | `none` | `Main 10` / `yuv420p10le` | `bt709/bt709/bt709/tv` | `-180°` | `35.88 Mb/s` | `13.94` | `dec_gpu=0`, `dec_cpu=0`, `enc_gpu=120` | `3.299` (`38.557`) | `9 / 82 / 312 / 823 / 970` | `13.70 W / 15.47 W`, `0.0406 Wh` | `dec_rc=0`, `av_diff=0.0s`, `dts_mono=True` |
| 5 | Próbka HLG Main10, rot. `-180°` (regresja HLG) | 120 | `intel_native` (`onevpl_hevc`) | `P010` | `none` | `Main 10` / `yuv420p10le` | `bt2020/arib-std-b67/bt2020nc/pc` | `-180°` | `38.42 Mb/s` | `8.73` | `dec_gpu=0`, `dec_cpu=0`, `enc_gpu=120` | `15.145` (`62.655`) | `0 / 51 / 384 / 860 / 1023` | `11.80 W / 12.81 W`, `0.0599 Wh` | `dec_rc=0`, `av_diff=0.0s`, `dts_mono=True` |
| 6 | Próbka 8-bit SDR Full, rot. `-180°` (Generic D3D11 ref.) | 120 | `generic_d3d11` (`hevc_qsv`) | — | `none` | `Main` / `yuvj420p` | `bt709/bt709/bt709/pc` | `-180°` | `42.61 Mb/s` | `10.28` | — | `3.492` (`50.218`) | `0 / 3 / 33 / 224 / 255` | `14.68 W / 16.74 W`, `0.0640 Wh` | `dec_rc=0`, `av_diff=0.0s`, `dts_mono=True` |
| 7 | Próbka 8-bit SDR Full, rot. `0°` (krótki test) | 60 | `intel_native` (`onevpl_hevc_sdr`) | `NV12` | `none` | `Main` / `yuvj420p` | `bt709/bt709/bt709/pc` | `None` | `43.75 Mb/s` | `13.49` | `enc_gpu=60` | `3.219` (`49.821`) | `0 / 4 / 33 / 186 / 255` | `15.21 W / 18.47 W`, `0.0257 Wh` | `dec_rc=0`, `av_diff=0.0s`, `dts_mono=True` |

*\*Adnotacja do eksportu #4*: Oryginalny plik 10-bit SDR Limited o rozmiarze ~15 GB udostępniany po SMB powodował przekroczenie limitu czasu >600 s podczas skanowania telemetrii w `dji_worker`. Eksport #4 wykonano na 10-sekundowym bezstratnym segmencie `-c copy` z tego samego źródła z oryginalnym plikiem telemetrii FIT.

### 4.1 Zgodność podglądu GPU, orientacja, telemetria HUD i SmartSync
- **Zgodność podglądu z eksportem**: dla wszystkich eksportów SDR (Full i Limited, 8-bit i Main10 SDR) zmierzone `pv_mae` względem zdekodowanych klatek wynosiło **`3.125–3.492`**, podczas gdy wariant odwrócony o `180°` dawał błąd **`38.557–54.517`** — jednoznacznie potwierdzając zgodną orientację obrazu i HUD oraz brak błędnej konwersji HLG→sRGB. Dla regresji HLG #5 wyższa różnica `15.145` względem naiwnego skalowania FFmpeg wynika z obecności krzywej HLG OOTF na wyjściu podglądu (przy braku błędu orientacji: wariant odwrócony miał `62.655`).
- **HUD i SmartSync**: potwierdzono widoczność i poprawne wartości wskaźników na wyjściu (`exposure_text` `1/50`, `iso_text` `981`, `lean_indicator` `-15.6°`), a mechanizm `SmartSync` (`_run_smartsync()`) wyznaczył offset `offset_s = 8.415` (`status = "OK"`, `confidence = 1.0`, `confidence_level = "high"`, `method = "smartsync_imu"`).
- **Audio i VBR**: w każdym z 7 przypadków `av_diff = 0.0s`, monotoniczne `dts_mono = True`, pełne dekodowanie bez błędów (`dec_rc = 0`), bez wydzielania audio do plików pośrednich (LIVE MUX).

---

## 5. Kolejka eksportów oraz wycięcia A/B

### 5.1 Kolejka 3 zadań po 60 klatek (`tools/queue_restart_harness.py`)
Wykonano serię 3 zadań w jednej kolejce (`Intel Native SDR 8-bit`, `Intel Native Main10 SDR`, `Generic D3D11`):
- Wynik: **`3/3 done`**, `error = 0`, `busy_lines = []`, `double_lines = []`, `partials_locked = []`, łączny czas `70.1s`.
- Rzeczywiste backendy w logach:
  - Zadanie 1 (`out_1.mp4`): `INTEL_NATIVE_ENTERED` (`has_video_frame=1 has_hud=1`), `Main` / `yuvj420p` / `pc` / `43.33 Mb/s` / `rc=0`.
  - Zadanie 2 (`out_2.mp4`): `INTEL_NATIVE_ENTERED`, `Main 10` / `yuv420p10le` / `pc` / `43.85 Mb/s` / `rc=0`.
  - Zadanie 3 (`out_3.mp4`): `generic_d3d11_gpu_tap` (`hevc_qsv`), `Main` / `yuvj420p` / `pc` / `43.31 Mb/s` / `rc=0`.

### 5.2 Eksport z wycięciami A/B (`--cut 1.0:2.0`, 60 kl.)
Uruchomiono zadanie żądające `intel` + `hevc_sdr` z aktywnym cięciem A/B:
- Routing zalogował jawny fallback: `[RESOLUTION ROUTE] requested=intel -> actual=generic (cut_regions active ...)`.
- Generic D3D11 wykonał eksport sprzętowym enkoderem `encoder_actual=hevc_qsv`, zapisując 60 klatek po wycięciu (`Main` / `yuvj420p` / `bt709` / `pc` / `43.37 Mb/s` / `rot=-180` / `DECODE_RC=0`).

---

## 6. Publikacja runtime, SHA-256 i repozytorium

- **Poprzednia DLL Intel Native SHA-256**: `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106`
- **Nowa DLL Intel Native SHA-256**: `7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9` (`size = 281600` B, `source_sha256 = 495b11f36cf3bd98ec52f8f2300e0fb88577c576ea9f619177c9edf70a477794`)
- **Publikacja GitHub Release**: tag `intel-native-p10-58g-sdr` (`make_latest = false`), archiwum `sportcamhud-runtime-intel-native-win-x64.zip` (`size = 116164` B, `zip_sha256 = 51b4055d11db65d3ab2e4cce0e25e80ca42f1181552bc59814ac41346e79241c`).
- **Weryfikacja bez uwierzytelnienia**: publiczne pobranie paczki potwierdziło identyczny SHA-256 DLL (`7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9`).
- **Spójność manifestu i narzędzi**:
  - `python tools/build_intel_native.py --verify` → `matches_runtime_manifest=true`, `problems=[]` (`MATCH`).
  - `python tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,app --check` → `provision: OK`.
- **Końcowy commit na `main`**: `a6a08c8b0ff63870ebd8275cadb3462ecf0105a3` (`14 files changed`).

---

## 7. Pozostałe ograniczenia

1. **Wycięcia A/B (`cut_regions`)**: Intel Native nie obsługuje cięć czasowych A/B — konfiguracje te są jawnie przekierowywane do Generic D3D11 (`hevc_qsv`).
2. **Orientacje pionowe 90° / 270° oraz AV1**: nie rozszerzano Intel Native o obsługę pionowych materiałów 90°/270° ani o AV1 na Iris Xe (zgodnie z zakresem zadania).
3. **Zamykanie `tools/queue_restart_harness.py` na pojedynczym zadaniu A/B**: podczas pojedynczego testu z cięciem A/B proces harnessu zawiesił się przy kończeniu po wypisaniu `[QUEUE DRAINED]` (sam eksport i walidacja pliku wyjściowego zakończyły się poprawnie przed zamknięciem procesu).
4. **Długie pliki po SMB w `dji_worker`**: skanowanie telemetrii z pełnego ~15 GB pliku MP4 bezpośrednio z udziału sieciowego przekroczyło limit czasu >600 s (stąd test #4 wykonano na bezstratnym wycinku `-c copy`).
