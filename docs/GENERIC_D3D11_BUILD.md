# Generic D3D11: build and runtime dependencies

## Tracked in git

| path | content |
|---|---|
| `src/native/generic/d3d11_generic/` | DLL source (C++17, C ABI v1) |
| `third_party/ffmpeg-headers/` | the 35 FFmpeg public headers the DLL includes (provenance in `PROVENANCE.md`) |
| `runtime/generic/ffmpeg_runtime_manifest.json` | pinned FFmpeg 9.0.1 runtime (size + SHA-256 per DLL) |
| `runtime/generic/bin/telem_d3d11_generic.dll` | built DLL (force-added like the other backend DLLs) |
| `tools/build_generic_d3d11.py` | reproducible MSVC build |

## Not in git (provisioned, like for the other backends)

| path | source |
|---|---|
| `runtime/generic/bin/{avcodec-63,avformat-63,avutil-61,swresample-7,swscale-10}.dll` | gyan.dev FFmpeg **9.0.1 full_build-shared**; verified against the manifest by the build |
| `runtime/common/ffmpeg/ffmpeg.exe`, `ffprobe.exe` | the project's common FFmpeg CLI (live mux, probes) — shared by all backends |
| `libmpv-2.dll` (repo root) | GUI preview player — shared by all backends |

Every one of these is pinned by size + SHA-256: the common/vendor runtime in
`runtime/runtime_manifest.json`, the Generic FFmpeg DLLs in
`runtime/generic/ffmpeg_runtime_manifest.json`, `libmpv-2.dll` in `tools/provision_runtime.py`.

## Fresh checkout: provision, build, run

Python 3.14 with the project requirements (PySide6, numpy, Pillow, psutil, ...), Visual Studio 2022
x64 C++ tools and a Windows SDK.

```bash
python tools/provision_runtime.py --from <existing-installation> --vendors common,amd,app
```

```bash
python tools/build_generic_d3d11.py --ffmpeg-bin <dir-with-ffmpeg-9.0.1-shared-dlls>
```

```bash
python tools/provision_runtime.py --check --vendors common,amd,app,generic
```

`provision_runtime.py` copies only manifest-listed files and refuses any file whose size or SHA-256
differs; existing files are verified, never overwritten. (The FFmpeg 9.0.1 shared DLLs are the same
files as `runtime/intel/bin` of an Intel installation.)

The first run stages and verifies the FFmpeg DLLs; later runs without `--ffmpeg-bin` re-verify
the staged copies. After linking, the script loads the new DLL and runs `tg_verify_libav_abi`
(majors + struct offsets against the real runtime); a failure returns exit code 2.

## Diagnostic switches (never set by the application)

| variable | effect |
|---|---|
| `SC_H_*` (`TELEM_*` legacy fallback) | Uwaga: w P10.59B zmienne środowiskowe w warstwie Pythona preferują prefiks `SC_H_*` z zachowaniem pełnej kompatybilności `TELEM_*` (w tym propagacji do aktualnych natywnych DLL). |
| `SC_H_GENERIC_D3D11_DIAGNOSTIC=1` (`TELEM_GENERIC_D3D11_DIAGNOSTIC=1`) | shows `generic` in the encoder list |
| `TELEM_GENERIC_ADAPTER` | adapter index, LUID `hhhhhhhh:llllllll`, vendor name or `warp` |
| `TELEM_GENERIC_ENCODER` | force one encoder; `none` forces the CPU path; `amf_native` = experimental native AMF HEVC (P2.A, Main10 without any version override) |
| `TELEM_GENERIC_AMF_FLUSH=0` | `amf_native` only: skip the per-frame D3D11 `Flush` before `SubmitInput` (P2.A experiment: no gain, the wait moves into `SubmitInput`; default on) |
| `TELEM_GENERIC_AMF_DLL` | `amf_native` only, regression tests: load this file instead of `amfrt64.dll` (simulates a missing AMF runtime) |
| `TELEM_GENERIC_HUD_MODE` | P2.B **DIAGNOSTIC ONLY**: `full` (default), `none` (no HUD, no-HUD shader), `static` (first HUD frame uploaded once), `static_upload` (first HUD frame re-uploaded every frame) |
| `TELEM_GENERIC_FRAME_CSV` | P2.B: per-frame DLL stage times (decode, HUD upload, composite, AMF flush/submit/collect, in-flight, GPU timestamps) written at finish |
| `TELEM_GENERIC_GPU_TIMING=1` | P2.B: D3D11 timestamp/disjoint queries per frame (16-slot ring, `DONOTFLUSH` readback, never waited on during the export) |
| `TELEM_GENERIC_DECODE_SRV` | P2.B O1: composite straight from the D3D11VA decoder surface (no per-frame copy of the decoded frame); bit-identical output. Default **on for `amf_native`**, off for other encoders; `1` forces it on, `0` off |
| `TELEM_GENERIC_HUD_TILE_DIFF=1` | P2.B O2 (experimental, off): upload only changed 64x64 HUD tiles; bit-identical, but slower on the AMD APU (GPU clocks drop) |
| `TELEM_CPU_WORKERS=N` | HUD worker count (existing override, same meaning for every CPU-HUD path). **P2.C:** without it a Generic export picks the count once at start (`src/ffmpeg/generic_hud_workers.py`): 2 below a ~0.75 x 4K HUD canvas, otherwise `min(4, physical cores // 2, logical CPUs // 4)` reduced one by one while free RAM minus 0.9 GB per extra worker would drop below 6 GB; never below 2. Other backends and the CPU x265 fallback are not affected. The choice is logged as `[GENERIC D3D11] HUD workers: ...` |
| `TELEM_GENERIC_HUD_PROFILE`, `TELEM_GENERIC_HUD_START_FRAME` | P2.D diagnostics (off): per-widget/memory/cache profile of the HUD workers; HUD of frames N.. on the unchanged video (not a valid export) |
| `TELEM_GENERIC_TRACKUP_FAST` | P2.E: bit-exact native (AVX2/scalar) replacement of Pillow's BICUBIC Track-Up map rotation in the HUD workers (`runtime/generic/bin/sc_h_trackup_rotate.dll`, built by `tools/build_generic_trackup.py`). Default **on** for Generic exports, `0` = Pillow. Output is byte-identical; a missing DLL silently keeps Pillow. Workers see it as `SC_H_HUD_TRACKUP_FAST=1` (and legacy `TELEM_HUD_TRACKUP_FAST=1`, set and restored by the export) |
| `TELEM_PIPELINE_AUDIT=1` | per-frame producer audit (worker render, SHM, writer), now also for the Generic adapter; `TELEM_PIPELINE_AUDIT_PATH` sets the JSON path |
| `TELEM_GENERIC_ALLOW_MF=1` | adds `hevc_mf` (off by default: hang observed) |
| `TELEM_GENERIC_PROBE_TIMEOUT_S` | probe child timeout (default 25 s) |
| `TELEM_GENERIC_AMF_MAIN10_GATE=override` | **DIAGNOSTIC ONLY**: lifts FFmpeg's AMF runtime-version gate for Main10; exports are labelled diagnostic |
| `TELEM_GENERIC_HUD_RECTS=1` | experimental layout-rectangle HUD upload (unsafe: misses painted pixels; full canvas is the default) |
| `TELEM_GENERIC_HUD_RECT_AUDIT=1` | per-frame check that no HUD pixel lies outside the uploaded rectangles |
| `TELEM_GENERIC_SCALER` | `lanczos` (default) or `bilinear` for scaled outputs |
