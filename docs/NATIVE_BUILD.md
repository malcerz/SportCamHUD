# Native source and build paths

Run the build tools from a SportCamHUD checkout with Python 3.14 and the pinned
toolchain for each component.

| Component | Source directory | Build entry point |
|---|---|---|
| AMD Native | `src/native/amd/d3d11_amf_pipeline/` | CMake in that directory or `tools/build_amd_native.py` |
| Intel Native | `src/native/intel/d3d11_intel_pipeline/` | `tools/build_intel_native.py` |
| NVIDIA Modern | `src/native/nvidia/d3d11_nvenc_modern/` | `tools/build_nvidia_native.py` (WinLibs, NVENC 13.1), or local CMake target |
| NVIDIA Pascal | `src/native/nvidia/d3d11_nvenc_pascal/` | CMake in that directory (NVENC API 13.0) or `tools/build_nvenc_p400_cull.py` (LLVM-MinGW 20261006, NVENC API 13.0) |
| Generic D3D11 | `src/native/generic/d3d11_generic/` | `tools/build_generic_d3d11.py` or `tools/build_generic_d3d11_clang.py` |
| Track-Up rotation | `src/native/generic/trackup_rotate/` | `tools/build_generic_trackup.py` |
| GPMF | `src/native/common/gpmf/` | `tools/build_gpmf_native.py` |

NVIDIA Modern uses a 656-byte `ScHFrameState` (`sc_h_nvenc_api.h`, NVENC SDK 13.1). Pascal uses a 648-byte
`ScHFrameState` (`sc_h_nvenc_api.h`, NVENC SDK 13.0). Each has its own API header and `nvEncodeAPI.h`.
The Pascal CMake target writes `sc_h_nvenc_p400.dll`. The modern target writes
`sc_h_nvenc_native.dll`. The Pascal candidate builder accepts `--toolchain`
when the pinned LLVM-MinGW is installed outside the checkout.
Intel Native (`src/native/intel/d3d11_intel_pipeline/sc_h_intel_native.c`)
builds into `sc_h_intel_native.dll` via `tools/build_intel_native.py` using
LLVM-MinGW 20261006 + pinned `libvpl` + FFmpeg 9.0.1 headers, preserving the
38 `intel_*` C ABI entry points and reading `SC_H_INTEL_*` env vars with
`TELEM_INTEL_*` fallback.

Generic D3D11 (`src/native/generic/d3d11_generic/sc_h_d3d11_generic.cpp`) builds into
`sc_h_d3d11_generic.dll` (17 `sc_h_generic_*` C ABI v2 exports, reading `SC_H_GENERIC_*`
with `TELEM_GENERIC_*` fallback) via `tools/build_generic_d3d11.py`, using the AMF headers from
the canonical AMD tree; the opt-in HUD build uses the indicators in the NVIDIA Modern tree. The NVIDIA workflow
uses the Modern build script. VS Code's default CMake source is the AMD tree.

Production DLL and PYD locations and release provenance are recorded in
`runtime/runtime_manifest.json`. The portable and MSIX staging tools source
the application from their checkout allowlist and the binaries from the pinned
runtime. [Archived snapshots](../archive/native_legacy/README.md) are kept for
historical reference.
