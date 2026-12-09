# SportCamHUD Unified Generic Release (P10.30)

## Overview
This unified integration branch (`feature/unified-generic-p10-30`) consolidates the proven Generic D3D11 architecture across AMD, Intel, and NVIDIA platforms:
- Base: `origin/main` (`04f1c776797e0d27114340f6d0448d6a2f3596a4`)
- Intel QSV baseline: Integration of Intel P10.20 STABLE improvements (AUTO RECTS, QSV export, timeline cuts, displaymatrix)
- AMD baseline: Validated D3D11 compositor, AMF HEVC Main10 HLG VBR export, live AV muxing, CPU power monitoring
- Generic ABI v2: Multi-segment source-local CFR frame mapping (`TgSourceSegment`, `segment_count`)
- Lifecycle & Memory Management: Deterministic temporary directory lifecycle and Windows memory-mapped file closing (P10.29)
- Telemetry & Readiness: Hardened FIT/GPX/GPMF source resolution and non-blocking HUD readiness probe (P10.27)
- Direct2D Isolation: Experimental GPU HUD components are strictly decoupled, dormant by default, and verified not to activate in production builds

---

## 1. Key Architectural Components

### A. Generic D3D11 ABI v2
- Struct layouts: `TgSourceSegment` (32 bytes) and `TgPipelineConfig` (200 bytes) with `segment_count` and `segments`.
- Multi-cut support: Native video decode seeks directly across cuts without decoding removed sections.
- Safe fallback: If an ABI v1 DLL is encountered, cuts gracefully request user action rather than producing corrupted timelines.

### B. Temporary Directory Lifecycle Management
- `PreparedHUDFrameProvider` tracks active consumers via `retain()` / `release()`.
- Windows `_close_cache_mmaps()` unmaps NumPy `memmap` array handles prior to directory removal, preventing `PermissionError: [WinError 32]`.
- Controller, queue, probe harnesses, and GUI `closeEvent()` trigger deterministic cleanup.
- Persistent caches (telemetry, maps, user config) and historical directories remain strictly protected.

### C. Telemetry & Indicator Routing
- Strict source precedence: Auto resolves available FIT -> GPX -> GPMF. Explicit choices preserve configured source while honoring fallback rules when permitted.
- `hud_load_probe.py` gracefully terminates Qt application objects without calling `os._exit()`.

### D. Direct2D Prototype Decoupling
- `SC_H_GENERIC_GPU_HUD` (legacy fallback: `TELEM_GENERIC_GPU_HUD`) defaults to `0` (disabled).
- Production DLLs do not export `sc_h_generic_hud_*`.
- Prototype Direct2D implementation files (`sc_h_generic_gpu_hud.cpp`, `sc_h_generic_gpu_hud.h`) and experimental RC2 test harnesses are excluded from production builds.

---

## 2. Test Verification Summary
All 16 test suites pass cleanly on GMCTECR7 (AMD Ryzen 7 7730U):
- `tests/test_temp_dir_lifecycle.py`: 10 passed (normal completion, cancellation, exceptions, child error, parallel tasks, re-export, idempotency, foreign directory protection, consumer retention, appdata isolation)
- `tests/test_generic_d3d11_abi_compat.py`: 12 passed (ABI v1 vs v2, struct sizes, multi-cut plans, Direct2D non-activation verification)
- `tests/test_streaming_queue_lifecycle.py`: 33 passed
- `tests/test_nvidia_cut_frame_plan.py`: 29 passed
- `tests/test_export_ranges.py`: 26 passed
- `tests/test_cpu_seek_segments.py`: 15 passed
- `tests/test_generic_merge_map_cache.py`: 10 passed
- `tests/test_export_queue_lifecycle.py`: 9 passed
- `tests/test_generic_nvenc_and_cpu_power_fix.py`: 8 passed
- `tests/test_mp4_audio_feed.py`: 5 passed
- `tests/test_generic_stage_timing.py`: 5 passed
- `tests/test_generic_eof_sentinel_cancel.py`: 4 passed
- `tests/test_generic_d3d11_selection.py`: 4 passed
- `tests/test_live_av_mux.py`: 4 passed
- `tests/test_tilecache_corruption_deadlock.py`: 4 passed
- `tests/test_hud_loading_real_gate.py`: 2 passed
- Total: **253 passed, 8 skipped**.
