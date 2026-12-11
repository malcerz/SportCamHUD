# SportCamHUD FFmpeg GPL candidate

The two candidates use FFmpeg n9.0.1 with GPLv3 enabled and autodetection disabled. The static CLI uses nv-codec-headers 13.0 so it can also serve a Pascal system with a compatible driver. The five Modern shared libraries use nv-codec-headers 13.1. The existing Pascal shared runtime and its manifest are a separate input.

The CLI embeds x264, the 8/10-bit x265 multilib, dav1d, oneVPL, zlib, zimg and the Khronos ICD loader. The ICD loader discovers the vendor OpenCL driver at runtime. FFmpeg compiles its CUDA filters using Clang and its own CUDA compatibility headers. Builds use the pinned Windows toolchain and the repository recipe.

## Offline build

Extract the source ZIP into an external directory. The source lock in `tools/ffmpeg_gpl_candidate_sources.lock.json` extends the older Pascal lock. Put the pinned CMake on PATH. Extract MSYS2 outside the repository and extract the GNU Make executable and the listed Autotools packages into its tree. Set `MSYS2_LOCATION` to that tree. Use an external build directory with a space-free path for MSYS2 and the compilers. The recipe automatically unpacks the pinned Meson and Ninja archives from `--archives` / `--cache` for `dav1d`.

From the extracted source directory, run the following for each variant, sharing the build directory between variants in sequence.

```powershell
python tools/build_generic_ffmpeg_nvenc13.py --variant cli --work-dir <build> --cache <cache> --archives <source>/archives --build --jobs 10
python tools/build_generic_ffmpeg_nvenc13.py --variant modern --work-dir <build> --cache <cache> --archives <source>/archives --build --jobs 10
```

The outputs are `dist-cli/bin` and `dist-modern/bin` within the build directory. Each variant records the effective configure flags, tool versions, and hashes in `BUILDINFO.json`. Compatibility patches for libvpl and x265 are explicit in the Python recipe. The standard command uses MSYS2 GNU Make for FFmpeg, x264 and zimg, and the LLVM-MinGW native make for CMake dependencies. GNU Make, Autotools and CMake are build tools. LLVM and MinGW source inputs also cover the static runtime objects used by the build.

## Isolated hardware validation

Use two separate clean application copies outside the development checkout. Keep the existing runtime in the reference copy. Preserve the installer-provided SC_H modules and Pascal libraries in the candidate copy. Run the existing `tools/generic_d3d11_real_export.py` harness for the same source, telemetry, layout, range and codec in both copies. Keep exports to 60–120 frames and leave GPU preview on for hardware exports. Verify stream metadata and decode the complete outputs with FFmpeg using the null muxer. Check stderr, backend, encoder, adapter, loaded module paths, frame count, timestamps, AAC and fallback status.

- RTX 5070 Ti with R610+ driver uses the Modern shared libraries. Verify Generic D3D11 and NVIDIA Native, and run at least one Legacy CUDA overlay/scale probe with the CLI.
- Surface Iris Xe uses the Modern shared libraries. Verify Generic D3D11 and Intel Native/QSV and check D3D11/DirectWrite loading in a fresh process. Hardware AV1 depends on the device.
- DELLUCK with Quadro P400 on R570–R580 uses the existing Pascal shared libraries plus the candidate CLI at NVENC 13.0. Verify Native Pascal, Generic D3D11 and CUDA filtering. On UHD 730, switch the active adapter explicitly, use Modern shared libraries, and verify Intel Native/QSV.

Use the same runtime archive and SHA-256 on all stations. Roll back by starting the original validation copy. Keep the full set of release blockers in `docs/CORRESPONDING_SOURCE.md` until the corresponding gates pass.
