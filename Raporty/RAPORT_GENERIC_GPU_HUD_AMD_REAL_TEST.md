# RAPORT: Test Generic GPU HUD Direct2D na fizycznej karcie AMD Radeon

**Data testu:** 2026-11-16 12:01 CET  
**Środowisko:** Sprzętowe AMD Radeon (komputer fizyczny)  
**Katalog testowy:** `c:\_DEV\SportCamHUD_Generic_test\`  
**Wynik ogólny potoku sprzętowego:** **PASS** (120/120 klatek, HEVC Main 10 HLG, Direct2D 1.1 GPU HUD, AMF native)  
**Wynik walidatora procesu harnessu:** **PARTIAL** (potok renderowania 100% sukces, awaria libmpv przy niszczeniu okna Qt na Python 3.14)

---

## 1. Środowisko i sprzęt

- **GPU:** `AMD Radeon (TM) Graphics` (Vendor ID: `0x1002`, Device ID: `0x15e7`, LUID: `00000000:0000b006`)
- **Pamięć VRAM/Dedykowana:** 4,277,731,328 B (~4.0 GB), współdzielona 14.98 GB
- **Wersja sterownika:** `31.0.21925.1001` (AMD Adrenalin)
- **Wersja systemu operacyjnego:** `Microsoft Windows 11 Pro 64-bit` (kompilacja `10.0.26300`)
- **Wersja interpretera Python:** `Python 3.14.7 x64`
- **Kluczowe biblioteki Python:**
  - `PySide6`: 6.11.1
  - `numpy`: 2.5.1
  - `Pillow`: 12.3.0
  - `opencv-python`: 5.0.0.93
  - `fitparse`: 1.2.0
  - `python-mpv`: 1.0.8
  - `requests`: 2.34.2
  - `psutil`: 7.2.2
  - `orjson`: 3.11.9
  - `telemetry-parser`: 0.3.0

---

## 2. Kontrola pakietu i preflight

- **MANIFEST_SHA256:** Zweryfikowano wszystkie 399 plików pakietu (`MANIFEST_SHA256.json` / `MANIFEST_SHA256.sha256`) — **399/399 zgodnych (0 brakujących, 0 niezgodności)**.
- **ABI biblioteki:** `test_dll/telem_d3d11_generic.dll` posiada `ABI_VERSION = 2`, `tg_hud_is_supported = 1` (wersja zbudowana przez `clang-mingw` z czystym linkowaniem UCRT, poza produkcyjnym runtime).
- **FFmpeg runtime:** Zweryfikowano pomyślne ładowanie DLL z `runtime/generic/bin/` (`avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `swresample-7.dll`, `swscale-10.dll`). Funkcja `tg_verify_libav_abi` potwierdziła:
  `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14`.
- **Czystość runtime:** Brak obcych bibliotek vendorów w drzewie roboczym (`telem_amd_native.dll`, `telem_intel_native.dll`, `telem_nvenc_*.dll`).
- **Wynik Preflight (CheckOnly):**
  ```text
  TARGET vendor=AMD adapter=AMD Radeon (TM) Graphics index=0 luid=00000000:0000b006 driver=31.0.21925.1001 dxgi_entries=2 d3d11=True compositor=True d2d10=True d2d11=True gpu_hud=True tier=full_gpu_hud
  AMD NOT TESTED (CheckOnly): physical adapter and full GPU HUD preflight READY; no export started.
  Kod wyjścia: 0
  ```

---

## 3. Materiał testowy

Użyto kanonicznej, potwierdzonej pary materiałów referencyjnych projektu z zachowaną synchronizacją czasową i metadanymi:
- **Wideo:** `F:\_DEV\BikeRideHUD-amd\Video\GX020079.mp4` (GoPro Hero 4K 3840x2160 @ 29.97 fps, HEVC Main 10, HLG `arib-std-b67`, BT.2020, Display Matrix -180°, audio AAC stereo 48 kHz).
- **Telemetria FIT:** `F:\_DEV\BikeRideHUD-amd\Video\GX020079.fit` (1615 rekordów FIT, Garmin Edge / HRM / Power).

---

## 4. Przebieg i parametry eksportu

- **Polecenie wykonawcze:**
  ```powershell
  tools/validate_generic_gpu_hud_vendor.ps1 -Vendor AMD -Dll test_dll/telem_d3d11_generic.dll `
    -Video "F:\_DEV\BikeRideHUD-amd\Video\GX020079.mp4" `
    -Fit "F:\_DEV\BikeRideHUD-amd\Video\GX020079.fit" `
    -OutputDir "C:\Test\wyniki_amd_generic_gpu_hud"
  ```
- **Zmienne środowiskowe i flagi procesu:**
  - `TELEM_GENERIC_GPU_HUD=1` (aktywacja Direct2D GPU HUD wyłącznie dla procesu testowego)
  - `TELEM_GENERIC_DLL_OVERRIDE=C:\_DEV\SportCamHUD_Generic_test\test_dll\telem_d3d11_generic.dll`
  - `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0` (blokada fallbacku na CPU)
  - `TELEM_GENERIC_ALLOW_MF=0`
  - Limit klatek: `--max-frames 120`
- **Konfiguracja sprzętowa potoku:**
  - Dekoder: `D3D11VA` (sprzętowy HEVC 10-bit)
  - Renderer HUD: `GPU_D2D1` (Direct2D 1.1 na teksturze `B8G8R8A8_UNORM` 3840x2160, shader kompozytora GPU -> P010)
  - Enkoder: `amf_native` (AMD Advanced Media Framework 1.4.31, SDK 1.5.2, profil HEVC Main10, preset BALANCED, VBR 40/50 Mbps)
  - Audio: `LIVE MUX` bez ekstrakcji do plików pośrednich (`cmd: ffmpeg -i pipe:0 -i GX020079.mp4 -c:v copy -c:a copy`)

---

## 5. Wyniki techniczne i weryfikacja FFprobe

### Parametry wyjściowego pliku wideo (`export.mp4`)
- **Ścieżka:** `C:\Test\wyniki_amd_generic_gpu_hud\export.mp4`
- **Rozmiar pliku:** 25,129,367 bajtów
- **Strumień wideo:**
  - Kodek: `hevc`
  - Profil: `Main 10` (profile_idc=2)
  - Format piksela: `yuv420p10le`
  - Przestrzeń barw: `bt2020nc`, transfer `arib-std-b67` (HLG 10-bit)
  - Rozdzielczość: `3840x2160`
  - Liczba zakodowanych klatek: **120 / 120 klatek** (`nb_read_frames=120`, `nb_read_packets=120`)
  - Czas trwania: 4.004 s
  - Bitrate: 49,946 kb/s
  - Orientacja (Display Matrix): `rotation of -180.00 degrees` (zgodna ze źródłem)
- **Strumień audio:**
  - Kodek: `aac (LC)`
  - Format próbkowania: `48000 Hz, stereo`
  - Pakietów audio: 187 (dokładnie pokrywa czas wideo)
  - Handler name: `GoPro AAC` (potwierdzenie bezstratnego LIVE MUX)

---

## 6. Wydajność i FPS

| Metryka | Wartość | Źródło |
|---|---|---|
| **Pipeline FPS (ustabilizowany)** | **3.01 FPS** | `run.log` (`[GENERIC D3D11 PROGRESS] frames=120/120 steady_fps=3.01`) |
| **Pipeline FPS (aktywny render)** | **3.03 FPS** | `result.json` (`pipeline_fps`) |
| **Real Export FPS (cały potok)** | **2.69 FPS** | `result.json` (`real_export_fps`) |
| **User Effective FPS (sesja)** | **2.57 FPS** | `result.json` (120 klatek / 46.75 s wall time) |
| **Całkowity czas ściany (wall)** | **47.16 s** | `result.json` |
| **Pobór mocy GPU (ADLX)** | Średnio **25.84 W** (maks. **33.0 W**) | `result.json` |
| **Pobór mocy CPU (Core Temp)** | Średnio **27.07 W** (maks. **54.99 W**) | `result.json` |

---

## 7. Weryfikacja wskaźników HUD (Direct2D 1.1)

- **Tryb renderowania:** `GPU_D2D1` (Direct2D 1.1)
- **Zgłoszone i aktywne wskaźniki:** **15 / 15** (`indicators_submitted=15`, `indicators_active=15`)
- **Lista wskaźników aktywnych w GPU HUD:**
  1. `alt_text` (wysokość n.p.m.)
  2. `exposure_text` (ekspozycja)
  3. `fit_cadence_text` (kadencja / RPM)
  4. `fit_curVpower_text` (moc chwilowa / W)
  5. `fit_distance_text` (dystans trasy)
  6. `fit_garmin_battery_percent_text` (bateria Garmina z nieaktywnymi segmentami)
  7. `fit_gopro_battery_text` (bateria kamery)
  8. `fit_heart_rate_text` (tętno BPM)
  9. `fit_solar_text` (ładowanie słoneczne)
  10. `iso_text` (czułość ISO)
  11. `lean_indicator` (wskaźnik pochylenia / kompas)
  12. `speed_text` (prędkościomierz ze wskazówką i osią)
  13. `temp_text` (temperatura)
  14. `time_display` (czas nagrania / zegar)
  15. `track_map` (mapa GPS: 56 załadowanych kafli, 1586 punktów trasy)
- **Weryfikacja wizualna:**
  - Wykresy referencyjne załadowane do VRAM: 2
  - Ikony referencyjne załadowane do VRAM: 5
  - Brak ghostingu: różnice klatek 0->59 i 59->119 wykazują czyste odświeżanie wyłącznie aktywnych obszarów dynamicznych (12,622 i 20,600 pikseli).
  - Poprawna orientacja grafiki przy obrocie o 180°.

---

## 8. Diagnostyka błędu zamknięcia procesu (Tear-down Harness)

Podczas testu sam potok kodowania wideo i renderowania GPU HUD zakończył się sukcesem (`finish_rc=0`, wygenerowany plik `export.mp4`, zapisany `result.json`).
Następnie, podczas procedury zamykania okna Qt (`window.close()` -> `closeEvent()` -> `shutdown_playback()`):
```text
Windows fatal exception: code 0xe24c4a02

Thread 0x0000044c [MPVEventHandlerThread] (most recent call first):
  <no Python frame>

Thread 0x00005adc (most recent call first):
  File "C:\Users\Malcerz\AppData\Local\Python\pythoncore-3.14-64\Lib\site-packages\mpv.py", line 1171 in terminate
  File "C:\_DEV\SportCamHUD_Generic_test\src\gui\qt\_mixins\playback_mixin.py", line 68 in shutdown_playback
  File "C:\_DEV\SportCamHUD_Generic_test\src\gui\qt\main_window.py", line 636 in closeEvent
  File "C:\_DEV\SportCamHUD_Generic_test\tools\cut_export_probe.py", line 279 in main
```

### Przyczyna źródłowa:
- Wyjątek `0xe24c4a02` to nieobsługiwany wyjątek C++ rzucany w `libmpv-2.dll` podczas wywołania `mpv_terminate_destroy()` / `mpv.terminate()` w środowisku interpretera Python 3.14 x64 na Windows przy aktywnym wątku obsługi zdarzeń `MPVEventHandlerThread`.
- Ponieważ błąd występuje na poziomie biblioteki C `libmpv` po zakończeniu eksportu, proces Pythona zakończył się niezerowym kodem awarii `0xe24c4a02`.
- W rezultacie nadrzędny skrypt PowerShell `validate_generic_gpu_hud_vendor.ps1` przerwał działanie z komunikatem `Harness failed with exit ; do not retry automatically`.
- Wszystkie procesy potomne zostały natychmiast zwolnione — **brak jakichkolwiek osieroconych procesów** (`python.exe` / `ffmpeg.exe` = 0).

---

## 9. Podsumowanie i ocena gotowości do wdrożenia

- **Gotowość sprzętowa Direct2D GPU HUD na AMD:** **PEŁNA (READY)**.
  - Renderer Direct2D 1.1 (`telem_d3d11_generic.dll`) bezbłędnie renderuje wszystkie 15 wskaźników na fizycznym układzie AMD Radeon Graphics.
  - Enkoder sprzętowy `amf_native` na GPU AMD obsługuje pełny profil 4K HEVC Main 10 HLG z czasem renderingu ~3 FPS w rozdzielczości 3840x2160 bez użycia CPU x265.
  - Zero-copy D3D11VA + shader kompozycji Direct2D działają stabilnie w pamięci VRAM.
- **Rekomendacja:**
  - Moduł Generic GPU HUD Direct2D na architekturze AMD Radeon **nadaje się do wdrożenia**.
  - W harnessie testowym `cut_export_probe.py` / `playback_mixin.py` zaleca się zabezpieczyć wywołanie `mpv.terminate()` przed rzucaniem wyjątku na Pythonie 3.14 podczas wyjścia z aplikacji.

---

## 10. Zapisane pliki i artefakty testu

- Wyniki eksportu: `C:\Test\wyniki_amd_generic_gpu_hud\export.mp4`
- Metryki i statystyki:
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\summary.json`
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\result.json`
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\generic_stats.json`
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\ffprobe.json`
- Zrzuty kontrolne i wycinki HUD:
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\hud_f00000.png`
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\crop_map_time.png`
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\crop_speed_power.png`
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\crop_battery_solar.png`
  - `c:\_DEV\SportCamHUD_Generic_test\Raporty\amd_real_test_artifacts\crop_lean.png`
