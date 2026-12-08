# telem_nvenc_native.dll — NVIDIA Native D3D11 + NVENC for GPUs newer than Pascal

Source variant of `native/d3d11_nvenc_pipeline` (same C ABI, `include/telem_nvenc_api.h`) for Turing, Ampere, Ada
and Blackwell. The Pascal library `runtime/nvidia/bin/telem_nvenc_p400.dll` is built from the original tree and is
**not** touched by this variant; optimisations for new GPUs must stay in this directory.

Runtime selection: `src/runtime_paths.py::resolve_nvidia_native_dll_selection()` (by GPU compute capability:
<= 6.x -> `telem_nvenc_p400.dll`, >= 7.0 -> `telem_nvenc_native.dll`; unknown/mixed/missing -> explicit error).

## Build (WinLibs MinGW-w64 g++, CMake + Ninja)

```
cmake -S native/d3d11_nvenc_modern -B scratch/build_modern -G Ninja -DCMAKE_BUILD_TYPE=Release ^
      -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++
cmake --build scratch/build_modern -j 12
copy scratch\build_modern\bin\telem_nvenc_native.dll runtime\nvidia\bin\
```

The DLL is linked fully static (`-static`) and imports only Windows system libraries. A clang++ (libstdc++) build
of the same sources crashed in the frame loop; use g++.

## Differences from `d3d11_nvenc_pipeline`

* `indicators/map_indicator.*`: the pitched/rotated satellite map no longer strokes the entire route polyline on
  every frame (Direct2D re-tessellated all ~1.8k points in `Flush`, ~36-45 ms/frame). Only route segments inside
  the source region that the pitch homography can sample for the visible box are drawn
  (`PitchSourceRadius` + `UpdateRouteCullGeometry`, cached with a margin so the geometry is rebuilt rarely).
  Round joins/caps and no dashes make the visible stroke identical. `TELEM_NV_MAP_ROUTE_CULL=0` disables it (A/B).
* `d3d11_nvenc_pipeline.cpp`: opt-in diagnostics, zero effect when the variables are unset:
  `TELEM_NV_PROFILE=1` (per-stage / per-indicator CPU ms per frame), `TELEM_NV_HUD_HASH=1` (FNV-1a of every HUD
  texture), `TELEM_NV_HUD_DUMP_DIR` + `TELEM_NV_HUD_DUMP_FRAMES=a,b` (raw BGRA dump of chosen frames).
