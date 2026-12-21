# SportCamHUD — Microsoft Store Certification Notes (`en-US`)

> **Application:** SportCamHUD (`APP_VERSION = 1.19.2`, Store package version `1.19.2.0`, x64 Desktop Bridge / Centennial)  
> **Note:** These notes are prepared for submission review in Microsoft Partner Center. **Microsoft has not yet reviewed or accepted this application.**

---

## 1. Summary of Local WACK Results (`1.19.2.1` LocalDev Test Build)

Local Windows App Certification Kit (`10.0.26100.7705`, `APP_TYPE=Centennial`, `VALIDATION_TYPE=CommandLine`, Windows 11 Pro build `10.0.26300`) produced:

- **PASS:** 22 tests (12 mandatory `OPTIONAL=false`, 10 optional `OPTIONAL=true`)
- **FAIL (Optional):** 1 test — **TEST 88** (`Blocked executables`, `OPTIONAL=true`, 149 messages; reduced from 214 after P10.60E pruning)
- **WARNING (Mandatory):** 1 test — **TEST 92** (`DPIAwarenessValidation`, `OPTIONAL=false`, 2 messages)
- **`OVERALL_RESULT`:** `WARNING` (`appcert.exe` exit code `0`, which only indicates tool completion, not certification approval)

Current Microsoft guidance notes that local WACK is no longer actively maintained for modern Desktop Bridge / MSIX submissions and authoritative certification is performed in **Microsoft Partner Center**:
- https://learn.microsoft.com/en-us/windows/msix/package/packaging-uwp-apps
- Comparable Microsoft Q&A report of local WACK DPI failure inside `WindowsApps`: https://learn.microsoft.com/en-us/answers/questions/6062965/how-should-i-interpret-local-wack-dpi-and-blocked

---

## 2. TEST 92 (`DPIAwarenessValidation`) — Root Cause & Evidence (`INCONCLUSIVE_ANALYZER_WARNING`)

### Why WACK emitted a warning
WACK did **not** report a missing DPI element. Its internal message stated:
- *"Failed to process binary `...\WindowsApps\SportCamHUD.LocalDev_1.19.2.1_x64__qd1bkbsbzd9mc\SportCamHUD.exe`."*
- *"App `...` is not DPI aware."*

Inspection of WACK's own diagnostic trace (`post_process_trace_DPIAwarenessValidation_12212026_81512.txt`) captured an analyzer-side COM exception:
- Method: `DPIAwarenessValidation.cs` → `IsDPIAwarePackage` line 174
- Call: `Microsoft.Windows.SoftwareLogo.BinaryInfo.Interop.BinaryInfoClass.IsPerMonitorV2DPIAwarenessSet()`
- Error: `HRESULT E_FAIL` (`0x80004005`)
- Note: WACK's own TAEF result log (`Log_DPIAwarenessValidation_POST-PROCESS.xml`) simultaneously recorded `<EndTest Result="Pass">` while emitting `<Warn>` entries, and detected 6 DPI-awareness API calls in bundled dependencies (`SetThreadDpiAwarenessContext` / `SetProcessDpiAwarenessContext` in `PIL\_imaging.cp314-win_amd64.pyd`, `ffmpeg.exe`, `ffprobe.exe`, `Qt6WebEngineCore.dll`, `qwindows.dll`, and `qdirect2d.dll`).

### Controlled Verification of the Exact Installed Launcher Binary
We verified the exact native Win32 x64 bootstrap launcher (`SportCamHUD.exe`, MSVC 14.44 `/MT`, static CRT, no `.NET` dependency, `Subsystem=2`, `CheckSum=0x54172`, `DllCharacteristics=0x8160`):

1. **Byte-identical binary integrity (SHA-256):**
   - Installed `WindowsApps\...\SportCamHUD.exe`: `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1`
   - MSIX archive entry `SportCamHUD.exe`: `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1`
   - Stage build output `SportCamHUD.exe`: `dcff2ad8357f1419d28d7bbc24b416e59e0445efeb579bd5b4f037370095b1b1`
   - All match the SHA-256 referenced by WACK.
2. **Embedded manifest validation (`mt.exe` 10.0.26100.0):**
   - Extracted from `WindowsApps\...\SportCamHUD.exe` (`EXIT=0`) and from an identical copy outside `WindowsApps` (`EXIT=0`).
   - Both extracted manifests are byte-identical (1,405 bytes, SHA-256 `b01cce760b06bf82a7ec7b98573d8543d685a192ac7b7a35fdcd03d6c65d19e2`).
   - `mt.exe -validate_manifest` → `Parsing of manifest successful.` (`EXIT=0`).
   - Manifest declares:
     ```xml
     <windowsSettings>
       <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
       <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2, PerMonitor</dpiAwareness>
       <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
     </windowsSettings>
     ```
     along with `requestedExecutionLevel level="asInvoker" uiAccess="false"` and Windows 10/11 `supportedOS` (`{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}`).
3. **`CreateActCtxW` reproduction (unpackaged vs. packaged context):**
   | Target path | Ordinary (unpackaged) process (`pkg_rc=15700`) | Packaged process (`pkg_rc=0`) |
   |---|---|---|
   | `WindowsApps\...\SportCamHUD.exe` | **FAIL** — Win32 `5` (`ERROR_ACCESS_DENIED`), `hr=0x80070005` | **OK** — Win32 `0`, `hr=0x00000000` |
   | Byte-identical copy outside `WindowsApps` | **OK** — Win32 `0`, `hr=0x00000000` | **OK** — Win32 `0`, `hr=0x00000000` |
   - `LoadLibraryExW(LOAD_LIBRARY_AS_DATAFILE)` + `FindResourceExW(RT_MANIFEST, 1, lang=0x0409 / 0x0000)` succeeded (`size=1405`, Win32 `0`) for both paths in both contexts.
   - Expected negative check: `CreateActCtxW(res=2)` returned Win32 `1814` (`ERROR_RESOURCE_NAME_NOT_FOUND`).
4. **Runtime DPI awareness & UI scaling (verified on MSIX `1.19.2.1`):**
   - `SportCamHUD.exe` (launched via `shell:AppsFolder`): `GetProcessDpiAwareness` = `2` (`PROCESS_PER_MONITOR_DPI_AWARE`, `hr=0x0`).
   - `python.exe` + `MainWindow` (after `QApplication` initialization): `GetProcessDpiAwareness` = `2`, `GetWindowDpiAwarenessContext` → `is_pmv2=true` (`hr=0x0`).
   - UI verified at `100%`, `125%`, `150%`, and `200%` scale factors (`QT_SCALE_FACTOR`, isolated under package identity): all exited `0` with `window_is_pmv2=true` and crisp vector rendering without clipped labels or overlapping panels.
   - Physical display-settings DPI switch in Windows Settings was not persisted to avoid altering the test workstation's display configuration.

**Diagnostic classification:** `INCONCLUSIVE_ANALYZER_WARNING` (local WACK analyzer failure accessing `WindowsApps` via `BinaryInfoClass`), **not** reported as a local WACK `PASS`.

---

## 3. TEST 88 (`Blocked executables`) — Classification (`OPTIONAL=true`)

After P10.60E package pruning removed 3,613 unused files (322.12 MiB uncompressed; MSIX reduced from 427.26 MiB to 321.48 MiB), TEST 88 decreased from 214 to **149** messages (all optional):

1. **Legitimate runtime process-launch APIs (`CreateProcessW`, `ShellExecuteW`, `ShellExecuteExW`):**
   - `SportCamHUD.exe` (native launcher), `python314.dll`, `libmpv-2.dll`, `Qt6Core.dll`, `Qt6WebEngineCore.dll`, `qwindows.dll`, `qdirect2d.dll`.
   - Required to run the app's own bundled runtime processes (described in Section 4).
2. **Removed unnecessary PowerShell invocations (done in P10.60E):**
   - GPU enumeration in `mpv_hwdec.py` replaced with direct DXGI API calls.
   - Memory fallback in `render_tab.py` replaced with `kernel32.K32GetProcessMemoryInfo`.
   - Remaining optional PowerShell invocation: WMI fallback in `cpu_power_monitor.py` only when Core Temp / HWiNFO shared memory is unavailable (comment-only mentions exist in 3 other modules).
3. **Static string-matching false positives / standard library:**
   - Binary substring hits such as `CdB`, `CSI`, `DNX`, `reg`, `cmd`, `MSBuild` inside third-party binaries (`cv2.pyd`, `opencv_videoio_ffmpeg500_64.dll`, `ffmpeg.exe`, `ffprobe.exe`, `avcodec-*.dll`, `Qt6*.dll`, `icudtl.dat`, `*.pak`, `resources*.pri`), Python standard library files (`subprocess.py`, `shutil.py`, `webbrowser.py`, etc.), and Python variable names (`cmd`, `reg`). No obfuscation or renaming was applied.

TEST 88 is marked `OPTIONAL=true` by WACK and does not invoke blocked system tools during normal operation.

---

## 4. Justification for Bundled Child Processes

SportCamHUD strictly launches only its own bundled executables (plus standard Windows browser launch on explicit user action):

1. **`python\python.exe` (CPython 3.14):** Hosts the application's PySide6 GUI, telemetry parsing (`.fit`/`.gpx`/GPMF/DJI), and bounded HUD rendering worker processes (`multiprocessing`) for 4K video overlay generation.
2. **`runtime\common\ffmpeg\ffmpeg.exe` & `ffprobe.exe`:** Probes input MP4/MOV streams and performs single-pass **LIVE MUX** audio/video muxing directly from the user's original source MP4 (no intermediate extracted audio files).
3. **`QtWebEngineProcess.exe`:** Required by `PySide6.QtWebEngineWidgets` solely for the optional user-initiated **Garmin Connect** OAuth/SSO sign-in dialog (`src/gui/qt/garmin_login.py`). It is not started unless the user clicks to connect Garmin Connect.

No arbitrary downloaded binaries are executed, and the Microsoft Store edition completely disables GitHub self-updates (`is_store_managed_updates() == True`).

---

## 5. Justification for `runFullTrust` Restricted Capability

> SportCamHUD is a desktop Win32 hardware-accelerated video telemetry overlay and transcoding application built with Python 3.14, PySide6 (Qt 6), Direct3D 11, and vendor GPU pipelines (NVIDIA NVENC/D3D11, AMD AMF/D3D11, Intel oneVPL/QSV, and Generic D3D11).
>
> `runFullTrust` is required for the following core desktop features:
> 1. **Direct GPU Hardware Acceleration:** Enumerating DXGI adapters and invoking Direct3D 11 / D3D11VA / vendor-isolated native C++ DLLs (`sc_h_d3d11_generic.dll`, `sc_h_amd_native.dll`, `sc_h_intel_native.dll`, `sc_h_nvenc_native.dll`, `sc_h_nvenc_p400.dll`, `libmpv-2.dll`) for hardware video decoding, GPU HUD compositing, and hardware encoding.
> 2. **Bundled Local Child Processes:** Launching and managing the bundled CPython runtime, `ffmpeg.exe`/`ffprobe.exe` (single-pass LIVE MUX and probing), bounded HUD worker processes, and `QtWebEngineProcess.exe` (optional Garmin sign-in).
> 3. **User-Selected File Access:** Reading large action-camera MP4/MOV videos and FIT/GPX files from local drives, removable SD/USB media, or network shares explicitly selected via Windows file dialogs, and writing exported MP4 videos to user-selected output directories.
> 4. **Windows Credential Manager & Hardware Power Telemetry:** Storing optional user-supplied third-party credentials (Esri API key, Strava OAuth, Garmin Connect session) in per-user Windows Credential Manager (`advapi32.dll`) and reading optional local GPU/CPU power sensors.
>
> SportCamHUD runs strictly at normal user integrity (`asInvoker`, no elevation requested), never writes to `WindowsApps`, stores all writable state/caches/logs under `%APPDATA%\SportCamHUD\Store` and `%LOCALAPPDATA%\SportCamHUD\Store`, and disables its GitHub self-updater under MSIX package identity.

---

## 6. Actual Scope of Network Usage

SportCamHUD operates **offline-first** for core video/telemetry editing and export, has **no proprietary telemetry/analytics server**, **no advertising SDKs**, and **does not upload videos**:

| Service | Purpose | When First Connected | Data Transmitted | Opt-out / Offline |
|---|---|---|---|---|
| **OpenStreetMap (`tile.openstreetmap.org`)** | Optional raster map tiles | Only when a layout enables `track_map` with style `osm`, GPS data is loaded, and online map tiles are allowed | IP address, `User-Agent`, tile coordinates (`z/x/y`) | Disable **Allow downloading map tiles from the internet** in *Settings → Map cache*, or use a map-free layout |
| **CARTO (`basemaps.cartocdn.com`)** | Optional raster map tiles (BYOK) | Only with user's CARTO API key + `track_map` CARTO style + GPS data + online tiles allowed | IP address, `User-Agent`, `z/x/y`, user's API key | Same toggle / remove API key |
| **Esri World Imagery (`ibasemaps-api.arcgis.com`)** | Default layout `satellite` style (BYOK) | **No requests sent** without user's saved Esri API key (`premium:user:basemaps`) | IP address, `User-Agent`, `z/x/y`, user's API key | Default shipping state sends 0 requests; same toggle / delete key |
| **Custom tile server (user URL)** | Optional self-hosted XYZ tiles | Only when user configures a custom URL | IP address, `User-Agent`, `z/x/y` | Same toggle / clear URL |
| **Garmin Connect (`sso.garmin.com`, `diauth.garmin.com`, `connectapi.garmin.com`)** | Optional activity download (`.fit`/`.gpx`) | Only when user opens *Settings → Integrations → Garmin Connect* and signs in explicitly | Garmin SSO session / OAuth2 tokens (stored in Windows Credential Manager) | Do not connect / click *Disconnect* |
| **Strava (`www.strava.com/oauth/*`, `/api/v3`)** | Optional activity download (`.gpx`/streams) | Only when user enters own Strava Client ID/Secret and completes OAuth in browser | OAuth2 authorization code / tokens (stored in Windows Credential Manager) | Do not configure / clear credentials |
| **Buy Me a Coffee (`buycoffee.to/malcerz`)** | Optional support link | Only when user explicitly clicks the support link (opens system browser) | Standard browser request | Never click |
| **GitHub Releases API (`api.github.com`)** | Self-update check (non-Store editions only) | **Disabled** in Microsoft Store MSIX (`is_store_managed_updates() == True`) | None in Store edition | N/A (managed by Microsoft Store) |
| **YouTube Upload** | Disabled (`ENABLE_YOUTUBE_UPLOAD_UI = False`) | Never | None | Disabled in UI |

---

## 7. Instructions for the Microsoft Store Certifier

No Garmin, Strava, or Esri accounts are required to evaluate SportCamHUD.

1. **Launch:** Open **SportCamHUD** from the Start menu. Verify that the main window opens sharply at the display's DPI scale with no console window and no UAC elevation prompt.
2. **Verify Store Edition Behavior:** Open the **Settings** (*Ustawienia*) tab.
   - Confirm the application version displays `1.19.2`.
   - Confirm updates are marked as **managed by Microsoft Store** (no GitHub self-updater button or download prompt).
   - Confirm the **Map cache** section includes the checkbox **"Allow downloading map tiles from the internet"** (*Zezwalaj na pobieranie kafelków map z internetu*) and the privacy notice explaining what data is sent to map providers.
   - Optionally uncheck that checkbox to verify full offline mode (no outbound map tile requests).
3. **Verify Hardware Detection & Tabs:** Open the **Load** (*Wczytaj*) tab to verify detected GPU encoder capabilities (NVIDIA / AMD / Intel / Generic D3D11 / CPU) without requiring administrator rights.
4. **Optional Video / Export Smoke Test:** Load any short local `.mp4` (and optional `.fit` or `.gpx` telemetry file) via the native file dialog.
   - Verify preview playback loads on the **Project** (*Projekt*) tab.
   - On the **Export** (*Eksport*) tab, select an available backend (e.g., `Generic D3D11` or `CPU`) and run a short export to a local output folder. Confirm the exported `.mp4` plays cleanly with audio synchronized (single-pass LIVE MUX).
   - *Note:* If testing a GPS track with the default `satellite` (Esri) layout and no API key, the HUD renders normally without connecting to Esri.
5. **Licensing & About Dialog:** Open **About** (*O programie*) to verify the `GPL-3.0-or-later` notice, links to public **Corresponding Source** on GitHub Releases, and the bundled **Third-party licenses** viewer.
6. **Clean Shutdown:** Close the main window. Confirm the application exits cleanly without leaving background `SportCamHUD.exe`, `python.exe`, or `ffmpeg.exe` processes running.
