# SportCamHUD — Microsoft Store Listing Materials (PL / EN)

---

## English (`en-US`)

### App Name
`SportCamHUD`

### Short Description (max 200 chars)
Hardware-accelerated 4K/HDR telemetry HUD overlay and video exporter for GoPro and DJI action cameras, FIT/GPX bike computers, and interactive GPS maps.

### Full Description
**SportCamHUD** adds crisp, customizable telemetry overlays (speed, altitude, grade, heart rate, cadence, power, battery, lean angle, compass, charts, and GPS track maps) onto GoPro and DJI action-camera videos with hardware-accelerated GPU decoding, compositing, and encoding.

Key features:
- **Camera & Telemetry Support:** Automatic extraction of embedded GoPro GPMF streams (GPS9/GPS5, IMU/CORI/GRAV, camera battery, ISO, shutter, temperature) and DJI telemetry, plus `.fit` (Garmin/Wahoo/cycling computers) and `.gpx` activity files.
- **Smart Time Sync:** Automatic UTC/GPS trajectory alignment, IMU/GPS SmartSync, and per-clip offset fine-tuning for multi-file projects.
- **Customizable HUD Editor:** Drag-and-drop visual layout editor with gauges, charts, bar meters, text metrics, custom icons, lean-angle indicators, compasses, and built-in presets (`cycling_dashboard_v1..v10`).
- **Interactive Maps:** Track-Up and North-Up moving maps with OpenStreetMap, CARTO (with user API key), and Esri World Imagery (with user API key) plus bounded offline tile caching.
- **Hardware-Accelerated Export:** Dedicated GPU pipelines for **NVIDIA Native (NVENC + D3D11)**, **AMD Native (AMF + D3D11)**, **Intel Native (QSV/oneVPL + D3D11)**, universal **Generic D3D11**, and **CPU (x265)** fallback — supporting 4K60, 10-bit SDR, and HLG HDR with direct LIVE MUX audio (no temporary audio files).
- **Batch Export Queue & Trim Cuts:** Non-blocking export queue with per-job settings, cut-region trimming, and optional post-export HEVC QP analysis.
- **Bilingual UI & Themes:** Full English and Polish interface, Light and Dark themes, and native Windows file dialogs.

### Key Features List (Store Bullet Points)
1. Hardware-accelerated 4K60 / 10-bit SDR & HLG video export (NVIDIA NVENC, AMD AMF, Intel QSV, Generic D3D11, CPU)
2. GoPro GPMF, DJI, Garmin FIT, and GPX telemetry support with SmartSync
3. Visual drag-and-drop HUD editor with gauges, elevation/speed/HR/power charts, compass, and lean angle
4. Moving track maps (OpenStreetMap, CARTO, Esri World Imagery) with North-Up and Track-Up modes
5. Multi-clip timeline, cut-region trimming, and persistent batch export queue
6. Preserves 10-bit color, rotation metadata, and original AAC audio via single-pass LIVE MUX
7. Full English and Polish interface with Light and Dark themes

### System Requirements
- **OS:** Windows 10 version 2004 (Build 19041) or Windows 11 (x64)
- **Architecture:** x64 (64-bit)
- **RAM:** 8 GB minimum (16 GB+ recommended for 4K60 projects)
- **GPU:** Direct3D 11 compatible GPU (NVIDIA Maxwell/Pascal/Turing/Ampere/Ada/Blackwell, AMD Radeon Vega/RDNA, or Intel UHD/Iris Xe/Arc); hardware encoding requires compatible NVENC/AMF/QSV driver
- **Disk Space:** ~2 GB for application runtime + workspace for exported videos and optional tile cache

### Supported Cameras & Formats
- **Video Containers / Codecs:** `.mp4`, `.mov`, `.m4v` (H.264/AVC, H.265/HEVC 8-bit & 10-bit SDR/HLG, AV1 where supported by GPU)
- **Cameras:** GoPro (HERO series with GPMF telemetry), DJI Action / Osmo Action, general action cameras paired with FIT/GPX
- **Telemetry:** Embedded GoPro GPMF, DJI telemetry streams, `.fit` (ANT+ / Garmin FIT), `.gpx` (with heart rate, cadence, power, temperature extensions), optional Garmin Connect & Strava integration

### GPU Acceleration Details
- **NVIDIA Native D3D11:** 4K UHD → 4K UHD hardware decode/composite/encode (`telem_nvenc_native.dll` for Turing/Ampere/Ada/Blackwell, `telem_nvenc_p400.dll` for Pascal). Supports HEVC Main10 and AV1 (on supported GPUs).
- **AMD Native D3D11 / AMF:** Direct3D 11 decoding, GPU HUD composition, and AMF HEVC/H.264 encoding (`telem_amd_native.dll`).
- **Intel Native D3D11 / oneVPL:** Hardware QSV decode/VP scaling/encode (`telem_intel_native.dll`).
- **Generic D3D11:** Universal adapter-selectable D3D11/FFmpeg pipeline for any compatible NVIDIA, AMD, or Intel GPU, non-4K resolutions, and multi-GPU systems.

### Release Notes (1.17.5)
- Fixed stuck HUD preparation overlay after completing export queue jobs.
- Aligned speedometer needle rendering with GUI preview on both NVIDIA Modern and NVIDIA Pascal GPUs.
- Eliminated race conditions, duplicate job starts, and false busy rejections in the export queue.
- Fixed output path validation after STOP and Retry.
- Improved export queue pause/resume behavior when closing or cancelling application close.
- Prepared native Microsoft Store MSIX packaging with isolated user storage and Store-managed updates.

### Keywords (max 7)
`telemetry`, `gopro`, `cycling`, `hud`, `video editor`, `fit`, `gpx`

---

## Polski (`pl-PL`)

### Nazwa aplikacji
`SportCamHUD`

### Krótki opis
Sprzętowo akcelerowana nakładka telemetryczna HUD i eksporter wideo 4K/HDR dla kamer sportowych GoPro i DJI, liczników FIT/GPX oraz map GPS.

### Pełny opis
**SportCamHUD** nanosi czytelne, w pełni konfigurowalne wskaźniki telemetryczne (prędkość, wysokość, nachylenie, tętno, kadencję, moc, baterię, kąt przechyłu, kompas, wykresy oraz mapę trasy GPS) na nagrania z kamer sportowych GoPro i DJI, wykorzystując akcelerację GPU do dekodowania, kompozycji i kodowania.

Najważniejsze możliwości:
- **Obsługa kamer i telemetrii:** Automatyczne odczytywanie wbudowanych strumieni GoPro GPMF (GPS9/GPS5, IMU/CORI/GRAV, bateria, ISO, czas migawki, temperatura) i telemetrii DJI, a także plików `.fit` (Garmin/Wahoo/komputery rowerowe) i `.gpx`.
- **Inteligentna synchronizacja czasu:** Automatyczne dopasowanie UTC/trajektorii GPS, SmartSync IMU/GPS oraz ręczna korekta przesunięcia dla pojedynczych klipów w projektach wieloplikowych.
- **Wizualny edytor HUD:** Edytor układu metodą przeciągnij i upuść — liczniki wskazówkowe, wykresy, paski, wskaźniki tekstowe, ikony, przechyłomierz, kompas i gotowe presety (`cycling_dashboard_v1..v10`).
- **Interaktywne mapy trasy:** Mapy w trybie North-Up i Track-Up (OpenStreetMap, CARTO z własnym kluczem API, Esri World Imagery z własnym kluczem API) z ograniczonym lokalnym cache kafelków.
- **Akcelerowany eksport GPU:** Dedykowane potoki **NVIDIA Native (NVENC + D3D11)**, **AMD Native (AMF + D3D11)**, **Intel Native (QSV/oneVPL + D3D11)**, uniwersalny **Generic D3D11** oraz **CPU (x265)** — obsługa 4K60, 10-bit SDR i HLG HDR z bezpośrednim LIVE MUX audio (bez plików pośrednich).
- **Kolejka eksportu i wycinanie fragmentów:** Kolejka zadań z indywidualnymi ustawieniami, cięciem zakresów IN/OUT oraz opcjonalną analizą QP po eksporcie.
- **Interfejs PL/EN i motywy:** Pełna polska i angielska wersja językowa, motyw Jasny i Ciemny oraz natywne okna wyboru plików Windows.

### Lista funkcji
1. Sprzętowo akcelerowany eksport 4K60 / 10-bit SDR i HLG (NVIDIA NVENC, AMD AMF, Intel QSV, Generic D3D11, CPU)
2. Obsługa telemetrii GoPro GPMF, DJI, Garmin FIT i GPX ze SmartSync
3. Edytor układu HUD: prędkościomierze, wykresy, kompas, wskaźnik przechyłu i ikony
4. Ruchome mapy trasy GPS (OpenStreetMap, CARTO, Esri World Imagery) w trybie North-Up i Track-Up
5. Łączenie klipów, wycinanie fragmentów i kolejka eksportu wsadowego
6. Zachowanie 10-bitowego koloru, metadanych obrotu i dźwięku AAC przez jednoprzebiegowy LIVE MUX
7. Pełny interfejs PL/EN oraz motyw Jasny i Ciemny

### Wymagania sprzętowe
- **System:** Windows 10 wersja 2004 (Build 19041) lub Windows 11 (x64)
- **Architektura:** x64 (64-bit)
- **RAM:** min. 8 GB (zalecane 16 GB+ dla projektów 4K60)
- **GPU:** układ zgodny z Direct3D 11 (NVIDIA Pascal/Turing/Ampere/Ada/Blackwell, AMD Radeon Vega/RDNA, Intel UHD/Iris Xe/Arc); kodowanie sprzętowe wymaga obsługiwanych sterowników NVENC/AMF/QSV
- **Miejsce na dysku:** ok. 2 GB na środowisko aplikacji oraz miejsce na eksportowane filmy i opcjonalny cache map

### Słowa kluczowe (maks. 7)
`telemetria`, `gopro`, `kolarstwo`, `hud`, `edytor wideo`, `fit`, `gpx`
