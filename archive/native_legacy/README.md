# Archived native source snapshots

These snapshots are retained for source history. The build entry points and release
packagers use the paths documented in [Native source and build paths](../../docs/NATIVE_BUILD.md).
The archived build instructions describe their original checkout.

| Snapshot | Former path | Last source revision | Active replacement |
|---|---|---|---|
| `amd/d3d11_amf_pipeline/` | `src/native/amd/d3d11_amf_pipeline/` | `08af30a` | `src/native/amd/d3d11_amf_pipeline/`, from the production source at `e04d2a4` |
| `nvidia/d3d11_nvenc_modern/` | `native/d3d11_nvenc_modern/` | `08af30a` | `src/native/nvidia/d3d11_nvenc_modern/`, from the production source at `77e8ce0` |

The AMD snapshot retains its older elementary-stream fallback and decoder and
video-processor setup. The NVIDIA snapshot retains its original CMake recipe,
alpha/composite probes, and profiling and HUD texture diagnostics. Both snapshots
were archived byte for byte.
