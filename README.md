# SportCamHUD

## 1.19.3

Projects open faster. You can start editing while the app prepares the export. Detailed project loading logs are available in Settings. [Full changelog](CHANGELOG.md)

## 1.19.2

Updated the HUD profile bar with separate **Save profile...** and **`+`** add-profile actions, persistent profile ordering across restarts (`hud_profiles`), non-destructive tile removal (`−`), faster profile switching when map settings are unchanged, and incremental MSIX profile migration.


## 1.19.1

4K → 480p scaling is faster on the tested AMD gfx90c, Quadro P400 and Intel UHD 730. Gains vary by GPU and footage. This release also optimizes standard Lanczos and improves data migration in preparation for MSIX support. Generic preserves HLG input as HLG.


[⬇ Download the latest release](https://github.com/malcerz/SportCamHUD/releases/latest) · **English** | [Polski](README_PL.md)

**Windows 11 x64 · Hardware video encoding · GoPro / DJI / Garmin · FIT / GPX**

SportCamHUD overlays customizable telemetry gauges, maps, and charts on action-camera footage. It is designed for cycling, motorcycling, and other activities recorded with a camera and GPS device.

## Download and run

- **Windows x64 EXE** — A self-extracting package that installs SportCamHUD into `%LOCALAPPDATA%\Programs\SportCamHUD`, creates a **SportCamHUD** Start Menu shortcut, and starts the app without a console window. It extracts once per version.
- **Portable ZIP** — Extract the archive to a folder of your choice and start the app there.

Both packages include Python, FFmpeg, and the required runtime. Updating preserves preferences, custom HUD layouts (`def_layout.json`), presets, custom indicators/labels, the export queue, telemetry sync, map cache, and integration settings. The app comes with English and Polish UI catalogs that work offline. Select the language under **Settings → General**, save, and restart.

### Automatic updates

SportCamHUD checks GitHub Releases (`malcerz/SportCamHUD`) automatically in the background at most once every 24 hours without delaying startup (controlled in **Settings → Updates**, enabled by default, or manually via **Check for updates**). Only stable application releases are considered; prereleases, drafts, and DLL/runtime releases are ignored.

When an update is available, a non-blocking banner shows the current and available versions, file size, and release notes. Downloads write to a `.part` file, verify size, published SHA-256 checksum, SFX/PE structure, and manifest version, check free disk space, never interrupt an active export or queue, prompt to save unsaved layout changes before restarting, and restore the previous working installation automatically on failure.

After installing **1.17.2** or newer, always launch the app via the **SportCamHUD** Start Menu shortcut (pointing to `%LOCALAPPDATA%\Programs\SportCamHUD\SportCamHUD.exe`), which always starts the latest installed version regardless of the original downloaded installer EXE. Launchers built prior to AutoUpdate (1.17.1 and earlier) do not check version ordering and would reinstall their older build if executed directly, so older installer EXEs can be deleted after upgrading.

## Features

- Read FIT telemetry (for example from Garmin), GPX, GoPro GPMF metadata, supported DJI metadata, and Insta360 Ace Pro camera telemetry (model, firmware, recording time, gyroscope, accelerometer, exposure, ISO, and Lean from IMU fusion). Available fields depend on the camera and recording. Other Insta360 models are not verified; 360° stitching and reframing are not supported.
- Synchronize telemetry with video automatically or manually, including recordings split across consecutive MP4 files.
- Arrange indicators in a live video preview. Adjust their size, color, font, opacity, range, and style, then save custom layouts and presets.
- Show a GPS route and current position on north-up or track-up maps. Choose CARTO/OpenStreetMap styles or Esri satellite imagery. Downloaded tiles are cached.
- Plot an entire activity, the duration of a video, or a moving time window, with the option to skip activity pauses.
- Cut video segments, queue exports, and preview the HUD during rendering.
- Use hardware decoding, HUD compositing, and encoding on supported backends. Export MP4 in 8-bit H.265/HEVC or HEVC Main10, with H.264 and AV1 on selected backends. SDR and HLG support depends on the source and backend.
- Mux audio directly from the original MP4 during export using LIVE MUX.
- Track FPS, progress, ETA, actual backend and GPU, QP/QIndex, and power and energy where the hardware and backend report them.
- Enable post-export QP analysis or export logs under **Settings → Diagnostics**.

## HUD indicators

| Category | Indicators |
| --- | --- |
| Ride and GPS | Instantaneous and average speed, distance, altitude, grade, compass/heading, and lean angle |
| Fitness | Heart rate (bpm), cadence (rpm), power (W), and ambient temperature |
| Maps | GPS track, current position, and static or position-following maps |
| Time | Date, time of day, and elapsed activity or recording time |
| Camera | ISO, exposure time, camera temperature, and battery level when available |
| Devices and sensors | Garmin battery, battery voltage, device temperature, solar, and additional FIT fields such as data from compatible cycling radar |
| Custom elements | Free text, labels, units, and additional supported telemetry fields |

Display numeric values as text, analog gauges, linear or segmented bars, and charts. Indicator availability depends on the source data. Camera GPS works without a FIT file. The default priority for valid GPS data is FIT → GPX → GPMF.

## Hardware acceleration and encoder selection

SportCamHUD supports dedicated Native pipelines and a general-purpose **Generic D3D11** pipeline. Generic uses hardware decoding and encoding through AMD AMF, NVIDIA NVENC, or Intel QSV.

| Hardware | Recommended for typical 4K exports | When to use Generic |
| --- | --- | --- |
| NVIDIA GeForce RTX 5070 Ti (Blackwell, 16 GB) | NVIDIA Native D3D11 with HEVC or AV1 | Input or output other than 3840×2160, or if Native fails |
| NVIDIA Quadro P400 (Pascal, 2 GB) | NVIDIA Native D3D11 with HEVC and the dedicated Pascal runtime | Exports other than 4K → 4K, or when selecting a specific adapter |
| AMD Ryzen 7 7730U with Radeon Graphics (Vega) | AMD Native (AMF) | Native issues, a different AMD GPU, or explicit adapter selection |
| Intel Core i7-1265U with Iris Xe Graphics (Surface Laptop 5) | Intel Native (QSV/oneVPL) | HEVC from a non-3840×2160 source, or when Native is unavailable |
| Intel UHD Graphics 730 (Core i5-12400) | Generic D3D11 with Intel QSV | Select Generic and Intel UHD 730 to route processing to the integrated GPU |
| Other NVIDIA, AMD, and Intel GPUs | Start with Generic D3D11 | Especially for models and generations outside Native optimization and testing |

Version **1.16.1** was tested on four systems using the Ryzen 7 7730U, RTX 5070 Ti, Quadro P400 with i5-12400, and Surface i7-1265U. Version **1.17** (full Polish and English interface) was validated on the Ryzen 7 7730U. The UHD 730 passed earlier Generic tests. Version **1.17.1** reorganized the Settings tab and moved licenses to a separate window. Version **1.17.2** adds AutoUpdate (with rollback and Start Menu shortcut), P10.56F localization and GUI fixes, and the P10.56G NVIDIA Modern timestamp fix (`037a9ded`). Version **1.17.3** updates NVIDIA Modern (`050b3d3d`) to fix the NVIDIA Native HEVC P7 crash by sizing the buffer ring properly while preserving UHQ, lookahead, and B-frames, checking free VRAM before ring allocation, and showing a clear error message when required hardware capabilities or VRAM are unavailable. Version **1.17.4** restores native Windows file and folder selection dialogs across the GUI in both Polish and English modes. Version **1.17.5** fixes the stuck HUD preparation overlay after the export queue finishes, aligns speedometer needle rendering with the preview on both NVIDIA Modern (`c7ca0ec8`) and NVIDIA Pascal (`82a5f0a4`), hardens export queue synchronization to eliminate duplicate job launches and race-condition busy rejections, fixes output validation paths after STOP and Retry, and preserves export queue state properly during application close and cancelled close. Version **1.18** adds Insta360 Ace Pro support (model, firmware and recording time, gyroscope and accelerometer telemetry, exposure and ISO, Lean from IMU fusion, SmartSync IMU, a fast NumPy decoder and a persistent telemetry cache), fixes AMD Native SDR rotation and colours (`b3004eec`), adds full HEVC SDR 8-bit and Main10 SDR export with a correct SDR GPU preview on Intel Native (`7cc71ac2`) together with an explicit fallback to Generic D3D11, and fixes the NVIDIA Native map position for older presets. Version **1.19.0** introduces in-house GPLv3+ builds of FFmpeg (`9.0.1-SportCamHUD-P10.59L3`) and `libmpv-2.dll` (`v0.41.0-920-gdd5d17d32`) with Corresponding Source provenance and a significantly smaller Windows installer, completes the migration of all seven native `SC_H` libraries and `SC_H_*` environment variables, reorganizes the HUD editor with grouped camera/activity indicator streams and a bottom preset bar (removing the inactive smoothing control), fixes CPU export queue lifecycle issues across repeated and mixed-backend jobs, preserves user fonts, layouts (`%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`), presets, and custom graphics across updates (moving distribution templates to system `Arial` and `wzor/rower_ico.png`), and fixes FFmpeg NVENC VBR rate control by removing forced `-cq 24` so target bitrates are honored. Compatibility varies by GPU and driver.

### When to use Generic D3D11

In the Export tab, select **generic** from **Encoder** in these cases:

- Your GPU model is untested, or its Native backend is unavailable or fails.
- On NVIDIA, the source or output is something other than 3840×2160, including 1080p, 720p, or portrait video. NVIDIA Native D3D11 targets 4K UHD → 4K UHD.
- On Intel, you are encoding HEVC from a source other than 4K UHD. Intel Native accepts 3840×2160 input and can scale to supported lower resolutions. SportCamHUD may route unsupported HEVC combinations to Generic.
- On a system with at least two detected hardware GPUs, you want a specific adapter to handle decoding, compositing, and encoding. Generic supports **Auto** and explicit adapter selection.

Generic is the recommended general-purpose HEVC backend. Supported resolutions, bit depths, and formats depend on the hardware, driver, and pipeline. AV1 requires a compatible hardware encoder. The Quadro P400 does not encode AV1.

**Color and bit depth.** SDR10 can remain SDR BT.709, and HLG10 can remain HLG BT.2020. NVIDIA Native blocks HLG → SDR8 without correct tone mapping. For full 10-bit compositing precision on NVIDIA, select Native D3D11 or Generic with HEVC. The legacy CUDA pipeline composites at 8-bit precision.

## Support the project

[Buy me a coffee ☕](https://buycoffee.to/malcerz)

## License & Corresponding Source

- **SportCamHUD** is free software licensed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — Copyright (C) 2024–2026 Malcerz. See [`LICENSE`](LICENSE).
- Redistributed third-party libraries, runtime components, SDK headers, and Python packages remain under their respective copyrights and licenses; see [`THIRD_PARTY_NOTICES.txt`](THIRD_PARTY_NOTICES.txt) and [`licenses/`](licenses/).
- **Corresponding Source** for SportCamHUD and pinned native/FFmpeg builds is provided free of charge via [`https://github.com/malcerz/SportCamHUD`](https://github.com/malcerz/SportCamHUD) and [`GitHub Releases`](https://github.com/malcerz/SportCamHUD/releases). Binary-to-source provenance is documented in [`SOURCE_PROVENANCE_MANIFEST.json`](SOURCE_PROVENANCE_MANIFEST.json) and [`docs/CORRESPONDING_SOURCE.md`](docs/CORRESPONDING_SOURCE.md).
- Patent rights for media codecs (e.g. H.264/AVC, H.265/HEVC, AAC) are separate from software copyright licenses.

## Developer documentation

### NVIDIA Native AV1 in the Windows x64 distribution

`python tools/build_portable_release.py` downloads and verifies the NVIDIA DLL pinned
by the selected commit and puts it in `runtime/nvidia/bin/sc_h_nvenc_native.dll`.
The assembled app runs without GitHub access. To provision a source checkout, run
`python tools/provision_runtime.py --vendors nvidia`. Add `--check` to verify the installed DLL.

Private repository downloads use Git Credential Manager or a `GH_TOKEN` with
repository contents read access. The existing packaging workflow supplies the other runtime files.

### Build the Portable ZIP and standalone EXE

See the [portable release guide](docs/PORTABLE_ZIP_AND_EXE_RELEASE.md) for the full process and diagnostic options. Build from the current commit:

```powershell
python tools/build_portable_release.py --commit HEAD --target dist\portable\SportCamHUD
# Zip the SportCamHUD folder, with SportCamHUD/ as the root, and generate the ZIP's .sha256 file.
python tools/build_sfx_exe.py --zip <name>.zip --sha256-file <name>.zip.sha256 --out-dir dist\portable\exe --name SportCamHUD-1.19.0-win64.exe
```

### Repository structure

`src/gui` contains the PySide6 interface. `src/indicators` contains the overlay renderers. Root modules handle FIT and GPX telemetry. Tests are under `tests/`.

| Entry point | Role | Dependencies |
| --- | --- | --- |
| `SportCamHUD.py` | Starts the PySide6 application | `src.telemetry_extract`, `src.gui.qt.application` |
| `TeleMGP.py` | Backward-compatible entry point | `SportCamHUD.py`, `src.gui.qt.application` |

| Telemetry and preview module | Role | Dependencies |
| --- | --- | --- |
| `telemetry_fit.py` | Reads numeric FIT record fields, converts semicircles to degrees and m/s to km/h, and aligns data to the video timeline | `fitparse` (optional), `pathlib`, `math` |
| `telemetry_gpx.py` | Reads GPX track points and Garmin power, ambient temperature, heart rate, and cadence extensions, then computes speed and distance with haversine | `xml.etree.ElementTree` |
| `src/gui/qt/widgets/video_preview.py` | Provides the timeline, draggable HUD indicators, and cutting controls | PySide6, `src.gui.qt.signals` |

| Interface component | Role |
| --- | --- |
| `src/gui/qt` | PySide6 application, signals, and tabs |
| `src/gui/indicator_schemas.py` | Indicator configuration schemas |
| `src/gui/layout_manager.py` | Overlay item positions and sizes |
| `src/gui/telemetry_manager.py` | Loads telemetry for the interface |
| `def_layout.json` | Default indicator layout |

### Overlay rendering in `src/indicators`

- `compositor.py` combines all indicators into a frame through `compose_overlay` and `render_preview`.
- `dispatcher.py` routes `render_value_indicator` to the appropriate renderer.
- `chart_builder.py`, `chart_utils.py`, and `chart.py` build and draw charts.
- `bar.py`, `gauge.py`, and `segment_bar.py` draw linear bars, analog gauges, and segmented bars.
- `text.py` and `custom_text.py` draw telemetry text and custom text.
- `time_display.py` draws a multiline date and time block that replaces the legacy `time_block`.
- `static_map.py` and `moving_map.py` use `map_renderer.py` for their map overlays.
- `rotated_paste.py` pastes rotated images, and `helpers.py` handles font caching, hex colors, and shared utilities.
- `registry.py` registers indicator types. `frame_data.py` prepares frame data with `prepare_overlay_frame_data`.

These modules use Pillow for drawing and data from `telemetry_extract.py`, `telemetry_fit.py`, and `telemetry_gpx.py`.

### Supporting modules

| Module | Role |
| --- | --- |
| `src/overlay_renderer.py` | Re-exports `src.indicators` for backward compatibility |
| `src/map_renderer.py` | Fetches and caches map tiles and draws the GPS track and marker |
| `src/telemetry_extract.py` | Parses ExifTool JSON, extracts telemetry samples, interpolates and smooths data, and handles video rotation |
| `src/telemetry_gpmf_new.py` | Parses native GoPro GPMF telemetry |
| `src/ffmpeg_pipeline.py` | Renders the final video through FFmpeg |
| `src/video_helpers.py` | Provides video file utilities |

The Windows runtime uses Python 3.14. Core Python dependencies are listed in `pyproject.toml`, including Pillow. FIT parsing, video processing, and fast JSON use fitparse, OpenCV, and orjson. Tests use pytest. Ruff is available for linting.

```text
SportCamHUD.py → src.telemetry_extract, src.gui.qt.application
src.gui.qt.application → layout_manager, telemetry_manager, indicator_schemas
src.gui → src.indicators (compositor, dispatcher, registry)
src.indicators → telemetry_extract, telemetry_fit, telemetry_gpx, map_renderer
src.ffmpeg_pipeline → video_helpers, src.indicators.compositor
```
