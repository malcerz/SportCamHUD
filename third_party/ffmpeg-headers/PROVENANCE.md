# FFmpeg public headers for the Generic D3D11 backend

- Source: FFmpeg git, commit `e9b3c55fe0321915a70f44f30b276ef2afdc3a0c` (2026-10-17, master), files copied unmodified.
- `include/libavutil/avconfig.h` is the configure-generated file (`AV_HAVE_BIGENDIAN 0`, `AV_HAVE_FAST_UNALIGNED 1`, x86-64).
- Only the 35 headers that `telem_d3d11_generic.cpp` includes (MSVC `/showIncludes`).
- Versions: libavcodec 63.20.100, libavformat 63.10.100, libavutil 61.14.100.
- Runtime: FFmpeg 9.0.1 (libavcodec 63.1.101, libavformat 63.1.101, libavutil 61.1.101), see
  `runtime/generic/ffmpeg_runtime_manifest.json`.

These are newer minor versions of the same major versions as the runtime. FFmpeg keeps the public
ABI stable within a major and only appends fields. `tg_verify_libav_abi` checks this at every
pipeline open and probe, and the pipeline refuses to start on failure. It compares the majors,
checks the offsets of the option-backed `AVCodecContext` fields the DLL uses against the runtime's
AVOption table, and exercises `AVCodecParameters`, `AVFrame`, `AVPacket`, `AVPixFmtDescriptor` and
`AVHWDeviceContext`/`AVHWFramesContext`/D3D11VA on a private device.

Official n9.0.1 headers (from the FFmpeg release tarball or the gyan.dev shared package) can replace
this directory at any time; the build only needs `--ffmpeg-include`.

License: LGPL v2.1 or later (`COPYING.LGPLv2.1`).
